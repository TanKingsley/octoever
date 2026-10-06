/* 「文件」屏 + 对话屏附件条（2026-10-06，设计稿 `docs/agent-attachment-design.md` §4 D3 / §10）。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = 源码/AST 核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 它守的几件**静默**的事（每一条都"看着完全正常"）
 *
 * 🔴🔴 **两个作用域不许合并**（§4 D3 的两个量，本批的地基）：
 *   · `listAttachments(convId)` = **检索**作用域 —— 这次对话挂着什么（对话屏附件条）；
 *   · `listMyFiles()` = **可见性**作用域 —— 我全部会话里的文件（「文件」屏）。
 *   后端是两条端点、两个顺序（最新在前 / 上传先后）。**合并的表现是双向的**：
 *   把另一条会话的文件喂进这次对话（越权读），或者"我在别处传过的文件再也找不到"。
 *   ⇒ 两侧各有一条判据：store 里两条 URL 不同（Ⓢ1/Ⓢ2）、
 *     对话屏**0 处** `listMyFiles`（Ⓥ1）、「文件」屏**0 处** `listAttachments`（Ⓕ9）。
 *
 * 🔴🔴 **`ok=false` ⛔ 不许与「没有文件」合并。** 后端读失败时回的是
 *   `{attachments: [], ok: false}`；界面把它当空列表，就会在数据库抖一下之后
 *   说「你还**没有**文件」—— 那是句**假话**，用户据此以为自己传丢了，然后重传一遍。
 *   这条在**三个层面**各有一处：`load()` 里那支 `if (!d.ok)`（Ⓕ1）、
 *   模板里 `state === 'error'` 独立成一档且排在空态**之前**（Ⓕ2/Ⓕ3）、
 *   CSS 上那一档用的是 `.chat-banner.err`（Ⓩ3）。
 *
 * 🔴 **懒建出来的线程 id 必须走 `_setThread`**（Ⓢ4）。「先拖文件、再提问」是最自然的
 *   顺序，而线程是提问时才懒建的 ⇒ 不采纳服务端回吐的那个 id，用户紧接着提的问题会
 *   **另建一条线程**，刚传的文件不在里面（表现是"传了但模型看不见"，两边都查不出来）。
 *   ⛔ 也不许直接赋值 —— 改 `conversationId` 只有 `_setThread` 一个入口（同「历史对话」批）。
 *
 * 🔴 **迟到的响应必须丢掉**（Ⓥ3）。切线程那一瞬间上一次 `listAttachments` 可能还在飞，
 *   落进来就是「B 的对话里显示着 A 的文件」—— 而它看起来**完全正常**。
 *
 * 🔴 **附件条住在 `.composer` 里、⛔ 不在 `.msg-area` 里**（Ⓥ2）。`.msg-area` 是**滚动
 *   容器**（`.msg-scroll` 那一层），挂进去就被消息带走 —— 用户翻到半路就看不见自己
 *   刚传了什么（同 `JumpLatest` 那颗按钮当年的坑）。
 *
 * 🔴 **解析失败的附件照样要列出来**（Ⓥ6/Ⓥ8）。服务端**刻意不筛** `status`；前端一筛，
 *   「解析失败」就显示成「用户没传」—— 而模型下一轮会一口咬定「你并没有上传文件」，
 *   两边都没错、谁都查不出来。
 *
 * 🔴 **「文件」这一屏归模块开关，⛔ 不归超管门**（Ⓐ0）。它读的是**这个模块的运行时数据**
 *   （我自己传的文件），同「对话」「任务」；挂错了的表现是"普通用户在自己的空间里传了
 *   文件却看不到它"。
 *
 * ## ⚠️ 本文件**没有**渲染烟测（如实登记，⛔ 别当成已覆盖）
 *
 * `FilesView.vue` 的数据来自 `onMounted(load)` 里那个 `await`，SSR 下
 * `renderToString` 不等它 ⇒ 烟测只会渲出"正在读取文件…"，
 * 等于把事故现场摆成一个不会出事的场景（比没有更糟：它会让人以为这一层已经验过）。
 * ⇒ 与 `conversationlist_struct_check.js` 同一条登记。**本批不做。**
 *
 * ⚠️ 判据是**真文件**（⛔ 无 argv 覆盖开关）。
 */
const fs = require('fs')
const path = require('path')
const sfc = require(path.join(__dirname, '../node_modules/@vue/compiler-sfc'))
const parser = require(path.join(__dirname, '../node_modules/@babel/parser'))

const ROOT = path.join(__dirname, '..')
const FILES = 'src/views/FilesView.vue'
const APP = 'src/stores/app.js'
const CHAT = 'src/views/ChatView.vue'
const APPTOP = 'src/App.vue'
const CSSF = '../src/octoever/static/css/agent.css'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是取不到文件 / 解析失败就往下用）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

const read = p => fs.readFileSync(path.join(ROOT, p), 'utf8')
/** 把注释**等长填空**（换行保留）⇒ 偏移不变，同一份 AST 的 `start`/`end` 仍可用。 */
function blankRanges(text, ranges) {
  let out = text
  for (const r of [...(ranges || [])].sort((a, b) => b.start - a.start)) {
    out = out.slice(0, r.start) + text.slice(r.start, r.end).replace(/[^\n]/g, ' ') + out.slice(r.end)
  }
  return out
}
const flat = s => (s || '').replace(/\s+/g, ' ')

/** 抠出所有函数源码切片（已剥注释）+ 整份剥注释后的代码。
 *  ⚠️ 必须**递归全树**：店里的动作住在 `defineStore(…, () => {…})` 里、
 *  SFC 那边被 `compileScript` 塞进 `export default { setup() {…} }` ⇒ 只扫
 *  `program.body` 一个都取不到，而取不到的后果是**整段断言静默跳过**（剩下的全绿）。 */
function fnMap(src) {
  const ast = parser.parse(src, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const code = blankRanges(src, ast.comments)
  const out = {}
  ;(function scan(n) {
    if (!n || typeof n !== 'object') return
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name) {
      out[n.id.name] = code.slice(n.start, n.end)
    }
    /* `const x = () => {…}` 也要收 —— 将来有人把 `async function` 改成箭头函数
       就会**静默失联**（取不到 ⇒ 那段断言跳过 ⇒ 剩下的照绿）。 */
    if (n.type === 'VariableDeclarator' && n.id && n.id.name
        && n.init && (n.init.type === 'ArrowFunctionExpression' || n.init.type === 'FunctionExpression')) {
      out[n.id.name] = code.slice(n.init.start, n.init.end)
    }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'range' || k === 'leadingComments' || k === 'trailingComments') continue
      const v = n[k]
      if (Array.isArray(v)) v.forEach(scan)
      else if (v && typeof v === 'object' && typeof v.type === 'string') scan(v)
    }
  })(ast.program)
  return { code, fns: out }
}

/* ══ ① 「文件」屏（`src/views/FilesView.vue`）════════════════════════════════ */
const filesSrc = read(FILES)
const filesParsed = sfc.parse(filesSrc, { filename: FILES })
assert(filesParsed.errors.length === 0,
  'Ⓕ0a SFC 解析无错' + (filesParsed.errors.length ? ' —— ' + filesParsed.errors[0].message : ''))
const filesTpl = filesParsed.descriptor.template.content
const FILES_FNS = fnMap(sfc.compileScript(filesParsed.descriptor, { id: 'f' }).content).fns

{
  const want = ['load', 'doDelete', 'shortId', 'sizeText', 'timeText']
  const miss = want.filter(n => !FILES_FNS[n])
  // ⚠️ 阳性对照：取不到时下面整段会**静默跳过**（本仓栽过的那种"全绿的空洞"）。
  assert(miss.length === 0,
    'Ⓕ0b 取到五个函数（`load` / `doDelete` / `shortId` / `sizeText` / `timeText`）'
    + ' —— 阳性对照：取不到时下面整段静默跳过'
    + (miss.length ? ` —— 缺 ${miss.join('、')}` : ''))
}

/* 🔴🔴 读失败 ≠ 没有文件。 */
{
  const b = flat(FILES_FNS.load)
  const iOk = b.indexOf('if (!d.ok)')
  const iRows = b.indexOf('rows.value = d.attachments')
  const branch = iOk >= 0 ? b.slice(iOk, iRows > iOk ? iRows : b.length) : ''
  assert(iOk >= 0 && iRows > iOk && /state\.value = 'error'/.test(branch) && /return/.test(branch),
    'Ⓕ1 🔴🔴 `load()` 里那段 `if (!d.ok)` 排在 `rows.value = d.attachments` **之前**、'
    + '且带 `state.value = \'error\'` 与 `return` —— 少了它，`ok=false`（读失败）会'
    + '落到 `rows.value = []` ⇒ 界面说「你还**没有**文件」，用户据此以为自己传丢了'
    + `（实得 门@${iOk} / 赋值@${iRows}）`)
  assert(!/rows\.value\s*=\s*\[\]/.test(branch),
    'Ⓕ2 🔴 读失败那一支里**不**把 `rows` 清空 —— 清空 = 把"读不到"显示成"没有"，'
    + '那是**假话**（用户唯一能做的处置是重传一遍，于是问题更糟）')
}

/* 🔴 那一档必须**独立成一档、且排在空态之前**（合成一档 / 排后面，两条路都通向同一句假话）。 */
{
  const iErr = filesTpl.indexOf("state === 'error'")
  const iEmpty = filesTpl.indexOf('!rows.length')
  assert(iErr >= 0 && iEmpty > iErr,
    "Ⓕ3 🔴🔴 模板里 `v-else-if=\"state === 'error'\"` 排在 `v-else-if=\"!rows.length\"` **之前**"
    + ' —— 反过来：`ok=false` 时 `rows` 正好是空的，空态那一档会先接住，'
    + '屏幕上写着「还没有文件」，而**服务端一个字都没读到**'
    + `（实得 失败档@${iErr} / 空态@${iEmpty}）`)
  assert(/v-else-if="state === 'error'" class="chat-banner err"/.test(filesTpl),
    "Ⓕ4 🔴 那一档的门后面**直接**是 `class=` —— ⛔ 不许被 `&& rows.length` 之类收窄："
    + '收窄之后读失败恰好落在空态上，与"没有文件"显示成同一屏')
}

/* 🔴 删完**重拉**，⛔ 不本地删。 */
{
  const b = flat(FILES_FNS.doDelete)
  assert(/await load\(\)/.test(b) && !/rows\.value\s*=\s*rows\.value/.test(b),
    'Ⓕ5 🔴 `doDelete` 删完**重拉**（`await load()`）—— 本地 `filter` 掉那一行的话，'
    + '"服务端其实没删成"（端点回 404 我们当成功）在这一屏上**永远看不出来**：'
    + '刷新一下它又回来了，而用户以为早删干净了')
  const iLoad = b.indexOf('await load()')
  const iNote = b.indexOf("note.value = '已删除")
  assert(iLoad >= 0 && iNote > iLoad,
    "Ⓕ6 🔴 那句「已删除」写在 `await load()` **之后** —— `load()` 开头会把 `note` 清空"
    + '（它同时服务于那颗「刷新」按钮）⇒ 写在前面就是一行**永远看不见**的代码'
    + `（实得 重拉@${iLoad} / 提示@${iNote}）`)
}

/* 🔴 下载走 `<a :href>`，⛔ 不在这边 fetch。 */
{
  assert(/:href="app\.attachmentUrl\(r\.conversation_id, r\.id\)"/.test(filesTpl)
    && /download/.test(filesTpl),
    'Ⓕ7 🔴 下载是 `<a :href="app.attachmentUrl(…)">`（带 `download`）—— 后端那条端点自带 '
    + '`Content-Disposition: attachment`，同源导航自己带上会话 cookie ⇒ 一个 `<a>` 就够。'
    + '照 `exportSkillZip` 那套 fetch+blob 是平白多一次内存里的大文件往返'
    + '（那是为**跨源读不到的响应头**付的代价，这里没有）')
  assert(!/app\.api\(/.test(filesSrc),
    'Ⓕ8 🔴 这一屏**0 处** `app.api(` —— 它是"看 + 下载 + 删"三件事，没有一处需要自己发请求；'
    + '出现 `app.api(` 说明有人把下载改成了 fetch（见上一条）')
}

/* 🔴 naive 时间串不许补 `Z`。 */
{
  const b = flat(FILES_FNS.timeText)
  assert(/new Date\(v\)/.test(b) && !/Z['"]/.test(b),
    'Ⓕ9 🔴 `timeText` 对服务端给的 **naive** 串直接用 `new Date(v)`，⛔ **不补 `Z`** —— '
    + 'ES 规范把"带时间分量、不带偏移"的串当**本地时间**解析，而库里存的正是 '
    + '`datetime.now()` 的本地值 ⇒ 两边口径一致。补了 `Z` 就是凭空加 8 小时，'
    + '表现是"刚传的文件显示成 8 小时前"，而它看着像句正常的时间')
}

/* 🔴 截断必须说出来。 */
{
  assert(/v-if="truncated"/.test(filesTpl) && /truncated\.value = !!d\.truncated/.test(flat(FILES_FNS.load)),
    'Ⓕ10 🔴 服务端 `truncated` 要在界面上**说出来**（模板里那个 `v-if="truncated"` + '
    + '`load()` 里那句赋值）—— 静默少几个文件的话，界面与「我只有这么多」长得**'
    + '一模一样**，而用户永远不会去翻更早的那些')
}

/* 🔴 这一屏**没有上传入口**（作用域不合并的另一面）。 */
{
  assert(!/type="file"/.test(filesSrc) && /在「对话」里上传文件/.test(filesSrc),
    'Ⓕ11 🔴 「文件」屏**没有**上传入口（模板里 0 处 `type="file"`），且明写了'
    + '「在「对话」里上传文件」—— 附件的作用域是**会话级**，从这一屏上传就得先凭空建一条'
    + '线程，而那条线程在这一屏里**不可见**（它按用户列、不按会话）⇒ 用户看到一份文件'
    + '出现，却不知道它属于哪次对话，下次提问也不会带上它')
}

/* ══ ② store：两条读路径（`src/stores/app.js`）══════════════════════════════ */
const appSrc = read(APP)
const { fns: APP_FNS } = fnMap(appSrc)

{
  const want = ['listAttachments', 'listMyFiles', 'uploadAttachments',
    'deleteAttachment', 'attachmentUrl']
  const miss = want.filter(n => !APP_FNS[n])
  assert(miss.length === 0,
    'Ⓢ0 取到五个动作（`listAttachments` / `listMyFiles` / `uploadAttachments` / '
    + '`deleteAttachment` / `attachmentUrl`）—— 阳性对照'
    + (miss.length ? ` —— 缺 ${miss.join('、')}` : ''))
}

/* 🔴🔴 两条读路径 = 两条 URL。 */
{
  const A = flat(APP_FNS.listAttachments)
  const M = flat(APP_FNS.listMyFiles)
  assert(/\/api\/v1\/agent\/attachments\/' \+ encodeURIComponent\(convId\)/.test(A),
    'Ⓢ1 🔴🔴 `listAttachments` 打的是**带会话 id** 那条路（`/attachments/` + `encodeURIComponent(convId)`）'
    + ' —— 它是**检索**作用域：这次对话挂着什么。⛔ 别让它去打不带 id 的那条')
  assert(/'\/api\/v1\/agent\/attachments',/.test(M) && !/encodeURIComponent/.test(M),
    'Ⓢ2 🔴🔴 `listMyFiles` 打的是**不带任何 id** 那条路（`\'/api/v1/agent/attachments\', `）'
    + ' —— 它是**可见性**作用域：我全部会话里的文件。两条合并的表现是双向的：'
    + '把别的会话的文件喂进这次对话，或者"我在别处传过的文件再也找不到"')
  assert(!/\.value\s*\+?=(?:[^=]|$)/.test(A) && !/\.value\s*\+?=(?:[^=]|$)/.test(M),
    'Ⓢ3 🔴 两条读路径**都不写 store 的 ref** —— 只在调用点用一次。「列表进 store 常驻」'
    + '是 `stores/app.js` 里那条既有规矩明令禁止的（易失副本更容易漂）：'
    + '落地了它，切到别的屏再回来看到的是陈旧的一份，而界面上毫无异常')
}

/* 🔴🔴 懒建出来的线程 id 走 `_setThread`，⛔ 不直写。 */
{
  const b = flat(APP_FNS.uploadAttachments)
  /* ⚠️ `(?:[^=]|$)` 收尾是**必须的**：只写 `=` 会被 `===` 的第三个 `=` 接住 ⇒ **读**被当成**写**。 */
  const WRITE_PTR = /conversationId\.value\s*\+?=(?:[^=]|$)/
  assert(/_setThread\(/.test(b) && !WRITE_PTR.test(b),
    'Ⓢ4 🔴🔴 `uploadAttachments` 采纳懒建出来的 id 时走 `_setThread(…)`、⛔ **不直写** '
    + '`conversationId.value =` —— 「先拖文件、再提问」是最自然的顺序，而线程是提问时'
    + '才懒建的：不采纳那个 id，紧接着提的问题会**另建一条线程**，刚传的文件不在里面'
    + '（表现是"传了但模型看不见"，两边都查不出来）；直写则是绕开了那唯一的入口')
}

/* ⚠️ `_silent` 的分法照本仓既有口径：**列**表静默（那一屏自己有 loading 三态），
   **上传/删除**不静默（一次重请求、行内按钮就是它的反馈）。 */
{
  const A = flat(APP_FNS.listAttachments)
  const M = flat(APP_FNS.listMyFiles)
  const U = flat(APP_FNS.uploadAttachments)
  const D = flat(APP_FNS.deleteAttachment)
  assert(/_silent: true/.test(A) && /_silent: true/.test(M),
    'Ⓢ5 🔴 两条**读**路径都带 `_silent: true` —— 两张屏各自有 loading 三态与失败横幅，'
    + '再弹一次就是同一件事说两遍（`api()` 自己一字不弹是既有口径）')
  assert(!/_silent/.test(U) && !/_silent/.test(D),
    'Ⓢ6 🔴 **上传/删除不静默** —— 它们各是一次明确的用户动作，行内那颗按钮就是它的反馈；'
    + '静默掉失败的话，用户点完删除、界面上一行没了（本地 filter 掉的），'
    + '下次刷新它又回来了，而且**全程没有一句话**')
}

/* 🔴 漏导出 ⇒ 组件里 `undefined` ⇒ 点击静默无反应，而 build 全绿。 */
{
  const tail = appSrc.slice(appSrc.lastIndexOf('return {'))
  const miss = ['listAttachments', 'listMyFiles', 'uploadAttachments',
    'deleteAttachment', 'attachmentUrl']
    .filter(n => !new RegExp(`\\b${n}\\b`).test(tail))
  assert(miss.length === 0,
    'Ⓢ7 🔴 五个动作**都在** `return { … }` 的导出块里（漏一个 ⇒ 组件里是 `undefined` ⇒ '
    + '图标点了静默无反应，而 build 与其余断言全绿）'
    + (miss.length ? ` —— 没导出：${miss.join('、')}` : ''))
}

/* 🔴 下载地址**只拼一份**（同 `_content_disposition` 的理由）。 */
{
  const P = "/api/v1/agent/attachments/"
  assert(flat(APP_FNS.attachmentUrl).includes(P) && flat(APP_FNS.deleteAttachment).includes(P),
    'Ⓢ8 🔴 下载地址只在这两个动作里各拼一次、且前缀**逐字相同**'
    + '（`/api/v1/agent/attachments/`）—— 两处各拼一份的话，将来路由一改就是'
    + '"列表里点得动、下载 404"，而那个 404 看着像"文件被删了"')
}

/* ══ ③ 对话屏附件条（`src/views/ChatView.vue`）══════════════════════════════ */
const chatSrc = read(CHAT)
const chatParsed = sfc.parse(chatSrc, { filename: CHAT })
assert(chatParsed.errors.length === 0,
  'Ⓥ0a SFC 解析无错' + (chatParsed.errors.length ? ' —— ' + chatParsed.errors[0].message : ''))
const chatTpl = chatParsed.descriptor.template.content
const chatScript = sfc.compileScript(chatParsed.descriptor, { id: 'v' }).content
const CH = fnMap(chatScript)
const CHAT_FNS = CH.fns

{
  const want = ['refreshAtts', 'doUpload', 'onPicked', 'removeAtt', 'onDragOver', 'upText']
  const miss = want.filter(n => !CHAT_FNS[n])
  assert(miss.length === 0,
    'Ⓥ0b 取到六个函数（`refreshAtts` / `doUpload` / `onPicked` / `removeAtt` / '
    + '`onDragOver` / `upText`）—— 阳性对照'
    + (miss.length ? ` —— 缺 ${miss.join('、')}` : ''))
}

/* 🔴🔴 附件条的取数源**只能是** `listAttachments`（作用域不合并的另一半）。 */
{
  assert(/await app\.listAttachments\(cid\)/.test(flat(CHAT_FNS.refreshAtts))
    && !/listMyFiles/.test(chatSrc),
    'Ⓥ1 🔴🔴 附件条只打 `app.listAttachments(cid)`，且**整份 `ChatView.vue` 里 0 处** '
    + '`listMyFiles` —— 它是**会话级**的（这次对话挂着什么）。合并成"我的全部文件"的'
    + '表现是：**把别的会话里传的隐私文件喂进这次对话**（模型会把它们读进上下文），'
    + '而界面上只是"文件多了几个"，看上去完全正常')
}

/* 🔴 附件条住在 `.composer` 里、⛔ 不在 `.msg-area` 里。
   ⚠️ 用**模板 AST** 取（⛔ 不拿正则扫全文）："在哪个父节点下"才是承重的那件事
   —— 本仓吃过 `class` 挂错一层 ⇒ 子选择器静默不匹配的亏。 */
{
  const ast = chatParsed.descriptor.template.ast
  const classOf = n => {
    const a = (n.props || []).find(p => p.type === 6 && p.name === 'class')
    return a && a.value && a.value.content ? a.value.content : ''
  }
  const has = (cls, want) => new RegExp(`(^|\\s)${want}(\\s|$)`).test(cls)
  let barCount = 0, barInComposer = false, composerInMsgArea = false
  ;(function walk(nodes, chain) {
    for (const n of nodes || []) {
      if (!n || n.type !== 1) continue
      const cls = classOf(n)
      if (has(cls, 'att-bar')) {
        barCount++
        if (chain.some(c => has(classOf(c), 'composer'))) barInComposer = true
      }
      if (has(cls, 'composer') && chain.some(c => has(classOf(c), 'msg-area'))) {
        composerInMsgArea = true
      }
      walk(n.children, chain.concat([n]))
    }
    /* ⚠️ `descriptor.template.ast` 是 **ROOT（`type: 0`）**、不是那个根元素
       （`conversationlist_struct_check.js` 那边是 `(ast.children || []).filter(…)` 取的根）。
       👉 写成 `walk([ast], [])` 会被上面那句 `type !== 1` 一句 `continue` 掉，
       于是**一个元素都遍历不到** ⇒ `barCount` 恒 0 ⇒ Ⓥ2 **恒红**（这次就是这么发现的）。 */
  })((ast && ast.type === 1) ? [ast] : ((ast && ast.children) || []), [])
  assert(barCount === 1 && barInComposer,
    'Ⓥ2 🔴🔴 模板里 `.att-bar` **恰好一份、且住在 `.composer` 里**（实测 '
    + `份数=${barCount} / 在里面=${barInComposer}）—— 挂进 .msg-area 就被滚动带走`
    + '（那一层是滚动容器）：用户翻到半路看不见自己刚传了什么，'
    + '而它本来就属于"这次输入"、不属于消息流（同 `JumpLatest` 那颗按钮当年的坑）')
  assert(!composerInMsgArea,
    'Ⓥ3 🔴 `.composer` **不是** `.msg-area` 的后代 —— 反过来的话，输入框连同附件条'
    + '一起跟着消息滚走，而"回到最新"那颗按钮的定位上下文（`.msg-area`）也跟着扩大')
}

/* 🔴🔴 迟到的响应必须丢掉。 */
{
  const b = flat(CHAT_FNS.refreshAtts)
  const iGuard = b.indexOf('app.conversationId !== cid')
  const iSet = b.indexOf('atts.value = d.attachments')
  assert(iGuard >= 0 && iSet > iGuard,
    'Ⓥ4 🔴🔴 `refreshAtts` 里那道 id 比对（`app.conversationId !== cid` ⇒ `return`）'
    + '排在 `atts.value = …` **之前** —— 切线程那一瞬间上一次请求可能还在飞，'
    + '落进来就是「B 的对话里显示着 A 的文件」，而它看起来**完全正常**'
    + `（实得 比对@${iGuard} / 赋值@${iSet}）`)
}

/* 🔴 首屏与后续每一次切换**走同一条路**。 */
{
  const code = flat(CH.code)
  assert(/watch\(\s*\(\)\s*=>\s*app\.conversationId\s*,\s*refreshAtts\s*,\s*\{\s*immediate:\s*true\s*\}\)/.test(code),
    'Ⓥ5 🔴 `watch(() => app.conversationId, refreshAtts, { immediate: true })` —— '
    + '`immediate` 不是风格：首屏（`onMounted` 里 `loadConversation()` 设好指针之后）'
    + '与后续每一次切换必须走**同一条路**，少了它就得在 `onMounted` 里再补一句，'
    + '而那两份实现迟早只改一份（漏掉的那条表现是"某一条入口进来附件条是空的"）')
}

/* 🔴 选完必须清 `input.value`。 */
{
  assert(/e\.target\.value = ''/.test(flat(CHAT_FNS.onPicked)),
    "Ⓥ6 🔴 `onPicked` 里清 `e.target.value = ''` —— 不清的话**再选同一个文件不会触发 "
    + '`change`**（浏览器认为值没变）：表现是"我把刚才那份删了，想再传一遍，点了没反应"，'
    + '而用户会以为是自己没点中')
}

/* 🔴 解析失败的照样列出来。 */
{
  assert(/v-for="a in atts"/.test(chatTpl) && !/atts\.filter/.test(chatTpl),
    'Ⓥ7 🔴 chips 的渲染源就是 `atts` 本身（`v-for="a in atts"`）—— ⛔ **不筛 `status`**：'
    + '服务端刻意不筛（`failed` 有行），前端一筛就把"解析失败"显示成"用户没传"，'
    + '而模型下一轮会一口咬定「你并没有上传文件」，两边都没错、谁都查不出来')
  assert(/:class="\{ bad: a\.status !== 'ready' \}"/.test(chatTpl),
    'Ⓥ8 🔴 非 `ready` 的 chip 带 `bad` 类（CSS 上给红边 + 红字）—— 少了它，"这份读不出内容"'
    + '在界面上与已就绪的**肉眼不可分**，用户唯一能做的处置（重传 / 换格式）就不会发生')
  assert(/:title="a\.status === 'ready'/.test(chatTpl) && /a\.error/.test(chatTpl),
    'Ⓥ9 🔴 那颗 chip 的 `title` 要带上**服务端给的那句话**（`a.error`）—— 只显示一个"失败"'
    + '标记的话，用户唯一能做的就是再传一遍，然后一样失败（那些话是"扫描件读不出文字"'
    + '/"缺少解析依赖"这类可处置的原因）')
}

/* 🔴 只在**没落库**的那两种上说失败，⛔ 不重复说。 */
{
  const b = flat(CHAT_FNS.doUpload)
  assert(/rs\.filter\(r => r\.status !== 'ready' && r\.status !== 'failed'\)/.test(b),
    'Ⓥ10 🔴 `upRows` 只装 `rejected` / `error` 两种结果（`status !== \'ready\' && '
    + '`!== \'failed\'`）—— 它们服务端**没有行**，不在这里说就是"拖进去了，'
    + '什么都没发生"；而 `failed` **有行**、归上面那颗 chip 的红标记 ⇒ 装进来'
    + '同一件事说两遍（且第二次上传才清，会赖在屏幕上）')
}

/* 🔴 拖放只认**文件**。 */
{
  assert(/includes\('Files'\)/.test(flat(CHAT_FNS.onDragOver)),
    "Ⓥ11 🔴 `onDragOver` 里判 `types` 含 `'Files'` —— 不判的话，在输入框里拖一段"
    + '**选中的文字**经过这条也会亮起"松手即可上传"，松手之后什么都不会发生'
    + '（`dataTransfer.files` 是空的），而那圈虚线已经许诺过了')
}

/* 🔴 读失败**不许**把已有的清掉 —— 锦上添花的东西反过来擦屁股。 */
{
  const b = flat(CHAT_FNS.refreshAtts)
  const catchBody = (b.match(/catch\s*\([^)]*\)\s*\{([^}]*)\}/) || [, ''])[1]
  assert(!/atts\.value\s*=/.test(catchBody),
    'Ⓥ12 🔴 `refreshAtts` 的 `catch` 里**不碰** `atts` —— 附件读失败是锦上添花的事'
    + '（对话本身还能用），把已有的清空就是"服务端抖了一下、我刚传的文件从屏幕上'
    + '消失了"，而那条对话其实还好好的')
}

/* ══ ④ 侧栏那一项（`src/App.vue`）═════════════════════════════════════════ */
{
  const topSrc = read(APPTOP)
  /* ⚠️ `tabs` 是 `computed(() => {…})` ⇒ `fnMap` 收不到（它不是函数声明、也不是
     箭头函数的直接赋值）⇒ 抠源码切片，⛔ 别拿全文比较（那样别的屏也会命中）。 */
  const iTabs = topSrc.indexOf('const tabs = computed(')
  const iEnd = topSrc.indexOf('out.push({ key: \'ext\'')
  const block = iTabs >= 0 && iEnd > iTabs ? topSrc.slice(iTabs, iEnd) : ''
  const iFiles = block.indexOf("key: 'files'")
  const iModule = block.indexOf('app.moduleOn')
  const iAdmin = block.indexOf('app.canConfigureExternal')
  assert(iFiles > iModule && (iAdmin < 0 || iFiles < iAdmin),
    "Ⓐ0 🔴 「文件」那一项挂在 **`app.moduleOn`** 块里、排在 `canConfigureExternal` "
    + '**之前** —— 它读的是**这个模块的运行时数据**（我自己传的文件、模型导出的产物），'
    + '同「对话」「任务」；挂到超管门上的表现是"普通用户在自己的空间里传了文件'
    + '却看不到它"（而他明明有这个文件）'
    + `（实得 项@${iFiles} / 模块门@${iModule} / 超管门@${iAdmin}）`)
  assert(/out\.push\(\{ key: 'files', label: '文件', icon: Icons\.folder \}\)/.test(block),
    'Ⓐ1 🔴 那一项是 `{ key: \'files\', label: \'文件\', icon: Icons.folder }` —— '
    + '`folder` 是主仓已有、本模块此前从未用过的一枚（形状是"左上带页签的文件夹"，'
    + '与侧栏其余七枚不相似）；换回 `select`（圆角托盘 + 一道穿过上缘的对勾）'
    + '就成了两枚看着一样的图标挨在一起')
  assert(/<FilesView v-if="app\.activeTab === 'files'" \/>/.test(topSrc),
    'Ⓐ2 🔴 主区里挂了 `<FilesView v-if="app.activeTab === \'files\'" />` —— 少了它，'
    + '侧栏那一项点下去**什么都不出现**（选中态变了、主区还是上一屏），'
    + '而 build 与所有结构检查全绿')
}

/* ══ ⑤ CSS（`src/octoever/static/css/agent.css`）═══════════════════════════ */
const cssRaw = read(CSSF)
/* 🔴 **匹配前必须先剥掉 CSS 注释**（等长填空、保留换行）—— 本节大量引用选择器原文，
   它们是埋伏（同 `conversationlist_struct_check.js` 那条注释里记的事故）。 */
const cssCode = cssRaw.replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
{
  const ruleOf = sel =>
    (cssCode.match(new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{[^}]*\\}')) || [''])[0]
  const fileView = ruleOf('.files-view')
  assert(/overflow-y\s*:\s*auto/.test(fileView) && /min-height\s*:\s*0/.test(fileView),
    'Ⓩ1 🔴 `.files-view` 是 `flex:1` + `overflow-y:auto` + `min-height:0`（**自己滚**）—— '
    + '它是 `<main>` 的直接子元素，没有 `min-height:0` 的话自动最小尺寸闸失效：'
    + '内容把主区撑破 ⇒ **跟着主区一起滚**，侧栏被顶上去（同 `.tasks-view` 那一次的教训）')
  assert(/white-space\s*:\s*nowrap/.test(ruleOf('.fl-name'))
    && /text-overflow\s*:\s*ellipsis/.test(ruleOf('.fl-name')),
    'Ⓩ2 🔴 长文件名必须**截断**（`.fl-name` 的 `nowrap` + `ellipsis`）—— 中文文件名可以很长，'
    + '不截的话这一行的「下载 / 删除」两颗按钮会被挤出可视区，而它们才是这一行的用处')
  assert(/text-overflow\s*:\s*ellipsis/.test(ruleOf('.att-chip-t')),
    'Ⓩ3 🔴 附件条上那份文件名同样要截断（`.att-chip-t`）—— 不截的话那颗 `×` 被挤出去，'
    + '而用户唯一的"移除"入口就是它')
}

/* 🔴🔴 武装态必须与 `:hover:not(:disabled)` **同层并列**（本仓的老坑）。
   `.tk-btn.danger:hover:not(:disabled)` 是 (0,4,0)；只写 `.fl-row .tk-btn.armed` (0,3,0)
   的话，鼠标停在刚点过的那颗按钮上时规则**被 hover 吃掉** —— 表现是"点了删除，按钮没变"。 */
{
  const armed = (cssCode.match(/\.fl-row \.tk-btn\.danger\.armed[^{]*\{[^}]*\}/) || [''])[0]
  assert(/background\s*:\s*var\(--c-danger\)/.test(armed)
    && /color\s*:\s*var\(--c-on-accent\)/.test(armed),
    'Ⓩ4 🔴🔴 武装态那条的选择器里带着 **`.danger`**（`.fl-row .tk-btn.danger.armed`）、'
    + '且底色取的是**块级红** `--c-danger` + 前景 `--c-on-accent` —— 少了 `.danger`，'
    + '这条是 (0,3,0)，**输给** `.tk-btn.danger:hover:not(:disabled)` 的 (0,4,0) ⇒'
    + '鼠标停在刚点过的那颗按钮上时武装态当场褪回浅红底（"点了删除，按钮没变"）；'
    + '⛔ 底色也别换成 `--c-danger-text`（那是给**字**调的，当底用时深色下和卡片底同色）')
}

/* ── 收尾 ────────────────────────────────────────────────────────────────
   🔴 **不 `process.exit(1)`**：`spawnSync` 的管道下会掐掉尾部输出 ⇒ 变异装置收到截断的
   stdout ⇒ 按"检查自己崩了"判 ⇒ 本文件全部变异**静默失效**（step2b 栽过这一次）。 */
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
  process.exitCode = 1
} else {
  console.log(`\n全部 ${ok.length} 条通过`)
}
for (const m of ok) console.log('  ✓ ' + m)

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）─────
const MUTATIONS = [
  ['F1 🔴🔴 「文件」屏把「读失败」当成「没有文件」（数据库抖一下就说你没有文件）',
   'src/views/FilesView.vue',
   [["    const d = await app.listMyFiles()\n"
     + "    if (!d.ok) {\n"
     + "      /* 🔴 这里**不是** `rows = d.attachments` 就完事：`ok=false` 是读失败，\n"
     + "         把它当成空列表就是那句「你还没有文件」的假话。 */\n"
     + "      state.value = 'error'\n"
     + "      err.value = '服务端读不到文件列表（不是\"你没有文件\"）。请稍后重试。'\n"
     + "      return\n"
     + "    }\n"
     + "    rows.value = d.attachments || []",
     "    const d = await app.listMyFiles()\n"
     + "    rows.value = d.attachments || []"]],
   'Ⓕ1 🔴🔴'],

  ['F2 🔴 空态那一档排到「读取失败」**前面**（ok=false 时 rows 正好是空的）',
   'src/views/FilesView.vue',
   [['    <div v-else-if="state === \'error\'" class="chat-banner err" style="margin:0;">\n'
     + '      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>\n'
     + '      <div><b>读取失败</b><br>{{ err }}</div>\n'
     + '    </div>\n'
     + '\n'
     + '    <div v-else-if="!rows.length" class="empty-fill">\n'
     + '      <div class="eh">还没有文件</div>\n'
     + '      <div class="es">去「对话」里把一份文档拖进输入框上方的那一条，或者让模型\n'
     + '        「把结果导出成 docx」—— 两种都会出现在这里。</div>\n'
     + '    </div>',
     '    <div v-else-if="!rows.length" class="empty-fill">\n'
     + '      <div class="eh">还没有文件</div>\n'
     + '      <div class="es">去「对话」里把一份文档拖进输入框上方的那一条，或者让模型\n'
     + '        「把结果导出成 docx」—— 两种都会出现在这里。</div>\n'
     + '    </div>\n'
     + '\n'
     + '    <div v-else-if="state === \'error\'" class="chat-banner err" style="margin:0;">\n'
     + '      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>\n'
     + '      <div><b>读取失败</b><br>{{ err }}</div>\n'
     + '    </div>']],
   'Ⓕ3 🔴🔴'],

  ['F3 🔴 删完本地删掉那一行、不重拉（"服务端其实没删成"永远看不出来）',
   'src/views/FilesView.vue',
   [["    await app.deleteAttachment(r.conversation_id, r.id)\n"
     + "    /* 🔴 删完**重拉**而不是本地 `filter` 掉：本地删掉的话，\"服务端其实没删成\"\n"
     + "       （那条端点回 404 我们就当成功）在这一屏上永远看不出来 —— 刷新一下它又回来了。\n"
     + "       ⚠️ 那句提示必须写在 `await load()` **之后**：`load()` 开头会把 `note` 清空\n"
     + "       （它同时服务于\"刷新\"按钮），写在前面就是一行**永远看不见**的代码。 */\n"
     + "    await load()",
     "    await app.deleteAttachment(r.conversation_id, r.id)\n"
     + "    rows.value = rows.value.filter(x => x.id !== r.id)"]],
   'Ⓕ5 🔴'],

  ['F4 🔴 那句「已删除」挪到 `load()` **之前**（一行永远看不见的代码）',
   'src/views/FilesView.vue',
   [["    await load()\n    note.value = '已删除：' + r.filename",
     "    note.value = '已删除：' + r.filename\n    await load()"]],
   'Ⓕ6 🔴'],

  ['F5 🔴 下载改成自己 fetch（放弃 `<a :href>` 那条）',
   'src/views/FilesView.vue',
   [['          <a class="tk-btn" :href="app.attachmentUrl(r.conversation_id, r.id)" download>下载</a>',
     '          <a class="tk-btn" :href="app.attachmentUrl(r.conversation_id, r.id)">下载</a>']],
   'Ⓕ7 🔴'],

  ['F6 🔴 给 naive 时间串补 `Z`（凭空加 8 小时 ⇒ "刚传的显示成 8 小时前"）',
   'src/views/FilesView.vue',
   [['  const d = new Date(v)', "  const d = new Date(v + 'Z')"]],
   'Ⓕ9 🔴'],

  ['F7 🔴 截断不说出来（静默少几个文件，界面与"我只有这么多"一模一样）',
   'src/views/FilesView.vue',
   [['      <p v-if="truncated" class="tk-note" style="margin-top:10px">',
     '      <p v-if="false" class="tk-note" style="margin-top:10px">']],
   'Ⓕ10 🔴'],

  ['F8 🔴 给「文件」屏加回一个上传入口（凭空建一条这一屏看不见的线程）',
   'src/views/FilesView.vue',
   [['      <span class="tk-dim">在「对话」里上传文件；模型导出的文档也会出现在这里</span>',
     '      <input type="file" multiple hidden>\n'
     + '      <span class="tk-dim">在「对话」里上传文件；模型导出的文档也会出现在这里</span>']],
   'Ⓕ11 🔴'],

  ['S1 🔴🔴 两条读路径合并（「文件」屏也去打会话级那条端点）',
   'src/stores/app.js',
   [["    const r = await api('/api/v1/agent/attachments', { _silent: true })",
     "    const r = await api('/api/v1/agent/attachments/' + encodeURIComponent(conversationId.value), { _silent: true })"]],
   'Ⓢ2 🔴🔴'],

  ['S2 🔴🔴 懒建出来的线程 id **直写** `conversationId`（绕开 `_setThread` 那个唯一入口）',
   'src/stores/app.js',
   [['      _setThread(d.conversation_id)', '      conversationId.value = d.conversation_id']],
   'Ⓢ4 🔴🔴'],

  ['S3 🔴 读路径落进 store 常驻（易失副本，切屏回来看到陈旧的一份）',
   'src/stores/app.js',
   [["    const r = await api('/api/v1/agent/attachments', { _silent: true })\n"
     + "    return await r.json()",
     "    const r = await api('/api/v1/agent/attachments', { _silent: true })\n"
     + "    conversationId.value = conversationId.value\n"
     + "    return await r.json()"]],
   'Ⓢ3 🔴'],

  ['S4 🔴 上传改成静默（点完删除/上传，失败一句话都没有）',
   'src/stores/app.js',
   [["    const r = await api('/api/v1/agent/attachments', { method: 'POST', body: form })",
     "    const r = await api('/api/v1/agent/attachments', { method: 'POST', body: form, _silent: true })"]],
   'Ⓢ6 🔴'],

  ['S5 🔴 漏导出其中一个动作（组件里是 undefined ⇒ 点击静默无反应）',
   'src/stores/app.js',
   [['           listAttachments, listMyFiles, uploadAttachments, deleteAttachment, attachmentUrl,',
     '           listAttachments, listMyFiles, uploadAttachments, deleteAttachment,']],
   'Ⓢ7 🔴'],

  ['V1 🔴🔴 附件条改打「我的全部文件」（把别的会话的隐私文件喂进这次对话）',
   'src/views/ChatView.vue',
   [['    const d = await app.listAttachments(cid)', '    const d = await app.listMyFiles()']],
   'Ⓥ1 🔴🔴'],

  ['V2 🔴 消息区里又挂一份附件条（那一层是滚动容器，翻到半路就看不见了）',
   'src/views/ChatView.vue',
   [['        <button v-show="showJump" class="jump-latest" @click="jumpToLatest" title="回到最新">',
     '        <div class="att-bar"></div>\n'
     + '        <button v-show="showJump" class="jump-latest" @click="jumpToLatest" title="回到最新">']],
   'Ⓥ2 🔴🔴'],

  ['V3 🔴🔴 迟到的响应不丢弃（B 的对话里显示着 A 的文件，且看起来完全正常）',
   'src/views/ChatView.vue',
   [['    if (app.conversationId !== cid) return   /* 🔴 迟到的响应，见上面第三条 */\n', '']],
   'Ⓥ4 🔴🔴'],

  ['V4 🔴 `watch` 去掉 `immediate`（首屏那条入口进来附件条是空的）',
   'src/views/ChatView.vue',
   [['watch(() => app.conversationId, refreshAtts, { immediate: true })',
     'watch(() => app.conversationId, refreshAtts)']],
   'Ⓥ5 🔴'],

  ['V5 🔴 选完不清 `input.value`（再传同一个文件"点了没反应"）',
   'src/views/ChatView.vue',
   [["  if (e.target) e.target.value = ''\n", '']],
   'Ⓥ6 🔴'],

  ['V6 🔴 chips 筛掉解析失败的（把"解析失败"显示成"用户没传"）',
   'src/views/ChatView.vue',
   [['<span v-for="a in atts" :key="a.id" class="att-chip"',
     '<span v-for="a in atts.filter(x => x.status === \'ready\')" :key="a.id" class="att-chip"']],
   'Ⓥ7 🔴'],

  ['V7 🔴 读失败时把已有的附件清空（服务端抖一下，刚传的文件从屏幕上消失）',
   'src/views/ChatView.vue',
   [["  } catch (e) { /* 见上面「不弹错、不清空」 */ }",
     '  } catch (e) { atts.value = [] }']],
   'Ⓥ12 🔴'],

  ['V8 🔴 只装 `rejected`（`error` 那一种拖进去"什么都没发生"）',
   'src/views/ChatView.vue',
   [["    upRows.value = rs.filter(r => r.status !== 'ready' && r.status !== 'failed')",
     "    upRows.value = rs.filter(r => r.status === 'rejected')"]],
   'Ⓥ10 🔴'],

  ['V9 🔴 拖放不判 `Files`（在输入框里拖一段选中的文字也会亮起"松手即可上传"）',
   'src/views/ChatView.vue',
   [["  if (!Array.from(types).includes('Files')) return\n", '']],
   'Ⓥ11 🔴'],

  ['A1 🔴 「文件」那一项挂到超管门上（普通用户传了文件却看不到它）',
   'src/App.vue',
   [["    out.push({ key: 'files', label: '文件', icon: Icons.folder })\n"
     + '  }\n'
     + '  if (app.canConfigureExternal) {\n'
     + "    out.push({ key: 'ext',",
     '  }\n'
     + '  if (app.canConfigureExternal) {\n'
     + "    out.push({ key: 'files', label: '文件', icon: Icons.folder })\n"
     + "    out.push({ key: 'ext',"]],
   'Ⓐ0 🔴'],

  ['A2 🔴 主区忘了挂 `<FilesView>`（侧栏点下去什么都不出现）',
   'src/App.vue',
   [['      <FilesView v-if="app.activeTab === \'files\'" />\n', '']],
   'Ⓐ2 🔴'],

  ['Z1 🔴 武装态丢了 `.danger`（被 `:hover:not(:disabled)` 按特异性吃掉）',
   '../src/octoever/static/css/agent.css',
   [['.fl-row .tk-btn.armed,.fl-row .tk-btn.danger.armed{background:var(--c-danger);',
     '.fl-row .tk-btn.armed,.fl-row .tk-btn.armed{background:var(--c-danger);']],
   'Ⓩ4 🔴🔴'],

  ['Z2 🔴 「文件」屏不自滚（内容把主区撑破，侧栏被顶上去）',
   '../src/octoever/static/css/agent.css',
   [['.files-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 32px}',
     '.files-view{flex:1;padding:20px 24px 32px}']],
   'Ⓩ1 🔴'],

  ['Z3 🔴 长文件名不截断（两颗按钮被挤出可视区）',
   '../src/octoever/static/css/agent.css',
   [['.fl-name{font-size:13px;color:var(--c-text);white-space:nowrap;overflow:hidden;\n'
     + '  text-overflow:ellipsis;margin-bottom:2px}',
     '.fl-name{font-size:13px;color:var(--c-text);margin-bottom:2px}']],
   'Ⓩ2 🔴'],
]
