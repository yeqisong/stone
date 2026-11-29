"""个股详情 API — 最新策略信号 + 历史信号分页 + K线(含全部指标)。"""
import json
import math
import re
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
from fastapi import APIRouter, HTTPException, Query, Response, Depends
from loguru import logger
from sqlalchemy import text

from app.auth.auth import Principal, get_principal
from app.db.connection import get_sync_db
from app.api.pricing import hfq_to_raw_factors, raw_price
from strategy.indicators import bollinger_bands, rsi, macd

router = APIRouter(tags=["stock"])


def _real_close_map(db, code, dates):
    """信号日真实收盘（不复权）：price 列存后复权价（前瞻收益口径），展示层需真实价。"""
    ds = sorted({str(d)[:10] for d in dates if d})
    if not ds:
        return {}
    rows = db.execute(text(
        "SELECT trade_date, close FROM daily_quote "
        "WHERE stock_code=:c AND trade_date = ANY(CAST(:ds AS date[]))"
    ), {"c": code, "ds": ds}).fetchall()
    return {str(r[0])[:10]: (float(r[1]) if r[1] else None) for r in rows}


@router.get("/stock/{code}/detail")
def get_stock_detail(code: str, type: str = Query(None, description="证券类型: stock/index/etf，不传则自动检测")):
    """获取个股/指数/ETF 详情：最新行情 + 最新交易日策略信号 + 历史信号概览。"""
    db = get_sync_db()
    try:
        # 判断证券类型（优先用前端传入的 type，否则自动检测）
        if type:
            stype = type
        else:
            stype = db.execute(text(
                "SELECT stock_type FROM stock_master WHERE stock_code=:c ORDER BY CASE stock_type WHEN 'stock' THEN 1 WHEN 'etf' THEN 2 WHEN 'index' THEN 3 END LIMIT 1"
            ), {"c": code}).scalar()

        # 从 stock_master 获取名称（权威来源）
        stock_name = db.execute(text(
            "SELECT stock_name FROM stock_master WHERE stock_code=:c AND stock_type=:t"
        ), {"c": code, "t": stype or 'stock'}).scalar() or ""

        if stype == 'index':
            result = db.execute(text("""
                SELECT index_code as stock_code, trade_date,
                       open, high, low, close, close as close_hfq, volume, 0 as turnover, amount
                FROM index_daily_quote WHERE index_code=:c AND close > 0
                ORDER BY trade_date DESC LIMIT 1
            """), {"c": code})
        else:
            # 取最近一个有效收盘日：零价停牌行不能作为详情页「最新价」
            result = db.execute(text("""
                SELECT stock_code, trade_date, open, high, low, close, close_hfq,
                       volume, turnover, amount, stock_name
                FROM daily_quote WHERE stock_code=:c AND close > 0
                ORDER BY trade_date DESC LIMIT 1
            """), {"c": code})

        quote = result.fetchone()
        if not quote:
            raise HTTPException(status_code=404, detail=f"未找到 {code}")
        stock_name = stock_name or (getattr(quote, 'stock_name', None) or "")

        # 最新信号日期
        result = db.execute(text(
            "SELECT MAX(signal_date) FROM signal_history WHERE stock_code=:c"
        ), {"c": code})
        latest_signal_date = result.scalar()

        # 最新交易日的信号（放在页首）
        latest_signals = []
        if latest_signal_date:
            result = db.execute(text("""
                SELECT signal_date, direction, strength, strategy_name, reason, price,
                       suggested_action, combined_signal, source_strategies, preference
                FROM signal_history WHERE stock_code=:c AND signal_date=:d
                ORDER BY combined_signal DESC, strength DESC
            """), {"c": code, "d": str(latest_signal_date)})
            rc_map = _real_close_map(db, code, [latest_signal_date])
            fac = hfq_to_raw_factors(db, [(code, latest_signal_date)])
            factor = fac.get((code, str(latest_signal_date)[:10]))
            seen = set()
            for r in result.fetchall():
                # 同策略同日可能同时有买入/卖出（如 model_signal 的买入 top2% 与持仓退出），
                # 去重键必须带 direction，否则排序里 combined_signal=true 的买入会挤掉卖出。
                key = (r.strategy_name, r.direction)
                if key in seen:
                    continue
                seen.add(key)
                src = r.source_strategies
                if isinstance(src, str):
                    try:
                        src = json.loads(src)
                    except (json.JSONDecodeError, TypeError):
                        src = [src] if src else []
                price_hfq = float(r.price) if r.price else None
                latest_signals.append({
                    "signal_date": str(r.signal_date), "direction": r.direction,
                    "strength": r.strength, "strategy_name": r.strategy_name,
                    "reason": r.reason,
                    # 展示价统一真实价；后复权原值保留在 price_hfq 供比率计算
                    "price": raw_price(price_hfq, factor),
                    "price_hfq": price_hfq,
                    "real_price": rc_map.get(str(r.signal_date)[:10]),
                    "suggested_action": r.suggested_action or "",
                    "combined_signal": r.combined_signal,
                    "source_strategies": src or [],
                    "preference": r.preference or "balanced",
                })

        # 历史信号总数（无信号日期时 = 0）
        history_count = 0
        if latest_signal_date:
            history_count = db.execute(text(
                "SELECT COUNT(*) FROM signal_history WHERE stock_code=:c AND signal_date!=:d"
            ), {"c": code, "d": str(latest_signal_date)}).scalar() or 0

        # 基本面全字段（daily_basic 全部 + 申万行业 + 公司信息）
        fund_row = db.execute(text("""
            SELECT sf.pe_ttm, sf.pe, sf.pb_mrq, sf.ps, sf.ps_ttm, sf.roe,
                   sf.revenue_yoy, sf.profit_yoy, sf.dv_ratio, sf.dv_ttm,
                   sf.turnover_rate, sf.volume_ratio, sf.market_cap, sf.circ_mv,
                   sf.total_shares, sf.float_share, sf.free_share, sf.limit_status,
                   sm.industry_l1, sm.industry_l2,
                   sm.reg_capital, sm.employees, sm.main_business
            FROM stock_fundamentals sf
            LEFT JOIN (SELECT DISTINCT ON (stock_code) stock_code, industry_l1, industry_l2,
                              reg_capital, employees, main_business
                       FROM stock_master WHERE stock_type='stock') sm
                   ON sm.stock_code = sf.stock_code
            WHERE sf.stock_code = :c
        """), {"c": code}).fetchone()
        fundamentals = {}
        if fund_row:
            def F(i):
                try:
                    v = fund_row[i]
                    return float(v) if v is not None else None
                except (ValueError, TypeError):
                    return None
            l1 = fund_row[18] or ""
            l2 = fund_row[19] or ""
            fundamentals = {
                "industry": (l1 + " > " + l2) if (l1 and l2) else (l1 or l2),
                "industry_l1": l1, "industry_l2": l2,
                "pe_ttm": F(0), "pe": F(1), "pb_mrq": F(2), "ps": F(3), "ps_ttm": F(4),
                "roe": F(5), "revenue_yoy": F(6), "profit_yoy": F(7),
                "dv_ratio": F(8), "dv_ttm": F(9), "turnover_rate": F(10),
                "volume_ratio": F(11), "market_cap": F(12), "circ_mv": F(13),
                "total_shares": F(14), "float_share": F(15), "free_share": F(16),
                "limit_status": int(fund_row[17]) if fund_row[17] is not None else None,
                "reg_capital": float(fund_row[20]) if fund_row[20] else None,
                "employees": int(fund_row[21]) if fund_row[21] else None,
                "main_business": (fund_row[22] or "") if fund_row[22] else "",
            }

        return {
            "stock_code": code,
            "stock_name": stock_name,
            "latest_trade_date": str(quote.trade_date),
            "open": float(quote.open) if quote.open else 0,
            "high": float(quote.high) if quote.high else 0,
            "low": float(quote.low) if quote.low else 0,
            "close": float(quote.close) if quote.close else 0,
            "close_hfq": float(quote.close_hfq) if quote.close_hfq else None,
            "volume": quote.volume,
            "turnover": float(quote.turnover) if quote.turnover else None,
            "amount": float(quote.amount) if quote.amount else None,
            "latest_signals": latest_signals,
            "history_count": history_count,
            "latest_signal_date": str(latest_signal_date) if latest_signal_date else None,
            "fundamentals": fundamentals,
        }
    finally:
        db.close()


@router.get("/stock/{code}/history")
def get_stock_history(
    code: str, page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=5, le=50),
):
    """获取个股历史策略信号（分页，不含最新交易日）。"""
    db = get_sync_db()
    try:
        result = db.execute(text(
            "SELECT MAX(signal_date) FROM signal_history WHERE stock_code=:c"
        ), {"c": code})
        latest_date = result.scalar()

        offset = (page - 1) * page_size
        if latest_date:
            result = db.execute(text("""
                SELECT signal_date, direction, strength, strategy_name, reason, price,
                       suggested_action, combined_signal, source_strategies, preference
                FROM signal_history WHERE stock_code=:c AND signal_date!=:d
                ORDER BY signal_date DESC
                LIMIT :l OFFSET :o
            """), {"c": code, "d": str(latest_date),
                   "l": page_size, "o": offset})
        else:
            result = db.execute(text("""
                SELECT signal_date, direction, strength, strategy_name, reason, price,
                       suggested_action, combined_signal, source_strategies, preference
                FROM signal_history WHERE stock_code=:c
                ORDER BY signal_date DESC
                LIMIT :l OFFSET :o
            """), {"c": code, "l": page_size, "o": offset})

        sig_rows = result.fetchall()
        rc_map = _real_close_map(db, code, [r.signal_date for r in sig_rows])
        signals = []
        for r in sig_rows:
            src = r.source_strategies
            if isinstance(src, str):
                try:
                    src = json.loads(src)
                except (json.JSONDecodeError, TypeError):
                    src = [src] if src else []
            signals.append({
                "signal_date": str(r.signal_date), "direction": r.direction,
                "strength": r.strength, "strategy_name": r.strategy_name,
                "reason": r.reason, "price": float(r.price) if r.price else 0,
                "real_price": rc_map.get(str(r.signal_date)[:10]),
                "suggested_action": r.suggested_action or "",
                "combined_signal": r.combined_signal,
                "source_strategies": src or [],
                "preference": r.preference or "balanced",
            })

        if latest_date:
            total = db.execute(text(
                "SELECT COUNT(*) FROM signal_history WHERE stock_code=:c AND signal_date!=:d"
            ), {"c": code, "d": str(latest_date)}).scalar() or 0
        else:
            total = db.execute(text(
                "SELECT COUNT(*) FROM signal_history WHERE stock_code=:c"
            ), {"c": code}).scalar() or 0

        return {
            "page": page, "page_size": page_size,
            "total": total, "total_pages": (total + page_size - 1) // page_size,
            "signals": signals,
        }
    finally:
        db.close()


@router.get("/stock/{code}/kline")
def get_stock_kline(
    code: str, days: int = Query(120, ge=30, le=10000),
    adjust: str = Query("none", description="复权: none=不复权, qfq=前复权, hfq=后复权"),
    period: str = Query("day", description="周期: day=日, week=周, month=月（指标按聚合后序列计算）"),
    type: str = Query(None, description="证券类型: stock/index/etf"),
):
    """获取 K线 + 技术指标。支持切换复权类型。支持个股/指数/ETF。"""
    db = get_sync_db()
    try:
        # 判断证券类型（优先用前端传入的 type）
        if type:
            stype = type
        else:
            stype = db.execute(text(
                "SELECT stock_type FROM stock_master WHERE stock_code=:c ORDER BY CASE stock_type WHEN 'stock' THEN 1 WHEN 'etf' THEN 2 WHEN 'index' THEN 3 END LIMIT 1"
            ), {"c": code}).scalar()

        stock_name = ''
        if stype == 'index':
            # 指数：从 index_daily_quote 获取（无复权概念），days 限制最近 N 个交易日。
            # 表里没有 turnover 列（查询它曾整接口 500，详情页沪深300 基准被 allSettled
            # 静默吞掉）；下游聚合与载荷都是 getattr/g('turnover') 取值，缺列安全落到 None
            result = db.execute(text("""
                SELECT trade_date, open, high, low, close, volume, amount
                FROM index_daily_quote WHERE index_code=:c
                ORDER BY trade_date DESC LIMIT :days
            """), {"c": code, "days": days})
            rows = list(reversed(result.fetchall()))
            # 早期指数只有收盘价，open/high/low 是 PostgreSQL NaN；JSON 不能序列化 NaN，
            # 且日 K 没有 OHLC 也画不出来。过滤掉这些行（000300 从 2005-01 起有完整 OHLC）。
            rows = [r for r in rows
                    if all(math.isfinite(float(r[i])) for i in (1, 2, 3, 4))]
        else:
            # 个股/ETF：从 daily_quote 获取（支持复权），days 限制最近 N 个交易日
            # 列名来自白名单映射，安全；用两层 SQL 避免 f-string 注入风险。
            # 注意：daily_quote 的 open/high/low 只有不复权原值，close_hfq/close_qfq
            # 也只存收盘价。若只替换 close，K 线会画出「开盘 1395 / 收盘 12193」这种
            # 巨阳线。这里按 adj_close/raw_close 的比例同步缩放 OHLC。
            col = {"none": "close", "qfq": "close_qfq", "hfq": "close_hfq"}.get(adjust, "close")
            adj_param = f"COALESCE(NULLIF({col}, 0), close)"  # col 仅来自白名单 dict，安全
            result = db.execute(text(f"""
                SELECT trade_date, open, high, low, close,
                       {adj_param} as adj_close, volume, amount, turnover, stock_name
                FROM daily_quote WHERE stock_code=:c AND close > 0
                ORDER BY trade_date DESC LIMIT :days
            """), {"c": code, "days": days})
            rows = list(reversed(result.fetchall()))
            stock_name = (getattr(rows[0], 'stock_name', '') if rows else '') or ''
            if adjust in ('qfq', 'hfq'):
                fixed = []
                for r in rows:
                    raw = float(r.close) if r.close else 0.0
                    adj = float(r.adj_close) if r.adj_close else raw
                    ratio = (adj / raw) if raw > 0 and adj > 0 else 1.0
                    fixed.append({
                        'trade_date': r.trade_date,
                        'open': float(r.open) * ratio, 'high': float(r.high) * ratio,
                        'low': float(r.low) * ratio, 'close': adj,
                        'volume': r.volume, 'amount': r.amount, 'turnover': r.turnover,
                    })
                rows = fixed
        if not rows:
            raise HTTPException(status_code=404, detail=f"未找到 {code}")

        # ── 周期聚合（week/month）：OHLC 合成（开=首/高=最高/低=最低/收=末），量额求和，
        # 换手均值；指标（BOLL/RSI/MACD）按聚合后序列计算，长周期口径更正确
        if period in ('week', 'month'):
            def gv(r, k):
                return r.get(k) if isinstance(r, dict) else getattr(r, k, None)
            df = pd.DataFrame([{
                'date': str(gv(r, 'trade_date')), 'open': float(gv(r, 'open')),
                'high': float(gv(r, 'high')), 'low': float(gv(r, 'low')),
                'close': float(gv(r, 'close')),
                'volume': int(gv(r, 'volume') or 0),
                'amount': float(gv(r, 'amount')) if gv(r, 'amount') else 0.0,
                'turnover': float(gv(r, 'turnover')) if gv(r, 'turnover') else None,
            } for r in rows])
            ts = pd.to_datetime(df['date'])
            if period == 'week':
                df['_key'] = ts.dt.strftime('%G-%V')       # ISO 周（周四周起点语义由 %G/%V 保证）
            else:
                df['_key'] = ts.dt.strftime('%Y-%m')
            agg = df.groupby('_key', sort=False).agg(
                date=('date', 'last'), open=('open', 'first'), high=('high', 'max'),
                low=('low', 'min'), close=('close', 'last'),
                volume=('volume', 'sum'), amount=('amount', 'sum'),
                turnover=('turnover', 'mean')).reset_index(drop=True)
            # 全 None 的组（指数无 turnover 列 / 整周停牌）mean 出 NaN——NaN 是真值，
            # 会绕过载荷里的 falsy 守卫，最终被 JSON 渲染的 allow_nan=False 炸成整响应 500
            agg['turnover'] = agg['turnover'].where(agg['turnover'].notna(), None)
            rows = agg.to_dict('records')

        closes = pd.Series([float(r['close'] if isinstance(r, dict) else r.close) for r in rows])
        dates = [str((r.get('trade_date') or r.get('date')) if isinstance(r, dict) else r.trade_date)
                 for r in rows]
        mid, upper, lower, bw = bollinger_bands(closes)
        rsi_vals = rsi(closes)
        dif, dea, macd_bar = macd(closes)

        kline = []
        for i, r in enumerate(rows):
            is_dict = isinstance(r, dict)
            g = (lambda k: r.get(k) if is_dict else getattr(r, k, None))
            kline.append({
                "trade_date": dates[i],
                "open": float(r['open'] if is_dict else r.open), "high": float(r['high'] if is_dict else r.high),
                "low": float(r['low'] if is_dict else r.low), "close": float(r['close'] if is_dict else r.close),
                "volume": int(r['volume'] if is_dict else r.volume),
                "amount": float(g('amount')) if g('amount') else None,
                "turnover": float(g('turnover')) if g('turnover') else None,
                "boll_mid": round(float(mid.iloc[i]), 2) if not pd.isna(mid.iloc[i]) else None,
                "boll_upper": round(float(upper.iloc[i]), 2) if not pd.isna(upper.iloc[i]) else None,
                "boll_lower": round(float(lower.iloc[i]), 2) if not pd.isna(lower.iloc[i]) else None,
                "rsi": round(float(rsi_vals.iloc[i]), 1) if not pd.isna(rsi_vals.iloc[i]) else None,
                "dif": round(float(dif.iloc[i]), 3) if not pd.isna(dif.iloc[i]) else None,
                "dea": round(float(dea.iloc[i]), 3) if not pd.isna(dea.iloc[i]) else None,
                "macd_bar": round(float(macd_bar.iloc[i]), 3) if not pd.isna(macd_bar.iloc[i]) else None,
            })
        return {"stock_code": code, "stock_name": stock_name or code, "kline": kline}
    finally:
        db.close()


# ── 信号效果追踪 ──

@router.get("/signal/stats")
def get_signal_stats(days: int = Query(90, ge=30, le=365),
                     model_version: str = Query('active', description="active=当前ACTIVE模型 / all=全部 / 具体版本号")):
    """信号效果统计：胜率、平均收益、趋势、行业分布。默认只统计当前 ACTIVE 模型。"""
    db = get_sync_db()
    try:
        min_date = "CURRENT_DATE - :days * INTERVAL '1 day'"
        version_filter = ""
        vparams = {}
        if model_version == 'active':
            version_filter = " AND model_version = (SELECT version FROM model_versions WHERE status='ACTIVE' ORDER BY activated_at DESC NULLS LAST LIMIT 1)"
        elif model_version != 'all':
            version_filter = " AND model_version = :mv"
            vparams = {"mv": model_version}
        # 本统计只评估买入信号：卖出信号的 actual_return 是信号后跌幅，
        # 按买入胜率口径计入会反向扭曲模型效果
        dir_filter = " AND direction='buy'"
        sh_dir_filter = " AND sh.direction='buy'"

        # 总览
        overview = db.execute(text(f"""
            SELECT COUNT(*) as total,
                   COUNT(*) FILTER (WHERE status='closed') as closed,
                   COUNT(*) FILTER (WHERE status IS NULL) as open_sigs,
                   COUNT(*) FILTER (WHERE status='closed' AND actual_return > 0) as wins,
                   AVG(actual_return) FILTER (WHERE status='closed') as avg_ret,
                   AVG(forward_5d_return) as avg_f5d,
                   AVG(forward_10d_return) as avg_f10d,
                   AVG(forward_20d_return) as avg_f20d
            FROM signal_history
            WHERE strategy_name='model_signal'{dir_filter} AND signal_date >= {min_date}{version_filter}
        """), {**{"days": days}, **vparams}).fetchone()

        total = overview.total or 0
        closed = overview.closed or 0
        wins = overview.wins or 0

        # 跟踪中浮动：未了结信号按每只股票最新后复权收盘计算浮动收益
        # （signal_history.price 与 daily_quote.close_hfq 同为后复权口径，比值即收益；
        #   到期定性要等 5/10/20 交易日，浮动让用户在等待期内看到逐日进展）
        float_rows = db.execute(text(f"""
            WITH codes AS (
                SELECT DISTINCT stock_code FROM signal_history
                WHERE strategy_name='model_signal'{dir_filter} AND status IS DISTINCT FROM 'closed'
                  AND signal_date >= {min_date}{version_filter}),
            lp AS (
                SELECT DISTINCT ON (q.stock_code) q.stock_code, q.close_hfq AS last_px
                FROM daily_quote q JOIN codes c ON c.stock_code = q.stock_code
                ORDER BY q.stock_code, q.trade_date DESC)
            SELECT sh.signal_date,
                   AVG(lp.last_px / NULLIF(sh.price, 0) - 1) AS avg_float,
                   COUNT(*) AS n_open
            FROM signal_history sh JOIN lp ON lp.stock_code = sh.stock_code
            WHERE sh.strategy_name='model_signal'{sh_dir_filter} AND sh.status IS DISTINCT FROM 'closed'
              AND sh.signal_date >= {min_date}{version_filter}
            GROUP BY sh.signal_date ORDER BY sh.signal_date
        """), {**{"days": days}, **vparams}).fetchall()
        # 总浮动 = 按未了结信号数加权的平均（避免逐日均值再平均的偏差）
        _w = sum(r[2] or 0 for r in float_rows)
        float_avg = (sum((r[1] or 0) * r[2] for r in float_rows) / _w) if _w else None
        float_map = {str(r[0]): (round(float(r[1]), 4) if r[1] is not None else None) for r in float_rows}
        # 浮动涨跌家数（未了结信号当前价 vs 信号价）
        fud = db.execute(text(f"""
            WITH codes AS (
                SELECT DISTINCT stock_code FROM signal_history
                WHERE strategy_name='model_signal'{dir_filter} AND status IS DISTINCT FROM 'closed'
                  AND signal_date >= {min_date}{version_filter}),
            lp AS (
                SELECT DISTINCT ON (q.stock_code) q.stock_code, q.close_hfq AS last_px
                FROM daily_quote q JOIN codes c ON c.stock_code = q.stock_code
                ORDER BY q.stock_code, q.trade_date DESC)
            SELECT COUNT(*) FILTER (WHERE lp.last_px > sh.price),
                   COUNT(*) FILTER (WHERE lp.last_px < sh.price)
            FROM signal_history sh JOIN lp ON lp.stock_code = sh.stock_code
            WHERE sh.strategy_name='model_signal'{sh_dir_filter} AND sh.status IS DISTINCT FROM 'closed'
              AND sh.signal_date >= {min_date}{version_filter}
        """), {**{"days": days}, **vparams}).fetchone()

        # 每日趋势
        daily = db.execute(text(f"""
            SELECT signal_date,
                   COUNT(*) as cnt,
                   COUNT(*) FILTER (WHERE status='closed' AND actual_return > 0) * 1.0 /
                     NULLIF(COUNT(*) FILTER (WHERE status='closed'), 0) as win_rate
            FROM signal_history
            WHERE strategy_name='model_signal'{dir_filter} AND signal_date >= {min_date}{version_filter}
            GROUP BY signal_date ORDER BY signal_date
        """), {**{"days": days}, **vparams}).fetchall()
        daily_trend = [{"date": str(r[0]), "signals": r[1],
                        "win_rate": round(float(r[2]), 3) if r[2] is not None else None,
                        "avg_float": float_map.get(str(r[0]))} for r in daily]

        # 收益分布
        dist = db.execute(text(f"""
            SELECT width_bucket(actual_return, -0.15, 0.15, 10) as bucket, COUNT(*)
            FROM signal_history
            WHERE strategy_name='model_signal'{dir_filter} AND status='closed'
              AND actual_return IS NOT NULL AND signal_date >= {min_date}{version_filter}
            GROUP BY bucket ORDER BY bucket
        """), {**{"days": days}, **vparams}).fetchall()
        buckets = [round(-0.15 + 0.03 * i, 2) for i in range(11)]
        counts = [0] * 11
        for r in dist:
            if r[0] and 1 <= r[0] <= 11:
                counts[r[0] - 1] = r[1]
        distribution = {"buckets": [f"{b:.0%}" for b in buckets], "counts": counts}

        # 按行业（申万二级，替代已废弃的 fundamentals.industry）
        industry = db.execute(text(f"""
            SELECT sm.industry_l2,
                   COUNT(*) as signals,
                   COUNT(*) FILTER (WHERE sh.status='closed') as closed_n,
                   COUNT(*) FILTER (WHERE sh.status='closed' AND sh.actual_return > 0) * 1.0 /
                     NULLIF(COUNT(*) FILTER (WHERE sh.status='closed'), 0) as win_rate,
                   AVG(sh.actual_return) FILTER (WHERE sh.status='closed') as avg_ret
            FROM signal_history sh
            LEFT JOIN stock_master sm ON sm.stock_code = sh.stock_code AND sm.stock_type = 'stock'
            WHERE sh.strategy_name='model_signal'{sh_dir_filter} AND sh.signal_date >= {min_date}{version_filter}
            GROUP BY sm.industry_l2 HAVING COUNT(*) >= 5
            ORDER BY signals DESC LIMIT 15
        """), {**{"days": days}, **vparams}).fetchall()
        # closed=已了结样本数：胜率/均收益只算了结信号，单样本时 100% 胜率需有了结数才不被误读
        by_industry = [{"industry": r[0] or "未分类", "signals": r[1], "closed": r[2],
                        "win_rate": round(float(r[3]), 3) if r[3] is not None else None,
                        "avg_return": round(float(r[4]), 4) if r[4] is not None else None} for r in industry]

        # Top 个股
        top_stocks = db.execute(text(f"""
            SELECT sh.stock_code, sh.stock_name,
                   COUNT(*) as signals,
                   COUNT(*) FILTER (WHERE sh.status='closed') as closed_n,
                   COUNT(*) FILTER (WHERE sh.status='closed' AND sh.actual_return > 0) * 1.0 /
                     NULLIF(COUNT(*) FILTER (WHERE sh.status='closed'), 0) as win_rate,
                   AVG(sh.actual_return) FILTER (WHERE sh.status='closed') as avg_ret
            FROM signal_history sh
            WHERE sh.strategy_name='model_signal'{sh_dir_filter} AND sh.signal_date >= {min_date}{version_filter}
            GROUP BY sh.stock_code, sh.stock_name HAVING COUNT(*) >= 3
            ORDER BY signals DESC LIMIT 20
        """), {**{"days": days}, **vparams}).fetchall()
        top = [{"stock_code": r[0], "stock_name": r[1], "signals": r[2], "closed": r[3],
                "win_rate": round(float(r[4]), 3) if r[4] is not None else None,
                "avg_return": round(float(r[5]), 4) if r[5] is not None else None} for r in top_stocks]

        used_version = model_version
        if model_version == 'active':
            used_version = db.execute(text(
                "SELECT version FROM model_versions WHERE status='ACTIVE' ORDER BY activated_at DESC NULLS LAST LIMIT 1"
            )).scalar()
        return {
            "days": days,
            "model_version": used_version,
            "overview": {
                "total": total, "closed": closed, "open": overview.open_sigs or 0,
                "wins": wins,
                # 无已了结/无到期样本时返回 null（前端渲染 —），
                # 返回 0 会被误读为「0% 胜率 / 0 收益」
                "win_rate": round(wins / closed, 3) if closed else None,
                "avg_return": round(float(overview.avg_ret), 4) if overview.avg_ret is not None else None,
                "avg_forward_5d": round(float(overview.avg_f5d), 4) if overview.avg_f5d is not None else None,
                "avg_forward_10d": round(float(overview.avg_f10d), 4) if overview.avg_f10d is not None else None,
                "avg_forward_20d": round(float(overview.avg_f20d), 4) if overview.avg_f20d is not None else None,
                "avg_float_return": round(float(float_avg), 4) if float_avg is not None else None,
                "float_up": fud[0] or 0, "float_down": fud[1] or 0,
            },
            "daily_trend": daily_trend,
            "return_distribution": distribution,
            "by_industry": by_industry,
            "top_stocks": top,
        }
    finally:
        db.close()


# ── PE 历史数据（从本地 stock_fundamentals_history 表读取） ──

@router.get("/stock/{code}/pe_history")
def get_stock_pe_history(code: str):
    """获取个股历史 PE/PB/ROE 时序数据（从本地表读取）。"""
    db = get_sync_db()
    try:
        result = db.execute(text("""
            SELECT report_date, pe_ttm, pb_mrq, roe
            FROM stock_fundamentals_history
            WHERE stock_code = :c
            ORDER BY report_date ASC
        """), {"c": code})
        rows = result.fetchall()
        if not rows:
            return {"stock_code": code, "pe_data": []}

        all_data = []
        pe_vals = []
        for r in rows:
            pe = float(r[1]) if r[1] else None
            pb = float(r[2]) if r[2] else None
            roe = float(r[3]) if r[3] else None
            if pe: pe_vals.append(pe)
            report_date = str(r[0])[:10]  # 完整日期：日度行显示交易日，季度行显示报告期
            all_data.append({"date": report_date, "pe_ttm": pe, "pb_mrq": pb, "roe": roe})

        # 计算分位数：先排序再 searchsorted，避免历史长序列的 O(n²)
        import numpy as np
        if pe_vals:
            arr = np.sort(np.asarray(pe_vals, dtype=float))
            n = len(arr)
            for d in all_data:
                if d["pe_ttm"]:
                    pct = np.searchsorted(arr, d["pe_ttm"], side='right') / n * 100
                    d["pe_percentile"] = round(float(pct), 1)

        return {"stock_code": code, "data": all_data}
    finally:
        db.close()


@router.get("/stock/{code}/moneyflow")
def get_stock_moneyflow(code: str, days: int = Query(7000, ge=20, le=7000)):
    """主力资金流（元）：net_main=超大单+大单净流入，net_total=全单净额。

    详情页资金流图数据源；stock_moneyflow 2010 起全量（v3.8 回补）。
    """
    db = get_sync_db()
    try:
        rows = db.execute(text("""
            SELECT trade_date,
                   (COALESCE(buy_elg_amt,0) - COALESCE(sell_elg_amt,0))
                 + (COALESCE(buy_lg_amt,0)  - COALESCE(sell_lg_amt,0)) AS net_main,
                   COALESCE(net_mf_amt, 0) AS net_total
            FROM stock_moneyflow WHERE stock_code=:c
            ORDER BY trade_date DESC LIMIT :days
        """), {"c": code, "days": days}).fetchall()
        rows.reverse()
        return {"data": [{"date": str(r[0]), "net_main": float(r[1] or 0),
                          "net_total": float(r[2] or 0)} for r in rows]}
    finally:
        db.close()


@router.get("/stock/{code}/signals")
def get_stock_signals(code: str, days: int = Query(1095, ge=30, le=3650)):
    """该股模型信号史（signal_history 已存前瞻收益），供 K 线信号回看叠加。

    价格口径：price=真实价（展示用），price_hfq=后复权价（signal_history 原值，
    供比率/前瞻收益计算）；换算统一走 app.api.pricing。
    """
    db = get_sync_db()
    try:
        rows = db.execute(text("""
            SELECT signal_date, direction, price, predict_score,
                   predict_10d_return, forward_5d_return, forward_10d_return,
                   forward_20d_return, status, close_reason, model_version
            FROM signal_history
            WHERE stock_code=:c AND strategy_name='model_signal'
              AND signal_date >= CURRENT_DATE - :days * INTERVAL '1 day'
            ORDER BY signal_date DESC
        """), {"c": code, "days": days}).fetchall()
        fac = hfq_to_raw_factors(db, [(code, r[0]) for r in rows])
        data = []
        for r in rows:
            price_hfq = float(r[2]) if r[2] else None
            data.append({
                "date": str(r[0]), "direction": r[1],
                # 展示价统一真实价；后复权原值保留供比率计算
                "price": raw_price(price_hfq, fac.get((code, str(r[0])[:10]))),
                "price_hfq": price_hfq,
                "score": float(r[3]) if r[3] is not None else None,
                "pred_10d": float(r[4]) if r[4] is not None else None,
                "f5d": float(r[5]) if r[5] is not None else None,
                "f10d": float(r[6]) if r[6] is not None else None,
                "f20d": float(r[7]) if r[7] is not None else None,
                "status": r[8], "close_reason": r[9], "model": r[10],
            })
        return {"data": data}
    finally:
        db.close()


@router.get("/stock/{code}/margin")
def get_stock_margin(code: str, days: int = Query(7000, ge=20, le=7000)):
    """两融余额（元）：fin=融资余额，total=两融合计。供详情页两融趋势图。"""
    db = get_sync_db()
    try:
        rows = db.execute(text("""
            SELECT trade_date, fin_amount, total_amount
            FROM stock_margin_detail WHERE stock_code=:c
            ORDER BY trade_date DESC LIMIT :days
        """), {"c": code, "days": days}).fetchall()
        rows.reverse()
        return {"data": [{"date": str(r[0]), "fin": float(r[1] or 0),
                          "total": float(r[2] or 0)} for r in rows]}
    finally:
        db.close()


@router.get("/stock/{code}/top_list")
def get_stock_toplist(code: str, days: int = Query(3650, ge=30, le=7300)):
    """龙虎榜上榜史（2014 起），供 K 线标记叠加。net_amount 单位元。"""
    db = get_sync_db()
    try:
        rows = db.execute(text("""
            SELECT trade_date, reason, net_amount, pct_chg, close
            FROM stock_top_list WHERE stock_code=:c
              AND trade_date >= CURRENT_DATE - :days * INTERVAL '1 day'
            ORDER BY trade_date DESC
        """), {"c": code, "days": days}).fetchall()
        return {"data": [{
            "date": str(r[0]), "reason": r[1] or '',
            "net": float(r[2]) if r[2] is not None else None,
            "pct": float(r[3]) if r[3] is not None else None,
            "close": float(r[4]) if r[4] is not None else None,
        } for r in rows]}
    finally:
        db.close()


@router.get("/stock/{code}/chip")
def get_stock_chip(code: str, days: int = Query(7000, ge=250, le=7000),
                   buckets: int = Query(36, ge=10, le=120),
                   decay: bool = Query(True, description="按换手率每日折旧（真实筹码近似）；false=纯成交量分布")):
    """成交量价格分布（筹码近似）：价格按前复权口径（close_hfq × 现价/最新close_hfq）
    把历史成交映射到现价尺度，跨除权可比。

    decay=true（默认）：逐日 残留量×(1-换手率) + 当日成交量入桶——越久远的
    成交权重越低，更接近真实持仓成本分布；decay=false 为无衰减的纯成交量
    分布（历史成交同权重）。返回分桶 + 现价 + 获利盘占比（现价之下占比）。
    价格口径铁律：展示尺度是「现价口径的前复权价」，不是原始历史价。
    """
    db = get_sync_db()
    try:
        rows = db.execute(text("""
            SELECT trade_date, close, close_hfq, volume, turnover FROM daily_quote
            WHERE stock_code=:c AND close > 0 AND close_hfq > 0 AND volume > 0
            ORDER BY trade_date DESC LIMIT :days
        """), {"c": code, "days": days}).fetchall()
        rows.reverse()
        if len(rows) < 30:
            return {"buckets": [], "current": None, "profit_ratio": None}
        date_from, date_to = str(rows[0][0])[:10], str(rows[-1][0])[:10]
        last_close, last_hfq = float(rows[-1][1]), float(rows[-1][2])
        scale = last_close / last_hfq
        prices = [float(r[2]) * scale for r in rows]
        vols = [float(r[3]) for r in rows]
        lo, hi = min(prices), max(prices)
        width = (hi - lo) / buckets or 1.0
        bidx = [min(buckets - 1, int((p - lo) / width)) for p in prices]
        agg = [0.0] * buckets
        if decay:
            # 换手衰减：每日存量 ×(1-当日换手率)，再注入当日量——换手 100% 时
            # 旧筹码全部换手（按 [0,0.99] 截断防负）；turnover 库存为百分数
            for i, r in enumerate(rows):
                tr = min(max(float(r[4] or 0) / 100.0, 0.0), 0.99)
                keep = 1.0 - tr
                agg = [a * keep for a in agg]
                agg[bidx[i]] += vols[i]
        else:
            for i in range(len(rows)):
                agg[bidx[i]] += vols[i]
        total = sum(agg) or 1.0
        below = sum(agg[j] for j in range(buckets)
                    if lo + (j + 0.5) * width <= last_close)
        return {
            "buckets": [{"price": round(lo + (i + 0.5) * width, 2), "vol": round(agg[i], 0)}
                        for i in range(buckets)],
            "current": round(last_close, 2),
            "profit_ratio": round(below / total, 4),
            "date_from": date_from,
            "date_to": date_to,
            "decay": bool(decay),
        }
    finally:
        db.close()


@router.get("/stock/{code}/xueqiu")
def get_stock_xueqiu(code: str, days: int = Query(7, ge=1, le=30),
                     limit: int = Query(10, ge=1, le=30)):
    """雪球讨论聚合（design/06）：今日帖数 + 7 日标记帖占比/互动量 + 热帖精选 + LLM 情绪。

    mark 语义（看涨/看跌）未确认（design/06 §9.6），此处只做中性"标记帖"计数，
    不染色不定向；**情绪方向改由 LLM 打分给出**（xueqiu_sentiment，design/06 §9.10，
    已修「反驳/质疑型」误判），mark 保持中性展示。
    热帖排序：like + reply×3（回复权重高 = 讨论热度）。

    sentiment 为近 days 天已打分帖的构成与逐日净分（旧→新，供前端迷你趋势）。
    只覆盖已打分帖——打分是 02:00 夜间任务且按热度取，故当日早期可能为空。
    """
    db = get_sync_db()
    try:
        today_count = db.execute(text(
            "SELECT COUNT(*) FROM xueqiu_status WHERE code=:c AND created_at >= "
            "date_trunc('day', CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Shanghai') "
            "AT TIME ZONE 'Asia/Shanghai'"), {"c": code}).scalar() or 0
        mark_row = db.execute(text(
            "SELECT COUNT(*), SUM(CASE WHEN mark != 0 THEN 1 ELSE 0 END), "
            "COALESCE(SUM(like_count + reply_count + retweet_count), 0) FROM xueqiu_status "
            "WHERE code=:c AND created_at >= CURRENT_TIMESTAMP - make_interval(days => :d)"),
            {"c": code, "d": str(days)}).fetchone()
        n7, marked7, inter7 = (mark_row[0] or 0, mark_row[1] or 0, int(mark_row[2] or 0))
        rows = db.execute(text(
            "SELECT s.created_at, s.source, s.mark, s.like_count, s.reply_count, s.text_clean, "
            "       se.sentiment, se.reason "
            "FROM xueqiu_status s "
            "LEFT JOIN xueqiu_sentiment se ON se.status_id = s.status_id "
            "WHERE s.code=:c AND s.created_at >= CURRENT_TIMESTAMP - "
            "(:d || ' days')::interval AND COALESCE(s.text_clean, '') != '' "
            "ORDER BY s.like_count + s.reply_count * 3 DESC LIMIT :l"),
            {"c": code, "d": str(days), "l": limit}).fetchall()
        hot = [{"created_at": str(r[0])[:16], "source": r[1], "mark": r[2],
                "like_count": r[3], "reply_count": r[4], "text": r[5],
                "sentiment": r[6], "reason": r[7]} for r in rows]

        # LLM 情绪构成（design/06 §9.10）：只统计已打分帖；逐日给净分供迷你趋势
        srows = db.execute(text("""
            SELECT (s.created_at AT TIME ZONE 'Asia/Shanghai')::date AS d, COUNT(*),
                   SUM(CASE WHEN se.sentiment = 1  THEN 1 ELSE 0 END),
                   SUM(CASE WHEN se.sentiment = 0  THEN 1 ELSE 0 END),
                   SUM(CASE WHEN se.sentiment = -1 THEN 1 ELSE 0 END)
            FROM xueqiu_sentiment se JOIN xueqiu_status s USING (status_id)
            WHERE s.code=:c AND s.created_at >= CURRENT_TIMESTAMP - make_interval(days => :d)
            GROUP BY 1 ORDER BY 1"""), {"c": code, "d": str(days)}).fetchall()
        scored = sum(int(r[1]) for r in srows)
        bull = sum(int(r[2]) for r in srows)
        neutral = sum(int(r[3]) for r in srows)
        bear = sum(int(r[4]) for r in srows)
        daily = [{"d": str(r[0])[5:], "n": int(r[1]),
                  "net": round((int(r[2]) - int(r[4])) / int(r[1]), 3)} for r in srows]
        sentiment = {"scored": scored, "bull": bull, "neutral": neutral, "bear": bear,
                     "net": round((bull - bear) / scored, 3) if scored else None,
                     "daily": daily}

        return {"today_count": today_count, "count_7d": n7,
                "mark_ratio": round(marked7 / n7, 3) if n7 else None,
                "interactions_7d": inter7, "hot": hot, "sentiment": sentiment}
    finally:
        db.close()


# ── 腾讯实时快照（详情页报价条 / 盘中监测；3s 内存缓存，非官方源必须服务端兜住）──

_quote_cache: dict = {}          # (code, type) -> (ts, payload)
_QUOTE_TTL_S = 3
_quote_type_cache: dict = {}     # code -> (ts, stock_type)，避免 3s 缓存失效就打一次库
_QUOTE_TYPE_TTL_S = 600
_levels_cache: dict = {}         # (code, type, trade_date) -> (ts, levels)
_LEVELS_TTL_S = 60


def _quote_security_type(db, code: str, requested: str | None) -> str | None:
    """证券类型：优先前端显式传入，否则按 stock > etf > index 查 stock_master（与详情页一致）。"""
    if requested:
        return requested
    hit = _quote_type_cache.get(code)
    now = time.time()
    if hit and now - hit[0] < _QUOTE_TYPE_TTL_S:
        return hit[1]
    stype = db.execute(text(
        "SELECT stock_type FROM stock_master WHERE stock_code=:c "
        "ORDER BY CASE stock_type WHEN 'stock' THEN 1 WHEN 'etf' THEN 2 WHEN 'index' THEN 3 END LIMIT 1"
    ), {"c": code}).scalar()
    _quote_type_cache[code] = (now, stype)
    return stype


def _quote_session(ts_text: str | None, now: datetime | None = None):
    """快照时间 → (交易状态, 是否实时, 滞后秒数)。时间按北京时间理解。

    腾讯快照的 timestamp 在收盘后仍会随服务器时间走，不能只看 age 判实时——
    必须叠加「当前是否处于交易时段」。午休/收盘/非交易日一律 is_realtime=False。
    now 仅供测试注入；生产调用传 None 取北京时间。
    """
    try:
        ts = datetime.strptime(ts_text, '%Y-%m-%d %H:%M:%S') if ts_text else None
    except ValueError:
        ts = None
    now = now or datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)
    if ts is None:
        return '未知', False, None
    age = (now - ts).total_seconds()
    hm = now.hour * 60 + now.minute
    if ts.date() != now.date():
        status = '已收盘' if (ts.hour * 60 + ts.minute) >= 15 * 60 else '非实时'
    elif hm < 9 * 60 + 15:
        status = '未开盘'
    elif hm < 9 * 60 + 30:
        status = '集合竞价'
    elif hm <= 11 * 60 + 30:
        status = '盘中'
    elif hm < 13 * 60:
        status = '午间休市'
    elif hm <= 15 * 60:
        status = '盘中'
    else:
        status = '已收盘'
    live = bool(ts.date() == now.date() and 0 <= age <= 180
                and status in ('盘中', '集合竞价'))
    return status, live, max(0, int(age))


def _quote_levels(db, user_id: int, code: str, stype: str, trade_date: str | None) -> dict:
    """详情页价位：昨高/昨低 + 当前用户持仓成本/止损/止盈（60s 缓存）。

    - 昨高/昨低取 quote.trade_date 之前最近一个交易日；盘前/盘后都对应图上最后一日的前一日。
    - 止损用 risk_rules.stop_loss_pct（比例），止盈用 intraday_rules.take_profit_pct（百分数）。
    - 指数不查持仓；ETF/个股才看 portfolio。
    """
    levels = {'prev_high': None, 'prev_low': None,
              'cost_price': None, 'stop_price': None, 'take_profit_price': None}
    if not trade_date:
        return levels
    if stype == 'index':
        row = db.execute(text(
            "SELECT high, low FROM index_daily_quote "
            "WHERE index_code=:c AND trade_date < :d ORDER BY trade_date DESC LIMIT 1"
        ), {'c': code, 'd': trade_date}).fetchone()
    else:
        row = db.execute(text(
            "SELECT high, low FROM daily_quote "
            "WHERE stock_code=:c AND trade_date < :d AND close > 0 "
            "ORDER BY trade_date DESC LIMIT 1"
        ), {'c': code, 'd': trade_date}).fetchone()
    if row:
        levels['prev_high'] = float(row[0]) if row[0] else None
        levels['prev_low'] = float(row[1]) if row[1] else None

    if stype in ('stock', 'etf'):
        pos = db.execute(text(
            "SELECT cost_price FROM portfolio "
            "WHERE user_id=:uid AND stock_code=:c AND is_active=true AND cost_price > 0 LIMIT 1"
        ), {'uid': user_id, 'c': code}).fetchone()
        if pos and pos[0]:
            from app.risk import get_user_risk_rules
            from app.intraday_watch import get_intraday_rules
            cost = float(pos[0])
            stop_pct = float(get_user_risk_rules(db, user_id).get('stop_loss_pct') or 0.08)
            take_pct = float(get_intraday_rules(db, user_id).get('take_profit_pct') or 20.0)
            levels['cost_price'] = round(cost, 3)
            levels['stop_price'] = round(cost * (1 - stop_pct), 3)
            levels['take_profit_price'] = round(cost * (1 + take_pct / 100), 3)
    return levels


@router.get("/stock/{code}/quote")
def get_stock_quote(code: str, response: Response, type: str = Query(None),
                    principal: Principal = Depends(get_principal)):
    """实时快照（腾讯财经，不入库）。个股/指数/ETF 通用。

    3s 服务端缓存：按用户隔离持仓成本/止损/止盈，行情本身仍复用。
    """
    response.headers['Cache-Control'] = 'no-store'
    uid = principal.data_user_id
    cache_key = (uid, code, type or '')
    now = time.time()
    hit = _quote_cache.get(cache_key)
    if hit and now - hit[0] < _QUOTE_TTL_S:
        return hit[1]

    # 类型缓存命中就别开 DB 会话：3s 缓存失效时每个 code 都会走到这里
    stype = type
    if not stype:
        hit_type = _quote_type_cache.get(code)
        if hit_type and now - hit_type[0] < _QUOTE_TYPE_TTL_S:
            stype = hit_type[1]
    if not stype:
        db = get_sync_db()
        try:
            stype = _quote_security_type(db, code, None)
        finally:
            db.close()

    from crawler.adapters.tencent_adapter import realtime_quote
    try:
        quote = realtime_quote(code, stype or 'stock')
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))

    status, live, stale = _quote_session(quote.get('timestamp'))
    payload = {**quote, 'type': stype or 'stock', 'session_status': status,
               'is_realtime': live, 'stale_seconds': stale}

    # 价位（昨高/昨低/持仓成本/止损/止盈）：60s 缓存，避免 5s 快照每次都查库
    lv_key = (uid, code, stype or 'stock', quote.get('trade_date'))
    lv_hit = _levels_cache.get(lv_key)
    if lv_hit and now - lv_hit[0] < _LEVELS_TTL_S:
        levels = lv_hit[1]
    else:
        db = get_sync_db()
        try:
            levels = _quote_levels(db, uid, code, stype or 'stock', quote.get('trade_date'))
        finally:
            db.close()
        _levels_cache[lv_key] = (now, levels)
        if len(_levels_cache) > 1000:
            _levels_cache.clear()
    payload.update(levels)

    _quote_cache[cache_key] = (now, payload)
    if len(_quote_cache) > 500:   # 活跃 code×type 组合远小于此，超限直接清空即可
        _quote_cache.clear()
    return payload


@router.get("/stock/{code}/ai-intraday/latest-event")
def get_stock_ai_intraday_latest_event(
    code: str, within_min: int = Query(120, ge=1, le=1440),
    principal: Principal = Depends(get_principal),
):
    """当前用户最近一次事件 AI 解读（详情页从通知/其他页面进入时补展示）。"""
    cutoff = datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None) - timedelta(minutes=within_min)
    db = get_sync_db()
    try:
        row = db.execute(text("""
            SELECT id, alert_id, kind, result, created_at
            FROM intraday_ai_event
            WHERE user_id=:uid AND stock_code=:c AND status='done' AND created_at >= :cut
            ORDER BY id DESC LIMIT 1
        """), {'uid': principal.data_user_id, 'c': code, 'cut': cutoff}).fetchone()
    finally:
        db.close()
    if not row or not row[3]:
        return {'ok': False, 'empty': True}
    out = dict(row[3])
    out.update({
        'ok': True,
        'event_ai_id': row[0],
        'event_alert_id': row[1],
        'event_kind': row[2],
        'event_created_at': str(row[4])[:19],
    })
    return out


@router.get("/stock/{code}/ai-intraday")
def get_stock_ai_intraday(code: str, type: str = Query(None),
                          refresh: bool = Query(False)):
    """AI 盘面解读（实时行情 + 分钟结构 + 资讯 + 日频模型观点）。

    只做解读、不预测涨跌；结果进程内缓存 90s，refresh=true 强制重算。
    """
    from app.ai.intraday import analyze_intraday
    try:
        return analyze_intraday(code, type, refresh)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        logger.warning(f"[ai-intraday] {code} 失败: {str(e)[:160]}")
        raise HTTPException(status_code=500, detail="AI 解读失败，请稍后重试")


# ── 逐笔成交 / 大单（腾讯 detail 接口，仅弹窗打开时按需拉取，5s 缓存）──
_tape_cache: dict = {}
_TAPE_TTL_S = 5
_TAPE_HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'}


def _fetch_tape_pages(symbol: str, pages: int = 2) -> tuple[str | None, list[dict]]:
    """拉取最近 N 页逐笔；返回 (trade_date, ticks)。单页约 100+ 笔，2 页约 4 分钟。"""
    from crawler.extapi import tracked
    with tracked('tencent', 'stock_tape', params={'symbol': symbol, 'pages': pages}) as t:
        trade_date, ticks = _fetch_tape_pages_impl(symbol, pages)
        t['rows'] = len(ticks)
        return trade_date, ticks


def _fetch_tape_pages_impl(symbol: str, pages: int = 2) -> tuple[str | None, list[dict]]:
    """逐页拉取实现（调用日志由外层 _fetch_tape_pages 聚合记录）。"""
    base = 'https://stock.gtimg.cn/data/index.php'
    r = requests.get(base, params={'appn': 'detail', 'action': 'timeline', 'c': symbol},
                     headers=_TAPE_HEADERS, timeout=(4, 8))
    m = re.search(r'\[(\d+),"([^"]*)"\]', r.text or '')
    if not m:
        return None, []
    day = m.group(1)
    trade_date = f'{day[:4]}-{day[4:6]}-{day[6:]}'
    page_groups = [x for x in m.group(2).split('|') if x]
    if not page_groups:
        return trade_date, []
    ticks = []
    for p in range(max(0, len(page_groups) - pages), len(page_groups)):
        rr = requests.get(base, params={'appn': 'detail', 'action': 'data', 'c': symbol, 'p': p},
                          headers=_TAPE_HEADERS, timeout=(4, 8))
        mm = re.search(r'\[(\d+),"([^"]*)"\]', rr.text or '')
        if not mm:
            continue
        for seg in mm.group(2).split('|'):
            parts = seg.split('/')
            if len(parts) < 7:
                continue
            try:
                ticks.append({
                    'idx': int(parts[0]), 'time': parts[1],
                    'price': float(parts[2]), 'change': float(parts[3]),
                    'volume': int(float(parts[4])),          # 手
                    'amount': float(parts[5]),               # 元
                    'side': parts[6],
                })
            except (TypeError, ValueError):
                continue
    # 去重（翻页边界/接口偶发重复索引）
    uniq = {t['idx']: t for t in ticks}
    return trade_date, [uniq[k] for k in sorted(uniq)]


@router.get("/stock/{code}/tape")
def get_stock_tape(code: str, pages: int = Query(2, ge=1, le=3),
                   limit: int = Query(120, ge=20, le=400),
                   large_amount: float = Query(1000000, ge=0),
                   type: str = Query(None)):
    """逐笔成交 + 大单摘要（腾讯非官方接口）。

    volume 单位手、amount 单位元；summary 只覆盖本次拉取的最近 N 页（约 2–6 分钟），
    不是全天主动买卖，前端必须标注窗口。
    """
    key = (code, pages, limit, large_amount)
    now = time.time()
    hit = _tape_cache.get(key)
    if hit and now - hit[0] < _TAPE_TTL_S:
        return hit[1]
    db = get_sync_db()
    try:
        stype = _quote_security_type(db, code, type)
    finally:
        db.close()
    if stype == 'index':
        return {'ok': False, 'error': '指数不支持逐笔'}
    try:
        from crawler.adapters.tencent_adapter import _quote_symbol
        symbol = _quote_symbol(code, stype or 'stock')
        trade_date, ticks = _fetch_tape_pages(symbol, pages)
    except Exception as e:
        logger.warning(f"[tape] {code} 拉取失败: {str(e)[:120]}")
        return {'ok': False, 'error': '逐笔接口不可用'}
    if not ticks:
        return {'ok': False, 'error': '无逐笔数据'}
    buy_amt = sum(t['amount'] for t in ticks if t['side'] == 'B')
    sell_amt = sum(t['amount'] for t in ticks if t['side'] == 'S')
    large = [t for t in ticks if t['amount'] >= large_amount]
    payload = {
        'ok': True, 'code': code, 'trade_date': trade_date,
        'window': {'ticks': len(ticks),
                   'from': ticks[0]['time'], 'to': ticks[-1]['time']},
        'summary': {
            'buy_amount': round(buy_amt, 2), 'sell_amount': round(sell_amt, 2),
            'net_amount': round(buy_amt - sell_amt, 2),
            'buy_ratio': round(buy_amt / (buy_amt + sell_amt), 4) if (buy_amt + sell_amt) else None,
        },
        'large': [dict(t, amount_wan=round(t['amount'] / 1e4, 1)) for t in large[-30:]][::-1],
        'ticks': [dict(t, amount_wan=round(t['amount'] / 1e4, 1)) for t in ticks[-limit:]][::-1],
    }
    _tape_cache[key] = (now, payload)
    if len(_tape_cache) > 200:
        _tape_cache.clear()
    return payload


# ── 盘中雷达：关注池实时排序（涨速/量比/VWAP 偏离/日内位置），10s 缓存 ──
_radar_cache: dict = {}
_RADAR_TTL_S = 10


def radar_data_date(quotes: dict) -> 'str | None':
    """雷达快照数据真实所属的交易日（腾讯快照 trade_date 取最新；None=无法判定）。

    盘前/休市日批量快照回退成上一交易日的整段数据，缓存生成时间（asof）不等于
    数据时间——前端必须分开标（与 /api/market/realtime 的 data_date 同一口径，
    v3.27.1 §10.1「缓存刷新时间 ≠ 数据时间」）。"""
    dates = [q.get('trade_date') for q in (quotes or {}).values() if q.get('trade_date')]
    return max(dates) if dates else None


@router.get("/stock/radar")
def get_intraday_radar(principal: Principal = Depends(get_principal)):
    """当前用户关注池盘中雷达：一次批量快照 + 规则打分，点进详情做进一步验证。"""
    now = time.time()
    uid = principal.data_user_id
    hit = _radar_cache.get(uid)
    if hit and now - hit[0] < _RADAR_TTL_S:
        return hit[1]
    db = get_sync_db()
    try:
        rows = db.execute(text("""
            SELECT DISTINCT ON (fp.stock_code) fp.stock_code, sm.stock_name, sm.industry_l1
            FROM v_focus_pool fp
            JOIN LATERAL (
                SELECT stock_name, stock_type, industry_l1 FROM stock_master
                WHERE stock_code = fp.stock_code AND stock_type IN ('stock', 'etf')
                ORDER BY CASE stock_type WHEN 'stock' THEN 1 ELSE 2 END
                LIMIT 1
            ) sm ON true
            WHERE fp.user_id=:uid
            ORDER BY fp.stock_code
            LIMIT 50
        """), {"uid": uid}).fetchall()
        # 与护栏/教练同一口径：portfolio + 今日临时成交（手工卖出/回补）
        # 只读 portfolio 会把今天已卖出的票继续当成持仓，继续发止损信号。
        equity = 0.0
        try:
            from app.trade_intraday import state as intraday_state
            _st = intraday_state(db, uid, persist=not principal.support_mode)
            equity = float(_st.get("equity") or 0)
            positions = {
                p["stock_code"]: {"qty": int(p["quantity"] or 0),
                                  "cost": float(p["cost_price"] or 0)}
                for p in (_st.get("positions") or [])
                if (p.get("quantity") or 0) > 0
            }
        except Exception as e:
            logger.warning(f"[radar] 实时持仓口径失败，回退 portfolio: {str(e)[:120]}")
            positions = {
                r[0]: {"qty": int(r[1] or 0), "cost": float(r[2] or 0)}
                for r in db.execute(text("""
                    SELECT stock_code, quantity, cost_price FROM portfolio
                    WHERE user_id=:uid AND is_active=true AND quantity > 0
                """), {"uid": uid}).fetchall()
            }
        from app.trade_review import get_discipline
        _disc = get_discipline(db, uid)
        max_single = float(_disc.get("max_single_weight") or 0.20)
        stop_loss = float(_disc.get("stop_loss_pct") or -0.08)
    finally:
        db.close()
    if not rows:
        # 关注池（持仓 ∪ 自选）为空是每个新用户都会看到的正常状态，与快照失败区分开，
        # 前端空态文案据此给出「去加自选」的下一步，而不是让人以为系统坏了
        return {'asof': None, 'data_date': None, 'pool_empty': True, 'items': []}
    metas = {r[0]: {'name': r[1], 'industry': r[2]} for r in rows}
    try:
        from crawler.adapters.tencent_adapter import realtime_quotes
        raw = realtime_quotes(list(metas.keys()), 'stock')
    except Exception as e:
        logger.warning(f"[radar] 快照失败: {str(e)[:120]}")
        return {'asof': None, 'data_date': None, 'pool_empty': False, 'items': []}
    items = []
    for q in raw.values():
        code = q.get('code')
        if code not in metas:
            continue
        price, prev = q.get('price'), q.get('prev_close')
        op, hi, lo = q.get('open'), q.get('high'), q.get('low')
        vwap, vr = q.get('avg_price'), q.get('volume_ratio')
        if not price or price <= 0:
            continue
        chg = q.get('change_pct')
        gap = (op / prev - 1) * 100 if op and prev else None
        vdev = (price / vwap - 1) * 100 if vwap else None
        pos = (price - lo) / (hi - lo) * 100 if hi and lo and hi > lo else None
        score = 50.0
        if chg is not None:
            score += max(-15, min(15, chg * 3))
        if vdev is not None:
            score += max(-10, min(10, vdev * 10))
        if pos is not None:
            score += (pos - 50) / 5
        if vr is not None:
            score += 10 if vr >= 1.5 else (-10 if vr < 0.8 else 0)
        if gap is not None:
            score += max(-5, min(5, gap * 2))
        score = round(max(0, min(100, score)), 1)
        items.append({
            'code': code, 'name': q.get('name') or metas[code]['name'],
            'industry': metas[code]['industry'], 'price': price,
            'change_pct': chg, 'gap_pct': round(gap, 2) if gap is not None else None,
            'vwap_dev_pct': round(vdev, 2) if vdev is not None else None,
            'day_position_pct': round(pos, 1) if pos is not None else None,
            'volume_ratio': vr, 'amount': q.get('amount'),
            'turnover_pct': q.get('turnover_pct'), 'score': score,
        })
    # 持仓动作：把价格变化翻译成 reduce/stop/hold（只对持仓；买点仅观察）
    from app.intraday_signal import holding_signal
    price_map = {it['code']: it['price'] for it in items}
    total_mv = sum((p['qty'] or 0) * (price_map.get(c) or 0) for c, p in positions.items())
    # 单票占比与 max_single_weight 同口径：分母用账户权益（含现金），不是持仓市值
    weight_base = equity or total_mv
    for it in items:
        p = positions.get(it['code'])
        it['is_holding'] = bool(p)
        if p:
            w = (p['qty'] * it['price'] / weight_base) if weight_base else 0.0
            it['qty'] = p['qty']
            it['cost'] = p['cost']
            it['weight'] = round(w, 4)
            it['vs_cost_pct'] = round(it['price'] / p['cost'] - 1, 4) if p['cost'] else None
            it['signal'] = holding_signal(
                it['price'], it['change_pct'], it['vwap_dev_pct'], it['day_position_pct'],
                p['cost'], w, max_single=max_single, stop_loss=stop_loss,
            )
        else:
            it['signal'] = None
    items.sort(key=lambda x: -x['score'])
    payload = {'asof': datetime.now(timezone(timedelta(hours=8))).strftime('%H:%M:%S'),
               'data_date': radar_data_date(raw), 'pool_empty': False,
               'items': items}
    _radar_cache[uid] = (now, payload)
    return payload


# ── 板块/同业相对强弱（盘中）：行业映射 + 腾讯批量快照，30s 缓存 ──
_sector_cache: dict = {}
_SECTOR_TTL_S = 30


@router.get("/stock/{code}/sector-rs")
def get_stock_sector_rs(code: str):
    """个股 vs 同行业（L2 优先，缺省 L1）的盘中相对强弱。

    只做一张行业快照：同行前 30 只（市值优先）一次批量报价，不逐只请求。
    """
    now = time.time()
    hit = _sector_cache.get(code)
    if hit and now - hit[0] < _SECTOR_TTL_S:
        return hit[1]

    db = get_sync_db()
    try:
        row = db.execute(text("""
            SELECT stock_name, industry_l1, industry_l2
            FROM stock_master WHERE stock_code=:c AND stock_type='stock'
            ORDER BY CASE stock_type WHEN 'stock' THEN 1 WHEN 'etf' THEN 2 ELSE 3 END
            LIMIT 1
        """), {'c': code}).fetchone()
        if not row:
            return {'ok': False, 'error': '无行业分类'}
        name, l1, l2 = row[0] or code, row[1] or '', row[2] or ''
        ind_col, ind_val = ('industry_l2', l2) if l2 else ('industry_l1', l1)
        if not ind_val:
            return {'ok': False, 'error': '无行业分类'}
        peers = db.execute(text(f"""
            SELECT sm.stock_code, sm.stock_name, COALESCE(sf.market_cap, 0) AS mc
            FROM stock_master sm
            LEFT JOIN stock_fundamentals sf ON sf.stock_code = sm.stock_code
            WHERE sm.stock_type='stock' AND sm.{ind_col}=:ind
            ORDER BY mc DESC NULLS LAST, sm.stock_code
            LIMIT 30
        """), {'ind': ind_val}).fetchall()
    finally:
        db.close()

    codes = [code]
    for r in peers:
        if r[0] and r[0] != code and r[0] not in codes:
            codes.append(r[0])
    try:
        from crawler.adapters.tencent_adapter import realtime_quotes
        raw = realtime_quotes(codes[:50], 'stock')
    except Exception as e:
        logger.warning(f"[sector-rs] {code} 快照失败: {str(e)[:120]}")
        return {'ok': False, 'error': '行业快照不可用'}
    qmap = {q.get('code'): q for q in raw.values() if q.get('code')}
    target = qmap.get(code)
    if not target:
        return {'ok': False, 'error': '个股快照不可用'}

    changes = [q.get('change_pct') for q in qmap.values()
               if q.get('code') != code and q.get('change_pct') is not None]
    if not changes:
        return {'ok': False, 'error': '行业样本不足'}
    avg = sum(changes) / len(changes)
    up = sum(1 for c in changes if c > 0)
    peers_out = [{
        'code': r[0], 'name': r[1],
        'change_pct': qmap.get(r[0], {}).get('change_pct'),
    } for r in peers if r[0] != code and qmap.get(r[0], {}).get('change_pct') is not None]
    peers_out.sort(key=lambda x: -x['change_pct'])
    payload = {
        'ok': True, 'code': code, 'name': name,
        'industry': ind_val, 'industry_l1': l1, 'industry_l2': l2,
        'stock_change_pct': target.get('change_pct'),
        'sector_avg_pct': round(avg, 3),
        'excess_pp': round((target.get('change_pct') or 0) - avg, 3),
        'up_count': up, 'total': len(changes),
        'up_ratio': round(up / len(changes), 3),
        'peers': peers_out[:5],
    }
    _sector_cache[code] = (now, payload)
    if len(_sector_cache) > 200:
        _sector_cache.clear()
    return payload


# ── 腾讯分钟K线（design/06 外延：详情页盘中分钟图；不入库，30s 内存缓存防刷）──

_mk_cache: dict = {}   # (code, period, count, type) -> (ts, payload)
_MK_TTL_S = 30


@router.get("/stock/{code}/minkline")
def get_stock_minkline(code: str, period: str = Query("m5"),
                       count: int = Query(120, ge=1, le=320),
                       type: str = Query(None)):
    """实时分钟K线（腾讯财经，不复权，最近 count 根）。period: m1/m5/m15/m30/m60。

    纯代理不入库；30s 内存缓存——详情页 30s 轮询刷新与限流（单入口 ~600 次）
    之间的缓冲。三入口轮换+冷却见 crawler/adapters/tencent_adapter.py。
    指数（如 000300）传 type=index；不传则按 stock > etf > index 自动判定。
    """
    now = time.time()
    stype = type
    if not stype:
        hit_type = _quote_type_cache.get(code)
        if hit_type and now - hit_type[0] < _QUOTE_TYPE_TTL_S:
            stype = hit_type[1]
        else:
            db = get_sync_db()
            try:
                stype = _quote_security_type(db, code, None)
            finally:
                db.close()
    key = (code, period.lower(), count, stype or '')
    hit = _mk_cache.get(key)
    if hit and now - hit[0] < _MK_TTL_S:
        return hit[1]
    from crawler.adapters.tencent_adapter import minute_kline
    try:
        bars = minute_kline(code, period, count, stype or 'stock')
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    payload = {"code": code, "period": period, "type": stype or 'stock',
               "bars": bars, "fetched_at": now}
    _mk_cache[key] = (now, payload)
    if len(_mk_cache) > 500:   # 防无限膨胀（活跃访问的 code×period 组合远小于此）
        _mk_cache.clear()
    return payload


@router.get("/stock/{code}/news")
def get_stock_news(code: str, days: int = Query(30, ge=1, le=365),
                   limit: int = Query(20, ge=1, le=100),
                   min_importance: int = Query(0, ge=0, le=3)):
    """个股相关资讯（详情页「相关资讯」块）。

    关联口径含两层：rel='src'（源自带股票标注）与 rel='match'（关注池名称匹配）。
    summary/importance/sentiment 为 NULL 表示尚未 LLM 总结——前端需与「中性」区分显示。
    """
    db = get_sync_db()
    try:
        rows = db.execute(text("""
            SELECT n.id, n.source, n.category, n.published_at, n.title, n.summary,
                   n.importance, n.topics, n.sentiment, n.url, ns.rel
            FROM news_stock ns
            JOIN v_news_feed n ON n.id = ns.news_id
            WHERE ns.stock_code = :c
              AND n.published_at >= now() - make_interval(days => :d)
              AND (:imp = 0 OR n.importance >= :imp)
            ORDER BY n.published_at DESC
            LIMIT :lim
        """), {'c': code, 'd': days, 'imp': min_importance, 'lim': limit}).fetchall()
        by_cat = {}
        for r in rows:
            by_cat[r[2]] = by_cat.get(r[2], 0) + 1
        return {
            'code': code, 'days': days, 'count': len(rows), 'by_category': by_cat,
            'data': [{
                'id': r[0], 'source': r[1], 'category': r[2],
                'published_at': r[3].strftime('%Y-%m-%d %H:%M') if r[3] else None,
                'title': r[4], 'summary': r[5], 'importance': r[6],
                'topics': [t for t in (r[7] or '').split(',') if t],
                'sentiment': r[8], 'url': r[9], 'rel': r[10],
            } for r in rows],
        }
    finally:
        db.close()
