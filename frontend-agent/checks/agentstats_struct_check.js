// 结构性核对：「统计」屏（`src/views/AgentStatsView.vue`，2026-10-02 平台化路线图批 4）。
//
// 起因：这一屏是**只读的、超管专属的、全平台口径的**数字面 —— 它只有三件事会出错，
// 而三件都是**静默**的：
//   ① **口径漂了**：端点一旦顺手带上 `tenant_id`，全平台数字会静默变成"我自己的用量"
//      （服务端那句"不取调用者自己的租户"是有意的），而界面上没有任何痕迹；
//   ② **数字骗人**：没有样本时服务端给的是 `0.0` ⇒ 「0 次失败 / 0 次调用」会被画成
//      `占 0%`，读起来是"一次都没失败"；
//   ③ **分桶表跟不上**：服务端多一个失败说法，兜底桶非零却没人报 ⇒ 那批行被静默吞掉。
// 这三件事构建全绿、模板不报错、也**没有任何别的检查看得见**。
//
// ⚠️ 本脚本只读仓库文件，不写任何东西。
// ⚠️ 坑与 `trace_struct_check.js` 同源：静态 `class` 是 prop type 6；带 `v-if` 的元素
//    不是 type 1 而是 type 9（孩子叫 `branches`）—— 只按 type===1 走树会**整棵断掉**。
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
const { parse, compileTemplate } = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

/* ⚠️ 第五个坑（本文件现踩的）：`whitespace:'condense'`（默认）下，**带换行缩进的
   TEXT 节点会被包成 type 12 `TEXT_CALL`**，而不是 type 2 `TEXT` —— 它**没有 `.content`
   字符串**（`.content` 是个 JS 调用节点）。只认 type 2 的话，`<b>甲</b> —— 乙<b>丙</b>`
   里夹着的那两段文字会**整段消失**，摘要读起来像"我漏写了"。原文在 `loc.source` 里。 */
const T = { ROOT: 0, ELEMENT: 1, TEXT: 2, COMMENT: 3, INTERPOLATION: 5, IF: 9, IF_BRANCH: 10, FOR: 11, TEXT_CALL: 12 }

let bad = 0
function assert(cond, msg) {
  if (!cond) { bad++; console.log('  🔴 ' + msg) } else { console.log('  ✅ ' + msg) }
}

/* 变异清单（`node checks/mutate.js checks/agentstats_struct_check.js` 读它）。
   ⚠️ `mutate.js` 是**改真文件再立刻还原文**（无 `/tmp` 副本）；跑之前先 `--preflight`。
   ⚠️ CSS 在**仓根** ⇒ 目标路径带 `../`（`mutate.js` 按 `path.resolve(ROOT, target)` 解析）。 */
const MUTATIONS = [
  ['S1 端点带上 tenant_id（全平台数字静默变成"我自己的用量"）', 'src/stores/app.js',
    [["await api('/api/v1/admin/agent/stats' + (d ? '?days=' + encodeURIComponent(d) : ''))",
      "await api('/api/v1/admin/agent/stats?tenant_id=default' + (d ? '&days=' + encodeURIComponent(d) : ''))"]],
    '不取调用者自己的租户'],
  ['S2 加回 `_silent`（几秒的阻塞统计没有任何"它在算"的反馈）', 'src/stores/app.js',
    [["await api('/api/v1/admin/agent/stats' + (d ? '?days=' + encodeURIComponent(d) : ''))",
      "await api('/api/v1/admin/agent/stats' + (d ? '?days=' + encodeURIComponent(d) : ''), { _silent: true })"]],
    '顶栏进度条'],
  ['S3 兜底桶不再报警（没归类的行被静默吞掉）', 'src/views/AgentStatsView.vue',
    [['<div v-if="otherCount" class="chat-banner warn"', '<div v-if="false" class="chat-banner warn"']],
    '兜底桶'],
  ['S4 原文明细改成渲染计数（分桶的依据没了，只剩数字）', 'src/views/AgentStatsView.vue',
    [['<span class="stv-raw-x">{{ r.text }}</span>', '<span class="stv-raw-x">{{ r.count }}</span>']],
    '原文'],
  ['S5 分桶键名与后端分桶表脱钩（前端自己造桶）', 'src/views/AgentStatsView.vue',
    [['  await_unknown: ', '  await_unknown_x: ']],
    '逐字'],
  ['S6 pct 丢掉分母判据（0 次调用被画成「占 0%」）', 'src/lib/statfmt.js',
    [['  if (!denom) return DASH', '  if (false) return DASH']],
    '分母'],
  ['S7 num 把未知画成 0（"没数据"变成"是零"）', 'src/lib/statfmt.js',
    [["  if (v == null || v === '') return DASH\n  const n = Number(v)\n  return Number.isFinite(n) ? String(n) : DASH",
      "  if (v == null || v === '') return '0'\n  const n = Number(v)\n  return Number.isFinite(n) ? String(n) : '0'"]],
    '未知'],
  ['S8 屏根 class 拼错（样式整屏静默降级）', 'src/views/AgentStatsView.vue',
    [['<div class="stats-view">', '<div class="stats-viewx">']],
    '屏根'],
  /* 🔄 2026-10-05：锚点重挂 —— 三屏骨架当天**合并成一条**（见 S13）之后，
     原来那句独立的 `.stats-view{flex:1;…}` 在工作区里**已经不存在**了 ⇒ 这条变异
     变成**空操作**（"没红"看着像"守住了"，其实什么都没改）。⛔ 别把锚照着 HEAD 那版
     写回去：HEAD 里那条规则在、工作区里不在，写回去就是**下次预检报"一次都没出现"**。 */
  ['S8b CSS 丢了「整屏自己滚」（页面壳跟着滚，与「任务」屏不同形）',
    '../src/octoever/static/css/agent.css',
    [['.stats-view,.skv-view,.ev-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 32px}',
      '.stats-view,.skv-view,.ev-view{flex:1;overflow-y:auto;padding:20px 24px 32px}']],
    '整屏自己滚'],
  ['S9 侧栏那一项没了（屏还在，但没有入口）', 'src/App.vue',
    [["    out.push({ key: 'stats', label: '统计', icon: Icons.activity })\n", '']],
    '统计屏'],
  ['S10 「全平台口径」那句提示删掉（最容易被误读的一条）', 'src/views/AgentStatsView.vue',
    [['<b>这是全平台口径</b> —— 跨所有空间的汇总，<b>不是</b>你当前所在空间的用量。',
      '这里是汇总数字。']],
    '全平台'],
  ['S11 覆盖率缺口那句警告删掉（桶偏小会被读成"最近变好了"）', 'src/views/AgentStatsView.vue',
    [['<p v-if="iterGap > 0" class="stv-note">', '<p v-if="false" class="stv-note">']],
    '跨轮'],
  // 🔴 2026-10-05：锚点**重挂** —— 旧串写的是 `--c-surface`，而 `.stv-raw` 那条早已改成
  //    `--c-surface-alt` ⇒ `--preflight` 报「一次都没出现」，**这条变异其实一直在空转**
  //    （`max-height` 那条判据因此长期没有装置把守）。⛔ 改 CSS 变量名时记得同看这里。
  ['S12 「原文明细」不设高度上限（多几种说法就把下面三节推到几屏之外）',
   '../src/octoever/static/css/agent.css',
    [['.stv-raw{margin-top:10px;border:1px solid var(--c-border);border-radius:var(--radius-sm);overflow-y:auto;max-height:260px;background:var(--c-surface-alt)}',
      '.stv-raw{margin-top:10px;border:1px solid var(--c-border);border-radius:var(--radius-sm);overflow:hidden;background:var(--c-surface-alt)}']],
   '高度上限'],

  /* 🆕 2026-10-05：CSS 去重那条护栏的变异。⚠️ 它改的**不是"坏掉"**，是
     "合并的时候手滑漏了一个" —— 那一屏**整个不滚**，而 build / 12 份检查
     的其余部分 / 短内容下的观感**全绿**（内容不长时与正常一模一样）。 */
  ['S13 三屏骨架合并时漏掉一屏（`.ev-view` 不在选择器表里 ⇒ 那一屏整个不滚）',
   '../src/octoever/static/css/agent.css',
    [['.stats-view,.skv-view,.ev-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 32px}',
      '.stats-view,.skv-view{flex:1;min-height:0;overflow-y:auto;padding:20px 24px 32px}']],
   '漏掉一个前缀'],

  /* 🆕 2026-10-05：七屏标题/说明归一档那两条判据的变异。
     ⚠️ 两条改的**都不是"坏掉"**，是"看起来更省事的那一版"—— 一屏字号与别人不同
     只是"看着有点怪"，build / 其余 15 份检查 / 短内容下的观感**全绿**。
     ⚠️ S15 是**真实发生过的那一次**：全 7 屏的第一遍改完，"标题六条全是 22px"看着
     已经齐了，漏的正是可用能力屏的**说明段**（选择器叫 `.tools-main>p`）。 */
  ['S14 七屏里某一屏的标题退回 20px（"全 7 屏一档"当初就是为了消掉这个）',
   '../src/octoever/static/css/agent.css',
    [['.page-title{font-size:22px', '.page-title{font-size:20px']],
   '七屏的标题只有一档'],
  ['S15 可用能力屏的说明段退回 12px（第一遍按 `h2` 扫时它整个漏在名单外）',
   '../src/octoever/static/css/agent.css',
    [['.tools-main>p{font-size:13px', '.tools-main>p{font-size:12px']],
   // ⚠️ 标签是**断言文案的子串**（`mutate.js` 用 `l.includes(r)` 判红节点）⇒ 改文案
   //    必须同批改这里，否则装置报"红节点没找到"，看着像锚烂了。
   '有说明段的六屏只有一档'],

  /* 🆕 2026-10-05（「布局稍微有点乱」+「加一些图标」）那批的四条。
     ⚠️ 四条改的**都不是"坏掉"**，全是"看起来更省事的那一版"—— 跨列那句手滑写成
     `grid-column:2`、某一张卡／某一节少挂一枚图标、图标键名拼错一个字母。
     四种坏形状的**共同症状**：屏上每一节自己看都正常，build / 其余 15 份检查全绿。
     ⚠️ S19 是四条里最险的一条：`Icons` 是个普通对象，取不存在的键**不抛**，
     `v-html` 拿到 `undefined` 就渲染成空 —— 屏上只是"那个标题前面空了一小截"。 */
  ['S16 两格的行不再跨列（四节的数字右边界差一整列，而每节自己看还都是齐的）',
   '../src/octoever/static/css/agent.css',
    [['.stv-row-v{grid-column:2/-1}', '.stv-row-v{grid-column:2}']],
   '差一整列'],
  ['S17 KPI 卡少挂一枚图标（那一格只比邻居矮一截）', 'src/views/AgentStatsView.vue',
    [['<span class="stv-k-ico" v-html="Icons.statistics"></span>平均轮次', '平均轮次']],
   '一张不落'],
  ['S18 节标题漏挂一枚图标（那一节退回"一排长得一样的东西"）', 'src/views/AgentStatsView.vue',
    [['<span class="stv-h-ico" v-html="Icons.building"></span>', '']],
   '逐个带图标'],
  ['S19 图标键名拼错（`v-html` 取到 `undefined` ⇒ 静默渲染成空，所有闸门全绿）',
   'src/views/AgentStatsView.vue',
    [['<span class="stv-h-ico" v-html="Icons.nodes"></span>',
      '<span class="stv-h-ico" v-html="Icons.nodez"></span>']],
   '缺：nodez'],

  /* 🆕 2026-10-05（刷新不清屏 / 「按空间」可展开）那批的六条。
     ⚠️ 六条改的**都不是"崩掉"**，全是"看起来更省事的那一版"：去掉两处 `if` 守卫
     （代码更短）、键名少写一个字母、标签另起一套、改名时只改了一边、删掉一条以为是
     多余的样式。六种的**共同症状**：屏上一切正常、build 与其余 15 份检查全绿。 */
  ['S20 刷新失败把已有数据降级成整屏错误（"这次没读上"演成"统计坏了"）',
   'src/views/AgentStatsView.vue',
    [["    if (!data.value) state.value = 'error'", "    state.value = 'error'"]],
   '会被演成'],
  ['S21 每次刷新都整屏闪（手上还有数据也换成 spinner）', 'src/views/AgentStatsView.vue',
    [["  if (!data.value) state.value = 'loading'", "  state.value = 'loading'"]],
   '每次切窗口都整屏闪'],
  ['S22 键名少写一个字母 ⇒「按空间」展开永远是空的（看着像"这个空间很干净"）',
   'src/views/AgentStatsView.vue',
    [['const b = (p && p.buckets) || {}', 'const b = (p && p.bucket) || {}']],
   '前端自造分布'],
  ['S23 展开里的桶名另起一套（服务端加桶后这里显示英文键名，而分桶那节照旧正常）',
   'src/views/AgentStatsView.vue',
    [['label: BUCKET_LABELS[k] || k', 'label: String(k)']],
   '英文键名'],
  ['S24 `class="stv-tw"` 改名时只改了一边（子选择器静默失配，三角与缩进一起丢）',
   'src/views/AgentStatsView.vue',
    [['<details v-for="p in perTenant" :key="p.tenant_id || \'(空)\'" class="stv-tw">',
      '<details v-for="p in perTenant" :key="p.tenant_id || \'(空)\'" class="stv-tw-x">']],
   '中间套一层 wrapper'],
  ['S25 以为 `list-style:none` 多余而删掉（每行前面多一个系统三角，build 全绿）',
   '../src/octoever/static/css/agent.css',
    [['.stv-tw>summary{list-style:none;cursor:pointer}', '.stv-tw>summary{cursor:pointer}']],
   '系统三角'],

  /* 🆕 2026-10-21 三处条形图。⚠️ 六条改的**都不是"崩掉"**，全是"看起来更省事的那一版"：
     分母换成总数、零桶也画一条、没有可换招的失败时画一条全绿的、按空间改用全平台分母。
     四种坏形状的共同症状：**数字一个不差、build 全绿**，只有"条"在说假话。
     ⚠️ S26 是这一批最阴的一条：`totals.unfinished` 与 `unfinished_total` **今天逐值相等**
     ⇒ 改完屏上今天完全看不出差别，差别只在服务端将来把某类结局从分桶里拎出去的那一天
     —— 而那一天没有别的判据会报。 */
  ['S26 分桶条的分母换成 `totals.unfinished`（今天两者相等，明天不是）', 'src/views/AgentStatsView.vue',
    [['bar(b.count, unfinishedTotal)', 'bar(b.count, totals.unfinished)']],
   'buckets.unfinished_total'],
  ['S27 零桶也画条（0% 的灰道被读成"有那么一点"）', 'src/views/AgentStatsView.vue',
    [['<span v-if="b.count" class="stv-brow-fill"', '<span class="stv-brow-fill"']],
   '计数为 0 的桶'],
  ['S28 恢复条把"就此结束"并进分母（"没得恢复"被算成"恢复失败"）', 'src/views/AgentStatsView.vue',
    [['bar(af.next_ok, af.pairs)', 'bar(af.next_ok, af.pairs + af.turn_ended)']],
   '分母都是 `pairs`'],
  ['S29 没有可恢复的失败时照样画条（一句"全都恢复成功"的假话）', 'src/views/AgentStatsView.vue',
    [['v-if="af.pairs"', 'v-if="true"']],
   '每次都恢复成功'],
  ['S30 「按空间」的条改用全平台轮次当分母（每个空间的条都缩成一小截）', 'src/views/AgentStatsView.vue',
    [['bar(p.unfinished, p.turns)', 'bar(p.unfinished, totals.turns)']],
   '该空间内'],
  ['S31 `bar()` 丢掉分母判据（0 / 未知被画成 100%，即"全都成功"）', 'src/lib/statfmt.js',
    [["if (!Number.isFinite(n) || !Number.isFinite(d) || d <= 0 || n <= 0) return '0%'",
      "if (!Number.isFinite(n) || !Number.isFinite(d)) return '0%'"]],
   '分母为 0 / 未知'],
  ['S32 「按空间」的行丢了四列模板（表头与条整体左移一格）', '../src/octoever/static/css/agent.css',
    [['.stv-row.tbar{grid-template-columns:minmax(110px,1fr) minmax(60px,1.4fr) 70px 80px}',
      '.stv-row.tbar{display:grid}']],
   '自己的列模板'],

  /* 🆕 2026-10-21 原文明细挂进桶行。⚠️ 两条改的都**不是"崩掉"**：
     S33 每桶都列出**全部**原文（展开任一行看到的东西一模一样，而数字全对）；
     S34 `class` 拼错一个字母（子选择器静默失配 ⇒ 展开区没有底、没有缩进、没有横线，
     但内容是好的，build 全绿）。 */
  ['S33 每个桶都列出**全部**原文（展开任一行看到的一样，数字全对）', 'src/views/AgentStatsView.vue',
    [['texts: reasons.value.filter(r => r.bucket === k),', 'texts: reasons.value,']],
   '按**服务端给的** `r.bucket` 分组'],
  ['S34 桶行的 `class` 拼错（子选择器静默失配：展开区没底、没缩进）', 'src/views/AgentStatsView.vue',
    [['<details v-for="b in bucketRows" :key="b.key" class="stv-bw"',
      '<details v-for="b in bucketRows" :key="b.key" class="stv-bwx"']],
   '挂在 `details` 自己身上'],
  ['S35 没有原文的桶展开成一个空盒子（分不清"是空的"还是"展开坏了"）', 'src/views/AgentStatsView.vue',
    [['<div v-else class="stv-bw-none">这个桶窗口内没有原文。</div>', '']],
   '有话说'],

  /* 🆕 2026-10-21 换招那节的空态。⚠️ 两条都不是"崩掉"，而是**用户当场问「这是个啥玩意」**
     的那一版：窗口里没有可换招的记录时，屏上依旧摆着标题 + 分母说明 + "判不了" + 脚注，
     四行字只说了一个"空"字。 */
  ['S36 换招那节去掉外层门（一次失败都没有的窗口里照样留一块空区域）', 'src/views/AgentStatsView.vue',
    [['<section class="stv-sec" v-if="af.pairs || af.turn_ended">', '<section class="stv-sec">']],
   '整节不出现'],
  ['S37 脚注挪到 `v-if` 分支外面（没有数据的那一屏照样列一串数）', 'src/views/AgentStatsView.vue',
    [['          <p class="stv-af-foot">\n'
      + '            有下一笔（可恢复）{{ af.pairs }} 次；这一轮就此结束（没得恢复）{{ af.turn_ended }} 次，\n'
      + '            其中最后没做完 {{ af.turn_ended_unfinished }} 次。\n'
      + '          </p>\n', ''],
     // ⚠️ 脚注要加在 `v-else` **之后**：加在 `</template>` 与 `v-else` 之间的话，
     // 中间隔了一个兄弟 ⇒ `v-else` 不再紧邻 `v-if` ⇒ 模板编译直接抛错，
     // 装置看到的是"退出码 1 但一条断言都没跑"（那不是断言红了，是文件坏了）。
     ['          这条线<strong>判不了</strong>（不是"每次都恢复成功"）。\n        </p>\n',
      '          这条线<strong>判不了</strong>（不是"每次都恢复成功"）。\n        </p>\n'
      + '        <p class="stv-af-foot">有下一笔（可恢复）{{ af.pairs }} 次</p>\n']],
   '脚注（「有下一笔'],

  /* 🆕 2026-10-21 图标尺寸。⚠️ 四条改的**全都不是"崩掉"**：图标还在、颜色还在、
     位置也还在 —— 只是**大了一圈**（18px 而不是 13/14/15px），
     于是与文字的间距被吃掉、上下也不居中。build 与其余判据一条都看不见。 */
  ['S38 节标题图标只写外层尺寸（行内 18px 照样撑破盒子）', '../src/octoever/static/css/agent.css',
    [['.stv-h-ico svg{width:14px!important;height:14px!important;display:block}',
      '.stv-h-ico svg{display:block}']],
   '压在 svg 自己身上'],
  ['S39 KPI 标签图标同上（18px 的行内尺寸直接压到字上）', '../src/octoever/static/css/agent.css',
    [['.stv-k-ico svg{width:13px!important;height:13px!important;display:block}',
      '.stv-k-ico svg{display:block}']],
   '压到标签字上'],
  ['S40 节标题图标只留盒子尺寸、不居中（图在盒子里浮着）', '../src/octoever/static/css/agent.css',
    [['.stv-h-ico{display:inline-flex;align-items:center;justify-content:center;',
      '.stv-h-ico{']],
   '双向居中'],
  ['S41 口径横幅图标只改统计那一屏（三条横幅尺寸不再一致）', '../src/octoever/static/css/agent.css',
    [['.stv-scope-ico svg,.skv-scope-ico svg,.ev-scope-ico svg{', '.stv-scope-ico svg{']],
   '三个选择器**同一条规则'],

]

const OVERRIDE = process.argv.slice(2)
let ovIdx = 0
function compile(file) {
  if (OVERRIDE[ovIdx]) file = OVERRIDE[ovIdx++]
  const src = fs.readFileSync(file, 'utf8')
  const { descriptor, errors } = parse(src, { filename: file })
  if (errors.length) { console.log('SFC 解析错：', errors); process.exit(1) }
  const r = compileTemplate({ source: descriptor.template.content, filename: file, id: 'check' })
  if (r.errors && r.errors.length) { console.log('模板编译错：', r.errors); process.exit(1) }
  return { ast: r.ast, src }
}

function exprOf(n) {
  if (!n) return ''
  if (n.loc && typeof n.loc.source === 'string') return n.loc.source
  if (typeof n.content === 'string') return n.content
  if (Array.isArray(n.children)) return n.children.map(exprOf).join('')
  return ''
}
function classes(node) {
  const p = (node.props || []).find(p => (p.type === 6 || p.type === 7) && p.name === 'class')
  return p ? String((p.value && p.value.content) || '') : ''
}
function hasClass(node, cls) { return classes(node).split(/\s+/).includes(cls) }
function* walk(node) {
  yield node
  const kids = []
  if (Array.isArray(node.children)) kids.push(...node.children)
  if (Array.isArray(node.branches)) kids.push(...node.branches)
  for (const c of kids) yield* walk(c)
}
function find(ast, cls) {
  for (const n of walk(ast)) if (n.type === T.ELEMENT && hasClass(n, cls)) return n
  return null
}
/** 直接会渲染成**子元素**的那些（剥掉 v-if / v-for 包装层）。 */
function elementsOf(node) {
  const out = []
  const kids = []
  if (Array.isArray(node.children)) kids.push(...node.children)
  if (Array.isArray(node.branches)) for (const b of node.branches) kids.push(...(b.children || []))
  for (const c of kids) {
    if (c.type === T.ELEMENT) out.push(c)
    else if (c.type === T.IF || c.type === T.IF_BRANCH || c.type === T.FOR) out.push(...elementsOf(c))
  }
  return out
}
/** 收「带 `v-if` 的元素 + 它的条件原文」。
 *  🔴 元素的 `v-if` 在 AST 里**不是一个 prop** —— 它把元素包成 type 9 的 IF 节点，
 *  条件挂在 `branch.condition` 上（元素自己只剩静态 class）。⚠️ 只 yield IF 并遍历
 *  它的 `branches`，⛔ 别把 IF_BRANCH 也当一遍（walk 会把两者都走一遍 ⇒ 重复计数）。 */
function condChildrenOf(ast, cls) {
  const out = []
  for (const n of walk(ast)) {
    if (n.type !== T.IF) continue
    for (const b of (n.branches || [])) {
      const cond = exprOf(b.condition)
      if (!cond) continue
      for (const c of elementsOf(b)) if (hasClass(c, cls)) out.push({ el: c, cond })
    }
  }
  return out
}
/* 🔴 断言消息里只放**摘要**，⛔ 别 `JSON.stringify(整棵子树)` —— 一条 40KB 的消息会把
   stdout 管道塞满，而 `process.exit()` 在管道下会丢掉未刷出的尾部 ⇒ 装置眼里
   "报了红"与"没报红"一模一样（`false-green-test-traps` 第 24 条的另一个入口）。 */
function textSummary(node, limit = 140) {
  const parts = []
  for (const n of walk(node)) {
    if (n.type === T.TEXT && typeof n.content === 'string') parts.push(n.content)
    else if (n.type === T.TEXT_CALL) parts.push((n.loc && n.loc.source) || '')
    else if (n.type === T.INTERPOLATION) parts.push('{{ ' + exprOf(n.content) + ' }}')
  }
  return parts.join('').replace(/\s+/g, ' ').trim().slice(0, limit)
}

console.log('【统计屏 · AgentStatsView.vue】')
const view = compile('src/views/AgentStatsView.vue')
const appv = compile('src/App.vue')

// ── ① 屏根与样式锚点 ────────────────────────────────────────────────
assert(!!find(view.ast, 'stats-view'), '模板里有 `.stats-view`（屏根）')
assert(!!find(view.ast, 'stv-scope'), '模板里有 `.stv-scope`（全平台口径提示）')
assert(!!find(view.ast, 'stv-grid'), '模板里有 `.stv-grid`（四格 KPI）')

const css = fs.readFileSync(path.join(REPO, 'src/octoever/static/css/agent.css'), 'utf8')
/* 🔴 2026-10-05：锚点从「文件里第一处 `.stats-view` 字样」收成「**行首**即
   `.stats-view`」。旧写法非锚定，会从**注释里**第一次提到这个类名的地方开始，
   一路扫到下一个 `{` —— 于是"读哪条规则的规则体"取决于它前面**有没有注释提到它**。
   它一直侥幸对，只是因为在那条骨架规则之前恰好没人写过这三个字；一旦写了（当天
   在 `.main` 上方补的七屏画布注释就提到了），读到的就变成**另一条规则**，症状是
   "整屏自己滚"凭空报红、而 CSS 一个字没改。同 SKIN 那段的口径：行首即锚点。 */
const rootRule = /^\.stats-view[^{}]*\{([^}]*)\}/m.exec(css)
assert(!!rootRule, '`agent.css` 里有 `.stats-view` 规则')
assert(!!rootRule && /overflow-y:auto/.test(rootRule[1]) && /min-height:0/.test(rootRule[1]),
  '整屏自己滚（`overflow-y:auto` + `min-height:0`）—— 与「任务」屏同形，⛔ 别改成外层滚')
/* 🔴 「三屏共用一份规则」的护栏（🆕 2026-10-05 的 CSS 去重）。
   合并最危险的失效是**漏掉一个选择器**：屏幕骨架漏掉一屏 ⇒ 那一屏**整个不滚**
   （父不滚、子也不滚 ⇒ 内容顶破外层被裁），而 build / 语法 / 短内容下的观感
   **全不报错**。⛔ 别把这条读成"样式表里有这些类名"——它读的是**选择器表**。
   ⚠️ 取法是「**行首即锚点**、取整行」：所以那几条合并规则必须让锚点**顶格**。
   这里刻意用 `startsWith` 而不是 `indexOf`：`indexOf` 会先命中**注释里**对类名的
   引用（合并说明里一定写得到那些类名）⇒ 判据恒绿，正是第 25 条假绿陷阱的形状。 */
const SKIN = [
  ['.stats-view', ['.stats-view', '.skv-view', '.ev-view'], '屏幕骨架'],
  ['.stv-scope', ['.stv-scope', '.skv-scope', '.ev-scope'], '口径横幅'],
  ['.stv-scope-ico', ['.stv-scope-ico', '.skv-scope-ico', '.ev-scope-ico'], '横幅图标'],
  // 🔄 2026-11-07（全局 UI 批 1）：三屏那条**末尾追加了** `.ext-dim`（四类并一行，
  //   整句解释统一 12px；`.tk-dim` / `.tk-meta` 是 11px 的元数据档，刻意没并）。
  //   锚点仍是行首 `.stv-dim`。⛔ 别把某一屏拆出去单写：拆走 = 那一屏的灰字掉回继承档
  //   （13px），而构建与短内容下的观感全看不出来。
  ['.stv-dim', ['.stv-dim', '.skv-dim', '.ev-dim'], '次要文字'],
  ['.skv-h-act', ['.skv-h-act', '.ev-h-act'], '卡头靠右那颗'],
]
const skinBad = []
for (const [anchor, want, what] of SKIN) {
  const line = css.split('\n').find(l => l.startsWith(anchor))
  if (!line) { skinBad.push(what + ' 那一行没了'); continue }
  for (const w of want) if (line.indexOf(w) < 0) skinBad.push(what + ' 少了 ' + w)
}
assert(skinBad.length === 0,
  '三屏共用的五条规则：**合并之后每个前缀都还在选择器表里**（漏掉一个前缀 = 那一屏'
  + '整个不滚 / 那条提示没样式，而构建与短内容下全看不出来）'
  + (skinBad.length ? '：' + skinBad.join('；') : ''))

/* 🆕 2026-10-05：**全模块七屏的标题只有一档**（h2 **22px**）、**有说明段的六屏**说明 **13px**。
   缘起（用户两次）：「这个技能管理的标题字体好像和其他的 tab 页的标题不一致是不是」
   →「目前所有 tab 页的标题字体大小一致了吗」。查下来本屏与「外部工具」是 22/13、
   其余五屏 20/12 ⇒ 用户拍板**全 7 屏统一到 22/13**。
   🔴 为什么这条判据住在**本文件**：本屏（统计）只是七屏之一，而"七屏同档"是**跨屏**
   不变式 —— 上面那张 `SKIN` 表已经在做同一件事（跨屏共用规则的护栏），归在一起。
   🔴 **标题那半扫全文件**、⛔ 不按屏点名白名单：白名单的下场就是这一轮真实发生的
   —— 第一遍只按 `h2` 规则扫，六条 `h2` 全在名单里，看着"全对"；**漏的是说明那半**：
   `.tools-main>p`（可用能力屏的说明段，选择器写的是 `.tools-main` ⛔ 不是
   `.tools-view`）字号还停在 12px，而它在**按屏点名**的名单里根本没有位置。
   ⚠️ 标题那半唯一的排除项是 `.answer .md h1,h2,h3`（**回答正文里的 markdown 标题**，
   15px）：它长得也是 `h2`，但那是**内容样式**不是屏标题 —— 归进来就等于要求模型写的
   h2 变 22px。判据里必须**逐字**排除它，⛔ 不是"排除所有 15px"。
   ⚠️ 扫的是"选择器里出现过 `h2`"的规则 ⇒ 先**去掉注释**再扫（合并说明里必然写得到
   这些选择器，不去注释会命中注释里的引用 ⇒ 判据恒绿，正是第 25 条假绿陷阱的形状）。
   ⚠️ 环境块（`@media`）里那份是**扁平**扫进来的：本文件三处 `@media`
   （`agent.css` 的 `:672/:851/:976`）都**不含 `h2` 规则**，所以今天等价；哪天在窄屏
   那一档里写一条 `h2` 字号，这里会把它读成「`@media …` 的规则体」而**看不到** ——
   那时必须换成分层解析，⛔ 别只把 `>= 5` 那个下限调大（它拦不住"吞掉一条"）。
   ⚠️ 说明那半**只能点名**（`.cfg-in p` 12px / `.stv-more p` 11px / `.tools-main>p`
   之外的那些是正文与卡片里的 `<p>`，不是屏说明）⇒ 四条规则，覆盖六屏。
   🔴 2026-10-05 起**「对话」不在其中**：用户点掉了那一屏的副标题，`.chat-head p`
   连同它的消费者一起删（详见 `ChatView.vue` 的 `.chat-head` 上方）。⛔ 别只撤这一项
   而把 CSS 规则留着 —— 那会变成"断言一条没人渲染的规则"，被测对象没了、断言照旧绿。 */
const cssNoCmt = css.replace(/\/\*[\s\S]*?\*\//g, '')
const h2Rules = [...cssNoCmt.matchAll(/([^{}]+)\{([^}]*)\}/g)]
  .map(m => [m[1].trim().replace(/\s+/g, ' '), m[2].replace(/\s+/g, ' ').trim()])
  .filter(([s]) => /h2/.test(s) && !/\.answer \.md h2/.test(s))
/* 🔄 2026-11-07（全局 UI 批 1）：五屏的标题规则收成**共用壳** `.page-title`，
   文件里带 `h2` 的规则只剩三屏带布局的那三条（外部工具 / 可用能力 / 报告）。
   ⇒ 判据改成**两半一起判**：共用壳 22px（这一半才是现在的大头），
   剩下三条 h2 规则也条条 22px（它们没被壳接管，谁都可能下次被改成 20）。 */
const pageTitle = /^\.page-title\{([^}]*)\}/m.exec(cssNoCmt)
const h2Off = h2Rules.filter(([, b]) => !/font-size:22px/.test(b))
  .map(([s, b]) => s + ' ⇒ ' + ((/font-size:[^;]*/.exec(b) || ['（没写 font-size）'])[0]))
assert(h2Rules.length >= 3 && h2Off.length === 0
  && !!pageTitle && /font-size:22px/.test(pageTitle[1]),
  '🔴 七屏的标题只有一档（h2 **22px**：共用壳 `.page-title` + 扫全文件所有带 `h2` 的规则，'
  + '除 `.answer .md h2` 那条回答正文的 markdown 标题（15px，刻意排除）外**条条都是 22px**）—— '
  + '新加一屏写成别的字号会当场红，⛔ 别只改其中一屏（实得 h2 ' + h2Rules.length + ' 条、'
  + '共用壳 ' + (pageTitle ? '在' : '**没了**') + '：'
  + (h2Off.length ? h2Off.join('；') : '全对') + '）')

const INTRO_P = [
  // ⚠️ 「对话」那一项（`.chat-head p`）**2026-10-05 已撤** —— 见上面那段说明。
  // 🔄 2026-11-07（全局 UI 批 1）：任务 / 文件 / 统计 / 技能管理 / 效果评估 五屏的说明段
  //   收成**共用壳** `.page-intro`（原先三条按屏写的规则已删）。可用能力与外部工具两条
  //   保留：前者还带 `flex:none`（它是 `.tools-main` 里"不跟着清单伸缩"的一节）。
  ['.tools-main>p', ['.tools-main>p'], '可用能力'],
  ['.ext-body>p', ['.ext-body>p'], '外部工具'],
  ['.page-intro', ['.page-intro'], '任务 / 文件 / 统计 / 技能管理 / 效果评估'],
]
const introBad = []
for (const [anchor, want, what] of INTRO_P) {
  const line = cssNoCmt.split('\n').find(l => l.startsWith(anchor))
  if (!line) { introBad.push(what + ' 那条没了'); continue }
  for (const w of want) if (line.indexOf(w) < 0) introBad.push(what + ' 少了 ' + w)
  const sz = (/font-size:([^;]+)/.exec(line) || [, ''])[1]
  if (sz !== '13px') introBad.push(what + ' 是 ' + (sz || '没写') + '（应为 13px）')
}
assert(introBad.length === 0,
  '🔴 有说明段的六屏只有一档（**13px**：可用能力 / 外部工具 / 任务 / '
  + '统计·技能管理·效果评估 三条共用一条规则 —— 四条规则覆盖六屏；'
  + '⚠️ 对话屏 2026-10-05 起**没有说明段**，故不在其中）'
  + (introBad.length ? '：' + introBad.join('；') : ''))

/* 🆕 2026-10-05：「原文明细」要有**高度上限**。它一行一种失败说法，服务端多几种
   就把下面「覆盖率 / 失败之后换招了吗 / 按空间」三节推到几屏之外 —— 而那三节
   与这份明细是**同一次阅读里**要一起看的东西（判据在那三节里，明细只负责指路）。
   同一条形状在 `.ev-pick` 里已经解过（`max-height` + 内部滚），理由逐字通用。 */
/* ⚠️ 必须**从行首**锚定：2026-10-21 起多了一条 `.stv-bw .stv-raw{…}`（嵌套在展开区里
   的那份，只覆盖边距/底色），它写在这条基类**前面** ⇒ 不锚行首的话 `exec` 抓到的是
   那条覆盖规则，`max-height` 这条判据就会**恒红**（而基类其实还在）。 */
const rawRule = /^\.stv-raw\{([^}]*)\}/m.exec(css)
assert(!!rawRule && /max-height:/.test(rawRule[1]) && /overflow-y:auto/.test(rawRule[1]),
  '「原文明细」有高度上限（`max-height` + 内部滚）—— 否则多几种失败说法就把下面三节推到几屏之外')

// ── ①′ 🆕 2026-10-05 分节卡片与图标（用户：「加一些图标之类的，布局稍微有点乱」）──

/* 🔴 四节的**数字右边界必须齐**。真身：`.stv-row` 是三列（`1fr 90px 90px`），而
   「分桶 / 覆盖率 / 换招」三节的行只填两格（名 + 值）⇒ 数字停在距右边缘**一整列**处；
   「按空间」三格填满 ⇒ 顶到最右边。**四节差了一整列**，而每一节自己单独看都是齐的
   —— 只有把它们上下对比才看得出来，构建 / 其余 15 份检查 / 单节观感**全绿**。
   ⚠️ 两条**一起**判：上面那条守"「按空间」那张三列表的骨架还在"，下面那条守"两格的
   行跨到最后一列"。少任何一条，另一半都能被"顺手统一"掉而没人发现。 */
const stvRowRule = /\.stv-row\{([^}]*)\}/.exec(cssNoCmt)
const stvRowV = /\.stv-row-v\{([^}]*)\}/.exec(cssNoCmt)
/* ⚠️ 归一是 `\s+` → **一个空格**，⛔ 不是 → 空串：那条规则体是**跨两行**写的
   （`grid-template-columns` 在第一行、`padding` 在第二行），抹掉全部空白会把
   `1fr 90px 90px` 一起压成 `1fr90px90px` ⇒ 判据去找一个不存在的串、**恒红**。
   我第一版正是这么写的，实测报红。 */
assert(!!stvRowRule && /grid-template-columns:1fr 90px 90px/.test(stvRowRule[1].replace(/\s+/g, ' ')),
  '`.stv-row` 仍是三列（`1fr 90px 90px`）—— 它是「按空间」那张三列表的骨架')
assert(!!stvRowV && /grid-column:2\/-1/.test(stvRowV[1].replace(/\s+/g, ' ')),
  '🔴 两格的行里那个值**跨到最后一列**（`.stv-row-v{grid-column:2/-1}`）—— 少了它，'
  + '四节的数字右边界差一整列，而每一节自己看都是齐的')

// ── ①″ 🆕 2026-10-21 三处条形图（用户：「统计页，我觉得文字太密了」）──────
/* 🔴 这一批的坏形状**全是静默的**：分母换错 ⇒ 条长与数字各自都"对"，只有"哪条最长"
   错了；零桶照样画条 ⇒ 屏上多出一排"很小"的灰道（被读成"有量"）；没有可换招的失败时
   也画条 ⇒ 一句"全都换招成功"的假话；「按空间」用全平台轮次当分母 ⇒ 每个空间的条都
   缩成一小截，而三列数字仍然全对。
   ⚠️ 所以判据钉的是**分母是谁**，⛔ 不是"页面上有没有一条 bar" —— 后者随便换个变量都绿
   （`false-green-test-traps` 第 25 条：判据被邻居喂饱）。
   ⚠️ 另三条守的是"条不能替代数字"：每一处条旁边都留着原来的数值（⛔ 为省行数删数字）。 */
assert(/class="stv-brow"/.test(view.src) && /v-for="b in bucketRows"/.test(view.src),
  '分桶那八行仍是**逐桶**渲染的条行（`v-for="b in bucketRows"` + `.stv-brow`）')
assert(/bar\(b\.count, unfinishedTotal\)/.test(view.src),
  '🔴 分桶条的分母是 `buckets.unfinished_total`（⛔ 不是 `totals.unfinished`，也不是"当前最大值"）'
  + ' —— 按最大值缩放会让每次刷新后的条**不可比**，而屏上没有任何数字会变')
assert(/<span v-if="b\.count" class="stv-brow-fill"/.test(view.src),
  '🔴 计数为 0 的桶**不画条**（`v-if="b.count"`）—— 一条 0% 的灰道会被读成"有那么一点"，'
  + '而"这一桶是空的"正是分桶表要表达的事')
/* 🆕 2026-10-21：原文明细挂到**它自己那一桶**的行上（用户：「放在上方图表名称」）。
   🔴 分组键必须是**服务端给的** `r.bucket`：前端按前缀自己分类是第二份分类表，
   而 `_REASON_BUCKETS` 改一个字之后它不会跟着改 —— 症状是"展开每一桶都只有一部分原文"，
   build 与所有数字仍然全绿。 */
assert(/r\.bucket === k/.test(view.src),
  '🔴 原文明细按**服务端给的** `r.bucket` 分组（⛔ 不是前端按前缀再分一次）')
assert(/<details[^>]*class="stv-bw"/.test(view.src),
  '分桶每行是 `<details class="stv-bw">`（原文点开看）—— class 必须挂在 `details` 自己身上，'
  + 'CSS 那几条是子选择器，中间套一层 wrapper 就静默不匹配')
assert(/v-else class="stv-bw-none"/.test(view.src),
  '🔴 没有原文的桶展开后**有话说**（"这个桶窗口内没有原文"）—— 空盒子会让人分不清'
  + '"这一桶是空的"还是"展开坏了"（同 `.stv-tb-none` 那条）')
assert(/bar\(af\.next_ok, af\.pairs\)/.test(view.src) && /bar\(af\.next_fail, af\.pairs\)/.test(view.src),
  '🔴 恢复条两段条的**分母都是 `pairs`**（有下一笔的失败次数）—— ⛔ 别把 `turn_ended` '
  + '并进分母：那等于把"没得恢复"算成"恢复失败"，两者处置方向相反')
assert(/v-if="af\.pairs"/.test(view.src) && /v-else class="stv-af-none"/.test(view.src),
  '🔴 没有可恢复的失败时**不画条**，并明说"判不了"（⛔ 不是画一条全绿的条 = "每次都恢复成功"）')
assert(/<section class="stv-sec" v-if="af\.pairs \|\| af\.turn_ended">/.test(view.src),
  '🔴 窗口内一次工具失败都没有时**整节不出现**（门是 `af.pairs || af.turn_ended`）—— '
  + '换成 `v-if="true"` 就是在没有失败的那一屏上留一块"什么都没有"的区域：'
  + '读的人会以为这条线在报"零"，而实际是这一屏压根没东西可报')
const afIf = view.src.indexOf('<template v-if="af.pairs">')
const afEnd = afIf < 0 ? -1 : view.src.indexOf('</template>', afIf)
const afElse = view.src.indexOf('<p v-else class="stv-af-none">')
assert(afIf > -1 && afEnd > afIf && afElse > afEnd,
  '🔴 空态那句是 `v-if` 分支**之后的 `v-else`**（`<p v-else class="stv-af-none">`）—— '
  + '两者不是兄弟的话它永远不会出现，而"0 次恢复"那一屏又会退回四行字')
assert(afIf > -1 && afEnd > afIf && /stv-af-foot/.test(view.src.slice(afIf, afEnd)),
  '🔴 脚注（「有下一笔（可恢复）N 次；这一轮就此结束 M 次…」）在 `v-if="af.pairs"` 分支**里面** —— '
  + '留在外面的话，没有数据时它照样渲染，屏上就是一串没人问的数（用户原话：「这是个啥玩意」）')
assert(/bar\(p\.unfinished, p\.turns\)/.test(view.src),
  '🔴「按空间」的条长是**该空间内**的比例（分子分母都在同一行）—— 换成全平台轮次当分母，'
  + '每个空间的条都会缩成一小截，而三列数字仍然全对')
const tbarRule = /\.stv-row\.tbar\{([^}]*)\}/.exec(cssNoCmt)
assert(!!tbarRule && /grid-template-columns:/.test(tbarRule[1]),
  '`.stv-row.tbar` 有自己的列模板（空间 / 条 / 轮次 / 做不完）—— 少了它，表头那两格与'
  + '每行的条会整体左移一格（`.stv-row` 本体仍是覆盖率 / 换招两节在用的三列）')
const browTrack = /\.stv-brow-track\{([^}]*)\}/.exec(cssNoCmt)
assert(!!browTrack && /height:/.test(browTrack[1]) && /background:/.test(browTrack[1]),
  '分桶条有**可见的轨道**（高度 + 底色）—— 只画填充段的话，短条与"没有条"分不出来')


/* 🔴 八枚图标。这里守的是**两件都静默**的事：
   ① `v-html="Icons.<拼错的名字>"` ⇒ Vue 把它求值成 `undefined` ⇒ **什么都不渲染**：
      图标没了，而 build / 模板编译 / 其余 15 份检查**全绿**（`Icons` 是个对象，
      取不到键返回 `undefined`，不抛、也不在控制台留任何痕迹）；
   ② "少挂一枚" —— 四张卡里少一枚，或某一节标题漏了图标，屏上只是"那块看着有点空"。
   ⚠️ 数的是**接线形态**（`v-html="Icons.x"`），⛔ 不数裸串 `Icons.` —— 注释里会写到
   这些键名（`icons.js` 那段选形记录、本屏模板里那两段说明），裸串会被一起数进去
   ⇒ 判据恒红（`skillsupload_struct_check.js` 里 `cube` 那条踩过同一个坑）。 */
const wiredIcons = [...view.src.matchAll(/v-html="Icons\.([A-Za-z0-9_]+)"/g)].map(m => m[1])
const iconsSrc = fs.readFileSync(path.join(ROOT, 'src/components/icons.js'), 'utf8')
const iconMissing = wiredIcons.filter(n => !new RegExp('^\\s{2}' + n + ':', 'm').test(iconsSrc))
assert(iconMissing.length === 0,
  '模板里每个 `v-html="Icons.X"` 都能在 `icons.js` 里取到**同名键**（取不到 ⇒ 静默渲染成空，'
  + '图标没了而所有闸门全绿）' + '（缺：' + iconMissing.join('、') + '）')
const kIco = (view.src.match(/class="stv-k-ico"/g) || []).length
assert(kIco === 4,
  '🔴 四张 KPI 卡**一张不落**都挂了图标（实测 ' + kIco + ' 枚）—— 少一枚，那一格就只比'
  + '邻居矮一截，没有任何别的判据看得见')
const hIco = (view.src.match(/class="stv-h-ico"/g) || []).length
assert(hIco === 4,
  '🔴 四个节标题**逐个带图标**（实测 ' + hIco + ' 枚）—— 少一枚，那一节就退回'
  + '"一排长得一样的东西"，正是这批要消掉的形状')

/* 🔴 2026-10-21（用户：「各类小标题前方的 svg 与标题文字没有间距，而且没有水平垂直
   （居中）」）。根因不是 gap 写小了 —— `icons.js` 的 `I()` 给**每枚 svg** 发的是
   **行内** `style="width:18px;height:18px;vertical-align:middle"`：行内样式压过一切
   不带 `!important` 的选择器 ⇒ 只在外层 span 上写 13/14/15px **一个字都不生效**，
   真正画出来的还是 18px —— 向右溢出 2~2.5px 把 `gap` 吃掉（"贴在一起"）、
   上下各溢出同样多（`align-items:center` 居中的是那个小盒子，不是里面的图）。
   ⚠️ 尺寸不落到 `svg` 上并带 `!important` 的话，build / 模板编译 / SSR / 其余判据
   **全都看不见**（同 `.think-ico svg` / `.fl-ico svg` 那一族的理由）。 */
const hIcoSvgRule = /\.stv-h-ico svg\{([^}]*)\}/.exec(cssNoCmt)
assert(!!hIcoSvgRule && /width:14px!important/.test(hIcoSvgRule[1])
  && /height:14px!important/.test(hIcoSvgRule[1]),
  '🔴 `.stv-h-ico svg` 用 `!important` 把尺寸压在 svg 自己身上 —— `I()` 发的是**行内** 18px，'
  + '只写外层 span 是一句空话（图标照样撑破盒子：右侧吃掉与文字的间距、上下不居中）')
const hIcoRule = /\.stv-h-ico\{([^}]*)\}/.exec(cssNoCmt)
assert(!!hIcoRule && /display:inline-flex/.test(hIcoRule[1])
  && /align-items:center/.test(hIcoRule[1]) && /justify-content:center/.test(hIcoRule[1]),
  '🔴 `.stv-h-ico` 自己是 `inline-flex` + 双向居中 —— 盒子必须"刚好包住图"，'
  + '否则 `align-items:center` 居中的是一个空壳，图在旁边浮着')
const kIcoSvgRule = /\.stv-k-ico svg\{([^}]*)\}/.exec(cssNoCmt)
assert(!!kIcoSvgRule && /width:13px!important/.test(kIcoSvgRule[1])
  && /height:13px!important/.test(kIcoSvgRule[1]),
  '🔴 `.stv-k-ico svg` 同一条：KPI 标签那枚 13px 的行内 18px 图标，'
  + '在 `--space-2`（6px）的 gap 下直接压到标签字上（用户看到的就是"没有间距"）')
const scopeIcoSvgRule = /\.stv-scope-ico svg,\.skv-scope-ico svg,\.ev-scope-ico svg\{([^}]*)\}/.exec(cssNoCmt)
assert(!!scopeIcoSvgRule && /width:15px!important/.test(scopeIcoSvgRule[1])
  && /height:15px!important/.test(scopeIcoSvgRule[1]),
  '🔴 三屏那条口径横幅的图标也一样（15px 盒子 + 行内 18px）—— 三个选择器**同一条规则**：'
  + '只改其中一屏 ⇒ 三条横幅尺寸各不相同，而它们的内容恰恰是"同一件事的三种口径"')

// ── ② 「全平台口径」必须说出来（最容易被误读的一条）────────────────
const scope = find(view.ast, 'stv-scope')
const scopeTxt = scope ? textSummary(scope) : ''
assert(/全平台/.test(scopeTxt), '提示里明写「全平台」')
assert(/不是/.test(scopeTxt) && /空间/.test(scopeTxt), '提示里明写「不是你这个空间的」（只写"全平台"不够，读的人会当客套）')

// ── ③ 三态：⛔ 别让「还没读到」渲染成「一条都没有」──────────────────
assert(/state === 'loading'/.test(view.src) && /state === 'error'/.test(view.src),
  '三态齐全（loading / error / ok）—— 统计面上一排 `0` 与"真的没有失败"长得一样')
assert(/v-if="!turns"/.test(view.src),
  '空态的门是 `!turns`（窗口内 0 行）⛔ 不是 `!data`：`data` 有值但 `turns` 为 0 时画的是一整屏 `0`，会被读成"系统很健康"')
assert(/cov\.truncated/.test(view.src), '采样被截断时说出来（否则下面所有比例都是子集上的比例）')

// ── ④ 分桶：键名逐字等于服务端，兜底桶非空必报 ──────────────────────
const statsPy = fs.readFileSync(path.join(REPO, 'src/octoever/agent/stats.py'), 'utf8')
const serverBuckets = [...statsPy.matchAll(/^\s*\("([^"]+)", "([a-z_]+)"\),?$/gm)].map(m => m[2])
const otherBucket = (/OTHER_BUCKET = "([a-z_]+)"/.exec(statsPy) || [, ''])[1]
assert(serverBuckets.length >= 5, '从 `stats.py::_REASON_BUCKETS` 里读到 ' + serverBuckets.length + ' 个桶名')
for (const b of [...serverBuckets, otherBucket]) {
  assert(!!b && new RegExp('^\\s{2}' + b + ': ', 'm').test(view.src),
    '分桶键名 `' + b + '` 与后端逐字一致（⛔ 前端不自己造桶，也不改名）')
}
assert(/v-if="otherCount"/.test(view.src),
  '兜底桶非空**必报**（`v-if="otherCount"`）—— 它非零只说明后端多了个失败说法而分桶表没跟上')
const rawX = find(view.ast, 'stv-raw-x')
assert(!!rawX && /r\.text/.test(exprOf(rawX)), '分桶旁边给出**轮次原文**（主判据是文案，不是数值）')

// ── ⑤ 覆盖率缺口必须说（0 不等于"没问题"，也可能等于"判不了"）──────
/* ⚠️ 判据走 **AST**（找那个**带 `v-if`** 的 `<p class="stv-note">`），⛔ 不是拿整份
   源码去 `/v-if="iterGap > 0"/` —— 同一份模板里**上面那一行**还有一个同名的 `v-if`
   （`.stv-gap` 那个「（N 条没有）」），源码级正则在那一处命中之后**照样判绿**，
   于是"把这条警告关掉"永远抓不住（`false-green-test-traps` 第 25 条：断言命中了
   同一个切片里的**邻居**）。本条第一版正是这么写错的 —— 实测变异 S11 **不红**。 */
const gapNote = condChildrenOf(view.ast, 'stv-note').find(x => /iterGap/.test(x.cond) && /跨轮/.test(textSummary(x.el)))
assert(!!gapNote,
  '有轮号的行不足时，那条**带 `v-if`** 的说明里明说「跨轮 / 分组口径只覆盖 …」—— 否则桶偏小会被读成"最近变好了"')

// ── ⑤′ 🆕 2026-10-05 刷新不清屏 / 「按空间」可展开 ────────────────────

/* 🔴 刷新或改窗口时**不许把已有数据清掉**。真身是 `load()` 开头无条件的
   `state.value = 'loading'` 与 `catch` 里无条件的 `state.value = 'error'` ——
   数字明明还在手上，却因为"这次没读上"整屏降级成 spinner / 错误页。
   ⚠️ 两条**分开判**：只守 `error` 那侧，"每次切窗口整屏闪一下"照旧；只守
   `loading` 那侧，"刷新失败把好数据清空"照旧。两处修法是同一个 `if`，但症状与
   后果完全不同，所以各要一条自己的变异。 */
assert(/if \(!data\.value\) state\.value = 'loading'/.test(view.src),
  '🔴 整屏 loading **只在手上没有数据时**出现（`if (!data.value)`）—— 否则每次切窗口'
  + '都整屏闪一次，而屏幕上本来就有能看的数字')
assert(/if \(!data\.value\) state\.value = 'error'/.test(view.src),
  '🔴 刷新失败**不把已有数据降级成整屏错误**（`if (!data.value)`）—— 少了它，'
  + '"这次没读上"会被演成"统计坏了"，而手里那些数字还是好的、也还能用')

/* 🔴 「按空间」那行说的是"哪个空间做不完多"，读的人下一个问题必然是"卡在哪" ——
   而答案（`per_tenant[].buckets`）服务端**每个空间都算好了**，只是前端从没读过。
   ⚠️ 这条守的是"读的是**服务端那份**"，⛔ 不是"页面上有个能点开的东西"：前端自己
   按 `unfinished` 造一套分布，长得一模一样、数字却是编的，而这屏存在的理由正是
   "先有数字，再谈架构"。 */
assert(/\bp\.buckets\b/.test(view.src),
  '🔴「按空间」展开读的是服务端算好的 `per_tenant[].buckets`（⛔ 不是前端自造分布）')
/* ⚠️ 认的是 `|| k` 那个**回落**，⛔ 不是裸的 `BUCKET_LABELS[k]`：上面 `bucketRows`
   里**早就有**一模一样的 `label: BUCKET_LABELS[k],` —— 只写键名的话，这条判据会被
   邻居那一行喂饱，"展开里另起一套标签"照旧绿（本轮实测 S23 正是这么不红的，
   `false-green-test-traps` 第 25 条）。 */
assert(/label: BUCKET_LABELS\[k\] \|\| k/.test(view.src),
  '展开里的桶名走**同一张** `BUCKET_LABELS`（且对认不出的键回落成键名，⛔ 不是空白）'
  + ' —— 另造一套的话，服务端加桶时这里显示成英文键名，而上面分桶那一节照旧正常，'
  + '两处不一致没有任何判据看得见')

/* 🔴 展开用 `<details>`（与 `.stv-more` / `.skv-help` 同族），且 `class="stv-tw"` 必须
   挂在 `<details>` **自己**身上：CSS 那几条都是子选择器，中间套一层 wrapper（或改名时
   只改了一边）就静默不匹配 —— 三角、指针、缩进一起丢，而 build 与其余 15 份检查全绿
   （`.skv-help` / `.ext-fold` / `.proc` / `.cfg-grp` 踩过的同款）。 */
assert(/<details[^>]*class="stv-tw"/.test(view.src),
  '🔴「按空间」每行的展开挂在 `<details>` 上，class 也挂在它**自己**身上'
  + '（中间套一层 wrapper ⇒ 子选择器静默不匹配）')
assert(/\.stv-tw>summary\{[^}]*list-style:none/.test(cssNoCmt),
  '`.stv-tw>summary` 里那条**抑制系统三角**的规则还在（`list-style:none`）—— 删了它，'
  + '每行前面会多一个系统三角与一段缩进，而 build 全绿')

// ── ⑥ 显示口径：**执行**它，不是读源码文本 ─────────────────────────
/* ⚠️ 那个文件是 **ESM**（`export function`），本脚本是 CJS ⇒ `require` 直接抛
   `Unexpected token 'export'`。剥掉 `export ` 关键字后求值（同 `trace_struct_check.js`
   对 `lib/usage.js` 的做法）。⛔ 不给那个文件加 CJS 兼容层 —— 它只依赖入参。 */
let F = null
const fsrc = fs.readFileSync(path.join(ROOT, 'src/lib/statfmt.js'), 'utf8')
try {
  F = new Function(fsrc.replace(/\bexport\s+/g, '') + '\nreturn { num: num, pct: pct, dur: dur, bar: bar }')()
} catch (e) { console.log('  （求值 lib/statfmt.js 抛了：' + e.message + '）') }
assert(!!F && typeof F.num === 'function' && typeof F.pct === 'function' && typeof F.dur === 'function'
  && typeof F.bar === 'function',
  'lib/statfmt.js 能求值出 { num, pct, dur, bar }')
if (F && F.num) {
  assert(F.num(null) === '—' && F.num(undefined) === '—' && F.num('') === '—',
    'num 的未知（null / undefined / 空串）一律 `—`')
  assert(F.num(0) === '0', 'num(0) 是 `0` 不是 `—`：零是**测到的**结果，不是"没测到"')
  assert(F.num(3.4) === '3.4', 'num 保留原值形态（不四舍五入、不加千分位）')
  /* 🔴 这一条是本屏最贵的一条：服务端在"没有样本"时给的是 `0.0`，
     而「0 次失败 / 0 次调用」与「0 次失败 / 10 次调用」读数完全相反。 */
  assert(F.pct(0.5, 0) === '—' && F.pct(0.5, null) === '—',
    'pct 在**分母为 0** 时返回 `—`（"一次都没调用过" ⛔ 不能画成「占 0%」，那是"一次都没失败"）')
  assert(F.pct(0.5, 10) === '50%', 'pct 正常路径：0.5 / 10 ⇒ `50%`')
  assert(F.pct(0, 10) === '0%', 'pct(0, 10) 是 `0%` 不是 `—`：有分母的零是真结果')
  assert(F.pct(null, 10) === '—', 'pct 的未知一律 `—`')
  assert(F.dur(null) === '—' && F.dur(0) === '0 ms' && F.dur(1500) === '1.5 s' && F.dur(90000) === '1 分 30 秒',
    'dur 三档（<1s 给 ms · <60s 给一位小数秒 · 否则分+秒），未知给 `—`')
  /* 🆕 2026-10-21 条形图那一段的宽度。🔴 它是**执行**判据，⛔ 不是读源码：
     `bar()` 返回的是要直接塞进 CSS 的串，`NaN%` / `Infinity%` 都**不抛** ——
     它们让那条静默消失（连空道都没有），而这与"这一桶是空的"长得一模一样。
     ⚠️ 分母为 0 时必须回 `'0%'`（调用方再靠 `v-if` 整条不画）：
     回 `'100.0%'` 等于"每次都换招成功"，回 `—` 则是一条 CSS 无效值。 */
  assert(F.bar(1, 4) === '25.0%', 'bar 正常路径：1 / 4 ⇒ `25.0%`')
  assert(F.bar(1, 0) === '0%' && F.bar(null, 5) === '0%' && F.bar(0, 5) === '0%',
    '🔴 bar 在**分母为 0 / 未知 / 计数为 0** 时回 `0%`（⛔ 不是 `100%`：那是"全都成功"的假话；'
    + '⛔ 也不是 `—`：那是无效宽度，整条会静默消失）')
  assert(F.bar(5, 3) === '100.0%', 'bar 超过 100% 夹到 100.0%（`width:166%` 会撑破那一行）')
}
// 三个调用点都**必须**给分母（少了就是 `0%` 那个假话的入口）
const pctCalls = (view.src.match(/pct\(/g) || []).length
const pctWithDenom = (view.src.match(/pct\([^)]*,/g) || []).length
assert(pctCalls > 0 && pctCalls === pctWithDenom,
  '模板里每一处 `pct(` 都传了分母（' + pctWithDenom + '/' + pctCalls + '）')

// ── ⑦ store：端点与它的两条纪律 ────────────────────────────────────
const store = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
const fn = /async function agentStats\(([^)]*)\)\s*\{([\s\S]*?)\n  \}/.exec(store)
assert(!!fn, '`stores/app.js` 里有 `agentStats()`')
const body = fn ? fn[2] : ''
assert(/'\/api\/v1\/admin\/agent\/stats'/.test(body), '打的是 `/api/v1/admin/agent/stats`（路径逐字）')
assert(!/tenant_id/.test(body),
  '**不传 `tenant_id`**（留空 = 全平台）—— 端点刻意"不取调用者自己的租户"，一旦顺手填上当前空间，那个数字会静默变成"我一个人的用量"')
assert(!/_silent/.test(body),
  '⛔ 不过 `_silent`：这个端点是同步 `def` 在服务端做 Python 侧聚合（几百毫秒~数秒的阻塞），顶栏进度条是"它在算，别急着点第二次"的唯一反馈')
assert(/agentStats,/.test(store), '`agentStats` 出现在 store 的 return 导出里')

// ── ⑧ 入口：侧栏那一项与主区那一屏 ────────────────────────────────
const cfgBlock = (/if \(app\.canConfigureExternal\) \{([\s\S]*?)return out/.exec(appv.src) || [, ''])[1]
assert(/key: 'stats'/.test(cfgBlock), '统计屏挂在 `canConfigureExternal`（= 超管）那一组里')
assert(/label: '统计'/.test(cfgBlock), '显示名是「统计」')
assert(!/key: 'stats'[^}]*sep/.test(cfgBlock),
  '⛔ 不带 `sep`：它与「外部工具」是**同一组**（平台配置），不是第三个分组')
/* ⚠️ 判据只取**那一行 push**，⛔ 不是整段 `canConfigureExternal` 块 ——
   块里面我方自己写了一条注释解释"为什么不叫驾驶舱"，那个词当然在里面。
   拿整段判 ⇒ 这条断言永远红（或者说，永远在测注释，不在测显示名）。 */
const statsLine = (/out\.push\(\{ key: 'stats'[^\n]*/.exec(cfgBlock) || [''])[0]
assert(statsLine && !/驾驶舱/.test(statsLine),
  '⛔ 名字里没有「驾驶舱」—— 那个名字已被门户 `/admin` 的爬虫总览占用（`manual.md`），而"业务版驾驶舱"是 `TracePanel.vue` 抬头写明的阶段 3 另一件事')
assert(/<AgentStatsView v-if="app\.activeTab === 'stats'" \/>/.test(appv.src),
  '主区挂了这一屏（`tabs` 与主区必须逐一同步：漏一个的症状是"点了没反应"，不是报错）')
/* 🆕 2026-11-07：八屏改成 `defineAsyncComponent`（按需块）⇒ 静态 `import` 那一行没了。
   ⛔ 别把这条放宽成"提到文件名就算"：`defineAsyncComponent` 里漏掉 `import(...)` 的
   话这条屏根本不会被打进产物，而路由表 `tabs` 里还挂着它 ⇒ 点了是一片空白。 */
assert(/import AgentStatsView from '\.\/views\/AgentStatsView\.vue'|defineAsyncComponent\(\(\) => import\('\.\/views\/AgentStatsView\.vue'\)\)/.test(appv.src), 'App.vue 导入了它')
// ⚠️ 逐字匹配：`App.vue` 那句里的数字**不许加 `**` 加粗**（`**七个**图标` 会让这条红，
//    而它红了看起来正像"数没跟着改"—— 我在 2026-10-05 改名那批上踩过一次）。
assert(/九个图标形状互不相似/.test(appv.src),
  '侧栏那段注释里的图标数跟着改了（加一项而不改那句 ⇒ 注释从"说明"变成"误导"）')
/* ⚠️ 上面那条判据**逐字匹配数字**，所以加一项侧栏屏时它必红 —— 那是**对的**
   （它要的就是"加了屏就得改那句话"），⛔ 别为了让它变绿把数字换成 `\d+`：
   那样它就退化成了"注释里有一句关于图标的说明"。
   🔴 「上传技能」那一屏自己的判据在 `skillsupload_struct_check.js`（每屏一份，
   ⛔ 别往这里堆 —— 两份断言同一条侧栏行，迟早各自漂）。 */

// ── ⑨ 产物侧：线上跑的是 dist 里那份 ──────────────────────────────
const distJs = path.join(DIST, 'js')
const bundles = fs.readdirSync(distJs).filter(f => /^index\..+\.js$/.test(f))
assert(bundles.length === 1, 'dist 里恰好一个 index.<hash>.js（实际：' + bundles.join(', ') + '）')
/* 🔄 🆕 2026-11-07：八屏改成 `defineAsyncComponent`（`App.vue`）之后，本屏的静态类名
   住在**自己的按需块**里，入口块里一个都没有 ⇒ 只读入口块会把"真的进了构建"判成红。
   ⚠️ `bundles.length === 1`（入口块唯一）**不动** —— 那是另一件事。 */
const js = bundles.length
  ? [bundles[0], ...fs.readdirSync(distJs).filter(f => f.endsWith('.js') && f !== bundles[0])]
      .map(f => fs.readFileSync(distJs + '/' + f, 'utf8')).join('\n')
  : ''
assert(js.indexOf('/api/v1/admin/agent/stats') >= 0,
  '产物里有那个端点（改了源码忘了重建 ⇒ 线上仍是旧那份）')
assert(js.indexOf('stv-scope') >= 0, '产物里有 `.stv-scope`（这一屏真的进了构建）')

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
/* 收尾用 `process.exitCode` 而**不是** `process.exit()`：stdout 是管道时（`mutate.js`
   就是这么调它的）`process.exit()` 会丢掉还没刷出去的尾部 ⇒ "报了红"与"没报红"
   在装置眼里长得一样，被记成「检查自己崩了」。 */
process.exitCode = bad ? 1 : 0
