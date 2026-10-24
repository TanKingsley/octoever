/* 历史对话浮层（2026-10-05）：列表 / 切换 / 改名 / 删除。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = 源码/AST 核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 它守的几件**静默**的事（每一条都"看着完全正常"）
 *
 * 🔴🔴 **`switchConversation` 必须先取后换。** 先换指针再取轮次，取失败时界面是
 *   A 的内容、下次提问却写进 B —— 比"没切成功"糟得多，而且**一个字都不报**。
 * 🔴 **改 `conversationId` 只能走 store 里的 `_setThread` 一个入口。** 切换与
 *   「删掉的是当前那条」都要动它，两处各写一份 ⇒ 迟早只改一份。
 * 🔴 **`listConversations` 不许写进 store 的 ref。** 「列表不进 store 常驻」是
 *   `stores/app.js` 里那条既有规矩（"易失副本更容易漂"）。
 * 🔴 **`<ConversationList>` 上⛔ 不许有 `v-if`。** 组件内部靠 `watch(props.open)`
 *   取数；父级 `v-if` 会让它**卸载重建** ⇒ 每次打开都是全新实例、`open` 从 `false`
 *   变成 `true` 的那次变化**不再发生** ⇒ **列表永远不取**，浮层永远显示"读取中…"。
 * 🔴 **`metaOf` 里的轮次数必须是服务端给的 `r.turns`**，⛔ 不是前端数轮次数组。
 *   服务端那个是 SQL `COUNT`，前端数的话有 200 条上限 ⇒ 长线程**算少**，
 *   而"算少"正好把"轮次跳号"这个事实藏起来。
 * 🔴 **`pick` / `delDisabled` 里的 `sending` 两个门形状不同**：切换是"在跑就全禁"，
 *   删除是"**只有当前那条**在跑才禁"（删别的线程不该被牵连）。
 * 🔴 **删掉当前那条要 `emit('pick', '')`** ⇒ 让 `ChatView` 把 `messages` 一起清。
 *   只清指针不清消息 = 屏幕上留着一条**已经删掉**的对话，再提问却被懒建进新线程。
 * 🔴 **点浮层外面关掉靠 document 监听 ⇒ 触发按钮上的 `@click.stop` 是承重的**：
 *   少了它，点开的那一下会冒泡到 document，浮层**开了立刻又被关掉**（看着像"点了没反应"）。
 *
 * ## ⚠️ 本文件**没有**渲染烟测（如实登记，⛔ 别当成已覆盖）
 *
 * 本仓在「方案」那批吃过一次白屏（`agentconfig_render_smoke_check.js` 的抬头详述）：
 * 静态检查断的是"源码里有没有这一段"，而白屏时那一段**全都在**。
 * 这份**目前只有静态断言** —— 组件的数据来自它自己的 `fetch`（`watch(open)` 里），
 * 不是 store 里灌一份载荷，SSR 下 `renderToString` 不等那个 `await`
 * ⇒ 照抄 `agentconfig` 的烟测**只能渲染出"读取中…"**，等于把事故现场摆成一个
 * 不会出事的场景（比没有更糟：它会让人以为这一层已经验过）。
 * ⇒ 要做就得换一种装置（例如给组件留一个可注入的取数接缝）。**本批不做，已登记。**
 * ✅ 好在有一条**真执行**的：`lib/reltime.js` 是纯 ESM、不碰 vue，本文件直接 `import()` 它
 * 跑真值（那几段不是"源码里有没有"，是**行为**）。
 *
 * ⚠️ 判据是**真文件**（⛔ 无 argv 覆盖开关）。
 */
const fs = require('fs')
const path = require('path')
const { pathToFileURL } = require('url')
const sfc = require(path.join(__dirname, '../node_modules/@vue/compiler-sfc'))
const parser = require(path.join(__dirname, '../node_modules/@babel/parser'))

const ROOT = path.join(__dirname, '..')
const APP = 'src/stores/app.js'
const CHAT = 'src/views/ChatView.vue'
const COMP = 'src/components/ConversationList.vue'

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

/** 抠出所有 `function <name>(…) {…}` 的源码切片（已剥注释），返回 name → 切片。
 *  ⚠️ 必须**递归全树**：`stores/app.js` 的那些动作住在 `defineStore(…, () => {…})` 里，
 *  而 SFC 那边被 `compileScript` 塞进 `export default { setup() {…} }` ⇒ 只扫
 *  `program.body` 一个都取不到，而取不到的后果是**整段断言静默跳过**（剩下的全绿）。
 *  ⇒ 取完必须有一条存在性断言（下面 S0）。 */
function fnMap(src) {
  const ast = parser.parse(src, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const code = blankRanges(src, ast.comments)
  const out = {}
  ;(function scan(n) {
    if (!n || typeof n !== 'object') return
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name) {
      out[n.id.name] = code.slice(n.start, n.end)
    }
    /* `const x = () => {…}` / `const x = async () => {…}` 也要收 ——
       `onPickConversation` 是 `async function`、但将来有人改成箭头函数就会静默失联。 */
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
  return out
}

/* ══ ① store 侧（`stores/app.js`）═══════════════════════════════════════════ */
const appSrc = read(APP)
const APP_FNS = fnMap(appSrc)

const WANT = ['_setThread', 'listConversations', 'switchConversation',
              'renameConversation', 'removeConversation']
const appMissing = WANT.filter(n => !APP_FNS[n])
// ⚠️ 阳性对照：取不到时下面整段会**静默跳过**（本仓栽过的那种"全绿的空洞"）。
assert(appMissing.length === 0,
  'Ⓢ0 取到五个 store 动作（`_setThread` / `listConversations` / `switchConversation` / '
  + '`renameConversation` / `removeConversation`）—— 阳性对照：取不到时下面整段静默跳过'
  + (appMissing.length ? ` —— 缺 ${appMissing.join('、')}` : ''))

/* 🔴 改 `conversationId` 只有 `_setThread` 一个入口。
   ⚠️ `loadConversation` / `newConversation` 是**既有的**两处直写（本批没动它们），
   所以判据收在这三个**新**动作上，⛔ 不是"全文只许出现一次"（那会把既有代码判红）。 */
/* ⚠️ `(?:[^=]|$)` 收尾是**必须的**：只写 `=` 会被 `===` 的第**三**个 `=` 接住
   （回溯到那儿时后面正好不是 `=`）⇒ **读**被当成**写**，而这条断言是"不许写" ⇒ 直接假红。
   `\+?` 收 `+=`。（注释已在 `fnMap` 里等长填空 ⇒ 不会拿注释里那串字面量误报。） */
const WRITE_PTR = /conversationId\.value\s*\+?=(?:[^=]|$)/
const writesPtr = n => WRITE_PTR.test(flat(APP_FNS[n]))
assert(WRITE_PTR.test(flat(APP_FNS._setThread)),
  'Ⓢ1 `_setThread` 就是那个**唯一入口**（里面确实写了 `conversationId.value = …`）')
assert(!writesPtr('switchConversation') && !writesPtr('removeConversation'),
  'Ⓢ2 🔴 `switchConversation` 与 `removeConversation` **都不直写** `conversationId` —— '
  + '一律走 `_setThread`（两份实现迟早只改一份；「切换」与「删当前」是同一条纪律）')

/* 🔴🔴 先取后换：API 调用必须出现在指针赋值**之前**。 */
{
  const b = flat(APP_FNS.switchConversation)
  const iApi = b.indexOf('await api(')
  const iSet = b.indexOf('_setThread(')
  assert(iApi >= 0 && iSet >= 0 && iApi < iSet,
    'Ⓢ3 🔴🔴 `switchConversation` **先取后换**（`await api(…)` 出现在 `_setThread(` 之前）—— '
    + '反过来写：取失败时屏幕上还是 A 的内容、下次提问却写进 B，'
    + '比"没切成功"糟得多，而且**一个字都不报**（实得 api@' + iApi + ' / 指针@' + iSet + '）')
}

/* 🔴 删当前那条**不许顺手建一条新的**：`create()` 立刻建行、列表恰好要筛掉零轮次行 ⇒ 白建。 */
assert(/removeConversation/.test(appSrc)
  && !/newConversation\(/.test(flat(APP_FNS.removeConversation)),
  'Ⓢ4 🔴 `removeConversation` **不调 `newConversation()`** —— 那会留下一行零轮次的新线程'
  + '（服务端 `create()` 立刻建行，而列表恰好把它筛掉）⇒ 白建一堆"新对话"垃圾行')

/* 🔴 列表**不进 store 常驻**：`listConversations` 只**返回**数组，不写任何 ref。 */
assert(!/\.value\s*=/.test(flat(APP_FNS.listConversations)),
  'Ⓢ5 🔴 `listConversations` **只返回、不落 ref** —— 「列表进 store 常驻」是 '
  + '`stores/app.js` 里那条既有规矩明令禁止的（"易失副本更容易漂"）；'
  + '落地了它，浮层一关列表还在，下次打开看到的是陈旧的一份')

/* 🔴 漏导出 ⇒ 组件里拿到 `undefined` ⇒ **点击静默无反应**，而 build 全绿。 */
{
  const tail = appSrc.slice(appSrc.lastIndexOf('return {'))
  const notExported = WANT.filter(n => n !== '_setThread' && !new RegExp(`\\b${n}\\b`).test(tail))
  assert(notExported.length === 0,
    'Ⓢ6 🔴 四个动作**都在** `return { … }` 的导出块里（漏一个 ⇒ 组件里是 `undefined` ⇒ '
    + '点击静默无反应，而 build 与其余断言全绿）'
    + (notExported.length ? ` —— 没导出：${notExported.join('、')}` : ''))
}

/* ══ ② 组件侧（`components/ConversationList.vue`）═════════════════════════ */
const compSrc = read(COMP)
const compParsed = sfc.parse(compSrc, { filename: COMP })
assert(compParsed.errors.length === 0,
  'Ⓒ0 SFC 解析无错' + (compParsed.errors.length ? ' —— ' + compParsed.errors[0].message : ''))
const compDesc = compParsed.descriptor
const compTpl = compDesc.template.content
const COMP_FNS = fnMap(sfc.compileScript(compDesc, { id: 'c' }).content)

const compWanted = ['metaOf', 'pick', 'delDisabled', 'commitRename', 'commitDelete',
  'fetchList', 'onTrash', 'isArmed', 'startEdit']
const compMissing = compWanted.filter(n => !COMP_FNS[n])
assert(compMissing.length === 0,
  'Ⓒ0b 取到组件里九个函数（`metaOf` / `pick` / `delDisabled` / `commitRename` / '
  + '`commitDelete` / `fetchList` / `onTrash` / `isArmed` / `startEdit`）—— 阳性对照'
  + (compMissing.length ? ` —— 缺 ${compMissing.join('、')}` : ''))

/* 浮层根：`v-if="open"` + 类名 + `@click.stop`。
   ⚠️ 用**模板 AST**取，⛔ 不拿正则扫全文：`@click.stop` 在别处也有，
   而"在根节点上"才是承重的那件事（本仓吃过 `class` 挂错一层 ⇒ 子选择器静默不匹配的亏）。 */
{
  const ast = compParsed.descriptor.template.ast
  const rootEls = (ast.children || []).filter(n => n.type === 1)
  assert(rootEls.length === 1,
    'Ⓒ1 浮层只有**一个**根元素' + (rootEls.length ? `（实得 ${rootEls.length}）` : ''))
  const root = rootEls[0] || { props: [] }
  /* ⚠️ 两个 **不同类型**：`v-if` 是**指令**（`type: 7`），而 `class="conv-pop"` 是
     **静态属性**（`type: 6`，值在 `p.value.content`）。都按 `type: 7` 找 ⇒ 类名恒取不到，
     于是"根元素是 `.conv-pop`"这条**永远红**（这回是假红；反过来写就成假绿了）。 */
  const isDir = p => p.type === 7
  const dir = name => (root.props || []).find(p => isDir(p) && p.name === name)
  const staticAttr = name => (root.props || []).find(p => p.type === 6 && p.name === name)
  const hasVIf = !!dir('if')
  const cls = staticAttr('class')
  assert(hasVIf && cls && cls.value && cls.value.content === 'conv-pop',
    'Ⓒ2 根元素是 `.conv-pop` 且挂着 `v-if="open"`'
    + `（实得类名 ${cls && cls.value ? cls.value.content : '—'}、v-if ${hasVIf}）`)
  /* 🔴🔴 「点浮层外面关掉」走 document 监听 ⇒ 根上这个 `.stop` 是**承重**的：
     少了它，浮层内部的任何一次点击都会冒泡到 document ⇒ **浮层自己关掉**
     （症状："点行内输入框 → 浮层没了"，而 build 与全部结构检查全绿）。
     ⚠️ `@click.stop` 的指令名是 **`on`**、事件名在 **`arg`**、`.stop` 在 `modifiers` ——
     写成 `name === 'click'` 会永远取不到（同上一处：假红）。 */
  const onClick = dir('on')
  const hasStop = !!onClick && onClick.arg && onClick.arg.content === 'click'
    && (onClick.modifiers || []).some(m => m.content === 'stop')
  assert(hasStop,
    'Ⓒ3 🔴🔴 浮层根上有 `@click.stop` —— 少了它，浮层里**任何一次点击**都会冒泡到 '
    + 'document 的"点外面关掉"监听上 ⇒ 浮层自己关掉（表现是"点一下就没了"），'
    + '而 build 与所有结构检查全绿')
}
assert(/'\.\.\/lib\/reltime\.js'/.test(compSrc),
  'Ⓒ4 🔴 相对时间走 `lib/reltime.js`（⛔ 不在组件里再写一份）—— 本仓 `lib/` 就是放这类'
  + '纯函数的地方（`duration.js` / `statfmt.js` / `usage.js`）')

/* 🔴 轮次数取服务端那个数（SQL COUNT），⛔ 不是前端数数组。 */
{
  const b = flat(COMP_FNS.metaOf)
  assert(/r\.turns/.test(b) && !/\.length/.test(b),
    'Ⓒ5 🔴🔴 `metaOf` 的轮次数取 **`r.turns`**（服务端 SQL `COUNT`）且**不出现 `.length`** —— '
    + '前端数轮次数组的话有 `MAX_RESTORE_TURNS`（200）上限 ⇒ 长线程**算少**，'
    + '而"算少"正好把"轮次跳号"这个事实藏起来（那正是列表要提示的东西）')
}

/* 🔴🔴 打开时现取 / 关闭即弃 —— 且**必须 `immediate: true`**。 */
{
  const script = sfc.compileScript(compDesc, { id: 'c' }).content
  assert(/watch\(\s*\(\)\s*=>\s*props\.open/.test(script),
    'Ⓒ6 有一个盯着 `props.open` 的 `watch`')
  /* 🔴 `immediate: true` 不是风格：组件是**常挂**的（`<ConversationList :open=…>`），
     但**父级若哪天加上 `v-if` 或组件在 `open=true` 的状态下被挂载**，
     没有 `immediate` 就**永远不会跑取数** ⇒ 浮层永远停在"读取中…"。 */
  assert(/immediate:\s*true/.test(flat(script)),
    'Ⓒ7 🔴 `watch` 带 `immediate: true` —— 少了它，「带着 `open=true` 被挂载」'
    + '（父级 `v-if` / 组件重挂）这条路上**永远不取数**，浮层停在"读取中…"')
  assert(/convs\.value\s*=\s*\[\]/.test(flat(script)),
    'Ⓒ8 🔴 关闭时把 `convs` 清空（**关闭即弃**）—— 留着它 = 列表进了组件常驻，'
    + '下次打开先看到一份陈旧的，再被新的一份盖掉（闪一下旧数据）')
}

/* 🔴 改名：先 `trim()` 判空 ⇒ 与服务端那道 400 是**同一条不变式**；
   成功后**重取列表**，⛔ 不本地改数组（排序真相在服务端）。 */
{
  const b = flat(COMP_FNS.commitRename)
  assert(/\.trim\(\)/.test(b) && /if\s*\(!title\)/.test(b),
    'Ⓒ9 🔴🔴 `commitRename` 先 `trim()` 再判空 —— 空标题存进去的话，下一轮提问会被 '
    + '`append_turn` 的 `if not conv.title or conv.title == "新对话"` 当成"还没起过名"'
    + '**直接覆盖** ⇒ 用户看到「我改的名字自己变回去了」，而且**不报错**')
  assert(/fetchList\(\)/.test(b),
    'Ⓒ10 🔴 改名成功后**重取列表**（`fetchList()`），⛔ 不本地改那一行 —— '
    + '服务端**不 bump `updated_at`**（排序真相在服务端），本地改会和它打架')
}

/* 🔴 删除当前那条要 `emit('pick', '')`。 */
{
  const b = flat(COMP_FNS.commitDelete)
  assert(/wasCurrent/.test(b) && /emit\(\s*'pick'\s*,\s*''\s*\)/.test(b),
    "Ⓒ11 🔴🔴 删掉的若是**当前那条**，要 `emit('pick', '')` 让 `ChatView` 把 `messages` "
    + '一起清 —— 只清指针不清消息 = 屏幕上留着一条**已经删掉**的对话，'
    + '用户看得到内容、再提问却被服务端懒建进新线程（**内容凭空换掉**）')
}

/* 🔴🔴 `sending` 对两个动作**形状不同**：切换全禁，删除只禁当前那条。 */
{
  const b = flat(COMP_FNS.pick)
  assert(/if\s*\(props\.sending\)\s*return/.test(b),
    'Ⓒ12 🔴 `pick` 在 `props.sending` 时直接返回（与「新对话」一致）—— 切走会把 '
    + '`messages` 整块换掉 ⇒ 眼前那条**正在生成**的答案凭空消失'
    + '（服务端还在跑、结果照常落进旧线程）。对用户来说"看着没了"就是坏了')
}
{
  const b = flat(COMP_FNS.delDisabled)
  assert(/props\.sending/.test(b) && /props\.currentId/.test(b),
    'Ⓒ13 🔴 `delDisabled` **同时**判 `sending` 与"是不是当前那条" —— '
    + '写成 `return props.sending` 就是把**别的**线程也一起禁掉了（用户正跑着一轮，'
    + '想把上午那条废对话删掉却删不动，而界面上没有任何解释）')
}

/* ══ ②b 删除＝「武装态」（2026-10-06 用户：「点击删除要不直接弄成武装态」）══════
   🔴 换掉的是上一版：第一下把**整行**换成「删除这条对话？[删除][取消]」。
   这一节钉的是**那个形态确实换掉了**，⛔ 不是"源码里出现了一个叫 armed 的词"。
   ⚠️ 它**不是**在降低保护：两条路都要两下、误触率一样低；变的是**形状**
   （不跳行高、不撑开那一列全是图标的三颗键）与「这一行要出事」**看得见的位置**。 */
{
  /* 🔴 旧形态必须**拆干净**。只断"有 `onTrash`"是不够的 —— 两套并存时
     **两条删除入口都活着**，而这批的每一条断言**都不会红**（本仓"拆一半"的既有教训）。 */
  assert(!/startDelete/.test(compSrc) && !/conv-ask/.test(compSrc),
    'Ⓒ14 🔴 旧的就地确认行**拆干净**了（`startDelete` 与 `.conv-ask` 都不在组件里）—— '
    + '只添 `onTrash` 而留着旧的 ⇒ 两套删除入口并存、两条路都活着，'
    + '而**没有任何一条断言会红**')

  /* 🔴🔴 第一下只武装、第二下才删。判据是**两个分支的相对位置 + 那支必须 `return`**：
     把 `commitDelete` 提到 `!isArmed(r)` 那条分支之前、或那支漏了 `return`，
     都变成「点一下就删」，而那颗键长得**一模一样**、build 与其余断言全绿。 */
  assert(!!COMP_FNS.onTrash && !!COMP_FNS.isArmed, 'Ⓒ15a 取到 `onTrash` / `isArmed`（阳性对照）')
  {
    const b = flat(COMP_FNS.onTrash)
    const iArm = b.indexOf('!isArmed(r)')
    const iDel = b.indexOf('commitDelete(')
    const armBranch = iArm >= 0 ? b.slice(iArm, iDel > iArm ? iDel : b.length) : ''
    assert(iArm >= 0 && iDel > iArm && /return/.test(armBranch) && !/commitDelete/.test(armBranch),
      'Ⓒ15b 🔴🔴 `onTrash` 是**两下**：第一下那支（`!isArmed(r)`）必须带 `return`、'
      + '且必须排在 `commitDelete` **前面**。顺序反了或漏了 `return` = 「点一下就删」'
      + `（实得 武装分支@${iArm} / 删除@${iDel}）`)
  }

  /* 🔴 武装态的三个出口（`ConversationList.vue` 里 `onTrash` 上方的注释点了名）：
     点 ✎、关掉再打开浮层、以及真删掉。**漏掉"点 ✎"这一处**的后果最隐蔽：
     同一行同时挂着"改名中"和"已武装"，用户改完名以为没事，那颗键还是红的，
     再点一下就把这条删了。 */
  {
    const editB = flat(COMP_FNS.startEdit)
    assert(new RegExp("confirming\\.value\\s*=\\s*''").test(editB),
      "Ⓒ16a 🔴 `startEdit` 里清武装态（`confirming.value = ''`）—— 不清的话，"
      + '同一行会同时挂着"改名中"与"已武装"，用户改完名再点那颗仍然通红的 🗑 就把这条删了')
    const script = sfc.compileScript(compDesc, { id: 'c' }).content
    assert(/if\s*\(v\)\s*\{[^}]*confirming\.value\s*=\s*''/.test(flat(script)),
      "Ⓒ16b 🔴 浮层**打开时**那一支（`watch(open)` 的 `if (v)`）也清武装态 —— "
      + '不清的话，上次关掉时武装着的那一行，下次打开还是红的，'
      + '用户对着一颗"自己就是红的"键点一下，删掉的是一条他没打算删的对话')
  }

  /* 🔴 武装态**要靠两个可见信号说话**，缺任一个它就不存在：
     · `armed` 类（CSS 那边给实心底 / 反白图标）；
     · 那半句元信息换成「再点一次即删除」。
     ⚠️ 只绑类不换文案的话，用户看到一颗变红的 🗑 —— 他只知道"颜色变了"，
     不知道再点会发生什么（而真删是不可逆的）。反过来只换文案不改样式，
     则是"眼睛找不到是哪一行变了"。 */
  {
    const t = flat(compTpl)
    assert(/:class="\{ armed: isArmed\(r\) \}"/.test(t),
      'Ⓒ17a 🔴 🗑 上绑了 `armed` 类 —— 少了它，武装态**肉眼不可见**：'
      + '第一下点完界面上没有任何变化，用户会以为"点了没反应"然后再点一次（那就是删）')
    /* 🆕 2026-10-06 批 5：那句话抽成常量 `ARMED_TEXT`（模板里原来写了两遍，
       两处必须一样且谁也管不住）⇒ 断言分成两半：**模板绑了它**、**它的值说了两件事**。 */
    assert(/ARMED_TEXT/.test(t),
      'Ⓒ17b 🔴 武装时那半句元信息换成 `ARMED_TEXT`（那一句常量）—— 只有红色没有这句话的话，'
      + '用户不知道第二下会发生什么，而**删除是不可逆的**（本仓没有撤销）')
    const scr17 = flat(sfc.compileScript(compDesc, { id: 'c' }).content)
    const armed = scr17.match(/const\s+ARMED_TEXT\s*=\s*'([^']*)'/)
    assert(!!armed,
      'Ⓒ17c 取到 `ARMED_TEXT` 的定义（阳性对照）—— 取不到时下面那条会**恒红**，'
      + '⛔ 不能靠抛异常（同本文件第 24 条陷阱）')
    /* 🔴🔴 这一条守的是**设计稿 §8.3**：这颗 🗑 一次删两样东西 ——
       对话记录**和**从它提炼的长期记忆（服务端 `conversation_store.delete` 连带
       `detach_sources`）。措辞不写出来，它就是在**说谎**：用户以为只丢了一屏聊天记录，
       实际丢的是"平台记住的关于我的事"，而后者**不会**跟着 30 天 TTL 走
       （`docs/archive/agent-long-term-memory-design.md` §8.1 第 1 条）。
       ⚠️ 判据是**两半都要**：只留「再点一次即删除」= 退回说谎那一版；
       只留「记忆」= 用户不知道第二下会发生什么。 */
    assert(/再点一次即删除/.test(armed[1]) && /记忆/.test(armed[1]),
      'Ⓒ17d 🔴🔴 武装态那句话要**同时**说清"再点就删"与"连带记忆"（实测：'
      + armed[1] + '）—— 少了后半句，这颗键在说谎（它一次删掉对话记录**和**'
      + '从它提炼的长期记忆，而记忆不跟着 30 天 TTL 走）')
  }
}

/* ══ ③ ChatView 侧接线 ═════════════════════════════════════════════════════ */
const chatSrc = read(CHAT)
const chatParsed = sfc.parse(chatSrc, { filename: CHAT })
assert(chatParsed.errors.length === 0,
  'Ⓥ0 SFC 解析无错' + (chatParsed.errors.length ? ' —— ' + chatParsed.errors[0].message : ''))
const CHAT_FNS = fnMap(sfc.compileScript(chatParsed.descriptor, { id: 'v' }).content)

{
  const tpl = chatParsed.descriptor.template.content
  const m = tpl.match(/<ConversationList\b[^>]*>/)
  assert(!!m, 'Ⓥ1 ChatView 里挂了 `<ConversationList>`')
  /* 🔴🔴 父级 `v-if` 会让组件**卸载重建** ⇒ 每次打开都是新实例、`open` 那次
     `false→true` 的变化**不再发生** ⇒ **列表永远不取**。浮动窗一开一关看着正常，
     只是永远"读取中…"。 */
  assert(!!m && !/\bv-if\b/.test(m[0]),
    'Ⓥ2 🔴🔴 `<ConversationList>` 上**没有** `v-if`（显隐由它自己的 `:open` 控制）—— '
    + '加了父级 `v-if` 就是**卸载重建**：`open` 的 `false→true` 变化不再发生 ⇒ '
    + '**列表永远不取**，浮层永远停在"读取中…"，而 build 与所有结构检查全绿')
  /* 🔴 触发按钮上的 `.stop` 承重：文档监听靠它不被自己那一下接住。 */
  assert(/@click\.stop="toggleHistory"/.test(tpl),
    'Ⓥ3 🔴🔴 那颗「历史」按钮上是 `@click.stop="toggleHistory"` —— 少了 `.stop`，'
    + '点开的那一下会冒泡到 document 的"点外面关掉"⇒ **开了立刻又被关掉**'
    + '（看着像"点了没反应"），而 build 与全部结构检查全绿')
}
{
  const b = flat(CHAT_FNS.onPickConversation)
  assert(!!CHAT_FNS.onPickConversation, 'Ⓥ4 取到 `onPickConversation`（阳性对照）')
  assert(/messages\.value\s*=/.test(b) && /resetScrollAnchor\(\)/.test(b),
    'Ⓥ5 🔴 `onPickConversation` 里**同时**换屏幕内容与滚动锚点 —— '
    + '漏了 `resetScrollAnchor()`，上一个线程里"翻到半路"的距离会留到新线程上'
    + '（表现是新线程第一个气泡不滚到底，看着像"发出去没反应"）')
  /* 🔴 失败那支**不许**碰状态：`store` 那半已经保证"取不到就不动指针"，
     这边再动 `messages` 就会出现"指针是 A、屏幕是空"的分叉。 */
  const catchBlock = (b.match(/catch\s*\([^)]*\)\s*\{[^}]*\}/) || [''])[0]
  assert(!!catchBlock && !/messages\.value\s*=/.test(catchBlock)
    && !/conversationId/.test(catchBlock),
    'Ⓥ6 🔴🔴 `onPickConversation` 的 `catch` 分支里**不碰** `messages` / `conversationId` —— '
    + '取失败时那两样都还是原来那条（屏幕上原样不动）；在这里清一声，'
    + '就会变成"指针还在 A、屏幕已经空了"的分叉，而**不报错**')
}
/* 🆕 2026-10-06（用户：「切到历史对话，直接展示最新消息吧，目前是最上面的消息」）
   🔴🔴 **换完线程要贴底，而且必须排在 `resetScrollAnchor()` 之后。**
   · 少了 `scrollToEnd()`：`messages` 换掉时那批 DOM 节点跟着换，`scrollTop`
     **不会**自己跑到新内容的底部 ⇒ 停在最上面一条（用户报的正是这个）。
     ⚠️ 它难被发现，是因为**刷新页面反而是正常的** —— `onMounted` 那条路一直有这一句，
     漏的只有"从浮层切过去"这一条。判据只扫 `onPickConversation` 的**函数体**
     （`fnMap` 已剥注释）⇒ 注释里写多少遍 `scrollToEnd()` 都不进计数（本仓假绿陷阱之一）。
   · 顺序反了：`scrollToEnd()` 读的是 `lastDist`，而清锚点是 `resetScrollAnchor()` 干的
     ⇒ 先滚后清 = 读到的还是**上一条线程**的距底距离（用户在上一条里翻到半路，
     新线程就正好不贴底），而界面上"大多数时候看着是对的"。 */
{
  const b = flat(CHAT_FNS.onPickConversation)
  const iReset = b.indexOf('resetScrollAnchor()')
  const iEnd = b.indexOf('scrollToEnd()')
  assert(iReset >= 0 && iEnd >= 0,
    'Ⓥ7a 🔴🔴 `onPickConversation` 里**两样都要有**：换内容的收尾必须**贴底**'
    + '（`scrollToEnd()`）**并且**清滚动锚点（`resetScrollAnchor()`）—— '
    + '少了前者的表现是"切过去停在最上面一条"，而**刷新页面反而正常**'
    + `（实得 锚点@${iReset} / 贴底@${iEnd}）`)
  assert(iReset >= 0 && iEnd > iReset,
    'Ⓥ7b 🔴 贴底那句要排在**清锚点之后** —— 反过来的话 `scrollToEnd()` 读到的'
    + '还是上一条线程的 `lastDist`：用户在上一条里翻到半路，新线程就正好不贴底'
    + `（实得 锚点@${iReset} / 贴底@${iEnd}）`)
}

/* ══ ④ CSS（`src/octoever/static/css/agent.css`）═══════════════════════════ */
const css = read('../src/octoever/static/css/agent.css')
/* 🔴🔴 **匹配前必须先剥掉 CSS 注释**（等长填空、保留换行）。
   本次写 Ⓨ5 时**真的**被接住了一次，是变异装置当场抓出来的：
   注释里那句「真实选择器 `.new-conv svg{width:13px!important}` 打在真实 markup 上」
   **自己就是一个完整的 `选择器{声明}`** ⇒ `ruleOf` 扫全文时**先撞上注释那一份**，
   于是真正的规则被 L14 改坏之后，断言**照绿**。
   ⚠️ 同一条纪律 JS 那边早有（`blankRanges(script, jsAst.comments)`）——
   ⛔ 别在这份文件里对 CSS 用"裸全文正则"：本文件的注释**大量引用选择器原文**，
   它们全是埋伏。（"注释里的字面量满足/顶掉断言"是本仓记录在案的一族陷阱。） */
const cssCode = css.replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
{
  const rule = (cssCode.match(/\.conv-pop\{[^}]*\}/) || [''])[0]
  assert(/position:absolute/.test(rule) && !/position:fixed/.test(rule),
    'Ⓩ1 🔴 `.conv-pop` 是 `position:absolute`、⛔ **不是** `fixed` —— `fixed` 的定位基准是'
    + '**视口**：左右两栏一收一放（`.chat-wrap.with-trace` 分栏）浮层就跑偏，'
    + '而它本该贴着 composer 那排走（同 `trace-toggle` / NL2SQL 那颗「回到底部」的教训）')
  /* 🔴 `.chat-wrap` 是 `overflow-y:hidden` ⇒ 浮层超出上边界会被裁；
     而 `.conv-ask`（删除确认那行）窄宽度下要换行 —— 裁在浮层自己身上就看不见了。 */
  assert(!!rule && !/overflow\s*:\s*hidden/.test(rule),
    'Ⓩ2 🔴 `.conv-pop` 自己**不设** `overflow:hidden` —— 本仓在轻卡片上为同类问题'
    + '吃过一次亏（`.cfg-hint` 被裁掉）；要滚就滚**行区**（`.conv-rows`）')
  /* 🆕 2026-10-06 武装态：**实心底 + 反白图标**，⛔ 不是"把颜色调深一档"。
     判据是那两个 token 的**角色**：底色取 `--c-danger`（块级红），前景取 `--c-on-accent`
     —— 与旁边 `.conv-danger:hover` 那条**刻意相反**（那条里 `--c-danger-text` 是**字**）。
     同一个 token 的两面，⛔ 别"统一"成一个。
     ⚠️ 选择器是**列表**（第二条 `:hover` 那支是为了盖过 `.conv-danger:hover` 的
     同权重规则，丢了它 = 悬停时武装态当场褪回浅红底），所以这里不能走 `ruleOf`，
     直接从头匹配到第一个 `{`。 */
  {
    const armed = (cssCode.match(/\.conv-act\.armed[^{]*\{[^}]*\}/) || [''])[0]
    assert(/background\s*:\s*var\(--c-danger\)/.test(armed)
      && /color\s*:\s*var\(--c-on-accent\)/.test(armed),
      'Ⓩ3 🔴 武装态是**实心底**（`background:var(--c-danger)` + `color:var(--c-on-accent)`）'
      + '—— 底色必须取**块级红**那枚、⛔ 不是 `--c-danger-text`（后者是给**字**调的，'
      + '当底用时在深色主题下和浮层底几乎同色 ⇒ 武装态**看不见**，'
      + '而这正是"点了一下没反应再点一下"的成因）')
  }
}

/* ══ ④b 一屏十行 + composer 那排的对齐（2026-10-06 用户报的观感）═════════════
   ⚠️ 这一节钉的是**CSS 里的三条承重写法**，它们是**几何**判据的**代理**：
   本仓没有 DOM 环境，跑不了 `getComputedStyle` ⇒ 退而求其次钉"那三行写没写对"。
   ⚠️⚠️ **代理不等于原判据**：这三条全绿**也不等于**界面上真的 10 行、真的对齐了
   （真正的量法见 `agent.css` 那条注释里的 headless Chrome 命令，本批量过一次）。
   ⛔ 别把这一节读成"观感有闸门了"。（本仓对"检查≠覆盖"的既有口径见 `README.md`。） */
{
  const ruleOf = sel => (cssCode.match(new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{[^}]*\\}')) || [''])[0]

  /* 🔴🔴 「十个一屏」= 行高钉死（`.conv-row` 的 `min-height`）+ 行区高度按它算
     （`.conv-rows` 的 `max-height`）。缺了 `min-height`，行高就由**内容**决定，
     而 `max-height` 是个**算出来的**数 ⇒ 两者脱钩，"十条"当场变成"大概七八条"。 */
  assert(/--conv-row-h\s*:/.test(ruleOf('.conv-pop')),
    'Ⓨ1 🔴 行高变量 `--conv-row-h` 定义在 `.conv-pop` 上 —— ⛔ 别把它塞进 `.conv-rows` 或 '
    + '`.conv-row`：那两处都要读它（一个是父、一个是子），只有浮层根是共同祖先')
  assert(/min-height\s*:\s*var\(--conv-row-h\)/.test(ruleOf('.conv-row')),
    'Ⓨ2 🔴🔴 `.conv-row` 用 `min-height:var(--conv-row-h)` **把行高钉死** —— '
    + '不钉的话撑开这一行的是内容（内边距 + 字号 + 行距），'
    + '而 `.conv-rows` 那个 `max-height` 是**按变量算出来的** ⇒ 两个数脱钩，'
    + '「一屏十条」当场变成"大概七八条"，且**没有任何报错**')
  assert(/max-height\s*:\s*calc\(\s*var\(--conv-row-h\)\s*\*\s*10/.test(ruleOf('.conv-rows')),
    'Ⓨ3 🔴 `.conv-rows` 的 `max-height` 是 `calc(var(--conv-row-h) * 10 + …)` —— '
    + '⛔ 别写死成一个 px 值：写死之后改行高不会报错，只会让"十条"悄悄不再是十条')
  assert(/overflow-y\s*:\s*auto/.test(ruleOf('.conv-rows')),
    'Ⓨ4 🔴🔴 行区是 `overflow-y:auto`（**可滚**），⛔ **不是**对列表做截断 —— '
    + '服务端最多给 100 条，前端**一条都不截**：截断会把"少了哪几条/轮次跳号"'
    + '这类事实藏起来，而列表存在的意义正是让人看见这些')

  /* 🔴🔴 composer 那排：「图标与文字垂直居中」的真因是 `I()` 生成的 svg 自带
     **行内** `width:18px;height:18px`（`icons.js:5`），行内样式**打得过**不带
     `!important` 的选择器 ⇒ 少了那个 `!important`，图标就回到 18px 且撑破盒子。 */
  assert(/width\s*:13px\s*!important/.test(ruleOf('.new-conv svg')),
    'Ⓨ5 🔴🔴 `.new-conv svg` 的尺寸带 `!important` —— `icons.js` 的 `I()` 把 '
    + '`width:18px;height:18px` 写在 svg 的**行内样式**里，行内样式优先级高于任何'
    + '不带 `!important` 的选择器（✅ 2026-10-06 headless Chrome 实测：普通选择器 `18px`、'
    + '`!important` `13px`）⇒ 少了它，图标既回到 18px **又**撑破那个 13px 的 span，'
    + '表现正是"图标和文字没有垂直居中"')
  /* 🔴 那个 span **管不住** svg：它是 flex 项（被块化成 13px 盒），里面的 svg 照样 18px
     ⇒ 从盒底溢出去。写回去只会再骗一次人。 */
  /* 🆕 2026-10-07：圈进来的字形从 `plus|history` 变成 `plus|history|edit` ——
     「新对话」那颗的图标同批从 `plus` 换成了 `edit`，不跟着扩，这一条就对它**
     一次都不生效**了（本仓对"爆炸半径变了判据不跟着走"的既有口径见 Ⓨ9 那段）。 */
  assert(!/v-html="Icons\.(plus|history|edit)"[^>]*style="[^"]*width:/.test(chatSrc),
    'Ⓨ6 🔴 模板里 `<span v-html="Icons.…">` **不写**行内宽高 —— 它只能约束 span 自己，'
    + '管不住里面那个自带 `width:18px` 的 svg ⇒ 那个"尺寸"是**假的**，'
    + '而它看起来像已经设过了（比不写更糟）')

  /* 🔴 「数据脱敏」那颗原生 checkbox 自带 `margin:3px 3px 3px 4px`
     ⇒ **左右间距不对称**，正是用户看到的那个"还有间距"。 */
  assert(/class="mask-toggle"/.test(chatSrc) && !/class="mask-toggle"[^>]*style=/.test(chatSrc),
    'Ⓨ7 🔴 `.mask-toggle` 是**类**（⛔ 不是一串行内样式）—— 原先那处行内写死 `gap:5px`，'
    + '既不跟 token 走、又和旁边两颗按钮用的 `--space-1`/`--space-4` 不是一套')
  assert(/margin\s*:\s*0/.test(ruleOf('.mask-toggle input[type=checkbox]')),
    'Ⓨ8 🔴🔴 `.mask-toggle` 里的 checkbox 要 `margin:0` —— 原生 checkbox 自带 '
    + '`margin:3px 3px 3px 4px`，**左 4 右 3 不对称**（用户 2026-10-06 报的"还有间距"'
    + '就是它）；外间距必须交给 `gap`，否则永远对不齐')

  /* 🔴🔴 「模型思考」行首的机器人（2026-10-06 用户报「icon 和文字没有水平/垂直居中」）
     —— 与 Ⓨ5 是**同一个病在外面又犯了一次**，所以判据也照抄那一对：
     `.new-conv` 那次只修了 composer 那一排（`agent.css:552` 逐字写了"故意不一起动"），
     `.proc-head` 的 ✔/✘ 与这颗机器人**都**还带着老写法（行内 18px 的 svg
     + 一个写着 13/14px 的假盒子），于是用户两次都看到了同一个"不居中"。
     ⚠️ Ⓨ5/Ⓨ6 的正则**刻意只圈了 `Icons.plus|Icons.history`**（那是当时的爆炸半径）
     ⇒ `Icons.robot` 与 `.proc-head .tick` **一次都没被这两条覆盖过**。
     ⛔ 别把这一节并回 Ⓨ5 —— 换一处选择器就要换一条判据，否则下次再犯的还是没人管。 */
  assert(/width\s*:13px\s*!important/.test(ruleOf('.think-ico svg')),
    'Ⓨ9 🔴🔴 `.think-ico svg` 的尺寸带 `!important` —— 与 Ⓨ5 同根：`I()` 把 '
    + '`width:18px;height:18px` 写在 svg 的**行内样式**里，行内优先级高于任何不带 '
    + '`!important` 的选择器 ⇒ 少了它，那颗机器人在 13px 的盒子里画 18px、'
    + '从底面溢出 5px，表现就是用户报的「icon 和文字没有水平/垂直居中」')
  assert(!/v-html="Icons\.robot"[^>]*style="[^"]*width:/.test(chatSrc),
    'Ⓨ10 🔴 模板里那颗机器人的 `<span v-html="Icons.robot">` **不写**行内宽高 —— '
    + '它只能约束 span 自己、管不住里面那个自带 `width:18px` 的 svg ⇒ 那个"尺寸"是'
    + '**假的**，而它看起来像已经设过了（比不写更糟；Ⓨ6 的同一条，只是那次圈的范围没到这里）')

  /* 🔴 折叠行那颗状态勾/叉：老写法 `.tick{width:14px}` + `.tick svg{width:14px}` 里，
     **只有后者可能生效而它没有 `!important`** ⇒ 真的生效的只有盒子那个 14px，
     画还是 18px（用户 2026-10-06 同时报了勾/叉"不居中"这一族）。
     ⇒ 尺寸只留 svg 那条（带 `!important`），盒子**一个字都不写**。 */
  assert(/width\s*:14px\s*!important/.test(ruleOf('.proc-head .tick svg,.proc-head .cross svg')),
    'Ⓨ11 🔴🔴 `.proc-head .tick svg` / `.cross svg` 的尺寸带 `!important` —— '
    + '⛔ 别退回成 `.proc-head .tick{width:14px}` 那种写法：那只约束**盒子**，'
    + '管不住里面自带行内 `width:18px` 的 svg，于是 18px 的画从 14px 的盒底溢出去 4px，'
    + '而样式表里"看着已经设过尺寸了"')
  assert(!/width\s*:/.test(ruleOf('.proc-head .tick')) && !/width\s*:/.test(ruleOf('.proc-head .cross')),
    'Ⓨ12 🔴 `.tick` / `.cross` 自己**不声明** `width/height` —— 那个数是假的'
    + '（它管的是盒子、画在 svg 里），写回去只会再骗一次人，'
    + '真实的尺寸在 `.proc-head .tick svg` 那条')
}

/* ══ ⑤ `lib/reltime.js`：**真执行**（这几条不是"源码里有没有"，是行为）══════ */
;(async () => {
  /* ⚠️ **为什么绕这一下**：`frontend-agent/package.json` 没有 `"type": "module"`
     ⇒ 直接 `import()` 一个 `.js` 会被当成 CJS 解析，死在 `Unexpected token 'export'`。
     ⇒ 把**逐字节相同的源码**复制成 `.mjs` 落到 `os.tmpdir()` 再 import。
     （先例 = 那几份 render smoke 也在 `os.tmpdir()` 里造产物，⛔ 不往仓库里丢东西。）
     🔴 复制之前先确认它**没有 import**：有的话相对说明符会以 tmp 目录为基准解析，
     找不到就抛 ⇒ 那会伪装成"检查自己崩了"（第 24 条陷阱），而不是"这条断言红了"。 */
  const relSrc = read('src/lib/reltime.js')
  assert(!/^\s*import\s/m.test(relSrc),
    'Ⓡ0 `lib/reltime.js` 是**零依赖**的纯函数（复制成 `.mjs` 跑真值时相对 import 会解析错基准）')
  const tmpJs = path.join(require('os').tmpdir(),
    `octoever_reltime_${process.pid}.mjs`)
  fs.writeFileSync(tmpJs, relSrc)
  let relTime
  try {
    ;({ relTime } = await import(pathToFileURL(tmpJs).href))
  } finally {
    try { fs.unlinkSync(tmpJs) } catch (_) { /* 清不掉不影响判据 */ }
  }

  /* 🔴 脏值必须回**空串**：回 `Invalid Date` 的话那一行会显示成
     「12 轮 · Invalid Date」—— 而它**看着像一句人话**，没人会去查。 */
  const bad = ['', null, undefined, 'xx', 'not-a-date'].map(v => relTime(v))
  assert(bad.every(v => v === ''),
    'Ⓡ1 🔴 脏值（空串 / null / 非 ISO）一律回**空串**，⛔ 不是 `Invalid Date` —— '
    + '回「Invalid Date」会让那一行显示成「12 轮 · Invalid Date」，看着像句人话'
    + `（实测 ${JSON.stringify(bad)}）`)

  /* 🔴 **必须造"本地朴素"串**，⛔ 不是 `toISOString()` 那种 UTC 串：
     `relTime` 按 ES 规范把"带时间分量、不带偏移"的串当**本地时间**解析
     （这正是后端 `datetime.isoformat()` 的形状）。喂 UTC 串 ⇒ 在东八区整体差 8 小时，
     于是「30 秒前」变成「8 小时前」—— **断言红，而函数是对的**
     （我第一版就是这么写的，当场实测到 8 小时差）。 */
  const ago = s => {
    const d = new Date(Date.now() - s * 1000)
    const p = n => String(n).padStart(2, '0')
    return {
      iso: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
        + `T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
      hm: `${p(d.getHours())}:${p(d.getMinutes())}`,
    }
  }
  assert(relTime(ago(30).iso) === '刚刚', `Ⓡ2 30 秒前 ⇒ 刚刚（实得 ${relTime(ago(30).iso)}）`)
  assert(relTime(ago(180).iso) === '3 分钟前',
    `Ⓡ3 3 分钟前 ⇒ 「3 分钟前」（实得 ${relTime(ago(180).iso)}）`)
  assert(relTime(ago(7200).iso) === '2 小时前',
    `Ⓡ4 2 小时前 ⇒ 「2 小时前」（实得 ${relTime(ago(7200).iso)}）`)
  /* ⚠️ **「今天 / 昨天」那两档故意不判精确值**：它们取决于**跑的那一刻的墙上时钟**
     （"25 小时前"在下午跑是「昨天 13:00」、在凌晨跑就掉进「M月D日」那档）
     ⇒ 写死期望值会变成一条**半夜变红**的断言，而**代码是对的**。
     ⛔ 那比没有还坏：红了没人敢信，久而久之整份文件被无视。
     ⇒ 改成**形状**判据（下面 Ⓡ5）+ 一条**绝对日期**的精确判据（Ⓡ5b，与当前时刻无关）。 */
  const OLD = relTime(ago(2 * 86400).iso)
  assert(/^(昨天 \d\d:\d\d|\d+月\d+日 \d\d:\d\d)$/.test(OLD),
    'Ⓡ5 🔴 两天前的值落在「昨天 HH:MM」或「M月D日 HH:MM」**之一**（形状判据）—— '
    + `⛔ 不是裸 ISO、也不是「Invalid Date」（实得 ${JSON.stringify(OLD)}）`)
  assert(relTime('2026-01-15T09:05:00') === '1月15日 09:05',
    'Ⓡ5b 🔴 绝对日期那档精确对：`2026-01-15T09:05:00` ⇒ 「1月15日 09:05」'
    + `（实得 ${JSON.stringify(relTime('2026-01-15T09:05:00'))}）—— 这条与"现在几点"无关 ⇒ 永不稳定红`)

  /* ── 收尾 ────────────────────────────────────────────────────────────
     🔴 **不 `process.exit(1)`**：`spawnSync` 的管道下会掐掉尾部输出
     ⇒ 变异装置收到截断的 stdout ⇒ 按第 24 条陷阱判成"检查自己崩了"
     ⇒ 本文件全部变异**静默失效**（step2b 栽过这一次）。 */
  if (fail.length) {
    console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
    console.log(`\n${fail.length} 条不通过`)
    process.exitCode = 1
  } else {
    console.log(`\n全部 ${ok.length} 条通过`)
  }
  for (const m of ok) console.log('  ✓ ' + m)
})()

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）─────
const MUTATIONS = [
  ['L1 🔴🔴 切换改成"先换指针再取轮次"（取失败 ⇒ 屏幕是 A、写进 B）',
   'src/stores/app.js',
   [['    const r = await api(`/api/v1/agent/conversations/${encodeURIComponent(id)}`,\n'
     + '                        { _silent: true })\n'
     + '    const d = await r.json()\n'
     + '    _setThread(d.conversation_id || id)',
     '_setThread(id)\n'
     + '    const r = await api(`/api/v1/agent/conversations/${encodeURIComponent(id)}`,\n'
     + '                        { _silent: true })\n'
     + '    const d = await r.json()']],
   '**先取后换**'],

  ['L2 🔴 切换与删当前各写一份指针赋值（绕开 `_setThread`）',
   'src/stores/app.js',
   [['    _setThread(d.conversation_id || id)', '    conversationId.value = d.conversation_id || id']],
   '**都不直写** `conversationId`'],

  ['L3 🔴 删掉当前那条时顺手建一条新的（白建零轮次行）',
   'src/stores/app.js',
   [['    const wasCurrent = conversationId.value === id',
     '    if (conversationId.value === id) { await newConversation() }\n'
     + '    const wasCurrent = conversationId.value === id']],
   '**不调 `newConversation()`**'],

  ['L4 🔴 列表改成写进 store 常驻（易失副本）',
   'src/stores/app.js',
   [['    const r = await api(\'/api/v1/agent/conversations\', { _silent: true })\n'
     + '    const d = await r.json()\n'
     + '    return d.conversations || []',
     '    const r = await api(\'/api/v1/agent/conversations\', { _silent: true })\n'
     + '    const d = await r.json()\n'
     + '    conversationId.value = conversationId.value\n'
     + '    return d.conversations || []']],
   '**只返回、不落 ref**'],

  ['L5 🔴 漏导出四个动作之一（组件里拿到 undefined ⇒ 点击静默无反应）',
   'src/stores/app.js',
   [['           listConversations, switchConversation, renameConversation, removeConversation,',
     '           listConversations, switchConversation, renameConversation,']],
   '**都在** `return { … }` 的导出块里'],

  ['L6 🔴🔴 给 `<ConversationList>` 加父级 `v-if`（卸载重建 ⇒ 列表永远不取）',
   'src/views/ChatView.vue',
   [['    <ConversationList :open="showHistory"',
     '    <ConversationList v-if="showHistory" :open="showHistory"']],
   '**没有** `v-if`'],

  ['L7 🔴🔴 触发按钮去掉 `.stop`（开了立刻又被关掉）',
   'src/views/ChatView.vue',
   [['@click.stop="toggleHistory"', '@click="toggleHistory"']],
   '`@click.stop="toggleHistory"`'],

  ['L8 🔴 轮次数改成前端数数组（长线程算少，把跳号藏起来）',
   'src/components/ConversationList.vue',
   [['  const n = Number(r.turns) || 0', '  const n = (r.turns || []).length']],
   '取 **`r.turns`**'],

  ['L9 🔴 改名不判空（改完下一轮提问被自动标题覆盖回来）',
   'src/components/ConversationList.vue',
   [["  if (!title) { app.t('名字不能为空', 'error'); return }", '']],
   '先 `trim()` 再判空'],

  ['L10 🔴 删当前那条只清指针不清消息',
   'src/components/ConversationList.vue',
   [["    if (wasCurrent) emit('pick', '')", '']],
   "emit('pick', '')"],

  ['L11 🔴 `sending` 时把**所有**行都禁删（连别的线程也删不动）',
   'src/components/ConversationList.vue',
   [['  return props.sending && r.conversation_id === props.currentId', '  return props.sending']],
   '**同时**判 `sending` 与"是不是当前那条"'],

  ['L12 🔴 浮层改成 `position:fixed`（分栏时跑偏到视口）',
   '../src/octoever/static/css/agent.css',
   /* ⚠️ 这条搜索串**必须与 `agent.css` 里那行逐字对齐** —— 它是本文件第二次踩
      "源码改了、变异串没跟着改 ⇒ 变异静默 no-op、装置报『没红』"（上一次是同一个 L12）。
      📌 再改 `.conv-pop` 开头那行（含 `bottom` 的值）就回来同步这里。 */
   [['.conv-pop{--conv-row-h:38px;position:absolute;right:14px;bottom:56px;',
     '.conv-pop{--conv-row-h:38px;position:fixed;right:14px;bottom:56px;']],
   '是 `position:absolute`'],

  ['L13 🔴 脏时间回 `Invalid Date`（看着像一句人话）',
   'src/lib/reltime.js',
   [["  if (!Number.isFinite(t)) return ''", "  if (!Number.isFinite(t)) return 'Invalid Date'"]],
   '一律回**空串**'],

  ['L14 🔴🔴 去掉 svg 尺寸的 `!important`（图标回到 18px 且撑破盒子 ⇒ 不居中）',
   '../src/octoever/static/css/agent.css',
   [['.new-conv svg{width:13px!important;height:13px!important}',
     '.new-conv svg{width:13px;height:13px}']],
   '尺寸带 `!important`'],

  ['L15 🔴 勾选框的 `margin:0` 拿掉（原生左 4 右 3 的不对称间距回来）',
   '../src/octoever/static/css/agent.css',
   [['.mask-toggle input[type=checkbox]{flex-shrink:0;margin:0;cursor:pointer}',
     '.mask-toggle input[type=checkbox]{flex-shrink:0;cursor:pointer}']],
   '要 `margin:0`'],

  ['L16 🔴🔴 行高不钉死（撑开行的是内容 ⇒ 与那条算出来的 `max-height` 脱钩）',
   '../src/octoever/static/css/agent.css',
   [['.conv-row{display:flex;align-items:center;gap:var(--space-1);min-height:var(--conv-row-h);',
     '.conv-row{display:flex;align-items:center;gap:var(--space-1);']],
   '**把行高钉死**'],

  ['L17 🔴 行区高度写死成 px（改行高不再报错，"十条"悄悄不再是十条）',
   '../src/octoever/static/css/agent.css',
   [['  max-height:calc(var(--conv-row-h) * 10 + var(--space-1) * 2)}',
     '  max-height:420px}']],
   '`calc(var(--conv-row-h) * 10'],

  ['L18 🔴🔴 武装态形同虚设：第一下就删（那支漏了 `return` ⇒ 直接落到 `commitDelete`）',
   'src/components/ConversationList.vue',
   [["  if (!isArmed(r)) { confirming.value = r.conversation_id; editing.value = ''; return }",
     "  if (!isArmed(r)) { confirming.value = r.conversation_id; editing.value = '' }"]],
   /* ⚠️ 第四项那个"期望片段"必须是**断言坏掉时那行真正会打印出来的原文**：
      我第一版写的是 `**第一下只武装**`（我自己脑子里那句话），
      而 `Ⓒ15b` 的文案里根本没有这半句 ⇒ 装置当场判「红了，但红的不是这条」。
      ⛔ 别把它当成格式要求：它挡的是"随便红一条就算过"。 */
   '是**两下**'],

  ['L19 🔴 武装态肉眼不可见（模板上不绑 `armed` 类 ⇒ 第一下点完界面毫无变化）',
   'src/components/ConversationList.vue',
   [['class="conv-act conv-danger" :class="{ armed: isArmed(r) }"',
     'class="conv-act conv-danger"']],
   '绑了 `armed` 类'],

  ['L20 🔴🔴 切到历史对话不贴底（停在最上面一条 —— 用户 2026-10-06 报的就是这个）',
   'src/views/ChatView.vue',
   [['  scrollToEnd()\n  input.value = \'\'',
     '  input.value = \'\'']],
   '**两样都要有**'],

  ['L21 🔴 贴底那句挪到**清锚点之前**（读到的是上一条线程的 `lastDist` ⇒ 翻过半就不贴底）',
   'src/views/ChatView.vue',
   [['  messages.value = id ? restore(turns) : []\n  resetScrollAnchor()',
     '  messages.value = id ? restore(turns) : []\n  scrollToEnd()\n  resetScrollAnchor()'],
    ['  scrollToEnd()\n  input.value = \'\'',
     '  input.value = \'\'']],
   '排在**清锚点之后**'],

  ['L22 🔴 点 ✎ 时不清武装态（同一行同时挂着"改名中"与"已武装"，改完名一点就删）',
   'src/components/ConversationList.vue',
   [["  editing.value = r.conversation_id\n  draft.value = r.title || ''\n  confirming.value = ''",
     "  editing.value = r.conversation_id\n  draft.value = r.title || ''"]],
   "`startEdit` 里清武装态"],

  ['L23 🔴 武装态底色换成 `--c-danger-text`（那是给**字**调的 ⇒ 深色下与浮层底同色，看不见）',
   '../src/octoever/static/css/agent.css',
   [['.conv-act.conv-danger.armed:hover:not(:disabled){background:var(--c-danger);color:var(--c-on-accent)}',
     '.conv-act.conv-danger.armed:hover:not(:disabled){background:var(--c-danger-text);color:var(--c-on-accent)}']],
   '**实心底**'],

  /* 🆕 2026-10-06 批 5：这一条钉的**不是外观，是这句话的真假**（设计稿 §8.3 逐字要求）。
     🔴 那颗 🗑 一次删两样东西（对话记录 **和** 从它提炼的长期记忆，服务端
     `conversation_store.delete` 连带 `detach_sources`）—— 措辞漏掉后半句，
     用户就会以为"删掉的只是聊天记录，平台记住的事还在"，而记忆**真的没了**。
     ⚠️ 这条与 L18（第一下就删）刻意不合并：L18 坏的是**行为**，这条坏的是**陈述**，
     两者可以各自单独坏掉（行为对、话是错的，就是这批之前的状态）。 */
  ['L24 🔴🔴 武装态那句话**漏掉"连带记忆"**（行为没变、记忆照删，只是这话变成了谎：'
   + '用户以为删掉的只是聊天记录）',
   'src/components/ConversationList.vue',
   [["const ARMED_TEXT = '再点一次即删除（连带记忆）'",
     "const ARMED_TEXT = '再点一次即删除'"]],
   'Ⓒ17d 🔴🔴'],

  /* 🆕 2026-10-06：Ⓨ9~Ⓨ12 那一族（同一个"行内 18px 的 svg + 假盒子"病，
     在 `.new-conv` 之外又被用户撞见两次 —— 「模型思考」的机器人和折叠行的勾/叉）。
     ⚠️ 四条判据各自配一条变异（⛔ 别合并成"一条 CSS 变异杀四条断言"：
     那样只是碰巧红，下次其中一条的锚点烂掉不会被发现）。 */
  ['L25 🔴🔴 机器人 svg 的 `!important` 拿掉（画 18px 塞进 13px 的盒 ⇒ 不居中）',
   '../src/octoever/static/css/agent.css',
   [['.think-ico svg{width:13px!important;height:13px!important}',
     '.think-ico svg{width:13px;height:13px}']],
   'Ⓨ9 🔴🔴'],

  ['L26 🔴 把行内宽高写回机器人那个 span（假的尺寸，且看着像已经设过了）',
   'src/views/ChatView.vue',
   [['<span v-html="Icons.robot" class="think-ico"></span>',
     '<span v-html="Icons.robot" class="think-ico" style="width:13px;height:13px;"></span>']],
   'Ⓨ10 🔴'],

  ['L27 🔴🔴 折叠行勾/叉的 `!important` 拿掉（等于回到"一次都没生效过"的那条规则）',
   '../src/octoever/static/css/agent.css',
   [['.proc-head .tick svg,.proc-head .cross svg{width:14px!important;height:14px!important}',
     '.proc-head .tick svg,.proc-head .cross svg{width:14px;height:14px}']],
   'Ⓨ11 🔴🔴'],

  ['L28 🔴 把假尺寸写回 `.tick` 的盒子上（只约束盒子、管不住 svg ⇒ 再骗一次人）',
   '../src/octoever/static/css/agent.css',
   [['.proc-head .tick{color:var(--c-success);flex-shrink:0;display:inline-flex}',
     '.proc-head .tick{width:14px;height:14px;color:var(--c-success);flex-shrink:0;display:inline-flex}']],
   'Ⓨ12 🔴'],
]
