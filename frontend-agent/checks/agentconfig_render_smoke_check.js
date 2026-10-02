#!/usr/bin/env node
/* 🆕 2026-10-02：**真跑一次**左栏配置面板（`AgentConfigPanel.vue`）的渲染 ——
 * 本仓第二条"这段代码跑得起来吗"的检查（其余十二份全是**静态**结构核对）。
 *
 * ## 为什么需要它（不是"再加一道保险"，是补一个已知的洞）
 *
 * 2026-10-02「方案」批上线**当天**，用户报障「看不到左边的提示词等信息了」——
 * 真身：`stores/app.js::loadAgentConfig` 把后端那份 `d.scenarios` **整块透传**
 * （后端给蛇形 `scenario_ids` / `unknown_ids` / `max_ids`，组件读**驼峰** `scenarioIds`）
 * ⇒ `scenOnCount` 这个 `computed` 里 `.scenarioIds.length` 撞 `undefined` 抛
 * `TypeError: Cannot read properties of undefined (reading 'length')`
 * ⇒ **Vue 判定整个 `AgentConfigPanel` 渲染失败 ⇒ 左栏整块空白**。
 *
 * 🔴🔴 那一刻**所有既有装置都是绿的**：`npm run build` 绿、十二份结构检查全绿（当时 917 条）、
 * 467 条变异该红的全红。因为它们**没有一条在执行渲染** ——
 * 断的是"源码里有没有这一段"，而白屏时那一段**全都在**，只是**内容**对不上。
 * 这与 `toolsview_render_smoke_check.js` 记录的那次（TDZ 白屏）**是同一类**，
 * 只是那次错在**顺序**，这次错在**形状**。
 *
 * ## 它做什么（四步，产物全在 `os.tmpdir()`，⛔ 不落进仓库）
 *
 * 1. `vite build --ssr checks/agentconfig_smoke_entry.mjs` ⇒ 把**组件 + store**打成
 *    一个 Node 能 `import()` 的 ESM（只有 `vue` / `vue/server-renderer` / `pinia` 是外部依赖）；
 * 2. **桩掉 `fetch` 回一份真实形状的 `/agent/config` 载荷**，调**真的** `loadAgentConfig()`
 *    —— 🔴 这一步是本检查与 ToolsView 那条**唯一**的差别，也是它的全部价值所在
 *    （空态渲染是好的，只有灌了载荷才复现得出那次事故）；
 * 3. `createSSRApp` + `renderToString` —— 这一步会**执行 setup() 与渲染函数**；
 * 4. 断言"构建成功 / 载荷被翻译进 store / 渲染不抛 / 渲染出来真有那屏的内容"。
 *
 * ⚠️ 它**不替代**结构断言：观感、取值、选择器、线宽照旧靠那十二份；这条只补
 * **"能不能起来"**这一层。也⛔ 不测交互（`onMounted` 在 SSR 下不跑）。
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
const ENTRY = 'checks/agentconfig_smoke_entry.mjs'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是临时目录/构建产物没取到就往下用）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

/* ── 灌给 store 的载荷：`GET /api/v1/agent/config` 的**真实形状** ──────────────────
 * 🔴 每个键都照后端实际回的样子写（键名、类型、`*_is_default` 的极性），⛔ 别图省事只写
 * 两个键：这份载荷就是本检查的"现场"，写少了等于把事故现场摆成了一个不会出事的场景。
 * 🔴🔴 **`scenarios` 必须是蛇形顶层键**（`scenario_ids` / `unknown_ids` / `max_ids`）——
 * 这正是那次事故的输入端；改成驼峰的话，本检查对"透传 vs 翻译"**再也分辨不出来**
 * （两种写法都能过），就退化成一条永远绿的摆设。
 * `items` 里放两条，覆盖两种引用形态：一条工具齐全、一条有个**没装配**的外部工具。 */
const PAYLOAD = {
  kb_ids: ['kb_demo'],
  kb_max: 5,
  disabled_tools: [],
  disabled_skills: [],
  context_turns: 3,
  context_turns_is_default: true,
  context_turns_min: 0,
  context_turns_max: 30,
  total_timeout_s: 750,
  total_timeout_s_is_default: true,
  total_timeout_s_min: 30,
  total_timeout_s_max: 1200,
  max_iters: 15,
  max_iters_is_default: true,
  max_iters_min: 1,
  max_iters_max: 30,
  scenarios: {
    scenario_ids: ['data_qa'],
    unknown_ids: ['retired_one'],
    max_ids: 3,
    items: [
      { id: 'data_qa', name: '数据问答与解读', description: '取数前先看表结构。', version: '1.0.0',
        enabled: true, usable: true, blocked_by: [], requires_modules: ['nl2sql'], params: '',
        tools: [{ name: 'schema_describe', available: true, blocked_by: null },
                { name: 'sql_query', available: true, blocked_by: null }] },
      { id: 'site_briefing', name: '站点公告简报', description: '按站点汇总最新公告。', version: '1.0.0',
        enabled: false, usable: false, blocked_by: ['tool_gone'], requires_modules: ['crawl'], params: '',
        tools: [{ name: 'sources_list', available: true, blocked_by: null },
                { name: 'mcp__crawl__article_parse', available: false, blocked_by: 'tool_not_mounted' }] },
    ],
  },
}

/* ── ① 构建（用本仓自己的 vite，⛔ 不走 npx：CI 里 `npm ci` 已装）──────────────── */
const VITE = path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-acp-smoke-'))
const build = fs.existsSync(VITE)
  ? spawnSync(process.execPath, [VITE, 'build', '--ssr', ENTRY,
    '--outDir', tmp, '--emptyOutDir', '--logLevel', 'error'], { cwd: ROOT, encoding: 'utf8' })
  : null
const outDir = path.join(tmp, 'js')
const bundles = fs.existsSync(outDir)
  ? fs.readdirSync(outDir).filter(f => f.endsWith('.js')) : []
assert(!!build && build.status === 0 && bundles.length === 1,
  '① `vite build --ssr` 能把左栏面板（组件 + store）打成一个 Node 可 import 的 ESM —— '
  + '语法错 / 模板编译错 / 引错模块在这里就红（⛔ 不是等用户打开页面才发现）'
  + `（实得退出码 ${build ? build.status : '没跑'}，产物 ${JSON.stringify(bundles)}`
  + `${build && build.status !== 0 ? '，stderr：' + String(build.stderr || '').split('\n').slice(0, 3).join(' / ') : ''}）`)

/* ── ②③④ 真跑 loadAgentConfig + setup + 渲染 ───────────────────────────────── */
async function main() {
  if (!build || build.status !== 0 || bundles.length !== 1) {
    // ⛔ 不抛：报难看的红，让"构建失败"在 ✗ 行里看得见（否则整份输出只有一条 ✗）
    assert(false, '② 🔴 载荷经 `loadAgentConfig` 落进 store 后**顶层键是驼峰**'
      + ' —— 上一条没构建成功，这条**没法判**（记红，⛔ 不记"跳过"）')
    assert(false, '③ 🔴 面板的 `setup()` 与模板渲染**跑得起来** —— 同上，没法判（记红）')
    assert(false, '④ 🔴 渲染出来的 HTML 里真有这一屏的内容 —— 同上，没法判（记红）')
    return
  }
  fs.writeFileSync(path.join(outDir, 'package.json'), '{"type":"module"}')
  /* 🔴 SSR 产物里 `vue` / `vue/server-renderer` / `pinia` 是**外部依赖**（vite 不打包
     `node_modules`）⇒ 临时目录下必须能解析到它们：把本仓的 `node_modules` 软链过去。
     ⚠️ **必须在 build 之后**：`--emptyOutDir` 会把 `tmp/` 清空，先建的软链会被它删掉
     （`toolsview_render_smoke_check.js` 第一版就是这么"建了却找不到 vue"的）。 */
  try { fs.symlinkSync(path.join(ROOT, 'node_modules'), path.join(tmp, 'node_modules'), 'dir') }
  catch (e) { /* 建不出来时下面 import 会以"检查自己抛了"的形式报红，⛔ 不吞成绿 */ }

  const mod = await import(pathToFileURL(path.join(outDir, bundles[0])).href)
  const Comp = mod.Comp
  assert(typeof Comp === 'object' || typeof Comp === 'function',
    '② 前置：SSR 产物导出的是一个组件（拿不到它说明 vite 那条链或本检查的取法变了）')

  const { createSSRApp } = await import('vue')
  const { renderToString } = await import('vue/server-renderer')
  const { createPinia } = await import('pinia')

  /* 🔴 桩 `fetch`：`api()` 走的就是它（`stores/app.js:238`）。
     ⚠️ 只认这一个 URL 的形状，其他一律回空 —— 免得本检查在别的读面上**静默**取到这份
     假载荷，把"这个屏读的是别的接口"这件事实悄悄抹掉。 */
  globalThis.fetch = async url => {
    if (!String(url).includes('/agent/config')) {
      return { ok: false, status: 404, json: async () => ({}) }
    }
    return { ok: true, status: 200, json: async () => PAYLOAD }
  }

  const app = createSSRApp(Comp)
  const pinia = createPinia()
  app.use(pinia)

  const store = mod.useAppStore(pinia)
  let loadErr = null
  try { await store.loadAgentConfig() } catch (e) { loadErr = e }
  const sc = (store.agentCfg && store.agentCfg.scenarios) || {}
  assert(loadErr === null
    && store.agentCfg.loaded === true
    && Array.isArray(sc.scenarioIds) && sc.scenarioIds.length === 1
    && sc.scenarioIds[0] === 'data_qa'
    && Array.isArray(sc.unknownIds) && sc.unknownIds[0] === 'retired_one'
    && sc.maxIds === 3
    && Array.isArray(sc.items) && sc.items.length === 2,
    '② 🔴 载荷经 `loadAgentConfig` 落进 store 后**顶层键是驼峰**'
    + '（`scenarioIds` / `unknownIds` / `maxIds` / `items`）—— '
    + '**透传蛇形**的话这里四个全是 `undefined`，而组件下一句就读它们（= 那次左栏整块空白）'
    + `（实得 loaded=${store.agentCfg && store.agentCfg.loaded}，`
    + `scenarioIds=${JSON.stringify(sc.scenarioIds)}，unknownIds=${JSON.stringify(sc.unknownIds)}，`
    + `maxIds=${JSON.stringify(sc.maxIds)}，items=${Array.isArray(sc.items) ? sc.items.length : sc.items}`
    + `${loadErr ? '，loadAgentConfig 抛了：' + loadErr.message : ''}）`)

  let html = ''
  let err = null
  try { html = await renderToString(app) } catch (e) { err = e }
  assert(err === null,
    '③ 🔴 面板的 `setup()` 与模板渲染**跑得起来** —— 跑不起来就是**左栏整块空白**，'
    + '而 build / 结构断言 / 变异**全都不会红**（它们不执行这段代码）'
    + `（实得：${err ? err.constructor.name + ': ' + err.message : '没抛'}）`)

  /* ④ 阳性对照：⛔ 别把"渲染出空串/占位"当成"渲染成功"。
     🔴 三条内容必须来自**载荷**（那两条方案的名字 + 被撤下那条 id），而不是模板里的死字：
     只断"有没有 cfg-grp"的话，`loaded` 那一支整段没渲染也照样绿。 */
  const need = ['cfg-grp', '数据问答与解读', '站点公告简报', 'retired_one']
  const missing = need.filter(s => !html.includes(s))
  assert(html.length >= 500 && missing.length === 0,
    '④ 🔴 渲染出来的 HTML 里真有这一屏的内容（七个 `cfg-grp` 分组 + **载荷里那两条方案的名字**'
    + ' + 被撤下那条的 id）—— 少了这条，"渲染成功"可能就是**一个空字符串**（阳性对照）'
    + `（实得 ${html.length} 字符，缺 ${JSON.stringify(missing)}）`)
}

main()
  .catch(e => {
    assert(false, '③ 🔴 这条检查自己抛了（⛔ 不能记成"没问题"）：'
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

/* ── 变异（`node checks/mutate.js checks/agentconfig_render_smoke_check.js`）──────
 * 四条变异对上面四条断言，一条一坑。⚠️ 它们都**不是"改坏功能"**，是**改出白屏/空屏**：
 * M1 复刻 2026-10-02 那次线上事故（蛇形没翻译 ⇒ 渲染抛 ⇒ 左栏空白）；
 * M2 把模板写坏（构建就该拦住它）；M3 让 setup 里那句 computed 撞 undefined；
 * M4 本检查自己取错导出（⛔ 不能静默当成"组件拿到了"）。
 */
const MUTATIONS = [
  ['M1 🔴 复刻线上事故：`unknownIds` 不翻译蛇形（读 `d.scenarios.unknownIds` ⇒ undefined ⇒ 模板里 `.length` 抛 ⇒ 左栏整块空白）',
   'src/stores/app.js',
   [['unknownIds: d.scenarios.unknown_ids || [],', 'unknownIds: d.scenarios.unknownIds,']],
   '载荷经 `loadAgentConfig` 落进 store 后'],

  ['M2 模板写坏（未闭合的属性引号 ⇒ 构建就该拦住，⛔ 不是等用户打开页面白屏）',
   'src/components/AgentConfigPanel.vue',
   [['方案<span class="cfg-n">', '方案<span class="cfg-n>']],
   '能把左栏面板（组件 + store）打成一个 Node 可 import 的 ESM'],

  ['M3 setup 里那句 computed 撞 undefined（`scenOnCount` 读一个不存在的键 ⇒ 整个组件渲染失败）',
   'src/components/AgentConfigPanel.vue',
   [['app.agentCfg.scenarios.scenarioIds.length)\n',
     'app.agentCfg.scenarios.nopeIds.length)\n']],
   '面板的 `setup()` 与模板渲染**跑得起来**'],

  ['M4 本检查自己取错导出（`mod.Comp` 取成不存在的键 ⇒ ⛔ 不能静默当成"组件拿到了"）',
   'checks/agentconfig_render_smoke_check.js',
   // ⚠️ 锚点必须**跨到下一行**（单行锚点在这条变异自己的文本里也出现一次 ⇒ 命中 2 处）
   [['const Comp = mod.Comp\n  assert(typeof Comp', 'const Comp = mod.Compx\n  assert(typeof Comp']],
   'SSR 产物导出的是一个组件'],
]
