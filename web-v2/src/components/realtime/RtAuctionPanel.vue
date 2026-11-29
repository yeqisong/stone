<template>
  <!-- 竞价与昨涨停表现（research.rtmod.auction）：竞价溢价以 09:25 后快照为准；
       「弱转强」=竞价不高于昨收、现价已拉起 ≥3%；「强转弱」相反 -->
  <div class="rap">
    <template v-if="d && d.ok">
      <div class="rap-sum">
        <span class="rap-chip">昨日（{{ (d.prev_date || '').slice(5) }}）涨停 <b>{{ d.summary.n }}</b></span>
        <span class="rap-chip">开盘溢价均值 <b :class="sumCls(d.summary.avg_open_premium)">{{ pct(d.summary.avg_open_premium) }}</b></span>
        <span class="rap-chip">当前溢价均值 <b :class="sumCls(d.summary.avg_premium)">{{ pct(d.summary.avg_premium) }}</b></span>
        <span class="rap-chip">强(≥3%) <b class="up">{{ d.summary.strong }}</b> / 弱(≤-2%) <b class="down">{{ d.summary.weak }}</b></span>
        <span v-if="d.summary.w2s" class="rap-chip hot">弱转强 <b class="up">{{ d.summary.w2s }}</b></span>
        <span v-if="d.summary.s2w" class="rap-chip cold">强转弱 <b class="down">{{ d.summary.s2w }}</b></span>
        <span class="rap-chip warn">行情 {{ (d.data_date || '').slice(5) }} 数据</span>
        <span v-if="failed" class="rap-chip err">刷新失败，显示上次数据</span>
      </div>
      <div class="rap-note">竞价溢价 = 开盘价 vs 昨收，以 09:25 集合竞价撮合后为准；盘中看的是「当前溢价」与 弱转强/强转弱 标记</div>
      <div class="rap-body">
        <table class="rap-table">
          <thead><tr><th>名称</th><th>代码</th><th>连板</th><th>竞价溢价</th><th>当前溢价</th><th>现额</th><th>标记</th></tr></thead>
          <tbody>
            <tr v-for="r in d.rows" :key="r.code" class="rap-row" tabindex="0"
                @click="r.code && emit('show-detail', r.code)" @keydown.enter.prevent="r.code && emit('show-detail', r.code)">
              <td><b>{{ r.name }}</b></td>
              <td class="rap-code">{{ r.code }}</td>
              <td><b :class="r.lbc >= 3 ? 'up' : ''">{{ r.lbc }}</b></td>
              <td :class="premCls(r.open_premium)">{{ pct(r.open_premium) }}</td>
              <td :class="premCls(r.premium)"><b>{{ pct(r.premium) }}</b></td>
              <td>{{ yi(r.amount) }}</td>
              <td><span v-if="r.flag" class="rap-flag" :class="r.flag === '弱转强' ? 'up' : 'down'">{{ r.flag }}</span><span v-else-if="r.missing" class="rap-flag miss">停牌/无行情</span></td>
            </tr>
          </tbody>
        </table>
        <div v-if="!d.rows.length" class="rap-wait">昨日无涨停股（极端行情日）</div>
      </div>
    </template>
    <div v-else-if="d && !d.ok" class="rap-wait">{{ d.reason || '数据不足' }}</div>
    <div v-else-if="failed" class="rap-wait rap-err">拉取失败，自动重试中</div>
    <div v-else class="rap-wait">加载中…</div>
  </div>
</template>

<script setup>
import { yi } from '../../utils/realtime'

defineProps({
  d: { type: Object, default: null },          // GET /api/market/rtmod/auction
  failed: { type: Boolean, default: false },
})
const emit = defineEmits(['show-detail'])

const pct = v => (v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(2) + '%')
const premCls = v => (v == null ? '' : v >= 0 ? 'up' : 'down')
const sumCls = v => (v == null ? '' : v >= 2 ? 'up' : v < 1 ? 'down' : '')
</script>

<style scoped>
.rap { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 8px; padding: 10px 14px 12px; }
.rap-sum { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.rap-chip { padding: 2px 9px; border: 1px solid var(--c-border); border-radius: var(--radius-sm); font-size: var(--text-meta); color: var(--c-text-dim); white-space: nowrap; font-variant-numeric: tabular-nums; }
.rap-chip b { color: var(--c-text); font-weight: 600; }
.rap-chip.warn { color: var(--c-warning); border-color: var(--c-warning); }
.rap-chip.warn b { color: var(--c-warning); }
.rap-chip.err { color: var(--c-error); border-color: var(--c-error); }
.rap-chip.hot { border-color: var(--c-up); }
.rap-chip.cold { border-color: var(--c-down); }
.rap-note { font-size: var(--text-micro); color: var(--c-text-faint); }
.rap-body { flex: 1; min-height: 0; overflow-y: auto; }
.rap-table { width: 100%; border-collapse: collapse; font-size: var(--text-meta); }
.rap-table th { position: sticky; top: 0; z-index: 1; background: var(--c-card-bg); text-align: left; color: var(--c-text-faint); font-weight: 400; padding: 5px 10px; border-bottom: 1px solid var(--c-border); white-space: nowrap; }
.rap-table td { padding: 5px 10px; border-bottom: 1px solid var(--c-border); color: var(--c-text-dim); font-variant-numeric: tabular-nums; white-space: nowrap; }
.rap-table td b { color: var(--c-text); }
.rap-code { color: var(--c-text-faint); }
.rap-row { cursor: pointer; }
.rap-row:hover td { background: var(--c-card-bg-hover); }
.rap-flag { padding: 0 6px; border-radius: 3px; border: 1px solid currentColor; font-size: var(--text-micro); white-space: nowrap; }
.rap-flag.miss { color: var(--c-text-faint); }
.rap-wait { flex: 1; display: flex; align-items: center; justify-content: center; padding: 24px; font-size: var(--text-meta); color: var(--c-text-faint); }
.rap-err { color: var(--c-error); }
.up { color: var(--c-up); }
.down { color: var(--c-down); }
</style>
