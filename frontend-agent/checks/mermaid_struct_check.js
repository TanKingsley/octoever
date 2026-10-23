/* 对话屏 / 文件预览里的 **Mermaid 内联渲染**（`src/lib/mermaid.js`，2026-10-23）。
 *
 * ## 为什么需要这一份
 *
 * 这个功能**没有一处失败会报错**。它不是"点了没反应"那种能被用户当场发现的东西 ——
 * 四条红线里任何一条被删掉之后，build 全绿、另外 23 份检查全绿、屏幕上看不出任何区别：
 *
 *   1. 🔴 **根级 `htmlLabels: false` 被删** ⇒ 图还能画，但 SVG 里重新长出
 *      `<foreignObject>` ⇒ 塞进 `<img>` 画到 canvas 时**画布被污染** ⇒ `toBlob()` 抛
 *      `SecurityError` ⇒ **PNG 按钮点了什么都不发生**。
 *      📌 实测（headless chromium，2026-10-23，mermaid 11.4.1）：只写
 *      `flowchart:{htmlLabels:false}` 时仍残留 **4 个** foreignObject，根级才是有效的那个。
 *   2. 🔴 **`securityLevel: 'strict'` 被放松** ⇒ Mermaid 的 `loose` 模式会渲染 HTML 标签。
 *      源码是**模型写的**，等于把脚本注入的入口开在"看一条回复"上。
 *   3. 🔴 **`v-mermaid` 被挪到父级**（看着更"整齐"）⇒ 指令扫的是自己这个元素的子节点，
 *      而 `v-html` 换的正是**那个元素**的子节点 ⇒ 永远扫不到，图**静默**退回代码块。
 *   4. 🔴 **`cacheKey` 只剩源码**（看着更"省事"）⇒ 换主题后缓存命中旧颜色的图，
 *      深色底上贴一张白底的图。
 *
 * 还有一条是**性能/观感**的：`refresh()` 里那次 `scan(el)` 必须是**同步**的。
 * 流式期间每个 token 都会重设 `innerHTML`，把 `<svg>` 抹成代码块；等 300ms 再补回去的话，
 * 用户会看到图在"图 ↔ 代码块"之间来回跳 —— 而功能**完全正常**，没有任何一处会报错。
 *
 * ⚠️ **断言前必须剥注释**：`lib/mermaid.js` 的注释里逐字写着 `htmlLabels: false`、
 * `securityLevel: 'strict'`、`foreignObject`（注释与代码互为解释）⇒ 不剥就是满分自欺。
 * 本文件对 `.js` / CSS 用"抹掉 `/* *\/`"；模板侧走 SFC AST，天然没有注释。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

const ELEM = 1
const VOID = 0          // SFC 模板 AST 的根是**容器**（`type:0`），⛔ 不是那个根元素

/** 相对 `frontend-agent/`（MUTATIONS 的 `target` 也走这个基准）。 */
const LIB = 'src/lib/mermaid.js'
const CHAT = 'src/views/ChatView.vue'
const FILES = 'src/views/FilesView.vue'
/** ⚠️ 相对**仓根**。 */
const CSS = 'src/octoever/static/css/agent.css'
const VENDORED = 'src/octoever/static/js/lib/mermaid/mermaid.min.js'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const read = p => fs.readFileSync(p, 'utf8')
/** 抹掉注释：块注释 + **整行的** `//` 注释。
    🔴 `//` 那半边是必需的：`initialize` 上方那段逐字解释写着
    ``flowchart:{htmlLabels:false}`` 与 ``htmlLabels:false`` —— 不剥它，
    「根级那条排在 `flowchart:` 之前」就会命中**注释里**的那个 `flowchart:`，判据恒假。
    ⚠️ 只剥**整行**的 `//`（行首到行尾），⛔ 别剥行内的：路径里的 `/static/js/…`
    与 `image/svg+xml` 这类不含 `//`，但将来加一条 `https://` 就会被误伤。 */
const strip = s => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^[ \t]*\/\/.*$/gm, '')

const lib = strip(read(path.join(ROOT, LIB)))
const chatSrc = read(path.join(ROOT, CHAT))
const filesSrc = read(path.join(ROOT, FILES))
const css = strip(read(path.join(REPO, CSS)))

/* ── 1~3：Mermaid 的初始化配置（红线 1、2）──────────────────────────────── */

assert(/securityLevel:\s*'strict'/.test(lib),
  '🔴 `securityLevel` 必须是 `strict`（源码是模型写的，`loose` 会渲染 HTML 标签）')

/* 🔴 根级那条**必须**在 `initialize({` 的对象里、且在 `flowchart:` 之前 ——
   写成 `flowchart:{htmlLabels:false}` 时图照样画得出来，只有 PNG 会静默失效。 */
const initAt = lib.indexOf('m.initialize({')
const initEnd = initAt < 0 ? -1 : lib.indexOf('})', initAt)
const initBody = initAt < 0 ? '' : lib.slice(initAt, initEnd)
const rootHl = initBody.indexOf('htmlLabels: false,')
assert(rootHl > 0 && initBody.indexOf('flowchart: {') > rootHl,
  '🔴 根级 `htmlLabels: false` 必须在 `initialize` 里、且排在 `flowchart:` 之前'
  + '（只写 `flowchart.htmlLabels` 会残留 foreignObject ⇒ PNG 按钮静默失效）')

assert(/flowchart:\s*\{\s*htmlLabels:\s*false\s*\}/.test(initBody)
  && /class:\s*\{\s*htmlLabels:\s*false\s*\}/.test(initBody),
  '🔴 `flowchart` / `class` 的局部 `htmlLabels` 兜底也要在（少一处就有一类图会带 foreignObject）')

/* ── 4~5：脚本来源与 vendored 文件 ─────────────────────────────────────── */

assert(/const SCRIPT_SRC = '\/static\/js\/lib\/mermaid\/mermaid\.min\.js'/.test(lib),
  '🔴 `SCRIPT_SRC` 指向 vendored 的那一份（`/static/js/lib/mermaid/mermaid.min.js`）'
  + ' —— 路径写错就是静默 404，全部退回代码块')

assert(fs.existsSync(path.join(REPO, VENDORED)),
  '🔴 vendored `mermaid.min.js` 必须在位（与服务端导出共用同一份；⛔ 别再 npm 装一份）')

/* ── 6~7：缓存与同步重放（红线 4 + 闪烁）────────────────────────────────── */

const cacheKeyAt = lib.indexOf('function cacheKey(')
const cacheKeyBody = cacheKeyAt < 0 ? '' : lib.slice(cacheKeyAt, lib.indexOf('}', cacheKeyAt))
assert(cacheKeyBody.includes('currentTheme()'),
  '🔴 `cacheKey` 带主题（只按源码缓存的话，换主题后会命中旧颜色的图）')

assert(/function refresh\(el\) \{\s*\n\s*const pending = scan\(el\)/.test(lib),
  '🔴 缓存重放必须同步（`refresh` 里直接 `scan(el)`，⛔ 别等到防抖里）'
  + ' —— 流式期间每个 token 都会重设 `innerHTML`，慢一拍就是图在"图 ↔ 代码块"之间闪')

/* ── 8~9：下载路径 ──────────────────────────────────────────────────────── */

const pngAt = lib.indexOf('function downloadPng(')
const pngBody = pngAt < 0 ? '' : lib.slice(pngAt, lib.indexOf('\nfunction ', pngAt))
assert(pngBody.includes('catch') && (pngBody.match(/downloadSvg\(svg\)/g) || []).length >= 2,
  '🔴 PNG 失败要退成下载 SVG（画布被污染时 `toBlob` 抛错 —— ⛔ 不能留一颗点了没反应的按钮）')

assert(lib.includes('\'</div><div class="mmd-canvas"></div>\''),
  '🔴 下载按钮是 `.mmd-canvas` 的**兄弟**（放进去会跟着横向滚动条跑走）')

/* ── 10~13：模板接线（红线 3）──────────────────────────────────────────── */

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
assert(chatAst && dirCount(chatAst, 'mermaid') === 1,
  '🔴 ChatView 的 `v-mermaid` 恰好 **1 处**（0 处 = 图不画；2 处 = 两层都扫，其中一层恒空）')

const chatHtml = (() => {
  let hit = null
  walk(chatAst, n => {
    if (hit || n.type !== ELEM) return
    const p = (n.props || []).find(x => x.type === 7 && x.name === 'html')
    if (p && p.exp && String(p.exp.content).includes('render(m.answer)')) hit = n
  })
  return hit
})()
assert(chatHtml && isDir(chatHtml, 'mermaid'),
  '🔴 ChatView 的 `v-mermaid` 必须挂在 `v-html` **同一层**'
  + '（挂到父级就扫不到 `v-html` 刚换进来的代码块 ⇒ 图静默退回代码块）')

const filesAst = tmplAst(FILES)
assert(filesAst && dirCount(filesAst, 'mermaid') === 1,
  '🔴 FilesView 的 `v-mermaid` 恰好 **1 处**（「文件」屏预览与对话屏是同一份实现）')

assert(filesAst && (() => {
  let hit = null
  walk(filesAst, n => {
    if (hit || n.type !== ELEM) return
    const p = (n.props || []).find(x => x.type === 7 && x.name === 'html')
    if (p && p.exp && String(p.exp.content).includes('renderMarkdown')) hit = n
  })
  return hit && isDir(hit, 'mermaid')
})(), '🔴 FilesView 的 `v-mermaid` 同样挂在 `v-html` 同一层')

const imports = f => /import\s*\{\s*vMermaid\s*\}\s*from\s*'\.\.\/lib\/mermaid\.js'/.test(read(path.join(ROOT, f)))
assert(imports(CHAT) && imports(FILES),
  '🔴 两个视图都 `import { vMermaid } from \'../lib/mermaid.js\'`'
  + '（漏 import 时 Vue 只把它当普通属性，图不画、**没有任何报错**）')

/* ── 14：样式两屏共用一份 ───────────────────────────────────────────────── */

assert(css.includes(':is(.answer .md,.pv-body) .mmd{'),
  '🔴 `agent.css` 两屏共用一份 mmd 规则（`:is(.answer .md,.pv-body)`）'
  + ' —— 拆成两份会改一处漏一处，而漏的那边只是退回浏览器默认、不报错')

/* ── 15：产物真的重建过 ─────────────────────────────────────────────────── */

const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
let bundle = ''
try {
  const html = read(path.join(DIST, 'index.html'))
  const m = /\/agent-dist\/js\/(index\.[A-Za-z0-9_-]+\.js)/.exec(html)
  bundle = m ? read(path.join(DIST, 'js', m[1])) : ''
} catch (e) { bundle = '' }
assert(bundle.includes('data-mmd-act') && bundle.includes('htmlLabels:!1'),
  '🔴 产物里有 mmd 那一套（`data-mmd-act` + `htmlLabels:!1`）'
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
   共同症状：build 全绿、其余检查全绿、屏上那几张图**看着完全正常**。
   ⚠️ 锚串必须**恰好命中 1 次**（`mutate.js` 的预检会打红），所以带足上下文。
   ⚠️ `red` 是**断言原文的逐字子串**，⛔ 别照自己的话写。 */
const MUTATIONS = [
  ['MM1 🔴🔴 `securityLevel` 放松成 loose（模型写的 HTML 会被当标签渲染 —— 脚本注入入口）',
   'src/lib/mermaid.js',
   [["securityLevel: 'strict',", "securityLevel: 'loose',"]],
   'securityLevel'],

  ['MM2 🔴🔴 删掉根级 `htmlLabels: false`（图照样画得出来，但 PNG 按钮点了什么都不发生）',
   'src/lib/mermaid.js',
   [['    htmlLabels: false,\n', '']],
   '根级 `htmlLabels: false`'],

  ['MM3 🔴 只留 `flowchart` 的局部 htmlLabels（残留 foreignObject ⇒ 画布污染 —— 看着"更整齐"的那一版）',
   'src/lib/mermaid.js',
   [['    htmlLabels: false,\n    flowchart: { htmlLabels: false },',
     '    flowchart: { htmlLabels: false },']],
   '根级 `htmlLabels: false`'],

  ['MM4 🔴 `SCRIPT_SRC` 改成不存在的路径（静默 404，全部退回代码块）',
   'src/lib/mermaid.js',
   [["const SCRIPT_SRC = '/static/js/lib/mermaid/mermaid.min.js'",
     "const SCRIPT_SRC = '/static/js/lib/mermaid/mermaid.js'"]],
   'SCRIPT_SRC'],

  ['MM5 🔴 `cacheKey` 只剩源码（换主题后命中旧颜色的图，深色底上贴白底图）',
   'src/lib/mermaid.js',
   [["  return (currentTheme() === 'dark' ? 'd' : 'l') + '\\u0000' + src",
     '  return src']],
   'cacheKey'],

  ['MM6 🔴 缓存重放改成异步（`scan` 挪进防抖后，流式期间图在"图 ↔ 代码块"之间闪）',
   'src/lib/mermaid.js',
   [['function refresh(el) {\n  const pending = scan(el)',
     'function refresh(el) {\n  const pending = []']],
   '缓存重放必须同步'],

  ['MM7 🔴🔴 PNG 失败不留兜底（画布被污染时 `toBlob` 抛错 ⇒ 按钮点了**什么都不发生**）',
   'src/lib/mermaid.js',
   [["      console.warn('[mermaid] PNG 转换失败（画布被污染），改下 SVG：', e && e.name)\n      downloadSvg(svg)",
     "      console.warn('[mermaid] PNG 转换失败（画布被污染），改下 SVG：', e && e.name)"],
    ["    console.warn('[mermaid] PNG 转换失败（SVG 无法解码），改下 SVG')\n    downloadSvg(svg)",
     "    console.warn('[mermaid] PNG 转换失败（SVG 无法解码），改下 SVG')"]],
   'PNG 失败要退成下载 SVG'],

  ['MM8 🔴 下载按钮塞进 `.mmd-canvas`（跟着横向滚动条跑走 —— 结构上"更像一组")',
   'src/lib/mermaid.js',
   [["'</div><div class=\"mmd-canvas\"></div>'",
     "'<div class=\"mmd-canvas\">'" ]],
   '下载按钮是'],

  ['MM9 🔴🔴 ChatView 把 `v-mermaid` 挪到父级（看着"整齐"，实际扫不到 `v-html` 换进来的节点）',
   'src/views/ChatView.vue',
   // ⚠️ 锚串随 S10b-B2 的模板改动同步过：那一行现在挂着**两个**指令
   // （`v-mermaid` 与 `v-chart`），所以只摘前一个、后一个留着 ——
   // 摘掉的必须**恰好是这次变异要测的那个**，否则红了也说明不了问题。
   [['v-mermaid v-chart="m.charts"></div>', 'v-chart="m.charts"></div>']],
   'ChatView 的 `v-mermaid`'],

  ['MM10 🔴 FilesView 摘掉 `v-mermaid`（「文件」屏预览里的报告图退回代码块）',
   'src/views/FilesView.vue',
   [[' v-html="renderMarkdown(pvText, { breaks: true })" v-mermaid></div>',
     ' v-html="renderMarkdown(pvText, { breaks: true })"></div>']],
   'FilesView 的 `v-mermaid`'],
]
