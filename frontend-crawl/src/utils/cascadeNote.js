/* 站点档案「入口链接」改/删 → 级联同步到已归属采集源种子 的**行内说明文案**（2026-09-11）。

   背景：入口链接被采集源 seeds 精确引用时，旧行为是后端直接 400「请先解除引用」，而站点档案的
   「关联采集源」页签又没有解绑入口 —— 用户被卡死。现改为：改 URL → 级联改写引用源的种子；
   删链接 → 从引用源的种子中摘除。结果经响应体的 `cascaded_sources`（源名数组）回传。

   为什么不做 toast：本模块约定「成功一律静默，toast 只承接失败或部分失败」（见 stores/dataSources.js
   头部注释），级联成功属**告知型**，按既定 no-toast 口径只走行内中性说明。

   为什么单独成文件：组件测试栈是 node 环境、不 mount 组件，纯函数是唯一可覆盖的形态
   （同 utils/parseProfile.js / fieldError.js / arm.js / spark.js 的既有做法）。 */

/* 采集源名列表 → 主语短语。>3 个时折叠，避免长串把行内说明撑成一整段。
   非数组 / 空 / 非字符串项一律安全跳过（旧后端无该键时为 undefined → 返回 ''，调用方据此不渲染）。 */
export function cascadeSourcesLabel(names) {
  const list = (Array.isArray(names) ? names : [])
    .map(n => (typeof n === 'string' ? n.trim() : ''))
    .filter((n, i, a) => n && a.indexOf(n) === i)
  if (!list.length) return ''
  if (list.length > 3) return `采集源「${list.slice(0, 3).join('」「')}」等 ${list.length} 个`
  return `采集源${list.map(n => `「${n}」`).join('')}`
}

/* verb='rewrite'（改 URL 级联改写）| 'remove'（删链接级联摘除）；无级联对象 → ''，调用方不渲染。 */
export function cascadeNoteText(names, verb) {
  const label = cascadeSourcesLabel(names)
  if (!label) return ''
  return verb === 'remove'
    ? `已从${label}的种子中移除该 URL`
    : `已将${label}的种子同步为新 URL`
}
