// 结构性核对：「统计」屏（`src/views/AgentStatsView.vue`，2026-10-02 平台化路线图批 4）。
//
// 起因：这一屏是**只读的、超管专属的、全平台口径的**数字面 —— 它只有三件事会出错，
// 而三件都是**静默**的：
//   ① **口径漂了**：端点一旦顺手带上 `tenant_id`，全平台数字会静默变成"我自己的用量"
//      （服务端那句"不取调用者自己的租户"是有意的），而界面上没有任何痕迹；
//   ② **数字骗人**：没有样本时服务端给的是 `0.0` ⇒ 「0 次失败 / 0 次调用」会被画成
//      `占 0%`，读起来是"一次都没失败"；
//   ③ **分桶表跟不上**：服务端多一个失败说法，兜底桶非零却没人报 ⇒ 那批行被静默吞掉。
// 这三件事构建全绿、模板不报错、也**没有任何别的检查看得见**。
//
// ⚠️ 本脚本只读仓库文件，不写任何东西。
// ⚠️ 坑与 `trace_struct_check.js` 同源：静态 `class` 是 prop type 6；带 `v-if` 的元素
//    不是 type 1 而是 type 9（孩子叫 `branches`）—— 只按 type===1 走树会**整棵断掉**。
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
const { parse, compileTemplate } = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

/* ⚠️ 第五个坑（本文件现踩的）：`whitespace:'condense'`（默认）下，**带换行缩进的
   TEXT 节点会被包成 type 12 `TEXT_CALL`**，而不是 type 2 `TEXT` —— 它**没有 `.content`
   字符串**（`.content` 是个 JS 调用节点）。只认 type 2 的话，`<b>甲</b> —— 乙<b>丙</b>`
   里夹着的那两段文字会**整段消失**，摘要读起来像"我漏写了"。原文在 `loc.source` 里。 */
const T = { ROOT: 0, ELEMENT: 1, TEXT: 2, COMMENT: 3, INTERPOLATION: 5, IF: 9, IF_BRANCH: 10, FOR: 11, TEXT_CALL: 12 }

let bad = 0
function assert(cond, msg) {
  if (!cond) { bad++; console.log('  🔴 ' + msg) } else { console.log('  ✅ ' + msg) }
}

/* 变异清单（`node checks/mutate.js checks/agentstats_struct_check.js` 读它）。
   ⚠️ `mutate.js` 是**改真文件再立刻还原文**（无 `/tmp` 副本）；跑之前先 `--preflight`。
   ⚠️ CSS 在**仓根** ⇒ 目标路径带 `../`（`mutate.js` 按 `path.resolve(ROOT, target)` 解析）。 */
const MUTATIONS = [
  ['S1 端点带上 tenant_id（全平台数字静默变成"我自己的用量"）', 'src/stores/app.js',
    [["await api('/api/v1/admin/agent/stats' + (d ? '?days=' + encodeURIComponent(d) : ''))",
      "await api('/api/v1/admin/agent/stats?tenant_id=default' + (d ? '&days=' + encodeURIComponent(d) : ''))"]],
    '不取调用者自己的租户'],
  ['S2 加回 `_silent`（几秒的阻塞统计没有任何"它在算"的反馈）', 'src/stores/app.js',
    [["await api('/api/v1/admin/agent/stats' + (d ? '?days=' + encodeURIComponent(d) : ''))",
      "await api('/api/v1/admin/agent/stats' + (d ? '?days=' + encodeURIComponent(d) : ''), { _silent: true })"]],
    '顶栏进度条'],
  ['S3 兜底桶不再报警（没归类的行被静默吞掉）', 'src/views/AgentStatsView.vue',
    [['<div v-if="otherCount" class="chat-banner warn"', '<div v-if="false" class="chat-banner warn"']],
    '兜底桶'],
  ['S4 原文明细改成渲染计数（分桶的依据没了，只剩数字）', 'src/views/AgentStatsView.vue',
    [['<span class="stv-raw-x">{{ r.text }}</span>', '<span class="stv-raw-x">{{ r.count }}</span>']],
    '原文'],
  ['S5 分桶键名与后端分桶表脱钩（前端自己造桶）', 'src/views/AgentStatsView.vue',
    [['  await_unknown: ', '  await_unknown_x: ']],
    '逐字'],
  ['S6 pct 丢掉分母判据（0 次调用被画成「占 0%」）', 'src/lib/statfmt.js',
    [['  if (!denom) return DASH', '  if (false) return DASH']],
    '分母'],
  ['S7 num 把未知画成 0（"没数据"变成"是零"）', 'src/lib/statfmt.js',
    [["  if (v == null || v === '') return DASH\n  const n = Number(v)\n  return Number.isFinite(n) ? String(n) : DASH",
      "  if (v == null || v === '') return '0'\n  const n = Number(v)\n  return Number.isFinite(n) ? String(n) : '0'"]],
    '未知'],
  ['S8 屏根 class 拼错（样式整屏静默降级）', 'src/views/AgentStatsView.vue',
    [['<div class="stats-view">', '<div class="stats-viewx">']],
    '屏根'],
  ['S8b CSS 丢了「整屏自己滚」（页面壳跟着滚，与「任务」屏不同形）',
    '../src/octoever/static/css/agent.css',
    [['.stats-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 32px}',
      '.stats-view{flex:1;padding:20px 24px 32px}']],
    '整屏自己滚'],
  ['S9 侧栏那一项没了（屏还在，但没有入口）', 'src/App.vue',
    [["    out.push({ key: 'stats', label: '统计', icon: Icons.activity })\n", '']],
    '统计屏'],
  ['S10 「全平台口径」那句提示删掉（最容易被误读的一条）', 'src/views/AgentStatsView.vue',
    [['<b>这是全平台口径</b> —— 跨所有空间的汇总，<b>不是</b>你当前所在空间的用量。',
      '这里是汇总数字。']],
    '全平台'],
  ['S11 覆盖率缺口那句警告删掉（桶偏小会被读成"最近变好了"）', 'src/views/AgentStatsView.vue',
    [['<p v-if="iterGap > 0" class="stv-note">', '<p v-if="false" class="stv-note">']],
    '跨轮'],
]

const OVERRIDE = process.argv.slice(2)
let ovIdx = 0
function compile(file) {
  if (OVERRIDE[ovIdx]) file = OVERRIDE[ovIdx++]
  const src = fs.readFileSync(file, 'utf8')
  const { descriptor, errors } = parse(src, { filename: file })
  if (errors.length) { console.log('SFC 解析错：', errors); process.exit(1) }
  const r = compileTemplate({ source: descriptor.template.content, filename: file, id: 'check' })
  if (r.errors && r.errors.length) { console.log('模板编译错：', r.errors); process.exit(1) }
  return { ast: r.ast, src }
}

function exprOf(n) {
  if (!n) return ''
  if (n.loc && typeof n.loc.source === 'string') return n.loc.source
  if (typeof n.content === 'string') return n.content
  if (Array.isArray(n.children)) return n.children.map(exprOf).join('')
  return ''
}
function classes(node) {
  const p = (node.props || []).find(p => (p.type === 6 || p.type === 7) && p.name === 'class')
  return p ? String((p.value && p.value.content) || '') : ''
}
function hasClass(node, cls) { return classes(node).split(/\s+/).includes(cls) }
function* walk(node) {
  yield node
  const kids = []
  if (Array.isArray(node.children)) kids.push(...node.children)
  if (Array.isArray(node.branches)) kids.push(...node.branches)
  for (const c of kids) yield* walk(c)
}
function find(ast, cls) {
  for (const n of walk(ast)) if (n.type === T.ELEMENT && hasClass(n, cls)) return n
  return null
}
/** 直接会渲染成**子元素**的那些（剥掉 v-if / v-for 包装层）。 */
function elementsOf(node) {
  const out = []
  const kids = []
  if (Array.isArray(node.children)) kids.push(...node.children)
  if (Array.isArray(node.branches)) for (const b of node.branches) kids.push(...(b.children || []))
  for (const c of kids) {
    if (c.type === T.ELEMENT) out.push(c)
    else if (c.type === T.IF || c.type === T.IF_BRANCH || c.type === T.FOR) out.push(...elementsOf(c))
  }
  return out
}
/** 收「带 `v-if` 的元素 + 它的条件原文」。
 *  🔴 元素的 `v-if` 在 AST 里**不是一个 prop** —— 它把元素包成 type 9 的 IF 节点，
 *  条件挂在 `branch.condition` 上（元素自己只剩静态 class）。⚠️ 只 yield IF 并遍历
 *  它的 `branches`，⛔ 别把 IF_BRANCH 也当一遍（walk 会把两者都走一遍 ⇒ 重复计数）。 */
function condChildrenOf(ast, cls) {
  const out = []
  for (const n of walk(ast)) {
    if (n.type !== T.IF) continue
    for (const b of (n.branches || [])) {
      const cond = exprOf(b.condition)
      if (!cond) continue
      for (const c of elementsOf(b)) if (hasClass(c, cls)) out.push({ el: c, cond })
    }
  }
  return out
}
/* 🔴 断言消息里只放**摘要**，⛔ 别 `JSON.stringify(整棵子树)` —— 一条 40KB 的消息会把
   stdout 管道塞满，而 `process.exit()` 在管道下会丢掉未刷出的尾部 ⇒ 装置眼里
   "报了红"与"没报红"一模一样（`false-green-test-traps` 第 24 条的另一个入口）。 */
function textSummary(node, limit = 140) {
  const parts = []
  for (const n of walk(node)) {
    if (n.type === T.TEXT && typeof n.content === 'string') parts.push(n.content)
    else if (n.type === T.TEXT_CALL) parts.push((n.loc && n.loc.source) || '')
    else if (n.type === T.INTERPOLATION) parts.push('{{ ' + exprOf(n.content) + ' }}')
  }
  return parts.join('').replace(/\s+/g, ' ').trim().slice(0, limit)
}

console.log('【统计屏 · AgentStatsView.vue】')
const view = compile('src/views/AgentStatsView.vue')
const appv = compile('src/App.vue')

// ── ① 屏根与样式锚点 ────────────────────────────────────────────────
assert(!!find(view.ast, 'stats-view'), '模板里有 `.stats-view`（屏根）')
assert(!!find(view.ast, 'stv-scope'), '模板里有 `.stv-scope`（全平台口径提示）')
assert(!!find(view.ast, 'stv-grid'), '模板里有 `.stv-grid`（四格 KPI）')

const css = fs.readFileSync(path.join(REPO, 'src/octoever/static/css/agent.css'), 'utf8')
const rootRule = /\.stats-view\{([^}]*)\}/.exec(css)
assert(!!rootRule, '`agent.css` 里有 `.stats-view` 规则')
assert(!!rootRule && /overflow-y:auto/.test(rootRule[1]) && /min-height:0/.test(rootRule[1]),
  '整屏自己滚（`overflow-y:auto` + `min-height:0`）—— 与「任务」屏同形，⛔ 别改成外层滚')
assert(/\.stv-scope\{/.test(css), '`agent.css` 里有 `.stv-scope` 规则（提示不是裸文本）')

// ── ② 「全平台口径」必须说出来（最容易被误读的一条）────────────────
const scope = find(view.ast, 'stv-scope')
const scopeTxt = scope ? textSummary(scope) : ''
assert(/全平台/.test(scopeTxt), '提示里明写「全平台」')
assert(/不是/.test(scopeTxt) && /空间/.test(scopeTxt), '提示里明写「不是你这个空间的」（只写"全平台"不够，读的人会当客套）')

// ── ③ 三态：⛔ 别让「还没读到」渲染成「一条都没有」──────────────────
assert(/state === 'loading'/.test(view.src) && /state === 'error'/.test(view.src),
  '三态齐全（loading / error / ok）—— 统计面上一排 `0` 与"真的没有失败"长得一样')
assert(/v-if="!turns"/.test(view.src),
  '空态的门是 `!turns`（窗口内 0 行）⛔ 不是 `!data`：`data` 有值但 `turns` 为 0 时画的是一整屏 `0`，会被读成"系统很健康"')
assert(/cov\.truncated/.test(view.src), '采样被截断时说出来（否则下面所有比例都是子集上的比例）')

// ── ④ 分桶：键名逐字等于服务端，兜底桶非空必报 ──────────────────────
const statsPy = fs.readFileSync(path.join(REPO, 'src/octoever/agent/stats.py'), 'utf8')
const serverBuckets = [...statsPy.matchAll(/^\s*\("([^"]+)", "([a-z_]+)"\),?$/gm)].map(m => m[2])
const otherBucket = (/OTHER_BUCKET = "([a-z_]+)"/.exec(statsPy) || [, ''])[1]
assert(serverBuckets.length >= 5, '从 `stats.py::_REASON_BUCKETS` 里读到 ' + serverBuckets.length + ' 个桶名')
for (const b of [...serverBuckets, otherBucket]) {
  assert(!!b && new RegExp('^\\s{2}' + b + ': ', 'm').test(view.src),
    '分桶键名 `' + b + '` 与后端逐字一致（⛔ 前端不自己造桶，也不改名）')
}
assert(/v-if="otherCount"/.test(view.src),
  '兜底桶非空**必报**（`v-if="otherCount"`）—— 它非零只说明后端多了个失败说法而分桶表没跟上')
const rawX = find(view.ast, 'stv-raw-x')
assert(!!rawX && /r\.text/.test(exprOf(rawX)), '分桶旁边给出**轮次原文**（主判据是文案，不是数值）')

// ── ⑤ 覆盖率缺口必须说（0 不等于"没问题"，也可能等于"判不了"）──────
/* ⚠️ 判据走 **AST**（找那个**带 `v-if`** 的 `<p class="stv-note">`），⛔ 不是拿整份
   源码去 `/v-if="iterGap > 0"/` —— 同一份模板里**上面那一行**还有一个同名的 `v-if`
   （`.stv-gap` 那个「（N 条没有）」），源码级正则在那一处命中之后**照样判绿**，
   于是"把这条警告关掉"永远抓不住（`false-green-test-traps` 第 25 条：断言命中了
   同一个切片里的**邻居**）。本条第一版正是这么写错的 —— 实测变异 S11 **不红**。 */
const gapNote = condChildrenOf(view.ast, 'stv-note').find(x => /iterGap/.test(x.cond) && /跨轮/.test(textSummary(x.el)))
assert(!!gapNote,
  '有轮号的行不足时，那条**带 `v-if`** 的说明里明说「跨轮 / 分组口径只覆盖 …」—— 否则桶偏小会被读成"最近变好了"')

// ── ⑥ 显示口径：**执行**它，不是读源码文本 ─────────────────────────
/* ⚠️ 那个文件是 **ESM**（`export function`），本脚本是 CJS ⇒ `require` 直接抛
   `Unexpected token 'export'`。剥掉 `export ` 关键字后求值（同 `trace_struct_check.js`
   对 `lib/usage.js` 的做法）。⛔ 不给那个文件加 CJS 兼容层 —— 它只依赖入参。 */
let F = null
const fsrc = fs.readFileSync(path.join(ROOT, 'src/lib/statfmt.js'), 'utf8')
try {
  F = new Function(fsrc.replace(/\bexport\s+/g, '') + '\nreturn { num: num, pct: pct, dur: dur }')()
} catch (e) { console.log('  （求值 lib/statfmt.js 抛了：' + e.message + '）') }
assert(!!F && typeof F.num === 'function' && typeof F.pct === 'function' && typeof F.dur === 'function',
  'lib/statfmt.js 能求值出 { num, pct, dur }')
if (F && F.num) {
  assert(F.num(null) === '—' && F.num(undefined) === '—' && F.num('') === '—',
    'num 的未知（null / undefined / 空串）一律 `—`')
  assert(F.num(0) === '0', 'num(0) 是 `0` 不是 `—`：零是**测到的**结果，不是"没测到"')
  assert(F.num(3.4) === '3.4', 'num 保留原值形态（不四舍五入、不加千分位）')
  /* 🔴 这一条是本屏最贵的一条：服务端在"没有样本"时给的是 `0.0`，
     而「0 次失败 / 0 次调用」与「0 次失败 / 10 次调用」读数完全相反。 */
  assert(F.pct(0.5, 0) === '—' && F.pct(0.5, null) === '—',
    'pct 在**分母为 0** 时返回 `—`（"一次都没调用过" ⛔ 不能画成「占 0%」，那是"一次都没失败"）')
  assert(F.pct(0.5, 10) === '50%', 'pct 正常路径：0.5 / 10 ⇒ `50%`')
  assert(F.pct(0, 10) === '0%', 'pct(0, 10) 是 `0%` 不是 `—`：有分母的零是真结果')
  assert(F.pct(null, 10) === '—', 'pct 的未知一律 `—`')
  assert(F.dur(null) === '—' && F.dur(0) === '0 ms' && F.dur(1500) === '1.5 s' && F.dur(90000) === '1 分 30 秒',
    'dur 三档（<1s 给 ms · <60s 给一位小数秒 · 否则分+秒），未知给 `—`')
}
// 三个调用点都**必须**给分母（少了就是 `0%` 那个假话的入口）
const pctCalls = (view.src.match(/pct\(/g) || []).length
const pctWithDenom = (view.src.match(/pct\([^)]*,/g) || []).length
assert(pctCalls > 0 && pctCalls === pctWithDenom,
  '模板里每一处 `pct(` 都传了分母（' + pctWithDenom + '/' + pctCalls + '）')

// ── ⑦ store：端点与它的两条纪律 ────────────────────────────────────
const store = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
const fn = /async function agentStats\(([^)]*)\)\s*\{([\s\S]*?)\n  \}/.exec(store)
assert(!!fn, '`stores/app.js` 里有 `agentStats()`')
const body = fn ? fn[2] : ''
assert(/'\/api\/v1\/admin\/agent\/stats'/.test(body), '打的是 `/api/v1/admin/agent/stats`（路径逐字）')
assert(!/tenant_id/.test(body),
  '**不传 `tenant_id`**（留空 = 全平台）—— 端点刻意"不取调用者自己的租户"，一旦顺手填上当前空间，那个数字会静默变成"我一个人的用量"')
assert(!/_silent/.test(body),
  '⛔ 不过 `_silent`：这个端点是同步 `def` 在服务端做 Python 侧聚合（几百毫秒~数秒的阻塞），顶栏进度条是"它在算，别急着点第二次"的唯一反馈')
assert(/agentStats,/.test(store), '`agentStats` 出现在 store 的 return 导出里')

// ── ⑧ 入口：侧栏那一项与主区那一屏 ────────────────────────────────
const cfgBlock = (/if \(app\.canConfigureExternal\) \{([\s\S]*?)return out/.exec(appv.src) || [, ''])[1]
assert(/key: 'stats'/.test(cfgBlock), '统计屏挂在 `canConfigureExternal`（= 超管）那一组里')
assert(/label: '统计'/.test(cfgBlock), '显示名是「统计」')
assert(!/key: 'stats'[^}]*sep/.test(cfgBlock),
  '⛔ 不带 `sep`：它与「外部工具」是**同一组**（平台配置），不是第三个分组')
/* ⚠️ 判据只取**那一行 push**，⛔ 不是整段 `canConfigureExternal` 块 ——
   块里面我方自己写了一条注释解释"为什么不叫驾驶舱"，那个词当然在里面。
   拿整段判 ⇒ 这条断言永远红（或者说，永远在测注释，不在测显示名）。 */
const statsLine = (/out\.push\(\{ key: 'stats'[^\n]*/.exec(cfgBlock) || [''])[0]
assert(statsLine && !/驾驶舱/.test(statsLine),
  '⛔ 名字里没有「驾驶舱」—— 那个名字已被门户 `/admin` 的爬虫总览占用（`manual.md`），而"业务版驾驶舱"是 `TracePanel.vue` 抬头写明的阶段 3 另一件事')
assert(/<AgentStatsView v-if="app\.activeTab === 'stats'" \/>/.test(appv.src),
  '主区挂了这一屏（`tabs` 与主区必须逐一同步：漏一个的症状是"点了没反应"，不是报错）')
assert(/import AgentStatsView from '\.\/views\/AgentStatsView\.vue'/.test(appv.src), 'App.vue 导入了它')
assert(/六个图标形状互不相似/.test(appv.src),
  '侧栏那段注释里的图标数跟着改了（加一项而不改那句 ⇒ 注释从"说明"变成"误导"）')
/* ⚠️ 上面那条判据**逐字匹配数字**，所以加一项侧栏屏时它必红 —— 那是**对的**
   （它要的就是"加了屏就得改那句话"），⛔ 别为了让它变绿把数字换成 `\d+`：
   那样它就退化成了"注释里有一句关于图标的说明"。
   🔴 「上传技能」那一屏自己的判据在 `skillsupload_struct_check.js`（每屏一份，
   ⛔ 别往这里堆 —— 两份断言同一条侧栏行，迟早各自漂）。 */

// ── ⑨ 产物侧：线上跑的是 dist 里那份 ──────────────────────────────
const distJs = path.join(DIST, 'js')
const bundles = fs.readdirSync(distJs).filter(f => /^index\..+\.js$/.test(f))
assert(bundles.length === 1, 'dist 里恰好一个 index.<hash>.js（实际：' + bundles.join(', ') + '）')
const js = bundles.length ? fs.readFileSync(distJs + '/' + bundles[0], 'utf8') : ''
assert(js.indexOf('/api/v1/admin/agent/stats') >= 0,
  '产物里有那个端点（改了源码忘了重建 ⇒ 线上仍是旧那份）')
assert(js.indexOf('stv-scope') >= 0, '产物里有 `.stv-scope`（这一屏真的进了构建）')

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
/* 收尾用 `process.exitCode` 而**不是** `process.exit()`：stdout 是管道时（`mutate.js`
   就是这么调它的）`process.exit()` 会丢掉还没刷出去的尾部 ⇒ "报了红"与"没报红"
   在装置眼里长得一样，被记成「检查自己崩了」。 */
process.exitCode = bad ? 1 : 0
