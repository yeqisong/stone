import { ref, computed, onMounted, onUnmounted } from 'vue'
import axios from 'axios'
import { useThemeStore } from '../stores/theme'
import { localSession, pollDelay } from './realtime'

const API = window.location.origin

/**
 * 实时页布局判定：三区是否并排（≥1100px 宽），否则单列堆叠。
 * v3.30.2 用户拍板：不再做「一屏驾驶舱」——整页自然滚动 + 各区定高上限，
 * 比把三区+分析带硬塞进一屏（表格/图表被压得没有留白）更耐看。
 * 放大分析带的形态保留（收起三区，分析带占满视口高）。
 */
export function useRealtimeLayout() {
  const multiCol = ref(false)
  function update() {
    multiCol.value = window.innerWidth >= 1100
  }
  onMounted(() => { update(); window.addEventListener('resize', update) })
  onUnmounted(() => window.removeEventListener('resize', update))
  return { multiCol }
}

/**
 * 实时大盘聚合轮询（/api/market/realtime）：交易时段 15s、其余 60s（design/13 §4 口径）。
 * enabled 为 false（无 research.market.view）时不发请求；失败保留旧数据静默重试；
 * seq 守卫丢弃过期响应（手动刷新与定时器并发时只有最后一次生效）。
 */
export function useMarketRealtime(enabled) {
  const d = ref(null)
  const ztHist = ref([])
  const loading = ref(false)
  const failed = ref(false)   // 最近一次拉取失败（保留旧数据时界面要标出来，不能静默）
  let timer = null
  let histTimer = null
  let seq = 0
  const active = () => (typeof enabled === 'function' ? enabled() : enabled.value)

  async function load() {
    clearTimeout(timer)
    if (!active()) return
    const my = ++seq
    loading.value = !d.value
    try {
      const r = await axios.get(API + '/api/market/realtime', { timeout: 20000 })
      if (my !== seq) return
      d.value = r.data
      failed.value = false
    } catch (e) {
      if (my === seq) failed.value = true   // 保留旧数据，静默重试
    } finally {
      loading.value = false
    }
    // 首拉失败（d 还没到）按客户端时钟粗判时段：交易时段 15s 重试，别一失败就睡 60s
    timer = setTimeout(load, pollDelay('market', d.value?.session || localSession()))
  }

  async function loadHist() {
    try {
      const r = await axios.get(API + '/api/market/realtime/zt-history', { params: { days: 120 }, timeout: 20000 })
      ztHist.value = r.data.days || []
    } catch (e) { /* 静默 */ }
  }

  onMounted(() => {
    load()
    loadHist()
    histTimer = setInterval(() => { if (active()) loadHist() }, 300000)
  })
  onUnmounted(() => { seq++; clearTimeout(timer); clearInterval(histTimer) })
  return { d, ztHist, loading, failed, refresh: load }
}

/**
 * 实时分析扩展模块拉取（design/14 §12，research.rtmod.* 面板）：60s 平轮询
 * （模块数据是分钟级口径，不需要更快），seq 守卫 + 失败保留旧帧并标出。
 * path 形如 '/api/market/rtmod/cycle'；enabled=false（无对应权限码）时不发请求。
 */
export function useRtModule(path, enabled) {
  const d = ref(null)
  const loading = ref(false)
  const failed = ref(false)
  let timer = null
  let seq = 0
  const active = () => (typeof enabled === 'function' ? enabled() : enabled.value)

  async function load() {
    clearTimeout(timer)
    if (!active()) return
    const my = ++seq
    loading.value = !d.value
    try {
      const r = await axios.get(API + path, { timeout: 20000 })
      if (my !== seq) return
      d.value = r.data
      failed.value = false
    } catch (e) {
      if (my === seq) failed.value = true
    } finally {
      if (my === seq) loading.value = false
    }
    timer = setTimeout(load, 60000)
  }

  onMounted(load)
  onUnmounted(() => { seq++; clearTimeout(timer) })
  return { d, loading, failed, refresh: load }
}

/**
 * 图表 option 构造器：主题切换后强制重算。
 * chartColors 每次取色都读 getComputedStyle，本身不响应式——这里显式碰一下 isDark 建立依赖。
 */
export function useChartOption(builder) {
  const theme = useThemeStore()
  return computed(() => { void theme.isDark; return builder() })
}
