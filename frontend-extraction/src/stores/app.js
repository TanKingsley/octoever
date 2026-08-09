import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useAppStore = defineStore('app', () => {
  const activeTab = ref('tasks')
  const sysTab = ref('alerts')
  const sysActive = ref('alerts')
  const sysTabVersion = ref(0)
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
