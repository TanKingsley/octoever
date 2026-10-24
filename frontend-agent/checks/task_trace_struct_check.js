// 结构性核对：「按任务维度回放轨迹」那一块（`docs/archive/agent-task-trace-replay-design.md` §3）。
//
// 为什么需要它：`frontend-agent` **没有** eslint / vitest ⇒ 「构建通过」证明不了
// 选择器能匹配、更证明不了两个数据源**没被混排**。本文件只钉两件事：
//   ① 「这一段在不在、选择器形态对不对」（与另外两个 check 同一族）；
//   ② 🔴 **两个数据源的分层没有被合并** —— 这是本批唯一一条"错了也看不出来"的性质：
//      快照与轮次合成一条时间线之后，界面照常渲染、构建照样绿，
//      而读的人会把「恢复前的旧状态」当成"最后那几步"。
//
// ⚠️⚠️ 与 `trace_struct_check.js` 同一批 AST 坑（那边文件头列了 4 条，别重复踩）：
//   · 静态 `class` 是 prop **type 6**（`v-bind`/指令是 7）；
//   · `v-if` 是节点 **type 9**（孩子叫 `branches`）、`v-for` 是 **type 11**；
//   · `:class="'a' + (b % 5)"` 这类会编成 type 8，**原文只在 `loc.source` 里**。
//
// ⚠️ 本脚本只读仓库文件，不写任何东西。
// ⚠️ 变异验证的跑法见 `checks/README.md`：把目标文件**复制一份**改掉，
//    再用 `node checks/task_trace_struct_check.js <TaskCard 副本> <app.js 副本>` 指过去
//    —— ⛔ 别拿仓库里那个文件直接 sed（它带着未提交的改动，改坏了就是真丢工作）。
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
const { parse, compileTemplate } = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

const T = { ROOT: 0, ELEMENT: 1, TEXT: 2, COMMENT: 3, IF: 9, IF_BRANCH: 10, FOR: 11 }

let bad = 0
function assert(cond, msg) {
  if (!cond) { bad++; console.log('  🔴 ' + msg) } else { console.log('  ✅ ' + msg) }
}

// 可选 argv[2] / argv[3]：分别覆盖 TaskCard.vue 与 stores/app.js（变异验证用）。
const CARD = process.argv[2] || path.join(ROOT, 'src/components/TaskCard.vue')
const STORE = process.argv[3] || path.join(ROOT, 'src/stores/app.js')

function compile(file) {
  const src = fs.readFileSync(file, 'utf8')
  const { descriptor, errors } = parse(src, { filename: file })
  if (errors.length) { console.log('SFC 解析错：', errors); process.exit(1) }
  const r = compileTemplate({ source: descriptor.template.content, filename: file, id: 'check' })
  if (r.errors && r.errors.length) { console.log('模板编译错：', r.errors); process.exit(1) }
  return r.ast
}

/** 表达式节点读回**模板原文**（理由见 `trace_struct_check.js` 的 `exprOf`）。 */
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

/** 某个**指令**的表达式原文；`name` 是 'bind' / 'on'（事件还要比 `arg`）。 */
function dirExp(node, name, arg) {
  const p = (node.props || []).find(p => p.type === 7 && p.name === name
    && (arg === undefined || (p.arg && p.arg.content === arg)))
  return p ? exprOf(p.exp) : null
}

function* walk(node) {
  yield node
  const kids = []
  if (Array.isArray(node.children)) kids.push(...node.children)
  if (Array.isArray(node.branches)) kids.push(...node.branches)   // v-if / v-else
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

/* 🔴 **第五个 AST 坑（本文件新踩的）：`v-if` / `v-for` 在 `compileTemplate` 的产物里
   **不在**元素自己的 `props` 上。** 上面 `probe` 出来的形状：
     · `v-if` ⇒ 元素被包进 `type 9`（IF）节点，条件在 `branches[i].condition.loc.source`，
       **else 那一支的 `condition` 是 `undefined`**（不是 `"true"` 之类）；
     · `v-for` ⇒ 元素被包进 `type 11`（FOR）节点，遍历的是 `source.loc.source`、
       迭代变量在 `valueAlias.content`。
   ⇒ 按 `.props` 找 `name === 'if' / 'for'` 只会拿到 `null`，而那种失败与本文件要抓的
   「这一段没了」**长得一模一样** —— 我第一版 4 条断言就这么假红了一轮。
   这里改成**一趟前序遍历把上下文带下去**，按元素反查它头上的条件链与循环。 */
function annotate(ast) {
  const map = new Map()          // ELEMENT → { conds: [...], fors: [...], parent }
  function rec(node, conds, fors, parent) {
    if (node.type === T.IF) {
      for (const b of node.branches) {
        const c = b.condition && b.condition.loc && b.condition.loc.source
        rec(b, conds.concat(c ? [c] : []), fors, parent)
      }
      return
    }
    if (node.type === T.FOR) {
      // ⚠️ 这里必须**展开 `children`**，⛔ 不能 `rec(node, …)` —— 那会把 FOR 节点
      //    重新喂给自己，一头撞进无限递归（RangeError: Maximum call stack size exceeded，
      //    而报错位置看起来像"数据结构有问题"，其实是这一行自己写错了）。
      const nf = fors.concat([{
        src: (node.source && node.source.loc && node.source.loc.source) || '',
        val: (node.valueAlias && node.valueAlias.content) || '',
      }])
      for (const c of (node.children || [])) rec(c, conds, nf, parent)
      return
    }
    if (node.type === T.ELEMENT) {
      map.set(node, { conds, fors, parent })
      parent = node
    }
    for (const c of (node.children || [])) rec(c, conds, fors, parent)
  }
  rec(ast, [], [], null)
  return map
}
/** 元素的**模板原文**（`loc.source`）。
 *  ⚠️ 别用"遍历子树拼 TEXT 节点"那种写法：`{{ r.summary }}` 编成的是插值节点，
 *  不是 TEXT，而 `v-if` 又把标签包了一层 —— 拼出来的串会**缺掉**断言要找的那个词。 */
function srcOf(node) { return (node && node.loc && node.loc.source) || '' }

/* 🔴 **本文件踩的第二个假绿**：脚本侧的断言原来是直接 `regex.test(源文件)`,
   而我写的注释里**逐字引用了要断言的代码**（「不判 `e.target.open` ⇒ 收起一次就再取一次接口」）
   ⇒ 把那一行**删掉**之后断言依然是绿的 —— 变异当场把它抓了出来（M8 「没红」）。
   这与 `test_agent_css_scale.py::_strip_comments` 记的是同一条：
   **判据必须是「声明在不在」，而最快的办法是先把注释拿掉**。
   ⚠️ 只剥 `<script setup>` 那一段：`.vue` 的**模板**里有 HTML 注释与 `//`（URL），
   在整份文件上剥会把字符串里的内容也吃掉。 */
function scriptOf(file) {
  const s = fs.readFileSync(file, 'utf8')
  const m = /<script\b[^>]*>([\s\S]*?)<\/script>/.exec(s)
  const body = m ? m[1] : ''
  return body
    .replace(/\/\*[\s\S]*?\*\//g, '')      // 块注释
    .replace(/(^|[^:'"`\\])\/\/[^\n]*/g, '$1')   // 行注释（避开 `https://` 这类）
}

/** 模板那一段（同样**先剥 HTML 注释** —— 理由与 `scriptOf` 逐字相同，
 *  而这里还多一层必然性：模板注释里**就是**在讲「⛔ 别就地写 toFixed」）。 */
function tplOf(file) {
  const s = fs.readFileSync(file, 'utf8')
  const m = /<template>([\s\S]*)<\/template>/.exec(s)
  return (m ? m[1] : '').replace(/<!--[\s\S]*?-->/g, '')
}

console.log('── TaskCard.vue：轨迹折叠区 ──')
{
  const js = scriptOf(CARD)      // 🔴 已剥注释 —— ⛔ 别拿整份源码去 test（见 scriptOf 的说明）
  const tpl = tplOf(CARD)        // 同上；`secs()` 的**调用点**在模板里，不在 <script> 里
  const ast = compile(CARD)
  const ctx = annotate(ast)
  const condsOf = n => (ctx.get(n) || { conds: [] }).conds
  const forOf = n => (ctx.get(n) || { fors: [] }).fors

  const tr = find(ast, 'tk-trace')
  assert(!!tr, '找到 .tk-trace 折叠区（删掉它 ⇒ 本屏没有任何按任务维度的轨迹读面）')
  assert(tr && tr.tag === 'details',
    '.tk-trace **本身**是 <details>（实际 ' + (tr && tr.tag) + '）—— 套一层 div 会让「.tk-trace > summary」整条落空')
  const trSum = tr && elementsOf(tr).find(k => k.tag === 'summary')
  assert(!!trSum, '.tk-trace 的**直接子元素**里有 <summary>（否则浏览器不认它是折叠标题）')

  // ① 「只在这一屏渲染」：门是 `showTrace`（默认关，见下面源码那一段）。
  //    变异：把 `v-if="showTrace"` 删掉 ⇒ 对话屏也会长出这一块（与右栏 TracePanel 同屏两份同源数据）。
  assert(tr && condsOf(tr).includes('showTrace'),
    '.tk-trace 上有 `v-if="showTrace"`（实际 ' + JSON.stringify(tr && condsOf(tr)) + '）')

  // ② 懒取数的唯一钩子。⚠️ 收起也会触发 `toggle`，所以钩子必须在**脚本**里判 `open`
  //    （下面源码那一段钉它）—— 这里只钉"钩子挂上了"。
  assert(tr && dirExp(tr, 'on', 'toggle') === 'onTraceToggle',
    '.tk-trace 上有 `@toggle="onTraceToggle"`（实际 ' + JSON.stringify(tr && dirExp(tr, 'on', 'toggle')) + '）')

  // ③ 逐轮。
  const turn = find(ast, 'tk-tr-turn')
  assert(!!turn, '找到 .tk-tr-turn（每一轮一个）')
  assert(turn && forOf(turn).some(f => /trace\.turns/.test(f.src)),
    '.tk-tr-turn 上的 `v-for` 走 `trace.turns`（实际 ' + JSON.stringify(turn && forOf(turn)) + '）')

  // ④ 单次调用：判失败**必须**是 `ok === false`（服务端缺席的 `ok` 回的是 `null`，
  //    写成 `!r.ok` 会把「没跑完」画成红色失败 —— 后端侧那条断言是 T9）。
  const call = turn && elementsOf(turn).find(k => hasClass(k, 'tk-tr-call'))
  assert(!!call, '.tk-tr-turn 里有 .tk-tr-call（单次工具调用）')
  const callCls = call && dirExp(call, 'bind', 'class')
  assert(callCls && /ok\s*===\s*false/.test(callCls),
    '.tk-tr-call 的 `:class` 用 `ok === false` 判失败（实际 ' + JSON.stringify(callCls) + '）—— `!r.ok` 会把「没跑完」画成失败')
  assert(call && elementsOf(call).some(k => k.tag === 'code'),
    '.tk-tr-call 里工具名走 <code>（与 Trace 面板同一形态：等宽、可断行）')
  assert(/summary/.test(srcOf(call)),
    '.tk-tr-call 里渲染了 summary（一次调用只说「调了什么」是不够的，看不出结果）')

  // ⑤ 🔴 本批最贵的那条性质：**快照另起一段**。
  const snap = find(ast, 'tk-tr-snap')
  assert(!!snap, '找到 .tk-tr-snap（中断时的快照那一段）')
  assert(/中断时的快照/.test(srcOf(snap)),
    '.tk-tr-snap 里写着「中断时的快照」（少了这句标注，读者会把它当成整段轨迹的一部分）')
  // 🔴 **同级**而不是"在某个 v-for 里面"：混排的形状正是把它放进轮次循环里。
  //    判据用 `elementsOf(tr)`（直接会渲染成子元素的那些）⇒ 中间套一层 wrapper 也红。
  assert(tr && snap && elementsOf(tr).includes(snap),
    '.tk-tr-snap 是 .tk-trace 的**直接子元素**（与轮次循环**同级**）'
    + ' —— 挪进 v-for 里就变成"时间线的一段"，而它是恢复前的旧状态')
  assert(snap && condsOf(snap).includes('snapshot'),
    '.tk-tr-snap 的 `v-if` 打在 `snapshot` 上（实际 ' + JSON.stringify(snap && condsOf(snap)) + '）'
    + ' —— 挂在轮次上的话，它的显隐就跟着轮次走了')
  // 快照那一段**不在**轮次循环的子树里（第二条判据，与上面那条不同源：
  // 上面判"同级"，这条判"头上没有 trace.turns 那层 v-for"）。
  assert(snap && !forOf(snap).some(f => /trace\.turns/.test(f.src)),
    '.tk-tr-snap 的祖先里**没有** `v-for="… in trace.turns"`（实际 ' + JSON.stringify(snap && forOf(snap)) + '）')

  // ⑥ 空态：⛔ 不留白。两份数据都空是**已知**路径（`design §4-1`）。
  //    变异：删掉那句文案 ⇒ 红（届时这一块展开后是一片空白，读的人分不清
  //    "没有轨迹"与"还没读出来"）。
  let empty = null
  for (const n of walk(ast)) {
    if (n.type === T.ELEMENT && hasClass(n, 'tk-dim')
      && /这个任务没有留下轨迹/.test(srcOf(n))) { empty = n; break }
  }
  assert(!!empty, '空态文案「这个任务没有留下轨迹」挂在一个 .tk-dim 上（不是裸文本节点）')

  // ── 脚本侧（模板 AST 看不见的那些）────────────────────────────────
  console.log('── TaskCard.vue：脚本侧 ──')

  // ⑦ 🔴 耗时的**唯一**口径是 `lib/duration.js` 的 `secs()`。
  //    就地写 `toFixed(2)` 会让 4ms 显示成 `0.00 s`（"这一步没花时间"）——
  //    本仓为此专门开了一个文件，五处共用。
  //    ⚠️ **分两段判、两段看的东西不一样**：`import` 在 `<script setup>` 里，
  //    而**调用点**只出现在模板表达式里（`{{ secs(r.elapsed_ms) }}`）——
  //    拿 `js` 去 test `secs\(` 是一条**恒假**的断言（"脚本里没有调用"被读成"没接 secs"）。
  assert(/import \{ secs \} from '\.\.\/lib\/duration\.js'/.test(js),
    'TaskCard.vue 从 lib/duration.js 具名取 secs')
  assert(/secs\(r\.elapsed_ms\)/.test(tpl), '模板里用 secs() 渲染耗时（不是就地算）')
  assert(!/toFixed\(/.test(tpl),
    '模板里没有就地写 toFixed（耗时口径只能有一份）')

  // ⑧ `<details>` 的 `toggle` **收起时也会触发** ⇒ 不判 `open` 就变成"收起一次多取一次接口"。
  //    变异：删掉 `if (!e || !e.target || !e.target.open) return` ⇒ 红。
  assert(/onTraceToggle/.test(js) && /e\.target\.open/.test(js),
    'onTraceToggle 里判了 `e.target.open`（toggle 事件收起时也会触发）')

  // ⑨ 「只给任务屏」的另一半：prop **默认关** ⇒ 别的调用点不长这一块。
  //    变异：`default: false` → `default: true` ⇒ 红（对话屏会长出第二份同源数据）。
  assert(/showTrace:\s*\{[^}]*default:\s*false/.test(js),
    'showTrace 的默认值是 false（默认开会让对话屏也长出这一块）')

  // ⑩ 懒取数的第二次守卫：**取成功过**才跳过（失败后再展开 = 用户发起的重试）。
  assert(/if \(trace\.value\) return/.test(js),
    'onTraceToggle 里是 `if (trace.value) return`（⛔ 别写成 `trace.value || traceErr.value`：一次网络抖动之后这块永远是「读取失败」）')
}

console.log('── stores/app.js + 两个调用点 ──')
{
  const store = fs.readFileSync(STORE, 'utf8')
  // ⑪ 数据源。变异：把 URL 换成 `/api/v1/agent/conversation`（会话级读面）⇒ 红。
  assert(/agent\/tasks\/\$\{encodeURIComponent\(id\)\}\/trace/.test(store),
    'getTaskTrace 打的是 `/agent/tasks/${id}/trace`（换回 `/conversation` 就退回会话维度，正是本批要补的那个缺口）')
  assert(/getTaskTrace/.test(store) && /getTaskTrace,/.test(store),
    'getTaskTrace 挂进了 store 的返回对象（不挂出去 = 组件调不到，且是 `undefined is not a function` 那种运行期炸）')

  const tasks = fs.readFileSync(path.join(ROOT, 'src/views/TasksView.vue'), 'utf8')
  assert(/<TaskCard[\s\S]*?show-trace/.test(tasks),
    'TasksView 传了 `show-trace`（不传的话这一块在唯一的任务屏上根本不渲染）')

  // ⑫ 对话屏**不许**传 —— 那是设计稿 §3 的第一个字（「落点是任务屏」）。
  //    变异：往 ChatView 的 <TaskCard> 上加一个 show-trace ⇒ 红。
  const chat = fs.readFileSync(path.join(ROOT, 'src/views/ChatView.vue'), 'utf8')
  const chatCards = chat.match(/<TaskCard[^>]*>/g) || []
  assert(chatCards.length > 0, 'ChatView 里有 <TaskCard>（实际 ' + chatCards.length + ' 个）')
  assert(!chatCards.some(t => /show-trace|:showTrace|showTrace=/.test(t)),
    'ChatView 的 <TaskCard> **一个都没传** show-trace（右栏 TracePanel 已经在摆同一批数据）')
}

console.log('── 产物侧复核（改了源码忘了重建会红）──')
{
  const jsDir = path.join(DIST, 'js')
  const bundles = fs.readdirSync(jsDir).filter(f => /^index\..+\.js$/.test(f))
  assert(bundles.length === 1, 'dist 里恰好一个 index.<hash>.js（实际：' + bundles.join(', ') + '）')
  const js = bundles.length ? fs.readFileSync(path.join(jsDir, bundles[0]), 'utf8') : ''
  assert(js.includes('tk-tr-snap'), '构建产物里出现 `tk-tr-snap` ⇒ 这一段真的进了线上那份')
  assert(js.includes('中断时的快照'), '构建产物里有「中断时的快照」那句标注')
  assert(js.includes('/trace'), '构建产物里有 `/trace` 这个端点路径')
}

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
process.exit(bad ? 1 : 0)

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// 原先住在 `/tmp/js_mutate_trace.sh`（9 条，编号 M1~M10 —— **M7 是空号**，
// 旧脚本里就没有它，⛔ 别补一个来"凑齐"）。
// 🔴 那套旧驱动拿**副本**跑（argv 覆盖开关），本器一律打真文件；
//    于是 M2 那种「搬一块代码」的变异必须用**两处编辑**表达（删原处 + 插到轮次循环里）。
// ⚠️ M9 与 `taskcard_replayable_check.js` 的 M1 看着像、其实不是一件事：
//    那条判 `replayable`（待决行能不能重放），这条判**单次调用**的成败。
const MUTATIONS = [
  ["M1 删掉整个轨迹折叠区", "src/components/TaskCard.vue", [
    ["    <details v-if=\"showTrace\" class=\"tk-trace\" @toggle=\"onTraceToggle\">\n      <summary>\n        <span class=\"tk-tr-t\">轨迹</span>\n        <!-- 收起态（`trace === null`）**什么数字都不显示** —— 理由见上面那段：\n             要显示「N 轮」就得先取数，而一屏 100 张卡就是 100 个请求。\n             ⚠️ 「读取失败」是**唯一**在收起态就能看见的坏消息（否则用户不会去展开它）。 -->\n        <span v-if=\"traceErr\" class=\"tk-tr-bad\">读取失败</span>\n        <span v-else-if=\"trace\" class=\"tk-tr-n\">{{ trace.turns.length }} 轮</span>\n      </summary>\n\n      <div v-if=\"traceErr\" class=\"tk-note err\">{{ traceErr }}</div>\n      <div v-else-if=\"!trace\" class=\"tk-dim\">正在读取…</div>\n      <template v-else>\n        <!-- 空态：⛔ 不留白。`turns` 与快照**都**空是 §4-1 登记过的一条**已知**路径\n             （被终止 / 触顶 / 模型故障的任务不落轮次行），不是异常。 -->\n        <div v-if=\"!trace.turns.length && !snapshot\" class=\"tk-dim\">\n          这个任务没有留下轨迹。\n        </div>\n\n        <div v-for=\"(t, i) in trace.turns\" :key=\"t.id || i\" class=\"tk-tr-turn\">\n          <div class=\"tk-tr-q\">\n            <span class=\"tk-tr-no\">第 {{ i + 1 }} 轮</span>\n            {{ brief(t.question, 60) || '（没有问句）' }}\n          </div>\n          <!-- 🔴 「未得出结论」必须显形（触顶 / 超时 / 模型故障 / 空答案四档，服务端\n               `agent/stats.py` 是分桶的权威处，这里**原文照摆**、不重做口径）。\n               漏了它，一个撞到轮次上限的任务在这块里看起来与正常跑完的一模一样 ——\n               而\"没得出答案\"恰是复盘时第一个要看的事。 -->\n          <div v-if=\"t.unfinished\" class=\"tk-tr-why\">{{ t.unfinished }}</div>\n          <div v-if=\"t.answer\" class=\"tk-tr-a\">{{ brief(t.answer, 140) }}</div>\n          <div v-if=\"!t.trace.length\" class=\"tk-dim\">这一轮没有调用工具。</div>\n          <!-- 逐条调用：**与 `TracePanel` 同一份口径** —— 同一个 `secs()`\n               （`lib/duration.js`，⛔ 别在这里就地写 `toFixed`）、同一条判失败的方式\n               （只有**显式** `ok === false` 才算失败）。视觉另起一份 `.tk-tr-*`：\n               那套 `.tp-*` 规则全挂在 `.trace-panel`（380px 定宽 + 左边框 + 自滚动）\n               下面，搬进来会把一张卡撑成一个面板。 -->\n          <div v-for=\"(r, j) in t.trace\" :key=\"j\" class=\"tk-tr-call\" :class=\"{ fail: r.ok === false }\">\n            <span class=\"tk-tr-dot\"></span>\n            <code>{{ r.tool }}</code>\n            <span class=\"tk-tr-ms\">{{ secs(r.elapsed_ms) }}</span>\n            <div v-if=\"r.summary\" class=\"tk-tr-sum\">{{ r.summary }}</div>\n          </div>\n        </div>\n\n        <!-- 🔴 快照**另起一段**，⛔ 不许并进上面的轮次里当成一条时间线：\n             它是「中断那一刻」的样子，而一个「暂停过 → 恢复 → 跑完」的任务，\n             库里留的仍是**恢复前**那一份（只有 `stop` 那条路会清掉它）\n             ⇒ 混排会让它看起来像\"最后那几步\"，而它其实是中间的旧状态。 -->\n        <div v-if=\"snapshot\" class=\"tk-tr-snap\">\n          <div class=\"tk-tr-snap-h\">中断时的快照</div>\n          <div class=\"tk-dim\">\n            这是<strong>中断那一刻</strong>的步级状态，<strong>不是</strong>任务的最终轨迹：\n            它说得出一件事<strong>没做完</strong>（下面是没跑完的那几步），\n            而上面的轮次只记成功返回的调用。\n            <template v-if=\"snapshot.created_at\">中断时间：{{ snapshot.created_at }}。</template>\n          </div>\n          <div v-if=\"!snapshot.steps.length\" class=\"tk-dim\">快照里没有步级记录。</div>\n          <div v-for=\"(s, i) in snapshot.steps\" :key=\"i\" class=\"tk-tr-call\"\n               :class=\"{ fail: s.ok === false }\">\n            <span class=\"tk-tr-dot\"></span>\n            <code>{{ s.tool || '(未知工具)' }}</code>\n            <!-- 六档 `state` 的原文照摆（⛔ 不在前端翻译成中文再映射 —\n                 服务端 `loop.py` 就是这套词，多一份映射就多一处会漂的东西）。 -->\n            <span class=\"tk-tr-state\">{{ s.state }}</span>\n            <span class=\"tk-tr-ms\">{{ secs(s.elapsed_ms) }}</span>\n          </div>\n        </div>\n      </template>\n    </details>\n",
     ""],
  ], ["找到 .tk-trace 折叠区"]],

  ["M2 把快照挪进轮次循环（混排成一条时间线）", "src/components/TaskCard.vue", [
    ["        <!-- 🔴 快照**另起一段**，⛔ 不许并进上面的轮次里当成一条时间线：\n             它是「中断那一刻」的样子，而一个「暂停过 → 恢复 → 跑完」的任务，\n             库里留的仍是**恢复前**那一份（只有 `stop` 那条路会清掉它）\n             ⇒ 混排会让它看起来像\"最后那几步\"，而它其实是中间的旧状态。 -->\n        <div v-if=\"snapshot\" class=\"tk-tr-snap\">\n          <div class=\"tk-tr-snap-h\">中断时的快照</div>\n          <div class=\"tk-dim\">\n            这是<strong>中断那一刻</strong>的步级状态，<strong>不是</strong>任务的最终轨迹：\n            它说得出一件事<strong>没做完</strong>（下面是没跑完的那几步），\n            而上面的轮次只记成功返回的调用。\n            <template v-if=\"snapshot.created_at\">中断时间：{{ snapshot.created_at }}。</template>\n          </div>\n          <div v-if=\"!snapshot.steps.length\" class=\"tk-dim\">快照里没有步级记录。</div>\n          <div v-for=\"(s, i) in snapshot.steps\" :key=\"i\" class=\"tk-tr-call\"\n               :class=\"{ fail: s.ok === false }\">\n            <span class=\"tk-tr-dot\"></span>\n            <code>{{ s.tool || '(未知工具)' }}</code>\n            <!-- 六档 `state` 的原文照摆（⛔ 不在前端翻译成中文再映射 —\n                 服务端 `loop.py` 就是这套词，多一份映射就多一处会漂的东西）。 -->\n            <span class=\"tk-tr-state\">{{ s.state }}</span>\n            <span class=\"tk-tr-ms\">{{ secs(s.elapsed_ms) }}</span>\n          </div>\n        </div>\n",
     ""],
    ["          </div>\n        </div>\n\n",
     "          </div>\n          <!-- 🔴 快照**另起一段**，⛔ 不许并进上面的轮次里当成一条时间线：\n               它是「中断那一刻」的样子，而一个「暂停过 → 恢复 → 跑完」的任务，\n               库里留的仍是**恢复前**那一份（只有 `stop` 那条路会清掉它）\n               ⇒ 混排会让它看起来像\"最后那几步\"，而它其实是中间的旧状态。 -->\n          <div v-if=\"snapshot\" class=\"tk-tr-snap\">\n            <div class=\"tk-tr-snap-h\">中断时的快照</div>\n            <div class=\"tk-dim\">\n              这是<strong>中断那一刻</strong>的步级状态，<strong>不是</strong>任务的最终轨迹：\n              它说得出一件事<strong>没做完</strong>（下面是没跑完的那几步），\n              而上面的轮次只记成功返回的调用。\n              <template v-if=\"snapshot.created_at\">中断时间：{{ snapshot.created_at }}。</template>\n            </div>\n            <div v-if=\"!snapshot.steps.length\" class=\"tk-dim\">快照里没有步级记录。</div>\n            <div v-for=\"(s, i) in snapshot.steps\" :key=\"i\" class=\"tk-tr-call\"\n                 :class=\"{ fail: s.ok === false }\">\n              <span class=\"tk-tr-dot\"></span>\n              <code>{{ s.tool || '(未知工具)' }}</code>\n              <!-- 六档 `state` 的原文照摆（⛔ 不在前端翻译成中文再映射 —\n                   服务端 `loop.py` 就是这套词，多一份映射就多一处会漂的东西）。 -->\n              <span class=\"tk-tr-state\">{{ s.state }}</span>\n              <span class=\"tk-tr-ms\">{{ secs(s.elapsed_ms) }}</span>\n            </div>\n          </div>\n        </div>\n\n"],
  ], ["与轮次循环**同级**"]],

  ["M3 删掉空态文案", "src/components/TaskCard.vue", [
    ["这个任务没有留下轨迹。",
     ""],
  ], ["空态文案"]],

  ["M4 数据源改回会话维度", "src/stores/app.js", [
    ["/api/v1/agent/tasks/${encodeURIComponent(id)}/trace",
     "/api/v1/agent/conversation"],
  ], ["打的是 `/agent/tasks/${id}/trace`"]],

  ["M5 showTrace 默认开（对话屏长出第二份同源数据）", "src/components/TaskCard.vue", [
    ["showTrace: { type: Boolean, default: false }",
     "showTrace: { type: Boolean, default: true }"],
  ], ["showTrace 的默认值是 false"]],

  ["M6 `trace.value || traceErr.value` 挡住重试", "src/components/TaskCard.vue", [
    ["if (trace.value) return",
     "if (trace.value || traceErr.value) return"],
  ], ["onTraceToggle 里是 `if (trace.value) return`"]],

  ["M8 去掉 toggle 的 open 判断（收起一次多取一次接口）", "src/components/TaskCard.vue", [
    ["if (!e || !e.target || !e.target.open) return",
     "if (!e) return"],
  ], ["判了 `e.target.open`"]],

  ["M9 `ok === false` 写成 `!r.ok`（把「没跑完」画成失败）", "src/components/TaskCard.vue", [
    [":class=\"{ fail: r.ok === false }\"",
     ":class=\"{ fail: !r.ok }\""],
  ], ["用 `ok === false` 判失败"]],

  ["M10 耗时就地写 toFixed（口径出现第二份）", "src/components/TaskCard.vue", [
    ["{{ secs(r.elapsed_ms) }}",
     "{{ (r.elapsed_ms / 1000).toFixed(2) }}"],
  ], ["模板里没有就地写 toFixed"]],

]
