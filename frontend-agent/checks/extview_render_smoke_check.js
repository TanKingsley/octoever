#!/usr/bin/env node
/* 🆕 2026-10-21（P1-6）· **真跑一次**「外部工具」屏（`ExtView.vue`）的 `setup()` + 模板渲染。
 *
 * ## 为什么补这一条
 *
 * 这一屏是**能力包 / 外部工具**的唯一入口，改它的人最多（PRD 改造批几十次），而它此前
 * 只有**静态**结构断言（`step5_struct_check.js` 等）：断的是"源码里有没有这一段"。
 * 本仓栽过两次同类事故（`ToolsView` 的 TDZ、`AgentConfigPanel` 的蛇形/驼峰）——
 * 白屏那一刻 build 绿、结构断言全绿、变异全红，因为它们**没有一条在执行这段代码**。
 *
 * ## 它做什么（三步，全在 `os.tmpdir()` 里，⛔ 不落进仓库）
 *
 * 1. `vite build --ssr src/views/ExtView.vue` ⇒ 把 SFC + store + icons 打成一个
 *    Node 能 `import()` 的 ESM（只有 `vue` / `vue/server-renderer` / `pinia` 是外部依赖）；
 * 2. `createSSRApp` + `renderToString` —— 这一步**执行 setup() 与渲染函数**；
 * 3. 断言"构建成功 / 拿到组件 / 渲染不抛 / 渲染出来真有这一屏的内容"（4 条）。
 *
 * ⚠️ `onMounted` 在 SSR 下不跑 ⇒ 渲出来的是 `state === 'loading'` 那一屏（**空态**）。
 * 这够抓白屏了；**观感/取值/选择器/线宽照旧靠那几份结构断言**，本文件不替代它们。
 *
 * 🔴 ④ 里那句「正在读取…」是**有意的**：`state` 的初值写成 `'ok'` 或 `'error'`，
 * 都会让"还没读到"被渲染成一张**看起来已停用、零服务**的表单（模板里那条三态注释
 * 讲的就是这件事）⇒ 这里钉住 loading 那一支真的在。
 *
 * ⚠️ `checks/` 必须保持"**只读仓库文件**"（`ci.yml` 那条 dist 一致性闸门依赖它）⇒
 * 临时产物一律写 `os.tmpdir()`，收尾 `rmSync`。⛔ 别把 `--outDir` 指进 `frontend-agent/`。
 *
 * ⚠️ 与其余检查同一套收尾纪律：**不 `process.exit(1)`**（管道下会丢尾部输出）、
 * 意料之外的形状**报红不抛异常**（一抛就没有 ✗ 行，变异装置判它"没红"）。
 */

const fs = require('fs')
const os = require('os')
const path = require('path')
const { spawnSync } = require('child_process')
const { pathToFileURL } = require('url')

const ROOT = path.join(__dirname, '..')          // frontend-agent/
const ENTRY = 'src/views/ExtView.vue'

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
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-ev-smoke-'))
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
  /* 🔴 SSR 产物里 `vue` / `vue/server-renderer` / `pinia` 是**外部依赖** ⇒ 临时目录下
     必须能解析到它们：把本仓的 `node_modules` 软链过去。
     ⚠️ **必须在 build 之后**：`--emptyOutDir` 会把 `tmp/` 清空，先建的软链会被它删掉。 */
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
  /* ⚠️🔴 标题必须是**逐字**「外部工具」：子串判断在「外部工具（改）」里**照样活着**
     ⇒ 那条断言对文案改动**永远不会红**（`toolsview_render_smoke_check.js` 的 M2 踩过）。 */
  const h2 = /<h2[^>]*>([^<]*)</.exec(html)
  const need = ['ext-view', 'ext-spin']
  assert(html.length >= 200 && need.every(s => html.includes(s))
    && !!h2 && h2[1].trim() === '外部工具' && html.includes('正在读取…'),
    '③ 🔴 渲染出来的 HTML 里真有这一屏的内容（`ext-view` / `ext-spin` + 标题**逐字**'
    + '「外部工具」+ 空态那句「正在读取…」）—— 少了这条，"渲染成功"可能就是**一个空字符串**'
    + `（阳性对照）（实得 ${html.length} 字符，缺 ${JSON.stringify(need.filter(s => !html.includes(s)))}，`
    + `h2 = ${JSON.stringify(h2 ? h2[1].trim() : null)}）`)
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

/* ── 变异（`node checks/mutate.js checks/extview_render_smoke_check.js`）────────
 * 三条变异对上面三条"真跑"断言，一条一坑。⚠️ 它们都**不是"改坏功能"**，是**改出白屏/空屏**：
 * M1 标题文案改掉（证明 ③ 不是数空气）；M2 模板写坏（构建就该拦住）；
 * M3 本检查自己取错导出（⛔ 不能静默当成"组件拿到了"）。
 */
const MUTATIONS = [
  ['M1 标题文案改掉（证明 ③ 不是"数空气"：内容断言真的在看 HTML）',
   'src/views/ExtView.vue',
   [['<h2>\n      外部工具', '<h2>\n      外部工具（改）']],
   '渲染出来的 HTML 里真有这一屏的内容'],

  ['M2 模板写坏（未闭合的属性引号 ⇒ 构建就该拦住，⛔ 不是等用户打开页面白屏）',
   'src/views/ExtView.vue',
   [['<div ref="root" class="ext-view">', '<div ref="root" class="ext-view>']],
   '能把这一屏打成一个 Node 可 import 的 ESM'],

  ['M3 本检查自己取错导出（`mod.default` 取成不存在的键 ⇒ ⛔ 不能静默当成"组件拿到了"）',
   'checks/extview_render_smoke_check.js',
   // ⚠️ 锚点必须**跨到下一行**（单行锚点在这条变异自己的文本里也出现一次 ⇒ 命中 2 处）
   [['const Comp = mod.default\n  assert(typeof Comp', 'const Comp = mod.defaultX\n  assert(typeof Comp']],
   'SSR 产物导出的是一个组件'],
]
