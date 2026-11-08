// 结构性核对：模板**编译成什么 DOM 层次**，而不是"构建通过了"。
// 起因：`.tp-round > summary` 这种选择器，如果 summary 的父节点不是 `.tp-round`
// 就**静默不匹配** —— 界面照常能用，只是折叠标记和缩进悄悄没了，构建也不会红。
//
// ⚠️⚠️ 写这个脚本时踩到的坑（记下来，否则下次还会踩）：
//   · 静态 `class` 属性在 AST 里是 prop **type 6**（7 是 v-bind/directive）——
//     用 7 找 class 会一条都找不到，而那种失败和"模板里真没这个 class"长得一样。
//   · **带 `v-if` / `v-for` 的元素不是 type 1**：v-if 是 type 9（IF，孩子叫 branches）、
//     v-for 是 type 11（FOR）—— 只按 type===1 走树会在第一个 v-if 处**整棵断掉**，
//     表现是"后面的元素全都找不到"。所以下面的 elementsOf() 要把这些**非 DOM 的结构节点**
//     剥掉再看。
// ⚠️ 本脚本只读仓库文件，不写任何东西。
const fs = require('fs')
const path = require('path')
// 🔴 从 `/tmp` 搬进仓库时**去硬化**（2026-09-28）：原来 5 处写死本机绝对路径，改为按本文件位置推导。
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
const { parse, compileTemplate } = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

const T = { ROOT: 0, ELEMENT: 1, TEXT: 2, COMMENT: 3, IF: 9, IF_BRANCH: 10, FOR: 11 }

let bad = 0
function assert(cond, msg) {
  if (!cond) { bad++; console.log('  🔴 ' + msg) } else { console.log('  ✅ ' + msg) }
}

/* 变异清单（`node checks/mutate.js <本文件>` 读它）—— 格式见 `checks/mutate.js` 顶部：
   `(名字, 目标文件, [(原文, 改成), …], red?)`，`red` 是本条**该**报出的那条不符行的子串。

   🔴 **本清单是 2026-10-02 补的**（批 3）：这份检查此前**一条变异都没有**，
   而它里面守着的那几条（子选择器形态、取模数、dist 与源码一致）全都是有真有假的判据
   —— 按本仓铁律「没红的用例是空用例」，一份从没被变异验过的检查等于一份没验过的检查。
   本次先把批 3 新增的六条判据配上变异（U1~U7）；**存量那几条的变异留给后续批次**
   （⛔ 别在这里虚报"全都配齐了"）。

   ⚠️ `mutate.js` 是**改真文件再立刻还原文**（无 `/tmp` 副本）；跑之前先 `--preflight`。 */
const MUTATIONS = [
  ['U1 turn-summary 谎报回潮（hasMeta 换回裸 t.iters）', 'src/components/TracePanel.vue',
    [["迭代 {{ t.hasMeta ? t.iters : '—' }} 次 · {{ t.hasMeta ? secs(t.ms) : '—' }} · 工具",
      '迭代 {{ t.iters }} 次 · {{ secs(t.ms) }} · 工具']],
    'hasMeta'],
  ['U2 金额段判真值（把「真的花了 0」和「算不出钱」压成一件事）', 'src/components/TracePanel.vue',
    [['<span v-if="g.usage.cost !== null" class="tp-round-u-c">',
      '<span v-if="g.usage.cost" class="tp-round-u-c">']],
    '判的是'],
  ['U3 用量段 class 拼错（样式静默降级成裸文本）', 'src/components/TracePanel.vue',
    [['class="tp-round-u"', 'class="tp-round-uu"']],
    '每轮模型的耗时'],
  ['U4 token 在模板里现算（绕过 toks 的「未知 ⇒ —」）', 'src/components/TracePanel.vue',
    [['{{ toks(g.usage.in) }} → {{ toks(g.usage.out) }} tok',
      '{{ g.usage.in || 0 }} → {{ g.usage.out || 0 }} tok']],
    'lib/usage.js::toks'],
  // ⚠️ CSS 在**仓根**（不在 `frontend-agent/` 里）⇒ 目标路径带 `../`，
  // `mutate.js` 按 `path.resolve(ROOT, target)` 解析（同 `chatview_fold_check.js` 的 F15~F19）。
  ['U5 CSS 里用量段的选择器拼错（模板对了、样式对不上）',
    '../src/octoever/static/css/agent.css',
    [['.trace-panel .tp-round-u{display:flex', '.trace-panel .tp-round-uu{display:flex']],
    '用量段的样式'],
  ['U6 toks 把 0 当成未知（`!n` 吃掉合法的 0）', 'src/lib/usage.js',
    [["if (n == null || n === '') return DASH", 'if (!n) return DASH']],
    'toks(0) 是'],
  ['U7 money 把 0 当成未知（免费被画成「算不出」）', 'src/lib/usage.js',
    [["if (cost == null || cost === '') return DASH", 'if (!cost) return DASH']],
    'money(0) 是'],
  // 🆕 批 10：工具行上的「重试 N 次」。
  ['U8 重试标记判真值（`attempts` 有值就显示 ⇒ 每次调用都挂一句「重试 0 次」）',
    'src/components/TracePanel.vue',
    [['<span class="tp-rt" v-if="r.attempts > 1">重试 {{ r.attempts - 1 }} 次</span>',
      '<span class="tp-rt" v-if="r.attempts">重试 {{ r.attempts - 1 }} 次</span>']],
    'attempts > 1'],
  ['U9 重试标记的 class 拼错（模板对了、样式对不上 ⇒ 静默降级成裸文本）',
    '../src/octoever/static/css/agent.css',
    [['.trace-panel .tp-rt{', '.trace-panel .tp-rtt{']],
    '重试标记的样式'],
  // 🆕 批 ⑦：这一轮挂在流程的哪一步。三条守三个不同的坏法。
  ['U10 步号那段的 class 拼错（模板对了、样式对不上 ⇒ 静默降级成裸文本）',
    'src/components/TracePanel.vue',
    [['class="tp-round-s"', 'class="tp-round-ss"']],
    'summary 里有 .tp-round-s'],
  ['U11 🔴 步号判真值（`step` 是 **0 基** ⇒ 第 1 步整段消失，而其余步一个不少）',
    'src/components/TracePanel.vue',
    [['<span v-if="g.step !== null" class="tp-round-s">',
      '<span v-if="g.step" class="tp-round-s">']],
    '合法的第一步'],
  ['U12 CSS 里步号段的选择器拼错（模板对了、样式对不上）',
    '../src/octoever/static/css/agent.css',
    [['.trace-panel .tp-round-s{font-weight:400', '.trace-panel .tp-round-ss{font-weight:400']],
    '步号那段的样式'],
  // 🆕 2026-10-05 汇总卡片的质感：三条各守一种"看起来什么都没变"的退化。
  ['U13 🔴 汇总卡片那道浮起被"顺手清理"掉（`box-shadow` 删掉）—— 这张卡退回'
    + '"只靠 1.5% 底色差"跟面板分开，看着还是一块白，而其余闸门全绿',
    '../src/octoever/static/css/agent.css',
    [['padding:10px;margin-bottom:10px;box-shadow:var(--shadow-sm)}',
      'padding:10px;margin-bottom:10px}']],
    '汇总卡片要'],
  ['U14 🔴 读数砖的底写成与卡片**同一个** token（`var(--c-bg)` → `var(--c-surface)`）'
    + '—— 四枚砖当场消失、只剩四个数字浮在卡上；不报错、不缺元素、build 全绿',
    '../src/octoever/static/css/agent.css',
    [['background:var(--c-bg);border:1px solid var(--c-border-light)}',
      'background:var(--c-surface);border:1px solid var(--c-border-light)}']],
    '读数砖的底'],
  ['U15 🔴 危险态的数字色改回 `--c-danger`（压 `--c-danger-light`：浅 3.44:1 / 深 1.86:1，'
    + '两个主题都不达 AA —— 而它正是这一屏最该看清的那一位）',
    '../src/octoever/static/css/agent.css',
    [['.trace-panel .tp-stat.hot b{color:var(--c-danger-text)}',
      '.trace-panel .tp-stat.hot b{color:var(--c-danger)}']],
    '危险态的数字'],
  // 🆕 2026-11-08：执行时序堆叠条的连续性（用户报"看上去断断续续"）。
  ['U16 🔴 段又加回各自的圆角 —— 接缝处上下各留一个底色缺口，整条读成虚线'
    + '（不报错、不缺元素、build 全绿）',
    '../src/octoever/static/css/agent.css',
    [['min-width:1px;border-radius:0;', 'min-width:1px;border-radius:var(--radius-code);']],
    '无圆角'],
  ['U17 🔴 段宽改回各自除法（起点/终点不再共用同一个边界值）'
    + '—— 亚像素取整不一致时接缝漏 1px 底色，表现为"断断续续"',
    'src/components/TracePanel.vue',
    [['width: Math.max(0.35, (rt - l) / scale * 100) + 0.05,',
      'width: Math.max(0.35, s.ms / scale * 100),']],
    '同一对边界值'],
]

// 可选 argv[2] / argv[3]：指向**副本**做变异验证用（默认读仓库里的那两个文件）
const OVERRIDE = process.argv.slice(2)
let ovIdx = 0
function compile(file) {
  if (OVERRIDE[ovIdx]) file = OVERRIDE[ovIdx++]
  const src = fs.readFileSync(file, 'utf8')
  const { descriptor, errors } = parse(src, { filename: file })
  if (errors.length) { console.log('SFC 解析错：', errors); process.exit(1) }
  const r = compileTemplate({
    source: descriptor.template.content,
    filename: file,
    id: 'check',
  })
  if (r.errors && r.errors.length) { console.log('模板编译错：', r.errors); process.exit(1) }
  return r.ast
}

/** 把表达式节点读回**模板原文**。
 *  ⚠️ 第四个坑：`'rc' + (…)` 会被编成 **type 8 COMPOUND_EXPRESSION**（静态段 + 动态段），
 *  **没有 `.content`**；而它的 `children` 里静态段是**空对象 `{}`** —— 顺着 children
 *  拼回去会**丢掉静态部分**，得到 `"gidx"` 这种**看着像表达式**的垃圾（我为此又白跑一轮：
 *  报错是「实际 "gidx"」，不细看会以为是取模写错了）。原文只在 **`loc.source`** 里。 */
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

/** 走整棵树：把 IF/FOR 这类结构节点也走进去（它们不是 DOM 节点，但孩子是）。 */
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
function tagList(node) { return elementsOf(node).map(k => '<' + k.tag + '>').join(' ') }

/** 一段 DOM 里**人看得见**的字（文本节点 + 插值表达式的原文）的摘要，截 140 字。
 *  🔴 用在断言消息里，⛔ **别用 `JSON.stringify(整棵子树)`** —— 那一条消息就有 40KB
 *  （AST 节点带 loc/ast/children），而 stdout 是**管道**时 `process.exit()` 会把还没
 *  刷出去的尾部**直接丢掉** ⇒ 表现是「检查确实报了红，可装置的管道里一条 🔴 都没有」
 *  ⇒ 被记成「检查自己崩了」。本仓 `false-green-test-traps` 第 24 条那个坑的另一个入口，
 *  我本轮真踩了（U2~U7 全被判成 broken）。 */
function textSummary(node) {
  const parts = []
  for (const n of walk(node)) {
    if (n.type === T.TEXT) parts.push(n.content || '')
    else if (n.type === 5) parts.push('{{' + exprOf(n.content) + '}}')   // 5 = INTERPOLATION
  }
  return parts.join('·').replace(/\s+/g, ' ').trim().slice(0, 140)
}

/** 找 `class` 含 `cls` 的**直接子元素**，并把它身上那个 `v-if` 的**模板原文**带回来。
 *  🔴 本文件开头记的「v-if 不是 prop」那个坑的**另一半**：`compileTemplate` 跑完
 *  转换管线之后，`v-if` 已经被收成 type 9 的 IF 节点（条件挂在 branch 的 `condition`
 *  上），元素自己只剩静态的 class ⇒ 按 `props.find(p => p.name === 'if')` 找**永远
 *  是空**，而那个空和"模板里真没写 v-if"长得一模一样（我本轮就是这么空跑了一轮）。 */
function findCondChild(parent, cls) {
  for (const n of walk(parent)) {
    if (n.type !== T.IF && n.type !== T.IF_BRANCH) continue
    const branches = n.type === T.IF ? (n.branches || []) : [n]
    for (const b of branches) {
      for (const k of (b.children || [])) {
        if (k.type === T.ELEMENT && hasClass(k, cls)) {
          return { node: k, cond: b.condition ? exprOf(b.condition) : '' }
        }
      }
    }
  }
  return null
}

console.log('── TracePanel.vue ──')
{
  const ast = compile(path.join(ROOT, 'src/components/TracePanel.vue'))

  // 🔴 两层用的是**两种**选择器形态，核对要分别对应（这就是这里要写两条不同断言的原因）：
  //   · `.tp-turn summary`  = **后代**选择器 ⇒ 允许中间隔一个 wrapper div（现状如此）
  //   · `.tp-round > summary` = **子**选择器 ⇒ class 必须在 details 自己身上（下一段）
  const turn = find(ast, 'tp-turn')
  assert(!!turn, '找到 .tp-turn')
  // 🔴 外层那个折叠标记走的是**子**选择器链 `.tp-turn > details > summary::before`
  // （加了 `list-style:none` 之后浏览器自带的小三角就没了，必须自己补一个，
  //  而那三条规则全是 `>`）⇒ **details 必须是 .tp-turn 的直接子元素**。
  // 只断言"里面某处有个 details"是不够的：中间插一层 wrapper，行尾标记会静默消失。
  const inner = turn && elementsOf(turn).find(k => k.tag === 'details')
  assert(!!inner, '.tp-turn 的**直接子元素**里有 <details> ⇒ 「.tp-turn > details > summary」能匹配')
  const tsum = inner && elementsOf(inner).find(k => k.tag === 'summary')
  assert(!!tsum, '那个 <details> 的**直接子元素**是 <summary>（否则浏览器不认它是折叠标题）')
  if (tsum) {
    const ttxt = JSON.stringify(tsum.children)
    assert(/迭代/.test(ttxt),
      '.tp-turn summary 里写着「迭代 N 次」（不是又一处「N 轮」）')
    /* 🆕 批 3 · 两处**谎报**的守卫：`done` 帧到达前 `m.meta` 是 `null`，
       那时循环可能已经跑了 3 轮，而模板原本写的是 `t.iters` / `secs(t.ms)`
       ⇒ 显示「迭代 **0** 次 · 0.00 s」，一句**编造**（0.00 s 在 `secs` 的口径里
       恰恰是"测到了，是 0"）。⇒ 必须由 `hasMeta` 分流到 `—`。
       ⛔ 这条不是排版偏好：读的人会据此判断"这一轮很快就答完了 / 根本没跑"。 */
    assert(/hasMeta/.test(ttxt),
      '.tp-turn summary 用 `t.hasMeta` 分流「有汇总帧 / 还没有」（实际那段是 '
      + textSummary(tsum) + '）—— 裸写 `t.iters` 会在进行中显示「迭代 0 次」')
    assert(/'—'/.test(ttxt) || /"—"/.test(ttxt),
      '.tp-turn summary 的未知分支是 `—`（不是 0：0 是**测到了**，两者不能混）')
  }

  const round = find(ast, 'tp-round')
  assert(!!round, '找到 .tp-round')
  assert(round && round.tag === 'details',
    '.tp-round **本身**是 <details>（实际 ' + (round && round.tag) + '）—— 套一层 div 就会让下面几条全落空')
  const rsum = round && elementsOf(round).find(k => k.tag === 'summary')
  assert(!!rsum, '.tp-round 的**直接子元素**里有 <summary> ⇒ 「.tp-round > summary」能匹配')
  const openProp = round && (round.props || []).some(p => (p.type === 6 || p.type === 7) && p.name === 'open')
  assert(openProp, '.tp-round 带 `open`（不给的话原生 details 默认是**收起**的）')

  const calls = round ? elementsOf(round).filter(k => hasClass(k, 'tp-call')) : []
  assert(calls.length > 0,
    '.tp-call 是 .tp-round 的**直接子元素** ⇒ 「.tp-round > .tp-call」能匹配（那条缩进生效）')

  // 颜色档 `:class="'rc' + (g.idx % N)"`：拼错了 → `--rc` 不生效 → 左边条**全灰**
  // （CSS 里写了 `var(--rc, var(--c-border))` 兜底，所以是不报错的降级）。
  // ⚠️ 第三个 AST 坑：`v-bind` 指令节点的 `name` 是 **'bind'**，`class` 在 **`arg`** 上，
  // 表达式在 **`exp`** 里（不是 `value`）—— 按 `name==='class'` / `value.content` 找
  // 只会拿到空串，而那种失败看起来就像"模板里没有动态 class"。
  const dyn = round && (round.props || []).find(p => p.type === 7 && p.name === 'bind'
    && p.arg && p.arg.content === 'class')
  assert(!!dyn, '`.tp-round` 上有 `:class`（没有则各轮左边条同色）')
  const expr = dyn ? exprOf(dyn.exp) : ''
  const mod = /['"]rc['"]\s*\+[^%]*%\s*(\d+)/.exec(expr)
  assert(!!mod, '颜色档写成 `\'rc\' + (… % N)`（实际 ' + JSON.stringify(expr) + '）')

  // JS 的取模数必须与 CSS 里定义的档数**一致**：多了 = 有档永远取不到，少了 = 有色值取不到
  // ⚠️ 可用 TRACE_CSS 指向 /tmp 副本做变异验证 —— **别拿仓库里那个文件做 sed**，
  // 它带着未提交的改动，改坏了就是真丢工作。
  const css = fs.readFileSync(process.env.TRACE_CSS
    || path.join(REPO, 'src/octoever/static/css/agent.css'), 'utf8')
  const defined = (css.match(/\.tp-round\.rc\d+\{/g) || []).length
  if (mod) {
    assert(Number(mod[1]) === defined,
      'CSS 里的颜色档数（' + defined + '）与 JS 的取模数（' + mod[1] + '）一致')
  }
  assert(/\.tp-round\{[^}]*border-left:3px solid var\(--rc/.test(css),
    'CSS 里 `.tp-round` 的左边条用的是 `var(--rc, …)`（没这条则颜色永远不生效）')
  // 上一条只证明 CSS 写了，这两条证明**选择器形态与 DOM 层次对得上**（都是 `>`）
  assert(/\.tp-turn > details > summary::before\{/.test(css),
    'CSS 里收起的三角是 `.tp-turn > details > summary::before`（子选择器，形态要对上）')
  assert(/\.tp-turn > details\[open\] > summary::before\{/.test(css),
    'CSS 里有 `[open]` 态的另一个三角（少了它则展开后仍显示"▸"）')
  /* 🆕 批 3 · 用量段的选择器必须是 **`.tp-round-u`**（模板里的 class）。
     写错一个字不报错、构建也过 —— 只是那段变成**没样式的裸文本**，
     挤在 summary 右侧和状态胶囊贴在一起（和 `.tp-round-c` 拼错是同一种静默降级）。 */
  assert(/\.trace-panel \.tp-round-u\{/.test(css),
    'CSS 里有 `.trace-panel .tp-round-u{…}`（用量段的样式；没有则那段是裸文本）')

  // 产物侧复核：线上跑的是 dist 里那份，不是源码。这条能抓住"改了源码忘了重建"
  // （我本轮真犯过一次：源码已是 <details>，dist 里还是老的）。
  const distJs = path.join(DIST, 'js')
  const bundles = fs.readdirSync(distJs).filter(f => /^index\..+\.js$/.test(f))
  assert(bundles.length === 1, 'dist 里恰好一个 index.<hash>.js（实际：' + bundles.join(', ') + '）')
  const js = bundles.length ? fs.readFileSync(distJs + '/' + bundles[0], 'utf8') : ''
  const bm = /"tp-round"\s*,\s*['"]rc['"]\s*\+\s*\w+\.idx\s*%\s*(\d+)/.exec(js)
  assert(!!bm, '构建产物里是 `["tp-round","rc"+<…>.idx%N]` ⇒ 颜色绑定真的进了线上那份')
  if (bm && mod) {
    assert(bm[1] === mod[1], '产物里的取模数（' + bm[1] + '）与源码里的（' + mod[1] + '）一致')
  }
  assert(/class:"tp-round",open:""/.test(js) === false,
    '产物里**没有**"有 tp-round 无动态 class"的旧形态（那说明 dist 是重建前的）')

  if (rsum) {
    const cs = elementsOf(rsum).map(k => classes(k))
    assert(cs.some(c => c.includes('tp-round-n')), 'summary 里有 .tp-round-n（第 N 轮）')
    assert(cs.some(c => c.includes('tp-round-c')), 'summary 里有 .tp-round-c（M 次调用）')
    assert(cs.some(c => c.includes('tp-status')), 'summary 里有 .tp-status（成功/失败胶囊）')

    /* 🆕 批 3 · 每轮**模型**的耗时 / 用量 / 金额（`rounds[].ms/in/out/cost/cur`）。
       🔴 位置是硬约束：必须在 `summary` 里 —— 这一屏逐轮折叠往下读时，
       summary 是**唯一**在收起状态下还看得见的那一行（与 `.tp-round-c` 同一条理由）。 */
    const u = elementsOf(rsum).find(k => hasClass(k, 'tp-round-u'))
    assert(!!u, '.tp-round > summary 里有 .tp-round-u（每轮模型的耗时/用量/金额）')
    if (u) {
      const uc = elementsOf(u).map(k => ({ cls: classes(k), node: k }))
      assert(uc.some(x => x.cls.includes('tp-round-u-t')), '用量段里有 .tp-round-u-t（模型耗时）')
      assert(uc.some(x => x.cls.includes('tp-round-u-k')), '用量段里有 .tp-round-u-k（token）')
      const costSpan = uc.find(x => x.cls.includes('tp-round-u-c'))
      assert(!!costSpan, '用量段里有 .tp-round-u-c（金额）')
      // 🔴 三个数各走**各自那一个**呈现函数 —— 在这层现算等于把「未知 ≠ 零」
      // 这条口径复制成三份，改一处漏两处（这正是 `lib/duration.js` 存在的理由）。
      const utxt = JSON.stringify(u.children)
      assert(/secs\(/.test(utxt), '耗时走 `lib/duration.js::secs`（未知 ⇒ `—`），⛔ 不在这里现算')
      assert(/toks\(/.test(utxt), 'token 走 `lib/usage.js::toks`（未知 ⇒ `—`）')
      assert(/money\(/.test(utxt), '金额走 `lib/usage.js::money`（未知 ⇒ `—`）')
      /* 🔴🔴 金额那段的 `v-if` 必须判 **`!== null`**，⛔ 不能判真值。
         后端刻意**不给** `cost` 键表示"算不出钱"（没启用的成本模型 / 定价 0 / 包月），
         而 `cost: 0` 是**真的免费**（本地模型）。判真值会把这两件事混成一件：
         免费的轮次金额整段消失 —— 读者只能理解成"没测到"。 */
      const cv = findCondChild(u, 'tp-round-u-c')
      const cexpr = cv ? cv.cond : ''
      assert(!!cv, '金额那段有 `v-if`（没有条件 ⇒ 算不出钱时也会渲染成 `—`）')
      assert(/!==\s*null/.test(cexpr),
        '金额那段的 `v-if` 判的是 `!== null`（实际 ' + JSON.stringify(cexpr) + '）'
        + '—— 判真值会把「真的花了 0」和「算不出钱」压成同一个`不显示`')
    }
  }

  /* 🆕 批 ⑦ · 这一轮挂在**流程**的哪一步（`rounds[].step/steps`）。
     🔴 `v-if` 必须判 **`!== null`**，⛔ 不能判真值：`step` 是 **0 基**，
     而 `0` 是**合法的第一步** ⇒ `v-if="g.step"` 会让第 1 步整段消失、其余步一个不少，
     读者只能理解成"这条流程是从第 2 步开始的"。⚠️ 与金额那一段是**同一条**纪律
     （`0` 是合法值，`null` 才是"没有"），只是这里的 `0` 更隐蔽 —— 它是个**步号**。
     ⚠️ 位置同样在 `summary` 里：收起时那一行是唯一还看得见的。 */
  const sSpan = rsum ? find(rsum, 'tp-round-s') : null
  assert(!!sSpan, '.tp-round > summary 里有 .tp-round-s（这一轮挂在流程的哪一步）'
    + '—— 紧挨轮号，⛔ 不另起一行（收起时看不见）')
  const sv = rsum ? findCondChild(rsum, 'tp-round-s') : null
  assert(!!sv, '步号那一段有 `v-if`（没有条件 ⇒ **没挂流程**的轮也会渲染出一句'
    + '「第 NaN 步 / 共 undefined 步」）')
  assert(!!sv && /!==\s*null/.test(sv.cond),
    '步号那段的 `v-if` 判的是 `!== null`（实际 ' + JSON.stringify(sv ? sv.cond : '') + '）'
    + '—— 判真值会把「第 1 步」与「没挂流程」压成同一个`不显示`：`step` 是 **0 基**，'
    + '`0` 是合法的第一步')
  assert(/共/.test(JSON.stringify(sSpan ? sSpan.children : [])),
    '步号那段的文案里有「共 … 步」（与注入给模型的那句同措辞，复盘时人工对得上；'
    + '实际：' + JSON.stringify(sSpan ? sSpan.children : []) + '）')
  /* 🔴 CSS 在**仓根**（不在 `frontend-agent/` 里）。判"模板对了、样式有没有跟上"：
     少了它那一段是裸文本，而**没有任何别的检查看得见**。 */
  assert(/\.trace-panel \.tp-round-s\{/.test(css),
    'CSS 里有 `.trace-panel .tp-round-s{…}`（步号那段的样式；没有则它是裸文本）')

  // 嵌套：.tp-round 得在外层那个 details 的**内容区**里，不能落进它的 summary
  const nestedOk = (() => {
    for (const n of walk(ast)) {
      if (n.type === T.ELEMENT && hasClass(n, 'tp-turn')) {
        return elementsOf(n).some(k => k.tag !== 'summary' && !!find(k, 'tp-round'))
      }
    }
    return false
  })()
  assert(nestedOk, '.tp-round 嵌在 .tp-turn 的**内容区**（不是在 summary 里）')

  /* 🆕 批 10 · 工具行上的「重试 N 次」（`trace` 行的第七个键 `attempts`）。
     🔴 判据必须是 **`> 1`**，⛔ 不是"有值就显示"：`attempts = 1`（一次就成）是常态，
     每次都显示等于把噪声当信息；而**缺键 = 未知**（本行上线之前落的 `trace` 行里
     没有这个键）⇒ `undefined > 1` 为 false，正好等于"一个字都不出现"。
     ⛔ 写成 `r.attempts || 1` 或判真值，都会把"不知道"说成一个确定的结论 ——
     而复盘这一屏的全部意义就在分清「一次就成了」与「试了三次才成」。 */
  const rt = findCondChild(ast, 'tp-rt')
  const rtexpr = rt ? rt.cond : ''
  assert(!!rt, '工具行上有 .tp-rt 且带 `v-if`（没有条件 ⇒ 每次调用都挂一句「重试 0 次」）')
  assert(/attempts/.test(rtexpr) && /^[\s\S]*>\s*1\s*$/.test(rtexpr),
    '.tp-rt 的 `v-if` 判的是 `attempts > 1`（实际 ' + JSON.stringify(rtexpr) + '）'
    + '—— ⛔ 不判真值、更不 `|| 1`：缺键是「未知」，把未知说成"确实只试了一次"是编造事实')
  assert(/\.trace-panel \.tp-rt\{/.test(css),
    'CSS 里有 `.trace-panel .tp-rt{…}`（重试标记的样式；拼错一个字则那段是没样式的裸文本）')

  /* 🆕 2026-10-05 · 汇总卡片的"质感"（用户：「尤其是那个统计卡，加点质感」）。
     三条各守一种**静默**退化 —— 都不报错、不缺元素、`npm run build` 全绿，
     唯一的现象是"这张卡看着还是一块白的"。⛔ 三条都是**样式**判据，不碰模板。 */
  // ⚠️ 取规则体而不是全文 `.test()`：规则被改名/删掉时取到 `''`，
  //    而下面的判据都要求"体里有什么" ⇒ 取不到就当场红，⛔ 不会变成恒绿的空操作。
  const ruleOf = sel => {
    const m = new RegExp(sel.replace(/\./g, '\\.') + '\\{([^}]*)\\}').exec(css)
    return m ? m[1] : ''
  }
  const cardRule = ruleOf('.trace-panel .tp-card')
  const statRule = ruleOf('.trace-panel .tp-stat')
  const hotBRule = ruleOf('.trace-panel .tp-stat.hot b')
  const bgOf = s => (/background:([^;}]+)/.exec(s) || [, ''])[1].trim()

  // ① 卡片抬得起来：边 `--c-border` + 一道 `--shadow-sm`。
  //    ⛔ 原来那条 `--c-border-light` 压 `--c-surface-alt` 只有 1.12:1 ⇒ 这张卡
  //    只靠 1.5% 的底色差跟面板分开，"是一块白"而不是"是一张卡"。
  assert(/box-shadow:var\(--shadow-sm\)/.test(cardRule),
    '① 🔴 汇总卡片要**抬起来**：`.tp-card` 里得有 `box-shadow:var(--shadow-sm)`'
    + '（实际规则：' + JSON.stringify(cardRule) + '）—— 少了它这张卡退回'
    + '"只靠 1.5% 底色差"与面板分开，而没有任何别的东西看得见')

  // ② 🔴🔴 最值钱的一条：读数砖的底必须**与卡片不是同一个 token**。
  //    写成 `var(--c-surface)` 就是与卡同底 ⇒ 四枚砖**当场消失**（只剩四个数字浮在卡上），
  //    而这是"少了一层"、不是"多了个错"：不报错、不缺元素、build 全绿。
  //    ⚠️ 也必须是 token（`var(--…)`）：写死一个浅色 hex 在**深色主题下**会与卡底撞成
  //    同色 ⇒ 浅色全对、深色砖块静默消失 —— 与滑块那道渐变是**同一族**的坏法。
  const cardBg = bgOf(cardRule), statBg = bgOf(statRule)
  assert(/^var\(--/.test(statBg) && !!cardBg && statBg !== cardBg,
    '② 🔴 读数砖的底走 token 且**不等于**卡片的底（砖 ' + JSON.stringify(statBg)
    + ' vs 卡 ' + JSON.stringify(cardBg) + '）—— 同一个 token 就是"砖块静默消失"，'
    + '写死 hex 就是"深色主题下消失"，两种都不会有别的检查报红')

  // ③ 🔴🔴 危险态的**数字**走 `--c-danger-text`，⛔ 不是 `--c-danger`。
  //    后者压 `--c-danger-light`：浅色 **3.44:1**、深色 **1.86:1** —— 两个主题都不达 AA，
  //    而它是 17px 的粗体数字、正是这一屏最该看清的那一位。`--c-danger-text` 两边各 7.05:1，
  //    且与同一张卡里的 `.tp-status.err` 是**同一个色对**（同一件事不该有两种红）。
  assert(/color:var\(--c-danger-text\)/.test(hotBRule),
    '③ 🔴 危险态的数字是 `var(--c-danger-text)`（实际规则：' + JSON.stringify(hotBRule)
    + '）—— ⛔ 不是 `var(--c-danger)`：后者压 `--c-danger-light` 浅 3.44:1 / 深 1.86:1')

  /* 🆕 2026-11-08 · 执行时序的堆叠条必须**看上去是连续的**（用户原话：
     「看上去断断续续的，我需要的是看上去虽然拼接在一起，但是是连续的，只是颜色有分层」）。
     病根是**每段各给一个圆角**：相邻两段的圆角在接缝处上下各留一个底色缺口，
     整条就读成虚线。⇒ 段必须是无圆角矩形，圆角只由轨道自己给
     （`border-radius` + `overflow:hidden` 裁出两端的圆头）。
     另一条：段起点/宽度必须由**同一对边界值**算出（上段右端 === 下段左端），
     各自独立除法在亚像素上取整不一致时会漏 1px 底色 —— 同样只表现为"断断续续"，
     不报错、build 全绿、没有任何别的检查看得见。 */
  const segRule = ruleOf('.trace-panel .tp-tl-seg')
  assert(/border-radius:0/.test(segRule),
    '④ 执行时序的段是**无圆角**矩形（实际规则：' + JSON.stringify(segRule) + '）—— '
    + '每段一个圆角会在接缝处漏出底色，整条读成"断断续续"')
  const trackRule = ruleOf('.trace-panel .tp-tl-track')
  assert(/overflow:hidden/.test(trackRule) && /border-radius:/.test(trackRule),
    '⑤ 轨道自己带圆角 + `overflow:hidden` ⇒ 两端的圆头由轨道裁出来（实际：'
    + JSON.stringify(trackRule) + '）')
  const tpSrc = fs.readFileSync(path.join(ROOT, 'src/components/TracePanel.vue'), 'utf8')
  assert(/left:\s*l\s*\/\s*scale\s*\*\s*100/.test(tpSrc)
    && /\(rt\s*-\s*l\)\s*\/\s*scale\s*\*\s*100/.test(tpSrc),
    '⑥ makeTl 的段起点/宽度由**同一对边界值**（`l` / `rt - l`）算出'
    + '—— 各自独立除法会在亚像素上取整不一致，接缝漏底色')
}

console.log('── AgentConfigPanel.vue（步 3c 的两个行上标记）──')
{
  const ast = compile(path.join(ROOT, 'src/components/AgentConfigPanel.vue'))
  // 🔴 注意：技能组那几行**也是** `.cfg-tool`，所以按 class 找会先命中它 ——
  // 必须要求这一行里带知识库那两处标记之一，否则核对的是另一个分组。
  let row = null
  for (const n of walk(ast)) {
    if (n.type === T.ELEMENT && hasClass(n, 'cfg-tool')
      && elementsOf(n).some(k => hasClass(k, 'cfg-kb-def'))) { row = n; break }
  }
  assert(!!row, '找到**知识库**那一行（带 .cfg-kb-def 的那个 .cfg-tool）')
  const cs = row ? elementsOf(row).map(k => classes(k)) : []
  assert(cs.some(c => c.includes('cfg-tag') && c.includes('inline') && c.includes('hi')),
    '行里有 .cfg-tag.inline.hi（⚠ 此处检不到）—— 少了 inline 会被 margin-left:auto 推到行尾')
  const tags = row ? elementsOf(row).map(k => k.tag) : []
  assert(tags[tags.length - 1] === 'code',
    'id 的 <code> 排在行内最末（实际：' + tags.join(' > ') + '）')
}

console.log('── lib/usage.js（每轮用量的呈现口径）──')
{
  /* ⚠️ 那个文件是 **ESM**（`export function`），本脚本是 CJS ⇒ `require` 直接抛
     `Unexpected token 'export'`。这里剥掉 `export ` 关键字后求值，只取两个纯函数
     （⛔ 不 import 别的：那个文件本来就只依赖入参）。 */
  let U = null
  const usrc = fs.readFileSync(path.join(ROOT, 'src/lib/usage.js'), 'utf8')
  try {
    U = new Function(usrc.replace(/\bexport\s+/g, '') + '\nreturn { toks: toks, money: money }')()
  } catch (e) {
    console.log('  🔴 lib/usage.js 求值失败：' + e.message)
  }
  assert(!!U, 'lib/usage.js 能求值出 { toks, money }')
  if (U) {
    /* 🔴 这一屏唯一会**骗人**的地方就是"未知被画成零"。三条分别钉三种缺席
       （`null` / `undefined` / 空串），⛔ 少钉一种就会漏掉一条真会走到的路径。 */
    assert(U.toks(null) === '—' && U.toks(undefined) === '—' && U.toks('') === '—',
      'toks 的未知（null / undefined / 空串）一律 `—`')
    assert(U.toks(0) === '0',
      'toks(0) 是 `0` 不是 `—`：0 个 token 是**测到的**结果，不是"没测到"')
    assert(U.toks(999) === '999' && U.toks(1200) === '1.2k' && U.toks(3000) === '3k',
      'toks 的紧凑口径：<1000 原样 · 整千不留尾巴（3000 ⇒ `3k` 不是 `3.0k`）· 否则一位小数')
    assert(U.money(null, 'CNY') === '—' && U.money(undefined, 'CNY') === '—',
      'money 的未知一律 `—`（"算不出钱" ⛔ 不能画成 ¥0.00）')
    assert(U.money(0, 'CNY') === '¥0.00',
      'money(0) 是 `¥0.00` 不是 `—`：真的免费是**测到的**结果')
    assert(U.money(0.0005, 'CNY') === '¥0.0005',
      '小额（0 < x < 0.01）给四位小数 —— 否则四舍五入成 `¥0.00`，读起来像免费')
    assert(U.money(1.5, 'CNY') === '¥1.50' && U.money(1.5, 'USD') === '$1.50',
      'CNY / USD 各给符号')
    assert(U.money(1.5, 'EUR') === '1.50 EUR',
      '认不出的币种**后缀代码**（⛔ 不丢币种、也不猜成 ¥）')
  }
}

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
/* 🔴 收尾用 `process.exitCode` 而**不是** `process.exit()`：stdout 是**管道**时
   （`mutate.js` 就是这么调它的）`process.exit()` 会把还没刷出去的尾部丢掉 ——
   于是"检查报了红"与"检查没报红"在装置眼里长得一样，被记成「检查自己崩了」。
   交给进程自然退出，stdout 会先刷干净。（退出码语义不变，`spawnSync` 照样看得见。） */
process.exitCode = bad ? 1 : 0
