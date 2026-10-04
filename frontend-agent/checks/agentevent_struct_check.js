// 结构性核对：SSE 事件的**前端一侧契约**（`src/lib/agent-events.js` + `ChatView.vue`
// 的 `HANDLERS` 表），2026-10-02 平台化路线图批 5 后半。
//
// 起因：这一层出错**全是静默的**。服务端加一帧、前端没跟，界面照常转、只是少一块内容
// ——构建全绿、控制台一声不响、没有任何别的检查看得见（路线图批 2/3 的轮级事件撞的
// 正是这一条）。所以这里守四件事：
//   ① **两半词表漂移**：前端 `STAGES` 与后端 `src/octoever/agent/events.py` 的 `STAGES`
//      必须**逐个相等**（本脚本去 parse 那个 .py —— 这才叫"两边对得上"，
//      而不是"我抄的时候是抄对的"）；
//   ② **某一帧没有去处**：每个 stage 要么有人处理（`HANDLED`）、要么**明确登记不消费**
//      （`IGNORED` 并写明理由）。⛔ 没有第三种 —— 「忘了写」和「有意不管」在行为上
//      都是"什么都不做"，必须在这里被分开；
//   ③ **表与实现脱钩**：`ChatView` 那个 `HANDLERS` 对象字面量的键集必须**逐字**等于
//      `HANDLED`（表里写了 `think`、处理体忘了写 ⇒ 帧照旧被丢，而 `frameIssue` 一声不响）；
//   ④ **版本字段没人读**：服务端盖了 `v`，前端不读它 = 白盖。而那正是"契约"与
//      "一份常量表"的区别。
//
// ⚠️ 本脚本只读仓库文件，不写任何东西。
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')

let bad = 0
function assert(cond, msg) {
  if (!cond) { bad++; console.log('  🔴 ' + msg) } else { console.log('  ✅ ' + msg) }
}

/* 变异清单（`node checks/mutate.js checks/agentevent_struct_check.js` 读它）。
   ⚠️ `mutate.js` 是**改真文件再立刻还原文**（无 `/tmp` 副本）；跑之前先 `--preflight`。 */
const MUTATIONS = [
  ['T1 前端词表少一个 stage（服务端发了、这边不认识 ⇒ 静默丢掉）', 'src/lib/agent-events.js',
    [["  'round_end',\n  'tool_call',\n  'tool_result',\n  'done',\n  'paused',\n  'error',\n]",
      "  'round_end',\n  'tool_call',\n  'tool_result',\n  'done',\n  'paused',\n]"]],
    '与后端'],
  /* ⚠️ 这一条的**左边**必须是 `agent-events.js` 里**当前**那个值，右边必须是**另一个**值
     （这里刻意往回走一格：守的是"两边必须相等"，改新改旧只要不等就该红）。
     🔴 **抬契约版本时必须同步改它** —— 抬到 3 那次我漏了，`replace` 找不到目标、
     变异变成**空操作**（实测：`node checks/mutate.js` 报「原文校验不过：一次都没出现」。
     ✅ 这一条是**响**的，不是静默的：`mutate.js` 跑之前先校验原文在不在）。
     ⛔ 别只在"改前端版本号"时想起它 —— 它跟着的是**两边任一侧**的版本（后端 `events.py`
     抬版本而前端不动，这条同样会失效，只是那时失的是"变不出不一致"）。 */
  ['T2 契约版本两边不一致（前端按旧口径解新帧）', 'src/lib/agent-events.js',
    [['export const CONTRACT_VERSION = 3', 'export const CONTRACT_VERSION = 2']],
    'CONTRACT_VERSION'],
  ['T3 某个 stage 既没处理体也没登记不消费（真正的"忘了写"）', 'src/lib/agent-events.js',
    [["  'think',\n  'tool_call',", "  'tool_call',"]],
    '每个 stage 都有去处'],
  ['T4 「有意不消费」不写理由（下次加 stage 的人无从知道该不该跟）', 'src/lib/agent-events.js',
    [["  round_end: '轮级终点：本屏同样不消费；轮级的数字走 `done.rounds`，不从这一对帧里攒',",
      "  round_end: '',"]],
    '理由'],
  ['T5 表里有、处理体里没有（帧照旧被丢，且 frameIssue 一声不响）', 'src/views/ChatView.vue',
    [['  think(evt, m) {', '  think_x(evt, m) {']],
    'HANDLERS'],
  ['T6 版本检查挪进 `if (h)`（认识的 stage 从此永不报版本）', 'src/views/ChatView.vue',
    [['  reportFrameIssue(frameIssue(evt))\n  if (h) h(evt, m)',
      '  if (h) { reportFrameIssue(frameIssue(evt)); h(evt, m) }']],
    '那一问排在'],
  ['T7 不认识的 stage 又变成静默（本批要消灭的那件事）', 'src/lib/agent-events.js',
    [['  if (!stage || STAGES.indexOf(stage) < 0) {', '  if (false) {']],
    '不认识'],
  ['T8 不再读版本字段（v 白盖，契约降级成常量表）', 'src/lib/agent-events.js',
    [['  if (v !== CONTRACT_VERSION) {', '  if (false) {']],
    '版本'],
  ['T9 「不消费」的帧也开始报版本（每轮都刷一条无意义的警告 ⇒ 警告没人再看）',
    'src/lib/agent-events.js',
    [["  if (IGNORED[stage]) return null\n  const v = evt.v", "  const v = evt.v"]],
    'round_start'],
  ['T10 同一条提示逐帧重复刷（控制台刷满 ⇒ 没人再看）', 'src/lib/agent-events.js',
    [['  _said[msg] = true', '  _said[msg] = false']],
    '只报一次'],
  ['T11 退回 if/else 链（「没写」与「有意不管」又长得一样）', 'src/views/ChatView.vue',
    [['  const h = HANDLERS[evt.stage]',
      "  if (evt.stage === 'nope') { /* 链式写法回归 */ }\n  const h = HANDLERS[evt.stage]"]],
    '链式'],
  // 🆕 批 10：`attempts`（这一条工具调用实际试了几次）。三处判据各配一条 —— 它们
  // 分别守着"实时抄下来"、"历史读回来"、"1 次不显示"，改一处漏两处是本仓的老坑。
  ['T12 实时帧把「未知」兜成 1（`attempts` 缺失被说成"确实只试了一次"）',
    'src/views/ChatView.vue',
    [['      p.attempts = evt.attempts', '      p.attempts = evt.attempts || 1']],
    '抄到进度行上'],
  ['T13 翻历史时不带 `attempts`（实时看到重试过、刷新后什么都不显示）',
    'src/views/ChatView.vue',
    [['        attempts: p.attempts,', '        attempts: undefined,']],
    '翻历史'],
  ['T14 进度卡判真值（1 次也挂一句「重试 0 次」⇒ 把噪声当信息）',
    'src/views/ChatView.vue',
    [['v-if="p.attempts > 1"', 'v-if="p.attempts"']],
    '进度卡的判据'],
]

// ── 求值 `lib/agent-events.js` ───────────────────────────────────────────────
// ⚠️ 不 `require`：它是 ESM（`export`），而这里是 CJS。照 `trace_struct_check.js` 对
//    `usage.js` 的做法剥掉 `export` 再求值。
const fsrc = fs.readFileSync(path.join(ROOT, 'src/lib/agent-events.js'), 'utf8')
let F = null
try {
  F = new Function(fsrc.replace(/\bexport\s+/g, '')
    + '\nreturn { CONTRACT_VERSION: CONTRACT_VERSION, STAGES: STAGES, HANDLED: HANDLED, IGNORED: IGNORED, frameIssue: frameIssue, reportFrameIssue: reportFrameIssue }')()
} catch (e) { console.log('  （求值 lib/agent-events.js 抛了：' + e.message + '）') }
assert(F && F.frameIssue, 'lib/agent-events.js 能求值出词表与 frameIssue（它是本检查唯一的执行判据）')

/* ⚠️ 求值失败时**不早退**：顶层 `return` 在这个文件里非法 —— `mutate.js` 用
   `@babel/parser` 解析它来找 `MUTATIONS`，会当场 `IllegalReturn` 崩掉；而"检查自己崩了"
   在装置眼里与"没报红"长得一样（假绿陷阱 24）。改成跌到一份**空词表**：下面每条断言
   照旧各自报红，第一句已经说清根因。 */
const V = F || {
  CONTRACT_VERSION: 0, STAGES: [], HANDLED: [], IGNORED: {},
  frameIssue: () => null, reportFrameIssue: () => {},
}
const { CONTRACT_VERSION, STAGES, HANDLED, IGNORED, frameIssue, reportFrameIssue } = V

// ── ① 两半词表：去 parse 后端那份 `.py` ─────────────────────────────────────
const py = fs.readFileSync(path.join(REPO, 'src/octoever/agent/events.py'), 'utf8')
const pyConst = {}
for (const m of py.matchAll(/^(STAGE_[A-Z_]+)\s*=\s*"([^"]+)"/gm)) pyConst[m[1]] = m[2]
const pyTuple = py.match(/^STAGES:\s*tuple\[str,\s*\.\.\.\]\s*=\s*\(([\s\S]*?)^\)/m)
const pyStages = pyTuple
  ? [...pyTuple[1].matchAll(/\b(STAGE_[A-Z_]+)\b/g)].map(m => pyConst[m[1]])
  : []
const pyVersion = (py.match(/^CONTRACT_VERSION\s*=\s*(\d+)/m) || [])[1]

// 装置自检：解析不出来时 `pyStages` 是空数组，而"空数组 vs 非空数组"比出来是"不相等"
// ⇒ 会红，但红的是**检查自己**。先单列一条，免得下次有人把解析改坏了却以为是源码的问题。
assert(pyStages.length >= 5 && !pyStages.some(v => !v),
  '从后端 events.py 解析到了 stage 常量与 STAGES 元组（实际取到 ' + pyStages.length + ' 个）')
assert(JSON.stringify(STAGES) === JSON.stringify(pyStages),
  '前端 STAGES 与后端 events.py::STAGES **逐个相等**（前端：' + STAGES.join(',')
  + ' / 后端：' + pyStages.join(',') + '）')
assert(Number(pyVersion) === CONTRACT_VERSION,
  'CONTRACT_VERSION 两边一致（前端 ' + CONTRACT_VERSION + ' / 后端 ' + pyVersion + '）')
assert(new Set(STAGES).size === STAGES.length, '前端 STAGES 没有重复项')

// ── ② 每个 stage 都有去处 ───────────────────────────────────────────────────
const handled = new Set(HANDLED)
const ignored = new Set(Object.keys(IGNORED))
const known = new Set(STAGES)
const noHome = STAGES.filter(s => !handled.has(s) && !ignored.has(s))
assert(noHome.length === 0,
  '每个 stage 都有去处（要么处理、要么登记不消费）—— 没有去处的：' + noHome.join(',') + '。'
  + '「忘了写」和「有意不管」在这里必须是两种东西')
assert([...HANDLED].every(s => ignored.has(s) === false), '同一个 stage 不会既处理又登记不消费')
assert([...handled, ...ignored].every(s => known.has(s)),
  'HANDLED / IGNORED 里没有词表外的名字（拼错的 stage 名会静默地什么都不做）')
assert(Object.keys(IGNORED).length > 0
  && Object.values(IGNORED).every(r => typeof r === 'string' && r.trim().length >= 10),
  '每个「有意不消费」都写明了理由（很短或空的理由等于没写 —— 下次加 stage 的人要靠它判断自己要不要跟）')

// ── ③ 表与 `ChatView` 的实现接线 ────────────────────────────────────────────
const vue = fs.readFileSync(path.join(ROOT, 'src/views/ChatView.vue'), 'utf8')
const script = (vue.match(/<script setup>([\s\S]*?)<\/script>/) || [])[1] || ''

/** 取出 `const HANDLERS = { … }` 这个对象字面量在**深度 0** 上的键
 *  （`body` 是从外层那个 `{` **之后**切的，所以键在 0、处理体内部在 1）。
 *  ⚠️ 先剥注释再数括号：处理体里的注释含 `{iter, text}` 这种**成对**的花括号，
 *     不成对的那种会把深度算歪（剥掉就不必赌它成不成对）。 */
function handlersKeys(src) {
  const at = src.indexOf('const HANDLERS = {')
  if (at < 0) return null
  let body = src.slice(at + 'const HANDLERS = {'.length)
  // 剥注释（块注释优先，避免 `//` 出现在 `/* */` 里被先吃掉）
  body = body.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/\/\/[^\n]*/g, ' ')
  const keys = []
  let depth = 0, cur = ''
  for (let i = 0; i < body.length; i++) {
    const c = body[i]
    if (c === '{') { depth++; continue }
    if (c === '}') { if (depth === 0) break; depth--; continue }
    if (depth !== 0) continue
    if (/[A-Za-z_$0-9]/.test(c)) { cur += c; continue }
    if (cur && (c === '(' || c === ':')) keys.push(cur)
    cur = ''
  }
  return keys
}
const hvKeys = handlersKeys(script)
assert(hvKeys !== null, 'ChatView 里有 `const HANDLERS = {`（表驱动派发的落点）')
assert(hvKeys && JSON.stringify(hvKeys.slice().sort()) === JSON.stringify(HANDLED.slice().sort()),
  'ChatView 的 HANDLERS 键集**逐字**等于 lib 的 HANDLED（视图：' + (hvKeys || []).join(',')
  + ' / 词表：' + HANDLED.join(',') + '）—— 两边不许各说各话')
assert(script.indexOf('reportFrameIssue(frameIssue(evt))') >= 0
  && script.indexOf('reportFrameIssue(frameIssue(evt))') < script.indexOf('if (h) h(evt, m)'),
  '版本/stage 那一问排在 `if (h) h(evt, m)` **之前**（挪进分支里 ⇒ 认识的 stage 永不报版本）')
assert(!/evt\.stage\s*===/.test(script),
  "没有退回 `evt.stage === '…'` 链式写法（链式里「没写」与「有意不管」长得一模一样）")

// ── ④ 行为：真的问 frameIssue ──────────────────────────────────────────────
const okFrame = s => ({ stage: s, v: CONTRACT_VERSION })
assert(STAGES.length > 0 && STAGES.every(s => frameIssue(okFrame(s)) === null),
  '正确版本下，词表里**每一个** stage 都答「没问题」（含登记不消费的那两个 —— 静默是设计，不是漏报）')
const unknown = frameIssue({ stage: 'brand_new', v: CONTRACT_VERSION })
assert(typeof unknown === 'string' && unknown.indexOf('不认识') >= 0,
  '不认识的 stage 会给出一句话（而不是 null）—— 这正是本批要消灭的"静默忽略"')
assert(typeof frameIssue({ v: CONTRACT_VERSION }) === 'string',
  '连 stage 都没有的帧也会被报出来（`String(undefined)` 不该被当成一个认识的 stage）')
const badV = frameIssue({ stage: 'done', v: CONTRACT_VERSION + 1 })
assert(typeof badV === 'string' && badV.indexOf('版本') >= 0,
  '认识的 stage 但契约版本更新 ⇒ 报出来（"解得出来但与服务端不同"是最难查的那类错）')
const noV = frameIssue({ stage: 'done' })
assert(typeof noV === 'string', '认识的 stage 但**没有**版本字段（旧服务端）⇒ 也报出来，而不是当默认值')
assert(frameIssue(okFrame('round_start')) === null && frameIssue({ stage: 'round_start', v: 99 }) === null,
  '登记不消费的帧**即使版本对不上也不报**（我们不消费它 ⇒ 版本不匹配毫无意义；'
  + '流水线里它每轮都来，报了只会把控制台刷满）')
assert(IgnoredIsSilent(frameIssue, IGNORED) ,
  '（同上，覆盖 IGNORED 里的**每一个** stage，不是只测 round_start）')

function IgnoredIsSilent(fi, ign) {
  return Object.keys(ign).every(s => fi({ stage: s, v: 999 }) === null)
}

// 「只报一次」：同一条提示重复来（服务端每轮都发同一帧）时不该逐帧刷屏。
let calls = 0
const realWarn = console.warn
console.warn = () => { calls++ }
try {
  const msg = frameIssue({ stage: 'brand_new_2', v: CONTRACT_VERSION })
  reportFrameIssue(msg); reportFrameIssue(msg); reportFrameIssue(msg)
  reportFrameIssue(null)
} finally { console.warn = realWarn }
assert(calls === 1, '同一条提示一次会话只报一次（实报 ' + calls + ' 次）—— 刷满的控制台等于没有控制台')

// ── ⑤ 「重试过几次」这一格：实时抄下来、翻历史读回来、缺键不编 ──────────────
/* 🆕 批 10。三处的**键名与口径必须逐字一致** —— 实时那一遍（SSE 的 `tool_result` 帧）
   与历史那一遍（落库的 `agent_turns.trace`）走的是两份代码，却是**同一次调用**的
   两个说法：任何一处少抄一个键，用户看到的就成了「刚才明明重试过两次，刷新之后
   什么都没有」。 */
assert(/p\.attempts\s*=\s*evt\.attempts\s*$/m.test(script),
  '实时帧把 `attempts` **原样**抄到进度行上（`p.attempts = evt.attempts` 之后不许再接东西）'
  + '—— ⛔ 不许 `|| 1`：服务端没报 = **不知道**，而 `|| 1` 是把"不知道"说成'
  + '"确实只试了一次"，这两件事在排障时意思相反')
assert(script.indexOf('attempts: p.attempts,') >= 0,
  '翻历史（`restore()` 里那份映射）时同一个键、同一个口径地读回来 —— 两处不同改，'
  + '「实时显示重试过 2 次」与「刷新后什么都没有」就是同一次调用的两个说法')
/* 🔴 模板这一问的判据是 **`> 1`**：`attempts = 1`（一次就成）是常态，而
   **缺键 = 未知**（本行上线之前落库的 `trace` 行里根本没有这个键）——
   `undefined > 1` 是 false，正好等于"什么都不显示"，这正是我们要的。
   ⛔ 写成 `v-if="p.attempts"` 会让每一次调用都挂一句「重试 0 次」。 */
assert(vue.indexOf('v-if="p.attempts > 1"') >= 0,
  '进度卡的判据是 `v-if="p.attempts > 1"`（⛔ 不是"有值就显示"）。'
  + '实际：' + (vue.indexOf('v-if="p.attempts"') >= 0 ? '找到了 `v-if="p.attempts"`' : '没有找到'))

// ── ⑥ 产物 ─────────────────────────────────────────────────────────────────
const distJs = path.join(DIST, 'js')
const bundles = fs.existsSync(distJs) ? fs.readdirSync(distJs).filter(f => /^index\..+\.js$/.test(f)) : []
assert(bundles.length === 1, 'dist 里恰好一个 index.<hash>.js（实际：' + bundles.join(', ') + '）')
const js = bundles.length ? fs.readFileSync(path.join(distJs, bundles[0]), 'utf8') : ''
assert(js.indexOf('不认识的 stage') >= 0,
  '产物里有那句话（改了源码忘了重建 ⇒ 线上仍是"静默忽略"的旧那份）')
assert(js.indexOf('round_start') >= 0, '产物里有轮级 stage 名（词表真的进了构建）')

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
/* 收尾用 `process.exitCode` 而**不是** `process.exit()`：stdout 是管道时（`mutate.js`
   就是这么调它的）`process.exit()` 会丢掉还没刷出去的尾部 ⇒ "报了红"与"没报红"
   在装置眼里长得一样，被记成「检查自己崩了」。 */
process.exitCode = bad ? 1 : 0
