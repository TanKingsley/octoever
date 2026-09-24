import { defineStore } from 'pinia'
import { ref } from 'vue'

/*: 任务的**终态** —— 服务端 `agent/task_store.py` 那两个 `STATUS_*` 的镜像。
   🔴 只有这两个。`paused` / `waiting_human` **都还在生命周期里**（各有自己的出口：
   恢复 / 决定）—— 把它们当"完了"处理，界面就会把一条还能救回来的任务渲染成结束，
   而那条待决的高危调用会从此没有任何入口。 */
export const TASK_TERMINAL = ['completed', 'failed']
export function isTerminal(status) { return TASK_TERMINAL.includes(status) }

// B3：会话 = httpOnly cookie。前端**不读 localStorage 的 token、不注入 Authorization** ——
// 续期由服务端滑动 Set-Cookie 完成；请求带 `credentials:'include'`（同源 + 跨端口开发都携 cookie）。
// 与 frontend-extraction/src/stores/app.js 是同一份实现，逐字对齐以保持行为一致。

export const useAppStore = defineStore('app', () => {
  // 换屏用状态机：**没有真路由需求** —— 屏的清单与准入全在 `App.vue` 的 `tabs` 里
  // （唯一的真值），本文件只存「现在在哪一屏」。
  // 不需要 extraction 那套 `stores/hash.js`（它服务的是「系统设置」flyout 的深链）。
  // ⚠️ 初值只是占位：`App.vue` 那个 `watch(tabs, …, {immediate:true})` 会立刻按
  // **可显示的屏**纠正它（超管进未开通的空间时没有对话屏，写死 `'chat'` 会留一片空白）。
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

  // ── 当前用户身份（`role` + `level`）────────────────────────────────────
  // 用途只有一个：工作台左栏「Agent 配置」这道门要按**设计稿 B8**（`admin`+，level ≥ 100）
  // 判，而 B8 比 `canConfigureExternal`（超管专属）**更宽** —— 两个旗标不能互相顶替。
  //
  // 🟢 **零后端改动**：`GET /auth/me` 早就一并下发 `role` / `level` / 整张 `PERMISSIONS`
  // （见 `utils/permissions.py:92-97` 的注释），此前只是前端没接。
  // 🔴 阈值**写 100，不写角色名** —— 与后端 `PERMISSIONS` 的级别口径同源，
  // 这样「新增一个介于 admin 与 analyst 之间的档位」不会静默错判（同 `App.can()` 的教训）。
  //
  // 🔴 **取不到一律按 `level = 0`**（= 谁都不是）—— **刻意不跟着 `features` fail-open**。
  // 理由与下面 `can_configure_external_tools` 逐字相同：模块开不开是「读不到 ≠ 没开通」，
  // 而这两个键决定的是**配置面要不要渲染**。真配得动的人刷新一次就回来了；
  // 反过来给一个身份未确认的会话摆出配置面，才是真的错。
  const role = ref('')
  const level = ref(0)

  // ── 工作台左栏的自动保存状态（B5 防抖自动保存 / B9 两态灯）──────────────
  // `'idle' | 'saving' | 'error'` —— **三态，不是布尔**。
  // 🔴 `idle` 时 Header 的灯**整个不渲染**（见 App.vue 那段）：删掉手动保存后，
  // "有未持久化修改"这个状态几乎不存在（改完 800ms 就落库了），所以这盏灯报的
  // **不是"脏"**，而是**保存这件事本身的进行态** —— 常驻一个灰灯只会让人去猜它为什么灰。
  // ⚠️ 现在**没有任何写入方**（左栏的写面在施工步 2）。留着是因为它属于步 1 的 Header 骨架，
  // 且留在 `idle` 时零视觉重量 —— 那时它只是一盏不存在的灯，不是一段假状态。
  const cfgSave = ref('idle')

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
        // 同一次响应、同一个赋值点：三个键要么一起拿到，要么一起保持默认。
        role.value = d.role || ''
        level.value = typeof d.level === 'number' ? d.level : 0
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

  /* ── 阶段 2：任务（`agent/tasks` 六个端点在这里各有一份实现）──────────
     🔴 三条调用方必须记住的契约（全在 `api/routes_agent.py` 的 docstring 里）：

     ① 控制类端点回 **202**，含义是「**请求已受理**」而**不是**「已经生效」——
        暂停要等执行体走到下一个检查点（不可重放的工具在途时最坏要等它自己的超时）
        ⇒ 界面上那是**第三态**「暂停中…」，不是「已暂停」。
     ② **状态一律以回读为准**：本层不本地推断、不本地改状态。202 之后由调用方
        轮询 `getTask` 拿真值，否则界面会领先于事实。
     ③ 越权一律 **404**（作用域写在服务端的 `WHERE` 里），所以前端**不判角色**、
        也不把 404 翻译成「没权限」——那等于承认这条 id 存在。

     `MAX_LIST_TASKS`（100）是服务端硬上限，且只回**非终态**的行。 */
  async function listTasks() {
    const r = await api('/api/v1/agent/tasks', { _silent: true })
    const d = await r.json()
    return d.tasks || []
  }

  /** 单条任务（含待决的人工确认）。`grant_id` 已由服务端剥掉 —— 前端永远不需要它。 */
  async function getTask(id) {
    const r = await api('/api/v1/agent/tasks/' + encodeURIComponent(id), { _silent: true })
    return await r.json()
  }

  /** 暂停 / 终止 / 恢复。
   *
   * ⚠️ `resume` **只对 `paused` 有效**：`waiting_human` 的出口是「批准/拒绝」
   * （服务端的 CAS 谓词是分开写死的）—— 拿恢复去放行一条待决任务，
   * 等于让一次**没有人批准过**的高危调用被重放。调用方**不许**给
   * `waiting_human` 渲染恢复按钮（`TaskCard.vue` 里那一处有完整交代）。 */
  async function controlTask(id, kind) {
    const r = await api(`/api/v1/agent/tasks/${encodeURIComponent(id)}/${kind}`,
                        { method: 'POST', _silent: true })
    return await r.json()
  }

  /** 人工确认（HITL）。返回体里的 `resumed` 才是「这一票有没有把执行体接回去」——
   *  `false` 时决定**已经生效**（重试只会拿到 409「已经决过了」），所以文案要说
   *  「已生效但没接回执行体」，⛔ 不能说「请重试」。 */
  async function decideTask(id, decisionId, approve) {
    const r = await api(
      `/api/v1/agent/tasks/${encodeURIComponent(id)}/decisions/${encodeURIComponent(decisionId)}`
      + (approve ? '/approve' : '/reject'),
      { method: 'POST', _silent: true })
    return await r.json()
  }

  /** 轮询一条任务直到它进入终态。**返回停止函数**（组件卸载时必须调）。
   *
   * 🔴 停止函数必须被调用：不调的话组件卸载后回调仍会去写已经脱离的响应式对象，
   * 而且定时器会一直打服务端。本仓既有教训是「任务被 GC 掉」那一类**静默**
   * 失效 —— 这里反过来，漏掉的表现是**永远在打接口**（账单上看得见，界面上没有）。
   *
   * ⚠️ 失败**不终止轮询**：一次网络抖动不该让界面永久停在「进行中」。
   * 连续失败到 `giveUpAfter` 次才停 —— 那时把最后一次的错抛给调用方去显示。
   *
   * 🔴 **`onEnd(row, err)` 的三档不是同义词，调用方必须分**（`err.reason`）：
   *   · `row` 非空            ⇒ 真的进终态了，`row` 是权威行；
   *   · `err.status === 404`  ⇒ 这条任务**不在我的作用域里了**（换账号 / 被清）。
   *        ⛔ 这是**唯一**能断言「它不在了」的一档；
   *   · `err.reason` 是 `timeout` / `unreachable` ⇒ **只说明这一路轮询停了**，
   *        任务很可能**还在服务端活着**（一条 `waiting_human` 天生会等很久 ——
   *        等到超时是**正常**的）。把这一档也当成"没了"，界面就会对着一条
   *        正等着人点头的任务说「查不到了」，并把那张带「批准」按钮的卡抹掉。
   *        所以这一档**必须留着卡片**，只说「自动刷新停了」。 */
  function pollTask(id, { onTick, onEnd } = {}, opts = {}) {
    const interval = opts.interval || 1500
    const limitMs = opts.timeoutMs || 20 * 60 * 1000
    const deadline = Date.now() + limitMs
    let stopped = false
    let misses = 0
    let timer = null

    const tick = async () => {
      if (stopped) return
      try {
        const row = await getTask(id)
        misses = 0
        if (stopped) return
        onTick && onTick(row)
        if (isTerminal(row.status)) { stopped = true; onEnd && onEnd(row); return }
      } catch (e) {
        misses++
        // 404：已经不在我的作用域里了，再轮下去只会一直 404，直接收工。
        if (e && e.status === 404) {
          stopped = true
          onEnd && onEnd(null, e)
          return
        }
        if (misses >= 5) {
          stopped = true
          const err = new Error(`连续 ${misses} 次没读到状态`)
          err.reason = 'unreachable'   // ⚠️ 不等于「它不在了」，见上面那段
          onEnd && onEnd(null, err)
          return
        }
      }
      if (Date.now() > deadline) {
        stopped = true
        const err = new Error(`已连续轮询 ${Math.round(limitMs / 60000)} 分钟`)
        err.reason = 'timeout'         // ⚠️ 同上
        onEnd && onEnd(null, err)
        return
      }
      timer = setTimeout(tick, interval)
    }
    /* 🔴 第一跳**立即**（`setTimeout 0`，不是等一个 `interval`）：调用方都是在
       "状态刚变了"的那一刻起轮的（收到 `paused` 帧 / 流断了），那时手里那张卡
       还是**帧里那点字段拼的**（没有待决项 ⇒ 一条 `waiting_human` 的任务会有
       最多一个 `interval` 长的时间显示着「等你确认」却**没有批准按钮**）。
       ⚠️ 用 `setTimeout 0` 而不是直接 `tick()`：调用方是在本函数**返回之后**
       才把停止函数记进它自己的表里（`polls.set(...)`），而 `onEnd` 会去删那一条
       —— 同步跑完的话顺序就反了：表里留下一条**已经结束**的登记，
       之后 `watchTask(id)` 见"已经在轮"就早退 ⇒ **那条任务再也不会被轮询**。 */
    timer = setTimeout(tick, 0)

    return () => { stopped = true; if (timer) clearTimeout(timer) }
  }

  return { activeTab, toasts, busy, moduleOn, tools, toolsNote, toolsLoaded,
           canConfigureExternal, role, level, cfgSave,
           conversationId, loadConversation, newConversation,
           listTasks, getTask, controlTask, decideTask, pollTask,
           t, api, bootstrap }
})
