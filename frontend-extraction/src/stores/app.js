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
  // 剩余 > 1 小时，不需要刷新
  if (exp && Date.now() < exp - 3600000) return tk
  // 完全过期超过 7 天，放弃
  if (exp && Date.now() > exp + 604800000) return null
  _refreshPromise = (async () => {
    try {
      const r = await fetch('/api/v1/auth/refresh', { method: 'POST', headers: { 'Authorization': 'Bearer ' + tk } })
      if (!r.ok) throw new Error('refresh failed')
      const j = await r.json()
      const newTk = j.token
      if (newTk) { localStorage.setItem('nl2sql_token', newTk) }
      return newTk || null
    } catch (e) { return null }
    finally { _refreshPromise = null }
  })()
  return _refreshPromise
}

export const useAppStore = defineStore('app', () => {
  const activeTab = ref('tasks')
  const sysTab = ref('alerts')
  const sysActive = ref('alerts')
  const sysTabVersion = ref(0)
  // 深链支持：/extraction?sys=alerts → 直达「系统设置-告警通知」（爬虫页等跳转入口用）
  try {
    const _s = new URLSearchParams(window.location.search).get('sys')
    if (_s && ['alerts', 'cost', 'review', 'schedule', 'perm'].includes(_s)) {
      activeTab.value = 'sys'
      sysTab.value = _s
    }
  } catch (e) {}
  const toasts = ref([])
  const busy = ref(0)
  const icons = typeof window !== 'undefined' ? (window.Icons || {}) : {}

  function t(msg, ty = 'success') {
    toasts.value.push({ msg, ty })
    setTimeout(() => toasts.value.shift(), 3000)
  }

  async function api(url, opts = {}) {
    let timer=null
    if(!opts._silent){timer=setTimeout(()=>{busy.value++},200)}
    try {
      // 非登录接口自动续签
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
        try { const ej = await r.json(); detail = ej.detail || ej.error || ej.message || '' } catch (e) {}
        const msg = detail || `HTTP ${r.status}`
        const err = new Error(msg); err.status = r.status; throw err
      }
      return r
    } finally {
      if(timer){clearTimeout(timer);timer=null}
      if(!opts._silent&&busy.value>0)busy.value--
    }
  }

  return { activeTab, sysTab, sysActive, sysTabVersion, toasts, busy, icons, t, api }
})
