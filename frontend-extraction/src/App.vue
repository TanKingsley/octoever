<template>
  <div id="app" class="app-shell">
    <!-- Sidebar -->
    <aside :class="['sidebar', { collapsed: sidebarCollapsed }]">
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
          <span v-if="t.badge > 0" class="nav-badge">{{ t.badge }}</span>
        </div>
        <!-- 系统设置 flyout -->
        <div class="nav-item nav-flyout" :class="{ active: app.activeTab === 'sys' }">
          <div style="display:flex;align-items:center;gap:8px;" @click="app.activeTab = 'sys'">
            <span v-html="icons.settings" class="nav-icon"></span>
            <span v-show="!sidebarCollapsed" class="nav-label">系统设置</span>
          </div>
          <span v-show="!sidebarCollapsed" style="font-size:18px;color:var(--c-text-muted);line-height:1;">›</span>
          <div class="flyout-menu" @click.stop>
            <div v-for="st in sysTabs" :key="st.key" class="flyout-item"
                 :class="{ active: app.activeTab === 'sys' && sysActive === st.key }"
                 @click="app.activeTab = 'sys'; sysActive = st.key">{{ st.label }}</div>
          </div>
        </div>
      </nav>
      <div class="sidebar-fold-btn" @click="sidebarCollapsed = !sidebarCollapsed" :title="sidebarCollapsed ? '展开' : '折叠'">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round">
          <rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/>
          <polyline :points="sidebarCollapsed ? '9 15,5 12,9 9' : '15 9,11 12,15 15'"/>
        </svg>
      </div>
    </aside>

    <!-- Main -->
    <main class="main-content">
      <TasksView v-if="app.activeTab === 'tasks'" />
      <DagView v-if="app.activeTab === 'dag'" />
      <DagFlowView v-if="app.activeTab === 'dagflow'" />
      <SchedulesView v-if="app.activeTab === 'schedules'" />
      <ConfigsView v-if="app.activeTab === 'configs'" />
      <ModelsView v-if="app.activeTab === 'models'" />
      <ReviewDeskView v-if="app.activeTab === 'review-desk'" />
      <SettingsView v-if="app.activeTab === 'sys'" />
      <div v-else-if="!['tasks','dag','schedules','configs','models','review-desk','sys'].includes(app.activeTab)"
           class="placeholder-tab">Tab "{{ app.activeTab }}" 不存在</div>
    </main>

    <!-- Toast -->
    <div class="toast-container">
      <div v-for="(t, i) in app.toasts" :key="i" :class="['toast', 'toast-' + t.ty]">{{ t.msg }}</div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { useAppStore } from './stores/app.js'
import TasksView from './views/TasksView.vue'
import DagView from './views/DagView.vue'
import SchedulesView from './views/SchedulesView.vue'
import ConfigsView from './views/ConfigsView.vue'
import ModelsView from './views/ModelsView.vue'
import ReviewDeskView from './views/ReviewDeskView.vue'
import SettingsView from './views/SettingsView.vue'
import DagFlowView from './views/DagFlowView.vue'

const app = useAppStore()
const icons = window.Icons || {}
const sidebarCollapsed = ref(false)
const sysActive = ref('alerts')

const sysTabs = [
  { key: 'alerts', label: '告警通知' }, { key: 'cost', label: '成本管理' },
  { key: 'review', label: '审核管理' }, { key: 'schedule', label: '调度管理' },
  { key: 'perm', label: '权限管理' }
]

const tabs = reactive([
  { key: 'tasks', label: '任务中心', icon: icons.task || '📋', badge: 0 },
  { key: 'dag', label: '任务链', icon: icons.link || '🔗', badge: 0 },
  { key: 'schedules', label: '定时任务', icon: icons.clock || '⏰', badge: 0 },
  { key: 'configs', label: '提取配置', icon: icons.config || '⚙', badge: 0 },
  { key: 'dagflow', label: '数据流编排', icon: icons.link || '🔀', badge: 0 },
  { key: 'models', label: '模型配置', icon: icons.robot || '🤖', badge: 0 },
  { key: 'review-desk', label: '数据审校', icon: icons.approval || '✅', badge: 0 },
])

function startResize(e) {
  const sidebar = document.querySelector('.sidebar')
  const sx = e.clientX, sw = sidebar.offsetWidth
  function move(ev) {
    const w = Math.max(56, Math.min(320, sw + ev.clientX - sx))
    sidebar.style.width = w + 'px'
  }
  function up() { document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up) }
  document.addEventListener('mousemove', move); document.addEventListener('mouseup', up)
}
</script>

<style>
/* ══ 仅补 extraction.css 未覆盖的样式 ══ */
.app-shell { display: flex; height: 100vh; }
.main-content { flex: 1; overflow-y: auto; }

/* Sidebar 特有 */
.sidebar-resize { position: absolute; right: 0; top: 0; bottom: 0; width: 3px; cursor: col-resize; z-index: 10; }
.sidebar-resize:hover { background: var(--c-accent); }
.sidebar-fold-btn { padding: 8px; text-align: center; cursor: pointer; border-top: 1px solid var(--c-border-light); color: var(--c-text-muted); flex-shrink: 0; }
.sidebar-fold-btn:hover { color: var(--c-accent); }
.nav-icon svg { width: 16px; height: 16px; }
.nav-badge { margin-left: auto; background: var(--c-accent); color: #fff; font-size: 10px; padding: 1px 6px; border-radius: 10px; font-weight: 600; }
.nav-flyout:hover .flyout-menu { display: block; }
.flyout-menu { display: none; position: absolute; left: 100%; top: 0; background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 8px; box-shadow: 0 4px 16px rgba(0,0,0,.1); min-width: 140px; z-index: 50; padding: 4px 0; }
.flyout-item { padding: 7px 14px; font-size: 12px; cursor: pointer; color: var(--c-text-muted); }
.flyout-item:hover { background: var(--c-surface-alt); color: var(--c-text); }
.flyout-item.active { color: var(--c-accent); font-weight: 600; }

/* Toast */
.toast-container { position: fixed; top: 16px; right: 16px; z-index: 9999; display: flex; flex-direction: column; gap: 6px; }
.toast { padding: 10px 18px; border-radius: 8px; font-size: 13px; color: #fff; box-shadow: 0 4px 12px rgba(0,0,0,.15); animation: slideUp .2s; }
.toast-success { background: #10b981; }
.toast-error { background: #ef4444; }
.toast-warning { background: #f59e0b; color: #1e293b; }
@keyframes slideUp { from { opacity: 0; transform: translateY(10px) } to { opacity: 1; transform: translateY(0) } }

.placeholder-tab { display: flex; flex-direction: column; align-items: center; justify-content: center; height: 60vh; color: var(--c-text-muted); font-size: 16px; gap: 8px; }
</style>
