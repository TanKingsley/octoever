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

// ══ ① 新组必须存在、且排在「技能」与「知识库」之间 ═══════════════════════════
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
  //    那时下面那条"外部能力包在技能之后"是**恒绿**的假断言。
  // ⚠️ 2026-09-28：6 → **5**。「环境变量」组已整格删除（`docs/agent-workbench-design.md` §4.5，
  //    2026-09-26），组数 6→5 是**合法权益变更**，不是回归。
  //    🔴 改这个数**必须重跑本文件的变异 M2/M3**（两者都直接钉这条断言）。
  assert(grps.length === 5, `① cfg-grp 组数 = 5（实际 ${grps.length}：${grps.join(' / ')}）`)
  const iExt = grps.findIndex(g => g.includes('外部能力包'))
  const iSkill = grps.findIndex(g => g.startsWith('技能'))
  assert(iExt >= 0, `① 有「外部能力包」组（实际：${grps.join(' / ')}）`)
  /* 🔴 **顺序断言 2026-09-29 反了过来**：用户「开关也不该是这里开启啊，默认是在对话中
     进行是否启用吧……何况我们还有单独的外部能力tab页」⇒ 把这一组**提到「技能」之上**
     （更显眼处），而不是像原来那样排在「技能」之后。
     ⚠️ 两组**都**在（组数仍 5）—— 这条只判**先后**，⛔ 别把它并进上面那条组数断言：
     并了之后"两组都在、顺序错了"会被渲染成"少了一组"，排查方向完全不同。
     🔴 判据是**渲染顺序**（`grps` 由 DOM 顺序收集），⛔ 不是注释里那句「分组 2b」
     ——「2b」是设计稿的历史编号，位置变了编号没变（脚本里那段分组说明已同步改口）。 */
  assert(iSkill >= 0 && iSkill === iExt + 1,
    `① 🔴 它排在「技能」**之上**（外部 #${iExt}、技能 #${iSkill}；实际：${grps.join(' / ')}）`)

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

  // ══ ③ 既有「技能」组**没被改坏**：仍遍历 builtinCatalog ═════════════════════
  const detS = detailsBySummary(ast, '技能')
  assert(!!detS, '③ 提取器取到了「技能」那个 details')
  if (detS) {
    const srcs = forSources([detS])
    assert(srcs.length === 1, `③ 技能组内恰好 1 条 v-for（实际 ${srcs.length}）`)
    assert(srcs.some(s => /app\.builtinCatalog/.test(s)),
      `③ 🔴 技能组的 v-for 仍遍历 builtinCatalog（实际：${srcs.join(' | ') || '(无)'}）`)
  }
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
                'skill_off', 'tool_off', 'egress_unset', 'orphan', 'pack_gone',
                // 🆕 `pack_gone_unknown`：平台配置**读不到**时的那一态，与 `pack_gone`
                // 不是一件事（那条是"平台确实没这个包了"）⇒ **两条都必须在**。
                // ⚠️ 正则 `pack_gone['"]?\s*:` **不会**误中 `pack_gone_unknown:`（`_` 挡住了）
                // ⇒ 少哪一条就报哪一条，不会互相顶替。
                'pack_gone_unknown']
  const missing = WANT.filter(c => !new RegExp(`['"]?${c}['"]?\\s*:`).test(sf))
  assert(missing.length === 0,
         `④ 码表覆盖后端全部 ${WANT.length} 个码（缺：${missing.join(',') || '无'}）`)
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
  }
  // `loadAgentConfig` 里那次**整体替换**
  const body = fnByName(ast, 'loadAgentConfig')
  assert(!!body, '⑤ 取到 loadAgentConfig 函数体')
  if (body) {
    const b = src.slice(body.start, body.end)
    assert(/disabledSkills\s*:\s*d\.disabled_skills/.test(b),
      `⑤ 🔴 loadAgentConfig 里 disabledSkills 取自 d.disabled_skills（回滚的唯一来源）`)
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
                     '外部能力包']) {
      assert(js.includes(s), `⑥ 产物里含 ${s}`)
    }
    // dist 里**不该有**第二个 js 产物（内容哈希换名 ⇒ 旧的那份必须已被清掉）
    const files = fs.existsSync(path.join(dist, 'js')) ? fs.readdirSync(path.join(dist, 'js')) : []
    assert(files.length === 1, `⑥ dist/js 只有 1 个产物（实际 ${files.length}：${files.join(',')}）`)
  }
}

console.log(ok.map(s => '  ✅ ' + s).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(s => '  ❌ ' + s).join('\n'))
  console.log(`\n${fail.length} 条不过`)
  process.exit(1)
}
console.log(`\n全部通过（${ok.length} 条）`)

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

  ["M2 把新组整块删掉（组数变 4）", "src/components/AgentConfigPanel.vue", [
    ["      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「技能」组的一部分（B3：技能 = 内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「技能」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、技能之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <p class=\"cfg-lead\">\n            平台接入的<strong>第三方能力包</strong>。取消勾选 = <strong>本空间停用</strong>它\n            （只影响本空间，改完自动保存）；恢复就在同一行再勾回来。\n            —— **对话里让不让模型调它们，就是在这里决定的**（这里是唯一入口，\n            「可用能力」屏只呈现不开关）。\n          </p>\n\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n", ""],
  ], ["cfg-grp 组数 = 5"]],

  /* 🔴 **2026-09-29 反转**：这条原来是「把 2b 组从「技能」之后挪到之前」—— 而
     那次调整**已经落地**（成了文件的实际内容）⇒ 再原样跑一遍会被 `mutate.js` 判
     「原文一次都没出现」＝**编辑没落地**（⛔ 不是红）。现在改成**反向**：把它挪回
     「技能」之后 ⇒ 只破顺序、不破组数。
     手法：先整块删掉、再重新插到「技能」那组的注释之前 —— 两处编辑**按序累加**
     （`mutate.js:160` 明写「第二处得看见第一处的结果」），所以那块巨型字面量只出现
     一次，⛔ 不必把两个组都抄成字面量。 */
  ["M3 把「外部能力包」组挪回「技能」之后（只破顺序，不破组数）", "src/components/AgentConfigPanel.vue", [
    ["      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「技能」组的一部分（B3：技能 = 内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「技能」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、技能之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <p class=\"cfg-lead\">\n            平台接入的<strong>第三方能力包</strong>。取消勾选 = <strong>本空间停用</strong>它\n            （只影响本空间，改完自动保存）；恢复就在同一行再勾回来。\n            —— **对话里让不让模型调它们，就是在这里决定的**（这里是唯一入口，\n            「可用能力」屏只呈现不开关）。\n          </p>\n\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n", ""],
    ["      </details>\n\n      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════",
     "      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════\n           🔴 **不是**「技能」组的一部分（B3：技能 = 内置工具）—— 所以另起一组，\n           ⛔ 别往下一组（「技能」）里塞。\n           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，\n           于是本组从第 3 位**上提到第 2 位**（提示词之后、技能之前）。编号仍叫 2b ——\n           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句\"不对应 PRD 编号\"）。\n           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），\n           本组只做**本空间粒度的停用/恢复**（减法）。\n           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，\n           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。\n\n           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**\n           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：\n           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。\n           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。\n\n           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）\n           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到\"平台一个包都没有\"这句假话）。 -->\n      <details v-if=\"app.extCatalog\" class=\"cfg-grp\" open>\n        <summary>\n          外部能力包<span class=\"cfg-n\">{{ extOnCount }}/{{ extTotal }}</span>\n        </summary>\n        <div class=\"cfg-in\">\n          <p class=\"cfg-lead\">\n            平台接入的<strong>第三方能力包</strong>。取消勾选 = <strong>本空间停用</strong>它\n            （只影响本空间，改完自动保存）；恢复就在同一行再勾回来。\n            —— **对话里让不让模型调它们，就是在这里决定的**（这里是唯一入口，\n            「可用能力」屏只呈现不开关）。\n          </p>\n\n          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->\n          <div v-if=\"!app.extCatalogLoaded\" class=\"cfg-none\">正在读取外部能力包清单…</div>\n          <div v-else-if=\"!app.extCatalog.length\" class=\"cfg-none\">\n            平台还没有接入任何外部能力包。\n          </div>\n\n          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，\n               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。\n               目录只负责\"有哪些、平台侧各自挡在哪一层\"，状态归 `agentCfg`。\n               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，\n               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：\n               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，\n               不给框就等于那个键永远清不掉。 -->\n          <label v-for=\"r in app.extCatalog\" :key=\"r.key\" class=\"cfg-tool\"\n                 :class=\"{ off: isExtOff(r.key) }\" :title=\"r.key\">\n            <input v-if=\"canToggleExt(r)\" type=\"checkbox\" :checked=\"!isExtOff(r.key)\"\n                   @change=\"toggleExtSkill(r)\">\n            <span class=\"cfg-tool-nm\">{{ r.name || r.skill_id }}</span>\n            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个\"点了没有任何作用的框\"\n                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。\n                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」\n                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），\n                 ⛔ 别用 `.cfg-miss`：那会让人去\"处理\"一件他处理不了的事。 -->\n            <span v-if=\"extBlockedOther(r).length\" class=\"cfg-note\">\n              装不上：{{ extBlockedText(r) }}\n            </span>\n            <code>{{ r.key }}</code>\n          </label>\n        </div>\n      </details>\n\n" + "      </details>\n\n      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════"],
  ], ["它排在「技能」**之上**"]],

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

  ["M11 码表缺 pack_gone", "src/components/AgentConfigPanel.vue", [
    ["  pack_gone: '平台配置里已经没有这个能力包了',\n",
     ""],
  ], ["10 个码"]],

  ["M11c 码表缺 pack_gone_unknown", "src/components/AgentConfigPanel.vue", [
    ["  pack_gone_unknown: '读不到平台配置，无法判断它还在不在（取消停用即可清掉这条）',\n",
     ""],
  ], ["10 个码"]],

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
