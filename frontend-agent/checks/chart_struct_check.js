/* 对话屏里的**数据图表内联渲染**（`src/lib/chart.js`，2026-10-23，S10b-B2）。
 *
 * ## 为什么需要这一份
 *
 * 与 `mermaid_struct_check.js` 同一类：这几条红线被删掉之后 **build 全绿、
 * 其余检查全绿、屏幕上看着完全正常**，只有一处细节不对 ——
 *
 *   1. 🔴🔴 **在浏览器里自己拼 option**（"省一次服务端往返"）。
 *      围栏里只有列名映射，**没有数据** ⇒ 只能拿上下文里那点东西去编。
 *      真症状是「对话里的图和导出的图不是同一张」，**两边都不报错**
 *      （导出走服务端 `utils/chart_spec.build_option`，是本仓唯一那份实现）。
 *   2. 🔴 **`backgroundColor` 不改掉** ⇒ 深色界面上贴一块纯白板。
 *      option 里那个 `#fff` 是给**导出 PNG** 用的，内联不能照搬。
 *   3. 🔴 **`.ech-canvas` 没有高度** ⇒ ECharts 初始化时按容器量尺寸，量到 0
 *      ⇒ 画出来是一片空白，**不报错**。
 *   4. 🔴 **`v-chart` 挪到父级**（看着更"整齐"）⇒ 指令扫的是自己这个元素的子节点，
 *      而 `v-html` 换的正是**那个元素**的子节点 ⇒ 永远扫不到。
 *   5. 🔴 **`done` 或 `restore()` 少接一处** ⇒ 「实时有图、刷新没图」
 *      （本文件已经栽过一次同形的坑，见 `rounds` 那对。
 *   6. 🔴 **画不出来的围栏被"补"成空图** ⇒ 比没有图更误导人。
 *
 * ⚠️ **断言前必须剥注释**：`lib/chart.js` 的注释里逐字写着 `backgroundColor`、
 * `setOption`、`JSON.parse` 这些词（注释与代码互为解释）⇒ 不剥就是满分自欺。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

const ELEM = 1

/** 相对 `frontend-agent/`（MUTATIONS 的 `target` 也走这个基准）。 */
const LIB = 'src/lib/chart.js'
const CHAT = 'src/views/ChatView.vue'
/** ⚠️ 相对**仓根**。 */
const CSS = 'src/octoever/static/css/agent.css'
const VENDORED = 'src/octoever/static/js/lib/echarts/echarts.min.js'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const read = p => fs.readFileSync(p, 'utf8')
/** 抹掉注释（块注释 + **整行** `//`），理由见文件头最后一段。 */
const strip = s => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^[ \t]*\/\/.*$/gm, '')

const lib = strip(read(path.join(ROOT, LIB)))
const chatSrc = read(path.join(ROOT, CHAT))
const css = strip(read(path.join(REPO, CSS)))

/* ── 1~2：脚本来源与 vendored 文件 ─────────────────────────────────────── */

assert(/const SCRIPT_SRC = '\/static\/js\/lib\/echarts\/echarts\.min\.js'/.test(lib),
  '🔴 `SCRIPT_SRC` 指向 vendored 的那一份（`/static/js/lib/echarts/echarts.min.js`）'
  + ' —— 路径写错就是静默 404，每张图只剩一句"组件加载失败"')

assert(fs.existsSync(path.join(REPO, VENDORED)),
  '🔴 vendored `echarts.min.js` 必须在位（离线部署取不到 CDN）')

/* ── 3~5：🔴🔴 option 只能来自服务端 ─────────────────────────────────────── */

assert(!/JSON\.parse\s*\(/.test(lib),
  '🔴🔴 `lib/chart.js` 里**不许出现 `JSON.parse`** —— 围栏里只有列名映射、没有数据，'
  + '在这边解析它只能编数（症状：对话里的图和导出的图不是同一张，两边都不报错）')

const setOptCalls = lib.split(
  'inst.setOption({ ...chartOption(option), backgroundColor: \'transparent\' })').length - 1
assert(setOptCalls === 2,
  '🔴 `setOption` 只允许**展开服务端给的 option**，且唯一被改写的键是 `backgroundColor`'
  + '（内联渲染时那个给导出用的 `#fff` 会在深色界面上变成一块白板）；'
  + '🔴 对话屏（`draw`）与向导预览（`mountOption`）**两条路径都要**改底色')

/* 🆕 地图：`chartOption()` **只许摘说明块**（`_octo*`），⛔ 不许改数据键。
   它存在的唯一理由：服务端把 `_octoMap`（包键 / 未匹配清单）挂在 option 上，
   ECharts 不认识它。摘完仍然**原样展开**其余键 —— 这条断言防的是有人顺手
   在 `chartOption()` 里"补"一个轴、改一个 series。 */
assert(/function chartOption\(option\)[\s\S]{0,240}_octo/.test(lib)
  && /out\[k\] = option\[k\]/.test(lib),
  '🔴 地图的 `chartOption()` 只允许摘掉 `_octo*` 说明块，其余键**原样展开**'
  + '（在浏览器里补轴/改序列 ⇒ 对话里的图和导出的图不是同一张）')

assert(lib.includes("api.init(canvas, isDark() ? 'dark' : null"),
  '🔴 深色主题下要用 ECharts 的 `dark` 主题（只改底色不改文字 ⇒ 深色底上黑字）')

/* ── 6：容器高度 ───────────────────────────────────────────────────────── */

assert(/\.ech-canvas\{height:\d+px/.test(css),
  '🔴 `.ech-canvas` **必须写死高度** —— ECharts 初始化时按容器量尺寸，量到 0 就是一片空白，'
  + '而它**不报错**')

/* ── 7：画不出来的保留源码 ─────────────────────────────────────────────── */

assert(/if \(!option\) continue/.test(lib),
  '🔴 服务端没给 option 的围栏要 `continue`（**保留源码**）'
  + ' —— 补一张空图比没有图更误导人')

/* ── 7b：🔴🔴 围栏源码两侧都要归一 ───────────────────────────────────────── */

/* 这条是**2026-10-23 当场实测出来的真缺陷**（不是推演）：
   服务端 `extract_specs` 取 `m.group(2).strip("\n")`，而 marked 渲染出的
   `<code>` 文本**末尾带一个换行**（`node -e "marked.parse(...)"` 实测：
   `<pre><code class="language-chart">{…}\n</code></pre>`）⇒ 逐字比较永远不命中。
   症状与"服务端没给 option"**一模一样**（图静默退回围栏源码、两端都不报错）。
   ⚠️ 这里只能守住"归一这一步还在、且两侧都走它"；归一本身是否覆盖了换行，
   看 `norm()` 的实现 + CH9 变异（把 `.get(norm(...))` 退回 `.get(src)` 必红）。 */
assert(/bySrc\.set\(norm\(c\.src\)/.test(lib)
  && /const src = norm\(code\.textContent\)/.test(lib)
  && /bySrc\.get\(src\)/.test(lib),
  '🔴🔴 围栏源码**两侧都要归一**（`norm()` 去掉首尾换行）—— 服务端 `strip("\\n")`、'
  + 'marked 的 `<code>` 文本末尾带换行 ⇒ 逐字比永远不会命中，图静默退回源码')

/* ── 8：按钮与画布是兄弟 ───────────────────────────────────────────────── */

assert(lib.includes('\'</div><div class="ech-canvas"></div>\''),
  '🔴 下载按钮是 `.ech-canvas` 的**兄弟**（放进画布会改变 ECharts 量到的容器尺寸）')

/* ── 9~11：模板接线 ────────────────────────────────────────────────────── */

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  if (Array.isArray(node.children)) for (const c of node.children) walk(c, fn)
  if (node.branches) for (const c of node.branches) walk(c, fn)
  if (node.elseBranch) walk(node.elseBranch, fn)
}
function tmplAst(file) {
  const { descriptor, errors } = sfc.parse(read(path.join(ROOT, file)), { filename: file })
  assert(!errors || !errors.length, `SFC 解析无错（${file}）`)
  return descriptor.template && descriptor.template.ast
}
const isDir = (n, name) => (n.props || []).some(p => p.type === 7 && p.name === name)
const dirCount = (root, name) => {
  let n = 0
  walk(root, x => { if (x.type === ELEM && isDir(x, name)) n++ })
  return n
}

const chatAst = tmplAst(CHAT)
assert(chatAst && dirCount(chatAst, 'chart') === 1,
  '🔴 ChatView 的 `v-chart` 恰好 **1 处**（0 处 = 图不画；2 处 = 两层都扫，其中一层恒空）')

const chatHtml = (() => {
  let hit = null
  walk(chatAst, n => {
    if (hit || n.type !== ELEM) return
    const p = (n.props || []).find(x => x.type === 7 && x.name === 'html')
    if (p && p.exp && String(p.exp.content).includes('render(m.answer)')) hit = n
  })
  return hit
})()
assert(chatHtml && isDir(chatHtml, 'chart'),
  '🔴 `v-chart` 必须挂在 `v-html` **同一层**'
  + '（挂到父级就扫不到 `v-html` 刚换进来的代码块 ⇒ 图静默退回源码）')

assert(/import\s*\{\s*vChart\s*\}\s*from\s*'\.\.\/lib\/chart\.js'/.test(chatSrc),
  '🔴 ChatView `import { vChart } from \'../lib/chart.js\'`'
  + '（漏 import 时 Vue 只把它当普通属性，图不画、**没有任何报错**）')

/* ── 12~13：两条到达路径都必须带上 charts ───────────────────────────────── */

assert(chatSrc.includes('m.charts = Array.isArray(evt.charts) ? evt.charts : []'),
  '🔴 `done` 分支要设置 `m.charts`（实时那条路径）')

assert(chatSrc.includes('charts: Array.isArray(t.charts) ? t.charts : [],'),
  '🔴 `restore()` 也要带上 `charts`（刷新那条路径）—— 只接一处就是「实时有图、刷新没图」')

/* ── 14：产物真的重建过 ─────────────────────────────────────────────────── */

const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
let bundle = ''
try {
  const html = read(path.join(DIST, 'index.html'))
  const m = /\/agent-dist\/js\/(index\.[A-Za-z0-9_-]+\.js)/.exec(html)
  bundle = m ? read(path.join(DIST, 'js', m[1])) : ''
} catch (e) { bundle = '' }
assert(bundle.includes('data-ech-act'),
  '🔴 产物里有 chart 那一套（`data-ech-act`）'
  + ' —— 源码改了没 `npm run build` 时，线上那份还是旧包，而源码检查全绿')

/* ── 输出 ───────────────────────────────────────────────────────────────── */

console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
  process.exit(1)
}
console.log(`\n全部 ${ok.length} 条通过`)

// ── 变异数据：`checks/mutate.js` 读它（⛔ 不 require 本文件）───────────────────
/* ⚠️ 每条改的都是**"看起来更省事 / 更整齐的那一版"**，⛔ 不是"明显坏掉"。
   共同症状：build 全绿、其余检查全绿、屏上看着完全正常。
   ⚠️ 锚串必须**恰好命中 1 次**（`mutate.js` 的预检会打红），所以带足上下文。
   ⚠️ `red` 是**断言原文的逐字子串**，⛔ 别照自己的话写。 */
const MUTATIONS = [
  ['CH1 🔴🔴 内联时照搬导出那个 `#fff` 底色（深色界面上贴一块纯白板）',
   'src/lib/chart.js',
   [["    // 🔴 唯一允许改写的键：见模块头「深色主题」\n    inst.setOption({ ...chartOption(option), backgroundColor: 'transparent' })",
     "    inst.setOption({ ...chartOption(option) })"]],
   '唯一被改写的键是'],

  ['CH2 🔴 深色主题不告诉 ECharts（底色透明了，文字还是黑的 ⇒ 深色底上黑字）',
   'src/lib/chart.js',
   [["api.init(canvas, isDark() ? 'dark' : null", 'api.init(canvas, null']],
   '深色主题下要用'],

  ['CH3 🔴 删掉 `.ech-canvas` 的高度（ECharts 量到 0 ⇒ 一片空白，且不报错）',
   '../src/octoever/static/css/agent.css',
   [['.answer .md .ech-canvas{height:320px;width:100%}', '.answer .md .ech-canvas{width:100%}']],
   '必须写死高度'],

  ['CH4 🔴 画不出来的围栏补一张空图（`continue` 删掉 —— 比没有图更误导人）',
   'src/lib/chart.js',
   [['    if (!option) continue          // 服务端说这张画不出来 ⇒ 保留围栏源码（诚实降级）\n', '']],
   '要 `continue`'],

  ['CH5 🔴 `SCRIPT_SRC` 改成不存在的路径（静默 404，每张图只剩一句"组件加载失败"）',
   'src/lib/chart.js',
   [["const SCRIPT_SRC = '/static/js/lib/echarts/echarts.min.js'",
     "const SCRIPT_SRC = '/static/js/lib/echarts/echarts.js'"]],
   'SCRIPT_SRC'],

  ['CH6 🔴🔴 `done` 分支不接 `charts`（实时有图变没图，而刷新后又有 —— 同一屏两种口径）',
   'src/views/ChatView.vue',
   [['    m.charts = Array.isArray(evt.charts) ? evt.charts : []\n', '']],
   '`done` 分支要设置'],

  ['CH7 🔴 `restore()` 不接 `charts`（刷新之后图退回围栏源码）',
   'src/views/ChatView.vue',
   [['      charts: Array.isArray(t.charts) ? t.charts : [],\n', '']],
   '`restore()` 也要带上'],

  ['CH8 🔴🔴 把 `v-chart` 摘掉（看着"整齐"，实际整条内联渲染不存在）',
   'src/views/ChatView.vue',
   [['                   v-mermaid v-chart="m.charts"></div>',
     '                   v-mermaid></div>']],
   '`v-chart` 恰好'],

  /* 🔴 CH9 是**真缺陷那一版**（2026-10-23 实测 marked 输出后改回来的）：
     围栏源码在两边形状不同（服务端 strip 过、DOM 里末尾多一个换行），
     不归一就永远命中不了 —— 而屏上只是"图没出来"，两端一行错都没有。 */
  ['CH9 🔴🔴 查表不归一（服务端 `strip("\\n")` vs marked 的 `<code>` 末尾换行 ⇒ 永远不命中）',
   'src/lib/chart.js',
   [['const option = bySrc.get(src)', 'const option = bySrc.get(code.textContent)']],
   '两侧都要归一'],

  ['CH10 🔴🔴 `chartOption()` 不再摘 `_octo*`（把渲染说明原样塞给 ECharts；'
   + '下一版有人"顺手"在这里补轴/改序列，对话图与导出图就分家了）',
   'src/lib/chart.js',
   [["    if (!k.startsWith('_octo')) out[k] = option[k]", '    out[k] = option[k]']],
   '只允许摘掉'],
]
