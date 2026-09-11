/**
 * blob → 触发浏览器下载。Bearer 鉴权的 fetch 不能裸 <a href>，各导出点都得走这一手。
 *
 * 文件名一律读服务端 Content-Disposition：导出可能是 csv / xlsx / **zip** —— 正文特别长时
 * 表格装不下（Excel 单元格上限 32767 字），后端会自动改出 zip（表 + content/*.txt 完整正文），
 * 见 export.build_rows_export。前端写死扩展名会把 zip 存成 .csv，解都解不开。
 * 同源请求头可直接读（本模块 API 全是相对路径，dev 走 vite proxy 对浏览器仍是同源）；
 * 读不到（跨域 / 无该头，如入口链接导出）才退回调用方给的兜底名。
 */

/** 从响应头取文件名；取不到返回 fallback。 */
export function filenameFrom(res, fallback) {
  try {
    const cd = res.headers.get('content-disposition') || ''
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd)
    if (m && m[1]) return decodeURIComponent(m[1].trim())
  } catch { /* 无 headers / 跨域不可读 → 用兜底名 */ }
  return fallback
}

/** 下载响应的 body 为文件，返回实际使用的文件名。 */
export async function saveBlob(res, fallback) {
  const name = filenameFrom(res, fallback)
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
  return name
}
