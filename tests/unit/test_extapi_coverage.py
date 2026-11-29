"""外部接口拦截覆盖守卫（v3.30.0 约定的强制化）。

约定：新外部调用要么走统一出口（tencent _traced_get / news _session_request /
record_http / tracked），要么在接入时补 record_http + catalog 条目。本测试扫描
app/ 与 crawler/ 下所有裸 requests 调用点，出现白名单之外的新调用点直接失败——
「涉及的外部接口太多了」，靠 review 记不住，靠扫描不会漏。

白名单 = 已接线文件（原始 HTTP 调用允许出现在这些文件里，日志在外层统一聚合
记录）；每个白名单文件同时断言其接线锚点仍在（拆掉拦截也会红）。
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HTTP_RE = re.compile(r"\brequests\.(?:get|post|put|delete|patch|request)\s*\(")

# 已接线的文件：裸 requests 调用只允许出现在这里（日志在外层统一聚合记录）
WIRED = {
    "crawler/adapters/tencent_adapter.py": "_traced_get",          # 腾讯全部 HTTP 唯一出口
    "crawler/news/sources.py": "record_http",                      # 东财/财联社/见闻/巨潮唯一出口
    "app/market_realtime.py": "record_http",                       # 新浪 5 分钟 K（sina/kline_min5）
    "app/treemap_intraday.py": "tracked('sina', 'quotes_paged')",  # 全市场分页整轮聚合
    "app/api/stock.py": "tracked('tencent', 'stock_tape'",         # 个股分时明细聚合（带 params kwargs）
}


class TestExtapiCallCoverage:
    def test_no_untraced_requests_calls(self):
        offenders = []
        for subdir in ("app", "crawler"):
            for py in (ROOT / subdir).rglob("*.py"):
                rel = py.relative_to(ROOT).as_posix()
                text = py.read_text(encoding="utf-8", errors="replace")
                for m in HTTP_RE.finditer(text):
                    line = text[:m.start()].count("\n") + 1
                    if rel not in WIRED:
                        offenders.append(f"{rel}:{line}")
        assert not offenders, (
            "发现未接外部接口日志的 requests 调用点（新数据源接线约定：HTTP 走唯一出口 "
            "record_http，或客户端创建点包 trace 代理；未登记 URL 先落日志再补 catalog 条目）：\n"
            + "\n".join(offenders)
        )

    def test_wired_files_keep_their_anchor(self):
        for rel, anchor in WIRED.items():
            py = ROOT / rel
            assert py.exists(), rel
            text = py.read_text(encoding="utf-8", errors="replace")
            assert anchor in text, f"{rel} 的拦截接线锚点丢失：{anchor}"
