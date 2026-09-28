/* 任务到头时界面对用户说的那几句 —— 必须与**事实**一致。
 *
 * 本文件守 2026-09-28 用户报障带出来的**两句话**，它们是两个独立的缺陷：
 *
 *   ① `TaskCard.vue`「不等了」旁边那句：「采集会在后台继续跑完」+「要停它去哪儿点」。
 *      用户点完「不等了」看到采集还在跑，问「为啥后台还在跑」。原状是这句话**只写在
 *      按钮的 `title` 里**（悬停才看得见）——而报障时那句 `title` 里**已经写着**
 *      「不会取消那条采集任务」，他仍然读成了「暂停」。⇒ 结论：必须**常显**。
 *   ② `ChatView.vue` 的终局小结：`status === 'completed'` **不许单独作数**。
 *      它唯一的意思是「模型把话说完了」，而模型如实回答「我没等到那件事，状态未知」时
 *      **照样为真** ⇒ 只看它就会把残缺的一轮说成「已完成」（用户报障的原句）。
 *      服务端 `alerts/task_notice.py` 的站内/站外两份**同一条判据**（那边由 pytest 守）。
 *
 * ## 🔴 为什么这里用**源码切片**，而 `taskcard_replayable_check.js` 用 AST 遍历
 *
 * 那两个判据都是**字面源码串**（`const done = row.status === 'completed' && !row.unfinished`），
 * 不是"某个选择器匹配上了没有"。用 AST 去认「这个三元表达式的判据里有没有
 * `!x.unfinished`」等于把一半的语义再实现一遍 —— 那才是会漂的东西。
 * ⇒ 这里做的是 `false-green-test-traps` 里那种**文本钉**（与 py 侧扫 `loop.py` 同款）：
 *   `count(串) === 1` 或 `∈ / ∉`，判据本身也是可被人一眼读懂的。
 * ⚠️ 但**注释要排除掉** —— 否则「把判据写在注释里」就能让断言变绿。
 *   `stripComments` 用的是 babel 的 `ast.comments` 各自的**区间**（⛔ 不用正则剥 `//`：
 *   ChatView 里有 `https://` 这样的串，正则剥法会把代码一起吃掉）。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = 结构核对 + 变异（`checks/mutate.js`）。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const ELEM = 1, TEXT = 2, COMMENT = 3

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
 *  （没有 `.content`）⇒ 只有 `loc.source` 是原文。 */
function propSource(node, name, argName) {
  const p = (node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}

/** 静态属性与绑定属性**都**取（`title="…"` 是静态的那种，`propSource` 认不到）。 */
function attrValue(node, name) {
  const p = (node.props || []).find(x =>
    (x.type === 6 && x.name === name) || (x.type === 7 && x.name === name))
  if (!p) return null
  if (p.type === 6) return p.value ? p.value.content : ''
  return p.loc ? p.loc.source : null
}

/** 元素的**可见文本**（只收 TEXT 节点 ⇒ 注释、属性、表达式**都不是**它）。
 *  🔴 这正是 ① 要的那个区分：「只写在 `title` 里」/「只写在注释里」都过不了这一关。 */
function visibleText(el) {
  let s = ''
  walk(el, n => { if (n.type === TEXT) s += n.content })
  return s
}

// ══ ① TaskCard.vue：「不等了」旁边那句必须是**常显**的，且给出出口 ═══════════════
{
  const rel = 'src/components/TaskCard.vue'
  const src = fs.readFileSync(path.join(ROOT, rel), 'utf8')
  const { descriptor, errors } = sfc.parse(src, { filename: rel })
  assert(errors.length === 0, `① ${rel} 解析无错` + (errors.length ? ' —— ' + errors[0].message : ''))

  const tpl = descriptor.template && descriptor.template.ast
  const blocks = []
  walk(tpl, n => { if (n.type === ELEM && propSource(n, 'if') === 'v-if="waiting"') blocks.push(n) })
  assert(blocks.length === 1, `① 找到唯一的「正在等采集」说明块（实得 ${blocks.length}）`)

  if (blocks.length === 1) {
    const t = visibleText(blocks[0])
    assert(/采集会在后台继续跑完/.test(t),
      `① 说明块的**可见文本**里写着「采集会在后台继续跑完」` +
      `（⛔ 只写在 title / 注释里过不了这关：报障时那句 title 里已经有了，他还是没看见。` +
      `实得可见文本 ${JSON.stringify(t)}）`)
    assert(/爬虫采集/.test(t) && /任务历史/.test(t),
      '① 说明块的可见文本给出了**去哪儿停**（「爬虫采集」→ 任务历史）')
  }

  // 🔴 说明块与按钮**同源**：两者的条件表达式都必须是 `waiting_event`。
  //    不同源的后果是「按钮在、警告不在」（或者反过来）—— 而报障那一刻正是前者。
  assert((src.match(/const waiting = computed\(\(\) => props\.task\.status === 'waiting_event'\)/g) || []).length === 1,
    '① `waiting` 的判据是 `status === \'waiting_event\'`（说明块按它显示）')
  assert(/skip: st === 'waiting_event',/.test(src),
    '① `can.skip`（「不等了」按钮）的判据同源 = `waiting_event` —— 两者必须同时出现')

  const skipBtn = []
  walk(tpl, n => { if (n.type === ELEM && propSource(n, 'if') === 'v-if="can.skip"') skipBtn.push(n) })
  assert(skipBtn.length === 1, `① 找到「不等了」按钮（实得 ${skipBtn.length}）`)
  if (skipBtn.length === 1) {
    const title = attrValue(skipBtn[0], 'title') || ''
    // 🔴 判据是**顺序**而不是「有没有」：那句注释写的是「别把『不会取消』
    //    埋在句子末尾」—— 因为埋在末尾正是报障那次没被读到的形状。
    assert(title.indexOf('采集本身会继续跑完') >= 0
      && title.indexOf('采集本身会继续跑完') < title.indexOf('爬虫采集'),
      `① 按钮的 title **开头**就说代价（在"去哪儿停"之前）：${JSON.stringify(title)}`)
    assert(/爬虫采集/.test(title), '① 按钮的 title 也给出真正能停它的地方')
  }
}

// ══ ② ChatView.vue：`completed` 不许单独作数 ══════════════════════════════════
{
  const rel = 'src/views/ChatView.vue'
  const raw = fs.readFileSync(path.join(ROOT, rel), 'utf8')
  const { descriptor, errors } = sfc.parse(raw, { filename: rel })
  assert(errors.length === 0, `② ${rel} 解析无错` + (errors.length ? ' —— ' + errors[0].message : ''))

  const script = sfc.compileScript(descriptor, { id: 'x' }).content
  const ast = parser.parse(script, { sourceType: 'module', plugins: ['jsx'] })

  // 🔴 剥注释：⛔ 不能用正则剥 `//`（`https://` 会被吃掉），用 babel 给每个注释的**区间**。
  const ranges = (ast.comments || []).map(c => [c.start, c.end]).sort((a, b) => a[0] - b[0])
  let code = '', pos = 0
  for (const [s, e] of ranges) { if (s < pos) continue; code += script.slice(pos, s); pos = e }
  code += script.slice(pos)

  const count = (s) => code.split(s).length - 1

  // 两处：`note()`（终局小结）与 `onTaskEnd` 里那次 `m.unfinished = …`。
  assert(count("row.status === 'completed' && !row.unfinished") === 2, (
    `② 「`+'`completed`'+` 还要再看 `+'`unfinished`'+`」这条判据必须**两处都在**（实得 ` +
    `${count("row.status === 'completed' && !row.unfinished")} 处）—— ` +
    '少一处就有一处会把「模型说它不知道」说成「已完成」，而这一句正是用户报障的原句'))

  assert(count("done ? '已完成' : '已结束'") === 1,
    '② 小结那一行必须按 `done`（= completed 且没有 unfinished）分档')
  assert(count("row.status === 'completed' ? '已完成'") === 0, (
    '② ⛔「只看 `status` 就断言已完成」的**原形不在**（它正是用户报障的那句，' +
    '⛔ 也不许用同义词替换 —— 被用户引用的就是「已完成」三个字）'))

  // 🔴 脚本里 `row.status === 'completed'` **一共只该有三处**，且其中两处必须带守卫：
  //   · `note()` 里的 `done`            —— 带守卫（小结那一行按它分档）
  //   · `onTaskEnd` 里的 `m.unfinished` —— 带守卫（别的线程跑完时屏幕上那行说明）
  //   · 重画那一支（`if (row.status === 'completed' && sameThread …)`）—— **刻意不带**：
  //     它只负责"去服务端重画"，而重画回来的轮次自带 `unfinished` 页脚
  //     （模板 `:160` 那块），诚实性由那一处负责；在这里加守卫反而会把
  //     「跑完但残缺」的答案**整段丢掉不显示**。
  // ⇒ 这条 count 的意义是：**加新分支时必须回到这里想一次**
  //   「我这次拿 `completed` 判的东西，需不需要先看 `unfinished`」。
  //   多一处就红，是刻意的（本仓对"见过面才好改"的既有做法）。
  assert(count("row.status === 'completed'") === 3, (
    `② 脚本里按 \`completed\` 分支的地方是 3 处（重画那一处刻意不带守卫，见注释），` +
    `实得 ${count("row.status === 'completed'")} —— 新加的那一处需不需要先看 \`unfinished\`？`))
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
// 🔴 `red` 是**这条变异该让检查报出哪一句**（子串）。装置会核对"红的正是这一条"，
//    所以每条都必须写清 —— 写空的话「红了但红的不是这条」不会被发现。
const MUTATIONS = [
  ['M1 说明块改成条件恒假（警告跟着按钮一起消失）', 'src/components/TaskCard.vue',
   [['<div v-if="waiting" class="tk-dim">', '<div v-if="false" class="tk-dim">']],
   '找到唯一的「正在等采集」说明块'],

  // 🔴 M2 的 red 是**可见文本**那一条，⛔ 不是「找到唯一的说明块」——
  //    删掉这句话不会让那个块消失（它会以剩下那两行继续存在）。
  //    ⚠️ 写错过一次：旧稿的 red 是 `没有常显`，那是我改措辞**之前**的句子
  //    ⇒ 装置报「红了，但红的不是这条」。这正是它该报的（`red` 是**子串匹配**，
  //    改文案时必须回到这里同步）。
  ['M2 常显那句挪回 title（回到报障前的原状）', 'src/components/TaskCard.vue',
   [['      ⚠️ 「不等了」只是让你这条对话不必再等，<strong>采集会在后台继续跑完</strong>\n' +
     '      —— 要停它请到「爬虫采集」→ 任务历史，对 <code>#{{ task.await_ref || \'?\' }}</code> 点「暂停」或「终止」。\n', '']],
   '说明块的**可见文本**里写着'],

  ['M3 说明块的判据与按钮的判据分家（按钮在、警告不在）', 'src/components/TaskCard.vue',
   [["skip: st === 'waiting_event',", "skip: st === 'paused',"]],
   '的判据同源'],

  ['M4 终局小结只看 status（用户报障的原样复现）', 'src/views/ChatView.vue',
   [["const done = row.status === 'completed' && !row.unfinished",
     "const done = row.status === 'completed'"]],
   '这条判据必须**两处都在**'],

  ['M5 小结那行退回「completed 就说已完成」的原形', 'src/views/ChatView.vue',
   [["who + (done ? '已完成' : '已结束')", "who + (row.status === 'completed' ? '已完成' : '已结束')"]],
   '原形'],
]
