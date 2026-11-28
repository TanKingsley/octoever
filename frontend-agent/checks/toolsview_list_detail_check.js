/* 「可用能力」= **只读呈现面**（四列列表 + 右侧常驻详情栏）。2026-09-29 深夜改版。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = SFC AST 结构核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ⚠️ 本文件有**两处反直觉的硬要求**（都在末尾写了为什么）：① 收尾**不许** `process.exit(1)`
 *    （管道下会丢掉最后几次 `console.log`）；② 意料之外的形状**报红、⛔ 不抛异常**。
 *    两者后果同一个：变异装置判它"**没红**"，而它其实红得好好的。
 *
 * ## 这条判据要守的东西
 *
 * 用户：「可用能力……目前都是单独一张卡片，能弄成列表样式吗，然后大概两列，分别是名称与介绍。
 * 右边大概 1/3 的位置展示能力详情信息」＋「再加一列，就是内部还是外部服务」
 * ＋「我觉得涉及增删改查写等操作，还是需要加一列」＋「能力详情……为啥只有一段话，
 * 没有说对应出入参的说明吗」。
 *
 * 🆕 **2026-09-29 深夜（第四批）**：用户「外部能力包无法实现扁平吗，就和上方的内部能力一致，
 * 然后开关也不该是这里开启啊……何况我们还有单独的外部能力tab页，这里可以进行是否启用的选择，
 * 然后当前的可用能力只用于呈现展示而已啊」。⇒ **第三批的"并表"被整个收回**：
 *  · 服务抬头行（`.tv-svc`）与第五列「操作」（`.tv-op`）连同能力包的全部控件**从本屏删除**；
 *  · 未装配的能力包**不再补行**（本屏 = 模型**真能调**的那些）；
 *  · 能力包的管理面搬回「外部工具」屏（`ExtView.vue`，判据在 `step5_struct_check.js`）。
 * 所以本文件现在守的是**更窄**的一组东西：**只读** + 四列 + 右栏。第三批那些"控件一个不少"
 * 的断言全部搬去了 step5（新宿主），⛔ 不是删掉了。
 *
 * ## 这里最值钱的九条（都不是"样式好不好看"）
 *
 * 1. 🔴 **介绍列的单行截断是这一屏能变短的全部依据**。列从整屏压到 2/3 之后，不截断
 *    每行反而换更多行、总高度**不降反升**，等于白改。而截断失效（漏了 `min-width:0`
 *    或 `white-space:nowrap`）**构建照样全绿**、看着只是"字多了点"。
 * 2. 🔴 **选中的键是名字，⛔ 不是下标**。`app.tools` 每次 fetch 是整份替换 ⇒ 下标方案下
 *    一次刷新就能让"选中的第 3 项"变成**另一个工具**，而界面看不出换人：详情栏静默
 *    换成别人的说明，看着完全正常。
 * 3. 🔴 **行上那条红边是"这一行会改数据"的唯一可见信号**。列表行只有一行高，装不下
 *    原来那两句披露 ⇒ 判据必须是**两支合一**（对方自述可写 + 平台的写工具），
 *    漏掉后一支，闸门 A 放行的那批内置写工具会在列表上**隐形**。
 * 4. 🔴 **`.tools-main>p` 这条选择器改了名**：`>` 是**子**选择器，intro 段落一旦搬进
 *    `.tools-main` 而 CSS 还写着 `.tools-view>p`，段落就**静默失配**（掉成浏览器默认
 *    样式）而构建全绿 —— 所以这里有一条**正面**闸（CSS 里有 `.tools-main>p{`）
 *    和一条**反面**闸（CSS 里没有 `.tools-view>p{`）。
 * 5. 🔴 **轨道数是个只在窄屏现形的坑**：`.tv-head,.tv-row` 的 `grid-template-columns`
 *    在 agent.css 里出现**两次**（base 一份 + `@media` 里一份）。改列数却只改 base
 *    ⇒ 窄屏那份还是旧轨道数，末格**掉进隐式新行**；而宽屏全绿、构建全绿、CI 全绿。
 *    ⑫ 数的是**每一份**的轨道数（字面量 **4**）。
 * 6. 🆕🔴 **「只读」是这一屏唯一的一条产品承诺**（用户原话「只用于呈现展示而已啊」）——
 *    它没有任何"看得见"的实现痕迹：加一个 `app.api(` 调用、把 `ExtSkillForm` 引回来、
 *    或者让 `rows` 重新长出补行，界面**照样渲染得像没事**。⑨ 用四条**负**断言 +
 *    一条阳性对照把它钉住（没有阳性对照的话，"一个标识符都没出现"在标识符改名/提取器
 *    坏掉时会恒绿）。
 * 7. 🆕🔴 **"为空"必须有解释**（用户：「外部能力怎么没有在列表里面展示了啊」）。本批删掉
 *    "未装配的补行"之后，「包被挡住」与「平台压根没配」在这一屏**长得一模一样**——
 *    都没有 `mcp__` 行、都没有一句话。⑰ 钉的就是那句"没有"**在不在**、**带不带门**。
 * 8. 🆕🔴 **筛选那一轴"几档"是个产品决定，不是实现细节**（用户：「列表需要添加筛选栏，
 *    以及汇总数展示」）。读写必须是**四档**：`SE.unknown`＝"对方什么都没说"，把它并进
 *    「只读」就是把"不知道"渲染成"确定只读"（`.chip.unk` 那条注释防的是同一件事）。
 *    同一批还有两个口径不许混：**「共 N 项」是全量、`筛出 M` 才随筛选变**；
 *    **`!app.tools.length`（没有能力）与 `!shown.length`（你自己筛掉了）是两句不同的话**
 *    —— 两者的处置方向正相反。⑲ 钉这三件事，且**跑起来**判（`new Function` 执行 `matchRow`）。
 * 9. 🆕🔴 **名字被切成两截之后，"拼回去等于原名"成了新的不变式**（用户：「如果是外部的话，
 *    对应行能不能做点特殊的标识，让人一眼看出来呢」）。名字是这一屏的主键（`:key` 与
 *    `selName` 同一口径）⇒ 切错一个字符就是**另一行**；而切错的样子**看不出来**
 *    （恒切的话 `schema_reindex` 显示成 `reindex`，看着就像"名字本来就长这样"），
 *    构建也全绿。⑳ 把 `nameOf` **抠出来执行**：`pre + rest` 逐字等于原名、**内置行不切**
 *    （`pre` 是空串）；另有一条**跨 py/js 封条** —— `EXT_PREFIX` 必须逐字等于后端
 *    `mcp_ext.PREFIX`（前端只切前缀、⛔ 绝不反解 `mcp__a__b__c` 的边界）。
 *
 * ⚠️ 第四列「读写」的短词来自 `SE` 的 `short`，⛔ 不许在模板里就地写中文：同一件事
 *    两处各解释一次，正是 `agent/tools.py:2374` 那条注释在防的事。
 *
 * ⚠️ 断言前**必须剥注释**：本仓的注释里到处引用被判的字符串（`'mcp__'` / `.tv-row` /
 *    批准并执行 / 下标 / `!== null`），不剥就是满分自欺。脚本侧用 babel 的 `ast.comments`
 *    偏移**等长填空**（保留换行 ⇒ 偏移不变，可继续用同一份 AST 切声明）；CSS 侧剥 `/* *\/`；
 *    模板侧走 AST（注释是独立节点，不在元素 children 里）；只有"不许出现「内部」"那一条
 *    需要手工剥 HTML 注释。
 *
 * ⚠️ 判据是**真文件**（⛔ 无 argv 覆盖开关）。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')
const REPO = path.join(ROOT, '..')
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

/* 🔴 **兜底：意料之外的数据形状一律报红，⛔ 不抛异常。**
   `checks/mutate.js` 判"这条变异红没红"看的是**输出里有没有 `✗` 开头的行**；一抛异常，
   Node 把栈打到 stderr、一条 ✗ 都没有，装置就判它"**没红**" —— 也就是**真·漏网的断言**
   看起来跟"检查自己坏了"一模一样（本批 T3 真踩过：整格删掉后 `kindEl` 是 undefined，
   `kindEl.children` 崩在收尾打印之前，16 条里唯一的真漏网就是这么露出来的）。
   ⇒ 宁可报一条难看的红，也不要静默地绿。 */
process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是某个子树没取到就往下用）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

const ELEM = 1
const VIEW = 'src/views/ToolsView.vue'
// ⚠️ 这个常量相对**仓根**（下面 `path.join(REPO, CSS)` 用），⛔ 别跟 MUTATIONS 里的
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

/** 直接会渲染成**子元素**的那些（剥掉 v-if / v-for 的结构包装层）。
 *  ⚠️ 取不到节点一律回空数组：子树被整块删掉时（变异 T3 就是），这里若直接 `node.children`
 *  会抛 TypeError —— 抛在收尾打印**之前**，整份输出连 ✗ 一起没了。 */
function elementsOf(node) {
  const out = []
  if (!node) return out
  const kids = []
  if (Array.isArray(node.children)) kids.push(...node.children)
  if (Array.isArray(node.branches)) for (const b of node.branches) kids.push(...(b.children || []))
  for (const c of kids) {
    if (c.type === ELEM) out.push(c)
    else if (c.type === 9 || c.type === 10 || c.type === 11) out.push(...elementsOf(c))
  }
  return out
}

/** 绑定属性的**原文**（`loc.source` 是**整条指令**，如 `:title="t.name"`）。 */
function propSource(node, name, argName) {
  const p = (node && node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}
function hasProp(node, name, argName) { return propSource(node, name, argName) !== null }
/** **静态**属性（`type="button"` / `size="4"`）的**值**，没有则 `null`。
 *  ⚠️ `propSource` 只认 `type === 7`（**指令**），静态属性是 `type === 6` ⇒ 拿它去问
 *  `size` 恒回 `null`，而那种失败看起来就像"模板里没写这个属性"。
 *  🔴 **2026-09-30：本批真踩了一次** —— ⑲ 那条"不许加 `size` / `multiple`"的闸门第一版
 *  是用 `propSource` 写的 ⇒ T106（给下拉加 `size="4"`）**没红**，装置当场把它抓了出来。
 *  一条守不住东西的闸门比没有闸门更坏：它看起来像有人守着。
 *  🆕 从 ㉓ 那段**挪上来**：⑲ 在它原先的位置**之前**执行，跨段用 `const` 箭头 = TDZ
 *  ⇒ 整份检查当场 `Cannot access … before initialization`（㉕ 防的是同一件事，
 *  只是那次炸在 `ToolsView.vue` 自己的 setup 里）。 */
const staticAttr = (n, k) => {
  const p = ((n && n.props) || []).find(x => x.type === 6 && x.name === k)
  return p ? ((p.value && p.value.content) || '') : null
}
const hasStatic = (n, k, v) => staticAttr(n, k) === v
/** 条件指令的原文 —— ⚠️ `v-else-if` 的指令名是 **`else-if`**、`v-else` 是 **`else`**
 *  （已实测：`propSource(el,'if')` 对它们恒 `null`，写成 `'if'` 会让"三点链"那几条
 *  永远红或永远绿，而两种错法看起来都像"模板里没写条件"）。 */
function condSource(node) {
  return propSource(node, 'if') || propSource(node, 'else-if') || propSource(node, 'else')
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
/** 元素**静态** class 的原文（`class="a b"`）—— 用来判"这一层还是不是 .ext-card"。 */
function staticClass(node) {
  const p = (node.props || []).find(x => x.type === 6 && x.name === 'class' && x.value)
  return p ? (p.value.content || '') : ''
}

/** 把注释**等长填空**（换行保留）⇒ 偏移不变，同一份 AST 的 `start`/`end` 仍可用。 */
function blankRanges(text, ranges) {
  let out = text
  for (const r of [...ranges].sort((a, b) => b.start - a.start)) {
    out = out.slice(0, r.start) + text.slice(r.start, r.end).replace(/[^\n]/g, ' ') + out.slice(r.end)
  }
  return out
}
function stripCss(src) {
  return src.replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
}
/** 取某条 CSS 规则的规则体（按**选择器原文**精确匹配，⛔ 不按"包含子串"）。 */
function ruleBody(css, selector) {
  const re = new RegExp(selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{([^}]*)\\}')
  const m = re.exec(css)
  return m ? m[1] : null
}
const flat = s => String(s || '').replace(/\s+/g, ' ')

// ══ ① 脚本侧 ═══════════════════════════════════════════════════════════════
const viewSrc = fs.readFileSync(path.join(ROOT, VIEW), 'utf8')
/* 🔴 **判"某个符号还在不在"必须扫注释已剥的那份**：本文件的墓碑注释逐字引用着
   已删的符号名（`capLoading` / `ExtSkillForm` / `app.api(` …），拿 `viewSrc` 去
   `!test()` 会被自己的说明文字判红（与 `blankComments` 那条纪律同源）。
   两份注释都要剥：模板那侧的 HTML 注释，与脚本那侧的**块注释**。
   ⚠️ 注释里**绝不写块注释的收尾符**（`crawl.css` 那条"注释里的收尾符提前闭合"
   老坑，在 JS 里一样成立 —— 它会把这句说明后面的代码整段变成语法错误）。
   🔴 本条注释**自己就踩过一次**：写注释时把那个两字符序列原样敲了进来，
   `node --check` 当场报 `Unexpected token 'function'` —— 说的是自己。 */
const srcNoComment = viewSrc
  .replace(/<!--[\s\S]*?-->/g, m => m.replace(/[^\n]/g, ' '))
  .replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
const parsed = sfc.parse(viewSrc, { filename: VIEW })
assert(parsed.errors.length === 0,
  'SFC 解析无错' + (parsed.errors.length ? ' —— ' + parsed.errors[0].message : ''))
const descriptor = parsed.descriptor

const script = sfc.compileScript(descriptor, { id: 'x' }).content
const jsAst = parser.parse(script, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
const code = blankRanges(script, jsAst.comments || [])

/** `function <name>(…) {…}` 的源码切片（已剥注释）。⚠️ 必须**递归全树**：
 *  `compileScript` 把语句全塞进 `export default { setup() { … } }` ⇒ 只扫 `program.body`
 *  是一个都取不到的，而那种失败和"源码里没这个函数"长得一样（下面那条阳性对照为它写）。 */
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
/** `const <name> = <init>` 里 **init 那一截**的源码（已剥注释）。
 *  ⚠️ `selName` / `cur` / `KIND` 是 `const` 声明，⛔ `fnSource` 一个都取不到。 */
function varSource(name) {
  let out = null
  ;(function scan(n) {
    if (!n || typeof n !== 'object' || out) return
    if (n.type === 'VariableDeclarator' && n.id && n.id.name === name && n.init) {
      out = code.slice(n.init.start, n.init.end)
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

/** 全树找第一个满足 `pred` 的节点 ⇒ 回它在 `src` 里的**源码切片**（已剥注释）。
 *  `fnSource` / `varSource` 各自写了一遍扫描，⑱ 要问的节点是**调用表达式**
 *  （`onMounted(…)` / `onUnmounted(…)`）⇒ 多一处，索性抽出来一份。 */
function sliceOf(src, ast, pred) {
  let out = null
  ;(function scan(n) {
    if (!n || typeof n !== 'object' || out) return
    if (pred(n)) { out = src.slice(n.start, n.end); return }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      scan(n[k])
      if (out) return
    }
  })(ast)
  return out
}
const isCall = name => n =>
  n.type === 'CallExpression' && n.callee && n.callee.type === 'Identifier' && n.callee.name === name
const isFn = name => n => n.type === 'FunctionDeclaration' && n.id && n.id.name === name

/* ⚠️ 第四批把能力包那一整套（`capRaw` / `capServers` / `packByTool` / `flagsOf` /
   `SE_NONE`）从本文件删干净了 ⇒ 名单跟着收窄。**名单本身也是断言**：漏一个名字，
   下面"取到 N 个声明"那条阳性对照就少一个锚点。 */
const FNS = ['isExternal', 'kindOf', 'writes', 'paramRowsOf', 'introOf', 'matchRow', 'clearFlt',
  // 🆕 ⑳ 外部行标识（`nameOf` 会连同 `EXT_PREFIX` / `isExternal` 一起被抠出来**执行**）
  'nameOf']
const VARS = ['selName', 'cur', 'KIND', 'SE', 'params', 'rows',
  'curIntro', 'hasExternal', 'EXT_HEAD', 'INTRO_MAX',
  // 🆕 ⑲ 筛选栏那批（`matchRow` 会连同 `SE` / `KIND` 的选项表一起被抠出来**执行**）
  'q', 'fKind', 'fEff', 'shown', 'fltOn', 'cap', 'KIND_OPTS', 'EFF_OPTS',
  // 🆕 ⑳ 平台前缀那一个常量（跨文件封条：它必须逐字等于后端 `mcp_ext.PREFIX`）
  'EXT_PREFIX',
  // 🆕 第十一批那扇浮层的门与开关（`canHint` 一处门两处用；`hintOpen` 的初值必须是"关"）
  'canHint', 'hintOpen']
const missing = FNS.filter(n => !fnSource(n)).concat(VARS.filter(n => !varSource(n)))
// ⚠️ 阳性对照：取不到时下面整段会**静默跳过**（本仓栽过的那种"全绿的空洞"）。
//    ⛔ 条数写成字面量会跟着名单漂 —— 用长度算。
assert(missing.length === 0,
  `① 取到 ${FNS.length + VARS.length} 个声明：${FNS.concat(VARS).join(' / ')}`
  + `（阳性对照：取不到时下面整段会静默跳过）`
  + (missing.length ? ` —— 缺 ${missing.join('、')}` : ''))

const isExtBody = flat(fnSource('isExternal'))
const kindBody = flat(fnSource('kindOf'))
const writesBody = flat(fnSource('writes'))
const paramRowsBody = flat(fnSource('paramRowsOf'))
const curSrc = flat(varSource('cur'))
const selSrc = flat(varSource('selName'))
const kindSrc = flat(varSource('KIND'))
const seSrc = flat(varSource('SE'))
const paramsSrc = flat(varSource('params'))
const rowsSrc = flat(varSource('rows'))
const curIntroSrc = flat(varSource('curIntro'))

// ══ ② 模板侧 ═══════════════════════════════════════════════════════════════
const tr = sfc.compileTemplate({ source: descriptor.template.content, filename: VIEW, id: 'c' })
assert(!(tr.errors && tr.errors.length),
  '② 模板编译无错' + (tr.errors && tr.errors.length ? ' —— ' + tr.errors[0].message : ''))
/* 🔴 结构化断言用 **`descriptor.template.ast`（transform 之前那份）**，⛔ 不是 `tr.ast`：
   `compileTemplate` 的输出里 `v-if` 会把元素包成 type 9 的 IF 节点、元素自己**不再带**
   `v-if` 属性 ⇒ `propSource(el,'if')` 恒 `null`，而那种失败看起来就像"模板里没写 v-if"。 */
const tpl = descriptor.template.ast

/** 元素级的父子关系（⛔ 不穿 IF/FOR 包装：这里判的是"谁直接包着谁"）。 */
const parentMap = new Map()
;(function build(n, parentEl) {
  if (!n || typeof n !== 'object') return
  const selfEl = n.type === ELEM ? n : null
  if (selfEl) parentMap.set(selfEl, parentEl)
  const kids = []
  if (Array.isArray(n.children)) kids.push(...n.children)
  for (const k of ['branches', 'elseBranch']) {
    const v = n[k]
    if (Array.isArray(v)) v.forEach(b => kids.push(b))
    else if (v) kids.push(v)
  }
  for (const c of kids) build(c, selfEl || parentEl)
})(tpl, null)

const rootEl = exactClass(tpl, 'tools-view')[0]
const mainEl = exactClass(tpl, 'tools-main')[0]
const detailEl = exactClass(tpl, 'tools-detail')[0]
const listEl = exactClass(tpl, 'tv-list')[0]
const rowEl = exactClass(tpl, 'tv-row')[0]
// ⚠️ 阳性对照③：取不到就整段静默跳过。
assert(!!rootEl && !!mainEl && !!detailEl && !!listEl && !!rowEl,
  `② 提取器取到 .tools-view / .tools-main / .tools-detail / .tv-list / .tv-row 五处`
  + `（找到 ${[rootEl, mainEl, detailEl, listEl, rowEl].filter(Boolean).length}/5）`)

// ── ④ 右栏常驻 + 两栏各自滚动 ────────────────────────────────────────────────
if (rootEl && mainEl && detailEl) {
  assert(parentMap.get(mainEl) === rootEl && parentMap.get(detailEl) === rootEl,
    '④ 🔴 .tools-main 与 .tools-detail 都是 .tools-view 的**直接子元素**（兄弟）—— '
    + '把详情栏嵌进左栏会让两栏共用一个滚动条，「右栏常驻」当场失效')
  assert(/^v-if="app\.tools\.length"$/.test(propSource(detailEl, 'if') || ''),
    `④ 右栏的门是**有没有行**（\`v-if="app.tools.length"\`），⛔ 不是有没有选中 —— `
    + `选中态由 cur 的回落兜底（实得 ${JSON.stringify(propSource(detailEl, 'if'))}）`)
}

// ── ① 四列（名称 │ 介绍 │ 类型 │ 读写）──────────────────────────────────────
/* 🆕 第四批：第五列「操作」**整列删除**（它只在"能力包并进清单"那批存在过）。
   本屏现在是**只读**的 ⇒ 行尾没有任何控件可摆。 */
if (rowEl) {
  const kids = elementsOf(rowEl)
  const count = c => kids.filter(k => exactClass(k, c).includes(k)).length
  assert(count('tv-name') === 1 && count('tv-desc') === 1 && count('tv-kind') === 1,
    `① .tv-row 的**直接子元素**里 .tv-name / .tv-desc / .tv-kind 各恰好 1 个 `
    + `（实得 ${count('tv-name')}/${count('tv-desc')}/${count('tv-kind')}）`)
  /* 🔴 **第四格是 `.chip`**（复用右栏那颗的既有配色 `ro/rw/unk`，⛔ 不新造一套）。
     判据是**行内恰好 1 个**：`.chip` 全屏有 2 处（行里 + 右栏详情），别拿全屏数判。 */
  assert(count('chip') === 1,
    `① 🔴 行里第四格是那颗读写 chip（.chip 各恰好 1 个；实得 ${count('chip')}）`)
  /* 🔴 **顺序即列序**：grid 按 DOM 顺序摆格子 ⇒ 光判"四格都在"抓不到顺序被调换
     （而调换后"名称"跑到第三列，界面照样渲染得像没事）。 */
  const order = kids.map(k => ['tv-name', 'tv-desc', 'tv-kind', 'chip']
    .find(c => exactClass(k, c).includes(k)) || '?')
  assert(order.join(',') === 'tv-name,tv-desc,tv-kind,chip',
    `① 四格的顺序是 名称 │ 介绍 │ 类型 │ 读写（实得 ${order.join(',')}）`
    + ' —— grid 按 DOM 顺序摆格子，顺序错了界面看不出')
  assert(kids.length === 4,
    `① 🔴 \`.tv-row\` 的**直接子元素恰好 4 个**（第四批删掉了第五格；实得 ${kids.length}）`)
}
/* 🆕 🔴 **模板里 `.tv-row` 只有一份**，而第四批之后它是**唯一的一种行**：
   清单里不再有"没装配的能力包补的行"、也不再有服务抬头行 ⇒ `v-if="t.svc"` / `v-else`
   那一对分派整个消失。 */
assert(exactClass(tpl, 'tv-row').length === 1,
  `① 🔴 模板里 \`.tv-row\` 恰好 1 处（实得 ${exactClass(tpl, 'tv-row').length}）—— `
  + '本屏只有一种行（模型能调的工具）')
const headEl = exactClass(tpl, 'tv-head')[0]
const headKids = elementsOf(headEl)
assert(!!headEl && headKids.length === 4,
  `① .tv-head 有恰好 4 个直接子元素（名称 │ 介绍 │ 类型 │ 读写；实得 ${headEl ? headKids.length : 'null'}）`)
if (headEl && headKids.length === 4) {
  const head4 = JSON.stringify(headKids[3].children)
  assert(/读写/.test(head4),
    `① 第四列的表头逐字是「读写」（实得 ${head4}）—— 用户的词是"增删改查写"，`
    + '但后端只有读/写这根轴（见文件头），表头得如实对应那根轴')
}
assert(exactClass(tpl, 'tv-kind').length === 2,
  `① .tv-kind 全屏出现 **2** 次（行里一次 + 右栏详情一次；实得 ${exactClass(tpl, 'tv-kind').length}）`)

// ── ② 截断（本批最贵）────────────────────────────────────────────────────────
if (rowEl) {
  const nameEl = elementsOf(rowEl).find(k => exactClass(k, 'tv-name').includes(k))
  const descEl = elementsOf(rowEl).find(k => exactClass(k, 'tv-desc').includes(k))
  assert(/:title="t\.name"/.test(propSource(nameEl, 'bind', 'title') || ''),
    `② 名称格有 :title="t.name"（截断的补偿：名字是主键，必须能鼠标悬停看全）`
    + `（实得 ${JSON.stringify(propSource(nameEl, 'bind', 'title'))}）`)
  assert(/:title="t\.description"/.test(propSource(descEl, 'bind', 'title') || ''),
    `② 🔴 介绍格有 :title="t.description" —— 截断之后**全文只剩这一条路可看**（右栏那份是详情，
      不是"悬停看全"），漏了它用户就永远看不到被截掉的那半句`
    + `（实得 ${JSON.stringify(propSource(descEl, 'bind', 'title'))}）`)
}

// ══ ③ 样式侧 ═══════════════════════════════════════════════════════════════
const css = stripCss(fs.readFileSync(path.join(REPO, CSS), 'utf8'))
/* 🔴 `.tv-name,.tv-desc` 共用的那条规则体 —— 截断四件套必须齐。 */
const clipBody = ruleBody(css, '.tv-name,.tv-desc')
assert(!!clipBody && /overflow:hidden/.test(clipBody) && /text-overflow:ellipsis/.test(clipBody)
  && /white-space:nowrap/.test(clipBody) && /min-width:0/.test(clipBody),
  `② 🔴 CSS 里分享截断的规则体四件套齐全：min-width:0（grid item 的自动最小尺寸闸，`
  + `少了它 ellipsis 不生效、文字顶破列宽）+ overflow:hidden + text-overflow:ellipsis `
  + `+ white-space:nowrap（实得 ${JSON.stringify(clipBody)}）`)
assert(!/line-clamp/.test(css),
  '② CSS 里**没有** -webkit-line-clamp（本仓上面那段注释明确否决过：它会在任意位置切断且用户不知道被切了）')

const viewRule = ruleBody(css, '.tools-view')
assert(!!viewRule && /display:flex/.test(viewRule) && /flex-direction:row/.test(viewRule),
  `④ CSS .tools-view 是**横排外壳**（display:flex + flex-direction:row；实得 ${JSON.stringify(viewRule)}）`)
assert(!!viewRule && !/overflow-y/.test(viewRule),
  `④ CSS .tools-view **自己不再滚动**（滚动条归两栏各自持有；实得 ${JSON.stringify(viewRule)}）`)
const mainRule = ruleBody(css, '.tools-main')
/* ⚠️ 🆕 2026-09-29：这条**不再是"清单在哪儿滚"**（那件事搬到 ㉑ 的 `.tv-body` 上了）。
   留着它是因为 `overflow-y:auto` 仍然要当**兜底**：三态横幅时卡还没渲染（没有行区
   可滚），矮屏装不下标题+intro 时还得靠它整栏滚。 */
assert(!!mainRule && /flex:1/.test(mainRule) && /min-width:0/.test(mainRule) && /overflow-y:auto/.test(mainRule),
  `④ CSS .tools-main 仍是那一栏的滚面兜底（flex:1 + min-width:0 + overflow-y:auto；`
  + `清单本身的行区见 ㉑；实得 ${JSON.stringify(mainRule)}）`)
const detRule = ruleBody(css, '.tools-detail')
assert(!!detRule && /flex:0 0 33%/.test(detRule) && /overflow-y:auto/.test(detRule)
  && /border-left/.test(detRule) && /min-width/.test(detRule),
  `④ CSS .tools-detail 是定宽的常驻栏（flex:0 0 33% + min-width + border-left + overflow-y:auto；`
  + `实得 ${JSON.stringify(detRule)}）`)

/* ⑩ 🔴 子选择器改名那条陷阱的**正反两面闸** */
assert(/\.tools-main>p\{|\.tools-main>p \{/.test(css),
  '⑩ CSS 有 `.tools-main>p{` —— intro 段落搬进 .tools-main 之后，那条规则必须跟着改名')
assert(!/\.tools-view>p\{|\.tools-view>p \{/.test(css),
  '⑩ 🔴 CSS **没有** `.tools-view>p{` —— `>` 是**子**选择器，留着它 intro 会静默失配'
  + '（掉成浏览器默认样式）而构建全绿')

// ── ③ 第三列是 内置 / 外部 ───────────────────────────────────────────────────
if (rowEl) {
  const kindEl = elementsOf(rowEl).find(k => exactClass(k, 'tv-kind').includes(k))
  /* ⚠️ `!!kindEl &&` 不能省：整格被删时它取不到，裸取 `kindEl.children` 会抛异常
     （T3 真踩过）。那时上面 ①② 已经报过红了，这一条只是别把自己崩掉。
     第三格渲染的是**行上预计算的 `t.kind`**（`rows` 里每行都带一个），⛔ 不是就地
     调 `kindOf(t)`：判据本身一个字没改（仍是 `isExternal` 那一条前缀判据，见下面三条），
     只是**在 rows 里算一次** —— 与第四格 `t.eff` 同一手法。 */
  assert(!!kindEl && /t\.kind\.label/.test(JSON.stringify(kindEl.children)),
    `③ 第三列显示的是 \`t.kind.label\`（⛔ 不是就地写三元/写死中文；`
    + `实得 ${kindEl ? JSON.stringify(kindEl.children) : 'null'}）`)
}
assert(/^function isExternal\(t\) \{ return t\.name\.startsWith\(EXT_PREFIX\) \}$/.test(isExtBody),
  `③ 🔴 判据是名字前缀 \`t.name.startsWith(EXT_PREFIX)\` —— 后端 \`mcp_ext.PREFIX\` 是唯一实现，`
  + `⛔ 别新造第二套（实得 ${JSON.stringify(isExtBody)}）`)
assert(!!kindBody && /KIND\.external/.test(kindBody) && /KIND\.builtin/.test(kindBody),
  `③ kindOf 只做 binary 分派（实得 ${JSON.stringify(kindBody)}）`)
const mcpHits = (code.match(/'mcp__'/g) || []).length
assert(mcpHits === 1,
  `③ 🔴 \`'mcp__'\` 这个字面量在**脚本里只出现 1 次** —— 它现在住在 \`EXT_PREFIX\` 那条`
  + `声明里（\`isExternal\` 与名字格的分色都从它来，⛔ 不各写一份；实得 ${mcpHits}）`
  + ' —— ⚠️ 判据只扫脚本：模板侧最多只有**注释里**引用它（本屏的正文早已不出现这个前缀），'
  + '拿全文判就会数到注释上去')
assert(/label: '内置'/.test(kindSrc) && /label: '外部'/.test(kindSrc),
  `③ KIND 的两个 label 逐字是 内置 / 外部（实得 ${JSON.stringify(kindSrc)}）`)
// ⚠️ 模板里的注释会引用这个词，所以先剥 HTML 注释再判。
const tplNoComment = descriptor.template.content.replace(/<!--[\s\S]*?-->/g, '')
assert(!/内部/.test(tplNoComment),
  '③ 模板里**不出现「内部」**：本产品的既有词汇是 内置 / 外部（intro 写「内置模块」，'
  + '配置面板写「内置工具 / 外部工具」）⇒ 「内部」会是同一个概念的第二个词')

// ── ⑤ 选中键 = 名字 ─────────────────────────────────────────────────────────
if (rowEl) {
  assert(/^@click="selName = t\.name"$/.test(propSource(rowEl, 'on', 'click') || ''),
    `⑤ 行上的 @click 是 \`selName = t.name\`（实得 ${JSON.stringify(propSource(rowEl, 'on', 'click'))}）`)
  assert(/cur\.name === t\.name/.test(propSource(rowEl, 'bind', 'class') || '')
    && !/\$index|\bt\.index\b/.test(propSource(rowEl, 'bind', 'class') || ''),
    `⑤ 🔴 选中态判据是 \`cur.name === t.name\`，⛔ 不是下标（实得 ${JSON.stringify(propSource(rowEl, 'bind', 'class'))}）`)
}
assert(/^ref\(''\)$/.test(selSrc),
  `⑤ selName 初值是空串（真正的默认值由 cur 的回落给出；实得 ${JSON.stringify(selSrc)}）`)
assert(/app\.tools\.find\(t => t\.name === selName\.value\)/.test(curSrc),
  `⑤ 🔴 cur 用**名字**查（实得 ${JSON.stringify(curSrc)}）`)
assert(/\|\| app\.tools\[0\] \|\| null/.test(curSrc),
  `⑤ 🔴 cur 有 \`|| app.tools[0] || null\` 回落 —— 一举两得：默认选中第一行（不用 watcher）、`
  + `且选中的工具从清单消失（模块被关 / 能力包被停用）时自愈回家，⛔ 而不是停在一个`
  + `**已经不在清单里**的工具上（那是**错的信息**）（实得 ${JSON.stringify(curSrc)}）`)
/* 🔴 反向：不许按**下标**取工具。⚠️ `app.tools[0]` 那条**字面量**回落不算 ——
   判据是方括号后跟标识符（`app.tools[i]` / `app.tools[idx]`），那才是"下标方案"。 */
assert(!/app\.tools\[\s*[A-Za-z_$]/.test(code),
  '⑤ 🔴 脚本里没有按下标取工具（`app.tools[i]` 一类；`app.tools[0]` 那条字面量回落不算）')

// ── ⑥ 三态（没读到 ≠ 一个都没有）────────────────────────────────────────────
// ⚠️ 三个门都是**模板**里的绑定 ⇒ 必须在模板侧判（拿 `code` 判恒红，而那种红看着像"三态被删了"）。
/* 🔴 这里必须是**门本身**（`v-else-if="app.toolsFailed"`），⛔ 不能退成 `/app\.toolsFailed/`。
   2026-09-30 真踩过：指路块的门里加了一条 `&& !app.toolsFailed` 之后，那条**松匹配**
   照样被满足 ⇒「失败态那一支的门被改成 `v-else-if="app.toolsLoaded"`」（变异 T11）
   就成了**假绿** —— 判据匹配到了**同一段模板里的邻居**，而它要守的那句话已经没了。
   （这就是本仓那份"二十五个假绿陷阱"里最常回看的那条：**邻居子串**。） */
assert(/v-if="!app\.toolsLoaded"/.test(tplNoComment) && /v-else-if="app\.toolsFailed"/.test(tplNoComment)
  && /app\.toolsNote/.test(tplNoComment),
  '⑥ 三态仍在：`v-if="!app.toolsLoaded"`（读取中）/ `v-else-if="app.toolsFailed"`'
  + '（**没读到 ≠ 一个都没有**）/ `{{ app.toolsNote }}`（为空必须给原因）——'
  + ' 合成一条会把一次请求失败渲染成"该空间未开通模块"这个假结论')
assert(!!listEl && /^v-else$/.test(condSource(listEl) || ''),
  `⑥ 🔴 清单挂在那条三态链的 \`v-else\` 上（实得 ${JSON.stringify(condSource(listEl))}）`
  + ' —— 三态下不摆一张空表')
/* 🆕 第四批把空态那一支的门**退回 `!app.tools.length`**：清单里现在只有工具行
   （能力包补的行没了）⇒ 两个门是同一件事。⛔ 别再写成 `!rows.length` ——
   那会重新长出"另一种行"的暗示，而这一屏已经没有任何别的行。 */
assert(/!app\.tools\.length/.test(tplNoComment) && !/!rows\.length/.test(tplNoComment),
  '⑥ 🔴 空态那一支的门是 `!app.tools.length`（本屏只有工具行；⛔ 不是 `!rows.length`）')
/* 🆕 读取中那一支**不再等第二条腿**：能力包不在本屏渲染了 ⇒ `capLoading` 整个消失。
   ⛔ 别把它加回来（那会给平台级配置开第二个读面）。
   🔴 判据扫的是 **`srcNoComment`（注释已等长填空），⛔ 不是 `viewSrc`** ——
   本批的墓碑注释里逐字引用了 `capLoading` / `ExtSkillForm` 这些**已删**的符号
   （"它们为什么被删"正是下一个人最需要读到的），拿全文匹配去判就是**恒红**。
   这与 `blankComments` 那条纪律同源：本仓注释里到处引用被判的字符串，
   不剥注释的断言是**满分自欺**。 */
assert(/v-if="!app\.toolsLoaded"/.test(tplNoComment) && !/capLoading/.test(srcNoComment),
  '⑥ 读取中那一支只等 `!app.toolsLoaded`，且本屏**没有** `capLoading`（能力包不在本屏渲染）')

// ── ⑦ 两句披露搬进右栏，一字不减 ─────────────────────────────────────────────
const warns = exactClass(tpl, 'tv-d-warn')
assert(warns.length === 2,
  `⑦ 右栏有**两句**披露（对方自述可写 / 平台的写工具；找到 ${warns.length}）`)
const warnSrc = warns.map(w => JSON.stringify(w.children)).join('|')
assert(/对方自己把这个工具标为/.test(warnSrc),
  '⑦ 披露①在（"对方逆着自己利益说的唯一一句话"）')
assert(/批准并执行/.test(warnSrc),
  '⑦ 🔴 披露②在，且含「批准并执行」—— 不写这一句，用户第一次撞见确认框时会以为平台出错了')
assert(warns.length === 2 && /^v-if="/.test(condSource(warns[0]) || '')
  && /^v-else-if="/.test(condSource(warns[1]) || ''),
  `⑦ 两句披露各自带条件（① \`v-if\` = 对方自述可写；② \`v-else-if\` = 平台的写工具），`
  + `⛔ 不是无条件铺在右栏（实得 ${warns.map(w => JSON.stringify(condSource(w))).join(' / ')}）`)
if (detailEl) {
  assert(warns.every(w => exactClass(detailEl, 'tv-d-warn').includes(w)),
    '⑦ 两句披露都长在 .tools-detail 子树里')
}
if (rowEl) {
  assert(exactClass(rowEl, 'tv-d-warn').length === 0,
    '⑦ 🔴 两句披露**不在** .tv-row 子树里（否则行会被撑成多行，单行截断白做）')
}

// ── ⑧ 红边＝"这一行会改数据" ─────────────────────────────────────────────────
if (rowEl) {
  assert(/w: writes\(t\)/.test(propSource(rowEl, 'bind', 'class') || ''),
    `⑧ 行上带 \`w: writes(t)\` 那个类（实得 ${JSON.stringify(propSource(rowEl, 'bind', 'class'))}）`)
}
/* 🔴 判据必须**两支合一**：漏掉后一支，闸门 A 放行的那批内置写工具会在列表上隐形。 */
assert(/t\.side_effect === 'write'/.test(writesBody) && /!t\.side_effect && !t\.readonly/.test(writesBody),
  `⑧ 🔴 writes() 里**两支都在**：\`side_effect === 'write'\`（对方自述可写，逆着对方利益说的）`
  + `**与** \`!side_effect && !readonly\`（平台的写工具，准入结论）—— 与右栏两句披露同一口径，`
  + `漏一支就会让那一类工具在列表上**隐形**（实得 ${JSON.stringify(writesBody)}）`)
/* 🆕 第四批：`writes()` 里那句 `if (t.unassembled) return false` **随补行一起删掉**了
   （第三批为"没装配的包行"加的那道闸）。留着它 = 留着一个永远不会为真的分支，
   而它守护的那个语义（"没有读写口径的行不算会写"）在本屏已经没有载体。 */
assert(!/unassembled/.test(code),
  '⑧ 🔴 脚本里不再有 `unassembled`（未装配的包行整支已删）—— 留着它就是一个恒不成立的闸')
const gridRule = ruleBody(css, '.tv-head,.tv-row')
assert(!!gridRule && /border-left:3px solid transparent/.test(gridRule),
  `⑧ 🔴 表头与行**共用**那条透明 3px 左边框（"会写"只是把它染红 ⇒ **零位移**；`
  + `实得 ${JSON.stringify(gridRule)}）`)
assert(/\.tv-row\.w\{border-left-color:var\(--c-danger-text\)\}/.test(css),
  '⑧ CSS `.tv-row.w{border-left-color:var(--c-danger-text)}` —— 红边真的染上了')
/* 🆕 2026-11-09：选中态从"只用底色"升级成"浅底 + 主色左条"，但**危险色仍然优先**
   —— 可写行被选中时左条保持红。这条判的是那个优先级**真的写在规则里**：
   少了 `.tv-row.w.on`，可写行的红边会被 `.tv-row.on` 的主色覆盖 ⇒ "会改数据"这个
   唯一值得看的信号在**选中的那一刻**消失，而宽屏/构建全绿。 */
const onRule = ruleBody(css, '.tv-row.on')
assert(!!onRule && /background:var\(--c-accent-light\)/.test(onRule)
  && /border-left-color:var\(--c-accent\)/.test(onRule),
  `⑧ 🔴 选中态 = 浅底 + 主色左条（实得 ${JSON.stringify(onRule)}）`)
assert(ruleBody(css, '.tv-row.w.on') !== null
  && /border-left-color:var\(--c-danger-text\)/.test(ruleBody(css, '.tv-row.w.on')),
  '⑧ 🔴 选中 + 可写时**危险色优先**（`.tv-row.w.on{border-left-color:var(--c-danger-text)}`）'
  + '—— 少了它，用户点中一行可写工具时那条红边会被主色盖掉，"会改数据"的信号在选中瞬间消失')

// ── ⑧c 🆕 头部两颗计数（2026-11-09）──────────────────────────────────────────
/* 计数描述的是**整张清单**（与筛选无关）。🔴 它必须带 `countsOn` 门：读取中 / 读失败时
   `app.tools` 是空数组，直接渲染「共 0 项」就是本屏三条 banner 一直在防的那个假结论
   （"没读到" ≠ "一个都没有"）。「可写」复用 `writes()`，⛔ 不在模板里另判一次。 */
const cntsEl = exactClass(tpl, 'tools-cnts')[0]
assert(!!cntsEl && exactClass(cntsEl, 'tools-cnt').length === 2,
  `⑧c 头部两颗计数（共 N 项 / 可写 M）都在同一个容器里（实得 .tools-cnt ${exactClass(tpl, 'tools-cnt').length} 颗）`)
const countsSrc = flat(varSource('countsOn'))
assert(/app\.toolsLoaded/.test(countsSrc) && /!app\.toolsFailed/.test(countsSrc),
  '⑧c 🔴 计数的门同时带 `app.toolsLoaded` 与 `!app.toolsFailed`（实得 '
  + `${JSON.stringify(countsSrc)}）—— 少了任一条，读取中/读失败时会显示「共 0 项」这个假结论`)
const nWriteSrc = flat(varSource('nWrite'))
assert(/rows\.value\.filter/.test(nWriteSrc) && /writes\(r\)/.test(nWriteSrc),
  '⑧c 🔴 「可写」计数复用 `writes()`（与行上红边、右栏披露同一口径；实得 '
  + `${JSON.stringify(nWriteSrc)}）`)

// ── ⑨ 只读呈现面（第四批的产品决定；本屏最容易被悄悄改坏的一条）──────────────
/* 用户原话：「当前的可用能力**只用于呈现展示而已啊**」⇒ 这一屏没有任何写点。
   🔴 四条**负**断言 + 一条**阳性对照**。阳性对照不能省：一份被整体换成空壳的
   ToolsView 会让"一个写面标识符都没出现"全部为真（那正是 `false-green` 第 23 条）。 */
assert(/app\.tools\.map\(/.test(rowsSrc) && /key: t\.name/.test(rowsSrc),
  `⑨ 阳性对照：\`rows\` 真的由 \`app.tools.map(\` 铺出来（键是名字）—— 实得 ${rowsSrc.slice(0, 140)}`)
assert(!/ExtSkillForm/.test(srcNoComment),
  '⑨ 🔴 本屏**不引用** ExtSkillForm（能力包编辑弹窗搬回「外部工具」屏了）—— '
  + '留一个 import 就等于留了半个写面')
/* 🔴 判据是**脚本里一次 `app.api(` 都没有**：本屏现在是纯读的（数据由 store 的
   `bootstrap()` 铺好）。⛔ 别用"文件里没有 api"去判 —— 注释里有。 */
assert(!/app\.api\(/.test(code),
  '⑨ 🔴 脚本里 **0 处 `app.api(`**（本屏不再自己请求任何东西 —— '
  + '① 能力包的管理面搬走了；② 工具清单由 store 的 bootstrap 铺好）')
assert(!/useArmConfirm|armed/.test(code),
  '⑨ 🔴 脚本里没有两击确认（`useArmConfirm` / `armed`）—— 那是"删除"这类写动作的装置，'
  + '本屏已无写动作')
/* 模板侧：能力包那一整套宿主（节 / 抬头行 / 第五格）一个都不许回来。 */
for (const [cls, why] of [
  // 🔄 2026-10-01（第三十七批）：那一节**已经从 `ExtView` 整条撤下**（服务级导出本来就
  //    带 `skills`）⇒ 本屏更不该有。⚠️ **本条保留**：它守的是"本屏不再是写面"，
  //    而 T23 正是靠它红的（把 `<section class="cap-sec">` 插回本屏）—— 删了就是删一条活断言。
  ['cap-sec', '能力包那一节（导出 / 导入 / 判决表）'],
  ['tv-svc', '服务抬头行（分组已经不需要 —— 没有补行就没有"组"）'],
  ['tv-op', '第五格「操作」（本屏只读，行尾没有控件）'],
]) {
  assert(exactClass(tpl, cls).length === 0,
    `⑨ 🔴 模板里**没有** \`.${cls}\`（${why}）—— 实得 ${exactClass(tpl, cls).length} 处`)
}
assert(!/capPicked|capRaw|capServers|packByTool|capEdit|impReport|loadCaps/.test(code),
  '⑨ 🔴 脚本里没有能力包那一整套状态（`capRaw` / `capServers` / `packByTool` / `capEdit` / '
  + '`capPicked` / `impReport` / `loadCaps`）—— 它们的宿主已经不在这屏')

// ── ⑫ 四轨道（改列数**必须**同时改窄屏那一份）─────────────────────────────────
/* 🔴 这条守的是一个**只在窄屏现形**的坑：`.tv-head,.tv-row` 的 `grid-template-columns`
   在 agent.css 里出现**两次** —— base 一份 + `@media` 里一份。改列数却只改 base
   ⇒ 窄屏那份还是旧轨道数，末格**掉进隐式新行**：宽屏全绿、构建全绿、CI 全绿。
   ⚠️ 判据用**字面量 4**（⛔ 不是"行里的格子数"）：拿格子数当基准的话，一旦模板里
   第 4 格被删，基准也跟着变 3，这条就自证成绿 —— 那是典型的自欺断言。 */
function ruleBodies(src, selector) {
  const re = new RegExp(selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{([^}]*)\\}', 'g')
  const out = []
  let m
  while ((m = re.exec(src))) out.push(m[1])
  return out
}
const gridBodies = ruleBodies(css, '.tv-head,.tv-row')
const trackCounts = gridBodies.map(b => {
  const m = /grid-template-columns:([^;}]*)/.exec(b)
  return m ? m[1].trim().split(/\s+/).length : 0
})
assert(gridBodies.length >= 2 && trackCounts.every(n => n === 4),
  `⑫ 🔴 \`.tv-head,.tv-row\` 的**每一份** \`grid-template-columns\`（base + 每个 @media 里那份，`
  + `共 ${gridBodies.length} 份，轨道数 ${trackCounts.join(' / ') || '无'}）都得是 **4** 轨道 `
  + '—— 漏改窄屏那一份，末格会掉进隐式新行，而宽屏/构建/CI **全绿**')
/* 🆕 第四批删掉的第五轨道留下的样式也得清干净：`.tv-op` 的规则体在 agent.css 里
   一共 4 条（本体 + `.ext-btn` / `svg` / `input` 三条后代）。留着它们 = 留着一份
   "这里曾经有第五列"的假证据，下一个人会照着它把列加回来。 */
assert(!/\.tv-op/.test(css) && !/\.tv-svc/.test(css),
  '⑫ 🔴 agent.css 里没有残留的 `.tv-op` / `.tv-svc` 规则（第五列与抬头行整套已删）')

/* 🆕 **名称列的宽度**（用户 2026-09-29：「列表的名称列宽一点」）。
   🔴 这条钉的不是"好看"，是**这个列装不装得下那个列的全部内容**：名字是
   `mcp__<服务>__<包>`（13px 等宽下 20 个字符 ≈ 160px），第五列搬走后这里一度只剩
   130px ⇒ **几乎每个外部工具名都被截断**。⛔ 别为了给「介绍」腾宽度把它收回 130。
   ⚠️ 判据取**每一份** grid 声明里的**第一轨**（base / ≤1080px 堆叠那份），
   门槛分开写：堆叠后列表拿整宽，那份本来就该更宽。 */
const firstTracks = gridBodies.map(b => {
  const m = /grid-template-columns:([^;}]*)/.exec(b)
  return m ? Number((m[1].trim().split(/\s+/)[0].match(/([0-9.]+)px/) || [])[1] || 0) : 0
})
assert(firstTracks.length >= 2 && firstTracks.every(n => n >= 160)
  && firstTracks[firstTracks.length - 1] >= 220,
  `⑫ 🔴 名称列的宽度：**每一份** grid 的第一轨 ≥160px（堆叠那份 ≥220px）—— `
  + '第五列搬走后它一度掉到 130px，而外部工具名（`mcp__<服务>__<包>`）在那宽度下'
  + `**几乎全部被截断**（实得 ${firstTracks.join(' / ')}）`)

// ── ⑬ 第四列「读写」：四态，且只有一个定义处 ──────────────────────────────────
assert(!!seSrc && (seSrc.match(/short:/g) || []).length === 4,
  `⑬ 🔴 \`SE\` 的**四支每一支**都有 \`short\`（列只有 56px，最长那句「未声明只读性」放不下；`
  + `实得 ${seSrc ? (seSrc.match(/short:/g) || []).length : 'null'} 个）—— ⛔ 不许在模板里`
  + '就地写短词：同一件事两处各解释一次，正是 `agent/tools.py:2374` 那条注释在防的事')
assert(!!seSrc && !/short:\s*''/.test(seSrc) && !/short:\s*""/.test(seSrc),
  `⑬ 没有空的 short（实得 ${JSON.stringify(seSrc)}）`)
if (rowEl) {
  const effEl = elementsOf(rowEl).find(k => exactClass(k, 'chip').includes(k))
  // ⚠️ `!!effEl &&` 不能省：整格被删时它取不到，裸取会抛异常（T3 那一族真踩过）。
  /* 🔴 显示的是行上预计算的 `t.eff`（工具行 = `effect(t)`），⛔ 不是就地调 `effect(t)`
     —— 与第三格 `t.kind` 同一手法（同一个值算一次，模板不重复判据）。
     短词仍只从那一份取 —— 模板里⛔ 不写中文。 */
  assert(!!effEl && /t\.eff\.short/.test(JSON.stringify(effEl.children)),
    `⑬ 第四格显示的是 \`t.eff.short\`（⛔ 不是 label —— 长标签会把 56px 的列撑破；`
    + `实得 ${effEl ? JSON.stringify(effEl.children) : 'null'}）`)
  assert(!!effEl && /^:title="t\.eff\.label"$/.test(propSource(effEl, 'bind', 'title') || ''),
    `⑬ 🔴 第四格的 :title 挂的是**长**那句 \`t.eff.label\` —— 列里装不下完整语义，`
    + `悬停是用户唯一能读到它的路（实得 ${JSON.stringify(propSource(effEl, 'bind', 'title'))}）`)
}
const dHeadEl = exactClass(tpl, 'tv-d-head')[0]
if (dHeadEl) {
  const chips = elementsOf(dHeadEl).filter(k => exactClass(k, 'chip').includes(k))
  assert(chips.length === 1 && /effect\(cur\)\.label/.test(JSON.stringify(chips[0].children))
    && !/short/.test(JSON.stringify(chips[0].children)),
    `⑬ 🔴 右栏那颗 chip **仍**是 \`effect(cur).label\`（完整语义就住在这儿，⛔ 没被顺手`
    + `改成 short；实得 ${chips.length === 1 ? JSON.stringify(chips[0].children) : chips.length + ' 颗'}）`)
}

// ── ⑭ 入参：三态**不许压成两态** ─────────────────────────────────────────────
/* 🔴 「拿不到」与「真没有」是两句不同的话。压成一句会把"后端没发这个字段"（老后端 /
   老 dist 混跑）渲染成「这个工具没有入参」这个**假结论** —— 与这一屏上面那三条 banner
   防的是同一个错（「没读到 ≠ 一个都没有」）。 */
assert(!!paramRowsBody && /return null/.test(paramRowsBody) && /return \[\]/.test(paramRowsBody)
  && /return Object\.entries\(/.test(paramRowsBody),
  `⑭ 🔴 \`paramRowsOf\` 的**三条**分支都在：拿不到 → \`return null\`、properties 空 → `
  + `\`return []\`、有参 → \`return Object.entries(…)\`（实得 ${JSON.stringify(paramRowsBody)}）`)
assert(/paramRowsOf\(cur\.value && cur\.value\.input_schema\)/.test(paramsSrc),
  `⑭ \`params\` 只从 \`cur.value.input_schema\` 取（读的是**当前选中那行**，`
  + `⛔ 不是别处的副本；实得 ${JSON.stringify(paramsSrc)}）`)
/* 🔴 两侧的**线名**必须逐字一致。这是本批最可能犯、而且犯了以后**一声不响**的错：
   后端叫 `input_schema`、前端读 `inputSchema` ⇒ 取到 undefined ⇒ 退化成"拿不到"那一支，
   界面只是少了一段、没有任何红。所以判据横跨 py/js 两个文件。 */
const routeSrc = fs.readFileSync(path.join(REPO, 'src/octoever/api/routes_agent.py'), 'utf8')
assert(/"input_schema":/.test(routeSrc) && /\.input_schema\b/.test(paramsSrc),
  '⑭ 🔴 后端发的键与前端读的键**逐字一致**：`routes_agent.py` 里 `"input_schema":` '
  + '+ 脚本里 `.input_schema`（名字对不上时前端只是少一段、⛔ 不报错也不红）')
const secEl = exactClass(tpl, 'tv-d-sec')[0]
assert(!!secEl && !!detailEl && exactClass(detailEl, 'tv-d-sec').includes(secEl),
  '⑭ 入参段长在 .tools-detail 子树里（右栏常驻 ⇒ 入参跟着常驻）')
const noneConds = exactClass(tpl, 'tv-d-none').map(e => condSource(e) || '')
assert(noneConds.includes('v-if="params === null"') && noneConds.includes('v-else-if="!params.length"'),
  `⑭ 🔴 模板里「拿不到」那一支用 \`params === null\` **单独**判（⛔ 不与"空"合成一支：`
  + `合成之后"\`null\` 和 \`[]\` 都走空态"，第一支就消失了；实得 ${JSON.stringify(noneConds)}）`)
const secTxt = JSON.stringify(secEl ? secEl.children : '')
assert(/这个工具没有入参/.test(secTxt) && /外部服务没有声明这个工具的入参/.test(secTxt),
  '⑭ 🔴 两种"空"是**两句不同的话**：「这个工具没有入参」（内置：平台自己写的 '
  + '`properties: {}`，是**事实**）与「外部服务没有声明这个工具的入参」（外部：是**对方没说**）'
  + '—— 合成一句 = 把"对方没说"渲染成"确定没有"')
assert(/p\.required \? '必填' : '可选'/.test(secTxt),
  `⑭ 每个参数标了必填 / 可选（来自 schema.required；实得 ${secTxt.slice(0, 200)}）`)
assert(/默认 \{\{ p\.def \}\}/.test(tplNoComment),
  '⑭ 有默认值的参数把默认值也写出来了（`默认 {{ p.def }}`）—— 入参说明里最常被问的就是它')
/* 🆕 2026-11-09：入参卡里的**示例 / 可选值**。🔴 schema 里真写了才渲染（`p.ex` / `p.en`），
   ⛔ 不替对方编一个"看起来合理"的例子 —— 编出来的示例比空着更坏（用户会照它填）。 */
assert(/p\.ex/.test(tplNoComment) && /p\.en/.test(tplNoComment)
  && /tv-p-ex/.test(tplNoComment),
  '⑭b 入参卡渲染示例 / 可选值（`p.ex` / `p.en` / `.tv-p-ex`）')
assert(/d\.examples/.test(paramRowsBody) && /d\.enum/.test(paramRowsBody),
  '⑭b `paramRowsOf` 从 schema 的 `examples` / `enum` 取值（实得 '
  + `${JSON.stringify(paramRowsBody.slice(0, 240))}）—— ⛔ 不编例子、⛔ 不翻译枚举值`)

// ── ⑮ 出参：如实说"没有"，⛔ 不编 ────────────────────────────────────────────
assert(/不提供出参说明/.test(tplNoComment),
  '⑮ 右栏如实写了「平台不提供出参说明」—— 工具契约是 `async (args, ctx) -> str`，'
  + '返回值是一段直接交给模型的文本，**平台没有"输出结构"这个概念** ⇒ 这是"不存在"，'
  + '⛔ 不是"还没做"（写成待办会让下一个人去实现一个不该存在的东西）')
assert(!/output_schema|outputSchema|出参结构|返回值结构/.test(code),
  '⑮ 🔴 脚本里没有伪造出参字段（`output_schema` 一类）—— 编一个出来比空着更坏：'
  + '用户会以为"填错参数就取不到返回值"，而那条因果根本不存在')

// ── ⑯ 介绍：列里短、右栏详 ────────────────────────────────────────────────────
/* 用户 2026-09-29：「介绍改简短一点，在右侧详情处可以详细点」。

   外部工具的说明由后端 `mcp_ext/loader.py::_describe` 拼成
   `【外部工具：<服务> / <远端工具>】「<包名>」<正文>`。那截头部是**给模型**的
   （工具名从能力包那批起不再含远端名 ⇒ 头部是排障时唯一能把"模型调的是哪个包"
   对上远端日志的线索），不是给人读的散文；而列只有 2/3 宽，头部一占，正文一个词
   都看不见 —— 改版前列表里那一格全长这样。⇒ 列里只留**正文的第一句**，
   头部拆成右栏的一行来源。

   🔴 本节把 `EXT_HEAD` / `INTRO_MAX` / `introOf` 抠出来**执行**，⛔ 不是读源码。
   理由：`introOf` 是纯字符串变换，"列里那格真的不含 `【外部工具：`、真的只到第一个
   句号"只有跑起来才证得了；纯文本断言只能证明"某个正则字面量还写在文件里"，
   那是 `false-green` 第 23 条那种**全绿的空洞**。
   ⚠️ 抠出来的源码跑不起来时**报红**、⛔ 不抛异常（一抛就没有 ✗ 行，装置判它"没红"）。 */
const introFnSrc = fnSource('introOf')
const headVarSrc = varSource('EXT_HEAD')
const maxVarSrc = varSource('INTRO_MAX')
let introOf = null
let introMax = 0
try {
  if (introFnSrc && headVarSrc && maxVarSrc) {
    /* ⚠️ `varSource` 回的是**初始化那一截**，⛔ 不是整条声明 ⇒ 这里必须自己补 `const`：
       写成 `${headVarSrc};` 的话那一行只是"求值一个正则字面量再丢掉"，
       `introOf` 一跑就是 `INTRO_MAX is not defined`（本批真踩过，而且被 catch 住
       之后长得就像"函数抠不出来"）。 */
    const built = new Function(
      `const EXT_HEAD = ${headVarSrc}\nconst INTRO_MAX = ${maxVarSrc}\n`
      + `${introFnSrc}\nreturn { f: introOf, m: INTRO_MAX }`)()
    introOf = built.f
    introMax = built.m
  }
} catch (e) { introOf = null }
assert(typeof introOf === 'function' && introMax > 0,
  '⑯ 阳性对照：`EXT_HEAD` / `INTRO_MAX` / `introOf` 三个都取到，且抠出来的源码真能跑'
  + '（取不到就跑不起来时，下面八条会**静默跳过** —— 那种全绿与"真的没问题"长得一样）')
if (typeof introOf === 'function') {
  /* 夹具逐字取自 `_describe` 的两种形状：带包名（`skills[].name` 非空）与不带
     （远端工具直接暴露 —— 后端用例 `test_mcp_ext_skill_adapter.py` 里的 `_HEAD`
     钉的就是后者）。 */
  const A = '【外部工具：mcp_demo / arcade.dev】「lorem」从 0 到 100 之间选一个整数并返回。当你不确定时先调它。'
  const a = introOf(A)
  assert(a.prov === 'mcp_demo / arcade.dev ·「lorem」',
    `⑯ 右栏那行来源是从机器头里拆出来的（\`服务 / 远端工具 ·「包名」\`；实得 ${JSON.stringify(a.prov)}）`)
  assert(a.body === '从 0 到 100 之间选一个整数并返回。当你不确定时先调它。',
    '⑯ 🔴 正文**一个字不改写**（⛔ 不去 markdown 星号、⛔ 不翻译、⛔ 不补句号）—— '
    + '与右栏「参数自己那句说明」同一条纪律，这里只做**切分**'
    + `（实得 ${JSON.stringify(a.body)}）`)
  assert(a.short === '从 0 到 100 之间选一个整数并返回。',
    `⑯ 🔴 列里那句**只到第一个句号**（实得 ${JSON.stringify(a.short)}）`)
  assert(!a.short.includes('【') && !a.short.includes('mcp_demo'),
    '⑯ 🔴 列里那句**不含机器头**：`【外部工具：…】` 是给模型看的排障线索，不是给人读的散文；'
    + '列只有 2/3 宽，头部一占正文一个词都看不见（这正是改版前那一格的样子）'
    + `（实得 ${JSON.stringify(a.short)}）`)
  const b = introOf('【外部工具：srv / q】只读。')
  assert(b.prov === 'srv / q' && b.short === '只读。',
    '⑯ 没有包名的那种头（`skills[].name` 为空）照样剥得掉（实得 '
    + `${JSON.stringify([b.prov, b.short])}）`)
  const c = introOf('列出本空间现有的知识库及其说明。在你不确定有没有可检索的资料时先调它。')
  assert(c.prov === '' && c.body.startsWith('列出本空间')
    && c.short === '列出本空间现有的知识库及其说明。',
    '⑯ 内置工具的说明**没有头** ⇒ 来源行留空（模板那条 `v-if` 就是为它写的）、正文原样、'
    + `列里仍是首句（实得 ${JSON.stringify([c.prov, c.short])}）`)
  const d = introOf('x'.repeat(200))
  assert(d.short.length <= introMax + 1 && d.short.endsWith('…'),
    `⑯ 没有句号的说明（英文那份远端描述最常见）**在上限处收住**并带省略号`
    + `（上限 ${introMax}；实得长度 ${d.short.length}）`)
  const e = introOf('Lorem ipsum dolor sit amet, consectetur adipiscing elit sed do eiusmod tempor.')
  assert(e.short.endsWith('…') && !/\s…$/.test(e.short),
    '⑯ 🔴 上限截断**不切断词**（退到最后一个空格再加省略号；实得 '
    + `${JSON.stringify(e.short)}）—— ⚠️ 英文的 \`. \` 刻意不切句`
    + '（`1.5` / `arcade.dev` / `e.g.` 都会误切，判别代价大于收益），英文靠这条兜底')
}
if (rowEl) {
  const descCell = elementsOf(rowEl).find(k => exactClass(k, 'tv-desc').includes(k))
  assert(!!descCell && /t\.intro\.short/.test(JSON.stringify(descCell.children)),
    '⑯ 介绍列渲染的是 `t.intro.short`（短句）—— ⛔ 不是 `t.description` 整串，'
    + `那就是改版前那一格（实得 ${descCell ? JSON.stringify(descCell.children) : 'null'}）`)
}
assert(/intro: introOf\(t\.description\)/.test(rowsSrc),
  `⑯ 🔴 每行的短句由 \`rows\` 预先算好（\`intro: introOf(t.description)\`）—— 与第三格 `
  + `\`t.kind\`、第四格 \`t.eff\` 同一手法，⛔ 不把判据摊到模板里（实得 ${rowsSrc.slice(0, 160)}）`)
const dBodyEl = exactClass(tpl, 'tv-d-desc')[0]
assert(!!dBodyEl && /curIntro\.body/.test(JSON.stringify(dBodyEl.children)),
  '⑯ 🔴 右栏正文是 `curIntro.body`（**全文** —— 用户在右栏要看的就是列里省掉的那部分；'
  + `实得 ${dBodyEl ? JSON.stringify(dBodyEl.children) : 'null'}）`)
const dProvEl = exactClass(tpl, 'tv-d-prov')[0]
assert(!!dProvEl && /curIntro\.prov/.test(JSON.stringify(dProvEl.children))
  && /^v-if="curIntro\.prov"$/.test(condSource(dProvEl) || ''),
  '⑯ 右栏那行来源渲染 `curIntro.prov` 且**带门**（内置工具没有头 ⇒ 那一行不占位；实得 '
  + `${dProvEl ? JSON.stringify([condSource(dProvEl), dProvEl.children]) : 'null'}）`)
assert(/introOf\(cur\.value && cur\.value\.description\)/.test(curIntroSrc),
  '⑯ `curIntro` 只从 `cur.value.description` 取（读的是**当前选中那行**，'
  + `⛔ 不是别处的副本 —— 与 \`params\` 同一口径；实得 ${JSON.stringify(curIntroSrc)}）`)
const provRule = ruleBody(css, '.tv-d-prov')
assert(!!provRule && /font-size:11px/.test(provRule) && /overflow-wrap:anywhere/.test(provRule),
  '⑯ 来源行那条 CSS 在：11px（比正文小一档：它是来源，不是内容）+ 长服务名/远端名'
  + '（没有空格可断）**撑不破** 33% 宽的右栏（`overflow-wrap:anywhere` —— 本屏右栏'
  + `既有的写法，⛔ 别另造一套；实得 ${JSON.stringify(provRule)}）`)
/* 🔴 前端这里是**按格式切分后端拼的串** ⇒ 格式漂了会**静默**退化成"列里显示整串原文"
   （难看但不显示错信息）。所以判据横跨 py/js 两个文件 —— 与 ⑭ 那条 `input_schema`
   同一条纪律：名字/格式对不上时，界面只是少一段或难看一点，⛔ 不报错也不红。 */
const loaderSrc = fs.readFileSync(path.join(REPO, 'src/octoever/mcp_ext/loader.py'), 'utf8')
assert(loaderSrc.includes('head = f"【外部工具：{server_id} / {remote}】"'),
  '⑯ 🔴 前端剥的那个头与 `mcp_ext/loader.py::_describe` 里拼的**逐字同形** '
  + '（`head = f"【外部工具：{server_id} / {remote}】"`）—— 格式一改，前端就静默不剥了，'
  + '而这一条是唯一会红的地方')

// ── ⑰ 一个外部行都没有时，这一屏必须**说出来** ───────────────────────────────
/* 用户 2026-09-29：「另外，外部能力怎么没有在列表里面展示了啊」。本批删掉了"未装配的
   能力包补行"（用户拍板）之后，「包被挡住」与「平台压根没配」在这一屏**长得一模一样**
   —— 都是没有 `mcp__` 行、都没有任何解释。这与本屏上面那三条 banner、以及后端
   `empty_toolset_reason` 是**同一条纪律**：为空必须给原因，⛔ 不静默退化
   （⚠️ 后端那支的闸是"工具集为空"，本屏这一支补的正是它**够不着**的那半段）。
   ⚠️ 本屏**不许**自己去读平台配置来判因（那是第二个读面，⑨ 钉着）⇒ 只说"没有"这个
   **事实** + 两条下一跳，⛔ 不猜是哪一条。

   🔴 **2026-09-30（第十一批）那块说明搬进了浮层，而这条不变式⛔ 没有跟着进去**：
   「为空必须给原因」是**用户两次报障**换来的 —— 收进浮层就等于又变回"一行 `mcp__` 都没有、
    也没有任何解释"，而他**不会去点那个 `?`**（两次报障证明的正是这一点）。
   ⇒ 现在的形状：**空态在标题下方留一行**（`.tools-hint-warn`，点了照样展开标题下那块），
     有外部能力时**一行都不渲染**；「怎么修」的下一跳住在**标题下面那块就地说明**里。
   ⇒ 判据跟着**换根**：那句"没有任何外部能力"从"浮层里的 `<b v-if>`"变成"**这一行自己的门**"
     （⛔ 别写成"两处都有"—— 同一句话两处维护，改一次必然漏一处）。 */
const hasExtSrc = flat(varSource('hasExternal'))
assert(/app\.tools\.some\(/.test(hasExtSrc) && /isExternal\(/.test(hasExtSrc),
  '⑰ 🔴 `hasExternal` 由**清单本身**扫出来（`app.tools.some(… isExternal …)`）—— '
  + '⛔ 别另造一个数据源（本屏没有第二个读面），⛔ 别重写一遍前缀判据'
  + `（实得 ${hasExtSrc}）`)
/* 🆕 2026-10-01 第五十一批：说明从**遮罩弹窗**改回**就地展开**（用户：「为啥又开了一个
   弹窗，能不能在原位置加一块文字信息」）⇒ 它的根是 `.ext-sk-note`（本屏只有一个）。
   ⛔ 类名 `tools-hint-pop` 已从源码整条删掉 —— 它本来就只是个**检查用的标记**
   （没有任何 CSS 规则），留着就是死代码。 */
const noteEl = exactClass(tpl, 'ext-sk-note')[0]
const warnEl = exactClass(tpl, 'tools-hint-warn')[0]
/** 某块说明里**自己那句文本**含某句话的元素（用来判"这句话有没有门"）。
 *  🔴 判据必须只看**直接的文本子节点**（type 2），⛔ 不能拿 `JSON.stringify(children)`：
 *  后者会把**子元素**序列化进来 ⇒ 外层容器自己也"含"这句话，
 *  于是取到两个节点、而第一个是那道 `canConfigureExternal` 门（本批真踩过：
 *  报出来的 condSource 是 `v-if="app.toolsLoaded && app.canConfigureExternal"`）。
 *  ⚠️ 🆕 第五十一批起**两个根**：空态那句在 `.tools-hint-warn`（那一行自己），
 *  「怎么修」那句在 `.ext-sk-note`（标题下面那块就地说明里）—— 各自判各自的门。 */
const hintHits = (re, root) => {
  const hits = []
  if (root) walk(root, n => {
    if (n.type !== ELEM) return
    const own = (n.children || []).filter(c => c.type === 2)
      .map(c => c.content || '').join('')
    if (re.test(own)) hits.push(n)
  })
  return hits
}
/* 🔴 那句话**只此一处**：`emptyFact.length === 1` 且命中的就是**这一行自己**。
   ⚠️ 扫的是**整份模板**（⛔ 不是只扫这一行）—— 只扫这一行的话，浮层正文里再抄一份
   这件事**根本不会红**（变异 T78 钉着）。 */
const emptyFact = hintHits(/没有任何外部能力/, tpl)
assert(emptyFact.length === 1 && emptyFact[0] === warnEl,
  `⑰ 🔴 「这一屏现在没有任何外部能力」这句**只出现一次**、而且就**长在这一行上**`
  + `（⛔ 不是再往浮层里抄一份）（实得 ${emptyFact.length} 处）`)
const warnGate = warnEl ? (condSource(warnEl) || '') : ''
assert(/!hasExternal/.test(warnGate) && /canHint/.test(warnGate),
  '⑰ 🔴 那一行的门是 `canHint && !hasExternal` —— 两条缺一不可：少了 `!hasExternal`，'
  + '明明有外部能力时也照样说"没有任何外部能力"（门写反了更坏）；'
  + '少了 `canHint`，请求失败时它会在"没读到"那条横幅旁边说同一件相反的事'
  + `（实得 ${JSON.stringify(warnGate)}）`)
const emptyNext = hintHits(/勾回来/, noteEl)
assert(emptyNext.length === 1 && /^v-if="!hasExternal"$/.test(condSource(emptyNext[0]) || ''),
  '⑰ 「为空」时给的那条下一跳（**左栏「外部能力包」里能看见原因并勾回来**）带同一道门 —— '
  + '它对应的正是"包被停用"那一种，而那一种**只在左栏能处置**'
  + `（实得 ${JSON.stringify(emptyNext.map(e => condSource(e)))}）`)

// ── ⑱ 🆕 「冷缓存那一次读」必须能自愈（用户报障：「外部工具依旧没有显示」）────────
/* 用户 2026-09-29 第二次报同一件事：「我看了外部工具**依旧**没有显示在可用能力的
   列表当中」。真因**不是**配置（`default` 空间里 `mcp__mcp_demo__lorem` 是装得上的，
   已用 `build_tools` 实测）—— 是**读的时机**：

   · 后端的发现缓存是**进程内存 + TTL**（`mcp_ext/loader.py` 的 `_CACHE`），
     冷缓存的第一次读返回的是「一个外部工具都没有」；同一刻它才在后台排一次刷新
     （`_kick_refresh`，实测 ~4s 才落地）⇒ **第二问才有**。这是**刻意的取舍**
     （`loader.py` 头部那段：不做出站预热，好让启动永不外呼），⛔ 不是漏做。
   · 而 store 里那次读**原先只在 `bootstrap` 里内联发生一次**（= 每次开页面读一次）
     ⇒ 冷缓存的那一次结果会被**一直显示到用户手动刷新整页**。

   ⇒ 两半都要钉住：① store 那次读**有名字、有出口**（可重入，⛔ 不是复制第二份内联）；
   ② 这一屏**进来就重读**，且在"读完一个外部行都没有"时**再给一次机会**（⛔ 不是轮询：
   只排一次定时器、卸载时清掉）。 */
const STORE = 'src/stores/app.js'
const storeSrc = fs.readFileSync(path.join(ROOT, STORE), 'utf8')
const storeAst = parser.parse(storeSrc, { sourceType: 'module', attachComment: false })
const storeCode = blankRanges(storeSrc, storeAst.comments || [])
const fnLoadTools = sliceOf(storeCode, storeAst, isFn('loadTools'))
const fnBootstrap = sliceOf(storeCode, storeAst, isFn('bootstrap'))
assert(!!fnLoadTools && /^async function loadTools/.test(fnLoadTools)
  && /\/api\/v1\/agent\/tools/.test(fnLoadTools),
  '⑱ 🔴 store 里那次工具清单读**是一个可以再调用的函数**（`async function loadTools()`，'
  + '自己打了那次 GET）—— 本屏进一次就重读一次的前提就是它**能**被再调'
  + `（实得 ${fnLoadTools ? JSON.stringify(fnLoadTools.slice(0, 60)) : 'null'}）`)
assert(!!fnBootstrap && /loadTools\(\)/.test(fnBootstrap)
  && !/\/api\/v1\/agent\/tools/.test(fnBootstrap),
  '⑱ 🔴 `bootstrap` 走的是**同一个函数**（`await loadTools()`），⛔ 不是又内联一份 fetch '
  + '—— 两份内联的读面会各自漂移，而"哪一份是权威"没有判据'
  + `（实得 bootstrap 里有 ${/\/api\/v1\/agent\/tools/.test(fnBootstrap || '') ? 1 : 0} 份内联读）`)
const storeReturn = sliceOf(storeCode, storeAst,
  n => n.type === 'ReturnStatement' && /\bloadTools\b/.test(storeCode.slice(n.start, n.end)))
assert(!!storeReturn && /[{,]\s*loadTools\s*[,}]/.test(flat(storeReturn)),
  '⑱ store 把 `loadTools` **导出**了（本屏要调它；⛔ 没导出的话视图只能去碰 `app.api` '
  + `—— 那正是本屏"只读呈现面"那条负断言要拦的东西；实得 ${flat(storeReturn || '').slice(0, 80)}）`)

const viewMount = sliceOf(code, jsAst, isCall('onMounted'))
const viewUnmount = sliceOf(code, jsAst, isCall('onUnmounted'))
/* ⚠️ 判据必须是 **`await app.loadTools()`**（带 `await`、是那条**立即**重读），
   ⛔ 不能写成 `/app\.loadTools\(/`：同一个 `onMounted` 里**下面那次延迟重读**也含
   这个子串 ⇒ 把立即那次删掉，这条照样绿（本批真踩过：变异 T36 报"没红"，
   而它守的正是"进屏就重读一次"这句话）。 */
assert(!!viewMount && /await app\.loadTools\(\)/.test(viewMount),
  '⑱ 🔴 本屏 `onMounted` 里**重读**工具清单（`await app.loadTools()`）—— ⛔ 别退回'
  + '"开页面时读一次就定终身"：冷缓存那一次的答案是空的，而它会被一直摆在屏幕上'
  + `（实得 ${viewMount ? JSON.stringify(flat(viewMount).slice(0, 90)) : 'null'}）`)
/* 🔄 2026-10-01（用户第三次报「条数时不时变化 · 刷新又正常」）：延迟重读由**一枪 6 秒**
   改成**退避阶梯**。判据跟着换锚 —— ⛔ 不是删掉：
   · "≥3s"那条**留着**，只是从"某一次 `setTimeout(x, 6000)` 的实参"改成**阶梯的首枪**；
   · **新增**"至少两枪 + 逐枪拉开"（一枪不够：6s 是按 HTTP 的 ~4s 留的余量，
     而 stdio 发现要**现起子进程**，`npx` 冷缓存十几秒很正常 ⇒ 一枪必落空）；
   · **新增**"读到外部行就停" —— 它在 `reaskLater` **函数体里**，⛔ 不在 `onMounted` 里，
     所以下面 `reaskFn` 另取一份切片（只扫 `viewMount` 会漏掉这条判据）。
   ⚠️ 原来那个 `/setTimeout\([^,]*,\s*([0-9]+)\)/` 现在**取不到数**了（第二实参是变量
   `REASK_DELAYS[reaskIdx++]`）⇒ 判 0 ⇒ 旧断言会**假红**，这正是"锚跟着实现换"的原因。 */
const retryDelays = ((/const REASK_DELAYS = \[([0-9,\s]+)\]/.exec(code) || [])[1] || '')
  .split(',').map(s => Number(s.trim())).filter(n => n > 0)
assert(retryDelays.length >= 2 && retryDelays[0] >= 3000
  && retryDelays.every((d, i) => i === 0 || d > retryDelays[i - 1])
  && /if \(!hasExternal\.value\) reaskLater\(\)/.test(viewMount || ''),
  '⑱ 🔴 一个外部行都没有时**退避重试**：阶梯至少**两枪**、首枪 ≥3s、逐枪**拉开**'
  + '（实测后台刷新 ~4s 才落地；而 stdio 要现起子进程、十几秒起步 ⇒ 一枪必落空），'
  + '且**只在没有外部行时**才起（判据 `hasExternal`）。⛔ 不是轮询：'
  + `不设条件、或排成固定间隔的循环，这一屏就会一直向服务端要（实得 ${retryDelays.join('/') || '没排'}）`)
const reaskFn = sliceOf(code, jsAst, isFn('reaskLater'))
assert(!!reaskFn && /if \(!hasExternal\.value\) reaskLater\(\)/.test(reaskFn)
  && /reaskIdx >= REASK_DELAYS\.length/.test(reaskFn),
  '⑱ 🔴 那把阶梯**有顶、且拿到就收工**：重排那一句必须挂 `!hasExternal` 的判据、'
  + '而且总量受 `REASK_DELAYS.length` 夹住 —— 少了任何一条，这一屏在**真的没有外部能力**的'
  + '空间上（左栏关掉了 / 平台没配）会一直向服务端要，而屏上看起来一切正常'
  + `（实得 ${reaskFn ? JSON.stringify(flat(reaskFn).slice(0, 90)) : 'null'}）`)
assert(/clearTimeout/.test(String(viewUnmount || '')),
  '⑱ 那把定时器在 `onUnmounted` 里**清掉**（离开这一屏还留着的话，它会对着'
  + `一个已经拆掉的组件再发一次请求；实得 ${viewUnmount ? JSON.stringify(flat(viewUnmount).slice(0, 60)) : 'null'}）`)
/* ⚠️ 与上一条**成对**：定时器回调里有 `await`，而"离开这一屏"可能正落在那次 await 中间
   ⇒ 那次 `clearTimeout` 拦不住**已经在跑**的回调，它醒来会再排一枪。判据是 `alive` 闩。 */
assert(!!reaskFn && /if \(!alive/.test(reaskFn) && /alive = false/.test(String(viewUnmount || '')),
  '⑱ 🔴 卸载后**正在跑**的那次回调不许再排一枪（`alive` 闩 + `onUnmounted` 里落下它）—— '
  + '只清定时器不够：回调里有 `await`，`clearTimeout` 管不到已经在执行的那一次'
  + `（实得 ${reaskFn ? JSON.stringify(flat(reaskFn).slice(0, 70)) : 'null'}）`)

// ── ⑲ 🆕 筛选栏 + 汇总数（2026-09-29 用户：「列表需要添加筛选栏，以及汇总数展示」）──
/* 用户原话见文件头。这一屏的行数会随平台配置长（内置 17 + 外部**每包一行**），而这张表
   以前没有搜索、没有汇总 ⇒ 前两轮「外部工具没有显示」的报障都落在"清单里到底有什么"上。

   🔴 本节的三条判据都不是"样式好不好看"：

   1. **读写那一轴是四档，⛔ 不是两档（只读 / 会写）。** `SE.unknown`＝「对方**什么都没说**」
      的只读性，它与 `ro`（对方明确标了只读）必须分得开 —— 压成两档 = 把那批"不知道"
      静默伪装成"确定只读"，而那正是 `SE` / `KIND` / `.chip.unk` 全套设计要防的错
      （agent.css 那条注释：都染成红 = 把唯一值得看的信号稀释掉；反过来同样成立）。
      ⇒ 判据是**跑起来**的：`matchRow(未声明的行, '', '', 'ro')` 必须 `false`
      （纯文本断言只能证明"某个键名还写在文件里"，证不了"那一桶真的选得出来"）。
   2. **「共 N 项 · 内置 X · 外部 Y」是**全量**口径，「筛出 M」才随筛选变。** 两个数混成一个，
      用户就再也分不清"是我筛掉了"还是"平台就这么多"。
   3. **两种"空"不许合成一句**：`!app.tools.length`＝"这一屏一个工具都没有"（既有 banner，
      带服务端原因）；`!shown.length`＝"**你自己筛掉了**"。合成一句的处置方向正好相反
      （改筛选 vs 找管理员）。

   🔴 沿用 ⑯ 的手法：把 `matchRow` 连同 `SE` / `KIND` / 两张选项表**抠出来执行**。
   ⚠️ `varSource` 回的是**初始化那一截**（⛔ 不是整条声明）⇒ 必须自己补 `const`
   （⑯ 那段注释记着这个坑：少了它一跑就是 `SE is not defined`，而且被 `catch` 住之后
   长得就像"抠不出来"）。 */
const seOptsSrc = varSource('SE')
const kindOptsSrc = varSource('KIND')
const kindOptsVar = varSource('KIND_OPTS')
const effOptsVar = varSource('EFF_OPTS')
const matchFnSrc = fnSource('matchRow')
let matchRow = null
let EFF_OPTS = null
let KIND_OPTS = null
let SE_EXEC = null
let KIND_EXEC = null
try {
  if (seOptsSrc && kindOptsSrc && kindOptsVar && effOptsVar && matchFnSrc) {
    const built = new Function(
      `const KIND = ${kindOptsSrc}\nconst SE = ${seOptsSrc}\n`
      + `const KIND_OPTS = ${kindOptsVar}\nconst EFF_OPTS = ${effOptsVar}\n`
      + `${matchFnSrc}\nreturn { m: matchRow, k: KIND_OPTS, e: EFF_OPTS, s: SE, K: KIND }`)()
    matchRow = built.m
    KIND_OPTS = built.k
    EFF_OPTS = built.e
    SE_EXEC = built.s
    KIND_EXEC = built.K
  }
} catch (e) { matchRow = null }
assert(typeof matchRow === 'function' && Array.isArray(EFF_OPTS) && Array.isArray(KIND_OPTS),
  '⑲ 阳性对照：`SE` / `KIND` / `KIND_OPTS` / `EFF_OPTS` / `matchRow` 五个都取到，且抠出来的'
  + '源码真能跑（取不到就跑不起来时，下面十几条会**静默跳过** —— 那种全绿与"真的没问题"'
  + '长得一模一样）')
if (typeof matchRow === 'function') {
  const row = (name, cls, eff, desc) => ({ name, description: desc || '', kind: { cls }, eff: { cls: eff } })
  const R_IN = row('查业务库', 'in', 'ro', '列出本空间的知识库')
  const R_EXT_RO = row('mcp__demo__a', 'ext', 'ro', '只读的外部工具')
  const R_UNK = row('mcp__demo__z', 'ext', 'unk', '对方没说读写性')
  const R_RW = row('mcp__demo__b', 'ext', 'rw', '会写的外部工具')
  assert(matchRow(R_IN, '', '', '') === true && matchRow(R_UNK, '   ', '', '') === true,
    '⑲ 三个维度都空（含只有空格）⇒ **一行都不筛掉**（这是"没在筛"这个状态的定义）')
  assert(matchRow(R_EXT_RO, 'MCP__DEMO__A', '', '') === true,
    '⑲ 🔴 搜索**大小写不敏感**（`mcp__` 前缀是小写、而用户多半直接敲大写）')
  assert(matchRow(R_IN, '知识库', '', '') === true,
    '⑲ 🔴 搜索**也搜介绍**（`description`）—— 只搜名字的话，用户按"记得的那句话"搜不到，'
    + '而那一格正是列表上唯一的散文')
  assert(matchRow(R_IN, '', 'in', '') === true && matchRow(R_EXT_RO, '', 'in', '') === false
    && matchRow(R_EXT_RO, '', 'ext', '') === true,
    '⑲ 类型维按 `kind.cls` 真的把内置/外部分开（⛔ 不是只看有没有传参）')
  assert(matchRow(R_RW, '', '', 'rw') === true && matchRow(R_RW, '', '', 'ro') === false,
    '⑲ 「可写」那一档真的只放可写的行')
  assert(matchRow(R_UNK, '', '', 'unk') === true && matchRow(R_UNK, '', '', 'ro') === false,
    '⑲ 🔴 「未声明只读性」是**独立的一档**：「对方什么都没说」的那批行只能选进 `unk`，'
    + '⛔ **绝不许被吞进「只读」** —— 那等于把"不知道"渲染成"确定只读"')
}
if (Array.isArray(EFF_OPTS)) {
  assert(EFF_OPTS.map(o => o.v).join(',') === ',ro,rw,unk',
    `⑲ 🔴 读写那一组是**四档**（全部 / 只读 / 可写 / 未声明；实得 ${JSON.stringify(EFF_OPTS.map(o => o.v))}）`
    + ' —— 压成两档就会让未声明那批只在「全部」里看得到')
  /* ⚠️ 取值走 `at()`：档数被改少时（变异 T42）直接取 `EFF_OPTS[3].t` 会**抛**，
     而抛在收尾之前 ⇒ 后面九十多条一条都不跑（本文件开头那条纪律：意料之外的形状
     报红、⛔ 不抛异常）。 */
  const at = i => ((EFF_OPTS[i] || {}).t)
  assert(SE_EXEC && EFF_OPTS.length === 4 && at(1) === SE_EXEC.read.short && at(2) === SE_EXEC.write.short
    && at(3) === SE_EXEC.unknown.short,
    '⑲ 🔴 四档的标签**派生自 `SE`**（`SE.read/write/unknown.short`），⛔ 不是另写的第二份字面量'
    + ' —— 两份写法迟早有一份没人改，"筛选说的"和"列里说的"就不是同一件事了')
}
if (Array.isArray(KIND_OPTS)) {
  assert(KIND_OPTS.map(o => o.v).join(',') === ',in,ext' && KIND_EXEC
    && KIND_OPTS[1].t === KIND_EXEC.builtin.label && KIND_OPTS[2].t === KIND_EXEC.external.label,
    '⑲ 类型那一组是**三档** 全部 / 内置 / 外部，且两个词的来源是 `KIND.*.label`'
    + `（⛔ 不是「内部」那一类另起的词；实得 ${JSON.stringify(KIND_OPTS.map(o => o.t))}）`)
}
const fltAll = exactClass(tpl, 'tv-flt')
assert(fltAll.length === 1,
  `⑲ 模板里 \`.tv-flt\` 恰好 1 处（实得 ${fltAll.length}）`)
const fltEl = fltAll[0]
if (fltEl && listEl) {
  const listKids = elementsOf(listEl)
  assert(listKids[0] === fltEl && listKids.indexOf(headEl) > 0,
    `⑲ 🔴 筛选栏是 \`.tv-list\` 的**第一个子元素**、在表头之前（实得第 `
    + `${listKids.indexOf(fltEl)} 个；表头在第 ${listKids.indexOf(headEl)} 个）`)
  assert(condSource(fltEl) === null,
    `⑲ 🔴 筛选栏**自己不带条件**：它靠 \`.tv-list\` 那条 \`v-else\` 兜三态 ⇒ 读取中 / 没读到 /`
    + ` 一个都没有这三态下**不可能**出现一条筛选栏（实得 ${JSON.stringify(condSource(fltEl))}）`)
}
/* 🆕 第十六批（2026-09-30 用户：「上方的筛选，能不能改为下拉筛选项」）：两组**原生
   `<select>`**，替掉原来的两组分段按钮。下面四条判据**全部按组定位**（`fltGroups[0]` /
   `[1]`），⛔ 不是"两个下拉里有一个满足" —— 逐条理由见每条 assertion 自己的注释。
   ⚠️ 为什么"**原生**"这两个字是承重的：自绘浮层**真的会**被 `.tv-list` 的
   `overflow:hidden` 裁掉（本仓既有红线，`.tools-hint-btn` 那扇浮层因此挂在根节点上）；
   原生 `<select>` 的弹层是浏览器/系统在**页面绘制树之外**画的一层，不受祖先 overflow
   约束 —— 但这是**规格推理**，本仓**没有任何装置能验**它（无头 Chrome 不绘制原生弹层；
   `toolsview_render_smoke_check.js` 跑的是**空态** ⇒ 筛选栏根本不在那条渲染路径上）
   ⇒ 只能真机看一眼，记账在 `pending-browser-verification.md`。
   🔴 唯一能把它变成"**真的**会被裁"的写法，是给控件加 `size` / `multiple`（那一瞬它就从
   "弹出层"变成**页内列表框**）⇒ 下面有一条专门守它，因为别的判据一条都不会红。 */
const segs = exactClass(tpl, 'tv-flt-seg')
const sels = exactClass(tpl, 'tv-flt-sel')
const fltGroups = exactClass(tpl, 'tv-flt-g')
assert(sels.length === 2 && segs.length === 0,
  `⑲ 两组下拉：类型 + 读写（实得 ${sels.length} 个 \`.tv-flt-sel\`），且旧的分段按钮形态`
  + `**一个不剩**（实得 ${segs.length} 个 \`.tv-flt-seg\` —— 退回旧形状就命中这条）`)
/* 组名**可见**：两组都以「全部」开头 ⇒ 没有组名的话用户分不清哪个「全部」是哪一个。
   ⚠️ 本仓 `frontend-agent/src` 里 `role` / `aria-` 是 0 处（不发明那套约定）⇒
   可读性只能靠**看得见的字**，这两个词与表头逐字同词。 */
const lbTxts = exactClass(tpl, 'tv-flt-lb').map(e =>
  (e.children || []).filter(c => c.type === 2).map(c => c.content || '').join(''))
assert(lbTxts.length === 2 && lbTxts[0] === '类型' && lbTxts[1] === '读写',
  `⑲ 🔴 两组各有一个**看得见**的组名、且与表头逐字同词（类型 / 读写；实得 ${JSON.stringify(lbTxts)}）`)
if (sels.length === 2 && fltGroups.length === 2) {
  const inGroup = (g, cls) => elementsOf(g).find(k => exactClass(k, cls).includes(k))
  const s0 = inGroup(fltGroups[0], 'tv-flt-sel')
  const s1 = inGroup(fltGroups[1], 'tv-flt-sel')
  const optOf = s => elementsOf(s).find(k => k.tag === 'option')
  const o0 = optOf(s0)
  const o1 = optOf(s1)
  const valOf = o => propSource(o, 'bind', 'value')
  /* ⚠️ 判据**不是**"模板里有几个 `<select>`"：每组只有**一个**控件，3 档 / 4 档靠
     **`<option>` 上的** `v-for` 展开 ⇒ 数元素个数恒得 1。真实结构是"这一组渲染自哪张
     选项表"，而那条 `v-for` 在 `<option>` 上（⛔ 不在 `<select>` 上 —— 本批第一版就
     写错过，现象是两个 `null`）；档数在**执行出来的数组**上判（上面那两条）。 */
  assert(!!s0 && !!s1 && s0.tag === 'select' && s1.tag === 'select'
    && /^v-for="o in KIND_OPTS"$/.test(propSource(o0, 'for') || '')
    && /^v-for="o in EFF_OPTS"$/.test(propSource(o1, 'for') || ''),
    '⑲ 🔴 第一组（类型）渲染自 `KIND_OPTS`、第二组（读写）渲染自 `EFF_OPTS`，且两个控件都是'
    + '原生 **`<select>`** —— 词表在脚本里**只有一份**（由 `KIND` / `SE` 派生），'
    + `模板里⛔ 不许再写一遍中文（实得 ${JSON.stringify([propSource(o0, 'for'), propSource(o1, 'for')])}）`)
  /* 🔴 定位到**轴**：⛔ 别写成"∈ {fKind, fEff}" —— 那样两组**绑到同一根轴**（读写下拉改的
     是类型）照样绿，而那个控件选得动、界面看着一切正常。 */
  assert(/^v-model="fKind"$/.test(propSource(s0, 'model') || '')
    && /^v-model="fEff"$/.test(propSource(s1, 'model') || ''),
    '⑲ 🔴 第一组绑 `fKind`、第二组绑 `fEff`（**按组精确**）—— 少了这条，下拉可以绑到一个'
    + `新 ref 上：控件渲染得出来、选得动，而筛选**什么都不做**（实得 `
    + `${JSON.stringify([propSource(s0, 'model'), propSource(s1, 'model')])}）`)
  /* 🔴 全仓**唯一**看得见 `size` / `multiple` 的地方（见本节开头那段）：这两个属性把控件
     从"弹出层"变回**页内列表框** ⇒ 那一刻 `.tv-list{overflow:hidden}` 会**真的**裁掉它。 */
  const boxed = e => [staticAttr(e, 'size'), staticAttr(e, 'multiple'),
    propSource(e, 'bind', 'size'), propSource(e, 'bind', 'multiple')]
  assert(!!s0 && !!s1 && boxed(s0).every(x => x === null) && boxed(s1).every(x => x === null),
    '⑲ 🔴 两个下拉都**不带** `size` / `multiple` —— 加上任一，浏览器就不画那种"弹出层"了，'
    + '而是把控件变成**页内列表框**；那时祖先 `.tv-list{overflow:hidden}` 会**真的**裁掉它，'
    + '而档数 / 选项表 / 绑定 / 选项值四条判据**一条都不会红**'
    + `（实得 ${JSON.stringify([boxed(s0), boxed(s1)])}）`)
  /* 🔴 `:value="o.v"` —— 少了它，DOM 里那个 option 的 value **退回选项文本**（`"内置"`），
     而 `matchRow` 拿 `kind.cls`（`"in"` / `"ext"`）比 ⇒ **每一档都筛出 0 行**；界面却
     看着**完全正确**（下拉会动、列表变空、"没有符合条件的能力"那句还正好是对的）。 */
  assert(!!o0 && !!o1 && /^:value="o\.v"$/.test(valOf(o0) || '')
    && /^:value="o\.v"$/.test(valOf(o1) || ''),
    '⑲ 🔴 每个 `<option>` 都显式绑 `:value="o.v"` —— ⛔ 不绑 / 绑成 `o.t` 的话，DOM 值会退回'
    + `**选项文本**，于是每一档都筛出 0 行而界面上看不出（实得 ${JSON.stringify([valOf(o0), valOf(o1)])}）`)
  /* 🔴 **执行型**（上面那条只证明"模板里写着 `o.v`"，证不了"那些 `v` 真的筛得出东西"）：
     把两张选项表逐个喂给 `matchRow` —— 一个 `v` 一行都选不出来，就是**死档**。 */
  if (typeof matchRow === 'function' && Array.isArray(KIND_OPTS) && Array.isArray(EFF_OPTS)) {
    const mkRow = (cls, eff) => ({ name: 'x', description: '', kind: { cls }, eff: { cls: eff } })
    const kindOK = KIND_OPTS.every(o => matchRow(mkRow(o.v || 'in', 'ro'), '', o.v, '') === true)
    const effOK = EFF_OPTS.every(o => matchRow(mkRow('ext', o.v || 'ro'), '', '', o.v) === true)
    assert(kindOK && effOK,
      '⑲ 🔴 两张选项表里的**每一个 `v` 都真的是一档能选中的过滤值**（真跑 `matchRow`）—— '
      + '把 `v` 换成选项文本（`"内置"` / `"只读"`）就一条都选不出来，而模板、档数、绑定'
      + `三处判据全绿（实得 kind=${kindOK} / eff=${effOK}）`)
  }
}
/* 🔴 「清除」按钮：本批把它的类名从与分段按钮**共用**的 `.tv-flt-b` 换成**独占**的
   `.tv-flt-clear`。理由不是审美 —— 旧名改完只剩它一个消费者，谁 grep 到都可能"顺手
   清理"掉那条 CSS，而**全仓没有第二条断言看得见它** ⇒ 界面静默退回 UA 默认灰按钮
   （深色主题下尤其难看），源码检查、构建、CI 全绿。 */
const clrEls = exactClass(tpl, 'tv-flt-clear')
const clrEl = clrEls[0]
assert(clrEls.length === 1 && !!clrEl && /^v-if="fltOn"$/.test(condSource(clrEl) || '')
  && hasStatic(clrEl, 'type', 'button')
  && /^@click="clearFlt\(\)"$/.test(propSource(clrEl, 'on', 'click') || ''),
  '⑲ 🔴 「清除」恰好一颗、`v-if="fltOn"`、`type="button"`、点了就是 `clearFlt()` —— '
  + '四个条件缺一个都会让它"看着还在、按下去不对"（实得 '
  + `${JSON.stringify([clrEls.length, condSource(clrEl), propSource(clrEl, 'on', 'click')])}）`)
/* 分组包着组名 + 那个下拉 ⇒ `flex-wrap` 换行时它们一起换行，⛔ 不让组名掉到下一行去 */
assert(fltGroups.length === 2
  && sels.every(s => fltGroups.some(g => exactClass(g, 'tv-flt-sel').includes(s)))
  && /display:inline-flex/.test(ruleBody(css, '.tv-flt-g') || ''),
  `⑲ 组名与它那个下拉**包在同一组里**（窄屏换行时不会分家；实得 ${fltGroups.length} 组）`)
/* 🔴 **模板里删了、CSS 留着**的样子最像"没事"：`.tv-flt-seg` 那两条规则没有任何消费者，
   而本文件别的断言也看不见它们（探针里那份**手工副本**更是靠它们继续"看着正常"）。 */
assert(ruleBody(css, '.tv-flt-seg') === null && ruleBody(css, '.tv-flt-b') === null,
  '⑲ 🔴 分段按钮那两条 CSS（`.tv-flt-seg` / `.tv-flt-b`）**已删干净** —— 留着就是死代码，'
  + '而且会让探针里那份旧副本继续渲染得像真的（实得 '
  + `${JSON.stringify([ruleBody(css, '.tv-flt-seg'), ruleBody(css, '.tv-flt-b')])}）`)
const selRule = ruleBody(css, '.tv-flt-sel')
assert(!!selRule && /border:1px solid var\(--c-border\)/.test(selRule)
  && /border-radius:var\(--radius-sm\)/.test(selRule),
  '⑲ 🔴 下拉那条 CSS（`.tv-flt-sel`）有**边框 + 圆角**（与紧邻的搜索框同族）—— 白底卡片上'
  + `少了边框就看不见这个控件的边界，而它是这一栏唯一能按的东西（实得 ${JSON.stringify(selRule)}）`)
assert(ruleBody(css, '.tv-flt-clear') !== null,
  '⑲ 🔴 「清除」的 CSS（`.tv-flt-clear`）在 —— 类名改成独占之后，这条规则是它**唯一**的'
  + '样式来源（删了它就退回 UA 默认灰按钮）')
const qEl = exactClass(tpl, 'tv-flt-in')[0]
assert(!!qEl && /^v-model="q"$/.test(propSource(qEl, 'model') || ''),
  `⑲ 搜索框绑的是 \`q\`（实得 ${qEl ? JSON.stringify(propSource(qEl, 'model')) : 'null'}）`)
/* ⚠️ 第十二批起循环源从 `shown` 变成 **`paged`**（`shown` 再切一页）—— 判据没变，
   只是多了一层：忘了接上 `shown`（直接渲染 `rows`）与忘了接上换页是**同一类错**，
   两条都落在这里（`paged` 的构造另有 ㉔ 钉着）。 */
assert(/v-for="t in paged"/.test(tplNoComment) && !/v-for="t in rows"/.test(tplNoComment),
  '⑲ 🔴 清单渲染的是**筛过 + 换过页的**那一份（`v-for="t in paged"`）—— 忘了换循环源的话，'
  + '筛选栏按下去什么都不会发生，而界面一点错都不报')
/* 两种"空"必须分开（见本节开头第 3 条） */
const noneHit = re => {
  let hit = null
  if (listEl) walk(listEl, n => {
    if (hit || n.type !== ELEM) return
    const own = (n.children || []).filter(c => c.type === 2).map(c => c.content || '').join('')
    if (re.test(own)) hit = n
  })
  return hit
}
const fltNone = noneHit(/没有符合条件的能力/)
assert(!!fltNone && /^v-if="!shown\.length"$/.test(condSource(fltNone) || ''),
  '⑲ 🔴 筛选空态的门是 `!shown.length`（**筛没了**），与上面那条 `!app.tools.length`'
  + '（这一屏一个工具都没有）是**两个门、两句不同的话** —— 合成一句 = 把"你自己筛掉了"'
  + `渲染成"这个空间没有能力"，处置方向正好相反（实得 ${JSON.stringify(condSource(fltNone))}）`)
/* 汇总数：本地现算 + 两个口径都在 */
const capSrc = flat(varSource('cap'))
assert(/app\.tools\.length/.test(capSrc) && !/app\.api\(/.test(capSrc) && !/\.count\b/.test(capSrc),
  '⑲ 🔴 汇总数**本地从 `app.tools` 现算**（⛔ 不调接口、⛔ 不读后端那个 `count`：'
  + '它是目录条数，与"这一屏渲染了几行"是两回事，多一个读面就多一处能不同步的地方）'
  + `（实得 ${capSrc.slice(0, 90)}）`)
assert(/共/.test(capSrc) && /筛出/.test(capSrc) && /内置/.test(capSrc) && /外部/.test(capSrc),
  '⑲ 🔴 汇总小字里**两个口径都在**：「共 N 项 · 内置 X · 外部 Y」是**全量**，'
  + '「筛出 M」才随筛选变 —— 混成一个数，用户就分不清"是我筛掉了"还是"平台就这么多"'
  + `（实得 ${capSrc.slice(0, 90)}）`)
/* 右栏跟着筛选走（用户拍板：自动切到结果第一项） */
const watchSrc = sliceOf(code, jsAst, isCall('watch'))
assert(!!watchSrc && /selName\.value = list\[0\]\.name/.test(flat(watchSrc)),
  '⑲ 🔴 右栏跟着筛选走：结果里没有当前选中项时切到**结果第一项的名字**'
  + '（`selName.value = list[0].name`）—— ⛔ 不是下标、⛔ 不是整个对象：'
  + `选中的键是名字（检查 ⑤ 同一口径）（实得 ${watchSrc ? JSON.stringify(flat(watchSrc).slice(0, 90)) : 'null'}）`)
assert(!!watchSrc && /if \(!list\.length\) return/.test(flat(watchSrc)),
  '⑲ 0 命中时**不动** `selName`（清单是空的，没有"第一项"）—— 那一种交给右栏那句灰字')
const dNone = exactClass(tpl, 'tv-d-none')
assert(dNone.some(e => /当前筛选没有匹配的能力/.test(JSON.stringify(e.children))),
  '⑲ 0 命中时右栏如实说一句（⛔ 不把 `cur` 的回落露出来 —— 那会显示一个**清单里根本没有的行**）')
/* CSS */
const fltRule = ruleBody(css, '.tv-flt')
assert(!!fltRule && /flex-wrap:wrap/.test(fltRule) && /border-bottom/.test(fltRule),
  '⑲ 🔴 筛选栏那条 CSS 在，且 **`flex-wrap:wrap`**（窄屏要能折行，否则右边那行汇总小字'
  + `会被挤出去）+ 一条分隔线（它与表头/行是同一张卡里的三节）（实得 ${JSON.stringify(fltRule)}）`)
const fltNumRule = ruleBody(css, '.tv-flt-n')
assert(!!fltNumRule && /margin-left:auto/.test(fltNumRule),
  '⑲ 汇总小字**靠右**（`margin-left:auto`）—— 用户要的是"筛选栏右侧一行小字"'
  + `（实得 ${JSON.stringify(fltNumRule)}）`)
assert(ruleBodies(css, '.tv-head,.tv-row').length === 2,
  '⑲ 🔴 `.tv-head,.tv-row` 那份栅格在文件里仍然**恰好两份**（外层 + `@media`）—— '
  + '筛选栏走 flex，⛔ 别再添第三份（⑫ 数的是每一份的轨道数，多一份会让"改一处漏一处"'
  + `更难看出来；实得 ${ruleBodies(css, '.tv-head,.tv-row').length}）`)

// ── ⑳ 🆕 外部行的"一眼可见"标记（2026-09-29 用户：「如果是外部的话，对应行能不能做点
//        特殊的标识，让人一眼看出来呢，有好的想法吗」）────────────────────────────
/* 用户拍板的两处标记：
     · **名字前缀灰**：外部工具名的平台前缀那一截单独上色（`--c-text-muted` + 常规字重），
       余下仍是原来的粗体等宽 —— 一列灰名字里，"这一段是平台拼出来的"一眼可见；
     · **外部药丸实心**：第三格 `.tv-kind.ext` 从浅底改成**实心主色**。

   🔴 四条不是"好不好看"的判据：

   1. **一切只切前缀，且 `pre + rest` 必须逐字等于原名字。** 名字是这一屏的主键
      （`:key` / `selName` 同一口径），切错一个字符就是**另一行**；⛔ 绝不去反解
      `mcp__a__b__c` 的边界（`KIND` 上面那段注释：反解有歧义）⇒ 判据是**跑起来**的。
   2. **内置行不切**：`nameOf` 对每一行都会被调，内置行拿到的必须是 `{pre:'', rest:整串}`。
      恒切的话内置工具名被**砍掉头几个字符**（`schema_reindex` 显示成 `reindex`），
      而那看起来就像"名字本来就长这样" —— 全屏唯一会红的地方就是这里。
   3. **主色底上的字走 `--c-on-accent`，⛔ 不写死 `#fff`**（agent.css:55 那段注释：深色主题下
      主色被提亮，白字压上去只剩 2.98:1）。⚠️ 这是"能过闸门"的形状：
      `test_agent_css_scale.py::test_文字色只准走_token_或白` **放行 `#fff`**。
   4. **内置那档保持浅底**：两档长得一样，标识就等于没做。

   装置：与 ⑯ / ⑲ 同一手法（`varSource` 回的是**初始化那一截** ⇒ 自己补 `const`；
   `isExternal` 是 `nameOf` 的依赖，⛔ 不能漏 —— 漏了就是 `isExternal is not defined`
   被 `catch` 住，长得像"抠不出来"）。 */
const pyInitSrc = fs.readFileSync(path.join(REPO, 'src/octoever/mcp_ext/__init__.py'), 'utf8')
const pyPrefix = (/^PREFIX = "([^"]+)"/m.exec(pyInitSrc) || [])[1] || null
const extPrefixInit = varSource('EXT_PREFIX')
assert(!!pyPrefix && !!extPrefixInit && extPrefixInit.replace(/["']/g, '') === pyPrefix,
  '⑳ 🔴 平台前缀在前后端**逐字同形**：前端 `EXT_PREFIX` ＝ 后端 `mcp_ext/__init__.py` 的 '
  + `\`PREFIX\`（后端是唯一实现）—— 漂开的话这一屏会把一个**不存在的**前缀染灰、切掉，`
  + `而界面上只是"名字看着有点怪"（实得 ${JSON.stringify(extPrefixInit)} vs ${JSON.stringify(pyPrefix)}）`)
const nameFnSrc = fnSource('nameOf')
let nameOf = null
try {
  if (extPrefixInit && nameFnSrc) {
    nameOf = new Function(
      `const EXT_PREFIX = ${extPrefixInit}\n${isExtBody}\n${nameFnSrc}\nreturn nameOf`)()
  }
} catch (e) { nameOf = null }
assert(typeof nameOf === 'function',
  '⑳ 阳性对照：`EXT_PREFIX` / `isExternal` / `nameOf` 三段都抠得出来、拼起来真能跑'
  + '（取不到就跑不起来时，下面几条会**静默跳过** —— 那种全绿与"真的没问题"长得一样）')
if (typeof nameOf === 'function' && pyPrefix) {
  const R_EXT = nameOf({ name: pyPrefix + 'demo__lorem' })
  assert(R_EXT.pre === pyPrefix && R_EXT.rest === 'demo__lorem',
    `⑳ 🔴 外部行切出来的是 \`{pre: 平台前缀, rest: 余下}\`（实得 ${JSON.stringify(R_EXT)}）`)
  const R_IN = nameOf({ name: 'list_datasources' })
  assert(R_IN.pre === '' && R_IN.rest === 'list_datasources',
    '⑳ 🔴 **内置行不切**：它拿到的必须是 `{pre: \'\', rest: 整串}` —— 恒切的话内置工具名会被'
    + '砍掉头几个字符（`schema_reindex` 显示成 `reindex`），看起来就像"名字本来就长这样"'
    + `（实得 ${JSON.stringify(R_IN)}）`)
  /* 🔴 无损：名字是主键 ⇒ 两截拼回去必须**逐字等于原串**（含只有前缀、含带下划线的名字）。 */
  const NAMES = ['list_datasources', pyPrefix + 'demo__lorem', pyPrefix + 'a__b__c', pyPrefix]
  const losing = NAMES.filter(n => { const r = nameOf({ name: n }); return r.pre + r.rest !== n })
  assert(losing.length === 0,
    `⑳ 🔴 \`pre + rest\` 逐字等于原名字（切错一个字符就是**另一行**；`
    + `实得丢字的 ${JSON.stringify(losing)}）`)
}
/* 模板：名字格里嵌着那一截，可视文本只有 `pre` ＋ `rest` 两段。 */
const nmCell = rowEl ? elementsOf(rowEl).find(k => exactClass(k, 'tv-name').includes(k)) : null
const prefEl = nmCell ? elementsOf(nmCell).find(k => exactClass(k, 'tv-name-p').includes(k)) : null
assert(!!prefEl, '⑳ 名字格里嵌了一截 `.tv-name-p`（前缀那一段）')
if (prefEl) {
  assert(/^v-if="t\.nm\.pre"$/.test(propSource(prefEl, 'if') || ''),
    `⑳ 前缀那截带 \`v-if="t.nm.pre"\`（内置行那一截是空串；`
    + `实得 ${JSON.stringify(propSource(prefEl, 'if'))}）`)
  assert(/t\.nm\.pre/.test(JSON.stringify(prefEl.children)),
    `⑳ 前缀那截渲染的是 \`t.nm.pre\`（与脚本同一来源；实得 ${JSON.stringify(prefEl.children)}）`)
}
if (nmCell) {
  /* ⚠️ 只看**直接的非元素子节点**：`JSON.stringify(children)` 会把嵌进去的 `.tv-name-p`
     一起序列化 ⇒ 那样判不出"整串 `t.name` 有没有被写第二遍"。
     🔴 而 `{{ x }}` **独占一段**时是 **type 5（INTERPOLATION）**、⛔ 不是 type 2
     （解析器在插值处切段：两侧还有字面量时剩下的那截才是 TEXT）—— 只收 type 2 会拿到**空串**，
     于是"可视文本是不是这两截"这条断言永远红或永远绿，两种错法看起来都像
     "模板里没写文本"（本批实测：`filter(c => c.type === 2)` 对
     `</span>{{ t.nm.rest }}</span>` 回 `""`）。 */
  const nmText = (nmCell.children || []).filter(c => c.type === 2 || c.type === 5)
    .map(c => (typeof c.content === 'string' ? c.content : (c.content && c.content.content) || ''))
    .join('')
  /* 🆕 2026-11-27（客户侧可用性批）：正文那截由 `t.nm.rest` 换成 `t.dn`（人话名，
     查不到回落 `rest`）。判据本身没变松 —— 仍是"只渲染 `rows` 算好的那一份、
     ⛔ 不写整串 `t.name`"，只是那一份换成了显示名。 */
  assert(/t\.dn/.test(nmText) && !/t\.name/.test(nmText),
    '⑳ 🔴 名字格的可视文本是 `pre` ＋ `dn` 两截，⛔ 不再写一份 `t.name` —— 写整串的话'
    + '外部行会把前缀显示**两遍**（`mcp__mcp__demo__lorem`）；`:title="t.name"` 是属性、'
    + `不在文本里（实得 ${JSON.stringify(nmText)}）`)
}
/* 🆕 2026-11-27：`nm` 与 `dn` **同出一处** —— `dn` 必须是 `cnOf(name)` 回落 `nm.rest`，
   ⛔ 不是模板里再拼一次。拼两处的漂移形态：列里显示中文、右栏标题显示 id，两边都像对的。 */
const rowsSrcFlat = flat(varSource('rows'))
assert(/const nm = nameOf\(t\)/.test(rowsSrcFlat)
  && /dn:\s*cnOf\(t\.name\) \|\| nm\.rest/.test(rowsSrcFlat)
  && (rowsSrcFlat.match(/nameOf\(t\)/g) || []).length === 1,
  '⑳ 🔴 `rows` 里 `nameOf(t)` **恰好一次**，`dn` 由它派生（`dn: cnOf(t.name) || nm.rest`）'
  + ' —— 与 `kind` / `eff` / `intro` 同一手法：模板里只渲染，⛔ 不就地调 `nameOf(t)`'
  + `（那会变成第二处判据）（实得 ${JSON.stringify(rowsSrcFlat.slice(0, 200))}）`)
/* CSS */
const prefRule = ruleBody(css, '.tv-name-p')
assert(!!prefRule && /color:var\(--c-text-muted\)/.test(prefRule) && /font-weight:400/.test(prefRule),
  '⑳ 🔴 前缀那截**变轻**（`--c-text-muted` ＋ `font-weight:400`）—— `.tv-name` 是 600 粗体，'
  + '不写 `font-weight` 的话那截只换了颜色、粗细还在，"平台拼的"与"工具自己叫的"仍分不开'
  + `（实得 ${JSON.stringify(prefRule)}）`)
const extKindRule = ruleBody(css, '.tv-kind.ext')
assert(!!extKindRule && /background:var\(--c-accent\)/.test(extKindRule)
  && /color:var\(--c-on-accent\)/.test(extKindRule),
  '⑳ 🔴 「外部」那颗药丸是**实心主色**（`--c-accent` ＋ `--c-on-accent`）—— '
  + '⛔ 别写死 `#fff`：深色主题下主色被提亮，白字压上去只剩 2.98:1（agent.css:55 那段注释），'
  + `而 \`test_文字色只准走_token_或白\` 会放行 \`#fff\`（实得 ${JSON.stringify(extKindRule)}）`)
assert(!!extKindRule && !/--c-accent-light/.test(extKindRule),
  `⑳ 外部那颗药丸**不再是浅底**（浅底与内置那档分不开，标识等于没做；实得 ${JSON.stringify(extKindRule)}）`)
const inKindRule = ruleBody(css, '.tv-kind.in')
assert(!!inKindRule && !/var\(--c-accent\)/.test(inKindRule),
  `⑳ 🔴 内置那档**保持浅底**（两档长得一样就等于没做标识；实得 ${JSON.stringify(inKindRule)}）`)

// ── ㉑ 🆕 **只有行区滚**（2026-09-29 用户：「然后目前是整个页面可以下拉，我不希望页面动。
//        数据多的话，我觉得列表内部有下划控件即可」）──────────────────────────────
/* 这一屏原来是"整栏滚"：`.tools-main` 自己 `overflow-y:auto` ⇒ 能力一多，标题、intro
   段落、筛选栏、表头**全都跟着滚走** —— 用户看到的就是"整个页面在动"。
   本批把卡切成三节：**钉住的两节**（筛选栏 / 表头）+ **自己滚的行区**。

   🔴 四条不是"好不好看"的判据：

   1. **滚动条在 `.tv-body` 上**，而 `.tv-flt` / `.tv-head` **不在行区里**。反过来
      （把两节也塞进滚动容器）等于什么都没改 —— 筛选栏照样跟着滚走，"页面还在动"。
   2. 🔴 `.tv-list` 上的 `min-height:0` 是**自动最小尺寸闸**，与 `.tv-desc` 那条
      `min-width:0` 同源：flex item 的默认 `min-height:auto` 让卡片**不小于内容** ⇒
      行区反过来把容器撑破，`.tools-main` 重新出现滚动条 ⇒ **两个滚动条并存**。
      而那时宽屏/构建/CI **全绿**，唯一的现象是"页面又能滚了"。
   3. `.tv-list` 必须是**竖排 flex 容器**：把"余下的高度给行区"这件事交给 flex 表达。
      ⛔ 不是 `position:sticky`（本仓那个词 0 处）也不是定高 —— 定高要么写死像素、
      要么拿 `vh` 去猜标题占了几行。
   4. **窄屏（≤1080px 堆叠那一档）必须把这条翻回去**：右栏那时在列表**下面**，
      那一档的设计是"整屏一个滚动条" ⇒ `.tv-body` 在那儿 `overflow-y:visible`。
      ⚠️ 这又是一处"两份声明必须同步"（与 `.tv-head,.tv-row` 的轨道数同源）：
      少改窄屏那份的表现是**窄屏下两个嵌套滚动条**，而宽屏全绿。
   ⚠️ 判据是"这个类名在哪一层"，所以模板那几条用 `elementsOf` 判**父子**，
      ⛔ 不是拿 `tplNoComment` 搜字面量（搜字面量证明不了它在行区里）。 */
const bodyAll = exactClass(tpl, 'tv-body')
assert(bodyAll.length === 1, `㉑ 模板里 \`.tv-body\` 恰好 1 处（实得 ${bodyAll.length}）`)
const bodyEl = bodyAll[0]
/* 🆕 第十二批：卡里从**三节**变成**四节**（换页栏是新增的第四节，在行区**之后**）。
   `pgEl` 就是 `.tv-pager`（它可能没在模板里 ⇒ 下面的断言自己的消息会说明）。 */
const pgEl = exactClass(tpl, 'tv-pager')[0]
if (bodyEl && listEl && fltEl && headEl && rowEl) {
  const card = elementsOf(listEl)
  assert(!!pgEl && card.length === 4 && card[0] === fltEl && card[1] === headEl
    && card[2] === bodyEl && card[3] === pgEl,
    '㉑ 🔴 卡里**恰好四节**，顺序是 筛选栏 → 表头 → 行区 → 换页栏 —— 换页栏必须在行区'
    + '**之后**且在卡里（⛔ 不能搬进行区：搬进去它就跟着行一起滚走，而"翻页的手永远在'
    + `同一个地方"正是它替代内部滚动条的理由）（实得 ${card.map(k => (k === fltEl ? '筛选栏' : k === headEl ? '表头'
      : k === bodyEl ? '行区' : k === pgEl ? '换页栏' : staticClass(k) || '?')).join(' │ ')}）`)
  /* ⚠️ 判"在不在里面"用**子树**，⛔ 不能用 `elementsOf`：`<template v-for>` 在
     parse 出来的 AST 里是**一个元素节点**（`tag:'template'`，⛔ 不是 type 11），
     `elementsOf` 只往下剥 9/10/11 ⇒ 它把 `<template>` 当成一片叶子，**不再往里走**
     （本批实测：`elementsOf(bodyEl)` 里找不到 `.tv-row`，而这跟"行不在行区里"
     长得一模一样）。`walk` 是**整棵子树**递归 ⇒ 行在哪一层都找得到。 */
  const inside = (root, node) => { let hit = false; walk(root, n => { if (n === node) hit = true }); return hit }
  assert(!inside(bodyEl, fltEl) && !inside(bodyEl, headEl),
    '㉑ 🔴 筛选栏与表头**不在滚动区里**（它们是钉住的两节）—— 卷进去的话，能力一多'
    + '筛选栏就跟着滚走，用户看到的还是"整个页面在动"（本批要消掉的正是这个）')
  assert(inside(bodyEl, rowEl),
    '㉑ 行实体在行区里（那一串行是行区的**内容**，不是它的兄弟）')
  assert(!!fltNone && inside(bodyEl, fltNone),
    '㉑ 「筛没了」那句话也在行区里（它是这一节的最后一行，与行同一层；'
    + '留在外面的话，筛选空态时会顶在表头下面、与满屏的行不是一个位置）')
}
const bodyRule = ruleBody(css, '.tv-body')
assert(!!bodyRule && /flex:1/.test(bodyRule) && /min-height:0/.test(bodyRule)
  && /overflow-y:auto/.test(bodyRule),
  '㉑ 🔴 行区是**唯一滚面**（flex:1 + min-height:0 + overflow-y:auto）—— '
  + `\`min-height:0\` 是自动最小尺寸闸，少了它下面的 .tv-list 就白写了（实得 ${JSON.stringify(bodyRule)}）`)
const listRule = ruleBody(css, '.tv-list')
assert(!!listRule && /min-height:0/.test(listRule) && /display:flex/.test(listRule)
  && /flex-direction:column/.test(listRule) && /flex:1/.test(listRule),
  '㉑ 🔴 `.tv-list` 是竖排 flex 容器 + **`min-height:0`** + **`flex:1`** —— 少了 `min-height:0`，'
  + '卡片的 `min-height:auto` 让它不小于内容 ⇒ 行区把容器撑破、`.tools-main` 又出现滚动条，'
  + '**两个滚动条并存**而宽屏/构建/CI 全绿；'
  + '🔴🔴 少了 `flex:1`：卡只在「行多到撑破容器」时才被 flex-shrink 压成铺满，这一页的行一少'
  + '就退回**按内容定高** ⇒ `measurePageSize` 量到的 `body.clientHeight` 是「内容自己」'
  + '（**自指**：1 行 → 量出 1 行 → 永远 1 行，**稳定不动点**，界面一点错都不报）——'
  + '2026-09-30 用户报障「我咋只能看到一条呢？」真身就是它（1440×900 实测：只有 1 行时'
  + '`clientHeight` 是 37 ⇒ 公式恒 = 1；补上 `flex:1` 后同一个页面是 555 ⇒ 15 行）。'
  + '⇒ **余下的高度必须真的全给卡**（实得 ${JSON.stringify(listRule)}）')
assert(!!mainRule && /display:flex/.test(mainRule) && /flex-direction:column/.test(mainRule),
  '㉑ `.tools-main` 是**竖排 flex 容器**（标题 / intro / 卡各占自然高度，余下的全给卡）—— '
  + `\`overflow-y:auto\` 那条留着当兜底（三态横幅时没有卡；矮屏装不下时还能整栏滚）`
  + `（实得 ${JSON.stringify(mainRule)}）`)
/* 🔴 钉住的三节**不许被压扁**：卡是唯一可伸缩的那个（`flex:1;min-height:0`），
   其余三节一压就变"文字互相叠" —— 矮屏（或堆叠态）下宁可让 `.tools-main` 整栏滚。 */
/* 🆕 第十一批：第三节从 `.tools-config-hint`（那块常驻说明）换成 `.tools-hint-warn`
   （**只在"一个外部能力都没有"时**才出现的那一行提醒）—— 不变式一字未改：
   这一栏里凡"不跟着清单伸缩"的东西都必须 `flex:none`。 */
const stiff = [['.tools-view h2', ruleBody(css, '.tools-view h2')],
  ['.tools-main>p', ruleBody(css, '.tools-main>p')],
  ['.tools-hint-warn', ruleBody(css, '.tools-hint-warn')],
  // 🆕 第十二批：换页栏同样"不跟着清单伸缩"（它是钉住的第四节）
  ['.tv-pager', ruleBody(css, '.tv-pager')],
  // 🆕 第五十一批：就地展开的那块说明是**第四节**（紧跟 `<h2>`）。它不登记的话，
  //    这一栏里就有一节是**没人钉住的** —— 下一个删掉 `flex:none` 的人拿到的是全绿构建，
  //    而矮屏下这一节被 flex 压扁、文字叠在一起（卡是唯一可伸缩的那一节）。
  ['.ext-sk-note', ruleBody(css, '.ext-sk-note')]]
const squishy = stiff.filter(([, b]) => !b || !/flex:none/.test(b)).map(([s]) => s)
assert(squishy.length === 0,
  `㉑ 🔴 标题 / intro 段落 / 指路块都带 \`flex:none\`（卡是**唯一**可伸缩的那一节）—— `
  + `少了它，矮屏下 flex 会按比例压扁它们（文字叠在一起），而构建全绿（实得还差 ${JSON.stringify(squishy)}）`)
/* 🔴 🆕 第五十一批：就地说明块 ⛔ **不许带 `position`**。
   当初选遮罩弹窗的②号理由就是这条：`.tools-main` **自己就是滚动容器**（`overflow-y:auto`），
   绝对定位的东西会被裁掉 / 跟着列表滚走。普通流里的块没这个病 —— 但前提是它**真的**
   在普通流里：谁给 `.ext-sk-note` 补一个 `position:absolute`，它当场变成"锚不住的浮层"，
   而屏上只是"看着有点怪"（也正是当初那条理由描述的症状）。 */
const noteBody = ruleBody(css, '.ext-sk-note')
assert(!!noteBody && !/position/.test(noteBody),
  '㉓ 🔴 `.ext-sk-note` 的规则里**没有 `position`**（实得 '
  + `${JSON.stringify(noteBody)}）—— 加了它这块就变回"会被滚动容器裁掉"的浮层，`
  + '而屏上只是「看着有点怪」')

/* 窄屏那份**必须**把行区翻回去（见上面第 4 条）。 */
const bodyBodies = ruleBodies(css, '.tv-body')
assert(bodyBodies.length === 2 && /overflow-y:visible/.test(bodyBodies[1]),
  '㉑ 🔴 窄屏（≤1080px）那份把行区**翻回不滚**（`.tv-body{overflow-y:visible}`）—— '
  + '堆叠时右栏在列表下面，"整屏一个滚动条"是那一档的设计；少了这一份就是'
  + `**两个嵌套滚动条**，而宽屏全绿（实得 ${bodyBodies.length} 份：${JSON.stringify(bodyBodies)}）`)

// ── ㉒ 🆕 **说明文字只在上方那一段 / 现在只剩"一句话 + 一扇门"**
//        （2026-09-30 用户：「把下方的提示内容也一并去掉，要么就精简放置到上方」
//          ⇒ 再进一步：「下方的提示语句，能不能支持折叠，不要默认展示，弄成一个浮窗可以吗…
//                       我需要默认不去看，要去看的时候自己展开即可」）──────────────────
/* 两轮的落点：
   · 第一轮（第十批）：卡**下面**的两块说明——① `⚠️ 这里列出的是能力…看对话里那张过程卡`、
     ② `.tools-config-hint` 那块指路——前者压成 intro 段落的末句，后者整块搬到卡**之前**；
   · 第二轮（第十一批）：那块指路**再收进浮层**，这一栏里只留 `<h2>` 里一个 `?`
     （常态下**一个字符**），以及"一个外部能力都没有"时的那一行提醒。

   🔴 判据不是"那两句话还在不在"（那是文案，能改），是**卡是不是这一栏的最后一节**：
   卡下面一旦再长出任何元素，这一栏就重新**超出视口** ⇒ `.tools-main` 那个兜底
   `overflow-y:auto` 醒来（卡被挤扁 / 整栏又能滚）。而宽屏、构建、CI **全绿**，
   唯一的现象就是用户上次报的那句"整个页面可以下拉" —— 这正是这两批要消掉的东西。
   ⚠️ 只数**元素**子节点（`type === ELEM`）：本屏每个块上都压着大段 HTML 注释，
   注释是 `type 3`，⛔ 不能跟着算进去（否则"卡是最后一个"永远不成立）。 */
const mainKids = (mainEl && Array.isArray(mainEl.children) ? mainEl.children : [])
  .filter(c => c.type === ELEM)
const cardPos = mainKids.indexOf(listEl)
assert(cardPos > -1 && cardPos === mainKids.length - 1,
  '㉒ 🔴 卡是 `.tools-main` 的**最后一个元素子节点**（说明文字⛔ 不许再长回卡下面）—— '
  + '卡后面多一个元素，这一栏就重新超出视口、兜底滚动条醒来（卡被挤扁 / 整栏又能滚），'
  + `而宽屏与构建全绿（实得卡在第 ${cardPos} 个 / 共 ${mainKids.length} 个：`
  + `${JSON.stringify(mainKids.map(k => staticClass(k) || k.tag || '?'))}）`)
/* 🔄 🆕 第五十一批（就地展开）：这条**反过来**了 —— 第十一批守的是"说明整块离开这一栏、
   只许留一个 `?`"；现在说明**就是**这一栏里的一节（紧跟 `<h2>`），守的东西换成了
   「**至多一块**、紧跟标题、且在卡之**前**」。
   ⛔ 不是删掉这条：它挡的是"长回常驻一块"与"长出第二块"，两个方向都得有人管。
   🔴 位置本身就是判据 —— 说明块一旦跑到卡**下面**，卡就不再是最后一个子元素，
   这一栏重新超出视口、兜底滚动条醒来（用户原话「整个页面可以下拉」）。 */
const tplNoteCount = exactClass(tpl, 'ext-sk-note').length
const notePos = mainKids.indexOf(noteEl)
assert(!!noteEl && notePos === 1 && notePos < cardPos,
  '㉒ 🔴 说明块**是** `.tools-main` 的直接子元素，**紧跟在 `<h2>` 之后**、且在卡**之前**'
  + `（实得第 ${notePos} 个 / 卡在第 ${cardPos} 个 / 共 ${mainKids.length} 个）—— `
  + '紧贴标题是因为那颗 `?` 就长在标题里；跑到卡下面这一栏就重新超出视口')
assert(tplNoteCount === 1,
  `㉒ 🔴 这一栏里**只有一块**说明（实得 ${tplNoteCount} 块）—— `
  + '两块就是两份要各自维护的文案，改一次必然漏一处（同 T78 那条的形状）')
const warnPos = mainKids.indexOf(warnEl)
assert(!!warnEl && warnPos > -1 && warnPos < cardPos,
  '㉒ 空态那一行提醒（`.tools-hint-warn`）在卡**之前** —— 它是清单的说明，'
  + `清单是这一栏的最后一节（实得提醒行在第 ${warnPos} 个 / 卡在第 ${cardPos} 个）`)

// ── ㉓ 🆕 一块说明收进浮层之后，**那套浮层机制本身**要被钉住 ─────────────────────
/* 用户 2026-09-30：「下方的提示语句，能不能支持折叠，不要默认展示，弄成一个浮窗可以吗…
   我需要默认不去看，要去看的时候自己展开即可」。用户已拍板：`?` 挂在 `<h2>` 里、
   点开是**复用既有 `.ext-sk-mask` / `.ext-sk-modal` 的遮罩弹窗**（⛔ 不是 Teleport 气泡）。

   🔴 为什么是遮罩弹窗，而不是锚在 `?` 旁边的气泡（三条，缺一条都会踩坑）：
   ① 本仓既有红线（`components/AgentConfigPanel.vue` 那段注释）：浮层要「挂在**根节点上、
      滚动容器之外**」「⛔ 别为两个弹窗再写一套遮罩」；
   ② 这一屏的 `.tools-main` **自己就是滚动容器**（`overflow-y:auto`）⇒ 气泡原地放会被裁掉
      或跟着列表滚走；
   ③ 真做气泡要 Teleport 到 body + `getBoundingClientRect()` 定位 + 点外/滚动/resize 三套
      监听 + 视口夹取，而 `frontend-agent` **至今没有 Teleport 先例** —— 两句话换不来这套机制。

   🔴 这一节的判据是**"默认不去看"的机械凭据**（⛔ 不是"浮层好不好看"）：
   少了 `v-if` / 初值写成 `true`，说明就又变回**常驻**，而界面看起来"只是多了一块"。 */
/* 🔴 一处门、两处用（`?` 与空态那一行）：⛔ 别把长门串抄两遍 —— 抄两遍之后
   "失败态也弹"那种改法会**只改一处**，而变异锚点（T65）也会因为不再唯一而静默失效。 */
const canHintSrc = flat(varSource('canHint'))
assert(/app\.toolsLoaded/.test(canHintSrc) && /app\.canConfigureExternal/.test(canHintSrc)
  && /!app\.toolsFailed/.test(canHintSrc),
  '㉓ 🔴 两处入口共用**一份**门 `canHint`，且它必须同时带三条：`app.toolsLoaded`（还没读完'
  + '时那颗 `?` 点开是空的）/ `app.canConfigureExternal`（非超管改不了平台级配置）/ '
  + '🔴 `!app.toolsFailed`（⚠️ `toolsLoaded` 在失败态**也是 true**，靠它挡不住 —— 少了这条，'
  + `请求失败时那一行会说"这一屏现在没有任何外部能力"，紧跟的横幅正说相反的话）（实得 ${canHintSrc}）`)
const hintBtn = exactClass(tpl, 'tools-hint-btn')[0]
assert(!!hintBtn && mainKids.length > 0 && mainKids[0].tag === 'h2'
  && parentMap.get(hintBtn) === mainKids[0],
  '㉓ 🔴 `?` 就长在 `<h2>` **里面**（⛔ 不是 `.tools-main` 的又一个子元素）—— 这一栏的直接'
  + `子元素一个都不许为它增加（实得父节点 ${hintBtn ? String((parentMap.get(hintBtn) || {}).tag) : 'null'}）`)
assert(!!hintBtn && hasStatic(hintBtn, 'type', 'button')
  && (condSource(hintBtn) || '') === 'v-if="canHint"',
  '㉓ `?` 是 `<button type="button" v-if="canHint">`（`type="button"` 防它在表单里当提交键）'
  + `（实得 ${JSON.stringify([hasStatic(hintBtn, 'type', 'button'), condSource(hintBtn)])}）`)
/* 🔄 🆕 第五十一批：这一条**换意**了 —— 第十一批守的是"遮罩弹窗那套机制本身"
   （`.ext-sk-mask` 是根节点上的既有遮罩 / 内层复用 `.ext-sk-modal` / `@click.self` /
   ✕ / 点遮罩关闭）。就地展开之后那套机制**整个不在了** ⇒ 守的东西反过来：
   **本屏一处浮层都不许有**。
   🔴 这个方向必须有人管：把遮罩弹窗加回来时，屏上**照样正常**（说明照旧看得见），
   唯一能判的痕迹就是"又长出一层遮罩"。 */
const nMasks = exactClass(tpl, 'ext-sk-mask').length
const nModals = exactClass(tpl, 'ext-sk-modal').length
assert(nMasks === 0 && nModals === 0,
  `㉓ 🔴 本屏**再没有任何浮层**（实得 \`.ext-sk-mask\` ${nMasks} 处、\`.ext-sk-modal\` ${nModals} 处）`
  + ' —— 说明已经改成就地展开，⛔ 别把遮罩弹窗加回来')
assert(!!noteEl && (condSource(noteEl) || '') === 'v-if="hintOpen"',
  '㉓ 🔴 说明块的门是 `v-if="hintOpen"` —— 少了它，说明就**默认铺在屏幕上**（又变回常驻一块）'
  + `（实得 ${JSON.stringify(condSource(noteEl))}）`)
assert(flat(varSource('hintOpen')) === 'ref(false)',
  '㉓ 🔴 `hintOpen` 的初值必须是 **`false`**（用户：「我需要默认不去看，要去看的时候自己'
  + `展开即可」）—— 写成 \`true\` 就是"一进屏先铺一块说明"（实得 ${flat(varSource('hintOpen'))}）`)
/* 🆕 2026-10-01：这段文案原先**只有负断言**（T72 判"它有没有被搬走"）而**没有阳性断言**
   —— 也就是说，把句子里的准入条件改错（或漏掉一件）**没有任何一条判据会红**。
   🔴 症状正是本批要消灭的那一类：管理员照着这一行把"启用"点了，模型那边照样是空的。
   ⚠️ 判的是**两个准入条件**：本屏（ToolsView）只读不写，它管的是"为什么这里没有"，
   所以它必须说全 —— 与 `ExtView` 那一行的三个词是**同一件事的两种叫法**（那边还多
   「数据出境口径」，那是本屏没有的字段）。 */
const noteTxt = (function () {
  const out = []
  if (noteEl) walk(noteEl, n => { if (n.type === 2) out.push(n.content || '') })
  return out.join('')
})()
const noteMiss = ['勾选启用', '一个启用中的能力包'].filter(w => !noteTxt.includes(w))
assert(!!noteEl && noteMiss.length === 0,
  `㉓ 🔴 说明块把**两件事**都说全了（实得缺：${noteMiss.join('、') || '无'}）—— `
  + '它是"这一栏为什么没有东西"的唯一解释，少写一条 = 管理员照着做完、模型那边照样是空的'
  + '（🔄 2026-10-01：原来这里数的是「数据出境口径」，那一条已退出准入层）')
/* 🔴 那颗 `?` **必须是 toggle**：说明改成就地展开之后，屏上既没有遮罩可点、也没有 ✕
   ⇒ 只置位的话，用户点第二下**没有任何反应**，而唯一的关法只剩 Esc
   （`ExtSkillForm` 那边再按一次更贵：那是 `cancel()`，丢掉还没保存的配置）。 */
assert(!!hintBtn && (propSource(hintBtn, 'on', 'click') || '') === '@click="hintOpen = !hintOpen"',
  '㉓ 🔴 那颗 `?` 是 **toggle**（`@click="hintOpen = !hintOpen"`）—— 只置位的话用户点第二下'
  + `没有任何反应（实得 ${JSON.stringify(propSource(hintBtn, 'on', 'click'))}）`)
/* 🔴 空态那一行里那句「为什么？」**只开不关**（`= true`，⛔ 不是 toggle）：它是从
   "一个外部能力都没有"那行点进来的，想要的是**看到说明**；再点一次把它关掉是反直觉的。
   这一对差别（`?` 是 toggle / 「为什么？」只开）是**有意**的，所以两边都要钉。 */
const whyLink = (function () {
  let hit = null
  walk(tpl, n => {
    if (hit || n.type !== ELEM || n.tag !== 'a') return
    const own = (n.children || []).filter(c => c.type === 2).map(c => c.content || '').join('')
    if (/为什么/.test(own)) hit = n
  })
  return hit
})()
assert(!!whyLink && (propSource(whyLink, 'on', 'click') || '') === "@click.prevent=\"hintOpen = true\"",
  '㉓ 🔴 空态那句「为什么？」**只开不关**（`@click.prevent="hintOpen = true"`，⛔ 不是 toggle）'
  + ' —— 从"一个外部能力都没有"点进来的人要的是看到说明；再点一次把它关掉是反直觉的'
  + `（实得 ${JSON.stringify(whyLink && propSource(whyLink, 'on', 'click'))}）`)
/* 🔴 Esc 与**成对清理**（本仓既有形状：`ExtSkillForm.vue` 注册 Esc、`App.vue` 成对移除；
   ⚠️ 监听挂在 `window` 上、清理挂在 `onBeforeUnmount` 里 —— 少了清理，切走这一屏之后
   Esc 还在被一个已经卸掉的组件监听）。 */
const escBind = /window\.addEventListener\('keydown',\s*_hintEsc\)/.test(srcNoComment)
const escUnbind = /window\.removeEventListener\('keydown',\s*_hintEsc\)/.test(srcNoComment)
const unmountCall = sliceOf(code, jsAst, isCall('onBeforeUnmount'))
assert(escBind && escUnbind && !!unmountCall && /removeEventListener/.test(unmountCall),
  '㉓ 🔴 Esc 关浮层，且**注册与清理成对**（清理挂在 `onBeforeUnmount` 里）—— '
  + '⚠️ 本视图**已经有**一对 `onMounted` / `onUnmounted`（重读清单 + 清 6s 定时器），'
  + `⛔ 别动它们，新的一对另起（实得 ${JSON.stringify([escBind, escUnbind, !!unmountCall])}）`)

// ── ㉔ 🆕 换页（2026-09-30 用户：「下方的列表，还是需要换页控件，每页展示条数需动态调整」）──
/* 用户拍板两条：① 每页条数 = **自适应铺满**（⛔ 不是 10/20/50 手选档）；
   ② 换页栏的形状 = **爬虫「任务历史」那一套**（2026-09-30 用户：「目前换页控件能不能弄成
      爬虫采集当中那个任务历史的那个控件，另外就是距离页面底部目前太高了，近一点。
      再就是控件是永远不动的」）⇒ 「共 N 条 / ◀ 上一页 / 第 X 页药丸 / / 共 Y 页 /
      下一页 ▶ / 跳至 [输入] 页」。
      🔴 **这一句把第十二批的判据翻了过来**：那时写的是「⛔ 没有跳页输入」，本批用户
      **点名要**它 ⇒ 现在钉的是相反的一侧（"有输入框、回车走 `goJump`、越界仍只由
      `gotoPage` 夹一次"）。⛔ 首末页按钮仍然没有（爬虫那款也没有）。
      🔴🔴 **药丸的配色当天又翻了一版**（用户看完第一版：「这个第几页的颜色咋不太对啊，
      为啥这么暗」）：v1 = 照搬色相 + 压到 -700 档 + 白字（发暗发脏）；
      v2 = **本文件四道 token 各混 `var(--c-surface)` + `var(--c-text)` 的字**
      （底与字一起跟主题翻）。⇒ 断言跟着换：钉"四道 token 按序出现"、
      "**零硬编码色值**"、"混的是 `var(--c-surface)` ⛔ 不是 `#fff`"。
      ⚠️ 后者是要害：混死白的话底不跟主题走，而字跟着走 ⇒ 深色下浅底配亮字，读不见。

   🔴 这一节最值钱的三条（都不是"界面上有没有换页栏"那种永远绿的判据）：
   ① `paged` 必须**接在 `shown` 上**（`shown.value.slice(...)`）—— 接在 `rows` 上就是
      "筛选栏按下去没用"，而换页栏看上去一切正常（与 ⑲ 同一类错的另一半）；
   ② `pageSize` 必须是**量出来的**（`clientHeight` / `offsetHeight`），⛔ 不是写死的常数
      —— 写死一个数就是第二份事实源：改了 `.tv-row` 的 padding，一页就悄悄多出/少掉一行；
   ③ **堆叠档（≤1080px）那一支必须存在**：那一档卡高由内容决定，量出来的是"内容自己"
      ⇒ 行数 → 页高 → 行数**自我指涉**（现象是"翻到第 2 页反而更多行"）。
      判据是源码里那句 `getComputedStyle(...).overflowY !== 'auto'`。 */
const pgSrc = flat(varSource('paged') || '')
assert(/shown\.value\.slice\(/.test(pgSrc) && !/\brows\.value/.test(pgSrc)
  && /page\.value/.test(pgSrc) && /pageSize\.value/.test(pgSrc),
  '㉔ 🔴 `paged` 是 **`shown` 切一页**（`shown.value.slice(...)`），⛔ 不是从 `rows` 切的'
  + '—— 从 `rows` 切 = 筛选栏按下去什么都没发生，而换页栏看上去一切正常'
  + `（实得 ${pgSrc.slice(0, 90)}）`)
assert(/Math\.max\(1,\s*Math\.ceil\(shown\.value\.length \/ pageSize\.value\)\)/.test(
  flat(varSource('totalPages') || '')),
  '㉔ 🔴 总页数 = `Math.max(1, Math.ceil(shown.value.length / pageSize.value))` —— '
  + '少了 `Math.max(1, …)`，空清单会渲染成"第 1 / 0 页"；分母换成 `app.tools.length` '
  + `就是拿全量算页数（筛选后页码全错）（实得 ${flat(varSource('totalPages') || '')}）`)
const sizeSrc = flat(varSource('pageSize') || '')
assert(/ref\(PAGE_SIZE_FALLBACK\)/.test(sizeSrc) && !/ref\(\s*\d/.test(sizeSrc),
  '㉔ 🔴 每页条数的初值是**兜底常量**（`PAGE_SIZE_FALLBACK`），⛔ 不是写死的数字 —— '
  + '写死一个数 = 第二份事实源（改了 `.tv-row` 的 padding，一页就悄悄多出/少掉一行）'
  + `（实得 ${sizeSrc}）`)
const measureSrc = flat(fnSource('measurePageSize') || '')
assert(/body\.clientHeight/.test(measureSrc) && /offsetHeight/.test(measureSrc)
  && /Math\.floor/.test(measureSrc),
  '㉔ 🔴 每页条数是**实测**出来的（行区 `clientHeight` ÷ 行 `offsetHeight`）—— '
  + '与采集那套「站点卡自适应分页」同一算法（那边有单测），⛔ 不按断点写死'
  + `（实得 ${measureSrc.slice(0, 120)}）`)
assert(/getComputedStyle\(body\)\.overflowY !== 'auto'/.test(measureSrc)
  && /PAGE_SIZE_FALLBACK/.test(measureSrc),
  '㉔ 🔴 堆叠档（≤1080px）必须**走固定档**、不按实测算 —— 那一档卡高由内容决定，'
  + '量出来的是"内容自己" ⇒ 行数 → 页高 → 行数**自我指涉**（现象：翻到第 2 页反而更多行）'
  + `（实得 ${measureSrc.slice(0, 120)}）`)
assert(/Math\.min\(Math\.max\(1, n\), totalPages\.value\)/.test(flat(fnSource('gotoPage') || '')),
  '㉔ 🔴 翻页有**夹取**（`Math.min(Math.max(1, n), totalPages.value)`）—— '
  + `少了它，越界的那一页会渲染成一张**空表**而换页栏还写着"第 4 / 2 页"`
  + `（实得 ${flat(fnSource('gotoPage') || '')}）`)
/* 两条 watch：筛选复位 + 越界夹回。⚠️ 判据是"**有**这么一条"，⛔ 不是"第一条 watch 是它"
   —— 第一条 watch 是右栏那条（⑲ 钉着），顺序见源码里那段注释。 */
const allCalls = (name) => {
  const out = []
  ;(function scan(n) {
    if (!n || typeof n !== 'object') return
    if (n.type === 'CallExpression' && n.callee && n.callee.name === name) {
      out.push(flat(code.slice(n.start, n.end)))
    }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      scan(n[k])
    }
  })(jsAst)
  return out
}
const watchCalls = allCalls('watch')
assert(watchCalls.some(w => /^watch\(shown/.test(w) && /page\.value = 1/.test(w)),
  '㉔ 🔴 筛选一变就**回到第 1 页**（`watch(shown, () => { page.value = 1 })`）—— 少了它，'
  + '用户在第 3 页改搜索词，会停在一个"结果里根本没有第 3 页"的空清单上'
  + `（实得 watch 共 ${watchCalls.length} 条：${JSON.stringify(watchCalls.map(w => w.slice(0, 40)))}）`)
assert(watchCalls.some(w => /^watch\(totalPages/.test(w) && /page\.value > n/.test(w)),
  '㉔ 🔴 条数变小（窗口变矮 / 侧栏展开把行区压扁）时把**越界的页码夹回来**'
  + '（`watch(totalPages, n => { if (page.value > n) page.value = n })`）—— 少了它，'
  + '在第 3 页把窗口拖高就停在**不存在的页码**上：行区空着，换页栏还写着"第 3 / 2 页"'
  + `（实得 watch 共 ${watchCalls.length} 条）`)
/* 换页栏本体：门 / 两个按钮的 disabled / 点的是 gotoPage。 */
assert(!!pgEl && /^v-if="shown\.length"$/.test(condSource(pgEl) || ''),
  '㉔ 换页栏的门是 **`shown.length`**（筛没了时不摆它）—— ⛔ 不是 `app.tools.length`：'
  + '筛选空态时行区里已经有「没有符合条件的能力」，再摆一条"第 1 / 1 页"等于给空清单'
  + `发号施令（实得 ${JSON.stringify(pgEl ? condSource(pgEl) : null)}）`)
const pgBtns = pgEl ? exactClass(pgEl, 'tv-pg-b') : []
assert(pgBtns.length === 2
  && /page <= 1/.test(propSource(pgBtns[0], 'bind', 'disabled') || '')
  && /page >= totalPages/.test(propSource(pgBtns[1], 'bind', 'disabled') || ''),
  '㉔ 🔴 两个按钮各有一条**边界**（第一页时"上一页"不可点、最后一页时"下一页"不可点）'
  + `—— 少了 disabled，点下去会撞到 \`gotoPage\` 的夹取：按钮亮着但什么也不发生`
  + `（实得 ${JSON.stringify(pgBtns.map(b => propSource(b, 'bind', 'disabled')))}）`)
assert(pgBtns.length === 2 && pgBtns.every(b => /gotoPage\(page [-+] 1\)/.test(
  propSource(b, 'on', 'click') || '')),
  '㉔ 两个按钮走的都是 `gotoPage`（⛔ 不就地写 `page.value -= 1`）—— 夹取只此一处，'
  + `绕开它就是第二份边界规则（实得 ${JSON.stringify(pgBtns.map(b => propSource(b, 'on', 'click')))}）`)

// ── 🆕 2026-09-30 第十五批：换页栏换成爬虫那套形状 + 贴底 + 「永远不动」──────────
/* 用户原话见本节开头。这一批的三件事各自钉在下面：
   ① **形状**（共 N 条 / 药丸 / 跳至）—— 全是"看上去很正常"的那一类，各配一条负断言；
   ② **贴底**：`.tools-main` 的 `padding-bottom` 32px ⇒ 12px（那是这一栏底部间隙的
      **唯一**来源，⛔ 不是 `body`/`#app`/`.main`/`.tools-view` —— 它们的内边距都是 0）。
      离窗口底的距离 = 12 + 1（卡边框）+ 7（换页栏自己的内边距）≈ 20px。这条**没断言**：
      它是观感值，量它的是 `toolsview_layout_probe.js`（真 Chrome + 真 CSS）；
   ③ **「永远不动」**：⛔ 不是拿定位去钉 —— 见下面那条 `position:` 负断言。 */
const pagerRule = ruleBody(css, '.tv-pager') || ''
assert(!!pagerRule && !/(?<![-\w])position\s*:/.test(pagerRule),
  '㉔ 🔴 换页栏**不靠定位**（`.tv-pager` 的规则体里不许出现 `position:`）—— 用户要的'
  + '「永远不动」是 `.tv-body{flex:1}` 把行区吃满 + 换页栏 `flex:none` 贴卡底这件事的'
  + '**结果**（翻页 / 末页 / 只 1 行都不该挪），⛔ 不是拿 `position:sticky/fixed` 去钉'
  + '（本仓那个词 0 处，且与窄屏那一档「整屏一个滚动条」正面冲突）'
  + `（实得 ${JSON.stringify(pagerRule.slice(0, 100))}）`)
/** 元素里**插值表达式**的原文（`{{ … }}` 里那一句）—— ⛔ 不含静态文字子节点。 */
const interpOf = el => (el ? (el.children || []).filter(c => c.type === 5)
  .map(c => (c.content && c.content.content) || '').join(' ') : '')
const pgTotal = pgEl ? exactClass(pgEl, 'tv-pg-total')[0] : null
assert(!!pgTotal && interpOf(pgTotal) === 'shown.length',
  '㉔ 🔴 「共 N 条」读的是 **`shown.value.length`**（筛过的那一份）—— ⛔ 不是 '
  + '`app.tools.length`（全量口径）：筛出 3 条时它会说"共 40 条"，而右边写着"/ 共 1 页"，'
  + '两个数在同一行上当场打架（与 ⑲ 那条"两个口径别混成一个数"同族）'
  + `（实得 ${JSON.stringify(interpOf(pgTotal))}）`)
const pgPill = pgEl ? exactClass(pgEl, 'tv-pg-pill')[0] : null
const pillRule = ruleBody(css, '.tv-pg-pill') || ''
assert(!!pgPill && interpOf(pgPill) === 'page'
  && /background:var\(--grad-page\)/.test(pillRule) && /color:var\(--c-text\)/.test(pillRule),
  '㉔ 🔴 页码是一枚**彩虹药丸**（`第 {{ page }} 页` 走 `--grad-page` + `var(--c-text)` 的字）—— '
  + '⛔ 不是换成一个 `var(--c-accent)` 的实心块：那种"看着也有个高亮"的写法与用户'
  + `点名的那个控件不是一件东西（实得 ${JSON.stringify([interpOf(pgPill), pillRule.slice(0, 80)])}）`)
/* 🔴🔴 **跨 py/js 封条**（2026-09-30 **当天改了两版**，两版都在这儿钉着）：
   v1：照搬爬虫那五道色相、色标压到 -700 档，配白字 —— 用户当场否掉
       （「这个第几页的颜色咋不太对啊，为啥这么暗」）：-700 的黄是 `#a16207`
       （土黄/棕），落在渐变**中段** ⇒ 小药丸上整枚发暗发脏，字也读不清。
   v2（现在）：**底 = 本文件自己的四道语义 token 各混 `var(--c-surface)`，字 = `var(--c-text)`**
       —— 两条腿**一起跟主题翻**（浅色下浅彩虹 + 深字，深色下深彩虹 + 亮字），
       白字被彻底放弃（白字压浅彩虹最差只有 1.53:1；深字最差 **6.89:1**，
       比 v1 的 4.92:1 又亮又更清楚）。
   🔴 **为什么必须在这里再守一道**：`tests/test_agent_css_scale.py` 只看得见"那五个被禁的
   字面量有没有出现"，而这条渐变走的是 `background:` —— 它既看不见渐变，也看不见
   "字压在哪儿读不清"。这个形状只有这里守着。 */
const gradPage = (/--grad-page:([^;}]*)/.exec(css) || [])[1] || ''
/* 四道 token 必须按 绿→黄→红→蓝 的顺序出现（色序照搬爬虫那枚）。 */
const GRAD_TOKENS = ['var(--c-success)', 'var(--c-warning)', 'var(--c-danger)', 'var(--c-info)']
assert(GRAD_TOKENS.every(t => gradPage.includes(t)),
  `㉔ 🔴 彩虹药丸的底走的是**本文件自己的四道 token**（${GRAD_TOKENS.join(' → ')}）—— `
  + 'v1 那版写死了五个 -700 档色值，用户看完说"太暗"；正确解法是**把底调亮、把字压深**，'
  + `⛔ 不是继续压底色去迁就白字（实得 ${JSON.stringify(gradPage)}）`)
/* 🔴 零硬编码色值：整个 token 里⛔ 不许出现任何 `#rrggbb` ——
   这一条同时把两件事一次挡掉：① 爬虫那五个被禁的 400 档原值；
   ② v1 那五个 -700 档（它们同样"不跟主题走"）。 */
assert(!/#[0-9a-fA-F]{3,8}/.test(gradPage),
  '㉔ 🔴 彩虹药丸的底**一个硬编码色值都没有**（只有 `var()` 与 `color-mix()`）—— '
  + '⛔ 既不许写回爬虫那五个原值（`#4ade80 #facc15 #fb923c #f87171 #a78bfa`，'
  + 'py 闸门明令禁止；白字压黄段只有 1.53:1），也不许写死 v1 那五个 -700 档'
  + '（写死就**不跟主题翻**了，深色下会变成"浅底浅字"）'
  + `（实得 ${JSON.stringify(gradPage)}）`)
/* 🔴 「底」必须混 `var(--c-surface)`（⛔ 不是混 `#fff`）：混 `#fff` 的话底就**不跟主题走**，
   而字走 `var(--c-text)` ⇒ 深色下正是 `--c-avatar-user-*` 那段注释说的
   "底与字只要有一个跟主题走、另一个不走，那一对就配不上"（浅底 + 亮字 = 读不见）。 */
assert(GRAD_TOKENS.every(t => new RegExp(
  t.replace(/[()]/g, m => '\\' + m) + '\\s+45%\\s*,\\s*var\\(--c-surface\\)').test(gradPage)),
  '㉔ 🔴 四道 token 各自混的是 **`var(--c-surface)`**（⛔ 不是混 `#fff`）—— '
  + '底与字必须**一起**跟主题翻：混死白的话深色下就是浅底配亮字，读不见'
  + `（实得 ${JSON.stringify(gradPage)}）`)
assert(/linear-gradient\(135deg/.test(gradPage),
  '㉔ ⛔ 渐变的**角度与色序**照搬爬虫（`linear-gradient(135deg,绿,黄,红,蓝)`）—— '
  + `换角度或换色序就不是"那个控件"了（实得 ${JSON.stringify(gradPage)}）`)
const jumpSrc = flat(fnSource('goJump') || '')
assert(/gotoPage\(/.test(jumpSrc) && !/Math\.(min|max)/.test(jumpSrc),
  '㉔ 🔴 跳页只**夹一次**（`goJump` 把取整后的页码交给 `gotoPage`，⛔ 自己不写 '
  + '`Math.min/Math.max`）—— 爬虫那版夹了两次（`goJump` 一次、`gotoPage` 又一次），'
  + '而 ㉔ 对两个按钮说的正是"夹取只此一处"，输入框没有理由例外'
  + `（实得 ${jumpSrc}）`)
/** 元素上**所有** `@keyup*` 指令的原文（⚠️ `propSource` 只返回第一条，两条都得看）。 */
const keyups = el => (el ? (el.props || []).filter(p => p.type === 7 && p.name === 'on'
  && p.arg && p.arg.content === 'keyup').map(p => (p.loc && p.loc.source) || '') : [])
const pgIn = pgEl ? exactClass(pgEl, 'tv-pg-in')[0] : null
assert(!!pgIn && keyups(pgIn).some(s => /enter/.test(s) && /goJump/.test(s))
  && keyups(pgIn).some(s => /esc/.test(s) && /jumpPage/.test(s)),
  '㉔ 🔴 跳页输入框：**回车**走 `goJump`、**Esc** 清掉半截数字 —— 少了回车，输入框是个'
  + '摆设（敲完页号按回车什么都不发生）；少了 Esc，一次误输入会留在框里，'
  + `下次回车才跳到一个他早忘了的页码（实得 ${JSON.stringify(keyups(pgIn))}）`)

// ── ㉕ 🆕 TDZ 闸：`<script setup>` 顶层**立即求值**的引用不许指向后面才声明的 const/let ──
/* 🔴 这一条是 2026-09-30 **用户报障换来的**（原话：「有问题，页面打开是空白的了 /
   ReferenceError: Cannot access 'Z' before initialization at setup」）。
   真身：`watch(totalPages, …)` 被写在了 `const totalPages = …` **之前** ——
   `watch()` 的**第一个参数是注册那一刻就求值的**，于是 setup 一进去就撞 TDZ ⇒ **整屏白页**。
   ⚠️🔴 那一刻 ㉔ 十条、build、88 条变异**全是绿的** —— 它们都**不执行 setup**。
   落点：**函数体里的引用是延后执行的**（`computed(() => totalPages.value)` 完全合法），
   所以只扫"顶层语句里、落在函数体之外"的那些引用。 */
let setupBody = null
;(function findSetup(n) {
  if (!n || typeof n !== 'object' || setupBody) return
  if (n.type === 'ObjectMethod'
    && n.key && (n.key.name === 'setup' || n.key.value === 'setup')
    && n.body && Array.isArray(n.body.body)) { setupBody = n.body.body; return }
  for (const k of Object.keys(n)) {
    if (k === 'loc' || k === 'start' || k === 'end') continue
    findSetup(n[k])
    if (setupBody) return
  }
})(jsAst)
const topDeclAt = new Map()
;(setupBody || []).forEach((st, i) => {
  if (st.type !== 'VariableDeclaration' || (st.kind !== 'const' && st.kind !== 'let')) return
  for (const d of st.declarations) {
    if (d.id && d.id.type === 'Identifier' && !topDeclAt.has(d.id.name)) topDeclAt.set(d.id.name, i)
  }
})
/* 🔴 **阳性对照**：⚠️🔴 我第一版就是拿 `jsAst.program.body` 扫的 —— 那里只有 import 与
   `export default {…}`，变量声明**一条都没有** ⇒ 扫描恒空 ⇒ **一条 ✗ 都不会出现**
   （假绿陷阱第 25 条那一类：装置自己写错，结果和"没问题"长得一模一样）。 */
assert(['shown', 'rows', 'paged', 'totalPages', 'page', 'bodyEl'].every(n => topDeclAt.has(n)),
  '㉕ 阳性对照：扫的必须是 `export default { setup() { … } }` 里那一段顶层语句 —— '
  + '⛔ 不是 `program.body`（那里只有 import 与 `export default`，扫描恒空 ⇒ 这一条会**静默全绿**）'
  + `（实得扫到 ${topDeclAt.size} 条 const/let 声明：${JSON.stringify([...topDeclAt.keys()].slice(0, 12))}…）`)
const tdzHits = []
;(setupBody || []).forEach((st, i) => {
  const seen = new Set()
  const walk = (n, inFn) => {
    if (!n || typeof n !== 'object' || typeof n.type !== 'string') return
    const fn = inFn || n.type === 'ArrowFunctionExpression'
      || n.type === 'FunctionExpression' || n.type === 'FunctionDeclaration'
    if (n.type === 'Identifier' && !fn) seen.add(n.name)
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end' || /Comments$/.test(k)) continue
      // 非计算属性名（`a.b` 的 `b`、`{ b: 1 }` 的 `b`）不是变量引用
      if (!n.computed && (k === 'property' || k === 'key')) continue
      const v = n[k]
      if (Array.isArray(v)) v.forEach(c => walk(c, fn))
      else if (v && typeof v.type === 'string') walk(v, fn)
    }
  }
  walk(st, false)
  for (const name of seen) {
    const at = topDeclAt.get(name)
    if (at !== undefined && at > i) tdzHits.push(`\`${name}\`（声明在第 ${at} 条，第 ${i} 条就求值了）`)
  }
})
assert(tdzHits.length === 0,
  '㉕ 🔴 `<script setup>` 顶层**立即求值**的引用不许指向后面才声明的 `const`/`let` —— '
  + '`watch(x, …)` 这类调用的实参在**注册那一刻**就求值（`computed(() => x)` 里的才是延后），'
  + '撞上就是 `ReferenceError: Cannot access \'x\' before initialization` ⇒ **整屏白页**，'
  + '而 build / 结构断言 / 变异**全绿**（没有一条在执行 setup）'
  + `（实得：${tdzHits.join(' · ') || '无'}）`)

// ══ ④ 产物侧（线上跑的是 dist 里那份，不是源码）══════════════════════════════
const jsDir = path.join(DIST, 'js')
const bundles = fs.existsSync(jsDir) ? fs.readdirSync(jsDir).filter(f => /^index\..+\.js$/.test(f)) : []
assert(bundles.length === 1, `④ dist 里恰好一个 index.<hash>.js（实际：${bundles.join(', ') || '无'}）`)
const html = fs.readFileSync(path.join(DIST, 'index.html'), 'utf8')
const named = /\/agent-dist\/js\/(index\.[A-Za-z0-9_-]+\.js)/.exec(html)
assert(!!named, '④ dist/index.html 点名了一个 index.<hash>.js 产物')
let bundle = ''
if (named) {
  const p = path.join(DIST, 'js', named[1])
  // ⚠️ 先判存在再读：直接 read 会在变异里"崩"而不是"红"。
  assert(fs.existsSync(p), `④ index.html 点名的那个产物**存在**（${named[1]}）`)
  try { bundle = fs.readFileSync(p, 'utf8') } catch (e) { bundle = '' }
  /* 🔄 🆕 2026-11-07：八屏改成 `defineAsyncComponent`（`App.vue`）之后，屏级静态类名
     住在**各自的按需块**里，入口块里一个都没有 ⇒ 只读入口块会把这些指纹判成"没进产物"。
     ⚠️ 上面的 `bundles.length === 1` / "index.html 点名的那份存在"**不动**：它们守的是
     "产物与 hash 一致"，与"字面量在哪一块"是两件事。 */
  try {
    const rest = fs.readdirSync(jsDir).filter(f => f.endsWith('.js') && f !== named[1])
    bundle += '\n' + rest.map(f => fs.readFileSync(path.join(jsDir, f), 'utf8')).join('\n')
  } catch (e) { /* 读不到就不拼：上面的断言会照常红 */ }
}
assert(bundle !== '' && bundle.includes('tv-desc') && bundle.includes('tools-detail'),
  '④ 🔴 产物里有列表改版的 `tv-desc` / `tools-detail` ⇒ 列表真的进了线上那份'
  + '（⛔ 只能挑**构建后逐字保留**的静态 class 字面量：函数名会被压缩改名）')
/* ⚠️ 入参段那几个类名（`tv-p-name` / `tv-params` / `tv-d-sec`）是本批独有的。 */
assert(bundle !== '' && bundle.includes('tv-params') && bundle.includes('tv-p-name')
  && bundle.includes('tv-d-sec'),
  '④ 🔴 入参段那几个类名（`tv-params` / `tv-p-name` / `tv-d-sec`）也在产物里 ⇒ 右栏'
  + '新增的那一段真的进了线上那份（改了源码忘了 `npm run build` 就命中这一条）')
/* 🆕 介绍改版那一批（列里短 / 右栏详 + 来源行）的产物指纹。 */
assert(bundle !== '' && bundle.includes('tv-d-prov'),
  '④ 🔴 产物里有 `tv-d-prov`（右栏那行来源）⇒ 「介绍改短、详情给全」那一批真的'
  + '重建进了线上那份（⛔ 源码改了没 `npm run build` 时，这一条是唯一会红的地方）')
/* 🆕 筛选栏那一批的产物指纹（同样是"忘了 build 就命中这一条"）。
   🆕 第十六批（两组下拉）追加：正向 `tv-flt-sel` / `tv-flt-clear`，**反面**两个旧类名。
   ⚠️ 反面这条能成立有个前提：`agent.css` **不进包**（`index.html` 直接链 `/css/agent.css`）
   ⇒ 这两个词只可能来自**模板**。而 `.tv-flt-b` 在改名前是活的（分段按钮 + 清除按钮共用）
   ⇒ **改名之后**它才成为一个可用的负指纹；`.tv-flt-seg` 同理。 */
assert(bundle !== '' && bundle.includes('tv-flt') && bundle.includes('tv-flt-n')
  && bundle.includes('tv-flt-sel') && bundle.includes('tv-flt-clear'),
  '④ 🔴 产物里有 `tv-flt` / `tv-flt-n` / `tv-flt-sel` / `tv-flt-clear`（筛选栏 + 汇总小字 + '
  + '两组下拉 + 清除按钮）⇒ 本批真的重建进了线上那份（⛔ 源码改了没 `npm run build` 时，'
  + '列表上不会有筛选栏，而源码检查全绿）')
assert(bundle !== '' && !bundle.includes('tv-flt-seg') && !bundle.includes('tv-flt-b'),
  '④ 🔴 产物里**没有** `tv-flt-seg` / `tv-flt-b`（分段按钮那一套）⇒ 旧形状真的从源码里删掉'
  + '并重建过（忘了 build 的话旧产物里这两个类名原样还在，而源码检查全绿）')
/* 🆕 外部行标识那一批的产物指纹（同样是"忘了 build 就命中这一条"）。 */
assert(bundle !== '' && bundle.includes('tv-name-p'),
  '④ 🔴 产物里有 `tv-name-p`（名字格里的前缀那一截）⇒ 本批真的重建进了线上那份'
  + '（⛔ 源码改了没 `npm run build` 时，列表上的名字还是整串一色）')
/* 🆕 2026-11-09 观感批：头部计数 + 入参示例。 */
assert(bundle !== '' && bundle.includes('tools-cnt') && bundle.includes('tv-p-ex'),
  '④ 🔴 产物里有 `tools-cnt`（头部两颗计数）与 `tv-p-ex`（入参示例）⇒ 本批真的重建进了'
  + '线上那份（⛔ 源码改了没 `npm run build` 时，标题右侧没有计数、示例也永远不显示）')
/* 🆕 行区那一批的产物指纹（同样是"忘了 build 就命中这一条"）。 */
assert(bundle !== '' && bundle.includes('tv-body'),
  '④ 🔴 产物里有 `tv-body`（行区那一层）⇒ 「只让行区滚」那一批真的重建进了线上那份'
  + '（⛔ 源码改了没 `npm run build` 时，整栏还是照旧一起滚）')
/* 🆕 第十二批（换页栏）的产物指纹。⚠️ 只挑**构建后逐字保留**的静态 class 字面量
   （`tv-pager` / `tv-pg-b`）；⛔ `measurePageSize` 这类函数名会被压缩改名，挑它必假绿。 */
assert(bundle !== '' && bundle.includes('tv-pager') && bundle.includes('tv-pg-b'),
  '④ 🔴 产物里有 `tv-pager` / `tv-pg-b`（换页栏 + 两个按钮）⇒ 本批真的重建进了线上那份'
  + '（⛔ 源码改了没 `npm run build` 时，卡底不会长出换页栏，而源码检查全绿）')
/* 🆕 第十五批（换成爬虫那套形状）的产物指纹 —— 新增的三件里只有药丸这个类名是**静态**
   字面量（`tv-pg-total` / `tv-pg-in` 同样是静态的，取其一即可）。 */
assert(bundle !== '' && bundle.includes('tv-pg-pill'),
  '④ 🔴 产物里有 `tv-pg-pill`（页码药丸）⇒ 「换成爬虫那套形状」这一批真的重建进了'
  + '线上那份（⛔ 源码改了没 `npm run build` 时，换页栏还是老的三件套，而源码检查全绿）')
/* 🆕 第四批的 dist 闸门是**反面**的：本批只删不加 ⇒ 指纹只能是"删掉的那些字面量
   在产物里**没有**了"。忘了 `npm run build` 的话，旧产物里 `tv-op` / `tv-svc-hint`
   原样还在，这条当场红。（`tv-svc-hint` 第三批才加进指纹，本批它是被删的那个。） */
assert(bundle !== '' && !bundle.includes('tv-op') && !bundle.includes('tv-svc-hint'),
  '④ 🔴 产物里**没有** `tv-op` / `tv-svc-hint` ⇒ 并表那一批的模板真的从源码里删掉并'
  + '重建过（忘了 build 的话旧产物里这两个类名还在）')
assert(bundle !== '' && !bundle.includes('tool-card'),
  '④ 🔴 产物里**没有**旧的 `tool-card` 编译形态 ⇒ dist 与源码同批（改了源码忘了重建就命中这一条）')
/* 🆕 第十一批（提示改浮窗）的产物指纹：正向两个新类名 + **反面**一个 ——
   那一块常驻说明（`.tools-config-hint`）本批**从源码里删掉了**，忘了 `npm run build`
   的话旧产物里这个类名原样还在（源码检查全绿）。 */
assert(bundle !== '' && bundle.includes('tools-hint-btn') && bundle.includes('tools-hint-warn'),
  '④ 🔴 产物里有 `tools-hint-btn` / `tools-hint-warn`（`?` 那颗按钮 + 空态那一行）⇒ '
  + '本批真的重建进了线上那份（⛔ 源码改了没 `npm run build` 时，屏幕上连 `?` 都没有）')
assert(bundle !== '' && !bundle.includes('tools-config-hint'),
  '④ 🔴 产物里**没有** `tools-config-hint`（那块常驻说明）⇒ 它真的从源码里删掉并重建过'
  + '（忘了 build 的话旧产物里这个类名还在）')
/* 🆕 第五十一批（说明改回就地展开）的产物指纹：**正向一个 + 反面一个**。
   已实测：HEAD 的 `index.g3URp_AG.js` 与开工时那份 `index.DOUl7QoM.js` 里
   `ext-sk-note` **各 0 次**（本批新加的静态 class），而 `tools-hint-pop` **各 1 次**
   （那个类名随本批从源码整条删掉，它没有任何 CSS 规则、纯粹是检查用的标记）。
   ⚠️ 判据是**子串**匹配 ⇒ 挑的都是静态 class 名（构建后逐字保留），⛔ 不是 `HELP_TITLE`
   这类脚本常量（会被压缩改名 ⇒ 忘了 build 照样绿）。 */
assert(bundle !== '' && bundle.includes('ext-sk-note'),
  '④ 🔴 产物里有 `ext-sk-note`（就地说明块）⇒ 本批真的重建进了线上那份'
  + '（⛔ 源码改了没 `npm run build` 时，点那颗 `?` 出来的是一个没有样式的裸块）')
assert(bundle !== '' && !bundle.includes('tools-hint-pop'),
  '④ 🔴 产物里**没有** `tools-hint-pop` ⇒ 那个类名真的从源码里删掉并重建过'
  + '（忘了 build 的话旧产物里这个字符串还在）')

// ── 收尾 ────────────────────────────────────────────────────────────────────
/* 🔴 **不许用 `process.exit(1)`**：stdout 是**管道**时（`checks/mutate.js` 的 `spawnSync`
   就是这么调的）写入是异步的，`process.exit` 会把还没落地的最后几次 `console.log`
   **直接丢掉** —— 于是本文件"退出码 1 但一条 ✗ 都没有"，在任何读输出的人（包括变异装置）
   眼里就是「**检查自己崩了**」，而它其实红得好好的。
   ⚠️ 这个坑只在**管道**下出现：`> file` 或 `| grep` 都看不出来（本批实测：同样 9KB 输出，
   `spawnSync` 丢掉尾部、shell 管道不丢）。⇒ 交 `exitCode`，让事件循环自己收尾。 */
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
  process.exitCode = 1
} else {
  console.log(`\n全部 ${ok.length} 条通过`)
}

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// ⚠️ 每条锚点必须**逐字唯一**（`mutate.js` 会挡「一次都没出现 / 出现 N 次」；
//    出现多次时它拒收 —— 那正是它存在的理由，见 `false-green-test-traps` 第 21 条）。
const MUTATIONS = [
  // T0 是**提取器阳性对照**：行类名一改，下面 `rowEl` 为 undefined ⇒ 那一整段会静默跳过，
  //    所以必须先证明"取到唯一的 .tv-row"这条自己会红。
  ['T0 行类名改成 .tv-rows（提取器阳性对照）', 'src/views/ToolsView.vue',
   [['class="tv-row"', 'class="tv-rows"']],
   '提取器取到 .tools-view'],

  ['T1 删掉介绍格的 :title（被截掉的那半句永远看不到）', 'src/views/ToolsView.vue',
   [[':title="t.description"', '']],
   '介绍格有 :title'],

  ['T2 CSS 删掉 text-overflow:ellipsis（截断失效但构建全绿）', '../src/octoever/static/css/agent.css',
   [['.tv-name,.tv-desc{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
     '.tv-name,.tv-desc{min-width:0;overflow:hidden;white-space:nowrap}']],
   '分享截断的规则体四件套齐全'],

  ['T13 CSS 删掉 white-space:nowrap（文字换行，列表不再一行一个）', '../src/octoever/static/css/agent.css',
   [['.tv-name,.tv-desc{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
     '.tv-name,.tv-desc{min-width:0;overflow:hidden;text-overflow:ellipsis}']],
   '分享截断的规则体四件套齐全'],

  ['T3 第三列整格删掉（四格退回三格）', 'src/views/ToolsView.vue',
   [['<span class="tv-kind" :class="t.kind.cls">{{ t.kind.label }}</span>', '']],
   '各恰好 1 个'],

  ['T4 内置/外部判据换成 t.readonly（与读写轴混成一条）', 'src/views/ToolsView.vue',
   [['return t.name.startsWith(EXT_PREFIX)', 'return t.readonly']],
   '判据是名字前缀'],

  ['T5 回落改成按下标取（app.tools[i]）', 'src/views/ToolsView.vue',
   [['|| app.tools[0] || null', '|| app.tools[i] || null']],
   '没有按下标取工具'],

  ['T6 删掉 cur 的回落（选中的工具消失后右栏停在错的信息上）', 'src/views/ToolsView.vue',
   [['|| app.tools[0] || null', '|| null']],
   'cur 有 `|| app.tools[0] || null` 回落'],

  ['T7 详情栏被套进一层 wrapper（不再是 .tools-view 的直接子元素）', 'src/views/ToolsView.vue',
   [['<aside v-if="app.tools.length" class="tools-detail">',
     '<div class="tv-wrap"><aside v-if="app.tools.length" class="tools-detail">'],
    ['</aside>', '</aside></div>']],
   '都是 .tools-view 的**直接子元素**'],

  ['T8 删掉「批准并执行」那一句（用户第一次撞见确认框会以为平台坏了）', 'src/views/ToolsView.vue',
   [['⇒ 执行前会停下来等你确认（在对话或「任务」屏的卡片上点「批准并执行」），', '']],
   '含「批准并执行」'],

  ['T10 CSS 那条子选择器改回 .tools-view>p（intro 静默失配）', '../src/octoever/static/css/agent.css',
   // 🔄 2026-10-05：锚点里的字号跟着 CSS 一起抬（12px → 13px，全模块七屏归一档）。
   //    这条变异判的是**选择器**，字号只是让它逐字唯一 —— 但锚串会**逐字**匹配，
   //    所以 CSS 改字号的同批必须一起改，否则 `--preflight` 会报"锚一次都没命中"。
   [['.tools-main>p{font-size:13px', '.tools-view>p{font-size:13px']],
   'CSS **没有** `.tools-view>p{`'],

  ['T11 失败态的门并进「读取中」（没读到被渲染成一个都没有）', 'src/views/ToolsView.vue',
   [['v-else-if="app.toolsFailed"', 'v-else-if="app.toolsLoaded"']],
   '三态仍在'],

  ['T12 产物：改掉 index.html 里的产物引用（模拟"改了源码忘了重建"）',
   '../src/octoever/static/agent-dist/index.html',
   [['src="/agent-dist/js/index.', 'src="/agent-dist/js/index.NOPE-']],
   'index.html 点名的那个产物**存在**'],

  ['T14 writes() 恒 false（列表上再也看不出哪一行会改数据）', 'src/views/ToolsView.vue',
   [["return t.side_effect === 'write' || (!t.side_effect && !t.readonly)", 'return false']],
   '两支都在'],

  ['T15 CSS 删掉那条透明左边框（行与表头错位、红边也一起没了）', '../src/octoever/static/css/agent.css',
   [['gap:var(--space-3);align-items:center;border-left:3px solid transparent}',
     'gap:var(--space-3);align-items:center}']],
   '表头与行**共用**那条透明 3px 左边框'],

  // ── 第四列「读写」+ 右栏「入参」（2026-09-29 第二批）───────────────────────
  ['T16 第四格改用 label（长标签把 56px 的列撑破）', 'src/views/ToolsView.vue',
   [['{{ t.eff.short }}', '{{ t.eff.label }}']],
   '第四格显示的是'],

  ['T17 unknown 那支的 short 删掉（四态在列上退回三态）', 'src/views/ToolsView.vue',
   [["short: '未声明', ", '']],
   '四支每一支'],

  ['T18 入参三态压成两态（拿不到 与 真没有 合成一支）', 'src/views/ToolsView.vue',
   [["if (!schema || typeof schema !== 'object') return null",
     "if (!schema || typeof schema !== 'object') return []"]],
   '三条'],

  ['T19 两种"空"合成一句（把"对方没说"渲染成"确定没有"）', 'src/views/ToolsView.vue',
   [["'外部服务没有声明这个工具的入参。'", "'这个工具没有入参。'"]],
   '两句不同的话'],

  ['T20 窄屏那份 grid 少一格（末格掉进隐式新行，只在窄屏现形）',
   '../src/octoever/static/css/agent.css',
   [['minmax(0,240px) minmax(0,1fr) 60px 60px}', 'minmax(0,240px) minmax(0,1fr) 60px}']],
   '每一份'],

  ['T21 后端把键名改成 inputSchema（前端只是少一段，不报错也不红）',
   '../src/octoever/api/routes_agent.py',
   [['"input_schema": s.input_schema}', '"inputSchema": s.input_schema}']],
   '逐字一致'],

  // ── 第四批：只读呈现面（2026-09-29 深夜）──────────────────────────────────
  /* ⚠️ 2026-09-29 本批给行区加了缩进（`<div class="tv-body">` 那一层）⇒ 这条锚点跟着
     挪了两格，**判据一字未动**（还是"第五格长回来 ⇒ ⑨ 那条负断言红"）。
     它是"锚点别锚这批动过的邻居"那条铁律的现场：锚在**元素内部换行后的缩进**上，
     整块重排一次就会静默失配（`mutate.js` 会拒收，所以不会变成假绿）。 */
  ['T22 第五列「操作」长回来（本屏不再是只读的）', 'src/views/ToolsView.vue',
   [['<span class="chip" :class="t.eff.cls"\n                    :title="t.eff.label">{{ t.eff.short }}</span>',
     '<span class="chip" :class="t.eff.cls"\n                    :title="t.eff.label">{{ t.eff.short }}</span>\n              <span class="tv-op">x</span>']],
   '第五格「操作」'],

  ['T23 能力包那一节长回来（本屏又有了写面）', 'src/views/ToolsView.vue',
   [['<div v-else class="tv-list">', '<section class="cap-sec">x</section>\n      <div v-else class="tv-list">']],
   '能力包那一节'],

  /* ⚠️ 锚点是表头行（`<div class="tv-head">`，全文件 1 处），⛔ 不是 `<div class="tv-list">`：
     本屏唯一的那个 `tv-list` 现在**带 `v-else`**（第四批新加的三态链），拿不带 `v-else`
     的字面量去锚 ⇒ 命中 0 次，装置会把它报成「空操作」而**不是**"红了"。
     名字改口：第四批之后**没有"补行"了**，抬头行回来只意味着"这一屏又开始暗示行有分组"。 */
  ['T24 服务抬头行长回来（本屏又开始暗示"行有分组"）',
   'src/views/ToolsView.vue',
   [['<div class="tv-head">', '<div class="tv-svc">x</div>\n        <div class="tv-head">']],
   '服务抬头行'],

  ['T25 本屏重新自己去取一份数据（第二个读面：平台级配置）', 'src/views/ToolsView.vue',
   [['const app = useAppStore()', "const app = useAppStore()\napp.api('/api/v1/admin/mcp-ext', { _silent: true })"]],
   '0 处 `app.api(`'],

  ['T26 能力包编辑弹窗引回来（半个写面）', 'src/views/ToolsView.vue',
   [["import { Icons } from '../components/icons.js'",
     "import { Icons } from '../components/icons.js'\nimport ExtSkillForm from '../components/ExtSkillForm.vue'"]],
   '不引用'],

  ['T27 空态的门退回 rows.length（重新长出"另一种行"的暗示）', 'src/views/ToolsView.vue',
   [['v-else-if="!app.tools.length"', 'v-else-if="!rows.length"']],
   '空态那一支的门'],

  ['T28 CSS 把第五轨道的规则体留着（"这里曾经有第五列"的假证据）',
   '../src/octoever/static/css/agent.css',
   [['.tv-head{font-size:11px', '.tv-op{display:flex;align-items:center;gap:var(--space-1);flex-shrink:0}\n.tv-head{font-size:11px']],
   '残留的 `.tv-op`'],

  // ── 介绍短 / 右栏详 + 外部为空的交代（2026-09-29 深夜）─────────────────────
  ['T29 介绍列改回整串（机器头占满那一格，正文一个字都看不见）', 'src/views/ToolsView.vue',
   [['{{ t.intro.short }}', '{{ t.description }}']],
   '介绍列渲染的是'],

  ['T30 不剥机器头（列里那格又变成 `【外部工具：…】`）', 'src/views/ToolsView.vue',
   [['const EXT_HEAD = /^【外部工具：([^】]+)】(?:「([^」]*)」)?/', 'const EXT_HEAD = /^$/']],
   '不含机器头'],

  ['T31 右栏也只给首句（详情栏与列表一样短，"详细点"没了）', 'src/views/ToolsView.vue',
   [['{{ curIntro.body }}', '{{ curIntro.short }}']],
   '右栏正文是'],

  ['T32 上限形同虚设（英文说明整段塞进那一格）', 'src/views/ToolsView.vue',
   [['const INTRO_MAX = 60', 'const INTRO_MAX = 9000']],
   '在上限处收住'],

  ['T33 后端把 head 的分隔符改了（前端静默不剥，界面只是难看了点）',
   '../src/octoever/mcp_ext/loader.py',
   [['head = f"【外部工具：{server_id} / {remote}】"',
     'head = f"【外部工具：{server_id}｜{remote}】"']],
   '逐字同形'],

  // 🗑️ **T34 已退役**（2026-09-30，第十一批：说明收进浮层）：它原来的锚点是浮层里的
  //    `<b v-if="!hasExternal">这一屏现在没有任何外部能力。</b>`（第十批的形状）。那句话
  //    现在**不在这里**了 —— 它变成这一栏里那一行自己的门的一部分（`.tools-hint-warn`，
  //    见 ⑰）。⛔ **别把 T34 照旧锚回那个 `<b>`**：锚不到就是一次**空操作**，而本器会把它
  //    判成"原文校验不过"（它看起来仍像"这条判据有人守着"）—— 这正是本轮变异跑出来的
  //    `1/79 条没达到「必须红」`。判据的守卫换成 **T71**（行上的门去掉 `!hasExternal`）
  //    与 **T79**（浮层里那条下一跳的门）。⚠️ 「这句只此一处」那条仍由 **T78** 守着。
  ['T35 hasExternal 恒 false（明明挂着外部能力，却说"没有任何外部能力"）',
   'src/views/ToolsView.vue',
   [['computed(() => app.tools.some(t => isExternal(t)))', 'computed(() => false)']],
   '由**清单本身**扫出来'],

  // ── ⑱ 冷缓存自愈（2026-09-29 深夜，用户「依旧没有显示」第二次报障）────────────
  /* ⚠️ 锚点必须带上 `onMounted(async () => {` 那一行：🔄 2026-10-01 起
     `await app.loadTools()` 在文件里有**两处**（进屏那一读 + 退避阶梯回调里那一读），
     只写这一句 ⇒ 装置当场拒（"出现了 2 次"）。**换锚不是删掉。** */
  ['T36 本屏进屏不再重读（退回"开页面时读一次就定终身"）', 'src/views/ToolsView.vue',
   [['onMounted(async () => {\n  await app.loadTools()',
     'onMounted(async () => {\n  await Promise.resolve()']],
   '`onMounted` 里**重读**'],

  ['T37 bootstrap 不再委托 loadTools（读面分裂成两份）', 'src/stores/app.js',
   /* 🔄 2026-11-07：`await loadTools()` 并进了 `Promise.all` ⇒ 锚点改成整行。
     语义不变：bootstrap 不再委托它，就是把这一步从并发组里拿掉。 */
   [['await Promise.all([syncFilesUnread({ seed: true }), loadTools()])',
     'await syncFilesUnread({ seed: true })']],
   '走的是**同一个函数**'],

  ['T38 store 不再导出 loadTools（视图要重读就只能碰 app.api）', 'src/stores/app.js',
   [['api, bootstrap, loadTools }', 'api, bootstrap }']],
   '**导出**了'],

  ['T39 去掉那次延迟重读（冷缓存那一次的结果就再也自愈不了）', 'src/views/ToolsView.vue',
   [['  if (!hasExternal.value) reaskLater()\n})', '  if (false) reaskLater()\n})']],
   '退避重试'],

  ['T108 退避阶梯只有一枪（stdio 现起子进程十几秒 ⇒ 这一枪必落空，用户只能刷新整页）',
   'src/views/ToolsView.vue',
   [['const REASK_DELAYS = [6000, 15000, 30000]', 'const REASK_DELAYS = [6000]']],
   '退避重试'],

  ['T109 阶梯不拉开（每枪 6s 连放三次 —— 形态上还是"轮询"，只是次数少）',
   'src/views/ToolsView.vue',
   [['const REASK_DELAYS = [6000, 15000, 30000]', 'const REASK_DELAYS = [6000, 6000, 6000]']],
   '拉开'],

  ['T110 拿到外部行也不收工（变成真轮询：真的没有外部能力的空间会一直被要）',
   'src/views/ToolsView.vue',
   [['    if (!hasExternal.value) reaskLater()\n  }, REASK_DELAYS[reaskIdx++])',
     '  }, REASK_DELAYS[reaskIdx++])']],
   '收工'],

  ['T111 去掉卸载闩（回调里那次 await 醒来后，对着已拆的组件再排一枪）',
   'src/views/ToolsView.vue',
   [['  if (!alive || reaskIdx >= REASK_DELAYS.length) return',
     '  if (reaskIdx >= REASK_DELAYS.length) return']],
   '不许再排一枪'],

  ['T112 卸载时只清定时器、不落闩（同上，闩那一半形同虚设）',
   'src/views/ToolsView.vue',
   [['alive = false; if (reask !== null)', 'if (reask !== null)']],
   '不许再排一枪'],

  ['T40 离开这一屏不清定时器（对着拆掉的组件再发一次请求）', 'src/views/ToolsView.vue',
   [['clearTimeout(reask)', 'void reask']],
   '`onUnmounted` 里**清掉**'],

  ['T41 名称列收回到 130px（外部工具名几乎全被截断）',
   '../src/octoever/static/css/agent.css',
   [['grid-template-columns:minmax(0,180px) minmax(0,1fr) 56px 56px',
     'grid-template-columns:minmax(0,130px) minmax(0,1fr) 56px 56px']],
   '名称列的宽度'],

  // ── ⑲ 筛选栏 + 汇总数（2026-09-29）──────────────────────────────────────────
  ['T42 读写那一轴压成三档（删掉「未声明」）', 'src/views/ToolsView.vue',
   [["  { v: 'unk', t: SE.unknown.short },\n", '']],
   '读写那一组是**四档**'],

  ['T43 读写那一维整条判据删掉（点哪一档都放行）', 'src/views/ToolsView.vue',
   [['\n  if (e && r.eff.cls !== e) return false', '']],
   '「可写」那一档真的只放可写的行'],

  ['T44 搜索丢掉介绍（按"记得的那句话"搜不到）', 'src/views/ToolsView.vue',
   [["`${r.name} ${r.description || ''}`", '`${r.name}`']],
   '搜索**也搜介绍**'],

  ['T45 去掉 toLowerCase（大写搜不到）', 'src/views/ToolsView.vue',
   [["const w = String(q || '').trim().toLowerCase()", "const w = String(q || '').trim()"]],
   '搜索**大小写不敏感**'],

  ['T46 筛选空态的门改成"一个工具都没有"（把"你筛掉了"说成"这空间没有能力"）',
   'src/views/ToolsView.vue',
   [['<div v-if="!shown.length" class="tv-d-none tv-flt-none">',
     '<div v-if="!app.tools.length" class="tv-d-none tv-flt-none">']],
   '筛选空态的门是'],

  ['T47 汇总里的「共 N」改从筛过的清单算（两个口径混成一个数）', 'src/views/ToolsView.vue',
   [['const nAll = app.tools.length', 'const nAll = shown.value.length']],
   '汇总数**本地从 `app.tools` 现算**'],

  ['T48 汇总里删掉「筛出 M」（筛完看不出筛掉了多少）', 'src/views/ToolsView.vue',
   [["(fltOn.value ? `筛出 ${shown.value.length} / ` : '')", "''"]],
   '汇总小字里**两个口径都在**'],

  ['T49 右栏切到**全量清单**的第一项（筛完指到一行看不见的工具）',
   'src/views/ToolsView.vue',
   [['selName.value = list[0].name', 'selName.value = app.tools[0].name']],
   '右栏跟着筛选走'],

  ['T50 删掉 watch 里 0 命中的早退（筛没了还去取 list[0]，直接抛）',
   'src/views/ToolsView.vue',
   [['\n  if (!list.length) return', '']],
   '0 命中时**不动**'],

  // ⚠️ T51 的锚点随第十二批从 `shown` 改成 `paged`（循环源多了一层，判据没变）。
  ['T51 循环源退回 rows（筛选栏按下去什么都不会发生）', 'src/views/ToolsView.vue',
   [['v-for="t in paged"', 'v-for="t in rows"']],
   '清单渲染的是**筛过'],

  ['T52 汇总小字不再靠右（`margin-left:auto` 删掉）',
   '../src/octoever/static/css/agent.css',
   [['.tv-flt-n{margin-left:auto;font-size:11px', '.tv-flt-n{font-size:11px']],
   '汇总小字**靠右**'],

  // ── ⑳ 外部行的标识（2026-09-29）──────────────────────────────────────────────
  ['T53 名字格改回渲染整串（外部行把前缀显示两遍：mcp__mcp__demo__lorem）',
   'src/views/ToolsView.vue',
   [['</span>{{ t.dn }}</span>', '</span>{{ t.name }}</span>']],
   '显示**两遍**'],

  /* 🆕 2026-11-27：`dn` 不再从 `nm` 派生（= 模板/别处再拼一份显示名）。 */
  ['T53b `dn` 改成就地拼（显示名与名字两截各算一处，两边能各说各的）',
   'src/views/ToolsView.vue',
   [['    dn: cnOf(t.name) || nm.rest,', '    dn: cnOf(t.name) || nameOf(t).rest,']],
   '恰好一次'],

  ['T54 `nameOf` 里丢掉 isExternal 判断（内置行名字被砍掉头几个字符）',
   'src/views/ToolsView.vue',
   [['  return isExternal(t)\n    ? { pre: EXT_PREFIX, rest: n.slice(EXT_PREFIX.length) }\n    : { pre: \'\', rest: n }\n',
     '  return { pre: EXT_PREFIX, rest: n.slice(EXT_PREFIX.length) }\n']],
   '**内置行不切**'],

  ['T55 外部那颗药丸退回浅底（与内置那档分不开，标识没了）',
   '../src/octoever/static/css/agent.css',
   [['.tv-kind.ext{background:var(--c-accent);color:var(--c-on-accent)}',
     '.tv-kind.ext{background:var(--c-accent-light);color:var(--c-accent)}']],
   '药丸是**实心主色**'],

  ['T56 前缀那截不再变轻（删掉 font-weight:400，只留换色）',
   '../src/octoever/static/css/agent.css',
   [['.tv-name-p{color:var(--c-text-muted);font-weight:400}',
     '.tv-name-p{color:var(--c-text-muted)}']],
   '**变轻**'],

  ['T57 前端平台前缀改成 mcp-（与后端 `mcp_ext.PREFIX` 漂开）',
   'src/views/ToolsView.vue',
   [["const EXT_PREFIX = 'mcp__'", "const EXT_PREFIX = 'mcp-'"]],
   '**逐字同形**'],

  // ── ㉑ 只有行区滚（2026-09-29）──────────────────────────────────────────────
  ['T58 卡片上的 `min-height:0` 删掉（行区把容器撑破 ⇒ 宽屏两个滚动条并存）',
   '../src/octoever/static/css/agent.css',
   [['.tv-list{flex:1;min-height:0;display:flex;flex-direction:column;',
     '.tv-list{display:flex;flex-direction:column;']],
   '两个滚动条并存'],

  ['T59 行区那条 CSS 不再滚（又回到"整栏一起滚"）', '../src/octoever/static/css/agent.css',
   [['.tv-body{flex:1;min-height:0;overflow-y:auto}', '.tv-body{flex:1;min-height:0}']],
   '唯一滚面'],

  ['T60 窄屏那份覆盖删掉（堆叠时两个嵌套滚动条）', '../src/octoever/static/css/agent.css',
   [['\n  .tv-body{overflow-y:visible}', '']],
   '翻回不滚'],

  ['T61 卡片不再是竖排 flex 容器（三节不再自适应 ⇒ 行区拿不到确定高度）',
   '../src/octoever/static/css/agent.css',
   [['.tv-list{flex:1;min-height:0;display:flex;flex-direction:column;', '.tv-list{min-height:0;']],
   'min-height:auto'],

  ['T62 标题/intro 段落不再是"不可伸缩"（矮屏里被按比例压扁，文字叠在一起）',
   '../src/octoever/static/css/agent.css',
   [[';margin-bottom:16px;flex:none}', ';margin-bottom:16px}']],
   '都带 `flex:none`'],

  // ⚠️ T63 的锚点随第十二批多了一个 `ref="bodyEl"`（量行区高度要拿到这个节点）。
  ['T63 行区那一层丢掉类名（滚动条没人接 ⇒ 又回到整栏滚）', 'src/views/ToolsView.vue',
   [['<div ref="bodyEl" class="tv-body">', '<div ref="bodyEl">']],
   '模板里 `.tv-body` 恰好 1 处'],

  // ── ㉒ 说明文字只在上方（2026-09-30）────────────────────────────────────────
  // ⚠️ 锚点是"这一栏的收尾"那三行 + 右栏注释的第一句（注释首句在本文件里唯一）。
  ['T64 卡后面又长出一段说明（用户要求去掉的那块回来了 ⇒ 整栏重新能滚）',
   'src/views/ToolsView.vue',
   [['\n    </div>\n\n    <!-- ── 右栏：常驻详情',
     '\n      <p v-if="app.tools.length">⚠️ 这里列出的是能力，不是每次提问都会用到。</p>'
     + '\n    </div>\n\n    <!-- ── 右栏：常驻详情']],
   '卡是 `.tools-main` 的**最后一个元素子节点**'],

  ['T65 两处入口共用那份门丢掉 `!app.toolsFailed`（请求失败时先说"没有任何外部能力"、紧跟一条"没读到"横幅）',
   'src/views/ToolsView.vue',
   [['app.toolsLoaded && app.canConfigureExternal && !app.toolsFailed',
     'app.toolsLoaded && app.canConfigureExternal']],
   '两处入口共用'],

  // ── ㉓ 说明就地展开（2026-09-30 收进浮层 → 🆕 2026-10-01 第五十一批改回就地）───────
  // ⚠️ 锚点全是逐字唯一的短串：`<div v-if="hintOpen" class="ext-sk-note">` /
  //    `class="tools-hint-warn"` / `@click.prevent="hintOpen = true"` 在本文件里各
  //    **只出现一次**（加条件后必须重跑**全部**变异 —— 宽松锚点被新增的邻居喂饱过一次，
  //    见 checks/README 与 T11 那次的教训）。
  // 🔄 第五十一批**换意 4 条**（T68 / T70 / T72 / T74 与 T77）：浮层那套机制整个不在了，
  //    它们守的东西换成了"就地展开"这一侧（⛔ 不是删掉 —— 回退方向照样得有人管）。
  ['T66 说明块丢掉 `v-if="hintOpen"`（一进屏就铺在屏幕上 ⇒ 又变回常驻一块）',
   'src/views/ToolsView.vue',
   [['<div v-if="hintOpen" class="ext-sk-note">', '<div class="ext-sk-note">']],
   '说明块的门是'],

  ['T67 `hintOpen` 初值写成 `true`（默认展开 —— 用户明确不要的那一种）',
   'src/views/ToolsView.vue',
   [['const hintOpen = ref(false)', 'const hintOpen = ref(true)']],
   '初值必须是'],

  ['T68 说明块外面**又套回一层 `.ext-sk-mask`**（把遮罩加回来 —— 屏上照样正常，'
   + '说明照旧看得见，唯一能判的痕迹就是这一栏里又多了一层遮罩）',
   'src/views/ToolsView.vue',
   [['<div v-if="hintOpen" class="ext-sk-note">',
     '<div v-if="hintOpen" class="ext-sk-note ext-sk-mask">']],
   '再没有任何浮层'],

  ['T69 删掉 Esc 的成对清理（切走这一屏之后 Esc 还在被一个已经卸掉的组件监听）',
   'src/views/ToolsView.vue',
   [["onBeforeUnmount(() => window.removeEventListener('keydown', _hintEsc))", '']],
   '注册与清理成对'],

  ['T70 说明块改用 `v-show` **隐藏**（`v-if` ⇒ `v-show`）—— 屏上「只有点开才看得见」，'
   + '但那几百字**永远留在 DOM 里**：Ctrl+F 搜得到、读屏软件读得到，等于没收起',
   'src/views/ToolsView.vue',
   [['<div v-if="hintOpen" class="ext-sk-note">', '<div v-show="hintOpen" class="ext-sk-note">']],
   '门是 `v-if="hintOpen"`'],

  ['T71 空态那一行的门去掉 `!hasExternal`（明明有外部能力也照样说"没有任何外部能力"）',
   'src/views/ToolsView.vue',
   [['v-if="canHint && !hasExternal"', 'v-if="canHint"']],
   '那一行的门是'],

  ['T72 说明块**被搬到卡后面**去了（这一栏重新超出视口 —— 卡不再吃满，'
   + '兜底滚动条醒来，症状正是用户上次报的"整个页面可以下拉"）',
   'src/views/ToolsView.vue',
   [['      <div v-if="hintOpen" class="ext-sk-note">\n'
     + '        外部服务由平台统一配置：先<strong>勾选启用</strong>、再给它<strong>一个启用中的能力包</strong>，缺一条这里就不会出现。\n'
     + '        <span v-if="!hasExternal">也可能是本空间把它停用了（左栏「外部能力包」里能看见原因并勾回来），\n'
     + '          或平台刚重启过 —— 这一屏每次进来都会重新读一次。</span>\n'
     + '        <a href="#" @click.prevent="app.activeTab = \'ext\'">前往左侧「外部工具」</a>\n'
     + '        <span style="color:var(--c-text-muted)">（各空间还要在空间管理里单独开通）</span>\n'
     + '      </div>\n', ''],
    ['      </div>\n\n    </div>\n\n    <!-- ── 右栏：常驻详情',
     '      </div>\n'
     + '      <div v-if="hintOpen" class="ext-sk-note">\n'
     + '        外部服务由平台统一配置：先<strong>勾选启用</strong>、再给它<strong>一个启用中的能力包</strong>，缺一条这里就不会出现。\n'
     + '        <span v-if="!hasExternal">也可能是本空间把它停用了（左栏「外部能力包」里能看见原因并勾回来），\n'
     + '          或平台刚重启过 —— 这一屏每次进来都会重新读一次。</span>\n'
     + '        <a href="#" @click.prevent="app.activeTab = \'ext\'">前往左侧「外部工具」</a>\n'
     + '        <span style="color:var(--c-text-muted)">（各空间还要在空间管理里单独开通）</span>\n'
     + '      </div>\n\n    </div>\n\n    <!-- ── 右栏：常驻详情']],
   '紧跟在 `<h2>` 之后'],

  ['T73 `?` 从 `<h2>` 里搬出来（这一栏就又多一个子元素 —— 上一批刚修掉的那种）',
   'src/views/ToolsView.vue',
   [['<h2>可用能力<button', '<h2>可用能力</h2>\n      <button'],
    ['</span></h2>', '</span>']],
   '就长在 `<h2>` **里面**'],

  ['T74 空态那句「为什么？」**也改成 toggle**（`= true` ⇒ `= !hintOpen`）—— 从"一个外部'
   + '能力都没有"点进来的人要的是看到说明，再点一次把它关掉是反直觉的',
   'src/views/ToolsView.vue',
   [['@click.prevent="hintOpen = true"', '@click.prevent="hintOpen = !hintOpen"']],
   '**只开不关**'],

  ['T75 `?` 的门换成 `app.canConfigureExternal`（不再走那份具名的 `canHint`）',
   'src/views/ToolsView.vue',
   [['<button v-if="canHint" type="button" class="tools-hint-btn"',
     '<button v-if="app.canConfigureExternal" type="button" class="tools-hint-btn"']],
   '`?` 是 `<button type="button" v-if="canHint">`'],

  ['T76 `?` 丢掉 `type="button"`（表单里回车就成提交键）',
   'src/views/ToolsView.vue',
   [['<button v-if="canHint" type="button" class="tools-hint-btn"',
     '<button v-if="canHint" class="tools-hint-btn"']],
   '`?` 是 `<button type="button" v-if="canHint">`'],

  ['T77 给 `.ext-sk-note` 补一个 `position:absolute`（它就变回"会被 `.tools-main` 这个'
   + '滚动容器裁掉 / 跟着列表滚走"的浮层 —— 当初选遮罩弹窗的②号理由就是这个）',
   '../src/octoever/static/css/agent.css',
   [['.ext-sk-note{margin:6px 0 8px;', '.ext-sk-note{position:absolute;margin:6px 0 8px;']],
   '没有 `position`'],

  ['T78 那句「没有任何外部能力」又被抄回浮层正文（同一句话两处维护，改一次必漏一处）',
   'src/views/ToolsView.vue',
   [['外部服务由平台统一配置：', '这一屏现在没有任何外部能力。外部服务由平台统一配置：']],
   '这句**只出现一次**'],

  ['T79 说明块里那条下一跳丢掉 `v-if="!hasExternal"`（有外部能力时也说"包被停用了"）',
   'src/views/ToolsView.vue',
   [['<span v-if="!hasExternal">也可能是本空间把它停用了', '<span>也可能是本空间把它停用了']],
   '带同一道门'],

  ['T113 删掉 `.ext-sk-note` 的 `flex:none`（矮屏下这一节被 flex 压扁、文字叠在一起，'
   + '而宽屏与构建全绿 —— 卡是这一栏唯一可伸缩的那一节）',
   '../src/octoever/static/css/agent.css',
   [['border-radius:var(--radius-xs);flex:none}', 'border-radius:var(--radius-xs)}']],
   '都带 `flex:none`'],

  /* 🆕 2026-10-01：给 ㉓ 那条**新加的阳性断言**配对 —— 这一屏的说明文案此前只有
     T72（判"有没有被搬走"）这类**负断言**，句子里的准入条件改了**没有任何判据会红**。 */
  ['T114 🔴 说明块里那件准入条件被**说少了一件**（`一个启用中的能力包` ⇒ `一个能力包`）'
   + '—— 管理员照这一行把「启用」点完，模型那边照样是空的，而屏上一切看着都对',
   'src/views/ToolsView.vue',
   [['、再给它<strong>一个启用中的能力包</strong>，缺一条这里就不会出现。',
     '、再给它<strong>一个能力包</strong>，缺一条这里就不会出现。']],
   '说明块把**两件事**都说全了'],

  // ── ㉔ 换页（2026-09-30）─────────────────────────────────────────────────────
  // ⚠️ T80~T89 十条对第十二批那十条断言，一条一坑。锚点全是**逐字唯一**的短串
  //    （`shown.value.slice(` / `ref(PAGE_SIZE_FALLBACK)` / `watch(shown, () => {` …）。
  //    第十五批新添的 T93~T98 排在文件末尾（T92 之后，与编号同序）。
  ['T80 `paged` 改从 `rows` 切（筛选栏按下去什么都没发生，而换页栏看上去一切正常）',
   'src/views/ToolsView.vue',
   [['const paged = computed(() => shown.value.slice(', 'const paged = computed(() => rows.value.slice(']],
   '`paged` 是 **`shown` 切一页**'],

  ['T81 每页条数的初值写死成数字（第二份事实源：改了行高就悄悄多出/少掉一行）',
   'src/views/ToolsView.vue',
   [['const pageSize = ref(PAGE_SIZE_FALLBACK)', 'const pageSize = ref(10)']],
   '每页条数的初值是**兜底常量**'],

  ['T82 不再实测行区高度（一页固定 10 行 ⇒ 矮屏塞不下、高屏留白）',
   'src/views/ToolsView.vue',
   [['if (h > 0) pageSize.value = Math.max(1, Math.floor(body.clientHeight / h))',
     'if (h > 0) pageSize.value = PAGE_SIZE_FALLBACK']],
   '每页条数是**实测**出来的'],

  ['T83 删掉堆叠档那一支（≤1080px 按实测算 ⇒ 行数 → 页高 → 行数自我指涉）',
   'src/views/ToolsView.vue',
   [['  if (getComputedStyle(body).overflowY !== \'auto\') { pageSize.value = PAGE_SIZE_FALLBACK; return }\n', '']],
   '堆叠档（≤1080px）必须**走固定档**'],

  ['T84 总页数去掉 `Math.max(1, …)`（空清单渲染成"第 1 / 0 页"）',
   'src/views/ToolsView.vue',
   [['Math.max(1, Math.ceil(shown.value.length / pageSize.value))',
     'Math.ceil(shown.value.length / pageSize.value)']],
   '少了 `Math.max(1, …)`'],

  ['T85 删掉"筛选一变就回第 1 页"（在第 3 页改搜索词 ⇒ 停在一张空清单上）',
   'src/views/ToolsView.vue',
   [['watch(shown, () => { page.value = 1 })\n', '']],
   '筛选一变就**回到第 1 页**'],

  ['T86 删掉"越界页码夹回来"（拖高窗口 ⇒ 停在不存在的页码，行区空着）',
   'src/views/ToolsView.vue',
   [[', n => { if (page.value > n) page.value = n })', ')']],
   '条数变小（窗口变矮'],

  ['T87 「下一页」去掉 `disabled`（按钮亮着但什么也不发生）',
   'src/views/ToolsView.vue',
   [[':disabled="page >= totalPages"', ':disabled="false"']],
   '两个按钮各有一条**边界**'],

  ['T88 换页栏的门换成 `app.tools.length`（筛没了还摆一条"第 1 / 1 页"）',
   'src/views/ToolsView.vue',
   [['<div v-if="shown.length" class="tv-pager">', '<div v-if="app.tools.length" class="tv-pager">']],
   '换页栏的门是 **`shown.length`**'],

  ['T89 按钮绕开 `gotoPage` 就地改页码（夹取被绕开 ⇒ 第二份边界规则）',
   'src/views/ToolsView.vue',
   [['@click="gotoPage(page - 1)"', '@click="page -= 1"']],
   '两个按钮走的都是 `gotoPage`'],

  // ── ㉕ TDZ（2026-09-30 用户报障「页面打开是空白的了」带出来的）────────────────
  // ⚠️ 这两条不是"改坏功能"，是**改出白屏**：T90 复刻当时那一版（把 `watch(totalPages, …)`
  //    放到 `const totalPages` 之前 ⇒ setup 一进去就 TDZ）；T91 把扫描目标退回
  //    `program.body`（那里没有变量声明 ⇒ ㉕ 会**静默全绿**，守卫自己先坏掉）。
  ['T90 TDZ：`watch(totalPages, …)` 挪到 `const totalPages` **之前**（注册那一刻就求值 ⇒ 整屏白页）',
   'src/views/ToolsView.vue',
   [['const ROW_H_FALLBACK = 40', 'watch(totalPages, () => {})\nconst ROW_H_FALLBACK = 40']],
   '顶层**立即求值**的引用'],

  ['T91 ㉕ 的扫描目标退回 `program.body`（那里只有 import 与 `export default` ⇒ 扫描恒空、**静默全绿**）',
   'checks/toolsview_list_detail_check.js',
   // ⚠️ 锚点必须**跨到下一行**：`let setupBody = null` 这个串在本文件里出现两次
   //    （一次在代码里、一次就在这条变异自己的文本里）⇒ 单行锚点会被预检判"命中多处"。
   [['let setupBody = null\n;(function findSetup(n)', 'let setupBody = []\n;(function findSetup(n)']],
   '阳性对照：扫的必须是'],

  /* 🆕 2026-09-30（用户报障「我咋只能看到一条呢？」）：卡丢掉 `flex:1` ⇒ 卡退回按内容定高
     ⇒ 实测值自指 ⇒ 只列一条，而**界面完全正常**（只有 ㉑ 那条读 CSS 的判据拦得住）。 */
  ['T92 `.tv-list` 丢掉 `flex:1`（卡退回按内容定高 ⇒ 实测值自指 ⇒ 只列一条，而界面全绿）',
   '../src/octoever/static/css/agent.css',
   [['.tv-list{flex:1;min-height:0;', '.tv-list{min-height:0;']],
   '余下的高度必须真的全给卡'],

  // ── 🆕 第十五批：换页栏换成爬虫那套形状 + 「永远不动」（2026-09-30 用户：
  //    「目前换页控件能不能弄成爬虫采集当中那个任务历史的那个控件，另外就是距离页面
  //     底部目前太高了，近一点。 再就是控件是永远不动的」）────────────────────────
  // ⚠️ 这一批六条全是"界面上看着很正常"的那一类（换了形状、看着也对），一条一个坑。
  ['T93 「共 N 条」改读全量（筛出 3 条时说"共 40 条"，与"/ 共 1 页"当行打架）',
   'src/views/ToolsView.vue',
   [['共 {{ shown.length }} 条', '共 {{ app.tools.length }} 条']],
   '「共 N 条」读的是 **`shown.value.length`**'],

  ['T94 页码药丸换成主色实心块（"看着也有个高亮"，但不是用户点名的那个控件）',
   '../src/octoever/static/css/agent.css',
   [['.tv-pg-pill{display:inline-flex;align-items:center;padding:5px 13px;border-radius:var(--radius-sm);\n'
     + '  font-size:12px;font-weight:600;line-height:1;color:var(--c-text);white-space:nowrap;\n'
     + '  background:var(--grad-page)',
     '.tv-pg-pill{display:inline-flex;align-items:center;padding:5px 13px;border-radius:var(--radius-sm);\n'
     + '  font-size:12px;font-weight:600;line-height:1;color:var(--c-text);white-space:nowrap;\n'
     + '  background:var(--c-accent)']],
   '页码是一枚**彩虹药丸**'],

  ['T95 彩虹的底写死成爬虫那五个原值之一（又回到"不跟主题走 + 白字读不清"那条路上）',
   '../src/octoever/static/css/agent.css',
   [['color-mix(in srgb, var(--c-success) 45%, var(--c-surface))',
     '#4ade80']],
   '彩虹药丸的底**一个硬编码色值都没有**'],

  ['T96 换页栏改用 `position:sticky` 钉住（与窄屏"整屏一个滚动条"那档正面冲突）',
   '../src/octoever/static/css/agent.css',
   [['.tv-pager{flex:none;display:flex;align-items:center;justify-content:center;flex-wrap:wrap;',
     '.tv-pager{position:sticky;bottom:0;flex:none;display:flex;align-items:center;'
     + 'justify-content:center;flex-wrap:wrap;']],
   '换页栏**不靠定位**'],

  ['T97 `goJump` 自己再夹一次（与 `gotoPage` 两份边界规则 —— 爬虫那版就是这样）',
   'src/views/ToolsView.vue',
   [['const n = Math.round(Number(jumpPage.value) || 1)',
     'const n = Math.max(1, Math.min(totalPages.value, Math.round(Number(jumpPage.value) || 1)))']],
   '跳页只**夹一次**'],

  ['T98 跳页输入框丢掉 Esc（一次误输入留在框里，下次回车跳到一个早忘了的页码）',
   'src/views/ToolsView.vue',
   [['@keyup.esc="jumpPage = null"', '']],
   '跳页输入框：**回车**走 `goJump`'],

  /* 🆕 T99/T100：用户看完第一版说「太暗」之后补的两条 —— 一条钉"字"，一条钉"底"。 */
  ['T99 药丸的字改回白（浅彩虹上白字最差 1.53:1 —— 正是用户那句「为啥这么暗」的另一半）',
   '../src/octoever/static/css/agent.css',
   [['.tv-pg-pill{display:inline-flex;align-items:center;padding:5px 13px;border-radius:var(--radius-sm);\n'
     + '  font-size:12px;font-weight:600;line-height:1;color:var(--c-text);white-space:nowrap;',
     '.tv-pg-pill{display:inline-flex;align-items:center;padding:5px 13px;border-radius:var(--radius-sm);\n'
     + '  font-size:12px;font-weight:600;line-height:1;color:#fff;white-space:nowrap;']],
   '页码是一枚**彩虹药丸**'],

  ['T100 底混死白（`var(--c-surface)` → `#fff`）—— 底不跟主题翻了，深色下浅底配亮字读不见',
   '../src/octoever/static/css/agent.css',
   [['var(--c-success) 45%, var(--c-surface)', 'var(--c-success) 45%, #fff']],
   '四道 token 各自混的是 **`var(--c-surface)`**'],

  // ── 🆕 第十六批：筛选栏两组分段按钮 → 两组**原生下拉**（2026-09-30 用户：
  //    「上方的筛选，能不能改为下拉筛选项」）──────────────────────────────────
  // ⚠️ 这一批七条全是"控件看着完全正常"的那一类，一条一个坑。
  // ⚠️ 锚点纪律：`:option` 改完在文件里出现**两次** ⇒ ⛔ 别拿 `<option` 当锚点，
  //    锚在带 `KIND_OPTS` / `EFF_OPTS` 的那两行上，且**回源码逐字复制**（T95 的教训）。
  ['T101 读写下拉绑到类型那根轴上（`v-model="fEff"` → `fKind`）—— 控件选得动，什么都不筛',
   'src/views/ToolsView.vue',
   [['<select v-model="fEff" class="tv-flt-sel">', '<select v-model="fKind" class="tv-flt-sel">']],
   '第一组绑 `fKind`、第二组绑 `fEff`'],

  ['T102 类型那组的 `<option>` 丢掉 `:value="o.v"` —— DOM 值退回**选项文本**（"内置"），'
   + '每一档都筛出 0 行，而界面看着完全正确',
   'src/views/ToolsView.vue',
   [['<option v-for="o in KIND_OPTS" :key="o.v" :value="o.v">{{ o.t }}</option>',
     '<option v-for="o in KIND_OPTS" :key="o.v">{{ o.t }}</option>']],
   '每个 `<option>` 都显式绑 `:value="o.v"`'],

  ['T103 类型那个下拉干脆不绑（`v-model="fKind"` 整个删掉）—— 渲染正常，选了不生效',
   'src/views/ToolsView.vue',
   [['<select v-model="fKind" class="tv-flt-sel">', '<select class="tv-flt-sel">']],
   '第一组绑 `fKind`、第二组绑 `fEff`'],

  ['T104 类型那组退回旧的分段按钮（"下拉太素了，还是分段好看"）',
   'src/views/ToolsView.vue',
   [['<select v-model="fKind" class="tv-flt-sel">\n'
     + '              <option v-for="o in KIND_OPTS" :key="o.v" :value="o.v">{{ o.t }}</option>\n'
     + '            </select>',
     '<div class="tv-flt-seg">\n'
     + '              <button v-for="o in KIND_OPTS" :key="o.v" type="button" class="tv-flt-b"\n'
     + '                      :class="{ on: fKind === o.v }" @click="fKind = o.v">{{ o.t }}</button>\n'
     + '            </div>']],
   '旧的分段按钮形态'],

  ['T105 「清除」按钮丢掉 `@click` —— 一颗按下去什么都不做的按钮（筛选还在，就是清不掉）',
   'src/views/ToolsView.vue',
   [['class="tv-flt-clear" @click="clearFlt()">清除', 'class="tv-flt-clear">清除']],
   '点了就是 `clearFlt()`'],

  ['T106 给类型那个下拉加 `size="4"` —— 那一刻它从"弹出层"变成**页内列表框**，'
   + '`.tv-list{overflow:hidden}` 就**真的**会裁它了',
   'src/views/ToolsView.vue',
   [['<select v-model="fKind" class="tv-flt-sel">',
     '<select v-model="fKind" size="4" class="tv-flt-sel">']],
   '都**不带** `size` / `multiple`'],

  ['T107 下拉丢掉边框（白底卡片上再也看不见这个控件的边界 —— 而它是这一栏唯一能按的东西）',
   '../src/octoever/static/css/agent.css',
   // ⚠️ 锚点必须带上 `.tv-flt-sel` 这个选择器：光那句 `border:1px solid…;border-radius:…`
   //    在 agent.css 里出现**六次**（`--preflight` 会当场拒绝：锚点必须恰好命中一次）。
   [['.tv-flt-sel{flex:none;appearance:none;-webkit-appearance:none;font-size:12px;line-height:1.75;\n'
     + '  padding:4px 26px 4px 9px;cursor:pointer;outline:none;border:1px solid var(--c-border);\n'
     + '  border-radius:var(--radius-sm);',
     '.tv-flt-sel{flex:none;appearance:none;-webkit-appearance:none;font-size:12px;line-height:1.75;\n'
     + '  padding:4px 26px 4px 9px;cursor:pointer;outline:none;\n'
     + '  border-radius:var(--radius-sm);']],
   '有**边框 + 圆角**'],

  // ── 🆕 2026-11-09 观感批：头部计数 / 选中左条优先级 / 入参示例 ──────────────
  ['T115 删掉 `.tv-row.w.on` 那条危险色优先规则（选中一行可写工具 ⇒ 红边被主色盖掉，'
   + '"会改数据"的信号在选中瞬间消失）',
   '../src/octoever/static/css/agent.css',
   [['.tv-row.w.on{border-left-color:var(--c-danger-text)}', '']],
   '危险色优先'],

  ['T116 头部计数的门写成恒真（读取中/读失败时也显示「共 0 项」这个假结论）',
   'src/views/ToolsView.vue',
   [['const countsOn = computed(() => app.toolsLoaded && !app.toolsFailed)',
     'const countsOn = computed(() => true)']],
   '计数的门'],

  ['T117 `paramRowsOf` 不再读 `examples`（schema 里写了示例也永远不显示）',
   'src/views/ToolsView.vue',
   [['      ex: Array.isArray(d.examples) && d.examples.length\n'
     + "        ? (typeof d.examples[0] === 'string' ? d.examples[0] : JSON.stringify(d.examples[0]))\n"
     + "        : (d.example === undefined ? ''\n"
     + "          : (typeof d.example === 'string' ? d.example : JSON.stringify(d.example))),",
     "      ex: '',"]],
   'examples'],
]
