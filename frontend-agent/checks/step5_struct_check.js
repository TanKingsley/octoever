/* 「外部工具」屏的能力包编辑面 + 导出/导入 + `skills` 键回环 —— 结构检查。
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = 模板/脚本 AST 结构核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 这条判据守的东西**翻过一次案**（读之前先看这一段）
 *
 * · **2026-09-24（A2 / 步 5）**：用户拍板把能力包编辑面从**本屏**搬到「可用能力」屏。
 *   理由三条（见 `docs/archive/agent-workbench-design.md` §11）：本屏回答"连不连得上"、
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
 * 3. ③b 的 `.srv-sec` 门：这一节**直接写平台配置**，它自己的 `v-if` 必须是
 *    `canConfigureExternal`。靠"这个 tab 恰好只给超管看"来保证，等于把闸门
 *    留在比界面更先生效的地方（D25 那个错误的同一形状）。
 *    🔄 2026-10-01（第三十七批）：这条判据原来落在屏底那节 `.cap-sec` 上，那一节
 *    整条撤下 ⇒ 它**原样搬到 `.srv-sec`**（本屏唯一的导出 / 导入节，形状与理由一字未变）。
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
     · 装配名 `tool_names` = "模型叫不出来这个名字"的答案（后端下发，唯一实现 `tool_name`；
       🔴 批 15 起**数组**，一个能力包可以装 N 个工具）；
     · 孤儿标 = "我的能力包怎么不见了"；
     · 四个控件 = 启用 / 编辑 / 删除（两击）/ 导出勾选 —— 一个不许少。 */
  /* 🔴 批 15 起后端下发的这两个键都**从单项变成了数组**（一个能力包一个工具 → N 个）：
     `sk.tools`（远端工具名）与 `sk.tool_names`（装配名）。两个都要在行上 ——
     ⚠️ 取成旧的单项名（`sk.tool` / `sk.tool_name`）拿到的是 `undefined`、
     被 `|| []` / `|| '（后端没下发装配名）'` **静默兜住** ⇒ 屏上只是"少了两段字"，
     一行报错都没有，而这一格正是「它装上去到底叫什么」的唯一入口（M10 守这条）。 */
  assert(/\{\{\s*\(sk\.tools[^}]*\.join/.test(tpl),
    '① 🔴 行上渲染了**远端工具名** `sk.tools`（后端 `config_for_api` 下发，批 15 起是数组）'
    + '—— 这一格是"我这个包封的是哪个远端工具"的唯一入口')
  assert(/\{\{\s*\(sk\.tool_names/.test(tpl),
    '① 🔴 行上渲染了**装配名** `sk.tool_names`（后端 `config_for_api` 下发）—— '
    + '⛔ 前端绝不自己拼 `mcp__${sid}__${skid}__${tool}`：名字不可反解，拼错了没有任何红灯。'
    + '⚠️ 批 15 起它是**数组**（一个包 N 个工具），读成单项的 `sk.tool_name` 会被'
    + "`|| '（后端没下发装配名）'` 静默兜住")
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
  const platBodies = []       // 含 internal_host_allowlist 的对象字面量（= 平台那两格）
  const srvBodies = []        // 服务那份载荷（= `serverPayload` 返回的对象）
  const fullBodies = []       // 整份载荷（= `{...platPayload(), servers: list.map(serverPayload)}`）
  let payloadObj = null       // 🔴 服务载荷那个对象字面量 —— ② 后半段要它的**源码切片**
  /* 🔄 🔴🆕 第六十二批：定位方式整个换了 —— 第六十一批之前"PUT 只有一份载荷"，
     那个含 `internal_host_allowlist` 的大对象**同时**带着 `servers`，一条 `walk` 就够。
     现在载荷拆成两份（平台两格 / 一个服务），而**服务那份**才是原来这些判据的被测物：
       · 平台那份 = `platPayload()` 返回的对象（含 `internal_host_allowlist`）；
       · 服务那份 = `serverPayload(s)` 返回的对象（整份 / 单卡**共用**这同一个函数）；
       · 整份那份 = `{ ...platPayload(), servers: list.map(serverPayload) }`。
     ⚠️ 三份**必须分别定位**：拿平台那份当服务那份去断言，`keys.includes('tools')` 会
     **全部落空**（恒红，看得见）；反过来拿服务那份当平台那份，`skills` 那条会**恒绿**
     （而它守的正是"静默删光能力包"）。 */
  walkJs(jsAst, n => {
    if (n.type !== 'ObjectExpression') return
    const names = n.properties.filter(p => p.type === 'ObjectProperty' && p.key).map(p => p.key.name)
    if (names.includes('internal_host_allowlist')) platBodies.push(n)
    if (names.includes('servers')
      && n.properties.some(p => p.type === 'SpreadElement'
        && /platPayload\(\)/.test(sf.slice(p.start, p.end)))) fullBodies.push(n)
  })
  walkJs(jsAst, n => {
    if (n.type !== 'FunctionDeclaration' || !n.id || n.id.name !== 'serverPayload') return
    walkJs(n.body || n, m => {
      if (m.type === 'ReturnStatement' && m.argument && m.argument.type === 'ObjectExpression') {
        srvBodies.push(m.argument)
      }
    })
  })

  assert(platBodies.length === 1, `② 找到唯一一处「平台那两格」载荷（找到 ${platBodies.length}）`)
  assert(srvBodies.length === 1,
    `② 找到唯一一处服务载荷（\`serverPayload(s)\` 的返回对象，找到 ${srvBodies.length}）—— `
    + '它是整份写回与单卡写回**共用**的那一份；两处各写一份就是"单卡保存不带 skills"那条静默删库路')
  assert(fullBodies.length === 1,
    `② 整份 PUT 载荷只有一处（\`{ ...platPayload(), servers: list.map(serverPayload) }\`，`
    + `找到 ${fullBodies.length}）—— 它是「把整份草稿交出去」那条路（移除 / 拖拽 / 导入）的载荷`)
  if (srvBodies.length === 1) {
    const obj = srvBodies[0]
    payloadObj = obj
    {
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
  if (fullBodies.length) {
    const keys = fullBodies[0].properties.filter(p => p.type === 'ObjectProperty' && p.key).map(p => p.key.name)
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

// ══ ③ ExtView：**撤下的那一节**不许长回来 + 服务清单的区域外框 + span 是 input 的紧邻后继 ══
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const tpl = stripHtmlComments(descriptor.template.content || '')
  const pm = parentMap(ast)
  // ⚠️ `els` 在本文件是**块内**局部助手（⑧⑨ 各有一份），不是模块级的 —— 这里自己一份。
  const els = (cls) => {
    const out = []
    walk(ast, n => { if (n.type === ELEM && hasClass(n, cls)) out.push(n) })
    return out
  }

  let root = null
  walk(ast, n => {
    if (n.type === ELEM && hasClass(n, 'ext-view')) root = root || n
  })
  assert(!!root, '③ ExtView 根元素带 .ext-view')

  /* 🆕 第三十八批：**服务清单的区域外框**（用户：「我想所有的服务都放在一个大卡片里面……
     比如一个虚线框……突出服务这块属于页面的核心内容」）。
   *  🔴 两条是**一对**，缺一条就是假断言：
   *    ① 只判"类名在" ⇒ 把 class 挂到**别的元素**上照样绿；
   *    ② 判"服务卡的**直接父元素**就是它" ⇒ 这才等于"这些卡真的被框住"。
   *  ⚠️ 服务卡靠**它自己的 `v-for` 原文**认（含 `cfg.servers`），⛔ 不是取"第一张 `.ext-card`"
   *    —— 上面那张「平台开关与现状」卡也是 `.ext-card`。
   *  ⛔ 别给别的元素也挂 `ext-srv-box`（判据是"恰好一处"）；也 ⛔ 别把 `.srv-sec`（导出 /
   *    导入）或 `.ext-msg`（整份保存的回执）挪进框里 —— 它们不是"服务"。 */
  const boxEls = els('ext-srv-box')
  assert(boxEls.length === 1,
    `③ 🔴 \`.ext-srv-box\`（服务清单的区域外框）恰好一处（实得 ${boxEls.length} 个）—— `
    + '它把"这一堆卡是一组、而且是本屏正文"这件事说出来；拆了它屏幕就退回改之前，'
    + '而 build 与其余断言全绿')
  const srvCards = els('ext-card').filter(n => /in\s+cfg\.servers\b/.test(dirSource(n, 'for') || ''))
  const boxParent = srvCards.length === 1 ? pm.get(srvCards[0]) : null
  assert(srvCards.length === 1 && !!boxEls[0] && boxParent === boxEls[0],
    `③ 🔴 服务卡（\`v-for\` 含 \`cfg.servers\` 的 \`.ext-card\`，实得 ${srvCards.length} 张）的`
    + `**直接父元素**就是那个外框（实得 ${boxParent ? '<' + boxParent.tag + '>.' + staticClass(boxParent).trim() : '(没找到)'}）`
    + ' —— 只判"类名在"是恒真的：把 class 挂到别处，卡就露在框外面了')

  /* 🔄 **2026-10-01（第三十七批）：屏底那节「能力包 · 导出 / 导入」整条撤下。**
   *  这一节原来有三条断言（找到 `.cap-sec` / 它是 `.ext-view` 的**后代** / 它自己的门
   *  是 `canConfigureExternal`）。前两条连同那个元素一起没了；**第三条没有消失，它
   *  搬到了 ③b 的 `.srv-sec` 上**（同一个形状、同一条理由 —— 参见本文件头「最贵的三条」
   *  第 3 条）。下面这三条是**撤下**本身的机械凭据：⛔ 不能只靠"人删掉了"。
   *
   *  ⚠️ 判据取**元素 class 词表**（`hasClass` 是逐词 `includes`），⛔ 不是 `tpl.includes('cap-sec')`：
   *  模板里的 HTML 注释被 `stripHtmlComments` 剥掉了，但**脚本段**里的注释还在，
   *  而 `ExtView.vue` 的脚本注释里正逐字写着 `capPicked` / `.cap-sec` 这些**历史**名字
   *  （撤下的记录）。拿原文找 = 自己把自己判红。 */
  let capSecs = 0
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'cap-sec')) capSecs++ })
  assert(capSecs === 0,
    `③ 🔴 模板里**没有** \`.cap-sec\` 节（找到 ${capSecs} 个）—— `
    + '那节「能力包 · 导出 / 导入」已于 2026-10-01 整条撤下（服务级导出本来就带 `skills`，'
    + '两节长得一样只会让人以为要导两次）。⛔ 别把它加回来')

  // 端点侧：脚本里⛔ 不许再打能力包那两条导出 / 导入路由（后端也已删 ⇒ 真打就是 404）。
  // ⚠️ `/skills/test`（试跑）**照旧允许** —— `ExtSkillForm.vue` 还在用它，它不在撤下之列。
  assert(!/mcp-ext\/skills\/(export|import)/.test(src),
    '③ 🔴 脚本里没有 `/skills/export` · `/skills/import` 两条路由（后端已删 ⇒ 留着就是 404）')

  /* 🔴 能力包行的首个子元素必须是 `label.ext-toggle`（**开关独占行首**）。
   *  🔄 第五十七批（2026-10-01）翻案：原来这里是"首个是 `span.ext-sk-id`"，现在开关在最前。
   *  用户原话：「编辑、删除按钮放在所在行的最右侧会不会更好，**只有开关按钮放在左侧**」。
   *  ⚠️ 这条只管**源码里的顺序**；"最右侧"那半句由 CSS 那条 auto 边距（本文件另有一条）
   *  与 `extview_layout_probe.js` 的真浏览器量尺一起守 —— 结构断言**量不出折行**。
   *  ⛔ 这一格也**不许**再长出那颗导出勾选框（它的消费者随导出 / 导入那节一起删了）；
   *  插在行首会让开关不再第一，插在别处也过不去 —— 它没有任何按钮读它。
   *  ⚠️ 判据是**子元素位置**（`indexOf`），⛔ 不是 `indexOf` 原文找 —— 同上，注释里有历史名字。 */
  let skRows = 0, badSkRows = []
  walk(ast, n => {
    if (n.type !== ELEM || !hasClass(n, 'ext-sk-row')) return
    skRows++
    const first = (n.children || []).filter(c => c.type === ELEM)[0]
    if (!(first && first.tag === 'label' && hasClass(first, 'ext-toggle'))) {
      badSkRows.push(first ? '<' + first.tag + '>.' + staticClass(first).trim() : '(空行)')
    }
  })
  assert(skRows > 0 && badSkRows.length === 0,
    `③ 🔴 每个 \`.ext-sk-row\` 的**首个子元素**都是 \`label.ext-toggle\`（共 ${skRows} 行，`
    + `不合格 ${badSkRows.length} 个：${badSkRows.join(' / ')}）—— `
    + '这一行现在**开关独占行首**（第五十七批：用户要的是"只有开关在左侧、编辑删除在右侧"）；'
    + '⛔ 那一格也不许再长出导出勾选框（它的消费者随导出 / 导入那节一起删了）')

  /* 🆕 第五十七批：**"最右侧"那半句由 CSS 承担** —— `margin-left:auto` 吸掉**所在那一行**
   *  的剩余空间，所以折行之后那两颗键仍然贴在**最后一行**的右边缘。
   *  ⚠️ 同 `.ext-title-note`（⑦）的判据形状：断言的是**在不在那条规则里**。
   *  🔴 为什么非有这条不可：DOM 顺序对了（上面 ③）**不等于**它在右边 ——
   *  `flex-wrap` 下折行会把整排甩到下一行**行首**（实测 1200px 就是这样），
   *  而 build、其余 791 条断言在那副形状下**全绿**。 */
  const css57 = (() => {
    try { return fs.readFileSync(path.join(REPO, 'src/octoever/static/css/agent.css'), 'utf8') }
    catch (e) { return '' }
  })()
  assert(/\.ext-sk-row\s*>\s*\.ext-btn:first-of-type\s*\{[^}]*margin-left:auto/.test(css57),
    '③ 🔴 `.ext-sk-row > .ext-btn:first-of-type` 那条规则带 **`margin-left:auto`**'
    + '（两颗动作键钉在行尾）—— 少了它，窄屏一折行整排就落到下一行**行首**、'
    + '右边空出几百 px，而这副形状在结构断言里**看不出来**')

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

  // 🔄 2026-10-01（第三十七批）：「导入判决表两段（预演 / 真导入）/ 导出导入端点真的接了」
  //    两条**连同能力包那节一起没了**。它们现在由 ③b 对着**服务级**那节守
  //    （`doSrvImport(true|false)` + `.cap-imp-row`），判据一字未变。
  // **三个**控件一个不少（原来住在「可用能力」屏的行尾，随管理面一起搬过来）。
  // 🔄 第四项「导出勾选」随那节撤下 —— 四个变三个。
  assert(/v-model="sk\.enabled"/.test(tpl) && /editSkill\(s\.id, sk\)/.test(tpl)
    && /delSkill\(s\.id, sk\)/.test(tpl),
    '③ 能力包行上三个控件齐全：启用开关 / 编辑 / 删除（两击）')
  assert(!/togglePick\(/.test(src),
    '③ 🔴 脚本里没有 `togglePick(`（能力包行那颗**导出勾选**的处理器，随那节一起删了）')
  assert(/armed === 'skill:' \+ s\.id \+ ':' \+ sk\.id/.test(tpl),
    '③ 删除的两击武装键是 `skill:<服务id>:<包id>`（同屏多服务常有同名包，只按包 id 会串）')
}

// ══ ③b ExtView：**服务级**导出 / 导入（第七批）—— 位置 · 门 · 勾选 · 共用写标志 ══
/* 用户原话：「**服务是不是直接导入导出，这样方便迁移**」。这一节搬的是**服务本身**
 * （url / command / args / 逐工具开关 / data_egress / **能力包**）。
 * 🔄 **2026-10-01（第三十七批）**：原先它下面还有一节「能力包 · 导出 / 导入」，
 *    本节有几条判据是冲着"**两节别串了**"写的（比如"服务节必须在能力包节**之上**"）。
 *    那一节整条撤下（服务级导出本来就带 `skills`）⇒ 那几条**没有对象了**，连带删掉；
 *    剩下的判据一字未动 —— 它们守的是本节自己的形状。
 * ⚠️ **不含凭据**（`secret_keys` 只导名字）—— 头号红线在后端，由 pytest 守
 *    （`tests/test_mcp_ext_server_io.py`），⛔ 这里不重复造一条测不到东西的断言。 */
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const tpl = stripHtmlComments(descriptor.template.content || '')
  const pm = parentMap(ast)

  let pickLabel = null, sumAct = null
  // 🔄 🆕 第四十四批：「导入 / 导出说明」浮层整块撤下 ⇒ 收集它的那段（`srvHelp`）随之删。
  //    ⛔ 那两句告知**没有跟着消失**，是换了携带者 —— 见下面 ③b 那两条断言（它们判的
  //    东西一字没变，只是从"浮层正文"换成了"按钮 title"）。
  let srvSecN = 0, capHN = 0
  walk(ast, n => {
    if (n.type !== ELEM) return
    if (hasClass(n, 'ext-pick')) pickLabel = pickLabel || n
    if (hasClass(n, 'ext-sum-act')) sumAct = n
    if (hasClass(n, 'srv-sec')) srvSecN++
    if (hasClass(n, 'cap-h')) capHN++
  })
  const textOf = (n) => {
    const out = []
    walk(n, c => {
      if (c.type === TEXT || c.type === 5) out.push(c.content || '')
      else if (c.type === EXPR) out.push(String((c.content && c.content.content) || ''))
    })
    return out.join('')
  }

  /* 🔄 🆕 **2026-10-01（第四十批）**：本节原先判的是"屏底那一节 `.srv-sec`"——它的存在性、
   *  它自己那道门、以及两颗导出按钮的**互补禁用**。用户原话：「服务导入导出底部的可以删掉了，
   *  让在虚线框内部右上方。通过勾选可以导出选中，可以删除选中，可以导入即可，其他的不需要了」
   *  ⇒ 那一节整条撤下，三个动作搬进 `.ext-sum` 的右端（B3 起那几条）。
   *  🔴 **其中"门"那条判据不是删掉，是搬家**（B4 钉在新位置）—— 理由一字不变：
   *     导入会凭空建服务、STDIO 那一批还在本机起进程，⛔ 门不许由外层 tab 兜底。
   *  ⚠️ 撤下的东西一律配**反向**断言（B1/B2）：只删不加的话，"改回去"重跑**全绿**。
   *
   *  🔄 更早删掉的一条（⛔ 别照旧形状加回来）：`.srv-sec` 必须是 `.cap-sec` 的**前序**兄弟。
   *  两个元素里有一个（`.cap-sec`）已经不存在了 —— 留着它的形态是"两个都取不到 ⇒
   *  `above` 恒 `false` ⇒ 一条**恒红**的断言"（比恒绿还吵，会训练人忽略红）。 */
  assert(srvSecN === 0,
    `③b 🔴 屏底那一节 \`.srv-sec\` 已经撤下（模板里实得 ${srvSecN} 个）—— `
    + '用户原话「服务导入导出底部的可以删掉了」。⛔ 别让节外壳跟着长回来：'
    + '它会与框内的动作组**同时存在**（两处入口、一份状态，而两处各自看着都对）')
  assert(capHN === 0,
    `③b 🔴 那颗节标题 \`.cap-h\` 也一并没了（模板里实得 ${capHN} 个）—— `
    + '它的样式 `.ext-view .cap-h` 随本节删了，长回来就是一颗**没有样式**的裸标题')

  /* ── B3~B8：虚线框右上角那组动作（🆕 第四十批）────────────────────────────── */
  /* 🔄 🆕 第四十三批：它住的屋子**换了一间** —— 第四十批住 `.ext-sum`（那行摘要的右端），
     第四十三批随标题行一起上移到 `.ext-srv-title`（用户拍板「搬到标题行右端」）。
     ⇒ 判据**跟着搬**，⛔ 不是删掉：它判的始终是同一个**关系**（"这几个动作属于服务区的
     右上角"），只是那个"右上角"换了个父元素。屏上看不出差别 ⇒ 这正是判**父元素**而不是
     判"类名在不在"的理由（M125 把父元素换掉，证明它真的会红）。 */
  const actParent = sumAct ? pm.get(sumAct) : null
  assert(!!sumAct && !!actParent && hasClass(actParent, 'ext-srv-title'),
    `③b 🔴 导出 / 删除 / 导入那组动作住在**标题行**（\`.ext-srv-title\`）里（实得父元素：`
    + `${actParent ? '<' + actParent.tag + '>.' + staticClass(actParent).trim() : '(没找到)'}）`
    + '—— 用户要的是「虚线框内部右上方」。'
    + '⚠️ 只判"类名在不在"是**恒真**的（搬回屏底照样绿），所以这条判的是**直接父元素**'
    + '（同 ⑨ 那条摘要判据的形状；M125 把父元素换掉，证明它真的会红）')
  const actIf = sumAct ? dirSource(sumAct, 'if') : null
  assert(!!actIf && /canConfigureExternal/.test(actIf),
    `③b 🔴 这组动作**自己带**门 canConfigureExternal（实际：${actIf || '(无)'}）—— `
    + '它从 `.srv-sec` 搬来时那道门**跟着搬**（⛔ 不是删掉）：导入会建服务、STDIO 那一批'
    + '还在本机起进程，靠"这个 tab 恰好只给超管看"兜底就是 D25 那个错误的同一形状')
  const actClicks = []
  walk(sumAct || {}, n => {
    if (n.type !== ELEM) return
    for (const p of (n.props || [])) {
      if (p.type === BIND) actClicks.push((p.loc && p.loc.source) || '')
    }
  })
  const actMiss = ['exportServers', 'delPicked', 'pickSrvFile']
    .filter(f => !actClicks.some(c => new RegExp('^@click\\b.*' + f).test(c)))
  assert(!!sumAct && actMiss.length === 0,
    `③b 🔴 三个动作各接各的处理函数（实缺：${actMiss.join('、') || '无'}）—— `
    + `实际指令：${actClicks.join(' | ') || '(无)'}。少一个 = 用户点不到那个动作`)
  /* 🔴 「导出全部」那颗按钮**撤掉了**（用户只说三个动作）⇒ 它当年那半条互补禁用
     （`:disabled="srvPicked.size > 0"`）不许再出现在模板里。⚠️ 这是一条**负**断言：
     它挡的是"按钮长回来"，而按钮长回来的同时 `exportServers()` 里也会被人把
     "没勾 = 导出全部"那半截补回去 —— 那时标签写着"导出选中"、真跑起来导出全部，
     而屏上**看不出来**（M126 只把按钮加回来，证明这条不是恒绿）。 */
  assert(!/srvPicked\.size > 0/.test(tpl),
    '③b 🔴 全模板没有 `srvPicked.size > 0`（那是「导出全部」的禁用条件）—— '
    + '那颗按钮与它背后的"没勾 = 导出全部"旁路都已撤下，长回来就是两处入口口径不一致')
  const delFn = (src.match(/async function delPicked[\s\S]*?\n\}/) || [''])[0]
  assert(/press\(/.test(delFn),
    `③b 🔴🔴 \`delPicked\` 走两击武装 \`press(\`（实际体内：`
    + `${delFn ? '没有 press(' : '(没找到这个函数)'}）—— 一次误点就是**N 个服务**没了，`
    + '而本屏「保存」是整份 PUT、撤不回来（与卡头「移除」是同一条纪律；'
    + "武装键 `srv:batch` 刻意不与 `'srv:' + 下标` 撞)")
  assert(/await save\(/.test(delFn),
    '③b 🔴 `delPicked` 最终**发 `save(`**（⛔ 不是本地 `splice` 了事）—— '
    + '"屏上没了、库里还在"是本屏踩过的坑：刷新一次卡又回来，而过程里一句报错都没有')
  assert(/srvFileEl/.test(tpl) && /doSrvImport\(true\)/.test(src) && /doSrvImport\(false\)/.test(src),
    '③b 导入有「预演 → 确认」两步（发错文件是不可逆的，这几行买的就是那一次后悔药）')
  assert(/mcp-ext\/servers\/export/.test(src) && /servers\/import/.test(src),
    '③b ExtView 接了**服务级**导出 / 导入端点（⛔ 别写成能力包那两条）')

  /* 🔴🔴 卡头那颗勾选框**不许挂 `@click`**（更不许带 `.prevent`）。
   *
   *  ⚠️⚠️ **这条断言过去是反的** —— 第七批它要求"勾选框的 `@click` 必须带 `.prevent`"，
   *  于是它把 bug **钉成了绿**：`preventDefault()` 取消的正是 checkbox 的默认动作
   *  （切换 `checked`），`change` 也不触发 ⇒ 用户报「**无法勾选**」（2026-10-01），
   *  而这条断言、225 条别的断言、`build`、全量 mutation **全绿**。
   *  装置"守住了一个坏行为"是比漏检更坏的一种假绿 —— 加断言前先问"这个行为本身对吗"。
   *
   *  它当时的理由（"`.ext-pick` 长在 `<summary>` 里，`<summary>` 的默认动作**不看 target**，
   *  少了 `.prevent` 点勾选就把整张卡抖开/收起"）**经实测不成立**：Chrome 154 无头里，
   *  `<summary>` 中一个**裸** checkbox、一个 `<button>`，点击后 `details.open` 始终 `false`。
   *  ⇒ 与**本屏既有的**勾选框对齐（**只有 `@change`、不挂 `@click`**）。
   *  🔄 2026-10-01（第三十七批）：当时对齐的那一颗是**能力包行**上的导出勾选框，
   *  它随那节一起删了 ⇒ 现在这一族只剩本元素一颗。判据本身与它无关，一字未动。
   *
   *  🔴🔴 **取法**：把这颗 `input` 上**所有** type-7 指令的 `loc.source` 拼起来判。
   *   ⛔ `dirSource(n,'bind')` 只回**第一个** v-bind（这颗 input 的第一个恰好是 `:checked`）；
   *   ⛔ 也**不是** `name === 'click'`（`@click` 的指令名是 **`'on'`**，`click` 在 `arg` 上）。
   *   取法错了就是**恒绿** —— 这是本文件最贵的那种假断言。 */
  assert(!!pickLabel, '③b 卡头有 .ext-pick 勾选框（服务级「勾选导出」的入口）')
  /* 🆕 2026-10-01 第三十六批（用户：「**我觉得勾选框放在最左侧更合适**」）——
   *  它从 `.ext-title-actions`（检测 / 移除的左边）搬到 `summary` 的**第一个元素**。
   *  ⚠️ 判据取**元素位置**（父元素 + 首位），⛔ 不是 `tpl.indexOf`：模板原文里那段注释
   *    也写着 `.ext-pick` / `.ext-title-actions`，拿原文找位置就是自欺。
   *  ⚠️ 这是"位置"断言，最容易写成 `pickLabel` 在不在这种**恒真**的形状 ——
   *    所以 M116 往它前面插一个元素，证明它真的会红。 */
  const pickParent = pickLabel ? pm.get(pickLabel) : null
  const pickKids = pickParent ? (pickParent.children || []).filter(c => c.type === ELEM) : []
  assert(!!pickParent && hasClass(pickParent, 'ext-card-title') && pickKids[0] === pickLabel,
    `③b 🔴 勾选框是**卡头第一个元素**（父元素 ${pickParent ? '<' + pickParent.tag + '>' : '(没找到)'}`
    + ` · 首位 ${pickKids[0] ? '<' + pickKids[0].tag + '>' : '(空)'}）—— `
    + '它是这一行的**选择框**（「导出选中 / 导出全部」按它算），要落在扫视的起点；'
    + '⛔ 别再塞回右边那组动作按钮里（那是「检测 / 移除」的地盘）')
  let pickDirs = []
  walk(pickLabel || {}, n => {
    if (n.type !== ELEM) return
    for (const p of (n.props || [])) {
      if (p.type === 7) pickDirs.push((p.loc && p.loc.source) || '')
    }
  })
  const pickClick = pickDirs.filter(d => /^@click/.test(d))
  assert(pickClick.length === 0,
    `③b 🔴🔴 勾选框**不许挂 \`@click\`**（实际指令：${pickClick.join(' | ') || '(无)'}）—— `
    + '只要挂了 `.prevent` 就是「`preventDefault` 取消 checkbox 的默认动作 ⇒ 永远勾不上、'
    + '`change` 也不触发」，而全屏**一句报错都没有**（用户 2026-10-01 原话「无法勾选」）')
  assert(pickDirs.some(d => /^@change\b/.test(d) && /toggleSrvPick\(s\.id\)/.test(d)),
    `③b 🔴 勾选框靠 \`@change="toggleSrvPick(s.id)"\` 写状态（实际指令：`
    + `${pickDirs.join(' | ') || '(无)'}）—— `
    + '少了它，勾了也白勾（`srvPicked` 不动 ⇒「导出选中」永远灰着、勾选框也永远显示未勾）')
  /* 🔴 🆕 第四十批：勾选框对**还没填 id** 的卡是 `:disabled` 的。
   *  ⚠️ 不是顺手加的防御：勾选键是 `s.id`，而 `newServer()` 播的 id 是**空串** ⇒
   *  勾中一张没填 id 的新卡会把 `srvPicked` 写成 `{''}`：**所有**没 id 的卡同时显示为已勾，
   *  且「导出选中（1）」实际导出全部、「删除选中」会删光所有新卡。
   *  ⛔ 别改成"点的时候判空串"（`toggleSrvPick` / `exportServers` / `delPicked` 三处要同步，
   *  迟早漏一处）；禁用这一颗勾才是**一处**的修法。 */
  assert(pickDirs.some(d => /^:disabled\b/.test(d) && /!\s*s\.id/.test(d)),
    `③b 🔴 勾选框带 \`:disabled="!s.id"\`（实际指令：${pickDirs.join(' | ') || '(无)'}）—— `
    + '没有它，一张没填 id 的新卡被勾中就是**空串**进了勾选集，'
    + '"删除选中"能删掉的比它显示的多（所有新卡一起没），而屏上一句报错都没有')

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

  /* ── B10~B12：勾选集随新清单收窄 · 那段说明搬进了浮层（🆕 第四十批）─────────── */
  /* 🔴🆕 第四十批：`load()` 里那个**交集修剪**。`cfg` 是整份换新的，被删掉的服务 id 还留在
     `srvPicked` 里 ⇒ 症状是「删除选中（2）」按下去、卡也没了、**计数还是 2**；
     「导出选中（2）」还会带着两个已经不存在的 id 发请求。
     ⚠️ 判据必须落在 `load()` 体内（⛔ 不是全文件搜 `srvPicked` —— 它在别处到处都是，
     那种写法对"修剪被删掉"**恒绿**；M130 只删体内那一行，证明这条真的在判它）。 */
  const loadFn = (src.match(/async function load\(refresh = false\)[\s\S]*?\n\}/) || [''])[0]
  assert(/srvPicked\.value\s*=\s*new Set\(\[\.\.\.srvPicked\.value\]\.filter\(/.test(loadFn),
    `③b 🔴 \`load()\` 里把勾选集与**新清单**取交集（实际：`
    + `${/srvPicked/.test(loadFn) ? '体内有 srvPicked，但不是那句交集修剪' : '体内没有 srvPicked'}）`
    + ' —— 少了它，删完之后计数不回落、"导出选中"带着已不存在的 id 发请求，'
    + '而两处**都看着对**')
  /* ══ 🔄 🆕 第四十四批：**换锚，不是删掉** ═══════════════════════════════════════
     第四十批在这里钉过两条断言，判的是「那段说明没被删掉，是搬进了第 4 个浮层」。
     本批用户说那颗按钮「删掉，不需要」⇒ **浮层整块撤下**，那两条断言的字面判据没了。
     🔴 但它们守的**东西一字没变**：那两句是点导出**之前**唯一的告知
     （文件里不带凭据 / STDIO 一律默认停用）—— 所以本批做的是**换携带者再接着判**：
     告知从「浮层正文」搬到了标题行两颗按钮的 `title` 里，断言就判那两条 `title`。
     ⛔ **别把这两条删掉**：删了就等于"浮层没了 ⇒ 告知也可以没了"，而那正是第四十批
     写这段注释时挡的形状（当时的原话：「执行成"整段删掉"，用户就只剩『导出之后看回执』
     这一条路才知道没有凭据」）。
     🔴 判据钉在**具体那颗按钮**上（⛔ 不是全模板搜字符串 —— 那对"句子还在、但长在
     别处"恒绿）。`title` 有静态（type 6）与绑定（type 7）两种写法，本屏两颗各占一种
     ⇒ 下面这个助手两种都认。 */
  /* 静态属性是 type 6（`name` 就是属性名）；**绑定**的 `:title` 是 type 7 且
     `name === 'bind'` / `arg.content === 'title'`（⛔ 不是 `name === 'title'` ——
     按后者找的表现是"两颗都读不到"，而下面两条断言判的是"读到的串里有没有那句话"
     ⇒ 会当场红，正好把这种写法挡在门外）。 */
  const attrSrc = (node, name) => {
    for (const p of ((node && node.props) || [])) {
      if (p.type === 6 && p.name === name) return (p.value && p.value.content) || ''
      if (p.type === BIND && p.name === 'bind' && p.arg && p.arg.content === name) {
        return (p.loc && p.loc.source) || ''
      }
    }
    return null
  }
  /* 🔴 `@click` 在 `descriptor.template.ast` 里的形状是 **`name === 'on'` + `arg.content === 'click'`**
     —— ⛔ 不是 `name === 'click'`（那是 SFC 编译到 codegen 之后的样子）。
     所以**不能**用 `dirSource(n, 'click')`：它对全屏 21 颗按钮一律返回 `null`，
     而"找不到 ⇒ 判据不成立"的写法会让下面几条**恒真**（本文件第一版的 `dirSource(node,'if')`
     注释里记过同一个坑：按错的类型去找的表现就是"一条都找不到"）。 */
  const clickSrc = (node) => {
    const p = ((node && node.props) || [])
      .find(x => x.type === BIND && x.name === 'on' && x.arg && x.arg.content === 'click')
    return (p && p.loc && p.loc.source) || null
  }
  const btnBy = (fn) => {
    let hit = null
    walk(ast, n => {
      if (n.type !== ELEM || hit) return
      if (!hasClass(n, 'ext-btn')) return
      if (new RegExp('^@click\\b.*' + fn).test(clickSrc(n) || '')) hit = n
    })
    return hit
  }
  const expBtn = btnBy('exportServers'), impBtn = btnBy('pickSrvFile')
  const expTitle = attrSrc(expBtn, 'title') || ''
  const impTitle = attrSrc(impBtn, 'title') || ''
  assert(/不含凭据/.test(expTitle),
    `③b 🔴 「导出选中」的 title 里带着**「不含凭据」**（实得：${expTitle || '(这颗按钮没找到 title)'}）`
    + ' —— 它是第四十批那个浮层撤下之后**唯一**还在说这句话的地方；'
    + '少了它，用户要点完导出、打开文件、发现没有凭据才知道')
  assert(/默认停用/.test(impTitle),
    `③b 🔴 「导入 JSON」的 title 里带着**「默认停用」**（实得：${impTitle || '(这颗按钮没找到 title)'}）`
    + ' —— 同上一句的换锚：导入 STDIO 服务会被强制停用，'
    + '不说的话用户会以为是导入坏了（那正是本屏反复踩的"静默退化"）')
  /* 🔴 换锚的另一半：**旧的东西不许偷偷长回来**。只删不加的话，"改回去"重跑全绿
     （第四十批 B1/B2 的既定纪律）。`srvHelpOpen` 在模板与脚本里都该是 0 次。
     ⚠️ 脚本那侧**必须剥注释**再查：本批在 `ExtView.vue` 里写了好几段注释解释"这个 ref
     为什么撤了"（`:1068` / `:1083`），那些注释**逐字带着这个名字**。不剥的话这条断言
     一边要它消失、一边又被解释它消失的那句话点到 ⇒ **恒红**，而红的原因与代码毫无关系
     （同 `blankComments` 那条注释里记的"不剥就是满分自欺"，这里是它的镜像）。 */
  const eJs = (descriptor.scriptSetup || descriptor.script || {}).content || ''
  const eCode = blankComments(eJs, parser.parse(eJs, { sourceType: 'module' }).comments)
  assert(!tpl.includes('srvHelpOpen') && !eCode.includes('srvHelpOpen'),
    `③b 🔴 全模板 / 全脚本**没有 srvHelpOpen**（实得：模板 `
    + `${tpl.includes('srvHelpOpen') ? '有' : '无'} · 脚本 ${eCode.includes('srvHelpOpen') ? '有' : '无'}）`
    + ' —— 那颗按钮与浮层整块撤下，留一个打不开的死浮层比没有更糟')
  /* 🔴🆕 第四十四批：**两颗"对勾选集动手"的按钮是 `v-if`，不是 `:disabled`**。
     用户：「导出选中与删除选中这两个按钮默认隐藏，等勾选时才出现」。
     ⚠️ 判据必须是**这两颗各自的 `v-if`**：只判"模板里有 `srvPicked.size`"是恒真的
     （交集修剪、`delPicked` 里到处都是），挪回 `:disabled` 照样绿。
     下面那条负断言是同一条纪律的另一半 —— 灰着的那一版正是被否掉的形状。 */
  const pickGate = ['exportServers', 'delPicked'].filter(f => {
    const b = btnBy(f)
    if (!b) return true   // ⛔ 找不到那颗按钮 = 这条判据不成立（**不是**崩掉整支装置）
    return !/^v-if\b/.test((dirSource(b, 'if') || '').trim())
  })
  assert(pickGate.length === 0 && !tpl.includes('srvPicked.size === 0'),
    `③b 🔴 「导出选中」「删除选中」用 \`v-if="srvPicked.size"\` 藏（实缺 v-if：`
    + `${pickGate.join('、') || '无'}；模板里还有 \`srvPicked.size === 0\`：`
    + `${tpl.includes('srvPicked.size === 0') ? '有' : '无'}）—— `
    + '用户要的是**没勾选时看不见**，⛔ 不是"看得见但按不动"')
  /* 🔴🔴🆕 第四十四批：**勾选集清空 ⇒ 立刻撤防**。
     「删除选中」是两击武装的：武装之后把勾全取消，那颗按钮会**消失**，而 `armed`
     还亮着 ⇒ 再勾回来时它一出现就是「确认删除」态，**一下点掉 N 个服务**
     （本屏「保存」是整份 PUT、撤不回来）。按钮消失只是"视觉上忘了它"，`armed` 不会自己忘。
     ⚠️ 判据是**判清空**（`.size`）而不是"集合变过"：勾一个再取消另一个时 size 没变，
     那种时候不该撤防。⛔ 别把它改写成 `if (n !== undefined)` 之类的形状。 */
  /* ⚠️ 收尾用 `\}\)` 而不是 `\n\}\)`：那条 `watch` 是**一行**写的，按"换行 + `})`"收尾
     会一个字都取不到 ⇒ 这条断言当场红（⛔ 也别为了迁就正则去把源码拆成三行）。 */
  const disWatch = (eCode.match(/watch\(\(\) => srvPicked\.value\.size[\s\S]*?\}\)/) || [''])[0]
  assert(/disarm\(\)/.test(disWatch) && /if\s*\(!n\)/.test(disWatch),
    `③b 🔴🔴 勾选集**清空**时撤掉两击武装（实得：`
    + `${disWatch ? '找不到 `disarm()` 或清空判据' : '(脚本里没有那条 watch)'}）—— `
    + '少了它，"武装 → 取消勾选 → 再勾回来"会让「删除选中」**一出现就是确认态**，'
    + '一次点击删掉 N 个服务，而屏上每一步都像是正常的')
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
    /* 🔄 🆕 2026-11-07：八屏改成 `defineAsyncComponent`（`App.vue`）之后，源码不再
       全躺在入口块里 —— 只读 index.html 指的那一个文件，`④` 会把这些屏幕的字面量
       判成"没进产物"（**假红**）；反过来，哪天某个字面量从入口块搬进按需块，
       负断言（`!js.includes(...)`）还会**静默放行**（假绿）。
       ⇒ 指纹改成扫**整个 `js/` 目录**：入口块 + 全部按需块，拼起来再判。
       ⚠️ "index.html 指的 hash 真的存在"那一条**不动** —— 它守的是另一件事。 */
    const jsDir = path.join(dist, 'js')
    const js = fs.readdirSync(jsDir).filter(n => n.endsWith('.js'))
      .map(n => fs.readFileSync(path.join(jsDir, n), 'utf8')).join('\n')
    /* ⚠️ 指纹必须挑**构建后逐字保留**的静态 class 字面量：函数名会被压缩改名。
       🆕 2026-09-29 反转批：`pendingNewSkill` 那个跨屏标记**已经不存在了**（通道拆了），
       换成 `ext-sk-hd` —— 它是本批新加的能力包块抬头，⛔ 忘了 `npm run build` 时
       旧产物里没有它，这一条当场红。 */
    for (const s of ['/api/v1/admin/mcp-ext/skills/test',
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
                     //    🔄 🆕 第四十批：`srv-sec` **从这里搬到了下面的负指纹** ——
                     //    那一节撤下之后它**不再会出现在产物里**，留着这条正指纹会当场红。
                     'ext-pick',
                     // 🆕 2026-10-01 第八批（首屏摘要 · 风险排序 · 主操作上移 · dirty）：
                     //    同款纪律 —— **旧产物里一个字都没有**的新字面量。已实测：
                     //    HEAD 的 `index.g3URp_AG.js` 里 `ext-sum` **0 次**，新产物 3 次
                     //    （`.ext-sum` / `-todo` / `-ok` 三条规则各一次）。
                     //    ⚠️ ⛔ 别拿 `ext-title-actions` 当指纹：它在旧产物里**已经有 1 次**
                     //    （别处同名字面量）⇒ 忘了 build 照样全绿。
                     'ext-sum',
                     // 🆕 2026-10-01 第三十八批（服务清单的区域外框）：同款纪律 ——
                     //    **旧产物里一个字都没有**的新字面量。已实测：
                     //    `git show HEAD:…/index.g3URp_AG.js` 里 `ext-srv-box` **0 次**，
                     //    新产物 `index.WDUchxu-.js` 里 **1 次**。
                     //    ⚠️ 判据是**子串**匹配 ⇒ 挑静态 class 名（构建后逐字保留），
                     //    ⛔ 不是脚本变量名（会被压缩改名）；也 ⛔ 不能只靠 `ext-card`
                     //    / `ext-sum` 这些**旧产物里早就有的**（忘了 build 照样全绿）。
                     'ext-srv-box',
                     // 🆕 2026-10-01 第四十批（动作搬进虚线框）：同款纪律 ——
                     //    **旧产物里一个字都没有**的新字面量。⚠️ 挑的是这一组**自己**的
                     //    静态 class（`.ext-sum-act`），⛔ 不能只靠 `ext-sum`（早在第七批
                     //    就进了产物 ⇒ 忘了 build 照样全绿）。
                     'ext-sum-act',
                     // 🆕 2026-10-01 第四十一批（安全提示搬进卡头）：同款纪律 ——
                     //    **旧产物里一个字都没有**的新字面量。已实测：本批开工前的
                     //    `index.DBYhIGEo.js` 里 `ext-title-note` **0 次**，
                     //    而 `ext-notice` **2 次**（正好是它和被撤下的 `-ico`）。
                     //    ⚠️ `ext-title-note` 与 `ext-notice` **互不为子串**（已逐字核对）
                     //    ⇒ 下面的负指纹不会被这个新类名误伤。
                     'ext-title-note',
                     // 🔄 🆕 2026-10-01 第四十三批（虚线框升独立标题行）：**换字面量，⛔ 不是
                     //    删掉** —— 第四十二批那条指纹写的是 `ext-sum-h`，而那个类随本批
                     //    整条撤下 ⇒ 留着它会当场红。新挑的照旧是**旧产物里一个字都没有**的
                     //    静态 class（`.ext-srv-title`）。
                     //    ⚠️ ⛔ 不能只靠 `ext-sum` / `ext-card-title` / `ext-srv-box`：
                     //    那些**旧产物里早就有**（第八批 / 更早）⇒ 忘了 build 照样全绿。
                     //    ⚠️ 已逐字核对：`ext-srv-title` 与本文件里既有的 `ext-title-actions`
                     //    / `ext-srv-box` **互不为子串**。（它自己是 `ext-srv-title-txt` 的
                     //    前缀，两处都是本批新加的，不影响判据。）
                     'ext-srv-title',
                     // 🆕 2026-10-01 第五十一批（`?` 说明改回**就地展开**）：同款纪律 ——
                     //    **旧产物里一个字都没有**的新字面量。已实测：HEAD 的
                     //    `index.g3URp_AG.js` 与开工时那份 `index.DOUl7QoM.js` 里
                     //    `ext-sk-note` **各 0 次**（它是本批新加的静态 class）。
                     //    ⚠️ 判据是**子串**匹配 ⇒ 挑静态 class 名（构建后逐字保留），
                     //    ⛔ 别拿 `HELP_TITLE` 这类脚本常量当指纹 —— 它会被压缩改名，
                     //    忘了 build 也照样绿（第四十五批那条浮层就栽在这个形状上）。
                     'ext-sk-note']) {
      assert(js.includes(s), `④ 产物里含 ${s}`)
    }
    assert(!js.includes('pendingNewSkill'),
      '④ 🔴 产物里**没有** `pendingNewSkill` ⇒ 跨屏通道真的从源码里删掉并重建过'
      + '（忘了 build 的话旧产物里那个字符串还在）')
    /* 🔄 2026-10-01（第三十七批）：同款"撤下"闸 —— 线上那份**包里**也不许再有那两条端点。
     *  ⚠️ 它挡的是与 `pendingNewSkill` **同一种**事故：源码删了、**忘了 `npm run build`**
     *  ⇒ 源码侧 ③ 全绿，而用户手机上跑的还是那节旧屏（点了打到已删的路由 = 404）。
     *  ⚠️ **本条不给变异**（沿 `pendingNewSkill` 那条的先例）：它要红的条件恰恰是
     *  "源码与产物不一致"，而变异装置**只改源文件、从不重跑 build** ⇒ 源侧怎么变异它都绿。
     *  ⛔ 别为了凑一条变异把它改写成别的形状（那会变成一条测不到真东西的假断言）。 */
    /* 🔄 2026-10-04（批 13 · V3 同批）：判据从 **`skills/export`** 收紧成
     *  **`mcp-ext/skills/export`**。
     *  ⚠️ 原来那个子串**太宽**：它把 `mcp-ext/skills/export`（撤下的那条）与
     *  任何别的 `…/skills/export` 一网打尽 —— 而批 13 刚好新加了
     *  `agent/skills/{id}/export`（**上线中**的那条）。子串留着，下一个人加导出
     *  端点时会撞上一条**与他无关的红**，而他的第一反应是把断言删掉。
     *  🔴 **收紧 ≠ 放宽**：撤下的那条路径**逐字包含**新子串 ⇒ M118 照旧打红它；
     *  ⛔ 别顺手把它删了（删了 = 撤下的那节没有任何凭据）。
     *  ⚠️ `import` 那一半**不动**：批 13 刻意**没有**导入端点
     *  （`POST /upload` 就是导入，见 `admin/agent_skill_routes.py::export_skill`）
     *  ⇒ 它今天仍然是一条**正确**的负指纹。 */
    assert(!js.includes('mcp-ext/skills/export') && !js.includes('mcp-ext/skills/import'),
      '④ 🔴 产物里**没有** `mcp-ext/skills/export` · `mcp-ext/skills/import` ⇒ '
      + '那节导出 / 导入真的重建掉了')
    /* 🔄 🆕 2026-10-01（第四十批）：同款"撤下"闸 —— 屏底那一节 `.srv-sec` 的类名也不许
     *  再出现在产物里。
     *  ⚠️ **本条不给变异**（沿 `pendingNewSkill` 那条的先例）：它要红的条件恰恰是
     *  "源码与产物不一致"，而变异装置**只改源文件、从不重跑 build** ⇒ 源侧怎么变异它都绿。
     *  ⛔ 别为了凑一条变异把它改写成别的形状（那会变成一条测不到真东西的假断言）。 */
    assert(!js.includes('srv-sec'),
      '④ 🔴 产物里**没有** `srv-sec` ⇒ 屏底那一节真的撤下并重建过了'
      + '（源码删了、忘了 `npm run build` 的话旧产物里那个类名还在）')
    /* 🔄 🆕 2026-10-01（第四十一批）：同款"撤下"闸 —— 那块黄底横幅的类名也不许再出现在
     *  产物里（源码里已删，线上那份包靠这一次 build 洗掉）。
     *  ⚠️ **本条不给变异**（沿 `pendingNewSkill` / `skills/export` / `srv-sec` 三条的先例）：
     *  它要红的条件恰恰是"源码与产物不一致"，而变异装置**只改源文件、从不重跑 build**
     *  ⇒ 源侧怎么变异它都绿。⛔ 别为了凑一条变异把它改写成别的形状。 */
    assert(!js.includes('ext-notice'),
      '④ 🔴 产物里**没有** `ext-notice` ⇒ 那块黄底横幅真的撤下并重建过了'
      + '（源码删了、忘了 `npm run build` 的话旧产物里那个类名还在 —— 而它今天在产物里'
      + '出现 2 次）')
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
// 使用呢？」—— 装配其实要**两件事**（勾启用 + **有一个启用中的能力包**），
// 而本屏过去只讲了前一件 ⇒ 管理员把第一件做全，模型那边却**什么都没有**，且不报错。
// 🔄 2026-10-01：原是**三件事**，中间那件是"表态数据出境口径" —— 该闸门已退役
// （见 `loader._tool_blockers` 的墓志）⇒ 本节 (a)(b) 的判据跟着收窄。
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

  /* (b) 判据收在函数里，且横幅的 `v-if` 引用它 —— ⛔ 判据不许写进模板。
     🔄 2026-10-01：原来是**两条**判据（`missingEgress` / `packGap`），横幅的 `v-if`
     同时引用两条。口径退出准入层之后 `missingEgress` 整条退役（见 ExtView 里那对函数
     的墓志）⇒ 这里从"两条都在"**翻成**"一条在、另一条⛔ 不许长回来"，各一条断言。 */
  assert(/function packGap\s*\(/.test(code),
    '⑥ 诊断判据 `packGap`（有工具却一个包都没有）收在函数里')
  assert(!/missingEgress/.test(code),
    '⑥b 🔴 `missingEgress` 已**退役**（2026-10-01 口径不再是准入条件）—— ⛔ 别让它长回来。'
    + '它今天恒回空表（`data_egress` 只可能是 `business`/`none`，空串在 `fromApi` 就被兜掉了），'
    + '留着它 = 屏上开始报告一件**不影响装配**的事，而下一个读代码的人会把它当成判据。'
    + '变异：M212（把这个函数加回来）⇒ 红。')
  assert(/Array\.isArray\(s\.skills\)/.test(fnSrc('packGap')),
    '⑥ 🔴 `packGap` 有**三态守卫**（`null` = 这次没读到 ⇒ 什么都不说）—— '
    + '在"没读到"的服务上报警就是对管理员说假话，正是本批要消灭的那类 bug')
  let bannerIf = ''
  walk(ast, n => {
    if (n.type === ELEM && hasClass(n, 'chat-banner') && hasClass(n, 'warn')) {
      const s = dirSource(n, 'if') || ''
      if (/packGap/.test(s)) bannerIf = s
    }
  })
  assert(!!bannerIf, '⑥ 找到那条红字横幅（提取器取到了它的 v-if）')
  assert(/packGap/.test(bannerIf),
    `⑥ 🔴 横幅的 ` + '`v-if`' + ` 引用了那条判据（实际：${bannerIf || '(无)'}）—— `
    + '一条都不引用就会出现"装了个工具、屏上却什么都不说"')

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
  /* 🔄 批 15：判据从"有没有一个包指向它"（`x.tool === t.name`，1:1 时代的形状，
     现在 `x.tool` 恒 `undefined` ⇒ **恒为假**）改成"它在不在某个包的**名单**里"。 */
  assert(/\(x\.tools \|\| \[\]\)\.includes\(t\.name\)/.test(fnSrc('draftableTools')),
    '⑥ 🔴 批量建包跳过**已经有包**的工具（不去重 = 同一个 tool 挂两个包，装配名撞车）')
  assert(/draftPacks\(s\)/.test(tpl) && /draftableTools\(s\)\.length/.test(tpl),
    '⑥ 横幅里的批量按钮真的接上了（并显示这次能建几个）')

  /* (d) 🔴 灰按钮自己说差哪一格。判据与 `canSubmit` **同源**（`_missing`）——
     两处各写一份的形态是"界面说 A 没填、判据其实卡在 B"，而用户只能问"是什么没填写"。 */
  const formSfc = loadSfc('src/components/ExtSkillForm.vue')
  const fsf = sfc.compileScript(formSfc.descriptor, { id: 'y' }).content
  const fAst = parser.parse(fsf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const fcode = blankComments(fsf, fAst.comments)
  /* 🔴 上面那个 `fnSrc` 读的是 **ExtView.vue** 的 AST（`code` 的来处）—— `fcode` 是
     ExtSkillForm 的，两者**不通用**。本批那几条判据针对的是 `ExtSkillForm` 里的函数，
     所以另有一份（`ffnSrc`）。⚠️ 忘了这一条的症状是：`fnSrc('buildSkill')` 返回**空串**，
     于是 `assert(/…/.test(''))` 恒假 ⇒ 判据**恒红**（可见，还好）；而写成负断言
     （`assert(!/…/.test(''))`）就是**恒绿** —— 本仓 `false-green-test-traps` 第 24 条同族。 */
  const ffnSrc = (name) => {
    let out = ''
    walkJs(fAst, n => {
      if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) out = fcode.slice(n.start, n.end)
    })
    return out
  }
  /* `allTools` / `toolOptions` 这些是 `const x = computed(() => …)`，**不是**函数声明
     ⇒ `ffnSrc` 对它们返回空串。按 `VariableDeclarator` 取（切片含 `const x = …` 整段）。 */
  const fvarSrc = (name) => {
    let out = ''
    walkJs(fAst, n => {
      if (n.type === 'VariableDeclarator' && n.id && n.id.name === name) out = fcode.slice(n.start, n.end)
    })
    return out
  }
  assert(/const form = ref\(/.test(fcode), '⑥ ExtSkillForm 的脚本真的被读进来了（阳性对照）')
  assert(/const _missing = computed\(/.test(fcode)
    && /const canSubmit = computed\(\(\) => _missing\.value === ''\)/.test(fcode),
    '⑥ 🔴 灰不灰由 `_missing` **一个判据**派生（⛔ 不是谓词在 `canSubmit`、文案在别处各写一份）')
  const hi = fcode.indexOf('const submitHint')
  /* 🔄 批 15（D6）：`tool` / `toolFree` 两档合成**一档** `tools` —— 勾选与手填是
     **并列的两条来源**，不是"选择了手填模式"（哨兵 `FREE` 已撤下）。 */
  const pairs = [...(hi < 0 ? '' : fcode.slice(hi, hi + 700))
    .matchAll(/\b(id|tools):\s*'([^']*)'/g)].map(m => [m[1], m[2]])
  assert(pairs.map(p => p[0]).sort().join(',') === 'id,tools',
    `⑥ 🔴 灰按钮的"还差哪一格"两档都在（实际 ${pairs.map(p => p[0]).join(',') || '无'}）`)
  assert(pairs.length === 2 && pairs.every(p => p[1].length > 0),
    '⑥ 🔴 两档文案都不为空 —— 空白档 = 按钮点不动而屏上什么都不说，等于没修')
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
  /* 🔄 批 15：`form.tool` → `tools` 数组，取的是**第一个**（顺序 = 界面上的勾选顺序，
     `ExtView` 传草稿时是「工具行那一颗」⇒ 仍然逐字等于那个工具名）。 */
  assert(/id: s\.id \|\| \(isNew\.value \? \(tools\[0\] \|\| ''\) : ''\)/.test(fcode),
    '⑥ 🔴 新建档的 ID 默认 = **远端工具名**（与 `draftPacks`、后端 `_skills_from_tools` '
    + '同一条命名）—— 不预填就是让管理员先自己编一个名字才能点动「确定」，而它建完就改不了')
  /* ⚠️ 判据必须把**那个"只在框还空着"的守卫**一起钉住：只匹配 `form.value.id = n`
     的话，把条件改成恒假（改写不可达）或改成无条件覆盖，断言照样绿 —— 本批 M23
     第一次就是"没红"这么来的（`false-green-test-traps` 里"断言只认赋值在不在、
     不认它什么时候发生"那一类）。 */
  /* 🔄 批 15：监听的是**数组**（`join` 当 key —— 数组字面量每次求值都是新引用，
     逐引用比会**每次都触发**），补进去的是**第一个**工具名。 */
  assert(/watch\(\(\) => form\.value\.tools\.join\('\\u0000'\),[\s\S]{0,300}?if \(isNew\.value && first && !form\.value\.id\.trim\(\)\) form\.value\.id = first/.test(fcode),
    '⑥ 🔴 服务块抬头那颗「新建能力包」在勾中第一个工具时补 ID，且**只在框还空着**时补'
    + '（不覆盖用户已经打进去的字 —— ID 建完就改不了）')
  assert(/enabled: isNew\.value \? true/.test(fcode),
    '⑥ 🔴🔴 新建档的能力包默认**启用** —— 原来的 `props.skill ? … : false` 在新建时走的也是'
    + '"原样带回"那一支、恒为 `false` ⇒ 每个新建的包都是停用的，保存后模型那边照样看不到它'
    + '（`loader` 的 `skill_off`，第三道隐形闸门）')
  const nph = fnSrc('newPackHint')
  assert(/:title="newPackHint\(s, t\.name\)"/.test(tpl)
    && /skills === null\) return/.test(nph)
    && /some\(x => \(x\.tools \|\| \[\]\)\.includes\(name\)\)/.test(nph),
    '⑥ 🔴 工具行那颗按钮的 title 由**一个判据**派生，且含"新包默认 ID 会撞上已有包"那一档 —— '
    + '新包 ID 默认 = 工具名，而 `onSkillSave` 是**按 id 替换**（`findIndex` + `splice`）'
    + '⇒ 不警告就会把那个已有包整份换成空白值，而保存提示是绿的')

  /* (d3) 🆕 批 15（设计稿 D6）：一个能力包封装 **N 个**远端工具。这一组是本批**新增**
     的四条性质 —— 每一条都配了自己的红色变异（M214~M217），⛔ 别只写断言不写装置。 */
  const bs = ffnSrc('buildSkill')
  assert(/const tools = allTools\.value/.test(bs) && /\n    tools,/.test(bs)
    && !/\n    tool,/.test(bs),
    '⑥ 🔴🔴 `buildSkill()` 发的是 `tools` **数组**（⛔ 不是老形状的 `tool: str`）—— '
    + '写成 `tool` 的话后端 `_norm_skill_tools` 仍会把它归一成单项列表（读侧兼容），'
    + '症状是"界面上勾了 3 个、存下去只有 1 个"，而保存提示是**绿的**')
  /* 🔴 去重**必须有**：后端也会去，但屏幕上的数字（`allTools.length`，试跑那一段还拿它
     说"这个包封装了 N 个工具"）得是**保存之后真会有的那个数** —— 不去的症状是
     "屏上说 3 个、库里 2 个"。 */
  const at = fvarSrc('allTools')
  assert(/for \(const t of form\.value\.tools\) push\(t\)/.test(at)
    && /push\(form\.value\.toolFree\)/.test(at) && /if \(n && !out\.includes\(n\)\) out\.push\(n\)/.test(at),
    '⑥ 🔴 包的工具名单 = 勾选的 ∪ 手填的，**按出现顺序去重**（两条来源并列，'
    + '⛔ 不是"选择了手填模式"—— 哨兵 `FREE` 已撤下）')
  /* 🔴🔴 **本组最承重的一条**（设计稿 D6 点名要保住的那条不变量）：候选里缺了包里的
     某一项 ⇒ 复选框**渲不出来** ⇒ `buildSkill()` 逐字段重建时把它静默删掉。
     多选让这个失效形态**比 1:1 时代更隐蔽**：1:1 时那个单选至少会显示成空白，
     现在数组里少一项在屏上**没有任何症状**。 */
  assert(/for \(const t of form\.value\.tools\) if \(t && !out\.includes\(t\)\) out\.push\(t\)/.test(
    fvarSrc('toolOptions')),
    '⑥ 🔴🔴 候选 = 已发现的工具 ∪ **包里现有的每一个名字**（编辑一个孤儿包时，'
    + '被补进来的那一项复选框才画得出来；只补"当前那一个值"是 1:1 时代的写法）')
  /* 🔴 试跑按定义只拨一次号，而包草稿可以装 N 个工具 ⇒ 必须**点名**调哪一个。
     不点名时后端的规则是"恰好一个就调它、多个就报错"（⛔ 不猜）。 */
  assert(/tool: focused\.value \|\| undefined/.test(fcode)
    && /const focusTool = ref\(''\)/.test(fcode)
    && /allTools\.value\.includes\(focusTool\.value\)/.test(fcode),
    '⑥ 🔴 试跑载荷点名 `tool`（= **当前聚焦的那个**工具），且焦点由 `focusTool` 决定、'
    + '失效时回落第一个 —— ⛔ 别写成 `form.tools[0]`：勾了 3 个时第 2 个工具的入参提示'
    + '会拿第 1 个的清单说话，而两边都不报错')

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

  /* (f) 🆕 2026-10-01 第四十五批：**「编辑能力包」弹窗的收纳**（用户：「这个弹窗页……
     文字密度太高了。这些内容都是必要的吗？」）。
     实测口径：那份模板的可见文字 1223 字里，**灰字说明块占了 640 多字**（一半以上），
     而真正的控件只有 4 个基础字段 + 1 个 textarea + 一张规则表 + 8 个勾选/旗标 + 2 颗按钮
     —— 最密的是 ④「人工确认与重放」：**两个复选框配了 276 字解释**。
     本批**只搬不删**：长说明进一枚共用浮层，屏上留结论。

     🔄 🆕 2026-10-01 第五十一批：**改回就地展开**（用户：「为啥又开了一个弹窗，能不能
     在原位置加一块文字信息」）。读说明时看不见那一格 —— 而 ③入参规矩 / ④人工确认 讲的
     恰恰是"这一格该怎么填"；弹窗上还叠着第二层遮罩、Esc 要判两层。
     当年"不做气泡"的三条理由（没有遮罩 / 没有定位 / 不需要 Teleport 与视口夹取）
     对**普通流里的块**一条都不适用。

     🔴 这一组判据的形状仍是「**搬家**断言」，只是判法换了：不再是"切掉浮层后不许出现"，
     而是**那六句在整份模板里恰好出现一次，且那一次落在某块说明块里** ——
     同时管住"抄回屏上"（>1）与"搬丢了"（0），比原来那对 `inOverlay` / `cutOut` 只强不弱。
     ⛔ 只写 `tpl.includes(长句)` 的话，把长句**又贴回屏上**照样绿（那句话本来就在），
     而"抄回去"正是这次最可能发生的回退（同批 M28/M29 那两条同形）。 */
  const fTplC = formSfc.descriptor.template.content || ''
  const fTplAst = formSfc.descriptor.template.ast
  const fPm = parentMap(fTplAst)
  /* 本区块自己的静态属性取用器：`title` 在这几颗按钮上是**静态属性**（`type 6`），
     ⛔ 不是 `:title`（那是 `type 7` + `arg.content === 'title'`）。 */
  const fAttr = (node, name) => {
    for (const p of ((node && node.props) || [])) {
      if (p.type === 6 && p.name === name) return (p.value && p.value.content) || ''
    }
    return ''
  }
  const nz = (s) => (s || '').replace(/\s+/g, '')
  const fTplNoC = stripHtmlComments(fTplC)

  /* 🆕 六块**就地说明块**：类名 `ext-sk-note`。⚠️ 六块共用同一个 `ref` 名是**有意**的
     （`helpKey` 是单值 ⇒ 任何时刻至多一块挂载），所以这里⛔ 不按 `ref` 去数。
     🔴 先挡 `null`、再循环取属性：提取器一旦取不到节点就抛，而 `node checks/…` 崩掉时
     **一条 `✗` 都不打印** —— 本仓那台变异机把它读成"没红"（`false-green-test-traps`
     第 24 条：检查自己崩掉 ≠ 判据不成立）。所以下面一律 `assert(数量)` 在前、
     循环取属性在后（数量不对时循环跑 0 次，而断言已经红了）。 */
  const fDir = (n, name) => (n ? (dirSource(n, name) || '') : '')
  const countCls = (cls) => {
    let k = 0
    walk(fTplAst, n => { if (n.type === ELEM && hasClass(n, cls)) k++ })
    return k
  }
  const sliceSrc = (n) => nz(fTplC.slice(n.loc.start.offset, n.loc.end.offset))
  const notes = []
  walk(fTplAst, n => { if (n.type === ELEM && hasClass(n, 'ext-sk-note')) notes.push(n) })
  assert(notes.length === 6,
    `⑥(f) 找到六块就地说明（实得 ${notes.length} 块）—— 六颗 \`?\` 一颗一块，`
    + '少一块就是那颗 `?` 点下去什么都不出现（静默无反应）')
  const noteSrc = notes.map(sliceSrc).join('\n')

  /* 🔴 `v-if` 挂载，⛔ 不是 `v-show`：`v-show` 会让那六段正文**永远在 DOM 里**，
     Ctrl+F 搜得到、读屏软件读得到 —— 那等于没收起（"默认收起"就没有兑现）。 */
  const shown = notes.filter(n => !/^v-if\b/.test(fDir(n, 'if').trim()) || !!fDir(n, 'show').trim())
  assert(shown.length === 0,
    `⑥(f) 🔴 六块说明都是 \`v-if\` **挂载**（⛔ 不是 \`v-show\` 隐藏；不合格 ${shown.length} 块）`
    + ' —— `v-show` 下那六段正文仍在 DOM 里，Ctrl+F 与读屏都还够得着，等于没收起')

  /* 🔴 **本弹窗仍然只有自己那一层**（`.ext-sk-mask` / `.ext-sk-modal` 各恰好 1 处）。
     "把说明搬出遮罩"这件事的回退形态，就是**把浮层加回来** —— 加回来时屏上照样正常
     （说明照旧能看），唯一能判的痕迹就是"又多了一层遮罩"。
     📌 同时**退役**原来那条「浮层**不在** `.ext-sk-body` 里」：它守的是"`position:fixed`
     的定位会改挂到带 `transform`/`filter`/`contain` 的祖先上"这个**浮层独有**的风险，
     就地说明块在**普通流**里，没有这条风险。而它退化成**假绿**的方式很难看，所以留一行
     墓志：原实现从 `helpMask` 往上遍历，浮层没了 `helpMask` 就是 `null` ⇒ 循环一次不跑
     ⇒ `inScroller` 恒 `false` ⇒ **绿**（⛔ 不是"不红了所以删掉"，是"它已经不成立了"）。 */
  const nMasks = countCls('ext-sk-mask')
  const nModals = countCls('ext-sk-modal')
  assert(nMasks === 1 && nModals === 1,
    `⑥(f) 🔴 本弹窗只有自己那一层（实得 \`.ext-sk-mask\` ${nMasks} 处、\`.ext-sk-modal\` ${nModals} 处）`
    + ' —— 说明已经改成就地展开，屏上⛔ 不该再有第二层遮罩/弹窗')

  /* 🔴🔴 搬家断言：下表中每一句**逐字**在说明块里，且**整份模板里恰好出现一次**。
     ⚠️ 条数**刻意不写进文案**（批 10 加了一行之后，"六句"就变成错的）—— 数它是
     `moved.length`，⛔ 别在这里写死数字。
     ⛔ 只写 `tpl.includes(长句)` 的话，"又抄回屏上"照样绿（它本来就在文件里），
     而"抄回去"正是这次最可能发生的回退（M153 就是照这个坏形状写的）。
     ⚠️ 比对前两边都剥空白：模板里的长句是折行写的，逐字比会假红。
     ⚠️ 数"整份模板"用**剥掉注释**的那份：本节注释里逐字引用了这几句，
     不剥就是自己把自己数成两次。 */
  const moved = [
    ['它是这个工具唯一的发现面', '② 给模型的说明'],
    ['与本表取并集（两边都只能收紧）', '③ 入参规矩'],
    ['拒绝只是跳过这一次，任务会换条路继续', '④ 人工确认'],
    ['写、提交、发消息、扣配额的一律别打开', '④ 可重放'],
    /* 🆕 批 10：这个开关**不再只管重放**了 —— 它也决定「失败时平台会不会自动重试」。
       🔴 少了这句，管理员看到的仍是"只在暂停/终止时有意义"，而打开它其实同时
       **允许了自动重试**（= 真的又调了一次那个工具）⇒ 这是**静默改语义**，
       正是岔路口 ⑤ 拍板时要一并改掉的那件事（`docs/archive/agent-retry-breaker-design.md` §3.4）。 */
    ['失败自动重试', '④ 可重放（重试面）'],
    ['模式表是有限的，别的东西一概不管', '⑤ 结果收尾'],
    ['走的是同一条 SSRF 闸门', '⑥ 试跑'],
  ]
  const lost = moved.filter(([s]) => !noteSrc.includes(nz(s)))
  assert(lost.length === 0,
    `⑥(f) 🔴 每一段长说明都在某块 \`ext-sk-note\` 里（缺：${lost.map(m => m[1]).join('、') || '无'}）`)
  const nzTpl = nz(fTplNoC)
  const dup = moved.filter(([s]) => nzTpl.split(nz(s)).length - 1 !== 1)
  assert(dup.length === 0,
    `⑥(f) 🔴🔴 每句在整份模板里**恰好一次**（越界：${dup.map(m => m[1]).join('、') || '无'}）`
    + ' —— 少于一次=搬丢了、多于一次=又抄回屏上；两个方向都是"密度原样回来"')

  /* 🔴 六颗 `?` 触发器：一颗一段说明。少了 `title` 的话鼠标悬停什么都不说
     （它本来就是**不点也能知道这是什么**的那条退路）。 */
  const hintBtns = []
  walk(fTplAst, n => { if (n.type === ELEM && n.tag === 'button' && hasClass(n, 'tools-hint-btn')) hintBtns.push(n) })
  assert(hintBtns.length === 6, `⑥(f) 六颗 \`?\` 触发器都在（实际 ${hintBtns.length} 处）`)
  const noTitle = hintBtns.filter(b => !fAttr(b, 'title').trim())
  assert(noTitle.length === 0,
    `⑥(f) 🔴 每颗 \`?\` 都带非空 \`title\`（缺 ${noTitle.length} 颗）—— 悬停不说话时，`
    + '不点的人连"这个 ? 是讲什么的"都不知道')

  /* 🔴🔴 `?` **不许住在 `<label>` 里**：`<button>` 落在 `<label>` 内部时点击会先触发
     `label` 的默认行为 ⇒ 用户想读说明，结果**把那个开关切了**（而屏上一切正常，
     保存后行为却变了）。判据按**祖先链**判，⛔ 不是"按钮前面有没有 label"。 */
  const insideLabel = hintBtns.filter(b => {
    for (let p = fPm.get(b); p; p = fPm.get(p)) if (p.type === ELEM && p.tag === 'label') return true
    return false
  })
  assert(insideLabel.length === 0,
    `⑥(f) 🔴🔴 没有一颗 \`?\` 住在 \`<label>\` 里（实际 ${insideLabel.length} 颗）—— `
    + '`<button>` 在 `label` 内部时，点它会**先把那个开关切掉**：用户想读说明，结果改了配置')


  /* 🆕 第五十一批 A3：说明块改成就地展开之后，屏上**既没有遮罩可点、也没有 ✕**
     ⇒ 关法只剩「再点同一颗 `?`」与 Esc。所以那颗 `?` **必须是 toggle**：只置位的话，
     用户点第二下**没有任何反应**，而唯一的关法 Esc 再按一次就是 `cancel()`
     —— **丢掉这份还没保存的配置**（本组件没有任何 dirty 保护）。 */
  const toggleSrc = (fcode.match(/const toggleHelp = [^\n]*/) || [''])[0]
  assert(/helpKey\.value\s*===\s*k\s*\?\s*''\s*:\s*k/.test(toggleSrc),
    '⑥(f) 🔴 `toggleHelp` 是 **toggle**（再点同一颗 `?` 就收起），⛔ 不是 `helpKey.value = k` —— '
    + '只置位的话用户点第二下没有任何反应，而浮层那两条关法（点遮罩 / ✕）已经一起没了，'
    + '剩下的唯一关法是 Esc，再按一次就是 "丢掉这份还没保存的配置"')
  const notToggle = hintBtns.filter(b => !/toggleHelp\(/.test(fDir(b, 'on') || ''))
  assert(notToggle.length === 0,
    `⑥(f) 🔴 六颗 \`?\` **都**走那条 toggle（实得 ${notToggle.length} 颗不是）—— `
    + '某一颗直接写 `helpKey = \'x\'` 的话，那一颗点下去就再也关不掉（屏上无任何异常）')

  /* 🆕 A5：③「入参规矩」那块说明**必须在 `<details>` 外面**。放进折叠体有两种坏结果，
     而且都是静默的：组**收起**时点那颗 `?` 屏幕上什么都不出现（用户以为按钮坏了）；
     想用 `:open="helpKey === 'rules'"` 补，则是双重红线 —— 折叠态 ⛔ 进 `ref`，
     且 ⑥(g) 断言**禁止**任何 `open` / `:open` 绑定。
     ⚠️ 判据把"取不到那块"与"它在折叠里"**并成一个** `assert`：拆成两条的话，
     `rulesNote` 为 `undefined` 时向上遍历一次不跑 ⇒ `inFold` 恒 `false` ⇒ **第二条假绿**
     （上面那条退役的 `inScroller` 就是栽在这个形状上）。 */
  const rulesNote = notes.find(n => /helpKey\s*===\s*'rules'/.test(fDir(n, 'if')))
  let rulesInFold = false
  for (let p = rulesNote ? fPm.get(rulesNote) : null; p; p = fPm.get(p)) {
    if (p.type === ELEM && (p.tag === 'details' || hasClass(p, 'ext-fold-in'))) rulesInFold = true
  }
  assert(!!rulesNote && !rulesInFold,
    `⑥(f) 🔴 ③「入参规矩」那块说明**不在 \`<details>\` 里**（取到那块=${!!rulesNote}、在折叠区内=${rulesInFold}）`
    + ' —— 进去就是静默无反应：组收起时点那颗 `?`，屏上什么都不出现'
    + '（而想用 `:open="helpKey === \'rules\'"` 去补是双重红线：折叠态 ⛔ 进 `ref`，'
    + '且 ⑥(g) 断言禁止任何 `open` / `:open` 绑定）')

  /* 🆕 A6：展开的那一块**必须自己滚进视野**。`.ext-sk-body` 是滚动容器，而 ⑥「试跑」
     那颗 `?` 在弹窗很下面 —— 不滚的话用户点了屏幕上**纹丝不动**，与"点了没反应"同一个症状。
     `block:'nearest'` 是关键：已经在视野里就**一动不动**（`'start'` 会把整个弹窗跳一下）。 */
  assert(/scrollIntoView\(\{\s*block:\s*'nearest'\s*\}\)/.test(fcode),
    "⑥(f) 🔴 展开的那一块**自己滚进视野**（`scrollIntoView({block:'nearest'})`）—— "
    + '⑥「试跑」那颗 `?` 在弹窗底部，不滚的话点下去屏上纹丝不动，与"点了没反应"同症状；'
    + "而 `'start'` 是另一个坏形状：它把整个弹窗跳一下")
  /* 🔴🔴 那个 `watch` 必须写在 `noteEl` / `helpKey` **之后**：写在前面就是"注册那一刻求值"
     ⇒ TDZ ⇒ **整屏白页**，而 build / 结构断言 / 变异**全绿**
     （`toolsview_render_smoke_check.js` 存在的唯一理由）。 */
  assert(fcode.indexOf('watch(helpKey') > fcode.indexOf('const noteEl'),
    '⑥(f) 🔴🔴 `watch(helpKey, …)` 写在 `const noteEl` **之后** —— 写在前面就是'
    + '"注册那一刻求值" ⇒ TDZ ⇒ **整屏白页**，而 build / 结构断言 / 变异**全绿**')

  /* 🆕 A7：⑤⑥ 两块**只放屏上没有的那半**。这两处原来是"两边不同屏"⇒逐字搬；
     就地展开之后同屏可见，逐字重复会被读成"写重了" ⇒ 纪律升级成「**每个意思只有一处**」：
     结论留屏上（一个字不动），说明块只留**依据**。
     ⚠️ 同样是"取不到"与"复述了"并成一个 `assert`（理由同上）。 */
  const postNote = notes.find(n => /helpKey\s*===\s*'post'/.test(fDir(n, 'if')))
  const runNote = notes.find(n => /helpKey\s*===\s*'run'/.test(fDir(n, 'if')))
  const postSrc = postNote ? sliceSrc(postNote) : ''
  const runSrc = runNote ? sliceSrc(runNote) : ''
  assert(!!postNote && !postSrc.includes(nz('不是脱敏保证')),
    `⑥(f) 🔴 ⑤「结果收尾」的说明块**不复述**屏上那句结论（取到那块=${!!postNote}、`
    + `复述「不是脱敏保证」=${postSrc.includes(nz('不是脱敏保证'))}）—— `
    + '同一屏上逐字重复会被读成"写重了"，而它正是原来那条"逐字搬"纪律的产物')
  assert(!!runNote && !runSrc.includes(nz('每日额度')),
    `⑥(f) 🔴 ⑥「试跑」的说明块**不复述**屏上那句结论（取到那块=${!!runNote}、`
    + `复述「每日额度」=${runSrc.includes(nz('每日额度'))}）—— 同上`)
  /* 🔴 Esc 的**层级顺序**：子层开着时 Esc 只关子层。
     少了这一句，用户在说明浮层里按 Esc 会把**整个编辑弹窗**关掉（丢掉这份未保存的配置）。 */
  const escSrc = (fcode.match(/function _esc\(e\)\s*\{[\s\S]*?\n\}/) || [''])[0]
  assert(!!escSrc, '⑥(f) 找到 Esc 处理函数（提取器取到了它）')
  const iHelp = escSrc.indexOf('helpKey')
  const iCancel = escSrc.indexOf('cancel()')
  assert(iHelp >= 0 && iCancel > iHelp,
    '⑥(f) 🔴🔴 Esc **先关浮层、再关弹窗**（`helpKey` 那个分支必须排在 `cancel()` 之前）—— '
    + '它挂在 `window` 上：少了这一句，用户在说明浮层里按 Esc 会把整个弹窗关掉')

  /* 🔴 「图标」输入框撤下 —— 但**只有那个框**撤：
     `icon` 仍在 `_init()` 回填、`buildSkill()` 原样带回（本表单是逐字段重建，
     漏一个键 = 保存一次把库里已有的 icon 静默清空）。两条**方向相反**的判据缺一不可：
     只说"框没了"会把透传一起删掉而全绿。 */
  assert(!/v-model="form\.icon"/.test(fTplNoC),
    '⑥(f) 🔴 「图标」输入框**不在屏上**了（全平台零消费：`skill.icon` 只有写与回填、没有读的地方）')
  assert(/icon:\s*s\.icon \|\| ''/.test(fcode) && /icon:\s*form\.value\.icon\.trim\(\)/.test(fcode),
    '⑥(f) 🔴🔴 但 `icon` 这个键**照旧往返**（`_init()` 回填 + `buildSkill()` 带回）—— '
    + '撤掉的只是那个框；连键一起删，就是每保存一次把库里已有的 icon 清成空串')

  /* (g) 🆕 2026-10-01 第四十六批：③「入参规矩」**整组折进 `<details>`** +
     ① 「ID 保存后不可改」那句说明（第四十五批留档的第 1、3 条；用户：「把该做的做完吧」）。

     🔴 这一组的判据形状与 (f) 不同：(f) 守的是"**搬走了没有**"（切掉浮层之后不许再出现），
     这里守的是"**折起来了没有、折起来之后看不看得懂**"——
     折叠这件事的回退形态是「把 `open` 加上」或「把 `<details>` 换成 `<div>`」：
     两种写法**屏上都是正常的**（内容照旧全在），差别只在密度。
     所以判据必须落在 **`details` 这个标签本身 + 不写 `open`** 上，
     ⛔ 不是落在"那段文字还在不在文件里"（它永远在）。

     🔴 另一条承重的：**`<summary>` 必须自己交代状态**。少了它，"没配任何参数规矩"的包
     与"配了 5 条参数规矩"的包在收起态**长得一模一样**，而两者后果差得很远
     （没配 = 这个工具的参数不设限）—— 这就是本仓那条"收的是依据、不是结论"。 */
  const foldEls = []
  walk(fTplAst, n => {
    if (n.type === ELEM && n.tag === 'details' && hasClass(n, 'ext-fold')) foldEls.push(n)
  })
  assert(foldEls.length === 1,
    `⑥(g) 🔴 ③「入参规矩」整组折进**一枚真 \`<details class="ext-fold">\`**（实际 ${foldEls.length} 枚）—— `
    + '`agent.css` 那三条是**子选择器**（`.ext-fold>summary`）：标签换成 `div`、或中间套一层 '
    + 'wrapper，三角、marker 隐藏、`[open]` 旋转全部**静默不匹配**，而 build 与大部分断言照旧全绿')
  const skFold = foldEls[0] || null
  /* ⚠️ 下面每一条都**先判 null 再读属性**：提取器取不到节点时必须当场红，⛔ 不能抛 ——
     装置崩掉时一条 `✗` 都不打印，而那台变异机把它读成"没红"
     （`false-green-test-traps` 第 24 条：**检查自己崩掉 ≠ 判据不成立**）。 */
  const skFoldKids = (skFold && skFold.children) || []
  const skFoldAll = []
  skFoldKids.forEach(k => walk(k, n => skFoldAll.push(n)))

  /* 🔴 **默认收起 = 不写 `open`**（口径见 `agent.css` 的 `.ext-fold` 家族注释：
     折叠态 ⛔ 不进 `ref`）。写了 `open` 就是**密度原样回来**，而屏上看着一切正常。 */
  const skOpen = !!skFold && (skFold.props || []).some(p =>
    (p.type === 6 && p.name === 'open')
    || (p.type === BIND && p.name === 'bind' && p.arg && p.arg.content === 'open'))
  assert(!!skFold && !skOpen,
    '⑥(g) 🔴🔴 折叠**默认收起**（`<details>` 上不写 `open`、也没有 `:open`）'
    + ' —— 写了 `open` 就只是"多了一层壳"：内容照旧常显，密度一个字节都没省')

  /* 🔴 折进去的必须是**整组**：规矩表（`v-for … in form.rules`）与整调用那两栏
     （`allow_args` / `deny_args`）都要是那个 `<details>` 的**后代**。
     只折一半（比如把表留在外面、只折两栏）的形状**看着也很像做了收纳**。 */
  const skHasFor = skFoldAll.some(n => n.type === ELEM && /in form\.rules/.test(fDir(n, 'for')))
  assert(skHasFor,
    '⑥(g) 🔴 ③ 的参数规矩表**在折叠里面**（那个 `v-for="… in form.rules"` 是 `<details>` 的后代）')
  /* ⚠️ `v-model` 的指令 `name` 是 **`'model'`**（⛔ 不是 `'bind'`，那条是 `:value`），
     绑定表达式在 `exp.content`。按 `bind` 找的表现是"一条都找不到"而调用方写的是
     `found.length === 0 ⇒ 红`，于是它只是**错杀**；反过来写成恒绿才是真事故。 */
  const skValBound = (m) => skFoldAll.some(n => n.type === ELEM && (n.props || []).some(p =>
    (p.name === 'model' || (p.name === 'bind' && p.arg && p.arg.content === 'value'))
    && p.exp && (typeof p.exp === 'string' ? p.exp : p.exp.content) === m))
  assert(skValBound('form.allow_args') && skValBound('form.deny_args'),
    '⑥(g) 🔴 整调用那两栏（`allow_args` / `deny_args`）**也在折叠里面** —— '
    + '留一栏在外面等于这一组只折了一半，而屏上看着"这一组已经收了"')

  const skSummary = skFoldKids.find(n => n.type === ELEM && n.tag === 'summary')
  /* ⚠️ 插值节点的类型是 **5（`INTERPOLATION`）**，⛔ 不是本文件顶上那个 `EXPR = 4`
     （那是 `SIMPLE_EXPRESSION`，插值的**表达式**才是它）—— 按 4 找的表现是
     "一个插值都找不到"，而下面那句会因此**恒红**（好在是错杀，不是假绿）。 */
  const INTERP = 5
  const skSummaryHasState = (() => {
    let hit = false
    walk(skSummary, n => {
      if (hit || n.type !== INTERP) return
      const c = n.content
      const s = (c && typeof c === 'object' && typeof c.content === 'string') ? c.content
        : ((n.loc && n.loc.source) || '')
      if (/ruleState/.test(s)) hit = true
    })
    return hit
  })()
  assert(!!skSummary && skSummaryHasState,
    '⑥(g) 🔴🔴 `<summary>` **自己交代状态**（插值 `{{ ruleState }}`）—— ⛔ 不能只写一个组名：'
    + '"没配任何规矩"的包与"配了 5 条参数"的包在收起态**长得一模一样**，'
    + '而没配 = 这个工具的参数不设限 —— 收的必须是依据，⛔ 不是结论')

  /* 🔴🔴 ③ 那颗 `?` 住在 `<summary>` 里 ⇒ 必须 `@click.prevent.stop`：
     `<summary>` 的默认动作**不看 target** —— 少了 `.prevent`，用户想读说明，
     结果把这一组**折回去**了（与 ④ 那条 `<label>` 里的按钮同型、同一条理由）。 */
  const skSumBtns = []
  walk(skSummary, n => {
    if (n.type === ELEM && n.tag === 'button' && hasClass(n, 'tools-hint-btn')) skSumBtns.push(n)
  })
  const skPrevent = skSumBtns.some(b => (b.props || []).some(p =>
    p.type === BIND && p.name === 'on' && p.arg && p.arg.content === 'click'
    && (p.modifiers || []).some(m => m.content === 'prevent')))
  assert(skSumBtns.length === 1 && skPrevent,
    `⑥(g) 🔴🔴 ③ 那颗 \`?\` 在 \`<summary>\` 里且带 \`.prevent\`（实得 ${skSumBtns.length} 颗、`
    + `prevent=${skPrevent}）—— \`<summary>\` 的默认动作不看 target：少了它，`
    + '用户想读说明、结果把这一组折回去了，而屏上一切正常')

  /* 🔴 ① 的「ID 保存后不可改」：第四十五批自己点名的"**解释预算分配反了**"
     （为一个复选框写了 145 字，却没说一句 ID 为什么是灰的）。 */
  /* ⚠️ 判别用「**缓存键**」这个只属于它的词，⛔ 不是「保存后不可改」——
     第四十八批之后，**新建档那句格式规矩里也有那五个字**，而它在文档里排在**前面** ⇒
     按那五个字取会取到新建档那句，然后下面"门必须是 `!isNew`"**当场恒红**。
     ⛔ 也别改成"按门是不是 `!isNew` 取"：那是拿**被检的东西**当选择器，判据会变成恒绿。 */
  let skIdNote = null
  walk(fTplAst, n => {
    if (skIdNote || n.type !== ELEM || !hasClass(n, 'ext-dim')) return
    if (n.loc && /缓存键/.test(n.loc.source)) skIdNote = n
  })
  assert(!!skIdNote,
    '⑥(g) 🔴 编辑档下把「**ID 保存后不可改**」这句写在屏上 —— 原先理由只活在代码注释里，'
    + '管理员看到的是一个**点不动又不解释**的输入框')
  /* 🔴🔴 而且必须 `v-if="!isNew"`：新建档那一格还能改，这句既**不准**又是纯噪声，
     而新建正是最常见的路径。⛔ 恒显 = 给最常见的路径加负担。 */
  assert(/!\s*isNew/.test(fDir(skIdNote, 'if')),
    '⑥(g) 🔴🔴 但那句是 `v-if="!isNew"`（⛔ 不是恒显）—— 它只在"框是灰的"那一档才成立；'
    + '新建档它既不准、又是纯噪声，而新建正是最常见的路径')

  /* (h) 🆕 2026-10-01 第四十七/四十八批：① 的**那段括注**。
     第四十七批：它挂到 `v-if="isNew"` 上（编辑档的标签只剩名字；用户：「如果不能改，
     为啥不把后面的备注删掉呢」）。方向对，但**没量过** —— 第四十八批真机一量：
     新建档那格的 `label` 折成**两行（42px）**，它的输入框比旁边两格**低 21px 整整一行**
     （880px 弹窗 / `.ext-grid` 三列 / 列宽 276.7px ⇒ ① top=138、②③ top=117）。
     ⇒ 整段从 `label` **搬到输入框下面**：`label` 两档都只剩名字，规矩照旧看得见，
       且与编辑档那句 `v-if="!isNew"` 的说明**同一个形状**。

     🔴 三条判据分守三件**不同**的事，⛔ 不能并成一条：
       · 甲 = 那句规矩在一个 **`v-if="isNew"`** 的元素里。门写反（`!isNew`）是本批最可能的
         错法，而**两支在屏上看着都正常**：唯一会打字的档看不到格式规则（打个空格吃 400
         而屏上没提过），编辑档却对着一个灰框读「1-64 位」。
       · 乙 = 那句话**在 `<input>` 之后**（同父、下标更大）。`.ext-field` 是纵向 flex
         ⇒ 挪到输入框**之前**就等于把输入框又推下去，而屏上看着只是"说明在上面"。
       · 丙 = label **自己的常显文本就是「能力包 ID」**（逐字，不带任何括注）。
         ⛔ 只有甲+乙的话，把那句**塞回 label** 照样全绿 —— 而 label 一长就折行、
         折行就又把输入框推下去 = 本批白做。 */
  const skIdLabels = []
  walk(fTplAst, n => {
    if (n.type === ELEM && n.tag === 'label' && n.loc && /能力包 ID/.test(n.loc.source)) {
      skIdLabels.push(n)
    }
  })
  assert(skIdLabels.length === 1,
    `⑥(h) 🔴 ① 那格 \`<label>\` 只有一处、且逐字含「能力包 ID」（实得 ${skIdLabels.length} 处）—— `
    + '取不到节点时下面三条会**恒红**，⛔ 不能靠抛异常（装置崩掉 ⇒ 一条 `✗` 都不打印 '
    + '⇒ 变异机读成"没红"，见本文件第 24 条陷阱）')
  const skIdLabel = skIdLabels[0] || null
  /* ⚠️ `dirSource` 给的是**整条属性原文**（`v-if="isNew"`，同 ⑦ 那条 `/^v-if\b/` 的用法）
     ⇒ 先剥 `v-if=` 再剥引号，才拿得到表达式本身。按"含 isNew 就算过"写的话，
     `!isNew` 会被**静默当成对的** —— 那正是甲要挡的那一个形状。 */
  const gateOf = (n) => (n ? fDir(n, 'if').replace(/^v-if\s*=\s*/, '')
    .replace(/^["']|["']$/g, '').trim() : '')
  /* 🔴 那句规矩**现在住在哪**：一个 `.ext-dim` 元素，逐字含「1-64 位」。
     ⚠️ **⛔ 别只在 `label` 里面找**（第四十七批就是这么写的）—— 本批它已经搬出去了，
     那个写法会当场恒红，而恒红的下一步通常就是"把判据删掉"。 */
  const skIdRuleNote = (() => {
    let hit = null
    walk(fTplAst, n => {
      if (hit || n.type !== ELEM || !hasClass(n, 'ext-dim')) return
      if (n.loc && /1-64 位/.test(n.loc.source)) hit = n
    })
    return hit
  })()
  const skIdRuleGate = gateOf(skIdRuleNote)
  assert(!!skIdRuleNote && skIdRuleGate === 'isNew',
    `⑥(h) 🔴🔴 那句格式规矩住在一个 \`v-if="isNew"\` 的元素里（实得门 = \`${skIdRuleGate || '(无)'}\`）`
    + ' —— ⛔ 门写成 `!isNew` 就是**反的**：唯一会打字的**新建档**反而看不到那条规则'
    + '（打个空格或中文，保存时吃 400，而屏上之前一个字都没提过），'
    + '编辑档却对着一个灰框读「1-64 位」—— 两支在屏上**看着都正常**')
  /* 🔴 **它在 `<input>` 之后吗**：`.ext-field` 是纵向 flex ⇒ 挪到输入框**之前**，
     输入框当场又被推下去 21px，而屏上看着只是"说明在上面、也挺合理"。 */
  const skIdRuleAfterInput = (() => {
    if (!skIdRuleNote) return false
    const parent = parentMap(fTplAst).get(skIdRuleNote)
    const kids = (parent && parent.children) || []
    const noteAt = kids.indexOf(skIdRuleNote)
    const inputAt = kids.findIndex(n => n.type === ELEM && n.tag === 'input'
      && (n.props || []).some(p => p.name === 'model' && p.exp
        && (typeof p.exp === 'string' ? p.exp : p.exp.content) === 'form.id'))
    return noteAt >= 0 && inputAt >= 0 && noteAt > inputAt
  })()
  assert(skIdRuleAfterInput,
    '⑥(h) 🔴🔴 而且那句在**能力包 ID 那个 `<input>` 之后**（同一个 `.ext-field` 里下标更大）'
    + ' —— `.ext-field` 是纵向 flex：挪到输入框**之前**，输入框当场又被推下去一整行，'
    + '而屏上看着只是"说明放在上面"，很像有意为之')
  const skIdOwn = skIdLabel
    ? (skIdLabel.children || [])
      .filter(c => c.type === TEXT || c.type === INTERP)
      .map(c => {
        if (typeof c.content === 'string') return c.content
        const inner = c.content
        return (inner && typeof inner === 'object' && typeof inner.content === 'string')
          ? inner.content : ((c.loc && c.loc.source) || '')
      }).join('').trim()
    : null
  assert(skIdOwn === '能力包 ID',
    `⑥(h) 🔴🔴 label **自己就只有名字**（实得 ${JSON.stringify(skIdOwn)}）—— `
    + '`label` 一长就在那一格里折成两行，而这一行是三列 grid（880px 弹窗 ⇒ 列宽 276.7px）：'
    + '「能力包 ID（字母/数字/…1-64 位；保存后不可改）」实测折成 **42px / 两行**，'
    + '把这一格的输入框比旁边两格**推低 21px 整整一行**。⛔ 只有甲+乙的话，'
    + '把那段**塞回 label** 照样全绿 —— 而那正是本批要修的形状')

  /* (i) 🆕 2026-10-01 第五十批：④ 那两个**开关行的名字**的字号。
     用户原话：「人工确认与重放的几个字段的文字提示字体是不是有点太大了啊」。
     根因记在 `agent.css` 那条新规则上：`.ext-field>label` 是**子选择器**，而第四十五批
     为了把 `?` 挪到 `<label>` 外面加的那层 `.ext-inline`，把 `label` 顶出了**直系**
     ⇒ 它静默掉档到 `body` 的 16px/700（真机实测；同屏字段标签 12px、组标题 13px）。

     🔴 **本文件看不见 CSS 层叠**（结构断言 / build / SSR 三家都看不见）——
     真量字号的是 `checks/skillsform_layout_probe.js`（真 Chrome，那条尺子同时带
     阳性对照）。这里守的是**能让那把尺子量错东西**的两件事：
       · 甲 = `agent.css` 里真有一条命中这个形状的规则。选择器写错（`>` 写成空格、
         类名拼成 `.ext-inlin`）⇒ 尺子量到 16px，而"字号取值合不合法"是
         `tests/test_agent_css_scale.py` 的闭集管的，⛔ 不是这里。
       · 乙 = 模板里那两行的 `label` **确实是这个形状**（`.ext-field > .ext-inline > label`）
         —— CSS 与标记必须**同形**：中间那层一换（比如有人"顺手"去掉 `.ext-inline`、
         或者又套一层包装），规则当场不匹配而**屏上看着一切正常**
         （同 `.ext-fold>summary`、`.cfg-grp` 那条"class 挂错一层 ⇒ 子选择器静默不匹配"
         的纪律，那条注释里就写着"构建通过证明不了选择器能匹配"）。 */
  const css50 = (() => {
    try { return fs.readFileSync(path.join(REPO, 'src/octoever/static/css/agent.css'), 'utf8') }
    catch (e) { return '' }
  })()
  assert(/\.ext-field>\.ext-inline>label\{[^}]*font-size:13px/.test(css50),
    '⑥(i) 🔴 `agent.css` 里有一条命中「`.ext-field > .ext-inline > label`」这个形状的规则、'
    + '且声明了 `font-size:13px` —— 第四十五批给 `?` 让位加的那层 `.ext-inline` 把 `label` '
    + '顶出了 `.ext-field>label` 这个**子选择器**，它于是掉档到 16px/700（真机实测），'
    + '而结构断言 / build / SSR 三家全绿（它们都看不见 CSS 层叠）')
  /* ⚠️ 第二项是**匹配器**（下面 `.some(t => loc.source.includes(t))` 拿它找 label 节点），
     ⛔ 不是断言 —— 改标签文案必须同步改这里，否则只找到 1 行、下面那条「两行都找到了」当场红。 */
  const FLAG_NAMES_50 = ['每次调用都要人先点头（人工确认）',
                         '失败可自动重试、被打断可重放（可重放）']
  const flagLabels50 = []
  walk(fTplAst, n => {
    if (n.type !== ELEM || n.tag !== 'label' || !n.loc) return
    if (!FLAG_NAMES_50.some(t => n.loc.source.includes(t))) return
    flagLabels50.push(n)
  })
  assert(flagLabels50.length === 2,
    `⑥(i) ④ 那两行开关的 \`<label>\` 都找到了（实得 ${flagLabels50.length} 行）—— `
    + '取不到节点时下面两条会**恒红**，⛔ 不能靠抛异常（装置崩掉 ⇒ 一条 `✗` 都不打印 '
    + '⇒ 变异机读成"没红"，见本文件第 24 条陷阱）')
  const shapeOk50 = flagLabels50.every(lb => {
    const wrap = fPm.get(lb)                    // 应为那层 `.ext-inline`
    const field = wrap ? fPm.get(wrap) : null   // 应为 `.ext-field`
    /* ⚠️ `hasClass(undefined,…)` 会抛（`staticClass` 直接读 `node.props`）——
       装置崩掉时**一条 `✗` 都不打印**，变异机把它读成"没红"（第 24 条陷阱）。 */
    return !!wrap && hasClass(wrap, 'ext-inline') && !!field && hasClass(field, 'ext-field')
  })
  assert(flagLabels50.length === 2 && shapeOk50,
    '⑥(i) 🔴🔴 那两行的 `label` 就是「`.ext-field > .ext-inline > label`」这个形状 '
    + '—— ⛔ 不是"某个 label 里有没有这句话"：CSS 那条规则用的是**子选择器**，'
    + '中间少一层或多一层都会**静默不匹配**（字号回到 16px），而屏上看着一切正常、'
    + '构建也全绿。这条与上面那条是**同一个形状的两半**，缺一条另一半就是摆设')
  const flagStrong50 = flagLabels50.filter(lb => (lb.children || []).some(
    c => c.type === ELEM && c.tag === 'span'
      && (c.children || []).some(g => g.type === ELEM && g.tag === 'strong')))
  assert(flagStrong50.length === 2,
    `⑥(i) 🔴 名字仍然是 \`<strong>\`（实得 ${flagStrong50.length}/2 行）—— 用户拍板的是`
    + '「13px、**加粗保留**」（跟同屏 `.ext-sk-check` 那排复选行同档）；'
    + '把 `<strong>` 换成 `<span>` 字号那条照样绿（规则挂在 `label` 上），'
    + '而这两行会从"开关名"掉成一行普通小字')

  /* (j) 🆕 2026-10-01 第五十批：🔴🔴 两个入口交给弹窗的 `tools` 必须是**工具名**，
     ⛔ 不是数组下标。用户报障「为啥封装的远端工具会有数字，不应该直接关联对应的能力名称
     就好了吗」—— 真身是 `Object.keys(sv.tools || {})`，而 `sv.tools` 是**归一化之后的
     数组** ⇒ `Object.keys(数组)` = `["0","1","2",…]`。两个入口（新建 / 编辑）各有一处，
     **改一处没用**（所以判据是两条、不是一条）。
     ⚠️ 后果不是难看而已：选中「3」⇒ `form.tool = "3"`，`"3"` 恰好过得了后端
     `_TOOL_NAME_RE` ⇒ 保存 200、提示是绿的，然后在 `loader.py` 撞上
     `skill["tool"] not in by_remote` ⇒ 这个包**永远装配不上**、界面上挂着「孤儿」。 */
  const newSkillSrc50 = fnSrc('newSkill')
  const editSkillSrc50 = fnSrc('editSkill')
  assert(/\.map\(t => t\.name\)/.test(newSkillSrc50) && /\.map\(t => t\.name\)/.test(editSkillSrc50),
    '⑥(j) 🔴🔴 新建 / 编辑**两个入口**都把 `sv.tools` 的 `name` 交给弹窗 '
    + `（实得 newSkill=${/\.map\(t => t\.name\)/.test(newSkillSrc50)} / `
    + `editSkill=${/\.map\(t => t\.name\)/.test(editSkillSrc50)}）—— `
    + '⛔ 只改一处等于只修好一半：走另一个入口进去，下拉里照旧是一串数字')
  assert(!/Object\.keys\(\s*sv\.tools/.test(code),
    '⑥(j) 🔴 全文件**没有一处**再把 `sv.tools` 当对象取键 —— `Object.keys(数组)` 给的是 '
    + '`["0","1","2",…]` 下标字符串，而它是**合法**的 `tool` 名（后端正则只要求字母数字），'
    + '所以整条链路一声不吭：下拉里是数字、保存 200、包永远装配不上')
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

  /* (c) 卡头右侧那条安全提示：**屏上留结论**。
     🔄 🆕 2026-10-01 第四十一批：它从"标题下面一整块黄底横幅"（`ext-notice`）搬进了
     **「平台开关与现状」卡头那一行的右端**（`ext-title-note`）。本节的判据**不是删掉、
     是换锚**：措辞一字不变，只把 `.ext-notice` 换成 `.ext-title-note`，另外补一条
     "它真的住在卡头里"（见下）—— 与第四十批「门必须搬家、不是删掉」同一个纪律。 */
  let notice = null
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-title-note')) notice = notice || n })
  assert(!!notice, '⑦ 找到卡头右侧那条安全提示（提取器取到了它）')
  /* 🔴 只判"这个类名在"是**恒真**的：把它搬回标题下面那块横幅、或整块搬去屏顶，
     这一条照样绿 —— 而用户要的正是"它挨着那个标题"（原话：「这句提示能放在对应标题
     右侧吗？ 平台开关与现状」）⇒ 必须判**直接父元素**（与 ⑨ 那条摘要判据同形，
     也正是第 38/39/40 批反复踩过的那个坑）。 */
  const nParent = notice ? pm.get(notice) : null
  assert(!!nParent && hasClass(nParent, 'ext-card-title') && textOf(nParent).includes('平台开关与现状'),
    '⑦ 🔴 这段提示的**直接父元素**就是那张卡的卡头（`.ext-card-title`，且卡头文字含'
    + '「平台开关与现状」）—— 只判类名在的话，把它搬回"标题下面那块黄底横幅"、或整块'
    + '搬去屏顶，这一屏**照样全绿**，而用户要的那件事（它挨着那个标题）已经没了')
  /* 🔄 2026-10-01：后半句原来是 `ntxt.includes('数据出境口径')`。口径退出准入层之后，
     这一行**刻意不提口径**了（它讲的是"按不按这个平台开关"，而口径今天不拦任何东西）
     ⇒ 后半句换成**新的准入条件**「一个启用中的能力包」。
     ⚠️ 前半句「业务数据」**一个字不动**：那才是这一行存在的理由（它独立于任何一道闸门）。 */
  const ntxt = notice ? textOf(notice) : ''
  assert(ntxt.includes('业务数据') && ntxt.includes('一个启用中的能力包'),
    '⑦ 🔴 卡头那一行仍能独立决策（含「业务数据」与「一个启用中的能力包」）—— 收纳的是**依据**，'
    + '⛔ 不是"会不会把数据发出去"这个结论（管理员不看浮层也得能决定按不按这个开关）')
  assert(!ntxt.includes('只读性'),
    '⑦ 🔴 「只读性不是装配条件」这类**依据**已经搬进浮层（卡头实测文本里'
    + `${ntxt.includes('只读性') ? '仍含' : '不含'}）—— 屏上留结论、浮层放依据；`
    + '两边各写一份就会出现"屏上说的"与"浮层里说的"不一致，而管理员只可能照着其中一处行动')
  /* 🔄 🆕 第四十一批：撤下的那块黄底横幅**不许长回来**（与第三十九批 `.cap-sec`、
     第四十批 `.srv-sec` 那两条**同形**）—— ⚠️ 反向断言，撤一样东西就要给它留一条。 */
  const oldNotices = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'ext-notice')) oldNotices.push(n) })
  assert(oldNotices.length === 0,
    `⑦ 🔴 模板里**没有** \`ext-notice\`（撤下的黄底横幅，实得 ${oldNotices.length} 块）—— `
    + '它长回来的话，同一段文字会在卡头里与标题下面**各有一份**（两处迟早不一致），'
    + '而 CSS 里那条规则已随本批删净 ⇒ 长回来的会是一块**无样式的裸块**')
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
       | 条件告警横幅（`packGap`）                | ⛔ **绝不** | 装配 0 个工具而全屏无报错 |
       | 「恒在的说明书」（两件事的结论）         | ✅ 只能上 `<summary>` | 收起时看不见 ⇒ 又变成"不知道要做什么" |
       | 工具行 + 「+ 手工添加工具」               | ✅ 该折 | 不折 = 本批白做；折一半 = 屏上留个孤零零的按钮 |

     ⚠️ 下面第 1 条按 `v-if` **过滤**取横幅：`.chat-banner` 在本文件里有**三**处
     （`:29` 读失败 / `:238` 缺条件 / `:376` 没读到能力包），不过滤就会抓到 `:29`
     —— 它本来就该留在屏上，于是那条断言恒绿。 */
  const banners = []
  walk(ast, n => { if (n.type === ELEM && hasClass(n, 'chat-banner')) banners.push(n) })
  const gapBanner = banners.filter(b => /packGap/.test(dirSource(b, 'if') || ''))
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
  /* 🔄 2026-10-01：`flMissing` 那四个词**一个都没改** —— 句末那句中性说明
     （「数据出境口径默认「含业务数据」，可按本行改」）把「数据出境口径」四个字
     **留在了这一行里**（⛔ 别顺手删掉它，那会让这条断言变成"必须再改一次"）。
     变的只是：原来的三个 `<strong>` 今天只剩两个（口径那半截不再是"条件"）。 */
  assert(!!firstLine && flMissing.length === 0,
    `⑦ 🔴 面板首行是**逐字**原文（含两个 \`<strong>\` 与「平台才会把它装配给模型」，`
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
    + '当那一行来读的（父元素变成 span ⇒ 那几个词不在里面 ⇒ ⑧ 红）')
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
  /* 🔄 🆕 第十一批：本条由「**逐字相等**」改成「**卡头 = 横幅那份条件原样 + 一层红色守卫**」。
     起因是用户 2026-10-01 拍的第 2 条「红色 = 连接失败、黄色 = 缺口径，两类分开展示、
     不要混淆」⇒ 连接失败时卡头**不再**挂那行黄的，于是它必然比横幅多一层。
     ⛔ 但多出来的**只准是那一层** —— 把横幅那段子串从卡头条件里抠掉之后，
     剩下的必须逐字是 `!srvFailed(s)`。少判这一条，"两处各写一份条件"那个坏形状
     就从后门回来了（卡头可以顺手多报或少报任意一项，而两处仍然"看着都对"）。 */
  /* ⚠️ `dirSource(n,'if')` 回的是**整条属性**（`v-if="…"` 连名字带引号），⛔ 不是括号里那个
     表达式 —— 直接拿两条属性串比会连 `v-if="` 一起比。先各自把引号里那份抠出来。 */
  const ifExpr = (s) => { const m = /=\s*"([\s\S]*)"\s*$/.exec(String(s || '')); return m ? m[1] : '' }
  const warnExpr = ifExpr(warnIf), bannerExpr = ifExpr(bannerIf)
  const strip = (s) => String(s || '').replace(/[()&\s]/g, '')
  const warnExtra = strip(warnExpr.replace(bannerExpr, ''))
  assert(!!warn && warnExpr !== '' && bannerExpr !== '' && warnExpr.includes(bannerExpr)
    && warnExtra === strip('!srvFailed(s)'),
    `⑦ 🔴🔴 卡头警示的显示条件 = 卡内横幅那份条件**原样** + 恰好一层红色守卫`
    + `（归一化空白后：卡头 ${warnIf || '(无)'} / 横幅 ${bannerIf || '(无)'}；`
    + `抠掉横幅那段之后剩下 ${JSON.stringify(warnExtra)}）—— `
    + '两处各写一份条件，漂移形态是"横幅报了、卡头没报"或反过来，'
    + '而**两种都看着对**；⚠️ 比较前先把空白全都归一化掉：逐字比会把无害的重排判红')
  /* 🔄 2026-10-01：本条原来要求卡头条件**同时**引用 `missingEgress` 与 `packGap`。
     口径反转后 `missingEgress` 整条退役 ⇒ 收成"引用 `packGap`"。
     ⛔ 别把 `missingEgress` 那半句加回来：它今天只会让这条断言**永远红**（函数已经不存在了）。 */
  assert(!!warn && /packGap/.test(warnIf),
    '⑦ 🔴🔴 卡头那条判据**行为式**地引用 `packGap` —— '
    + '别只比字符串（同 ⑥(b) 的写法）：条件可以写成 `!!packGap(s)` 或抽成一个 helper，'
    + '钉写法就会**假红**')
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

  /* (i)-7b 🆕 2026-10-01 第四十一批：卡头右侧那条安全提示（⑦(c)）的样式 —— 三条，
     全部锚在 `agent.css` 上。
     🔴 为什么非有不可：类名拼错（`.ext-title-ntoe`）或忘了右对齐时，**所有闸门都不红**
     （pytest 只看取值，不判"这条规则在不在"），而屏上的表现是"这句黄字紧贴标题右边、
     窄屏把卡头撑成三四行"。⚠️ 与 ⑦(c) 是一内一外：那边判"提示住在卡头里"，这边判
     "卡头那一行的样式真的写了"。⛔ `css` 这个变量在 (i)-7 才定义 ⇒ 这三条只能落在这儿。 */
  assert(/\.ext-title-note\s*\{[^}]*margin-left:auto/.test(css)
    && /\.ext-title-note\s*\{[^}]*color:var\(--c-warning-text\)/.test(css),
    '⑦ 🔴 `.ext-title-note` 那条规则带 **`margin-left:auto`**（右对齐）与 '
    + '**`color:var(--c-warning-text)`**（警示色）—— 少了 `margin-left:auto`，这句黄字就'
    + '紧贴标题右边、窄屏被挤成两三行；少了警示色，它长得跟旁边的标题**一模一样**'
    + '（"满屏黑字 = 没有警示"）')
  assert(/@media\s*\(max-width:1080px\)\s*\{[^}]*\.ext-title-note-(txt|ico)[^}]*display:none/.test(css),
    '⑦ 🔴 窄屏（≤1080px）把这段提示的文字与图标**收起来**（用户拍板"窄屏只留那颗按钮"）'
    + '—— 少了它，窄屏下这一行会被那句长文案撑成三四行，而卡头本该是一行')
  /* 🔄 🆕 第四十一批：撤下的那条横幅规则**不许长回来**。
     ⚠️ 模式按**规则体**匹配（`\.ext-notice\s*\{`）⇒ 上面那段注释里被反引号包着的
     `.ext-notice` / `.ext-notice-ico` 这两个词**不会**误命中（后面跟的是反引号/短横）。 */
  assert(!/\.ext-notice\s*\{/.test(css),
    '⑦ 🔴 `agent.css` 里 `.ext-notice` 那条横幅规则**真的删净了** —— 留着它就是一条'
    + '**零消费者**的死规则，下一个人会以为"那块黄底横幅还在，只是暂时没人用"')

  /* (i)-7c 🔄 🆕 2026-10-01 第四十三批：服务区那个虚线框的**标题行**（`.ext-srv-title`）
     的样式 —— 两条，与 ⑨ 那几条**一内一外**（那边判"它是外框的第一个元素子节点、
     且同时挂 `.ext-card-title`"，这边判"那条规则真的写了、且⛔ 没有多写"）。
     🔄 第四十二批这里是 `.ext-sum-h`（行首标签，判"带 `font-weight:600` + `color:--c-text`"）
     —— 那个类随本批整条撤下（标签升成了独立标题行），**判据不是删掉、是换锚**。
     🔴 为什么非有不可：类名拼错 / 规则写漏时**所有闸门都不红** ——
     `tests/test_agent_css_scale.py` 的闭集只管 font-size / line-height / gap / radius 的
     **取值**，更不判"这条规则在不在"；而屏上的表现是"窄屏把最右边那颗按钮裁掉"。 */
  assert(/\.ext-srv-title\s*\{[^}]*flex-wrap:wrap/.test(css),
    '⑦ 🔴 `.ext-srv-title` 那条规则带 **`flex-wrap:wrap`** —— 窄屏装不下「图标 + 名字 + '
    + '三颗按钮」时，不折行就会把**最右边那颗**（导入 JSON）裁掉，而它正是这一行右端'
    + '唯一的出口（同 `.ext-sum` 那条的论证）')
  /* 🔴🔴 这一条守的是**第二份事实源**：这一行的字号 / 字重 / 颜色**全部继承**
     `.ext-card-title`（模板上同时挂着那个类），所以它刻意⛔ 一样都不写 ——
     抄一遍就是第二个能漂的档位（改卡头那档时只改一处 ⇒ 这一行**静默**不同档，
     而 build / 断言 / 变异全绿）。与 `.ext-card-id`、第四十二批那条同一条纪律
     （`agent.css` 那条注释里写着"抄一遍等于多出一个能漂的第二份事实源"）。
     ⚠️ 这一条与上面那条**不冲突**：那条要求本规则**存在** ⇒ 这里的正则不是空转。 */
  assert(!/\.ext-srv-title\s*\{[^}]*font-size/.test(css)
    && !/\.ext-srv-title\s*\{[^}]*font-weight/.test(css)
    && !/\.ext-srv-title\s*\{[^}]*color/.test(css),
    '⑦ 🔴 `.ext-srv-title` 那条规则**不写 `font-size` / `font-weight` / `color`** —— '
    + '这三样都是从 `.ext-card-title` **继承**来的；抄一遍就是第二份能漂的事实源'
    + '（改卡头那档时只改一处 ⇒ 这一行静默不同档）')

  /* (i)-7d 🆕 2026-10-01 第四十四批（用户：「三个按钮优化下」）：`.ext-btn` 自己的两件事。
     🔴 都是"屏上看得出来、闸门全都不管"的那一类：
     `font-weight` 不在 `tests/test_agent_css_scale.py` 的闭集里（只管字号 / 行高 / gap /
     圆角，且只管**取值**）；`.danger` 的静止色更是没有第二条注释。
     🔄 第五十六批：下面第二条**反过来了** —— 它现在要求那条静止态规则**不存在**。 */
  assert(/\.ext-btn\s*\{[^}]*font-weight:400/.test(css),
    '⑦ 🔴 `.ext-btn` **自己声明 `font-weight:400`** —— 第四十三批把它搬进 `.ext-card-title`'
    + '（15px/**600**）之后，它继承到了 600：三颗按钮比本模块任何一处按钮都重，'
    + '而"重一点"在屏上**说不上哪里错**。⛔ 这条不是"顺便写的兜底"：'
    + '删了它四颗按钮一起变粗，除本装置外**没有任何闸门**会红')
  /* 🔴 这条的正则要**排除** `.ext-btn.danger-solid{…}`：`danger` 后面紧跟 `-solid`，
     `\s*\{` 匹配不上 ⇒ 不会误判（`.ext-btn.danger:hover` 同理，`:` 也拦得住）。 */
  assert(!/\.ext-btn\.danger\s*\{/.test(css),
    '⑦ 🔄🔴 `.ext-btn.danger` **没有静止态规则** —— 用户（第五十六批）：「删除按钮'
    + '**初始状态不要有颜色**，hover 时再显示红色」。这是对第四十四批「危险色常显」的'
    + '**直接翻案**：那一批要的正是一条静止态规则（`color` + `border-color` 全写），'
    + '⛔ 别再把它加回来 —— 一屏 N 颗删除键常驻发红，红就成了背景色，真该注意的红'
    + '（悬停 / 已武装）反而没人看；而且「首击武装」那一下在视觉上只剩"一行字变了"')

  /* (i)-8 🆕 第十一批：**卡头那个服务名（`s.id`）升格**。
     用户 2026-10-01 原话：「服务名称字体目前也太小了」。真身是它与旁边的说明**同住一枚**
     `.ext-dim`（12px 灰、中间拿 `·` 粘着 transport），而 `s.id` 才是这张卡的**身份**
     —— 同一个 id 还当工具名前缀用（`mcp__<id>__<tool>`）。
     🔴 判据**不是**"字号写了多少"（取值归 `tests/test_agent_css_scale.py`），而是
     **它住不住在 `.ext-dim` 里** —— 住回去 = 用户报的那个现场原样复活，而屏上一切正常。
     ⚠️ 只能走 AST：`textOf` 对 `{{ }}` 拿到的是 `[object Object]`（本仓假绿第 24 类）。 */
  const idInterps = []
  if (cardSum) {
    walk(cardSum, c => {
      if (c.type === 5 && c.content && /s\.id/.test(String(c.content.content || ''))) idInterps.push(c)
    })
  }
  const dimmedNames = idInterps.map(n => pm.get(n)).filter(p => p && hasClass(p, 'ext-dim'))
  assert(idInterps.length >= 1 && dimmedNames.length === 0,
    `⑦ 🔴 卡头那个**服务名**（\`s.id\` 的插值）⛔ 不许住在 \`.ext-dim\` 里（实测插值 `
    + `${idInterps.length} 处，其中住在 .ext-dim 里的 ${dimmedNames.length} 处）—— `
    + '住进去就是"名字与旁边的说明同为 12px 灰字"，而用户 2026-10-01 报的正是'
    + '「服务名称字体目前也太小了」；现在它住在 `.ext-card-id` 里、直接继承卡头那一档')

  /* (i)-9 🆕 第十一批：**传输方式从"名字后面那半句"变成一枚独立的药丸**（用户：
     「http 或 stdio 使用药丸之类的，能让人一眼看出差异也明了」）。
     🔴 三件一起钉，少一件都能"看着对但没生效"：
       ① 它是**独立元素**（⛔ 不再是 `.ext-dim` 里那句 `· stdio`）；
       ② 两档由 `isStdio(s)` 绑出、字面量是 `'stdio'` / `'http'`
          （绑反 = 永远显示 http，而屏上**照样有一枚药丸**）；
       ③ 两档的 CSS 规则真的在 `agent.css` 里（见 (i)-10；类名拼错 ⇒ 退回 `.ext-badge`
          的主色底 ⇒ 与同屏的状态胶囊撞脸，而所有闸门全绿）。
     ⚠️ 别拿 `.ext-badge` 的**总数**判：卡头本来就有一枚状态胶囊（⑧(f) 也按 bind 取它）。
     🔴 bind 必须**全部拼起来**判：`dirSource(n,'bind')` 只回**第一个**（这枚 span 的第一个
     恰好是 `:class`，但那是巧合），而"取法错了就是恒绿"是本文件最贵的那种假断言。 */
  const bindsOf = n => ((n && n.props) || []).filter(p => p.type === 7)
    .map(p => (p.loc && p.loc.source) || '').join(' | ')
  const cardBadges = []
  if (cardSum) walk(cardSum, n => { if (n.type === ELEM && hasClass(n, 'ext-badge')) cardBadges.push(n) })
  const tpPills = cardBadges.filter(n => /isStdio\(s\)/.test(bindsOf(n)))
  const tpBind = tpPills.length ? bindsOf(tpPills[0]) : ''
  /* 🔴 两档**不许只判"两个词都在"**：`isStdio(s) ? 'http' : 'stdio'` 同样含这两个字面量，
     但屏上**永远显示 http** —— 而那正是"看着有个药丸、样式也对"的假象。
     归一化空白后逐字比**档位顺序**（这是本条唯一能分清"绑对/绑反"的判据）。 */
  assert(tpPills.length === 1 && /isStdio\(s\)\?'stdio':'http'/.test(tpBind.replace(/\s+/g, ''))
    && !hasClass(tpPills[0], 'ext-dim'),
    `⑦ 🔴 传输方式是一枚**独立药丸**、两档由 \`isStdio(s)\` 绑出（实测 ${tpPills.length} 枚，`
    + `bind = ${tpBind || '（没有）'}）—— 它原来只是名字后面那句 \`· stdio\`；`
    + '绑反档位的症状是"屏上有个药丸、但永远是 http"，看着一切正常')

  /* (i)-10 🆕 第十一批：上面两条说的样式**真的在** `agent.css` 里。
     类名拼错（`.ext-badge.stido` / `.ext-card-id` 少个字母）今天**所有闸门都不红**
     —— pytest 只约束取值，不判"这条规则存在"（同 (i)-7 那条的理由）。 */
  assert(/\.ext-card-id\s*\{/.test(css) && /\.ext-badge\.http\s*\{/.test(css)
    && /\.ext-badge\.stdio\s*\{/.test(css),
    `⑦ 🔴 名字与传输药丸的样式真在 \`agent.css\` 里（\`.ext-card-id\` `
    + `${/\.ext-card-id\s*\{/.test(css)}、\`.ext-badge.http\` ${/\.ext-badge\.http\s*\{/.test(css)}、`
    + `\`.ext-badge.stdio\` ${/\.ext-badge\.stdio\s*\{/.test(css)}）—— `
    + '模板里有类名、CSS 里拼成别的字 ⇒ 药丸退回 `.ext-badge` 的主色底（与状态胶囊撞脸）、'
    + '名字也不再是等宽体，而构建 / 结构断言 / 变异全绿')

  /* (i)-11 🆕 第十一批：卡头那句「服务 N」是**降了档**的。
     用户 2026-10-01 拍的口径是「**序号退后、名字当主角**」—— 它只是个位置号（拖一下
     就会变），不该占着卡头最重的那一档字。改回 15px/600 的话，卡头又变成**两个**同档
     粗体在抢注意力，而屏上看着"也挺正常"（这类"两处同档"没有任何闸门看得见）。 */
  assert(/\.ext-card-title\s*>\s*span\.ext-grip\s*\{[^}]*font-size:12px/.test(css),
    '⑦ 🔴 卡头那句「服务 N」是**降了档**的（`.ext-card-title>span.ext-grip` 里带 '
    + '`font-size:12px`）—— 用户 2026-10-01 拍的是「序号退后、名字当主角」；'
    + '改回 15px/600 就是两个同档粗体抢注意力，而屏上看着"也挺正常"')

  /* (i)-12 🆕 第十一批：**红色档优先** —— 卡头一次只说一件事。
     用户原话：「红色 = 服务连接失败（**整体不可用**）；黄色 = 缺口径（连通正常、
     工具无法给 Agent 使用）—— **两类问题分开展示，不要混淆**」。
     ⇒ 连接失败时卡头**只留**那颗 ❌ 胶囊，⛔ 不再同时挂那行黄的。
     🔴🔴 **`srvFailed` 必须是 `probeChip` 的一层壳**，⛔ 不许自己再判一次四态：
     第二处派生就是漂移的起点，而漂移的症状是「胶囊红的、黄线还在」或反过来 ——
     屏上**两边看着都「有道理」**，没有任何观感能发现。
     ⚠️ 也别把它写成"卡头直接调 `probeChip(s).cls !== 'err'`"：那样这一行的**语义**
     （"红色优先"）藏在另一个函数的返回值里，读代码的人得跨两个函数才知道它在挡什么。 */
  const srvFn = fnSrc('srvFailed') || ''
  assert(/probeChip\(s\)\.cls\s*===\s*'err'/.test(srvFn.replace(/\s+/g, '')),
    `⑦ 🔴🔴 「连接失败」这个档**只有一个来源**：\`srvFailed(s)\` 必须是 \`probeChip\` 的一层壳`
    + `（实测 ${srvFn ? JSON.stringify(srvFn.replace(/\s+/g, ' ').slice(0, 80)) : '(找不到 srvFailed)'}）—— `
    + '自己再判一遍四态（`!s.probeStale && !s.probeOk …`）的话，两处一旦漂开，'
    + '症状是"胶囊是红的、黄线照样挂着"或反过来，而两边**看着都「有道理」**')

  /* (i)-13 🆕 第十一批：那行黄字带 **tooltip**，讲的是**后果**（用户拍的第 3 条：
     「hover 告警增加 tooltip 说明缺口径的影响」）。🔴 判据是"那个元素上**有没有** `:title` 绑定"
     —— ⛔ 别去比文案：文案是给用户看的，改一句话就红属于假红。
     ⚠️ 也别把这条并进 (i)-3：那条守的是**可见性**，这条守的是**悬停有没有解释**。 */
  const warnTitle = warn ? bindsOf(warn).replace(/\s+/g, '') : ''
  assert(!!warn && /:title="warnTip\(s\)"/.test(warnTitle),
    `⑦ 🔴 卡头那行黄字带 \`:title\`（实测 bind = ${warnTitle || '(无)'}）—— `
    + '用户 2026-10-01 拍的第 3 条要的是"悬停能看到**缺口径的影响**"；'
    + '少了它，这一行只说"你少配了一样东西"、不说**配不上的后果**（模型那边是空的、且不报错）')

  /* (i)-14 🔄 2026-10-01 口径反转：本条**换锚**（不是删掉）。
     🪦 **原文留档**：它守的是「`cardWarn` 区分「**全部**工具 / **部分**工具」（用户拍的第 5 条），
     且分母走 `activeTools(s)` 而不是 `s.tools.length`」。那整套随 `missingEgress` 一并退役
     （见 ⑥b 与 ExtView 里那对函数的墓志）⇒ **锚点已不存在**，照旧原文加回来会 `anchorError`。
     ⛔ 别照抄回来：它今天只会因为找不到 `activeTools` 而**恒红**。

     🔴 新判据守的是**本批真正的风险点**：`data_egress` 的默认档必须在**两个面同口径** ——
     `fromApi`（进屏那一份）与 `docSig`（脏判定那一份）。只要有一个兜 `''`，
     症状就是「**一进屏保存键就是亮的**」，而屏上**看不出任何异样**，
     用户只会觉得"我什么都没改，凭什么让我保存"。
     ⚠️ 这条我**读代码推不出来**（`dirty` 还依赖基线打点的时机，见 `_baseline`）⇒
     所以它钉的不是"渲染出来看着对"，而是"两处引用的是**同一个常量**"。
     变异：M213（把 `docSig` 那一处改回 `|| ''`）⇒ 红。 */
  const egressDecl = declSrc('DEFAULT_EGRESS') || ''
  assert(/DEFAULT_EGRESS\s*=\s*'business'/.test(egressDecl),
    `⑦ 🔴🔴 \`DEFAULT_EGRESS\` 必须是**一个**模块级常量、且值是 \`'business'\`（实测 ${egressDecl ? JSON.stringify(egressDecl.replace(/\s+/g, ' ').slice(0, 80)) : '(没找到)'}）—— `
    + '⛔ 不是 `none`：缺键时兜的那一档要**更保守**（少声明一层 = 把管理员的沉默读成"没数据"），'
    + '也⛔ 不许退回空串（空串在下拉里是**第四档**、渲染成空白，不是"没设置"）')
  /* 🔄 🆕 第六十二批：`docSig` 那一处**拆成了 `srvSig(s)`**（每张卡各脏各的）⇒ 锚跟着换。
     ⚠️ 不换的后果是**恒红**（`docSig` 里已经没有 `DEFAULT_EGRESS` 了，它只剩拼接），
     而恒红比假绿好、但同样不是判据 —— 这条守的仍然是"两个面同口径"。 */
  assert(/DEFAULT_EGRESS/.test(fnSrc('fromApi') || '') && /DEFAULT_EGRESS/.test(fnSrc('srvSig') || ''),
    '⑦ 🔴🔴 `fromApi`（进屏）与 `srvSig`（脏判定，`docSig` 由它拼出来）必须**同口径**地兜 `DEFAULT_EGRESS` —— '
    + '只兜一处的症状是「一进屏保存键就是亮的」，而屏上**看不出任何异样**')

  /* (i)-15 🆕 第十一批：**开发口语真的没了**（用户拍的第 1 条：「去掉开发口语"不会装配、
     看怎么修"，区分是**用户配置缺失**、不是系统故障」）。
     🔴 判据是**两条负断言 + 一条正断言**：全仓不再有「不会装配」这个词、
     不再有「看怎么修」这种把用户支使去自己找答案的说法，而卡头那行改称「配置缺失」。
     ⚠️ 用**全文件**扫而不是只扫卡头那行：这个词组一旦在卡内横幅、浮层里复活，
     用户看到的仍然是"系统坏了"的口吻（而卡头那行可能已经改对了）。
     ⚠️ 扫的是**模板原文（剥掉 HTML 注释）+ 脚本（注释已掏空）**：⛔ 不扫注释本身 ——
     施工记录里必须能引用用户的原话（"不会装配"就写在那里），拿整份文件去扫会**假红**。 */
  const warnTextSrc = stripHtmlComments(descriptor.template.loc.source || '') + code
  assert(!/不会装配/.test(warnTextSrc) && !/看怎么修/.test(warnTextSrc)
    && /配置缺失/.test(warnTextSrc),
    `⑦ 🔴 全屏不再出现「不会装配」「看怎么修」（实测 ${/不会装配/.test(warnTextSrc)} / `
    + `${/看怎么修/.test(warnTextSrc)}），卡头那行改称「配置缺失」（${/配置缺失/.test(warnTextSrc)}）—— `
    + '用户 2026-10-01 拍的第 1 条：那两句把「**用户少配了一项**」说成了「**系统坏了**」，'
    + '还用平台内部黑话（"装配"）支使管理员自己去猜怎么修')

  /* (i)-16 🆕 第 12 批补记（用户 2026-10-01：「**svg 从对勾换成圆**吧」＋「**连接正常这个
     字体小一点点**」）。两件事**各自的坏法都不报错**：
       ① 正常档那颗胶囊的字形退回 `✅` —— 它是系统**彩色 emoji**（字号 / 基线 / 色相都不由
          本页 CSS 管），而**同一行**旁边那句 `● 启用中` 是**印刷体圆点** ⇒ 一行里两种"点"，
          emoji 那枚还比正文胖一圈。屏上看着"就是有点怪"，没有任何闸门看得见；
       ② 那颗**可点**胶囊的字号被并回通用 `.ext-badge`（12px）—— 同屏 `.ext-badge.warn`
          （跳闸徽章）是**只读**的，两者要不要同档是**另一件事**，没拍之前不许顺手合并。
     ⚠️ 判据是**关系**（这颗 vs 通用那条、圆点 vs 对勾），⛔ 不是"必须是 11px 这个数"
     —— 具体档位归 `tests/test_agent_css_scale.py` 的闭集。 */
  /* ⚠️ **就地取**，⛔ 别用 ⑧ 那节里的 `chip`（它在后面才 `const`，这里是 TDZ
     ⇒ `ReferenceError` ⇒ 整个检查崩掉 ⇒ `mutate.js` 判 `broken`、报"没红"（假绿第 24 类））。 */
  const okText = ((fnSrc('probeChip') || '').match(/cls:\s*'ok'\s*,\s*text:\s*'([^']*)'/) || [])[1] || ''
  assert(okText.includes('●') && !okText.includes('✅'),
    `⑦ 🔴 正常档那颗胶囊用**印刷体圆点** \`●\`（实测 ${JSON.stringify(okText || '(没找到 ok 档)')}）—— `
    + '用户 2026-10-01：「svg 从对勾换成圆吧」：`✅` 是彩色 emoji，与同行的 `● 启用中` '
    + '不是一套字形，而它的字号 / 基线 / 色相**不由本页 CSS 管**（屏上"就是有点怪"）')
  assert(/\.ext-pbtn\s*\{[^}]*font-size:11px/.test(css)
    && /\.ext-badge\s*\{[^}]*font-size:12px/.test(css),
    `⑦ 🔴 那颗**可点**胶囊单独一小档、通用 \`.ext-badge\` 不变（实测 \`.ext-pbtn\` `
    + `${/\.ext-pbtn\s*\{[^}]*font-size:11px/.test(css)} / \`.ext-badge\` `
    + `${/\.ext-badge\s*\{[^}]*font-size:12px/.test(css)}）—— 用户 2026-10-01：`
    + '「连接正常这个字体小一点点」；⚠️ 同屏 `.ext-badge.warn`（跳闸徽章）是**只读**的，'
    + '把字号并进通用那条 = 顺手替另一件事做了决定')

  /* (i)-17 🆕 2026-10-10（第六十三批）：**展开态看得出来**（用户：「点开之后要不显示一个
     更显目的颜色吧，这样用户知道点击区域内进行折叠」）。
     🔴 三件一起钉，三件的坏法**在屏上都看不出错**：
       ① 规则**在不在**：选择器拼错（少个 `[open]`、`>` 写成空格）⇒ 屏上"就是没颜色"，
          而 pytest 只约束取值、不判"这条规则存在"（同 (i)-7 / (i)-10 的理由）；
       ② 色相**必须由 `--c-accent` 推出**：本屏的颜色只讲状态（卡头那颗四态胶囊 + 那行
          黄字=配置缺失），绿 / 红 / 黄三个语义位都已被占 ⇒ 拿 `--c-warning` 去染展开态，
          屏上**照样好看**，但它开始撒谎（"配置缺失"和"这张开着"长得一样）；
       ③ ⛔ 规则里**不许有 `border` 宽度**：加边框会让卡片抖一下（`.is-dragover` 当年就是
          为这个改用 `outline`）—— 分隔线必须走 `box-shadow: inset`（**不占布局**）。
     ⚠️ 判据是**关系**，⛔ 不是"必须是 8%"这个数（具体档位归 `tests/test_agent_css_scale.py`
     的闭集；深浅两个主题下 8% 的感知强度不一样，那条只能真机看）。 */
  const openRule = (css.match(/\.ext-fold-card\[open\]\s*>\s*summary\s*\{([^}]*)\}/) || [])[1] || ''
  const openBg = (openRule.match(/background\s*:([^;]*)/) || [])[1] || ''
  const semanticHue = ['--c-success', '--c-warning', '--c-danger', '--c-info']
    .filter(h => openBg.includes(h))
  assert(!!openRule && /color-mix/.test(openBg) && openBg.includes('--c-accent')
    && semanticHue.length === 0,
    `⑦ 🔴 展开态那条规则（\`.ext-fold-card[open]>summary\`）在 \`agent.css\` 里、`
    + `且底色由 \`--c-accent\` 推出（实测命中 ${!!openRule}、底 = ${JSON.stringify(openBg.trim() || '(没有 background)')}）`
    + '—— 选择器拼错 ⇒ 屏上"就是没颜色"、而所有闸门全绿（pytest 只管取值，不管规则在不在）；'
    + `色相换成语义色 ⇒ 屏上照样好看，但它开始撒谎${semanticHue.length ? `（现在用的是 ${semanticHue.join('、')}）` : ''}`)
  assert(openRule !== '' && !/border(-width|-bottom|-top)?\s*:/.test(openRule)
    && /box-shadow\s*:[^;]*inset/.test(openRule),
    `⑦ 🔴 展开态那条规则**不碰边框宽度**、分隔线走 \`box-shadow: inset\`（实测规则体 = `
    + `${JSON.stringify(openRule.replace(/\s+/g, ' ').trim() || '(没有这条规则)')}）—— `
    + '加 `border-width` 会让卡片抖一下（`.is-dragover` 当年就是为这个改用 `outline`）；'
    + '⛔ 也别改成给 `summary` 加条件内边距：那一跳只在展开瞬间出现，看着像坏掉')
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
//   ③ **屏上留动作，浮层放依据**：那一行仍要把两件事都点名（"我该做什么"），
//      搬进浮层的是"为什么是这两件 / 只读性算什么"。两边各写一份必然漂移。
//      🔄 2026-10-01：原是**三**件事（中间那件是"表态数据出境口径"），该闸门已退役。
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

  /* (a) 屏上那一行：**仍把两件事都点名**（+ 一句口径说明），且这件事只有一处（阳性对照）。
     🔄 2026-10-01：原是**三**件事，中间那件（表态数据出境口径）已退出准入层。 */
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
  /* 🔄 2026-10-01：判据体**一个词都没改**（三个词今天仍在那一行里 —— 后两个是"两件事"，
     「数据出境口径」是句末那句中性说明里的）。变的只是它现在被怎么说：
     原来是"三件事都点名"，今天是"两件事 + 一句说明"。⛔ 别把这三个词缩成两个：
     第三个词是**有意留着**当锚的（`flMissing` 也用它），删了要连带改两处判据。 */
  const missing = ['勾选启用', '数据出境口径', '一个启用中的能力包'].filter(w => !rowTxt.includes(w))
  assert(row && missing.length === 0,
    '⑧ 🔴 屏上那一行仍把**两件事**都点名（勾选启用 / 一个启用中的能力包），并说明'
    + '「数据出境口径」这一格是什么（默认「含业务数据」）'
    + `（实测缺：${missing.join('、') || '无'}）—— 收纳的是**依据**，⛔ 不是"少说一件事"：`
    + '读完这一行就该能照着把装配做对（少写一条 = 管理员做完前一条、模型那边照样是空的）')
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
  /* 🔄 🔴🆕 第六十二批：载荷的形状从 `save()` 体内搬进了 **`serverPayload(s)`**
     （两条写路径共用一份，见 ⑨ 那条）。⇒ 这条扫描面必须**跟着搬**，否则它守的
     变成一句空话：`save()` 里现在只剩 `list.map(serverPayload)`，回执字段混进
     **载荷函数**里它一个字都看不见（M43 重锚后当场暴露了这一点：改了却**没红**）。 */
  const payloadFn = fnSrc('serverPayload')
  const leaked = ['probeAt', 'probeStale', 'probeMsg', 'probeOk']
    .filter(w => (saveFn + payloadFn).includes(w))
  assert(!!saveFn && !!payloadFn && leaked.length === 0,
    '⑧ 🔴 回执字段（`probeAt` / `probeStale` / `probeMsg` / `probeOk`）'
    + '⛔ **不进载荷**（`save()` 与它共用的 `serverPayload()` 两处都扫）'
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
  /* 🔄 🆕 第六十二批：原来这里找的是**那颗全局保存**的 `@click="save()"`。现在屏上
     没有"接 `save()` 的按钮"了（每张卡各一颗，走 `saveOne(si)` / `savePlatform()`），
     但**同一个坑原样还在**：写成 `@click="saveOne"` 会把 `MouseEvent` 当成 `si`。
     🔴 症状比从前更**安静** —— `cfg.value.servers[MouseEvent]` 取到 `undefined`，
     `saveOne` 里那句 `if (!s) return false` 直接吞掉 ⇒ 点一下**什么事都不发生**、
     一个字都不报（整份 `save` 那版至少还会 `map is not a function` 当场炸）。
     ⛔ 这条**必须**读 AST，不能拿正则扫全文：本文件上方（以及 `.vue` 里）逐字写着
     「⛔ 不能写 `@click="save"`」这句注释，扫全文会把它当成故障报出来。 */
  const saveClickSrcs = btns().map(b => dirSource(b, 'on') || '').filter(s => /save/.test(s))
  assert(saveClickSrcs.length === 2
    && saveClickSrcs.every(s => /save(?:One\([^)]*\)|Platform\(\))/.test(s)),
    `⑧ 🔴 两颗保存按钮上写的都是**调用**（\`@click="saveOne(si)"\` / \`@click="savePlatform()"\`，`
    + `实测 ${JSON.stringify(saveClickSrcs)}）—— ⛔ 不能写成 \`@click="saveOne"\`：`
    + '那样第一个实参是 `MouseEvent`（**真值对象**），`servers[si]` 取不到 ⇒ '
    + '这一下**静默什么都不做**、一个字都不报（只有 `:disabled` 与按钮文案在骗人）')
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
  /* 🔴 载荷构造**仍然只有一份**。🔄 🆕 第六十二批：`method: 'PUT'` 那半条判据搬去了 ⑨
     （它现在住在 `_put()` 里，且服务卡那颗也走它）；这里守的是**载荷**那一半 ——
     第六十二批把逐字段映射抽成了 `serverPayload(s)`，于是"只有一份"这句话的判据也跟着变。 */
  const saveFn2 = fnSrc('save')
  assert(/servers:\s*list\.map\(serverPayload\)/.test(saveFn2)
    && (code.match(/function serverPayload\(/g) || []).length === 1,
    `⑧ 🔴 服务载荷**只有一处构造**（\`serverPayload(s)\`，实测定义 `
    + `${(code.match(/function serverPayload\(/g) || []).length} 处；整份写回按 `
    + `\`list.map(serverPayload)\` 拼）—— 「移除即保存」与单卡保存多出来的只是**触发点**，`
    + '⛔ 不是第二条载荷构造；两份形状迟早漂移，而漂移的那一份**不会报错**、只会写坏配置'
    + '（最狠的一种：单卡保存不带 `skills` ⇒ 那个服务的能力包全被删光，200 绿）')
}

// ══ ⑨ 「外部工具」屏第八/九批：首屏摘要 · 拖拽排序 · 主操作上移 · 只有改过才给保存 ══
// 用户 2026-10-01 的第二稿 IA 改版（订正版 = `docs/archive/ext-view-ia-refactor-prd.md` §6 第 8 批）。
// 🔴 **第九批就地翻案了其中一条**：第 8 批的「按风险自动排序」（`sortedServers` / `riskTier`）
// 已整个撤掉，换成**拖拽定顺序** —— 用户原话「这个不需要，支持拖拽排序…顺序永远是顺序排列，
// 别乱序」。自动排序与"人定的顺序"是互斥的：留着它每次重算都会把用户拖的结果冲掉。
// 四条最值钱的不变式 —— 每一条都对应一个「全绿」的坏形状：
//   ① 🔴🔴 **顺序只有人能改，而且改完必须清掉那两个「按下标记人」的状态**：本屏有四处
//      按下标认人（`probing[si]` / `armed === 'srv:' + si` / `delServer(si)` /
//      `addServer` 找刚建的那张卡）。拖动落位会**换人** ⇒ `moveServer` 里那句 `disarm()`
//      与 `probing.value = {}` 是承重的，漏了的症状是"他第二次点确认删除，删掉的是隔壁那张"，
//      而 build / 结构断言 / 变异**全绿** —— 它们锚的是**关系**，不是这个数本身。
//   ② **摘要与列表同源**：四个数里能由本屏算出来的那两个（服务数 / 需处理）必须走
//      **和卡头警示同一份**派生（`needsWork`）；⛔ 别拿 `status.servers_configured`
//      当服务数 —— 它与屏上的卡数会不一致，症状是"摘要说 3 个、我数到 4 张卡"。
//   ③ **主操作在任何滚动位置都找得到**：「添加外部服务」复用既有的 `h2` 右槽
//      `.ext-title-actions`，⛔ 不新造一套；列表末尾那组整个搬走。
//      🔄 🆕 第六十二批：**保存按钮的归属定了**。用户前后提了三次「保存按钮放在屏幕
//      右上角不合理，应该在对应编辑服务的表单当中」；前两批（第八批搬进 `h2` 右槽、
//      第十批让 `h2` 钉住）只修了"够不够得着"；第六十一批我把它搬进 `.ext-body` 顶上的
//      `.ext-save-bar`，被当场否决（「你这样就只有一个全局的按钮了」）⇒ 现在**每张卡
//      各一颗**（平台卡 ⇒ `/platform`、服务卡 ⇒ `/servers/{id}`），判据见本节 (e)。
//      ⛔ 「在标题行那格里」这条判据**作废**（保存按钮已不在 h2），⛔ 也别换成
//      "在 `.ext-body` 里"—— 那个更弱的条件被否掉的那一版也满足。
//   ④ **dirty 只看可持久化字段**：`docSig()` 必须剔掉会话字段（回执 / 闪现 / 发现结果），
//      否则"检测一次"、或"十秒后 flash 自己翻回 false"都会让保存按钮凭空冒出来。
// 第九批的拖拽另有**三条特有**的坑，都写进了下面的断言与变异：
//   · 🔴 哨兵必须是 `null`：`0` 是合法下标（第一张卡）⇒ 拿它当"没在拖"就是**第一张卡
//     永远拖不动**、其余全好（本仓 `x or 60` 吞掉 0 是同款）；
//   · 🔴 `dragover` 要先过守卫再 `preventDefault`：反过来则"拖到自己头上"也是一个落点；
//   · 🔴 手柄必须**单独**是 `draggable`：这张卡里全是 input，整卡可拖 ⇒
//     "按住选一段 URL"变成"把整张卡拖走"。
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  const pm = parentMap(ast)
  const sf = sfc.compileScript(descriptor, { id: 'z9' }).content
  const jsAst = parser.parse(sf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const code = blankComments(sf, jsAst.comments)
  const fnSrc = (name) => {
    let out = ''
    walkJs(jsAst, n => {
      if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) out = code.slice(n.start, n.end)
    })
    return out
  }
  /* 🔴 第八批的判据一半落在 `computed(() => …)` 这类**箭头函数**上，而 `fnSrc` 只认
     `FunctionDeclaration` ⇒ 按名字取到的是空串。空串会让 `!!x && …` 恒红、`/re/.test(x)`
     **恒绿** —— 后者正是假绿（本仓第 24 类同款）。所以另配一个按 `VariableDeclarator`
     取初始化式的助手，⛔ 别把两者混用。 */
  const constInit = (name) => {
    let out = ''
    walkJs(jsAst, n => {
      if (n.type === 'VariableDeclarator' && n.id && n.id.name === name && n.init) {
        out = code.slice(n.init.start, n.init.end)
      }
    })
    return out
  }
  const els = (cls) => {
    const out = []
    walk(ast, n => { if (n.type === ELEM && hasClass(n, cls)) out.push(n) })
    return out
  }
  const allProps = (n) => (n && n.props ? n.props : [])
    .map(x => (x.loc && x.loc.source) || '').join(' ')
  const btns = () => {
    const out = []
    walk(ast, n => { if (n.type === ELEM && n.tag === 'button') out.push(n) })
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
  /* ⚠️ 模板那侧要用**剥掉 HTML 注释**的原文：本屏注释里到处逐字引用被判的字符串
     （`.ext-actions` 那段注释就写着「添加外部服务」、摘要那段注释写着 `servers_configured`），
     不剥就是满分自欺。脚本那侧用 `blankComments` 之后的 `code`，两边各剥各的 ——
     ⛔ 别把 `stripHtmlComments(src)` 的偏移拿去喂 babel 的 comment 表（删字符会让偏移错位）。 */
  const tplNC = stripHtmlComments(descriptor.template.content)
  /* 🔴 读插值**必须**用 `loc.source`：插值节点的 `content` 是个**对象**
     （`{type:4,…}`），`textOf` 对它 push 进去的是 `[object Object]` ⇒ 拿它判
     "这一行里有没有 `nServers`"会**恒绿**（本仓假绿第 25 类同款：判据落在邻居上）。 */
  const interpSrc = (n) => {
    const out = []
    walk(n, c => { if (c.type === 5) out.push((c.loc && c.loc.source) || '') })
    return out.join('|')
  }

  /* ── (a) 🔴🔴 自动排序**整个撤掉**：屏上没有任何一处按状态重排这份清单 ──────────── */
  assert(!/\bsortedServers\b/.test(code) && !/\briskTier\b/.test(code),
    '⑨ 🔴🔴 第 8 批的「按风险自动排序」必须**整个撤掉**'
    + `（\`sortedServers\` / \`riskTier\` 在脚本里实得 ${(code.match(/sortedServers|riskTier/g) || []).length} 处）—— `
    + '用户原话「这个不需要…顺序永远是顺序排列，别乱序」。'
    + '自动排序与"人拖出来的顺序"**互斥**：留着它，每次有人改一下服务状态，'
    + '列表就自己重算一遍、把拖好的顺序冲掉，而这一切没有任何报错')
  /* 🔴 同一条纪律的另一半：全屏 `.sort(` **0 处**。它防的是"换个写法接着自动排"
     （`.sort` 之外还有 `toSorted` / 手写冒泡，所以这条**不是**唯一防线，
     上面那条符号判据才是主判据 —— 但就地重排这一个形状它认得出）。 */
  const sorts = code.match(/\.sort\(/g) || []
  assert(sorts.length === 0,
    `⑨ 🔴 屏上不许有任何就地重排（\`.sort(\` 实得 ${sorts.length} 处）—— `
    + '在 `cfg.value.servers` 上排一次 = **真的**改掉库里那份清单的顺序'
    + '（`save()` 是整份回写），而屏上顺序看着完全正常')

  /* ── (b) 列表遍历**原数组本体**，`si` 就是它在 `cfg.servers` 里的下标 ──────────── */
  const cards = els('ext-card').filter(n => /in\s+cfg\.servers\b/.test(dirSource(n, 'for') || ''))
  assert(cards.length === 1,
    `⑨ 🔴 服务卡遍历的是**原数组本体**（\`v-for\` 里含 \`cfg.servers\` 的 .ext-card，`
    + `实得 ${cards.length} 张）—— 遍历任何"加工过的副本"都是自动排序借尸还魂，`
    + '卡上的「服务 N」也不再等于它真在清单里的位置')
  const card = cards[0]
  const cardFor = card ? (dirSource(card, 'for') || '') : ''
  const cardProps = allProps(card)
  assert(/\(\s*s\s*,\s*si\s*\)/.test(cardFor) && /:key\s*=\s*"si"/.test(cardProps)
    && /:data-si\s*=\s*"si"/.test(cardProps),
    `⑨ 🔴🔴 卡上的 \`si\` 就是**它在 \`cfg.servers\` 里的下标**：\`v-for\` 解构出 `
    + `\`(s, si)\`，\`:key\` 与 \`:data-si\` 都绑它（实测 \`v-for\` 原文 \`${cardFor || '（没找到）'}\`）—— `
    + '换成 `{ s, si }` 那种"从加工过的对象里解构"的形状，`si` 就与真实下标脱钩，'
    + '于是"点第 2 张卡的检测、第 1 张在转"，而四个闸门全绿')

  /* ── (c) 拖拽：手柄 + 落点 + 两个 `null` 哨兵 + 落位后清掉那两个按下标记人的状态 ── */
  /* 🔴 手柄**必须是自己的元素**且写死 `draggable="true"`：卡里全是 input，
     整卡可拖 ⇒ "按住选一段 URL"会变成"把整张卡拖走"。它还得在 `<summary>` 里
     （拖动的那截文字就是卡头那句「服务 N」）。 */
  const grips = els('ext-grip')
  const gripProps = grips.length === 1 ? allProps(grips[0]) : ''
  const gripParent = grips.length === 1 ? pm.get(grips[0]) : null
  assert(grips.length === 1 && /draggable="true"/.test(gripProps)
    && /@dragstart\s*=\s*"onDragStart\(\$event, si\)"/.test(gripProps)
    && /@dragend\s*=\s*"onDragEnd"/.test(gripProps)
    && !!gripParent && gripParent.tag === 'summary',
    `⑨ 🔴 拖拽手柄只有一处、且在卡头 \`<summary>\` 里、带 \`draggable="true"\` 与 `
    + `\`@dragstart\`/\`@dragend\`（实得手柄 ${grips.length} 处、`
    + `父标签 \`${gripParent ? gripParent.tag : '（没有父）'}\`）—— `
    + '手柄挪出卡头就说不清"拖的是哪张卡"；写成 `:draggable` 绑定则多一处能漂的地方')
  /* 落点 = **卡片根**（⛔ 不是 `summary`：收起时只有卡头一条，落点会小得对不准）。 */
  assert(/@dragover\s*=\s*"onDragOver\(\$event, si\)"/.test(cardProps)
    && /@dragleave\s*=\s*"onDragLeave\(\$event, si\)"/.test(cardProps)
    && /@drop\s*=\s*"onDrop\(\$event, si\)"/.test(cardProps)
    && /'is-dragging':\s*dragSi === si/.test(cardProps)
    && /'is-dragover':\s*dragOverSi === si/.test(cardProps),
    '⑨ 🔴 卡片根上要挂齐**落点三件套**（`dragover` / `dragleave` / `drop`）'
    + '与两个状态类（`is-dragging` / `is-dragover`，都按 `si` 判）—— '
    + '少 `@dragover` ⇒ 浏览器不触发 drop，松手什么都没发生；'
    + '少 `@dragleave` ⇒ 落点环拖走之后还亮着')
  /* 🔴🔴 两个哨兵必须是 `null`：`0` 是**合法下标**（第一张卡）⇒ 拿它当"没在拖"，
     第一张卡就永远拖不动，而其余几张全好（本仓 `x or 60` 吞掉 0 是同款）。 */
  assert(/^ref\(\s*null\s*\)$/.test(constInit('dragSi'))
    && /^ref\(\s*null\s*\)$/.test(constInit('dragOverSi')),
    '⑨ 🔴🔴 拖拽的两个状态量初值必须是 `null`（实测 '
    + `\`dragSi = ${constInit('dragSi') || '（没找到）'}\` / `
    + `\`dragOverSi = ${constInit('dragOverSi') || '（没找到）'}\`）—— `
    + '写成 `\'\'` 或 `0` 的话，`0` 恰好是**第一张卡的下标**：'
    + '症状是"第一张卡怎么拖都没反应、后面几张都正常"，而四个闸门全绿')
  /* 🔴 `dragover` 先过守卫、再 `preventDefault`：反过来则"拖到自己头上"也是一个合法落点，
     每一次悬停都算数 ⇒ 松手那一刻的插入位置是随机的（看着像"拖了没反应"）。 */
  const dov = fnSrc('onDragOver')
  const guardAt = dov.indexOf('dragSi.value === null')
  const pdAt = dov.indexOf('preventDefault')
  assert(guardAt >= 0 && pdAt > guardAt,
    `⑨ 🔴 \`onDragOver\` 必须**先**判"有没有在拖 / 是不是拖的它自己"**再** \`preventDefault\``
    + `（实测守卫@${guardAt} / preventDefault@${pdAt}）—— 顺序反了就是`
    + '"拖到自己头上也接受这一落"，松手插到哪一格变成随机的')
  /* 🔴 Firefox 不 `setData` 就**根本不启动拖拽**（值用不上，但这一步不能省）——
     这一条只在 Firefox 上红，是"换个浏览器就拖不动"的那种缺陷。 */
  assert(/setData\(/.test(fnSrc('onDragStart')),
    '⑨ 🔴 `onDragStart` 里必须有 `dataTransfer.setData(...)` —— '
    + 'Firefox 不设 dataTransfer 就**不会启动**拖拽（Chrome 无所谓）⇒ '
    + '症状是"换成 Firefox 之后手柄拖不动了"，而本机怎么试都是好的')
  /* 🔴 `dragleave` 会从**子元素**冒泡上来（指针只是从卡面移到卡里某行小字上）——
     不判 `relatedTarget` 的话落点环一路闪。 */
  assert(/currentTarget\.contains\(/.test(fnSrc('onDragLeave')),
    '⑨ 🔴 `onDragLeave` 必须判 `e.currentTarget.contains(e.relatedTarget)` —— '
    + '`dragleave` 从子元素冒泡上来，不判的话指针在卡内移动就算"离开"，落点环一直闪')
  /* 🔴 `onDrop` 是**结构性改动**，必须与「移除」共用同一道 `saving` 闸门
     （两份整份写互相覆盖时，两次请求**都是 200**）。 */
  const dop = fnSrc('onDrop')
  assert(/preventDefault\(\)/.test(dop) && /saving\.value/.test(dop),
    '⑨ 🔴 `onDrop` 要 `preventDefault()`（不然浏览器按默认动作处理这一落）'
    + '**且**共用 `saving` 闸门 —— 拖拽与「移除」是同一条整份写路径，'
    + '各走各的 ⇒ 两份写互相覆盖，而两次请求都是 200')
  /* 🔴🔴 落位之后那两个"按下标记人"的状态必须清 —— 这是第九批最贵的一句。 */
  const mv = fnSrc('moveServer')
  assert(/disarm\(\)/.test(mv) && /probing\.value\s*=\s*\{\}/.test(mv),
    '⑨ 🔴🔴 `moveServer` 里必须同时清掉 `disarm()` 与 `probing.value = {}` —— '
    + '两者都按**下标**记人（武装键是 `\'srv:\' + si`、检测中也是 `probing[si]`），'
    + '拖完下标换了人：用户之前点亮的那颗「确认删除」**已经把确认权交给隔壁那张卡了**，'
    + '他再点一下删掉的是**别人** —— 而这一屏，看不出任何异常')
  /* 且 `disarm` 得真的**从 `useArmConfirm()` 里取出来**：漏了解构 = 运行到这句就
     `ReferenceError`，整条拖拽路径当场断（build 与所有结构断言照样全绿）。 */
  assert(/const\s*\{\s*armed,\s*press,\s*disarm\s*\}\s*=\s*useArmConfirm\(\)/.test(code),
    '⑨ 🔴 `disarm` 必须从 `useArmConfirm()` 里取出来（`const { armed, press, disarm } = …`）'
    + ' —— 只在 `moveServer` 里写 `disarm()` 而没解构，运行到那句就是 `ReferenceError`，'
    + '症状是"一松手就报错、卡片根本不动"，而 build 与所有结构断言全绿')
  /* 🔴 落位是**插入**（`splice(to, 0, …)`）而不是交换，且失败**退回原顺序**
     —— 与 `delServer` 同一条纪律：画面与库里永远一致。 */
  /* ⚠️ 判据是**次数**（`arr.splice(` 恰好 2 次）而⛔ 不是"找不找得到 `splice(to, 0,`"：
     换成交换的写法里那句**照样在**，只判"在不在"就是一条恒绿的假判据
     （M96 第一次跑就是**没红** —— 本仓假绿第 25 类：判据匹配到了同一个切片里的邻居）。
     插入 = 1 次摘出 + 1 次插入；交换 = 4 次。 */
  const mvSplices = mv.match(/arr\.splice\(/g) || []
  assert(mvSplices.length === 2 && /arr\.splice\(to,\s*0,\s*moved\)/.test(mv)
    && /if\s*\(!ok\)\s*cfg\.value\.servers\s*=\s*before/.test(mv),
    `⑨ 🔴 \`moveServer\` 落位是**插入**（\`splice(to, 0, moved)\`，⛔ 不是交换；`
    + `实测 \`arr.splice(\` ${mvSplices.length} 次，交换是 4 次），`
    + '且写回失败要**退回原顺序**（`if (!ok) cfg.value.servers = before`）—— '
    + '留着一个"屏上换了序、库里没换"的状态，正是这一屏反复出现的那类静默分叉')
  /* 🔴 拖拽的写回**走 `save()`**（⛔ 不自己发 PUT）：整屏只准有一处 `method: 'PUT'`。 */
  assert(/await save\(arr/.test(mv) && (code.match(/method:\s*'PUT'/g) || []).length === 1,
    '⑨ 🔴 拖拽之后必须调 `save()` 写回（实测 PUT 出口 '
    + `${(code.match(/method:\s*'PUT'/g) || []).length} 处）—— `
    + '整屏只有 `save()` 这一条整份写路径（载荷形状、`skills` 三态、`saving` 闸门都在里面），'
    + '自己再发一个 PUT = 又一份要各自维护的载荷')

  /* ── (d) 摘要四个数：两个本屏算、两个取 status，且「需处理」与卡头警示**同一份** ── */
  /* 🔄 2026-10-01 口径反转：这条原来数的是源串 `missingEgress(s).length || packGap(s)`
     恰好 3 次。那半截恒为假、已随闸门删净 ⇒ 改成数 `packGap(` 的**调用点**。
     🔴 数的是**代码**：`code` 过了 `blankComments`、`tplNC` 过了 `stripHtmlComments`
     ⇒ 注释与施工记录里那些引用**不计入**（否则这条会跟着文档改动飘 —— 而它守的是行为）。
     ⚠️ 数字**实测**：下面的 `nwJsAll` 里含 `function packGap(s)` 那一行，减掉它才是调用点。
     ⛔ 改这一屏任何一处 `packGap` 用法之前先看这条断言。 */
  const nwRe = /packGap\(s\)/g
  const nwTpl = (tplNC.match(nwRe) || []).length
  const nwJsDef = (code.match(/function packGap\(s\)/g) || []).length
  const nwJs = (code.match(nwRe) || []).length - nwJsDef
  assert(nwTpl === 3 && nwJs === 3 && nwJsDef === 1,
    '⑨ 🔴 「一个能力包都没有」这个判据全屏**恰好 6 个调用点**（模板 3：卡头警示 / 卡内横幅的 '
    + '`v-if` / 卡内那句正文；脚本 3：`cardWarn` / `warnTip` / `needsWork`；'
    + `实测模板 ${nwTpl} + 脚本 ${nwJs}（另有定义 ${nwJsDef} 处））—— `
    + '多一处 = 有人又写了一份条件（摘要与列表会各说各的），'
    + '少一处 = 有人把其中一处改成了别的形状（那时卡头与卡内那两条警示不再同源）')
  const nSrv = constInit('nServers')
  assert(!!nSrv && /cfg\.value\.servers/.test(nSrv) && /\.length/.test(nSrv) && !/status/.test(nSrv),
    '⑨ 🔴 摘要里的「服务数」取**屏上的卡数**（`cfg.value.servers.length`）—— '
    + '⛔ 不是 `status.servers_configured`：它与卡数会不一致，'
    + '而这一行就贴着卡列、两个数挨着看，"摘要说 3 个、我数到 4 张卡"是最难自查的一类')
  const nTodoC = constInit('nTodo')
  assert(!!nTodoC && /needsWork/.test(nTodoC),
    '⑨ 🔴 「需处理」走的是**和卡头警示同一份**派生 `needsWork` —— '
    + '另写一遍条件的漂移形态是"摘要说 1 项、列表里翻不出那一项"')
  assert(!/servers_configured/.test(tplNC),
    '⑨ 🔴 ⛔ 全屏不再引用 `status.servers_configured`（服务数已换成 `cfg.value.servers.length`）—— '
    + '两个服务数并存时，改一处漏一处的症状是摘要与卡数对不上，而两边**都看着对**')
  const sums = els('ext-sum')
  assert(sums.length === 1,
    `⑨ 🔴 **首屏摘要**只有一处（实得 ${sums.length}）—— `
    + '它是"进页面 3 秒能判断什么"的唯一落点')
  /* 🔄 🆕 第三十九批：摘要从「标题下」搬进了 `.ext-srv-box` 的顶部（用户：「这个提示需要放在
     这个虚线框内部上方」）⇒ 第八批那条「`h2` 与第一张卡之间只有它」**作废**，判据改成
     **父元素**关系。⚠️ 这正是"位置"类判据最容易写成的**恒真**形状（类名一直在，只是搬了家）
     ⇒ M122 把它挪回 `.ext-body` 直接子元素，证明这一条真的在判父元素。 */
  const sumParent = sums.length === 1 ? pm.get(sums[0]) : null
  assert(sums.length === 1 && !!sumParent && hasClass(sumParent, 'ext-srv-box'),
    `⑨ 🔴 摘要的**直接父元素**是服务清单那个外框（实得 `
    + `${sumParent ? '<' + sumParent.tag + '>.' + staticClass(sumParent).trim() : '(没找到)'}）`
    + ' —— 只判「类名在」是恒真的：搬回标题下它照样绿，而用户要的那件事'
    + '（这一行属于服务区）就没有了')
  const sumTxt = sums.length === 1 ? textOf(sums[0]) : ''
  const sumInterp = sums.length === 1 ? interpSrc(sums[0]) : ''
  const sumMiss = ['个服务', '连通', '工具'].filter(w => !sumTxt.includes(w))
  const sumMissI = ['nServers', 'status.servers_ready', 'status.discovered', 'nTodo', 'lastFail']
    .filter(w => !sumInterp.includes(w))
  assert(sums.length === 1 && sumMiss.length === 0 && sumMissI.length === 0,
    '⑨ 🔴 摘要把**四个数**都摆出来（服务数 / 连通 / 工具 / 需处理，实测缺：'
    + `${sumMiss.concat(sumMissI).join('、') || '无'}）—— `
    + '少一个数，这一行就回答不了"我现在要不要动它"')
  /* 🔴🔴 重复实现在摘要行里，就是把**给模型看的话**摆给管理员 —— 见 ExtView.vue 里
     `lastFail` 那条注释。这两条各守一半：模板不许引原文（M123），函数必须真的截（M124）。 */
  assert(!sumInterp.includes('status.last_error'),
    '⑨ 🔴 摘要里那截「最近一次失败」走的是**截过第一句**的 `lastFail`，'
    + '⛔ 不是 `status.last_error` 原文 —— 那个串是 `describe_exception()` 写给**模型**的'
    + '（第二句是对模型的建议：「你可以基于已有信息作答，或换个不需要该工具的路径」），'
    + '原样摆到管理员首屏就是替模型说话，并把一行摘要撑成一段')
  const lastFailC = constInit('lastFail')
  assert(!!lastFailC && /last_error/.test(lastFailC) && /indexOf\(/.test(lastFailC)
    && /slice/.test(lastFailC),
    '⑨ 🔴 `lastFail` 是**从 `last_error` 按句号截出来的**（要同时找得到 `last_error`、'
    + '`indexOf(` 与 `slice`）—— 少了 `slice` 这一句，它就退回整串，'
    + '而模板那边一条断言也看不出差别（`{{ lastFail }}` 长得一模一样）')
  /* 🔴 「已连通」是**平台侧**合计（服务配置齐全、能装配），与卡头那颗胶囊（**检测回执**）
     不是一件事 —— 两轮报障都出在"把两个数当成同一个"。点它的那一格必须自带一句解释，
     而解释会写在 `title` 上（⛔ 不是标题栏那一行里再塞一句长话，那会把摘要撑成一段）。 */
  const readyTips = []
  walk(ast, n => { if (n.type === ELEM && /平台侧/.test(allProps(n))) readyTips.push(n) })
  assert(readyTips.length === 1 && /连通/.test(textOf(readyTips[0])),
    `⑨ 🔴 「连通」那一格自带一句"这是**平台侧**统计"的解释（实得 ${readyTips.length} 处）—— `
    + '它和卡头胶囊（这一张卡的**检测回执**）不是同一个数，不写清就会有管理员'
    + '拿"连通 1"去解释"为什么有两张卡是绿的"（或反过来）。'
    + '⚠️ 第三十九批把标签从「已连通 N 个」压成「连通 N」，这条判据的取词跟着改'
    + '（⛔ 别再按「已连通」写：那会让它**恒红**）')

  /* 🔄 🆕 2026-10-01 第四十三批：**虚线框那个区域名升到独立标题行**（用户：「是的，还是
     需要升到独立标题行」）—— 第四十二批那个"并进行首"的克制版（`.ext-sum-h`）被否了。
     它在这之前是全屏**唯一没有名字的区域**（`h2` 有、卡头有，只有它没有），
     而它恰恰是第三十八批点名「属于页面的核心内容」的那一块。
     🔴🔴 判据必须是**位置** —— "屏上某处有 `ext-srv-title`" 是**恒真**的：把标题行挪到
     框尾、挪进某张卡、挪出框，三种坏形状**全都照样绿**（同第四十一批 ⑦(c) 那条父元素
     断言、也是第四十批 B3「只判类名在 = 恒真」同一个坑）。
     ⚠️ 取的是**第一个元素子节点**（`c.type === ELEM`）：它前面那几条是**注释**节点
     （type 3）⇒ 按 `.children[0]` 取会取到注释、恒红。 */
  const srvBox9 = els('ext-srv-box')
  const boxKids = srvBox9.length === 1 ? (srvBox9[0].children || []).filter(c => c.type === ELEM) : []
  const srvTitle = boxKids[0]
  assert(boxKids.length > 0 && !!srvTitle && hasClass(srvTitle, 'ext-srv-title'),
    `⑨ 🔴 虚线框里**第一行**就是那块区域的标题行 \`.ext-srv-title\`（实得第一个元素子节点：`
    + `${srvTitle ? '<' + srvTitle.tag + '>.' + staticClass(srvTitle).trim() : '(一个元素子节点都没有)'}）`
    + ' —— 只判"屏上某处有它"是恒真的：挪到框尾、挪进卡头、挪出框，三种坏形状全都绿')
  /* 🔴 这一条守的是**这一行的档位从哪来**：它同时挂着 `.ext-card-title`（15px / 600 那一档），
     自己⛔ 一个字都没抄。少了那个类名，它会掉出标题档、长得和下面那串 13px 灰字一模一样
     —— 而屏上看着"也挺正常"（完整论证在 `agent.css` 那条 `.ext-srv-title` 上）。 */
  assert(!!srvTitle && hasClass(srvTitle, 'ext-card-title'),
    `⑨ 🔴 那行标题**同时挂着** \`.ext-card-title\`（实得类名：`
    + `${srvTitle ? staticClass(srvTitle).trim() : '(没找到)'}）—— 15px / 600 是**继承**来的，`
    + '少了它这一行会掉出标题档、与下面那串 13px 灰字糊成一片，而所有闸门都不红')
  const srvName = srvTitle ? (() => {
    const out = []
    walk(srvTitle, n => { if (n.type === ELEM && hasClass(n, 'ext-srv-title-txt')) out.push(n) })
    return out[0]
  })() : null
  assert(!!srvName && textOf(srvName).trim() === '服务清单',
    `⑨ 🔴 那个区域名**逐字**是「服务清单」（实得「${srvName ? textOf(srvName).trim() : '(没找到)'}」）`
    + ' —— 它是这块区域的**名字**：改一个字就是另一块区域，而它已经落进 PRD 与用户拍板的记录里')
  /* 🔴 图标**必须是那行标题的第一个元素子节点**：`.ext-card-title>span:first-child` 那条规则
     （`display:inline-flex` + 灰）只有落在第一个 span 上才生效 —— 换个位置，图标就没盒子撑、
     还会继承错颜色。⚠️ 另一件事也挂在这条上：字形**逐字**是 `Icons.service`。它是本模块
     **唯一一枚零引用**的现成字形；`nodes` 已被上面那张「平台开关与现状」占了、`shield` 已被
     第四十一批那段安全提示占了 —— 本模块的规矩是"同一个字形只能有一个意思"。 */
  const tKids = srvTitle ? (srvTitle.children || []).filter(c => c.type === ELEM) : []
  const tIco = tKids[0]
  assert(!!tIco && tIco.tag === 'span' && /Icons\.service\b/.test(dirSource(tIco, 'html') || ''),
    `⑨ 🔴 那行标题的**第一个元素**是那枚图标，且它逐字是 \`Icons.service\`（实得 `
    + `${tIco ? '<' + tIco.tag + '> ' + (dirSource(tIco, 'html') || '(没有 v-html)') : '(一个元素子节点都没有)'}）`
    + ' —— 位置是判据（`>span:first-child` 那条规则只有落在第一个 span 上才生效）；'
    + '换成 `nodes` 就更糟：那枚已经被上面那张「平台开关与现状」占了，一键一义当场破')
  /* 🔴 **反向**：第四十二批那个行内标签不许偷偷回来。只删不加的话，"改回去"重跑**全绿**
     （第四十批 B1/B2 的既定纪律）—— 而屏上会变成同一块区域**挂着两个名字**。 */
  assert(els('ext-sum-h').length === 0,
    `⑨ 🔴 第四十二批那个行内标签 \`.ext-sum-h\` **没有偷偷回来**（实得 ${els('ext-sum-h').length} 处）`
    + ' —— 名字已经在标题行上了；它长回来就是同一块区域挂着两个名字，而 build 与其余断言全绿')

  /* ── (e) 主操作上移到标题行，且**只有一处** ────────────────────────────────── */
  /* ⚠️ `.ext-title-actions` 在本屏是**复用**的槽位（服务卡头也用同一格），
     ⇒ 判据必须是"它是 `h2` 的直接子元素"这个**关系**，⛔ 不是全屏计数。 */
  const slots = els('ext-title-actions').filter(n => {
    const p = pm.get(n)
    return !!p && p.type === ELEM && p.tag === 'h2'
  })
  assert(slots.length === 1,
    `⑨ 🔴 标题行右侧那格 \`.ext-title-actions\` 只有一处、且它是 \`h2\` 的**直接子元素**`
    + `（实得 ${slots.length}）—— 它是**既有**的右对齐槽，⛔ 不新造一套`
    + '（新造 = 又多一份要各自维护的对齐规则）；另起一行则"滚到哪儿都找得到"就失效了')
  const slot = slots[0]
  const addBtns = btns().filter(b => /addServer/.test(allProps(b)))
  assert(addBtns.length === 1 && pm.get(addBtns[0]) === slot,
    `⑨ 🔴 「添加外部服务」那颗按钮在标题行那格里、且**全屏只有一颗**`
    + `（实得 ${addBtns.length} 颗）—— 两处各留一颗 = 又长出第二个入口`)
  /* ══ 🆕🔴🔴 第六十二批：保存按钮的**归属**（用户第三次提、并当场否决了我的中间版本）══
     用户原话：「有个点需要改一下，就是目前编辑外部工具，我们是把保存按钮放在了屏幕右上角，
     这个操作行为特别不合理，应该放在对应编辑服务的表单当中，表单的右上角会不会更好点」，
     我做了个 `.ext-save-bar`（`sticky` 钉在表单顶上），他随即否决：
     「不对吧，我们服务清单的卡片是在 ext-card 里面，但是你的保存按钮一直是在 ext-body，
     你这样不是只有一个全局的按钮了吗？**和我说的需求完全不一样**」。
     ⇒ 判据必须是**归属**：每颗保存按钮的祖先里必须有 `.ext-card`（它就是"这张表单"），
     ⛔ 不是"它在 `.ext-body` 里"（那个更弱的条件 `.ext-save-bar` 也满足，正是被否掉的那版）。
     🔴 三颗形状一起钉：
       ① 全屏**恰好两颗**保存按钮：`savePlatform()`（平台卡）与 `saveOne()`（服务卡，
          在 `v-for` 里 ⇒ 源码一处、n 张卡各渲染一颗）；
       ② 各自的门是**自己那张卡**脏了才出现（`platDirty` / `cardDirty(s, si)`），
          且都带 `saving`（保存进行中它得还在，否则「保存中…」跟着按钮一起消失）；
       ③ 各走**自己的端点**（`/platform` / `/servers/{id}`）—— 拿整份 PUT 顶替就是
          "点一下保存把别的服务全删掉"（缺键=清空，200 绿）。
     ⚠️ 这三条**互不蕴含**：只有 ②能过而 ③写成整份 PUT 时，屏上一切正常、库里全空。 */
  const oneBtns = btns().filter(b => /saveOne\(/.test(allProps(b)))
  const platBtns = btns().filter(b => /savePlatform\(/.test(allProps(b)))
  assert(oneBtns.length === 1 && platBtns.length === 1,
    `⑨ 🔴🔴 全屏**恰好两颗**保存按钮：平台卡那颗走 \`savePlatform()\`、服务卡那颗走 \`saveOne()\``
    + `（实测 savePlatform ${platBtns.length} 颗 / saveOne ${oneBtns.length} 颗）—— `
    + '服务卡那颗在 `v-for` 里 ⇒ 源码只有一处、n 张卡各渲染一颗（这正是用户要的'
    + '「n 个服务清单编辑页里面都要有保存按钮」）；⛔ 别再长出第三颗或退回"屏幕级的一颗"')
  const saveBtn = oneBtns[0]
  const platBtn = platBtns[0]
  /* 找一个祖先里**含某类名**的元素（"这颗按钮属于哪张表"只能这样问）。 */
  const ancWith = (n, cls) => {
    let p = pm.get(n)
    while (p) { if (p.type === ELEM && hasClass(p, cls)) return p; p = pm.get(p) }
    return null
  }
  const cardOf = (b) => (b ? ancWith(b, 'ext-card') : null)
  assert(!!cardOf(saveBtn) && !!cardOf(platBtn) && cardOf(saveBtn) !== cardOf(platBtn),
    '⑨ 🔴🔴 两颗保存按钮**各自落在不同的 `.ext-card` 里**（实测服务卡那颗：'
    + `${cardOf(saveBtn) ? '在' : '不在'}卡内 · 平台卡那颗：${cardOf(platBtn) ? '在' : '不在'}卡内）`
    + ' —— 「在不在卡里」就是这一次需求的**全部**：他否决 `.ext-save-bar` 的原话是'
    + '「你的保存按钮一直是在 ext-body……不是只有一个全局的按钮了吗」。'
    + '⚠️ 弱化成"在 `.ext-body` 里"会让被否掉的那版**照绿**（本仓第 24 类假绿）')
  assert(!!saveBtn && /v-if\s*=\s*"cardDirty\(s,\s*si\)\s*\|\|\s*saving"/.test(allProps(saveBtn)),
    '⑨ 🔴 服务卡那颗保存的 `v-if` 是 `cardDirty(s, si) || saving`（FR-P0-03 逐卡版：'
    + '**这一张**改过才出现，⛔ 不是整屏 `dirty`）—— '
    + '⛔ 也不能少了 `saving`：保存进行中它得还在，否则「保存中…」跟着按钮一起消失，'
    + '用户看到的是"点了一下，按钮没了"而不是"正在保存"')
  assert(!!platBtn && /v-if\s*=\s*"platDirty\s*\|\|\s*saving"/.test(allProps(platBtn)),
    '⑨ 🔴 平台卡那颗保存的 `v-if` 是 `platDirty || saving`（同上，只是范围换成平台那两格）—— '
    + '⚠️ 两个判定式**必须各自独立**：写成同一份 `dirty` 就是退回"一颗管全屏"')
  /* 🔄🆕 第六十二批之二：那颗按钮在**这一组里的位置**。用户看过第一版（它排在最前）之后说：
     「编辑之后，未保存，保存这个按钮是不是可以放在**最右侧**，也就是移除按钮右边」。
     🔴 判据 = 它是 `.ext-title-actions` 这个槽里的**最后一个元素子节点**（在「移除」之后）。
     ⚠️ 与上面几条**互不蕴含**：在不在卡里（归属）、`v-if`（门）、端点（载荷）全对，
     位置仍可能回到被否掉的那一版（挤在「检测 / 移除」前面）⇒ 只有这一条看得见。
     🔴 为什么不能"随便放"：**平台那张卡的保存按钮本来就住在标题行最右端**（`.ext-title-note`
     之后，自带 `margin-left:auto` ⇒ 整组贴右）—— 两颗同类动作同一个位置，读法才只有一种。
     ⚠️ 代价已量、别当 bug：这组是右锚定的（`.ext-title-actions{margin-left:auto}`）⇒
     插在末尾会把「检测 / 移除」整体左推一个按钮宽（~60px）；插在最前则它们不动。 */
  const actSlot = saveBtn ? ancWith(saveBtn, 'ext-title-actions') : null
  const actKids = actSlot ? (actSlot.children || []).filter(c => c.type === ELEM) : []
  assert(!!saveBtn && !!actSlot && actKids.length > 0 && actKids[actKids.length - 1] === saveBtn,
    '⑨ 🔴 服务卡那颗保存按钮是它那格动作组（`.ext-title-actions`）里的**最后一颗**、'
    + '**也就是移除按钮右边**（实测槽内 ' + `${actKids.length} 颗、它 `
    + `${actKids.length && actKids[actKids.length - 1] === saveBtn ? '是' : '**不是**'}最后一颗）`
    + '—— 用户：「编辑之后，未保存，保存这个按钮是不是可以放在最右侧」。'
    + '⚠️ 平台那张卡那颗**本来就在最右端**（住 `.ext-title-note` 之后）⇒ 两颗同一个位置。')

  /* 🔴🔴 那一发 PUT 必须带 `_silent`（2026-10-01 用户：「**为啥拖拽我看屏幕上方还有运行
   *  进度一样的，看上去像是卡顿**……不能静默吗，让用户察觉不到」）。
   *  那条线**不是本屏画的** —— 是 `App.vue` 的全局 2px 指示条（`v-if="app.busy > 0"`，
   *  `position:fixed;top:0`，全宽 accent 色），由 `stores/app.js` 的 `busy` 驱动，
   *  **200ms 之后才亮**。本屏唯一能让它亮的就是这几发 PUT（`load()` 与两条导出端点
   *  早就是 `_silent`）。
   *  🔴 为什么本屏不需要它：每个调用点**都有本地反馈**（发起处那颗按钮变「保存中…」
   *  并禁用 / 导入那节写着「正在处理…」）；拖拽更特殊 —— `moveServer` **先 `splice`
   *  本地再 `await`**，卡片在松手那一刻已经到位，屏幕上**没有任何东西在等这一发请求**。
   *  ⚠️ 它**不缩短等待**（服务端那 20s 有界的预热照旧）—— 这条断言守的只是"别再挂一条
   *  没人需要的'有人还在等'"。
   *  🔄 🔴🆕 第六十二批：这三发 PUT **合并进了一个 `_put()`**（第六十二批之前只有
   *  `save()` 一处）⇒ 断言从"扫 `save()` 体内"改成"`_put()` 体内有它、且**全文件只有
   *  一次 `method: 'PUT'`**"。⚠️ 别把这条改回"每个函数各扫一遍"：那样三处各写一份
   *  `_silent` 的漂移（漏一处就是那条进度条只在一颗按钮上闪）会**照绿**。 */
  const saveFn = fnSrc('save') || ''
  const putFn = fnSrc('_put') || ''
  assert(/method:\s*'PUT'/.test(putFn) && /_silent:\s*true/.test(putFn)
    && (code.match(/method:\s*'PUT'/g) || []).length === 1,
    '⑨ 🔴 三条写路径共用一个 `_put()`，它带 `_silent: true` 且**全文件只有这一处** '
    + `\`method: 'PUT'\`（实测 ${(code.match(/method:\s*'PUT'/g) || []).length} 处）—— `
    + '那颗全局 2px 进度条不该由本屏点亮：少了 `_silent`，拖拽松手后屏幕顶上闪一条'
    + '"运行进度"，读起来就是"卡了一下"，而卡片**早就已经到位了**；'
    + '多出一处 PUT = 又一条不经过 `_put()` 的写路径')

  /* 🔴 两颗按钮各自打**自己的端点**（这是"只存这一张"在请求层的判据）。 */
  const oneFn = fnSrc('saveOne') || ''
  const platFn = fnSrc('savePlatform') || ''
  assert(/\/servers\/'/.test(oneFn) && /encodeURIComponent\(sid\)/.test(oneFn),
    '⑨ 🔴 服务卡那颗写 `/api/v1/admin/mcp-ext/servers/{id}`（实测 `saveOne()` 里'
    + `${/\/servers\/'/.test(oneFn) ? '有' : '**没有**'}那个路径）—— `
    + '拿整份 PUT 顶替它，点一下「保存」就把**其他所有服务删光**'
    + '（`save_config` 对缺键是清空语义，而 HTTP 是 200、提示还是绿的）')
  assert(/\/platform'/.test(platFn),
    '⑨ 🔴 平台卡那颗写 `/api/v1/admin/mcp-ext/platform`（只那两格）—— '
    + '同一条理由：⛔ 别让它走整份 PUT，也⛔ 别让它顺手带上 `servers`')
  assert(/serverPayload\b/.test(oneFn) && /servers:\s*list\.map\(serverPayload\)/.test(saveFn),
    '⑨ 🔴🔴 **载荷只有一份**：`saveOne()` 与整份 `save()` 都从 `serverPayload(s)` 取（实测 '
    + `saveOne ${/serverPayload\b/.test(oneFn) ? '有' : '**没有**'} · `
    + `save ${/servers:\s*list\.map\(serverPayload\)/.test(saveFn) ? '有' : '**没有**'}）—— `
    + '各写一份的形状漂移是"整份保存带 `skills`、单卡保存不带" ⇒ 单卡保存把这个服务的'
    + '能力包**静默删光**，返回 200 且提示是绿的')

  /* 🔴🔴 **拖拽成功后一个字都不说**（用户 2026-10-01：「**这种拖拽之后的提示信息不需要，
     删掉吧**」—— 删掉的是那条 `✅ 已把服务调到第 N 位（只影响清单次序，能调的工具不变）`）。
     ⚠️ 这是一条**负断言**（"不许有"），而本仓的负断言必须先证明"它真的能红" ——
     ⇒ M113 把那句文案加回去必红。
     🔴 两条一起才成立，缺一条就是另一个 bug：
       ① `moveServer` 那次写回传**空串**；
       ② `save()` 的成功分支**照原样**把 `msg` 写成 `okText`（⛔ 不 `||` 兜底一句"已保存"）
          —— 空串经 `v-if="msg"` 那行**什么都不渲染**，这就是"静默"的**全部**实现；
       ③ 而 `catch` 那支**照旧**写红字 ⇒ **静默的只有成功那一支**。
     ⚠️ 取法：`mv` / `saveFn` 都在这条**之前**定义（`saveFn` 见上一段）——
     把这段挪到 `const saveFn` **之前**就是 TDZ ⇒ 整个检查崩掉、`mutate.js` 读成"没红"。 */
  const srvOkCall = (mv.match(/await save\(arr[^\n]*/) || [])[0] || '(没找到)'
  assert(/await save\(arr,[ \t]*''\)/.test(mv),
    `⑨ 🔴🔴 拖拽写回**不带成功提示**（要 \`await save(arr, '')\`，实测拿到 ${JSON.stringify(srvOkCall)}）—— `
    + '卡片在松手那一刻已经在新位置（上面那次 `splice` 是同步的），而这一屏"存进去了"的'
    + '常规回执落在**标题行那颗按钮**上 ⇒ 再补一句"已保存"＝把一次不需要确认的动作'
    + '变成需要确认（用户原话：「这种拖拽之后的提示信息不需要」）')
  assert(/msg\.value = okText;/.test(saveFn) && /msg\.value = '❌ /.test(saveFn),
    '⑨ 🔴 `save()` 成功后 `msg` **原样**取 `okText`（⛔ 不 `||` 兜底一句"已保存"），'
    + '且 `catch` 那支**照旧**写红字（实测 `msg.value = okText;` '
    + `${/msg\.value = okText;/.test(saveFn) ? '在' : '不在'} · \`msg.value = '❌ …'\` `
    + `${/msg\.value = '❌ /.test(saveFn) ? '在' : '不在'}）—— `
    + '空串静默的只有**成功**那一支：失败若也静默，拖拽写不进去时画面会自己退回原顺序，'
    + '而「为什么退回去」一个字都没有')
  const strayActs = els('ext-actions')
    /* 🆕 第十批：保存按钮的文案改成「保存**全部**更改」⇒ 这条负断言的词表必须跟上，
       ⛔ 不然它**静默变弱**（它是"列表里不许再出现主操作"，少列一个词 = 少挡一种写法）。
       🆕 第六十二批：两条保存路径的函数名也进词表 —— 现在屏上根本没有「保存全部更改」
       这个文案了，只靠文案匹配**挡不住**"有人在列表里补一颗 `@click="saveOne()"`"。 */
    .filter(n => /添加外部服务|保存更改|保存全部更改|保存外部工具配置/.test(textOf(n))
      || /addServer|save\(\)|saveOne\(|savePlatform\(/.test(allProps(n)))
  assert(strayActs.length === 0,
    `⑨ 🔴 列表里那几格 \`.ext-actions\` 只剩下**导出 / 导入**这类动作（实得 ${strayActs.length} 处混进了主操作）`
    + ' —— 主操作搬走之后在原地留一颗，就是本屏第三次长出"第二个保存口"')

  /* ── (f) dirty：只看**可持久化字段**，且基线只在 `load()` 里打一次 ────────────── */
  const sig = fnSrc('docSig')
  const leaks = ['probeMsg', 'probeOk', 'probeAt', 'probeStale', 'flash',
                 'credentials_set', 'paramHints', 'toolReasons'].filter(w => sig.includes(w))
  assert(!!sig && leaks.length === 0,
    '⑨ 🔴 `docSig()` 只挑**会进 `save()` 载荷的那些字段**（实测混进了会话字段：'
    + `${leaks.join('、') || '无'}）—— 检测一次、或十秒后 \`flash\` 自己翻回 false，`
    + '都会让签名变化 ⇒ 保存按钮凭空冒出来，而用户**什么都没改**')
  const assigns = code.match(/_baseline\.value\s*=/g) || []
  const loadFn = fnSrc('load')
  assert(assigns.length === 1 && /_baseline\.value\s*=\s*docSig\(\)/.test(loadFn),
    `⑨ 🔴 基线**只在 \`load()\` 里打一次**（实测赋值 ${assigns.length} 处）—— `
    + '在别处也打（例如 `save()` 之前"顺手对齐一下"）会让基线追着草稿跑 ⇒ '
    + '改动**永远不算改动**、保存按钮再也不出现，而这个坏形状**全屏无报错**')
  /* 🆕🔴 第六十二批：**每张卡各自一条基线**（`_baseCards` / `_platBase`），同一条纪律 ——
     除了 `_reloadOne()`（"只重读刚保存的那一张"，那是它们存在的理由）之外，
     只能在 `load()` 里打。
     ⚠️ 少打一条的症状**不是**"按钮不亮"，而是**保存成功之后按钮还亮着**（看起来像没存进去）；
     多打一条（例如 `saveOne()` 里顺手 `_baseCards.value = {}` 整份重置）的症状是
     **别的卡上还没保存的改动被洗掉**，而屏幕上没有任何提示 —— 两种都零报错。 */
  const reloadFn = fnSrc('_reloadOne') || ''
  const baseCardAssigns = (code.match(/_baseCards\.value\s*=/g) || []).length
  const platBaseAssigns = (code.match(/_platBase\.value\s*=/g) || []).length
  assert(/_baseCards\.value\s*=/.test(loadFn) && /_platBase\.value\s*=/.test(loadFn)
    && baseCardAssigns === 2 && platBaseAssigns === 2
    && /_platBase\.value\s*=/.test(reloadFn),
    `⑨ 🔴 每张卡的基线与平台基线**和整屏基线一起在 \`load()\` 里打**（实测 `
    + `\`_baseCards.value =\` ${baseCardAssigns} 处 / \`_platBase.value =\` ${platBaseAssigns} 处，`
    + '预期各 2 = `load()` 一处 + `_reloadOne()` 一处）—— '
    + '⛔ 别只更新整屏那条而漏了卡的：那样"保存成功、那张卡上的按钮还亮着"，'
    + '用户看到的是"没存进去"')
  const dirtyInit = constInit('dirty')
  assert(!!dirtyInit && /_baseline\.value\s*!==\s*''/.test(dirtyInit),
    '⑨ 🔴 `dirty` 带**空基线守卫**（`_baseline.value !== \'\'`）—— 少了它，'
    + '首屏还没读到配置时签名与空串不等 ⇒ 加载中就闪一颗「保存更改」出来，'
    + '而那一下点下去写的是**空配置**')

  /* ── (g) `addServer` 按**原始下标**认人（排序之后"末尾那张"已经不是它了）───────── */
  const addFn = fnSrc('addServer')
  assert(!!addFn && /data-si=/.test(addFn) && !/querySelectorAll/.test(addFn),
    '⑨ 🔴 `addServer` 靠 `data-si`（**它在 `cfg.servers` 里的下标**）找刚建的那张卡，'
    + '⛔ 不是 `querySelectorAll` 取末尾那张 —— 取末尾要靠"新卡一定渲染在最后"这个假设，'
    + '而上一批它就**不成立**（自动排序把那张空卡摆进了「未检测」档的**中间**），'
    + '那时会去展开**别人的卡**，而这一屏看不出异常'
    + '（唯一症状：「点了添加，展开的是上面那张」）')
  assert(!!addFn && /nextTick/.test(addFn) && /\.open\s*=\s*true/.test(addFn),
    '⑨ 🔴 新卡**自动展开**（`nextTick` 之后 `el.open = true`）—— '
    + '⛔ 别把这件事写成模板上的 `:open`：那是**响应式**的，'
    + '用户往 ID 框打第一个字，卡片当场弹回关闭（M60 钉着这条）')
}

// ══ ⑩ 凭据行「删除即写库」+ 图标按钮填色（2026-10-01，第五十二批）════════════════
/* 用户原话：「我为啥删除只是里面加一点删除线，而不是直接删掉呢；另外有些按键最好要填充
   蓝色的，不然根本看不出来有对应按钮」。
   🔴 这一批最贵的**不是**模板编辑，是那两条**看不见的**约束：
     · 「直接删掉」在协议上做不到"把行摘掉就完事" —— 本屏只有一条写路径（整份 PUT），
       而后端是「**键缺席 ⇒ 保留原值**，只有显式 `null` 才删」⇒ 摘掉一行 = 保留。
       所以判据必须同时钉住**发了 `null`**（`row.del = true`）与**那一发真的被调用**。
     · 「成功才把它从画面上拿掉」是本屏既有纪律（`delServer`），它的反面
       （先摘掉、再等请求回来）在这里**全屏无报错** —— 只有刷新才看得出来。
   ⚠️ 下面每条都配了变异；锚点全落在**具体那一行**上，⛔ 不是"这两个字在不在文件里"。 */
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
  const clickSrc = (n) => {
    const p = (n.props || []).find(x => x.type === 7 && x.name === 'on' && x.arg && x.arg.content === 'click')
    return p && p.loc ? p.loc.source : ''
  }
  /* 🆕 第五十三批：`:class` 那个 bind 的源码（判"这颗键有没有绑武装态"）。
     ⚠️ 与 `dirSource(n,'bind')` 同款的坑：一个元素上可能有好几个 bind，这里**只取
     `arg.content === 'class'` 那一个**，不是"第一个 bind"（模板里 `:disabled` / `:title`
     常常排在 `:class` 前面）。 */
  const bindSrc = (n) => {
    const p = (n.props || []).find(x => x.type === 7 && x.name === 'bind' && x.arg && x.arg.content === 'class')
    return p && p.loc ? p.loc.source : ''
  }
  const btns = []
  walk(ast, n => { if (n.type === ELEM && n.tag === 'button') btns.push(n) })

  /* (a) 🔴 行尾那颗按钮**点一下就删**：它调 `delCred(s, hi, si)`，⛔ 不再是
     `@click="h.del = !h.del"` —— 那个写法只置一个标记，用户看到的就是"划了一道线，
     什么都没发生"（正是这次报障）。 */
  const credBtns = btns.filter(n => /delCred\(/.test(clickSrc(n)))
  assert(credBtns.length === 1,
    `⑩ 🔴 凭据行尾那颗按钮点下去走 \`delCred(s, hi, si)\`（实得 ${credBtns.length} 处）—— `
    + '它过去是 `@click="h.del = !h.del"`：只置一个待删标记，屏上只多一道删除线')
  assert(!/h\.del\s*=\s*!h\.del/.test(tpl),
    '⑩ 🔴 模板里**没有** `h.del = !h.del` 这个开关写法了 —— 留着它 = 那一行重新变回'
    + '"点一下只划一道线"')

  /* (b) 🔴🔴 `delCred` 的**三个顺序**，缺一条就是另一种静默坏形状：
       · `row.del = true` 必须在 `await save(` **之前** —— 反过来写的话，这一发 PUT
         发出去时载荷里那一行还是"正常值"⇒ **后端按"设置"处理、什么都没删**，
         而屏上一切正常；
       · `save` 必须拿到 `null` 之外的**成功标志**（`const ok = await save(`）——
         不接返回值就永远回滚不了；
       · 失败必须 `row.del = false` 把行**放回屏上** —— 少了它，写失败后屏幕说"删了"、
         库里还在，而那正是用户为「移除」报过的现象。 */
  const delFn = fnSrc('delCred')
  assert(!!delFn && /if \(saving\.value\) return/.test(delFn),
    '⑩ 🔴 `delCred` 有 `saving` 守卫（整份写入进行中不收第二次结构性改动）—— '
    + '少了它，两次点击会并发两发整份 PUT，后到的那发覆盖先到的')
  const iMark = delFn.indexOf('row.del = true')
  const iSave = delFn.indexOf('await save(')
  assert(!!delFn && iMark !== -1 && iSave !== -1 && iMark < iSave,
    `⑩ 🔴🔴 \`row.del = true\` 落在 \`await save(\` **之前**（实得 标记@${iMark} · 请求@${iSave}）—— `
    + '反过来写的话，这一发 PUT 里那一行还是"正常值"，后端按"设置"处理 ⇒ '
    + '**什么都没删掉**，而屏上看起来一切正常')
  /* 🔴 用 `indexOf('await save(')` 与回滚句的**先后**判，⛔ 不是判"这两句在不在"：
     两句都在、顺序反了，就是"先回滚再发请求"，`del` 会被自己的回滚清掉 ⇒ 同样是没删。 */
  assert(!!delFn && /const ok = await save\(/.test(delFn)
    && /if \(!ok\) row\.del = false/.test(delFn)
    && delFn.indexOf('const ok = await save(') < delFn.indexOf('if (!ok) row.del = false'),
    '⑩ 🔴 失败**把行放回屏上**（`const ok = await save(…)` 之后 `if (!ok) row.del = false`）'
    + ' —— 少了它，写失败时屏幕说"删了"、库里还在（画面与库里必须永远一致）')

  /* (c) 🔴 空 key 的行**不发请求**（它本来就定位不到）—— 白写一发整份配置会把这屏上
       别的草稿改动一起落库。⚠️ 这条 `return` 必须在 `row.del = true` **之前**。 */
  const iSplice = delFn.indexOf('rows.splice(hi, 1)')
  assert(!!delFn && iSplice !== -1 && iSplice < iMark,
    '⑩ 🔴 key 空的行**只从草稿里拿掉**（`rows.splice(hi, 1)`）且这一支在 `row.del = true` '
    + '**之前**返回 —— 它没有任何可删的东西，却会白写一发整份配置（连带把这屏上其它'
    + '还没保存的草稿改动一起落库）')

  /* (d) 🔴🔄 第五十五批：它是**空心危险色**（`.danger`）—— 这一档自己**没有静止色**，
       平时与普通按钮一样是灰空心、**悬停才变红**（第五十六批把静止色整条删了），
       与「调度」那几颗 `.tk-btn.danger` 以及本屏另三颗删除键同款。
       ⛔ `danger-solid`（常驻红实心）已退役：本屏红实心只留给**已武装**（`.arm-on`）——
       常驻实心时"首击"那一下只有字变了，看不出武装了。 */
  const credCls = credBtns.length === 1 ? staticClass(credBtns[0]) : ''
  assert(credBtns.length === 1 && hasClass(credBtns[0], 'danger')
    && !hasClass(credBtns[0], 'danger-solid'),
    '⑩ 🔴 凭据行尾那颗**带危险色**（`ext-btn danger` —— ⛔ 它自己**没有静止色**：'
    + '平时与普通按钮一样是灰空心，**悬停才变红**），且⛔ 不是 `danger-solid` —— '
    + '用户：「删除按键的 hover 颜色至少是红色吧，调度里面所有的删除按钮都是」'
    + '＋（第五十六批）「删除按钮**初始状态不要有颜色**，hover 时再显示红色」；'
    + '而红实心在本屏**只留给已武装**'
    + `（实得：${JSON.stringify(credCls)}）`)

  /* (e) 🔴 能力包行的「编辑」与「删除」**都不填色**（🔄 第五十四批，范围订正）。
       ⛔ 别按"图标按钮就该填色"去读第五十二批那句话：「根本看不出来有对应按钮」说的是
       **凭据行尾**那颗（孤零零坐在一排输入框右边，它**仍然**填红 —— 见上面 (d) 那条）。
       这两颗两旁就是徽标 / 开关 / 文字，本来就在。
       🔴 更要紧的是：**红实心在本屏只有一个意思 —— 已武装**（`.arm-on`）。删除那颗平时
       是空心垃圾桶、首击才变红实心；常驻填色把这个唯一的状态变化盖掉。 */
  const editBtns = btns.filter(n => /editSkill\(/.test(clickSrc(n)))
  const delSkillBtns = btns.filter(n => /delSkill\(/.test(clickSrc(n)))
  assert(editBtns.length === 1 && !hasClass(editBtns[0], 'primary')
    && !hasClass(editBtns[0], 'danger-solid') && !hasClass(editBtns[0], 'danger'),
    '⑩ 🔴 能力包行的「编辑」（图标按钮）**不填色、也不是危险色**（`ext-btn`）—— '
    + '它不是危险动作；这一屏的红/蓝实心只留给**武装态**与删除键的悬停'
    + `（实得：${JSON.stringify(editBtns.length === 1 ? staticClass(editBtns[0]) : '(没找到)')}）`)
  assert(delSkillBtns.length === 1 && !hasClass(delSkillBtns[0], 'primary')
    && !hasClass(delSkillBtns[0], 'danger-solid') && hasClass(delSkillBtns[0], 'danger'),
    '⑩ 🔴 能力包行的删除**不填色、但要带危险色**（`ext-btn danger` + `:class` 上的 `arm-on`）'
    + ' —— 它平时与旁边那颗「编辑」**长得一模一样**（灰空心），**悬停才填浅红底**、'
    + '首击才变红实心（第五十六批：「删除按钮**初始状态不要有颜色**，hover 时再显示红色」）；'
    + '⛔ 丢了 `danger` 之后它悬停会跟普通按钮一样变**主色蓝**'
    + '（一颗删除键悬停泛蓝是本屏最不该有的样子）'
    + `（实得：${JSON.stringify(delSkillBtns.length === 1 ? staticClass(delSkillBtns[0]) : '(没找到)')}）`)

  /* (f) 🔴 这一屏**带文字**的次按钮**维持空心**（负断言）。少了它，"顺手统一一下"
       就会把它们一起填掉 —— 全填之后标题行那两颗**主操作**不再突出，而
       屏上看起来只是"按钮都变得显眼了"。
       🔄 第五十八批（**翻案**）：「添加外部服务」按用户要求**填了蓝** ⇒ 它**退出这一组**
       词表。⚠️ 但⛔ 不能只是把它从正则里划掉 —— 那样这颗按钮就落进"谁都不管"的空档，
       下一个把 `primary` 删掉的人拿到的是全绿构建 ⇒ 紧跟着补一条**正向**断言（见下）。 */
  const ownText = (n) => (n.children || []).filter(c => c.type === TEXT)
    .map(c => c.content || '').join('').trim()
  const ghostMust = btns.filter(n =>
    /查看完整安全说明|导出选中|导入 JSON|批量建包|新建能力包|添加工具|装配完整规则|^\+/.test(ownText(n)))
  assert(ghostMust.length >= 6,
    `⑩ 提取器取到了这一屏那几颗**带文字的次按钮**（实得 ${ghostMust.length} 处，至少 6 处）`
    + '—— 取不到的话下面那条负断言**恒绿**（见本文件第 24 条陷阱）')
  assert(ghostMust.every(n => !hasClass(n, 'primary') && !hasClass(n, 'danger-solid')),
    '⑩ 🔴 这几颗带文字的次按钮**维持空心**：'
    + `${JSON.stringify(ghostMust.filter(n => hasClass(n, 'primary') || hasClass(n, 'danger-solid')).map(ownText))}`
    + ' —— 实心档在这一屏只留给**主操作**（标题行的「添加外部服务」）与**武装态**：'
    + '全填了它们就不再突出，而屏上看起来只是"按钮都变得显眼了"')

  /* 🆕 第五十八批（2026-10-01）。用户原话（一）：「把调度里面外部工具tab页面，右上角的
     添加外部服务按钮添加蓝色，内部svg、文字用白色」；原话（二）：「如果点击了添加外部服务，
     能不能**先去掉填充色**，因为我想**突出保存全部更改**这个按钮」。
     🔄 🔴🆕 第六十二批（2026-10-10）**翻案**：第五十八批让这颗**让位**给那颗全局保存
     （`primary` 当且仅当保存不在场，两处条件逐字取反）。现在那颗全局保存**不存在了**
     （每张卡各一颗，见 ⑨）⇒ "让位"的前提消失。
     🔴 保留旧条件就是个**真缺陷**：改任何一格 `dirty` 都会让这颗变灰，
     **而没有任何一颗变蓝** —— 屏上读起来就是"按钮死掉了"。
     ⇒ 现在的判据反转成：它**无条件**是 `primary`（`class` 里逐字有 `primary`、
     且**没有** `:class` 绑定去反悔）。
     ⚠️ 这条不是"放宽"：它挡的是同一个坏形状的另一半 —— 有人再给它挂一个
     `:class="{ primary: … }"`（无论条件写成什么），屏上就会多出一次没有对象的"让位"。
     ⚠️ 这个作用域里 `btns` 是**数组**（⛔ 不是 ⑨ 那个 `btns()` 函数）、也没有
     `allProps` —— 认人靠 `ownText`，读属性只能自己写。 */
  const props58 = (n) => (n && n.props ? n.props : []).map(x => (x.loc && x.loc.source) || '').join(' ')
  const pick58 = (n, re) => (re.exec(props58(n)) || [])[1] || null
  const nz58 = (s) => (s || '').replace(/\s+/g, '')
  const addServerBtn = btns.filter(n => ownText(n) === '添加外部服务')
  const addFill = addServerBtn.length === 1 ? pick58(addServerBtn[0], /:class\s*=\s*"([^"]*)"/) : null
  assert(addServerBtn.length === 1
    && /class\s*=\s*"[^"]*\bprimary\b[^"]*"/.test(props58(addServerBtn[0]))
    && addFill === null,
    '⑩ 🔵 「添加外部服务」**无条件**是实心档（`class` 里逐字有 `primary`，'
    + `且**没有** \`:class\` 绑定去反悔；实得绑定：\`${addFill || '（没有 :class 绑定）'}\`）—— `
    + '第五十八批让它"让位给保存那颗"（用户：「我想突出保存全部更改这个按钮」），'
    + '而第六十二批那个对象**已经不在标题行了** ⇒ 再留着条件就是'
    + '"改一格就变灰、却没有任何一颗变蓝"，屏上看起来像按钮坏了')

  /* (g) CSS 四半（⛔ 少了任何一半，"改回来了"都只有真机才看得见）：
       · 🆕 第五十六批：`.ext-btn.danger:hover:not(:disabled)` **悬停才填红底**
         （它的静止态在 (i)-7d 那条**反向**断言里）；
       · `.ext-hrow.del` 里**没有** `text-decoration`（划线那档已撤）；
       · `.ext-btn.danger-solid` 的底是 `--c-danger-text`（**不是** `--c-danger`：
         实心底上写着「删除中…」那几个字，`#ef4444` 配白字只有 3.76:1 ⇒ 不达 AA）；
       · 🆕 第六十批：`.ext-btn.primary` **没有过渡**（见下）。 */
  let css = ''
  try { css = fs.readFileSync(path.join(REPO, 'src/octoever/static/css/agent.css'), 'utf8') } catch (e) { css = '' }
  const ruleBody = (sel) => {
    const re = new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\{([^}]*)\\}')
    const m = re.exec(css)
    return m ? m[1] : null
  }
  const delRow = ruleBody('.ext-hrow.del')
  assert(css !== '' && delRow !== null && !/text-decoration/.test(delRow),
    '⑩ 🔴 `.ext-hrow.del` 里**没有** `text-decoration`（实得 '
    + `${JSON.stringify(delRow)}）—— 删除线读起来是"这行字被划掉了"，`
    + '而这一刻它**还在库里**（真正消失要等那一发 PUT 回来）')
  const solid = ruleBody('.ext-btn.danger-solid')
  assert(solid !== null && /background:var\(--c-danger-text\)/.test(solid),
    '⑩ 🔴 `.ext-btn.danger-solid` 的底是 `--c-danger-text`（实得 '
    + `${JSON.stringify(solid)}）—— 用 \`--c-danger\` 的话，`
    + '实心底上那几个字（「删除中…」）只有 3.76:1，浅色主题不达 AA')
  assert(css.includes('.ext-btn.danger-solid:hover:not(:disabled)'),
    '⑩ 🔴 `.ext-btn.danger-solid` 有自己的 `:hover:not(:disabled)` —— 少了它，'
    + '`.ext-btn:hover:not(:disabled)`（特性度更高）会把字色改成主色 ⇒ 悬停红底蓝字')
  /* 🆕🔄 第五十六批（用户：「删除按钮**初始状态不要有颜色**，hover 时再显示红色」）：
     静止态那条由 (i)-7d 的**反向**断言管（它要求那条规则**不存在**），这里只管**
     悬停长什么样** —— 两条合起来才是用户那句话的全文（"没有颜色" + "hover 才红"）。 */
  const dangerHover = ruleBody('.ext-btn.danger:hover:not(:disabled)')
  assert(dangerHover !== null && /background:var\(--c-danger-light\)/.test(dangerHover)
    && /border-color:var\(--c-danger\)/.test(dangerHover)
    && /color:var\(--c-danger-text\)/.test(dangerHover),
    '⑩ 🔴 `.ext-btn.danger:hover:not(:disabled)` **悬停才填红底**（实得 '
    + `${JSON.stringify(dangerHover)}）—— 与「调度」那颗 \`.tk-btn.danger\` **逐字同款**：`
    + '`--c-danger-light` 底 + `--c-danger` 边 + `--c-danger-text` 字（第五十五批用户点名的'
    + '先例就是「调度里面所有的删除按钮都是」）；⛔ 字色不能退回 `--c-danger` —— '
    + '`#ef4444` 压在浅红底上只有 3.44:1，**不达 AA**')

  /* 🆕 第六十批（2026-10-01）。用户原话：「刚才那个颜色切换，为啥**一闪而过**，不能是
     **按键实时触发**吗，这种动作人眼都能看出请求，你不觉得有问题吗」（点名的是标题行
     那对「添加外部服务」/「保存全部更改」）。
     🔴 判据 = **主色实心那一档的状态变化不许有过渡**。`.ext-btn` 那条
     `transition:all .15s` 把 `background` 也算进去了 ⇒ 加减 `primary` 那一刻底色不是
     "切换"，而是在 150ms 里**渐变**过去（字色 / 边色一起稀释成中间色）⇒ 观感上就是
     "按下去之后它还在动，像在等一个请求"，而这一颗**根本不发请求**
     （`addServer()` 里 0 处 `api(`）。
     ⚠️ 判的⛔ 不是"规则里有没有 `transition` 四个字"，而是**它会不会动画 `background`**：
     写回 `transition:all .15s`、或只摘 `color`/`border-color` 却留着背景的，都该红。
     🔴 这也是本屏**唯一**一处把"观感"直接钉在 CSS 上的判据 —— 三家里只有它看得见
     过渡（结构断言看不见，build 看不见，SSR 冒烟也看不见）。 */
  const primRule = ruleBody('.ext-btn.primary')
  const primTr = primRule === null ? null : (/transition\s*:([^;}]*)/.exec(primRule) || [])[1]
  assert(primTr !== null && primTr !== undefined && nz58(primTr) === 'none',
    '⑩ 🔴 主色实心那一档**没有过渡**（`.ext-btn.primary{transition:none}`，实得 '
    + `${JSON.stringify(primRule === null ? null : (primTr || '(没写 transition ⇒ 继承 .ext-btn 的 all .15s)'))}）`
    + ' —— 少了它，加减 `primary` 那一刻底色会在 150ms 里**渐变**而不是切换，'
    + '读起来就是"按下去还在动、像在等一个请求"（用户第六十批：「为啥一闪而过，'
    + '不能是按键实时触发吗」）。⛔ 别只摘 `background` 那条：底色瞬切而字色渐变，'
    + '中间几帧是"蓝底灰字"，比现在更难懂')

  /* 🆕🔄🔴 第六十二批（2026-10-10）：**第六十一批的 `.ext-save-bar` 整条撤掉了** ——
     用户否决了它：「不对吧，我们服务清单的卡片是在 ext-card 里面，但是你的保存按钮一直是
     在 ext-body，你这样不是只有一个全局的按钮了吗？和我说的需求完全不一样」。
     那条粘性条仍然是**屏幕级的一颗**，而他要的是每张卡各自一颗。
     ⇒ 这里换成**负断言**（"它不许回来"），与 ⑨ 那两条**正断言**（在卡里 / 各打自己的端点）
     成对：正的那两条证明"现在的形状对"，这一条证明"被否掉的形状不会被悄悄搬回来"。
     ⚠️ 为什么必须留一条负断言：`sticky` 那半屏蔽掉了之后，把按钮搬回 `h2` 或再长一条
     `save-bar` 在**屏幕上完全正常**（一颗按钮而已），而需求正是被这一颗否掉的 ——
     只有断言能挡（结构检查看得见类名，build 与 SSR 冒烟都看不见）。
     ⛔ 别改成"检查它有没有 `position:sticky`"：那条断言的前提（这个类存在）已经不成立，
     对着一个不存在的类写肯定式判据 = **恒红**（本仓第 24 类假绿的反面）。 */
  let svcTpl = ''
  try {
    svcTpl = stripHtmlComments(
      fs.readFileSync(path.join(ROOT, 'src/views/ExtView.vue'), 'utf8'))
  } catch (e) { svcTpl = '' }
  assert(ruleBody('.ext-save-bar') === null && !/ext-save-bar/.test(svcTpl),
    '⑩ 🔴🔴 `.ext-save-bar`（第六十一批那条粘性保存条）**不许回来**（实测 agent.css 里 '
    + `${ruleBody('.ext-save-bar') === null ? '没有' : '**有**'}这条规则、ExtView.vue 模板里 `
    + `${/ext-save-bar/.test(svcTpl) ? '**还引用着**' : '没有引用'}）—— `
    + '它是被用户当场否掉的那一版（「你这样就只有一个全局的按钮了」）：'
    + '保存按钮属于**每一张卡**，⛔ 不是任何一个屏幕级/粘性的容器')


  /* ══ (h) 🔴🔴 翻案（第五十三批）：**所有的删除按钮都需要武装** ═══════════════════
     用户原话：「不能单击删除啊，**所有的删除按钮都需要武装**，也就是二次点击才能删」。
     起因=第五十二批那颗凭据删除键做成了**单击即删**（本屏唯一一颗不武装的）。 */
  /* (h1) 首击只武装：`press()` 必须**在 `row.del = true` 之前**返回。
     ⛔ 挪到后面（或删掉）就成了"点一次就发请求、只是晚一点亮红" —— 等于没武装，
     而屏上**还是会长出**那个「确认删除」的红按钮（看着像武装了）。 */
  const iPress = delFn.indexOf('press(credKey(si, hi))')
  assert(!!delFn && iPress !== -1 && /if \(!press\(credKey\(si, hi\)\)\) return/.test(delFn)
    && (iMark === -1 || iPress < iMark),
    `⑩ 🔴🔴 \`delCred\` **首击只武装**（\`if (!press(credKey(si, hi))) return\`，实得 press@${iPress}`
    + ` · 标记@${iMark}）—— 少了它 / 挪到 \`row.del = true\` 之后，就是"点一次就发请求"，`
    + '而屏上照样会长出那颗红按钮（看着像武装了）')
  /* (h2) 🔴 武装键必须带**服务下标**：只按行下标 `hi` 拼的话，A 卡第 0 行武装着、
     去点 B 卡第 0 行 ⇒ `press()` 见键相同 ⇒ **当场就删**（"单击即删"换个地方回来，
     而这一屏上两张卡同时开着是常态）。 */
  assert(!!fnSrc('credKey') && /'cred:' \+ si \+ ':' \+ hi/.test(fnSrc('credKey')),
    '⑩ 🔴 武装键 `credKey(si, hi)` 里**带着服务下标**'
    + `（实得 ${JSON.stringify(fnSrc('credKey').replace(/\s+/g, ' ').slice(0, 80))}）—— `
    + '只按 `hi` 拼 ⇒ 跨卡撞键 ⇒ 另一张卡第 0 行的第一击就被当成第二击，当场删掉')
  /* (h3) 那颗按钮真的**接着**这个键：`:class` 绑了 `arm-on`、武装态的字是「确认删除」。
     ⚠️ 判据是"绑在了 `credKey` 上"而不只是"文件里出现了 `arm-on`" —— 否则把武装态
     挪到隔壁那颗按钮上也算过。 */
  const credClsSrc = credBtns.length === 1 ? bindSrc(credBtns[0]) : ''
  assert(credBtns.length === 1 && /arm-on/.test(credClsSrc) && /credKey\(si, hi\)/.test(credClsSrc),
    '⑩ 🔴 凭据行尾那颗按钮的 `:class` 绑到了**它自己的**武装键上（`armed === credKey(si, hi)` '
    + `⇒ \`arm-on\`）（实得 ${JSON.stringify(credClsSrc)}）`)
  const credBtnTxts = []
  if (credBtns.length === 1) walk(credBtns[0], n => { if (n.type === TEXT) credBtnTxts.push((n.content || '').trim()) })
  assert(credBtnTxts.includes('确认删除'),
    '⑩ 🔴 首击之后那颗按钮上写的是「**确认删除**」（与卡上「移除」、能力包那颗同一句话）'
    + ` —— 用户得知道"这一下是确认，不是重试"（实得 ${JSON.stringify(credBtnTxts)}）`)

  /* (h4) 🔴🔴 这一条才是用户那句话的正面判据：**本屏每一颗删除键都武装**。
     ⛔ 不是"凭据那颗武装了"就够 —— 下一个加删除键的人（或"顺手把某颗还原成单击"的人）
     必须在这里被拦下。⚠️ 判据按 `@click` **提名**那一组按钮，⛔ 不是"数 `arm-on` 的个数"
     （后者只会告诉你"有 4 个武装态"，说不出"还有一颗没武装"）。 */
  /* 🆕 第五十九批：工具行的删除键（`delTool`）也进这张名单。⚠️ 这一步**不是**
     "顺手加个词" —— 上面那条 `unarmed` 负断言（以及下面 (h6) 的危险色那条）都**只扫
     这里提名到的那一组**。漏了 `delTool(` 的后果不是"红"，是**静默放行**：新那颗键
     不管有没有武装、有没有带 `danger`，两条扫描都够不着它（见本文件第 24 条陷阱
     ——取不到就是**恒绿**）。⇒ 下面 `>= 5` 那句数字必须跟着改，否则 4→5 之间
     加一整颗不武装的删除键也照样全绿。 */
  const delBtns = btns.filter(n => /delCred\(|delServer\(|delSkill\(|delPicked\b|delTool\(/.test(clickSrc(n)))
  assert(delBtns.length >= 5,
    `⑩ 提取器取到了这一屏**所有**删除键（实得 ${delBtns.length} 处，至少 5 处：`
    + '删除选中 / 卡上「移除」/ 凭据行 / 能力包行 / 工具行）—— 取不到的话下面那条负断言**恒绿**'
    + '（见本文件第 24 条陷阱）')
  const unarmed = delBtns.filter(n => !/arm-on/.test(bindSrc(n)))
  assert(unarmed.length === 0,
    '⑩ 🔴🔴 本屏**每一颗删除键都要武装**（首击只点亮、二击才动手）—— 没武装的：'
    + `${JSON.stringify(unarmed.map(n => clickSrc(n).trim()))}`)

  /* (h6) 🔴 第五十五批：**每一颗删除键都带危险色**（`danger` 那档）。
     🔄 第五十六批：这一档的**静止色已撤**（用户：「删除按钮**初始状态不要有颜色**，
     hover 时再显示红色」）⇒ 判据不变（还是"带不带这个类"），但屏上的意思变了：
     平时它**与旁边那颗普通按钮一模一样**，红只出现在**悬停**与**已武装**两处。
     ⛔ 别以为"武装态反正会变红"就够 —— 少了 `danger`，悬停时它走的是
     `.ext-btn:hover:not(:disabled)` 那条**主色蓝**：一颗删除键悬停泛蓝，
     与旁边那颗普通按钮长得一模一样（用户：「删除按键的 hover 颜色至少是红色吧，
     **调度里面所有的删除按钮都是**」——即 `.tk-btn.danger` 那一档）。 */
  const colorless = delBtns.filter(n => !hasClass(n, 'danger') && !hasClass(n, 'danger-solid'))
  assert(delBtns.length >= 4 && colorless.length === 0,
    '⑩ 🔴 本屏**每一颗删除键都要带危险色**（`danger`：平时与普通按钮一样灰空心、'
    + '**悬停才填浅红底**）—— 用户：「删除按键的 hover 颜色至少是红色吧，'
    + '调度里面所有的删除按钮都是」；⛔ 没带色的那颗悬停会跟普通按钮一样变**主色蓝**：'
    + `${JSON.stringify(colorless.map(n => clickSrc(n).trim()))}`)

  /* (h5) 标签与行为**说的是同一件事**（第五十二批那句写的是"即刻删除"，现在是两击）。 */
  assert(!/即刻删除/.test(tpl) && /两击删除/.test(tpl),
    '⑩ 🔴 凭据那一行标签写的是「**两击删除**」而不是「即刻删除」—— '
    + '陈述与行为必须一致（第五十二批的措辞是单击那一版的，翻案后忘了改就是"文案骗人"）')

  /* ══ (i) 🆕 第五十九批：**工具行的删除键** ═════════════════════════════════════
     用户报障：「我看添加请求头一切都很正常，添加相当于新增一行，可以正常删除。
     但是为啥工具清单，我点击手工添加，新增行为啥没有删除按钮」。
     🔴 如实记账：这不是"坏了"，是**从来没做过** —— `cae25849`（v0.115.0）加
     「+ 手工添加工具」时没配"删"，全文件 `s.tools` **零处 `splice`**。当时唯一一条
     暗路是「把工具名清空再保存」（`toolsOf()` 丢弃空名行 ⇒ 整份 `tools` 映射少一项），
     而屏幕上**没有任何一处**说过这件事。
     🔴 这一组最贵的一条是 (i6)：它与凭据那行**长得一样、生效时机必须不一样**。 */
  const toolDelBtns = btns.filter(n => /delTool\(/.test(clickSrc(n)))
  const delToolFn = fnSrc('delTool')
  const toolDelHintFn = fnSrc('toolDelHint')
  const iPressT = delToolFn.indexOf('press(toolKey(si, ti))')
  const iSpliceT = delToolFn.indexOf('s.tools.splice(ti, 1)')
  assert(toolDelBtns.length === 1,
    `⑩ 🔴🔴 工具行尾那颗按钮点下去走 \`delTool(s, ti, si)\`（实得 ${toolDelBtns.length} 处）—— `
    + '它是这一行**唯一**的删除入口；起因是用户报「我点击手工添加，新增行为啥没有删除按钮」')
  assert(!!delToolFn && /if \(saving\.value\) return/.test(delToolFn),
    '⑩ 🔴 `delTool` 有 `saving` 守卫（与 `delCred` 同一句）—— 少了它，整份写入进行中'
    + '再点一下就是两发并发整份 PUT，后到的那发覆盖先到的')
  assert(!!delToolFn && /if \(!press\(toolKey\(si, ti\)\)\) return/.test(delToolFn)
    && iPressT !== -1 && iSpliceT !== -1 && iPressT < iSpliceT,
    `⑩ 🔴🔴 \`delTool\` **首击只武装**（\`if (!press(toolKey(si, ti))) return\`，`
    + `实得 press@${iPressT} · 摘行@${iSpliceT}）—— 它是本屏第 5 颗删除键，`
    + '用户第五十三批的定论是「**所有的删除按钮**都需要武装」；'
    + '⚠️ 只写 `press(...)` 不判返回值同样是"单击即删"，而屏上照样会亮起那颗红键（看着像武装了）')
  assert(!!fnSrc('toolKey') && /'tool:' \+ si \+ ':' \+ ti/.test(fnSrc('toolKey')),
    '⑩ 🔴 武装键 `toolKey(si, ti)` 里**带着服务下标**'
    + `（实得 ${JSON.stringify(fnSrc('toolKey').replace(/\s+/g, ' ').slice(0, 80))}）—— `
    + '只按 `ti` 拼 ⇒ A 卡第 2 行武装着、去点 B 卡第 2 行，`press()` 见键相同 ⇒ 当场就删')
  const toolDelCls = toolDelBtns.length === 1 ? bindSrc(toolDelBtns[0]) : ''
  const toolDelTxts = []
  if (toolDelBtns.length === 1) walk(toolDelBtns[0], n => { if (n.type === TEXT) toolDelTxts.push((n.content || '').trim()) })
  assert(toolDelBtns.length === 1 && /arm-on/.test(toolDelCls) && /toolKey\(si, ti\)/.test(toolDelCls),
    '⑩ 🔴 工具行那颗删除键的 `:class` 绑到了**它自己的**武装键上'
    + `（\`armed === toolKey(si, ti)\` ⇒ \`arm-on\`）（实得 ${JSON.stringify(toolDelCls)}）`)
  assert(toolDelTxts.includes('确认删除'),
    '⑩ 🔴 首击之后它写的是「**确认删除**」（与另外四颗同一句话）—— '
    + `用户得知道"这一下是确认，不是重试"（实得 ${JSON.stringify(toolDelTxts)}）`)
  /* (i6) 🔴🔴 本批的命门：**本地草稿，不发写请求**。判据必须**两个方向都钉** ——
     ⛔ 只看"函数里有没有 `splice`"会被"既 splice 又顺手发一发 PUT"骗过去，
     而那正是把凭据行那颗的语义**错搬**过来的形状（两行长得一样，语义不一样）。 */
  assert(!!delToolFn && iSpliceT !== -1 && !/app\.api\(|\bsave\(/.test(delToolFn),
    '⑩ 🔴🔴 `delTool` 是**本地草稿改动**（`s.tools.splice(ti, 1)`，体内**没有**任何'
    + ' `app.api(` / `save(`）—— 它与同行的启用勾选 / 口径下拉 / `url_fields` **同一个时机**：'
    + '随这张卡右上角那颗「保存」生效（🆕 第六十二批之前是"随标题行那颗保存全部更改"）。⛔ 别照抄 `delCred` 的"即改即存" —— 凭据的"空值"意思是'
    + '**保留原值**（掩码合并）所以它非发一个 `null` 不可，而工具没有这层保留'
    + '（名字没了这个工具就没了）；一行里两种生效时机才是最坏的那种"看不出哪一下生效了"')
  /* (i7) 文案如实：**「检测」列出来的行删不干净**。`probe()` 对"对方提供了、清单里
     没有"的工具一律 push 回来 ⇒ 删完保存、下次一检测它又回来了。不说的话用户只能
     把它读成"删不掉的 bug"；而真正想让它不被装配的动作是**取消左边的启用勾选**。
     判据用 `toolReasons`：只有 `probe()` 会给它写值 ⇒ 手工加的行不会被误报。 */
  assert(!!toolDelHintFn && /toolReasons/.test(toolDelHintFn) && /检测/.test(toolDelHintFn),
    '⑩ 🔴 工具行那颗删除键的 `:title` 对**「检测」列出来的**工具如实说明'
    + '「下次点检测会重新列出」并指路"不想装配就取消启用勾选"'
    + `（实得 ${JSON.stringify((toolDelHintFn.split('\n').find(l => /toolReasons/.test(l)) || '').trim())}）—— `
    + '少了这一支，用户删掉一个检测出来的工具、一检测它又回来了，只能读成"删不掉的 bug"')
}

// ══ ⑪ 离开守卫：改了字段不保存就切走 ⇒ 不许静默丢（2026-10-24，O-1）════════════════
/* 起因（账本 O-1）：本屏是 `v-if` 挂载的 ⇒ 一切走整份草稿就没了，而此前**没有任何提示**。
   形态：`App.vue` 的唯一换屏入口 `switchTab` 问一次守卫，需要防丢的屏（`ExtView`）
   注册 `canLeave`；被拦下时是**页内一条确认条**（⛔ 不是原生弹窗 / toast）。
   🔴 这一节守的全是「屏上完全看不出来」的坏形状：
     · 侧栏改回直接赋值 ⇒ 守卫被绕过，静默丢失原样回来（build 与其余断言照样全绿）；
     · `switchTab` 拦下了却忘了 `return` ⇒ 确认条一帧都不出现、切屏照旧；
     · `canLeave` 把 `return false` 写成 `true` ⇒ 功能整个静默失效；
     · 注册了却不注销 ⇒ 切走之后守卫还拦人（回调写的是已卸载组件的 ref）；
     · `provide` 少了 ⇒ `inject` 拿到 `null`，`if (leaveGuardApi)` 把注册整段**静默跳过**。 */
{
  const appSfc = loadSfc('src/App.vue')
  const appTpl = stripHtmlComments(appSfc.descriptor.template.content || '')
  const appSf = sfc.compileScript(appSfc.descriptor, { id: 'app' }).content
  const appAst = parser.parse(appSf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const appCode = blankComments(appSf, appAst.comments)
  const appFn = (name) => {
    let out = ''
    walkJs(appAst, n => {
      if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) out = appCode.slice(n.start, n.end)
    })
    return out
  }

  /* 🔴 模板必须**剥注释**再判：脚本那段注释里逐字引用了被禁的旧写法。 */
  assert(!/@click="app\.activeTab\s*=/.test(appTpl),
    '⑪ 🔴 侧栏切屏**走 `switchTab(...)`**，模板里没有 `@click="app.activeTab = …"` —— '
    + '直接赋值绕过守卫：本批修的「改完不保存就切走、静默丢失」原样回来，而 build 与其余断言全绿')
  assert(/@click="switchTab\(t\.key, t\.label\)"/.test(appTpl),
    '⑪ 侧栏那一行接的是 `switchTab(t.key, t.label)` —— 确认条要写「去『任务』」，'
    + '所以**目标屏名**必须一路传下去（只传 key 的话屏上只能写一句"去别的屏"）')

  const sw = appFn('switchTab')
  assert(/_leaveGuard\.fn\(key, label\) === false\)\s*\{\s*_leaveGuard\.target = \{ key, label \}\s*return\b/.test(sw),
    '⑪ 🔴 `switchTab` 问了守卫**并且在 `false` 那一支 `return`**（⛔ 不是"记下目标屏然后照样切"）—— '
    + '少了 `return` 的形状是：确认条一帧都没出现过、切屏照旧、草稿照旧丢，而屏上没有任何症状')
  assert(/if \(key === app\.activeTab\) return/.test(sw),
    '⑪ 点当前屏那一项**直接返回** —— 否则再点一下「外部工具」自己也会去问守卫，'
    + '用户看到的是"点了本屏也弹确认"')
  assert(/provide\('leaveGuard', leaveGuardApi\)/.test(appCode),
    '⑪ 🔴 `App.vue` 把守卫通道 `provide` 给各屏 —— 少了它 `inject` 得到 `null`，'
    + '`if (leaveGuardApi)` 会把注册**整段静默跳过**（守卫永远没人问，屏上一模一样）')

  const extSfc = loadSfc('src/views/ExtView.vue')
  const extTpl = stripHtmlComments(extSfc.descriptor.template.content || '')
  const extSf = sfc.compileScript(extSfc.descriptor, { id: 'ext' }).content
  const extAst = parser.parse(extSf, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
  const extCode = blankComments(extSf, extAst.comments)
  let canLeave = ''
  walkJs(extAst, n => {
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name === 'canLeave') {
      canLeave = extCode.slice(n.start, n.end)
    }
  })

  assert(/leaveGuardApi\.register\(canLeave\)/.test(extCode),
    '⑪ 🔴 `ExtView` 把 `canLeave` 注册给换屏入口（不注册 = 守卫永远没人问，功能静默不存在）')
  assert(/_unregLeave\(\)/.test(extCode),
    '⑪ 🔴 离屏时**注销**守卫 —— 不注销的症状是切走之后 `App.vue` 还拿旧回调拦人'
    + '（而它写的是已经不会再渲染的 ref），且不会有任何报错')
  assert(/if \(!dirty\.value\) \{ leaveAsk\.value = null; return true \}/.test(canLeave)
      && /leaveAsk\.value = \{ key, label/.test(canLeave)
      && /return false/.test(canLeave),
    '⑪ 🔴 `canLeave`：不脏 ⇒ `return true` 放行；脏 ⇒ 亮出确认条并 `return false` —— '
    + '把 `return false` 写成 `true` 的形状是**整个功能静默失效**（屏上一模一样，只是再也不拦）')
  assert(/v-if="leaveAsk"/.test(extTpl) && /class="ext-leave-ask"/.test(extTpl)
      && /@click="leaveNow"/.test(extTpl) && /@click="leaveAsk = null"/.test(extTpl),
    '⑪ 🔴 确认条真的长在屏上：`v-if="leaveAsk"` + **两个出口**（`leaveNow` = 放弃并离开 / '
    + '`leaveAsk = null` = 留下继续编辑）—— 只留一个出口等于替用户做了决定')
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
// 🔄 2026-10-01 第三十七批：上面那句里的 **M5/M6/M7 已整条删掉**（它们守的三条断言随
//    「能力包 · 导出 / 导入」那节一起撤下）⇒ 现在那个编号段只剩 M1—M4 与 M8/M9。
//    ⚠️ 编号**不重排**（历史注释、记忆、PRD 里到处按号点名）；新条从 M117 往后接。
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

  /* 🔄 2026-10-01（第三十七批）：M5 / M6 / M7 三条**整条删掉** —— 它们守的三条断言
   *  （`.cap-sec` 自己的门 / 能力包导入的「预演 → 确认」两步 / 能力包导出端点真的接了）
   *  随那节一起撤下，**没有对象了**。⚠️ 留着它们的形态是 `mutate.js` 当场 `die`
   *  （「一次都没出现（写了就是空操作）」）—— 那是**好**的：空变异不会被记成绿。
   *  ⛔ 也被别的条捎带着干掉过：别把"删断言"与"删变异"分两批做。 */

  /* 🔄 🆕 第四十批：原先锚在 `<section … class="srv-sec">` 上，而那节本批撤下了
     ⇒ 改锚到框内摘要行（本节仅存的稳定锚点）。判据与红词一字不变。 */
  ["M117 🔴 撤下的「能力包 · 导出 / 导入」整节又长回来（屏底第二个导出 / 导入 —— "
   + "用户的原话是这节「没必要存在了」，服务级导出本来就带 `skills`）",
   "src/views/ExtView.vue", [
    ['      <div class="ext-sum">',
     '      <section v-if="app.canConfigureExternal" class="cap-sec">'
     + '<h3 class="cap-h">能力包 · 导出 / 导入</h3></section>\n'
     + '      <div class="ext-sum">'],
  ], ["模板里**没有** `.cap-sec` 节（找到 1 个）"]],

  ["M118 🔴 脚本里又出现 `/skills/export`（源码撤了、屏上却还在打它 —— 后端那两条"
   + "路由已经整条删掉 ⇒ 真打就是 404，而屏上只有一句没头没尾的失败提示）",
   "src/views/ExtView.vue", [
    ["const srvPicked = ref(new Set())",
     "const _deadExportUrl = '/api/v1/admin/mcp-ext/skills/export'\n"
     + "const srvPicked = ref(new Set())"],
  ], ["脚本里没有 `/skills/export`"]],

  /* 🔄 第五十七批：**这一条的锚点与红判据都换过**。原来它插在**行首**（那时行首是
     `span.ext-sk-id`）⇒ 一条打两处：既打"行首长出勾选框"，又打 `togglePick(` 那个负断言。
     现在行首是开关，往名字前面插**不再动到第一格** ⇒ 这条只打勾选框的**处理器**
     （`togglePick(` 那条负断言），"开关必须在第一格"那半条交给 M201。 */
  ["M119 🔴 能力包行**名字前面**又插进那颗导出勾选框（连 `togglePick` 一起）—— 它唯一的"
   + "消费者是已撤下的「导出选中」⇒ 长回来就是一颗点了没反应、也说不清干嘛的死控件",
   "src/views/ExtView.vue", [
    ["                    <span class=\"ext-sk-id mono\">{{ sk.id }}</span>",
     "                    <input type=\"checkbox\" :checked=\"false\""
     + " title=\"选中它以「导出选中」\" @change=\"togglePick(s.id, sk.id)\">\n"
     + "                    <span class=\"ext-sk-id mono\">{{ sk.id }}</span>"],
  ], ["脚本里没有 `togglePick(`"]],

  /* 🆕 第三十八批：服务清单的**区域外框**。两条**分工明确**，⛔ 别合成一条 ——
   *  M120 打的是"外框没了"，M121 打的是"框还在，可卡片**露在框外面**"。
   *  少了 M121，那条"直接父元素就是它"的判据**从没被证明过**（挂个类名就能骗过 M120）。 */
  ["M120 🔴 服务清单的区域外框被拆掉（屏幕退回改之前 —— 服务卡与「平台开关与现状」"
   + "那张卡又变成同一个平面上的兄弟，而 build 与其余断言全绿）",
   "src/views/ExtView.vue", [
    ["class=\"ext-srv-box\"", "class=\"ext-srv-zone\""],
  ], ["`.ext-srv-box`（服务清单的区域外框）恰好一处"]],

  /* ⚠️ 第三十九批：外框的开标签变了（`v-if="cfg.servers.length"` 撤掉 —— 摘要搬进来之后
   *  框里不再只有卡，0 个服务时那句「0 个服务 · 连通 0 · 工具 0」正是要看见的）。
   *  ⇒ M121 的锚点**跟着换成新形状**，⛔ 别留着旧的（`count(old)==1` 会当场拒收）。 */
  ["M121 🔴 外框还在、可卡片**落到框外面**了（框变空壳子）—— 它证明那条判据真的在判"
   + "**父元素**，而不是「类名在就行」（只挂个类名就能骗过 M120）",
   "src/views/ExtView.vue", [
    ["<div class=\"ext-srv-box\">",
     "<div class=\"ext-srv-box\"></div>\n      <div>"],
  ], ["**直接父元素**就是那个外框"]],

  /* 🆕 第三十九批：摘要搬进外框顶部。三条各守一件事，⛔ 别合成一条 ——
   *  M122 打"搬走了"（父元素那半），M123 打"又显示原文了"，M124 打"截断没了"。 */
  ["M122 🔴 摘要被**搬回标题下**（这里只动「它的父元素」这一件事：在框内给它套一层无名"
   + "`<div>`，于是 `h2` 与第一张卡之间那套旧位置关系复活、而屏幕上看不出任何差别）—— "
   + "它证明那条判据真的在判**父元素**，而不是「`.ext-sum` 在不在」（一直都会在）",
   "src/views/ExtView.vue", [
    ['      <div class="ext-sum">', '      <div><div class="ext-sum">'],
    /* 🔄 🆕 第四十三批：收尾那一处锚点**再搬一次** —— 动作组整组上移进了标题行之后，
       `.ext-sum` 的闭合 `</div>` 前面不再是动作组自己的闭合 `</div>`
       （那条第四十批写的锚点已经不存在了），而是摘要最后那两行里的 `ext-sum-ok`。
       ⛔ 换锚不是删掉：改锚点只为了让"插一个 `</div>` 收尾"这件事仍然落在**同一个地方**。 */
    ['        <span v-else-if="nServers" class="ext-sum-ok">· ● 没有待处理项</span>\n'
     + '      </div>\n      <div v-for="(s, si) in cfg.servers"',
     '        <span v-else-if="nServers" class="ext-sum-ok">· ● 没有待处理项</span>\n'
     + '      </div></div>\n      <div v-for="(s, si) in cfg.servers"'],
  ], ["摘要的**直接父元素**是服务清单那个外框"]],

  ["M123 🔴 摘要里那截「最近一次失败」又显示 `status.last_error` **原文**了（把渲染的那一格"
   + "换回原文，`v-if` 守卫留着不动 ⇒ 只有那一条负断言该红）—— 那一串是写给**模型**的，"
   + "后半句「你可以基于已有信息作答，或换个不需要该工具的路径」在管理员屏幕上就是替模型说话",
   "src/views/ExtView.vue", [
    ["<span v-if=\"lastFail\"> · 最近一次失败：{{ lastFail }}</span>",
     "<span v-if=\"lastFail\"> · 最近一次失败：{{ status.last_error }}</span>"],
  ], ["走的是**截过第一句**的 `lastFail`"]],

  ["M124 🔴 `lastFail` **不截了**（直接 `return s`）—— 模板那边一个字符都不会变"
   + "（`{{ lastFail }}` 长得一模一样），只有这条判据看得出来；少了它，"
   + "「精简文字」这件事会在某次重构里**静默**退回整段",
   "src/views/ExtView.vue", [
    ["  const i = s.indexOf('。')\n  return i > 0 ? s.slice(0, i) : s",
     "  return s"],
  ], ["按句号截出来的"]],

  ["M8 index.html 指向一个不存在的产物", "../src/octoever/static/agent-dist/index.html", [
    ["/agent-dist/js/index.",
     "/agent-dist/js/index.NOPE-"],
  ], ["真的存在"]],

  ["M9 store 又把 pendingNewSkill 返回出去（钩子回来了）", "src/stores/app.js", [
    ["canConfigureExternal, role, level, cfgSave,",
     "canConfigureExternal, pendingNewSkill, role, level, cfgSave,"],
  ], ["不再 return `pendingNewSkill`"]],



  ["M10 行上不再渲染远端名与装配名（模型叫不出名字、排障时也无从查起）",
   "src/views/ExtView.vue", [
    ["→ {{ (sk.tools || []).join('、') }} ·", "→ ·"],
    ["{{ (sk.tool_names || []).join('、') || '（后端没下发装配名）' }}",
     "{{ sk.id }}"],
  ], ["渲染了**远端工具名**", "渲染了**装配名**"]],

  /* 🔄 🔴🆕 第六十二批重锚：`orphans.value = d.orphans || {}` 现在有**两处**
     （`load()` 与 `_reloadOne()` 那条重读路径），裸锚「出现了 2 次」预检当场拒跑。
     ⇒ 带上它后面那行 `state.value = 'ok'`（只有 `load()` 有）把它定死。
     ⚠️ 这正是预检存在的理由：单卡重读那条路径**也**写 `orphans`，改键名时两处都得改 ——
     锚只钉一处时，另一处漂了这条变异照样红，但**判不出是哪一处**。 */
  ["M11 孤儿信号断线（改了键名，界面只是少一个标）", "src/views/ExtView.vue", [
    ["    orphans.value = d.orphans || {}\n    state.value = 'ok'",
     "    orphans.value = d.orphan_servers || {}\n    state.value = 'ok'"],
    /* ⚠️ **两处都要改**：`load()` 与 `_reloadOne()` 各写一次（第六十二批起）。
       只改一处的话判据 `/orphans\.value = d\.orphans/` 照样命中另一处 ⇒ **不红**
       （这条重锚后第一次跑就是"没达到必须红"）—— 而"改了键名"本来就是改**读面**。 */
    ["    orphans.value = d.orphans || {}\n  } catch (e) {",
     "    orphans.value = d.orphan_servers || {}\n  } catch (e) {"],
  ], ["孤儿信号接上了"]],

  // ── 🆕 2026-09-30：「三道闸门」的自述与批量建包 ─────────────────────────
  ["M12 口径那一格又变回没有可见标签的下拉（管理员找不到「数据出境口径」这几个字）",
   "src/views/ExtView.vue", [
    ['<span class="ext-dim">数据出境口径</span>', '<span class="ext-dim"></span>'],
  ], ["有**可见标签**"]],

  ["M13 有工具却没有包时不再警告（回到静默：两道闸门只讲一道）",
   "src/views/ExtView.vue", [
    /* ⚠️ 锚**必须带上容器**（`<div … class="chat-banner warn"`）：卡头那行的 `v-if`
       是"这份条件原样 + 一层红色守卫"（见 (i)-3）⇒ `packGap(s)` 这截在文件里有 2 次命中、
       被 `anchorError` 直接拒收。
       🔄 2026-10-01：源串从 `missingEgress(s).length || packGap(s)` 收成 `packGap(s)`
       （口径退出准入层）；本条**判的性质一个字没变** —— 判据被摘掉之后屏上是不是退回静默。 */
    ['<div v-if="packGap(s)" class="chat-banner warn"',
     '<div v-if="false" class="chat-banner warn"'],
  ], ["找到那条红字横幅"]],

  // ⚠️ 锚点带函数头：`dupHint` 里有一模一样的那一行（判的就是"别处也守它"）
  ["M14 空 skills 也报警（把「这次没读到」说成「这个服务没有包」）",
   "src/views/ExtView.vue", [
    ["function packGap(s) {\n  if (!Array.isArray(s.skills)) return ''",
     "function packGap(s) {\n  if (false) return ''"],
  ], ["`packGap` 有**三态守卫**"]],

  ["M15 批量建包不再跳过已有包（同一个工具挂两个包，装配名撞车）",
   "src/views/ExtView.vue", [
    ["    && !s.skills.some(x => (x.tools || []).includes(t.name)))",
     "    )"],
  ], ["批量建包跳过**已经有包**的工具"]],

  ["M16 批量建出来的包默认停用（第三道隐形闸门原地装回来）",
   "src/views/ExtView.vue", [
    ["    s.skills.push({ id: t.name, tools: [t.name], enabled: true, name: '', icon: '',",
     "    s.skills.push({ id: t.name, tools: [t.name], enabled: false, name: '', icon: '',"],
  ], ["默认**启用**"]],

  ["M17 确定按钮按灰却不说是缺什么（用户只能问「是什么没有填写」）",
   "src/components/ExtSkillForm.vue", [
    ['<div v-if="submitHint" class="ext-msg err"', '<div v-if="false" class="ext-msg err"'],
  ], ["那句话真的渲染在页脚上"]],

  ["M18 缺哪一条的原因塌成一档空白（按钮点不动，屏上什么都不说）",
   "src/components/ExtSkillForm.vue", [
    ["  tools: '还不能确定：这个包还没封装任何远端工具（勾一个，或手填一个）',",
     "  tools: '',"],
  ], ["两档文案都不为空"]],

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
    ["    id: s.id || (isNew.value ? (tools[0] || '') : ''),", "    id: s.id || '',"],
  ], ["新建档的 ID 默认"]],

  ["M22 新建档的能力包默认停用（第三道隐形闸门原地装回来）",
   "src/components/ExtSkillForm.vue", [
    ["    enabled: isNew.value ? true : props.skill.enabled === true,",
     "    enabled: isNew.value ? false : props.skill.enabled === true,"],
  ], ["新建档的能力包默认**启用**"]],

  ["M23 选中工具时**无条件**补 ID（把用户已经打进去的名字覆盖掉）",
   "src/components/ExtSkillForm.vue", [
    ["  if (isNew.value && first && !form.value.id.trim()) form.value.id = first",
     "  if (isNew.value && first) form.value.id = first"],
  ], ["在勾中第一个工具时补 ID"]],

  ["M24 草稿又预填 `id`（把 `isNew` 的判据踩回去：新建变「编辑」、ID 框禁用）",
   "src/views/ExtView.vue", [
    ["    skill: tool ? { id: '', tools: [tool], enabled: false, name: '', icon: '', description: '',",
     "    skill: tool ? { id: tool, tools: [tool], enabled: false, name: '', icon: '', description: '',"],
  ], ["的草稿**不许**预填 `id`"]],

  ["M25 行按钮的 title 不再警告「新包 ID 会撞上已有包」（静默换掉那个包的整份配置）",
   "src/views/ExtView.vue", [
    ["  if ((s.skills || []).some(x => (x.tools || []).includes(name))) {", "  if (false) {"],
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
    ["  window.addEventListener('keydown', _extOverlayEsc)\n", ""],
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
    ["          <div class=\"ext-sk-group\">\n            只读性<strong>不是装配条件</strong>：远端怎么标只影响这里的提示（「对方标为可写」才是值得留意的\n            —— 那是对方逆着自己利益说的唯一一句话），装不装只看上面那两条。\n          </div>\n",
     ""],
  ], ["浮层里逐字留着被搬走的**依据**"]],

  ["M37 屏上那一行少说一件事（② 没了 ⇒ 管理员做完 ①、模型那边照样是空的）",
   "src/views/ExtView.vue", [
    ["② 这个工具有<strong>一个启用中的能力包</strong>",
     "② 这个工具<strong>已经建过包</strong>"],
  /* ⚠️ 第三批把这条的**红节点**换了：那句话现在住**面板首行**（标题行上是短版），
     所以它红的是"面板首行仍是逐字原文"。标题行那一份由 M51 守着。
     🔄 2026-10-01：锚里的序号从 ③ 收成 ②（口径那条退出准入层，两条变一条）。 */
  ], ["面板首行是**逐字**原文"]],

  ["M38 两个浮层各挂一个 keydown 监听（将来多一个浮层必漏摘：每次进出本屏多一个监听器）",
   "src/views/ExtView.vue", [
    ["  window.addEventListener('keydown', _extOverlayEsc)\n",
     "  window.addEventListener('keydown', _extOverlayEsc)\n  window.addEventListener('keydown', _extOverlayEsc)\n"],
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

  /* 🔄 🔴🆕 第六十二批重锚：载荷的唯一构造点从 `save()` 体内搬进了 `serverPayload(s)`
     （缩进 10 → 4 空格，两个调用点共用一份）⇒ 旧锚「一次都没出现」，这条变异**一次都没验过**。
     ⇒ 锚点跟着搬到那个函数里；变异语义（回执混进配置）一个字没变。 */
  ["M43 回执字段混进 `save()` 的载荷（回执被当成配置发上去）",
   "src/views/ExtView.vue", [
    ["    transport: isStdio(s) ? 'stdio' : 'http', tools: toolsOf(s),",
     "    transport: isStdio(s) ? 'stdio' : 'http', tools: toolsOf(s), probeAt: s.probeAt,"],
  ], ["**不进载荷**"]],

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
  ["M46 🔴🔴 把那条**条件告警横幅**也折进**第二层**面板（本批的命门：卡头给了入口、展开却还是看不见）",
   "src/views/ExtView.vue", [
    [`              <div v-if="packGap(s)" class="chat-banner warn" style="margin:0 0 6px">
                <div>{{ packGap(s) }}</div>
                <div v-if="draftableTools(s).length" style="margin-top:6px">
                  <button class="ext-btn" @click="draftPacks(s)"
                          :title="'按工具名各建一个同名的能力包（装配名与后端合成时一致）。草稿默认【启用】，说明与入参规矩留空 —— 请到下面的能力包列表里补充，或把不想要的停用。保存后才生效'">
                    <span v-html="Icons.plus"></span> 为这 {{ draftableTools(s).length }} 个可用工具各建一个能力包
                  </button>
                </div>
              </div>
`,
     `              <details class="ext-fold ext-fold-banner"><div class="ext-fold-in">
                <div v-if="packGap(s)" class="chat-banner warn" style="margin:0 0 6px">
                  <div>{{ packGap(s) }}</div>
                  <div v-if="draftableTools(s).length" style="margin-top:6px">
                    <button class="ext-btn" @click="draftPacks(s)"
                            :title="'按工具名各建一个同名的能力包（装配名与后端合成时一致）。草稿默认【启用】，说明与入参规矩留空 —— 请到下面的能力包列表里补充，或把不想要的停用。保存后才生效'">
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

  ["M51 标题行上的**短版结论**少说一件事（② 没了 ⇒ 收起时看不见 ⇒ 做完 ① 也一样是空的）",
   "src/views/ExtView.vue", [
    /* 🔄 2026-10-01：源串从 `② 数据出境口径 ③ 有一个启用中的能力包` 换成下面这句
       （口径那条已从"条件"降级成句末的一句中性说明）⇒ 本条的**红节点**随之变成
       ⑧(a) 那条"屏上那一行仍把两件事都点名"（它判的仍是**同一个** `<summary>` 行）。 */
    ['① 勾选启用 ② 有一个启用中的能力包 · 数据出境口径默认「含业务数据」，可按工具改',
     '① 勾选启用 · 数据出境口径默认「含业务数据」，可按工具改'],
  ], ["屏上那一行仍把**两件事**都点名"]],

  /* ── 第四批：服务卡整卡折叠（2026-10-01）──────────────────────────────────
     ⚠️ 卡头警示行与卡内横幅的 `v-if` **逐字相同**（那是有意的，见 (i)-3）⇒
     只想改其中一个的锚必须**连着容器**一起写（`<span … class="ext-card-warn">` /
     `<div … class="chat-banner warn"`），否则 `anchorError` 直接拒收（2 次命中）。 */
  ["M52 卡头那行警示的显示条件与卡内横幅**各写一份**（漂移成「横幅报了、卡头没报」）",
   "src/views/ExtView.vue", [
    ['<span v-if="packGap(s) && !srvFailed(s)"',
     '<span v-if="false" class="ext-card-warn">'],
  ], ["恰好一层红色守卫"]],

  ["M53 把那行警示**挪进正文**（收起时看不见 ⇒ 命门信号没了 ↔ 只剩卡内横幅）",
   "src/views/ExtView.vue", [
    [`            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">
              ⚠️ 配置缺失：{{ cardWarn(s) }}
            </span>
          </summary>
          <div class="ext-fold-in">`,
     `          </summary>
          <div class="ext-fold-in">
            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">
              ⚠️ 配置缺失：{{ cardWarn(s) }}
            </span>`],
  ], ["卡头有一行「不会装配」警示"]],

  ["M54 把卡**正文**留在 `<details>` 外面（卡头折了、正文永远是展开的 = 默认收起从未发生）",
   "src/views/ExtView.vue", [
    [`            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">
              ⚠️ 配置缺失：{{ cardWarn(s) }}
            </span>
          </summary>
          <div class="ext-fold-in">`,
     `            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">
              ⚠️ 配置缺失：{{ cardWarn(s) }}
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
    ['  if (el) { el.open = true; el.scrollIntoView({ block: \'nearest\' }) }',
     '  if (el) { el.scrollIntoView({ block: \'nearest\' }) }'],
  ], ["没有一块折叠面板带 open 属性", ".open = true"]],

  ["M61 卡头不再是 `<summary>`（换成 `<div>` ⇒ 它不再跟着卡一起收放）",
   "src/views/ExtView.vue", [
    ['<summary class="ext-card-title">', '<div class="ext-card-title">'],
    [`            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">
              ⚠️ 配置缺失：{{ cardWarn(s) }}
            </span>
          </summary>`,
     `            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">
              ⚠️ 配置缺失：{{ cardWarn(s) }}
            </span>
          </div>`],
  ], ["服务卡头就是卡折叠自己的", "卡头逐字交代四件事"]],

  ["M62 🔴 让**文案函数**决定可不可见（`v-if=\"cardWarn(s)\"` —— 改一句措辞就能让收起态静默）",
   "src/views/ExtView.vue", [
    ['<span v-if="packGap(s) && !srvFailed(s)"',
     '<span v-if="cardWarn(s)" class="ext-card-warn">'],
  ], ["不出现在任何 `v-if` 里", "恰好一层红色守卫"]],

  ["M63 卡头那行改用 `.chat-banner`（块级横幅塞进卡头；同时让 ⑦(h) 取到 2 条横幅）",
   "src/views/ExtView.vue", [
    ['<span v-if="packGap(s) && !srvFailed(s)"',
     '<span v-if="packGap(s) && !srvFailed(s)" class="chat-banner">'],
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
  ["M75 保存按钮写成 `@click=\"saveOne\"`（MouseEvent 当 `si` ⇒ 那个服务取不到 ⇒ "
   + "**静默什么都不做**，比从前更安静：没有报错、没有红字，只有按钮在骗人）",
   "src/views/ExtView.vue", [
    ['@click.prevent.stop="saveOne(si)"', '@click.prevent.stop="saveOne"'],
  ], ["两颗保存按钮上写的都是"]],

  ["M76 「移除」退回草稿模型（只从画面上拿掉、不落库 —— 用户报的**就是这一条**）",
   "src/views/ExtView.vue", [
    ["  await save(rest, '● 已移除服务 ' + s.id + '，下一次问答即生效')\n",
     "  cfg.value.servers.splice(i, 1)\n"],
  ], ["「移除」是**当场写回**的"]],

  ["M77 🔴 先删后写（`splice` 提到 `await save` 之前 —— 失败时屏幕上没了、库里还在，"
   + "而它**成功时的样子完全正常**）",
   "src/views/ExtView.vue", [
    ["  await save(rest, '● 已移除服务 ' + s.id + '，下一次问答即生效')\n",
     "  cfg.value.servers.splice(i, 1)\n  await save(rest, '● 已移除服务 ' + s.id + '，下一次问答即生效')\n"],
  ], ["都落在一条**会 return 的提前分支**里"]],

  ["M78 本地粗筛写成恒真（这一屏上还有填不完的卡时，整份 PUT 必被 400 —— 卡片没删掉、还多一句红字）",
   "src/views/ExtView.vue", [
    /* 🔄 🆕 第四十批：`delPicked` 里出现了**同一句** `if (!rest.every(srvWritable)) {`
       ⇒ 单行锚点不再唯一，加上它上面那行把两处分开（判据与红词一字不变）。 */
    ["  const rest = cfg.value.servers.filter((_, k) => k !== i)\n  if (!rest.every(srvWritable)) {",
     "  const rest = cfg.value.servers.filter((_, k) => k !== i)\n  if (!rest.every(() => true)) {"],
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
    ["  await save(rest, '● 已移除服务 ' + s.id + '，下一次问答即生效')\n",
     "  await save(rest, '● 已移除服务 ' + s.id + '，下一次问答即生效')\n"
     + "  await app.api('/api/v1/admin/mcp-ext', { method: 'PUT', body: { enabled: cfg.value.enabled } })\n"],
  ], ["这一条整份写路径"]],

  /* ── 「服务级导出 / 导入」（2026-10-01 · 第七批）─────────────────────────────
     用户原话：「**服务是不是直接导入导出，这样方便迁移**」。M82~M85 四条 = ③b 那一节
     断言的唯一红。
     🔴 本批的**头号红线**（导出绝不含凭据 · stdio 强制停用 · 撞 id 只跳过）守在
     **后端**：`tests/test_mcp_ext_server_io.py`（那边同样是"没红的用例是空用例"那条铁律）。
     ⛔ 别把它们硬塞进这里 —— `mutate.js` 只跑 JS 检查，改 `.py` 它一条都验不了。 */
  /* 🔄 🆕 第四十批：那道门**跟着动作搬进了虚线框**（`.srv-sec` 整节撤下）⇒ 锚点搬家，
     判据一字不变（见 ③b 的 B4）。 */
  ["M82 🔴 框内那组动作的门改成 `moduleOn`（它会**凭空建服务**，STDIO 那批还在本机起进程 —— "
   + "靠「外层 tab 恰好只给超管看」兜底 = D25 那个错误的同一形状）",
   "src/views/ExtView.vue", [
    ['        <div v-if="app.canConfigureExternal" class="ext-actions ext-sum-act">',
     '        <div v-if="moduleOn" class="ext-actions ext-sum-act">'],
  ], ["自己带**门 canConfigureExternal"]],

  /* ⚠️⚠️ M83 **本条翻案**（2026-10-01，用户报「无法勾选」）。
     它过去是「勾选框去掉 `.prevent`」⇒ 红节点是那条**要求带 `.prevent`** 的断言 ——
     也就是**装置在守一个坏行为**：`preventDefault()` 取消的正是 checkbox 的默认动作
     （切换 `checked`），`change` 也不触发 ⇒ 勾选框**永远勾不上**，而断言 / build /
     全量 mutation **全绿**。用户的原话是「可是我现在无法勾选啊」。
     ⇒ 现在反过来：**加回 `.prevent` 必须红**。
     🔴 教训（比这一条本身贵）：**加断言前先问"这个行为本身对吗"** ——
       断言写反了比没断言更坏，它会把 bug 焊死成"已验证"。 */
  ["M83 🔴 卡头勾选框加回 `@click.prevent.stop`（`preventDefault` 取消的**正是** checkbox 的默认"
   + "动作 ⇒ 永远勾不上、`change` 也不触发，而全屏**一句报错都没有**）",
   "src/views/ExtView.vue", [
    ['@change="toggleSrvPick(s.id)"',
     '@click.prevent.stop @change="toggleSrvPick(s.id)"'],
  ], ["勾选框**不许挂"]],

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

  /* ── 第八批（2026-10-01）IA 改版：首屏摘要 · 风险排序 · 主操作上移 · dirty ────────
     这四条里**三条是"全绿"的坏形状**：
       · 排序把 `si` 当成渲染位置 ⇒ 点第 2 张卡的检测、第 1 张在转（build / 断言 / 变异全绿）；
       · 就地 `sort` 真实数组 ⇒ 屏上顺序看着对，`save()` 整份回写时把库里的顺序也改了；
       · `addServer` 取"末尾那张卡" ⇒ 排序之后那是**别人的卡**，唯一症状是"展开错了"。
     M86~M93 八条 = ⑨ 那一段断言的唯一红。 */
  ["M86 🔴🔴 拖拽的「没在拖」哨兵从 `null` 换成 `''` —— 那两处 `=== null` 守卫就判不住"
   + "**从页面外**拖进来的东西（别处的一段文字 / 一个文件）落到卡片上：`from` 是 `''`、"
   + "`arr.splice('', 1)` 被强转成 `splice(0, 1)` ⇒ **第一张卡被抽出来又插到落点**，"
   + "`save()` 当场把库里的顺序改掉，而用户什么都没拖、页面上也看不出哪里不对",
   "src/views/ExtView.vue", [
    ["const dragSi = ref(null)          // 正被拖的卡（null = 没在拖）",
     "const dragSi = ref('')            // 正被拖的卡"],
  ], ["两个状态量初值必须是"]],

  ["M87 🔴 摘要里的「服务数」改用 `status.servers_configured`（那是**平台侧**的合计，与屏上的"
   + "卡数会不一致 ⇒ 症状是「摘要说 3 个、我数到 4 张卡」，而两个数就挨着看）",
   "src/views/ExtView.vue", [
    ["const nServers = computed(() => (cfg.value.servers || []).length)",
     "const nServers = computed(() => status.value.servers_configured || 0)"],
  ], ["摘要里的「服务数」取"]],

  ["M88 🔴🔴 `moveServer` 落位之后**不清武装态**（去掉 `disarm()`）—— 武装键是"
   + " `'srv:' + 下标`，而拖动正好会换人：用户之前点亮的那颗「确认删除」"
   + "**已经把确认权交给隔壁那张卡了**，他再点一下删掉的是**别人**。"
   + "这一屏看不出任何异常（红按钮还在、字还是「确认删除」），是本批最贵的一条",
   "src/views/ExtView.vue", [
    ["  disarm()\n  probing.value = {}\n", "  probing.value = {}\n"],
  ], ["同时清掉 `disarm()`"]],

  ["M89 🔴 `addServer` 退回「取末尾那张卡」（`querySelectorAll`）—— 排序之后新卡落在"
   + "「未检测」那一档的**中间**，取末尾会去展开**别人的卡**，唯一症状是「点了添加、展开的是上面那张」",
   "src/views/ExtView.vue", [
    ["  const el = root.value ? root.value.querySelector('.ext-fold-card[data-si=\"' + si + '\"]') : null",
     "  const all = root.value ? root.value.querySelectorAll('.ext-fold-card') : []\n"
     + "  const el = all[all.length - 1]"],
  ], ["找刚建的那张卡"]],

  /* 🔄 🔴🆕 第六十二批重锚：这颗按钮**搬进了平台卡**（第六十二批之前它是整屏唯一那颗、
     住 `h2`，条件逐字是 `dirty || saving`；现在范围收成那张卡的两格 ⇒ `platDirty || saving`）。
     ⇒ 旧锚「一次都没出现」。变异语义（拿掉"有改动才出现"这一层）一个字没变 ——
     按钮一直在 ⇒ 它就不再是「有改动」的信号，只是现在这条信号是**按卡**发的。 */
  ["M90 🔴 保存按钮的 `v-if` 去掉 `dirty`（永远显示）—— FR-P0-03 失效，而这正是初稿点名的"
   + "「不知道什么时候该保存」：按钮一直在 ⇒ 它就不再是「有改动」的信号",
   "src/views/ExtView.vue", [
    ['<button v-if="platDirty || saving" class="ext-btn primary"',
     '<button class="ext-btn primary"'],
  ], ["平台卡那颗保存的"]],

  /* 🆕 第六十二批：守「保存按钮住在**每张卡**里」这条**关系**。
     🔴 坏形状 = 用户三次提的那件事原样复发（按钮回到屏幕级的位置）。⚠️ 它**不是**
     "类名写错"那种形状 —— 类名/Vue 属性一个都没动，只是**搬了家**：
     ⑥ 那几颗的计数、`v-if`、载荷/端点那几条断言**全绿**（搬走的那颗本来就在 `v-for` 里，
     源码计数还是一处），而屏上又只剩"一个全局的保存口"——正是他否决 `.ext-save-bar`
     时说的那句话。这正是摘要那条（M122，「搬到别处类名还在」）同一个坑 ⇒ 判据必须问**归属**。
     ⚠️ 这一条与 M220 是**一对**：这条把按钮搬出卡，那条把被否掉的容器搬回来。 */
  ["M219 🔴 服务卡那颗保存搬进标题行那格（用户三次提的「不该在屏幕右上角」原样复发）—— "
   + "类名/Vue 属性一个都没改，只是换了归属：计数与 `v-if` 那几条断言**全绿**，"
   + "而屏上又只剩「一个全局的按钮」",
   "src/views/ExtView.vue", [
    [`              <button v-if="cardDirty(s, si) || saving" class="ext-btn primary"
                      :disabled="saving || !s.id" @click.prevent.stop="saveOne(si)"
                      :title="!s.id ? '这张卡还没有 ID —— 先给它起个名字再保存'
                                    : '只保存这个外部服务（其他卡上还没保存的改动不动）'">
                <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}
              </button>
`, ''],
    [`        <button class="ext-btn primary" @click="addServer"><span v-html="Icons.plus"></span> 添加外部服务</button>`,
     `        <button class="ext-btn primary" @click="addServer"><span v-html="Icons.plus"></span> 添加外部服务</button>\n`
     + `        <button v-if="dirty || saving" class="ext-btn primary" :disabled="saving" @click="saveOne(0)"\n`
     + `                :title="'只保存这个外部服务'"><span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}</button>`],
  ], ["各自落在不同的"]],

  /* 🆕 第六十二批：上面 M219 守"按钮**属于卡**"，这条守"**被否掉的那个容器**不许回来"。
     🔴 坏形状 = 有人把按钮包回一个屏幕级的条里（`.ext-save-bar` 那一版的形状）：按钮
     仍然在卡内（⑨ 那条照绿）、类名照旧、`v-if` 一字不差 ⇒ 只有 ⑩ 那条负断言看得见。
     ⚠️ 这正是一对"搬出卡 / 搬回容器"的两半：只守一半时，另一半的改法**全绿**。 */
  ["M220 🔴 保存按钮又被包回一个屏幕级的条里（`.ext-save-bar` 那一版复活）—— "
   + "按钮还在卡内、类名与 `v-if` 一个都没改 ⇒ ⑨ 那几条照绿，"
   + "而用户否决过的那个形状（「你这样不是只有一个全局的按钮了吗」）又回到了屏上",
   "src/views/ExtView.vue", [
    [`          <button v-if="platDirty || saving" class="ext-btn primary" :disabled="saving"
                  @click="savePlatform()"
                  :title="'只保存平台总开关与内网白名单（各服务卡上还没保存的改动不动）'">
            <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}
          </button>`,
     `          <div class="ext-save-bar">
          <button v-if="platDirty || saving" class="ext-btn primary" :disabled="saving"
                  @click="savePlatform()"
                  :title="'只保存平台总开关与内网白名单（各服务卡上还没保存的改动不动）'">
            <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}
          </button>
          </div>`],
  ], ["不许回来"]],

  /* 🔄🆕 第六十二批之二：上面 M219/M220 守"按钮在不在卡里"，这条守"它在**这一组的哪一头**"。
     🔴 坏形状 = 用户看过第一版之后点出来的那个摆放（保存挤在「检测 / 移除」**左边**）：
     归属对、`v-if` 对、端点对、全屏计数对 ⇒ 上面每一条都绿，只有位置那条看得见。
     ⚠️ 它就是这段代码**真实的第一版**（不是编出来的形状）—— 判据挡的是"改回去"。 */
  ["M221 🔴 保存按钮又排回**这一组的第一位**（「检测 / 移除」的左边）—— "
   + "归属、`v-if`、端点、全屏两颗计数**全绿**，只有「它在最右边」那条红；"
   + "而用户看过第一版之后点的正是这一处",
   "src/views/ExtView.vue", [
    [`              <button v-if="cardDirty(s, si) || saving" class="ext-btn primary"
                      :disabled="saving || !s.id" @click.prevent.stop="saveOne(si)"
                      :title="!s.id ? '这张卡还没有 ID —— 先给它起个名字再保存'
                                    : '只保存这个外部服务（其他卡上还没保存的改动不动）'">
                <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}
              </button>
            </span>`,
     `            </span>`],
    [`            <span class="ext-title-actions">
              <!-- 🔴 这三颗在`,
     `            <span class="ext-title-actions">
              <button v-if="cardDirty(s, si) || saving" class="ext-btn primary"
                      :disabled="saving || !s.id" @click.prevent.stop="saveOne(si)"
                      :title="!s.id ? '这张卡还没有 ID —— 先给它起个名字再保存'
                                    : '只保存这个外部服务（其他卡上还没保存的改动不动）'">
                <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}
              </button>
              <!-- 🔴 这三颗在`],
  ], ["也就是移除按钮右边"]],

  ["M91 🔴 `dirty` 丢掉**空基线守卫**（首屏还没读到配置时签名就与空串不等 ⇒ 加载中闪一颗"
   + "「保存更改」出来，点下去写的是**空配置**）",
   "src/views/ExtView.vue", [
    ["const dirty = computed(() => _baseline.value !== '' && docSig() !== _baseline.value)",
     "const dirty = computed(() => docSig() !== _baseline.value)"],
  ], ["空基线守卫"]],

  ["M92 🔴 卡片根**不再接这一落**（把 `@dragover` 拿掉）—— 浏览器不 `preventDefault`"
   + "就**不会触发 `drop`** ⇒ 松手什么都没发生（连那圈提示环也不会亮），"
   + "而页面不报任何错、看起来只是「拖不动」（Chrome 与 Firefox 都一样）",
   "src/views/ExtView.vue", [
    ['@dragover="onDragOver($event, si)" @dragleave="onDragLeave($event, si)"',
     '@dragleave="onDragLeave($event, si)"'],
  ], ["落点三件套"]],

  /* 🔄 🆕 第四十批：那格 `.ext-actions` 搬进了 `.ext-sum` 右端 ⇒ 锚点跟着搬家，
     判据与红词一字不变（⑨(f) 的 `strayActs` 会**顺带盯住**搬过去的那一组）。
     🔄 🆕 第四十四批：**锚点再换一次**（那颗导出按钮从 `:disabled="srvPicked.size === 0"`
     改成了 `v-if="srvPicked.size"`）—— 判据、坏形状、红词仍然一字未动。 */
  ["M93 🔴 框内那组 `.ext-actions` 又补回一颗保存按钮（本屏第三次长出「第二个保存口」——"
   + "「一份草稿只有一个保存口」是本屏自 2026-09-29 起的承重纪律）",
   "src/views/ExtView.vue", [
    ['          <button v-if="srvPicked.size" class="ext-btn" @click="exportServers"',
     '          <button class="ext-btn primary" @click="save()">保存全部更改</button>\n'
     + '          <button v-if="srvPicked.size" class="ext-btn" @click="exportServers"'],
  ], ["这类动作"]],

  /* ── 第九批（2026-10-01）拖拽排序：M94~M97 ─────────────────────────────────────
     第九批把第八批的「按风险自动排序」整个撤了，那一段的断言也重写过（见 ⑨ 组）。
     四条新变异各自对应一个**只有它能红**的坏形状 —— 都不报错、都"看着能用"。 */
  ["M94 🔴 `onDragOver` 把守卫挪到 `preventDefault` **之后** ——「拖到自己头上」与"
   + "「根本没在拖（页面外拖进来的东西划过卡片）」也成了合法落点：悬停一次就算一次，"
   + "松手插到哪一格变成随机的（用户看到的是「拖了、没反应」或者「位置不对」）",
   "src/views/ExtView.vue", [
    ["  if (dragSi.value === null || dragSi.value === si) return\n"
     + "  e.preventDefault()                        // 不 preventDefault ⇒ 不会触发 drop",
     "  e.preventDefault()\n"
     + "  if (dragSi.value === null || dragSi.value === si) return"],
  ], ["必须**先**判"]],
  ["M95 🔴 `onDragStart` 不调 `dataTransfer.setData(...)` —— Chrome 无所谓，"
   + "**Firefox 根本不会启动拖拽**：手柄按下去纹丝不动。症状是「换个浏览器就拖不动了」，"
   + "而开发机上怎么试都是好的（跨浏览器才现形）",
   "src/views/ExtView.vue", [
    ["    e.dataTransfer.setData('text/plain', String(si))",
     "    e.dataTransfer.effectAllowed = 'move'"],
  ], ["dataTransfer.setData"]],
  ["M96 🔴 `moveServer` 的落位从**插入**改成**交换**（把两张卡对调）—— "
   + "拖第 1 张到第 3 张，期望是「1 挪到第 3、原来的 2/3 各往前一格」，"
   + "交换得到的是另一个顺序。拖动看起来完全成功，只是结果不对（最难自查的一类）",
   "src/views/ExtView.vue", [
    ["  const [moved] = arr.splice(from, 1)\n"
     + "  if (!moved) return\n"
     + "  arr.splice(to, 0, moved)",
     "  const [moved] = arr.splice(from, 1)\n"
     + "  if (!moved) return\n"
     + "  const other = arr.splice(to, 1)[0]\n"
     + "  arr.splice(to, 0, moved)\n"
     + "  arr.splice(from, 0, other)"],
  ], ["落位是**插入**"]],
  ["M97 🔴 `disarm` 没从 `useArmConfirm()` 里解构出来 —— `moveServer` 里那句 `disarm()`"
   + "运行时是 `ReferenceError`：**一松手就报错、卡片根本不动**，"
   + "而 build、结构断言、类型检查**全绿**（只在真的拖一次时才炸）",
   "src/views/ExtView.vue", [
    ["const { armed, press, disarm } = useArmConfirm()",
     "const { armed, press } = useArmConfirm()"],
  ], ["必须从 `useArmConfirm()` 里取出来"]],

  /* ── 第十一批（2026-10-01）服务卡头：名字升格 + 传输药丸 + 序号退后 ──────────────
     用户的诉求是"一眼扫得清"，而这三条改动**各自的坏法都不报错**：
     名字退回灰字、药丸永远显示 http、序号与名字抢同一档字重。 */
  ["M98 🔴 服务名又住回 `.ext-dim`（12px 灰）—— 它就是用户 2026-10-01 报的那个现场"
   + "（「服务名称字体目前也太小了」）：这张卡的**身份**（`s.id` 同时是工具名前缀"
   + " `mcp__<id>__<tool>`）与旁边的说明同字号同色，而屏上看起来只是「名字朴素了点」",
   "src/views/ExtView.vue", [
    [`<span class="ext-card-id">{{ s.id || '（未命名）' }}</span>`,
     `<span class="ext-dim">{{ s.id || '（未命名）' }}</span>`],
  ], ["不许住在 `.ext-dim` 里"]],

  ["M99 🔴 传输方式退回「名字后面那半句」（不再是 `.ext-badge` 药丸，改回 `.ext-dim` 里的"
   + "插值）—— 它就不再是能一眼扫的标记，而是粘在名字后面的一小截灰字"
   + "（用户原话：「http 或 stdio 使用药丸之类的，能让人一眼看出差异也明了」）",
   "src/views/ExtView.vue", [
    [`            <span class="ext-badge" :class="isStdio(s) ? 'stdio' : 'http'"\n`
     + `                  :title="tpTitle(s)">{{ isStdio(s) ? 'stdio' : 'http' }}</span>`,
     `            <span class="ext-dim">{{ isStdio(s) ? 'stdio' : 'http' }}</span>`],
  ], ["传输方式是一枚**独立药丸**"]],

  ["M100 🔴 卡头那枚传输药丸**永远是 http**（`v-if`/三元反了）—— 屏上照样有一枚药丸、"
   + "样式也对，只有真的用 stdio 服务时才看得出不对，而那时人会以为是后端认错了传输",
   "src/views/ExtView.vue", [
    [`:class="isStdio(s) ? 'stdio' : 'http'"\n                  :title="tpTitle(s)">{{ isStdio(s) ? 'stdio' : 'http' }}`,
     `:class="isStdio(s) ? 'http' : 'stdio'"\n                  :title="tpTitle(s)">{{ isStdio(s) ? 'http' : 'stdio' }}`],
  ], ["两档由 `isStdio(s)` 绑出"]],

  ["M101 🔴 `agent.css` 里 `.ext-badge.stdio` 拼错一个字母（CSS 里没有这条规则）—— "
   + "pytest 的四个闸门只管**取值**、不管「这条规则在不在」⇒ 药丸静默退回 `.ext-badge` "
   + "的主色底（一枚蓝药丸，与同行的状态胶囊撞脸），而构建 / 结构断言 / 变异全绿",
   "../src/octoever/static/css/agent.css", [
    [".ext-badge.stdio{background:var(--c-info-light);color:var(--c-text-secondary)}",
     ".ext-badge.stido{background:var(--c-info-light);color:var(--c-text-secondary)}"],
  ], ["样式真在 `agent.css` 里"]],

  ["M102 🔴 卡头「服务 N」改回 15px/600 —— 与「服务名」抢同一档字重（用户拍的是"
   + "「序号退后、名字当主角」，序号只是个拖一下就变的**位置号**）。"
   + "症状是卡头有两个同档粗体在抢第一眼，而屏上看着「也挺正常」",
   "../src/octoever/static/css/agent.css", [
    [".ext-card-title>span.ext-grip{color:var(--c-text-muted);font-size:12px;font-weight:400}",
     ".ext-card-title>span.ext-grip{color:var(--c-text-muted);font-size:15px;font-weight:600}"],
  ], ["是**降了档**的"]],

  /* ── 第十一批（2026-10-01）卡头那行黄字：去开发口语 + 红色优先 + 悬停讲后果 ─────────
     用户的诉求是「这行字要说人话、且别跟红色那档混在一起」，而这四条改动**各自的坏法
     都不报错**：黄红同挂、tooltip 丢了、全部/部分说反、词又变回黑话。 */
  ["M103 🔴 卡头那行**去掉红色守卫**（连不上时黄线照样挂着）—— 一张红胶囊 ❌ 的卡上"
   + "同时写着「❌ 连接失败」和「⚠️ 配置缺失：2 个工具都没有能力包」，"
   + "读者分不出哪个是**现在要处理的**（用户 2026-10-01 拍的第 2 条：两类问题分开、"
   + "不要混淆）。屏上**两边看着都「有道理」**，没有任何观感能发现",
   "src/views/ExtView.vue", [
    [`            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">`,
     `            <span v-if="packGap(s)"
                  class="ext-card-warn" :title="warnTip(s)">`],
  ], ["恰好一层红色守卫"]],

  ["M104 🔴 卡头那行黄字**丢掉 `:title`**（悬停什么也没有）—— 它只说「你少配了一样东西」、"
   + "不说**配不上的后果**（一个启用中的能力包都没有 ⇒ 一个都不装配给模型，"
   + "而模型那边**不报错**）。这正是本屏 2026-09-30 那次报障的真身"
   + "（「加了工具却用不上」），用户 2026-10-01 拍的第 3 条要的就是把它补在悬停里",
   "src/views/ExtView.vue", [
    [`                  class="ext-card-warn" :title="warnTip(s)">`,
     `                  class="ext-card-warn">`],
  ], ["卡头那行黄字带"]],

  /* 🪦 **退役（2026-10-01 口径反转）** —— M105 / M107 的原文留档，⛔ 别照抄回来：
   *
   *   ["M105 🔴 `cardWarn` **丢掉「全部」那一支**（永远只报个数）—— 「3 个里 3 个都缺」
   *    + "与「3 个里缺 1 个」说的是同一句话，而这两种场景的下一步动作不一样"
   *    + "（全缺 ⇒ 要么全配、要么先别启用；部分缺 ⇒ 补那几个就行）。"
   *    + "用户 2026-10-01 拍的第 5 条点名要区分这两档",
   *    "src/views/ExtView.vue", [
   *     ['    parts.push(miss.length >= all\n      ? `全部 ${miss.length} 个工具都未设置数据出境口径`\n      : `${miss.length} 个工具未设置数据出境口径`)',
   *      '    parts.push(`${miss.length} 个工具未设置数据出境口径`)'],
   *   ], ["区分「全部 / 部分」两种场景"]],
   *
   *   ["M107 🔴 `cardWarn` 的**分母**换成 `s.tools.length`（连着**没启用**的工具一起数）—— …",
   *    "src/views/ExtView.vue", [
   *     ['    const all = activeTools(s).length', '    const all = (s.tools || []).length'],
   *   ], ["区分「全部 / 部分」两种场景"]],
   *
   * **为什么退役**：这两条守的是 `cardWarn` 的「**全部**工具 / **部分**工具」分档，
   * 而那一档的分母是 `activeTools(s)`（勾了启用的工具）—— 它的**唯一**输入是
   * `missingEgress`，「全部 / 部分」说的是"这几件"里全部还是部分缺**口径**。
   * 口径退出准入层 ⇒ `missingEgress` 恒回空表 ⇒ `cardWarn` 收成"有没有包"一个布尔
   * （见 ExtView 里那对函数的墓志）⇒ **锚点（`parts.push(miss.length >= all …)` /
   * `activeTools(s).length`）在源码里已不存在**，照抄回来会 `anchorError`。
   * ⚠️ 判据没了**不等于**性质没人守：⑨ 那条改成数 `packGap(` 的调用点恰好 6 处，
   * 而 `cardWarn` / `warnTip` / `needsWork` 三处同源由 ⑥(b) / ⑦(i)-3 那几条继续钉着。
   */

  ["M106 🔴 `srvFailed` **不再委托给 `probeChip`**（自己把四态又判了一遍）—— "
   + "今天行为完全相同（所以**跑起来一切正常**），坏在**两处派生**："
   + "以后任何一处改口径（多一个「过期」档、改 stale 的判据），症状就是"
   + "「胶囊是红的、黄线照样挂着」或反过来，而两边**看着都「有道理」**",
   "src/views/ExtView.vue", [
    ["function srvFailed(s) { return probeChip(s).cls === 'err' }",
     "function srvFailed(s) { return !!s.probeMsg && !s.probeStale && !s.probeOk }"],
  ], ["只有一个来源"]],

  /* 🪦 M107 已随 M105 一并退役（原文与理由见上面那段墓志）。 */

  ["M108 🔴 卡头那行**退回开发口语**（「不会装配…展开这一行看怎么修」）—— "
   + "把「**用户少配了一项**」说成了「**系统坏了**」，还用平台内部黑话（「装配」）"
   + "把管理员支使去自己找答案。用户 2026-10-01 拍的第 1 条点名要去掉这两句"
   + "（测试夹具里逐字引着它们，改回来就是把原文又贴回屏上）",
   "src/views/ExtView.vue", [
    ['              ⚠️ 配置缺失：{{ cardWarn(s) }}',
     '              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修'],
  ], ["全屏不再出现「不会装配」「看怎么修」"]],

  /* ── 第 12 批补记（2026-10-01）：正常档那颗胶囊的字形与字号 ─────────────────────
     用户：「**svg 从对勾换成圆吧**」「**连接正常这个字体小一点点**」。 */
  ["M109 🔴 正常档那颗胶囊的字形退回 `✅`（系统彩色 emoji）—— 它和**同一行**旁边那句"
   + "`● 启用中` 不是一套字形，而它的字号 / 基线 / 色相**都不由本页 CSS 管**"
   + "（emoji 由系统字体画），屏上「就是有点怪」、没有任何闸门看得见",
   "src/views/ExtView.vue", [
    [`    return { cls: 'ok', text: '● 连接正常 · ' + ago,`,
     `    return { cls: 'ok', text: '✅ 连接正常 · ' + ago,`],
  ], ["正常档那颗胶囊用**印刷体圆点**"]],

  ["M110 🔴 那颗**可点**胶囊的字号并回通用 `.ext-badge`（12px）—— 用户 2026-10-01 拍的是"
   + "「连接正常这个字体小一点点」；⚠️ 同屏 `.ext-badge.warn`（跳闸徽章）是**只读**的，"
   + "合并 = 顺手替「它要不要一起缩」做了决定（而屏上两枚徽章看着还挺整齐）",
   "../src/octoever/static/css/agent.css", [
    [".ext-pbtn{border:0;font:inherit;cursor:pointer;font-size:11px}",
     ".ext-pbtn{border:0;font:inherit;cursor:pointer}"],
  ], ["那颗**可点**胶囊单独一小档"]],

  /* 🆕 2026-10-01 · M83 翻案的配套：M83 守的是"**别把能点的东西点死**"，
     这一条守的是"**它还得真的会写状态**"。两条合起来才是一颗活着的勾选框 ——
     少了 `@change`，勾选框在屏上照样能勾能取消（浏览器自己画的），
     只是 `srvPicked` 一动不动 ⇒「导出选中」永远灰着、**导出的永远是全部**。
     ⚠️ 这种"控件自己会动、但没接上线"正是 M83 那个 bug 的孪生形状。 */
  ["M111 🔴 卡头勾选框的 `@change` 接到别处（勾选框在屏上照样能勾能取消 —— 那是浏览器画的 ——"
   + "但 `srvPicked` 一动不动：「导出选中」永远灰着，勾了也等于没勾）",
   "src/views/ExtView.vue", [
    ['@change="toggleSrvPick(s.id)"',
     '@change="srvPicked.has(s.id)"'],
  ], ["勾选框靠"]],

  /* 🆕 2026-10-01（用户：「为啥拖拽我看屏幕上方还有运行进度一样的……不能静默吗」）——
     守 `save()` 那一发 PUT 的 `_silent`。第 13 批那条（勾选框）守"点得动"，这一条守
     "点了之后别在屏幕顶上挂一条没人需要的进度"：两者都是**用户当场报的观感**，
     而两个坏形状在源码里都只是一两个词。 */
  ["M112 🔴 `_put()` 里那一发 PUT 去掉 `_silent`（全局那条 2px 进度条回来 —— 拖拽松手后它"
   + "在屏幕顶上闪，读起来就是「卡了一下」，而卡片**早就到位了**、没东西在等它）",
   "src/views/ExtView.vue", [
    ["return app.api(path, { _silent: true, method: 'PUT', body })",
     "return app.api(path, { method: 'PUT', body })"],
  ], ["三条写路径共用一个"]],

  /* 🆕 2026-10-01 第三十五批（用户：「**这种拖拽之后的提示信息不需要，删掉吧**」）——
     三条守同一条契约的两面。⚠️ 前两条是**负断言/精确断言**，它们守的是"别再冒出来"，
     第三条守的是"别顺手过头"：这把"静默"推到失败那一支，屏上就**彻底没人说话**了。 */
  ["M113 🔴 拖拽之后把那句成功提示加回去（`save(arr, '')` → 带文案）—— 卡片松手即到位，"
   + "这句「已把服务调到第 N 位」是纯回执，读起来像「还要等它一下」",
   "src/views/ExtView.vue", [
    ["await save(arr, '')",
     "await save(arr, '● 已把服务调到第 ' + (to + 1) + ' 位（只影响清单次序，能调的工具不变）')"],
  ], ["拖拽写回"]],

  ["M114 🔴 成功分支给 `okText` 兜一句『已保存』（`msg.value = okText || '✅ 已保存…'`）—— "
   + "空串本来一个字符都不渲染，兜底之后**拖拽又开始说话了**，而这正是用户刚让删掉的那句",
   "src/views/ExtView.vue", [
    ['msg.value = okText; msgOk.value = true',
     "msg.value = okText || '● 已保存，下一次问答即生效'; msgOk.value = true"],
  ], ["原样**取"]],

  /* 🔄 🔴🆕 第六十二批重锚：这一行现在有**三处**（`save()` / `savePlatform()` / `saveOne()`
     三个 `catch` 的正文逐字相同）⇒ 裸锚「出现了 3 次」预检当场拒跑，而这正是本屏要的
     形态（三条写路径的失败回执必须一样）。
     ⇒ 带上 `save()` 独有的那三行（`await load(true)` 那条静默重读注释）把它定死。
     ⚠️ 判据那边扫的是 `fnSrc('save')` 的函数体 ⇒ 变异只需在**整份**这条路径上打红。 */
  ["M115 🔴 `save()` 的 `catch` 不再写红字（把「静默」从**成功**推到**失败**）—— "
   + "拖拽写不进去时画面会自己退回原顺序、而「为什么退回去」一个字都没有",
   "src/views/ExtView.vue", [
    ["    await load(true)                   // 静默重读：凭据回显、探针状态都回到服务端口径\n"
     + "    saving.value = false\n"
     + "    return true\n"
     + "  } catch (e) {\n"
     + "    msg.value = '❌ ' + (e.message || '保存失败'); msgOk.value = false\n",
     "    await load(true)                   // 静默重读：凭据回显、探针状态都回到服务端口径\n"
     + "    saving.value = false\n"
     + "    return true\n"
     + "  } catch (e) {\n"],
  ], ["那支**照旧**写红字"]],

  /* 🆕 2026-10-01 第三十六批（用户：「我觉得勾选框放在最左侧更合适」）——
     把卡头最左又插上一枚元素。⚠️ 这不是凭空造的坏形状：**第四批撤掉的那枚服务图标**
     当年就长在这个位置（`icons.js` 里那个 `service` 至今还留着）。 */
  ["M116 🔴 卡头最左又插进一枚元素（勾选框退成第二个）—— 用户拍的位置是「选择框落在"
   + "扫视的起点」，被挤到第二个之后，它读起来又变回「不知从哪儿冒出来的一个小方框」",
   "src/views/ExtView.vue", [
    ['          <summary class="ext-card-title">\n',
     '          <summary class="ext-card-title"><span class="ext-ico-svc"></span>\n'],
  ], ["勾选框是**卡头第一个元素**"]],

  /* ── 🆕 2026-10-01 第四十批：动作搬进虚线框 + 屏底那节撤下 ─────────────────────
     用户原话：「服务导入导出底部的可以删掉了，让在虚线框内部右上方。通过勾选可以导出选中，
     可以删除选中，可以导入即可，其他的不需要了」。
     M125~M134 十条 = ③b 那 12 条新断言的**唯一红**。⚠️ 这一批的坏形状全都"看着能用"：
     按钮都在、横幅不报错、屏上一切正常 —— 只有装置能看出来。 */
  /* 🔄 🆕 第四十三批：**只有 red 那句换了**（`住在 .ext-sum 里` → `住在**标题行**`）——
     坏形状与两处锚点一字未动：它打的仍然是「直接父元素」这个**关系**，只是那个父元素
     第四十三批从 `.ext-sum` 换成了 `.ext-srv-title`。⛔ 别把这条当成新写的。 */
  ["M125 🔴 那组动作被**搬出标题行**（在它外面套一层无名 `<div>`，于是它的直接父元素"
   + "不再是那一行）—— ⚠️ 这一条打的是「只判类名在不在」那种**恒真**写法："
   + "屏上看不出任何差别，而用户要的那件事（这几个动作属于**服务区**）就没了",
   "src/views/ExtView.vue", [
    ['        <div v-if="app.canConfigureExternal" class="ext-actions ext-sum-act">',
     '        <div><div v-if="app.canConfigureExternal" class="ext-actions ext-sum-act">'],
    ['@change="onSrvFile">\n        </div>', '@change="onSrvFile">\n        </div></div>'],
  ], ["住在**标题行**"]],

  ["M126 🔴 「导出全部」那颗按钮又长回来（用户只说了三个动作）—— 而它长回来的同时，"
   + "`exportServers()` 里那段「没勾 = 导出全部」的旁路也会被人补回去 ⇒ 标签写着"
   + "「导出选中」、真跑起来导出全部，而屏上**看不出来**",
   "src/views/ExtView.vue", [
    ['          <button v-if="srvPicked.size" class="ext-btn" @click="exportServers"',
     '          <button class="ext-btn" @click="exportServers" :disabled="srvPicked.size > 0">'
     + '<span v-html="Icons.doc"></span> 导出全部</button>\n'
     + '          <button v-if="srvPicked.size" class="ext-btn" @click="exportServers"'],
  ], ["没有 `srvPicked.size > 0`"]],

  ["M127 🔴🔴 `delPicked` 去掉两击武装（一次误点就是**N 个服务**没了，而本屏「保存」是"
   + "整份 PUT、撤不回来）",
   "src/views/ExtView.vue", [
    ["async function delPicked() {\n  if (!press('srv:batch')) return\n  if (saving.value) return",
     'async function delPicked() {\n  if (saving.value) return'],
  ], ["走两击武装"]],

  ["M128 🔴 `delPicked` 只改草稿、**不发 `save(`**（「屏上没了、库里还在」——"
   + "刷新一次卡又回来，而过程里一句报错都没有）",
   "src/views/ExtView.vue", [
    ["  await save(rest, `● 已移除 ${ids.size} 个服务，下一次问答即生效`)",
     '  cfg.value.servers = rest'],
  ], ["最终**发 `save(`**"]],

  ['M129 🔴 勾选框去掉 `:disabled="!s.id"`（勾中一张还没填 id 的新卡 ⇒ 空串进了勾选集 ⇒ '
   + '**所有**没 id 的卡同时显示为已勾，「删除选中」能删掉的比它显示的多）',
   'src/views/ExtView.vue', [
    ['<input type="checkbox" :checked="srvPicked.has(s.id)" :disabled="!s.id"',
     '<input type="checkbox" :checked="srvPicked.has(s.id)"'],
  ], ['带 `:disabled="!s.id"`']],

  ["M130 🔴 `load()` 里的**交集修剪**删掉（被删掉的服务 id 还留在 `srvPicked` 里 ⇒ "
   + "「删除选中（2）」按下去、卡也没了、**计数还是 2**；「导出选中（2）」还带着两个"
   + "已经不存在的 id 发请求）",
   "src/views/ExtView.vue", [
    ['    srvPicked.value = new Set([...srvPicked.value].filter(id => alive.has(id)))\n',
     ''],
  ], ["把勾选集与**新清单**取交集"]],

  /* 🔄 🆕 第四十四批：**M131 换锚，⛔ 不是删掉**。它原来打的是"浮层里那两句告知被删空"
     （第四十批的形状）。本批那颗按钮与浮层一起撤下 ⇒ 告知换了携带者（两颗按钮的
     `title`），**但守的东西一字没变**：文件里不带凭据 / STDIO 一律默认停用。
     ⇒ 坏形状改成"从 tooltip 里把那两句抠掉" —— 这正是这条变异当初挡的那个后果
     （用户只剩"导出之后看回执"这一条路才知道没有凭据），只是入口换了地方。 */
  ["M131 🔴 两颗按钮的 `title` 里那两句告知被抠掉（用户说的是「说明删掉，不需要」——"
   + "而那两句**不是说明**，是点导出**之前**唯一的告知：文件里不带凭据 / STDIO 一律默认停用。"
   + "当成「顺带删掉的东西」执行之后，用户就只剩「导出之后看回执」这一条路才知道没有凭据）",
   "src/views/ExtView.vue", [
    ['（不含凭据 —— 落地后按结果里那份清单手工补）', '（落地后按结果里那份清单手工补）'],
    ['STDIO 那一类一律默认停用', 'STDIO 那一类一律停用'],
  ], ["「不含凭据」", "「默认停用」"]],

  ["M132 🔴 框内那组动作里「导入 JSON」那颗按钮**整颗没了**（`pickSrvFile` 还在脚本里 ——"
   + "⇒ 导入这条路从屏上消失，而装置之外没人会注意到：另外两颗还亮着）",
   "src/views/ExtView.vue", [
    ['          <button class="ext-btn" @click="pickSrvFile" :disabled="saving"\n'
     + '                  title="选一个之前导出的 JSON —— 会先预演一遍、确认后才真导入；'
     + '导入的服务里 STDIO 那一类一律默认停用（它要跑的命令会逐字列出来）">\n'
     + '            <span v-html="Icons.restore"></span> 导入 JSON\n'
     + '          </button>\n',
     ''],
  ], ["三个动作各接各的处理函数"]],

  ["M133 🔴 屏底那一节 `.srv-sec` 又长回来（连同它那颗节标题 `.cap-h`）—— 用户原话"
   + "「服务导入导出底部的可以删掉了」，而它长回来就是**两处入口、一份状态**（两处各自看着都对）",
   "src/views/ExtView.vue", [
    ['      <div class="ext-sum">',
     '      <section v-if="app.canConfigureExternal" class="srv-sec">\n'
     + '        <h3 class="cap-h">服务 · 导出 / 导入</h3>\n      </section>\n'
     + '      <div class="ext-sum">'],
  ], ["已经撤下", "也一并没了"]],

  /* 🔄 🆕 第四十四批：**M134 换锚，⛔ 不是删掉**。它原来打的是"`_extOverlayEsc` 不管第 4 个
     浮层"—— 本批那颗按钮与浮层整块撤下，那个浮层**没有对象了**（原来是"少关一个"，
     现在是"留着它才叫坏"）。⇒ 坏形状改成**那个 ref 又长回来**：撤下的东西只删不加的话，
     "改回去"重跑全绿（第四十批 B1/B2 的既定纪律），而一个没人打开的 `srvHelpOpen`
     正是"死浮层"的第一块砖。 */
  ["M134 🔴 撤下的「导入 / 导出说明」那个 `srvHelpOpen` **又长回脚本里**（这一批删的是"
   + "一整块浮层，只把按钮删掉、ref 留着就是「死浮层」的第一块砖：下一个人看见它"
   + "会以为浮层还在，只是暂时没人开）",
   "src/views/ExtView.vue", [
    ['const srvFileEl = ref(null)', 'const srvHelpOpen = ref(false)\nconst srvFileEl = ref(null)'],
  ], ["没有 srvHelpOpen"]],

  /* ── 🆕 2026-10-01 第四十四批：「说明」撤下 + 两颗按钮默认隐藏 + 三颗按钮静止态 ────────
     用户原话：「虚线内右上角的导入/导出说明删掉，不需要；然后导出选中与删除选中这两个
     按钮默认隐藏，等勾选时才出现。再就是，三个按钮优化下」。
     🔴 这一批的坏形状**全都"看着正常"**：按钮都在、位置都对、横幅不报错 ——
     只有装置能看出来（第①条尤其：它删掉的是一句"用户点完导出、打开文件才知道"的告知）。 */
  ["M149 🔴 两颗「对勾选集动手」的按钮**改回 `:disabled=「srvPicked.size === 0」`**"
   + "（用户要的是「没勾选时看不见」，改回去就是「看得见但按不动」—— 屏上还是三颗按钮排"
   + "在那儿，只是灰着，谁都说不清这是「坏了」还是「还没勾」)",
   "src/views/ExtView.vue", [
    ['          <button v-if="srvPicked.size" class="ext-btn" @click="exportServers"',
     '          <button class="ext-btn" @click="exportServers" :disabled="srvPicked.size === 0"'],
    ['          <button v-if="srvPicked.size" class="ext-btn danger"',
     '          <button class="ext-btn danger" :disabled="srvPicked.size === 0"'],
  ], ["不是\"看得见但按不动\""]],

  ["M150 🔴 清空勾选集时**不撤防**（那条 `watch` 删掉）—— 「武装 → 取消勾选 → 再勾回来」"
   + "会让「删除选中」**一出现就是确认态**，一次点击删掉 N 个服务（本屏「保存」是整份 PUT、"
   + "撤不回来），而屏上每一步都像是正常的",
   "src/views/ExtView.vue", [
    ['watch(() => srvPicked.value.size, n => { if (!n) disarm() })\n', ''],
  ], ["撤掉两击武装"]],

  ["M151 🔴 `.ext-btn` 那条 `font-weight:400` 删掉（第四十三批把它搬进 15px/**600** 的标题行"
   + "之后，它继承到了 600）—— 三颗按钮比本模块任何一处按钮都重，而「重一点」在屏上说不上"
   + "哪里错，除本装置外没有任何闸门会红",
   "../src/octoever/static/css/agent.css", [
    ['color:var(--c-text-secondary);font-size:13px;font-weight:400;cursor:pointer',
     'color:var(--c-text-secondary);font-size:13px;cursor:pointer'],
  ], ["自己声明 `font-weight:400`"]],

  /* 🔄 第五十六批**换意换锚**：用户「删除按钮**初始状态不要有颜色**，hover 时再显示红色」
     ⇒ 那条静止态规则被**整条删掉**了，坏形状反了过来（把规则**加回来**）。
     ⚠️⚠️ 这是本仓第三次遇到这种"改名/删规则让变异变成空操作"：`--preflight` 只查
     "锚点命中几次"，**查不出**"锚点还在、但它已经不再是坏形状"。 */
  ["M152 🔄🔴 `.ext-btn.danger` 那条**静止态规则加回来**（第四十四批的形状）—— 用户"
   + "「删除按钮**初始状态不要有颜色**，hover 时再显示红色」；加回来之后一屏 N 颗删除键"
   + "**常驻发红**：红成了背景色，真该注意的红（悬停 / 已武装）反而没人看，"
   + "「首击武装」那一下也只剩「一行字变了」",
   "../src/octoever/static/css/agent.css", [
    ['.ext-btn.danger:hover:not(:disabled){background:var(--c-danger-light);border-color:var(--c-danger);color:var(--c-danger-text)}',
     '.ext-btn.danger{color:var(--c-danger-text);border-color:color-mix(in srgb,var(--c-danger) 45%,transparent)}\n'
     + '.ext-btn.danger:hover:not(:disabled){background:var(--c-danger-light);border-color:var(--c-danger);color:var(--c-danger-text)}'],
  ], ["没有静止态规则"]],

  /* ── 🆕 2026-10-01 第四十一批：安全提示搬进「平台开关与现状」卡头右侧 ──────────────
     用户原话：「这句提示能放在对应标题右侧吗？ 平台开关与现状」。
     M135~M141 七条 = ⑦(c) 那 3 条与 (i)-7b 那 3 条新断言的**红**。
     🔴 **M137 / M138 是补的历史欠账，不是本批引入的坑**：⑦(c) 里「仍能独立决策」与
     「那颗按钮真的开浮层」这两条断言（`:1080` / `:1089`）在本批之前**一条红都没有**
     —— 全文件提到 `ext-notice` 的只有一句取值代码，变异清单里从来没有它。
     ⇒ 本批换锚的同时把这两条的红补上。 */
  ["M135 🔴 这段提示**搬回**「标题下面那块横幅」（连同外层一起改成 `.ext-notice`）——"
   + " 屏上看还是那条黄字，只是换了地方，而用户要的恰恰是「它挨着那个标题」；"
   + "⚠️ 这一条打的是 ⑦(c) 那条**直接父元素**判据（与 M125 同一个坑：只判类名在不在是恒真）",
   "src/views/ExtView.vue", [
    ['          <span class="ext-title-note">\n',
     '        </div>\n        <div class="ext-notice">\n'],
    ['查看完整安全说明</button>\n          </span>\n', '查看完整安全说明</button>\n'],
  ], ["**直接父元素**就是那张卡的卡头", "模板里**没有** `ext-notice`"]],

  ["M136 🔴 这个承载元素**改回** `.ext-notice`（撤下那块黄底横幅的类名又长回来）——"
   + " 它在 CSS 里那条规则已经删净 ⇒ 长回来的是一块无样式的裸块，而屏上"
   + "（`.ext-card-title` 的行内 flex）看着还像回事",
   "src/views/ExtView.vue", [
    ['          <span class="ext-title-note">', '          <span class="ext-notice">'],
  ], ["卡头右侧那条安全提示", "模板里**没有** `ext-notice`"]],

  ["M137 🔴 卡头那一行**删掉「一个启用中的能力包」半句**（用户点名的三条留场要求之一）——"
   + " 少掉它，管理员不点浮层就再也决定不了「这个开关按不按」，而屏上只是少了一小截黄字。"
   + " 🔄 2026-10-01：那一行的后半句从「数据出境口径」换成了新的准入条件"
   + "（口径退出准入层，它今天不拦任何东西）—— 本条的**性质一字未变**",
   "src/views/ExtView.vue", [
    ['<strong>先勾选启用、再给它一个启用中的能力包</strong>，内网地址默认全部拒绝。',
     '<strong>先勾选启用</strong>，内网地址默认全部拒绝。'],
  ], ["仍能独立决策"]],

  ["M138 🔴 那颗「查看完整安全说明」**不开浮层**了（只剩一句文案）—— "
   + " 完整原文从此没人看得到，而按钮还在、看着还能点（PRD §1⑧.1 点名的头号「顺手删掉」）",
   "src/views/ExtView.vue", [
    ['<button class="ext-btn" @click="noticeOpen = true">查看完整安全说明</button>',
     '<button class="ext-btn">查看完整安全说明</button>'],
  ], ["那颗按钮真的开浮层"]],

  ["M139 🔴 `agent.css` 里窄屏那条隐藏规则**删掉**（用户拍板「窄屏只留那颗按钮」）——"
   + " 少了它，窄屏下这一行会被那句长文案撑成三四行，而卡头本该是一行",
   "../src/octoever/static/css/agent.css", [
    ['@media (max-width:1080px){.ext-title-note-ico,.ext-title-note-txt{display:none}}\n', ''],
  ], ["窄屏（≤1080px）把这段提示的文字与图标"]],

  ["M140 🔴 `agent.css` 里那条**黄底横幅规则长回来**（`.ext-notice`）—— 源码里已经没人用它了"
   + " ⇒ 它是一条**零消费者**的死规则，而下一个人会以为「那块横幅还在，只是暂时没人用」",
   "../src/octoever/static/css/agent.css", [
    ['.ext-title-note{margin-left:auto;',
     '.ext-notice{display:flex;gap:var(--space-3);align-items:flex-start;padding:11px 15px}\n'
     + '.ext-title-note{margin-left:auto;'],
  ], ["横幅规则**真的删净了"]],

  ["M141 🔴 `.ext-title-note` **不再右对齐**（去掉 `margin-left:auto`）—— 这句黄字于是紧贴"
   + " 标题右边，窄屏被挤成两三行；而所有闸门都绿（pytest 只管取值，不判规则写成什么样）",
   "../src/octoever/static/css/agent.css", [
    ['.ext-title-note{margin-left:auto;display:inline-flex;',
     '.ext-title-note{display:inline-flex;'],
  ], ["那条规则带 **`margin-left:auto`**"]],

  /* ── 🔄 🆕 2026-10-01 第四十三批：虚线框那个区域名**升到独立标题行**（`.ext-srv-title`）
     ─────────────────────────────────────────────────────────────────────────────
     用户原话：「是的，还是需要升到独立标题行」—— 直接翻掉第四十二批那个"并进行首"的
     克制版（`.ext-sum-h`，随本批整条撤下）。
     🔴 **这一组的五条全是第四十二批那五条的换锚，⛔ 不是新写的另一批** ——
     判的都是同一件事（"这块区域叫什么、而且它得是这一行的**第一眼**"），
     只是对象从"摘要行行首的标签"换成了"外框第一行的标题行"。 */

  ["M142 🔴 那个区域名**被改成了别的词**（`服务清单` → `服务列表`）—— 它是这块区域的"
   + "**名字**（已落进 PRD 与用户拍板的记录），改一个字就是另一块区域，而屏上一切正常",
   "src/views/ExtView.vue", [
    ['<span class="ext-srv-title-txt">服务清单</span>',
     '<span class="ext-srv-title-txt">服务列表</span>'],
  ], ["实得「服务列表」"]],

  /* ⚠️ 这条是**位置**判据的那条红：断言若写成"屏上某处有 `ext-srv-title`"，本条会**照样绿**
     （标题行还在框里、屏幕像素级相同，只是它不再是外框的**直接**首子元素）—— 同第四十一批
     ⑦(c)。套一层无名 div 正是 `M122` 已经在用的那个形状。 */
  ["M143 🔴 标题行**被套进一个无名 div**（于是它不再是外框的第一个元素子节点，屏上像素级"
   + "看不出任何差别）—— 它证明 ⑨ 那条判据真的在判**位置**，而不是「类名在不在」",
   "src/views/ExtView.vue", [
    ['      <div class="ext-card-title ext-srv-title">',
     '      <div><div class="ext-card-title ext-srv-title">'],
    ['        </div>\n      </div>\n      <div class="ext-sum">',
     '        </div>\n      </div></div>\n      <div class="ext-sum">'],
  ], ["虚线框里**第一行**就是那块区域的标题行"]],

  ["M144 🔴 `agent.css` 里 `.ext-srv-title` 那条规则**整条删掉**—— 类名还在模板里，但没有规则"
   + " ⇒ 窄屏把按钮组挤出去时**最右边那颗**（导入 JSON）被裁掉，而 pytest 只管取值，"
   + "不判「这条规则在不在」",
   "../src/octoever/static/css/agent.css", [
    ['.ext-srv-title{flex-wrap:wrap}\n', ''],
  ], ["那条规则带 **`flex-wrap:wrap`**"]],

  ["M145 🔴 标题行**丢掉了 `.ext-card-title`**（只剩 `.ext-srv-title`）—— 它掉出 15px/600 那一档、"
   + "和下面那串 13px 灰字糊成一片，而屏上看着「也挺正常」",
   "src/views/ExtView.vue", [
    ['      <div class="ext-card-title ext-srv-title">',
     '      <div class="ext-srv-title">'],
  ], ["那行标题**同时挂着**"]],

  /* 🔴🔴 这两条守的都是**第二份事实源**：这一行的字号 / 字重 / 颜色**全部继承**
     `.ext-card-title`，所以那条规则一个字都不写。抄一遍之后，改卡头那一档时会只改一处
     ⇒ 这一行**静默**不同档，而 build / 结构断言 / 变异**全绿**
     （pytest 的闭集只管"这个值在不在白名单里"，⛔ 它分不出"继承来的"与"自己声明了一遍的"）。 */
  ["M146 🔴 规则里**自己声明了 `font-size:15px`**（本该继承 `.ext-card-title` 那一档）—— 这是"
   + "「第二份事实源」的形状：今天看着一样，改卡头字号的那天这一行会静默不同档，而闸门全绿",
   "../src/octoever/static/css/agent.css", [
    ['.ext-srv-title{flex-wrap:wrap}',
     '.ext-srv-title{flex-wrap:wrap;font-size:15px}'],
  ], ["这三样都是从"]],

  /* 🆕 第四十三批新增：图标那一条。⚠️ 挑的是**位置 + 逐字字形**两件事，
     换成一枚屏上"看着也挺好"的图标就能红 —— 而它坏的是本模块的一键一义。 */
  ["M147 🔴 标题行那枚图标换成 `Icons.nodes`（它已经被正上方那张「平台开关与现状」占了）"
   + "—— 本模块的既定规矩是「同一个字形只能有一个意思」，而屏上只是多了一枚眼熟的图标",
   "src/views/ExtView.vue", [
    ['<span v-html="Icons.service"></span>',
     '<span v-html="Icons.nodes"></span>'],
  ], ["那行标题的**第一个元素**是那枚图标"]],

  /* 🔴 撤下的东西一律配**反向**断言（第四十批 B1/B2 的既定纪律）：只删不加的话，
     把标签塞回 `.ext-sum` 重跑**全绿**，而屏上变成同一块区域挂着两个名字。 */
  ["M148 🔴 第四十二批那个行内标签**又长回 `.ext-sum` 里**了（名字已经在标题行上 ⇒ "
   + "同一块区域挂两个名字，而屏上看着只是多了一句）",
   "src/views/ExtView.vue", [
    ['      <div class="ext-sum">\n',
     '      <div class="ext-sum">\n        <span class="ext-sum-h">服务清单</span>\n'],
  ], ["**没有偷偷回来**"]],

  /* ══ 🆕 2026-10-01 第四十五批：「编辑能力包」弹窗的收纳（M153–M159）══════════
     🔴 这一批最可能的回退形态**不是"删了"而是"搬回去了"**：长说明本来就在仓库里，
     把它从浮层里再抄一份回屏上，任何「这句话存在吗」的断言都照样绿
     ⇒ 守它的判据必须是**搬家断言**（切掉浮层之后那几句话不许再出现，见 ⑥(f)）。
     因此下面这几条的锚点全部落在**位置**上，而不是落在"那句话在不在文件里"。 */

  /* 🔴🔴 最贵的一条：把 ④「可重放」那段再贴回开关下面。屏上"看着更贴心了"，
     `?` 浮层也照旧开着 —— 而密度回到本批开工前的样子。 */
  ["M153 🔴 ④ 那段 145 字的解释**又贴回开关下面**了（浮层里那份还在 ⇒ 屏上「看着更贴心」，"
   + "而密度原样回来；只写「这句话存在吗」的断言对这种回退**恒绿**）",
   "src/components/ExtSkillForm.vue", [
    ['                title="什么样的工具才该打开它" @click="toggleHelp(\'replay\')">?</button>\n            </div>\n',
     '                title="什么样的工具才该打开它" @click="toggleHelp(\'replay\')">?</button>\n            </div>\n'
     + '            <div class="ext-dim">\n'
     + '              🔴 判断标准是<strong>重复执行一次会不会有额外后果</strong>：查询类可以打开，\n'
     + '              写、提交、发消息、扣配额的一律别打开。\n'
     + '            </div>\n'],
  ], ["**恰好一次**"]],

  /* 🔴🔴 `?` 被挪进 `<label>` 里 —— 用户想读说明，**结果把那个开关切了**。
     HTML 里按钮落在 label 内部时，点它的默认行为会先触发 label 的转发。
     ⚠️ 判据按**祖先链**判，⛔ 不是看"按钮前面有没有 label"（那形状看着一模一样）。 */
  ["M154 🔴 ④ 那颗 `?` **被挪进了 `<label>` 里**（点它想读说明 ⇒ 先把「人工确认」那个开关切了，"
   + "而屏上看着一切正常，保存后的行为却变了）",
   "src/components/ExtSkillForm.vue", [
    ['                  <strong>每次调用都要人先点头（人工确认）</strong>\n                </span>\n              </label>\n'
     + '              <button type="button" class="tools-hint-btn"\n'
     + '                title="这个开关到底拦住了什么" @click="toggleHelp(\'approval\')">?</button>\n',
     '                  <strong>每次调用都要人先点头（人工确认）</strong>\n'
     + '                  <button type="button" class="tools-hint-btn"\n'
     + '                    title="这个开关到底拦住了什么" @click="toggleHelp(\'approval\')">?</button>\n'
     + '                </span>\n              </label>\n'],
  ], ["没有一颗 `?` 住在"]],

  /* 🔴🔴 Esc 的层级顺序颠倒：浮层开着时按 Esc 会**把整个编辑弹窗关掉** —— 那份还没保存的
     配置当场丢掉，而用户以为自己只是关掉了一个说明浮层。 */
  ["M155 🔴 Esc **先关弹窗、再关浮层**（顺序颠倒）—— 用户在说明浮层里按 Esc，"
   + "丢掉的是那份**还没保存**的配置，而他以为自己只是关了一个说明浮层",
   "src/components/ExtSkillForm.vue", [
    ['  if (helpKey.value) { helpKey.value = \'\'; return }\n  cancel()',
     '  cancel()\n  if (helpKey.value) { helpKey.value = \'\'; return }'],
  ], ["Esc **先关浮层、再关弹窗**"]],

  /* 🔴 `v-if` 换成 `v-show`：那六段正文**永远留在 DOM 里** —— Ctrl+F 搜得到、读屏读得到。
     屏上「只有点开才看得见」，所以这条只能靠判据（第十批 B1/B2 同形）。
     🔄 第五十一批：浮层没了 ⇒ **换锚到就地说明块身上**（⛔ 不是删掉这条）。 */
  ["M156 🔴 说明块改用 `v-show` **隐藏**（`v-if` ⇒ `v-show`）—— 屏上「只有点开才看得见」，"
   + "但那六段 600 多字的正文**永远留在 DOM 里**：Ctrl+F 搜得到、读屏软件读得到，等于没收起",
   "src/components/ExtSkillForm.vue", [
    ['          <div v-if="helpKey === \'desc\'" ref="noteEl" class="ext-sk-note">',
     '          <div v-show="helpKey === \'desc\'" ref="noteEl" class="ext-sk-note">'],
  ], ["说明都是 `v-if` **挂载**"]],

  /* 🔴 ③ 那块说明被挪进 `.ext-fold-in` —— **组收起时点 `?` 什么都不会出现**（说明被
     `<details>` 一起藏了），而那正是本仓最忌讳的**静默无反应**：用户以为按钮坏了。
     🔄 第五十一批：这条原来守的是"浮层别挂进 `.ext-sk-body`"（`position:fixed`
     的祖先 transform 风险），就地说明块在普通流里没有那个风险 ⇒ **换意**成这条。
     两处编辑：整块说明从 `<details>` 前面删掉，插到 `.ext-fold-in` 的开头。 */
  ["M157 🔴 ③ 那块说明**被挪进 `.ext-fold-in` 里**了 —— 组收起时点那颗 `?`，屏上什么都"
   + "不出现（说明被 `<details>` 一起藏了），而用户以为按钮坏了",
   "src/components/ExtSkillForm.vue", [
    ['          <div v-if="helpKey === \'rules\'" ref="noteEl" class="ext-sk-note">\n'
     + '            每行一个参数。<strong>允许域名留空 = 不限制域名</strong>（不是"什么都不许"）；\n'
     + '            内网 / 环回地址由<strong>工具行的「URL 类入参」</strong>那道的白名单单独把守，\n'
     + '            与本表取并集（两边都只能收紧）。\n'
     + '          </div>\n', ''],
    ['            <div class="ext-fold-in">\n',
     '            <div class="ext-fold-in">\n'
     + '              <div v-if="helpKey === \'rules\'" ref="noteEl" class="ext-sk-note">\n'
     + '                每行一个参数。<strong>允许域名留空 = 不限制域名</strong>（不是"什么都不许"）；\n'
     + '                内网 / 环回地址由<strong>工具行的「URL 类入参」</strong>那道的白名单单独把守，\n'
     + '                与本表取并集（两边都只能收紧）。\n'
     + '              </div>\n'],
  ], ["不在 `<details>` 里"]],

  /* 🔴 ② 那颗 `?` 被删掉。它守的是"六处说明六个入口"——少一颗，那一组的长说明就成了
     **只能靠猜**（屏上什么都没有了）。 */
  ["M158 🔴 ② 那颗 `?` 被删掉（那一组的 76 字说明于是**屏上和浮层里都没有了**）—— "
   + "判据只数「有没有按钮」、不数「几颗」的话，这条恒绿",
   "src/components/ExtSkillForm.vue", [
    ['          <div class="ext-sk-gtitle">给模型的说明 <button type="button" class="tools-hint-btn"\n'
     + '            title="这段说明该怎么写" @click="toggleHelp(\'desc\')">?</button></div>',
     '          <div class="ext-sk-gtitle">给模型的说明</div>'],
  ], ["六颗 `?` 触发器都在"]],

  /* 🔴 「图标」输入框**长回来**了 —— 第四十五批刚按用户拍板撤掉的假字段
     （`skill.icon` 全平台零消费）。用户看不到效果、只看到多一格。 */
  ["M159 🔴 「图标」那个**假字段输入框又长回来了**（`skill.icon` 全平台零消费："
   + "管理员填进去的值没有任何地方会显示）",
   "src/components/ExtSkillForm.vue", [
    ['          </div>\n          <div v-if="isNew" class="ext-dim" style="margin-top:5px">',
     '            <div class="ext-field">\n              <label>图标</label>\n'
     + '              <input v-model="form.icon" placeholder="如 doc">\n            </div>\n'
     + '          </div>\n          <div v-if="isNew" class="ext-dim" style="margin-top:5px">'],
  ], ["「图标」输入框**不在屏上**"]],

  /* 🔴 `icon` 这个键从 `buildSkill()` 里**连根删掉**（撤框时最容易一起删的东西）——
     本表单是"逐字段重建"，漏一个键就是**每保存一次把库里已有的 icon 静默清空**，
     而保存提示是绿的、探针照旧通过。⚠️ 判据必须两条方向都有：只说"框没了"的断言
     对这条回退**恒绿**。 */
  ["M160 🔴 撤框时**把 `icon` 这个键一起删了**（`buildSkill()` 不再带回）—— 表单是逐字段重建，"
   + "漏一个键 = 每保存一次把库里已有的 icon 静默清空，而提示是绿的、探针照旧通过",
   "src/components/ExtSkillForm.vue", [
    ['    icon: form.value.icon.trim(),\n', ''],
  ], ["但 `icon` 这个键**照旧往返**"]],

  /* ══ 🆕 2026-10-01 第五十一批：`?` 说明从浮层改回**就地展开**（M177–M182）══════
     🔴 这一批的判断分两簇，缺一簇就会漏掉一半的回退方向：
       · **就地那一块本身**（六块、`v-if` 挂载、只有一层遮罩、六句恰好一次）
         —— 守的是"抄回屏上 / 搬丢了 / 又包一层遮罩"；
       · **开关与落点**（是 toggle / ③那块不在 `<details>` 里 / 展开时自己滚进视野 /
         ⑤⑥ 两块不复述屏上结论）—— 守的是"点了没反应 / 关不掉 / 内容重复"。
     ⚠️ 这几条的锚点全部落在**位置**上，⛔ 不是"那句话在不在文件里"（它本来就在）。 */

  /* 🔴🔴 最贵的一条：把 ⑤ 说明块里那句**屏上已有的结论**抄回去。屏上"看着更完整了"，
     而同一个意思在屏幕上说了两遍、读起来像写重了 —— 这正是原来那条"逐字搬"纪律的产物
     （两处同屏之后纪律升级成「每个意思只有一处」）。 */
  ["M177 🔴 ⑤ 说明块里**又抄回**了屏上那句「不是脱敏保证」—— 同一个意思在屏幕上说了两遍，"
   + "读起来像写重了；只判「这句话存在吗」的断言对这种回退**恒绿**",
   "src/components/ExtSkillForm.vue", [
    ['            降低敏感信息进入模型上下文的<strong>概率</strong>（模式表是有限的，别的东西一概不管）。',
     '            ⚠️ 尽力而为，<strong>不是脱敏保证</strong>；降低敏感信息进入模型上下文的'
     + '<strong>概率</strong>（模式表是有限的，别的东西一概不管）。'],
  ], ["说明块**不复述**屏上那句结论"]],

  /* 🔴 `toggleHelp` 退化成"只置位" —— 屏上既没有遮罩可点、也没有 ✕，用户点第二下
     **没有任何反应**，而唯一的关法 Esc 再按一次就是 `cancel()`（丢掉还没保存的配置）。 */
  ["M178 🔴 `toggleHelp` **退化成只置位**（`helpKey.value = k`）—— 说明再也关不掉："
   + "屏上既没有遮罩可点、也没有 ✕，而唯一的关法 Esc 再按一次就是「丢掉这份还没保存的配置」",
   "src/components/ExtSkillForm.vue", [
    ['const toggleHelp = (k) => { helpKey.value = helpKey.value === k ? \'\' : k }',
     'const toggleHelp = (k) => { helpKey.value = k }'],
  ], ["是 **toggle**"]],

  /* 🔴 六颗里的某一颗**绕开那条 toggle**（直接写 `helpKey = 'replay'`）—— 那一颗点下去
     就再也关不掉，而屏上无任何异常（另一颗照常工作，用户只会觉得"这颗有点怪"）。 */
  ["M179 🔴 ④ 那颗 `?` **绕开 `toggleHelp` 直接置位**（`@click=\"helpKey = 'replay'\"`）——"
   + "那一颗点下去就再也关不掉，而屏上无任何异常",
   "src/components/ExtSkillForm.vue", [
    ['                title="什么样的工具才该打开它" @click="toggleHelp(\'replay\')">?</button>',
     '                title="什么样的工具才该打开它" @click="helpKey = \'replay\'">?</button>'],
  ], ["**都**走那条 toggle"]],

  /* 🔴 给说明块**外面再包一层 `.ext-sk-mask`**（= 把遮罩加回来）—— 屏上照样正常
     （说明照旧看得见），唯一能判的痕迹就是"本弹窗又多了第二层遮罩"。 */
  ["M180 🔴 某块说明外面**又包回一层 `.ext-sk-mask`**（把遮罩加回来）—— 屏上照样正常、"
   + "说明照旧看得见，唯一能判的痕迹就是本弹窗又多了第二层遮罩",
   "src/components/ExtSkillForm.vue", [
    ['          <div v-if="helpKey === \'post\'" ref="noteEl" class="ext-sk-note">',
     '          <div v-if="helpKey === \'post\'" class="ext-sk-mask">\n'
     + '          <div ref="noteEl" class="ext-sk-note">'],
    ['              （号码被标签切碎时先脱敏匹配不到）。\n            </div>\n          </div>\n',
     '              （号码被标签切碎时先脱敏匹配不到）。\n            </div>\n          </div>\n          </div>\n'],
  ], ["只有自己那一层"]],

  /* 🔴 `block:'nearest'` 改成 `'start'` —— 展开说明会把**整个弹窗跳一下**
     （用户点的是那一颗 `?`，屏幕却整体跳走了）。 */
  ["M181 🔴 `scrollIntoView` 的 `block` 从 `'nearest'` 改成 `'start'` —— 已经在视野里的"
   + "那一块也会让**整个弹窗跳一下**（用户点一颗 `?`，屏幕整体跳走）",
   "src/components/ExtSkillForm.vue", [
    ["scrollIntoView({ block: 'nearest' })", "scrollIntoView({ block: 'start' })"],
  ], ["自己滚进视野"]],

  /* 🔴 某一块的 `class="ext-sk-note"` **改名** —— 那一颗 `?` 点下去屏幕上一片空白
     （`v-if` 照旧成立，但它已经不再匹配那条显示规则）。 */
  ["M182 🔴 ⑥ 那块说明的 `class=\"ext-sk-note\"` **改名** —— 那一颗 `?` 点下去屏幕上"
   + "一片空白（`v-if` 照旧成立，而它已经不匹配那条显示规则了）",
   "src/components/ExtSkillForm.vue", [
    ['          <div v-if="helpKey === \'run\'" ref="noteEl" class="ext-sk-note">',
     '          <div v-if="helpKey === \'run\'" ref="noteEl" class="ext-sk-note-x">'],
  ], ["找到六块就地说明"]],

  /* ══ 🆕 2026-10-01 第四十六批：③「入参规矩」整组折叠 + ① 的 ID 说明（M161–M166）══
     🔴 这一批的回退形态**不是"删了"而是"摊开"**：把 `open` 加上、或把 `<details>` 换成
     `<div>` —— 两种写法**屏上都是正常的**（内容照旧全在），差别只在密度。
     所以锚点全部落在 **`details` 这个标签本身 + 不写 `open` + `summary` 的状态行**上，
     ⛔ 不是落在"那段文字还在不在文件里"（它永远在）。 */

  /* 🔴 加上 `open` ⇒ 内容常显，密度一个字节都没省，而屏上看着「这一组也有折叠」。 */
  ["M161 🔴 ③ 的折叠**加了 `open`**（默认展开）—— 内容照旧常显、密度一个字节都没省，"
   + "而屏上看着「这一组也有折叠」",
   "src/components/ExtSkillForm.vue", [
    ['          <details class="ext-fold" style="margin-top:0;border-top:none">\n',
     '          <details class="ext-fold" style="margin-top:0;border-top:none" open>\n'],
  ], ["折叠**默认收起**"]],

  /* 🔴 折叠壳**换成 `<div>`** ⇒ 内容回到平铺。这是"撤掉收纳"最可能的手形：
     只删一层标签，一个字的文案都不用动，而观感就是「密度又回来了」。 */
  ["M162 🔴 折叠壳**被换成了 `<div>`**（`<details>` ⇒ `div`）—— 收纳当场失效、内容回到平铺，"
   + "而 CSS 那三条子选择器（`.ext-fold>summary`）也跟着**静默不匹配**",
   "src/components/ExtSkillForm.vue", [
    ['          <details class="ext-fold" style="margin-top:0;border-top:none">\n',
     '          <div class="ext-fold" style="margin-top:0;border-top:none">\n'],
    ['          </details>\n        </div>\n', '          </div>\n        </div>\n'],
  ], ["整组折进**一枚真"]],

  /* 🔴 summary 的状态行**写死** ⇒ 收起态再也分不出「没配」与「配了 5 条」。 */
  ["M163 🔴 `<summary>` 的状态行**写死**（`{{ ruleState }}` ⇒ 一个常量串）—— 收起态再也"
   + "分不出「没配任何规矩」与「配了 5 条参数」，而这两件事的后果差得很远"
   + "（没配 = 这个工具的参数不设限）",
   "src/components/ExtSkillForm.vue", [
    ['              <span class="ext-dim">{{ ruleState }}</span>\n',
     '              <span class="ext-dim">参数规矩</span>\n'],
  ], ["自己交代状态"]],

  /* 🔴🔴 那颗 `?` 丢掉 `.prevent` ⇒ 用户想读说明，**结果把这一组折回去了**。 */
  ["M164 🔴 ③ 那颗 `?` **丢掉 `.prevent`**（它住在 `<summary>` 里）—— `<summary>` 的默认动作"
   + "不看 target：用户想读说明，结果把这一组折回去了，而屏上一切正常",
   "src/components/ExtSkillForm.vue", [
    ['                title="这几条规矩是怎么起作用的" @click.prevent.stop="toggleHelp(\'rules\')">?</button>\n',
     '                title="这几条规矩是怎么起作用的" @click.stop="toggleHelp(\'rules\')">?</button>\n'],
  ], ["prevent=false"]],

  /* 🔴 那句说明**去掉 `v-if`（恒显）** ⇒ 新建档（最常见的路径）也常显一句既不准、
     又是纯噪声的话。 */
  ["M165 🔴 ID 那句说明**去掉 `v-if`（恒显）**—— 新建档那一格还能改，这句既不准、"
   + "又是纯噪声，而新建正是最常见的路径",
   "src/components/ExtSkillForm.vue", [
    ['              <div v-if="!isNew" class="ext-dim" style="margin-top:4px">\n',
     '              <div class="ext-dim" style="margin-top:4px">\n'],
  ], ["但那句是"]],

  /* 🔴 整句**删掉** ⇒ 回到第四十五批之前：一个点不动又不解释的输入框。 */
  ["M166 🔴 ID 那句说明**整句删掉** —— 回到第四十五批之前：管理员看到一个"
   + "**点不动又不解释**的输入框（那一批自己点名的「解释预算分配反了」原样回来）",
   "src/components/ExtSkillForm.vue", [
    ['              <div v-if="!isNew" class="ext-dim" style="margin-top:4px">\n'
     + '                🔴 保存后不可改 —— 它被拼进工具名 <code>mcp__服务__包</code>，\n'
     + '                而那个名字是缓存键 / 审计文本 / 成本归属共用的同一把钥匙，\n'
     + '                改它等于换了一个工具，不是"重命名"。\n'
     + '              </div>\n', ''],
  ], ["编辑档下把"]],

  /* ══ 🆕 2026-10-01 第四十七/四十八批：① 的那句规矩（M167–M170）════════════════════
     回退形态有四种，各给一条：**门摘掉**（退回恒显）、**门写反**（最可能的错法）、
     **塞回 label**（label 一长就折行 ⇒ 输入框又被推下去）、**挪到输入框之前**。
     ⚠️ 四条各自只红一条断言 —— 甲/乙/丙分守三件事，不是重复。 */

  /* 🔴 **门摘掉（恒显）** ⇒ 编辑档那两句同时出现（"保存后不可改"当场重复一遍）。
     屏上看着很正常：这句**本来就在屏上**。 */
  ["M167 🔴 ① 格式规矩的 `v-if=\"isNew\"` **摘掉**（恒显）—— 编辑档里它的「保存后不可改」"
   + "与正下方那段说明当场重复一遍，而屏上看着只是「多了一行小字」",
   "src/components/ExtSkillForm.vue", [
    ['              <div v-if="isNew" class="ext-dim" style="margin-top:4px">\n'
     + '                字母/数字/下划线/点/连字符，1-64 位；保存后不可改\n',
     '              <div class="ext-dim" style="margin-top:4px">\n'
     + '                字母/数字/下划线/点/连字符，1-64 位；保存后不可改\n'],
  ], ["那句格式规矩住在一个"]],

  /* 🔴🔴 **门写反（`!isNew`）** —— 最可能的错法，而**两支在屏上看着都正常**：
     该看到规则的新建档（也是唯一会打字的档）看不到，编辑档却对着灰框读格式说明。 */
  ["M168 🔴🔴 ① 格式规矩的门**写反**（`v-if=\"isNew\"` ⇒ `v-if=\"!isNew\"`）—— 规矩全反："
   + "唯一会打字的**新建档**反而看不到那条格式规则（打错了吃 400 而屏上没提过），"
   + "编辑档却对着一个灰框读「1-64 位」",
   "src/components/ExtSkillForm.vue", [
    ['              <div v-if="isNew" class="ext-dim" style="margin-top:4px">\n'
     + '                字母/数字/下划线/点/连字符，1-64 位；保存后不可改\n',
     '              <div v-if="!isNew" class="ext-dim" style="margin-top:4px">\n'
     + '                字母/数字/下划线/点/连字符，1-64 位；保存后不可改\n'],
  ], ["那句格式规矩住在一个"]],

  /* 🔴🔴 **塞回 `label`** —— 第四十七批就是那么写的，而它**真机上就是坏的**：
     label 折成两行 ⇒ 这一格的输入框比旁边两格低 21px。⛔ 这条是本批最值钱的变异。 */
  ["M169 🔴🔴 ① 那句规矩**塞回 `label`**（`<label>能力包 ID</label>` ⇒ 带上整段括注）—— "
   + "第四十七批就是那么写的，而它真机上是坏的：label 折成两行（42px），"
   + "把这一格的输入框比旁边两格推低 **21px 整整一行**，而屏上看着只是「标签长了一点」",
   "src/components/ExtSkillForm.vue", [
    ['              <label>能力包 ID</label>\n',
     '              <label>能力包 ID（字母/数字/下划线/点/连字符，1-64 位；保存后不可改）</label>\n'],
  ], ["自己就只有名字"]],

  /* 🔴 **挪到 `<input>` 之前** —— 同样是"把输入框推下去一整行"，而屏上看着只是
     「说明放在上面」、很像有意为之（判据乙专守这件事）。 */
  ["M170 🔴 ① 那句规矩**挪到 `<input>` 之前**（同父、下标更小）—— `.ext-field` 是纵向 "
   + "flex，这一挪输入框当场又被推下去一整行，而屏上看着只是「说明放在上面」",
   "src/components/ExtSkillForm.vue", [
    ['              <input v-model="form.id" class="mono" :disabled="!isNew"\n'
     + '                     :placeholder="isNew ? \'如 law_search\' : \'\'">\n'
     + '              <!-- 🆕 第四十八批：**新建档的格式规矩**（从上面 label 里搬下来的整段，一字未改）\n'
     + '                   —— 与下面编辑档那句**同一个形状**（`.ext-dim` + 门 + 在输入框之后），\n'
     + '                   两档终于对称：短标签 + 一句说明。 -->\n'
     + '              <div v-if="isNew" class="ext-dim" style="margin-top:4px">\n'
     + '                字母/数字/下划线/点/连字符，1-64 位；保存后不可改\n'
     + '              </div>\n',
     '              <!-- 🆕 第四十八批：**新建档的格式规矩**（从上面 label 里搬下来的整段，一字未改）\n'
     + '                   —— 与下面编辑档那句**同一个形状**（`.ext-dim` + 门 + 在输入框之后），\n'
     + '                   两档终于对称：短标签 + 一句说明。 -->\n'
     + '              <div v-if="isNew" class="ext-dim" style="margin-top:4px">\n'
     + '                字母/数字/下划线/点/连字符，1-64 位；保存后不可改\n'
     + '              </div>\n'
     + '              <input v-model="form.id" class="mono" :disabled="!isNew"\n'
     + '                     :placeholder="isNew ? \'如 law_search\' : \'\'">\n'],
  ], ["在**能力包 ID 那个"]],

  /* ══ 🆕 2026-10-01 第五十批：④ 那两个开关名的字号 + 下拉里的数字（M171–M176）════
     🔴 这一批的坏形状**全都长得像修好了**：CSS 那条规则还在、模板里那两层 div 也还在，
     只是**互不匹配**（或者规则被拼错一个字母）⇒ 字号静默回到 16px，
     而结构断言 / build / SSR 三家照旧全绿。⛔ 所以下面这几条一条都不能少。 */

  /* 🔴 规则**整条删掉**：类名还挂在模板上，没有任何规则命中它。 */
  ["M171 🔴 `agent.css` 里 `.ext-field>.ext-inline>label` 那条规则**整条删掉**—— "
   + "类名照旧挂在模板上、看着像修了，而两行名字静默回到 16px/700（同屏标签是 12px）",
   "../src/octoever/static/css/agent.css", [
    ['.ext-field>.ext-inline>label{font-size:13px;color:var(--c-text-secondary)}\n', '\n'],
  ], ["命中「`.ext-field > .ext-inline > label`」这个形状的规则"]],

  /* 🔴 **类名拼错一个字母**：规则还在、注释还在、diff 看着像改了，实际**一条都不命中**。
     与 M171 是**两种**坏：那条是"没写"，这条是"写了但写错了"。 */
  ["M172 🔴 `agent.css` 那条规则的类名**拼错一个字母**（`.ext-inline` ⇒ `.ext-inlin`）—— "
   + "规则还在、注释还在，diff 看着像改过，实际一条都不命中 ⇒ 两行名字静默回到 16px",
   "../src/octoever/static/css/agent.css", [
    ['.ext-field>.ext-inline>label{font-size:13px;color:var(--c-text-secondary)}\n',
     '.ext-field>.ext-inlin>label{font-size:13px;color:var(--c-text-secondary)}\n'],
  ], ["命中「`.ext-field > .ext-inline > label`」这个形状的规则"]],

  /* 🔴🔴 **CSS 与模板不同形**：把那一格的 `.ext-inline` 包装去掉
     （`label` 于是回到 `.ext-field` 的**直系**子节点）。屏上**像素级几乎一样**、
     规则也还在（甲照旧绿）—— 但 `.ext-field>.ext-inline>label` 不再命中，
     字号回到 16px。这条正是"两半缺一不可"的证明，⛔ 也是本批最容易发生的回退
     （有人觉得那层 div 多余，顺手删掉）。 */
  ["M173 🔴🔴 ④ 那一格的 `.ext-inline` 包装**被去掉**（`<div class=\"ext-field\"> > <div> > <label>`）"
   + "—— CSS 那条规则还在（另一半照旧绿），但**子选择器不再命中** ⇒ 字号静默回到 16px；"
   + "而屏上像素级几乎一样、构建全绿",
   "src/components/ExtSkillForm.vue", [
    ['          <div class="ext-field">\n'
     + '            <div class="ext-inline">\n'
     + '              <label>\n'
     + '                <span class="ext-inline">\n'
     + '                  <label class="ext-toggle">\n'
     + '                    <input type="checkbox" v-model="form.needs_approval"><span></span>\n'
     + '                  </label>\n'
     + '                  <strong>每次调用都要人先点头（人工确认）</strong>\n'
     + '                </span>\n'
     + '              </label>\n',
     '          <div class="ext-field">\n'
     + '            <div>\n'
     + '              <label>\n'
     + '                <span class="ext-inline">\n'
     + '                  <label class="ext-toggle">\n'
     + '                    <input type="checkbox" v-model="form.needs_approval"><span></span>\n'
     + '                  </label>\n'
     + '                  <strong>每次调用都要人先点头（人工确认）</strong>\n'
     + '                </span>\n'
     + '              </label>\n'],
  ], ["就是「`.ext-field > .ext-inline > label`」这个形状"]],

  /* 🔴 **加粗没了**：`<strong>` ⇒ `<span>`。字号那两条**照旧全绿**（规则挂在 `label` 上，
     与里面是什么标签无关）—— 这两行于是从"开关名"掉成一行普通小字。 */
  ["M174 🔴 ④ 那两行的名字 `<strong>` ⇒ `<span>` —— 字号那两条照旧全绿（规则挂在"
   + "`label` 上），而加粗没了：这两行从「开关名」掉成一行普通小字，与旁边的说明分不开",
   "src/components/ExtSkillForm.vue", [
    ['                  <strong>每次调用都要人先点头（人工确认）</strong>\n',
     '                  <span>每次调用都要人先点头（人工确认）</span>\n'],
    ['                  <strong>失败可自动重试、被打断可重放（可重放）</strong>\n',
     '                  <span>失败可自动重试、被打断可重放（可重放）</span>\n'],
  ], ["名字仍然是 `<strong>`"]],

  /* 🔴🔴 **本批那个 bug 本身**（用户报障的形状）：`sv.tools` 是归一化之后的**数组**，
     `Object.keys(数组)` 给它的是 `["0","1","2",…]` **下标字符串** ⇒ 「封装的远端工具」
     下拉里是一串数字。⚠️ 两个入口各一处、**只改一处等于只修好一半**。 */
  ["M175 🔴🔴 `newSkill()` 退回 `Object.keys(sv.tools || {})` —— 「封装的远端工具」下拉里"
   + "又变成 `0 / 1 / 2 …`（`Object.keys(数组)` 给的是下标）。⚠️ `\"3\"` 是**合法**的 tool 名"
   + "（后端正则只要求字母数字）⇒ 保存 200、提示是绿的，而这个包在 `loader.py` 里"
   + "撞上 `tool not in by_remote`、**永远装配不上**、界面上挂着「孤儿」",
   "src/views/ExtView.vue", [
    ['  const toolNames = (sv.tools || []).map(t => t.name).filter(Boolean)\n',
     '  const toolNames = Object.keys(sv.tools || {})\n'],
  ], ["两个入口"]],

  /* 🔴🔴 **只改一处**：编辑入口退回旧写法。新建那条照旧绿 ⇒ 这条专门证明
     "两个入口"那条判据不是把同一个字符串数了两遍。 */
  ["M176 🔴🔴 `editSkill()` 退回 `Object.keys(sv.tools || {})`（只改一处 = 只修好一半）—— "
   + "从「编辑能力包」进去，下拉里照旧是一串数字；而新建那条判据照旧全绿",
   "src/views/ExtView.vue", [
    ['  skEdit.value = { sid, url: sv.url, tools: (sv.tools || []).map(t => t.name).filter(Boolean),\n',
     '  skEdit.value = { sid, url: sv.url, tools: Object.keys(sv.tools || {}),\n'],
  ], ["新建 / 编辑**两个入口**都把 `sv.tools` 的 `name` 交给弹窗"]],

  /* ══ 🆕 2026-10-01 第五十二批：凭据行「删除即写库」+ 图标按钮填色（M183–M190；
        🔄 第五十四批给「能力包行填色」补了另一半 ⇒ M196 也挂在这一族）══════
     🔴 这一批最贵的两条都不是"看不看得见"：① 那一行**还在不在载荷里**（摘掉 = 保留）；
     ② `del` 这个标记是在发请求**之前**还是之后置的（反了 = 后端按"设置"处理 ⇒ 什么都没删）。
     两条在屏上都**没有任何异常**，只有刷新（①）或看库里（②）才发现。 */

  /* 🔴 行尾那颗退回旧的开关写法：只置一个待删标记 ⇒ 屏上只多一道删除线，什么都没发生
     （这正是用户这次报障的形状）。 */
  ["M183 🔴 凭据行尾那颗退回 `@click=\"h.del = !h.del\"` —— 点下去只置一个待删标记、"
   + "屏上只多一道删除线，**什么都没删**（用户原话：「为啥删除只是里面加一点删除线，"
   + "而不是直接删掉呢」）",
   "src/views/ExtView.vue", [
    ['                        @click="delCred(s, hi, si)" :disabled="saving"',
     '                        @click="h.del = !h.del" :disabled="saving"'],
  ], ["点下去走", "没有** `h.del = !h.del`"]],

  /* 🔴🔴 **本批第二贵的一条**：`row.del = true` 挪到 `await save(` **之后** ——
     这一发 PUT 里那一行还是"正常值"，后端按"设置"处理 ⇒ **一个字节都没删掉**，
     而屏上看起来一切正常（`save()` 成功、提示是绿的）。 */
  ["M184 🔴🔴 `row.del = true` 挪到 `await save(` **之后** —— 发请求时那一行还是正常值，"
   + "后端按「设置」处理 ⇒ **什么都没删掉**；而保存返回 200、提示是绿的、屏上一切正常",
   "src/views/ExtView.vue", [
    ["  row.del = true\n  const ok = await save(null, '● 已删除这一项并保存，下一次问答即生效')\n",
     "  const ok = await save(null, '● 已删除这一项并保存，下一次问答即生效')\n  row.del = true\n"],
  ], ["落在 `await save(` **之前**"]],

  /* 🔴 失败不回滚：写失败（含整份 PUT 被后端 400）之后屏幕说"删了"、库里还在 ——
     正是用户为「移除」报过的那个现象。 */
  ["M185 🔴 `delCred` 丢掉失败回滚（`if (!ok) row.del = false`）—— 写失败时行**不回屏上**，"
   + "于是屏幕说「删了」、库里还在（画面与库里必须永远一致）",
   "src/views/ExtView.vue", [
    ["  if (!ok) row.del = false                 // 写失败 ⇒ 行**回到屏上**（画面与库里永远一致）\n", ""],
  ], ["放回屏上"]],

  /* 🔴 空 key 那一条短路整个删掉：对一行刚从库里读回来的、`k` 被清空的空行发一发整份 PUT
     —— 删不掉任何东西，却顺手把这屏上**别的**还没保存的草稿改动一起落库。 */
  ["M186 🔴 `delCred` 里「空 key 只从草稿里拿掉」那条短路**整个删掉** —— 那一行没有任何"
   + "可删的东西，却会白写一发整份配置（连带把这屏上其它还没保存的草稿改动一起落库）",
   "src/views/ExtView.vue", [
    ["  if (!(row.k || '').trim()) { rows.splice(hi, 1); return }\n", ""],
  ], ["只从草稿里拿掉"]],

  /* 🔄 第五十四批**换意+换锚**：这一条原来守的是"退回空心"，用户把范围订正了 ⇒ 现在
     守的是**反面**：把「编辑」填上色。⛔ 别把它删掉当成"用户改主意了"—— 旧锚点
     （`ext-btn primary`）现在与新代码逐字相同，留着就是一条**空操作**变异。 */
  ["M187 🔴 能力包行的「编辑」被**填上主色**（`ext-btn` ⇒ `ext-btn primary`）—— 红/蓝实心"
   + "在本屏只留给**武装态**；这两颗两旁就是徽标/开关/文字，本来就在，"
   + "填色只是把这一行弄花",
   "src/views/ExtView.vue", [
    ['                    <button class="ext-btn" @click="editSkill(s.id, sk)" title="编辑这个能力包">',
     '                    <button class="ext-btn primary" @click="editSkill(s.id, sk)" title="编辑这个能力包">'],
  ], ["不填色"]],

  /* 🆕🔴 另一半：把**删除**那颗改成**常驻红实心**（编辑留空心）—— 它守的是 (e) 的第二条
     断言，而且是最容易"顺手统一"的一颗：删除**看起来**就该是红的。真实代价是它把
     「已武装」（`.arm-on` 也是红实心）这个唯一的状态变化盖掉 —— 首击之后那颗按钮
     与平时长得一模一样，用户以为没点着、再点一下才是真删。 */
  ["M196 🔴 能力包行的删除被改成**常驻填红**（`ext-btn danger` ⇒ `ext-btn danger-solid`）"
   + "—— 它平时是灰空心、悬停填浅红底、**首击才变红实心**；常驻实心之后武装态与平时"
   + "长得几乎一样（只差字），用户以为没点着、再点一下才是真删",
   "src/views/ExtView.vue", [
    ['                    <button class="ext-btn danger" :class="armed === \'skill:\' + s.id + \':\' + sk.id ? \'arm-on\' : \'\'"',
     '                    <button class="ext-btn danger-solid" :class="armed === \'skill:\' + s.id + \':\' + sk.id ? \'arm-on\' : \'\'"'],
  ], ["不填色"]],

  /* 🆕🔴 第五十五批的两半（用户：「删除按键的 hover 颜色**至少是红色**吧，调度里面
     **所有的**删除按钮都是」）：一颗**丢掉 `danger`** ⇒ 悬停走 `.ext-btn:hover` 那条
     主色蓝。⚠️ 两半都要，⛔ 不能只留一颗 —— "所有的"正是这一批的正面要求
     （同 M193/M194 那条先例：证明判据不止管某一颗）。 */
  ["M197 🔴 能力包行那颗删除**丢掉 `danger`**（退回光秃秃的 `ext-btn`）—— 悬停变"
   + "**主色蓝**（`.ext-btn:hover:not(:disabled)`）：一颗删除键悬停泛蓝，而它旁边那颗"
   + "「编辑」也泛蓝 —— 两件事看起来一模一样（第五十六批之后静止态本来就一样，"
   + "**悬停是唯一还区分得开的那一刻**，丢掉 `danger` 就等于把它删了）",
   "src/views/ExtView.vue", [
    ['                    <button class="ext-btn danger" :class="armed === \'skill:\' + s.id + \':\' + sk.id ? \'arm-on\' : \'\'"',
     '                    <button class="ext-btn" :class="armed === \'skill:\' + s.id + \':\' + sk.id ? \'arm-on\' : \'\'"'],
  ], ["每一颗删除键都要带危险色"]],

  /* 🔴 另一半：**凭据行尾**那颗丢掉 `danger`（它这一批刚从 `danger-solid` 换过来）。 */
  ["M198 🔴 凭据行尾那颗**丢掉 `danger`**（`ext-btn danger` ⇒ `ext-btn`）—— 本屏四颗删除键"
   + "里唯一一颗坐在**一排输入框**右边、最容易看不出是个按钮的，退回空心灰之后"
   + "悬停也只泛主色蓝",
   "src/views/ExtView.vue", [
    ['                <button class="ext-btn danger" :class="armed === credKey(si, hi) ? \'arm-on\' : \'\'"',
     '                <button class="ext-btn" :class="armed === credKey(si, hi) ? \'arm-on\' : \'\'"'],
  ], ["带危险色"]],

  /* 🔴 实心底用错 token：`--c-danger` 配 `--c-on-accent` 只有 3.76:1 —— 图标（3:1）勉强过，
     而删除中那颗按钮上写的是**文字**（「删除中…」）⇒ 不达 AA。 */
  ["M188 🔴 `.ext-btn.danger-solid` 的底改回 `--c-danger` —— 实心底上那句「删除中…」"
   + "只有 3.76:1（浅色主题**不达 AA**）；⚠️ 单看图标是过的（非文字 3:1）⇒ 这个坏形状"
   + "在**没有文字**的那颗按钮上完全看不出来",
   "../src/octoever/static/css/agent.css", [
    ['.ext-btn.danger-solid{background:var(--c-danger-text);border-color:var(--c-danger-text);color:var(--c-on-accent)}',
     '.ext-btn.danger-solid{background:var(--c-danger);border-color:var(--c-danger);color:var(--c-on-accent)}'],
  ], ["底是 `--c-danger-text`"]],

  /* 🆕🔄 第五十六批：静止态撤掉之后，**悬停那一下成了这四颗删除键唯一的危险信号**
     （另一处是 `.arm-on`）⇒ 它自己也必须有红。这条守的是 (g) 里新加的那半条；
     另一半（"静止态规则不存在"）由 M152 守。 */
  ["M199 🔴 `.ext-btn.danger:hover:not(:disabled)` 的**红底整条丢掉**（只剩描边变色）—— "
   + "第五十六批把静止色撤掉之后，悬停是这几颗删除键**唯一**的危险信号；丢了它，"
   + "鼠标压上去只是边框换了个颜色，用户再也看不到「这一下要删东西」",
   "../src/octoever/static/css/agent.css", [
    ['.ext-btn.danger:hover:not(:disabled){background:var(--c-danger-light);border-color:var(--c-danger);color:var(--c-danger-text)}',
     '.ext-btn.danger:hover:not(:disabled){border-color:var(--c-danger)}'],
  ], ["悬停才填红底"]],

  /* 🔴 `.ext-hrow.del` 把删除线加回来：读起来是"这行字被划掉了"，而这一刻它**还在库里** ——
     划掉的字与正在写库的行是两件事（这一批改的就是这个）。 */
  ["M189 🔴 `.ext-hrow.del` 把 `text-decoration:line-through` 加回来 —— 那一行此刻**还在库里**"
   + "（真正消失要等那一发 PUT 回来），而划一道线读起来是「这行字被划掉了」",
   "../src/octoever/static/css/agent.css", [
    ['.ext-hrow.del{opacity:.55}', '.ext-hrow.del{opacity:.55;text-decoration:line-through}'],
  ], ["没有** `text-decoration`"]],

  /* 🔴 顺手把「+ 添加一行」那颗**带文字**的次按钮也填上色：全填之后标题行那两颗
     「添加外部服务」/「保存全部更改」不再突出，而屏上看起来只是"按钮都变得显眼了"。 */
  ["M190 🔴 顺手把凭据那节「+ 添加一行」那颗**带文字**的按钮也填色（`ext-btn` ⇒ "
   + "`ext-btn primary`）—— 只填图标按钮是本批定的口径；全填了标题行那两颗"
   + "主操作就不再突出",
   "src/views/ExtView.vue", [
    ['              <button class="ext-btn" @click="addCred(s)" style="margin-top:2px">',
     '              <button class="ext-btn primary" @click="addCred(s)" style="margin-top:2px">'],
  ], ["维持空心"]],

  /* ══ 🆕 2026-10-01 第五十三批（翻案）：**所有的删除按钮都需要武装**（M191–M195）══════
     用户原话：「不能单击删除啊，所有的删除按钮都需要武装，也就是二次点击才能删」。
     第五十二批把那颗凭据删除键做成了**单击即删**，是这一屏唯一一颗不武装的。
     🔴 这一批的坏形状**全都看得见**（红按钮照长），所以判据必须钉住"键"和"顺序"，
     ⛔ 不是"文件里有没有 `arm-on` 这四个字母"。 */

  /* 🔴 武装那道闸门**整个删掉** —— 退回第五十二批的**单击即删**（正是用户这次反对的
     形状）。⚠️ 删掉之后屏上**一切照旧**：那颗按钮还接着 `armed`，首击照样会点亮
     「确认删除」（`press()` 这个**调用**没了，可 `.arm-on` 那个类绑的还是 `armed`——
     它再也不会被置上）⇒ 用户看到的只是"点一下就没了"。 */
  ["M191 🔴🔴 `delCred` 里 `if (!press(credKey(si, hi))) return` 那句**整个删掉** —— "
   + "退回第五十二批的**单击即删**（用户：「不能单击删除啊」）；而屏上一切照旧："
   + "那颗按钮还接着说「确认删除」，只是那一下再也不会先武装",
   "src/views/ExtView.vue", [
    ["  if (!press(credKey(si, hi))) return      // 🔴 首击只武装；二击才往下走\n", ""],
  ], ["首击只武装"]],

  /* 🔴 武装键退成**只有行下标**：A 卡第 0 行武装着、去点 B 卡第 0 行 ⇒ 键相同 ⇒
     `press()` 判成第二击 ⇒ **当场就删**（"单击即删"换个地方回来 —— 而两张卡同时开着
     在这一屏是常态）。 */
  ["M192 🔴 武装键 `credKey` 退成只按行下标拼（`'cred:' + si + ':' + hi` ⇒ `'cred:' + hi`）"
   + " —— 两张卡的第 0 行撞同一个键 ⇒ 点另一张卡那一行的**第一击**就被当成第二击、当场删掉",
   "src/views/ExtView.vue", [
    ["function credKey(si, hi) { return 'cred:' + si + ':' + hi }",
     "function credKey(si, hi) { return 'cred:' + hi }"],
  ], ["带着服务下标"]],

  /* 🔴 凭据那颗按钮的 `:class` 不再接武装键（键还在、函数也还在，就是**没有一颗按钮
     接着它**）⇒ 首击之后屏上**没有任何变化**，用户以为没点着、再点一下……那一击才是真删。
     这是"武装了但看不见"的坏形状，比不武装更坏。 */
  ["M193 🔴 凭据行尾那颗的 `:class` **不再接武装键**（`armed === credKey(si, hi)` ⇒ `''`）"
   + " —— 首击之后屏上一点变化都没有，用户以为没点着、再点一下就**真删了**"
   + "（「武装了但看不见」比不武装更坏）",
   "src/views/ExtView.vue", [
    ['                <button class="ext-btn danger" :class="armed === credKey(si, hi) ? \'arm-on\' : \'\'"',
     '                <button class="ext-btn danger" :class=""'],
  ], ["绑到了**它自己的**武装键上", "每一颗删除键都要武装"]],

  /* 🔴 另一颗删除键（「删除选中」）被摘掉武装 ⇒ 证明 (h4) 那条判据**不止管凭据那一颗**
     （"所有的删除按钮"是这一批的正面要求，⛔ 不是"凭据那颗修好了"就够）。 */
  ["M194 🔴 另一颗删除键（批量「删除选中」）的 `:class` **不再接武装键** —— 这一条的用处是"
   + "证明「每一颗删除键都要武装」那条判据**不止管凭据那一颗**",
   "src/views/ExtView.vue", [
    ['                  :class="armed === \'srv:batch\' ? \'arm-on\' : \'\'"',
     '                  :class=""'],
  ], ["每一颗删除键都要武装"]],

  /* 🔴 标签改回单击那一版的措辞：屏上写着「即刻删除」，而实际要点两次 —— 文案与行为
     说两件事（第五十二批的原文是单击版的，翻案时最容易漏的就是它）。 */
  ["M195 🔴 凭据那一行的标签改回**单击版**的措辞（「两击删除」⇒「即刻删除」）—— "
   + "现在要点两次，标签却在说一次（文案与行为必须一致）",
   "src/views/ExtView.vue", [
    ['点行尾按钮<strong>两击删除</strong>（第二击即刻写库，不等保存）',
     '点行尾按钮<strong>即刻删除</strong>（不等保存）'],
  ], ["陈述与行为必须一致"]],

  /* 🆕 第五十七批：守两条新断言。⚠️ 两条**分工明确、⛔ 别合并**：
   *  这一条打的是"顺序对了、可它不在右边"（折行之后整排落到下一行**行首** —— 用户
   *  抱怨的正是这副形状，而 build 与其余 791 条在那副形状下**全绿**）；
   *  另一半是"开关没在第一格"，由 M119 打。 */
  ["M200 🔴 `.ext-sk-row > .ext-btn:first-of-type` 那条规则**丢掉 `margin-left:auto`**"
   + "（DOM 顺序还是对的 ⇒ M119 那半条照样绿）—— 窄屏一折行，那两颗动作键连同前一项"
   + "落到**下一行行首**，右边空出几百 px；用户要的「编辑、删除放在最右侧」当场没有了",
   "../src/octoever/static/css/agent.css", [
    ['.ext-sk-row > .ext-btn:first-of-type{margin-left:auto}',
     '.ext-sk-row > .ext-btn:first-of-type{}'],
  ], ["带 **`margin-left:auto`**"]],

  /* 🆕 第五十七批的另一半：**开关不在第一格**（把名字挪回最前 —— 正是这一批之前的形态）。
     ⚠️ 与 M200 分工：那条打"顺序对了但不在右边"，这条打"顺序就不对"。 */
  ["M201 🔴 能力包行把**名字挪回最前**（开关不再第一格 —— 回到第五十七批之前的顺序）—— "
   + "用户要的是「**只有开关按钮放在左侧**」；`margin-left:auto` 那半条这时照样绿，"
   + "因为右边那两颗还在右边",
   "src/views/ExtView.vue", [
    ["                    <label class=\"ext-toggle\" :title=\"sk.enabled ? '停用这个能力包' : '启用这个能力包'\">",
     "                    <span class=\"ext-sk-id mono\">{{ sk.id }}</span>\n"
     + "                    <label class=\"ext-toggle\" :title=\"sk.enabled ? '停用这个能力包' : '启用这个能力包'\">"],
  ], ["首个子元素**都是 `label.ext-toggle`"]],

  /* 🆕 第五十八批：三条变异守**同一条**不变式（那颗填色的条件式），
     打的是**三种不同的坏形状** —— ⛔ 别合并成一条：
     M202 = 恒空心（常态下屏上没有主操作）·
     M203 = 让位条件又挂回来（条件为假时它变灰、而**没有任何一颗**替它变蓝）·
     M204 = 条件**漂了一半**（只判 `saving`）—— 它是最像"改对了"的那一种：
     `⑨` 全绿、按钮也都还在，只有"正在保存"那一档露馅。
     🔄 🔴🆕 第六十二批（2026-10-10）**翻案**：第五十八批那三条打的是"让位给保存那颗"
     （`primary` 当且仅当保存不在场，两处条件逐字取反）。那颗全局保存**已经不在标题行了**
     （每张卡各一颗，见 ⑨）⇒ "让位"的**对象**消失，②③两条的原文（恒实心 / 半漂）
     在本屏再也长不出来。⇒ 按"**留下这条不变式的三种坏形状**"重锚，判据那边同步反转成
     「无条件 `primary` 且**没有** `:class` 绑定去反悔」（见 ⑩ 那条的注释）。 */

  /* ① 把 `primary` 从 `class` 里**摘掉** ⇒ 恒空心（这一批之前的形状）。 */
  ["M202 🔵 标题行那颗「添加外部服务」的 `primary` **摘掉** ⇒ 恒空心"
   + "（第五十八批之前的形状）—— 用户第一次点名要它「蓝色底、内部 svg 与文字白色」；"
   + "摘掉之后它跟满屏的次按钮长得一模一样，屏上再没有一颗看起来像「主要动作」的按钮",
   "src/views/ExtView.vue", [
    ['<button class="ext-btn primary" @click="addServer">',
     '<button class="ext-btn" @click="addServer">'],
  ], ["无条件**是实心档"]],

  /* ② 把**旧的让位条件挂回去** —— 那个条件在这屏上已经没有对象了（全局保存那颗不在标题行），
     所以它一旦为假，这颗就变灰而**没有任何一颗**变蓝 ⇒ 屏上读起来像"按钮坏掉了"。 */
  ["M203 🔵 把旧的**让位条件挂回去**（`:class=\"{ primary: !(dirty || saving) }\"`）—— "
   + "让位的对象**已经不在标题行**（每张卡各一颗保存）⇒ 条件一旦为假，这颗变灰而"
   + "**没有任何一颗变蓝**；用户第五十八批的原话正是「我想**突出保存全部更改**」，"
   + "而那颗已经不住这儿了",
   "src/views/ExtView.vue", [
    ['<button class="ext-btn primary" @click="addServer">',
     '<button class="ext-btn primary" :class="{ primary: !(dirty || saving) }" @click="addServer">'],
  ], ["无条件**是实心档"]],

  /* ③ 条件**漂了一半**：只判 `saving`、丢掉 `dirty`。⚠️ 这是三条里最像"改对了"的一条：
     `⑨` 全绿（没碰保存那颗）、其余断言也全绿，差别只在**"正在保存"那一档**主操作会暗掉。 */
  ["M204 🔵 把挂回去的条件**漂掉一半**（`!(dirty || saving)` ⇒ `!saving`）—— "
   + "屏上几乎看不出差别，只有「正在保存」那一档这颗会**变灰**（一发请求回来之前，"
   + "这一屏的主操作自己先暗掉）；而 `⑨` 与其余断言全绿",
   "src/views/ExtView.vue", [
    ['<button class="ext-btn primary" @click="addServer">',
     '<button class="ext-btn primary" :class="{ primary: !saving }" @click="addServer">'],
  ], ["无条件**是实心档"]],

  /* 🆕 第五十九批（工具行的删除键）：六条，打**六种不同的**坏形状 —— ⛔ 别合并。
     这一批最贵的一条是 M206：它长得**完全像照抄凭据那行**，而两行的语义不同。 */

  /* ① 提取器取得着东西 —— 守本文件第 24 条陷阱（取不到 ⇒ 下面那两条扫描**恒绿**，
     而屏上"删除键不见了"这件事没有任何一条断言看得见）。 */
  ["M205 🔴 把工具行那颗**删除键整颗删掉**（回到这一批之前的形态：`s.tools` 只增不减，"
   + "全文件零处 `splice`）—— 用户报的就是这个：「新增行没有删除按钮」",
   "src/views/ExtView.vue", [
    ["                    <button class=\"ext-btn danger\" :class=\"armed === toolKey(si, ti) ? 'arm-on' : ''\"\n"
     + "                            :title=\"toolDelHint(s, t)\"\n"
     + "                            @click=\"delTool(s, ti, si)\">\n"
     + "                      <span v-if=\"armed === toolKey(si, ti)\" class=\"arm-txt\">确认删除</span>\n"
     + "                      <span v-else v-html=\"Icons.trash\"></span>\n"
     + "                    </button>\n", ""],
  ], ["工具行尾那颗按钮点下去走"]],

  /* ② 首击就删（把守卫换成裸调用）—— ⚠️ 它**仍然会亮红**：`armed` 被置上了，
     屏上看着像武装了，其实第一下就摘了行。这正是"只写 press( 不判返回值"的形状。 */
  ["M206 🔴 `delTool` 里那句守卫**换成裸调用**（`if (!press(toolKey(si, ti))) return` ⇒ "
   + "`press(toolKey(si, ti))`）—— 第一击就把行摘了，而 `armed` 照样被点亮 ⇒ "
   + "屏上看着像武装了（用户第五十三批的定论是「**所有的删除按钮**都需要武装」）",
   "src/views/ExtView.vue", [
    ["if (!press(toolKey(si, ti))) return", "press(toolKey(si, ti))"],
  ], ["首击只武装"]],

  /* ③ 本地 + 顺手发一发 PUT —— 🔴🔴 **最像"照抄凭据那行"的那一种**：看着更"稳"
     （删了立刻落库），代价是一行里出现**两种生效时机**，而用户点完看不出哪一下生效了。 */
  ["M207 🔴 `delTool` 里**顺手发一发写请求**（摘行之前插一句 `app.api(…)`）—— "
   + "形状上就是「照抄凭据那颗的即改即存」；后果是一行里两种生效时机（同行的启用/口径/"
   + "`url_fields` 都要等保存，只有删除立刻落库），而屏上**没有任何差别**",
   "src/views/ExtView.vue", [
    ["  if (!Array.isArray(s.tools)) return\n  s.tools.splice(ti, 1)",
     "  if (!Array.isArray(s.tools)) return\n"
     + "  app.api('/api/v1/admin/mcp-ext', { method: 'PUT', body: {} })\n"
     + "  s.tools.splice(ti, 1)"],
  ], ["本地草稿改动"]],

  /* ④ 武装键**只按下标**（去掉服务下标）—— 跨卡撞键：A 卡第 2 行武装着，去点 B 卡
     第 2 行 ⇒ `press()` 见键相同 ⇒ 当场就删。 */
  ["M208 🔴 工具行的武装键**去掉服务下标**（`'tool:' + si + ':' + ti` ⇒ `'tool:' + ti`）—— "
   + "两张卡同时开着是常态：A 卡第 2 行武装着，去点 B 卡第 2 行，`press()` 见键相同 ⇒ "
   + "**当场就删**（「单击即删」换个地方回来）",
   "src/views/ExtView.vue", [
    ["function toolKey(si, ti) { return 'tool:' + si + ':' + ti }",
     "function toolKey(si, ti) { return 'tool:' + ti }"],
  ], ["带着服务下标"]],

  /* ⑤ 那颗按钮**不武装**（把 `:class` 那条绑的武装态删掉）—— 打的是 (h4) 那条
     **按 `@click` 提名**的全屏扫描：名字进得了名单、却没武装，必须在这里被拦下
     （⛔ 不是"数 `arm-on` 的个数"——那只会告诉你"有 4 个武装态"，说不出这一颗没武装）。 */
  ["M209 🔴 工具行那颗删除键**不武装**（把 `:class` 那条整行删掉 ⇒ 首击就删）—— "
   + "它顶着 `delTool(` 进了 (h4) 的提名名单，那一句要求是**每一颗**都武装；"
   + "少了 `:class`，屏上连「确认删除」都不会出现",
   "src/views/ExtView.vue", [
    ["                    <button class=\"ext-btn danger\" :class=\"armed === toolKey(si, ti) ? 'arm-on' : ''\"\n",
     "                    <button class=\"ext-btn danger\"\n"],
  ], ["每一颗删除键都要武装"]],

  /* ⑥ 文案**漏掉那半句真话**（把 `toolReasons` 那一支整个删掉）—— 从此「检测」列出来的
     工具删完再一检测又回来了，而 title 还在说"保存后生效"，用户只能读成 bug。 */
  ["M210 🔴 `toolDelHint` **删掉「检测出来的工具」那一支**（`if (t.name && s.toolReasons[t.name])` "
   + "整块拿掉，只留 base）—— 文案从此对所有行都说「移除后生效」，而「检测」列出来的那些"
   + "一检测就会**重新出现**（`probe()` 对「对方提供了、清单里没有」的一律 push 回来）",
   "src/views/ExtView.vue", [
    ["  if (t.name && s.toolReasons[t.name]) {\n"
     + "    return base + '。⚠️ 对方仍在提供它 ⇒ 下次点「检测」会重新列出；'\n"
     + "      + '不想装配它，取消左边的启用勾选即可'\n"
     + "  }\n", ""],
  ], ["如实说明"]],

  /* 🆕 第六十批（颜色切换"一闪而过"）：一条，打**唯一的**那种坏形状 ——
     把 `transition:none` 拿掉，于是重新继承 `.ext-btn` 那条 `transition:all .15s`。
     ⚠️ 这就是**第五十八批之前**的样子：屏上没有任何"错"，只是那一下是渐变不是切换。 */
  ["M211 🔴 把 `.ext-btn.primary` 的状态变化**变回动画**（删掉 `transition:none` ⇒ "
   + "退回继承 `.ext-btn` 的 `transition:all .15s`）—— 加减 `primary` 那一刻底色在 150ms "
   + "里渐变，用户读到的就是「为啥一闪而过，不能是按键实时触发吗……人眼都能看出请求」",
   "../src/octoever/static/css/agent.css", [
    ['.ext-btn.primary{background:var(--c-accent);border-color:var(--c-accent);color:var(--c-on-accent);transition:none}',
     '.ext-btn.primary{background:var(--c-accent);border-color:var(--c-accent);color:var(--c-on-accent)}'],
  ], ["没有过渡"]],

  /* ── 🆕 2026-10-01「数据出境口径」退出准入层：两条新变异，各守一条**负断言** ──────
     ⚠️ 这一批的判据大多是**反着写的**（"某个东西⛔ 不许长回来"），反向断言最容易变成
     空用例（它今天恒绿，因为那个东西本来就没了）⇒ 每条都必须有自己的红色变异。 */

  ["M212 🔴 `missingEgress` **长回来**（把那对退役函数原样放回脚本里）—— "
   + "它今天恒回空表（`data_egress` 只可能是 `business` / `none`，空串在 `fromApi` 就被"
   + "兜成 `DEFAULT_EGRESS`）⇒ 屏上会开始报告一件**不影响装配**的事，"
   + "而下一个读代码的人会把它当成判据去改",
   "src/views/ExtView.vue", [
    ["function cardWarn(s) {\n  return packGap(s) ? '一个能力包都没有' : ''\n}",
     "function activeTools(s) {\n  return (s.tools || []).filter(t => t.name && t.enabled)\n}\n"
     + "function missingEgress(s) {\n  return activeTools(s).filter(t => !t.data_egress).map(t => t.name)\n}\n"
     + "function cardWarn(s) {\n  return packGap(s) ? '一个能力包都没有' : ''\n}"],
  ], ["已**退役**"]],

  /* 🔴🔴 第二条守的是本批**最容易写错、且症状最隐蔽**的那一处：`data_egress` 的默认档
     必须在 `fromApi`（进屏）与 `docSig`（脏判定）**两个面同口径**。只把 `docSig` 改回
     `|| ''`，屏上**一个像素都不变**，症状只有"**一进屏保存键就是亮的**" */
  ["M213 🔴 `docSig` 那一处兜回空串（与 `fromApi` **不同口径**）—— 进屏那一份已经是"
   + "`business`、脏判定那一份是 `''` ⇒ 两者恒不等 ⇒ **一进屏就脏**："
   + "管理员什么都没改，保存按钮却亮着，而屏上**看不出任何异样**",
   "src/views/ExtView.vue", [
    ["t.data_egress || DEFAULT_EGRESS, t.url_fields || '']",
     "t.data_egress || '', t.url_fields || '']"],
  ], ["必须**同口径**地兜"]],

  /* ── 批 15（设计稿 D6）：工具集容器 1:N ⇒ `ExtSkillForm` 多选 ─────────────────
     四条各守一条上面 (d3) 组的判据。🔴 这一组里最值钱的是 M215 —— 它守的是
     「编辑一个孤儿包时，包里那个名字必须还在候选里」，而它的失效形态**完全静默**。 */
  ["M214 🔴 `buildSkill()` 退回老形状 `tool: <第一个>`（界面上勾了 3 个、只存下去 1 个，"
   + "而保存提示是绿的 —— 后端读侧兼容 `tool`，所以**不会报错**）",
   "src/components/ExtSkillForm.vue", [
    ["\n    id,\n    tools,\n", "\n    id,\n    tool: tools[0],\n"],
  ], ["发的是 `tools` **数组**"]],

  ["M215 🔴🔴 `toolOptions` 只补「当前那一个值」（1:1 时代的写法）⇒ 编辑一个**孤儿**包时，"
   + "包里那些名字画不出复选框 ⇒ 点一次保存就**静默删掉**它们（数组里少一项，屏上没有任何症状）",
   "src/components/ExtSkillForm.vue", [
    ["  for (const t of form.value.tools) if (t && !out.includes(t)) out.push(t)",
     "  const t = form.value.tools[0]; if (t && !out.includes(t)) out.push(t)"],
  ], ["包里现有的每一个名字"]],

  ["M216 🔴 `allTools` 不去重（屏上说 3 个工具、库里只有 2 个）",
   "src/components/ExtSkillForm.vue", [
    ["    if (n && !out.includes(n)) out.push(n)", "    if (n) out.push(n)"],
  ], ["按出现顺序去重"]],

  ["M217 🔴 试跑不再点名要调哪个工具（多工具的包 ⇒ 后端只能拒收；写成取第一个的话，"
   + "管理员盯着第 2 个工具的参数，跑的却是第 1 个 —— 结果看着是绿的）",
   "src/components/ExtSkillForm.vue", [
    ["            tool: focused.value || undefined },", "            },"],
  ], ["试跑载荷点名"]],

  /* 🆕 批 10：这个开关**不再只管「被打断之后重放」**。它的说明里少了"失败会重试"这一面，
     管理员读到的就仍是"只在暂停/终止时有意义"，而打开它其实**同时允许了自动重试**
     ⇒ 那是一次**静默改语义**（用户拍板的岔路口 ⑤ =「纳入 + 同改文案」）。
     ⚠️ 这条变异只把**那一句**从「失败自动重试」改成「失败时」—— 文案还在、段落还在、
     M153 那类"搬回去"的判据照样绿，**只有**新加的那一行会红。 */
  ["M218 🔴 ④ 的说明里不再提「失败会自动重试」（开关的第二个作用消失，"
   + "而屏上那句话读起来仍然完整 —— 管理员按老口径理解它，打开它就等于**默许了重试**）",
   "src/components/ExtSkillForm.vue", [
    ["            ① <strong>失败自动重试</strong>：",
     "            ① <strong>失败时</strong>："],
  ], ["④ 可重放（重试面）"]],

  /* 🆕 第六十三批（用户：「点开之后要不显示一个更显目的颜色吧」）：展开态那条规则。
     两条各打一个**屏上看不出错**的坏法 —— 都不是"规则没了"那种一眼可见的坏。 */

  /* ① 色相换成语义色：屏上**照样好看**（黄底也读得出来），但它开始撒谎 ——
     本屏的颜色只讲状态，黄 = "配置缺失"那行字就在同一块卡头上。 */
  ["M222 🔴 展开态改用**语义色**去染（`--c-accent` ⇒ `--c-warning`）—— 屏上照样好看、"
   + "对比度也够，只是「这张开着」从此与同一块卡头上那行黄字（配置缺失）同色："
   + "本屏「颜色只讲状态」的纪律被静默破掉",
   "../src/octoever/static/css/agent.css", [
    [`background:color-mix(in srgb,var(--c-accent) 8%,var(--c-surface));
  box-shadow:inset 0 -1px 0 var(--c-accent)}`,
     `background:color-mix(in srgb,var(--c-warning) 8%,var(--c-surface));
  box-shadow:inset 0 -1px 0 var(--c-warning)}`],
  ], ["色相换成语义色"]],

  /* ② 选择器漏掉 `[open]`：规则还在、取值也没变，只是**展开与收起长得一模一样**
     ⇒ 用户当时提的那个问题原样复发（"用户不知道点哪里能折叠"），而屏上"看着就是有颜色"。 */
  ["M223 🔴 展开态那条规则的选择器漏掉 `[open]`（`.ext-fold-card[open]>summary` ⇒ "
   + "`.ext-fold-card>summary`）—— 取值一个字没动、规则也还在，只是**收起态也铺上了底** "
   + "⇒ 展开与收起长得一样，用户当时那个问题原样复发，而屏上「看着就是有颜色」",
   "../src/octoever/static/css/agent.css", [
    [".ext-fold-card[open]>summary{background:color-mix",
     ".ext-fold-card>summary{background:color-mix"],
  ], ["展开态那条规则"]],

  /* 🆕 2026-10-24（O-1）：离开守卫的**四条静默坏法**（每条都"屏上看着一切正常"）。 */
  ["M224 🔴 侧栏改回直接赋值 `app.activeTab = t.key`（守卫被绕过）—— 改完不保存就切走"
   + "又变回**静默丢失**，而 build 与其余断言全绿",
   "src/App.vue", [
    ['@click="switchTab(t.key, t.label)"', '@click="app.activeTab = t.key"'],
  ], ["直接赋值绕过守卫"]],

  ["M225 🔴 `switchTab` 拦下了却忘了 `return`（目标屏记下了、切屏照旧）⇒ 确认条一帧都不曾"
   + "出现，草稿照旧丢 —— 这不是「忘了提示」，是**拦截根本没生效**",
   "src/App.vue", [
    ["    _leaveGuard.target = { key, label }\n    return\n",
     "    _leaveGuard.target = { key, label }\n"],
  ], ["确认条一帧都没出现过"]],

  ["M226 🔴 `canLeave` 的 `return false` 写成 `true`（永远放行）—— 整个功能**静默失效**："
   + "屏上一模一样，只是再也不拦了",
   "src/views/ExtView.vue", [
    ["  leaveAsk.value = { key, label: label || '别的屏' }\n  return false",
     "  leaveAsk.value = { key, label: label || '别的屏' }\n  return true"],
  ], ["整个功能静默失效"]],

  ["M227 🔴 `ExtView` 不再注册守卫（`register(canLeave)` 没了）—— 守卫永远没人问，"
   + "而 `_unregLeave` 只是变成 `null`，注销那条判据照样绿",
   "src/views/ExtView.vue", [
    ["  if (leaveGuardApi) _unregLeave = leaveGuardApi.register(canLeave)",
     "  if (leaveGuardApi) _unregLeave = null"],
  ], ["守卫永远没人问"]],

  ["M228 🔴 `App.vue` 不再 `provide` 守卫通道 ⇒ `inject` 得到 `null`、`if (leaveGuardApi)`"
   + " 把注册**整段静默跳过** —— ExtView 那段源码一个字没动，所以那几条判据全绿",
   "src/App.vue", [
    ["provide('leaveGuard', leaveGuardApi)", "/* provide('leaveGuard', leaveGuardApi) */"],
  ], ["整段静默跳过"]],
]
