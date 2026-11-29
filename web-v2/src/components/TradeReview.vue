<template>
<component :is="page ? 'div' : NModal" v-bind="shellProps">
  <n-card class="tr-card" :class="{ 'tr-card-page': page }" :bordered="false">
    <template #header>
      <div class="tr-head">
        <div class="tr-title">
          <n-button v-if="page" size="tiny" quaternary @click="emit('back')" style="margin-right:2px">← 返回</n-button>
          <b v-else><AppIcon name="activity" :size="15" />  交易复盘</b>
          <span v-if="review" class="tr-sub">
            {{ review.period.start }} ~ {{ review.period.end }} · {{ review.period.trades }} 笔 / {{ review.period.active_days }} 个交易日
          </span>
        </div>
        <div class="tr-actions">
          <n-button-group size="tiny">
            <n-button v-for="p in periods" :key="p.v" size="tiny" :type="period===p.v?'primary':'default'" @click="setPeriod(p.v)">{{ p.label }}</n-button>
          </n-button-group>
          <n-button v-perm="'portfolio.trades.import'" size="tiny" @click="showImport=true"><AppIcon name="upload" :size="12" />  导入交割单</n-button>
          <n-button size="tiny" quaternary :loading="loading" @click="refreshAll" title="强制重新计算"><AppIcon name="refresh" :size="12" /></n-button>
          <n-button v-if="!page" size="tiny" quaternary @click="show=false">关闭</n-button>
        </div>
      </div>
    </template>

    <n-spin v-if="loading && !review" style="padding:60px" />
    <div v-else-if="error" class="tr-error">
      {{ error }} <n-button size="tiny" @click="loadReview">重试</n-button>
    </div>

    <template v-else-if="review">
      <!-- 顶部结论条 -->
      <StatStrip :items="headline" />

      <div v-if="review.warnings?.length" class="tr-warn">
        <span v-for="w in review.warnings" :key="w">· {{ w }}</span>
      </div>

      <n-tabs v-model:value="tab" type="line" size="small" class="tr-tabs" @update:value="onTab">
        <!-- ── 复盘 ── -->
        <n-tab-pane name="review" :tab="isNarrow ? '复盘' : '复盘结论'">
          <div class="tr-grid">
            <div class="tr-col">
              <!-- 纪律分 -->
              <div class="tr-panel tr-score-panel">
                <div class="tr-score-main">
                  <div class="tr-score-num" :style="{color: scoreColor}">{{ review.summary.discipline_score }}</div>
                  <div class="tr-score-meta">
                    <span class="tr-grade" :style="{background: scoreColor}">{{ review.summary.discipline_grade }}</span>
                    <span>{{ review.summary.discipline_label }}</span>
                    <span class="tr-muted">纪律分 0-100</span>
                  </div>
                </div>
                <div class="tr-score-parts">
                  <div v-for="p in review.score.parts" :key="p.key" class="tr-part">
                    <span class="tr-part-name">{{ p.key }}</span>
                    <div class="tr-part-bar"><i :style="{width: (p.penalty/p.max*100)+'%', background: p.penalty/p.max>0.6?'var(--c-error)':p.penalty/p.max>0.3?'var(--c-warning)':'var(--c-down)'}"></i></div>
                    <span class="tr-part-val">-{{ p.penalty }}/{{ p.max }}</span>
                  </div>
                </div>
                <div class="tr-score-note">{{ review.score.summary }}</div>
              </div>

              <!-- 结论 -->
              <div class="tr-panel">
                <div class="tr-panel-title">核心结论 <span class="tr-muted">按严重程度排序</span></div>
                <div v-for="f in review.findings" :key="f.key" class="tr-finding" :class="'lv-'+f.level">
                  <div class="tr-finding-head">
                    <span class="tr-lv">{{ levelLabel[f.level] }}</span>
                    <b>{{ f.title }}</b>
                    <n-button v-if="f.stock_code" size="tiny" quaternary type="primary"
                      style="margin-left:auto" @click="filterByStockCode(f.stock_code)">看明细</n-button>
                  </div>
                  <div class="tr-finding-ev">{{ f.evidence }}</div>
                  <div class="tr-finding-advice"><span>怎么改</span>{{ f.advice }}</div>
                </div>
              </div>
            </div>

            <div class="tr-col">
              <!-- 资金曲线 -->
              <div class="tr-panel">
                <div class="tr-panel-title">
                  资金曲线
                  <span class="tr-muted">已剔除入金/出金 · 基准 {{ review.summary.benchmark_name || '—' }}</span>
                </div>
                <div ref="chartEl" class="tr-chart"></div>
                <div class="tr-chart-note">
                  净值 {{ pct(review.summary.return_pct) }}（期初 {{ money(review.summary.adjusted_start) }} → 期末 {{ money(review.summary.adjusted_end) }}）
                  · 账户表面 {{ pct((review.summary.account_change||0) / (review.summary.equity_start||1)) }}
                  · 净入金 {{ money(review.summary.net_deposit) }}
                </div>
              </div>

              <!-- 月度 -->
              <div class="tr-panel">
                <div class="tr-panel-title">月度表现 <span class="tr-muted">剔除入金后的净值</span></div>
                <n-data-table :columns="monthCols" :data="monthlyWithTotal" size="small" :bordered="false" :max-height="240"
                  :row-props="r => r._total ? { class: 'tr-total-row' } : {}" />
              </div>
            </div>
          </div>

          <!-- 行为画像 -->
          <div class="tr-panel" style="margin-top:10px">
            <div class="tr-panel-title">行为画像 <span class="tr-muted">这些数字比收益率更能解释为什么亏</span></div>
            <div class="tr-metrics">
              <div v-for="g in metricGroups" :key="g.title" class="tr-metric-group">
                <div class="tr-metric-title">{{ g.title }}</div>
                <div v-for="it in g.items" :key="it.label" class="tr-metric-row">
                  <span class="tr-metric-label">{{ it.label }}</span>
                  <b :style="{color: it.color || 'var(--c-text)'}">{{ it.value }}</b>
                </div>
              </div>
            </div>
          </div>
        </n-tab-pane>

        <!-- ── 交割单明细 ── -->
        <n-tab-pane name="trades" :tab="isNarrow ? '明细' : '交割单明细'">
          <div class="tr-filter">
            <n-date-picker v-model:formatted-value="tFilters.range" type="daterange" value-format="yyyy-MM-dd" size="tiny" clearable style="width:230px" />
            <n-input v-model:value="tFilters.code" size="tiny" placeholder="代码 / 名称" clearable style="width:140px" />
            <n-select v-model:value="tFilters.side" size="tiny" :options="sideOptions" style="width:100px" />
            <n-button size="tiny" type="primary" @click="()=>{tPage=1;loadTrades()}">查询</n-button>
            <n-button size="tiny" quaternary @click="resetTradeFilters">重置</n-button>
            <n-button size="tiny" quaternary :loading="exporting" @click="exportTradesCsv"><AppIcon name="download" :size="12" /> 导出CSV</n-button>
            <span class="tr-muted" style="margin-left:auto">
              买入 {{ tradeSummary.count ? money(tradeSummary.buy_amount) : '—' }} / 卖出 {{ tradeSummary.count ? money(tradeSummary.sell_amount) : '—' }} / 费用 {{ money(tradeSummary.fee_total) }}
            </span>
          </div>
          <n-data-table :columns="tradeCols" :data="tradeRows" size="small" :bordered="false"
            :loading="tLoading" :max-height="calcTableH" :row-key="r=>r.id" scroll-x="960" />
          <ListPagination :total="tradeTotal" :page="tPage" :page-size="tPageSize" @change="p=>{tPage=p;loadTrades()}" />
        </n-tab-pane>

        <!-- ── 个股汇总 ── -->
        <n-tab-pane name="stocks" :tab="isNarrow ? '个股' : '个股盈亏'">
          <div class="tr-muted" style="margin-bottom:6px">按已实现盈亏从差到好排序；点击一行查看该股明细。</div>
          <n-data-table :columns="stockCols" :data="review.stocks" size="small" :bordered="false"
            :max-height="calcTableH" scroll-x="820" :row-props="stockRowProps" />
        </n-tab-pane>

        <!-- ── 执行质量 ── -->
        <n-tab-pane name="execution" :tab="isNarrow ? '执行' : '执行质量'">
          <div v-if="execLoading" class="tr-muted">加载中…</div>
          <template v-else-if="execution">
            <div class="tr-muted" style="margin-bottom:8px">近 {{ execDays }} 天 · 卖出价 vs 之后价格；提醒执行率与滑点</div>
            <div class="tr-exec-sum">
              <div v-for="x in execSummary" :key="x.label" class="tr-exec-card">
                <span>{{ x.label }}</span>
                <b :style="{ color: x.color || 'var(--c-text)' }">{{ x.value }}</b>
                <i>{{ x.sub }}</i>
              </div>
            </div>
            <div v-if="emotionsLabeled?.length" class="tr-emotions">
              <span class="tr-muted" style="margin-left:0">手工情绪：</span>
              <span v-for="e in emotionsLabeled" :key="e.emotion + e.side"
                class="tr-emotion-chip" :class="['报复','追涨','恐惧'].includes(e.emotion) ? 'em-bad' : ''">
                {{ e.emotion }} {{ e.count }} 笔（{{ e.side === 'buy' ? '买' : '卖' }}）
              </span>
            </div>
            <div class="tr-panel-title">卖出执行 <span class="tr-muted">正值=卖在之后更高位；负值=卖飞</span></div>
            <n-data-table :columns="execSellCols" :data="execution.sells" size="small"
              :bordered="false" :max-height="320" scroll-x="1140" />
            <div class="tr-panel-title" style="margin-top:12px">提醒执行 <span class="tr-muted">系统提醒后是否卖出；滑点=卖价/提醒价-1</span></div>
            <n-data-table :columns="execAlertCols" :data="execution.alerts" size="small"
              :bordered="false" :max-height="320" scroll-x="980" />
          </template>
          <div v-else class="tr-muted">暂无执行数据。</div>
        </n-tab-pane>

        <!-- ── 纪律 ── -->
        <n-tab-pane name="rules" :tab="isNarrow ? '纪律' : '纪律规则'">
          <div class="tr-grid">
            <div class="tr-col">
              <div class="tr-panel" :class="gate && !gate.allow_new_buy ? 'tr-gate-bad' : ''">
                <div class="tr-panel-title">
                  今日闸门
                  <span class="tr-muted">{{ gate?.date || '' }}</span>
                  <span v-if="gate && gate.is_trade_day === false" class="tr-holiday-chip">非交易日</span>
                </div>
                <div v-if="!gate" class="tr-muted">加载中…</div>
                <template v-else>
                  <div class="tr-gate-sum" :style="{color: gate.violations?.length ? 'var(--c-warning)' : 'var(--c-down)'}">
                    {{ gate.summary }}
                  </div>
                  <div v-if="gate.violations?.length" class="tr-gate-list">
                    <div v-for="v in gate.violations" :key="v.rule+v.message" class="tr-gate-item" :class="'lv-'+v.level">
                      <span class="tr-lv">{{ v.level==='critical'?'禁止':'注意' }}</span>{{ v.message }}
                    </div>
                  </div>
                  <div v-else class="tr-muted">没有触发纪律越界。保持。</div>
                  <div class="tr-gate-foot">
                    连续亏损 {{ gate.consecutive_loss_days }} 天 · 今日 {{ gate.today_buys }} 买 / {{ gate.today_sells }} 卖
                    · {{ gate.allow_new_buy ? '允许开新仓' : '禁止开新仓' }}
                  </div>
                </template>
              </div>

              <div class="tr-panel">
                <div class="tr-panel-title">规则阈值 <span class="tr-muted">保存后立即用于今日闸门</span></div>
                <div v-for="r in review.rules" :key="r.key" class="tr-rule-row">
                  <div class="tr-rule-main">
                    <div class="tr-rule-name">{{ r.name }}</div>
                    <div class="tr-rule-hint">{{ r.hint }}</div>
                  </div>
                  <div class="tr-rule-cur">
                    当前 <b :style="{color: r.status==='pass'?'var(--c-down)':'var(--c-error)'}">{{ r.display }}</b>
                    <span class="tr-rule-state" :style="{color: r.status==='pass'?'var(--c-down)':'var(--c-error)'}">{{ r.status==='pass'?'达标':'越界' }}</span>
                  </div>
                  <div class="tr-rule-input">
                    <n-input-number v-if="ruleEdits[r.key] !== undefined" v-model:value="ruleEdits[r.key]"
                      size="tiny" :step="inputStep(r.key)" :precision="inputPrecision(r.key)" style="width:92px" />
                  </div>
                </div>
                <div class="tr-rule-actions">
                  <n-button size="tiny" type="primary" :loading="savingRules" @click="saveRules">保存阈值</n-button>
                </div>
              </div>
            </div>

            <div class="tr-col">
              <div class="tr-panel">
                <div class="tr-panel-title">导入记录 <span class="tr-muted">撤销会删除该批次成交，需重新同步持仓</span></div>
                <n-data-table :columns="batchCols" :data="batches" size="small" :bordered="false" :max-height="300" />
              </div>
              <div class="tr-panel">
                <div class="tr-panel-title">口径说明</div>
                <div v-for="n in review.notes" :key="n" class="tr-note-line">· {{ n }}</div>
              </div>
            </div>
          </div>
        </n-tab-pane>
      </n-tabs>
    </template>

    <TradeImport v-model:show="showImport" @imported="onImported" />
  </n-card>
</component>
</template>

<script setup>
import AppIcon from './AppIcon.vue'
import StatStrip from './StatStrip.vue'
import ListPagination from './ListPagination.vue'
import TradeImport from './TradeImport.vue'
import { ref, reactive, computed, watch, nextTick, onMounted, onUnmounted, h } from 'vue'
import { NModal, NCard, NButton, NButtonGroup, NTabs, NTabPane, NDataTable, NDatePicker,
  NInput, NSelect, NInputNumber, NSpin, NTag, NPopconfirm, useMessage } from 'naive-ui'
import * as echarts from 'echarts'
import axios from 'axios'
import { fmtMoney } from '../utils/ui'
import { useViewport } from '../utils/viewport'

const props = defineProps({
  show: { type: Boolean, default: false },
  page: { type: Boolean, default: false },   // true=二级页面，false=弹窗
  initialTab: { type: String, default: 'review' },
})
const emit = defineEmits(['update:show', 'changed', 'back'])
const show = computed({ get: () => props.show, set: v => emit('update:show', v) })
// 同一个卡片内容，page 模式用普通 div 包裹（整页滚动），否则用 NModal
const shellProps = computed(() => props.page
  ? { class: 'tr-page' }
  : { show: show.value, maskClosable: false, 'onUpdate:show': v => { show.value = v } })
const message = useMessage()
const API = window.location.origin
const { isNarrow } = useViewport()

const periods = [
  { v:'30', label:'近30天' }, { v:'90', label:'近90天' },
  { v:'365', label:'近1年' }, { v:'all', label:'全部' },
]
const period = ref('all')
const loading = ref(false), error = ref('')
const review = ref(null)
const tab = ref('review')
const showImport = ref(false)
const execution = ref(null)
const execLoading = ref(false)
const execDays = computed(() => period.value === 'all' ? 180 :
  Math.min(180, parseInt(period.value) || 30))
// 执行 tab 的方向色：主题里 --c-info 与 --c-error 是同一个品牌红（theme.js），
// 旧写法「正 info / 负 error」正负同色、视觉无对比；与页面其余部分的
// tone() 一致，改用 --c-up（红=涨/卖出占优）/ --c-down（绿=跌/卖飞）方向色。
const execTone = v => v == null ? 'var(--c-text)' : v >= 0 ? 'var(--c-up)' : 'var(--c-down)'
// 「未标注」不是情绪：过滤掉；全是未标注时整块隐藏
const emotionsLabeled = computed(() =>
  (execution.value?.emotions || []).filter(e => e.emotion !== '未标注'))
const execSummary = computed(() => {
  const s = execution.value?.sell_summary || {}
  const a = execution.value?.alert_summary || {}
  return [
    { label: '卖出笔数', value: s.count || 0,
      sub: `好 ${s.good || 0} / 卖飞 ${s.poor || 0}` + (s.shown < s.count ? ` · 表格最近 ${s.shown} 笔` : '') },
    { label: '平均 vs 30分钟', value: pct(s.avg_vs_30m), color: execTone(s.avg_vs_30m), sub: '正=卖在更高位' },
    { label: '平均 vs 收盘', value: pct(s.avg_vs_close), color: execTone(s.avg_vs_close), sub: '正=卖在收盘上方' },
    { label: '提醒执行率', value: a.execution_rate == null ? '—' : (a.execution_rate * 100).toFixed(0) + '%', sub: `${a.executed || 0}/${a.count || 0}` },
    { label: '平均滑点', value: pct(a.avg_slippage), color: execTone(a.avg_slippage), sub: '正=卖得比提醒价高' },
    { label: '未执行', value: a.missed || 0, sub: `平均变动 ${pct(a.avg_missed_move)}` },
  ]
})
const GRADE = {
  good: { label: '好', color: 'var(--c-up)' },
  neutral: { label: '中', color: 'var(--c-text-dim)' },
  poor: { label: '卖飞', color: 'var(--c-down)' },
  no_data: { label: '—', color: 'var(--c-text-faint)' },
}
const execSellCols = [
  { title: '日期', key: 'trade_date', width: 96 },
  { title: '时间', key: 'trade_time', width: 70 },
  { title: '股票', width: 132, render: r => `${r.stock_name} ${r.stock_code}` },
  { title: '数量', key: 'quantity', width: 66, align: 'right', render(r){ return r.quantity ? Number(r.quantity).toLocaleString() : '—' } },
  { title: '卖价', key: 'price', width: 72, align: 'right' },
  { title: '金额', key: 'amount', width: 92, align: 'right', render(r){ return r.amount ? moneyExact(r.amount) : '—' } },
  { title: 'VWAP', key: 'vwap', width: 72, align: 'right' },
  { title: '30m后', key: 'p30', width: 72, align: 'right' },
  { title: '60m后', key: 'p60', width: 72, align: 'right' },
  { title: '收盘', key: 'close', width: 72, align: 'right' },
  { title: 'vs 30m', key: 'vs_30m', width: 80, align: 'right',
    render: r => h('span', { style: { color: execTone(r.vs_30m) } }, pct(r.vs_30m)) },
  { title: '评级', key: 'grade', width: 62,
    render: r => { const g = GRADE[r.grade] || GRADE.no_data; return h('span', { style: { color: g.color } }, g.label) } },
]
const execAlertCols = [
  { title: '日期', key: 'trade_date', width: 96 },
  { title: '时间', key: 'alert_time', width: 70 },
  { title: '股票', width: 132, render: r => `${r.stock_name} ${r.stock_code}` },
  { title: '类型', key: 'kind_label', width: 110 },
  { title: '提醒价', key: 'alert_price', width: 75, align: 'right' },
  { title: '执行', key: 'executed', width: 56, render: r => r.executed ? '已卖' : '未卖' },
  { title: '卖价', key: 'sell_price', width: 72, align: 'right' },
  { title: '滑点', key: 'slippage_pct', width: 76, align: 'right',
    render: r => r.slippage_pct == null ? '—' : h('span', { style: { color: execTone(r.slippage_pct) } }, pct(r.slippage_pct)) },
  { title: '收盘', key: 'close', width: 72, align: 'right' },
  { title: '未卖变动', key: 'missed_move_pct', width: 86, align: 'right',
    // 未卖后收盘相对提醒价的变动方向：正=涨过提醒价（红），负=继续跌没卖多亏（绿）
    render: r => r.missed_move_pct == null ? '—' : h('span', { style: { color: execTone(r.missed_move_pct) } }, pct(r.missed_move_pct)) },
]

const levelLabel = { critical:'严重', warn:'注意', ok:'优势', info:'信息' }

// ── 格式化 ──
const money = v => v == null ? '—' : (v < 0 ? '-¥' : '¥') + fmtMoney(Math.abs(Number(v)))
const moneyExact = v => v == null ? '—' : (v < 0 ? '-¥' : '¥') + Number(Math.abs(v)).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
const pct = (v, d = 1) => v == null ? '—' : (v > 0 ? '+' : '') + (Number(v) * 100).toFixed(d) + '%'
const tone = v => v == null ? 'var(--c-text)' : v >= 0 ? 'var(--c-up)' : 'var(--c-down)'
const scoreColor = computed(() => {
  const s = review.value?.summary?.discipline_score ?? 100
  return s < 35 ? 'var(--c-error)' : s < 50 ? 'var(--c-warning)' : 'var(--c-down)'
})

const _pad = n => String(n).padStart(2, '0')
// 日期一律北京时间：把「现在」平移成北京墙上时间，再用本地字段读取（约定见 AGENTS 前端规约）
function beijingNow(){ const off = new Date().getTimezoneOffset(); return new Date(Date.now() + (480 + off) * 60000) }
function dateStr(d){ return `${d.getFullYear()}-${_pad(d.getMonth()+1)}-${_pad(d.getDate())}` }
function periodRange(){
  if (period.value === 'all') return { start:null, end:null }
  const n = parseInt(period.value)
  const end = beijingNow()
  const start = new Date(end.getTime() - n * 86400000)
  return { start: dateStr(start), end: dateStr(end) }
}

// 期间缓存：每次切期间后端要全量重算 0.7~1.5s；按 period 键缓存响应，
// 导入/撤销批次/保存阈值时失效，头部刷新按钮强制重算
const reviewCache = new Map()
function invalidateReviewCache(){ reviewCache.clear() }
async function loadReview(force = false){
  const cached = !force && reviewCache.get(period.value)
  if (cached) {
    review.value = cached
    syncRuleEdits()
    await nextTick()
    renderChart()
    return
  }
  loading.value = true; error.value = ''
  try{
    const r = periodRange()
    const res = await axios.get(API + '/api/portfolio/trades/review', {
      params: { start: r.start, end: r.end }, timeout: 120000,
    })
    review.value = res.data
    reviewCache.set(period.value, res.data)
    syncRuleEdits()
    await nextTick()
    renderChart()
  }catch(e){
    error.value = e.response?.data?.detail || e.message || '复盘加载失败'
    review.value = null
  }finally{ loading.value = false }
}

const headline = computed(() => {
  const s = review.value?.summary || {}
  const acc = s.equity_start ? (s.account_change || 0) / s.equity_start : null
  return [
    { label:'时间加权收益', value: pct(s.return_pct), color: tone(s.return_pct), sub:`账户表面 ${pct(acc)}` },
    { label:'交易盈亏', value: money(s.pnl), color: tone(s.pnl), sub:`净入金 ${money(s.net_deposit)}` },
    { label:'最大回撤', value: pct(-(s.max_drawdown || 0)), color:'var(--c-down)', sub:`${s.peak_date||''} → ${s.trough_date||''}` },
    { label:'胜率', value: s.win_rate == null ? '—' : (s.win_rate*100).toFixed(1)+'%', sub:`盈亏比 ${s.profit_factor ?? '—'}` },
    { label:'单笔期望', value: money(s.expectancy), color: tone(s.expectancy), sub:`${s.closed_episodes || 0} 个回合` },
    { label:'纪律分', value:`${s.discipline_score ?? '—'} ${s.discipline_grade || ''}`, color: scoreColor.value, sub: s.discipline_label || '' },
  ]
})

// 合计行：收益=期间整体时间加权（月度收益是链乘环节，直接相加无意义）；
// 盈亏/净入金/笔数为期间求和
const monthlyWithTotal = computed(() => {
  const m = review.value?.monthly || []
  if (!m.length) return []
  const s = review.value?.summary || {}
  return [...m, { month: '合计', return_pct: s.return_pct ?? null, pnl: s.pnl,
                  net_deposit: s.net_deposit, trades: s.trades, _total: true }]
})
const monthCols = [
  { title:'月份', key:'month', width:86 },
  { title:'收益', key:'return_pct', width:82, align:'right', render(r){ return h('span',{style:{color:tone(r.return_pct),fontWeight:500}}, pct(r.return_pct)) } },
  { title:'盈亏', key:'pnl', width:100, align:'right', render(r){ return h('span',{style:{color:tone(r.pnl)}}, money(r.pnl)) } },
  { title:'净入金', key:'net_deposit', width:100, align:'right', render(r){ return r.net_deposit ? money(r.net_deposit) : '—' } },
  { title:'笔数', key:'trades', width:60, align:'right' },
]

const metricGroups = computed(() => {
  const b = review.value?.behavior || {}
  const s = review.value?.summary || {}
  const wd = b.worst_avgdown
  return [
    { title:'交易频率', items:[
      { label:'日均成交', value:`${b.trades_per_day ?? '—'} 笔` },
      { label:'单日最多', value:`${b.max_day_trades ?? '—'} 笔（开仓 ${b.max_day_buys ?? '—'}）` },
      { label:'一年标的', value:`${b.distinct_stocks ?? '—'} 只` },
      { label:'每周标的', value:`${b.stocks_per_week ?? '—'} 只` },
      { label:'换手', value: b.turnover_ratio ? `${b.turnover_ratio}x` : '—' },
    ]},
    { title:'盈亏结构', items:[
      { label:'胜率', value: b.win_rate == null ? '—' : (b.win_rate*100).toFixed(1)+'%' },
      { label:'盈亏比', value: b.profit_factor ?? '—', color: (b.profit_factor??1)<1?'var(--c-error)':'var(--c-down)' },
      { label:'平均盈利', value: money(b.avg_win) },
      { label:'平均亏损', value: b.avg_loss == null ? '—' : money(Math.abs(b.avg_loss)) },
      { label:'单笔期望', value: money(b.expectancy), color: tone(b.expectancy) },
    ]},
    { title:'处置效应', items:[
      { label:'盈利单持有', value: `${b.hold_days_win ?? '—'} 天` },
      { label:'亏损单持有', value: `${b.hold_days_loss ?? '—'} 天` },
      { label:'盈利/亏损比', value: b.disposition_ratio ?? '—' },
      { label:'同日又买又卖', value:`${b.same_day_roundtrips ?? '—'} 天` },
      { label:`卖出后${b.rebuy_window_days ?? 7}日回补`, value:`${b.rebuy_within_window ?? '—'} 次` },
    ]},
    { title:'追高', items:[
      { label:'买入价当日位置', value: b.chase_position == null ? '—' : `${(b.chase_position*100).toFixed(0)}%`,
        color: (b.chase_position ?? 0) > 0.7 ? 'var(--c-error)' : 'var(--c-text)' },
      { label:'高位追入占比', value: b.chase_high_share == null ? '—' : `${(b.chase_high_share*100).toFixed(0)}%`,
        color: (b.chase_high_share ?? 0) > 0.3 ? 'var(--c-error)' : 'var(--c-text)' },
      { label:'追涨买入占比', value: b.buy_up_3pct_share == null ? '—' : `${(b.buy_up_3pct_share*100).toFixed(0)}%`,
        color: (b.buy_up_3pct_share ?? 0) > 0.3 ? 'var(--c-error)' : 'var(--c-text)' },
      { label:'结论', value: ((b.chase_position ?? 0) > 0.7 || (b.chase_high_share ?? 0) > 0.3) ? '常态追高' : '追高不频繁',
        color: ((b.chase_position ?? 0) > 0.7 || (b.chase_high_share ?? 0) > 0.3) ? 'var(--c-error)' : 'var(--c-text)' },
    ]},
    { title:'亏损后行为', items:[
      { label:'亏损日次日', value:`${b.post_loss_next_day?.avg_trades ?? '—'} 笔 / ${money(b.post_loss_next_day?.avg_buy_amount)}` },
      { label:'盈利日次日', value:`${b.post_win_next_day?.avg_trades ?? '—'} 笔 / ${money(b.post_win_next_day?.avg_buy_amount)}` },
      { label:'最长连亏', value:`${b.max_consecutive_loss_days ?? '—'} 天` },
      { label:'单日最大亏损', value: pct(b.worst_daily_return), color:'var(--c-error)' },
      { label:'单笔最大亏损', value: pct(b.worst_episode_return), color:'var(--c-error)' },
    ]},
    { title:'加仓行为', items:[
      { label:'亏损时加仓', value:`${b.add_loss_count ?? '—'} 笔 / ${money(b.add_loss_amount)}`, color:'var(--c-error)' },
      { label:'盈利时加仓', value:`${b.add_win_count ?? '—'} 笔 / ${money(b.add_win_amount)}` },
      { label:'最惨案例', value: wd ? `${wd.name} ${wd.count} 笔` : '—' },
      { label:'加仓区间', value: wd ? `${wd.first_price} → ${wd.last_price} (${pct(wd.drop_pct,0)})` : '—' },
      { label:'加仓金额', value: wd ? money(wd.amount) : '—' },
    ]},
    { title:'卖出后走势', items:[
      { label:'5 日', value: pct(b.post_sell_5d), color: tone(b.post_sell_5d) },
      { label:'10 日', value: pct(b.post_sell_10d), color: tone(b.post_sell_10d) },
      { label:'20 日', value: pct(b.post_sell_20d), color: tone(b.post_sell_20d) },
      { label:'结论', value: (b.post_sell_5d ?? 0) < 0 ? '卖出时点不差' : '卖得偏早' },
    ]},
    { title:'成本与集中度', items:[
      { label:'手续费/印花税', value: money(b.fee_total) },
      { label:'费率', value: b.fee_bps ? `${b.fee_bps} bp` : '—' },
      { label:'最大单票', value: b.max_single_weight==null?'—':`${(b.max_single_weight*100).toFixed(0)}%` , color:'var(--c-error)'},
      { label:'发生日', value: b.max_weight_date || '—' },
      { label:'最多持仓', value:`${b.max_positions ?? '—'} 只` },
    ]},
  ]
})

// ── 图表 ──
const chartEl = ref(null)
let chart = null
function cssVar(name, fallback){
  const el = document.querySelector('.app-root') || document.documentElement
  const v = getComputedStyle(el).getPropertyValue(name).trim()
  return v || fallback
}
function hexToRgba(hex, a){
  // '#2f6fb3' → 'rgba(47,111,179,.08)'；主题变量由 cssVar() 已解析为具体色值
  const m = /^#([0-9a-f]{6})$/i.exec(hex || '')
  if (!m) return `rgba(47,111,179,${a})`
  const n = parseInt(m[1], 16)
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`
}
function renderChart(){
  if (!chartEl.value || !review.value?.equity?.length) return
  if (!chart) chart = echarts.init(chartEl.value)
  const eq = review.value.equity
  const dates = eq.map(p => p.date)
  const adjusted = eq.map(p => p.adjusted)
  const raw = eq.map(p => p.equity)
  // 基准线要与净值曲线第一个点对齐；adjusted_start 是首个交易日之前的期初权益，
  // 直接用它会让基准线起点比净值线高出一截（首日盈亏的视觉错位）。
  const base = adjusted[0] || review.value.summary.adjusted_start || 1
  const bench = eq.map(p => p.benchmark == null ? null : +(p.benchmark * base).toFixed(2))
  const textDim = cssVar('--c-text-dim', '#888')
  const border = cssVar('--c-border', 'rgba(128,128,128,.2)')
  // 主题序列色：硬编码 #5b8ff9 等在深色主题下不跟随（v3.28 教训同源）
  const mainColor = cssVar('--series-4', '#2f6fb3')
  const rawColor = cssVar('--c-text-faint', '#9aa0a6')
  const benchColor = cssVar('--series-2', '#b26a00')
  chart.setOption({
    animation: false,
    grid: { left: 56, right: 14, top: 30, bottom: 26 },
    tooltip: {
      trigger:'axis',
      backgroundColor: cssVar('--c-card-bg', '#fff'),
      borderColor: border,
      textStyle: { color: cssVar('--c-text', '#111'), fontSize: 12 },
      formatter: ps => {
        const d = ps[0]?.axisValue || ''
        const lines = ps.map(p => `${p.marker}${p.seriesName}: ${p.value==null?'—':'¥'+Number(p.value).toLocaleString('zh-CN',{maximumFractionDigits:0})}`)
        // 附加当日账户结构（响应里有但没画线）：现金 / 持仓只数 / 最大单票
        const pt = eq[ps[0]?.dataIndex] || {}
        const extra = []
        if (pt.cash != null) extra.push(`现金 ¥${Number(pt.cash).toLocaleString('zh-CN',{maximumFractionDigits:0})}`)
        if (pt.n_positions != null) extra.push(`持仓 ${pt.n_positions} 只`)
        if (pt.max_weight) extra.push(`最大单票 ${(pt.max_weight*100).toFixed(0)}%`)
        return `<b>${d}</b><br/>${lines.join('<br/>')}${extra.length?'<br/><span style=\"opacity:.75\">'+extra.join(' · ')+'</span>':''}`
      },
    },
    legend: { top: 0, left: 0, itemWidth: 10, itemHeight: 8, textStyle: { color: textDim, fontSize: 11 } },
    xAxis: {
      type:'category', data: dates, boundaryGap: false,
      axisLine: { lineStyle: { color: border } },
      axisLabel: { color: textDim, fontSize: 10, interval: Math.max(0, Math.floor(dates.length / 8)), formatter: v => String(v).slice(5) },
    },
    yAxis: {
      type:'value', scale: true,
      axisLabel: { color: textDim, fontSize: 10, formatter: v => (v/10000).toFixed(0)+'万' },
      splitLine: { lineStyle: { color: border, type:'dashed' } },
    },
    series: [
      { name:'剔除入金净值', type:'line', data: adjusted, showSymbol:false, smooth:false,
        lineStyle:{ width:2, color: mainColor }, itemStyle:{ color: mainColor },
        areaStyle:{ color: hexToRgba(mainColor, 0.08) },
        markPoint:{ symbol:'circle', symbolSize:6, itemStyle:{ color: mainColor },
          label:{ fontSize:10, color: mainColor, formatter: p => (p.value/10000).toFixed(1)+'万' },
          data:[{type:'max', name:'峰值'},{type:'min', name:'谷值'}] } },
      { name:'账户总值', type:'line', data: raw, showSymbol:false,
        lineStyle:{ width:1, type:'dashed', color: rawColor }, itemStyle:{ color: rawColor } },
      { name:'沪深300', type:'line', data: bench, showSymbol:false,
        lineStyle:{ width:1, color: benchColor }, itemStyle:{ color: benchColor } },
    ],
  }, true)
  chart.resize()
}
function resizeChart(){ chart?.resize() }
function disposeChart(){ try{ chart?.dispose() }catch(e){} chart = null }

// ── 明细 ──
const sideOptions = [
  { label:'全部', value:'' }, { label:'买入', value:'buy' }, { label:'卖出', value:'sell' }, { label:'其他', value:'other' },
]
const tFilters = reactive({ range:null, code:'', side:'' })
const tPage = ref(1), tPageSize = 100, tTotal = ref(0), tLoading = ref(false)
const tradeRows = ref([])
const tradeSummary = reactive({ count:0, buy_amount:0, sell_amount:0, fee_total:0 })

const calcTableH = computed(() => isNarrow.value ? 380 : 430)

function tradeParams(page){
  return {
    start: tFilters.range?.[0] || undefined,
    end: tFilters.range?.[1] || undefined,
    // q = 代码/名称模糊检索（后端 LIKE）；此前传 code 是精确匹配，输入名称/部分代码永远 0 条
    q: tFilters.code?.trim() || undefined,
    side: tFilters.side || undefined,
    page: page || tPage.value,
    page_size: tPageSize,
  }
}
async function loadTrades(){
  tLoading.value = true
  try{
    const r = await axios.get(API + '/api/portfolio/trades', { params: tradeParams(), timeout: 30000 })
    tradeRows.value = r.data.items || []
    tTotal.value = r.data.total || 0
    Object.assign(tradeSummary, r.data.summary || {})
  }catch(e){
    message.error(e.response?.data?.detail || '交割单加载失败')
  }finally{ tLoading.value = false }
}
function resetTradeFilters(){ tFilters.range=null; tFilters.code=''; tFilters.side=''; tPage.value=1; loadTrades() }
// 按当前筛选分页拉全量导出（前端拼 CSV，BOM 兼容 Excel；无新后端端点）
const exporting = ref(false)
async function exportTradesCsv(){
  exporting.value = true
  try{
    const pageSize = 500
    const first = await axios.get(API + '/api/portfolio/trades', { params: { ...tradeParams(1), page_size: pageSize }, timeout: 60000 })
    const items = first.data.items || []
    const total = first.data.total || 0
    for (let p = 2; p <= Math.ceil(total / pageSize); p++){
      const r = await axios.get(API + '/api/portfolio/trades', { params: { ...tradeParams(p), page_size: pageSize }, timeout: 60000 })
      items.push(...(r.data.items || []))
    }
    const header = ['日期','时间','代码','名称','方向','数量','价格','金额','费用','股份余额','业务']
    const cell = v => { const x = String(v ?? ''); return /[",\n]/.test(x) ? '"' + x.replace(/"/g,'""') + '"' : x }
    const rows = items.map(r => [
      r.trade_date, r.trade_time || '', r.stock_code, r.stock_name,
      r.side === 'buy' ? '买入' : r.side === 'sell' ? '卖出' : '其他',
      r.quantity ?? '', r.price ?? '', r.amount ?? '',
      ((r.commission||0)+(r.stamp_tax||0)+(r.transfer_fee||0)+(r.extra_fee||0)).toFixed(2),
      r.balance_qty ?? '', r.business_name || '',
    ].map(cell).join(','))
    const csv = '\uFEFF' + header.join(',') + '\n' + rows.join('\n')
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
    a.download = `交割单_${tFilters.range?.[0] || '全部'}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
    message.success(`已导出 ${items.length} 条`)
  }catch(e){ message.error(e.response?.data?.detail || '导出失败') }
  finally{ exporting.value = false }
}

const sideTag = s => s === 'buy' ? { t:'买入', c:'var(--c-up)' } : s === 'sell' ? { t:'卖出', c:'var(--c-down)' } : { t:'其他', c:'var(--c-text-dim)' }
const tradeCols = [
  { title:'日期', key:'trade_date', width:92 },
  { title:'时间', key:'trade_time', width:72, render(r){ return r.trade_time || '—' } },
  { title:'代码', key:'stock_code', width:76, render(r){ return h('span',{style:{color:'var(--c-text-dim)'}},r.stock_code) } },
  { title:'名称', key:'stock_name', width:96 },
  { title:'方向', key:'side', width:62, render(r){ const x=sideTag(r.side); return h('span',{style:{color:x.c,fontWeight:500}},x.t) } },
  { title:'数量', key:'quantity', width:78, align:'right', render(r){ return r.quantity ? Number(r.quantity).toLocaleString() : '—' } },
  { title:'价格', key:'price', width:82, align:'right', render(r){ return r.price ? '¥'+Number(r.price).toFixed(2) : '—' } },
  { title:'金额', key:'amount', width:104, align:'right', render(r){ return moneyExact(r.amount) } },
  { title:'费用', key:'fee', width:80, align:'right', render(r){ return moneyExact((r.commission||0)+(r.stamp_tax||0)+(r.transfer_fee||0)+(r.extra_fee||0)) } },
  { title:'股份余额', key:'balance_qty', width:82, align:'right', render(r){ return r.balance_qty==null?'—':Number(r.balance_qty).toLocaleString() } },
  { title:'业务', key:'business_name', width:112, ellipsis:{tooltip:true} },
]
const numSort = key => (a, b) => (a[key] ?? 0) - (b[key] ?? 0)
const stockCols = [
  { title:'代码', key:'stock_code', width:76, sorter: (a,b) => (a.stock_code||'').localeCompare(b.stock_code||'') },
  { title:'名称', key:'stock_name', width:96 },
  { title:'买入', key:'buy_count', width:56, align:'right', sorter: numSort('buy_count') },
  { title:'卖出', key:'sell_count', width:56, align:'right', sorter: numSort('sell_count') },
  { title:'买入额', key:'buy_amount', width:100, align:'right', sorter: numSort('buy_amount'), render(r){ return moneyExact(r.buy_amount) } },
  { title:'卖出额', key:'sell_amount', width:100, align:'right', sorter: numSort('sell_amount'), render(r){ return moneyExact(r.sell_amount) } },
  { title:'已实现', key:'realized', width:104, align:'right', sorter: numSort('realized'), render(r){ return h('span',{style:{color:tone(r.realized),fontWeight:600}}, moneyExact(r.realized)) } },
  { title:'当前持仓', key:'current_qty', width:82, align:'right', sorter: numSort('current_qty'), render(r){ return r.current_qty ? Number(r.current_qty).toLocaleString() : '—' } },
  { title:'最后价', key:'last_price', width:80, align:'right', sorter: numSort('last_price'), render(r){ return r.last_price ? '¥'+Number(r.last_price).toFixed(2) : '—' } },
  { title:'操作', width:80, render(r){ return h(NButton,{size:'tiny',quaternary:true,onClick:()=>filterByStock(r)},()=>'看明细') } },
]
function stockRowProps(row){ return { style:'cursor:pointer', onClick:()=>filterByStock(row) } }
function filterByStockCode(code){
  tFilters.code = code
  tFilters.range = null
  tPage.value = 1
  tab.value = 'trades'
  loadTrades()
}
function filterByStock(row){ filterByStockCode(row.stock_code) }

// ── 纪律规则 ──
const rulesCfg = ref({})
const ruleEdits = reactive({})
const savingRules = ref(false)
function syncRuleEdits(){
  axios.get(API + '/api/portfolio/trades/discipline/rules').then(r => {
    rulesCfg.value = r.data.rules || {}
    const c = rulesCfg.value
    ruleEdits.max_new_buys_per_day = c.max_new_buys_per_day
    ruleEdits.max_positions = c.max_positions
    ruleEdits.max_single_weight = +(c.max_single_weight * 100).toFixed(1)
    ruleEdits.stop_loss_pct = +(c.stop_loss_pct * 100).toFixed(1)
    ruleEdits.no_rebuy_days = c.no_rebuy_days
    ruleEdits.max_daily_loss_pct = +(c.max_daily_loss_pct * 100).toFixed(1)
    ruleEdits.consecutive_loss_trigger = c.consecutive_loss_trigger
  }).catch(()=>{})
}
function inputStep(){ return 1 }  // 全部按 1 步进：整数项 1 笔/只/天，百分比项 1pp
function inputPrecision(k){ return ['max_single_weight','stop_loss_pct','max_daily_loss_pct'].includes(k) ? 1 : 0 }
async function saveRules(){
  savingRules.value = true
  try{
    const body = {
      max_new_buys_per_day: ruleEdits.max_new_buys_per_day,
      max_positions: ruleEdits.max_positions,
      max_single_weight: ruleEdits.max_single_weight / 100,
      stop_loss_pct: ruleEdits.stop_loss_pct / 100,
      no_rebuy_days: ruleEdits.no_rebuy_days,
      max_daily_loss_pct: ruleEdits.max_daily_loss_pct / 100,
      consecutive_loss_trigger: ruleEdits.consecutive_loss_trigger,
    }
    await axios.put(API + '/api/portfolio/trades/discipline/rules', body)
    message.success('纪律阈值已保存')
    rulesCfg.value = { ...rulesCfg.value, ...body }
    invalidateReviewCache()
    await Promise.all([loadReview(), loadGate()])
  }catch(e){ message.error(e.response?.data?.detail || '保存失败') }
  finally{ savingRules.value = false }
}

// ── 今日闸门 / 批次 ──
// 只在「纪律规则」tab 使用；today_gate 后端单次 ~1s，挂载即拉是纯浪费
// （此前 loadAll 无条件并行拉取，架空了 onTab 的懒加载）。
const gate = ref(null)
const gateLoaded = ref(false)
async function loadGate(){
  try{ gate.value = (await axios.get(API + '/api/portfolio/trades/discipline/today')).data }
  catch(e){ gate.value = null }
  finally{ gateLoaded.value = true }
}
const batches = ref([])
const batchesLoaded = ref(false)
async function loadBatches(){
  try{ batches.value = (await axios.get(API + '/api/portfolio/trades/batches')).data.items || [] }
  catch(e){ batches.value = [] }
  finally{ batchesLoaded.value = true }
}
function loadRulesData(){
  if (!gateLoaded.value) loadGate()
  if (!batchesLoaded.value) loadBatches()
}
async function removeBatch(id){
  try{
    await axios.delete(API + '/api/portfolio/trades/batches/' + id)
    message.success('批次已删除；请确认持仓是否需要重新同步')
    invalidateReviewCache()
    await Promise.all([loadBatches(), loadReview()])
    emit('changed')
  }catch(e){ message.error(e.response?.data?.detail || '删除失败') }
}
const batchCols = [
  { title:'文件', key:'filename', width:120, ellipsis:{tooltip:true} },
  { title:'新增/重复', width:90, render(r){ return `${r.rows_inserted}/${r.rows_duplicate}` } },
  { title:'区间', width:170, render(r){ return `${r.date_min||''} ~ ${r.date_max||''}` } },
  { title:'同步', key:'positions_synced', width:54, render(r){ return r.positions_synced?'已':'未' } },
  { title:'', width:52, render(r){ return h(NPopconfirm,{onPositiveClick:()=>removeBatch(r.id)},{trigger:()=>h(NButton,{size:'tiny',quaternary:true,type:'error'},()=>'撤销'),default:()=>'删除该批次成交？持仓需重新同步。'}) } },
]

// ── 生命周期 ──
function setPeriod(v){
  period.value = v
  loadReview()
  if (tab.value === 'execution') loadExecution()
}
async function loadExecution(){
  if (execLoading.value) return
  execLoading.value = true
  try{
    const r = await axios.get(API + '/api/portfolio/trades/execution-quality', {
      params: { days: execDays.value }, timeout: 120000,
    })
    execution.value = r.data
  }catch(e){
    message.error(e.response?.data?.detail || e.message || '执行质量加载失败')
  }finally{ execLoading.value = false }
}
function onTab(v){
  if (v === 'review') nextTick(renderChart)
  if (v === 'rules') loadRulesData()
  if (v === 'execution') loadExecution()
}
async function refreshAll(){
  invalidateReviewCache()
  await loadAll()
}
async function loadAll(){
  await loadReview()
  if (tab.value === 'trades' && !tradeRows.value.length) loadTrades()
  if (tab.value === 'execution') loadExecution()
  if (tab.value === 'rules') loadRulesData()
}
function onImported(res){
  showImport.value = false
  emit('changed')
  // 导入改变交割单与持仓：期间缓存与闸门/批次标记全部失效
  invalidateReviewCache()
  gateLoaded.value = false
  batchesLoaded.value = false
  loadAll()
  if (tab.value === 'rules') loadRulesData()
  if (res?.synced) message.success('持仓已按交割单更新')
  else message.info('交割单已入库；持仓未改动')
}
watch(() => props.show, v => {
  if (v) {
    tab.value = props.initialTab || 'review'
    loadAll(); loadTrades()
    nextTick(() => setTimeout(renderChart, 120))
  } else {
    disposeChart()
  }
})
onMounted(() => {
  if (props.show || props.page) {
    tab.value = props.initialTab || 'review'
    loadAll(); loadTrades()
    nextTick(() => setTimeout(renderChart, 150))
  }
  window.addEventListener('resize', resizeChart)
})
onUnmounted(() => { window.removeEventListener('resize', resizeChart); disposeChart() })
</script>

<style scoped>
.tr-card { width: min(1400px, 96vw); height: 92vh; display:flex; flex-direction:column; overflow:hidden; }
/* 关键：Naive UI 的内容层是 .n-card-content（不是 .n-card__content）。
   之前选择器写错，内容高度 2000+px 直接溢出固定高度的卡片。 */
.tr-card :deep(.n-card-content) { flex:1; min-height:0; overflow-y:auto; padding-top:4px; }
.tr-page { flex:1; min-height:0; display:flex; flex-direction:column; }
.tr-card-page { width:100%; height:100%; border-radius:0; border:none; background:var(--c-bg); }
.tr-head { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }
.tr-title { display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; }
.tr-title b { font-size:15px; }
.tr-sub { font-size: var(--text-meta); color: var(--c-text-dim); font-weight:400; }
.tr-actions { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.tr-error { padding:40px; text-align:center; color: var(--c-error); font-size:13px; }
.tr-warn { margin:6px 0 2px; font-size: var(--text-meta); color: var(--c-warning); line-height:1.7; }
.tr-tabs { margin-top:6px; }
.tr-muted { font-size: var(--text-meta); color: var(--c-text-faint); font-weight:400; margin-left:6px; }
.tr-grid { display:grid; grid-template-columns: minmax(0,1.05fr) minmax(0,1fr); gap:10px; }
.tr-col { display:flex; flex-direction:column; gap:10px; min-width:0; }
@media (max-width: 900px) { .tr-grid { grid-template-columns: 1fr; } }
.tr-panel { background: var(--c-card-bg); border:1px solid var(--c-border); border-radius: var(--radius); padding:10px 12px; min-width:0; }
.tr-panel-title { display:flex; align-items:baseline; gap:6px; font-size:13px; font-weight:600; margin-bottom:8px; flex-wrap:wrap; }
.tr-exec-sum { display:grid; grid-template-columns:repeat(auto-fill,minmax(150px,1fr)); gap:8px; margin-bottom:10px; }
.tr-exec-card { background:var(--c-card-bg); border:1px solid var(--c-border); border-radius:var(--radius-sm); padding:8px 10px; }
.tr-exec-card span { display:block; font-size:var(--text-meta); color:var(--c-text-dim); }
.tr-exec-card b { display:block; margin-top:2px; font-size:14px; font-variant-numeric:tabular-nums; }
.tr-exec-card i { display:block; margin-top:1px; font-size:var(--text-meta); color:var(--c-text-faint); font-style:normal; }
.tr-emotions { display:flex; gap:6px; flex-wrap:wrap; align-items:center; margin-bottom:8px; }
.tr-emotion-chip { font-size: var(--text-meta); padding:1px 6px; border-radius:3px; color: var(--c-text-dim); background: var(--c-card-bg-hover); }
.tr-emotion-chip.em-bad { color:#fff; background: var(--c-error); }

/* 纪律分 */
.tr-score-panel { border-left:3px solid var(--c-accent); }
.tr-score-main { display:flex; align-items:center; gap:16px; }
.tr-score-num { font-size:44px; line-height:1; font-weight:700; font-variant-numeric: tabular-nums; }
.tr-score-meta { display:flex; flex-direction:column; gap:3px; font-size: var(--text-meta); color: var(--c-text-dim); }
.tr-grade { display:inline-block; width:22px; text-align:center; color:#fff; border-radius:4px; font-weight:700; font-size:12px; padding:1px 0; }
.tr-score-parts { display:flex; flex-direction:column; gap:5px; margin-top:10px; }
.tr-part { display:flex; align-items:center; gap:8px; font-size: var(--text-meta); }
.tr-part-name { width:62px; color: var(--c-text-dim); flex-shrink:0; }
.tr-part-bar { flex:1; height:6px; border-radius:3px; background: var(--c-border); overflow:hidden; }
.tr-part-bar i { display:block; height:100%; border-radius:3px; }
.tr-part-val { width:66px; text-align:right; color: var(--c-text-faint); font-variant-numeric: tabular-nums; }
.tr-score-note { margin-top:8px; font-size: var(--text-meta); color: var(--c-text-dim); }

/* 结论卡 */
.tr-finding { border:1px solid var(--c-border); border-left:3px solid var(--c-text-faint); border-radius: var(--radius-sm); padding:8px 10px; margin-bottom:8px; }
.tr-finding.lv-critical { border-left-color: var(--c-error); }
.tr-finding.lv-warn { border-left-color: var(--c-warning); }
.tr-finding.lv-ok { border-left-color: var(--c-down); }
.tr-finding.lv-info { border-left-color: var(--c-text-faint); }
.tr-finding-head { display:flex; align-items:baseline; gap:8px; flex-wrap:wrap; font-size:13px; }
.tr-finding-head b { font-weight:600; }
.tr-lv { flex-shrink:0; font-size:10px; padding:1px 5px; border-radius:3px; color:#fff; background: var(--c-text-faint); }
.lv-critical .tr-lv { background: var(--c-error); }
.lv-warn .tr-lv { background: var(--c-warning); }
.lv-ok .tr-lv { background: var(--c-down); }
.tr-finding-ev { margin-top:5px; font-size: var(--text-meta); color: var(--c-text-dim); line-height:1.65; }
.tr-finding-advice { margin-top:6px; font-size: var(--text-meta); line-height:1.6; padding:6px 8px; background: var(--c-card-bg-hover); border-radius: var(--radius-sm); color: var(--c-text); }
.tr-finding-advice span { color: var(--c-accent); font-weight:600; margin-right:6px; }

/* 图表 */
.tr-chart { width:100%; height:280px; }
.tr-chart-note { margin-top:4px; font-size: var(--text-meta); color: var(--c-text-faint); line-height:1.6; }

/* 行为画像 */
.tr-metrics { display:grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap:8px; }
.tr-metric-group { border:1px solid var(--c-border); border-radius: var(--radius-sm); padding:8px 10px; background: var(--c-card-bg); }
.tr-metric-title { font-size:12px; font-weight:600; margin-bottom:5px; color: var(--c-text); }
.tr-metric-row { display:flex; justify-content:space-between; gap:8px; font-size: var(--text-meta); line-height:1.9; }
.tr-metric-label { color: var(--c-text-dim); white-space:nowrap; }
.tr-metric-row b { font-weight:500; text-align:right; font-variant-numeric: tabular-nums; }

/* 明细筛选 */
.tr-filter { display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:8px; }
.tr-total-row td { font-weight:600; background: var(--c-card-bg-hover); }
.tr-holiday-chip { font-size:10px; padding:1px 6px; border-radius:3px; color:#fff; background: var(--c-warning); font-weight:600; }

/* 纪律 */
.tr-gate-sum { font-size:14px; font-weight:600; margin-bottom:6px; }
.tr-gate-list { display:flex; flex-direction:column; gap:4px; margin-bottom:6px; }
.tr-gate-item { font-size: var(--text-meta); color: var(--c-text-dim); line-height:1.7; }
.tr-gate-item .tr-lv { margin-right:6px; }
.tr-gate-foot { font-size: var(--text-meta); color: var(--c-text-faint); border-top:1px solid var(--c-border); padding-top:6px; margin-top:6px; }
.tr-rule-row { display:flex; align-items:center; gap:10px; padding:6px 0; border-bottom:1px dashed var(--c-border); }
.tr-rule-main { flex:1; min-width:0; }
.tr-rule-name { font-size:12px; color: var(--c-text); }
.tr-rule-hint { font-size: var(--text-meta); color: var(--c-text-faint); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.tr-rule-cur { font-size: var(--text-meta); color: var(--c-text-dim); white-space:nowrap; }
.tr-rule-state { margin-left:5px; font-size:10px; }
.tr-rule-input { flex-shrink:0; }
.tr-rule-actions { display:flex; justify-content:flex-end; margin-top:8px; }
.tr-note-line { font-size: var(--text-meta); color: var(--c-text-dim); line-height:1.8; }
.tr-gate-bad { border-left:3px solid var(--c-error); }
</style>
