/* 提取页的**告警子屏**状态 —— 这是本 SPA 里唯一一个「路由味」的东西，故名 router.js。
   （`frontend-alerts` 那份同名的文件是真的路由；提取没有，它靠 `stores/app.js` 的
   `activeTab` 状态机，见 v0.90 起的结构。）

   ⚠️ **`activeTab` 才是权威**，这里只多存一个「告警子屏是规则还是历史」。理由见下面
   `stores/hash.js` 的注释：全仓约 20 处 `app.activeTab = 'x'` 直接赋值，改造成真路由是
   高风险大重构；而子屏状态挂模块层（`App.vue` 用 v-if 挂载视图，去别的 tab 再回来会卸载重建，
   放视图内的 ref 会被重置回默认屏）。

   v0.96：告警通知从独立顶层页 `/alerts` 并回本模块（`/extraction#/alerts`）。 */
import { ref } from 'vue'

export const ALERT_TAB = ref('rules')     // rules | history
const TABS = ['rules', 'history']

export function setAlertTab(t) {
  if (TABS.includes(t)) ALERT_TAB.value = t
}
