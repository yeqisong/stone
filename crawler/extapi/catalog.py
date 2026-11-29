"""外部接口目录：厂商 × 类型 × 接口元数据的单一事实源（代码即目录，仿 KEPL 算子目录）。

设计要点：
- 目录只在此登记（不建 DB 表），调用日志按 (vendor, api) 落库，查询时在内存里
  与目录联出名称/分类/统计。新接口先落日志（vendor 自动按域名归户、api 记
  '(未登记)'），目录补一条目即可——不硬编码、可演进。
- `match` 是 URL 片段（子串匹配），仅供 HTTP 类厂商的 resolve_url 归属；
  SDK 类厂商（tushare/baostock/llm）无需 match，接口名即调用名。
- 有意排除：飞书 Bot 推送（消息通道非数据源）、雪球 playwright 洗 cookie
  （浏览器行为，crawler/xueqiu/washer.py）。
"""
from urllib.parse import urlsplit

# 厂商 → {中文名, 域名后缀列表（用于 HTTP 归户；SDK 直连厂商留空）}
VENDORS = {
    'tushare':      {'name': 'Tushare Pro',  'domains': ['tushare.pro']},
    'baostock':     {'name': 'Baostock 证券宝', 'domains': []},
    'eastmoney':    {'name': '东方财富',      'domains': ['eastmoney.com']},
    'sina':         {'name': '新浪财经',      'domains': ['sina.cn', 'sina.com.cn', 'sinajs.cn']},
    'tencent':      {'name': '腾讯行情',      'domains': ['gtimg.cn', 'finance.qq.com']},
    'xueqiu':       {'name': '雪球',          'domains': ['xueqiu.com']},
    'cls':          {'name': '财联社',        'domains': ['cls.cn']},
    'wallstreetcn': {'name': '华尔街见闻',    'domains': ['awtmt.com']},
    'cninfo':       {'name': '巨潮资讯',      'domains': ['cninfo.com.cn']},
    'llm':          {'name': 'LLM 服务',      'domains': []},
}

# 类型 key → 中文名
CATEGORIES = {
    'quote':       '行情K线',
    'realtime':    '盘面实时',
    'fundamental': '财务基本面',
    'moneyflow':   '资金筹码',
    'macro':       '宏观估值',
    'news':        '资讯公告舆情',
    'master':      '主档日历',
    'cb':          '可转债',
    'llm':         'LLM',
}

# 目录条目：vendor / api / category / name / desc / match（URL 片段，可选）
_API_ENTRIES = [
    # ── tushare（SDK，接口名 = pro.<api>）──────────────────────────
    # 行情K线
    ('tushare', 'daily',        'quote', '日线行情', '全市场按交易日拉取，日K主链路（含 0 日常 3 次调用）', None),
    ('tushare', 'index_daily',  'quote', '指数日线', '大盘指数日K（上证/深成等 7 大指数）', None),
    ('tushare', 'fund_daily',   'quote', 'ETF日线', '基金/ETF 日K', None),
    ('tushare', 'fund_adj',     'quote', '基金复权因子', 'ETF 后复权依赖；高积分接口，失败走 baostock 补充', None),
    ('tushare', 'adj_factor',   'quote', '股票复权因子', 'close_hfq 计算；factor_heal 自愈复用', None),
    ('tushare', 'stk_factor',   'quote', '股票因子', '（预留）', None),
    # 财务基本面
    ('tushare', 'daily_basic',      'fundamental', '每日基本面', 'PE/PB/换手/市值等 22 字段', None),
    ('tushare', 'fina_indicator',   'fundamental', '财务指标', 'ROE 等财务指标', None),
    ('tushare', 'income',           'fundamental', '利润表', '按披露计划逐票拉全历史（一致预期底座）', None),
    ('tushare', 'forecast',         'fundamental', '业绩预告', None, None),
    ('tushare', 'express',          'fundamental', '业绩快报', None, None),
    ('tushare', 'dividend',         'fundamental', '分红送转', None, None),
    ('tushare', 'repurchase',       'fundamental', '股票回购', None, None),
    ('tushare', 'stock_company',    'fundamental', '公司基本信息', None, None),
    ('tushare', 'stk_holdernumber', 'fundamental', '股东人数', None, None),
    ('tushare', 'disclosure_date',  'fundamental', '财报披露计划', None, None),
    ('tushare', 'report_rc',        'fundamental', '券商盈利预测', 'PEG 一致预期底座；2000 积分档每天仅 10 次（62s 闸门）', None),
    # 资金筹码
    ('tushare', 'moneyflow',       'moneyflow', '个股资金流', '2010 起已回补', None),
    ('tushare', 'moneyflow_hsgt',  'moneyflow', '沪深港通资金流', None, None),
    ('tushare', 'margin_detail',   'moneyflow', '两融明细', None, None),
    ('tushare', 'top_list',        'moneyflow', '龙虎榜', None, None),
    ('tushare', 'block_trade',     'moneyflow', '大宗交易', None, None),
    ('tushare', 'share_float',     'moneyflow', '限售解禁', None, None),
    ('tushare', 'hk_hold',         'moneyflow', '北向持股', '披露 2024-08 停止，数据源已失效', None),
    # 宏观估值
    ('tushare', 'index_dailybasic', 'macro', '指数估值', 'PE/PB/市值/换手，大盘页估值分位', None),
    ('tushare', 'cn_cpi',           'macro', 'CPI', None, None),
    ('tushare', 'cn_ppi',           'macro', 'PPI', None, None),
    ('tushare', 'cn_m',             'macro', '货币供应', 'M0/M1/M2 同比', None),
    ('tushare', 'cn_gdp',           'macro', 'GDP', None, None),
    ('tushare', 'shibor',           'macro', 'SHIBOR', None, None),
    # 主档日历
    ('tushare', 'stock_basic',      'master', '证券主档', '上市/退市状态；小时级刷新降级为 daily 附带', None),
    ('tushare', 'index_weight',     'master', '指数成分权重', 'PEG 截面成分快照', None),
    ('tushare', 'index_member_all', 'master', '申万行业成分', '分页全量', None),
    # 可转债
    ('tushare', 'cb_basic', 'cb', '转债基本信息', None, None),
    ('tushare', 'cb_daily', 'cb', '转债日线', '最早 2019-01-02', None),
    ('tushare', 'cb_share', 'cb', '转债份额变化', '强赎观察用', None),

    # ── baostock（SDK，接口名 = bs.<api>，补充器）─────────────────
    ('baostock', 'query_trade_dates',         'master',      '交易日历', '交易日历唯一源', None),
    ('baostock', 'query_profit_data',         'fundamental', '盈利数据(季度)', 'ROE 等字段补充器', None),
    ('baostock', 'query_growth_data',         'fundamental', '成长数据(季度)', '营收/净利同比补充器', None),
    ('baostock', 'query_history_k_data_plus', 'quote',       '历史K线', 'ETF 后复权 close_hfq 补充（tushare fund_adj 需高积分）', None),

    # ── 东方财富（HTTP，经 em_get 串行闸门，实测风控 5/s、200/min）──
    ('eastmoney', 'news_7x24',         'news',    '7×24快讯', 'np-weblist 快讯列表（财联社备用源）',
     ['np-weblist.eastmoney.com/comm/web/getFastNewsList']),
    ('eastmoney', 'stock_news_search', 'news',    '个股新闻搜索', 'search-api-web jsonp（关注池个股新闻）',
     ['search-api-web.eastmoney.com']),
    ('eastmoney', 'research_reports',  'news',    '券商研报列表', 'reportapi（qType 0 个股/1 行业）',
     ['reportapi.eastmoney.com']),
    ('eastmoney', 'article_body',      'news',    '资讯正文页', '东财文章页正文抓取',
     ['finance.eastmoney.com', 'caifuhao.eastmoney.com']),
    ('eastmoney', 'zt_pool',           'realtime', '涨停池', 'push2ex getTopicZTPool；对无数据日期静默回退最近交易日',
     ['push2ex.eastmoney.com/getTopicZTPool']),
    ('eastmoney', 'zb_pool',           'realtime', '炸板池', 'push2ex getTopicZBPool',
     ['push2ex.eastmoney.com/getTopicZBPool']),
    ('eastmoney', 'board_list',        'realtime', '行业板块列表', 'push2 clist（496 个含细分，分页）',
     ['push2.eastmoney.com/api/qt/clist']),
    ('eastmoney', 'market_fflow',      'realtime', '大盘主力资金分时', 'push2 fflow/kline（必须走 push2 域）',
     ['push2.eastmoney.com/api/qt/stock/fflow']),

    # ── 新浪财经（HTTP）──────────────────────────────────────────
    ('sina', 'quotes_paged', 'realtime', '全市场行情快照', 'Market_Center.getHQNodeData 分页（约 55-80 页）；日志按整轮聚合记一条',
     ['Market_Center.getHQNodeData']),
    ('sina', 'kline_min5',   'quote',    '5分钟K线', 'CN_MarketDataService.getKLineData（指数量能对比）',
     ['CN_MarketDataService.getKLineData']),

    # ── 腾讯行情（HTTP，多主机轮换）──────────────────────────────
    ('tencent', 'minute_kline',    'quote',    '分钟K线', 'mkline；ifzq/proxy/web 三主机轮换 + 冷却', ['/appstock/app/kline/mkline']),
    ('tencent', 'realtime_quotes', 'realtime', '实时行情快照', 'qt/sqt.gtimg.cn /q= 批量（≤50/批）',
     ['qt.gtimg.cn', 'sqt.gtimg.cn']),
    ('tencent', 'minute_trend',    'quote',    '当日分时', 'minute/query（指数分时组）', ['/appstock/app/minute/query']),
    ('tencent', 'stock_tape',      'quote',    '个股分时明细', 'stock.gtimg detail timeline/data（详情页弹窗）',
     ['stock.gtimg.cn/data/index.php']),

    # ── 雪球 / 财联社 / 华尔街见闻 / 巨潮（HTTP）─────────────────
    ('xueqiu', 'posts_search', 'news', '个股讨论帖', 'symbol search/status.json；登录 cookie + WAF 挑战检测',
     ['api.xueqiu.com']),
    ('cls', 'telegraph', 'news', '财联社电报', 'roll/get_roll_list；本地 md5(sha1()) 签名（快讯主源）',
     ['roll/get_roll_list']),
    ('wallstreetcn', 'lives', 'news', '华尔街见闻快讯', 'apiv1/content/lives', ['apiv1/content/lives']),
    ('cninfo', 'orgid_map', 'master', '巨潮 orgId 映射', 'szse_stock.json 全量映射', ['szse_stock.json']),
    ('cninfo', 'notices',   'news',   '公告列表', 'hisAnnouncement/query（公告采集）', ['hisAnnouncement/query']),

    # ── LLM（OpenAI 兼容端点，DeepSeek 等；strategy_config.llm_config 可配）──
    ('llm', 'chat_completions', 'llm', '对话补全', '摘要/情绪打分/Agent 对话；只记 model/tokens，不记消息正文', None),
]

# 便捷结构：match 片段 → (vendor, api)；域名后缀 → vendor
_MATCH_INDEX: dict[str, tuple[str, str]] = {}
for _v, _a, _c, _n, _d, _m in _API_ENTRIES:
    for _frag in (_m or []):
        _MATCH_INDEX[_frag] = (_v, _a)

_DOMAIN_INDEX: list[tuple[str, str]] = []   # (域名后缀, vendor)，长后缀优先
for _v, _meta in VENDORS.items():
    for _dom in _meta['domains']:
        _DOMAIN_INDEX.append((_dom, _v))
_DOMAIN_INDEX.sort(key=lambda x: -len(x[0]))

# 目录查询索引：(vendor, api) → 元数据
CATALOG_INDEX: dict[tuple[str, str], dict] = {
    (_v, _a): {'vendor': _v, 'api': _a, 'category': _c, 'name': _n, 'desc': _d}
    for _v, _a, _c, _n, _d, _m in _API_ENTRIES
}

UNKNOWN_API = '(未登记)'


def resolve_vendor(url: str) -> str | None:
    """按域名后缀归户（最长后缀优先）；SDK 直连厂商无域名不在此识别。"""
    try:
        host = (urlsplit(url).hostname or '').lower()
    except Exception:
        return None
    if not host:
        return None
    for dom, vendor in _DOMAIN_INDEX:
        if host == dom or host.endswith('.' + dom):
            return vendor
    return None


def resolve_url(url: str) -> tuple[str | None, str | None]:
    """URL → (vendor, api)。厂商按域名后缀，接口按 match 片段；未登记返回 (vendor, None)。"""
    vendor = resolve_vendor(url)
    if vendor is None:
        return None, None
    for frag, (v, a) in _MATCH_INDEX.items():
        if v == vendor and frag in url:
            return v, a
    return vendor, None
