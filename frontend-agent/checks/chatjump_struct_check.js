/* 对话屏「回到最新」那颗按钮 + **有条件的**贴底滚动（2026-10-05）。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = SFC AST + CSS 文本 + 产物 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 用户要的是什么
 *
 * 「聊天区域，如果往上浏览的话，需要有一个按钮可以一键切到最新聊天信息，
 *   你可以学习下 nl2sql 首页里面的按钮。最下面时是不展示的，只有往上挡住了
 *   最新消息时才出现」。
 * 学习对象 = `src/octoever/static/js/app.js:910` 的 `<scroll-bottom-fab>`
 * （`css/app.css:182` 是它那套圆钮 + `::after` 箭头）。
 *
 * ## 🔴🔴 本文件要守的第一件事：`scrollToEnd()` 必须是**有条件的**
 *
 * 改之前它是**无条件** `el.scrollTop = el.scrollHeight` —— 那样「往上翻看历史」
 * 根本做不成（下一个 token 一到就被拽回底），那颗按钮也就没有存在的余地。
 * ⇒ **它一旦被改回无条件贴底，整套功能静默失效**：界面上只是「按钮怎么不出现」
 * （因为 `showJump` 也就永远没机会被置位）。这是本文件存在的首要理由。
 *
 * ⚠️ 判据读的必须是 `lastDist`（**上一次 scroll 事件**测到的距底距离），
 * ⛔ 不能**当场**再量一次 —— 这是本节最贵的一条：绝大多数调用发生在内容刚变多
 * **之后**，当场量到的是「变高之后」的距离（恒≈0）⇒ 永远贴底，正是要修掉的那个
 * 行为。而写成当场测量，代码看着**完全合理**、界面也「能用」，只是按钮永不出现。
 *
 * ## 另外三条各自会静默坏掉的形状
 *
 * 1. 🔴 **按钮挂错层**（它是 `position:absolute`）：挂进 `.msg-list`（滚动容器）
 *    会跟着内容一起滚走；而没有 `.msg-area` 这层 `position:relative` 则会一路上溯
 *    到 `.chat-wrap` ⇒ 画在**整个对话区**正中（`.with-trace` 分栏时正落在过程面板上）。
 * 2. 🔴 **量错了距离**：`onListScroll` 里若写成 `el.scrollTop` 而不是
 *    `scrollHeight - scrollTop - clientHeight`，判据就变成「滚过多少」⇒ 按钮
 *    **在底部时出现、翻上去时消失**，与要求**正好相反**。两边都是「有个按钮在那儿
 *    亮一下」，肉眼极难发现。
 * 3. 🔴 **点完不归零**：`jumpToLatest` 必须落 `lastDist = 0`。漏掉它，用户点回去
 *    之后模型再吐字就又被留在半路（症状是「点了没用」）。
 *
 * ⚠️ 断言前**必须剥注释**：ChatView.vue 与 agent.css 的注释里逐字写着 `scrollToEnd` /
 * `lastDist` / `jump-latest` 这些词（三者互为解释）⇒ 不剥就是满分自欺（第 25 条假绿
 * 陷阱的形状）。脚本侧用 babel 给的 `ast.comments` 偏移**等长填空**（保留换行 ⇒ 偏移
 * 不变，可继续用同一份 AST 切函数）；CSS 侧剥 `/* * /`；模板侧走 AST，天然没有注释。
 *
 * ⚠️ 判据是**真文件**（⛔ 无 argv 覆盖开关）。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const ELEM = 1
const CHAT = 'src/views/ChatView.vue'
// ⚠️ 相对**仓根**（下面 `path.join(REPO, CSS)` 用），⛔ 别跟 MUTATIONS 的 `target` 混了
//    —— 那些是相对 `frontend-agent/`（`mutate.js` 的 ROOT），要带 `../`。
const CSS = 'src/octoever/static/css/agent.css'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = node[k]
    if (Array.isArray(v)) v.forEach(n => walk(n, fn))
    else if (v) walk(v, fn)
  }
}

/** 直接会渲染成**子元素**的那些（剥掉 `v-if` / `v-for` 的结构包装层）。 */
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

/** 绑定属性的**原文**（`loc.source` 是整条指令，如 `v-show="showJump"`）。
 *  ⚠️ 指令的 `name` 去掉了 `v-` / `:` / `@` 前缀（`@click` ⇒ name `'on'` + arg `click`）。 */
function propSource(node, name, argName) {
  const p = (node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}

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
 *  `export default { setup() { … } }` 里 ⇒ 只扫 `program.body` 是一个都取不到的。 */
function fnSource(name) {
  let out = null
  ;(function scan(n) {
    if (!n || typeof n !== 'object' || out) return
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) { out = code.slice(n.start, n.end); return }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      scan(n[k])
      if (out) return
    }
  })(jsAst)
  return out
}
const flat = s => (s || '').replace(/\s+/g, ' ')

const NAMES = ['scrollToEnd', 'onListScroll', 'jumpToLatest', 'resetScrollAnchor']
const missing = NAMES.filter(n => !fnSource(n))
// ⚠️ 阳性对照：取不到时下面整段会**静默跳过**（本仓栽过的那种"全绿的空洞"）。
assert(missing.length === 0,
  `① 取到 ${NAMES.join(' / ')} 四个函数声明（阳性对照：取不到时下面整段会静默跳过）`
  + (missing.length ? ` —— 缺 ${missing.join('、')}` : ''))

/* 🔴🔴 **本文件最贵的一条**：`scrollToEnd` 的判据里必须有 `lastDist`。
   写成无条件贴底（或当场重量一次），按钮就永远不出现，而界面看着只是"没做出来"。 */
assert(/const stick = force \|\| lastDist == null \|\| lastDist <= JUMP_NEAR/.test(flat(fnSource('scrollToEnd'))),
  '① 🔴🔴 `scrollToEnd` 的贴底判据**读的是 `lastDist`**（上一次 scroll 事件测到的距底距离）'
  + '且 `force || lastDist == null || <= JUMP_NEAR` —— 退回无条件贴底 / 改成当场测量'
  + '都会让那颗按钮**永远不出现**，而界面看着完全正常')

assert(/el\.scrollHeight - el\.scrollTop - el\.clientHeight/.test(flat(fnSource('onListScroll')))
  && /lastDist = d/.test(flat(fnSource('onListScroll')))
  && /showJump\.value = d > JUMP_NEAR/.test(flat(fnSource('onListScroll'))),
  '① 🔴 `onListScroll` 量的是**距底部**（`scrollHeight - scrollTop - clientHeight`）'
  + '并据此置 `showJump` —— 改成 `scrollTop` 就变成"滚过多少"，按钮会**在底部出现、'
  + '翻上去消失**，与要求正好相反')

assert(/lastDist = 0/.test(flat(fnSource('jumpToLatest'))),
  '① 🔴 `jumpToLatest` 落 `lastDist = 0`（点完重新贴底）—— 漏了它，用户点回去之后'
  + '模型再吐字又被留在半路，症状是「点了没用」')

assert(/lastDist = null/.test(flat(fnSource('resetScrollAnchor'))),
  '① `resetScrollAnchor` 把锚点清零（`lastDist = null`）—— 它是"换线程后第一个气泡'
  + '不跟着滚到底"那条的守卫')

/* 🆕 2026-10-05：**2 处调用 → 3 处** —— 会话列表的「切换线程」是第三个
   （`onPickConversation`；它同时接管了「删掉当前线程」，见那边注释）。
   ⚠️ 计数是**带注释剔除**的（`blankRanges(script, jsAst.comments)`）⇒ 注释里写
   `resetScrollAnchor()` 不计入，别为了避开计数去改注释措辞。 */
const resets = (code.match(/resetScrollAnchor\(\)/g) || []).length
assert(resets === 4,
  `① 🔴 \`resetScrollAnchor()\` 共 **4 处**（定义 1 + 调用 3：\`reloadFromServer\`、`
  + `「新建对话」、\`onPickConversation\`）—— 漏掉任何一个调用点，上一个线程里`
  + `"翻到半路"的距离会留到新线程上，表现是新线程第一个气泡不滚到底`
  + `（看着像"发出去没反应"）（实得 ${resets}）`)

/* 负断言：滚动监听**必须**走模板上的 `@scroll.passive`。
   ⛔ 别在脚本里手写 `addEventListener('scroll', …)` —— 那只会在 `onBeforeUnmount`
   多一处必须记得摘掉的监听（本文件的邻居 `stopPresence` 正为同类问题吃过一次亏）。 */
assert(!/addEventListener\(\s*['"]scroll['"]/.test(code),
  '① 🔴 脚本里**没有**手写 `addEventListener(\'scroll\', …)` —— 滚动监听只走模板的 '
  + '`@scroll.passive`（Vue 负责卸载；手写就要多背一处"卸载后还在跑"的静默泄漏）')

// ══ ② 模板侧 ═══════════════════════════════════════════════════════════════
const tr = sfc.compileTemplate({ source: descriptor.template.content, filename: CHAT, id: 'c' })
assert(!(tr.errors && tr.errors.length),
  '② 模板编译无错' + (tr.errors && tr.errors.length ? ' —— ' + tr.errors[0].message : ''))
/* 🔴 结构化断言用 **`descriptor.template.ast`（transform 之前那份）**，⛔ 不是 `tr.ast`：
   `compileTemplate` 的输出里 `v-if` 会把元素包成 type 9 的 IF 节点、元素自己**不再带
   `v-if` 属性** ⇒ `propSource(el,'if')` 只会拿到 `null`，而那种失败看起来就像
   "模板里没写 v-if"。`tr` 只留着跑"模板编译无错"那一条。 */
const tpl = descriptor.template.ast

const areas = exactClass(tpl, 'msg-area')
assert(areas.length === 1, `② 找到唯一的 .msg-area（定位上下文，找到 ${areas.length}）`)
const areaKids = areas.length === 1 ? elementsOf(areas[0]) : []

const lists = exactClass(tpl, 'msg-list')
assert(lists.length === 1 && areaKids.includes(lists[0]),
  `② 🔴 .msg-list 是 .msg-area 的**直接子元素**（找到 .msg-list ${lists.length} 个；`
  + `它不在 .msg-area 里 ⇒ 少了定位上下文）`)

const fabs = exactClass(tpl, 'jump-latest')
assert(fabs.length === 1 && fabs[0].tag === 'button' && areaKids.includes(fabs[0]),
  `② 🔴 「回到最新」是 <button>、且是 .msg-area 的**直接子元素** —— ⛔ 不是 .msg-list 的`
  + `孩子（那是滚动容器，\`position:absolute\` 在里面会跟着内容滚走）`
  + `（找到 ${fabs.length} 个${fabs.length ? '，标签 ' + fabs[0].tag : ''}）`)

assert(fabs.length === 1 && /^v-show="showJump"$/.test(propSource(fabs[0], 'show') || ''),
  '② 🔴 那颗按钮的显隐绑在 `v-show="showJump"` 上（⛔ 不是常显、也不是绑别的量）')

assert(fabs.length === 1 && /^@click="jumpToLatest"$/.test(propSource(fabs[0], 'on', 'click') || ''),
  '② 🔴 那颗按钮的点击绑在 `@click="jumpToLatest"` 上')

assert(lists.length === 1 && /^@scroll\.passive="onListScroll"$/.test(propSource(lists[0], 'on', 'scroll') || ''),
  '② 🔴 .msg-list 的滚动绑在 `@scroll.passive="onListScroll"` 上'
  + `（实得 ${JSON.stringify(propSource(lists.length === 1 ? lists[0] : {}, 'on', 'scroll'))}）`)

// ══ ③ CSS 侧 ═══════════════════════════════════════════════════════════════
const cssNoCmt = fs.readFileSync(path.join(REPO, CSS), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')

const areaRule = /\.msg-area\{([^}]*)\}/.exec(cssNoCmt)
assert(!!areaRule && /position:relative/.test(areaRule[1]),
  '③ 🔴 `.msg-area` 是 `position:relative`（那颗绝对定位按钮的定位上下文；'
  + '少了它，按钮一路上溯到 `.chat-wrap` ⇒ 画在整个对话区正中）')

const fabRule = /\.jump-latest\{([^}]*)\}/.exec(cssNoCmt)
assert(!!fabRule && /position:absolute/.test(fabRule[1]) && !/position:fixed/.test(fabRule[1]),
  '③ 🔴 `.jump-latest` 是 `position:absolute`、⛔ **不是** `fixed` —— 这一屏有 '
  + '`.with-trace` 分栏，`fixed + left:50%`（NL2SQL 那边就是那么写的）会画到**整个窗口**'
  + '的中线，分栏时正落在过程面板边上')

const arrowRule = /\.jl-circle::after\{([^}]*)\}/.exec(cssNoCmt)
assert(!!arrowRule && /border-right/.test(arrowRule[1]) && /border-bottom/.test(arrowRule[1])
  && /rotate\(45deg\)/.test(arrowRule[1]),
  '③ 箭头是 `.jl-circle::after` 两条边框转 45° 画的（⛔ 不是图标键：`Icons` 那套有'
  + '「逐字同形 + 一键一义」的契约，为这一枚添键不划算）')

assert(!!fabRule && /z-index:/.test(fabRule[1]),
  '③ `.jump-latest` 写明了 `z-index`（浮在消息之上；与 `.trace-toggle` 同层，两者不同位）')

// ══ ④ 产物 ═════════════════════════════════════════════════════════════════
let bundle = ''
try {
  const html = fs.readFileSync(path.join(DIST, 'index.html'), 'utf8')
  const m = /src="\/agent-dist\/js\/([^"]+)"/.exec(html)
  if (m) bundle = fs.readFileSync(path.join(DIST, 'js', m[1]), 'utf8')
} catch (e) { bundle = '' }
assert(bundle.includes('jump-latest'),
  '④ 🔴 产物读得到、且里面有 `jump-latest`（静态 class 在模板里编译成字面量、'
  + '构建后逐字保留）⇒ dist 与源码**同批**（改了源码忘了重建就会命中这一条）')

// ══ ⑤ NL2SQL 首页那颗同款（`static/` 手写页，⛔ 无构建）═══════════════════════
/* 🔴 **同一个 bug 的另一处**，2026-10-05 用户报的：「nl2sql 那个不太对……如果左右两侧
   折叠或展开之后，这个按钮并没有居中」。那边写的是 `position:fixed; left:50%` ⇒ 居中基准是
   **视口**，而两侧栏一收一放（`#sidebar.closed{width:0}` / `#rightbar.closed{margin-right:-w}`）
   内容区就挪了 ⇒ 按钮永远偏在视口正中。
   ‣ 修法 = 挂到 `#main`（`left:50%` 量的就是**内容列自己的宽**），全靠 CSS，零 JS 偏移量 ——
     收起 / 展开 / 拖拽改宽 / 窄屏浮层四种情形一次性全对。
   ⚠️ `bottom:130px` 逐像素没动：`#app-body` 的下边就是视口下边（它后面只有
     `toast-container` / `er-modal`，都不占流内高度）⇒ 从 `#main` 底边往上 130px 与从视口
     底边往上 130px **同高**。⛔ 别把这条算成"顺手挪了下位置"。 */
const NL_HTML = 'src/octoever/static/index.html'
const NL_CSS = 'src/octoever/static/css/app.css'
const nlHtml = fs.readFileSync(path.join(REPO, NL_HTML), 'utf8')
const nlCss = fs.readFileSync(path.join(REPO, NL_CSS), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')

const mainRule = /#main \{([^}]*)\}/.exec(nlCss)
assert(!!mainRule && /position:relative/.test(mainRule[1]),
  '⑤ 🔴 NL2SQL 的 `#main` 是 `position:relative`（那颗按钮的定位上下文）—— 少了它，'
  + '按钮一路上溯到 `#app-body`（它已是 relative）⇒ 又回到"按整个 `#app-body` 居中"，'
  + '而 `#app-body` 是**含两侧栏**的 ⇒ 一收一放又不居中了')

const nlFabRule = /\.scroll-bottom-fab\s*\{([^}]*)\}/.exec(nlCss)
assert(!!nlFabRule && /position:absolute/.test(nlFabRule[1]) && !/position:fixed/.test(nlFabRule[1]),
  '⑤ 🔴 NL2SQL 那颗是 `position:absolute`、⛔ **不是** `fixed` —— `fixed` 的居中基准是'
  + '**视口**，左侧栏 230px + 右栏 290px 一收一放内容区就挪，按钮永远偏在视口正中'
  + '（用户 2026-10-05 报的原文：「如果左右两侧折叠或展开之后，这个按钮并没有居中」）')

const FAB_TAG = '<scroll-bottom-fab></scroll-bottom-fab>'
/* ⚠️ **先剥 HTML 注释**：那段"为什么挂到 `#main`"的解释**就写在 `</div>` 与这颗按钮之间**
   ⇒ 不剥的话下面这条正则恒假，而它看起来像"按钮挂错地方了"（[[false-green-test-traps]]
   第 25 条那一族：注释里逐字写着判据要找的词）。 */
const nlClean = nlHtml.replace(/<!--[\s\S]*?-->/g, '')
/* 🔴 判"直接子元素"要**看祖先链**，⛔ 别看"它前后挨着谁"。
   原判据是 `</div>\s*<scroll-bottom-fab>…<query-controls>`（位置代理）：任何新加的
   兄弟浮层都会把它挤红 —— 2026-10-25 悬停问句条就是这样（结构没坏，红得冤枉）。
   ⚠️ 而**放宽成"`</div>` 后面还允许夹别的标签"是更坏的一条**：J15 把那颗按钮挪进
   `#chat` 里，内层 `</template>\n</div>` 正好也满足"`</div>` + 别的标签" ⇒ 变异
   **焊成绿**、真错却看不见（[[false-green-test-traps]] 第 39 条那一族）。
   ⇒ 扫一遍标签栈取它那一刻的祖先链：末位必须是 `#main`、且链里⛔ 不能有 `#chat`。 */
const VOID_TAGS = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
  'link', 'meta', 'param', 'source', 'track', 'wbr'])
function ancestryAt(html, idx) {
  const stack = []
  const re = /<(\/?)([a-zA-Z][\w-]*)([^>]*)>/g
  let m
  while ((m = re.exec(html)) !== null && m.index < idx) {
    const [, closing, tag, rest] = m
    if (closing) { stack.pop(); continue }
    if (VOID_TAGS.has(tag.toLowerCase()) || rest.trimEnd().endsWith('/')) continue
    const id = /(?:^|\s)id="([^"]+)"/.exec(rest)
    stack.push(id ? `#${id[1]}` : tag.toLowerCase())
  }
  return stack
}
const fabAt = nlClean.indexOf(FAB_TAG)
const fabAnc = ancestryAt(nlClean, fabAt)
assert(fabAt > -1 && nlClean.indexOf(FAB_TAG, fabAt + 1) === -1
  && fabAnc.includes('#main') && !fabAnc.includes('#chat'),
  '⑤ 🔴 NL2SQL 的 `<scroll-bottom-fab>` 恰好一处、且是 `#main` 的**直接子元素**'
  + `（祖先链实得 ${JSON.stringify(fabAnc)}）—— ⛔ 别放回 \`#chat\` `
  + '里面：那是滚动容器（`overflow-y:auto`），绝对定位的子元素会跟着消息一起滚走')

// ══ ⑥ 🆕 悬停问句条（2026-10-07）═════════════════════════════════════════════
/* 用户报的原话：「有时候回答内容一旦很长，用户问题我得往上不停去找。……不停往上滑时，
   用户问题也会不停变化；如果当前回复内容所对应的用户问题在同一页面，则不需要。」
   ⇒ 往上滚时把**当前正在读的那一段**对应的问句钉在消息区上沿。

   🔴 这一节守的是**唯一那个静默失败点**：判据取错了那一头。
   取「最靠上那条可见的」或「离中间最近那条」，条上的字会在"你还没读到下一问"时就换掉
   —— 而 build 全绿、其余检查全绿、界面看着**有理有据**（字确实换成了某一个问句，
   只是换早了）。这与 ① 里那条"按钮在底部出现、翻上去消失"是同一族：错得**看着对**。
   ⚠️ 与「回到最新」共用 `onListScroll`（同一趟量的是同一个滚动位置），⛔ 别另起一个监听。 */
const pinSrc = flat(fnSource('syncPinnedQ'))
assert(!!pinSrc && /querySelectorAll\('\.msg\.user'\)/.test(pinSrc)
  && /\.bottom > box\.top \+ 1\)/.test(pinSrc) && /dataset\.mi/.test(pinSrc),
  '⑥ 🔴 悬停问句条取的是**最后一条已经完全越过上沿的用户气泡**（`.msg.user` 的 `bottom` 高于容器顶'
  + ' ⇒ `break`，取它的 `data-mi`）—— ⛔ 不是"最靠上那条可见的"、⛔ 不是"离中间最近那条"：'
  + '用户正读一段长回答时，下一条问句往往刚露个头（那个回答一个字还没读），按那两条口径'
  + '会把沿上的字换成**你还没读到的那一问**，而界面看着完全正常')

/* 🔴🆕 2026-10-07 二次：**问题还看得见时，一条都不钉**。
   （用户第二句：「如果当前页面问题和回答都在同一页面下，都能看得到，其实就不需要展示
   对应问题了啊。我主要是回答内容过长时，当前页面只能看到回答内容看不到问题时才需要展示」）
   —— 它其实就是用户第一句里那半句「**如果当前回复内容所对应的用户问题在同一页面，
   则不需要**」，第一版只做了前半段。

   静默的坏形状（多轮、坐在底部）：视口里 `Q3 + A3` 都在，条上却钉着**更早的 Q2**
   —— 它确实"最后一条越过上沿"，而用户正在读的那一段对应的是 Q3。用户看到的是一句
   与自己眼前内容无关的问句，只会当成"这条怎么老是在"。
   ⚠️ 判"还看得见"必须**两个边都读**：只有 `bottom > top`（= 越过上沿）不够 ——
   一条**在视口下方还没滚到**的问句也满足它。少了 `top < 视口底` 这半边，
   读 A2 中段时（Q2 在上、Q3 在下）条会**整个不出现**，而那正是用户要它出现的时候。 */
assert(/\.top < box\.bottom\)\s*mi = -1/.test(pinSrc),
  '⑥ 🔴🆕 **视口里还看得见的问句 ⇒ 一条都不钉**（`if (r.top < box.bottom) mi = -1`）—— '
  + '少了它，多轮对话坐在底部时（`Q3 + A3` 都在眼前）条上钉的是**更早的 Q2**：'
  + '用户看到一句与自己眼前内容无关的问句，只会当成"这条怎么老是在"；'
  + '⚠️ 而少了**上沿那半边**（`bottom > box.top`）就会反过来 —— 一条还在视口下方的问句'
  + '也被算成"露头了"，读 A2 中段时条**整个不出现**（那正是要它出现的时候）。'
  + '变异见 J16。')

assert(/syncPinnedQ\(el\)/.test(flat(fnSource('onListScroll'))),
  '⑥ 🔴 `onListScroll` 里真的调了 `syncPinnedQ(el)`（与 `showJump` 同一趟，读同一份滚动位置）'
  + '—— 漏掉它，沿上那条**永远不出现**，而屏上一切正常（表现成"这个功能没做"）')

assert(/pinnedQ\.value = ''/.test(flat(fnSource('resetScrollAnchor'))),
  '⑥ 🔴 换线程 / 重载时 `resetScrollAnchor` 把沿上那句清掉 —— 不清的话，新线程**没滚动过**'
  + '（没有 scroll 事件）⇒ 条上留着**上一个会话的问句**，而它的下标已指向新线程的另一条消息'
  + '（点一下跳到不相干的地方）')

const pins = exactClass(tpl, 'pinned-q')
assert(pins.length === 1 && pins[0].tag === 'button' && areaKids.includes(pins[0]),
  `⑥ 🔴 悬停问句条是 <button>、且是 .msg-area 的**直接子元素** —— ⛔ 不是 .msg-list 的`
  + `孩子（那是滚动容器，绝对定位在里面会跟着内容滚走）（找到 ${pins.length} 个`
  + `${pins.length ? '，标签 ' + pins[0].tag : ''}）`)

assert(pins.length === 1 && /^v-show="pinnedQ"$/.test(propSource(pins[0], 'show') || ''),
  '⑥ 🔴 它的显隐绑在 `v-show="pinnedQ"` 上（⛔ 不是常显；⛔ 也**不是 `v-if`**：'
  + '滚动中它会反复出现/消失，`v-if` 每次都要插一节 DOM ⇒ 上沿的高度在挂卸之间跳，'
  + '而用户正在读的字会跟着抖）')

assert(pins.length === 1 && /^@click="jumpToQuestion"$/.test(propSource(pins[0], 'on', 'click') || ''),
  '⑥ 点它回到那一问（绑 `jumpToQuestion`，走既有 `locateTurn`：居中 + 闪一下）')

const pinRule = /\.pinned-q\{([^}]*)\}/.exec(cssNoCmt)
assert(!!pinRule && /position:absolute/.test(pinRule[1]) && !/position:fixed/.test(pinRule[1])
  && /top:0/.test(pinRule[1]),
  '⑥ 🔴 `.pinned-q` 是 `position:absolute` + `top:0`（钉在消息区上沿）、⛔ **不是** `fixed` —— '
  + '这一屏有 `.with-trace` 分栏，`fixed` 的基准是**视口**（同 `.jump-latest` 那条）')

const pqText = /\.pinned-q \.pq-text\{([^}]*)\}/.exec(cssNoCmt)
assert(!!pqText && /white-space:nowrap/.test(pqText[1]) && /text-overflow:ellipsis/.test(pqText[1]),
  '⑥ 🔴 条上那句是**单行 + 省略号**（`white-space:nowrap` + `text-overflow:ellipsis`）—— '
  + '少了 `nowrap`，一句长问句会换行成两行，把消息区上沿顶开一条**半屏高的条**'
  + '（它本来就只是个路标，全文走 `title`）')

// ── 收尾 ────────────────────────────────────────────────────────────────────
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
  process.exit(1)
}
console.log(`\n全部 ${ok.length} 条通过`)

// ── 变异数据：`checks/mutate.js` 读它（⛔ 不 require 本文件）───────────────────
/* ⚠️ 每条改的都是**"看起来更省事 / 更顺手的那一版"**，⛔ 不是"明显坏掉"。
   共同症状：build 全绿、其余检查全绿、界面上只是"那颗按钮不出现"或"点了没反应"。
   ⚠️ 锚串一律带足前后缀 —— 只写尾缀会打到别的规则上，而目标判据**照样红**
   （第 21 条陷阱，`false-green-test-traps`）。 */
const MUTATIONS = [
  ['J1 那层定位上下文改了名（按钮一路上溯到 .chat-wrap，分栏时落在过程面板上）',
   'src/views/ChatView.vue',
   [['<div class="msg-area">', '<div class="msg-area-x">']],
   '找到唯一的 .msg-area'],

  ['J2 按钮挪进 .msg-list（跟着内容一起滚走）',
   'src/views/ChatView.vue',
   [['        <button v-show="showJump" class="jump-latest" @click="jumpToLatest" title="回到最新">',
     '        <button v-show="showJump" class="jump-latest-x" @click="jumpToLatest" title="回到最新">']],
   '是 <button>、且是 .msg-area 的**直接子元素**'],

  ['J3 按钮改常显（"到底了也挂着"，一颗永远在那儿的按钮）',
   'src/views/ChatView.vue',
   [['v-show="showJump" class="jump-latest"', 'v-show="true" class="jump-latest"']],
   '显隐绑在 `v-show="showJump"` 上'],

  ['J4 滚动监听退回手写 addEventListener（卸载分支全靠人记得）',
   'src/views/ChatView.vue',
   [['function onListScroll() {', "document.addEventListener('scroll', () => {})\nfunction onListScroll() {"]],
   '没有**手写 `addEventListener'],

  ['J5 🔴 贴底判据退回无条件（整套功能静默失效：按钮永不出现）',
   'src/views/ChatView.vue',
   [['const stick = force || lastDist == null || lastDist <= JUMP_NEAR', 'const stick = true']],
   '的贴底判据**读的是 `lastDist`**'],

  ['J6 🔴 距底距离改成 scrollTop（按钮在底部出现、翻上去消失，与要求正好相反）',
   'src/views/ChatView.vue',
   [['  const d = el.scrollHeight - el.scrollTop - el.clientHeight', '  const d = el.scrollTop']],
   '量的是**距底部**'],

  ['J7 点完不归零（"点了没用"：下一个 token 又被留在半路）',
   'src/views/ChatView.vue',
   [['  lastDist = 0\n  showJump.value = false\n  el.scrollTo(', '  showJump.value = false\n  el.scrollTo(']],
   '落 `lastDist = 0`'],

  ['J8 换线程时忘了清锚点（新线程第一个气泡不滚到底）',
   'src/views/ChatView.vue',
   [['messages.value = restore(turns); resetScrollAnchor(); return true',
     'messages.value = restore(turns); return true']],
   '`resetScrollAnchor()` 共 **4 处**'],

  ['J9 少了定位上下文（同 J1，但改的是 CSS 那一半）',
   '../src/octoever/static/css/agent.css',
   [['.msg-area{position:relative;', '.msg-area{']],
   '`.msg-area` 是 `position:relative`'],

  ['J10 `.jump-latest` 换成 fixed（分栏时画到整个窗口的中线）',
   '../src/octoever/static/css/agent.css',
   [['.jump-latest{position:absolute;', '.jump-latest{position:fixed;']],
   '是 `position:absolute`、⛔ **不是** `fixed`'],

  ['J11 箭头那两条边框没了（圆钮变成一个空点，看不出"往下去"）',
   '../src/octoever/static/css/agent.css',
   [["content:'';display:block;width:8px;height:8px;margin-top:-3px;border-right:2px solid currentColor;border-bottom:2px solid currentColor;transform:rotate(45deg)",
     "content:'';display:block;width:8px;height:8px;background:currentColor"]],
   '两条边框转 45°'],

  ['J12 产物：改掉 index.html 里的产物引用（模拟"改了源码忘了重建"）',
   '../src/octoever/static/agent-dist/index.html',
   [['src="/agent-dist/js/index.', 'src="/agent-dist/js/index.NOPE-']],
   '里面有 `jump-latest`'],

  ['J13 NL2SQL · `#main` 的 `position:relative` 没了（按钮又按整个 `#app-body` 居中）',
   '../src/octoever/static/css/app.css',
   [['#main { position:relative; flex:1;', '#main { flex:1;']],
   'NL2SQL 的 `#main` 是 `position:relative`'],

  ['J14 🔴 NL2SQL · 那颗按钮退回 `fixed`（就是用户报的那个"没居中"）',
   '../src/octoever/static/css/app.css',
   [['.scroll-bottom-fab { position:absolute;', '.scroll-bottom-fab { position:fixed;']],
   '那颗是 `position:absolute`、⛔ **不是** `fixed`'],

  /* 🔴🆕 2026-10-07 二次：J16/J17 的**原文锚点**随这次判据收口一起换了
     （源码从 `top` 变量换成 `box`、并多了一层"还看得见就不钉"）—— ⛔ 别照旧版改回去。 */
  ['J16 🔴🆕 少了"**还看得见的问句就不钉**"那半边（多轮坐在底部时，条上钉着更早的 Q2 —— '
   + '而 Q3 就在眼前，用户看到一句与自己眼前内容无关的问句）',
   'src/views/ChatView.vue',
   [['      if (r.top < box.bottom) mi = -1\n      break',
     '      break']],
   '**视口里还看得见的问句 ⇒ 一条都不钉**'],

  ['J17 🆕 判据把气泡的 `bottom` 换成 `top`（刚露出一半就换句：问句自己还在屏上）',
   'src/views/ChatView.vue',
   [['    if (r.bottom > box.top + 1) {', '    if (r.top > box.top + 1) {']],
   '悬停问句条取的是**最后一条已经完全越过上沿的用户气泡**'],

  ['J18 🆕 `onListScroll` 里不调 `syncPinnedQ`（条永远不出现，屏上一切正常）',
   'src/views/ChatView.vue',
   [['  showJump.value = d > JUMP_NEAR\n  syncPinnedQ(el)', '  showJump.value = d > JUMP_NEAR']],
   '真的调了 `syncPinnedQ(el)`'],

  ['J19 🆕 换线程时不清沿上那句（新线程里留着上一个会话的问句，点一下跳到不相干的地方）',
   'src/views/ChatView.vue',
   [["  pinnedQ.value = ''\n  pinnedMi.value = -1", '  pinnedMi.value = -1']],
   '`resetScrollAnchor` 把沿上那句清掉'],

  ['J20 🆕 悬停问句条改常显（没有任何问句越出上沿时也挂着一条空条）',
   'src/views/ChatView.vue',
   [['v-show="pinnedQ" class="pinned-q"', 'v-show="true" class="pinned-q"']],
   '显隐绑在 `v-show="pinnedQ"` 上'],

  ['J21 🆕 条挪进 `.msg-list`（跟着内容一起滚走）',
   'src/views/ChatView.vue',
   [['      <button v-show="pinnedQ" class="pinned-q"', '      <button v-show="pinnedQ" class="pinned-q-x"']],
   '悬停问句条是 <button>、且是 .msg-area 的**直接子元素**'],

  ['J22 🆕 条换成 `fixed`（分栏时钉在**视口**上沿，而不是消息列）',
   '../src/octoever/static/css/agent.css',
   [['.pinned-q{position:absolute;top:0;', '.pinned-q{position:fixed;top:0;']],
   '`.pinned-q` 是 `position:absolute` + `top:0`'],

  ['J23 🆕 条上的字不再单行省略（一句长问句换行，把消息区上沿顶开半屏高的一条）',
   '../src/octoever/static/css/agent.css',
   [[".pinned-q .pq-text{flex:1;min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis",
     ".pinned-q .pq-text{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis"]],
   '单行 + 省略号'],

  ['J15 NL2SQL · 按钮挪回 `#chat` 里（跟着消息一起滚走）',
   '../src/octoever/static/index.html',
   [['      <scroll-bottom-fab></scroll-bottom-fab>\n      <query-controls></query-controls>',
     '      <query-controls></query-controls>'],
    ['        </template>\n      </div>', '        </template>\n        <scroll-bottom-fab></scroll-bottom-fab>\n      </div>']],
   '且是 `#main` 的**直接子元素**'],
]
