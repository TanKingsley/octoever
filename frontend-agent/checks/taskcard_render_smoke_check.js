#!/usr/bin/env node
/* 🆕 2026-10-04（平台化批 11 收尾 · V3）：**真跑一次** `TaskCard` 的**待决（HITL）区块** ——
 * 本仓第四条"这段代码跑得起来吗"的检查，也是**第一条带载荷渲染**的：`toolsview` 那条渲空态，
 * `agentconfig` 那条灌 `/agent/config`，本条给它一份**带 `pending_decisions` 的 task**。
 *
 * ## 为什么需要它
 *
 * 批 11 V3 在待决卡里加了一段**「为什么轮到你来批」**（`<div v-if="d.reason" class="tk-dim">`
 * + `<template v-if="d.reason_code">政策拦截 · </template>{{ d.reason }}`）。
 * 那一刻 `run_all` 的 1036 条结构断言**全绿**、变异**全红**、build **全绿** ——
 * 而它们**没有一条在执行渲染**（断的是"源码里有没有这一段"，白屏/空屏时那一段**全都在**）。
 *
 * 🔴 这一段与前三条烟测的已知事故**同族但多一层**：它的两个判据都是 `v-if`，
 *    ⇒ **空态下压根不渲染** ⇒ 空态烟测（照 `toolsview` 那样写）会**全绿**，
 *    而那正是它要防的东西。所以本条**必须灌载荷** —— 这条不是风格选择。
 *     （先例：`eval_render_smoke_check.js` 里 ④⑤ 两张卡也是 `v-if` 挂着的，
 *       它按空态先渲了一遍，**全绿**，是灌了载荷才当场红的。）
 *
 * ## 它做什么（三步，全在 `os.tmpdir()` 里，⛔ 不落进仓库）
 *
 * 1. `vite build --ssr src/components/TaskCard.vue` ⇒ 一个 Node 能 `import()` 的 ESM；
 * 2. `createSSRApp` + `h(Comp, { task })` + `renderToString` —— 真执行 setup 与渲染函数；
 * 3. 两条待决：**A 带政策理由**（阳性）+ **B 不带**（阴性对照）。
 *
 * ## 🔴 阴性对照是这份检查存在的一半理由
 *
 * 「空串是正常取值」（工具自带的确认没有政策原因）是这段代码写进注释里的**设计决定**：
 * 没有理由时那一段**整个不渲染**、⛔ 不是显示一句编出来的理由。
 * ⇒ 只判"有理由时渲染出来了"证明不了这件事 —— 把 `v-if` 去掉（`v-if="true"`）或把
 *   前缀改成无条件，**阳性那边一模一样绿**。所以 ④ 单独切出 B 那一格来判"这里什么都没有"。
 *
 * ⚠️ 它**不替代**结构断言（选择器/取值/观感照旧靠 `taskcard_*` 那两份）；
 *    也⛔ 不测交互（`onMounted` 在 SSR 下不跑；点「批准」那条路走的是 HTTP，不在这层）。
 * ⚠️ `checks/` 必须保持"**只读仓库文件**"（`ci.yml` 那条 dist 一致性闸门依赖它）⇒
 *    临时产物一律写 `os.tmpdir()`，收尾 `rmSync`。
 * ⚠️ 收尾纪律同其余检查：**不 `process.exit(1)`**（管道下会丢尾部输出）、
 *    意料之外的形状**报红不抛异常**（一抛就没有 ✗ 行，变异装置判它"没红"）。
 */

const fs = require('fs')
const os = require('os')
const path = require('path')
const { spawnSync } = require('child_process')
const { pathToFileURL } = require('url')

const ROOT = path.join(__dirname, '..')          // frontend-agent/
const ENTRY = 'src/components/TaskCard.vue'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是临时目录/构建产物没取到就往下用）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

/* ── 载荷：两条待决，一条带政策理由、一条不带 ──────────────────────────────────
 * ⚠️ 理由串取**整串**并逐字比对（`false-green-test-traps` 第 25 条：只判一个短子串会
 *    取到**邻居**）。⚠️ 里面**别掺**下面要判的前缀词「政策拦截」，否则 ④ 的阴性对照
 *    会被它自己那份载荷污染。 */
const POLICY_REASON = '目标地址指向内网（10.0.0.1/8），已按政策拦下'
/* 🆕 第三条：**有理由、但没有政策码** —— 它守的是「「政策拦截」这个标签只在真是政策拦截时才出现」。
 * ⚠️ 这一格是第一版**漏掉**的，而漏掉的后果是当场现形的：M4（把前缀的 `v-if` 去掉）
 *    对这一格以外的形状**根本不可见** —— 因为外层 `v-if="d.reason"` 已经把空的那些挡住了
 *    ⇒ 那条变异是**空操作**，装置判它"没红"。加了这一格它才有意义。 */
const TOOL_REASON = '这一步是工具自带的确认（高风险写操作）'
const TASK = {
  id: 'task00000001',
  status: 'completed',            // ⚠️ 取值不重要，本条只看 HITL 区块；⛔ 别改成让它多渲染别的区
  question: '测试用问题',
  resume_count: 0,
  pending_decisions: [
    { id: 'dec00000001', tool: 'mcp__srv__fetch', args: { url: 'http://10.0.0.1/' },
      reason_code: 'ssrf_internal', reason: POLICY_REASON },
    { id: 'dec00000002', tool: 'builtin__write_thing', args: { x: 1 },
      reason_code: '', reason: '' },
    { id: 'dec00000003', tool: 'builtin__other_thing', args: { y: 2 },
      reason_code: '', reason: TOOL_REASON },
    /* 🆕 2026-11-06：**真会产出文件**的那一类，且本轮已经批过一份。
       ⚠️ 前三条都不是导出工具 ⇒ 它们**同时**是这一格的阴性对照
       （没有文件可产出时那行必须整个不渲染，见 ⑥ 后半段）。 */
    { id: 'dec00000004', tool: 'file_export',
      args: { title: '西湖区反诈周报', format: 'docx' },
      reason_code: '', reason: '', prior_approved: 1 },
  ],
}

/* ── ① 构建 ─────────────────────────────────────────────────────────────────── */
const VITE = path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-tk-smoke-'))
const build = fs.existsSync(VITE)
  ? spawnSync(process.execPath, [VITE, 'build', '--ssr', ENTRY,
    '--outDir', tmp, '--emptyOutDir', '--logLevel', 'error'], { cwd: ROOT, encoding: 'utf8' })
  : null
const outDir = path.join(tmp, 'js')
const bundles = fs.existsSync(outDir)
  ? fs.readdirSync(outDir).filter(f => f.endsWith('.js')) : []
assert(!!build && build.status === 0 && bundles.length === 1,
  '① `vite build --ssr` 能把 `TaskCard.vue` 打成一个 Node 可 import 的 ESM —— '
  + '语法错 / 模板编译错 / 引错模块在这里就红（⛔ 不是等用户打开页面才发现）'
  + `（实得退出码 ${build ? build.status : '没跑'}，产物 ${JSON.stringify(bundles)}`
  + `${build && build.status !== 0 ? '，stderr：' + String(build.stderr || '').split('\n').slice(0, 3).join(' / ') : ''}）`)

/* ── ② 真跑 setup + 渲染（灌载荷）───────────────────────────────────────────── */
async function main() {
  if (!build || build.status !== 0 || bundles.length !== 1) {
    // ⛔ 不抛：报难看的红，让"构建失败"在 ✗ 行里看得见（其余两条记红、⛔ 不记"跳过"）
    assert(false, '② 🔴 待决区块的 `setup()` 与模板渲染**跑得起来** —— 上一条没构建成功，这条**没法判**（记红）')
    assert(false, '③ 🔴 带政策理由的那条待决**逐字**渲染出闸门原文 —— 同上，没法判（记红）')
    assert(false, '④ 🔴 不带理由的那条待决**不渲染**这一段 —— 同上，没法判（记红）')
    return
  }
  fs.writeFileSync(path.join(outDir, 'package.json'), '{"type":"module"}')
  /* 🔴 `vue` / `pinia` 在 SSR 产物里是**外部依赖** ⇒ 临时目录下要能解析到它们。
     ⚠️ **必须在 build 之后**：`--emptyOutDir` 会清空 `tmp/`，先建的软链会被删掉。 */
  try { fs.symlinkSync(path.join(ROOT, 'node_modules'), path.join(tmp, 'node_modules'), 'dir') }
  catch (e) { /* 建不出来时下面 import 会以"检查自己抛了"的形式报红，⛔ 不吞成绿 */ }

  const mod = await import(pathToFileURL(path.join(outDir, bundles[0])).href)
  const Comp = mod.default
  const { createSSRApp, h } = await import('vue')
  const { renderToString } = await import('vue/server-renderer')
  const { createPinia } = await import('pinia')
  let html = ''
  let err = null
  try {
    const app = createSSRApp({ render: () => h(Comp, { task: TASK }) })
    app.use(createPinia())
    html = await renderToString(app)
  } catch (e) { err = e }
  assert(err === null,
    '② 🔴 待决区块的 `setup()` 与模板渲染**跑得起来** —— 跑不起来就是**整块白/整个气泡没了**，'
    + '而 build / 结构断言 / 变异**全都不会红**（它们不执行这段代码）'
    + `（实得：${err ? err.constructor.name + ': ' + err.message : '没抛'}）`)

  /* ── 切出两条待决各自的 HTML ────────────────────────────────────────────────
   * `class="tk-hitl"` 逐字切：`class="tk-hitl-head"` **不匹配**它（后面跟的是 `-`）。
   * ⇒ `parts[1]` = 第一条待决那一格、`parts[2]` = 第二条那一格起（到结尾）。 */
  const parts = html.split('class="tk-hitl"')
  assert(parts.length === 5,
    '③ 前置：四条待决**各渲染出一个 `.tk-hitl` 格**（切片要能切出 4 格，否则下面几条判的是别处）'
    + `（实得 ${parts.length - 1} 格）`)

  // ③ 阳性：带理由的那条，前缀与原文**逐字**都在
  const a = parts[1] || ''
  assert(a.includes('政策拦截 · ') && a.includes(POLICY_REASON),
    '③ 🔴 带政策理由的那条待决里，**「政策拦截 · 」前缀 + 闸门原文逐字**都渲染出来了 —— '
    + '这是这一版唯一的目的（用户问的是"为什么轮到我来批"）；'
    + '⚠️ 判的是**整串**，⛔ 不是"有没有那几个字"（那样子串会取到**邻居**，第 25 条）'
    + `（实得含前缀 ${a.includes('政策拦截 · ')}、含原文 ${a.includes(POLICY_REASON)}）`)

  /* ④ 阴性对照：**没有**理由的那条，这一段**整个不渲染**。
   * ⚠️ 只切到 `<pre class="tk-args">` 为止 —— 再往后是入参与按钮，别把别处的 `.tk-dim` 算进来。
   * 🔴 两种写坏的方式都要红：`v-if="d.reason"` 改成恒真 ⇒ 多一个**空**的 `.tk-dim`；
   *    前缀 `<template>` 去掉 `v-if` ⇒ 多一句**光秃秃的**「政策拦截 · 」。阳性那边两种都照绿。 */
  const bHead = (parts[2] || '').split('<pre class="tk-args">')[0]
  assert(!/class="tk-dim"/.test(bHead) && !bHead.includes('政策拦截'),
    '④ 🔴 不带理由的那条待决里**什么都没有**（既没有那个空的 `.tk-dim`，也没有半句'
    + '「政策拦截 · 」）—— 「空串 = 工具自带的确认没有政策原因」是这段代码写死的设计决定，'
    + '⛔ 不是显示一句编出来的理由；⚠️ 阳性那边去掉 `v-if` 照样绿，所以这条**必须单独判**'
    + `（实得空格 ${/class="tk-dim"/.test(bHead)}、含前缀 ${bHead.includes('政策拦截')}）`)

  /* ⑤ 标签**只在该出现时出现**：有理由但**没有政策码**的那条，理由照渲染、前缀⛔ 不许有。
   * 🔴 这一条是这份检查里**唯一**能证明 `reason_code` 真的在起作用的那一条 ——
   *    `reason_code` 是**机器判的**那一列（挂不挂「政策拦截」这个标签），
   *    `reason` 是**人看的**那一列。前缀要是不判码、无条件打出去，界面就把
   *    「工具自带的确认」也标成**政策拦截** —— 那是**撒谎**，而阳性那一格照样绿。 */
  const cHead = (parts[3] || '').split('<pre class="tk-args">')[0]
  assert(cHead.includes(TOOL_REASON) && !cHead.includes('政策拦截'),
    '⑤ 🔴 有理由但**没有政策码**的那条：理由照渲染，⛔ 但**不许挂「政策拦截」这个标签** —— '
    + '标签判的是 `reason_code`（机器判那一列），⛔ 不是"有没有理由"；'
    + '不判码就无条件打出去，界面会把「工具自带的确认」也标成政策拦截（**撒谎**），'
    + '而阳性那一格照样绿'
    + `（实得含理由 ${cHead.includes(TOOL_REASON)}、含前缀 ${cHead.includes('政策拦截')}）`)

  /* ⑥ 🆕 2026-11-06：**产出文件的待决卡要说清这一次会新增什么**。
   * 用户报障「问一次出两份」：模型先导一版、自查后又补一版，而两张卡都只写
   * `file_export` ⇒ 从卡面看不出第二次会再产生一份（平台刻意不覆盖）。
   * 🔴 两个判据缺一不可：**目标文件名逐字** + **这是第几份**。
   *    只说"会生成一份文件"等于没说；只说"第 2 份"又不知道是哪一份。 */
  const eHead = (parts[4] || '').split('<pre class="tk-args">')[0]
  assert(eHead.includes('将生成：') && eHead.includes('西湖区反诈周报.docx'),
    '⑥ 🔴 导出类待决卡**逐字**写出这次要生成的文件名（标题 + 扩展名）—— '
    + '只写工具名时用户分不清"再导一次"和"同一个文件又弹一次"'
    + `（实得含「将生成：」${eHead.includes('将生成：')}、`
    + `含文件名 ${eHead.includes('西湖区反诈周报.docx')}）`)
  assert(eHead.includes('本轮已生成 1 份') && eHead.includes('第 2 份'),
    '⑥ 🔴 本轮已经批过一份时，卡片明说「本轮已生成 1 份，这将是第 2 份」—— '
    + '这句话是用户在**点批准之前**唯一能看出"又要多一份"的地方'
    + `（实得含份数 ${eHead.includes('本轮已生成 1 份')}、`
    + `含序号 ${eHead.includes('第 2 份')}）`)

  /* ⑦ 阴性对照：**不产出文件**的三条待决⛔ 不许出现这一行。
   * 去掉那行的 `v-if`（或让 exportTarget 对认不出的工具编一个名字）⇒ 每张卡都多出
   * 一句编出来的后果，而 ⑥ 的阳性那格**一模一样绿** ⇒ 这条必须单独判。 */
  const nonExport = [parts[1] || '', parts[2] || '', parts[3] || '']
    .map(s => s.split('<pre class="tk-args">')[0])
  assert(nonExport.every(s => !s.includes('将生成')),
    '⑦ 🔴 不产出文件的待决里**没有任何一句「将生成」**—— 缺事实时不编后果；'
    + '⚠️ 阳性那格去掉 `v-if` 照样绿，所以这一条是唯一的反证'
    + `（实得 ${JSON.stringify(nonExport.map(s => s.includes('将生成')))}）`)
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

/* ── 变异（`node checks/mutate.js checks/taskcard_render_smoke_check.js`）────────
 * 四条变异对上面四条断言（② 那条由 main 的 catch 兜底，不单列）。
 * ⚠️ 它们都**不是"改坏功能"**，是**改出这一段静默地不出现 / 静默地撒谎**。 */
const MUTATIONS = [
  ['M1 待决格的 class 引号写坏（模板编译错 ⇒ 构建就该拦住它，⛔ 不是等用户打开页面）',
   'src/components/TaskCard.vue',
   [[':key="d.id" class="tk-hitl">', ':key="d.id" class="tk-hitl>']],
   '能把 `TaskCard.vue` 打成一个 Node 可 import 的 ESM'],

  ['M2 理由那一格改成写死一句（证明 ③ 真的在看渲染出来的 HTML，⛔ 不是"数空气"）',
   'src/components/TaskCard.vue',
   [['</template>{{ d.reason }}', '</template>（未提供理由）']],
   '闸门原文逐字'],

  ['M3 🔴 把 `v-if="d.reason"` 改成恒真（没有理由的那条也多出一个**空**的 `.tk-dim` —— '
   + '阳性那边一模一样绿，只有阴性对照看得见）',
   'src/components/TaskCard.vue',
   [['<div v-if="d.reason" class="tk-dim">', '<div v-if="true" class="tk-dim">']],
   '什么都没有'],

  ['M4 🔴 前缀 `<template v-if="d.reason_code">` 去掉 `v-if`（拿标签去判"有没有理由"而不是'
   + '判 `reason_code` ⇒ 「工具自带的确认」被标成**政策拦截** —— 撒谎，而阳性那格照绿）',
   'src/components/TaskCard.vue',
   [['<template v-if="d.reason_code">政策拦截 · </template>',
     '<template>政策拦截 · </template>']],
   '不许挂「政策拦截」这个标签'],

  // 🆕 2026-11-06 · 与 `taskcard_replayable_check.js` 的 M9/M10 是**两条不同的账**：
  //    那边判的是**源码形状**（有没有闸门 / 认不出时回不回空串），这边判的是
  //    **渲染出来的 HTML**（非导出工具那张卡上到底出现了没有）。⛔ 别合并。
  ['M5 🔴「将生成」那行去掉 v-if（不产出文件的三条待决也各多一句编出来的后果 —— '
   + '⑥ 的阳性那格照绿，只有阴性对照看得见）', 'src/components/TaskCard.vue',
   [['<div v-if="exportTarget(d)" class="tk-meta">', '<div class="tk-meta">']],
   '没有任何一句「将生成」'],

  ['M6 🔴「这将是第 N+1 份」写成「第 N 份」（已经导过一份时卡片谎报份数）',
   'src/components/TaskCard.vue',
   [['priorFiles(d) + 1', 'priorFiles(d)']],
   '这将是第 2 份'],
]
