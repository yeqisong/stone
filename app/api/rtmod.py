"""实时分析扩展模块 API（design/14 §12）：每个端点一个独立权限码，可分开授权。

GET /api/market/rtmod/cycle    → research.rtmod.cycle    情绪周期与涨停生态
GET /api/market/rtmod/auction  → research.rtmod.auction  昨日涨停股今日表现（竞价溢价）

注意：路由权限注册表（app/auth/route_permissions.py）里这两条**必须排在
`/api/market/.*` 前缀兜底之前**（解析按顺序首个命中生效），否则会被
research.market.view 截胡、分开授权失效。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.auth.auth import Principal, get_principal
from app.db.connection import get_sync_db

router = APIRouter(prefix="/market/rtmod", tags=["rtmod"])


@router.get("/cycle")
def get_rt_cycle(principal: Principal = Depends(get_principal)):
    """情绪周期档位（启发式）：连板高度趋势 / 晋级率 / 昨涨停溢价 / 炸板率。"""
    db = get_sync_db()
    try:
        from app.rt_modules import get_cycle
        return get_cycle(db)
    finally:
        db.close()


@router.get("/auction")
def get_rt_auction(principal: Principal = Depends(get_principal)):
    """昨日涨停股今日表现：竞价溢价 / 当前溢价 / 弱转强标记（腾讯免费快照）。"""
    db = get_sync_db()
    try:
        from app.rt_modules import get_auction
        return get_auction(db)
    finally:
        db.close()
