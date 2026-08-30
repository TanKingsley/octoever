/* 采集页 hash 路由 —— 零依赖（无 vue-router）。
   子页：驾驶舱 / 数据源管理 / 采集源管理 / 采集源详情 / 任务历史 / 审批管理 / 资源大盘。
   深链：/crawl#/sources/cs_xxx 可直接进入某采集源详情。 */
import { ref } from 'vue'

export const ROUTE = ref('dashboard')     // dashboard | data-sources | sources | source-detail | tasks | usage | approval
export const PARAMS = ref({})             // source-detail 时 { id }

const MAP = {
  '/dashboard': 'dashboard',
  '/data-sources': 'data-sources',
  '/sources': 'sources',
  '/tasks': 'tasks',
  '/usage': 'usage',
  '/approval': 'approval',
}

function parse() {
  let h = (window.location.hash || '').replace(/^#/, '')
  if (!h) h = '/dashboard'

  // 详情子路由：#/sources/{id}
  if (h.startsWith('/sources/')) {
    const id = h.replace('/sources/', '').trim()
    if (id) {
      ROUTE.value = 'source-detail'
      PARAMS.value = { id }
      return
    }
  }

  const hit = MAP[h] || 'dashboard'
  ROUTE.value = hit
  PARAMS.value = {}
}

export function go(path) {
  const target = '#' + (path.startsWith('/') ? path : '/' + path)
  if (window.location.hash === target) { parse(); return }
  window.location.hash = target
}

if (typeof window !== 'undefined') {
  window.addEventListener('hashchange', parse)
  if (!window.location.hash) window.location.hash = '#/dashboard'
  parse()
}
