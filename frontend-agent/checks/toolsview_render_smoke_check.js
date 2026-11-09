#!/usr/bin/env node
/* 🆕 2026-09-30：**真跑一次**「可用能力」屏的 `setup()` + 模板渲染 ——
 * 本仓第一条"这段代码跑得起来吗"的检查（其余九份全是**静态**结构核对）。
 *
 * ## 为什么需要它
 *
 * 用户报障（原话）：「有问题，页面打开是空白的了
 *                     ReferenceError: Cannot access 'Z' before initialization at setup」
 * 真身：`watch(totalPages, …)` 被写在 `const totalPages = …` **之前** ——
 * `watch()` 的第一个实参**注册那一刻就求值** ⇒ setup 一进去就撞 TDZ ⇒ **整屏白屏**。
 *
 * 🔴🔴 那一刻**所有既有装置都是绿的**：`npm run build` 绿、`run_all` 的结构断言全绿（当时 194 条）、
 * 88 条变异全红（"该红的都红了"）。因为它们**没有一条在执行这段代码** ——
 * 断的是「源码里有没有这一段」，而白屏时那一段**全都在**，只是**顺序**不对。
 * ⇒ 静态检查在这一类上**结构性失明**，补不了，只能真跑。
 *
 * ## 它做什么（三步，全在 `os.tmpdir()` 里，⛔ 不落进仓库）
 *
 * 1. `vite build --ssr src/views/ToolsView.vue` ⇒ 把 SFC + store + icons 打成一个
 *    Node 能 `import()` 的 ESM（只有 `vue` / `vue/server-renderer` / `pinia` 是外部依赖）；
 * 2. `createSSRApp` + `renderToString` —— 这一步会**执行 setup() 与渲染函数**；
 * 3. 断言"构建成功 / 拿到组件 / 渲染不抛 / 渲染出来真有那屏的内容"（4 条）。
 *
 * ⚠️ 它**不替代**结构断言：观感、取值、选择器、线宽那些照旧靠那九份；这条只补
 * **"能不能起来"**这一层。也⛔ 不测交互（`onMounted` 在 SSR 下不跑 ⇒ 清单是空的，
 * 渲染出来的是**空态**那一屏 —— 那也够抓白屏了）。
 *
 * ⚠️ `checks/` 必须保持"**只读仓库文件**"（`ci.yml` 那条 dist 一致性闸门依赖它）⇒
 * 临时产物一律写 `os.tmpdir()`，收尾 `rmSync`。⛔ 别把 `--outDir` 指进 `frontend-agent/`。
 *
 * ⚠️ 本文件与其余检查同一套收尾纪律：**不 `process.exit(1)`**（管道下会丢尾部输出）、
 * 意料之外的形状**报红不抛异常**（一抛就没有 ✗ 行，变异装置判它"没红"）。
 */

const fs = require('fs')
const os = require('os')
const path = require('path')
const { spawnSync } = require('child_process')
const { pathToFileURL } = require('url')

const ROOT = path.join(__dirname, '..')          // frontend-agent/
const ENTRY = 'src/views/ToolsView.vue'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是临时目录/构建产物没取到就往下用）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

/* ── ① 构建（用本仓自己的 vite，⛔ 不走 npx：CI 里 `npm ci` 已装）──────────────── */
const VITE = path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-tv-smoke-'))
// ⚠️ 用本仓的 vite（⛔ 不是 npx：CI 里那样会去网上抓包）；缺它时下面那条断言直接红
const build = fs.existsSync(VITE)
  ? spawnSync(process.execPath, [VITE, 'build', '--ssr', ENTRY,
    '--outDir', tmp, '--emptyOutDir', '--logLevel', 'error'], { cwd: ROOT, encoding: 'utf8' })
  : null
const outDir = path.join(tmp, 'js')
const bundles = fs.existsSync(outDir)
  ? fs.readdirSync(outDir).filter(f => f.endsWith('.js')) : []
assert(!!build && build.status === 0 && bundles.length === 1,
  '① `vite build --ssr` 能把这一屏打成一个 Node 可 import 的 ESM —— '
  + '语法错 / 模板编译错 / 引错模块在这里就红（⛔ 不是等用户打开页面才发现）'
  + `（实得退出码 ${build ? build.status : '没跑'}，产物 ${JSON.stringify(bundles)}`
  + `${build && build.status !== 0 ? '，stderr：' + String(build.stderr || '').split('\n').slice(0, 3).join(' / ') : ''}）`)

/* ── ② 真跑 setup + 渲染 ───────────────────────────────────────────────────── */
async function main() {
  if (!build || build.status !== 0 || bundles.length !== 1) {
    // ⛔ 不抛：报一条难看的红，让"构建失败"这件事在 ✗ 行里看得见（否则整份输出只有一条 ✗）
    assert(false, '② 🔴 这一屏的 `setup()` 与模板渲染**跑得起来**（TDZ / 未定义就白屏）'
      + ' —— 上一条没构建成功，这条**没法判**（记红，⛔ 不记"跳过"）')
    assert(false, '③ 🔴 渲染出来的 HTML 里有这一屏的内容 —— 同上，没法判（记红）')
    return
  }
  fs.writeFileSync(path.join(outDir, 'package.json'), '{"type":"module"}')
  /* 🔴 SSR 产物里 `vue` / `vue/server-renderer` / `pinia` 是**外部依赖**（vite 不打包
     `node_modules`）⇒ 临时目录下必须能解析到它们：把本仓的 `node_modules` 软链过去。
     ⚠️ **必须在 build 之后**：`--emptyOutDir` 会把 `tmp/` 清空，先建的软链会被它删掉
     （本检查第一版就是这么"建了却找不到 vue"的）。⛔ 也不是 `--noExternal` 把 vue 打进来
     —— 那等于每次构建都重打包 3MB 的 vue。⛔ 更不是往仓库里写。 */
  try { fs.symlinkSync(path.join(ROOT, 'node_modules'), path.join(tmp, 'node_modules'), 'dir') }
  catch (e) { /* 建不出来时下面 import 会以"检查自己抛了"的形式报红，⛔ 不吞成绿 */ }

  const mod = await import(pathToFileURL(path.join(outDir, bundles[0])).href)
  const Comp = mod.default
  assert(typeof Comp === 'object' || typeof Comp === 'function',
    '② 前置：SSR 产物导出的是一个组件（拿不到它说明 vite 那条链或本检查的取法变了）')

  const { createSSRApp } = await import('vue')
  const { renderToString } = await import('vue/server-renderer')
  const { createPinia } = await import('pinia')
  let html = ''
  let err = null
  try {
    const app = createSSRApp(Comp)
    app.use(createPinia())
    html = await renderToString(app)
  } catch (e) { err = e }
  assert(err === null,
    '② 🔴 这一屏的 `setup()` 与模板渲染**跑得起来** —— 跑不起来就是**整屏白页**，'
    + '而 build / 结构断言 / 变异**全都不会红**（它们不执行这段代码）'
    + `（实得：${err ? err.constructor.name + ': ' + err.message : '没抛'}）`)

  // ③ 阳性对照：⛔ 别把"渲染出空串/占位"当成"渲染成功"
  /* ⚠️🔴 标题必须是**逐字**「可用能力」，⛔ 不是"HTML 里有这四个字"：后者的子串在
     "可用能力（改）"里**照样活着** ⇒ 那条断言对文案改动**永远不会红**
     （本检查第一版就是这样，M2 变异当场报了"没红"）。 */
  const h2 = /<h2[^>]*>([^<]*)</.exec(html)
  const need = ['tools-view', 'tools-main']
  assert(html.length >= 200 && need.every(s => html.includes(s)) && !!h2 && h2[1] === '可用能力',
    '③ 🔴 渲染出来的 HTML 里真有这一屏的内容（`tools-view` / `tools-main` + 标题**逐字**'
    + '「可用能力」）—— 少了这条，"渲染成功"可能就是**一个空字符串**（阳性对照）'
    + `（实得 ${html.length} 字符，缺 ${JSON.stringify(need.filter(s => !html.includes(s)))}，`
    + `h2 = ${JSON.stringify(h2 ? h2[1] : null)}）`)
}

main()
  .catch(e => {
    assert(false, '② 🔴 这条检查自己抛了（⛔ 不能记成"没问题"）：'
      + String(e && e.message ? e.message : e).split('\n')[0])
  })
  .finally(() => {
    try { fs.rmSync(tmp, { recursive: true, force: true }) } catch (e) { /* 临时目录清不掉不算红 */ }
    console.log(ok.map(m => '  ✓ ' + m).join('\n'))
    if (fail.length) {
      console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
      process.exitCode = 1
    } else {
      console.log(`\n全部 ${ok.length} 条通过`)
    }
  })

/* ── 变异（`node checks/mutate.js checks/toolsview_render_smoke_check.js`）────────
 * 四条变异对上面四条断言，一条一坑。⚠️ 它们都**不是"改坏功能"**，是**改出白屏/空屏**：
 * M1 复刻用户报障那一版（TDZ）；M2 把模板文案改掉（证明 ③ 不是在数空气）；
 * M3 把模板写坏（构建就该拦住它）。
 */
const MUTATIONS = [
  ['M1 TDZ：`watch(totalPages, …)` 挪到 `const totalPages` **之前**（注册那一刻就求值 ⇒ 用户报障的整屏白页）',
   'src/views/ToolsView.vue',
   [['const ROW_H_FALLBACK = 40', 'watch(totalPages, () => {})\nconst ROW_H_FALLBACK = 40']],
   '整屏白页'],

  ['M2 标题文案改掉（证明 ③ 不是"数空气"：内容断言真的在看 HTML）',
   'src/views/ToolsView.vue',
   [['>可用能力<', '>可用能力（改）<']],
   '真有这一屏的内容'],

  ['M3 模板写坏（未闭合的属性引号 ⇒ 构建就该拦住，⛔ 不是等用户打开页面白屏）',
   'src/views/ToolsView.vue',
   [['<div class="tools-view">', '<div class="tools-view>']],
   '能把这一屏打成一个 Node 可 import 的 ESM'],

  ['M4 本检查自己取错导出（`mod.default` 取成不存在的键 ⇒ ⛔ 不能静默当成"组件拿到了"）',
   'checks/toolsview_render_smoke_check.js',
   // ⚠️ 锚点必须**跨到下一行**（单行锚点在这条变异自己的文本里也出现一次 ⇒ 命中 2 处）
   [['const Comp = mod.default\n  assert(typeof Comp', 'const Comp = mod.defaultX\n  assert(typeof Comp']],
   'SSR 产物导出的是一个组件'],
]
