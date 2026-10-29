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
 *   6. 🔴 运行记录**没有**「缺口 / 耗时」列 —— 后端根本没这两个字段，
 *      前端拿 `partial` 反推就是猜（本仓"不许把没做的检查当结论"那条）。
 *   7. 🔴 删除是**武装态**，且表格里的按钮**也要红**（选择器漏一处 ⇒ 只剩文字变化，
 *      用户会把第一下当成没反应）。
 *   8. 🔴 向导不再是浮层（浮层在矮屏会把左栏模板列表整个盖住 —— 而"选哪份"正是第 1 题）。
 *   9. 🔴 展开行的底必须 ≠ 槽位块的底（同 token ⇒ 槽位块**静默消失**）。
 *  10. 🆕 每章「写作要求」（`narrative_hint`）与 ④ 叙述文风：**有输入框 ≠ 送得出去**，
 *      填了不送、拿 80 字 `preview` 回填、试跑不带文风 —— 三种都"保存成功、内容不对"。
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
const src = read(path.join(ROOT, VIEW))
const desc = sfc.parse(src, { filename: VIEW }).descriptor
/* 🔴 SFC 模板 AST 的根是**容器**（`type:0`），⛔ 不是那个根元素 ——
   `walk([ast])` 的断言会恒红（见 `docs/pending-browser-verification` 同族那次）。 */
const rootEl = desc.template.ast.children[0]
const script = strip((desc.scriptSetup || desc.script).content)
const css = strip(read(path.join(REPO, CSS)))
const tplSrc = src.slice(0, src.indexOf('<script'))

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
walk(rootEl, (n) => nodes.push(n))
const byTag = (t) => nodes.filter((n) => n.tag === t)
const byCls = (c) => nodes.filter((n) => hasCls(n, c))
const parentsOf = (target) => {
  let found = null
  const visit = (n, chain) => {
    if (!n || typeof n !== 'object') return
    if (n === target) { found = chain; return }
    if (n.type === 1) chain = chain.concat([n])
    for (const c of n.children || []) visit(c, chain)
  }
  visit(rootEl, [])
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
assert(/\.rpt-shell\{display:grid;grid-template-columns:280px minmax\(0,1fr\)/.test(css),
  '🔴 `.rpt-shell` 必须是两列网格（左 280px / 右自适应）—— 退回竖堆就是"模板越多右栏越远"')
assert(/\.rpt-rail\{position:sticky/.test(css),
  '🔴 左栏 `position:sticky`（长列表滚动时它不该跟着滚走）')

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
assert(byCls('rpt-item-badge').length === 1 && /v-if="t\.custom"/.test(tplCode)
  && /\.rpt-item-badge\{/.test(css),
  '🆕 自定义模板在左栏要带来源角标（`.rpt-item-badge` + `v-if="t.custom"`）')
assert(/function tplReady\(t\) \{ return !!t && !!t\.modules_ready && !t\.error \}/.test(script),
  '🔴 坏掉的自定义模板也必须算"不可选"（`tplReady` 必须带 `!t.error`）'
  + ' —— 能选中就是"点了、然后每期都失败"')
assert(tplCode.includes('结构不可用：') && tplCode.includes('v-if="t.error"'),
  '🔴 结构坏掉的自定义模板要**留在列表里**并在第二行写原因'
  + '（隐藏 = 用户查不出"为什么引用它的计划每期都失败"）')
assert(/cur\.editable \? '自定义模板' : '出厂模板（只读）'/.test(tplCode),
  '🔴 模板头必须写明来源（出厂只读 / 自定义可改）'
  + ' —— 长得一样就分不出"这么改会不会被发版冲掉"')
assert(/v-if="canPlan" class="rpt-tplacts"/.test(tplCode)
  && tplCode.includes('另存为自定义模板') && tplCode.includes('把③的结构存进这份模板'),
  '🔴 模板写入口只给空间管理员，且**另存 / 存进模板是两个入口**'
  + '（后者会让所有跟随它的计划下一期跟着变）')
assert(/const fresh = out && out\.id \? templates\.value\.find\(t => t\.id === out\.id\) : null/.test(script)
  && /if \(fresh\) \{\s*\n\s*pickTemplate\(fresh\)/.test(script),
  '🔴 另存完要切到新的那一份（屏幕上什么都不变 ⇒ 用户以为另存没成功）')
assert(/struct\.value = null\s*\n\s*wizSlotMeta\.value = \{\}\s*\n\s*await loadTemplates\(\)/.test(script)
  && script.includes('已存进这份模板'),
  '🔴 存进模板后要清掉本地那份覆盖（留着 ⇒ 下一次保存顺手存成 fork，而用户要的是"跟随"）')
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

/* ── 3b. 每章的写作要求（`narrative_hint`）+ ④ 叙述文风 ──────────────────
   这两条都是"提示词看不见、改不了"那个用户问题的落地：⛔ 别让它们退回去。 */
const hintInput = nodes.filter((n) => n.tag === 'input' && exp(n, 'model') === 'sec.narrative_hint')
assert(hintInput.length === 1 && parentsOf(hintInput[0]).some((p) => exp(p, 'if') === 'sec.narrative'),
  '🔴 每章的「写作要求」输入框要绑 `sec.narrative_hint`，且只在勾了「让模型写一段」时出现')
assert(hintInput.length === 1 && attr(hintInput[0], 'maxlength') === '200',
  '🔴 写作要求在界面上就限 200 字（服务端 `MAX_NARRATIVE_HINT` 同值，⛔ 等 400 才发现）')
/* ⚠️ 有输入框 ≠ 送得出去：`overrideOf()` 里漏这一段，用户填的字**一个字节都不上路**，
   而保存与生成都不报错（形状合法，只是没这个键）。 */
assert(/narrative_hint/.test(script)
  && /\.\.\.\(s\.narrative_hint \? \{ narrative_hint: String\(s\.narrative_hint\) \} : \{\}\)/.test(script),
  '🔴 `overrideOf()` 必须把 `narrative_hint` 带进 `spec_override` —— 否则填了等于没填')
const promptSelect = nodes.filter((n) => n.tag === 'select' && attr(n, 'id') === 'rpt-prompt')
assert(promptSelect.length === 1 && exp(promptSelect[0], 'model') === 'form.prompt_id',
  '🔴 ④ 叙述文风的下拉要绑 `form.prompt_id`（否则选了等于没选）')
assert(tplSrc.includes('{{ promptsRedline }}') && /\.rpt-redline\{/.test(css)
  && /promptsRedline\.value = String\(\(d && d\.redline\) \|\| ''\)/.test(script),
  '🔴 平台红线要**只读可见**（`GET /reports/prompts` 的 `redline`）—— 藏起来，用户改完没生效只会以为平台坏了')
/* 🔴 编辑前必须取全文：列表形状里只有 `preview`（前 80 字）。拿它回填 = 一保存就截断，且不报错。 */
assert(/const full = await app\.getReportPrompt\(p\.id\)/.test(script)
  && /system_prompt: full\.system_prompt/.test(script),
  '🔴 编辑文风必须先用 `getReportPrompt` 取全文再回填（⛔ 拿 80 字 `preview` 回填）')
/* 「先试一次」与「保存计划」必须带同一条文风，否则试出来的腔调不是那份计划的。 */
assert((script.match(/String\(form\.value\.prompt_id \|\| ''\)/g) || []).length === 2,
  '🔴 `prompt_id` 必须在**保存计划**与**先试一次**两处都送（只送一处 = 试跑与定时跑腔调不同）')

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

const armedBtn = byCls('rpt-td-act').length
  ? nodes.filter((n) => n.tag === 'button' && String(exp(n, 'bind', 'class') || '').includes('armed'))
  : []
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
assert(JSON.stringify(runHeads) === JSON.stringify(['时间', '触发', '模板 / 标题', '状态', '谁', '明细']),
  '🔴 运行记录表头必须是这六列，实得：' + runHeads.join('|'))
assert(!runHeads.some(h => h.includes('缺口') || h.includes('耗时')),
  '🔴 运行记录⛔ 不许有「缺口 / 耗时」列 —— `list_runs` 没存这两个数，拿 partial 反推 = 猜')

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
const wiz = byCls('rpt-wiz')
assert(wiz.length === 1 && wiz[0].tag === 'section' && exp(wiz[0], 'if') === 'wizOpen',
  '🔴 向导是一个 `v-if="wizOpen"` 的 `<section class="rpt-sec rpt-wiz">`')
assert(wiz.length === 1 && parentsOf(wiz[0]).some((n) => hasCls(n, 'rpt-pane')),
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
/* ⚠️ 数量是**钉死的**：加弹窗就必须来这里加一（🆕 批 5 导出配置是第三块）。
   写成 `>= 2` 会让"新弹窗忘了 Teleport"照样绿 —— 那正是这条判据要防的事。 */
assert(tele.length === 3 && tele.every((t) => attr(t, 'to') === 'body') && pvMask.length === 1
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
assert(/two_pass === ''\s*\?\s*\{\}/.test(script),
  '🔴🔴 留空时**不许下发** `enable_two_pass_narrative` —— 下发 `false` 等于把「跟随模板」焊死，'
  + '模板以后改了它也不跟')
assert(/function onTwoPass\(\)[\s\S]{0,400}?editStructure\(\)/.test(script),
  '🔴 拨开关必须先固化结构 —— 覆盖格式里没有「只钉开关」（`apply_override` 要求带 `sections`），'
  + '不固化就保存会得到 400「至少要有一章」')
/* 🆕 批 3（规格 S3-1）：两遍式开关**搬进向导**（确认前就定），默认「开启」。
   ⚠️ 它和计划编辑器那个下拉是同一个字段（`form.two_pass`）⇒ 出口仍然只有 `overrideOf` 一条。 */
const wiz2p = byTag('input').filter((n) => attr(n, 'name') === 'wiz-2pass')
assert(wiz2p.length === 2 && attr(wiz2p[0], 'value') === '1' && attr(wiz2p[1], 'value') === '0'
  && wiz2p.every((n) => (exp(n, 'model') === 'wizTwoPass')),
  '🔴 向导里必须有两遍式开关（开启 / 兼容单遍），值绑 `wizTwoPass`')
assert(/const wizTwoPass = ref\('1'\)/.test(script),
  '🔴 向导里那档默认必须是「开启」（`ref(\'1\')`）—— 存量模板不受影响，但新建的默认两遍式')
assert(/form\.value\.two_pass = wizTwoPass\.value/.test(script),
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
  && /key: 3,[\s\S]{0,80}确认指标/.test(stepsSrc) && /key: 4,[\s\S]{0,80}生成/.test(stepsSrc),
  '🔴 向导必须是这四步：看什么 / 时间与分组 / 确认指标 / 生成')

/* 🔴 步骤块必须 `v-show`（⛔ `v-if`）：`v-if` 把第 3 步的候选表整个卸载再重挂，
   已勾选（状态在 `wizSel` 里，没丢）但**滚动位置与焦点**会丢 —— 人刚滚到第 8 条就被弹回顶部。 */
const stepBlocks = nodes.filter((n) => /^wizStep === [1-4]$/.test(exp(n, 'show')))
assert(stepBlocks.length === 4
  && ['1', '2', '3', '4'].every((k) => stepBlocks.some((n) => exp(n, 'show') === 'wizStep === ' + k)),
  '🔴 四步各是一个 `v-show="wizStep === N"` 的块')
assert(!nodes.some((n) => n.tag !== 'button' && n.tag !== 'span'
  && /^wizStep === [1-4]$/.test(exp(n, 'if'))),
  '🔴🔴 步骤块⛔ 用 `v-if` —— 卸载重挂会丢滚动位置与焦点（`v-show` 才保住）')

/* 候选：**表格**，一屏横着比"口径 / 维度 / 跑没跑通"。 */
const wizTbl = byCls('rpt-wiz-tbl')
assert(wizTbl.length === 1 && wizTbl[0].tag === 'table',
  '🔴 候选确认必须是**表格**（卡片一次只看得见一条，比不了口径）')
assert(wizTbl.length === 1
  && ['选', '口径', '维度', '详情'].every((h) => headers(wizTbl[0]).includes(h))
  && headers(wizTbl[0]).some((h) => h.includes('试跑')),
  '🔴 表格列：选 / 指标 / 口径 / 维度 / 试跑 / 详情')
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
assert((script.match(/time_range/g) || []).length === 2
  && (script.match(/time_range/g) || []).length === (pvOvBody.match(/time_range/g) || []).length,
  '🔴🔴 `time_range` **只许**出现在 `previewOverride` 里（全仓计数=2，且都在这一份）')
assert(/spec_override:\s*previewOverride\(\)/.test(fnBody('runNow'))
  && /spec_override:\s*previewOverride\(\)/.test(fnBody('previewNow')),
  '🔴 「先试一次」与屏上预览都要带起止时间（`previewOverride()`）')
assert(/spec_override:\s*overrideOf\(\)/.test(script),
  '🔴 保存计划仍走 `overrideOf()`（⛔ 顺手换成 previewOverride —— 日期就进了计划）')
assert(/if \(wizRangeErr\.value\)/.test(fnBody('runNow'))
  && /if \(wizRangeErr\.value\)/.test(fnBody('previewNow')),
  '🔴 起止时间不自洽（缺一头 / 起晚于止）⇒ 当场拦，⛔ 静默按全量取数')

/* 步进：灰着的「下一步」必须有**理由**；且只许往回跳（⛔ 跳过必填项）。 */
assert(/const canNext = computed/.test(script) && /const nextWhy = computed/.test(script)
  && /class="tk-dim rpt-wiz-why">\{\{ nextWhy \}\}/.test(tplSrc),
  '🔴 「下一步」灰着时必须在旁边写**缺什么**（`nextWhy`）—— 灰而不说，人原地反复点')
assert(/wizStep\.value === 3\) return[\s\S]{0,80}wizSel\.value\.length > 0/.test(script),
  '🔴 第 3 步没勾任何指标就不许下一步（一条都没选 ⇒ 建一份全缺数据的报告）')
assert(/function goStep\(k\) \{[\s\S]{0,80}Number\(k\) < wizStep\.value/.test(script),
  '🔴 步骤条只许**往回**跳（⛔ 跳过「确认指标」直接去生成）')

/* 第 4 步：按下去之前把"要生成什么"摆清楚，并再说一遍日期只作用于这一次。 */
const sumNode = byCls('rpt-wiz-summary')[0]
const sumTxt = sumNode ? [labelOf(sumNode)].concat(interpsOf(sumNode)).join(' ') : ''
assert(!!sumNode && sumTxt.includes('wizSel.length') && sumTxt.includes('pickedNames'),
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
assert(expMask.length === 1 && exp(expMask[0], 'if') === 'expOpen'
  && !dir(expMask[0], 'on', 'click'),
  '🔴 导出配置弹窗：`v-if="expOpen"`，且遮罩上⛔ 挂 @click（规格红线 1：点遮罩不关）')
assert(/<Teleport to="body">\s*<div v-if="expOpen"/.test(tplSrc),
  '🔴 弹窗必须 Teleport 到 body —— `.rpt-view` 是滚动容器，absolute/fixed 浮层会被它裁掉')

const runB = fnBody('runNow')
assert(/layout: expTouched\.value \? expLayout\.value : ''/.test(runB)
  && /format: expTouched\.value \? expFmt\.value : ''/.test(runB)
  && /const expTouched = ref\(false\)/.test(script),
  '🔴🔴 没碰过导出配置 ⇒ 版式/格式必须是**空串**（跟随模板）。漏了 `expTouched`，'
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
   'src/views/ReportsView.vue',
   [['<div v-if="sec.narrative" class="rpt-struct-hint">',
     '<div class="rpt-struct-hint">']],
   '只在勾了「让模型写一段」时出现'],

  ['RM10 🔴🔴 写作要求填了但不送（`overrideOf` 丢 `narrative_hint` ⇒ 一个字节都不上路）',
   'src/views/ReportsView.vue',
   [['...(s.narrative_hint ? { narrative_hint: String(s.narrative_hint) } : {}),',
     '...(false ? { narrative_hint: String(s.narrative_hint) } : {}),']],
   '把 `narrative_hint` 带进 `spec_override`'],

  ['RM11 🔴🔴 编辑文风时拿 80 字 `preview` 回填（一保存就把长文风截断，且不报错）',
   'src/views/ReportsView.vue',
   [["system_prompt: full.system_prompt || '',", 'system_prompt: p.preview,']],
   '取全文再回填'],

  ['RM12 🔴🔴 「先试一次」不带文风（试跑与定时跑的腔调不同）',
   'src/views/ReportsView.vue',
   [['      // 🆕 文风：试跑必须与存下来的计划**用同一条文风**，否则试出来的腔调不是那份计划的\n      prompt_id: String(form.value.prompt_id || \'\'),\n', '']],
   '两处都送'],


  ['RM2 🔴🔴 缺模块的模板改成隐藏（用户不知道为什么没有他要的那份）',
   'src/views/ReportsView.vue',
   [['<button v-for="t in visibleTemplates" :key="t.id" type="button"',
     '<button v-if="t.modules_ready" v-for="t in visibleTemplates" :key="t.id" type="button"']],
   '模板行⛔ 不能加 `v-if`'],

  ['RS4-1 🆕 左栏不再区分来源（自定义模板与出厂长得一样）',
   'src/views/ReportsView.vue',
   [['v-if="t.custom" class="rpt-item-badge mine"',
     'v-if="false" class="rpt-item-badge mine"']],
   '自定义模板在左栏要带来源角标'],

  ['RS4-2 🔴 结构坏掉的自定义模板又能选中了（点了之后每期都失败）',
   'src/views/ReportsView.vue',
   [['function tplReady(t) { return !!t && !!t.modules_ready && !t.error }',
     'function tplReady(t) { return !!t && !!t.modules_ready }']],
   '坏掉的自定义模板也必须算'],

  ['RS4-3 🔴🔴 计划行回到前端自己数键（屏幕写"跟随"、跑的却是 fork）',
   'src/views/ReportsView.vue',
   [['{{ p.follows_template === false\n                      ? \'自定义（fork，不随模板变）\' : \'跟随模板\' }}',
     "{{ Object.keys(p.spec_override || {}).length ? '自定义' : '出厂' }}"]],
   '计划行必须读服务端的 `follows_template`'],

  ['RS4-4 🔴🔴 存进模板后不清本地覆盖（下一次保存顺手存成 fork）',
   'src/views/ReportsView.vue',
   [['    struct.value = null\n    wizSlotMeta.value = {}\n    await loadTemplates()',
     '    await loadTemplates()']],
   '存进模板后要清掉本地那份覆盖'],

  ['RS4-5 🔴 另存完仍停在出厂模板上（用户以为没存成功，再点一次）',
   'src/views/ReportsView.vue',
   [['      pickTemplate(fresh)', '      void fresh']],
   '另存完要切到新的那一份'],

  ['RM3 🔴 操作列去掉 `@click.stop`（点「编辑 / 删除」顺手展开行）',
   'src/views/ReportsView.vue',
   [['<td class="rpt-td-act" @click.stop>', '<td class="rpt-td-act">']],
   '操作列必须 `@click.stop`'],

  ['RM4 🔴🔴 表格里的删除按钮不再挂 `armed`（只剩文字变化，红底不见）',
   'src/views/ReportsView.vue',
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
   'src/views/ReportsView.vue',
   [['<section v-if="wizOpen" class="rpt-sec rpt-wiz">',
     '<div v-if="wizOpen" class="ext-sk-mask"><div class="ext-sk-modal">']],
   '不再用 `.ext-sk-mask`'],

  ['RM7 🔴 运行记录凭空加一列「耗时」（后端没这个字段 ⇒ 只能编）',
   'src/views/ReportsView.vue',
   [['<th>时间</th><th>触发</th><th>模板 / 标题</th><th>状态</th><th>谁</th>',
     '<th>时间</th><th>触发</th><th>模板 / 标题</th><th>状态</th><th>耗时</th><th>谁</th>']],
   '不许有「缺口 / 耗时」列'],

  ['RB1 🔴🔴 留空也照发两遍式开关（「跟随模板」被焊成 false，模板改了不跟）',
   'src/views/ReportsView.vue',
   [["...(form.value.two_pass === '' ? {}", '...(false ? {}']],
   '留空时**不许下发**'],

  ['RB2 🔴🔴 点遮罩就关弹窗（PRD 明写"不关闭"：数字多，手一抖就把正在看的东西关了）',
   'src/views/ReportsView.vue',
   [['<div v-if="pvCand" class="rpt-pv-mask" role="dialog" aria-modal="true"',
     '<div v-if="pvCand" class="rpt-pv-mask" @click.self="closePreview" role="dialog" aria-modal="true"']],
   '点遮罩⛔ 不关闭'],

  ['RB3 🔴🔴 图表 Tab 不再用服务端那份 option（弹窗的图与报告里的图会漂）',
   'src/views/ReportsView.vue',
   [["import { mountOption } from '../lib/chart.js'",
     'const mountOption = (el) => { el.textContent = "" }']],
   '只能用**服务端给的** option'],

  ['RB4 🔴 向导里那档默认不再是「开启」（默认跟随模板 ⇒ 新报告跑的是单遍）',
   'src/views/ReportsView.vue',
   [["const wizTwoPass = ref('1')", "const wizTwoPass = ref('')"]],
   '向导里那档默认必须是「开启」'],

  ['RX1 🔴 向导少了「兼容单遍」那档（存量模板没得选，只能硬开两遍式）',
   'src/views/ReportsView.vue',
   [['                <label>\n                  <input type="radio" name="wiz-2pass" value="0" v-model="wizTwoPass" />\n                  兼容单遍（存量模板）\n                </label>\n', '']],
   '向导里必须有两遍式开关'],

  ['RX2 🔴🔴 向导里选了、写表单时写死（界面上「兼容单遍」，计划里却是两遍式）',
   'src/views/ReportsView.vue',
   [['form.value.two_pass = wizTwoPass.value', "form.value.two_pass = '1'"]],
   '向导那一步的选择必须真的落到'],

  ['RX3 🔴🔴 一个槽位都没绑也放行（整份缺数据的报告照样存、照样定时发信）',
   'src/views/ReportsView.vue',
   [["  const hasMetricSlot = struct.value.some(s => (s.slots || []).length > 0)\n  if (hasMetricSlot && !Object.keys(bindingsOf()).length) {\n    return '至少给一个槽位绑上指标 —— 现在一条都没绑，这份报告会整份缺数据'\n  }\n", '']],
   '结构里有指标槽位却一个都没绑'],

  ['RB5 🔴 未脱敏那句被删（留白 ⇒ 人以为这条路径处理过脱敏）',
   'src/views/ReportsView.vue',
   [['未脱敏（这条路径直接取原始值；报告导出走的是另一条）', '']],
   '必须显式写「未脱敏」'],

  ['RD1 🔴🔴 点遮罩就关审计弹窗（PRD §6）',
   'src/views/ReportsView.vue',
   [['<div v-if="auditRow" class="rpt-aud-mask" role="dialog" aria-modal="true"',
     '<div v-if="auditRow" class="rpt-aud-mask" @click.self="closeAudit" role="dialog" aria-modal="true"']],
   '点遮罩⛔ 不关闭审计详情'],

  ['RD2 🔴🔴 叙述调用块里把「没读出来」渲染成「0 次调用」（替一次没做的检查背书）',
   'src/views/ReportsView.vue',
   [['<div v-if="audit.data.llm_calls_error" class="rpt-gaps">\n                <b>LLM 调用记录没读出来</b>：{{ audit.data.llm_calls_error }}\n              </div>\n              ',
     '']],
   '`llm_calls_error` 必须先判'],

  ['RD3 🔴🔴 审计弹窗里长出「保存」（全只读的承诺当场作废）',
   'src/views/ReportsView.vue',
   [['<button type="button" class="tk-btn" @click="closeAudit">关闭</button>',
     '<button type="button" class="tk-btn" @click="closeAudit">保存</button>']],
   '审计详情全只读'],

  ['RD4 🔴 五个 Tab 少一个（生效结构没入口 ⇒ 那一块数据永远没人看见）',
   'src/views/ReportsView.vue',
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
   'src/views/ReportsView.vue',
   [['@change="togglePick(c)"', '@click="togglePick(c)"']],
   '勾选框挂 `@change`'],

  ['RE4 🔴 跑不通的候选也能勾（勾了就进报告 ⇒ 一整槽位缺数据）',
   'src/views/ReportsView.vue',
   [[':disabled="!c.preview.ok" :aria-label="\'把「\' + c.name + \'」加进这份报告\'"',
     ':aria-label="\'把「\' + c.name + \'」加进这份报告\'"']],
   '跑不通的候选**不许勾**'],

  ['RE5 🔴 零行不再单独说（渲染成"跑通" ⇒ 拿一次空结果当有数）',
   'src/views/ReportsView.vue',
   [['<span class="rpt-st warn">零行</span>', '<span class="rpt-st ok">跑通</span>']],
   '明说「零行」'],

  ['RE6 🔴🔴 步骤块改回 `v-if`（候选表卸载重挂 ⇒ 滚到第 8 条被弹回顶部）',
   'src/views/ReportsView.vue',
   [['<div v-show="wizStep === 3">', '<div v-if="wizStep === 3">']],
   '步骤块⛔ 用 `v-if`'],

  ['RE7 🔴 步骤条可以往前跳（跳过「确认指标」直接生成 ⇒ 一条没选也建报告）',
   'src/views/ReportsView.vue',
   [['if (Number(k) < wizStep.value) wizStep.value = Number(k)',
     'if (Number(k) !== wizStep.value) wizStep.value = Number(k)']],
   '只许**往回**跳'],

  ['RE8 🔴 没选时间列也能填起止时间（日期没有列可落，取数静默全量）',
   'src/views/ReportsView.vue',
   [[':disabled="!wiz.time_column" aria-label="起始日期"', 'aria-label="起始日期"']],
   '起止时间必须灰着'],

  ['RB6 🔴🔴 下载入口改用 `status` 反推（归档失败那次照样出按钮 ⇒ 点了 404）',
   'src/views/ReportsView.vue',
   [['<a v-if="r.has_file" class="rpt-dl"', '<a v-if="r.status === \'ok\'" class="rpt-dl"']],
   '下载入口必须 `v-if="r.has_file"`'],

  ['RB7 🔴🔴 视图里自己拼下载路径（两处各拼一次，路由一改就是"点得动、404"）',
   'src/views/ReportsView.vue',
   [[':href="app.reportRunFileUrl(r.id)" download',
     ':href="\'/api/v1/reports/runs/\' + r.id + \'/file\'" download']],
   '视图里再拼一份路径'],

  ['RB8 🔴🔴 下载链接漏 `@click.stop`（一点下载顺手开关审计详情）',
   'src/views/ReportsView.vue',
   [['                     @click.stop>下载</a>', '                     >下载</a>']],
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
   'src/views/ReportsView.vue',
   [['runOut.planId === p.id && !runOut.ok', 'runOut.planId === p.id && false']],
   '失败回执的判据必须是 `!runOut.ok`'],

  ['RP3 🔴 跑完不重读运行记录（用户以为没跑成，再点一次 ⇒ 同一分钟两份）',
   'src/views/ReportsView.vue',
   [['    runOut.value = { ...(out || {}), planId: p.id }\n    await loadRuns()',
     '    runOut.value = { ...(out || {}), planId: p.id }']],
   '跑完必须重读运行记录'],

  ['RT1 🔴🔴 触发词漏掉 `board`（看板转的报告在运行记录里显示英文）',
   'src/views/ReportsView.vue',
   [["return { schedule: '定时', manual: '手点', chat: '对话', board: '看板' }[t]",
     "return { schedule: '定时', manual: '手点', chat: '对话' }[t]"]],
   '触发词必须认得 `board`'],

  ['RT2 🔴 未知触发值没有兜底（后端加一档就吐出 `undefined`）',
   'src/views/ReportsView.vue',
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
   'src/views/ReportsView.vue',
   [['<a class="tk-btn" :href="app.reportRunFileUrl(genOut.run_id)" download',
     '<a class="tk-btn" :href="app.reportRunFileUrl(genOut.run_id)"']],
   '试跑回执要能**当场下载这一份**'],

  ['RT10 🔴 回执的「去文件屏预览」指错屏（点了落在对话屏）',
   'src/views/ReportsView.vue',
   [["@click=\"app.activeTab = 'files'\"", "@click=\"app.activeTab = 'chat'\""]],
   '回执要有一个直接去「文件」屏的入口'],

  ['RP4 🔴🔴 回执不带 `planId`（模板那两处判据恒假 ⇒ 点了像没反应）',
   'src/views/ReportsView.vue',
   [['runOut.value = { ...(out || {}), planId: p.id }', 'runOut.value = { ...(out || {}) }']],
   '两处回执**都要带'],

  ['RV1 🔴 弹窗标题退化成一个裸名称（人分不清这是预览还是编辑器）',
   'src/views/ReportsView.vue',
   [['<b class="rpt-pv-name">指标预览｜{{ pvCand.name }}</b>',
     '<b class="rpt-pv-name">{{ pvCand.name }}</b>']],
   '标题必须是「指标预览｜'],

  ['RV2 🔴🔴 跑不通的横幅反过来只在跑得通时显示（默认那一页看着像"这条没问题"）',
   'src/views/ReportsView.vue',
   [['<div v-if="!pvCand.preview.ok" class="rpt-pv-alert">',
     '<div v-if="pvCand.preview.ok" class="rpt-pv-alert">']],
   '跑不通的横幅必须'],

  ['RV3 🔴 跑不通就偷换默认 Tab（口径说明那页被跳过 ⇒ 规格 M1 作废）',
   'src/views/ReportsView.vue',
   [["  pvTab.value = 'def'\n  pvKind.value = 'bar'",
     "  pvTab.value = c.preview.ok ? 'def' : 'rows'\n  pvKind.value = 'bar'"]],
   '默认 Tab 必须是第一个'],

  ['RV4 🔴 口径说明少了「统计粒度」（规格 M2 的两行之一）',
   'src/views/ReportsView.vue',
   [['<span class="tk-dim">统计粒度</span><span>{{ pvGrain }}</span>',
     '<span class="tk-dim">粒度</span><span>{{ pvGrain }}</span>']],
   '「统计粒度 / 时间窗口」两行'],

  ['RV5 🔴🔴 时间窗口把向导里填的起止日期写上去（这次试跑根本没按它取数）',
   'src/views/ReportsView.vue',
   [["    : '未按时间过滤（这条口径没有时间列）'",
     "    : (wiz.value.start ? (wiz.value.start + ' ~ ' + wiz.value.end) : '未按时间过滤（这条口径没有时间列）')"]],
   '时间窗口⛔ 掺入'],

  ['RV6 🔴 「复制 SQL」按钮被改成关弹窗（规格 M3 的操作没了，且判据只看文案会漏）',
   'src/views/ReportsView.vue',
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

  ['RV10 🔴 跑不通横幅写死浅色底（深色主题下与弹窗体同一档 ⇒ 横幅静默消失）',
   '../src/octoever/static/css/agent.css',
   [['  background:var(--c-warning-light);flex-shrink:0}',
     '  background:#fff7e6;flex-shrink:0}']],
   '横幅上色只走 token'],

  ['RW1 🔴🔴 状态一律写成「已落库」（界面说它在库里，确认时却会新建一条同名指标）',
   'src/views/ReportsView.vue',
   [["{{ c.metric_id ? '已落库' : '待确认' }}", "{{ '已落库' }}"]],
   '状态必须两档'],

  ['RW2 🔴🔴 表头那段「🟡 只活在内存、确认才写库」被删（人把勾选当成保存）',
   'src/views/ReportsView.vue',
   [['            <div v-if="wizOut" class="rpt-wiz-picknote">\n'
     + '              <b>🟡 待确认</b> = 这次向导新生成、<b>还没写进指标库</b>的候选 —— 它只活在这一屏的内存里；\n'
     + '              <b>🟢 已落库</b> = 指标库里治理过的口径，确认时直接绑定。\n'
     + '              勾选<b>只改内存</b>，向导最后那一下「确认」才写入语义资产库。\n'
     + '            </div>\n', '']],
   '表头上方必须写明'],

  ['RA1 🔴 标题不带 plan_id（定期报告出问题，答不出是哪条计划跑的）',
   'src/views/ReportsView.vue',
   [['<span v-if="audHead.plan_id" class="rpt-chip">计划 #',
     '<span v-if="false" class="rpt-chip">计划 #']],
   'A1：标题要带 plan_id'],

  ['RA2 🔴🔴 证据读不出来时把四个数画成 0（等于说"每个槽位都失败了"）',
   'src/views/ReportsView.vue',
   [['<span>{{ audStats.okSlots }} 个槽位</span>', '<span>0 个槽位</span>']],
   '证据没读出来时那四个数**没有分母**'],

  ['RA3 🔴🔴「没写叙述」被画成「已核对，没有可疑数字」',
   'src/views/ReportsView.vue',
   [["note: '这次没写叙述或没留下调用记录 ⇒ 核对没有执行'",
     "note: '已逐章核对，没有可疑数字'"]],
   '合规清单的「叙述数值核对」必须三态'],

  ['RA4 🔴 产物不能就地下载（只给运行记录 id，人得自己去文件屏翻）',
   'src/views/ReportsView.vue',
   [["<a v-if=\"audit.data.has_file\" class=\"tk-btn\"\n                 :href=\"app.reportRunFileUrl(audHead.id)\" download>下载本次 docx</a>",
     "<span class=\"tk-btn\">下载本次 docx</span>"]],
   '产物要能**当场下载**这一次的 docx'],

  ['RA5 🔴🔴 审计详情里冒出一个可编辑输入框（报告已发出，这里改什么都晚了）',
   'src/views/ReportsView.vue',
   [['<div class="rpt-aud-body">', '<div class="rpt-aud-body"><input v-model="form.name" />']],
   '审计详情**全部只读**'],

  ['RA6 🔴 spec 复制另写一份剪贴板实现（非安全上下文静默失败）',
   'src/views/ReportsView.vue',
   [['audCopied.value = await writeClipboard(specText.value)',
     "audCopied.value = navigator.clipboard ? 'ok' : 'fail'"]],
   'spec 快照要能复制，且走**同一份** `writeClipboard`'],

  ['RZ1 🔴🔴 不碰导出配置也把版式/格式发出去（official 模板被静默降级成 plain）',
   'src/views/ReportsView.vue',
   [["layout: expTouched.value ? expLayout.value : '',",
     'layout: expLayout.value,']],
   '没碰过导出配置 ⇒ 版式/格式必须是**空串**'],

  ['RZ2 🔴 自动目录不再灰（点上去以为能出目录，拿到的文件里没有）',
   'src/views/ReportsView.vue',
   [['<input type="checkbox" checked disabled /> 自动目录',
     '<input type="checkbox" checked /> 自动目录']],
   '自动目录必须灰着并写明原因'],

  ['RZ3 🔴🔴 预览不看数据区间开关（预览上有、导出的 docx 里没有）',
   'src/views/ReportsView.vue',
   [["      include_data_range: expRange.value,\n    })", '    })']],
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

  ['RY1 🔴🔴 普通「预览」直接绑函数（事件对象当参数 ⇒ 每次看数都调一次模型）',
   'src/views/ReportsView.vue',
   [['@click="previewNow(false)"', '@click="previewNow"']],
   '普通「预览」必须 `previewNow(false)`'],

  ['RY2 🔴🔴「连叙述一起预览」被改成普通预览（那个入口永远跑不出数值核对）',
   'src/views/ReportsView.vue',
   [['@click="previewNow(true)"', '@click="previewNow(false)"']],
   '没跑」那一态要给一个**当场跑一次**的入口'],

  ['RY3 🔴 章内告警不再显示可疑数字（只剩一个全局条 ⇒ 人不知道该看哪一章）',
   'src/views/ReportsView.vue',
   [['⚠️ 本章叙述里有数字在数据里找不到出处：{{ previewWarnOf(sec.heading) }}',
     '⚠️ 本章叙述里有数字在数据里找不到出处']],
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
   'src/views/ReportsView.vue',
   [['<span v-if="b.compare.delta === null">上期为 0，不计算变化率</span>',
     '<span v-if="false">上期为 0，不计算变化率</span>']],
   '第三态'],

  ['RC3 🔴 那一行不写列名（读者不知道比的是哪一列）',
   'src/views/ReportsView.vue',
   [['上期对比 ·「{{ b.compare.column }}」：',
     '上期对比：']],
   '比的是哪一列'],

  ['RC4 🔴 对比行的底改成卡片底（深色下与卡同色 ⇒ 静默消失）',
   '../src/octoever/static/css/agent.css',
   [['.rpt-prev-cmp {\n  margin: 2px 0 8px;\n  padding: 4px 8px;\n  font-size: 12px;\n  color: var(--c-text-2);\n  background: var(--c-bg);',
     '.rpt-prev-cmp {\n  margin: 2px 0 8px;\n  padding: 4px 8px;\n  font-size: 12px;\n  color: var(--c-text-2);\n  background: var(--c-surface);']],
   '`--c-bg`'],
]
