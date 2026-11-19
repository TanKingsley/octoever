/* 证据包下载：`POST /api/v1/entity-graph/export`，请求体**就是 `done` 载荷**。
 *
 * 🔴 为什么两个入口共用这一份：研判图谱页与对话内嵌卡各拼一次请求体，
 * 迟早有一处少带 `steps` 或 `brief` —— 而包照样能下载、manifest 照样有值，
 * 只是包里少了东西，**没有任何一处会报错**。
 *
 * 🔴 文件名的唯一真值是服务端 `Content-Disposition`（带生成时刻，便于与审计对账）；
 * 前端那份 `fallbackName` 只在读不到响应头时兜底，⛔ 不在这里另算时间戳。
 *
 * ⛔ 这里不 import store：401 的处置（`app.forceLogin()`）留在调用点，
 * 与两屏既有的 401 口径一致。
 */

/**
 * @param {object} payload 研判 `done` 载荷（termination/stats/graph/steps/brief）
 * @param {string} [fallbackName] 读不到 `Content-Disposition` 时的文件名
 * @returns {Promise<{ok: boolean, status: number, name?: string, detail?: string}>}
 */
export async function exportEvidence(payload, fallbackName = '') {
  let resp
  try {
    resp = await fetch('/api/v1/entity-graph/export', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {}),
    })
  } catch (e) {
    return { ok: false, status: 0, detail: '网络错误，证据包没有下载' }
  }
  if (!resp.ok) {
    let detail = ''
    try {
      const ej = await resp.json()
      detail = ej.detail || ej.error || ''
    } catch (e) { /* 非 JSON（网关页之类） */ }
    return { ok: false, status: resp.status, detail: detail || `导出失败（HTTP ${resp.status}）` }
  }
  const blob = await resp.blob()
  const cd = resp.headers.get('Content-Disposition') || ''
  const m = /filename="?([^";]+)"?/.exec(cd)
  const name = (m && m[1]) || fallbackName || 'entity-graph-evidence.zip'
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  return { ok: true, status: resp.status, name }
}
