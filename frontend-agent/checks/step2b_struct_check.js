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
  // ⚠️ 2026-09-28：6 → **5**。「环境变量」组已整格删除（`docs/agent-workbench-design.md` §4.5，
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
    assert(srcs.length === 1, `③ 内部能力包组内恰好 1 条 v-for（实际 ${srcs.length}）`)
    assert(srcs.some(s => /app\.builtinCatalog/.test(s)),
      `③ 🔴 内部能力包组的 v-for 仍遍历 builtinCatalog（实际：${srcs.join(' | ') || '(无)'}）`)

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
  // 🆕 2026-10-02（批 6）：`'方案'` 进表 —— 它也是"挑一次、长期不动"的那一类。
  // 🔴 新组进 `FOLDED` 的**必要条件**是同时给它配一条专属变异（下面 M2i），
  //    理由与 M2d/M2h 那两段逐字相同：「写成一张表」最容易坏的形态是
  //    "表里只生效了前几组"，那时既有变异照样红，而**新那一组静默不设防**。
  const FOLDED = ['提示词', '内部能力包', '记忆设置', '预算', '方案']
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
  for (const nm of ['提示词', '知识库']) {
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
                'pack_gone_unknown']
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

  // ══ ④c 「方案」组（2026-10-02 · 批 6）════════════════════════════════════════
  // 🔴🔴 本组钉的是**一个方向**：`scenario_ids` 是**启用表**（勾上才进去），
  //    ⛔ 不是「内部能力包」那种**停用表**（列进去=关掉）。两者在同一个面板里挨着，
  //    照抄上一组的写法就会写反，而**写反的表现是"勾一个，别的全消失"** ——
  //    界面上没有任何报错，保存还是 200（发出去的 `scenario_ids` 只有一项、
  //    后端照单全收），刷新之后**本空间其他方案全部静默关闭**。
  //    ⇒ 这条断言的价值全在"反面"，所以下面三条里有一条是**负**断言。
  const isScen = fnByName(ast, 'isScenOn')
  assert(!!isScen, '④c 有 isScenOn 函数')
  if (isScen) {
    const b = srcOf(isScen)
    // 读**本地乐观值**（勾了立刻变），⛔ 不是目录快照 `s.enabled`（读了会"点一下弹回原状"）
    assert(/scenarioIds/.test(b),
      `④c 🔴 isScenOn 读 agentCfg.scenarios.scenarioIds（实际：${b}）`)
    assert(!/\.enabled\b/.test(b),
      '④c 🔴 isScenOn **不**读目录快照 s.enabled（读了会"点了弹回原状"）')
  }
  const tgS = fnByName(ast, 'toggleScen')
  assert(!!tgS, '④c 有 toggleScen 函数')
  if (tgS) {
    const b = srcOf(tgS)
    assert(/scenario_ids/.test(b), `④c toggleScen 发的是 scenario_ids（实际：${b}）`)
    // 🔴 **反面**：⛔ 不许发 `disabled_scenarios` / `disabled_skills` 之类的停用表键 ——
    //    方向反了就是"勾一个、其余全没了"（见上面那段）。
    assert(!/disabled_scen/.test(b),
      '④c 🔴 toggleScen 发的**不是**停用表（⛔ 别照抄 toggleTool）')
    // 发的是**整表**（基于当前值算出全量），⛔ 不是增量
    assert(/\.\.\.cur|cur\.filter/.test(b),
      `④c 🔴 发全量（基于当前 scenarioIds 算），不是增量（实际：${b}）`)
  }
}

// ══ ④d 「流程」（2026-10-02 · 批 8b）════════════════════════════════════════════
// 🔴🔴 本组钉的是**形态**：流程**互斥单选**（⛔ 不是像上面方案那样的多选表）。
//    后端 `flow_id` 是**单个串**（两条流程会抢同一轮：都要往 system 里夹步进指令）
//    ⇒ 前端若写成多选，界面上能同时点亮两条、存下来只生效一条，**没有任何红灯**。
//    ⇒ 三条判据分别打它的**分组**（`name`）、**发键**（含空串能不能发出去）、
//      以及**勾选态来源**（读本地乐观值，⛔ 不读目录快照）。
{
  const src = fs.readFileSync(path.join(ROOT, 'src/components/AgentConfigPanel.vue'), 'utf8')
  /* 🔴 **判据只扫单选框那一行本身**（`<input … name="agent-flow" …>`），⛔ 不扫整个文件：
     整文件扫的话，**注释里写一句 `⛔ 不是 f.enabled`** 就会被自己的说明文字打红 ——
     而那条注释恰恰是下一手最需要看到的东西（"为什么不能读快照"）。
     ⚠️ 同理，"有几处 `name`"也从**元素**里数，⛔ 不从全文数（注释里也会提到它）。 */
  const radioInputs = src.match(/<input[^>]*name="agent-flow"[^>]*>/g) || []
  // ⚠️ 这句**不能用模板串**：里面那个 `name="agent-flow"` 的反引号会**提前闭合**模板
  //（同本仓记过的那次「JS 模板串注释里写反引号」），症状是整份检查 `SyntaxError` 崩掉
  // ⇒ **一条 ✗ 都不打印** ⇒ 变异机读成"没红"（第 24 条陷阱）。本批真踩过一次。
  assert(radioInputs.length >= 2,
    '④d 🔴 流程的单选框带 `name="agent-flow"`（实际 ' + radioInputs.length + ' 个 input）—— '
    + '丢了它每个 radio 各成一组，界面上能同时选中两条，而服务端只存得下一条（另一条仍然亮着 = 谎报）')
  // 勾选态读**本地乐观值**（同 `isScenOn` 那条），⛔ 不是目录快照 `f.enabled`。
  assert(!radioInputs.some(t => /\.enabled\b/.test(t)),
    '④d 🔴 流程的勾选态**不**读目录快照 `f.enabled`（读了会"点一下弹回原状"）')
  assert(radioInputs.some(t => /flowOnId\s*===\s*f\.id/.test(t)),
    '④d 🔴 流程的勾选态读 `flowOnId`（`agentCfg.flow.flowId`，本地乐观值）')
  // 「不启用流程」是一个**真的选项**：它的值就是空串。
  assert(/@change="pickFlow\(''\)"/.test(src),
    "④d 🔴 「不启用流程」那一档调的是 `pickFlow('')`（空串 = 关掉流程的唯一表达）")
  // 🔴 `pickFlow` 本体：发 `flow_id`，且**没有真值短路**。
  //    加一句 `if (!id) return` 的后果是"关不掉流程"—— 保存 200、灯是绿的，
  //    刷新之后那条又亮着（同 store 里 `context_turns` 的 `0` 那条坑）。
  const pfLine = (src.match(/function pickFlow[^\n]*/) || [''])[0]
  assert(/flow_id\s*:\s*id/.test(pfLine),
    `④d 🔴 pickFlow 发的是 flow_id（实际：${pfLine || '(没找到这个函数)'}）`)
  assert(!/\bif\b/.test(pfLine),
    '④d 🔴 pickFlow 里**不许**有真值短路（`if (!id) return` ⇒ 空串发不出去 ⇒ 关不掉流程）')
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
    // 🆕 批 6：初值必须是**空目录对象**，⛔ 不是 `null` —— 面板那一组的门是
    // `agentCfg.loaded`，`null` 会让"还没读到"与"平台一条方案都没有"画成同一个空组。
    assert(/scenarios\s*:\s*\{/.test(init[1]),
      `⑤ 🔴 agentCfg 初值里有 scenarios（而且是**对象**不是 null/undefined）`)
    // 🆕 批 8b「流程」。同款，理由逐字相同（门是 `agentCfg.loaded`）。
    assert(/flow\s*:\s*\{/.test(init[1]),
      `⑤ 🔴 agentCfg 初值里有 flow（**对象**不是 null/undefined）`)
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
    assert(/scenarios\s*:\s*\(?\s*d\.scenarios/.test(b),
      `⑤ 🔴 loadAgentConfig 里 scenarios 取自 d.scenarios（回滚的唯一来源）`)
    /* 🔴🔴 **四个顶层键必须逐个翻译成驼峰** —— 2026-10-02 就是这么炸的：
       上一版写的是 `scenarios: d.scenarios`（整块透传），而后端给的是蛇形
       （`scenario_ids` / `unknown_ids` / `max_ids`），组件读的却是驼峰 ⇒
       `scenOnCount` 里 `.scenarioIds.length` 撞 undefined 抛出去 ⇒
       **整个 `AgentConfigPanel` 渲染失败 ⇒ 左栏整块空白**。
       而当时 build、12 份结构检查、463 条变异**一条都没红**（它们都不执行渲染）。
       ⇒ 这条断言的价值全在"透传也能过前一条"：`/scenarios\s*:\s*\(?\s*d\.scenarios/`
       对**透传**与**正确翻译**是**同一个结果**，光有它挡不住这个 bug。
       ⚠️ 与 `extCatalog` 那条"逐字透传、外层不翻译"**刻意不同**（见 `stores/app.js` 那段）。 */
    const MAP = ['scenarioIds: d.scenarios.scenario_ids',
                 'unknownIds: d.scenarios.unknown_ids']
    const missingMap = MAP.filter(x => !b.includes(x))
    assert(missingMap.length === 0 && /maxIds\s*:/.test(b) && /items\s*:\s*d\.scenarios\.items/.test(b),
      `⑤ 🔴 🔴 scenarios 的顶层键在 loadAgentConfig 里**逐个翻译成驼峰**`
      + `（整块透传 ⇒ 组件读到的全是 undefined ⇒ 左栏整块空白，而其它检查全绿）`
      + `（缺：${missingMap.join(' / ') || '无'}）`)
    // 🆕 批 8b「流程」。**同一条纪律**（整体替换 + 顶层键逐个翻译成驼峰），
    // 因为它是同一个函数里、同一类错法：整块透传 ⇒ 组件读到 `undefined` ⇒
    // 整个面板渲染失败 ⇒ 左栏空白，而 build 与其它检查全绿。
    assert(/flow\s*:\s*\(?\s*d\.flow/.test(b),
      `⑤ 🔴 loadAgentConfig 里 flow 取自 d.flow（回滚的唯一来源）`)
    const FMAP = ['flowId: d.flow.flow_id', 'unknownId: d.flow.unknown_id']
    const fMissing = FMAP.filter(x => !b.includes(x))
    assert(fMissing.length === 0 && /items\s*:\s*d\.flow\.items/.test(b),
      `⑤ 🔴 🔴 flow 的顶层键在 loadAgentConfig 里**逐个翻译成驼峰**`
      + `（整块透传 ⇒ 组件读到的全是 undefined ⇒ 左栏整块空白，而其它检查全绿）`
      + `（缺：${fMissing.join(' / ') || '无'}）`)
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

    // 🆕 批 6「方案」。🔴 与 `disabled_skills` 那条**同款但更狠**：
    //    那一条误发 `[]` = 全部**恢复**（至少是往"多给"的方向错）；
    //    这一条误发 `[]` = 全部**关掉**，而且是用户自己刚勾的那一个之外的**所有**方案
    //    —— 方向朝"少给"，且**静默**（200、灯绿）。⇒ 守卫与负断言都得在。
    let sGuarded = null, sBare = null
    walkJs(sv, n => {
      if (n.type !== 'IfStatement') return
      const t = src.slice(n.start, n.end)
      if (!/scenario_ids/.test(t)) return
      if (/!==\s*undefined/.test(src.slice(n.test.start, n.test.end))) sGuarded = n
      else sBare = n
    })
    assert(!!sGuarded,
      '⑤ 🔴 🔴 scenario_ids 的写入在 `!== undefined` 守卫内（丢了 = 无条件发键 = 静默关掉全部方案）')
    assert(!sBare, '⑤ 🔴 没有"无条件写 scenario_ids"的裸赋值')

    /* 🆕 批 8b「流程」。**同一条守卫、但坑的朝向相反**：
       方案那条误发 `[]` = 全部**关掉**；这条漏发 `''` = **关不掉**（服务端只在
       `flow_id` 出现在 body 里时才动它）⇒ 用户点「不启用流程」、刷新又回来了。
       两条守卫形状相同、结论不同 —— ⛔ 别把上面那条的注释照抄过来当结论。 */
    let fGuarded = null, fBare = null
    walkJs(sv, n => {
      if (n.type !== 'IfStatement') return
      const t = src.slice(n.start, n.end)
      if (!/flow_id/.test(t)) return
      if (/!==\s*undefined/.test(src.slice(n.test.start, n.test.end))) fGuarded = n
      else fBare = n
    })
    assert(!!fGuarded,
      '⑤ 🔴 🔴 flow_id 的写入在 `!== undefined` 守卫内（丢了 = 无条件发键；'
      + "而写成真值判 `if (patch.flow_id)` ⇒ 空串发不出去 ⇒ 关不掉流程）")
    assert(!fBare, '⑤ 🔴 没有"无条件写 flow_id"的裸赋值')
  }
  // bootstrap 里的兜底播种必须**同时**受 `!loaded` 与目录非空的守卫
  const bs = /if \(!agentCfg\.value\.loaded && extCatalog\.value\)/.test(src)
  assert(bs, '⑤ 🔴 bootstrap 的播种守卫 = `!loaded && extCatalog.value`（目录为空时播种 = 抹掉停用态）')
  // `|| null` 而不是 `|| []`
  assert(/d\.configurable_external \?\? null/.test(src),
    '⑤ 🔴 目录取的是 `?? null`（写成 `|| []` 会把"看不到"与"平台没有"合并）')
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
    const js = fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : ''
    for (const s of ['configurable_external', 'disabled_skills',
                     'space_disabled', 'pack_gone', 'pack_gone_unknown',
                     // 🆕 批 6「方案」：`scenario_ids` = 新写面的实发键名
                     // （⛔ 不是 `scenarios` —— 那是读面的键，两者都在，但只有前者
                     // 能证明"新那一组真的进了产物"没被 tree-shake 掉）。
                     'scenario_ids', 'scenarios',
                     // 🆕 批 8b「流程」：`flow_id` = 实发键名（写面），`agent-flow` = 单选分组名
                     //（⛔ 别只钉 `flow` —— 那是读面的键；只有实发键能证明"新那一半真的进了产物"）。
                     'flow_id', 'agent-flow',
                     '外部能力包', '方案']) {
      assert(js.includes(s), `⑥ 产物里含 ${s}`)
    }
    // dist 里**不该有**第二个 js 产物（内容哈希换名 ⇒ 旧的那份必须已被清掉）
    const files = fs.existsSync(path.join(dist, 'js')) ? fs.readdirSync(path.join(dist, 'js')) : []
    assert(files.length === 1, `⑥ dist/js 只有 1 个产物（实际 ${files.length}：${files.join(',')}）`)
  }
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
    ["      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「内部能力包」组的一部分（B3：内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「内部能力包」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、内部能力包之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n", ""],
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
  ["M2i 给「方案」组把 `open` 加回来（默认折叠没了，第四组）", "src/components/AgentConfigPanel.vue", [
    ["      <details class=\"cfg-grp\">\n        <summary>\n          方案<span class=\"cfg-n\">",
     "      <details class=\"cfg-grp\" open>\n        <summary>\n          方案<span class=\"cfg-n\">"],
  ], ["③ 🔴 这几组默认**收起**"]],

  /* 🆕 2026-10-02（批 6）·「方案」组的两条**方向**变异 + 一条 store 变异。
     🔴 三条守的是同一个东西的三个面：**`scenario_ids` 是启用表**（勾上才进去）。
     写反的表现是"勾一个 ⟹ 其余全部静默关闭"（详见 ④c 那段注释），
     而这三条分别打它的**发键名**、**勾选态来源**、**守卫**。 */
  ["M2j 「方案」的 toggleScen 照抄 toggleTool 发了停用表键（方向写反）", "src/components/AgentConfigPanel.vue", [
    ["  const cur = app.agentCfg.scenarios.scenarioIds\n"
     + "  const next = isScenOn(id) ? cur.filter(x => x !== id) : [...cur, id]\n"
     + "  app.saveAgentConfig({ scenario_ids: next })",
     "  const off = new Set(app.agentCfg.scenarios.scenarioIds)\n"
     + "  if (isScenOn(id)) off.delete(id)\n"
     + "  else off.add(id)\n"
     + "  app.saveAgentConfig({ disabled_scenarios: [...off].sort() })"],
  ], ["toggleScen 发的是 scenario_ids"]],

  ["M2k 「方案」的勾选态改读目录快照 s.enabled（点了弹回原状）", "src/components/AgentConfigPanel.vue", [
    ["function isScenOn(id) { return app.agentCfg.scenarios.scenarioIds.includes(id) }",
     "function isScenOn(id) { return (app.agentCfg.scenarios.items.find(x => x.id === id) || {}).enabled === true }"],
  ], ["isScenOn 读 agentCfg.scenarios.scenarioIds"]],

  /* 🔴 这条打的是 **store**（不是 `.vue`）：把 `!== undefined` 守卫整个拆掉。
     后果比 `disabled_skills` 那条更狠 —— 那个误发 `[]` 是"全部恢复"，
     这个是"全部关掉"（朝"少给"的方向错），而且**保存还是 200、灯还是绿的**。 */
  ["M2l 拆掉 scenario_ids 的 `!== undefined` 守卫（无条件发键 = 静默关掉全部方案）", "src/stores/app.js", [
    ["    if (patch.scenario_ids !== undefined) {\n"
     + "      agentCfg.value.scenarios = {",
     "    if (true) {\n"
     + "      agentCfg.value.scenarios = {"],
  ], ["scenario_ids 的写入在 `!== undefined` 守卫内"]],

  /* 🔴🔴 这条**复刻线上真发生过的那次白屏**（2026-10-02）：`loadAgentConfig` 把后端那份
     整块透传（键名蛇形），组件读驼峰 ⇒ `scenOnCount` 撞 undefined 抛出去 ⇒
     **整个左栏一个元素都不渲染**，而当时 build / 12 份结构检查 / 463 条变异**全绿**。
     这里写成"把蛇形读成驼峰"是同一件事的等价形态（组件读到的照样是 undefined）。
     ⛔ 别把它改成"删掉 `|| []`"那种温和写法 —— 那不会红，等于把这条变异变成装饰。 */
  ["M2m scenarios 的顶层键不翻译（整块透传的等价形态 ⟹ 左栏整块空白）", "src/stores/app.js", [
    ["            scenarioIds: d.scenarios.scenario_ids || [],\n"
     + "            unknownIds: d.scenarios.unknown_ids || [],",
     "            scenarioIds: d.scenarios.scenarioIds || [],\n"
     + "            unknownIds: d.scenarios.unknownIds || [],"],
  ], ["scenarios 的顶层键在 loadAgentConfig 里**逐个翻译成驼峰"]],

  /* 🆕 2026-10-02（批 8b）·「流程」的五条变异（M2n ~ M2r）。
     🔴 这五条守的是**同一个形态的另一面**：流程是**互斥单选 + 单个串**，
     而上面方案那三条守的是"启用表"。两个坑的形状不同、后果也不同：
       · 方案写反 ⇒ 勾一个、别的全部**静默关掉**（朝"少给"错）
       · 流程写成多选 ⇒ 能同时点亮两条，**只存得下一条**（另一条亮着 = 谎报）
       · 流程漏发空串 ⇒ **关不掉**（点「不启用」刷新又回来了）
     ⇒ 五条分别打它的 分组(`name`) / 发键(`pickFlow`) / 守卫 / 勾选态来源 / 顶层键翻译。
     ⚠️ 每条钉的锚都必须**唯一**（`mutate.js --preflight` 会当场挡下重复锚）——
     `name="agent-flow"` 有**两处**，所以 M2n 钉的是**整行**而不是那个属性。 */
  ["M2n 流程的单选框丢了 `name`（两个 radio 各成一组 ⇒ 能同时选中两条，而只存得下一条）",
    "src/components/AgentConfigPanel.vue", [
      ["<input type=\"radio\" name=\"agent-flow\" :checked=\"!flowOn\" @change=\"pickFlow('')\">",
       "<input type=\"radio\" :checked=\"!flowOn\" @change=\"pickFlow('')\">"],
    ], ['流程的单选框带']],

  ["M2o pickFlow 加了真值短路（空串发不出去 ⇒ 点「不启用流程」刷新又回来了）",
    "src/components/AgentConfigPanel.vue", [
      ["function pickFlow(id) { app.saveAgentConfig({ flow_id: id }) }",
       "function pickFlow(id) { if (!id) return; app.saveAgentConfig({ flow_id: id }) }"],
    ], ['pickFlow 里**不许**有真值短路']],

  ["M2p 拆掉 flow_id 的 `!== undefined` 守卫（无条件发键 = 每次保存都在动流程）",
    "src/stores/app.js", [
      ["    if (patch.flow_id !== undefined) {\n      agentCfg.value.flow = {",
       "    if (true) {\n      agentCfg.value.flow = {"],
    ], ['flow_id 的写入在 `!== undefined` 守卫内']],

  ["M2q 流程的勾选态改读目录快照 f.enabled（点了弹回原状）",
    "src/components/AgentConfigPanel.vue", [
      ["<input type=\"radio\" name=\"agent-flow\" :checked=\"flowOnId === f.id\"",
       "<input type=\"radio\" name=\"agent-flow\" :checked=\"f.enabled === true\""],
    ], ['流程的勾选态**不**读目录快照']],

  ["M2r flow 的顶层键不翻译（整块透传的等价形态 ⟹ 左栏整块空白）",
    "src/stores/app.js", [
      ["            flowId: d.flow.flow_id || '',\n            unknownId: d.flow.unknown_id || null,",
       "            flowId: d.flow.flowId || '',\n            unknownId: d.flow.unknownId || null,"],
    ], ['flow 的顶层键在 loadAgentConfig 里**逐个翻译成驼峰']],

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

  /* 🔴 **2026-09-29 反转**：这条原来是「把 2b 组从「内部能力包」之后挪到之前」—— 而
     那次调整**已经落地**（成了文件的实际内容）⇒ 再原样跑一遍会被 `mutate.js` 判
     「原文一次都没出现」＝**编辑没落地**（⛔ 不是红）。现在改成**反向**：把它挪回
     「内部能力包」之后 ⇒ 只破顺序、不破组数。
     手法：先整块删掉、再重新插到「内部能力包」那组的注释之前 —— 两处编辑**按序累加**
     （`mutate.js:160` 明写「第二处得看见第一处的结果」），所以那块巨型字面量只出现
     一次，⛔ 不必把两个组都抄成字面量。 */
  ["M3 把「外部能力包」组挪回「内部能力包」之后（只破顺序，不破组数）", "src/components/AgentConfigPanel.vue", [
    ["      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「内部能力包」组的一部分（B3：内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「内部能力包」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、内部能力包之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n", ""],
    ["      </details>\n\n      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════",
     "      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「内部能力包」组的一部分（B3：内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「内部能力包」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、内部能力包之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n" + "      </details>\n\n      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════"],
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
    [".filter(c => c !== 'space_disabled')",
     ".filter(c => true)"],
  ], ["排掉 'space_disabled'"]],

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
  ], ["9 个码"]],

  ["M11c 码表缺 pack_gone_unknown", "src/components/AgentConfigPanel.vue", [
    ["  pack_gone_unknown: '读不到平台配置，无法判断它还在不在（取消停用即可清掉这条）',\n",
     ""],
  ], ["9 个码"]],

  /* 🆕 2026-10-01：守 ④b 那条**负断言**（码表里⛔ 不该再有 `egress_unset`）。
     ⚠️ 它是本文件**唯一**一条"把退役的码**加回去**"的变异 —— M11/M11c 走的是反方向
     （删掉一个该在的码）。两个方向都要有人守：只守"缺"的话，一个把旧码留着不删的实现
     全绿，而那句「码表与后端 BLOCKERS 一一对应」已经悄悄变成假话。 */
  ["M2b 码表把 `egress_unset` 加回来（那道闸门已退役）", "src/components/AgentConfigPanel.vue", [
    ["  orphan: '远端已经没有这个工具了',",
     "  egress_unset: '没声明数据出境口径',\n  orphan: '远端已经没有这个工具了',"],
  ], ["不该再有", "egress_unset"]],

  ["M11b 缺码回落成空串", "src/components/AgentConfigPanel.vue", [
    ["EXT_BLOCK_TEXT[c] || c",
     "EXT_BLOCK_TEXT[c] || \"\""],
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

]
