<template>
  <div style="padding:12px 16px;display:flex;flex-direction:column;gap:10px;flex:1;min-height:0">
    <n-tabs v-model:value="tab" type="line" size="small" style="flex:1;min-height:0;display:flex;flex-direction:column">
      <!-- ── 接口目录 ── -->
      <n-tab-pane name="catalog" tab="接口目录" style="flex:1;min-height:0;display:flex;flex-direction:column">
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px">
          <n-select v-model:value="catVendor" size="small" placeholder="全部厂商" style="width:150px"
                    :options="vendorOptions" clearable />
          <n-select v-model:value="catCategory" size="small" placeholder="全部类型" style="width:150px"
                    :options="categoryOptions" clearable />
          <span style="font-size:12px;color:var(--c-text-2)">{{ filteredCatalog.length }} 个接口 · 统计为近 7 天调用 · 点击行查看该接口调用日志</span>
          <n-button size="tiny" quaternary @click="loadCatalog" :loading="catLoading">刷新</n-button>
        </div>
        <n-data-table :columns="catColumns" :data="filteredCatalog" :loading="catLoading" size="small"
                      :bordered="false" :row-key="r => r.vendor + '.' + r.api"
                      :row-props="catRowProps"
                      :max-height="tableMax" scroll-x="980" />
      </n-tab-pane>

      <!-- ── 调用日志 ── -->
      <n-tab-pane name="logs" tab="调用日志" style="flex:1;min-height:0;display:flex;flex-direction:column">
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px">
          <n-select v-model:value="logVendor" size="small" placeholder="全部厂商" style="width:140px"
                    :options="vendorOptions" clearable @update:value="logApi = null" />
          <n-select v-model:value="logApi" size="small" placeholder="全部接口" style="width:190px"
                    :options="logApiOptions" clearable filterable />
          <n-select v-model:value="logOk" size="small" placeholder="全部状态" style="width:110px"
                    :options="okOptions" clearable />
          <n-input v-model:value="logQ" size="small" placeholder="关键字（接口/调用方/错误/参数）" style="width:220px" clearable
                   @keyup.enter="loadLogs" />
          <n-button size="small" type="primary" @click="loadLogs" :loading="logLoading">查询</n-button>
        </div>
        <n-data-table :columns="logColumns" :data="logRows" :loading="logLoading" size="small"
                      :bordered="false" :row-key="r => r.id"
                      :max-height="tableMax" scroll-x="980" />
        <ListPagination :total="logTotal" :page="logPage" :page-size="logPageSize"
                        @change="(p) => { logPage = p || 1; loadLogs() }" />
      </n-tab-pane>
    </n-tabs>

    <n-modal v-model:show="showDetail" preset="card" title="调用详情" style="width:720px;max-width:92vw"
             :segmented="{ content: true }">
      <pre style="white-space:pre-wrap;word-break:break-all;font-size:12px;color:var(--c-text)">{{ detailText }}</pre>
    </n-modal>
  </div>
</template>

<script setup>
import { computed, h, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import { NButton, NInput, NModal, NSelect, NTabPane, NTabs, NDataTable, NTag, useMessage } from 'naive-ui'
import ListPagination from './ListPagination.vue'

const message = useMessage()
const tableMax = ref(window.innerHeight - 240)

// ── 目录 ──
const tab = ref('catalog')
const catalog = ref([])
const vendors = ref({})
const categories = ref({})
const catVendor = ref(null)
const catCategory = ref(null)
const catLoading = ref(false)

const vendorOptions = computed(() =>
  Object.entries(vendors.value).map(([k, v]) => ({ label: `${v} (${k})`, value: k })))
const categoryOptions = computed(() =>
  Object.entries(categories.value).map(([k, v]) => ({ label: v, value: k })))
const filteredCatalog = computed(() =>
  catalog.value.filter(e =>
    (!catVendor.value || e.vendor === catVendor.value) &&
    (!catCategory.value || e.category === catCategory.value)))

const catColumns = [
  { title: '厂商', key: 'vendor', width: 122, render: r => h(NTag, { size: 'small', bordered: false }, () => vendors.value[r.vendor] || r.vendor) },
  { title: '接口', key: 'api', width: 150, className: 'nowrap-cell' },
  { title: '类型', key: 'category', width: 100, render: r => categories.value[r.category] || r.category },
  { title: '名称', key: 'name', width: 130 },
  { title: '说明', key: 'desc', minWidth: 200, ellipsis: { tooltip: true } },
  { title: '24h', key: 'calls_24h', width: 70, align: 'right', render: r => (r.calls_24h ?? 0).toLocaleString() },
  { title: '7d', key: 'calls_7d', width: 80, align: 'right', render: r => (r.calls_7d ?? 0).toLocaleString() },
  { title: '7d错误', key: 'errors_7d', width: 80, align: 'right',
    render: r => r.errors_7d ? h('span', { style: 'color:var(--c-down)' }, String(r.errors_7d)) : '0' },
  { title: '最近调用', key: 'last_call_at', width: 150, render: r => r.last_call_at || '—' },
]

// 目录行点击 → 跳日志页并带上该接口筛选（catRowProps 渲染期才执行，jumpToLogs 函数声明已提升）
const catRowProps = (r) => ({
  style: 'cursor:pointer',
  title: '点击查看该接口的调用日志',
  onClick: () => jumpToLogs(r),
})

function jumpToLogs(r) {
  tab.value = 'logs'
  logVendor.value = r.vendor
  logApi.value = r.api
  logOk.value = null
  logQ.value = ''
  logPage.value = 1
  logLoaded.value = true
  loadLogs()
}

async function loadCatalog() {
  catLoading.value = true
  try {
    const r = await axios.get('/api/ext_api/catalog')
    vendors.value = r.data.vendors || {}
    categories.value = r.data.categories || {}
    catalog.value = r.data.entries || []
  } catch (e) {
    message.error(e.response?.data?.detail || '加载接口目录失败')
  } finally { catLoading.value = false }
}

// ── 调用日志 ──
const logVendor = ref(null)
const logApi = ref(null)
const logOk = ref(null)
const logQ = ref('')
const logRows = ref([])
const logTotal = ref(0)
const logPage = ref(1)
const logPageSize = 50
const logLoading = ref(false)
const showDetail = ref(false)
const detailText = ref('')

const okOptions = [
  { label: '成功', value: true },
  { label: '失败', value: false },
]
const logApiOptions = computed(() => {
  const pool = catalog.value.filter(e => !logVendor.value || e.vendor === logVendor.value)
  return pool.map(e => ({ label: `${e.vendor}.${e.api}`, value: e.api }))
})

const logColumns = [
  { title: '时间', key: 'created_at', width: 150, fixed: 'left', className: 'nowrap-cell' },
  { title: '厂商', key: 'vendor', width: 95, render: r => h(NTag, { size: 'small', bordered: false }, () => vendors.value[r.vendor] || r.vendor) },
  { title: '接口', key: 'api', width: 150, className: 'nowrap-cell' },
  { title: '状态', key: 'ok', width: 78, render: r => h(NTag, { size: 'small', type: r.ok ? 'success' : 'error', bordered: false }, () => (r.ok ? '成功' : '失败')) },
  { title: '行数', key: 'rows', width: 80, align: 'right', render: r => r.rows == null ? '—' : r.rows.toLocaleString() },
  { title: '耗时', key: 'duration_ms', width: 80, align: 'right', render: r => r.duration_ms == null ? '—' : `${r.duration_ms}ms` },
  { title: '调用方', key: 'source', width: 190, ellipsis: { tooltip: true }, render: r => r.source || '—' },
  { title: '错误', key: 'error', minWidth: 160, ellipsis: { tooltip: true }, render: r => r.error || '—' },
  { title: '操作', key: 'op', width: 84, align: 'center',
    render: r => h(NButton, { size: 'tiny', onClick: () => showRow(r) }, () => '详情') },
]

async function loadLogs() {
  logLoading.value = true
  try {
    const r = await axios.get('/api/ext_api/logs', { params: {
      vendor: logVendor.value || undefined,
      api: logApi.value || undefined,
      ok: logOk.value === null || logOk.value === undefined ? undefined : logOk.value,
      q: logQ.value || undefined,
      page: logPage.value, page_size: logPageSize,
    } })
    logRows.value = r.data.items || []
    logTotal.value = r.data.total || 0
  } catch (e) {
    message.error(e.response?.data?.detail || '加载调用日志失败')
  } finally { logLoading.value = false }
}

function showRow(r) {
  detailText.value = JSON.stringify(r, null, 2)
  showDetail.value = true
}

// 首次切到日志 tab 自动加载（不必手动点查询）
const logLoaded = ref(false)
watch(tab, (v) => {
  if (v === 'logs' && !logLoaded.value) {
    logLoaded.value = true
    loadLogs()
  }
})

onMounted(loadCatalog)
</script>
