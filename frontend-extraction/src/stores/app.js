import { defineStore } from 'pinia'
import { ref } from 'vue'

// B3：会话 = httpOnly cookie。不再从 localStorage 读 token / 前置续签 / 注入 Authorization——
// 续期由服务端滑动 Set-Cookie 完成；请求带 credentials:'include'（同源 + 跨端口开发都携 cookie）。

export const useAppStore = defineStore('app', () => {
  const activeTab = ref('tasks')
  const sysTab = ref('review')
  const sysActive = ref('review')
  const sysTabVersion = ref(0)
  // 深链支持：/extraction?sys=review → 直达「系统设置-审核管理」
  // v0.90：alerts / cost 曾搬去独立顶层页 /alerts，故不在白名单里。
  // v0.96：**告警通知已并回本模块**（`#/alerts`，见 `App.vue` 的 tabs 与 `stores/hash.js`），
  //   但**白的仍是这三个** —— `?sys=` 那套是「系统设置」flyout 内部三项的寻址，告警通知
  //   不是 flyout 成员、也不在系统设置里，它走的是 hash 那条路（`#/alerts`）。
  //   旧链接 `/extraction?sys=alerts` 仍会安静落到默认 tab，这是预期行为。
  try {
    const _s = new URLSearchParams(window.location.search).get('sys')
    if (_s && ['review', 'schedule', 'perm'].includes(_s)) {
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
      const h = opts.headers || {}
      if (opts.body && typeof opts.body === 'object' && !(opts.body instanceof FormData)) {
        h['Content-Type'] = 'application/json'
        opts.body = JSON.stringify(opts.body)
      }
      const r = await fetch(url, { ...opts, headers: h, credentials: 'include' })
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
