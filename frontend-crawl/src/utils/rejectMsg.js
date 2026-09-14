/* 自动检查未通过时的 toast 文案（2026-09-14）：后端不再「只报第一个错」，一次会给出多条
 * 失败项，`reject_reason` 于是可能是「共 N 项未通过：A —— …；B —— …」的长摘要。原样丢进
 * toast 会糊成一大块，所以多项时只列**项名**，完整原因交给源卡片与检查明细弹窗（那里逐项铺开）。
 *
 * 判据来自后端 `last_check.items`（逐项 ok/detail），**不在前端重新判定「什么算错」** ——
 * 前端只做展示取舍，单源判据仍然后端一处。
 *
 * 单项未通过照旧返回完整原因：那是最常见的情形，一句话就说完了。
 */
export function rejectToastMsg(payload, prefix = '自动检查未通过') {
  const j = payload || {}
  const bad = ((j.last_check && j.last_check.items) || []).filter(i => i && i.ok === false)
  if (bad.length > 1) {
    return `${prefix}（${bad.length} 项：${bad.map(i => i.name).join('、')}）—— 详细原因见该源卡片`
  }
  return `${prefix}：${j.reject_reason || ''}`
}
