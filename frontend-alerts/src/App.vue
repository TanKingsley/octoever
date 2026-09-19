<template>
  <div id="app">
    <!-- 左侧边栏（extraction / crawl 同款）：告警通知 / 成本管理 -->
    <aside class="sidebar" :class="{ collapsed }">
      <div class="sidebar-resize" @mousedown="startResize"></div>

      <div class="sidebar-brand">
        <a href="/" class="logo" title="返回工作台" aria-label="返回工作台">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19,5 12,12 5"/>
          </svg>
        </a>
        <h1>告警通知</h1>
      </div>

      <nav class="sidebar-nav">
        <div v-for="n in navs" :key="n.route" class="nav-item" :class="{ active: ROUTE === n.route }"
             @click="go(n.path)" :title="n.label">
          <span style="display:inline-flex;opacity:.85" v-html="n.icon"></span>
          <span>{{ n.label }}</span>
        </div>
      </nav>

      <div class="sidebar-fold-btn" @click="toggleSidebar" :title="collapsed ? '展开侧栏' : '折叠侧栏'">
        <svg class="sidebar-fold-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/><polyline points="9 9,5 12,9 15"/>
        </svg>
      </div>
    </aside>

    <!-- 主区：**不加 .main-header** —— 两个视图自带 <h2>/<p> 标题，加了会重复一遍。
         .main-body 这层必须留着：布局链是 main.main(flex column) → .main-body(flex:1;min-height:0)
         → 视图内 .tab-content(flex:1) → .split-pane/.cost-split。少一层两页就塌成内容高度。 -->
    <main class="main">
      <div class="main-body">
        <SettingsAlerts v-if="ROUTE === 'alerts'" ref="alertsRef" />
        <SettingsCost v-else-if="ROUTE === 'cost'" ref="costRef" />
      </div>
    </main>

    <!-- busy 条 + 提示队列（行为在 stores/app.js，样式覆盖在 alerts.css） -->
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
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from './stores/app.js'
import { ROUTE, go } from './router.js'
import SettingsAlerts from './views/SettingsAlerts.vue'
import SettingsCost from './views/SettingsCost.vue'

const app = useAppStore()

/* 提示级别 → 图标：颜色之外再给一个不依赖色觉的区分（未知级别退回 alert） */
const TOAST_ICONS = { error: 'alert', warning: 'warn', success: 'check', info: 'info' }
function toastIcon(ty) { return app.icons[TOAST_ICONS[ty] || 'alert'] || '' }

/* ── 导航 ── */
const navs = computed(() => [
  { route: 'alerts', path: '/alerts', label: '告警通知', icon: app.icons.alert },
  { route: 'cost', path: '/cost', label: '成本管理', icon: app.icons.chart },
])

/* 切路由时重新拉数据（两个视图各自 defineExpose 了 loadAlerts / loadCost）。
   视图用 v-if 挂载/卸载，所以必须等 nextTick 后 ref 才在。 */
const alertsRef = ref(null)
const costRef = ref(null)
function loadCurrent() {
  if (ROUTE.value === 'alerts') alertsRef.value?.loadAlerts?.()
  else if (ROUTE.value === 'cost') costRef.value?.loadCost?.()
}
watch(ROUTE, () => nextTick(loadCurrent))

/* ── 侧边栏折叠 / 拖拽调宽（extraction、crawl 同款） ── */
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

/* ── 分栏拖拽 ──────────────────────────────────────────────────────────────
   🔴 这段**不是**两个视图自己的代码 —— 它在主壳 `frontend-extraction/src/views/SettingsView.vue`
   的 onMounted 里（原 :49-62），mousedown 事件委托到三个分栏条上。搬页面时漏搬它，症状是
   「拖拽条看着能拖、实际纹丝不动」。三个选择器组逐一对应：
     .split-divider          → SettingsAlerts 左（规则列表）右（告警历史）
     .cost-split-divider     → SettingsCost 左（成本模型）右（记录）
     .review-stats-divider   → 本页**用不到**（审核页留在主壳），留着是为了与源函数逐字一致
   与原版的唯一差别：具名监听并暴露 teardown，在 onBeforeUnmount 里摘掉（原版从不摘）。 */
function onSplitDown(e) {
  const d = e.target.closest('.split-divider,.review-stats-divider,.cost-split-divider')
  if (!d) return
  const pane = d.parentElement
  const left = pane.querySelector('.split-left,.review-stats-left,.cost-split-left')
  const right = pane.querySelector('.split-right,.review-stats-right,.cost-split-right')
  if (!left || !right) return
  const sX = e.clientX, sL = left.offsetWidth, sR = right.offsetWidth
  function move(ev) { const dx = ev.clientX - sX; const nl = sL + dx, nr = sR - dx; if (nl < 180 || nr < 180) return; left.style.flex = '0 0 ' + nl + 'px'; right.style.flex = '0 0 ' + nr + 'px' }
  function up() { document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up) }
  document.addEventListener('mousemove', move); document.addEventListener('mouseup', up)
}
function setupSplitDrag() { document.addEventListener('mousedown', onSplitDown) }
function teardownSplitDrag() { document.removeEventListener('mousedown', onSplitDown) }

/* ── 手机/窄窗（≤1020px）自动收成 50px 图标栏：首屏 + 跨界只收不开（回宽屏保持用户态） ── */
const NARROW_MQ = window.matchMedia('(max-width: 1020px)')
let _rszTimer = null
function onViewportResize() {
  clearTimeout(_rszTimer)
  _rszTimer = setTimeout(() => { if (NARROW_MQ.matches && !collapsed.value) setCollapsed(true) }, 120)
}

onMounted(() => {
  nextTick(loadCurrent)
  setupSplitDrag()
  if (NARROW_MQ.matches) setCollapsed(true)
  window.addEventListener('resize', onViewportResize)
})
onBeforeUnmount(() => {
  teardownSplitDrag()
  clearTimeout(_rszTimer)
  window.removeEventListener('resize', onViewportResize)
})
</script>
