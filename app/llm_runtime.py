"""LLM 运行时配置解析——strategy_config('llm_config') 优先，回落 .env。

系统设置「LLM 运行时配置」卡片写入此处（多套档位/启用切换/key/模型/并发/RPM），
改配置无需改 .env 重启。rpm/workers 默认保守：企业 key 实测 8 并发全 429 限速
（2026-10-26，code 1302）、单发 28s/次正常——调用方（news_summary/xueqiu_sentiment
及其 DAG 节点）一律从这里取并发与限速参数，不要直接用模块常量。

存储结构（strategy_config('llm_config').params）：
    {"active_id": "default", "profiles": [{id, name, api_key, base_url, model,
                                           models, rpm, workers}, ...]}
旧平铺结构（顶层 api_key/base_url/model，无 profiles）在读时自动迁移为第一个档位
（id=default），幂等兼容；保存时落新格式。
"""
import json

from sqlalchemy import text

# OpenCode Go（订阅制聚合网关）要求：稳定的会话标识头 x-opencode-session（路由与
# prompt 缓存优化）+ 明确的客户端 UA（文档要求不要用通用 SDK 名）。只对 opencode.ai
# 端点注入，其它 OpenAI 兼容服务保持原样。
APP_UA = 'stone-monitor/3.x (internal agent)'


def build_client(api_key: str = '', base_url: str = '', *, session_id: str = 'stone',
                 timeout: float = 180):
    """按运行时配置构建 OpenAI 兼容客户端（缺省取 get_llm_settings）。

    session_id：同一对话/同一批任务用稳定值（Agent 用会话 id，批量任务用任务名）。
    """
    from openai import OpenAI
    cfg = None
    if not api_key or not base_url:
        cfg = get_llm_settings()
        api_key = api_key or cfg['api_key']
        base_url = base_url or cfg['base_url']
    headers = {}
    if 'opencode.ai' in (base_url or ''):
        headers = {'x-opencode-session': session_id, 'User-Agent': APP_UA}
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout,
                    default_headers=headers or None)
    # 调用日志统一拦截：客户端创建点包一层代理（Agent/批量打分/摘要全走这里），
    # chat.completions 调用自动落 ext_api_call_log（只记 model/tokens，不记消息正文）
    from crawler.extapi import trace_llm_client
    return trace_llm_client(client, vendor='llm')

CFG_KEY = "llm_config"
DEFAULTS = {"rpm": 6, "workers": 2}
DEFAULT_PROFILE_ID = "default"
_PROFILE_FIELDS = ("api_key", "base_url", "model", "models", "model_list", "rpm", "workers")


def normalize_profiles(raw) -> dict:
    """llm_config params → 归一化 {active_id, profiles: [...]}。

    - 旧平铺结构：顶层字段包成第一个档位（id=default）——存量配置自动成为第一套；
    - 新结构：逐档补齐 id/name 缺省；
    - active_id 缺失/悬空时回落第一个档位；空配置返回空档位列表。
    幂等：对归一化结果重复调用结果不变。
    """
    if not isinstance(raw, dict):
        raw = {}
    profiles = raw.get("profiles")
    if not isinstance(profiles, list) or not profiles:
        if any(k in raw for k in _PROFILE_FIELDS):
            profiles = [{k: raw[k] for k in _PROFILE_FIELDS if k in raw}]
        else:
            profiles = []
    profiles = [dict(p) for p in profiles if isinstance(p, dict)]
    for i, p in enumerate(profiles):
        if not p.get("id"):
            p["id"] = DEFAULT_PROFILE_ID if i == 0 else f"p{i + 1}"
        if not p.get("name"):
            p["name"] = "主配置" if i == 0 else f"配置 {i + 1}"
    ids = [p["id"] for p in profiles]
    active = raw.get("active_id")
    if active not in ids:
        active = ids[0] if ids else ""
    return {"active_id": active, "profiles": profiles}


def read_profiles(db=None) -> dict:
    """读 llm_config 行并归一化为多档位结构（旧平铺自动迁移）。

    db 传入时复用调用方连接（不 commit/close）；传 None 则自开自关。
    """
    own = db is None
    if own:
        from app.db.connection import get_sync_db
        db = get_sync_db()
    raw = {}
    try:
        row = db.execute(text(
            "SELECT params FROM strategy_config WHERE strategy_name=:k"), {"k": CFG_KEY}).fetchone()
        raw = (json.loads(row[0]) if isinstance(row[0], str) else (row[0] or {})) if row else {}
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        if own:
            try:
                db.close()
            except Exception:
                pass
    return normalize_profiles(raw)


def get_llm_settings(db=None) -> dict:
    """返回生效配置（启用中的档位）：DB('llm_config') 覆盖 env（settings.llm_config）兜底。

    返回形状与单配置时代一致（api_key/base_url/model/models/rpm/workers），消费方
    （Agent/新闻总结/雪球打分/批量节点）无感知。db 传入时复用调用方连接。
    """
    from app.config import settings

    data = read_profiles(db)
    profiles = data["profiles"]
    cfg = next((p for p in profiles if p["id"] == data["active_id"]), None)
    if cfg is None and profiles:
        cfg = profiles[0]
    cfg = cfg or {}
    env = settings.llm_config
    model = cfg.get("model") or env["model"] or ""
    # 可选模型清单：档位内可配置 models（数组或逗号分隔），用于会话级切换；
    # 未配置时至少包含默认模型，前端仍是单选项。
    raw_models = cfg.get("models") or cfg.get("model_list") or []
    if isinstance(raw_models, str):
        raw_models = [x.strip() for x in raw_models.replace("\n", ",").split(",") if x.strip()]
    models = [str(x).strip() for x in (raw_models or []) if str(x).strip()]
    if model and model not in models:
        models.insert(0, model)
    return {
        "api_key": cfg.get("api_key") or env["api_key"] or "",
        "base_url": cfg.get("base_url") or env["base_url"] or "",
        "model": model,
        "models": models,
        "rpm": int(cfg.get("rpm") or DEFAULTS["rpm"]),
        "workers": int(cfg.get("workers") or DEFAULTS["workers"]),
    }
