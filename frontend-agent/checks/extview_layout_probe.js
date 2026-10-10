#!/usr/bin/env node
/* 🆕 2026-10-01 第十批 · 「外部工具」屏的**布局量尺** —— 人工装置（⛔ 不在 `run_all.js` 里，
 * 和 `mutate.js` / `toolsview_layout_probe.js` 一样；它需要本机 Chrome）。
 *
 * ## 它回答什么
 *
 * **两件事**（现场 A / 现场 B，各自独立跑 Chrome，互不影响）：
 *
 * ### A. 保存按钮到底在哪一层？（🔄 第六十二批改过判据与副本）
 *
 * 缘起（用户原话，说了四次）：「我觉得是不是不要放在右上角，这个保存……应该放在服务编辑页
 * 里面」→「我指的是放在**每个服务表单的右上角**」→「n 个服务清单，**n 个编辑页里都要有**
 * 保存按钮」→「我们服务清单的卡片是在 `ext-card` 里面，但是你的保存按钮一直是在 `ext-body`
 * …… 你这样不是只有一个全局的按钮了吗？」
 *
 * 🔴 真身**不是位置、也不是"够不够得着"** —— 是**归属**：那颗按钮必须长在**它自己那张卡**
 * 里。前两批（第十批 / 第六十一批）量的都是"滚到哪儿都够得着"，而第十批的做法（`h2` 钉住、
 * `.ext-body` 接滚动）与第六十一批的做法（`.ext-body` 顶上一条 `position:sticky` 的
 * `.ext-save-bar`）**在一个"按钮在卡外"世界里都能绿** ⇒ 那两批的判据**回答不了这个问题**。
 *
 * 现在的结构（真组件：`src/views/ExtView.vue` 的 `<summary class="ext-card-title">`）：
 * · `h2` 钉住（`flex:none`），余下全交给 `.ext-body` 自己滚（第十批，**没变**）；
 * · 那颗按钮住在**每张卡的卡头条**里（`.ext-card-title > span.ext-title-actions > .ext-btn.primary`,
 *   模板 `:518`），一张卡一颗、只存这一条服务。
 *
 * ⇒ 本文件量的是这条**只有真浏览器量得出来**的事：滚到底之后，**最后那张卡**上那颗按钮
 * **在视口里、且在它自己那张卡的矩形之内**。⛔ 别把判据写回"还在视口里"就算数 ——
 * 一个屏幕级的条（用户否决的那个形状）也满足；`btnInCard` 那一条才是"归属"。
 * 🔴 而 `.ext-body` 里有几千像素的内容 ⇒ 把按钮搬出卡片**是**很容易顺手发生的事，
 * 且结构断言 / `build` / SSR 冒烟在那个世界里**全绿**。
 *
 * ### 🆕 B. 能力包那一行：开关在不在最左、编辑 / 删除在不在最右？（第五十七批）
 *
 * 缘起（用户原话）：「我觉得工具清单里面的编辑、删除按钮放在所在行的最右侧会不会更好，
 * 只有开关按钮放在左侧」。
 * 🔴 真身是**折行**：`.ext-sk-row` 是 `flex-wrap:wrap`，而这一行的内容在窄屏一定会折
 * （实测 1440 不折、1200 就折）—— 折了之后整排落到**下一行行首**、右边空出几百 px。
 * 结构断言量得到"顺序"（`M119` 那一半），**量不出折行**：折行是 CSS 层叠 + 盒模型
 * 算出来的，`build` 与 SSR 都看不见 ⇒ 非有这把尺子不可。
 *
 * 🔴 为什么必须真有这么一把尺子：结构断言（`run_all` 那十份）断的是
 * **"源码里有没有这一段"**，`build` 不执行、SSR **没有盒模型**。
 * 「滚到底之后 `h2` 还在不在窗口顶上」这件事**只有真浏览器量得出来**。
 *
 * ## 做法（三步，产物全在 `os.tmpdir()`，⛔ 不落进仓库）
 *
 * 1. 拼一个页面：**真 `agent.css`** + 一份**标记副本**（`.ext-view > h2` + `.ext-body`
 *    + 若干张 `.ext-card`，**每张卡的卡头里带一颗保存按钮**）+ 一段量尺脚本；
 * 2. 交给本机 Chrome 无头跑（`--dump-dom`，量出来的数写进 `<title>`）；
 * 3. 断言**十二条**：A 八条（⓪有 Chrome / ①跑完了 / ②③④⑤⑥⑦ 六件事，其中"长内容"
 *    拆成"跑起来了 / 值对"两半）+ B 四条（开关贴左 / 动作键贴右 / **换行那一档真的折了**
 *    的阳性对照 / 两档宽度都拿到了数）。
 *
 * ⚠️ **它是副本、不是本体**（真组件要登录 + 真数据）。页面里那份标记必须与
 * `src/views/ExtView.vue` **同形**，两处：①根结构（`h2` 钉住 + `.ext-body` 包住余下全部）、
 * ②🔴 **卡头那一行里那颗按钮的落点**（`.ext-card-title > span.ext-title-actions > .ext-btn.primary`）
 * —— 改了这两处就回来改这里。判据很粗但够用：类名与嵌套关系。
 *
 * 🔴 **量的是"滚到底之后"**，⛔ 不是 `scrollTop = 0` 时 —— 后者在两个世界（钉住 /
 * 没钉住）里**长得一模一样**（`getBoundingClientRect` 在没滚之前谁都数是 20px）⇒
 * 那样写出来的是一条**恒绿**的断言。这一条是本文件最贵的地方。
 *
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
   ⚠️ `cards` 是**先摆几张再量**（模拟"这一屏现在有多少个服务"）——
   关键用例是 `cards = 3`：内容**装得下**，一分钱都不滚。 */
function page(cssHref, cards) {
  return `<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="${cssHref}">
<title>probe</title></head>
<body>
<div id="app">
  <aside class="sidebar"></aside>
  <main class="main">
    <div class="ext-view">
      <h2>外部工具
        <!-- 🆕 第六十二批：本体给「添加外部服务」的**条件填色撤了**（第五十八批那条"让位
             给保存按钮"的规矩随 \`.ext-save-bar\` 一起作废 —— 保存按钮已经不住在 h2 这一层了）
             ⇒ 它现在**无条件**是 primary，副本照抄那两个类名。
             ⚠️ 这一颗与卡头那些保存按钮**同类同名**（都是 \`.ext-btn.primary\`）⇒ 下面认人
             ⛔ 绝不能按类名全屏去抓（那会抓到**这一颗**，而它本来就不在卡里 ⇒ ⑥ 变成
             一条恒红的假判据）。⚠️ 本块是 JS 模板串 ⇒ 反引号一律转义化，⛔ 别改回裸的。 -->
        <span class="ext-title-actions">
          <button type="button" class="ext-btn primary">添加外部服务</button>
        </span>
      </h2>
      <div class="ext-body">
        <!-- 🔄🆕 第六十二批（2026-10-10）：第六十一批摆在这里的那条 \`.ext-save-bar\`
             （\`position:sticky;top:0\` 的「保存全部更改」）**整条删掉了** —— 用户当场否决：
             「我们服务清单的卡片是在 ext-card 里面，但是你的保存按钮一直是在 ext-body，
             你这样不是只有一个全局的按钮了吗？」
             ⇒ 那颗按钮现在住在**每张卡的卡头里**（见下面生成卡片那段的 ext-title-actions）。
             ⛔ 别在这一层再摆一颗"屏级的保存" —— 那正是他否决的形状；结构检查 ⑩ 与
             M220 都盯着它不许回来。⚠️ 本块是 JS 模板串 ⇒ 反引号一律转义，⛔ 别改回裸的
             （一个裸反引号就把模板提前闭合，整个检查 SyntaxError，而它不在 run_all.js 里
             ⇒ CI 全绿、只有人肉跑才现形）。 -->
        <p>让「智能调度」能调用<strong>本平台之外</strong>的服务（第三方 MCP 工具）。</p>
        <!-- 🆕 第三十八批：真组件里服务卡外面多了一层区域外框（\`.ext-srv-box\`）——
             副本跟上，⛔ 不是为了量它（本文件 8 条断言一条都不看它），而是维持
             「副本与本体**两段结构同形**」这条纪律：盒子 \`overflow\` 是默认的 \`visible\`，
             所以底下那个全量 \`scrollers()\` 扫描**仍然只会回 \`ext-body\`**。
             ⚠️ 这些反引号**必须转义**（本块是 JS 模板串 —— 一个裸反引号就把模板提前闭合，
             整个检查 SyntaxError，而它⛔ 不在 run_all.js 里 ⇒ CI 全绿、只有人肉跑才现形）。
             🆕 第三十九批：那行摘要也**搬进了框内顶部**（本体同改）⇒ 副本跟着搬，文字同步压短。
             🆕 第四十批：那行摘要的**右端多了三个动作**（导出选中 / 删除选中 / 导入 JSON）+
             一颗「导入 / 导出说明」—— 本体那节 \`.srv-sec\` 连同它的 \`.cap-h\` 整条撤下。
             🔴 这三颗按钮是**为了维持同形**：它们在窄屏会折行，而本文件量的正是
             「行区会不会被撑出双滚动条」⇒ 少了它们，量的就不是真屏幕。
             🆕 第四十三批：那个标签**升成了独立标题行**（\`.ext-srv-title\`，本体同改），
             而那三个动作**从摘要行右端搬进了标题行右端** ⇒ 副本跟着搬。
             ⛔ 少了这一行，量到的就不是真屏幕那一行的行宽/行高。
             🆕 第四十四批：本体里「导入 / 导出说明」那颗按钮**连同它的浮层整块撤下**
             ⇒ 副本这里也删掉（⛔ 别留一颗本体没有的按钮：它多占一格、窄屏折行点会提前，
             量到的行高就不是真屏幕的）。另外两颗（导出选中 / 删除选中）在本体里改成了
             \`v-if="srvPicked.size"\` —— 副本量的是**勾选态**（真跑起来最宽的那一版），
             所以这里照旧三颗都在，这是有意的，⛔ 别跟着"默认隐藏"把它俩也删了。
             ⚠️ 标题行那枚图标的 SVG 在副本里**省掉**了（本体是 \`v-html="Icons.service"\`）：
             本文件量的只有行区与滚动，18px 的图标不影响任何一条断言 ——
             ⛔ 别为了"同形"在这里手抄一份 SVG。 -->
        <div class="ext-srv-box">
          <div class="ext-card-title ext-srv-title">
            <span class="ext-srv-title-txt">服务清单</span>
            <span class="ext-actions ext-sum-act">
              <button type="button" class="ext-btn">导出选中（2）</button>
              <button type="button" class="ext-btn danger">删除选中（2）</button>
              <button type="button" class="ext-btn">导入 JSON</button>
            </span>
          </div>
          <div class="ext-sum">3 个服务 · 连通 3 · 工具 7</div>
          <div id="cards"></div>
        </div>
      </div>
    </div>
  </main>
</div>
<script>
var N = ${cards};
var box = document.getElementById('cards');
for (var i = 1; i <= N; i++) {
  var d = document.createElement('div');
  d.className = 'ext-card';
  /* ⚠️ 类名必须与真组件逐字同形（ext-card-title / ext-card-id / ext-badge / ext-dim /
     ext-title-actions 都来自 ExtView.vue 卡头那一行）—— 写错就是"样式没加载"那一种假象：
     卡变得又扁又矮，30 张也撑不出一屏。
     🔴 本注释住在**模板串里** ⇒ ⛔ 一个反引号都不许出现（会当场闭合整个模板 —— 本仓踩过）。 */
  d.innerHTML = '<div class="ext-card-title"><span class="ext-grip"><span class="ext-dots">⠿</span>服务 ' + i + '</span>'
    + '<span class="ext-card-id">legal-' + i + '</span>'
    + '<span class="ext-badge http">http</span>'
    + '<span class="ext-badge">● 已启用</span>'
    /* 🆕 第六十二批：**每张卡的卡头里那颗保存按钮** —— 本文件要量的就是"它在不在卡里"。
       · 每张都给（本体是 v-if=cardDirty 那一档，只有脏卡才有）：副本摆的是**最多的那一档**，
         同 h2 那句注释的理由 —— 本文件量的是"滚到底之后它在哪儿"，而按钮在不在都改不了
         "它在卡头右端"这件事，多摆几颗只会让卡更高（更该滚）。
       · 🔴 那颗图标（本体是 v-html="Icons.save"，18px 内联尺寸）**要留着**：它算进按钮宽度，
         而 ⑥ 量的正是这颗按钮的**矩形落点与卡的关系** —— 省掉就不是真屏幕那一颗了。
         同 rowPage 那条注（那处省掉 SVG 是因为它量的不是宽度，这里不同因）。
       · 🔴 ext-title-actions 这个类名**必须逐字来自本体**：它是右对齐槽（margin-left:auto）。
         省掉它，按钮会紧贴着"● 已启用"那枚药丸 —— 而 ⑥ **照样绿**（按钮仍在卡里）
         ⇒ 那是"量到了错的东西"，不是判据坏了。
       ⚠️ 本块同样在模板串里：⛔ 无裸反引号、⛔ 别写美元符号加大括号那种插值（外层
       模板会当场拿它当变量求值 —— 同样是整个检查 SyntaxError、CI 全绿）。 */
    + '<span class="ext-title-actions">'
    + '<button type="button" class="ext-btn primary">'
    + '<svg style="width:18px;height:18px" width="18" height="18" viewBox="0 0 24 24"'
    + ' fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3h18v18H3z"/></svg> 保存</button>'
    + '</span></div>'
    + '<div class="ext-dim">legal-' + i + ' · http · 地址 https://mcp.example.com/' + i + '/mcp</div>'
    + '<div class="ext-dim">这个服务有 3 个远端工具，其中 1 个已经封装成能力包；数据出境口径 = 业务数据。</div>'
    + '<div class="ext-dim">最近一次检测：3 分钟前 · 结论 = 连得上（远端 3 个工具）。</div>';
  box.appendChild(d);
}

var view = document.querySelector('.ext-view');
var h2 = document.querySelector('.ext-view > h2');
var body = document.querySelector('.ext-body');
var cardsEls = document.querySelectorAll('.ext-card');
var lastCard = cardsEls.length ? cardsEls[cardsEls.length - 1] : null;
/* 🔄 第六十二批：认人路径跟着搬家 —— 那颗按钮现在住在**每张卡的卡头**里
   （\`.ext-card-title > .ext-title-actions > .ext-btn.primary\`）。
   🔴 **必须取最后一张卡**（⛔ 不是 \`querySelector\` 出来的第一颗）：本文件量的是
   "**滚到底之后**"，而第一张卡在那时候早就滚到屏幕顶上去了 ⇒ 拿第一颗量出来的
   \`btnInView\` **恒为 false**，⑥ 会成一条恒红的假判据。
   ⛔ 也别写 \`document.querySelector('.ext-btn.primary')\`：那会抓到 h2 里那颗
   「添加外部服务」（第六十二批起它**无条件**是 primary）—— 它**本来就不在卡里**，
   同样是恒红。
   ⚠️ 本块同样在 JS 模板串里 ⇒ 反引号一律转义。 */
var btn = lastCard ? lastCard.querySelector('.ext-title-actions .ext-btn.primary') : null;

function rectTop(el) { return el ? Math.round(el.getBoundingClientRect().top) : null }
/* 谁真的能滚：排除 html/body（页面自身的滚动是另一件事，由 docOverflow 单独量）。 */
function scrollers() {
  var all = document.querySelectorAll('#app *'), out = [];
  for (var i = 0; i < all.length; i++) {
    var e = all[i];
    if (e.scrollHeight > e.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(e).overflowY)) {
      out.push(e.className || e.tagName);
    }
  }
  return out;
}

var h2Top0 = rectTop(h2);
var btnTop0 = rectTop(btn);
var cardTop0 = rectTop(lastCard);
var sc = scrollers();
/* 🔴 把**每一个**能滚的都滚到底 —— 模拟用户"往下翻去找那颗保存按钮"。
   ⚠️ 不写死滚 \`.ext-body\`：那正是被测的那件事（谁是滚动容器）⇒ 写死就等于
   把答案喂给量尺，坏掉的世界里它根本滚不动，断言反而白过。 */
sc.forEach(function (cn) {
  var all = document.querySelectorAll('#app *');
  for (var i = 0; i < all.length; i++) {
    if ((all[i].className || all[i].tagName) === cn) all[i].scrollTop = all[i].scrollHeight;
  }
});

document.title = 'PROBE=' + JSON.stringify({
  cards: N, win: [innerWidth, innerHeight],
  h2Top0: h2Top0, h2TopAfter: rectTop(h2),
  btnTop0: btnTop0, btnTopAfter: rectTop(btn),
  cardTop0: cardTop0, cardTopAfter: rectTop(lastCard),
  /* ⑥ 的三个数：①滚到底之后它还在视口里吗 ②它的矩形**在它那张卡的矩形之内**吗
     （±1px 容差 —— 这正是"归属"那一条）③它的位置**变了**吗（钉住的全局条不变）。 */
  btnInView: btn ? (btn.getBoundingClientRect().top >= 0
    && btn.getBoundingClientRect().bottom <= innerHeight) : null,
  btnInCard: (btn && lastCard) ? (function () {
    var b = btn.getBoundingClientRect(), c = lastCard.getBoundingClientRect();
    return b.top >= c.top - 1 && b.bottom <= c.bottom + 1
      && b.left >= c.left - 1 && b.right <= c.right + 1;
  })() : null,
  btnMoved: (btn && btnTop0 !== null && rectTop(btn) !== null)
    ? rectTop(btn) !== btnTop0 : null,
  scrollers: sc,
  bodyScrollTop: Math.round(body.scrollTop),
  bodyClient: body.clientHeight, bodyScroll: body.scrollHeight,
  viewClient: view.clientHeight, viewScroll: view.scrollHeight,
  docOverflow: document.documentElement.scrollHeight - innerHeight,
  bodyOy: getComputedStyle(body).overflowY,
  h2Flex: getComputedStyle(h2).flexGrow + '/' + getComputedStyle(h2).flexShrink
});
</script>
</body></html>`
}

/* ── 现场 B（🆕 第五十七批）：**一行能力包** ─────────────────────────────────
   ⚠️ 与 `src/views/ExtView.vue` 的 `.ext-sk-row` **同形**，**顺序也算** —— 本批量的正是
   "谁在最左、谁在最右"。改了那一行的结构就回来改这里。
   🔴 两颗图标按钮里那个 18px 的 SVG **必须留着**：它决定按钮宽度（实测 41px），
   而本文件量的正是"整行折不折、折了之后右边贴不贴" —— ⛔ 别学上面 `.ext-srv-title`
   那处把它省掉（那处量的不是宽度）。
   ⚠️ 内容也照真屏幕那一行写（长 id + 装配名 + 四枚徽标）：写短了**不折行**，
   "折行那一档"就量不到，⑨ 会在一个不存在的场景里白过。 */
function rowPage(cssHref) {
  const svg = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"'
    + ' stroke-width="2"><path d="M3 3h18v18H3z"/></svg>'
  return `<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="${cssHref}">
<title>probe</title></head>
<body>
<div id="app">
  <aside class="sidebar"></aside>
  <main class="main">
    <div class="ext-view">
      <h2>外部工具</h2>
      <div class="ext-body">
        <div class="ext-srv-box">
          <div class="ext-card">
            <div class="ext-sk-hd"><span>能力包</span>
              <button type="button" class="ext-btn" style="margin-left:auto">+ 新建能力包</button></div>
            <div class="ext-sk-row">
              <label class="ext-toggle"><input type="checkbox" checked><span></span></label>
              <span class="ext-sk-id mono">pack_web_fetch_long_name</span>
              <span class="ext-sk-name">网页抓取能力包</span>
              <span class="ext-sk-hint">&rarr; fetch &middot; 装配名 <code>mcp__legal-1__pack_web_fetch_long_name</code></span>
              <span class="ext-sk-flags"><span class="ext-badge warn">需确认</span><span class="ext-badge">可重放</span><span class="ext-badge">规矩</span><span class="ext-badge">收尾</span></span>
              <button type="button" class="ext-btn">${svg}</button>
              <button type="button" class="ext-btn danger">${svg}</button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </main>
</div>
<script>
var row = document.querySelector('.ext-sk-row');
function r(el) {
  var b = el.getBoundingClientRect();
  return { l: Math.round(b.left), r: Math.round(b.right), t: Math.round(b.top), h: Math.round(b.height) };
}
var kids = [].map.call(row.children, function (e) {
  return { cls: e.className || e.tagName, box: r(e) };
});
document.title = 'ROW=' + JSON.stringify({
  ids: [].map.call(row.children, function (e) { return e.tagName + '.' + (e.className || ''); }),
  row: r(row),
  kids: kids,
  toggle: r(row.querySelector('.ext-toggle')),
  edit: r(row.querySelector('.ext-btn')),
  del: r(row.querySelector('.ext-btn.danger'))
});
</script>
</body></html>`
}

const CHROME = findChrome()
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-ext-probe-'))

function probe(cards, width, height) {
  const file = path.join(tmp, `p-${cards}-${width}x${height}.html`)
  fs.writeFileSync(file, page(`file://${CSS}`, cards))
  const r = spawnSync(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox',
    `--window-size=${width},${height}`, '--virtual-time-budget=2000', '--dump-dom',
    `file://${file}`], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 })
  const m = /PROBE=(\{.*?\})<\/title>/s.exec(String(r.stdout || ''))
  return m ? m[1] : null
}

/* 🆕 现场 B 的跑法（与 `probe` 同一个开关、同一套 `--dump-dom`）——
   ⚠️ 只换页面与宽度，⛔ 别顺手把 `--virtual-time-budget` 调小（字体/布局没落地就量）。 */
function probeRow(width, height) {
  const file = path.join(tmp, `row-${width}x${height}.html`)
  fs.writeFileSync(file, rowPage(`file://${CSS}`))
  const r = spawnSync(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox',
    `--window-size=${width},${height}`, '--virtual-time-budget=2000', '--dump-dom',
    `file://${file}`], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 })
  const m = /ROW=(\{.*?\})<\/title>/s.exec(String(r.stdout || ''))
  return m ? m[1] : null
}

/* ── 七条断言 ─────────────────────────────────────────────────────────────── */
const noChrome = !CHROME
assert(!noChrome, '⓪ 本机有 Chrome（这一条是**布局量尺**，没有浏览器就只能红着退出，'
  + '⛔ 不静默跳过）—— 装一个、或用 `CHROME_PATH=/path/to/chrome` 指过去')

/* ⚠️ 上下两个现场只差**卡数**（30 张 vs 3 张），窗口尺寸逐字相同 —— 差一个像素就说明
   有别的东西在动。 */
let big = null, small = null
if (!noChrome) {
  const a = probe(30, 1440, 900); big = a ? JSON.parse(a) : null
  const b = probe(3, 1440, 900); small = b ? JSON.parse(b) : null
}
assert(!!big && !!small, '① Chrome 跑完并把量到的数写回来了（拿不到 = 页面没加载 / '
  + '`--dump-dom` 的形状变了）')

/* ② 🔴🔴 要害：**滚到底之后** `h2` 仍在窗口顶上。
   ⛔ 判据不是 `scrollTop = 0` 时那个数 —— 那一刻"钉住"与"没钉住"都是 20px。 */
assert(!!big && big.h2TopAfter !== null && big.h2TopAfter >= 0 && big.h2TopAfter <= 40
  && big.h2TopAfter === big.h2Top0,
  '② 🔴🔴 30 张卡（内容远超一屏）**滚到底之后**，`h2` 仍在窗口顶上、与没滚之前逐字相同'
  + `（实得 滚动前 ${big ? big.h2Top0 : '没跑'}px → 滚到底 ${big ? big.h2TopAfter : '没跑'}px）—— `
  + '这一条就是用户那句「不要放在右上角」的真身：他找不到的**不是位置，是它够不着**。'
  + '⛔ 别把它写成"没滚之前"的判据：那个数在两个世界里一模一样')

/* ③ 🔴 装得下的时候与装不下的时候，`h2` 的位置必须**一样**。 */
assert(!!big && !!small && big.h2TopAfter === small.h2TopAfter,
  '③ 🔴 30 张卡与 3 张卡（一个滚一个不滚）滚到底之后，`h2` 的位置**逐字相同** —— '
  + '"钉住"的全部含义就是"与内容多长无关"'
  + `（实得 30 张 ${big ? big.h2TopAfter : '没跑'}px / 3 张 ${small ? small.h2TopAfter : '没跑'}px）`)

/* ④ 🔴 滚动**只准**发生在 `.ext-body` 上：`.ext-view` 自己不滚、页面也不滚。
   ⛔ 两个滚动条并存时两条滚动路径都在，用户滚哪一条决定了 h2 走不走 —— 那是最坏的形状。 */
assert(!!big && JSON.stringify(big.scrollers) === JSON.stringify(['ext-body'])
  && big.docOverflow <= 0 && big.viewScroll <= big.viewClient + 1,
  '④ 🔴 30 张卡下**能滚的只有 `.ext-body` 一处**（实得 '
  + `${big ? JSON.stringify(big.scrollers) : '没跑'}，页面自身溢出 ${big ? big.docOverflow : '?'}，`
  + `.ext-view ${big ? big.viewScroll + '/' + big.viewClient : '?'}）—— `
  + '`.ext-view` 上那条 `overflow-y:auto` 是**兜底**（留着防"内容被裁掉"），'
  + '它一旦真的接管滚动，`h2` 就又开始跟着滚了')

/* ⑤ 🔴🔴 **阳性对照**：那一次必须**真的滚了**。
   少了它，②③ 在"根本没滚动"的世界里**白过** —— 本仓"没红的用例是空用例"那条铁律。 */
assert(!!big && big.bodyScrollTop > 0 && big.bodyScroll > big.bodyClient,
  '⑤ 🔴🔴 阳性对照：30 张卡那一次 `.ext-body` **真的滚了**（实得 `scrollTop` = '
  + `${big ? big.bodyScrollTop : '没跑'}，内容 ${big ? big.bodyScroll : '?'} / 视口 `
  + `${big ? big.bodyClient : '?'}）—— 没滚的话 ②③ 是在量一个根本没发生的场景，`
  + '两条都会绿，而屏幕上什么都没有')

/* ⑥ 🔴🔴 用户要的是"**每张表单自己那颗保存口**"，所以直接量**最后一张卡**上那颗按钮：
   滚到底之后 ① 它还在视口里、② 它**在它自己那张卡的矩形之内**、③ 它的位置**跟着卡变了**。

   ⚠️ ② 是本条的**全部承重**，⛔ 少写它这条就废了：
   · 没有 ② ⇒ 一个屏幕级的条也满足 —— 第六十一批那条 `.ext-save-bar` 就是这么绿的，
     而用户当场否决（「不是只有一个全局的按钮了吗」）；
   · 没有 ③ ⇒ 一条 `sticky` 的全局条照样绿（它位置不变、永远在视口里）；
   · 只有 ① 是最松的那一档：**按钮随内容滑出屏幕**它才红 ⇒ 量不到"归属"这件事。
   🔴 拿**最后一张卡**是对的：滚到底时它就是屏幕最底下那一张（第一张早滚出去了）。
   ⚠️ 结构检查 ⑨ 守着同一件事的源码那一半（按钮的父元素是卡头）；本条量的是**真浏览器
   算出来的矩形** —— `build` 与 SSR 都没有盒模型。 */
assert(!!big && big.btnInView === true && big.btnInCard === true && big.btnMoved === true,
  '⑥ 🔴🔴 滚到底之后，**最后那张卡**上那颗「保存」仍在视口内、'
  + '**在它自己那张卡的矩形之内**、且随卡一起滚（实得在视口内 = '
  + `${big ? big.btnInView : '没跑'}，在卡内 = ${big ? big.btnInCard : '没跑'}，`
  + `位置变了 = ${big ? big.btnMoved : '没跑'}；按钮顶边 滚动前 ${big ? big.btnTop0 : '?'}px → `
  + `滚到底 ${big ? big.btnTopAfter : '?'}px）—— 这是用户前后说了**四次**的那件事的真身：`

  + '「n 个服务清单，n 个编辑页里都要有保存按钮」「你的保存按钮一直是在 ext-body……'
  + '不是只有一个全局的按钮了吗」。⛔ 别把中间那一条去掉：去掉之后**一个全局的条**'
  + '（上一版被否决的那个形状）也能让这条绿。')

/* ⑦ 那一段真的被撑开了（几百 px），⛔ 不是 0 / 不是"内容自己"。
   ⚠️ 这条只证"盒子被撑开"，**不**证 `flex:1` —— 见下面 M3 的注。 */
assert(!!big && big.bodyClient > 400 && big.bodyOy === 'auto',
  '⑦ `.ext-body` 在 1440×900 下吃满余高（`clientHeight` 应该是几百）且它是 `overflow-y:auto` 的那一个'
  + `（实得 ${big ? big.bodyClient : '没跑'}px，overflow-y = ${big ? big.bodyOy : '?'}）`)

/* ── 现场 B：三条（🆕 第五十七批）────────────────────────────────────────────
   🔴 两档宽度都要量：**1440 不折、1200 折**（后者才是用户看到的那一副）。
   ⛔ 别只量一档 —— 只量 1440 的话，⑨ 在"永远不折行"的世界里恒绿。 */
const WIDE = 1440, NARROW = 1200
let rw = null, rn = null
if (!noChrome) {
  const a = probeRow(WIDE, 900); rw = a ? JSON.parse(a) : null
  const b = probeRow(NARROW, 900); rn = b ? JSON.parse(b) : null
}
assert(!!rw && !!rn && !!rw.row && !!rn.row,
  '⑧ Chrome 把**两档宽度**下那一行能力包的几何数都写回来了（1440 / 1200 —— '
  + '拿不到 = 页面没加载 / `--dump-dom` 的形状变了）')

/* 🔴 开关贴左：它是**第一个元素子节点**，且左边缘与行的左边缘重合（行左右无内边距）。 */
assert(!!rw && !!rn
  && rw.ids[0] === 'LABEL.ext-toggle' && rn.ids[0] === 'LABEL.ext-toggle'
  && rw.toggle.l === rw.row.l && rn.toggle.l === rn.row.l,
  '⑨ 🔴 开关**独占行首**：两档宽度下 `.ext-sk-row` 的第一个元素子节点都是 `label.ext-toggle`、'
  + '且它的左边缘与行的左边缘重合（实得 1440 首格 = '
  + `${rw ? rw.ids[0] : '没跑'} / left ${rw ? rw.toggle.l + ' vs 行 ' + rw.row.l : '没跑'}，`
  + `1200 首格 = ${rn ? rn.ids[0] : '没跑'} / left ${rn ? rn.toggle.l + ' vs 行 ' + rn.row.l : '没跑'}）—— `
  + '用户：「**只有开关按钮放在左侧**」')

/* 🔴🔴 动作键钉在行尾：**删除那颗的右边缘 == 行的右边缘**，两档都成立。
   ⚠️ 这一条是本批唯一量得到"`margin-left:auto` 在**折行的那一行**上照样生效"的东西 ——
   DOM 顺序对了不等于它在右边。 */
assert(!!rw && !!rn
  && Math.abs(rw.del.r - rw.row.r) <= 1 && Math.abs(rn.del.r - rn.row.r) <= 1
  && rw.edit.l > rw.toggle.r && rn.edit.l > rn.toggle.r,
  '⑩ 🔴🔴 两颗动作键**钉在行尾**：删除那颗的右边缘与行的右边缘重合（±1px），'
  + '**1440 与 1200 两档都成立**（实得 1440 右边缘差 '
  + `${rw ? rw.row.r - rw.del.r : '没跑'}px，1200 差 ${rn ? rn.row.r - rn.del.r : '没跑'}px；`
  + `编辑都在开关右边：${rw ? rw.edit.l > rw.toggle.r : '没跑'} / ${rn ? rn.edit.l > rn.toggle.r : '没跑'}）—— `
  + '用户：「编辑、删除按钮放在**所在行的最右侧**」。折行之后整排甩到下一行行首'
  + '（右边空出几百 px）正是他抱怨的形状，而结构断言与 build 在那副形状下全绿')

/* 🔴 阳性对照：**1200 那一档真的折了**，而 1440 没折。
   少了它，⑩ 在"怎么都不折行"的世界里白过 —— 本仓"没红的用例是空用例"那条铁律。 */
/* ⚠️ 比的是**竖直中心**不是 `top`：这一行 `align-items:center`，而那颗开关（34×20）
   与按钮（41×30）**不一样高** ⇒ 没折行时两者的 `top` 也差几个 px（实测 5px）。 */
const midY = (b) => b.t + b.h / 2
assert(!!rw && !!rn && Math.abs(midY(rw.edit) - midY(rw.toggle)) <= 2
  && midY(rn.edit) - midY(rn.toggle) > 10,
  '⑪ 🔴🔴 阳性对照：**1200 那一档真的折行了**（动作键掉到开关下面一行），'
  + '而 1440 是同一条水平线（实得竖中差 1440 '
  + `${rw ? Math.round(midY(rw.edit) - midY(rw.toggle)) : '没跑'}px / 1200 `
  + `${rn ? Math.round(midY(rn.edit) - midY(rn.toggle)) : '没跑'}px）—— `
  + '不折行的话 ⑩ 是在量一个根本没发生的场景，两条都绿，而屏幕上什么都没变')

console.log(`（临时页面：${tmp}）`)
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  process.exitCode = 1
} else {
  console.log(`\n全部 ${ok.length} 条通过`)
}
try { fs.rmSync(tmp, { recursive: true, force: true }) } catch (e) { /* 临时目录清不掉不算红 */ }

/* ── 变异（`node checks/mutate.js checks/extview_layout_probe.js`）───────────
 * **七条**：M1~M3 第十批（现场 A 的根结构）· M4~M6 第五十七批（现场 B 那一行）·
 * M7 第六十二批（现场 A 的**按钮落点**）。一条对一个坑。
 * ⚠️ 这条检查**自己**跑 Chrome（每条变异 ≈ 4~8 秒：两个现场）。
 */
const MUTATIONS = [
  ['M1 🔴 `.ext-body` 丢掉 `overflow-y:auto`（内容撑破它 ⇒ 滚动条回到 `.ext-view` 上，'
   + '`h2` 又开始跟着滚 —— 这就是改回本次修复之前的样子）',
   '../src/octoever/static/css/agent.css',
   [['.ext-body{flex:1;min-height:0;overflow-y:auto}', '.ext-body{flex:1;min-height:0}']],
   '能滚的只有 `.ext-body` 一处'],

  ['M2 🔴 `.ext-view` 不拆两段了（去掉 `display:flex;flex-direction:column` —— '
   + '`.ext-body` 成了没有高度约束的块 ⇒ 它永远不滚，`.ext-view` 的兜底那条接管）',
   '../src/octoever/static/css/agent.css',
   [['.ext-view{flex:1;min-height:0;display:flex;flex-direction:column;overflow-y:auto;',
     '.ext-view{flex:1;min-height:0;overflow-y:auto;']],
   '**滚到底之后**，`h2` 仍在窗口顶上'],

  /* 🆕 第三条**对着量尺自己**（与 `toolsview_layout_probe.js` 的 M2 同款）：
     证明 ⑤ 那条阳性对照真在干活，⛔ 不是摆设。 */
  ['M3 把"长内容"那个现场换成 **1 张卡**（于是整屏根本滚不动）—— ⑤ 阳性对照必须当场红；'
   + '否则 ②③ 是在"什么都没发生"的世界里**白过**的',
   'checks/extview_layout_probe.js',
   /* ⚠️ 锚点必须**跨行**（写成 `\n` 而不是一行文字）：这条变异的定义就住在本文件里，
      锚点若与代码行逐字相同，它会在文件里命中 **2 次**（代码一次 + 这里一次）⇒
      `--preflight` 当场红。`toolsview_layout_probe.js` 的 M2 是同一个手法。 */
   [['const a = probe(30, 1440, 900); big = a ? JSON.parse(a) : null\n' +
     '  const b = probe(3, 1440, 900);',
     'const a = probe(1, 1440, 900); big = a ? JSON.parse(a) : null\n' +
     '  const b = probe(3, 1440, 900);']],
   '阳性对照'],

  /* 🆕 第五十七批：三条，一条对一个坑。⚠️ `M4` 打的是**真 CSS**（本文件加载的就是它）；
     `M5`/`M6` 打的是**本文件自己的现场**（同 `M3` 的手法）—— 因为那一行的标记是**副本**，
     源码里改什么都不影响这里量到的东西 ⇒ 只能这么证"这两条断言真在干活"。 */
  ['M4 🔴 `.ext-sk-row > .ext-btn:first-of-type` 丢掉 `margin-left:auto`（DOM 顺序还是'
   + '对的 ⇒ 结构断言那一半照样绿）—— 窄屏折行之后整排落到下一行**行首**，右边空出几百 px',
   '../src/octoever/static/css/agent.css',
   [['.ext-sk-row > .ext-btn:first-of-type{margin-left:auto}',
     '.ext-sk-row > .ext-btn:first-of-type{}']],
   '钉在行尾'],

  ['M5 把"折行"那个现场换成 **1440**（于是整行根本不折）—— ⑪ 阳性对照必须当场红；'
   + '否则 ⑩ 是在"从来不折行"的世界里**白过**的',
   'checks/extview_layout_probe.js',
   /* ⚠️ 锚点**跨行**（`\n` 而不是一行文字）—— 同 `M3` 那条注：这个定义就住在本文件里，
      锚点若与代码行逐字相同，`--preflight` 会数到 2 次当场拒收。 */
   [['const WIDE = 1440, NARROW = 1200\n' + 'let rw = null',
     'const WIDE = 1440, NARROW = 1440\n' + 'let rw = null']],
   '阳性对照'],

  ['M6 现场里把开关**挪到行尾**（回到第五十七批之前"开关埋在中间"的顺序）—— ⑨ 必须红：'
   + '用户要的是「只有开关按钮放在左侧」',
   'checks/extview_layout_probe.js',
   [['              <label class="ext-toggle"><input type="checkbox" checked><span></span></label>\n'
     + '              <span class="ext-sk-id mono">pack_web_fetch_long_name</span>',
     '              <span class="ext-sk-id mono">pack_web_fetch_long_name</span>\n'
     + '              <label class="ext-toggle"><input type="checkbox" checked><span></span></label>']],
   '开关**独占行首**'],

  /* 🆕🔄 第六十二批：这条**换掉了**第六十一批那条（它是对着 `.ext-save-bar` 的 `sticky`
     写的，而那条规则现在已经不存在了 —— 见结构检查 ⑩）。
     🔴 它现在打的是本文件**自己的现场**（同 `M3`/`M5`/`M6` 的手法），因为"每张卡一颗按钮"
     这件事只存在于**副本**里：源码里无论怎么改，这把尺子量到的都还是副本摆出来的那一幕。
     ⇒ 只有把副本改回**被用户否决的那个形状**（屏幕级一条 `.ext-save-bar` + 卡头里没有按钮），
     才能证明 ⑥ 真的在盯"归属"。
     ⚠️ 坏形状 = 第六十一批原样：按钮在 `.ext-body` 顶上、每张卡的卡头里干净。
     在那个世界里：结构检查 ⑩ 之外的一切（`build` / SSR 冒烟 / 父元素断言**之外**的几条）
     全绿，而用户看到的就是他第四次抱怨的那一句「不是只有一个全局的按钮了吗」。 */
  ['M7 🔴 保存按钮**搬回屏幕级那一条**（第六十一批被否决的 `.ext-save-bar` 形状复活：'
   + '`.ext-body` 顶上一条、卡头里没有）—— ⑥ 必须当场红；'
   + '少了它，⑥ 在"按钮压根不在卡里"的世界里是**白过**的',
   'checks/extview_layout_probe.js',
   /* ⚠️ 两根锚点都必须**跨行**（`\n` 而不是真的换行）—— 同 `M3` 那条注：这个定义就住在
      本文件里，锚点若与代码行逐字相同，`--preflight` 会数到 2 次当场拒收。 */
   [[`        <div class="ext-srv-box">\n` + `          <div class="ext-card-title ext-srv-title">`,
     `        <div class="ext-save-bar">
          <button type="button" class="ext-btn primary">保存全部更改</button>
        </div>
        <div class="ext-srv-box">\n` + `          <div class="ext-card-title ext-srv-title">`],
    [`    + '<span class="ext-title-actions">'\n`
     + `    + '<button type="button" class="ext-btn primary">'\n`
     + `    + '<svg style="width:18px;height:18px" width="18" height="18" viewBox="0 0 24 24"'\n`
     + `    + ' fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3h18v18H3z"/></svg> 保存</button>'\n`
     + `    + '</span></div>'`,
     `    + '</span></div>'`]],
   '在它自己那张卡的矩形之内'],
]

/* 🔴 **2026-10-01 的两条"没红"记录（⛔ 别当成待补的变异去补）**：
 * 先写下的两条变异是「`.ext-body` 丢掉 `flex:1`」与「丢掉 `min-height:0`」，
 * **实测两条都不红** ⇒ 已删。这不是装置坏了，是**那两句在这里不承重**：
 * `.ext-body` 有 `overflow-y:auto` ⇒ 按 Flexbox 规范，flex item 的 `min-height:auto`
 * **只在 `overflow:visible` 时**才取内容高度，这里本来就解析成 0；而 `flex:1`（basis 0）
 * 与 `flex:0 1 auto`（basis auto）在"它是唯一可压缩项"这一步落回同一个高度。
 * ⚠️ 这与 `.tv-list` 那次「我咋只能看到一条呢」**不同因** —— 那个盒子的上下文里没有
 * `overflow-y:auto`，所以 `flex:1` 那句是真的承重。⛔ 别把那份教训照搬过来。
 * 本屏真承重的是：**`.ext-view` 不再自己滚**（M2）+ **`.ext-body` 上的 `overflow-y:auto`**（M1）。 */
