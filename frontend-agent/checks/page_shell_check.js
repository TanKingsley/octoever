// 结构性核对：智能调度七屏的**页面壳 / 卡面 / 灰字 / 在途反馈 / 键盘可达**
// （2026-11-07，全局 UI 优化批 4）。设计稿：`docs/agent-ui-global-optimization.md` §5。
//
// ## 为什么要有这份
//
// 批 1~3 把七屏的「标题 / 说明 / 卡面 / 次要文字 / 异步按钮」各收成**一份**，
// 但收口之后它们**没有任何闸门**——谁来把其中一处改回按屏写，其余检查**全绿**。
// 这五类事一旦漂回去都是静默的：
//   ① **页面壳抄回按屏写**：五屏各一条 `.*-view h2` / `>p` ⇒ 改一处漏两处，
//      而且漂成两档下边距（16 / 14）时屏与屏之间只差 2px，肉眼看不出来；
//   ② **两档灰字又并成一档**：整句解释（12px）与行内元数据（11px）合并，
//      报告屏大量 `.rpt-*>.tk-dim{font-size:11px}` 覆盖会被一并抬档 —— 原型那屏跟着变；
//   ③ **卡面拆回四份真值**：圆角 / 内边距 / 描边任一回到按屏写，同一个模块里
//      "卡"又长四样，而构建、渲染、别处的判据都不报错；
//   ④ **在途反馈被删**（批 3）：任务屏刷新退回 `load(true)`（静默，界面一字不变）、
//      效果评估停止键在途不置灰 —— 慢网下人以为没点上，会再点一次；
//   ⑤ **键盘可达被撤**（批 4）：主从两栏的行删掉 `tabindex` / `role` / `Enter`，
//      键盘用户又只能 Tab 到行尾那两颗按钮，选不中"看哪一份"。
//
// ⚠️ 本脚本只读仓库文件，不写任何东西。
// ⚠️ 模板判据走 `@vue/compiler-sfc` 的 AST，⛔ 不拿正则扫源码：`<h2>` 也出现在注释里
//    （`ToolsView` 的说明就有），正则会把注释里的字当成结构。
//    ⚠️ `descriptor.template.ast` 是 `type:0` 的容器（不是元素）—— 从它往下走，
//    ⛔ 别把"容器是元素"当前提（`vue-sfc-template-ast-root` 那个坑）。
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
const { parse } = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

let bad = 0
function assert(cond, msg) {
  if (!cond) { bad++; console.log('  🔴 ' + msg) } else { console.log('  ✅ ' + msg) }
}

/* 变异清单（`node checks/mutate.js checks/page_shell_check.js` 读它）。
   ⚠️ `mutate.js` 是**改真文件再立刻还原文**（无 `/tmp` 副本）；跑之前先 `--preflight`。
   ⚠️ CSS 在**仓根** ⇒ 目标路径带 `../`（按 `path.resolve(ROOT, target)` 解析）。
   ⚠️ 红串写**第一条**被它打红的判据里的编号；写错位装置会判「红了，但红的不是这条」。 */
const MUTATIONS = [
  ['P1 任务屏标题脱壳（页面壳搬回按屏写的第一步）', 'src/views/TasksView.vue',
    [['<h2 class="page-title">任务</h2>', '<h2 class="tk-title">任务</h2>']],
    'Ⓟ1'],
  ['P2 `.page-title` 字号漂移（22 → 20）', '../src/octoever/static/css/agent.css',
    [['.page-title{font-size:22px;', '.page-title{font-size:20px;']],
    'Ⓟ2'],
  ['P3 `.page-intro` 下边距漂回 14px（屏与屏只差 2px，看不出来）', '../src/octoever/static/css/agent.css',
    [['.page-intro{font-size:13px;color:var(--c-text-muted);line-height:1.75;margin-bottom:16px}',
      '.page-intro{font-size:13px;color:var(--c-text-muted);line-height:1.75;margin-bottom:14px}']],
    'Ⓟ3'],
  ['P4 统计屏标题按屏再写一条（共用壳退回"抄三处"）', '../src/octoever/static/css/agent.css',
    [['.page-intro{font-size:13px;color:var(--c-text-muted);line-height:1.75;margin-bottom:16px}',
      '.page-intro{font-size:13px;color:var(--c-text-muted);line-height:1.75;margin-bottom:16px}\n.stats-view h2{font-size:22px}']],
    'Ⓟ5'],
  ['P5 `.ext-dim` 另起一条 11px（两档灰字并成一档的半边）', '../src/octoever/static/css/agent.css',
    [[".stv-dim,.skv-dim,.ev-dim,.ext-dim{font-size:12px;color:var(--c-text-muted);line-height:1.75}",
      ".stv-dim,.skv-dim,.ev-dim,.ext-dim{font-size:12px;color:var(--c-text-muted);line-height:1.75}\n.ext-dim{font-size:11px}"]],
    'Ⓟ8'],
  ['P6 卡面拆屏（`.skv-card` 从四类并列里掉出去）', '../src/octoever/static/css/agent.css',
    [['.ext-card,.stv-card,.skv-card,.ev-card{border-radius:var(--radius);padding:14px 18px;',
      '.ext-card,.stv-card,.ev-card{border-radius:var(--radius);padding:14px 18px;']],
    'Ⓟ10'],
  ['P7 `.skv-card` 重新声明圆角（四份真值的第一份）', '../src/octoever/static/css/agent.css',
    [['.skv-card{background:var(--c-surface);margin-bottom:14px}',
      '.skv-card{background:var(--c-surface);margin-bottom:14px;border-radius:var(--radius-sm)}']],
    'Ⓟ11'],
  ['P8 `.stv-card` 改成不透明白底（背景光晕被切出一条硬缝）', '../src/octoever/static/css/agent.css',
    [['.stv-card{background:color-mix(in srgb,var(--c-surface) 74%,transparent);',
      '.stv-card{background:var(--c-surface);']],
    'Ⓟ12'],
  ['P9 任务屏刷新退回静默路径（点下去到回来界面一字不变）', 'src/views/TasksView.vue',
    [['@click="refreshNow"', '@click="load(true)"']],
    'Ⓟ16'],
  ['P10 刷新在途不换字（转圈有了，字还是「刷新」）', 'src/views/TasksView.vue',
    [["{{ refreshing ? '刷新中…' : '刷新' }}", "{{ '刷新' }}"]],
    'Ⓟ17'],
  ['P11 效果评估停止键在途不置灰（还能再点）', 'src/views/EvalView.vue',
    [[`:disabled="stopping === String(r.id)" @click="stopRun(r.id)"`, '@click="stopRun(r.id)"']],
    'Ⓟ19'],
  ['P12 停止在途不换字（在途与静止长得一样）', 'src/views/EvalView.vue',
    [["stopping === String(r.id) ? '停止中…' : '停止'", "'停止'"]],
    'Ⓟ20'],
  ['P13 `stopRun` 不清在途标记（一回失败就永久灰）', 'src/views/EvalView.vue',
    [["    stopping.value = ''\n", '\n']],
    'Ⓟ21'],
  ['P14 文件屏的行删掉 `tabindex`（键盘选不中"看哪一份"）', 'src/views/FilesView.vue',
    [['role="button" tabindex="0" @click="pick(r)"', 'role="button" @click="pick(r)"']],
    'Ⓟ22'],
  ['P15 可用能力的行删掉 `Enter`（能 Tab 到，按了没反应）', 'src/views/ToolsView.vue',
    [['@click="selName = t.name" @keydown.enter.prevent="selName = t.name"',
      '@click="selName = t.name"']],
    'Ⓟ23'],
  ['P16 焦点环删掉（Tab 得到，看不见停在哪）', '../src/octoever/static/css/agent.css',
    [['.fl-main:focus-visible,.tv-row:focus-visible{outline:2px solid var(--c-accent);outline-offset:-2px}',
      '.fl-main:focus-visible{outline:none}']],
    'Ⓟ24'],
  ['P17 焦点环写死一个 hex（浅色全绿，深色主题里与底色撞成一团）', '../src/octoever/static/css/agent.css',
    [['.fl-main:focus-visible,.tv-row:focus-visible{outline:2px solid var(--c-accent);outline-offset:-2px}',
      '.fl-main:focus-visible,.tv-row:focus-visible{outline:2px solid #3b82f6;outline-offset:-2px}']],
    'Ⓟ27'],
  ['P18 `.tk-btn.sm` 规则被删（25 处按钮又按默认尺寸渲染，类名撒谎）', '../src/octoever/static/css/agent.css',
    [['.tk-btn.sm{padding:3px 8px;font-size:11px;gap:var(--space-1)}\n', '']],
    'Ⓟ30'],
  ['P19 空态 `.tight` 档漂回 20px（六种留白的第一种回来）', '../src/octoever/static/css/agent.css',
    [['.empty-fill.tight{padding:18px 0}', '.empty-fill.tight{padding:20px 0}']],
    'Ⓟ28'],
  ['P20 一处空态又写回内联 padding（三档被绕开）', 'src/views/EvalView.vue',
    [['<div v-if="!setId" class="empty-fill tight">',
      '<div v-if="!setId" class="empty-fill" style="padding:18px 0">']],
    'Ⓟ29'],
  ['P21 按钮焦点环改 none（Tab 得到、看不见停在哪）', '../src/octoever/static/css/agent.css',
    [['.tk-btn:focus-visible{outline:2px solid var(--c-accent);outline-offset:2px}',
      '.tk-btn:focus-visible{outline:none}']],
    'Ⓟ31'],
  ['P22 `<summary>` 焦点环改 none（折叠卡键盘不可见）', '../src/octoever/static/css/agent.css',
    [['summary:focus-visible{outline:2px solid var(--c-accent);outline-offset:-2px}',
      'summary:focus-visible{outline:none}']],
    'Ⓟ31'],
  ['P23 对话屏标题下边距漂回 2px（切标签时版面跳 2px）', '../src/octoever/static/css/agent.css',
    [['.chat-head h2{font-size:22px;font-weight:700;letter-spacing:-0.5px;margin-bottom:4px}',
      '.chat-head h2{font-size:22px;font-weight:700;letter-spacing:-0.5px;margin-bottom:2px}']],
    'Ⓟ32'],
  ['P24 外部工具的警告胶囊又换回 `color-mix 14%`（同语义两档重量）', '../src/octoever/static/css/agent.css',
    [['.ext-badge.warn{background:var(--c-warning-light);color:var(--c-warning-text)}',
      '.ext-badge.warn{background:color-mix(in srgb, var(--c-warning) 14%, transparent);color:var(--c-warning-text)}']],
    'Ⓟ33'],
  ['P25 `.tk-btn` 的过渡退回 `all`（布局属性也一起动）', '../src/octoever/static/css/agent.css',
    [['font-size:12px;cursor:pointer;transition:color .15s,background .15s,border-color .15s,box-shadow .15s,opacity .15s,transform .15s}',
      'font-size:12px;cursor:pointer;transition:all .15s}']],
    'Ⓟ34'],
  ['P26 对话屏空态撤掉图标（七屏又变回"两行灰字一个样"）', 'src/views/ChatView.vue',
    [['<div class="empty-ico" v-html="Icons.sparkle"></div>',
      '<div class="empty-ico-x" v-html="Icons.sparkle"></div>']],
    'Ⓟ35'],
  ['P27 空态图标尺寸去掉 `!important`（被 `I()` 的内联 18px 盖掉，看着像没生效）',
    '../src/octoever/static/css/agent.css',
    [['.empty-fill .empty-ico svg{width:36px!important;height:36px!important}',
      '.empty-fill .empty-ico svg{width:36px;height:36px}']],
    'Ⓟ36'],
  ['P29 🔴 底部标签栏的 `!important` 被拿掉（`setCollapsed()` 的内联宽度压回来 ⇒ '
    + '手机上侧栏仍是 50px 竖条、底部栏散架）', '../src/octoever/static/css/agent.css',
    [['.sidebar,.sidebar.collapsed{width:100%!important;',
      '.sidebar,.sidebar.collapsed{width:100%;']],
    'Ⓟ39'],
  ['P30 🔴 label 的 `isPhone` 放行被删（窄窗收起侧栏时底部栏只剩图标）', 'src/App.vue',
    [['v-show="!sidebarCollapsed || isPhone"', 'v-show="!sidebarCollapsed"']],
    'Ⓟ41'],
  ['P28 任务屏空态按钮接错动作（看着能点，点了不回对话）', 'src/views/TasksView.vue',
    [['<button class="tk-btn primary sm empty-act" @click="app.activeTab = \'chat\'">去对话</button>',
      '<button class="tk-btn sm empty-act" @click="load(true)">去对话</button>']],
    'Ⓟ37'],
]

function read(p) { return fs.readFileSync(p, 'utf8') }

/* CSS 去注释后再匹配：`.page-title` / `.ext-dim` / `.stv-card` 这些名字在本文件的
   注释里出现过很多次（说明它们的设计意图），带注释扫会**匹配到注释**。 */
const css = read(path.join(REPO, 'src/octoever/static/css/agent.css'))
  .replace(/\/\*[\s\S]*?\*\//g, '')

/* ── 模板 AST ─────────────────────────────────────────────────────────────── */
function templateAst(view) {
  const abs = path.isAbsolute(view) ? view : path.join(ROOT, 'src/views', view)
  const src = read(abs)
  const { descriptor } = parse(src, { filename: path.basename(abs) })
  return descriptor.template.ast
}
function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) { node.forEach(n => walk(n, fn)); return }
  if (node.type === 1) fn(node)                 // ELEMENT
  if (node.children) walk(node.children, fn)     // ELEMENT / IF_BRANCH / FOR
  if (node.branches) walk(node.branches, fn)     // IF（type 9 的孩子叫 branches）
}
function staticClasses(el) {
  const out = []
  for (const p of el.props || []) {
    if (p.type === 6 && p.name === 'class' && p.value) {
      out.push(...p.value.content.trim().split(/\s+/))
    }
  }
  return out
}
function elementsOf(view) {
  // `view` 可以是 `XxxView.vue`（默认在 `src/views`），也可以是 `components/Xxx.vue`。
  const abs = view.includes('/')
    ? path.join(ROOT, 'src', view)
    : path.join(ROOT, 'src/views', view)
  const els = []
  walk(templateAst(abs), el => { if (el.tag) els.push(el) })
  return els
}
/* 这个元素**自己或后代**里有没有某个 class（`walk` 不含节点自身，所以分两步）。 */
function subtreeHasClass(el, cls) {
  if (staticClasses(el).includes(cls)) return true
  let hit = false
  walk(el.children || [], n => { if (staticClasses(n).includes(cls)) hit = true })
  return hit
}
/* 整屏空态（`.empty-fill` 默认档）里的按钮动作。
   ⚠️ `.tight` / `.mid` 是面板内空态，按设计**不该**长动作按钮（它们旁边就是工具条）。 */
function emptyActionHandlers(view) {
  const out = []
  for (const el of elementsOf(view)) {
    const cls = staticClasses(el)
    if (!cls.includes('empty-fill') || cls.includes('tight') || cls.includes('mid')) continue
    walk(el.children || [], n => {
      if (n.tag !== 'button') return
      // 指令节点的形状：`@click` ⇒ `{type:7, name:'on', arg:{content:'click'}}`（⛔ 不是 `onClick`）
      const handler = (n.props || []).find(p => p.type === 7 && p.name === 'on'
        && p.arg && p.arg.content === 'click' && p.exp)
      out.push({
        expr: handler ? handler.exp.content.trim() : '',
        cls: staticClasses(n),
      })
    })
  }
  return out
}

/* ── Ⓐ 页面壳：五张滚动页 ────────────────────────────────────────────────── */
const SHELL = [
  ['TasksView.vue', 'tasks-view'],
  ['FilesView.vue', 'files-view'],
  ['AgentStatsView.vue', 'stats-view'],
  ['SkillUploadView.vue', 'skv-view'],
  ['EvalView.vue', 'ev-view'],
]
const shellBad = []
for (const [view, rootCls] of SHELL) {
  const els = elementsOf(view)
  const h2s = els.filter(e => e.tag === 'h2')
  const titled = h2s.filter(e => staticClasses(e).includes('page-title'))
  const intros = els.filter(e => e.tag === 'p' && staticClasses(e).includes('page-intro'))
  const root = els.find(e => staticClasses(e).includes(rootCls))
  if (!root) shellBad.push(view + ' 根容器不是 .' + rootCls)
  if (h2s.length !== 1) shellBad.push(view + ' 有 ' + h2s.length + ' 个 <h2>')
  else if (titled.length !== 1) shellBad.push(view + ' 的 <h2> 没挂 .page-title')
  if (intros.length !== 1) shellBad.push(view + ' 的 .page-intro 有 ' + intros.length + ' 个')
}
assert(shellBad.length === 0,
  'Ⓟ1 五张滚动页（任务 / 文件 / 统计 / 技能管理 / 效果评估）的标题与说明都走共用壳'
  + '（`<h2 class="page-title">` + `<p class="page-intro">`）'
  + (shellBad.length ? ' —— ' + shellBad.join('；') : ''))

const pageTitle = /^\.page-title\{([^}]*)\}/m.exec(css)
const pageIntro = /^\.page-intro\{([^}]*)\}/m.exec(css)
assert(!!pageTitle && /font-size:22px/.test(pageTitle[1]) && /font-weight:700/.test(pageTitle[1])
  && /margin-bottom:4px/.test(pageTitle[1]),
  'Ⓟ2 `.page-title` 只有一条定义：22px / 700 / 下边距 4px（与「可用能力」「外部工具」'
  + '「报告」三屏的 h2 同档 —— 那三屏保留自己的规则是因为还带布局，字号必须一致）')
assert(!!pageIntro && /font-size:13px/.test(pageIntro[1]) && /color:var\(--c-text-muted\)/.test(pageIntro[1])
  && /line-height:1\.75/.test(pageIntro[1]) && /margin-bottom:16px/.test(pageIntro[1]),
  'Ⓟ3 `.page-intro` 只有一条定义：13px / muted / 行高 1.75 / 下边距 16px')
assert((css.match(/^\.page-title\{/gm) || []).length === 1
  && (css.match(/^\.page-intro\{/gm) || []).length === 1
  && !/(^|[\s,}])\.[a-z]+-view\s*[> ]\s*\.page-(title|intro)\b/m.test(css),
  'Ⓟ4 `.page-title` / `.page-intro` 全文件**各只有一条**（⛔ 别按屏再写一遍；'
  + '按屏覆盖会让"改一处"重新变成"改三处"）')
assert(!/\.(tasks|files|stats|skv|ev)-view\s*>\s*p\b/.test(css)
  && !/\.(tasks|files|stats|skv|ev)-view\s+h2\b/.test(css),
  'Ⓟ5 这五屏**没有**自己的 `.*-view h2` / `.*-view>p` 规则（批 1 已删；'
  + '「外部工具」「可用能力」「报告」三屏的 h2 规则是**保留**的，判据刻意不扫它们）')

/* ── Ⓑ 两档灰字 ──────────────────────────────────────────────────────────── */
const dimProse = /^\.stv-dim,\.skv-dim,\.ev-dim,\.ext-dim\{([^}]*)\}/m.exec(css)
assert(!!dimProse && /font-size:12px/.test(dimProse[1]) && /color:var\(--c-text-muted\)/.test(dimProse[1])
  && /line-height:1\.75/.test(dimProse[1]),
  'Ⓟ6 四类**整句解释**（`.stv-dim` / `.skv-dim` / `.ev-dim` / `.ext-dim`）并列一条、12px')
assert(/^\.tk-meta,\.tk-dim\{font-size:11px;color:var\(--c-text-muted\);line-height:1\.75\}/m.test(css),
  'Ⓟ7 行内元数据（`.tk-meta` / `.tk-dim`）**停在 11px** —— 与上一条差一档是**刻意**的'
  + '（时刻 / 轮次 / 计数，不是整句解释）')
const dimPrivate = (css.match(/^\.(?:stv|skv|ev|ext)-dim\{[^}]*\}/gm) || [])
  .filter(block => /font-size/.test(block))
assert(dimPrivate.length === 0,
  'Ⓟ8 四类解释灰字**没有**各自另起一条带 `font-size` 的规则（有 ⇒ 两档又漂成三档）'
  + (dimPrivate.length ? ' —— ' + dimPrivate.join(' ') : ''))
assert(/^\.rpt-row \.tk-dim\{font-size:11px\}/m.test(css),
  'Ⓟ9 报告屏那条 `.rpt-row .tk-dim{font-size:11px}` 覆盖仍在 —— 它正是「⛔ 别抬 `tk-dim` '
  + '那一档」的理由（抬了会连带改动原型已目验的屏）')

/* ── Ⓒ 共用卡面 ──────────────────────────────────────────────────────────── */
const cardFace = /^\.ext-card,\.stv-card,\.skv-card,\.ev-card\{([^}]*)\}/m.exec(css)
assert(!!cardFace
  && /border-radius:var\(--radius\)/.test(cardFace[1])
  && /padding:14px 18px/.test(cardFace[1])
  && /border:1px solid color-mix\(in srgb,var\(--c-border\) 70%,var\(--c-text-muted\)\)/.test(cardFace[1]),
  'Ⓟ10 四屏的卡**共用一张脸**：圆角 `--radius`、内边距 14/18、描边加深一档 —— '
  + '三项都只在四类并列那一条里')
const cardPrivateBad = []
for (const cls of ['ext-card', 'stv-card', 'skv-card', 'ev-card']) {
  const m = new RegExp('^\\.' + cls + '\\{([^}]*)\\}', 'm').exec(css)
  if (!m) { cardPrivateBad.push('.' + cls + ' 没有独立规则'); continue }
  if (/border-radius|padding|border:/.test(m[1])) cardPrivateBad.push('.' + cls + ' 又声明了圆角/内边距/描边')
}
assert(cardPrivateBad.length === 0,
  'Ⓟ11 各屏独立卡规则**只留自己独有的**（底色 / 外边距 / 阴影 / 过渡），'
  + '不再声明圆角 / 内边距 / 描边（否则就是四份真值）'
  + (cardPrivateBad.length ? ' —— ' + cardPrivateBad.join('；') : ''))
const stvCard = /^\.stv-card\{([^}]*)\}/m.exec(css)
assert(!!stvCard && /backdrop-filter:blur\(14px\)/.test(stvCard[1])
  && /background:color-mix\(in srgb,var\(--c-surface\) 74%,transparent\)/.test(stvCard[1]),
  'Ⓟ12 `.stv-card` 的**半透明玻璃底刻意保留**（背后是 `.main` 的氛围光晕；'
  + '改成不透明白底会切出一条硬缝 —— 这是设计意图，⛔ 别为了"一致"改掉）')
assert(/^\.skv-card\{background:var\(--c-surface\);margin-bottom:14px\}/m.test(css)
  && /^\.ev-card\{background:var\(--c-surface\);margin-bottom:14px\}/m.test(css),
  'Ⓟ13 `.skv-card` / `.ev-card` 的底色与外边距仍在（共用脸只收圆角/内边距/描边）')

/* ── Ⓓ 在途反馈（批 3 的两处） ────────────────────────────────────────────── */
const tasksSrc = read(path.join(ROOT, 'src/views/TasksView.vue'))
assert(/const refreshing = ref\(false\)/.test(tasksSrc),
  'Ⓟ14 任务屏有 `refreshing` 在途标记 —— ⛔ 别拿 `state === "loading"` 代它：'
  + '`load(true)`（轮询）刻意不动 `state`，两者不是一件事')
const refreshFn = /async function refreshNow\(\) \{([\s\S]*?)\n\}/.exec(tasksSrc)
assert(!!refreshFn && /if \(refreshing\.value\) return/.test(refreshFn[1])
  && /refreshing\.value = true/.test(refreshFn[1])
  && /finally \{ refreshing\.value = false \}/.test(refreshFn[1]),
  'Ⓟ15 `refreshNow()` 有重入守卫，且在 `finally` 里复位（失败也要回到可点状态）')
assert(/@click="refreshNow"/.test(tasksSrc)
  && /:disabled="state === 'loading' \|\| refreshing"/.test(tasksSrc),
  'Ⓟ16 任务屏**手动**刷新挂 `refreshNow`（⛔ 不是静默的 `load(true)`），在途置灰')
assert(/refreshing \? '刷新中…' : '刷新'/.test(tasksSrc),
  'Ⓟ17 任务屏刷新在途时**换字**（只有转圈、字还是「刷新」的话，慢网下人仍会以为没点上）')

const evalSrc = read(path.join(ROOT, 'src/views/EvalView.vue'))
assert(/const stopping = ref\(''\)/.test(evalSrc),
  'Ⓟ18 效果评估屏有 `stopping` 在途标记（停止是**异步写**，不是瞬时动作）')
assert(/:disabled="stopping === String\(r\.id\)" @click="stopRun\(r\.id\)"/.test(evalSrc),
  'Ⓟ19 停止键在途期间**置灰**（否则请求回来之前还能再点一次）')
assert(/stopping === String\(r\.id\) \? '停止中…' : '停止'/.test(evalSrc),
  'Ⓟ20 停止在途时**换字**（在途与静止必须长得不一样）')
const stopFn = /async function stopRun\(([\s\S]*?)\n\}/.exec(evalSrc)
assert(!!stopFn && /finally \{[\s\S]*?stopping\.value = ''/.test(stopFn[1]),
  'Ⓟ21 `stopRun` 在 `finally` 里清在途标记（一次失败就永久灰 = 更糟）')

/* ── Ⓔ 键盘可达（主从两栏的行） ──────────────────────────────────────────── */
const filesSrc = read(path.join(ROOT, 'src/views/FilesView.vue'))
const flMain = /<div class="fl-main"[^>]*>/.exec(filesSrc)
assert(!!flMain && /role="button"/.test(flMain[0]) && /tabindex="0"/.test(flMain[0])
  && /@keydown\.enter\.prevent="pick\(r\)"/.test(flMain[0]),
  'Ⓟ22 文件屏可点的行 `.fl-main` 键盘可达（`role` + `tabindex="0"` + `Enter`）—— '
  + '形状照报告屏 `.rpt-tr`；⛔ 这行的 `@click` 挂在 `.fl-main` 而不是 `.fl-row`，'
  + '键盘入口必须挂**同一个元素**')
const toolsSrc = read(path.join(ROOT, 'src/views/ToolsView.vue'))
const tvRow = /<div class="tv-row"[\s\S]*?>/.exec(toolsSrc)
assert(!!tvRow && /role="button"/.test(tvRow[0]) && /tabindex="0"/.test(tvRow[0])
  && /@keydown\.enter\.prevent="selName = t\.name"/.test(tvRow[0]),
  'Ⓟ23 可用能力屏可点的行 `.tv-row` 键盘可达（`role` + `tabindex="0"` + `Enter`）')
assert(/\.fl-main:focus-visible,\.tv-row:focus-visible\{outline:2px solid var\(--c-accent\);outline-offset:-2px\}/.test(css),
  'Ⓟ24 两处可点行共用一条焦点环（`--c-accent`、`-2px` 内缩，照 `.rpt-tr:focus-visible`）'
  + ' —— 能 Tab 到却看不见停在哪，等于没有')

/* ── Ⓕ 构建产物 ──────────────────────────────────────────────────────────── */
const distJs = fs.readdirSync(path.join(DIST, 'js')).filter(f => f.endsWith('.js'))
const distText = distJs.map(f => read(path.join(DIST, 'js', f)))
const filesWith = s => distText.filter(t => t.indexOf(s) >= 0).length
assert(filesWith('page-title') >= 5 && filesWith('page-intro') >= 5,
  'Ⓟ25 产物里有 `.page-title` / `.page-intro`（五屏各一份）⇒ 批 1 的壳真的重建进了线上那份'
  + '（源码加了、忘了 `npm run build` 的话线上还是旧的）')
assert(filesWith('刷新中') >= 1 && filesWith('停止中') >= 1,
  'Ⓟ26 产物里有「刷新中…」「停止中…」⇒ 批 3 的在途反馈真的重建进了线上那份')

/* ── Ⓖ 深色模式：共用规则里 0 个写死颜色 ────────────────────────────────────
   本批统一的全是**跨屏共用**的规则 —— 它们一旦写死一个 hex，深色主题下整批都会
   出错，而且只在深色里看得见（浅色全绿）。危险组合是"底色写死 + 字色走 token"：
   切主题时字变了、底没变。⇒ 这里只认 token（`var(--…)`）与 `color-mix(…var…)`。 */
const sharedBlocks = [
  pageTitle && pageTitle[1],
  pageIntro && pageIntro[1],
  dimProse && dimProse[1],
  (/^\.tk-meta,\.tk-dim\{([^}]*)\}/m.exec(css) || [])[1],
  cardFace && cardFace[1],
  stvCard && stvCard[1],
  (/^\.skv-card\{([^}]*)\}/m.exec(css) || [])[1],
  (/^\.ev-card\{([^}]*)\}/m.exec(css) || [])[1],
  (/^\.fl-main:focus-visible[^{]*\{([^}]*)\}/m.exec(css) || [])[1],
].filter(Boolean)
const hexBad = sharedBlocks.filter(b => /#[0-9a-fA-F]{3,8}\b/.test(b))
assert(sharedBlocks.length === 9 && hexBad.length === 0,
  'Ⓟ27 本批统一的九条共用规则里**0 个写死颜色**（只走 `var(--…)` / `color-mix(…var…)`）'
  + ' —— 写死 hex 的规则在深色主题下会"底不变、字变了"，而浅色里全绿'
  + (hexBad.length ? ' —— ' + hexBad.join(' | ') : ''))

/* ── Ⓗ 空态三档 / 小号键 / 焦点环 / 标题同档（2026-11-08 视觉批 A）─────────── */
const emptyTight = /^\.empty-fill\.tight\{([^}]*)\}/m.exec(css)
const emptyMid = /^\.empty-fill\.mid\{([^}]*)\}/m.exec(css)
assert(!!emptyTight && /padding:18px 0/.test(emptyTight[1])
  && !!emptyMid && /padding:24px 0/.test(emptyMid[1]),
  'Ⓟ28 空态垂直留白只有三档：默认 40px / `.tight` 18px / `.mid` 24px'
  + '（改之前同一件事在七个视图里是六种值）')

const inlineEmpty = []
for (const dir of ['views', 'components']) {
  const abs = path.join(ROOT, 'src', dir)
  for (const f of fs.readdirSync(abs).filter(x => x.endsWith('.vue'))) {
    if (/class="empty-fill"[^>]*style="padding/.test(read(path.join(abs, f)))) {
      inlineEmpty.push(dir + '/' + f)
    }
  }
}
assert(inlineEmpty.length === 0,
  'Ⓟ29 空态不再用内联 `style="padding:…"`（源码里 0 处）—— 有三档类名却绕开它，'
  + '留白会重新长成六种' + (inlineEmpty.length ? ' —— ' + inlineEmpty.join('、') : ''))

const btnSm = /^\.tk-btn\.sm\{([^}]*)\}/m.exec(css)
assert(!!btnSm && /padding:3px 8px/.test(btnSm[1]) && /font-size:11px/.test(btnSm[1]),
  'Ⓟ30 `.tk-btn.sm` 有真规则（3px/8px · 11px）—— 25 处 `sm` 按钮不再按默认尺寸渲染，'
  + '类名不再撒谎')

const btnFocus = /^\.tk-btn:focus-visible\{([^}]*)\}/m.exec(css)
const sumFocus = /^summary:focus-visible\{([^}]*)\}/m.exec(css)
assert(!!btnFocus && /outline:2px solid var\(--c-accent\)/.test(btnFocus[1])
  && !!sumFocus && /outline:2px solid var\(--c-accent\)/.test(sumFocus[1]),
  'Ⓟ31 按钮与 `<summary>` 都有焦点环、颜色只走 `--c-accent`'
  + '（⛔ 写死 hex ⇒ 深色主题里"环不见了"，浅色全绿）')

const chatH2 = /^\.chat-head h2\{([^}]*)\}/m.exec(css)
const toolsH2 = /^\.tools-view h2\{([^}]*)\}/m.exec(css)
const extH2 = /^\.ext-view h2\{([^}]*)\}/m.exec(css)
const titleBlocks = [pageTitle, chatH2, toolsH2, extH2]
assert(titleBlocks.every(m => m && /font-size:22px/.test(m[1]) && /font-weight:700/.test(m[1]))
  && /margin-bottom:4px/.test(chatH2[1]),
  'Ⓟ32 四个页头（共用壳 / 对话 / 可用能力 / 外部工具）标题同档：22px / 700 / 下边距 4px；'
  + '报告屏走衬线（原型要求）、字号仍守 22px')

/* ── Ⓘ 警告胶囊同配方 / 过渡显式化（2026-11-08 视觉批 B）──────────────────── */
const WARN_CHIPS = [
  /^\.ext-badge\.warn\{([^}]*)\}/m,
  /^\.rpt-tag\.warn\{([^}]*)\}/m,
  /^\.rpt-st\.warn\{([^}]*)\}/m,
]
const warnChipBad = WARN_CHIPS.map(re => re.exec(css)).filter(m => !m
  || !/background:var\(--c-warning-light\)/.test(m[1])
  || !/color:var\(--c-warning-text\)/.test(m[1]))
assert(warnChipBad.length === 0,
  'Ⓟ33 三处「警告胶囊」（`.ext-badge.warn` / `.rpt-tag.warn` / `.rpt-st.warn`）'
  + '共用同一条配方：`--c-warning-light` 底 + `--c-warning-text` 字'
  + '（改之前外部工具那处是 `color-mix 14%`，同一语义在屏与屏之间差一档重量）'
  + (warnChipBad.length ? ' —— ' + warnChipBad.length + ' 处不符' : ''))

const explicitTrans = (css.match(
  /transition:color \.15s,background \.15s,border-color \.15s,box-shadow \.15s,opacity \.15s,transform \.15s/g) || []).length
/* ⚠️ 门槛从 `>= 8` 收到 `>= 7`（2026-11-26）：`.sidebar-fold-btn` 那条改版时**只留下
   `transition:color`** —— 它的悬停底色挪到了子元素那枚幽灵钮上（`.sidebar-fold-icon`，
   自己列 `transform / background / color`）。这里改的是**抄数**，不是判据：
   `transition:all` 仍然是零容忍，`.tk-btn` 的变异（P25）也原样钉着。 */
assert(!/transition:all/.test(css) && explicitTrans >= 7,
  'Ⓟ34 全文件 **0 条 `transition:all`**（7 条已显式列出 color / background / border-color / '
  + 'box-shadow / opacity / transform）—— `all` 会把宽高/边距一并动画，看起来像文字在跳；'
  + '而且多一行布局属性就悄悄开始动，没人会发现')

/* ── Ⓙ 真正的空态：图标 / 尺寸 / 动作（2026-11-08 视觉批 D）──────────────────
   改之前七个屏的空态都是**两行灰字、长得一样**，也不告诉人下一步点哪。
   判据分三层：① 真空态必须有图标；② 图标尺寸必须真的盖过 `I()` 的内联 18px；
   ③ 有动作的屏，按钮必须接**真动作**（接错动作比没有按钮更糟：点了不回对话）。 */
const emptyNoIcon = []
for (const dir of ['views', 'components']) {
  const abs = path.join(ROOT, 'src', dir)
  for (const f of fs.readdirSync(abs).filter(x => x.endsWith('.vue'))) {
    for (const el of elementsOf(dir + '/' + f)) {
      const cls = staticClasses(el)
      if (!cls.includes('empty-fill') || cls.includes('tight') || cls.includes('mid')) continue
      // `.eh` 才是「这一屏真的没有内容」；加载档只有转圈 + 一行字，不给图标。
      if (!subtreeHasClass(el, 'eh')) continue
      if (!subtreeHasClass(el, 'empty-ico')) {
        emptyNoIcon.push(dir + '/' + f + ':' + (el.loc ? el.loc.start.line : '?'))
      }
    }
  }
}
assert(emptyNoIcon.length === 0,
  'Ⓟ35 每个整屏空态（`.empty-fill` 默认档且带 `.eh`）都有一枚 `.empty-ico` —— '
  + '七屏的空态不再是无差别两行灰字' + (emptyNoIcon.length ? ' —— 缺：' + emptyNoIcon.join('、') : ''))

const emptyIcoRule = /^\.empty-fill \.empty-ico svg\{([^}]*)\}/m.exec(css)
assert(!!emptyIcoRule
  && /width:36px!important/.test(emptyIcoRule[1])
  && /height:36px!important/.test(emptyIcoRule[1]),
  'Ⓟ36 空态图标 36px 且**带 `!important`** —— `I()` 把 width/height 写成内联 style，'
  + '普通规则盖不过它（去掉 `!important` ⇒ 仍渲染 18px，看着像"图标没加"）')

const ACT_EXPECT = [
  ['TasksView.vue', "app.activeTab = 'chat'"],
  ['FilesView.vue', "app.activeTab = 'chat'"],
  ['EvalView.vue', 'showNewSet = true'],
]
const actBad = ACT_EXPECT.filter(([v, expr]) => !emptyActionHandlers(v)
  .some(a => a.expr === expr && a.cls.includes('empty-act')))
assert(actBad.length === 0,
  'Ⓟ37 有空态的屏，动作按钮接的是**真动作**：任务/文件 → 去对话（`app.activeTab`），'
  + '评估 → 展开新建表单（`showNewSet`）；且按钮带 `.empty-act` 统一上边距'
  + (actBad.length ? ' —— 不符：' + actBad.map(x => x[0]).join('、') : ''))

/* 🆕 2026-11-08 · 手机端（≤720px）：壳 + 对话屏。
   用户：「大屏和智能调度还没有适配手机端」。这一层全是**只有真机才看得见**的观感，
   没有浏览器时唯一的护栏就是这几条结构判据：
   - 底部标签栏靠 `width:100%!important` 压住 `setCollapsed()` 写的**内联**宽度；
   - 对话屏的 Trace 右栏在手机上必须是**全宽浮层**（380px 定宽 + 300px 对话下限
     会把 `.chat-wrap` 顶出横向滚动条）；
   - label 由 `isPhone` 放行（窄窗初始化会收起侧栏，`v-show` 正是按那个状态藏字）。 */
const mobileCss = /@media \(max-width:720px\)\{([\s\S]*?)\n\}/.exec(css)
const mcss = mobileCss ? mobileCss[1] : ''
assert(!!mobileCss, 'Ⓟ38 有手机端媒体层 `@media (max-width:720px)`（少了它，窄窗只剩'
  + '桌面布局硬挤 —— 这一步不会让任何别的检查红）')
assert(/\.sidebar,\.sidebar\.collapsed\{width:100%!important/.test(mcss),
  'Ⓟ39 底部标签栏用 `width:100%!important` 压住内联宽度'
  + '（`setCollapsed()` 写的是 `el.style.width`，普通声明盖不过它 ⇒ 手机上侧栏仍是 50px 竖条）')
assert(/\.chat-wrap\.with-trace \.trace-panel\{[^}]*width:100%!important/.test(mcss),
  'Ⓟ40 手机上调出 Trace 时右栏是**全宽浮层**（`width:100%!important`，'
  + '压住组件上的内联 `width`）—— 否则 375px 屏上对话列 + 380px 右栏只能横向拖')

const appSrc = read(path.join(ROOT, 'src/App.vue'))
assert(/v-show="!sidebarCollapsed \|\| isPhone"/.test(appSrc)
  && /const isPhone = ref\(/.test(appSrc),
  'Ⓟ41 底部栏的 label 由 `isPhone` 放行（只判 `!sidebarCollapsed` 的话，'
  + '窄窗初始化收起侧栏 ⇒ 底部栏只剩图标，认不出「外部工具」）')

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
/* 收尾用 `process.exitCode` 而不是 `process.exit()`：stdout 是管道时（`mutate.js`
   就是这么调它的）`process.exit()` 会丢掉还没刷出去的尾部 ⇒ "报了红"与"没报红"
   在装置眼里长得一样，被记成「检查自己崩了」。 */
process.exitCode = bad ? 1 : 0
