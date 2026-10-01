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

// ══ ③b ExtView：**服务级**导出 / 导入（第七批）—— 位置 · 门 · 勾选 · 共用写标志 ══
/* 用户原话：「**服务是不是直接导入导出，这样方便迁移**」。这一节搬的是**服务本身**
 * （url / command / args / 逐工具开关 / data_egress / 能力包），能力包那节搬的是
 * 服务**里**的包。两节长得像 ⇒ 下面几条判据大半是在钉"**别串了**"。
 * ⚠️ 本批**不含凭据**（`secret_keys` 只导名字）—— 头号红线在后端，由 pytest 守
 *    （`tests/test_mcp_ext_server_io.py`），⛔ 这里不重复造一条测不到东西的断言。 */
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const tpl = stripHtmlComments(descriptor.template.content || '')
  const pm = parentMap(ast)

  let srvSec = null, capSec = null, pickLabel = null
  walk(ast, n => {
    if (n.type !== ELEM) return
    if (hasClass(n, 'srv-sec')) srvSec = n
    if (hasClass(n, 'cap-sec')) capSec = n
    if (hasClass(n, 'ext-pick')) pickLabel = pickLabel || n
  })
  assert(!!srvSec, '③b 找到 .srv-sec 节（服务级 导出 / 导入）')

  // 🔴 **顺序**：服务节必须在能力包节**之上** —— 搬设备时先要的是服务本身，
  //    能力包只是挂在服务里的一层。取法：找两者的**共同父节点**，按 `children`
  //    下标比。⛔ 不用 `tpl.indexOf(...)`：模板原文里**注释**也含这两个类名
  //    （上面那段 §「类名逐字保留」的解释就写着 `.cap-sec`），拿原文找位置 = 自欺。
  let above = false
  if (srvSec && capSec && pm.get(srvSec) && pm.get(srvSec) === pm.get(capSec)) {
    const kids = pm.get(srvSec).children || []
    above = kids.indexOf(srvSec) < kids.indexOf(capSec)
  }
  assert(above, '③b 🔴 .srv-sec 是 .cap-sec 的**前序**兄弟（服务级要比能力包那节更显眼）')

  // 门：与能力包节同款 —— 取**这个元素**的 `v-if` 原文，⛔ 不是 `test(src)`。
  // 这一节会**凭空建服务**，STDIO 那批还在本机起进程 ⇒ 门不许由外层 tab 兜底。
  const srvIf = srvSec ? dirSource(srvSec, 'if') : null
  assert(!!srvIf && /canConfigureExternal/.test(srvIf),
    `③b 🔴 .srv-sec 自己的门是 canConfigureExternal（实际：${srvIf || '(无)'}）—— `
    + '导入会建服务、STDIO 还会起进程，靠"这个 tab 恰好只给超管看"兜底是 D25 那个错误的同一形状')

  // 勾选导出：两个按钮的禁用条件**互补**（有勾选 ⇒ 「全部」禁用；没勾选 ⇒ 「选中」禁用）。
  assert(/exportServers/.test(tpl) && /:disabled="srvPicked\.size === 0"/.test(tpl)
    && /:disabled="srvPicked\.size > 0"/.test(tpl),
    '③b 导出两个按钮 + 互补禁用（勾选导出 / 导出全部），缺一条则「勾选导出」是摆设')
  assert(/srvFileEl/.test(tpl) && /doSrvImport\(true\)/.test(src) && /doSrvImport\(false\)/.test(src),
    '③b 导入有「预演 → 确认」两步（发错文件是不可逆的，这几行买的就是那一次后悔药）')
  assert(/mcp-ext\/servers\/export/.test(src) && /servers\/import/.test(src),
    '③b ExtView 接了**服务级**导出 / 导入端点（⛔ 别写成能力包那两条）')

  /* 🔴🔴 卡头那颗勾选框必须 `.prevent`：`.ext-pick` 长在 `<summary>` 里，而 `<summary>`
   *  的默认动作**不看 target** —— 少了它，点一下勾选会把整张卡**抖开/收起**（同屏另一颗
   *  `.ext-pbtn` 同一个坑，本仓有先例）。
   *  🔴🔴 **取法**：把这颗 `input` 上**所有** type-7 指令的 `loc.source` 拼起来判。
   *   ⛔ `dirSource(n,'bind')` 只回**第一个** v-bind（这颗 input 的第一个恰好是 `:checked`）；
   *   ⛔ 也**不是** `name === 'click'`（`@click` 的指令名是 **`'on'`**，`click` 在 `arg` 上）。
   *   取法错了就是**恒绿** —— 这是本文件最贵的那种假断言。 */
  assert(!!pickLabel, '③b 卡头有 .ext-pick 勾选框（服务级「勾选导出」的入口）')
  let pickDirs = []
  walk(pickLabel || {}, n => {
    if (n.type !== ELEM) return
    for (const p of (n.props || [])) {
      if (p.type === 7) pickDirs.push((p.loc && p.loc.source) || '')
    }
  })
  assert(pickDirs.some(d => /^@click/.test(d) && /prevent/.test(d)),
    `③b 🔴 勾选框的 @click 带 .prevent（实际指令：${pickDirs.join(' | ') || '(无)'}）—— `
    + '少了它，点勾选会把整张卡抖开/收起')

  /* 🔴🔴 **导入与 `save()` 共用 `saving`，⛔ 不许新开一个标志**：两者是**同一条整份写路径**
   *  （`save_config` 是整份替换，谁最后写谁作数）。各拿一个标志的话，「导入进行中」点一下
   *  卡头「移除」⇒ 两份互相覆盖，而**两次请求都是 200** —— 屏幕上什么都看不出来。 */
  const body = (src.match(/async function doSrvImport[\s\S]*?\n\}/) || [''])[0]
  assert(/saving\.value = true/.test(body),
    '③b 🔴 doSrvImport 体内置 `saving`（导入与保存是同一条整份写路径）')
  assert(!/srvSaving|srvBusy/.test(src),
    '③b 🔴 全文件没有第二套写标志（`srvSaving` 之类一概不许）—— 两个标志 = 两份写互相覆盖')

  /* 🔴 STDIO 那串「将在本机执行的命令」必须走 `{{ }}` **插值**、⛔ 绝不用 `v-html`：
   *  它是**别人给的**字符串，当 HTML 渲染等于把 `args` 里可控的内容当代码跑。
   *  🔴 插值节点类型是 **5**（INTERPOLATION）；本文件的 `EXPR = 4` 是 SIMPLE_EXPRESSION，
   *   **另一个东西** —— 按 4 去找 = 一条都找不到 = 恒绿的假断言。
   *  ⚠️ `v-html` 在本文件另有 ~36 处（全是 `Icons.*` 内联 SVG）⇒ 判据必须**锚在这条命令上**，
   *   ⛔ 不能写成"全文件没有 v-html"。 */
  const INTERP = 5
  let cmdExpr = 0
  walk(ast, n => {
    if (n.type === INTERP
      && /stdioCmdLine/.test(String((n.content || {}).content || ''))) cmdExpr++
  })
  assert(cmdExpr >= 1, `③b 🔴 「它将在本机执行：…」走 {{ }} 插值（找到 ${cmdExpr} 处）`)
  let cmdHtml = []
  walk(ast, n => {
    if (n.type !== ELEM) return
    for (const p of (n.props || [])) {
      if (p.type === 7 && p.name === 'html'
        && /stdioCmdLine/.test((p.loc && p.loc.source) || '')) cmdHtml.push(p.loc.source)
    }
  })
  assert(cmdHtml.length === 0,
    `③b 🔴 那条命令⛔ 不用 v-html（别人的 args 当 HTML 渲染 = 当代码跑）：${cmdHtml.join(' / ')}`)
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
                     'ext-fold',
                     // 🆕 2026-09-30 第三批（工具清单折叠）：🔴 **必须是一个全新的字面量**。
                     //    ⚠️ 这条指纹是**子串**匹配（`js.includes`），而 `ext-fold` 早在
                     //    当前线上产物里就有 ⇒ 本批若只把类名写成 `ext-fold`，忘了
                     //    `npm run build` **照样全绿**、线上跑的还是旧模板（这正是第一版
                     //    判据写错的地方）。`ext-fold-tools` 在旧产物里一个字都没有。
                     'ext-fold-tools',
                     // 🆕 2026-10-01 第四批（服务卡整卡折叠）：同款纪律 —— 必须是一个
                     //    **旧产物里一个字都没有**的新字面量。⚠️ 尤其不能只靠 `ext-fold`
                     //    / `ext-fold-tools`：它们线上早就有，忘了 build 照样全绿。
                     'ext-fold-card',
                     // 🆕 2026-10-01 第七批（服务级导出 / 导入）：同款纪律 —— 必须是一个
                     //    **旧产物里一个字都没有**的新字面量。已实测：`index.DFnQ_Qzb.js`
                     //    里 `srv-sec` / `ext-pick` 各 0 次（它们是本批新加的静态 class）。
                     //    ⚠️ 判据是**子串**匹配 ⇒ 挑的是静态 class 名（构建后逐字保留），
                     //    ⛔ 不是 `srvImpReport` 这类脚本变量名（会被压缩改名）。
                     'srv-sec',
                     'ext-pick']) {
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
     整文件匹配是**假绿**（`false-green-test-traps` 第 11/25 条同一形状）。

     🆕 2026-09-30 翻案批：那句话改由 `probeMsgOf` **一处**拼（`probe()` 与 `fromApi()`
     共用，理由见 ⑧(e)）⇒ 失败分支现在只调用它。⛔ **别把判据钉回 `+ stdioLine(d)`**：
     那会把一次**正确的**重构判成错，而假的失败会教人把断言改松（比没断言更坏）。
     判据因此拆成**两段链**，任一段断了都红：
     ① 失败分支真的把话交给 `probeMsgOf`（且不再自己拼那句 `❌`）；
     ② `probeMsgOf` 真的回显 argv。 */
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
  assert(/probeMsgOf\(/.test(failBranch),
    '⑥ 🔴 探针**失败**分支把这句话交给 `probeMsgOf`（含 argv 回显，与 `fromApi` 共用一份）—— '
    + '失败原文是 stdio 排错的唯一出口，两处各拼一遍迟早对不上')
  assert(!/['"]❌ /.test(failBranch),
    '⑥ 🔴 失败分支**自己不再拼**那句 `❌ …`（一律走 `probeMsgOf`）—— '
    + '留一份内联的，就等于留了第二个实现：`fromApi` 读回来的那句与当场看到的会不一样，'
    + '而两处都看着对')
  const msgOf = fnSrc('probeMsgOf')
  assert(!!msgOf && /stdioLine\(/.test(msgOf),
    '⑥ 🔴 `probeMsgOf` 回显这次实际起的 argv（`stdioLine`）—— '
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
  /* 🔴🔴 2026-10-01 第四批：**绝对式助手在这里失效了**，这是本轮最值钱的一条。
     `hasFoldAncestor`（"有没有**任何** `.ext-fold` 祖先"）在整卡折叠落地之前是够用的 ——
     那时 `.ext-fold` 只在三处小面板上，"有折叠祖先"必然意味着"被某块小面板收着"。
     整卡一折，卡折叠成了**所有东西的公共祖先** ⇒ 它对卡里的一切恒为真：
     · 两条既有断言（STDIO 常显黄警 / 卡片胶囊）当场**变红**（它们要的是"不在折叠里"）；
     · 另两条（工具行 / 手工添加按钮）从"折对了地方"退化成"恒真"⇒ **假绿**，M47 随之失效。
     ⇒ 判据换成**相对式**的：问"哪一层"而不是"有没有"。
     ⚠️ 两个作用域（⑦ 与 ⑧）各有一份 `pm`，所以这两个助手**两处都要定义**；
     少定义一处 = `ReferenceError` ⇒ 整个检查崩掉 ⇒ `mutate.js` 判 `broken`
     （"退出码非 0 但一条 ❌ 都没有"），读起来像"这条变异没意义"。 */
  /* 返回**那个祖先元素本身**（没有就 null）。判据常常不止要"有没有"，
     还要问"它是块什么"（例：工具行的祖先是 `.ext-fold-tools` —— 而它是不是**一块真的折叠**，
     只有拿到元素才判得了）。 */
  const ancestorWithClass = (n, cls) => {
    let cur = n
    while (pm.has(cur)) {
      cur = pm.get(cur)
      if (cur.type === ELEM && hasClass(cur, cls)) return cur
    }
    return null
  }
  const hasAncestorWithClass = (n, cls) => !!ancestorWithClass(n, cls)
  /* 收起态可见的充要条件：**没有任何 `.ext-fold-in` 祖先**。
     ⛔ 别写成"往上走碰到第一块 `summary` 就返回 true"—— 嵌套折叠下那是**假绿**：
     内层 summary 会答"看得见"，而它整个被外层卡折叠盖着。（本屏现在真的嵌套了。） */
  const visibleWhileCollapsed = (n) => !hasAncestorWithClass(n, 'ext-fold-in')

  /* (a) 五块折叠面板：数量 + 是 `<details>` + 不带 `open`。
     🆕 2026-09-30 第三批（工具清单折叠）把这里从 3 抬到 **4**；🆕 2026-10-01 第四批
     （服务卡整卡折叠）再抬到 **5** —— 新那块是卡本身。
     ⛔ 别写成 `>= 5`：数量是这一节的**阳性对照**（一块都取不到时下面几条会假绿），
     放宽成下界就把它变成"至少五块"，而"多出来的是哪五块"没人再判。
     ⚠️ 但计数**不认身份**（把 class 挪到别的元素上照样是 5）⇒ 紧接着补两条身份断言。 */
  const folds = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-fold')) folds.push(n) })
  assert(folds.length === 5,
    `⑦ 五块折叠面板都在（白名单 / 运行态 / STDIO 高级配置 / 工具清单 / **服务卡**，`
    + `实得 ${folds.length}）—— 数量同时是这一节的阳性对照：一块都取不到时下面几条会**假绿**`)
  const cardFolds = folds.filter(f => hasClass(f, 'ext-fold-card'))
  const toolsFolds = folds.filter(f => hasClass(f, 'ext-fold-tools'))
  const cardFold = cardFolds.length === 1 ? cardFolds[0] : null   // (f) 与 (i) 共用
  assert(cardFolds.length === 1 && toolsFolds.length === 1,
    `⑦ 🔴 五块里头**身份**对得上：服务卡面板 1 块、工具清单面板 1 块（实得 `
    + `${cardFolds.length} / ${toolsFolds.length}）—— 计数不认身份：把独占 class 挪到`
    + `别的元素上，上面那条照样是 5，而"服务卡真的折起来了"是假的`
    + `（这也是 M47 的红节点：它必须挂在"工具清单面板还在"上，不能挂在计数上）`)
  const notDetails = folds.filter(f => f.tag !== 'details')
  assert(notDetails.length === 0,
    `⑦ 🔴 每个 .ext-fold 的 class 都挂在 <details> **自己**身上（坏 ${notDetails.length} 个：`
    + `${notDetails.map(f => f.tag).join(',') || '无'}）—— CSS 那几条都是**子选择器**，`
    + '中间套一层 wrapper 就静默不匹配，而 build 全绿（症状是"面板点不开也不收起"）')
  /* 🔴 2026-10-01 第四批补：这里原本只认**静态** `open`（`p.type === 6`）⇒
     `:open="…"`（type 7）**今天零覆盖**。而"新卡自动展开"最顺手的写法恰恰就是
     `:open="!s.id"` —— 那个坑（用户往 ID 框打第一个字，卡片当场弹回关闭）本轮已实测，
     所以闸门必须同时抓两种写法，否则这套口径从此无人守。
     ⚠️ type 7 的判断要看 `p.arg`：不带参数的 `v-bind="obj"` 会展开成任意属性。 */
  const opened = folds.filter(f => (f.props || []).some(p =>
    (p.type === 6 && p.name === 'open')
    || (p.type === 7 && p.name === 'bind' && p.arg && p.arg.content === 'open')))
  assert(opened.length === 0,
    `⑦ 🔴 没有一块折叠面板带 open 属性 —— 静态的也好、**绑定的也好**（实得 ${opened.length} 块）`
    + '—— "默认收起"就是"不写 open"；⛔ 也别给它加 JS 状态：那会长出"保存 / 刷新后记不记得"'
    + '这类新问题（中栏那套三态折叠的代价是三条不变式，本批是纯收纳，不该有）。'
    + '⚠️ 绑定的那个写法**看起来**更"声明式"，但值是响应式的：它一变真，Vue 就去摘 open'
    + '⇒ 用户编辑过程中卡片会自己弹回去（新卡自动展开用的是**一次性命令式** `.open = true`）')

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
    /* 🔴 这里原来是 `hasFoldAncestor` —— 整卡折叠之后它对卡里的控件恒为真，判不出东西。
       意图是"它确实被折起来了（收起时看不见）"，那就直接判**收起态可见性**。 */
    assert(hit.length === 1 && !visibleWhileCollapsed(hit[0]),
      `⑦ 🔴 ${m} 恰好一处、且**收起时看不见**（即真的被某块面板收着；实得 ${hit.length} 处，`
      + `收起可见 ${hit.filter(visibleWhileCollapsed).length} 处）—— `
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
  /* 🔴 2026-09-30 第二批把 `_noticeEsc` 改名成 `_extOverlayEsc`（两个浮层共用**一个**
     监听器），形状也从一行 `&&` 改成早返回 ⇒ 这一节跟着换锚点。
     ⚠️ 判据**不比对极性与守卫写法**（`===` 还是 `!==`、守卫写成 `&&` 还是早返回，
     语义等价），只钉"真的认 `Escape` 且真的把浮层关掉"这两件事 —— 钉住写法的话，
     下一次把两行合成一行就会**假红**，而假的失败会教人把断言改松。 */
  const esc = fnSrc('_extOverlayEsc')
  assert(!!esc && /\.key[^\n]*'Escape'/.test(esc) && /noticeOpen\.value\s*=\s*false/.test(esc),
    '⑦ 🔴 Esc 真的关这个浮层（`_extOverlayEsc` 里比过 `Escape`、并且把 `noticeOpen` 置回 false）'
    + '—— 少了它，浮层就只剩点遮罩一条路（键盘用户直接没路走）')
  /* ⚠️ 🆕 第五批：判据**不钉写法**了 —— `onBeforeUnmount` 从箭头表达式变成了块体
     （要把没到点的闪现定时器一起收掉，见 ⑧(f)）。原来那两条 `\(\(\) => …\)` 的逐字正则
     在语义完全等价的改写上会**假红**，而假的失败会教人把断言改松。
     现在钉的是那两件事本身：「挂」在 `onMounted` 里、「摘」在 `onBeforeUnmount` 里、各一次。 */
  assert(/onMounted\([\s\S]{0,120}?addEventListener\('keydown', _extOverlayEsc\)/.test(code)
    && /onBeforeUnmount\([\s\S]{0,600}?removeEventListener\('keydown', _extOverlayEsc\)/.test(code),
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
  /* 🔴 2026-10-01 第四批：这条判据**翻案，而且是"降级"方向的翻案** —— 记在这里，
     免得下一个人以为它坏了、或者以为"本来就不用常显"。
     事实：整卡折叠之后，卡里的一切默认都看不见 ⇒ 这条黄警**不可能**再"常显"。
     ④ 批的取舍（PRD §6.5 有完整记录）：**它的读者永远在展开态** —— 不展开卡就改不了
     任何配置，而"要不要接一个 stdio 服务"这个判断只可能发生在配置的时候。
     收起态（用来扫一遍现有服务）**另有一句**承担同一件事：卡头的传输方式逐字写着
     `stdio`（(i)-4 那条）—— 批 1 的原话是"起子进程看起来和填个网址没区别"，
     那句话要的就是这个区分，而卡头**就是**在做这个区分。
     ⛔ 所以别把这条断言改回 `visibleWhileCollapsed`（那会恒红），也别删掉它：
     要钉的是"它还在卡里、且一展开就看得见"（**最近的那块折叠就是卡本身**，
     没被第二层折进去）。 */
  const nearestFold = (n) => {
    let cur = n
    while (pm.has(cur)) {
      cur = pm.get(cur)
      if (cur.type === ELEM && hasClass(cur, 'ext-fold')) return cur
    }
    return null
  }
  const baseStdio = notes.filter(n => textOf(n).includes('本平台服务器上'))
  assert(baseStdio.length === 1 && nearestFold(baseStdio[0]) === cardFold,
    `⑦ 🔴 STDIO 那条黄警仍在卡里、且**一展开就看得到**（实得 ${baseStdio.length} 行含`
    + `「本平台服务器上」，其中最近折叠是卡本身的 ${baseStdio.filter(n => nearestFold(n) === cardFold).length} 行）`
    + '—— PRD §1⑥ 定的降级是"基础区一行 + 折叠内完整原文"，⛔ 不是"整条收起来"；'
    + '同理 ⛔ 别让它被**第二层**折叠（工具清单 / 高级配置）顺手收走')
  assert(baseStdio.length === 1 && !textOf(baseStdio[0]).includes('ps'),
    '⑦ 🔴 常显那一行只留**结论**，`ps` / 别写进参数这类操作细节在折叠里 —— '
    + '两处都写 = 降级没发生；两处都不写 = 承重那句被删了')
  /* ⚠️ 必须排掉**卡折叠**：`textOf` 是递归的，卡折叠的文本里**包含**了内层 STDIO 面板的
     `ps` ⇒ 不排就是 2 块（第四批落地时实测）。判据要的是"STDIO 那块面板"，不是任何一块。 */
  const stdioFull = folds.filter(f => !hasClass(f, 'ext-fold-card') && textOf(f).includes('ps'))
  assert(stdioFull.length === 1,
    `⑦ 🔴 折叠面板里放着**完整原文**（含 \`ps\`，实得 ${stdioFull.length} 块）—— `
    + '只留那一行而把细节**删掉**，管理员就再也查不到"为什么别把凭据写进参数"')

  /* (g) 收起态必须能自证"白名单是空的"：标题行上的条数与 `save()` **同一条口径**。 */
  const ac = declSrc('allowCount')
  assert(/split\('\\n'\)/.test(ac) && /filter\(Boolean\)/.test(ac),
    '⑦ 🔴 标题行上的白名单条数与 `save()` **同一条口径**（`split(\'\\n\')` + `filter(Boolean)`）—— '
    + `标题说 3 条、实际发出去 2 条，就是收起态在替管理员说假话（取到 allowCount：${ac.length > 0}）`)

  /* ══ (h) 🆕 2026-09-30 第三批：**工具清单折叠**（PRD §4.4）════════════════════════
     把服务卡里那一整块工具行区折进一块默认收起的面板。本批的命门**不是**"折没折"，
     而是"折对地方了没有" —— 同屏有三样东西长得都像"工具那一块"，只有一样能折：

       | 东西 | 折？ | 折了会怎样 |
       |---|---|---|
       | 条件告警横幅（`missingEgress`/`packGap`） | ⛔ **绝不** | 装配 0 个工具而全屏无报错 |
       | 「恒在的说明书」（三件事的结论）         | ✅ 只能上 `<summary>` | 收起时看不见 ⇒ 又变成"不知道要做什么" |
       | 工具行 + 「+ 手工添加工具」               | ✅ 该折 | 不折 = 本批白做；折一半 = 屏上留个孤零零的按钮 |

     ⚠️ 下面第 1 条按 `v-if` **过滤**取横幅：`.chat-banner` 在本文件里有**三**处
     （`:29` 读失败 / `:238` 缺条件 / `:376` 没读到能力包），不过滤就会抓到 `:29`
     —— 它本来就该留在屏上，于是那条断言恒绿。 */
  const banners = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'chat-banner')) banners.push(n) })
  const gapBanner = banners.filter(b => /missingEgress|packGap/.test(dirSource(b, 'if') || ''))
  /* 🔴🔴 **翻案（2026-10-01 第四批）**：这条断言原本钉的是"横幅不许折进面板"。
     第四批把**整卡**折起来 ⇒ 它天然进折叠，旧判据当场红。
     但**承重的意图一点没变**：横幅是"模型那边其实是空的"的**唯一**信号，
     ⛔ 不许让它跟着卡一起消失。变的只是**手段**：既然卡里的一切都会收起，
     那就在**卡头**补一条**同源**的信号（`.ext-card-warn`），并在下面逐条钉死：
     ① 存在且恰好 1 条（下面 (i) 有专门一节）。这里钉的是"横幅本身仍在、仍只有一条"。
     ⚠️ 下面这几条是**配对**的：只判"卡头有警示行"而不管横幅，等于允许把横幅删掉
     （卡头那句话就成了无源之水：它说的缺几件、缺哪件，全由横幅那套派生函数算）。 */
  assert(gapBanner.length === 1,
    `⑦ 🔴🔴 那条**条件**告警横幅仍恰好一条（取到 ${gapBanner.length} 条）—— `
    + '第四批允许它跟着整卡收起（整卡折叠是需求），所以判据**搬到卡头那条同源警示行**上'
    + '（见 (i)）；但横幅本身不许消失：卡头那行只报"缺几件"，横幅里才有"缺哪一件、怎么修"')
  /* 🔴 「展开这一行看怎么修」是卡头那行**逐字写下的承诺**（`—— 展开这一行看怎么修`）⇒
     横幅必须**展开一次就看得到**：最近的那块折叠只能是卡本身，⛔ 不许再套第二层
     （套了就是"照着卡头的指示展开，却还是看不见"—— 话说出口了、路没有）。 */
  assert(gapBanner.length === 1 && nearestFold(gapBanner[0]) === cardFold,
    `⑦ 🔴🔴 横幅**展开一次就看得到**（最近折叠是卡本身：实得 `
    + `${gapBanner.filter(b => nearestFold(b) === cardFold).length}/${gapBanner.length}）—— `
    + '卡头那行逐字承诺了「展开这一行看怎么修」：再套一层折叠就是"照着指示展开、'
    + '却还是看不见"，而那句话仍在屏上说得理直气壮')


  /* 🔴 2026-10-01 第四批：这两条原来是 `hasFoldAncestor` —— 卡折叠落地后它对卡里的一切
     恒为真 ⇒ **假绿**（M47 也随之失效：把面板拆掉它照样绿）。判据必须问"折进了**哪一块**"。
     ⚠️ `ext-fold-tools` 是工具清单面板的**独占** class（卡折叠用的是 `ext-fold-card`）。 */
  /* 🔴 「在 `ext-fold-tools` 子树里」还不够 —— 那个元素**必须本身是一块 `.ext-fold`**：
     只判 class token 的话，把面板的 `ext-fold` 抹掉（M47）行区照样"有 ext-fold-tools 祖先"，
     而它其实已经摊在屏上了（`<details>` 没了就等于没有折叠语义）。 */
  const inToolsFold = (n) => {
    const a = ancestorWithClass(n, 'ext-fold-tools')
    return !!a && hasClass(a, 'ext-fold') && a.tag === 'details'
  }
  const toolRows = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-tool')) toolRows.push(n) })
  assert(toolRows.length >= 1 && toolRows.every(inToolsFold),
    `⑦ 🔴 工具行（\`.ext-tool\`）都落在**工具清单面板**的子树里（取到 ${toolRows.length} 行，`
    + `不在其中的 ${toolRows.filter(r => !inToolsFold(r)).length} 行）—— `
    + '这是"行区真的被折起来了"的**唯一**机械凭据（屏上看起来一样，而 DDL 高度差一整块）。'
    + '⚠️ 只能按"哪块面板"判：按"有没有折叠祖先"判的话，第四批的整卡折叠会**无条件满足**它')

  const addBtns = []
  walk(ast, n => {
    if (n.type === ELEM && n.tag === 'button' && textOf(n).includes('手工添加工具')) addBtns.push(n)
  })
  assert(addBtns.length === 1 && inToolsFold(addBtns[0]),
    `⑦ 🔴 「+ 手工添加工具」也跟着进了**同一块**工具清单面板（取到 ${addBtns.length} 个）—— `
    + '它属于"行区"（PRD §4.4.1）：留在面板外就是折了半截（收起时下面孤零零挂着一个按钮，'
    + '看着像另一样东西；而点开才发现它是给上面那堆行的）。⚠️ 同上：判"哪块面板"，不判"有没有"')

  /* 取面板只能按**独占** class `ext-fold-tools`：`ext-fold` 现在有四块（上面 (a) 的原话）。
     ⚠️ 这个 class 同时也是 ④ 的"防忘 build"指纹（旧产物里没有这几个字）。 */
  const toolsFold = folds.filter(f => hasClass(f, 'ext-fold-tools'))
  const tpanel = toolsFold.length === 1 ? toolsFold[0] : null
  const tsum = tpanel ? (tpanel.children || []).find(c => c.type === ELEM && c.tag === 'summary') : null
  const tin = tpanel ? (tpanel.children || []).find(c => c.type === ELEM && hasClass(c, 'ext-fold-in')) : null
  const firstLine = tin ? (tin.children || []).find(c => c.type === ELEM) : null
  /* 🔴 条数必须走 **AST 的插值节点**（`type === 5`，值是 `content.content`）：
     `textOf` 对 `{{ }}` 拿到的是 `[object Object]`（插值节点在模板 AST 里是个对象），
     拿它判"含 s.tools.length"**永远为假** —— 那条断言会恒红；反过来写成判"含
     `[object Object]`"就是恒绿。两种都错，所以只能读插值节点自己。 */
  let countOnSummary = false
  if (tsum) {
    walk(tsum, c => {
      if (c.type === 5 && c.content && c.content.content === 's.tools.length') countOnSummary = true
    })
  }
  assert(toolsFold.length === 1 && !!tsum && countOnSummary,
    `⑦ 🔴 收起态的标题行自己写明**有几条**（\`工具清单（{{ s.tools.length }} 个）\`；`
    + `面板 ${toolsFold.length} 块 / summary ${!!tsum} / 插值 ${countOnSummary}）—— `
    + '收起之后管理员只能看见这一行，不写条数就得点开才知道有没有东西')

  const flTxt = firstLine ? textOf(firstLine) : ''
  const flMissing = ['勾选启用', '数据出境口径', '一个启用中的能力包', '平台才会把它装配给模型']
    .filter(w => !flTxt.includes(w))
  assert(!!firstLine && flMissing.length === 0,
    `⑦ 🔴 面板首行是**逐字**原文（含三个 \`<strong>\` 与「平台才会把它装配给模型」，`
    + `实测缺：${flMissing.join('、') || '无'}）—— 标题行上那句是**短版**结论，`
    + `这里一个字节都没删：两句都在是**有意的**（短版管"一眼看见"，原文管"照着做对"），`
    + '⛔ 但别把原文也改成短版（那样"为什么"就只剩浮层一条路）')

  const rulesBtns = []
  walk(ast, n => {
    if (n.type === ELEM && n.tag === 'button' && /rulesOpen\s*=\s*true/.test(dirSource(n, 'on') || '')) {
      rulesBtns.push(n)
    }
  })
  const rOwner = rulesBtns.length === 1 ? pm.get(rulesBtns[0]) : null
  assert(rulesBtns.length === 1 && !!rOwner && rOwner.tag === 'summary',
    `⑦ 🔴 「ⓘ 查看装配完整规则」是那个 \`<summary>\` 的**直接子元素**（取到 ${rulesBtns.length} 颗，`
    + `父元素 ${rOwner ? rOwner.tag : '(无)'}）—— 这是用户 2026-09-30 拍的口径：入口挂在标题行上，`
    + '**收起也看得见**。⚠️ 也别塞进旁边那个 `.ext-dim` 的 span 里：⑧ 是拿"按钮的父元素"'
    + '当那一行来读三件事的（父元素变成 span ⇒ 三句话不在里面 ⇒ ⑧ 红）')
  assert(rulesBtns.length === 1 && /click\.prevent/.test(dirSource(rulesBtns[0], 'on') || ''),
    '⑦ 🔴 那颗按钮带 `@click.prevent`（少了它，`<summary>` 的**默认动作**就会跟着跑 —— '
    + '点「查看规则」的同时把行区抖开/收起；`.prevent` **不会**挡住我们自己的 '
    + '`rulesOpen = true`，浮层照开）—— ⚠️ 判据只钉 `click.prevent` 这一个词：'
    + '`⑧` 只判 `rulesOpen = true`，少了 prevent 它**照样绿**')

  /* ══ (i) 🆕 2026-10-01 第四批：**服务卡整卡折叠**（PRD §6.5）══════════════════════
     把每张服务卡折成"卡头一行 + 默认收起的正文"。这一批的命门**不是**"折没折"，
     而是**折起来之后，"模型那边其实是空的"还说不说得出口**：

       | 东西 | 第四批之后 | 掉了会怎样 |
       |---|---|---|
       | 卡头那行警示（`.ext-card-warn`） | ✅ 新增，收起也看得见 | 装配 0 个工具、全屏一句报错都没有 |
       | 卡内条件横幅（`.chat-banner.warn`） | ✅ 留在卡里（展开可见） | 同上，且卡头那行失去依据 |
       | 状态胶囊 | ✅ 挪进卡头（本来就给"一眼扫"用） | — |
       | 失败原文 `.ext-msg` | ✅ **挪到卡外**（见 ⑧(d)） | stdio 排错唯一出口要多点一次 |

     ⚠️ 下面这一节的**每一条**都要能在"卡头警示行"上打红（M52~M60）——
     写不出变异的断言就是空断言。 */
  const cardSum = cardFold
    ? (cardFold.children || []).find(c => c.type === ELEM && c.tag === 'summary') : null
  /* (i)-1 卡头**是**那块折叠的 `<summary>`：整卡真的折了（而不是"加了个 class 摆样子"）。 */
  assert(!!cardSum && pm.get(cardSum) === cardFold,
    `⑦ 🔴 服务卡头就是卡折叠自己的 \`<summary>\`（取到卡头：${!!cardSum}）—— `
    + '整卡折叠的全部机械凭据就这一条：卡头不在 `<details>` 里，正文就是**永远展开**的，'
    + '而屏上看起来一切正常（这正是"文件里改了、界面没动"最省事的成因）')

  /* (i)-2 卡**正文**真的在卡折叠里。缺了它，"正文被留在 `<details>` 外面 ⇒ 默认收起
     从来没发生过"是**全绿**的。用「服务 ID 输入框」当正文的代表（它一定在正文里，且
     全屏只此一处）。 */
  const idInput = modelEls('v-model="s.id"')
  /* ⚠️ 判"躲在 `.ext-fold-in` 里"**不够**：把那个 wrapper 留在 `<details>` **外面**
     （class 一模一样）时正文照样看得见，而"收起可见"这条判据会**假绿**
     （它只看 class token，不知道包裹层挂在谁身上）⇒ 必须再钉一句"那个 wrapper 的父元素
     就是卡折叠本身"。 */
  const nearestFoldIn = (n) => {
    let cur = n
    while (pm.has(cur)) {
      cur = pm.get(cur)
      if (cur.type === ELEM && hasClass(cur, 'ext-fold-in')) return cur
    }
    return null
  }
  const cardIn = cardFold
    ? (cardFold.children || []).find(c => c.type === ELEM && hasClass(c, 'ext-fold-in')) : null
  assert(idInput.length === 1
    && hasAncestorWithClass(idInput[0], 'ext-fold-card')
    && !visibleWhileCollapsed(idInput[0])
    && !!cardIn && pm.get(nearestFoldIn(idInput[0])) === cardFold,
    `⑦ 🔴 卡正文真的在卡折叠**里**（服务 ID 输入框：实得 ${idInput.length} 处；`
    + `有卡折叠祖先 ${idInput.filter(n => hasAncestorWithClass(n, 'ext-fold-card')).length}；`
    + `收起可见 ${idInput.filter(visibleWhileCollapsed).length}；包裹层挂对了 `
    + `${!!cardIn && !!nearestFoldIn(idInput[0]) && pm.get(nearestFoldIn(idInput[0])) === cardFold}）—— `
    + '只把卡头包进 `<details>` 而正文留在外面（标签张冠李戴），屏上就是"折叠点了没反应"')

  /* (i)-3 🔴 **本批命门**：卡头那行同源警示。五条一起判，缺一条都允许一种真故障。 */
  const warns = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-card-warn')) warns.push(n) })
  const warn = warns.length === 1 ? warns[0] : null
  /* ⚠️ 两条都**必须**先判元素在不在：变异把横幅/警示行整块删掉时 `…[0]` 是 `undefined`，
     `dirSource` 会读 `node.props` ⇒ **抛栈** ⇒ 退出码非 0 却一条 ❌ 都没有 ⇒
     `mutate.js` 判 `broken`，读起来像"这条变异没意义"（本轮 M13/M63 实测踩过）。 */
  const norm = (s) => String(s || '').replace(/\s+/g, '')
  const bannerIf = gapBanner.length ? norm(dirSource(gapBanner[0], 'if')) : ''
  const warnIf = warn ? norm(dirSource(warn, 'if')) : ''
  assert(warns.length === 1 && !!warn && pm.get(warn) === cardSum,
    `⑦ 🔴🔴 卡头有一行「不会装配」警示、且它是那个 \`<summary>\` 的**直接子元素**`
    + `（实得 ${warns.length} 条，父元素 ${warn && pm.get(warn) ? pm.get(warn).tag : '(无)'}）—— `
    + '它是**收起态下唯一的**"模型那边其实是空的"信号。⚠️ 直接子元素是承重的：'
    + 'CSS 那条 `.ext-fold-card>summary>.ext-card-warn` 也是 `>`，'
    + '中间包一层 wrapper 就两边一起静默（断言与样式同年同月同日死，谁也发现不了）')
  assert(!!warn && warnIf !== '' && warnIf === bannerIf,
    `⑦ 🔴🔴 卡头警示的显示条件与卡内横幅**逐字同源**（归一化空白后比较：`
    + `卡头 ${warnIf || '(无)'} / 横幅 ${bannerIf || '(无)'}）—— `
    + '两处各写一份条件，漂移形态是"横幅报了、卡头没报"或反过来，'
    + '而**两种都看着对**；⚠️ 比较前先把空白全都归一化掉：逐字比会把无害的重排判红')
  assert(!!warn && /missingEgress/.test(warnIf) && /packGap/.test(warnIf),
    '⑦ 🔴🔴 卡头那条判据**行为式**地同时引用 `missingEgress` 与 `packGap` —— '
    + '别只比字符串（同 ⑥(b) 的写法）：条件可以写成 `!!missingEgress(s).length || !!packGap(s)`，'
    + '也能重排成一个 helper，钉写法就会**假红**')
  assert(!!warn && !/chat-banner/.test(staticClass(warn)),
    '⑦ 🔴🔴 卡头那行**不是** `.chat-banner`（`ext-card-warn` 是独立 class）—— '
    + '两个理由：① 横幅是块级（整行 flex），塞进卡头那一行是灾难；'
    + '② 上面 ⑦(h) 是按 `.chat-banner` 取横幅的，共用 class ⇒ 取到 2 条 ⇒ 那节当场红')
  const warnInIf = []
  walk(ast, n => {
    if (n.type !== ELEM) return
    const s = dirSource(n, 'if')
    if (s && /cardWarn\s*\(/.test(s)) warnInIf.push(s)
  })
  assert(warnInIf.length === 0,
    `⑦ 🔴 \`cardWarn(\` **不出现在任何 \`v-if\` 里**（实得 ${warnInIf.length} 处）—— `
    + '文案函数只管"说什么"，⛔ 不许它决定"显不显示"：那样改一句措辞就能让收起态静默，'
    + '而改文案的人根本不知道自己在动判据（这也正是上面那条"逐字同源"要守的东西）')

  /* (i)-4 卡头**逐字**含四件事：服务 ID / 传输方式 / 启用状态 / 工具条数（用户拍板）。
     🔴 必须走 AST 的**插值节点**（`type === 5`）：`textOf` 对 `{{ }}` 拿到的是
     `[object Object]` ⇒ 拿它判"含 s.tools.length"**永远为假**（断言恒红），
     反过来判含 `[object Object]` 就是恒绿。两种都错。 */
  const sumExprs = []
  if (cardSum) {
    walk(cardSum, c => { if (c.type === 5 && c.content) sumExprs.push(String(c.content.content || '')) })
  }
  /* ⚠️ 判断用**子串**而不是相等：插值节点记的是**整条表达式**（`s.id || '（未命名）'`、
     `isStdio(s) ? 'stdio' : 'http'`）—— 拿 `includes(w)` 对元素相等就是"永远缺失"。 */
  const sumExprSrc = sumExprs.join(' | ')
  const wantExprs = ['s.id', 'isStdio(s)', 's.enabled', 's.tools.length']
  const missExprs = wantExprs.filter(w => !sumExprSrc.includes(w))
  assert(!!cardSum && missExprs.length === 0,
    `⑦ 🔴 卡头逐字交代四件事：服务 ID / 传输方式 / 启用状态 / 工具条数（实测缺：`
    + `${missExprs.join('、') || '无'}）—— 收起之后管理员**只能**看见这一行，`
    + '少一件就得点开才知道（这是用户 2026-10-01 亲自拍的那一档"信息最全"）')

  /* (i)-5 卡头那几颗按钮：都在 summary 子树里、都带 `.prevent`。
     `<summary>` 的默认动作**不看 target** ⇒ 少了 `.prevent` 就是"点一下检测，卡片被弹开"。
     🔄 🆕 第五批：卡头多了一颗**胶囊按钮**（点开检测原文，见 ⑧(f)）⇒ 判据从"恰好两颗"
     改成"**一颗都不许漏 `.prevent`** + 那两颗**身份**按钮（检测 / 移除）真的在"。
     ⛔ 别退回数数字：`=== 2` 这种写法在加一颗按钮时就红，而它红的原因与"漏了 prevent"
     毫不相干 —— 计数不认身份。 */
  const headBtns = []
  if (cardSum) {
    walk(cardSum, c => { if (c.type === ELEM && c.tag === 'button') headBtns.push(c) })
  }
  const noPrevent = headBtns.filter(b => !/click\.prevent/.test(dirSource(b, 'on') || ''))
  const headHandlers = headBtns.map(b => dirSource(b, 'on') || '').join(' | ')
  assert(headBtns.length >= 2 && noPrevent.length === 0
    && /probe\(s, si\)/.test(headHandlers) && /delServer\(si\)/.test(headHandlers),
    `⑦ 🔴 卡头那几颗按钮（检测 / 移除 / 🆕 那张状态胶囊）都在 \`summary\` 子树里且**都带** `
    + `\`@click.prevent\`（实得 ${headBtns.length} 颗，缺 prevent 的 ${noPrevent.length} 颗）—— `
    + '`<summary>` 的默认动作不看 target：漏一颗就是"点检测（或点胶囊）把卡片弹开/收起"，'
    + '而这几颗在第四批之前**零覆盖**（⑦(h) 只钉了 ⓘ 那一颗，且是按 rulesOpen 过滤的）')

  /* (i)-6 新卡自动展开是**命令式**的（用户拍板），⛔ 不是响应式绑定。
     `:open` 那种写法本轮**已实测**会坑：值一变真，Vue 就摘 `open` ⇒ 用户往 ID 框打
     第一个字时卡片当场弹回关闭。所以这里既判"命令式写对了"，也判"没有绑定的 open"。
     ⚠️ 全文件的 `:open` 由 (a) 那条（`opened.length === 0`）兜底 —— 它扫的是全部
     `.ext-fold`，`open` 只可能出现在折叠上，两条不重复劳动。 */
  const addFn = fnSrc('addServer')
  assert(!!addFn && /nextTick\s*\(/.test(addFn) && /\.open\s*=\s*true/.test(addFn),
    '⑦ 🔴 「新建的那张卡自动展开」是**命令式**的（`addServer` 里 `nextTick` 之后写 '
    + '`.open = true`）—— 它是"建完就填"的一次性动作，不参与渲染、不被读回；'
    + '⛔ 别改成 `:open="!s.id"` 这类绑定：值是响应式的，用户打第一个字时卡片会弹回去')

  /* (i)-7 🔴 CSS 真的挂上了：**两边都在**。类名拼错（`.ext-fold-crad`）今天
     **所有闸门都不红** —— pytest 只约束取值（字号 / 间距 / 颜色），不判"这条规则存在"。
     ⚠️ 同时钉住那条规则用的是**子选择器**：它和 (i)-3 的"直接子元素"是一对，
     断言的承重性完全取决于 CSS 是不是也这么写的。 */
  const cssPath = path.join(REPO, 'src/octoever/static/css/agent.css')
  const css = fs.existsSync(cssPath) ? fs.readFileSync(cssPath, 'utf8') : ''
  assert(cardFold && /\.ext-fold-card\b/.test(css),
    `⑦ 🔴 卡折叠的样式真在 \`agent.css\` 里（读到 ${!!css}，命中 ${/\.ext-fold-card\b/.test(css)}）—— `
    + '模板里有 `ext-fold-card`、CSS 里拼成别的字 ⇒ 卡头那行警示会**继承 600 字重、'
    + '跟按钮挤在同一行**，而所有闸门全绿（pytest 只管取值，不管规则在不在）')
  assert(/\.ext-fold-card\s*>\s*summary\s*>\s*\.ext-card-warn/.test(css),
    '⑦ 🔴 卡头警示那条 CSS 用的是**子选择器**（`.ext-fold-card>summary>.ext-card-warn`）—— '
    + '它不是风格：上面 (i)-3 要求"警示行是 `summary` 的直接子元素"，'
    + '而 CSS 一旦是后代选择器，中间真包一层 wrapper 时**样式照旧生效、断言才红**，'
    + '两边就不再是同一件事了（现在的写法是"包一层 ⇒ 两边一起坏"）')
}

// ══ ⑧ 「外部工具」屏第二批：说明搬迁 + 每卡状态胶囊（2026-09-30，PRD 第 2 批）══════
// 这一批把恒在的**七行灰字**收成「一行结论 + ⓘ 浮层」，并给每张服务卡加一枚状态胶囊。
// 三条最值钱的不变式（每一条都对应一个真实故障形状）：
//   ① **胶囊只回答"这一行通没通"**：三态**全部**由 `probeMsg` / `probeOk` 派生。
//      ⛔ 不许拿 `status.servers_ready`（那是**全平台**的合计就绪数）冒充单行状态 ——
//      那会让"这一行从没检测过"看起来像"这一行正常"，正是 PRD §1④ 点名的那条。
//      也⛔ 不许给它加持久状态：后端**不存**检测结果，会话态是有意的，且**写进了 title**
//      （不写，管理员会以为"结果丢了"而反复重测 —— 每次重测都是一次真出站请求）。
//   ② **失败原文必须有一个能选中复制的落点**（那行 `.ext-msg`）：胶囊是**回执**，
//      ⛔ 不是替代品。收进折叠 = 排错要多点一次；改 toast = 自动消失、**选不中、复制不了**
//      （PRD §1④ 逐字点了这条：那是 stdio 排错的**唯一出口**）。
//   ③ **屏上留动作，浮层放依据**：那一行仍要把三件事都点名（"我该做什么"），
//      搬进浮层的是"为什么要三件 / 只读性算什么"。两边各写一份必然漂移。
{
  const { descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const pm = parentMap(ast)
  const sf = sfc.compileScript(descriptor, { id: 'z' }).content
  const jsAst = parser.parse(sf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const code = blankComments(sf, jsAst.comments)
  const fnSrc = (name) => {
    let out = ''
    walkJs(jsAst, n => {
      if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) out = code.slice(n.start, n.end)
    })
    return out
  }
  const textOf = (n) => {
    const out = []
    walk(n, c => {
      if (c.type === TEXT || c.type === 5) out.push(c.content || '')
      else if (c.type === EXPR) out.push(String((c.content && c.content.content) || ''))
    })
    return out.join('')
  }
  /* 🔴 与 ⑦ 段同款（各有一份 `pm` ⇒ 助手也各要一份）：绝对式的 `hasFoldAncestor`
     在整卡折叠之后**没有判别力**（卡折叠是所有东西的公共祖先）。详见 ⑦ 段那段注释。 */
  const hasAncestorWithClass = (n, cls) => {
    let cur = n
    while (pm.has(cur)) {
      cur = pm.get(cur)
      if (cur.type === ELEM && hasClass(cur, cls)) return true
    }
    return false
  }
  const visibleWhileCollapsed = (n) => !hasAncestorWithClass(n, 'ext-fold-in')
  const els = (cls) => {
    const out = []
    walk(ast, n => { if (n.type === ELEM && hasClass(n, cls)) out.push(n) })
    return out
  }

  /* (a) 屏上那一行：**仍把三件事都点名**，且这件事只有一处（阳性对照）。 */
  const btns = () => {
    const out = []
    walk(ast, n => { if (n.type === ELEM && n.tag === 'button') out.push(n) })
    return out
  }
  const rulesBtns = btns().filter(b => /rulesOpen\s*=\s*true/.test(dirSource(b, 'on') || ''))
  assert(rulesBtns.length === 1,
    `⑧ 🔴 顶部那行有一颗「ⓘ 查看装配完整规则」的按钮（实得 ${rulesBtns.length}）—— `
    + '只有文案没有入口，完整规则从此没人看得到（PRD §1①(a)：搬走的原文必须**还回得去**）')
  /* 按钮的**父元素**就是那一行 —— 按"含这颗按钮"取，⛔ 不按类名取。
     🆕 2026-09-30 第三批把那一行从 `.ext-inline`（自己一行）搬成了工具清单面板的
     `<summary>`（用户拍的口径：收起也看得见入口）⇒ 这一节**一个字都不用改**，
     因为它本来就只依赖"按钮的父元素"这个**关系**，⛔ 不依赖父元素叫什么名字。
     （这正是当初写成关系式而不是类名式的价值：搬一回家，判据跟着走。） */
  const row = rulesBtns.length === 1 ? pm.get(rulesBtns[0]) : null
  const rowTxt = row ? textOf(row) : ''
  const missing = ['勾选启用', '数据出境口径', '一个启用中的能力包'].filter(w => !rowTxt.includes(w))
  assert(row && missing.length === 0,
    '⑧ 🔴 屏上那一行仍把**三件事**都点名（勾选启用 / 数据出境口径 / 一个启用中的能力包，'
    + `实测缺：${missing.join('、') || '无'}）—— 收纳的是**依据**，⛔ 不是"少说一件事"：`
    + '读完这一行就该能照着把装配做对（少写一条 = 管理员做完前两条、模型那边照样是空的）')
  assert(!!row && !rowTxt.includes('只读性'),
    '⑧ 🔴 「只读性不是装配条件」这类**依据**在浮层里、不在屏上（顶部那一行实测'
    + `${rowTxt.includes('只读性') ? '仍含' : '不含'}）—— 屏上留动作、浮层放依据；`
    + '两处各说一遍就会出现"屏上说的"与"浮层里说的"不一致，而人只可能照其中一处行动')

  /* (b) 浮层：同形同源（复用 `.ext-sk-mask`）+ 逐字保留被搬走的**依据** + 三种关法齐。 */
  const masks = els('ext-sk-mask')
  const rulesMask = masks.filter(m => /rulesOpen/.test(dirSource(m, 'if') || ''))
  assert(rulesMask.length === 1,
    `⑧ 🔴 「装配完整规则」浮层复用既有那套遮罩（\`.ext-sk-mask\` + v-if，实得 ${rulesMask.length}）—— `
    + '⛔ 本屏不许有第二套遮罩（PRD §1⑨ 硬约束；第二套 = 又多一份要各自维护的关法）')
  const r0 = rulesMask[0]
  assert(!!r0 && /click\.self/.test(dirSource(r0, 'on') || ''),
    '⑧ 🔴 点遮罩关闭用 `@click.self` —— 少了 `.self`，在浮层正文里拖选文字就会把它关掉')
  const rTxt = r0 ? textOf(r0) : ''
  const lostDocs = ['准不准把数据发出去', '模型看不看得见', '只读性'].filter(w => !rTxt.includes(w))
  assert(!!r0 && lostDocs.length === 0,
    '⑧ 🔴 浮层里逐字留着被搬走的**依据**（①② 管发不发得出去 / ③ 管看不看得见 / '
    + `只读性不是装配条件，实测缺：${lostDocs.join('、') || '无'}）—— PRD §1①(a) 点名的三条`
    + '"不写进需求就会被顺手删掉"；屏上收了、浮层里又没有 = 原文真丢了')
  const rBtns = []
  if (r0) walk(r0, n => { if (n.type === ELEM && n.tag === 'button') rBtns.push(n) })
  assert(rBtns.some(b => /rulesOpen\s*=\s*false/.test(dirSource(b, 'on') || '')),
    '⑧ 🔴 浮层头部那颗 ✕ 真的能关（点遮罩 / Esc / ✕ 三种关法少了这一个，用户只能去点遮罩）')
  /* 🔴 **全屏只有一个 keydown 监听器**（两个浮层共用）：各挂各的 = 将来多一个浮层就漏摘
     一个，而"漏摘"的症状是**每次进出本屏都多一个监听器**（不报错，只在下一次按 Esc 时
     同时关掉两个不该同时关的）。 */
  const keydowns = code.match(/addEventListener\('keydown'/g) || []
  assert(keydowns.length === 1,
    `⑧ 🔴 全屏只有一个 keydown 监听器（两个浮层共用，实得 ${keydowns.length} 个）—— `
    + '各挂各的就要各自摘干净，而"只挂不摘"只在进出本屏第二次按 Esc 时才显形')
  const esc = fnSrc('_extOverlayEsc')
  /* 🆕 第五批：第三个浮层（检测原文）进来了 ⇒ 判据从"两个"扩成"**三个都认**"，
     且**守卫**与**关闭列表**两处都要有它：只关不守 = 没开浮层时空按 Esc 也会跑一遍
     （本屏输入框很多，那一下本该什么都不做）。 */
  /* 🆕 第五批：**两个位置各判一次**，⛔ 别只判"函数里出现过 `msgOpen`" —— 守卫
     (`if (!… && !msgOpen.value) return`) 与关闭列表 (`msgOpen.value = null`) 是两件事，
     只写守卫不写关闭 = **Esc 关不掉新浮层**，而"函数里有没有 `msgOpen`"照样为真（假绿）。 */
  assert(!!esc && /rulesOpen\.value\s*=\s*false/.test(esc) && /noticeOpen\.value\s*=\s*false/.test(esc)
    && /msgOpen\.value\s*=\s*null/.test(esc)
    && /if\s*\([^)]*msgOpen\.value[^)]*\)\s*return/.test(esc),
    '⑧ 🔴 共用的 Esc 处理函数**三个开关都认**（`noticeOpen` / `rulesOpen` / `msgOpen`），'
    + '且**守卫与关闭列表两处都有** —— 只认一个，另外两个浮层就只能靠点遮罩关掉；'
    + '只写守卫不写关闭 = 那个浮层 Esc 关不掉，而"函数里提到了 msgOpen"照样为真')

  /* (c) 状态胶囊：判据**只**是这一条服务的回执，⛔ 不碰全局就绪数。
     🆕 2026-09-30 **翻案批**：回执已由后端记着（`mcp_ext/probe_state.py`，进程内 + 时间戳）
     ⇒ 刷新 / 换个管理员 / 换台机器进屏**都还在**，不再是会话态。所以这里多了一条
     **负断言**：⛔ 文案里不许再出现"后端不存这个状态 / 本次会话" —— 那句话现在是**假的**，
     而假话的代价是管理员在结果其实还在时反复重测（本屏每次检测都是一次真出站请求）。 */
  const chip = fnSrc('probeChip')
  assert(!!chip && /s\.probeMsg/.test(chip) && /s\.probeOk/.test(chip) && /s\.probeStale/.test(chip),
    '⑧ 🔴 胶囊的判据就是**这一条服务的回执**（`s.probeMsg` / `s.probeOk` / `s.probeStale`）—— '
    + '取到 probeChip：' + (chip.length > 0))
  assert(chip.length > 0 && !/servers_ready|status\./.test(chip),
    '⑧ 🔴 ⛔ 胶囊**不许**引用 `status.servers_ready` 这类**全局**计数：它是平台级合计，'
    + '与"这一张卡的这一次检测"不是一件事 —— 拿它冒充，会让"这一行从没检测过"'
    + '看起来像"这一行正常"（PRD §1④ 逐字点了这条）')
  assert(!/后端不存这个状态|本次会话/.test(chip),
    '⑧ 🔴 ⛔ 胶囊的 tooltip 不许再说"后端不存这个状态 / 本次会话内"—— 回执现在是'
    + '**持久**的（进程内 + 时间戳），那句话成了假的；而假话会让管理员在结果其实还在时'
    + '反复重测（本屏每次检测都是一次**真出站请求**）')
  const states = ['未检测', '连接正常', '连接失败', '上次检测'].filter(w => !chip.includes(w))
  assert(states.length === 0,
    `⑧ 🔴 四态文案齐（未检测 / ✅ 连接正常 / ❌ 连接失败 / ⏱ 上次检测 …，实测缺：${states.join('、') || '无'}）—— `
    + '少一态就是把两种不同的情况合并成一种，而其中一种是"不知道"、另一种是"坏了"')
  /* 🔴 **过期那一档必须是中性 `unk`**（⛔ 不是 `err`）："很久以前失败过一次"不等于
     "现在不通"，染红会把真故障稀释成背景噪音（满屏红 = 没有红）。 */
  const staleCls = (chip.match(/if\s*\(\s*s\.probeStale\s*\)[\s\S]*?cls:\s*'(\w+)'/) || [])[1]
  assert(staleCls === 'unk',
    `⑧ 🔴 过期（>24h）那一档走**中性**档 \`unk\`（实测 ${staleCls || '没找到过期分支'}）—— `
    + '它说的不是"现在不通"，只是"这句话不该再当结论"；染红 = 把真故障稀释成噪音')
  /* 🔴 2026-10-01 第四批**极性翻转**：胶囊原来钉的是"不在任何折叠里"（那时它在卡顶、
     折叠面板之外）。整卡折叠之后，它随卡头进了 `summary` ⇒ **收起态可见**才是对的
     （它本来就是给"一眼扫完所有服务"用的）。判据换成「收起态可见」+ **配对阳性对照**：
     卡正文里的控件（服务 ID 输入框）**必须**收起不可见 —— 没有这一半，
     "正文压根没被折起来"会让上面那半**照样绿**（胶囊本来就在外面）。 */
  const chips = els('ext-badge').filter(n => /probeChip/.test(dirSource(n, 'bind') || ''))
  /* ⚠️ `els()` 是按 **class token** 过滤的，别拿它找标签（`els('input')` 恒空 ——
     这正是"配对对照"那一半第一次跑就红的原因）。这里按 tag 走。 */
  const idIn = []
  walk(ast, n => {
    if (n.type === ELEM && n.tag === 'input' && dirSource(n, 'model') === 'v-model="s.id"') idIn.push(n)
  })
  assert(chips.length === 1 && visibleWhileCollapsed(chips[0]) && idIn.length === 1
    && !visibleWhileCollapsed(idIn[0]),
    `⑧ 🔴 胶囊在**收起态可见**的那一层（实得 ${chips.length} 枚，收起可见 `
    + `${chips.filter(visibleWhileCollapsed).length} 枚）—— 一进屏就要看得见通没通；`
    + `🔴 配对对照：卡正文（服务 ID 输入框 ${idIn.length} 处，收起可见 `
    + `${idIn.filter(visibleWhileCollapsed).length} 处）必须**收起不可见** —— `
    + '少了这一半，"正文根本没被折起来"会让上面那半照样绿')

  /* (d) 检测回执那一行（🔄 **2026-10-01 第五批就地翻案**）。
     🔴 它以前**就是**失败原文的落点；现在它只活 10 秒（用户原话：「提示信息不会过会就消失吗？
     我看目前也是持久的，这不对：✅ 连通，对方提供 1 个工具」）⇒ 落点搬到卡头那颗胶囊
     （点开的浮层，见 (f)）。这里改成钉**瞬态契约**：那一行还在、还在折叠外，
     但它的显示必须由**两件事**共同决定 —— "有没有回执"（`s.probeMsg`）与
     "现在要不要显示"（`s.flash`）。少了后半截 = 又变回永久，正是用户报的那个 bug。 */
  const probes = els('ext-msg')
    .filter(n => (dirSource(n, 'if') || '').includes('s.probeMsg'))
  assert(probes.length === 1,
    `⑧ 🔴 检测回执那一行仍在（\`v-if\` 里含 \`s.probeMsg\` 的 \`.ext-msg\`，实得 ${probes.length} 处）`
    + '—— "点完检测立刻看到结果"这件事不该被搬到别处（浮层是**回看**，不是当场回执）')
  assert(probes.length === 1 && /s\.flash/.test(dirSource(probes[0], 'if') || ''),
    '⑧ 🔴 那一行是**瞬态**：`v-if` 里必须**同时**有 `s.probeMsg`（回执在不在）与 `s.flash`'
    + '（现在要不要显示）—— 少了 `s.flash` 就变回"永久挂在那里"，而用户报的正是这个'
    + '（"状态持久化是对的，提示信息不该也是持久的"）')
  /* 🔴 第四批：判据从"不在折叠里"升级成"**收起态看得见**" —— 更强，
     而且第四批正是为了这一条才把它挪到 `</details>` **之后**（在卡内会随卡收起）。 */
  assert(probes.length === 1 && visibleWhileCollapsed(probes[0]) && !/mask/.test(staticClass(probes[0])),
    '⑧ 🔴 那一行在**收起就看得到、浮层外**（是卡片上的普通红字）—— 它必须是"点完检测'
    + '就往那一看"的位置，多一层就多一次点击，而排错那一刻人已经不知道该点哪里了'
    + '（第四批为它专门挪出卡折叠：挪回卡内 ⇒ 排错前先点一次展开）')

  /* (e) 🆕 **回执的接送两端**（2026-09-30 翻案批，`mcp_ext/probe_state.py` 的前端半边）。
     ① 那句话由 `probeMsgOf` **一处**拼、`probe()` 与 `fromApi()` 共用；
     ② `fromApi` 只灌回执，⛔ 不把发现结果（工具清单 / 入参）顺回来；
     ③ 会话字段⛔ 不进 `save()` 的载荷。 */
  const probeFn = fnSrc('probe')
  const fromApiFn = fnSrc('fromApi')
  const msgFn = fnSrc('probeMsgOf')
  assert(!!msgFn && /stdioLine\(/.test(msgFn),
    '⑧ 🔴 `probeMsgOf` 真的回显这次实际起的 argv（`stdioLine`）—— 成功与失败两个分支都靠它，'
    + '`FileNotFoundError` 的两三种来源（命令不在 PATH / 工作目录不存在）只能靠 argv 区分')
  assert(/probeMsgOf\(/.test(probeFn) && /probeMsgOf\(/.test(fromApiFn),
    '⑧ 🔴 `probe()`（当场看到的）与 `fromApi()`（刷新后读回来的）**共用** `probeMsgOf` —— '
    + '各拼一遍的漂移形态是"两句话对不上"，而两处**都看着对**（实得 probe='
    + `${/probeMsgOf\(/.test(probeFn)} fromApi=${/probeMsgOf\(/.test(fromApiFn)}）`)
  assert(/probe_state/.test(fromApiFn),
    '⑧ 🔴 `fromApi` 读的是 `GET` 下发的 `probe_state`（第四个只读附加键）—— '
    + '⛔ 不是拿 `status` 里的全局数去顶（那是平台级合计，PRD §1④ 逐字点了这条）')
  const mixed = ['toolReasons', 'toolNotes', 'paramHints', '.tools.push']
    .filter(w => fromApiFn.includes(w))
  assert(!!fromApiFn && mixed.length === 0,
    '⑧ 🔴 `fromApi` **只**灌「回执」那几格，⛔ 不碰**发现结果**（实测混进了：'
    + `${mixed.join('、') || '无'}）—— 工具清单与入参是对方**这一刻**的快照，`
    + '顺回来就是第二份事实源、必然与对方漂移（它们有自己的 TTL 通道）')
  const saveFn = fnSrc('save')
  const leaked = ['probeAt', 'probeStale', 'probeMsg', 'probeOk'].filter(w => saveFn.includes(w))
  assert(!!saveFn && leaked.length === 0,
    '⑧ 🔴 回执字段（`probeAt` / `probeStale` / `probeMsg` / `probeOk`）⛔ **不进 `save()` 的载荷**'
    + `（实测进去了：${leaked.join('、') || '无'}）—— 它们是回执、不是配置，`
    + '后端 `PUT` 也不认（只写自己的白名单）')

  /* ── (f) 🆕 2026-10-01 第五批：**提示行是瞬态**（10 秒）+ 原文改由胶囊点开 ────────
     用户原话：「服务检测之后，状态是实现了持久化，但是提示信息不会过会就消失吗？
     我看目前也是持久的，这不对：✅ 连通，对方提供 1 个工具」。
     🔴 这一段的核心是把**两个东西**分开钉死（它们从第五批起寿命不同）：
       · `s.probeMsg` = 回执（后端记着、刷新还在、上面 (c) 的三态全靠它）—— 不许动；
       · `s.flash`    = **这一行现在要不要显示** —— 只有它瞬态，且**只有 `flashMsg` 能开**。
     ⛔ 三条禁令对应三个真实故障形状（都做成了变异）：
       ① `fromApi` 里调 `flashMsg`/`setProbeMsg` ⇒ **刷新之后那行又长出来**（用户报的现场）；
       ② `probe()` 里绕过 `setProbeMsg` 直接赋值 ⇒ 那条路径的提示行**永不消失**；
       ③ `flashMsg` 少了 `clearTimeout` ⇒ 连点两次检测时，第 1 个定时器把**第 2 条**消息掐掉
          （"有时候一闪而过"，最难复现的那种）。 */
  const flashFn = fnSrc('flashMsg')
  const setMsgFn = fnSrc('setProbeMsg')
  const openFn = fnSrc('openMsg')
  assert(!!flashFn && /clearTimeout/.test(flashFn),
    '⑧ 🔴 `flashMsg` 开新闪现前**先收掉上一次的定时器**（`clearTimeout`）—— 少了它，'
    + '连点两次「检测」时第 1 个定时器会在第 2 条消息刚露头时把它掐掉，'
    + '症状是"有时候一闪而过"，而它**只在手快的时候**出现')
  /* 🔴 `flash` 只有**一个**打开点。数的是"全文件几处把它置真"，不是"有没有写对" ——
     多出来的那处通常就是 `fromApi` 或某个 `probe()` 分支里顺手加的。 */
  const flashOn = (code.match(/\.flash\s*=\s*true/g) || []).length
  assert(flashOn === 1 && !!flashFn && flashFn.includes('.flash = true'),
    `⑧ 🔴 \`flash\`（"这一行现在要不要显示"）**只有 \`flashMsg\` 能打开**`
    + `（全文件 \`.flash = true\` 实得 ${flashOn} 处）—— 多一处 = 那条路径的提示行`
    + '又变回永久，而它长得和正常一模一样')
  assert(!!setMsgFn && /s\.probeMsg\s*=/.test(setMsgFn) && /flashMsg\(/.test(setMsgFn),
    '⑧ 🔴 `setProbeMsg` 两件事一起做：**写回执** + **开一次闪现**（⛔ 别只写回执 —— '
    + '那就是"红字挂在那儿不走"）')
  /* 🔴 `probe()` 的**每一条出口**都要走 `setProbeMsg`：只剩"开跑前清空"那一处直接赋值
     （它的右值是空串，所以它自己不会渲染出东西来）。漏掉一条出口 = 那条路径的提示行永久。 */
  const directWrites = [...probeFn.matchAll(/s\.probeMsg\s*=\s*([^\n;]+)/g)]
    .map(m => m[1].trim()).filter(v => v !== "''" && v !== '""')
  assert(!!probeFn && directWrites.length === 0 && (probeFn.match(/setProbeMsg\(/g) || []).length >= 4,
    `⑧ 🔴 \`probe()\` 的**四条出口**（本地拦下 / 成功 / 失败 / catch）都走 \`setProbeMsg\` —— `
    + `实测直接赋值的还有：${directWrites.join(' / ') || '无'}`
    + `（\`setProbeMsg(\` 实得 ${(probeFn.match(/setProbeMsg\(/g) || []).length} 处，应 ≥ 4）`)
  /* ⚠️ 判的是 `flash` **这个词**（不是 `flashMsg(`）：光写 `flash: rc ? true : false`
     一样是"刷新后那行又长出来"（而且它连定时器都没有 ⇒ 永久）。`blankComments` 已经把
     注释涂白，所以这里不会误伤注释里那句"⛔ 别在这个函数里调 `flashMsg`"。 */
  assert(!/flash/i.test(fromApiFn),
    '⑧ 🔴 `fromApi`（刷新 / 保存后读回来的那条路）⛔ **一个字都不许碰闪现** —— '
    + '它一碰，刷新之后那行提示信息就**又长出来**，而那正是用户报的现场'
    + '（"状态持久化是对的，提示信息不该也是持久的"）')
  let unmountSrc = ''
  walkJs(jsAst, n => {
    if (n.type === 'CallExpression' && n.callee && n.callee.name === 'onBeforeUnmount') {
      unmountSrc += code.slice(n.start, n.end) + '\n'
    }
  })
  assert(/clearTimeout/.test(unmountSrc) && /_msgTimers/.test(unmountSrc),
    '⑧ 🔴 离屏时把没到点的闪现定时器收掉（**同一个** `onBeforeUnmount` 里清 `_msgTimers`）—— '
    + '⛔ 别为它新挂一个 `onBeforeUnmount`：本屏已经因为"各挂各的"踩过一次')
  /* 🔴 胶囊**是可点的**：原文的落点从"卡片下方那行红字"（只活 10 秒）搬到它身上。
     `.prevent` 是承重的：`<summary>` 的默认动作**不看 target** —— 少了它就是
     "点胶囊看原文，顺手把卡片抖开/收起"（与卡头那两颗按钮同一个坑）。 */
  const clickable = els('ext-badge')
    .filter(n => /probeChip/.test(dirSource(n, 'bind') || ''))
  const chipClick = clickable.length ? (dirSource(clickable[0], 'on') || '') : ''
  assert(clickable.length === 1 && /click/.test(chipClick) && /\.prevent/.test(chipClick)
    && /openMsg\(/.test(chipClick),
    `⑧ 🔴 卡头那颗胶囊**点得开原文**（实测 \`${chipClick || '（没有 @click）'}\`）—— `
    + '那一行红字只活 10 秒，原文的落点就是它；少了 `.prevent` 则点一下会把卡片抖开')
  assert(!!openFn && /s\.probeMsg/.test(openFn),
    '⑧ 🔴 `openMsg` 的守卫是 `s.probeMsg`（**有没有回执**，⛔ 不是"通没通"）—— '
    + '成功那一行也带着 STDIO 实际起的 argv，只让失败档能点开 = 把成功档的排错信息弄丢；'
    + '而没有回执时点开只是一个空盒子')
  assert(!!fnSrc('delServer') && /msgOpen/.test(fnSrc('delServer')),
    '⑧ 🔴 删掉正在看原文的那张卡时**顺手关掉浮层**（`delServer` 里认 `msgOpen`）—— '
    + '否则它继续显示一个已经不在屏上的服务的原文')
  /* 🔴 浮层正文**逐字**就是回执那句话，⛔ 不在浮层里另拼一句结论（两处各拼一遍必然漂移）。
     ⚠️ 读插值**必须**走 AST 节点（`type === 5` 的 `content.content`）：本段那个 `textOf`
     对它拿到的是 `[object Object]`，拿它判"是不是逐字"会**恒绿**（false-green 第 24 类同款）。 */
  const interps = (n) => {
    const out = []
    walk(n, c => { if (c.type === 5 && c.content && c.content.content) out.push(c.content.content) })
    return out
  }
  const overlayMsgs = els('ext-msg').filter(n => hasAncestorWithClass(n, 'ext-sk-mask'))
  assert(overlayMsgs.length === 1
    && interps(overlayMsgs[0]).join('|') === 'msgOpen.probeMsg',
    `⑧ 🔴 浮层里的原文**逐字**就是 \`msgOpen.probeMsg\`（实得 `
    + `${overlayMsgs.length} 处，插值 ${JSON.stringify(interps(overlayMsgs[0] || {}))}）—— `
    + '在这一层另拼一句结论（"连接失败"之类）就会与回执漂移，而两处**都看着对**')

  /* ── (g) 🆕 2026-10-01「移除即保存」─────────────────────────────────────────
     用户原话：「为啥我点击移除了服务，再次刷新又出现了啊」。
     事后核过：落库那条路**没坏**（后端 `save_config` 是**纯按载荷整份重建**，
     没有"按 id 合并"，前端也只发一份 `servers`）。真正的形状是**草稿模型**：
     「移除」只把卡片从草稿里拿掉，写回只有底部那颗按钮 —— 而"这张卡从画面上消失了"
     与"存进去了"在**屏幕上长得一模一样**，用户只能靠刷新才发现，那时已经晚了。
     ⇒ 用户拍的口径：二击确认之后**当场写回**。这一段钉四条：
       ① 模板上必须写 `@click="save()"`（写成 `save` 会把 `MouseEvent` 当真值传进去）；
       ② 🔴 **成功才把卡拿掉** —— `splice` 一律发生在 `await save(` **之前**；
       ③ 写回**仍然只有一条路径**（同一个 `save()`；全文件只有一个 PUT）；
       ④ 够不着写回条件时**退回草稿模型并明说没落库**，⛔ 不发一个注定 400 的请求。 */
  const saveBtnClick = (btns().map(b => dirSource(b, 'on') || '').find(s => /save\(/.test(s))) || null
  /* ⛔ 这条**必须**读 AST，不能拿正则扫全文：本文件上方（以及 `.vue` 里）逐字写着
     「⛔ 不能写 `@click="save"`」这句注释，扫全文会把它当成故障报出来。 */
  assert(!!saveBtnClick && /save\(\)/.test(saveBtnClick),
    `⑧ 🔴 保存按钮上写的是 \`@click="save()"\`（实测 \`${saveBtnClick || '（没找到接 save 的按钮）'}\`）—— `
    + '`@click="save"` 会把 `MouseEvent` 当成第一个实参，而**事件对象是个真值** ⇒ '
    + '`servers.map is not a function` 当场炸（`Array.isArray` 兜底只是第二道防线）')
  const delFn = fnSrc('delServer')
  assert(!!delFn && /await\s+save\(/.test(delFn),
    '⑧ 🔴 「移除」是**当场写回**的（`delServer` 里必须出现 `await save(`）—— '
    + '退回"只改草稿、等底部那颗按钮"就是用户报的那个现象复活：'
    + '卡片从画面上消失、库里还在，而**屏幕上看不出这个区别**')
  /* 🔴🔴 这一段的命门：**成功才把它从画面上拿掉**。落到写法上就是 —— `delServer` 里
     **每一处** `splice(i, 1)` 都必须落在一个**会 `return` 的提前分支**里（未保存的新卡 /
     本地闸门拦下），而成功路径上**一次都不删**：那张卡是靠 `save()` 末尾那次重读
     **自己消失**的。
     ⚠️ 判据**不能**写成"`splice` 的下标都小于 `await save(`" —— 那种比法把
     "在发请求前顺手删一下"也放过去了（它的 `splice` 同样在 `await save(` 之前），
     而**那正是**要挡的写法。用变异 M77 验过：下标式判据对它**恒绿**。
     反过来的写法在**成功时看不出任何差别**，失败时就是"屏幕上没了、库里还在"。 */
  const splices = [...delFn.matchAll(/splice\(i, 1\)/g)].map(m => m.index)
  const guarded = splices.length >= 2 && splices.every((p, k) => {
    const seg = delFn.slice(p, k + 1 < splices.length ? splices[k + 1] : delFn.length)
    return /\breturn\b/.test(seg)
  })
  assert(guarded,
    `⑧ 🔴🔴 \`delServer\` 里**每一处** \`splice(i, 1)\` 都落在一条**会 return 的提前分支**里`
    + `（实测 ${splices.length} 处）—— 写回失败时那张卡必须**留在原地**（画面与库里永远一致）；`
    + '先删后写 = 失败时回到"屏幕上没了、库里还在"，而它**成功时的样子完全正常**，'
    + '所以这条只在**网络/后端出问题**的那一天才现形')
  assert(/if\s*\(\s*!\s*s\.id\s*\)/.test(delFn) && (delFn.match(/splice\(i, 1\)/g) || []).length >= 2,
    '⑧ 🔴 从没保存过的**新卡**（`id` 是空串）只从草稿里拿掉、⛔ **不发请求** —— '
    + '库里根本没有它，白写一次整份配置会顺手把这一屏别的草稿改动也落库')
  assert(!!fnSrc('srvWritable') && /every\(srvWritable\)/.test(delFn),
    '⑧ 🔴 写回前先过一道**本地粗筛**（`srvWritable`，比后端 `validate` **更松**）—— '
    + '这一屏上还有填不完整的卡时，整份 PUT 必被 400；'
    + '宁可退回草稿模型 + 明说"没有写入"，也别发一个注定失败的请求'
    + '（那会变成"点了移除、卡片还在、还多一句红字"，比原来的毛病更难懂）')
  assert(/saving\.value/.test(delFn),
    '⑧ 🔴 `delServer` 认 `saving` 这个**重入闸** —— 两次落库叠在一起时，'
    + '后一次是按**旧下标**算出来的清单，会把前一次刚删掉的那张卡**又写回去**'
    + '（而且两次都是 200 绿的）')
  const delBtn = btns().find(b => /delServer\(/.test(dirSource(b, 'on') || ''))
  /* ⚠️ 这颗按钮上有**三个** `:bind`（`:class` / `:disabled` / `:title`），而 `dirSource`
     只返回**第一个**（实测拿到的是 `:class`）⇒ 这里得把所有 bind 拼起来。 */
  const delDisabled = delBtn
    ? (delBtn.props || []).filter(x => x.type === 7 && x.name === 'bind')
      .map(x => (x.loc && x.loc.source) || '').join(' ')
    : ''
  assert(!!delBtn && /disabled/.test(delDisabled) && /saving/.test(delDisabled),
    `⑧ 🔴 落库期间那颗「移除」是**禁用的**（实测 \`${delDisabled || '（没有 :disabled）'}\`）—— `
    + '不禁 = 用户可以在请求飞在半空时再点一次，而那一下算的是同一个下标')
  /* 🔴 写回**仍然只有一条路径**：全文件只有一处 PUT，且它在 `save()` 体内。
     这条钉的是"以后有人图省事，在 `delServer` 里另写一份 fetch"。 */
  const saveFn2 = fnSrc('save')
  assert((code.match(/method:\s*'PUT'/g) || []).length === 1 && /method:\s*'PUT'/.test(saveFn2)
    && /servers:\s*list\.map\(/.test(saveFn2),
    `⑧ 🔴 整屏仍然**只有一条写路径**（全文件 \`method: 'PUT'\` 实得 `
    + `${(code.match(/method:\s*'PUT'/g) || []).length} 处，且载荷在 \`save()\` 里按 \`list.map\` 构造）—— `
    + '「移除即保存」多出来的只是**触发点**，⛔ 不是第二条载荷构造；'
    + '两份载荷形状迟早漂移，而漂移的那一份**不会报错**、只会写坏配置')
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
    /* ⚠️ 锚**必须带上容器**（`<div … class="chat-banner warn"`）：第四批的卡头警示行
       与它**逐字共用**同一个 v-if 源串（那是有意的，见 (i)-3）⇒ 只锚那句就是 2 次命中、
       被 `anchorError` 直接拒收。 */
    ['<div v-if="missingEgress(s).length || packGap(s)" class="chat-banner warn"',
     '<div v-if="false" class="chat-banner warn"'],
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

  /* ⚠️ 翻案批（2026-09-30）重锚：那句话改由 `probeMsgOf` 一处拼之后，
     本条的宿主从"失败分支里那句 `+ stdioLine(d)`"换成了"**失败分支是不是还走 `probeMsgOf`**"。
     判据的**意图没变**（失败的原文里必须有实际起的 argv），变的只是它落在哪一段代码上。
     ⛔ 别因为"锚点没了"就把它改成一个不会红的动作 —— 那就成了一条假绿。 */
  ["M19 探针失败分支又自己拼那句短消息（绕开 `probeMsgOf` ⇒ argv 没了，FileNotFoundError 只能靠猜）",
   "src/views/ExtView.vue", [
    ["      setProbeMsg(s, probeMsgOf(receiptOf(d)), false)\n    } else {",
     "      setProbeMsg(s, '❌ ' + (d.error || '检测失败'), false)\n    } else {"],
  ], ["失败分支**自己不再拼**那句"]],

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
    ["onMounted(() => window.addEventListener('keydown', _extOverlayEsc))\n", ""],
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
  /* 🆕 2026-10-01 第四批：红节点跟着判据走 —— 那句话改成了"仍在卡里、一展开就看得到"
     （整卡折叠之后，"在折叠外面"已不可能；见 ⑦(f) 那段翻案注释）。 */
  ], ["仍在卡里、且**一展开就看得到**"]],

  ["M33 收起态的条数换成另一套口径（标题替管理员说假话：说 3 条、发出去 2 条）",
   "src/views/ExtView.vue", [
    ["const allowCount = computed(() => (cfg.value.allowText || '')\n  .split('\\n').map(x => x.trim()).filter(Boolean).length)",
     "const allowCount = computed(() => (cfg.value.allowText || '').length)"],
  ], ["白名单条数与 `save()` **同一条口径**"]],

  /* ── ⑧ 第二批：说明搬迁 + 状态胶囊（2026-09-30）────────────────────────── */

  ["M34 胶囊改看 `status.servers_ready`（全局就绪数冒充单行状态：没检测过看起来像正常）",
   "src/views/ExtView.vue", [
    ["  if (!s.probeMsg) {\n    return { cls: 'unk', text: '未检测',",
     "  if (!(status.value || {}).servers_ready) {\n    return { cls: 'unk', text: '未检测',"],
  ], ["胶囊**不许**引用"]],

  ["M35 删掉检测回执那一行（「有了胶囊就不用红字了」⇒ 点完检测**当场看不到结果**，"
   + "只剩一颗没变过的胶囊，人得自己想到去点它）",
   "src/views/ExtView.vue", [
    ["        <div v-if=\"s.probeMsg && s.flash\" class=\"ext-msg\" :class=\"s.probeOk ? 'ok' : 'err'\">{{ s.probeMsg }}</div>\n",
     ""],
  ], ["检测回执那一行仍在"]],

  ["M36 浮层里那三条**依据**被删掉（屏上收了、浮层里又没有 = 被搬走的原文真丢了）",
   "src/views/ExtView.vue", [
    ["          <div class=\"ext-sk-group\">\n            只读性<strong>不是装配条件</strong>：远端怎么标只影响这里的提示（「对方标为可写」才是值得留意的\n            —— 那是对方逆着自己利益说的唯一一句话），装不装只看上面那三条。\n          </div>\n",
     ""],
  ], ["浮层里逐字留着被搬走的**依据**"]],

  ["M37 屏上那一行少说一件事（③ 没了 ⇒ 管理员做完前两条、模型那边照样是空的）",
   "src/views/ExtView.vue", [
    ["③ 这个工具有<strong>一个启用中的能力包</strong>",
     "③ 这个工具<strong>已经建过包</strong>"],
  /* ⚠️ 第三批把这条的**红节点**换了：那句话现在住**面板首行**（标题行上是短版），
     所以它红的是"面板首行仍是逐字原文"。标题行那一份由 M51 守着。 */
  ], ["面板首行是**逐字**原文"]],

  ["M38 两个浮层各挂一个 keydown 监听（将来多一个浮层必漏摘：每次进出本屏多一个监听器）",
   "src/views/ExtView.vue", [
    ["onMounted(() => window.addEventListener('keydown', _extOverlayEsc))\n",
     "onMounted(() => window.addEventListener('keydown', _extOverlayEsc))\nonMounted(() => window.addEventListener('keydown', _extOverlayEsc))\n"],
  ], ["全屏只有一个 keydown 监听器"]],

  /* ⚠️ M39 在翻案批里**极性反转**：原来红的是"删掉了'后端不存这个状态'那句说明"，
     现在红的是"**又说回**那句假话"（回执已经是持久的了）。 */
  ["M39 胶囊的 tooltip 又说回「后端不存这个状态」（翻案前的假话：结果其实还在，管理员却反复重测）",
   "src/views/ExtView.vue", [
    ["             title: '检测结果：连通（' + ago + '）。点这颗胶囊看这次检测的原文'",
     "             title: '本次会话内的检测结果：连通。后端不存这个状态，保存或刷新页面后回到「未检测」'"],
  ], ["不许再说"]],

  /* ── 翻案批：状态胶囊持久化（2026-09-30）────────────────────────────────── */

  ["M40 `probeMsgOf` 不再回显实际起的 argv（失败原文短一截，FileNotFoundError 两种来源分不出来）",
   "src/views/ExtView.vue", [
    ["  const line = stdioLine(d)\n", "  const line = ''\n"],
  ], ["回显这次实际起的 argv"]],

  ["M41 `fromApi` 顺手把**发现结果**也灌回来（工具入参变第二份事实源，与对方漂移）",
   "src/views/ExtView.vue", [
    ["        probeMsg: rc ? probeMsgOf(rc) : '',\n",
     "        probeMsg: rc ? probeMsgOf(rc) : '',\n        paramHints: (rc && rc.param_hints) || {},\n"],
  ], ["不碰**发现结果**"]],

  ["M42 过期那一档染红（把「很久以前失败过」说成「现在不通」：真故障被稀释成噪音）",
   "src/views/ExtView.vue", [
    ["    return { cls: 'unk', text: '⏱ 上次检测 ' + ago,",
     "    return { cls: 'err', text: '⏱ 上次检测 ' + ago,"],
  ], ["过期（>24h）那一档走**中性**档"]],

  ["M43 回执字段混进 `save()` 的载荷（回执被当成配置发上去）",
   "src/views/ExtView.vue", [
    ["          transport: isStdio(s) ? 'stdio' : 'http', tools: toolsOf(s),",
     "          transport: isStdio(s) ? 'stdio' : 'http', tools: toolsOf(s), probeAt: s.probeAt,"],
  ], ["不进 `save()` 的载荷"]],

  ["M44 `fromApi` 把回执那个键名读错（永远读不到 ⇒ 整个持久化**静默失效**，与「从没检测过」长得一样）",
   "src/views/ExtView.vue", [
    ["      const rc = (d.probe_state || {})[s.id] || null",
     "      const rc = (d.probeStatus || {})[s.id] || null"],
  ], ["读的是 `GET` 下发的 `probe_state`"]],

  ["M45 过期档不复述「上次检测 + 时刻」（只说「过期了」，管理员不知道那是多久以前）",
   "src/views/ExtView.vue", [
    ["text: '⏱ 上次检测 ' + ago,", "text: ago,"],
  ], ["四态文案齐"]],

  /* ── 第三批：工具清单折叠（2026-09-30）──────────────────────────────────── */

  /* 🔴🔴 M46 的锚 = **逐字**那 15 行条件告警横幅（含 `{{ }}` 插值与两处 `'、'`）。
     ⚠️ `改` 那一份**必须补上 `</div></details>`** 把标签配平 —— 只补开头两个标签的话
     `@vue/compiler-sfc` 的解析会先崩，`mutate.js` 判 `broken`（退出码非 0，但**一条
     ❌ 都没有**），读起来像"这条变异没意义"，而其实它只是没跑起来。
     ⚠️ 两份都写成**模板串字面量**（⛔ 不许用外部 const 拼：`mutate.js` 是把 MUTATIONS
     那段源码切片后 `new Function` 求值的，引用的变量在它那儿**不存在**）。 */
  ["M46 🔴🔴 把那条**条件告警横幅**也折进**第二层**面板（本批的命门：卡头说「展开这一行看怎么修」，展开却还是看不见）",
   "src/views/ExtView.vue", [
    [`              <div v-if="missingEgress(s).length || packGap(s)" class="chat-banner warn" style="margin:0 0 6px">
                <div v-if="missingEgress(s).length">
                  ⚠️ <strong>{{ missingEgress(s).join('、') }}</strong> 勾了<strong>启用</strong>，
                  却还没声明<strong>数据出境口径</strong> —— 这一条不表态就不装配（不表态 = 不允许）。
                </div>
                <div v-if="packGap(s)">{{ packGap(s) }}</div>
                <div v-if="draftableTools(s).length" style="margin-top:6px">
                  <button class="ext-btn" @click="draftPacks(s)"
                          :title="draftableTools(s).length
                            ? '按工具名各建一个同名的能力包（装配名与后端合成时一致）。草稿默认【启用】，说明与入参规矩留空 —— 请到下面的能力包列表里补充，或把不想要的停用。保存后才生效'
                            : '先给上面的工具选好数据出境口径：没表态的工具不该生成包'">
                    <span v-html="Icons.plus"></span> 为这 {{ draftableTools(s).length }} 个可用工具各建一个能力包
                  </button>
                </div>
              </div>
`,
     `              <details class="ext-fold ext-fold-banner"><div class="ext-fold-in">
                <div v-if="missingEgress(s).length || packGap(s)" class="chat-banner warn" style="margin:0 0 6px">
                  <div v-if="missingEgress(s).length">
                    ⚠️ <strong>{{ missingEgress(s).join('、') }}</strong> 勾了<strong>启用</strong>，
                    却还没声明<strong>数据出境口径</strong> —— 这一条不表态就不装配（不表态 = 不允许）。
                  </div>
                  <div v-if="packGap(s)">{{ packGap(s) }}</div>
                  <div v-if="draftableTools(s).length" style="margin-top:6px">
                    <button class="ext-btn" @click="draftPacks(s)"
                            :title="draftableTools(s).length
                              ? '按工具名各建一个同名的能力包（装配名与后端合成时一致）。草稿默认【启用】，说明与入参规矩留空 —— 请到下面的能力包列表里补充，或把不想要的停用。保存后才生效'
                              : '先给上面的工具选好数据出境口径：没表态的工具不该生成包'">
                      <span v-html="Icons.plus"></span> 为这 {{ draftableTools(s).length }} 个可用工具各建一个能力包
                    </button>
                  </div>
                </div>
              </div></details>
`],
  ], ["展开一次就看得到"]],

  ["M47 工具清单面板少一个 `ext-fold`（行区摊在屏上 = 本批白做，而屏上看着一切正常）",
   "src/views/ExtView.vue", [
    ['<details class="ext-fold ext-fold-tools">', '<details class="ext-fold-off ext-fold-tools">'],
  /* ⛔ **别**改成把 `<details>` 换成 `<div>`：`hasClass`/`hasAncestorWithClass` 只看
     class token、**不看 tag**（事实 10）⇒ 那样只会红 ⑦(a) 的"每个 .ext-fold 的 class
     都挂在 <details> 自己身上"，而被判 `wrong`（红的不是这条）。
     🆕 2026-10-01 第四批：红节点**换锚**了 —— 原来挂的是"工具行都落在折叠面板的子树里"，
     而那句判据在整卡折叠之后**恒真**（卡折叠是所有东西的公共祖先）⇒ 它再红不了。
     现在挂的是"落在**哪一块**面板里"那一条（判 `ext-fold-tools` 这个独占 class）。 */
  ], ["都落在**工具清单面板**的子树里"]],

  ["M48 工具清单面板默认展开（补一个 `open` —— 「默认收起」就是本批的全部意义）",
   "src/views/ExtView.vue", [
    ['<details class="ext-fold ext-fold-tools">', '<details class="ext-fold ext-fold-tools" open>'],
  ], ["没有一块折叠面板带 open 属性"]],

  ["M49 🔴 `ⓘ` 那颗按钮少了 `@click.prevent`（点「查看规则」把行区一起抖开/收起）",
   "src/views/ExtView.vue", [
    ['@click.prevent.stop="rulesOpen = true"', '@click="rulesOpen = true"'],
  /* ⚠️ ⑧ 只判 `rulesOpen = true` ⇒ 少了 `.prevent` 它**照样绿**；这条变异专为
     ⑦ 那条 `/click\.prevent/` 而生（少了它，那条断言就是一条没人红的空断言）。 */
  ], ["点「查看规则」的同时把行区抖开/收起"]],

  ["M50 标题行不再写条数（收起之后只能看见这一行，不写就得点开才知道有没有东西）",
   "src/views/ExtView.vue", [
    ['工具清单（{{ s.tools.length }} 个）', '工具清单'],
  /* ⚠️ 断言必须走 **AST 插值节点**（`type === 5`）—— `textOf` 读 `{{ }}` 拿到的是
     `[object Object]`，拿它判就会恒绿，这条变异报 `empty` 而其实是判据废了（事实 9）。 */
  ], ["收起态的标题行自己写明**有几条**"]],

  ["M51 标题行上的**短版结论**少说一件事（③ 没了 ⇒ 收起时看不见 ⇒ 做完前两条也一样是空的）",
   "src/views/ExtView.vue", [
    ['② 数据出境口径 ③ 有一个启用中的能力包', '② 数据出境口径'],
  ], ["屏上那一行仍把**三件事**都点名"]],

  /* ── 第四批：服务卡整卡折叠（2026-10-01）──────────────────────────────────
     ⚠️ 卡头警示行与卡内横幅的 `v-if` **逐字相同**（那是有意的，见 (i)-3）⇒
     只想改其中一个的锚必须**连着容器**一起写（`<span … class="ext-card-warn">` /
     `<div … class="chat-banner warn"`），否则 `anchorError` 直接拒收（2 次命中）。 */
  ["M52 卡头那行警示的显示条件与卡内横幅**各写一份**（漂移成「横幅报了、卡头没报」）",
   "src/views/ExtView.vue", [
    ['<span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">',
     '<span v-if="false" class="ext-card-warn">'],
  ], ["卡头警示的显示条件与卡内横幅**逐字同源**"]],

  ["M53 把那行警示**挪进正文**（收起时看不见 ⇒ 命门信号没了 ↔ 只剩卡内横幅）",
   "src/views/ExtView.vue", [
    [`            <span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">
              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修
            </span>
          </summary>
          <div class="ext-fold-in">`,
     `          </summary>
          <div class="ext-fold-in">
            <span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">
              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修
            </span>`],
  ], ["卡头有一行「不会装配」警示"]],

  ["M54 把卡**正文**留在 `<details>` 外面（卡头折了、正文永远是展开的 = 默认收起从未发生）",
   "src/views/ExtView.vue", [
    [`            <span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">
              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修
            </span>
          </summary>
          <div class="ext-fold-in">`,
     `            <span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">
              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修
            </span>
          </summary>
        </details>
          <div class="ext-fold-in">`],
    [`          </div>
        </details>
        <!-- 🆕 第五批：**这一行只活 10 秒**`,
     `          </div>
        <!-- 🆕 第五批：**这一行只活 10 秒**`],
  ], ["卡正文真的在卡折叠**里**"]],

  ["M55 卡头「检测」少了 `@click.prevent`（点一下检测，卡片被弹开/收起）",
   "src/views/ExtView.vue", [
    ['@click.prevent.stop="probe(s, si)"', '@click="probe(s, si)"'],
  ], ["卡头那几颗按钮"]],

  ["M56 胶囊被包进一层折叠容器（等价：把它拖进卡正文 ⇒ 收起时看不见通没通）",
   "src/views/ExtView.vue", [
    [`            <button class="ext-badge ext-pbtn" :class="probeChip(s).cls"
                    :title="probeChip(s).title"
                    @click.prevent.stop="openMsg(s)">{{ probeChip(s).text }}</button>`,
     `            <div class="ext-fold-in"><button class="ext-badge ext-pbtn" :class="probeChip(s).cls"
                    :title="probeChip(s).title"
                    @click.prevent.stop="openMsg(s)">{{ probeChip(s).text }}</button></div>`],
  ], ["胶囊在**收起态可见**的那一层"]],

  ["M57 把检测回执那一行折起来（点完检测**当场**看不到结果：卡片收起时它不在屏上）",
   "src/views/ExtView.vue", [
    ['        <div v-if="s.probeMsg && s.flash" class="ext-msg" :class="s.probeOk ? \'ok\' : \'err\'">{{ s.probeMsg }}</div>',
     '        <div class="ext-fold-in"><div v-if="s.probeMsg && s.flash" class="ext-msg" :class="s.probeOk ? \'ok\' : \'err\'">{{ s.probeMsg }}</div></div>'],
  ], ["那一行在**收起就看得到、浮层外**"]],

  ["M58 卡头不再写「N 个工具」（收起之后这一行是唯一能看到条数的地方）",
   "src/views/ExtView.vue", [
    ["{{ s.enabled ? '● 启用中' : '○ 未启用' }} · {{ s.tools.length }} 个工具",
     "{{ s.enabled ? '● 启用中' : '○ 未启用' }}"],
  ], ["卡头逐字交代四件事"]],

  ["M59 卡折叠补一个**静态** `open`（默认全部收起 = 本批的全部意义）",
   "src/views/ExtView.vue", [
    ['<details class="ext-fold ext-fold-card">', '<details class="ext-fold ext-fold-card" open>'],
  ], ["没有一块折叠面板带 open 属性"]],

  /* 🔴 这一条守的是**实测过的那条推理**：`:open` 是响应式的，值一变真 Vue 就摘 `open`
     ⇒ 用户往 ID 框打第一个字，卡片当场弹回关闭。两处编辑**缺一不可**：
     只改模板（不改 addServer）的话 (i)-6 照样绿，这条变异就漏掉了真正的坏形状。 */
  ["M60 🔴 新卡自动展开退化成**响应式绑定**（`:open=\"!s.id\"` —— 打第一个字卡片就弹回去）",
   "src/views/ExtView.vue", [
    ['<details class="ext-fold ext-fold-card">',
     '<details class="ext-fold ext-fold-card" :open="!s.id">'],
    ['  if (last) { last.open = true; last.scrollIntoView({ block: \'nearest\' }) }',
     '  if (last) { last.scrollIntoView({ block: \'nearest\' }) }'],
  ], ["没有一块折叠面板带 open 属性", ".open = true"]],

  ["M61 卡头不再是 `<summary>`（换成 `<div>` ⇒ 它不再跟着卡一起收放）",
   "src/views/ExtView.vue", [
    ['<summary class="ext-card-title">', '<div class="ext-card-title">'],
    [`            <span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">
              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修
            </span>
          </summary>`,
     `            <span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">
              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修
            </span>
          </div>`],
  ], ["服务卡头就是卡折叠自己的", "卡头逐字交代四件事"]],

  ["M62 🔴 让**文案函数**决定可不可见（`v-if=\"cardWarn(s)\"` —— 改一句措辞就能让收起态静默）",
   "src/views/ExtView.vue", [
    ['<span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">',
     '<span v-if="cardWarn(s)" class="ext-card-warn">'],
  ], ["不出现在任何 `v-if` 里", "卡头警示的显示条件与卡内横幅**逐字同源**"]],

  ["M63 卡头那行改用 `.chat-banner`（块级横幅塞进卡头；同时让 ⑦(h) 取到 2 条横幅）",
   "src/views/ExtView.vue", [
    ['<span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">',
     '<span v-if="missingEgress(s).length || packGap(s)" class="chat-banner">'],
  ], ["卡头那行**不是**"]],

  ["M64 把 STDIO 那条黄警折进**第二层**折叠（卡头写着 stdio，可「跑第三方代码」那句话再也看不到）",
   "src/views/ExtView.vue", [
    [`              <div class="ext-note" style="margin:4px 0 8px;padding-left:0">
                ⚠️ STDIO = 在<strong>本平台服务器上</strong>启动一个本地子进程，以
                <code>octoever</code> 用户身份在容器内运行<strong>任意代码</strong>。
                请只接入<strong>你信任的包</strong>。
              </div>`,
     `              <details class="ext-fold"><summary>说明</summary><div class="ext-fold-in">
              <div class="ext-note" style="margin:4px 0 8px;padding-left:0">
                ⚠️ STDIO = 在<strong>本平台服务器上</strong>启动一个本地子进程，以
                <code>octoever</code> 用户身份在容器内运行<strong>任意代码</strong>。
                请只接入<strong>你信任的包</strong>。
              </div>
              </div></details>`],
  ], ["一展开就看得到"]],

  ["M65 卡头警示那条 CSS 改成**后代**选择器（模板包一层就静默失效，断言与样式不再同一件事）",
   "../src/octoever/static/css/agent.css", [
    ['.ext-fold-card>summary>.ext-card-warn{', '.ext-fold-card>summary .ext-card-warn{'],
  ], ["卡头警示那条 CSS 用的是**子选择器**"]],

  ["M66 模板里的类名拼错（CSS 里没有 `.ext-fold-card` ⇒ 卡头样式整条不生效，而所有闸门全绿）",
   "src/views/ExtView.vue", [
    ['<details class="ext-fold ext-fold-card">', '<details class="ext-fold ext-fold-crad">'],
  ], ["卡折叠的样式真在"]],

  /* ── 第五批：检测提示行改瞬态（10 秒）+ 原文改由胶囊点开（2026-10-01）──────────
     用户原话：「状态是实现了持久化，但是提示信息不会过会就消失吗？我看目前也是持久的，
     这不对：✅ 连通，对方提供 1 个工具」。M67~M74 八条 = (f) 那一段断言的**唯一**红。
     🔴 这一批的故障形状有个共同点：**每一处都长得和正确版本几乎一样** —— 少一个
     `&& s.flash`、少一句 `clearTimeout`、少一行关闭，屏上都不会报错，只会"有时候怪怪的"。 */
  ["M67 `v-if` 丢掉 `&& s.flash`（提示行又变永久 —— 用户报的**就是这一条**）",
   "src/views/ExtView.vue", [
    ['        <div v-if="s.probeMsg && s.flash" class="ext-msg" :class="s.probeOk ? \'ok\' : \'err\'">{{ s.probeMsg }}</div>\n',
     '        <div v-if="s.probeMsg" class="ext-msg" :class="s.probeOk ? \'ok\' : \'err\'">{{ s.probeMsg }}</div>\n'],
  ], ["那一行是**瞬态**"]],

  ["M68 `flashMsg` 少一句 `clearTimeout`（连点两次检测时，第 1 个定时器把第 2 条消息掐掉）",
   "src/views/ExtView.vue", [
    ["  if (old) clearTimeout(old)\n", ""],
  ], ["开新闪现前**先收掉上一次的定时器**"]],

  ["M69 `fromApi` 顺手把那行也显示出来（刷新之后提示行**又长出来** —— 用户原话现场）",
   "src/views/ExtView.vue", [
    ["        probeMsg: rc ? probeMsgOf(rc) : '',\n      })",
     "        probeMsg: rc ? probeMsgOf(rc) : '',\n        flash: true,\n      })"],
  ], ["一个字都不许碰闪现"]],

  ["M70 胶囊不再能点开（那行红字只活 10 秒 ⇒ 原文**再无落点**，连 STDIO 那串 argv 一起丢）",
   "src/views/ExtView.vue", [
    ['                    @click.prevent.stop="openMsg(s)">{{ probeChip(s).text }}</button>',
     '                    >{{ probeChip(s).text }}</button>'],
  ], ["卡头那颗胶囊**点得开原文**"]],

  ["M71 胶囊的 `@click` 少了 `.prevent`（点胶囊看原文，顺手把卡片抖开/收起）",
   "src/views/ExtView.vue", [
    ['@click.prevent.stop="openMsg(s)"', '@click.stop="openMsg(s)"'],
  ], ["卡头那颗胶囊**点得开原文**"]],

  ["M72 浮层里另拼一句结论（两处各拼一遍必然漂移，而两边**都看着对**）",
   "src/views/ExtView.vue", [
    [`            <div class="ext-msg" :class="msgOpen.probeOk ? 'ok' : 'err'">{{ msgOpen.probeMsg }}</div>`,
     `            <div class="ext-msg" :class="msgOpen.probeOk ? 'ok' : 'err'">{{ msgOpen.probeOk ? '连接正常' : '连接失败' }}</div>`],
  ], ["浮层里的原文**逐字**就是"]],

  ["M73 共用的 Esc 关掉了另两个浮层，唯独漏了新这个（Esc 在检测原文上什么都不做）",
   "src/views/ExtView.vue", [
    ["  rulesOpen.value = false\n  msgOpen.value = null\n", "  rulesOpen.value = false\n"],
  ], ["共用的 Esc 处理函数**三个开关都认**"]],

  ["M74 `delServer` 不关浮层（删掉正在看原文的那张卡 ⇒ 浮层继续显示一个已不在屏上的服务）",
   "src/views/ExtView.vue", [
    ["  if (msgOpen.value === s) msgOpen.value = null\n", ""],
  ], ["删掉正在看原文的那张卡时**顺手关掉浮层**"]],

  /* ── 「移除即保存」（2026-10-01）────────────────────────────────────────────
     用户原话：「为啥我点击移除了服务，再次刷新又出现了啊」。落库那条路核过没问题，
     真身是**草稿模型**：卡片从画面上消失 ≠ 库里没了，而这两件事**在屏幕上看不出区别**。
     M75~M81 七条 = (g) 那一段断言的唯一红。
     🔴 这一批的故障形状比第五批更阴：**成功时全都正常**。先删后写、闸门恒真、
     第二条写路径 —— 三种写法在"一切顺利"的那条路上跑出来**一模一样**。 */
  ["M75 保存按钮写成 `@click=\"save\"`（MouseEvent 当真值实参 ⇒ `servers.map` 当场炸）",
   "src/views/ExtView.vue", [
    ['        <button class="ext-btn primary" @click="save()" :disabled="saving">',
     '        <button class="ext-btn primary" @click="save" :disabled="saving">'],
  ], ["保存按钮上写的是"]],

  ["M76 「移除」退回草稿模型（只从画面上拿掉、不落库 —— 用户报的**就是这一条**）",
   "src/views/ExtView.vue", [
    ["  await save(rest, '✅ 已移除服务 ' + s.id + '，下一次问答即生效')\n",
     "  cfg.value.servers.splice(i, 1)\n"],
  ], ["「移除」是**当场写回**的"]],

  ["M77 🔴 先删后写（`splice` 提到 `await save` 之前 —— 失败时屏幕上没了、库里还在，"
   + "而它**成功时的样子完全正常**）",
   "src/views/ExtView.vue", [
    ["  await save(rest, '✅ 已移除服务 ' + s.id + '，下一次问答即生效')\n",
     "  cfg.value.servers.splice(i, 1)\n  await save(rest, '✅ 已移除服务 ' + s.id + '，下一次问答即生效')\n"],
  ], ["都落在一条**会 return 的提前分支**里"]],

  ["M78 本地粗筛写成恒真（这一屏上还有填不完的卡时，整份 PUT 必被 400 —— 卡片没删掉、还多一句红字）",
   "src/views/ExtView.vue", [
    ["  if (!rest.every(srvWritable)) {", "  if (!rest.every(() => true)) {"],
  ], ["写回前先过一道**本地粗筛**"]],

  ["M79 `delServer` 去掉 `saving` 重入闸（第二次落库按**旧下标**算清单 ⇒ 把刚删的那张卡写回去）",
   "src/views/ExtView.vue", [
    ["  if (saving.value) return                       // 整份写入进行中：不收第二次结构性改动\n", ""],
  ], ["`delServer` 认 `saving` 这个**重入闸**"]],

  ["M80 从未保存过的新卡也发请求（白写一次整份配置 ⇒ 顺手把这一屏别的草稿改动也落库）",
   "src/views/ExtView.vue", [
    ["  if (!s.id) { cfg.value.servers.splice(i, 1); return }\n", ""],
  ], ["从没保存过的**新卡**"]],

  ["M81 `delServer` 里另写一个 fetch（第二条写路径：两份载荷形状迟早漂移，而漂移**不报错**）",
   "src/views/ExtView.vue", [
    ["  await save(rest, '✅ 已移除服务 ' + s.id + '，下一次问答即生效')\n",
     "  await save(rest, '✅ 已移除服务 ' + s.id + '，下一次问答即生效')\n"
     + "  await app.api('/api/v1/admin/mcp-ext', { method: 'PUT', body: { enabled: cfg.value.enabled } })\n"],
  ], ["整屏仍然**只有一条写路径**"]],

  /* ── 「服务级导出 / 导入」（2026-10-01 · 第七批）─────────────────────────────
     用户原话：「**服务是不是直接导入导出，这样方便迁移**」。M82~M85 四条 = ③b 那一节
     断言的唯一红。
     🔴 本批的**头号红线**（导出绝不含凭据 · stdio 强制停用 · 撞 id 只跳过）守在
     **后端**：`tests/test_mcp_ext_server_io.py`（那边同样是"没红的用例是空用例"那条铁律）。
     ⛔ 别把它们硬塞进这里 —— `mutate.js` 只跑 JS 检查，改 `.py` 它一条都验不了。 */
  ["M82 `.srv-sec` 的门改成 `moduleOn`（这一节会**凭空建服务**，STDIO 那批还在本机起进程 —— "
   + "靠「外层 tab 恰好只给超管看」兜底 = D25 那个错误的同一形状）",
   "src/views/ExtView.vue", [
    ['      <section v-if="app.canConfigureExternal" class="srv-sec">',
     '      <section v-if="moduleOn" class="srv-sec">'],
  ], ["自己的门是 canConfigureExternal"]],

  ["M83 卡头勾选框去掉 `.prevent`（`.ext-pick` 长在 `<summary>` 里，而 `<summary>` 的默认动作"
   + "**不看 target** ⇒ 点一下勾选把整张卡抖开/收起）",
   "src/views/ExtView.vue", [
    ['@click.prevent.stop @change="toggleSrvPick(s.id)"',
     '@click @change="toggleSrvPick(s.id)"'],
  ], ["勾选框的 @click 带 .prevent"]],

  ["M84 🔴 `doSrvImport` 另开写标志 `srvSaving`（导入与 `save()` 是**同一条整份写路径** ⇒ "
   + "两份互相覆盖，而**两次请求都是 200**、屏幕上什么都看不出来）",
   "src/views/ExtView.vue", [
    ["  saving.value = true; srvMsg.value = ''\n",
     "  srvSaving.value = true; srvMsg.value = ''\n"],
  ], ["doSrvImport 体内置", "全文件没有第二套写标志"]],

  ["M85 🔴 STDIO 那串命令改用 `v-html` 渲染（它是**别人给的**字符串 ⇒ `args` 里可控的内容被当代码跑）",
   "src/views/ExtView.vue", [
    ['<code>{{ stdioCmdLine(d) }}</code>', '<code v-html="stdioCmdLine(d)"></code>'],
  ], ["走 {{ }} 插值", "那条命令⛔ 不用 v-html"]],

]
