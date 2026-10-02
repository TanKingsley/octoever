/* 每轮用量（token / 金额）的**呈现口径** —— 与 `lib/duration.js::secs` 同一条纪律：
   **未知不是零**。这一屏最贵的错误是把"没这个数"画成 `0`，读的人会当成"这轮不花钱"。

   🔴 三个数在三处**各有一次**缺席，全都得显示 `—`，不能各自在调用点兜底：
     ① 老数据（本批上线前落的 `rounds` 行）—— 根本没有这些键；
     ② 采集失败（`loop.py::_round_usage` 里 token 或计价抛异常，刻意不落该键）；
     ③ 计价算不出（未启用成本模型 / `request` 外的包月模式 / 定价为 0）
        ⇒ **`cost` 这个键不存在**，和 `cost: 0`（真的免费）是两件事。 */

/** 未知 ⇒ `—`。 */
export const DASH = '—'

/** token 数：`<1000` 原样；否则一位小数的 `k`（`1200 → 1.2k`、`3000 → 3k`）。未知 ⇒ `—`。
    ⚠️ 判未知用 `== null` **不是 `!n`**：`0` 是**合法**的 token 数（这一轮确实没吐 token），
    把它画成 `—` 等于把"测到了 0"说成"没测到"。 */
export function toks(n) {
  if (n == null || n === '') return DASH
  const v = Number(n)
  if (!Number.isFinite(v)) return DASH
  if (v < 1000) return String(v)
  // ⚠️ **先除再修约**：对 3000 直接 `toFixed(1)` 是 `"3000.0"`，剥掉尾巴后拼 k
  // 会得到 `3000k`（单位错了一千倍，而且看着像"特别大"）。`3000/1000=3.0 ⇒ "3k"`。
  // 整千不留 `.0` 是与 `secs` 同一个取舍：**只保留有信息量的位**。
  return (v / 1000).toFixed(1).replace(/\.0$/, '') + 'k'
}

/** 金额：未知 ⇒ `—`；`0 < c < 0.01` ⇒ 四位小数（不然一律 `0.00`，读起来像免费）；
    否则两位。币种 `CNY→¥` / `USD→$`，认不出的**后缀**代码（⛔ 不丢币种 —— 那会让
    两个币种的数在界面上长得一样）。 */
export function money(cost, cur) {
  if (cost == null || cost === '') return DASH
  const v = Number(cost)
  if (!Number.isFinite(v)) return DASH
  const n = (v > 0 && v < 0.01) ? v.toFixed(4) : v.toFixed(2)
  const c = String(cur || '').toUpperCase()
  if (c === 'CNY') return '¥' + n
  if (c === 'USD') return '$' + n
  // 币种缺失（成本层理论上总给，但**读面不能假设**）：只给数字，⛔ 不加 `¥` 猜测。
  return c ? n + ' ' + c : n
}
