/* 「文件」屏 + 对话屏附件条（2026-10-06，设计稿 `docs/archive/agent-attachment-design.md` §4 D3 / §10）。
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
/* ⚠️ 编译后的 **script 原文**单独留一份：第 ⑥ 组（右栏预览）要判
   "这一屏有没有自己 `fetch`" / "卸载钩子挂没挂" —— 那两件都在函数**外面**
   （`fnMap` 只收函数体，取不到 ⇒ 那两条会**恒真**：本仓栽过的"空洞断言"）。 */
const filesScript = sfc.compileScript(filesParsed.descriptor, { id: 'f' }).content
const FILES_FNS = fnMap(filesScript).fns
/* 🆕 2026-10-07：后缀 → 字形的映射住在这儿，**两个屏共用一份**
   （对话屏的附件 chip 与「文件」屏左边那一列）。判据见 Ⓥ14 / Ⓥ17。 */
const LIB = 'src/lib/filetype.js'
const libSrc = read(LIB)
const LIB_FNS = fnMap(libSrc).fns

{
  /* ⚠️ 2026-10-07：`sizeText` **从这里划掉** —— 它搬去了 `src/lib/format.js`
     （对话屏附件 chip 要显示同一个数，两处各写一份迟早只改一处）。
     🔴 这条名单是"**本文件里的函数**"，搬走的东西留在这儿就是一句**假话**
     （名字还在、实现不在）—— 而它正是下面整段的阳性对照。 */
  const want = ['load', 'doDelete', 'shortId', 'timeText']
  const miss = want.filter(n => !FILES_FNS[n])
  // ⚠️ 阳性对照：取不到时下面整段会**静默跳过**（本仓栽过的那种"全绿的空洞"）。
  assert(miss.length === 0,
    'Ⓕ0b 取到四个函数（`load` / `doDelete` / `shortId` / `timeText`）'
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

/* 🔴 这一屏**没有上传入口**（作用域不合并的另一面）。
   ⚠️ 2026-10-07 晚**重指**：这一条原先靠顶栏那句「在「对话」里上传文件；模型导出的文档
   也会出现在这里」成立 —— 那句话整条撤下了（与页头那段说明、以及空态里那句三处重复），
   ⇒ 判据改挂**空态里那句用户可见的话**（「去「对话」里把一份文档拖进…」）。判据一条没松：
   仍然是"没有上传入口 **且** 屏幕上说了去哪儿传"，只是那句话搬到了它真正有用的地方
   （列表为空时才需要被告诉去哪儿传）。⛔ 别把这句话删掉换成一个注释：注释用户看不见。 */
{
  assert(!/type="file"/.test(filesSrc) && /去「对话」里把一份文档/.test(filesSrc),
    'Ⓕ11 🔴 「文件」屏**没有**上传入口（模板里 0 处 `type="file"`），且屏幕上写明了'
    + '去哪儿传（空态那句「去「对话」里把一份文档拖进…」）—— 附件的作用域是**会话级**，'
    + '从这一屏上传就得先凭空建一条线程，而那条线程在这一屏里**不可见**'
    + '（它按用户列、不按会话）⇒ 用户看到一份文件出现，却不知道它属于哪次对话，'
    + '下次提问也不会带上它')
}

/* 🆕 2026-10-07：**顶上那两块撤下了**（用户：「上方的：刷新 / 在「对话」里上传文件…
   是不是可以去掉」）—— 那颗「刷新」与那句提示整条撤下。
   🔴 撤下的不只是装饰：「刷新」原先是**读取失败之后唯一的重试出口** ⇒ 它必须搬进
   上面那张失败横幅里，⛔ 不许连同它一起消失（横幅上「请稍后重试」那句就成了一句
   **没有出口**的话，而界面看着照样完整）。
   🔴 这一条只判**三样东西在不在**：「刷新」没了 · 重试那颗按钮在 · 它有样式规则。
   ⚠️ 「它挂在**横幅里面**」是另一件事、由 Ⓕ23 用模板 AST 判（⛔ 不是"文件里出现过
   `fl-retry`"—— 挪到横幅外变成一颗**常显**的按钮时，光看它在不在**照样绿**，
   而那等于把「刷新」原样搬了回来，只换了个名字）。 */
{
  assert(!/Icons\.refresh/.test(filesTpl)
    && /<button class="tk-btn fl-retry" @click="load\(\)">重试<\/button>/.test(filesTpl),
    'Ⓕ22 🔴 顶上那颗「刷新」撤下了（模板里 0 处 `Icons.refresh`），取代它的是'
    + '那颗「重试」。原「刷新」的日常用途（进屏已自动重拉、删完也重拉）几乎为零，'
    + '去掉不丢东西；丢的是"读失败之后怎么办"这条路 —— 现在归它。'
    + '⚠️ 它必须是一条**真按钮**（⛔ 不是一句"请重试"的文案）：光有文案就等于没有出口。'
    + '⚠️ 它的归属（住在横幅里）与它的样式规则见 Ⓕ23（那两条要用 `cssCode`，'
    + '而 `cssCode` 在本块里还没初始化）')
}

/* 🆕 2026-10-07：进屏即「已读」—— 那句「哪几份是新的」的**顺序与位置**。
   🔴 顺序：`newFileIds()` 必须在 `markFilesSeen()` **之前**（后者把水位推到最新，
   之后算出来的名单**恒为空**）；位置：两件都必须在 `rows.value = …` **之后**
   （= 读成功那一支里），⛔ 不许挪到 `if (!d.ok)` 判空之前。 */
{
  const b = flat(FILES_FNS.load)
  const iRows = b.indexOf('rows.value = d.attachments')
  const iNew = b.indexOf('app.newFileIds(')
  const iMark = b.indexOf('app.markFilesSeen(')
  assert(iRows >= 0 && iNew > iRows && iMark > iNew,
    'Ⓕ12 🔴🔴 `load()` 里 `app.newFileIds()` 排在 `app.markFilesSeen()` **之前**、'
    + '且两件都在 `rows.value = …` **之后** —— 顺序反了：`markFilesSeen` 先把水位'
    + '推到最新，紧接着算的名单**恒为空** ⇒ 「点了角标进来，一份都没标出来」，'
    + '而角标**确实**清掉了（看着像标记标错了地方）；位置反了（挪到 `!d.ok` '
    + '那道判空之前）：读失败也推水位 = 把**没看过**的文件当成看过了，'
    + '那几份再也不会被标出来，而用户这一屏**什么都没看见**'
    + `（实得 赋值@${iRows} / 名单@${iNew} / 推水位@${iMark}）`)
}

/* 🔴🆕 2026-10-07：**卸下的行在这一屏要看得出来**。
   用户在对话里收起一份、回这一屏什么变化都没有 ⇒ 他只会以为"文件没了"，
   而它其实**一行一字节都没动**（只是那条对话不再读它了）。 */
{
  assert(/v-if="r\.detached_at"/.test(filesTpl) && /class="fl-detached"/.test(filesTpl),
    'Ⓕ13 🔴🔴 卸下的行带 `v-if="r.detached_at"` 的中性标记 `.fl-detached`'
    + '（「已从该对话收起 —— 文件还在，可下载」）。⚠️ 用**中性色**而⛔ 不是 `.fl-bad` '
    + '那套红：卸下是**正常状态**，画成失败色会让用户去"修"一个没坏的东西'
    + '（变异 F3 就是把类名换成 `fl-bad` ⇒ 变红）。'
    + '⚠️ 它与 `.fl-bad` **可以同时出现**（卸下 + 解析失败），两条各占一行、互不覆盖。')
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
  const DT = flat(APP_FNS.detachAttachments)
  assert(/_silent: true/.test(A) && /_silent: true/.test(M),
    'Ⓢ5 🔴 两条**读**路径都带 `_silent: true` —— 两张屏各自有 loading 三态与失败横幅，'
    + '再弹一次就是同一件事说两遍（`api()` 自己一字不弹是既有口径）')
  assert(!/_silent/.test(U) && !/_silent/.test(D)
    && !/_silent/.test(DT),
    'Ⓢ6 🔴 **上传/删除不静默** —— 它们各是一次明确的用户动作，行内那颗按钮就是它的反馈；'
    + '静默掉失败的话，用户点完删除、界面上一行没了（本地 filter 掉的），'
    + '下次刷新它又回来了，而且**全程没有一句话**；'
    + '🆕 2026-10-07 的「卸下」（`detachAttachments`）同理：静默掉的话，卸下失败时 chips '
    + '原样留着（本地 filter 掉的假象也不会有），用户只会以为点了没反应')
}

/* 🔴🆕 2026-10-07：「卸下」两条写路径的形状 —— 本批**唯一**的语义开关。
   判据：路径 + 方法 + **"不带 ids 才是全部"那个哨兵**。 */
{
  const DT = flat(APP_FNS.detachAttachments)
  assert(/\/detach'/.test(DT) && /method: 'POST'/.test(DT)
    && DT.includes('body: ids == null ? {} : { ids }'),
    'Ⓢ9 🔴🔴 `detachAttachments` 打的是 `POST …/detach`，且**"全部"的判据是 '
    + '`ids == null`**（`body: ids == null ? {} : { ids }`）。'
    + '⚠️ 服务端把 `[]` 读成"一份都不卸"，而 `[]` 与 `undefined` 在本仓的调用点上'
    + '**既同真也同假** ⇒ 一旦有人把这句写成 `ids || []` 或 `{ ids: ids || [] }`，'
    + '`detachAttachments` 就会**静默什么都不做**（点了没反应、屏上没有任何异常）。'
    + '变异见 S9。⛔ 也别把它接回 `DELETE /attachments/{conv}`：那条**真的删**'
    + '（用户 2026-10-07 报的现场就是它），真删只留在「文件」屏的 `deleteAttachment`。')
  /* 🔴 判"标识符在不在"必须**先剥注释**：store 里那段 docstring 逐字提到了它
     （当时是"它与 `detach` 是一对"）。不剥的话这条**恒红**，而红的原因是注释。 */
  const appNoNote = appSrc.replace(/\/\*[\s\S]*?\*\//g, '')
  assert(!/remountAttachments/.test(appNoNote),
    'Ⓢ9b 🔴 store 里**没有** `remountAttachments` —— 用户 2026-10-07 第二句拍板：'
    + '这一排不需要"收起来 / 挂回"那一套，只剩下 chip 上那颗 `×`（一份一份地不展示）。'
    + '⚠️ 服务端那条 `POST …/remount` 与 `detach` **仍然是一对**（API 面留着）；'
    + '但**界面上没有入口**之前，store 里不留一个没人调的转发 —— 那正是"看着像有挂回、'
    + '其实点不到"的形状。要加回来，就得连一颗真按钮一起加（那时本断言自然跟着改：'
    + '⛔ 别只把它删了当没看见）。')
}

/* 🔴 漏导出 ⇒ 组件里 `undefined` ⇒ 点击静默无反应，而 build 全绿。 */
{
  const tail = appSrc.slice(appSrc.lastIndexOf('return {'))
  const miss = ['listAttachments', 'listMyFiles', 'uploadAttachments',
    'deleteAttachment',
    'detachAttachments', 'attachmentUrl']
    .filter(n => !new RegExp(`\\b${n}\\b`).test(tail))
  assert(miss.length === 0,
    'Ⓢ7 🔴 六个动作**都在** `return { … }` 的导出块里（漏一个 ⇒ 组件里是 `undefined` ⇒ '
    + '点了静默无反应，而 build 与其余断言全绿）'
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

/* 🆕 2026-10-07：「文件」角标那一组（未读水位 + 已读清零）。 */
{
  const tail = appSrc.slice(appSrc.lastIndexOf('return {'))
  const miss = ['filesUnread', 'syncFilesUnread', 'markFilesSeen', 'newFileIds', 'noteExported']
    .filter(n => !new RegExp(`\\b${n}\\b`).test(tail))
  assert(miss.length === 0,
    'Ⓢ9 🔴 角标那五个名字**都在** store 的 `return { … }` 导出块里'
    + '（`filesUnread` / `syncFilesUnread` / `markFilesSeen` / `newFileIds` / `noteExported`）'
    + ' —— 漏一个，组件里拿到的是 `undefined`：角标恒不显示、或者点进去'
    + '「什么都没标出来」，而 build 与其余断言**全绿**（同 Ⓢ7 那条推理）'
    + (miss.length ? ` —— 没导出：${miss.join('、')}` : ''))

  /* 🔴🔴 「未读」的水位键**必须带上空间与用户**。
     少了任何一段，同一个浏览器上换个人登录（或换个空间）看到的就是**别人**的水位
     —— 表现是"我刚进来就显示有 3 份没看过"或"我明明没看过却是 0"，
     而两边都像是这个功能坏了、看不出是键拼错了。 */
  const k = flat(APP_FNS._filesSeenKey || (() => ''))
  assert(/tenantId\.value/.test(k) && /username\.value/.test(k),
    'Ⓢ10 🔴🔴 水位键里**同时**带 `tenantId` 与 `username`（`agent.filesSeen.{空间}.{用户}`）'
    + ' —— 缺任何一段，换个身份登录（或换个空间）读到的就是**别人**的水位，'
    + '而症状（"刚进来就有 3 份没看过"）看着完全像功能自己坏了'
    + (k ? '' : ' —— ⛔ 先把 `_filesSeenKey` 造出来'))

  /* 🔴 **冷启动必须建水位**（`syncFilesUnread({ seed: true })` 的唯一调用点）。
     不建的话水位**永远是空的** ⇒ `_countUnread` 恒回 0 ⇒ 角标**一次都不会出现**，
     而它要等用户手动进一次「文件」屏才建 —— 可那正是**用户还不知道要去那儿**的时候。 */
  assert(/syncFilesUnread\(\{\s*seed:\s*true\s*\}\)/.test(appSrc),
    'Ⓢ11 🔴🔴 冷启动调了一次 `syncFilesUnread({ seed: true })`（建水位的**唯一**时刻）'
    + ' —— 少了它，水位永远是空的：角标一次都不出现，而屏上一切正常、'
    + '其它断言全绿（表现为"这个功能没做"）')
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
  const want = ['refreshAtts', 'doUpload', 'onPicked', 'detachAtt', 'onDragOver', 'upText']
  const miss = want.filter(n => !CHAT_FNS[n])
  assert(miss.length === 0,
    'Ⓥ0b 取到六个函数（`refreshAtts` / `doUpload` / `onPicked` / `detachAtt` / '
    + '`onDragOver` / `upText`）—— 阳性对照'
    + (miss.length ? ` —— 缺 ${miss.join('、')}` : ''))
}

/* 🔴🔴 附件条的取数源**只能是** `listAttachments`（作用域不合并的另一半）。 */
{
  /* ⚠️ 负向那半句**剥掉注释**再判（⛔ 不拿整份原文 `grep`）：注释里写出那个函数名
     不是"调用它" —— 而按原文 grep，一句**解释为什么这里绝不用它**的注释会把这条
     判成红的（本趟正是这么撞上的：那句注释的本意恰好是"别走用户级那条路"），
     于是后来的人只能删掉有用的注释来让它变绿。
     🔴 剥的只是**注释**：`CH.code` 是剥过注释的 script（`fnMap` 里 `blankRanges`），
     模板那边单独剥掉 HTML 注释。代码里真出现这个标识符照样红。 */
  const chatBare = CH.code + ' ' + chatTpl.replace(/<!--[\s\S]*?-->/g, ' ')
  assert(/await app\.listAttachments\(cid\)/.test(flat(CHAT_FNS.refreshAtts))
    && !/listMyFiles/.test(chatBare),
    'Ⓥ1 🔴🔴 附件条只打 `app.listAttachments(cid)`，且整份 `ChatView.vue`（注释除外）'
    + '**0 处** `listMyFiles` —— 它是**会话级**的（这次对话挂着什么）。'
    + '合并成"我的全部文件"的表现是：**把别的会话里传的隐私文件喂进这次对话**'
    + '（模型会把它们读进上下文），而界面上只是"文件多了几个"，看上去完全正常')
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
  let addCount = 0, addInComposer = false, addInFoot = false, composerInMsgArea = false
  let composerNode = null
  ;(function walk(nodes, chain) {
    for (const n of nodes || []) {
      if (!n || n.type !== 1) continue
      const cls = classOf(n)
      if (has(cls, 'att-add')) {
        addCount++
        if (chain.some(c => has(classOf(c), 'composer'))) addInComposer = true
        if (chain.some(c => has(classOf(c), 'composer-foot'))) addInFoot = true
      }
      if (has(cls, 'composer')) {
        composerNode = n
        if (chain.some(c => has(classOf(c), 'msg-area'))) composerInMsgArea = true
      }
      walk(n.children, chain.concat([n]))
    }
    /* ⚠️ `descriptor.template.ast` 是 **ROOT（`type: 0`）**、不是那个根元素
       （`conversationlist_struct_check.js` 那边是 `(ast.children || []).filter(…)` 取的根）。
       👉 写成 `walk([ast], [])` 会被上面那句 `type !== 1` 一句 `continue` 掉，
       于是**一个元素都遍历不到** ⇒ `addCount` 恒 0 ⇒ Ⓥ2 **恒红**（这次就是这么发现的）。 */
  })((ast && ast.type === 1) ? [ast] : ((ast && ast.children) || []), [])
  assert(addCount === 1 && addInComposer && addInFoot,
    'Ⓥ2 🔴🔴 上传按钮 `.att-add` **恰好一份、住在 `.composer-foot` 里**（实测 '
    + `份数=${addCount} / 在 .composer 里=${addInComposer} / 在 .composer-foot 里=${addInFoot}）`
    + '—— 挂进 .msg-area 就被滚动带走'
    + '（那一层是滚动容器）：用户翻到半路看不见自己刚传了什么，'
    + '而它本来就属于"这次输入"、不属于消息流（同 `JumpLatest` 那颗按钮当年的坑）'
    + '。🆕 2026-10-07：它的宿主从 `.att-bar`（**.composer-box 上方独占一行**）'
    + '换成了 `.composer-foot`（输入框**下面**那一排的左格）—— 判据跟着换宿主，'
    + '⛔ 别把它读成"随便挂在 .composer 里就行"：拆回单独一行的话，'
    + '"没附件时输入框上方一行都不占"当场失效（那正是这次搬家的全部理由）')
  assert(!composerInMsgArea,
    'Ⓥ3 🔴 `.composer` **不是** `.msg-area` 的后代 —— 反过来的话，输入框连同附件条'
    + '一起跟着消息滚走，而"回到最新"那颗按钮的定位上下文（`.msg-area`）也跟着扩大')

  /* 🔴🆕 2026-10-07：**没挂附件时，输入框上方一行都不占**（用户拍板搬家的全部理由）。
     判据 = `.composer` 的**直接子元素**里，只有输入框与页脚那排是**常驻**的，
     其余每一个都必须带 `v-if`。⛔ 别拿"模板里有没有 `v-if`"当判据（那是恒真的）——
     承重的是**谁的直接子元素**：插一行常驻说明到别处不算，插到 `.composer` 里才算，
     而后者正是这次要拿掉的那个高度。 */
  {
    const ALWAYS = ['composer-box', 'composer-foot']
    const isIf = p => p.type === 7 && p.name === 'if'
    const bare = []
    for (const ch of (composerNode && composerNode.children) || []) {
      if (ch.type !== 1) continue           // 注释 / 文本节点（type 3 / 2）不算
      const cls = classOf(ch)
      if (ALWAYS.some(w => has(cls, w))) continue
      if ((ch.props || []).some(isIf)) continue
      bare.push(cls || ch.tag)
    }
    assert(composerNode && bare.length === 0,
      'Ⓥ23 🔴🔴 `.composer` 的直接子元素里**只有输入框与页脚那排是常驻的**'
      + `（没有 \`v-if\` 的多余子元素实得：${bare.length ? bare.join(' / ') : '无'}）`
      + '—— 这一条钉的是"没挂附件时输入框上方一行都不占"：多一行常驻的工具条/说明，'
      + '输入框区就**永远**变高（`.composer` 是 `flex-shrink:0`、挂在 `.msg-area{flex:1}`'
      + '下面，而 `.chat-wrap` 是 `overflow-y:hidden` ⇒ 挤掉的全是消息区、连滚都不滚）。'
      + '⚠️ 这条是 2026-10-07 那次搬家的**账**：「+ 文件」原本独占一行挂在这里，'
      + '所以每一屏都白赔一行高（那个 `.att-bar` 名字已随搬家消失）。')
  }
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
  const iW = code.indexOf('watch(() => app.conversationId')
  const iHead = code.indexOf('() => {', iW)
  const iClear = code.indexOf('attNew.value = []', iW)
  const iRef = code.indexOf('refreshAtts()', iW)
  const iTail = code.indexOf('{ immediate: true })', iW)
  assert(iW >= 0 && iHead > iW && iClear > iHead && iRef > iClear && iTail > iRef,
    'Ⓥ5 🔴 `watch(() => app.conversationId, () => { … }, { immediate: true })` —— '
    + '`immediate` 不是风格：首屏（`onMounted` 里 `loadConversation()` 设好指针之后）'
    + '与后续每一次切换必须走**同一条路**，少了它就得在 `onMounted` 里再补一句，'
    + '而那两份实现迟早只改一份（漏掉的那条表现是"某一条入口进来附件条是空的"）。'
    + '🔴🆕 2026-10-07：切线程时**先把"刚生成"的标记作废**再重拉（`attNew.value = []` '
    + '在 `refreshAtts()` 之前）—— 那两个 id 是全局唯一的，不清的话切走再切回来那几颗 '
    + 'chip 会**重新亮起**，而用户在这中间可能已经问过好几轮了'
    + `（实得 watch@${iW} / 体@${iHead} / 作废@${iClear} / 重拉@${iRef} / immediate@${iTail}）`)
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
  assert(/:class="\{ bad: a\.status !== 'ready', new: attNew\.includes\(a\.id\) \}"/.test(chatTpl),
    'Ⓥ8 🔴 非 `ready` 的 chip 带 `bad` 类（CSS 上给红边 + 红字）—— 少了它，"这份读不出内容"'
    + '在界面上与已就绪的**肉眼不可分**，用户唯一能做的处置（重传 / 换格式）就不会发生。'
    + '🆕 2026-10-07 同一处 class 对象里另一档是 `new`（刚生成的那一份，见 Ⓥ26/Ⓩ12）—— '
    + '两档都挂在**同一条 `:class`** 上：分开写两个 `:class` 的话 Vue 会以后一个为准，'
    + '而表现是"红边/蓝边只剩一个"，两件事都看不到任何报错')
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

/* 🆕 2026-10-07：附件条**按类型分形** + **显示文件大小**
   （用户：「不同的文件类型的图标能不能用不一样的 svg」/「展示文件大小，
   目前只有文件名称及后缀」）。
   🔴 2026-10-07 晚：映射与 `attIcon` **搬去了 `src/lib/filetype.js`** ——
   「文件」屏左边那一列现在也按后缀挑字形，两处各写一份迟早只改一处。
   ⇒ 下面三条的**取值对象**从 `chatScript` 换成 `libSrc`（判据一条没松：
   映射仍在、四族仍有着落、兜底仍在），另加一条判"两个屏取自**同一份**"。 */
{
  assert(LIB_FNS.attIcon,
    'Ⓥ13a 取到 `attIcon` —— 阳性对照：取不到时下面两条会**静默跳过**')

  /* Ⓥ13 —— 🔴 图标必须**按后缀**取。写死一个字形的话，一份 PDF、一张图、一个表格
     在列表里长得**一模一样**，而"这是个什么文件"正是用户扫这一条时唯一要看的东西。 */
  assert(/v-html="attIcon\(a\.ext\)"/.test(chatTpl),
    'Ⓥ13 🔴🔴 chip 的图标按**后缀**挑（`v-html="attIcon(a.ext)"`）—— 写死一个字形'
    + '（此前挂的是 `Icons.doc`）时，PDF / 表格 / 图片在这一条上长得完全一样；'
    + '⚠️ 顺带修掉一个串义：`doc` 在本模块已经是「知识库 / 导出 / 配置屏标题」')

  /* Ⓥ14 —— 🔴 四族各有着落 + **认不出的回落到 `file`**（⛔ 不是空白）。
     白名单是封闭集合、上传端点先拒，所以"认不出"这一支今天不可达 ——
     但兜底那句正是"⛔ 不许空白"的兑现点，删掉它没有任何红灯。 */
  const attBox = flat(LIB_FNS.attIcon)
  const families = ['pdf', 'docx', 'xlsx', 'png']
  const missFam = families.filter(k => !new RegExp(`${k}:\\s*Icons\\.`).test(libSrc))
  assert(missFam.length === 0 && /\|\|\s*Icons\.file/.test(attBox),
    'Ⓥ14 🔴 pdf / docx / xlsx / 图**四族各有着落**，且认不出的后缀**回落到 `file`**'
    + ' —— 白名单只有那十几项（`md` / `txt` 就落在兜底里），'
    + '没有兜底那一句，任何一个没列进去的后缀都会让图标**整块消失**'
    + (missFam.length ? ` —— 缺 ${missFam.join('、')}` : ''))

  /* Ⓥ17 🆕 —— 🔴🔴 **一份映射，两个屏**。「文件」屏那一列（与本条同批加的）也要按
     后缀分形；两处各攥一张表的话，将来一处加了 `pptx`、另一处没跟，**同一种文件在
     两个屏上长得不一样**，而两边都看着对（`lib/format.js::sizeText` 那条的老形状）。
     ⚠️ 判据是"两边**都从 `lib/filetype.js` 取**"，⛔ 不是"两处都写了 `ATT_ICONS`"
     —— 后者在各自复制一份时**照样绿**，那正是要拦的形状。 */
  assert(/import \{ attIcon, attKind \} from '\.\.\/lib\/filetype\.js'/.test(filesScript)
    && /import \{ attIcon \} from '\.\.\/lib\/filetype\.js'/.test(chatScript)
    && /export function attIcon\(/.test(libSrc)
    && !/const ATT_ICONS = \{/.test(chatScript),
    'Ⓥ17 🔴🔴 附件 chip 与「文件」屏那**两处**都从 `lib/filetype.js` 取字形'
    + '（实测 文件屏 import=' + /from '\.\.\/lib\/filetype\.js'/.test(filesScript)
    + ' / 对话屏 import=' + /from '\.\.\/lib\/filetype\.js'/.test(chatScript)
    + ' / 对话屏还留着一份本地表=' + /const ATT_ICONS = \{/.test(chatScript) + '）'
    + ' —— 各写一份的话，同一种文件在两个屏上会长得不一样，而两边都看着对。'
    + '⚠️ 「文件」屏那一行 import 现在多带一个 `attKind`（药丸的颜色档）：判据跟着'
    + '**重指**到新的字面量，⛔ 不是放宽成 `from ' + "'…'" + '` —— 那样连"导入了什么"都看不出来')

  /* Ⓥ18 🆕 —— 🔴🔴 `attKind`（药丸的颜色档）**从 `attIcon` 现推**，⛔ 不是第二张表。
     两张表迟早只改一张（新加一个后缀、只加进其中一张），而症状是**那一份文件的药丸
     颜色不对** —— 屏上看着一切正常，谁也不会去比对两张表。
     ⚠️ 判据抠的是**函数体**：四族各一条 `if (ic === Icons.X) return 'Y'` 的**孪生**
     （左半边是字形、右半边是色族名字）＋ 认不出的回落**空串**。 */
  {
    const kb = flat(LIB_FNS.attKind || (() => ''))
    const PAIRS = [['Icons.pdf', 'pdf'], ['Icons.word', 'doc'], ['Icons.excel', 'sheet'],
                   ['Icons.image', 'image']]
    const missPair = PAIRS.filter(([ic, fam]) =>
      kb.indexOf(`if (ic === ${ic}) return '${fam}'`) < 0).map(([, f]) => f)
    assert(LIB_FNS.attKind && missPair.length === 0
      && /return ''/.test(kb) && /attIcon\(/.test(kb)
      && !/const ATT_KINDS = \{/.test(libSrc),
      'Ⓥ18 🔴🔴 药丸的颜色档 `attKind` **从 `attIcon` 现推**（`attIcon(` 必须在它的函数体里）、'
      + '四族一一对上（实得 缺=' + JSON.stringify(missPair) + '）、认不出的回落**空串**'
      + '（`return \'\'` —— 它落到 CSS 里那条中性底；画成某一族的颜色就是在一份 `md` 上'
      + '说"这是个 PDF"）—— ⛔ 别改成"再抄一张后缀→色族"的表：两张表迟早只改一张，'
      + '而症状只是那一份文件的药丸颜色不对，屏上看着一切正常。变异见 F27。')
  }

  /* Ⓥ15 —— 🔴🔴 大小那一格必须带 `v-if`。
     `size_bytes` 的 **`0` = 服务端不知道**（「不支持的文件类型」那一支刻意不读字节），
     ⛔ 渲染成「0 B」是一句**假话**（用户会以为自己的文件被读成了空的）。 */
  assert(/v-if="a\.size_bytes"[\s\S]{0,60}att-chip-s/.test(chatTpl)
    && /v-if="r\.size_bytes"[\s\S]{0,60}sizeIfKnown\(r\.size_bytes\)/.test(chatTpl),
    'Ⓥ15 🔴🔴 大小那一格（chip 与上传结果行**两处**）都带 `v-if` 判真值 —— '
    + '服务端用 `size_bytes: 0` 表示「**不知道**」（上传结果里"不支持的文件类型"'
    + '那一支在 `read()` 之前就拒了），⛔ 不是「0 字节」；'
    + '不带 `v-if` 就会把所有"不知道"渲染成「0 B」，而"不知道"与"零"是两回事')
}

/* 🆕 2026-10-07：chip 上的**下载键**与**二次确认的 `×`**，以及「导出成功」那一下提醒。
   （用户：「加一颗 ↓ 小按钮」/「二次确认」/「导出了要有个标识」） */
{
  /* Ⓥ17 —— 🔴 那颗下载键的地址参数是**当前会话指针**（`app.conversationId`）。
     ⚠️ 与「文件」屏那一列**刻意不同**：那边跨会话、按行自己的 `r.conversation_id`；
     这一条是**会话内**的，附件行里根本没有 `conversation_id` 这个字段
     （`attachments.py::_row_dict` 不含它 —— 只有用户级的 `list_for_user` 才有）。 */
  assert(/<a[^>]*class="att-chip-d"[^>]*:href="app\.attachmentUrl\(app\.conversationId,\s*a\.id\)"[\s\S]{0,80}?download/.test(chatTpl),
    'Ⓥ17 🔴🔴 chip 那颗下载键走 `app.attachmentUrl(app.conversationId, a.id)` 且带 `download` '
    + '—— ⛔ 别照抄「文件」屏那一列的 `r.conversation_id`：那一屏按行自己的会话列'
    + '（它跨会话），而**这一屏是会话内的**，附件行里根本没有 `conversation_id` 这个键'
    + '（`_row_dict` 不含它）⇒ 拼出 `…/undefined/<id>`，点下去 404，'
    + '而它长得像「文件被删了」——两边都查不出来')

  /* Ⓥ18 —— 🔴 chip 上那颗 `×` 是**一次点掉 + 卸下**（一次点掉是第一版的结论，
     **动作**才是 2026-10-07 第二版改的）。 */
  {
    const b = flat(CHAT_FNS.detachAtt)
    const iDet = b.indexOf('app.detachAttachments(')
    const iRef = b.indexOf('refreshAtts()')
    assert(iDet >= 0 && iRef > iDet && !/app\.deleteAttachment/.test(b)
      && /<button class="att-chip-x" @click="detachAtt\(a\)"/.test(chatTpl)
      && !/确认删/.test(chatTpl)
      && !/<button v-else class="att-chip-x"/.test(chatTpl),
      'Ⓥ18 🔴🔴 chip 上那颗 `×` 是**一次点掉**，而且干的是**卸下**'
      + '（`@click="detachAtt(a)"` → `app.detachAttachments(conv, [a.id])`）。'
      + '⚠️ 这一条 2026-10-07 **改过两次**，⛔ 别照着旧版改回去：'
      + '第一版钉"必须有二次确认"；第二版钉"一次点掉的**真删**"——'
      + '而用户当天报的现场正是第二版的结果：点了它文件**真的没了**，'
      + '而这一排上写着的是"收起来"。错的是**语义**，不是确认次数。'
      + '⇒ 现在两颗按钮都不删东西，真删只在「文件」那一屏（逐份 + 二次确认）。'
      + '⚠️ 没有「确认删」那一档的理由也变了：不是"一份不值得多一次点击"，'
      + '而是**它根本不删**（可逆 ⇒ 不值得任何确认）。'
      + '变异：把这颗接回 `app.deleteAttachment` ⇒ 变红（V24）。'
      + '⚠️ 但"**点完重拉**"这条纪律没变（`app.detachAttachments` 在前、'
      + '`refreshAtts()` 在后）：就地 `filter` 掉的话，"服务端其实没卸成"在这一屏上'
      + `永远看不出来 —— 刷新一下文件又全回来了（实得 卸下@${iDet} / 重拉@${iRef}）`)
  }

  /* Ⓥ19 —— 🔴 只有 `file_export` **成功**那一次才提醒，且**走 store 的
     `app.noteExported()`**、⛔ 不是就地 `app.filesUnread++`。
     ⚠️ `tool_result` 是**对象方法**（`handlers = { tool_result(evt, m) {…} }`），
     `fnMap` 只收函数声明与 `const x = fn` ⇒ 取不到它 ⇒ 这儿直接对 `chatScript`
     抠那段 `if (…) {…}`（⛔ 别 `flat(CHAT_FNS.tool_result)`：那是 `undefined`，
     整条断言会**恒红**，而红的原因跟被测代码毫无关系）。 */
  {
    const m = chatScript.match(/if\s*\(\s*p\s*&&\s*isFileTool\(p\.tool\)\s*&&\s*evt\.ok\s*\)\s*\{([^}]*)\}/)
    const body = m ? m[1] : ''
    assert(!!m && /app\.noteExported\(\)/.test(body) && /refreshAtts\(true\)/.test(body)
      && !/filesUnread/.test(body),
      'Ⓥ19 🔴🔴 提醒挂在 `if (p && isFileTool(p.tool) && evt.ok)` 上、'
      + '走的是 store 的 `app.noteExported()` —— ⛔ 别就地 `app.filesUnread++`：'
      + '就地那一下把「有没有新文件」变成**客户端自己编的数**，而导出可能**根本没落库**'
      + '（格式不认识 / 写盘失败），角标于是指向一份不存在的文件；'
      + '`noteExported()` 每次都拿 `listMyFiles()` **重算**，编不出来。'
      + "⚠️ 它同时**顺手拉一次 `refreshAtts(true)`**：这次的导出要立刻出现在输入框上方"
      + '那一条里、并**标成"刚生成"**，⛔ 不是等下次切线程才冒出来（那正是这一批要修的那件事）'
      + (m ? '' : ' —— ⛔ 没抠到那段 `if`（`p &&` 那一半也在判据里）'))
  }

  /* 🆕 2026-10-07：**人工确认那条路**（`trackExportGate`）。
     🔴🔴 `file_export` 的 `needs_approval=True` ⇒ 真实链路上它**必先停在 K1′ 等人点头**，
     而那一停就把 SSE 流断掉了（`loop.py::_stop_for_approval` 第 3 步抛 `_Paused`）；
     批准之后工具跑完的那一帧 `tool_result` **没有 reader**（`begin_after_decision`
     是服务端接着跑的）。⇒ `HANDLERS.tool_result` 里那一段在这条路径上**一次都不会跑**
     —— 用户报障「刷新一下才出现」就是这么来的。真正管用的是**轮询那条路**。 */
  {
    const g = flat(CHAT_FNS.trackExportGate)
    const iTerm = g.indexOf('isTerminal(')
    const iNote = g.indexOf('app.noteExported()')
    const iRef = g.indexOf('refreshAtts(true)')
    assert(CHAT_FNS.trackExportGate
      && flat(CHAT_FNS.applyRow).includes('trackExportGate(')
      && flat(CHAT_FNS.onTaskEnd).includes('trackExportGate(')
      && /pending_decisions[^;]*isFileTool\(/.test(g)
      && g.includes("status === 'waiting_human'")
      && iTerm >= 0 && iNote > iTerm && iRef > iTerm,
      'Ⓥ20 🔴🔴 「批准之后才落地的那份导出」由 `trackExportGate()` 收口，'
      + '且它**在 `applyRow` 与 `onTaskEnd` 两处都被调到**、'
      + '判据认的是 `pending_decisions` 里那个产出文件的工具（`isFileTool`）**并且等到 `isTerminal`**'
      + '才重算（`app.noteExported()` + `refreshAtts(true)`）—— '
      + '🔴 只认 `tool_result` 那一帧是**接不上的**（见上面那段）；'
      + '而判据若改成"离开 `waiting_human` 的那一刻"，重算发生在工具**还没跑**的时候 ⇒ '
      + '算出来是 0，表现与"这个功能没做"一模一样'
      + `（实得 终态判@${iTerm} / 重算@${iNote} / 刷附件条@${iRef}）`)
  }

  /* 🆕 2026-11-06：**产出文件的工具是一张表**，两处判据共用它。
     🔴 这一条答的是用户那一问（「对话里 `report_generate` 出报告，文件页有没有角标」）：
       · `report_generate` 与 `file_export` 落的是**同一个**附件存储
         （`agent/tools.py::_report_generate` 最后就把成品交给 `_file_export`）；
       · 而 `filesUnread` 只有一个写点 `syncFilesUnread()`，它在对话屏的唯一入口
         就是 `trackExportGate` 与 `HANDLERS.tool_result` 这两处。
     ⇒ 表里少一个名字 = 那条路的角标**永远不动**（要刷新才动），而且**不报错**。
     ⚠️ 后半段「⛔ 别再写字面量」是同一件事的另一半：两处各写一份判据，
     改一处漏一处，同样静默。 */
  {
    const tbl = (chatScript.match(/const FILE_TOOLS = \[([^\]]*)\]/) || [])[1] || ''
    assert(tbl.includes("'file_export'") && tbl.includes("'report_generate'")
      && /function isFileTool\(name\)/.test(chatScript)
      && flat(CHAT_FNS.trackExportGate).includes('isFileTool(')
      && /isFileTool\(p\.tool\)/.test(chatScript)
      && !/p\.tool === 'file_export'/.test(chatScript)
      && !/d\.tool === 'file_export'/.test(chatScript),
      'Ⓥ27 🔴🔴 产出文件的工具是一张表 `FILE_TOOLS`（`file_export` + `report_generate`）、'
      + '由 `isFileTool()` 统一判，`trackExportGate` 与 `HANDLERS.tool_result` **两处都走它**'
      + '—— `report_generate` 落的也是同一个附件存储；表里少一个名字 ⇒ 那条路的角标'
      + '要等刷新才动，而且**不报错**；判据若写字面量 ⇒ 改一处漏一处，同样静默'
      + `（实得 表=[${tbl}]）`)
  }

  /* 🆕 2026-11-06：**报告屏也会产出附件** —— 它落进创建者的「定期报告」会话，
     与对话导出**同一个**附件存储。而角标此前只在对话那条路上重算过
     （`noteExported` / `trackExportGate`）⇒ 报告屏生成的文件在「文件」里看得见、
     角标却一直是旧数。用户报障原话：「调度主页生成的文件有角标，报告页面生成的没有」。

     🔴 两个判据缺一不可：
     ① 收口函数只看 `out.ok` —— `ok=false`（导出失败 / 没能归档）时服务端**没有新行**，
        重算出来自然是旧数；就地 `filesUnread++` 会指向一份不存在的文件（同 Ⓥ19）。
     ② **三条**入口都要调：立即生成 / 自由生成真出件 / 计划立即运行。
        漏一条 = 那条路上角标永远不动，而另外两条看着都好（本仓第 24 条陷阱的形状）。 */
  {
    const helper = flat(APP_FNS.noteReportSaved)
    const callers = ['reportGenerate', 'reportFreeGenerate', 'runReportPlan']
    const missed = callers.filter(n => !flat(APP_FNS[n]).includes('noteReportSaved('))
    assert(!!helper && /out\s*&&\s*out\.ok/.test(helper)
      && helper.includes('syncFilesUnread(') && !helper.includes('filesUnread'),
      'Ⓢ12 🔴 报告产出的文件走**同一个**收口 `noteReportSaved(out)`：只在 `out.ok` 时'
      + '拿服务端列表**重算**，⛔ 不就地 `filesUnread++`（后者编得出一份不存在的文件）'
      + `（实得 取到=${!!helper}）`)
    assert(missed.length === 0,
      'Ⓢ13 🔴 三条产出文件的报告入口**都**调了 `noteReportSaved` —— '
      + '立即生成 / 自由生成真出件 / 计划立即运行；'
      + '漏一条 = 那条路上角标永远不动，而另外两条看着都好'
      + `（漏了：${JSON.stringify(missed)}）`)
  }

  /* 🔴🆕 2026-10-07：**刚生成的那一份**在条上高亮（用户拍板：「当前对话生成的文件，
     如果刚生成直到用户问了新问题前，应该文件信息边框高亮出来，让用户清楚知道在哪」）。
     ⚠️ 这条判据必须把**四处**一起抠出来判（⛔ 不是"文件里出现过 `attNew`"）：
     少算一处与漏清一处，表现都是"标记看着挺好"，而差别是**它什么时候该灭**
     —— 那正是用户这句话里唯一有信息量的那半句（"直到用户问了新问题前"）。 */
  {
    const code = flat(CH.code)
    const iDecl = code.indexOf('const attNew = ref([])')
    const iFn = code.indexOf('async function refreshAtts(markNew)')
    const b = flat(CHAT_FNS.refreshAtts)
    const iGuard = b.indexOf('if (markNew)')
    const iDiff = b.indexOf('new Set(atts.value.map')
    const iHas = b.indexOf('!before.has(a.id)')
    const iSet = b.indexOf('atts.value = d.attachments')
    const iSend = flat(CHAT_FNS.send).indexOf('attNew.value = []')
    const iWatch = code.indexOf('watch(() => app.conversationId')
    const iWatchClear = code.indexOf('attNew.value = []', iWatch)
    assert(iDecl >= 0 && iFn >= 0 && iGuard >= 0 && iDiff > iGuard && iHas > iDiff
      && iSet > iHas && iSend >= 0 && iWatchClear > iWatch,
      'Ⓥ26 🔴🔴 「刚生成的那一份」的标记：① 状态 `const attNew = ref([])`；'
      + '② `refreshAtts(markNew)` 里**先判 `markNew`**、再用**上一份列表做差集**'
      + '（`new Set(atts.value.map(…))` ⇒ `!before.has(a.id)`）算出该标哪几份、'
      + '然后才赋值 ⇒ ⛔ 别标"最后一项"（在途两份的先后不定），也⛔ 别把整张列表都标上'
      + '（那样每一次导出都会把屏上所有 chip 点亮，等于没标）；'
      + '③ **两处灭点**：发下一问（`send` 里）与切线程（watcher 里）—— '
      + '前者是用户拍板的时限（"直到用户问了新问题前"，那时文件已经不当输入了），'
      + '后者是因为 id 全局唯一、切回来会**重新亮起**'
      + '（实得 声明@' + iDecl + ' / 函数@' + iFn + ' / 门槛@' + iGuard
      + ' / 差集@' + iDiff + ' / 比对@' + iHas + ' / 赋值@' + iSet
      + ' / send清@' + iSend + ' / watch清@' + iWatchClear + '）')
  }

  /* 🔴🆕 2026-10-07：附件条改成**横向单行滚动 + 一颗「清空」**（用户报的
     「文件一直增加吗，没有清空机制吗，要一个个点不成」）。
     ⇒ 两层结构（`.att-strip` 定位层 / `.att-chips` 滚动层），而这两层的全部意义都在
     **谁包含谁**上 ⇒ 照 Ⓥ2 的做法用**模板 AST** 判（⛔ 不拿正则扫全文：
     "文件里存在这个 class" 与 "按钮的祖链里有没有它" 是两件事）。 */
  {
    const ast = chatParsed.descriptor.template.ast
    const classOf = n => {
      const a = (n.props || []).find(p => p.type === 6 && p.name === 'class')
      return a && a.value && a.value.content ? a.value.content : ''
    }
    const has = (cls, want) => new RegExp(`(^|\\s)${want}(\\s|$)`).test(cls)
    let stripCount = 0, stripInComposer = false, chipsInStrip = false
    ;(function walk(nodes, chain) {
      for (const n of nodes || []) {
        if (!n || n.type !== 1) continue
        const cls = classOf(n)
        if (has(cls, 'att-strip')) {
          stripCount++
          if (chain.some(c => has(classOf(c), 'composer'))) stripInComposer = true
        }
        if (has(cls, 'att-chips') && chain.some(c => has(classOf(c), 'att-strip'))) {
          chipsInStrip = true
        }
        walk(n.children, chain.concat([n]))
      }
    /* ⚠️ `descriptor.template.ast` 是 **ROOT（`type: 0`）**、不是根元素 —— 写成
       `walk([ast], [])` 会被 `type !== 1` 一句 `continue` 掉、**一个元素都遍历不到**，
       于是上面三个计数器恒为 0 ⇒ 这两条断言**恒红**（同 Ⓥ2 那次）。 */
    })((ast && ast.type === 1) ? [ast] : ((ast && ast.children) || []), [])
    assert(stripCount === 1 && stripInComposer && chipsInStrip,
      'Ⓥ21a 🔴🔴 `.att-strip` **恰好一份、住在 `.composer` 里、`.att-chips` 在它里面**'
      + `（实得 份数=${stripCount} / 在输入框里=${stripInComposer} / chips 在里面=${chipsInStrip}）`
      + ' —— 两层一合并，`overflow-x:auto` 就只能加在**含按钮的那一层**上 ⇒ '
      + '要放「不跟着滚」的东西（比如那颗已撤下的「全部收起」）就只能放定位层')
    /* Ⓥ21b（2026-10-07 撤下）：原来钉的是"那颗「清空 / 全部收起」必须住在定位层、
        ⛔ 不在滚动层"。用户当天把批量那颗按钮整个撤了 ⇒ 这一屏上**没有**"住在定位层"的
        元素，那条判据失去了被测物。⚠️ **不是**把它换成一条更松的：Ⓥ21a 仍然钉着
        `.att-strip` 里套 `.att-chips` 这个两层形状 —— 要往这一排加"不跟着滚"的东西，
        仍应当放定位层（理由见模板里那段注释），只是今天恰好没有这样的元素。 */
  }

  /* 🔴🆕 2026-10-07：这一排**只剩一个动作** —— chip 上那颗 `×`（= 移除展示）。
     用户当天连否两次：先是「清空」（真删），再是「全部收起 / 挂回」那一套。
     判据：模板与脚本里**都不许**再留批量入口的痕迹 —— 留了痕迹就说明有人把那条路
     加回来了，而它加回来只有两种下场：**在删东西**，或者在**说一件它不做的事**。 */
  {
    /* 🔴 判"某标识符在不在"必须**先剥注释**：本仓的注释里大量引用标识符名，
       不剥的话，一条"⛔ 别把 clearArmed 加回来"的注释本身就能让这条断言变红。 */
    const strip = x => (x || '')
      .replace(/\/\*[\s\S]*?\*\//g, '')  /* JS 块注释 */
      .replace(/<!--[\s\S]*?-->/g, '')   /* 模板注释 */
    const S = strip(chatScript)
    const T = strip(chatTpl)
    assert(!/clearArmed|attArmed|ATTS_ALL|'__all__'/.test(S)
      && !/attDetached|remountAtts|detachAllAtts/.test(S)
      && !/确认清空/.test(T) && !/清空/.test(T) && !/全部收起/.test(T)
      && !/att-clear|att-detached|att-remount/.test(T),
      'Ⓥ25 🔴🔴 附件条上**只剩 chip 那颗 `×`** 一个动作：武装态（`clearArmed` / '
      + '`attArmed` / 那个哨兵）与批量那套（`.att-clear` 那颗按钮、`attDetached` 计数、'
      + '`.att-remount` 那颗挂回）**一个都不许在**。'
      + '⚠️ 这条线当天改了三次，⛔ 别照着旧版改回去：①「清空」= 二次确认的**真删**；'
      + '②「全部收起」= 一次点掉的"卸下全部"，还带一行「已收起 N 份 · 挂回」；'
      + '③（本版）**连它也撤了** —— 用户原话：「我主要是**不要在输入框上方展示**而已」。'
      + '⇒ 要"不展示"就点那颗 `×`（一份一份），行 / 文件 / 解析产物都不动。'
      + '🔴 真删与它的武装态**还在**，在「文件」那一屏（逐份、`armed`）—— '
      + '⛔ 别把两边搞成同一个形状，它们现在是**两个动作**。'
      + '⚠️ 这也**不是**"以后不许加批量"：要加就**连一颗真按钮一起加**，那时本断言'
      + '跟着改 —— 它挡的是"路加回来了、而界面上看不出来"。'
      + '变异：把批量那颗按钮加回来 ⇒ 变红（V27）。')
  }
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

  /* 🆕 2026-10-07：**「文件」那一项身上的数字角标**（用户：「是不是左边栏的文件 tab 页，
     要有个标识。这样用户清楚知道出现在了哪里吧」）。
     🔴 判据两件都要：`t.key === 'files'` **且** `app.filesUnread`。
     · 少了前半句：那是一颗**挂在 `v-for` 里**的角标 ⇒ 侧栏**每一项**上都会顶着同一个
       数字（对话 / 任务 / 配置…），看着像"到处都有新东西"；
     · 少了后半句：数字恒为 `0` 也照样渲染 ⇒ 每一项都挂着一颗写着「0」的角标。 */
  assert(/v-if="t\.key === 'files' && app\.filesUnread"[^>]*class="nav-badge"/.test(topSrc),
    "Ⓐ3 🔴🔴 数字角标挂在**「文件」那一项自己身上**"
    + "（`v-if=\"t.key === 'files' && app.filesUnread\"` + `class=\"nav-badge\"`）"
    + '—— 它住在 `v-for="t in tabs"` 里：只写 `app.filesUnread` 的话**每一项**都会'
    + '顶着同一个数字；只写 `t.key === \'files\'` 的话每一项都挂一颗「0」')

  /* 🆕 2026-10-07 二次改（用户：「能不能用红色啊，然后在对应 svg 的右上角，
     目前是在 svg 正上方了」）—— 角标的**定位祖先**换成了图标那一层。
     🔴🔴 `absolute` 找的是**最近的定位祖先**，而 `.nav-item` **自己也是**
     `position:relative`（`::before` 那条在用）⇒ 少了这层 `nav-icon-wrap`，
     角标**不报错、不动声色地飞回旧位置**（`.nav-item` 的 `top:5px;right:8px`
     = 图标正上方），而 build 与其余断言**全绿** —— 也就是用户这一趟报的那个
     观感 bug **原地复活**。⛔ 别只判"屏上有 `nav-icon-wrap` 这个串"：
     角标必须是它的**后代**、且图标在前、角标在后（顺序是这两层关系的实际内容）。 */
  assert(/<span class="nav-icon-wrap">\s*<span v-html="t\.icon" class="nav-icon"><\/span>\s*<span v-if="t\.key === 'files' && app\.filesUnread" class="nav-badge">/
      .test(topSrc),
    'Ⓐ4 🔴🔴 角标住在 `.nav-icon-wrap`（图标在前、角标在后，同在那一层）—— '
    + '那一层是它唯一的定位锚点（`position:relative` 在 CSS 里，见 `Ⓩ7`）：'
    + '提回 `.nav-item` 的直接子元素就是**静默飞回图标正上方**，'
    + '而 build 与其余断言全绿')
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

  /* Ⓥ15b —— 大小那一格的**分隔号写在 `::before` 里**。
     🔴 为什么不是模板里那个字面量：`size_bytes` 为「不知道」时整格被 `v-if` 拿掉，
     分隔号写在模板里的话 chip 尾巴上会留一个**孤零零的「·」**（同 `ChatView` 里
     "分隔号跟着后半句一起走"那条推理）。 */
  assert(/\.att-chip-s::before\{[^}]*content\s*:\s*" · "/.test(cssCode),
    'Ⓥ15b 🔴 分隔号在 `.att-chip-s::before` 的 `content` 里（⛔ 不是模板里那个字面量）'
    + ' —— 写在模板里的话，`v-if` 不成立时会留下一个**孤零零的「·」**')

  /* 🆕 2026-10-07：附件条**横向单行滚动**（用户拍板）。三条缺一不可。 */
  const chips = ruleOf('.att-chips')
  assert(/flex-wrap\s*:\s*nowrap/.test(chips) && /overflow-x\s*:\s*auto/.test(chips)
    && /min-width\s*:\s*0/.test(chips),
    'Ⓩ10 🔴🔴 `.att-chips` 是**横向单行滚动**（`nowrap` + `overflow-x:auto` + `min-width:0`）'
    + ' —— 原来 `wrap` 时不设上限，文件越多条越高，而 `.composer` 是 `flex-shrink:0`、'
    + '挂在 `.msg-area{flex:1}` 下面 ⇒ **堆高多少消息区就矮多少**'
    + '（`.chat-wrap` 还是 `overflow-y:hidden`，连滚都不滚）。'
    + '⚠️ **`min-width:0` 不能省**：flex 子项的默认值是 `min-width:auto`，'
    + '不写它 `overflow-x:auto` **永不触发** —— 内容把那一格撑宽而不是滚动，'
    + '而表现恰恰是"看起来改了但没生效"')

  /* ⚠️ 2026-10-07：这份清单从两处缩到一处 —— chip 那颗 `.att-chip-x` 的武装态
     **整块撤下**（用户拍板"单个删除不需要武装态"）⇒ 它连同那条 CSS 一起没了。
     ⛔ 别把 `.att-chip-x` 加回来"对齐"：加了它这条就会红（那份 CSS 已经不存在）。 */
  /* 🔴🆕 2026-10-07：上一批加的那几颗按钮 / 那一行说明**整块撤下**（用户拍板：
     这一排只要"点 `×` 就不再展示"）。它们的 CSS 必须跟着消失 —— 模板里没有的类
     留在 `.agent.css` 里就是**死规则**，而它们的名字还说着"删 / 清"。
     ⚠️ 必须先剥 CSS 注释再判：上面那段"⛔ 别把这几个类加回来"的说明本身就把
     这三个类名逐字写了一遍 —— 不剥的话这条**恒红**，而红的原因是注释自己。 */
  const cssNoNote = cssCode.replace(/\/\*[\s\S]*?\*\//g, '')
  const deadAtt = ['.att-clear', '.att-detached', '.att-remount']
    .filter(x => cssNoNote.split(x).length > 1)
  assert(deadAtt.length === 0,
    'Ⓩ11 🔴🔴 附件条那几颗按钮 / 那一行说明的规则**一条都不该在**（实得还在：'
    + deadAtt.join('` / `') + '）—— 模板里已经没有这些类，留着就是死规则；'
    + '⚠️ 尤其别把 `.att-clear:hover,.att-clear.armed{…--c-danger…}` 那条加回来：'
    + '它既在说"这里能批量删 / 清"，又抢了"解析失败"那个红的独占含义。'
    + '变异见 Z13。')

  /* 🔴🆕 2026-10-07：那一档高亮的样式（用户拍板"边框高亮出来"）。 */
  const hl = ruleOf('.att-chip.new')
  assert(/border-color\s*:\s*var\(--c-accent\)/.test(hl)
    && /color-mix\(in srgb,\s*var\(--c-accent\)\s*18%/.test(hl)
    && !/--c-danger/.test(hl),
    'Ⓩ12 🔴🆕 刚生成那一份的 chip 走 `.att-chip.new{border-color:var(--c-accent); '
    + 'background:color-mix(in srgb,var(--c-accent) 18%,var(--c-surface-alt))}` —— '
    + '⛔ 别用 `--c-danger`：红在附件这一族里已经被"解析失败"独占'
    + '（`.att-chip.bad` 就在它上面一条），两件事长成一个样子**最难自查**'
    + '（用户会以为"这份读不出来"）。'
    + '⚠️ 特异性与 `.att-chip.bad` 同为 (0,2,0) ⇒ 别为"万一同时挂上"再加 `!important`：'
    + '刚导出的那份必然是 `ready`，两档不可能同时命中。'
    + '🔴 **`18%` 这个数也钉住**（⛔ 不是"随手一个 mix"）：用户 2026-10-07 问过"用粉红合适吗"'
    + '—— 结论是不换色相、**加量**，所以 10%→18% 就是那次答复的全部内容；'
    + '把它调回 10%（或更淡）时这条必须红（Z15），否则"看着改了其实还是看不见"。'
    + '（实得：'
    + (hl || '（这条规则根本没写）') + '）')
}

/* 🔴🔴 附件条里那四条 `svg` 尺寸规则**必须带 `!important`**。
   `Icons` 的 `I()` 发的是**内联** `style="width:18px;height:18px"` —— 内联**必胜**
   任何外部选择器 ⇒ 不带 `!important` 的话这三条**一次都没生效过**，图标一直按 18px
   画在一条 11px 字号的 chip 里。同一份文件里 `.proc-head .tick svg` 与 `.think-ico svg`
   已经为**同一件事**写过 `!important`（那两处的注释写着"原来那条一次都没生效过"）
   —— 本仓在这个坑上栽过两次，这是第三次的现场。 */
{
  const svgSel = ['.att-chip-i svg', '.att-row-i svg', '.att-add svg', '.att-chip-d svg']
  const bad = svgSel.filter(s => {
    const re = new RegExp(s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{([^}]*)\\}')
    const m = cssCode.match(re)
    /* 🔴 **两个维度各判一次**（⛔ 不是"看见 `!important` 就算过"）：内联样式是
       **逐条**覆盖的，只给 `height` 加 `!important` 只赢回高度，`width` 那一半
       照样吃内联的 18px ⇒ 图标画成 **18×12**（横向拉扁）。第一版就是这么写的，
       而这正是本条要拦的形状 —— 见 `agent.css` 那段注释。 */
    return !(m && /width\s*:\s*12px\s*!important/.test(m[1])
      && /height\s*:\s*12px\s*!important/.test(m[1]))
  })
  assert(bad.length === 0,
    'Ⓥ16 🔴🔴 附件条里四条 svg 尺寸规则**两个维度都带 `!important`**（'
    + '`.att-chip-i svg` / `.att-row-i svg` / `.att-add svg` / `.att-chip-d svg`）'
    + '—— `I()` 发的是**内联** '
    + '`style="width:18px;height:18px"`，内联必胜外部选择器，不带 `!important` 就是'
    + '**一次都不生效**（图标按 18px 画在 11px 的 chip 里）；'
    + '🔴 且**只加一个维度不够** —— 内联是逐条覆盖的，只给 `height` 加就画成 **18×12**'
    + '的扁图标，而这形状最难看出来（源码上"写了 `!important`"、也确实变小了）'
    + (bad.length ? ` —— 缺 ${bad.join('、')}` : ''))
}

/* 🆕 2026-10-07：「+ 文件」那颗药丸（用户拍板「药丸 + 蓝边框 + 淡蓝底」）。
   🔴 这条是**补上来的**：药丸先把 CSS 写下去、判据没跟上，于是"谁把这三个属性删了"
   会**全绿**——`Ⓥ2` 只钉 `.att-add` 这个**类名**在不在、住哪，一个字都不读它的外观。
   ⚠️ 判据取整条规则（`.att-add{…}`）——`\.att-add\{` 这个锚**天然躲开**两条邻居：
   `.att-add svg{`（`{` 前面有空格）与 `.att-add:hover:not(:disabled){`（`:` 不是 `{`）
   ⇒ 不会误读到那两条里的 `width` / `border-color`。
   ⛔ 别把判据松成"整份 CSS 里有没有 `--radius-pill`"：那个 token 全文件几十处，
   松到那份上就等于没判。 */
{
  const m = cssCode.match(/\.att-add\{([^}]*)\}/)
  const body = m ? m[1] : ''
  const want = [
    [/border-radius\s*:\s*var\(--radius-pill\)/, '药丸圆角 `--radius-pill`'],
    /* 🔴 底色要**从主色现调**（`color-mix(…var(--c-accent)…)`），⛔ 不是那块固定的
       `--c-accent-light`：它是全局 token，`extraction.css:65` 的 `.nav-item.active`
       也在用 ⇒ 拿它当这里的底色，就等于"想让这颗按钮深一点"要动**另一个 SPA** 的侧栏。
       ⚠️ 16% 这个数**刻意不判** —— 它是设计旋钮，钉住它会让"再深一档"变成红构建。 */
    [/background\s*:\s*color-mix\([^;]*var\(--c-accent\)/, '底色从主色现调（`color-mix(…var(--c-accent)…)`）'],
    [/color\s*:\s*var\(--c-accent(?:-hover)?\)/, '蓝字 `--c-accent*`']
  ]
  const miss = want.filter(w => !w[0].test(body)).map(w => w[1])
  /* 🔴 **无框**那一半要单独抠出来判：`border:none` 是"没有框"，任何别的值都是框。
     ⚠️ 正则写 `border\s*:` 而**不是** `border` —— 后者会连 `border-radius` 一起吃掉。
     ⛔ 别只看"有没有 `--c-accent` 的框"：那样一条灰框、黑框都能溜过去，而用户要的是
     "这颗键**不靠框**区分"，框是什么颜色都算破。 */
  const frames = [...body.matchAll(/border\s*:\s*([^;]*)/g)]
    .map(x => x[1].trim()).filter(v => v !== 'none')
  assert(m && miss.length === 0 && frames.length === 0,
    'Ⓥ24 🔴 「+ 文件」那颗是**药丸**：圆角 `--radius-pill` + 淡蓝底 + 蓝字三件同时在'
    + '同一条 `.att-add{…}` 里，且**不带任何边框**'
    + (miss.length ? ` —— 缺 ${miss.join('、')}` : '')
    + (frames.length ? ` —— 多了框 \`border:${frames.join('; border:')}\`（用户当天第二句'
      + '就是「不需要实线蓝框」：辨识度由底色+圆角给，加框是两件事叠着做）` : '')
    + '。⚠️ 圆角**必须走 token**（写死 `999px` 会被 `test_border_radius_必须走_token` 红）；'
    + '⚠️ 原来那条 `1px dashed var(--c-border)` 是"这里可以拖进来"的提示框语汇，'
    + '而拖拽反馈另有其人（`.composer.att-drag` 的整块 `outline`）⇒ 按钮自己不承担那个语义')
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

/* 🆕 2026-10-07：侧栏那颗数字角标的**两条静默失效**（样式层）。 */
{
  const nb = (cssCode.match(/\.nav-badge\{[^}]*\}/) || [''])[0]
  assert(/font-size\s*:\s*\d+px/.test(nb),
    'Ⓩ5 🔴🔴 `.nav-badge` 里**显式**写着一个 `font-size`（⛔ 不是继承）—— '
    + '`.sidebar.collapsed .nav-item{font-size:0}`（`:199`）是拿字号**藏 label** 的，'
    + '角标跟着继承就是**整块看不见**；而折叠态恰恰是最需要它的形态（label 已经没了，'
    + '角标是这一项上**唯一**的信号）—— 展开时好好的，一折叠就没了，'
    + '而用户多半是折叠着用侧栏的')
  assert(/position\s*:\s*absolute/.test(nb),
    'Ⓩ6 🔴 `.nav-badge` 是 `position:absolute` —— 做成 flex 子项的话它会**跟着图标居中**'
    + '（`.nav-item` 折叠时 `justify-content:center`），折叠与展开两种形态下位置**差一大截**；'
    + 'absolute 的锚点是 `.nav-icon-wrap`（见 `Ⓩ7`），⛔ 不是 `.nav-item`')
  /* 🆕 2026-10-07 二次改：`.nav-badge` 的 `absolute` 锚在**图标那一层**上。
     🔴🔴 少了这条 `position:relative`，角标会一路找到 `.nav-item`
     （它**自己也是** `position:relative`，`::before` 那条在用）⇒ **不报错、
     不动声色地飞回"图标正上方"那个旧位置**，而 build 与其余断言全绿。
     ⚠️ 这就是"观感回归"里最难自查的一类：屏上确实有一颗角标、大小颜色都对，
     只是**它站的地方不对**。 */
  const wrap = (cssCode.match(/\.nav-icon-wrap\{[^}]*\}/) || [''])[0]
  assert(/position\s*:\s*relative/.test(wrap),
    'Ⓩ7 🔴🔴 `.nav-icon-wrap` 是 `position:relative` —— 它是角标唯一的定位锚点；'
    + '去掉它，`absolute` 会找到 `.nav-item`（那也是 `position:relative`）'
    + '⇒ 角标飞回**图标正上方**，而 build 与其余断言全绿（正是用户这一趟报的形状）')
  /* 🆕 2026-10-07 二次改：底色改**红**（用户：「能不能用红色啊」）。
     取词与 `.fl-row .tk-btn.danger.armed`（`:2990`）同一套：底 `--c-danger`（块级红）。
     ⛔ 别用 `--c-danger-text`：那是给**字**调的，当底用时深色下与卡片底同色。 */
  assert(/background\s*:\s*var\(--c-danger\)/.test(nb),
    'Ⓩ8 🔴 `.nav-badge` 的底色是 `var(--c-danger)`（块级红）—— '
    + '⛔ 别回退成 `--c-accent`（那是"可以点"的蓝，与侧栏选中态同色，'
    + '角标混进选中态里就**不再是告警**）；⛔ 也别换成 `--c-danger-text`'
    + '（那是给**字**调的，当底用时深色下与卡片底同色）')
}

/* ══ ⑥ 🆕 2026-10-07 **右栏预览**（`FilesView.vue` + store）══════════════════
   用户原话：「文件点击一下，在该页面右侧 3/4 的区域显示预览效果」。
   四组判据，每组对应一个**静默**的坏形状（都能 build 全绿）：

   🔴🔴 ①**两栏**：`.fl-preview` 必须是 `.fl-split` 的**直接子元素**、与 `.fl-rows` 平级
   —— 判的是"它在谁下面"，⛔ 不是"文件里有没有这个 class"：住进 `.fl-rows`（或住进某一行）
   的话，它会被列表的 `flex-direction:column` 与那 25% 的宽度一起吃掉，**两栏塌成一栏**，
   而模板看着一点问题都没有。照 Ⓥ2/Ⓥ21a 用**模板 AST** 判。
   🔴🔴 ②**PDF 走同源内联 URL、图片走 blob**（2026-10-07 真机报障后改的形状）：
   `<iframe>` 的 `src` 必须是 `app.attachmentInlineUrl(…)`（= 下载端点 + `?inline=1`），
   ⛔ **不是** `blobUrl`、也⛔ **不是**裸的 `app.attachmentUrl(…)`。两条路各自撞一堵墙，
   而且**两堵墙都只能靠"那一片什么都不显示"看出来**：
     · 裸下载 URL 带 `Content-Disposition: attachment`（它是为**下载**定的）⇒ `<iframe>`
       拿到它**不渲染、直接触发下载**；
     · `blobUrl` 那条是真机上**实际炸掉**的那条（用户报「该内容被屏蔽了。请联系网站所有者
       以解决此问题。」）—— **blob 文档会继承创建它的那个文档的 CSP**，而本站 HTML 页的
       CSP 有 `frame-ancestors 'none'` + `object-src 'none'` ⇒ 那个 PDF 自己拒绝被嵌。
   ⇒ `inline=1`（浏览器渲不渲染）与"同源、非 text/html"（允不允许渲染）**两条必须一起**。
   ⚠️ 图片不受影响：`<img>` 归 `img-src` 管、那条明确写了 `blob:` ⇒ 照旧 `blobUrl`。
   ⚠️ PDF 那一档因此**不许**再走 `createObjectURL` / `attachmentBlob`（没有请求可 catch
   ⇒ 也就没有本屏那条失败横幅，「行在、文件不在」落到浏览器阅读器自己的错误页）。
   ⚠️ 这一屏**也不许自己 `fetch`**：同一条 URL 的第二处拼法 + 漏掉会话过期的统一处置。
   🔴 ③**如实标注**：文字那一路必须同时有"这是**重排**、不是原样"那句**和**「下载」入口 ——
   两件缺一，用户就会把重排出来的东西当成排过版的原件（本仓纪律：不发"看着像原样、
   其实不是"的东西）。
   🔴 ④**blob 要撤销**：`revokeObjectURL` + **两处**调用（切一份 / 离开这一屏）——
   一份 20MB 的附件看十遍就是十个 20MB 挂在页面里，直到整页刷新。 */
{
  const b = flat(FILES_FNS.preview || (() => ''))
  const B = flat(APP_FNS.attachmentBlob || (() => ''))
  const noNote = filesScript.replace(/\/\*[\s\S]*?\*\//g, '')

  /* ① 两栏（模板 AST） */
  {
    const ast = filesParsed.descriptor.template.ast
    const classOf = n => {
      const a = (n.props || []).find(p => p.type === 6 && p.name === 'class')
      return a && a.value && a.value.content ? a.value.content : ''
    }
    const has = (cls, want) => new RegExp(`(^|\\s)${want}(\\s|$)`).test(cls)
    let splitN = 0, pvN = 0, pvInSplit = false, pvInList = false
    ;(function walk(nodes, chain) {
      for (const n of nodes || []) {
        if (!n || n.type !== 1) continue
        const cls = classOf(n)
        if (has(cls, 'fl-split')) splitN++
        if (has(cls, 'fl-preview')) {
          pvN++
          if (chain.some(c => has(classOf(c), 'fl-split'))) pvInSplit = true
          /* ⚠️ `.fl-rows` = 左边那一列；住进去就是"两栏塌成一栏" */
          if (chain.some(c => has(classOf(c), 'fl-rows'))) pvInList = true
        }
        walk(n.children, chain.concat([n]))
      }
    /* ⚠️ `descriptor.template.ast` 是 **ROOT（`type: 0`）**、不是根元素 —— 写成
       `walk([ast], [])` 会被 `type !== 1` 一句 `continue` 掉、**一个元素都遍历不到**，
       于是上面三个计数器恒为 0 ⇒ 本条**恒红**（同 Ⓥ2 那次踩的坑）。 */
    })((ast && ast.type === 1) ? [ast] : ((ast && ast.children) || []), [])
    assert(splitN === 1 && pvN === 1 && pvInSplit && !pvInList,
      'Ⓕ14 🔴🔴 预览是 `.fl-split` 里的**另一栏**（与 `.fl-rows` 平级）'
      + `（实得 两栏层=${splitN} / 预览=${pvN} / 在 split 里=${pvInSplit} / 误住进列表里=${pvInList}）`
      + ' —— 住进 `.fl-rows` 的话它会被列表的 `flex-direction:column` 和那 25% 的宽度'
      + '一起吃掉：**两栏塌成一栏**，预览掉到列表下面（窄屏看着还挺正常），'
      + '而模板本身一点问题都没有。变异见 F18。')
  }

  /* ⑤ 🆕 2026-10-07：两栏**一起吃掉剩余高度** ⇒ 右栏预览**贴到屏幕底**。
     用户原话：「右侧预览区域能不能到屏幕底部呢，现在距离底部太多了」。
     🔴🔴 这四条是**一串**、缺一条就退回"卡片跟着文字长短走"的旧形状，而**四条都在
     文件里**（grep 得到）⇒ 只判"文件里有没有 flex"，五种坏形状全都绿：
       · `.files-view` 一列 flex —— 没有它，下面那条 `flex:1 1 auto` 无处可长；
       · `.fl-split{flex:1 1 auto;min-height:0}` —— 没有它，两栏只有内容那么高；
       · `.files-view` 的下内边距**是 14px**（用户给的数，原 32px）—— ⛔ 这一格就是
         "卡片底沿离屏幕底多远"，调回 32 就是用户这次报的"距离底部太多"；
       · `.fl-split` **不能有 `flex-wrap`**（+ 窄屏那个 `@media` 里**要有**）—— 这是最阴的一条：
         `wrap` 一开容器就成了**多行**容器，行高由**行内各项自己**决定，
         `.fl-split` 被压到剩余高度了、两栏却还是内容那么高（真机复现：706 vs 8474）⇒ 整屏照滚；
       · `.fl-split` **不能再有 `align-items:flex-start`** —— 它就是"各按自己内容
         的高度排"，回来了右栏就是一张几百像素的卡片（用户这次报的形状），
         而其余三条照样绿（那三条管的是"能不能长"，这条管的是"长不长"）；
       · `.pv-body` 的 `flex:1 1 auto;min-height:0` + **不许再有 `max-height`** ——
         少了 `min-height:0`，flex 子项的自动最小尺寸（内容高度）会把卡片顶破，
         长文档照样撑高整屏；`max-height` 回来则矮文档又留一大片空白。
     ⚠️ 换个说法：这条判的是**高度链有没有接上**（`.files-view` → `.fl-split` →
     `.fl-preview` → `.pv-body`），⛔ 不是"某条规则里出现过 `flex` 这个词"。
     变异见 F29（把 `align-items:flex-start` 加回去）/ F30（把 `max-height:64vh` 加回去）。 */
  {
    const rv = sel =>
      (cssCode.match(new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{[^}]*\\}')) || [''])[0]
    const fv = rv('.files-view'), sp = rv('.fl-split'),
          pv = rv('.fl-preview'), pb = rv('.pv-body')
    /* 🔴🔴 窄屏那个 `@media` 块（文件里**不止一个** 1080px 媒体查询 —— `.tools-view` 也有
       一个 ⇒ 必须挑**含 `.fl-split` 的那个**，⛔ 不能取第一个匹配）。 */
    const narrow = (cssCode.match(/@media \(max-width:1080px\)\{[\s\S]*?\n\}/g) || [])
      .find(b => b.includes('.fl-split')) || ''
    assert(/display\s*:\s*flex/.test(fv) && /flex-direction\s*:\s*column/.test(fv)
      && /padding\s*:\s*20px\s+24px\s+14px/.test(fv)
      && /flex\s*:\s*1\s+1\s+auto/.test(sp) && /min-height\s*:\s*0/.test(sp)
      && !/align-items\s*:\s*flex-start/.test(sp)
      && !/flex-wrap/.test(sp) && /flex-wrap\s*:\s*wrap/.test(narrow)
      && /display\s*:\s*flex/.test(pv) && /flex-direction\s*:\s*column/.test(pv)
      && /flex\s*:\s*1\s+1\s+auto/.test(pb) && /min-height\s*:\s*0/.test(pb)
      && !/max-height/.test(pb),
      'Ⓕ25 🔴🔴 高度链一路接到 `.pv-body`，右栏预览才**贴得到屏幕底**'
      + `（实得 .files-view=${JSON.stringify(fv)} / .fl-split=${JSON.stringify(sp)}`
      + ` / .fl-preview=${JSON.stringify(pv)} / .pv-body=${JSON.stringify(pb)}）—— `
      + '🔴 尤其别把 `align-items:flex-start` 加回 `.fl-split`（那是"各按自己内容的高度排"，'
      + '右栏立刻退回一张**跟着文字长短走**的卡片，短文档下面一大片空白），'
      + '也别把 `max-height:64vh` 加回 `.pv-body`（同上），'
      + '更别删 `.pv-body` 的 `min-height:0`（flex 子项的自动最小尺寸是内容高度，'
      + '少了它长文档照样把整屏顶高）。'
      + '⚠️ 顺带钉住 `.files-view` 的下内边距 `14px`（= 卡片底沿离屏幕底的距离，'
      + '用户 2026-10-07 亲自给的数：「我是让你距离 14px 差不多了」）—— '
      + '它原来是 `32px`，⛔ 别"顺手调回整档"：那是**用户看着屏幕报的数**，不是随手写的。'
      + '🔴🔴 还有一条**最容易漏**的：`.fl-split` 上**不能有 `flex-wrap`** —— 它一开，'
      + '这个 flex 容器就成了**多行**容器，**行高由行内各项自己决定**（`align-content:stretch` '
      + '只把行**撑高**、⛔ 从不把行**压矮**）⇒ `.fl-split` 确实被压到了剩余高度，'
      + '可**两栏各自还是内容那么高**，整屏照旧滚（2026-10-07 真机复现：split h=706 而两栏 h=8474）。'
      + '症状与"高度链压根没接上"一模一样 —— 用户就是这么报的（「可是现在还是整屏滚啊」），'
      + '而 grep `flex` 处处都在。`wrap` 属于窄屏，住 `@media` 里（那条也在判据里：'
      + '少了它窄屏会挤成一排，⛔ 不是"白折行"）。变异见 F29 / F30 / F31 / F32 / F33。')
  }

  /* ② PDF 走同源 inline URL、图片走 blob（⛔ 裸下载端点不许上 src；⛔ 这一屏不自己 fetch） */
  /* ⚠️ `b` 已经过 `flat()` ⇒ 这里**没有换行**可用，两段之间只剩一个空格
     （写成 `\n` 的版本会**恒不匹配** ⇒ `pdfSeg` 恒为空串 ⇒ 本条恒红）。
     恒红不是静默，但红的是装置自己 —— 见 `vue-sfc-template-ast-root` 那条同族教训。 */
  const pdfSeg = (b.match(/if \(ext === 'pdf'\)[\s\S]*?(?=if \(isImage\(r\)\))/) || [''])[0]
  assert(/<iframe v-else-if="pv === 'pdf'" class="pv-frame"[\s\S]{0,120}?:src="app\.attachmentInlineUrl\(sel\.conversation_id, sel\.id\)"/.test(filesTpl)
    && /<img v-else-if="pv === 'image'" class="pv-img" :src="blobUrl"/.test(filesTpl)
    && !/:src="app\.attachmentUrl\(/.test(filesTpl)
    && !/\bfetch\s*\(/.test(noNote)
    && pdfSeg !== '' && !/createObjectURL|attachmentBlob/.test(pdfSeg)
    && /URL\.createObjectURL\(await app\.attachmentBlob\(r\.conversation_id, r\.id\)\)/.test(b),
    'Ⓕ15 🔴🔴 PDF 的 `src` 挂 `app.attachmentInlineUrl(…)`（下载端点 + `?inline=1`，**同源**），'
    + '图片的 `src` 挂 `blobUrl` —— ⛔ 别把它改回 `blobUrl`（**真机上就是这么炸的**：'
    + 'blob 文档继承本页 CSP，而本页有 `frame-ancestors \'none\'` + `object-src \'none\'` '
    + "⇒ 那个 PDF 自己拒绝被嵌，Chrome 只给一句「该内容被屏蔽了」)；"
    + '⛔ 也别挂裸的 `app.attachmentUrl(…)`（带 `Content-Disposition: attachment` ⇒ '
    + '`<iframe>` 不渲染、直接触发下载）；⚠️ PDF 那一档**不许**再走 `createObjectURL` / '
    + '`attachmentBlob`（走了就没有"同源"这条路可走）；⚠️ 这一屏也**不许**自己 `fetch`。'
    + '变异见 F15。')

  /* ③ 如实标注（重排那句 + 下载入口） */
  assert(/v-html="renderMarkdown\(pvText, \{ breaks: true \}\)"/.test(filesTpl)
    && FILES_FNS.preview.includes('重排显示') && FILES_FNS.preview.includes('要看原样请下载')
    && /<a class="tk-btn" :href="app\.attachmentUrl\(sel\.conversation_id, sel\.id\)" download>下载<\/a>/
      .test(filesTpl),
    'Ⓕ16 🔴 文字预览那条路**必须如实说明**：顶上那句"按文件里的文字**重排**显示…'
    + '**要看原样请下载**"与预览头里的「下载」入口**两件都要在** —— '
    + '缺了那句，用户会把重排出来的东西当成排过版的原件（docx / xlsx / pptx 的'
    + '真版式在这一屏**结构上做不到**，那是另一个决定）；缺了下载入口，'
    + '想拿原件的用户找不到出路。变异见 F16。')

  /* ④ blob 要撤销（两处：切一份 / 离开这一屏） */
  assert(/URL\.revokeObjectURL\(blobUrl\.value\)/.test(flat(FILES_FNS.releaseBlob || (() => '')))
    && /^\s*(async\s+)?function\s+preview\(r\)\s*\{\s*releaseBlob\(\)/.test(b)
    && /onBeforeUnmount\(\(\) => releaseBlob\(\)\)/.test(noNote),
    'Ⓕ17 🔴🔴 blob URL **两处都必须撤销**（`releaseBlob` 开头的 `revokeObjectURL` + '
    + '`preview` 一进来就调它 + `onBeforeUnmount` 那处）—— 撤销漏一处，'
    + '每看一份文件就有一份**完整字节**（最大 20MB）留在页面里，看十份就是十份，'
    + '直到整页刷新；而界面一切正常（只是内存涨）。变异见 F17。')

  /* ⑤ store 那三个读面：路径只拼一份、且都在导出块里 */
  {
    const tail = appSrc.slice(appSrc.lastIndexOf('return {'))
    const I = flat(APP_FNS.attachmentInlineUrl || (() => ''))
    assert(/api\(attachmentUrl\(convId, attId\)/.test(B) && /_silent: true/.test(B)
      && /return attachmentUrl\(convId, attId\) \+ '\?inline=1'/.test(I)
      && !/\/api\/v1\/agent\/attachments\//.test(I)
      && /\/attachments\/' \+ encodeURIComponent\(convId\)\s*\+ '\/' \+ encodeURIComponent\(attId\)\s*\+ '\/text'/
        .test(flat(APP_FNS.loadAttachmentText || (() => '')))
      && /\battachmentBlob\b/.test(tail) && /\battachmentInlineUrl\b/.test(tail)
      && /\bloadAttachmentText\b/.test(tail),
      'Ⓕ18 🔴 store 的三个读面：`attachmentInlineUrl` 必须是 `attachmentUrl(…) + \'?inline=1\'`'
      + '（**同一个函数**加一个查询串 ⇒ 路由改了它跟着改；⛔ 不另拼一份路径）；'
      + '`attachmentBlob` 同样**复用 `attachmentUrl`**（⛔ 不另拼一份 —— 两处各拼一次，'
      + '路由一改就是"列表里点得动、预览读不到"，而那个 404 看着像"文件被删了"）；'
      + '`loadAttachmentText` 打的是 `…/{id}/text` 那条（预览读**解析产物**，与下载的'
      + '**原字节**是两条读面、两个口径）；三个名字都必须在 `return { … }` 的导出块里 '
      + '—— 漏一个，组件里是 `undefined`，点了**静默无反应**，而 build 与其余断言全绿'
      + '（同 Ⓢ7）。变异见 F19 / F20。')
  }
}

/* ══ ⑦ 🆕 2026-10-07 **左栏那一行：按类型分形 + 后缀药丸** ═══════════════════
   用户原话：「文件tab页，左侧文件列表，最好右上角加一个文件后缀的药丸标识，
   图标也需要基于文件类型给出不同的特征」。两句各对应一个**静默**的坏形状：

   🔴🔴 ①**图标写死一枚**（此前挂的正是 `Icons.doc`）⇒ 一列文件名里 PDF / 表格 /
   图片长得**完全一样**，而"这是个什么文件"正是用户扫这一列时唯一要看的东西。
   🔴🔴 ②**药丸挂错一层** ⇒ 它被 `.fl-name` 的 `nowrap` + `ellipsis` 一起截掉 ——
   文件名**越长越需要它**，恰好在最需要的时候消失；而屏上看着完全正常
   （只是那一格没有药丸），文件短的时候怎么也复现不出来。

   ⚠️ 两条都走**模板 AST** 判"它是谁的子节点"，⛔ 不用类名 grep：`fl-ext` 在
   文件里"存在"与"挂在 `.fl-top` 里"是两件事，而后者才是判据（本仓老坑：
   改一层包装，子选择器静默不匹配、build 全绿）。 */
{
  const ast = filesParsed.descriptor.template.ast
  /* ⚠️ ⑤ 块里的 `ruleOf` 是**块级** `const`、这儿取不到 ⇒ 就地照抄一份
     （`cssCode` 是模块级的，注释已被等长填空）。 */
  const ruleOf = sel =>
    (cssCode.match(new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{[^}]*\\}')) || [''])[0]
  const classOf = n => {
    const a = (n.props || []).find(p => p.type === 6 && p.name === 'class')
    return a && a.value && a.value.content ? a.value.content : ''
  }
  const has = (cls, want) => new RegExp(`(^|\\s)${want}(\\s|$)`).test(cls)
  const attrOf = (n, name, kind) => {
    const p = (n.props || []).find(x => x.type === kind && x.name === name)
    return p && p.exp ? p.exp.content : ''
  }
  let icoHtml = []
  let pill = null, pillInName = false, topKids = []
  /* 🆕 那颗「重试」的**归属**（见 Ⓕ23）：光判它在不在，等于放行"挪到横幅外变成常显"。 */
  let retry = null, retryInBanner = false
  ;(function walk(nodes, chain) {
    for (const n of nodes || []) {
      if (!n || n.type !== 1) continue
      const cls = classOf(n)
      if (has(cls, 'fl-ico')) icoHtml.push(attrOf(n, 'html', 7))
      if (has(cls, 'fl-top')) topKids = (n.children || []).filter(c => c.type === 1)
      if (has(cls, 'fl-ext')) {
        pill = n
        if (chain.some(c => has(classOf(c), 'fl-name'))) pillInName = true
      }
      if (has(cls, 'fl-retry')) {
        retry = n
        if (chain.some(c => has(classOf(c), 'chat-banner'))) retryInBanner = true
      }
      walk(n.children, chain.concat([n]))
    }
    /* ⚠️ 根是 **ROOT（`type: 0`）**，⛔ 写 `walk([ast], [])` 一个元素都遍历不到 ⇒
       下面三条**恒红**（同 ⑥ 那次踩的坑，见 [[vue-sfc-template-ast-root]]）。 */
  })((ast && ast.type === 1) ? [ast] : ((ast && ast.children) || []), [])

  assert(icoHtml.length === 1 && icoHtml[0] === 'attIcon(r.ext)'
    && /import \{ attIcon, attKind \} from '\.\.\/lib\/filetype\.js'/.test(filesScript),
    'Ⓕ19 🔴🔴 左栏那一行的图标按**后缀**挑（`v-html="attIcon(r.ext)"`，实得 '
    + JSON.stringify(icoHtml) + '）—— 写死一枚（此前是 `Icons.doc`）时，'
    + 'PDF / 表格 / 图片在这一列上长得完全一样，而"这是个什么文件"正是用户扫这一列时'
    + '唯一要看的东西；⚠️ 映射走 `lib/filetype.js`（与对话屏 chip **同一份**，见 Ⓥ17）。变异见 F21。')

  assert(pill !== null && !pillInName && attrOf(pill, 'if', 7) === 'extLabel(r)'
    && topKids.some(c => has(classOf(c), 'fl-name'))
    && topKids.some(c => has(classOf(c), 'fl-ext'))
    && /r\.ext/.test(flat(FILES_FNS.extLabel || (() => ''))),
    'Ⓕ20 🔴🔴 后缀药丸是 `.fl-name` 的**兄弟**、同住在 `.fl-top` 里（实得 药丸=' + (pill ? '有' : '无')
    + ' / 误住进 `.fl-name` 里=' + pillInName
    + ' / `.fl-top` 的直接子元素=' + JSON.stringify(topKids.map(classOf)) + '）'
    + ' —— 住进 `.fl-name` 里面就会被它的 `nowrap` + `ellipsis` **一起截掉**：'
    + '文件名越长越需要它，恰好在最需要的时候消失，而屏上看着完全正常。'
    + '⚠️ 药丸上那几个字取**服务端给的 `r.ext`**（⛔ 不从 `filename` 现切：'
    + '`filename` 是显示串，两处口径一旦不一致，药丸说的和图标挑的就不是一件事）。变异见 F22。')

  assert(/flex\s*:\s*1/.test(ruleOf('.fl-top .fl-name'))
    && /min-width\s*:\s*0/.test(ruleOf('.fl-top .fl-name'))
    && /background\s*:\s*var\(--c-surface-alt\)/.test(ruleOf('.fl-ext'))
    && !/background\s*:\s*var\(--c-surface\)/.test(ruleOf('.fl-ext'))
    && /white-space\s*:\s*nowrap/.test(ruleOf('.fl-name')),
    'Ⓕ21 🔴🔴 `.fl-top .fl-name` 必须是 `flex:1` + **`min-width:0`** —— 后者是 ellipsis '
    + '在 flex 子项上的前提（默认 `min-width:auto` 会让盒子撑到内容宽、`overflow:hidden` '
    + '没得截 ⇒ 长文件名把药丸顶出可视区，而那正是这一格最要紧的时候）；'
    + '⚠️ 药丸底色必须是 `--c-surface-alt`、⛔ 不是行自己的 `--c-surface`'
    + '（同色 ⇒ 它整块**静默消失**，本仓在 TracePanel 那四枚砖上栽过）；'
    + '⚠️ 这两句**单开一条规则**（⛔ 别并进 `.fl-name{}`：那个声明块是变异 Z3 的逐字节锚点）。变异见 F23 / F24。')

  /* Ⓕ23 🆕 —— 🔴 「重试」必须**住在失败横幅里面**。 */
  assert(retry !== null && retryInBanner && /margin-left\s*:\s*auto/.test(ruleOf('.fl-retry')),
    'Ⓕ23 🔴🔴 那颗「重试」住在**读取失败的横幅里**（实得 按钮=' + (retry ? '有' : '无')
    + ' / 住在横幅里=' + retryInBanner + '）—— 横幅只在 `state === \'error\'` 那一支出现'
    + ' ⇒ 按钮住进去才等于"出事时才出现"。⚠️ 判"文件里有没有 `fl-retry`"是**不够**的：'
    + '把它挪到横幅外面，那颗按钮就成了一颗**常显**的「重试」—— 而那正是用户要求'
    + '从顶上撤掉的那颗按钮（只是换了个名字）。'
    + '⚠️ 顺带要求 `.fl-retry` 有规则（`margin-left:auto` 把它推到横幅右端）：'
    + '一条规则都没有的话那颗按钮是**裸文字**，与横幅里其余文字读不出区别。变异见 F25。')

  /* Ⓕ24 🆕 —— 🔴 药丸按类型上色（用户：「文件类型标识符号，加点颜色样式啥的」）。
     四族各一对**主题 token**，⛔ 不写死 hex（`test_agent_css_scale.py::test_文字色只准走_token_或白`
     会直接红；写死的色深色下也不跟着变）。 */
  {
    const bindOf = (n, name) => {
      const p = (n.props || []).find(x => x.type === 7 && x.name === 'bind'
        && x.arg && x.arg.content === name)
      return p && p.exp ? p.exp.content : ''
    }
    const FAM_COLOR = {
      pdf: ['--c-danger-light', '--c-danger-text'],
      doc: ['--c-accent-light', '--c-accent'],
      sheet: ['--c-success-light', '--c-success-text'],
      image: ['--c-info-light', '--c-text-secondary'],
    }
    /* 🔴 `--c-info`(#6366f1) 压在 `--c-info-light` 上只有 **3.99:1**（深色 **3.15:1**），
       11px 小字要 4.5 ⇒ 图片那一族的字色只能用 `--c-text-secondary`（浅 5.48 / 深 4.94，
       与 `.ext-badge.stdio` 同一对，本仓实测过）。⛔ 别"顺手"换回 `--c-info`。 */
    const wrong = Object.entries(FAM_COLOR).filter(([f, [bg, fg]]) => {
      const r = ruleOf('.fl-ext.' + f)
      return !r || r.indexOf('background:var(' + bg + ')') < 0
        || r.indexOf('color:var(' + fg + ')') < 0
    }).map(([f]) => f)
    assert(pill !== null && bindOf(pill, 'class') === 'attKind(r.ext)'
      && LIB_FNS.attKind && wrong.length === 0,
      'Ⓕ24 🔴🔴 药丸的颜色档绑 `attKind(r.ext)`（实得 ' + JSON.stringify(pill ? bindOf(pill, 'class') : '')
      + '）且四族各一对主题 token（实得 不对的族=' + JSON.stringify(wrong) + '）—— '
      + '颜色与左边那枚字形**同源**（`attKind` 从 `attIcon` 现推，见 `lib/filetype.js`）'
      + '⇒ 结构上不可能说两件事；⛔ 别在这一屏另写一张颜色表。'
      + '⚠️ 认不出的后缀（`md` / `txt`）回落**空串** ⇒ 走 `.fl-ext` 那条中性底，'
      + '画成某一族的颜色就是在说"这是个 PDF"（这一半的判据在 Ⓥ18）。变异见 F26 / F28。')
  }

  /* Ⓕ26 ~ Ⓕ33 🆕 2026-10-25：Excel 网格预览
     （设计稿 `docs/agent-attachment-sheet-preview-design.md`；用户：「预览只能看到文字，
     没有格式，位置等信息」）。这一组守的**都不是**"有没有这段代码"，而是三件静默的事：
       · 分支位置 —— 挪到文本兜底**之后**，Excel 就永远显示成 `"名称 | 金额 | …"`
         那一行行拼平的文本（正是用户抱怨的样子），而代码一行不少、构建全绿；
       · 动态 import —— 改成静态，不看表格的人也要多下 300+ KB（首屏照常工作）；
       · 三档失败态 —— 并进 `error` 或 `none`，改错后缀的文件会被说成"读不到"或
         "本来就没有"，两句话都是假话。
     ⚠️ 渲染出来的样子（日期格式、转义、截断提示）只有真字节能证 ⇒
     `checks/sheetpreview_smoke_check.js`。两层各管一半，⛔ 别当成重复。 */
  const pvBody = flat(FILES_FNS.preview)
  const SHEET_LIB = 'src/lib/sheet.js'
  const SHEET_VIEW = 'src/components/SheetPreview.vue'
  const sheetLibSrc = read(SHEET_LIB)
  const sheetViewSrc = read(SHEET_VIEW)
  const sheetViewParsed = sfc.parse(sheetViewSrc, { filename: SHEET_VIEW })
  /* ⚠️ 抠掉 HTML 注释再判 —— 组件抬头那句"这一屏**0 处 `v-html`**"自己就含这四个字母，
     不抠的话 Ⓕ30 恒红（那不是被测物的错，是装置的错）。 */
  const sheetTpl = String((sheetViewParsed.descriptor.template || {}).content || '')
    .replace(/<!--[\s\S]*?-->/g, '')
  const sheetScript = String((sheetViewParsed.descriptor.scriptSetup || {}).content || '')
    + String((sheetViewParsed.descriptor.script || {}).content || '')
  const filesTplNoCmt = filesTpl.replace(/<!--[\s\S]*?-->/g, '')
  let topImports = null
  try {
    topImports = parser.parse(fnMap(filesScript).code, {
      sourceType: 'module', plugins: ['jsx'], attachComment: false,
    }).program.body.filter(n => n.type === 'ImportDeclaration').map(n => n.source.value)
  } catch (e) { topImports = null }

  assert(!!FILES_FNS.preview && pvBody.includes("ext === 'xls' || ext === 'xlsx'")
    && pvBody.includes("pv.value = 'sheet'")
    && pvBody.indexOf("ext === 'xls' || ext === 'xlsx'") < pvBody.indexOf('loadAttachmentText'),
    'Ⓕ26 🔴🔴 `preview()` 里 `xls` / `xlsx` 走**自己的分支**，且在文本兜底'
    + '（`loadAttachmentText`）**之前** —— 排到它后面就是一段永远不执行的代码，'
    + 'Excel 照样显示成服务端那份 `" | "` 拼平的文本（= 用户报的"没有格式、没有位置"），'
    + '而屏上看着完全正常。`raw: false` 那半边（日期不显示成 46320）在烟测 ③。变异见 F34。')

  assert(pvBody.includes('app.attachmentBlob(r.conversation_id, r.id)')
    && !pvBody.includes('?inline=1')
    && !/\/api\/v1\/agent\/attachments/.test(pvBody),
    'Ⓕ27 🔴 网格读的是 store 里那条**带鉴权的**取字节动作（`app.attachmentBlob`），'
    + '⛔ 不是自己拼 URL：拼 URL 就绕过了 store 的租户/会话口径，而且 '
    + '`?inline=1` 那条是**内联显示**用的（PDF/图片），拿它取回来的字节任何解析器都吃不下。'
    + '⚠️ 判据必须落在 `preview()` **函数体内**（全屏 grep `attachmentBlob` 会撞到'
    + '渲染烟测用来对照的别处）。变异见 F35。')

  const iSheetBig = filesTplNoCmt.indexOf("pv === 'sheetbig'")
  const iSheetBad = filesTplNoCmt.indexOf("pv === 'sheetbad'")
  const iSheet = filesTplNoCmt.indexOf("pv === 'sheet'")
  const iPdf = filesTplNoCmt.indexOf("pv === 'pdf'")
  const iPvMd = filesTplNoCmt.indexOf('pv-body pv-md')
  assert(iPdf >= 0 && iSheetBig > iPdf && iSheetBad > iPdf && iSheet > iPdf
    && iPvMd > iSheet && filesTplNoCmt.includes('<SheetPreview'),
    'Ⓕ28 🔴🔴 模板里三档**各自独立**（`sheetbig` / `sheetbad` / `sheet`），且都排在最后那个'
    + '文本重排的 `v-else`（`.pv-md`）**之前**（实得 三档下标='
    + JSON.stringify([iSheetBig, iSheetBad, iSheet]) + ' / pdf=' + iPdf + ' / md=' + iPvMd + '）'
    + ' —— 合并任意两档，用户就分不清"太大没解析" / "解析不了" / "本来就没有"；'
    + '排到 `v-else` 后面则三档全都**看不见**（`v-else` 吃掉了剩下的所有情况）。变异见 F36。')

  assert(topImports !== null
    && !topImports.some(s => /(^|\/)lib\/sheet(\.js)?$/.test(s))
    && /await import\('\.\.\/lib\/sheet\.js'\)/.test(pvBody)
    && topImports.some(s => s === '../components/SheetPreview.vue'),
    'Ⓕ29 🔴🔴 解析层 `lib/sheet.js` 是**动态** import（在 `preview()` 里），⛔ 不在顶层'
    + ' —— 静态 import 会把 SheetJS 拖进首屏包，**每一条** `vite build --ssr`（含渲染烟测）'
    + '也要多解析一遍这只重库；而界面看起来只是"启动慢了一点"。'
    + '展示组件 `SheetPreview.vue` 则相反：**静态** import（它很小、不 import SheetJS）。'
    + `（实得顶层 import=${JSON.stringify(topImports)}）变异见 F37。`)

  assert(!/v-html/.test(sheetTpl) && /\{\{ cell\.v \}\}/.test(sheetTpl)
    && !/from 'xlsx'/.test(sheetScript),
    'Ⓕ30 🔴🔴 `SheetPreview.vue` 的单元格一律 `{{ cell.v }}` 插值、**0 处 `v-html`**，'
    + '且组件自己⛔ 不 import SheetJS（模型由 `lib/sheet.js` 给）—— '
    + '上传的表格里写一个 `<img src=x onerror=…>` 字符串，`v-html` 会让它在本源里'
    + '**变成元素并执行**；而那一格在屏上看起来只是"没显示对"。烟测 ⑤ 用真字节复验。变异见 F38。')

  const capsOk = ['maxBytes: 10 * 1024 * 1024', 'maxRows: 200', 'maxCols: 40',
    'maxCellChars: 300', 'maxSheets: 20'].every(s => sheetLibSrc.includes(s))
  assert(capsOk && /sheetRows: caps\.maxRows \+ 1/.test(sheetLibSrc),
    'Ⓕ31 🔴 上限与设计稿 §4 逐字一致（10MB / 200 行 / 40 列 / 300 字 / 20 张），'
    + '且解析期多读**一行**（`sheetRows: caps.maxRows + 1`）—— 那一行是"还有更多"的判据：'
    + '不读它，200 行的表与 300 行的表在模型里长得一模一样，截断提示永远说不出口。'
    + '⚠️ 改上限就必须同改 §4 那段文案与 `sheet.js` 头部的说明（三处一个数）。')

  assert(['超过在页面里解析的上限（10 MB）', '不是一个 Excel 工作簿', '文件的结构读不出来']
    .every(s => sheetLibSrc.includes(s))
    && ['这份表格太大，没有在页面里解析', '这份表格在页面里解析不了', '按单元格排出来']
      .every(s => filesTpl.includes(s))
    && ['只显示了前', '这张表是空的', '另有'].every(s => sheetTpl.includes(s)),
    'Ⓕ32 🔴 九句文案**逐字**在（解析层三条失败原因 / 界面三条标题 / 组件三条说明）—— '
    + '这些字就是契约：文案被换成"解析失败"这类笼统的话，用户就不知道该重传、该下载、'
    + '还是该换一份；截断那句（`只显示了前`）静默消失则等于告诉用户"表就这么长"。'
    + '⚠️ 只断言"有 `sheetbad` 这个值"是不够的 —— 那一档可以在、里面一个字都不对。')

  assert(filesTpl.includes('Excel 表格按单元格排出来')
    && filesTpl.includes('多张表可切换'),
    'Ⓕ33 🔴 未选中文件时的那句提示写清了 Excel 会**按单元格**排出来、多张表可切换 —— '
    + '用户上一轮的抱怨正是"只能看到文字"，提示里不说，他下一次还是先下载再看。'
    + '（文案在模板里，界面改版时最容易连同这段提示一起被抄丢。）')

  /* Ⓕ34 ~ Ⓕ38 🆕 2026-10-25：Word 版式预览（`docx-preview`）。
     与 Excel 那组同形，但有一条**独有的**静默失败：`.doc` 被顺手接进来 ——
     `docx-preview` 只认 OOXML，旧二进制 .doc 会**整类**排不出来，而屏上只看到
     "这份 Word 解析不了"，没人会想到是后缀分支接错了。 */
  const DOCX_VIEW = 'src/components/DocxPreview.vue'
  const docxViewSrc = read(DOCX_VIEW)
  const docxViewParsed = sfc.parse(docxViewSrc, { filename: DOCX_VIEW })
  const docxScript = String((docxViewParsed.descriptor.scriptSetup || {}).content || '')
  const docxTpl = String((docxViewParsed.descriptor.template || {}).content || '')
    .replace(/<!--[\s\S]*?-->/g, '')
  const docxCode = fnMap(docxScript).code
  let docxTopImports = null
  try {
    docxTopImports = parser.parse(docxCode, {
      sourceType: 'module', plugins: ['jsx'], attachComment: false,
    }).program.body.filter(n => n.type === 'ImportDeclaration').map(n => n.source.value)
  } catch (e) { docxTopImports = null }

  assert(/if \(ext === 'docx'\)/.test(pvBody)
    && pvBody.indexOf("if (ext === 'docx')") < pvBody.indexOf('loadAttachmentText')
    && pvBody.includes('bytes[0] === 0x50') && pvBody.includes("pv.value = 'docx'")
    && pvBody.includes('app.attachmentBlob(r.conversation_id, r.id)')
    && !/ext === 'doc'\b/.test(pvBody),
    'Ⓕ34 🔴🔴 Word 走**自己的分支**、在文本兜底之前，且先判 ZIP 魔数再取库 —— '
    + '`docx-preview` 只认 OOXML；把 `.doc`（97-2003，服务端靠 LibreOffice 降级）也接进来，'
    + '那一整类文件会**全部**排不出来，而屏上只会说"这份 Word 解析不了"（没人会想到是分支）。'
    + '⚠️ 判据落在 `preview()` 函数体内：全屏 grep `docx` 会命中状态机注释与后缀白名单。变异见 F40 / F41。')

  const iDocBad = filesTplNoCmt.indexOf("pv === 'docbad'")
  const iDocx = filesTplNoCmt.indexOf("pv === 'docx'")
  assert(iDocBad > 0 && iDocx > 0 && iDocBad !== iDocx && iDocx < iPvMd
    && iDocBad < iPvMd && filesTplNoCmt.includes('<DocxPreview'),
    'Ⓕ35 🔴🔴 模板里 `docx` 与 `docbad` **两档各自独立**，且都排在文本重排的 `v-else`'
    + '（`.pv-md`）**之前**（实得 docx=' + iDocx + ' / docbad=' + iDocBad
    + ' / md=' + iPvMd + '）—— '
    + '把 `docbad` 并进 `error` 会说"读不到文件"（字节明明取到了）；排到 `v-else` 后面'
    + '则两档全都看不见。变异见 F44。')

  assert(docxTopImports !== null
    && !docxTopImports.some(s => s === 'docx-preview')
    && /await import\('docx-preview'\)/.test(flat(docxScript))
    && /useBase64URL:\s*true/.test(docxScript)
    && /\balive\b/.test(docxScript)
    && /onBeforeUnmount/.test(docxScript)
    && /innerHTML = ''/.test(docxScript),
    'Ⓕ36 🔴🔴 `DocxPreview` 里三件**缺一件就静默**的事：① `docx-preview` 必须是'
    + '**动态** import（静态 ⇒ 每个进这一屏的人都多下 51 kB，而且 SSR 构建也会拖它）；'
    + '② `useBase64URL: true`（用 blob URL 的话，切一次文件就漏一批 —— 这一屏没有任何地方'
    + '能撤销它们）；③ 卸载时清空容器 + `alive` 闸（`renderAsync` 是异步的：切文件途中'
    + '回来的渲染会写进**已经断开的容器**，或者把上一份画进这一份的框里）。'
    + `（实得顶层 import=${JSON.stringify(docxTopImports)}）变异见 F42 / F43。`)

  assert(filesTplNoCmt.includes('这份 Word 排不出原样')
    && (FILES_FNS.preview || '').includes('文件的内容不是一个 Word 文档')
    && (FILES_FNS.preview || '').includes('按 Word 里的版式排出来')
    && (FILES_FNS.onDocxError || '').includes('这份 Word 在页面里解析不了'),
    'Ⓕ37 🔴 四句文案逐字在（两档失败标题 / 坏后缀的原因 / 正常版的说明）—— '
    + '文案是契约：说成笼统的"解析失败"，用户就分不清该重传、该改后缀、还是该下载。')

  assert(filesTpl.includes('Word（.docx）按版式排出来'),
    'Ⓕ38 🔴 未选中文件时那句提示写清了 Word 会**按版式**排出来 —— '
    + '与 Excel 那条同一个理由：提示里不说，用户下一次还是先下载再看。')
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
     + '      <!-- 🆕 2026-10-07：顶上那颗「刷新」撤下之后，**这里是唯一的重试出口**。\n'
     + '           🔴 ⛔ 别当装饰删掉：没有它，读失败之后用户能做的只剩"切走再切回来"，\n'
     + '           而上面那句「请稍后重试」就成了一句**没有出口**的话 —— 界面看着照样完整。 -->\n'
     + '      <button class="tk-btn fl-retry" @click="load()">重试</button>\n'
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
     + '    <div v-else-if="state === \'error\'" class="chat-banner err" style="margin:0;">\n'
     + '      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>\n'
     + '      <div><b>读取失败</b><br>{{ err }}</div>\n'
     + '      <!-- 🆕 2026-10-07：顶上那颗「刷新」撤下之后，**这里是唯一的重试出口**。\n'
     + '           🔴 ⛔ 别当装饰删掉：没有它，读失败之后用户能做的只剩"切走再切回来"，\n'
     + '           而上面那句「请稍后重试」就成了一句**没有出口**的话 —— 界面看着照样完整。 -->\n'
     + '      <button class="tk-btn fl-retry" @click="load()">重试</button>\n'
     + '    </div>\n'
     + '']],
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
   [['    <div v-if="(note || err) && state !== \'error\'" class="tk-bar">',
     '    <input type="file" multiple hidden>\n'
     + '    <div v-if="(note || err) && state !== \'error\'" class="tk-bar">']],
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
   [['           detachAttachments, attachmentUrl, attachmentInlineUrl, attachmentBlob,',
     '           attachmentUrl, attachmentInlineUrl, attachmentBlob,']],
   'Ⓢ7 🔴'],

  ['S9 🔴🔴 `detachAttachments` 把"不带 ids 才是全部"那个哨兵写成 `ids || []`'
   + '（服务端把 `[]` 读成"一份都不卸" ⇒ 调用点**静默什么都不做**）',
   'src/stores/app.js',
   [['body: ids == null ? {} : { ids }', 'body: { ids: ids || [] }']],
   'Ⓢ9 🔴🔴'],

  ['V1 🔴🔴 附件条改打「我的全部文件」（把别的会话的隐私文件喂进这次对话）',
   'src/views/ChatView.vue',
   [['    const d = await app.listAttachments(cid)', '    const d = await app.listMyFiles()']],
   'Ⓥ1 🔴🔴'],

  ['V2 🔴 消息区里又挂一份上传按钮（那一层是滚动容器，翻到半路就看不见了）',
   'src/views/ChatView.vue',
   [['        <button v-show="showJump" class="jump-latest" @click="jumpToLatest" title="回到最新">',
     '        <button class="att-add"></button>\n'
     + '        <button v-show="showJump" class="jump-latest" @click="jumpToLatest" title="回到最新">']],
   'Ⓥ2 🔴🔴'],

  ['V20 🔴🔴 往 `.composer` 里插一行**常驻**工具条（没挂附件时，输入框上方也白占一行 —— '
   + '用户 2026-10-07 正是为这件事才让「+ 文件」搬家的）',
   'src/views/ChatView.vue',
   [['        <div class="composer-box">',
     '        <div class="att-hint-row">把文件拖到这里上传</div>\n'
     + '        <div class="composer-box">']],
   'Ⓥ23 🔴🔴'],

  ['V3 🔴🔴 迟到的响应不丢弃（B 的对话里显示着 A 的文件，且看起来完全正常）',
   'src/views/ChatView.vue',
   [['    if (app.conversationId !== cid) return   /* 🔴 迟到的响应，见上面第三条 */\n', '']],
   'Ⓥ4 🔴🔴'],

  ['V4 🔴 `watch` 去掉 `immediate`（首屏那条入口进来附件条是空的）',
   'src/views/ChatView.vue',
   [['  refreshAtts()\n}, { immediate: true })',
     '  refreshAtts()\n})']],
   'Ⓥ5 🔴'],
  ['V28 🔴🆕 「批准之后才落地的那一份」**不再标"刚生成"**（轮询那条路上把 `true` 丢了）'
   + ' —— 而它正是真实链路上唯一会跑到的那条',
   'src/views/ChatView.vue',
   [['       ⚠️ 这条路径才是 `file_export` 在真实链路上**唯一**的到达方式（见函数头那段）。 */\n    refreshAtts(true)',
     '       ⚠️ 这条路径才是 `file_export` 在真实链路上**唯一**的到达方式（见函数头那段）。 */\n    refreshAtts()']],
   'Ⓥ20 🔴🔴'],
  ['V29 🔴🆕 标记**不再做差集**（整张列表都标上）—— 每一次导出都会把屏上所有 chip 点亮，'
   + '等于没标',
   'src/views/ChatView.vue',
   [['      attNew.value = (d.attachments || []).filter(a => !before.has(a.id)).map(a => a.id)',
     '      attNew.value = (d.attachments || []).map(a => a.id)']],
   'Ⓥ26 🔴🔴'],
  ['V30 🔴🆕 用户**问了新问题**而标记不灭（`send` 里那一句没了）—— 于是它一直亮到切线程为止，'
   + '"刚生成"变成"这一轮对话里生成过"',
   'src/views/ChatView.vue',
   [['  attNew.value = []\n\n  messages.value.push({ role: \'user\', text: q })',
     '  messages.value.push({ role: \'user\', text: q })']],
   'Ⓥ26 🔴🔴'],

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
   [['.files-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 14px;\n',
     '.files-view{flex:1;padding:20px 24px 14px;\n']],
   'Ⓩ1 🔴'],

  ['Z3 🔴 长文件名不截断（两颗按钮被挤出可视区）',
   '../src/octoever/static/css/agent.css',
   [['.fl-name{font-size:13px;color:var(--c-text);white-space:nowrap;overflow:hidden;\n'
     + '  text-overflow:ellipsis;margin-bottom:2px}',
     '.fl-name{font-size:13px;color:var(--c-text);margin-bottom:2px}']],
   'Ⓩ2 🔴'],

  ['V10 🔴🔴 chip 的图标写死一枚（PDF / 表格 / 图片在这一条上长得完全一样）',
   'src/views/ChatView.vue',
   [['<span class="att-chip-i" v-html="attIcon(a.ext)"></span>',
     '<span class="att-chip-i" v-html="Icons.doc"></span>']],
   'Ⓥ13 🔴🔴'],

  /* 🆕 2026-10-07 晚：映射搬去了 `src/lib/filetype.js` ⇒ 这条的**目标文件**跟着搬
     （判据一条没松：兜底仍然是 `file`，只是现在只在那一处）。 */
  ['V11 🔴 认不出的后缀回落到 `doc` 而不是 `file`（那是个串义：`doc` 在本模块已经是「知识库」）',
   'src/lib/filetype.js',
   [["  return ATT_ICONS[String(ext || '').toLowerCase()] || Icons.file",
     "  return ATT_ICONS[String(ext || '').toLowerCase()] || Icons.doc"]],
   'Ⓥ14 🔴'],

  ['V12 🔴🔴 大小那一格不带 `v-if`（把服务端的「不知道」渲染成「0 B」）',
   'src/views/ChatView.vue',
   [['<span v-if="a.size_bytes" class="att-chip-s">',
     '<span class="att-chip-s">']],
   'Ⓥ15 🔴🔴'],

  ['V13 🔴 分隔号搬回模板字面量（大小那格消失时尾巴上留一个孤零零的「·」）',
   '../src/octoever/static/css/agent.css',
   [['.att-chip-s::before{content:" · "}', '.att-chip-s::before{content:""}']],
   'Ⓥ15b 🔴'],

  ['Z4 🔴🔴 只给 `height` 加 `!important`（内联的 `width:18px` 照样赢 ⇒ 图标画成 18×12）',
   '../src/octoever/static/css/agent.css',
   [['.att-chip-i svg{width:12px!important;height:12px!important}',
     '.att-chip-i svg{width:12px;height:12px!important}']],
   'Ⓥ16 🔴🔴'],

  ['F9 🔴🔴 「新」名单在**推走水位之后**才算（名单恒为空 ⇒ 点进去一份都没标出来）',
   'src/views/FilesView.vue',
   [["      newIds.value = app.newFileIds(rows.value)\n"
     + "      app.markFilesSeen(rows.value)",
     "      app.markFilesSeen(rows.value)\n"
     + "      newIds.value = app.newFileIds(rows.value)"]],
   'Ⓕ12 🔴🔴'],

  ['S6 🔴 漏导出 `noteExported`（组件里是 undefined ⇒ 模型导出之后角标永远不冒）',
   'src/stores/app.js',
   [['filesUnread, syncFilesUnread, markFilesSeen, newFileIds, noteExported,',
     'filesUnread, syncFilesUnread, markFilesSeen, newFileIds,']],
   'Ⓢ9 🔴'],

  ['S7 🔴🔴 水位键里**不带用户名**（换个人登录读到的是别人的水位）',
   'src/stores/app.js',
   [["    return `agent.filesSeen.${tenantId.value || '?'}.${username.value || '?'}`",
     "    return `agent.filesSeen.${tenantId.value || '?'}.anon`"]],
   'Ⓢ10 🔴🔴'],

  ['S8 🔴🔴 冷启动不建水位（角标一次都不出现 ⇒ 这个功能看着像没做）',
   'src/stores/app.js',
   /* 🔄 2026-11-07：`bootstrap` 里这一步并进了 `Promise.all`（与 `loadTools` 并发）
      ⇒ 锚点跟着改成整行；语义不变：把 `seed` 摘掉 = 冷启动不建水位。 */
   [['    await Promise.all([syncFilesUnread({ seed: true }), loadTools()])',
     '    await Promise.all([syncFilesUnread(), loadTools()])']],
   'Ⓢ11 🔴🔴'],

  ['V14 🔴🔴 chip 那颗下载键拿行上的 `a.conversation_id`（附件行根本没这个键 ⇒ 404）',
   'src/views/ChatView.vue',
   [[':href="app.attachmentUrl(app.conversationId, a.id)"',
     ':href="app.attachmentUrl(a.conversation_id, a.id)"']],
   'Ⓥ17 🔴🔴'],

  ['V15 🔴🔴 chip 的 `×` 改回**二次确认**（用户 2026-10-07 明确说：单个删除不要武装态，'
   + '只有清空才要）',
   'src/views/ChatView.vue',
   [['              <button class="att-chip-x" @click="detachAtt(a)"\n'
     + '                      title="不再在这次对话里展示（文件不删、解析产物也不删，可在「文件」里下载）">×</button>',
     '              <button v-if="xArmed === a.id" class="att-chip-x armed" @click="detachAtt(a)"\n'
     + '                      title="再点一次">确认收起</button>\n'
     + '              <button v-else class="att-chip-x" @click="xArmed = a.id">×</button>']],
   'Ⓥ18 🔴🔴'],

  ['V16 🔴🔴 提醒不判工具名（且丢了 `p &&` 那半句：任何工具成功都去重算一遍）',
   'src/views/ChatView.vue',
   [["    if (p && isFileTool(p.tool) && evt.ok) {\n      app.noteExported()",
     "    if (p) {\n      app.noteExported()"]],
   'Ⓥ19 🔴🔴'],

  ['V31 🔴🔴 表里漏掉 `report_generate`（一轮里只调它时，角标永远不刷新、也不报错）',
   'src/views/ChatView.vue',
   [["const FILE_TOOLS = ['file_export', 'report_generate']",
     "const FILE_TOOLS = ['file_export']"]],
   'Ⓥ27 🔴🔴'],

  ['V32 🔴🔴 `trackExportGate` 退回字面量判据（两处判据各写一份，改一处漏一处）',
   'src/views/ChatView.vue',
   [["(row.pending_decisions || []).some(d => d && isFileTool(d.tool))",
     "(row.pending_decisions || []).some(d => d && d.tool === 'file_export')"]],
   'Ⓥ27 🔴🔴'],

  ['A3 🔴🔴 角标不判是哪一项（侧栏**每一项**都顶着同一个数字）',
   'src/App.vue',
   [['<span v-if="t.key === \'files\' && app.filesUnread" class="nav-badge">',
     '<span v-if="app.filesUnread" class="nav-badge">']],
   'Ⓐ3 🔴🔴'],

  ['Z5 🔴🔴 角标不写 `font-size`（折叠态继承 `font-size:0` ⇒ 整块看不见）',
   '../src/octoever/static/css/agent.css',
   [['  border-radius:var(--radius-sm);background:var(--c-danger);color:var(--c-on-accent);\n'
     + '  font-size:11px;font-weight:600;line-height:1;display:inline-flex;align-items:center;\n'
     + '  justify-content:center;font-variant-numeric:tabular-nums',
     '  border-radius:var(--radius-sm);background:var(--c-danger);color:var(--c-on-accent);\n'
     + '  font-weight:600;line-height:1;display:inline-flex;align-items:center;\n'
     + '  justify-content:center;font-variant-numeric:tabular-nums']],
   'Ⓩ5 🔴🔴'],

  ['Z6 🔴 角标改成 `position:relative`（折叠/展开两种形态下位置差一大截）',
   '../src/octoever/static/css/agent.css',
   [['.nav-badge{position:absolute;top:-7px;right:-8px;min-width:16px;height:16px;padding:0 4px;',
     '.nav-badge{position:relative;top:-7px;right:-8px;min-width:16px;height:16px;padding:0 4px;']],
   'Ⓩ6 🔴'],

  ['Z7 🔴🔴 新加的那颗下载键只给 `height` 加 `!important`（内联 `width:18px` 照样赢）',
   '../src/octoever/static/css/agent.css',
   [['.att-chip-d svg{width:12px!important;height:12px!important}',
     '.att-chip-d svg{width:12px;height:12px!important}']],
   'Ⓥ16 🔴🔴'],

  ['V21 🔴 「+ 文件」那颗药丸的圆角退回方块（`--radius-pill` → `--radius-xs`）'
   + '—— 用户点名要的"药丸"当场没了，而模板一个字节没变、`Ⓥ2` 照样绿',
   '../src/octoever/static/css/agent.css',
   [['  border:none;border-radius:var(--radius-pill);\n'
     + '  background:color-mix(in srgb,var(--c-accent) 16%,var(--c-surface));cursor:pointer;\n',
     '  border:none;border-radius:var(--radius-xs);\n'
     + '  background:color-mix(in srgb,var(--c-accent) 16%,var(--c-surface));cursor:pointer;\n']],
   'Ⓥ24 🔴'],

  ['V23 🔴 底色退回那块固定的淡色 token（`--c-accent-light`）—— 用户当天第三句'
   + '「蓝色底…目前过于淡了」说的就是这一块；而它是全局 token，改它等于改另一个 SPA',
   '../src/octoever/static/css/agent.css',
   [['  background:color-mix(in srgb,var(--c-accent) 16%,var(--c-surface));cursor:pointer;\n',
     '  background:var(--c-accent-light);cursor:pointer;\n']],
   'Ⓥ24 🔴'],

  ['V22 🔴 给那颗药丸补一条实线蓝框（用户当天明确说过「不需要实线蓝框」）'
   + '—— `border:none` 换成 `1px solid var(--c-accent)`，看起来"更像一颗按钮"，'
   + '而判据只认三件外观的话它是绿的',
   '../src/octoever/static/css/agent.css',
   [['  border:none;border-radius:var(--radius-pill);\n',
     '  border:1px solid var(--c-accent);border-radius:var(--radius-pill);\n']],
   'Ⓥ24 🔴'],

  ['V17 🔴🔴 「批准之后才落地的导出」改在**离开 `waiting_human` 那一刻**重算'
   + '（工具还没跑 ⇒ 重算到 0 ⇒ 与"没做这个功能"表现一致）',
   'src/views/ChatView.vue',
   [["  if (exportPending.has(row.id) && isTerminal(row.status)) {",
     "  if (exportPending.has(row.id) && row.status !== 'waiting_human') {"]],
   'Ⓥ20 🔴🔴'],

  ['A4 🔴🔴 角标那一层去掉 `nav-icon-wrap` 的类名（角标于是飞回**图标正上方**那个旧位置）',
   'src/App.vue',
   [['<span class="nav-icon-wrap">', '<span>']],
   'Ⓐ4 🔴🔴'],

  ['Z8 🔴🔴 `.nav-icon-wrap` 改成 `position:static`（角标的 `absolute` 于是找到 `.nav-item`）',
   '../src/octoever/static/css/agent.css',
   [['.nav-icon-wrap{position:relative;display:inline-flex;flex-shrink:0}',
     '.nav-icon-wrap{position:static;display:inline-flex;flex-shrink:0}']],
   'Ⓩ7 🔴🔴'],

  ['Z9 🔴 角标底色回退成 `--c-accent`（混进侧栏选中态的蓝里，不再像告警）',
   '../src/octoever/static/css/agent.css',
   [['  border-radius:var(--radius-sm);background:var(--c-danger);color:var(--c-on-accent);\n'
     + '  font-size:11px;font-weight:600;line-height:1;display:inline-flex',
     '  border-radius:var(--radius-sm);background:var(--c-accent);color:var(--c-on-accent);\n'
     + '  font-size:11px;font-weight:600;line-height:1;display:inline-flex']],
   'Ⓩ8 🔴'],

  ['A5 🔴🔴 附件条外层不再叫 `.att-strip`（两层塌成一层：滚动层与按钮同居）',
   'src/views/ChatView.vue',
   [['        <div v-if="atts.length" class="att-strip">',
     '        <div v-if="atts.length" class="att-outer">']],
   'Ⓥ21a 🔴🔴'],



  ['Z10 🔴🔴 `.att-chips` 去掉 `min-width:0`（`overflow-x:auto` 于是永不触发：内容撑宽而非滚动）',
   '../src/octoever/static/css/agent.css',
   [['.att-chips{flex:1;min-width:0;display:flex;flex-wrap:nowrap;gap:var(--space-2);',
     '.att-chips{flex:1;display:flex;flex-wrap:nowrap;gap:var(--space-2);']],
   'Ⓩ10 🔴🔴'],

  ['F14 🔴 「文件」屏把卸下的行标成**失败色**（用户会去"修"一个没坏的东西）',
   'src/views/FilesView.vue',
   [['            <div v-if="r.detached_at" class="fl-detached">',
     '            <div v-if="r.detached_at" class="fl-bad">']],
   'Ⓕ13 🔴🔴'],

  ['V27 🔴🔴 附件条那颗**批量按钮**又加回来（模板里冒出 `.att-clear` = 一条看着能批量删/清的路）',
   'src/views/ChatView.vue',
   [['          </div>\n        </div>\n        <!-- 🔴 只装**没落库**的那两种结果',
     '          </div>\n          <button class="att-clear" @click="detachAllAtts" title="全部收起">全部收起</button>\n'
     + '        </div>\n        <!-- 🔴 只装**没落库**的那两种结果']],
   'Ⓥ25 🔴🔴'],

  ['Z13 🔴🔴 附件条那条**死规则**又加回来（模板里已经没有这个类，CSS 里留着 ⇒ 下一个人照着读以为能批量动手）',
   '../src/octoever/static/css/agent.css',
   [['.att-chip-x:hover{opacity:1}\n/* 🔴🆕 2026-10-07：这一颗的',
     '.att-chip-x:hover{opacity:1}\n.att-clear{border:1px solid var(--c-border)}\n'
     + '/* 🔴🆕 2026-10-07：这一颗的']],
   'Ⓩ11 🔴🔴'],

  ['Z14 🔴🆕 那一档高亮的样式**没了**（`--c-accent` 被拿掉）—— 表现是用户报的那件事原样'
   + '回来：导出跑完了，界面上一片安静，没有哪一份看着"是刚出来的"',
   '../src/octoever/static/css/agent.css',
   [['--c-accent) 18%,var(--c-surface-alt))}\n',
     '--c-surface-alt))}\n']],
   'Ⓩ12 🔴🆕'],
  ['Z15 🔴🆕 底色 mix 从 **18% 退回 10%**（"加量"那个决定被撤销）—— 蓝还是那条蓝，'
   + '差别只在**够不够看得见**：用户 2026-10-07 选的就是这一档',
   '../src/octoever/static/css/agent.css',
   [['var(--c-accent) 18%,var(--c-surface-alt))}',
     'var(--c-accent) 10%,var(--c-surface-alt))}']],
   'Ⓩ12 🔴🆕'],

  ['V24 🔴🔴 chip 那颗 `×` 接回**真删**（用户 2026-10-07 报的现场：点完文件真没了）',
   'src/views/ChatView.vue',
   [['    await app.detachAttachments(app.conversationId, [a.id])',
     '    await app.deleteAttachment(app.conversationId, a.id)']],
   'Ⓥ18 🔴🔴'],

  /* ── 🆕 2026-10-07 第 ⑥ 组：右栏预览（`FilesView.vue` + store）────────────── */
  ['F15 🔴🔴 PDF 预览的 `src` 挂回 **blob**（**这正是 2026-10-07 真机上炸掉的那个形状**：'
   + 'blob 文档继承本页 CSP，而本页有 `frame-ancestors \'none\'` + `object-src \'none\'` '
   + '⇒ 那个 PDF 自己拒绝被嵌，Chrome 只给一句「该内容被屏蔽了」—— 而代码看着全对、断言全绿）',
   'src/views/FilesView.vue',
   [['                  :src="app.attachmentInlineUrl(sel.conversation_id, sel.id)"></iframe>',
     '                  :src="blobUrl"></iframe>']],
   'Ⓕ15 🔴🔴'],

  ['F16 🔴 文字预览**不再说明"这是重排"**（用户会把重排出来的东西当成排过版的原件）'
   + '—— 那句如实标注整条拿掉，界面照样渲染得好好的',
   'src/views/FilesView.vue',
   [["    pvNote.value = d.truncated\n"
     + "      ? `内容太长，只显示了前 ${pvText.value.length} 字（共 ${d.chars} 字）—— 完整内容请下载原件。`\n"
     + "      : '按文件里的文字重排显示 —— 标题 / 列表 / 表格与原文件对得上，字体与页边距不会一样。要看原样请下载。'",
     "    pvNote.value = ''"]],
   'Ⓕ16 🔴'],

  ['F17 🔴🔴 切一份文件时**不撤销上一个 blob**（每看一份就留一份完整字节在页面里，'
   + '看十份就是十份，直到整页刷新 —— 而界面一切正常，只是内存涨）',
   'src/views/FilesView.vue',
   [['async function preview(r) {\n  releaseBlob()', 'async function preview(r) {']],
   'Ⓕ17 🔴🔴'],

  ['F18 🔴🔴 预览那一栏搬进左边的列表里（`.fl-rows` 是 `flex-direction:column` + 25% 宽 ⇒ '
   + '**两栏塌成一栏**，预览掉到列表下面；窄屏看着还挺正常，而模板本身一点问题都没有）',
   'src/views/FilesView.vue',
   [['      <div class="fl-preview">', '      <div class="fl-pane">']],
   'Ⓕ14 🔴🔴'],

  ['F19 🔴 store 的 `attachmentBlob` 自己另拼一份路径（两处各拼一次 ⇒ 路由一改就是'
   + '"列表里点得动、预览读不到"，而那个 404 看着像"文件被删了"）',
   'src/stores/app.js',
   [["    const r = await api(attachmentUrl(convId, attId), { _silent: true })",
     "    const r = await api('/api/v1/agent/attachments/' + convId + '/' + attId, { _silent: true })"]],
   'Ⓕ18 🔴'],

  ['F20 🔴🔴 `attachmentInlineUrl` 自己另拼一份路径（两处各拼一次 ⇒ 路由一改就是'
   + '"列表里点得动、PDF 预览读不到"，而那个 404 看着像"文件被删了"）'
   + '—— 而且它拼出来的是**裸下载 URL**：连 `?inline=1` 也一并丢了',
   'src/stores/app.js',
   [["    return attachmentUrl(convId, attId) + '?inline=1'",
     "    return '/api/v1/agent/attachments/' + convId + '/' + attId"]],
   'Ⓕ18 🔴'],

  ['F21 🔴🔴 左栏那一行的图标写死一枚（PDF / 表格 / 图片在一列里长得完全一样 ⇒ '
   + '一屏文件名里认不出哪份是 PDF），而且挂的是 `Icons.doc`（本模块的「知识库」）',
   'src/views/FilesView.vue',
   [['<span class="fl-ico" v-html="attIcon(r.ext)"></span>',
     '<span class="fl-ico" v-html="Icons.doc"></span>']],
   'Ⓕ19 🔴'],

  ['F22 🔴🔴 后缀药丸塞进 `.fl-name` **里面**（它的 `nowrap` + `ellipsis` 会把药丸'
   + '跟着一起截掉 —— 文件名越长越需要它，恰好在最需要的时候消失；'
   + '而文件短的时候怎么也复现不出来）',
   'src/views/FilesView.vue',
   [['<div class="fl-name" :title="r.filename"><span v-if="newIds.includes(r.id)" class="fl-new">新</span>{{ r.filename }}</div>',
     '<div class="fl-name" :title="r.filename"><span v-if="newIds.includes(r.id)" class="fl-new">新</span>{{ r.filename }}<span v-if="extLabel(r)" class="fl-ext">{{ extLabel(r) }}</span></div>']],
   'Ⓕ20 🔴'],

  ['F23 🔴🔴 `.fl-top .fl-name` 去掉 `min-width:0`（flex 子项默认 `min-width:auto` ⇒ '
   + '盒子撑到内容宽、`overflow:hidden` 没得截 ⇒ 长文件名把药丸顶出可视区）',
   '../src/octoever/static/css/agent.css',
   [['.fl-top .fl-name{flex:1;min-width:0}', '.fl-top .fl-name{flex:1}']],
   'Ⓕ21 🔴'],

  ['F24 🔴🔴 后缀药丸的底取行自己的 `--c-surface`（同色 ⇒ 药丸整块**静默消失**，'
   + '而 build / 其余断言全绿；同 TracePanel 那四枚砖的坑型）',
   '../src/octoever/static/css/agent.css',
   [['.fl-ext{flex-shrink:0;padding:0 5px;border-radius:var(--radius-xs);\n'
     + '  background:var(--c-surface-alt);color:var(--c-text-muted);',
     '.fl-ext{flex-shrink:0;padding:0 5px;border-radius:var(--radius-xs);\n'
     + '  background:var(--c-surface);color:var(--c-text-muted);']],
   'Ⓕ21 🔴'],

  ['F25 🔴🔴 那颗「重试」**搬到顶栏**（= 把用户要求撤掉的「刷新」原样搬回来，'
   + '只换了个名字：横幅外的那颗按钮**常显**）',
   'src/views/FilesView.vue',
   [['      <button class="tk-btn fl-retry" @click="load()">重试</button>\n', ''],
    ['    <div v-if="(note || err) && state !== \'error\'" class="tk-bar">',
     '    <div class="tk-bar">\n'
     + '      <button class="tk-btn fl-retry" @click="load()">重试</button>']],
   'Ⓕ23 🔴🔴'],

  ['F26 🔴🔴 药丸的颜色档不再绑 `attKind(r.ext)`（改绑后缀本身 ⇒ 类名成了 `PDF`，'
   + '四族那四条 CSS 一条都匹配不上 ⇒ 全屏药丸退回中性灰，"按类型分色"静默消失）',
   'src/views/FilesView.vue',
   [['<span v-if="extLabel(r)" class="fl-ext" :class="attKind(r.ext)">{{ extLabel(r) }}</span>',
     '<span v-if="extLabel(r)" class="fl-ext" :class="r.ext">{{ extLabel(r) }}</span>']],
   'Ⓕ24 🔴🔴'],

  ['F27 🔴🔴 `attKind` 的兜底不再是**空串**（认不出的后缀也挑一族颜色 ⇒ 一份 `md` 上'
   + '写着"这是个表格"；而屏上看着只是"多了个颜色"）',
   'src/lib/filetype.js',
   [["  if (ic === Icons.image) return 'image'\n  return ''",
     "  if (ic === Icons.image) return 'image'\n  return 'sheet'"]],
   'Ⓥ18 🔴🔴'],

  ['F28 🔴🔴 图片那一族的字色改用 `--c-info` 本身（压在 `--c-info-light` 上实测 **3.99:1**、'
   + '深色 **3.15:1** —— 11px 小字要 4.5，不达标）',
   '../src/octoever/static/css/agent.css',
   [['.fl-ext.image{background:var(--c-info-light);color:var(--c-text-secondary)}',
     '.fl-ext.image{background:var(--c-info-light);color:var(--c-info)}']],
   'Ⓕ24 🔴🔴'],

  ['F29 🔴🔴 `.fl-split` 加回 `align-items:flex-start`（= 用户报的那张形状：两栏各按'
   + '**自己内容**的高度排 ⇒ 右栏退回"跟着文字长短走"的卡片，短文档下面一大片空白）',
   '../src/octoever/static/css/agent.css',
   [['.fl-split{display:flex;gap:var(--space-4);flex:1 1 auto;min-height:0}',
     '.fl-split{display:flex;gap:var(--space-4);flex:1 1 auto;min-height:0;align-items:flex-start}']],
   'Ⓕ25 🔴🔴'],

  ['F30 🔴🔴 `.pv-body` 的 `max-height:64vh` 回来（框和内容区又各算各的 ⇒ 矮文档留着'
   + '一大片空白；而 `flex:1 1 auto` 还在，所以"文件里搜 `flex`"那一类判据照样绿）',
   '../src/octoever/static/css/agent.css',
   [['.pv-body{flex:1 1 auto;min-height:0;overflow:auto;margin-top:10px;font-size:12px;',
     '.pv-body{flex:1 1 auto;min-height:0;max-height:64vh;overflow:auto;margin-top:10px;font-size:12px;']],
   'Ⓕ25 🔴🔴'],

  ['F31 🔴🔴 `.files-view` 的下内边距调回 `32px`（= 用户报的「距离底部太多」那个数；'
   + '顺带说明这是**唯一**能调"卡片底沿离屏幕底多远"的地方）',
   '../src/octoever/static/css/agent.css',
   [['.files-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 14px;',
     '.files-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 32px;']],
   'Ⓕ25 🔴🔴'],

  ['F32 🔴🔴 `.fl-split` 加回 `flex-wrap:wrap`（最阴的一条：容器变成**多行** ⇒ 行高由'
   + '行内各项自己决定 ⇒ `.fl-split` 被压到剩余高度了、**两栏却还是内容那么高**）—— '
   + '整屏照旧滚，而"高度链"那几条判据**全绿**（真机复现：split h=706 / 两栏 h=8474）',
   '../src/octoever/static/css/agent.css',
   [['.fl-split{display:flex;gap:var(--space-4);flex:1 1 auto;min-height:0}',
     '.fl-split{display:flex;flex-wrap:wrap;gap:var(--space-4);flex:1 1 auto;min-height:0}']],
   'Ⓕ25 🔴🔴'],

  ['F33 🔴🔴 窄屏那个 `@media` 里的 `flex-wrap:wrap` 删掉（窄屏两栏被挤成**并排**、'
   + '各 100% basis ⇒ 挤成两条缝，而宽屏一切正常）',
   '../src/octoever/static/css/agent.css',
   [['@media (max-width:1080px){\n  .fl-split{flex-wrap:wrap}\n',
     '@media (max-width:1080px){\n']],
   'Ⓕ25 🔴🔴'],

  /* ── 🆕 2026-10-25 Excel 网格预览（Ⓕ26 ~ Ⓕ33）────────────────────────── */

  ['F34 🔴🔴 Excel 分支被摘掉（xlsx 掉回服务端那份 `" | "` 拼平的文本 —— '
   + '正是用户报的"没有格式、没有位置"，而构建全绿）',
   'src/views/FilesView.vue',
   [["  if (ext === 'xls' || ext === 'xlsx') {\n", "  if (false) {\n"]],
   'Ⓕ26 🔴🔴'],

  ['F35 🔴 自己拼 URL 取字节（绕过 store 的租户口径，且拿的是 `?inline=1` 的内联字节）',
   'src/views/FilesView.vue',
   [['      const blob = await app.attachmentBlob(r.conversation_id, r.id)\n'
     + '      const bytes = new Uint8Array(await blob.arrayBuffer())\n'
     + "      const mod = await import('../lib/sheet.js')\n",
     '      const blob = await fetch(app.attachmentInlineUrl(r.conversation_id, r.id)'
     + " + '?inline=1').then(x => x.blob())\n"
     + '      const bytes = new Uint8Array(await blob.arrayBuffer())\n'
     + "      const mod = await import('../lib/sheet.js')\n"]],
   'Ⓕ27 🔴'],

  ['F36 🔴🔴 `sheetbad` 并进 `error`（"解析不了"被说成"读不到"，两者要用户做的事不同）',
   'src/views/FilesView.vue',
   [['          <div v-else-if="pv === \'sheetbad\'" class="chat-banner err" style="margin:0;">\n',
     '          <div v-else-if="pv === \'error\'" class="chat-banner err" style="margin:0;">\n']],
   'Ⓕ28 🔴🔴'],

  ['F37 🔴🔴 解析层改成**静态** import（不看表格的人也要多下 300+ KB，每次 SSR 构建都拖它）',
   'src/views/FilesView.vue',
   [["import SheetPreview from '../components/SheetPreview.vue'\n",
     "import SheetPreview from '../components/SheetPreview.vue'\n"
     + "import { parseSheetBuffer } from '../lib/sheet.js'\n"],
    ["      const mod = await import('../lib/sheet.js')\n",
     '      const mod = { parseSheetBuffer }\n']],
   'Ⓕ29 🔴🔴'],

  ['F38 🔴🔴 单元格改用 `v-html`（上传表格里的标签在本源里变成元素并执行）',
   'src/components/SheetPreview.vue',
   [['                :title="cell.title || null">{{ cell.v }}</td>',
     '                :title="cell.title || null" v-html="cell.v"></td>']],
   'Ⓕ30 🔴🔴'],

  ['F39 🔴 截断提示的文案被删（`v-if` 还在、提示框还占位，但不再说"共 N 行" ⇒ '
   + '用户以为表就这么长）',
   'src/components/SheetPreview.vue',
   [['      只显示了前 {{ cur.rows.length }} 行 / {{ cur.cols.length }} 列\n'
     + '      （共 {{ cur.rowsTotal }} 行 / {{ cur.colsTotal }} 列）—— 其余请下载原件。',
     '      其余请下载原件。']],
   'Ⓕ32 🔴'],

  /* ── 🆕 2026-10-25 Word 版式预览（Ⓕ34 ~ Ⓕ38）──────────────────────────── */

  ['F40 🔴🔴 Word 分支被摘掉（.docx 掉回服务端那份纯文字，标题/列表/表格的层级全丢）',
   'src/views/FilesView.vue',
   [["  if (ext === 'docx') {\n", "  if (false) {\n"]],
   'Ⓕ34 🔴🔴'],

  ['F41 🔴🔴 顺手把 `.doc` 也接进版式分支（`docx-preview` 只认 OOXML ⇒ '
   + '97-2003 那一整类文件全部排不出来）',
   'src/views/FilesView.vue',
   [["  if (ext === 'docx') {\n", "  if (ext === 'docx' || ext === 'doc') {\n"]],
   'Ⓕ34 🔴🔴'],

  ['F42 🔴🔴 `docx-preview` 改成静态 import（不看 Word 的人也要多下 51 kB，SSR 构建也拖它）',
   'src/components/DocxPreview.vue',
   [["import { onBeforeUnmount, onMounted, ref } from 'vue'\n",
     "import { onBeforeUnmount, onMounted, ref } from 'vue'\n"
     + "import * as docxPreview from 'docx-preview'\n"],
    ["    const mod = await import('docx-preview')\n", '    const mod = docxPreview\n']],
   'Ⓕ36 🔴🔴'],

  ['F43 🔴🔴 内嵌图片退回 blob URL（切一次文件漏一批，而这一屏没有地方撤销它们）',
   'src/components/DocxPreview.vue',
   [['      useBase64URL: true,\n', '      useBase64URL: false,\n']],
   'Ⓕ36 🔴🔴'],

  ['S12 🔴🔴 自由生成真出件漏了 `noteReportSaved`（那一条路上角标永远不动，'
   + '而立即生成与计划试跑两条看着都好 —— 本仓第 24 条陷阱的形状）',
   'src/stores/app.js',
   [["    noteReportSaved(out)   // 同 `reportGenerate`：产物是附件 ⇒ 角标要重算\n", '']],
   'Ⓢ13'],

  ['S13 🔴🔴 收口函数就地 `filesUnread.value++`（角标变成客户端自己编的数，'
   + '指向一份可能根本没落库的文件）',
   'src/stores/app.js',
   [["    if (out && out.ok) void syncFilesUnread()",
     "    if (out && out.ok) filesUnread.value++"]],
   'Ⓢ12'],

  ['F44 🔴🔴 `docbad` 并进 `error`（"排不出原样"被说成"读不到文件"，字节明明取到了）',
   'src/views/FilesView.vue',
   [['          <div v-else-if="pv === \'docbad\'" class="chat-banner err" style="margin:0;">\n',
     '          <div v-else-if="pv === \'error\'" class="chat-banner err" style="margin:0;">\n']],
   'Ⓕ35 🔴🔴'],

]
