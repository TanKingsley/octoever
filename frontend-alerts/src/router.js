/* 成本管理页 hash 路由 —— 零依赖（无 vue-router），照抄 frontend-crawl/src/router.js。

   v0.96：**告警通知已并回爬虫 / 提取各自的模块子页**（`/crawl#/alerts`、`/extraction#/alerts`），
   本 SPA 从此只剩 **成本管理** 一屏。随之删掉的是：
     · `TAB` 与那套 `?tab=rules|history` 的入口契约 —— 对外已无任何 `?tab=` 链接；
       带 `?tab=` 的旧书签现在是**无害的**（search 里多一个没人读的参数，照常落成本页）。
     · 告警视图与它的章鱼空状态组件（`views/SettingsAlerts.vue` / `components/AlertHistoryToggle.vue`）。
   保留 `ROUTE` 这个 ref（即使今天只有一个取值）：`App.vue` 的侧栏高亮、视图分支、以及
   `watch(ROUTE)` 的那次重新拉数据都挂在它上面，抽掉它是一次没有收益的改动。

   v0.97：外壳路径由 `/alerts` **正名为 `/cost`**（本 SPA 只剩成本管理，再叫 alerts 名不副实）。
   老地址 `/alerts` 由后端保留 307 跳转（`main.py`），历史书签仍可用 —— 它落到 `/cost`，
   fragment 按 RFC 由浏览器继承，故 `/alerts#/cost` 会变成 `/cost#/cost`，下面照常认。 */
import { ref } from 'vue'

export const ROUTE = ref('cost')          // cost（唯一取值）
export const PARAMS = ref({})             // 本页无子路由，恒为 {}

const MAP = {
  '/cost': 'cost',
}

function parse() {
  let h = (window.location.hash || '').replace(/^#/, '')
  if (!h) h = '/cost'
  // 认不得的 hash 一律落到成本页（唯一一屏）—— 这里**不**做「停在原地」：
  // 没有第二屏可停，回落目标唯一，不存在「静默改掉地址栏」的歧义。
  ROUTE.value = MAP[h] || 'cost'
  PARAMS.value = {}
}

export function go(path) {
  const target = '#' + (path.startsWith('/') ? path : '/' + path)
  if (window.location.hash === target) { parse(); return }
  window.location.hash = target
}

if (typeof window !== 'undefined') {
  window.addEventListener('hashchange', parse)
  if (!window.location.hash) window.location.hash = '#/cost'
  parse()
}
