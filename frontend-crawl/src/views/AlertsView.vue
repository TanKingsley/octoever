<template>
  <div class="tab-content">
    <!-- 页头**自绘**（App.vue 的 .main-header 把 alerts 排除了）：要的是一条「总览 / 历史」
         seg 控件，塞不进那边只有 primary/secondary 两个按钮的槽。
         左边标题、右边控件组**始终只有两个孩子**，否则 justify-content:space-between 会把
         seg 条挤到中间。 -->
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:14px;flex-shrink:0;">
      <div><h2>告警通知</h2><p>采集源告警总览与投递历史 · 规则本身按采集源配置（编辑采集源 → ⑥ 告警）</p></div>
      <div style="display:flex;align-items:center;gap:8px;">
        <!-- 复用共享样式表里已有的 .seg-control / .seg-btn（extraction.css:1022 起）—— 零新增共享 CSS。
             role/aria 是必须补的：.seg-btn 只是个 <button>，`.active` 类对读屏毫无意义。 -->
        <div class="seg-control" role="tablist">
          <button v-for="t in TABS" :key="t" class="seg-btn" :class="{active:ALERT_TAB===t}"
                  role="tab" :aria-selected="ALERT_TAB===t" @click="openTab(t)">{{TAB_LABELS[t]}}
          </button>
        </div>
      </div>
    </div>

    <!-- 准入闸门：判定中 / 无权时**不挂载任何子屏** —— 它们一挂载就各自拉 /api/v1/alerts/*，
         后端返 403 而两条读路径都是静默 catch，结果是「一片空白 + 网络面板全红」。
         （爬虫此前没有这道门，是因为它整页跳到 /alerts，那边有门 —— 并进来之后必须自带。） -->
    <div v-if="gate === null" class="empty-fill">正在检查访问权限…</div>
    <div v-else-if="!gate.ok" class="empty-fill">
      <span v-html="app.icons.lock" style="width:34px;height:34px;display:inline-flex;opacity:.3;margin-bottom:12px;"></span>
      <div style="font-size:14px;font-weight:600;color:var(--c-text);margin-bottom:6px;">无权访问告警配置</div>
      <div style="font-size:12px;">需要分析师及以上权限，请联系管理员开通</div>
    </div>
    <template v-else>
      <!-- `class="tab-pane"` 落在这里（而不是各自组件内部）是**故意**的：scoped CSS 会给
           子组件的根元素也打上本组件的 scope id，所以这两个类能直接命中它们。
           但要求两个子组件都是**单根** —— 多根（fragment）时 Vue 不继承 class 且会告警。 -->
      <SourceAlertOverview v-if="ALERT_TAB==='overview'" class="tab-pane" />
      <AlertHistoryPane v-else class="tab-pane" />
    </template>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { ALERT_TAB } from '../router.js'
import SourceAlertOverview from '../components/SourceAlertOverview.vue'
import AlertHistoryPane from '../components/AlertHistoryPane.vue'

const app = useAppStore()

const TABS = ['overview', 'history']
const TAB_LABELS = { overview: '总览', history: '历史' }
/* 子屏状态在**模块层**（见 router.js 的 ALERT_TAB）—— 所以切屏不是本地 ref，而是写那个。
   两屏都用 v-if 挂载/卸载，各自 onMounted 拉自己的数据（总览读 /targets、历史读 /history）。 */
function openTab(t) { ALERT_TAB.value = t }

/* 与 `frontend-alerts/src/App.vue` 的闸门同源（阈值的唯一事实源仍然后端那张能力表）：
   只做大小比较，不在这里写死 60。`permissions` 缺失（匿名 / get_user_info 异常分支）→ Infinity
   → 一律当拒绝。刻意用**裸 fetch**：`app.api` 遇 401 会 localStorage.clear() 并整页跳 /login，
   一个只读的准入判定不该带那种副作用。 */
const gate = ref(null)
async function checkAccess() {
  let level = -1
  try {
    const r = await fetch('/api/v1/auth/me', { credentials: 'include' })
    if (r.ok) { const me = await r.json(); level = Number(me.level) || 0; gate.value = { ok: level >= (me.permissions?.alert ?? Infinity) }; return }
  } catch (e) { /* 网络失败 → 按拒绝处理 */ }
  gate.value = { ok: false }
}

onMounted(checkAccess)
</script>

<style scoped>
.tab-content{display:flex;flex-direction:column;flex:1;min-height:0;gap:12px}
/* 子屏容器（**刻意单独一条、刻意不带 gap**）：历史屏的工具栏（border-bottom:none + 上圆角）
   与历史卡片（border-top:none + 下圆角）是拼成一整块的，中间裂出 12px 白缝就散架。 */
.tab-pane{display:flex;flex-direction:column;flex:1;min-height:0}
/* .seg-control 是 overflow:hidden，会把默认焦点环整个裁掉 */
.seg-btn:focus-visible{outline:2px solid var(--c-accent);outline-offset:-2px}
h2{font-size:20px;font-weight:700;margin:0}
h2+p{font-size:12px;color:var(--c-text-muted);margin:4px 0 0}
</style>
