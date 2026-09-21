/* 提取页的**告警子屏**状态 —— 这是本 SPA 里唯一一个「路由味」的东西，故名 router.js。
   （`frontend-alerts` 那份同名的文件是真的路由；提取没有，它靠 `stores/app.js` 的
   `activeTab` 状态机，见 v0.90 起的结构。）

   ⚠️ **`activeTab` 才是权威**，这里只多存一个「告警子屏是规则还是历史」。理由见下面
   `stores/hash.js` 的注释：全仓约 20 处 `app.activeTab = 'x'` 直接赋值，改造成真路由是
   高风险大重构；而子屏状态挂模块层（`App.vue` 用 v-if 挂载视图，去别的 tab 再回来会卸载重建，
   放视图内的 ref 会被重置回默认屏）。

   v0.96：告警通知从独立顶层页 `/alerts` 并回本模块（`/extraction#/alerts`）。 */
import { ref } from 'vue'

/* v0.99 起四屏：mine（我的个人规则）| rules（通用规则）| templates（模板库）| history。
   ⚠️ `rules` 这个名字**不能改** —— 它既是 `ALERT_TAB` 的默认值，也是历史深链落点；
   新加的两屏各是一个新键，改名会打断既有状态。白名单只保证「值合法」，
   **能不能进那一屏由视图按 `/auth/me` 的能力判定**（见 `AlertsView.vue` 的 `TABS`/`watch`）。 */
export const ALERT_TAB = ref('rules')
const TABS = ['mine', 'rules', 'templates', 'history']

export function setAlertTab(t) {
  if (TABS.includes(t)) ALERT_TAB.value = t
}
