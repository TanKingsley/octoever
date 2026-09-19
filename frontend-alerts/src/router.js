/* 告警通知页 hash 路由 —— 零依赖（无 vue-router），照抄 frontend-crawl/src/router.js。
   子页：告警通知 / 成本管理。
   深链：/alerts#/cost 直达成本管理；只写 /alerts 时落到 #/alerts（告警通知）。 */
import { ref } from 'vue'

export const ROUTE = ref('alerts')        // alerts | cost
export const PARAMS = ref({})             // 本页无子路由，恒为 {}

/* v0.92：告警页内的子屏。**放模块层而不是视图内** —— `App.vue` 用 `v-if` 挂载视图，
   去 `#/cost` 再回来会卸载重建，视图内的 ref 会被重置回默认值，模块层的不会。
   ⚠️ 刻意**不复用 PARAMS**：下面的 `parse()` 每次 hashchange 都无条件 `PARAMS.value = {}`，
   `#/cost` 往返两次就把它抹了 —— 而把它提到模块层的全部意义正是扛住这次往返。
   v0.94：`channels` 屏整屏搬去 `/user`，白名单里随之去掉。带 `?tab=channels` 的旧书签/旧入口
   **静默落到 `rules`**（白名单外 = 不设 TAB，走默认值）—— 这是有意的：那个屏不存在了，
   跳去规则屏比停在空白屏好解释，也无需再加一层「已搬家」提示。 */
export const TAB = ref('rules')
const TABS = ['rules', 'history']

const MAP = {
  '/alerts': 'alerts',
  '/cost': 'cost',
}

function parse() {
  let h = (window.location.hash || '').replace(/^#/, '')
  if (!h) h = '/alerts'
  ROUTE.value = MAP[h] || 'alerts'
  PARAMS.value = {}
}

export function go(path) {
  const target = '#' + (path.startsWith('/') ? path : '/' + path)
  if (window.location.hash === target) { parse(); return }
  window.location.hash = target
}

if (typeof window !== 'undefined') {
  /* 入口决定默认屏：各入口带 `?tab=rules|history` 进来 ——
     主壳侧栏 → rules、爬虫侧栏与两处「查看告警历史」深链 → history。
     （v0.94 前还有一个「门户左栏 icon → channels」，那个入口在 v0.93 就拆了。）
     照抄 `frontend-extraction/src/stores/app.js` 的 `?sys=review` 模式：只在这里读一次 +
     白名单校验 + try/catch（vitest 的 environment 是 node，window 可能不存在）。

     ⚠️ 传的是**目标屏名**，不是来源名。按来源表达不了：主壳里侧栏与任务详情深链同属
     extraction 却要落**不同**屏，只发得出一个 `?from=extraction`。顺带也解掉收发耦合 ——
     以后新增入口不必回头改这里。

     注意 `go()` 只赋 `location.hash`、末尾那行也只赋 hash，都不动 search，
     所以 SPA 内跳转不会把 `?tab=` 冲掉（也不该冲掉：刷新后应回到入口给的默认屏）。 */
  try {
    const t = new URLSearchParams(window.location.search).get('tab')
    if (TABS.includes(t)) TAB.value = t
  } catch (e) { /* 取不到 window/location → 保持默认屏 rules */ }

  window.addEventListener('hashchange', parse)
  if (!window.location.hash) window.location.hash = '#/alerts'
  parse()
}
