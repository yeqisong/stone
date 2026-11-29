"""统一拦截原语：代理模式（Decorator/Proxy），一处包裹覆盖全部调用点。

三个原语对应三类外部依赖：
- trace_pro_api：tushare pro 客户端（属性即端点，__getattr__ 统一拦截，
  覆盖 adapter 与各直连脚本的全部调用点）
- trace_module：模块级 SDK 函数（baostock 的 bs.query_*）
- trace_llm_client：OpenAI 兼容客户端（只拦 chat.completions.create，
  只记 model/tokens，**永不记消息正文**）

各数据源在「客户端创建点」包一层即可，调用点零改动——边界清晰，
后续新增调用自动纳入日志。
"""
import time
import types

from crawler.extapi.core import record_call

_UNKNOWN_API_FALLBACK = None  # 代理类厂商接口名即属性名/固定值，无需目录兜底


def _rows_of(res):
    """DataFrame/list/其它 → 行数；无法计数返回 None。"""
    try:
        n = len(res)
        return n if isinstance(n, int) else None
    except Exception:
        return None


def trace_pro_api(client, vendor: str = 'tushare'):
    """tushare pro 客户端代理：任意端点属性调用（pro.daily(...) 等）统一记录。"""
    class _ProProxy:
        def __getattr__(self, name):
            attr = getattr(client, name)
            if not callable(attr):
                return attr

            def wrapper(*args, **kwargs):
                t0 = time.monotonic()
                try:
                    res = attr(*args, **kwargs)
                except Exception as e:
                    record_call(vendor, name, params=_call_params(args, kwargs),
                                ok=False, error=str(e),
                                duration_ms=_ms(t0))
                    raise
                record_call(vendor, name, params=_call_params(args, kwargs),
                            rows=_rows_of(res), ok=True, duration_ms=_ms(t0))
                return res
            return wrapper
    return _ProProxy()


def _call_params(args, kwargs) -> dict:
    p = dict(kwargs) if kwargs else {}
    if args:
        p['_args'] = list(args[:2])
    return p


def _ms(t0: float) -> int:
    return int((time.monotonic() - t0) * 1000)


def trace_module(mod, names, vendor: str):
    """模块级 SDK 函数代理（baostock：bs.query_* → traced namespace）。"""
    def _wrap(fn, name):
        def wrapper(*args, **kwargs):
            t0 = time.monotonic()
            try:
                res = fn(*args, **kwargs)
            except Exception as e:
                record_call(vendor, name, params=_call_params(args, kwargs),
                            ok=False, error=str(e), duration_ms=_ms(t0))
                raise
            record_call(vendor, name, params=_call_params(args, kwargs),
                        rows=_rows_of(res), ok=True, duration_ms=_ms(t0))
            return res
        return wrapper
    return types.SimpleNamespace(**{n: _wrap(getattr(mod, n), n) for n in names})


def trace_llm_client(client, vendor: str = 'llm'):
    """OpenAI 兼容客户端代理：拦 chat.completions.create。

    只记 model / tokens / 耗时，params 清洗层还会兜底剔除 messages 等敏感键
    （见 core._DENY_KEYS）——对话正文永远不落日志。
    """
    def _wrap_create(create):
        def wrapper(*args, **kwargs):
            t0 = time.monotonic()
            model = kwargs.get('model') or (args[0] if args else None)
            try:
                res = create(*args, **kwargs)
            except Exception as e:
                record_call(vendor, 'chat_completions', params={'model': model},
                            ok=False, error=str(e), duration_ms=_ms(t0))
                raise
            p = {'model': model}
            usage = getattr(res, 'usage', None)
            if usage is not None:
                p['prompt_tokens'] = getattr(usage, 'prompt_tokens', None)
                p['completion_tokens'] = getattr(usage, 'completion_tokens', None)
            record_call(vendor, 'chat_completions', params=p,
                        rows=_rows_of(getattr(res, 'choices', None)) or 1,
                        ok=True, duration_ms=_ms(t0))
            return res
        return wrapper

    class _CompletionsNS:
        def __init__(self, inner):
            object.__setattr__(self, '_inner', inner)

        def __getattr__(self, name):
            attr = getattr(object.__getattribute__(self, '_inner'), name)
            if name == 'create' and callable(attr):
                return _wrap_create(attr)
            return attr

    class _ChatNS:
        def __init__(self, inner):
            object.__setattr__(self, '_inner', inner)

        def __getattr__(self, name):
            attr = getattr(object.__getattribute__(self, '_inner'), name)
            if name == 'completions' and not isinstance(attr, _CompletionsNS):
                return _CompletionsNS(attr)
            return attr

    class _ClientNS:
        def __init__(self, inner):
            object.__setattr__(self, '_inner', inner)

        def __getattr__(self, name):
            attr = getattr(object.__getattribute__(self, '_inner'), name)
            if name == 'chat' and not isinstance(attr, _ChatNS):
                return _ChatNS(attr)
            return attr

    return _ClientNS(client)
