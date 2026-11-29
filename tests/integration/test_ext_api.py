"""外部接口监控 API 集成测试（stone_t_extapi 测试库）：权限 + 目录/日志 shape。

表由 init_db 建（CREATE_EXT_API_CALL_LOG 在 ALL_TABLES）；测试库可能落后于
schema，这里幂等补建一次。写两条合成日志验证过滤/分页，不动其它表。
"""
import json

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.db.connection import SyncSessionLocal
from app.db.schema import CREATE_EXT_API_CALL_LOG
from app.main import app
from app.auth.auth import create_token

AUTH = {"Authorization": f"Bearer {create_token('admin')}"}


@pytest_asyncio.fixture(scope="module")
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture(scope="module", autouse=True)
def db():
    """测试库直连：确保表存在 + 权限播种 + 写两条合成日志（模块结束清理）。

    克隆库的 permissions/role_permissions 可能落后于代码里的新节点，
    与生产一致走 seed_auth 幂等 upsert（init_db 启动时同样执行）。
    """
    from app.auth.seed import seed_auth
    d = SyncSessionLocal()
    for stmt in CREATE_EXT_API_CALL_LOG.split(";"):
        if stmt.strip():
            d.execute(text(stmt))
    d.commit()
    seed_auth(d)
    d.execute(text(
        "INSERT INTO ext_api_call_log (vendor, api, ok, rows, duration_ms, params, error, source) "
        "VALUES "
        "('tushare', 'daily', true, 5000, 1200, :p1, NULL, 'test_seed'), "
        "('baostock', 'query_trade_dates', false, NULL, 3000, :p2, '网络错误', 'test_seed')"),
        {"p1": json.dumps({"ts_code": "000001.SZ"}), "p2": json.dumps({"start_date": "2026-01-01"})})
    d.commit()
    yield d
    d.execute(text("DELETE FROM ext_api_call_log WHERE source = 'test_seed'"))
    d.commit()
    d.close()


@pytest.mark.asyncio
async def test_unauthenticated_rejected(client):
    r = await client.get("/api/ext_api/catalog")
    assert r.status_code in (401, 403)
    r = await client.get("/api/ext_api/logs")
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_catalog_shape(client):
    r = await client.get("/api/ext_api/catalog", headers=AUTH)
    assert r.status_code == 200
    data = r.json()
    assert set(data.keys()) >= {"vendors", "categories", "entries"}
    # 厂商/类型元数据齐全
    for v in ("tushare", "baostock", "eastmoney", "llm"):
        assert v in data["vendors"]
    assert data["categories"]["quote"] == "行情K线"
    # 条目结构：目录元数据 + 统计字段（未调用过的为 0/None）
    e = next(e for e in data["entries"] if e["vendor"] == "tushare" and e["api"] == "daily")
    for k in ("vendor", "api", "category", "name", "calls_24h", "calls_7d", "errors_7d", "last_call_at"):
        assert k in e


@pytest.mark.asyncio
async def test_logs_filter_and_pagination(client, db):
    r = await client.get("/api/ext_api/logs", headers=AUTH,
                         params={"vendor": "tushare", "page": 1, "page_size": 10})
    assert r.status_code == 200
    data = r.json()
    assert {"items", "total", "page", "page_size"} <= set(data.keys())
    assert all(item["vendor"] == "tushare" for item in data["items"])
    seeded = next((i for i in data["items"] if i["source"] == "test_seed"), None)
    assert seeded and seeded["ok"] is True and seeded["rows"] == 5000
    assert seeded["params"]["ts_code"] == "000001.SZ"

    # 只看失败
    r = await client.get("/api/ext_api/logs", headers=AUTH, params={"ok": "false", "q": "网络错误"})
    items = r.json()["items"]
    assert items and all(not i["ok"] for i in items)
    assert any(i["api"] == "query_trade_dates" for i in items)

    # 分页 size 生效
    r = await client.get("/api/ext_api/logs", headers=AUTH, params={"page_size": 1, "page": 1})
    assert len(r.json()["items"]) == 1
