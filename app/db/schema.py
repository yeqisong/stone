"""数据库 Schema 定义与管理。使用原生 SQL 确保与 PRD DDL 一致。"""
from loguru import logger
from sqlalchemy import text

SCHEMA_VERSION = 1

# ── 建表 SQL（按依赖顺序）──

CREATE_TRADE_CALENDAR = """
CREATE TABLE IF NOT EXISTS trade_calendar (
    cal_date     DATE NOT NULL,
    is_trade_day BOOLEAN NOT NULL,
    exchange     VARCHAR(4) NOT NULL,
    PRIMARY KEY (cal_date, exchange)
);
CREATE INDEX IF NOT EXISTS idx_tc_date ON trade_calendar (cal_date, is_trade_day);
"""

CREATE_STOCK_MASTER = """
CREATE TABLE IF NOT EXISTS stock_master (
    stock_code  VARCHAR(6) NOT NULL,
    stock_name  VARCHAR(30) NOT NULL,
    exchange    VARCHAR(4) NOT NULL,
    ipo_date    DATE,
    status      VARCHAR(10) DEFAULT 'N',
    stock_type  VARCHAR(10) DEFAULT 'stock',
    status_date DATE,
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, stock_type)
);
CREATE INDEX IF NOT EXISTS idx_sm_status ON stock_master (status, exchange);
"""

CREATE_DAILY_QUOTE = """
CREATE TABLE IF NOT EXISTS daily_quote (
    id                SERIAL,
    trade_date        DATE NOT NULL,
    exchange          VARCHAR(4) NOT NULL,
    stock_code        VARCHAR(6) NOT NULL,
    stock_name        VARCHAR(30) NOT NULL,
    open              NUMERIC(10,2) NOT NULL,
    high              NUMERIC(10,2) NOT NULL,
    low               NUMERIC(10,2) NOT NULL,
    close             NUMERIC(10,2) NOT NULL,
    close_hfq         NUMERIC(10,3),
    close_qfq         NUMERIC(10,3),
    -- 注意：以下两个因子列只有 DDL 默认值，每日 UPSERT（crawler/writers.py）不写它们，
    -- 全仓唯一写入端是 crawler/backfill.py 的存量 UPDATE，实测普遍恒为 1.0。
    -- 要把后复权价换算成真实价请用 close / close_hfq 的比值（app/api/pricing.py），勿用本列。
    adj_factor_hfq    NUMERIC(10,6) DEFAULT 1.000000,
    adj_factor_qfq    NUMERIC(10,6) DEFAULT 1.000000,
    is_ex_date        BOOLEAN DEFAULT false,
    ex_date_confirmed BOOLEAN DEFAULT false,
    is_suspended      BOOLEAN DEFAULT false,
    volume            BIGINT NOT NULL,
    amount            NUMERIC(18,2) NOT NULL,
    turnover          NUMERIC(8,4),
    created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_dq_unique ON daily_quote (stock_code, exchange, trade_date);
CREATE INDEX IF NOT EXISTS idx_dq_date ON daily_quote (trade_date);
CREATE INDEX IF NOT EXISTS idx_dq_stock_date ON daily_quote (stock_code, trade_date DESC);
CREATE INDEX IF NOT EXISTS idx_dq_exchange_date ON daily_quote (exchange, trade_date DESC);
CREATE INDEX IF NOT EXISTS idx_dq_ex_date ON daily_quote (is_ex_date, ex_date_confirmed);
"""

CREATE_INDEX_DAILY_QUOTE = """
CREATE TABLE IF NOT EXISTS index_daily_quote (
    trade_date DATE NOT NULL,
    index_code VARCHAR(16) NOT NULL,
    index_name VARCHAR(64) NOT NULL,
    open       NUMERIC(10,2) NOT NULL,
    high       NUMERIC(10,2) NOT NULL,
    low        NUMERIC(10,2) NOT NULL,
    close      NUMERIC(10,2) NOT NULL,
    volume        BIGINT NOT NULL,
    amount        NUMERIC(18,2) NOT NULL,
    is_suspended  BOOLEAN DEFAULT false,
    PRIMARY KEY (trade_date, index_code)
);
"""


CREATE_PORTFOLIO = """
CREATE TABLE IF NOT EXISTS portfolio (
    id          SERIAL PRIMARY KEY,
    user_id     INT REFERENCES users(id) ON DELETE RESTRICT,
    stock_code  VARCHAR(6) NOT NULL,
    stock_name  VARCHAR(30) NOT NULL,
    exchange    VARCHAR(4) NOT NULL,
    quantity    INTEGER NOT NULL CHECK (quantity >= 0),
    cost_price  NUMERIC(10,3) NOT NULL DEFAULT 0,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    is_active   BOOLEAN NOT NULL DEFAULT true,
    notes       VARCHAR(200) DEFAULT ''
);
"""

# ── 自选/自定义分组（v3.11：持仓页 tab 化 + 详情页分组标签）──

CREATE_WATCH_GROUPS = """
CREATE TABLE IF NOT EXISTS watch_groups (
    id          SERIAL PRIMARY KEY,
    user_id     INT REFERENCES users(id) ON DELETE RESTRICT,
    group_name  VARCHAR(32) NOT NULL,
    is_default  BOOLEAN NOT NULL DEFAULT false,   -- true=自选组（不可删除）
    sort_order  INT NOT NULL DEFAULT 0,           -- 自选恒排最前，动态组按 id
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS watch_group_items (
    group_id    INT NOT NULL REFERENCES watch_groups(id) ON DELETE CASCADE,
    stock_code  VARCHAR(6) NOT NULL,
    added_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    join_price  NUMERIC(12,4),             -- 加入时收盘（真实价，加入即落库：加入后涨跌幅基准不随采集漂移）
    PRIMARY KEY (group_id, stock_code)
);
CREATE INDEX IF NOT EXISTS idx_wgi_code ON watch_group_items (stock_code);
"""

CREATE_PORTFOLIO_HISTORY = """
CREATE TABLE IF NOT EXISTS portfolio_history (
    id               SERIAL PRIMARY KEY,
    user_id          INT REFERENCES users(id) ON DELETE RESTRICT,
    stock_code       VARCHAR(6) NOT NULL,
    stock_name       VARCHAR(20) NOT NULL,
    action           VARCHAR(10) NOT NULL,
    quantity_before  INTEGER NOT NULL,
    quantity_after   INTEGER NOT NULL,
    cost_before      NUMERIC(10,3) NOT NULL,
    cost_after       NUMERIC(10,3) NOT NULL,
    created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

# ── 交割单（券商成交明细）──
# 去重双保险：有真实成交编号时用 (account_no, trade_date, order_no) 唯一；
# 红利/送股等行的成交编号常为 '0'（不可用），只落 row_hash 唯一键。

CREATE_TRADE_SLIP = """
CREATE TABLE IF NOT EXISTS trade_slip (
    id              BIGSERIAL PRIMARY KEY,
    user_id         INT REFERENCES users(id) ON DELETE RESTRICT,
    account_no      VARCHAR(32) NOT NULL DEFAULT '',
    trade_date      DATE NOT NULL,
    trade_time      VARCHAR(8) NOT NULL DEFAULT '',
    stock_code      VARCHAR(8) NOT NULL,
    stock_name      VARCHAR(32) NOT NULL DEFAULT '',
    side            VARCHAR(8) NOT NULL,             -- buy / sell / other
    business_name   VARCHAR(40) NOT NULL DEFAULT '',
    quantity        NUMERIC(16,2) NOT NULL DEFAULT 0,
    price           NUMERIC(12,4) NOT NULL DEFAULT 0,
    amount          NUMERIC(16,2) NOT NULL DEFAULT 0,
    balance_qty     NUMERIC(16,2),
    clean_amount    NUMERIC(16,2) NOT NULL DEFAULT 0,
    commission      NUMERIC(12,2) NOT NULL DEFAULT 0,
    stamp_tax       NUMERIC(12,2) NOT NULL DEFAULT 0,
    transfer_fee    NUMERIC(12,2) NOT NULL DEFAULT 0,
    extra_fee       NUMERIC(12,2) NOT NULL DEFAULT 0,
    cash_balance    NUMERIC(16,2),
    order_no        VARCHAR(40) NOT NULL DEFAULT '',
    exchange_name   VARCHAR(20) NOT NULL DEFAULT '',
    source_file     VARCHAR(200) NOT NULL DEFAULT '',
    import_batch_id INTEGER,
    row_hash        CHAR(40) NOT NULL,
    raw             JSONB,
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_trade_slip_date ON trade_slip (trade_date DESC);
CREATE INDEX IF NOT EXISTS idx_trade_slip_code ON trade_slip (stock_code, trade_date);
CREATE INDEX IF NOT EXISTS idx_trade_slip_batch ON trade_slip (import_batch_id);
"""

CREATE_TRADE_IMPORT_BATCH = """
CREATE TABLE IF NOT EXISTS trade_import_batch (
    id               SERIAL PRIMARY KEY,
    user_id          INT REFERENCES users(id) ON DELETE RESTRICT,
    filename         VARCHAR(200) NOT NULL DEFAULT '',
    file_size        INTEGER NOT NULL DEFAULT 0,
    file_format      VARCHAR(20) NOT NULL DEFAULT '',
    rows_total       INTEGER NOT NULL DEFAULT 0,
    rows_inserted    INTEGER NOT NULL DEFAULT 0,
    rows_duplicate   INTEGER NOT NULL DEFAULT 0,
    rows_invalid     INTEGER NOT NULL DEFAULT 0,
    date_min         DATE,
    date_max         DATE,
    side_counts      JSONB NOT NULL DEFAULT '{}',
    positions_synced BOOLEAN NOT NULL DEFAULT false,
    synced_at        TIMESTAMP,
    detail           JSONB NOT NULL DEFAULT '{}',
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# ── 盘中临时操作（交割单导入前的实时报备）──
# 只用于「今天还没导入交割单」的实时护栏；导入后按 trade_slip 为准，
# 早于最后交割单日期的临时记录自动忽略（reconciled=true）。

CREATE_TRADE_INTRADAY = """
CREATE TABLE IF NOT EXISTS trade_intraday (
    id            BIGSERIAL PRIMARY KEY,
    user_id       INT REFERENCES users(id) ON DELETE RESTRICT,
    trade_date    DATE NOT NULL DEFAULT CURRENT_DATE,
    trade_time    VARCHAR(8) NOT NULL DEFAULT '',
    stock_code    VARCHAR(8) NOT NULL,
    stock_name    VARCHAR(32) NOT NULL DEFAULT '',
    side          VARCHAR(8) NOT NULL,             -- buy / sell
    quantity      NUMERIC(16,2) NOT NULL,
    price         NUMERIC(12,4) NOT NULL,
    amount        NUMERIC(16,2) NOT NULL DEFAULT 0,
    commission    NUMERIC(12,2) NOT NULL DEFAULT 0,
    stamp_tax     NUMERIC(12,2) NOT NULL DEFAULT 0,
    transfer_fee  NUMERIC(12,2) NOT NULL DEFAULT 0,
    extra_fee     NUMERIC(12,2) NOT NULL DEFAULT 0,
    stop_price    NUMERIC(12,4),
    reason        VARCHAR(200) NOT NULL DEFAULT '',
    source        VARCHAR(12) NOT NULL DEFAULT 'manual',
    reconciled    BOOLEAN NOT NULL DEFAULT false,
    hard_block    BOOLEAN NOT NULL DEFAULT false,       -- 当日回补/亏损加仓/连亏冷却等硬拦截
    override_reason VARCHAR(200) NOT NULL DEFAULT '',   -- 用户坚持记录时的理由
    emotion       VARCHAR(16) NOT NULL DEFAULT '',      -- 计划内/止损纪律/恐惧/追涨/报复/其他
    note          VARCHAR(200) NOT NULL DEFAULT '',
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_TRADE_CASH_SNAPSHOT = """
CREATE TABLE IF NOT EXISTS trade_cash_snapshot (
    user_id    INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    trade_date DATE NOT NULL,
    cash       NUMERIC(16,2) NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, trade_date)
);
"""

# 每日减仓计划：当天第一次生成后固定，盘中只更新执行状态，不随价格漂移
CREATE_TRADE_PLAN = """
CREATE TABLE IF NOT EXISTS trade_plan (
    user_id    INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    trade_date DATE NOT NULL,
    plan       JSONB NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, trade_date)
);
"""

# 每日交易日志：盘前计划 + 收盘复盘（人工填写，不参与自动决策）
CREATE_TRADE_JOURNAL = """
CREATE TABLE IF NOT EXISTS trade_journal (
    user_id     INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    trade_date  DATE NOT NULL,
    pre_plan    TEXT NOT NULL DEFAULT '',
    post_review TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, trade_date)
);
"""

# ── 分时市值树图快照（每 10 分钟一个 slot，仅保留最近几天）──

CREATE_TREEMAP_INTRADAY = """
CREATE TABLE IF NOT EXISTS stock_treemap_intraday (
    trade_date  DATE NOT NULL,
    slot        VARCHAR(5) NOT NULL,        -- 09:30 / 09:40 / ... / 15:00
    stock_code  VARCHAR(8) NOT NULL,
    price       NUMERIC(12,4),
    chg_pct     NUMERIC(8,2),
    mcap        NUMERIC(20,2),
    amount      NUMERIC(20,2),
    open        NUMERIC(12,4),
    high        NUMERIC(12,4),
    low         NUMERIC(12,4),
    PRIMARY KEY (trade_date, slot, stock_code)
);
CREATE INDEX IF NOT EXISTS idx_sti_date_slot ON stock_treemap_intraday (trade_date, slot);
"""

# ── 涨停梯队日终快照（实时大盘页；盘中实时态不落库，每日收盘后存一档）──
# pool/broken_pool 存东财涨停池/炸板池明细 JSONB（code/name/lbc/fund/fbt/zbc/hybk…），
# 全量重建可由东财 push2ex 历史日期重拉（scripts/backfill_zt_pool.py）

CREATE_ZT_POOL_DAILY = """
CREATE TABLE IF NOT EXISTS zt_pool_daily (
    trade_date   DATE PRIMARY KEY,
    limit_up     INT NOT NULL DEFAULT 0,     -- 涨停家数
    limit_down   INT,                        -- 跌停家数（取自宽度快照，缺省 NULL）
    broken       INT NOT NULL DEFAULT 0,     -- 炸板家数（曾触涨停未封住）
    broken_rate  NUMERIC(6,4),               -- broken / (limit_up + broken)
    max_lbc      INT,                        -- 连板高度
    pool         JSONB,
    broken_pool  JSONB,
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# ── 行业资金流日频明细（多日趋势分析）──
# main_net = tushare 大单+特大单净额（收盘后，元）
# pressure = Σ 成交额 × CLV（当日买卖压力估算，元）
# amount   = 行业成交额（元）

CREATE_SECTOR_FLOW_DAILY = """
CREATE TABLE IF NOT EXISTS sector_flow_daily (
    trade_date   DATE NOT NULL,
    level        VARCHAR(4) NOT NULL DEFAULT 'l1',
    sector_id    VARCHAR(20) NOT NULL,
    sector_name  VARCHAR(40) NOT NULL DEFAULT '',
    main_net     NUMERIC(20,2) NOT NULL DEFAULT 0,
    net_mf       NUMERIC(20,2) NOT NULL DEFAULT 0,
    amount       NUMERIC(20,2) NOT NULL DEFAULT 0,
    pressure     NUMERIC(20,2) NOT NULL DEFAULT 0,
    chg_pct      NUMERIC(8,2),
    up_count     INT NOT NULL DEFAULT 0,
    down_count   INT NOT NULL DEFAULT 0,
    stock_count  INT NOT NULL DEFAULT 0,
    updated_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, level, sector_id)
);
CREATE INDEX IF NOT EXISTS idx_sfd_sector
    ON sector_flow_daily (level, sector_id, trade_date DESC);
"""

CREATE_SIGNAL_HISTORY = """
CREATE TABLE IF NOT EXISTS signal_history (
    id                SERIAL PRIMARY KEY,
    signal_date       DATE NOT NULL,
    stock_code        VARCHAR(6) NOT NULL,
    stock_name        VARCHAR(30) NOT NULL,
    direction         VARCHAR(7) NOT NULL,
    strength          SMALLINT NOT NULL,
    strategy_name     VARCHAR(30) NOT NULL,
    reason            TEXT NOT NULL,
    price             NUMERIC(10,2) NOT NULL,
    preference        VARCHAR(10) DEFAULT 'balanced',
    suggested_action  VARCHAR(20),
    combined_signal   BOOLEAN DEFAULT false,
    source_strategies TEXT,
    is_pushed         BOOLEAN DEFAULT false,
    pushed_at         TIMESTAMP,
    created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    params_snapshot   TEXT DEFAULT '',
    ml_confidence     DECIMAL(5,3),
    forward_5d_return DECIMAL(8,4),
    forward_10d_return DECIMAL(8,4),
    forward_20d_return DECIMAL(8,4),
    actual_return     DECIMAL(8,4),
    close_reason      VARCHAR(30),
    closed_at         TIMESTAMP,
    model_version     VARCHAR(20),
    predict_5d_return DECIMAL(8,4),
    predict_10d_return DECIMAL(8,4),
    predict_20d_return DECIMAL(8,4),
    predict_score     DECIMAL(8,4)
);
CREATE INDEX IF NOT EXISTS idx_sh_date ON signal_history (signal_date);
CREATE INDEX IF NOT EXISTS idx_sh_stock ON signal_history (stock_code, signal_date DESC);
CREATE INDEX IF NOT EXISTS idx_sh_direction ON signal_history (direction, signal_date);
"""

CREATE_STRATEGY_CONFIG = """
CREATE TABLE IF NOT EXISTS strategy_config (
    id            SERIAL PRIMARY KEY,
    strategy_name VARCHAR(30) NOT NULL UNIQUE,
    display_name  VARCHAR(30) DEFAULT '',
    enabled       BOOLEAN NOT NULL DEFAULT true,
    params        TEXT NOT NULL DEFAULT '{}',
    updated_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by    VARCHAR(20) DEFAULT 'manual'
);
"""




CREATE_STOCK_FUNDAMENTALS = """
CREATE TABLE IF NOT EXISTS stock_fundamentals (
    stock_code      VARCHAR(6) NOT NULL,
    trade_date      DATE NOT NULL DEFAULT CURRENT_DATE,  -- 数据日期（快照语义：最新一条）
    stock_name      VARCHAR(20),
    industry        VARCHAR(50),
    pe_ttm          NUMERIC(10,2),
    pe              NUMERIC(10,2),
    pb_mrq          NUMERIC(10,2),
    ps              NUMERIC(10,2),
    ps_ttm          NUMERIC(10,2),
    roe             NUMERIC(10,2),
    revenue_yoy     NUMERIC(10,2),
    profit_yoy      NUMERIC(10,2),
    total_shares    BIGINT,
    float_share     BIGINT,
    free_share      BIGINT,
    market_cap      BIGINT,
    circ_mv         BIGINT,
    dv_ratio        NUMERIC(10,4),
    dv_ttm          NUMERIC(10,4),
    turnover_rate   NUMERIC(10,4),
    volume_ratio    NUMERIC(10,4),
    limit_status    INTEGER,
    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code)  -- 快照模型：每股票一条最新（历史走势由 stock_fundamentals_history 承担）
);
"""

CREATE_FUNDAMENTALS_HISTORY = """
CREATE TABLE IF NOT EXISTS stock_fundamentals_history (
    id            SERIAL PRIMARY KEY,
    stock_code    VARCHAR(6) NOT NULL,
    report_date   DATE NOT NULL,         -- 财报截止日 (2024-12-31)
    pe_ttm        NUMERIC(10,2),
    pb_mrq        NUMERIC(10,2),
    roe           NUMERIC(10,2),
    revenue_yoy   NUMERIC(10,2),
    profit_yoy    NUMERIC(10,2),
    total_shares  BIGINT,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    turnover_rate NUMERIC(10,4),   -- 换手率（daily_basic，v3.7 因子化补列）
    volume_ratio  NUMERIC(10,4),   -- 量比
    circ_mv       BIGINT,          -- 流通市值（元）
    total_mv      BIGINT,          -- 总市值（元）
    dv_ratio      NUMERIC(10,4),   -- 股息率(%)
    dv_ttm        NUMERIC(10,4),   -- 股息率 TTM(%)
    ps_ttm        NUMERIC(10,2),   -- 市销率 TTM
    UNIQUE (stock_code, report_date)
);
CREATE INDEX IF NOT EXISTS idx_fh_stock_date ON stock_fundamentals_history (stock_code, report_date);
CREATE INDEX IF NOT EXISTS idx_fh_date ON stock_fundamentals_history (report_date);
"""

CREATE_TREEMAP_CACHE = """
CREATE TABLE IF NOT EXISTS stock_treemap_cache (
    id           SERIAL PRIMARY KEY,
    trade_date   DATE NOT NULL,
    metric       VARCHAR(10) NOT NULL DEFAULT 'mcap',
    parent       VARCHAR(10) NOT NULL DEFAULT 'root',
    node_id      VARCHAR(10) NOT NULL,
    name         VARCHAR(50) NOT NULL,
    value        NUMERIC(18,2) NOT NULL,
    chg_pct      NUMERIC(8,2),
    trend_up     BOOLEAN DEFAULT true,
    node_type    VARCHAR(10) NOT NULL,
    detail       TEXT DEFAULT '',
    UNIQUE (trade_date, metric, node_id)
);
CREATE INDEX IF NOT EXISTS idx_tm_date_metric ON stock_treemap_cache (trade_date, metric, parent);
CREATE INDEX IF NOT EXISTS idx_tc_date ON stock_treemap_cache (trade_date, parent);
"""

# ── 模型训练：版本管理 ──

CREATE_MODEL_VERSIONS = """
CREATE TABLE IF NOT EXISTS model_versions (
    version       VARCHAR(20) PRIMARY KEY,
    model_name    VARCHAR(100) NOT NULL,
    status        VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    config        JSONB NOT NULL DEFAULT '{}',
    best_params   JSONB,
    evaluation_report JSONB,
    sharpe        DECIMAL(8,4),
    win_rate      DECIMAL(5,4),
    max_drawdown  DECIMAL(5,4),
    annual_return DECIMAL(5,4),
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    trained_at    TIMESTAMP,
    activated_at  TIMESTAMP,
    archived_at   TIMESTAMP,
    deleted_at    TIMESTAMP,
    role          VARCHAR(16) NOT NULL DEFAULT 'primary',
    CONSTRAINT chk_model_status CHECK (status IN ('DRAFT','TRAINING','VALIDATING','PENDING','ACTIVE','REJECTED','ARCHIVED'))
);
"""

CREATE_MODEL_TRIALS = """
CREATE TABLE IF NOT EXISTS training_trials (
    id           SERIAL PRIMARY KEY,
    version      VARCHAR(20) NOT NULL REFERENCES model_versions(version),
    trial_number INTEGER NOT NULL,
    params       JSONB,
    score        DECIMAL(8,4),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (version, trial_number)
);
"""

CREATE_MODEL_COMPARISONS = """
CREATE TABLE IF NOT EXISTS version_comparisons (
    id           SERIAL PRIMARY KEY,
    version_a    VARCHAR(20) NOT NULL REFERENCES model_versions(version),
    version_b    VARCHAR(20) NOT NULL REFERENCES model_versions(version),
    sharpe_diff  DECIMAL(8,4),
    winrate_diff DECIMAL(5,4),
    drawdown_diff DECIMAL(5,4),
    report       JSONB,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_MODEL_HEALTH = """
CREATE TABLE IF NOT EXISTS model_health (
    id           SERIAL PRIMARY KEY,
    version      VARCHAR(20) NOT NULL REFERENCES model_versions(version),
    check_date   DATE NOT NULL,
    health_status VARCHAR(20) NOT NULL DEFAULT 'HEALTHY',
    live_win_rate DECIMAL(5,4),
    signal_count  INTEGER DEFAULT 0,
    avg_forward_5d DECIMAL(8,4),
    max_drawdown  DECIMAL(5,4),
    rank_ic       DECIMAL(8,4),   -- ACTIVE 模型近窗滚动 RankIC 均值（IC 衰减监控，v3.6）
    rank_icir     DECIMAL(8,4),   -- 滚动 ICIR
    detail       JSONB DEFAULT '{}',
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (version, check_date)
);
CREATE INDEX IF NOT EXISTS idx_mh_version_date ON model_health (version, check_date DESC);
"""

# ── 回测记录（v2.0 重构 迭代 5.3）──

CREATE_BACKTEST_RECORDS = """
CREATE TABLE IF NOT EXISTS backtest_records (
    id              SERIAL PRIMARY KEY,
    version         VARCHAR(20) NOT NULL REFERENCES model_versions(version),
    start_date      DATE,
    end_date        DATE,
    initial_cash    NUMERIC(18,2) DEFAULT 1000000,
    final_equity    NUMERIC(18,2),
    sharpe_ratio    DECIMAL(8,4),
    win_rate        DECIMAL(5,4),
    max_drawdown    DECIMAL(5,4),
    annual_return   DECIMAL(5,4),
    total_trades    INTEGER DEFAULT 0,
    winning_trades  INTEGER DEFAULT 0,
    detail          JSONB DEFAULT '{}',
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_BACKTEST_TRADES = """
CREATE TABLE IF NOT EXISTS backtest_trades (
    id              SERIAL PRIMARY KEY,
    version         VARCHAR(20) NOT NULL REFERENCES model_versions(version),
    stock_code      VARCHAR(6) NOT NULL,
    trade_date      DATE NOT NULL,
    direction       VARCHAR(4) NOT NULL CHECK (direction IN ('BUY','SELL')),
    price           NUMERIC(10,2) NOT NULL,
    shares          INTEGER NOT NULL,
    cost            NUMERIC(10,2) DEFAULT 0,
    profit_loss     NUMERIC(10,2),
    equity_before   NUMERIC(18,2),
    equity_after    NUMERIC(18,2),
    position_before INTEGER DEFAULT 0,
    position_after  INTEGER DEFAULT 0,
    reason          VARCHAR(30),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_bt_version ON backtest_trades (version, trade_date);
"""

# 回测逐日净值与持仓快照（2026-09-11 新增）：此前只把 equity 数组塞进
# backtest_records.detail，出现伪回撤时无法回答"哪天、哪只持仓被估错"，
# 只能靠反推净值比例定位。逐日落库后可直接对照持仓与前收盘复盘。
CREATE_BACKTEST_DAILY_RECORDS = """
CREATE TABLE IF NOT EXISTS backtest_daily_records (
    id              BIGSERIAL PRIMARY KEY,
    version         VARCHAR(20) NOT NULL,
    label           VARCHAR(8) NOT NULL,          -- 5d/10d/20d
    trade_date      DATE NOT NULL,
    equity          NUMERIC(18,2) NOT NULL,
    cash            NUMERIC(18,2),
    position_value  NUMERIC(18,2),
    turnover        NUMERIC(18,2) DEFAULT 0,
    cost            NUMERIC(18,2) DEFAULT 0,
    n_positions     INTEGER DEFAULT 0,
    holdings        JSONB DEFAULT '{}'::jsonb,     -- {code: {shares, price, buy_price}}
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (version, label, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_btdaily_version ON backtest_daily_records (version, label, trade_date);
"""

# ── 数据血缘台账（v3.9.1）──
# 只存元数据（谁/何时/改了什么/多大范围），一年几百行、MB 级——回答
# 「模型训练后数据又被改过吗」这类追溯问题，不存数据本身。
CREATE_DATA_LINEAGE = """
CREATE TABLE IF NOT EXISTS data_lineage (
    id          BIGSERIAL PRIMARY KEY,
    event_type  VARCHAR(32) NOT NULL,    -- factor_heal/zero_price_repair/feature_recompute/eval_rerun/train/rolling_retrain/backfill
    target      VARCHAR(128) NOT NULL,   -- 作用对象：表.列 / 模型版本 / 特征名
    scope       TEXT,                    -- 范围摘要：日期窗 / 代码集合摘要
    detail      JSONB DEFAULT '{}'::jsonb,  -- 结构化明细：行数/边界/指标头条等
    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_lineage_type_time ON data_lineage (event_type, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_lineage_target ON data_lineage (target, created_at DESC);
"""

# ── 外部接口调用日志（extapi）──
# 全部外部数据源（tushare/baostock/东财/新浪/腾讯/雪球/财联社/见闻/巨潮/LLM）
# 每次调用的旁路台账（参数摘要/行数/耗时/成败/调用方），由 crawler/extapi 包
# 统一拦截写入；接口目录（厂商×类型）在 crawler/extapi/catalog.py 代码里，
# 不建 DB 表。保留 90 天，flusher 线程内每日清理。
CREATE_EXT_API_CALL_LOG = """
CREATE TABLE IF NOT EXISTS ext_api_call_log (
    id          BIGSERIAL PRIMARY KEY,
    vendor      VARCHAR(24) NOT NULL,    -- tushare/baostock/eastmoney/sina/tencent/xueqiu/cls/wallstreetcn/cninfo/llm
    api         VARCHAR(64) NOT NULL,    -- 接口名（daily/query_trade_dates/zt_pool…；未登记为 '(未登记)'）
    ok          BOOLEAN NOT NULL DEFAULT true,
    rows        INTEGER,                 -- 返回行数（HTTP 源为条目数，未知 NULL）
    duration_ms INTEGER,
    params      JSONB DEFAULT '{}'::jsonb,  -- 参数摘要（≤1KB，敏感键剔除；LLM 只记 model/tokens）
    error       VARCHAR(300),
    source      VARCHAR(80),             -- 调用方：模块名 / DAG 节点 / 补数任务
    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_eacl_time ON ext_api_call_log (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_eacl_api ON ext_api_call_log (vendor, api, created_at DESC);
"""

# ── 下载历史（v2.0 重构 迭代 3.1）──


# ── 特征值存储（v2.0 重构 迭代 3.2）──

CREATE_FEATURE_VALUES = """
CREATE TABLE IF NOT EXISTS feature_values (
    feature_name    VARCHAR(64) NOT NULL,
    stock_code      VARCHAR(6) NOT NULL,
    trade_date      DATE NOT NULL,
    value           FLOAT8,
    calc_status     VARCHAR(10) DEFAULT 'OK',
    PRIMARY KEY (feature_name, stock_code, trade_date)
) PARTITION BY RANGE (trade_date);
CREATE INDEX IF NOT EXISTS idx_fv_feature_date ON feature_values (feature_name, trade_date DESC, stock_code);
-- idx_fv_stock_date 已移除：仅 features.py 单点使用且 PK (feature_name, stock_code, trade_date) 前缀可覆盖；
-- 3 亿行级下该索引占 ~50G，2026-09 特征库十年保留瘦身时随全表重建移除
-- 按年 RANGE 分区（step4 磁盘危机根治）：删老年份 = DROP PARTITION 秒删即还磁盘。
-- 分区确保用 DO 块动态执行：与实库 legacy 分区（2017-2027 零拷贝挂载）重叠的年份静默跳过；
-- DEFAULT 兜底异常日期。fresh 安装生成 2000-未来2年全分区，与实库增量布局并存。
DO $$
DECLARE y INT;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_partitioned_table WHERE partrelid = 'feature_values'::regclass) THEN
        FOR y IN 2000..(EXTRACT(YEAR FROM CURRENT_DATE)::int + 2) LOOP
            BEGIN
                EXECUTE 'CREATE TABLE IF NOT EXISTS feature_values_y' || y ||
                        ' PARTITION OF feature_values FOR VALUES FROM (''' ||
                        make_date(y, 1, 1)::text || ''') TO (''' || make_date(y + 1, 1, 1)::text || ''')';
            EXCEPTION WHEN OTHERS THEN NULL;   -- 与 legacy/既有分区重叠 → 跳过
            END;
        END LOOP;
        EXECUTE 'CREATE TABLE IF NOT EXISTS feature_values_def PARTITION OF feature_values DEFAULT';
    END IF;
END $$;
"""

# ── DAG 流程编排（v2.0 重构 迭代 4.1）──

CREATE_DAG_FLOWS = """
CREATE TABLE IF NOT EXISTS dag_flows (
    id              SERIAL PRIMARY KEY,
    flow_name       VARCHAR(64) NOT NULL UNIQUE,
    description     TEXT,
    nodes           JSONB NOT NULL DEFAULT '[]',
    edges           JSONB NOT NULL DEFAULT '[]',
    cron_expr       VARCHAR(32),
    status          VARCHAR(16) DEFAULT 'draft',
    is_active       BOOLEAN DEFAULT false,
    last_run_at     TIMESTAMP,  -- cron 幂等触发标记（cron_scheduler 写入）
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_DAG_FLOW_VERSIONS = """
CREATE TABLE IF NOT EXISTS dag_flow_versions (
    id              SERIAL PRIMARY KEY,
    flow_id         INTEGER NOT NULL REFERENCES dag_flows(id) ON DELETE CASCADE,
    version         INTEGER NOT NULL DEFAULT 1,
    nodes           JSONB NOT NULL DEFAULT '[]',
    edges           JSONB NOT NULL DEFAULT '[]',
    change_log      TEXT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (flow_id, version)
);
"""

# ── 实体元数据（v2.0 重构 迭代 2.5）──


# ── 特征管理（v2.0 重构 迭代 2.2）──

CREATE_FEATURES = """
CREATE TABLE IF NOT EXISTS features (
    id              BIGSERIAL PRIMARY KEY,
    feature_name    VARCHAR(64) NOT NULL UNIQUE,
    display_name    VARCHAR(64),
    target_entity   VARCHAR(16) NOT NULL,
    description     TEXT,
    formula         TEXT NOT NULL,
    depends_on      JSONB DEFAULT '[]',
    feature_group   VARCHAR(64),
    tags            JSONB DEFAULT '[]',
    status          VARCHAR(16) DEFAULT 'draft',
    total_effective_cells   BIGINT DEFAULT 0,
    missing_cells_total     BIGINT DEFAULT 0,
    abnormal_missing_cells  BIGINT DEFAULT 0,
    data_completeness       DECIMAL(5,4) DEFAULT 0,
    latest_computed_date    DATE,
    data_anomaly_reason     VARCHAR(128),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_features_entity ON features (target_entity);
CREATE INDEX IF NOT EXISTS idx_features_status ON features (status);
"""

# ── DAG 日志 + 配置 ──

CREATE_DAG_RUN_LOG = """
CREATE TABLE IF NOT EXISTS dag_run_log (
    id           SERIAL PRIMARY KEY,
    trade_date   DATE NOT NULL,
    run_id       VARCHAR(20) DEFAULT '',
    node_name    VARCHAR(50) NOT NULL,
    status       VARCHAR(10) NOT NULL DEFAULT 'success',
    rows         INTEGER DEFAULT 0,
    created_at   TIMESTAMP,           -- 日志创建时间
    started_at   TIMESTAMP,           -- 节点开始执行时间
    heartbeat_at TIMESTAMP,           -- 最近一次心跳时间
    finished_at  TIMESTAMP,           -- 节点执行完成时间
    detail       TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_drl_date ON dag_run_log (trade_date, node_name);
CREATE INDEX IF NOT EXISTS idx_drl_run ON dag_run_log (run_id);
"""

CREATE_DAG_CONFIG = """
CREATE TABLE IF NOT EXISTS dag_config (
    id           SERIAL PRIMARY KEY,
    node_name    VARCHAR(50) NOT NULL UNIQUE,
    deps         TEXT DEFAULT '',       -- 逗号分隔的依赖节点名
    label        VARCHAR(50) DEFAULT '',
    sort_order   INTEGER DEFAULT 0,
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO dag_config (node_name, deps, label, sort_order) VALUES
    ('cron', '', '⏰ 定时触发', 0),
    ('daily_update', 'cron', '更新汇总', 1),
    ('kline', 'daily_update', 'A股日K线', 2),
    ('index', 'daily_update', '指数', 3),
    ('etf', 'daily_update', 'ETF', 4),
    ('fund', 'kline', '基本面', 5),
    ('treemap', 'fund', '树图', 6),
    ('stats', 'treemap,model_health,index,etf', '统计', 8),
    ('daily_completeness', 'stats', '日历统计', 9),
    ('model_train', '', '模型训练', 12),
    ('model_signal', 'feature_compute', '模型信号', 13),
    ('model_health', 'model_signal', '模型健康', 14),
    ('feature_compute', 'kline', '特征计算', 15),
    ('feature_backfill', '', '特征补数', 16),
    ('backup_qiniu', '', '☁️ 云备份', 94)
ON CONFLICT (node_name) DO NOTHING;
"""

CREATE_BACKFILL_TASKS = """
CREATE TABLE IF NOT EXISTS backfill_tasks (
    task_id       VARCHAR(50) PRIMARY KEY,
    task_type     VARCHAR(20) NOT NULL,
    task_label    VARCHAR(20),
    status        VARCHAR(20) NOT NULL DEFAULT 'pending',
    start_date    DATE,
    end_date      DATE,
    force         BOOLEAN DEFAULT false,
    total_batches INTEGER DEFAULT 0,
    current_batch INTEGER DEFAULT 0,
    stocks_total  INTEGER DEFAULT 0,
    stocks_done   INTEGER DEFAULT 0,
    rows          INTEGER DEFAULT 0,
    errors        INTEGER DEFAULT 0,
    error_message TEXT,
    started_at    TIMESTAMP,
    completed_at  TIMESTAMP,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_DAILY_COMPLETENESS = """
CREATE TABLE IF NOT EXISTS daily_completeness (
    trade_date DATE PRIMARY KEY,
    stock_rows    INTEGER DEFAULT 0,
    index_rows    INTEGER DEFAULT 0,
    etf_rows      INTEGER DEFAULT 0,
    fund_rows     INTEGER DEFAULT 0,
    stock_baseline INTEGER DEFAULT 0,
    index_baseline INTEGER DEFAULT 0,
    etf_baseline   INTEGER DEFAULT 0,
    fund_baseline  INTEGER DEFAULT 0,
    ext_stats      JSONB,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_STATS_CACHE = """
CREATE TABLE IF NOT EXISTS data_stats_cache (
    id           SERIAL PRIMARY KEY,
    stats_json   TEXT NOT NULL,
    computed_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_ENTITY_STATS = """
CREATE TABLE IF NOT EXISTS entity_stats (
    entity_type  VARCHAR(10) NOT NULL PRIMARY KEY,  -- stock/index/etf/global
    total_cells  BIGINT NOT NULL DEFAULT 0,
    active_count INT NOT NULL DEFAULT 0,
    base_date    DATE NOT NULL DEFAULT '2000-01-01',
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

# ── 默认数据 ──

DEFAULT_STRATEGY_CONFIG = """
INSERT INTO strategy_config (strategy_name, display_name, enabled, params) VALUES
('global_preference',       '全局偏好', true, '{"mode": "balanced"}'),
-- 基础指标配置
('boll', 'BOLL',  true, '{"period": 20, "std_mult": 2.0}'),
('macd', 'MACD',  true, '{"fast": 12, "slow": 26, "signal": 9}'),
('rsi',  'RSI',   true, '{"period": 14}'),
('atr',  'ATR',   true, '{"period": 14}'),
('ma',   'MA',    true, '{"periods": [5, 20, 60, 250]}'),
('volume','量能',  true, '{"vol_ma_period": 5}')
ON CONFLICT (strategy_name) DO NOTHING;
"""

# ── 龙虎榜（tushare top_list）──
# ── 拓展数据接入（step2 扩展：北向整体/大宗/解禁/回购/分红/预告/快报/财务指标/指数成分）──

CREATE_MONEYFLOW_HSGT = """
CREATE TABLE IF NOT EXISTS moneyflow_hsgt (
    trade_date  DATE NOT NULL,
    ggt_ss      FLOAT,     -- 港股通（沪）
    ggt_sz      FLOAT,     -- 港股通（深）
    hgt         FLOAT,     -- 沪股通净流入
    sgt         FLOAT,     -- 深股通净流入
    north_money FLOAT,     -- 北向合计净流入
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date)
);
"""

CREATE_BLOCK_TRADE = """
CREATE TABLE IF NOT EXISTS block_trade (
    id          SERIAL PRIMARY KEY,
    trade_date  DATE NOT NULL,
    stock_code  VARCHAR(6) NOT NULL,
    price       FLOAT,
    vol         FLOAT,     -- 成交数量（万股）
    amount      FLOAT,     -- 成交金额（万元）
    buyer       VARCHAR(200),
    seller      VARCHAR(200),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_bt ON block_trade (trade_date, stock_code, price, vol);
CREATE INDEX IF NOT EXISTS idx_bt_date ON block_trade (trade_date);
"""

CREATE_SHARE_FLOAT = """
CREATE TABLE IF NOT EXISTS stock_share_float (
    id          SERIAL PRIMARY KEY,
    stock_code  VARCHAR(6) NOT NULL,
    ann_date    DATE,
    float_date  DATE NOT NULL,
    holder_name VARCHAR(200),
    shares      FLOAT,     -- 解禁数量（万股）
    float_ratio FLOAT,     -- 占总股本比例（%）
    holder_type VARCHAR(30),
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_sf ON stock_share_float (stock_code, float_date, holder_name);
CREATE INDEX IF NOT EXISTS idx_sf_float_date ON stock_share_float (float_date);
"""

CREATE_REPURCHASE = """
CREATE TABLE IF NOT EXISTS stock_repurchase (
    id          SERIAL PRIMARY KEY,
    stock_code  VARCHAR(6) NOT NULL,
    ann_date    DATE,
    end_date    DATE,
    proc        VARCHAR(30),
    vol         FLOAT,     -- 回购数量（万股）
    amount      FLOAT,     -- 回购金额（万元）
    high_limit  FLOAT,
    low_limit   FLOAT,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_rp ON stock_repurchase (stock_code, ann_date, vol, amount);
CREATE INDEX IF NOT EXISTS idx_rp_code ON stock_repurchase (stock_code, ann_date);
"""

CREATE_DIVIDEND = """
CREATE TABLE IF NOT EXISTS stock_dividend (
    id          SERIAL PRIMARY KEY,
    stock_code  VARCHAR(6) NOT NULL,
    end_date    DATE NOT NULL,
    div_proc    VARCHAR(30) NOT NULL,   -- 分红进程（预案/股东大会通过/实施等）
    ann_date    DATE,
    stk_div     FLOAT,     -- 送转股比例
    cash_div    FLOAT,     -- 每股现金分红（税前）
    cash_div_tax FLOAT,
    record_date DATE,      -- 股权登记日
    ex_date     DATE,      -- 除权除息日
    pay_date    DATE,      -- 派息日
    base_share  FLOAT,     -- 分红送转基准股本
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_div ON stock_dividend (stock_code, end_date, div_proc);
CREATE INDEX IF NOT EXISTS idx_div_ex ON stock_dividend (ex_date);
"""

CREATE_FORECAST = """
CREATE TABLE IF NOT EXISTS stock_forecast (
    id           SERIAL PRIMARY KEY,
    stock_code   VARCHAR(6) NOT NULL,
    ann_date     DATE NOT NULL,
    end_date     DATE NOT NULL,
    type         VARCHAR(20),      -- 预告类型（预增/预减/扭亏/首亏等）
    p_change_min FLOAT,
    p_change_max FLOAT,
    net_profit_min FLOAT,
    net_profit_max FLOAT,
    last_parent_net FLOAT,       -- 上年同期归母净利
    reason       VARCHAR(300),
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_fc ON stock_forecast (stock_code, end_date, ann_date);
CREATE INDEX IF NOT EXISTS idx_fc_ann ON stock_forecast (ann_date);
"""

CREATE_EXPRESS = """
CREATE TABLE IF NOT EXISTS stock_express (
    id           SERIAL PRIMARY KEY,
    stock_code   VARCHAR(6) NOT NULL,
    ann_date     DATE NOT NULL,
    end_date     DATE NOT NULL,
    revenue      FLOAT,       -- 营业收入
    or_yoy       FLOAT,       -- 营收同比
    netprofit    FLOAT,       -- 归母净利润
    yoy_net_profit FLOAT,
    bps          FLOAT,
    total_assets FLOAT,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_ex ON stock_express (stock_code, end_date, ann_date);
CREATE INDEX IF NOT EXISTS idx_ex_ann ON stock_express (ann_date);
"""

CREATE_REPORT_RC = """
CREATE TABLE IF NOT EXISTS stock_report_rc (
    id           BIGSERIAL PRIMARY KEY,
    stock_code   VARCHAR(6) NOT NULL,
    stock_name   VARCHAR(30),
    report_date  DATE NOT NULL,
    report_title VARCHAR(200) NOT NULL DEFAULT '',
    report_type  VARCHAR(30),
    classify     VARCHAR(30),
    org_name     VARCHAR(100) NOT NULL DEFAULT '',
    author_name  VARCHAR(100) NOT NULL DEFAULT '',
    quarter      VARCHAR(10) NOT NULL DEFAULT '',   -- 预测年度季度，如 2026Q4
    fiscal_year  SMALLINT,
    op_rt        FLOAT,          -- 营收预测，元（源万元 ×1e4）
    np           FLOAT,          -- 归母净利预测，元（源万元 ×1e4）
    eps          FLOAT,
    pe           FLOAT,
    roe          FLOAT,
    rating       VARCHAR(30),
    target_price FLOAT,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_rc ON stock_report_rc
    (stock_code, report_date, org_name, author_name, quarter, report_title);
CREATE INDEX IF NOT EXISTS idx_rc_date ON stock_report_rc (report_date);
CREATE INDEX IF NOT EXISTS idx_rc_code_q ON stock_report_rc (stock_code, fiscal_year, report_date DESC);
"""

CREATE_CONSENSUS_DAILY = """
CREATE TABLE IF NOT EXISTS stock_consensus_daily (
    stock_code    VARCHAR(6) NOT NULL,
    asof_date     DATE NOT NULL,
    base_fy       SMALLINT,
    fy1           SMALLINT,
    fy2           SMALLINT,
    fy3           SMALLINT,
    np_fy1        FLOAT,      -- 一致预期归母净利，元
    np_fy2        FLOAT,
    np_fy3        FLOAT,
    eps_fy1       FLOAT,
    eps_fy2       FLOAT,
    eps_fy3       FLOAT,
    org_count     SMALLINT,   -- 参与预测的机构数（按机构去重后）
    report_count  SMALLINT,   -- 去重后保留的研报条数
    np_dispersion FLOAT,      -- FY1 预测离散度 std/|median|
    flags         SMALLINT DEFAULT 0,
    calc_ver      VARCHAR(8) DEFAULT 'c1',
    updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, asof_date)
);
CREATE INDEX IF NOT EXISTS idx_cd_date ON stock_consensus_daily (asof_date);
"""

CREATE_INCOME = """
CREATE TABLE IF NOT EXISTS stock_income (
    stock_code      VARCHAR(6) NOT NULL,
    end_date        DATE NOT NULL,
    ann_date        DATE NOT NULL,
    report_type     VARCHAR(4) NOT NULL DEFAULT '1',  -- 1=合并报表
    total_revenue   FLOAT,
    revenue         FLOAT,
    n_income_attr_p FLOAT,   -- 归母净利，元（PEG 实际增长口径）
    n_income        FLOAT,
    basic_eps       FLOAT,
    diluted_eps     FLOAT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, end_date, ann_date, report_type)
);
CREATE INDEX IF NOT EXISTS idx_inc_ann ON stock_income (ann_date);
CREATE INDEX IF NOT EXISTS idx_inc_code_end ON stock_income (stock_code, end_date DESC);
"""

CREATE_FINA_INDICATOR = """
CREATE TABLE IF NOT EXISTS fina_indicator (
    stock_code  VARCHAR(6) NOT NULL,
    end_date    DATE NOT NULL,
    ann_date    DATE,
    -- 盈利能力
    eps         FLOAT,
    eps_ttm     FLOAT,
    bps         FLOAT,
    roe         FLOAT,     -- 净资产收益率
    roe_waa     FLOAT,     -- 加权平均 ROE
    roe_dt      FLOAT,     -- 扣非 ROE
    roa         FLOAT,
    grossprofit_margin FLOAT,
    netprofit_margin   FLOAT,
    -- 现金流与质量
    ocf_to_or   FLOAT,     -- 经营现金流/营业收入
    ocfps       FLOAT,     -- 每股经营现金流
    profit_dedt FLOAT,     -- 扣非净利润
    -- 偿债与运营
    debt_to_assets FLOAT,
    current_ratio  FLOAT,
    quick_ratio    FLOAT,
    invturn        FLOAT,  -- 存货周转率
    ar_turn        FLOAT,  -- 应收账款周转率
    assets_turn    FLOAT,  -- 总资产周转率
    -- 成长性
    netprofit_yoy  FLOAT,  -- 归母净利同比
    netprofit_2yoy FLOAT,  -- 归母净利 2 年复合
    or_yoy         FLOAT,  -- 营收同比
    or_2yoy        FLOAT,  -- 营收 2 年复合
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, end_date)
);
CREATE INDEX IF NOT EXISTS idx_fi_ann ON fina_indicator (ann_date);
"""

CREATE_INDEX_WEIGHT = """
CREATE TABLE IF NOT EXISTS index_weight (
    index_code  VARCHAR(12) NOT NULL,
    trade_date  DATE NOT NULL,
    stock_code  VARCHAR(6) NOT NULL,
    weight      FLOAT,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (index_code, trade_date, stock_code)
);
"""

CREATE_TOP_LIST = """
CREATE TABLE IF NOT EXISTS stock_top_list (
    id SERIAL PRIMARY KEY,
    trade_date DATE NOT NULL,
    stock_code VARCHAR(6) NOT NULL,
    stock_name VARCHAR(30),
    close FLOAT,
    pct_chg FLOAT,
    turnover_ratio FLOAT,
    total_amount FLOAT,
    buy_amount FLOAT,
    sell_amount FLOAT,
    net_amount FLOAT,
    reason VARCHAR(500),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tl_date ON stock_top_list (trade_date);
CREATE INDEX IF NOT EXISTS idx_tl_code ON stock_top_list (stock_code);
CREATE UNIQUE INDEX IF NOT EXISTS uq_tl_date_code_reason ON stock_top_list (trade_date, stock_code, reason);
"""

# ── 资金流向（tushare moneyflow）──
CREATE_MONEYFLOW = """
CREATE TABLE IF NOT EXISTS stock_moneyflow (
    trade_date DATE NOT NULL,
    stock_code VARCHAR(6) NOT NULL,
    stock_name VARCHAR(30),
    buy_elg_amt FLOAT,     -- 特大单买入额（tushare elg）
    sell_elg_amt FLOAT,    -- 特大单卖出额
    buy_lg_amt FLOAT,      -- 大单买入额（tushare lg）
    sell_lg_amt FLOAT,     -- 大单卖出额
    buy_md_amt FLOAT,      -- 中单买入额
    sell_md_amt FLOAT,     -- 中单卖出额
    buy_sm_amt FLOAT,      -- 小单买入额
    sell_sm_amt FLOAT,     -- 小单卖出额
    net_mf_amt FLOAT,      -- 净流入额（net_mf_amount）
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, stock_code)
);
CREATE INDEX IF NOT EXISTS idx_mf_date ON stock_moneyflow (trade_date);
CREATE INDEX IF NOT EXISTS idx_mf_code ON stock_moneyflow (stock_code);
"""

# ── 沪深港通持股（tushare hk_hold）──
CREATE_HK_HOLD = """
CREATE TABLE IF NOT EXISTS stock_hk_hold (
    trade_date DATE NOT NULL,
    stock_code VARCHAR(6) NOT NULL,
    stock_name VARCHAR(30),
    vol INT,             -- 持股数量(股)
    amount FLOAT,        -- 持股市值(元)
    hold_ratio FLOAT,    -- 持股比例
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, stock_code)
);
CREATE INDEX IF NOT EXISTS idx_hh_date ON stock_hk_hold (trade_date);
CREATE INDEX IF NOT EXISTS idx_hh_code ON stock_hk_hold (stock_code);
"""

# ── 融资融券明细（tushare margin_detail）──
CREATE_MARGIN_DETAIL = """
CREATE TABLE IF NOT EXISTS stock_margin_detail (
    trade_date DATE NOT NULL,
    stock_code VARCHAR(6) NOT NULL,
    stock_name VARCHAR(30),
    fin_amount FLOAT,     -- 融资余额
    fin_buy_amount FLOAT, -- 融资买入额
    sec_amount FLOAT,     -- 融券余额
    sec_sell_amount FLOAT,-- 融券卖出额
    total_amount FLOAT,   -- 融资融券余额
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, stock_code)
);
CREATE INDEX IF NOT EXISTS idx_md_date ON stock_margin_detail (trade_date);
CREATE INDEX IF NOT EXISTS idx_md_code ON stock_margin_detail (stock_code);
"""

# ── 股东人数变化（tushare stk_holdernumber）──
CREATE_HOLDER_NUMBER = """
CREATE TABLE IF NOT EXISTS stock_holder_number (
    stock_code VARCHAR(6) NOT NULL,
    end_date DATE NOT NULL,
    holder_num INT,        -- 股东人数
    change_pct FLOAT,      -- 较上期变化(%)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, end_date)
);
CREATE INDEX IF NOT EXISTS idx_shn_date ON stock_holder_number (end_date);
"""

# ── 宏观指标与指数估值（macro_daily DAG 节点写入；tushare 2000 积分实测可用）──

CREATE_MACRO_INDICATOR = """
CREATE TABLE IF NOT EXISTS macro_indicator (
    indicator_code  VARCHAR(24) NOT NULL,   -- cpi/ppi/gdp/m0/m1/m2/shibor_on（value 统一为同比/增速）
    period_date     DATE NOT NULL,          -- 月度=当月1日，季度=季末月1日，shibor=当日
    value           FLOAT,                  -- 主值：同比/增速（shibor_on=隔夜利率%）
    yoy             FLOAT,
    extra           JSONB,                  -- 原始行全字段（绝对值/环比/各期限等）
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (indicator_code, period_date)
);
CREATE INDEX IF NOT EXISTS idx_macro_period ON macro_indicator (period_date DESC);
"""

CREATE_INDEX_VALUATION = """
CREATE TABLE IF NOT EXISTS index_valuation (
    ts_code         VARCHAR(16) NOT NULL,
    trade_date      DATE NOT NULL,
    pe              FLOAT,
    pe_ttm          FLOAT,
    pb              FLOAT,
    total_mv        NUMERIC(18,3),
    float_mv        NUMERIC(18,3),
    total_share     NUMERIC(20,4),
    float_share     NUMERIC(20,4),
    turnover_rate   FLOAT,
    turnover_rate_f FLOAT,
    volume          NUMERIC(20,4),
    amount          NUMERIC(20,4),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (ts_code, trade_date)
);
CREATE INDEX IF NOT EXISTS idx_index_val_date ON index_valuation (trade_date DESC);
"""

# ── 市场情绪日度（恐慌指数趋势，v3.22）——历史从 daily_quote 重算，当日由
#    sentiment_daily DAG 节点收盘后落库。序列主分统一三成分口径（宽度40/中位数20/
#    涨跌停20 + VWAP 项按 _verdict 缺省 10 分），与实时四成分分(score_rt)区分，
#    保证历史回补段与增量段可比（design/11 §口径决策）。──

CREATE_MARKET_SENTIMENT_DAILY = """
CREATE TABLE IF NOT EXISTS market_sentiment_daily (
    trade_date   DATE NOT NULL,          -- 交易日
    score        FLOAT NOT NULL,         -- 序列主分 0-100（三成分口径，历史与增量可比）
    level        VARCHAR(12) NOT NULL,   -- panic/weak/neutral/strong（复用 _verdict 判定）
    up_ratio     FLOAT,                  -- 上涨占比 0-1
    median       FLOAT,                  -- 全市场中位数涨跌幅 %
    limit_up     INT,
    limit_down   INT,
    up           INT,
    down         INT,
    flat         INT,
    total        INT,                    -- 参与统计的股票数
    score_rt     FLOAT,                  -- 实时四成分分（含 VWAP；仅当日节点落库有值）
    vwap_ratio   FLOAT,                  -- 指数站上 VWAP 占比（同上，历史为 NULL）
    extra        JSONB,                  -- 预留成分明细
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date)
);
"""

# ── 可转债（tushare cb_basic/cb_daily/cb_share；独立域，不进 daily_quote/stock_master）──

CREATE_CB_BASIC = """
CREATE TABLE IF NOT EXISTS cb_basic (
    bond_code       VARCHAR(6) NOT NULL,     -- 6 位转债代码（110xxx/113xxx/118xxx/123xxx/127xxx/128xxx）
    ts_code         VARCHAR(16) UNIQUE,      -- tushare 代码（带 .SH/.SZ）
    exchange        VARCHAR(8),              -- SH / SZ（来自 tushare，不自行推断）
    bond_short_name VARCHAR(64),
    bond_full_name  VARCHAR(255),
    stk_code        VARCHAR(6),              -- 正股 6 位代码
    stk_short_name  VARCHAR(64),
    list_date       DATE,
    delist_date     DATE,
    maturity_date   DATE,
    conv_start_date DATE,
    conv_end_date   DATE,
    conv_stop_date  DATE,                    -- 停止转股日（强赎/退市观察用）
    first_conv_price NUMERIC(12,4),
    conv_price      NUMERIC(12,4),           -- 当前转股价
    issue_size      NUMERIC(18,2),           -- 发行规模（元）
    remain_size     NUMERIC(18,2),           -- 剩余规模（元）
    coupon_rate     NUMERIC(8,4),            -- 票面利率(%)（近似纯债价值用）
    maturity        NUMERIC(6,2),            -- 期限（年）
    par             NUMERIC(10,2),           -- 面值
    value_date      DATE,
    rate_clause     TEXT,                    -- 利率条款原文（票面利率阶梯）
    updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bond_code)
);
CREATE INDEX IF NOT EXISTS idx_cb_basic_stk ON cb_basic (stk_code);
CREATE INDEX IF NOT EXISTS idx_cb_basic_delist ON cb_basic (delist_date);
"""

CREATE_CB_DAILY = """
CREATE TABLE IF NOT EXISTS cb_daily (
    trade_date  DATE NOT NULL,
    bond_code   VARCHAR(6) NOT NULL,
    ts_code     VARCHAR(16),
    pre_close   NUMERIC(12,4),
    open        NUMERIC(12,4),
    high        NUMERIC(12,4),
    low         NUMERIC(12,4),
    close       NUMERIC(12,4),
    change      NUMERIC(12,4),
    pct_chg     NUMERIC(9,4),
    vol         NUMERIC(18,2),               -- 成交量（手）
    amount      NUMERIC(18,2),               -- 成交金额（万元）
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (trade_date, bond_code)
);
CREATE INDEX IF NOT EXISTS idx_cb_daily_bond_date ON cb_daily (bond_code, trade_date DESC);
CREATE INDEX IF NOT EXISTS idx_cb_daily_date ON cb_daily (trade_date);
"""

CREATE_CB_SHARE = """
CREATE TABLE IF NOT EXISTS cb_share (
    bond_code            VARCHAR(6) NOT NULL,
    asof_date            DATE NOT NULL,          -- 快照日（end_date/publish_date）
    issue_size           NUMERIC(18,2),
    convert_price_initial NUMERIC(12,4),
    convert_price        NUMERIC(12,4),
    convert_ratio        NUMERIC(10,4),         -- 当日转股比例(%)
    acc_convert_ratio    NUMERIC(10,4),         -- 累计转股比例(%)
    remain_size          NUMERIC(18,2),         -- 剩余规模（元）
    total_shares         NUMERIC(20,4),
    updated_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bond_code, asof_date)
);
CREATE INDEX IF NOT EXISTS idx_cb_share_date ON cb_share (asof_date);
CREATE INDEX IF NOT EXISTS idx_cb_share_bond_date ON cb_share (bond_code, asof_date DESC);
"""

# 可转债指标物化表：列表/概览/辅导/个股卡片/详情共用，避免每次请求全量重算
CREATE_CB_METRICS = """
CREATE TABLE IF NOT EXISTS cb_metrics (
    bond_code   VARCHAR(6) NOT NULL,
    asof_date   DATE,                        -- 指标对应的转债行情日
    payload     JSONB NOT NULL,              -- 完整指标项（价格/溢价/评分/策略/风险标记等）
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (bond_code)
);
CREATE INDEX IF NOT EXISTS idx_cb_metrics_asof ON cb_metrics (asof_date);
"""

# ── AI 问答 Agent（会话 + 消息轨迹；沙箱工作区落 data/agent_ws/<session_id>/）──

CREATE_AGENT = """
CREATE TABLE IF NOT EXISTS agent_sessions (
    id          SERIAL PRIMARY KEY,
    user_id     INT REFERENCES users(id) ON DELETE RESTRICT,
    title       VARCHAR(100) NOT NULL DEFAULT '新会话',
    status      VARCHAR(16) DEFAULT 'active',   -- active / archived
    model       VARCHAR(64),                     -- 会话级模型覆盖（空=全局配置）
    memo        TEXT,                            -- 早期上下文压缩摘要
    memo_until  BIGINT DEFAULT 0,                 -- memo 已覆盖的消息 id 上限
    pinned      BOOLEAN DEFAULT false,            -- 会话置顶
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS agent_messages (
    id            BIGSERIAL PRIMARY KEY,
    session_id    INT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    role          VARCHAR(16) NOT NULL,          -- user / assistant / tool
    content       TEXT,
    tool_calls    JSONB,                          -- assistant 发起的工具调用（OpenAI 原样结构）
    tool_call_id  VARCHAR(64),                    -- role=tool 时对应调用 id
    tool_name     VARCHAR(64),
    meta          JSONB,                          -- 工具结果状态/耗时/截断标记
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_agent_msg_session ON agent_messages (session_id, id);
CREATE INDEX IF NOT EXISTS idx_agent_sess_updated ON agent_sessions (updated_at DESC);
CREATE TABLE IF NOT EXISTS agent_feedback (
    id           BIGSERIAL PRIMARY KEY,
    session_id   INT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
    message_id   BIGINT,                        -- 被评价的 assistant 消息 id
    rating       SMALLINT NOT NULL,             -- 1=有用, -1=没帮助
    comment      TEXT DEFAULT '',
    question     TEXT DEFAULT '',               -- 当时的问题（便于单独回看/沉淀技能）
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_agent_feedback_created ON agent_feedback (created_at DESC);
"""

# ── tushare 当日配额（状态页展示 + 补数预算策略）──

CREATE_TUSHARE_QUOTA = """
CREATE TABLE IF NOT EXISTS tushare_quota (
    trade_date       DATE PRIMARY KEY,          -- 配额统计日（自然日）
    calls_today      INTEGER NOT NULL DEFAULT 0, -- 当日已用 API 调用次数
    calls_limit      INTEGER NOT NULL DEFAULT 8000,
    minute_calls     INTEGER NOT NULL DEFAULT 0, -- 当前分钟窗口计数
    minute_limit     INTEGER NOT NULL DEFAULT 50,
    minute_started   TIMESTAMP,                  -- 当前分钟窗口起始
    quota_exhausted  BOOLEAN NOT NULL DEFAULT false,
    last_call_at     TIMESTAMP,
    updated_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

# ── 雪球情绪采集（design/06；P1 试点 2026-09-21）──

CREATE_XUEQIU_STATUS = """
CREATE TABLE IF NOT EXISTS xueqiu_status (
    status_id      BIGINT NOT NULL,            -- 雪球帖子全局 ID（UPSERT 幂等键之一）
    code           VARCHAR(6) NOT NULL,        -- 本系统 6 位股票码（SH/SZ 前缀在 adapter 层转换）
    user_id        BIGINT,
    created_at     TIMESTAMPTZ NOT NULL,       -- 发帖时间（北京时间）
    title          VARCHAR(512),
    text_raw       TEXT,                       -- 富文本原文（含 $股票$ / #话题# / HTML）
    text_clean     TEXT,                       -- 清洗后纯文本
    mark           SMALLINT DEFAULT 0,         -- 看涨/看跌标记：0=无（~95%），5 有出现，语义待统计确认
    view_count     INTEGER DEFAULT 0,
    like_count     INTEGER DEFAULT 0,
    retweet_count  INTEGER DEFAULT 0,
    reply_count    INTEGER DEFAULT 0,
    fav_count      INTEGER DEFAULT 0,
    source         VARCHAR(32),                -- Android / iPhone / HarmonyOS / 雪球
    status_type    VARCHAR(16),
    fetched_at     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (status_id, created_at)        -- 分区键必须入 PK
) PARTITION BY RANGE (created_at);
CREATE INDEX IF NOT EXISTS idx_xqs_code_time ON xueqiu_status (code, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_xqs_user ON xueqiu_status (user_id);
DO $$
DECLARE y INT;
BEGIN
    -- 按年 RANGE 分区（对齐 feature_values 惯例）：删老年份 = DROP PARTITION；
    -- 重叠年份静默跳过；DEFAULT 兜底异常日期。注意：dollar-quote 体（DO 块）
    -- 内部不能出现美元对字样，否则 _split_statements 的状态机切分会错位；
    -- 注释也不可放 DO 块之前（会让整条语句以注释开头被 init_db 跳过）。
    IF EXISTS (SELECT 1 FROM pg_partitioned_table WHERE partrelid = 'xueqiu_status'::regclass) THEN
        FOR y IN 2026..(EXTRACT(YEAR FROM CURRENT_DATE)::int + 2) LOOP
            BEGIN
                EXECUTE 'CREATE TABLE IF NOT EXISTS xueqiu_status_y' || y ||
                        ' PARTITION OF xueqiu_status FOR VALUES FROM (''' ||
                        make_date(y, 1, 1)::timestamptz::text || ''') TO (''' ||
                        make_date(y + 1, 1, 1)::timestamptz::text || ''')';
            EXCEPTION WHEN OTHERS THEN NULL;   -- 既有分区重叠 → 跳过
            END;
        END LOOP;
        EXECUTE 'CREATE TABLE IF NOT EXISTS xueqiu_status_def PARTITION OF xueqiu_status DEFAULT';
    END IF;
END $$;
"""

CREATE_XUEQIU_CRAWL_STATE = """
CREATE TABLE IF NOT EXISTS xueqiu_crawl_state (
    code           VARCHAR(6) PRIMARY KEY,
    tier           SMALLINT NOT NULL DEFAULT 3,   -- 档位：1 热 45min / 2 中 3h / 3 冷 8h（P2 预算重估）
    last_status_id BIGINT NOT NULL DEFAULT 0,     -- 游标：已见最大帖子 ID
    next_due_at    TIMESTAMPTZ,                   -- 到期堆持久化（重启续跑）
    zero_streak    INTEGER NOT NULL DEFAULT 0,    -- 连续零新增轮数（降档依据，P1 只记录不调档）
    full_streak    INTEGER NOT NULL DEFAULT 0,    -- 连续整页新增轮数（升档依据）
    fail_streak    INTEGER NOT NULL DEFAULT 0,    -- 连续失败轮数（退避依据）
    today_status   VARCHAR(16) NOT NULL DEFAULT 'ok',  -- ok / degraded / failed（兜底轮筛选）
    last_ok_at     TIMESTAMPTZ,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_XUEQIU_RUNTIME = """
CREATE TABLE IF NOT EXISTS xueqiu_runtime (
    id              SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),  -- 单行表
    heartbeat_at    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, -- 常驻进程心跳（每循环更新）
    started_at      TIMESTAMPTZ,
    login_mode      BOOLEAN NOT NULL DEFAULT false,
    pool_size       INTEGER NOT NULL DEFAULT 0,
    requests_total  BIGINT NOT NULL DEFAULT 0,
    ok_total        BIGINT NOT NULL DEFAULT 0,
    washes_total    INTEGER NOT NULL DEFAULT 0,
    challenged_total INTEGER NOT NULL DEFAULT 0,
    posts_today     INTEGER NOT NULL DEFAULT 0,   -- 今日新增（poller 内存计数快照）
    last_post_at    TIMESTAMPTZ,                  -- 最近一条新增帖的发帖时间
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_XUEQIU_SENTIMENT = """
CREATE TABLE IF NOT EXISTS xueqiu_sentiment (
    status_id   BIGINT PRIMARY KEY,               -- 对应 xueqiu_status.status_id
    sentiment   SMALLINT NOT NULL,                -- 1 看多 / 0 中性或无关 / -1 看空
    confidence  REAL,                             -- LLM 自报置信 0~1
    reason      VARCHAR(200),                     -- 一句话依据（可审计）
    model       VARCHAR(64) NOT NULL,             -- 打分模型（切换 LLM 后可分辨）
    prompt_ver  VARCHAR(8),                       -- 打分提示词版本（同模型改 prompt 后做 A/B）
    created_at  TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_xqs_sent_created ON xueqiu_sentiment (created_at);
"""

# ── 新闻资讯模块（design/07）：第 1 层原文 + 第 2 层 LLM 总结 ──
#  采集为 DAG 定时流程（无 WAF，不需要雪球那套常驻洗白），四类源：
#    flash      快讯（财联社主源 / 东财 7×24 / 华尔街见闻 互备）
#    stock_news 个股新闻（东财 search-api，关注池分片轮转 + 抓正文）
#    report     研报（东财 reportapi，个股 qType=0 / 行业 qType=1）
#    notice     公告（巨潮 cninfo）
#  不分区：约 2000-4000 条/天（1.4M 行/年），比 daily_quote 小一个量级，
#  且可避开「DO 块建分区不能含 $ 字符」的语句切分坑（见 _split_statements）。

CREATE_NEWS_ITEM = """
CREATE TABLE IF NOT EXISTS news_item (
    id            BIGSERIAL PRIMARY KEY,
    source        VARCHAR(16) NOT NULL,        -- cls / em724 / wscn / em_stock / em_report / cninfo
    category      VARCHAR(16) NOT NULL,        -- flash / stock_news / report / notice
    source_id     VARCHAR(96) NOT NULL,        -- 源内唯一 id（无 id 的源用内容哈希兜底）
    content_hash  VARCHAR(40) NOT NULL,        -- sha1(title|content) 前 20 位，跨源去重用
    published_at  TIMESTAMPTZ NOT NULL,        -- 发布时间（北京时间口径，见 crawler/news/sources.py）
    title         VARCHAR(512),
    content       TEXT,                        -- 源侧可得全文：快讯=正文；个股新闻=正文页；研报/公告=标注行
    url           TEXT,                         -- 原文链接（研报 PDF / 公告 PDF / 新闻正文页）
    extra         JSONB,                        -- 源特有：研报机构/评级/EPS、见闻 score、公告类型、源股票标注
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS idx_news_pub ON news_item (published_at DESC);
CREATE INDEX IF NOT EXISTS idx_news_hash ON news_item (content_hash);
CREATE INDEX IF NOT EXISTS idx_news_cat ON news_item (category, published_at DESC);
"""

CREATE_NEWS_STOCK = """
CREATE TABLE IF NOT EXISTS news_stock (
    news_id     BIGINT NOT NULL REFERENCES news_item(id) ON DELETE CASCADE,
    stock_code  VARCHAR(6) NOT NULL,
    rel         VARCHAR(8) NOT NULL,           -- src=源显式标注 / match=关注池名称匹配
    confidence  REAL DEFAULT 1.0,
    PRIMARY KEY (news_id, stock_code)
);
CREATE INDEX IF NOT EXISTS idx_news_stock_code ON news_stock (stock_code, news_id DESC);
"""

CREATE_NEWS_SUMMARY = """
CREATE TABLE IF NOT EXISTS news_summary (
    news_id     BIGINT PRIMARY KEY REFERENCES news_item(id) ON DELETE CASCADE,
    summary     VARCHAR(400) NOT NULL,         -- 1-2 句摘要
    importance  SMALLINT NOT NULL,             -- 1 低 / 2 中 / 3 高（列表默认只看 ≥2）
    topics      VARCHAR(200) DEFAULT '',       -- 主题标签，逗号分隔
    sentiment   SMALLINT,                      -- 1 看多 / 0 中性或无关 / -1 看空（第 3 层与雪球交叉分析用）
    model       VARCHAR(64) NOT NULL,
    prompt_ver  VARCHAR(8) NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_news_sum_imp ON news_summary (importance, news_id DESC);
"""

CREATE_NEWS_CRAWL_STATE = """
CREATE TABLE IF NOT EXISTS news_crawl_state (
    source            VARCHAR(32) PRIMARY KEY,  -- cls / em724 / wscn
    cursor            TEXT,                     -- 财联社 last_time / 见闻 next_cursor（增量）
    last_published_at TIMESTAMPTZ,
    last_fetched_at   TIMESTAMPTZ,
    last_ok           BOOLEAN DEFAULT true,
    fail_streak       INT DEFAULT 0,            -- 连续失败轮数（状态页三态判定）
    note              VARCHAR(200) DEFAULT '',
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_NEWS_POLL_STATE = """
CREATE TABLE IF NOT EXISTS news_poll_state (
    stock_code      VARCHAR(6) PRIMARY KEY,
    last_fetched_at TIMESTAMPTZ,                -- 关注池分片轮转依据（NULLS FIRST 优先补）
    last_news_at    TIMESTAMPTZ,                -- 该股最近一条新闻发布时间
    fetched_count   INT DEFAULT 0,
    fail_count      INT DEFAULT 0,              -- 含东财 search-api 间歇空返回（IP 风控）
    org_id          VARCHAR(32),                -- 巨潮 orgId 缓存（官方映射表 >7 天重拉）
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# ── 因子 IC 检验留档（特征页 IC 体检；决策在 features.ic_status，重算不覆盖）──

CREATE_FACTOR_IC_STATS = """
CREATE TABLE IF NOT EXISTS factor_ic_stats (
    id            BIGSERIAL PRIMARY KEY,
    feature_name  VARCHAR(64) NOT NULL,
    horizon       INT NOT NULL,               -- 前瞻天数 1/5/10/20
    val_start     DATE NOT NULL,
    val_end       DATE NOT NULL,
    sample_days   INT,                        -- 有效截面天数
    avg_names     REAL,                       -- 平均每日截面股票数
    ic_mean       DECIMAL(8,4),               -- Pearson IC
    rank_ic_mean  DECIMAL(8,4),               -- RankIC（主指标）
    ic_ir         DECIMAL(8,4),
    rank_ic_ir    DECIMAL(8,4),
    ic_win_rate   DECIMAL(5,4),               -- IC>0 占比
    t_stat        DECIMAL(8,4),
    direction     VARCHAR(4),                 -- '+' 正向 / '-' 反向因子
    traffic       VARCHAR(8),                 -- green/yellow/red（写入时按阈值计算）
    ic_series     JSONB,                      -- 日度 IC 序列（画图）
    q_returns     JSONB,                      -- 分层净值 + 多空（画图）
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (feature_name, horizon, val_start, val_end)
);
CREATE INDEX IF NOT EXISTS idx_fic_name ON factor_ic_stats (feature_name, horizon, created_at DESC);
"""

# ── 纸面组合（影子运行，v3.6）：跟随 ACTIVE 模型信号逐日模拟成交，与实盘互不干扰 ──


CREATE_RISK_ALERTS = """
CREATE TABLE IF NOT EXISTS risk_alerts (
    id          SERIAL PRIMARY KEY,
    user_id     INT REFERENCES users(id) ON DELETE SET NULL,
    trade_date  DATE NOT NULL,
    kind        VARCHAR(20) NOT NULL,       -- stop_loss / drawdown / industry_cap / node_fail / it_*
    stock_code  VARCHAR(6),                 -- 盘中提醒按个股查询；日频风控告警为 NULL
    level       VARCHAR(10) DEFAULT 'warn', -- warn / critical
    title       VARCHAR(100) NOT NULL,
    body        TEXT,
    trigger_price NUMERIC(12,3),           -- 触发时现价（信号结果追踪入口）
    ack         BOOLEAN DEFAULT false,
    ack_by      INT REFERENCES users(id) ON DELETE SET NULL,
    ack_at      TIMESTAMP,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_ra_date ON risk_alerts (trade_date);
CREATE INDEX IF NOT EXISTS idx_ra_ack ON risk_alerts (ack, id);
CREATE INDEX IF NOT EXISTS idx_ra_stock ON risk_alerts (stock_code, created_at DESC);
"""

# ── 分钟 bar（P3 盘中研究数据）：由 watcher 的 10s 快照在分钟切换时合成，只落最终 bar。
#    不入 daily_quote（不复权、盘中口径），当前为普通表；关注池 3 只 × 240 根/日 ≈ 72 万行/年。
CREATE_MINUTE_BAR = """
CREATE TABLE IF NOT EXISTS stock_minute_bar (
    stock_code   VARCHAR(6) NOT NULL,
    bar_time     TIMESTAMP NOT NULL,          -- 分钟起点（北京时间）
    open         NUMERIC(12,4),
    high         NUMERIC(12,4),
    low          NUMERIC(12,4),
    close        NUMERIC(12,4),
    volume       BIGINT,                      -- 本分钟增量（手）
    amount       NUMERIC(20,2),               -- 本分钟增量（元）
    vwap         NUMERIC(12,4),               -- 日内累计均价（腾讯口径）
    volume_ratio NUMERIC(8,3),                -- 日内累计量比（腾讯口径）
    snapshots    SMALLINT DEFAULT 0,          -- 本分钟采到的 10s 快照数，训练时过滤过稀 bar
    updated_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, bar_time)
);
CREATE INDEX IF NOT EXISTS idx_smb_time ON stock_minute_bar (bar_time);
CREATE INDEX IF NOT EXISTS idx_smb_code_time ON stock_minute_bar (stock_code, bar_time DESC);
"""

# ── 事件 AI 解读结果（P1 第一批）：高信号盘中提醒 → 后台 worker → 结构化解读。
#    alert_id 唯一：同一条提醒只解读一次；result JSONB 与 /ai-intraday 同结构。
CREATE_INTRADAY_AI_EVENT = """
CREATE TABLE IF NOT EXISTS intraday_ai_event (
    id          SERIAL PRIMARY KEY,
    user_id     INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    alert_id    INTEGER NOT NULL UNIQUE REFERENCES risk_alerts(id) ON DELETE CASCADE,
    stock_code  VARCHAR(6) NOT NULL,
    kind        VARCHAR(20) NOT NULL,
    status      VARCHAR(10) NOT NULL DEFAULT 'done',   -- done / failed
    result      JSONB,
    error       TEXT,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,   -- 完成时间（冷却/单日上限口径）
    finished_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_iae_created ON intraday_ai_event (created_at);
CREATE INDEX IF NOT EXISTS idx_iae_code ON intraday_ai_event (stock_code, created_at DESC);
"""

# ── 盘中信号结果追踪（P0 专业交易员闭环）：每条 it_* 提醒的 5/15/30/60m 结果 ──
# direction=1 看涨、-1 看跌、0 中性；ret/mfe/mae 已按 direction 调整（正=信号方向有利）
CREATE_INTRADAY_SIGNAL_OUTCOME = """
CREATE TABLE IF NOT EXISTS intraday_signal_outcome (
    id            SERIAL PRIMARY KEY,
    user_id       INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    alert_id      INTEGER NOT NULL UNIQUE REFERENCES risk_alerts(id) ON DELETE CASCADE,
    stock_code    VARCHAR(6) NOT NULL,
    kind          VARCHAR(20) NOT NULL,
    trade_date    DATE NOT NULL,
    alert_time    TIMESTAMP NOT NULL,
    entry_price   NUMERIC(12,3),
    direction     SMALLINT NOT NULL DEFAULT 0,
    ret_5m        NUMERIC(10,4),
    ret_15m       NUMERIC(10,4),
    ret_30m       NUMERIC(10,4),
    ret_60m       NUMERIC(10,4),
    mfe           NUMERIC(10,4),
    mae           NUMERIC(10,4),
    hit           BOOLEAN,
    status        VARCHAR(12) NOT NULL DEFAULT 'pending',  -- pending/partial/done/no_data
    evaluated_at  TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_iso_date ON intraday_signal_outcome (trade_date, kind);
CREATE INDEX IF NOT EXISTS idx_iso_code ON intraday_signal_outcome (stock_code, trade_date DESC);
CREATE INDEX IF NOT EXISTS idx_iso_status ON intraday_signal_outcome (status, alert_time);
"""

# ── 拓展回补已核空日期登记（2026-09-04）：事件类拓展表历史上大量"真 0 行"日期
#    （share_float/repurchase 等 ~2900 空日/表），exists_sql 判不出"已拉过且为空"，
#    每轮 walk 从头重拉空日期烧配额且永不收敛。0 行也登记，永不再拉。──
CREATE_BACKFILL_EXT_CHECKED = """
CREATE TABLE IF NOT EXISTS backfill_ext_checked (
    table_name   VARCHAR(32) NOT NULL,
    checked_date DATE NOT NULL,
    rows_found   INTEGER DEFAULT 0,
    checked_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (table_name, checked_date)
);
"""

CREATE_PAPER_POSITIONS = """
CREATE TABLE IF NOT EXISTS paper_positions (
    stock_code    VARCHAR(6) NOT NULL,
    stock_name    VARCHAR(32),
    shares        INTEGER NOT NULL,
    buy_price     DECIMAL(10,4) NOT NULL,
    cost_basis    DECIMAL(14,2) NOT NULL,
    buy_date      DATE NOT NULL,
    peak          DECIMAL(10,4),
    signal_id     INTEGER,
    model_version VARCHAR(20) NOT NULL DEFAULT 'legacy',
    updated_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (model_version, stock_code)
);
"""

CREATE_PAPER_TRADES = """
CREATE TABLE IF NOT EXISTS paper_trades (
    id           BIGSERIAL PRIMARY KEY,
    trade_date   DATE NOT NULL,
    action       VARCHAR(10) NOT NULL,  -- BUY / SELL / EOD（收盘估值）
    stock_code   VARCHAR(6),
    stock_name   VARCHAR(32),
    price        DECIMAL(10,4),
    shares       INTEGER,
    amount       DECIMAL(14,2),
    commission   DECIMAL(12,2),
    pnl          DECIMAL(14,2),
    cash         DECIMAL(14,2),
    equity       DECIMAL(14,2),
    reason       VARCHAR(30),           -- signal/stop_loss/take_profit/trailing/hold_expire
    signal_id    INTEGER,
    model_version VARCHAR(20),
    pre_npos     INTEGER,               -- 操作前仓位数
    pre_equity   DECIMAL(14,2),         -- 操作前总资产
    post_npos    INTEGER,               -- 操作后仓位数
    post_equity  DECIMAL(14,2),         -- 操作后总资产
    detail       JSONB DEFAULT '{}',
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_ppt_date ON paper_trades (trade_date, action);
"""

# ── 多用户 / RBAC（design/10）──

CREATE_USERS = """
CREATE TABLE IF NOT EXISTS users (
    id                   SERIAL PRIMARY KEY,
    username             VARCHAR(32) NOT NULL,
    password_hash        VARCHAR(255) NOT NULL,
    display_name         VARCHAR(32) NOT NULL DEFAULT '',
    email                VARCHAR(128),
    phone                VARCHAR(32),
    status               VARCHAR(16) NOT NULL DEFAULT 'active',
    must_change_password BOOLEAN NOT NULL DEFAULT false,
    token_version        INT NOT NULL DEFAULT 0,
    perm_version         INT NOT NULL DEFAULT 0,
    failed_login_count   INT NOT NULL DEFAULT 0,
    locked_until         TIMESTAMP,
    last_login_at        TIMESTAMP,
    last_login_ip        INET,
    feishu_open_id       VARCHAR(64),
    feishu_union_id      VARCHAR(64),
    created_by           INT REFERENCES users(id) ON DELETE SET NULL,
    created_at           TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_users_status CHECK (status IN ('active','disabled','locked')),
    CONSTRAINT ck_users_username CHECK (username ~ '^[A-Za-z0-9_.-]{3,32}$')
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_username ON users (username);
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_feishu_open_id
    ON users (feishu_open_id) WHERE feishu_open_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_users_status ON users (status);
"""

CREATE_ROLES = """
CREATE TABLE IF NOT EXISTS roles (
    id          SERIAL PRIMARY KEY,
    code        VARCHAR(32) NOT NULL,
    name        VARCHAR(32) NOT NULL,
    description VARCHAR(200) NOT NULL DEFAULT '',
    is_system   BOOLEAN NOT NULL DEFAULT false,
    data_scope  VARCHAR(16) NOT NULL DEFAULT 'self',
    status      VARCHAR(16) NOT NULL DEFAULT 'active',
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_roles_scope CHECK (data_scope IN ('self','team')),
    CONSTRAINT ck_roles_status CHECK (status IN ('active','disabled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_roles_code ON roles (code);
"""

CREATE_PERMISSIONS = """
CREATE TABLE IF NOT EXISTS permissions (
    id          SERIAL PRIMARY KEY,
    code        VARCHAR(64) NOT NULL,
    name        VARCHAR(64) NOT NULL,
    type        VARCHAR(16) NOT NULL,
    parent_id   INT REFERENCES permissions(id) ON DELETE RESTRICT,
    route       VARCHAR(128),
    api_pattern VARCHAR(256),
    sort_order  INT NOT NULL DEFAULT 0,
    is_system   BOOLEAN NOT NULL DEFAULT false,
    is_public   BOOLEAN NOT NULL DEFAULT false,
    description VARCHAR(200) NOT NULL DEFAULT '',
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_permissions_type CHECK (type IN ('menu','action','sensitive','data','admin','public','system'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_permissions_code ON permissions (code);
CREATE INDEX IF NOT EXISTS idx_permissions_parent ON permissions (parent_id, sort_order);
CREATE INDEX IF NOT EXISTS idx_permissions_type ON permissions (type);
"""

CREATE_ROLE_PERMISSIONS = """
CREATE TABLE IF NOT EXISTS role_permissions (
    role_id       INT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_id INT NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
    scope         VARCHAR(16) NOT NULL DEFAULT 'self',
    support_only  BOOLEAN NOT NULL DEFAULT false,
    conditions    JSONB NOT NULL DEFAULT '{}',
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (role_id, permission_id),
    CONSTRAINT ck_role_permissions_scope CHECK (scope IN ('self','team','global'))
);
CREATE INDEX IF NOT EXISTS idx_role_permissions_perm ON role_permissions (permission_id);
"""

CREATE_USER_ROLES = """
CREATE TABLE IF NOT EXISTS user_roles (
    user_id     INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id     INT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    assigned_by INT REFERENCES users(id) ON DELETE SET NULL,
    assigned_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at  TIMESTAMP,
    PRIMARY KEY (user_id, role_id)
);
CREATE INDEX IF NOT EXISTS idx_user_roles_role ON user_roles (role_id);
CREATE INDEX IF NOT EXISTS idx_user_roles_expires ON user_roles (expires_at)
    WHERE expires_at IS NOT NULL;
"""

CREATE_USER_PERMISSION_OVERRIDES = """
CREATE TABLE IF NOT EXISTS user_permission_overrides (
    user_id       INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    permission_id INT NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
    effect        VARCHAR(8) NOT NULL,
    scope         VARCHAR(16) NOT NULL DEFAULT 'self',
    conditions    JSONB NOT NULL DEFAULT '{}',
    reason        VARCHAR(200) NOT NULL DEFAULT '',
    expires_at    TIMESTAMP,
    created_by    INT REFERENCES users(id) ON DELETE SET NULL,
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, permission_id),
    CONSTRAINT ck_user_overrides_effect CHECK (effect IN ('allow','deny')),
    CONSTRAINT ck_user_overrides_scope CHECK (scope IN ('self','team','global'))
);
CREATE INDEX IF NOT EXISTS idx_user_overrides_expires ON user_permission_overrides (expires_at)
    WHERE expires_at IS NOT NULL;
"""

CREATE_SUPPORT_SESSIONS = """
CREATE TABLE IF NOT EXISTS support_sessions (
    id             BIGSERIAL PRIMARY KEY,
    admin_user_id  INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    target_user_id INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    reason         VARCHAR(200) NOT NULL,
    token_hash     CHAR(64) NOT NULL,
    expires_at     TIMESTAMP NOT NULL,
    revoked_at     TIMESTAMP,
    revoked_by     INT REFERENCES users(id) ON DELETE SET NULL,
    used_at        TIMESTAMP,
    last_access_at TIMESTAMP,
    access_count   INT NOT NULL DEFAULT 0,
    created_ip     INET,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_support_not_self CHECK (admin_user_id <> target_user_id),
    CONSTRAINT ck_support_expiry CHECK (expires_at > created_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_support_token_hash ON support_sessions (token_hash);
CREATE INDEX IF NOT EXISTS idx_support_admin ON support_sessions (admin_user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_target ON support_sessions (target_user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_support_expires ON support_sessions (expires_at)
    WHERE revoked_at IS NULL;
"""

CREATE_AUDIT_LOG = """
CREATE TABLE IF NOT EXISTS audit_log (
    id             BIGSERIAL PRIMARY KEY,
    actor_user_id  INT REFERENCES users(id) ON DELETE SET NULL,
    target_user_id INT REFERENCES users(id) ON DELETE SET NULL,
    action         VARCHAR(64) NOT NULL,
    resource_type  VARCHAR(32) NOT NULL,
    resource_id    VARCHAR(64),
    before         JSONB,
    after          JSONB,
    ip             INET,
    user_agent     VARCHAR(256),
    request_id     VARCHAR(64),
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_log (actor_user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_log (target_user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_resource ON audit_log (resource_type, resource_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log (action, created_at DESC);
"""

CREATE_USER_CONFIG = """
CREATE TABLE IF NOT EXISTS user_config (
    user_id    INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    config_key VARCHAR(40) NOT NULL,
    params     JSONB NOT NULL DEFAULT '{}',
    enabled    BOOLEAN NOT NULL DEFAULT true,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, config_key)
);
"""

CREATE_USER_SIGNAL_HISTORY = """
CREATE TABLE IF NOT EXISTS user_signal_history (
    id                 BIGSERIAL PRIMARY KEY,
    user_id            INT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    signal_date        DATE NOT NULL,
    stock_code         VARCHAR(6) NOT NULL,
    stock_name         VARCHAR(30) NOT NULL DEFAULT '',
    direction          VARCHAR(7) NOT NULL,
    strength           SMALLINT NOT NULL DEFAULT 0,
    reason             TEXT NOT NULL DEFAULT '',
    model_version      VARCHAR(20) NOT NULL DEFAULT '',
    preference         VARCHAR(10) NOT NULL DEFAULT 'balanced',
    combined_signal    BOOLEAN NOT NULL DEFAULT false,
    suggested_action   VARCHAR(20),
    source_strategies  TEXT,
    params_snapshot    TEXT NOT NULL DEFAULT '',
    predict_5d_return  NUMERIC(8,4),
    predict_10d_return NUMERIC(8,4),
    predict_20d_return NUMERIC(8,4),
    predict_score      NUMERIC(8,4),
    price              NUMERIC(10,2),
    status             VARCHAR(10),
    actual_return      NUMERIC(8,4),
    close_reason       VARCHAR(30),
    closed_at          TIMESTAMP,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_user_signal_direction CHECK (direction IN ('buy','sell'))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_user_signal_day
    ON user_signal_history (user_id, signal_date, stock_code, direction, model_version);
CREATE INDEX IF NOT EXISTS idx_user_signal_date ON user_signal_history (user_id, signal_date);
CREATE INDEX IF NOT EXISTS idx_user_signal_stock
    ON user_signal_history (user_id, stock_code, signal_date DESC);
CREATE INDEX IF NOT EXISTS idx_user_signal_status
    ON user_signal_history (user_id, status) WHERE status IS NULL;
"""

CREATE_AGENT_USAGE_DAILY = """
CREATE TABLE IF NOT EXISTS agent_usage_daily (
    user_id           INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    usage_date        DATE NOT NULL,
    messages          INT NOT NULL DEFAULT 0,
    llm_calls         INT NOT NULL DEFAULT 0,
    prompt_tokens     BIGINT NOT NULL DEFAULT 0,
    completion_tokens BIGINT NOT NULL DEFAULT 0,
    tool_calls        INT NOT NULL DEFAULT 0,
    updated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, usage_date)
);
"""

CREATE_MODEL_SCORE_DAILY = """
CREATE TABLE IF NOT EXISTS model_score_daily (
    model_version VARCHAR(20) NOT NULL,
    trade_date    DATE NOT NULL,
    stock_code    VARCHAR(6) NOT NULL,
    score         NUMERIC(12,6),
    rank_pct      NUMERIC(8,6),
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (model_version, trade_date, stock_code)
);
CREATE INDEX IF NOT EXISTS idx_model_score_date ON model_score_daily (trade_date, model_version);
"""

# ── 顺序很重要（满足外键/依赖）──

ALL_TABLES = [
    ("users", CREATE_USERS),
    ("roles", CREATE_ROLES),
    ("permissions", CREATE_PERMISSIONS),
    ("role_permissions", CREATE_ROLE_PERMISSIONS),
    ("user_roles", CREATE_USER_ROLES),
    ("user_permission_overrides", CREATE_USER_PERMISSION_OVERRIDES),
    ("support_sessions", CREATE_SUPPORT_SESSIONS),
    ("audit_log", CREATE_AUDIT_LOG),
    ("user_config", CREATE_USER_CONFIG),
    ("user_signal_history", CREATE_USER_SIGNAL_HISTORY),
    ("agent_usage_daily", CREATE_AGENT_USAGE_DAILY),
    ("model_score_daily", CREATE_MODEL_SCORE_DAILY),
    ("backfill_tasks", CREATE_BACKFILL_TASKS),
    ("trade_calendar", CREATE_TRADE_CALENDAR),
    ("stock_master", CREATE_STOCK_MASTER),
    ("daily_quote", CREATE_DAILY_QUOTE),
    ("index_daily_quote", CREATE_INDEX_DAILY_QUOTE),
    ("portfolio", CREATE_PORTFOLIO),
    ("portfolio_history", CREATE_PORTFOLIO_HISTORY),
    ("trade_import_batch", CREATE_TRADE_IMPORT_BATCH),
    ("trade_slip", CREATE_TRADE_SLIP),
    ("trade_intraday", CREATE_TRADE_INTRADAY),
    ("trade_cash_snapshot", CREATE_TRADE_CASH_SNAPSHOT),
    ("trade_plan", CREATE_TRADE_PLAN),
    ("trade_journal", CREATE_TRADE_JOURNAL),
    ("watch_groups", CREATE_WATCH_GROUPS),
    ("signal_history", CREATE_SIGNAL_HISTORY),
    ("strategy_config", CREATE_STRATEGY_CONFIG),
    ("stock_fundamentals", CREATE_STOCK_FUNDAMENTALS),
    ("stock_fundamentals_history", CREATE_FUNDAMENTALS_HISTORY),
    ("stock_treemap_cache", CREATE_TREEMAP_CACHE),
    ("stock_treemap_intraday", CREATE_TREEMAP_INTRADAY),
    ("zt_pool_daily", CREATE_ZT_POOL_DAILY),
    ("sector_flow_daily", CREATE_SECTOR_FLOW_DAILY),
    ("daily_completeness", CREATE_DAILY_COMPLETENESS),
    ("data_stats_cache", CREATE_STATS_CACHE),
    ("dag_run_log", CREATE_DAG_RUN_LOG),
    ("dag_config", CREATE_DAG_CONFIG),
    ("model_versions", CREATE_MODEL_VERSIONS),
    ("training_trials", CREATE_MODEL_TRIALS),
    ("version_comparisons", CREATE_MODEL_COMPARISONS),
    ("model_health", CREATE_MODEL_HEALTH),
    ("features", CREATE_FEATURES),
    ("factor_ic_stats", CREATE_FACTOR_IC_STATS),
    ("paper_positions", CREATE_PAPER_POSITIONS),
    ("risk_alerts", CREATE_RISK_ALERTS),
    ("stock_minute_bar", CREATE_MINUTE_BAR),
    ("intraday_ai_event", CREATE_INTRADAY_AI_EVENT),
    ("intraday_signal_outcome", CREATE_INTRADAY_SIGNAL_OUTCOME),
    ("backfill_ext_checked", CREATE_BACKFILL_EXT_CHECKED),
    ("moneyflow_hsgt", CREATE_MONEYFLOW_HSGT),
    ("block_trade", CREATE_BLOCK_TRADE),
    ("stock_share_float", CREATE_SHARE_FLOAT),
    ("stock_repurchase", CREATE_REPURCHASE),
    ("stock_dividend", CREATE_DIVIDEND),
    ("stock_forecast", CREATE_FORECAST),
    ("stock_express", CREATE_EXPRESS),
    ("stock_report_rc", CREATE_REPORT_RC),
    ("stock_consensus_daily", CREATE_CONSENSUS_DAILY),
    ("stock_income", CREATE_INCOME),
    ("fina_indicator", CREATE_FINA_INDICATOR),
    ("index_weight", CREATE_INDEX_WEIGHT),
    ("paper_trades", CREATE_PAPER_TRADES),
    ("backtest_records", CREATE_BACKTEST_RECORDS),
    ("backtest_trades", CREATE_BACKTEST_TRADES),
    ("backtest_daily_records", CREATE_BACKTEST_DAILY_RECORDS),
    ("data_lineage", CREATE_DATA_LINEAGE),
    ("feature_values", CREATE_FEATURE_VALUES),
    ("dag_flows", CREATE_DAG_FLOWS),
    ("dag_flow_versions", CREATE_DAG_FLOW_VERSIONS),
    ("entity_stats", CREATE_ENTITY_STATS),
    ("stock_top_list", CREATE_TOP_LIST),
    ("stock_moneyflow", CREATE_MONEYFLOW),
    ("stock_hk_hold", CREATE_HK_HOLD),
    ("stock_margin_detail", CREATE_MARGIN_DETAIL),
    ("stock_holder_number", CREATE_HOLDER_NUMBER),
    ("cb_basic", CREATE_CB_BASIC),
    ("cb_daily", CREATE_CB_DAILY),
    ("cb_share", CREATE_CB_SHARE),
    ("cb_metrics", CREATE_CB_METRICS),
    ("tushare_quota", CREATE_TUSHARE_QUOTA),
    ("xueqiu_status", CREATE_XUEQIU_STATUS),
    ("xueqiu_crawl_state", CREATE_XUEQIU_CRAWL_STATE),
    ("xueqiu_runtime", CREATE_XUEQIU_RUNTIME),
    ("xueqiu_sentiment", CREATE_XUEQIU_SENTIMENT),
    ("news_item", CREATE_NEWS_ITEM),
    ("news_stock", CREATE_NEWS_STOCK),
    ("news_summary", CREATE_NEWS_SUMMARY),
    ("news_crawl_state", CREATE_NEWS_CRAWL_STATE),
    ("news_poll_state", CREATE_NEWS_POLL_STATE),
    ("agent", CREATE_AGENT),
    ("macro_indicator", CREATE_MACRO_INDICATOR),
    ("index_valuation", CREATE_INDEX_VALUATION),
    ("market_sentiment_daily", CREATE_MARKET_SENTIMENT_DAILY),
    ("ext_api_call_log", CREATE_EXT_API_CALL_LOG),
]



def _split_statements(sql: str) -> list:
    """按 ';' 切分 SQL，但 $$...$$ dollar-quote 体（plpgsql DO/函数）内部不切。

    无 $-quote 时退化为普通 split(';')，行为与旧版一致。"""
    if "$$" not in sql:
        return sql.split(";")
    stmts, buf, in_dollar = [], [], False
    i = 0
    while i < len(sql):
        if sql.startswith("$$", i):
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        if sql[i] == ";" and not in_dollar:
            stmts.append("".join(buf))
            buf = []
        else:
            buf.append(sql[i])
        i += 1
    if buf:
        stmts.append("".join(buf))
    return stmts


def _ensure_readonly_role(sync_session) -> None:
    """为 Agent 原始 SQL 准备最小权限只读角色 stone_ro。

    仅授予 SHARED_TABLES 的 SELECT；个人/身份/审计表无任何权限，即使 SQL
    表白名单被绕过，数据库层仍会拒绝。非超级用户部署无法创建角色时只告警。
    """
    from app.data_scope import SHARED_TABLES
    try:
        is_super = sync_session.execute(text(
            "SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar()
        if not is_super:
            logger.warning("[schema] 当前数据库用户非超级用户，跳过 stone_ro 创建")
            return
        exists = sync_session.execute(text(
            "SELECT 1 FROM pg_roles WHERE rolname = 'stone_ro'")).scalar()
        if not exists:
            sync_session.execute(text("CREATE ROLE stone_ro NOLOGIN"))
        sync_session.execute(text("GRANT USAGE ON SCHEMA public TO stone_ro"))
        sync_session.execute(text("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM stone_ro"))
        rows = sync_session.execute(text("""
            SELECT c.relname FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind IN ('r','v','p','m')
              AND c.relname = ANY(:names)
        """), {"names": list(SHARED_TABLES)}).scalars().all()
        if rows:
            names = ", ".join(f'public."{str(n).replace(chr(34), chr(34) * 2)}"' for n in rows)
            sync_session.execute(text(f"GRANT SELECT ON TABLE {names} TO stone_ro"))
        sync_session.execute(text(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT ON TABLES TO stone_ro"))
        sync_session.execute(text(
            "ALTER ROLE stone_ro SET default_transaction_read_only = on"))
        sync_session.commit()
        logger.info(f"[schema] stone_ro 只读角色就绪，授权表 {len(rows)} 张")
    except Exception as e:
        sync_session.rollback()
        logger.warning(f"[schema] stone_ro 创建/授权失败（Agent SQL 将拒绝执行）: {str(e)[:200]}")


def _strip_leading_comments(stmt: str) -> str:
    """去掉分段开头的纯注释行，避免带注释的 DDL（如 feature_values 分区 DO 块）被跳过。"""
    lines = stmt.splitlines()
    while lines and (not lines[0].strip() or lines[0].lstrip().startswith("--")):
        lines.pop(0)
    return "\n".join(lines).strip()


def init_db(sync_session) -> None:
    """初始化数据库：建表 + 默认数据。幂等，可重复执行。"""
    # DDL 锁超时：避免长事务（如特征计算）持锁时启动被无限阻塞；超时后本会话失败可重试
    try:
        sync_session.execute(text("SET lock_timeout = '15s'"))
    except Exception:
        pass
    for name, sql in ALL_TABLES:
        for stmt in _split_statements(sql.strip()):
            stmt = _strip_leading_comments(stmt)
            if stmt:
                try:
                    sync_session.execute(text(stmt))
                    sync_session.commit()
                except Exception as e:
                    # 已存在类错误可继续；其余失败需 rollback 后再判断，
                    # 否则事务进入 aborted 状态导致后续所有语句报错
                    sync_session.rollback()
                    if "already exists" not in str(e).lower() and "duplicate" not in str(e).lower() and "relation" not in str(e).lower():
                        raise

    # 默认策略配置
    sync_session.execute(text(DEFAULT_STRATEGY_CONFIG))

    # 多用户/RBAC 种子（权限节点、系统角色、种子管理员；幂等）
    try:
        from app.auth.seed import seed_auth
        admin_id = seed_auth(sync_session)
        sync_session.commit()
    except Exception as e:
        sync_session.rollback()
        # 认证种子失败不应静默：否则系统无 admin 可登录
        raise RuntimeError(f"RBAC seed failed: {e}") from e

    # 迁移：个人表加 owner（P2：portfolio/watch；trade_* 在 P3 继续）
    try:
        for ddl in [
            "ALTER TABLE portfolio ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT",
            "ALTER TABLE portfolio_history ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT",
            "ALTER TABLE watch_groups ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT",
        ]:
            sync_session.execute(text(ddl))
        sync_session.execute(text("UPDATE portfolio SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
        sync_session.execute(text("UPDATE portfolio_history SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
        sync_session.execute(text("UPDATE watch_groups SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
        sync_session.execute(text("DROP INDEX IF EXISTS idx_portfolio_active_stock"))
        sync_session.execute(text("DROP INDEX IF EXISTS idx_ph_stock"))
        sync_session.execute(text("ALTER TABLE watch_groups DROP CONSTRAINT IF EXISTS watch_groups_group_name_key"))

        # 每个用户只保留一个默认组；已有非默认“自选”则提升；完全没有则补建
        sync_session.execute(text("""
            UPDATE watch_groups g SET is_default=false
            WHERE g.is_default=true
              AND g.id <> (SELECT min(x.id) FROM watch_groups x
                           WHERE x.user_id=g.user_id AND x.is_default=true)
        """))
        sync_session.execute(text("""
            UPDATE watch_groups g SET is_default=true
            WHERE g.group_name='自选' AND g.is_default=false
              AND NOT EXISTS (SELECT 1 FROM watch_groups x
                              WHERE x.user_id=g.user_id AND x.is_default=true)
        """))
        sync_session.execute(text("""
            INSERT INTO watch_groups (user_id, group_name, is_default, sort_order)
            SELECT u.id, '自选', true, 0 FROM users u
            WHERE NOT EXISTS (SELECT 1 FROM watch_groups g
                              WHERE g.user_id=u.id AND g.group_name='自选')
        """))
        sync_session.execute(text(
            "ALTER TABLE watch_groups ALTER COLUMN user_id SET NOT NULL"))
        for ddl in [
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_portfolio_user_stock_active ON portfolio (user_id, stock_code) WHERE is_active=true",
            "CREATE INDEX IF NOT EXISTS idx_portfolio_user_active ON portfolio (user_id, is_active, updated_at DESC)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_watch_user_group_name ON watch_groups (user_id, group_name)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_watch_user_default ON watch_groups (user_id) WHERE is_default=true",
            "CREATE INDEX IF NOT EXISTS idx_watch_user_sort ON watch_groups (user_id, is_default DESC, sort_order, id)",
            "CREATE INDEX IF NOT EXISTS idx_ph_user_stock ON portfolio_history (user_id, stock_code, created_at DESC)",
        ]:
            sync_session.execute(text(ddl))

        # P3：交割单/导入批次 owner
        sync_session.execute(text(
            "ALTER TABLE trade_slip ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT"))
        sync_session.execute(text(
            "ALTER TABLE trade_import_batch ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT"))
        sync_session.execute(text("UPDATE trade_slip SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
        sync_session.execute(text("UPDATE trade_import_batch SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
        sync_session.execute(text("DROP INDEX IF EXISTS uq_trade_slip_order"))
        sync_session.execute(text("DROP INDEX IF EXISTS uq_trade_slip_hash"))
        sync_session.execute(text("ALTER TABLE trade_slip ALTER COLUMN user_id SET NOT NULL"))
        sync_session.execute(text("ALTER TABLE trade_import_batch ALTER COLUMN user_id SET NOT NULL"))
        for ddl in [
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_trade_slip_user_order ON trade_slip (user_id, account_no, trade_date, order_no) WHERE order_no <> ''",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_trade_slip_user_hash ON trade_slip (user_id, row_hash)",
            "CREATE INDEX IF NOT EXISTS idx_trade_slip_user_date ON trade_slip (user_id, trade_date DESC)",
            "CREATE INDEX IF NOT EXISTS idx_trade_slip_user_code ON trade_slip (user_id, stock_code, trade_date)",
            "CREATE INDEX IF NOT EXISTS idx_trade_slip_user_batch ON trade_slip (user_id, import_batch_id)",
            "CREATE INDEX IF NOT EXISTS idx_trade_batch_user ON trade_import_batch (user_id, created_at DESC)",
        ]:
            sync_session.execute(text(ddl))

        # P3：盘中记录/现金/计划/日志 owner
        for table in ("trade_intraday", "trade_cash_snapshot", "trade_plan", "trade_journal"):
            sync_session.execute(text(
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT"))
            sync_session.execute(text(f"UPDATE {table} SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
            sync_session.execute(text(f"ALTER TABLE {table} ALTER COLUMN user_id SET NOT NULL"))
        for table in ("trade_cash_snapshot", "trade_plan", "trade_journal"):
            sync_session.execute(text(f"""
                DO $$
                BEGIN
                  IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conrelid = '{table}'::regclass AND contype = 'p'
                      AND pg_get_constraintdef(oid) LIKE '%(user_id, trade_date)%'
                  ) THEN
                    ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {table}_pkey;
                    ALTER TABLE {table} ADD PRIMARY KEY (user_id, trade_date);
                  END IF;
                END $$;
            """))
        for ddl in [
            "CREATE INDEX IF NOT EXISTS idx_trade_intraday_user_date ON trade_intraday (user_id, trade_date DESC)",
            "CREATE INDEX IF NOT EXISTS idx_trade_intraday_user_code ON trade_intraday (user_id, stock_code, trade_date)",
        ]:
            sync_session.execute(text(ddl))

        # P3：告警 owner（NULL=模型/系统告警；it* 归种子管理员）
        for ddl in [
            "ALTER TABLE risk_alerts ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE SET NULL",
            "ALTER TABLE risk_alerts ADD COLUMN IF NOT EXISTS ack_by INT REFERENCES users(id) ON DELETE SET NULL",
            "ALTER TABLE risk_alerts ADD COLUMN IF NOT EXISTS ack_at TIMESTAMP",
            "UPDATE risk_alerts SET user_id=:a WHERE user_id IS NULL AND kind LIKE 'it%%'",
            "CREATE INDEX IF NOT EXISTS idx_ra_user_ack ON risk_alerts (user_id, ack, id)",
            "CREATE INDEX IF NOT EXISTS idx_ra_user_date_kind ON risk_alerts (user_id, trade_date, kind)",
            "CREATE INDEX IF NOT EXISTS idx_ra_user_stock ON risk_alerts (user_id, stock_code, created_at DESC)",
        ]:
            sync_session.execute(text(ddl), {"a": admin_id} if ":a" in ddl else {})

        # P4：AI 事件/结果追踪 owner
        # P6：Agent 会话 owner
        sync_session.execute(text(
            "ALTER TABLE agent_sessions ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT"))
        sync_session.execute(text("UPDATE agent_sessions SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
        sync_session.execute(text("ALTER TABLE agent_sessions ALTER COLUMN user_id SET NOT NULL"))
        sync_session.execute(text(
            "CREATE INDEX IF NOT EXISTS idx_agent_sess_user_updated ON agent_sessions (user_id, updated_at DESC)"))

        for table in ("intraday_ai_event", "intraday_signal_outcome"):
            sync_session.execute(text(
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id INT REFERENCES users(id) ON DELETE RESTRICT"))
            sync_session.execute(text(f"""
                UPDATE {table} t SET user_id = COALESCE(r.user_id, :a)
                FROM risk_alerts r
                WHERE r.id = t.alert_id AND t.user_id IS NULL
            """), {"a": admin_id})
            sync_session.execute(text(f"UPDATE {table} SET user_id=:a WHERE user_id IS NULL"), {"a": admin_id})
            sync_session.execute(text(f"ALTER TABLE {table} ALTER COLUMN user_id SET NOT NULL"))
            ts_col = "created_at" if table == "intraday_ai_event" else "alert_time"
            sync_session.execute(text(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_user ON {table} (user_id, {ts_col} DESC)"))
        sync_session.commit()
    except Exception as e:
        sync_session.rollback()
        logger.warning(f"[schema] 个人表 owner 迁移失败: {str(e)[:200]}")

    # 播种：宏观与指数估值采集流程（每日 23:05，幂等；同名流程存在则跳过）
    try:
        import json as _json_seed
        _nodes = _json_seed.dumps([{"node_name": "macro_daily", "deps": []}], ensure_ascii=False)
        sync_session.execute(text(
            "INSERT INTO dag_flows (flow_name, description, nodes, edges, cron_expr, status) "
            "VALUES ('宏观与指数估值采集', '每日 23:05 采集宏观月度指标（CPI/PPI/GDP/M0M1M2/SHIBOR）"
            "与指数每日估值（tushare）', :nodes, '[]', '5 23 * * *', 'published') "
            "ON CONFLICT (flow_name) DO NOTHING"
        ), {"nodes": _nodes})
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：cb_share 从「每债最新快照」升级为「按日历史」
    # 旧表 PK=bond_code；新表 PK=(bond_code, asof_date)。旧行 asof_date 均非空，
    # 迁移前先把异常空值补成当天，再替换主键（幂等）。
    try:
        pk = sync_session.execute(text("""
            SELECT conname, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid='cb_share'::regclass AND contype='p'
        """)).fetchone()
        if pk and pk[1] == 'PRIMARY KEY (bond_code)':
            sync_session.execute(text(
                "UPDATE cb_share SET asof_date=CURRENT_DATE WHERE asof_date IS NULL"))
            sync_session.execute(text(f'ALTER TABLE cb_share DROP CONSTRAINT "{pk[0]}"'))
            sync_session.execute(text(
                "ALTER TABLE cb_share ALTER COLUMN asof_date SET NOT NULL"))
            sync_session.execute(text(
                "ALTER TABLE cb_share ADD PRIMARY KEY (bond_code, asof_date)"))
            sync_session.execute(text(
                "CREATE INDEX IF NOT EXISTS idx_cb_share_bond_date ON cb_share (bond_code, asof_date DESC)"))
            sync_session.commit()
    except Exception as _e:
        sync_session.rollback()
        logger.warning(f"[schema] cb_share 历史化迁移失败: {str(_e)[:160]}")

    # 播种：可转债数据流程（每日 18:40，独立于 A 股主流程；幂等；同名流程存在则跳过）
    try:
        sync_session.execute(text("""
            INSERT INTO dag_config (node_name, deps, label, sort_order)
            VALUES ('cb_daily', '', '🧾 可转债采集', 59)
            ON CONFLICT (node_name) DO UPDATE SET deps='', label='🧾 可转债采集', sort_order=59
        """))
        _cb_nodes = _json_seed.dumps([
            {"node_name": "cron", "deps": [], "position": {"x": 20, "y": 20}},
            {"node_name": "cb_daily", "deps": ["cron"], "position": {"x": 220, "y": 20}},
        ], ensure_ascii=False)
        sync_session.execute(text("""
            INSERT INTO dag_flows (flow_name, description, nodes, edges, cron_expr, status, is_active)
            SELECT '可转债数据', '每日 18:40 采集可转债基础信息/日行情/转股余额（tushare cb_basic/cb_daily/cb_share）',
                   :n, :e, '40 18 * * *', 'published', true
            WHERE NOT EXISTS (SELECT 1 FROM dag_flows WHERE flow_name='可转债数据')
        """), {
            'n': _cb_nodes,
            'e': '[{"source": "cron", "target": "cb_daily"}]',
        })
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：watch_group_items.join_price（加入后涨跌幅基准价；旧行 NULL 由查询按加入日收盘回退）
    try:
        sync_session.execute(text(
            "ALTER TABLE watch_group_items ADD COLUMN IF NOT EXISTS join_price NUMERIC(12,4)"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：盘中手工记录补硬拦截标记/覆盖理由（行为摩擦 + 冷静期）
    for _col, _ddl in (("hard_block", "BOOLEAN NOT NULL DEFAULT false"),
                       ("override_reason", "VARCHAR(200) NOT NULL DEFAULT ''"),
                       ("emotion", "VARCHAR(16) NOT NULL DEFAULT ''")):
        try:
            sync_session.execute(text(
                f"ALTER TABLE trade_intraday ADD COLUMN IF NOT EXISTS {_col} {_ddl}"))
            sync_session.commit()
        except Exception:
            sync_session.rollback()

    # 迁移：分时树图快照补 open/high/low（行业资金流估算用 CLV）
    for _col in ("open", "high", "low"):
        try:
            sync_session.execute(text(
                f"ALTER TABLE stock_treemap_intraday ADD COLUMN IF NOT EXISTS {_col} NUMERIC(12,4)"))
            sync_session.commit()
        except Exception:
            sync_session.rollback()

    # 迁移：雪球情绪治理视图（design/06 数据治理层，规则可随噪音形态演进直接改视图定义）
    #  - 公告帖：user_id=-1（雪球官方系统号）或 source='公告'，零互动纯播报
    #  - 水军：发帖 ≥100 且跨股 ≥50（广撒网营销号），或单账号日均 >80 帖
    #  - v_xueqiu_clean_status：下游情绪分析统一入口（排除官方+水军）
    xq_views = """
    CREATE OR REPLACE VIEW v_xueqiu_user_stats AS
    SELECT user_id,
           COUNT(*) AS n_posts,
           COUNT(DISTINCT code) AS n_stocks,
           COUNT(DISTINCT created_at::date) AS n_days,
           COUNT(*)::float / GREATEST(COUNT(DISTINCT created_at::date), 1) AS posts_per_day,
           COALESCE(SUM(like_count + reply_count), 0) AS interactions
    FROM xueqiu_status WHERE user_id != -1 GROUP BY user_id;

    CREATE OR REPLACE VIEW v_xueqiu_spam_users AS
    SELECT user_id, n_posts, n_stocks, posts_per_day,
           CASE WHEN n_posts >= 100 AND n_stocks >= 50 THEN 'broadcaster'
                WHEN posts_per_day > 80 THEN 'flooder' END AS spam_type
    FROM v_xueqiu_user_stats
    WHERE (n_posts >= 100 AND n_stocks >= 50) OR posts_per_day > 80;

    CREATE OR REPLACE VIEW v_xueqiu_clean_status AS
    SELECT s.* FROM xueqiu_status s
    WHERE s.user_id != -1 AND s.source != '公告'
      AND NOT EXISTS (SELECT 1 FROM v_xueqiu_spam_users sp WHERE sp.user_id = s.user_id);
    """
    for stmt in xq_views.split(";"):
        stmt = stmt.strip()
        if not stmt:
            continue
        try:
            sync_session.execute(text(stmt))
            sync_session.commit()
        except Exception as e:
            sync_session.rollback()
            if "does not exist" not in str(e).lower():
                logger.warning(f"雪球视图迁移失败（忽略）: {e}")

    # 迁移：xueqiu_sentiment.prompt_ver（打分提示词版本；同模型下改 prompt 后可做 A/B 对照）
    try:
        sync_session.execute(text(
            "ALTER TABLE xueqiu_sentiment ADD COLUMN IF NOT EXISTS prompt_ver VARCHAR(8)"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：删除旧 strategy 节点（已从 NODE_FN_MAP 移除）
    try:
        sync_session.execute(text("DELETE FROM dag_config WHERE node_name='strategy'"))
    except Exception:
        sync_session.rollback()

    # 迁移：更新 stats 节点依赖（去掉 strategy）
    try:
        sync_session.execute(text("UPDATE dag_config SET deps='treemap,model_health,index,etf' WHERE node_name='stats' AND deps LIKE '%strategy%'"))
    except Exception:
        sync_session.rollback()

    # 迁移：已有库补充基础指标配置（幂等）
    indicators = [
        ('boll', 'BOLL', True, '{"period": 20, "std_mult": 2.0}'),
        ('macd', 'MACD', True, '{"fast": 12, "slow": 26, "signal": 9}'),
        ('rsi', 'RSI', True, '{"period": 14}'),
        ('atr', 'ATR', True, '{"period": 14}'),
        ('ma', 'MA', True, '{"periods": [5, 20, 60, 250]}'),
        ('volume', '量能', True, '{"vol_ma_period": 5}'),
    ]
    for name, display, enabled, params in indicators:
        try:
            sync_session.execute(text("INSERT INTO strategy_config (strategy_name, display_name, enabled, params) VALUES (:n,:d,:e,:p) ON CONFLICT (strategy_name) DO NOTHING"),
                                {"n": name, "d": display, "e": enabled, "p": params})
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 迁移：signal_history 新增模型训练列（幂等）
    for col, col_type in [
        ('ml_confidence', 'DECIMAL(5,3)'),
        ('forward_5d_return', 'DECIMAL(8,4)'),
        ('forward_10d_return', 'DECIMAL(8,4)'),
        ('forward_20d_return', 'DECIMAL(8,4)'),
        ('actual_return', 'DECIMAL(8,4)'),
        ('close_reason', 'VARCHAR(30)'),
        ('closed_at', 'TIMESTAMP'),
        ('model_version', 'VARCHAR(20)'),
    ]:
        try:
            sync_session.execute(text(f"ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()
    # 迁移：signal_history.model_version 索引
    try:
        sync_session.execute(text("CREATE INDEX IF NOT EXISTS idx_sh_model_version ON signal_history (model_version)"))
    except Exception:
        sync_session.rollback()

    # 迁移：model_versions 新增 deleted_at 列（幂等）
    try:
        sync_session.execute(text("ALTER TABLE model_versions ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMP"))
    except Exception:
        sync_session.rollback()

    # 迁移：signal_history 新增预测模型列（v2.6+）
    for col, col_type in [
        ('predict_5d_return', 'DECIMAL(8,4)'),
        ('predict_10d_return', 'DECIMAL(8,4)'),
        ('predict_20d_return', 'DECIMAL(8,4)'),
        ('predict_score', 'DECIMAL(8,4)'),
    ]:
        try:
            sync_session.execute(text(f"ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()

    # 迁移：daily_completeness 新增 baseline 列
    for col in ['stock_baseline', 'index_baseline', 'etf_baseline', 'fund_baseline']:
        try:
            sync_session.execute(text(f"ALTER TABLE daily_completeness ADD COLUMN IF NOT EXISTS {col} INTEGER DEFAULT 0"))
        except Exception:
            sync_session.rollback()

    # 迁移：daily_completeness 新增拓展表当日行数（JSONB，v3.8 完整度拓展）
    try:
        sync_session.execute(text("ALTER TABLE daily_completeness ADD COLUMN IF NOT EXISTS ext_stats JSONB"))
    except Exception:
        sync_session.rollback()

    # 迁移：risk_alerts 新增 stock_code（P1 盘中提醒按个股查询；历史风控告警保持 NULL）
    try:
        sync_session.execute(text(
            "ALTER TABLE risk_alerts ADD COLUMN IF NOT EXISTS stock_code VARCHAR(6)"))
        sync_session.execute(text(
            "CREATE INDEX IF NOT EXISTS idx_ra_stock ON risk_alerts (stock_code, created_at DESC)"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：因子一致性自愈节点（2026-09-14）——tushare 回溯性重定基 adj_factor
    # 会在半修正窗口拉数时造成跨界假跳变，静默污染标签/IC/回测，故每日自愈
    try:
        sync_session.execute(text("""
            INSERT INTO dag_config (node_name, deps, label, sort_order)
            VALUES ('factor_heal', 'kline', '因子一致性自愈', 3)
            ON CONFLICT (node_name) DO UPDATE SET deps='kline', label='因子一致性自愈', sort_order=3
        """))
        # feature_compute 需等自愈结束：否则两者并发写 feature_values（自愈按代码 DELETE+COPY）
        sync_session.execute(text("""
            UPDATE dag_config SET deps = deps || ',factor_heal'
            WHERE node_name='feature_compute' AND deps NOT LIKE '%factor_heal%'
        """))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：模型新鲜度守护节点（2026-09-14）——陈旧告警（risk_alerts kind='model_stale'
    # 走既有 WS/Chrome 通知通道）+ 滚动重训（克隆 ACTIVE 自动起训，只落 DRAFT 待人工激活）。
    # 背景：模型曾 8 个月未重训无人察觉（2026-09-11 评估缺陷之一）。
    try:
        sync_session.execute(text("""
            INSERT INTO dag_config (node_name, deps, label, sort_order)
            VALUES ('rolling_retrain', 'model_signal', '🧬 模型新鲜度守护', 95)
            ON CONFLICT (node_name) DO UPDATE SET deps='model_signal', label='🧬 模型新鲜度守护', sort_order=95
        """))
        # strategy_config 无唯一约束：仅缺失时补种默认参数（已存在不覆盖，用户可改）
        sync_session.execute(text("""
            INSERT INTO strategy_config (strategy_name, display_name, enabled, params)
            SELECT 'model_freshness', '模型新鲜度守护', true,
                   '{"warn_days": 21, "alert_days": 30, "cooldown_days": 14, "retrain_enabled": true}'
            WHERE NOT EXISTS (SELECT 1 FROM strategy_config WHERE strategy_name='model_freshness')
        """))
        # 迁移：两融独立采集节点（2026-09-16）——盘后 ~17:30 发布，主流程 17:00 拉不到，
        # 用户将以独立流程 18:00 触发；节点自带 trade_calendar 对齐的历史补数
        try:
            sync_session.execute(text("""
                INSERT INTO dag_config (node_name, deps, label, sort_order)
                VALUES ('margin_daily', '', '💰 两融采集/补数', 96)
                ON CONFLICT (node_name) DO UPDATE SET deps='', label='💰 两融采集/补数', sort_order=96
            """))
            sync_session.execute(text("""
                INSERT INTO strategy_config (strategy_name, display_name, enabled, params)
                SELECT 'margin_collect', '两融采集', true,
                       '{"start_date": "2014-01-01", "reserve": 1500, "max_days_per_run": 2500}'
                WHERE NOT EXISTS (SELECT 1 FROM strategy_config WHERE strategy_name='margin_collect')
            """))
            sync_session.commit()
        except Exception:
            sync_session.rollback()

        # 迁移：雪球情绪打分独立节点（2026-09-24）——帖子 24h 产生、由常驻 poller
        # 断点采集，主流程 17:00 跑时当日帖远未收全（盘后讨论才是散户情绪高发段），
        # 故独立流程凌晨 02:00 跑完整日。与 margin_daily 同一模式（发布时点晚于主流程）。
        try:
            sync_session.execute(text("""
                INSERT INTO dag_config (node_name, deps, label, sort_order)
                VALUES ('xueqiu_sentiment', '', '💬 雪球情绪打分', 97)
                ON CONFLICT (node_name) DO UPDATE SET deps='', label='💬 雪球情绪打分', sort_order=97
            """))
            sync_session.execute(text("""
                INSERT INTO strategy_config (strategy_name, display_name, enabled, params)
                SELECT 'xueqiu_sentiment', '雪球情绪打分', true,
                       '{"min_heat": 5, "max_posts": 8000, "workers": 8}'
                WHERE NOT EXISTS (SELECT 1 FROM strategy_config WHERE strategy_name='xueqiu_sentiment')
            """))
            # 独立定时流程（02:00）：cron_scheduler 扫 status='published' 的 cron_expr，
            # 按 last_run_at 幂等触发。nodes 数组是执行权威（executor 按它建 DAG），
            # 故须含 cron 根标记 + 打分节点（与「两融采集」流程同构）。
            # 仅缺失时补种，已存在则不动（用户可能在 UI 调过时间/画布位置）
            sync_session.execute(text("""
                INSERT INTO dag_flows (flow_name, description, nodes, edges, cron_expr, status, is_active)
                SELECT '雪球情绪打分', '雪球帖子 LLM 情绪打分（凌晨跑完整日，热帖优先，幂等续跑）',
                       :n, :e, '00 02 * * *', 'published', false
                WHERE NOT EXISTS (SELECT 1 FROM dag_flows WHERE flow_name='雪球情绪打分')
            """), {
                'n': '[{"deps": [], "position": {"x": 20, "y": 20}, "node_name": "cron"}, '
                     '{"deps": ["cron"], "position": {"x": 20, "y": 120}, '
                     '"node_name": "xueqiu_sentiment"}]',
                'e': '[{"source": "cron", "target": "xueqiu_sentiment"}]',
            })
            sync_session.commit()
        except Exception:
            sync_session.rollback()

        # 迁移：市场情绪日度（v3.22，恐慌指数趋势）——收盘后落库当日情绪分，
        # 历史（2000 起）由 scripts/backfill_sentiment_daily.py 从 daily_quote 重算。
        # 序列统一三成分口径（VWAP 项缺省 10 分），score_rt 只在当日节点落库有值。
        try:
            sync_session.execute(text("""
                INSERT INTO dag_config (node_name, deps, label, sort_order)
                VALUES ('sentiment_daily', '', '📉 市场情绪日度', 98)
                ON CONFLICT (node_name) DO UPDATE SET deps='', label='📉 市场情绪日度', sort_order=98
            """))
            # 独立定时流程（15:30 收盘后）：等 treemap 快照落定，避开 17:00 主流程
            sync_session.execute(text("""
                INSERT INTO dag_flows (flow_name, description, nodes, edges, cron_expr, status, is_active)
                SELECT '市场情绪日度', '收盘后落库当日市场情绪分（恐慌指数趋势，幂等）',
                       :n, :e, '30 15 * * *', 'published', false
                WHERE NOT EXISTS (SELECT 1 FROM dag_flows WHERE flow_name='市场情绪日度')
            """), {
                'n': '[{"deps": [], "position": {"x": 20, "y": 20}, "node_name": "cron"}, '
                     '{"deps": ["cron"], "position": {"x": 20, "y": 120}, '
                     '"node_name": "sentiment_daily"}]',
                'e': '[{"source": "cron", "target": "sentiment_daily"}]',
            })
            sync_session.commit()
        except Exception:
            sync_session.rollback()

        # 迁移：新闻资讯模块（design/07，2026-09-29）——第 1 层原文 + 第 2 层 LLM 总结
        #  关注池 v_focus_pool = 持仓 ∪ 自选分组：既是采集分片轮转的范围（个股新闻/研报/公告
        #  只采池内，不采全市场 5000 只），也是文本→个股匹配的字典——限定在几百个名字内
        #  暴力长名优先完全够用，且天然绕开全市场重名/短名歧义。
        #  v_news_feed = 原文 LEFT JOIN 总结：下游（API/前端）统一入口，未总结的行 summary 为 NULL。
        news_views = """
        DROP VIEW IF EXISTS v_focus_pool CASCADE;
        CREATE VIEW v_focus_pool AS
        SELECT p.user_id, p.stock_code
        FROM portfolio p
        WHERE p.is_active = true AND p.quantity > 0
        UNION
        SELECT g.user_id, i.stock_code
        FROM watch_group_items i JOIN watch_groups g ON g.id = i.group_id;

        DROP VIEW IF EXISTS v_focus_pool_all CASCADE;
        CREATE VIEW v_focus_pool_all AS
        SELECT DISTINCT stock_code FROM v_focus_pool;

        CREATE OR REPLACE VIEW v_news_feed AS
        SELECT n.id, n.source, n.category, n.source_id, n.content_hash,
               n.published_at, n.title, n.content, n.url, n.extra, n.fetched_at,
               s.summary, s.importance, s.topics, s.sentiment,
               s.model AS summary_model, s.prompt_ver
        FROM news_item n
        LEFT JOIN news_summary s ON s.news_id = n.id;
        """
        for stmt in news_views.split(";"):
            stmt = stmt.strip()
            if not stmt:
                continue
            try:
                sync_session.execute(text(stmt))
                sync_session.commit()
            except Exception as _e:
                sync_session.rollback()
                logger.warning(f"[schema] 新闻资讯视图创建失败: {str(_e)[:120]}")

        try:
            sync_session.execute(text("""
                INSERT INTO dag_config (node_name, deps, label, sort_order)
                VALUES ('news_crawl', '', '📰 资讯采集', 98)
                ON CONFLICT (node_name) DO UPDATE SET deps='', label='📰 资讯采集', sort_order=98
            """))
            sync_session.execute(text("""
                INSERT INTO dag_config (node_name, deps, label, sort_order)
                VALUES ('news_summary', '', '🧠 资讯总结', 99)
                ON CONFLICT (node_name) DO UPDATE SET deps='', label='🧠 资讯总结', sort_order=99
            """))
            # 采集参数：focus_shard=每轮关注的池内股票数（轮转分片，压住东财风控线）；
            # em_min_interval=东财系请求最小间隔秒（实测风控阈值 5/s、200/min）；
            # max_pages=单源单轮翻页上限（防某源分页异常时打爆请求数）。
            sync_session.execute(text("""
                INSERT INTO strategy_config (strategy_name, display_name, enabled, params)
                SELECT 'news_collect', '资讯采集', true,
                       '{"flash_enabled": true, "focus_shard": 20, "em_min_interval": 1.2,
                         "max_pages": 4, "report_enabled": true, "notice_enabled": true,
                         "fetch_article_body": true, "body_max_chars": 6000}'
                WHERE NOT EXISTS (SELECT 1 FROM strategy_config WHERE strategy_name='news_collect')
            """))
            sync_session.execute(text("""
                INSERT INTO strategy_config (strategy_name, display_name, enabled, params)
                SELECT 'news_summary', '资讯总结', true,
                       '{"max_items": 3000, "min_len": 20, "workers": 8}'
                WHERE NOT EXISTS (SELECT 1 FROM strategy_config WHERE strategy_name='news_summary')
            """))
            # 独立定时流程：快讯是全天滚动产出，每 20 分钟一轮增量采集 + 增量总结。
            # 节点幂等（只取未入库/未总结的），故轮次密集也不会重复；机器关机漏轮次
            # 由「无日期窗口 + 补跑窗口 24h」自愈（与雪球情绪打分同构）。
            # 仅缺失时补种，已存在则不动（用户可能在 UI 调过时间/画布位置）
            sync_session.execute(text("""
                INSERT INTO dag_flows (flow_name, description, nodes, edges, cron_expr, status, is_active)
                SELECT '新闻资讯', '资讯采集（快讯增量 + 关注池分片个股新闻/研报/公告）+ LLM 总结',
                       :n, :e, '*/20 * * * *', 'published', false
                WHERE NOT EXISTS (SELECT 1 FROM dag_flows WHERE flow_name='新闻资讯')
            """), {
                'n': '[{"deps": [], "position": {"x": 20, "y": 20}, "node_name": "cron"}, '
                     '{"deps": ["cron"], "position": {"x": 20, "y": 120}, '
                     '"node_name": "news_crawl"}, '
                     '{"deps": ["news_crawl"], "position": {"x": 20, "y": 220}, '
                     '"node_name": "news_summary"}]',
                'e': '[{"source": "cron", "target": "news_crawl"}, '
                     '{"source": "news_crawl", "target": "news_summary"}]',
            })
            sync_session.commit()
        except Exception:
            sync_session.rollback()

        # 每日流程（id=1 已发布）插入节点：挂在 model_signal 之后（叶子，无下游）
        frow = sync_session.execute(text(
            "SELECT nodes, edges FROM dag_flows WHERE id=1 AND status='published'"
        )).fetchone()
        if frow and frow[0]:
            import json as _json
            nodes = _json.loads(frow[0]) if isinstance(frow[0], str) else (frow[0] or [])
            edges = _json.loads(frow[1]) if isinstance(frow[1], str) else (frow[1] or [])
            if not any(n.get('node_name') == 'rolling_retrain' for n in nodes):
                # 画布位置：贴着 model_signal 右侧摆放
                ms = next((n for n in nodes if n.get('node_name') == 'model_signal'), None)
                pos = ({**ms['position'], 'x': ms['position'].get('x', 1400) + 220}
                       if ms and isinstance(ms.get('position'), dict) else {'x': 1620, 'y': 460})
                nodes.append({"deps": ["model_signal"], "position": pos,
                              "node_name": "rolling_retrain"})
                edges.append({"source": "model_signal", "target": "rolling_retrain"})
                sync_session.execute(text(
                    "UPDATE dag_flows SET nodes=:n, edges=:e WHERE id=1"),
                    {"n": _json.dumps(nodes, ensure_ascii=False),
                     "e": _json.dumps(edges, ensure_ascii=False)})
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：一致预期数据链路（PEG 图数据底座，2026-11-26）——report_rc 券商预测明细
    # → income 归母净利绝对值 → consensus_daily 每日一致预期快照（纯库内聚合）。
    # tushare report_rc 盘后约 21:15 更新且按积分档限次（2000 积分 10 次/天），
    # 故 23:30 串行跑：先补近 3 日，再用剩余调用补 2021 起月度抽样；抽齐后
    # consensus_daily 节点自动重算历史快照，见 scripts/pipeline.py 水位线逻辑。
    try:
        sync_session.execute(text("""
            INSERT INTO dag_config (node_name, deps, label, sort_order) VALUES
                ('report_rc', 'cron', '📈 券商盈利预测', 99),
                ('income_daily', 'report_rc', '📊 利润表采集', 100),
                ('consensus_daily', 'income_daily', '🧮 一致预期快照', 101)
            ON CONFLICT (node_name) DO NOTHING
        """))
        sync_session.execute(text("""
            INSERT INTO strategy_config (strategy_name, display_name, enabled, params)
            SELECT 'income_collect', '利润表采集', true, '{"reserve": 500}'
            WHERE NOT EXISTS (SELECT 1 FROM strategy_config WHERE strategy_name='income_collect')
        """))
        sync_session.execute(text("""
            INSERT INTO dag_flows (flow_name, description, nodes, edges, cron_expr, status, is_active)
            SELECT '一致预期', '券商盈利预测明细 → 利润表 → 每日一致预期快照（PEG 数据底座，幂等续跑）',
                   :n, :e, '30 23 * * *', 'published', false
            WHERE NOT EXISTS (SELECT 1 FROM dag_flows WHERE flow_name='一致预期')
        """), {
            'n': '[{"deps": [], "position": {"x": 20, "y": 20}, "node_name": "cron"}, '
                 '{"deps": ["cron"], "position": {"x": 20, "y": 120}, "node_name": "report_rc"}, '
                 '{"deps": ["report_rc"], "position": {"x": 20, "y": 220}, "node_name": "income_daily"}, '
                 '{"deps": ["income_daily"], "position": {"x": 20, "y": 320}, "node_name": "consensus_daily"}]',
            'e': '[{"source": "cron", "target": "report_rc"}, '
                 '{"source": "report_rc", "target": "income_daily"}, '
                 '{"source": "income_daily", "target": "consensus_daily"}]',
        })
        # 已有库：把旧 21:30 的流程挪到 23:30，避开 report_rc 滚动 24h 配额窗口
        sync_session.execute(text("""
            UPDATE dag_flows SET cron_expr='30 23 * * *'
            WHERE flow_name='一致预期' AND cron_expr='30 21 * * *'
        """))
        # report_rc 配额窗口重试流程：2000 积分档 10 次/天的重置时刻未公开，
        # 23:30 主流程若恰落在滚动窗口内会空转。独立轻量流程在 22:30/00:30/
        # 01:30/02:30 再试，命中重置后即用满 10 次；历史抽样齐后节点自动空转。
        sync_session.execute(text("""
            INSERT INTO dag_flows (flow_name, description, nodes, edges, cron_expr, status, is_active)
            SELECT '一致预期回补', 'report_rc 配额窗口重试（22:30/00:30/01:30/02:30），历史抽样齐后自动空转',
                   :n, :e, '30 22,0,1,2 * * *', 'published', false
            WHERE NOT EXISTS (SELECT 1 FROM dag_flows WHERE flow_name='一致预期回补')
        """), {
            'n': '[{"deps": [], "position": {"x": 20, "y": 20}, "node_name": "cron"}, '
                 '{"deps": ["cron"], "position": {"x": 20, "y": 120}, "node_name": "report_rc"}]',
            'e': '[{"source": "cron", "target": "report_rc"}]',
        })
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：entity_stats 表 + dag_config 节点（v2.8 entity_stats 增量）
    try:
        sync_session.execute(text("""
            INSERT INTO entity_stats (entity_type, total_cells, active_count, base_date)
            VALUES
                ('stock',  0, 0, '2000-01-01'),
                ('index',  0, 0, '2000-01-01'),
                ('etf',    0, 0, '2000-01-01'),
                ('global', 0, 0, '2000-01-01')
            ON CONFLICT (entity_type) DO NOTHING
        """))
        sync_session.execute(text("""
            INSERT INTO dag_config (node_name, deps, label, sort_order)
            VALUES ('entity_stats', 'kline', '实体统计', 55)
            ON CONFLICT (node_name) DO NOTHING
        """))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：特征 IC 检验（v3.4）——features 决策列 + dag_config 批量节点
    try:
        sync_session.execute(text("ALTER TABLE factor_ic_stats ADD COLUMN IF NOT EXISTS traffic VARCHAR(8)"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()
    for col, col_type in [
        ('ic_status', "VARCHAR(16) DEFAULT 'candidate'"),  # candidate/included/excluded（用户决策，重算不覆盖）
        ('ic_decided_at', 'TIMESTAMP'),
    ]:
        try:
            sync_session.execute(text(f"ALTER TABLE features ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()

    # 迁移：model_health 绩效指标列（M4，源自纸面组合 EOD 净值序列 performance_report）
    for col, col_type in [
        ('ir', 'DECIMAL(8,4)'),                 # 信息比率（sum 模式，N=238）
        ('alpha_annualized', 'DECIMAL(8,4)'),   # 年化 alpha（对沪深300 日收益回归）
        ('beta', 'DECIMAL(8,4)'),
        ('excess_annualized', 'DECIMAL(8,4)'),  # 超额年化收益
        ('turnover_daily', 'DECIMAL(8,4)'),     # 日均换手率
    ]:
        try:
            sync_session.execute(text(f"ALTER TABLE model_health ADD COLUMN IF NOT EXISTS {col} {col_type}"))
            sync_session.commit()
        except Exception:
            sync_session.rollback()
    try:
        sync_session.execute(text("""
            INSERT INTO dag_config (node_name, deps, label, sort_order)
            VALUES ('factor_ic', 'stats', '因子IC体检', 56)
            ON CONFLICT (node_name) DO NOTHING
        """))
        sync_session.execute(text("""
            INSERT INTO dag_config (node_name, deps, label, sort_order)
            VALUES ('paper_portfolio', 'model_signal', '纸面组合', 57)
            ON CONFLICT (node_name) DO NOTHING
        """))
        sync_session.execute(text("""
            UPDATE features SET ic_status = 'candidate' WHERE ic_status IS NULL
        """))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：function_versions 表（v2.0 重构）
    try:
        sync_session.execute(text("""
            CREATE TABLE IF NOT EXISTS function_versions (
                id            SERIAL PRIMARY KEY,
                function_id   INTEGER NOT NULL REFERENCES functions(id) ON DELETE CASCADE,
                version       INTEGER NOT NULL DEFAULT 1,
                source_code   TEXT NOT NULL,
                parameters    JSONB DEFAULT '[]',
                change_log    TEXT,
                created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：functions 表（v2.0 重构）
    try:
        sync_session.execute(text("""
            CREATE TABLE IF NOT EXISTS functions (
                id              SERIAL PRIMARY KEY,
                name            VARCHAR(64) NOT NULL UNIQUE,
                display_name    VARCHAR(30),
                description     TEXT,
                category        VARCHAR(20) DEFAULT 'other',
                parameters      JSONB NOT NULL DEFAULT '[]',
                source_code     TEXT NOT NULL,
                lookback        INTEGER DEFAULT 5,
                dependencies    JSONB DEFAULT '[]',
                is_builtin      BOOLEAN DEFAULT false,
                status          VARCHAR(16) DEFAULT 'draft',
                version         INTEGER DEFAULT 1,
                avg_runtime_ms  DOUBLE PRECISION,
                created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 预置系统内置函数
    BUILTINS = [
        ('ma', '移动平均', '计算N周期简单移动平均', 'time_series', '[{"name":"field","type":"field","desc":"价格字段"},{"name":"window","type":"numeric","default":5,"desc":"周期"}]',
         'def ma(df, window=5):\n    return df.rolling(window).mean()', 5, True),
        ('ema', '指数移动平均', '计算N周期指数移动平均', 'time_series', '[{"name":"field","type":"field","desc":"价格字段"},{"name":"window","type":"numeric","default":12,"desc":"周期"}]',
         'def ema(df, window=12):\n    return df.ewm(span=window).mean()', 12, True),
        ('rsi', '相对强弱', '计算N周期RSI指标', 'time_series', '[{"name":"field","type":"field","desc":"价格字段"},{"name":"window","type":"numeric","default":14,"desc":"周期"}]',
         'def rsi(df, window=14):\n    d=df.diff();u=d.clip(lower=0);l=-d.clip(upper=0);rs=u.rolling(window).mean()/l.rolling(window).mean();return 100-100/(1+rs)', 14, True),
        ('std', '标准差', '计算N周期标准差', 'statistical', '[{"name":"field","type":"field","desc":"字段"},{"name":"window","type":"numeric","default":20,"desc":"周期"}]',
         'def std(df, window=20):\n    return df.rolling(window).std()', 20, True),
        ('avg', '全市场均值', '全市场某字段均值，默认排除自身', 'cross_sectional',
         '[{"name":"field","type":"series","desc":"数据源字段如stock.close"},{"name":"exclude_self","type":"scalar","default":"True","desc":"是否排除当前行"}]',
         'def avg(df, exclude_self=True):\n    return df.mean()', 1, True),
        ('rank', '排名百分位', '全市场排名，pct=True返回百分位(0~1)', 'cross_sectional',
         '[{"name":"field","type":"series","desc":"数据源字段"},{"name":"pct","type":"scalar","default":"True","desc":"是否返回百分位"},{"name":"exclude_self","type":"scalar","default":"True","desc":"是否排除当前行"}]',
         'def rank(df, pct=True, exclude_self=True):\n    return df.rank(pct=pct)', 1, True),
        ('sum', '全市场求和', '全市场某字段总和,排除自身', 'cross_sectional',
         '[{"name":"field","type":"series","desc":"数据源字段如stock.volume"},{"name":"exclude_self","type":"scalar","default":"True","desc":"是否排除当前行"}]',
         'def sum_func(df, exclude_self=True):\n    return df.sum()', 1, True),
        ('cs_max', '全市场最大值', '全市场当日某字段最大值', 'cross_sectional',
         '[{"name":"field","type":"series","desc":"数据源字段如stock.high"}]',
         'def cs_max(df):\n    return df.max()', 1, True),
        ('cs_min', '全市场最小值', '全市场当日某字段最小值', 'cross_sectional',
         '[{"name":"field","type":"series","desc":"数据源字段如stock.low"}]',
         'def cs_min(df):\n    return df.min()', 1, True),
        ('quantile', '分位数', '全市场某字段的Q分位数值', 'cross_sectional',
         '[{"name":"field","type":"series","desc":"数据源字段如stock.pe"},{"name":"q","type":"scalar","default":"0.8","desc":"分位数(0~1)"}]',
         'def quantile(df, q=0.8):\n    return df.quantile(q)', 1, True),
        ('dif', 'MACD快线', '计算MACD的DIF线（12日EMA - 26日EMA）', 'time_series',
         '[{"name":"field","type":"field","desc":"价格字段"},{"name":"fast","type":"numeric","default":12,"desc":"快线周期"},{"name":"slow","type":"numeric","default":26,"desc":"慢线周期"}]',
         'def dif(df, fast=12, slow=26):\n    return df.ewm(span=fast).mean() - df.ewm(span=slow).mean()', 26, True),
        ('dea', 'MACD信号线', '计算MACD的DEA线（DIF的9日EMA）', 'time_series',
         '[{"name":"field","type":"field","desc":"价格字段"},{"name":"fast","type":"numeric","default":12,"desc":"快线周期"},{"name":"slow","type":"numeric","default":26,"desc":"慢线周期"},{"name":"signal","type":"numeric","default":9,"desc":"信号线周期"}]',
         'def dea(df, fast=12, slow=26, signal=9):\n    d = df.ewm(span=fast).mean() - df.ewm(span=slow).mean()\n    return d.ewm(span=signal).mean()', 35, True),
        ('macd_hist', 'MACD柱', '计算MACD柱状线（DIF - DEA）', 'time_series',
         '[{"name":"field","type":"field","desc":"价格字段"},{"name":"fast","type":"numeric","default":12,"desc":"快线周期"},{"name":"slow","type":"numeric","default":26,"desc":"慢线周期"},{"name":"signal","type":"numeric","default":9,"desc":"信号线周期"}]',
         'def macd_hist(df, fast=12, slow=26, signal=9):\n    d = df.ewm(span=fast).mean() - df.ewm(span=slow).mean()\n    de = d.ewm(span=signal).mean()\n    return d - de', 35, True),
        ('boll_upper', '布林上轨', '计算布林带上轨（MA + K×σ）', 'time_series',
         '[{"name":"field","type":"field","desc":"价格字段"},{"name":"window","type":"numeric","default":20,"desc":"均线周期"},{"name":"k","type":"numeric","default":2,"desc":"标准差倍数"}]',
         'def boll_upper(df, window=20, k=2):\n    return df.rolling(window).mean() + k * df.rolling(window).std()', 20, True),
        ('boll_mid', '布林中轨', '计算布林带中轨（MA）', 'time_series',
         '[{"name":"field","type":"field","desc":"价格字段"},{"name":"window","type":"numeric","default":20,"desc":"均线周期"}]',
         'def boll_mid(df, window=20):\n    return df.rolling(window).mean()', 20, True),
        ('boll_lower', '布林下轨', '计算布林带下轨（MA - K×σ）', 'time_series',
         '[{"name":"field","type":"field","desc":"价格字段"},{"name":"window","type":"numeric","default":20,"desc":"均线周期"},{"name":"k","type":"numeric","default":2,"desc":"标准差倍数"}]',
         'def boll_lower(df, window=20, k=2):\n    return df.rolling(window).mean() - k * df.rolling(window).std()', 20, True),
    ]
    for name, dname, desc, cat, params, code, lookback, builtin in BUILTINS:
        try:
            import json as _j
            sync_session.execute(text(
                "INSERT INTO functions (name,display_name,description,category,parameters,source_code,lookback,is_builtin,status) "
                "VALUES (:n,:d,:desc,:c,:p,:s,:l,:b,'published') ON CONFLICT (name) DO NOTHING"
            ), {"n":name,"d":dname,"desc":desc,"c":cat,"p":_j.dumps(eval(params)),"s":code,"l":lookback,"b":builtin})
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 预置系统特征 — 个股均线（迭代 2.2 优化）
    SYS_FEATURES = [
        # ── 均线 (feature_group: ma) ──
        ('ma_5',   '5日均线',   '个股5日简单移动平均',    'ma(close, 5)',   '["ma","close"]',   'ma', '["均线","趋势"]'),
        ('ma_10',  '10日均线',  '个股10日简单移动平均',   'ma(close, 10)',  '["ma","close"]',   'ma', '["均线","趋势"]'),
        ('ma_20',  '20日均线',  '个股20日简单移动平均',   'ma(close, 20)',  '["ma","close"]',   'ma', '["均线","趋势"]'),
        ('ma_30',  '30日均线',  '个股30日简单移动平均',   'ma(close, 30)',  '["ma","close"]',   'ma', '["均线","趋势"]'),
        ('ma_60',  '60日均线',  '个股60日简单移动平均',   'ma(close, 60)',  '["ma","close"]',   'ma', '["均线","趋势"]'),
        ('ma_90',  '90日均线',  '个股90日简单移动平均',   'ma(close, 90)',  '["ma","close"]',   'ma', '["均线","趋势"]'),
        ('ma_120', '120日均线', '个股120日简单移动平均',  'ma(close, 120)', '["ma","close"]',   'ma', '["均线","趋势"]'),
        ('ma_180', '180日均线', '个股180日简单移动平均',  'ma(close, 180)', '["ma","close"]',   'ma', '["均线","趋势"]'),
        # ── 指数均线 (feature_group: ema) ──
        ('ema_12', '12日EMA',  '个股12日指数移动平均', 'ema(close, 12)', '["ema","close"]', 'ema', '["均线","趋势"]'),
        ('ema_26', '26日EMA',  '个股26日指数移动平均', 'ema(close, 26)', '["ema","close"]', 'ema', '["均线","趋势"]'),
        # ── MACD (feature_group: macd) ──
        ('dif',       'MACD快线',   'MACD快慢线差值',  'dif(close)',      '["dif","close"]',       'macd', '["MACD","动量"]'),
        ('dea',       'MACD信号线', 'DIF的9日EMA',     'dea(close)',      '["dea","close"]',       'macd', '["MACD","动量"]'),
        ('macd_hist', 'MACD柱',     'MACD柱状线',      'macd_hist(close)','["macd_hist","close"]', 'macd', '["MACD","动量"]'),
        # ── RSI ──
        ('rsi_14', '14日RSI', '个股14日相对强弱', 'rsi(close, 14)', '["rsi","close"]', 'oscillator', '["震荡","超买超卖"]'),
        # ── 布林带 (feature_group: boll) ──
        ('boll_upper', '布林上轨', '布林带上轨', 'boll_upper(close)', '["boll_upper","close"]', 'boll', '["布林","波动"]'),
        ('boll_mid',   '布林中轨', '布林带中轨', 'boll_mid(close)',   '["boll_mid","close"]',   'boll', '["布林","波动"]'),
        ('boll_lower', '布林下轨', '布林带下轨', 'boll_lower(close)', '["boll_lower","close"]', 'boll', '["布林","波动"]'),
        # ── ATR ──
        ('atr_14', '14日ATR', '个股14日平均真实波幅', 'atr(close, 14)', '["atr","close"]', 'volatility', '["波动"]'),
        # ── 涨跌幅 ──
        ('pct_1d',  '1日涨跌幅',  '个股1日涨跌幅',  'pct_change(close, 1)',  '["pct_change","close"]', 'momentum', '["动量","涨跌"]'),
        ('pct_5d',  '5日涨跌幅',  '个股5日涨跌幅',  'pct_change(close, 5)',  '["pct_change","close"]', 'momentum', '["动量","涨跌"]'),
        ('pct_20d', '20日涨跌幅', '个股20日涨跌幅', 'pct_change(close, 20)', '["pct_change","close"]', 'momentum', '["动量","涨跌"]'),
        # ── 乖离率 ──
        ('bias_5',  '5日乖离率',  '收盘价相对5日均线偏离度',  '(close - ma(close,5)) / ma(close,5)',  '["ma","close"]', 'bias', '["乖离","动量"]'),
        ('bias_20', '20日乖离率', '收盘价相对20日均线偏离度', '(close - ma(close,20)) / ma(close,20)', '["ma","close"]', 'bias', '["乖离","动量"]'),
    ]
    for fn, dn, desc, formula, deps, fg, tags in SYS_FEATURES:
        try:
            sync_session.execute(text(
                "INSERT INTO features (feature_name, display_name, target_entity, description, formula, depends_on, feature_group, tags, status) "
                "VALUES (:fn, :dn, 'stock', :desc, :formula, :deps, :fg, :tags, 'enabled') "
                "ON CONFLICT (feature_name) DO NOTHING"
            ), {"fn": fn, "dn": dn, "desc": desc, "formula": formula, "deps": deps, "fg": fg, "tags": tags})
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 迁移：features 表新增 feature_group / tags 列（v2.4）
    for col, col_type in [('feature_group', 'VARCHAR(64)'), ('tags', 'JSONB DEFAULT \'[]\'')]:
        try:
            sync_session.execute(text(f"ALTER TABLE features ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()

    # 迁移：abnormal_missing_cells 列（v2.5）
    try:
        sync_session.execute(text("ALTER TABLE features ADD COLUMN IF NOT EXISTS abnormal_missing_cells BIGINT DEFAULT 0"))
    except Exception:
        sync_session.rollback()

    # 迁移：features 表新增 actual_row_count 列（v2.8 — 数据预览优化）
    try:
        sync_session.execute(text("ALTER TABLE features ADD COLUMN IF NOT EXISTS actual_row_count BIGINT DEFAULT 0"))
    except Exception:
        sync_session.rollback()

    # 迁移：model_health 记 IC（v3.6——ACTIVE 模型滚动 RankIC 衰减监控）
    for col, col_type in [
        ('rank_ic', 'DECIMAL(8,4)'),
        ('rank_icir', 'DECIMAL(8,4)'),
    ]:
        try:
            sync_session.execute(text(f"ALTER TABLE model_health ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()

    # 迁移：stock_fundamentals_history 补 daily_basic 因子列（v3.7——历史表加列，回填补数任务填充）
    for col, col_type in [
        ('turnover_rate', 'NUMERIC(10,4)'),
        ('volume_ratio', 'NUMERIC(10,4)'),
        ('circ_mv', 'BIGINT'),
        ('total_mv', 'BIGINT'),
        ('dv_ratio', 'NUMERIC(10,4)'),
        ('dv_ttm', 'NUMERIC(10,4)'),
        ('ps_ttm', 'NUMERIC(10,2)'),
    ]:
        try:
            sync_session.execute(text(f"ALTER TABLE stock_fundamentals_history ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()
    try:
        sync_session.execute(text("CREATE INDEX IF NOT EXISTS idx_fh_date ON stock_fundamentals_history (report_date)"))
    except Exception:
        sync_session.rollback()

    # 迁移：model_versions 新增策略优化字段（v2.7）
    for col, col_type in [
        ('train_params', 'JSONB'),
        ('trading_rules', 'JSONB'),
        ('strategy_scan_results', 'JSONB'),
        ('test_performance', 'JSONB'),
        ('perm_test', 'JSONB'),  # 置换检验留档（v3.5：real vs 打乱分布 vs random）
        ('role', "VARCHAR(16) NOT NULL DEFAULT 'primary'"),  # primary / candidate（备模型）
    ]:
        try:
            sync_session.execute(text(f"ALTER TABLE model_versions ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()


    try:
        sync_session.execute(text("DELETE FROM dag_config WHERE node_name IN ('indicator_incr','indicator_full')"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 回填已有系统特征的 feature_group / tags
    import json as _j
    BACKFILL_FG = {
        'ma_5':'ma','ma_10':'ma','ma_20':'ma','ma_30':'ma','ma_60':'ma','ma_90':'ma','ma_120':'ma','ma_180':'ma',
        'ema_12':'ema','ema_26':'ema',
        'dif':'macd','dea':'macd','macd_hist':'macd',
        'rsi_14':'oscillator',
        'boll_upper':'boll','boll_mid':'boll','boll_lower':'boll',
        'atr_14':'volatility',
        'pct_1d':'momentum','pct_5d':'momentum','pct_20d':'momentum',
        'bias_5':'bias','bias_20':'bias',
    }
    BACKFILL_TAGS = {
        'ma':['均线','趋势'], 'ema':['均线','趋势'], 'macd':['MACD','动量'],
        'oscillator':['震荡','超买超卖'], 'boll':['布林','波动'], 'volatility':['波动'],
        'momentum':['动量','涨跌'], 'bias':['乖离','动量'],
    }
    for fn, fg in BACKFILL_FG.items():
        tags = BACKFILL_TAGS.get(fg, [])
        try:
            sync_session.execute(text(
                "UPDATE features SET feature_group=:fg, tags=:tags WHERE feature_name=:fn AND feature_group IS NULL"
            ), {"fn": fn, "fg": fg, "tags": _j.dumps(tags)})
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 迁移：daily_quote / index_daily_quote 新增 is_suspended 列
    for table_name in ['daily_quote', 'index_daily_quote']:
        try:
            sync_session.execute(text(f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS is_suspended BOOLEAN DEFAULT false"))
        except Exception:
            sync_session.rollback()

    # 迁移：stock_master PK 改为复合主键 (stock_code, stock_type)
    try:
        # 检查当前 PK 是否只有 stock_code（旧方案）
        has_old_pk = sync_session.execute(text("""
            SELECT COUNT(*) FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name
            WHERE tc.table_name='stock_master' AND tc.constraint_type='PRIMARY KEY'
            AND kcu.column_name='stock_code'
            AND NOT EXISTS (
                SELECT 1 FROM information_schema.key_column_usage k2
                WHERE k2.constraint_name=tc.constraint_name AND k2.column_name='stock_type'
            )
        """)).scalar()
        if has_old_pk and has_old_pk > 0:
            sync_session.execute(text("ALTER TABLE stock_master DROP CONSTRAINT stock_master_pkey"))
            sync_session.execute(text("UPDATE stock_master SET stock_type='stock' WHERE stock_type='' OR stock_type IS NULL"))
            sync_session.execute(text("ALTER TABLE stock_master ADD PRIMARY KEY (stock_code, stock_type)"))
    except Exception:
        sync_session.rollback()
    sync_session.commit()

    # 迁移：stock_master 扩展字段（tushare 适配器 v3.1.2）
    for col, col_type in [("delist_date", "DATE"), ("is_hs", "VARCHAR(1)"),
                          ("act_name", "VARCHAR(100)"), ("area", "VARCHAR(20)"),
                          ("reg_capital", "NUMERIC"), ("employees", "INTEGER"),
                          ("main_business", "VARCHAR(200)"),
                          ("industry", "VARCHAR(50)"),
                          # 申万行业层级（v3.2.1，tushare index_member_all）
                          ("industry_l1", "VARCHAR(50)"), ("industry_l2", "VARCHAR(50)")]:
        try:
            sync_session.execute(text(f"ALTER TABLE stock_master ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 迁移：stock_fundamentals → 双主键 + 扩展字段（v3.2 重构）
    # 先加列
    for col, col_type in [("ps", "NUMERIC(10,2)"),
                          ("ps_ttm", "NUMERIC(10,2)"), ("dv_ratio", "NUMERIC(10,4)"),
                          ("dv_ttm", "NUMERIC(10,4)"), ("turnover_rate", "NUMERIC(10,4)"),
                          ("volume_ratio", "NUMERIC(10,4)"), ("free_share", "BIGINT"),
                          ("circ_mv", "BIGINT"), ("pe", "NUMERIC(10,2)"),
                          ("limit_status", "INTEGER")]:
        try:
            sync_session.execute(text(f"ALTER TABLE stock_fundamentals ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 迁移：stock_fundamentals 扩展字段（daily_basic v3.2）
    for col, col_type in [("ps_ttm", "NUMERIC(10,2)"), ("dv_ttm", "NUMERIC(10,2)"),
                          ("float_share", "BIGINT"), ("circ_mv", "BIGINT")]:
        try:
            sync_session.execute(text(f"ALTER TABLE stock_fundamentals ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 交易日历：如果为空则从 baostock 同步真实日历（含法定节假日）
    cnt = sync_session.execute(text("SELECT COUNT(*) FROM trade_calendar")).scalar() or 0
    if cnt == 0:
        try:
            from crawler.trade_calendar import sync_from_baostock
            sync_from_baostock(sync_session, start_year=2020, end_year=2030)
            sync_session.commit()
        except Exception as e:
            sync_session.rollback()
            import logging
            logging.getLogger("loguru").warning(f"[init_db] 交易日历同步失败（降级为空日历）: {e}")
    else:
        sync_session.commit()

    # 迁移：signal_history 补 status 列（v3.3 信号了结状态，此前缺失导致 /signal/stats 500）
    try:
        sync_session.execute(text("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS status VARCHAR(10) DEFAULT NULL"))
        sync_session.execute(text("CREATE INDEX IF NOT EXISTS idx_sh_status ON signal_history (status, signal_date)"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：model_versions 补 feature_list / stage 列（策略扫描/归因/质量看板依赖）
    for col, col_type in [("feature_list", "JSONB"), ("stage", "VARCHAR(20) DEFAULT 'pending'")]:
        try:
            sync_session.execute(text(f"ALTER TABLE model_versions ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        except Exception:
            sync_session.rollback()
    sync_session.commit()

    # 迁移：dag_flows 补 last_run_at 列（cron 幂等触发）
    try:
        sync_session.execute(text("ALTER TABLE dag_flows ADD COLUMN IF NOT EXISTS last_run_at TIMESTAMP"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：stock_fundamentals 对齐新 schema（旧库为单列 PK + 无 trade_date）
    # 1) 补 trade_date 列并回填旧数据
    try:
        sync_session.execute(text("ALTER TABLE stock_fundamentals ADD COLUMN IF NOT EXISTS trade_date DATE"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()
    try:
        sync_session.execute(text(
            "UPDATE stock_fundamentals SET trade_date = COALESCE(trade_date, updated_at::date, CURRENT_DATE) WHERE trade_date IS NULL"
        ))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：删除 stock_fundamentals 冗余列（stock_name/industry 权威在 stock_master；trade_date_v2 已被 trade_date 取代）
    try:
        for col in ("stock_name", "industry", "trade_date_v2"):
            sync_session.execute(text(f"ALTER TABLE stock_fundamentals DROP COLUMN IF EXISTS {col}"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()
    # 2) 主键 = 单列 stock_code（快照模型，每股票一条最新）
    #    若现存双列主键（v3.2 曾升级为 code+trade_date 累积了多交易日历史行）
    #    → 清理重复（保留每股票最新 trade_date）→ DROP 双列 PK → ADD 单列 PK
    try:
        pk_name = sync_session.execute(text(
            "SELECT conname FROM pg_constraint WHERE conrelid='stock_fundamentals'::regclass AND contype='p'"
        )).scalar()
        pk_cols = sync_session.execute(text(
            "SELECT array_agg(a.attname ORDER BY array_position(c.conkey, a.attnum)) "
            "FROM pg_constraint c JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum = ANY(c.conkey) "
            "WHERE c.conrelid='stock_fundamentals'::regclass AND c.contype='p' GROUP BY c.conname"
        )).scalar()
        if pk_name and pk_cols and pk_cols == ['stock_code', 'trade_date']:
            # 清理历史累积：每股票只保留最新 trade_date 一行
            sync_session.execute(text("""
                DELETE FROM stock_fundamentals WHERE (stock_code, trade_date) IN (
                    SELECT stock_code, trade_date FROM (
                        SELECT stock_code, trade_date,
                               ROW_NUMBER() OVER (PARTITION BY stock_code ORDER BY trade_date DESC) AS rn
                        FROM stock_fundamentals
                    ) t WHERE rn > 1
                )
            """))
            sync_session.execute(text(f"ALTER TABLE stock_fundamentals DROP CONSTRAINT {pk_name}"))
            sync_session.execute(text("ALTER TABLE stock_fundamentals ADD PRIMARY KEY (stock_code)"))
            sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：Agent 会话增强（会话级模型 / 上下文 memo / 置顶）+ 反馈表
    try:
        for col, col_type in [
            ("model", "VARCHAR(64)"),
            ("memo", "TEXT"),
            ("memo_until", "BIGINT DEFAULT 0"),
            ("pinned", "BOOLEAN DEFAULT false"),
        ]:
            sync_session.execute(text(
                f"ALTER TABLE agent_sessions ADD COLUMN IF NOT EXISTS {col} {col_type}"))
        sync_session.execute(text(
            "CREATE INDEX IF NOT EXISTS idx_agent_sess_pinned ON agent_sessions (pinned DESC, updated_at DESC)"))
        sync_session.execute(text("""
            CREATE TABLE IF NOT EXISTS agent_feedback (
                id           BIGSERIAL PRIMARY KEY,
                session_id   INT NOT NULL REFERENCES agent_sessions(id) ON DELETE CASCADE,
                message_id   BIGINT,
                rating       SMALLINT NOT NULL,
                comment      TEXT DEFAULT '',
                question     TEXT DEFAULT '',
                created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""))
        sync_session.execute(text(
            "CREATE INDEX IF NOT EXISTS idx_agent_feedback_created ON agent_feedback (created_at DESC)"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # 迁移：risk_alerts 补 trigger_price（信号结果追踪；老提醒由 evaluator 从 body 解析兜底）
    try:
        sync_session.execute(text(
            "ALTER TABLE risk_alerts ADD COLUMN IF NOT EXISTS trigger_price NUMERIC(12,3)"))
        sync_session.commit()
    except Exception:
        sync_session.rollback()

    # Agent 原始 SQL 最小权限角色（共享表只读；个人/身份表无权限）
    _ensure_readonly_role(sync_session)
