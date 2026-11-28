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
      <!-- 收起 / 展开：与智能调度侧栏同形（2026-11-26 用户要求各页同步）。
           字形 = 短竖栏 + 单个折入箭头（18px），视觉上只是一枚 28px 幽灵钮；
           🔴 通栏整条仍可点，⛔ 别把点击区缩到那 28px 里。样式在 extraction.css。 -->
      <div class="sidebar-fold-btn" role="button" tabindex="0"
           @click="toggleSidebar"
           @keydown.enter.prevent="toggleSidebar" @keydown.space.prevent="toggleSidebar"
           :title="sidebarCollapsed ? '展开侧栏' : '折叠侧栏'"
           :aria-label="sidebarCollapsed ? '展开侧栏' : '折叠侧栏'">
        <svg class="sidebar-fold-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
          <path d="M5 6v12"/>
          <polyline points="15 8.5,11.5 12,15 15.5"/>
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

    <!-- 提示队列（失败/部分成功才入队；成功类已按采集同口径清掉）。
         行为在 `stores/app.js`（8s 自走 / 同文案合并 `×N` / 上限 4 先挤非 error / 按 id 关），
         ⚠️ 样式写在本文件的 `<style>` 里 —— `extraction.css` 的 `.toast*` 是**与采集共用的
         红线文件**（采集那套正是靠 crawl.css 同名覆盖的），提取这边同理只在自己 bundle 里覆盖。 -->
    <div class="toast-container" v-if="app.toasts.length">
      <button v-if="app.toasts.length > 1" class="toast-clear" type="button" @click="app.clearToasts()">全部关闭</button>
      <div v-for="t in app.toasts" :key="t.id" :class="['toast', 'toast-' + t.ty]"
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

/* 提示图标：`ty → icons.js 的键`（⚠️ 采集那边用的是 `warn`，本仓 icons.js 里叫 `warning` ——
   按下标取图标时，键写错不会报错，只会**静默没有图标**，所以这里对着 `components/icons.js` 的键名写）*/
const TOAST_ICONS = { error: 'alert', warning: 'warning', success: 'check', info: 'info' }
function toastIcon(ty) { return app.icons[TOAST_ICONS[ty] || 'alert'] || '' }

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
/* 提示队列 —— ⚠️ `extraction.css` 里那套 `.toast*` 是**与采集/爬虫共用的红线文件**
   （采集侧的同款覆盖写在 crawl.css，那儿注释写着「改不得」），提取这边同理**只在本文件覆盖**：
   本文件的样式只进提取自己的 bundle，作用域天然限定。
   ① 位置：右上 → **右下**，与采集一致（error 要停 8s，压住页头/主标题比压住右下角糟得多）。
   ② 配色：原来这边把 `-success/-error/-warning` 覆盖成**实色**，而 `color` 仍继承共用表里的
      深红/深棕 ⇒ 深字压深底。改回共用样式表的**浅底深字**（与采集同一套观感）。 */
.toast-container { position: fixed; top: auto; bottom: 20px; left: auto; right: 20px; transform: none;
  z-index: 9999; display: flex; flex-direction: column; align-items: flex-end; gap: 8px;
  max-height: calc(100vh - 40px); overflow-y: auto; }
.toast { display: flex; align-items: flex-start; gap: 8px; text-align: left;
  padding: 10px 10px 10px 12px; border-radius: 10px; font-weight: 500;
  max-width: min(420px, calc(100vw - 40px)); animation: slideUp .22s cubic-bezier(.2,.8,.3,1); }
@keyframes slideUp { from { opacity: 0; transform: translateY(10px) } to { opacity: 1; transform: translateY(0) } }
.toast-ic { flex: none; display: inline-flex; margin-top: 1px; opacity: .8; }
.toast-tx { flex: 1; min-width: 0; line-height: 1.5; word-break: break-word; }
/* 合并计数徽标：批量操作下「同一条重复 N 次」一眼可见，比堆 N 个长条可读 */
.toast-n { flex: none; font-size: 11px; font-weight: 700; padding: 1px 6px; border-radius: 99px;
  background: color-mix(in srgb, currentColor 14%, transparent); opacity: .8; }
.toast-x { flex: none; width: 20px; height: 20px; padding: 0; border: 0; border-radius: 6px;
  background: none; color: inherit; opacity: .5; font-size: 15px; line-height: 1; cursor: pointer;
  font-family: inherit; transition: opacity .15s, background-color .15s; }
.toast-x:hover { opacity: 1; background: color-mix(in srgb, currentColor 12%, transparent); }
.toast-clear { pointer-events: auto; align-self: flex-end; padding: 3px 10px; border-radius: 99px;
  border: 1px solid var(--c-border); background: var(--c-surface); color: var(--c-text-muted);
  font-size: 11px; font-family: inherit; cursor: pointer; transition: color .15s, border-color .15s; }
.toast-clear:hover { color: var(--c-text); border-color: var(--c-text-muted); }
@media (max-width: 760px) {
  .toast-container { left: 12px; right: 12px; bottom: 12px; align-items: stretch; }
  .toast { max-width: none; }
}
/* ════ 两击删除确认（v0.38.3）：首击红实底 + 「确认删除」，二击才真删；无弹窗 / 无 toast ════
   与采集 `frontend-crawl/src/crawl.css` 的 `.arm-on/.arm-txt` **同族同义**（门户那份在
   `static/css/app.css`）；两页不共用样式表，所以各写一份、语义必须保持一致。
   ⛔ 别把这段搬进 `extraction.css` —— 那份是与采集共用的红线文件。
   `.arm-on` 加在任意删除按钮上即整钮红实底白字，内层文字用 `.arm-txt`；
   一键武装互斥与 4s 撤防由各组件 `lib/arm.js` 的 useArmConfirm 维护。 */
.arm-on,.arm-on:hover{background:var(--c-danger,#ef4444)!important;border-color:var(--c-danger,#ef4444)!important;
  color:#fff!important;box-shadow:0 4px 12px -4px rgba(239,68,68,.5)}
[data-theme="dark"] .arm-on,[data-theme="dark"] .arm-on:hover{background:#dc3a3a!important;border-color:#dc3a3a!important;
  box-shadow:0 4px 12px -4px rgba(255,80,80,.45)}
.arm-txt{font-size:12px;font-weight:600;letter-spacing:.2px;white-space:nowrap;line-height:1.4}
/* 小图标钮武装后变实底小胶囊（原定宽 32 圆钮放不下文案） */
.btn-icon.arm-on{width:auto;height:auto;min-width:64px;padding:2px 10px;border-radius:8px}
.btn-sm.arm-on{padding:3px 10px;border-radius:7px}
/* 🔴 `extraction.css:90` 的 `.btn-icon:hover{transform:scale(1.1)}` 与
   `.btn-icon.hover-red:hover{color:#ef4444!important}` **特异性更高**，不压回去就会出现
   「红底红字看不见」/「武装钮被放大」。武装态恒白字、恒不缩放。 */
.btn-icon.arm-on:hover{transform:none}
.arm-on.hover-red,.arm-on.hover-red:hover{color:#fff!important}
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
