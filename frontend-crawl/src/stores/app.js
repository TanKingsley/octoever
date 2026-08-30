/* 全局 app store —— JWT 续签 / fetch 封装 / toast 队列 / busy 进度条。
   镜像 frontend-extraction/src/stores/app.js 的成熟模式（去掉了 extraction 的 sysTab 深链逻辑）。 */
import { defineStore } from 'pinia'
import { ref } from 'vue'

function _decodeJwt(token) {
  try { const parts = token.split('.'); if (parts.length !== 3) return null; const payload = JSON.parse(atob(parts[1])); return payload } catch (e) { return null }
}

function _jwtExp(token) { const p = _decodeJwt(token); return p ? p.exp * 1000 : 0 }

let _refreshPromise = null

async function _tryRefresh() {
  if (_refreshPromise) return _refreshPromise
  const tk = localStorage.getItem('nl2sql_token')
  if (!tk) return null
  const exp = _jwtExp(tk)
  if (exp && Date.now() < exp - 3600000) return tk
  if (exp && Date.now() > exp + 604800000) return null
  _refreshPromise = (async () => {
    try {
      const r = await fetch('/api/v1/auth/refresh', { method: 'POST', headers: { 'Authorization': 'Bearer ' + tk } })
      if (!r.ok) throw new Error('refresh failed')
      const j = await r.json()
      const newTk = j.token
      if (newTk) localStorage.setItem('nl2sql_token', newTk)
      return newTk || null
    } catch (e) { return null }
    finally { _refreshPromise = null }
  })()
  return _refreshPromise
}

export const useAppStore = defineStore('app', () => {
  const toasts = ref([])
  const busy = ref(0)
  const icons = typeof window !== 'undefined' ? (window.Icons || {}) : {}

  function t(msg, ty = 'success') {
    toasts.value.push({ msg, ty })
    setTimeout(() => toasts.value.shift(), 3000)
  }

  async function api(url, opts = {}) {
    let timer = null
    if (!opts._silent) { timer = setTimeout(() => { busy.value++ }, 200) }
    try {
      if (!url.includes('/auth/login')) await _tryRefresh()
      const h = opts.headers || {}
      const tk = localStorage.getItem('nl2sql_token')
      if (tk) h['Authorization'] = 'Bearer ' + tk
      if (opts.body && typeof opts.body === 'object' && !(opts.body instanceof FormData)) {
        h['Content-Type'] = 'application/json'
        opts.body = JSON.stringify(opts.body)
      }
      const r = await fetch(url, { ...opts, headers: h })
      if (r.status === 401) { localStorage.clear(); window.location.href = '/login'; throw new Error('Unauthorized') }
      if (!r.ok) {
        let detail = ''
        try { const ej = await r.json(); detail = ej.detail || ej.error || ej.message || '' } catch { /* 非 JSON 错误体，忽略 */ }
        const msg = detail || `HTTP ${r.status}`
        const err = new Error(msg); err.status = r.status; throw err
      }
      return r
    } finally {
      if (timer) { clearTimeout(timer); timer = null }
      if (!opts._silent && busy.value > 0) busy.value--
    }
  }

  return { toasts, busy, icons, t, api }
})
