#!/usr/bin/env node
/* 🆕 2026-10-21（P1-6）· **真跑一次**「能力包」表单（`ExtSkillForm.vue`）的 `setup()` + 模板渲染。
 *
 * ## 为什么补这一条
 *
 * 2026-09-30 用户报障原文：「新建能力包时还是没有默认填充对应能力包 id……这样导致我
 * **完全用不了**」。真身是 `isNew` 的判据写错（`!props.skill` / "父组件传没传对象"）——
 * 而 `ExtView.newSkill()` 在**新建**时传的正好是一份**空草稿**（`{id: '', tools, …}`）：
 * 判成"编辑档" ⇒ 标题写「编辑能力包」、ID 框 `:disabled="!isNew"` **被禁用且是空的**
 * ⇒ ID 填不进去、「确定」永远点不动。
 *
 * 🔴 那一刻 build 绿、结构断言全绿 —— 它们断的是"源码里有没有这一段"，而那一段**全都在**，
 * 只是**判据的语义**接错了。⇒ 只能真跑：这一条**按"新建空草稿"的形状传 props**
 * （`{ id: '', tools: [...] }`），再断言标题**逐字**是「新建能力包」。
 *
 * ## 它做什么（三步，全在 `os.tmpdir()` 里，⛔ 不落进仓库）
 *
 * 1. `vite build --ssr src/components/ExtSkillForm.vue` ⇒ 一个 Node 能 `import()` 的 ESM；
 * 2. `createSSRApp(Comp, PROPS)` + `renderToString` —— 执行 setup() 与渲染函数；
 * 3. 断言"构建成功 / 拿到组件 / 渲染不抛 / 渲染出来真有这一屏的内容"（4 条）。
 *
 * ⚠️ 它**不替代**结构断言（观感/取值/选择器照旧靠 `step5` 那几份）；也⛔ 不测交互。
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
const ENTRY = 'src/components/ExtSkillForm.vue'

/* 🔴 这份 props 的形状是**判据的一部分**，⛔ 别"精简"掉 `skill.id: ''` 那一格：
   「新建档 = 父组件传了一份**空草稿**」正是 2026-09-30 那次事故的形状 ——
   传 `null` 的写法对**两种**判据（`!props.skill` 与 `!props.skill.id`）都是绿的，
   等于把事故现场摆成不会出事的场景（同 `agentconfig_render_smoke` 那条的教训）。 */
const PROPS = {
  serverId: 'demo_server',
  skill: { id: '', tools: ['echo'], rules: {}, post: {} },
  remoteTools: ['echo', 'ping'],
  paramHints: { echo: [{ name: 'text', required: true }] },
  serverUrl: 'https://example.com/mcp',
}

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
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-evs-form-'))
const build = fs.existsSync(VITE)
  ? spawnSync(process.execPath, [VITE, 'build', '--ssr', ENTRY,
    '--outDir', tmp, '--emptyOutDir', '--logLevel', 'error'], { cwd: ROOT, encoding: 'utf8' })
  : null
const outDir = path.join(tmp, 'js')
const bundles = fs.existsSync(outDir)
  ? fs.readdirSync(outDir).filter(f => f.endsWith('.js')) : []
assert(!!build && build.status === 0 && bundles.length === 1,
  '① `vite build --ssr` 能把这个表单打成一个 Node 可 import 的 ESM —— '
  + '语法错 / 模板编译错 / 引错模块在这里就红（⛔ 不是等用户点开弹窗才发现）'
  + `（实得退出码 ${build ? build.status : '没跑'}，产物 ${JSON.stringify(bundles)}`
  + `${build && build.status !== 0 ? '，stderr：' + String(build.stderr || '').split('\n').slice(0, 3).join(' / ') : ''}）`)

/* ── ② 真跑 setup + 渲染 ───────────────────────────────────────────────────── */
async function main() {
  if (!build || build.status !== 0 || bundles.length !== 1) {
    assert(false, '② 🔴 这个表单的 `setup()` 与模板渲染**跑得起来**（TDZ / 未定义就白屏）'
      + ' —— 上一条没构建成功，这条**没法判**（记红，⛔ 不记"跳过"）')
    assert(false, '③ 🔴 渲染出来的 HTML 里有这个表单的内容 —— 同上，没法判（记红）')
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
    const app = createSSRApp(Comp, PROPS)
    app.use(createPinia())
    html = await renderToString(app)
  } catch (e) { err = e }
  assert(err === null,
    '② 🔴 这个表单的 `setup()` 与模板渲染**跑得起来** —— 跑不起来就是**整屏白页**，'
    + '而 build / 结构断言 / 变异**全都不会红**（它们不执行这段代码）'
    + `（实得：${err ? err.constructor.name + ': ' + err.message : '没抛'}）`)

  // ③ 阳性对照：⛔ 别把"渲染出空串/占位"当成"渲染成功"
  /* 🔴 标题必须**逐字**是「新建能力包」，而且这份 props **带着一份空 id 的草稿**：
     判据一旦退回"父组件传没传对象"，标题当场变「编辑能力包」⇒ 红（2026-09-30 那次事故
     就是这样进的线上）。⛔ 别改成"HTML 里有『能力包』三个字"—— 两种标题都含它。 */
  const need = ['ext-sk-mask', 'ext-sk-modal']
  assert(html.length >= 500 && need.every(s => html.includes(s))
    && html.includes('<span>新建能力包</span>') && html.includes('demo_server'),
    '③ 🔴 渲染出来的 HTML 里真有这个表单的内容（`ext-sk-mask` / `ext-sk-modal` + 标题**逐字**'
    + '「新建能力包」+ 服务名）—— 标题那条同时钉住"空 id 的草稿仍判新建"'
    + `（阳性对照）（实得 ${html.length} 字符，缺 ${JSON.stringify(need.filter(s => !html.includes(s)))}）`)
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

/* ── 变异（`node checks/mutate.js checks/extskillform_render_smoke_check.js`）────
 * 三条变异对上面三条"真跑"断言，一条一坑。⚠️ 它们都**不是"改坏功能"**，是**改出白屏/错档**：
 * M1 **复刻 2026-09-30 那次事故的判据**（`isNew` 退回"父组件传没传对象"）；
 * M2 模板写坏（构建就该拦住）；M3 本检查自己取错导出。
 */
const MUTATIONS = [
  ['M1 「新建」判据退回 `!props.skill`（复刻 2026-09-30「新建能力包完全用不了」：空草稿被当成编辑档）',
   'src/components/ExtSkillForm.vue',
   [['const isNew = computed(() => !props.skill || !props.skill.id)',
     'const isNew = computed(() => !props.skill)']],
   '渲染出来的 HTML 里真有这个表单的内容'],

  ['M2 模板写坏（未闭合的属性引号 ⇒ 构建就该拦住，⛔ 不是等用户点开弹窗白屏）',
   'src/components/ExtSkillForm.vue',
   [['<div class="ext-sk-mask">', '<div class="ext-sk-mask>']],
   '能把这个表单打成一个 Node 可 import 的 ESM'],

  ['M3 本检查自己取错导出（`mod.default` 取成不存在的键 ⇒ ⛔ 不能静默当成"组件拿到了"）',
   'checks/extskillform_render_smoke_check.js',
   // ⚠️ 锚点必须**跨到下一行**（单行锚点在这条变异自己的文本里也出现一次 ⇒ 命中 2 处）
   [['const Comp = mod.default\n  assert(typeof Comp', 'const Comp = mod.defaultX\n  assert(typeof Comp']],
   'SSR 产物导出的是一个组件'],
]
