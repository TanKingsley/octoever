<template>
  <!-- 模块未开通 ⇒ 整壳换成空态（① §7.3）。
       🔴 **服务端拦不住这个页面壳**：`/agent` 同时列在 middleware/tenant.py 的
       `_PUBLIC_EXACT` 与 main.py 的 `_PAGES` 里、**匿名可达**（壳公开、数据接口另有 JWT 门）。
       所以直接敲 URL 仍会进这个 SPA —— 空态只能在 SPA 内渲染，封壳只会把「空态」变成白屏 401。 -->
  <div v-if="!app.moduleOn" class="module-off">
    <div class="module-off-card">
      <h1>智能调度未开通</h1>
      <p>当前空间未开通「智能调度」模块。</p>
      <p class="module-off-hint">该模块由管理员在门户「系统配置 → 空间管理」中按空间开通，开通后刷新本页即可使用。</p>
      <a class="module-off-btn" href="/">← 返回工作台</a>
    </div>
  </div>

  <div v-else id="app">
    <aside class="sidebar" :class="{ collapsed: sidebarCollapsed }">
      <div class="sidebar-resize" @mousedown="startResize"></div>
      <div class="sidebar-brand">
        <a href="/" class="logo" title="返回工作台">←</a>
        <h1 v-show="!sidebarCollapsed">智能调度</h1>
      </div>
      <nav class="sidebar-nav">
        <div v-for="t in TABS" :key="t.key" class="nav-item" :class="{ active: app.activeTab === t.key }"
             @click="app.activeTab = t.key" :title="t.label" style="justify-content:flex-start;">
          <span v-html="t.icon" class="nav-icon"></span>
          <span v-show="!sidebarCollapsed">{{ t.label }}</span>
        </div>
      </nav>
      <div class="sidebar-fold-btn" @click="toggleSidebar" :title="sidebarCollapsed ? '展开侧栏' : '折叠侧栏'">
        <svg class="sidebar-fold-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/>
          <polyline points="9 9,5 12,9 15"/>
        </svg>
      </div>
    </aside>

    <div v-if="app.busy > 0" style="position:fixed;top:0;left:0;right:0;z-index:150;height:2px;background:var(--c-accent);opacity:.8;"></div>

    <main class="main">
      <!-- ⚠️ 两个屏都用 v-if（不是 v-if/v-else）：将来加第三屏时不必回头改结构。
           但 TABS 与这里必须**逐一同步** —— 漏一个的症状是「点了没反应」，不是报错。 -->
      <ChatView v-if="app.activeTab === 'chat'" />
      <ToolsView v-if="app.activeTab === 'tools'" />
    </main>

    <div class="toast-container" style="position:fixed;top:16px;right:16px;z-index:9999;display:flex;flex-direction:column;gap:6px;">
      <div v-for="(t, i) in app.toasts" :key="i"
           :style="{ padding:'10px 18px', borderRadius:'8px', fontSize:'13px', color:'#fff', boxShadow:'0 4px 12px rgba(0,0,0,.15)', background: t.ty === 'error' ? 'var(--c-danger)' : 'var(--c-success)' }">
        {{ t.msg }}
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from './stores/app.js'
import { Icons } from './components/icons.js'
import ChatView from './views/ChatView.vue'
import ToolsView from './views/ToolsView.vue'

const app = useAppStore()

// 两个屏就是全部 —— 没有真路由需求，用 activeTab 状态机，不引 vue-router。
const TABS = [
  { key: 'chat',  label: '对话', icon: Icons.brain },
  { key: 'tools', label: '可用能力', icon: Icons.tool },
]

const sidebarCollapsed = ref(false)

// 统一收/展写宽路径（防 .collapsed 被残留内联 width 顶掉）—— 与 extraction/crawl 同形。
function setCollapsed(v) {
  const el = document.querySelector('.sidebar')
  sidebarCollapsed.value = v
  if (el) el.style.width = v ? '50px' : '188px'
}
function toggleSidebar() { setCollapsed(!sidebarCollapsed.value) }

/* 手机/窄窗（≤1020px）自动收成 50px 图标栏：首屏 + 跨界只收不开（回宽屏保持用户态）。
   ⚠️ extraction 那份还带一个整页横向拖拽（startResize）；本模块只有两个屏，
   拖宽没有意义，故**只留结构占位**（`.sidebar-resize` 的命中区），不实现拖拽。 */
function startResize() {}
const NARROW_MQ = window.matchMedia('(max-width: 1020px)')
let _rszTimer = null
function onViewportResize() {
  clearTimeout(_rszTimer)
  _rszTimer = setTimeout(() => { if (NARROW_MQ.matches && !sidebarCollapsed.value) setCollapsed(true) }, 120)
}

onMounted(async () => {
  await app.bootstrap()
  // 模块未开通就不拉数据了：那些接口此刻**全是 403**，拉了只会刷一屏无意义的错误。
  if (!app.moduleOn) return
  if (NARROW_MQ.matches) setCollapsed(true)
  window.addEventListener('resize', onViewportResize)
})
onBeforeUnmount(() => { window.removeEventListener('resize', onViewportResize) })
</script>
