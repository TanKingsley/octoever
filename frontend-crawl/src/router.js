/* 采集页 hash 路由 —— 零依赖（无 vue-router）。
   子页：驾驶舱 / 站点档案 / 采集源管理 / 采集源详情 / 任务历史 / 审批管理 / 资源大盘 / 告警通知。
   深链：/crawl#/sources/cs_xxx 可直接进入某采集源详情。 */
import { ref } from 'vue'

export const ROUTE = ref('dashboard')     // dashboard | data-sources | sources | source-detail | tasks | usage | approval | alerts
export const PARAMS = ref({})             // source-detail 时 { id }

/* v0.96：告警通知**并入本模块**（原先侧栏那条是整页跳到第 4 个 SPA `/alerts`）。
   子屏状态（总览 / 历史）**放模块层，不放 AlertsView 里** —— `App.vue` 用 `v-if` 挂载视图，
   去 `#/tasks` 再回来会卸载重建，视图内的 ref 会被重置回入口给的默认屏，模块层的不会。
   （同一个理由，`frontend-extraction/src/router.js` 的 `ALERT_TAB` 也是模块层的。）

   ⚠️ **刻意不进 hash**（所以没有 `#/alerts/history`）—— 下面 `parse()` 每次 hashchange 都无条件
   `PARAMS.value = {}`，塞进 PARAMS 会被下一次 hashchange 抹掉。要某个子屏就调 `goAlerts(tab)`。 */
export const ALERT_TAB = ref('overview')  // overview | history

const MAP = {
  '/dashboard': 'dashboard',
  '/data-sources': 'data-sources',
  '/sources': 'sources',
  '/tasks': 'tasks',
  '/usage': 'usage',
  '/approval': 'approval',
  '/alerts': 'alerts',      // v0.96 新增（`/sources/` 前缀分支在前，两者不会撞）
}

function parse() {
  let h = (window.location.hash || '').replace(/^#/, '')
  if (!h) h = '/dashboard'

  // 详情子路由：#/sources/{id}
  if (h.startsWith('/sources/')) {
    const id = h.replace('/sources/', '').trim()
    if (id) {
      ROUTE.value = 'source-detail'
      PARAMS.value = { id }
      return
    }
  }

  const hit = MAP[h] || 'dashboard'
  ROUTE.value = hit
  PARAMS.value = {}
}

export function go(path) {
  const target = '#' + (path.startsWith('/') ? path : '/' + path)
  if (window.location.hash === target) { parse(); return }
  window.location.hash = target
}

/* v0.96：本页有**两个**入口要落**不同**子屏 —— 侧栏点进来要「总览」，任务抽屉的
   「查看告警历史」要「历史」。所以子屏只能由调用方显式给（见上面 ALERT_TAB 的注释）。 */
export function goAlerts(tab) {
  if (tab) ALERT_TAB.value = tab
  go('/alerts')
}

if (typeof window !== 'undefined') {
  window.addEventListener('hashchange', parse)
  if (!window.location.hash) window.location.hash = '#/dashboard'
  parse()
}
