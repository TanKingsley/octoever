/* 「外部工具」屏的能力包编辑面 + 导出/导入 + `skills` 键回环 —— 结构检查。
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = 模板/脚本 AST 结构核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 这条判据守的东西**翻过一次案**（读之前先看这一段）
 *
 * · **2026-09-24（A2 / 步 5）**：用户拍板把能力包编辑面从**本屏**搬到「可用能力」屏。
 *   理由三条（见 `docs/agent-workbench-design.md` §11）：本屏回答"连不连得上"、
 *   能力包回答"模型看得见什么"；读者与排障路径不同；一份配置两个编辑入口 ⇒ 谁最后
 *   保存谁赢，而输的那边**不报错**。⇒ 那批的判据是"ExtView 已无 skills 的 v-for /
 *   已不引用 ExtSkillForm / 载荷**不许**有 `skills` 键"。
 * · **2026-09-29 深夜**：用户「……开关也不该是这里开启啊……何况我们还有单独的外部能力
 *   tab页，这里可以进行是否启用的选择，然后当前的可用能力只用于呈现展示而已啊」
 *   ⇒ **搬回本屏**。于是本文件里**几乎每一条**都反了过来：现在要求"有 skills 的 v-for"、
 *   "引用并 import 了 ExtSkillForm"、"载荷**必须**带回 `skills`"。
 *   ⚠️ 这不是把旧判据删掉，而是**逐条反转 + 留下为什么**：看不到"曾经相反"的人
 *   会在下一次读到时把它再翻回去（§11 那三条理由本身没错，它们只是被"可用能力要
 *   名副其实"这条更重的理由压过去了）。
 *
 * ## 反转之后**没有**变的那两条（别顺手一起翻）
 *
 * 1. 🔴 **`skills` 键仍然不许写成 `skills: []` / 无常回环**：`config_store.save_config`
 *    按**键在不在**分岔（`config_store.py:734-759`）—— 带键=整体替换、缺键=原样保留。
 *    载荷带一个空数组 = 把平台**全部能力包删掉**，而保存返回 200、提示是**绿的**。
 *    反转的是"**要不要**带这个键"，不是"能不能瞎写它的值"。
 * 2. 🆕 🔴 **读不到就不发**（本批新增的不变式）：`GET` 没下发 `skills`（老后端 / 老行程）
 *    时，`fromApi` 记 `null` ⇒ 载荷**缺键** ⇒ 后端"原样保留"。若在那种形状下补一个
 *    `skills: []`，同一份代码会在**新后端上正常、老后端上删库** —— 那种错最难查，
 *    因为它与"后端版本"耦合，而界面上两边的样子**一模一样**。
 *
 * ## 本文件里最贵的三条断言（都不是"代码风格"）
 *
 * 1. ② 那一族：载荷里 `skills` **只能**出现在一个"读到了才带上"的条件展开里。
 *    无条件的 `skills: s.skills || []` 在老配置上就是删库（见上）。
 * 2. ③ 的 `.ext-toggle` 相邻兄弟：CSS 写的是 `.ext-toggle input:checked+span`
 *    —— **相邻**兄弟选择器。span 挪到 input 前面 ⇒ **一条都不匹配**，而 build 全绿；
 *    用户看到的是"开关点了没反应"。
 * 3. ③ 的 `.cap-sec` 门：这一节**直接写平台配置**，它自己的 `v-if` 必须是
 *    `canConfigureExternal`。靠"这个 tab 恰好只给超管看"来保证，等于把闸门
 *    留在比界面更先生效的地方（D25 那个错误的同一形状）。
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

// ── 模板 AST 小工具 ────────────────────────────────────────────────────────
const ELEM = 1, TEXT = 2, EXPR = 4, COMPOUND = 8, IF = 9, FOR = 11, BIND = 7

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
    if (p.type === 7 && p.name === 'bind' && p.arg && p.arg.content === 'class') {
      out.push('<bind>')
    }
  }
  return out.join(' ')
}
function hasClass(node, cls) {
  return staticClass(node).split(/\s+/).includes(cls)
}
/** 一条 `v-for` / `v-if` 的**原文**。🔴 `exp` 常是 COMPOUND_EXPRESSION（无 `.content`），
 *  静态段在 children 里是空对象 ⇒ 只有 `loc.source` 是原文。
 *  🔴 **普通元素上的 `v-if` / `v-for` 是 prop type 7（DIRECTIVE）**，`name` 是 `'if'`/`'for'`
 *     —— ⛔ 不是 type 9/11。9/10/11 是 `<template v-if>` 那种**结构性节点**的类型。
 *     按 9/11 去找的表现是"一条都找不到"，而调用方写的是 `found.length === 0 ⇒ 绿`
 *     ⇒ **一个恒绿的假断言**（本文件第一版就是这么写的，被变异 M2 抓出来）。 */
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

function loadSfc(rel) {
  const src = fs.readFileSync(path.join(ROOT, rel), 'utf8')
  const { descriptor, errors } = sfc.parse(src, { filename: rel })
  assert(errors.length === 0, `${rel}: 模板/SFC 解析无错` + (errors.length ? ' —— ' + errors[0].message : ''))
  return { src, descriptor }
}

/** 把注释**等长填空**（换行保留）⇒ 偏移不变，同一份 AST 的 `start`/`end` 仍可切片。
 *  🔴 判据前必须剥注释：本仓注释里到处引用被判的字符串（`skills: []` / `pendingNewSkill`
 *     / `canConfigureExternal`），不剥就是满分自欺。 */
function blankComments(text, comments) {
  let out = text
  for (const r of [...(comments || [])].sort((a, b) => b.start - a.start)) {
    out = out.slice(0, r.start) + text.slice(r.start, r.end).replace(/[^\n]/g, ' ') + out.slice(r.end)
  }
  return out
}
/** 剥模板里的 HTML 注释（模板那侧没有 babel 的 comments 表）。 */
function stripHtmlComments(s) { return s.replace(/<!--[\s\S]*?-->/g, '') }

/** 递归遍历一个 babel AST（⛔ 不碰 loc/start/end，那几个键会把遍历放大成 O(3N)）。 */
function walkJs(n, fn) {
  if (!n || typeof n !== 'object') return
  if (Array.isArray(n)) return n.forEach(x => walkJs(x, fn))
  fn(n)
  for (const k of Object.keys(n)) {
    if (k === 'loc' || k === 'start' || k === 'end') continue
    walkJs(n[k], fn)
  }
}

// ══ ① ExtView：能力包编辑面必须**在本屏**（2026-09-29 反转 A2）═══════════════
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const tpl = stripHtmlComments(descriptor.template.content || '')

  let allFor = 0, skillFor = []
  walk(ast, n => {
    const s = dirSource(n, 'for')
    if (s === null) return
    allFor++
    if (/\bskills\b/.test(s)) skillFor.push(s)
  })
  // 🔴 **阳性对照**：这一屏本来就有别的 `v-for`（服务 / 请求头 / 工具行）。一条都取不到
  //    = 提取器坏了，那时下面那条"有遍历 skills 的 v-for"是**恒红**的假断言
  //    （红得毫无信息 —— 与恒绿一样难查）。
  assert(allFor >= 2, `① 提取器真的取到了 v-for（本屏共 ${allFor} 条）`)
  assert(skillFor.length >= 1,
    `① 🔴 ExtView 模板里有遍历 skills 的 v-for（找到 ${skillFor.length} 条：${skillFor.join(' / ') || '无'}）`)
  // 反转之二：弹窗必须真的挂在本屏（只 import 不挂 = 点了没反应）
  assert(/<ExtSkillForm/.test(tpl) && /import ExtSkillForm from/.test(src),
    '① 🔴 ExtView **挂载并 import 了** ExtSkillForm（能力包编辑弹窗的家在这里）')

  /* 🔴 跨屏通道**必须拆干净**。判据用 **AST 赋值**，⛔ 不是 `src.includes('pendingNewSkill')`
     —— 本文件里还留着一段说明"这条通道已拆"的注释，拿全文匹配去判会**恒红**。 */
  const sf = sfc.compileScript(descriptor, { id: 'x' }).content
  const jsAst = parser.parse(sf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const assigns = []
  walkJs(jsAst, n => {
    if (n.type !== 'AssignmentExpression') return
    const L = n.left
    if (L && L.type === 'MemberExpression' && L.property
      && (L.property.name === 'pendingNewSkill' || L.property.name === 'activeTab')) {
      assigns.push(L.property.name)
    }
  })
  assert(!assigns.includes('pendingNewSkill'),
    '① 🔴 ExtView 不再写 `app.pendingNewSkill`（跨屏跳转通道已随搬家一起拆掉）')
  assert(!assigns.includes('activeTab'),
    '① 🔴 ExtView 也不再切别人的屏（`app.activeTab = …`）—— 目的地就是本屏')
  assert(!/function newSkillFor\s*\(/.test(blankComments(sf, jsAst.comments)),
    '① `newSkillFor` 那个跨屏出口函数已删（留着就是一个没人调的死函数）')

  // 两个开表单的入口都要在：每行裸工具一个（预填工具名）+ 服务块抬头一个（不预填）
  assert(/@click="newSkill\(s\.id, t\.name\)"/.test(tpl),
    '① 每行裸工具的「新建能力包」开着**本屏**的表单（并预填那个远端工具名）')
  assert(/@click="newSkill\(s\.id, ''\)"/.test(tpl),
    '① 服务块抬头也有一个「新建能力包」（不预填工具名 —— 一个服务可以有多个工具）')

  /* 🆕 管理面该回答的那几个问题，行上都要看得见（都是"搬到本屏"之后才有的）：
     · 装配名 `tool_name` = "模型叫不出来这个名字"的答案（后端下发，唯一实现 `tool_name`）；
     · 孤儿标 = "我的能力包怎么不见了"；
     · 四个控件 = 启用 / 编辑 / 删除（两击）/ 导出勾选 —— 一个不许少。 */
  assert(/\{\{\s*sk\.tool_name/.test(tpl),
    '① 🔴 行上渲染了**装配名** `sk.tool_name`（后端 `config_for_api` 下发）—— '
    + '⛔ 前端绝不自己拼 `mcp__${sid}__${skid}`：名字不可反解，拼错了没有任何红灯')
  assert(/\bisOrphan\(/.test(tpl) && /function isOrphan\s*\(/.test(sf) && /orphans\.value = d\.orphans/.test(sf),
    '① 🔴 孤儿信号接上了（`d.orphans` → `isOrphan()` → 行上的标）—— '
    + '「我的能力包怎么不见了」只有这一屏能自助查到')
  assert(/function hasRules\s*\(/.test(sf) && /function hasPost\s*\(/.test(sf) && /function dupHint\s*\(/.test(sf),
    '① 旗标判据（规矩 / 收尾 / 同工具多包提示）都在本屏脚本里')
}

// ══ ② `skills` 键：**读得到才回环**（本批最贵的一条）════════════════════════
{
  const { descriptor } = loadSfc('src/views/ExtView.vue')
  const sf = sfc.compileScript(descriptor, { id: 'x' }).content
  const jsAst = parser.parse(sf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const code = blankComments(sf, jsAst.comments)
  /* 🔴 先**定位 PUT 的那一份载荷**，别拿"文件里第一处 `body`"当它：
     `probe()` 也有一个 `body: {id,url,headers,tools}`，它排在 `save()` 前面。
     判据用 `internal_host_allowlist` —— 只有平台级 PUT 载荷有这个键。 */
  const putBodies = []        // 含 internal_host_allowlist 的对象字面量
  const servers = []          // 所有 `servers:` 的属性节点
  let payloadObj = null       // 🔴 载荷里那个 map 回调返回的对象字面量 —— ② 后半段要它的**源码切片**
  walkJs(jsAst, n => {
    if (n.type === 'ObjectExpression') {
      const names = n.properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name)
      if (names.includes('internal_host_allowlist')) putBodies.push(n)
    }
    if (n.type === 'ObjectProperty' && n.key && n.key.name === 'servers') servers.push(n)
  })

  assert(putBodies.length === 1, `② 找到唯一一处平台级 PUT 载荷（找到 ${putBodies.length}）`)
  // 🔴 `servers` 这个键在本文件里有 3 处（`cfg` 初始化 / `fromApi` 的返回 / PUT 载荷），
  //    ⇒ 只认**PUT 载荷里那一个**。取"文件里第一处"会拿 `cfg` 的初始化去断言，恒绿。
  const putServers = putBodies.length
    ? putBodies[0].properties.filter(p => p.type === 'ObjectProperty' && p.key.name === 'servers')
    : []
  assert(putServers.length === 1, `② PUT 载荷里唯一一处 servers（找到 ${putServers.length}）`)
  if (putServers.length === 1) {
    // `servers: cfg.value.servers.map(s => ({...}))` ⇒ 取那个**箭头函数返回的对象字面量**
    let obj = null
    walkJs(putServers[0].value, n => {
      if (n.type === 'ArrowFunctionExpression' && n.body && n.body.type === 'ObjectExpression') obj = n.body
      if (n.type === 'ArrowFunctionExpression' && n.body && n.body.type === 'ParenthesizedExpression') {
        obj = n.body.expression
      }
    })
    assert(!!obj, '② servers 载荷里有一个返回对象字面量的 map 回调')
    payloadObj = obj
    if (obj) {
      const keys = obj.properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name)
      assert(keys.includes('tools') && keys.includes('transport'),
        `② 🔴 save() 的服务条目**仍带** tools 与 transport（缺 tools = 静默清空工具勾选；`
        + `缺 transport = 后端按 http 读一条 stdio 服务）`
        + `（实际键：${keys.join(',')}）`)
      /* 🆕 2026-09-30（stdio 批）：凭据那一格改成**按传输条件展开** ——
         http 发 `headers`、stdio 发 `env`（交叉字段会被后端 `validate` 400 挡下**整份**配置）。
         🔴 判据跟着改成"**两个分支都得在**，且各带自己那一侧的键"，⛔ 不是"有 headers 就行"：
         只剩一个分支的形态是**另一种传输的凭据被静默清空**（保存返回 200、提示是绿的）。 */
      const spreads = obj.properties.filter(p => {
        if (p.type !== 'SpreadElement' || !p.argument) return false
        const a = p.argument
        return a.type === 'ConditionalExpression'
          && a.consequent && a.consequent.type === 'ObjectExpression'
          && a.alternate && a.alternate.type === 'ObjectExpression'
      }).map(p => [
        p.argument.consequent.properties.map(q => q.key && q.key.name),
        p.argument.alternate.properties.map(q => q.key && q.key.name),
      ])
      const credBranch = spreads.filter(([c, a]) =>
        (c.includes('headers') && a.includes('env')) || (c.includes('env') && a.includes('headers')))
      // ⚠️ 下面这几条文案里**不许出现反引号**：它们本身就在模板串里，一个反引号
      //    会把模板**提前闭合**（与 `crawl.css` 注释 `*/` 那次同一个教训）。
      assert(credBranch.length === 1,
        '② 🔴 凭据那一格走同一个"按传输条件展开"（http 一侧 headers / stdio 一侧 env），两个分支都在'
        + `（实得 ${JSON.stringify(spreads)}）`)
      if (credBranch.length === 1) {
        const stdioKeys = (credBranch[0][0].includes('env') ? credBranch[0][0] : credBranch[0][1])
        const httpKeys = (stdioKeys === credBranch[0][0]) ? credBranch[0][1] : credBranch[0][0]
        assert(stdioKeys.includes('command') && !stdioKeys.includes('url')
               && httpKeys.includes('url') && !httpKeys.includes('command'),
          '② 🔴 两条分支**各发各的连接字段**（stdio: command/args/cwd/env · http: url/headers）'
          + ' —— 交叉字段一个都不能发：后端 validate 会因此 400 掉**整份**配置'
          + `（实得 stdio=${stdioKeys.join(',')} / http=${httpKeys.join(',')}）`)
      }
      /* 🔴 无条件的 `skills` 属性**就是删库那条路**（`skills: s.skills || []` 在老后端上
         必然发出一个空数组）。所以这一格只认条件展开。 */
      assert(!keys.includes('skills'),
        `② 🔴 save() 的服务条目里**没有**无条件的 skills 属性（实际键：${keys.join(',')}）`)
      const skSpread = obj.properties.filter(p => {
        if (p.type !== 'SpreadElement' || !p.argument) return false
        const a = p.argument
        return a.type === 'ConditionalExpression'
          && /Array\.isArray\(s\.skills\)/.test(sf.slice(a.test.start, a.test.end))
          && a.consequent && a.consequent.type === 'ObjectExpression'
          && a.consequent.properties.some(q => q.type === 'ObjectProperty' && q.key.name === 'skills')
          && a.alternate && a.alternate.type === 'ObjectExpression'
          && a.alternate.properties.length === 0
      })
      assert(skSpread.length === 1,
        `② 🔴 \`skills\` 只出现在一个"**读到了才带上**"的条件展开里：`
        + `\`...(Array.isArray(s.skills) ? { skills: s.skills } : {})\`（实得 ${skSpread.length} 处）`
        + ' —— 缺键=后端原样保留（`config_store.py:734-759` 按**键在不在**分岔）')
    }
  }
  if (putBodies.length) {
    const keys = putBodies[0].properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name)
    assert(!keys.includes('skills'), `② PUT 载荷顶层不含 skills（实际：${keys.join(',')}）`)
    assert(keys.includes('servers'), `② PUT 载荷顶层带 servers（实际：${keys.join(',')}）`)
  }
  /* 🔴 读侧的三态：`Array.isArray(...) ? ... : null`。写成 `s.skills || []` 就是把
     "后端这次没下发"渲染成"这个服务没有能力包"，而那一次保存会**把它们删光**。 */
  assert(/skills: Array\.isArray\(s\.skills\) \? s\.skills : null,/.test(code),
    '② 🔴 `fromApi` 里 skills 是**三态**（`Array.isArray(s.skills) ? s.skills : null`）'
    + ' —— ⛔ 不许写 `s.skills || []`：那会把"没读到"变成"没有"，保存时静默删光')
  /* 🔴 `skills: []` **不许出现在 PUT 载荷里** —— 那是"把平台全部能力包删掉"的载荷，
     而保存返回 200、提示是**绿的**。
     ⚠️ 但全文里**允许恰好一处**：`newServer()` 的默认值。它描述的是"这个服务还没保存过、
     当然一个包都没有"，那是**事实**（`null` 才是"没读到"）。
     ⛔ 别把那一处也一并禁掉：新加的服务若默认 `null`，本屏会落进降级态、
     「新建能力包」按钮被禁用 —— 管理员得先保存一次才能给新服务建包。
     🔴 判据落在**载荷那段源码切片**上（⛔ 不是全文）：全文匹配会被 `newServer` 那一处
     判红，而它恰恰是正确的 —— 这就是"锚要落在被测的那一行上"。 */
  const inPayload = !!payloadObj && code.slice(payloadObj.start, payloadObj.end).includes('skills: []')
  const empties = (code.match(/skills:\s*\[\s*\]/g) || []).length
  assert(!inPayload && empties <= 1,
    `② 🔴 PUT 载荷里**没有** \`skills: []\`（载荷里${inPayload ? '有' : '没有'}；`
    + `全文 ${empties} 处，只允许 \`newServer()\` 那个默认值）—— `
    + '它是"把平台全部能力包删掉"的载荷，而保存返回 200、提示是绿的')
  assert(!/skills:\s*s\.skills\s*\}\s*\|\|/.test(code),
    '② 🔴 脚本里也没有 `skills: s.skills || …` 这种"缺了就当空"的写法（同上：老后端上删库）')
}

// ══ ③ ExtView：能力包节的 class 挂在预期的层级 + 开关的 span 是 input 的紧邻后继 ══
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const tpl = stripHtmlComments(descriptor.template.content || '')
  const pm = parentMap(ast)

  let root = null, capSec = null
  walk(ast, n => {
    if (n.type === ELEM && hasClass(n, 'ext-view')) root = root || n
    if (n.type === ELEM && hasClass(n, 'cap-sec')) capSec = n
  })
  assert(!!root, '③ ExtView 根元素带 .ext-view')
  assert(!!capSec, '③ 找到 .cap-sec 节（导出 / 导入）')
  // 🔴 CSS 写的是 `.ext-view .cap-sec`（**后代**）⇒ 挂错层（比如挂到某个 `v-else`
  //    的结构节点外面、或挂进某张 `.ext-card` 之外的 wrapper）就不匹配。逐级向上确认。
  let anc = capSec, underRoot = false
  while (anc && pm.has(anc)) {
    anc = pm.get(anc)
    if (anc === root) { underRoot = true; break }
  }
  assert(underRoot, '③ .cap-sec 是 .ext-view 的后代（CSS 用的是后代选择器 `.ext-view .cap-sec`）')

  // 门：能力包节**自己那一行**必须挂在 canConfigureExternal 上（超管专属）。
  // 🔴 判据取 `.cap-sec` 那个元素的 `v-if` **原文**，⛔ 不是 `test(src)` ——
  //    `canConfigureExternal` 在本文件里另有出处（注释、别的节），拿全文匹配去断言的话
  //    把这一节的门改成 `moduleOn` **照样绿**（这正是「锚要落在被测的那一行上」）。
  const capIf = capSec ? dirSource(capSec, 'if') : null
  assert(capIf !== null, '③ .cap-sec 上有 v-if（提取器取到了它）')
  assert(!!capIf && /canConfigureExternal/.test(capIf),
    `③ 🔴 .cap-sec 自己的门是 canConfigureExternal（实际：${capIf || '(无)'}）—— `
    + '这一节直接写平台配置，它的门不该由"这个 tab 恰好只给超管看"来保证')

  // 🔴 `.ext-toggle input:checked+span` 是**相邻兄弟**选择器 —— span 必须是 input 的
  //    紧邻后继元素。写反了**一条都不匹配**，而 build 全绿（本仓踩过同款）；
  //    症状是"开关点了没反应"。
  let toggles = 0, bad = []
  walk(ast, n => {
    if (n.type !== ELEM || n.tag !== 'label' || !hasClass(n, 'ext-toggle')) return
    toggles++
    const els = (n.children || []).filter(c => c.type === ELEM)
    const iIn = els.findIndex(c => c.tag === 'input')
    if (iIn < 0 || !(els[iIn + 1] && els[iIn + 1].tag === 'span')) {
      bad.push(els.map(c => c.tag).join('>'))
    }
  })
  // 平台总开关 / 每服务一个 / 每工具一个 / 每能力包一个 ⇒ 本屏 4 类都在。
  assert(toggles >= 4, `③ ExtView 里有 .ext-toggle（找到 ${toggles}，含能力包行里那一个）`)
  assert(bad.length === 0, `③ 🔴 每个 .ext-toggle 的 span 都紧跟在 input 之后（坏 ${bad.length} 个：${bad.join(' / ')}）`)

  // 导入判决表两段（预演 / 真导入）都在，且导出/导入端点真的接了
  assert(/cap-imp-row/.test(tpl) && /doImport\(true\)/.test(src) && /doImport\(false\)/.test(src),
    '③ 导入有「预演 → 确认」两步（发错文件是不可逆的，这几行买的就是那一次后悔药）')
  assert(/skills\/export/.test(src) && /skills\/import/.test(src),
    '③ ExtView 接了导出/导入端点')
  // 四个控件一个不少（原来住在「可用能力」屏的行尾，随管理面一起搬过来）
  assert(/v-model="sk\.enabled"/.test(tpl) && /editSkill\(s\.id, sk\)/.test(tpl)
    && /delSkill\(s\.id, sk\)/.test(tpl) && /togglePick\(s\.id, sk\.id\)/.test(tpl),
    '③ 能力包行上四个控件齐全：启用开关 / 编辑 / 删除（两击）/ 导出勾选')
  assert(/armed === 'skill:' \+ s\.id \+ ':' \+ sk\.id/.test(tpl),
    '③ 删除的两击武装键是 `skill:<服务id>:<包id>`（同屏多服务常有同名包，只按包 id 会串）')
}

// ══ ④ 构建产物：新端点真的进了包 + index.html 指向的文件真的在 ══════════════
{
  const dist = path.join(REPO, 'src/octoever/static/agent-dist')
  const html = fs.readFileSync(path.join(dist, 'index.html'), 'utf8')
  const m = html.match(/js\/(index\.[A-Za-z0-9_-]+\.js)/)
  assert(!!m, '④ index.html 指向一个带内容哈希的 js')
  if (m) {
    const p = path.join(dist, 'js', m[1])
    assert(fs.existsSync(p), `④ index.html 指的 ${m[1]} 真的存在（hash 与产物一致）`)
    // 🔴 先判存在再读：直接读不存在的文件会**抛栈**，于是"红了"但一条 ❌ 都没有
    //    （变异 M8 实测：看着像失败，其实只是崩了，下一句断言永远不跑）。
    const js = fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : ''
    /* ⚠️ 指纹必须挑**构建后逐字保留**的静态 class 字面量：函数名会被压缩改名。
       🆕 2026-09-29 反转批：`pendingNewSkill` 那个跨屏标记**已经不存在了**（通道拆了），
       换成 `ext-sk-hd` —— 它是本批新加的能力包块抬头，⛔ 忘了 `npm run build` 时
       旧产物里没有它，这一条当场红。 */
    for (const s of ['/api/v1/admin/mcp-ext/skills/export',
                     '/api/v1/admin/mcp-ext/skills/import',
                     '/api/v1/admin/mcp-ext/skills/test',
                     'ext-sk-hd',
                     // 🆕 2026-09-30 收纳批：三块折叠面板的类名。源码改了没 `npm run build`
                     //    时，这一条是唯一会红的地方（屏上仍是旧的常显长文案，而结构断言全绿）。
                     'ext-fold']) {
      assert(js.includes(s), `④ 产物里含 ${s}`)
    }
    assert(!js.includes('pendingNewSkill'),
      '④ 🔴 产物里**没有** `pendingNewSkill` ⇒ 跨屏通道真的从源码里删掉并重建过'
      + '（忘了 build 的话旧产物里那个字符串还在）')
  }
}

// ══ ⑤ store：`pendingNewSkill` 必须**彻底消失**（反转：它曾经必须被 return）═════
// pinia 的 setup store 是"不 return = 不存在"——`ref` 建了、组件里也能读，
// 但读到的永远是 `undefined`，而**不报错**。**这条今天反过来用**：通道拆掉之后，
// 留着那个 `ref` 与那句 return 就是留着一个"以后可以再跨屏跳"的钩子，
// 而下一个人会以为它是接线好的。
{
  const src = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
  const ast = parser.parse(src, { sourceType: 'module' })
  const returned = []
  walkJs(ast, n => {
    if (n.type === 'ReturnStatement' && n.argument && n.argument.type === 'ObjectExpression') {
      returned.push(...n.argument.properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name))
    }
  })
  // 🔴 阳性对照：store 的 return 里当然有别的键。一条都取不到 = 提取器坏了，
  //    那时"没有 pendingNewSkill"是**恒绿**的假断言。
  assert(returned.includes('tools') && returned.includes('activeTab'),
    `⑤ 提取器真的取到了 store 的返回表（${returned.length} 个键）`)
  assert(!returned.includes('pendingNewSkill'),
    '⑤ 🔴 store 不再 return `pendingNewSkill`（跨屏通道已拆 —— 留着它就是留一个没人调的钩子）')
  assert(!/const pendingNewSkill\s*=/.test(blankComments(src, ast.comments)),
    '⑤ 🔴 store 里连那个 `ref` 声明都没有了（只删 return 不删声明 = 一个死变量）')
}

// ══ ⑥ 「两道闸门」的自述 + 批量建包 + 灰按钮说原因 + 探针失败回显 argv ════════
// 起因（用户原话）：「为啥我添加了 cnstock 这个外部工具，无法实时在可用工具里面进行
// 使用呢？」—— 装配其实要**三件事**（勾启用 + 表态口径 + **有一个启用中的能力包**），
// 而本屏过去只讲了前两件 ⇒ 管理员把两道都做全，模型那边却**什么都没有**，且不报错。
// 同批还修了三处"界面不说实话"：口径下拉没有可见标签、灰按钮不说差哪一格、
// 探针失败时不回显实际起的 argv。
{
  const { descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const tpl = stripHtmlComments(descriptor.template.content || '')
  const sf = sfc.compileScript(descriptor, { id: 'x' }).content
  const jsAst = parser.parse(sf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const code = blankComments(sf, jsAst.comments)
  const fnSrc = (name) => {
    let out = ''
    walkJs(jsAst, n => {
      if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) out = code.slice(n.start, n.end)
    })
    return out
  }

  /* (a) 🔴 「数据出境口径」这七个字必须在**屏上看得见**，且紧挨着那个下拉。
     它过去是一个裸的「（未表态，不装配）」下拉 —— 管理员在屏上根本找不到"数据出境口径"
     （用户原话：「没看懂，哪里有什么"数据出境口径啊"」）。 */
  const prevEl = new Map()
  walk(ast, n => {
    const kids = (n.children || []).filter(c => c.type === ELEM)
    kids.forEach((c, i) => { if (i > 0) prevEl.set(c, kids[i - 1]) })
  })
  let egressSelects = 0, egressLabeled = 0
  walk(ast, n => {
    if (n.type !== ELEM || n.tag !== 'select') return
    const vm = (n.props || []).find(p => p.type === 7 && p.name === 'model')
    if (!vm || !vm.loc || !/t\.data_egress/.test(vm.loc.source)) return
    egressSelects++
    const prev = prevEl.get(n)
    const txt = prev ? (prev.children || []).filter(c => c.type === TEXT).map(c => c.content).join('') : ''
    if (txt.includes('数据出境口径')) egressLabeled++
  })
  assert(egressSelects === 1, `⑥ 提取器取到了口径那一格的下拉（${egressSelects} 处）`)
  assert(egressLabeled === 1,
    '⑥ 🔴 「数据出境口径」有**可见标签**、且是那个下拉的紧邻前驱元素'
    + `（带标签的 ${egressLabeled}/${egressSelects}）—— 裸下拉 = 管理员找不到这几个字`)

  /* (b) 两条判据各一个函数，且横幅的 `v-if` 同时引用 —— ⛔ 判据不许写进模板。 */
  assert(/function missingEgress\s*\(/.test(code) && /function packGap\s*\(/.test(code),
    '⑥ 两条诊断判据（勾了启用却没口径 / 有工具却一个包都没有）收在函数里')
  assert(/Array\.isArray\(s\.skills\)/.test(fnSrc('packGap')),
    '⑥ 🔴 `packGap` 有**三态守卫**（`null` = 这次没读到 ⇒ 什么都不说）—— '
    + '在"没读到"的服务上报警就是对管理员说假话，正是本批要消灭的那类 bug')
  let bannerIf = ''
  walk(ast, n => {
    if (n.type === ELEM && hasClass(n, 'chat-banner') && hasClass(n, 'warn')) {
      const s = dirSource(n, 'if') || ''
      if (/missingEgress|packGap/.test(s)) bannerIf = s
    }
  })
  assert(!!bannerIf, '⑥ 找到那条红字横幅（提取器取到了它的 v-if）')
  assert(/missingEgress/.test(bannerIf) && /packGap/.test(bannerIf),
    `⑥ 🔴 横幅的 v-if 同时引用两条判据（实际：${bannerIf || '(无)'}）—— `
    + '少一条就会出现"只做完第一道、屏上却什么都不说"')

  /* (c) 批量建包：只是**草稿**（写库仍走 `save()`），但有四条性质必须钉住。 */
  const dp = fnSrc('draftPacks')
  assert(!!dp, '⑥ 找到 `draftPacks`（批量建包的唯一实现）')
  assert(/Array\.isArray\(s\.skills\)/.test(dp), '⑥ 🔴 批量建包同样有**三态守卫**（"没读到"时不动手）')
  assert(/id:\s*t\.name/.test(dp),
    '⑥ 🔴 草稿包的 `id` 逐字等于远端工具名 —— 后端合成包（`_skills_from_tools`）用的就是这个命名，'
    + '装配名 `mcp__服务__包` 由它拼出（Trace / 成本 / 审计里的名字才不会两样）')
  assert(/enabled:\s*true/.test(dp),
    '⑥ 🔴 批量建出来的包默认**启用** —— 生成一个停用中的包等于把第三道闸门原地装回去：'
    + '管理员点完按钮，模型那边还是空的')
  assert(/x\.tool === t\.name/.test(fnSrc('draftableTools')),
    '⑥ 🔴 批量建包跳过**已经有包**的工具（不去重 = 同一个 tool 挂两个包，装配名撞车）')
  assert(/draftPacks\(s\)/.test(tpl) && /draftableTools\(s\)\.length/.test(tpl),
    '⑥ 横幅里的批量按钮真的接上了（并显示这次能建几个）')

  /* (d) 🔴 灰按钮自己说差哪一格。判据与 `canSubmit` **同源**（`_missing`）——
     两处各写一份的形态是"界面说 A 没填、判据其实卡在 B"，而用户只能问"是什么没填写"。 */
  const formSfc = loadSfc('src/components/ExtSkillForm.vue')
  const fsf = sfc.compileScript(formSfc.descriptor, { id: 'y' }).content
  const fAst = parser.parse(fsf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const fcode = blankComments(fsf, fAst.comments)
  assert(/const form = ref\(/.test(fcode), '⑥ ExtSkillForm 的脚本真的被读进来了（阳性对照）')
  assert(/const _missing = computed\(/.test(fcode)
    && /const canSubmit = computed\(\(\) => _missing\.value === ''\)/.test(fcode),
    '⑥ 🔴 灰不灰由 `_missing` **一个判据**派生（⛔ 不是谓词在 `canSubmit`、文案在别处各写一份）')
  const hi = fcode.indexOf('const submitHint')
  const pairs = [...(hi < 0 ? '' : fcode.slice(hi, hi + 700))
    .matchAll(/\b(id|toolFree|tool):\s*'([^']*)'/g)].map(m => [m[1], m[2]])
  assert(pairs.map(p => p[0]).sort().join(',') === 'id,tool,toolFree',
    `⑥ 🔴 灰按钮的"还差哪一格"三档都在（实际 ${pairs.map(p => p[0]).join(',') || '无'}）`)
  assert(pairs.length === 3 && pairs.every(p => p[1].length > 0),
    '⑥ 🔴 三档文案都不为空 —— 空白档 = 按钮点不动而屏上什么都不说，等于没修')
  assert(/v-if="submitHint"/.test(stripHtmlComments(formSfc.descriptor.template.content || '')),
    '⑥ 🔴 那句话真的渲染在页脚上（只算不算 = 一个没人看的字符串）')

  /* (d2) 🔴🔴 新建档的三个默认值（2026-09-30 用户报障「为啥我选择了数据出境口径，但是
     新建能力包时，还是没有默认填充对应能力包 id 呢……这样导致我完全用不了啊」）。
     三条各自都是"多一步才用得上"的隐形门槛，而且**互相耦合**：草稿的 `id` 一预填，
     `isNew` 的判据就翻成"编辑档" ⇒ ID 框当场 `:disabled`（那一档连打都打不进去）。 */
  assert(!/\bid:\s*tool\b/.test(fnSrc('newSkill')),
    '⑥ 🔴 `ExtView.newSkill()` 的草稿**不许**预填 `id` —— 那边的 `id` 是 `ExtSkillForm.isNew` '
    + '的判据（非空 = 已存在的包），一预填就被判成"编辑档"、ID 框被禁用；'
    + '"默认填充"由 `ExtSkillForm._init()` 现填')
  assert(/const isNew = computed\(\(\) => !props\.skill \|\| !props\.skill\.id\)/.test(fcode),
    '⑥ 🔴🔴 `isNew` 由"**这个包还没有 id**"派生 —— 新建时父组件传的正是一份**空草稿**，'
    + '拿"传没传对象"当判据 ⇒ 从工具行点「新建能力包」会被判成"编辑"、ID 框禁用、'
    + '「确定」永远灰（用户那句"完全用不了"的原文现场）')
  assert(/id: s\.id \|\| \(isNew\.value \? \(s\.tool \|\| ''\) : ''\)/.test(fcode),
    '⑥ 🔴 新建档的 ID 默认 = **远端工具名**（与 `draftPacks`、后端 `_skills_from_tools` '
    + '同一条命名）—— 不预填就是让管理员先自己编一个名字才能点动「确定」，而它建完就改不了')
  /* ⚠️ 判据必须把**那个"只在框还空着"的守卫**一起钉住：只匹配 `form.value.id = n`
     的话，把条件改成恒假（改写不可达）或改成无条件覆盖，断言照样绿 —— 本批 M23
     第一次就是"没红"这么来的（`false-green-test-traps` 里"断言只认赋值在不在、
     不认它什么时候发生"那一类）。 */
  assert(/watch\(\(\) => form\.value\.tool,[\s\S]{0,260}?!form\.value\.id\.trim\(\)\) form\.value\.id = n/.test(fcode),
    '⑥ 🔴 服务块抬头那颗「新建能力包」在选中工具时补 ID，且**只在框还空着**时补'
    + '（不覆盖用户已经打进去的字 —— ID 建完就改不了）')
  assert(/enabled: isNew\.value \? true/.test(fcode),
    '⑥ 🔴🔴 新建档的能力包默认**启用** —— 原来的 `props.skill ? … : false` 在新建时走的也是'
    + '"原样带回"那一支、恒为 `false` ⇒ 每个新建的包都是停用的，保存后模型那边照样看不到它'
    + '（`loader` 的 `skill_off`，第三道隐形闸门）')
  const nph = fnSrc('newPackHint')
  assert(/:title="newPackHint\(s, t\.name\)"/.test(tpl)
    && /skills === null\) return/.test(nph) && /some\(x => x\.tool === name\)/.test(nph),
    '⑥ 🔴 工具行那颗按钮的 title 由**一个判据**派生，且含"新包默认 ID 会撞上已有包"那一档 —— '
    + '新包 ID 默认 = 工具名，而 `onSkillSave` 是**按 id 替换**（`findIndex` + `splice`）'
    + '⇒ 不警告就会把那个已有包整份换成空白值，而保存提示是绿的')

  /* (e) 🔴 探针**失败**分支也要回显这次实际起的 argv。
     ⛔ 判据落在**失败分支的源码切片**上，不是整个文件：成功分支本来就有它，
     整文件匹配是**假绿**（`false-green-test-traps` 第 11/25 条同一形状）。 */
  assert(/function stdioLine\s*\(/.test(code), '⑥ 找到 `stdioLine`（失败/成功两个分支共用的那一份）')
  let failBranch = ''
  walkJs(jsAst, n => {
    if (n.type !== 'IfStatement' || !n.test) return
    if (!/!\s*d\.ok/.test(code.slice(n.test.start, n.test.end))) return
    if (n.consequent && n.consequent.type === 'BlockStatement') {
      failBranch = code.slice(n.consequent.start, n.consequent.end)
    }
  })
  assert(!!failBranch, '⑥ 找到探针的失败分支（提取器取到了它）')
  assert(/stdioLine\(d\)/.test(failBranch),
    '⑥ 🔴 探针**失败**时也回显这次实际起的 argv —— '
    + '`FileNotFoundError` 的两个来源（命令不在 PATH / 工作目录不存在）只能靠它区分')
}

// ══ ⑦ 「外部工具」屏的**纯收纳**批（2026-09-30，PRD 第 1 批）══════════════════════
// 这一批**只改显隐**：`skills` 载荷形状没动、后端没动、`v-model` 一个字没动
// ⇒ 判据几乎全部落在"哪一段文字 / 哪一个控件住在哪一层"上。三条最值钱的不变式：
//   ① **折叠面板必须是真 `<details>` 且不带 `open`**：CSS 那三条是子选择器
//      （`.ext-fold>summary`），class 挂错一层就**静默不匹配而 build 全绿**（同
//      `.proc` / `.cfg-grp` 踩过的坑）；"默认收起"= 不写 `open`，⛔ 不引入 JS 状态。
//   ② **收的是"依据"、不是"结论"**：顶部那一行仍要能独立决定"这个开关按不按"；
//      跳闸徽章留在标题行上（故障态不许跟着面板一起藏）；STDIO 那句"会在**本平台
//      服务器上**跑第三方代码"留在常显行里，进折叠的是 `ps` / 别写进参数这类细节。
//   ③ **浮层复用** `.ext-sk-mask` / `.ext-sk-modal`（PRD §1⑨：⛔ 本屏不许有第二套遮罩）。
{
  const { descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const pm = parentMap(ast)
  const sf = sfc.compileScript(descriptor, { id: 'z' }).content
  const jsAst = parser.parse(sf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const code = blankComments(sf, jsAst.comments)
  const declSrc = (name) => {
    let out = ''
    walkJs(jsAst, n => {
      if (n.type === 'VariableDeclarator' && n.id && n.id.name === name) out = code.slice(n.start, n.end)
    })
    return out
  }
  const fnSrc = (name) => {
    let out = ''
    walkJs(jsAst, n => {
      if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) out = code.slice(n.start, n.end)
    })
    return out
  }
  /* 一个元素的**可见文本**（静态文本 + `{{ }}`）。折叠"收了什么"只能这样判 ——
     ⛔ 别去全文 `test(src)`：同一句话在本文件里另有出处（注释、别的节），全文匹配
     把某处删掉**照样绿**（「锚要落在被测的那一行上」）。 */
  const textOf = (n) => {
    const out = []
    walk(n, c => {
      if (c.type === TEXT || c.type === 5) out.push(c.content || '')
      else if (c.type === EXPR) out.push(String((c.content && c.content.content) || ''))
    })
    return out.join('')
  }
  const hasFoldAncestor = (n) => {
    let cur = n
    while (pm.has(cur)) {
      cur = pm.get(cur)
      if (cur.type === ELEM && hasClass(cur, 'ext-fold')) return true
    }
    return false
  }

  /* (a) 三块折叠面板：数量 + 是 `<details>` + 不带 `open`。 */
  const folds = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-fold')) folds.push(n) })
  assert(folds.length === 3,
    `⑦ 三块折叠面板都在（白名单 / 运行态 / STDIO 高级配置，实得 ${folds.length}）—— `
    + '数量同时是这一节的阳性对照：一块都取不到时下面几条会**假绿**')
  const notDetails = folds.filter(f => f.tag !== 'details')
  assert(notDetails.length === 0,
    `⑦ 🔴 每个 .ext-fold 的 class 都挂在 <details> **自己**身上（坏 ${notDetails.length} 个：`
    + `${notDetails.map(f => f.tag).join(',') || '无'}）—— CSS 那三条都是**子选择器**，`
    + '中间套一层 wrapper 就静默不匹配，而 build 全绿（症状是"面板点不开也不收起"）')
  const opened = folds.filter(f => (f.props || []).some(p => p.type === 6 && p.name === 'open'))
  assert(opened.length === 0,
    `⑦ 🔴 没有一块折叠面板带 open 属性（实得 ${opened.length} 块默认展开）—— `
    + '"默认收起"就是"不写 open"；⛔ 也别给它加 JS 状态：那会长出"保存 / 刷新后记不记得"'
    + '这类新问题（中栏那套三态折叠的代价是三条不变式，本批是纯收纳，不该有）')

  /* (b) 折叠改的只是**显隐**：两个 `v-model` 各自还在、且都在某个 `.ext-fold` 的子树里
     （存量 HTTP / STDIO 配置展开即可见 —— 这是本批敢说"零兼容风险"的全部依据）。 */
  const modelEls = (model) => {
    const out = []
    walk(ast, n => {
      if (n.type !== ELEM) return
      for (const p of (n.props || [])) {
        if (p.type === 7 && p.name === 'model' && p.loc && p.loc.source === model) out.push(n)
      }
    })
    return out
  }
  for (const m of ['v-model="cfg.allowText"', 'v-model="s.cwd"']) {
    const hit = modelEls(m)
    assert(hit.length === 1 && hasFoldAncestor(hit[0]),
      `⑦ 🔴 ${m} 恰好一处、且落在折叠面板的**子树**里（实得 ${hit.length} 处）—— `
      + '折叠只改显隐：绑定被搬到面板外（或改了名）就是"读得到但存不回"，而界面上两者一模一样')
  }

  /* (c) 顶部那条安全提示：**屏上留结论**。 */
  let notice = null
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-notice')) notice = notice || n })
  assert(!!notice, '⑦ 找到顶部那条安全提示（提取器取到了它）')
  const ntxt = notice ? textOf(notice) : ''
  assert(ntxt.includes('业务数据') && ntxt.includes('数据出境口径'),
    '⑦ 🔴 顶部那一行仍能独立决策（含「业务数据」与「数据出境口径」）—— 收纳的是**依据**，'
    + '⛔ 不是"会不会把数据发出去"这个结论（管理员不看浮层也得能决定按不按这个开关）')
  assert(!ntxt.includes('只读性'),
    '⑦ 🔴 「只读性不是装配条件」这类**依据**已经搬进浮层（顶部实测文本里'
    + `${ntxt.includes('只读性') ? '仍含' : '不含'}）—— 屏上留结论、浮层放依据；`
    + '两边各写一份就会出现"屏上说的"与"浮层里说的"不一致，而管理员只可能照着其中一处行动')
  const noticeBtns = []
  if (notice) walk(notice, n => { if (n.type === ELEM && n.tag === 'button') noticeBtns.push(n) })
  assert(noticeBtns.length === 1 && /noticeOpen\s*=\s*true/.test(dirSource(noticeBtns[0], 'on') || ''),
    '⑦ 🔴 提示行上那颗按钮真的开浮层（`@click="noticeOpen = true"`）—— 只有文案没有入口，'
    + '完整原文从此没人看得到（PRD §1⑧.1 点名的头号"顺手删掉"）')

  /* (d) 浮层：复用既有遮罩 + 那句被点名的原文 + 三条关法（点遮罩 / Esc / ✕）。 */
  const masks = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-sk-mask')) masks.push(n) })
  const noticeMask = masks.filter(m => /noticeOpen/.test(dirSource(m, 'if') || ''))
  assert(noticeMask.length === 1,
    `⑦ 🔴 安全说明浮层就是既有那套遮罩（\`.ext-sk-mask\` + v-if，实得 ${noticeMask.length}）—— `
    + '⛔ 本屏不许有第二套：复用是 PRD §1⑨ 的硬约束（换个类名 = 又多一份要各自维护的遮罩）')
  const m0 = noticeMask[0]
  assert(!!m0 && /click\.self/.test(dirSource(m0, 'on') || ''),
    '⑦ 🔴 点遮罩关闭用的是 `@click.self` —— 少了 `.self`，浮层内部的任何点击都会冒泡上来'
    + '直接把它关掉（用户点正文选字就没了）')
  const mtxt = m0 ? textOf(m0) : ''
  assert(mtxt.includes('各空间还要在空间管理里单独开通'),
    '⑦ 🔴 浮层里逐字保留了「各空间还要在空间管理里单独开通」——它是"配了却用不上"的'
    + '头号原因，也是 PRD §1⑧.1 点名"不写进需求就会被顺手删掉"的第一条')
  const mBtns = []
  if (m0) walk(m0, n => { if (n.type === ELEM && n.tag === 'button') mBtns.push(n) })
  assert(mBtns.some(b => /noticeOpen\s*=\s*false/.test(dirSource(b, 'on') || '')),
    '⑦ 浮层头部那颗 ✕ 真的能关（三种关法少了这一个，用户只能去点遮罩）')
  const esc = fnSrc('_noticeEsc')
  assert(!!esc && /key === 'Escape'/.test(esc) && /noticeOpen\.value/.test(esc),
    '⑦ 🔴 Esc 关浮层，且**带 `noticeOpen.value` 守卫** —— 少了守卫，本屏任何输入框里'
    + '按 Esc（用户想清空 / 取消输入）都会把这个浮层翻出来')
  assert(/onMounted\(\(\) => window\.addEventListener\('keydown', _noticeEsc\)\)/.test(code)
    && /onBeforeUnmount\(\(\) => window\.removeEventListener\('keydown', _noticeEsc\)\)/.test(code),
    '⑦ 🔴 监听器的挂与摘**成对**（`onMounted` / `onBeforeUnmount`）—— 只挂不摘 = 每次'
    + '进出这一屏都多一个监听器（`ToolsView` 那颗 `?` 是同款写法，别只抄一半）')

  /* (e) 运行态：整块收进面板，但**故障态留在标题行上**。 */
  const healthFolds = folds.filter(f => {
    let hit = false
    walk(f, c => { if (c.type === ELEM && hasClass(c, 'ext-health')) hit = true })
    return hit
  })
  assert(healthFolds.length === 1, `⑦ 运行态那一块折进面板（实得 ${healthFolds.length}）`)
  const sum = healthFolds.length
    ? (healthFolds[0].children || []).find(c => c.type === ELEM && c.tag === 'summary') : null
  let badgeOnSummary = false
  if (sum) {
    walk(sum, c => {
      if (c.type === ELEM && hasClass(c, 'ext-badge') && hasClass(c, 'warn')) badgeOnSummary = true
    })
  }
  assert(badgeOnSummary,
    '⑦ 🔴 跳闸徽章留在**标题行**上（`summary` 子树里有一枚 `.ext-badge.warn`，'
    + `实得 ${badgeOnSummary}）—— 折叠收的是"平时不用看"，⛔ 不是故障态：`
    + '跳闸跟着面板一起藏起来，就等于把"熔断真的跳了"从后端一路静默到界面上')

  /* (f) STDIO 黄警：降级是**换行**，不是**删除**。 */
  const notes = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-note')) notes.push(n) })
  const baseStdio = notes.filter(n => !hasFoldAncestor(n) && textOf(n).includes('本平台服务器上'))
  assert(baseStdio.length === 1,
    `⑦ 🔴 STDIO 那条黄警在折叠**外面**仍有一行（实得 ${baseStdio.length} 行含`
    + '「本平台服务器上」且不在折叠里）—— PRD §1⑥ 定的降级是"基础区一行 + 折叠内完整原文"，'
    + '⛔ 不是"整条收起来"（那就退回"起子进程看起来和填个网址没区别"）')
  assert(baseStdio.length === 1 && !textOf(baseStdio[0]).includes('ps'),
    '⑦ 🔴 常显那一行只留**结论**，`ps` / 别写进参数这类操作细节在折叠里 —— '
    + '两处都写 = 降级没发生；两处都不写 = 承重那句被删了')
  const stdioFull = folds.filter(f => textOf(f).includes('ps'))
  assert(stdioFull.length === 1,
    `⑦ 🔴 折叠面板里放着**完整原文**（含 \`ps\`，实得 ${stdioFull.length} 块）—— `
    + '只留那一行而把细节**删掉**，管理员就再也查不到"为什么别把凭据写进参数"')

  /* (g) 收起态必须能自证"白名单是空的"：标题行上的条数与 `save()` **同一条口径**。 */
  const ac = declSrc('allowCount')
  assert(/split\('\\n'\)/.test(ac) && /filter\(Boolean\)/.test(ac),
    '⑦ 🔴 标题行上的白名单条数与 `save()` **同一条口径**（`split(\'\\n\')` + `filter(Boolean)`）—— '
    + `标题说 3 条、实际发出去 2 条，就是收起态在替管理员说假话（取到 allowCount：${ac.length > 0}）`)
}

console.log(ok.map(s => '  ✅ ' + s).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(s => '  ❌ ' + s).join('\n'))
  console.log(`\n${fail.length} 条不过`)
  /* 🔴 **不许用 `process.exit(1)`**：stdout 是**管道**时（`checks/mutate.js` 就是这么调的）
     写入是异步的，`process.exit` 会把还没落地的尾部输出**直接丢掉** —— 于是本文件
     "退出码 1 但一条 ❌ 都没有"，在变异装置眼里就是「检查自己崩了」＝判它"没红"
     （`false-green-test-traps` 第 24 条）。⇒ 交 `exitCode`，让事件循环自己收尾。 */
  process.exitCode = 1
} else {
  console.log(`\n全部通过（${ok.length} 条）`)
}

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// ⚠️ 每条锚点必须**逐字唯一**（`mutate.js` 会挡「一次都没出现 / 出现 N 次」）。
// 🆕 2026-09-29 反转批：M1—M7 的宿主从 `ToolsView.vue` 换成了 `ExtView.vue`，
//    且 M1/M2/M3/M9 的**语义整个反过来**（原来禁的现在是必须的，反之亦然）。
const MUTATIONS = [
  ["M1 载荷补回无条件的 skills 键（老配置上就是删库）", "src/views/ExtView.vue", [
    ["...(Array.isArray(s.skills) ? { skills: s.skills } : {}),",
     "skills: s.skills || [],"],
  ], ["没有**无条件的 skills 属性", "只出现在一个"]],

  ["M1b 读侧三态塌成两态（没读到被当成没有，保存时删光）", "src/views/ExtView.vue", [
    ["skills: Array.isArray(s.skills) ? s.skills : null,",
     "skills: s.skills || [],"],
  ], ["里 skills 是**三态**"]],

  ["M2 ExtView 不再遍历 skills（清单没了）", "src/views/ExtView.vue", [
    ["<div v-for=\"sk in s.skills\" :key=\"sk.id\" class=\"ext-sk-row\">",
     "<div v-for=\"sk in []\" :key=\"sk.id\" class=\"ext-sk-row\">"],
  ], ["有遍历 skills 的 v-for"]],

  ["M3 跨屏出口又长回来（跳走却不带目的地）", "src/views/ExtView.vue", [
    ["function newSkill(sid, tool) {",
     "function newSkill(sid, tool) {\n  app.pendingNewSkill = { server_id: sid, tool }"],
  ], ["不再写 `app.pendingNewSkill`"]],

  ["M4 开关的 span 挪到 input 前面（相邻兄弟选择器失效，build 仍全绿）", "src/views/ExtView.vue", [
    ["<input type=\"checkbox\" v-model=\"sk.enabled\"><span></span>",
     "<span></span><input type=\"checkbox\" v-model=\"sk.enabled\">"],
  ], ["紧跟在 input 之后"]],

  ["M5 能力包节的门从超管专属换成模块开关", "src/views/ExtView.vue", [
    ["<section v-if=\"app.canConfigureExternal\" class=\"cap-sec\">",
     "<section v-if=\"app.moduleOn\" class=\"cap-sec\">"],
  ], [".cap-sec 自己的门是 canConfigureExternal"]],

  ["M6 去掉导入预演（直接写库）", "src/views/ExtView.vue", [
    ["doImport(true)",
     "doImport(false)"],
  ], ["导入有「预演 → 确认」两步"]],

  ["M7 去掉导出端点调用", "src/views/ExtView.vue", [
    ["'/api/v1/admin/mcp-ext/skills/export'",
     "'/api/v1/admin/mcp-ext/NOPE'"],
  ], ["接了导出/导入端点"]],

  ["M8 index.html 指向一个不存在的产物", "../src/octoever/static/agent-dist/index.html", [
    ["/agent-dist/js/index.",
     "/agent-dist/js/index.NOPE-"],
  ], ["真的存在"]],

  ["M9 store 又把 pendingNewSkill 返回出去（钩子回来了）", "src/stores/app.js", [
    ["canConfigureExternal, role, level, cfgSave,",
     "canConfigureExternal, pendingNewSkill, role, level, cfgSave,"],
  ], ["不再 return `pendingNewSkill`"]],

  ["M10 行上不再渲染装配名（模型叫不出名字时无从查起）", "src/views/ExtView.vue", [
    ["{{ sk.tool_name || '（后端没下发装配名）' }}",
     "{{ sk.id }}"],
  ], ["渲染了**装配名**"]],

  ["M11 孤儿信号断线（改了键名，界面只是少一个标）", "src/views/ExtView.vue", [
    ["orphans.value = d.orphans || {}",
     "orphans.value = d.orphan_servers || {}"],
  ], ["孤儿信号接上了"]],

  // ── 🆕 2026-09-30：「三道闸门」的自述与批量建包 ─────────────────────────
  ["M12 口径那一格又变回没有可见标签的下拉（管理员找不到「数据出境口径」这几个字）",
   "src/views/ExtView.vue", [
    ['<span class="ext-dim">数据出境口径</span>', '<span class="ext-dim"></span>'],
  ], ["有**可见标签**"]],

  ["M13 有工具却没有包时不再警告（回到静默：三道闸门只讲两道）",
   "src/views/ExtView.vue", [
    ['v-if="missingEgress(s).length || packGap(s)"', 'v-if="false"'],
  ], ["横幅的 v-if 同时引用两条判据"]],

  // ⚠️ 锚点带函数头：`dupHint` 里有一模一样的那一行（判的就是"别处也守它"）
  ["M14 空 skills 也报警（把「这次没读到」说成「这个服务没有包」）",
   "src/views/ExtView.vue", [
    ["function packGap(s) {\n  if (!Array.isArray(s.skills)) return ''",
     "function packGap(s) {\n  if (false) return ''"],
  ], ["`packGap` 有**三态守卫**"]],

  ["M15 批量建包不再跳过已有包（同一个工具挂两个包，装配名撞车）",
   "src/views/ExtView.vue", [
    ["                                 && !s.skills.some(x => x.tool === t.name))",
     "                                 )"],
  ], ["批量建包跳过**已经有包**的工具"]],

  ["M16 批量建出来的包默认停用（第三道隐形闸门原地装回来）",
   "src/views/ExtView.vue", [
    ["    s.skills.push({ id: t.name, tool: t.name, enabled: true, name: '', icon: '',",
     "    s.skills.push({ id: t.name, tool: t.name, enabled: false, name: '', icon: '',"],
  ], ["默认**启用**"]],

  ["M17 确定按钮按灰却不说是缺什么（用户只能问「是什么没有填写」）",
   "src/components/ExtSkillForm.vue", [
    ['<div v-if="submitHint" class="ext-msg err"', '<div v-if="false" class="ext-msg err"'],
  ], ["那句话真的渲染在页脚上"]],

  ["M18 缺哪一条的原因塌成一档空白（按钮点不动，屏上什么都不说）",
   "src/components/ExtSkillForm.vue", [
    ["  toolFree: '还不能确定：选了「手填工具名」，但那一格还空着',", "  toolFree: '',"],
  ], ["三档文案都不为空"]],

  ["M19 探针失败又藏起实际启动的 argv（FileNotFoundError 只能靠猜）",
   "src/views/ExtView.vue", [
    ["        + stdioLine(d)\n", "\n"],
  ], ["探针**失败**时也回显这次实际起的 argv"]],

  /* 🆕 2026-09-30 第二批（用户：「新建能力包时还是没有默认填充对应能力包 id……
     这样导致我完全用不了啊」）：M20—M24 守新建档那三个默认值。 */
  ["M20 `isNew` 退回「看父组件传没传对象」（从工具行点「新建」被当成「编辑」）",
   "src/components/ExtSkillForm.vue", [
    ["const isNew = computed(() => !props.skill || !props.skill.id)",
     "const isNew = computed(() => !props.skill)"],
  ], ["`isNew` 由"]],

  ["M21 新建档不再预填能力包 ID（管理员得先自己编个名字才点得动「确定」）",
   "src/components/ExtSkillForm.vue", [
    ["    id: s.id || (isNew.value ? (s.tool || '') : ''),", "    id: s.id || '',"],
  ], ["新建档的 ID 默认"]],

  ["M22 新建档的能力包默认停用（第三道隐形闸门原地装回来）",
   "src/components/ExtSkillForm.vue", [
    ["    enabled: isNew.value ? true : props.skill.enabled === true,",
     "    enabled: isNew.value ? false : props.skill.enabled === true,"],
  ], ["新建档的能力包默认**启用**"]],

  ["M23 选中工具时**无条件**补 ID（把用户已经打进去的名字覆盖掉）",
   "src/components/ExtSkillForm.vue", [
    ["  if (isNew.value && n && n !== FREE && !form.value.id.trim()) form.value.id = n",
     "  if (isNew.value && n && n !== FREE) form.value.id = n"],
  ], ["在选中工具时补 ID"]],

  ["M24 草稿又预填 `id`（把 `isNew` 的判据踩回去：新建变「编辑」、ID 框禁用）",
   "src/views/ExtView.vue", [
    ["    skill: tool ? { id: '', tool, enabled: false, name: '', icon: '', description: '',",
     "    skill: tool ? { id: tool, tool, enabled: false, name: '', icon: '', description: '',"],
  ], ["的草稿**不许**预填 `id`"]],

  ["M25 行按钮的 title 不再警告「新包 ID 会撞上已有包」（静默换掉那个包的整份配置）",
   "src/views/ExtView.vue", [
    ["  if ((s.skills || []).some(x => x.tool === name)) {", "  if (false) {"],
  ], ["会撞上已有包"]],

  /* ── ⑦ 纯收纳批（2026-09-30）─────────────────────────────────────────────── */

  ["M26 白名单面板默认展开（`open` 写死 ⇒ 收纳回到起点：一进屏就是那块 textarea）",
   "src/views/ExtView.vue", [
    ["        <details class=\"ext-fold\">\n          <summary>\n            内网地址白名单",
     "        <details class=\"ext-fold\" open>\n          <summary>\n            内网地址白名单"],
  ], ["没有一块折叠面板带 open 属性"]],

  ["M27 折叠面板的 class 挂到 `<div>` 上（`.ext-fold>summary` 子选择器静默不匹配，build 全绿）",
   "src/views/ExtView.vue", [
    ["        <details class=\"ext-fold\">\n          <summary>\n            内网地址白名单",
     "        <div class=\"ext-fold\">\n          <summary>\n            内网地址白名单"],
    ["          </div>\n        </details>\n\n        <!-- 🔴 P1 运行态",
     "          </div>\n        </div>\n\n        <!-- 🔴 P1 运行态"],
  ], ["都挂在 <details> **自己**身上"]],

  ["M28 浮层里那句「各空间还要在空间管理里单独开通」被删掉（PRD 点名的头号「顺手删掉」）",
   "src/views/ExtView.vue", [
    ["          <div class=\"ext-sk-group ext-dim\">\n            各空间还要在空间管理里单独开通，才可能用上。\n          </div>\n",
     ""],
  ], ["各空间还要在空间管理里单独开通"]],

  ["M29 「只读性不是装配条件」又被搬回顶部那一行（屏上留结论 → 屏上留全文）",
   "src/views/ExtView.vue", [
    ["，内网地址默认全部拒绝。", "，内网地址默认全部拒绝。只读性不是装配条件。"],
  ], ["这类**依据**已经搬进浮层"]],

  ["M30 浮层丢掉 Esc（只剩两条关法，而输入框里按 Esc 从此什么都不发生）",
   "src/views/ExtView.vue", [
    ["onMounted(() => window.addEventListener('keydown', _noticeEsc))\n", ""],
  ], ["监听器的挂与摘**成对**"]],

  ["M31 跳闸徽章挪进面板里（故障态跟着折叠一起藏：熔断从后端一路静默到界面）",
   "src/views/ExtView.vue", [
    ["            <span v-if=\"breakerOpen.length\" class=\"ext-badge warn\" style=\"margin-left:8px\">\n              <span v-html=\"Icons.alert\"></span> 已跳闸 {{ breakerOpen.length }} 个\n            </span>\n",
     ""],
  ], ["跳闸徽章留在**标题行**上"]],

  ["M32 STDIO 常显行删掉承重那句（降级变成了**删除**：起子进程看着和填个网址没区别）",
   "src/views/ExtView.vue", [
    ["⚠️ STDIO = 在<strong>本平台服务器上</strong>启动一个本地子进程，以",
     "⚠️ STDIO = 启动一个本地子进程，以"],
  ], ["STDIO 那条黄警在折叠**外面**仍有一行"]],

  ["M33 收起态的条数换成另一套口径（标题替管理员说假话：说 3 条、发出去 2 条）",
   "src/views/ExtView.vue", [
    ["const allowCount = computed(() => (cfg.value.allowText || '')\n  .split('\\n').map(x => x.trim()).filter(Boolean).length)",
     "const allowCount = computed(() => (cfg.value.allowText || '').length)"],
  ], ["白名单条数与 `save()` **同一条口径**"]],

]
