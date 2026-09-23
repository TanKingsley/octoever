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
  // 🔴 由**服务端**判，不在前端镜像角色表（同 `App.can()` 那条教训）。
  // 用途：侧栏「外部工具」那一项渲不渲染（= 那**一整个平台配置屏**的开关）。
  //
  // 🔴🔴 它来自 `GET /api/v1/auth/me`，**不是** `/agent/tools` —— 这一点是刻意的，
  // 别为了"就近"挪回去。外部工具是**平台级**配置，跟「智能调度」开不开通无关；
  // 而 `/api/v1/agent/*` 整个挂着 `require_module("agent")`，模块一关整片 403 ⇒
  // 旗标在**最需要它的场景**（超管进未开通的空间）恰恰取不到。
  // 这也是 `docs/mcp-client-design.md` D25 那个错误的**同一个形状**：
  // 把"决定界面显不显示的开关"留在了比界面更先生效的闸门后面。
  const canConfigureExternal = ref(false)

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

  /** 探一次能力：模块开关 + 平台配置权 + 工具集。**失败一律保持「开」**（读不到 ≠ 没开通）。 */
  async function bootstrap() {
    // 🔴 `canConfigureExternal` 必须在这里赋值 —— **在下面那句早退之前**。
    // 它俩同出一个响应体，但一个走 `features`（缺键=开），一个走顶层键（缺键=关）：
    // 模块关掉时正是**只有它还需要被读出来**的场景（超管要在未开通的空间里配外部工具）。
    // 曾经它挂在 `/agent/tools` 上、赋值在早退之后 ⇒ 那一屏在最需要它的场景里永远是空的。
    try {
      const r = await api('/api/v1/auth/me', { _silent: true })
      if (r && r.ok) {
        const d = await r.json()
        moduleOn.value = (d.features || {}).agent !== false
        canConfigureExternal.value = d.can_configure_external_tools === true
      }
    } catch (e) { /* 保持 true / false */ }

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
           canConfigureExternal,
           conversationId, loadConversation, newConversation,
           t, api, bootstrap }
})
