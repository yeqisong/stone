"""系统设置 API — 策略启停、偏好切换、API Key。"""
import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from pydantic import BaseModel

from app.db.connection import get_sync_db
from app.auth.auth import optional_auth, get_principal, Principal

router = APIRouter(tags=["settings"])

_PREF_MODES = ("left", "balanced", "right")


class StrategyToggle(BaseModel):
    strategy_name: str
    enabled: bool


class PreferenceSet(BaseModel):
    mode: str


class DeepSeekKey(BaseModel):
    api_key: str


class StrategyParams(BaseModel):
    strategy_name: str
    params: dict


class MySettingsBody(BaseModel):
    trade_preference: str | None = None


def _read_user_pref(db, user_id: int) -> str:
    row = db.execute(text(
        "SELECT params FROM user_config WHERE user_id=:u AND config_key='trade_preference'"
    ), {"u": int(user_id)}).fetchone()
    if not row or not row[0]:
        return "balanced"
    params = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    mode = params.get("mode") or "balanced"
    return mode if mode in _PREF_MODES else "balanced"


def _read_global_pref(db) -> str:
    row = db.execute(text(
        "SELECT params FROM strategy_config WHERE strategy_name='global_preference'"
    )).fetchone()
    if not row or not row[0]:
        return "balanced"
    params = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    mode = params.get("mode") or "balanced"
    return mode if mode in _PREF_MODES else "balanced"


@router.get("/me/settings")
def get_my_settings(principal: Principal = Depends(get_principal)):
    """当前用户的个人设置；global_preference 只读（影响共享信号生成）。"""
    db = get_sync_db()
    try:
        return {
            "trade_preference": _read_user_pref(db, principal.user_id),
            "global_preference": _read_global_pref(db),
        }
    finally:
        db.close()


@router.put("/me/settings")
def update_my_settings(body: MySettingsBody,
                       principal: Principal = Depends(get_principal)):
    """保存个人交易偏好（只影响自己的展示/飞书教练，不改全局信号口径）。"""
    mode = (body.trade_preference or "").strip()
    if mode not in _PREF_MODES:
        raise HTTPException(422, "trade_preference 只能是 left/balanced/right")
    db = get_sync_db()
    try:
        db.execute(text("""
            INSERT INTO user_config (user_id, config_key, params, enabled, updated_at)
            VALUES (:u, 'trade_preference', CAST(:p AS jsonb), true, CURRENT_TIMESTAMP)
            ON CONFLICT (user_id, config_key) DO UPDATE
               SET params = EXCLUDED.params, enabled = true,
                   updated_at = CURRENT_TIMESTAMP
        """), {"u": principal.user_id,
               "p": json.dumps({"mode": mode}, ensure_ascii=False)})
        db.commit()
        return {"ok": True, "trade_preference": mode}
    finally:
        db.close()


@router.get("/settings")
def get_settings():
    """获取所有配置。API Key 脱敏返回（仅显示后4位）。"""
    db = get_sync_db()
    try:
        result = db.execute(text(
            "SELECT strategy_name, display_name, enabled, params FROM strategy_config ORDER BY strategy_name"
        ))
        indicators = []
        strategies = []
        preference = {"mode": "balanced"}
        for r in result.fetchall():
            params = r.params
            if isinstance(params, str):
                try:
                    params = json.loads(params)
                except:
                    params = {}
            entry = {
                "name": r.strategy_name, "display": r.display_name,
                "enabled": r.enabled, "params": params,
            }
            if r.strategy_name == 'global_preference':
                preference = params
            elif r.strategy_name in ('boll','macd','rsi','atr','ma','volume'):
                indicators.append(entry)
            else:
                strategies.append(entry)  # 旧策略，保留兼容

        # API Key 脱敏：仅保留后4位
        raw_key = preference.get("deepseek_key", "")
        deepseek_configured = bool(raw_key)
        if raw_key and len(raw_key) > 4:
            preference["deepseek_key"] = "****" + raw_key[-4:]

        return {"indicators": indicators, "strategies": strategies, "preference": preference, "deepseek_configured": deepseek_configured}
    finally:
        db.close()


@router.post("/settings/toggle_strategy")
def toggle_strategy(body: StrategyToggle, user: str = Depends(optional_auth)):
    """启用/停用策略。"""
    if body.strategy_name == "global_preference":
        raise HTTPException(400, "不允许关闭全局偏好")
    db = get_sync_db()
    try:
        db.execute(text(
            "UPDATE strategy_config SET enabled=:e, updated_at=CURRENT_TIMESTAMP, updated_by='web' WHERE strategy_name=:n"
        ), {"e": body.enabled, "n": body.strategy_name})
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@router.get("/settings/preference")
def get_preference(user: str = Depends(optional_auth)):
    """读取全局交易偏好。"""
    from app.db.connection import get_sync_db
    from sqlalchemy import text
    import json
    db = get_sync_db()
    try:
        r = db.execute(text(
            "SELECT params FROM strategy_config WHERE strategy_name='global_preference'"
        )).fetchone()
        db.close()
        if r:
            params = json.loads(r[0]) if isinstance(r[0], str) else {}
            return {"mode": params.get("mode", "balanced")}
        return {"mode": "balanced"}
    except Exception:
        db.close()
        return {"mode": "balanced"}


@router.post("/settings/preference")
def set_preference(body: PreferenceSet, user: str = Depends(optional_auth)):
    """切换全局交易偏好（保留已有 deepseek_key，不覆盖）。"""
    if body.mode not in ("left", "right", "balanced"):
        raise HTTPException(400, "无效偏好: left/right/balanced")
    db = get_sync_db()
    try:
        # 读取现有配置，保留 deepseek_key
        row = db.execute(text(
            "SELECT params FROM strategy_config WHERE strategy_name='global_preference'"
        )).fetchone()
        existing = {}
        if row and row[0]:
            try:
                existing = json.loads(row[0]) if isinstance(row[0], str) else (row[0] or {})
            except:
                pass
        # merge: 保留已有 deepseek_key
        merged = {**existing, "mode": body.mode}
        db.execute(text(
            "UPDATE strategy_config SET params=:p, updated_at=CURRENT_TIMESTAMP, updated_by='web' WHERE strategy_name='global_preference'"
        ), {"p": json.dumps(merged)})
        db.commit()
        return {"ok": True, "mode": body.mode}
    finally:
        db.close()


@router.post("/settings/update_params")
def update_params(body: StrategyParams, user: str = Depends(optional_auth)):
    """更新策略参数。"""
    db = get_sync_db()
    try:
        db.execute(text(
            "UPDATE strategy_config SET params=:p, updated_at=CURRENT_TIMESTAMP, updated_by='web' WHERE strategy_name=:n"
        ), {"p": json.dumps(body.params), "n": body.strategy_name})
        db.commit()
        return {"ok": True}
    finally:
        db.close()


@router.post("/settings/deepseek_key")
def set_deepseek_key(body: DeepSeekKey, user: str = Depends(optional_auth)):
    """设置 DeepSeek API Key。"""
    db = get_sync_db()
    try:
        result = db.execute(text(
            "SELECT params FROM strategy_config WHERE strategy_name='global_preference'"
        ))
        row = result.fetchone()
        params = {}
        if row and row.params:
            try:
                params = json.loads(row.params)
            except:
                pass
        params["deepseek_key"] = body.api_key

        db.execute(text(
            "UPDATE strategy_config SET params=:p, updated_at=CURRENT_TIMESTAMP WHERE strategy_name='global_preference'"
        ), {"p": json.dumps(params)})
        db.commit()

        from app.ai.deepseek_client import reset_client
        reset_client()
        return {"ok": True}
    finally:
        db.close()


# ═══════════════════════════════════════════════
#  LLM 运行时配置（系统设置「LLM 运行时配置」卡片；多档位可切换启用）
#  news_summary/xueqiu_sentiment/Agent 共用启用中档位（get_llm_settings）
# ═══════════════════════════════════════════════

class LLMConfig(BaseModel):
    id: str = ""            # 空=新增档位
    name: str = ""
    api_key: str = ""       # 空=保留已存值
    base_url: str = ""
    model: str = ""
    rpm: int = 0            # 0=保留已存值/默认
    workers: int = 0
    activate: bool = False  # 保存后设为启用


class LLMProfileRef(BaseModel):
    id: str


def _read_llm_row(db):
    row = db.execute(text(
        "SELECT params FROM strategy_config WHERE strategy_name='llm_config'")).fetchone()
    return (json.loads(row[0]) if isinstance(row[0], str) else (row[0] or {})) if row else {}


def _write_llm_row(db, cfg):
    db.execute(text("""
        INSERT INTO strategy_config (strategy_name, display_name, enabled, params)
        VALUES ('llm_config', '大模型运行时配置', true, :p)
        ON CONFLICT (strategy_name) DO UPDATE SET params=:p, updated_at=CURRENT_TIMESTAMP
    """), {"p": json.dumps(cfg, ensure_ascii=False)})
    db.commit()


def _load_llm_profiles(db):
    """读档位并归一化（旧平铺结构自动迁移为第一档位）。"""
    from app.llm_runtime import read_profiles
    return read_profiles(db)


@router.get("/llm_config")
def get_llm_config(user: str = Depends(optional_auth)):
    """LLM 档位列表（key 只回尾号掩码，明文不出接口）；顶层字段为启用中档位快照（兼容）。"""
    db = get_sync_db()
    try:
        data = _load_llm_profiles(db)
        profiles = []
        for p in data["profiles"]:
            key = p.get("api_key") or ""
            profiles.append({
                "id": p["id"], "name": p.get("name") or "",
                "configured": bool(key),
                "key_tail": key[-4:] if key else "",
                "base_url": p.get("base_url") or "",
                "model": p.get("model") or "",
                "rpm": int(p.get("rpm") or 0),
                "workers": int(p.get("workers") or 0),
            })
        active = next((p for p in profiles if p["id"] == data["active_id"]), None)
        return {
            "active_id": data["active_id"], "profiles": profiles,
            # 启用中档位快照（模型执行监测卡等沿用旧字段）
            "configured": bool(active and active["configured"]),
            "key_tail": active["key_tail"] if active else "",
            "base_url": active["base_url"] if active else "",
            "model": active["model"] if active else "",
            "rpm": active["rpm"] if active else 0,
            "workers": active["workers"] if active else 0,
        }
    finally:
        db.close()


@router.post("/llm_config")
def save_llm_config(body: LLMConfig, user: str = Depends(optional_auth)):
    """保存单个 LLM 档位。id 空=新增；api_key 留空=保留已存值（明文不回传前端，避免覆盖）。"""
    import uuid
    db = get_sync_db()
    try:
        data = _load_llm_profiles(db)
        profiles = data["profiles"]
        pid = body.id.strip()
        if pid:
            target = next((p for p in profiles if p["id"] == pid), None)
            if target is None:
                raise HTTPException(404, f"档位不存在: {pid}")
        else:
            pid = uuid.uuid4().hex[:8]
            target = {"id": pid}
            profiles.append(target)
        if body.name.strip():
            target["name"] = body.name.strip()
        if body.api_key.strip():
            target["api_key"] = body.api_key.strip()
        if body.base_url.strip():
            target["base_url"] = body.base_url.strip()
        if body.model.strip():
            target["model"] = body.model.strip()
        if body.rpm > 0:
            target["rpm"] = body.rpm
        if body.workers > 0:
            target["workers"] = body.workers
        active_id = data["active_id"]
        if body.activate or not active_id:
            active_id = pid
        _write_llm_row(db, {"active_id": active_id, "profiles": profiles})
        return {"ok": True, "id": pid, "active_id": active_id,
                "key_tail": (target.get("api_key") or "")[-4:]}
    finally:
        db.close()


@router.post("/llm_config/activate")
def activate_llm_config(body: LLMProfileRef, user: str = Depends(optional_auth)):
    """切换启用中的 LLM 档位（全局生效，无需重启）。"""
    db = get_sync_db()
    try:
        data = _load_llm_profiles(db)
        if not any(p["id"] == body.id for p in data["profiles"]):
            raise HTTPException(404, f"档位不存在: {body.id}")
        _write_llm_row(db, {"active_id": body.id, "profiles": data["profiles"]})
        return {"ok": True, "active_id": body.id}
    finally:
        db.close()


@router.post("/llm_config/delete")
def delete_llm_config(body: LLMProfileRef, user: str = Depends(optional_auth)):
    """删除 LLM 档位。至少保留一套；删除启用中档位时回落到第一个剩余档位。"""
    db = get_sync_db()
    try:
        data = _load_llm_profiles(db)
        rest = [p for p in data["profiles"] if p["id"] != body.id]
        if len(rest) == len(data["profiles"]):
            raise HTTPException(404, f"档位不存在: {body.id}")
        if not rest:
            raise HTTPException(422, "至少保留一套配置，不能删除")
        active_id = data["active_id"]
        if active_id == body.id:
            active_id = rest[0]["id"]
        _write_llm_row(db, {"active_id": active_id, "profiles": rest})
        return {"ok": True, "active_id": active_id}
    finally:
        db.close()


@router.post("/llm_config/test")
def test_llm_config(body: LLMConfig, user: str = Depends(optional_auth)):
    """连通性测试：显式覆盖值 > 指定档位(id) > 启用中档位。单次小请求计耗时。"""
    import time as _t
    from openai import OpenAI
    db = get_sync_db()
    try:
        data = _load_llm_profiles(db)
        prof = next((p for p in data["profiles"] if p["id"] == body.id.strip()), None) \
            if body.id.strip() else None
        from app.llm_runtime import get_llm_settings
        llm = get_llm_settings(db)
        key = body.api_key.strip() or (prof or {}).get("api_key") or llm["api_key"]
        base = body.base_url.strip() or (prof or {}).get("base_url") or llm["base_url"]
        model = body.model.strip() or (prof or {}).get("model") or llm["model"]
        if not key:
            return {"ok": False, "error": "未配置 API Key"}
        t0 = _t.time()
        try:
            from app.llm_runtime import build_client
            client = build_client(key, base, session_id='stone-test', timeout=60)
            from app.llm_metrics import track
            with track(model):
                r = client.chat.completions.create(
                    model=model, temperature=0, max_tokens=512,
                    messages=[{"role": "user", "content": '输出 JSON：{"ok": true}'}])
            dt = int((_t.time() - t0) * 1000)
            content = (r.choices[0].message.content or "").strip()
            return {"ok": bool(content), "latency_ms": dt, "model": model,
                    "sample": content[:80], "error": "" if content else "返回内容为空（思考型模型请增大 max_tokens 或降低温度）"}
        except Exception as e:
            msg = f"{type(e).__name__}: {str(e)[:180]}"
            # 404 几乎总是 base_url 路径错（实测案例：DeepSeek 误填 /anthropic
            # SDK 专用路径）——给出针对性修正提示，不让人猜
            if '404' in msg or 'not_found' in msg.lower():
                msg += "（404 多为 Base URL 不对：应填 OpenAI 兼容端点根地址，如 https://api.deepseek.com，系统自动拼 /chat/completions）"
            return {"ok": False, "latency_ms": int((_t.time() - t0) * 1000),
                    "model": model, "error": msg}
    finally:
        db.close()


@router.get("/llm_config/metrics")
def llm_metrics(user: str = Depends(optional_auth)):
    """大模型调用实时指标：并发/峰值、1 分钟 RPM、成功失败、平均与 P95 时延、最近错误码。

    进程内计数（覆盖 Agent/新闻总结/雪球打分/连通性测试）；CLI 独立进程不计入。
    """
    from app.llm_metrics import snapshot
    return snapshot()
