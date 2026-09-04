<template>
  <div class="app">
    <!-- 左侧边栏（extraction 同款）：驾驶舱 / 采集源管理 / 任务历史 / 审批管理 -->
    <aside class="sidebar" :class="{ collapsed }">
      <div class="sidebar-resize" @mousedown="startResize"></div>

      <a href="/" class="sidebar-brand" style="text-decoration:none;color:var(--c-text)">
        <span class="logo" v-html="app.icons.octopus"></span>
        <span style="display:flex;flex-direction:column;line-height:1.2;min-width:0">
          <h1>爬虫采集</h1>
          <span style="font-size:10px;color:var(--c-text-muted);letter-spacing:.08em">CRAWLER</span>
        </span>
      </a>

      <nav class="sidebar-nav">
        <div v-for="n in navs" :key="n.route" class="nav-item" :class="{ active: activeNav === n.route }"
             @click="go(n.path)" :title="n.label">
          <span style="display:inline-flex;opacity:.85" v-html="n.icon"></span>
          <span>{{ n.label }}</span>
          <span v-if="n.badge" class="badge">{{ n.badge }}</span>
        </div>
      </nav>

      <div class="sidebar-foot">
        <a href="/" class="foot-link">
          <span v-html="app.icons.dashboard" style="opacity:.75"></span> 返回工作台
        </a>
        <button class="foot-btn" @click="toggleTheme" :title="dark ? '切换浅色模式' : '切换深色模式'">
          <span v-html="dark ? app.icons.sun : app.icons.moon"></span>
          <span>{{ dark ? '浅色' : '深色' }}</span>
        </button>
      </div>

      <div class="sidebar-fold-btn" @click="collapsed = !collapsed" :title="collapsed ? '展开侧栏' : '折叠侧栏'">
        <span class="sidebar-fold-icon" v-html="app.icons.chevronDown"></span>
      </div>
    </aside>

    <!-- 主区 -->
    <main class="main">
      <!-- 驾驶舱自绘区域1（标题+快捷操作栏），隐藏全局 header 避免重复 -->
      <div class="main-header" v-if="ROUTE !== 'dashboard'">
        <div>
          <h2>{{ page.title }}</h2>
          <p>{{ page.sub }}</p>
        </div>
        <div class="header-actions">
          <button v-if="page.secondary" class="btn btn-sm" @click="page.secondary.on">
            <span v-html="app.icons.settings" style="opacity:.75"></span> {{ page.secondary.label }}
          </button>
          <button v-if="page.primary" class="btn btn-primary btn-sm" @click="page.primary.on">
            <span v-html="app.icons.plus"></span> {{ page.primary.label }}
          </button>
        </div>
      </div>

      <div class="main-body crawl-scroll" :class="'rv-' + ROUTE">
        <DashboardView v-if="ROUTE==='dashboard'" />
        <DataSourcesView v-else-if="ROUTE==='data-sources'"
          @new="ui.open('datasource')" @import="ui.open('ds-import')" />
        <SourcesView v-else-if="ROUTE==='sources'"
          @edit="s => ui.open('form', { editing: s })"
          @from-site="ui.open('form', { createFromSite: true })"
          @from-template="ui.open('templates')"
          @new-custom="ui.open('form')" />
        <SourceDetailView v-else-if="ROUTE==='source-detail'" :id="PARAMS.id"
          @edit="s => ui.open('form', { editing: s })" @snapshot="v => ui.open('snapshot', { version: v })"
          @config="v => ui.open('snapshot', { version: v, view: 'config' })" />
        <TasksView v-else-if="ROUTE==='tasks'" />
        <UsageView v-else-if="ROUTE==='usage'" />
        <ApprovalView v-else-if="ROUTE==='approval'"
          @check="s => ui.open('check', { source: s })" @reject="s => ui.open('reject', { source: s })" />
      </div>
    </main>

    <!-- 弹窗 -->
    <SourceFormModal v-if="ui.modal==='form'" :source="ui.editing" :template="ui.formTemplate"
      :create-from-site="ui.formCreateFromSite" :site-id="ui.formSiteId" @close="ui.close()" @saved="ui.close()" />
    <TemplateMarketModal v-if="ui.modal==='templates'" @close="ui.close()" />
    <CheckDetailModal v-if="ui.modal==='check'" :source="ui.modalSource" @close="ui.close()" />
    <RejectModal v-if="ui.modal==='reject'" :source="ui.modalSource" @close="ui.close()" @rejected="ui.close()" />
    <SnapshotModal v-if="ui.modal==='snapshot'" :version="ui.snapshotVersion" :view="ui.snapshotView" @close="ui.close()" />
    <DataSourceFormModal v-if="ui.modal==='datasource'" :ds="ui.editing" @close="ui.close()" @saved="ui.close()" />
    <DataSourceImportModal v-if="ui.modal==='ds-import'" @close="ui.close()" />
    <DataSourceDetailDrawer v-if="ui.dsDetailId" :id="ui.dsDetailId" :initial-tab="ui.dsDetailTab" @close="ui.closeDsDetail()" />
    <ConfirmModal />

    <!-- busy 条 + toast -->
    <div v-if="app.busy>0" style="position:fixed;top:0;left:0;right:0;z-index:150;height:2px;background:var(--c-accent);opacity:.85"></div>
    <div class="toast-container">
      <div v-for="(t,i) in app.toasts" :key="i" :class="['toast','toast-'+t.ty]">{{ t.msg }}</div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from './stores/app.js'
import { useSourceStore } from './stores/sources.js'
import { useDataSourceStore } from './stores/dataSources.js'
import { useUiStore } from './stores/ui.js'
import { ROUTE, PARAMS, go } from './router.js'
import DashboardView from './views/DashboardView.vue'
import DataSourcesView from './views/DataSourcesView.vue'
import SourcesView from './views/SourcesView.vue'
import SourceDetailView from './views/SourceDetailView.vue'
import TasksView from './views/TasksView.vue'
import ApprovalView from './views/ApprovalView.vue'
import UsageView from './views/UsageView.vue'
import SourceFormModal from './components/SourceFormModal.vue'
import TemplateMarketModal from './components/TemplateMarketModal.vue'
import CheckDetailModal from './components/CheckDetailModal.vue'
import RejectModal from './components/RejectModal.vue'
import SnapshotModal from './components/SnapshotModal.vue'
import DataSourceFormModal from './components/DataSourceFormModal.vue'
import DataSourceImportModal from './components/DataSourceImportModal.vue'
import DataSourceDetailDrawer from './components/DataSourceDetailDrawer.vue'
import ConfirmModal from './components/ConfirmModal.vue'

const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()

/* ── 侧边栏折叠 / 拖拽调宽（extraction 同款） ── */
const collapsed = ref(false)
let _sidebarSavedWidth = 0
function toggleSidebar() {
  const el = document.querySelector('.sidebar')
  if (collapsed.value) {
    el.style.width = (_sidebarSavedWidth || 200) + 'px'
    collapsed.value = false
  } else {
    _sidebarSavedWidth = el.offsetWidth
    el.style.width = '56px'
    collapsed.value = true
  }
}
function startResize(e) {
  if (collapsed.value) toggleSidebar()
  const sidebar = document.querySelector('.sidebar')
  const sx = e.clientX, sw = sidebar.offsetWidth
  function move(ev) {
    const w = Math.max(56, Math.min(320, sw + ev.clientX - sx))
    sidebar.style.width = w + 'px'
    _sidebarSavedWidth = w
  }
  function up() { document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up) }
  document.addEventListener('mousemove', move); document.addEventListener('mouseup', up)
}

/* ── 主题 ── */
const dark = ref((localStorage.getItem('nl2sql-theme') || 'light') === 'dark')
function toggleTheme() {
  dark.value = !dark.value
  document.documentElement.setAttribute('data-theme', dark.value ? 'dark' : 'light')
  localStorage.setItem('nl2sql-theme', dark.value ? 'dark' : 'light')
}

/* ── 导航 ── */
const activeNav = computed(() => ROUTE.value === 'source-detail' ? 'sources' : ROUTE.value)
const navs = computed(() => {
  const n = [
    { route: 'dashboard', path: '/dashboard', label: '驾驶舱', icon: app.icons.dashboard, badge: '' },
    { route: 'data-sources', path: '/data-sources', label: '站点档案', icon: app.icons.link, badge: String(dsStore.dataSources.length) },
    { route: 'sources', path: '/sources', label: '采集源管理', icon: app.icons.database, badge: String(store.sources.length) },
    { route: 'tasks', path: '/tasks', label: '任务历史', icon: app.icons.history, badge: '' },
    { route: 'usage', path: '/usage', label: '资源大盘', icon: app.icons.metrics, badge: '' },
    { route: 'approval', path: '/approval', label: '审批管理', icon: app.icons.user,
      badge: store.isSuper && store.kpis.pendingCount ? String(store.kpis.pendingCount) : '' },
  ]
  return n
})

const page = computed(() => {
  const titles = {
    dashboard: ['驾驶舱', '采集巡航总览 · KPI / 管线 / 采集源 / 版本快照'],
    'data-sources': ['站点档案', '域名资产台账 · 入口链接只是建源快捷配方、整站访问风控在此生效 —— 台账本身不抓取'],
    sources: ['采集源管理', '唯一执行单元：绑定站点与解析、配调度，「立即抓取」或定时在这里真正开跑'],
    'source-detail': ['采集源详情', '全配置回显 + 版本快照'],
    tasks: ['任务历史', '执行结果账本：每次抓取（立即抓取/定时）跑完记一条，在此筛选 / 终止 / 重试 / 导出 / 推送落库'],
    usage: ['资源大盘', '抓取/产出趋势 · 按源排行 · 存储占用'],
    approval: ['审批管理', store.isSuper ? '超管审批队列 · 我的提交' : '我的提交 · 审批状态'],
  }
  const [title, sub] = titles[ROUTE.value] || titles.dashboard
  let primary = null
  let secondary = null
  if (ROUTE.value === 'dashboard' && store.canEdit) {
    primary = { label: '新建采集源', on: () => ui.open('templates') }  // E3 模板优先：新建默认弹模板市场（直接新建路径在弹窗内）
    secondary = { label: '直接新建', on: () => ui.open('form') }      // 跳过模板 → 简单模式
  }
  if (ROUTE.value === 'source-detail' && store.canEdit)
    primary = { label: '编辑', on: () => ui.open('form', { editing: currentSource.value }) }
  return { title, sub, primary, secondary }
})

/* 详情页「编辑」按钮需要当前源对象 */
const currentSource = computed(() => store.sources.find(s => s.id === PARAMS.value.id) || null)

/* 采集运行中 → 每 3s 轮询 run_state，结束后停止 */
const pollTimer = ref(null)
watch(() => store.sources.some(s => s.run_state && s.run_state.running), running => {
  clearInterval(pollTimer.value)
  if (running) pollTimer.value = setInterval(() => store.loadSources(), 3000)
})

onMounted(() => { store.loadAll(); dsStore.loadDataSources() })
onBeforeUnmount(() => clearInterval(pollTimer.value))
</script>
