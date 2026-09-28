/* 步 5（A2 搬家 + 导入导出 + 试跑）结构检查。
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

// ══ ① ExtView：技能编辑面必须已经搬走 ════════════════════════════════════════
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const ast = descriptor.template.ast
  let allFor = 0, skillFor = []
  walk(ast, n => {
    const s = dirSource(n, 'for')
    if (s === null) return
    allFor++
    if (/\bskills\b/.test(s)) skillFor.push(s)
  })
  // 🔴 **阳性对照**：这一屏本来就有别的 `v-for`（工具行等）。一条都取不到 = 提取器坏了，
  //    那时下面那条"0 条遍历 skills"是**恒绿**的假断言。
  assert(allFor >= 2, `① 提取器真的取到了 v-for（本屏共 ${allFor} 条）`)
  assert(skillFor.length === 0,
    `① ExtView 模板里已无遍历 skills 的 v-for（现存 ${skillFor.length} 条）`)
  assert(!/<ExtSkillForm/.test(src) && !/import ExtSkillForm/.test(src),
    '① ExtView 已不引用 ExtSkillForm（模板 + import 都没有）')
  // 反向：能力包的出站口必须还在（改没了就是"搬走了但没有入口"）
  // 🔴 判据必须是**赋值语句**，不是"文件里出现过这个词" —— 上面那段注释里也有
  //    `pendingNewSkill`，拿 `test(src)` 去断言的话把赋值删掉**照样绿**（变异 M3 实测）。
  assert(/app\.pendingNewSkill\s*=\s*\{/.test(src),
    '① ExtView 真的**赋值**了 pendingNewSkill（不是只在注释里提到）')
  assert(/app\.activeTab\s*=\s*'tools'/.test(src),
    "① ExtView 的出口真的切到了 'tools' 那一屏")
  assert(/function newSkillFor\s*\(/.test(src),
    '① ExtView 有 newSkillFor 函数（模板 @click 指向它）')
}

// ══ ② ExtView 的 save() 载荷**不含 `skills` 键**（本批最贵的一条）══════════════
{
  const { src, descriptor } = loadSfc('src/views/ExtView.vue')
  const sf = sfc.compileScript(descriptor, { id: 'x' }).content
  const ast = parser.parse(sf, { sourceType: 'module', plugins: ['jsx'] })
  /* 🔴 先**定位 PUT 的那一份载荷**，别拿"文件里第一处 `body`"当它：
     `probe()` 也有一个 `body: {id,url,headers,tools}`，它排在 `save()` 前面。
     判据用 `internal_host_allowlist` —— 只有平台级 PUT 载荷有这个键。 */
  const putBodies = []        // 含 internal_host_allowlist 的对象字面量
  const servers = []          // 所有 `servers:` 的属性节点
  ;(function walkJs(n) {
    if (!n || typeof n !== 'object') return
    if (Array.isArray(n)) return n.forEach(walkJs)
    if (n.type === 'ObjectExpression') {
      const names = n.properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name)
      if (names.includes('internal_host_allowlist')) putBodies.push(n)
    }
    if (n.type === 'ObjectProperty' && n.key && n.key.name === 'servers') servers.push(n)
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      walkJs(n[k])
    }
  })(ast)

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
    ;(function findArrow(n) {
      if (!n || typeof n !== 'object') return
      if (Array.isArray(n)) return n.forEach(findArrow)
      if (n.type === 'ArrowFunctionExpression' && n.body && n.body.type === 'ObjectExpression') obj = n.body
      if (n.type === 'ArrowFunctionExpression' && n.body && n.body.type === 'ParenthesizedExpression') {
        obj = n.body.expression
      }
      for (const k of Object.keys(n)) {
        if (k === 'loc' || k === 'start' || k === 'end') continue
        findArrow(n[k])
      }
    })(putServers[0].value)
    assert(!!obj, '② servers 载荷里有一个返回对象字面量的 map 回调')
    if (obj) {
      const keys = obj.properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name)
      assert(!keys.includes('skills'),
        `② 🔴 save() 的服务条目**不含 skills 键**（实际键：${keys.join(',')}）`)
      assert(keys.includes('tools') && keys.includes('headers'),
        `② save() 的服务条目**仍带** tools 与 headers（这两个键缺了是静默清空）`)
    }
  }
  if (putBodies.length) {
    const keys = putBodies[0].properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name)
    assert(!keys.includes('skills'), `② PUT 载荷顶层也不含 skills（实际：${keys.join(',')}）`)
    assert(keys.includes('servers'), `② PUT 载荷顶层带 servers（实际：${keys.join(',')}）`)
  }
  // ③ 反面：ExtView 的 `skills` 只应出现在注释里，不应出现在任何**属性键**上
  const propKeys = []
  ;(function collect(n) {
    if (!n || typeof n !== 'object') return
    if (Array.isArray(n)) return n.forEach(collect)
    if (n.type === 'ObjectProperty' && n.key && n.key.name === 'skills') propKeys.push(n.key.name)
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      collect(n[k])
    }
  })(ast)
  assert(propKeys.length === 0, `② ExtView 脚本里 skills 一次都没当属性键用过（${propKeys.length} 处）`)
}

// ══ ③ ToolsView：能力包节的 class 挂在预期的层级 + 开关的 span 是 input 的紧邻后继 ══
{
  const { src, descriptor } = loadSfc('src/views/ToolsView.vue')
  const ast = descriptor.template.ast
  const pm = parentMap(ast)

  let root = null, capSec = null
  walk(ast, n => {
    if (n.type === ELEM && hasClass(n, 'tools-view')) root = root || n
    if (n.type === ELEM && hasClass(n, 'cap-sec')) capSec = n
  })
  assert(!!root, '③ ToolsView 根元素带 .tools-view')
  assert(!!capSec, '③ 找到 .cap-sec 节')
  // 🔴 CSS 写的是 `.tools-view .cap-sec`（**后代**）⇒ 挂错层（比如挂到模板里的
  //    某个中间 wrapper 外层）就不匹配。这里逐级向上确认它在 .tools-view 之内。
  let anc = capSec, underRoot = false
  while (anc && pm.has(anc)) {
    anc = pm.get(anc)
    if (anc === root) { underRoot = true; break }
  }
  assert(underRoot, '③ .cap-sec 是 .tools-view 的后代（CSS 用的是后代选择器）')

  // 门：能力包节**自己那一行**必须挂在 canConfigureExternal 上（超管专属）。
  // 🔴 判据取 `.cap-sec` 那个元素的 `v-if` **原文**，⛔ 不是 `test(src)` ——
  //    `canConfigureExternal` 在本文件里另有出处（上面那块 `.tools-config-hint` 的
  //    v-if、以及注释），拿全文匹配去断言的话把这一节的门改成 `moduleOn` **照样绿**
  //    （变异 M5 实测）。这正是「锚要落在被测的那一行上」。
  const capIf = capSec ? dirSource(capSec, 'if') : null
  assert(capIf !== null, '③ .cap-sec 上有 v-if（提取器取到了它）')
  assert(!!capIf && /canConfigureExternal/.test(capIf),
    `③ 🔴 .cap-sec 自己的门是 canConfigureExternal（实际：${capIf || '(无)'}）`)

  // 🔴 `.ext-toggle input:checked+span` 是**相邻兄弟**选择器 —— span 必须是 input 的
  //    紧邻后继元素。写反了**一条都不匹配**，而 build 全绿（本仓踩过同款）。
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
  assert(toggles >= 1, `③ ToolsView 里有 .ext-toggle（找到 ${toggles}）`)
  assert(bad.length === 0, `③ 🔴 每个 .ext-toggle 的 span 都紧跟在 input 之后（坏 ${bad.length} 个：${bad.join(' / ')}）`)

  // 导入判决表两段（预演 / 真导入）都在
  assert(/cap-imp-row/.test(src) && /doImport\(true\)/.test(src) && /doImport\(false\)/.test(src),
    '③ 导入有「预演 → 确认」两步')
  assert(/skills\/export/.test(src) && /skills\/import/.test(src) && /skills\/test/.test(src) === false,
    '③ ToolsView 接了导出/导入端点（试跑在表单里，不在这一屏）')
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
    for (const s of ['/api/v1/admin/mcp-ext/skills/export',
                     '/api/v1/admin/mcp-ext/skills/import',
                     '/api/v1/admin/mcp-ext/skills/test',
                     'pendingNewSkill']) {
      assert(js.includes(s), `④ 产物里含 ${s}`)
    }
  }
}

// ══ ⑤ store：`pendingNewSkill` 必须真的**被 return 出去** ═════════════════════
// pinia 的 setup store 是"不 return = 不存在"——`ref` 建了、组件里也能读，
// 但读到的永远是 `undefined`，而**不报错**（写入侧还会静默丢失）。
{
  const src = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
  const ast = parser.parse(src, { sourceType: 'module' })
  const returned = []
  ;(function walkJs(n) {
    if (!n || typeof n !== 'object') return
    if (Array.isArray(n)) return n.forEach(walkJs)
    if (n.type === 'ReturnStatement' && n.argument && n.argument.type === 'ObjectExpression') {
      returned.push(...n.argument.properties.filter(p => p.type === 'ObjectProperty').map(p => p.key.name))
    }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      walkJs(n[k])
    }
  })(ast)
  assert(returned.includes('pendingNewSkill'),
    '⑤ 🔴 store 把 pendingNewSkill 返回出去了（没返回 = 组件里恒 undefined 且不报错）')
}

console.log(ok.map(s => '  ✅ ' + s).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(s => '  ❌ ' + s).join('\n'))
  console.log(`\n${fail.length} 条不过`)
  process.exit(1)
}
console.log(`\n全部通过（${ok.length} 条）`)

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// 原先住在 `/tmp/step5_mutate.sh`（9 条）。收编时只动了一处：M8 的锚点
// 由「写死当前内容哈希」改成「往文件名里插一段」—— 见那条上面的注释。
// ⚠️ 九条**全部**打在真文件上（组 5 的旧驱动靠 argv 副本，本器不用那套）。
const MUTATIONS = [
  ["M1 ExtView save() 补回 skills 键（静默删光能力包的那条路）", "src/views/ExtView.vue", [
    ["headers: headersOf(s, false), tools: toolsOf(s),",
     "headers: headersOf(s, false), tools: toolsOf(s),\n          skills: [],"],
  ], ["不含 skills 键"]],

  ["M2 ExtView 模板重新遍历 skills", "src/views/ExtView.vue", [
    ["<button v-if=\"app.moduleOn && t.name\"",
     "<div v-for=\"sk in (s.skills || [])\" :key=\"sk.id\" class=\"ext-dim\">{{ sk.id }}</div>\n            <button v-if=\"app.moduleOn && t.name\""],
  ], ["已无遍历 skills 的 v-for"]],

  ["M3 ExtView 删掉跨屏出口（赋值没了，只在注释里留了名字）", "src/views/ExtView.vue", [
    ["app.pendingNewSkill = { server_id: sid, tool }",
     "void 0"],
  ], ["真的**赋值**了 pendingNewSkill"]],

  ["M4 开关的 span 挪到 input 前面（相邻兄弟选择器失效，build 仍全绿）", "src/views/ToolsView.vue", [
    ["<input type=\"checkbox\" v-model=\"sk.enabled\" @change=\"commit()\"><span></span>",
     "<span></span><input type=\"checkbox\" v-model=\"sk.enabled\" @change=\"commit()\">"],
  ], ["紧跟在 input 之后"]],

  ["M5 能力包节的门从超管专属换成模块开关", "src/views/ToolsView.vue", [
    ["<section v-if=\"app.canConfigureExternal\" class=\"cap-sec\">",
     "<section v-if=\"app.moduleOn\" class=\"cap-sec\">"],
  ], [".cap-sec 自己的门是 canConfigureExternal"]],

  ["M6 去掉导入预演（直接写库）", "src/views/ToolsView.vue", [
    ["doImport(true)",
     "doImport(false)"],
  ], ["导入有「预演 → 确认」两步"]],

  ["M7 去掉导出端点调用", "src/views/ToolsView.vue", [
    ["'/api/v1/admin/mcp-ext/skills/export'",
     "'/api/v1/admin/mcp-ext/NOPE'"],
  ], ["接了导出/导入端点"]],

  ["M8 index.html 指向一个不存在的产物", "../src/octoever/static/agent-dist/index.html", [
    ["/agent-dist/js/index.",
     "/agent-dist/js/index.NOPE-"],
  ], ["真的存在"]],

  ["M9 store 不再 return pendingNewSkill", "src/stores/app.js", [
    ["pendingNewSkill, ",
     ""],
  ], ["store 把 pendingNewSkill 返回出去"]],

]
