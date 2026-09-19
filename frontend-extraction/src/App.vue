<template>
  <div id="app">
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
        <!-- v0.96：告警通知已并进上面的 `tabs`（本模块子页 `#/alerts`），不再整页跳到 /alerts。
             这里只剩**成本管理** —— 它是另一套子系统，用户没要求搬、搬过来也没有收益，
             故保留一次**有意的**整页跳转。`#/cost` 是 frontend-alerts 支持的真深链
             （`frontend-alerts/src/router.js:18`）；`/alerts` 这个路径本身不变，只写 `/alerts`
             也会落到成本页。
             平铺而不塞进上面那个 flyout —— flyout 是 position:fixed 且只在 hover 时展开，
             把跨模块入口藏在悬停里正是 v0.90 要解决的问题。
             无需任何样式：extraction.css 的 `a{color;text-decoration:none}` 与 .nav-item 的
             display/color/gap/padding 已经够用（类选择器压过元素选择器）。 -->
        <a class="nav-item" href="/alerts#/cost" title="成本管理">
          <span v-html="app.icons.chart" class="nav-icon"></span>
          <span v-show="!sidebarCollapsed" class="nav-label">成本管理</span>
        </a>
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
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from './stores/app.js'
import { useTaskStore } from './stores/tasks.js'
import TasksView from './views/TasksView.vue'
import DagView from './views/DagView.vue'
import SchedulesView from './views/SchedulesView.vue'
import ConfigsView from './views/ConfigsView.vue'
import ModelsView from './views/ModelsView.vue'
import ReviewDeskView from './views/ReviewDeskView.vue'
import SettingsView from './views/SettingsView.vue'
import DagFlowView from './views/DagFlowView.vue'
import AlertsView from './views/AlertsView.vue'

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
onMounted(() => {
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
</style>
