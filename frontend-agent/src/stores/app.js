import { defineStore } from 'pinia'
import { ref } from 'vue'

// B3：会话 = httpOnly cookie。前端**不读 localStorage 的 token、不注入 Authorization** ——
// 续期由服务端滑动 Set-Cookie 完成；请求带 `credentials:'include'`（同源 + 跨端口开发都携 cookie）。
// 与 frontend-extraction/src/stores/app.js 是同一份实现，逐字对齐以保持行为一致。

export const useAppStore = defineStore('app', () => {
  // 唯一的两个屏：对话 / 工具。**没有真路由需求** —— 用 activeTab 状态机即可，
  // 不需要 extraction 那套 `stores/hash.js`（它服务的是「系统设置」flyout 的深链）。
  const activeTab = ref('chat')

  const toasts = ref([])
  const busy = ref(0)

  // ── 模块开关（① 商业分层）──────────────────────────────────────────────
  // 🔴 **缺键=开**（`!== false`），与后端 `features_of()` 同一条不变式：
  // 匿名（401）、接口失败、老租户 features 为空 —— 都必须**照常显示**。
  // 写成 `!feats.agent` 会把 fail-open 变成 fail-closed（§7.2）：
  // 接口一挂，整个模块就「未开通」了。
  const moduleOn = ref(true)

  // ── 工具集（后端按已开通模块动态装配的结果）─────────────────────────────
  // 两个屏共用：对话屏用它决定要不要挂「没有可用工具」的告警条，
  // 工具屏直接渲染它。**只拉一次**（模块开关在会话期间不会变）。
  const tools = ref([])
  const toolsNote = ref('')
  const toolsLoaded = ref(false)

  // ── 会话线程（D1：每人一条「当前线程」）───────────────────────────────
  // 🔴 服务端才是**唯一真值**：这里只存「我接着哪条线程说话」。
  // 轮次本身不进 store —— ChatView 用 v-if 挂载，切到「可用能力」再切回来会**卸载重建**，
  // 每次挂载都从 `GET /agent/conversation` 重新还原，比在 store 里维护一份易失副本更不容易漂。
  // 空串 = 前端还没定线程 ⇒ 下次 run 让服务端懒建（`conversation_id: null`）。
  const conversationId = ref('')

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
        try { const ej = await r.json(); detail = ej.detail || ej.error || ej.message || '' } catch (e) {}
        const err = new Error(detail || `HTTP ${r.status}`); err.status = r.status; throw err
      }
      return r
    } finally {
      if (timer) { clearTimeout(timer); timer = null }
      if (!opts._silent && busy.value > 0) busy.value--
    }
  }

  /** 探一次能力：模块开关 + 工具集。**失败一律保持「开」**（读不到 ≠ 没开通）。 */
  async function bootstrap() {
    try {
      const r = await api('/api/v1/auth/me', { _silent: true })
      if (r && r.ok) {
        const d = await r.json()
        moduleOn.value = (d.features || {}).agent !== false
      }
    } catch (e) { /* 保持 true */ }

    if (!moduleOn.value) return

    try {
      const r = await api('/api/v1/agent/tools', { _silent: true })
      const d = await r.json()
      tools.value = d.tools || []
      toolsNote.value = d.note || ''
    } catch (e) {
      // 工具清单拉不到**不等于**没有工具：不动 tools（保持空），也不编造原因。
      // 界面靠 `toolsLoaded` 区分「还没拉到」与「确实为空」。
      toolsNote.value = ''
    }
    toolsLoaded.value = true
  }

  /** 拉当前线程的轮次（刷新恢复 / 切屏回来）。
   *
   * 🔴 **失败时返回 `[]` 而不是抛** —— 恢复失败只该是「这次没恢复出来」，
   * 不该把用户已经打好字的输入框连带炸掉。但 `conversationId` **必须保持不动**：
   * 置空的话下一次提问会懒建一条新线程，用户会以为自己刚才的对话被清空了。
   */
  async function loadConversation() {
    try {
      const r = await api('/api/v1/agent/conversation', { _silent: true })
      const d = await r.json()
      conversationId.value = d.conversation_id || ''
      return d.turns || []
    } catch (e) {
      return []
    }
  }

  /** 「新对话」：**服务端**开一条空线程（D3）。
   *
   * 🔴 不能只在前端清空本地状态再靠下次提问懒建 —— 那样「点完新对话没提问就刷新」时，
   * `GET /agent/conversation` 仍会按 `updated_at` 返回库里最新那条**旧**线程，
   * 「新对话」静默失效。所以这个动作必须落库。
   * 抛错由调用方渲染（不能被吞掉：吞掉后界面清空了、服务端没建，刷新就退回旧线程）。
   */
  async function newConversation() {
    const r = await api('/api/v1/agent/conversation', { method: 'POST' })
    const d = await r.json()
    conversationId.value = d.conversation_id || ''
    return conversationId.value
  }

  return { activeTab, toasts, busy, moduleOn, tools, toolsNote, toolsLoaded,
           conversationId, loadConversation, newConversation,
           t, api, bootstrap }
})
