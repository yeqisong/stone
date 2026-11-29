"""外部接口调用日志（crawler/extapi）：

- catalog：接口目录单一事实源（厂商 × 类型 × 元数据，代码即目录）
- core：record_call / record_http / tracked —— 统一记录管道（旁路观测，绝不影响主链路）
- trace：trace_pro_api / trace_module / trace_llm_client —— 代理模式统一拦截原语
- reader：api_stats / catalog_payload / query_logs —— 查询与统计（API 层薄壳用）

接线约定：各数据源在「客户端创建点」包一层代理（或在唯一 HTTP 出口调
record_http），调用点零改动；新数据源先用 record_http 记录（未登记 URL
归 '(未登记)'），再在 catalog 补条目。
"""
from crawler.extapi.catalog import resolve_url, resolve_vendor  # noqa: F401
from crawler.extapi.core import (  # noqa: F401
    RETENTION_DAYS,
    clear_source,
    flush,
    record_call,
    record_http,
    set_source,
    tracked,
)
from crawler.extapi.trace import (  # noqa: F401
    trace_llm_client,
    trace_module,
    trace_pro_api,
)
