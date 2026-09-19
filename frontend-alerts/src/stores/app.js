/* 全局 app store —— fetch 封装 / 提示队列 / busy 进度条。
   B3：会话 = httpOnly cookie。不再从 localStorage 读 token / 前置续签 / 注入 Authorization——
   续期由服务端滑动 Set-Cookie 完成；请求带 credentials:'include'（同源 + 跨端口开发都携 cookie）。

   与 frontend-crawl/src/stores/app.js 同款，**只差一处**：图标不再走 window.Icons 全局，
   改为直接 import 本目录的 icons.js（本页自有 store，不必再挂全局）。
   刻意继承 crawl 的提示队列（而非 extraction 那版）：extraction 的 t() 是「push 完 3 秒无条件
   shift()」且从不清理 timer；这里是按 id 关 + 同文案合并 + 分级驻留。 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { Icons } from '../components/icons.js'

/* ── 提示队列驻留策略（2026-09-14 用户决定，与 crawl 同口径）───────────────────────
   ① error = 8s 自走（原来 dwell 0 = 常驻等手动关）。**改的理由是「消失后无处回看」不再成立**：
      失败回执都有可复查的落点（源卡片 .reject-note / 检查明细弹窗 / 表单就地红字）。
      常驻于是只剩坏处：右下角越堆越多（同屏上限 4 条），且用户每次都得手动收。
      ⚠ 别再自行改回 0，也别顺手缩到 3s。判据仍是「这条提示消失后，用户还能不能从界面本身
      读到同一件事」：**读不到就不该缩短**。
   ② warning = 部分成功（「已触发 N 源 M 失败」这类），看一眼即可 → 8s（与 error 同长）。
   ③ success/info 维持 3s。 */
const TOAST_DWELL = { error: 8000, warning: 8000, success: 3000, info: 3000 }
/* 同屏上限：批量操作可能一次冒很多条，超出时**先挤掉非 error**（失败不主动丢），全 error 才 FIFO */
const TOAST_MAX = 4
let toastSeq = 0

export const useAppStore = defineStore('app', () => {
  const toasts = ref([])
  const busy = ref(0)
  const icons = Icons

  function _arm(item) {
    const dwell = TOAST_DWELL[item.ty]
    if (!dwell) return   // 0/未定义 = 常驻
    item.timer = setTimeout(() => closeToast(item.id), dwell)
  }

  /* 按 id 关（不是 shift()：旧写法删的是队首，前一条常驻时会把后一条的计时删错对象） */
  function closeToast(id) {
    const i = toasts.value.findIndex(x => x.id === id)
    if (i < 0) return
    const [gone] = toasts.value.splice(i, 1)
    if (gone && gone.timer) clearTimeout(gone.timer)
  }

  function clearToasts() {
    for (const x of toasts.value) if (x.timer) clearTimeout(x.timer)
    toasts.value = []
  }

  /* 同级别 + 同文案合并计数：批量逐条失败不再堆一串一模一样的长条（命中则重置该条计时） */
  function t(msg, ty = 'success') {
    const text = String(msg == null ? '' : msg).trim()
    if (!text) return
    const hit = toasts.value.find(x => x.ty === ty && x.msg === text)
    if (hit) {
      hit.n += 1
      if (hit.timer) { clearTimeout(hit.timer); hit.timer = null }
      _arm(hit)
      return
    }
    const item = { id: ++toastSeq, msg: text, ty, n: 1, timer: null }
    toasts.value.push(item)
    if (toasts.value.length > TOAST_MAX) {
      const victim = toasts.value.find(x => x.ty !== 'error') || toasts.value[0]
      closeToast(victim.id)
    }
    _arm(item)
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

  return { toasts, busy, icons, t, api, closeToast, clearToasts }
})
