/* 「最近操作在前」的排序键与比较器（v0.86）—— 站点档案与采集源列表共用一份口径。
   起因：两类对象后端都是 JSON 数组的插入顺序（新条目 append 到末尾），源/站点一多，
   刚建的那个就得翻页去找。两处列表改成按 `updated_at` 倒序，新建与编辑过的都浮到最前。

   ⚠️ 这个字段的**语义**由后端保证：只由「用户改配置」的写路径刷新，运行态回写
   （`update_runtime` 的漂移/质量/反爬回写、`set_access_health` 的反爬暂停与调度器清扫）
   刻意不刷 —— 否则排序会退化成「最近被爬过的排前面」。改动写侧前先看那两个方法的注释。 */

/* 归一化比较键：接受对象或裸字符串，返回可直接比大小的字符串；缺失/空 → ''（沉底）。
   为什么要归一化而不是直接串比大小：历史值有**两种格式** —— 后端 `_now_iso()` 给的是
   `2026-09-15T14:30:00`（带 T），而早期数据/CSV 回导出现过空格分隔的 `2026-09-15 14:30:00`。
   空格(0x20) < T(0x54)，混着比会把**同一天**的空格格式判成「更旧」。
   `replace(' ', 'T')` 对带 T 的是空操作 —— 与 SourcesView.isPaused 解析 paused_until 同款。 */
export function updatedKey(v) {
  const raw = (v && typeof v === 'object') ? v.updated_at : v
  const s = String(raw == null ? '' : raw).trim()
  return s ? s.replace(' ', 'T') : ''
}

/* 一组对象里最大的比较键（文件夹卡「最近更新」聚合 + 文件夹排序键）。
   ⚠️ 显示值与排序键必须取自同一个函数，否则「文件夹显示 10:00 却排在 09:00 后面」。 */
export function latestOf(items) {
  let max = ''
  for (const it of items || []) {
    const k = updatedKey(it)
    if (k > max) max = k
  }
  return max
}

/* 倒序比较器（新的在前）。空值沉底；相等返回 0 —— Array.sort 稳定，同刻的保持原相对顺序
   （采集源那边就是后端插入序，等于「同一秒内新建的按建的顺序」）。 */
export function byUpdatedDesc(a, b) {
  const ka = updatedKey(a)
  const kb = updatedKey(b)
  if (ka === kb) return 0
  if (!ka) return 1
  if (!kb) return -1
  return ka < kb ? 1 : -1
}
