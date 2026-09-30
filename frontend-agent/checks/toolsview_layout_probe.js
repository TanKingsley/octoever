#!/usr/bin/env node
/* 🆕 2026-09-30 · 「可用能力」屏的**布局量尺** —— 人工装置（⛔ 不在 `run_all.js` 里，
 * 和 `mutate.js` 一样；它需要本机 Chrome）。
 *
 * ## 它回答什么
 *
 * **这一屏现在到底能放几行？** 以及那句更急的：**"为什么只显示一条？"**
 *
 * 缘起（用户原话）：「？？？我咋智能看到一条呢？」（`智能` = `只能`）。
 * 真身是**自指**：`measurePageSize` 量的是行区自己的 `clientHeight`，而卡的
 * `.tv-list` 当时**没有 `flex:1`** ⇒ 卡只在「行多到撑破容器」时才被 flex-shrink
 * 压成铺满，这一页的行一少就退回**按内容定高** ⇒ 量到的就是"内容自己"：
 * 1 行 → 量出 1 行 → 永远 1 行（**稳定不动点**，界面一点错都不报）。
 *
 * 🔴 为什么必须真有这么一把尺子：结构断言（`run_all` 那十份）断的是
 * **"源码里有没有这一段"**，`build` 不执行 setup，SSR 烟雾检查（
 * `toolsview_render_smoke_check.js`）**不做布局**（`renderToString` 没有盒模型）。
 * 「一页几行」这件事三家都看不见 —— 只有真浏览器量得出来。
 *
 * ## 做法（三步，产物全在 `os.tmpdir()`，⛔ 不落进仓库）
 *
 * 1. 拼一个页面：**真 `agent.css`** + 一份**标记副本**（卡的四节：筛选栏 / 表头 /
 *    行区 / 换页栏）+ 一段量尺脚本；
 * 2. 交给本机 Chrome 无头跑（`--dump-dom`，量出来的数写进 `<title>`）；
 * 3. 断言**八条**（六件事，其中第一件拆成"跑起来了 / 值对"两半）。
 *
 * 🆕 2026-09-30（用户：「控件是**永远不动**的」＋「距离页面底部目前太高了，近一点」）
 * ⇒ 加了 ⑤⑥ 两条，量的是换页栏**底边到窗口底**的距离：⑤ 要求"40 行"与"只 1 行"
 * 两个现场下这个数**逐字相同**（"不动"的实测凭据），⑥ 要求它落在 8~30px
 * （"近一点"，原来是 32px 起）。
 *
 * ⚠️ **它是副本、不是本体**（真组件要登录 + 真数据）。页面里那份标记必须与
 * `src/views/ToolsView.vue` 的 **四节结构同形** —— 改了卡的结构就回来改这里。
 * 判据很粗但够用：四节的类名与顺序 + 行里那四格。
 * ⚠️ 需要本机 Chrome：找不到就**明确红着退出**（⛔ 不静默跳过 —— 那是假绿，
 * 见 `README.md` 里那条"没红的用例是空用例"）。
 *
 * ⚠️ 本文件与其余检查同一套收尾纪律：**不 `process.exit(1)`**（管道下会丢尾部输出）、
 * 意料之外的形状**报红不抛异常**（一抛就没有 `✗` 行，变异装置判它"没红"）。
 */

const fs = require('fs')
const os = require('os')
const path = require('path')
const { spawnSync } = require('child_process')

const ROOT = path.join(__dirname, '..')                       // frontend-agent/
const CSS = path.join(ROOT, '..', 'src', 'octoever', 'static', 'css', 'agent.css')

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是 Chrome 没跑起来 / 临时文件没写成）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

/* Chrome 的位置：macOS 默认装在 /Applications；Linux 上按 PATH 找。⛔ 不 `npx playwright`
   （那会去网上抓一个几百 MB 的浏览器，而这里只需要"已经装了的那一个"）。 */
function findChrome() {
  const cands = [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    process.env.CHROME_PATH || '',
  ].filter(Boolean)
  for (const c of cands) if (fs.existsSync(c)) return c
  for (const name of ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser']) {
    const r = spawnSync('which', [name], { encoding: 'utf8' })
    if (r.status === 0 && r.stdout.trim()) return r.stdout.trim()
  }
  return null
}

/* ── 页面：真 CSS + 标记副本 + 量尺 ──────────────────────────────────────────
   ⚠️ `rows` 是**先摆几行再量**（模拟"当前这一页"）—— 关键用例是 `rows = 1`：
   如果卡没吃满剩余高度，量出来的就是"内容自己"，公式会锁死在 1。 */
function page(cssHref, rows, width, height) {
  return `<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="${cssHref}">
<title>probe</title></head>
<body>
<div id="app">
  <aside class="sidebar" style="flex:0 0 220px"></aside>
  <main class="main">
    <div class="tools-view">
      <div class="tools-main">
        <h2>可用能力<button type="button" class="tools-hint-btn">?</button></h2>
        <p>模型一次提问能调用什么，取决于这个空间已开通的<strong>内置</strong>模块与平台管理员配置的<strong>外部服务</strong>；下面列的是<strong>能力</strong>，不是每次提问都会用到 —— 实际用了哪些，看对话里那张过程卡。</p>
        <div class="tv-list">
          <div class="tv-flt">
            <input class="tv-flt-in" type="search" placeholder="搜索名称或说明" />
            <!-- 🆕 第十六批：两组**原生 select**（原来是分段按钮）。
                 ⚠️ 副本与 ToolsView.vue 的同形契约照旧；这里没摆「清除」那颗 ——
                 真身带 v-if="fltOn"，而这份副本代表"一个筛选都没开"那个状态。
                 ⚠️ 注释里⛔ 别写反引号：本文件是一整条 JS 模板串。 -->
            <div class="tv-flt-g"><span class="tv-flt-lb">类型</span>
              <select class="tv-flt-sel"><option>全部</option><option>内置</option><option>外部</option></select></div>
            <div class="tv-flt-g"><span class="tv-flt-lb">读写</span>
              <select class="tv-flt-sel"><option>全部</option><option>只读</option><option>可写</option><option>未声明</option></select></div>
            <span class="tv-flt-n">共 40 项 · 内置 27 · 外部 13</span>
          </div>
          <div class="tv-head"><span>名称</span><span>介绍</span><span>类型</span><span>读写</span></div>
          <div class="tv-body" id="body"></div>
          <div class="tv-pager">
            <span class="tv-pg-total">共 40 条</span>
            <button type="button" class="tv-pg-b" disabled>◀ 上一页</button>
            <span class="tv-pg-pill">第 1 页</span>
            <span class="tv-pg-gap">/ 共 3 页</span>
            <button type="button" class="tv-pg-b">下一页 ▶</button>
            <span class="tv-pg-goto">跳至</span>
            <input class="tv-pg-in" value="" placeholder="1">
            <span class="tv-pg-gap">页</span>
          </div>
        </div>
      </div>
      <aside class="tools-detail"><div>右栏</div></aside>
    </div>
  </main>
</div>
<script>
var N = ${rows};
var body = document.getElementById('body');
for (var i = 1; i <= N; i++) {
  var ext = i % 3 === 0;
  var d = document.createElement('div');
  d.className = 'tv-row' + (i % 4 === 0 ? ' w' : '');
  /* ⚠️ 类名必须与真组件逐字同形（tv-kind.in / tv-kind.ext · chip.ro / chip.rw / chip.unk
     来自脚本里的 KIND / SE 两张表）—— 写错就是"样式没加载"那一种假象。
     🔴 本注释住在**模板串里** ⇒ ⛔ 不许出现反引号（会当场闭合整个模板 —— 本文件刚踩过）。 */
  d.innerHTML = '<span class="tv-name"><span class="tv-name-p">' + (ext ? 'mcp__' : '')
    + '</span>some_tool_name_' + i + '</span><span class="tv-desc">这是给模型看的完整说明的第一句。</span>'
    + '<span class="tv-kind ' + (ext ? 'ext' : 'in') + '">' + (ext ? '外部' : '内置') + '</span>'
    + '<span class="chip ' + (i % 4 === 0 ? 'rw' : 'ro') + '">' + (i % 4 === 0 ? '可写' : '只读') + '</span>';
  body.appendChild(d);
}
/* 与 \`measurePageSize\` 逐字同形的那一行（判据：改了那边就回来改这一行）。 */
var card = document.querySelector('.tv-list'), main = document.querySelector('.tools-main');
var r0 = body.querySelector('.tv-row'), rowH = r0 ? r0.offsetHeight : 38;
/* 🔴 换页栏**底边到窗口底**的距离 —— 用户第 ③ 条「控件是永远不动的」的唯一量。
   它必须与"这一页摆了几行"**无关**：卡吃满余高（\`.tv-list{flex:1}\`）、行区吃满卡里
   余下的（\`.tv-body{flex:1}\`）、换页栏 \`flex:none\` 贴卡底 ⇒ 三者缺一，这个数就会
   随行数漂。⚠️ 量的是 \`getBoundingClientRect().bottom\`（视口坐标），⛔ 不是 offsetTop
   —— 后者相对的是 offsetParent，在这一屏里会绕开 \`.tools-main\` 的那点 padding。 */
var pager = document.querySelector('.tv-pager');
var pagerBottom = pager ? Math.round(innerHeight - pager.getBoundingClientRect().bottom) : null;
document.title = 'PROBE=' + JSON.stringify({
  rows: N, win: [innerWidth, innerHeight], css: 'agent.css',
  rowH: rowH, bodyClient: body.clientHeight, cardH: card.offsetHeight,
  mainClient: main.clientHeight, mainScroll: main.scrollHeight,
  ovY: getComputedStyle(body).overflowY,
  pageSize: Math.max(1, Math.floor(body.clientHeight / rowH)),
  stacked: getComputedStyle(body).overflowY !== 'auto',
  pagerBottom: pagerBottom
});
</script>
</body></html>`
}

const CHROME = findChrome()
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-tv-probe-'))

function probe(rows, width, height) {
  const file = path.join(tmp, `p-${rows}-${width}x${height}.html`)
  fs.writeFileSync(file, page(`file://${CSS}`, rows, width, height))
  const r = spawnSync(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox',
    `--window-size=${width},${height}`, '--virtual-time-budget=2000', '--dump-dom',
    `file://${file}`], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 })
  const m = /PROBE=(\{.*?\})<\/title>/s.exec(String(r.stdout || ''))
  return { file, raws: m ? m[1] : null }
}

/* ── 四条断言 ─────────────────────────────────────────────────────────────── */
const noChrome = !CHROME
assert(!noChrome, '⓪ 本机有 Chrome（这一条是**布局量尺**，没有浏览器就只能红着退出，'
  + '⛔ 不静默跳过）—— 装一个、或用 `CHROME_PATH=/path/to/chrome` 指过去')

/* ① 1440×900：行区**吃满**卡（这是"一页十几行"的全部依据）。 */
let big = null
if (!noChrome) {
  const { raws } = probe(40, 1440, 900)
  big = raws ? JSON.parse(raws) : null
  assert(!!big, '① Chrome 跑完并把量到的数写回来了（拿不到 = 页面没加载 / `--dump-dom` 的形状变了）')
}
/* ⚠️ `rowH` 只卡一个**区间**（⛔ 不是写死 38）：这一条要证的是"行区那套 CSS 真的加载了"
   —— 完全没样式时行高 ~22；而真去改 `.tv-row` 的 padding 是**合法**的（那时该看的是
   ③ 那条"条数随窗口变"，⛔ 不是让这条无谓地变红）。 */
assert(!!big && big.rowH >= 30 && big.rowH <= 48 && big.bodyClient > 400 && !big.stacked,
  '① 1440×900 下**行区吃满卡**（`body.clientHeight` 应该是几百，⛔ 不是一行的 37）—— '
  + '这是「一页几行」的全部依据：量到的若是"内容自己"，条数就会**自指**'
  + `（实得 ${big ? JSON.stringify({ rowH: big.rowH, bodyClient: big.bodyClient, stacked: big.stacked }) : '没跑'}）`)

/* ② 🔴🔴 要害：**从 1 行进入也必须恢复**（自指的那个稳定不动点就在这一条上）。 */
let one = null
if (!noChrome) {
  const { raws } = probe(1, 1440, 900)
  one = raws ? JSON.parse(raws) : null
}
assert(!!one && one.pageSize >= 8,
  '② 🔴🔴 只摆了 **1 行**时量出来的一页条数也必须 ≥ 8（实得 '
  + `${one ? one.pageSize : '没跑'}，行区高 ${one ? one.bodyClient : '?'}）—— `
  + '这一条就是用户报障那个**稳定不动点**：卡少了 `flex:1` 时会量到"内容自己"（37px）'
  + '⇒ 公式恒等于 1 ⇒ **永远只列一条，而界面一点错都不报**')

/* ③ 换一个分辨率也要成立（⛔ 别只在 1440 上对）。 */
let mid = null
if (!noChrome) {
  const { raws } = probe(40, 1280, 800)
  mid = raws ? JSON.parse(raws) : null
}
assert(!!mid && !!big && mid.pageSize >= 6 && mid.pageSize < big.pageSize,
  '③ 1280×800 的条数**比 1440×900 少**且仍 ≥ 6（窗口越矮一行都放不下就该红）—— '
  + `⛔ 不是写死一个数（实得 ${mid ? mid.pageSize : '没跑'}）`)

/* ④ 宽屏下**不许出现整栏滚动**（用户 2026-09-29：「我不希望页面动」）。 */
assert(!!big && big.mainScroll <= big.mainClient + 1,
  '④ 1440×900 下 `.tools-main` **自己不滚**（卡吃满剩余高度 ⇒ 只有行区滚）—— '
  + '⛔ 不是两个滚动条并存'
  + `（实得 main ${big ? `${big.mainScroll}/${big.mainClient}` : '没跑'}）`)

/* ⑤ 🔴🔴 用户 2026-09-30：「控件是**永远不动**的」—— 这一条是它的**实测凭据**。
   同一个窗口（1440×900）下摆 40 行 vs 摆 **1 行**，换页栏底边到窗口底的距离必须
   **逐字相同**。少任何一环都会漂：
   · `.tv-list` 丢 `flex:1` ⇒ 卡按内容定高 ⇒ 行少时整张卡缩上去，换页栏跟着上浮；
   · `.tv-body` 丢 `flex:1` ⇒ 行区按内容定高 ⇒ 同上；
   · `.tv-pager` 丢 `flex:none` ⇒ 行多时它被压扁 ⇒ 底边反而下移。
   ⚠️ 这一条**只能这样量**：结构断言看不见盒模型、`build` 不执行、SSR 没有布局。 */
assert(!!big && !!one && big.pagerBottom !== null && big.pagerBottom === one.pagerBottom,
  '⑤ 🔴🔴 换页栏到窗口底的距离与"这一页摆了几行"**无关**（40 行 vs 只 1 行两个现场必须'
  + '逐字相同）—— 这就是用户说的「控件是永远不动的」：卡吃满余高 + 行区吃满卡 + 换页栏 '
  + '`flex:none` 贴卡底，缺任何一环这个数就跟着行数漂'
  + `（实得 40 行 ${big ? big.pagerBottom : '没跑'}px / 1 行 ${one ? one.pagerBottom : '没跑'}px）`)

/* ⑥ 那个距离要**近**，但⛔ 不是贴死（用户 2026-09-30：「距离页面底部目前太高了，近一点」
   —— 原来 32px 起，现改 12px）。区间取 8~30：下界防"padding 被删光、卡底压着窗口边"，
   上界防"改回去了"。⚠️ ⛔ 别写死成 `=== 12`：那是 `.tools-main` 的 padding-bottom
   **一个字面值**，而这条要证的是**观感区间**（真机上 12/14/16 都可以）。 */
assert(!!big && big.pagerBottom !== null && big.pagerBottom >= 8 && big.pagerBottom <= 30,
  '⑥ 换页栏离窗口底 **8~30px**（用户要的"近一点"）—— 太大会退回改之前的观感，'
  + '0~7px 则是压着窗口边（`.tools-main` 的 `padding-bottom` 一行都不剩）'
  + `（实得 ${big ? big.pagerBottom : '没跑'}px）`)

console.log(`（临时页面：${tmp}）`)
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  process.exitCode = 1
} else {
  console.log(`\n全部 ${ok.length} 条通过`)
}
try { fs.rmSync(tmp, { recursive: true, force: true }) } catch (e) { /* 临时目录清不掉不算红 */ }

/* ── 变异（`node checks/mutate.js checks/toolsview_layout_probe.js`）──────────
 * 四条，一条对一个坑。⚠️ 这条检查**自己**跑 Chrome（每条变异 ≈ 2~4 秒）。
 */
const MUTATIONS = [
  ['M1 `.tv-list` 丢掉 `flex:1`（重演用户那次「我咋只能看到一条呢？」：卡退回按内容定高）',
   '../src/octoever/static/css/agent.css',
   [['.tv-list{flex:1;min-height:0;', '.tv-list{min-height:0;']],
   '只摆了 **1 行**时量出来的一页条数'],

  ['M2 把窗口换成一个**极矮**的尺寸（证明 ① 真的在量尺寸，⛔ 不是数空气）',
   'checks/toolsview_layout_probe.js',
   [["probe(40, 1440, 900)\n  big = raws", "probe(40, 1440, 120)\n  big = raws"]],
   '行区吃满卡'],

  /* 🆕 2026-09-30 第十五批两条，一条对一个坑。 */
  ['M3 底部留白改回 `32px`（「太高了」那条被打回原形：换页栏离窗口底又变回 40px）',
   '../src/octoever/static/css/agent.css',
   [['padding:20px 24px 12px}', 'padding:20px 24px 32px}']],
   '换页栏离窗口底 **8~30px**'],

  ['M4 `.tv-body` 丢掉 `flex:1`（行区退回按内容定高 ⇒ 只摆 1 行时换页栏浮上去，"永远不动"没了）',
   '../src/octoever/static/css/agent.css',
   [['.tv-body{flex:1;min-height:0;', '.tv-body{min-height:0;']],
   '换页栏到窗口底的距离与"这一页摆了几行"**无关**'],
]
