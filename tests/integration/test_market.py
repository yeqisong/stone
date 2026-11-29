"""大盘/市场详情 API 集成测试（本地库，只读端点）。"""
import pytest
from httpx import ASGITransport, AsyncClient
import pytest_asyncio

from app.main import app
from app.auth.auth import create_token

AUTH = {"Authorization": f"Bearer {create_token('admin')}"}


@pytest_asyncio.fixture(scope="module")
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_market_endpoints_require_auth(client):
    """与 stock/cb/risk 一致：整 router 挂 JWT 依赖。"""
    response = await client.get("/api/market/overview")
    assert response.status_code in (401, 403)


@pytest.mark.asyncio
async def test_market_overview(client):
    response = await client.get("/api/market/overview", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["indices"], list) and len(body["indices"]) == 7
    first = body["indices"][0]
    for key in ("ts_code", "name", "close", "pe_ttm", "pb", "pe_pct", "pb_pct"):
        assert key in first
    # 估值/分位在回补后应非空（分位 0-100）
    if first["pe_ttm"] is not None and first["pe_pct"] is not None:
        assert 0 <= first["pe_pct"] <= 100
    # 资金流/两融快照字段
    if body["moneyflow"]:
        assert {"date", "net_main", "net_total"} <= set(body["moneyflow"].keys())


@pytest.mark.asyncio
async def test_market_valuation(client):
    response = await client.get("/api/market/valuation/000300.SH", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["ts_code"] == "000300.SH"
    assert isinstance(body["data"], list)
    if not body["data"]:
        pytest.skip("测试库未回补指数估值历史")
    row = body["data"][-1]
    assert {"date", "pe_ttm", "pb", "turnover_rate"} <= set(row.keys())
    pct = body["pct"]
    assert pct["p30_pe"] is not None and pct["p70_pe"] is not None
    assert pct["p30_pe"] <= pct["p70_pe"]
    if pct["pe_pct"] is not None:
        assert 0 <= pct["pe_pct"] <= 100


@pytest.mark.asyncio
async def test_market_valuation_unknown_code(client):
    response = await client.get("/api/market/valuation/999999.SZ", headers=AUTH)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_market_valuation_days_validation(client):
    response = await client.get("/api/market/valuation/000300.SH?days=1", headers=AUTH)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_market_moneyflow(client):
    response = await client.get("/api/market/moneyflow?days=60", headers=AUTH)
    assert response.status_code == 200
    data = response.json()["data"]
    if not data:
        pytest.skip("测试库未回补资金流/宽度/两融历史")
    assert isinstance(data, list) and data
    row = data[-1]
    assert {"date", "net_main", "net_total", "cum_main", "stocks"} <= set(row.keys())
    # 累计线是逐日净流入的 running sum：相邻差 == 当日净流入
    for a, b in zip(data, data[1:]):
        if a["cum_main"] is not None and b["cum_main"] is not None and b["net_main"] is not None:
            assert abs((b["cum_main"] - a["cum_main"]) - b["net_main"]) < 1.0


@pytest.mark.asyncio
async def test_market_breadth(client):
    response = await client.get("/api/market/breadth?days=30", headers=AUTH)
    assert response.status_code == 200
    data = response.json()["data"]
    if not data:
        pytest.skip("测试库未回补资金流/宽度/两融历史")
    assert isinstance(data, list) and data
    row = data[-1]
    assert {"date", "up", "down", "flat", "limit_up", "limit_down"} <= set(row.keys())
    assert row["up"] >= 0 and row["down"] >= 0
    # 家数量级：全市场股票约 5000+
    assert row["up"] + row["down"] + row["flat"] > 1000


@pytest.mark.asyncio
async def test_market_margin(client):
    response = await client.get("/api/market/margin?days=30", headers=AUTH)
    assert response.status_code == 200
    data = response.json()["data"]
    if not data:
        pytest.skip("测试库未回补资金流/宽度/两融历史")
    assert isinstance(data, list) and data
    row = data[-1]
    assert {"date", "fin", "sec", "total"} <= set(row.keys())
    if row["total"] is not None and row["fin"] is not None:
        # 两融合计 ≥ 融资余额
        assert row["total"] >= row["fin"]


@pytest.mark.asyncio
async def test_market_macro(client):
    response = await client.get("/api/market/macro", headers=AUTH)
    assert response.status_code == 200
    series = response.json()["series"]
    assert isinstance(series, dict)
    if not series:
        pytest.skip("测试库未回补宏观指标")
    # 至少有 CPI / M2 / SHIBOR 部分序列
    assert any(k in series for k in ("cpi", "m2", "shibor_on"))
    for code, rows in series.items():
        assert isinstance(rows, list) and rows
        assert {"date", "value"} <= set(rows[0].keys())
        dates = [r["date"] for r in rows]
        assert dates == sorted(dates)


@pytest.mark.asyncio
async def test_market_sentiment_history(client):
    """情绪分日度序列（恐慌指数趋势，2000 起历史回补）。"""
    response = await client.get("/api/market/sentiment-history?days=100", headers=AUTH)
    assert response.status_code == 200
    data = response.json()["data"]
    if not data:
        pytest.skip("测试库未回补市场情绪历史")
    assert isinstance(data, list) and data
    row = data[-1]
    assert {"date", "score", "level", "up_ratio", "limit_up", "limit_down"} <= set(row.keys())
    assert 0 <= row["score"] <= 100
    assert row["level"] in ("panic", "weak", "neutral", "strong")
    dates = [r["date"] for r in data]
    assert dates == sorted(dates)


@pytest.mark.asyncio
async def test_market_ratio_percentile(client):
    """比值中枢：分子/分母/窗口元信息 + 比值与滚动分位序列。"""
    response = await client.get(
        "/api/market/ratio-percentile?num=399006&den=000922&window=1260", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["num"] == {"code": "399006", "name": "创业板指"}
    assert body["den"] == {"code": "000922", "name": "中证红利"}
    assert body["window"] == 1260 and body["window_label"] == "5年"
    data = body["data"]
    if not data:
        pytest.skip("测试库未回补指数行情")
    assert len(data) > 100
    latest = body["latest"]
    assert {"date", "ratio", "pct", "mid", "p20", "p80"} <= set(latest.keys())
    assert latest["ratio"] > 0
    assert 0 <= latest["pct"] <= 100
    dates = [r["date"] for r in data]
    assert dates == sorted(dates)


@pytest.mark.asyncio
async def test_market_ratio_percentile_validation(client):
    """非法分子/分母/窗口 → 400。"""
    for url in (
        "/api/market/ratio-percentile?num=999999&den=000922",
        "/api/market/ratio-percentile?num=399006&den=000001",
        "/api/market/ratio-percentile?num=399006&den=000922&window=1000",
        "/api/market/ratio-percentile?num=399006&den=399006",
    ):
        response = await client.get(url, headers=AUTH)
        assert response.status_code == 400, url


@pytest.mark.asyncio
async def test_market_realtime_requires_auth(client):
    """实时大盘端点与 market/* 同权限（research.market.view 前缀兜底）。"""
    response = await client.get("/api/market/realtime")
    assert response.status_code in (401, 403)
    response = await client.get("/api/market/realtime/zt-history")
    assert response.status_code in (401, 403)


@pytest.mark.asyncio
async def test_market_realtime_shape(client):
    """实时大盘聚合：响应 shape 稳定（收盘后/无缓存跑也过，内容不固定）。"""
    response = await client.get("/api/market/realtime", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert {"ok", "date", "data_date", "session", "session_label", "asof", "stale"} <= set(body.keys())
    assert body["session"] in ("pre", "open", "lunch", "post", "closed")
    # data_date=数据真实所属交易日（None=尚无带日期的数据源）；梯队/资金流各自带日期
    if body.get("data_date") is not None:
        assert body["data_date"] <= body["date"]      # 数据不可能来自未来
        assert body["data_date"] >= "2000-01-01"
    if body.get("zt"):
        assert body["zt"]["date"] <= body["date"].replace("-", "")
    if body.get("fflow", {}).get("date"):
        assert body["fflow"]["date"] <= body["date"]
    assert isinstance(body["indices_trend"], list)
    assert isinstance(body["senti_track"], list)
    assert isinstance(body["boards"], list)
    assert {"series", "latest"} <= set(body["fflow"].keys())


@pytest.mark.asyncio
async def test_market_zt_history(client):
    """连板高度历史：无数据返回空 days（非 5xx）。"""
    response = await client.get("/api/market/realtime/zt-history?days=30", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert {"days", "count"} <= set(body.keys())
    if body["count"]:
        row = body["days"][-1]
        assert {"date", "limit_up", "broken", "broken_rate", "max_lbc"} <= set(row.keys())


@pytest.mark.asyncio
async def test_archive_zt_daily_final_then_fallback(client):
    """日终梯队落库（离线，东财打桩）：

    1. 缓存是盘中快照，归档时重拉的收盘终值才是入库的（尾盘封板/炸板有出入）；
    2. 已有当日行 → 幂等跳过；
    3. 重拉失败 → 退回当日缓存；
    4. 重拉失败且缓存也不是当天的 → 不写，下个周期再试。
    """
    from datetime import datetime
    from unittest import mock
    from app.db.connection import get_sync_db
    from sqlalchemy import text
    from app import market_realtime as mrt

    db = get_sync_db()
    day = datetime(2026, 11, 27, 15, 10)
    d = day.date()
    intraday = {"date": "20261127",                     # 盘中快照：1 家涨停 / 1 家炸板
                "pool": [{"code": "300001", "name": "盘中", "lbc": 3, "fund": 1e8}],
                "broken_pool": [{"code": "000001", "name": "X"}]}
    final = {"date": "20261127",                        # 收盘终值：2 家涨停 / 1 家炸板
             "pool": [{"code": "300001", "name": "A", "lbc": 3, "fund": 1e8},
                      {"code": "600000", "name": "B", "lbc": 1, "fund": 2e8}],
             "broken_pool": [{"code": "000002", "name": "Y"}]}

    def cleanup():
        db.execute(text("DELETE FROM zt_pool_daily WHERE trade_date=:d"), {"d": d})
        db.commit()

    def counts():
        return db.execute(text(
            "SELECT limit_up, limit_down, broken, broken_rate, max_lbc "
            "FROM zt_pool_daily WHERE trade_date=:d"), {"d": d}).fetchone()

    try:
        cleanup()
        mrt._cache_put("breadth", {"limit_down": 2})
        with mock.patch.object(mrt, '_is_trade_day', lambda db_, x: True):
            mrt._cache_put("zt", dict(intraday))
            with mock.patch.object(mrt.em_quote, 'fetch_zt_pools', return_value=final) as fetch:
                assert mrt.archive_zt_daily(db, now=day) is True
                fetch.assert_called_once_with("20261127")
            row = counts()
            assert (row[0], row[1], row[2], row[4]) == (2, 2, 1, 3)   # 终值，不是盘中快照
            assert abs(float(row[3]) - 1 / 3) < 1e-3
            assert mrt.archive_zt_daily(db, now=day) is False          # 幂等
            cleanup()

            mrt._cache_put("zt", dict(intraday))
            with mock.patch.object(mrt.em_quote, 'fetch_zt_pools', side_effect=RuntimeError('em down')):
                assert mrt.archive_zt_daily(db, now=day) is True       # 退回当日缓存
            row = counts()
            assert (row[0], row[2]) == (1, 1)

            mrt._cache_put("zt", {**intraday, "date": "20261126"})
            with mock.patch.object(mrt.em_quote, 'fetch_zt_pools', side_effect=RuntimeError('em down')):
                assert mrt.archive_zt_daily(db, now=day) is False      # 缓存不是当天：放弃
    finally:
        cleanup()
        db.close()


@pytest.mark.asyncio
async def test_archive_zt_daily_catchup_on_non_trade_day(client):
    """补档（v3.31.0）：非交易日/重启错过 15:05 时，最近交易日的梯队档也能补上。

    旧行为保持：target=None 的调用在非交易日/15:05 前仍返回 False；
    _archive_catchup 用「最近交易日」做 target，幂等（已有行跳过）。
    rtmod 周期/竞价模块依赖该表，生产库曾因此整表为空。
    """
    from datetime import date, datetime
    from unittest import mock
    from app.db.connection import get_sync_db
    from sqlalchemy import text
    from app import market_realtime as mrt

    db = get_sync_db()
    sat = datetime(2026, 11, 28, 10, 0)          # 周六：非交易日
    friday = date(2026, 11, 27)
    final = {"date": "20261127",
             "pool": [{"code": "300001", "name": "A", "lbc": 3, "fund": 1e8}],
             "broken_pool": []}

    def cleanup():
        db.execute(text("DELETE FROM zt_pool_daily WHERE trade_date=:d"), {"d": friday})
        db.commit()

    def counts():
        return db.execute(text(
            "SELECT limit_up, max_lbc FROM zt_pool_daily WHERE trade_date=:d"
        ), {"d": friday}).fetchone()

    try:
        cleanup()
        with mock.patch.object(mrt, '_is_trade_day', lambda db_, x: False):
            # 旧行为保持：不带 target 的调用在非交易日直接放弃
            assert mrt.archive_zt_daily(db, now=sat) is False
            mrt._cache_put("breadth", {"limit_down": None})
            with mock.patch.object(mrt, '_last_trade_day_before', lambda db_, x: friday), \
                 mock.patch.object(mrt.em_quote, 'fetch_zt_pools', return_value=final) as fetch:
                assert mrt._archive_catchup(db, sat) is True
                fetch.assert_called_once_with("20261127")
            row = counts()
            assert (row[0], row[1]) == (1, 3)
            assert mrt._archive_catchup(db, sat) is False        # 幂等：已有行跳过
    finally:
        cleanup()
        db.close()


@pytest.mark.asyncio
async def test_market_realtime_gate_and_alerts(client):
    """批次三：realtime 响应含 gate（三源组合）与 alerts_today（时段无关的 shape 断言）。"""
    response = await client.get("/api/market/realtime", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    gate = body.get("gate")
    assert isinstance(gate, dict)
    assert gate["level"] in ("open", "caution", "closed")
    assert isinstance(gate["pass"], bool)
    assert isinstance(gate["reasons"], list) and gate["reasons"]
    assert {"market_gate", "regime", "sentiment"} <= set(gate["sources"].keys())
    assert isinstance(body.get("alerts_today"), list)
    if body["alerts_today"]:
        assert {"id", "kind", "level", "title", "time"} <= set(body["alerts_today"][0].keys())
        assert body["alerts_today"][0]["kind"].startswith("mk")


@pytest.mark.asyncio
async def test_market_sentiment_gate_key(client):
    """情绪仪表附带实时空仓闸门 gate 块（批次三）。"""
    response = await client.get("/api/market_sentiment", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert "gate" in body
    if body["gate"] is not None:
        assert body["gate"]["level"] in ("open", "caution", "closed")
