/* 一层**很薄的** hash ↔ `activeTab` 同步（v0.96），只为让 `/extraction#/alerts` 这种
   深链进得来、也让每个 tab 的地址能被复制出去。

   🔴 **`activeTab` 仍然是唯一权威，状态机本身一个字没动。** 本仓约 20 处
   `app.activeTab = 'x'` 直接赋值（App.vue / SchedulesView / ReviewDeskView / …），
   其中若干是「先设筛选再跳」的同一 tick 操作 —— 把它们改造成真路由是高风险大重构。
   这层 watch 是**零调用点改动**的加法，不想要了整段删掉即可。

   三个必须守住的约定：
   ① **没有 hash 时什么都不做** —— `/extraction?sys=review` 那条深链（`stores/app.js`
      在 store 创建期读 `?sys=`）不能被覆盖。写了 hash 反而会把「无 hash 的干净 URL」弄脏。
   ② **认不得的 hash 忽略，不回落** —— 回落会把用户从「URL 里有东西」悄悄换成任务中心，
      静默改掉地址栏比停在原地更费解。
   ③ **两个都给了时 hash 优先**（`/extraction?sys=review#/tasks` → 任务中心）：本层的
      `fromHash()` 在 `?sys=` 读取**之后**跑，顺序天然如此，也是可预期的那个方向。
      我方生成的所有链接都只给一个，不会产生这种组合。

   ⚠️ 副作用（知情接受）：此后点侧栏会压一条浏览器历史记录 —— 爬虫 / 告警页本来就是这样。 */
import { watch } from 'vue'

const KNOWN = ['tasks', 'dag', 'dagflow', 'schedules', 'configs', 'models', 'review-desk', 'sys', 'alerts']

export function installHashSync(app) {
  if (typeof window === 'undefined') return

  function fromHash() {
    const h = (window.location.hash || '').replace(/^#\/?/, '')
    if (!h) return                       // 约定 ①
    if (KNOWN.includes(h)) app.activeTab = h   // 约定 ②：不在表里就原样不动
  }

  window.addEventListener('hashchange', fromHash)
  fromHash()                             // 首次：hash 若给了就压过 ?sys= （约定 ③）

  watch(() => app.activeTab, t => {
    const target = '#/' + t
    if (window.location.hash !== target) window.location.hash = target
  })
}
