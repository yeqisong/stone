<template>
  <n-config-provider :theme="theme.naiveTheme" :theme-overrides="themeOverrides">
    <n-dialog-provider>
    <n-message-provider>
      <ChangePasswordView v-if="showChangePassword" @done="afterPasswordChange" />
      <LoginView v-else-if="showLogin" />
      <div v-else class="app-root" :style="{
        '--c-bg':theme.colors.bg, '--c-bg-header':theme.colors.bgHeader,
        '--c-text':theme.colors.text, '--c-text-dim':theme.colors.textDim,
        '--c-text-dimmer':theme.colors.textDimmer, '--c-text-faint':theme.colors.textFaint,
        '--c-border':theme.colors.border, '--c-border-light':theme.colors.borderLight,
        '--c-card-bg':theme.colors.cardBg, '--c-card-bg-hover':theme.colors.cardBgHover,
        '--c-input-bg':theme.colors.inputBg,
        '--c-success':theme.colors.success, '--c-error':theme.colors.error,
        '--c-warning':theme.colors.warning, '--c-info':theme.colors.info,
        '--c-accent':theme.colors.accent, '--c-accent-weak':theme.colors.accentWeak,
        '--c-up':theme.colors.up, '--c-down':theme.colors.down,
        background:'var(--c-bg)'}">
        <!-- 顶栏 -->
        <div class="app-header">
          <div class="app-header-left">
            <span class="brand"><span class="brand-mark"></span>K道</span>
            <span class="header-date">{{ headerDateLabel }}</span>
            <span class="header-sep"></span>
            <span class="market-status">{{ marketStatus }}</span>
          </div>
          <div class="app-header-right">
            <span class="ws-info" :class="wsConnected?'ok':'bad'" :title="wsConnected ? '实时连接' : '连接失败'">
              <span class="ws-dot"></span><span class="ws-text">{{ wsConnected?'已连接':'连接失败' }}</span>
            </span>
            <button v-if="!wsConnected" type="button" class="header-icon-btn" title="重新连接" aria-label="重新连接" @click="connectWebSocket">
              <AppIcon name="refresh" :size="16" />
            </button>
            <button type="button" class="header-icon-btn notif-btn" :title="notifHint" :aria-label="notifEnabled ? '关闭通知' : '开启通知'" @click="toggleNotif">
              <AppIcon :name="notifEnabled ? 'bell' : 'bell-off'" :size="16" />
            </button>
            <button type="button" class="header-icon-btn theme-btn" :title="'当前' + theme.modeHint + '，点击切换'" aria-label="切换主题" @click="theme.toggle">
              <AppIcon :name="theme.modeLabel" :size="16" />
            </button>
            <a class="header-icon-btn" href="https://github.com/yeqisong/stone" target="_blank" rel="noopener noreferrer"
              title="项目源码（GitHub）" aria-label="在新窗口打开 GitHub 项目源码">
              <AppIcon name="github" :size="16" />
            </a>
            <n-dropdown trigger="click" :options="userOptions" @select="handleUserMenu">
              <span class="user-chip" title="账户"><AppIcon name="user" :size="14" /><span class="user-name">{{ auth.username || 'admin' }}</span></span>
            </n-dropdown>
          </div>
        </div>

        <!-- 宽屏顶部导航：核心 | 管理 分组 -->
        <div v-if="!isNarrow" class="app-nav">
          <template v-for="t in primaryTabs" :key="t.key">
            <n-button :type="nav.tab===t.key?'primary':'default'" size="small" :title="t.label" :aria-label="t.label" @click="nav.switchTab(t.key)"><AppIcon :name="t.icon || t.key" :size="13" /><span class="nav-label">{{ t.label }}</span></n-button>
          </template>
          <span v-if="adminTabs.length" class="nav-divider"></span>
          <template v-for="t in adminTabs" :key="t.key">
            <n-button :type="nav.tab===t.key?'primary':'default'" size="small" :title="t.label" :aria-label="t.label" @click="nav.switchTab(t.key)"><AppIcon :name="t.icon || t.key" :size="13" /><span class="nav-label">{{ t.label }}</span></n-button>
          </template>
          <template v-if="backendTabs.length">
            <span class="nav-divider nav-sep">|</span>
            <template v-for="t in backendTabs" :key="t.key">
              <n-button :type="nav.tab===t.key?'primary':'default'" size="small" :title="t.label" :aria-label="t.label" @click="nav.switchTab(t.key)"><AppIcon :name="t.icon || t.key" :size="13" /><span class="nav-label">{{ t.label }}</span></n-button>
            </template>
          </template>
        </div>

        <!-- 主内容 -->
        <div class="main-content" :class="{ narrow: isNarrow }">
          <template v-if="canAccessTab(nav.tab)">
          <div v-if="pageMeta" class="page-titlebar">
            <h1>{{ pageMeta.title }}</h1>
            <span>{{ pageMeta.sub }}</span>
          </div>
          <div v-if="nav.tab==='p'" style="flex:1;min-height:0;display:flex;flex-direction:column"><PortfolioView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='rt'" style="flex:1;min-height:0;display:flex;flex-direction:column"><RealtimeView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='k'" style="flex:1;min-height:0;display:flex;flex-direction:column"><MarketView /></div>
          <div v-if="nav.tab==='t'" style="flex:1;min-height:0;display:flex;flex-direction:column"><TradeReview :page="true" :initial-tab="nav.tradeReviewTab" @back="nav.backFromTradeReview()" /></div>
          <div v-if="nav.tab==='m'"><TreemapView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='s'" style="flex:1;min-height:0;display:flex;flex-direction:column"><SignalsView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='l'" style="flex:1;min-height:0;display:flex;flex-direction:column"><StocksView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='b'" style="flex:1;min-height:0;display:flex;flex-direction:column"><BondView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='c'"><BondDetailView :code="nav.bondCode" @back="nav.backFromBondDetail" /></div>
          <div v-if="nav.tab==='n'" style="flex:1;min-height:0;display:flex;flex-direction:column"><NewsView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='u'" style="flex:1;min-height:0;display:flex;flex-direction:column"><StockFundView @back="nav.tab = 'x'" @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='d'"><DetailView :code="nav.dcode" @back="nav.backFromDetail" /></div>
          <div v-if="nav.tab==='i'" style="flex:1;min-height:0;display:flex;flex-direction:column"><AgentView @show-detail="nav.showDetail" /></div>
          <div v-if="nav.tab==='x'"><StatusView /></div>
          <div v-if="nav.tab==='a'" style="flex:1;min-height:0;display:flex;flex-direction:column"><ModelView /></div>
          <div v-if="nav.tab==='f'" style="flex:1;min-height:0;display:flex;flex-direction:column"><FunctionView /></div>
          <div v-if="nav.tab==='e'" style="flex:1;min-height:0;display:flex;flex-direction:column"><FeatureView /></div>
          <div v-if="nav.tab==='w'" style="flex:1;min-height:0;display:flex;flex-direction:column"><DbExplorerView /></div>
          <div v-if="nav.tab==='v'"><FeatureDetail :featureId="nav.fid" @back="nav.backFromFeatureDetail()" @edit="(id) => { nav.backFromFeatureDetail(); nav.pendingEditFeatureId = id }" /></div>
          <div v-if="nav.tab==='g'" style="flex:1;min-height:0;display:flex;flex-direction:column"><DagFlowEdit :flowId="nav.flowId" @back="nav.backFromFlowEditor()" @show-log="(id) => { nav.flowId = parseInt(id); nav.tab = 'q' }" /></div>
          <div v-if="nav.tab==='q'" style="flex:1;min-height:0;display:flex;flex-direction:column"><FlowLogView :flowId="nav.flowId" @back="nav.flowId = null; nav.tab = 'g'" /></div>
          <div v-if="nav.tab==='r'" style="flex:1;min-height:0;display:flex;flex-direction:column"><FlowRunView :flowId="nav.flowId" @back="nav.flowId = null; nav.tab = 'g'" /></div>
          <div v-if="nav.tab==='y'" style="flex:1;min-height:0;display:flex;flex-direction:column"><AdminUsersView /></div>
          <div v-if="nav.tab==='z'" style="flex:1;min-height:0;display:flex;flex-direction:column"><AdminRolesView /></div>
          <div v-if="nav.tab==='h'" style="flex:1;min-height:0;display:flex;flex-direction:column"><AdminAuditView /></div>
          <div v-if="nav.tab==='ea'" style="flex:1;min-height:0;display:flex;flex-direction:column"><ExtApiView /></div>
          <div v-if="nav.tab==='o'" style="flex:1;min-height:0;display:flex;flex-direction:column"><AdminSettingsView /></div>
          <div v-if="nav.tab==='j'" style="flex:1;min-height:0;display:flex;flex-direction:column"><SupportView /></div>
          </template>
        </div>

        <!-- H5 底部 TabBar：5 核心 + 管理 入口 -->
        <div v-if="isNarrow" class="h5-tabbar">
          <button v-for="t in primaryTabs" :key="t.key" class="h5-tab" :class="{ active: nav.tab===t.key }" @click="nav.switchTab(t.key)">
            <span class="h5-tab-icon"><AppIcon :name="t.icon || t.key" :size="20" /></span>
            <span class="h5-tab-label">{{ t.label }}</span>
          </button>
          <button class="h5-tab" :class="{ active: isAdminTab }" @click="showAdmin = !showAdmin">
            <span class="h5-tab-icon"><AppIcon name="sliders" :size="20" /></span>
            <span class="h5-tab-label">管理</span>
          </button>
        </div>

        <!-- H5 管理抽屉 -->
        <div v-if="isNarrow && showAdmin" class="admin-sheet-mask" @click="showAdmin = false">
          <div class="admin-sheet" @click.stop>
            <div class="admin-sheet-title">管理</div>
            <div class="admin-sheet-grid">
              <button v-for="t in adminTabs" :key="t.key" class="admin-sheet-item" :class="{ active: nav.tab===t.key }" @click="nav.switchTab(t.key); showAdmin = false">
                <span class="admin-sheet-icon"><AppIcon :name="t.icon || t.key" :size="16" /></span>
                <span>{{ t.label }}</span>
              </button>
            </div>
            <div v-if="backendTabs.length" class="admin-sheet-title" style="margin-top:12px">后台管理</div>
            <div v-if="backendTabs.length" class="admin-sheet-grid">
              <button v-for="t in backendTabs" :key="t.key" class="admin-sheet-item" :class="{ active: nav.tab===t.key }" @click="nav.switchTab(t.key); showAdmin = false">
                <span class="admin-sheet-icon"><AppIcon :name="t.icon || t.key" :size="16" /></span>
                <span>{{ t.label }}</span>
              </button>
            </div>
            <button class="admin-sheet-close" @click="showAdmin = false">关闭</button>
          </div>
        </div>
      </div>
      <!-- 新版本提示：构建哈希变了（后端 /api/version）才出现 -->
      <div v-if="updateReady" class="app-update" role="status">
        <span>页面有新版本</span>
        <n-button size="tiny" type="primary" @click="reloadNow">刷新</n-button>
      </div>
      <FeishuBindModal v-if="!showLogin && !showChangePassword"
                       :show="showFeishuBind"
                       :bound="!!auth.user?.feishu_bound"
                       @close="showFeishuBind = false"
                       @changed="afterFeishuChange" />
      <PersonalSettingsModal v-if="!showLogin && !showChangePassword"
                             :show="showPersonalSettings"
                             @close="showPersonalSettings = false" />
    </n-message-provider>
    </n-dialog-provider>
  </n-config-provider>
</template>

<script setup>
import { computed, ref, h, onMounted, onUnmounted, watch, watchEffect } from 'vue'
import { NConfigProvider, NMessageProvider, NDialogProvider, NButton, NDropdown } from 'naive-ui'
import axios from 'axios'
import { startVersionWatch, canAutoReload } from './utils/version'
import { useAuthStore } from './stores/auth'
import { useNavStore } from './stores/nav'
import { useThemeStore } from './stores/theme'
import { useViewport } from './utils/viewport'
import AppIcon from './components/AppIcon.vue'

import { connectWebSocket, disconnectWebSocket, wsState, addWsListener } from './utils/ws'

const theme = useThemeStore()
const auth = useAuthStore()
const nav = useNavStore()
const wsConnected = ref(false)
// ── 风控告警 → Chrome 通知（step3）──
function notifKey() { return 'notif_enabled:' + (auth.user?.id || auth.username || 'anon') }
const notifEnabled = ref(localStorage.getItem(notifKey()) === '1')
watch(() => auth.user?.id, () => { notifEnabled.value = localStorage.getItem(notifKey()) === '1' })
const notifHint = computed(() => notifEnabled.value ? '风控/盘中提醒/AI事件 Chrome 通知已开启，点击关闭'
                                      : ('开启风控/盘中提醒/AI事件 Chrome 通知' + (typeof Notification !== 'undefined' && Notification.permission === 'denied' ? '（浏览器已禁止，请在地址栏设置中放行）' : '')))
function toggleNotif() {
  if (notifEnabled.value) {
    notifEnabled.value = false
    localStorage.setItem(notifKey(), '0')
    return
  }
  if (typeof Notification === 'undefined') { return }
  if (Notification.permission === 'granted') {
    notifEnabled.value = true
    localStorage.setItem(notifKey(), '1')
    new Notification('K道 提醒已开启', { body: '止损/回撤/盘中异动/AI事件解读将实时推送' })
  } else {
    Notification.requestPermission().then(p => {
      if (p === 'granted') {
        notifEnabled.value = true
        localStorage.setItem(notifKey(), '1')
        new Notification('K道 提醒已开启', { body: '止损/回撤/盘中异动/AI事件解读将实时推送' })
      }
    })
  }
}
addWsListener(data => {
  if (data && data.type === 'risk_alert' && notifEnabled.value
      && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
    for (const a of (data.alerts || [])) {
      const kind = String(a.kind || '')
      const isMarket = kind.startsWith('mk')          // 盘面异动（design/13 批次三）
      const isIntraday = kind.startsWith('it')
      const n = new Notification(
        `${isMarket ? '盘面异动' : isIntraday ? '盘中提醒' : '风控告警'}：${a.title}`,
        { body: a.body || '', tag: 'risk-' + a.id })
      n.onclick = () => {
        window.focus()
        if (isMarket) {
          // 进实时页并直接滚到「今日盘面异动」（决策线的今日异动卡）；已在实时页也能再次触发
          nav.rtFocus = 'market'
          nav.switchTab('rt')
        }
        else if (isIntraday && a.stock_code) nav.showDetail(a.stock_code)
        else nav.switchTab('x')
        n.close()
      }
    }
  }
  // 事件 AI 解读完成 → Chrome 通知；点击直达个股详情（详情页同时会自动展开 AI 卡）
  if (data && data.type === 'intraday_ai' && notifEnabled.value
      && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
    for (const ev of (data.events || [])) {
      const ok = ev.status === 'done' && ev.result?.ok
      const name = ok ? (ev.result.name || ev.stock_code) : ev.stock_code
      const body = ok ? (ev.result.summary || '') : (ev.error || 'AI 解读失败')
      const n = new Notification(ok ? `盘中AI · ${name}` : `盘中AI · ${name}（失败）`,
        { body: String(body).slice(0, 120), tag: 'ai-' + ev.id })
      n.onclick = () => {
        window.focus()
        if (ev.stock_code) nav.showDetail(ev.stock_code)
        n.close()
      }
    }
  }
})

onMounted(async () => {
  if (auth.token) {
    try {
      await auth.refreshMe()
    } catch (e) {
      // 只有明确的鉴权失败才登出；网络抖动/5xx 保留本地登录态，避免刷新即被踢
      if ([401, 403].includes(e.response?.status)) auth.logout()
    }
  }
  if (auth.token) connectWebSocket()
  theme.startAutoTimer()
  setInterval(() => { wsConnected.value = wsState.connected }, 1000)
})

watch(() => auth.token, (t) => {
  if (t) connectWebSocket()
  else disconnectWebSocket()
})
import LoginView from './components/LoginView.vue'
import ChangePasswordView from './components/ChangePasswordView.vue'
import FeishuBindModal from './components/FeishuBindModal.vue'
import PersonalSettingsModal from './components/PersonalSettingsModal.vue'
import PortfolioView from './components/PortfolioView.vue'
import TradeReview from './components/TradeReview.vue'
import SignalsView from './components/SignalsView.vue'
import TreemapView from './components/TreemapView.vue'
import StocksView from './components/StocksView.vue'
import StockFundView from './components/StockFundView.vue'
import NewsView from './components/NewsView.vue'
import AgentView from './components/AgentView.vue'
import BondView from './components/BondView.vue'
import MarketView from './components/MarketView.vue'
import RealtimeView from './components/RealtimeView.vue'
import BondDetailView from './components/BondDetailView.vue'
import DetailView from './components/DetailView.vue'
import StatusView from './components/StatusView.vue'

import ModelView from './components/ModelView.vue'
import FunctionView from './components/FunctionView.vue'
import FeatureView from './components/FeatureView.vue'
import DbExplorerView from './components/DbExplorerView.vue'
import FeatureDetail from './components/FeatureDetail.vue'
import DagFlowEdit from './components/DagFlowEdit.vue'
import FlowLogView from './components/FlowLogView.vue'
import FlowRunView from './components/FlowRunView.vue'
import AdminUsersView from './components/AdminUsersView.vue'
import AdminRolesView from './components/AdminRolesView.vue'
import AdminAuditView from './components/AdminAuditView.vue'
import ExtApiView from './components/ExtApiView.vue'
import AdminSettingsView from './components/AdminSettingsView.vue'
import SupportView from './components/SupportView.vue'

// ── 响应式视口 + 导航定义 ──
const { isNarrow } = useViewport()
const showAdmin = ref(false)
const now = ref(new Date())
function fmtHeaderDate(d) {
  const ymd = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  return ymd + ' 周' + '日一二三四五六'[d.getDay()]
}
const headerDateLabel = ref('—')
let clockTimer = null
const marketStatus = computed(() => {
  const d = now.value
  const day = d.getDay()
  const mins = d.getHours() * 60 + d.getMinutes()
  if (day === 0 || day === 6) return '沪深 已收盘'
  if ((mins >= 570 && mins < 690) || (mins >= 780 && mins < 900)) return '沪深 交易中'
  if (mins < 570) return '沪深 未开盘'
  return '沪深 已收盘'
})



const allPrimaryTabs = [
  { key: 'p', label: '持仓', perm: 'portfolio.position.view' },
  // 实时（盘中作战台，design/14）：盘中按「环境 → 持仓 → 机会」用的页面，紧跟持仓
  { key: 'rt', label: '实时', icon: 'rt', perm: 'research.realtime.view' },
  { key: 'k', label: '大盘', icon: 'activity', perm: 'research.market.view' },
  { key: 'm', label: '选股', perm: 'research.treemap.view' },
  { key: 's', label: '信号', perm: 'research.signal.view' },
  { key: 'l', label: '个股', icon: 'filter', perm: 'research.stock.view' },
  { key: 'b', label: '可转债', icon: 'bond', perm: 'research.cb.view' },
  { key: 'n', label: '资讯', icon: 'n', perm: 'research.news.view' },
  { key: 'i', label: '问答', icon: 'compass', perm: 'agent.use' },
  { key: 'x', label: '状态', perm: 'system.status.view' },
]
const allAdminTabs = [
  { key: 'a', label: '模型', perm: 'model.view' },
  { key: 'f', label: '函数', perm: 'function.view' },
  { key: 'e', label: '特征', perm: 'feature.view' },
  { key: 'g', label: 'DAG', perm: 'dag.view' },
  { key: 'w', label: '数据', perm: 'system.dbexplorer.view' },
]
const allBackendTabs = [
  { key: 'y', label: '用户', icon: 'user', perm: 'system.user.manage' },
  { key: 'z', label: '角色权限', icon: 'shield', perm: 'system.role.manage' },
  { key: 'h', label: '审计', icon: 'file-text', perm: 'system.audit.view' },
  { key: 'ea', label: '外部接口', icon: 'link', perm: 'system.extapi.view' },
  { key: 'o', label: '系统设置', icon: 'sliders', perm: 'system.settings.view' },
  { key: 'j', label: '支持', icon: 'shield', perm: 'admin.support.view' },
]
// 二级/详情页没有左侧一级 tab，直链也必须校验底层权限，避免深链绕过菜单隐藏
const subTabPerms = {
  d: 'research.stock.view',   // 个股详情
  c: 'research.cb.view',      // 可转债详情
  v: 'feature.view',          // 特征详情
  q: 'dag.view',              // DAG 运行日志
  r: 'dag.view',              // DAG 流程查看
  t: 'portfolio.trades.view', // 交易复盘
}
const primaryTabs = computed(() => allPrimaryTabs.filter(t => auth.can(t.perm)))
const adminTabs = computed(() => allAdminTabs.filter(t => auth.can(t.perm)))
const backendTabs = computed(() => allBackendTabs.filter(t => auth.can(t.perm)))
const isAdminTab = computed(() => [...allAdminTabs, ...allBackendTabs].some(t => t.key === nav.tab))

function canAccessTab(key) {
  const t = [...allPrimaryTabs, ...allAdminTabs, ...allBackendTabs].find(x => x.key === key)
  if (t) return auth.can(t.perm)
  const subPerm = subTabPerms[key]
  return !subPerm || auth.can(subPerm)
}
function firstAllowedTab() {
  const t = [...allPrimaryTabs, ...allAdminTabs, ...allBackendTabs].find(x => auth.can(x.perm))
  return t ? t.key : 'p'
}
watch([() => nav.tab, () => auth.permissions, () => auth.roles], () => {
  if (auth.token && !canAccessTab(nav.tab)) nav.switchTab(firstAllowedTab())
}, { deep: false, flush: 'sync' })

// 全局主题：品牌红 = 上涨红；绿色只表示下跌
const themeOverrides = computed(() => {
  const dark = theme.isDark
  const primary = dark ? '#ff7a85' : '#c22b3f'
  const primaryHover = dark ? '#ff9aa2' : '#a82033'
  const primaryPressed = dark ? '#ff6b7a' : '#8f1a2b'
  const primaryInk = dark ? '#1a0d10' : '#ffffff'
  const overrides = {
    common: {
      primaryColor: primary,
      primaryColorHover: primaryHover,
      primaryColorPressed: primaryPressed,
      primaryColorSuppl: primary,
      successColor: dark ? '#a6abb3' : '#5b6068',
      successColorHover: dark ? '#bcc1c8' : '#4a4f56',
      successColorPressed: dark ? '#8b9199' : '#3a3f45',
      warningColor: dark ? '#f2b64c' : '#8a5a00',
      warningColorHover: dark ? '#ffc76b' : '#6f4900',
      warningColorPressed: dark ? '#e0a53b' : '#553800',
      errorColor: primary,
      errorColorHover: primaryHover,
      errorColorPressed: primaryPressed,
      infoColor: dark ? '#a6abb3' : '#5b6068',
      infoColorHover: dark ? '#bcc1c8' : '#4a4f56',
      infoColorPressed: dark ? '#8b9199' : '#3a3f45',
      borderRadius: '4px',
      borderRadiusSmall: '4px',
      fontFamily: '"Inter", "Segoe UI Variable", "Segoe UI", -apple-system, "PingFang SC", "Noto Sans SC", "Source Han Sans SC", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif',
    },
    Button: {
      textColorPrimary: primaryInk,
      textColorHoverPrimary: primaryInk,
      textColorPressedPrimary: primaryInk,
      textColorFocusPrimary: primaryInk,
      heightTiny: '28px',
      heightSmall: '32px',
      fontSizeTiny: '12px',
      fontSizeSmall: '13px',
    },
    Input: { heightTiny: '28px', heightSmall: '32px', fontSizeTiny: '12px', fontSizeSmall: '13px' },
    Select: { heightTiny: '28px', heightSmall: '32px', fontSizeTiny: '12px', fontSizeSmall: '13px' },
    InternalSelection: { heightTiny: '28px', heightSmall: '32px', fontSizeTiny: '12px', fontSizeSmall: '13px' },
    DatePicker: { heightTiny: '28px', heightSmall: '32px', fontSizeTiny: '12px', fontSizeSmall: '13px' },
  }
  if (isNarrow.value) {
    Object.assign(overrides.Button, { heightTiny: '32px', heightSmall: '36px', heightMedium: '40px', fontSizeTiny: '12px', fontSizeSmall: '13px' })
    overrides.Input = { heightTiny: '32px', heightSmall: '36px', fontSizeTiny: '12px', fontSizeSmall: '13px' }
    overrides.Select = { heightTiny: '32px', heightSmall: '36px', fontSizeTiny: '12px', fontSizeSmall: '13px' }
    overrides.InternalSelection = { heightTiny: '32px', heightSmall: '36px', fontSizeTiny: '12px', fontSizeSmall: '13px' }
    overrides.DatePicker = { heightTiny: '32px', heightSmall: '36px', fontSizeTiny: '12px', fontSizeSmall: '13px' }
  }
  return overrides
})

// 主题落到 <html>：登录页、Teleport 到 body 的弹窗/下拉/提示都要能读到 --c-*
// （只挂在 .app-root 上时，n-modal 等传送到 body 的内容拿不到变量）
watchEffect(() => {
  const el = document.documentElement
  el.dataset.theme = theme.isDark ? 'dark' : 'light'
  for (const [k, v] of Object.entries(theme.colors)) {
    el.style.setProperty('--c-' + k.replace(/[A-Z]/g, m => '-' + m.toLowerCase()), v)
  }
})

// 关闭管理抽屉：切到非管理 tab 时收起
watch(() => nav.tab, (t) => {
  if (![...adminTabs.value, ...backendTabs.value].some(x => x.key === t)) showAdmin.value = false
})

const showFeishuBind = ref(false)
const showPersonalSettings = ref(false)
const userOptions = [
  { label: '个人设置', key: 'personal' },
  { label: '绑定飞书', key: 'feishu' },
  { label: '修改密码', key: 'password' },
  { label: '退出登录', key: 'logout' }
]
function handleUserMenu(key) {
  if (key === 'logout') {
    auth.logout()
  } else if (key === 'password') {
    showChangePassword.value = true
  } else if (key === 'feishu') {
    showFeishuBind.value = true
  } else if (key === 'personal') {
    showPersonalSettings.value = true
  }
}
function afterFeishuChange() {
  auth.refreshMe().catch(() => {})
}
// ── 版本自检：构建哈希变化 → 自动/提示刷新（解决"总看到上一版"）──
const updateReady = ref(false)
let stopVersionWatch = null
function reloadNow() { location.reload() }
onMounted(() => {
  clockTimer = setInterval(() => { now.value = new Date() }, 60000)
  stopVersionWatch = startVersionWatch({
    onUpdate: () => {
      if (canAutoReload()) { location.reload(); return }
      updateReady.value = true
    },
  })
})
onUnmounted(() => {
  if (stopVersionWatch) stopVersionWatch()
  if (clockTimer) clearInterval(clockTimer)
})

const showLogin = computed(() => !auth.token)
const forceChangePassword = ref(false)
const showChangePassword = computed(() => auth.token && (auth.mustChangePassword || forceChangePassword.value))

function afterPasswordChange() {
  forceChangePassword.value = false
  auth.refreshMe().catch(() => {})
  connectWebSocket()
}

watch(showLogin, (v) => {
  if (v) document.title = '登录 - K道'
})

const pageMeta = computed(() => ({
  p: { title: '持仓', sub: '账户与持仓' },
  rt: { title: '实时', sub: '盘中作战台：先看盘面，再管持仓，后找机会' },
  k: { title: '大盘', sub: '指数走势、估值与全市场资金' },
  t: { title: '交易复盘', sub: '交割单、行为画像与纪律闸门' },
  m: { title: '选股', sub: '全市场市值分布' },
  s: { title: '信号', sub: '模型信号与模拟交易' },
  l: { title: '个股', sub: '全市场个股列表' },
  b: { title: '可转债', sub: '价格、溢价、双低与策略池' },
  n: { title: '资讯', sub: '快讯、公告与研报' },
  i: { title: '问答', sub: '站内数据问答' },
  x: { title: '状态', sub: '数据与系统状态' },
  a: { title: '模型', sub: '版本、训练与评估' },
  f: { title: '函数', sub: 'KEPL 算子注册表' },
  e: { title: '特征', sub: '特征库与 IC 体检' },
  g: { title: 'DAG', sub: '流程编排与执行' },
  w: { title: '数据', sub: '数据库浏览' },
  u: { title: '证券主档', sub: '个股 / 指数 / ETF' },
  y: { title: '用户', sub: '账号、角色与支持会话' },
  z: { title: '角色权限', sub: '角色模板与功能节点' },
  h: { title: '审计', sub: '操作与权限变更留痕' },
  ea: { title: '外部接口', sub: '外部数据源接口目录与调用日志' },
  o: { title: '系统设置', sub: '全局策略、LLM 与配额' },
  j: { title: '支持', sub: '跨用户只读支持会话' },
}[nav.tab] || null))

const titleMap = {
  p: '持仓 - K道',
  rt: '实时 - K道',
  k: '大盘 - K道',
  t: '交易复盘 - K道',
  m: '选股 - 市值 - K道',
  s: '买点信号 - K道',
  l: '个股列表 - K道',
  b: '可转债 - K道',
  c: '可转债详情 - K道',
  n: '新闻资讯 - K道',
  d: '个股详情 - K道',
  x: '数据状态 - K道',
  a: '模型管理 - K道',
  f: '函数管理 - K道',
  e: '特征管理 - K道',
  g: 'DAG 流程 - K道',
  y: '用户管理 - K道',
  z: '角色权限 - K道',
  h: '审计 - K道',
  ea: '外部接口 - K道',
  j: '支持模式 - K道',
  o: '系统设置 - K道',
}

// tab 变化时更新页面标题
watch(() => nav.tab, (t) => {
  if (t === 'd') {
    document.title = (nav.dcode ? nav.dcode + ' - ' : '') + '个股详情 - K道'
  } else if (t === 'c') {
    document.title = (nav.bondCode ? nav.bondCode + ' - ' : '') + '可转债详情 - K道'
  } else {
    document.title = titleMap[t] || 'K道'
  }
}, { immediate: true })

if (!showLogin.value) {
  setTimeout(async () => {
    try {
      const r = await axios.get(window.location.origin + '/api/data_status')
      if (r.data.overview && r.data.overview.latest_date) {
        const latest = r.data.overview.latest_date
        headerDateLabel.value = fmtHeaderDate(new Date(latest + 'T00:00:00'))
      }
    } catch(e) {}
  }, 200)
}
</script>

<style>
/* 新版本提示条（右下角悬浮，不遮挡主内容） */
.app-update { position: fixed; right: 16px; bottom: 16px; z-index: 3000; display: flex;
  align-items: center; gap: 10px; padding: 8px 12px; font-size: 12px; color: var(--c-text);
  background: var(--c-card-bg); border: 1px solid color-mix(in srgb, var(--c-up) 45%, transparent); border-radius: var(--radius);
  box-shadow: 0 4px 16px var(--c-shadow-color); }

.app-root { height: 100vh; height: 100dvh; display: flex; flex-direction: column; overflow: hidden; }
/* 组合按钮：合并组内圆角与边框（naive ButtonGroup 子按钮圆角样式未生效，全局兜底） */
.n-button-group { display: inline-flex; gap: 2px; padding: 0; background: var(--surface-2); border-radius: 4px; }
.n-button-group .n-button__border, .n-button-group .n-button__state-border { display: none !important; }
.n-button-group > .n-button { border-radius: 4px !important; border: 0 !important; margin: 0 !important; }
.n-button-group > .n-button:not(.n-button--primary-type) { background: transparent !important; }

/* 数字防跳动：全站表格与统计值统一等宽数字 */
.app-root .n-data-table td, .app-root .n-data-table th { font-variant-numeric: tabular-nums; }
.app-root .stat-value, .app-root .num { font-variant-numeric: tabular-nums; }

/* ═══ 全站数据表规范：单元格不换行（长文本省略号，横向滚动看全量） ═══ */
.n-data-table-td, .n-data-table-th { white-space: nowrap; }
.n-data-table-td { overflow: hidden; text-overflow: ellipsis; }
/* H5：左侧最多固定一列 —— 第一个固定列保持 sticky（offset 恒为 0），其余固定列退回普通定位 */
@media (max-width: 768px) {
  .n-data-table-td--fixed-left ~ .n-data-table-td--fixed-left,
  .n-data-table-th--fixed-left ~ .n-data-table-th--fixed-left { position: static !important; }
}
.page-titlebar { display: flex; align-items: flex-end; gap: 12px; margin: 2px 0 16px; flex-shrink: 0; }
.page-titlebar h1 { margin: 0; font-size: 24px; line-height: 1.2; font-weight: 600; letter-spacing: -0.015em; color: var(--c-text); text-wrap: balance; }
.page-titlebar span { margin-bottom: 3px; font-size: 12px; color: var(--c-text-dim); }
@media (max-width: 768px) {
  .page-titlebar { margin: 0 0 12px; }
  .page-titlebar h1 { font-size: 19px; }
  .page-titlebar span { display: none; }
}

.app-header { display: flex; align-items: center; justify-content: space-between; background: var(--c-bg-header); border-bottom: 1px solid var(--c-border); padding: 0 24px; height: 56px; }
.app-header-left { display: flex; align-items: center; gap: 12px; min-width: 0; }
.brand { font-size: 17px; font-weight: 600; letter-spacing: -0.01em; color: var(--c-text); display: flex; align-items: center; gap: 8px; white-space: nowrap; flex-shrink: 0; }
.brand-mark { width: 4px; height: 20px; border-radius: var(--radius-sm); background: var(--c-accent); display: inline-block; }
.header-sep { width: 1px; height: 12px; background: var(--c-border); }
.header-date { font-size: 12px; color: var(--c-text-dim); white-space: nowrap; }
.market-status { font-size: 12px; color: var(--c-text-dim); white-space: nowrap; }
.app-header-right { display: flex; align-items: center; gap: 6px; }
.header-icon-btn { width: 32px; height: 32px; display: inline-flex; align-items: center; justify-content: center; border: 1px solid transparent; border-radius: 4px; background: transparent; color: var(--c-text-dim); cursor: pointer; text-decoration: none; }
.header-icon-btn:hover { background: var(--c-card-bg-hover); color: var(--c-text); }
.user-chip { height: 32px; padding: 0 10px; font-size: 12px; color: var(--c-text); cursor: pointer; white-space: nowrap; display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--c-border); border-radius: 4px; background: var(--c-bg-header); }
.user-chip:hover { background: var(--c-card-bg-hover); }
.user-chip .nav-svg { margin-right: 4px; flex-shrink: 0; }
.ws-info { font-size: 12px; display: flex; align-items: center; gap: 4px; white-space: nowrap; color: var(--c-text-dim); }
.ws-info .ws-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: var(--c-error); }
.ws-info.ok { color: var(--c-text-dim); }
.ws-info.ok .ws-dot { background: var(--c-accent); }

.app-nav { display: flex; align-items: stretch; gap: 0; padding: 0 20px; height: 46px; border-bottom: 1px solid var(--c-border); background: var(--c-bg-header); overflow-x: auto; flex-wrap: nowrap; -webkit-overflow-scrolling: touch; scrollbar-width: none; }
.app-nav::-webkit-scrollbar { display: none; }
.app-nav .n-button { flex-shrink: 0; height: 46px !important; border: 0 !important; border-radius: 0 !important; background: transparent !important; box-shadow: none !important; padding: 0 12px !important; color: var(--c-text-dim) !important; font-size: 13px !important; font-weight: 500 !important; position: relative; }
.app-nav .n-button:hover { color: var(--c-text) !important; background: transparent !important; }
.app-nav .n-button--primary-type { color: var(--c-accent) !important; font-weight: 600 !important; }
.app-nav .n-button--primary-type::after { content: ""; position: absolute; left: 12px; right: 12px; bottom: 0; height: 2px; border-radius: 1px; background: var(--c-accent); }
.app-nav .n-button .n-button__border, .app-nav .n-button .n-button__state-border { display: none !important; }
.app-nav .n-button:focus-visible { outline: 2px solid var(--c-accent) !important; outline-offset: -4px !important; border-radius: var(--radius-sm) !important; }
.app-nav .n-button .n-base-wave, .n-button-group .n-button .n-base-wave { display: none !important; }
.app-nav .n-button .nav-svg { margin-right: 6px; }
.nav-divider { width: 1px; height: 18px; background: var(--c-border); margin: auto 10px; flex-shrink: 0; }

.main-content { flex: 1; overflow-y: auto; padding: 6px 16px; display: flex; flex-direction: column; -webkit-overflow-scrolling: touch; overscroll-behavior: contain; }
.main-content.narrow { padding: 6px 10px calc(64px + env(safe-area-inset-bottom)); }

/* 整页列表统一布局：根节点填满 main-content（自动随视口高度变化，无需 JS 重算），
   筛选区/分页器固定，n-data-table 加 flex-height + .fill-table 内部滚动，分页器始终一屏可见 */
.page-fill { flex: 1; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.fill-table { flex: 1; min-height: 0; }
.page-fill .no-shrink { flex-shrink: 0; }
/* page-fill 是列向 flex，直接子元素默认被 align-items:stretch 拉成整条通栏：
   行内控件（裸按钮/开关等）必须显式收起；工具行用 display:flex 的 div 包住则天然对齐 */
.page-fill .self-start { align-self: flex-start; }

/* 弹窗统一宽度兜底：固定宽度卡片在窄屏不超出视口（可滚动查看） */
@media (max-width: 768px) {
  .n-modal-container .n-card { max-width: 92vw !important; }
  .n-modal .n-card { max-width: 92vw !important; }
}

/* 中间断点：769~1100px 导航只留图标（10 按钮放不下），标题 tooltip 兜底 */
@media (min-width: 769px) and (max-width: 1100px) {
  .app-nav .nav-label { display: none; }
}

/* H5 底部 TabBar：核心 tab 增至 10 个（含实时）后窄屏放不下，改为可横滑（不换行、不挤压标签） */
.h5-tabbar { position: fixed; left: 0; right: 0; bottom: 0; z-index: 100; display: flex; height: 58px; padding-bottom: env(safe-area-inset-bottom); background: var(--c-bg-header); border-top: 1px solid var(--c-border); overflow-x: auto; overflow-y: hidden; -webkit-overflow-scrolling: touch; scrollbar-width: none; }
.h5-tabbar::-webkit-scrollbar { display: none; }
.h5-tab { flex: 1 0 60px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px; background: none; border: none; padding: 0; margin: 0; cursor: pointer; color: var(--c-text-dim); min-width: 0; white-space: nowrap; }
.h5-tab-icon { font-size: 18px; line-height: 1; display: flex; align-items: center; justify-content: center; }
.h5-tab-label { font-size: var(--text-meta); line-height: 1.2; }
.h5-tab.active { color: var(--c-accent); }
.h5-tab.active .h5-tab-label { font-weight: 600; }

/* H5 管理抽屉 */
.admin-sheet-mask { position: fixed; inset: 0; z-index: 120; background: var(--c-scrim); display: flex; align-items: flex-end; }
.admin-sheet { width: 100%; background: var(--c-bg-header); border-radius: var(--radius) var(--radius) 0 0; padding: 16px 16px calc(16px + env(safe-area-inset-bottom)); box-shadow: 0 -4px 20px var(--c-shadow-color); }
.admin-sheet-title { font-size: 13px; font-weight: 600; color: var(--c-text); text-align: center; margin-bottom: 12px; }
.admin-sheet-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 12px; }
.admin-sheet-item { display: flex; align-items: center; justify-content: center; gap: 6px; padding: 12px 0; border-radius: var(--radius); background: var(--c-card-bg); border: 1px solid var(--c-border); color: var(--c-text); font-size: 13px; cursor: pointer; }
.admin-sheet-item.active { color: var(--c-accent); border-color: var(--c-accent); background: var(--c-accent-weak); }
.admin-sheet-icon { font-size: 18px; display: flex; align-items: center; }
.admin-sheet-close { width: 100%; padding: 12px 0; border-radius: var(--radius); background: var(--c-card-bg); border: 1px solid var(--c-border); color: var(--c-text-dim); font-size: 13px; cursor: pointer; }

@media (max-width: 768px) {
  .app-root { --h5-tabbar-h: 80px; }  /* 底部 TabBar(52px)+safe-area 供页面图高扣减 */
  .app-header { padding: 0 12px; }
  .app-header-left { gap: 8px; min-width: 0; overflow: hidden; }
  .app-header-right { gap: 2px; }
  .brand { font-size: 16px; gap: 6px; }
  .brand-mark { height: 18px; }
  .header-date { font-size: var(--text-meta); overflow: hidden; text-overflow: ellipsis; }
  .market-status, .header-sep, .notif-btn, .ws-text { display: none; }
  .user-name { display: none; }
  .user-chip { padding: 0 8px; }
}
</style>
