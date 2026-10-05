#!/usr/bin/env node
/* 🆕 2026-10-02：**真跑一次**左栏配置面板（`AgentConfigPanel.vue`）的渲染 ——
 * 本仓第二条"这段代码跑得起来吗"的检查（其余十二份全是**静态**结构核对）。
 *
 * ## 为什么需要它（不是"再加一道保险"，是补一个已知的洞）
 *
 * 2026-10-02「方案」批上线**当天**，用户报障「看不到左边的提示词等信息了」——
 * 真身：`stores/app.js::loadAgentConfig` 把后端那份目录**整块透传**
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
 * 🔴🔴 **顶层键必须是蛇形**（`skill_ids` / `unknown_ids` / `max_ids`）——
 * 这正是那次事故的输入端；改成驼峰的话，本检查对"透传 vs 翻译"**再也分辨不出来**
 * （两种写法都能过），就退化成一条永远绿的摆设。
 * 🔄 S3′：目录从 `scenarios` + `flow` 两块并成一个 `skills`；**这一段的形状没变**
 * （顶层键照样得是蛇形），只是那个键名跟着改了。
 * `items` 里放**三条**，覆盖两种引用形态 + 两种驱动模式：工具齐全的方案、
 * 有个**没装配**的外部工具的方案、以及一条**流程**（`drive_mode: 'staged'`）。
 * 🔴 第三条是 S3′ 必须加的：没有它，单选那半边（`stagedSkills` 那一支）在渲染里
 * **一次都不会走**，而它恰恰是并表之后新接上的那一支。 */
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
  // 🆕 批 9：输入上限（分组 6 的第三个旋钮）。⚠️ 这四个键**必须写全**（同上面几组）：
  // 少了它们，store 回落初值 `0`、滑块 `:max="undefined"` ⇒ 渲染出来的那句会变成
  // 「最多 0 token 进模型」，而检查**照样绿**（它只判"渲染没抛"）—— 那就是把事故现场
  // 摆成了一个不会出事的场景。
  context_input_max: 48000,
  context_input_max_is_default: true,
  context_input_max_min: 16000,
  context_input_max_max: 1000000,
  // 🔄 S3′：方案与流程并成**一块**（`skills`），线上仍是**一个列表**。
  skills: {
    skill_ids: ['data_qa', 'flow_daily_brief', 'contract_review'],
    unknown_ids: ['retired_one'],
    max_ids: 3,
    // 🆕 S5′b：上传那批的**独立配额** —— 本检查要能分辨"接住了"与"漏了"，
    // 漏了的话 store 里是 `undefined`，而组件拿它算 `atUploadedCap` ⇒ 恒 `false`
    // ⇒ 上限**永远不生效**（点第 5 条也发得出去、服务端 400 打回整单）。
    // 🔴 这个 **3** 是**刻意**与前端那个回落值对不上的（`stores/app.js` 里是 **5**，
    // 2026-10-05 上游从 3 抬到 5）⇒ 下面那条 `=== 3` 于是同时证明了两件事：
    // 载荷**接住了**、且用的**不是**初值。⛔ 别"顺手对齐"成 5 —— 一对齐，这一条
    // 就再也分不出"读了载荷"与"读不到就吃初值"（两种都恰好是 5，而后者是静默的）。
    max_uploaded_ids: 3,
    items: [
      { id: 'data_qa', name: '数据问答与解读', description: '取数前先看表结构。', version: '1.0.0',
        enabled: true, usable: true, blocked_by: [], requires_modules: ['nl2sql'], params: '',
        drive_mode: 'prompt', source: 'platform',
        tools: [{ name: 'schema_describe', available: true, blocked_by: null },
                { name: 'sql_query', available: true, blocked_by: null }] },
      { id: 'site_briefing', name: '站点公告简报', description: '按站点汇总最新公告。', version: '1.0.0',
        enabled: false, usable: false, blocked_by: ['tool_gone'], requires_modules: ['crawl'], params: '',
        drive_mode: 'prompt', source: 'platform',
        tools: [{ name: 'sources_list', available: true, blocked_by: null },
                { name: 'mcp__crawl__article_parse__extract', available: false,
                  blocked_by: 'tool_not_mounted' }] },
      // 🆕 S5′b：**第四条** —— 来源是 `uploaded`、而 `drive_mode` **也是 `prompt`**。
      //    🔴 这一条是"两批必须分开渲染"的唯一现场：少了它，`uploadedSkills` 那一支
      //    在整个检查里**一次都不会被执行**，"上传那条被画成了内置方案"这件事
      //    在这里分辨不出来（而那正是本批最贵的一个静默）。
      { id: 'contract_review', name: '合同审查', description: '逐条核对合同要点。', version: '2.1.0',
        enabled: true, usable: true, blocked_by: [], requires_modules: [],
        drive_mode: 'prompt', source: 'uploaded', params: '', tools: [] },
      // 🔴 这一条是 S3′ 必须加的（见上面那段）：`drive_mode: 'staged'` ⇒ 它走
      //    **单选**那一支（`stagedSkills`），界面上是 radio 而不是复选框。
      //    ⛔ 别因为"渲染冒烟只要不抛就行"就把它删了 —— 删了之后并表新接的那一支
      //    在整个检查里**一次都不会被执行**。
      { id: 'flow_daily_brief', name: '每日简报流程', description: '按站点逐条汇总。', version: '1.0.0',
        enabled: true, usable: true, blocked_by: [], requires_modules: ['crawl'],
        drive_mode: 'staged', source: 'platform',
        steps: [{ id: 's1', summary: '拉站点列表', on_fail: 'abort', next_if: [],
                  tools: [{ name: 'sources_list', available: true, blocked_by: null }] }] },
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
  const sc = (store.agentCfg && store.agentCfg.skills) || {}
  assert(loadErr === null
    && store.agentCfg.loaded === true
    && Array.isArray(sc.skillIds) && sc.skillIds.length === 3
    && sc.skillIds[0] === 'data_qa' && sc.skillIds[1] === 'flow_daily_brief'
    && sc.skillIds[2] === 'contract_review'
    && Array.isArray(sc.unknownIds) && sc.unknownIds[0] === 'retired_one'
    && sc.maxIds === 3 && sc.maxUploadedIds === 3
    && Array.isArray(sc.items) && sc.items.length === 4,
    '② 🔴 载荷经 `loadAgentConfig` 落进 store 后**顶层键是驼峰**'
    + '（`skillIds` / `unknownIds` / `maxIds` / `maxUploadedIds` / `items`）—— '
    + '**透传蛇形**的话这里四个全是 `undefined`，而组件下一句就读它们（= 那次左栏整块空白）'
    + '⚠️ `skillIds` 判的是**两条都在、且顺序与载荷一致**：并表之后线上是**一个列表**，'
    + '把流程那条丢了（或只回吐方案那批）正是这次改动最容易出的错，而它**不抛异常**'
    + `（实得 loaded=${store.agentCfg && store.agentCfg.loaded}，`
    + `skillIds=${JSON.stringify(sc.skillIds)}，unknownIds=${JSON.stringify(sc.unknownIds)}，`
    + `maxIds=${JSON.stringify(sc.maxIds)}，maxUploadedIds=${JSON.stringify(sc.maxUploadedIds)}，`
    + `items=${Array.isArray(sc.items) ? sc.items.length : sc.items}`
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
  const need = ['cfg-grp', '数据问答与解读', '站点公告简报', 'retired_one',
                '每日简报流程',
                /* 🆕 S5′c：**上传那一段自己的容器 + 它那一条的名字**。
                   只断"名字在不在"是不够的 —— `uploadedSkills` 那一支不渲染时，
                   `合同审查` 会**落进方案那批**照旧出现（它的 `drive_mode` 也是 prompt）
                   ⇒ 名字在、错也在。容器类是"那一段真的被单独画出来了"的凭据。 */
                'cfg-skillsec', '合同审查']
  const missing = need.filter(s => !html.includes(s))
  /* 🔄 S3′：流程那半边必须被画成**单选**（`name="agent-skills-flow"`）。
     ⚠️ 判据是**数出现次数 ≥ 2**，⛔ 不是"HTML 里有没有这个串"：那两个 radio 里
     只要**还剩一个**带 `name`，`includes` 就照样绿 —— 而剩下一个 radio 是
     **不成组**的，用户能同时点亮两条（后端按 `drive_mode` 数出两条 staged ⇒ 整单 400，
     而屏幕上看起来根本不可能违反它 —— 最贵的一种报错）。⇒ 变异 M5 打的就是这条。 */
  const radioGroups = (html.match(/name="agent-skills-flow"/g) || []).length
  /* 🆕 S5′c：「上传」这个标记**只能出现在上传那一条行上**（数出现次数 == 1）。
     ⚠️ 判据是**次数**，⛔ 不是"有没有这个串"：给每一条方案也挂上它（或者干脆撤掉
     上传那一段、让它落回方案批里）时，`includes` 照样绿 —— 而那时这个标记
     **一个字的信息量都没有了**（它存在的全部意义就是"这一条与旁边那些不一样"：
     内置的正文整段注入，上传的**只挂名片**，模型要自己去取）。 */
  const srcBadges = (html.match(/cfg-src/g) || []).length
  assert(html.length >= 500 && missing.length === 0 && radioGroups >= 2 && srcBadges === 1,
    '④ 🔴 渲染出来的 HTML 里真有这一屏的内容（七个 `cfg-grp` 分组 + **载荷里那四条技能的名字**'
    + ' + 被撤下那条的 id + 流程那半边**两个** radio 都带分组名'
    + ' + 上传那一段的容器 `cfg-skillsec` 与它那条的名字 + 「上传」标记**只出现一次**）'
    + '—— 少了这条，"渲染成功"可能就是**一个空字符串**（阳性对照）'
    + `（实得 ${html.length} 字符，缺 ${JSON.stringify(missing)}，`
    + `单选分组名出现 ${radioGroups} 次，上传标记出现 ${srcBadges} 次）`)

  /* ⑤ 🆕 批 9：**输入上限**（分组 6 的第三个旋钮）真的走到了屏幕上。
     🔴 两层都要判，少一层这条就退化成一个摆设：
       · **store 那一层** —— 载荷的蛇形键 `context_input_max` 要落进 `agentCfg.contextInputMax`
         （⛔ 不是 `context_input_max`：这个工程的前端**一律读驼峰**，透传的话这里是 `undefined`，
         而屏幕上会显示「最多 0 token 进模型」—— 与"这个空间真配了 0"长得一模一样）；
       · **渲染那一层** —— 屏幕上那个数字必须是**载荷里那个数**（`48000`）：本仓反复记过
         「值接上了 ≠ **这一屏会去取它**」，只看 store 的话，模板里写死一个字面量照样全绿。
     🔄 **2026-10-05 去掉的第三层**：原先还判 `html.includes('输入上限目前')` ——
     那是「跟随平台默认」那句状态提示（`followDefaults` 拼的）。用户当天说
     「文字信息可以去掉」并**逐字引了那句** ⇒ 提示与那个 computed 一起撤了
     ⇒ 这一格**没有可判的东西了**（⛔ 别留成恒假的空断言，也别换个近义词糊上去：
     判据指向一段**故意的空缺**就是把闸门变成装饰）。
     ⚠️ 顺带说清**没丢的东西**：上面第二层（屏幕上那个数）本来就**比原来那层更强** ——
     它判的是"载荷里那个数真的渲染出来了"，而原来那层只判"有没有提到这一项的名字"。 */
  const imStore = store.agentCfg && store.agentCfg.contextInputMax
  assert(imStore === 48000 && html.includes('最多 48000 token 进模型'),
    '⑤ 🔴 输入上限（`context_input_max`）从载荷一路走到屏幕上'
    + '（store 是驼峰 `contextInputMax` + 那一行显示的是载荷里那个数）'
    + `（实得 store=${JSON.stringify(imStore)}，`
    + `屏幕上那句话 ${html.includes('最多 48000 token 进模型') ? '有' : '没有'}）`)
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
 * 六条变异对上面四条断言，一条一坑。⚠️ 它们都**不是"改坏功能"**，是**改出白屏/空屏**：
 * M1 复刻 2026-10-02 那次线上事故（蛇形没翻译 ⇒ 渲染抛 ⇒ 左栏空白）；
 * M1b 并表之后**只认方案那半边**（流程那条 id 静默消失，而**不抛**）；
 * M2 把模板写坏（构建就该拦住它）；M3 让 setup 里那句 computed 撞 undefined；
 * M4 本检查自己取错导出（⛔ 不能静默当成"组件拿到了"）；
 * M5 流程那半边少一个 radio 带 `name`（两个 radio 不成组 ⇒ 能同时点亮两条）。
 */
const MUTATIONS = [
  ['M1 🔴 复刻线上事故：`unknownIds` 不翻译蛇形（读 `d.skills.unknownIds` ⇒ undefined）',
   'src/stores/app.js',
   [['unknownIds: d.skills.unknown_ids || [],', 'unknownIds: d.skills.unknownIds,']],
   '载荷经 `loadAgentConfig` 落进 store 后'],

  /* 🔄 S3′ 新补的一条：`skill_ids` 这条**并表之后的回吐**。
     ⚠️ 与 M1 打**同一条断言**，但破的是**另一件事**：M1 破"顶层键没翻译"，
     这条破"并表之后只认了方案那半边" —— 流程那一条 id 静默从列表里消失，
     界面上表现为"流程没选上"，而**不抛异常**（`.includes` 对 undefined 不炸）。 */
  ['M1b 🔴 并表只认方案那半边（`skillIds` 只取 `scenario_ids` ⇒ 流程那条 id 静默消失）',
   'src/stores/app.js',
   [['skillIds: d.skills.skill_ids || [],', 'skillIds: (d.skills.scenario_ids || []),']],
   '载荷经 `loadAgentConfig` 落进 store 后'],

  ['M2 模板写坏（未闭合的属性引号 ⇒ 构建就该拦住，⛔ 不是等用户打开页面白屏）',
   'src/components/AgentConfigPanel.vue',
   [['技能<span class="cfg-n">', '技能<span class="cfg-n>']],
   '能把左栏面板（组件 + store）打成一个 Node 可 import 的 ESM'],

  ['M3 setup 里那句 computed 撞 undefined（`skillOnCount` 读一个不存在的键 ⇒ 整个组件渲染失败）',
   'src/components/AgentConfigPanel.vue',
   [['app.agentCfg.skills.skillIds.length)\n',
     'app.agentCfg.skills.nopeIds.length)\n']],
   '面板的 `setup()` 与模板渲染**跑得起来**'],

  /* 🔄 S3′ 新补：**流程那半边在界面上必须是单选**（同 `step2b` ④d 守的那条形态，
     这里守的是"**渲染出来的**是单选"—— 静态断言只看源码，看不到实际画出了什么）。
     ⚠️ 变异把它改成复选框的形态（丢掉 `name`）⇒ 阳性对照里那格找不到 ⇒ 红。
     ⛔ 后果不是"不好看"：用户点第二条流程时后端按 `drive_mode` 数出两条 staged ⇒ **整单 400**，
     而屏幕上看起来根本不可能违反它（最贵的一种报错）。 */
  /* 🆕 S5′c：上传那一段**整段没渲染** ⇒ 那些行落回方案那批（`drive_mode` 也是 prompt）
     ⇒ 名字照旧在、只是**没有任何一处说得出它们与内置的不一样**。这正是本批要防的
     那个静默：上传的正文要模型自己去取，画成内置的就等于告诉管理员"模型已经读过它了"。 */
  ['M6 🔴 上传那一段整段没渲染（`uploadedSkills` 恒空 ⇒ 它落回方案批里）',
   'src/components/AgentConfigPanel.vue',
   [['  () => app.agentCfg.skills.items.filter(s => s.source === \'uploaded\'))',
     '  () => [])']],
   '渲染出来的 HTML 里真有这一屏的内容'],

  ['M5 🔴 流程那条丢了单选分组名（少一个 radio 带 `name` ⇒ 两个 radio 不成组，'
   + '能同时点亮两条，而只存得下一条）',
   'src/components/AgentConfigPanel.vue',
   [['<input type="radio" name="agent-skills-flow" :checked="stagedOnId === f.id"',
     '<input type="radio" :checked="stagedOnId === f.id"']],
   '渲染出来的 HTML 里真有这一屏的内容'],

  ['M4 本检查自己取错导出（`mod.Comp` 取成不存在的键 ⇒ ⛔ 不能静默当成"组件拿到了"）',
   'checks/agentconfig_render_smoke_check.js',
   // ⚠️ 锚点必须**跨到下一行**（单行锚点在这条变异自己的文本里也出现一次 ⇒ 命中 2 处）
   [['const Comp = mod.Comp\n  assert(typeof Comp', 'const Comp = mod.Compx\n  assert(typeof Comp']],
   'SSR 产物导出的是一个组件'],

  /* 🆕 批 9：`context_input_max` 这条**在 `loadAgentConfig` 里读错键的方向**
     （载荷是**蛇形**，这里去读驼峰 ⇒ `undefined` ⇒ `agentCfg.contextInputMax` 落回初值 `0`）。
     ⚠️ 症状是"屏幕上一个数字"，⛔ 不是白屏 ⇒ 这一条**不会让任何别的闸门红**：
     build 全绿、结构断言只看源码、SSR 也照常渲染 —— 只是那一行写着
     「最多 0 token 进模型」，而它看着像"这个空间确实配了 0"
     （旁边那句"跟随平台默认"还照样挂着，因为 `_is_default` 走的是**另一行**）。
     🔴 所以本变异打的是 ⑤ 那条**三层**断言：store 那一层先红，屏幕那一层也红。 */
  ['M7 🔴 输入上限读到别处去了（读驼峰键 ⇒ `undefined` ⇒ 屏幕上写着「最多 0 token 进模型」）',
   'src/stores/app.js',
   [["contextInputMax: typeof d.context_input_max === 'number' ? d.context_input_max : agentCfg.value.contextInputMax,",
     'contextInputMax: d.contextInputMax,']],
   '输入上限（`context_input_max`）从载荷一路走到屏幕上'],
]
