/* 报告屏的**纯**文案映射（无状态、无响应式依赖）。
 *
 * 为什么单独一份：它们原本长在 `views/ReportsView.vue` 里，而审计详情弹窗要用其中五个。
 * 🔴 复制到组件里是**两份真值**：`partial` 少标一档、触发词漏一个 `board`，
 *    两边都"看着对"，屏上却是两种说法。⇒ 一份实现，两处 import。
 * ⚠️ 只收**真纯**的：`templateName(id)` 要读 `templates` 状态，⛔ 别搬进来。
 */

/* 🔴 运行状态三档：`partial`（有槽位缺数据但整份出来了）⛔ 不能折叠成"成功"。 */
export function runStatusText(s) {
  return { ok: '成功', partial: '部分缺数据', failed: '失败' }[s] || (s || '未知')
}

export function runStatusCls(s) {
  if (s === 'failed') return 'failed'
  if (s === 'partial') return 'warn'
  if (s === 'ok') return 'ok'
  /* 🔴 认不出的状态（老服务端 / 截断载荷 / 空串）⛔ 不许画成成功：
     `runStatusText` 对它说的是"未知"，颜色却给绿 ⇒ 屏上"未知"长得像"一切正常"。 */
  return 'warn'
}

export function slotKindText(k) {
  return { metric: '指标槽位', result: '结果槽位' }[k] || (k || '')
}

export function triggerText(t) {
  /* 🆕 BR-3：`board` = 从看板上带过来生成的（`/reports/from-board`）。
     ⛔ 别漏掉这一档：未知值会原样吐英文 `board`，看起来像个 bug。 */
  return { schedule: '定时', manual: '手点', chat: '对话', board: '看板' }[t] || (t || '未知')
}

/* 粒度的中文说法以服务端为准（`utils/metric_dimensions.DIM_GRANULARITY_LABELS`）；
   这里只做展示映射，⛔ 别在别处再编一套。
   ⚠️ 两处共用：计划表单的周期文案（视图的 `pvGrain`）与向导第 ③ 题的粒度下拉。
   拆壳第八块（2026-11-07）从 `ReportsView.vue` 搬进来 —— 向导搬走之后两边都要它。 */
const GRAIN_TEXT = { day: '按日', week: '按周', month: '按月', hour4: '按 4 小时' }
export function grainText(g) { return GRAIN_TEXT[g] || ('按 ' + g) }

/* 模板 id → 显示名。
   ⚠️ 列表要**传进来**：它是视图的响应式状态，⛔ 不收成模块级缓存（换了模板不会刷新）。
   两处共用：计划表 / 运行记录（视图）与审计详情弹窗（组件）。 */
export function templateNameOf(templates, id) {
  const t = (templates || []).find((x) => x.id === id)
  return t ? t.name : id
}

/* 下次执行：停用的计划**永远不跑** ⇒ 写「已停用」，⛔ 不给一个时间；
   服务端算不出来（空串）也如实说，⛔ 不编。 */
export function nextFireText(p) {
  if (!p || !p.enabled) return '已停用'
  return p.next_fire_at || '算不出来'
}

/* 🔴 「发了没有」**必须分三条腿**：`ok` 只回答"这个收件人送到没有"，回答不了
   "走的是哪条腿"。用户名收件人没填邮箱时 `ok=true` 其实**只写了站内铃铛**，
   旧文案把它算进「已发送 N 位」⇒ 2026-10-28 用户看着「已发送 1 位」却一封邮件
   都没收到。`channel` 由 `report/delivery.py::deliver` 逐人回。
   后端未重启（旧响应没有 `channel`）时按原因串兜底 —— 那句「站内通知（该用户
   没填邮箱）」是唯一的"只写了铃铛"信号。
   ⚠️ 两处共用：本屏的 `sendTally`（父屏）与生成回执（`ReportGenerateReceipt.vue`）。
   ⛔ 别在任一侧再写一份 —— 两份判定漂移的形态是"同一封回执里两个数对不上"。 */
export function channelOf(r) {
  if (!r) return 'none'
  if (r.channel) return r.channel
  if (!r.ok) return 'none'
  return /站内通知/.test(String(r.reason || '')) ? 'inbox' : 'email'
}

/* 邮件配置控制台（门户的 SMTP 页）。⚠️ 路径带 `?open=`，⛔ 别改成门户首页 ——
   落在首页的人还得自己找到那一栏。两处共用：SMTP 未配的提示（父屏）与生成回执。 */
export const SMTP_CONSOLE_URL = '/?open=email-smtp'
