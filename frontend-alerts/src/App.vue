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
         → 视图内 .tab-content(flex:1) → 告警页是 .tab-pane（v0.92 三屏）、成本页是 .cost-split。
         少一层两页就塌成内容高度。 -->
    <main class="main">
      <div class="main-body">
        <!-- 访问闸门（v0.91）：判定中 / 无权时**不挂载任何视图** —— 视图一挂载就会各自拉数据，
             后端返 403 而两页的读路径又都是静默 catch，结果是「一片空白 + 网络面板全红」。 -->
        <div v-if="gate === null" class="empty-fill">正在检查访问权限…</div>
        <div v-else-if="!gate.ok" class="empty-fill">
          <div style="font-size:14px;font-weight:600;color:var(--c-text);margin-bottom:6px">无权访问告警配置</div>
          <div style="font-size:12px">需要分析师及以上权限，请联系管理员开通</div>
          <a href="/" style="margin-top:14px;font-size:12px">← 返回工作台</a>
        </div>
        <template v-else>
          <SettingsAlerts v-if="ROUTE === 'alerts'" ref="alertsRef" />
          <SettingsCost v-else-if="ROUTE === 'cost'" ref="costRef" />
        </template>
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

/* ── 访问闸门（v0.91）────────────────────────────────────────────────────────
   后端把 /alerts 读侧统一收到 analyst+（`routes_alerts.py` 二十个端点全过 `_require_role`），
   而两页的读路径失败几乎全是**静默 catch** —— 后端一返 403，用户看到的是**空白**，
   比报错更费解。所以闸门放在外壳判一次：成本页也读 /channels，一处管两页。

   阈值**不写死 60**：`/auth/me` 下发的 `permissions` 就是后端那张能力表
   （`utils/permissions.PERMISSIONS`），这里只做大小比较，判据仍以服务端为准 ——
   取两页能力门槛的**较大值**，后端表一改前端自动跟随。
   `permissions` 缺失（匿名，或 get_user_info 的异常分支）→ `Infinity` → 一律当**拒绝**。

   `gate === null` = 判定中，此时不挂载视图，故不会有任何 /api/v1/alerts/* 请求发出。 */
const gate = ref(null)
async function checkAccess() {
  let level = -1, perms = {}
  try {
    // 刻意用裸 fetch 而非 app.api：后者遇 401 会 localStorage.clear() 并整页跳 /login ——
    // 一个只读的准入判定不该带那种副作用（未登录看 /alerts 时给提示就够了）。
    const r = await fetch('/api/v1/auth/me', { credentials: 'include' })
    if (r.ok) { const me = await r.json(); level = Number(me.level) || 0; perms = me.permissions || {} }
  } catch (e) { /* 网络失败 → level 保持 -1，下面按拒绝处理 */ }
  const need = Math.max(perms.alert ?? Infinity, perms.cost ?? Infinity)
  gate.value = { ok: level >= need, need }
}
const allowed = computed(() => gate.value?.ok === true)

/* 切路由时重新拉数据（两个视图各自 defineExpose 了 loadAlerts / loadCost）。
   视图用 v-if 挂载/卸载，所以必须等 nextTick 后 ref 才在。 */
const alertsRef = ref(null)
const costRef = ref(null)
function loadCurrent() {
  if (!allowed.value) return  // 无权时视图根本没挂，ref 恒为 null；挡在这里省一次 nextTick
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
     .split-divider          → v0.92 起本页**已无消费者**（告警页从左右分栏改成三屏，见
                               SettingsAlerts.vue）；但审核页在主壳仍用它，且这行要和源函数
                               逐字一致 —— **别看着「本页没用」就剪掉**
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

onMounted(async () => {
  await checkAccess()      // 先判准入，再决定挂不挂视图（判定期间视图不存在，故无请求）
  await nextTick()         // 视图这时才挂上，ref 才在
  loadCurrent()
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
