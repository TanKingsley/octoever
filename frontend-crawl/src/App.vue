<template>
  <!-- 模块未开通 ⇒ 整壳换成空态（① §7.3）。
       🔴 **服务端拦不住这个页面壳**：`/crawl` 同时列在 middleware/tenant.py 的
       `_PUBLIC_EXACT` 与 main.py 的 `_PAGES` 里，**匿名可达**（壳公开、数据接口另有 JWT 门）。
       所以直接敲 URL 仍会进这个 SPA —— 空态只能在 SPA 内渲染，在 nginx/后端做不了。
       封壳不是选项：那会把「空态」变成白屏 401。 -->
  <div v-if="!moduleOn" class="module-off">
    <div class="module-off-card">
      <h1>爬虫采集未开通</h1>
      <p>当前空间未开通「爬虫采集」模块。</p>
      <p class="module-off-hint">该模块由管理员在门户「系统配置 → 空间管理」中按空间开通，开通后刷新本页即可使用。</p>
      <a class="module-off-btn" href="/">← 返回工作台</a>
    </div>
  </div>

  <div v-else class="app">
    <!-- 左侧边栏（extraction 同款）：驾驶舱 / 采集源管理 / 任务历史 / 审批管理 -->
    <aside class="sidebar" :class="{ collapsed }">
      <div class="sidebar-resize" @mousedown="startResize"></div>

      <div class="sidebar-brand">
        <a href="/" class="logo" title="返回工作台" aria-label="返回工作台">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19,5 12,12 5"/>
          </svg>
        </a>
        <h1>爬虫采集</h1>
      </div>

      <nav class="sidebar-nav">
        <div v-for="n in navs" :key="n.route" class="nav-item" :class="{ active: activeNav === n.route }"
             @click="n.on ? n.on() : go(n.path)" :title="n.label">
          <span style="display:inline-flex;opacity:.85" v-html="n.icon"></span>
          <span>{{ n.label }}</span>
          <span v-if="n.badge" class="badge">{{ n.badge }}</span>
        </div>
        <!-- v0.97：成本管理入口**已从本侧栏摘掉**。
             成本页算的是**全租户**的账（提取 + 数据问答 + 爬虫），挂在爬虫侧栏里
             点进去看到的却是别的模块的花销 —— 与 v0.96 修掉的告警错位是同一类错误。
             入口现在统一在**门户左侧图标栏**（`static/js/app.js` 的 left-nav-bar，
             `App.can('cost')` = analyst+）与**用户中心「我的消耗」**（个人视角）。
             ⚠️ 别再加回来：本模块与成本页之间没有任何归属关系。 -->
      </nav>

      <!-- 收起 / 展开：与智能调度侧栏同形（2026-11-26 用户要求各页同步）。
           字形 = 短竖栏 + 单个折入箭头（18px），视觉上只是一枚 28px 幽灵钮；
           🔴 通栏整条仍可点，⛔ 别把点击区缩到那 28px 里。样式复用 extraction.css。 -->
      <div class="sidebar-fold-btn" role="button" tabindex="0"
           @click="toggleSidebar"
           @keydown.enter.prevent="toggleSidebar" @keydown.space.prevent="toggleSidebar"
           :title="collapsed ? '展开侧栏' : '折叠侧栏'"
           :aria-label="collapsed ? '展开侧栏' : '折叠侧栏'">
        <svg class="sidebar-fold-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M5 6v12"/>
          <polyline points="15 8.5,11.5 12,15 15.5"/>
        </svg>
      </div>
    </aside>

    <!-- 主区 -->
    <main class="main">
      <!-- 驾驶舱自绘区域1（标题+快捷操作栏），隐藏全局 header 避免重复。
           告警子页同理自绘（它要的是一条「总览 / 历史」seg 控件，塞不进这里的 primary/secondary
           两个按钮槽），故一并排除 —— 否则页头会出现两遍标题。 -->
      <div class="main-header" v-if="ROUTE !== 'dashboard' && ROUTE !== 'alerts'">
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
          @new="c => ui.open('datasource', { defaultCategory: c || '' })" @import="ui.open('ds-import')" />
        <SourcesView v-else-if="ROUTE==='sources'"
          @edit="s => ui.open('form', { editing: s })"
          @from-template="ui.open('templates')"
          @new-custom="ui.open('form')" />
        <SourceDetailView v-else-if="ROUTE==='source-detail'" :id="PARAMS.id"
          @edit="s => ui.open('form', { editing: s })" @snapshot="v => ui.open('snapshot', { version: v })"
          @config="v => ui.open('snapshot', { version: v, view: 'config' })" />
        <TasksView v-else-if="ROUTE==='tasks'" />
        <AlertsView v-else-if="ROUTE==='alerts'" />
        <UsageView v-else-if="ROUTE==='usage'" />
        <ApprovalView v-else-if="ROUTE==='approval'"
          @check="s => ui.open('check', { source: s })" @reject="s => ui.open('reject', { source: s })" />
      </div>
    </main>

    <!-- 弹窗 -->
    <SourceFormModal v-if="ui.modal==='form'" :source="ui.editing" :template="ui.formTemplate"
      :create-from-site="ui.formCreateFromSite" :site-id="ui.formSiteId" :initial-step="ui.formStep"
      @close="ui.close()" @saved="ui.close()" />
    <TemplateMarketModal v-if="ui.modal==='templates'" @close="ui.close()" />
    <CheckDetailModal v-if="ui.modal==='check'" :source="ui.modalSource" @close="ui.close()" />
    <RejectModal v-if="ui.modal==='reject'" :source="ui.modalSource" @close="ui.close()" @rejected="ui.close()" />
    <SnapshotModal v-if="ui.modal==='snapshot'" :version="ui.snapshotVersion" :view="ui.snapshotView" @close="ui.close()" />
    <DataSourceFormModal v-if="ui.modal==='datasource'" :ds="ui.editing"
      :default-category="ui.dsDefaultCategory" @close="ui.close()" @saved="ui.close()" />
    <DataSourceImportModal v-if="ui.modal==='ds-import'" @close="ui.close()" />
    <ColTypeVocabModal v-if="ui.modal==='coltypes'" @close="ui.close()" />
    <DataSourceDetailDrawer v-if="ui.dsDetailId" :id="ui.dsDetailId" :initial-tab="ui.dsDetailTab" @close="ui.closeDsDetail()" />
    <ConfirmModal />

    <!-- busy 条 + 提示队列：失败常驻、带图标、可手动关、同文案合并（行为在 stores/app.js，
         样式覆盖在 crawl.css —— 基础 .toast* 样式属 extraction.css 共用红线，只能同名覆盖） -->
    <div v-if="app.busy>0" style="position:fixed;top:0;left:0;right:0;z-index:150;height:2px;background:var(--c-accent);opacity:.85"></div>
    <div class="toast-container" v-if="app.toasts.length">
      <button v-if="app.toasts.length > 1" class="toast-clear" type="button" @click="app.clearToasts()">全部关闭</button>
      <div v-for="t in app.toasts" :key="t.id" :class="['toast','toast-'+t.ty]"
           :role="t.ty === 'error' ? 'alert' : 'status'">
        <span class="toast-ic" aria-hidden="true" v-html="toastIcon(t.ty)"></span>
        <span class="toast-tx">{{ t.msg }}</span>
        <span v-if="t.n > 1" class="toast-n" :title="'同一条提示重复了 ' + t.n + ' 次'">×{{ t.n }}</span>
        <button class="toast-x" type="button" aria-label="关闭提示" title="关闭" @click="app.closeToast(t.id)">×</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from './stores/app.js'
import { useSourceStore } from './stores/sources.js'
import { useDataSourceStore } from './stores/dataSources.js'
import { useUiStore } from './stores/ui.js'
import { ROUTE, PARAMS, go, goAlerts } from './router.js'
import DashboardView from './views/DashboardView.vue'
import AlertsView from './views/AlertsView.vue'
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
import ColTypeVocabModal from './components/ColTypeVocabModal.vue'
import DataSourceDetailDrawer from './components/DataSourceDetailDrawer.vue'
import ConfirmModal from './components/ConfirmModal.vue'

const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()

/* 提示级别 → 图标：颜色之外再给一个不依赖色觉的区分（未知级别退回 alert） */
const TOAST_ICONS = { error: 'alert', warning: 'warn', success: 'check', info: 'info' }
function toastIcon(ty) { return app.icons[TOAST_ICONS[ty] || 'alert'] || '' }

/* ── 侧边栏折叠 / 拖拽调宽（extraction 同款） ── */
const collapsed = ref(false)
// 统一收/展写宽路径（防 class .collapsed 被残留内联 width 顶掉）
function setCollapsed(v) {
  const el = document.querySelector('.sidebar')
  collapsed.value = v
  if (el) el.style.width = v ? '50px' : '188px'  // 折叠=icon 宽；展开=默认宽 188px（不复用拖宽）
}
function toggleSidebar() {
  const el = document.querySelector('.sidebar')
  if (!el) { collapsed.value = !collapsed.value; return }
  setCollapsed(!collapsed.value)
}
function startResize(e) {
  if (collapsed.value) toggleSidebar()
  const sidebar = document.querySelector('.sidebar')
  const sx = e.clientX, sw = sidebar.offsetWidth
  const prevTransition = sidebar.style.transition
  sidebar.style.transition = 'none'  // 拖拽过程中关掉 width 过渡，避免追手
  function move(ev) {
    const w = Math.max(50, Math.min(230, sw + ev.clientX - sx))
    if (w <= 54) {
      // 拖到最窄（≈图标带宽度）→ 真正进入「仅图标」折叠态（label 文字由 .collapsed 规则收起）
      collapsed.value = true
      sidebar.style.width = '50px'
    } else {
      collapsed.value = false
      sidebar.style.width = w + 'px'
    }
  }
  function up() {
    sidebar.style.transition = prevTransition
    document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up)
  }
  document.addEventListener('mousemove', move); document.addEventListener('mouseup', up)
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
    /* v0.96：告警通知进 navs（原先是一条手写的 <a href="/alerts?tab=history">，因为那时它
       是另一个 SPA、go() 只认本页 hash）。带 `on` 的项走子屏选择、不带走 go(path) —— 侧栏点
       进来落**总览**，任务抽屉那条「查看告警历史」落**历史**，两个入口要落不同屏。
       v0.92 那条判断仍然成立、也是这一屏存在的前提：**爬虫的告警规则在采集源的源表单里**
       （`crawl/alerts_rules.py`，按源存 `alerts.rules`），`/alerts` 那套 `alert_rules` 的
       唯一消费方是提取引擎（`alerts/trigger.py`）—— 对爬虫永远不会触发。所以爬虫的「总览」
       是**采集源告警总览**，而**不是**一张跟它无关的规则表。 */
    { route: 'alerts', label: '告警通知', icon: app.icons.alert, badge: '',
      on: () => goAlerts('overview') },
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
    /* v0.96：这一项**当前不渲染** —— 上面的 .main-header 把 alerts 排除了（子页自绘标题 +
       seg 控件）。留着是防「哪天有人拿掉那条排除」时页头标题静默串成驾驶舱的
       （`titles[ROUTE.value] || titles.dashboard` 是个裸兜底，不报错）。 */
    alerts: ['告警通知', '采集源告警总览 · 投递历史'],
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

/* 手机/窄窗（≤1020px）自动收成 50px 图标栏：首屏 + 跨界只收不开（回宽屏保持用户态） */
const NARROW_MQ = window.matchMedia('(max-width: 1020px)')
let _rszTimer = null
function onViewportResize() {
  clearTimeout(_rszTimer)
  _rszTimer = setTimeout(() => { if (NARROW_MQ.matches && !collapsed.value) setCollapsed(true) }, 120)
}
/* ── 能力开关（① 商业分层）──
 * 🔴 **缺键=开**（`!== false`），与后端 `features_of()` 同一条不变式：
 * 匿名（401）、接口失败、老租户 features 为空 —— 都必须**照常显示**，
 * 写成 falsy 判定会让首帧/网络抖动把整个模块变成空态。
 * 这里只判「显不显示壳」，**不是安全边界**：后端在执行层与 HTTP 层各有一道闸。 */
const moduleOn = ref(true)
async function probeModule() {
  try {
    const r = await app.api('/api/v1/auth/me', { _silent: true })
    if (r && r.ok) { const d = await r.json(); moduleOn.value = (d.features || {}).crawl !== false }
  } catch (e) { /* 读不到 ≠ 没开通：保持 true */ }
}

onMounted(async () => {
  await probeModule()
  // 模块未开通就不拉数据了：这些接口此刻**全是 403**，拉了只会刷一屏无意义的错误提示，
  // 而空态页本身不需要任何数据。
  if (!moduleOn.value) return
  store.loadAll(); dsStore.loadDataSources(); dsStore.loadColTypeVocab()
  dsStore.loadFolderOrder(); dsStore.loadSiteOrder()
  if (NARROW_MQ.matches) setCollapsed(true)
  window.addEventListener('resize', onViewportResize)
})
onBeforeUnmount(() => {
  clearInterval(pollTimer.value)
  window.removeEventListener('resize', onViewportResize)
})
</script>
