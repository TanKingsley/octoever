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
    assert(/迭代/.test(JSON.stringify(tsum.children)),
      '.tp-turn summary 里写着「迭代 N 次」（不是又一处「N 轮」）')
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
  }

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

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
process.exit(bad ? 1 : 0)
