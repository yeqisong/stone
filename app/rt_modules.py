"""实时分析扩展模块（research.rtmod.*，design/14 §12）——可分开授权的市场侧分析面板。

每个模块 = 独立聚合端点 + 独立权限码（app/auth/definitions.py 登记、route_permissions
逐条路由），互不搭车：授权了「情绪周期」不等于授权了「竞价/昨涨停溢价」。

- cycle   情绪周期与涨停生态：连板高度趋势、晋级率、昨涨停溢价、炸板率 → 周期档位。
          数据全部来自 zt_pool_daily（日终落库）+ market_realtime 的 zt 内存缓存（交易时段
          就是今日实时），**零外部请求**；档位是启发式，阈值收敛在模块常量里，理由随响应返回。
- auction 昨日涨停股今日表现：竞价溢价（open vs 昨收）与当前溢价（现价 vs 昨收），
          腾讯批量快照（免费源，≤60 只 → 2 批）；「弱转强/强转弱」标记供开盘半小时看。

两模块共用「昨日涨停池」的取数 helper，但端点/权限/前端面板完全分离。
"""
from __future__ import annotations

import json
import time
from typing import Optional

from loguru import logger
from sqlalchemy import text

# ── 周期档位启发式阈值（可按经验校准；理由随响应返回，面板标注「启发式」）────────
PROMO_STRONG = 0.50     # 晋级率 ≥50% 视为强势
PROMO_WEAK = 0.35       # 晋级率 <35% 视为退潮信号
PREM_STRONG = 2.0       # 昨涨停溢价均值 ≥2% 强
PREM_WEAK = 1.0         # <1% 弱
HEIGHT_CLIMAX = 5       # 连板高度 ≥5 视为高潮区
BROKEN_DIVERGE = 0.35   # 炸板率 ≥35% 视为分歧

_LEVEL_LABEL = {
    "start": "启动", "fervor": "发酵", "climax": "高潮",
    "diverge": "分歧", "ebb": "退潮", "neutral": "过渡",
}

_MOD_CACHE: dict = {"cycle": (0.0, None), "auction": (0.0, None)}   # key -> (ts, data)
_MOD_TTL_S = 30


def _cache_get(key: str):
    ts, data = _MOD_CACHE.get(key, (0.0, None))
    return data if data is not None and time.time() - ts < _MOD_TTL_S else None


def _cache_put(key: str, data) -> None:
    _MOD_CACHE[key] = (time.time(), data)


# ── 纯函数（单测目标）───────────────────────────────────────────────────────

def promo_rate(prev_codes: list[str], cur_codes: list[str]) -> Optional[float]:
    """晋级率：昨日涨停股今日再涨停的比例。昨日池为空返回 None（不足判定）。"""
    if not prev_codes:
        return None
    prev = set(prev_codes)
    hit = sum(1 for c in set(cur_codes) if c in prev)
    return round(hit / len(prev), 4)


def cycle_level(metrics: dict) -> dict:
    """周期档位启发式。metrics:
    {height, height_prev, promo, premium, broken_rate, limit_down, limit_up}
    返回 {level, label, reasons[]}。按「先判极端、再看趋势」顺序，理由逐条给出。"""
    h = metrics.get("height")
    hp = metrics.get("height_prev")
    promo = metrics.get("promo")
    prem = metrics.get("premium")
    brk = metrics.get("broken_rate")
    reasons: list[str] = []

    def missing(name: str) -> bool:
        return metrics.get(name) is None

    if h is None:
        return {"level": "neutral", "label": _LEVEL_LABEL["neutral"],
                "reasons": ["涨停池数据不足，无法判定周期档位"]}
    if hp is not None:
        reasons.append(f"连板高度 {h} 板（上一交易日 {hp} 板，{'持平/上升' if h >= hp else '回落'}）")
    else:
        reasons.append(f"连板高度 {h} 板")
    if promo is not None:
        reasons.append(f"晋级率 {promo * 100:.0f}%")
    if prem is not None:
        reasons.append(f"昨涨停当前溢价均值 {prem:+.1f}%")
    if brk is not None:
        reasons.append(f"炸板率 {brk * 100:.0f}%")

    height_up = (hp is None) or (h >= hp)
    advancing = hp is None or h > hp          # 「抬升中」：持平不算（持平+效应强=高潮临近分歧）
    promo_strong = promo is not None and promo >= PROMO_STRONG
    prem_strong = prem is not None and prem >= PREM_STRONG

    # 退潮：高度回落且赚钱效应消失（两个指标有任一「在且弱」即触发）
    if not advancing and ((promo is not None and promo < PROMO_WEAK) or (prem is not None and prem < PREM_WEAK)):
        return {"level": "ebb", "label": _LEVEL_LABEL["ebb"], "reasons": reasons}
    # 高潮：空间已在高位且**不再抬升**，赚钱效应仍强（强强但停滞=临近分歧）
    if h >= HEIGHT_CLIMAX and not advancing and promo_strong and prem_strong:
        return {"level": "climax", "label": _LEVEL_LABEL["climax"], "reasons": reasons}
    # 分歧：炸板率高但高度未再上
    if brk is not None and brk >= BROKEN_DIVERGE and not advancing:
        return {"level": "diverge", "label": _LEVEL_LABEL["diverge"], "reasons": reasons}
    # 启动：低位（≤3 板）回升且晋级率强势（优先于发酵——低位强是刚启动不是发酵）
    if h <= 3 and height_up and promo_strong:
        return {"level": "start", "label": _LEVEL_LABEL["start"], "reasons": reasons}
    # 发酵：高度推进且晋级率/溢价双强
    if height_up and promo_strong and prem_strong:
        return {"level": "fervor", "label": _LEVEL_LABEL["fervor"], "reasons": reasons}
    reasons.append("各项指标未触及明确的周期档位，按过渡处理")
    return {"level": "neutral", "label": _LEVEL_LABEL["neutral"], "reasons": reasons}


def auction_rows(prev_pool: list[dict], quotes: dict) -> dict:
    """昨日涨停股今日表现。prev_pool: [{code,name,lbc}]，quotes: {code: 腾讯快照}。
    竞价溢价 = open vs 昨收（open=0/未撮合为 None）；当前溢价 = 现价 vs 昨收。"""
    rows = []
    for p in prev_pool:
        code = p.get("code") or ""
        q = quotes.get(code)
        if not q:
            rows.append({"code": code, "name": p.get("name") or code,
                         "lbc": p.get("lbc") or 1, "missing": True,
                         "open_premium": None, "premium": None, "amount": None, "flag": ""})
            continue
        prev = q.get("prev_close")
        op, price = q.get("open"), q.get("price")
        open_prem = round((op / prev - 1) * 100, 2) if op and prev and op > 0 else None
        prem = round((price / prev - 1) * 100, 2) if price and prev else None
        flag = ""
        if open_prem is not None and prem is not None:
            if open_prem <= 0 and prem >= 3:
                flag = "弱转强"
            elif open_prem >= 5 and prem <= 1:
                flag = "强转弱"
        rows.append({"code": code, "name": q.get("name") or p.get("name") or code,
                     "lbc": p.get("lbc") or 1, "missing": False,
                     "open_premium": open_prem, "premium": prem,
                     "amount": q.get("amount"), "flag": flag})
    rows.sort(key=lambda r: (-(r.get("premium") if r.get("premium") is not None else -99),
                             -(r.get("lbc") or 1)))
    prems = [r["premium"] for r in rows if r.get("premium") is not None]
    open_prems = [r["open_premium"] for r in rows if r.get("open_premium") is not None]
    summary = {
        "n": len(rows), "quoted": len(prems),
        "avg_premium": round(sum(prems) / len(prems), 2) if prems else None,
        "avg_open_premium": round(sum(open_prems) / len(open_prems), 2) if open_prems else None,
        "strong": sum(1 for x in prems if x >= 3),
        "weak": sum(1 for x in prems if x <= -2),
        "w2s": sum(1 for r in rows if r.get("flag") == "弱转强"),
        "s2w": sum(1 for r in rows if r.get("flag") == "强转弱"),
    }
    return {"rows": rows[:80], "summary": summary}


# ── 取数 helper ────────────────────────────────────────────────────────────

def _recent_pools(db, n: int = 12) -> list[dict]:
    """近 n 个已归档交易日：[{date, limit_up, limit_down, broken, broken_rate, max_lbc, codes}]。"""
    rows = db.execute(text("""
        SELECT trade_date, limit_up, limit_down, broken, broken_rate, max_lbc, pool
        FROM zt_pool_daily ORDER BY trade_date DESC LIMIT :n
    """), {"n": int(n)}).fetchall()
    out = []
    for r in rows:
        try:
            pool = json.loads(r[6]) if isinstance(r[6], str) else (r[6] or [])
        except (json.JSONDecodeError, TypeError):
            pool = []
        out.append({
            "date": str(r[0]), "limit_up": int(r[1] or 0),
            "limit_down": int(r[2]) if r[2] is not None else None,
            "broken": int(r[3] or 0),
            "broken_rate": float(r[4]) if r[4] is not None else None,
            "max_lbc": int(r[5]) if r[5] is not None else None,
            "codes": [p.get("code") for p in pool if isinstance(p, dict) and p.get("code")],
            "pool": [{"code": p.get("code"), "name": p.get("name"), "lbc": p.get("lbc") or 1}
                     for p in pool if isinstance(p, dict) and p.get("code")],
        })
    return out


def _today_live(db):
    """交易时段用 market_realtime 的 zt 内存缓存当「今日」；非交易日/未开市返回 None。"""
    try:
        from app.market_realtime import _cache_get, zt_summary
        raw = _cache_get("zt")
        if not raw:
            return None
        from app.treemap_intraday import _now
        zs = zt_summary(raw)
        if zs.get("date") != _now().strftime("%Y%m%d"):
            return None
        return zs
    except Exception as e:
        logger.warning(f"[rtmod] 今日实时涨停池读取失败: {str(e)[:120]}")
        return None


def _batch_quotes_safe(codes: list[str]) -> dict:
    codes = [c for c in codes if c][:60]      # ≤60 只 → 2 批
    if not codes:
        return {}
    try:
        from crawler.adapters.tencent_adapter import realtime_quotes
        return {q.get("code"): q for q in realtime_quotes(codes, "stock").values() if q.get("code")}
    except Exception as e:
        logger.warning(f"[rtmod] 批量快照失败: {str(e)[:120]}")
        return {}


def _cycle_payload(db) -> dict:
    pools = _recent_pools(db, 12)
    if not pools:
        return {"ok": False, "reason": "zt_pool_daily 暂无数据（日终归档未运行过）"}
    latest, prev = pools[0], (pools[1] if len(pools) > 1 else None)
    live = _today_live(db)

    # 「今日」= 交易日盘中取实时缓存（zt_summary 拿不到全池 codes，晋级率用归档日对算），
    # 否则取最新归档日；「昨日」相应取前一档
    if live:
        today_lu = live.get("limit_up")
        today_brk = live.get("broken")
        today_rate = live.get("broken_rate")
        today_h = live.get("max_lbc")
    else:
        today_lu, today_brk, today_rate, today_h = (latest["limit_up"], latest["broken"],
                                                    latest["broken_rate"], latest["max_lbc"])
    prev_codes = prev["codes"] if prev else []
    cur_codes = latest["codes"]

    promo = promo_rate(prev_codes or [], cur_codes or [])
    # 溢价：昨日(prev) 池在「最新交易日」的表现——用最新归档日的行情（腾讯快照回退语义）
    prem_pool = (prev or latest)["pool"]
    quotes = _batch_quotes_safe([p["code"] for p in prem_pool])
    auction = auction_rows(prem_pool, quotes)
    premium_avg = auction["summary"]["avg_premium"]

    metrics = {
        "height": today_h, "height_prev": (prev["max_lbc"] if prev else None),
        "promo": promo, "premium": premium_avg,
        "broken_rate": today_rate, "limit_up": today_lu, "limit_down": None,
        "broken": today_brk,
    }
    verdict = cycle_level(metrics)

    history = []
    for i, p in enumerate(pools):
        nxt = pools[i - 1] if i > 0 else None     # pools 倒序，i-1 是更晚一天
        pr = promo_rate(p["codes"], nxt["codes"]) if nxt else None
        history.append({"date": p["date"], "limit_up": p["limit_up"],
                        "limit_down": p["limit_down"], "broken": p["broken"],
                        "broken_rate": p["broken_rate"], "max_lbc": p["max_lbc"],
                        "promo": pr})
    return {
        "ok": True,
        "level": verdict["level"], "label": verdict["label"], "reasons": verdict["reasons"],
        "heuristic": True,
        "metrics": metrics,
        "data_date": latest["date"] if not live else None,
        "live": bool(live),
        "history": history,
    }


def _auction_payload(db) -> dict:
    pools = _recent_pools(db, 4)
    if len(pools) < 2:
        return {"ok": False, "reason": "zt_pool_daily 需 ≥2 个交易日数据才能算昨涨停表现"}
    latest, prev = pools[0], pools[1]
    quotes = _batch_quotes_safe([p["code"] for p in prev["pool"]])
    data = auction_rows(prev["pool"], quotes)
    return {
        "ok": True,
        "prev_date": prev["date"],       # 昨日（涨停池归属日）
        "data_date": latest["date"],     # 行情归属日
        **data,
    }


# ── 端点装配（独立 TTL 缓存；每模块独立权限码，见 app/auth/definitions.py）──────

def get_cycle(db) -> dict:
    hit = _cache_get("cycle")
    if hit is not None:
        return hit
    try:
        data = _cycle_payload(db)
    except Exception as e:
        logger.warning(f"[rtmod] cycle 失败: {str(e)[:140]}")
        data = {"ok": False, "reason": f"计算失败: {str(e)[:100]}"}
    _cache_put("cycle", data)
    return data


def get_auction(db) -> dict:
    hit = _cache_get("auction")
    if hit is not None:
        return hit
    try:
        data = _auction_payload(db)
    except Exception as e:
        logger.warning(f"[rtmod] auction 失败: {str(e)[:140]}")
        data = {"ok": False, "reason": f"计算失败: {str(e)[:100]}"}
    _cache_put("auction", data)
    return data
