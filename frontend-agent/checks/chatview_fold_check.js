/* 中栏「过程卡 / 模型思考」的折叠（2026-09-29）。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = SFC AST 结构核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 这条判据要守的东西
 *
 * 用户：「目前中间的内容其实占据了蛮大板块，我在想是否可以输出回答后可以折叠或怎样」。
 * 拍板两条：① 规则 = **「这一轮还需要你动作吗」**（2026-09-30 **翻转**，见下）——
 * 还需要（正在跑 / 暂停 / 等人工确认 / 等采集）⇒ 展开；**已经终结**（成功 / 失败 /
 * 被终止 / 超时 / 触顶）⇒ 收起；用户手动点过之后永久听他的（三态）。
 * ② 形状 = **每张过程卡自己是一个 `<details>`**，折叠的标题行就是原来那行 head
 * （收起后仍是一行一个工具）。
 *
 * 🔴🔴 **翻转记录（⛔ 别按旧口径改回去）**：9-29 那版判据是「跑完且**全绿**才收；
 * 有失败 / 未得出结论 / 报错 ⇒ 保持展开」= `m.task.status !== 'completed'`。用户当天
 * 报障「我看到处理超时，并没有折叠思考过程」—— 超时 / 触顶两档的服务端状态**正是**
 * `completed`（`unfinished` 只是文案）⇒ 旧判据下它们**永不折叠**。现在判据是
 * `!isTerminal(m.task.status)`（`TASK_TERMINAL = ['completed','failed']`，
 * 前端唯一事实源在 `src/stores/app.js`）。
 *
 * ## 这里最值钱的三条（都不是"样式好不好看"）
 *
 * 1. 🔴 **三态判据必须是宽松的 `!= null`**：`p.open` 只在用户点过之后才被创建
 *    （`send()` / `restore()` 都不写这个键）⇒ 写成 `!== null` 会把 `undefined` 读成
 *    「用户明确选了关」⇒ **每一张卡永远收起**，而界面看起来只是「没展开」、不报错。
 * 2. 🔴 **⛔ 不许用 `@toggle` 记用户意图**：`toggle` 在**程序性**改 `open` 时一样派发
 *    （HTML 规范），而挂载时 Vue 会对每个 prop 无条件写一次 ⇒ 那记合成 toggle 一进来
 *    就把三态钉成「用户开过」⇒ **跑完永不收起**，而界面看着完全正常。
 * 3. 🔴 **`@click` 挂 `<summary>`、⛔ 不挂 `<details>`**：挂 details 会连**正文区**冒泡
 *    上来的点击一起收 —— 用户在展开的卡里点 `args` 选文字，卡就自己收起来了。
 *
 * ⚠️ 断言前**必须剥注释**：ChatView.vue 里那些注释本身就写着 `@toggle` / `!== null` /
 *    `details.open`（都是"别这么写"的说明）⇒ 不剥就是满分自欺。脚本侧用 babel 给的
 *    `ast.comments` 偏移**等长填空**（保留换行 ⇒ 偏移不变，可继续用同一份 AST 切函数）；
 *    CSS 侧剥 `/* *\/`。模板侧走 AST，天然没有注释。
 *
 * ⚠️ 判据是**真文件**（⛔ 无 argv 覆盖开关）。
 */
const fs = require('fs')
const path = require('path')
// 按本文件位置推导：`frontend-agent/checks/x.js` ⇒ ROOT = frontend-agent/（⛔ 不写死绝对路径）。
const ROOT = path.join(__dirname, '..')
const REPO = path.join(ROOT, '..')
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const ELEM = 1
const CHAT = 'src/views/ChatView.vue'
// ⚠️ 这个常量是相对**仓根**（下面 `path.join(REPO, CSS)` 用），⛔ 别跟 MUTATIONS 里的
//    `target` 混了 —— 那些是相对 `frontend-agent/`（`mutate.js` 的 ROOT），要带 `../`。
const CSS = 'src/octoever/static/css/agent.css'
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = node[k]
    if (Array.isArray(v)) v.forEach(n => walk(n, fn))
    else if (v) walk(v, fn)
  }
}

/** 直接会渲染成**子元素**的那些（剥掉 v-if / v-for 的结构包装层）。 */
function elementsOf(node) {
  const out = []
  const kids = []
  if (Array.isArray(node.children)) kids.push(...node.children)
  if (Array.isArray(node.branches)) for (const b of node.branches) kids.push(...(b.children || []))
  for (const c of kids) {
    if (c.type === ELEM) out.push(c)
    else if (c.type === 9 || c.type === 10 || c.type === 11) out.push(...elementsOf(c))
  }
  return out
}

/** 绑定属性的**原文**（`loc.source` 是**整条指令**，如 `:open="procOpen(m, p)"`）。
 *  ⚠️ `v-bind` 的指令 `name` 是 `'bind'`、类名在 `arg` 上、表达式在 `exp` 里（⛔ 不是 `value`）。 */
function propSource(node, name, argName) {
  const p = (node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}
function hasProp(node, name, argName) { return propSource(node, name, argName) !== null }

function exactClass(ast, cls) {
  const hits = []
  walk(ast, n => {
    if (n.type !== ELEM || !n.props) return
    if (n.props.some(p => p.type === 6 && p.name === 'class' && p.value
      && new RegExp('(^|\\s)' + cls + '(\\s|$)').test(p.value.content || ''))) hits.push(n)
  })
  return hits
}

/** 把注释**等长填空**（换行保留）⇒ 偏移不变，同一份 AST 的 `start`/`end` 仍可用。 */
function blankRanges(text, ranges) {
  let out = text
  for (const r of [...ranges].sort((a, b) => b.start - a.start)) {
    out = out.slice(0, r.start) + text.slice(r.start, r.end).replace(/[^\n]/g, ' ') + out.slice(r.end)
  }
  return out
}
/** 剥 CSS 注释（CSS 里没有 `//` 注释形态，所以一条正则就够）。 */
function stripCss(src) {
  return src.replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
}

// ══ ① 脚本侧 ═══════════════════════════════════════════════════════════════
const chatSrc = fs.readFileSync(path.join(ROOT, CHAT), 'utf8')
const parsed = sfc.parse(chatSrc, { filename: CHAT })
assert(parsed.errors.length === 0,
  'SFC 解析无错' + (parsed.errors.length ? ' —— ' + parsed.errors[0].message : ''))
const descriptor = parsed.descriptor

const script = sfc.compileScript(descriptor, { id: 'x' }).content
const jsAst = parser.parse(script, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
const code = blankRanges(script, jsAst.comments || [])
/** `function <name>(…) {…}` 的**源码切片**（已剥注释）。
 *  ⚠️ 必须**递归全树**：`compileScript` 把 `<script setup>` 的语句全塞进
 *  `export default { setup() { … } }` 里 ⇒ 只扫 `program.body` 是**一个都取不到**的，
 *  而那种失败和"模板里没调这个函数"长得一样（下面那条阳性对照就是为它写的）。 */
function fnSource(name) {
  let out = null
  ;(function scan(n) {
    if (!n || typeof n !== 'object' || out) return
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) {
      out = code.slice(n.start, n.end)
      return
    }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      scan(n[k])
      if (out) return
    }
  })(jsAst)
  return out
}

const NAMES = ['busy', 'procOpen', 'thinkOpen']
const missing = NAMES.filter(n => !fnSource(n))
// ⚠️ 阳性对照：取不到时下面整段会**静默跳过**（本仓栽过的那种"全绿的空洞"）。
assert(missing.length === 0,
  `① 取到 ${NAMES.join(' / ')} 三个函数声明（阳性对照：取不到时下面整段会静默跳过）`
  + (missing.length ? ` —— 缺 ${missing.join('、')}` : ''))

const procBody = fnSource('procOpen') || ''
const thinkBody = fnSource('thinkOpen') || ''
const busyBody = fnSource('busy') || ''
/** 判据钉的是**语义**，⛔ 不是格式化（重排一次缩进就红是坏判据）。 */
const flat = s => s.replace(/\s+/g, ' ')

if (procBody) {
  assert(/if \(p\.open != null\) return p\.open/.test(flat(procBody))
    && !/null/.test(flat(procBody).replace(/p\.open != null/g, '').replace(/busy\(m\)/g, '')),
    '① procOpen 的三态判据是**宽松**的 `p.open != null`（⛔ 不是 `!== null`：缺键时 `undefined` 会被读成「用户选了关」⇒ 每一张卡永远收起）')
  assert(/if \(p\.status !== 'ok'\) return true/.test(flat(procBody)),
    '① procOpen：非 ok（调用中 / 失败 / 卡在 running）一律返回 true ⇒ 展开')
  assert(/return busy\(m\)/.test(flat(procBody)),
    '① procOpen 的健康那一支走 busy(m)（不是就地再写一遍四个条件）')
}
if (thinkBody) {
  assert(/if \(m\.thinkOpen != null\) return m\.thinkOpen/.test(flat(thinkBody))
    && !/===\s*null/.test(flat(thinkBody)),
    '① thinkOpen 也是**宽松**三态（同 procOpen，⛔ 不是 `!== null`）')
  assert(/return busy\(m\)/.test(flat(thinkBody)),
    '① thinkOpen 的健康那一支走 busy(m)')
}
if (busyBody) {
  const f = flat(busyBody)
  assert(/m\.streaming/.test(f), '① busy 里带 m.streaming（正在跑必须展开）')
  assert(/m\.task \? !isTerminal\(m\.task\.status\) : !!m\.unfinished/.test(f),
    '① busy 里的任务那一项是**卡的终态** `m.task ? !isTerminal(m.task.status) : !!m.unfinished`：'
    + '⛔ 不是「有没有卡」—— `m.task` 一旦被写就不会自己消失，清掉它的两条支路都可能不落地'
    + '（`reloadFromServer()` 失败时 catch 是静默的）⇒ **任何走过一次暂停的轮次都会永远展开**'
    + '（2026-09-29 用户报障的实况）；'
    + '⛔ 也不是 `status !== \'completed\'` —— 超时 / 触顶两档的服务端状态**正是** `completed`，'
    + '那样判它们永不折叠（2026-09-30 用户报障的实况）')
  assert(/m\.err/.test(f), '① busy 里带 m.err（报错的那一轮保持展开）')
  assert(/:\s*!!m\.unfinished/.test(f),
    '① `m.unfinished` **只留在没有卡的那一支**（有卡时以卡的状态为准 —— 它是超时 / 触顶的'
    + '佐证、不是独立信号，无条件拦 = 「超时永不折叠」；那一支没有别的信号，可能是「已暂停」'
    + '也可能是「任务不见了」，拿不准时展开是安全的那一侧）')
  assert(/import \{[^}]*\bisTerminal\b[^}]*\} from '\.\.\/stores\/app\.js'/.test(chatSrc),
    '① busy 用的 `isTerminal` 是**从 `stores/app.js` 引入的**（`TASK_TERMINAL = '
    + '[\'completed\', \'failed\']` 是唯一事实源；在前端就地再抄一串状态名 = 第二份事实源，'
    + '后端多一个终态就漏一处，而症状是那一档永不折叠）')
}

// ══ ② 模板侧 ═══════════════════════════════════════════════════════════════
const tr = sfc.compileTemplate({ source: descriptor.template.content, filename: CHAT, id: 'c' })
assert(!(tr.errors && tr.errors.length),
  '② 模板编译无错' + (tr.errors && tr.errors.length ? ' —— ' + tr.errors[0].message : ''))
/* 🔴 结构化断言用 **`descriptor.template.ast`（transform 之前那份）**，⛔ 不是
   `tr.ast`：`compileTemplate` 的输出里 `v-if` 会把元素**包成一个 type 9 的 IF 节点**
   （条件成了 JS 表达式节点、元素自己**不再带 `v-if` 属性**；`v-for` 同理是 type 11）
   ⇒ 拿 `propSource(el,'if')` 只会拿到 `null`，而那种失败看起来就像"模板里没写 v-if"。
   `tr` 只留着跑"模板编译无错"那一条（它真能抓住模板写坏）。 */
const tpl = descriptor.template.ast

// ① 全模板没有 `@toggle` —— 这条不依赖下面任何元素定位，先单独判。
const toggles = []
walk(tpl, n => {
  if (n.type !== ELEM) return
  for (const p of (n.props || [])) {
    if (p.type === 7 && p.name === 'on' && p.arg && p.arg.content === 'toggle') toggles.push(n.tag)
  }
})
const scriptToggle = /\btoggle\b/.test(code)
assert(toggles.length === 0 && !scriptToggle,
  '② 🔴 全模板 / 全脚本没有 @toggle（程序性改 open 也派发 toggle ⇒ 挂载那一次会把三态钉成「用户开过」⇒ 跑完永不收起，而界面看着全对）'
  + (toggles.length ? ` —— 出现在 <${toggles.join('>、<')}>` : ''))

const procs = exactClass(tpl, 'proc')
assert(procs.length === 1, `② 找到唯一的 .proc（找到 ${procs.length}）`)
if (procs.length === 1) {
  const el = procs[0]
  assert(el.tag === 'details',
    `② .proc **本身**是 <details>（实际 <${el.tag}>）—— 退回 div 会让 CSS 那三条 \`.proc>summary\` 静默不匹配，构建照样全绿`)
  const kids = elementsOf(el)
  const sum = kids.find(k => k.tag === 'summary')
  assert(!!sum, '② .proc 的**直接子元素**里有 <summary>（子选择器匹配的前提，浏览器也只认它作折叠标题）')
  assert(!!sum && exactClass(sum, 'proc-head').length === 1,
    '② 那个 summary 带 `proc-head` 类 ⇒ 收起态就是原来那行「图标 + 工具名 + 状态 + 耗时」（一行一个工具，按时序平铺）')
  assert(/:open="procOpen\(m, p\)"/.test(propSource(el, 'bind', 'open') || ''),
    `② .proc 的 :open 绑的是 procOpen(m, p)（实得 ${JSON.stringify(propSource(el, 'bind', 'open'))}）`)
  assert(/^@click="p\.open = !procOpen\(m, p\)"$/.test(propSource(sum, 'on', 'click') || ''),
    `② summary 上的 @click 是**取反**形态 \`p.open = !procOpen(m, p)\`（实得 ${JSON.stringify(propSource(sum, 'on', 'click'))}）—— ⛔ 不读 DOM：click 的默认动作在派发**之后**才跑，监听里 DOM 还是旧值`)
  assert(!hasProp(el, 'on', 'click'),
    '② 🔴 @click **不**挂在 .proc 这个 <details> 上（挂了会连**正文区**冒泡的点击一起收：在展开的卡里点 args 选文字，卡就自己收起来）')
}

const boxes = exactClass(tpl, 'think-box')
assert(boxes.length === 1, `② 找到唯一的 .think-box（找到 ${boxes.length}）`)
if (boxes.length === 1) {
  const el = boxes[0]
  assert(el.tag === 'details', `② .think-box 是 <details>（实际 <${el.tag}>）`)
  const staticOpen = (el.props || []).some(p => p.type === 6 && p.name === 'open')
  assert(!staticOpen,
    '② 🔴 .think-box 上**没有**静态 `open`（原来那个硬编码的展开已去掉 —— 留着它 `:open` 的默认值就永远不起作用）')
  assert(/:open="thinkOpen\(m\)"/.test(propSource(el, 'bind', 'open') || ''),
    `② .think-box 的 :open 绑的是 thinkOpen(m)（实得 ${JSON.stringify(propSource(el, 'bind', 'open'))}）`)
  const sum = elementsOf(el).find(k => k.tag === 'summary')
  assert(/^@click="m\.thinkOpen = !thinkOpen\(m\)"$/.test(propSource(sum, 'on', 'click') || ''),
    `② 思考的 summary 上也是**取反**形态的 @click（实得 ${JSON.stringify(propSource(sum, 'on', 'click'))}）`)
  assert(!hasProp(el, 'on', 'click') && !hasProp(sum, 'on', 'toggle'),
    '② 🔴 思考那块的 @click 也不挂 <details>、summary 上更不许是 @toggle')
}
const ns = exactClass(tpl, 'think-n')
assert(ns.length === 1 && /^v-if="!thinkOpen\(m\)"$/.test(propSource(ns[0], 'if') || ''),
  `② 字数 span 只在**收起态**出现（\`v-if="!thinkOpen(m)"\`）——它的用途就是补上「折叠着 = 没人展开」时缺的那个量，生成中常显是噪音（实得 ${JSON.stringify(propSource(ns[0] || {}, 'if'))}）`)
assert(ns.length === 1 && /约/.test(JSON.stringify(ns[0].children)) && /字/.test(JSON.stringify(ns[0].children)),
  '② 收起态的思考行给的信号是**字数**（「约 N 字」）—— ⛔ 不给正文预览：思考里到处是被自己推翻的假设，截一段会被读成模型的结论')

// ══ ③ 样式侧 ═══════════════════════════════════════════════════════════════
const css = stripCss(fs.readFileSync(path.join(REPO, CSS), 'utf8'))
assert(/\.proc>summary\{[^}]*list-style:none/.test(css),
  '③ CSS 有 `.proc>summary{…list-style:none…}`（去掉浏览器自带的小三角）')
assert(/\.proc>summary::-webkit-details-marker\{display:none\}/.test(css),
  '③ CSS 有 `.proc>summary::-webkit-details-marker{display:none}`（WebKit 那份）')
assert(/\.proc>summary::before\{content:'▸'/.test(css),
  '③ CSS 有 `.proc>summary::before{content:\'▸\'}`（收起态的三角）')
assert(/\.proc\[open\]>summary::before\{content:'▾'\}/.test(css),
  '③ CSS 有 `.proc[open]>summary::before{content:\'▾\'}`（少了它则展开后仍显示 ▸）')
assert(/\.proc>summary::before\{content:'▸'[^}]*\}[\s\S]{0,200}?content:'▾'/.test(css)
  && !/\.proc>summary::before\{[^}]*transform:rotate/.test(css),
  '③ 三角走**换字符**（▸ → ▾），⛔ 不是 transform:rotate —— 与本仓 `.think-box` / `.tp-note` 同一套')
const headRule = /\.proc-head\{([^}]*)\}/.exec(css)
assert(!!headRule && /cursor:pointer/.test(headRule[1]),
  `③ 🔴 .proc-head 的 cursor 是 \`pointer\`（它现在挂在 <summary> 上、**真的可点了**；⛔ 别改回 default，那会让一个能点开的行看起来不可点）实得 ${JSON.stringify(headRule && headRule[1])}`)
const procRule = /(^|\})(\.proc\{[^}]*\})/m.exec(css)
assert(!!headRule && !/cursor:default/.test(headRule[1]),
  `③ 🔴 .proc-head **不再**是 \`cursor:default\`（它现在真的可点）实得 ${JSON.stringify(headRule && headRule[1])}`)
const procBodyCss = procRule ? procRule[2] : ''
assert(!/color-mix/.test(procBodyCss) && (procBodyCss.match(/background/g) || []).length === 1,
  `③ 🔴 .proc 的底色**仍然只有** var(--c-surface)（⛔ 不加第二处底色：混 4% accent 就把 11px 小字挤到 AA 以下，而对比度闸门抓不到 color-mix 出来的底）实得 ${JSON.stringify(procBodyCss)}`)
assert(!!procBodyCss && !/padding/.test(procBodyCss),
  '③ .proc 容器**自己不带 padding**（内边距在 >summary 与正文上 ⇒ 展开态与收起态缩进才对得齐，与 `.tp-note` 那条同因）')
const thinkN = /\.think-n\{([^}]*)\}/.exec(css)
assert(!!thinkN && /color:var\(/.test(thinkN[1]),
  `③ .think-n 的字色走 token（实得 ${JSON.stringify(thinkN && thinkN[1])}）`)

// ══ ④ 产物侧（线上跑的是 dist 里那份，不是源码）══════════════════════════════
const jsDir = path.join(DIST, 'js')
const bundles = fs.existsSync(jsDir) ? fs.readdirSync(jsDir).filter(f => /^index\..+\.js$/.test(f)) : []
assert(bundles.length === 1, `④ dist 里恰好一个 index.<hash>.js（实际：${bundles.join(', ') || '无'}）`)
// 🔴 按 **index.html 点名的那个文件**读，而不是按 readdir 第一个 —— 这样「改了源码忘了重建 /
//    改了引用名字」才会红（本仓 src/octoever/static 下那份 index.html 是真正的加载入口）。
const html = fs.readFileSync(path.join(DIST, 'index.html'), 'utf8')
const named = /\/agent-dist\/js\/(index\.[A-Za-z0-9_-]+\.js)/.exec(html)
assert(!!named, '④ dist/index.html 点名了一个 index.<hash>.js 产物')
let bundle = ''
if (named) {
  const p = path.join(DIST, 'js', named[1])
  assert(fs.existsSync(p), `④ index.html 点名的那个产物**存在**（${named[1]}）`)
  try { bundle = fs.readFileSync(p, 'utf8') } catch (e) { bundle = '' }
}
assert(bundle !== '' && !/class:"think-box",open:""/.test(bundle),
  '④ 🔴 产物读得到、且里面**没有**旧的「think-box + 静态 open」编译形态 ⇒ dist 与源码同批（改了源码忘了重建就会命中这一条）')
assert(bundle.includes('think-n'),
  '④ 🔴 产物里有本次新增的 `think-n` 标记 ⇒ 折叠改动真的进了线上那份（⛔ 只能挑**构建后逐字保留**的字面量：函数名会被压缩改名）')

// ── 收尾 ────────────────────────────────────────────────────────────────────
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
  process.exit(1)
}
console.log(`\n全部 ${ok.length} 条通过`)

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// ⚠️ 每条锚点必须**逐字唯一**（`mutate.js` 会挡「一次都没出现 / 出现 N 次」；
//    出现多次时它拒收 —— 那正是它存在的理由，见 `false-green-test-traps` 第 21 条）。
const MUTATIONS = [
  ['F1 三态判据收窄成 `!== null`（缺键的卡永远收起）', 'src/views/ChatView.vue',
   [['if (p.open != null) return p.open', 'if (p.open !== null) return p.open']],
   'procOpen 的三态判据是**宽松**的'],

  ['F2 失败的卡也跟着收起来（删掉 status 闸）', 'src/views/ChatView.vue',
   [["if (p.status !== 'ok') return true\n", '']],
   'procOpen：非 ok'],

  // ⚠️ F3~F6 + F21~F23 的锚都是 busy 那个 return 的**完整原文**（它是一行折成两行的长表达式，
  //    改任何一项都得从整行里摘 ⇒ 逐字照抄最不容易漂；⛔ 别图省事只写 `m.task`，那在文件里
  //    出现多次）。⚠️ **换行与缩进都是锚的一部分**（第二行 `\n    || (`）—— 2026-09-30 判据
  //    变长后折成两行，重排格式会让这一批**集体静默 no-op**（`--preflight` 就是为此存在的）。
  ['F3 busy 里删掉任务那一项（paused 那一帧被当终局收起）', 'src/views/ChatView.vue',
   [["return m.streaming || m.err\n    || (m.task ? !isTerminal(m.task.status) : !!m.unfinished)",
     'return m.streaming || m.err\n    || !!m.unfinished']],
   'busy 里的任务那一项是**卡的终态**'],

  ['F4 busy 里删掉 m.streaming（在飞也收起）', 'src/views/ChatView.vue',
   [["return m.streaming || m.err\n    || (m.task ? !isTerminal(m.task.status) : !!m.unfinished)",
     "return m.err\n    || (m.task ? !isTerminal(m.task.status) : !!m.unfinished)"]],
   'busy 里带 m.streaming'],

  ['F5 busy 里删掉 m.unfinished 那一支（没卡又没结论的那轮被收起）', 'src/views/ChatView.vue',
   [["return m.streaming || m.err\n    || (m.task ? !isTerminal(m.task.status) : !!m.unfinished)",
     "return m.streaming || m.err\n    || (m.task ? !isTerminal(m.task.status) : false)"]],
   '`m.unfinished` **只留在没有卡的那一支**'],

  ['F6 busy 里删掉 m.err（报错的那轮被收起）', 'src/views/ChatView.vue',
   [["return m.streaming || m.err\n    || (m.task ? !isTerminal(m.task.status) : !!m.unfinished)",
     "return m.streaming\n    || (m.task ? !isTerminal(m.task.status) : !!m.unfinished)"]],
   'busy 里带 m.err'],

  // 🔴 这一条是 2026-09-29 用户报障（「跑完还是展开状态」）的**原样复现**：只去掉终局闸、
  //    留下"有没有卡"的判据 ⇒ 任何走过一次暂停的轮次都永远展开。
  ['F21 busy 里的任务那一项去掉终局闸（走过一次暂停就永远展开）', 'src/views/ChatView.vue',
   [['(m.task ? !isTerminal(m.task.status) : !!m.unfinished)', 'm.task']],
   'busy 里的任务那一项是**卡的终态**'],

  // 🔴 这一条是 2026-09-30 用户报障（「处理超时，并没有折叠思考过程」）的**原样复现**：
  //    终局判据翻回「只有 completed 算完」⇒ 超时 / 触顶（服务端状态正是 completed）与
  //    failed 又永远展开。
  ['F22 终局判据翻回 `status !== \'completed\'`（超时 / 触顶 / 失败又永不折叠）',
   'src/views/ChatView.vue',
   [["!isTerminal(m.task.status)", "m.task.status !== 'completed'"]],
   'busy 里的任务那一项是**卡的终态**'],

  ['F23 不引 isTerminal（就地再抄一份状态名单的开端）', 'src/views/ChatView.vue',
   [["import { useAppStore, isTerminal } from '../stores/app.js'",
     "import { useAppStore } from '../stores/app.js'"]],
   '是**从 `stores/app.js` 引入的**'],

  ['F7 thinkOpen 也收窄成 `!== null`', 'src/views/ChatView.vue',
   [['if (m.thinkOpen != null) return m.thinkOpen', 'if (m.thinkOpen !== null) return m.thinkOpen']],
   'thinkOpen 也是**宽松**三态'],

  ['F8 点击去掉取反（第一次点被吞）', 'src/views/ChatView.vue',
   [['@click="p.open = !procOpen(m, p)"', '@click="p.open = procOpen(m, p)"']],
   'summary 上的 @click 是**取反**形态'],

  ['F9 改回 `@toggle` 记意图（挂载即钉死三态）', 'src/views/ChatView.vue',
   [['<summary class="proc-head" @click="p.open = !procOpen(m, p)">',
     '<summary class="proc-head" @toggle="p.open = !procOpen(m, p)">']],
   '没有 @toggle'],

  ['F10 把 @click 从 <summary> 挪到 <details>（点 args 也收卡）', 'src/views/ChatView.vue',
   [['<details v-for="p in m.procs" :key="p.idx" class="proc" :open="procOpen(m, p)">',
     '<details v-for="p in m.procs" :key="p.idx" class="proc" :open="procOpen(m, p)" @click="p.open = !procOpen(m, p)">'],
    ['<summary class="proc-head" @click="p.open = !procOpen(m, p)">', '<summary class="proc-head">']],
   '@click **不**挂在 .proc'],

  // ⚠️ 配对标签必须**一起**改（只改开标签会让模板编译报错 ⇒ 红的会是"模板编译无错"，
  //    而那条不是这条变异点名要证明的东西）。锚带上下文才逐字唯一（`</details>` 多处）。
  ['F11 .proc 退回 <div>（CSS 子选择器全静默不匹配）', 'src/views/ChatView.vue',
   [['<details v-for="p in m.procs" :key="p.idx" class="proc" :open="procOpen(m, p)">',
     '<div v-for="p in m.procs" :key="p.idx" class="proc" :open="procOpen(m, p)">'],
    ['</details>\n\n            <div v-if="m.answer || m.streaming" class="answer"',
     '</div>\n\n            <div v-if="m.answer || m.streaming" class="answer"']],
   '.proc **本身**是 <details>'],

  ['F12 .proc 的 :open 退回静态 open（功能整体失效）', 'src/views/ChatView.vue',
   [['<details v-for="p in m.procs" :key="p.idx" class="proc" :open="procOpen(m, p)">',
     '<details v-for="p in m.procs" :key="p.idx" class="proc" open>']],
   '.proc 的 :open 绑的是 procOpen'],

  ['F13 思考那块退回静态 open', 'src/views/ChatView.vue',
   [['<details v-if="m.thinking" class="think-box" :open="thinkOpen(m)">',
     '<details v-if="m.thinking" class="think-box" open>']],
   '上**没有**静态 `open`'],

  ['F14 字数 span 去掉收起态闸（生成中也常显）', 'src/views/ChatView.vue',
   [['<span v-if="!thinkOpen(m)" class="think-n">约 {{ m.thinking.length }} 字</span>',
     '<span class="think-n">约 {{ m.thinking.length }} 字</span>']],
   '字数 span 只在**收起态**出现'],

  // ⚠️ 锚**只取到 `;` 为止**，⛔ 别在 `'▸'` 后面补 `}`：那条规则紧接着 `;font-size:11px…`，
  //    `}` 在很后面 ⇒ 写成 `…content:'▸'}` 会变成**一次都没出现**（`mutate.js` 拒收）。
  //    ⛔ 也别写成 `.proc[open]>summary::before` —— 那是**另一条**规则，同样报「一次都没出现」。
  ['F15 CSS 的子选择器改成后代选择器（静默不匹配）', '../src/octoever/static/css/agent.css',
   [[".proc>summary::before{content:'▸';", ".proc summary::before{content:'▸';"]],
   "`.proc>summary::before{content:'▸'}`"],

  ['F16 CSS 删掉 ▾ 那一档（展开后仍是 ▸）', '../src/octoever/static/css/agent.css',
   [['.proc[open]>summary::before{content:\'▾\'}', '']],
   "`.proc[open]>summary::before{content:'▾'}`"],

  ['F17 CSS 三角改用 transform:rotate', '../src/octoever/static/css/agent.css',
   [['.proc>summary::before{content:\'▸\';font-size:11px;color:var(--c-text-muted);flex-shrink:0}',
     '.proc>summary::before{content:\'▸\';transform:rotate(0);font-size:11px;color:var(--c-text-muted);flex-shrink:0}'],
    ['.proc[open]>summary::before{content:\'▾\'}', '.proc[open]>summary::before{transform:rotate(90deg)}']],
   '三角走**换字符**'],

  // ⚠️ 不能只锚 `cursor:pointer}`：`.ext-sk-check` 那条规则体结尾**逐字相同** ⇒ 会被拒收
  //    （「出现了 2 次（改的是哪一处？）」，`false-green-test-traps` 第 21 条）。
  ['F18 CSS .proc-head 改回 cursor:default', '../src/octoever/static/css/agent.css',
   [['cursor:pointer}\n.proc>summary{', 'cursor:default}\n.proc>summary{']],
   '的 cursor 是 `pointer`'],

  ['F19 CSS 给 .proc 添一处底色（第 22 条陷阱）', '../src/octoever/static/css/agent.css',
   [['.proc{background:var(--c-surface);border:1px solid var(--c-border)',
     '.proc{background:color-mix(in srgb,var(--c-accent) 4%,var(--c-surface));border:1px solid var(--c-border)']],
   '的底色**仍然只有** var(--c-surface)'],

  ['F20 产物：改掉 index.html 里的产物引用（模拟"改了源码忘了重建"）',
   '../src/octoever/static/agent-dist/index.html',
   [['src="/agent-dist/js/index.', 'src="/agent-dist/js/index.NOPE-']],
   'index.html 点名的那个产物**存在**'],
]
