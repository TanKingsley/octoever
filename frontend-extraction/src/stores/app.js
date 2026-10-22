import { defineStore } from 'pinia'
import { ref } from 'vue'

// B3：会话 = httpOnly cookie。不再从 localStorage 读 token / 前置续签 / 注入 Authorization——
// 续期由服务端滑动 Set-Cookie 完成；请求带 credentials:'include'（同源 + 跨端口开发都携 cookie）。

/* ── 提示队列驻留策略（与采集前端 `frontend-crawl/src/stores/app.js` **逐字同口径**）─────
   🔴 这套语义**是用户在采集那边拍过两次板的结果**（v0.56 重做 + 2026-09-14 改口径），
      别在提取这边另发明一套，也别退回「一律 3s + shift()」的旧写法 —— 旧写法本身有 bug：
      `shift()` 删的是**队首**，前一条常驻时会把后一条的计时删错对象（见下方 `closeToast`）。
   ① error = 8s 自走（原来动过「常驻等手动关」的念头）。判据是「这条提示消失后，用户还能不能从
      界面本身读到同一件事」：读不到就不该缩短。⚠️ 别再自行改回 0 或缩到 3s。
   ② warning = 部分成功（「已触发 N 个，M 个失败」这类），看一眼即可 → 8s 自走（与 error 同长）。
   ③ success/info 维持 3s。⚠️ 本页的成功/告知型提示**已按同一口径清掉**（行状态自明就不该打断，
      与采集一致）；这一档留给将来真有需要时用，⛔ 不是「可以随便弹」的许可。 */
const TOAST_DWELL = { error: 8000, warning: 8000, success: 3000, info: 3000 }
/* 同屏上限：批量操作可能一次冒很多条（批量删除/批量受理是逐个请求），超出时**先挤掉非 error**
   （失败不主动丢），全 error 才 FIFO。批量失败的每一条文案相同 ⇒ 会被合并成 `×N` 一条。 */
const TOAST_MAX = 4
let toastSeq = 0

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
  // 深链支持：/extraction?tab=configs → 直达「提取配置」（采集侧联动面板的「管理配置 →」跳来）。
  // 白名单与 `App.vue` 的 tab 集合同源；⛔ 不放 `sys` / `alerts` —— 它们各有自己的寻址方式
  // （`?sys=` 与 `#/alerts`），混进来会让两套参数互相覆盖。
  try {
    const _t = new URLSearchParams(window.location.search).get('tab')
    if (_t && ['tasks', 'dag', 'dagflow', 'schedules', 'configs', 'models', 'review-desk'].includes(_t)) {
      activeTab.value = _t
    }
  } catch (e) {}
  const toasts = ref([])
  const busy = ref(0)
  const icons = typeof window !== 'undefined' ? (window.Icons || {}) : {}

  function _arm(item) {
    const dwell = TOAST_DWELL[item.ty]
    if (!dwell) return   // 0/未定义 = 常驻
    item.timer = setTimeout(() => closeToast(item.id), dwell)
  }

  /* 按 id 关（不是 `shift()`：旧写法删的是队首，前一条常驻时会把后一条的计时删错对象） */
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

  /* 同级别 + 同文案合并计数：批量逐条失败不再堆一串一模一样的长条（命中则**重新**计时） */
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

  /* ⚠️ `api()` **不**自己弹提示：失败一律抛，由调用点决定「这条失败用户要不要据此改变行为」——
     用户动作（保存/删除/启停/受理/导出…）必须 `catch` 后 `t(e.message || '…失败', 'error')`；
     背景读取/轮询维持静默（传 `_silent`，顺带不闪 busy 条）。⛔ 别在这里统一弹：轮询失败
     （`_listPoll` 2.2s / SSE 降级 3s）会把提示队列刷成噪音，而那种失败用户**无从改变行为**。 */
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

  return { activeTab, sysTab, sysActive, sysTabVersion, toasts, busy, icons, t, api, closeToast, clearToasts }
})
