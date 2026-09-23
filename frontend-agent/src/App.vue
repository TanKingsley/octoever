<template>
  <!-- 🔴 空态判据是「**一个可显示的屏都没有**」，**不是** `!moduleOn`。
       平台级配置屏（外部工具）不归模块开关管：某个空间关掉智能调度时，
       平台管理员仍必须改得动它 —— 否则那个空间一关，全平台的配置入口一起消失。
       （改写前就是 `v-if="!app.moduleOn"` 包住整壳，搬进来的屏会跟着一起没。）

       🔴 **服务端拦不住这个页面壳**：`/agent` 同时列在 middleware/tenant.py 的
       `_PUBLIC_EXACT` 与 main.py 的 `_PAGES` 里、**匿名可达**（壳公开、数据接口另有 JWT 门）。
       所以直接敲 URL 仍会进这个 SPA —— 空态只能在 SPA 内渲染，封壳只会把「空态」变成白屏 401。 -->
  <div v-if="!tabs.length" class="module-off">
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
        <template v-for="t in tabs" :key="t.key">
          <!-- 平台配置屏与业务屏之间的一条分界线：它**不是**本模块的功能，
               而是「平台级配置」。这个区分在界面上要看得见（docs/mcp-skill-design.md §5.1）。 -->
          <div v-if="t.sep" class="nav-sep"></div>
          <div class="nav-item" :class="{ active: app.activeTab === t.key }"
               @click="app.activeTab = t.key" :title="t.label" style="justify-content:flex-start;">
            <span v-html="t.icon" class="nav-icon"></span>
            <span v-show="!sidebarCollapsed">{{ t.label }}</span>
          </div>
        </template>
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
      <!-- ⚠️ 每一屏都用 v-if（不是 v-if/v-else），新增一屏不必回头改结构。
           但 `tabs` 与这里必须**逐一同步** —— 漏一个的症状是「点了没反应」，不是报错。 -->
      <ChatView v-if="app.activeTab === 'chat'" />
      <ToolsView v-if="app.activeTab === 'tools'" />
      <ExtView v-if="app.activeTab === 'ext'" />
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
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from './stores/app.js'
import { Icons } from './components/icons.js'
import ChatView from './views/ChatView.vue'
import ToolsView from './views/ToolsView.vue'
import ExtView from './views/ExtView.vue'

const app = useAppStore()

/* 可显示的屏 —— 状态机不引 vue-router（没有真路由需求）。
   🔴 **两组的开关不是同一个**，这是本文件最容易写错的地方：
     · 对话 / 可用能力 —— 归**模块开关**（`features.agent`，缺键=开，① 商业分层）
     · 外部工具       —— 归**平台配置权**（`can_configure_external_tools`，缺键=关）
   平台配置必须在该模块关掉时仍可达，所以它**不**在 `moduleOn` 里。
   ⚠️ 非超管**连骨架都不给**（而不是"渲染出来、点了 403" —— 后者教用户去点一个必然失败的东西）。 */
const tabs = computed(() => {
  const out = []
  if (app.moduleOn) {
    out.push({ key: 'chat',  label: '对话',     icon: Icons.brain })
    out.push({ key: 'tools', label: '可用能力', icon: Icons.tool })
  }
  if (app.canConfigureExternal) {
    out.push({ key: 'ext', label: '外部工具', icon: Icons.nodes, sep: out.length > 0 })
  }
  return out
})

/* 🔴 `activeTab` 的初值不能写死 `'chat'`：超管进**未开通**的空间时根本没有 chat，
   主区会是一片空白 —— **不报错，只是什么都没有**。跟着可用的屏走。 */
watch(tabs, (list) => {
  if (!list.some(t => t.key === app.activeTab)) {
    app.activeTab = list.length ? list[0].key : 'chat'
  }
}, { immediate: true })

const sidebarCollapsed = ref(false)

// 统一收/展写宽路径（防 .collapsed 被残留内联 width 顶掉）—— 与 extraction/crawl 同形。
function setCollapsed(v) {
  const el = document.querySelector('.sidebar')
  sidebarCollapsed.value = v
  if (el) el.style.width = v ? '50px' : '188px'
}
function toggleSidebar() { setCollapsed(!sidebarCollapsed.value) }

/* 手机/窄窗（≤1020px）自动收成 50px 图标栏：首屏 + 跨界只收不开（回宽屏保持用户态）。
   ⚠️ extraction 那份还带一个整页横向拖拽（startResize）；本模块的屏都很窄，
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
  // ⚠️ 响应式侧栏**不跟着模块开关早退**：超管在未开通的空间里仍会看到「外部工具」那一屏
  // （见 `tabs` 的注释），窄窗下同样要收成图标栏。
  if (NARROW_MQ.matches) setCollapsed(true)
  window.addEventListener('resize', onViewportResize)
})
onBeforeUnmount(() => { window.removeEventListener('resize', onViewportResize) })
</script>
