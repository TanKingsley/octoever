/* 「统计」屏的显示口径 —— 与 `lib/usage.js` / `lib/duration.js` 同一条纪律：
 * **未知 ≠ 零**。算不出来的东西一律画 `—`，⛔ 不画 `0`。
 *
 * 🔴 为什么这些函数**不留在 `AgentStatsView.vue` 的 `<script setup>` 里**：
 *    留在那儿就**没有执行判据**——结构检查只能读源码文本（"这里写了 `return DASH`"），
 *    而文本判据在**行为**上是瞎的（`pct(0.5, 0)` 到底返回什么，它答不出来）。
 *    抠成模块之后 `checks/agentstats_struct_check.js` 能**真的调它**，变异也才有真红。
 *    （同 `lib/usage.js`：批 3 的 `toks(3000) => '3000k'` 那个真 bug 就是执行判据抓出来的，
 *     读源码永远看不出来。）
 *
 * 🔴 本屏尤其致命的一点：它的读者拿这里的数字做"要不要投入"的判断，
 *    而一屏 `0` 与"没数据 / 判不了"长得**一模一样**。
 */

export const DASH = '—'

/** 整数/浮点原样显示；缺值、空串、非有限数一律 `—`。 */
export function num(v) {
  if (v == null || v === '') return DASH
  const n = Number(v)
  return Number.isFinite(n) ? String(n) : DASH
}

/** 比例 ⇒ 百分比。**必须给分母**：`denom` 为 0 时返回 `—`。
 *
 *  🔴 第二个参数不是装饰：服务端在"没有样本"时给的是 `0.0`（`fail_ratio` /
 *  `next_ok_ratio` / `unfinished_ratio` 三处都这样）。只看返回值的话，
 *  「0 次失败 / 0 次调用」会被画成 `占 0%` —— 那是**一句假话**：
 *  它说"一次都没失败"，而事实是"一次都没调用过"。分母是唯一能分开这两件事的东西。 */
export function pct(v, denom) {
  if (!denom) return DASH
  if (v == null || v === '') return DASH
  const n = Number(v)
  if (!Number.isFinite(n)) return DASH
  return (n * 100).toFixed(1).replace(/\.0$/, '') + '%'
}

/** 条形图的一段宽度 ⇒ 可以直接塞进 `width` 的字符串（`'37.5%'`）。
 *
 *  🔴 它与 `pct()` 的分工**不是"两个写法"**：`pct()` 是给人看的（未知 ⇒ `—`），
 *  `bar()` 是给 CSS 看的（只能是合法宽度）。**"要不要画这条"不归它管** —— 分母为 0
 *  或计数为 0 时，模板必须 `v-if` 掉整条：一条 0% 的灰道留在屏上会被读成
 *  "有那么一点"，正是这一屏最忌的「未知画成零」（开头那条纪律）。
 *  它返回 `'0%'` 而不是 `—` / `NaN%`，是为了让调用方**永远拿不到**会让整条静默消失
 *  的值（`width:NaN%` 不报错，连空道都不画）。
 *  ⚠️ 超过 100% 夹到 100：桶与分母同源，理论上不会超，夹一下的代价是 0。 */
export function bar(count, denom) {
  const n = Number(count)
  const d = Number(denom)
  if (!Number.isFinite(n) || !Number.isFinite(d) || d <= 0 || n <= 0) return '0%'
  return Math.min(100, (n / d) * 100).toFixed(1) + '%'
}

/** 毫秒 ⇒ 人话。与 `lib/duration.js` 的分工：那边是**秒**级耗时（每一轮），
 *  这边是**均值**（窗口内几千次的平均，可能是几十毫秒）⇒ 保留了 `ms` 这一档。 */
export function dur(ms) {
  if (ms == null || ms === '') return DASH
  const n = Number(ms)
  if (!Number.isFinite(n)) return DASH
  if (n < 1000) return n + ' ms'
  const s = n / 1000
  if (s < 60) return s.toFixed(1).replace(/\.0$/, '') + ' s'
  return Math.floor(s / 60) + ' 分 ' + Math.round(s % 60) + ' 秒'
}
