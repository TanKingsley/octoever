/* P2 §11.3 结构检查：确认卡片按 `replayable` 分两档。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = SFC AST 结构核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * 🔴 2026-09-28 从 `/tmp/taskcard_replayable_check.js` 搬进仓库（纯搬运，23 条一字未改）。
 *   搬的理由：它钉的是 `write_op == "create" ⇒ replayable is False` 那条不变式的**读面**
 *   （`replayable` / `approveTitle` 两档文案），而 `checks/` 原先**完全没有**这块覆盖；
 *   留在 `/tmp` 就意味着「换会话即消失」，`write_tools_mutate.py` 已经这么丢过一次。
 * ⚠️ 判据是 `frontend-agent/src/components/TaskCard.vue` 的**真文件**（⛔ 无 argv 覆盖开关）。
 */
const fs = require('fs')
const path = require('path')
// 🔴 从 `/tmp` 搬进仓库时**去硬化**（2026-09-28）：原来写死本机绝对路径，在 CI / 别人机器上必炸。改为按本文件位置推导：
//    `frontend-agent/checks/x.js` ⇒ ROOT = frontend-agent/。
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const ELEM = 1, TEXT = 2, EXPR = 4, COMPOUND = 8, IF = 9, FOR = 11

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = node[k]
    if (Array.isArray(v)) v.forEach(n => walk(n, fn))
    else if (v) walk(v, fn)
  }
}

/** `v-if` / `v-for` / `:title` 的**原文**。🔴 `exp` 常是 COMPOUND_EXPRESSION
 *  （没有 `.content`）⇒ 只有 `loc.source` 是原文。⛔ 别用 `test(src)` 匹配全文。 */
function propSource(node, name, argName) {
  const p = (node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}

const rel = 'src/components/TaskCard.vue'
const src = fs.readFileSync(path.join(ROOT, rel), 'utf8')
const { descriptor, errors } = sfc.parse(src, { filename: rel })
assert(errors.length === 0, `SFC 解析无错` + (errors.length ? ' —— ' + errors[0].message : ''))

// ══ ① 脚本：`canReplay` 必须**严格**比 `=== true`（fail-closed）══════════════
const script = sfc.compileScript(descriptor, { id: 'x' }).content
const js = parser.parse(script, { sourceType: 'module', plugins: ['jsx'] })
const fns = {}
;(function findFns(n) {
  if (!n || typeof n !== 'object') return
  if (n.type === 'FunctionDeclaration' && n.id) {
    fns[n.id.name] = script.slice(n.start, n.end)
  }
  for (const k of Object.keys(n)) {
    if (k === 'loc' || k === 'start' || k === 'end') continue
    findFns(n[k])
  }
})(js)

assert(!!fns.canReplay, '① 脚本里有 canReplay 函数')
assert(!!fns.approveTitle, '① 脚本里有 approveTitle 函数')
if (fns.canReplay) {
  // 🔴 严格比较：`d.replayable === true`。写成 truthy（`return d.replayable`）的话，
  //    后端若哪天回一个字符串 `"false"`（JSON 里不可能，但 API 形状会变）就会**说轻**。
  assert(/===\s*true/.test(fns.canReplay),
    '① canReplay 用严格 === true 判定（fail-closed，⛔ 不是 truthy）')
  assert(/d\s*&&\s*d\.replayable/.test(fns.canReplay),
    '① canReplay 先判 d 存在（待决行缺字段时不抛）')
}
if (fns.approveTitle) {
  assert(/canReplay\s*\(/.test(fns.approveTitle), '① approveTitle 的判据来自 canReplay（唯一实现）')
  assert(/不可撤销/.test(fns.approveTitle), '① approveTitle 的兜底那档写着「不可撤销」')
  assert(/可安全重放|幂等/.test(fns.approveTitle), '① approveTitle 的幂等那档写着「幂等 / 可安全重放」')
}

// ══ ② 模板：批准按钮的 title 走函数，⛔ 不是写死的串 ════════════════════════
let approveBtn = null
walk(descriptor.template.ast, n => {
  if (n.type !== ELEM || !n.props) return
  const hasApprove = n.props.some(p => p.type === 7 && p.name === 'on'
    && p.arg && p.arg.content === 'click' && /approve\s*\(/.test(p.exp ? p.exp.loc.source : ''))
  if (hasApprove && (n.children || []).some(c => c.type === TEXT && /批准并执行/.test(c.content || ''))) {
    approveBtn = n
  }
})
assert(!!approveBtn, '② 找到了「批准并执行」按钮（提取器真的取到了，否则下面全是假绿）')
if (approveBtn) {
  const title = propSource(approveBtn, 'bind', 'title')
  assert(title !== null, '② 批准按钮有一个 :title 绑定')
  assert(title && /approveTitle\s*\(/.test(title),
    `② :title 走 approveTitle()（实得 ${JSON.stringify(title)}）`)
  // 🔴 反向：⛔ 不许再出现**写死**的那句（原实现就是它）
  assert(!/title="批准：这次调用会真的执行（不可撤销）"/.test(src),
    '② 写死的那句 title 已经删掉（否则编译后它是死的，见 M2 变异）')
}

// ══ ③ 说明那段必须**分两支**，且「不可撤销」只活在非幂等那一支里 ══════════════
/** 祖先链（含自身）。 */
const parents = new Map()
walk(descriptor.template.ast, n => {
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = n[k]
    const kids = Array.isArray(v) ? v : (v ? [v] : [])
    kids.forEach(c => parents.set(c, n))
  }
})
function ancestors(n) {
  const out = []
  for (let c = n; c; c = parents.get(c)) out.push(c)
  return out
}
const allDims = []
walk(descriptor.template.ast, n => {
  if (n.type !== ELEM || !n.props) return
  if ((n.props || []).some(p => p.type === 6 && p.name === 'class'
    && p.value && /\btk-dim\b/.test(p.value.content || ''))) allDims.push(n)
})
// 🔴 本文件里有两个 `.tk-dim`（另一个在别的分支）⇒ 只认**待决项那一支**里的，
//    拿"文件里第一处"去断言就是**测错了对象**（而且会恒绿）。
const dims = allDims.filter(n => ancestors(n).some(a =>
  (a.props || []).some(p => p.type === 7 && p.name === 'for'
    && /\bpendings\b/.test(p.loc ? p.loc.source : ''))))
assert(allDims.length >= 3, `③ 阳性对照：文件里至少有三个 .tk-dim（实得 ${allDims.length}）`)

// 🆕 批 11 · V3 把待决项里的 `.tk-dim` 从一处变成两处：**理由段**（`v-if="d.reason"`）
//    与**说明段**（可重放/不可撤销那两支）。⇒ 按 `v-if` 的判据分开认，⛔ 别再数"第几处"。
const whyDims = dims.filter(n => /d\.reason\b/.test(propSource(n, 'if') || ''))
const explDims = dims.filter(n => !/d\.reason\b/.test(propSource(n, 'if') || ''))
assert(dims.length === 2, `③ 待决项里恰好两处 .tk-dim（理由段 + 说明段）（找到 ${dims.length}）`)

// 🔴 理由段必须**有闸门**：`reason` 空串是正常取值（工具自带的确认没有政策原因）
//    ⇒ 少那个 `v-if`，每一张待决卡上都会多出一条**空白**的说明行。
assert(whyDims.length === 1, `③ 唯一一处**政策理由**段，且带 v-if（找到 ${whyDims.length}）`)
if (whyDims.length === 1) {
  const src = propSource(whyDims[0], 'if')
  assert(!!src && /d\.reason\b/.test(src), `③ 理由段的闸门是 d.reason（实得 ${JSON.stringify(src)}）`)
  // 码那半单独判：`reason_code` 只用来决定**挂不挂「政策拦截」那个词**。
  let codeIf = null
  walk(whyDims[0], n => { const s = propSource(n, 'if'); if (s && /d\.reason_code\b/.test(s)) codeIf = s })
  assert(!!codeIf, '③ 「政策拦截」那个词挂在 d.reason_code 上（⛔ 不是无条件写死）')
}

assert(explDims.length === 1, `③ 找到唯一一处**待决项里**的 .tk-dim 说明（找到 ${explDims.length}）`)
if (explDims.length === 1) {
  const dim = explDims[0]
  const kids = dim.children || []
  const ifBranches = []
  walk(dim, n => {
    const s = propSource(n, 'if')
    if (s) ifBranches.push(s)
  })
  assert(ifBranches.length === 1, `③ 说明段里有恰好一条 v-if（找到 ${ifBranches.length}）`)
  assert(ifBranches.length === 1 && /canReplay\s*\(/.test(ifBranches[0]),
    `③ 那条 v-if 的判据是 canReplay(...)（实得 ${JSON.stringify(ifBranches[0])}）`)

  // 两个 `<template>` 支（if / else），且「不可撤销」在 else 那一支里
  const branches = kids.filter(c => c.type === ELEM && c.tag === 'template')
  assert(branches.length === 2, `③ 说明段有两个 <template> 支（找到 ${branches.length}）`)
  const txt = b => {
    let s = ''
    walk(b, n => { if (n.type === TEXT) s += n.content })
    return s
  }
  if (branches.length === 2) {
    const [a, b] = branches
    assert(propSource(a, 'if') !== null, '③ 第一支带 v-if')
    const elseBranch = dim.children.find(c => c.type === ELEM && c.tag === 'template'
      && (c.props || []).some(p => p.type === 7 && p.name === 'else'))
    assert(!!elseBranch, '③ 存在 v-else 支（⛔ 缺了它，「不可撤销」那句话就没了）')
    assert(/重放|幂等/.test(txt(a)), `③ 幂等那支写着「可重放/幂等」（实得 ${JSON.stringify(txt(a))}）`)
    if (elseBranch) {
      assert(/不可撤销/.test(txt(elseBranch)), '③ 不可撤销那句话在 v-else 支里')
    }
    // 🔴 最关键的一条：把「不可撤销」写成**无条件**的（原来就是这样）⇒ 这里必须红
    const unconditional = /不可撤销/.test(txt(a))
    assert(!unconditional, '③ ⛔「不可撤销」不许出现在幂等那一支里（那是假描述）')
  }
  // 拒绝那句话是两支**共有**的（不许被顺手删掉）
  assert(/跳过这一次/.test(txt(dim)), '③ 「拒绝只是跳过这一次」还在')
}

// ══ ④ 🆕 2026-11-06：产出文件的工具，卡片要**说清这一次会新增什么** ══════════
// 用户报障「问一次出两份」：模型先导一版、自查后又补一版，而两张审批卡都只写
// `file_export` ⇒ 看不出第二次会**再产生**一份新文件（平台刻意不覆盖）。
// 判据分两半：脚本里怎么算（后果与份数），模板里挂在哪（⛔ 不许无条件渲染）。
assert(!!fns.exportTarget, '④ 脚本里有 exportTarget 函数（答"这一次会生成什么"）')
assert(!!fns.priorFiles, '④ 脚本里有 priorFiles 函数（答"这是第几份"）')
if (fns.exportTarget) {
  assert(/d\.args/.test(fns.exportTarget) && /d\.tool/.test(fns.exportTarget),
    '④ exportTarget 读的是 `d.args` / `d.tool`（服务端送来的待决行本身）')
  assert(/file_export/.test(fns.exportTarget) && /report_generate/.test(fns.exportTarget),
    '④ exportTarget 认**两类**产出文件的工具（file_export / report_generate）')
  // 🔴 认不出的工具必须回**空串**（模板据此整行不渲染）—— ⛔ 不许编一个"新文件"。
  assert(/return\s*''/.test(fns.exportTarget),
    '④ exportTarget 对认不出的工具回空串（缺事实时不编后果）')
}
if (fns.priorFiles) {
  assert(/d\.prior_approved/.test(fns.priorFiles),
    '④ priorFiles 读的是服务端现算的 `d.prior_approved`（⛔ 不是前端自己数按钮）')
  assert(/typeof\s+\w+\s*===\s*'number'/.test(fns.priorFiles),
    '④ priorFiles 只认数字（缺键/字符串 ⇒ 退回 0，⛔ 不猜一个更大的数）')
  // 🔴 回落值必须是 **0**。写成 `: 1`（"读不到就当他导过一次"）会让**首次**导出
  //    显示「本轮已生成 1 份，这将是第 2 份」—— 用户会以为已经重复了。
  assert(/\?\s*n\s*:\s*0\s*\}/.test(fns.priorFiles),
    '④ 读不到的回落值是 0（首次导出就明说"这是第 1 份"，⛔ 不虚报）')
}

// 模板：那一行挂 `v-if="exportTarget(d)"`，⛔ 不是无条件渲染
const metaLine = []
walk(descriptor.template.ast, n => {
  if (n.type !== ELEM || !n.props) return
  if ((n.props || []).some(p => p.type === 6 && p.name === 'class'
    && p.value && /\btk-meta\b/.test(p.value.content || ''))) metaLine.push(n)
})
const exportLines = metaLine.filter(n => /exportTarget\s*\(/.test(propSource(n, 'if') || ''))
assert(exportLines.length === 1,
  `④ 唯一一行「将生成」文案，且闸门是 exportTarget(...)（找到 ${exportLines.length}）`)
if (exportLines.length === 1) {
  const line = exportLines[0]
  let text = ''
  walk(line, n => { if (n.type === TEXT) text += n.content })
  assert(/将生成/.test(text), '④ 那一行写着「将生成：<目标>」')
  assert(/第 1 份/.test(text) && /不覆盖/.test(text),
    '④ 首次导出那档说明「这是第 1 份、不覆盖已有的」')
  const priorBranch = []
  walk(line, n => {
    const s = propSource(n, 'if')
    if (s && /priorFiles\s*\(/.test(s)) priorBranch.push(s)
  })
  assert(priorBranch.length === 1,
    `④ 「本轮已生成 N 份」那档挂在 priorFiles(...) 上（找到 ${priorBranch.length}）`)
  assert(/第 \{\{\s*priorFiles\(d\)\s*\+\s*1\s*\}\}\s*份/.test(line.loc.source),
    '④ 已有 N 份时说「这将是第 N+1 份」（⛔ 不是重复说 N）')
}

// ══ ⑤ 🆕 2026-11-08：对话推送的卡片要**说清发给谁** ════════════════════════
// 发错人撤销不了（站内已写、邮件已出），而待决行上只有一个英文标识符 + 原始 JSON
// ⇒ 批准那一刻看不到"这条会到谁手里"。判据与「将生成」同构：脚本算、模板挂闸门。
assert(!!fns.notifyTarget, '⑤ 脚本里有 notifyTarget 函数（答"这一条会发给谁"）')
if (fns.notifyTarget) {
  assert(/d\.args/.test(fns.notifyTarget) && /d\.tool/.test(fns.notifyTarget),
    '⑤ notifyTarget 读的是 `d.args` / `d.tool`（服务端送来的待决行本身）')
  // 🔴 只认这一条工具：别的写工具（导出 / 采集 / 建提取任务）没有"收件人"这回事。
  assert(/send_notification/.test(fns.notifyTarget),
    '⑤ notifyTarget 只认 send_notification（⛔ 不能对所有写工具都挂一句"将发给"）')
  assert(/return\s*''/.test(fns.notifyTarget),
    '⑤ notifyTarget 对认不出的工具回空串（缺事实时不编后果）')
  assert(/@self/.test(fns.notifyTarget),
    '⑤ notifyTarget 把 `@self` 当成「你自己」（与服务端同一默认）')
}
const notifyLines = metaLine.filter(n => /notifyTarget\s*\(/.test(propSource(n, 'if') || ''))
assert(notifyLines.length === 1,
  `⑤ 唯一一行「将发给」文案，且闸门是 notifyTarget(...)（找到 ${notifyLines.length}）`)
if (notifyLines.length === 1) {
  let text = ''
  walk(notifyLines[0], n => { if (n.type === TEXT) text += n.content })
  assert(/将发给/.test(text), '⑤ 那一行写着「将发给：<收件人>」')
}

// ── 收尾 ────────────────────────────────────────────────────────────────────
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
  process.exit(1)
}
console.log(`\n全部 ${ok.length} 条通过`)

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// 原先住在 `/tmp/taskcard_mutate.js`（5 条）。收编时一字未改，只把 `red` 从
// 「旧驱动只判**红没红**」补成「红的是**哪一句**」—— 旧驱动打印第一条 ✗ 却不用它判。
//
// 🔴 M3 与 M4 的**原文相同、改法不同**（一个是删掉 v-else 支，一个是把它降级成
//    `<span>`）⇒ 它们是**两条**变异，⛔ 别当成重复合并掉。（下面 M6 的注释解释了
//    为什么这两条**各自都够不着**「不可撤销不许出现在幂等那一支里」。）
const MUTATIONS = [
  ['M1 canReplay 改成 truthy（不严格判 true）', 'src/components/TaskCard.vue',
   [['return d && d.replayable === true', 'return d && d.replayable']],
   'canReplay 用严格 === true 判定'],

  ['M2 :title 退回写死的串（函数成了死代码）', 'src/components/TaskCard.vue',
   [[':title="approveTitle(d)"', 'title="批准：这次调用会真的执行（不可撤销）"']],
   '走 approveTitle()'],

  // 🔴 M3/M4 的 red **不是**「存在 v-else 支」——那条断言够不着：
  //    它被 `if (branches.length === 2)` 包着（两个 `<template>` 支都在才去问谁是 else），
  //    而这两条变异各自都把支数打到 1 ⇒ 先红的是「说明段有两个 <template> 支」。
  //    ⛔ 别把它改成「存在 v-else 支」当作"更贴切"——那会落进
  //    「红了，但红的不是这条」，本器会当场报出来（这正是它该报的）。
  ['M3 删掉 v-else 支（非幂等那档没文案了）', 'src/components/TaskCard.vue',
   [['<template v-else>\n          批准之后这条调用会真的发出去，且不可撤销。\n        </template>', '']],
   '说明段有两个 <template> 支'],

  ['M4 「不可撤销」写成**无条件**的（回到改动前）', 'src/components/TaskCard.vue',
   [['<template v-else>\n          批准之后这条调用会真的发出去，且不可撤销。\n        </template>',
     '<span>批准之后这条调用会真的发出去，且不可撤销。</span>']],
   '说明段有两个 <template> 支'],

  ['M5 幂等那支也说成不可撤销（假描述）', 'src/components/TaskCard.vue',
   [['批准之后这条调用会真的发出去。这一步<strong>可以重放</strong>：重复执行的结果\n          相同，不会因为重跑多出第二次副作用。',
     '批准之后这条调用会真的发出去，且不可撤销。']],
   '可重放/幂等'],

  // 🔴 这条是**新补的**（2026-09-28 收编时发现的口子，不是从 `/tmp` 搬来的）：
  //    上面 5 条里**没有任何一条**能证明「⛔ 不可撤销不许出现在幂等那一支里」这条断言非空
  //    —— M4 想打的就是它，但 M4 先把支数打崩了（那句断言被 `branches.length === 2` 挡在外面，
  //    永远执行不到）。要够到它，必须**保住两个支**、只把那句话塞进 if 支。
  ['M6（新补）不可撤销混进幂等那一支（两支都保住）', 'src/components/TaskCard.vue',
   [['相同，不会因为重跑多出第二次副作用。', '相同，不会因为重跑多出第二次副作用，且不可撤销。']],
   '不许出现在幂等那一支里'],

  // 🆕 批 11 · V3。⚠️ 这两条各自够不着对方那条断言（一个打的是"有没有闸门"、
  //    一个打的是"闸门挂在哪个字段上"）⇒ **必须各留一条**。
  ['M7 理由段去掉 v-if（每张待决卡多一条空白行）', 'src/components/TaskCard.vue',
   [['<div v-if="d.reason" class="tk-dim">', '<div class="tk-dim">']],
   '唯一一处**政策理由**段'],  // 去掉 v-if ⇒ 这一处被归进"说明段"⇒ 先红的是这条

  ['M8 「政策拦截」那个词无条件写死（工具自带的确认也被标成政策拦截）',
   'src/components/TaskCard.vue',
   [['<template v-if="d.reason_code">政策拦截 · </template>', '政策拦截 · ']],
   '挂在 d.reason_code 上'],

  // 🆕 2026-11-06 · 产出文件那三档。⚠️ 三条各自打一条断言，⛔ 别合并：
  //    第一条打"有没有闸门"，第二条打"认不出时编不编"，第三条打"读不到时猜不猜"。
  ['M9 「将生成」那行去掉 v-if（每张审批卡都多一句编出来的后果）',
   'src/components/TaskCard.vue',
   [['<div v-if="exportTarget(d)" class="tk-meta">', '<div class="tk-meta">']],
   '唯一一行「将生成」文案'],

  ['M10 认不出的工具也编一个「新文件」（缺事实时谎报后果）',
   'src/components/TaskCard.vue',
   [["  return ''\n}", "  return '新文件'\n}"]],
   '对认不出的工具回空串'],

  ['M11 读不到 prior_approved 时当成第 1 份已生成（把首次导出说成第 2 份）',
   'src/components/TaskCard.vue',
   [["return typeof n === 'number' && n > 0 ? n : 0",
     "return typeof n === 'number' && n > 0 ? n : 1"]],
   '读不到的回落值是 0'],

  // 🆕 2026-11-08 · 对话推送。打的是"认不认工具"：去掉工具判断后，每张审批卡
  //    都会多一句编出来的收件人（导出卡上写"将发给：你自己"）。
  ['M12 「将发给」对所有工具都渲染（缺事实时谎报收件人）',
   'src/components/TaskCard.vue',
   [["  if (tool !== 'send_notification') return ''", '']],
   'notifyTarget 只认 send_notification'],
]
