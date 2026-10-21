#!/usr/bin/env node
/* 🆕 2026-10-04：**真跑一次**「效果评估」屏（`EvalView.vue`）的渲染 ——
 * 本仓第三条"这段代码跑得起来吗"的检查（其余十三份全是**静态**结构核对）。
 *
 * ## 为什么需要它（不是"再加一道保险"，是它当场抓到了一个真 bug）
 *
 * 当时这一屏的五张卡里，④ 单组报告 / ⑤ 逐条对比 **都是 `v-if` 挂着的**（要选中回放、
 * 要点了「看报告」才出现）。写这条检查时先按 `toolsview_render_smoke_check.js` 的
 * 做法渲了一遍**空态**：全绿 —— 因为那两张卡压根没渲染。
 * （2026-10-21 主从布局改造后，右栏四块改成 `v-show` 常驻 DOM、由数据决定内容 ——
 *   这条驱动**仍然必需**：不灌载荷时报告与配对表都只有空态。）
 * 随后把载荷灌进去，③ 当场红了：
 *
 *   `TypeError: Cannot read properties of undefined (reading 'judged')`
 *
 * 真身：报告卡模板里写的是裸的 `s.judged` / `s.buckets` / `s.denied_tools`，
 * 而全文件**没有 `s` 这个 binding** ⇒ 编译成 `_ctx.s.judged` ⇒ `_ctx.s` 是
 * `undefined` ⇒ **一打开报告就整屏白掉**（`AgentStatsView` 那次"左栏整块空白"、
 * `ToolsView` 那次 TDZ 白屏，都是同一类）。
 * 🔴 那一刻 `npm run build` 是**绿的**、结构断言全绿、变异全红 —— 因为**没有一条在渲染**：
 * 断的是"源码里有没有这一段"，而白屏时那一段**全都在**，只是**名字**没接上。
 *
 * ## 它做什么（四步，产物全在 `os.tmpdir()`，⛔ 不落进仓库）
 *
 * 1. `checks/` 必须保持"**只读仓库文件**"（`ci.yml` 那条 dist 一致性闸门依赖它）⇒
 *    把 `src/` **整树复制**到 `os.tmpdir()`，在副本上做**两处**机械改动（见下），
 *    仓库里一个字节都不动；
 * 2. `vite build --ssr` 把副本打成 Node 能 `import()` 的 ESM（只有 `vue` /
 *    `vue/server-renderer` / `pinia` 是外部依赖）；
 * 3. **桩掉 `fetch` 回真实形状的载荷**（键名照 `admin/agent_routes.py` 各处 `return`
 *    逐字抄），`createSSRApp` + `renderToString` —— 这一步会**执行 setup() 与渲染函数**；
 * 4. 断言"构建成功 / 这一屏**真的去取了**这些接口 / 渲染不抛 / 渲染出来真有加载后的内容 /
 *    🆕 ③b 那条时间线真渲出来了、且它的**三态分得开**"。
 *
 * ## ⚠️ 那两处临时改动（本检查的全部机巧，⛔ 都不碰渲染逻辑）
 *
 * | 改 | 为什么 |
 * |---|---|
 * | `onMounted` → **`onServerPrefetch`**（import 与调用点各一处） | SSR **不跑** `onMounted` ⇒ 不改的话渲出来永远是**空态**，而白屏炸的是**灌了载荷之后**那一版（`agentconfig_smoke_entry.mjs` 抬头记过同一件事） |
 * | 追加一个 `driveForSmoke()` | ④⑤ 两块要**交互过**才有数据（选回放 / 设为 A·B）。它只调本组件自己的 `loadSets` / `loadReport` / `setSide` / `loadCompare`，⛔ 一行渲染逻辑都没动 |
 *
 * 🔴 **两处替换必须逐处核对命中**（`replace` 悄悄没中 ⇒ 烟测退化成"空态全绿"，
 * 而那正是它要防的东西）⇒ 下面 ① 里三条断言就是干这个的。
 *
 * ⚠️ 它**不替代**结构断言：观感、取值、选择器照旧靠那十三份；这条只补
 * **"能不能起来"**这一层。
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

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是临时目录/构建产物没取到就往下用）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

/* ── 桩 `fetch` 的载荷：`GET /api/v1/admin/agent/eval/*` 的**真实形状** ────────────
 * 🔴 每个键都照后端 `agent_routes.py` 的 `return` 逐字抄（键名**蛇形**），
 *    ⛔ 别图省事只写"看起来像"的：烟测抓的就是"形状对不上"这一类
 *    （2026-10-02 那次左栏空白，根因正是后端给蛇形、前端读驼峰）。 */
const SET = {
  id: 'es_smoke_1', name: '登录改造前', note: '改指令之前跑的那批',
  created_by: 'admin', created_at: '2026-10-01 10:00:00',
}
const SETS = { sets: [SET] }
const SET_DETAIL = {
  set: SET,
  cases: [
    { id: 'ec_1', seq: 1, question: '上个月华东的销售额是多少' },
    { id: 'ec_2', seq: 2, question: '把去年的合同按金额排个序' },
    { id: 'ec_3', seq: 3, question: '哪些客户三个月没下单了' },
  ],
  max_cases: 20,
}
/*: 🔴 同一个端点回**两个方向相反**的列表（`agent_routes.eval_list_runs`）：
    `runs` 降序（挑选用）、`timeline` 升序（读线用）。这里刻意照那个形状摆：
    下面那张表要 `runs[0]`，时间线要**最老的**在最左 —— 顺序一错，两处都会现形。
    ⚠️ 三段刻意把**三态**摆齐：`versions` 有/空但跑过/空且没跑过、
    `enabled_*` 有值/`null`（没记录）/`[]`（没有勾）、`enabled_flow` 有值/`''`（关掉了）/`null`。 */
const RUNS = {
  runs: [
    { id: 'run_c', label: '又改了一版', status: 'running', done_items: 0, total_items: 3,
      created_at: '2026-10-01 12:05:00', finished_at: null },
    { id: 'run_b', label: '改指令后', status: 'running', done_items: 1, total_items: 3,
      created_at: '2026-10-01 11:05:00', finished_at: null },
    { id: 'run_a', label: '改指令前', status: 'done', done_items: 3, total_items: 3,
      created_at: '2026-10-01 10:05:00', finished_at: '2026-10-01 10:09:00' },
  ],
  timeline: [
    { id: 'run_a', label: '改指令前', status: 'done', done_items: 3, total_items: 3,
      created_at: '2026-10-01 10:05:00', finished_at: '2026-10-01 10:09:00',
      versions: ['1.0.0+0a1b2c3d'], enabled_scenarios: ['data_qa'], enabled_uploaded: [],
      enabled_flow: '' },
    { id: 'run_b', label: '改指令后', status: 'running', done_items: 1, total_items: 3,
      created_at: '2026-10-01 11:05:00', finished_at: null,
      versions: [], enabled_scenarios: null, enabled_uploaded: null, enabled_flow: null },
    { id: 'run_c', label: '又改了一版', status: 'running', done_items: 0, total_items: 3,
      created_at: '2026-10-01 12:05:00', finished_at: null,
      versions: [], enabled_scenarios: [], enabled_uploaded: ['brief'], enabled_flow: 'fl_daily' },
  ],
  repeat: 1,
  /*: 🆕 批 14b：`GET /eval/sets/{id}/runs` 回的**第三个**数组（平级，与 `timeline` 同序同形状）。
      它必须**插在回放之间**才算对 —— 四段刻意摆成"夹在相邻两次回放中间"：
      `09:30`（最早，正文首次装上）/`10:30`/`11:30`/`12:30`（最晚，正文卸载）。
      ⛔ 别全排在末尾：那样这条线就在撒谎（"改了什么"读成了"跑完才改的"），
      而那**不报错、不缺内容**，只有**位置**错了 —— 所以 ⑥ 判的是位置。
      ⚠️ 值也把三态摆齐：`before=null`（之前没装过）/ `[]`（知道、一条都没勾）/ `after=null`（卸载）。 */
  changes: [
    { id: 'chg_0', kind: 'skill_body', target: 'brief',
      before: null, after: '1.0.0+0a1b2c3d', created_at: '2026-10-01 09:30:00' },
    { id: 'chg_1', kind: 'skill_body', target: 'brief',
      before: '1.0.0+0a1b2c3d', after: '1.0.0+9f8e7d6c', created_at: '2026-10-01 10:30:00' },
    { id: 'chg_2', kind: 'skills_enabled', target: '',
      before: ['data_qa'], after: [], created_at: '2026-10-01 11:30:00' },
    { id: 'chg_3', kind: 'skill_body', target: 'brief',
      before: '1.0.0+9f8e7d6c', after: null, created_at: '2026-10-01 12:30:00' },
  ],
}
/*: `eval_report.summarize()` 的返回值。⚠️ `judged` = `total - unknown`（判不了**排除出分母**），
    这里刻意留 1 条 `unknown`：把它并进分母正是那份口径要防的事。 */
const SUMMARY = {
  total: 4, judged: 3, unknown: 1,
  buckets: { completed: 2, iters_exhausted: 1, llm_error: 1 },
  enough: false, cross_check: { llm_error: 1 },
  iters: { min: 1, max: 8, avg: 4.5 },
  elapsed_ms: { max: 31000, avg: 12000 },
  denied_unknown: 1, denied_tools: ['drop_table'],
  /*: 🆕 人工评分：三档计数 + **覆盖度**（⛔ 只有三档计数会让 2 条已评看起来像评了全部）。 */
  human: { good: 1, fair: 1, bad: 0, rated: 2, unrated: 2 },
}
const REPORT = {
  run: { id: 'run_a', set_id: SET.id, label: '改指令前', status: 'done', done_items: 3,
         total_items: 3, created_at: '2026-10-01 10:05:00', finished_at: '2026-10-01 10:09:00' },
  repeat: 1, max_iters: 8, min_cases: 5, summary: SUMMARY,
}
/*: `eval_report.compare()` 的返回值。🔴 **没有 `winner` / `delta`** ——
    配对观察不产出结论（设计稿 §5.4）；下面 ④ 顺带把这件事也断言掉。 */
const COMPARE = {
  a: { id: 'run_a', label: '改指令前', status: 'done', created_at: '2026-10-01 10:05:00',
       finished_at: '2026-10-01 10:09:00', max_iters: 8, total_timeout: 300.0 },
  b: { id: 'run_b', label: '改指令后', status: 'done', created_at: '2026-10-01 11:05:00',
       finished_at: null, max_iters: 12, total_timeout: 600.0 },
  budgets_differ: true,
  summary_a: SUMMARY,
  summary_b: { ...SUMMARY, judged: 3, enough: false },
  compare: {
    pairs: [
      { case_id: 'ec_1', repeat_idx: 0, seq: 1, question: '上个月华东的销售额是多少',
        a: { item_id: 'ei_1a', verdict: 'completed', unfinished: '', iters: 1,
             elapsed_ms: 900, tools: ['query'], answer: '华东上月 1200 万', usage: {},
             denied_tools: [], error: '', rating: 'good', rated_by: 'admin',
             rated_at: '2026-10-21 09:00:00' },
        b: { item_id: 'ei_1b', verdict: 'iters_exhausted', unfinished: '达到轮次上限', iters: 12,
             elapsed_ms: 31000, tools: ['query', 'crawl'], answer: '', usage: {},
             denied_tools: ['drop_table'], error: '', rating: '', rated_by: '',
             rated_at: null } },
      { case_id: 'ec_2', repeat_idx: 0, seq: 2, question: '把去年的合同按金额排个序',
        a: { item_id: 'ei_2a', verdict: 'completed', unfinished: '', iters: 2,
             elapsed_ms: 1500, tools: [], answer: '已排序', usage: {}, denied_tools: null,
             error: '', rating: '', rated_by: '', rated_at: null },
        b: null },
    ],
  },
  min_cases: 5, repeat: 1,
}
const QUESTIONS = {
  questions: [
    { question: '上个月华东的销售额是多少', asked_at: '2026-10-01 09:00:00', unfinished: '' },
    { question: '哪个合同快到期了', asked_at: '2026-10-01 08:00:00', unfinished: '达到轮次上限' },
  ],
  days: 30,
  note: '只列出「出过答案」的提问 —— 没出现在列表里 ≠ 没人问过。',
}

/* ── ① 临时副本 + 两处机械改动 ─────────────────────────────────────────────── */
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-ev-smoke-'))
const patched = { importline: false, prefetch: false, driver: false }
let copyErr = null
try {
  fs.cpSync(path.join(ROOT, 'src'), path.join(tmp, 'src'), { recursive: true })
  const V = path.join(tmp, 'src', 'views', 'EvalView.vue')
  let t = fs.readFileSync(V, 'utf8')
  const swap = (from, to, key) => {
    if (!t.includes(from)) return
    t = t.replace(from, to)
    patched[key] = true
  }
  /* ⚠️ 替换的**目标行**是带 `onUnmounted` 的那一版（2026-10-21 加了自动刷新轮询）——
     少了 `onUnmounted` 这一项，`swap` 悄悄不命中 ⇒ ① 会红，而后面的驱动根本不存在。 */
  swap("import { ref, reactive, computed, onMounted, onUnmounted, h } from 'vue'",
       "import { ref, reactive, computed, onUnmounted, onServerPrefetch, h } from 'vue'", 'importline')
  swap('onMounted(loadSets)', 'onServerPrefetch(driveForSmoke)', 'prefetch')
  /* ⚠️ 驱动只调本组件**自己的**函数（⛔ 不碰任何渲染逻辑）—— 它替的是"用户点了那几下"。 */
  swap('async function loadSets()', [
    '/* ⚠️ 烟测驱动（只有 check 的临时副本里有这一段）—— 只调本组件自己的函数。 */',
    'async function driveForSmoke() {',
    '  await loadSets()',
    '  if (runs.value.length) await loadReport(runs.value[0].id)',
    '  if (runs.value.length > 1) {',
    '    setSide("a", runs.value[0].id)',
    '    setSide("b", runs.value[1].id)',
    '    await loadCompare()',
    '  }',
    '}',
    '',
    'async function loadSets()',
  ].join('\n'), 'driver')
  fs.writeFileSync(V, t)
  /* 最小 vite 配置：只用 vue 插件（真配置里的 `base` / `outDir` 是给生产构建的，
     烟测在 tmp 里跑，⛔ 别把产物指回仓库 —— 那会踩 ci.yml 的 dist 一致性闸门）。 */
  fs.writeFileSync(path.join(tmp, 'vite.config.mjs'),
    "import vue from '@vitejs/plugin-vue'\n"
    + "export default { plugins: [vue()], logLevel: 'error' }\n")
  /* 🔴 软链必须**在 build 之前**：`--ssr` 要把 `vue` 标成外部依赖，那一步就得解析到它
     （`toolsview_render_smoke_check.js` 里是 build 之后才链的 —— 因为那份的
     `--emptyOutDir` 指着 tmp 根，会把先建好的软链删掉；这里 `--outDir out` 只清 `out`）。 */
  fs.symlinkSync(path.join(ROOT, 'node_modules'), path.join(tmp, 'node_modules'), 'dir')
} catch (e) { copyErr = e }

assert(copyErr === null && patched.importline && patched.prefetch && patched.driver,
  '① 🔴 临时副本上的**三处**改动都命中了（`onMounted`→`onServerPrefetch` 的 import 与调用点、'
  + '以及那个驱动函数）—— 少一处，"灌了载荷"就是假的，烟测会退化成**空态全绿**'
  + `（实得 ${JSON.stringify(patched)}${copyErr ? '，复制/改写抛了：' + copyErr.message : ''}）`)

/* ── ② 构建 ───────────────────────────────────────────────────────────────── */
const VITE = path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')
// ⚠️ 用本仓的 vite（⛔ 不是 npx：CI 里那样会去网上抓包）；缺它时下面那条断言直接红
const build = (copyErr === null && fs.existsSync(VITE))
  ? spawnSync(process.execPath, [VITE, 'build', '--ssr', 'src/views/EvalView.vue',
    '--outDir', 'out', '--emptyOutDir'], { cwd: tmp, encoding: 'utf8' })
  : null
const outDir = path.join(tmp, 'out')
const bundles = fs.existsSync(outDir)
  // ⚠️ 扩展名是 `.mjs`（临时目录里没有 package.json ⇒ vite 的 SSR ESM 产物默认走这个后缀）。
  // ⛔ 别只筛 `.js`：那样"构建成功但找不到产物"会被记成构建失败（本文件第一版就这么红了）。
  ? fs.readdirSync(outDir, { recursive: true })
      .filter(f => /\.m?js$/.test(String(f))).map(String) : []
assert(!!build && build.status === 0 && bundles.length >= 1,
  '② `vite build --ssr` 能把这一屏打成一个 Node 可 import 的 ESM —— '
  + '语法错 / 模板编译错 / 引错模块在这里就红（⛔ 不是等用户打开页面才发现）'
  + `（实得退出码 ${build ? build.status : '没跑'}，产物 ${JSON.stringify(bundles)}`
  + `${build && build.status !== 0 ? '，stderr：' + String(build.stderr || '').split('\n').slice(0, 3).join(' / ') : ''}）`)

/* ── ③ 灌载荷 + 真渲染 ─────────────────────────────────────────────────────── */
async function main() {
  if (!build || build.status !== 0 || bundles.length < 1) {
    // ⛔ 不抛：报一条难看的红，让"构建失败"这件事在 ✗ 行里看得见
    assert(false, '③ 🔴 这一屏**真的去取了**这些接口（`/eval/sets` → 报告 → 对比）—— 上一条没构建成功，没法判（记红，⛔ 不记"跳过"）')
    assert(false, '④ 🔴 渲染出来的 HTML 里真有**加载后**的内容 —— 同上，没法判（记红）')
    return
  }
  fs.writeFileSync(path.join(outDir, 'package.json'), '{"type":"module"}')

  const mod = await import(pathToFileURL(path.join(outDir, bundles[0])).href)
  const Comp = mod.default
  assert(typeof Comp === 'object' || typeof Comp === 'function',
    '③ 前置：SSR 产物导出的是一个组件（拿不到它说明 vite 那条链或本检查的取法变了）')

  const { createSSRApp } = await import('vue')
  const { renderToString } = await import('vue/server-renderer')
  const { createPinia } = await import('pinia')

  /* 🔴 桩 `fetch`：`api()` 走的就是它。⛔ 只认这一组 URL 的形状，其他一律 404 ——
     免得本检查在别的读面上**静默**取到这份假载荷，把"这一屏读的是哪个接口"抹掉。
     ⚠️ 同时记下**打过哪些路径**：这正是「值接上了」≠「这一屏会去取它」那条判据
     （载荷备好了、接口名拼错了，空态与加载态**都长一个样**）。 */
  const hits = []
  globalThis.fetch = async url => {
    const p = String(url).split('?')[0]
    hits.push(p)
    const j = body => ({ ok: true, status: 200, json: async () => body })
    if (p.endsWith('/admin/agent/eval/sets')) return j(SETS)
    if (p.endsWith('/cases')) return j({ case_ids: ['ec_1'], max_cases: 20 })
    if (p.endsWith('/runs')) return j(RUNS)
    if (p.endsWith('/report')) return j(REPORT)
    if (p.endsWith('/stop')) return j({ stopped: false })
    if (p.includes('/admin/agent/eval/compare')) return j(COMPARE)
    if (p.includes('/admin/agent/eval/questions')) return j(QUESTIONS)
    if (p.includes('/admin/agent/eval/sets/')) return j(SET_DETAIL)
    if (p.includes('/admin/agent/eval/runs/')) return j({ run: REPORT.run, repeat: 1 })
    return { ok: false, status: 404, json: async () => ({}) }
  }

  const app = createSSRApp(Comp)
  const pinia = createPinia()
  app.use(pinia)

  let html = ''
  let err = null
  try { html = await renderToString(app) } catch (e) { err = e }

  const need = ['/admin/agent/eval/sets', '/report', '/compare']
  const miss = need.filter(s => !hits.some(h => h.includes(s)))
  assert(err === null && miss.length === 0,
    '③ 🔴 这一屏**真的去取了**这些接口（评估集清单 / 单组报告 / 逐条对比），'
    + '而且 `setup()` 与模板渲染**跑得起来** —— 跑不起来就是**整屏白页**，'
    + '而 build / 结构断言 / 变异**全都不会红**（它们不执行这段代码）'
    + `（实得：${err ? err.constructor.name + ': ' + err.message : '没抛'}；`
    + `打过的路径 ${JSON.stringify([...new Set(hits)])}，缺 ${JSON.stringify(miss)}）`)

  /* ④ 阳性对照：⛔ 别把"渲染出空态"当成"渲染成功" —— 空态下这一屏也是好的。 */
  const h2 = /<h2[^>]*>([^<]*)</.exec(html)
  const need2 = ['ev-view', 'ev-scope', '正常答完', '达到轮次上限', '改指令后',
    '3 / 3', '没有结果（这一侧没跑到这一条）', '上个月华东的销售额是多少',
    /* 🆕 人工评分：三档计数 + 覆盖度必须**一起**出现在页面上（只报三档 = 把
       2 条已评读成评了全部）；`ev-rate-b on` 钉住"已打的那档是选中态"，
       ⛔ 别只判按钮在不在 —— 全都不选中也能渲染出那一排按钮。 */
    '人评：好 1', '（已评 2/4）', 'ev-rate-b on',
    /* 🆕 删除回放：两句**互斥**的说明必须在同一页上各出现一次 ——
       `run_b`/`run_c` 是 `running` ⇒ 删不了（并说原因）；`run_a` 是 `done` ⇒ 可删。
       ⛔ 只判"垃圾桶图标在不在"：那颗按钮在所有行上都有，判不出任何一条规则。 */
    '进行中的回放不能删', '删除这次回放（含全部条目与人评分，不可恢复）']
  const miss2 = need2.filter(s => !html.includes(s))
  /* ⚠️ 扫描范围**只到配对表** (`<table>…</table>`)，⛔ 不是整页：诚实条款那段正文里
     恰恰**逐字**写着「不给胜出方、不给改善幅度」—— 整页扫会把**否认句**当成**结论句**
     （本检查第一版就这么红的）。而"胜负"真出现了的话，它一定在表里那一格。 */
  const tbl = /<table[^>]*ev-cmp-table[\s\S]*?<\/table>/.exec(html)
  const forbidden = ['winner', 'delta', '改善幅度', '胜出', '更好']
  const leaked = tbl ? forbidden.filter(s => tbl[0].includes(s)) : ['（配对表整个没渲出来）']
  assert(html.length >= 2000 && miss2.length === 0 && leaked.length === 0
    && !!h2 && h2[1] === '效果评估',
    '④ 🔴 渲染出来的 HTML 里真有**加载后**的内容（分桶文案 / 进度 / 配对表里的那句问题 / '
    + '一侧缺行的占位），且配对表里**没有** `winner`/`delta`/「胜出」这类字样'
    + '（配对观察不产出结论，设计稿 §5.4）—— 少了这条，"渲染成功"可能就是**一个空态**'
    + `或者一个空字符串（实得 ${html.length} 字符，缺 ${JSON.stringify(miss2)}，`
    + `表里的结论字样 ${JSON.stringify(leaked)}，h2 = ${JSON.stringify(h2 ? h2[1] : null)}）`)

  /* ⑤ 🆕 ③b 那条时间线（批 14 §4.2）。**只切这一段来判**：时间线之后紧跟着 ④/⑤ 两张卡，
     把它们扫进来会让下面那条"结论字样"的判据替**别的卡**背书（反过来也一样）。
     ⚠️ 切法 = 从「改动前后」这个标题起到**下一张 `ev-card`** 为止 —— 它是卡 ③ 的最后一块。 */
  const tlStart = html.indexOf('改动前后')
  let tl = tlStart >= 0 ? html.slice(tlStart) : ''
  const cut = tl.indexOf('ev-card')
  if (cut >= 0) tl = tl.slice(0, cut)
  /* 🔴 三段顺序 = **服务端给的升序**（最老的在最左）。⛔ 界面不许自己 `reverse()`
     —— 这里钉的正是那件事：如果谁在模板里又反了一遍，三个位置会整体倒过来。 */
  const order = ['改指令前', '改指令后', '又改了一版'].map(s => tl.indexOf(s))
  const need5 = [
    '改动前后',
    '1.0.0+0a1b2c3d',                    // 正文：版本号 + 内容摘要（批 14a 的归因值）
    '跑过的条目都没用到上传技能',          // 正文：跑过、但一条都没用到技能
    '还没跑出条目',                        // 正文：**一条都没跑完** ⇒ 与上一条**不是一件事**
    'data_qa', 'brief',                    // 勾选：有值
    '没有勾',                              // 勾选：知道、一条都没勾（`[]`）
    /* 🔴 这一句必须是**整句**，⛔ 不是裸的「没记录」—— 流程那一格的未知态**逐字**也是
       「没记录」，只判那三个字的话，把**勾选**那两格的未知态兜成"没有勾"之后
       断言**照样通过**（本检查的 M5 第一版就是这么没红的：断言匹配到了**邻居**，
       见 `false-green-test-traps.md` 第 25 条）。 */
    '没记录（这次回放没留下这一项）',       // 勾选：快照里**没有这个键**（`null`）
    '关掉了（这次没挂流程）',               // 流程：空串 = 明确关掉（⛔ 与"没记录"不同义）
    'fl_daily',                            // 流程：有值
    '与上一条对比',                         // 相邻两段一键进 ⑤
    '这一次还没跑完',                       // 拿没跑完的去比，必须说出来
  ]
  const miss5 = need5.filter(s => !tl.includes(s))
  const leaked5 = forbidden.filter(s => tl.includes(s))
  /* 流程那一格的未知态（`enabled_flow: null`）只说了「没记录」这三个字 ⇒ 单独数**次数**：
     整段里光秃秃的那三个字应该**恰好一处**（勾选那两格用的是上面那句整句，
     后面紧跟一个全角括号 ⇒ 用负向前查把它们排除掉）。
     ⛔ 别把裸的「没记录」并进 `need5`：它是个会被**邻居**满足的判据（M5 第一版就这么没红的）。 */
  const flowUnknown = (tl.match(/没记录(?!（)/g) || []).length
  assert(tl.length > 200 && miss5.length === 0 && leaked5.length === 0 && flowUnknown === 1
    && order.every((v, i) => v >= 0 && (i === 0 || v > order[i - 1])),
    '⑤ 🆕 时间线真的渲出来了：每一段带**当时**的正文（含内容摘要）与勾选，'
    + '而且**三态分得开** —— `null`（没记录）/ `[]`（知道、没有勾）/ 有值是三句话，'
    + '`versions` 空表还要再分"跑过但没用技能"与"一条都没跑完"'
    + '（把"当时不知道"读成"当时没勾"，正是这条时间线要防的事）；'
    + '相邻两段有进 ⑤ 的入口，且全文**没有** `winner`/`delta`/「胜出」这类字样'
    + '（⛔ 这一层也不许算结论）；段序 = 服务端给的**升序**（界面自己 `reverse()` 过就会红）'
    + `（实得 ${tl.length} 字符，缺 ${JSON.stringify(miss5)}，`
    + `结论字样 ${JSON.stringify(leaked5)}，三段位置 ${JSON.stringify(order)}，`
    + `「没记录」出现 ${flowUnknown} 次〔流程那格应为 1〕）`)

  /* ⑥ 🆕 批 14b：配置变更行**按时刻插在两次回放之间**（设计稿 §4.5.6）。
     🔴 判的是**位置**，⛔ 不是"有没有渲出来"：把四段变更全排到末尾，
     这一屏**不报错、不缺内容、h2 照旧** —— 它只是**撒谎**（"跑完才改的"）。
     这正与 M7（界面自己 `reverse()`）是同一类风险 ⇒ V12 就是冲它去的。
     ⚠️ 标记串必须是**整串**：`1.0.0+0a1b2c3d` 在"正文"那一格里也单独出现
     （`tlVersions`），只判它的话 indexOf 会取到**邻居**（`false-green-test-traps.md` 第 25 条）。 */
  const marks = [
    '（之前没有） → 1.0.0+0a1b2c3d',   // chg_0（09:30）—— before=null 的三态
    '改指令前',                        // run_a（10:05）
    '1.0.0+0a1b2c3d → 1.0.0+9f8e7d6c', // chg_1（10:30）
    '改指令后',                        // run_b（11:05）
    'data_qa → （一条都没勾）',         // chg_2（11:30）—— `[]` 与 `null` 分得开
    '又改了一版',                      // run_c（12:05）
    '1.0.0+9f8e7d6c → 已卸载',         // chg_3（12:30）—— after=null ⇒ 说"已卸载"
  ]
  const at = marks.map(s => tl.indexOf(s))
  const orderedC = at.every((v, i) => v >= 0 && (i === 0 || v > at[i - 1]))
  /*: 序号 = `timeline` 里的下标 + 1（**回放序号**），⛔ 不是合并后的位置 ——
     中间夹了变更行时它必须还是"第几次回放"。同一处也是"对比按钮指对了哪一条"。 */
  const nums = [...tl.matchAll(/class="ev-tl-i">(\d+)</g)].map(m => m[1])
  const cmpCount = (tl.match(/与上一条对比/g) || []).length
  assert(orderedC && nums.join() === '1,2,3' && cmpCount === 2
    && (tl.match(/ev-tl-i-chg/g) || []).length === 4,
    '⑥ 🆕 配置变更行**按时刻插在两次回放之间**（⛔ 不是全排到末尾），'
    + '且回放序号仍是**第几次回放**（⛔ 不是它在合并后数组里的位置）—— '
    + '全排尾 / 序号取合并位置，这一屏都**不报错、不缺内容**，它只是**撒谎**；'
    + '变更那几格没有对比按钮（它们不是一次回放，没有结果可比）'
    + `（实得位置 ${JSON.stringify(at)}，序号 ${JSON.stringify(nums)}〔应为 1,2,3〕，`
    + `对比按钮 ${cmpCount} 个〔应为 2：只有 run_b/run_c 有上一条回放〕，`
    + `变更行 ${(tl.match(/ev-tl-i-chg/g) || []).length} 段〔应为 4〕）`)
}

main()
  .catch(e => {
    assert(false, '③ 🔴 这条检查自己抛了（⛔ 不能记成"没问题"）：'
      + String(e && e.message ? e.message : e).split('\n')[0])
  })
  .finally(() => {
    try { fs.rmSync(tmp, { recursive: true, force: true }) } catch (e) { /* 清不掉不算红 */ }
    console.log(ok.map(m => '  ✓ ' + m).join('\n'))
    if (fail.length) {
      console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
      process.exitCode = 1
    } else {
      console.log(`\n全部 ${ok.length} 条通过`)
    }
  })

/* ── 变异（`node checks/mutate.js checks/eval_render_smoke_check.js`）─────────────
 * 十二条变异，一条一坑。⚠️ 它们都**不是"改坏功能"**，是**改出白屏 / 空屏 / 假绿 /
 * 把"不知道"读成"没问题"**：
 * M1 复刻 `ToolsView` 那次 TDZ；M2 复刻本检查**当场抓到**的那个 bug（裸 `s.`）；
 * M3 把载荷的取法改错（证明 ④ 不是在数空气）；M4 本检查自己取错导出。
 * 🆕 M5/M6/M7 打的是 ③b 那条时间线（批 14c-2）的三件事：**三态**、
 * **空表的两种含义**、**顺序**（界面自己 `reverse()`）。
 * 🆕 V12/V12b 打的是 14b 那条**归并**（⑥）：**变更全排尾**（与事实相反）与
 * **序号取合并位置**（跳号 + 对比按钮指向错的那一条）—— 两者都不报错、不缺内容。
 */

/* 🆕 2026-10-05 / 2026-10-21：**配对表**的横向滚动容器（与「上传技能」屏那张表同一条）。
   它是本屏唯一一张四列、带固定百分比宽的表（问题 + A + B 两侧格子）⇒ 窄屏下超出行宽；
   不包容器的话溢出落在**整屏**上（`.ev-view` 自己带 `overflow-y:auto`
   ⇒ `overflow-x` 计算成 `auto`），表现为"标题连同卡片一起被横着拖走"。
   ⚠️ 2026-10-21 主从布局改造后，原先那张 5 列固定 px 的「回放表」变成了左栏的
   `.ev-runs` 列表 —— 需要这道护栏的是**配对表**，改锚点、⛔ 不是删断言。
   ⛔ 这条判的是**源码结构**、不是渲染结果，却落在本文件里：本屏**没有**别的结构检查
   （`eval_render_smoke_check.js` 是它唯一的检查）—— 宁可把结构判据放进这里，
   也不要为了"归类整齐"让它没有判据（那才是真漏洞）。 */
try {
  const evSrc = fs.readFileSync(path.join(ROOT, 'src/views/EvalView.vue'), 'utf8')
  assert(/<div class="tk-scroll-x">\s*<table class="ev-table ev-cmp-table">/.test(evSrc),
    '③ 逐条对比那张表包在 `.tk-scroll-x` 里（否则窄屏下横向溢出会把整屏连标题一起横拖）')
} catch (e) {
  assert(false, '③ 读 `EvalView.vue` 失败（⛔ 不能记成"没问题"）：' + String(e && e.message || e))
}

const MUTATIONS = [
  /* 🆕 2026-10-05：上面那条护栏的变异。⚠️ 只改类名 ⇒ 模板照样编得过、整屏照样渲染
     —— 它测的正是"包没包这一层"，⛔ 不是"改坏了会不会白屏"。 */
  ['V13 ③ 那张表不包 `.tk-scroll-x`（窄屏下横向溢出把整屏连标题一起横拖）',
   'src/views/EvalView.vue',
   [['<div class="tk-scroll-x">', '<div class="tk-scroll-x-off">']],
   '横拖'],

  ['M1 TDZ：`setsState` 在声明之前被读（注册那一刻就求值 ⇒ 整屏白页）',
   'src/views/EvalView.vue',
   [['const sets = ref([])', 'console.log(setsState.value)\nconst sets = ref([])']],
   '跑得起来'],

  ['M2 模板里用回**没有 binding** 的裸 `s.`（就是本检查当天抓到的那条：整屏白掉）',
   'src/views/EvalView.vue',
   // ⚠️ 锚点带上前后文（`{{ repS.judged }}` 全文件出现两次 ⇒ 单点锚过不了预检）
   [['可判的只有 {{ repS.judged }} 条', '可判的只有 {{ s.judged }} 条']],
   '跑得起来'],

  ['M3 载荷取错键（`d.sets` → `d.set_list` ⇒ 全屏停在空态，而**不报错**）',
   'src/views/EvalView.vue',
   [['Array.isArray(d.sets) ? d.sets : []', 'Array.isArray(d.set_list) ? d.set_list : []']],
   '真有**加载后**的内容'],

  ['M4 本检查自己取错导出（`mod.default` 取成不存在的键 ⇒ ⛔ 不能静默当成"组件拿到了"）',
   'checks/eval_render_smoke_check.js',
   // ⚠️ 锚点必须**跨到下一行**（单行锚点在这条变异自己的文本里也出现一次 ⇒ 命中 2 处）
   [['const Comp = mod.default\n  assert(typeof Comp', 'const Comp = mod.defaultX\n  assert(typeof Comp']],
   'SSR 产物导出的是一个组件'],

  /* 🆕 ⑤ 那三条变异（批 14c-2）。⚠️ 它们改的**都不是"坏掉"**，是那三件**看起来更顺眼**的事。 */
  ['M5 三态塌成两态：『没记录』兜成『没有勾』（把"当时不知道"读成"当时没勾"）',
   'src/views/EvalView.vue',
   [["if (v === null || v === undefined) return { k: 'unknown', t: '没记录（这次回放没留下这一项）' }",
     "if (v === null || v === undefined) return { k: 'none', t: '没有勾' }"]],
   '时间线真的渲出来了'],

  ['M6 空表两种含义塌成一种：**一条都没跑完**也说「跑过的条目都没用到上传技能」'
   + '（这是句会被读成结论的话，而它是假的）',
   'src/views/EvalView.vue',
   [["  if (!t.done_items) return { k: 'unknown', t: '还没跑出条目' }\n", '']],
   '时间线真的渲出来了'],

  ['M7 界面自己 `reverse()` 一遍（时间线成了倒序 ⇒ 从右往左读，"改动前后"整个反了）',
   'src/views/EvalView.vue',
   /* ⚠️ 2026-10-21 主从布局改造后 `v-for` 带上了下标 `idx`（默认窗口用它判断显示与否）
      —— 锚点跟着改，⛔ 不是把这条变异删掉。 */
   [['v-for="(t, idx) in tlMerged"', 'v-for="(t, idx) in tlMerged.slice().reverse()"']],
   '时间线真的渲出来了'],

  /* 🆕 V12 那两条（批 14b）。🔴 它们改的**都不是"坏掉"**：改完这一屏
     **不报错、不缺内容、h2 照旧**，只是那条线**在撒谎** —— 与 M7 同一类假绿。 */
  ['V12 归并退化成"回放全在前、变更全排尾"（"跑完才改的" —— 与事实相反，而**不报错**）',
   'src/views/EvalView.vue',
   [['    else takeA = _tie(a[i]) <= _tie(b[j])', '    else takeA = true']],
   '按时刻插在两次回放之间'],

  ['V12b 回放序号取**合并后**的位置（⛔ 不是"第几次回放"）⇒ 序号跳号、对比按钮指向错的那一条',
   'src/views/EvalView.vue',
   [["out.push(Object.assign({ _k: 'run', _i: i }, run))",
     "out.push(Object.assign({ _k: 'run', _i: out.length }, run))"]],
   '按时刻插在两次回放之间'],

  /* 🆕 人工评分（2026-10-21）。⚠️ 改完**页面照样渲染、按钮照样在**，
     只是"这条评过了没有"再也看不出来 —— 与 M7 同一类假绿。 */
  ['M8 已选中的评分档不再标出来（三颗按钮长得一样 ⇒ 人看不出这条评过没有，而页面不报错）',
   'src/views/EvalView.vue',
   [["class: ['ev-rate-b', s.rating === o.v ? 'on' : '']",
     "class: ['ev-rate-b', '']"]],
   'ev-rate-b on'],

  /* 🆕 删除回放（2026-10-21）。改完**页面照样渲染、按钮照样在**，只是那颗按钮
     在跑着的回放上也能点、悬停还说「删除这次回放」—— 用户点下去才撞 409。 */
  ['M9 进行中的回放也能删（`isRunning` 恒假 ⇒ 按钮不灰、说明还写成可以删）',
   'src/views/EvalView.vue',
   [['function isRunning(r) { return r.status === \'running\' }',
     'function isRunning(r) { return false }']],
   '进行中的回放不能删'],
]
