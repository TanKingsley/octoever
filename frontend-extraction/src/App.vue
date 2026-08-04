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
/* ══ 全局布局（匹配 extraction.css 设计系统）══ */
:root {
  --c-bg: #f8fafc; --c-surface: #ffffff; --c-surface-alt: #f9fafb;
  --c-border: #e2e8f0; --c-border-light: #f1f5f9;
  --c-text: #1e293b; --c-text-muted: #94a3b8; --c-accent: #3b82f6;
  --c-warning: #f59e0b;
}
[data-theme="dark"] {
  --c-bg: #0f172a; --c-surface: #1e293b; --c-surface-alt: #1a2332;
  --c-border: #334155; --c-border-light: #1e293b;
  --c-text: #e2e8f0; --c-text-muted: #64748b;
}

* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: var(--c-bg); color: var(--c-text); font-size: 13px; line-height: 1.5; overflow: hidden; height: 100vh; }

.app-shell { display: flex; height: 100vh; }

/* ══ Sidebar ══ */
.sidebar {
  width: 200px; min-width: 56px; flex-shrink: 0;
  background: var(--c-surface); border-right: 1px solid var(--c-border);
  display: flex; flex-direction: column; position: relative; transition: width .2s;
  overflow: hidden;
}
.sidebar.collapsed { width: 56px; }
.sidebar-resize { position: absolute; right: 0; top: 0; bottom: 0; width: 3px; cursor: col-resize; z-index: 10; }
.sidebar-resize:hover { background: var(--c-accent); }
.sidebar-brand { display: flex; align-items: center; gap: 8px; padding: 16px 12px; border-bottom: 1px solid var(--c-border-light); white-space: nowrap; }
.sidebar-brand .logo { font-size: 20px; text-decoration: none; color: var(--c-accent); font-weight: 700; flex-shrink: 0; }
.sidebar-brand h1 { font-size: 15px; font-weight: 700; color: var(--c-text); }
.sidebar-nav { flex: 1; overflow-y: auto; padding: 8px 0; }
.nav-item {
  display: flex; align-items: center; gap: 8px; padding: 9px 12px; cursor: pointer;
  color: var(--c-text-muted); font-size: 13px; border-left: 3px solid transparent;
  transition: all .15s; white-space: nowrap; position: relative;
}
.nav-item:hover { background: var(--c-surface-alt); color: var(--c-text); }
.nav-item.active { background: #eff6ff; color: var(--c-accent); border-left-color: var(--c-accent); font-weight: 600; }
.nav-icon { width: 16px; height: 16px; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; }
.nav-icon svg { width: 16px; height: 16px; }
.nav-label { overflow: hidden; text-overflow: ellipsis; }
.nav-badge {
  margin-left: auto; background: var(--c-accent); color: #fff; font-size: 10px;
  padding: 1px 6px; border-radius: 10px; font-weight: 600;
}
.sidebar-fold-btn {
  padding: 8px; text-align: center; cursor: pointer; border-top: 1px solid var(--c-border-light);
  color: var(--c-text-muted); flex-shrink: 0;
}
.sidebar-fold-btn svg { width: 18px; height: 18px; }
.sidebar-fold-btn:hover { color: var(--c-accent); }

/* flyout */
.nav-flyout { position: relative; }
.flyout-menu {
  display: none; position: absolute; left: 100%; top: 0; background: var(--c-surface);
  border: 1px solid var(--c-border); border-radius: 8px; box-shadow: 0 4px 16px rgba(0,0,0,.1);
  min-width: 140px; z-index: 50; padding: 4px 0;
}
.nav-flyout:hover .flyout-menu { display: block; }
.flyout-item { padding: 7px 14px; font-size: 12px; cursor: pointer; color: var(--c-text-muted); }
.flyout-item:hover { background: var(--c-surface-alt); color: var(--c-text); }
.flyout-item.active { color: var(--c-accent); font-weight: 600; }

/* ══ Main ══ */
.main-content { flex: 1; overflow-y: auto; padding: 20px 24px; }

/* ══ Page Header ══ */
.main-header { padding: 20px 24px 0; display: flex; align-items: flex-start; justify-content: space-between; background: linear-gradient(180deg,#f8faff 0%,transparent 100%); }
.main-header h2 { font-size: 20px; font-weight: 700; letter-spacing: -0.5px; margin-bottom: 2px; }
.main-header p { font-size: 12px; color: var(--c-text-muted); }

/* ══ Shared Components ══ */
.stat-cards { display: flex; gap: 12px; flex-wrap: wrap; }
.stat-card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 12px 18px; text-align: center; min-width: 72px; }
.stat-card .stat-num { font-size: 22px; font-weight: 700; display: block; line-height: 1.2; }
.stat-card .stat-label { font-size: 11px; color: var(--c-text-muted); }

.toolbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }

.card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px 16px; display: flex; flex-direction: column; gap: 8px; transition: box-shadow .15s; }
.card:hover { box-shadow: 0 2px 8px rgba(0,0,0,.06); }
.card.disabled { opacity: 0.5; }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.card-title { font-weight: 600; font-size: 14px; color: var(--c-text); }
.card-actions { display: flex; gap: 6px; }
.card-body { display: flex; gap: 8px; align-items: center; font-size: 12px; flex-wrap: wrap; }

table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; padding: 8px 10px; border-bottom: 2px solid var(--c-border); font-weight: 600; color: var(--c-text-muted); font-size: 11px; text-transform: uppercase; letter-spacing: .3px; white-space: nowrap; }
td { padding: 8px 10px; border-bottom: 1px solid var(--c-border-light); }
tr:hover td { background: var(--c-surface-alt); }

.status-tag { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 500; }
.badge { display: inline-block; background: var(--c-surface-alt); padding: 2px 8px; border-radius: 4px; font-size: 11px; color: var(--c-text-muted); }

.modal-overlay { position: fixed; inset: 0; background: rgba(15,23,42,.5); display: flex; align-items: center; justify-content: center; z-index: 100; animation: fadeIn .15s; }
.modal { background: var(--c-surface); border-radius: 12px; padding: 24px; max-width: 640px; width: 90%; max-height: 80vh; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; box-shadow: 0 8px 32px rgba(0,0,0,.12); animation: slideUp .2s; }
.modal h3 { margin: 0; font-size: 16px; font-weight: 700; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--c-border-light); }
@keyframes fadeIn { from { opacity: 0 } to { opacity: 1 } }
@keyframes slideUp { from { opacity: 0; transform: translateY(10px) } to { opacity: 1; transform: translateY(0) } }

.pager { display: flex; gap: 8px; align-items: center; justify-content: center; padding: 8px 0; }
.pager button { padding: 4px 12px; border: 1px solid var(--c-border); border-radius: 4px; background: var(--c-surface); cursor: pointer; font-size: 12px; }
.pager button:disabled { opacity: .4; cursor: not-allowed; }
.pager span { font-size: 12px; color: var(--c-text-muted); }

.empty { text-align: center; padding: 48px 20px; color: var(--c-text-muted); font-size: 14px; }

/* ══ Form Controls ══ */
.input, select.input {
  padding: 7px 10px; border: 1px solid var(--c-border); border-radius: 6px;
  font-size: 13px; background: var(--c-surface); color: var(--c-text);
  outline: none; transition: border-color .15s;
}
.input:focus { border-color: var(--c-accent); box-shadow: 0 0 0 2px rgba(59,130,246,.15); }
label { font-size: 13px; color: var(--c-text-muted); display: flex; flex-direction: column; gap: 4px; font-weight: 500; }
.btn {
  padding: 6px 14px; border: 1px solid var(--c-border); border-radius: 6px; cursor: pointer;
  font-size: 13px; background: var(--c-surface); color: var(--c-text);
  display: inline-flex; align-items: center; gap: 4px; transition: all .15s; white-space: nowrap;
}
.btn:hover { background: var(--c-surface-alt); }
.btn:disabled { opacity: .4; cursor: not-allowed; }
.btn-primary { background: var(--c-accent); color: #fff; border-color: var(--c-accent); }
.btn-primary:hover { background: #2563eb; }
.btn-sm { padding: 3px 8px; border: 1px solid var(--c-border); border-radius: 4px; cursor: pointer; font-size: 11px; background: var(--c-surface); color: var(--c-text); }
.btn-sm:hover { background: var(--c-surface-alt); }
.btn-danger { color: #ef4444; border-color: #fecaca; }
.btn-danger:hover { background: #fef2f2; }
.btn-success { background: #10b981; color: #fff; border-color: #10b981; }
.btn-success:hover { background: #059669; }
.text-muted { color: var(--c-text-muted); font-size: 12px; }

/* progress bar */
.progress-bar { width: 70px; height: 6px; background: #e5e7eb; border-radius: 3px; overflow: hidden; display: inline-block; vertical-align: middle; margin-right: 4px; }
.progress-bar div { height: 100%; border-radius: 3px; transition: width .3s; }

/* table-wrap for overflow */
.table-wrap { overflow-x: auto; border: 1px solid var(--c-border); border-radius: 8px; }

/* Toast */
.toast-container { position: fixed; top: 16px; right: 16px; z-index: 9999; display: flex; flex-direction: column; gap: 6px; }
.toast { padding: 10px 18px; border-radius: 8px; font-size: 13px; color: #fff; box-shadow: 0 4px 12px rgba(0,0,0,.15); animation: slideUp .2s; }
.toast-success { background: #10b981; }
.toast-error { background: #ef4444; }
.toast-warning { background: #f59e0b; color: #1e293b; }

/* Placeholder */
.placeholder-tab { display: flex; flex-direction: column; align-items: center; justify-content: center; height: 60vh; color: var(--c-text-muted); font-size: 16px; gap: 8px; }

/* Sub tabs */
.sub-tabs { display: flex; gap: 0; border-bottom: 2px solid var(--c-border); margin-bottom: 4px; }
.sub-tab { padding: 8px 16px; border: none; background: none; cursor: pointer; font-size: 13px; color: var(--c-text-muted); border-bottom: 2px solid transparent; margin-bottom: -2px; transition: all .15s; }
.sub-tab:hover { color: var(--c-text); }
.sub-tab.active { color: var(--c-accent); border-bottom-color: var(--c-accent); font-weight: 600; }

/* Split pane */
.split-pane { display: flex; gap: 12px; flex: 1; min-height: 0; }
.list-panel { width: 280px; flex-shrink: 0; overflow-y: auto; border: 1px solid var(--c-border); border-radius: 8px; background: var(--c-surface); }
.list-item { display: flex; gap: 8px; align-items: center; padding: 10px 12px; cursor: pointer; border-bottom: 1px solid var(--c-border-light); font-size: 13px; transition: background .1s; }
.list-item:hover { background: var(--c-surface-alt); }
.list-item.active { background: #eff6ff; border-left: 3px solid var(--c-accent); }
.detail-panel { flex: 1; background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 8px; padding: 20px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
</style>
