<template>
  <!-- 模块未开通 ⇒ 整壳换成空态（① §7.3）。
       🔴 **服务端拦不住这个页面壳**：`/extraction` 同时列在 middleware/tenant.py 的
       `_PUBLIC_EXACT` 与 main.py 的 `_PAGES` 里，**匿名可达**（壳公开、数据接口另有 JWT 门）。
       所以直接敲 URL 仍会进这个 SPA —— 空态只能在 SPA 内渲染，封壳只会把「空态」变成白屏 401。 -->
  <div v-if="!moduleOn" class="module-off">
    <div class="module-off-card">
      <h1>智能提取未开通</h1>
      <p>当前空间未开通「智能提取」模块。</p>
      <p class="module-off-hint">该模块由管理员在门户「系统配置 → 空间管理」中按空间开通，开通后刷新本页即可使用。</p>
      <a class="module-off-btn" href="/">← 返回工作台</a>
    </div>
  </div>

  <div v-else id="app">
    <aside class="sidebar" :class="{ collapsed: sidebarCollapsed }">
      <div class="sidebar-resize" @mousedown="startResize"></div>
      <div class="sidebar-brand">
        <a href="/" class="logo">←</a>
        <h1 v-show="!sidebarCollapsed">智能提取</h1>
      </div>
      <nav class="sidebar-nav">
        <div v-for="t in tabs" :key="t.key" class="nav-item" :class="{ active: app.activeTab === t.key }"
             @click="app.activeTab = t.key" :title="t.label">
          <span v-html="t.icon" class="nav-icon"></span>
          <span v-show="!sidebarCollapsed" class="nav-label">{{ t.label }}</span>
          <span v-if="t.badge > 0" v-show="!sidebarCollapsed" class="nav-badge" :style="{background:t.key==='dag'?'#06b6d4':t.key==='schedules'?'#f59e0b':t.key==='review-desk'?'#ef4444':'#3b82f6',color:'#fff',marginLeft:'auto'}">{{ t.badge }}</span>
        </div>
        <!-- 系统设置 flyout -->
        <div class="nav-item nav-flyout" :class="{ active: app.activeTab === 'sys' }">
          <div style="display:flex;align-items:center;gap:8px;" @click="app.activeTab = 'sys'">
            <span v-html="app.icons.settings" class="nav-icon"></span>
            <span v-show="!sidebarCollapsed" class="nav-label">系统设置</span>
          </div>
          <span v-show="!sidebarCollapsed" style="font-size:14px;color:var(--c-text-muted);line-height:1;">›</span>
          <div class="flyout-menu" @click.stop>
            <div v-for="st in sysTabs" :key="st.key" class="flyout-item"
                 :class="{ active: app.activeTab === 'sys' && app.sysTab === st.key }"
                 @click="switchSysTab(st.key)">{{ st.label }}</div>
          </div>
        </div>
        <!-- v0.97：成本管理入口**已从本侧栏摘掉** —— 同爬虫侧栏，理由一致：
             成本页算的是**全租户**的账（提取 + 数据问答 + 爬虫），不是本模块的账。
             入口现在在门户左侧图标栏（`App.can('cost')` = analyst+）与用户中心「我的消耗」。
             ⚠️ 别再加回来。 -->
      </nav>
      <div class="sidebar-fold-btn" @click="toggleSidebar" :title="sidebarCollapsed ? '展开侧栏' : '折叠侧栏'">
        <svg class="sidebar-fold-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/>
          <polyline points="9 9,5 12,9 15"/>
        </svg>
      </div>
    </aside>

    <!-- Busy indicator -->
    <div v-if="app.busy>0" style="position:fixed;top:0;left:0;right:0;z-index:150;height:2px;background:var(--c-accent);opacity:.8;"></div>

    <!-- Main -->
    <main class="main">
      <TasksView v-if="app.activeTab === 'tasks'" />
      <DagView v-if="app.activeTab === 'dag'" />
      <DagFlowView v-if="app.activeTab === 'dagflow'" />
      <SchedulesView v-if="app.activeTab === 'schedules'" />
      <ConfigsView v-if="app.activeTab === 'configs'" />
      <ModelsView v-if="app.activeTab === 'models'" />
      <ReviewDeskView v-if="app.activeTab === 'review-desk'" />
      <AlertsView v-if="app.activeTab === 'alerts'" />
      <SettingsView v-if="app.activeTab === 'sys'" />
      <!-- ⚠️ 这个排除数组必须与上面所有 v-if 的 key **逐一同步**。漏一个的症状很隐蔽：
           视图照常渲染，但它**下面**会多出一行「Tab "x" 不存在」（v0.96 加 alerts 时就差点漏）。 -->
      <div v-else-if="!['tasks','dag','dagflow','schedules','configs','models','review-desk','alerts','sys'].includes(app.activeTab)"
           class="placeholder-tab">Tab "{{ app.activeTab }}" 不存在</div>
    </main>

    <!-- Toast -->
    <div class="toast-container">
      <div v-for="(t, i) in app.toasts" :key="i" :class="['toast', 'toast-' + t.ty]">{{ t.msg }}</div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount, defineAsyncComponent } from 'vue'
import { useAppStore } from './stores/app.js'
import { useTaskStore } from './stores/tasks.js'
// 下面 9 屏由本组件用 `v-if` 一次只挂一个 ⇒ 静态 import 会把**全部 9 屏**塞进入口 chunk，
// 而首屏只用到其中一个。改成 `defineAsyncComponent` 后 Rollup 按屏切 chunk，点开哪个拉哪个。
// 🔴 `TasksView` **保持 eager**：`stores/app.js:8` 的 `activeTab` 初值就是 `'tasks'` ⇒ 首屏
//    渲染的就是它，懒加载只会给首屏平白加一次往返。判断依据是那个初值，⛔ 不是"哪个最大"。
//    （`stores/app.js:18-24` 的 `?sys=review|schedule|perm` 深链会跳过它 —— 那种入口多一次
//    往返是可接受的，别为它把 `SettingsView` 改回 eager。）
import TasksView from './views/TasksView.vue'
const DagView = defineAsyncComponent(() => import('./views/DagView.vue'))
const SchedulesView = defineAsyncComponent(() => import('./views/SchedulesView.vue'))
const ConfigsView = defineAsyncComponent(() => import('./views/ConfigsView.vue'))
const ModelsView = defineAsyncComponent(() => import('./views/ModelsView.vue'))
const ReviewDeskView = defineAsyncComponent(() => import('./views/ReviewDeskView.vue'))
const SettingsView = defineAsyncComponent(() => import('./views/SettingsView.vue'))
const DagFlowView = defineAsyncComponent(() => import('./views/DagFlowView.vue'))
const AlertsView = defineAsyncComponent(() => import('./views/AlertsView.vue'))

const app = useAppStore()
const taskStore = useTaskStore()
const sidebarCollapsed = ref(false)
// 统一收/展写宽路径（防 class .collapsed 被残留内联 width 顶掉）
function setCollapsed(v) {
  const el = document.querySelector('.sidebar')
  sidebarCollapsed.value = v
  if (el) el.style.width = v ? '50px' : '188px'  // 折叠=icon 宽；展开=默认宽 188px（不复用拖宽）
}
function toggleSidebar() {
  const el = document.querySelector('.sidebar')
  if (!el) { sidebarCollapsed.value = !sidebarCollapsed.value; return }
  setCollapsed(!sidebarCollapsed.value)
}
/* 手机/窄窗（≤1020px）自动收成 50px 图标栏：首屏 + 跨界只收不开（回宽屏保持用户态） */
const NARROW_MQ = window.matchMedia('(max-width: 1020px)')
let _rszTimer = null
function onViewportResize() {
  clearTimeout(_rszTimer)
  _rszTimer = setTimeout(() => { if (NARROW_MQ.matches && !sidebarCollapsed.value) setCollapsed(true) }, 120)
}
const dagRunning=ref(0);const reviewPending=ref(0)

/* v0.90：告警通知 / 成本管理曾搬到独立顶层页 /alerts，故从这个 flyout 里摘掉。
   v0.96：**告警通知已并回本模块的侧栏 `tabs`**（`#/alerts`）；成本管理仍是那一次有意的整页跳转
   （侧栏那条 <a href="/alerts#/cost">）。本 flyout 始终只放「系统设置」三项。 */
const sysTabs = [
  { key: 'review', label: '审核管理' }, { key: 'schedule', label: '调度管理' },
  { key: 'perm', label: '权限管理' }
]

const tabs = reactive([
  { key: 'tasks', label: '任务中心', icon: app.icons.task || '📋', get badge() { return taskStore.stats.running || 0 } },
  { key: 'dag', label: '任务链', icon: app.icons.link || '🔗', get badge() { return dagRunning.value } },
  { key: 'schedules', label: '定时任务', icon: app.icons.clock || '⏰', get badge() { return taskStore.stats.scheduled || 0 } },
  { key: 'configs', label: '提取配置', icon: app.icons.config || '⚙', badge: 0 },
  { key: 'dagflow', label: '数据流编排', icon: app.icons.share || '🔀', badge: 0 },
  { key: 'models', label: '模型配置', icon: app.icons.robot || '🤖', badge: 0 },
  { key: 'review-desk', label: '数据审校', icon: app.icons.approval || '✅', get badge() { return reviewPending.value } },
  /* v0.96：告警通知并回本模块（原先是侧栏里一条指向另一个 SPA 的 <a href="/alerts?tab=rules">）。
     放在「数据审校」之后、系统设置 flyout 之前。深链 `/extraction#/alerts`，
     子屏（规则 / 历史）状态在 `router.js` 的 ALERT_TAB，**刻意不进 hash**。 */
  { key: 'alerts', label: '告警通知', icon: app.icons.alert || '🔔', badge: 0 },
])

function switchSysTab(key) {
  app.activeTab = 'sys'
  app.sysTab = key
  // Increment counter so SettingsView can watch for changes
  app.sysTabVersion++
}

function startResize(e) {
  if (sidebarCollapsed.value) toggleSidebar()
  const sidebar = document.querySelector('.sidebar')
  const sx = e.clientX, sw = sidebar.offsetWidth
  const prevTransition = sidebar.style.transition
  sidebar.style.transition = 'none'  // 拖拽过程中关掉 width 过渡，避免追手
  function move(ev) {
    const w = Math.max(50, Math.min(230, sw + ev.clientX - sx))
    if (w <= 54) {
      // 拖到最窄（≈图标带宽度）→ 置 collapsed 折叠态，仅剩图标（label/brand 由 v-show 收起）
      sidebarCollapsed.value = true
      sidebar.style.width = '50px'
    } else {
      sidebarCollapsed.value = false
      sidebar.style.width = w + 'px'
    }
  }
  function up() {
    sidebar.style.transition = prevTransition
    document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up)
  }
  document.addEventListener('mousemove', move); document.addEventListener('mouseup', up)
}

// 启动时预加载统计数据（用于侧栏 Badge）
async function loadBadges(){
  taskStore.loadStats()
  try{const r=await app.api('/api/v1/chains?limit=200',{_silent:true});const j=await r.json();dagRunning.value=(j.tasks||[]).filter(t=>t.status==='running').length}catch(e){}
  try{const r=await app.api('/api/v1/review/records?limit=9999',{_silent:true});const j=await r.json();reviewPending.value=(j.records||[]).filter(r=>r.status==='pending').length}catch(e){}
}
/* ── 能力开关（① 商业分层）──
 * 🔴 **缺键=开**（`!== false`），与后端 `features_of()` 同一条不变式：
 * 匿名（401）、接口失败、老租户 features 为空 —— 都必须**照常显示**。
 * 这里只判「显不显示壳」，**不是安全边界**：后端有执行层 + HTTP 层两道闸。 */
const moduleOn = ref(true)
async function probeModule() {
  try {
    const r = await app.api('/api/v1/auth/me', { _silent: true })
    if (r && r.ok) { const d = await r.json(); moduleOn.value = (d.features || {}).extraction !== false }
  } catch (e) { /* 读不到 ≠ 没开通：保持 true */ }
}

onMounted(async () => {
  await probeModule()
  // 模块未开通就不拉数据了：这些接口此刻**全是 403**，拉了只会刷一屏无意义的错误提示。
  if (!moduleOn.value) return
  loadBadges()
  setInterval(loadBadges, 30000)
  if (NARROW_MQ.matches) setCollapsed(true)
  window.addEventListener('resize', onViewportResize)
  // flyout 定位到侧栏右侧
  const el = document.querySelector('.nav-flyout')
  if (el) {
    el.addEventListener('mouseenter', () => {
      const m = el.querySelector('.flyout-menu')
      if (m) { const r = el.getBoundingClientRect(); m.style.left = r.right + 'px'; m.style.top = r.top + 'px' }
    })
  }
})
onBeforeUnmount(() => { window.removeEventListener('resize', onViewportResize) })
</script>

<style>
/* Toast - extraction.css无此样式 */
.toast-container { position: fixed; top: 16px; right: 16px; z-index: 9999; display: flex; flex-direction: column; gap: 6px; }
.toast { padding: 10px 18px; border-radius: 8px; font-size: 13px; color: #fff; box-shadow: 0 4px 12px rgba(0,0,0,.15); animation: slideUp .2s; }
.toast-success { background: #10b981; }
.toast-error { background: #ef4444; }
.toast-warning { background: #f59e0b; color: #1e293b; }
@keyframes slideUp { from { opacity: 0; transform: translateY(10px) } to { opacity: 1; transform: translateY(0) } }
/* Badge */
.nav-badge { font-size: 10px; padding: 2px 6px; border-radius: 10px; font-weight: 600; line-height: 1; flex-shrink: 0; }
/* Flyout alignment */
.nav-flyout { justify-content: space-between; }
.sidebar.collapsed .nav-flyout { justify-content: center; }
/* 模块未开通整壳空态（① 商业分层 §7.3）：`/extraction` 页面壳**匿名可达**
   （middleware/tenant.py 的 _PUBLIC_EXACT），关掉模块后直接敲 URL 仍会进这个 SPA，
   空态只能在这里渲染。用页面同款底色，读起来是「这一页本来长这样」，而不是出错。 */
.module-off { display: flex; align-items: center; justify-content: center; height: 100vh; background: var(--c-bg); color: var(--c-text); padding: 24px; }
.module-off-card { max-width: 460px; text-align: center; line-height: 1.9; }
.module-off-card h1 { font-size: 22px; font-weight: 700; margin: 0 0 12px; }
.module-off-card p { margin: 0 0 8px; font-size: 13px; color: var(--c-text-secondary); }
.module-off-hint { color: var(--c-text-muted); font-size: 12px; }
.module-off-btn { display: inline-block; margin-top: 20px; padding: 8px 20px; border-radius: 8px; border: 1px solid var(--c-accent); color: var(--c-accent); text-decoration: none; font-size: 13px; transition: background-color .15s; }
.module-off-btn:hover { background: color-mix(in srgb, var(--c-accent) 10%, transparent); }
</style>
