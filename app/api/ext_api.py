"""外部接口监控 API：接口目录（含统计）+ 调用日志查询。

权限节点 system.extapi.view（admin），路由规则见 app/auth/route_permissions.py。
目录单一事实源在 crawler/extapi/catalog.py（代码即目录），统计从 ext_api_call_log
GROUP BY 聚合；目录载荷模块级 TTL 缓存 60s（统计是重查询，页面轮询友好）。
"""
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from app.db.connection import get_sync_db
from crawler.extapi.reader import catalog_payload, query_logs

router = APIRouter(tags=["ext_api"])

_catalog_cache: dict = {'time': 0.0, 'data': None}
_CATALOG_TTL = 60.0

import time as _time


@router.get("/ext_api/catalog")
def get_ext_api_catalog():
    """接口目录：厂商×类型×条目 + 近 7 天统计（24h/7d 调量、错误数、最近调用）。"""
    now = _time.time()
    if _catalog_cache['data'] is not None and now - _catalog_cache['time'] < _CATALOG_TTL:
        return _catalog_cache['data']
    db = get_sync_db()
    try:
        data = catalog_payload(db)
        _catalog_cache['time'] = now
        _catalog_cache['data'] = data
        return data
    except Exception as e:
        raise HTTPException(500, f"目录查询失败: {str(e)[:200]}")
    finally:
        db.close()


@router.get("/ext_api/logs")
def list_ext_api_logs(vendor: str = None, api: str = None,
                      ok: bool = Query(None), q: str = None,
                      page: int = 1, page_size: int = 50):
    """调用日志：过滤（厂商/接口/成败/关键字）+ 分页。"""
    db = get_sync_db()
    try:
        return query_logs(db, vendor=vendor, api=api, ok=ok, q=q,
                          page=page, page_size=page_size)
    except Exception as e:
        raise HTTPException(500, f"日志查询失败: {str(e)[:200]}")
    finally:
        db.close()
