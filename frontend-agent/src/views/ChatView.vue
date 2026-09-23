<template>
  <div class="chat-wrap" :class="{ 'with-trace': showTrace }">
    <div class="chat-col">
      <div class="chat-head">
        <div>
          <h2>智能调度</h2>
          <p>一句话说清你要什么，模型自己决定查业务库还是检索知识库，多步就自己串多步</p>
        </div>
        <div class="tools-hint" v-if="app.tools.length">
          本空间可用能力：
          <code v-for="t in app.tools" :key="t.name">{{ labelOf(t.name) }}</code>
        </div>
      </div>

      <!-- ── 告警条（就地，**不弹 toast**）────────────────────────────────
           爬虫/提取的既定口径：判据是「用户是否需据此改变行为」—— 这两条都需要，
           所以它们常驻在对话上方，而不是 3 秒后自己消失。 -->
      <div v-if="noTools" class="chat-banner warn">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div>
          <b>当前空间没有可作为工具的能力</b>，智能调度会退化成普通对话 ——
          它<strong>查不到你的数据</strong>，只能凭已有知识回答。<br>
          <span style="opacity:.85">{{ app.toolsNote || '该空间未开通「数据问答」模块。' }}</span>
        </div>
      </div>

      <div class="msg-list" ref="listEl">
        <!-- 空态：给三条**多跳 / 跨源**的示例 —— 这正是本模块相对数据问答的不可替代性，
             单跳问题不该往这里引（R1：与数据问答重叠是最大的产品风险）。 -->
        <div v-if="!messages.length" class="empty-fill">
          <div class="eh">丢一句话，我来拆解</div>
          <div class="es">我会自己判断该查业务库、该翻文档，还是两边都要；需要多步就自己串起来，最后给你一个合成的答案。</div>
          <div class="samples">
            <div v-for="(s, i) in SAMPLES" :key="i" class="sample" @click="fill(s.q)">
              <b>{{ s.t }}</b>{{ s.q }}
            </div>
          </div>
        </div>

        <div v-for="(m, i) in messages" :key="i" class="msg" :class="m.role">
          <div class="msg-avatar" v-if="m.role === 'user'"><span v-html="Icons.doc"></span></div>
          <div class="msg-avatar" v-else><span v-html="Icons.brain"></span></div>

          <div class="msg-body" v-if="m.role === 'user'">{{ m.text }}</div>

          <div class="msg-body" v-else>
            <div v-if="m.thinking" class="chat-banner warn" style="margin:0 0 10px;">
              <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
              <div>{{ m.thinking }}</div>
            </div>

            <!-- 过程卡：工具调用轨迹。`tool_call` 只有入参摘要、`tool_result` 只有一句结论
                 —— 后端**不推全文**（防淹没），所以这里也没有正文区。 -->
            <div v-for="p in m.procs" :key="p.idx" class="proc">
              <div class="proc-head">
                <span v-if="p.status === 'running'" class="spin"></span>
                <span v-else-if="p.status === 'ok'" class="tick" v-html="Icons.check"></span>
                <span v-else class="cross" v-html="Icons.close"></span>
                <span class="nm">{{ labelOf(p.tool) }}</span>
                <span>{{ p.status === 'running' ? '调用中…' : p.status === 'ok' ? '已完成' : '失败' }}</span>
                <span class="ms" v-if="p.ms">{{ p.ms }} ms</span>
              </div>
              <div v-if="p.args" class="proc-args">{{ p.args }}</div>
              <div v-if="p.summary" class="proc-sum" :class="{ fail: p.status === 'fail' }">{{ p.summary }}</div>
            </div>

            <div v-if="m.answer || m.streaming" class="answer" :class="{ pending: !m.answer }">
              <div v-if="m.answer" class="md" v-html="render(m.answer)"></div>
              <span v-else>正在思考…</span>
              <span v-if="m.streaming" class="caret"></span>
            </div>

            <div v-if="m.unfinished" class="answer-foot">
              <span v-html="Icons.alert" style="width:13px;height:13px;flex-shrink:0;margin-top:2px;"></span>
              <span>{{ m.unfinished }}</span>
            </div>

            <div v-if="m.err" class="chat-banner err" style="margin:0;">
              <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
              <div>{{ m.err }}</div>
            </div>

            <div v-if="m.meta" class="answer-meta">
              <span>{{ m.meta.iters }} 轮</span>
              <span>{{ m.meta.total_elapsed_ms }} ms</span>
              <span v-if="m.meta.trace && m.meta.trace.length">工具 {{ m.meta.trace.length }} 次</span>
              <span v-else>未调用工具</span>
            </div>
          </div>
        </div>
      </div>

      <div class="composer">
        <div class="composer-box">
          <textarea ref="taEl" v-model="input" rows="1" :placeholder="sending ? '正在处理…' : '例如：本月案件同比上升多少？按现行规程该怎么处置？'"
                    @keydown.enter.exact.prevent="send" @input="autoGrow" :disabled="sending"></textarea>
          <button v-if="sending" class="composer-send stop" @click="cancel" title="停止">
            <span v-html="Icons.stop"></span>
          </button>
          <button v-else class="composer-send" :disabled="!input.trim()" @click="send" title="发送">
            <span v-html="Icons.send"></span>
          </button>
        </div>
        <div class="composer-foot">
          <span>Enter 发送 · Shift+Enter 换行 · 最多 5 分钟</span>
          <div class="foot-right">
            <!-- 🔴 「新对话」是**服务端动作**（`POST /agent/conversation`，见 stores/app.js）：
                 只在前端清空、等下次提问再懒建的话，用户点完不提问直接刷新会被
                 `GET /agent/conversation` 按 `updated_at` 拉回**旧线程**，「新对话」静默失效。
                 ⚠️ 旧线程**不删**（服务端只是轮转）；本批没有任何 UI 能再走到它。 -->
            <button class="new-conv" :disabled="sending" @click="startNew"
                    title="开一条新的会话线程（当前这条仍保留在服务端）">
              <span v-html="Icons.plus" style="width:13px;height:13px;"></span>新对话
            </button>
            <!-- 脱敏口径是**服务端上下文**（模型改不了，见 routes_agent._build_ctx），
                 但要不要开由用户定 —— 不暴露这个开关，agent 就永远查的明文。 -->
            <label style="cursor:pointer;display:inline-flex;align-items:center;gap:5px;">
              <input type="checkbox" v-model="masking" :disabled="sending" style="cursor:pointer;">
              数据脱敏
            </label>
          </div>
        </div>
      </div>
    </div>

    <!-- 执行轨迹（内部调试观测面板）—— 与主区**共用同一份 messages 状态**：
         实时那一轮与刷新恢复那一轮因此长得一模一样，面板不需要自己的取数逻辑。 -->
    <TracePanel v-if="showTrace" :messages="messages" :label-of="labelOf" />
  </div>
</template>

<script setup>
import { ref, reactive, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import TracePanel from '../components/TracePanel.vue'

/* 🔴 `showTrace` 由 App.vue 在**「执行轨迹」那一屏**传进来（见那里的 tab 定义）。
   它没做成 ChatView 内部的一个开关按钮，是因为「能不能看轨迹」是**权限**问题：
   非超管连这个屏（含 tab 本身）都不该出现在侧栏里 ⇒ 判定权在壳上，
   而不是在组件里放一个"点了会 403"的按钮。 */
defineProps({
  showTrace: { type: Boolean, default: false },
})

const app = useAppStore()

/* 客户端超时给 300s，比服务端总超时（240s）**更宽**：
   先到的那一方如果是客户端，用户看到的是「已取消」，而后端其实还在算 —— 那是白花钱。
   宁可让服务端先超时并给出「未完成」的体面降级（它有自己的 asyncio.timeout）。 */
const CLIENT_TIMEOUT_MS = 300_000

// 工具名 → 人话。后端 `ToolSpec.name` 是给模型看的标识符，不该直接摆给用户。
const TOOL_LABELS = {
  sql_query: '查询业务库',
  kb_search: '知识库检索',
  kb_list:  '知识库列表',
}
function labelOf(name) { return TOOL_LABELS[name] || name }

const SAMPLES = [
  { t: '跨源多跳', q: '本月 XX 类案件同比上升多少？按现行规程该怎么处置？' },
  { t: '先查后核', q: '上季度涉案金额最高的三类案件是什么？相关认定标准在文档里是怎么规定的？' },
  { t: '单点取数', q: '最近 30 天各辖区的受理量排名' },
]

const messages = ref([])
const input = ref('')
const sending = ref(false)
const masking = ref(false)
const listEl = ref(null)
const taEl = ref(null)
let abortCtl = null

const noTools = computed(() => app.toolsLoaded && app.tools.length === 0 && app.moduleOn)

/* ── markdown 渲染 ──────────────────────────────────────────────────────
   它渲染的是「模型读了不可信文档后写出来的话」：agent 的上下文里一定有 KB 文档
   （analyst 就能上传），**而且从 v0.115 起还可能有平台外接入的工具的返回值**；
   CSP 带着 `unsafe-inline` ⇒ 这里出来的 HTML 一律当作**外部输入**对待。

   两道，缺一不可，它们拦的不是同一类东西：

   ① `replace(/</g,'&lt;')` —— 把源文本里的 `<` 全转成 `&lt;`，**根除原始标签注入**
      （`<img src=x onerror=…>` 会变成一段无害的文本），markdown 语法一位不受影响
      （行首的 `>` 引用不受累 —— 只动 `<`）。
   ② `DOMPurify.sanitize` —— 🔴 **① 拦不住 URL 型注入**：markdown 的链接语法不需要 `<`，
      而 `marked` 原样透传 href ⇒ `[点我](javascript:alert(1))` 会渲染出一个**真的**
      `<a href="javascript:…">`，点一下就执行。`data:text/html;base64,…` 同理。
      DOMPurify 会把这类协议从 href/src 上剥掉。

   两道都留：①是零成本的主防线，②是①的补集。 */
function render(raw) {
  const src = String(raw || '').replace(/</g, '&lt;')
  let html
  try { html = marked.parse(src) } catch (e) {
    html = src.replace(/\n/g, '<br>')
  }
  // 🔴 消毒器自身出问题时**回落到纯文本**，不回落成 `html` ——
  // 后者是 fail-open：sanitize 一旦不可用（依赖导入形态变了、被 tree-shake 掉），
  // 整条防线就静默消失，而界面看起来一切正常。
  try { return DOMPurify.sanitize(html) } catch (e) {
    return src.replace(/\n/g, '<br>')
  }
}

function scrollToEnd() {
  nextTick(() => {
    const el = listEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

function autoGrow() {
  const el = taEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 140) + 'px'
}

function fill(q) {
  input.value = q
  nextTick(autoGrow)
  taEl.value && taEl.value.focus()
}

/* ── 刷新恢复：把服务端持久化的轮次还原成消息流 ──────────────────────────
   🔴 过程卡由 `trace` 重绘，字段名必须与 SSE `tool_result` **逐字一致**
   （`tool` / `ok` / `elapsed_ms` / `summary`）—— 恢复出来必须和实时看到的长得一样，
   否则这个功能唯一要保证的事就没了。`args` 取自 `tool_call` 那一帧的同名字段。
   `trace` 里**没有 `idx`**（那是流内配对进度用的），下标用数组位置补。 */
function restore(turns) {
  const out = []
  for (const t of turns) {
    out.push({ role: 'user', text: t.question || '' })
    out.push(reactive({
      role: 'assistant',
      procs: (t.trace || []).map((p, i) => ({
        idx: String(i),
        tool: p.tool || '',
        args: p.args || '',
        status: p.ok ? 'ok' : 'fail',
        summary: p.summary || '',
        ms: p.elapsed_ms || 0,
      })),
      answer: t.answer || '',
      thinking: '',
      unfinished: t.unfinished || '',
      err: '',
      meta: { iters: t.iters || 0, total_elapsed_ms: t.elapsed_ms || 0, trace: t.trace || [] },
      streaming: false,
    }))
  }
  return out
}

/** 「新对话」—— 见 composer 里那段说明：必须落服务端。 */
async function startNew() {
  if (sending.value) return
  try {
    await app.newConversation()
  } catch (e) {
    // 🔴 失败**必须说出来**：吞掉的话界面清空了、服务端没建，
    // 用户刷新一下又回到旧线程，会以为是「新对话坏了」而不是「刚才没建成」。
    app.t('新建对话失败：' + ((e && e.message) || e), 'error')
    return
  }
  messages.value = []
  input.value = ''
  nextTick(() => { autoGrow(); taEl.value && taEl.value.focus() })
}

function cancel() {
  if (abortCtl) abortCtl.abort()
}

function handleEvent(evt, m) {
  const stage = evt.stage
  if (stage === 'llm_delta') {
    if (evt.text) m.answer += evt.text
    if (evt.reasoning) m.thinking += evt.reasoning
  } else if (stage === 'think') {
    m.thinking += (m.thinking ? '\n' : '') + (evt.text || '')
  } else if (stage === 'tool_call') {
    m.procs.push({ idx: String(evt.idx ?? m.procs.length), tool: evt.tool, args: evt.args || '', status: 'running', summary: '', ms: 0 })
  } else if (stage === 'tool_result') {
    const idx = String(evt.idx ?? '')
    const p = m.procs.find(x => x.idx === idx) || m.procs[m.procs.length - 1]
    if (p) {
      p.status = evt.ok ? 'ok' : 'fail'
      p.summary = evt.summary || ''
      p.ms = evt.elapsed_ms || 0
    }
  } else if (stage === 'done') {
    // 记下服务端回吐的线程 id —— 懒建时前端手里是空的，不回吐下一轮就续不上。
    // 🔴 只在「线程指针没被挪动过」时采纳（`m.cid` = 本轮发出时挂的那条）：
    // 用户中途点了「新对话」，这一轮的 done 属于**旧**线程，照单全收会把刚开的新线程顶掉。
    if (evt.conversation_id && app.conversationId === m.cid) {
      app.conversationId = evt.conversation_id
    }
    // 🔴 `done.answer` 是**权威全文**：逐字替换掉流式累积的那份，
    // 因为服务端才存着最终答案（流式期间若有重试/拼接，累积值可能与它不一致）。
    m.answer = evt.answer || m.answer
    m.unfinished = evt.unfinished || ''
    // 🔴 元信息**逐字段显式取**，不是 `m.meta = evt`：`done` 里的轨迹字段叫
    // `agent_trace`，而模板读的是 `meta.trace` —— 直接赋值会让「工具 N 次」
    // 在**实时**那一轮永远显示「未调用工具」（v0.112.0 的真实 bug），
    // 而恢复出来的那一轮却显示正确 —— 同一屏两种口径。
    m.meta = {
      iters: evt.iters || 0,
      total_elapsed_ms: evt.total_elapsed_ms || 0,
      trace: evt.agent_trace || [],
    }
    if (evt.note && !m.thinking) m.thinking = evt.note
  } else if (stage === 'error') {
    m.err = evt.error || '处理失败'
  }
}

async function send() {
  const q = input.value.trim()
  if (!q || sending.value) return
  input.value = ''
  autoGrow()

  messages.value.push({ role: 'user', text: q })
  // 🔴 必须 `reactive(m)` 再 push，**不能 push 裸对象后继续改那个局部变量** ——
  // Vue 的响应式发生在代理上，改原对象上的属性不会触发重渲染（表现：流式期间界面不动，
  // 直到别的什么把它碰一下才一次性刷出来）。
  const m = reactive({ role: 'assistant', procs: [], answer: '', thinking: '', unfinished: '', err: '', meta: null, streaming: true, cid: app.conversationId })
  messages.value.push(m)
  sending.value = true
  scrollToEnd()

  const ctl = new AbortController()
  abortCtl = ctl
  // 不用 `AbortSignal.timeout()`：它无法与「手动点停止」共用同一个 controller。
  const timer = setTimeout(() => ctl.abort(), CLIENT_TIMEOUT_MS)
  const tick = setInterval(scrollToEnd, 400)

  try {
    const resp = await fetch('/api/v1/agent/run', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      // `conversation_id` 为 `null` ⇒ 服务端**懒建**一条新线程（首次提问走这条）。
      // 只传 id、不传历史：历史由服务端按 (租户, 用户) 从库里取，
      // 客户端塞历史等于把「模型看到什么」交给浏览器 —— 那是一条注入面。
      body: JSON.stringify({ question: q, enable_masking: masking.value, conversation_id: m.cid || null }),
      signal: ctl.signal,
    })

    if (!resp.ok) {
      let detail = ''
      try { const ej = await resp.json(); detail = ej.detail || ej.error || '' } catch (e) {}
      m.err = resp.status === 403
        ? '当前空间未开通「智能调度」，或你的账号无权使用该模块。'
        : (detail || `请求失败（HTTP ${resp.status}）`)
      return
    }
    if (!resp.body) { m.err = '浏览器不支持流式响应。'; return }

    // 🔴 事件源用 `fetch` + `ReadableStream`，**不是 `EventSource`** ——
    // `EventSource` 是 GET-only，塞不进请求体。分帧逻辑与主 SPA
    // `static/js/stores/query-store.js` 逐字一致（`\n` 切开、留最后一段在 buffer）。
    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        try { handleEvent(JSON.parse(line.slice(6)), m) } catch (e) { /* 单帧坏不致命 */ }
      }
      scrollToEnd()
    }
  } catch (e) {
    if (e && e.name === 'AbortError') m.err = '已停止（若为自动超时，则服务端仍在处理，可稍后在查询历史中查看结果）。'
    else m.err = '请求失败：' + ((e && e.message) || e)
  } finally {
    clearTimeout(timer)
    clearInterval(tick)
    sending.value = false
    m.streaming = false
    abortCtl = null
    scrollToEnd()
    nextTick(() => taEl.value && taEl.value.focus())
  }
}

onMounted(async () => {
  taEl.value && taEl.value.focus()
  // 取「当前线程」的轮次。与 App.vue 的 `bootstrap()` **并发**（不 await 它）：
  // 本模块未开通时整壳已被 App 换掉、这个组件随即卸载，返回的轮次无用也无害；
  // 而 await bootstrap 会让首次进入多等一个来回。
  const turns = await app.loadConversation()
  // 🔴 只在「用户还没开始说话」时覆盖 —— 网络慢时用户可能已经问上了，
  // 那时把 messages 整个换掉会把在飞的那一轮从界面上抹掉（后端其实还在跑）。
  if (turns.length && !messages.value.length && !sending.value) {
    messages.value = restore(turns)
    scrollToEnd()
  }
})
onBeforeUnmount(() => { if (abortCtl) abortCtl.abort() })
</script>
