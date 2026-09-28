/* 等待采集的进度条：**三档不同形**（2026-09-28）。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = SFC AST 结构核对 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 这条判据要守的东西
 *
 * 用户：「目前爬虫的进度能同步到调度这边吗？…**不要数字，显示百分比**是不是更好呢」。
 * 服务端把那条 run 的实况（`detail_total` / `detail_started`）读时附在任务行上
 * （`api/routes_agent.py::_with_await_progress`），本文件守的是**前端怎么把它翻译成三档**：
 *
 *   · **没有 `await_progress` 键** ⇒ 不定条 +「采集进行中…」
 *   · `{"total": 0, …}`          ⇒ 不定条 +「正在准备抓取…」
 *   · `total > 0`                ⇒ **真百分比**
 *
 * 🔴 合并任意两档**不会报错、不会少字段**，只会让界面**多说一句它不知道的话**。
 *    最贵的一档是把「本地拿不到实况」渲染成 0% —— 那是在替一条根本没读到的采集作证。
 * 🔴 另一条容易被"顺手改回去"的：百分比必须 `Math.floor`。`Math.round(199/200*100)`
 *    是 **100%**，条走到头而任务还在跑 —— 与上面同一类假话，只是发生在末端。
 *
 * ⚠️ 判据是 `frontend-agent/src/components/TaskCard.vue` 的**真文件**（⛔ 无 argv 覆盖开关）。
 */
const fs = require('fs')
const path = require('path')
// 按本文件位置推导：`frontend-agent/checks/x.js` ⇒ ROOT = frontend-agent/（⛔ 不写死绝对路径）。
const ROOT = path.join(__dirname, '..')
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const ELEM = 1, TEXT = 2, EXPR = 4

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = node[k]
    if (Array.isArray(v)) v.forEach(n => walk(n, fn))
    else if (v) walk(v, fn)
  }
}

/** 绑定属性的**原文**（`exp` 常是 COMPOUND_EXPRESSION，没有 `.content` ⇒ 只有 `loc.source` 可靠）。 */
function propSource(node, name, argName) {
  const p = (node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}

/** 取 `const <name> = …` 那个声明符的源码切片。
 *  ⚠️ `progress` 是 `computed(() => …)`，**不是** FunctionDeclaration —— 照抄
 *  `taskcard_replayable_check.js` 里那把按函数声明收的 `fns` 表会**一个都取不到**，
 *  而取不到的后果是整段断言静默跳过（剩下的全绿）。所以取完必须有一条存在性断言。 */
function varSource(js, script, name) {
  let out = null
  ;(function scan(n) {
    if (!n || typeof n !== 'object' || out) return
    if (n.type === 'VariableDeclaration') {
      for (const d of n.declarations || []) {
        if (d.id && d.id.name === name) { out = script.slice(d.start, d.end); return }
      }
    }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      scan(n[k])
      if (out) return
    }
  })(js)
  return out
}

const rel = 'src/components/TaskCard.vue'
const src = fs.readFileSync(path.join(ROOT, rel), 'utf8')
const { descriptor, errors } = sfc.parse(src, { filename: rel })
assert(errors.length === 0, 'SFC 解析无错' + (errors.length ? ' —— ' + errors[0].message : ''))

// ══ ① 脚本：`progress` 的三档判据 ═════════════════════════════════════════════
const script = sfc.compileScript(descriptor, { id: 'x' }).content
const js = parser.parse(script, { sourceType: 'module', plugins: ['jsx'] })

const raw = varSource(js, script, 'progress')
assert(!!raw, '① 提取到了 progress 这个 computed（阳性对照：取不到时下面整段会静默跳过）')

if (raw) {
  // 归一空白：判据钉的是**语义**，⛔ 不是格式化（重排一次缩进就红是坏判据）。
  const f = raw.replace(/\s+/g, ' ')

  assert(/if \(props\.task\.status !== 'waiting_event'\) return null/.test(f),
    '① 非等待期返回 null（这张卡压根不该画进度条）')

  // 🔴 缺键 ≠ 0%：它可能是「那条 run 已收尾」或「由另一个副本在跑」—— 两件都只是"不知道"。
  assert(/if \(!p\) return \{ pct: null/.test(f),
    `① 缺 await_progress 时回**不定档**（pct: null），⛔ 不是 0 —— 实得 ${JSON.stringify(raw.slice(0, 90))}`)

  // 🔴 0/0 不是 100%，是"还没有分母"。
  assert(/if \(total <= 0\) return \{ pct: null/.test(f),
    '① 分母为 0（还没进详情阶段）时回**不定档**，⛔ 不是 100%，也不是 0%')

  assert(/Math\.max\(0, Math\.min\(total/.test(f),
    '① 分子被夹在 [0, total]（越界值时不会画出 >100% 的条）')

  assert(/Math\.floor\(/.test(f) && !/Math\.round\(/.test(f),
    '🔴 百分比用 Math.floor（⛔ 不是 round：199/200 会被 round 成 100%，条到头而任务还在跑）')

  assert(/pct \+ '%'/.test(f), '① 文案是**百分比**（用户拍板：不要条数）')
  assert(!/task\.await_progress\.(started|total)/.test(script),
    '① 原始计数（started/total）没有被当文案用 —— 只走 progress.text')
}

// ══ ② 模板：条的两处绑定必须**同一个判据** ═══════════════════════════════════
let progEl = null
const allProg = []
walk(descriptor.template.ast, n => {
  if (n.type !== ELEM || !n.props) return
  if (n.props.some(p => p.type === 6 && p.name === 'class'
    && p.value && /\btk-prog\b/.test(p.value.content || ''))) allProg.push(n)
})
// 🔴 只取**外层**那个（`.tk-prog`）：`.tk-prog-bar` / `.tk-prog-fill` 也命中 `\btk-prog\b`
//    的子串吗？不 —— `\b` 在 `-` 后成立，`tk-prog-bar` 里 `tk-prog` 后面是 `-`…
//    ⚠️ 所以这里**必须**按"恰好是这个类名"判，否则会把里层两个也收进来，`allProg.length`
//    变成 3，下面那些 `=== 1` 的断言就成了在**三个**元素上碰运气。
const exact = allProg.filter(n => (n.props || []).some(p => p.type === 6 && p.name === 'class'
  && p.value && /(^|\s)tk-prog(\s|$)/.test(p.value.content || '')))
assert(exact.length === 1, `② 找到唯一的 .tk-prog 容器（找到 ${exact.length} / 命中 ${allProg.length}）`)
if (exact.length === 1) {
  progEl = exact[0]
  // ⚠️ `loc.source` 是**整条指令**（`v-if="progress"`），⛔ 不是属性值 —— 判据要写成
  //    「这串里正好是那个表达式」，写成 `=== 'progress'` 会永远红（我第一版就写错了）。
  assert(/^v-if="progress"$/.test(propSource(progEl, 'if') || ''),
    `② 容器的 v-if 是 progress（实得 ${JSON.stringify(propSource(progEl, 'if'))}）`)

  // 里层的条与填充都在容器里
  const bar = []
  walk(progEl, n => {
    if (n.type === ELEM && n.props && n.props.some(p => p.type === 6 && p.name === 'class'
      && p.value && /(^|\s)tk-prog-bar(\s|$)/.test(p.value.content || ''))) bar.push(n)
  })
  assert(bar.length === 1, `② 容器里有一个 .tk-prog-bar（找到 ${bar.length}）`)

  // 填充条：class 与 width **同一个判据**（`progress.pct === null`）。
  // 🔴 两处各写各的（比如 class 判 null、width 判 `> 0`）会让"条是流动的、宽度却是 100%"
  //    这种自相矛盾的画面出现，而两边都"没错"。
  const fill = []
  walk(progEl, n => {
    if (n.type === ELEM && n.props && n.props.some(p => p.type === 6 && p.name === 'class'
      && p.value && /(^|\s)tk-prog-fill(\s|$)/.test(p.value.content || ''))) fill.push(n)
  })
  assert(fill.length === 1, `② 容器里有一个 .tk-prog-fill（找到 ${fill.length}）`)
  if (fill.length === 1) {
    const cls = propSource(fill[0], 'bind', 'class')
    const style = propSource(fill[0], 'bind', 'style')
    assert(cls !== null && /indet/.test(cls) && /progress\.pct === null/.test(cls),
      `② 不定档由 class 表达，判据是 progress.pct === null（实得 ${JSON.stringify(cls)}）`)
    assert(style !== null && /progress\.pct === null \? null/.test(style)
      && /width/.test(style),
      `② 宽度走**同一个**判据（实得 ${JSON.stringify(style)}）`)
    assert(!/width:\s*0/.test(style),
      '🔴 ⛔ 不定档不许用"0% 宽的条"冒充 —— 那会被读成「卡住了」，正好说反')
  }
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
const MUTATIONS = [
  ['P1 缺键按 0% 渲染（把「不知道」并进「还没有分母」）', 'src/components/TaskCard.vue',
   [["if (!p) return { pct: null, text: '采集进行中…' }",
     "if (!p) return { pct: 0, text: '0%' }"]],
   '缺 await_progress 时回**不定档**'],

  ['P2 零分母按 100% 渲染（0/0）', 'src/components/TaskCard.vue',
   [["if (total <= 0) return { pct: null, text: '正在准备抓取…' }", '']],
   '分母为 0（还没进详情阶段）时回**不定档**'],

  ['P3 百分比改回 Math.round', 'src/components/TaskCard.vue',
   [['Math.floor(started / total * 100)', 'Math.round(started / total * 100)']],
   '百分比用 Math.floor'],

  ['P4 不定档改用「0% 宽的条」冒充', 'src/components/TaskCard.vue',
   [[':style="progress.pct === null ? null : { width: progress.pct + \'%\' }"',
     ':style="{ width: (progress.pct || 0) + \'%\' }"']],
   '宽度走**同一个**判据'],

  ['P5 非等待期也画（状态闸删掉）', 'src/components/TaskCard.vue',
   [["if (props.task.status !== 'waiting_event') return null", '']],
   '非等待期返回 null'],
]
