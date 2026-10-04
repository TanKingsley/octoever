#!/usr/bin/env node
/* 🆕 2026-10-01 第四十八批 · 「编辑能力包」弹窗的布局量尺
 * —— 人工装置（⛔ 不在 `run_all.js` 里，和 `mutate.js` / `toolsview_layout_probe.js` /
 * `extview_layout_probe.js` 一样；它需要本机 Chrome）。
 *
 * ## 它回答什么
 *
 * **（一）「能力包 ID」那一格的输入框，与旁边两格齐平吗？**
 *
 * 缘起：第四十七批把 ① 的那段括注挂到了 `v-if="isNew"` 上（编辑档的标签只剩名字），
 * 方向对，但**我没量过**。第四十八批量了一下 —— 真身是：
 *
 *   弹窗 `width:min(880px,100%)` ⇒ 内容 848px；`.ext-grid` 是**三列**
 *   （`repeat(3,minmax(0,1fr))`）+ gap ⇒ **列宽 276.7px**。
 *   而「能力包 ID（字母/数字/下划线/点/连字符，1-64 位；保存后不可改）」≈ 378px
 *   ⇒ **折成两行（42px）** ⇒ 这一格的输入框比旁边两格**低 21px 整整一行**
 *   （实测 ① top=138 / ②③ top=117）。
 *
 * ⚠️ 这**不是第四十七批造成的**：那段文字改之前**两档都常显** ⇒ ① 一直是折的。
 * 第四十七批只把编辑档那一半修好了。
 *
 * ⇒ 第四十八批的修法：**那段从 `label` 搬到输入框下面**（label 两档都只剩名字，
 *   规矩改由 `.ext-dim` 的说明说，与编辑档那句同一个形状）。
 *
 * 🔴 为什么必须真有这么一把尺子：结构断言断的是"**源码里有没有这一段**"，
 * `build` 不执行、SSR **没有盒模型** —— 「label 折了几行、两个输入框差几像素」
 * 这件事**只有真浏览器量得出来**。而且这个 bug 的三家绿灯恰好都亮着：
 * build 绿、`run_all` 285 条全绿、四条变异全红，屏上只是"这一格低了那么一点"。
 *
 * **（二）🆕 第五十批：④「人工确认与重放」那两行开关名，字号是哪一档？**
 *
 * 缘起（用户原话）：「人工确认与重放的几个字段的文字提示字体是不是有点太大了啊」。
 * 一量：**16px / 700** —— 而同屏字段标签是 12px、组标题是 13px。
 * 真身是**一条子选择器被打断**：`.ext-field>label{font-size:12px}` 只认直系子节点，
 * 而第四十五批为把 `?` 挪到 `<label>` **外面**（`<button>` 落在 `<label>` 里时，
 * 点它是想读说明、结果先把开关切了）在中间加了一层 `.ext-inline` ⇒ 那个 `label`
 * 掉出直系 ⇒ 回落到 `body` 那一档。`git show HEAD:` 对得上：改之前
 * `<div class="ext-field"><label>…` 是直系、12px（本仓文档里那句"那个 `<span>`
 * 继承 `.ext-field>label` 的全部样式"就是这个依赖，被那一批静默切断）。
 * 第五十批按**用户拍板**落到 **13px**（跟同屏 `.ext-sk-check` 那排复选行同档）。
 *
 * ## 做法（三步，产物全在 `os.tmpdir()`，⛔ 不落进仓库）
 *
 * 1. 拼**一个**页面：真 `agent.css` + **五份标记副本**（新建档 / 编辑档 / **阳性对照** /
 *    **真形状的开关行** / **坏形状的开关行**）+ 一段量尺脚本
 *    （把所有现场的量写进 `<title>`）；
 * 2. 交给本机 Chrome 无头跑一次（`--dump-dom`）；
 * 3. 断言**八条**（见下）。
 *
 * ⚠️ **它是副本、不是本体**（真组件要登录 + 真数据）。那几份标记必须与
 * `src/components/ExtSkillForm.vue` **同形**：① 那一格是 `label` 只剩名字 +
 * `<input>` + `.ext-dim` 的说明**在它后面**；④ 那一行是
 * `.ext-field > .ext-inline > label > span.ext-inline > (label.ext-toggle + strong)`。
 * 改了那两处就回来改这里。
 *
 * 🔴 **阳性对照是这份文件最值钱的地方**（两份：① 用长 `label` 那份；④ 用
 * **只换掉包装类名**那份）。少了它们，前面的断言可能在"这把尺子根本量不出这个 bug"
 * 的世界里**白过** —— 而那正是本地产出假绿的标准姿势。
 * ⚠️ ④ 的第 ⑥ 条判据是"**两行名字的字号 == 同屏复选行的字号**"，⛔ **不是**写死
 * 一个 13px：档位取值归用户拍板与 `tests/test_agent_css_scale.py` 的闭集管，
 * 这把尺子只管"它们是不是同一档"（换档位那天不该假红）。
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
    + String(e && e.message ? e.message : e).split('\n').join(' '))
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

/* ── 三份标记副本 ───────────────────────────────────────────────────────────
   ⚠️ ① 那一格**逐字对着 `ExtSkillForm.vue` 抄**：`label` 只有名字、
   `<input>` 紧跟其后、说明在输入框**后面**。⛔ 别"顺手美化"这份副本 ——
   副本一漂，量出来的就不是屏上那个东西了（`extview_layout_probe.js` 同一条纪律）。

   `ruleInLabel` 打开 ⇒ 长 `label`（**第四十七批的形状**，阳性对照用）；
   关着 ⇒ 本批的形状（短 `label` + 输入框后面的说明）。 */
function fieldNo1(ruleInLabel) {
  const label = ruleInLabel
    ? '能力包 ID（字母/数字/下划线/点/连字符，1-64 位；保存后不可改）'
    : '能力包 ID'
  const note = ruleInLabel ? '' : `
        <div class="ext-dim" style="margin-top:4px">
          字母/数字/下划线/点/连字符，1-64 位；保存后不可改
        </div>`
  return `      <div class="ext-field"><label>${label}</label>
        <input class="mono" value="law_search">${note}
      </div>`
}
function scene(ruleInLabel, note2) {
  /* 🔴 2026-10-04（批 15 收尾）：这一格原先摆的是 `<select><option>`（1:1 时代的形状）——
     那个形状**在批 15 之后已经不存在了**，于是这把尺子在量一个屏上没有的东西：
     真实的 label 拆成了多长、控件推没推下去，它一概量不到。
     ⇒ 现在逐字照 `ExtSkillForm.vue` 的真实结构摆：多选复选框列表 + 孤儿标记 + 手填那一格。
     ⚠️ **刻意只摆三格**（真组件在"包里 ≥2 个工具"时还会多出一格"聚焦哪一个"的下拉）：
     这把尺子量的是"三格齐不齐"，四格会改变列宽、与 ②③ 记下的 276.7px 那个基线不可比。
     ⚠️ 本段住在模板串里 —— ⛔ 别在这段注释里写字面反引号（一写就提前闭合）。 */
  return `<div class="ext-sk-modal">
    <div class="ext-sk-body"><div class="ext-sk-group">
      <div class="ext-grid">
${fieldNo1(ruleInLabel)}
        <div class="ext-field"><label>封装的远端工具</label>
          <div class="ext-inline">
            <label class="ext-sk-check"><input type="checkbox" checked><span>law_search</span></label>
            <label class="ext-sk-check"><input type="checkbox"><span>law_detail</span>
              <em class="ext-dim">（本次检测的清单里没有 ⇒ 孤儿）</em></label>
          </div>
          <div class="ext-dim" style="margin-top:4px">
            可多选 —— 这个包封装勾选的<strong>全部</strong>工具（手填的也算一个）。
          </div>
          <input class="mono" style="margin-top:4px"
                 placeholder="再手填一个远端工具名（照检测结果里的名字填；没有就留空）">
        </div>
        <div class="ext-field"><label>界面上的名称（留空 = 用 ID 显示）</label>
          <input placeholder="如 法规检索">${note2}</div>
      </div>
    </div></div>
  </div>`
}

/* 编辑档那句长说明（`.ext-dim`，三行）—— 它**必须**在输入框之后，
   所以③ 也一起量：证明"说明在下面"不会把控件推走。 */
const NOTE_EDIT = `
        <div class="ext-dim" style="margin-top:4px">
          🔴 保存后不可改 —— 它被拼进工具名 <code>mcp__服务__包</code>，
          而那个名字是缓存键 / 审计文本 / 成本归属共用的同一把钥匙，
          改它等于换了一个工具，不是"重命名"。
        </div>`

/* 🆕 2026-10-01 第五十批：④「人工确认与重放」那一行（拿第一行量，两行同形）。
   `wrap` = 那层包装的**类名** —— 真组件里是 `ext-inline`（第四十五批为给 `?` 让位加的），
   而 `agent.css` 那条 `.ext-field>.ext-inline>label` 正是命中它。
   `ext-inline-x` = **阳性对照**用的坏形状：结构一模一样、只差一个类名 ⇒ 那条规则
   **静默不匹配** ⇒ 字号回到 `body` 那一档。少了这个对照，⑥ 完全可能在
   "这把尺子量不出这件事"的世界里白过（本文件头那条纪律）。
   `withRef` 决定要不要摆一个 `.ext-sk-check` 复选行当**参照物**（用户拍板的是
   "跟复选行同档"，所以量的是**两者相等**，⛔ 不是写死 13px）。 */
function flagRow(wrap, withRef) {
  const ref = withRef
    ? `
      <div class="ext-inline" style="margin-bottom:6px">
        <label class="ext-sk-check"><input type="checkbox"><span>去重</span></label>
      </div>`
    : ''
  return `<div class="ext-sk-modal"><div class="ext-sk-body"><div class="ext-sk-group">
      <div class="ext-sk-gtitle">人工确认与重放</div>${ref}
      <div class="ext-field">
        <div class="${wrap}">
          <label>
            <span class="ext-inline">
              <label class="ext-toggle"><input type="checkbox"><span></span></label>
              <strong>每次调用都要人先点头（人工确认）</strong>
            </span>
          </label>
          <button type="button" class="tools-hint-btn">?</button>
        </div>
      </div>
    </div></div></div>`
}

function page(cssHref) {
  return `<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="${cssHref}">
<title>probe</title></head><body style="margin:0">
<!-- 🔴 三个现场**必须**包在一个块级容器里：agent.css:172 那条
     body{height:100vh;display:flex;overflow:hidden} —— 把它们直接挂在 body 下，
     它们就成了**并排的 flex item**，每个被挤到 ~248px（真值是 880px）⇒
     量出来的"三格齐不齐"是在一个**被挤扁的容器**里得出的，与屏上无关。
     ⚠️ 这正是下面 ① 那条断言存在的理由（它第一次跑就是这么红的）。
     ⚠️ 本注释里⛔ 不许出现反引号 —— 它住在 JS 模板串里，一个反引号就提前闭合。
     （本仓已记过这条债：模板串注释里的字面量脚本结束标签同理，见 preview-debug-panel。） -->
<div id="scenes" style="display:block;width:100%">
<div id="s-new">${scene(false, '')}</div>
<div id="s-edit">${scene(false, NOTE_EDIT)}</div>
<div id="s-bad">${scene(true, '')}</div>
<!-- 🆕 第五十批：④ 那两行开关名的字号。s-flag = 真形状（带 .ext-inline），
     s-flagbad = 阳性对照（同一个结构、只把类名换掉 ⇒ 那条规则不命中）。
     ⚠️ 这段住在 page() 的模板串里 —— ⛔ 里面不许出现反引号（一个字面反引号就提前闭合，
     与上面那条既定注释同一条债）。 -->
<div id="s-flag">${flagRow('ext-inline', true)}</div>
<div id="s-flagbad">${flagRow('ext-inline-x', false)}</div>
</div>
<script>
/* 控件区起点 = label 之后的**第一个元素**，⛔ 不是"第一个 input/select"。
   🔴 2026-10-04（批 15 收尾）改的口径：那一格的第一颗控件是**复选框**（住在
   .ext-inline 里），复选行的盒顶与裸 input 天然差 1.5px（不同的控件、不同的行盒）
   ⇒ 拿"第一个 input/select"量，会把「**换了一种控件**」误报成「低一行」，
   而这把尺子要判的恰恰是**整行**的位移（21px 那一档）。
   ⚠️ 本段住在 page() 的模板串里 —— ⛔ 不许出现反引号（与上面那条既定注释同一条债，
   本文件刚才就是在这里踩的：一个反引号直接把模板闭合掉、整个脚本起不来）。 */
function ctrlStart(f) {
  const kids = [...f.children]
  const i = kids.findIndex(el => el.tagName === 'LABEL')
  const n = i >= 0 ? kids[i + 1] : null
  return n ? +n.getBoundingClientRect().top.toFixed(1) : NaN
}

/* 每个现场量三件事：每格 label 的高度、每格控件区的 top、列的宽度。
   判据是"三格一不一样"，⛔ 不是某个绝对值（换字号/换宽度都不该红）。 */
function measure(root) {
  const fields = [...root.querySelectorAll('.ext-grid .ext-field')]
  return {
    cols: fields.length,
    labelH: fields.map(f => +f.querySelector('label').getBoundingClientRect().height.toFixed(1)),
    ctrlTop: fields.map(ctrlStart),
    colW: fields.length ? +fields[0].getBoundingClientRect().width.toFixed(1) : 0,
    modalW: +root.getBoundingClientRect().width.toFixed(1),
  }
}
const out = {}
for (const [k, id] of [['new', 's-new'], ['edit', 's-edit'], ['bad', 's-bad']]) {
  out[k] = measure(document.getElementById(id))
}
/* 🆕 第五十批：④ 那两行名字的算出来的字号（getComputedStyle ⇒ 拿到的是
   **层叠之后**的值，不是源码里写的那个 —— 这正是本批要量的东西），外加一枚参照物。
   ⚠️ 必须用 window.getComputedStyle 而不是 el.style.fontSize：后者只读**行内**样式，
   对这两行**恒为空串** ⇒ 又是一条恒绿的假断言。
   ⚠️ 本段同样住在 page() 的模板串里 —— ⛔ 不许出现反引号。 */
function fontOf(el) { return el ? window.getComputedStyle(el).fontSize : 'n/a' }
function flagMeasure(root) {
  return {
    name: fontOf(root.querySelector('.ext-field .ext-inline strong')),
    ref: fontOf(root.querySelector('.ext-sk-check')),
  }
}
out.flag = flagMeasure(document.getElementById('s-flag'))
out.flagbad = flagMeasure(document.getElementById('s-flagbad'))
document.title = 'RESULT' + JSON.stringify(out).replace(/&/g, '\\u0026').replace(/</g, '\\u003c')
</script></body></html>`
}

const chrome = findChrome()
if (!chrome) {
  console.log('  ✗ 🔴 找不到本机 Chrome —— 这把量尺**需要真浏览器**（盒模型）。'
    + '⛔ 不静默跳过：跳过 = 假绿。装一个，或设 `CHROME_PATH`。')
  process.exitCode = 1
} else {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'skformprobe-'))
  const html = path.join(tmp, 'probe.html')
  fs.writeFileSync(html, page('file://' + CSS), 'utf8')

  const r = spawnSync(chrome, ['--headless', '--disable-gpu', '--no-sandbox',
    '--window-size=1280,900', '--dump-dom', 'file://' + html],
    { encoding: 'utf8', timeout: 120000, maxBuffer: 64 * 1024 * 1024 })
  const dom = r.stdout || ''
  const m = /<title>RESULT([\s\S]*?)<\/title>/.exec(dom)
  let data = null
  if (m) {
    try {
      data = JSON.parse(m[1].replace(/&quot;/g, '"').replace(/&amp;/g, '&')
        .replace(/&lt;/g, '<').replace(/&gt;/g, '>'))
    } catch (e) { data = null }
  }

  const S = data || {}
  const N = S.new || null, E = S.edit || null, B = S.bad || null
  const desc = s => (s ? `列宽 ${s.colW} / label 高 [${s.labelH}] / 控件 top [${s.ctrlTop}]` : '没量到')
  const uniq = a => new Set(a || []).size

  assert(!!N && N.cols === 3 && N.modalW > 800,
    '① 页面**按真弹窗的宽度铺出来了**（`.ext-grid` 里三格、弹窗宽 > 800，实得 '
    + `${N ? N.cols : '没跑'} 格 / ${N ? N.modalW : '?'}px）—— 🔴 这一条不是形式主义：`
    + '本文件**第一次跑就是红的**（弹窗只量到 248px）—— 三个现场直接挂在 `body` 下，'
    + '而 `agent.css` 里 `body{display:flex}` ⇒ 它们成了并排的 flex item、被挤扁。'
    + '⚠️ 在那种页面上"三格齐不齐"**照样量得出一个数**，只是与屏上无关 —— '
    + '这正是本仓假绿的标准姿势（尺子装瞎，判据全过）')

  assert(!!N && uniq(N.labelH) === 1,
    `② 🔴 **新建档**三格的 \`label\` **一样高**（都是单行）—— ${desc(N)}。`
    + '⛔ 只要 ① 那格还带着那段括注，它在 276.7px 的列里就折成两行，'
    + '而屏上看着只是"标签长了一点"')

  assert(!!N && uniq(N.ctrlTop) === 1,
    `③ 🔴🔴 **新建档**三格的**控件区起点** top 逐格相同（实得 ${N ? uniq(N.ctrlTop) : '?'} 个不同的值）—— `
    + `${desc(N)}。差一个 label 行高（这儿是 21px）就是"能力包 ID 那格比旁边低一行"，`
    + '而这个 bug 的三家绿灯**全亮着**：build 绿、结构断言全绿、变异全红')

  assert(!!E && uniq(E.ctrlTop) === 1 && uniq(E.labelH) === 1,
    `④ **编辑档**同样齐平（回归面：⛔ 别修好一个档、坏掉另一个）—— ${desc(E)}`)

  /* 🔴🔴 **阳性对照**：把第四十七批那个形状原样摆回去，这把尺子**必须**量得出不齐平。
     少了这条，②③ 完全可能是"尺子是瞎的"而白过（本仓假绿的标准姿势）。 */
  assert(!!B && uniq(B.ctrlTop) === 2 && uniq(B.labelH) === 2,
    '⑤ 🔴🔴 **阳性对照**：长 `label` 那个现场**必须**量到"不齐平"（label 两种高度、'
    + `控件两种 top）—— 实得 label ${B ? uniq(B.labelH) : '?'} 种 / top ${B ? uniq(B.ctrlTop) : '?'} 种`
    + `；${desc(B)}。⛔ 这条红了说明**这把尺子在装瞎**，②③④ 三条全部作废`)

  /* ══ 🆕 2026-10-01 第五十批：④ 那两行开关名的**字号**（⑥⑦⑧）══════════════
     用户原话：「人工确认与重放的几个字段的文字提示字体是不是有点太大了啊」。
     真身：`.ext-field>label{font-size:12px}` 是**子选择器**，而第四十五批为给 `?` 让位
     加的那层 `.ext-inline` 把 `label` 顶出了直系 ⇒ 掉档到 `body` 的 **16px/700**
     （同屏字段标签 12px、组标题 13px）。第五十批按用户拍板落到 13px。
     🔴 这里是本仓**唯一**量得出这件事的地方：结构断言看的是"源码里有没有那条规则"、
     build 与 SSR **根本没有层叠** —— 规则写了但**类名拼错**的世界里，三家全绿。 */
  const F = S.flag || null, FB = S.flagbad || null
  const fdesc = s => (s ? `名字 ${s.name} / 参照 ${s.ref}` : '没量到')

  assert(!!F && F.ref === '13px' && F.name === F.ref,
    '⑥ 🔴🔴 ④ 那两行名字的字号**等于同屏复选行 `.ext-sk-check`**（用户拍板「跟复选行同档」）'
    + `—— 实得 ${fdesc(F)}。⛔ 判据是"两者相等"，**不是**写死一个 13px：`
    + '档位该是多少归用户拍板与 `tests/test_agent_css_scale.py` 的闭集管，'
    + '这里只管"它们是不是同一档"')

  /* 🔴🔴 **阳性对照**：同一个结构、只把包装的类名换掉（规则静默不匹配）——
     这把尺子**必须**量得出两个不同的字号。少了它，⑥ 完全可能在
     "这段 CSS 根本没生效、量到的本来就是 body 那一档"的世界里白过。 */
  assert(!!FB && !!F && FB.name !== F.name,
    '⑦ 🔴🔴 **阳性对照**：把包装的类名换掉（`.ext-inline` ⇒ `.ext-inline-x`）之后，'
    + `量到的字号**必须**不同 —— 实得 真形状 ${F ? F.name : '?'} / 坏形状 ${FB ? FB.name : '?'}`
    + `；${fdesc(FB)}。⛔ 这条红了说明**这把尺子量不出"规则没命中"**这件事，⑥⑧ 全部作废`)

  assert(!!F && F.name !== '16px',
    `⑧ 🔴 而且它**不是 body 那一档**（实得 ${F ? F.name : '?'}）—— 16px/700 正是本批`
    + '开工前那两行的样子（第四十五批那个回归），它与旁边 12px 的字段标签并排看'
    + '"像正文、不像标签"，而结构断言 / build / SSR 三家全绿')

  console.log(`（临时页面：${html} —— Chrome ${r.status === 0 ? '正常退出' : '退出码 ' + r.status}）`)
  console.log(ok.map(m => '  ✓ ' + m).join('\n'))
  if (fail.length) {
    console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
    process.exitCode = 1
  } else {
    console.log(`\n全部 ${ok.length} 条通过`)
  }
  try { fs.rmSync(tmp, { recursive: true, force: true }) } catch (e) { /* 临时目录清不掉不算红 */ }
}

/* ── 变异（`node checks/mutate.js checks/skillsform_layout_probe.js`）────────
 * 六条，一条对一个坑（M1–M3 守 ① 的齐平，M4–M6 守 ④ 的字号）。
 * ⚠️ 这条检查**自己**跑 Chrome（每条变异 ≈ 3~6 秒）。
 */
const MUTATIONS = [
  /* 🔴🔴 **本批最值钱的一条**：把 ① 的说明**塞回 `label`** —— 那正是第四十七批的形状。 */
  ['M1 🔴🔴 把 ① 那句规矩**塞回 `label`**（`label` 只剩名字 ⇒ 带上整段括注）—— '
   + '那就是第四十七批的形状：label 折成两行，输入框比旁边两格低一整行',
   'checks/skillsform_layout_probe.js',
   [["  const label = ruleInLabel\n    ? '能力包 ID（字母/数字/下划线/点/连字符，1-64 位；保存后不可改）'\n    : '能力包 ID'\n",
     "  const label = ruleInLabel\n    ? '能力包 ID（字母/数字/下划线/点/连字符，1-64 位；保存后不可改）'\n    : '能力包 ID（字母/数字/下划线/点/连字符，1-64 位；保存后不可改）'\n"]],
   /* ⚠️ 红判据是**断言②那句**里的词（`一样高` 只出现在 ②，③ 是"top 逐格相同"、
      ④ 是"齐平"、⑤ 是"不齐平"）—— ⛔ 别拿"某个数值"当判据：换字号就会假红。
      本文件第一次跑时这条写成了一个**文件里不存在的串** ⇒ 变异装置判它"没达到必须红"，
      而**实际它红了**（红的是 ②）。这就是"判据写错"与"没红"长得一样的那种坑。 */
   '一样高'],

  /* 🔴 **说明挪到输入框之前** —— 同样是"把输入框推下去一整行"，
     而屏上看着只是"说明放在上面、也挺合理"。 */
  ["M2 🔴 把 ① 的说明**挪到 `<input>` 之前**（`.ext-field` 是纵向 flex ⇒ 输入框当场被推下去）",
   'checks/skillsform_layout_probe.js',
   [["        <input class=\"mono\" value=\"law_search\">${note}\n",
     "        ${note}<input class=\"mono\" value=\"law_search\">\n"]],
   'top 逐格相同'],

  /* 🆕 第三条**对着量尺自己**（与 `toolsview_layout_probe.js` 的 M2、
     `extview_layout_probe.js` 的 M3 同款）：证明 ⑤ 那条阳性对照真在干活，⛔ 不是摆设。 */
  ['M3 把**阳性对照**那个现场也换成短 `label`（于是三个现场全齐平）—— ⑤ 必须当场红；'
   + '否则 ②③④ 是在"这把尺子量不出这个 bug"的世界里**白过**的',
   'checks/skillsform_layout_probe.js',
   [["<div id=\"s-bad\">${scene(true, '')}</div>", "<div id=\"s-bad\">${scene(false, '')}</div>"]],
   '阳性对照'],

  /* ══ 🆕 2026-10-01 第五十批：④ 那两行开关名的字号（M4–M6）════════════════
     🔴 这一批的坏形状**全都长得像修好了**：`agent.css` 那条规则还在、模板里那两层
     div 也还在，只是**互不匹配**（或者参照物自己拼错了）⇒ 字号静默回到 16px。
     ⛔ 所以下面这几条一条都不能少 —— 它们证明的是"这把尺子量得出规则没命中"。 */

  /* 🔴 **类名拼错一个字母**：规则还在、注释还在，实际一条都不命中。 */
  ['M4 🔴 把真形状那层包装的类名**拼错一个字母**（`ext-inline` ⇒ `ext-inlin`）—— '
   + '`agent.css` 那条规则还在（结构断言照旧绿），但**子选择器不再命中** ⇒ '
   + '字号静默回到 16px；⑥ 必须当场红',
   'checks/skillsform_layout_probe.js',
   [["<div id=\"s-flag\">${flagRow('ext-inline', true)}</div>",
     "<div id=\"s-flag\">${flagRow('ext-inlin', true)}</div>"]],
   '跟复选行同档'],

  /* 🆕 第四条**对着量尺自己**（同 M3）：证明 ⑦ 那条阳性对照真在干活。 */
  ['M5 把**阳性对照**也换成能命中的类（`ext-inline-x` ⇒ `ext-inline`）—— 两个现场量到'
   + '同一个字号，⑦ 必须当场红；否则 ⑥⑧ 是在"这把尺子量不出规则没命中"的世界里**白过**的',
   'checks/skillsform_layout_probe.js',
   [["<div id=\"s-flagbad\">${flagRow('ext-inline-x', false)}</div>",
     "<div id=\"s-flagbad\">${flagRow('ext-inline', false)}</div>"]],
   '这把尺子量不出'],

  /* 🔴 **参照物自己拼错**：`.ext-sk-check` ⇒ `.ext-sk-chek` ⇒ 参照那一枚退回 16px，
     "两者相等"当场不成立。它守的是尺子自身——参照物一瞎，⑥ 就变成拿 16px 去比 16px。 */
  ['M6 🔴 **参照物自己拼错一个字母**（`.ext-sk-check` ⇒ `.ext-sk-chek`）—— 参照那一枚'
   + '退回 `body` 那一档，"两者相等"于是拿 16px 去比 13px；⑥ 必须当场红',
   'checks/skillsform_layout_probe.js',
   [["<label class=\"ext-sk-check\"><input type=\"checkbox\"><span>去重</span></label>",
     "<label class=\"ext-sk-chek\"><input type=\"checkbox\"><span>去重</span></label>"]],
   '两者相等'],
]
