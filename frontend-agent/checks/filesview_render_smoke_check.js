#!/usr/bin/env node
/* 🆕 2026-10-06：**真跑一次**「文件」屏（`FilesView.vue`）的渲染 ——
 * 本仓第五条"这段代码跑得起来吗"的检查（合计二十份 ⇒ 另**十五**份全是**静态**核对）。
 *
 * ## 为什么需要它（不是"再加一道保险"）
 *
 * 这一屏是**当天新加的**，`filesview_struct_check.js` 那 43 条断言**一条都不执行它** ——
 * 断的是"源码里有没有这一段"，而白屏时那一段**全都在**。本仓为此栽过**两次**：
 * `ToolsView`（`watch(totalPages, …)` 写在 `const totalPages` **之前** ⇒ TDZ ⇒ 整屏白页）、
 * `AgentConfigPanel`（后端给蛇形 `scenario_ids`、组件读驼峰 `scenarioIds` ⇒ computed 撞
 * `undefined` ⇒ **左栏整块空白**）。两次都是 build 绿、结构断言全绿、变异全红。
 *
 * 🔴 **并且它与 `conversationlist_struct_check.js` 那条"登记不做"的理由不同**：
 * 那份的组件数据来自它**自己的 `fetch`（在 `watch(open)` 里）**，SSR 下
 * `renderToString` 不等那个 `await` ⇒ 烟测只会渲出"读取中…"，等于把事故现场摆成
 * 一个不会出事的场景。**这一屏的 `await` 在 `onMounted` 里** —— 而 `eval_render_smoke`
 * 那套机巧（`onMounted` → `onServerPrefetch`）**正好就是**为这件事准备的 ⇒ 那份的理由
 * 在这里**不成立**，所以这一屏做了。
 *
 * ## 它做什么（四步，产物全在 `os.tmpdir()`，⛔ 不落进仓库）
 *
 * 1. 把 `src/` **整树复制**到 `os.tmpdir()`，在副本上做**两处**机械改动（见下），
 *    仓库里一个字节都不动（`ci.yml` 那条 dist 一致性闸门依赖 `checks/` 只读仓库文件）；
 * 2. `vite build --ssr` 把副本打成 Node 能 `import()` 的 ESM；
 * 3. 桩 `fetch` 回**真实形状**的载荷（键名照 `agent/attachments.py::list_for_user` 的
 *    `return` 逐字抄），`createSSRApp` + `renderToString` —— 这一步会**执行 setup() 与渲染函数**；
 * 4. **渲染三次、换三份载荷**（这一屏的全部价值就在这三态分不分得开）：
 *
 *    | 次 | 载荷 | 必须渲出 | ⛔ 不许渲出 |
 *    |---|---|---|---|
 *    | A | 2 份就绪 + 1 份失败，`truncated: true` | 文件名 / 大小 / 时间 / 会话号 / 解析字数 / **失败原因原文** / 「只显示了最近的 N 条」 | — |
 *    | B | `ok: false`（HTTP 仍 200，**服务端就是这么回的**） | 「读取失败」横幅 | 🔴 **「还没有文件」** |
 *    | C | `ok: true` 且空 | 「还没有文件」 | 「读取失败」 |
 *
 *    🔴 **B 与 C 必须成对**：只写 B 的话，「不出现"还没有文件"」可能只是因为那句话
 *    压根没写对（**恒真**）；C 就是它的阳性对照 —— 少了 C，B 是一条空断言。
 *    （`false-green-test-traps.md` 第 25 条：断言匹配到了**邻居**。）
 *
 * ## ⚠️ 那两处临时改动（本检查的全部机巧，⛔ 都不碰渲染逻辑）
 *
 * | 改 | 为什么 |
 * |---|---|
 * | `import { … onMounted … }` → `onServerPrefetch` | SSR **不跑** `onMounted` |
 * | `onMounted(load)` → `onServerPrefetch(load)` | 不改的话渲出来**永远是"正在读取文件…"**，而白屏炸的是**灌了载荷之后**那一版 |
 *
 * 🔴 **两处替换必须逐处核对命中**（`replace` 悄悄没中 ⇒ 烟测退化成"加载态全绿"，
 * 而那正是它要防的东西）⇒ ① 那条断言就是干这个的。
 *
 * ⚠️ 它**不替代**结构断言：观感、取值、选择器照旧靠 `filesview_struct_check.js`；
 * 这条只补 **"能不能起来、三态分不分得开"** 这一层。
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

/* ── 桩 `fetch` 的载荷：`GET /api/v1/agent/attachments` 的**真实形状** ────────────
 * 🔴 每个键都照 `agent/attachments.py::list_for_user` 的 `return` 逐字抄（键名**蛇形**），
 *    ⛔ 别图省事只写"看起来像"的：烟测抓的就是"形状对不上"这一类
 *    （2026-10-02 那次左栏空白，根因正是后端给蛇形、前端读驼峰）。
 * ⚠️ `_row_dict(r)` 的形状里**没有** `conversation_id` —— 它是 `list_for_user` 自己
 *    在每条上补的（`load()` 那条路**没有**这个键）。这里照**文件板块**那条路摆。 */
const A_LIST = {
  attachments: [
    { id: 'att_1', filename: '年度报告.pdf', ext: 'pdf', size_bytes: 20480, text_chars: 12345,
      kind: 'full', status: 'ready', error: '',
      created_at: '2026-10-06T09:30:00', conversation_id: 'conv_a1b2c3' },
    /* 🔴 这一条是**载荷的要点**：`status: 'failed'` 的那份服务端**有行**
       ⇒ 必须列出来、且把 `error` 那句原文带上。删掉它，下面 ⑤ 立刻变空断言。 */
    { id: 'att_2', filename: '扫描件.jpg', ext: 'jpg', size_bytes: 921600, text_chars: 0,
      kind: 'none', status: 'failed', error: '扫描件读不出文字',
      created_at: '2026-10-06T08:00:00', conversation_id: 'conv_d4e5f6' },
    { id: 'att_3', filename: '结果.docx', ext: 'docx', size_bytes: 5120, text_chars: 800,
      kind: 'full', status: 'ready', error: '',
      created_at: '2026-10-05T20:00:00', conversation_id: 'conv_a1b2c3' },
  ],
  count: 3, limit: 200, truncated: true, ok: true,
}
/*: 🔴 `ok: false` 时**服务端照样回 200**（`list_for_user` 是 fail-quiet，不是 fail-closed）
    ⇒ 桩里也必须回 200，⛔ 别改成 500：那样测的是"网络错了会怎样"，
    而真身是"网络**没错**、但这一层明确说了读不到"。 */
const B_LIST = { attachments: [], count: 0, limit: 200, truncated: false, ok: false }
const C_LIST = { attachments: [], count: 0, limit: 200, truncated: false, ok: true }

const EP = '/api/v1/agent/attachments'

/* ── ① 临时副本 + 两处机械改动 ─────────────────────────────────────────────── */
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-fv-smoke-'))
/* 收尾清临时目录 —— 同 `eval_render_smoke` / `toolsview_render_smoke` 的收法：
   `src/` 整树副本 + 一份 vite 产物，不清的话**跑一次变异就漏 14 份**（14 条变异各跑一遍）。
   ⚠️ 清不掉**不算红**（临时目录的属主/权限问题不该让这一屏的检查失败）。 */
function cleanup() {
  try { fs.rmSync(tmp, { recursive: true, force: true }) } catch (e) { /* 清不掉不算红 */ }
}
const patched = { importline: false, prefetch: false }
let copyErr = null
try {
  fs.cpSync(path.join(ROOT, 'src'), path.join(tmp, 'src'), { recursive: true })
  const V = path.join(tmp, 'src', 'views', 'FilesView.vue')
  let t = fs.readFileSync(V, 'utf8')
  const swap = (from, to, key) => {
    if (!t.includes(from)) return
    t = t.replace(from, to)
    patched[key] = true
  }
  /* 🔴 这一处判的是「那条 `from 'vue'` 的 import 里**有** `onMounted` 并把它换掉」——
     ⛔ 别写成逐字整行（原先是 `import { ref, onMounted } from 'vue'`）：2026-10-25 这一屏
     多引入了 `shallowRef`（Word 预览的多 MB 字节数组），逐字串当场落空 ⇒ ① 红，
     而 `onServerPrefetch` 未定义会让后面五条**一起红**。判据钉的是"换得掉"，不是"这行长什么样"。 */
  {
    const lines = t.split('\n')
    for (let i = 0; i < lines.length && !patched.importline; i++) {
      if (!/^\s*import\s*\{[^}]*\}\s*from\s*'vue'\s*;?\s*$/.test(lines[i])) continue
      if (!/\bonMounted\b/.test(lines[i])) continue
      lines[i] = lines[i].replace(/\bonMounted\b/, 'onServerPrefetch')
      patched.importline = true
    }
    t = lines.join('\n')
  }
  swap('onMounted(load)', 'onServerPrefetch(load)', 'prefetch')
  fs.writeFileSync(V, t)
  fs.writeFileSync(path.join(tmp, 'vite.config.mjs'),
    "import vue from '@vitejs/plugin-vue'\n"
    + "export default { plugins: [vue()], logLevel: 'error' }\n")
  /* 🔴 软链必须**在 build 之前**：`--ssr` 要把 `vue` 标成外部依赖，那一步就得解析到它
     （`--outDir out` 只清 `out` ⇒ 不会把先建好的软链删掉，同 `eval_render_smoke`）。 */
  fs.symlinkSync(path.join(ROOT, 'node_modules'), path.join(tmp, 'node_modules'), 'dir')
} catch (e) { copyErr = e }

assert(copyErr === null && patched.importline && patched.prefetch,
  '① 🔴 临时副本上的**两处**改动都命中了（`onMounted`→`onServerPrefetch` 的 import 与调用点）'
  + ' —— 少一处，`renderToString` 跑不到那个 `await`，渲出来**永远是"正在读取文件…"**，'
  + '烟测会退化成"加载态全绿"，而那正是它要防的东西'
  + `（实得 ${JSON.stringify(patched)}${copyErr ? '，复制/改写抛了：' + copyErr.message : ''}）`)

/* ── ② 构建 ───────────────────────────────────────────────────────────────── */
const VITE = path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')
// ⚠️ 用本仓的 vite（⛔ 不是 npx：CI 里那样会去网上抓包）；缺它时下面那条断言直接红
const build = (copyErr === null && fs.existsSync(VITE))
  ? spawnSync(process.execPath, [VITE, 'build', '--ssr', 'src/views/FilesView.vue',
    '--outDir', 'out', '--emptyOutDir'], { cwd: tmp, encoding: 'utf8' })
  : null
const outDir = path.join(tmp, 'out')
const bundles = fs.existsSync(outDir)
  // ⚠️ 扩展名是 `.mjs`（临时目录里没有 package.json ⇒ vite 的 SSR ESM 产物默认走这个后缀）。
  // ⛔ 别只筛 `.js`：那样"构建成功但找不到产物"会被记成构建失败。
  ? fs.readdirSync(outDir, { recursive: true })
      .filter(f => /\.m?js$/.test(String(f))).map(String) : []
assert(!!build && build.status === 0 && bundles.length >= 1,
  '② `vite build --ssr` 能把这一屏打成一个 Node 可 import 的 ESM —— '
  + '语法错 / 模板编译错 / 引错模块在这里就红（⛔ 不是等用户打开页面才发现）'
  + `（实得退出码 ${build ? build.status : '没跑'}，产物 ${JSON.stringify(bundles)}`
  + `${build && build.status !== 0 ? '，stderr：' + String(build.stderr || '').split('\n').slice(0, 3).join(' / ') : ''}）`)

/* ── ③ 灌载荷 + 真渲染（三次）──────────────────────────────────────────────── */
async function main() {
  if (!build || build.status !== 0 || bundles.length < 1) {
    // ⛔ 不抛：报一条难看的红，让"构建失败"这件事在 ✗ 行里看得见
    assert(false, '③ 🔴 这一屏**真的去取了** `GET /api/v1/agent/attachments` —— 上一条没构建成功，没法判（记红，⛔ 不记"跳过"）')
    assert(false, '④ 🔴 渲染出来的 HTML 里真有**加载后**的每一条内容 —— 同上，没法判（记红）')
    assert(false, '⑤ 🔴 解析失败那一行**把服务端的原话**说出来了 —— 同上，没法判（记红）')
    assert(false, '⑥ 🔴 `truncated` 被**说出来**了 —— 同上，没法判（记红）')
    assert(false, '⑦ 🔴🔴 `ok=false` 渲成**读取失败**、⛔ 不是「还没有文件」—— 同上，没法判（记红）')
    assert(false, '⑧ 🔴 阳性对照：`ok=true` 且空**才**是「还没有文件」—— 同上，没法判（记红）')
    report()          // 🔴 必走：早退不是"跳过"，是把 6 条红**打出来**并把退出码置 1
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

  /* 🔴 桩 `fetch`：`api()` 走的就是它。⛔ 只认这一条路径，其他一律 404 ——
     免得本检查在别的读面上**静默**取到这份假载荷。
     ⚠️ 同时记下**打过哪些路径**：这正是「载荷备好了」≠「这一屏会去取它」那条判据
     （接口名拼错了的话，**加载态与空态长一个样**）。 */
  let payload = A_LIST
  const hits = []
  globalThis.fetch = async url => {
    const p = String(url).split('?')[0]
    hits.push(p)
    const j = body => ({ ok: true, status: 200, json: async () => body })
    if (p === EP) return j(payload)
    return { ok: false, status: 404, json: async () => ({}) }
  }

  /** 每趟都新起一个 app：`onServerPrefetch` 是**每趟渲染**跑的，状态不能跨趟带。 */
  async function render(body) {
    payload = body
    const before = hits.length
    const app = createSSRApp(Comp)
    app.use(createPinia())
    let html = ''
    let err = null
    try { html = await renderToString(app) } catch (e) { err = e }
    return { html, err, hit: hits.slice(before) }
  }

  const A = await render(A_LIST)
  const B = await render(B_LIST)
  const C = await render(C_LIST)

  const why = r => (r.err ? r.err.constructor.name + ': ' + r.err.message : '没抛')

  /* ③ 真去取了那条端点 + 三趟都没抛 —— 跑不起来就是**整屏白页**，
     而 build / 那 43 条结构断言 / 全部变异**都不会红**（它们不执行这段代码）。 */
  assert(A.err === null && B.err === null && C.err === null
    && A.hit.some(h => h.includes(EP)),
    '③ 🔴 这一屏**真的去取了** `GET /api/v1/agent/attachments`（三趟载荷各一次），'
    + '而且 `setup()` 与模板渲染**跑得起来** —— 跑不起来就是**整屏白页**，'
    + '而 build / 结构断言 / 变异**全都不会红**'
    + `（实得：A ${why(A)}、B ${why(B)}、C ${why(C)}；`
    + `打过的路径 ${JSON.stringify([...new Set(hits)])}）`)

  /* ④ 加载后的内容**真在 HTML 里**（不是"正在读取文件…"，也不是一个空字符串）。 */
  /* 🔴 这里每一项都必须是**只有那个渲染分支才能产出的串**。⛔ 别图省事写一个"反正
     页面里会有"的短词：R12 那条变异（删掉会话号那一格）第一次跑**没红** —— 因为
     原来这里写的是 `conv_a`，而**下载链接的 `href` 里也有它**
     （`/api/v1/agent/attachments/conv_a1b2c3/att_1`）⇒ 断言匹配到了**邻居**
     （`false-green-test-traps.md` 第 25 条）。带上「会话 」两字之后，
     它只可能来自那一格。 */
  const needA = ['年度报告.pdf', '20.0 KB', '2026-10-06 09:30', '会话 conv_a', '12345',
    '结果.docx', '扫描件.jpg', '下载']
  const missA = needA.filter(s => !A.html.includes(s))
  assert(A.html.length >= 800 && missA.length === 0 && !A.html.includes('正在读取文件'),
    '④ 🔴 渲染出来的 HTML 里真有**加载后**的每一条内容（文件名 / 大小 / 时间 / 会话号 / '
    + '解析字数）—— 少了这条，"渲染成功"可能就是**一个加载态**或者一个空字符串'
    + `（实得 ${A.html.length} 字符，缺 ${JSON.stringify(missA)}，`
    + `还停在加载态 = ${A.html.includes('正在读取文件')}）`)

  /* ⑤ 🔴 解析失败的**必须列出来，且带上服务端给的那句话**。
     只显示一个"失败"标记的话，用户唯一能做的就是再传一遍 —— 然后一样失败。 */
  const iBad = A.html.indexOf('扫描件.jpg')
  const badSeg = iBad >= 0 ? A.html.slice(iBad, iBad + 600) : ''
  assert(iBad >= 0 && badSeg.includes('扫描件读不出文字') && badSeg.includes('fl-bad'),
    '⑤ 🔴 解析失败那一行**在列表里**、带 `fl-bad` 标记、且把服务端的 `error` **原话**'
    + '说出来了 —— 服务端刻意不筛 `status`（`failed` 有行）；前端一筛或者只画一个标记，'
    + '"这份读不出内容"就与"用户没传"或"一份没有原因的失败"**肉眼不可分**，'
    + `用户唯一能做的就是再传一遍、然后一样失败（实得片段 ${JSON.stringify(badSeg.slice(0, 200))}）`)
  /* 那三份**都在**（⛔ 不是只渲了第一份）—— 与 ⑤ 不同：⑤ 判"怎么说"，这条判"都在不在"。 */
  assert(['年度报告.pdf', '扫描件.jpg', '结果.docx'].every(s => A.html.includes(s)),
    '⑤b 🔴 三份**都在**列表里（含解析失败的那份）—— 只渲出第一份 / 把失败的漏掉，'
    + '都是"文件少了几个"，而界面上毫无异常')

  /* ⑥ 🔴 截断必须**说出来**（静默少几个文件 = 界面与"我只有这么多"长得一模一样）。 */
  assert(A.html.includes('truncated') === false && A.html.includes('只显示了最近的 200 条'),
    '⑥ 🔴 `truncated: true` 时把「只显示了最近的 200 条」**说出来**，'
    + '而且那个数取自服务端给的 `limit`（⛔ 不是界面写死的 200）—— '
    + '不说的话，用户与"我就传过这么多"分不开，而更早的文件**永远没人去翻**'
    + `（实得含"只显示了最近的 200 条" = ${A.html.includes('只显示了最近的 200 条')}）`)

  /* ⑦ 🔴🔴 **`ok=false` ⛔ 不许渲成「还没有文件」**（本检查最贵的一条）。 */
  assert(B.err === null && B.html.includes('读取失败')
    && B.html.includes('服务端读不到文件列表') && !B.html.includes('还没有文件'),
    '⑦ 🔴🔴 `ok=false`（HTTP 照样 200）渲成**读取失败横幅**，⛔ **不是**「还没有文件」—— '
    + '两者合成一个空态的话，数据库抖一下界面就说"你还没有文件"，'
    + '而那是句**假话**：用户据此以为自己传丢了，唯一能做的处置是**重传一遍**'
    + `（实得：读取失败 = ${B.html.includes('读取失败')}，`
    + `还没有文件 = ${B.html.includes('还没有文件')}）`)

  /* ⑧ 🔴 阳性对照：**空**态是另一档，且它只在 `ok=true` 时出现。
     ⛔ 少了这条，⑦ 那句"不出现还没有文件"可能只是因为那句话压根没写对 —— **恒真**。 */
  assert(C.err === null && C.html.includes('还没有文件') && !C.html.includes('读取失败')
    && !C.html.includes('正在读取文件'),
    '⑧ 🔴 阳性对照：`ok=true` 且列表为空**才**是「还没有文件」（且此时**不出现**读取失败）'
    + ' —— 少了这条，⑦ 那句"不出现还没有文件"可能只是因为那句话**压根没写对**，'
    + `整条断言恒真（实得：还没有文件 = ${C.html.includes('还没有文件')}，`
    + `读取失败 = ${C.html.includes('读取失败')}）`)

  /* ⑨ 🔴 下载是 `<a href="/api/v1/agent/attachments/<会话>/<附件>">`（同源导航 + 服务端的
     `Content-Disposition`）—— 路径拼错的话，界面上那颗键点得动、回一个 404，
     而 404 看着像"文件被删了"。 */
  const hrefs = [...A.html.matchAll(/href="([^"]*)"/g)].map(m => m[1])
  const wantHref = `${EP}/conv_a1b2c3/att_1`
  assert(hrefs.includes(wantHref) && A.html.includes('download'),
    '⑨ 🔴 那一行的下载键是 `<a href="' + wantHref + '" download>` —— 路径由 '
    + '`attachmentUrl(conversation_id, id)` 拼出（⛔ 不是这一屏自己再拼一份：'
    + '两处各拼一次，将来路由一改就是"列表里点得动、下载 404"）'
    + `（实得 href ${JSON.stringify([...new Set(hrefs)].slice(0, 6))}）`)

  report()
}
main()

/* ── 收尾 ────────────────────────────────────────────────────────────────────
 * 🔴 **不 `process.exit(1)`**：`spawnSync` 的管道下会掐掉尾部输出
 *    ⇒ 变异装置收到截断的 stdout ⇒ 按"检查自己崩了"判 ⇒ 本文件全部变异**静默失效**。
 * 🔴 **两条出口都必须走这里**（构建失败那条早退也一样）：只在正常路径收尾的话，
 *    「构建失败」那条会让 6 条断言记了红、却**一个 ✗ 行都不打**、退出码还是 0
 *    ⇒ 装置报「这条变异没红」、CI 报绿 —— 而那正是本检查存在的理由
 *    （`false-green-test-traps.md` 第 24 条的同族：检查自己把结论吞了）。 */
function report() {
  if (fail.length) {
    console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
    console.log(`\n${fail.length} 条不通过`)
    process.exitCode = 1
  } else {
    console.log(`\n全部 ${ok.length} 条通过`)
  }
  for (const m of ok) console.log('  ✓ ' + m)
  cleanup()
}

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）─────
// 🔴 每条都要**真的让某条断言变红**，且 red 串逐字抄下面 `assert` 里的编号 ——
//    ⛔ 别照自己的话写（`false-green-test-traps.md` 第 33 条：装置会报"红了，但红的不是这条"）。
const MUTATIONS = [
  // ── ⑦ 那一条（本检查存在的理由）──────────────────────────────────────────
  ['R1-R2 「读失败」被当成「没有文件」（ok=false 落进空列表那档）',
   'src/views/FilesView.vue',
   [["    const d = await app.listMyFiles()\n"
     + "    if (!d.ok) {\n"
     + "      /* 🔴 这里**不是** `rows = d.attachments` 就完事：`ok=false` 是读失败，\n"
     + "         把它当成空列表就是那句「你还没有文件」的假话。 */\n"
     + "      state.value = 'error'\n"
     + "      err.value = '服务端读不到文件列表（不是\"你没有文件\"）。请稍后重试。'\n"
     + "      return\n"
     + "    }\n"
     + "    rows.value = d.attachments || []",
     "    const d = await app.listMyFiles()\n"
     + "    if (!d.ok) {\n"
     + "      state.value = 'error'\n"
     + "      return\n"
     + "    }\n"
     + "    rows.value = d.attachments || []"]],
   '⑦ 🔴🔴'],

  ['R3 错误横幅那一档整块删掉（ok=false 时只剩空态）',
   'src/views/FilesView.vue',
   [["    <div v-else-if=\"state === 'error'\" class=\"chat-banner err\" style=\"margin:0;\">\n"
     + "      <span v-html=\"Icons.alert\" style=\"width:15px;height:15px;flex-shrink:0;margin-top:1px;\"></span>\n"
     + "      <div><b>读取失败</b><br>{{ err }}</div>\n"
     + "      <!-- 🆕 2026-10-07：顶上那颗「刷新」撤下之后，**这里是唯一的重试出口**。\n"
     + "           🔴 ⛔ 别当装饰删掉：没有它，读失败之后用户能做的只剩\"切走再切回来\"，\n"
     + "           而上面那句「请稍后重试」就成了一句**没有出口**的话 —— 界面看着照样完整。 -->\n"
     + "      <button class=\"tk-btn fl-retry\" @click=\"load()\">重试</button>\n"
     + "    </div>",
     ""]],
   '⑦ 🔴🔴'],

  ['R4 两档**换了序**（空态排到错误横幅前面 ⇒ ok=false 时 rows 正好是空的）',
   'src/views/FilesView.vue',
   [["    <div v-else-if=\"state === 'error'\" class=\"chat-banner err\" style=\"margin:0;\">\n"
     + "      <span v-html=\"Icons.alert\" style=\"width:15px;height:15px;flex-shrink:0;margin-top:1px;\"></span>\n"
     + "      <div><b>读取失败</b><br>{{ err }}</div>\n"
     + "      <!-- 🆕 2026-10-07：顶上那颗「刷新」撤下之后，**这里是唯一的重试出口**。\n"
     + "           🔴 ⛔ 别当装饰删掉：没有它，读失败之后用户能做的只剩\"切走再切回来\"，\n"
     + "           而上面那句「请稍后重试」就成了一句**没有出口**的话 —— 界面看着照样完整。 -->\n"
     + "      <button class=\"tk-btn fl-retry\" @click=\"load()\">重试</button>\n"
     + "    </div>\n"
     + "\n"
     + "    <div v-else-if=\"!rows.length\" class=\"empty-fill\">\n"
     + "      <div class=\"eh\">还没有文件</div>\n"
     + "      <div class=\"es\">去「对话」里把一份文档拖进输入框上方的那一条，或者让模型\n"
     + "        「把结果导出成 docx」—— 两种都会出现在这里。</div>\n"
     + "    </div>",
     "    <div v-else-if=\"!rows.length\" class=\"empty-fill\">\n"
     + "      <div class=\"eh\">还没有文件</div>\n"
     + "      <div class=\"es\">去「对话」里把一份文档拖进输入框上方的那一条，或者让模型\n"
     + "        「把结果导出成 docx」—— 两种都会出现在这里。</div>\n"
     + "    </div>\n"
     + "    <div v-else-if=\"state === 'error'\" class=\"chat-banner err\" style=\"margin:0;\">\n"
     + "      <span v-html=\"Icons.alert\" style=\"width:15px;height:15px;flex-shrink:0;margin-top:1px;\"></span>\n"
     + "      <div><b>读取失败</b><br>{{ err }}</div>\n"
     + "      <!-- 🆕 2026-10-07：顶上那颗「刷新」撤下之后，**这里是唯一的重试出口**。\n"
     + "           🔴 ⛔ 别当装饰删掉：没有它，读失败之后用户能做的只剩\"切走再切回来\"，\n"
     + "           而上面那句「请稍后重试」就成了一句**没有出口**的话 —— 界面看着照样完整。 -->\n"
     + "      <button class=\"tk-btn fl-retry\" @click=\"load()\">重试</button>\n"
     + "    </div>\n"
     + ""]],
   '⑦ 🔴🔴'],

  // ── ⑧ 阳性对照（少了它 ⑦ 那句"不出现"就是恒真）─────────────────────────
  ['R5 空态那句话改成别的（⑦ 那句「⛔ 不出现『还没有文件』」立刻变成恒真）',
   'src/views/FilesView.vue',
   [['      <div class="eh">还没有文件</div>',
     '      <div class="eh">这里空着</div>']],
   '⑧ 🔴'],

  // ── ⑤ / ⑤b 失败份───────────────────────────────────────────────────────
  ['R6 失败那一份**不画出来**（status !== ready 的行整块删掉）',
   'src/views/FilesView.vue',
   [['            <div v-if="r.status !== \'ready\'" class="fl-bad">\n'
     + "              {{ r.error || '这份文件没有解析成功（内容这轮用不了，但文件本身能下载）' }}\n"
     + '            </div>\n',
     '']],
   '⑤ 🔴'],

  ['R7 失败只画一个标记、把服务端给的原话丢了（用户唯一能做的就是再传一遍）',
   'src/views/FilesView.vue',
   [["            <div v-if=\"r.status !== 'ready'\" class=\"fl-bad\">\n"
     + "              {{ r.error || '这份文件没有解析成功（内容这轮用不了，但文件本身能下载）' }}\n"
     + "            </div>",
     "            <div v-if=\"r.status !== 'ready'\" class=\"fl-bad\">\n"
     + "              这份文件没有解析成功\n"
     + "            </div>"]],
   '⑤ 🔴'],

  ['R8 只渲第一份（`v-for` 退化成取第 0 个）',
   'src/views/FilesView.vue',
   [['        <div v-for="r in rows" :key="r.id" class="fl-row">',
     '        <div v-for="r in rows.slice(0, 1)" :key="r.id" class="fl-row">']],
   '⑤b 🔴'],

  ['R9 失败的份被筛掉（把"读不出内容"显示成"用户没传"）',
   'src/views/FilesView.vue',
   [['        <div v-for="r in rows" :key="r.id" class="fl-row">',
     "        <div v-for=\"r in rows.filter(x => x.status === 'ready')\" :key=\"r.id\" class=\"fl-row\">"]],
   '⑤b 🔴'],

  // ── ⑥ 截断 ────────────────────────────────────────────────────────────
  ['R10 截断**不说出来**（静默少几个文件，界面与「我只有这么多」长得一模一样）',
   'src/views/FilesView.vue',
   [['      <p v-if="truncated" class="tk-note" style="margin-top:10px">',
     '      <p v-if="false" class="tk-note" style="margin-top:10px">']],
   '⑥ 🔴'],

  // ── ⑨ 下载地址 ─────────────────────────────────────────────────────────
  ['R11 这一屏自己再拼一份下载地址（前缀写错 ⇒ 点得动、回 404）',
   'src/views/FilesView.vue',
   [['          <a class="tk-btn" :href="app.attachmentUrl(r.conversation_id, r.id)" download>下载</a>',
     '          <a class="tk-btn" :href="\'/api/v1/agent/files/\' + r.id" download>下载</a>']],
   '⑨ 🔴'],

  // ── ④ 内容真的渲出来了（⛔ 不是停在加载态）───────────────────────────────
  ['R12 会话号那一格删掉（"这一行到底属于哪个会话"没了 ⇒ 上面 ④ 那组内容不齐）',
   'src/views/FilesView.vue',
   [['              <span> · 会话 {{ shortId(r.conversation_id) }}</span>\n', '']],
   '④ 🔴'],

  // ── ① 那两处替换的锚点本身（烟测的机巧）────────────────────────────────
  /* 🔴 这一条**不是**改坏了某个取值，而是打断 `onMounted` 那条路 ——
     它守的是"灌了载荷之后真的渲染了"这件事本身（少了它，烟测可能只是在渲加载态）。
     ⚠️ 换掉 `onMounted(load)` 之后，副本上那两处替换的**第二个锚点**没了命中
     ⇒ `patched.prefetch` 为 false ⇒ ① 红。这正是想要的：① 就是为这件事存在的。
     它同时会让 ③④⑤⑥⑦⑧⑨ 一起红（那一屏永远停在加载态）—— 装置只要求声明的
     red 串出现，其余红是**这条变异本来就该有的**后果，⛔ 不是噪声。 */
  ['R13 没人去取文件列表（那一屏永远停在「正在读取文件…」，而它看着像网速慢）',
   'src/views/FilesView.vue',
   [['onMounted(load)', 'onMounted(() => {})']],
   '① 🔴'],

  /* 🔴 同上，改的是**另一处锚点**：import 那行。SSR 下 `onServerPrefetch` 没引入 ⇒
     模板编译期就报 `onServerPrefetch is not defined`（vite 打 SSR 产物时能过，
     运行到 setup 才炸）⇒ 三趟渲染全抛 ⇒ ① 红，且 ③ 也红。
     ⚠️ 这一条尤其重要：它是唯一一条能证明「① 那两处命中检查**两处都真的在判**」
     的变异 —— 只改调用点（R13）证明不了 import 那处。 */
  ['R14 import 那处锚点断了（`onServerPrefetch` 没引进来 ⇒ setup 一跑就抛）',
   'src/views/FilesView.vue',
   [["import { ref, shallowRef, onMounted } from 'vue'", "import { ref, shallowRef } from 'vue'"]],
   '① 🔴'],

  /* 🔴 这一条**不碰任何取值**，它守的是「构建失败这件事**看得见**」。
     模板一片坏 ⇒ `vite build --ssr` 失败 ⇒ main() 从**早退**那条路出去。
     ⚠️ 早退那条路如果不调 `report()`（本检查**第一版就是这么写的**），
     后果是：6 条断言记了红、**一个 ✗ 行都不打**、退出码还是 **0**
     ⇒ 装置报「这条变异没红」、CI 报**绿**。而那正是本检查存在的理由。
     ⇒ ② 必须红，是这条变异唯一的判据。 */
  ['R15 模板坏一片（`vite build --ssr` 失败 ⇒ 走早退那条路 ⇒ 那一趟必须**看得见**红）',
   'src/views/FilesView.vue',
   [['    <div v-else-if="!rows.length" class="empty-fill">',
     '    <div v-else-if="!rows.length" class="empty-fill"><span>']],
   '② `vite build --ssr`'],
]
