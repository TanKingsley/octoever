/* 分组 2b（左栏「外部能力包」：看得见、按本空间停用 / 恢复）结构检查。
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = 模板/脚本 AST 结构核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 */
const fs = require('fs')
const path = require('path')
// 🔴 从 `/tmp` 搬进仓库时**去硬化**（2026-09-28）：原来写死本机绝对路径
//    `/Users/changc_cq/OctoEver/...`，在 CI / 别人机器上必炸。改为按本文件位置推导：
//    `frontend-agent/checks/x.js` ⇒ ROOT = frontend-agent/，REPO = 仓根。
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const ELEM = 1

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = node[k]
    if (Array.isArray(v)) v.forEach(n => walk(n, fn))
    else if (v) walk(v, fn)
  }
}

/** 静态 class 写在 prop type 6（`name==='class'`, value.content）；`:class` 是 type 7。 */
function staticClass(node) {
  if (!Array.isArray(node.props)) return ''
  const out = []
  for (const p of node.props) {
    if (p.type === 6 && p.name === 'class' && p.value) out.push(p.value.content || '')
    // 🔴 `v-bind` 的 `name` 是 `'bind'`（不是 'class'）—— class 在 `arg.content`
    if (p.type === 7 && p.name === 'bind' && p.arg && p.arg.content === 'class') out.push('<bind>')
  }
  return out.join(' ')
}
function hasClass(node, cls) { return staticClass(node).split(/\s+/).includes(cls) }

/** 一条 `v-for` / `v-if` 的**原文**。🔴 `exp` 常是 COMPOUND_EXPRESSION（无 `.content`），
 *  静态段在 children 里是空对象 ⇒ 只有 `loc.source` 是原文。
 *  🔴 **普通元素上的 `v-if` / `v-for` 是 prop type 7（DIRECTIVE）**，`name` 是 `'if'`/`'for'`
 *     —— ⛔ 不是 type 9/11。按 9/11 去找的表现是"一条都找不到"，
 *     而调用方写 `found.length === 0 ⇒ 绿` ⇒ **一个恒绿的假断言**。 */
function dirSource(node, name) {
  const p = (node.props || []).find(x => x.type === 7 && x.name === name)
  if (!p) return null
  return p.loc && p.loc.source ? p.loc.source : ''
}
function parentMap(ast) {
  const map = new Map()
  walk(ast, n => {
    const kids = []
    for (const k of ['children', 'branches', 'elseBranch']) {
      const v = n[k]
      if (Array.isArray(v)) kids.push(...v)
      else if (v) kids.push(v)
    }
    kids.forEach(c => map.set(c, n))
  })
  return map
}
function textOf(node) {
  let out = ''
  walk(node, n => {
    if (n.type === 2 && n.content) out += n.content
    if (n.type === 5 && n.content && n.content.content) out += n.content.content
  })
  return out
}
/** 找出 summary 文本里含 `label` 的 `<details>` 节点。 */
function detailsBySummary(ast, label) {
  const pm = parentMap(ast)
  let hit = null
  walk(ast, n => {
    if (n.type !== ELEM || n.tag !== 'summary') return
    if (!textOf(n).includes(label)) return
    let p = pm.get(n)
    while (p && !(p.type === ELEM && p.tag === 'details')) p = pm.get(p)
    if (p) hit = p
  })
  return hit
}
/** 在一个子树里取全部 `v-for` 原文。 */
function forSources(roots) {
  const out = []
  for (const r of [].concat(roots)) walk(r, n => { const s = dirSource(n, 'for'); if (s !== null) out.push(s) })
  return out
}
function loadSfc(rel) {
  const src = fs.readFileSync(path.join(ROOT, rel), 'utf8')
  const { descriptor, errors } = sfc.parse(src, { filename: rel })
  assert(errors.length === 0,
    `${rel}: 模板/SFC 解析无错` + (errors.length ? ' —— ' + errors[0].message : ''))
  return { src, descriptor }
}
function jsAst(descriptor, id) {
  const sf = sfc.compileScript(descriptor, { id }).content
  return { sf, ast: parser.parse(sf, { sourceType: 'module', plugins: ['jsx'] }) }
}
function walkJs(n, fn) {
  if (!n || typeof n !== 'object') return
  if (Array.isArray(n)) return n.forEach(x => walkJs(x, fn))
  fn(n)
  for (const k of Object.keys(n)) {
    if (k === 'loc' || k === 'start' || k === 'end') continue
    walkJs(n[k], fn)
  }
}
function fnByName(ast, name) {
  let hit = null
  walkJs(ast, n => {
    if ((n.type === 'FunctionDeclaration' || n.type === 'FunctionExpression')
        && n.id && n.id.name === name) hit = hit || n
    if (n.type === 'VariableDeclarator' && n.id && n.id.name === name
        && n.init && (n.init.type === 'ArrowFunctionExpression' || n.init.type === 'FunctionExpression')) {
      hit = hit || n.init
    }
  })
  return hit
}
const srcOf = n => n && n.start != null && n.end != null ? SFC_SRC.slice(n.start, n.end) : ''
let SFC_SRC = ''

// ══ ① 新组必须存在、且排在「内部能力包」与「知识库」之间 ═══════════════════════════
{
  const { descriptor } = loadSfc('src/components/AgentConfigPanel.vue')
  const ast = descriptor.template.ast
  const grps = []
  walk(ast, n => {
    if (n.type === ELEM && n.tag === 'details' && hasClass(n, 'cfg-grp')) {
      const sm = (n.children || []).find(c => c.type === ELEM && c.tag === 'summary')
      grps.push(sm ? textOf(sm).trim().slice(0, 12) : '(无 summary)')
    }
  })
  // 🔴 阳性对照：既有 4 组必须在。一条都取不到 = 提取器坏了，
  //    那时下面那条"外部能力包在内部能力包之上"是**恒绿**的假断言。
  // ⚠️ 2026-09-28：6 → **5**。「环境变量」组已整格删除（`docs/archive/agent-workbench-design.md` §4.5，
  //    2026-09-26），组数 6→5 是**合法权益变更**，不是回归。
  // ⚠️ 2026-10-02：5 → **6**。新增「预算」组（平台化路线图 阶段 1 · 批 1：两个预算
  //    `agent_max_iters` / `agent_total_timeout` 上前端可配）。同样是**合法权益变更**。
  // ⚠️ 2026-10-02（同日 · 批 6）：6 → **7**。新增「方案」组（平台化路线图 §3「批 5」，
  //    显示名「方案」/ 代码 `scenario`）。🔴 **改这个数必须同时改三处**：
  //    本行、下面 `FOLDED` 表、以及变异 M2 的**期望串**（`["cfg-grp 组数 = 7"]`）——
  //    只改前两处的话 M2 会**继续绿**（它按期望串判"有没有红"），而那正是本仓记过的
  //    「锚会烂」：源码一动、锚失效，装置眼里的"没红"与"这条用例是空的"长得一样。
  assert(grps.length === 7, `① cfg-grp 组数 = 7（实际 ${grps.length}：${grps.join(' / ')}）`)
  const iExt = grps.findIndex(g => g.includes('外部能力包'))
  const iSkill = grps.findIndex(g => g.startsWith('内部能力包'))
  assert(iExt >= 0, `① 有「外部能力包」组（实际：${grps.join(' / ')}）`)
  /* 🔴 **顺序断言 2026-09-29 反了过来**：用户「开关也不该是这里开启啊，默认是在对话中
     进行是否启用吧……何况我们还有单独的外部能力tab页」⇒ 把这一组**提到「内部能力包」之上**
     （更显眼处），而不是像原来那样排在「内部能力包」之后。
     ⚠️ 两组**都**在（组数仍 5）—— 这条只判**先后**，⛔ 别把它并进上面那条组数断言：
     并了之后"两组都在、顺序错了"会被渲染成"少了一组"，排查方向完全不同。
     🔴 判据是**渲染顺序**（`grps` 由 DOM 顺序收集），⛔ 不是注释里那句「分组 2b」
     ——「2b」是设计稿的历史编号，位置变了编号没变（脚本里那段分组说明已同步改口）。 */
  assert(iSkill >= 0 && iSkill === iExt + 1,
    `① 🔴 它排在「内部能力包」**之上**（外部 #${iExt}、内部能力包 #${iSkill}；实际：${grps.join(' / ')}）`)

  // ══ ② 新组的 v-for 遍历 extCatalog，⛔ 不是 builtinCatalog ═══════════════════
  const det = detailsBySummary(ast, '外部能力包')
  assert(!!det, '② 提取器取到了「外部能力包」那个 details')
  if (det) {
    const srcs = forSources([det])
    assert(srcs.length === 1, `② 该组内恰好 1 条 v-for（实际 ${srcs.length}）`)
    // 🔴 判据取**这一条 v-for 自己的原文**，⛔ 不是 `test(整份源码)` ——
    //    两个名字在同一文件里都有出处，全文匹配会恒绿。
    assert(srcs.some(s => /app\.extCatalog/.test(s)),
      `② 🔴 它遍历 app.extCatalog（实际：${srcs.join(' | ') || '(无)'}）`)
    assert(!srcs.some(s => /builtinCatalog|app\.tools\b/.test(s)),
      `② 🔴 它**不**遍历 builtinCatalog / tools（实际：${srcs.join(' | ')}）`)

    // 门的判据：整组挂在 `app.extCatalog` 上（`null` = 读不到 ⇒ 连标题都不渲染）。
    const dIf = dirSource(det, 'if')
    assert(dIf !== null, '② details 上有 v-if（提取器取到了它）')
    assert(!!dIf && /app\.extCatalog/.test(dIf),
      `② 🔴 整组的门是 app.extCatalog（实际：${dIf || '(无)'}）`)
    // 组内还要有「还没拉到 / 确实一个都没有」的分岔
    assert(/extCatalogLoaded/.test(JSON.stringify(det.loc.source) + textOf(det) + String(det.loc.source)),
      '② 组内有 extCatalogLoaded 分岔（「还没拉到」与「确实没有」分开说）')
  }

  // ══ ③ 既有「内部能力包」组**没被改坏**：仍遍历 builtinCatalog ═════════════════════
  // 🔄 **2026-10-01 改名 + 默认收起**：用户「把左侧的技能能不能改为内部能力包，然后默认折叠，
  //    这一块单独不要展开」。①「技能」→「内部能力包」（与上面那组「外部能力包」成对读；
  //    语义没变，装的仍是内置工具）；②**默认收起** —— 全栏只有这一组不加 `open`，其余四组都加。
  //    ⚠️ 提取器按**新名字**找。⛔ 别把 `!!detS` 那条删成"这组可有可无" ——
  //    它红着的意思就是"名字被改回去了 / 整组被删了"，那正是要拦住的两件事。
  const detS = detailsBySummary(ast, '内部能力包')
  assert(!!detS, '③ 提取器取到了「内部能力包」那个 details')
  if (detS) {
    const srcs = forSources([detS])
    // 🔄 2026-11-08：组内从 **1 条** v-for 变成 **2 条**（外层业务分组 `toolGroups`、
    //    内层 `g.items`）—— 「恰好 1 条」那条判据随之作废。⚠️ 但**两条各自的作用**
    //    必须钉住，而数据源这一半**不能靠 v-for 原文**判了：`forSources` 给的是
    //    `v-for="…"` 那段原文，而 `app.builtinCatalog` 现在只出现在脚本里的
    //    `visibleTools` computed 里（模板遍历的是它的产物 `toolGroups`）。
    //    ⇒ 下半条改读**组件源码**：分组的数据源仍必须是 `builtinCatalog`。
    const panelSrc = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
    assert(srcs.some(s => /toolGroups/.test(s)) && srcs.some(s => /\bin\s+g\.items\b/.test(s)),
      `③ 🔴 内部能力包按业务分组渲染（外层 toolGroups / 内层 g.items）`
      + `（实际：${srcs.join(' | ') || '(无)'}）`)
    assert(/app\.builtinCatalog\.filter\(/.test(panelSrc),
      '③ 🔴 分组的数据源仍是 `builtinCatalog`（⛔ 换成 `app.tools` ⇒ 停用的整行消失、'
      + '再也没有勾回来的入口）')

  }

  // 🔴 **默认收起**（2026-10-01）：`open` 是**静态属性**（prop type 6）⇒ 判的是
  // 「这个属性在不在」，⛔ 不是它的值 —— `open="false"` 在 HTML 里**照样展开**，
  // 而那种写法在这条断言下会绿（"看着像关掉了、其实没有"，正是本仓最贵的一类假绿）。
  // 🆕 用户同批又补了两组（「还有提示词和记忆设置都默认折叠吧」）⇒ 六组里**只剩**
  //    「外部能力包 / 知识库」两组默认摊开：那两组是"进来就要动手选"的，
  //    另外四组是"看一眼参数、偶尔改一次"，摊开会把要动的两组挤出视口。
  // ⚠️ 判据写成**一张表 + 报出"实际还开着的那几组"**，⛔ 不拆成三条并列断言：
  //    并列写的话每条都要配自己的变异，而它们打的是同一段代码。
  //    下面 M2c / M2d / M2e **各钉不同的一组**（内部能力包 / 提示词 / 预算），
  //    证明这条判据不是只在某一组上有效（⚠️「记忆设置」没有专属变异，由同一条判据覆盖）。
  // ⚠️ 组名缺失（改名 / 整组被删）也计入"还开着"—— 取不到 = 这条判据对它失效，
  //    而那正是要拦住的状态，⛔ 别把 `!d` 当成"跳过"。
  // 🆕 2026-10-02（批 6）：那一组进表 —— 它也是"挑一次、长期不动"的那一类。
  // 🔄 S3′：组名从「方案」改成「技能」（方案与流程并成一块），**表里那一格跟着改名**。
  //    ⚠️ 改名这件事本身就是这条判据最容易静默失效的地方：旧名取不到 `detailsBySummary`
  //    ⇒ `!d` ⇒ 计入"还开着" ⇒ 会红（这是**对的**，但它红得像是"组被展开了"，
  //    而真实原因是"表里那个名字已经不是屏幕上的名字了"）—— 报错里印的是组名表，看得出。
  // 🔴 新组进 `FOLDED` 的**必要条件**是同时给它配一条专属变异（下面 M2i），
  //    理由与 M2d/M2h 那两段逐字相同：「写成一张表」最容易坏的形态是
  //    "表里只生效了前几组"，那时既有变异照样红，而**新那一组静默不设防**。
  const FOLDED = ['提示词', '内部能力包', '记忆设置', '预算', '技能']
  const stillOpen = FOLDED.filter(nm => {
    const d = detailsBySummary(ast, nm)
    return !d || (d.props || []).some(p => p.type === 6 && p.name === 'open')
  })
  assert(stillOpen.length === 0,
    `③ 🔴 这几组默认**收起**（${FOLDED.join(' / ')}）—— 实际还开着：${stillOpen.join(' / ') || '(无)'}`)

  // ══ ③b 标题行的说明图标（2026-10-01）════════════════════════════════════════
  // 用户：「有部分里面有提示信息，如**提示词与知识库下方**，这种就放在**对应标题列的右侧**，
  //       只展示图标，换个 svg。光标悬浮时，显示对应信息即可」
  // ⇒ 那两段散文从**组内正文**搬成**标题行的 tooltip**。这里守的是「**搬了，没丢**」：
  //   🔴 每个组的标题行里**恰好一个带非空 `title` 的 `.cfg-hint`** ——
  //   ⛔ 空 `title` 是最像成功的一种失败：图标在、位置对、悬浮**什么都不弹**，
  //   与"这句说明根本不存在"在界面上**完全一样**（而 build 与其余 54 条全绿）。
  //   ⚠️ 判据按**组名**逐个取，⛔ 不写成"全屏有几个 .cfg-hint" —— 那种计数对
  //   "两个图标都长在提示词组里"照样绿（另一个组的说明**静默丢了**）。
  //   🆕 2026-10-05：「预算」组**也**搬进了一颗（见 ③e/③f），所以它一并进这轮循环 ——
  //   加进来的那一次本身就是一条断言（本器按**组的个数**记账）。
  for (const nm of ['提示词', '知识库', '预算']) {
    const d = detailsBySummary(ast, nm)
    const hints = []
    if (d) walk(d, n => { if (n.type === ELEM && hasClass(n, 'cfg-hint')) hints.push(n) })
    // 🔄 **2026-10-01 当天翻案**：这里原来看的是 `title`。而 `title` 在 DOM 里、
    //    `cursor:help` 也生效，用户**悬浮就是看不到内容**（原话：「显示一个问号。但是
    //    没有看到…内容」）⇒ 说明改成**自绘气泡**：文本存 `data-tip`，由 `agent.css`
    //    的 `.cfg-hint::after` 画（那条规则归 ③c 守）。⛔ 别把这一格改回 `title`。
    const tipped = hints.filter(h => (h.props || []).some(
      p => p.type === 6 && p.name === 'data-tip' && p.value && (p.value.content || '').trim()))
    // 🔴 图标**得画得出来**：`v-html` 是 svg 字符串唯一的落点（`Icons.info` 是个字符串）。
    // 少了它，span 里**空无一物** —— 屏上那个位置什么都没有，而 `title` 其实还在
    // （浏览器只对**有内容**的元素画悬浮提示，一个空的 span 悬不到）⇒ 那句说明对用户
    // **彻底消失**，`build` 与其余 55 条全绿。⛔ 这一支**不能**靠"span 在不在"覆盖：
    // span 一直都在，`v-html` 没了它照样在。
    // ⚠️ 取法用现成的 `dirSource`（回的是整条属性原文 `v-html="Icons.info"`）：
    // 直接读 `p.value.content` 是**恒假**的 —— 指令节点的 `value` 是 DirectiveNode，
    // 表达式在它的 **`exp`** 上（`p.value.content` 是 `undefined`，regex 永远不命中
    // ⇒ 两个组一起判红，而"红"看着还挺像回事）。
    const drawn = hints.filter(h => /\bIcons\s*\.\s*info\b/.test(dirSource(h, 'html') || ''))
    assert(hints.length === 1 && tipped.length === 1 && drawn.length === 1,
      `③b 🔴 「${nm}」组标题里恰好一个**带非空 data-tip、且 v-html 画着 Icons.info** 的 .cfg-hint`
      + `（实际：图标 ${hints.length} 个 / 带 data-tip ${tipped.length} 个 / 画着 info ${drawn.length} 个）`)
  }

  // ══ ③e/③f 🔴 「预算」组那两段说明搬进了 tooltip，**不是丢了**（2026-10-05）══════════
  // 用户：「左边的预算当中的提示信息太长了，要么就 hover 时显示，要么直接删掉，
  //       要么学习知识库右侧的提示符」⇒ 走第三条（= 前两条的合体）：那两段散文进 tooltip。
  // ⚠️ ③b 只看 `data-tip` **非空** —— 把那段文案**换成任何一句话**它都照样绿，而
  //    "换了内容"与"整段丢了"在界面上**长得一模一样**：图标在、也能弹，弹的是别的
  //    （= `false-green-test-traps` 第 25 条「匹配到了同一切片里的邻居」的变体）。
  //    ⇒ ③e 盯**内容**：两半各取一个**只在那段说明里出现**的连写（取词前先确认别处没有：
  //      `跨恢复累计` / `省略说明` 全文件各 1 处，都在那条 `data-tip` 里）。
  // ⛔ ③f 守反面：正文里**一个 `.cfg-note` 都不许有** —— 那两段散文已经上了 hover，
  //    抄回来 = 屏上又是三段散文，而 hover 那颗图标也还在，两处讲同一件事。
  //    🔄 **2026-10-05 当天翻案**：原先这里判 `=== 1`（"留的那一个是 `followDefaults`
  //    那行状态"）。用户随后说「文字信息可以去掉」并**逐字引了那句** ⇒ 状态行也撤了
  //    （同「记忆设置」组同款那一行，见 `AgentConfigPanel.vue` 两处撤销注释）
  //    ⇒ 这一格从 `1` 改成 `0`。
  //    🔴 **改 `=== 0` 之后必须自己补回"组在不在"**：组取不到时 `budgetNotes` 恒 `0`
  //    ⇒ 老写法（`=== 1`）会当场红，新写法会**恒绿**（本文件第 24 条那族的反面：
  //    这次是"判据自己变成空操作"）。所以把 `!!budgetGrp` 并进同一条断言 ——
  //    ⛔ 别拆成两条（拆了就是"组没了"与"散文抄回来了"各报各的，而两者其实是同一件事：
  //    这一组的正文长什么样已经没人管了）。
  const budgetGrp = detailsBySummary(ast, '预算')
  let budgetTip = ''
  let budgetNotes = 0
  if (budgetGrp) walk(budgetGrp, n => {
    if (n.type !== ELEM) return
    if (hasClass(n, 'cfg-hint')) {
      const p = (n.props || []).find(p => p.type === 6 && p.name === 'data-tip')
      if (p && p.value) budgetTip = p.value.content || ''
    }
    if (hasClass(n, 'cfg-note')) budgetNotes++
  })
  assert(/跨恢复累计/.test(budgetTip) && /省略说明/.test(budgetTip),
    `③e 🔴 「预算」组那两段说明搬进了标题 tooltip 且**没丢**（\`data-tip\` 里要同时找得到`
    + `「跨恢复累计」与「省略说明」两个连写）（实得：${budgetTip ? budgetTip.length + ' 字' : '**空的**'}）`)
  assert(!!budgetGrp && budgetNotes === 0,
    `③f 🔴 「预算」组**取得到**且正文里**一个 \`.cfg-note\` 都没有**（说明全在 hover，状态行也撤了），`
    + `⛔ 别把搬走的散文抄回正文（实得：组 ${budgetGrp ? '在' : '**没取到**'}，`
    + `\`.cfg-note\` ${budgetNotes} 个）`)

  // ══ ③g~③i 🔴 四个滑块那道**蓝色已走过填充**（2026-10-05 用户：「拖拽条…过于粗糙」）══
  // 自绘轨道之后，左侧那一截靠 CSS 变量 `--slider-p` 填色（`agent.css` 那条渐变读它）。
  // 🔴 三个各自会**静默**坏掉的形状，一条一坑：
  //   · **漏绑一个滑块** —— 那一格永远空轨，而旁边三格都填着，看着像"这一项没有值"；
  //   · **CSS 里那条渐变不再读 `--slider-p`** —— 轨道整条一个颜色，只是丢了位置信息；
  //   · **分母守卫被拿掉** —— `min == max` 时算出 `NaN%`，整条 `background` 在计算值阶段
  //     被判非法 ⇒ 轨道**整条变透明**（滑块还在、还能拖），而 build 与其余闸门全绿。
  // ⚠️ 三条都取**逐字**的词（`fillStyle(` / `--slider-p` / `hi > lo`），⛔ 不用"包含 slider"
  // 这类宽词：这个文件里 `cfg-slider` 出现好几处，宽词会匹配到**邻居**（第 25 条陷阱）。
  // ⚠️ 本块**自己读文件**（`tplSource` / `cssSource` 这些名字在本块里并不存在 ——
  //    下面 ③c 那个 `const css` 在本块**之后**才声明，直接引用就是 TDZ）。
  //    名字带 `slider` 前缀：同一个块里不许重名（重名 = SyntaxError，而装置会把它读成
  //    "检查自己崩了 ⇒ 没红"）。
  const sliderVueSrc = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  const sliderCssSrc = fs.readFileSync(path.join(ROOT, '../src/octoever/static/css/agent.css'), 'utf8')
  const rangeTags = (sliderVueSrc.match(/<input[^>]*type="range"[\s\S]{0,400}?>/g) || [])
  const filled = rangeTags.filter(t => t.includes('fillStyle('))
  assert(rangeTags.length === 4 && filled.length === 4,
    `③g 🔴 四个滑块（记忆轮数 + 「预算」组三项）**每一个**都绑了 \`fillStyle()\``
    + `（漏一个 = 那一格永远空轨，而旁边三格都填着）（实得 range ${rangeTags.length} 个，`
    + `绑了 ${filled.length} 个）`)
  const trackRule = (sliderCssSrc.match(/::-webkit-slider-runnable-track\{[^}]*\}/) || [''])[0]
  const baseRule = (sliderCssSrc.match(/\.cfg-slider input\[type=range\]\{[^}]*\}/) || [''])[0]
  assert(/var\(--slider-p/.test(trackRule) && !/accent-color/.test(trackRule)
    && !/accent-color/.test(baseRule),
    `③h 🔴 轨道那条规则用 \`var(--slider-p\` 填色，且 \`accent-color\` 已从滑块规则里撤掉`
    + `（两者不是叠加关系：留着 \`accent-color\` 只会让人以为填充是它画的）`
    + `（实得轨道规则 ${trackRule ? trackRule.length + ' 字' : '**没取到**'}，`
    + `基准规则 ${baseRule ? baseRule.length + ' 字' : '**没取到**'}）`)
  const fillFn = (sliderVueSrc.match(/function fillStyle\(v, min, max\)\s*\{[\s\S]{0,520}?\n\}/) || [''])[0]
  assert(/hi\s*>\s*lo/.test(fillFn),
    `③i 🔴 \`fillStyle()\` 里**有分母守卫**（\`hi > lo\` —— \`min == max\` 时不除）——`
    + `少了它算出来是 \`NaN%\`，整条 \`background\` 在计算值阶段被判非法 ⇒ 轨道整条变透明`
    + `（实得 ${fillFn ? fillFn.length + ' 字' : '**没取到**'}）`)

  // ══ ③j 🔴 分组是**轻卡片**，而卡片**不许裁子元素**（2026-10-05）══════════════════
  // 用户：「每组用轻卡片包裹，`border-radius: 8px`；底部加极细分隔线，不用大面积色块」。
  // 🔴 这条最容易顺手带进来的是 `overflow:hidden`（自绘圆角的**标准动作**）——
  //    而 `summary` 里那颗 `.cfg-hint` 的气泡是 `position:absolute`、**探出卡片上缘**画的。
  //    裁掉之后：图标还在、悬停**什么都不弹**，build 与其余闸门全绿 ——
  //    与 ③c 守着的那次用户报障（「显示一个问号。但是没有看到…内容」）**同一种症状**，
  //    只是这次的动因是我自己加的圆角。⇒ 圆角挂在 `summary` 身上，卡片本身一个 `overflow` 都没有。
  const cardCssSrc = fs.readFileSync(path.join(ROOT, '../src/octoever/static/css/agent.css'), 'utf8')
  const grpRule = (cardCssSrc.match(/\.cfg-grp\{[^}]*\}/) || [''])[0]
  assert(/border-radius:\s*var\(--radius-sm\)/.test(grpRule) && !/overflow/.test(grpRule),
    `③j 🔴 分组是**轻卡片**（\`border-radius:var(--radius-sm)\` —— 就是 8px，但⛔ 不许就地写`
    + ` \`8px\`：那是 pytest 的 \`test_border_radius_必须走_token\` 管的）且**不裁子元素**`
    + `（\`.cfg-grp\` 那条规则里 \`overflow\` 一个都不许有 —— 裁掉的话那颗说明气泡整颗消失，`
    + `而屏上看着只是"悬停没反应"）（实得 ${grpRule || '**没取到**'}）`)

  // ══ ③k 🔴 填充段是**渐变**，不是纯色（2026-10-05 第二版）══════════════════════
  // 用户：「这个拖拽条太细了，宽一点，然后颜色渐变」。轨高那半（2px → 5px）在 `--preflight`
  // 与视觉上都归人眼，**只有"渐变的形状"能钉**：
  //   · 起点是 `color-mix(in srgb,var(--c-accent) …,var(--c-surface))` —— ⛔ **不是写死的
  //     hex**：写死的话深色主题下会与 `--c-accent` 撞成同色、渐变**静默消失**（浅色下正常）；
  //   · 两个色标都压在 `var(--slider-p)` 上 ⇒ 不论拖到哪儿，填充段永远是"浅→深"完整一段
  //     （若按 0%/100% 铺渐变，拖到 20% 时只看得到最浅那头 = 看着像"没填上色"）。
  // ⚠️ 别把这条并进 ③h：③h 判的是"**读不读** `--slider-p`"（填色跟着走到哪儿），
  //    这条判的是"**那段色是不是渐变**"。退化成纯色时 ③h 照样全绿（M44 就是这一下）。
  assert(/linear-gradient\(\s*to right/.test(trackRule)
    && /color-mix\(in srgb,\s*var\(--c-accent\)/.test(trackRule),
    `③k 🔴 轨道的填充段是**蓝族渐变**：\`linear-gradient(to right,…)\` 的起点走`
    + ` \`color-mix(in srgb,var(--c-accent) …,var(--c-surface))\`（⛔ 不是纯色、`
    + `更不是写死的 hex —— 写死某一个色值会让**深色主题下渐变消失**，因为它与深色下的`
    + ` \`--c-accent\` 同色，而浅色下一切正常）（实得轨道规则 ${trackRule || '**没取到**'}）`)

  // ══ ③c 那个气泡**真的画得出来**（`data-tip` 只是段文本，得有 CSS 读它）══════════════
  // 🔴 用户 2026-10-01 那次报障的真身就在这一层：属性在 DOM 里、光标也变了问号，
  //    可**悬浮什么也不弹**。⇒ 判据不能停在"属性在不在"，要问"**画它的那条规则在不在**"。
  //    ⛔ 只留属性不留规则 = 悬浮**什么都没有**，而 ③b 与其余 56 条**全绿**（M2g 专守）。
  // 三件套缺一不可（第三条是**定位锚**：没有它，气泡按更远的祖先定位、会被
  // `.wb-cfg-body` 的 `overflow:auto` 裁掉，而前两条照样绿）。
  const css = fs.readFileSync(path.join(ROOT, '../src/octoever/static/css/agent.css'), 'utf8')
  assert(/\.cfg-hint::after\s*\{[^}]*content:attr\(data-tip\)/.test(css)
      && /\.cfg-hint:hover::after\s*\{[^}]*opacity:1/.test(css)
      && /\.cfg-grp>summary\s*\{[^}]*position:relative/.test(css),
    '③c 🔴 `agent.css` 里真有画那个气泡的三件套（`.cfg-hint::after{content:attr(data-tip)}`'
    + ' + `:hover::after{opacity:1}` + `.cfg-grp>summary{position:relative}` 当定位锚）')

  // ══ ③d 🔴 那个「大问号」不会再回来（2026-10-05）════════════════════════════════
  // 同一件事用户报了**两次**：2026-10-01「光标悬停**显示一个问号**」、2026-10-05「不要悬停时
  // 还又出现个**大问号**」。第一次只改了气泡（③c 那一层），**光标一个字没动** ⇒ 问号一直在。
  // 真身就是 `cursor:help` 本身：macOS 把它画成**带问号的箭头**。⛔ 不是图标（`Icons.info`
  // 是圈+i，③b 守着）、也不是多出来的第二条 tooltip。
  // ⛔ 缺了这条，`cursor:help` 被写回去时**屏上那个问号原样回来**，而 ③b/③c 与其余全绿
  //    —— 它们只看 `data-tip` 与气泡那三条规则，一个字都不提光标。
  // 后半条守本批**新加**的尖角（`::before`）：它同样属于"静默消失、全绿"那一族 ——
  //    没有尖角气泡照样弹（功能完好），只是看着"贴"在底上，没有东西指向那颗图标。
  assert(!/\.cfg-hint\b[^{]*\{[^}]*cursor:\s*help/.test(css)
      && /\.cfg-hint\b[^{]*\{[^}]*cursor:\s*pointer/.test(css)
      && /\.cfg-hint::before\s*\{[^}]*rotate\(45deg\)/.test(css),
    '③d 🔴 `.cfg-hint` 走 `cursor:pointer`（⛔ 不是 `help` —— macOS 会把它画成问号光标，'
    + '就是用户报的那个「大问号」）+ 有一枚指向图标的尖角 `.cfg-hint::before`（转 45°）')
}

// ══ ④ 脚本：勾选态/发键/计数 的三条判据 ═══════════════════════════════════════
{
  const { src, descriptor } = loadSfc('src/components/AgentConfigPanel.vue')
  const { sf, ast } = jsAst(descriptor, 'acp')
  SFC_SRC = sf

  // 状态读本地乐观值，⛔ 不是目录里的 r.space_disabled
  const isExtOff = fnByName(ast, 'isExtOff')
  assert(!!isExtOff, '④ 有 isExtOff 函数')
  if (isExtOff) {
    assert(/disabledSkills/.test(srcOf(isExtOff)),
      `④ 🔴 isExtOff 读 agentCfg.disabledSkills（实际：${srcOf(isExtOff)}）`)
    assert(!/space_disabled/.test(srcOf(isExtOff)),
      `④ 🔴 isExtOff **不**读目录快照 r.space_disabled（读了会"点了弹回原状"）`)
  }

  // 阻断码必须排掉 space_disabled
  const ebo = fnByName(ast, 'extBlockedOther')
  assert(!!ebo, '④ 有 extBlockedOther 函数')
  if (ebo) {
    assert(/'space_disabled'/.test(srcOf(ebo)),
      `④ 🔴 extBlockedOther 排掉 'space_disabled'（不排会让每个停用中的包都多一句"装不上"）`)
  }

  // 给不给勾选框：可装配 **或** 现在就停用着（后半句是清掉 pack_gone 的唯一路）
  const canT = fnByName(ast, 'canToggleExt')
  assert(!!canT, '④ 有 canToggleExt 函数')
  if (canT) {
    assert(/extBlockedOther/.test(srcOf(canT)) && /isExtOff/.test(srcOf(canT)),
      `④ 🔴 canToggleExt = 无别的阻断 **或** 已停用（实际：${srcOf(canT)}）`)
  }

  // 发键：整表 + 用后端下发的 r.key，⛔ 不自己拼
  const tg = fnByName(ast, 'toggleExtSkill')
  assert(!!tg, '④ 有 toggleExtSkill 函数')
  if (tg) {
    const body = srcOf(tg)
    assert(/disabled_skills/.test(body), `④ toggleExtSkill 发的是 disabled_skills（实际：${body}）`)
    assert(/\.key/.test(body), '④ 🔴 用的是后端下发的 r.key')
    // 🔴 反面：⛔ 不许自己拼 `server_id + '/' + skill_id`（`skill_key` 的第二个实现）
    assert(!/server_id[^\n]*\+[^\n]*skill_id/.test(body),
      '④ 🔴 toggleExtSkill 没有自己拼 server_id + skill_id')
    assert(!/\.sort\(\)/.test(body) === false, '④ 发全量（[...off].sort()），不是增量')
  }

  // 码表：与后端 loader.BLOCKERS 一一对应（这里是**写死的期望值**，⛔ 不从被测源码推）
  const txt = fnByName(ast, 'extBlockedText') ? srcOf(fnByName(ast, 'extBlockedText')) : ''
  assert(/EXT_BLOCK_TEXT/.test(txt), '④ extBlockedText 走码表')
  assert(/\|\|\s*c\b/.test(txt), `④ 🔴 缺码回落成码本身（⛔ 不是空串）（实际：${txt}）`)
  const WANT = ['tenant_off', 'platform_off', 'server_off', 'orphan_unknown',
                'skill_off', 'tool_off', 'orphan', 'pack_gone',
                // 🆕 `pack_gone_unknown`：平台配置**读不到**时的那一态，与 `pack_gone`
                // 不是一件事（那条是"平台确实没这个包了"）⇒ **两条都必须在**。
                // ⚠️ 正则 `pack_gone['"]?\s*:` **不会**误中 `pack_gone_unknown:`（`_` 挡住了）
                // ⇒ 少哪一条就报哪一条，不会互相顶替。
                'pack_gone_unknown',
                // 🆕 批 15（D4）：包里的工具**一部分**坏了。🔴 这两条与上面九条**不是一类**
                // —— 上面每一条都是"整包装不上"，这两条是"包装得上、少几个工具"
                // ⇒ 必须有对应的 `EXT_PARTIAL_CODES` 把它们排除在"能不能装"之外
                // （下面 ④d 那条判据守的就是这件事）。
                'tools_partial_off', 'tools_partial_orphan']
  // 🪦 2026-10-01 口径反转：`egress_unset` 从前面的 `WANT` 里**删掉了**（原为 10 项）。
  // 后端 `loader._tool_blockers` 不再产出这个码（见那边的墓志）⇒ 码表里也不该有它。
  // ⛔ 别只删这一项就完事 —— 下面那条**负断言**才是本批真正要守的东西。
  const missing = WANT.filter(c => !new RegExp(`['"]?${c}['"]?\\s*:`).test(sf))
  assert(missing.length === 0,
         `④ 码表覆盖后端全部 ${WANT.length} 个码（缺：${missing.join(',') || '无'}）`)
  // ④b 🔴 **反面**：`egress_unset` 这一格**必须不在**码表里。
  // 上面那条"覆盖全部 WANT"只证明了"该有的都有"，证明不了"不该有的没有" ——
  // 而这一批的失误恰恰是"退役了闸门、却把码表那一格留着"：留着不报错、不影响渲染，
  // 只是那句「码表与后端 BLOCKERS 一一对应」悄悄变成假话（多一格永远命不中的键）。
  //
  // 🔴 走 **AST 的对象键**，⛔ 不是 `!/egress_unset\s*:/.test(sf)`：`sf` 是
  // `compileScript` 的产物、**注释原样在里面**，而这一格的墓志注释里必然要提到那个码名
  // ⇒ 文本正则会把**注释**判成码表（我第一版就是这么写的，它当场把这条判红了）。
  // 只数 `EXT_BLOCK_TEXT` 那个对象字面量自己的键，注释就够不着它。
  // 变异：M2b（把 `egress_unset: '…'` 那一格加回 `AgentConfigPanel.vue`）⇒ 红。
  const KEYS = []
  walkJs(ast, n => {
    if (n.type === 'VariableDeclarator' && n.id && n.id.name === 'EXT_BLOCK_TEXT'
        && n.init && n.init.type === 'ObjectExpression') {
      KEYS.push(...n.init.properties.filter(p => p.type === 'ObjectProperty')
        .map(p => p.key.name || p.key.value))
    }
  })
  assert(KEYS.length > 0, '④b 没找到 `EXT_BLOCK_TEXT` 对象字面量（装置锚点失效）')
  assert(!KEYS.includes('egress_unset'),
    '④b 🔴 码表里**不该再有** `egress_unset` —— 后端已不再产出它'
    + '（口径不再是准入条件），这一格今天永远不会被命中，只会让"与 BLOCKERS 一一对应"变成假话')

  // ══ ④d 批 15（D4）：「部分工具坏了」那两条码**不致命** ═══════════════════════
  // 🔴 这一组守的是一个**方向的判错**，而不是"码表全不全"：
  //    `blocked_by` 现在可以带着两条"包装得上、只是少几个工具"的码 ⇒
  //    「能不能装」必须由**排掉它们之后**的结果回答。
  //
  //    判错的失效形态（两个方向都没有红灯，只有界面上是错的）：
  //    ① 不排 ⇒ `extTotal`/`extOnCount` 把**正常挂着工具**的包算成"装不上"，
  //       连勾选框都不给（`canToggleExt`）⇒ 那行**永远勾不上**；
  //    ② 反过来把致命的漏进"部分"⇒ 装不上的包看着能用。
  //    ⚠️ ⛔ **不许把判据写成"`blocked_by` 空不空"**：那是同一件事的另一种写错法
  //    （部分码非空 ⇒ 一个装得上的包被判成装不上）。
  const partialDecl = []
  walkJs(ast, n => {
    if (n.type === 'VariableDeclarator' && n.id && n.id.name === 'EXT_PARTIAL_CODES'
        && n.init && n.init.type === 'ArrayExpression') {
      partialDecl.push(...n.init.elements.filter(Boolean).map(e => e.value))
    }
  })
  assert(partialDecl.length === 2
    && partialDecl.includes('tools_partial_off')
    && partialDecl.includes('tools_partial_orphan'),
    `④d 🔴 有 EXT_PARTIAL_CODES 且恰好列出那两条部分码（实际：${JSON.stringify(partialDecl)}）`)
  assert(/EXT_PARTIAL_CODES/.test(srcOf(ebo)),
    `④d 🔴 extBlockedOther 排掉那两条部分码（实际：${srcOf(ebo)}）`)
  // 两个计数：各自找它的 `const X = computed(...)` 声明体，看判据走的是哪一份。
  for (const [nm, why] of [['extTotal', '分母'], ['extOnCount', '分子']]) {
    let decl = null
    walkJs(ast, n => {
      if (n.type === 'VariableDeclarator' && n.id && n.id.name === nm && n.init) {
        decl = decl || n
      }
    })
    assert(!!decl, `④d 有 ${nm}`)
    if (decl) {
      const body = srcOf(decl)
      assert(/extBlockedOther/.test(body),
        `④d 🔴 ${nm}（${why}）走 extBlockedOther，⛔ 不是判 blocked_by 空不空`
        + `（实际：${body}）`)
      assert(!/blocked_by/.test(body),
        `④d 🔴 ${nm} 不直接判 blocked_by（那会把"部分工具坏了"的包算成装不上）`
        + `（实际：${body}）`)
    }
  }
  const deadFn = fnByName(ast, 'extDeadTools')
  assert(!!deadFn, '④d 有 extDeadTools（部分坏掉的工具名**只从后端 tools 数组来**）')
  if (deadFn) {
    const body = srcOf(deadFn)
    assert(/\.tools\b/.test(body) && /available/.test(body),
      `④d 🔴 extDeadTools 读后端的 tools[].available（实际：${body}）`)
  }

  // ══ ④c 「技能」组（2026-10-02 · 批 6；S3′ 与「流程」合成一条线）═══════════════
  // 🔴🔴 本组钉的是**一个方向**：`skill_ids` 是**启用表**（勾上才进去），
  //    ⛔ 不是「内部能力包」那种**停用表**（列进去=关掉）。两者在同一个面板里挨着，
  //    照抄上一组的写法就会写反，而**写反的表现是"勾一个，别的全消失"** ——
  //    界面上没有任何报错，保存还是 200（发出去的 `skill_ids` 只有一项、
  //    后端照单全收），刷新之后**本空间其他技能全部静默关闭**。
  //    ⇒ 这条断言的价值全在"反面"，所以下面三条里有一条是**负**断言。
  const isOn = fnByName(ast, 'isOn')
  assert(!!isOn, '④c 有 isOn 函数')
  if (isOn) {
    const b = srcOf(isOn)
    // 读**本地乐观值**（勾了立刻变），⛔ 不是目录快照 `s.enabled`（读了会"点一下弹回原状"）
    assert(/skillIds/.test(b),
      `④c 🔴 isOn 读 agentCfg.skills.skillIds（实际：${b}）`)
    assert(!/\.enabled\b/.test(b),
      '④c 🔴 isOn **不**读目录快照 s.enabled（读了会"点了弹回原状"）')
  }
  const tgS = fnByName(ast, 'toggleSkill')
  assert(!!tgS, '④c 有 toggleSkill 函数')
  if (tgS) {
    const b = srcOf(tgS)
    assert(/skill_ids/.test(b), `④c toggleSkill 发的是 skill_ids（实际：${b}）`)
    // 🔴 **反面**：⛔ 不许发 `disabled_scenarios` / `disabled_skills` 之类的停用表键 ——
    //    方向反了就是"勾一个、其余全没了"（见上面那段）。
    assert(!/disabled_scen/.test(b),
      '④c 🔴 toggleSkill 发的**不是**停用表（⛔ 别照抄 toggleTool）')
    // 发的是**整表**（基于当前值算出全量），⛔ 不是增量
    assert(/\.\.\.cur|cur\.filter/.test(b),
      `④c 🔴 发全量（基于当前 skillIds 算），不是增量（实际：${b}）`)
  }
}

// ══ ④d 「流程」那一档（2026-10-02 · 批 8b；S3′ 后仍在这一个分组里）══════════════
// 🔴🔴 本组钉的是**形态**：流程**互斥单选**（⛔ 不是像上面方案那样的多选表）。
//    后端 `flow_id` 是**单个串**（两条流程会抢同一轮：都要往 system 里夹步进指令）
//    ⇒ 前端若写成多选，界面上能同时点亮两条、存下来只生效一条，**没有任何红灯**。
//    ⇒ 三条判据分别打它的**分组**（`name`）、**发键**（把别的那条拿掉）、
//      以及**勾选态来源**（读本地乐观值，⛔ 不读目录快照）。
//    🔄 S3′：发键从 `flow_id: id` 换成了 `skill_ids: [...rest, id]` ——
//    "互斥"这件事**从键的形状搬到了这一行代码里**（以前是单值键兜住，
//    现在是一条列表，必须**先摘掉旧的那条**）。判据跟着搬，⛔ 别只改名字。
{
  const src = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  /* 🔴 **判据只扫单选框那一行本身**（`<input … name="agent-skills-flow" …>`），⛔ 不扫整个文件：
     整文件扫的话，**注释里写一句 `⛔ 不是 f.enabled`** 就会被自己的说明文字打红 ——
     而那条注释恰恰是下一手最需要看到的东西（"为什么不能读快照"）。
     ⚠️ 同理，"有几处 `name`"也从**元素**里数，⛔ 不从全文数（注释里也会提到它）。 */
  const radioInputs = src.match(/<input[^>]*name="agent-skills-flow"[^>]*>/g) || []
  // ⚠️ 这句**不能用模板串**：里面那个反引号会**提前闭合**模板（同本仓记过的那次
  //「JS 模板串注释里写反引号」），症状是整份检查 `SyntaxError` 崩掉
  // ⇒ **一条 ✗ 都不打印** ⇒ 变异机读成"没红"（第 24 条陷阱）。本批真踩过一次。
  assert(radioInputs.length >= 2,
    '④d 🔴 流程的单选框带 `name="agent-skills-flow"`（实际 ' + radioInputs.length + ' 个 input）—— '
    + '丢了它每个 radio 各成一组，界面上能同时选中两条，而服务端只存得下一条（另一条仍然亮着 = 谎报）')
  // 勾选态读**本地乐观值**（同 `isOn` 那条），⛔ 不是目录快照 `f.enabled`。
  assert(!radioInputs.some(t => /\.enabled\b/.test(t)),
    '④d 🔴 流程的勾选态**不**读目录快照 `f.enabled`（读了会"点一下弹回原状"）')
  assert(radioInputs.some(t => /stagedOnId\s*===\s*f\.id/.test(t)),
    '④d 🔴 流程的勾选态读 `stagedOnId`（`agentCfg.skills.skillIds` 里那一条，本地乐观值）')
  // 「不启用流程」是一个**真的选项**：它把那条 staged id 从列表里摘掉。
  assert(/@change="pickStaged\(''\)"/.test(src),
    "④d 🔴 「不启用流程」那一档调的是 `pickStaged('')`（把 staged 那条从 skill_ids 里摘掉）")
  // 🔴🔴 `pickStaged` 本体：必须**先摘掉旧的那条**（`rest`）。
  //    少了这一步的后果**不是**"存了两条"（后端会 400，那是响的），而是
  //    **用户点一下就被整单打回**：他只做了一个界面上完全合法的动作（单选、name 也对），
  //    却拿到"流程只能启用一条"——而屏幕上看起来根本不可能违反它（最贵的一种报错）。
  // ⚠️ `rest` 同时**保住了方案那批**：写成 `skill_ids: [id]` 会把方案全清掉。
  const psFn = (src.match(/function pickStaged\(id\)\s*\{[\s\S]*?\n\}/) || [''])[0]
  const psLine = (src.match(/function pickStaged[^\n]*/) || [''])[0]
  assert(/skill_ids/.test(psFn),
    `④d 🔴 pickStaged 发的是 skill_ids（实际：${psLine || '(没找到这个函数)'}）`)
  assert(/stagedIds\.includes|stagedSkills\.value\.map/.test(psFn),
    '④d 🔴 pickStaged **先从当前列表里摘掉 staged 那几条**（少了它 ⇒ 点第二条流程时整单 400，'
    + '而用户做的是一个界面上完全合法的动作）')
  assert(/\.\.\.rest/.test(psFn),
    '④d 🔴 pickStaged 把**方案那批（rest）带回去**（写成 `[id]` 会把本空间的方案全清掉）')
  /* 🔴🔄 S3′ 新补的一条（旧版是钉 `pickFlow` 的真值判，发键改名时被漏掉了）：
     `pickStaged` 里⛔ **不许**有真值短路 —— 「不启用」发出去的是**空的那一支**，
     而空值恰恰是假值：`if (!id) return` 会让"关掉流程"这个动作**一个字节都发不出去**
     （服务端只在 `skill_ids` 出现在 body 里时才动它）⇒ 用户点了「不启用流程」、
     刷新又回来了，界面还**忠实地**显示着服务端的旧值 —— 没有任何红灯。
     ⚠️ 与 ④c 那条 `toggleSkill` 的守卫是**同一个守卫**，但坑的朝向相反：
     那边误发 `[]` = 全部关掉（朝"少给"错），这边漏发 = **关不掉**。 */
  assert(!/if\s*\(\s*!id\s*\)\s*return/.test(psFn),
    '④d 🔴 pickStaged 里**不许**有真值短路（`if (!id) return` ⇒ 点「不启用流程」关不掉，'
    + '刷新又回来了，而且没有任何红灯）')
  assert(/:\s*rest\b/.test(psFn),
    '④d 🔴 空 id 那一支发的是 `rest`（关掉流程 = 把它从列表里摘掉，⛔ 不是 `return`）')
}

// ══ ④e 「上传技能」那一档（2026-10-02 · S5′c）══════════════════════════════════
// 🔴🔴 本组钉的是**两批不是一批**：内置方案（正文整段注入 system）与上传技能
//    （只挂 L1 名片，正文要模型自己 `load_skill` 去取）在界面上**共用一套勾选逻辑**，
//    但它们的**配额是服务端分开算的两个数**（`max_ids` / `max_uploaded_ids`）。
//    把它俩合成一个 —— 无论是"共用一批"还是"共用一个上限" —— 症状都是**静默**的：
//    · 共用一批 ⇒ 上传那批落回方案那批里渲染 ⇒ 界面上没有任何一处说得出"它是上传的"，
//      管理员会理所当然地以为模型已经读过它的正文（实际没有）；
//    · 共用一个上限 ⇒ 勾满 3 条内置方案之后，上传那条的框**点了没反应**，
//      而服务端两份配额各自算、本来完全放得下（用户报障会是"界面卡了"）。
// ⚠️ 判据一律用 `source`（来源），⛔ 不是 `drive_mode`：上传那批的 `drive_mode` 也是 `prompt`。
{
  const src = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  /* ⚠️ `fnByName` 只认 `FunctionDeclaration` / 箭头函数的 `VariableDeclarator`，
     而这三个都是 `const X = computed(...)` ⇒ 它取不到，得从 `SFC_SRC` 上摘。
     🔴 摘不到**当场断言**，⛔ 不能让下面那几条"没找到 ⇒ 不检查"静默通过。 */
  /* ⚠️ `ast` 是 ②~④c 那个块的**局部**变量，我这块拿不到 ⇒ 自己编一份（同一份
     `SFC_SRC`，⛔ 不是另读一次文件：两个真相源会漂）。 */
  const ast2 = parser.parse(SFC_SRC, { sourceType: 'module', plugins: ['jsx'] })
  const computedBody = name => {
    const m = new RegExp('const ' + name + ' = computed\\(([\\s\\S]*?)\\)\\n').exec(SFC_SRC)
    return m ? m[1] : ''
  }
  const upB = computedBody('uploadedSkills')
  const pmB = computedBody('promptSkills')
  assert(upB !== '' && pmB !== '',
    '④e 取到 uploadedSkills / promptSkills 两个 computed 的函数体（装置锚点失效）')
  assert(/source\s*===\s*'uploaded'/.test(upB),
    `④e 🔴 uploadedSkills 按 \`source === 'uploaded'\` 取（实际：${upB}）`)
  // 🔴 **反面**：内置那批必须**排掉**上传的。少了这一句 ⇒ 同一条行渲染两次
  //    （一次带「上传」角标、一次不带），而**两次读的是同一个 id、同一份乐观值**
  //    ⇒ 点哪一边另一边跟着动，看起来像"界面抽了"，没有任何红灯。
  assert(/source\s*!==\s*'uploaded'/.test(pmB),
    `④e 🔴 promptSkills **排掉**上传那批（少了它同一条会渲染两次）（实际：${pmB}）`)
  // ⛔ 不许按 `drive_mode` 归批：上传那批的 `drive_mode` 恒为 `prompt`（同内置方案）。
  assert(!/drive_mode\s*===\s*'uploaded'/.test(upB + pmB),
    '④e 🔴 归批判据是 `source`，⛔ 不是 `drive_mode`（上传那批也是 prompt）')

  const aucB = computedBody('atUploadedCap')
  assert(aucB !== '', '④e 取到 atUploadedCap 的函数体（装置锚点失效）')
  assert(/uploadedSkills\.value\.some/.test(aucB),
    `④e 🔴 atUploadedCap 数的**只有上传那批**（实际：${aucB}）`)
  assert(/maxUploadedIds/.test(aucB),
    `④e 🔴🔴 atUploadedCap 读的是 \`maxUploadedIds\`（上传那批自己的配额）（实际：${aucB}）`)
  // 🔴 **反面**：混用内置那个上限 ⇒ 两个 3 静默变成一个 3（往"少给"错，
  //    而且用户看到的是"点了没反应"，查不出是配额串了）。
  assert(!/maxIds\b/.test(aucB),
    '④e 🔴 atUploadedCap ⛔ **不读** `maxIds`（那是内置方案的上限，混用 ⇒ 两批抢一个名额）')

  const cf = fnByName(ast2, 'capFor')
  assert(!!cf, '④e 有 capFor 分派函数')
  if (cf) {
    const b = srcOf(cf)
    assert(/atUploadedCap/.test(b) && /atCap\b/.test(b),
      `④e 🔴 capFor 按来源**分派**到两个上限（实际：${b}）`)
  }
  const tg = fnByName(ast2, 'toggleSkill')
  if (tg) {
    assert(/capFor\(/.test(srcOf(tg)),
      '④e 🔴 toggleSkill 的额度守卫走 `capFor(id)`（⛔ 直接用 `atCap` ⇒ 上传那条永远点不动）')
  }
  // 模板：上传那一段必须**真的画出来**（`v-if` + 自己的容器 + 每行一个来源角标）。
  assert(/class="cfg-skillsec"/.test(src) && /v-if="uploadedSkills\.length"/.test(src),
    '④e 🔴 模板里有独立的 `.cfg-skillsec` 段落（`v-if="uploadedSkills.length"`）')
  assert((src.match(/class="cfg-src"/g) || []).length >= 1,
    '④e 🔴 上传那几条的行里有来源角标 `cfg-src`（没有它管理员看不出正文要模型自己去取）')
  // 上传那几行的禁用/置灰量的是**它自己的**上限，⛔ 不是内置那个。
  const upRows = src.match(/<label[^>]*v-for="s in uploadedSkills"[\s\S]*?<\/label>/g) || []
  assert(upRows.length === 1, `④e 取到上传那一段的行（实际 ${upRows.length} 条）`)
  assert(!upRows.some(t => /\batCap\b/.test(t)),
    '④e 🔴 上传那几行⛔ **不碰** `atCap`（用了它 = 两批抢同一个名额，点了没反应）')
  assert(upRows.every(t => /atUploadedCap|capFor\(s\.id\)/.test(t)),
    '④e 🔴 上传那几行量的是上传自己的配额（`atUploadedCap` / `capFor`）')
}

// ══ ④f 那排虚线：只在**上面真有东西**时才画 ═══════════════════════════════════
/* 🔴 缘起（2026-10-05，用户报障）：「技能上面咋还有一排虚线」。
   `.cfg-skillsec` 的 `border-top` 全部意义是"这一批与**上面那批**不是一回事"，
   而上面那两段（方案 / 流程）**出厂是空的**（`SCENARIOS = {}` / 无流程注册表）。
   ⚠️ 而这时**连 `.cfg-none` 那句也不渲染**（判据是 `skills.items.length`，而 `items`
   里含上传技能、非空）⇒ 虚线上头是**完全空白** —— 一个分隔符隔开了空气。
   ⇒ 模板按 `promptSkills.length || stagedSkills.length` 挂 `.split`。
   ⛔ 两个方向都是坏形状：恒画（回到今天这个 bug）、整个删掉（平台哪天再发一条内置方案，
   它就是那两批之间唯一的视觉分界）。两支各有一条变异 —— ④f 这一族横跨 `.vue` 与 `.css`。 */
{
  const src = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  const secTags = src.match(/<div[^>]*class="cfg-skillsec"[\s\S]{0,200}?>/g) || []
  // ⚠️ 先守住"取到了" —— 取不到时下面那条会**恒红**，而拿抛异常去守是本文件第 24 条陷阱
  //    （装置崩掉 ⇒ 一条 ✗ 都不打印 ⇒ 变异机读成"没红"）。
  assert(secTags.length === 1,
    `④f 取到 \`.cfg-skillsec\` 那个开标签（实际 ${secTags.length} 个）`)
  const secTag = secTags[0] || ''
  assert(/promptSkills\.length/.test(secTag) && /stagedSkills\.length/.test(secTag),
    '④f 🔴 那排虚线是**有条件**画的（开标签里要同时找得到 `promptSkills.length` 与 '
    + '`stagedSkills.length`）—— 恒画就是"隔开了空气"，而屏上只多一排线、别处全绿')
  // CSS 那半：把线搬回基类同样会复原那个 bug，且**模板一个字都不用改** ⇒ 得单独守。
  const cssSrc = fs.readFileSync(path.join(ROOT, '../src/octoever/static/css/agent.css'), 'utf8')
  const baseRule = (cssSrc.match(/\.cfg-skillsec\{[^}]*\}/) || [''])[0]
  assert(/\.cfg-skillsec\.split\{[^}]*border-top/.test(cssSrc),
    '④f 🔴 `agent.css` 里画那排虚线的是 `.cfg-skillsec.split`（⛔ 别搬回基类）')
  assert(baseRule !== '' && !/border-top/.test(baseRule),
    `④f 🔴 基类 \`.cfg-skillsec\` 自己不画那排线（实际：${baseRule || '(没取到)'}）`)
}

// ══ ⑤ store：三个新名字必须真的**被 return 出去** + 两处对象字面量带 disabledSkills ══
// pinia 的 setup store 是"不 return = 不存在"——`ref` 建了、组件里也能读，
// 但读到的永远是 `undefined`，而**不报错**。
{
  const src = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
  const ast = parser.parse(src, { sourceType: 'module' })
  const returned = []
  walkJs(ast, n => {
    if (n.type === 'ReturnStatement' && n.argument && n.argument.type === 'ObjectExpression') {
      returned.push(...n.argument.properties
        .filter(p => p.type === 'ObjectProperty').map(p => p.key.name))
    }
  })
  assert(returned.includes('extCatalog'),
    '⑤ 🔴 store 把 extCatalog 返回出去了（没返回 = 组件里恒 undefined 且不报错）')
  assert(returned.includes('extCatalogLoaded'), '⑤ store 把 extCatalogLoaded 返回出去了')

  // `agentCfg` 的**初值**对象字面量（`ref({...})`）
  const init = /const agentCfg = ref\(\{([\s\S]*?)\}\)/.exec(src)
  assert(!!init, '⑤ 取到 agentCfg 的初值对象字面量')
  if (init) {
    assert(/disabledSkills\s*:/.test(init[1]),
      `⑤ 🔴 agentCfg 初值里有 disabledSkills（漏了 ⇒ 回滚时 new Set(undefined) 当场抛）`)
    // 🆕 批 6（S3′ 后并成一块）：初值必须是**空目录对象**，⛔ 不是 `null` ——
    // 面板那一组的门是 `agentCfg.loaded`，`null` 会让"还没读到"与
    // "平台一条技能都没有"画成同一个空组。
    assert(/skills\s*:\s*\{/.test(init[1]),
      `⑤ 🔴 agentCfg 初值里有 skills（而且是**对象**不是 null/undefined）`)
    // 🆕 S5′c：初值里也得有**上传那批的配额**（缺了 ⇒ 读到配置之前它是 undefined，
    // `atUploadedCap` 那句 `>= undefined` 恒 false ⇒ 上传那批**永远勾得动**、
    // 到了服务端才 400 —— 比"点了没反应"更糟：用户以为已经勾上了）。
    assert(/maxUploadedIds\s*:/.test(init[1]),
      '⑤ 🔴 agentCfg 初值里有 maxUploadedIds（缺了 ⇒ 读到配置前上传那批不受额度约束）')
  }
  // `loadAgentConfig` 里那次**整体替换**
  const body = fnByName(ast, 'loadAgentConfig')
  assert(!!body, '⑤ 取到 loadAgentConfig 函数体')
  if (body) {
    const b = src.slice(body.start, body.end)
    assert(/disabledSkills\s*:\s*d\.disabled_skills/.test(b),
      `⑤ 🔴 loadAgentConfig 里 disabledSkills 取自 d.disabled_skills（回滚的唯一来源）`)
    // 🆕 批 6：同款 —— 整体替换漏了这个键，保存失败回滚会把目录写回上一份。
    // 🔴 必须**取自 `d.scenarios`**（服务端真值），⛔ 不是原地保留现值：
    // 那样"回滚"就变成了"什么都不做"，界面会继续显示一个服务端并不存在的配置。
    assert(/skills\s*:\s*\(?\s*d\.skills/.test(b),
      `⑤ 🔴 loadAgentConfig 里 skills 取自 d.skills（回滚的唯一来源）`)
    /* 🔴🔴 **顶层键必须逐个翻译成驼峰** —— 2026-10-02 就是这么炸的：
       上一版写的是 `scenarios: d.scenarios`（整块透传），而后端给的是蛇形
       （`scenario_ids` / `unknown_ids` / `max_ids`），组件读的却是驼峰 ⇒
       `scenOnCount` 里 `.scenarioIds.length` 撞 undefined 抛出去 ⇒
       **整个 `AgentConfigPanel` 渲染失败 ⇒ 左栏整块空白**。
       而当时 build、12 份结构检查、463 条变异**一条都没红**（它们都不执行渲染）。
       ⇒ 这条断言的价值全在"透传也能过前一条"：`/skills\s*:\s*\(?\s*d\.skills/`
       对**透传**与**正确翻译**是**同一个结果**，光有它挡不住这个 bug。
       ⚠️ 与 `extCatalog` 那条"逐字透传、外层不翻译"**刻意不同**（见 `stores/app.js` 那段）。
       🔄 S3′：两个键并成一个 `skills`，**这条判据一个字都不用改形状**（并表不改这条风险）。 */
    const MAP = ['skillIds: d.skills.skill_ids',
                 'unknownIds: d.skills.unknown_ids']
    /* 🆕 S5′c：**上传那批自己的配额**也必须翻译过来。
       🔴 少了它 ⇒ 组件里 `maxUploadedIds` 恒为初值（= 服务端那个数 ⇒ **看起来全对**），
       服务端一改这个数，界面**照样按旧值拦** —— 用户点了没反应，而没有任何红灯。
       ⚠️ 两个数今天都是 **5**（2026-10-05 抬过），⛔ 但别因此把这条断言写成"初值 == 5"：
       判据只准判"它读的是 `max_uploaded_ids` 这个**服务端键**"，写死数值就成了一条
       每次调上限都要跟着改、且改不改都不影响正误的摆设。
       ⚠️ 判据必须认得出它是**另一个服务端键**（`max_uploaded_ids`），
       ⛔ 不能只断"有个 maxUploadedIds"：写成 `maxUploadedIds: d.skills.max_ids`
       （两批共用一个数）正是这一格要挡的那个错。 */
    /* 🔴🔴 判据必须是**声明它的那一行** —— 2026-10-02 实测踩过：
       写成 `/maxUploadedIds\s*:\s*[^,]*max_uploaded_ids/` 时，`[^,]*` **能跨行**
       （`maxUploadedIds:` 与那个回落值之间没有逗号）⇒ 它一路吃到**下一行**的
       `? d.skills.max_uploaded_ids : …` 上 ⇒ 把主读改成 `max_ids` 的变异**照样绿**
       （第 25 条陷阱：断言匹配到了同一个切片里的**邻居**）。
       ⇒ 只认那一行。⚠️ 顺手跳过注释行：上面那段解释性注释里就写着 `max_ids`。 */
    const muLine = b.split('\n').find(l => /maxUploadedIds\s*:/.test(l) && !/^\s*\/\//.test(l)) || ''
    assert(/max_uploaded_ids/.test(muLine),
      `⑤ 🔴🔴 \`maxUploadedIds\` 取自服务端的 \`d.skills.max_uploaded_ids\``
      + `（⛔ 不是 \`max_ids\` —— 那是内置方案的上限，两批共用一个数 ⇒ 上传那条点了没反应）`
      + `（实得：${muLine.trim() || '(没找到这一行)'}）`)
    const missingMap = MAP.filter(x => !b.includes(x))
    assert(missingMap.length === 0 && /maxIds\s*:/.test(b) && /items\s*:\s*d\.skills\.items/.test(b),
      `⑤ 🔴 🔴 skills 的顶层键在 loadAgentConfig 里**逐个翻译成驼峰**`
      + `（整块透传 ⇒ 组件读到的全是 undefined ⇒ 左栏整块空白，而其它检查全绿）`
      + `（缺：${missingMap.join(' / ') || '无'}）`)
  }
  // `saveAgentConfig`：那一行必须**在 `!== undefined` 分支内**
  const sv = fnByName(ast, 'saveAgentConfig')
  assert(!!sv, '⑤ 取到 saveAgentConfig 函数体')
  if (sv) {
    let guarded = null, bare = null
    walkJs(sv, n => {
      if (n.type !== 'IfStatement') return
      const t = src.slice(n.start, n.end)
      if (!/disabled_skills/.test(t)) return
      if (/!==\s*undefined/.test(src.slice(n.test.start, n.test.end))) guarded = n
      else bare = n
    })
    assert(!!guarded,
      '⑤ 🔴 🔴 disabled_skills 的写入在 `!== undefined` 守卫内（丢了这个守卫 = 无条件发键 = 静默恢复全部）')
    assert(!bare, '⑤ 🔴 没有"无条件写 disabled_skills"的裸赋值')
    const svTxt = src.slice(sv.start, sv.end)
    assert(/\{\s*\.\.\.\(_pending \|\| \{\}\)\s*,\s*\.\.\.patch\s*\}/.test(svTxt),
      '⑤ 🔴 `_pending` 仍是**累积合并**（改成 `= patch` 会让先点的那个键静默丢失）')

    /* 🆕 批 6 / 🔄 S3′「技能」（方案 + 流程并成一条线）。
       🔴 与 `disabled_skills` 那条**同款但更狠**：那一条误发 `[]` = 全部**恢复**
       （至少是往"多给"的方向错）；这一条误发 `[]` = 全部**关掉**，而且是用户自己
       刚勾的那一个之外的**所有**技能 —— 方向朝"少给"，且**静默**（200、灯绿）。
       ⇒ 守卫与负断言都得在。

       🔴🔴 S3′ 之后这条守卫**同时**管两件事，而两件事的坑**朝向相反**：
       发 `[]` = 关掉全部（方案那半边）；但**漏发**空串 = **关不掉流程**
       （服务端只在 `skill_ids` 出现在 body 里时才动它）⇒ 用户点「不启用流程」、
       刷新又回来了。⇒ `if (patch.skill_ids !== undefined)` 这一行必须**同时**
       允许 `[]` 与「空表 + 那条流程被摘掉」两种形状通过 —— 判据只认那一个守卫，
       ⛔ 别在别处补第二个真值判（那会把空表挡在门外，等于关不掉）。 */
    let skGuarded = null, skBare = null
    walkJs(sv, n => {
      if (n.type !== 'IfStatement') return
      const t = src.slice(n.start, n.end)
      if (!/skill_ids/.test(t)) return
      if (/!==\s*undefined/.test(src.slice(n.test.start, n.test.end))) skGuarded = n
      else skBare = n
    })
    assert(!!skGuarded,
      '⑤ 🔴 🔴 skill_ids 的写入在 `!== undefined` 守卫内（丢了 = 无条件发键 = '
      + '静默关掉全部方案；而写成真值判 ⇒ 空表发不出去 ⇒ 关不掉流程）')
    assert(!skBare, '⑤ 🔴 没有"无条件写 skill_ids"的裸赋值')
    const skTxt = skGuarded ? src.slice(skGuarded.start, skGuarded.end) : ''
    // 🔴 乐观写必须**只动 skillIds 这一个子键**（`{...旧, skillIds: 新}`）：
    //    写成 `= patch.skill_ids`（整个目录替换成裸数组）⇒ 组件读 `.items` 撞
    //    undefined ⇒ 渲染失败 ⇒ 左栏空白，而 build 与其它检查全绿。
    assert(/\.\.\.\s*\(?\s*agentCfg\.value\.skills/.test(skTxt) && /skillIds\s*:/.test(skTxt),
      '⑤ 🔴 乐观写是"展开旧目录 + 只换 skillIds"（整体替换成裸数组 ⇒ 左栏空白）')
  }
  // bootstrap 里的兜底播种必须**同时**受 `!loaded` 与目录非空的守卫
  const bs = /if \(!agentCfg\.value\.loaded && extCatalog\.value\)/.test(src)
  assert(bs, '⑤ 🔴 bootstrap 的播种守卫 = `!loaded && extCatalog.value`（目录为空时播种 = 抹掉停用态）')
  // `|| null` 而不是 `|| []`
  assert(/d\.configurable_external \?\? null/.test(src),
    '⑤ 🔴 目录取的是 `?? null`（写成 `|| []` 会把"看不到"与"平台没有"合并）')

  /* ══ 🆕 批 9：分组 6 的**第三个**旋钮（输入上限 `context_input_max`）══
     🔴 三条不变式，每条的失效形态都是**静默**的（build 绿、其余断言绿、界面上看着正常）：
       ① 它**单独提交**（⛔ 不并进 `commitBudget` 那一对）—— 并进去的话，"只拖了上限"
          会把两个预算一起从"跟随平台默认"变成"本空间自己的值"，而用户根本没碰过它们；
       ② 提交前必须判**"数字没变"** —— 服务端把"带了这个键"读作**表态**
          （`None` = 不动它）⇒ 误触一下（点一下滑块再松手）就**永久脱离平台默认**，
          而屏幕上那个数字一个字都没变；
       ③ 面板绑的是**草稿**、提交挂在 `@change`（松手）上 —— 绑真值 + `v-model` 会在
          拖动过程中每格发一次 PUT（每次都要写一遍租户配置）。
     ⚠️ 判据一律只看**这一个函数体 / 这一个元素**，⛔ 不扫全文：本文件上面记过那条教训 ——
     整文件扫会被自己的注释打红，而注释恰恰是下一手最需要看到的东西。 */
  /* ⚠️ 抠这个函数体**必须从 `SFC_SRC`（= 那份 .vue 的 `<script>`）**，⛔ 不是本块的
     `src`（那是 `stores/app.js`）：`ast` 也属于 app.js ⇒ 用 `fnByName(ast, …)` 找一个
     组件里的函数**恒返回 null**，于是下面那两条**恒红**（看着像"实现错了"，
     其实是装置找错了文件）。同 ④e 那块自己编 `ast2` 的理由。 */
  const past = parser.parse(SFC_SRC, { sourceType: 'module', plugins: ['jsx'] })
  const imFn = fnByName(past, 'commitInputMax')
  assert(!!imFn, '⑤b 取到 commitInputMax 函数体（取不到 ⇒ 下面两条恒红，而变异机读成"没红"）')
  if (imFn) {
    const imTxt = SFC_SRC.slice(imFn.start, imFn.end)
    assert(/context_input_max/.test(imTxt) && !/max_iters|total_timeout_s/.test(imTxt),
      '⑤b 🔴 `commitInputMax` **只发 `context_input_max`**'
      + '（并进那一对 ⇒ 只拖上限也会把两个预算一起冻结，而用户没碰过它们）')
    assert(/===\s*app\.agentCfg\.contextInputMax/.test(imTxt),
      '⑤b 🔴 数字没变就**一个字节都不发**（丢了它 ⇒ 误触一下 = 永久脱离平台默认，'
      + '而屏幕上什么都没变）')
  }
  /* ⚠️ 这里从 `SFC_SRC` 里**只取那一个 `<input>` 元素**（同上：注释里写着
     `:value="inputMaxDraft"` 之类的话也不能被算进去）。取不到 ⇒ 当场断言，⛔ 不许静默跳过。 */
  /* ⚠️ 模板那一行得自己读那份 `.vue`：`SFC_SRC` 只是**脚本块**（`jsAst(descriptor, 'acp')`
     取的是 `descriptor.script.content`）⇒ 拿它找 `<input>` 恒找不到（同 ④/④e 那两块的读法）。 */
  const vueSrc = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  const imInput = (vueSrc.match(/<input[^>]*@change="commitInputMax"[^>]*>/) || [''])[0]
  assert(imInput !== '', '⑤b 取到输入上限那个 `<input>`（装置锚点失效）')
  assert(/type="range"/.test(imInput) && /:value="inputMaxDraft"/.test(imInput)
    && /@input="onInputMaxInput"/.test(imInput) && !/v-model/.test(imInput),
    '⑤b 🔴 输入上限的滑块绑**草稿**并只在松手时提交'
    + `（⛔ 不是 \`v-model\`：拖一格发一次 PUT）` + `（实得：${imInput.trim() || '(没找到)'}）`)
  /* store 侧：乐观写必须在 `!== undefined` 守卫内。
     🔴 少了它的症状**不是"发错键"**：别的任何一次保存（比如去勾一个工具）都会把
     `contextInputMax` 一起写成 `undefined` ⇒ 滑块 `:value` 变空、那一行数字**消失**，
     而这次保存本身完全成功（灯是绿的）。 */
  let imGuarded = false
  walkJs(sv, n => {
    if (n.type !== 'IfStatement') return
    const t = src.slice(n.start, n.end)
    if (!/context_input_max/.test(t)) return
    if (/!==\s*undefined/.test(src.slice(n.test.start, n.test.end))) imGuarded = true
  })
  assert(imGuarded,
    '⑤b 🔴 `context_input_max` 的乐观写也在 `!== undefined` 守卫内'
    + '（丢了它 ⇒ 任何一次别的保存都会把这个数写成 undefined，那一行数字直接消失）')
}

// ══ ⑤c 冷启动兜底：外部能力包挂「远端清单未就绪」时的**有界**重读 ═══════════════════
// 真身 `stores/app.js::scheduleExtRewarm`（2026-10-05）。后端发现缓存是**进程内存**
// （重启即空），而左栏读的就是它 ⇒ 冷缓存的第一次读给每个包挂 `orphan_unknown`
// （界面「远端清单未就绪（要平台管理员在「外部工具」屏点一次检测）」），几秒后**自己就好**。
// 🔄 后端那半（`main.py` → `mcp_ext/loader.py::prewarm`）2026-10-05 也补上了 ——
// 两条**互补**：后端把窗口挪到"还没人看"，这条治"**撞上了也不留在屏上**"。
// 下面每条断言各自的失效形态都写在理由里（§ 假绿陷阱：判据要能被人**改坏**才算装置）。
{
  const src = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
  const ast = parser.parse(src, { sourceType: 'module' })

  const triesM = /const EXT_REWARM_TRIES\s*=\s*(\d+)/.exec(src)
  const delayM = /const EXT_REWARM_DELAY_MS\s*=\s*(\d+)/.exec(src)
  assert(!!triesM && Number(triesM[1]) >= 1,
    '⑤c 🔴 有 `EXT_REWARM_TRIES` 且 ≥1 —— 没有上限就是**死循环**：`orphan_unknown` 是'
    + '**两义**的（冷、几秒自愈 / 这个服务**每次发现都失败**），后者上无限重读 = 打服务端')
  assert(!!delayM && Number(delayM[1]) >= 3000,
    '⑤c 🔴 `EXT_REWARM_DELAY_MS` ≥ 3000 —— 后端那轮后台发现实测 ~4s 才落地'
    + '（见 `loadTools` docstring），⛔ 更短等于重读**必定又落在它之前**，白打')

  const fn = fnByName(ast, 'scheduleExtRewarm')
  assert(!!fn, '⑤c 取到 `scheduleExtRewarm` 函数体')
  if (fn) {
    const b = src.slice(fn.start, fn.end)
    assert(/extRewarmTimer\s*!==\s*null\s*\|\|\s*extRewarmTries\s*>=\s*EXT_REWARM_TRIES/.test(b),
      '⑤c 🔴 守卫是**两句话的合取**：`extRewarmTimer !== null`（去重）**且**'
      + '`extRewarmTries >= EXT_REWARM_TRIES`（限次）—— 少了前半 ⇒ 同一次冷启动'
      + '被 bootstrap 与 ToolsView.onMounted 各排一次、打两发；少了后半 ⇒ 死循环')
    assert(/extRewarmTries\s*\+=\s*1/.test(b),
      '⑤c 🔴 计数在**排程那一刻**加，⛔ 不在回调里加 —— 放回调里的话，两次并发载入'
      + '会各排各的（去重只看"有没有排队中的"，挡不住这一对）')
    assert(/extRewarmTimer\s*=\s*null/.test(b) && /loadTools\(\)/.test(b),
      '⑤c 🔴 回调里既**复位句柄**又**真的重读** —— 少了 `loadTools()` 就是"排了程、'
      + '什么都不做"：定时器烧完、计数也加了，屏上却一个字都不变')
  }

  assert(!/setInterval\s*\(/.test(src),
    '⑤c 🔴 全文件**没有** `setInterval` —— 轮询就是那个死循环换了个名字')

  const lt = fnByName(ast, 'loadTools')
  assert(!!lt, '⑤c 取到 `loadTools` 函数体')
  if (lt) {
    const b = src.slice(lt.start, lt.end)
    assert(/scheduleExtRewarm\(\)/.test(b),
      '⑤c 🔴 `loadTools` 里**真的接了** `scheduleExtRewarm()` —— 该族的老毛病是'
      + '"判据写了、装置没接上"：函数建好了却没人调，检查全绿、屏上照旧')
    assert(/includes\(\s*['"]orphan_unknown['"]\s*\)/.test(b),
      '⑤c 🔴 判据只认 `orphan_unknown` —— `orphan` / `tools_partial_orphan` 要 '
      + '`remote_ready` 为真才发得出来（`_per_tool_blockers`），**冷缓存下一条都不会有**'
      + '⇒ 拿它们当冷标记会把"真孤儿"误判成"在冷启动"，于是一直重读一个永远好不了的服务')
    // 🔴 归零必须在 **else** 支路（"整表干净"那一半）。
    // 挪进 if 支路 ⇒ 冷的时候也归零 ⇒ 限次失效 = 死循环（且**屏上什么都看不出来**）。
    let zeroOk = false
    walkJs(lt, n => {
      if (n.type !== 'IfStatement') return
      if (!/scheduleExtRewarm\(\)/.test(src.slice(n.start, n.end))) return
      const cons = n.consequent ? src.slice(n.consequent.start, n.consequent.end) : ''
      const alt = n.alternate ? src.slice(n.alternate.start, n.alternate.end) : ''
      if (/extRewarmTries\s*=\s*0/.test(alt) && !/extRewarmTries\s*=\s*0/.test(cons)) zeroOk = true
    })
    assert(zeroOk,
      '⑤c 🔴 `extRewarmTries = 0` 落在**排程那句的 else 支路**里（= 只在整表干净时归零）'
      + ' —— 条件是"还有 orphan_unknown"，否支才是"干净了"')
  }
}

// ══ ⑥ 构建产物：新字段真的进了包 + index.html 指的 hash 真的在 ═══════════════
{
  const dist = path.join(REPO, 'src/octoever/static/agent-dist')
  const html = fs.readFileSync(path.join(dist, 'index.html'), 'utf8')
  const m = html.match(/js\/(index\.[A-Za-z0-9_-]+\.js)/)
  assert(!!m, '⑥ index.html 指向一个带内容哈希的 js')
  if (m) {
    const p = path.join(dist, 'js', m[1])
    // 🔴 先判存在再读：直接读不存在的文件会**抛栈**，于是"红了"但一条 ❌ 都没有。
    assert(fs.existsSync(p), `⑥ index.html 指的 ${m[1]} 真的存在（hash 与产物一致）`)
    /* 🔄 🆕 2026-11-07：八屏改成 `defineAsyncComponent`（`App.vue`）之后，源码不再
       全躺在入口块里 —— 只读 index.html 指的那一个文件，`⑥` 会把这些屏幕的字面量
       判成"没进产物"（**假红**）；反过来，哪天某个字面量从入口块搬进按需块，
       负断言（`!js.includes(...)`）还会**静默放行**（假绿）。
       ⇒ 指纹改成扫**整个 `js/` 目录**：入口块 + 全部按需块，拼起来再判。
       ⚠️ "index.html 指的 hash 真的存在"那一条**不动** —— 它守的是另一件事。 */
    const _allJsDir = path.join(dist, 'js')
    const js = fs.readdirSync(_allJsDir).filter(n => n.endsWith('.js'))
      .map(n => fs.readFileSync(path.join(_allJsDir, n), 'utf8')).join('\n')
    for (const s of ['configurable_external', 'disabled_skills',
                     'space_disabled', 'pack_gone', 'pack_gone_unknown',
                     // 🆕 批 6 / 🔄 S3′「技能」：`skill_ids` = 实发键名（写面），
                     // `skills` = 读面的键（⛔ 只有实发键能证明"真的进了产物"
                     // 没被 tree-shake 掉，所以两个都钉）。
                     // 🔄 S3′ 撤掉的是 `scenario_ids` / `flow_id` 两个实发键 ——
                     // 它们**一个字都不该再出现在产物里**（负断言在下面）。
                     'skill_ids', 'skills',
                     // 🆕 批 9：输入上限的**实发键**（分组 6 的第三个旋钮）。
                     // ⚠️ 钉它是因为"结构断言绿 + 产物里没有"是可能的：面板改了、
                     // 构建用的却是旧产物 —— 那时界面上根本没有这个滑块。
                     'context_input_max',
                     // 🆕 批 8b / 🔄 S3′：`agent-skills-flow` = 流程那半边的单选分组名
                     //（⛔ 别只钉 `skills` —— 那是读面的键）。
                     'agent-skills-flow',
                     '外部能力包', '方案']) {
      assert(js.includes(s), `⑥ 产物里含 ${s}`)
    }
    /* 🔴🔄 S3′ 的**负断言**：两个旧实发键一个字都不该再出现在产物里。
       ⛔ 只加正断言挡不住"改了一半"—— 旧键的写入若还在，服务端会**静默忽略**
       它（`skill_ids` 才是那条线），表现是"点了没反应、也没有红灯"。
       ⚠️ 判据是**带下划线的完整串**，⛔ 不是 `scenario`/`flow` 这类词根
       （注释与文案里还有它们，词根级的判据会误红）。 */
    for (const s of ['scenario_ids', 'flow_id']) {
      assert(!js.includes(s), `⑥ 🔴 产物里**没有**旧实发键 ${s}（改了一半 ⇒ 静默失效）`)
    }
    /* dist 里**不该有没人引用的** js 产物（内容哈希换名 ⇒ 旧的那份必须已被清掉）。
       🔄 2026-10-25：原来判的是 `files.length === 1`。Excel 网格预览那批加了**懒分块**
       （`lib/sheet.js` 在 `preview()` 里动态 import ⇒ `js/sheet.<hash>.js` 是**第二条**
       合法产物，不是残留）⇒ 数量判据会把它当成旧文件。改成"**引用图**判据"：
       每一个 `.js` 都必须被 `index.html` 或**另一份产物**提到（入口 `import("./sheet.…")`
       就是后一种）。残留那份谁也引不到 ⇒ 照样红，而"到底几个文件"不再是判据。
       ⚠️ 别为了让它绿去放宽成"≥1"：那就连残留一起放过了。 */
    const jsDir = path.join(dist, 'js')
    const files = fs.existsSync(jsDir) ? fs.readdirSync(jsDir) : []
    const srcs = files.map(f => ({
      f,
      text: (() => { try { return fs.readFileSync(path.join(jsDir, f), 'utf8') } catch (e) { return '' } })(),
    }))
    const orphan = files.filter(f => !html.includes(f)
      && !srcs.some(s => s.f !== f && s.text.includes(f)))
    assert(orphan.length === 0,
      `⑥ dist/js 里没有**没人引用**的产物（旧的哈希文件必须已被清掉；实得 ${files.length} 份，`
      + `其中孤儿 ${JSON.stringify(orphan)}）`)
  }
}

// ══ ⑦ 题头那枚药丸：从恒写「本空间」改成**这个空间叫什么** ════════════════════
/* 🆕 2026-10-05（用户问「右侧的『本空间』是啥意思，有特殊意义吗」，看了解释后选「显示真实
   空间名」）。改之前它是**恒写死的三个字** ⇒ 一栏配置摆在那儿，却不告诉你它属于**哪个**空间。
   🔴 四条各守一挡，因为它们的失效形态**都是"看着正常"**：
     ⑦a store 真去读了 `/auth/me` 的 `tenant_info`（没读 ⇒ 名字恒空 ⇒ 悄悄回落到 id）；
     ⑦b 名字是**按 id 找**出来的（取 `tenant_info[0]` ⇒ 多空间用户看到**别的空间的名字**
        —— 一个真实存在的名字，比空白更像对的）；
     ⑦c 模板渲染的是 `spaceLabel`（直接渲染 `app.tenantName` ⇒ 读不到时药丸变成一块
        **空白灰底**，而 build 与其余检查**全绿**）；
     ⑦d 四挡回退都在（少哪一挡都会让某类用户看到空串或裸 id）。
   ⚠️ 这枚药丸此前在 `checks/` 里是**零判据**的（`wb-cfg-space` 从没被读过）⇒ 这是头一份。
   ⚠️ ⑦c/⑦d 读 `.vue`：名字**刻意在 store 里解析、⛔ 不在组件里**（门户 `static/js/app.js`
      也读同一份 `tenant_info`，两处各解一遍必然漂）。 */
{
  const acp = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  const jsSrc = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
  const ast = parser.parse(jsSrc, { sourceType: 'module' })

  // ⑦a + ⑦b：名字在 store 的 `bootstrap` 里解析
  const boot = fnByName(ast, 'bootstrap')
  // ⚠️ 先守住"取到了" —— 函数被改名时下面两条会**恒红**，而那个红说的却是 `tenant_info`
  //    的事，会把人指向错的地方（④f 那条同款理由）。
  assert(!!boot, '⑦ 取到 store 的 `bootstrap` 函数体')
  const bootBody = boot ? jsSrc.slice(boot.start, boot.end) : ''
  assert(/tenantName\.value\s*=/.test(bootBody) && /tenant_info/.test(bootBody),
    '⑦a 🔴 `bootstrap` 从 `/auth/me` 的 `tenant_info` 里解析出空间名'
    + '（没读 ⇒ 药丸只会显示 id，或回落到那三个字）')
  assert(/Array\.isArray\(d\.tenant_info\)/.test(bootBody)
    && /\.find\(/.test(bootBody) && /\.id\s*===\s*tenantId\.value/.test(bootBody),
    '⑦b 🔴 名字是**按 id 找**的（`tenant_info` 下发的是这个人能进的**每一个**空间，'
    + '取 `[0]` 会让多空间用户看到别的空间的名字）')

  // ⑦c：模板渲染的是 computed，⛔ 不是裸 `app.tenantName`
  const pillTags = acp.match(/<span[^>]*class="wb-cfg-space"[^>]*>[\s\S]*?<\/span>/g) || []
  assert(pillTags.length === 1, `⑦c 取到题头那枚药丸（实际 ${pillTags.length} 个）`)
  const pill = pillTags[0] || ''
  assert(/\{\{\s*spaceLabel\s*\}\}/.test(pill),
    '⑦c 🔴 药丸渲染的是 `spaceLabel`（⛔ 不是裸 `app.tenantName`：读不到时它是空串 ⇒ '
    + '一块空白灰底，而 build 与其余检查全绿）')

  // ⑦d：四挡回退（名字 → `default` ⇒ 「默认空间」→ id → 「本空间」）
  const lbl = (/const spaceLabel\s*=\s*computed\([\s\S]{0,300}?\n\s*\n/.exec(acp) || [''])[0]
  assert(/'默认空间'/.test(lbl) && /'本空间'/.test(lbl) && /app\.tenantId/.test(lbl),
    '⑦d 🔴 `spaceLabel` 的四挡回退都在（名字 → `default` ⇒ 「默认空间」→ id → 「本空间」）')
}

/* ══ ⑧ 🆕 2026-10-06 批 5：分组 4 里的「清空我的记忆」（设计稿 §8.1 方案 B）══════
   ⚠️ 这一整块此前在 `checks/` 里**零判据**（那颗键、那个 store 动作从没被读过）。
   🔴 它守的**不是**"按钮长得对"，是两条**静默**的：
     · 漏导出 `clearMemories` ⇒ 组件里是 `undefined` ⇒ **点击静默无反应**，
       而 build 与其余全部检查**全绿**（同 `conversationlist` 那条 Ⓢ6）；
     · 武装态没早返回 ⇒ **一下就把全部记忆删光**。 */
{
  const acp = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  const jsSrc = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')

  const block = (/<div class="cfg-mem-clear">[\s\S]*?<\/div>/.exec(acp) || [''])[0]
  assert(!!block, '⑧a 取到「清空我的记忆」那一块（`.cfg-mem-clear`）—— '
    + '取不到时下面几条会**恒红**，而那个红说的却是"没有按钮"（同 ⑦ 的阳性对照）')
  assert(/class="cfg-btn cfg-btn-danger"[^>]*:class="\{ armed: memArmed \}"/.test(block),
    '⑧b 🔴 那颗键绑了 `cfg-btn-danger` 与武装态类 —— 少了武装态，第一下就等于真删')
  assert(/@click="onClearMemories"/.test(block),
    '⑧b2 🔴 那颗键点的是 `onClearMemories`（改名/挪走 ⇒ 点了没反应）')

  const fn = (/async function onClearMemories\(\)[\s\S]*?\n\}/.exec(acp) || [''])[0]
  assert(/if\s*\(!memArmed\.value\)\s*\{[\s\S]{0,240}?return/.test(fn),
    '⑧c 🔴🔴 武装态：**第一下什么都不删**（`if (!memArmed.value)` 里先 `return`）—— '
    + '少了这道早返回，点一下就把这个人的全部长期记忆删光，而界面看着"就删完了"')
  assert(/app\.clearMemories\(\)/.test(fn),
    '⑧d 🔴 删的走 store 的 `clearMemories()`（⛔ 不在组件里自己拼 `fetch`/`api`：'
    + '那就多了一份要各自维护的 URL 与身份口径）')
  assert(/已清空 \$\{n\}/.test(fn),
    '⑧e 🔴 提示报的是**真删掉的条数**（`已清空 ${n} 条`）—— 一条都没有时也说「已清空」'
    + '是句**没有信息量的假话**，用户会以为"原来有、刚被我删了"')
  assert(/30 天/.test(block),
    '⑧f 🔴🔴 那块里必须有一句说**记忆不跟 30 天记录一起清理** —— '
    + '这个按钮存在的**唯一理由**就是那条知情差（设计稿 §8.1 第 1 条：轮次有 30 天 TTL、'
    + '记忆不进 TTL、用户看不见）。少了它，这颗键就只是"一个删除按钮"，'
    + '而 §8.1 已经说过"用它不需要前端"')

  const ret = (/return \{[^}]*\}/.exec(jsSrc.slice(jsSrc.lastIndexOf('  return {'))) || [''])[0]
  assert(/\bclearMemories,/.test(ret),
    '⑧g 🔴 `clearMemories` 在 store 的 `return { … }` 导出块里 —— 漏一个 ⇒ '
    + '组件里是 `undefined` ⇒ **点击静默无反应**，而 build 与其余检查全绿')
}

/* 🔴🔴 收尾这**一次**写必须走 `process.stdout.write(..., cb)`，⛔ 不能 `console.log` + `process.exit()`：
   本文件的输出约 9 KB，而 `mutate.js` 用的是 `spawnSync`（子进程 stdout = **管道**）——
   管道下 Node 的输出是**异步**的，`process.exit()` 会在它写完之前掐掉进程
   ⇒ 变异机收到一段**截断的 stdout**：`✅` 打了一半、`❌` 一个字都没有
   ⇒ 按第 24 条陷阱判成「检查自己崩了」⇒ **本文件全部变异静默失效**（看着像"变异无效"）。
   📌 2026-10-02 批 8b 真踩到：新增 11 条断言把输出推过那个坎，`M2i`（老变异）也跟着全红。
   ⚠️ 别改回 `console.log(…); process.exit(1)` —— 那样单跑 `node checks/…` 看着完全正常。 */
const head = ok.map(s => '  ✅ ' + s).join('\n') + '\n'
if (!fail.length) {
  process.stdout.write(head + `\n全部通过（${ok.length} 条）\n`)
} else {
  process.stdout.write(head + '\n' + fail.map(s => '  ❌ ' + s).join('\n')
    + `\n\n${fail.length} 条不过\n`, () => process.exit(1))
}

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// 原先住在 `/tmp/step2b_mutate.sh`（20 条）。收编时的**两处**判断（不是机械搬运）：
//  ① M3 由「在新组前面插一个占位组」改成「对调两组」—— 期望组数是 5 时插占位组会让
//     组数也变（6），于是那条顺序断言**不再被隔离**。见 `checks/README.md` 的纠正。
//  ② M8 的锚点由「写死当前内容哈希」改成「往文件名里插一段」（下次 build 换名不失效）。
// ⚠️ M9/M10 的**原文完全相同**、M15/M16 打的是同一个函数的两个不同性质 ⇒ 别合并。
//  ③ 两条**不是**照抄旧驱动，按实测修过：
//     · M13 的锚点原来写成一行（`…, loaded: false`），而真文件里那一行是**折行的**
//       ⇒ 锚点命中 0 次（本器把它报成「一次都没出现」，⛔ 不是静默 no-op）；
//     · M15 的 red 原来写「裸赋值」——那条断言**够不着**：删掉整个 `if` 之后
//       `bare` 恒为 null（它只找 IfStatement），先红的是「写入在守卫内」那条。
const MUTATIONS = [
  ["M1 新组的 v-for 改成遍历 builtinCatalog", "src/components/AgentConfigPanel.vue", [
    ["v-for=\"r in app.extCatalog\"",
     "v-for=\"r in app.builtinCatalog\""],
  ], ["遍历 app.extCatalog"]],

  // ⚠️ 描述里那个数**跟着①一起漂**（5→4、6→5、7→**6**）：它只是给人看的说明，
  //    真正判"红没红"的是下面那条期望串。🔴 两者**都得改** ——
  //    只改期望串的话，描述会开始说谎（"组数变 4"而实际变 6），
  //    而只改描述的话装置会判 M2 **没红**（期望串还是 `= 6`，现在压根不出现这句）。
  ["M2 把新组整块删掉（组数变 6）", "src/components/AgentConfigPanel.vue", [
    ["      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「内部能力包」组的一部分（B3：内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「内部能力包」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、内部能力包之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <!-- 🔴 **批 15（D4）：包照装，但里面几个工具用不了。**\n                 ⛔ 别把它并进上面那支说\"装不上\"：这个包**正在挂着一部分工具**，\n                 说\"装不上\"会让管理员去查一个不存在的故障（也正是后端刻意新开两条码、\n                 而不是复用 `tool_off`/`orphan` 的原因）。\n                 ⚠️ `v-else-if`：整包都装不上时，\"部分\"已经是无关信息。\n                 名字来自后端 `tools` 数组（码里不带名字）。 -->\n            <span v-else-if=\"extPartialOther(r).length\" class=\"cfg-note\">\n              部分工具用不了：{{ extPartialText(r) }} —— {{ extDeadTools(r).join('、') }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n", ""],
  ], ["cfg-grp 组数 = 7"]],

  /* 🆕 2026-10-01：「内部能力包」组**默认收起**（用户：「然后默认折叠，这一块单独不要展开」）。
     ⚠️ 这条打的**不是**"组在不在"，是"那个 `open` 有没有长回来" —— 长回来了这一组就
     与其它四组一样默认摊开，用户的诉求整个失效，而**其余 806 条断言全绿**。 */
  ["M2c 给「内部能力包」组把 `open` 加回来（默认折叠没了）", "src/components/AgentConfigPanel.vue", [
    ["      <details class=\"cfg-grp\">\n        <summary>\n          内部能力包",
     "      <details class=\"cfg-grp\" open>\n        <summary>\n          内部能力包"],
  ], ["③ 🔴 这几组默认**收起**"]],

  /* 🆕 2026-10-01 同批第二组：用户「**还有提示词和记忆设置都默认折叠吧**」。
     ⚠️ 与 M2c 打的是**同一条断言**，但**钉的是不同的一组** —— 留着它是因为
     "三组写成一张表"那种判据最容易写坏的形态是"表里只生效了第一组"
     （例如把 filter 写成 find、或循环里 `return` 掉了），那时 M2c 照样红、
     而另外两组**静默不设防**。 */
  ["M2d 给「提示词」组把 `open` 加回来（默认折叠没了，第二组）", "src/components/AgentConfigPanel.vue", [
    ["      <details class=\"cfg-grp\">\n        <summary>\n          提示词",
     "      <details class=\"cfg-grp\" open>\n        <summary>\n          提示词"],
  ], ["③ 🔴 这几组默认**收起**"]],

  /* 🆕 2026-10-02（阶段 1 · 批 1）：新加的「预算」组也默认收起，且**要有自己的变异**。
     ⚠️ 与 M2c/M2d 打同一条断言、钉**第三组** —— 理由与 M2d 那段逐字相同：
     "四组写成一张表"最容易写坏的形态是"表里只生效了前几组"（filter 写成 find、
     循环里 `return` 掉、或新组名拼错一个字 ⇒ `detailsBySummary` 取不到、
     `!d` 把它算成"还开着"）。那时 M2c/M2d 照样红，而**新那一组静默不设防**。
     ⚠️ 组名写错是**最像成功的一种失败**（判据按名字取，取不到走 `!d` 分支），
     所以这条同时钉"表里那个名字与模板里的 `summary` 对得上"。 */
  ["M2h 给「预算」组把 `open` 加回来（默认折叠没了，第三组）", "src/components/AgentConfigPanel.vue", [
    ["      <details class=\"cfg-grp\">\n        <summary>\n          预算<span class=\"cfg-n\">",
     "      <details class=\"cfg-grp\" open>\n        <summary>\n          预算<span class=\"cfg-n\">"],
  ], ["③ 🔴 这几组默认**收起**"]],

  /* 🆕 2026-10-02（批 6）：「方案」组也默认收起，且**要有自己的变异**——理由与 M2h 逐字相同
     （第四组；表里已有五组，"只生效了前几组"是最像成功的那种坏法）。
     ⚠️ 这里钉的锚是 `方案<span class="cfg-n">` **连着一整行**：它必须与模板逐字对得上，
     组名写错一个字（例如把「方案」写成「方案 」）⇒ `detailsBySummary` 取不到 ⇒
     `!d` 分支把它算成"还开着" ⇒ 这条判**红**，而那条断言的报错里会印出还开着的是哪几组。 */
  ["M2i 给「技能」组把 `open` 加回来（默认折叠没了，第七组）", "src/components/AgentConfigPanel.vue", [
    ["      <details class=\"cfg-grp\">\n        <summary>\n          技能<span class=\"cfg-n\">",
     "      <details class=\"cfg-grp\" open>\n        <summary>\n          技能<span class=\"cfg-n\">"],
  ], ["③ 🔴 这几组默认**收起**"]],

  /* 🆕 2026-10-02（批 6 · 🔄 S3′ 并成一条线）·「技能」组的三条**方向**变异 + 一条 store 变异。
     🔴 四条守的是同一个东西的四个面：**`skill_ids` 是启用表**（勾上才进去）。
     写反的表现是"勾一个 ⟹ 其余全部静默关闭"（详见 ④c 那段注释），
     而这四条分别打它的**发键名**、**勾选态来源**、**守卫**、**乐观写的形状**。 */
  ["M2j 「技能」的 toggleSkill 照抄 toggleTool 发了停用表键（方向写反）", "src/components/AgentConfigPanel.vue", [
    ["  const cur = app.agentCfg.skills.skillIds\n"
     + "  const next = isOn(id) ? cur.filter(x => x !== id) : [...cur, id]\n"
     + "  app.saveAgentConfig({ skill_ids: next })",
     "  const off = new Set(app.agentCfg.skills.skillIds)\n"
     + "  if (isOn(id)) off.delete(id)\n"
     + "  else off.add(id)\n"
     + "  app.saveAgentConfig({ disabled_scenarios: [...off].sort() })"],
  ], ["toggleSkill 发的是 skill_ids"]],

  ["M2k 「技能」的勾选态改读目录快照 s.enabled（点了弹回原状）", "src/components/AgentConfigPanel.vue", [
    ["function isOn(id) { return app.agentCfg.skills.skillIds.includes(id) }",
     "function isOn(id) { return (app.agentCfg.skills.items.find(x => x.id === id) || {}).enabled === true }"],
  ], ["isOn 读 agentCfg.skills.skillIds"]],

  /* 🔴 这条打的是 **store**（不是 `.vue`）：把 `!== undefined` 守卫整个拆掉。
     后果比 `disabled_skills` 那条更狠 —— 那个误发 `[]` 是"全部恢复"，
     这个是"全部关掉"（朝"少给"的方向错），而且**保存还是 200、灯还是绿的**。
     🔄 S3′ 后它**同时**管两件事（方案那批 + 流程那条），坑的朝向也相反：
     误发 `[]` = 全关；漏发 = 流程**关不掉**。 */
  ["M2l 拆掉 skill_ids 的 `!== undefined` 守卫（无条件发键 = 静默关掉全部方案）", "src/stores/app.js", [
    ["    if (patch.skill_ids !== undefined) {",
     "    if (true) {"],
  ], ["skill_ids 的写入在 `!== undefined` 守卫内"]],

  /* 🔴🔴 这条**复刻线上真发生过的那次白屏**（2026-10-02）：`loadAgentConfig` 把后端那份
     整块透传（键名蛇形），组件读驼峰 ⇒ `skillOnCount` 撞 undefined 抛出去 ⇒
     **整个左栏一个元素都不渲染**，而当时 build / 12 份结构检查 / 463 条变异**全绿**。
     这里写成"把蛇形读成驼峰"是同一件事的等价形态（组件读到的照样是 undefined）。
     ⛔ 别把它改成"删掉 `|| []`"那种温和写法 —— 那不会红，等于把这条变异变成装饰。 */
  ["M2m skills 的顶层键不翻译（整块透传的等价形态 ⟹ 左栏整块空白）", "src/stores/app.js", [
    ["            skillIds: d.skills.skill_ids || [],\n"
     + "            unknownIds: d.skills.unknown_ids || [],",
     "            skillIds: d.skills.skillIds || [],\n"
     + "            unknownIds: d.skills.unknownIds || [],"],
  ], ["skills 的顶层键在 loadAgentConfig 里**逐个翻译成驼峰"]],

  /* 🔴🔄 S3′ 新补（替换掉原来打 `flow` MAP 的那条，那个键已经不存在了）：
     **乐观写的形状**。`skill_ids` 这一行是"整个目录对象换新、只换 `skillIds` 一个子键"，
     写成 `agentCfg.value.skills = patch.skill_ids`（直接塞裸数组）的后果**不是**
     "勾选显示不对"，是**整块左栏空白** —— 组件读 `.items.length`（组标题那个
     `0/N`）撞 undefined 抛出去，Vue 把整个 `AgentConfigPanel` 的渲染判失败。
     ⚠️ 与 M2m 打**同一条渲染后果**，但破的是**另一个地方**：M2m 破"读进来时翻译"，
     这条破"写出去时的形状"—— 缺哪一条，另一个方向就没人守。 */
  ["M2r 乐观写把整个目录替换成裸数组（组件读 .items 撞 undefined ⟹ 左栏空白）",
    "src/stores/app.js", [
      ["      agentCfg.value.skills = {\n"
       + "        ...(agentCfg.value.skills || {}),\n"
       + "        skillIds: patch.skill_ids,\n"
       + "      }",
       "      agentCfg.value.skills = patch.skill_ids"],
    ], ['乐观写是']],

  /* 🆕 2026-10-02（批 8b · 🔄 S3′ 改成"先从列表里摘掉"）·「流程」的三条变异（M2n ~ M2q）。
     🔴 它们守的是**同一个形态的另一面**：流程是**互斥单选**，而上面那批守的是"启用表"。
     两个坑的形状不同、后果也不同：
       · 方案写反 ⇒ 勾一个、别的全部**静默关掉**（朝"少给"错）
       · 流程写成多选 ⇒ 能同时点亮两条，**只存得下一条**（另一条亮着 = 谎报）
       · 流程漏发空的那支 ⇒ **关不掉**（点「不启用」刷新又回来了）
     ⇒ 分别打它的 分组(`name`) / 发键与摘旧(`pickStaged`) / 勾选态来源。
     ⚠️ 每条钉的锚都必须**唯一**（`mutate.js --preflight` 会当场挡下重复锚）——
     `name="agent-skills-flow"` 有**两处**，所以 M2n 钉的是**整行**而不是那个属性。 */
  ["M2n 流程的单选框丢了 `name`（两个 radio 各成一组 ⇒ 能同时选中两条，而只存得下一条）",
    "src/components/AgentConfigPanel.vue", [
      ["<input type=\"radio\" name=\"agent-skills-flow\" :checked=\"!stagedOn\"",
       "<input type=\"radio\" :checked=\"!stagedOn\""],
    ], ['流程的单选框带']],

  ["M2o pickStaged 加了真值短路（空的那支发不出去 ⇒ 点「不启用流程」刷新又回来了）",
    "src/components/AgentConfigPanel.vue", [
      ["function pickStaged(id) {\n  const cur = app.agentCfg.skills.skillIds",
       "function pickStaged(id) {\n  if (!id) return\n  const cur = app.agentCfg.skills.skillIds"],
    ], ['不许**有真值短路']],

  ["M2q 流程的勾选态改读目录快照 f.enabled（点了弹回原状）",
    "src/components/AgentConfigPanel.vue", [
      ["<input type=\"radio\" name=\"agent-skills-flow\" :checked=\"stagedOnId === f.id\"",
       "<input type=\"radio\" name=\"agent-skills-flow\" :checked=\"f.enabled === true\""],
    ], ['勾选态读']],

  /* 🔴 这条打 ④d 里那条 `: rest`：关掉流程时把**方案那批一起清掉**。
     后果是"用户只想关掉流程，结果本空间的方案全没了"—— 与 M2j 的朝向相反
     （那个是勾一个关掉其余），但**同样静默**（200、灯绿、刷新才看得出来）。 */
  ["M2s 关掉流程时把方案那批一起清掉（空的那支发 `[]` 而不是 `rest`）",
    "src/components/AgentConfigPanel.vue", [
      ["app.saveAgentConfig({ skill_ids: id ? [...rest, id] : rest })",
       "app.saveAgentConfig({ skill_ids: id ? [...rest, id] : [] })"],
    ], ['空 id 那一支发的是']],

  /* 🆕 2026-10-01：守 ③b —— 标题右侧那个图标**得真的带说明**。
     ⚠️ 把 `title` 换个名字（改成 `data-tip`）是**最像成功的一种失败**：图标在、
     位置对、`:hover` 样式也生效，但**悬浮什么都不弹** —— 界面上与"这句说明根本不存在"
     完全一样，而 build 与其余 55 条全绿。⛔ 不要把它写成"删掉整个 span"：那只证明
     "图标没了看得见"，⛔ 不证明"空 title 能被抓住"。 */
  ["M2e 提示词那个图标丢了说明文本（图标还在，悬浮什么也不弹）", "src/components/AgentConfigPanel.vue", [
    ["class=\"cfg-hint\" data-tip=\"不含工具清单",
     "class=\"cfg-hint\" data-x=\"不含工具清单"],
  ], ["③b 🔴 「提示词」组"]],

  /* 🆕 2026-10-01 同批：③b 的**另一半**（图标得画得出来）。
     ⚠️ 与 M2e 打**同一条断言**，但破的是**不同的东西**：M2e 破"说明还在不在"
     （`title` 改名 ⇒ 悬浮什么都不弹），这条破"**看不看得见有东西可悬浮**"
     （`v-html` 清空 ⇒ 那格空无一物，`title` **悬都悬不到** —— 浏览器只对有内容的
     元素画悬浮提示）⇒ 那句说明对用户彻底消失。缺哪一条，另一个方向就没人守。 */
  ["M2f 提示词那个图标不再画 svg（span 空着，说明对用户彻底消失）", "src/components/AgentConfigPanel.vue", [
    ["v-html=\"Icons.info\"></span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 🔴 三态必须分开说",
     "v-html=\"''\"></span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 🔴 三态必须分开说"],
  ], ["③b 🔴 「提示词」组"]],

  /* 🆕 2026-10-01 同批：**自绘气泡那条 CSS**（③c）。⚠️ 与 M2e/M2f 打的是不同层：
     那两条守 `.vue` 里那份文本，这条守 `agent.css` 里**画它**的规则。
     🔴 用户报障的正是"前面全绿、最后一步没画出来"这一形态，⛔ 缺了它，
     ③c 就是一条**没有凭据**的断言（而它守的恰恰是本批唯一的真故障）。 */
  ["M2g 画气泡那条 CSS 的选择器打错一个字（属性还在，悬浮什么都没有）", "../src/octoever/static/css/agent.css", [
    [".cfg-hint::after{content:attr(data-tip);",
     ".cfg-hintx::after{content:attr(data-tip);"],
  ], ["③c 🔴"]],

  /* 🆕 2026-10-05：那个「大问号」用户报了**两次**（10-01「光标悬停显示一个问号」、
     10-05「不要悬停时还又出现个大问号」）—— 第一次只改了气泡、**光标没动**，所以问号一直在。
     下面两条各钉 ③d 的两个半边（光标 / 尖角），因为它们是**两种不同的坏法**：
     光标写回 `help` ⇒ 屏上那个问号原样回来；尖角没了 ⇒ 功能全好、只是气泡看着"贴"在底上。
     ⚠️ 两条锚串**都实测过唯一**（`align-items:center;color:var(--c-text-muted);cursor:pointer}`
     与 `rotate(45deg);transition` 在 `agent.css` 里各只出现 1 次）——
     ⛔ 光写 `cursor:pointer}` 不行：全文有 12 处，`mutate.js` 会改到别的规则上，
     而 ③d 照样红（变成一条**打错靶子**的变异）。 */
  ["M2u 🔴 光标改回 `help`（macOS 画成带问号的箭头 —— 用户报的那个「大问号」回来了）",
   "../src/octoever/static/css/agent.css", [
    ["align-items:center;color:var(--c-text-muted);cursor:pointer}",
     "align-items:center;color:var(--c-text-muted);cursor:help}"],
  ], ["③d 🔴"]],

  ["M2v 🔴 尖角不转了（`rotate(45deg)` 去掉 ⇒ 气泡右上一块没指向图标的小方块）",
   "../src/octoever/static/css/agent.css", [
    ["transform:translateY(-4px) rotate(45deg);transition",
     "transform:translateY(-4px);transition"],
  ], ["③d 🔴"]],

  /* 🔴 2026-10-05「预算」组那两段说明搬进 tooltip 的两条。它们守的是**两种不同的丢法**：
     ① 文案被换掉（图标在、也能弹，弹的是别的）—— ③b 只看非空，**看不见这一种**；
     ② 文案被抄回正文（两处讲同一件事，用户这次要消掉的正是它）。 */
  ["M2w 🔴 「预算」tooltip 里那段说明被换成别的话（③b 说非空 ⇒ 照样绿）",
   "src/components/AgentConfigPanel.vue", [
    ["「调用次数」跨恢复累计", "「调用次数」跨恢复叠加"],
  ], ["③e 🔴"]],

  ["M2x 🔴 把搬走的那段散文又抄回正文（两处讲同一件事）",
   "src/components/AgentConfigPanel.vue", [
    ["              <span class=\"cfg-slider-v\">最多 {{ inputMaxDraft }} token 进模型</span>\n            </div>\n",
     "              <span class=\"cfg-slider-v\">最多 {{ inputMaxDraft }} token 进模型</span>\n            </div>\n            <p class=\"cfg-note\"><strong>调用次数</strong>跨恢复累计。</p>\n"],
  ], ["③f 🔴"]],

  /* 🔴 2026-10-05「拖拽条过于粗糙」那批：滑块自绘之后的三条**静默**失效。
     三条都**不报错、不缺元素、build 全绿**，各自只是少了一点东西。 */
  ["M40 🔴 分母守卫拿掉（`min == max` 时算出 `NaN%` ⇒ 整条 background 在计算值阶段判非法 ⇒ 轨道整条变透明）",
   "src/components/AgentConfigPanel.vue", [
    ["  if (hi > lo && Number.isFinite(n)) {", "  if (Number.isFinite(n)) {"],
  ], ["③i 🔴"]],

  ["M41 🔴 有一个滑块漏了 `:style`（那一格永远空轨，而旁边三格都填着）",
   "src/components/AgentConfigPanel.vue", [
    ["                     :style=\"fillStyle(inputMaxDraft, app.agentCfg.contextInputMaxMin, app.agentCfg.contextInputMaxMax)\"\n", ""],
  ], ["③g 🔴"]],

  ["M42 🔴 轨道那条渐变不再读 `--slider-p`（整条一个颜色 ⇒ 丢了\"拖到哪儿了\"）",
   "../src/octoever/static/css/agent.css", [
    ["var(--c-accent) var(--slider-p,0%),\n    var(--c-border) var(--slider-p,0%))}",
     "var(--c-accent) 0%,\n    var(--c-border) 0%))}"],
  ], ["③h 🔴"]],

  ["M44 🔴 填充段退化成**纯色**（把渐变那个浅色起点拿掉 ⇒ 两个色标同色，看着还是"
   + "\"填上了\"，只是渐变没了 —— 而 ③h 照样全绿）",
   "../src/octoever/static/css/agent.css", [
    ["    color-mix(in srgb,var(--c-accent) 45%,var(--c-surface)) 0%,\n", ""],
  ], ["③k 🔴"]],

  ["M43 🔴 给「轻卡片」顺手加 `overflow:hidden`（自绘圆角的标准动作 ⇒ 把 `summary` 里那颗"
   + " `.cfg-hint` 的 absolute 气泡整颗裁掉：图标在、悬停什么都不弹，而 build 与其余闸门全绿）",
   "../src/octoever/static/css/agent.css", [
    ["border-radius:var(--radius-sm);margin:0 6px 6px}",
     "border-radius:var(--radius-sm);margin:0 6px 6px;overflow:hidden}"],
  ], ["③j 🔴"]],

  /* 🔴 **2026-09-29 反转**：这条原来是「把 2b 组从「内部能力包」之后挪到之前」—— 而
     那次调整**已经落地**（成了文件的实际内容）⇒ 再原样跑一遍会被 `mutate.js` 判
     「原文一次都没出现」＝**编辑没落地**（⛔ 不是红）。现在改成**反向**：把它挪回
     「内部能力包」之后 ⇒ 只破顺序、不破组数。
     手法：先整块删掉、再重新插到「内部能力包」那组的注释之前 —— 两处编辑**按序累加**
     （`mutate.js:160` 明写「第二处得看见第一处的结果」），所以那块巨型字面量只出现
     一次，⛔ 不必把两个组都抄成字面量。 */
  ["M3 把「外部能力包」组挪回「内部能力包」之后（只破顺序，不破组数）", "src/components/AgentConfigPanel.vue", [
    ["      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「内部能力包」组的一部分（B3：内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「内部能力包」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、内部能力包之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <!-- 🔴 **批 15（D4）：包照装，但里面几个工具用不了。**\n                 ⛔ 别把它并进上面那支说\"装不上\"：这个包**正在挂着一部分工具**，\n                 说\"装不上\"会让管理员去查一个不存在的故障（也正是后端刻意新开两条码、\n                 而不是复用 `tool_off`/`orphan` 的原因）。\n                 ⚠️ `v-else-if`：整包都装不上时，\"部分\"已经是无关信息。\n                 名字来自后端 `tools` 数组（码里不带名字）。 -->\n            <span v-else-if=\"extPartialOther(r).length\" class=\"cfg-note\">\n              部分工具用不了：{{ extPartialText(r) }} —— {{ extDeadTools(r).join('、') }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n", ""],
    ["      </details>\n\n      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════",
     "      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「内部能力包」组的一部分（B3：内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「内部能力包」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、内部能力包之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <!-- 🔴 **批 15（D4）：包照装，但里面几个工具用不了。**\n                 ⛔ 别把它并进上面那支说\"装不上\"：这个包**正在挂着一部分工具**，\n                 说\"装不上\"会让管理员去查一个不存在的故障（也正是后端刻意新开两条码、\n                 而不是复用 `tool_off`/`orphan` 的原因）。\n                 ⚠️ `v-else-if`：整包都装不上时，\"部分\"已经是无关信息。\n                 名字来自后端 `tools` 数组（码里不带名字）。 -->\n            <span v-else-if=\"extPartialOther(r).length\" class=\"cfg-note\">\n              部分工具用不了：{{ extPartialText(r) }} —— {{ extDeadTools(r).join('、') }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n" + "      </details>\n\n      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════"],
  ], ["它排在「内部能力包」**之上**"]],

  ["M4 整组的门从目录空判断换成模块开关（非 admin 会读到假话）", "src/components/AgentConfigPanel.vue", [
    ["<details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>",
     "<details v-if=\"app.moduleOn\" class=\"cfg-grp\" open>"],
  ], ["整组的门是 app.extCatalog"]],

  ["M5 勾选态改读目录快照（点了弹回原状）", "src/components/AgentConfigPanel.vue", [
    ["function isExtOff(key) { return app.agentCfg.disabledSkills.includes(key) }",
     "function isExtOff(key) { return (app.extCatalog || []).some(x => x.key === key && x.space_disabled) }"],
  ], ["isExtOff 读 agentCfg.disabledSkills"]],

  ["M6 extBlockedOther 不排 space_disabled", "src/components/AgentConfigPanel.vue", [
    ["c => c !== 'space_disabled' && !EXT_PARTIAL_CODES.includes(c)",
     "c => true"],
  ], ["排掉 'space_disabled'"]],

  /* 🆕 批 15（D4）：**方向相反的那条** —— 前一条把该排的留下，这条把**不该排的**排掉。
     ⚠️ 它守的是本批最容易写错的一处：`blocked_by` 里现在有"部分工具坏了"这种
     **不致命**的码，判"能不能装"必须把它们排除 ⇒ 排错了（把 `tool_off` 也当部分）
     表现是**装不上的包看着能用**，而排漏了表现是**装得上的包显示成装不上**。 */
  ["M23 extBlockedOther 把致命的也排掉（装不上的包看着能用）",
   "src/components/AgentConfigPanel.vue", [
     ["!EXT_PARTIAL_CODES.includes(c)",
      "true"],
   ], ["排掉那两条部分码"]],

  /* 🆕 批 15：把两个计数改回"`blocked_by` 空不空" —— 部分码非空 ⇒
     一个**正常挂着工具**的包被算成装不上（从分子分母里一起消失，界面上是 0/0）。 */
  ["M24 计数改回判 blocked_by 空不空（装得上的包被算成装不上）",
   "src/components/AgentConfigPanel.vue", [
     [".filter(r => extBlockedOther(r).length === 0).length",
      ".filter(r => (r.blocked_by || []).length === 0).length"],
   ], ["走 extBlockedOther"]],

  ["M7 canToggleExt 只剩「可装配」那一支（清不掉 pack_gone）", "src/components/AgentConfigPanel.vue", [
    ["return extBlockedOther(r).length === 0 || isExtOff(r.key)",
     "return extBlockedOther(r).length === 0"],
  ], ["canToggleExt = 无别的阻断"]],

  ["M8 index.html 指向一个不存在的产物", "../src/octoever/static/agent-dist/index.html", [
    ["/agent-dist/js/index.",
     "/agent-dist/js/index.NOPE-"],
  ], ["真的存在"]],

  ["M9 toggleExtSkill 改成发增量", "src/components/AgentConfigPanel.vue", [
    ["app.saveAgentConfig({ disabled_skills: [...off].sort() })",
     "app.saveAgentConfig({ disabled_skills: [r.key] })"],
  ], ["发全量"]],

  ["M10 toggleExtSkill 自己拼 key（skill_key 的第二个实现）", "src/components/AgentConfigPanel.vue", [
    ["app.saveAgentConfig({ disabled_skills: [...off].sort() })",
     "app.saveAgentConfig({ disabled_skills: [...off, r.server_id + \"/\" + r.skill_id].sort() })"],
  ], ["没有自己拼"]],

  // ⚠️ M11 / M11c 的 `red` 里那个数字是**实测的**：`WANT.length` 打印在断言消息里。
  // 🔄 2026-10-01：`egress_unset` 出 WANT（10 → 9）⇒ 这两条的期望串跟着改，
  // ⛔ 不改的话它们会被判成「没红」（消息对不上），而**判据其实是红的** ——
  // 那正是本器那条「红要红在预期的理由上」要拦的东西。
  ["M11 码表缺 pack_gone", "src/components/AgentConfigPanel.vue", [
    ["  pack_gone: '平台配置里已经没有这个能力包了',\n",
     ""],
  ], ["11 个码"]],

  ["M11c 码表缺 pack_gone_unknown", "src/components/AgentConfigPanel.vue", [
    ["  pack_gone_unknown: '读不到平台配置，无法判断它还在不在（取消停用即可清掉这条）',\n",
     ""],
  ], ["11 个码"]],

  /* 🆕 2026-10-01：守 ④b 那条**负断言**（码表里⛔ 不该再有 `egress_unset`）。
     ⚠️ 它是本文件**唯一**一条"把退役的码**加回去**"的变异 —— M11/M11c 走的是反方向
     （删掉一个该在的码）。两个方向都要有人守：只守"缺"的话，一个把旧码留着不删的实现
     全绿，而那句「码表与后端 BLOCKERS 一一对应」已经悄悄变成假话。 */
  ["M2b 码表把 `egress_unset` 加回来（那道闸门已退役）", "src/components/AgentConfigPanel.vue", [
    ["  orphan: '远端已经没有这个工具了',",
     "  egress_unset: '没声明数据出境口径',\n  orphan: '远端已经没有这个工具了',"],
  ], ["不该再有", "egress_unset"]],

  /* ⚠️ 锚点必须**连函数头一起**带：批 15 起 `extPartialText` 里也有同一句
     `EXT_BLOCK_TEXT[c] || c`（两处共用同一条回落口径）⇒ 只锚那一句会"命中 2 次"。 */
  ["M11b 缺码回落成空串", "src/components/AgentConfigPanel.vue", [
    ["function extBlockedText(r) {\n  return extBlockedOther(r).map(c => EXT_BLOCK_TEXT[c] || c).join('、')",
     "function extBlockedText(r) {\n  return extBlockedOther(r).map(c => EXT_BLOCK_TEXT[c] || \"\").join('、')"],
  ], ["缺码回落成码本身"]],

  ["M12 store 不再 return extCatalog", "src/stores/app.js", [
    ["builtinCatalog, extCatalog, extCatalogLoaded,",
     "builtinCatalog,"],
  ], ["store 把 extCatalog 返回出去"]],

  ["M13 agentCfg 初值去掉 disabledSkills", "src/stores/app.js", [
    ["disabledTools: [], disabledSkills: [],\n                         contextTurns: 0,",
     "disabledTools: [],\n                         contextTurns: 0,"],
  ], ["agentCfg 初值里有 disabledSkills"]],

  ["M14 loadAgentConfig 不回 disabled_skills", "src/stores/app.js", [
    ["        disabledSkills: d.disabled_skills || [],\n",
     ""],
  ], ["loadAgentConfig 里 disabledSkills 取自 d.disabled_skills"]],

  ["M15 saveAgentConfig 改成无条件写 disabled_skills", "src/stores/app.js", [
    ["if (patch.disabled_skills !== undefined) agentCfg.value.disabledSkills = patch.disabled_skills",
     "agentCfg.value.disabledSkills = patch.disabled_skills"],
  ], ["disabled_skills 的写入在 `!== undefined` 守卫内"]],

  ["M16 _pending 改成覆盖（先点的那个键静默丢失）", "src/stores/app.js", [
    ["_pending = { ...(_pending || {}), ...patch }",
     "_pending = patch"],
  ], ["`_pending` 仍是**累积合并**"]],

  ["M17 bootstrap 的播种去掉目录守卫", "src/stores/app.js", [
    ["if (!agentCfg.value.loaded && extCatalog.value) {",
     "if (!agentCfg.value.loaded) {"],
  ], ["bootstrap 的播种守卫"]],

  ["M18 目录取 `|| []`（把\"看不到\"与\"平台没有\"合并）", "src/stores/app.js", [
    ["d.configurable_external ?? null",
     "d.configurable_external || []"],
  ], ["目录取的是 `?? null`"]],

  /* 🆕 S5′c：上传技能那一档。⚠️ 四条分别打**归批**、**配额**、**分派**、**接线** ——
     它们各自都能单独把这一档弄坏，且**全是静默的**（见 ④e 抬头那段）。 */
  ["M19 🔴 promptSkills 不再排掉上传那批（同一条渲染两次）",
   "src/components/AgentConfigPanel.vue", [
    ["s => s.drive_mode !== 'staged' && s.source !== 'uploaded'",
     "s => s.drive_mode !== 'staged'"],
  ], ["promptSkills **排掉**上传那批"]],

  ["M20 🔴 上传那批改读内置的上限（两个 3 静默变成一个 3）",
   "src/components/AgentConfigPanel.vue", [
    ["    .filter(id => uploadedSkills.value.some(s => s.id === id)).length\n    >= app.agentCfg.skills.maxUploadedIds)",
     "    .filter(id => uploadedSkills.value.some(s => s.id === id)).length\n    >= app.agentCfg.skills.maxIds)"],
  ], ["atUploadedCap 读的是 `maxUploadedIds`"]],

  ["M21 🔴 capFor 不分派（上传那条永远按内置的额度拦）",
   "src/components/AgentConfigPanel.vue", [
    ["return uploadedSkills.value.some(s => s.id === id) ? atUploadedCap.value : atCap.value",
     "return atCap.value"],
  ], ["capFor 按来源**分派**到两个上限"]],

  ["M22 🔴 store 把上传配额也接到 `max_ids` 上（两个数变成一个）",
   "src/stores/app.js", [
    ["maxUploadedIds: typeof d.skills.max_uploaded_ids === 'number'",
     "maxUploadedIds: typeof d.skills.max_ids === 'number'"],
  ], ["`maxUploadedIds` 取自服务端的 `d.skills.max_uploaded_ids`"]],

  /* 🆕 批 9：分组 6 的第三个旋钮（输入上限）。四条分别打 ①②③ 与 store 那道守卫 ——
     与三条断言一一对应（守卫那一条与 ⑤b 最后那条断言是**同一条判据的两个面**：
     变异改的是 store、断言读的也是 store）。 */
  ["M25 🔴 输入上限**并进**那一对（只拖上限会把两个预算一起冻结）",
   "src/components/AgentConfigPanel.vue", [
    ["  app.saveAgentConfig({ context_input_max: inputMaxDraft.value })",
     "  app.saveAgentConfig({ context_input_max: inputMaxDraft.value,\n"
     + "    max_iters: itersDraft.value, total_timeout_s: timeoutDraft.value })"],
  ], ["`commitInputMax` **只发 `context_input_max`**"]],

  ["M26 🔴 输入上限**不判「数字没变」**（误触一下 = 永久脱离平台默认）",
   "src/components/AgentConfigPanel.vue", [
    ["  if (inputMaxDraft.value === app.agentCfg.contextInputMax) return",
     "  if (false) return"],
  ], ["数字没变就**一个字节都不发**"]],

  ["M27 🔴 输入上限改用 `v-model` 绑真值（拖一格发一次 PUT）",
   "src/components/AgentConfigPanel.vue", [
    [":value=\"inputMaxDraft\" @input=\"onInputMaxInput\" @change=\"commitInputMax\">",
     "v-model=\"inputMaxDraft\">"],
  ], ["输入上限的滑块绑**草稿**并只在松手时提交"]],

  ["M28 🔴 store 里把输入上限的 `!== undefined` 守卫拆了（其它保存会把它写成 undefined）",
   "src/stores/app.js", [
    ["if (patch.context_input_max !== undefined) {",
     "if (true) {"],
  ], ["`context_input_max` 的乐观写也在 `!== undefined` 守卫内"]],

  // ── ⑤c 冷启动兜底（2026-10-05）───────────────────────────────────────────────
  // 真身 `stores/app.js::scheduleExtRewarm` / `loadTools`。九条，每个断言都至少有一条
  // 能把它**改坏**的变异 —— ⛔ 别加"没有对应变异的断言"（那正是「判据写了 ≠ 装置接上了」）。
  ["M29 🔴 冷启动重读只剩「去重」没有「限次」⇒ 永久发现失败的服务上就是死循环",
   "src/stores/app.js", [
    ["extRewarmTimer !== null || extRewarmTries >= EXT_REWARM_TRIES",
     "extRewarmTimer !== null"],
  ], ["守卫是**两句话的合取**"]],

  ["M30 🔴 冷启动重读只剩「限次」没有「去重」⇒ 一次冷启动被两个载入点各排一次、打两发",
   "src/stores/app.js", [
    ["extRewarmTimer !== null || extRewarmTries >= EXT_REWARM_TRIES",
     "extRewarmTries >= EXT_REWARM_TRIES"],
  ], ["守卫是**两句话的合取**"]],

  ["M31 🔴 重读上限清零（= 「限次」那半失效，而屏上什么都看不出来）",
   "src/stores/app.js", [
    ["const EXT_REWARM_TRIES = 3", "const EXT_REWARM_TRIES = 0"],
  ], ["没有上限就是**死循环**"]],

  ["M32 🔴 重读延时压到 500ms（必定又落在后端那轮发现之前，白打）",
   "src/stores/app.js", [
    ["const EXT_REWARM_DELAY_MS = 4000", "const EXT_REWARM_DELAY_MS = 500"],
  ], ["等于重读**必定又落在它之前**"]],

  ["M33 🔴 定时器回调里不重读（排了程、计数也加了，屏上却一个字都不变）",
   "src/stores/app.js", [
    ["      extRewarmTimer = null\n      loadTools()",
     "      extRewarmTimer = null"],
  ], ["回调里既**复位句柄**又**真的重读**"]],

  ["M34 🔴 定时器换成 `setInterval`（轮询 = 那个死循环换了个名字）",
   "src/stores/app.js", [
    ["extRewarmTimer = setTimeout(() => {", "extRewarmTimer = setInterval(() => {"],
  ], ["全文件**没有** `setInterval`"]],

  ["M35 🔴 冷启动判据从 `orphan_unknown` 换成 `pack_gone`（把「真孤儿」误判成「在冷启动」）",
   "src/stores/app.js", [
    ["(x.blocked_by || []).includes('orphan_unknown')",
     "(x.blocked_by || []).includes('pack_gone')"],
  ], ["判据只认 `orphan_unknown`"]],

  ["M36 🔴 `scheduleExtRewarm` 建好了但 `loadTools` 里不调（判据写了、装置没接上）",
   "src/stores/app.js", [
    ["        scheduleExtRewarm()\n", ""],
  ], ["里**真的接了**"]],

  ["M37 🔴 计数归零挪进 if 支路（冷的时候也归零 ⇒ 「限次」当场失效）",
   "src/stores/app.js", [
    ["} else {", "} if (true) {"],
  ], ["落在**排程那句的 else 支路**里"]],

  /* 🔴 ④f 那族的两支（2026-10-05 用户报障「技能上面咋还有一排虚线」）。
     ⚠️ 两支打的是**不同层**：一支在 `.vue`（条件类），一支在 `.css`（线画在哪条规则上）——
     而症状**一模一样**（虚线上头什么都没有）。CSS 那支尤其要单独守：它**模板一个字都不用改**，
     只把 `border-top` 搬回基类就把 bug 复原了，而 `.vue` 侧的断言照样全绿。 */
  ["M38 🔴 那排虚线改回**恒画**（条件类恒真 ⇒ 上面空着时也画一排线）",
   "src/components/AgentConfigPanel.vue", [
    [':class="{ split: promptSkills.length || stagedSkills.length }"',
     ':class="{ split: true }"'],
  ], ["那排虚线是**有条件**画的"]],

  ["M39 🔴 那排虚线**搬回基类**（`.vue` 一个字没改，虚线却恒画了）",
   "../src/octoever/static/css/agent.css", [
    [".cfg-skillsec{margin-top:12px}",
     ".cfg-skillsec{margin-top:12px;padding-top:10px;border-top:1px dashed var(--c-border)}"],
    [".cfg-skillsec.split{padding-top:10px;border-top:1px dashed var(--c-border)}",
     ".cfg-skillsec.split{padding-top:10px}"],
  ], ["别搬回基类"]],

  /* 🔴 ⑦ 那族（2026-10-05 题头药丸：恒写「本空间」→ 显示真实空间名）。
     ⚠️ 四支打的是**四层**，症状各不相同却都"看着正常"：
     M45 根本没接线（名字恒空 ⇒ 悄悄回落到 id / 那三个字）·
     M46 接了线但**按位置取**（多空间用户看到别人的空间名）·
     M47 值算对了、**模板没改**（读不到时药丸是一块空白灰底）·
     M48 少一挡回退（某类用户看到空串）。
     ⛔ 别把 M46 与 M45 合并：M45 红的时候 ⑦b 也红，看着像"⑦b 有人守了"——
     而真正**只有** M46 能证明"按 id 找"这半条（`tenant_info` 读了、`find` 没了）。 */
  ["M45 🔴 空间名**根本没接线**（`bootstrap` 不读 `tenant_info` ⇒ 名字恒空）",
   "src/stores/app.js", [
    ["\n        const _ti = Array.isArray(d.tenant_info) ? d.tenant_info : []\n        "
     + "const _hit = _ti.find(x => x && x.id === tenantId.value)\n        "
     + "tenantName.value = (_hit && _hit.name) ? String(_hit.name) : ''", ""],
  ], ["⑦a"]],

  ["M46 🔴 名字**按位置取**（`tenant_info[0]` ⇒ 多空间用户看到别的空间的名字）",
   "src/stores/app.js", [
    ["const _hit = _ti.find(x => x && x.id === tenantId.value)",
     "const _hit = _ti[0]"],
  ], ["⑦b"]],

  ["M47 🔴 值算对了、**模板没改**（裸渲染 `app.tenantName` ⇒ 读不到时药丸是一片空白灰底）",
   "src/components/AgentConfigPanel.vue", [
    ["{{ spaceLabel }}", "{{ app.tenantName }}"],
  ], ["⑦c"]],

  ["M48 🔴 四挡回退**少一挡**（连身份都没读到 ⇒ 药丸是空字符串，不是那三个字）",
   "src/components/AgentConfigPanel.vue", [
    ["|| app.tenantId || '本空间')", "|| app.tenantId)"],
  ], ["⑦d"]],

  /* 🆕 2026-10-06「批 5：左栏「清空我的记忆」+ 对话列表那句措辞」。六条各钉一条判据，
     两条**最贵的**是 M50（武装态没了 ⇒ 一下删光全部记忆）与 M53（那句知情提示没了 ⇒
     这颗键退化成"又一个删除按钮"，而 §8.1 说过"用它不需要前端"）。
     ⚠️ M53 与 M50 刻意**不合并**：它们红的是两条不同的断言，且坏法一个在模板、一个在脚本。 */
  ["M49 🔴 删的**不走 store**（组件里自己拼一个响应对象 ⇒ 点下去什么都没发生，"
   + "而按钮的武装/禁用/措辞全都演得像真删过了）",
   "src/components/AgentConfigPanel.vue", [
    ["const r = await app.clearMemories()", "const r = { deleted: 0 }"],
  ], ["⑧d 🔴"]],

  ["M50 🔴🔴 **武装态没了**（第一下就直接删 —— 点一下清空这个人的全部长期记忆，"
   + "而界面看着\"就删完了\"、没有任何第二道）",
   "src/components/AgentConfigPanel.vue", [
    ["  if (!memArmed.value) {\n"
     + "    memArmed.value = true\n"
     + "    memTimer = setTimeout(() => { memArmed.value = false; memTimer = null }, 8000)\n"
     + "    return\n  }\n", ""],
  ], ["⑧c 🔴"]],

  ["M51 🔴 提示**不看真删了几条**（一律说「已清空」⇒ 一条都没有时也是这句，"
   + "用户会以为\"原来有、刚被我删了\"）",
   "src/components/AgentConfigPanel.vue", [
    ["app.t(n ? `已清空 ${n} 条长期记忆` : '没有可清空的长期记忆')",
     "app.t('已清空长期记忆')"],
  ], ["⑧e 🔴"]],

  ["M52 🔴 **那句知情提示被删掉**（按钮还在、还能用，但「记忆不跟 30 天记录一起清理」"
   + "这条信息没了 —— 这颗键存在的唯一理由就是它）",
   "src/components/AgentConfigPanel.vue", [
    ["            <span class=\"cfg-note\">平台记住的事不会跟着 30 天记录一起清理。</span>\n", ""],
  ], ["⑧f 🔴"]],

  ["M53 🔴 **武装态类没绑上**（脚本里 `memArmed` 照常翻、措辞照常换，只有那颗键"
   + "不红 ⇒ 用户看着一个字都没变，第二下却在真删）",
   "src/components/AgentConfigPanel.vue", [
    [" :class=\"{ armed: memArmed }\"", ""],
  ], ["⑧b 🔴"]],

  ["M54 🔴🔴 **store 漏导出 `clearMemories`**（组件里是 `undefined` ⇒ 点击**静默无反应**："
   + "不报错、按钮不抖、控制台干净，而 build 与其余全部闸门全绿）",
   "src/stores/app.js", [
    ["           clearMemories,\n", ""],
  ], ["⑧g 🔴"]],

]
