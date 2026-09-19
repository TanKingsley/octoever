/* 告警通知页 hash 路由 —— 零依赖（无 vue-router），照抄 frontend-crawl/src/router.js。
   子页：告警通知 / 成本管理。
   深链：/alerts#/cost 直达成本管理；只写 /alerts 时落到 #/alerts（告警通知）。 */
import { ref } from 'vue'

export const ROUTE = ref('alerts')        // alerts | cost
export const PARAMS = ref({})             // 本页无子路由，恒为 {}

const MAP = {
  '/alerts': 'alerts',
  '/cost': 'cost',
}

function parse() {
  let h = (window.location.hash || '').replace(/^#/, '')
  if (!h) h = '/alerts'
  ROUTE.value = MAP[h] || 'alerts'
  PARAMS.value = {}
}

export function go(path) {
  const target = '#' + (path.startsWith('/') ? path : '/' + path)
  if (window.location.hash === target) { parse(); return }
  window.location.hash = target
}

if (typeof window !== 'undefined') {
  window.addEventListener('hashchange', parse)
  if (!window.location.hash) window.location.hash = '#/alerts'
  parse()
}
