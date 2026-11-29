<template>
  <!-- 情绪周期与涨停生态（research.rtmod.cycle）：档位是启发式，理由随行给出，别当结论抄 -->
  <div class="rcp">
    <template v-if="d && d.ok">
      <div class="rcp-hero">
        <span class="rcp-k">周期档位</span>
        <b class="rcp-level" :class="'lv-' + d.level">{{ d.label }}</b>
        <span v-if="d.live" class="rcp-chip">实时涨停池</span>
        <span v-else-if="d.data_date" class="rcp-chip warn">显示 {{ d.data_date }}（最近交易日）数据</span>
        <span class="rcp-chip">启发式判定</span>
      </div>
      <div class="rcp-metrics">
        <span>连板高度 <b :class="metrics.height >= HEIGHT_CLIMAX ? 'up' : ''">{{ metrics.height ?? '—' }} 板</b><i v-if="metrics.height_prev != null" class="rcp-prev">（上一交易日 {{ metrics.height_prev }}）</i></span>
        <span>晋级率 <b :class="metrics.promo == null ? '' : metrics.promo >= 0.5 ? 'up' : metrics.promo < 0.35 ? 'down' : ''">{{ metrics.promo == null ? '—' : Math.round(metrics.promo * 100) + '%' }}</b></span>
        <span>昨涨停溢价 <b :class="metrics.premium == null ? '' : metrics.premium >= 2 ? 'up' : metrics.premium < 1 ? 'down' : ''">{{ metrics.premium == null ? '—' : ((metrics.premium >= 0 ? '+' : '') + metrics.premium.toFixed(1) + '%') }}</b></span>
        <span>涨停 <b class="up">{{ metrics.limit_up ?? '—' }}</b> / 炸板 <b class="warn">{{ metrics.broken ?? '—' }}</b></span>
        <span>炸板率 <b :class="metrics.broken_rate != null && metrics.broken_rate >= 0.35 ? 'warn' : ''">{{ metrics.broken_rate == null ? '—' : Math.round(metrics.broken_rate * 100) + '%' }}</b></span>
      </div>
      <ul class="rcp-reasons">
        <li v-for="(r, i) in d.reasons" :key="i">{{ r }}</li>
      </ul>
      <div class="rcp-hist">
        <div class="rcp-h">
          <span>近 {{ d.history.length }} 个交易日</span>
          <span class="rcp-hint">晋级率 = 上一日涨停股今日再涨停比例；溢价的口径见「竞价观察」面板</span>
        </div>
        <table class="rcp-table">
          <thead><tr><th>日期</th><th>连板高度</th><th>涨停</th><th>炸板率</th><th>晋级率</th></tr></thead>
          <tbody>
            <tr v-for="h in d.history" :key="h.date">
              <td>{{ h.date.slice(5) }}</td>
              <td><b>{{ h.max_lbc ?? '—' }}</b></td>
              <td>{{ h.limit_up }}</td>
              <td :class="h.broken_rate != null && h.broken_rate >= 0.35 ? 'warn' : ''">{{ h.broken_rate == null ? '—' : Math.round(h.broken_rate * 100) + '%' }}</td>
              <td :class="h.promo == null ? '' : h.promo >= 0.5 ? 'up' : h.promo < 0.35 ? 'down' : ''">{{ h.promo == null ? '—' : Math.round(h.promo * 100) + '%' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
    <div v-else-if="d && !d.ok" class="rcp-wait">{{ d.reason || '数据不足' }}</div>
    <div v-else-if="failed" class="rcp-wait rcp-err">拉取失败，自动重试中</div>
    <div v-else class="rcp-wait">加载中…</div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  d: { type: Object, default: null },          // GET /api/market/rtmod/cycle
  failed: { type: Boolean, default: false },
})
const HEIGHT_CLIMAX = 5
const metrics = computed(() => (props.d && props.d.metrics) || {})
</script>

<style scoped>
.rcp { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 10px; padding: 10px 14px 12px; overflow-y: auto; }
.rcp-hero { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
.rcp-k { font-size: var(--text-meta); color: var(--c-text-faint); }
.rcp-level { font-size: 26px; font-weight: 700; letter-spacing: 2px; }
.rcp-level.lv-start, .rcp-level.lv-fervor, .rcp-level.lv-climax { color: var(--c-up); }
.rcp-level.lv-ebb { color: var(--c-down); }
.rcp-level.lv-diverge { color: var(--c-warning); }
.rcp-level.lv-neutral { color: var(--c-text); }
.rcp-chip { padding: 1px 8px; border: 1px solid var(--c-border); border-radius: var(--radius-sm); font-size: var(--text-micro); color: var(--c-text-dim); white-space: nowrap; }
.rcp-chip.warn { color: var(--c-warning); border-color: var(--c-warning); }
.rcp-metrics { display: flex; align-items: baseline; gap: 8px 18px; flex-wrap: wrap; font-size: var(--text-meta); color: var(--c-text-dim); }
.rcp-metrics b { color: var(--c-text); font-weight: 600; font-variant-numeric: tabular-nums; }
.rcp-prev { font-style: normal; color: var(--c-text-faint); }
.rcp-reasons { margin: 0; padding: 8px 12px; border: 1px dashed var(--c-border); border-radius: var(--radius-sm); font-size: var(--text-meta); color: var(--c-text-dim); line-height: 1.9; }
.rcp-h { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; font-size: var(--text-meta); font-weight: 600; color: var(--c-text); }
.rcp-hint { font-weight: 400; font-size: var(--text-micro); color: var(--c-text-faint); }
.rcp-hist { display: flex; flex-direction: column; gap: 4px; }
.rcp-table { width: 100%; border-collapse: collapse; font-size: var(--text-meta); }
.rcp-table th { position: sticky; top: 0; background: var(--c-card-bg); text-align: left; color: var(--c-text-faint); font-weight: 400; padding: 4px 10px; border-bottom: 1px solid var(--c-border); white-space: nowrap; }
.rcp-table td { padding: 4px 10px; border-bottom: 1px solid var(--c-border); color: var(--c-text-dim); font-variant-numeric: tabular-nums; white-space: nowrap; }
.rcp-table td b { color: var(--c-text); }
.rcp-wait { flex: 1; display: flex; align-items: center; justify-content: center; padding: 24px; font-size: var(--text-meta); color: var(--c-text-faint); }
.rcp-err { color: var(--c-error); }
.up { color: var(--c-up); }
.down { color: var(--c-down); }
.warn { color: var(--c-warning); }
</style>
