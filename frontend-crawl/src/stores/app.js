/* 全局 app store —— fetch 封装 / toast 队列 / busy 进度条。
   B3：会话 = httpOnly cookie。不再从 localStorage 读 token / 前置续签 / 注入 Authorization——
   续期由服务端滑动 Set-Cookie 完成；请求带 credentials:'include'（同源 + 跨端口开发都携 cookie）。
   镜像 frontend-extraction/src/stores/app.js 的成熟模式（去掉了 extraction 的 sysTab 深链逻辑）。 */
import { defineStore } from 'pinia'
import { ref } from 'vue'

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
      const h = opts.headers || {}
      if (opts.body && typeof opts.body === 'object' && !(opts.body instanceof FormData)) {
        h['Content-Type'] = 'application/json'
        opts.body = JSON.stringify(opts.body)
      }
      const r = await fetch(url, { ...opts, headers: h, credentials: 'include' })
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
