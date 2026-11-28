/* 「报告」屏（`src/views/ReportsView.vue` + `agent.css` 的 `.rpt-*`）。
 *
 * ## 为什么现在才有这一份
 *
 * 这一屏从 BR-7b 起到现在**一条结构断言都没有**（`docs/pending-browser-verification.md` #331
 * 记的就是这件事）。2026-10-29 的 UI 重构（主从两栏 / 折叠组 / 表格化 / 向导并入右栏）
 * 全是在"没有装置"的状态下改的 —— 任何一条被判据守着的红线被顺手删掉，build 全绿、
 * 另外 26 份检查全绿、屏幕上要**用起来**才看得出。这份把红线钉住。
 *
 * ## 每一条守的都是一件"删了也不会报错"的事
 *
 *   1. 🔴 主从两栏：右栏位置不能随模板数量变化（退回"面板堆在网格下面"就是滚得越远）。
 *   2. 🔴 依赖模块缺的模板**仍列出**（`disabled` + 第二行写原因）。改成 `v-if` 隐藏 =
 *      用户不知道为什么没有他要的那份；而 `title` 在 `disabled` 元素上**不弹**。
 *   3. 🔴 折叠默认只展开 ①；结构不合法 ⇒ **自动展开** ③（否则保存按钮灰着，人找不到原因）。
 *   4. 🔴 筛选把当前选中项筛掉时**不清表单**（打一个字就丢掉填了一半的绑定＝灾难）。
 *   5. 🔴 计划/运行表格：操作列与明细层必须 `@click.stop`（否则点「编辑」或点 SQL 会把行收起）。
 *   6. 🔴 运行记录**没有**「耗时」列 —— `report_runs` 没存开始/结束时间，
 *      拿 `created_at` 反推就是编（本仓"不许把没做的检查当结论"那条）。
 *      🆕 批 C：「缺口」列**有了**，但数必须由服务端从 `gaps_json` 现算（三态，
 *      见 10j）；⛔ 前端拿 `partial` 反推 —— 那仍然是在猜。
 *   7. 🔴 删除是**武装态**，且表格里的按钮**也要红**（选择器漏一处 ⇒ 只剩文字变化，
 *      用户会把第一下当成没反应）。
 *   8. 🔴 向导不再是浮层（浮层在矮屏会把左栏模板列表整个盖住 —— 而"选哪份"正是第 1 题）。
 *   9. 🔴 展开行的底必须 ≠ 槽位块的底（同 token ⇒ 槽位块**静默消失**）。
 *  10. 🆕 每章「写作要求」（`narrative_hint`）与 ④ 叙述口味：**有输入框 ≠ 送得出去**，
 *      填了不送、试跑不带口味 —— 都"保存成功、内容不对"。
 *      🔴 2026-10-31（用户：「这个口味就是文风」）：文风提示词整层下线，④ 只剩
 *      口味 + 两遍式 + 平台红线 —— ⛔ 别把那套 UI/端点接回来（接回来=配了不生效）。
 *  11. 🆕 `openGroups` 那份字面量在**声明处与 `pickTemplate` 复位处必须逐字相同**
 *      （漏一个键 ⇒ 该组 `v-show` 恒假、标题还在、点了像没反应）。
 *  12. 🆕 BR-5 产物下载：只看 `has_file`、路径**只在 store 里拼一份**、`@click.stop`。
 *  13. 🆕 7c 余项：触发词认 `board`（否则屏幕上是英文）·「复制」只填表单**不落库**
 *      （一点就多一条**已启用**的计划 ⇒ 立刻按原周期发信）· 收件人真值只有 `form.recipients`
 *      一份（chip/草稿都是投影，⛔ 另开数组）· 试跑回执**当场**给下载与去「文件」屏的入口。
 *
 * ⚠️ 断言前**必须剥注释**：这个文件的注释里逐字写着 `:disabled="!t.modules_ready"`、
 * `armed`、`ext-sk-mask` 这些串（注释与代码互为解释）⇒ 不剥就是满分自欺。
 * 模板侧走 SFC AST（天然没有注释）；脚本/CSS 侧只剥块注释与整行 `//`。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

const VIEW = 'src/views/ReportsView.vue'
/** ⚠️ 相对**仓根**。 */
const CSS = 'src/octoever/static/css/agent.css'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const read = p => fs.readFileSync(p, 'utf8')
const strip = s => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^[ \t]*\/\/.*$/gm, '')

/* 🆕 2026-10-30：一份检查可以吃**多个 SFC**。
   🔴 这一屏正在按"一个浮层一个组件"往外拆文件 —— 拆出去之后，模板节点与脚本里的常量
   都**不在 `ReportsView.vue` 里**了。如果这里只读一个文件，`byCls(...)` 会返回 0 条，
   而"数量必须恰好 1"那类断言**照样会红**（这点还好），真正危险的是
   `some(...)` / `![].length` 那类：查不到 ⇒ 断言**静默放过**（拆文件 = 悄悄取消判据）。
   ⇒ 拆出组件时，**同批**把它的路径加进这张表，`nodes` / `script` / `tplSrc` 会自动合并。
   ⚠️ 顺序有意义：`tplSrc.indexOf(A) < tplSrc.indexOf(B)` 这类"先后"断言只在同一份文件内比较；
   跨文件比先后没有意义（拼接口处会得到假结论）。 */
const SOURCES = [VIEW, 'src/components/ReportAuditDialog.vue',
  'src/components/ReportFreeDrawer.vue', 'src/components/ReportRunsTable.vue',
  'src/components/ReportExportDialog.vue', 'src/components/ReportPlansTable.vue',
  'src/components/ReportActionsBar.vue', 'src/components/ReportMetricPicker.vue',
  'src/components/ReportPreviewDialog.vue', 'src/components/ReportTemplateRail.vue',
  'src/components/ReportWizard.vue', 'src/components/ReportAside.vue',
  /* 🧩 2026-11-07 拆壳第十块：生成回执（含产物下载 / 三腿发送回执）搬出去了。
     ⚠️ 加进这张表 = 模板节点与脚本常量自动合并（`nodes` / `script` / `tplSrc`）——
     不加的话 `tplSrc.match(...).length === 2` 那条会变 1，而 `some(...)` 那类**静默放过**。 */
  'src/components/ReportGenerateReceipt.vue',
  /* 🧩 2026-11-07 拆壳第十一块：预览面板（含列映射编辑器 / 上期对比 / 示意图）搬出去了。
     列映射的**状态机与写路径**仍在 `ReportsView.vue`（`applyColEdit` 里那条
     「改完立刻 `await previewNow(false)` 重查」是本表的判据），子件只画 + 回调。 */
  'src/components/ReportPreviewPanel.vue',
  /* 🧩 2026-11-07 拆壳第十二块：④ 运行设置整组搬出去了（计划名称 / 周期 / 统计区间 /
     收件人 / 呈现与提醒）。`form` 整个对象进子件，父屏仍是唯一真值；`schedPeriod` /
     `schedTime` 从 `form.cron` 反解的**唯一**口径留在父屏，子件只画。 */
  'src/components/ReportScheduleGroup.vue',
  /* 🧩 2026-11-07 拆壳第十三块：② 模板结构整组搬出去了（只读大纲 / 章节与槽位编辑器 /
     计划级示意图勾选）。`struct` / `cur` / `planDiagrams` 直接进子件；增删与重建、
     六个"生效图型/输出"判定仍留父屏。
     ⚠️ 这块一搬，四组组头不再都在 `ReportsView.vue` 里 ⇒ 「组序号点状态」那条判据
     从**按文档顺序**改成**按 `gi-*` 组名配对**（顺序依赖是拆壳最容易被静默破坏的那种）。 */
  'src/components/ReportStructureGroup.vue',
  /* 🧩 2026-11-07 拆壳第十四块：① 绑定指标槽位整组搬出去了（组头 / 缺失说明 / 逐槽位行：
     输出形式 / 图型 / 地图包 / 指标药丸与草稿框 / 补图 / 分组列 / 口径 / 取数原因）。
     `drafts` 与 `pickKey` 仍留父屏（候选面板 `ReportMetricPicker` 还在这边）；
     二十二个"这个指标认不认得 / 能不能画 / 缺哪一列"的判定走函数 props —— 单一口径留父屏。 */
  'src/components/ReportBindingsGroup.vue']
const sources = SOURCES.map((rel) => ({ rel, src: read(path.join(ROOT, rel)) }))
/** 按路径点名要那一份 SFC 的原文（"这一句必须在**这个**文件里"的断言用）。 */
const srcOf = (rel) => (sources.find((s) => s.rel === rel) || {}).src || ''
const descs = sources.map((s) => ({ ...s, desc: sfc.parse(s.src, { filename: s.rel }).descriptor }))
const src = sources[0].src
/* 🔴 SFC 模板 AST 的根是**容器**（`type:0`），⛔ 不是那个根元素 ——
   `walk([ast])` 的断言会恒红（见 `docs/pending-browser-verification` 同族那次）。 */
/* ⚠️ 用**容器**（`template.ast`）当遍历起点，⛔ 不是 `children[0]`：
   模板第一句是注释时 `children[0]` 是注释节点 —— `walk` 不会进它的 `children`
   （注释没有 children），于是 `nodes` 少了一整份文件，`byCls(...)` 返回 0 条，
   "必须恰好 1"那类断言变红、"some(...)"那类**静默放过**。
   ⚠️ 只有需要"根元素本身"的断言才该取 `children[0]`（本文件目前没有）。 */
const roots = descs.map((d) => d.desc.template && d.desc.template.ast).filter(Boolean)
const rootEl = roots[0]
/* ⚠️ 纯工具函数住在 `lib/`（不是 SFC）⇒ 也要并进 `script`：`function triggerText(t)…` /
   `async function writeClipboard` 那类断言判的是**实现**，实现搬走后不并进来就会变红 ——
   而判据本身并没有失效。拆出新的 `lib/` 文件时同批加进这张表。 */
const SCRIPT_SOURCES = ['src/lib/report-text.js', 'src/lib/clipboard.js']
const script = [
  ...descs.map((d) => (d.desc.scriptSetup || d.desc.script).content),
  ...SCRIPT_SOURCES.map((rel) => read(path.join(ROOT, rel))),
].map(strip).join('\n')
const css = strip(read(path.join(REPO, CSS)))
/* ⚠️ store 单独读一份、⛔ 并进 `script`：`app.js` 有三千多行，并进去会让本文件里
   别的"脚本里有这句"断言被它**静默喂饱**（查到的不是视图里的那一句）。 */
const storeSrc = strip(read(path.join(ROOT, 'src/stores/app.js')))
const tplSrc = sources.map((s) => s.src.slice(0, s.src.indexOf('<script'))).join('\n')

/* ── AST 小工具 ─────────────────────────────────────────────────────────── */
function walk(n, fn, parent = null) {
  if (!n || typeof n !== 'object') return
  if (n.type === 1) {
    fn(n, parent)
    parent = n
  }
  for (const c of n.children || []) walk(c, fn, parent)
}
function attr(n, name) {
  for (const p of n.props || []) {
    if (p.type === 6 && p.name === name) return p.value ? p.value.content : ''
  }
  return undefined
}
function dir(n, name, arg) {
  for (const p of n.props || []) {
    if (p.type === 7 && p.name === name && (arg === undefined || (p.arg && p.arg.content) === arg)) return p
  }
  return undefined
}
const cls = n => String(attr(n, 'class') || '')
const hasCls = (n, c) => cls(n).split(/\s+/).includes(c)
const exp = (n, name, arg) => {
  const d = dir(n, name, arg)
  return d && d.exp ? d.exp.content : ''
}
function textOf(n, out = []) {
  if (!n || typeof n !== 'object') return out
  if (n.type === 2) out.push(n.content)
  if (n.type === 5) out.push('{{ }}')
  for (const c of n.children || []) textOf(c, out)
  return out
}
const labelOf = n => textOf(n).join('').replace(/\s+/g, ' ').trim()
/* 按钮文案是**插值**（`{{ armedDel === p.id ? '再点一次确认删除' : '删除' }}`）⇒
   `labelOf` 只会拿到 `{{ }}`。要判文案就得取插值的**表达式原文**。 */
function interpsOf(n, out = []) {
  if (!n || typeof n !== 'object') return out
  if (n.type === 5 && n.content && n.content.content) out.push(n.content.content)
  for (const c of n.children || []) interpsOf(c, out)
  return out
}

const nodes = []
/* ⚠️ 每个根各走一遍（`roots` 目前只有一份；拆组件后会是多份）。 */
for (const r of roots) walk(r, (n) => nodes.push(n))
const byTag = (t) => nodes.filter((n) => n.tag === t)
const byCls = (c) => nodes.filter((n) => hasCls(n, c))
const parentsOf = (target) => {
  let found = null
  /* ⚠️ 拆出去的组件里也有 `Teleport`（审计/导出浮层）⇒ 祖先链必须在**它自己那份**文件里找；
     只走 `rootEl` 会得到空数组，`parentsOf(x).includes(t)` 静默为假。 */
  for (const root of roots) {
    const visit = (n, chain) => {
      if (!n || typeof n !== 'object') return
      if (n === target) { found = chain; return }
      if (n.type === 1) chain = chain.concat([n])
      for (const c of n.children || []) visit(c, chain)
    }
    visit(root, [])
    if (found) break
  }
  return found || []
}
/** 取某个 `<table>` 里所有 `<th>` 的可见文字。 */
function headers(table) {
  const out = []
  walk(table, (n) => { if (n.tag === 'th') out.push(labelOf(n)) })
  return out
}

/* ── 1. 主从两栏 ──────────────────────────────────────────────────────────
   左栏只回答"选哪份"、右栏只回答"这份怎么配"；模板从 6 份长到 60 份时右栏位置不动。 */
assert(byCls('rpt-shell').length === 1 && byCls('rpt-rail').length === 1
  && byCls('rpt-pane').length === 1,
  '🔴 主从两栏骨架要在（`.rpt-shell` 里各一个 `.rpt-rail` / `.rpt-pane`）')
/* 🆕 2026-10-31（用户：「完全参照我的来设计」）：左栏 **344 → 302px**（原型 `workspace`），
   内边距改由 `.rpt-shell` 自己带（页根不再统一留边）。 */
assert(/\.rpt-shell\{display:grid;grid-template-columns:302px minmax\(0,1fr\)[^}]*flex:1;min-height:0/.test(css),
  '🔴 `.rpt-shell` 必须是两列网格（左 302px / 右自适应）**且撑满视口高度** ——'
  + '退回竖堆就是"模板越多右栏越远"；不撑满则左卡按内容收缩（实测 429px），下面一大片空白')
assert(/\.rpt-rail\{[^}]*height:100%;min-height:0/.test(css)
  && /\.rpt-pane\{[^}]*overflow:hidden/.test(css)
  && /\.rpt-pane > \.rpt-wiz\{[^}]*overflow-y:auto/.test(css)
  && /\.rpt-view\{[^}]*overflow:hidden/.test(css),
  '🔴 滚动归属：`.rpt-view` 自己不滚（标题与页内 tab 钉住），左右两栏各自撑满、内部滚 ——'
  + '整页一滚时往下一拉标题和 tab 一起没了，观感立刻从「应用」掉成「网页」')

/* ── 1b. 🆕 2026-10-30：尺度与页头（四条都是"改小/搬走也不报错"的观感红线）────────
     · 页头再塞一个「说明」折叠，首屏立刻从"应用"掉回"网页"（用户原话：没有所谓的说明）；
     · 左栏行退回 44px / 11px，六份模板挤成一条密集列表，名字与元信息在栏里双双截断；
     · 模板标题退回 15px，就与 ①②③ 的组标题同档 ——"在看哪份模板"看不出层级；
     · 操作条搬回表单列里只管到半屏宽，右边辅栏下沿空一块。 */
/* ⚠️ 只判**页头那一截**（`rpt-tabs` 之前）：组内的「说明」折叠是解释"怎么改结构"的，
   展开组才看得见，不占首屏 —— 一刀切会把它们也砍掉。 */
assert(!/<summary/.test(tplSrc.slice(0, tplSrc.indexOf('rpt-tabs'))),
  '🆕 页头⛔ 再出现「说明」折叠 —— 首屏只留标题 + 一句副标题')
/* 🆕 2026-10-31（用户：「完全参照我的来设计」）：左栏行密度回到原型 `tpl` 档 ——
   行内边距 9/11/9/13、标题 13.5px/600、元信息 11px。
   上一版是 64px / 18px 的大卡（那是用户更早一轮「标题 18px 加粗」的原话），
   但把整屏跟原型并排一比，那一版又重又散 ⇒ 这一轮按原型收回一档。
   ⚠️ 口径变了就改判据，⛔ 不是删断言：密度下限仍然钉着。 */
assert(/\.rpt-item\{[^}]*padding:9px 11px 9px 13px[^}]*min-height:0/.test(css),
  '🆕 左栏模板行按原型 `tpl` 收一档（`9px 11px 9px 13px`、不设最小高）——'
  + '退回 64px 的大卡会让左栏比右栏正文还重（用户这一轮的原话是「太丑了」）')
assert(/\.rpt-item-name\{display:flex;align-items:center;gap:var\(--space-2\);font-size:var\(--rpt-fs-item\);font-weight:600;/.test(css)
  && /\.rpt-item-name\{[^}]*line-height:1\.3[;}]/.test(css),
  '🆕 模板标题 **13.5px / 600**（原型 `tpl-name`，行高 1.3；行内间距 6px=`--space-2`）—— '
  + '退回 18px/700 就比右栏组的正文还大，整栏读起来像一摞标题')
assert(/\.rpt-item-meta\{font-size:11px;line-height:1\.4/.test(css),
  '🆕 模板元信息（docx · 版本 · 章数）**11px**（原型 `tpl-meta`）—— '
  + '与 13.5px 标题差 2.5px：它是一行辅助信息，⛔ 与标题抢主次')
/* 🆕 2026-10-30（第二轮·精细化）：行与行之间要有**卡片的边界感**。
   过 4px 行距 + 透明底 + 透明描边时，六份模板竖着排像一串裸链接（用户原话：
   「这个列表卡片能不能做的精细化一点」）；退回任一条都会当场变回那副样子。 */
/* 🆕 2026-10-31（原型 `tpl`）：行默认**透明描边**，靠悬停/选中才出现边与底 ——
   与上一版"每行一圈浅描边"相反。原型里列表是一张卡，行是卡里的条目，
   每条再画一圈边就变成"卡套卡"（本仓踩过）。 */
assert(/\.rpt-item\{[^}]*border:1px solid transparent/.test(css)
  && /\.rpt-item\{[^}]*transition:background \.15s/.test(css)
  && /\.rpt-rail-list\{[^}]*gap:var\(--space-2\)/.test(css),
  '🆕 左栏模板行按原型：**透明描边** + 6px 行距（`--space-2`）+ 状态过渡 ——'
  + '每行都画一圈边会变成"卡套卡"（左栏本身已经是一张卡），层级反而糊')
assert(byCls('rpt-item-go').length === 1 && /class="rpt-item-go"/.test(tplSrc)
  && /\.rpt-item-go\{[^}]*opacity:0/.test(css)
  && /\.rpt-item:hover:not\(:disabled\) \.rpt-item-go/.test(css),
  '🆕 可点行右侧要有一枚**悬停才浮现**的进入箭头（`.rpt-item-go` 常驻占位、默认 `opacity:0`）——'
  + '六行同色同重又没有下划线，"这一行能点"只能靠悬停变色去猜')

/* ── 🆕 2026-10-31（用户：「默认模板太少了，只适用于公安行业」）────────────
   左栏按**业务域**分组（相当于"文件夹"，但只一层）。
   🔴 三条分开判，因为失效形态各不相同：
   ① 组序必须取**服务端 `domains`**；按"第一次出现的顺序"排的话，注册表里插一条
      模板就会悄悄换组序，而屏上看着仍像一个正常列表；
   ② 无域（从零建的自定义模板）必须归「我的模板」，且该组**永远排第一**
      （🆕 2026-11-01 用户：「我的模版放在最上方」）—— 它排最后时，模板一多就要滚过
      五个行业组才能找到自己那几份；而"我的"正是每天要动的那一组；
   ③ 组头必须比行标题**轻**：组头一旦和 18px 模板名同重，"分组"就变成两个标题抢主次。 */
assert(/const MY_GROUP = '我的模板'/.test(script)
  && /function groupOf\(t\) \{/.test(script)
  && /if \(t\.custom && t\.visibility === 'private' && t\.mine\) return MY_GROUP/.test(script)
  && /return t\.domain \|\| MY_GROUP/.test(script)
  && /const rankOf = \(n\) => \(n === MY_GROUP \? -1 : \(domainRank\.value\[n\] \?\? 1e6\)\)/.test(script)
  && /names\.sort\(\(a, b\) => rankOf\(a\) - rankOf\(b\)\)/.test(script),
  '🆕 左栏分组：组序走服务端 `domains`；「我的模板」**永远第一组**（`-1`，⛔ 改回 `Infinity`）——'
  + '按出现顺序排会在注册表插一条模板时**静默换组序**；无域的自定义模板插在行业组里，'
  + '用户会把它当成某行业的出厂模板。'
  + '🆕 且**自己的私有模板一律进「我的模板」（⛔ 按它继承的 domain 落行业组）**——'
  + '从「金融」另存出来的个人模板埋在金融组里，用户找不到"我攒的那几份"')
assert(/tplDomains\.value = Array\.isArray\(tplOut\.domains\)/.test(script)
  && /<template v-for="grp in templateGroups" :key="grp\.domain">/.test(tplSrc)
  && /class="rpt-group-h"/.test(tplSrc)
  && /\{\{ grp\.domain \}\}/.test(tplSrc)
  && /\{\{ grp\.items\.length \}\}/.test(tplSrc)
  && /v-for="t in grp\.items"/.test(tplSrc),
  '🆕 左栏列表必须**先分组再渲染**（组头 = 域 + 计数，⛔ 平铺 `visibleTemplates`）——'
  + '九份模板平铺时，金融/航运的新模板和反诈那四份糊在一起，用户先看到的仍是"全是公安"')
/* 🔴 2026-10-31（用户：「默认需要折叠吧」）：组头是**折叠开关**，默认收起。
   三条一起钉，缺一条都会**静默退化成"全展开"或"点了没反应"**：
   ① 组头是 `button` 且带 `aria-expanded`（rol 语义，读屏要知道开着还是关着）；
   ② 行被 `v-if="isGroupOpen(...)"` 包住（⛔ `v-show`：`v-show` 藏的是 `display`，
      模板多了之后 DOM 里仍是一长串，`aria` 树里也全在）；
   ③ 点击走 `toggleRailGroup` —— ⚠️ 右栏表单折叠另有 `toggleGroup`，**同名函数存在**，
      写错名字**构建不报错**，只会去拨右栏那四组（左栏点了没反应）。
   ④ 默认收起 + 搜索全展开 + 选中项那组自动展开：三条缺一条都会让人断定"搜不到/
      这份模板不在列表里"。 */
assert(/:aria-expanded="isGroupOpen\(grp\.domain\)"/.test(tplSrc)
  && /@click="toggleRailGroup\(grp\.domain\)"/.test(tplSrc)
  && /<div v-if="isGroupOpen\(grp\.domain\)" class="rpt-group-body">/.test(tplSrc)
  && /class="rpt-group-caret"/.test(tplSrc),
  '🆕 左栏组头必须是**折叠开关**：`aria-expanded` + `v-if="isGroupOpen(...)"` 包住行 ——'
  + '⛔ `v-show`（模板一多 DOM 与读屏树里仍是一长串）；⛔ 调成右栏那个 `toggleGroup`'
  + '（同名函数存在、构建不报错，点了只会去拨右栏四组，左栏像坏了一样）')
/* 🆕 2026-10-31 第二轮（用户：「文件夹这么小，里面卡片又这么大，这也不好看」）：
   层级靠**容器形态**而不是字号堆 —— 三样一起判，缺一样就退回"一行小字 + 一摞大卡"：
   ① 文件夹条有**自己的底与边、38px 高**（⛔ 透明一行字）；
   ② 组名走 `--c-text` + 13px/600（muted 会让整条读成"禁用的东西"）；
   ③ 卡片区有**左缩进 + 引导线**（`rpt-group-body`），"这些卡属于上面那条"由位置说出来；
   ④ 卡片收过一档（64px / 元信息 14px）—— 文件夹抬起来之后卡片不必再靠"大"抢主体。 */
/* 🆕 2026-10-31（原型重排）：组头从 38px 文件夹横条收成**一行小字标签**。
   原型列表没有分组（模板少），但我们的十几份必须分组；分组只承担"分隔 + 计数"，
   视觉上让位给模板卡。⚠️ 三条一起判，缺一条就会退回"一条横条压着一摞卡"。
   ③ 卡片区不再左缩进/画引导线：原型是一张卡里的列表，缩进反而是"多余的一层"。 */
assert(/\.rpt-group-h\{[^}]*min-height:24px/.test(css)
  && /\.rpt-group-h\{[^}]*background:none/.test(css)
  && /\.rpt-group-h\{[^}]*border:none/.test(css),
  '🆕 左栏组头是一行**小字标签**（24px / 无底 / 无边）—— '
  + '退回 38px 文件夹横条会把左栏撑成"文件夹 + 一摞卡"的两层结构')
assert(/\.rpt-group-name\{[^}]*font-size:var\(--rpt-fs-group\);font-weight:600;color:inherit/.test(css)
  && /\.rpt-group-body\{[^}]*margin:2px 0 0;padding:0\}/.test(css),
  '🆕 组名 **11.5px/600**（继承组头色），卡片区**不缩进、无引导线** ——'
  + '原型里列表只是一张卡里的条目，再缩进一层就成了"卡套卡"')
assert(/\.rpt-item\{[^}]*min-height:0/.test(css)
  && /\.rpt-item-meta\{[^}]*font-size:11px/.test(css),
  '🆕 模板行不设最小高、元信息 11px —— 与原型 `tpl` 一致：'
  + '行高由内容（两行）决定，多出来的空白会让六份模板占满一屏')
assert(/const railOpen = ref\(\{\}\)/.test(script)
  && /if \(tplQuery\.value\.trim\(\)\) return true/.test(script)
  && /const manual = railOpen\.value\[name\]/.test(script)
  && /if \(manual !== undefined\) return manual/.test(script)
  && /return !!curTpl && groupOf\(curTpl\) === name/.test(script),
  '🆕 折叠的默认规则：**搜索中全展开**（命中项藏在收起组里等于"搜不到"）、'
  + '**手动拨过的优先**（⛔ 取反"默认规则"：默认规则含"选中项那组开着"，'
  + '取反会让选中项所在组的组头**点不动**）、**默认只开选中项那组**（右栏正显示着它）')
/* 🔴 `domains` 必须从 store 里**转发**出来。视图那一侧接得再对，store 少返回一个键
   就是 `undefined` ⇒ 界面静默退回"按出现顺序"（今天恰好与 `spec.DOMAINS` 同序，
   所以**看不出坏**，插一条新模板才发现组序莫名其妙换了一次）。 */
assert(/domains: Array\.isArray\(d\.domains\) \? d\.domains : \[\]/.test(storeSrc),
  '🆕 `listReportTemplates()` 必须把服务端的 `domains` 原样转发 —— 漏了不报错，'
  + '只是组序悄悄变成"出现顺序"（今天两种顺序恰好一样 ⇒ 靠看屏验证不出来）')
/* 🆕 个人模板：角标 + 权限 + 提升为空间模板。
   ① 「个人」角标与「自定义」**并排**出现 ⇒ 颜色必须和 `.mine` 不同，否则两个灰药丸
      等于一个标签；
   ② 写操作给 **`canEditTpl`**（管理员或这份是我建的），⛔ 不是 `canPlan` ——
      普通用户现在能建、当然也要能改自己的；
   ③ 另存入口**不再挂 `canPlan`**：普通用户存下来的是个人模板；
   ④ 「设为空间模板」只在**管理员看私有模板**时出现（服务端同权 403）。 */
assert(/<span v-if="t\.visibility === 'private'" class="rpt-item-badge priv">个人<\/span>/.test(tplSrc)
  && /\.rpt-item-badge\.priv\{[^}]*color:var\(--c-accent\)/.test(css),
  '🆕 个人模板的「个人」角标：与「自定义」并排出现，必须靠**颜色**区分'
  + '（两个灰药丸并排等于一个标签）')
assert(/const canEditTpl = computed\(\(\) => \{/.test(script)
  && /return !!\(t\.editable && t\.mine\)/.test(script)
  && /v-if="canEditTpl"/.test(tplSrc),
  '🆕 模板写入口的判据是 `canEditTpl`（管理员 或 这份是我建的），⛔ `canPlan` ——'
  + '普通用户能建个人模板却看不到改名/删除按钮，等于建了个不能改的东西')
assert(/<div v-if="!cur\.editable" class="rpt-tplcard-foot">/.test(tplSrc)
  && !/v-if="canPlan && !cur\.editable"/.test(tplSrc),
  '🆕 「另存一份可改的副本」必须对所有登录用户开放（存下来是个人模板）——'
  + '仍挂 `canPlan` 的话，普通用户被那句"支持自建"骗着去找一个不存在的按钮')
assert(/v-if="canPlan && cur\.visibility === 'private'"/.test(tplSrc)
  && /@click="promoteTemplate"/.test(tplSrc)
  && /async function promoteTemplate\(\) \{/.test(script)
  && /updateReportTemplate\(cur\.value\.id, \{ visibility: 'space' \}\)/.test(script),
  '🆕 「设为空间模板」：只在管理员看**私有**模板时出现，⛔ 任何人任何模板都摆一颗 ——'
  + '非管理员点了服务端 403；而"拨完同事都能用"这层后果要写在按钮 `title` 里')
/* 🆕 2026-10-31 第二轮：这条**口径整个翻了** —— 从"组头要轻（muted 小字）"改成
   "组头是一条文件夹横条"。原来的判据（muted + 计数实底）在用户眼里就是问题本身，
   所以⛔ 不是删断言，而是把判据换成新形态（见上面那三条）。
   计数药丸仍在，但底色从 `--c-surface-alt` 换成 `--c-surface`：它现在坐在
   `--c-surface-alt` 的横条上，同色会**静默消失**（只要边在才看得见）。 */
assert(/\.rpt-group-n\{[^}]*border:1px solid var\(--rp-line\)/.test(css)
  && /\.rpt-group-n\{[^}]*background:var\(--c-surface\)/.test(css),
  '🆕 组头计数药丸：描边 + `--c-surface` 底 —— 它坐在卡面（`--c-surface`）上，'
  + '同色底会让药丸**只剩一圈边**（数字像浮在行上）')
/* 🔴 2026-10-31（用户提出）：「该卡片上的标题，要比左侧模版列表的字体更大」。
   判**大小关系**而不是一个字面量：左栏行名走 `--rpt-fs`、标题是另一处字面量，
   两边各写一个数字时把标题改小照样"每处都有字号" ⇒ 这里从两处各自抠出像素再比。
   ⚠️ 间距取 6px 而不是 1px：24 vs 18 差 6 才一眼看出层级（只差一两档时用户先说的就是"一样大"）。 */
/* 🆕 2026-11-07：报告屏的字号阶梯已收成 `--rpt-fs-*` 令牌（见
   `tests/test_agent_css_scale.py::_RPT_FS_RAMP`）。⇒ 取值必须**穿一层令牌**，
   否则 `font-size:var(--rpt-fs-item)` 会被读成 0 —— 不是"变小了"，是**读不到**。
   🔴 令牌的像素值**从同一个 `css` 里读**（⛔ 不在这份检查里抄一份常量表）：
   抄一份就等于两份真值，改 `agent.css` 那份、漏这份 ⇒ 这里比的是过期数字而全绿。 */
const _pxOf = (s) => Number((s || '').match(/([0-9.]+)px/) ? (s || '').match(/([0-9.]+)px/)[1] : 0)
const rptTokPx = (tok) => _pxOf((css.match(new RegExp(tok.replace(/[-]/g, '\\-') + ':([0-9.]+px)')) || [])[1])
const fsPxOf = (rule) => {
  const lit = rule.match(/font-size:([0-9.]+)px/)
  if (lit) return Number(lit[1])
  const tok = rule.match(/font-size:var\((--rpt-fs[\w-]*)\)/)
  return tok ? rptTokPx(tok[1]) : 0
}
const tplTitlePx = fsPxOf((css.match(/\.rpt-tpl-title\{[^}]*\}/) || [''])[0])
const railFsPx = _pxOf(((css.match(/\.rpt-view\{[^}]*\}/) || [''])[0]
  .match(/--rpt-fs:([0-9.]+px)/) || [])[1])
/* 🆕 2026-10-31（原型 `conf-title`）：标题 21px 衬线，左栏行名 13.5px。
   下限从 22 放到 20：原型就是 21px —— 字号不是它的层级来源，**衬线 + 独立卡片**才是。
   ⚠️ 关系判据仍保留（标题必须明显大于行名）：只钉字面量时把行名改大照样"每处都有字号"。 */
assert(/class="rpt-tpl-title"/.test(tplSrc) && /font-weight:700/.test(
  (css.match(/\.rpt-tpl-title\{[^}]*\}/) || [''])[0])
  && tplTitlePx >= 20 && railFsPx > 0 && tplTitlePx >= railFsPx + 6,
  `🔴 模板标题要**明显大于左栏模板行的字**（左栏 ${railFsPx}px ⇒ 标题 ${tplTitlePx}px，须 ≥ 左栏+6）——`
  + '只大一两像素时屏上看不出层级，用户会以为"标题和列表一样大"')
/* 🧩 2026-11-07 拆壳：操作条本体搬进 `ReportActionsBar.vue` ⇒ 它的父链在**子件内部**，
   "不在 `.rpt-editor-main` 里"这一半恒真。**位置**那一半不在这里判 —— 它与"分属两个区域"
   是同一件事，统一由下面 `scrollWrap` 那条（SR27）在**父屏**判，免得两处各判一半、各自失效。
   这里只管**形状**：横跨整个右栏的那条类名在、按钮组靠右。 */
const actionBar = byCls('rpt-actions-bar')
assert(actionBar.length === 1
  && !parentsOf(actionBar[0]).some((n) => hasCls(n, 'rpt-editor-main'))
  && byCls('rpt-footacts').length === 1
  && /\.rpt-footacts\{[^}]*margin-left:auto/.test(css),
  '🆕 底部操作条要**横跨整个右栏**（在 `.rpt-editor-main` 之外，按钮组靠右）——'
  + '住在表单列里只能占半屏宽，右边辅栏下沿是一片空白')
/* 🆕 2026-11-01（用户：「后下角三个操作按钮是不是也需要参考下我发的代码」⇒ 原型 `.actionbar`）：
   左侧一句结论改成**带底药丸 + 图标**；右侧三颗键**各带一枚图标**、主次只靠"保存实心"表达。 */
const precheckIcon = nodes.find((n) => hasCls(n, 'rpt-precheck-i'))
assert(precheckIcon
  && /precheck\.tone === 'ok' \? Icons\.check : Icons\.alert/.test(String(exp(precheckIcon, 'html'))),
  '🆕 2026-11-01 / 2026-11-06：底栏那句结论前面的图标必须由 `precheck.tone` 驱动'
  + '（绿=勾 / 黄红=警示）—— 只换底色不换图标时，屏上会出现「绿勾 + 红底」，两处各说各的')
const footBtns = (byCls('rpt-footacts')[0] || { children: [] }).children
  .filter((n) => n.type === 1 && n.tag === 'button')
assert(footBtns.length === 4
  && footBtns.filter((n) => n.children.some((c) => c.type === 1 && exp(c, 'html'))).length === 3
  && footBtns.filter((n) => hasCls(n, 'primary')).length === 1
  && !/rpt-btn-text/.test(tplSrc + css),
  '🆕 2026-11-01：底栏三颗键（试跑 / 预览 / 保存）**各带一枚图标**，其中**只有一颗**实心主色；'
  + '把某颗做成"纯文字"来拉开档位时，它在按钮组里像一句标签 —— 用户会以为点不动（原型不是这样）')
/* 🆕 2026-11-01（用户：「新建空白模板只是一个 svg 放在这行右侧；可用与缺模块可以删掉」）：
   筛选行只留「全部」计数，右端是新建图标键。⚠️ 判的是**行内关系**（同一行、一左一右），
   ⛔ 不是"页面上有这两件" —— 分开放在三行里也各自都能通过，而屏上已经不对了。 */
const filterRow = byCls('rpt-filterrow')[0]
assert(filterRow
  && filterRow.children.filter((n) => n.type === 1 && hasCls(n, 'rpt-filter')).length === 1
  && filterRow.children.filter((n) => n.type === 1 && hasCls(n, 'rpt-newtpl')).length === 1
  && /Icons\.plus/.test(tplSrc)
  && !/RAIL_FILTERS/.test(script) && !/tplFilter/.test(script)
  && /class="rpt-rail-sub"/.test(tplSrc) && /\.rpt-rail-sub\{/.test(css),
  '🆕 左栏筛选行只剩「全部」计数 + 右端**新建图标键**（同一行），'
  + '且「可用 / 缺模块」两档已删 —— ⛔ 退回三颗药丸或把新建键单占一行')
/* 🆕 2026-10-30（第十一轮，用户提出）：「向导建报告」放回搜索框**正下方**、与它**同高同宽**。
   用户原话：「这个搜索框高度在现有基础上再增加1/2高度」「哪个向导建报告也需要一样的
   高宽度，放在搜索模版下方」。
   ⚠️ 判"同高"要**取值不比字面**：两处 CSS 各自写死了 45px，从规则里抠出高度再比 ——
   只判"两边都有 height"的话，一处改成 40px 一处 60px 也照样绿。 */
/* ⚠️ 选择器带**两个类名**（`.rpt-in.rpt-search` / `.tk-btn.rpt-wizard-btn`）：
   单个类名与 `.rpt-in` / `.tk-btn` 同级，而它们在样式表里更靠后 ⇒ `flex:1` 覆盖写死的高度
   （实测就是 CSS 写着 45px、屏上量到 30px，而任何"CSS 里有 height"的断言照样绿）。
   ⇒ 这里连同选择器形态与 `flex:none` 一起钉。 */
const cssRuleOf = (re) => (css.match(re) || [''])[0]
const heightOf = (rule) => (rule.match(/height:\s*([0-9.]+px)/) || [, ''])[1]
const searchRule = cssRuleOf(/\.rpt-in\.rpt-search\{[^}]*\}/)
const wizardRule = cssRuleOf(/\.tk-btn\.rpt-wizard-btn\{[^}]*\}/)
const railHead = byCls('rpt-rail-head')[0]
const railKids = railHead ? railHead.children.filter((n) => n.type === 1) : []
/* 🆕 2026-10-31（原型 `searchbox`）：34px —— 上一版 45px 是用户当时「再增加1/2高度」
   的要求；按原型重排后回到 34px（左栏整列都收了一档）。⚠️ `flex:none` 仍然必需。 */
assert(heightOf(searchRule) === '34px' && /width:100%/.test(searchRule)
  && /flex:none/.test(searchRule),
  '🆕 搜索框高 **34px**（原型 `searchbox`）、满宽、且 `flex:none` ——'
  + '⚠️ `flex:none` 不是冗余：`.rpt-in` 自带 `flex:1`，在竖向 flex 里主尺寸就是高度，'
  + '会被压回内容高，而 CSS 里写着 34px')
assert(wizardRule && heightOf(wizardRule) === heightOf(searchRule)
  && /width:100%/.test(wizardRule) && /flex:none/.test(wizardRule),
  '🆕「向导建报告」与搜索框**同高同宽**（都取同一个 45px 常量）——'
  + '高度靠内边距凑出来的会差 2~4px：`<input>` 与 `<button>` 的行盒算法不同')
const subRow = byCls('rpt-rail-sub')[0]
const searchWrap = railKids[0]
assert(railKids.length >= 2
  && hasCls(searchWrap, 'rpt-search-wrap')
  && searchWrap.children.some((n) => n.type === 1 && n.tag === 'input' && hasCls(n, 'rpt-search'))
  && hasCls(railKids[1], 'rpt-wizard-btn') && railKids[1].tag === 'button'
  /* 🆕 2026-11-01：向导的产出是**计划**（`confirm` 只填表单），计划只有管理员能存 ⇒
     必须挂 `canPlan`。普通用户看到它只会走到一个存不了的出口。 */
  && exp(railKids[1], 'if') === 'canPlan'
  && subRow && !subRow.children.some((n) => n.type === 1 && n.tag === 'button'),
  '🆕「指标向导 · 配计划」是**按钮**、紧挨在搜索框**正下方**（同一容器 `rpt-rail-head` 的第 2 个子元素），'
  + '且只给 `canPlan` 看（它的产出是一份计划，普通用户存不了；⛔ 名字也别再叫"建报告"）——'
  + '⛔ 退回「6 份模板」右侧那行淡色文字链：那是个动作而不是一条说明，挤在角落既点不准也看不出是按钮')
/* 🆕 2026-10-30（用户提出）：「这个搜索模版框需要再加个放大镜的svg」。
   ⚠️ 判三件事：图标在**框内那层**（不是框外单排一颗，那个换字号就错位）、用的是**主仓拷来**的
   `Icons.search`、且 input 有左内边距给它让位（少了就让文字压在图标上）。 */
assert(byCls('rpt-search-ico').length === 1
  && /v-html="Icons\.search"/.test(tplSrc)
  && /padding-left:3[0-9]px/.test(searchRule),
  '🆕 搜索框里有**放大镜**（`.rpt-search-ico` + `Icons.search`），且左边给它留出位置 ——'
  + '⛔ 少了 `padding-left` 时 placeholder 会压在图标上，而两边"看着都有"')
/* 🆕 2026-10-30（用户提出）：「下方...建报告字体间距大点，前方也加一个svg」。 */
/* 🆕 2026-10-30（用户提出）：「边框颜色和上方搜索框一致」「字体颜色加深一点」。
   ⚠️ 判"一致"必须判**同一个变量**，⛔ 不是"两边都有 border-color"：
   两处各写一遍 color-mix 时，改一处忘一处也会通过字形检查，而屏上差一档。 */
assert(/border-color:var\(--rpt-rail-border\)/.test(searchRule)
  && /border-color:var\(--rpt-rail-border\)/.test(wizardRule)
  && /--rpt-rail-border:color-mix\(/.test(cssRuleOf(/\.rpt-rail\{[^}]*\}/)),
  '🆕 搜索框与「向导建报告」的描边走**同一个** `--rpt-rail-border`（⛔ 各写一遍 color-mix）——'
  + '两份写法改一处忘一处时两边差一档，而各自"看着都对"')
/* 🆕 2026-10-30（第二轮，用户提出）：「放大镜和内部字体颜色深度一致」。
   ⚠️ 判"一致"同样只能判**同一个变量**：图标写死一个色、placeholder 走全局，
   两份都"看着差不多"，改一处就分叉。 */
const icoRule = cssRuleOf(/\.rpt-search-ico\{[^}]*\}/)
assert(/color:var\(--rpt-search-ph\)/.test(icoRule)
  && /\.rpt-in\.rpt-search::placeholder\{color:var\(--rpt-search-ph\)\}/.test(css)
  && /--rpt-search-ph:color-mix\(/.test(cssRuleOf(/\.rpt-rail\{[^}]*\}/)),
  '🆕 放大镜与搜索框内的 placeholder **同一个色**（`--rpt-search-ph`）——'
  + '⛔ 各写一遍：图标 `--c-text-muted` 配 placeholder 70% 透明时，图标明显更黑，'
  + '看起来像"框里有两个层级"')
/* 🆕 2026-10-30（用户提出）：「两块文字字体再大点」—— 搜索框与按钮引**同一个**字号变量。
   ⚠️ 判"一样大"同样只判变量：各写一遍时改一处就成了"框里 15px、按钮 13px"。 */
/* 🆕 2026-10-31（用户提出）：「上方模板库 / 计划 / 运行记录的字要和搜索框内部文字一致」——
   左栏三件 + 页头三 tab 引**同一个** `--rpt-fs`，且变量必须挂在 `.rpt-view`（页根）：
   挂 `.rpt-rail` 或 `.rpt-shell` 时 tab 都**继承不到**（`.rpt-tabs` 在 shell 外面），
   `var()` 失效退回 body 的 16px —— 症状是"搜索框 18、tab 16"，CSS 里却只写了一处字号。 */
const tabRule = cssRuleOf(/\.rpt-tab\{[^}]*\}/)
assert(/font-size:var\(--rpt-fs\)/.test(searchRule)
  && /font-size:var\(--rpt-fs\)/.test(wizardRule)
  && tabRule && /font-size:var\(--rpt-fs\)/.test(tabRule)
  && /--rpt-fs:1[2-4]px/.test(cssRuleOf(/\.rpt-view\{[^}]*\}/))
  && !/--rpt-rail-fs/.test(css),
  '🆕 搜索框 / 「向导建报告」/ 页内三 tab 的字号引**同一个** `--rpt-fs`（13px，定义在 `.rpt-view`）——'
  + '⛔ 各写一遍：改一处时框里、按钮上和 tab 就差一档，而各自"看着都对"')
/* 🆕 2026-10-31（原型 `wizard-btn`）：字重 500、字色 `--rp-ink-2`、不再放宽字距。
   34px 的按钮里 7 个字，原型就是常规字重；600 + 字距会让它比搜索框还抢眼。 */
assert(/font-weight:500/.test(wizardRule),
  '🆕「指标向导 · 配计划」按原型是**常规字重（500）** ——'
  + '600 会让这颗次要入口比旁边的搜索框还重')
assert(/color:var\(--rp-ink-2\)/.test(wizardRule),
  '🆕「指标向导 · 配计划」的字色是 `--rp-ink-2`（原型 `ink-2`）——'
  + '⛔ 退回 `--c-text`：与模板标题同黑，它就不再是"入口"而是"正文"')
assert(/v-html="Icons\.sparkle"/.test(tplSrc),
  '🆕「指标向导 · 配计划」前面有**图标**（`Icons.sparkle`）')
/* 🆕 界面上⛔ 拿表情当图标/状态。用户原话：「状态全部用圆点 + 文字，删掉 ⚠️⛔ 这类 emoji」。
   ⚠️ 注释里仍保留表情（那是给维护者看的），所以这里要先单独抹掉 HTML 注释再判。 */
const tplBare = tplSrc.replace(/<!--[\s\S]*?-->/g, '')
const EMOJI = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{FE0F}]/u
assert(!EMOJI.test(tplBare),
  '🆕 界面文案里⛔ 再出现表情图标（⚠️ / ⛔ / 🟡 / ✅）——'
  + '状态一律「圆点 + 文字」：表情在不同系统上大小不一，读屏还会把它念成"警告标志"')
assert(/:disabled="saving \|\| checkBlocked"/.test(tplSrc)
  && /const checkBlocked = computed/.test(script),
  '🆕 保存按钮在**阻断时直接禁用**（结构不合法 / 周期没填）——'
  + '让人点一次、等 400、再从红字里反推，比灰着慢；原因就写在旁边那行红字里')

/* ── 2. 依赖模块缺的模板：仍列出 + 第二行写原因 ─────────────────────────── */
const items = byCls('rpt-item')
const itemBtn = items.filter((n) => n.tag === 'button')
assert(itemBtn.length === 1, '🔴 模板行是 `<button>`（键盘可达、`disabled` 才有语义）')
assert(itemBtn.length === 1 && exp(itemBtn[0], 'bind', 'disabled') === '!tplReady(t)',
  '🔴 不可用的模板必须 `:disabled="!tplReady(t)"` —— ⛔ 改成 `v-if` 隐藏，⛔ 退回只看模块')
assert(itemBtn.length === 1 && !dir(itemBtn[0], 'if'),
  '🔴 模板行⛔ 不能加 `v-if`（隐藏 = 用户不知道为什么没有他要的那份）')
assert(tplSrc.includes('缺模块：') && tplSrc.includes('v-else'),
  '🔴 缺模块时第二行要写「缺模块：…」（`title` 在禁用按钮上不弹，光一个 `!` 等于没说）')

/* ── 2b. 🆕 S4：模板来源（出厂 / 自定义）─────────────────────────────────
   S4 之前，出厂与"另存出来的一份"在屏幕上**长得一模一样**。三件删了不报错的事：
     a) 分不出哪一份是**活的**（改它，所有跟随的计划下一期就跟着变）；
     b) 结构坏掉的自定义模板**从列表里消失** ⇒ 引用它的计划每期失败，屏幕上看不出原因；
     c) 计划行在前端自己数 `spec_override` 的键（服务端已下发 `follows_template`，
        两处各算一遍迟早分叉 ⇒ 屏幕写"跟随"、跑的却是 fork）。 */
const tplCode = strip(tplSrc)
/* 🆕 2026-10-31：来源角标从**一枚**变**两枚**（自定义 + 个人）。判"恰好两枚"而不是
   `>= 1`：少一枚（比如个人角标被顺手删掉）时 `>=` 照样绿，而屏幕上"个人模板"
   与"空间模板"就分不出来了。 */
assert(byCls('rpt-item-badge').length === 2 && /v-if="t\.custom"/.test(tplCode)
  && /class="rpt-item-badge priv"/.test(tplCode)
  && /\.rpt-item-badge\{/.test(css),
  '🆕 自定义模板在左栏要带来源角标（`.rpt-item-badge` + `v-if="t.custom"`）；'
  + '个人模板另有「个人」角标 —— 空间用 / 只有自己看得到，这两件事必须在列表里分得出')
/* 🆕 2026-11-01（用户：「这个自定义的标志能不能弄的好看点」）：来源角标是**实底药丸**
   （999 圆角 + `--rp-primary-100` 底）。⛔ 退回"只描边" —— 一行 10px 灰字更像备注，
   看不出"这份是我建的"；⛔ 写死浅色 hex —— 深色模式下就是一格白。 */
assert(/\.rpt-item-badge\{[^}]*border-radius:var\(--radius-pill\)/.test(css)
  && /\.rpt-item-badge\.mine\{[^}]*background:var\(--rp-primary-100\)/.test(css),
  '🆕 自定义角标改成**实底药丸**（`--rp-primary-100` 底 + `--radius-pill` 圆角 = 999px）——'
  + '只描边的小字在列表里像"备注"，不像"这份是我建的"')
assert(/function tplReady\(t\) \{ return !!t && !!t\.modules_ready && !t\.error \}/.test(script),
  '🔴 坏掉的自定义模板也必须算"不可选"（`tplReady` 必须带 `!t.error`）'
  + ' —— 能选中就是"点了、然后每期都失败"')
assert(tplCode.includes('结构不可用：') && tplCode.includes('v-if="t.error"'),
  '🔴 结构坏掉的自定义模板要**留在列表里**并在第二行写原因'
  + '（隐藏 = 用户查不出"为什么引用它的计划每期都失败"）')
assert(/cur\.editable \? '自定义模板' : '出厂模板（只读）'/.test(tplCode),
  '🔴 模板头必须写明来源（出厂只读 / 自定义可改）'
  + ' —— 长得一样就分不出"这么改会不会被发版冲掉"')
/* 🆕 2026-10-31（用户：「支持自建，所有用户」）：写入口的判据从 `canPlan` 改成
   `canEditTpl`（管理员 或 这份是我建的）。⛔ 不是"所有人都能看到"：别人的私有模板
   我本来就看不到（列表已过滤），管理员看得到却该走他的管理员身份 —— 判据仍收在
   一个 computed 里，⛔ 模板里散写 `app.level >= 100 || cur.mine`。 */
assert(/v-if="canEditTpl" class="rpt-tplacts"/.test(tplCode)
  && tplCode.includes('把「模板结构」的结构存进这份模板'),
  '🔴 自定义模板的写入口给「能改这份的人」（管理员或创建者）——'
  + '「存进模板」会让所有跟随它的计划下一期跟着变；而普通用户建的个人模板必须能改')
/* 🆕 2026-11-01（用户两轮追问：「为啥自定义的模板要单独弄一块文字 … 编辑模板结构 /
   保存后，跟随它的计划下一期生效」）：
   ① 计划级「模板结构」→ 模板的搬运键**只在真有计划级改动（`struct`）时出现**；
   ② 模板自身的结构编辑入口收进**模板卡底部**（与出厂模板「另存」同一位置），
      ⛔ 卡片下面再单独占一行、也⛔ 再配一句解释（后果进 `title`）；
   ③ 编辑器容器只在展开时存在 —— 否则收起后还留着一条分隔线和一段空白。 */
const tplStructBtn = byTag('button').find((n) =>
  /tplStructOpen \? closeTplStruct\(\) : openTplStruct\(\)/.test(exp(n, 'on', 'click') || ''))
const tplStructWrap = byCls('rpt-tplstruct')[0]
const tplStructFoot = tplStructBtn
  ? parentsOf(tplStructBtn).find((p) => hasCls(p, 'rpt-tplcard-foot')) : null
assert(/<button v-if="struct" class="tk-btn" :disabled="tplBusy" @click="saveStructToTemplate"/
    .test(tplCode)
  && !tplCode.includes('「模板结构」里还没改过结构')
  && tplStructBtn && tplStructFoot
  /* 🆕 2026-11-01（用户：「这个『编辑模板结构』是否可以去掉呢」）：管理员能看见 ③
     「模板结构」⇒ 卡片底部这颗只留给**看不见 ③ 的普通用户**；⛔ 再退回 `v-else`
     （管理员屏幕上两个结构入口并存）。 */
  && /!\s*canPlan\s*&&\s*canEditTpl/.test(exp(tplStructFoot, 'else-if') || '')
  && /canPlan \? '建好去右侧「模板结构」/.test(tplCode)
  && /tplStructOpen/.test(exp(tplStructWrap, 'if') || '')
  && !tplCode.includes('保存后，跟随它的计划下一期生效')
  && !tplCode.includes('改这份模板本身的章节与槽位'),
  '🆕🔴 自定义模板的「存进模板」只在**有计划级结构改动**时出现；'
  + '「编辑模板结构」收进**模板卡底部**、且只留给**看不见 ③ 的普通用户** —— '
  + '管理员走 ③ + 「存进这份模板」就够了（凭据是 `canPlan` 即 level>=100）；'
  + '⛔ 卡片下再单独占一行 + 一句解释；⛔ 收起后还留 `.rpt-tplstruct` 的分隔线')
/* 🆕 2026-11-01（用户：「这个『编辑模板结构』是否可以去掉呢」）：管理员改模板结构
   改走 ③ ⇒ ③ 的起手值必须与模板自身编辑器**同源**（原始 `structure`），槽位对象上的
   维度/图也要搬进 `wizSlotMeta`，槽位改名时这些键跟着走 —— 否则「存进这份模板」
   会把槽位配置静默清空（而保存与生成都不报错）。 */
assert(/function editStructure\(\)[\s\S]{0,900}?cur\.value\.structure[\s\S]{0,1400}?wizSlotMeta\.value = _slotMetaFromRaw\(raw\)/
    .test(script)
  && /function _moveSlotMeta\(from, to\)/.test(script)
  && /_moveSlotMeta\(old, sec\.slots\[i\]\)/.test(script)
  && /const meta = wizSlotMeta\.value\[lb\]/.test(script),
  '🆕🔴 ③ 的结构起手值必须取**原始 `structure`**，并把槽位对象上的维度/图挂进'
  + '`wizSlotMeta`（改名也要跟着搬）—— 否则管理员用「存进这份模板」会把槽位配置静默清空')
/* 🆕 2026-10-31（用户提出）：「另存为自定义模板」那一整行删掉，收进卡片底部。
   🔴 但**入口本身不能消失**：向导是从指标反推新建，不是从这份模板派生 ⇒
   删掉它就等于出厂模板永远改不了章节。
   🆕 同日晚：**不再只给管理员** —— 普通用户另存下来的是个人模板（服务端同权）。 */
assert(/v-if="!cur\.editable" class="rpt-tplcard-foot"[\s\S]{0,80}class="rpt-tplfoot"/.test(tplCode)
  && tplCode.includes('另存一份可改的副本'),
  '🔴 出厂模板的「派生一份可改的副本」入口仍在（卡片底部、所有登录用户可用）——'
  + '⛔ 连同按钮一起删光：向导不从模板派生，删了就再也改不了出厂模板的章节')
/* 🆕 2026-10-31（用户提出）：「右侧的标题弄成一张独立的卡片」+「结构 / 版式 … 放在**卡片右下角**」。
   顺序即语义：标题+标签 → 说明 → 底部行（派生动作 + 规格），全在这张卡里。
   ⚠️ 判顺序不判像素：卡片内部再排版是设计自由，但"信息排跑到卡外面"就回到原来那种糊。 */
const cardA = tplCode.indexOf('<div class="rpt-tplcard">')
const cardZ = tplCode.indexOf('/.rpt-tplcard')
/* ⚠️ 必须**从 cardA 往后**找：向导那一屏也有一个 `.rpt-edhead`，从文件头开始搜会拿到它。 */
const iHead = tplCode.indexOf('class="rpt-edhead"', cardA)
const iMeta = tplCode.indexOf('class="rpt-tplmeta"', cardA)
const iDesc = tplCode.indexOf('class="rpt-tpl-desc"', cardA)
const iFoot = tplCode.indexOf('class="rpt-tplfoot"', cardA)
assert(cardA >= 0 && cardZ > cardA
  && iHead > cardA && iHead < iDesc && iDesc < iMeta && iMeta < iFoot && iFoot < cardZ,
  '🆕 模板头是一张**卡片**：标题+标签 → 说明 → 规格 → 派生动作，归属都在 `.rpt-tplcard` 里 ——'
  + '⛔ 规格跑回说明上面 / 跑到卡外面（又回到"与下面的表单没有边界"）')

/* 🔴 2026-10-31（用户第二次改口：「下方的一些信息…参考我的代码」）：
   规格这排从**卡片右下角**挪到**说明下面**，按原型 `meta-chips` 做成一到两行 `·` 分隔的小字。
   ⚠️ 判落位必须判**结构归属**（AST 祖先）：只判"文件里有 `.rpt-tplmeta`"时，把它挂回底部
   那一行、或者塞进 `v-if="canPlan"` 的分支里，照样绿 —— 而后者会让**普通用户看不到规格**。
   ⚠️ 那条 `::before` 分隔规则也要判：删掉它不会报错，只会退回一张五个"灰标签 + 深值"的对照表。 */
const metaEl = byCls('rpt-tplmeta')[0]
assert(metaEl && !parentsOf(metaEl).some((n) => hasCls(n, 'rpt-tplcard-foot'))
  && !parentsOf(metaEl).some((n) => hasCls(n, 'rpt-tplacts'))
  && parentsOf(metaEl).some((n) => hasCls(n, 'rpt-tplcard'))
  && /\.rpt-tplmeta-i \+ \.rpt-tplmeta-i::before\{content:'·'/.test(css)
  && !/>收起</.test(tplCode) && !/closeEditor/.test(script),
  '🔴 规格这排要**在说明下面**（卡内、⛔ 挂回底部那一行、⛔ 挪进 `canPlan` 分支）、'
  + '项间用 `·` 分隔，且「收起」按钮已删 —— 挪进管理员分支 = 普通用户看不到'
  + '这份模板是什么；退回对照表 = 五个"灰标签 + 深值"并排读起来像表格，'
  + '而它只是"这份模板是什么"的一句补充')

/* 🔴 2026-10-31（用户提出）：「docx / v1.1.0 / 3 章 / 商务（深蓝）/ 出厂模板（只读）
   这些信息**紧挨在标题后面**，不是在其下方」。
   ⚠️ 只判"标签还在卡里"时，把它们换回标题下面一行照样绿 ⇒ 判**同一个父元素**里的**先后**
   （标签与标题是兄弟、标签在后）＋ `.rpt-edhead-main` 必须是 `row`（`column` 就是"下方"那版）。 */
const tagsEl = byCls('rpt-tags')[0]
const titleEl = byCls('rpt-tpl-title')[0]
const headMainRule = (css.match(/\.rpt-edhead-main\{[^}]*\}/) || [''])[0]
const titleParent = titleEl ? parentsOf(titleEl).slice(-1)[0] : null
const tagsParent = tagsEl ? parentsOf(tagsEl).slice(-1)[0] : null
const sibs = titleParent ? titleParent.children.filter((n) => n.type === 1) : []
assert(titleEl && tagsEl && titleParent && titleParent === tagsParent
  && sibs.indexOf(tagsEl) === sibs.indexOf(titleEl) + 1
  && /flex-direction:row/.test(headMainRule) && !/flex-direction:column/.test(headMainRule),
  '🔴 模板标签要**紧跟在标题后面**（同一个父元素里的下一个兄弟、`flex-direction:row`）——'
  + '⛔ 排回标题下面一行：用户明确要求"紧挨在标题后面，不是在其下方"')

/* 🔴 卡片要**真的长得像卡**：亮一档的底 + 描边 + 卡片阴影。
   ⚠️ 而且卡底必须 ≠ 编辑器那块底（`--c-surface` vs `--c-surface-alt`）——
   两块同 token 叠在一起时边界会**静默消失**，排版上还"看着没错"。 */
/* 🆕 2026-10-31（原型 `confhead`）：卡面走 `--c-surface` + 一层从左上散开的冷光，
   描边用 `--rp-line`；下面的编辑器仍是 `--c-surface-alt` —— **两块底必须不同**，
   同 token 叠在一起时边界会静默消失。 */
assert(/\.rpt-tplcard\{[^}]*var\(--c-surface\)/.test(css)
  && /\.rpt-tplcard\{[^}]*border:1px solid var\(--rp-line\)/.test(css)
  && /\.rpt-tplcard\{[^}]*box-shadow:/.test(css)
  && /\.rpt-editor\{[^}]*background:var\(--c-surface-alt\)/.test(css),
  '🆕 模板头是**一张卡**（`--c-surface` 底 + `--rp-line` 描边 + 阴影），且卡底 ≠ 编辑器那块 `--c-surface-alt` ——'
  + '⛔ 同 token / 透明底：边界静默消失，两块糊成一片')

/* 🆕 信息排：版式 / 默认周期（有才显示）/ 计划数 / 最近使用（有计划才显示）。
   🆕 2026-11-01（用户：「结构 / 自定义结构（可编辑）… 是不是都有必要留着」）：
   ① 「结构」那项删掉 —— 上面的来源标签已经说过同一件事（可编辑与否）；
   ② 空值项不占位：没有建议周期 / 一条计划都没有 时不显示对应项；
   ③ 与上方说明之间留一行（`--space-5`，8~10px 时两段仍糊成一块）。 */
assert(tplCode.includes('>版式<') && tplCode.includes('>计划<')
  && !tplCode.includes('自定义结构（可编辑）') && !tplCode.includes('出厂结构（不可编辑）')
  && /v-if="cur\.periodic_default"[\s\S]{0,140}默认周期/.test(tplCode)
  && /v-if="tplPlanCount"[\s\S]{0,140}最近使用/.test(tplCode)
  && !/periodic_default \|\| '未建议'/.test(tplCode)
  && /\.rpt-tplmeta\{[^}]*margin:var\(--space-5\) 0 0/.test(css),
  '🆕 信息排只留**有信息量**的项：版式 / 默认周期 / 计划数 / 最近使用 ——'
  + '⛔ 「结构」与上方来源标签重复；⛔ 空值项占位（「未建议」/「还没有计划用过」）；'
  + '⛔ 与上方说明挤成一块（要空一行）')

/* 🔴 「最近使用」只许用**真跑过**的时间：`last_run_at` 的最大值。
   ⛔ 拿 `updated_at` 或 `new Date()` 凑 —— 改个名字就会显得"刚用过"，而"这份到底跑没跑过"
   从此永远查不清（本仓纪律：不知道就如实说，⛔ 编一个好看的时间）。 */
assert(/tplLastUsedText/.test(script)
  && /p\.last_run_at/.test(script) && /还没有计划用过/.test(script)
  && !/new Date\(\)\.toISOString\(\)/.test(script),
  '🆕 「最近使用」取这一份模板名下计划的 `last_run_at` 最大值，一条都没有就如实说「还没有计划用过」——'
  + '⛔ 用 `new Date()` 冒充')

/* 🆕 用户要求删掉两块：正文旁的「章节」折叠 + 出厂模板那一整行「另存」按钮。
   ⛔ 章节信息**没有丢**：① 里逐条列着章节名与槽位，再抄一遍只是重复。 */
assert(!/<summary>章节<\/summary>/.test(tplCode),
  '🆕 「章节」折叠已删 —— 章节名与槽位在①里逐条列着，再抄一遍没有增量信息')
assert(!tplCode.includes('出厂模板只读：要改就先另存一份。'),
  '🆕 出厂模板那句行内说明已删 —— 卡片头的来源标签「出厂模板（只读）」已经说过同一件事')

assert(/const fresh = out && out\.id \? templates\.value\.find\(t => t\.id === out\.id\) : null/.test(script)
  && /if \(fresh\) \{\s*\n\s*pickTemplate\(fresh\)/.test(script),
  '🔴 另存完要切到新的那一份（屏幕上什么都不变 ⇒ 用户以为另存没成功）')
assert(/struct\.value = null\s*\n\s*wizSlotMeta\.value = \{\}\s*\n\s*await loadTemplates\(\)/.test(script)
  && script.includes('已存进这份模板'),
  '🔴 存进模板后要清掉本地那份覆盖（留着 ⇒ 下一次保存顺手存成 fork，而用户要的是"跟随"）')
/* 🆕 2026-11-01：管理员改结构改走 ③ ⇒「存进这份模板」成了主路径。PUT 是整体替换，
   只发 `{ sections }` 会把模板差量里的非章节键静默重置（与模板自身编辑器同一条红线）。 */
assert(/function _tplStructureOf\(ov\)[\s\S]{0,200}?Object\.assign\(\{\}, base, ov\)/.test(script)
  && /updateReportTemplate\(cur\.value\.id, \{ structure: _tplStructureOf\(overrideOf\(\)\) \}\)/
    .test(script),
  '🆕🔴 ③ →「存进这份模板」必须把**模板当前差量的非章节键**（`title_template` /'
  + '`format` / `layout`）原样带回 —— PUT 是整体替换，只发 `{sections}` 就是静默重置')
assert(tplCode.includes('p.follows_template === false')
  && !/Object\.keys\(p\.spec_override/.test(tplCode),
  '🔴 计划行必须读服务端的 `follows_template`，⛔ 别在前端自己数 `spec_override` 的键')

/* ── 3. 折叠：默认只展开 ① + 结构错自动展开 ─────────────────────────────── */
/* 🔴 这份字面量**必须出现在两处且逐字一致**：声明处 + `pickTemplate` 的复位。
   任何一处漏键 ⇒ `openGroups.<键>` 是 `undefined` ⇒ `v-show` 恒假、折叠标题行还在，
   **点了没反应/换模板后整组静默收起**，而 build 与其余检查全绿。 */
const GROUPS = "{ binds: true, sched: false, struct: false, prompt: false }"
assert(script.includes(`const openGroups = ref(${GROUPS})`),
  '🔴 默认只展开 ①（`binds: true`，其余 false）—— 全展开就是把密度问题退回去')
assert(script.includes(`openGroups.value = ${GROUPS}`),
  `🔴 换模板时复位的折叠状态必须与声明处**逐字相同**（④ 叙述文风那组漏了键 ⇒ 静默打不开）`)
assert(/watch\(structErr, \(v\) => \{\s*\n\s*if \(v\) openGroups\.value = \{ \.\.\.openGroups\.value, struct: true \}/.test(script),
  '🔴 结构不合法时要**自动展开 ③**（否则保存按钮灰着，人不知道去哪儿改）')
const groupHeads = byCls('rpt-ghead')
assert(groupHeads.length === 4 && groupHeads.every((n) => dir(n, 'bind', 'aria-expanded')),
  '🔴 四个折叠组的标题行都要绑 `aria-expanded`（箭头由它驱动，⛔ 别另开 class 双写）')

/* ── 3b. 每章的写作要求（`narrative_hint`）+ ④ 叙述口味 ──────────────────
   这两条都是"提示词看不见、改不了"那个用户问题的落地：⛔ 别让它们退回去。 */
/* ⚠️ 2026-11-01：模板卡片里也有一份**模板自身**的章节编辑器（`.rpt-tplstruct`），
   它的写作要求输入框同样绑 `sec.narrative_hint` ⇒ 这里必须排除那一块，
   否则"恰好 1 个"会恒红 —— 而恒红的判据等于没有判据。 */
const inTplStruct = (n) => parentsOf(n).some((p) => hasCls(p, 'rpt-tplstruct'))
const hintInput = nodes.filter((n) => n.tag === 'input'
  && exp(n, 'model') === 'sec.narrative_hint' && !inTplStruct(n))
assert(hintInput.length === 1 && parentsOf(hintInput[0]).some((p) => exp(p, 'if') === 'sec.narrative'),
  '🔴 每章的「写作要求」输入框要绑 `sec.narrative_hint`，且只在勾了「让模型写一段」时出现')
assert(hintInput.length === 1 && attr(hintInput[0], 'maxlength') === '200',
  '🔴 写作要求在界面上就限 200 字（服务端 `MAX_NARRATIVE_HINT` 同值，⛔ 等 400 才发现）')
/* ⚠️ 有输入框 ≠ 送得出去：`overrideOf()` 里漏这一段，用户填的字**一个字节都不上路**，
   而保存与生成都不报错（形状合法，只是没这个键）。 */
assert(/narrative_hint/.test(script)
  && /\.\.\.\(s\.narrative_hint \? \{ narrative_hint: String\(s\.narrative_hint\) \} : \{\}\)/.test(script),
  '🔴 `overrideOf()` 必须把 `narrative_hint` 带进 `spec_override` —— 否则填了等于没填')
/* 🔴 2026-10-31（用户：「这个口味就是文风」）：文风提示词整层下线 ——
   ④ 只剩 口味 + 两遍式 + 平台红线。⛔ 别把下拉 / 新建表单 / `prompt_id` 接回来：
   接回来的表现是「界面配了文风、跑起来没有」，而界面与接口**两处都不报错**。 */
assert(!/form(?:\.value)?\.prompt_id|id="rpt-prompt"|getReportPrompt|listReportPrompts|createReportPrompt/.test(tplSrc + script),
  '🔴 ④ 里⛔ 不许再有文风下拉 / `prompt_id` / 提示词管理（那一层已下线；接回来 = 配了不生效）')
/* 红线**必须由服务端给**：前端写死一份 ⇒ 改了 `report/narrative.py::REDLINE`
   屏上还是旧的，而屏上正是用户学习它的地方。读不到也要如实说。 */
assert(tplSrc.includes('{{ promptsRedline }}') && /\.rpt-redline\{/.test(css)
  && /promptsRedline\.value = String\(\(d && d\.redline\) \|\| ''\)/.test(script)
  && /app\.getReportNarrative\(\)/.test(script),
  '🔴 平台红线要**只读可见**且来自 `GET /reports/narrative` —— ⛔ 前端写死一份（改代码屏上还是旧的），'
  + '也⛔ 静默藏掉（用户会以为平台没有红线）')
assert(/promptsErr\.value = \(e && e\.message\)/.test(script),
  '🔴 红线读不到要**如实说**并给「重试」（⛔ 拿前端写死的一份顶上 = 屏上写着一条服务端已经改过的红线）')
/* 「保存计划」/「先试一次」/「连叙述一起预览」三处必须带同一档口味 ——
   任意一处漏了，写出来的腔调就不是那份计划会用的，而人是在那份稿子上做决定的。
   ⛔ 别改成 `>= 2`：那正是漏一处还绿的口子。 */
assert((script.match(/String\(form\.value\.tone \|\| ''\)/g) || []).length === 3,
  '🆕 批 C③：`tone` 三处都送（保存计划 / 先试一次 / 连叙述预览），漏一处 = 预览/试跑的'
  + '语气档位与存下去的、定时跑出来的不一样')

/* ── 4. 筛选：当前选中项被筛掉时**不清表单** ───────────────────────────── */
assert(/const pickedNotInList = computed\(/.test(script)
  && tplSrc.includes('v-if="pickedNotInList"'),
  '🔴 筛选把当前选中项筛掉时要保留右栏 + 一行提示（⛔ 静默清掉选中 = 打一个字丢表单）')

/* ── 5. 计划表：行点击 / 操作列隔离 / 武装态 ────────────────────────────── */
const plansTbl = byCls('rpt-plans')
assert(plansTbl.length === 1, '🔴 计划 tab 是表格（`.rpt-plans`）')
const planHeads = plansTbl.length ? headers(plansTbl[0]) : []
assert(JSON.stringify(planHeads) === JSON.stringify(['名称', '模板', '状态', '周期', '下次执行', '收件人', '操作']),
  '🔴 计划表头必须是这七列（名称/模板/状态/周期/下次执行/收件人/操作），实得：' + planHeads.join('|'))

let planRow = null
walk(plansTbl[0], (n) => { if (n.tag === 'tr' && exp(n, 'on', 'click') === 'togglePlanRow(p)') planRow = n })
assert(!!planRow, '🔴 计划行点整行展开（`@click="togglePlanRow(p)"`）')

let actTd = null
walk(plansTbl[0], (n) => { if (n.tag === 'td' && hasCls(n, 'rpt-td-act')) actTd = n })
assert(!!actTd && !!dir(actTd, 'on', 'click') && dir(actTd, 'on', 'click').modifiers.some(m => m.content === 'stop'),
  '🔴 操作列必须 `@click.stop` —— 否则点「编辑 / 停用 / 删除」会顺手展开或收起行')

/* ⚠️ 只在**计划表**这棵子树里找：左栏模板行也有一颗武装删除键（`.rpt-item-del`），
   全屏 `nodes` 里会数出 2 颗，把这条"表格里恰好一颗"的判据误伤。 */
const armedBtn = []
if (byCls('rpt-td-act').length) {
  walk(plansTbl[0], (n) => {
    if (n.tag === 'button' && String(exp(n, 'bind', 'class') || '').includes('armed')) armedBtn.push(n)
  })
}
assert(armedBtn.length === 1, '🔴 删除按钮的 `:class` 里要有 `armed`（武装态）')
assert(armedBtn.length === 1 && interpsOf(armedBtn[0]).join(' ').includes('再点一次确认删除'),
  '🔴 武装态的按钮文字必须写「再点一次确认删除」')
/* 🔴 选择器漏一处 ⇒ 表格里的武装态**只剩文字变化**、红底不见（用户以为第一下没反应）。 */
assert(/\.rpt-td-act \.tk-btn\.armed,/.test(css)
  && /\.rpt-td-act \.tk-btn\.armed:hover:not\(:disabled\)/.test(css),
  '🔴 `agent.css` 的武装态必须覆盖 `.rpt-td-act`（含 `:hover` 那一条）')

/* ── 6. 运行记录表：列不许凭空造 + 明细点击隔离 ─────────────────────────── */
const runsTbl = byCls('rpt-runs')
assert(runsTbl.length === 1, '🔴 运行记录 tab 是表格（`.rpt-runs`）')
const runHeads = runsTbl.length ? headers(runsTbl[0]) : []
assert(JSON.stringify(runHeads) === JSON.stringify(['时间', '触发', '模板 / 标题', '状态', '缺口', '谁', '明细']),
  '🔴 运行记录表头必须是这七列，实得：' + runHeads.join('|'))
/* 🆕 批 C：「缺口」列**有了** —— 服务端从 `gaps_json` 现算并下发 `gap_count`（三态，
   见 10j）。但「耗时」**仍然没有**：`report_runs` 压根没存开始/结束时间，
   拿 `created_at` 反推一段不存在的时长就是编。
   🔴 这条从"两列都不许"**收窄**成"只禁耗时" —— 前提变了判据就得跟着变，
   ⛔ 不许整个删掉（删掉以后有人把「耗时」加回来时就没有人拦了）。 */
assert(!runHeads.some(h => h.includes('耗时')),
  '🔴 运行记录⛔ 不许有「耗时」列 —— `report_runs` 没存开始/结束时间，拿 `created_at` 反推 = 编')

/* 🆕 批 D：明细从**行内展开**改成**审计详情弹窗**（PRD §5.7）—— 行内那层会被滚动容器裁。 */
assert(runsTbl.length === 1
  && nodes.some((n) => n.tag === 'tr' && exp(n, 'on', 'click') === 'openAudit(r)'
    && !!dir(n, 'on', 'keydown')),
  '🔴 运行记录点一行就开审计详情（鼠标与回车都要能开）—— ⛔ 退回行内展开')
assert(!nodes.some((n) => n.tag === 'td' && hasCls(n, 'rpt-tr-detail')),
  '🔴 运行明细⛔ 再挂在行内（`rpt-tr-detail`）')

/* 🆕 BR-5：运行记录的**产物下载**。三处各能单独坏，且坏法都不报错：
   ① 用 `status` 反推「成功就有文件」⇒ 归档失败 / 本次升级之前那次 = 点了 404；
   ② 路径在视图里再拼一份 ⇒ 路由一改就是"列表里点得动、下载 404"；
   ③ 漏 `@click.stop` ⇒ 整行 `@click="openAudit(r)"`，一点下载顺手把审计详情也开关了。 */
const dl = byCls('rpt-dl')
assert(dl.length === 1 && dl[0].tag === 'a',
  '🔴 运行记录行要有 `.rpt-dl` 下载入口，且必须是 `<a>`（同源导航自带会话 cookie）')
assert(dl.length === 1 && exp(dl[0], 'if') === 'r.has_file',
  '🔴 下载入口必须 `v-if="r.has_file"` —— ⛔ 用 `status` 反推（归档失败/升级前那次没有文件）')
assert(dl.length === 1 && attr(dl[0], 'download') !== undefined,
  '🔴 必须是 `<a download>` —— 否则浏览器内联打开，把正在看的报告屏顶掉')
assert(dl.length === 1 && exp(dl[0], 'bind', 'href') === 'app.reportRunFileUrl(r.id)',
  '🔴 `:href` 只能取 `app.reportRunFileUrl(r.id)` —— 视图里再拼一份路径，两处一定会漂')
const dlClick = dl.length === 1 ? dir(dl[0], 'on', 'click') : null
assert(!!dlClick && (dlClick.modifiers || []).some((m) => m.content === 'stop'),
  '🔴🔴 下载链接必须 `@click.stop` —— 不拦就一点下载顺手把审计详情也开关了')
const appSrc = strip(read(path.join(ROOT, 'src/stores/app.js')))
assert(/function reportRunFileUrl\(runId\) \{\n?\s*return '\/api\/v1\/reports\/runs\/' \+ encodeURIComponent\(runId\) \+ '\/file'/.test(appSrc),
  '🔴 `reportRunFileUrl` 要拼 `/api/v1/reports/runs/<id>/file` 且 `runId` 走 `encodeURIComponent`')
assert(/(^|[\s,{])reportRunFileUrl,/.test(appSrc),
  '🔴 `reportRunFileUrl` 必须出现在 store 的返回对象里 —— 漏了模板拿到 `undefined`，点下载 404')
assert(/\.rpt-dl\{[^}]*color:var\(--c-accent\)/.test(css),
  '🔴 `.rpt-dl` 用 token 上色 —— 写死 hex 只在一种主题下看得见')

/* 🆕 7c「立即跑一次」。四件"点了像没反应 / 报喜不报忧"的事各钉一条：
   ① 回执画在**展开行**里 ⇒ 不展开就等于没反馈；
   ② 成败按 `ok` 判（`ok=false` 也可能是 200，⛔ 拿"请求没报错"当成功）；
   ③ 回执只画在**那条**计划的展开行（不带 `planId` ⇒ 展开谁就以为谁跑过了）；
   ④ 跑完要重读运行记录（不刷新 ⇒ 用户以为没跑成、再点一次 ⇒ 同分钟两份）。 */
const runBtn = nodes.filter((n) => n.tag === 'button' && exp(n, 'on', 'click') === 'runPlanNow(p)')
assert(runBtn.length === 1, '🔴 计划行要有「跑一次」按钮（`@click="runPlanNow(p)"`）')
assert(runBtn.length === 1 && exp(runBtn[0], 'bind', 'disabled') === 'runningPlan === p.id',
  '🔴 跑的过程中按钮必须灰着 —— 不灰就会叠第二次请求（同一分钟两份运行记录）')
const planIdCheck = 'runOut.planId === p.id'
assert(nodes.filter((n) => (exp(n, 'if') || exp(n, 'else-if') || '').includes(planIdCheck)).length === 2,
  '🔴🔴 回执的失败块与成功块都必须带 `' + planIdCheck + '` —— 少了它，展开谁就以为谁跑过了')
assert(nodes.some((n) => exp(n, 'if').includes(planIdCheck + ' && !runOut.ok')),
  '🔴🔴 失败回执的判据必须是 `!runOut.ok` —— `ok=false` 也可能 HTTP 200，'
  + '看请求报没报错 = 把一次失败画成"已生成"')
const runFn = (script.match(/async function runPlanNow\(p\) \{([\s\S]*?)\n\}/) || [])[1] || ''
assert(runFn.length > 0, '🔴 找不到 `runPlanNow`（回执靠它落地）')
assert((runFn.match(/planId: p\.id/g) || []).length === 2,
  '🔴🔴 成功与失败**两处回执**都要带 `planId: p.id` —— 模板那两处 `runOut.planId === p.id`'
  + '判的就是它；少一处 ⇒ 那种结果恒不显示，点了像没反应')
assert(runFn.indexOf('openPlanId.value = p.id') >= 0
  && runFn.indexOf('openPlanId.value = p.id') < runFn.indexOf('app.runReportPlan'),
  '🔴🔴 必须先展开那一行**再**发请求 —— 回执在展开行里，请求回来才展开时'
  + '用户看到的是"行忽然自己开了"，那几秒里什么都没显示')
assert(/await loadRuns\(\)/.test(runFn),
  '🔴 跑完必须重读运行记录 —— 不刷新的话用户以为没跑成，再点一次就是同一分钟两份')
assert(/\/api\/v1\/reports\/plans\/' \+ encodeURIComponent\(planId\) \+ '\/run'/.test(appSrc),
  '🔴 `runReportPlan` 要打 `/api/v1/reports/plans/<id>/run` 且 id 走 `encodeURIComponent`')
assert(/(^|[\s,{])runReportPlan,/.test(appSrc),
  '🔴 `runReportPlan` 必须出现在 store 的返回对象里')
assert(nodes.some((n) => labelOf(n).includes('产物归档在')),
  '🔴 回执要写明产物归档在**创建者**那里 —— 附件按创建者作用域列，'
  + '点按钮的人不是创建者时文件不在他的「文件」屏里，⛔ 别说成点一下就有')

/* ── 7. 向导：右栏、不是浮层 ─────────────────────────────────────────────── */
assert(!tplSrc.includes('ext-sk-mask') && !tplSrc.includes('ext-sk-modal'),
  '🔴 向导⛔ 不再用 `.ext-sk-mask` 浮层（矮屏会整个盖住左栏的模板列表）')
/* 🆕 拆壳第八块（2026-11-07）：向导正文搬进 `components/ReportWizard.vue`。
   🔴 两条判据**拆开**，别合回一条 —— 它们守的是两件不同的事：
     ① 子件里**只有一个**向导 section，且它自己**不写 `v-if`**
        （子件一挂载就等于"向导开着"；写了 `v-if` 就有两个开关、能出现"挂载了但不显示"）；
     ② **父屏**把它挂在 `.rpt-pane` 里的 `v-if="wizOpen"` 上 —— 这条才是"不退回浮层"的判据，
        拆壳后它住在父屏模板里，⛔ 不能继续在子件上找父链（那样 `some(...)` 会**静默放过**）。 */
const wiz = byCls('rpt-wiz')
assert(wiz.length === 1 && wiz[0].tag === 'section' && exp(wiz[0], 'if') === '',
  '🔴 向导是 `ReportWizard.vue` 里**唯一**一个 `<section class="rpt-sec rpt-wiz">`，'
  + '且子件自己⛔ 不写 `v-if`（挂载开关只归父屏）')
const wizHost = nodes.filter((n) => n.tag === 'ReportWizard' && exp(n, 'if') === 'wizOpen')
assert(wizHost.length === 1,
  '🔴 父屏要用 `<ReportWizard v-if="wizOpen">` 挂载向导（拆壳后这是唯一的开关）')
assert(srcOf(VIEW).includes("import ReportWizard from '../components/ReportWizard.vue'"),
  '🔴 父屏要显式 import `ReportWizard`（组件未注册时模板静默渲染成空标签）')
assert(wizHost.length === 1 && parentsOf(wizHost[0]).some((n) => hasCls(n, 'rpt-pane')),
  '🔴 向导必须**住在右栏** `.rpt-pane` 里（放到别处就等于退回浮层/新页面）')
const editor = byCls('rpt-editor')
assert(editor.length === 1 && exp(editor[0], 'else-if') === 'cur',
  '🔴 编辑器要改成 `v-else-if="cur"` —— 与向导争同一个位置（否则两块同时出现）')

/* ── 8. 展开行的底 ≠ 槽位块的底 ─────────────────────────────────────────── */
assert(/\.rpt-aud-body\{[^}]*background:var\(--c-surface-alt\)/.test(css)
  && /\.rpt-slot\{display:flex;flex-direction:column;gap:var\(--space-1\);\s*\n\s*padding:6px 9px;background:var\(--c-surface\)/.test(css),
  '🔴 审计弹窗体用 `--c-surface-alt`、槽位块用 `--c-surface` —— 同 token 时槽位块**静默消失**')

/* ── 9. 🆕 批 B：指标预览弹窗（PRD §5.3 / §6）─────────────────────────────── */
const pvMask = byCls('rpt-pv-mask')
assert(pvMask.length === 1 && pvMask[0].tag === 'div' && exp(pvMask[0], 'if') === 'pvCand',
  '🔴 预览弹窗必须是一个 `v-if="pvCand"` 的 div')
const tele = nodes.filter((n) => n.tag === 'Teleport')
/* ⚠️ 数量是**钉死的**：加浮层就必须来这里加一（批 5 导出配置是第三块，
   🆕 批 B2 指标候选面板是第四块 —— 它同样挂 body，即使不是遮罩弹窗；
   🆕 2026-10-31 自由生成抽屉是**第五块**；
   🆕 2026-11-04 失败浮卡是**第六块**）。
   写成 `>= 2` 会让"新浮层忘了 Teleport"照样绿 —— 那正是这条判据要防的事。 */
assert(tele.length === 6 && tele.every((t) => attr(t, 'to') === 'body') && pvMask.length === 1
  && parentsOf(pvMask[0]).some((n) => tele.includes(n)),
  '🔴 弹窗必须 `Teleport to="body"` —— `.rpt-view` 是滚动容器，浮层会被它裁掉')
assert(pvMask.length === 1 && !dir(pvMask[0], 'on', 'click'),
  '🔴🔴 点遮罩⛔ 不关闭（mask 上不挂任何 click）—— 这里数字多，手一抖就把正在看的东西关了')

const pvTabsSrc = (script.match(/const PV_TABS = \[([\s\S]*?)\n\]/) || [])[1] || ''
assert(['def', 'sql', 'rows', 'chart'].every((k) => pvTabsSrc.includes("key: '" + k + "'"))
  && (pvTabsSrc.match(/key: '/g) || []).length === 4,
  '🔴 预览弹窗必须是这四 Tab：口径说明 / 执行 SQL / 样例数据 / 图表预览')

assert(script.includes("import { mountOption } from '../lib/chart.js'")
  && script.includes('mountOption(pvChartEl.value, opt)'),
  '🔴🔴 图表 Tab 只能用**服务端给的** option（`mountOption`）—— 前端自己建 option，'
  + '弹窗里的图和下周报告里的图会不是同一张，而两边都不报错')

/* 🆕 M1~M6（规格 §5）：标题 / 默认 Tab / 复制 SQL / 图表类型下拉 / 底部只改内存的动作。 */
const pvName = byCls('rpt-pv-name')
assert(pvName.length === 1 && labelOf(pvName[0]).indexOf('指标预览｜') === 0,
  '🔴 弹窗标题必须是「指标预览｜{名称}」—— 只说名称，人分不清这是预览还是编辑器')
const pvAlert = byCls('rpt-pv-alert')
assert(pvAlert.length === 1 && exp(pvAlert[0], 'if') === '!pvCand.preview.ok'
  && parentsOf(pvAlert[0]).some((n) => hasCls(n, 'rpt-pv')),
  '🔴🔴 跑不通的横幅必须**挂在弹窗体上、Tab 之外**（M1 默认停在口径说明 —— '
  + '那一页本来没有数也没有图，少了横幅会被读成"这条没问题"）')
assert(/pvTab\.value = 'def'/.test(script) && !/pvTab\.value = c\.preview\.ok \?/.test(script),
  '🔴 默认 Tab 必须是第一个（口径说明）；跑不通**不许**靠偷换默认页来提示')
const pvKv = byCls('rpt-pv-kv')
assert(pvKv.length === 1 && /统计粒度/.test(labelOf(pvKv[0])) && /时间窗口/.test(labelOf(pvKv[0])),
  '🔴 口径说明必须补「统计粒度 / 时间窗口」两行（规格 M2）')
/* 🔴 时间窗口说的是**这次试跑真取的那一段**（`_preview` 只传分组维度、不带起止时间）。
   把向导里填的日期写上去 = 让人以为这份报告已经按那段取过数了。 */
const pvWindowFn = script.match(/const pvWindow = computed\(\(\) => \{[\s\S]*?\n\}\)/) || ['']
assert(pvWindowFn[0] !== '' && !/wiz\.value/.test(pvWindowFn[0]),
  '🔴 时间窗口⛔ 掺入向导里填的起止日期 —— 这次试跑并没有按它过滤')
assert(nodes.some((n) => n.tag === 'button' && exp(n, 'on', 'click') === 'copyPvSql')
  && /不改写 SQL/.test(tplSrc) && /function copyPvSql\(\)/.test(script)
  && /navigator\.clipboard/.test(script) && /execCommand\('copy'\)/.test(script),
  '🔴 执行 SQL 要有「复制 SQL」（含非安全上下文的兜底）并写明「路径-A 不改写 SQL」')
const pvKindsSrc = (script.match(/const PV_KINDS = \[([\s\S]*?)\n\]/) || [])[1] || ''
assert(['bar', 'line', 'pie', 'table'].every((k) => pvKindsSrc.includes("key: '" + k + "'"))
  && (pvKindsSrc.match(/key: '/g) || []).length === 4,
  '🔴 图表类型下拉必须是四档：柱状图 / 折线图 / 饼图 / 表格视图（规格 M5）')
assert(script.includes('ch.options[pvKind.value]'),
  '🔴🔴 换图表类型只能换用**服务端算好的**那一份 option（`chart.options[kind]`）—— '
  + '在前端按类型重建 option = 两份实现，弹窗的图与报告里的图会漂')
/* 🆕 2026-11-03：预览里能换图型，但换完必须**记回候选** —— 确认选用时
   `confirmWizard` 发的就是 `c.chart`；不记回 = 看着能选、生成出来还是默认档。 */
const pvOpenSrc = (script.match(/function openPreview\(c\)[\s\S]*?\n\}/) || [''])[0]
const pvKindFnSrc = (script.match(/function setPvKind\(k\)[\s\S]*?\n\}/) || [''])[0]
const pvRememberSrc = (script.match(/function _rememberPvKind\(\)[\s\S]*?\n\}/) || [''])[0]
assert(/default_kind/.test(pvOpenSrc) && /_rememberPvKind\(\)/.test(pvKindFnSrc)
  && /c\.chart\s*=/.test(pvRememberSrc) && /auto:\s*true/.test(pvRememberSrc),
  '🆕🔴 预览里选的图型要记回候选（确认后随 items 落库）；打开时默认档必须跟服务端 `default_kind` 走 —— ⛔ 写死 bar')
/* 🆕 2026-11-03 批 2：模板 / 计划两个结构编辑器都能**逐槽位**选图型。
   🔴「跟随模板」必须**删掉** `chart` 键（返回 null）：写成 `{}` 会拿空图覆盖继承，
   那一槽位就从"有图"变"没图"，而保存不报错。 */
const kindSel = byCls('rpt-kindsel')
assert(kindSel.length === 3
  && nodes.some(n => exp(n, 'on', 'change') === 'setTplSlotKind(sl, $event.target.value)')
  && nodes.some(n => exp(n, 'on', 'change') === 'setPlanSlotKind(sec.slots[li], $event.target.value)')
  && nodes.some(n => /^setPlanSlotKindOf\(r\.key, /.test(exp(n, 'on', 'change') || '')),
  '🆕🔴 模板 / 计划结构编辑器 / **① 每一行**都要能选图型（三处各一个下拉）')
const kindChartFn = (script.match(/function slotKindChart\(chart, value\)[\s\S]*?\n\}/) || [''])[0]
assert(/value === '__inherit'\) return null/.test(kindChartFn)
  && /delete out\.type/.test(kindChartFn) && /out\.auto = true/.test(kindChartFn),
  '🆕🔴「跟随模板」必须删掉 chart 键（空对象会覆盖继承）；「自动」必须删 type 并留 auto')
/* 🆕 批 3：预览与出件同口径 —— 「只出图」且图画出来了 ⇒ 预览不再画表。
   否则预览看着"表 + 图"、出件却只有图，而两处**都看着对**。 */
assert(/!\(b\.output === 'chart' && b\.chart_key\)/.test(tplSrc),
  '🆕🔴 预览里「只出图」的槽位不能再画表（图没画出来时才回落显示表）')
assert(/const slotChartTypes = computed\(\(\) => \{/.test(script) && /inheritKindHint/.test(script),
  '🆕🔴「跟随模板」那行要说明**继承下来是哪一档**（只写"跟随"会让人以为不画图）')
/* 🆕 2026-11-03 批 3：输出形式（表 + 图 / 只出图 / 只出表）逐槽位可选。
   🔴「跟随」必须**删掉** `output` 键 —— 写空串语义相同，但写死 `both` 会把
   "跟随"焊成"两边都要"，日后基础模板改成只出图时这里不跟。 */
const outSel = byCls('rpt-outsel')
assert(outSel.length >= 3
  && nodes.some(n => exp(n, 'on', 'change') === 'setTplSlotOutput(sl, $event.target.value)')
  && nodes.some(n => exp(n, 'on', 'change')
    === "setPlanSlotOutput(sec.heading + '.' + sec.slots[li], $event.target.value)")
  && nodes.some(n => /^setPlanSlotOutput\(r\.key, /.test(exp(n, 'on', 'change') || '')),
  '🆕🔴 输出形式要能逐槽位选：模板编辑器 / 计划结构编辑器 / **① 每一行**（出厂模板上唯一入口）')
/* 🆕 批 3b：只配输出的计划**不许固化结构** —— 覆盖里只发顶层 `slot_outputs`。
   🔴 判据是 `overrideOf` 的早退：`!struct && !hasOut` 才返回 null；
   只认 `if (!struct.value) return null` 的版本会让输出配置永远存不进去。 */
const overrideFn = (script.match(/function overrideOf\(\)[\s\S]*?\n\}/) || [''])[0]
assert(/if \(!struct\.value && !hasOut && !hasChart && !hasDims && !hasDiag\) return null/.test(overrideFn)
  && /ov\.slot_outputs = Object\.assign\(\{\}, outs\)/.test(overrideFn)
  && (overrideFn.match(/ov\.sections =/g) || []).length === 1,
  '🆕🔴 只改输出时要发顶层 `slot_outputs` 且**不带 `sections`**（带了=把结构固化到计划上）')
assert(/_normOutputs\(\(p\.spec_override \|\| \{\}\)\.slot_outputs\)/.test(script),
  '🆕🔴 打开已存计划必须把 `slot_outputs` 读回①的下拉（不读 ⇒ 屏上显示"跟随模板"，保存即丢）')
assert(/const planOutputs = ref\(\{\}\)/.test(script)
  && /planOutputs\.value = \{\}/.test(script),
  '🆕🔴 计划级输出必须是独立状态，换模板/恢复结构时一起清（⛔ 留在上一份模板的键上）')
assert(/function chartHint\(key\)/.test(script)
  && /const need = KIND_DIM_NEEDS\[kind\]/.test(script)
  && !/再绑一个指标会按指标名做对比图/.test(script),
  '🆕🔴 没有分组维度且只绑 1 个指标时，槽位行下要说**缺的是哪一列**（按生效图型），\n'
  + '    ⛔ 不推销"再绑一个指标做对比图"（用户 2026-11-05：「如果无法出图的话，需要说明原因啊」）')
/* 🆕 2026-11-05（用户：「比如现在这个 sql 没有选择着色的列」）：一句"没有分组维度"说不清
   缺哪一列，用户没法据此去补 ⇒ 提示必须按**生效图型**说（跟随模板时 `planSlotKindOf`
   答 `__inherit`，⛔ 不能用它）。 */
assert(/const KIND_DIM_NEEDS = \{[\s\S]*?map: '[^']*区域名[\s\S]*?\}/.test(script)
  && /heatmap: '[^']*两个分类列/.test(script)
  && /function effSlotKind\(key\)/.test(script)
  && /if \(v && v !== '__inherit'\) return v/.test(script),
  '🆕🔴 「缺哪一列」要按生效图型说（地图=区域名列 / 热力图=两个分类列），\n'
  + '    且必须走 `effSlotKind`（跟随模板时 `planSlotKindOf` 只答 `__inherit`）')
/* 🆕 2026-11-05：输出是「只出表」⇒ 这条提示**一个字都不出现**（用户没要图，提示就是噪音）。
   跟随链与后端一致：计划覆盖 → 模板槽位声明 → 缺省「表 + 图」。 */
assert(/function slotWillChart\(key\)/.test(script)
  && /if \(!n \|\| n !== 1 \|\| !slotWillChart\(key\) \|\| slotDimsOf\(key\)\.length\) return ''/.test(script),
  '🆕🔴 输出是「只出表」的槽位不许提示"画不出图"（用户没要图 ⇒ 那是噪音）')
/* 🆕 2026-11-05：说了原因就得**让人当场补上**（用户：「前端是不是应该让其选择好呢」）。 */
assert(/function dimPickEligible\(key\)/.test(script)
  && /if \(kind === 'scatter'\) return false/.test(script)
  && /source_kind \|\| ''\)\.toLowerCase\(\) === 'sql'\) return false/.test(script)
  && /if \(!dimOptionsOf\(key\)\.length\) return false/.test(script),
  '🆕🔴 分组列选择器要挡住三种选不了的情形：散点（要数值列）/ SQL 型指标（维度 400）/\n'
  + '    指标没登记可分组列（空下拉 = 骗人）')
assert(/function _oneMetricOf\(key\)[\s\S]*?names\.length === 1/.test(script)
  && /if \(slotDimsOf\(key\)\.length[\s\S]*?hasOwnProperty\.call\(planDims\.value, key\)/.test(script),
  '🆕🔴 分组列只给**恰好一个指标**的槽位（>1 走指标对比图），\n'
  + '    且模板已给维度、计划级没动过时不再出第二套控件')
const setDimFn = (script.match(/function setPlanDimOf\(key, i, col\)[\s\S]*?\n\}/) || [''])[0]
assert(/checkBound\(key\)/.test(setDimFn),
  '🆕🔴 选了分组列要立刻复验（`/reports/bindings/check` 与取数共用一份判定，⛔ 前端不猜）')
/* 🆕 2026-11-05：计划级 `slot_dims` —— 与 `slot_outputs` / `slot_charts` 同一条纪律：
   顶层键、**不带 `sections`** ⇒ 计划仍跟随模板。 */
assert(/if \(!struct\.value && !hasOut && !hasChart && !hasDims && !hasDiag\) return null/.test(overrideFn)
  && /ov\.slot_dims = Object\.assign\(\{\}, dims\)/.test(overrideFn)
  && (overrideFn.match(/ov\.slot_dims =/g) || []).length === 1,
  '🆕🔴 分组维度要走顶层 `slot_dims`（⛔ 塞进 `sections` = 把计划固化、不再跟模板）')
/* 🔴 早退认的键集必须与"能发出去的顶层覆盖"**相等**：少认一个 ⇒ 只配了那一项的
   计划被当成"没改过"直接丢掉（用户点了保存、提示成功、重开是空的）。 */
assert(/if \(!struct\.value && !hasOut && !hasChart && !hasDims && !hasDiag\) return null/.test(overrideFn),
  '🆕🔴 早退必须认全四种计划级覆盖（输出 / 图型 / 分组维度 / 示意图）')
assert(/_normDims\(\(p\.spec_override \|\| \{\}\)\.slot_dims\)/.test(script)
  && /dims: planDims\.value/.test(script)
  && /planDims\.value = _normDims\(_draft\.dims\)/.test(script),
  '🆕🔴 计划级维度必须读回 / 进草稿（少一处 ⇒ 重开或恢复草稿后屏上空白，再保存就静默抹掉）')
assert((tplSrc.match(/class="rpt-dimpick"/g) || []).length === 1
  && /v-for="c in dimOptionsOf\(r\.key\)"/.test(tplSrc)
  && /@change="setPlanDimOf\(r\.key, i - 1, \$event\.target\.value\)"/.test(tplSrc),
  '🆕🔴 槽位行里要有一颗「分组列」下拉（选项 = 指标登记的 `group_columns`），且改了就落计划')
assert(/\.rpt-dimpick\{[^}]*flex:1 1 100%/.test(css)
  && /\.rpt-dimsel\{[^}]*color:var\(--c-text\)/.test(css),
  '🆕 分组列控件独占一行、字色走 token（写死 hex 只在深色模式里消失）')
/* 🆕 2026-11-05：**按结果集的列补图**（用户：「最好是能基于拿到的数据、或者取出的列，
   让用户选择对应可分组的列呢？是不是更为合理，在不改变业务sql的前提下」）。
   🔴 红线是「**不改业务 SQL**」：做法是把已经取回来的那几列**映射成图的轴**。 */
assert(/class="rpt-hint rpt-hint-bad"/.test(tplSrc)
  && /\.rpt-hint-bad\{color:var\(--c-danger-text\)\}/.test(css),
  '🆕🔴 「这个槽位画不出图」是**问题**不是提示 ⇒ 警示色（用户原话：「是不是可以用红色显示」）')
const fetchSampleFn = (script.match(/async function fetchSlotSample\(key\)[\s\S]*?\n\}/) || [''])[0]
assert(/await app\.queryMetricRows\(m\.id \|\| m\.name/.test(fetchSampleFn)
  && /if \(!data \|\| data\.executed === false\)/.test(fetchSampleFn),
  '🆕🔴 可选的列必须来自**真跑一次取数**（与报告同一条实现），且 `executed === false` 要报错 ——\n'
  + '    「没跑起来」≠「跑出 0 行」')
const applyColsFn = (script.match(/function applySlotColumns\(key, x, y\)[\s\S]*?\n\}/) || [''])[0]
assert(/const cfg = \{ type: kind, x, series: \[y\], auto: false \}/.test(applyColsFn)
  && /planCharts\.value = Object\.assign\(\{\}, planCharts\.value, \{ \[key\]: cfg \}\)/.test(applyColsFn)
  && !/group\s+by|sql_text/i.test(applyColsFn),
  '🆕🔴 补图靠**列映射**（`{type,x,series,auto:false}` 进计划级 `slot_charts`），⛔ 不改业务 SQL；\n'
  + '    且必须合并旧键（整块替换会静默抹掉别的槽位已配的图）')
const colPickFn = (script.match(/function colPickEligible\(key\)[\s\S]*?\n\}/) || [''])[0]
assert(/if \(x === y\) return/.test(script)
  && /if \(!slotWillChart\(key\)\) return false/.test(colPickFn)
  && /if \(slotDimsOf\(key\)\.length\) return false/.test(colPickFn),
  '🆕🔴 「只出表」/已有分组列的槽位不出这套控件；同一列既当分类又当数值 ⇒ 不是一张图（不拦就存下一份注定画不出来的配置）')
assert(/if \(slotColPlanOf\(key\)\) return ''/.test(script),
  '🆕🔴 选好列之后提示必须消失（图已经能画、红字还挂着 = 谎报"画不出图"）')
assert(/v-else-if="sampleOf\(r\.key\)\.state === 'error'"/.test(tplSrc)
  && /@click="fetchSlotSample\(r\.key\)">再试一次/.test(tplSrc),
  '🆕🔴 取数失败必须留一条「再试一次」的路（错误态里那颗按钮被 `v-if` 挡掉 ⇒ 只剩红字，得刷新整页）')
assert(/\.rpt-colpick\{[^}]*flex:1 1 100%/.test(css)
  && /\.rpt-colpick-note\{[^}]*color:var\(--c-text-muted\)/.test(css)
  && /\.rpt-colpick-note\.rpt-colpick-bad\{color:var\(--c-danger-text\)\}/.test(css),
  '🆕 补图控件独占一行（同 `.rpt-dimpick`），说明走 muted、取数失败走警示色')
const outSetFn = (script.match(/function slotOutputSet\(obj, value\)[\s\S]*?\n\}/) || [''])[0]
assert(/value === '__inherit'\) delete obj\.output/.test(outSetFn),
  '🆕🔴「跟随模板」必须删掉 output 键（写死 both 会把跟随焊成"两边都要")')
assert(/'chart'/.test(script) && /'table'/.test(script) && /const SLOT_OUTPUT_OPTIONS/.test(script),
  '🆕🔴 三档写全（both / chart / table）—— 少一档用户就拨不回来')
/* 🆕 2026-11-04：**计划级图型**（`slot_charts`）。
   🔴 用户原话：「我看前端也没有办法绑定生成的图表类型啊」—— 原来只有
   「改成自定义结构」才能换图型，而那是**固化结构**、计划从此不跟出厂模板。
   判据钉住三件事：① 行有下拉、覆盖只发顶层键、打开计划要读回。 */
assert(/const planCharts = ref\(\{\}\)/.test(script)
  && /planSlotKindOf\(r\.key\)/.test(tplSrc)
  && nodes.some(n => /^setPlanSlotKindOf\(r\.key, /.test(exp(n, 'on', 'change') || '')),
  '🆕🔴 ① 每一行要有**计划级图型**下拉（键 = `r.key`，⛔ 短名）—— 否则换图型只能固化结构')
assert(/if \(!struct\.value && !hasOut && !hasChart && !hasDims && !hasDiag\) return null/.test(overrideFn)
  && /ov\.slot_charts = Object\.assign\(\{\}, charts\)/.test(overrideFn)
  && (overrideFn.match(/ov\.sections =/g) || []).length === 1,
  '🆕🔴 只改图型时要发顶层 `slot_charts` 且**不带 `sections`**（带了=把结构固化到计划上）')
assert(/_normCharts\(\(p\.spec_override \|\| \{\}\)\.slot_charts\)/.test(script),
  '🆕🔴 打开已存计划必须把 `slot_charts` 读回①的图型下拉（不读 ⇒ 显示"跟随模板"，保存即丢）')
assert((script.match(/planCharts\.value = \{\}/g) || []).length >= 2,
  '🆕🔴 计划级图型必须在换模板/恢复结构时一起清（⛔ 留在上一份模板的键上）')
assert(/\.rpt-bind-out \.rpt-kindsel\{/.test(css),
  '🆕🔴 ① 行的图型下拉要有自己的样式（`.rpt-kindsel` 只写在结构编辑器里 ⇒ 这行是裸控件）')
/* 🆕 2026-11-03 批 4（轴 C）：文件格式。
   🔴 后端一直支持 pptx / md，界面没摆出来 ⇒ 用户只能改代码；
   🔴 非 docx 没有公文版式；装帧只有 docx / pdf 有 ⇒ 选择时必须当场灰掉并说明，
      否则用户在屏上选了、每期跑到导出层才失败（或者更糟：静默降级）。 */
assert(/const EXP_FORMATS = \[[\s\S]*?key: 'pptx'[\s\S]*?key: 'md'[\s\S]*?key: 'png'/.test(script),
  '🆕🔴 导出格式要摆全 docx / pdf / pptx / md / png（后三个后端一直支持）')
const expOkFn = (script.match(/function expFmtOk\(key\)[\s\S]*?\n\}/) || [''])[0]
assert(/key === 'docx'/.test(expOkFn) && /expLayout\.value !== 'plain'/.test(expOkFn)
  && /key === 'pdf'/.test(expOkFn) && /form\.value\.cover !== '1'/.test(expOkFn),
  '🆕🔴 docx 恒可选；pdf 要通用版式；pptx/md/png 还要无封面（与后端同一条规则）')
assert(/<select id="rpt-format" v-model="form\.format" class="rpt-in">/.test(tplSrc)
  && /<option value="">跟随模板（默认）<\/option>/.test(tplSrc),
  '🆕🔴 计划表单要有「导出格式」三态下拉（空 = 跟随模板）')
assert(/format: String\(form\.value\.format \|\| ''\)/.test(script),
  '🆕🔴 保存计划必须把格式送出去（恒带；空串 = 跟随模板）')
assert(/format: expTouched\.value \? expFmt\.value : String\(form\.value\.format \|\| ''\)/.test(script),
  '🆕🔴「先试一次」必须试出这份计划会得到的文件（弹窗没动 ⇒ 跟计划表单）')
assert(/format: typeof p\.format === 'string' \? p\.format : ''/.test(script),
  '🆕🔴 打开已存计划要把格式回填（⛔ 写成空串 = 每次都显示"跟随模板"）')
assert(/p\.format \|\| '跟随模板'/.test(tplSrc),
  '🆕🔴 计划卡片要写明格式（否则"跟随"与显式 PDF 在屏上看不出区别）')

const pvFootPick = script.match(/function pvPick\(\)[\s\S]*?\n\}/) || ['']
assert(pvFootPick[0].includes('wizSel.value.push') && !/confirmWizard\(|await app\.|fetch\(/.test(pvFootPick[0]),
  '🔴🔴「确认选用该指标」只改内存 `wizSel`，⛔ 在预览弹窗里调保存 / 落库接口（规格红线 3）')
assert(/\.rpt-pv-alert\{[^}]*var\(--c-warning-light\)/.test(css)
  && !/\.rpt-pv-alert\{[^}]*#[0-9a-fA-F]{3,6}/.test(css),
  '🔴 跑不通横幅上色只走 token —— 写死 hex 在深色主题下与底色同一档（本仓踩过）')

const pvMeta = byCls('rpt-pv-meta')
/* ⚠️ 元信息里「还有更多」那句挂在 `v-if` 的**表达式**上、不是插值 ⇒ 指令表达式一起收。 */
const metaTxt = pvMeta.length === 1
  ? [interpsOf(pvMeta[0]).join(' ')].concat(
      (function () {
        const acc = []
        walk(pvMeta[0], (n) => {
          for (const pr of n.props || []) if (pr.type === 7 && pr.exp) acc.push(pr.exp.content)
        })
        return acc
      })()).join(' ')
  : ''
assert(/elapsed_ms/.test(metaTxt) && /row_count/.test(metaTxt),
  '🔴 样例数据必须显示耗时与取回行数（`elapsed_ms` / `row_count`）')
assert(/truncated/.test(metaTxt),
  '🔴 `truncated` 只表示"还有更多"，必须在行数旁说清 —— ⛔ 把 20 当成总数')
const pvWarn = byCls('rpt-pv-warn')
assert(pvWarn.length === 1 && labelOf(pvWarn[0]).includes('未脱敏'),
  '🔴 这条取数路径**没有**脱敏 ⇒ 必须显式写「未脱敏」，⛔ 留白让人以为处理过了')

/* ── 9b. 🆕 批 2：Step2 指标确认的状态两档（规格 §4）────────────────────────── */
/* 🔴 两档必须按 `metric_id` 判 —— 后端说它在不在指标库里；按 `source` 判会把
   "草案推出来、但名字已经在库里"的那条写成「待确认」，确认时就多建一条同名指标。 */
assert(/c\.metric_id \? 'ok' : 'warn'/.test(tplSrc)
  && /c\.metric_id \? '已落库' : '待确认'/.test(tplSrc),
  '🔴 候选表状态必须两档（🟢已落库 / 🟡待确认），且判据是 `metric_id`')
const pickNote = byCls('rpt-wiz-picknote')
assert(pickNote.length === 1 && /待确认/.test(labelOf(pickNote[0]))
  && /语义资产库/.test(labelOf(pickNote[0])),
  '🔴🔴 表头上方必须写明：🟡 只活在内存、勾选不落库、向导最后那一下「确认」才写入语义资产库 —— '
  + '不写，人会把勾选当成保存')
assert(/\.rpt-wiz-picknote\{[^}]*var\(--c-warning-light\)/.test(css)
  && !/\.rpt-wiz-picknote\{[^}]*#[0-9a-f]{3,6}/i.test(css),
  '🔴 待确认说明条上色只走 token（写死 hex 在深色主题下与卡面同一档）')

/* ── 10. 🆕 批 B：两遍式叙述开关（PRD §5.4）──────────────────────────────── */
assert(nodes.some((n) => n.tag === 'select' && attr(n, 'id') === 'rpt-2pass'),
  '🔴 章节/叙述配置里必须有两遍式开关（三态下拉）')
assert(script.includes("two_pass: ''"),
  '🔴 开关默认必须是**空串**（= 跟随模板），⛔ 默认写成 true/false')
/* 🆕 批 3b：`overrideOf()` 改成"结构/输出各自可选"后，两遍式开关的守卫从三元表达式
   变成显式 if —— 但红线不变：**空串不下发**。判据抠的是守卫本身，
   ⛔ 别退回成只 grep `enable_two_pass_narrative`（那样把 default 下发 false 也放过去了）。 */
const twoPassFn = (script.match(/function overrideOf\(\)[\s\S]*?\n\}/) || [''])[0]
assert(/if \(struct\.value && form\.value\.two_pass !== ''\)/.test(twoPassFn)
  && /ov\.enable_two_pass_narrative = form\.value\.two_pass === '1'/.test(twoPassFn)
  && (twoPassFn.match(/enable_two_pass_narrative/g) || []).length === 1,
  '🔴🔴 留空时**不许下发** `enable_two_pass_narrative` —— 下发 `false` 等于把「跟随模板」焊死，'
  + '模板以后改了它也不跟；且全函数只许有这一处赋值')
assert(/function onTwoPass\(\)[\s\S]{0,400}?editStructure\(\)/.test(script),
  '🔴 拨开关必须先固化结构 —— 覆盖格式里没有「只钉开关」（`apply_override` 要求带 `sections`），'
  + '不固化就保存会得到 400「至少要有一章」')
/* 🆕 2026-11-01（用户：「这个默认的模板，里面的模板结构应该不允许修改吧；只有说自己
   复制一份出来，才能看到模板结构是不是更加合理呢」）：出厂模板（`cur.editable === false`）
   的 ③ **只读** —— 章节与槽位列出来，⛔ 没有「改成自定义结构」、没有编辑框；
   唯一出口是「另存一份可改的副本」，`editStructure()` 里有一道守卫。
   🆕 2026-10-31 第二轮（用户：「现在这个无法选择有问题」）：④ 的「撰写方式」下拉
   **不再禁用** —— 拨它固化的是**这份计划自己的快照**（`factorySections`），
   ⛔ 不动平台模板；拨回「跟随模板」时那份快照要清掉（否则屏上写跟随、实际已分叉）。 */
const iFactoryBranch = tplSrc.indexOf('<template v-if="!cur.editable">')
const iCopyCta = iFactoryBranch >= 0 ? tplSrc.indexOf('另存一份可改的副本', iFactoryBranch) : -1
const iEditableBranch = tplSrc.indexOf('@click="editStructure"')
const factorySeg = (iFactoryBranch >= 0 && iEditableBranch > iFactoryBranch)
  ? tplSrc.slice(iFactoryBranch, iEditableBranch) : ''
assert(iFactoryBranch >= 0 && iCopyCta > iFactoryBranch && iEditableBranch > iCopyCta
  && /rpt-outline/.test(factorySeg) && !/<input/.test(factorySeg)
  && iEditableBranch >= 0 && /改成自定义结构/.test(tplSrc)
  && !/id="rpt-2pass"(?:(?!<\/select>)[\s\S])*?:disabled=/.test(tplSrc)
  && /function editStructure\(\) \{[\s\S]{0,400}?!cur\.value\.editable\) return/.test(script)
  && /function onTwoPass\(\) \{[\s\S]{0,700}?struct\.value = factorySections\(cur\.value\)/.test(script)
  && /function onTwoPass\(\) \{[\s\S]{0,700}?if \(!cur\.value\.editable && struct\.value\) \{[\s\S]{0,80}?struct\.value = null/.test(script),
  '🔴 出厂模板的「模板结构」必须**只读**：列章节 + 一颗「另存一份可改的副本」，'
  + '⛔ 不出现「改成自定义结构」或任何章节输入框 —— 屏上看起来像"在改平台模板"，'
  + '实际却把出厂结构固化到这一份计划上（此后模板改章节它不再跟随）。'
  + '🆕 但「撰写方式」下拉**不再禁用**（用户点不动 = 功能不存在）：能拨，'
  + '出厂模板上拨开关必须先固化 `factorySections`（只钉开关的服务端格式不存在），'
  + '拨回「跟随模板」要把那份快照清掉 —— 否则屏上写跟随、计划实际已分叉')
/* 🆕 2026-10-31（用户：「相关的提示词需要显示出来啊，只读没问题，但是可以学习看看」）：
   只读分支必须把**每章的写作要求**（`narrative_hint`）摆出来 —— 它既是运行时喂给模型的
   提示词片段，也是给人照着学的样本。🔴 只读 ≠ 藏起来：⛔ 别为了「能改」把它换成输入框，
   也⛔ 别只显示个「有/无」的角标。底色必须走 token（写死 hex ⇒ 深色下整块消失）。 */
assert(iFactoryBranch >= 0 && /rpt-ohint/.test(factorySeg)
  && /v-if="s\.narrative"/.test(factorySeg)
  && /s\.narrative_hint/.test(factorySeg)
  && /（没写 —— 模型只按文风与本报告的数据自己组织）/.test(factorySeg)
  && !/<input/.test(factorySeg)
  && /\.rpt-ohint\{[^}]*var\(--c-surface-alt\)/.test(css)
  && /\.rpt-ohint-v\{[^}]*white-space:pre-wrap/.test(css),
  '🆕 出厂模板的 ③ 除了章节名与槽位，还要**只读地显示每章的写作要求**（`narrative_hint`）：'
  + '没写的章要写清「没写」而不是留白；🔴 这一支仍然⛔ 不能出现任何 <input> —— '
  + '要改就另存副本。样式底用 `--c-surface-alt`，⛔ 写死颜色（深色模式下会整块消失）')
/* 🆕 批 3（规格 S3-1）：两遍式开关**搬进向导**（确认前就定），默认「开启」。
   ⚠️ 它和计划编辑器那个下拉是同一个字段（`form.two_pass`）⇒ 出口仍然只有 `overrideOf` 一条。 */
const wiz2p = byTag('input').filter((n) => attr(n, 'name') === 'wiz-2pass')
assert(wiz2p.length === 2 && attr(wiz2p[0], 'value') === '1' && attr(wiz2p[1], 'value') === '0'
  && wiz2p.every((n) => (exp(n, 'model') === 'wizTwoPass')),
  '🔴 向导里必须有两遍式开关（开启 / 兼容单遍），值绑 `wizTwoPass`')
assert(/const wizTwoPass = ref\('1'\)/.test(script),
  '🔴 向导里那档默认必须是「开启」（`ref(\'1\')`）—— 存量模板不受影响，但新建的默认两遍式')
/* 拆壳第八块：选择在子件里、赋值在父屏里 ⇒ 这条判据必须**两头都判**，
   ⛔ 只判一头（子件里存了 `wizTwoPass` 但没 emit / 父屏写死一个字面量）都会是"界面上选了、计划里没有"。 */
assert(/emit\('apply', \{ out, twoPass: wizTwoPass\.value \}\)/.test(script)
  && /form\.value\.two_pass = twoPass === '0' \? '0' : '1'/.test(script),
  '🔴🔴 向导那一步的选择必须真的落到 `form.two_pass` —— ⛔ 界面上选了、写表单时写死')
/* 🆕 批 3（规格 S3-3）：至少一个槽位绑一个指标。不拦 = 一份"整份缺数据"的报告
   照样能存、能定时发信，正文里只有一排「⚠️ 缺数据」。 */
assert(/hasMetricSlot && !Object\.keys\(bindingsOf\(\)\)\.length/.test(script)
  && /至少给一个槽位绑上指标/.test(script),
  '🔴🔴 结构里有指标槽位却一个都没绑 ⇒ 保存要拦（⛔ 让整份缺数据的报告发出去）')

/* ── 10b. 🆕 批 4：屏上预览的叙述三态（规格 S4-1 / S4-2）──────────────────── */
/* 🔴 普通「预览」必须**显式传 false**：`@click="previewNow"` 会把 MouseEvent 当参数，
   于是每次"看看数"都变成一次 20~45s 的模型调用，而界面上什么都没变。 */
assert(byTag('button').some((n) => exp(n, 'on', 'click') === 'previewNow(false)'),
  '🔴🔴 普通「预览」必须 `previewNow(false)` —— ⛔ 直接绑函数：事件对象是 truthy，'
  + '会把一次看数的点击变成一次模型调用')
/* 🔴🔴 三态分开：跑了有告警 / 跑了但没写成 / **没跑**。第三态最容易被画成"通过"。 */
assert(tplSrc.includes('previewOut.narrative_ran')
  && tplSrc.includes('previewOut.narrative_warnings')
  && tplSrc.includes('previewNow(true)'),
  '🔴🔴 叙述核对三态必须分开，且「没跑」那一态要给一个**当场跑一次**的入口'
  + '（⛔ 把「没检查」画成「检查通过」）')
/* 只认**插值**：`v-if` 里那个调用拦不住"条件还在、数字被删了"这种改法。 */
assert(/\{\{\s*previewWarnOf\(sec\.heading\)\s*\}\}/.test(tplSrc) && /sec\.narrative/.test(tplSrc),
  '🔴 告警要**行内**贴在那一章（规格 S4-2），章节叙述正文也要显示 —— ⛔ 只给一个全局条')
assert(/\.rpt-prev-warn\{[^}]*var\(--c-warning-light\)/.test(css)
  && !/\.rpt-prev-warn\{[^}]*#[0-9a-f]{3,6}/i.test(css),
  '🔴 章内告警上色只走 token（写死 hex 在深色主题下与卡面同一档）')

/* ── 11. 🆕 批 D：审计详情弹窗（PRD §5.7）—— 五 Tab、全只读、点遮罩不关 ────── */
const audMask = byCls('rpt-aud-mask')
assert(audMask.length === 1 && audMask[0].tag === 'div' && exp(audMask[0], 'if') === 'auditRow',
  '🔴 审计详情必须是一个 `v-if="auditRow"` 的 div')
assert(audMask.length === 1 && tele.some((t) => parentsOf(audMask[0]).includes(t)),
  '🔴 审计弹窗必须 `Teleport to="body"` —— `.rpt-view` 是滚动容器，浮层会被裁')
assert(audMask.length === 1 && !dir(audMask[0], 'on', 'click'),
  '🔴🔴 点遮罩⛔ 不关闭审计详情（PRD §6：数字多，手一抖就关了）')
const audTabsSrc = (script.match(/const AUD_TABS = \[([\s\S]*?)\n\]/) || [])[1] || ''
assert(['base', 'sections', 'gaps', 'llm', 'spec'].every((k) => audTabsSrc.includes("key: '" + k + "'"))
  && (audTabsSrc.match(/key: '/g) || []).length === 5,
  '🔴 审计详情必须是这五 Tab：概要 / 章节与槽位 / 缺口与告警 / 叙述调用 / 生效结构')
/* 🔴🔴 三态：读不出来 ≠ 0 条。三处都必须**先**判 `*_error` 再判"空"。 */
assert(tplSrc.indexOf('audit.data.alerts_error') >= 0
  && tplSrc.indexOf('audit.data.alerts_error') < tplSrc.indexOf('audit.data.gaps.length'),
  '🔴🔴 缺口块：`alerts_error` 必须先判 —— ⛔ 把「当初没采」渲染成「没有缺口」')
assert(tplSrc.indexOf('audit.data.llm_calls_error') >= 0
  && tplSrc.indexOf('audit.data.llm_calls_error') < tplSrc.indexOf('audit.data.llm_calls.length'),
  '🔴🔴 叙述调用块：`llm_calls_error` 必须先判 —— ⛔ 把「没读出来」渲染成「0 次调用」')
assert(tplSrc.indexOf('audit.data.spec_snapshot_error') >= 0
  && tplSrc.indexOf('audit.data.spec_snapshot_error') < tplSrc.indexOf('!specText'),
  '🔴🔴 生效结构块：`spec_snapshot_error` 必须先判 —— ⛔ 把「早于落库那版」渲染成「结构是空的」')
/* 🔴 全只读：这里出现的按钮只许是关闭。 */
const audBtnTxt = audMask.length
  ? (function () {
      const acc = []
      walk(audMask[0], (n) => {
        if (n.tag === 'button') acc.push(labelOf(n) + '|' + interpsOf(n).join('') + '|' + (attr(n, 'aria-label') || ''))
      })
      return acc.join(' ')
    })()
  : ''
assert(audMask.length === 1 && !/保存|删除|停用|启用/.test(audBtnTxt),
  '🔴🔴 审计详情全只读 —— ⛔ 在这里出现保存/删除/停用按钮（改东西回计划与模板）')

/* ── 12. 🆕 批 E：向导拆 4 步 + 候选改表格 + 起止时间 ─────────────────────── */
const stepsSrc = (script.match(/const WIZ_STEPS = \[([\s\S]*?)\n\]/) || [])[1] || ''
assert(['1', '2', '3', '4'].every((k) => stepsSrc.includes('key: ' + k + ','))
  && (stepsSrc.match(/key: /g) || []).length === 4
  && /key: 3,[\s\S]{0,80}挑候选指标/.test(stepsSrc)
  && /key: 4,[\s\S]{0,80}确认并铺结构/.test(stepsSrc),
  '🔴 向导必须是这四步：看什么 / 时间与分组 / 挑候选指标 / 确认并铺结构')
/* 🆕 2026-11-01：题号必须写进**步进条**。正文题目是 ①~⑤，条上原来只有 1/2/3/4
   ⇒ 屏幕上两套编号并存，而 ③④⑤ 全挤在「第 2 步」里 —— 人对着「第 2 步」找不到「第 2 题」。 */
assert(/key: 1,\s*label:\s*'①②/.test(stepsSrc) && /key: 2,\s*label:\s*'③④⑤/.test(stepsSrc),
  '🆕 步进条标签必须带该步包含的题号（①② / ③④⑤）—— ⛔ 1/2/3/4 与正文 ①~⑤ 两套编号并存')
/* 第 4 步**什么都不生成**（`confirm` 只把结构与绑定铺回计划表单）⇒ 名字不许叫「生成」。 */
assert(!/key: 4,[\s\S]{0,60}label:\s*'生成'/.test(stepsSrc),
  '🆕 第 4 步⛔ 叫「生成」—— 它只铺结构，既不建计划也不出文件')

/* 🔴 步骤块必须 `v-show`（⛔ `v-if`）：`v-if` 把第 3 步的候选表整个卸载再重挂，
   已勾选（状态在 `wizSel` 里，没丢）但**滚动位置与焦点**会丢 —— 人刚滚到第 8 条就被弹回顶部。 */
const stepBlocks = nodes.filter((n) => /^wizStep === [1-4]$/.test(exp(n, 'show')))
assert(stepBlocks.length === 4
  && ['1', '2', '3', '4'].every((k) => stepBlocks.some((n) => exp(n, 'show') === 'wizStep === ' + k)),
  '🔴 四步各是一个 `v-show="wizStep === N"` 的块')
assert(!nodes.some((n) => n.tag !== 'button' && n.tag !== 'span'
  && /^wizStep === [1-4]$/.test(exp(n, 'if'))),
  '🔴🔴 步骤块⛔ 用 `v-if` —— 卸载重挂会丢滚动位置与焦点（`v-show` 才保住）')

/* 🆕 2026-11-01：每一步是一张**卡**（`.rpt-wiz-panel`）。只有 1px 分隔线的长表单
   与右栏编辑器同底色，读起来不像"一步一问"。 */
assert(stepBlocks.length === 4 && stepBlocks.every((n) => hasCls(n, 'rpt-wiz-panel'))
  && /\.rpt-wiz-panel\{[^}]*background:var\(--c-surface\)/.test(css),
  '🆕 四步各包在一张卡里（`.rpt-wiz-panel`，卡底取 `--c-surface`，⛔ 与页底同值）')

/* 🆕 2026-11-01：第 3 步入场**不能是一片空白** —— 原来正文什么都不渲染，
   唯一的「生成候选」在页脚，人得自己发现要往下滚。空态说明 + 正文里那颗按钮都要在。 */
const wizEmpty = byCls('rpt-wiz-empty')
assert(wizEmpty.length === 1
  && /wizState === 'idle'/.test(exp(wizEmpty[0], 'if') || '')
  && /wizOut/.test(exp(wizEmpty[0], 'if') || '')
  && /还没有候选/.test(labelOf(wizEmpty[0])),
  '🆕 第 3 步空态（`wizState === idle && !wizOut`）必须说明这一步要干什么，⛔ 留白')
const runBtns = nodes.filter((n) => n.tag === 'button' && hasCls(n, 'rpt-wiz-run'))
assert(runBtns.length === 2
  && runBtns.filter((n) => parentsOf(n).some((p) => hasCls(p, 'rpt-wiz-empty'))).length === 1
  && runBtns.some((n) => /wizOut/.test(exp(n, 'if') || '')),
  '🆕 两颗「生成候选 / 重新生成候选」⛔ 同时出现：一颗在空态正文里，另一颗在页脚且只在 `wizOut` 有值时')

/* 🆕 2026-11-01：页脚**吸底**。`.rpt-pane > .rpt-wiz` 是滚动容器 ⇒ 候选一多，
   「下一步 / 重新生成 / 确认 N 条」全滚到屏外；吸底条还必须**不透明**（页面底 `--c-bg`），
   否则正文从按钮下面透上来。 */
assert(/\.rpt-wiz-foot\{[^}]*position:sticky/.test(css)
  && /\.rpt-wiz-foot\{[^}]*bottom:0/.test(css)
  && /\.rpt-wiz-foot\{[^}]*background:var\(--c-bg\)/.test(css),
  '🆕 向导页脚必须吸底且不透明（`position:sticky;bottom:0;background:var(--c-bg)`）')

/* 候选：**表格**，一屏横着比"口径 / 维度 / 跑没跑通"。 */
const wizTbl = byCls('rpt-wiz-tbl')
assert(wizTbl.length === 1 && wizTbl[0].tag === 'table',
  '🔴 候选确认必须是**表格**（卡片一次只看得见一条，比不了口径）')
assert(wizTbl.length === 1
  && ['选', '指标', '详情'].every((h) => headers(wizTbl[0]).some((x) => x.includes(h)))
  && headers(wizTbl[0]).some((h) => h.includes('试跑')),
  '🔴 表格列：选 / 指标（含口径·维度）/ 试跑 / 详情')
/* 🆕 2026-11-01：候选表 **6 列 → 4 列**。「口径 / 维度」各占一列时整表 `min-width:760px`，
   而右栏 = 内容宽 − 344px ⇒ 窗口 ≲1280 时必然横向滚，「详情」按钮被推到滚动外面。
   现在这两项降成指标单元格里的两行（`.rpt-wiz-meta`）。 */
const metaCells = byCls('rpt-wiz-metak')
assert(metaCells.length === 2
  && metaCells.every((n) => parentsOf(n).some((p) => hasCls(p, 'rpt-wiz-meta')))
  && /口径/.test(labelOf(metaCells[0])) && /维度/.test(labelOf(metaCells[1])),
  '🆕 口径 / 维度降为指标单元格里的两行（`.rpt-wiz-meta`），⛔ 各占一列把表撑到横向滚')
assert(/\.rpt-wiz-tbl\{min-width:0/.test(css)
  && !/\.rpt-wiz-tbl\{min-width:7[0-9]{2}px/.test(css),
  '🆕 候选表 `min-width` 必须撤成 0 —— 760px 在右栏必然横向滚')
assert(!nodes.some((n) => hasCls(n, 'rpt-wiz-card')),
  '🔴 候选卡片已改成表格 —— 两套并存会让"哪份是准的"变成猜')

/* 🔴 勾选框挂 `@change`、⛔ `@click`：本仓踩过 —— 勾选框上挂 click 会与受控值打架，
   判据还会被写成反向的而焊成绿。 */
const pickBoxes = wizTbl.length
  ? (function () {
      const acc = []
      walk(wizTbl[0], (n) => { if (n.tag === 'input' && attr(n, 'type') === 'checkbox') acc.push(n) })
      return acc
    })()
  : []
assert(pickBoxes.length === 1 && dir(pickBoxes[0], 'on', 'change')
  && !dir(pickBoxes[0], 'on', 'click'),
  '🔴🔴 候选勾选框挂 `@change`（⛔ `@click`）—— 与受控值打架且判据容易焊成绿')
assert(pickBoxes.length === 1 && exp(pickBoxes[0], 'bind', 'disabled') === '!c.preview.ok',
  '🔴 跑不通的候选**不许勾**（勾了就进报告 ⇒ 一整槽位缺数据）')

/* 🔴 三档如实：跑不通 ⇒ 原因写在这一行；零行 ⇒ 明说零行；⛔ 都不许画成 0。 */
const tblTxt = wizTbl.length ? [labelOf(wizTbl[0])].concat(interpsOf(wizTbl[0])).join(' ') : ''
const tblExprs = []
if (wizTbl.length) {
  walk(wizTbl[0], (n) => { for (const p of n.props || []) if (p.type === 7 && p.exp) tblExprs.push(p.exp.content) })
}
const tblAll = tblTxt + ' ' + tblExprs.join(' ')
assert(tblAll.includes('跑不通') && tblAll.includes('c.preview.reason'),
  '🔴 跑不通的候选必须在**这一行**写出原因（⛔ 只给一个"失败"标记）')
assert(tblAll.includes('零行'),
  '🔴 跑通但一行没有 ⇒ 明说「零行」，⛔ 画成 0 或留白')
assert(tblAll.includes('row_count'),
  '🔴 跑通要显示**已返回**行数（`row_count`），⛔ 拿它当总数（`truncated` 只是"还有更多"）')

/* 🆕 2026-11-01：三句**定长**说明（跑不通不能加 / 直接绑定 / 新建为指标）从行里上提到
   表格上方的一条图例 —— 原来它们挂在每一行，20 条候选就重复 20 遍，把差异淹掉。 */
const wizLeg = byCls('rpt-wiz-leg')
assert(wizLeg.length === 1 && /勾选框/.test(labelOf(wizLeg[0]))
  && parentsOf(wizLeg[0]).some((p) => hasCls(p, 'rpt-wiz-picknote')),
  '🆕 逐行重复的说明上提成表头下方一条图例（`.rpt-wiz-leg`，挂在 `.rpt-wiz-picknote` 里）')
assert(!/直接绑定|新建为指标/.test(tblAll),
  '🆕 候选行内⛔ 逐行重复「直接绑定 / 新建为指标」—— 定长说明只该在图例里出现一次')

/* 🆕 2026-11-01（用户：「里面的描述都需要改一下，不要有什么icon」）：
   向导屏**里面**一颗图标都不要（入口那颗在左栏，不在这条判据的范围里）。
   取法：把向导 section 的每个 `v-html` / 指令表达式扫一遍 —— 图标全靠 `Icons.xxx` 出形状。 */
const wizIconExprs = []
if (wiz.length) {
  walk(wiz[0], (n) => {
    for (const p of n.props || []) {
      if (p.type === 7 && p.exp && /Icons\./.test(p.exp.content)) wizIconExprs.push(p.exp.content)
    }
  })
}
assert(wiz.length === 1 && wizIconExprs.length === 0,
  '🆕🔴 向导屏里⛔ 出现图标（`v-html="Icons.…"`）—— 用户：「不要有什么icon」')

/* 🆕 2026-11-01（用户：「文字我看没有左右写满」）：向导正文/摘要⛔ 限 `max-width` ——
   限宽之后右半边留一大片空白，屏上像"没写完"，也与上一张卡不同宽。 */
assert(!/\.rpt-wiz-empty>p\{[^}]*max-width/.test(css)
  && !/\.rpt-wiz-summary\{[^}]*max-width/.test(css),
  '🆕🔴 向导正文⛔ 限 `max-width` —— 用户：「文字我看没有左右写满」')

/* 🆕 2026-10-31（用户：「文字到了…后面为啥空着，直接往后写啊。这一块不是一横条吗，
   又不只是编辑区的宽度」）：模板卡那句说明⛔ 也限 `max-width`。
   `88ch` 只有 ~660px，比卡片窄一大截 ⇒ 每行都提前折行、右端留白（屏上像"只写了一半"）。
   ⚠️ 判**卡片说明这一条规则本身**：别用"整个 css 里没有 88ch"这种写法 ——
   别的屏真要限宽时会被误伤，也说不清是哪一处。 */
assert(!/\.rpt-tpl-desc\{[^}]*max-width/.test(css),
  '🆕🔴 模板卡说明⛔ 限 `max-width`（说明是卡片里的一横条，宽度跟着卡片走）')

/* 🆕 2026-11-01：屏上文案⛔ 漏出 Markdown 星号。模板里写 `**按哪个时间列**` 会被**原样**
   画出来（起止时间那行真踩过）—— 注释里允许有星号，所以先剥掉 `<!-- … -->` 再判。
   🔴 只扫**向导 section 自己**（`loc.source`）：其它屏可能真有要显示星号的文案，
   全模板扫会误伤，也说不清是哪一处。 */
const wizNobodySrc = ((wiz[0] && wiz[0].loc && wiz[0].loc.source) || '')
  .replace(/<!--[\s\S]*?-->/g, '')
assert(wizNobodySrc.length > 0 && !/\*\*/.test(wizNobodySrc),
  '🆕🔴 向导屏文案⛔ 漏出 Markdown 星号（`**…**` 会原样画在界面上）')

/* 🆕 起止时间：落在某个时间列上才有意义 ⇒ 没选时间列时输入框必须灰着。 */
const dStart = nodes.filter((n) => n.tag === 'input' && attr(n, 'id') === 'wz-start')[0]
const dEnd = nodes.filter((n) => n.tag === 'input' && attr(n, 'id') === 'wz-end')[0]
assert(!!dStart && !!dEnd && attr(dStart, 'type') === 'date' && attr(dEnd, 'type') === 'date',
  '🔴 起止时间是两个 `<input type="date">`（自由文本没法校验先后）')
assert(!!dStart && !!dEnd
  && exp(dStart, 'bind', 'disabled') === '!wiz.time_column'
  && exp(dEnd, 'bind', 'disabled') === '!wiz.time_column',
  '🔴 没选「按什么时间看」⇒ 起止时间必须灰着（没有时间列，日期无从落）')

/* 🔴🔴 两份覆盖必须分开 —— 这是整个批 E 唯一会**静默产错报告**的地方：
   写死日期进了保存路 ⇒ 定期计划每周取同一段数，而标题按计划周期写"本周"。 */
const fnBody = (name) => {
  /* 形参写成 `[^)]*`：批 4 给 `previewNow` 加了一个 `narrative` 形参，
     旧的 `\\(\\)` 会**静默取到空串** ⇒ 三条判据一起假红（看着像功能坏了）。 */
  const m = script.match(new RegExp('function ' + name + '\\([^)]*\\)\\s*\\{([\\s\\S]*?)\\n\\}'))
  return m ? m[1] : ''
}
const ovBody = fnBody('overrideOf')
const pvOvBody = fnBody('previewOverride')
assert(ovBody.length > 0 && pvOvBody.length > 0,
  '🔴 `overrideOf()` 与 `previewOverride()` 两份覆盖都要在')
assert(ovBody.length > 0 && !ovBody.includes('time_range'),
  '🔴🔴 保存路（`overrideOf`）里⛔ 出现 `time_range` —— 写死日期后定时报告每周取同一段数，'
  + '而正文标题按计划周期写着"本周"（一份看起来完全正常的错报告）')
assert(pvOvBody.includes('time_range') && /field:\s*r\.field/.test(pvOvBody),
  '🔴 试跑路（`previewOverride`）必须把起止时间叠成 `{field,start,end}` 进槽位')
/* 🆕 2026-11-28：合法的携带点从「只有试跑路」放宽到三处 —— `previewOverride`（试跑 / 屏上预览）、
   `checkBound`（槽位预检）、`checkPickOptions`（候选预检），后两条要带**同一对**日期，
   否则预检判的是"没填日期"的另一种口径。🔴 判据本身不放松：保存路 `overrideOf` 逐字不许有（上一条），
   这三个函数体外**任何**一处出现 ⇒ 计数对不上 ⇒ 红。 */
const _trCarried = ['previewOverride', 'checkBound', 'checkPickOptions']
  .reduce((n, f) => n + ((fnBody(f).match(/time_range/g) || []).length), 0)
const _trTotal = (script.match(/time_range/g) || []).length
assert(_trTotal > 0 && _trTotal === _trCarried,
  '🔴🔴 `time_range` **只许**出现在试跑路与两条预检路里（实测全仓 ' + _trTotal
  + ' 处、这三个函数内 ' + _trCarried + ' 处）—— 落进保存路 ⇒ 写死日期进定期计划；'
  + '落进别处 ⇒ 又多一份没人维护的载荷形状')
assert(/spec_override:\s*previewOverride\(\)/.test(fnBody('runNow'))
  && /spec_override:\s*previewOverride\(\)/.test(fnBody('previewNow')),
  '🔴 「先试一次」与屏上预览都要带起止时间（`previewOverride()`）')
assert(/spec_override:\s*overrideOf\(\)/.test(script),
  '🔴 保存计划仍走 `overrideOf()`（⛔ 顺手换成 previewOverride —— 日期就进了计划）')
assert(/const _rErr = wizRangeErr\.value \|\| planRangeErr\.value/.test(fnBody('runNow'))
  && /const _rErr = wizRangeErr\.value \|\| planRangeErr\.value/.test(fnBody('previewNow')),
  '🔴 起止时间不自洽（缺一头 / 起晚于止）⇒ 当场拦，⛔ 静默按全量取数 —— '
  + '向导的起止时间与计划的统计区间**两处都要拦**（只拦一处 = 另一处填错了照样发出去）')
/* 🆕 2026-11-28：右栏常驻「本次试跑区间」（以前这对日期只活在管理员的计划向导里 ⇒ 非管理员
   遇到「要一对起止日期」的指标时**没有任何入口**能填，候选恒灰）。判据五件：两个日期框接到
   同一对真值、快捷档按**本地日历日**拼、预检载荷同源、区间一变清缓存重检、图标真改得动。 */
const trDates = nodes.filter((n) => n.tag === 'input' && hasCls(n, 'rpt-tr-date'))
assert(trDates.length === 2 && attr(trDates[0], 'type') === 'date'
  && attr(trDates[1], 'type') === 'date'
  && exp(trDates[0], 'model') === 'form.range_start'
  && exp(trDates[1], 'model') === 'form.range_end',
  '🆕🔴 本次试跑区间是两个 `<input type="date">`，分别绑 `form.range_start` / `form.range_end` —— '
  + '另存一份状态就与计划向导、与 `runNow` 发出去的载荷不是同一对日期了')
/* ⚠️ 判**拼日期那一行**（`fmt`），⛔ 不是整段里「有没有 `getFullYear()`」—— 函数里
   `start` 的计算也用 `end.getFullYear()`，按整段判的话把 `fmt` 换成 UTC 也照样绿。 */
assert(fnBody('fillTrialRange')
  .includes('const fmt = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1)')
  && !/toISOString|getUTC/.test(fnBody('fillTrialRange')),
  '🆕🔴 快捷档要按**本地日历日**拼日期（`getFullYear/getMonth/getDate`）—— `toISOString()` 走 UTC，'
  + '东八区早上 8 点前点「近 7 天」会少一天，而屏上两个日期都看着正常')
assert(/function trialRangeForCheck\(\)[\s\S]{0,400}?return \(st && en && !planRangeErr\.value\) \? \{ start: st, end: en \} : null/
  .test(script),
  '🆕🔴 预检要带的那对日期必须**成对且自洽**才发（否则发 `null`）：起的比止的晚还照发，'
  + '等于让预检去判一个永远不会执行的区间，绿勾也是假的')
assert(/watch\(\[\(\) => form\.value\.range_start, \(\) => form\.value\.range_end\][\s\S]{0,500}?pickCache\.clear\(\)[\s\S]{0,300}?checkAllBound\(\)/
  .test(script),
  '🆕🔴 区间一变就要**清预检缓存并重检** —— 缓存签名不含这对日期时，改了区间屏上还挂着上一段日期'
  + '的红字/绿勾，而两种状态都看着不像坏')
assert(/\.rpt-trialrange \.rpt-tr-title span\[aria-hidden\] svg\{[^}]*width:15px!important/.test(css),
  '🆕🔴 `.rpt-trialrange` 的图标尺寸必须 `!important` —— `I()` 发的 svg 自带行内 18px，'
  + '普通选择器一次都不生效（`agent.css:571` / `:749` 两处老账），且没有任何报错')

/* 🆕 2026-11-04：区间没作用到的指标必须在屏上**点名**（屏上预览 + 生成回执两处）。
   🔴 以前 `range_unapplied` 只在「保存计划」时提示 ⇒ 试跑时一句话没有，而正文照写
   「数据区间：X ~ Y」，用户只能以为那条 SQL 没跑（实际跑了，跑的却是全量）。 */
assert((tplSrc.match(/v-if="(previewOut|genOut)\.range_unapplied/g) || []).length === 2,
  '🆕🔴 「统计区间对哪些指标不生效」必须两处都显示（屏上预览 + 生成回执）——'
  + '⛔ 只做一处：另一条入口的人看到的是"配了区间、数还是全量"，且两处都不报错')
assert(tplSrc.includes('previewOut.range_unapplied') && tplSrc.includes('genOut.range_unapplied'),
  '🆕🔴 两处回执都要读各自的响应字段（⛔ 预览读 genOut / 生成读 previewOut）')

/* 步进：灰着的「下一步」必须有**理由**；且只许往回跳（⛔ 跳过必填项）。 */
assert(/const canNext = computed/.test(script) && /const nextWhy = computed/.test(script)
  && /class="tk-dim rpt-wiz-why">\{\{ nextWhy \}\}/.test(tplSrc),
  '🔴 「下一步」灰着时必须在旁边写**缺什么**（`nextWhy`）—— 灰而不说，人原地反复点')
assert(/wizStep\.value === 3\) return[\s\S]{0,80}sel\.value\.length > 0/.test(script),
  '🔴 第 3 步没勾任何指标就不许下一步（一条都没选 ⇒ 建一份全缺数据的报告）')
assert(/function goStep\(k\) \{[\s\S]{0,80}Number\(k\) < wizStep\.value/.test(script),
  '🔴 步骤条只许**往回**跳（⛔ 跳过「确认指标」直接去生成）')

/* 第 4 步：按下去之前把"要生成什么"摆清楚，并再说一遍日期只作用于这一次。 */
const sumNode = byCls('rpt-wiz-summary')[0]
const sumTxt = sumNode ? [labelOf(sumNode)].concat(interpsOf(sumNode)).join(' ') : ''
/* ⚠️ 勾选在子件里叫 `sel`（`defineModel('sel')`），父屏那份叫 `wizSel`；
   摘要在子件模板里 ⇒ 判子件那个名字。 */
assert(!!sumNode && sumTxt.includes('sel.length') && sumTxt.includes('pickedNames'),
  '🔴 确认摘要要写清"已选几条 + 是哪几条"（⛔ 只给一个数字）')
const rangeNote = (tplSrc.match(/<div v-if="wizRange" class="ext-sk-note">[\s\S]*?<\/div>/) || [''])[0]
assert(rangeNote.includes('只作用于现在这一次') && rangeNote.includes('不写死日期'),
  '🔴🔴 第 4 步必须再说一遍「日期只作用于现在这一次；保存成计划时不写死日期」——'
  + '⛔ 让人以为日期进了计划，下周看到"本周"的标题就会以为平台算错了')

/* ── 13. 🆕 7c 余项：触发词「看板」/ 复制为新计划 / 收件人 chip / 试跑回执当场给产物
   这四件都有一个共同形状：**界面加了、删掉也不报错**。触发词漏一档 = 屏幕上是英文；
   复制改成"点一下就多一条" = 立刻按原周期发信；收件人两份真值 = chip 上看得见的
   和真正发出去的不是同一串；回执只给运行记录 id = 人还得自己去文件屏翻
   （而文件屏按**创建者**列，翻到的很可能是自己上周传的东西）。 */

/* ① `trigger=board`（看板转正式报告，BR-3）必须读得懂。 */
assert(/return \{ schedule: '定时', manual: '手点', chat: '对话', board: '看板' \}\[t\]/.test(script),
  '🔴🔴 触发词必须认得 `board`（看板转的正式报告）—— 漏了这一档，运行记录里原样吐英文 `board`，'
  + '看起来像后端塞了个脏值')
assert(/function triggerText\(t\)[\s\S]{0,400}?\|\| \(t \|\| '未知'\)/.test(script),
  '🔴 未知触发值要有兜底文案（⛔ 直接 `return map[t]`：哪天后端加一档就吐出 `undefined`）')

/* ② 「复制为新计划」= **只把表单填好**（⛔ 不落库）。 */
const copyBtn = nodes.filter((n) => n.tag === 'button' && exp(n, 'on', 'click') === 'copyPlan(p)')
assert(copyBtn.length === 1,
  '🔴 计划行要有「复制」按钮（挂在 `copyPlan(p)` 上）—— 同一模板换个周期再来一条，只能靠重填')
const copyBody = (script.match(/function copyPlan\(p\) \{([\s\S]*?)\n\}/) || [])[1] || ''
assert(/editPlan\(p\)/.test(copyBody),
  '🔴🔴 复制必须走**同一份**回填 `editPlan(p)` —— ⛔ 另抄一份：两份迟早差一个键，'
  + '而"复制出来的计划少了点什么"在界面上看不出来')
assert(/editing\.value = ''/.test(copyBody),
  '🔴🔴 复制出来的是**新计划** ⇒ `editing` 必须清空（不清 = 点「保存计划」把原计划原地改掉）')
assert(copyBody.length > 0 && !/\b(api|save|api_|createPlan)\(/.test(copyBody),
  '🔴🔴 复制⛔ 落库 —— 一点就多出一条**已启用**的计划，它立刻按原周期发信')

/* ③ 收件人：一盒 chip + 一个草稿输入框；真值永远只有 `form.recipients` 一串。 */
const chipBox = nodes.filter((n) => attr(n, 'id') === 'rpt-rcpt')[0]
assert(!!chipBox && hasCls(chipBox, 'rpt-chips'),
  '🔴 收件人是一盒 chip（`#rpt-rcpt.rpt-chips`）—— 一行逗号串里少了一个名字看不出来')
const chipIn = (function () {
  const acc = []
  if (chipBox) walk(chipBox, (n) => { if (n.tag === 'input') acc.push(n) })
  return acc
})()
assert(chipIn.length === 1 && exp(chipIn[0], 'model') === 'rcptDraft',
  '🔴 输入框绑的是**草稿** `rcptDraft`（⛔ 直接绑真值：每敲一个字都重建整串、光标会跳）')
assert(/const have = recipientsParsed\(\)/.test(script)
  && /if \(!merged\.includes\(w\)\) merged\.push\(w\)/.test(script),
  '🔴🔴 收件人必须去重 —— 同一个人加两次就是发两遍，回执里还看不出重复')
assert(/form\.value\.recipients = merged\.join\(', '\)/.test(script)
  && /function recipientsParsed\(\) \{\n  return parseRecipients\(form\.value\.recipients\)/.test(script),
  '🔴🔴 真值只有 `form.value.recipients` 一份 —— chip 与草稿都是它的投影，⛔ 另开数组当真值')
assert(/function onRecipientKey\(e\) \{[\s\S]{0,200}?e\.key === 'Enter'/.test(script),
  '🔴 回车要能当场收一颗（⛔ 只能靠失焦 —— 打完直接点保存，刚打的那个人就丢了）')

/* ④ 试跑回执**当场**给到产物。 */
const dlLink = nodes.filter((n) => n.tag === 'a'
  && exp(n, 'bind', 'href') === 'app.reportRunFileUrl(genOut.run_id)')
assert(dlLink.length === 1 && attr(dlLink[0], 'download') !== undefined,
  '🔴 试跑回执要能**当场下载这一份**（带 `download`；⛔ 只给运行记录 id，人得自己去文件屏翻）')
assert(nodes.some((n) => n.tag === 'button' && exp(n, 'on', 'click') === "app.activeTab = 'files'"),
  '🔴 回执要有一个直接去「文件」屏的入口 —— 版面（图/表真实排版）只有那儿看得见')

/* ── 10c. 🆕 批 5：导出配置弹窗（规格 §8 E1~E8）────────────────────────── */
const inputIn = (n) => {
  let r = null
  walk(n, (x) => { if (!r && x.tag === 'input') r = x })
  return r
}
const expMask = byCls('rpt-exp-mask')
/* 🧩 2026-11-07 拆壳：弹窗本体搬进 `ReportExportDialog.vue`，`v-if` 留在父屏
   （挂在组件上）⇒ 判据改成**两处各判一半**：父屏仍然是 `expOpen` 开的，
   遮罩本身仍然不许挂 `@click`。⛔ 别因为"读不到 `v-if`"就删掉前一半。 */
assert(expMask.length === 1 && !dir(expMask[0], 'on', 'click')
  && /<ReportExportDialog v-if="expOpen"/.test(tplSrc),
  '🔴 导出配置弹窗：由 `expOpen` 开（`<ReportExportDialog v-if="expOpen">`），'
  + '且遮罩上⛔ 挂 @click（规格红线 1：点遮罩不关）')
assert(/<Teleport to="body">\s*<div class="rpt-exp-mask"/.test(srcOf('src/components/ReportExportDialog.vue')),
  '🔴 弹窗必须 Teleport 到 body —— `.rpt-view` 是滚动容器，absolute/fixed 浮层会被它裁掉')

const runB = fnBody('runNow')
assert(/layout: expTouched\.value \? expLayout\.value : ''/.test(runB)
  && /format: expTouched\.value \? expFmt\.value : String\(form\.value\.format \|\| ''\)/.test(runB)
  && /const expTouched = ref\(false\)/.test(script),
  '🔴🔴 没碰过导出配置 ⇒ **版式**必须是空串（跟随模板），**格式**跟随计划表单'
  + '（计划级选择不是"这一次的临时配置"）。漏了 `expTouched`，'
  + '一次「先试一次」会把 official 模板静默降级成 plain，而界面上什么都没变')
assert(/include_data_range: expRange\.value/.test(runB)
  && /warnings_in_doc: expWarnDoc\.value === '1'/.test(runB)
  && /sign_off_unit: /.test(runB),
  '🔴 数据区间 / 告警策略 / 出具单位三个键必须真的发出去（⛔ 只画控件不发送）')
assert(/include_data_range: expRange\.value/.test(fnBody('previewNow')),
  '🔴🔴 预览也要看**同一个**数据区间开关 —— 预览上写着、发出去的 docx 里没有，'
  + '是最伤信任的一种"两份不一样"')
const expConfirmB = fnBody('expConfirm')
assert(/await runNow\(\)/.test(expConfirmB) && !/reportGenerate|reportPreview/.test(expConfirmB),
  '🔴🔴 确认导出必须走 `runNow()` 那一份载荷 —— ⛔ 在这里另发一个请求：'
  + '两份载荷迟早漂（向导那批就是这么漂过一次）')

/* 三处**如实置灰**：灰着就必须在旁边写出原因（⛔ 假装可点、⛔ 点了悄悄不生效）。 */
const expOpts = byCls('rpt-exp-opt')
const optOf = (kw) => expOpts.find((n) => labelOf(n).includes(kw))
const toc = optOf('自动目录')
assert(toc && inputIn(toc) && attr(inputIn(toc), 'disabled') !== undefined
  && /TOC/.test(labelOf(toc)),
  '🔴 自动目录必须灰着并写明原因（全仓没有 TOC 域）')
const auditSumOpt = optOf('文末审计摘要')
assert(auditSumOpt && inputIn(auditSumOpt)
  && attr(inputIn(auditSumOpt), 'disabled') !== undefined,
  '🔴 文末审计摘要必须灰着（文档侧没有这块渲染）')
const savePlanInExp = optOf('保存为计划')
assert(savePlanInExp && inputIn(savePlanInExp)
  && attr(inputIn(savePlanInExp), 'disabled') !== undefined
  && /第二份/.test(labelOf(savePlanInExp)),
  '🔴「保存为计划」必须灰着并说清原因：写计划的载荷全仓只有一份，再存一次就是第二份')

assert(/\.rpt-exp\{[^}]*var\(--c-surface\)/.test(css)
  && !/\.rpt-exp\{[^}]*#[0-9a-fA-F]{3,6}/.test(css),
  '🔴 导出配置弹窗底色只走 token（写死 hex 在深色主题下与页面不同档）')

/* ── 10d. 🆕 批 6：审计详情（规格 §9 A1~A7）────────────────────────────── */
assert(/<span v-if="audHead\.plan_id" class="rpt-chip">计划 #/.test(tplSrc),
  '🔴 A1：标题要带 plan_id —— 定期报告出问题时第一个问题就是"哪条计划跑出来的"')
const audStatsSeg = tplSrc.slice(tplSrc.indexOf('统计汇总'),
                                 tplSrc.indexOf('合规清单'))
assert(audStatsSeg && /audStats\.okSlots/.test(audStatsSeg)
  && /audit\.data\.sections_error/.test(audStatsSeg) && /不显示成 0/.test(audStatsSeg),
  '🔴🔴 A2：证据没读出来时那四个数**没有分母** ⇒ 必须先判 `sections_error`，'
  + '⛔ 渲染成 0（那是在说"每个槽位都失败了"）')
assert(/audCompliance/.test(script) && /!st\.calls/.test(script)
  && /mode === 'two_pass'/.test(script) && /核对没有执行/.test(script),
  '🔴🔴 A2 合规清单的「叙述数值核对」必须三态：没写叙述 / 单遍式 / 两遍式已核对 —— '
  + '⛔ 把"没做"画成通过')
assert(/:href="app\.reportRunFileUrl\(audHead\.id\)" download/.test(tplSrc)
  && /audit\.data\.has_file/.test(tplSrc),
  '🔴 A2：产物要能**当场下载**这一次的 docx（走 run_id；没有文件时如实说没有）')
assert(/<div v-if="audit\.data\.sections_error" class="rpt-gaps">[\s\S]{0,200}逐槽位证据没读出来/.test(tplSrc)
  && /均摊/.test(tplSrc),
  '🔴 A3：逐槽位耗时**没有存**这项 ⇒ 如实写"不列"，⛔ 按整次耗时均摊（均摊出来每个槽位都是假的）')
assert(/@click="copySpecJson"/.test(tplSrc)
  && /audCopied\.value = await writeClipboard\(specText\.value\)/.test(script),
  '🔴 A6：spec 快照要能复制，且走**同一份** `writeClipboard`（⛔ 只写 clipboard 分支：'
  + 'http 自建环境里会静默失败）')
assert((script.match(/async function writeClipboard/g) || []).length === 1
  && /pvCopied\.value = await writeClipboard\(sql\)/.test(script),
  '🔴 剪贴板只有**一份**实现 —— 两处各抄一份时漂的那个会在非安全上下文静默失败')

/* A7：整个审计弹窗**只读** —— 不出现任何可编辑控件（输入框/下拉/可编辑区）。 */
const audBox = byCls('rpt-aud')[0]
const editable = []
if (audBox) {
  walk(audBox, (n) => {
    if (['input', 'textarea', 'select'].includes(n.tag)) editable.push(n.tag)
    const ce = attr(n, 'contenteditable')
    if (ce !== undefined && ce !== 'false') editable.push('contenteditable')
  })
}
assert(audBox && editable.length === 0,
  `🔴🔴 A7：审计详情**全部只读** —— 出现可编辑控件（${editable.join('、') || '无'}）`
  + '就等于"在这里改了口径/结构"，而报告已经发出去了')

/* ── 10e. 🆕 BR-6：上期对比（预览面板那一行）──────────────────────────── */
assert(/v-if="b\.compare"/.test(tplSrc) && /b\.compare\.column/.test(tplSrc)
  && /b\.compare\.prev_period/.test(tplSrc) && /cmpNum\(b\.compare\.prev\)/.test(tplSrc),
  '🔴 BR-6：上期对比那一行必须**同时**说清「比的是哪一列」「上一期是哪期」'
  + ' —— 只说"上期 1000→1500"没人知道指哪列，同一槽位好几列时就是编的')
assert(/compare: s\.compare \|\| null/.test(script),
  '🔴🔴 BR-6：`previewBlocks` 必须把 `compare` **透传** —— 后端算好了、不往屏上传，'
  + '界面上就是"永远没有上期对比"，而请求 200')
assert(/b\.compare\.delta === null/.test(tplSrc) && /不计算变化率/.test(tplSrc),
  '🔴 BR-6：上期为 0 是**第三态** —— ⛔ 直接 `toFixed()`（会渲染成 `NaN%` 或 `+Infinity%`）')
assert(/\n\.rpt-prev-cmp \{[\s\S]*?\n\}/.test(css)
  && /\.rpt-prev-cmp \{[\s\S]*?var\(--c-bg\)/.test(css),
  '🔴 BR-6：`.rpt-prev-cmp` 的底必须是 `--c-bg`（⛔ `--c-surface`：与卡同底 ⇒ '
  + '这一行在深色下静默消失，而屏上看着"本来就没有上期对比")')

/* ── 10f. 🆕 批 A：槽位药丸的版本/责任人 + 口径行 + 计划统计卡 + 校验摘要 ──────
   这一批全是"零协议"的呈现层：数都来自**已经加载的**列表，⛔ 不新增请求。
   ⇒ 每条判据守的都是"删掉/编数也不报错"的那一类。 */
assert(/v-if="metricMeta\(n\)"/.test(tplSrc) && /function metricMeta\(value\)/.test(script)
  && /const m = metricLookup\(value\)/.test(script) && /if \(!m\) return ''/.test(script),
  '🔴 批 A：药丸的「版本 · 责任人」必须读**已加载的**指标列表（`metricLookup`），'
  + '且查不到就返回空串 —— ⛔ 每个槽位再发一次请求，也⛔ 写「—」冒充"没有版本"')
assert(/v-if="_bindingDefs\(r\.key\)\.length"/.test(tplSrc) && /function _bindingDefs\(key\)/.test(script),
  '🔴 批 A：口径一行只在**查到 ≥1 条**时才渲染 —— ⛔ 写「口径：—」'
  + '（那是在说"口径是空的"，而实际是字典里没有这个指标）')
/* 🧩 2026-11-07 拆壳：计划表搬进 `ReportPlansTable.vue` ⇒ 卡片里读的是 `stats.failed`，
   它是父屏 `planStats` 这个**唯一派生**的投影。⇒ 判据分成两半（元件读投影 + 父屏传派生），
   ⛔ 别只留前半 —�� 那样父屏改成自己另算一份照样绿，而"两处各算一遍"正是这条守的事。 */
assert(byCls('rpt-stats').length === 1 && /\{\{ stats\.failed \}\}/.test(tplSrc)
  && /:stats="planStats"/.test(tplSrc),
  '🔴 批 A：计划页四张统计卡要渲出来，且「上次失败」读 `planStats.failed`（经 `:stats` 传进去）')
/* 统计卡那一段（`.rpt-stats` 到计划表头之间）⛔ 出现这两个词：它们没有落库字段。 */
const statsBlock = (tplSrc.match(/<div class="rpt-stats">[\s\S]*?<table class="rpt-table rpt-plans">/) || [''])[0]
assert(!!statsBlock && !/耗时|通过率/.test(statsBlock),
  '🔴 批 A：统计卡⛔ 画「耗时 / 通过率」—— `GET /plans` 没有这两个字段，画上去只能是编的')
assert(/failed: list\.filter\(p => p\.last_status === 'failed'\)\.length/.test(script),
  '🔴🔴 批 A：「上次失败」只数 `failed` —— ⛔ 把 `partial`（有槽位缺数据）并进来：'
  + '那会让"失败"虚高，也让人以为整份没出来')
/* ⚠️ 取规则体必须用 `[^}]*`（单条规则内没有嵌套花括号）：
   上一版用 `[\s\S]*?\n\}` 会在"规则以 `}` 结尾同一行"时**吞掉后面几十条规则**，
   于是别处的任何一个 hex 都会让这条误红。 */
assert(/\.rpt-stat\{[^}]*var\(--c-surface\)/.test(css)
  && !/#[0-9a-f]{3,8}/i.test((css.match(/\.rpt-stat\{[^}]*\}/) || [''])[0]),
  '🔴 批 A：统计卡上色只走 token —— 写死 hex 在深色模式会与卡面同档，卡**静默消失**')
assert(/class="rpt-precheck"/.test(tplSrc) && /:class="precheck\.tone"/.test(tplSrc)
  && /const precheck = computed\(/.test(script),
  '🔴 批 A：操作栏上方的校验摘要要绑 `precheck`，三档颜色由 `precheck.tone` 决定（⛔ 恒亮或恒灭）')
/* 🆕 2026-11-06（原型 `.warntext` / `.warntext.ok`）：三档 = 三种**颜色语义** ——
   红（结构 / 周期，会打回保存）/ 黄（必选槽空着，合法但会标缺数据）/ 绿（现在就能存）。
   🔴 槽位留空是**合法结果**，⛔ 不能并进红档 —— 那会把"选择"说成"故障"。 */
assert(/if \(structErr\.value\) return \{ text, warn: [^,]+, tone: 'bad' \}/.test(script)
  && /canPlan\.value && !String\(form\.value\.cron/.test(script)
  && /requiredGaps\.value\.length[\s\S]{0,160}tone: 'warn'/.test(script)
  && /tone: 'ok'/.test(script)
  && /保存后按周期自动运行/.test(script),
  '🔴 批 A / 🆕 2026-11-06：摘要的灯只给「结构不合法」与「没填周期」红灯；'
  + '必选槽空着走**黄档**（合法但要人先知道后果），绿档带一句「保存后发生了什么」')
/* 🆕 2026-11-06：黄/绿两档只走 token —— 写死 hex 在深色模式会与卡面同档，"看不见字"不报错。 */
assert(/\.rpt-precheck\.warn\{[^}]*var\(--c-warning-light\)/.test(css)
  && /\.rpt-precheck\.ok\{[^}]*var\(--c-success-light\)/.test(css)
  && !/#[0-9a-f]{3,8}/i.test((css.match(/\.rpt-precheck\.(warn|ok)\{[^}]*\}/g) || []).join('')),
  '🆕 2026-11-06：底栏黄/绿两档只走 token（黄 = warning-light、绿 = success-light）——'
  + '写死 hex 在深色模式会与卡面同档，卡**静默消失**')
/* 🆕 2026-11-06（原型保存回执「已保存，计划将于 X 首次运行」）：回执要带"下一次什么时候跑"。
   🔴 只认服务端 `next_fire_at`；⛔ 前端自己推 cron（推错一次就是"写着周一 9:00、实际跑的是别的点"）。 */
assert(/if \(res && res\.next_fire_at\) note\.value \+= '，下次运行 ' \+ res\.next_fire_at/.test(script),
  '🆕 2026-11-06：保存后的提示要带「下次运行 …」—— 只说"已保存"回答不了"它到底什么时候跑"；'
  + '时间只认服务端 `next_fire_at`，⛔ 前端推 cron')

/* ── 10f2. 🆕 2026-10-31（用户第三次提编辑区）：满宽 / 输入框配色 / 必选标注 ──── */

/* 🔴 清单铺满卡片：720px 是 1512 宽下的"恰好不显形"，一到 1920 就露出右边一大片死白
   —— 用户原话「选择指标这一侧只占区域的一部分，没有到屏幕右边缘」。 */
assert(/\.rpt-binds\{[^}]*max-width:none\}/.test(css)
  && /\.rpt-scard\{[^}]*max-width:none[;}]/.test(css)
  && /\.rpt-struct\{[^}]*max-width:none\}/.test(css)
  && /\.rpt-tones\{[^}]*max-width:none\}/.test(css)
  && /\.rpt-form\{[^}]*max-width:none\}/.test(css),
  '🆕 编辑区四类卡片（绑定 / 运行设置 / 结构 / 口味）的清单必须**铺满卡片**'
  + '（`max-width:none`）—— 固定的 720px 只在大屏上显出死白，而 1512 下全绿')

/* 🔴 输入框白、里面的已绑指标回到"原来输入框"的淡色（用户原话）。
   ⚠️ **顺序也是判据**：药丸那条与通用 `.rpt-chip` 特异性相同 ⇒ 必须写在它之后，
   写到前面会被通用规则改回白色（白丸压白框，药丸只剩一圈描边）。 */
const iChipBase = css.indexOf('.rpt-chip{font-size:11px;line-height:1.6;color:var(--c-text-secondary);')
const iChipScoped = css.indexOf('.rpt-bind-box .rpt-chip{background:var(--c-surface-alt)')
assert(/\.rpt-bind-box\{[^}]*background:var\(--c-surface\)/.test(css)
  && iChipBase > 0 && iChipScoped > iChipBase
  && /\.rpt-bind-box \.rpt-chip\.bad\{background:var\(--c-danger-light\)/.test(css),
  '🆕 绑定输入框用白底、里面的药丸用 `--c-surface-alt`，且药丸那条要写在通用 `.rpt-chip`'
  + ' **之后**兼带上 `.bad` 的 danger 覆盖 —— 顺序写反 / 漏 `.bad`，屏上都只是"看着还行"，'
  + '实际是白丸压白框、或者坏名字的红色语义静默消失')

/* 🔴 「必选 / 可选」只认服务端的 `required`；`typeof === 'boolean'` 是**缺键不渲染**的判据。 */
assert(/v-if="typeof r\.required === 'boolean'"/.test(tplSrc)
  && /required: requiredSlotMap\.value\[key\]/.test(script)
  && /if \(typeof reqs\[i\] === 'boolean'\)/.test(script),
  '🆕 槽位要标「必选 / 可选」，且缺 `required` 的服务端**不渲染**那颗签 —— '
  + '写成 `v-if="r.required"` 会让「可选」静默消失；把"不知道"默认成「可选」等于撒谎')

/* ── 10g. 🆕 批 B：右辅栏（只读）+ 底部操作条 ─────────────────────────── */
const asideBoxes = byCls('rpt-aside')
assert(asideBoxes.length === 1,
  '🔴 批 B：右栏要有一块 `.rpt-aside`（2026-10-31 起里面是多张只读卡）')
const asideNodes = []
if (asideBoxes.length) walk(asideBoxes[0], (n) => asideNodes.push(n))
const asideEditable = asideBoxes.length
  ? asideNodes.filter((n) => ['input', 'select', 'textarea'].includes(n.tag)) : []
assert(asideBoxes.length === 1 && asideEditable.length === 0,
  `🔴🔴 批 B：辅栏**只读** —— 出现可编辑控件（${asideEditable.map((n) => n.tag).join('、') || '无'}）`
  + '就等于同一个值有两处能改，两处迟早漂（结构仍去 ③ 改、口味仍去 ④ 改）')
assert(/function jumpTo\(key\)[\s\S]{0,400}openGroups\.value = \{ \.\.\.openGroups\.value, \[g\]: true \}/.test(script)
  && /data-g="struct"/.test(tplSrc) && /data-g="binds"/.test(tplSrc) && /data-g="sched"/.test(tplSrc),
  '🔴 批 B / 第六轮：辅栏的「还差什么」要真的把中栏那一组**展开并滚过去** ——'
  + '只写一句说明，人还是找不到去哪儿改（折叠着滚过去 = 滚到一个标题行）')

/* ── 10k. 🆕 2026-10-30（第六轮）：右栏「还差什么」→ 中栏定位 ────────────
   PRD §6.8A：未通过项整行可点击，点击滚动定位到中栏对应区块并高亮 1.5s。 */
/* 🔴 拆壳后这一条跨两个文件：可点性写在右栏子件（`jumpIf`），闸门仍由父屏算
   （`allBound` / `cronSet` 是 props）—— 判据必须同时钉住**子件里的判定**与
   **父屏没有另抄一份**（`onSumRow` 只剩跳转，不再自带 `if (ok) return` 的第二份闸门）。 */
assert(/@click="jumpIf\('binds', allBound\)"/.test(tplSrc)
  && /@keydown\.enter\.prevent="jumpIf\('binds', allBound\)"/.test(tplSrc)
  && /:role="allBound \? null : 'button'"/.test(tplSrc)
  && /:tabindex="allBound \? null : 0"/.test(tplSrc)
  && /@click="jumpIf\('sched', !canPlan \|\| cronSet\)"/.test(tplSrc)
  && /function jumpIf\(key, ok\) \{\s*\n\s*if \(ok\) return/.test(script),
  '🆕 第六轮：右栏未通过的行**整行可点**、通过的行**不可点** ——'
  + '一行可点、点了没反应，比不可点更像按钮坏了')

assert(/el\.scrollIntoView\(\{ block: 'start', behavior: 'smooth' \}\)/.test(script)
  && /flashTimer = setTimeout\(\(\) => \{ flashKey\.value = '' \}, 1600\)/.test(script)
  && /clearTimeout\(flashTimer\)/.test(script)
  && /\.rpt-group\.flash\{box-shadow:/.test(css)
  && /\.rpt-sumrow\.jump\{[^}]*cursor:pointer/.test(css),
  '🆕 第六轮：跳过去必须**亮一下再灭**（`flash` 1.6s）且可点的行要有悬停底 ——'
  + '滚过去但整屏长得一样时，人不知道刚才那一下是给谁亮的；只换 cursor 就等于没给可点的信号')

/* ── 10l. 🆕 2026-10-30（第六轮）：草稿的作用域与旧键迁移 ────────────────
   草稿功能本身早就有（TTL / 形状校验 / 恢复提示），漏的是**它归谁**。 */
assert(/const DRAFT_SCOPE = \(app\.tenantId \|\| '\?'\) \+ '\.' \+ \(app\.username \|\| '\?'\)/.test(script)
  && /const DRAFT_KEY = 'octoever\.report-draft\.v2\.' \+ DRAFT_SCOPE/.test(script)
  && !/const DRAFT_KEY = 'octoever\.report-draft\.v1'/.test(script),
  '🆕 第六轮：草稿键必须带**空间 + 用户** —— 单键时换个空间登录就会看到上一个空间的填写，'
  + '把 A 空间的指标名绑进 B 空间的计划，而屏上一切正常、保存也不报错')

assert(/localStorage\.setItem\(DRAFT_KEY, old\)/.test(script)
  && /localStorage\.removeItem\(DRAFT_LEGACY_KEY\)/.test(script)
  && /localStorage\.removeItem\(DRAFT_KEY\)\s*\n\s*localStorage\.removeItem\(DRAFT_LEGACY_KEY\)/.test(script),
  '🆕 第六轮：v1 旧键**认一次就迁走**（`setItem(v2)` + `removeItem(v1)`，清草稿时两个键都删）——'
  + '直接弃用 = 用户升级后打开屏，昨天填的东西没了而屏上一句解释都没有')
/* 🔴 草稿 = **改过的东西**，不是"页面打开过"。没有基线时，`loadTemplates()` 把 `picked`
   从空填成模板 id 也会触发那条 deep watch ⇒ 每次开屏都落一份默认值草稿，下次进来
   横幅说「已恢复上次没保存的填写」，而人什么都没改。 */
const dSaveBody = fnBody('draftSave')
const dPickBody = fnBody('pickTemplate')
const dEditBody = fnBody('editPlan')
const dLoadAllBody = fnBody('loadAll')
assert(dSaveBody.length > 0 && /!picked\.value \|\| !draftReady/.test(dSaveBody)
  && /if \(draftSig\(\) === draftBase\) return/.test(dSaveBody),
  '🆕 第六轮：草稿只在与落地态不同时才写（首屏加载完之前一律不写）——'
  + '不比基线就是"每次开屏都落一份默认值草稿"')
assert(/function draftSig\(\)/.test(script) && /function draftMarkClean\(\)/.test(script)
  && dLoadAllBody.includes('draftMarkClean()'),
  '🆕 第六轮：基线的建立点是**首屏 `loadAll()` 回来之后** —— 定时器若先跑，落下去的是半成品')
assert(dPickBody.includes('draftClear()') && dPickBody.includes('draftMarkClean()')
  && dEditBody.includes('draftClear()') && dEditBody.includes('draftMarkClean()'),
  '🆕 第六轮：换模板 / 打开另一条计划要作废旧草稿并把新落点记成基线（张冠李戴且不报错）')

/* 🔴🔴 2026-10-31 第十七轮（用户：「为啥撰写方式，刷新页面之后为空呢」）：
   `form` 有**三处重建** —— 恢复草稿 / 换模板 / 打开已存计划。三处必须**同一套键**：
   草稿那处是按白名单逐项重建的，漏一个键的表现是"刷新后那个控件是空的"
   （下拉没有匹配项 / 单选一个都没选中 / 勾选悄悄变未勾），而保存与生成全都不报错。
   同批修掉：草稿重建漏了 `tone` / `notify_on_failure` / `two_pass` 三个键。 */
const formKeySets = (() => {
  const out = []
  let i = script.indexOf('form.value = {\n')
  while (i >= 0) {
    const end = script.indexOf('\n  }', i)
    const body = end > i ? script.slice(i, end) : ''
    const keys = [...body.matchAll(/^\s{4}([a-z_]+):/gm)].map((m) => m[1])
    if (keys.length) out.push(keys)
    i = script.indexOf('form.value = {\n', i + 1)
  }
  return out
})()
assert(formKeySets.length === 3
  && formKeySets.every((ks) => ks.length === formKeySets[0].length
    && formKeySets[0].every((k) => ks.includes(k))),
  '🆕 三处 `form` 重建（恢复草稿 / 换模板 / 打开已存计划）的键集合必须**一致** —— '
  + '草稿是白名单重建，漏一个键 = 刷新后那个控件"空的"（用户报的「撰写方式刷新后为空」'
  + '就是漏了 `two_pass`，同处还漏着 `tone` / `notify_on_failure`），而保存与生成都不报错'
  + `（实测每处键数：${formKeySets.map((k) => k.length).join(' / ')}）`)

/* ── 10m. 🆕 2026-10-31（第十轮，用户按原型 `config.jsx` 点单）：② 组 = 名称行 + 平铺卡
   （2026-11-04 批 3d 起是四张：周期 / 统计区间 / 收件人 / 呈现与提醒）──
   上一版是「四行汇总卡、点开才看到控件」。整组只有 6 个字段、每项一眼能看完，
   折起来等于**点两下才看到同一个数**；原型里「周期与收件人」本来就是一段连续的内容。 */
const scap = byCls('rpt-scard')
const pchips = byCls('rpt-pchip')
const tpick = byCls('rpt-timepick')
assert(byCls('rpt-srow').length === 0 && scap.length === 4
  && parentsOf(scap[0]).some((n) => attr(n, 'data-g') === 'sched'),
  '🆕 第十轮：② 组是**四张平铺卡**（周期 / 统计区间 / 收件人 / 呈现与提醒），且都在 `[data-g="sched"]` 里 —— '
  + '放到组外时折叠组一收起它们就露在外面；旧的 `rpt-srow` 折叠行必须清干净（两套并存时点哪套都'
  + '少一半，而屏上两套都"看着正常"）')
const periodKeys = [...((script.match(/const SCHED_PERIODS = \[([\s\S]*?)\]/) || ['', ''])[1]
  .matchAll(/key: '([a-z]+)'/g))].map((m) => m[1])
assert(pchips.length === 1 && pchips[0].tag === 'button' && Boolean(dir(pchips[0], 'for'))
  && /^pickPeriod\(p\.key\)$/.test(String(exp(pchips[0], 'on', 'click')))
  && String(exp(pchips[0], 'bind', 'class')).includes('on: schedPeriod === p.key')
  && periodKeys.join() === 'daily,weekly,monthly,custom',
  '🆕 第十轮：周期是**四颗芯片**（每日 / 每周一 / 每月 1 号 / 自定义，`v-for` 一份模板），'
  + '每颗是 `<button>` 且选中态由 `schedPeriod` 从 `form.cron` **反解**驱动 —— 芯片另存一份'
  + `状态时，屏上选的与发出去的不是同一件事，而这种错不报任何错（实测 ${periodKeys.join('/')}）`)
assert(tpick.length === 1
  && /pickTime\(\$event\.target\.value\)/.test(String(exp(tpick[0], 'on', 'change')))
  && String(exp(tpick[0], 'bind', 'disabled')) === "schedPeriod === 'custom'",
  '🆕 第十轮：时刻下拉在**自定义周期时必须禁用** —— cron 是手写的，下拉改不动它；'
  + '留着可点会让人以为改了它生效（屏上选了 09:00、实际跑的是 cron 里那个点）')
assert(['rpt-name', 'rpt-cron', 'rpt-rcpt', 'rpt-notify'].every(
  (id) => nodes.some((n) => attr(n, 'id') === id)),
  '🆕 第七轮：四个控件的 id 原样保留 —— 校验、右栏定位与别的断言认的都是它们，换 id = 静默断线')
assert(/const JUMP_ROW = \{ cron: 'cron', rcpt: 'rcpt' \}/.test(script)
  && /jumpRow\.value = JUMP_ROW\[key\]/.test(script)
  && scap.filter((n) => /jumpRow === '(cron|rcpt)'/.test(String(exp(n, 'bind', 'class')))).length === 2,
  '🆕 第十轮：从右栏点「运行周期 / 收件人」要**点亮那一张卡** —— 只滚到组的话面前是'
  + '四张卡，人还得自己找哪张是周期（等于没做定位）')

/* ── 10m-2. 🆕 第十轮：周期/时刻只有一份真值（`form.cron`）────────────────── */
assert(/function parseSchedCron\(text\)/.test(script)
  && /const schedPeriod = computed\(\(\) => schedParsed\.value\.period\)/.test(script)
  && /form\.value\.cron = schedCron\(/.test(script)
  && !/const schedPeriod = ref\(/.test(script) && !/const schedTime = ref\(/.test(script),
  '🆕 第十轮：芯片与时刻**只改写 `form.cron`**，`schedPeriod` / `schedTime` 都从那个 5 段串反解 —— '
  + '另存一份 period/time 当真值时，"屏上选的是每周一、发出去的是别的 cron"会成为一种合法状态，'
  + '而保存与生成都不报错')
assert(/if \(schedParsed\.value\.time\) set\.add\(schedParsed\.value\.time\)/.test(script),
  '🆕 第十轮：时刻下拉的选项 = 预置三档 ∪ **当前 cron 里的那个时刻** —— 否则编辑一份 19:30 的'
  + '计划时下拉里找不到当前值（Firefox 显示空白），人一碰就静默改成了别的点')
assert(/const schedNextText = computed\(\(\) => \{/.test(script)
  && /cron === String\(p\.cron \|\| ''\)\.trim\(\)/.test(script)
  && /保存后按「' \+ cron \+ '」由服务端计算/.test(script),
  '🆕 第十轮：「下次运行」只有**编辑态且 cron 一个字都没改**时才敢用服务端算好的值 —— '
  + '改了周期还照原样显示，屏上报的是一个不会发生的时间，而且不报错')
assert(/const asideNext = computed\(\(\) => \{[\s\S]{0,240}return schedNextText\.value/.test(script),
  '🆕 第十轮：右栏「下次运行」与中栏周期卡必须**同一份口径**（`schedNextText`）—— '
  + '两处各写一遍时，编辑态改了 cron 会出现"中栏说保存后重算、右栏还在报旧时间"')

/* ── 10n. 🆕 2026-10-30（第八轮）：组标题的序号点 + 完成度药丸 ────────────── */
const gnums = byCls('rpt-gicon')
const gsums = byCls('rpt-gsum')
/* 🧩 2026-11-07 拆壳第十三块：② 搬进 `ReportStructureGroup.vue` 之后，四组组头**不再都在
   同一个文件里** ⇒ 按文档顺序取下标（`gnums[1]`）会静默错位（从 struct 变成 prompt），
   而这条判据看起来还是绿的。改成**按组名配对**：每个 `rpt-gicon` 自带 `gi-*`，
   摘要药丸回到它所在的那颗组头里找图标。 */
const GI_STATE = { binds: 'bindsState', struct: 'structState', prompt: 'promptState', sched: 'schedState' }
const giOf = (n) => (String(attr(n, 'class') || '').match(/\bgi-([a-z]+)\b/) || [])[1] || ''
const gsumStateOf = (n) => {
  const head = parentsOf(n).find((p) => hasCls(p, 'rpt-ghead'))
  const icon = head ? gnums.find((g) => parentsOf(g).includes(head)) : null
  return icon ? String(exp(icon, 'bind', 'class') || '') : ''
}
assert(gnums.length === 4 && gsums.length === 4
  && gnums.map(giOf).sort().join() === Object.keys(GI_STATE).sort().join()
  && gnums.every((n) => GI_STATE[giOf(n)] === String(exp(n, 'bind', 'class') || ''))
  && gsums.every((n) => gsumStateOf(n) && gsumStateOf(n) === String(exp(n, 'bind', 'class') || '')),
  '🆕 第八轮：四组的序号点与摘要药丸必须由**同一个状态**驱动（bindsState / schedState / '
  + 'structState / promptState）—— 各算一遍时迟早一处绿一处灰，而屏上分不清哪个可信'
  + '（⚠️ 拆壳后按 `gi-*` 组名配对，⛔ 别再按文档顺序取下标）')
assert(/return total && boundCount\.value >= total \? 'done' : 'idle'/.test(script)
  && /String\(form\.value\.cron \|\| ''\)\.trim\(\) \? 'done' : 'warn'/.test(script)
  && /structErr\.value \? 'warn' : 'done'/.test(script)
  && /const promptState = computed\(\(\) => 'done'\)/.test(script),
  '🆕 第八轮：警示色只给**真会拦保存**的两件事（周期没填 / 结构待修）—— 指标没绑满、'
  + '没设收件人、没选口味都是合法选择，画成暖色等于把"选择"说成"故障"'
  + '（④ 的下线后恒为 done：口味永远有一个合法值）')
const gnumWarnRule = (css.match(/\.rpt-gicon\.warn\{[^}]*\}/) || [''])[0]
const gsumWarnRule = (css.match(/\.rpt-gsum\.warn\{[^}]*\}/) || [''])[0]
const gnumDoneBg = (css.match(/\.rpt-gicon\.done\{[^}]*background[^}]*\}/) || [''])[0]
assert(/var\(--c-warning\)/.test(gnumWarnRule) && /var\(--c-warning-text\)/.test(gsumWarnRule)
  && !/#[0-9a-fA-F]{3,6}/.test(gnumWarnRule + gsumWarnRule),
  '🆕 第八轮：状态色一律走 token（两套主题各有一对）—— 写死 hex 在深色下仍是浅色底上的绿，'
  + '而这一屏本来就是深色模式重灾区')
assert(/const asideNext = computed\(/.test(script) && /由服务端计算/.test(script)
  && !/周[一二三四五六日].*0[0-9]:[0-9]{2}/.test(script),
  '🔴🔴 批 B：新建计划时「下次运行」⛔ 在前端推 cron（服务端还没算过）——'
  + '推出来的日子只能是编的，而屏上看不出这句是猜的')
assert(/没绑上的槽位会标「缺数据」，不会当成 0。/.test(tplSrc)
  && !/rpt-policy/.test(tplSrc)
  && !/rpt-policy/.test(css),
  '🔴 批 B：留空槽位那句是**说明**不是错误（且已翻成人话「标『缺数据』，不会当成 0」）——'
  + '⛔ 塞进红块、⛔ 写成「槽位留空」这种工程口径；'
  + '它归「绑定指标槽位」组第一行（2026-10-31 起，右栏那句重复说明已删）。'
  + '🔴 2026-11-01：行尾那句「「写 0」不提供 —— …」与说明句重复 ⇒ 已删；'
  + '当天随后整组段选也删了（只有一档可选 ⇒ 不是控件）⇒ 源码与 CSS 里都不许再有'
  + '那块东西；⛔ 别把它加回来')
assert(/\.rpt-editor-cols\{display:grid;grid-template-columns:minmax\(0,2fr\) minmax\(0,1fr\);/.test(css),
  '🔴 批 B / 2026-10-31：编辑卡占 **2/3**、右栏占 **1/3**（`minmax(0,2fr) minmax(0,1fr)`）——'
  + '右栏写死 336px 时只占 1/4 出头，`模板结构` 那张卡的槽位芯片被折成两三行')
assert(/@media \(max-width:1280px\)\{[\s\S]*?\.rpt-editor-cols\{grid-template-columns:minmax\(0,1fr\)\}[\s\S]*?\.rpt-aside\{position:static\}/.test(css),
  '🔴 批 B：≤1280 辅栏要折到表单**下面**（⛔ `display:none`：这四块正是"进页面 3 秒能判断什么"）')
/* ⚠️ 必须**规则内**判：`[\s\S]*?` 会跨过 `}` 匹配到文件后面别的 `--c-bg`，
   于是"把底删掉"这条变异也全绿（本仓"装置先怀疑"那条）。 */
const barRule = (css.match(/\.rpt-actions-bar\{[^}]*\}/) || [''])[0]
assert(!/position:sticky/.test(barRule)
  && /background:var\(--c-(bg|surface)\)/.test(barRule)
  && /border-radius:var\(--radius\)/.test(barRule),
  '🔴 批 B/V1：底部操作条是**一张卡**（面底 + 圆角）且**不透明** ——'
  + '⛔ 不许再 `position:sticky`：它住在滚动区外面，sticky 等于把按钮条盖在内容上（间距归零）')
/* 🔴 2026-10-31（用户两次提出）：「哪怕卡片展开，也不能和底部按钮紧挨着，必须要有空白」。
   两次都错在同一个形状：想靠**内容自己的 margin/padding** 让开 —— 可 `sticky` 是**盖在**
   内容上的，滚到哪按钮正上方都是卡片正文（实测 scrollTop 0/120/240 命中 `rpt-gbody`/
   `rpt-ghead`/`rpt-in`）。⇒ 只能是**两个真区域**：滚动区 `.rpt-editor-scroll` 包住表单两栏，
   操作条是它的**兄弟**、留在外面，靠 `margin-top` 撑出一段与滚动位置无关的空白。 */
const scrollWrap = byCls('rpt-editor-scroll')
const barEls = byCls('rpt-actions-bar')
/* 🧩 拆壳后"操作条不是滚动区的孩子"在 AST 里**恒真**（两者已不在同一棵树）⇒ 改判**父屏的
   写法**：`<ReportActionsBar>` 必须写在 `<!-- /.rpt-editor-scroll -->` **之后**（＝滚动区的
   兄弟）。⚠️ 标记本身先要求**存在**：`indexOf` 为 -1 时"在它之后"恒真，删掉注释就能骗过。 */
const scrollCloseAt = src.indexOf('<!-- /.rpt-editor-scroll -->')
assert(scrollWrap.length === 1 && scrollWrap[0].tag === 'div'
  && barEls.length === 1
  && parentsOf(scrollWrap[0]).some((n) => hasCls(n, 'rpt-editor'))
  && scrollCloseAt > 0
  && src.indexOf('<ReportActionsBar') > scrollCloseAt
  && /\.rpt-editor-scroll\{[^}]*overflow-y:auto/.test(css)
  && /\.rpt-editor > \.rpt-actions-bar\{margin-top:calc\(var\(--space-5\) \+ var\(--space-3\)\);flex:none\}/.test(css),
  '🔴 展开后的编辑卡片与底部操作条要**分属两个区域**（恒定留白）——'
  + '把操作条塞回滚动区、或让滚动区不存在，卡片就会和按钮带贴在一起')

/* ── 10h. 🆕 批 B2：卡式指标候选面板（Teleport + 视口定位）────────────── */
const pickPanel = byCls('rpt-pick')
assert(pickPanel.length === 1 && pickPanel[0].tag === 'div' && exp(pickPanel[0], 'if') === 'pickKey'
  && tele.some((t) => parentsOf(pickPanel[0]).includes(t)),
  '🔴 B2：候选面板必须 `v-if="pickKey"` 且 Teleport 到 body —— 挂在表单里会被 `.rpt-view` 裁掉')
assert(/@mousedown\.prevent="choosePick\(m\)"/.test(tplSrc),
  '🔴🔴 B2：候选行必须 `@mousedown.prevent` —— 否则 input 先 blur（`commitDraft` 把草稿落成名字），'
  + '点选丢失，用户会以为"点了没反应"')
assert(/function onPickOutside\(ev\)/.test(script) && /closest\('\.rpt-pick'\)/.test(script),
  '🔴 B2：点面板外面要关，但必须**放行 `.rpt-pick` 自己** —— 候选在 body 下、不在输入框里，'
  + '漏了这一条就是"一点先关、选择丢失"')
assert(/watch\(pickKey, \(k\) => \{/.test(script)
  && /addEventListener\('scroll', placePicker, true\)/.test(script)
  && /addEventListener\('resize', placePicker\)/.test(script)
  && /removeEventListener\('scroll', placePicker, true\)/.test(script),
  '🔴🔴 B2：面板是 `fixed` ⇒ 滚动 / 缩放必须**重算位置**，否则滚一下它就"留在原地"，'
  + '而屏上不会报错（关掉时还要把监听摘掉，否则每次开关叠一个）')
assert(/const up = below < 200 && r\.top > below/.test(script)
  && /pickPos\.top = up \? Math\.max\(8, r\.top - maxH - 6\) : r\.bottom \+ 6/.test(script),
  '🔴 B2：下方空间不够要翻到输入框**上面** —— `fixed` 不会跟着滚，翻不动时底部的候选永远点不到')
assert(/\.rpt-pick\{position:fixed;/.test(css) && !/\.rpt-pick\{position:absolute;/.test(css),
  '🔴 B2：候选面板必须 `position:fixed` —— `absolute` 会被滚动容器裁掉（本仓踩过那一类）')
assert(/\.rpt-pick-row\.on\{background:var\(--c-accent-light\)\}/.test(css),
  '🔴 B2：键盘位置与鼠标位置必须共用同一档高亮（`--c-accent-light`）——'
  + '高亮看不见时，用上下键选等于盲选')

/* ── 10h2. 🆕 2026-10-31（用户：「点击搜索框既出现下拉选项，又多出现个案件数量；
   刷新之后还是在，相当于只有这个可选」）────────────────────────────── */
assert(/const pickIndex = ref\(-1\)/.test(script)
  && !/pickIndex\.value = 0/.test(script)
  && /if \(pickIndex\.value < 0\) pickIndex\.value = down \? 0 : n - 1/.test(script)
  && /const picked = pickIndex\.value/.test(script)
  && /if \(picked >= 0 && opts\[picked\]\) choosePick\(opts\[picked\]\)/.test(script)
  && !/opts\[pickIndex\.value\] \|\| opts\[0\]/.test(script),
  '🔴🔴 候选面板开的时候**一条都不许预高亮**（`pickIndex = -1`），回车也**只绑用户真选中的那条**'
  + '（`picked >= 0` 才落）—— 一开就高亮第一行 + 回车兜底 `|| opts[0]`，等于用户什么都没挑'
  + '就静默绑了一颗指标，看着像"只有这个可选"')
assert(/class="rpt-in rpt-bind-draft"[\s\S]{0,600}?@click="openPicker\(r\.key, \$event\.target\)"/.test(tplSrc),
  '🔴 草稿框要**单独**挂 `@click` 重开候选 —— Esc / 选完 / 点面板外关掉后焦点仍在框里，'
  + '`@focus` 不会重放，用户再点一下纹丝不动')

/* ── 10i. 🆕 批 V1（2026-10-30）：外观收口 —— 原型的设计语言落到真界面 ────
   用户原话：「现在的像是毛坯」。这一层**只动外观**，⛔ 不动任何数据 / 契约：
   页内 tab、折叠组、槽位行、统计卡、表格、操作条、右辅栏。
   判据只钉**设计决定**（哪种状态长什么样），⛔ 不逐行比对像素 —— 逐行比对会把
   每一次无害的重排都变成红，而它挡不住真正要防的"两档状态画成同一档"。 */
assert(/\.rpt-tab\.on\{color:var\(--rp-primary\);font-weight:700\}/.test(css)
  && /\.rpt-tab\.on::after\{background:var\(--rp-primary\)\}/.test(css)
  && !/\.rpt-tab\.on\{color:var\(--c-text\);background:var\(--c-surface-alt\)/.test(css),
  '🆕 V1：页内 tab 用**下划线**标当前页（原型主色）—— 色块那一版让三个 tab 看起来像三个并排的按钮，'
  + '而它们切换的是**同一屏里的视图**（不是三个动作）')

/* 🆕 2026-10-31（用户提出）：「模板库、计划后面显示对应个数，这个数字需要有阴影背景」。
   三件事一起判：① 两个 tab 都挂 `.rpt-tab-n`（⛔ 只在计划上有，模板库光秃秃）；
   ② 运行记录不挂（三位数会把 tab 挤歪）；③ 那颗数字是实心药丸，⛔ 退回裸灰字 ——
   裸灰字与标签同色系，读起来像标签的一部分而不是计数。 */
assert(/v-if="tb\.key !== 'runs' && tabCount\(tb\.key\) > 0"/.test(tplSrc)
  && /function tabCount\(k\)/.test(script)
  && /templates\.value\.length/.test(script) && /plans\.value\.length/.test(script),
  '🆕 「模板库」「计划」两个 tab 后面都挂**个数**，运行记录不挂，且 **0 不挂**（2026-10-31 用户定）—— '
  + '⛔ 只给计划挂；⛔ 在模板里就地算（两处两种写法）；⛔ 0 时留一颗空药丸')
/* 🆕 2026-10-31（用户提出）：「这三块间距再大点」。18px 的字配 16px 间距，三个标签挤成
   一条，点哪个都容易点偏 ⇒ 标签之间 **28px**。判据给下限（≥24px）而不是等号：
   这是"呼吸量"，28/30 都是对的，⛔ 退回 `--space-5`(16px) 那档就该红。 */
/* 🆕 2026-10-31（原型 `tabs`）：22px。上一版 28px 是给 18px 的字留的呼吸；
   字号回到 13px 后，28px 反而把三个标签拉得像三块独立区域。下限放到 20px。 */
const tabsGap = (css.match(/\.rpt-tabs\{[^}]*gap:(\d+)px/) || [])[1]
assert(tabsGap && Number(tabsGap) >= 20,
  '🆕 页内三 tab 之间 **≥20px**（现 22px，原型 `tabs`）—— ⛔ 退回 16px 以下：标签会挤成一条')

assert(/\.rpt-tab-n\{[^}]*display:inline-flex/.test(css)
  && /\.rpt-tab-n\{[^}]*border-radius:20px/.test(css)
  && /\.rpt-tab-n\{[^}]*background:var\(--c-surface-alt\)/.test(css)
  && /\.rpt-tab-n\{[^}]*font-size:11px/.test(css),
  '🆕 tab 后面的个数是**实心药丸**（`--c-surface-alt` 底 + 全圆角 + 11px/18px，原型 `count`）——'
  + '⛔ 裸灰字：与标签同色系，看着像标签的一部分')

assert(/\.rpt-group\{[^}]*box-shadow:var\(--c-shadow-card\)|\.rpt-group\{[^}]*box-shadow:var\(--shadow-card\)/.test(css)
  && /\.rpt-gicon\{[^}]*width:26px;height:26px/.test(css)
  && /\.rpt-gicon\{[^}]*background:color-mix\(in srgb,var\(--gi,var\(--c-accent\)\) 28%,transparent\)/.test(css)
  && !/rpt-gnum/.test(tplSrc),
  '🆕 V1：折叠组是一张**卡**（阴影 + 组头图标方块，方块底色按 `--gi` 身份色混 16%）—— '
  + '方块是这一屏的目录标记，⛔ 退回裸文字；'
  + '🔴 序号（①②③④）已被图标取代，⛔ 别把数字加回来（一份信息两套编号）')

/* 🆕 2026-10-31（用户：「编辑的卡片，你都可以看看啊」= 原型 `config.jsx` 的 `card sec`）：
   组头一枚细线图标（原型 `secicon`）+ 组内**第一行**一句说明（原型 `secdesc`）。
   🔴 两条各自会单独坏，坏法都不报错：图标掉了只是四张卡长得一样；说明掉了屏上照样正常 ——
   而说明原本是折在 `<details>说明</details>` 里的，只有一句还要点开，等于没有。 */
const gIcons = byCls('rpt-gicon')
const gDescs = byCls('rpt-gdesc')
const firstEl = (n) => (n.children || []).find((c) => c.type === 1)
const inCls = (n, c) => parentsOf(n).some((x) => hasCls(x, c))
assert(gIcons.length === 4
  && gIcons.every((n) => inCls(n, 'rpt-ghead'))
  && gIcons.every((n) => /^Icons\.\w+$/.test(String(exp(n, 'html') || '').trim()))
  && /\.rpt-gicon\{[^}]*color:var\(--c-text-secondary\)/.test(css),
  '🆕 四组卡各有一枚**组头图标**（18px 细线放在 26px 色块里，即原序号的位置）——'
  + '只有序号时四张卡长得一模一样，扫屏只能靠读字；'
  + '🔴 线条四组**共用中性色**（用户：「svg 线条不需要颜色的」）—— 区分靠方块的底')

/* 🆕 2026-10-31（用户：「编辑区四块的 svg 填充的颜色尽可能不一致，然后『绑定指标槽位』和
   『编辑模版』的 svg 换一下，现在不好看」）：
   ① 四组的图标必须**四种不同色**（`gi-*`，各走一档 token）—— 四块同为一种主色蓝时，
      折叠起来扫屏只能靠读标题。
   ② ① 与 ③ 换成**两枚新字形**（① `crosshair` / ③ `list`）—— 用户先说要换、随即订正
      「不是让你对调，是让你替换成不一样的」⇒ ⛔ 别改成把 `nodes` / `database` 互相对调：
      `nodes` 在侧栏是「外部工具」、`database` 是库表，换过来两个意思都会串。
   ⚠️ 身份**底**走 `--gi`（由 `.rpt-gicon` 的 base 规则统一混色），`.gi-*` 里⛔ 不写
   `background`；完成态**不刷底**（刷了就把四块身份色整排盖成同一种绿 —— 用户报的那个
   「③④ 颜色一样」就是这么来的），待修态刷**明显更深**的琥珀。 */
const GI_KEYS = ['gi-binds', 'gi-struct', 'gi-prompt', 'gi-sched']
/* ⚠️ 同样按组名判（见上面 `giOf`）：拆壳后四块不在同一个文件里，下标不再对得上。 */
assert(gnums.every((n) => String(attr(n, 'class') || '').split(/\s+/).some((c) => GI_KEYS.includes(c))),
  '🆕 四组组头图标各有身份类（gi-binds / gi-sched / gi-struct / gi-prompt）—— '
  + '四块同色时折叠起来只能靠读标题分清')
const _giRules = GI_KEYS.map((k) => {
  const m = css.match(new RegExp('\\.rpt-gicon\\.' + k + '\\{([^}]*)\\}'))
  return m ? m[1] : ''
})
const _giTints = _giRules.map((r) => (r.match(/--gi:var\((--c-[a-z-]+)\)/) || [])[1] || '')
assert(_giTints.every(Boolean) && new Set(_giTints).size === 4
  && !_giTints.some((h) => /#[0-9a-fA-F]{3,6}/.test(h)),
  '🆕 四组方块的**底**必须是四种不同色且只走 token（实测：' + (_giTints.join(' / ') || '无') + '）'
  + ' —— 写死 hex 在深色下与卡面同一档；同色就退回"四张卡长得一样"')
assert(_giRules.every((r) => !/color:/.test(r)),
  '🆕 2026-10-31（用户：「svg 线条不需要颜色的」）：`.gi-*` 里⛔ 别写 `color` —— '
  + '一写回来，线条又变成"每组一种颜色"，而用户要的是**只有底**有颜色（实测：'
  + (_giRules.filter((r) => /color:/.test(r)).join(' / ') || '无') + '）')
const _pctOf = (re) => +((css.match(re) || [])[1] || 0)
const _giPct = _pctOf(/\.rpt-gicon\{[^}]*var\(--gi,var\(--c-accent\)\) (\d+)%/)
const _warnPct = _pctOf(/\.rpt-gicon\.warn\{[^}]*var\(--c-warning\) (\d+)%/)
assert(_giPct > 0 && _warnPct >= _giPct + 16 && !gnumDoneBg,
  '🆕 2026-10-31：**完成态一个字都不许动方块**（实测 `.rpt-gicon.done` 里出现 background：'
  + (gnumDoneBg ? '是' : '否') + '）—— ②③④ 一进屏就是 `done`，它一刷底，四块身份色被整排'
  + '刷成同一种绿（用户就是这样看到「③ 模板结构 / ④ 叙述文风 颜色一样」的）；'
  + '待修态只换底、且必须明显深于身份底（实测 身份 ' + _giPct + '% / 待修 ' + _warnPct + '%）')
const giIcon = (k) => String(exp(gnums.find((n) => giOf(n) === k) || {}, 'html') || '')
assert(/Icons\.crosshair/.test(giIcon('binds')) && /Icons\.list/.test(giIcon('struct')),
  '🆕 ① 与 ③ 的图标必须是**两枚新字形**（① `crosshair` / ③ `list`，用户点名）—— '
  + '⛔ 不是把 `nodes` / `database` 互相对调：`nodes` 在侧栏是「外部工具」、'
  + '`database` 是库表，换过来两个意思都会串')

const gDescText = gDescs.map(labelOf).join('|')
assert(gDescs.length === 4
  && gDescs.every((n) => inCls(n, 'rpt-gbody'))
  && byCls('rpt-gbody').every((b) => { const f = firstEl(b); return f && hasCls(f, 'rpt-gdesc') })
  && gDescText.includes('没绑上的槽位会标')
  && gDescText.includes('收件人收到一张会话卡片')
  && gDescText.includes('原来的绑定会跟着搬到新名字下')
  && gDescText.includes('只决定措辞的粗细')
  && /\.rpt-gdesc\{[^}]*font-size:12px/.test(css),
  '🆕 每组**第一行**是一句说明（原型 `secdesc`）—— 它回答「这一组动了会怎样」，'
  + '⛔ 折进 `<details>` 或挪到组中段：只有一句还要点开/往下翻，等于没有')

/* ⚠️ 2026-11-05：`:class` 多了 `need`（缺口呼吸红）⇒ 这里改成"两个键都在"，
   🔴 判据本身不变：空 = 虚线、绑上了 = 实线。⛔ 别把 `filled` 一起删掉。 */
assert(/class="rpt-bind"\s*\n\s*:class="\{ filled: _bindingNames\(r\.key\)\.length,[\s\S]{0,90}?need: gapWarn\.includes\(r\.key\)/.test(tplSrc)
  && /\.rpt-bind\{[^}]*border:1px dashed var\(--c-border\)/.test(css)
  && /\.rpt-bind\.filled\{border-style:solid\}/.test(css),
  '🆕 V1：空槽位虚线、绑上了实线 —— 一屏十几行时「哪几行还空着」要一眼看得出；'
  + '⛔ 两种状态画成同一种描边（那就等于这一屏最该回答的问题没有回答）')

assert(/\.rpt-stat b\{font-size:22px/.test(css),
  '🆕 V1：统计卡的数字是**这一屏最大的字**（22px 档）—— 比正文还小的数读起来像脚注')

assert(byCls('rpt-tablecard').length === 2
  && /\.rpt-table th\{[^}]*background:var\(--c-surface-alt\)/.test(css)
  && /\.rpt-tablecard\{[^}]*overflow:hidden/.test(css),
  '🆕 V1：两张表（计划 / 运行记录）各自一张卡；表头底色只走 `--c-surface-alt` ——'
  + '写死浅色在深色主题下就是一块白条，而"白条"不报错')

assert(/\.rpt-tr\.open td\{background:var\(--c-accent-light\)\}/.test(css)
  && /\.rpt-tr:hover td\{background:var\(--c-surface-alt\)\}/.test(css),
  '🆕 V1：「展开中的那行」要与 hover 分得开（hover=灰、open=主色淡底）——'
  + '两档同色时，鼠标一移开就分不清是哪一行展开着')

/* ── 10j. 🆕 2026-10-30（第五轮）：绑定槽位从「表单行」改成「清单项」──────
   用户原话：「绑定槽位：从"输入框"改成"清单项"（状态点 + 槽位名 + 已选指标 chips +
   "选择指标"按钮）；空态文案直接给动作；不要让用户手填逗号分隔 id；
   「留空 = 缺数据 / 写 0」这个策略很重要，别埋在说明文字里」。 */
assert(/<div class="rpt-bind-head">/.test(tplSrc)
  && /<span class="rpt-bind-dot" :class="bindingState\(r\.key\)"/.test(tplSrc)
  && /<button type="button" class="rpt-link rpt-bind-pick"\s*\n\s*@click="focusDraft\(r\.key\)">选择指标<\/button>/.test(tplSrc)
  && !/<label :for="'rb-' \+ r\.key">/.test(tplSrc)
  && /function focusDraft\(key\)[\s\S]{0,240}openPicker\(key, el\)/.test(script),
  '🆕 第五轮：槽位是**清单项**（状态点 + 槽位名 + 「选择指标」链接）——'
  + '⛔ 别退回「`<label>` + 输入框」那种表单行：表单行说"填一个值"，这里要的是"挑几个指标"')

assert(/'未绑定 —— 点击选择指标'/.test(tplSrc)
  && !/多个用逗号分隔/.test(tplSrc),
  '🆕 第五轮：空槽位的占位语要**直接给动作**（「未绑定 —— 点击选择指标」）——'
  + '⛔ 别再写「指标名或 id；多个用逗号分隔」：那是要用户先学会本仓的语法')

assert(!/rpt-seg/.test(tplSrc)
  && !/>写 0</.test(tplSrc)
  && /不会当成 0/.test(tplSrc)
  && !/留空 = 报告里写/.test(tplSrc),
  '🆕 第十一轮：组头那组段选**已删**（2026-11-01，用户：「上面一句话已经描述了，'
  + '这是不是可以删掉了」）—— 它只有一档真能选、另一档永久禁用，摆在屏上不是控件，'
  + '而是把上面那句再说一遍 ⇒ 后果由说明句交代。'
  + '🔴 但那条口径本身不变：槽位空 ⇒ 标「缺数据」，**绝不写成 0**（把「没取到」说成'
  + '「就是 0」）⇒ ⛔ 别再往屏上加回任何"写 0"的档')

assert(/\.rpt-bind-dot\.known\{background:var\(--c-success\)\}/.test(css)
  && /\.rpt-bind-dot\.partial,\.rpt-bind-dot\.unchecked,\.rpt-bind-dot\.checking\{background:var\(--c-warning\)\}/.test(css)
  && /\.rpt-bind-dot\.unknown\{background:var\(--c-danger\)\}/.test(css),
  '🆕 第五轮：清单项的**状态点三档三色**（认得出 / 半认或没核对 / 认不出）——'
  + '同色等于把"没核对"说成"没有"')

/* 🔴 2026-10-31（用户提出，「参考这块代码」= `docs/报告模块配置页优化原型/config.jsx`）：
   右栏是**两张只读卡** —— 模板结构（逐章 × 槽位芯片）/ 配置摘要（五行 + 下次运行 + 警示条）。
   这里钉五件删了不报错的事：
     a) 两张卡都在、都有卡面（`.rpt-aside-card`），标题逐字，且⛔ 不再拆出第三张空卡；
     b) 模板结构**逐章**列出、每章把槽位做成芯片，**绑上的转绿**（只写"N 章"等于没说）；
     c) 配置摘要有 模板/指标/周期/产物/口味 五行 + 下次运行 + 一句警示；
     d) 没配好的行**整行可点**、配好的行不可点（一半可点更像坏了）；
     e) 警示条三档色：挡保存的 / 合法但缺数据 / 全齐，⛔ 共用一种颜色。 */
const asideCardNodes = byCls('rpt-aside-card')
const asideText = asideCardNodes.map((n) => textOf(n)).join('|')
assert(asideCardNodes.length === 2
  && /模板结构/.test(asideText) && /配置摘要/.test(asideText)
  && /\.rpt-aside-card\{[^}]*background:var\(--c-surface\)/.test(css),
  '🔴 右栏是**两张卡**（模板结构 / 配置摘要），各有卡面 —— '
  + '⛔ 退回"一块合并"，⛔ 再拆出第三张（下次运行已经在摘要卡里）')

/* b) 模板结构卡：逐章（编号 + 章名 + 槽位芯片），芯片按绑定态转绿。
   ⚠️ 2026-11-01：③ 的出厂只读分支也用同一套 `.rpt-outline` 标记 ⇒ 这几条**必须**
   限定在右栏 `<aside>` 里判，否则 ③ 那边照样绿（SR31/SR33 立刻假绿）。 */
const asideSrc = (() => {
  const a = tplSrc.indexOf('<aside class="rpt-aside"')
  const b = a >= 0 ? tplSrc.indexOf('</aside>', a) : -1
  return a >= 0 && b > a ? tplSrc.slice(a, b) : ''
})()
assert(/v-for="\(s, i\) in activeSections"/.test(asideSrc)
  && /class="rpt-ono">\{\{ String\(i \+ 1\)\.padStart\(2, '0'\) \}\}/.test(asideSrc)
  && /class="rpt-otitle">\{\{ s\.heading \}\}/.test(asideSrc)
  && /v-for="label in s\.slots"/.test(asideSrc)
  && /:class="\{ bound: isSlotBound\(s\.heading, label\) \}"/.test(asideSrc)
  && /class="rpt-oslot none">无需指标 · 文字章节/.test(asideSrc)
  && /const structMetaText = computed\(/.test(script),
  '🔴 模板结构卡要**逐章**列出（编号 + 章名 + 每个槽位一颗芯片），绑上指标的芯片**转绿** —— '
  + '只写「N 章」或只数槽位，这张卡都答不了「哪一章要哪些指标」')

/* b2) 没有槽位的章（纯文字章）⛔ 留空 —— 空着看起来像"数据没加载出来"，
   必须写明「无需指标 · 文字章节」，且样式与已绑定的芯片可辨（虚线、无底色）。 */
assert(/class="rpt-oslot none">无需指标 · 文字章节/.test(asideSrc)
  && /\.rpt-oslot\.none\{[^}]*border:1px dashed/.test(css)
  && /\.rpt-oslot\.none\{[^}]*background:transparent/.test(css),
  '🔴 空章节要写明「无需指标 · 文字章节」并画成虚线 —— '
  + '槽位行整行空着，看起来像数据没加载出来')

/* c) 配置摘要卡：五行 + 下次运行 + 警示条。 */
assert(/<dt>模板<\/dt>\s*<dd><b>\{\{ cur\.name \}\}<\/b> · \{\{ cur\.version \}\}<\/dd>/.test(tplSrc)
  && /<dt>指标<\/dt><dd>\{\{ boundNamesText \}\}<\/dd>/.test(tplSrc)
  && /<dt>周期<\/dt><dd>\{\{ cronText \}\} · \{\{ recipientCount \}\} 位收件人<\/dd>/.test(tplSrc)
  && /<dt>产物<\/dt>[\s\S]{0,80}归档至「文件」屏/.test(tplSrc)
  && /<dt>文风<\/dt><dd>\{\{ toneLabel \}\}<\/dd>/.test(tplSrc)
  && /class="rpt-railnext-val">\{\{ asideNext \}\}/.test(tplSrc),
  '🔴 配置摘要卡要有**模板 / 指标 / 周期 / 产物 / 文风**五行 + 下次运行 —— '
  + '少了它们，这张卡只剩「还差什么」，已配好的东西反而要去中栏找')

/* e) 🆕 2026-10-31（用户：「多了一块啊，最下面的去掉」）：卡片底部⛔ 再抄一遍底栏的话。
   原来这里还有一条 `.rpt-railwarn`，说的三句话底栏 `.rpt-precheck` 逐字都有，
   于是「设置运行周期后即可保存」在屏上出现两次 —— 看着像两块不同的东西。 */
assert(!/rpt-railwarn/.test(tplSrc) && !/railWarn/.test(script)
  && /class="rpt-precheck"[\s\S]{0,400}precheck\.warn/.test(tplSrc),
  '🆕 卡片底部⛔ 再抄一遍底栏的提示（「设置运行周期后即可保存」一屏出现两次）—— '
  + '警示归底栏 `.rpt-precheck` 一处；卡片只回答"配了什么"')

assert(/const checkBlocked = computed\(\(\) => checkItems\.value\.some\(\(c\) => c\.block && !c\.ok\)\)/.test(script)
  && /key: 'binds', name: '绑定指标', block: false/.test(script)
  && /key: 'cron', name: '运行周期', block: true/.test(script)
  && /key: 'rcpt', name: '收件人', block: false/.test(script),
  '🆕 🔴🔴 「能不能保存」只由**真会被打回**的项决定（周期没填 / 结构不合法）；'
  + '指标没绑满、收件人为 0 是**合法选择**，`block:false` —— 写成 `true` 就是拿红灯吓人')

assert(/\.rpt-rail\{[^}]*background:var\(--c-surface\)/.test(css)
  && /\.rpt-item\.sel\{[^}]*box-shadow:inset 3px 0 0 var\(--rp-primary\)/.test(css),
  '🆕 V1：左栏是一张卡；选中行左侧 3px 主色竖条（原型 `tpl.on`）—— '
  + '⛔ 只靠底色深浅（悬停态 0,3,0 会盖掉它）')

/* ── 10k. 🆕 2026-10-30：尺度与「进屏就有内容」──────────────────────────────
   用户原话：「我发你的代码是除了左边栏，然后占据整个屏幕的。你这现在算个啥」。
   这一层钉的是**可量的数**（真浏览器实测过 1512×950：按钮 30→34），
   ⛔ 不是"看起来更好" —— 那种判据拦不住任何东西。
   ⚠️ `.rpt-view .tk-btn` 是**作用域覆盖**：⛔ 别改 `.tk-btn` 本体，任务 / 可用能力两屏都靠它。
   ⚠️ 标题**仍是 22px**：那是平台七屏共用的档（`agentstats_struct_check.js` 钉着）。
   原型 25px 想搬，得七屏一起搬 —— 单点抬会让报告屏与其余六屏撕裂。 */
assert(/\.rpt-view \.tk-btn\{height:34px/.test(css),
  '🆕 报告屏按钮 34px —— 共用 `.tk-btn` 是 30px，那是给密集任务卡的；这一屏是配置面，'
  + '按钮是主操作（保存并启用 / 生成试跑），小一号读起来像"次要链接"')
assert(/\.rpt-view > \.rpt-sec\{[^}]*overflow-y:auto/.test(css),
  '🆕「计划」「运行记录」两页是 `.rpt-view` 的直接子级，必须自己滚 —— `.rpt-view` 已不滚，'
  + '漏了这条：行数一多直接被 `overflow:hidden` 裁掉，屏上没有任何滚动条、也不报错')
assert(/if \(!picked\.value && templates\.value\.length\) \{/.test(src)
  && /find\(t => t\.modules_ready\) \|\| templates\.value\[0\]/.test(src),
  '🆕 进屏默认选中第一份可用模板（原型行为）—— 不选的时候右栏只剩一句引导语，'
  + '整屏 1122px 全是白的；先选 `modules_ready` 的，全缺模块才退回第一份')

/* ── 10l. 🆕 批 C③：叙述口味三档 ──────────────────────────────────────
   🔴 前端只存**键**（`''`/`简明`/`详实`），话术只有后端 `report/narrative.py::TONES`
   一份。抄一份到前端之后，改后端那句话，已有计划仍存老说法，而两边都不报错。 */
assert(/const TONE_TIERS = \[/.test(src)
  && /\{ key: '', label: '标准'/.test(src)
  && /@click="form\.tone = t\.key"/.test(tplSrc),
  '🆕 批 C③：三档绑 `form.tone` 且「标准」的键是**空串** —— 写成 `标准` 时库里会同时'
  + '躺着 `""` 与 `"标准"` 两种一模一样的东西，日后按列分组凭空多出一档')

assert(/\.rpt-tone\.on\{[^}]*border-color:var\(--c-accent\)/.test(css)
  && /\.rpt-tone\.on\{[^}]*background:var\(--c-accent-light\)/.test(css),
  '🆕 批 C③：选中的那一档必须**描边 + 底色**两处都变 —— 它坐在 `.rpt-group` 的同一块'
  + '`--c-surface` 上，只改字重的话屏上看不出选了哪个')
/* 🆕 2026-10-31 第二轮（用户：「三张卡片稍微 ui 优化下」）：三张卡是单选，
   选中态要**一眼可辨** —— 底 + 内描边 + 右上角 ✓ 三件一起给；只换一圈 1px 描边
   在深色主题下几乎看不出来（`.rpt-tone` 与 `.rpt-group` 同一块底）。
   ⛔ 卡片上不许 `overflow:hidden`：✓ 与内描边都被裁掉。 */
assert(/\.rpt-tone\.on\{[^}]*box-shadow:inset 0 0 0 1px/.test(css)
  && /\.rpt-tone\.on::after\{[^}]*content:'✓'/.test(css)
  && !/\.rpt-tone[^{]*\{[^}]*overflow:hidden/.test(css),
  '🆕 三张文风卡：选中那一张必须**内描边 + 右上角 ✓**（不只是换描边色），'
  + '且卡片上⛔ 不许 `overflow:hidden`（✓ 与内描边会被裁掉）')

/* ── 10m. 🆕 批 C②：失败时通知**创建者** ───────────────────────────────
   🔴 收件人常常不是创建者：计划悄悄失败时，唯一"该知道"的人永远收不到。
   这一条判的是**开关在不在、绑没绑上、存不存得下去**，⛔ 不是"后端会不会发"
   （那是 pytest `test_report_schedule.py` 的活）。 */
assert(/<input id="rpt-notify" type="checkbox" v-model="form\.notify_on_failure" \/>/.test(tplSrc)
  && /给<b>创建者<\/b>发一条站内提醒/.test(tplSrc),
  '🆕 批 C②：② 组里必须有「失败时通知」勾选，且写明**发给创建者** ——'
  + '只写"失败时通知"会让用户以为收件人会多收一条，而创建者才是漏掉的那个')

assert(/notify_on_failure: form\.value\.notify_on_failure !== false,/.test(src)
  && /notify_on_failure: p\.notify_on_failure !== false,/.test(src),
  '🆕 批 C②：载荷与回填都用 `!== false` —— 写成 `truthy` 时「关掉」永远存不下去；'
  + '回填写成 `!!p.x` 会把老后端缺字段（`undefined`）显示成"已关"')

/* ── 10j. 🆕 批 C：运行记录的「缺口」列（三态）──────────────────────────
   🔴 这一列最容易犯的错是**把"不知道"画成 0**：老后端根本没有这个字段
   （`undefined`），旧记录是 `null`，两种都读成"零缺口"就等于告诉用户"这条没问题"，
   而它可能一份数据都没取到。判据因此钉的是**判法**（`typeof === 'number'`），
   不是"这一列在不在"。 */
assert(/<th>时间<\/th><th>触发<\/th><th>模板 \/ 标题<\/th><th>状态<\/th><th>缺口<\/th><th>谁<\/th>/.test(tplSrc)
  && /typeof r\.gap_count !== 'number'/.test(tplSrc)
  && /r\.gap_note \|\| '未记录'/.test(tplSrc),
  '🆕 批 C：「缺口」列必须按 `typeof r.gap_count !== "number"` 判"不知道" ——'
  + '写成 `=== null` 时，老后端没有这个字段（`undefined`）会被放行，整列静默谎报「无」')

assert(/\.rpt-gap-n\{font-weight:600;color:var\(--c-warning-text\)\}/.test(css)
  && /v-else class="tk-dim">无<\/span>/.test(tplSrc),
  '🆕 批 C：非零缺口走 warning 那一对 token（"出来了但有槽位缺数据"，⛔ 不是失败）；'
  + '零必须是「无」而不是一个 0 —— 0 与"没有记录"在同一列里会读成同一件事')

/* ── 10o. 🆕 2026-10-30：侧栏「报告」那一项的字形 ──────────────────────
   🔴 用户提出换掉 `Icons.doc`（页面 + 右上折角）：那一枚在「文件」屏里还是按后缀兜底的
   文档字形 ⇒ 同一个字形在本模块里有两个意思，而"报告"在侧栏上**没有自己的形状**。
   换成主仓原名的 `report`（闭合外框 + 页眉带 + 三条正文线）。这条只钉"挂的是哪一枚" ——
   像不像另外八枚属观感，已渲 50px 纯图标态并排看过。 */
const navSrc = strip(read(path.join(ROOT, 'src/App.vue')))
// ⚠️ 2026-11-26：`tabs` 那几行多了个 `group`（侧栏分组小标题）⇒ 判据从"整行逐字"放宽成
// "这一项挂的图标是 Icons.report"。改的是**抄数**，不是判断：仍然钉死 key + icon 那一对，
// 只是允许行尾多出别的键（`[^}]*` 不许跨过 `}`，换成另一项照样红）。
assert(/out\.push\(\{ key: 'reports', label: '报告', icon: Icons\.report[^}]*\}\)/.test(navSrc),
  '🆕 10-30：侧栏「报告」那一项挂的必须是 `Icons.report` —— 退回 `Icons.doc` 就与'
  + '「文件」屏里兜底的文档字形撞成同一颗，"报告"在 50px 纯图标态下又没有自己的形状了')

/* ── 🆕 2026-10-31 自由生成（`components/ReportFreeDrawer.vue`）────────────────
   用户：「右上角的自由生成以及数据概览报告右侧的自由生成」。
   设计稿 `docs/report-free-generation-design.md` §5。 */
assert((tplSrc.match(/freeOpen = true/g) || []).length === 2
  && /const freeOpen = ref\(false\)/.test(script)
  && (tplSrc.match(/<ReportFreeDrawer /g) || []).length === 1,
  '🔴 自由生成的**两个入口连的是同一个抽屉**（屏头右上 + 模板卡片右端，共用 `freeOpen`）—— '
  + '⛔ 两套表单：改了其中一处，另一处会静默停在旧行为上')

assert(/const canPreview = computed\(\(\) => !!decision\.value\.trim\(\)/.test(script)
  && /:disabled="!canPreview"/.test(tplSrc)
  && /v-if="!plan && !canPreview" class="rpt-fg-why">先写一句「支撑什么决策」/.test(tplSrc),
  '🔴 「先看规划」灰着必须**说出缺什么**（`.rpt-fg-why`：先写一句「支撑什么决策」）—— '
  + '只灰不给原因，人就卡在原地反复点')

assert(/app\.reportFreePreview\(/.test(script) && /app\.reportFreeGenerate\(/.test(script)
  && /v-if="!plan"/.test(tplSrc),
  '🔴 两步走：先「先看规划」拿到规划树，再「按这个规划出报告」—— '
  + '⛔ 一次直接出件：用户等几十秒才知道模型打算写哪些章，这段时间他改不了任何东西')

assert(/v-if="plan\.unresolved\.length"/.test(tplSrc)
  && /项指标在本空间指标库里找不到，还没挂上/.test(tplSrc),
  '🔴🔴 模型引用了清单里没有的指标时，被丢掉的槽位**必须念出来**（`plan.unresolved`）—— '
  + '静默少两行数据，看着就像"这周没有"，而报告本身完全自洽。'
  + '🆕 2026-11-04：措辞改成「指标库里找不到、还没挂上」（不再是"已去掉"）—— '
  + '下面紧接着就是**改绑/删除**两个出口，"已去掉"与那个界面自相矛盾')

assert(/<Teleport to="body">/.test(tplSrc)
  && /\.rpt-fg-mask\{position:fixed/.test(css)
  && /\.rpt-fg\{[^}]*background:var\(--c-surface\)/.test(css),
  '🔴 抽屉必须 Teleport 到 body 且 `position:fixed` —— `.rpt-view` 是滚动容器，'
  + '`absolute` 的浮层会被它裁掉一截（这一屏吃过两次亏）')

assert(/\.rpt-fg\{[^}]*width:min\(690px,100%\)/.test(css),
  '🆕🔴 抽屉宽度是 **690px**（2026-11-01 用户：「在现有宽度的基础上再加上1/2」，460×1.5）—— '
  + '靠给内部区块加 `max-width` 去凑宽度不算：那只会让右侧空一片；窄屏由 `100%` 兜住')

assert(/v-for="ind in AUDIENCE_INDUSTRIES"/.test(tplSrc)
  && /v-model="role"[\s\S]{0,160}<option :value="CUSTOM_ROLE">/.test(tplSrc)
  && /v-if="role === CUSTOM_ROLE"[\s\S]{0,400}v-model="customRole"/.test(tplSrc)
  && /<option :value="CUSTOM_INDUSTRY">[\s\S]{0,1200}v-model="customIndustry"/.test(tplSrc)
  && /watch\(industry, \(k\) => \{[\s\S]{0,120}role\.value = \(ind \? ind\.roles : GENERIC_ROLES\)\[0\]/.test(script)
  && /\[industryName\.value, roleName\.value\]\.filter\(Boolean\)\.join\(' · '\)/.test(script),
  '🆕🔴 收件对象是**两级下拉**（行业 → 角色），且**两级都能自定义**（自填行业配一组通用角色）—— '
  + '只给几颗写死的芯片等于把用户钉在名单里；换行业不换角色则会让用户提交一个自己看不见的组合')

assert(/const audience = computed\(\(\) => audienceRaw\.value\.slice\(0, MAX_AUDIENCE\)\)/.test(script)
  && /audienceTooLong/.test(tplSrc) && /已按 40 字上限截断/.test(tplSrc),
  '🆕🔴 「给谁看」按**后端同一上限**（40 字）先截，并把截断这件事说出来 —— '
  + '屏上显示一整句、服务端悄悄取前 40，用户以为自己交给模型的是整句话')

assert(/applyQuick\(q\.key\)/.test(tplSrc) && /function applyQuick\(key\)/.test(script)
  && /    dateFrom\.value = iso\(s\)\n    dateTo\.value = iso\(y\)/.test(script)
  && /:max="dateTo \|\| undefined"/.test(tplSrc) && /:min="dateFrom \|\| undefined"/.test(tplSrc),
  '🆕🔴 自定义区间要能**一键填好起止**（近 7/30/90 天、本月、上月），且两个日期框互相限位 —— '
  + '两个空框自己敲是最容易把区间填反、填成一个空的形式')

assert(/const out = String\(\(d && d\.polished\) \|\| ''\)\.trim\(\)/.test(script)
  && /if \(!out\) \{ polishErr\.value = '润色没有返回值，原文未改动。'; return \}/.test(script)
  && /decision\.value = out\.slice\(0, MAX_DECISION\)/.test(script)
  && (tplSrc.match(/class="rpt-fg-wand"/g) || []).length === 2,
  '🆕🔴 魔法棒只认服务端回的 `polished`：空回/失败**不动原文**，且两格各一根（决策 + 提示词）')

assert(/class="rpt-fg-stack"/.test(tplSrc)
  && (tplSrc.match(/class="rpt-fg-card"/g) || []).length === 5
  && (tplSrc.match(/class="rpt-fg-cardico"/g) || []).length === 5
  && /\.rpt-fg-card\{background:var\(--c-surface-alt\)/.test(css),
  '🆕🔴 目标卡是**一件事一张卡**（5 张：给谁看 / 支撑什么决策 / 时间范围 / 写作偏好 / 参考报告，'
  + '各带一枚图标方块），且卡底必须 ≠ 抽屉底（`--c-surface-alt` vs `--c-surface`）—— '
  + '同一个 token 的卡会**静默消失**，屏上只剩一片没有分界的输入框')

assert(/class="rpt-fg-filein"/.test(tplSrc) && /@change="onRefPick"/.test(tplSrc)
  && /accept="\.pdf,\.docx,\.doc,\.txt,\.md,\.csv,\.xlsx,\.xls,\.pptx"/.test(tplSrc)
  && /<label class="rpt-fg-filebtn"/.test(tplSrc)
  && /app\.reportFreeReference\(f\)/.test(script)
  && /if \(e && e\.target\) e\.target\.value = ''/.test(script)
  && /没认出章节标题，按原文开头作参考/.test(script),
  '🆕🔴 参考报告是**可选的一张卡**：隐藏 `<input>` 必须包在 `<label>` 里（否则整块投递区'
  + '只剩几行小字能点），选完立刻上传解析，且**同一份文件再选一次**也要触发 `change`'
  + '（不清 `value` 就是"换完文件重选，什么都没发生"）；一章都没认出来时要说出来 —— '
  + '⛔ 假装成功')

assert(/reference: refOutline\.value \|\| '',/.test(script)
  && /reference_name: refOutline\.value \? refName\.value : ''/.test(script),
  '🆕🔴🔴 参考提纲每次都要**随请求送上去**（上传了却没送 = 屏上说"已识别"、模型从没看见）。'
  + '判据锚点：reference: refOutline.value')

assert(/metricOptions\.value = Array\.isArray\(d\.metric_options\) \? d\.metric_options : \[\]/
  .test(script) && /result\.value = null\n  metricOptions\.value = \[\]/.test(script),
  '🆕🔴 改绑候选只在服务端真带 `metric_options` 时才存（没有缺口时服务端**刻意不下发**）；'
  + '重开抽屉要清掉上一份候选（否则下拉里留着上一次那张表的指标）。'
  + '判据锚点：metricOptions.value = Array.isArray(d.metric_options)')

assert(/\n  clearRef\(\)\n\}\)/.test(script),
  '🆕🔴 抽屉重开必须清掉上一份参考件 —— 留着它，下一次生成会**静默**照着上一次那份规划。'
  + '判据锚点：clearRef()')

assert(/@change="rebind\(i, \$event\.target\.value\)"/.test(tplSrc)
  && /function rebind\(i, metricId\)/.test(script)
  && /sec\.slots\.push\(\{ label: u\.label, metric: metricId \}\)/.test(script)
  && /plan\.value\.unresolved\.splice\(i, 1\)/.test(script),
  '🆕🔴🔴 找不到的指标必须能**改绑**（下拉选一条已有指标）或删掉：光念名字没有出口。'
  + '改绑**只认人亲手选的那一条** —— ⛔ 按相似度自动顶替（猜错 = 一份数字全错、'
  + '而章名看着完全正常的报告）')

assert(/function refDecisionDraft\(outline, filename\)/.test(script)
  && /if \(!decision\.value\.trim\(\)\) \{\n      const draft = refDecisionDraft/.test(script)
  && /decisionDraft\.value = draft\n        decision\.value = draft/.test(script)
  && /这句是从参考报告预填的草稿，可以改/.test(tplSrc)
  && /watch\(decision, \(v\) => \{\n  if \(decisionDraft\.value && v !== decisionDraft\.value\)/.test(script),
  '🆕🔴 上传参考件后，**空的**「支撑什么决策」要预填一句可改的草稿（用户：'
  + '「上传了、也识别到了，上面一些表单数据还是需要填写是吗」）—— 但**绝不覆盖**'
  + '用户已经写过的那句；且用户一改，屏上那行"预填的草稿"必须跟着消失（⛔ 用布尔'
  + '记状态：改过之后还说"这是预填的"就是骗人）')

assert(/class="rpt-fg-save"/.test(tplSrc) && /@click="saveAsPlan"/.test(tplSrc)
  && /:can-plan="canPlan"/.test(tplSrc)
  && /canPlan: \{ type: Boolean, default: false \}/.test(script)
  && /const tpl = await app\.createReportTemplate\('', title, structure\)/.test(script)
  && /bindings\[`\$\{s\.heading\}\.\$\{sl\.label\}`\] = sl\.metric/.test(script)
  && /name: title, cron, enabled: false, bindings,/.test(script),
  '🆕🔴🔴 出件后要能一键存起来（用户：「让模型根据最新的数据去生成类似的报告」）—— '
  + '存的是**计划**（模板里没有绑定列，只存模板下次满屏「缺数据」且不报错）：'
  + '先建模板、再用它的 id 建计划；绑定的键必须是 `章节.槽位`（只写槽位名 ⇒ 同名槽位互顶），'
  + '且计划必须 `enabled: false`（存完就开始无人值守取数 = 一次都没人看过的新结构）')

assert(/v-if="sl\.group_by"[\s\S]{0,60}class="rpt-fg-dim"/.test(tplSrc)
  && /function dimLabel\(dim\)/.test(script)
  && /const DIM_GRAINS = \{ day: '日', week: '周', month: '月', hour4: '时段' \}/.test(script),
  '🆕🔴 规划里挂了分组维度的槽位要在屏上标出来（「按 月」/「按 police_unit」）—— '
  + '有维度的槽位会在报告里多一张图，⛔ 别让用户以为那张图是意外；'
  + '粒度只认这四个（与后端 `DIM_GRANULARITIES` 同一封闭集合）')

assert(/自由生成不进入定期计划，产物仍归档到「文件」屏/.test(tplSrc)
  && !/规划代理/.test(tplSrc),
  '🔴 页脚要如实写「不进入定期计划，产物仍归档到「文件」屏」—— ⛔ 用「交给规划代理」'
  + '这种内部说法（用户不知道"规划代理"是什么，也不知道这东西会不会自己每周跑）')

assert(/result\.value = d \|\| \{ ok: false/.test(script) && /result\.ok \?/.test(tplSrc),
  '🔴 出件回执按 **`ok` 字段**判，⛔ 只判 HTTP 状态 —— `ok=false` 也可能是 200'
  + '（同 `/generate`），那会把"没有产物"显示成成功')

assert(/@click="delSection\(i\)"/.test(tplSrc) && /@click="delSlot\(i, j\)"/.test(tplSrc)
  && /if \(withPlan && plan\.value\) b\.plan = plan\.value/.test(script)
  && /reportFreePreview\(body\(false\)\)/.test(script)
  && /reportFreeGenerate\(body\(true\)\)/.test(script),
  '🔴 规划允许删章/删槽，且**只有出件那一步**把改过的规划送回去（`body(true)`）—— '
  + '预览也带上就等于「再规划一次」把删掉的章原样长回来；出件不带则用户白删')

assert(/const planOrig = ref\(null\)/.test(script)
  && /planOrig\.value = JSON\.parse\(JSON\.stringify\(d\.plan\)\)/.test(script)
  && /plan\.value = JSON\.parse\(JSON\.stringify\(planOrig\.value\)\)/.test(script)
  && /v-if="edited"/.test(tplSrc),
  '🔴 「恢复规划」的基准必须是**原件深拷贝**（`planOrig`）—— 直接引用 `d.plan` 或拿 '
  + '`plan` 自己当基准，删一次之后编辑器里的 `splice` 原件也一起没了，恢复键成摆设')

assert((script.match(/removeEventListener\('keydown', onKey\)/g) || []).length === 2
  && /if \(v\) window\.addEventListener\('keydown', onKey\)/.test(script)
  && /onBeforeUnmount\(/.test(script),
  '🔴 Esc 关抽屉只在 `open` 时挂、卸载时摘（`removeEventListener` 两处）—— 抽屉关着'
  + '还监听会把整屏的 Esc 一起吃掉；只在打开时挂而卸载不摘，切走之后按 Esc 还会发 close')

assert(/const canGenerate = computed\(/.test(script)
  && /:disabled="!canGenerate"/.test(tplSrc)
  && /一章都不剩了/.test(tplSrc),
  '🔴 把章删空之后出件键必须灰，并说「一章都不剩了，点「恢复规划」再删」—— '
  + '灰着不给原因，或者放行到服务端吃一个 400，都是让人卡在原地')

/* ── 🆕 2026-10-31（用户：「另存一份可改的副本貌似没有用啊」）────────────────
   实测：按下去**一次都没成功过** —— `createReportTemplate` 里写了
   `body: JSON.stringify({...})`，而 `api()` 见到对象**自己会**序列化，
   于是发出去的是一个 JSON **字符串字面量**，Pydantic 报 `model_attributes_type` 422；
   而 `api()` 又把数组形状的 `detail` 塞进 `new Error()`，屏幕上只剩一句
   `[object Object]` ⇒ 用户看到的就是"点了没反应"。两条一起钉住。 */
assert(!/body: JSON\.stringify\(\{ base_id/.test(appSrc)
  && !/body: JSON\.stringify\(patch\)/.test(appSrc)
  && /function humanDetail\(detail\)/.test(appSrc)
  && /detail = humanDetail\(detail\)/.test(appSrc),
  '🔴🔴 模板写入口⛔ 自己 `JSON.stringify`（`api()` 见到对象会序列化，再包一层 = '
  + '发一个字符串字面量 ⇒ 422），错误 `detail` 也必须过 `humanDetail` —— '
  + '数组形状的 422 直接 `new Error(detail)` 在屏上是 `[object Object]`，'
  + '等于"点了没反应"；「另存可改的副本」从上线起就是这么坏的')

/* 🆕 2026-10-31（用户接着问「另存一份可改的副本有用吗」）：另存有用的场景必须写出来 ——
   而"另存完屏幕上几乎什么都不变"，不说清的话用户只会觉得按钮没用。
   🆕 2026-11-01（用户：「只有自己复制一份出来，才能看到模板结构」）：出厂模板的结构
   已锁成只读 ⇒ 旧的「只改一份计划不用另存」变成**假话**（那条路已经不存在），
   这里改成"出厂模板的章节只读；另存后在副本上改"。 */
assert(/class="rpt-tplwhy"/.test(tplSrc) && /出厂模板的章节/.test(tplSrc)
  && /只读/.test(tplSrc) && /只改一份计划不用另存/.test(tplSrc) === false,
  '🔴 「另存一份可改的副本」旁边必须说明**为什么必须另存**（出厂模板章节只读）—— '
  + '⛔ 别再写「只改一份计划不用另存」：出厂模板上那条路已经不存在')

/* 🆕 自定义模板**要能改名**：副本默认叫「原名（我的）」，两份并排在左栏里分不清，
   而这正是"另存到底有什么用"的第三层挫败感。服务端 `PUT /templates/{id}` 支持只发 `name`。
   🆕 2026-11-01（用户：「改名双击即可」「放在模板列表这一侧」→「双击之后能不能直接
   在原名称处修改，不需要在下方重新加个编辑输入框」）：入口在**左栏行上**，
   编辑态**整条行换成 `<div>`**，输入框落在名字原来的位置，渲染后自动聚焦全选。
   🔴 必须是 `div`：`<input>` 是交互内容，HTML 不允许出现在 `<button>` 里
   （嵌进去聚焦/回车会错乱，Vue 还会告警）；⛔ 行下方再长一个 `.rpt-item-rename` 盒。 */
const editRow = byCls('rpt-item-edit')[0]
const editInput = byTag('input').filter((n) => hasCls(n, 'rpt-rename-in'))[0]
assert(/@dblclick="startRowRename\(t\)"/.test(tplSrc)
  && /function startRowRename\(t\)/.test(script)
  && editRow && editRow.tag === 'div'
  && !!editInput && parentsOf(editInput).includes(editRow)
  && /renameName/.test(exp(editInput, 'model') || '')
  && !byCls('rpt-item-rename').length && !/\.rpt-item-rename\{/.test(css)
  && /async function startRowRename\(t\)[\s\S]{0,420}await nextTick\(\)[\s\S]{0,160}\.select\(\)/.test(script)
  && /await app\.updateReportTemplate\(id, \{ name \}\)[\s\S]{0,160}await loadTemplates\(\)\s*\n\s*tplMsg\.value = `已改名为/.test(script)
  && !/renameOpen \? cancelRename/.test(tplSrc),
  '🔴 自定义模板在**左栏行上**双击改名：**就地编辑**（`div.rpt-item-edit` 里、名字位置上的 '
  + 'input，渲染后自动聚焦全选）—— ⛔ 行下方再长一个输入框；⛔ 把 input 塞进 `<button>`；'
  + '只发改结构不带 `name`、或者改完不重读列表，屏上就还是旧名字（"改了个寂寞"）')
/* 🆕 2026-11-01（用户：「删除按键武装删除」「放在模板列表这一侧」）：
   删除键在**行右侧**，第一次点击只记录 `delArmedId`，第二次才真删。
   🔴 武装态必须按**模板 id** 记（⛔ 共用布尔）—— 先点 A 再点 B 时，
   共用布尔会让第二下直接删掉 B，而用户以为自己确认的是 A。 */
const delBtns = byCls('rpt-item-del')
assert(delBtns.length === 1
  && parentsOf(delBtns[0]).some((n) => hasCls(n, 'rpt-item-wrap'))
  && /removeTemplate\(t\)/.test(exp(delBtns[0], 'on', 'click') || '')
  && exp(delBtns[0], 'if') === 'canEditRow(t) && renameId !== t.id'
  && /delArmedId === t\.id/.test(exp(delBtns[0], 'bind', 'class') || '')
  && /if \(delArmedId\.value !== t\.id\) \{ delArmedId\.value = t\.id; tplMsg\.value = ''; return \}/.test(script)
  && /\.rpt-item-wrap:hover \.rpt-item-del,/.test(css)
  && /\.rpt-item-del\.armed,\.rpt-item-del\.armed:hover\{/.test(css),
  '🆕🔴 自建模板的删除键在**左栏行右侧**，第一次点击只**武装**（按 id 记）——'
  + '一次点击就删的代价是"引用它的计划全部开始失败"；共用布尔会出现"点 A 却删掉 B"')

/* ── 🆕 2026-11-01（用户：「不只是管理员，我是希望用户都可以去建一份全新模板」）──
   从零新建 + 改**模板自身**结构。这一批有三件"删了不报错"的事：
   · 新建入口又挂回 `canPlan`（普通用户找不到）—— 服务端是放开的，屏幕上是灰的；
   · 发 `base_id` 时填了个假 id（`blank`）⇒ 存进去之后**每次读都失败**；
   · 结构编辑器拿**材料化后**的 sections 初始化 ⇒ 槽位上的维度/图一保存就清空。 */
const newTplBtn = byCls('rpt-newtpl')[0]
assert(byCls('rpt-newtpl').length === 1 && newTplBtn && newTplBtn.tag === 'button'
  && /openNewTpl/.test(exp(newTplBtn, 'on', 'click') || '')
  && newTplBtn.props.every((p) => !(p.type === 7 && p.name === 'if')),
  '🆕🔴 左栏要有**唯一**一个「新建空白模板」图标键（真 `<button>`，`@click` 走 `openNewTpl`）'
  + '且⛔ 不挂 `v-if` —— 服务端已经对所有登录用户开放，屏幕上再挂 `canPlan` 等于把它藏起来')

assert(/app\.createReportTemplate\('', name, structure\)/.test(script)
  && /title_template: name \+ '（\{period\}）'/.test(script),
  '🆕🔴 从零新建必须发 **`base_id` 空串**（发 `"blank"` 之类假 id ⇒ 存进去之后'
  + '每次解析都"基础模板不存在"，而列表里那行还在）')

assert(/const fresh = out && out\.id \? templates\.value\.find\(t => t\.id === out\.id\)/
  .test(script) && /if \(fresh\) \{\s*pickTemplate\(fresh\)\s*note\.value = canPlan\.value\s*\n\s*\? `已新建/
  .test(script),
  '🆕🔴 新建成功要**切到那一份**（不切屏幕上几乎没变化 ⇒ 用户以为没建成，再点一次）')

assert(/const raw = cur\.value\.structure && Array\.isArray\(cur\.value\.structure\.sections\)/.test(script)
  && /Object\.assign\(\{\}, x, \{ label: String\(x\.label \|\| ''\) \}\)/.test(script),
  '🆕🔴 结构编辑器初始值取 `cur.structure`（**原始差量**）并原样保留槽位对象 ——'
  + '从材料化后的 `sections` 反推，一保存就把维度/图/过滤**静默清空**')

assert(/return Object\.assign\(\{\}, base, \{ sections \}\)/.test(script)
  && /app\.updateReportTemplate\(cur\.value\.id, \{ structure: tplStructPayload\(\) \}\)/.test(script),
  '🆕🔴 保存结构=PUT `structure`，且非章节键（`title_template`/`format`/`layout`）'
  + '从当前差量**原样带回** —— PUT 是整体替换，漏带就是静默重置')

assert(/if \(tplStructErr\.value\) \{ tplMsg\.value = '结构还有问题：' \+ tplStructErr\.value; return \}/.test(script)
  && /:disabled="tplBusy \|\| !!tplStructErr"/.test(tplSrc),
  '🆕🔴 结构有问题时保存键要灰、点了也要当场说原因（服务端同样 400；'
  + '只靠服务端 ⇒ 用户点一下才知道，且不知道错在哪一章）')

assert(/\.rpt-in\.rpt-newtpl-in\{flex:none;width:100%;height:38px/.test(css),
  '🆕🔴 新建那行输入框必须 `flex:none`（`.rpt-in` 的 `flex:1` 会把它压扁）')

const tplHintInput = nodes.filter((n) => n.tag === 'input'
  && exp(n, 'model') === 'sec.narrative_hint' && inTplStruct(n))
assert(tplHintInput.length === 1 && attr(tplHintInput[0], 'maxlength') === '200'
  && parentsOf(tplHintInput[0]).some((p) => exp(p, 'if') === 'sec.narrative'),
  '🆕🔴 模板自身编辑器也要能填「写作要求」（绑 `sec.narrative_hint`、200 字、'
  + '只在勾了「让模型写一段」时出现）—— 模板结构里没这个键，跟随它的计划就永远没有写作要求')

/* 🆕 2026-11-01：绑定预检（「这条指标能不能挂到这个槽位」）。
   🔴 用户的真实故障：槽位维度 `case_type` 在 `case_info`，绑的却是 `case_account`
   上的指标 ⇒ 生成后在正文里只剩「⚠️ 缺数据」。坑在"两边互不相识"：
   维度来自模板、指标来自选择面板，判定要等取数才发生。 */
assert(/Array\.isArray\(dims\[i\]\) \? dims\[i\]\.map\(String\) : \[\]/.test(script),
  '🆕🔴 槽位维度必须取**模板下发的 `dims`**（与 `metrics` 同序等长）——'
  + '前端自己猜维度，预检判的就是另一件事')

assert(/const pickBad = \(m\) => \{[\s\S]{0,180}?ok === false && !c\.needs_window/.test(script),
  '🆕🔴 `pickBad` 只认 `ok === false`，且要放过 `needs_window` —— 预检**没读到**（键不存在）不是「不可用」，'
  + '把未知读成坏等于凭一次没做成的检查劝退用户；而「要一对起止日期」的候选一旦被禁点，'
  + '就**永远选不上**，用户找不到任何入口知道要先填那段日期')

assert(/:class="\{ on: i === pickIndex, bad: pickBad\(m\) \}"[\s\S]{0,160}:disabled="pickBad\(m\)"/
  .test(tplSrc) && /pickChecks\[m\.name\]\.reason/.test(tplSrc),
  '🆕🔴 选择面板里挂不上的候选要**标红 + 禁点 + 原样写原因** —— 只标不拦，'
  + '用户照样选进去，然后在一份错报告的正文里看到「⚠️ 缺数据」')

assert(/<p v-if="slotIssue\(r\.key\)" class="rpt-hint warn rpt-bind-warn">/
  .test(tplSrc),
  '🆕🔴 已绑上的指标跑不通这一格时，**槽位行下当场说清** —— 不说的样子是'
  + '「已绑定 N/N」全绿，生成后才缺数据')

assert(/  checkBound\(key\)\n/.test(script),
  '🆕🔴 绑定一变就重判（`setBinding` 里调 `checkBound`）—— 只判选择面板的话，'
  + '手打进输入框的名字永远没有原因')

/* 🆕 2026-11-04：期次的**唯一算法**在服务端（`report/period.py::derive_from_cron`，
   定时链路已用了很久）。前端只负责把**计划 cron** 交上去 —— 自己再算一份，
   两套算法漂了就会出现"标题写第 43 周、实际取的是第 42 周"而两处都不报错。 */
const genCall = (script.match(/app\.reportGenerate\(\{[\s\S]{0,1200}?\}\)/) || [''])[0]
const pvCall = (script.match(/app\.reportPreview\(\{[\s\S]{0,1200}?\}\)/) || [''])[0]
assert(/period: ''/.test(genCall) && /cron: String\(form\.value\.cron \|\| ''\)/.test(genCall)
  && /period: ''/.test(pvCall) && /cron: String\(form\.value\.cron \|\| ''\)/.test(pvCall),
  '🆕🔴 生成与预览都要把**计划 cron** 交给服务端推期次；前端⛔ 自己算（两套算法会漂）')

/* 🆕 2026-11-04 批 3d（用户：「目前也没有指定时间区间的地方啊」）：计划的统计区间。
   🔴🔴 它**同时**是期次文案与取数窗口 ⇒ 保存 / 试一次 / 预览三处必须带**同一对值**：
   漏保存 = 存进去就没了；漏试跑 = 试出来是上一周、存下去是这一段（两处都不报错）。 */
const saveBody = (script.match(/const body = \{[\s\S]*?\n  \}/) || [''])[0]
assert(/range_start: String\(form\.value\.range_start \|\| ''\)/.test(saveBody)
  && /range_end: String\(form\.value\.range_end \|\| ''\)/.test(saveBody),
  '🆕🔴🔴 保存计划必须带上统计区间（`range_start`/`range_end` 恒带 —— 空串是'
  + '「改回按周期推」的唯一表达，漏带 = 清不空 / 存不进）')
assert(/range_start: String\(form\.value\.range_start \|\| ''\)/.test(genCall)
  && /range_end: String\(form\.value\.range_end \|\| ''\)/.test(genCall)
  && /range_start: String\(form\.value\.range_start \|\| ''\)/.test(pvCall)
  && /range_end: String\(form\.value\.range_end \|\| ''\)/.test(pvCall),
  '🆕🔴 生成与预览也要带统计区间（否则试出来的期次与取数，跟存下去那份不是一份）')
const rangeStartEl = nodes.find((n) => attr(n, 'id') === 'rpt-rstart')
const rangeEndEl = nodes.find((n) => attr(n, 'id') === 'rpt-rend')
assert(rangeStartEl && rangeEndEl
  && exp(rangeStartEl, 'model') === 'form.range_start'
  && exp(rangeEndEl, 'model') === 'form.range_end'
  && attr(rangeStartEl, 'type') === 'date' && attr(rangeEndEl, 'type') === 'date'
  && parentsOf(rangeStartEl).some((n) => attr(n, 'data-g') === 'sched'),
  '🆕🔴 运行设置里要有统计区间两个日期框（`#rpt-rstart` / `#rpt-rend`）且落在 '
  + '`[data-g="sched"]` 组里 —— 放到组外，折叠组一收起它们就露在外面')

/* 🆕 2026-11-04 批 3d 第二轮（用户：「一个是运行的时间周期，一个是统计数据的周期，
   还是需要区分开吧」）：统计区间必须**另起一张卡**。塞在同一张卡里，两个日期框与周期芯片
   视觉上是一个设置的两段 —— 最容易配成"每周跑、取上月数"而屏上完全正常。 */
const scardOf = (n) => parentsOf(n).find((p) => hasCls(p, 'rpt-scard'))
const cronInputEl = nodes.find((n) => attr(n, 'id') === 'rpt-cron')
assert(scardOf(rangeStartEl) && scardOf(cronInputEl)
  && scardOf(rangeStartEl) !== scardOf(cronInputEl)
  && /统计区间/.test(labelOf(scardOf(rangeStartEl)))
  && /周期/.test(labelOf(scardOf(cronInputEl))),
  '🆕🔴 统计区间要另起一张卡（⛔ 与运行周期同一张）—— 一个回答"什么时候跑"、'
  + '一个回答"取哪一段数"，同卡里会被读成一个设置的两个字段'
  + `（实测：区间卡=${scardOf(rangeStartEl) ? '有' : '无'}，周期卡=${scardOf(cronInputEl) ? '有' : '无'}）`)

/* 🆕 2026-11-04（用户：「这个提示怎么在左下角啊，一点都不醒目。提示放在右下角以卡片
   形式展示，主动滑出 3s 主动淡出」）：报告屏的**失败**改走右下角浮卡。
   ⚠️ 三条判据守的是三件"删了也不会报错"的事：卡片没了（失败又回到一行灰字）、
   3s 定时器没了（卡片永远挂着挡住表格右下角）、SMTP 那类被一起 3s 掉了
   （「去配置邮件」的入口跟着消失，而那句话的存在意义就是带人去配）。 */
assert(/<Teleport to="body">\s*<Transition name="rpt-errcard">\s*<div v-if="err" class="rpt-errcard"/
  .test(tplSrc)
  && /\.rpt-errcard\{position:fixed/.test(css)
  && /\.rpt-errcard\{[^}]*right:20px/.test(css)
  && /\.rpt-errcard\{[^}]*bottom:20px/.test(css),
  '🆕🔴 失败提示必须是**右下角**浮卡（`Teleport` 到 body + `position:fixed`）——'
  + '留在页内就是用户说的「在左下角、一点都不醒目」；⛔ 用 `absolute`：'
  + '`.rpt-view` 是滚动容器，会被裁掉')

assert(!/v-if="note \|\| err"/.test(tplSrc) && !/v-if="err" class="tk-note err"/.test(tplSrc),
  '🆕🔴 失败那条⛔ 不许**同时**留在页内提示条里 —— 两处各说一遍，'
  + '而且浮卡淡出后页内那行还在，看上去像"关了又没关"')

assert(/if \(!v \|\| smtpInErr\.value\) return/.test(script)
  && /err\.value = ''; errTimer = null \}, 3000\)/.test(script)
  && /onBeforeUnmount\(\(\) => \{ if \(errTimer\) clearTimeout\(errTimer\) \}\)/.test(script),
  '🆕🔴 浮卡必须 **3s 自动淡出**，且「SMTP 未配置」那一类**不参与**（3s 后连'
  + '「去配置邮件」入口一起没了 = 把人卡死在原地）；计时器还要随卸载清掉')

/* 🆕 2026-11-04（用户：「已经支持思维导图一样的了…这种作为部分流程、或者总结性的段落
   去使用不行吗」）：章节级示意图（Mermaid）。
   🔴 三个独立的真值，各自都会"看起来正常、其实没生效"：
   ① 勾选写在**章节**上（模板结构 / 计划自己的结构），跟随模板时走顶层
      `diagram_sections` —— 计划不固化结构；
   ② 结构编辑与打开已存计划都要**读回并写回** `diagram`，漏一个就一存静默关掉；
   ③ 预览必须**就地画成图**（`v-mermaid`），只渲染正文的话用户看到的是源码块。 */
assert(/const planDiagrams = ref\(\[\]\)/.test(script)
  && /function _normDiagramSections\(raw\)/.test(script)
  && /diagrams: planDiagrams\.value/.test(script)
  && /planDiagrams\.value = _normDiagramSections\(_draft\.diagrams\)/.test(script),
  '🆕🔴 计划级示意图名单必须有自己的状态（`planDiagrams`）+ 形状闸 + 草稿键 `diagrams` ——'
  + '塞进 `form` 会撞「三处键集合必须相等」（DF1），不存草稿则去配一轮 SMTP 回来就没了')

const diagPick = byCls('rpt-diagpick')
/* 🔴 2026-11-04 返工：第一版把这块放进了 `<template v-else>`（可编辑那支），结果
   **出厂模板屏上一个勾都没有**（用户：「默认模版里面都没有吗」）。它必须排在
   `!cur.editable` / `v-else` **两支之后**（夹在两支之间还会让 `v-else` 失去相邻的 `v-if`），
   这样两支出厂/自建都看得见。 */
const _diagAt = tplSrc.indexOf('class="rpt-diagpick"')
const _editAt = tplSrc.indexOf('改成自定义结构')
const _errAt = tplSrc.indexOf('结构还有问题：')
assert(diagPick.length === 1
  && /v-if="!struct && activeSections\.length"/.test(tplSrc)
  && /v-for="s in activeSections"/.test(tplSrc)
  && /:disabled="!s\.narrative"/.test(tplSrc)
  && /togglePlanDiagram\(s\.heading, \$event\.target\.checked\)/.test(tplSrc)
  && _diagAt > _editAt && _editAt > 0 && _errAt > 0 && _diagAt > _errAt,
  '🆕🔴 「跟随模板」时也要能勾示意图（出厂模板只读）—— 且没勾「让模型写一段」的章'
  + '要置灰：勾了也不会生效，不置灰等于给一个假开关。🔴 勾选区必须排在'
  + '「只读出厂结构 / 可编辑结构」**两支之后**：放可编辑那支 ⇒ 出厂模板看不到，'
  + '夹在两支之间 ⇒ `v-else` 失去相邻的 `v-if`')

assert(/if \(!struct\.value && !hasOut && !hasChart && !hasDims && !hasDiag\) return null/.test(script)
  && /if \(!struct\.value && hasDiag\) ov\.diagram_sections = planDiagrams\.value\.slice\(\)/
    .test(script),
  '🆕🔴 只勾示意图的计划不能被早退当成「没改过」；且**只在跟随模板时**发顶层'
  + '`diagram_sections`（计划有自己的结构时开关在章节对象上，两份真值会互相覆盖）')

assert((tplSrc.match(/v-model="sec\.diagram"/g) || []).length === 2
  /* 🔴 五处写回：模板结构 / 计划结构 / 打开已存计划 / 模板自身编辑器 / 覆盖载荷。
     少任何一处，用户勾完那一侧就是"保存成功、下一期没有图"。 */
  && (script.match(/diagram: !!s\.diagram/g) || []).length >= 5
  && (script.match(/diagram: !!s\.diagram,/g) || []).length >= 4,
  '🆕🔴 **模板结构**与**计划结构**两个编辑器都要有示意图勾选，且送后端时把 `diagram`'
  + '带回去 —— 漏写回 = 用户勾了、保存时不报错、下一期报告没有图')

assert(/planDiagrams\.value = _normDiagramSections\(\(p\.spec_override \|\| \{\}\)\.diagram_sections\)/
  .test(script)
  && /diagram: \!\!s\.diagram,\n    slots:/.test(script),
  '🆕🔴 打开已存计划要读回 `diagram_sections` 与章节上的 `diagram` —— 不读回，'
  + '屏上显示「没勾」，用户再保存一次就把它静默抹掉')

assert(/v-html="mmdHtml\(sec\.diagram\)" v-mermaid/.test(tplSrc)
  && /function mmdHtml\(src\)/.test(script)
  && /renderMarkdown\('```mermaid\\n' \+ String\(src \|\| ''\) \+ '\\n```'\)/.test(script),
  '🆕🔴 预览里的示意图要**就地画成图**（`v-mermaid` 与对话屏同一份）—— 只渲染正文的话'
  + '用户看到的是一段 ```mermaid 源码，而报告导出件里是图')

assert(/\.rpt-diagpick\{[^}]*background:var\(--c-surface\)/.test(css)
  && /\.rpt-prev-mmd\{white-space:normal\}/.test(css)
  && /\.rpt-prev-mmd \.mmd-canvas svg\{max-width:100%/.test(css),
  '🆕🔴 示意图勾选与预览的样式必须走 token（深色主题）、且预览容器要覆盖 '
  + '`white-space:pre-wrap`（否则 mermaid 的文字按源码折行）')

/* 🆕 2026-11-05（用户：「页面作为必选，没绑也能生成、没有报错，只有生成出来的文档
   才提示没有绑定」）：三颗动作按钮共用一个闸门。守的是"删了也不会报错"的三件事 ——
   ① 只有**必选且空着**才算缺口（把可选项也算进去 = 一屏十几行全红，等于没有提示）；
   ② 第一次点**不执行**（否则提示还没看清，报告已经生成完了）；
   ③ 同一组缺口**再点一次就放行**（留空是合法结果：报告里写「⚠️ 缺数据」）。 */
const guardCalls = (script.match(/if \(!bindGuard\(\)\) return/g) || []).length
assert(guardCalls === 3
  && /async function runNow\(\)[\s\S]{0,700}?if \(!bindGuard\(\)\) return/.test(script)
  && /async function previewNow\(narrative\)[\s\S]{0,700}?if \(!bindGuard\(\)\) return/.test(script)
  && /async function save\(\)[\s\S]{0,900}?if \(!bindGuard\(\)\) return/.test(script),
  '🆕🔴 三颗动作按钮（先试一次 / 预览 / 保存为定期计划）都要过 `bindGuard` ——'
  + `漏一颗就等于"从那条路走可以绕过提示"（实测 ${guardCalls}/3）`)

assert(/r\.required === true && _bindingNames\(r\.key\)\.length === 0/.test(script),
  '🆕🔴 只把 `required === true` 且没绑的槽位算作缺口（⛔ 不知道 ≠ 不是必选，'
  + '也⛔ 把可选项一起标红）')

assert(/if \(gapArmed\.value === gapSig\.value\) return true/.test(script),
  '🆕🔴 同一组缺口再点一次就要放行（留空是**合法结果**：报告里写「⚠️ 缺数据」）——'
  + '永远拦住 = 把"选择"说成"故障"')

assert(/need: gapWarn\.includes\(r\.key\) && !_bindingNames\(r\.key\)\.length/.test(tplBare),
  '🆕🔴 缺口那几行要挂上 `need`（呼吸红），且绑上之后立刻不再红')

assert(/\.rpt-bind\.need\{[^}]*animation:rpt-bind-need/.test(css)
  && /@keyframes rpt-bind-need\{[\s\S]{0,120}?box-shadow/.test(css)
  && /prefers-reduced-motion:reduce\)\{[\s\S]{0,80}\.rpt-bind\.need\{animation:none/.test(css),
  '🆕🔴 `need` 必须有呼吸动画（`@keyframes rpt-bind-need` + 降级到静态红）——'
  + '只有描边色变红的话，在滚动途中根本看不出"刚才那一下是给谁亮的"')

/* 🆕 2026-11-05：图型从四档扩到十二档（横条 / 堆叠 / 百分比堆叠 / 环形 / 散点 /
   漏斗 / 热力图 / 瀑布）。
   两处**必须同时**有 —— 下拉里没有 = 用户选不到；`_normCharts` 里没有 = 选了也
   在**恢复草稿时被静默丢掉**（这条以前就是这么坏的：保存成功、再打开变回"跟随模板"）。 */
const slotKindSrc = (script.match(/const SLOT_KIND_OPTIONS = \[([\s\S]*?)\n\]/) || [])[1] || ''
assert(['hbar', 'stack', 'stack_pct', 'donut', 'scatter',
  'funnel', 'heatmap', 'waterfall', 'map'].every((k) => slotKindSrc.includes("value: '" + k + "'"))
  && (slotKindSrc.match(/value: '/g) || []).length === 13,
  '🔴 槽位图型下拉必须有十三档（新增横向条形 / 堆叠 / 百分比堆叠 / 环形 / 散点 / '
  + '漏斗 / 热力图 / 瀑布 / 地图）—— 少一档，后端支持了界面也选不到')
const normKindSrc = (script.match(/const kinds = \[([^\]]*)\]/) || [])[1] || ''
assert(['hbar', 'stack', 'stack_pct', 'donut', 'scatter',
  'funnel', 'heatmap', 'waterfall', 'map'].every((k) => normKindSrc.includes("'" + k + "'")),
  '🔴🔴 `_normCharts` 的图型字面量必须与 `SLOT_KIND_OPTIONS` 一致 —— 漏一个 ⇒ '
  + '计划级 `slot_charts` 在恢复草稿时被**静默丢掉**（选中、保存、再打开变回"跟随模板"）')

/* 🆕 2026-11-05：每档图型的**数据前提**必须写在选图型的地方（用户原话：「这一块前端会有
   提示吗」—— 选的时候不说，等试跑失败才说，等于白选一遍）。
   ① 提示表与下拉表**同键集**；② 三处下拉各真的挂了 `slotKindHint(...)`；
   ③ 提示独占下一行（槽位行是 flex-wrap，少了 `flex:1 1 100%` 会被挤没）。 */
const kindHintSrc = (script.match(/const SLOT_KIND_HINTS = \{([\s\S]*?)\n\}/) || [])[1] || ''
const kindHintKeys = (kindHintSrc.match(/^\s{2}\w+:/gm) || [])
  .map((s) => s.trim().replace(/:$/, ''))
const kindOptKeys = (slotKindSrc.match(/value: '([^']+)'/g) || [])
  .map((s) => s.replace(/value: '/, '').replace(/'$/, ''))
assert(kindHintKeys.length === 13 && kindOptKeys.length === 13
  && kindOptKeys.every((k) => kindHintKeys.includes(k)),
  '🔴 图型数据前提表必须与 `SLOT_KIND_OPTIONS` **同键集**、覆盖十三档 —— '
  + '少一档 ⇒ 用户选到那档时屏上没有任何提示，选错了只能等试跑失败')
/* ⚠️ 必须抠 `v-if=` 那一截：只搜函数名的话，把 `v-if` 改成 `false` 后插值里那串
   仍在 ⇒ 断言照样绿（本仓「判据接了但断言是空的」同族）。 */
assert(/v-if="slotKindHint\(tplSlotKind\(sl\)\)"/.test(tplBare)
  && /v-if="slotKindHint\(planSlotKindOf\(r\.key\)\)"/.test(tplBare)
  && /v-if="slotKindHint\(planSlotKind\(sec\.slots\[li\]\)\)"/.test(tplBare),
  '🔴🔴 三处图型下拉都必须把 `slotKindHint(...)` 真的渲染出来 —— '
  + '提示函数写了但模板没挂 = 屏上一个字都没有，而保存/出件全绿')

/* 🆕 2026-11-05：地图图型的**包键**必须与图型在同一处选。
   🔴 只放行 `type:'map'` 而不给包 ⇒ 保存时 400（模板结构）或画出一张空地图
   （空地图看着像"这些区域没数据"，其实是"没装包"）—— 两种都不报真原因。 */
assert(/tplSlotKind\(sl\) === 'map' && mapOptions\.length/.test(tplBare)
  && /planSlotKindOf\(r\.key\) === 'map' && mapOptions\.length/.test(tplBare)
  && /planSlotKind\(sec\.slots\[li\]\) === 'map' && mapOptions\.length/.test(tplBare),
  '🔴🔴 三处选到「地图」时都必须出现**地图包下拉**（`mapOptions.length` 为真）——'
  + '缺一处，用户就要猜城市代码；包键为空时服务端保存会 400')
assert(/const mapOptions = ref\(\[\]\)/.test(script)
  && /await app\.listMaps\(\)/.test(script),
  '🔴 地图包清单必须来自 `GET /api/v1/maps`（`app.listMaps`）—— '
  + '前端自己编一份城市代码表 ⇒ 装了新包界面也看不到')
assert(/\.rpt-kindhint\{[^}]*flex:1 1 100%/.test(css),
  '🔴 数据前提必须**独占下一行**（槽位行是 flex-wrap）—— 少了 `flex:1 1 100%`，'
  + '它会被挤在三颗控件中间，窄屏直接看不见')

/* 🆕 2026-11-05：**先查数、再指定列**（用户原话：「不能说是生成报告之后再去暴露问题」）。
   ① 入口只对**单指标且有数据**的槽位开：多指标槽位的数据集固定是「指标 / 值」，
      让人去选那两列没有意义；
   ② 指定列 ⇒ `auto:false`（运行时据此**不再**推导轴；留着 `true` 就是静默丢掉用户选的列）；
   ③ 改完立刻重取一次数（用户在生成**之前**看效果）；
   ④ 草稿恢复必须把 `x` / `series` / `auto:false` 带回来（漏了 ⇒ 重开计划又回到猜轴）。 */
assert(/v-if="!b\.parts && b\.ok && b\.columns && b\.columns\.length"/.test(tplBare),
  '🔴🔴 预览里的「指定画图用哪几列」只对**单指标且取到数**的槽位开放 —— '
  + '多指标槽位的数据集是构造出来的「指标 / 值」，让它选列只会误导')
assert(/const chart = \{ type: kind, x, series, auto: false \}/.test(script),
  '🔴🔴 指定了画图用的列就必须写 `auto:false` —— 运行时只在 `auto` 为真时才调 '
  + '`derive_spec`；留着 `true` = 用户选的列被静默丢掉、按形状另猜一套')
assert(/saveBlockChart\(b, chart\)[\s\S]{0,200}await previewNow\(false\)/.test(script),
  '🔴 指定完列必须**立刻重查一次**（`await previewNow(false)`）—— '
  + '不重查就是"保存了但屏上还是旧图"，而两处都不报错')
assert(/const x = String\(v\.x \|\| ''\)\.trim\(\)[\s\S]{0,260}next\.x = x[\s\S]{0,160}next\.auto = false/
  .test(script),
  '🔴🔴 草稿恢复（`_normCharts`）必须原样带回 `x` / `series` / `auto:false` —— '
  + '漏了 ⇒ 重新打开计划又回到"猜轴"，而屏上写着已经指定过')
assert(/String\(v\)\.trim\(\) !== ''[\s\S]{0,120}Number\.isFinite\(Number\(v\)\)/.test(script),
  '🔴 数值列识别必须把空串排除（`Number(\'\') === 0`）—— 否则一个全空的列会被当成数值列，'
  + '用户选到它之后图里全是 0')

/* 🆕 2026-11-05：预览弹窗的「推荐图型」。数据真存在的地方才谈得上"这份数据更像哪一档"。
   ① 推荐必须取服务端 `default_kind`（与运行时/出件同一个 `pick_kind`），⛔ 前端另算一套；
   ② 模板/用户钉的档只能说「已指定」，⛔ 冒充「推荐」；
   ③ 下拉里那一档要带文字标记（原生 `<option>` 塞不进 SVG，图标只能放外面）。 */
const pvRecKindSrc = (script.match(/const pvRecKind = computed\(\(\) => \{([\s\S]*?)\n\}\)/) || [])[1] || ''
const pvRecFromSrc = (script.match(/const pvRecFrom = computed\(\(\) => \{([\s\S]*?)\n\}\)/) || [])[1] || ''
assert(/return String\(ch\.default_kind\)/.test(pvRecKindSrc)
  && /ch\.options\[ch\.default_kind\]/.test(pvRecKindSrc),
  '🔴🔴 预览的推荐图型必须取服务端 `default_kind`、且那一档真的画得出来 —— '
  + '前端另算一套会与报告里的图漂开；推荐一张画不出的图比不说更误导')
assert(/ch\.default_from/.test(pvRecFromSrc)
  && /\{\{ pvRecFrom === 'pick' \? '推荐' : '已指定' \}\}/.test(tplBare),
  '🔴 模板/用户钉的那一档⛔ 冒充「推荐」—— 默认档来源不是 `pick` 时屏上必须说「已指定」，'
  + '否则用户会以为还有一个"更合适"的档没选')
assert(/\{\{ \(k\.key === pvRecKind && pvRecFrom === 'pick'\) \? ' · 推荐' : '' \}\}/.test(tplBare),
  '🔴 推荐那一档必须在下拉列表里带文字标记 —— 原生 `<option>` 塞不进 SVG，'
  + '只在下拉外面写「推荐」时，展开列表那一刻反而看不见是哪一档')

/* ── 收尾：⚠️ `console.log` + `process.exit` 在 `spawnSync` 管道下会截断尾部输出
   （`run_all.js` 第 24 条陷阱）⇒ 先 `stdout.write` 回调里再 exit。 */
const out = []
for (const m of ok) out.push('  ✓ ' + m)
for (const m of fail) out.push('  ❌ ' + m)
out.push('')
out.push(fail.length ? `❌ ${fail.length}/${ok.length + fail.length} 条不通过` : `全部 ${ok.length} 条通过`)
process.stdout.write(out.join('\n') + '\n', () => process.exit(fail.length ? 1 : 0))

/* ── 变异清单（`node checks/mutate.js checks/reports_struct_check.js --list`）──
   每条都对应上面一条判据；第 4 个元素是**应当变红**的那条断言里的区分串。 */
const MUTATIONS = [
  ['RM1 🔴 折叠组全展开（把"密度太大"这件事原样退回去）',
   'src/views/ReportsView.vue',
   [['const openGroups = ref({ binds: true, sched: false, struct: false, prompt: false })',
     'const openGroups = ref({ binds: true, sched: true, struct: true, prompt: true })']],
   '默认只展开 ①'],

  ['RM8 🔴 换模板时的复位漏掉 ④ 那组（`openGroups.prompt` 变 undefined ⇒ 静默打不开）',
   'src/views/ReportsView.vue',
   [['openGroups.value = { binds: true, sched: false, struct: false, prompt: false }',
     'openGroups.value = { binds: true, sched: false, struct: false }']],
   '复位的折叠状态'],

  ['RM9 🔴 写作要求不再只在「让模型写一段」时出现（每章都挂一个空输入框）',
   'src/components/ReportStructureGroup.vue',
   [['            <div v-if="sec.narrative" class="rpt-struct-hint">',
     '            <div class="rpt-struct-hint">']],
   '只在勾了「让模型写一段」时出现'],

  ['RM10 🔴🔴 写作要求填了但不送（`overrideOf` 丢 `narrative_hint` ⇒ 一个字节都不上路）',
   'src/views/ReportsView.vue',
   [['...(s.narrative_hint ? { narrative_hint: String(s.narrative_hint) } : {}),',
     '...(false ? { narrative_hint: String(s.narrative_hint) } : {}),']],
   '把 `narrative_hint` 带进 `spec_override`'],

  ['RM11 🔴🔴 红线改由前端写死（改了 `REDLINE`、屏上还是旧的，而屏上正是用户学习它的地方）',
   'src/views/ReportsView.vue',
   [['const d = await app.getReportNarrative()', "const d = { redline: '平台红线' }"]],
   '`GET /reports/narrative`'],

  ['RM12 🔴🔴 旧「文风提示词」的 `prompt_id` 被接回来（界面配了、跑起来没有，两处都不报错）',
   'src/views/ReportsView.vue',
   [["const promptsRedline = ref('')", "const promptsRedline = ref('')\nconst _stalePromptId = () => form.value.prompt_id"]],
   '⛔ 不许再有文风下拉'],


  ['RM2 🔴🔴 缺模块的模板改成隐藏（用户不知道为什么没有他要的那份）',
   'src/components/ReportTemplateRail.vue',
   [['          class="rpt-item" :class="{ sel: picked === t.id, off: !tplReady(t) }"\n',
     '          v-if="t.modules_ready" class="rpt-item" :class="{ sel: picked === t.id, off: !tplReady(t) }"\n']],
   '模板行⛔ 不能加 `v-if`'],

  ['RS4-1 🆕 左栏不再区分来源（自定义模板与出厂长得一样）',
   'src/components/ReportTemplateRail.vue',
   [['v-if="t.custom" class="rpt-item-badge mine"',
     'v-if="false" class="rpt-item-badge mine"']],
   '自定义模板在左栏要带来源角标'],

  ['RS4-2 🔴 结构坏掉的自定义模板又能选中了（点了之后每期都失败）',
   'src/views/ReportsView.vue',
   [['function tplReady(t) { return !!t && !!t.modules_ready && !t.error }',
     'function tplReady(t) { return !!t && !!t.modules_ready }']],
   '坏掉的自定义模板也必须算'],

  ['RS4-3 🔴🔴 计划行回到前端自己数键（屏幕写"跟随"、跑的却是 fork）',
   'src/components/ReportPlansTable.vue',
   [['{{ p.follows_template === false\n                    ? \'自定义（fork，不随模板变）\' : \'跟随模板\' }}',
     "{{ Object.keys(p.spec_override || {}).length ? '自定义' : '出厂' }}"]],
   '计划行必须读服务端的 `follows_template`'],

  ['RS4-6 🔴 计划页统计卡不再吃父屏那一份派生（屏上四个数与计划表各算各的）',
   'src/views/ReportsView.vue',
   [[':stats="planStats"', ':stats="{ total: plans.length, on: 0, off: 0, failed: 0 }"']],
   '统计卡要渲出来，且「上次失败」读 `planStats.failed`（经 `:stats` 传进去）'],

  ['RS4-4 🔴🔴 存进模板后不清本地覆盖（下一次保存顺手存成 fork）',
   'src/views/ReportsView.vue',
   [['    struct.value = null\n    wizSlotMeta.value = {}\n    await loadTemplates()',
     '    await loadTemplates()']],
   '存进模板后要清掉本地那份覆盖'],

  ['RS4-5 🔴 另存完仍停在出厂模板上（用户以为没存成功，再点一次）',
   'src/views/ReportsView.vue',
   [['    if (fresh) {\n      pickTemplate(fresh)\n      note.value = canPlan.value',
     '    if (fresh) {\n      void fresh\n      note.value = canPlan.value'],
    ['    if (fresh) {\n      pickTemplate(fresh)\n      note.value = `已另存为',
     '    if (fresh) {\n      void fresh\n      note.value = `已另存为']],
   '另存完要切到新的那一份'],

  ['RM3 🔴 操作列去掉 `@click.stop`（点「编辑 / 删除」顺手展开行）',
   'src/components/ReportPlansTable.vue',
   [['<td class="rpt-td-act" @click.stop>', '<td class="rpt-td-act">']],
   '操作列必须 `@click.stop`'],

  ['RM4 🔴🔴 表格里的删除按钮不再挂 `armed`（只剩文字变化，红底不见）',
   'src/components/ReportPlansTable.vue',
   [[':class="{ armed: armedDel === p.id }"', ':class="{}"']],
   '`:class` 里要有 `armed`'],

  ['RM5 🔴 武装态选择器只覆盖 `.rpt-actions`（表格里的按钮静默失去红底）',
   '../src/octoever/static/css/agent.css',
   /* ⚠️ 三行一起改：`.rpt-td-act .tk-btn.armed` 的末行结尾是 `{`（⛔ 不是逗号），
      分两处删会在选择器表里留下悬挂逗号 —— 一次换掉整段才留得下合法 CSS。 */
   [['.rpt-actions .tk-btn.armed:hover:not(:disabled),\n.rpt-td-act .tk-btn.armed,\n.rpt-td-act .tk-btn.armed:hover:not(:disabled){',
     '.rpt-actions .tk-btn.armed:hover:not(:disabled){']],
   '必须覆盖 `.rpt-td-act`'],

  ['RM6 🔴 向导搬回浮层（矮屏整个盖住左栏的模板列表）',
   'src/components/ReportWizard.vue',
   /* 拆壳第八块：`v-if` 已归父屏，这里守的是"不用遮罩浮层"那半边 —— 把 mask 类挂回 section
      就等于退回浮层形态（判据 `!tplSrc.includes('ext-sk-mask')` 当场红）。 */
   [['<section class="rpt-sec rpt-wiz">',
     '<section class="rpt-sec rpt-wiz ext-sk-mask">']],
   '不再用 `.ext-sk-mask`'],

  ['RM7 🔴 运行记录凭空加一列「耗时」（后端没这个字段 ⇒ 只能编）',
   'src/components/ReportRunsTable.vue',
   [['<th>时间</th><th>触发</th><th>模板 / 标题</th><th>状态</th><th>缺口</th><th>谁</th>',
     '<th>时间</th><th>触发</th><th>模板 / 标题</th><th>状态</th><th>耗时</th><th>缺口</th><th>谁</th>']],
   '不许有「耗时」列'],

  ['OUT1 🔴🔴 留空也照发两遍式开关（「跟随模板」被焊成 false，模板改了不跟）',
   'src/views/ReportsView.vue',
   [["if (struct.value && form.value.two_pass !== '')", 'if (struct.value)']],
   '留空时**不许下发**'],

  ['OUT5 🔴🔴 只改输出的计划顺手把 `sections` 也发下去（结构固化，模板以后变了不跟）',
   'src/views/ReportsView.vue',
   [['if (hasOut) ov.slot_outputs = Object.assign({}, outs)',
     'if (hasOut) { ov.sections = struct.value || []; ov.slot_outputs = Object.assign({}, outs) }']],
   '只改输出时要发顶层 `slot_outputs` 且**不带 `sections`**'],

  ['OUT6 🔴🔴 ① 行的输出下拉拿短名当键（同名槽位互相覆盖，且后端认不出槽位）',
   'src/components/ReportBindingsGroup.vue',
   [['setPlanSlotOutput(r.key, $event.target.value)',
     'setPlanSlotOutput(r.label, $event.target.value)']],
   '输出形式要能逐槽位选'],

  ['OUT7 🔴🔴 ① 行那颗下拉换了类名（`.rpt-outsel` 只剩模板/计划两个结构编辑器，出厂模板上又没入口了）',
   'src/components/ReportBindingsGroup.vue',
   [['<select :id="\'rb-out-\' + r.key" class="rpt-outsel"',
     '<select :id="\'rb-out-\' + r.key" class="rpt-outsel-row"']],
   '输出形式要能逐槽位选'],

  ['OUT8 🔴🔴 打开已存计划不读 `slot_outputs`（屏上显示"跟随模板"，用户再保存一次就把它抹掉）',
   'src/views/ReportsView.vue',
   [['const outs = _normOutputs((p.spec_override || {}).slot_outputs)',
     'const outs = _normOutputs({})']],
   '打开已存计划必须把 `slot_outputs` 读回①'],

  ['OUT9 🔴 计划级输出的初值改成 `null`（`planSlotOutput` 一取键就抛，整屏白）',
   'src/views/ReportsView.vue',
   [['const planOutputs = ref({})', 'const planOutputs = ref(null)']],
   '计划级输出必须是独立状态'],

  ['CHR1 🔴🔴 ① 行的图型下拉拿短名当键（同名槽位互相覆盖，且后端认不出槽位）',
   'src/components/ReportBindingsGroup.vue',
   [['setPlanSlotKindOf(r.key, $event.target.value)',
     'setPlanSlotKindOf(r.label, $event.target.value)']],
   '① 每一行要有**计划级图型**下拉'],

  ['CHR2 🔴🔴 只改图型的计划顺手把 `sections` 也发下去（结构固化，模板以后变了不跟）',
   'src/views/ReportsView.vue',
   [['if (hasChart) ov.slot_charts = Object.assign({}, charts)',
     'if (hasChart) { ov.sections = struct.value || []; ov.slot_charts = Object.assign({}, charts) }']],
   '只改图型时要发顶层'],

  ['CHR3 🔴🔴 早退只看输出、不看图型（只配图型的计划被当成"没改过"直接丢掉）',
   'src/views/ReportsView.vue',
   [['if (!struct.value && !hasOut && !hasChart && !hasDims && !hasDiag) return null',
     'if (!struct.value && !hasOut) return null']],
   '只改图型时要发顶层'],

  ['CHR4 🔴🔴 打开已存计划不读 `slot_charts`（屏上显示"跟随模板"，用户再保存一次就把它抹掉）',
   'src/views/ReportsView.vue',
   [['planCharts.value = _normCharts((p.spec_override || {}).slot_charts)',
     'planCharts.value = _normCharts({})']],
   '读回①的图型下拉'],

  ['DGF1 🔴🔴 跟随模板时不发顶层 `diagram_sections`（勾了示意图也永远不生效）',
   'src/views/ReportsView.vue',
   [['if (!struct.value && hasDiag) ov.diagram_sections = planDiagrams.value.slice()',
     'if (false) ov.diagram_sections = planDiagrams.value.slice()']],
   '只在跟随模板时'],

  ['DGF2 🔴🔴 早退不看示意图（只勾示意图的计划被当成"没改过"直接丢掉）',
   'src/views/ReportsView.vue',
   [['if (!struct.value && !hasOut && !hasChart && !hasDims && !hasDiag) return null',
     'if (!struct.value && !hasOut && !hasChart) return null']],
   '只勾示意图的计划不能被早退'],

  ['DGF3 🔴🔴 结构编辑器不再带 `diagram`（勾了、保存了、下一期报告没有图）',
   'src/views/ReportsView.vue',
   [['\n                      <input type="checkbox" v-model="sec.diagram" /> 可画一张示意图',
     '\n                      <input type="checkbox" v-model="sec.narrative" /> 可画一张示意图']],
   '两个编辑器都要有示意图勾选'],

  ['DGF4 🔴🔴 打开已存计划不读 `diagram_sections`（屏上没勾，再保存一次就抹掉）',
   'src/views/ReportsView.vue',
   [['planDiagrams.value = _normDiagramSections((p.spec_override || {}).diagram_sections)',
     'planDiagrams.value = _normDiagramSections([])']],
   '打开已存计划要读回'],

  ['DGF5 🔴🔴 预览里的示意图不再就地渲染（用户看到一段源码，导出件里是图）',
   'src/components/ReportPreviewPanel.vue',
   [['v-html="mmdHtml(sec.diagram)" v-mermaid>', 'v-html="mmdHtml(sec.diagram)">']],
   '就地画成图'],

  ['DGF6 🔴🔴 草稿不存示意图名单（去配一轮 SMTP 回来勾选全没了）',
   'src/views/ReportsView.vue',
   [['        diagrams: planDiagrams.value,\n', '']],
   '草稿键'],

  ['DGF7 🔴 预览容器保留 `pre-wrap`（mermaid 的文字按源码折行，图看着是坏的）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-prev-mmd{white-space:normal}', '.rpt-prev-mmd{white-space:pre-wrap}']],
   '预览容器要覆盖'],

  ['DGF8 🔴🔴 勾选区加回 `cur.editable` 门（出厂模板屏上一个勾都没有 —— 2026-11-04 的真实返工）',
   'src/components/ReportStructureGroup.vue',
   [['v-if="!struct && activeSections.length" class="rpt-diagpick"',
     'v-if="!struct && cur.editable && activeSections.length" class="rpt-diagpick"']],
   '「跟随模板」时也要能勾示意图'],

  ['OUT11 🔴🔴 生成不带计划 cron（每份没填期次的报告都写「未识别时间区间」）',
   'src/views/ReportsView.vue',
   [["      period: '',\n      cron: String(form.value.cron || ''),\n      /* 🆕 批 3d：统计区间",
     "      period: '',\n      /* 🆕 批 3d：统计区间"]],
   '交给服务端推期次'],

  ['OUT12 🆕🔴🔴 保存计划不带统计区间（填了也存不进，重开就空 —— 屏上不报错）',
   'src/views/ReportsView.vue',
   [['       PATCH 判"带没带"看 `model_fields_set` ⇒ 只在一头清空时另一头会留下旧值）。 */\n'
     + "    range_start: String(form.value.range_start || ''),\n"
     + "    range_end: String(form.value.range_end || ''),\n",
     '       PATCH 判"带没带"看 `model_fields_set` ⇒ 只在一头清空时另一头会留下旧值）。 */\n']],
   '保存计划必须带上统计区间'],

  ['OUT13 🆕🔴 生成不带统计区间（试出来是「上周」，存下去却是那一段）',
   'src/views/ReportsView.vue',
   [['      /* 🆕 批 3d：统计区间 —— 试出来的是**这份计划存下去之后**会得到的那份\n'
     + '         （标题与取数都按这一段），⛔ 不带它就会"试出来是上周、存下去是这一段"。 */\n'
     + "      range_start: String(form.value.range_start || ''),\n"
     + "      range_end: String(form.value.range_end || ''),\n",
     '      ']],
   '生成与预览也要带统计区间'],

  ['OUT14 🆕🔴🔴 统计区间又并回运行周期那张卡（一个"什么时候跑"、一个"取哪一段数"被读成一个设置的两段）',
   'src/components/ReportScheduleGroup.vue',
   [['           读成一个设置的两个字段 —— 配成"每周跑、却取上月数据"而屏上完全正常。 -->\n'
     + '      <div class="rpt-scard">',
     '           读成一个设置的两个字段 —— 配成"每周跑、却取上月数据"而屏上完全正常。 -->\n'
     + '      <div class="rpt-srow">']],
   '统计区间要另起一张卡'],

  ['OUT15 🆕🔴 屏上预览不再点名"区间对这些指标不生效"（用户以为数落在那一段里）',
   'src/components/ReportPreviewPanel.vue',
   [['    <div v-if="previewOut.range_unapplied && previewOut.range_unapplied.length" class="rpt-gaps">',
     '    <div v-if="false" class="rpt-gaps">']],
   '「统计区间对哪些指标不生效」必须两处都显示'],

  ['OUT16 🆕🔴 生成回执不再点名"区间对这些指标不生效"（试跑时配的区间静默失效）',
   'src/components/ReportGenerateReceipt.vue',
   [['            <div v-if="genOut.range_unapplied && genOut.range_unapplied.length" class="rpt-gaps">',
     '            <div v-if="false" class="rpt-gaps">']],
   '「统计区间对哪些指标不生效」必须两处都显示'],

  ['OUT10 🔴 提示又退回"没有分组维度"这种万金油（说不清缺哪一列，用户没法据此去补）',
   'src/views/ReportsView.vue',
   [["const need = KIND_DIM_NEEDS[kind] || '图要一列分类（按它分组）'",
     "const need = '分组维度'"]],
   '要说缺的是哪一列'],

  ['OUT17 🆕🔴 「只出表」的槽位照样提示"画不出图"（用户明明没要图 ⇒ 每行一条噪音）',
   'src/views/ReportsView.vue',
   [["if (!n || n !== 1 || !slotWillChart(key) || slotDimsOf(key).length) return ''",
     "if (!n || n !== 1 || slotDimsOf(key).length) return ''"]],
   '只出表'],

  ['DIM1 🆕🔴 分组维度不进覆盖的顶层 `slot_dims` ⇒ 选好的列保存后静默丢失',
   'src/views/ReportsView.vue',
   [['if (hasDims) ov.slot_dims = Object.assign({}, dims)', 'if (hasDims) ov.slot_dims = Object.assign({}, {})']],
   '分组维度要走顶层'],

  ['DIM2 🆕🔴 只配了分组维度的计划存不下（`overrideOf` 早退把它当成"没改过"）',
   'src/views/ReportsView.vue',
   [['if (!struct.value && !hasOut && !hasChart && !hasDims && !hasDiag) return null',
     'if (!struct.value && !hasOut && !hasChart && !hasDiag) return null']],
   '早退必须认全四种'],

  ['DIM3 🆕🔴 打开已存计划不读回 `slot_dims`（屏上"不分组"，再保存一次就抹掉）',
   'src/views/ReportsView.vue',
   [['  planDims.value = _normDims((p.spec_override || {}).slot_dims)',
     '  planDims.value = {}']],
   '计划级维度必须读回'],

  ['DIM4 🆕🔴 SQL 型指标也给分组列下拉（选了必 400：SQL 的分组写死在 SQL 里）',
   'src/views/ReportsView.vue',
   [["  if (String(m.source_kind || '').toLowerCase() === 'sql') return false",
     "  if (String(m.source_kind || '').toLowerCase() === '__never') return false"]],
   'SQL 型指标（维度 400）'],

  ['DIM5 🆕🔴 两个以上指标的槽位也给分组列下拉（那会变成"指标 × 维度"簇状图，不是对比图）',
   'src/views/ReportsView.vue',
   [['  return names.length === 1 ? metricLookup(names[0]) : null',
     '  return names.length ? metricLookup(names[0]) : null']],
   '恰好一个指标'],

  ['DIM6 🆕🔴 选了分组列不复验（选了跑不通的一列，屏上一路绿、生成时才炸）',
   'src/views/ReportsView.vue',
   [['  planDims.value = next\n  checkBound(key)', '  planDims.value = next']],
   '选了分组列要立刻复验'],

  ['COL1 🆕🔴 「画不出图」退回灰字（是**问题**不是提示；用户要求红色）',
   'src/components/ReportBindingsGroup.vue',
   [['<p v-if="chartHint(r.key)" class="rpt-hint rpt-hint-bad">',
     '<p v-if="chartHint(r.key)" class="rpt-hint">']],
   '警示色'],

  ['COL2 🆕🔴 `executed===false`（没跑起来）被当成"取到 0 行" ⇒ 空下拉配一句红字',
   'src/views/ReportsView.vue',
   [['  if (!data || data.executed === false) {', '  if (!data) {']],
   '真跑一次取数'],

  ['COL3 🆕🔴 落列映射时整块替换 `slot_charts` ⇒ 别的槽位已配的图静默抹掉',
   'src/views/ReportsView.vue',
   [['  planCharts.value = Object.assign({}, planCharts.value, { [key]: cfg })',
     '  planCharts.value = Object.assign({}, { [key]: cfg })']],
   '列映射'],

  ['COL4 🆕🔴 不拦"同一列既当分类又当数值" ⇒ 存下一份注定画不出来的配置',
   'src/views/ReportsView.vue',
   [['  if (x === y) return', '  if (false) return']],
   '同一列既当分类又当数值'],

  ['COL5 🆕🔴 选好列后提示不消失（图已经能画、红字还挂着 = 谎报）',
   'src/views/ReportsView.vue',
   [["  if (slotColPlanOf(key)) return ''", "  if (!slotColPlanOf(key)) return ''"]],
   '红字还挂着'],

  ['COL6 🆕🔴 「只出表」/已有分组列的槽位也出这套控件（用户没要图 ⇒ 噪音）',
   'src/views/ReportsView.vue',
   [['function colPickEligible(key) {\n  if (!slotWillChart(key)) return false',
     'function colPickEligible(key) {']],
   '只出表'],

  ['COL8 🆕🔴 取数失败后没有「再试一次」（错误态里只剩一句红字，得刷新整页）',
   'src/components/ReportBindingsGroup.vue',
   [['                      @click="fetchSlotSample(r.key)">再试一次</button>',
     '                              >再试一次</button>']],
   '再试一次'],

  ['COL7 🆕🔴 补图控件不独占一行（挤在「图型」旁边 ⇒ 看着像图型的附属开关）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-colpick{display:flex;flex-wrap:wrap;align-items:center;gap:var(--space-2);flex:1 1 100%;',
     '.rpt-colpick{display:flex;flex-wrap:wrap;align-items:center;gap:6px;']],
   '补图控件独占一行'],

  ['DIM7 🆕🔴 分组列下拉不独占一行（挤在「图型」旁边 ⇒ 看着像图型的附属开关）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-dimpick{display:flex;flex-wrap:wrap;align-items:center;gap:var(--space-2);flex:1 1 100%;',
     '.rpt-dimpick{display:flex;flex-wrap:wrap;align-items:center;gap:6px;']],
   '控件独占一行'],

  ['RB2 🔴🔴 点遮罩就关弹窗（PRD 明写"不关闭"：数字多，手一抖就把正在看的东西关了）',
   'src/components/ReportPreviewDialog.vue',
   [['<div v-if="pvCand" class="rpt-pv-mask" role="dialog" aria-modal="true"',
     '<div v-if="pvCand" class="rpt-pv-mask" @click.self="closePreview" role="dialog" aria-modal="true"']],
   '点遮罩⛔ 不关闭'],

  ['RB3 🔴🔴 图表 Tab 不再用服务端那份 option（弹窗的图与报告里的图会漂）',
   'src/components/ReportPreviewDialog.vue',
   [["import { mountOption } from '../lib/chart.js'",
     'const mountOption = (el) => { el.textContent = "" }']],
   '只能用**服务端给的** option'],

  ['RB4 🔴 向导里那档默认不再是「开启」（默认跟随模板 ⇒ 新报告跑的是单遍）',
   'src/components/ReportWizard.vue',
   [["const wizTwoPass = ref('1')", "const wizTwoPass = ref('')"]],
   '向导里那档默认必须是「开启」'],

  ['RX1 🔴 向导少了「兼容单遍」那档（存量模板没得选，只能硬开两遍式）',
   'src/components/ReportWizard.vue',
   [['          <label>\n            <input type="radio" name="wiz-2pass" value="0" v-model="wizTwoPass" />\n            兼容单遍（存量模板）\n          </label>\n', '']],
   '向导里必须有两遍式开关'],

  ['RX2 🔴🔴 向导里选了、写表单时写死（界面上「兼容单遍」，计划里却是两遍式）',
   'src/views/ReportsView.vue',
   [["form.value.two_pass = twoPass === '0' ? '0' : '1'", "form.value.two_pass = '1'"]],
   '向导那一步的选择必须真的落到'],

  ['RX2b 🔴🔴 子件知道了选择却**没交回父屏**（`apply` 里漏掉 `twoPass`）',
   'src/components/ReportWizard.vue',
   [["emit('apply', { out, twoPass: wizTwoPass.value })", "emit('apply', { out })"]],
   '向导那一步的选择必须真的落到'],

  ['RX3 🔴🔴 一个槽位都没绑也放行（整份缺数据的报告照样存、照样定时发信）',
   'src/views/ReportsView.vue',
   [["  const hasMetricSlot = struct.value.some(s => (s.slots || []).length > 0)\n  if (hasMetricSlot && !Object.keys(bindingsOf()).length) {\n    return '至少给一个槽位绑上指标 —— 现在一条都没绑，这份报告会整份缺数据'\n  }\n", '']],
   '结构里有指标槽位却一个都没绑'],

  ['RB5 🔴 未脱敏那句被删（留白 ⇒ 人以为这条路径处理过脱敏）',
   'src/components/ReportPreviewDialog.vue',
   [['未脱敏（这条路径直接取原始值；报告导出走的是另一条）', '']],
   '必须显式写「未脱敏」'],

  ['RD1 🔴🔴 点遮罩就关审计弹窗（PRD §6）',
   'src/components/ReportAuditDialog.vue',
   [['<div v-if="auditRow" class="rpt-aud-mask" role="dialog" aria-modal="true"',
     '<div v-if="auditRow" class="rpt-aud-mask" @click.self="closeAudit" role="dialog" aria-modal="true"']],
   '点遮罩⛔ 不关闭审计详情'],

  ['RD2 🔴🔴 叙述调用块里把「没读出来」渲染成「0 次调用」（替一次没做的检查背书）',
   'src/components/ReportAuditDialog.vue',
   [['<div v-if="audit.data.llm_calls_error" class="rpt-gaps">\n                <b>LLM 调用记录没读出来</b>：{{ audit.data.llm_calls_error }}\n              </div>\n              ',
     '']],
   '`llm_calls_error` 必须先判'],

  ['RD3 🔴🔴 审计弹窗里长出「保存」（全只读的承诺当场作废）',
   'src/components/ReportAuditDialog.vue',
   [['<button type="button" class="tk-btn" @click="closeAudit">关闭</button>',
     '<button type="button" class="tk-btn" @click="closeAudit">保存</button>']],
   '审计详情全只读'],

  ['RD4 🔴 五个 Tab 少一个（生效结构没入口 ⇒ 那一块数据永远没人看见）',
   'src/components/ReportAuditDialog.vue',
   [["{ key: 'spec', label: '生效结构' },", "{ key: 'raw', label: '原始数据' },"]],
   '这五 Tab'],

  ['RE1 🔴🔴 试跑改回 `overrideOf()`（起止时间静默失效 ⇒ 用户以为按这一段取的，其实全量）',
   'src/views/ReportsView.vue',
   [['// 🆕 批 E：「先试一次」也算"现在这一次"⇒ 起止时间生效；⛔ 存计划时不带它。\n      spec_override: previewOverride(),',
     '// 🆕 批 E：「先试一次」也算"现在这一次"⇒ 起止时间生效；⛔ 存计划时不带它。\n      spec_override: overrideOf(),']],
   '都要带起止时间'],

  ['RE2 🔴🔴 起止时间顺手写进保存路（定期报告每周取同一段数，标题却写"本周"）',
   'src/views/ReportsView.vue',
   [['      results: s.results,', '      results: s.results,\n      time_range: wizRange.value,']],
   '保存路（`overrideOf`）里⛔ 出现'],

  ['RE3 🔴🔴 勾选框改成挂 `@click`（与受控值打架，判据还容易焊成绿）',
   'src/components/ReportWizard.vue',
   [['@change="togglePick(c)"', '@click="togglePick(c)"']],
   '勾选框挂 `@change`'],

  ['RE4 🔴 跑不通的候选也能勾（勾了就进报告 ⇒ 一整槽位缺数据）',
   'src/components/ReportWizard.vue',
   [[':disabled="!c.preview.ok" :aria-label="\'把「\' + c.name + \'」加进这份报告\'"',
     ':aria-label="\'把「\' + c.name + \'」加进这份报告\'"']],
   '跑不通的候选**不许勾**'],

  ['RE5 🔴 零行不再单独说（渲染成"跑通" ⇒ 拿一次空结果当有数）',
   'src/components/ReportWizard.vue',
   [['<span class="rpt-st warn">零行</span>', '<span class="rpt-st ok">跑通</span>']],
   '明说「零行」'],

  ['RE6 🔴🔴 步骤块改回 `v-if`（候选表卸载重挂 ⇒ 滚到第 8 条被弹回顶部）',
   'src/components/ReportWizard.vue',
   [['<div v-show="wizStep === 3" class="rpt-wiz-panel">',
     '<div v-if="wizStep === 3" class="rpt-wiz-panel">']],
   '步骤块⛔ 用 `v-if`'],

  ['RE7 🔴 步骤条可以往前跳（跳过「确认指标」直接生成 ⇒ 一条没选也建报告）',
   'src/components/ReportWizard.vue',
   [['if (Number(k) < wizStep.value) wizStep.value = Number(k)',
     'if (Number(k) !== wizStep.value) wizStep.value = Number(k)']],
   '只许**往回**跳'],

  ['RE8 🔴 没选时间列也能填起止时间（日期没有列可落，取数静默全量）',
   'src/components/ReportWizard.vue',
   [[':disabled="!wiz.time_column" aria-label="起始日期"', 'aria-label="起始日期"']],
   '起止时间必须灰着'],

  ['RB6 🔴🔴 下载入口改用 `status` 反推（归档失败那次照样出按钮 ⇒ 点了 404）',
   'src/components/ReportRunsTable.vue',
   [['<a v-if="r.has_file" class="rpt-dl"', '<a v-if="r.status === \'ok\'" class="rpt-dl"']],
   '下载入口必须 `v-if="r.has_file"`'],

  ['RB7 🔴🔴 视图里自己拼下载路径（两处各拼一次，路由一改就是"点得动、404"）',
   'src/components/ReportRunsTable.vue',
   [[':href="app.reportRunFileUrl(r.id)" download',
     ':href="\'/api/v1/reports/runs/\' + r.id + \'/file\'" download']],
   '视图里再拼一份路径'],

  ['RB8 🔴🔴 下载链接漏 `@click.stop`（一点下载顺手开关审计详情）',
   'src/components/ReportRunsTable.vue',
   [['                   @click.stop>下载</a>', '                   >下载</a>']],
   '下载链接必须 `@click.stop`'],

  ['RB9 🔴 store 漏导出 `reportRunFileUrl`（模板拿到 `undefined`，点下载 404）',
   'src/stores/app.js',
   [['           reportRunFileUrl,\n', '']],
   '必须出现在 store 的返回对象里'],

  ['RB10 🔴 `runId` 不过 `encodeURIComponent`（带上 `/`、`?` 的 id 直接把路径改道）',
   'src/stores/app.js',
   [["return '/api/v1/reports/runs/' + encodeURIComponent(runId) + '/file'",
     "return '/api/v1/reports/runs/' + runId + '/file'"]],
   '`runId` 走 `encodeURIComponent`'],

  ['RB11 🔴 `.rpt-dl` 写死颜色（深色模式下与底色同一档 ⇒ 链接静默看不见）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-dl{color:var(--c-accent);', '.rpt-dl{color:#2b6cb0;']],
   '`.rpt-dl` 用 token 上色'],

  ['RP1 🔴🔴 「跑一次」先请求后展开（回执在展开行里 ⇒ 回来之前什么都没显示）',
   'src/views/ReportsView.vue',
   [['  openPlanId.value = p.id\n  try {', '  try {']],
   '必须先展开那一行'],

  ['RP2 🔴🔴 成败改看"请求报没报错"（`ok=false` 也是 200 ⇒ 失败被画成「已生成」）',
   'src/components/ReportPlansTable.vue',
   [['runOut.planId === p.id && !runOut.ok', 'runOut.planId === p.id && false']],
   '失败回执的判据必须是 `!runOut.ok`'],

  ['RP3 🔴 跑完不重读运行记录（用户以为没跑成，再点一次 ⇒ 同一分钟两份）',
   'src/views/ReportsView.vue',
   [['    runOut.value = { ...(out || {}), planId: p.id }\n    await loadRuns()',
     '    runOut.value = { ...(out || {}), planId: p.id }']],
   '跑完必须重读运行记录'],

  ['RT1 🔴🔴 触发词漏掉 `board`（看板转的报告在运行记录里显示英文）',
   'src/lib/report-text.js',
   [["return { schedule: '定时', manual: '手点', chat: '对话', board: '看板' }[t]",
     "return { schedule: '定时', manual: '手点', chat: '对话' }[t]"]],
   '触发词必须认得 `board`'],

  ['RT2 🔴 未知触发值没有兜底（后端加一档就吐出 `undefined`）',
   'src/lib/report-text.js',
   [["|| (t || '未知')", "|| (t || '')"]],
   '未知触发值要有兜底文案'],

  ['RT3 🔴🔴 「复制」另抄一份回填（两份迟早差一个键）',
   'src/views/ReportsView.vue',
   [['function copyPlan(p) {\n  editPlan(p)', 'function copyPlan(p) {\n  form.value = { ...p }']],
   '复制必须走**同一份**回填'],

  ['RT4 🔴🔴 「复制」落下 `editing`（点保存把原计划原地改掉）',
   'src/views/ReportsView.vue',
   [["function copyPlan(p) {\n  editPlan(p)\n  editing.value = ''", 'function copyPlan(p) {\n  editPlan(p)']],
   '`editing` 必须清空'],

  ['RT5 🔴🔴 「复制」一按就落库（多出一条已启用的计划，立刻按原周期发信）',
   'src/views/ReportsView.vue',
   [["  note.value = '已按这条计划填好一份新的（还没保存）—— 改完点「保存计划」。'",
     "  note.value = '已按这条计划填好一份新的（还没保存）—— 改完点「保存计划」。'\n  save()"]],
   '复制⛔ 落库'],

  ['RT6 🔴 收件人不去重（同一人加两次 ⇒ 发两遍信）',
   'src/views/ReportsView.vue',
   [['add.forEach(w => { if (!merged.includes(w)) merged.push(w) })',
     'add.forEach(w => { merged.push(w) })']],
   '收件人必须去重'],

  ['RT7 🔴🔴 收件人的真值挪进草稿（chip 与保存读的是两份）',
   'src/views/ReportsView.vue',
   [["form.value.recipients = merged.join(', ')", "rcptDraft.value = merged.join(', ')"]],
   '真值只有 `form.value.recipients` 一份'],

  ['RT8 🔴 收件人只能靠失焦收（打完直接点保存，刚打的那个人就丢了）',
   'src/views/ReportsView.vue',
   [["if (e.key === 'Enter' || e.key === ','", "if (e.key === ','"]],
   '回车要能当场收一颗'],

  ['RT9 🔴 试跑回执丢 `download`（点一下是导航不是存盘）',
   'src/components/ReportGenerateReceipt.vue',
   [['<a class="tk-btn" :href="app.reportRunFileUrl(genOut.run_id)" download',
     '<a class="tk-btn" :href="app.reportRunFileUrl(genOut.run_id)"']],
   '试跑回执要能**当场下载这一份**'],

  ['RT10 🔴 回执的「去文件屏预览」指错屏（点了落在对话屏）',
   'src/components/ReportGenerateReceipt.vue',
   [["@click=\"app.activeTab = 'files'\"", "@click=\"app.activeTab = 'chat'\""]],
   '回执要有一个直接去「文件」屏的入口'],

  ['RP4 🔴🔴 回执不带 `planId`（模板那两处判据恒假 ⇒ 点了像没反应）',
   'src/views/ReportsView.vue',
   [['runOut.value = { ...(out || {}), planId: p.id }', 'runOut.value = { ...(out || {}) }']],
   '两处回执**都要带'],

  ['RV1 🔴 弹窗标题退化成一个裸名称（人分不清这是预览还是编辑器）',
   'src/components/ReportPreviewDialog.vue',
   [['<b class="rpt-pv-name">指标预览｜{{ pvCand.name }}</b>',
     '<b class="rpt-pv-name">{{ pvCand.name }}</b>']],
   '标题必须是「指标预览｜'],

  ['RV2 🔴🔴 跑不通的横幅反过来只在跑得通时显示（默认那一页看着像"这条没问题"）',
   'src/components/ReportPreviewDialog.vue',
   [['<div v-if="!pvCand.preview.ok" class="rpt-pv-alert">',
     '<div v-if="pvCand.preview.ok" class="rpt-pv-alert">']],
   '跑不通的横幅必须'],

  ['RV3 🔴 跑不通就偷换默认 Tab（口径说明那页被跳过 ⇒ 规格 M1 作废）',
   'src/views/ReportsView.vue',
   [["  pvTab.value = 'def'\n  pvKind.value = (c.preview && c.preview.chart && c.preview.chart.default_kind) || 'bar'",
     "  pvTab.value = c.preview.ok ? 'def' : 'rows'\n  pvKind.value = (c.preview && c.preview.chart && c.preview.chart.default_kind) || 'bar'"]],
   '默认 Tab 必须是第一个'],

  ['RV4 🔴 口径说明少了「统计粒度」（规格 M2 的两行之一）',
   'src/components/ReportPreviewDialog.vue',
   [['<span class="tk-dim">统计粒度</span><span>{{ pvGrain }}</span>',
     '<span class="tk-dim">粒度</span><span>{{ pvGrain }}</span>']],
   '「统计粒度 / 时间窗口」两行'],

  ['RV5 🔴🔴 时间窗口把向导里填的起止日期写上去（这次试跑根本没按它取数）',
   'src/views/ReportsView.vue',
   [["    : '未按时间过滤（这条口径没有时间列）'",
     "    : (wiz.value.start ? (wiz.value.start + ' ~ ' + wiz.value.end) : '未按时间过滤（这条口径没有时间列）')"]],
   '时间窗口⛔ 掺入'],

  ['RV6 🔴 「复制 SQL」按钮被改成关弹窗（规格 M3 的操作没了，且判据只看文案会漏）',
   'src/components/ReportPreviewDialog.vue',
   [['<button type="button" class="tk-btn" @click="copyPvSql">复制 SQL</button>',
     '<button type="button" class="tk-btn" @click="closePreview">复制 SQL</button>']],
   '要有「复制 SQL」'],

  ['RV7 🔴 图表类型下拉少「表格视图」（落单的图表看不了明细）',
   'src/views/ReportsView.vue',
   [["  { key: 'table', label: '表格视图' },\n", '']],
   '四档：柱状图 / 折线图 / 饼图 / 表格视图'],

  ['RV8 🔴🔴 换图表类型时前端自己重建 option（弹窗的图与报告里的图会漂）',
   'src/views/ReportsView.vue',
   [['  if (ch.options && ch.options[pvKind.value]) return ch.options[pvKind.value]',
     '  if (ch.options) return { ...ch.option, type: pvKind.value }']],
   '只能换用**服务端算好的**那一份'],

  ['RV9 🔴🔴 预览弹窗里直接落库（规格红线 3：向导最终确认才写）',
   'src/views/ReportsView.vue',
   [['  if (!wizSel.value.includes(pvCand.value.id)) wizSel.value.push(pvCand.value.id)',
     '  if (!wizSel.value.includes(pvCand.value.id)) wizSel.value.push(pvCand.value.id)\n  confirmWizard()']],
   '只改内存 `wizSel`'],

  ['RV11 🆕🔴 预览里选的图型不记回候选（看着能换，确认后仍按默认档生成）',
   'src/views/ReportsView.vue',
   [['  pvKind.value = k\n  _rememberPvKind()', '  pvKind.value = k']],
   '预览里选的图型要记回候选'],

  ['RV14 🆕🔴 预览不认输出形式（只出图仍画表 ⇒ 预览与出件是两回事）',
   'src/components/ReportPreviewPanel.vue',
   [["!(b.output === 'chart' && b.chart_key)", "true"]],
   '预览里「只出图」的槽位不能再画表'],

  ['RV13 🆕🔴「跟随模板」写死成 both（把跟随焊成"两边都要"，基础模板改了不跟）',
   'src/views/ReportsView.vue',
   [["  if (value === '__inherit') delete obj.output", "  if (value === '__inherit') obj.output = 'both'"]],
   '「跟随模板」必须删掉 output 键'],

  ['RV12 🆕🔴「跟随模板」写成空对象（覆盖掉继承的图型 ⇒ 槽位静默不出图）',
   'src/views/ReportsView.vue',
   [["  if (value === '__inherit') return null", "  if (value === '__inherit') return {}"]],
   '「跟随模板」必须删掉 chart 键'],

  ['RFT1 🆕🔴 导出格式只摆 docx / pdf（后端支持 pptx / md / png，用户只能改代码）',
   'src/views/ReportsView.vue',
   [["{ key: 'pptx', label: 'PPT（.pptx）' }", "{ key: 'docx', label: 'PPT（.pptx）' }"],
    ["{ key: 'md', label: 'Markdown（.md）' }", "{ key: 'pdf', label: 'Markdown（.md）' }"]],
   '导出格式要摆全 docx / pdf / pptx / md / png'],

  ['RFT2 🆕🔴 所有格式都能选（公文版式/封面会静默丢失，而屏上看不出来）',
   'src/views/ReportsView.vue',
   [["return key === 'pdf' || form.value.cover !== '1'", "return true"]],
   'docx 恒可选；pdf 要通用版式；pptx/md/png 还要无封面'],

  ['RFT3 🆕🔴 保存计划不带格式（用户选的 PDF 存进去就没了）',
   'src/views/ReportsView.vue',
   [["format: String(form.value.format || ''),", "format: '',"]],
   '保存计划必须把格式送出去'],

  ['RFT4 🆕🔴「先试一次」不跟计划格式（试出来 docx、每期发的是 PDF）',
   'src/views/ReportsView.vue',
   [["format: expTouched.value ? expFmt.value : String(form.value.format || ''),",
     "format: expTouched.value ? expFmt.value : '',"]],
   '必须试出这份计划会得到的文件'],

  ['RFT5 🆕🔴 打开已存计划不回填格式（每次都显示"跟随模板"）',
   'src/views/ReportsView.vue',
   [["format: typeof p.format === 'string' ? p.format : '',", "format: '',"]],
   '打开已存计划要把格式回填'],

  ['RFT6 🆕🔴 计划卡片不写格式（"跟随"与显式 PDF 在屏上没区别）',
   'src/components/ReportPlansTable.vue',
   [["{{ p.format || '跟随模板' }}", "{{ '跟随模板' }}"]],
   '计划卡片要写明格式'],

  ['RV10 🔴 跑不通横幅写死浅色底（深色主题下与弹窗体同一档 ⇒ 横幅静默消失）',
   '../src/octoever/static/css/agent.css',
   [['  background:var(--c-warning-light);flex-shrink:0}',
     '  background:#fff7e6;flex-shrink:0}']],
   '横幅上色只走 token'],

  ['RW1 🔴🔴 状态一律写成「已落库」（界面说它在库里，确认时却会新建一条同名指标）',
   'src/components/ReportWizard.vue',
   [["{{ c.metric_id ? '已落库' : '待确认' }}", "{{ '已落库' }}"]],
   '状态必须两档'],

  /* 🆕 2026-11-01：锚点收窄到那句**只在这里**出现的定长说明（图例里也有「待确认」三个字，
     整块换掉会因"图例还在"而红错断言）。 */
  ['RW2 🔴🔴 表头那段「🟡 只活在内存、确认才写库」被删（人把勾选当成保存）',
   'src/components/ReportWizard.vue',
   [['        勾选<b>只改内存</b>，向导最后那一下「确认」才写入语义资产库。\n', '']],
   '表头上方必须写明'],

  /* ── 🆕 2026-11-01 向导优化（用户：「用指标向导配计划 这个打开的编辑页面是不是也要优化下」）──
     每条新判据各配一条红色变异。 */
  ['WI1 🔴 步进条退回「看什么」（条上是 1/2/3/4、正文是 ①~⑤ ⇒ 两套编号）',
   'src/components/ReportWizard.vue',
   [["{ key: 1, label: '①② 看什么' },", "{ key: 1, label: '看什么' },"]],
   '步进条标签必须带该步包含的题号'],

  ['WI2 🔴 第 4 步又叫回「生成」（它只铺结构，既不建计划也不出文件）',
   'src/components/ReportWizard.vue',
   [["{ key: 4, label: '确认并铺结构' },", "{ key: 4, label: '生成' },"]],
   '第 4 步⛔ 叫「生成」'],

  ['WI3 🔴 步骤块不再包卡（长表单与右栏底色糊成一片）',
   'src/components/ReportWizard.vue',
   [['<div v-show="wizStep === 3" class="rpt-wiz-panel">', '<div v-show="wizStep === 3">']],
   '四步各包在一张卡里'],

  ['WI4 🔴 第 3 步入场留白（正文什么都不渲染，人不知道这一步要干什么）',
   'src/components/ReportWizard.vue',
   [['<div v-if="wizState === \'idle\' && !wizOut" class="rpt-wiz-empty">',
     '<div v-if="false" class="rpt-wiz-empty">']],
   '第 3 步空态'],

  ['WI5 🔴 页脚那颗「生成候选」一直在（与空态那颗同时出现，两颗一样的按钮）',
   'src/components/ReportWizard.vue',
   [['<button v-if="wizStep === 3 && (wizOut || wizState === \'error\')"',
     '<button v-if="wizStep === 3"']],
   '两颗「生成候选'],

  ['WI6 🔴 页脚不吸底（候选一多，步骤/确认按钮滚到屏外）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-wiz-foot{position:sticky;bottom:0;z-index:2;', '.rpt-wiz-foot{z-index:2;']],
   '向导页脚必须吸底'],

  ['WI7 🔴 口径 / 维度又各占一列（表被撑宽到横向滚）',
   'src/components/ReportWizard.vue',
   [['<span class="rpt-wiz-metak">口径</span>', '<span>口径</span>']],
   '口径 / 维度降为指标单元格里的两行'],

  ['WI8 🔴 候选表 `min-width` 退回 760px（右栏必然横向滚，「详情」在屏外）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-wiz-tbl{min-width:0;font-size:12px}', '.rpt-wiz-tbl{min-width:760px;font-size:12px}']],
   '候选表 `min-width` 必须撤成 0'],

  ['WI9 🔴 逐行重复的说明上提的那条图例被删（行里也没有解释，勾选框为什么灰着没人知道）',
   'src/components/ReportWizard.vue',
   [["        <span class=\"rpt-wiz-leg\">\n"
     + "          勾选框<b>灰着</b> = 跑不通（原因看「试跑」列）；<b>待确认</b>的在确认时新建为指标（分组「报告向导」）再绑槽位。\n"
     + "        </span>\n", '']],
   '逐行重复的说明上提成表头下方一条图例'],

  ['WI10 🔴 定长说明又挂回每一行（20 条候选重复 20 遍，差异被淹掉）',
   'src/components/ReportWizard.vue',
   [['<div class="rpt-hint">{{ c.definition }}</div>',
     '<div class="rpt-hint">{{ c.definition }}</div>\n                      <div class="tk-dim">指标库里已有 ⇒ 确认时<b>直接绑定</b>，不新建。</div>'
     + '                      <div class="tk-dim">指标库里已有 ⇒ 确认时<b>直接绑定</b>，不新建。</div>']],
   '候选行内⛔ 逐行重复'],

  ['WI11 🔴 向导里又冒出图标（用户：「不要有什么icon」）',
   'src/components/ReportWizard.vue',
   [['      <button type="button" class="tk-btn primary rpt-wiz-run" @click="runWizard">\n'
     + '        生成候选\n',
     '      <button type="button" class="tk-btn primary rpt-wiz-run" @click="runWizard">\n'
     + '        <span aria-hidden="true" v-html="Icons.sparkle"></span> 生成候选\n']],
   '向导屏里⛔ 出现图标'],

  ['WI12 🔴 正文又限了 `max-width`（右半边空一片，用户：「文字没有左右写满」）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-wiz-empty>p{margin:0;font-size:12px;line-height:1.75}',
     '.rpt-wiz-empty>p{margin:0;font-size:12px;line-height:1.75;max-width:56ch}']],
   '向导正文⛔ 限 `max-width`'],

  ['WI13 🔴 屏上文案又漏出 Markdown 星号（`**…**` 会原样画出来）',
   'src/components/ReportWizard.vue',
   [['先选「按哪个时间列」，否则起止时间无处可落。', '先选**按哪个时间列**，否则起止时间无处可落。']],
   '向导屏文案⛔ 漏出 Markdown 星号'],

  ['WI14 🔴 模板卡说明又限了 `max-width`（每行提前折行，右端空一片）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-tpl-desc{font-size:var(--rpt-fs-lede);line-height:1.75;color:var(--rp-ink-3);\n'
     + '  margin:8px 0 0}',
     '.rpt-tpl-desc{font-size:var(--rpt-fs-lede);line-height:1.75;color:var(--rp-ink-3);\n'
     + '  margin:8px 0 0;max-width:88ch}']],
   '模板卡说明⛔ 限 `max-width`'],


  ['RA1 🔴 标题不带 plan_id（定期报告出问题，答不出是哪条计划跑的）',
   'src/components/ReportAuditDialog.vue',
   [['<span v-if="audHead.plan_id" class="rpt-chip">计划 #',
     '<span v-if="false" class="rpt-chip">计划 #']],
   'A1：标题要带 plan_id'],

  ['RA2 🔴🔴 证据读不出来时把四个数画成 0（等于说"每个槽位都失败了"）',
   'src/components/ReportAuditDialog.vue',
   [['<span>{{ audStats.okSlots }} 个槽位</span>', '<span>0 个槽位</span>']],
   '证据没读出来时那四个数**没有分母**'],

  ['RA3 🔴🔴「没写叙述」被画成「已核对，没有可疑数字」',
   'src/components/ReportAuditDialog.vue',
   [["note: '这次没写叙述或没留下调用记录 ⇒ 核对没有执行'",
     "note: '已逐章核对，没有可疑数字'"]],
   '合规清单的「叙述数值核对」必须三态'],

  ['RA4 🔴 产物不能就地下载（只给运行记录 id，人得自己去文件屏翻）',
   'src/components/ReportAuditDialog.vue',
   [["<a v-if=\"audit.data.has_file\" class=\"tk-btn\"\n                 :href=\"app.reportRunFileUrl(audHead.id)\" download>下载本次 docx</a>",
     "<span class=\"tk-btn\">下载本次 docx</span>"]],
   '产物要能**当场下载**这一次的 docx'],

  ['RA5 🔴🔴 审计详情里冒出一个可编辑输入框（报告已发出，这里改什么都晚了）',
   'src/components/ReportAuditDialog.vue',
   [['<div class="rpt-aud-body">', '<div class="rpt-aud-body"><input v-model="form.name" />']],
   '审计详情**全部只读**'],

  ['RA6 🔴 spec 复制另写一份剪贴板实现（非安全上下文静默失败）',
   'src/components/ReportAuditDialog.vue',
   [['audCopied.value = await writeClipboard(specText.value)',
     "audCopied.value = navigator.clipboard ? 'ok' : 'fail'"]],
   'spec 快照要能复制，且走**同一份** `writeClipboard`'],

  ['RZ1 🔴🔴 不碰导出配置也把版式/格式发出去（official 模板被静默降级成 plain）',
   'src/views/ReportsView.vue',
   [["layout: expTouched.value ? expLayout.value : '',",
     'layout: expLayout.value,']],
   '没碰过导出配置 ⇒ **版式**必须是空串'],

  ['RZ2 🔴 自动目录不再灰（点上去以为能出目录，拿到的文件里没有）',
   'src/components/ReportExportDialog.vue',
   [['<input type="checkbox" checked disabled /> 自动目录',
     '<input type="checkbox" checked /> 自动目录']],
   '自动目录必须灰着并写明原因'],

  ['RZ3 🔴🔴 预览不看数据区间开关（预览上有、导出的 docx 里没有）',
   'src/views/ReportsView.vue',
   [["      include_data_range: expRange.value,\n      /* 🆕 批 C③", "      /* 🆕 批 C③"]],
   '预览也要看**同一个**数据区间开关'],

  ['RZ4 🔴🔴 确认导出另发一个请求（第二份载荷，迟早与「先试一次」漂开）',
   'src/views/ReportsView.vue',
   [['  expTouched.value = true\n  await runNow()',
     '  expTouched.value = true\n  await app.reportGenerate({ report_id: cur.value.id })']],
   '确认导出必须走 `runNow()` 那一份载荷'],

  ['RZ5 🔴 导出配置弹窗写死白底（深色主题下白块）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-exp{width:min(860px,96vw);height:min(640px,92vh);display:flex;flex-direction:column;\n  background:var(--c-surface)',
     '.rpt-exp{width:min(860px,96vw);height:min(640px,92vh);display:flex;flex-direction:column;\n  background:#fff']],
   '导出配置弹窗底色只走 token'],

  ['RZ6 🔴 告警策略控件不生效（选「仅页面」仍写进文档）',
   'src/views/ReportsView.vue',
   [["warnings_in_doc: expWarnDoc.value === '1',", 'warnings_in_doc: true,']],
   '数据区间 / 告警策略 / 出具单位三个键必须真的发出去'],

  ['RZ7 🔴 导出弹窗不再由 `expOpen` 开（挂上就显示 ⇒ 进报告屏先弹出配置框）',
   'src/views/ReportsView.vue',
   [['<ReportExportDialog v-if="expOpen"', '<ReportExportDialog v-if="true"']],
   '导出配置弹窗：由 `expOpen` 开'],

  ['RZ8 🔴 导出弹窗的 Teleport 改了目标（挂回滚动容器里 ⇒ 浮层被裁）',
   'src/components/ReportExportDialog.vue',
   [['<Teleport to="body">', '<Teleport to="#app">']],
   '弹窗必须 Teleport 到 body'],

  ['RY1 🔴🔴 普通「预览」直接绑函数（事件对象当参数 ⇒ 每次看数都调一次模型）',
   'src/components/ReportActionsBar.vue',
   [['@click="previewNow(false)">', '@click="previewNow">']],
   '普通「预览」必须 `previewNow(false)`'],

  ['RY2 🔴🔴「连叙述一起预览」被改成普通预览（那个入口永远跑不出数值核对）',
   'src/components/ReportPreviewPanel.vue',
   [['@click="previewNow(true)"', '@click="previewNow(false)"']],
   '没跑」那一态要给一个**当场跑一次**的入口'],

  ['RY3 🔴 章内告警不再显示可疑数字（只剩一个全局条 ⇒ 人不知道该看哪一章）',
   'src/components/ReportPreviewPanel.vue',
   [['本章叙述里有数字在数据里找不到出处：{{ previewWarnOf(sec.heading) }}',
     '本章叙述里有数字在数据里找不到出处']],
   '告警要**行内**贴在那一章'],

  ['RY4 🔴 章内告警写死浅色底（深色主题下与卡面同一档 ⇒ 静默消失）',
   '../src/octoever/static/css/agent.css',
   [['  font-size:11px;line-height:1.75;color:var(--c-warning-text);\n  background:var(--c-warning-light)}\n.rpt-prev-narr{',
     '  font-size:11px;line-height:1.75;color:var(--c-warning-text);\n  background:#fff7e6}\n.rpt-prev-narr{']],
   '章内告警上色只走 token'],

  ['RW3 🔴 待确认说明条写死浅色底（深色主题下说明条与卡面同一档 ⇒ 静默消失）',
   '../src/octoever/static/css/agent.css',
   [['  background:var(--c-warning-light)}\n.rpt-wiz-picknote b{font-weight:600}',
     '  background:#fff7e6}\n.rpt-wiz-picknote b{font-weight:600}']],
   '待确认说明条上色只走 token'],

  ['RC1 🔴🔴 预览不传 compare（后端算了、屏上永远没有）',
   'src/views/ReportsView.vue',
   [['                      compare: s.compare || null })',
     '                      compare: null })']],
   'compare` **透传**'],

  ['RC2 🔴 上期为 0 也直接算百分比（渲染成 NaN%）',
   'src/components/ReportPreviewPanel.vue',
   [['<span v-if="b.compare.delta === null">上期为 0，不计算变化率</span>',
     '<span v-if="false">上期为 0，不计算变化率</span>']],
   '第三态'],

  ['RC3 🔴 那一行不写列名（读者不知道比的是哪一列）',
   'src/components/ReportPreviewPanel.vue',
   [['上期对比 ·「{{ b.compare.column }}」：',
     '上期对比：']],
   '比的是哪一列'],

  ['RC4 🔴 对比行的底改成卡片底（深色下与卡同色 ⇒ 静默消失）',
   '../src/octoever/static/css/agent.css',
   /* ⚠️ 锚点里的字色 2026-11-07 由 `--c-text-2`（**全仓从未定义过**，那条声明一直是失效的）
      改成 `--c-text-secondary`。本变异的判据是**底色**（`red` 写的是 `--c-bg`），
      换字色只是跟着源码走 —— ⛔ 别顺手把这个变异删了。 */
   [['.rpt-prev-cmp {\n  margin: 2px 0 8px;\n  padding: 4px 8px;\n  font-size: 12px;\n  color: var(--c-text-secondary);\n  background: var(--c-bg);',
     '.rpt-prev-cmp {\n  margin: 2px 0 8px;\n  padding: 4px 8px;\n  font-size: 12px;\n  color: var(--c-text-secondary);\n  background: var(--c-surface);']],
   '`--c-bg`'],

  /* ── 🆕 批 A ── */
  ['RA1 🔴 药丸只写名字（版本 / 责任人小字静默消失）',
   'src/components/ReportBindingsGroup.vue',
   [['<span v-if="metricMeta(n)" class="rpt-chip-meta">{{ metricMeta(n) }}</span>',
     '<span class="rpt-chip-meta"></span>']],
   '药丸的「版本 · 责任人」必须读**已加载的**'],

  ['RA2 🔴 没有口径也画「口径：」（把"字典里没有"说成"口径是空的"）',
   'src/components/ReportBindingsGroup.vue',
   [['<p v-if="_bindingDefs(r.key).length" class="rpt-bind-def">',
     '<p class="rpt-bind-def">']],
   '口径一行只在**查到 ≥1 条**时才渲染'],

  ['RA3 🔴🔴 「上次失败」把 partial 一起数进来（有缺口 ≠ 整份没出来）',
   'src/views/ReportsView.vue',
   [["failed: list.filter(p => p.last_status === 'failed').length",
     "failed: list.filter(p => p.last_status && p.last_status !== 'ok').length"]],
   '「上次失败」只数 `failed`'],

  ['RA4 🔴 摘要里留空也上红灯（留空是合法结果，不是在报错）',
   'src/views/ReportsView.vue',
   [["  if (structErr.value) return { text, warn: '模板结构待修（在 ③）', tone: 'bad' }",
     "  if (structErr.value) return { text, warn: '模板结构待修（在 ③）', tone: 'warn' }"]],
   '摘要的灯只给「结构不合法」与「没填周期」'],

  ['RA5 🔴 统计卡底写死浅色（深色模式下与卡面同档 ⇒ 卡静默消失）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-stat{display:flex;flex-direction:column;gap:1px;padding:var(--space-3) var(--space-4);\n  background:var(--c-surface);',
     '.rpt-stat{display:flex;flex-direction:column;gap:1px;padding:var(--space-3) var(--space-4);\n  background:#ffffff;']],
   '统计卡上色只走 token'],

  ['RA6 🔴🔴 辅栏里塞一个输入框（同一个值两处能改，两处迟早漂）',
   'src/components/ReportAside.vue',
   [['<dl class="rpt-sum">', '<input class="rpt-in" /><dl class="rpt-sum">']],
   '辅栏**只读**'],

  ['RA7 🔴🔴 新建计划时前端自己推「下次运行」（服务端还没算过）',
   'src/views/ReportsView.vue',
   [["  return cron ? '保存后按「' + cron + '」由服务端计算' : '设置周期后由服务端计算'",
     "  return '周一 09:00'"]],
   '「下次运行」⛔ 在前端推 cron'],

  ['RA8 🔴 窄屏把辅栏藏掉（那四块正是"一眼要看的"）',
   '../src/octoever/static/css/agent.css',
   [['  .rpt-editor-cols{grid-template-columns:minmax(0,1fr)}\n  .rpt-aside{position:static}',
     '  .rpt-editor-cols{grid-template-columns:minmax(0,1fr)}\n  .rpt-aside{display:none}']],
   '≤1280 辅栏要折到表单**下面**'],

  ['RA9 🔴 底部操作条去掉不透明底（下面的输入框透上来）',
   '../src/octoever/static/css/agent.css',
   [['  padding:var(--space-3) var(--space-5);background:var(--c-surface);',
     '  padding:var(--space-3) var(--space-5);']],
   '底部操作条是**一张卡**'],

  /* ── 🆕 批 B2：指标候选面板 ── */
  ['RB6 🔴🔴 候选行改成 @click（input 先 blur 把草稿落成名字，点选丢失）',
   'src/components/ReportMetricPicker.vue',
   [['@mousedown.prevent="choosePick(m)" @mouseenter="pickIndex = i">',
     '@click="choosePick(m)" @mouseenter="pickIndex = i">']],
   '候选行必须 `@mousedown.prevent`'],

  ['RB7 🔴🔴 面板不再跟着滚动重算（滚一下它就"留在原地"）',
   'src/views/ReportsView.vue',
   [["    window.addEventListener('scroll', placePicker, true)\n    window.addEventListener('resize', placePicker)",
     "    window.addEventListener('resize', placePicker)"]],
   '滚动 / 缩放必须**重算位置**'],

  ['RB8 🔴 下方空间不够也不翻上去（底部的候选永远点不到）',
   'src/views/ReportsView.vue',
   [['const up = below < 200 && r.top > below', 'const up = false']],
   '翻到输入框**上面**'],

  ['RB9 🔴 面板改回 absolute（被滚动容器裁掉）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-pick{position:fixed;', '.rpt-pick{position:absolute;']],
   '候选面板必须 `position:fixed`'],

  ['RB10 🔴 高亮改成透明（键盘选 = 盲选）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-pick-row.on{background:var(--c-accent-light)}', '.rpt-pick-row.on{background:transparent}']],
   '共用同一档高亮'],

  ['PB1 🔴🔴 开面板就预高亮第一行（看着像"只有这个可选"）',
   'src/views/ReportsView.vue',
   [['const pickIndex = ref(-1)          // 键盘高亮的那一条；`-1` = 没有',
     'const pickIndex = ref(0)']],
   '一条都不许预高亮'],

  ['PB2 🔴🔴 空草稿回车兜底绑第一条（什么都没挑就落一颗指标）',
   'src/views/ReportsView.vue',
   [['if (picked >= 0 && opts[picked]) choosePick(opts[picked])',
     'choosePick(opts[picked] || opts[0])']],
   '回车也**只绑用户真选中的那条**'],

  ['PB3 🔴 草稿框去掉 @click（关掉后再点一下纹丝不动）',
   'src/components/ReportBindingsGroup.vue',
   [['                   @focus="openPicker(r.key, $event.target)"\n'
     + '                   @click="openPicker(r.key, $event.target)"',
     '                   @focus="openPicker(r.key, $event.target)"']],
   '草稿框要**单独**挂 `@click`'],

  ['DG1 🔴🔴 组序退回"出现顺序"（注册表插一条模板就静默换组序）',
   'src/views/ReportsView.vue',
   [['  const rankOf = (n) => (n === MY_GROUP ? -1 : (domainRank.value[n] ?? 1e6))',
     '  const rankOf = () => 0']],
   '组序走服务端 `domains`'],

  ['DG1b 🆕🔴 「我的模板」掉回最后一组（模板一多就要滚过所有行业组才找得到自己的）',
   'src/views/ReportsView.vue',
   [['  const rankOf = (n) => (n === MY_GROUP ? -1 : (domainRank.value[n] ?? 1e6))',
     '  const rankOf = (n) => (n === MY_GROUP ? Infinity : (domainRank.value[n] ?? 1e6))']],
   '「我的模板」**永远第一组**'],

  ['DG2 🔴 服务端 `domains` 不接（分组顺序又回到界面自己猜）',
   'src/views/ReportsView.vue',
   [['    tplDomains.value = Array.isArray(tplOut.domains) ? tplOut.domains : []',
     '    tplDomains.value = []']],
   '先分组再渲染'],

  ['DG3 🔴 组名放大到与模板名同档（分组变成两套标题抢主次）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-group-name{min-width:0;font-size:var(--rpt-fs-group);font-weight:600;color:inherit;',
     '.rpt-group-name{min-width:0;font-size:var(--rpt-fs-item);font-weight:700;color:var(--rp-ink);']],
   '组名 **11.5px/600**'],

  /* ── 🆕 个人模板 + 左栏默认折叠（2026-10-31）── */
  ['GRP1 🔴🔴 私有模板按基础模板的域落组（「我攒的那几份」埋进行业组）',
   'src/views/ReportsView.vue',
   [["  if (t.custom && t.visibility === 'private' && t.mine) return MY_GROUP",
     '  if (false) return MY_GROUP']],
   '自己的私有模板一律进「我的模板」'],

  ['GRP2 🔴🔴 组头调成右栏那个 `toggleGroup`（左栏点了纹丝不动）',
   'src/components/ReportTemplateRail.vue',
   [['@click="toggleRailGroup(grp.domain)">', '@click="toggleGroup(grp.domain)">']],
   '左栏组头必须是**折叠开关**'],

  ['GRP3 🔴 搜索时不再展开（搜到了却看见组头下面一片空白）',
   'src/views/ReportsView.vue',
   [['  if (tplQuery.value.trim()) return true', '  if (false) return true']],
   '折叠的默认规则'],

  ['GRP4 🔴🔴 store 不转发 `domains`（组序静默退回"出现顺序"）',
   'src/stores/app.js',
   [['      domains: Array.isArray(d.domains) ? d.domains : [],', '      domains: [],']],
   '原样转发'],

  ['GRP5 🔴 「个人」角标与「自定义」同色（两个灰药丸并排 = 一个标签）',
   '../src/octoever/static/css/agent.css',
   [[".rpt-item-badge.priv{color:var(--c-accent);background:var(--c-accent-light);",
     ".rpt-item-badge.priv{color:var(--c-text-muted);background:var(--c-accent-light);"]],
   '「个人」角标'],

  ['GRP12 🆕 自定义角标退回"只描边不填底"（列表里像一行备注，看不出这份是自己的）',
   '../src/octoever/static/css/agent.css',
   [[".rpt-item-badge.mine{color:var(--rp-primary);background:var(--rp-primary-100);",
     ".rpt-item-badge.mine{color:var(--rp-primary);"]],
   '自定义角标改成**实底药丸**'],

  ['GRP6 🔴🔴 写入口退回只给管理员（普通用户建了却改不了）',
   'src/views/ReportsView.vue',
   [['<div v-if="canEditTpl" class="rpt-tplacts">', '<div v-if="canPlan" class="rpt-tplacts">']],
   '判据是 `canEditTpl`'],

  ['GRP7 🔴 另存又挂回 `canPlan`（普通用户找不到"自建"入口）',
   'src/views/ReportsView.vue',
   [['<div v-if="!cur.editable" class="rpt-tplcard-foot">',
     '<div v-if="canPlan && !cur.editable" class="rpt-tplcard-foot">']],
   '必须对所有登录用户开放'],

  ['GRP8 🔴 「设为空间模板」不给管理员门（普通用户点了 403）',
   'src/views/ReportsView.vue',
   [["v-if=\"canPlan && cur.visibility === 'private'\"",
     "v-if=\"cur.visibility === 'private'\""]],
   '「设为空间模板」'],

  /* ── 🆕 左栏比例重做（2026-10-31 第二轮）── */
  ['GRP9 🔴🔴 组头又变回一条有底有边的横条（左栏被撑成两层结构）',
   '../src/octoever/static/css/agent.css',
   [['  margin:6px 0 0;padding:0 4px;background:none;',
     '  margin:6px 0 0;padding:0 4px;background:var(--c-surface-alt);']],
   '组头是一行**小字标签**'],

  ['GRP10 🔴 卡片区又缩进并画引导线（一张卡里再套一层）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-group-body{display:flex;flex-direction:column;gap:var(--space-2);margin:2px 0 0;padding:0}',
     '.rpt-group-body{display:flex;flex-direction:column;gap:var(--space-2);'
     + 'margin:2px 0 0 7px;padding-left:9px;border-left:1px solid var(--c-border-light)}']],
   '卡片区**不缩进、无引导线**'],

  ['GRP11 🔴 元信息放大回 16px（与 13.5px 标题抢同一档）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-item-meta{font-size:11px;line-height:1.4;',
     '.rpt-item-meta{font-size:16px;line-height:1.4;']],
   '模板元信息（docx · 版本 · 章数）**11px**'],

  /* ── 🆕 批 V1：外观收口 ── */
  ['RU1 🔴 tab 退回"色块按钮"（切换视图被画成三个动作）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-tab.on{color:var(--rp-primary);font-weight:700}',
     '.rpt-tab.on{color:var(--c-text);background:var(--c-surface-alt);font-weight:600}']],
   '页内 tab 用**下划线**'],

  ['RU2 🔴 折叠组掉阴影（一屏三块内容糊成一片）',
   '../src/octoever/static/css/agent.css',
   [['  overflow:hidden;background:var(--c-surface);box-shadow:var(--shadow-card);\n  transition:box-shadow .25s ease}',
     '  overflow:hidden;background:var(--c-surface);\n  transition:box-shadow .25s ease}']],
   '折叠组是一张**卡**'],

  ['RU3 🔴 槽位行不再随"有没有绑"换描边（空着的和绑好的长得一样）',
   'src/components/ReportBindingsGroup.vue',
   [[':class="{ filled: _bindingNames(r.key).length,', ':class="{ filled: false,']],
   '空槽位虚线、绑上了实线'],

  ['RU4 🔴 统计数字缩回脚注大小（一屏最重要的四个数看不见）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-stat b{font-size:22px', '.rpt-stat b{font-size:17px']],
   '统计卡的数字是**这一屏最大的字**'],

  ['RU5 🔴 表头写死浅色（深色主题下一条白带）',
   '../src/octoever/static/css/agent.css',
   [['  background:var(--c-surface-alt);border-bottom:1px solid var(--c-border);\n  white-space:nowrap}',
     '  background:#fafcfe;border-bottom:1px solid var(--c-border);\n  white-space:nowrap}']],
   '表头底色只走 `--c-surface-alt`'],

  ['RU6 🔴 展开行与 hover 同一档底（分不清哪行被点开了）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-tr.open td{background:var(--c-accent-light)}',
     '.rpt-tr.open td{background:var(--c-surface-alt)}']],
   '展开中的那行'],

  ['RU7 🔴 右栏退回"一块合并"（模板结构卡丢掉卡面 = 两张卡又粘成一段）',
   'src/components/ReportAside.vue',
   [['    <div class="rpt-aside-card">\n      <div class="rpt-aside-head">\n        <span class="rpt-aside-title">模板结构</span>',
     '    <div>\n      <div class="rpt-aside-head">\n        <span class="rpt-aside-title">模板结构</span>']],
   '右栏是**两张卡**'],

  ['SG3 🔴 右栏退回写死 336px（编辑卡占 3/4，芯片被折成两三行）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-editor-cols{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);',
     '.rpt-editor-cols{display:grid;grid-template-columns:minmax(0,1fr) 336px;']],
   '编辑卡占 **2/3**'],

  ['SG4 🔴 序号又回到组头（一份信息两套编号，还占掉图标的位置）',
   'src/components/ReportBindingsGroup.vue',
   [['      <span class="rpt-gicon gi-binds" :class="bindsState" aria-hidden="true" v-html="Icons.crosshair"></span>',
     '              <span class="rpt-gnum">①</span><span class="rpt-gicon gi-binds" :class="bindsState" aria-hidden="true" v-html="Icons.crosshair"></span>']],
   '序号'],

  ['SG2 🔴 ④ 组头没有图标（四张卡长得一样，扫屏只能读字）',
   'src/views/ReportsView.vue',
   [['              <span class="rpt-gicon gi-prompt" :class="promptState" aria-hidden="true" v-html="Icons.report"></span>\n', '']],
   '组头图标'],

  ['SG1 🔴 ④ 组的一句话说明被折回 `<details>`（只有一句还要点开，等于没有）',
   'src/views/ReportsView.vue',
   [['              <p class="rpt-gdesc">三档文风，只决定措辞的粗细，不改数字与结论；\n                平台红线每次自动附加在最后（见下方只读块）。</p>\n',
     '              <details class="rpt-note"><summary>说明</summary><p>只决定措辞的粗细。</p></details>\n']],
   '一句说明'],

  ['SR33 🔴 空章节不写「无需指标」（槽位行空着，像数据没加载出来）',
   'src/components/ReportAside.vue',
   [['\n              <span v-if="!s.slots.length" class="rpt-oslot none">无需指标 · 文字章节</span>', '']],
   '空章节要写明'],

  ['SR30 🔴 槽位芯片全画成已绑定（没绑的也转绿，人以为数据都齐了）',
   'src/components/ReportAside.vue',
   [["class=\"rpt-oslot\" :class=\"{ bound: isSlotBound(s.heading, label) }\"",
     "class=\"rpt-oslot\" :class=\"{ bound: true }\""]],
   '绑上指标的芯片'],

  ['SR31 🔴 模板结构卡不再逐章（只剩"N 章"一行，结构卡答不了"有哪些章"）',
   'src/components/ReportAside.vue',
   [['<li v-for="(s, i) in activeSections" :key="\'ch\' + i" class="rpt-oitem">',
     '<li v-for="(s, i) in []" :key="\'ch\' + i" class="rpt-oitem">']],
   '模板结构卡要**逐章**列出'],

  ['SR32 🔴 配置摘要卡删掉「产物」行（生成什么、归档在哪，右栏不再说）',
   'src/components/ReportAside.vue',
   [['        <div class="rpt-sumrow"><dt>产物</dt>\n          <dd>{{ cur.format || \'docx\' }} · 归档至「文件」屏</dd></div>\n', '']],
   '要有**模板 / 指标 / 周期 / 产物 / 文风**五行'],

  ['RU8 🔴 左栏掉卡底（列表直接铺在屏面上）',
   '../src/octoever/static/css/agent.css',
   [['  padding:0;background:var(--c-surface);\n  border:1px solid var(--rp-line);border-radius:10px;',
     '  padding:0;\n  border:1px solid var(--rp-line);border-radius:10px;']],
   '左栏是一张卡'],

  /* ── 🆕 批 C：运行记录「缺口」列 ── */
  ['RU9 🔴🔴 缺口列改用 `=== null` 判"不知道"（老后端 `undefined` 整列谎报「无」）',
   'src/components/ReportRunsTable.vue',
   [["typeof r.gap_count !== 'number'", "r.gap_count === null"]],
   '缺口」列必须按 `typeof r.gap_count !== "number"`'],

  ['RU10 🔴 非零缺口写死琥珀（深色主题下与底同档 ⇒ 数字看不见）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-gap-n{font-weight:600;color:var(--c-warning-text)}',
     '.rpt-gap-n{font-weight:600;color:#92610a}']],
   '非零缺口走 warning 那一对 token'],

  ['RU12 🔴 按钮缩回 30px（主操作与旁边的小链接一样高）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-view .tk-btn{height:34px', '.rpt-view .tk-btn{height:30px']],
   '按钮 34px'],

  ['RK1 🔴🔴 「失败时通知」恒发成 `true`（用户关掉了，下一期照发）',
   'src/views/ReportsView.vue',
   [['notify_on_failure: form.value.notify_on_failure !== false,',
     'notify_on_failure: true,']],
   '载荷与回填都用 `!== false`'],

  ['RK2 🔴 勾选框绑错了字段（界面上有这颗勾，拨它什么都不会发生）',
   'src/components/ReportScheduleGroup.vue',
   [['<input id="rpt-notify" type="checkbox" v-model="form.notify_on_failure" />',
     '<input id="rpt-notify" type="checkbox" v-model="form.tone" />']],
   '② 组里必须有「失败时通知」勾选'],

  ['RJ1 🔴🔴 「标准」档存成了字面量 `"标准"`（库里从此两种一样的东西）',
   'src/views/ReportsView.vue',
   [["{ key: '', label: '标准', desc: '按模板出厂措辞' }",
     "{ key: '标准', label: '标准', desc: '按模板出厂措辞' }"]],
   '三档绑 `form.tone` 且「标准」的键是**空串**'],

  ['RJ2 🔴 选中的那一档只剩描边（底色不动 ⇒ 与未选中几乎一样）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-tone.on{border-color:var(--c-accent);background:var(--c-accent-light);\n  box-shadow:inset 0 0 0 1px var(--c-accent)}',
     '.rpt-tone.on{border-color:var(--c-accent)}']],
   '选中的那一档必须**描边 + 底色**两处都变'],

  ['RJ3 🔴🔴 保存载荷漏掉 `tone`（点了「简明」存下去是标准，且不报错）',
   'src/views/ReportsView.vue',
   [["    tone: String(form.value.tone || ''),\n    /* 🆕 批 C②",
     "    /* 🆕 批 C②"]],
   '`tone` 三处都送'],

  ['RJ4 🆕🔴 选中那张卡的 ✓ 没了（只剩描边 + 浅底，三张卡的差别又退回"要仔细看"）',
   '../src/octoever/static/css/agent.css',
   [["content:'✓'", "content:''"]],
   '选中那一张必须**内描边 + 右上角 ✓**'],

  ['GI2 🆕🔴 ① / ③ 的图标被换回原来的那两枚（用户点名的"换成不一样的"没做，而屏上一切正常）',
   'src/components/ReportBindingsGroup.vue',
   [['<span class="rpt-gicon gi-binds" :class="bindsState" aria-hidden="true" v-html="Icons.crosshair"></span>',
     '<span class="rpt-gicon gi-binds" :class="bindsState" aria-hidden="true" v-html="Icons.nodes"></span>']],
   '① 与 ③ 的图标必须是**两枚新字形**'],

  ['DF1 🆕🔴🔴 草稿重建又漏 `two_pass`（刷新后「撰写方式」下拉没有匹配项 = 空白，'
   + '保存与生成都不报错 —— 这就是用户报的那个症状）',
   'src/views/ReportsView.vue',
   [["    two_pass: (f.two_pass === '1' || f.two_pass === '0') ? f.two_pass : '',\n", '']],
   '三处 `form` 重建'],

  ['GI1 🆕🔴 四组图标又变成同一种色（扫屏退回读标题，用户要的区分没了）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-gicon.gi-struct{--gi:var(--c-warning)}',
     '.rpt-gicon.gi-struct{--gi:var(--c-accent)}']],
   '四组方块的**底**必须是四种不同色'],

  ['GI3 🆕🔴 `.gi-*` 里又写回了 `color`（线条重新变成"每组一种颜色"，用户三次点名的'
   + '「svg 线条不需要颜色」被做没了；底仍有四色，所以"四种不同色"那条照样绿）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-gicon.gi-prompt{--gi:var(--c-danger)}',
     '.rpt-gicon.gi-prompt{--gi:var(--c-danger);color:var(--c-danger)}']],
   '别写 `color`'],

  ['GI4 🆕🔴 完成态又把底刷上了（②③④ 一进屏就是 done ⇒ 四块身份底被整排刷成同一种绿；'
   + '用户正是这么看到「③ 模板结构 / ④ 叙述文风 颜色一样」的，而药丸还在、屏上不报错）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-gicon.warn{background:color-mix(in srgb, var(--c-warning) 55%, transparent)}',
     '.rpt-gicon.done{background:color-mix(in srgb, var(--c-success) 30%, transparent)}\n'
       + '.rpt-gicon.warn{background:color-mix(in srgb, var(--c-warning) 55%, transparent)}']],
   '完成态一个字都不许动方块'],

  ['RU14 🔴🔴 「计划 / 运行记录」两页不再自己滚（行数一多被裁掉，且屏上没有滚动条）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-view > .rpt-sec{flex:1;min-height:0;overflow-y:auto;padding:16px 22px 18px}',
     '.rpt-view > .rpt-sec{flex:1;min-height:0;padding:16px 22px 18px}']],
   '两页是 `.rpt-view` 的直接子级，必须自己滚'],

  ['RU13 🔴 进屏不选中第一份（右栏留白，整屏像没做完）',
   'src/views/ReportsView.vue',
   [['if (!picked.value && templates.value.length) {', 'if (false) {']],
   '进屏默认选中第一份可用模板'],

  /* ── 🆕 2026-10-30：尺度与页头（对齐用户提的五条观感）── */
  ['RF1 🔴 页头把「说明」折叠塞回来（首屏又变回"网页"）',
   'src/views/ReportsView.vue',
   [['    <div class="rpt-tabs">',
     '    <details class="rpt-note"><summary>说明</summary><p>产物落在「文件」屏。</p></details>\n    <div class="rpt-tabs">']],
   '页头⛔ 再出现「说明」折叠'],

  ['RF2 🔴 左栏模板行又抬回大卡（整栏比右栏正文还重）',
   '../src/octoever/static/css/agent.css',
   [['padding:9px 11px 9px 13px;min-height:0;', 'padding:14px 12px;min-height:64px;']],
   '按原型 `tpl` 收一档'],

  ['RF3 🔴 模板标题退回 15px（比左栏行名还小，看不出在看哪份）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-tpl-title{font-family:"Noto Serif SC","Songti SC",Georgia,serif;\n  font-size:var(--rpt-fs-kpi);font-weight:700',
     '.rpt-tpl-title{font-size:15px;font-weight:700']],
   '模板标题要**明显大于左栏模板行的字**'],

  ['RF4 🔴🔴 底部操作条丢掉 `.rpt-actions-bar`（不再 sticky/不透明，滚起来按钮跟着走）',
   'src/components/ReportActionsBar.vue',
   [['<div class="rpt-actions rpt-actions-bar">', '<div class="rpt-actions">']],
   '底部操作条要**横跨整个右栏**'],

  ['RF5 🔴 模板行改成每行一圈描边（左栏变成「卡套卡」，层级糊）',
   '../src/octoever/static/css/agent.css',
   [['  background:var(--c-surface);border:1px solid transparent;\n  border-radius:8px;',
     '  background:var(--c-surface);border:1px solid var(--c-border);\n  border-radius:8px;']],
   '透明描边'],

  ['RF6 🔴 行尾进入箭头常显（六行各挂一个 `›`，读起来像六级菜单）',
   '../src/octoever/static/css/agent.css',
   [['color:var(--rp-ink-4);opacity:0;transform:translateX(-2px);',
     'color:var(--rp-ink-4);opacity:.7;transform:none;']],
   '悬停才浮现'],

  ['RG1 🔴🔴 「指标没绑满」被当成阻断项（右栏亮红灯 + 主按钮禁用 ⇒ 拿故障吓人）',
   'src/views/ReportsView.vue',
   [["    key: 'binds', name: '绑定指标', block: false,",
     "    key: 'binds', name: '绑定指标', block: true,"]],
   '「能不能保存」只由'],

  ['RG2 🆕🔴 卡片底部又把底栏那句抄一遍（同一句话一屏出现两次）',
   'src/components/ReportAside.vue',
   [['        <div class="rpt-railnext-val">{{ asideNext }}</div>',
     '        <div class="rpt-railnext-val">{{ asideNext }}</div>\n'
     + '        <div class="rpt-railwarn">{{ precheck.warn }}</div>']],
   '卡片底部⛔ 再抄一遍底栏'],

  ['RI1 🔴 「可用 / 缺模块」两档又加回筛选行（用户已明确删掉）',
   'src/components/ReportTemplateRail.vue',
   [['<span v-if="tplState === \'ok\'" class="rpt-filter on">全部<b>{{ visibleTemplates.length }}</b></span>',
     '<span v-if="tplState === \'ok\'" class="rpt-filter on">全部<b>{{ visibleTemplates.length }}</b></span>\n'
     + '              <button type="button" class="rpt-filter">可用</button>\n'
     + '              <button type="button" class="rpt-filter">缺模块</button>']],
   '筛选行只剩「全部」计数'],

  ['RI2 🔴 界面文案里塞回表情图标（状态又靠 emoji 表达）',
   'src/components/ReportBindingsGroup.vue',
   [['<p class="rpt-gdesc">槽位决定这份报告在本空间里取哪些数。',
     '<p class="rpt-gdesc">⚠️ 槽位决定这份报告在本空间里取哪些数。']],
   '界面文案里⛔ 再出现表情图标'],

  ['RI3 🔴 保存按钮退回"只挡结构"（周期没填也让人点，等 400 再反推）',
   'src/components/ReportActionsBar.vue',
   [[':disabled="saving || checkBlocked"', ':disabled="saving || !!structErr"']],
   '保存按钮在**阻断时直接禁用**'],

  /* ── 🆕 第五轮：绑定槽位 = 清单项 ── */
  ['RQ1 🔴 槽位退回「标签 + 输入框」的表单行（把"挑指标"说成"填字段"）',
   'src/components/ReportBindingsGroup.vue',
   [['<div class="rpt-bind-head">',
     '<label :for="\'rb-\' + r.key">{{ r.heading }} · {{ r.label }}</label>\n                  <div class="rpt-bind-head">']],
   '槽位是**清单项**'],

  ['RQ2 🔴 空槽位占位语退回工程口径（要用户先学会「逗号分隔」）',
   'src/components/ReportBindingsGroup.vue',
   [["'未绑定 —— 点击选择指标'", "'指标名或 id；多个用逗号分隔'"]],
   '空槽位的占位语要**直接给动作**'],

  ['RQ3 🔴🔴 把「写 0」那一档做回组头（把「没取到」说成「就是 0」）',
   'src/components/ReportBindingsGroup.vue',
   [['不会当成 0。</p>',
     '不会当成 0。</p>\n              <div class="rpt-policy" role="radiogroup" aria-label="没绑上的槽位在报告里怎么写">'
     + '<span class="rpt-policy-q">没绑上的槽位，报告里</span><span class="rpt-seg">'
     + '<button type="button" class="rpt-seg-btn on" role="radio" aria-checked="true">标「缺数据」</button>'
     + '<button type="button" class="rpt-seg-btn" role="radio" aria-checked="false" disabled>写 0</button>'
     + '</span></div>']],
   '只有一档真能选'],

  ['RQ3b 🔴 说明句丢掉「不会当成 0」（读者只剩「标缺数据」，不知道 0 从哪来）',
   'src/components/ReportBindingsGroup.vue',
   [['，不会当成 0。', '。']],
   '留空槽位那句是**说明**不是错误'],

  ['RQ4 🔴 状态点「没核对」与「认不出」同色（拿没做的检查当结论）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-bind-dot.unchecked,.rpt-bind-dot.checking{background:var(--c-warning)}',
     '.rpt-bind-dot.unchecked,.rpt-bind-dot.checking{background:var(--c-danger)}']],
   '状态点三档三色'],

  /* ── 🆕 第六轮：右栏定位 ── */
  ['RN1 🔴 未通过的行不可点（知道"还差周期"，却不知道去哪儿填）',
   'src/components/ReportAside.vue',
   [['@click="jumpIf(\'binds\', allBound)"', '@click="void 0"']],
   '右栏未通过的行**整行可点**'],

  ['RN2 🔴 通过的行也可点（一行可点却没反应，比不可点更像坏了）',
   'src/components/ReportAside.vue',
   [[':tabindex="allBound ? null : 0"', ':tabindex="0"']],
   '通过的行**不可点**'],

  ['RN3 🔴 跳过去的亮圈不灭（一直亮着，下一次点击就看不出是哪一组）',
   'src/views/ReportsView.vue',
   [["flashTimer = setTimeout(() => { flashKey.value = '' }, 1600)",
     "flashTimer = setTimeout(() => { flashKey.value = g }, 1600)"]],
   '跳过去必须**亮一下再灭**'],

  /* ── 🆕 第六轮：草稿作用域 ── */
  ['RO1 🔴🔴 草稿键退回不分身份（换空间登录看到上一个空间填的东西）',
   'src/views/ReportsView.vue',
   [["'octoever.report-draft.v2.' + DRAFT_SCOPE", "'octoever.report-draft.v2'"]],
   '草稿键必须带**空间 + 用户**'],

  ['RO2 🔴 v1 旧键只读不迁（升级后昨天填的还在，但永远不回填、也不会被清掉）',
   'src/views/ReportsView.vue',
   [["            localStorage.setItem(DRAFT_KEY, old)\n            localStorage.removeItem(DRAFT_LEGACY_KEY)\n            raw = old",
     "            raw = old"]],
   'v1 旧键**认一次就迁走**'],

  /* ── 🆕 第六轮：草稿只记改过的东西 ── */
  ['RH1 🔴 去掉"首次落地前不写"那半条闸门（300ms 定时器在加载回来前就落一份半成品）',
   'src/views/ReportsView.vue',
   [["if (!picked.value || !draftReady) return", "if (!picked.value) return"]],
   '草稿只在与落地态不同时才写（首屏加载完之前一律不写）'],

  ['RH2 🔴🔴 去掉与落地态的比对（每次开屏都落一份默认值草稿 ⇒ 下次进来谎报"已恢复上次没保存的填写"）',
   'src/views/ReportsView.vue',
   [["    if (draftSig() === draftBase) return\n", ""]],
   '不比基线就是"每次开屏都落一份默认值草稿"'],

  ['RH3 🔴 首屏落地后不记基线（`draftReady` 永远为假 ⇒ 草稿功能整个死掉，而屏上一句不说）',
   'src/views/ReportsView.vue',
   [["  // 首屏落地（含恢复出来的那份草稿）= 基线；此后的改动才算\"没保存的填写\"\n  draftMarkClean()\n", ""]],
   '基线的建立点是**首屏 `loadAll()` 回来之后**'],

  ['RH4 🔴 换模板 / 打开另一条计划不废旧草稿（上一份的填写被恢复进新的这一份）',
   'src/views/ReportsView.vue',
   [["  // 换模板 = 上一份的草稿作废（存着的那份属于别的模板/计划，留着重进会张冠李戴）\n  draftClear()\n  draftMarkClean()",
     "  draftMarkClean()"]],
   '换模板 / 打开另一条计划要作废旧草稿'],

  /* ── 🆕 第二十轮：底部操作条（状态药丸 + 三颗带图标的键）── */
  ['AB1 🆕🔴 底栏药丸的图标不跟状态走（红底配绿勾，两处各说各的）',
   'src/components/ReportActionsBar.vue',
   [['v-html="precheck.tone === \'ok\' ? Icons.check : Icons.alert"', 'v-html="Icons.info"']],
   '图标必须由 `precheck.tone` 驱动'],

  ['AB4 🆕🔴 底栏药丸退回两档（黄档并进红档：「选不选」被说成「故障」）',
   'src/components/ReportActionsBar.vue',
   [[":class=\"precheck.tone\"", ':class="{ bad: precheck.tone === \'bad\' }"']],
   '三档颜色由 `precheck.tone` 决定'],

  ['AB5 🆕🔴 绿档丢底（成功态与默认灰底同档，人看不出"现在就能存"）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-precheck.ok{background:var(--c-success-light);\n  border-color:color-mix(in srgb, var(--c-success) 28%, transparent);\n  color:var(--c-success-text)}',
     '.rpt-precheck.ok{}']],
   '绿 = success-light'],

  ['AB6 🆕🔴 保存回执丢掉「下次运行」（只说"已保存"，答不了"什么时候跑"）',
   'src/views/ReportsView.vue',
   [["if (res && res.next_fire_at) note.value += '，下次运行 ' + res.next_fire_at", "if (false) note.value += ''"]],
   '保存后的提示要带「下次运行'],

  ['AB2 🆕🔴 预览键改回纯文字（在按钮组里像一句标签，用户以为点不动）',
   'src/components/ReportActionsBar.vue',
   [['<button class="tk-btn" :disabled="running || previewing"',
     '<button class="tk-btn rpt-btn-text" :disabled="running || previewing"']],
   '把某颗做成"纯文字"'],

  ['AB3 🆕🔴 预览键丢掉图标（三颗里只有它没字形，看着不像同一组）',
   'src/components/ReportActionsBar.vue',
   [['<span v-html="Icons.doc"></span> {{ previewing', '{{ previewing']],
   '各带一枚图标'],

  /* ── 🆕 第十轮：② 组平铺卡（周期芯片 / 时刻 / 下次运行 / 定位）── */
  ['RL1 🔴 右栏点「运行周期」只滚到组、不点亮那一张卡（三张卡横在那里，人还得自己找）',
   'src/views/ReportsView.vue',
   [["  if (JUMP_ROW[key]) {\n    jumpRow.value = JUMP_ROW[key]\n    clearTimeout(jumpRowTimer)\n    jumpRowTimer = setTimeout(() => { jumpRow.value = '' }, 1600)\n  }\n", ""]],
   '点亮那一张卡'],

  ['RL2 🔴 周期芯片自己存状态（不平铺 = 不反解 cron：屏上选的与发出去的不是同一件事）',
   'src/components/ReportScheduleGroup.vue',
   [['@click="pickPeriod(p.key)"', '@click="schedPeriod = p.key"']],
   '选中态由 `schedPeriod` 从 `form.cron` **反解**驱动'],

  ['RL3 🔴 自定义周期时时刻下拉仍可点（改了它不生效，人以为改成功了）',
   'src/components/ReportScheduleGroup.vue',
   [[' :disabled="schedPeriod === \'custom\'"', '']],
   '自定义周期时必须禁用'],

  ['RL4 🔴 时刻下拉丢掉"当前 cron 里那个时刻"（编辑 19:30 的计划时下拉里没有当前值）',
   'src/views/ReportsView.vue',
   [["  if (schedParsed.value.time) set.add(schedParsed.value.time)\n", ""]],
   '当前 cron 里的那个时刻'],

  ['RL5 🔴 中栏「下次运行」在改过周期后仍报服务端那个旧时间（报的是一个不会发生的时间）',
   'src/views/ReportsView.vue',
   [["  if (p && cron === String(p.cron || '').trim()) return nextFireText(p)",
     "  if (p) return nextFireText(p)"]],
   '改了周期还照原样显示'],

  ['RL6 🔴 右栏「下次运行」另写一份口径（中栏说保存后重算、右栏还在报旧时间）',
   'src/views/ReportsView.vue',
   [['  return schedNextText.value\n', "  return String(form.value.cron || '').trim() || '设置运行周期后自动运行'\n"]],
   '同一份口径'],

  /* ── 🆕 第八轮：组标题完成度 ── */
  ['RR1 🔴 摘要药丸不绑状态（序号点是绿的、旁边那行还是灰字，两处各说各的）',
   'src/components/ReportBindingsGroup.vue',
   [["<span class=\"rpt-gsum\" :class=\"bindsState\">", "<span class=\"rpt-gsum\">"]],
   '四组的序号点与摘要药丸必须由**同一个状态**驱动'],

  ['RR2 🔴 把「指标没绑满」也画成警示（合法选择被当成故障，用户以为不绑满就保存不了）',
   'src/views/ReportsView.vue',
   [["return total && boundCount.value >= total ? 'done' : 'idle'",
     "return total && boundCount.value >= total ? 'done' : 'warn'"]],
   '画成暖色等于把"选择"说成"故障"'],

  ['RR3 🔴 完成度色写死 hex（深色主题下不变，浅色底的绿压在深底上）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-gicon.warn{background:color-mix(in srgb, var(--c-warning) 55%, transparent)}',
     '.rpt-gicon.warn{background:#f8c766}']],
   '状态色一律走 token'],

  ['NAV1 🔴 侧栏「报告」那一项退回 `Icons.doc`（与「文件」屏兜底的文档字形撞成同一颗）',
   'src/App.vue',
   [["out.push({ key: 'reports', label: '报告', icon: Icons.report, group: '产出' })",
     "out.push({ key: 'reports', label: '报告', icon: Icons.doc, group: '产出' })"]],
   '`Icons.report`'],

  ['SR1 🔴 搜索框高度退回 30px（原型 `searchbox` 是 34px，回 30 整列又发紧）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-in.rpt-search{flex:none;width:100%;height:34px;padding-left:30px;',
     '.rpt-in.rpt-search{flex:none;width:100%;height:30px;padding-left:30px;']],
   '搜索框高 **34px**'],

  ['SR2 🔴 「指标向导」与搜索框不同高了（33 vs 34，两件只改一件）',
   '../src/octoever/static/css/agent.css',
   [['.tk-btn.rpt-wizard-btn{flex:none;width:100%;height:34px;justify-content:center;',
     '.tk-btn.rpt-wizard-btn{flex:none;width:100%;height:33px;justify-content:center;']],
   '与搜索框**同高同宽**'],

  ['SR11 🔴 按钮字号自己写 13px（与搜索框脱钩）',
   '../src/octoever/static/css/agent.css',
   [['  border-radius:7px;font-size:var(--rpt-fs);letter-spacing:0;',
     '  border-radius:7px;font-size:13px;letter-spacing:0;']],
   '引**同一个** `--rpt-fs`'],

  ['SR12 🔴 模板标题退回 12px（比元信息还小，左栏读不出主次）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-item-name{display:flex;align-items:center;gap:var(--space-2);font-size:var(--rpt-fs-item);font-weight:600;',
     '.rpt-item-name{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;']],
   '模板标题 **13.5px / 600**'],

  ['SR13 🔴 元信息缩到 9px（辅助信息变成一行脚注）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-item-meta{font-size:11px;line-height:1.4', '.rpt-item-meta{font-size:9px;line-height:1.4']],
   '模板元信息（docx · 版本 · 章数）**11px**'],

  ['SR14 🔴 页内 tab 字号自己写 13px（与搜索框脱钩）',
   '../src/octoever/static/css/agent.css',
   [['  font:inherit;font-size:var(--rpt-fs);line-height:1.4;font-weight:500;',
     '  font:inherit;font-size:13px;line-height:1.4;font-weight:500;']],
   '页内三 tab 的字号引**同一个** `--rpt-fs`'],

  ['SR15 🔴 只给「计划」挂个数（模板库那颗药丸被拿掉）',
   'src/views/ReportsView.vue',
   [['<span v-if="tb.key !== \'runs\' && tabCount(tb.key) > 0"\n              class="rpt-tab-n">{{ tabCount(tb.key) }}</span>',
     '<span v-if="tb.key === \'plans\'" class="rpt-tab-n">{{ tabCount(tb.key) }}</span>']],
   '两个 tab 后面都挂**个数**'],

  ['SR16 🔴 tab 数字退回裸灰字（没有阴影底，看着像标签的一部分）',
   '../src/octoever/static/css/agent.css',
   [['  background:var(--c-surface-alt);font-size:11px;line-height:18px;font-weight:500;',
     '  background:transparent;font-size:11px;line-height:18px;font-weight:500;']],
   '实心药丸'],

  ['SR17 🔴 0 也挂药丸（「计划 0」读起来像这一节坏了）',
   'src/views/ReportsView.vue',
   [['&& tabCount(tb.key) > 0', '']],
   '**0 不挂**'],

  ['SR18 🔴 三个 tab 的间距退回 16px（标签挤成一条）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-tabs{display:flex;align-items:center;gap:22px;',
     '.rpt-tabs{display:flex;align-items:center;gap:var(--space-5);']],
   '三 tab 之间 **≥20px**'],

  ['SR19 🆕🔴 「结构」项塞回信息排（与上方来源标签说同一件事）',
   'src/views/ReportsView.vue',
   [['          <div class="rpt-tplmeta-i"><dt>版式</dt>',
     '          <div class="rpt-tplmeta-i"><dt>结构</dt><dd>自定义结构（可编辑）</dd></div>\n'
     + '          <div class="rpt-tplmeta-i"><dt>版式</dt>']],
   '「结构」与上方来源标签重复'],

  ['SR34 🆕🔴 没有建议周期也占位（屏上挂一句「未建议」）',
   'src/views/ReportsView.vue',
   [['<div v-if="cur.periodic_default" class="rpt-tplmeta-i">',
     '<div class="rpt-tplmeta-i">']],
   '空值项'],

  ['SR35 🆕🔴 一条计划都没有也显示「最近使用：还没有计划用过」（与「计划 0 条」重复）',
   'src/views/ReportsView.vue',
   [['<div v-if="tplPlanCount" class="rpt-tplmeta-i">',
     '<div class="rpt-tplmeta-i">']],
   '空值项'],

  ['SR36 🆕🔴 信息排贴回说明下面（两段糊成一块）',
   '../src/octoever/static/css/agent.css',
   [['  gap:2px var(--space-3);margin:var(--space-5) 0 0;max-width:100%}',
     '  gap:2px var(--space-3);margin:10px 0 0;max-width:100%}']],
   '要空一行'],

  ['SR20 🔴 「最近使用」拿 `new Date()` 编一个（这份到底跑没跑过从此查不清）',
   'src/views/ReportsView.vue',
   [["  const times = tplPlans.value.map(p => p.last_run_at).filter(Boolean)",
     "  const times = [new Date().toISOString()]"]],
   '`last_run_at` 最大值'],

  ['SR21 🔴 模板头不再是卡（又贴回编辑器的浅底上）',
   '../src/octoever/static/css/agent.css',
   [['  border:1px solid var(--rp-line);\n  border-radius:10px;box-shadow:0 1px 2px rgba(16,36,61,.04);',
     '  border:1px solid transparent;\n  border-radius:10px;box-shadow:none;']],
   '模板头是**一张卡**'],

  ['SR22 🔴 「章节」折叠塞回正文旁（与①里逐条列着的章节重复一遍）',
   'src/views/ReportsView.vue',
   [['        </div><!-- /.rpt-tplcard -->',
     '        </div><!-- /.rpt-tplcard -->\n        <details class="rpt-note"><summary>章节</summary><p>x</p></details>']],
   '「章节」折叠已删'],

  ['SR23 🔴 规格排挂回**底部那一行**（＝用户第二次改口之前那一版）',
   'src/views/ReportsView.vue',
   [['        <dl class="rpt-tplmeta">',
     '        <div class="rpt-tplcard-foot"><dl class="rpt-tplmeta">']],
   '规格这排要**在说明下面**'],

  ['SR24 🔴 右上角把「收起」按钮放回来（用户明确说不需要；它还会把落位挤走）',
   'src/views/ReportsView.vue',
   [['        <dl class="rpt-tplmeta">',
     '        <button class="tk-btn rpt-x" @click="closeEditor">收起</button>\n        <dl class="rpt-tplmeta">']],
   '「收起」按钮已删'],

  ['SR25 🔴 去掉 `·` 分隔（退回一张五个"灰标签 + 深值"的对照表）',
   '../src/octoever/static/css/agent.css',
   [[".rpt-tplmeta-i + .rpt-tplmeta-i::before{content:'·';margin-right:var(--space-1);\n",
     ".rpt-tplmeta-i + .rpt-tplmeta-i::before{content:'';margin-right:0;\n"]],
   '项间用 `·` 分隔'],

  /* 🧩 拆壳后这条必须**改写法**：原来靠"`</div>` 多一层"制造嵌套，现在操作条是一枚
     组件标签，判据是"它在 `<!-- /.rpt-editor-scroll -->` 之后"⇒ 变异就是**把收尾的
     `</div>` 挪到组件后面**（＝把操作条关进滚动区里，正是要防的那一版）。
     🔴 别退化成"删掉标记注释" —— 那条被 `scrollCloseAt > 0` 单独挡着。 */
  ['SR27 🔴 操作条塞回滚动区（＝退回 sticky 那一版：滚到哪按钮正上方都是卡片正文）',
   'src/views/ReportsView.vue',
   [['        </div><!-- /.rpt-editor-cols -->\n        </div><!-- /.rpt-editor-scroll -->\n',
     '        </div><!-- /.rpt-editor-cols -->\n'],
    ['                          @cancel-edit="cancelEdit" @save="save" />\n      </section>',
     '        </div><!-- /.rpt-editor-scroll -->\n'
     + '                          @cancel-edit="cancelEdit" @save="save" />\n      </section>']],
   '分属两个区域'],

  ['SR28 🔴 右栏退回"自己滚"（`overflow-y:auto`），滚动归属判据失效',
   '../src/octoever/static/css/agent.css',
   [['.rpt-pane{min-width:0;min-height:0;overflow:hidden;',
     '.rpt-pane{min-width:0;min-height:0;overflow-y:auto;']],
   '滚动归属'],

  ['SR29 🔴 操作条退回 `sticky`（间距归零，用户两次提的毛病原地复发）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-actions-bar{margin-top:var(--space-5);flex:none;',
     '.rpt-actions-bar{position:sticky;bottom:0;z-index:2;margin-top:var(--space-5);flex:none;']],
   '⛔ 不许再 `position:sticky`'],

  ['SR26 🔴 标签排回标题**下面**一行（＝用户明确说"不是在其下方"的那一版）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-edhead-main{display:flex;flex-direction:row;align-items:center;',
     '.rpt-edhead-main{display:flex;flex-direction:column;align-items:flex-start;']],
   '模板标签要**紧跟在标题后面**'],

  ['SR9 🔴 放大镜用回 `--c-text-muted`（比框里的 placeholder 深一档）',
   '../src/octoever/static/css/agent.css',
   [['  display:inline-flex;color:var(--rpt-search-ph);pointer-events:none}',
     '  display:inline-flex;color:var(--c-text-muted);pointer-events:none}']],
   '放大镜与搜索框内的 placeholder'],

  ['SR10 🔴 「指标向导」又加粗到 700（次要入口比搜索框还抢眼）',
   '../src/octoever/static/css/agent.css',
   [['  border-color:var(--rpt-rail-border);color:var(--rp-ink-2);font-weight:500;',
     '  border-color:var(--rpt-rail-border);color:var(--rp-ink-2);font-weight:700;']],
   '常规字重（500）'],

  ['SR7 🔴 向导按钮的描边自己写一遍（与搜索框差一档，两块并排看着像两种控件）',
   '../src/octoever/static/css/agent.css',
   [['  border-color:var(--rpt-rail-border);color:var(--rp-ink-2);font-weight:500;',
     '  border-color:var(--c-border);color:var(--rp-ink-2);font-weight:500;']],
   '描边走**同一个** `--rpt-rail-border`'],

  ['SR8 🔴 「向导建报告」字色退回灰（整颗按钮像禁用态）',
   '../src/octoever/static/css/agent.css',
   [['  border-color:var(--rpt-rail-border);color:var(--rp-ink-2);font-weight:500;',
     '  border-color:var(--rpt-rail-border);color:var(--c-text-secondary);font-weight:500;']],
   '字色是 `--rp-ink-2`'],

  ['SR5 🔴 搜索框里的放大镜被删（框又变回一条没有任何提示的空框）',
   'src/components/ReportTemplateRail.vue',
   [['<span class="rpt-search-ico" aria-hidden="true" v-html="Icons.search"></span>\n    ', '']],
   '搜索框里有**放大镜**'],

  ['SR6 🔴 「指标向导」又加粗到 700（次要入口比搜索框还重）',
   '../src/octoever/static/css/agent.css',
   [['  border-color:var(--rpt-rail-border);color:var(--rp-ink-2);font-weight:500;',
     '  border-color:var(--rpt-rail-border);color:var(--rp-ink-2);font-weight:700;']],
   '按原型是**常规字重（500）**'],

  ['SR4 🔴 搜索框丢掉 `flex:none`（CSS 写着 34px，屏上被 `.rpt-in` 的 `flex:1` 压回内容高）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-in.rpt-search{flex:none;width:100%;height:34px;padding-left:30px;',
     '.rpt-in.rpt-search{width:100%;height:34px;padding-left:30px;']],
   '搜索框高 **34px**'],

  ['FG1 🆕🔴 卡片上的第二个入口改成自己一套状态（两套表单，改一处另一处静默停旧）',
   'src/views/ReportsView.vue',
   [['<button type="button" class="rpt-tplfree" @click="freeOpen = true">',
     '<button type="button" class="rpt-tplfree" @click="freeCard = true">']],
   '两个入口连的是同一个抽屉'],

  ['FG2 🆕🔴 去掉「灰着缺什么」那行（按钮灰着却不给原因）',
   'src/components/ReportFreeDrawer.vue',
   [['          <span v-if="!plan && !canPreview" class="rpt-fg-why">先写一句「支撑什么决策」</span>\n',
     '']],
   '灰着必须**说出缺什么**'],

  ['FG3 🆕🔴 编出来的指标被静默丢掉、不念给用户（看起来像"这周没有"）',
   'src/components/ReportFreeDrawer.vue',
   [['            <div v-if="plan.unresolved.length" class="rpt-fg-alert">',
     '            <div v-if="false" class="rpt-fg-alert">']],
   '被丢掉的槽位**必须念出来**'],

  ['FG4 🆕🔴 跳过规划直接出件（用户等几十秒才知道模型要写哪些章）',
   'src/components/ReportFreeDrawer.vue',
   [['            <button v-if="!plan" type="button" class="tk-btn rpt-fg-go"',
     '            <button type="button" class="tk-btn rpt-fg-go"']],
   '两步走'],

  ['FG5 🆕🔴 页脚退回「交给规划代理」（内部说法，且没说不进定期计划）',
   'src/components/ReportFreeDrawer.vue',
   [['            自由生成不进入定期计划，产物仍归档到「文件」屏',
     '            交给规划代理，产物归档到「文件」屏']],
   '不进入定期计划'],

  ['FG6 🆕🔴 出件时不送回改过的规划（用户白删，长回来还静默）',
   'src/components/ReportFreeDrawer.vue',
   [["await app.reportFreeGenerate(body(true))", "await app.reportFreeGenerate(body(false))"]],
   'body(true)'],

  ['FG7 🆕🔴 「恢复规划」的基准直接引用 `d.plan`（删一次原件也没了）',
   'src/components/ReportFreeDrawer.vue',
   [['      planOrig.value = JSON.parse(JSON.stringify(d.plan))',
     '      planOrig.value = d.plan']],
   '直接引用 `d.plan`'],

  ['FG8 🆕🔴 卸载时不摘 Esc 监听（切走之后按 Esc 还会发 close）',
   'src/components/ReportFreeDrawer.vue',
   [["onBeforeUnmount(() => {\n  if (typeof window !== 'undefined') window.removeEventListener('keydown', onKey)\n})",
     '']],
   'removeEventListener'],

  ['FG9 🆕🔴 章删空了不说原因（服务端 400，用户不知道为什么点不动）',
   'src/components/ReportFreeDrawer.vue',
   [['          <span v-else-if="plan && !plan.sections.length" class="rpt-fg-why">\n'
     + '            一章都不剩了，点「恢复规划」再删\n'
     + '          </span>\n',
     '']],
   '一章都不剩了'],

  ['FR1 🆕🔴 参考报告的隐藏 `<input>` 又挪出 `<label>`（整块投递区变成"只有几行小字能点"），'
   + '或不再上传解析（附件选了却什么都不发生）',
   'src/components/ReportFreeDrawer.vue',
   [['                  <label class="rpt-fg-filebtn" :class="{ busy: refBusy }">\n'
     + '                    <input type="file" class="rpt-fg-filein" :disabled="refBusy"',
     '                  <div class="rpt-fg-filebtn" :class="{ busy: refBusy }">\n'
     + '                    <input type="file" class="rpt-fg-filein" :disabled="refBusy"']],
   '参考报告'],

  ['FR2 🆕🔴🔴 选同一份文件第二次不再触发 `change`（不先清 `value` ⇒ 换完文件重选"什么都没发生"）',
   'src/components/ReportFreeDrawer.vue',
   [['  if (e && e.target) e.target.value = \'\'\n', '']],
   '同一份文件再选一次'],

  ['FR3 🆕🔴🔴 参考提纲**没送进规划**（上传了、屏上也说"已识别"，但模型从没看见它）',
   'src/components/ReportFreeDrawer.vue',
   [['    reference: refOutline.value || \'\',', '    reference: \'\',']],
   'reference: refOutline.value'],

  ['FR4 🆕🔴🔴 找不到的指标**自动顶替成第一条**（不再由人改绑 ⇒ 一份数字全错、'
   + '而章名看着完全正常的报告）',
   'src/components/ReportFreeDrawer.vue',
   [['  sec.slots.push({ label: u.label, metric: metricId })',
     '  sec.slots.push({ label: u.label, metric: (metricOptions.value[0] || {}).id })']],
   '改绑**只认人亲手选的那一条**'],

  ['FR5 🆕🔴 改绑候选被丢掉（下拉永远是空的 ⇒ 缺口只能删、不能补，等于没有这个出口）',
   'src/components/ReportFreeDrawer.vue',
   [['      metricOptions.value = Array.isArray(d.metric_options) ? d.metric_options : []',
     '      metricOptions.value = []']],
   'metricOptions.value = Array.isArray(d.metric_options)'],

  ['FR9 🆕🔴 参考件不再预填决策草稿（用户上传完还是得从零想一句，中间断掉）',
   'src/components/ReportFreeDrawer.vue',
   [['    if (!decision.value.trim()) {\n      const draft = refDecisionDraft',
     '    if (false) {\n      const draft = refDecisionDraft']],
   '预填一句可改的草稿'],

  ['FR7 🆕🔴🔴 一键保存的绑定键只剩槽位名（同名槽位互相顶替，且**不会报错**）',
   'src/components/ReportFreeDrawer.vue',
   [['      for (const sl of s.slots || []) bindings[`${s.heading}.${sl.label}`] = sl.metric',
     '      for (const sl of s.slots || []) bindings[`${sl.label}`] = sl.metric']],
   '绑定的键必须是 `章节.槽位`'],

  ['FR8 🆕🔴🔴 存下来的计划默认**启用**（新结构一次都没人看过就开始无人值守取数）',
   'src/components/ReportFreeDrawer.vue',
   [['      report_id: tpl.id, name: title, cron, enabled: false, bindings,',
     '      report_id: tpl.id, name: title, cron, enabled: true, bindings,']],
   '计划必须 `enabled: false`'],

  ['FR6 🆕🔴 重新打开抽屉不清参考件（上一次那份**静默**拿去规划这一次）',
   'src/components/ReportFreeDrawer.vue',
   [['  clearRef()\n})', '})']],
   'clearRef()'],

  ['TM1 🆕🔴🔴 模板写入口又自己 `JSON.stringify`（`api()` 会做 ⇒ 发出去的是字符串字面量 ⇒ 422）',
   'src/stores/app.js',
   [['      body: { base_id: baseId, name, structure },',
     '      body: JSON.stringify({ base_id: baseId, name, structure }),']],
   '模板写入口⛔ 自己'],

  ['TM2 🆕🔴🔴 422 的数组 `detail` 直接塞进 `new Error`（屏上只剩 `[object Object]`）',
   'src/stores/app.js',
   [['        detail = humanDetail(detail)', '        detail = String(detail || \'\')']],
   'humanDetail'],

  ['TM3 🆕🔴 「另存一份可改的副本」旁边那句"为什么必须另存"被删（按下后屏上几乎没变化 ⇒ 用户以为没生效）',
   'src/views/ReportsView.vue',
   [['<span class="rpt-tplwhy">出厂模板的章节<b>只读</b>；另存后在副本上改，改完给新计划用</span>\n', '']],
   '另存一份可改的副本」旁边'],

  ['TM3b 🆕🔴🔴 出厂模板的结构分支不设闸（屏上又出现章节编辑器和"改成自定义结构"）',
   'src/components/ReportStructureGroup.vue',
   [['<template v-if="!cur.editable">', '<template v-if="true">']],
   '出厂模板的「模板结构」必须**只读**'],

  ['TM3c 🆕🔴🔴 「撰写方式」下拉又被锁回去（用户点不动，且没有任何替代路径 —— 这就是'
   + '用户报的「现在这个无法选择有问题」）',
   'src/views/ReportsView.vue',
   [['@change="onTwoPass"', ':disabled="!cur.editable" @change="onTwoPass"']],
   '「撰写方式」下拉**不再禁用**'],

  ['TM3g 🆕🔴🔴 出厂模板上拨开关不再固化结构（只钉开关的服务端格式不存在 ⇒ '
   + '保存得到 400「至少要有一章」，而屏上看着拨成功了）',
   'src/views/ReportsView.vue',
   [['    else struct.value = factorySections(cur.value)',
     '    else struct.value = null']],
   '出厂模板上拨开关必须先固化'],

  ['TM3f 🆕🔴 拨回「跟随模板」时不清快照（屏上写跟随、计划实际已分叉，保存/生成都不报错）',
   'src/views/ReportsView.vue',
   [['    if (!cur.value.editable && struct.value) {',
     '    if (false && struct.value) {']],
   '拨回「跟随模板」要把那份快照清掉'],

  ['TM3d 🆕🔴 只读分支把每章的写作要求删了（"只读"被做成"藏起来"，学不到写法）',
   'src/components/ReportStructureGroup.vue',
   [['<div v-if="s.narrative" class="rpt-ohint">', '<div v-if="false" class="rpt-x">'],
    ['<div v-else class="rpt-ohint plain">', '<div v-else class="rpt-x">']],
   '只读地显示每章的写作要求'],

  ['TM3e 🆕🔴 写作要求的底写死成浅色 hex（深色模式下整块消失，文案读不出来）',
   '../src/octoever/static/css/agent.css',
   [['  border-left:2px solid var(--c-border);background:var(--c-surface-alt)}\n.rpt-ohint.plain',
     '  border-left:2px solid var(--c-border);background:#f7f7f7}\n.rpt-ohint.plain']],
   '深色模式下会整块消失'],

  ['TM4 🆕🔴 改名只发改结构不带 `name`（服务端 200，屏上名字一个字节都不变）',
   'src/views/ReportsView.vue',
   [['    await app.updateReportTemplate(id, { name })',
     '    await app.updateReportTemplate(id, {})']],
   '自定义模板在**左栏行上**双击改名'],

  ['TM5 🆕🔴 改名成功却不 `loadTemplates()` 重读列表（"已改名"提示配着左栏旧名字）',
   'src/views/ReportsView.vue',
   [['    await loadTemplates()\n    tplMsg.value = `已改名为',
     '    tplMsg.value = `已改名为']],
   '自定义模板在**左栏行上**双击改名'],

  ['TM6 🆕🔴 删除键退回「一点就删」（引用它的计划全部开始失败，用户来不及反悔）',
   'src/views/ReportsView.vue',
   [["  if (delArmedId.value !== t.id) { delArmedId.value = t.id; tplMsg.value = ''; return }\n", '']],
   '第一次点击只**武装**'],

  ['TM7 🆕🔴 就地改名的输入框不自动聚焦（双击之后还得再点一下文本框，等于双击只做了一半）',
   'src/views/ReportsView.vue',
   [["  await nextTick()\n  const el = renameInputEl.value\n  if (el) { el.focus(); el.select() }\n", '']],
   '渲染后自动聚焦'],

  ['TM8 🆕🔴 「存进模板」键常驻（没改过结构也摆一颗灰按钮 + 一句"还没改过结构"，纯噪声）',
   'src/views/ReportsView.vue',
   [['<button v-if="struct" class="tk-btn" :disabled="tplBusy" @click="saveStructToTemplate"',
     '<button class="tk-btn" :disabled="tplBusy || !struct" @click="saveStructToTemplate"']],
   '只在**有计划级结构改动**时出现'],

  ['TM9 🆕🔴 结构编辑器收起后仍留着容器（卡片下多一条分隔线和一段空白）',
   'src/views/ReportsView.vue',
   [['<div v-if="cur.editable && tplStructOpen" class="rpt-tplstruct">',
     '<div v-if="cur.editable" class="rpt-tplstruct">']],
   '收起后还留'],

  ['W1 🆕🔴 槽位清单退回 720px 定宽（大屏上右边一大片死白，用户原话"只占区域的一部分"）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-binds{display:flex;flex-direction:column;gap:var(--space-2);max-width:none}',
     '.rpt-binds{display:flex;flex-direction:column;gap:var(--space-2);max-width:720px}']],
   '铺满卡片'],

  ['C1 🆕🔴 药丸的淡色换成输入框同款白（白丸压白框，药丸只剩一圈描边）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-bind-box .rpt-chip{background:var(--c-surface-alt);color:var(--c-text)}',
     '.rpt-bind-box .rpt-chip{background:var(--c-surface);color:var(--c-text)}']],
   '绑定输入框用白底'],

  ['C2 🆕🔴 漏掉 `.bad` 的 danger 覆盖（坏名字药丸被刷成淡灰，红色语义静默消失）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-bind-box .rpt-chip.bad{background:var(--c-danger-light);color:var(--c-danger-text)}\n',
     '']],
   '兼带上 `.bad`'],

  ['R1 🆕🔴 必选签写成 `v-if="r.required"`（「可选」静默消失，只剩必选能看见）',
   'src/components/ReportBindingsGroup.vue',
   [['<span v-if="typeof r.required === \'boolean\'" class="rpt-bind-req"',
     '<span v-if="r.required" class="rpt-bind-req"']],
   '槽位要标「必选 / 可选」'],

  ['SR3 🔴 「指标向导 · 配计划」退回非按钮形状（`<button>` → `<div>`，键盘点不到）',
   'src/components/ReportTemplateRail.vue',
   [['<button v-if="canPlan" type="button" class="tk-btn rpt-wizard-btn" @click="openWizard">',
     '<div v-if="canPlan" class="tk-btn rpt-wizard-btn" @click="openWizard">'],
    ['</span>指标向导 · 配计划\n  </button>', '</span>指标向导 · 配计划\n  </div>']],
   '紧挨在搜索框**正下方**'],

  ['SR3b 🆕🔴 向导按钮去掉 `canPlan` 门（普通用户看到一个存不了计划的入口）',
   'src/components/ReportTemplateRail.vue',
   [['<button v-if="canPlan" type="button" class="tk-btn rpt-wizard-btn" @click="openWizard">',
     '<button type="button" class="tk-btn rpt-wizard-btn" @click="openWizard">']],
   '且只给 `canPlan` 看'],

  ['NB1 🆕🔴 「新建空白模板」又挂回 `canPlan`（服务端对所有登录用户开放，屏幕上只有管理员找得到）',
   'src/components/ReportTemplateRail.vue',
   [['<button type="button" class="rpt-newtpl" :class="{ on: newTplOpen }"',
     '<button v-if="canPlan" type="button" class="rpt-newtpl" :class="{ on: newTplOpen }"']],
   '不挂 `v-if`'],

  ['NB2 🆕🔴 新建时发假 `base_id`（存进去之后每次读都「基础模板不存在」）',
   'src/views/ReportsView.vue',
   [["    const out = await app.createReportTemplate('', name, structure)",
     "    const out = await app.createReportTemplate('blank', name, structure)"]],
   '从零新建必须发'],

  ['NB3 🆕🔴 建完不切过去（屏幕上几乎没变化 ⇒ 用户以为没建成，再点一次）',
   'src/views/ReportsView.vue',
   [['    if (fresh) {\n      pickTemplate(fresh)\n      note.value = canPlan.value',
     '    if (fresh) {\n      void fresh\n      note.value = canPlan.value']],
   '新建成功要'],

  ['NB4 🆕🔴 结构编辑器拿材料化的 `sections` 初始化（一保存就把维度/图静默清空）',
   'src/views/ReportsView.vue',
   [['  const raw = cur.value.structure && Array.isArray(cur.value.structure.sections)\n'
     + '    ? cur.value.structure.sections : []',
     '  const raw = []']],
   '结构编辑器初始值取'],

  ['NB5 🆕🔴 槽位对象退回只留 `label`（维度/图一保存就没了）',
   'src/views/ReportsView.vue',
   [['        : Object.assign({}, x, { label: String(x.label || \'\') })),',
     '        : { label: String(x.label || \'\') }),']],
   '原样保留槽位对象'],

  ['NB6 🆕🔴 保存结构只用 `{ sections }`（`title_template`/`format`/`layout` 被静默重置）',
   'src/views/ReportsView.vue',
   [['  return Object.assign({}, base, { sections })', '  return { sections }']],
   '非章节键'],

  ['NB7 🆕🔴 去掉保存前校验（结构坏了也能点，点完才吃 400 且不知道错在哪）',
   'src/views/ReportsView.vue',
   [["  if (tplStructErr.value) { tplMsg.value = '结构还有问题：' + tplStructErr.value; return }\n",
     '']],
   '保存键要灰'],

  ['NB8 🆕🔴 模板编辑器的写作要求不再跟着「让模型写一段」（没勾也挂个空输入框）',
   'src/views/ReportsView.vue',
   [['                  <div v-if="sec.narrative" class="rpt-struct-hint">\n'
     + '                    <label :for="\'rpt-th\' + si">写作要求</label>',
     '                  <div class="rpt-struct-hint">\n'
     + '                    <label :for="\'rpt-th\' + si">写作要求</label>']],
   '模板自身编辑器也要能填'],

  ['NB9 🆕🔴 新建那行输入框退回 `flex:1`（被压扁成一条）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-in.rpt-newtpl-in{flex:none;width:100%;height:38px;font-size:13px}',
     '.rpt-in.rpt-newtpl-in{flex:1;width:100%;height:38px;font-size:13px}']],
   '`flex:none`'],

  ['NB10 🆕🔴 「编辑模板结构」对管理员也显示（③ 已能改并写回模板 ⇒ 屏幕上两个结构入口）',
   'src/views/ReportsView.vue',
   [['<div v-else-if="!canPlan && canEditTpl" class="rpt-tplcard-foot">',
     '<div v-else class="rpt-tplcard-foot">']],
   '看不见 ③ 的普通用户'],

  ['NB11 🆕🔴 ③ 的起手值不取原始 `structure` 的槽位对象（管理员存回模板时维度/图静默清空）',
   'src/views/ReportsView.vue',
   [['    wizSlotMeta.value = _slotMetaFromRaw(raw)', '    wizSlotMeta.value = {}']],
   '槽位配置静默清空'],

  ['NB12 🆕🔴 槽位改名不搬 `wizSlotMeta`（改了名的槽位一存就变干净槽位）',
   'src/views/ReportsView.vue',
   [['  _moveSlotMeta(old, sec.slots[i])', '']],
   '改名也要跟着搬'],

  ['NB13 🆕🔴 存进模板只发 `{sections}`（`title_template` / `format` / `layout` 被静默重置）',
   'src/views/ReportsView.vue',
   [['  return Object.assign({}, base, ov)', '  return Object.assign({}, ov)']],
   '非章节键'],

  ['BC1 🆕🔴 槽位维度退回前端自己猜（模板下发的 `dims` 不用 ⇒ 预检判的是另一件事）',
   'src/views/ReportsView.vue',
   [['Array.isArray(dims[i]) ? dims[i].map(String) : []', '[]']],
   '槽位维度必须取'],

  ['BC2 🆕🔴 `pickBad` 把「预检没读到」也当成坏（一次没做成的检查就能把候选全劝退）',
   'src/views/ReportsView.vue',
   [['return !!(c && c.ok === false && !c.needs_window)',
     'return !!(c && c.ok !== true && !c.needs_window)']],
   '只认 `ok === false`'],

  ['BC2b 🆕🔴 `pickBad` 把「要一对起止日期」的候选也禁点（用户永远选不上、也看不到该先填什么）',
   'src/views/ReportsView.vue',
   [['return !!(c && c.ok === false && !c.needs_window)',
     'return !!(c && c.ok === false)']],
   '放过 `needs_window`'],

  ['TR1 🆕🔴 试跑区间不自洽（起晚于止）也照发给预检（预检判的是一个永远不会执行的区间）',
   'src/views/ReportsView.vue',
   [['!planRangeErr.value) ? { start: st, end: en }', 'true) ? { start: st, end: en }']],
   '必须**成对且自洽**'],

  ['TR2 🆕🔴 改了试跑区间不清预检缓存（屏上挂着上一段日期的红字/绿勾，两种状态都看着不像坏）',
   'src/views/ReportsView.vue',
   [['watch([() => form.value.range_start, () => form.value.range_end], () => {\n  pickCache.clear()\n',
     'watch([() => form.value.range_start, () => form.value.range_end], () => {\n']],
   '区间一变就要'],

  ['TR3 🆕🔴 快捷档改用 UTC 拼日期（东八区早上 8 点前「近 7 天」少一天，屏上两个日期都看着正常）',
   'src/views/ReportsView.vue',
   [['const fmt = (d) => `${d.getFullYear()}-', 'const fmt = (d) => `${d.getUTCFullYear()}-']],
   '本地日历日'],

  ['TR4 🆕🔴 试跑区间的图标尺寸丢了 `!important`（行内 18px 压住选择器 ⇒ 规则一次都不生效）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-trialrange .rpt-tr-title span[aria-hidden] svg{width:15px!important;height:15px!important}',
     '.rpt-trialrange .rpt-tr-title span[aria-hidden] svg{width:15px;height:15px}']],
   '图标尺寸必须'],

  ['TR5 🆕🔴 试跑区间两个日期框接到同一个字段（止的日期动了，发出去的还是起的那一头）',
   'src/views/ReportsView.vue',
   [['v-model="form.range_end" type="date" class="rpt-in rpt-tr-date"',
     'v-model="form.range_start" type="date" class="rpt-in rpt-tr-date"']],
   '本次试跑区间是两个'],

  ['BC3 🆕🔴 选择面板里挂不上的候选只标红不禁点（选进去，生成后正文缺数据）',
   'src/components/ReportMetricPicker.vue',
   [[' :aria-selected="i === pickIndex" :disabled="pickBad(m)"', ' :aria-selected="i === pickIndex"']],
   '标红 + 禁点'],

  ['BC4 🆕🔴 槽位行不再当场说原因（「已绑定 N/N」全绿，生成后才缺数据）',
   'src/components/ReportBindingsGroup.vue',
   [['<p v-if="slotIssue(r.key)" class="rpt-hint warn rpt-bind-warn">', '<p v-if="false" class="rpt-hint warn rpt-bind-warn">']],
   '槽位行下当场说清'],

  ['BC5 🆕🔴 绑定变了不重判（手打进输入框的名字永远没有原因）',
   'src/views/ReportsView.vue',
   [['  // 绑定变了就重判这一格（⛔ 只在选择面板里判：手打进来的名字也要能撞出原因）\n  checkBound(key)\n}', '  // 绑定变了就重判这一格（⛔ 只在选择面板里判：手打进来的名字也要能撞出原因）\n}']],
   '绑定一变就重判'],

  ['FW1 🆕🔴 抽屉宽度退回 460（用户要求的是现有的 1.5 倍）',
   '../src/octoever/static/css/agent.css',
   [['width:min(690px,100%)', 'width:min(460px,100%)']],
   '抽屉宽度是 **690px**'],

  ['FD1 🆕🔴 换行业不换角色（用户会提交一个自己看不见的组合）',
   'src/components/ReportFreeDrawer.vue',
   [['  role.value = (ind ? ind.roles : GENERIC_ROLES)[0]', '  void ind']],
   '两级下拉'],

  ['FD5 🆕🔴 「报告写给」照原样显示超长串（屏上说 60 字，服务端只取前 40）',
   'src/components/ReportFreeDrawer.vue',
   [['const audience = computed(() => audienceRaw.value.slice(0, MAX_AUDIENCE))',
     'const audience = computed(() => audienceRaw.value)']],
   '同一上限'],

  ['FD2 🆕🔴 自定义区间只填开始日期（结束日空着，提交时才说差一个日期）',
   'src/components/ReportFreeDrawer.vue',
   [['    dateFrom.value = iso(s)\n    dateTo.value = iso(y)', '    dateFrom.value = iso(s)']],
   '一键填好起止'],

  ['FD3 🆕🔴 魔法棒把**原文**当结果写回（看着"润过"，实际什么都没变）',
   'src/components/ReportFreeDrawer.vue',
   [["const out = String((d && d.polished) || '').trim()", 'const out = src']],
   '只认服务端回的 `polished`'],

  ['FD4 🆕🔴 板块卡的底与抽屉底用同一个 token（卡静默消失，只剩一片没有分界的输入框）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-fg-card{background:var(--c-surface-alt)', '.rpt-fg-card{background:var(--c-surface)']],
   '卡底必须 ≠ 抽屉底'],

  ['FD6 🆕🔴 屏上不标分组维度（报告里凭空多出一张图，用户不知道为什么）',
   'src/components/ReportFreeDrawer.vue',
   [['<em v-if="sl.group_by"', '<em v-if="false"']],
   '规划里挂了分组维度的槽位要在屏上标出来'],

  ['ERR1 🆕🔴 失败浮卡消失（又退回页内一行灰字 = 左下角、不醒目）',
   'src/views/ReportsView.vue',
   [['<div v-if="err" class="rpt-errcard"', '<div v-if="false" class="rpt-errcard"']],
   '失败提示必须是'],

  ['ERR2 🆕🔴 3s 变成 300s（卡片挂在右下角挡住表格，等同于常驻）',
   'src/views/ReportsView.vue',
   [["err.value = ''; errTimer = null }, 3000)", "err.value = ''; errTimer = null }, 300000)"]],
   '3s 自动淡出'],

  ['ERR3 🆕🔴 SMTP 那一类也被 3s 掉（连「去配置邮件」的入口一起消失）',
   'src/views/ReportsView.vue',
   [['if (!v || smtpInErr.value) return', 'if (!v) return']],
   '3s 自动淡出'],

  ['BG1 🆕🔴 可选槽位也算缺口（一屏十几行全红 ⇒ 等于没有提示）',
   'src/views/ReportsView.vue',
   [['(r) => r.required === true && _bindingNames(r.key).length === 0',
     '(r) => r.required !== false && _bindingNames(r.key).length === 0']],
   '只把 `required === true`'],

  ['BG2 🆕🔴 再点一次也不放行（把"选择留空"说成"故障"，永远生成不了）',
   'src/views/ReportsView.vue',
   [['if (gapArmed.value === gapSig.value) return true',
     'if (gapArmed.value === gapSig.value) return false']],
   '同一组缺口再点一次就要放行'],

  ['BG3 🆕🔴 保存这条路绕过闸门（先试一次提示了，保存却直接写库）',
   'src/views/ReportsView.vue',
   [['  if (!bindGuard()) return\n  const body = {', '  const body = {']],
   '三颗动作按钮'],

  ['BG4 🆕🔴 缺口那几行不挂 `need`（提示只留在页内一句话，滚走了就看不见）',
   'src/components/ReportBindingsGroup.vue',
   [['need: gapWarn.includes(r.key) && !_bindingNames(r.key).length', 'need: false']],
   '缺口那几行要挂上 `need`'],

  ['BG5 🆕🔴 呼吸动画没了（只剩描边换色，滚动途中看不出点的是哪一行）',
   '../src/octoever/static/css/agent.css',
   [['animation:rpt-bind-need 1.2s ease-in-out 3', 'animation:none']],
   '`need` 必须有呼吸动画'],

  ['CK1 🆕🔴 散点图从下拉里消失（后端能画、界面选不到）',
   'src/views/ReportsView.vue',
   [["  { value: 'scatter', label: '散点图' },\n", '']],
   '十二档'],

  ['CK2 🆕🔴🔴 `_normCharts` 漏掉 `hbar`（计划级图型选中、保存、再打开就变回"跟随模板"）',
   'src/views/ReportsView.vue',
   [["const kinds = ['bar', 'hbar', 'line', 'area', 'stack', 'stack_pct', 'pie', 'donut',\n                 'funnel', 'heatmap', 'waterfall', 'scatter', 'map']",
     "const kinds = ['bar', 'line', 'area', 'stack', 'stack_pct', 'pie', 'donut',\n                 'funnel', 'heatmap', 'waterfall', 'scatter', 'map']"]],
   '静默丢掉'],

  ['CK3 🆕🔴 环形图从下拉里消失（只剩饼图，用户找不到环形体）',
   'src/views/ReportsView.vue',
   [["  { value: 'donut', label: '环形图' },\n", '']],
   '十二档'],

  ['CK4 🆕🔴🔴 热力图从下拉里消失（后端能画、界面选不到 —— 第二种分类维度只在这档能用）',
   'src/views/ReportsView.vue',
   [["  { value: 'heatmap', label: '热力图' },\n", '']],
   '十二档'],

  ['CK5 🆕🔴 热力图的数据前提提示被删（选到那档时屏上什么都不说）',
   'src/views/ReportsView.vue',
   [["  heatmap: '需要 2 个分类列（横轴 + 纵轴）+ 1 个数值列，同一格只能有一个数',\n", '']],
   '同键集'],

  ['CK6 🆕🔴🔴 计划级图型下拉不再渲染数据前提（函数还在、模板没挂 ⇒ 屏上一个字都没有而全绿）',
   'src/components/ReportBindingsGroup.vue',
   [['<p v-if="slotKindHint(planSlotKindOf(r.key))" class="rpt-kindhint">',
     '<p v-if="false" class="rpt-kindhint">']],
   '三处图型下拉'],

  ['CK7 🆕🔴 提示的 `flex:1 1 100%` 被拿掉（会被挤在三颗控件中间、窄屏看不见）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-kindhint{flex:1 1 100%;margin:0;', '.rpt-kindhint{margin:0;']],
   '独占下一行'],

  ['CK11 🆕🔴🔴 计划结构选「地图」不再出现地图包下拉（用户只能猜城市代码，包键空 ⇒ 保存 400）',
   'src/components/ReportStructureGroup.vue',
   [['v-if="planSlotKind(sec.slots[li]) === \'map\' && mapOptions.length"',
     'v-if="planSlotKind(sec.slots[li]) === \'map\'"']],
   '三处选到「地图」时'],

  ['CK12 🆕🔴 地图包清单写死成空表（界面永远「一个包都没装」，而服务端其实装好了）',
   'src/views/ReportsView.vue',
   [['    const out = await app.listMaps()', '    const out = { maps: [] }']],
   '地图包清单必须来自'],

  ['CK13 🆕🔴🔴 列映射入口对所有槽位都开（多指标槽位的「指标 / 值」也让人选列，净是误导）',
   'src/components/ReportPreviewPanel.vue',
   [['v-if="!b.parts && b.ok && b.columns && b.columns.length"', 'v-if="b.ok"']],
   '只对**单指标且取到数**'],

  ['CK14 🆕🔴🔴 指定了列却仍写 `auto:true`（运行时继续推导轴 ⇒ 用户选的列被静默丢掉）',
   'src/views/ReportsView.vue',
   [['const chart = { type: kind, x, series, auto: false }',
     'const chart = { type: kind, x, series, auto: true }']],
   '就必须写 `auto:false`'],

  ['CK15 🆕🔴 指定完列不重查（屏上还是旧图，保存与出件都不报错）',
   'src/views/ReportsView.vue',
   [['  // 🔴 立刻按新口径重查一次：用户是在**生成之前**看效果的，不是保存完才发现画错了。\n  await previewNow(false)\n',
     '  // （变异：不重查）\n']],
   '必须**立刻重查一次**'],

  ['CK16 🆕🔴🔴 草稿恢复丢掉列映射（重开计划又回到猜轴，屏上却写着已指定过）',
   'src/views/ReportsView.vue',
   [['          next.x = x\n          next.series = series\n          next.auto = false',
     '          next.x = x\n          next.series = series\n          next.auto = true']],
   '草稿恢复（`_normCharts`）必须原样带回'],

  ['CK17 🆕🔴 数值列识别把空串算成 0（全空的列被当成数值列，图上全是 0）',
   'src/views/ReportsView.vue',
   [["return v !== null && v !== undefined && String(v).trim() !== ''",
     'return v !== null && v !== undefined']],
   '数值列识别必须把空串排除'],

  ['CK8 🆕🔴🔴 推荐改成跟着"当前选择"走（推荐永远等于你刚点的那一档 ⇒ 等于没说）',
   'src/views/ReportsView.vue',
   [['return String(ch.default_kind)', 'return String(pvKind.value)']],
   '必须取服务端 `default_kind`'],

  ['CK9 🆕🔴 模板钉住的档也写成「推荐」（用户会以为还有更合适的一档没选）',
   'src/components/ReportPreviewDialog.vue',
   [["? '推荐' : '已指定'", "? '推荐' : '推荐'"]],
   '冒充「推荐」'],

  ['CK10 🆕🔴 下拉列表里那一档丢了「· 推荐」文字标记（展开列表时看不出是哪一档）',
   'src/components/ReportPreviewDialog.vue',
   [["? ' · 推荐' : ''", "? '' : ''"]],
   '带文字标记'],
]
