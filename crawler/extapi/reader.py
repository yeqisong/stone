"""外部接口调用日志的查询与统计（API 层薄壳只做参数与响应包装）。

目录在代码（catalog.py），日志在库（ext_api_call_log）；这里把两者联出：
- api_stats：近 7 天一次 GROUP BY 拿到每接口 24h/7d 调用量、错误数、最近调用
- catalog_payload：目录条目 + 统计 + 厂商/类型元数据（给目录页）
- query_logs：过滤 + 分页的原始日志（给日志页）
"""
import json

from sqlalchemy import text

from crawler.extapi.catalog import CATALOG_INDEX, CATEGORIES, VENDORS


def api_stats(db) -> dict:
    """{(vendor, api): {calls_24h, calls_7d, errors_7d, last_call_at}}，只统计近 7 天。"""
    rows = db.execute(text(
        "SELECT vendor, api, "
        "  COUNT(*) AS c7, "
        "  COUNT(*) FILTER (WHERE created_at > CURRENT_TIMESTAMP - INTERVAL '24 hours') AS c24, "
        "  COUNT(*) FILTER (WHERE NOT ok) AS e7, "
        "  MAX(created_at) AS last_call "
        "FROM ext_api_call_log "
        "WHERE created_at > CURRENT_TIMESTAMP - INTERVAL '7 days' "
        "GROUP BY vendor, api")).fetchall()
    return {(r[0], r[1]): {'calls_7d': int(r[2]), 'calls_24h': int(r[3]),
                           'errors_7d': int(r[4]), 'last_call_at': str(r[5])[:19] if r[5] else None}
            for r in rows}


def catalog_payload(db) -> dict:
    """目录页载荷：厂商/类型元数据 + 条目（附统计）。"""
    stats = api_stats(db)
    entries = []
    for (vendor, api), meta in CATALOG_INDEX.items():
        st = stats.get((vendor, api), {})
        entries.append({**meta, **st})
    entries.sort(key=lambda e: (list(VENDORS).index(e['vendor']), e['api']))
    return {
        'vendors': {k: v['name'] for k, v in VENDORS.items()},
        'categories': CATEGORIES,
        'entries': entries,
    }


def query_logs(db, vendor: str = None, api: str = None, ok=None, q: str = None,
               page: int = 1, page_size: int = 50) -> dict:
    """调用日志：过滤 + 分页（COUNT + LIMIT/OFFSET，对齐 stock_fund_list 口径）。"""
    page = max(1, int(page))
    page_size = min(max(1, int(page_size)), 200)
    conds, params = [], {}
    if vendor:
        conds.append("vendor = :vendor")
        params['vendor'] = vendor
    if api:
        conds.append("api = :api")
        params['api'] = api
    if ok is not None:
        conds.append("ok = :ok")
        params['ok'] = bool(ok)
    if q:
        conds.append("(api ILIKE :q OR source ILIKE :q OR error ILIKE :q OR params::text ILIKE :q)")
        params['q'] = f'%{q}%'
    where = (" WHERE " + " AND ".join(conds)) if conds else ""

    total = db.execute(text(
        "SELECT COUNT(*) FROM ext_api_call_log" + where), params).scalar() or 0

    rows = db.execute(text(
        "SELECT id, vendor, api, ok, rows, duration_ms, params, error, source, created_at "
        "FROM ext_api_call_log" + where +
        " ORDER BY id DESC LIMIT :lim OFFSET :off"),
        {**params, 'lim': page_size, 'off': (page - 1) * page_size}).fetchall()
    items = []
    for r in rows:
        raw_params = r[6]
        if not isinstance(raw_params, dict):
            try:
                raw_params = json.loads(raw_params or '{}')
            except Exception:
                raw_params = {}
        items.append({
            'id': r[0], 'vendor': r[1], 'api': r[2], 'ok': bool(r[3]),
            'rows': r[4], 'duration_ms': r[5], 'params': raw_params,
            'error': r[7], 'source': r[8], 'created_at': str(r[9])[:19],
        })
    return {'items': items, 'total': int(total), 'page': page, 'page_size': page_size}
