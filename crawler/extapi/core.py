"""外部接口调用日志：统一记录管道（生产者-消费者，旁路观测）。

设计约束（对齐 app/lineage.py 的「绝不影响主链路」纪律）：
- record_call / record_http 只做入队，**永不抛异常、永不阻塞调用方**；
  队列满则丢弃并计数告警。
- 落库由进程内懒启动的 daemon flusher 线程批量写（每 2s 或 200 条），
  写失败只记 warning；独立进程（补数脚本）各自起各自的线程，互不干扰。
- 保留 90 天：flusher 线程内按北京时间自然日每天清理一次，不依赖 cron。
- source（调用方归属）：显式传参 > set_source 上下文（DAG 节点/任务可设置）
  > sys._getframe 向上找第一个非本包帧（best-effort，探测失败为 None）。

表：ext_api_call_log（DDL 见 app/db/schema.py）。
"""
import atexit
import json
import queue
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from loguru import logger

from crawler.extapi.catalog import UNKNOWN_API, resolve_url

RETENTION_DAYS = 90
_QUEUE_MAX = 5000
_FLUSH_INTERVAL = 2.0
_FLUSH_BATCH = 200
_MAX_STR = 100          # 单个字符串参数截断
_MAX_LIST = 20          # 列表参数截断项数
_MAX_JSON = 1024        # params 整体截断（字节）
# 敏感/大体积字段一律不入日志（LLM 消息正文、密钥类）
_DENY_KEYS = {'token', 'api_key', 'apikey', 'access_key', 'password', 'secret',
              'messages', 'prompt', 'content', 'body', 'data'}

_CST = timezone(timedelta(hours=8))
_queue: 'queue.Queue[dict]' = queue.Queue(maxsize=_QUEUE_MAX)
_lock = threading.Lock()
_flusher: Optional[threading.Thread] = None
_dropped = 0
_dropped_warned = 0
_last_cleanup_day: Optional[date] = None
_source_local = threading.local()


# ── 调用方归属 ────────────────────────────────────────────────────

def set_source(name: str) -> None:
    """当前线程后续 record 的 source 标签（DAG 节点/补数任务用完应 clear）。"""
    _source_local.source = name


def clear_source() -> None:
    _source_local.source = None


def _detect_source(depth: int = 2) -> Optional[str]:
    """向上找第一个既不在本包、也不在 contextlib 的帧的模块名。"""
    try:
        frame = sys._getframe(depth)
    except ValueError:
        return None
    for _ in range(8):
        if frame is None:
            return None
        name = frame.f_globals.get('__name__', '')
        if name and not name.startswith('crawler.extapi') and name != 'contextlib':
            return name[:80]
        frame = frame.f_back
    return None


# ── 参数清洗 ──────────────────────────────────────────────────────

def _clean_value(v, depth: int = 0):
    if depth > 3:
        return '…'
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, str):
        return v[:_MAX_STR]
    if isinstance(v, (list, tuple, set)):
        items = list(v)[:_MAX_LIST]
        return [_clean_value(x, depth + 1) for x in items]
    if isinstance(v, dict):
        return {str(k)[:_MAX_STR]: _clean_value(val, depth + 1)
                for k, val in list(v.items())[:_MAX_LIST]}
    return str(v)[:_MAX_STR]


def _clean_params(params) -> str:
    """参数摘要 → JSON 串：剔除敏感键、截断长值，整体 ≤1KB。失败返回 '{}'。"""
    try:
        if not params:
            return '{}'
        if isinstance(params, str):
            return params[:_MAX_JSON]
        cleaned = {str(k)[:_MAX_STR]: _clean_value(v)
                   for k, v in params.items()
                   if str(k).lower() not in _DENY_KEYS}
        s = json.dumps(cleaned, ensure_ascii=False, default=str)
        return s[:_MAX_JSON]
    except Exception:
        return '{}'


# ── 记录入口 ──────────────────────────────────────────────────────

def _safe_int(v):
    """宽松转 int：垃圾值返回 None（绝不因字段类型丢整条日志）。"""
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def record_call(vendor: str, api: str, *, params=None, rows=None, ok: bool = True,
                error: str = None, duration_ms: int = None, source: str = None) -> None:
    """记录一次外部接口调用。永不抛异常、不阻塞。"""
    try:
        if not vendor:
            vendor = 'unknown'
        src = (source or getattr(_source_local, 'source', None) or _detect_source())
        item = {
            'vendor': str(vendor)[:24],
            'api': (str(api) if api else UNKNOWN_API)[:64],
            'ok': bool(ok),
            'rows': _safe_int(rows),
            'duration_ms': _safe_int(duration_ms),
            'params': _clean_params(params),
            'error': (str(error)[:300] if error else None),
            'source': (str(src)[:80] if src else None),
            'created_at': datetime.now(_CST),
        }
        _ensure_flusher()
        try:
            _queue.put_nowait(item)
        except queue.Full:
            global _dropped, _dropped_warned
            _dropped += 1
            if _dropped - _dropped_warned >= 500:
                _dropped_warned = _dropped
                logger.warning(f'[extapi] 日志队列满，已累计丢弃 {_dropped} 条')
    except Exception:
        pass  # 台账是旁路，绝不影响主链路


def record_http(*, url: str, ok: bool = True, status: int = None, rows=None,
                error: str = None, duration_ms: int = None, params=None,
                source: str = None) -> None:
    """记录一次外部 HTTP 调用：厂商按域名归户，接口按目录 match 归属；
    未登记的 URL 也落日志（api='(未登记)'，url 入 params），目录补条目即可。"""
    try:
        vendor, api_key = resolve_url(url)
        p = {'url': str(url)[:_MAX_STR]}
        if status is not None:
            p['status'] = status
        if isinstance(params, dict):
            p.update(params)
        record_call(vendor or 'unknown', api_key or UNKNOWN_API,
                    params=p, rows=rows, ok=ok, error=error,
                    duration_ms=duration_ms, source=source)
    except Exception:
        pass


from contextlib import contextmanager  # noqa: E402


@contextmanager
def tracked(vendor: str, api: str, *, params=None, source: str = None):
    """计时上下文：with tracked('vendor','api') as t: ...; t['rows']=n。
    正常退出记成功，抛异常记失败并原样上抛。"""
    holder: dict = {'rows': None}
    t0 = time.monotonic()
    try:
        yield holder
    except Exception as e:
        record_call(vendor, api, params=params, rows=holder.get('rows'), ok=False,
                    error=str(e), duration_ms=int((time.monotonic() - t0) * 1000),
                    source=source)
        raise
    record_call(vendor, api, params=params, rows=holder.get('rows'), ok=True,
                duration_ms=int((time.monotonic() - t0) * 1000), source=source)


# ── flusher 线程 ─────────────────────────────────────────────────

def _ensure_flusher() -> None:
    global _flusher
    if _flusher is not None and _flusher.is_alive():
        return
    with _lock:
        if _flusher is not None and _flusher.is_alive():
            return
        _flusher = threading.Thread(target=_flusher_loop, daemon=True, name='extapi-flusher')
        _flusher.start()


def _flusher_loop() -> None:
    buf: list[dict] = []
    while True:
        try:
            item = _queue.get(timeout=_FLUSH_INTERVAL)
            buf.append(item)
            while len(buf) < _FLUSH_BATCH:
                try:
                    buf.append(_queue.get_nowait())
                except queue.Empty:
                    break
        except queue.Empty:
            pass
        if buf:
            _write_rows(buf)
            buf = []
        _maybe_cleanup()


def _write_rows(items: list[dict]) -> bool:
    """批量落库。DB 连接懒导入（crawler 层惯例，见 crawler/backfill.py）。"""
    if not items:
        return True
    try:
        from app.db.connection import SyncSessionLocal
        from sqlalchemy import text
        db = SyncSessionLocal()
        try:
            db.execute(text(
                "INSERT INTO ext_api_call_log "
                "(vendor, api, ok, rows, duration_ms, params, error, source, created_at) "
                "VALUES (:vendor, :api, :ok, :rows, :duration_ms, CAST(:params AS jsonb), "
                ":error, :source, :created_at)"), items)
            db.commit()
            return True
        finally:
            db.close()
    except Exception as e:
        try:
            logger.warning(f'[extapi] 调用日志落库失败（丢弃 {len(items)} 条，不影响主链路）: {str(e)[:160]}')
        except Exception:
            pass
        return False


def _maybe_cleanup() -> None:
    """按北京时间自然日每天一次：删除超过保留期的日志。"""
    global _last_cleanup_day
    today = datetime.now(_CST).date()
    if _last_cleanup_day == today:
        return
    _last_cleanup_day = today
    try:
        from app.db.connection import SyncSessionLocal
        from sqlalchemy import text
        db = SyncSessionLocal()
        try:
            db.execute(text(
                "DELETE FROM ext_api_call_log "
                "WHERE created_at < CURRENT_TIMESTAMP - MAKE_INTERVAL(days => :d)"),
                {'d': RETENTION_DAYS})
            db.commit()
        finally:
            db.close()
    except Exception:
        pass


def flush(timeout: float = 5.0) -> int:
    """尽力排空队列并落库（测试与退出前用）；返回剩余未写入条数。"""
    buf: list[dict] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            buf.append(_queue.get(timeout=0.2))
        except queue.Empty:
            break
    if buf:
        _write_rows(buf)
    return _queue.qsize()


atexit.register(flush, 3.0)
