/* 研判图谱（实体关系检索 v0.3 · P0-4）—— `GraphView.vue` + 导航 + 两栏外观层。
 *
 * ## 为什么需要这一份
 *
 * 这一屏的失败**大多不报错**：
 *   · 少接一个 SSE 事件 ⇒ 那一步在时间线上**消失**（它明明花了钱、用了步数）；
 *   · `empty` 被并进 `ok` ⇒ 界面上「没有数据」与「查到了」长得一样；
 *   · 悬挂边照画 ⇒ 图上多出半条指向虚空的边，而计数还是对的；
 *   · 图例前端抄一份 kind 清单 ⇒ 后端加一条 kind，图例永远少一行，**零报错**。
 *
 * 本文件守的是「**服务端说的那句话，界面有没有如实接住**」：
 *   ① 事件与状态七档（K4/K12） ② 图例唯一真值在词表（K5）
 *   ③ 双向溯源（K1） ④ 不泄露被裁列名 / 不画悬挂边（K8）
 *   ⑤ 后端四处硬口径（guard_sql / empty / 跳数 / 终止原因）
 *
 * 🔴 断言前剥注释：`GraphView.vue` 与 `.py` 的注释里逐字解释着 `guard_sql`、
 *    `empty`、`custom` ⇒ 不剥就是满分自欺。SFC 模板走 AST，天然没有注释；
 *    脚本注释用「整行 `//`」，Python 用整行 `#`（⛔ 不剥行内的：URL 里有 `//`）。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

const APP = 'src/App.vue'
const GV = 'src/views/GraphView.vue'
const CHART = 'src/lib/chart.js'
const CSS = 'src/octoever/static/css/agent.css'
const VOCAB = 'src/octoever/entity_graph/vocab.py'
// 🆕 B2/B3/B4：领域包 / 体检 / 零硬编码闸门。
const DOMPACK = 'src/octoever/entity_graph/domain_pack.py'
const DOCTOR = 'src/octoever/entity_graph/doctor.py'
const TABGATE = 'scripts/check_no_hardcoded_tables.py'
const RUNNER = 'src/octoever/entity_graph/runner.py'
const GATES = 'src/octoever/entity_graph/gates.py'
const GRAPH = 'src/octoever/entity_graph/graph.py'
const STEP = 'src/octoever/entity_graph/step.py'
const ROUTE = 'src/octoever/api/routes_entity_graph.py'
// 🆕 E2：SSE 帧与证据包导出共用的兜底编码器。
const SERDE = 'src/octoever/entity_graph/serde.py'
// 🆕 P2-①：预算/旋钮/关系词表的装配**搬到这里**（HTTP 路由与 agent 工具共用一份）。
// 断言跟着锚点走 —— 判据没变（"一路接线"），只是实现文件的归属变了。
const SESS = 'src/octoever/entity_graph/session.py'
const PROMPT = 'src/octoever/entity_graph/prompt.py'
const CUSTOM = 'src/octoever/entity_graph/custom_vocab.py'
const CONFIG = 'src/octoever/config.py'
const REGISTRY = 'src/octoever/settings_registry.py'
const ADMIN = 'src/octoever/admin/platform_config_routes.py'
const PORTAL = 'src/octoever/static/user.html'
const PENDING = 'docs/pending-browser-verification.md'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const read = (rel, base = ROOT) => fs.readFileSync(path.join(base, rel), 'utf8')
const stripJs = s => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^[ \t]*\/\/.*$/gm, '')
const stripPy = s => s.replace(/^[ \t]*#.*$/gm, '')
const stripCss = s => s.replace(/\/\*[\s\S]*?\*\//g, '')

const appSrc = read(APP)
const gvRaw = read(GV)
const gv = stripJs(gvRaw)
const egOpt = stripJs(read('src/lib/entity-graph-option.js'))
const chart = stripJs(read(CHART))
const css = stripCss(read(CSS, REPO))
const vocab = stripPy(read(VOCAB, REPO))
const domPackPy = stripPy(read(DOMPACK, REPO))
const doctorPy = stripPy(read(DOCTOR, REPO))
const tabGatePy = stripPy(read(TABGATE, REPO))
const ciYml = read('.github/workflows/ci.yml', REPO)
const runner = stripPy(read(RUNNER, REPO))
const gates = stripPy(read(GATES, REPO))
const graphPy = stripPy(read(GRAPH, REPO))
const stepPy = stripPy(read(STEP, REPO))
const serdePy = read(SERDE, REPO)
const routePy = stripPy(read(ROUTE, REPO))
const sessionPy = stripPy(read(SESS, REPO))
// 🆕 E8：运行台账（统计 + 步骤摘要；结果图不落库）。
const RUNSTORE = 'src/octoever/utils/entity_graph_run_store.py'
const runsPy = stripPy(read(RUNSTORE, REPO))
// 🆕 研判产品壳（三条缝的第一步）：独立端点前缀 / 独立前端目录 / 成本标签可分离。
const INVROUTE = 'src/octoever/api/routes_investigation.py'
const INVVIEW = 'src/views/investigation/OverviewView.vue'
const COSTSTORE = 'src/octoever/cost/store.py'
const invRoutePy = stripPy(read(INVROUTE, REPO))
const invViewRaw = read(INVVIEW)
const invView = stripJs(invViewRaw)
// 🆕 串并案专题屏（批 1）：只读本会话的簇 + 决策落库（不落图）。
const CLVIEW = 'src/views/investigation/ClustersView.vue'
const clView = stripJs(read(CLVIEW))
// 🆕 研判驾驶舱（批 2）：窗口内聚合（趋势 / 归因 / 分位 / 领域包）。
const CKVIEW = 'src/views/investigation/CockpitView.vue'
const ckViewRaw = read(CKVIEW)
const ckView = stripJs(ckViewRaw)
// 🆕 资金链专题屏（批 3）：本会话的边 ⇒ 流向 / 过账 / 两跳链条。
const FINVIEW = 'src/views/investigation/FinanceView.vue'
const finViewRaw = read(FINVIEW)
const finView = stripJs(finViewRaw)
// 🆕 A9：自动研判计划（cron + 试跑）。计划存 `Tenant.config`，⛔ 新表。
const PLANVIEW = 'src/views/investigation/PlansView.vue'
const planViewRaw = read(PLANVIEW)
const planView = stripJs(planViewRaw)
const storeJs = stripJs(read('src/stores/app.js'))
const chartJs = stripJs(read('src/lib/chart.js'))
const basePy = stripPy(read('src/octoever/models/base.py', REPO))
const costStorePy = stripPy(read(COSTSTORE, REPO))
const promptPy = stripPy(read(PROMPT, REPO))
const briefPy = stripPy(read('src/octoever/entity_graph/brief.py', REPO))
const customPy = stripPy(read(CUSTOM, REPO))
const configPy = stripPy(read(CONFIG, REPO))
const registryPy = stripPy(read(REGISTRY, REPO))
const adminPy = stripPy(read(ADMIN, REPO))
const portal = read(PORTAL, REPO)
const pending = read(PENDING, REPO)

/* ── 1~5：导航与渲染（独立入口，挂 moduleOn）────────────────────────────── */

assert(/const GraphView = defineAsyncComponent\(\(\) => import\('\.\/views\/GraphView\.vue'\)\)/.test(appSrc),
  '🔴 `App.vue` 用 `defineAsyncComponent` 引入 `GraphView.vue`（与其余八屏同形）')

const tabsAt = appSrc.indexOf('const tabs = computed(')
const tabsEnd = appSrc.indexOf('return out', tabsAt)
const tabsBody = tabsAt < 0 ? '' : appSrc.slice(tabsAt, tabsEnd)
const graphAt = tabsBody.indexOf("key: 'graph'")
assert(graphAt > 0, '🔴 `tabs` 里有一项 `key: \'graph\'`（= 「研判图谱」的入口）')
assert(graphAt > 0 && graphAt < tabsBody.indexOf('if (app.canConfigureExternal)'),
  '🔴 「研判图谱」必须在 `moduleOn` 那一支里、⛔ 别挂超管门（模块关掉时它没有数据可读）')
assert(/<GraphView v-if="app\.activeTab === 'graph'" \/>/.test(appSrc),
  '🔴 `App.vue` 的渲染区有一条 `GraphView` 的 `v-if`（漏了 = 点了没反应，不报错）')
assert((appSrc.match(/activeTab === 'graph'/g) || []).length === 1,
  '🔴 渲染区恰好一处 `activeTab === \'graph\'`（多/少一处都是静默错位）')

/* ── 6~12：SSE 事件与七档状态（K4 / K12）────────────────────────────────── */

const EVENTS = ['query_started', 'step_started', 'step_sql', 'step_verdict',
  'step_result', 'graph_delta', 'done']
for (const ev of EVENTS) {
  assert(gv.includes(`case '${ev}':`),
    `🔴 \`GraphView\` 接住 \`${ev}\` 事件（漏一个 ⇒ 那块状态在界面上消失，而流照常结束）`)
}

const statesAt = gv.indexOf('const STATE_LABEL = {')
const statesEnd = gv.indexOf('}', statesAt)
const statesBody = statesAt < 0 ? '' : gv.slice(statesAt, statesEnd)
for (const s of ['queued', 'running', 'ok', 'empty', 'failed', 'denied', 'truncated']) {
  assert(new RegExp(`\\b${s}:`).test(statesBody), `🔴 七档状态里有 \`${s}\` 的文案（K4）`)
}
assert(/empty: '没有数据'/.test(statesBody) && /failed: '执行失败'/.test(statesBody)
  && /denied: '被拒绝'/.test(statesBody),
  '🔴 「没有数据 / 执行失败 / 被拒绝」三档的**文案必须不同**（把 empty 写成 failed 会让用户去查数据库）')

assert(gv.includes("if (!ok && states.some(s => s === 'denied')) return '查询被安全策略拒绝'")
  && gv.includes("if (!ok && states.some(s => s === 'failed')) return '查询执行失败'"),
  '🔴 空图的三档标题互斥：被拒 ≠ 失败 ≠ 没有数据（K4）')

assert(/if \(row\.state === 'queued' \|\| row\.state === 'running'\) row\.state = 'denied'/.test(gv),
  '🔴 收到 `step_verdict` 的步若还在排队/执行中 ⇒ 落成 denied（⛔ 让它停在"执行中"）')

assert(/termination\.value = d\.termination \|\| null/.test(gv)
  && /termination\.value = \{ reason: 'cancelled'/.test(gv),
  '🔴 `done.termination` 原样接住；流断而无终止帧时如实写 `cancelled`（K12：⛔ 把半张图当完成）')

/* ── 13~17：图例唯一真值 + 溯源（K1 / K5）──────────────────────────────── */

assert(/def legend\(\) -> dict:/.test(vocab) && /"custom": True/.test(vocab),
  '🔴 词表里有一份 `legend()`（节点类型 / 边 kind 的唯一真值，custom 单列）')
assert(/"legend": vocab\.legend\(\)/.test(runner),
  '🔴 `runner` 把 `vocab.legend()` 放进 `query_started` —— 前端⛔ 抄第二份 kind 清单')
assert(/if \(d\.legend\) legend\.value = d\.legend/.test(gv),
  '🔴 `GraphView` 从 `query_started.legend` 取图例')
// 🔴 开屏也要有图例（2026-11-23 浏览器验证实测：类型下拉在第一次跑完之前是**空的**，
//    界面写着"可空"其实是"没有可选项"，且不报错）。
assert(/@router\.get\("\/legend", dependencies=_GATE\)/.test(routePy)
  && /token = vocab\.set_pack\(session\.pack_for\(tenant_id\)\)/.test(routePy)
  && /vocab\.reset_pack\(token\)/.test(routePy),
  '🔴 图例有一个开屏端点 `/entity-graph/legend`，且按**本空间生效的领域包**取（⛔ 各取各的）')
// 🔴 归一**幂等**：图上回填的节点 id（`suspect:1`）再归一一次必须原样 ——
//    否则变成 `suspect:suspect:1`，起点是个不存在的实体，跑出空图且零报错。
assert(/if nt\.id_prefix and s\.startswith\(nt\.id_prefix\):/.test(vocab),
  '🔴 `normalize_id` 幂等：先剥本类型前缀（⛔ `suspect:suspect:1`）')
assert(/await fetch\('\/api\/v1\/entity-graph\/legend', \{ credentials: 'include' \}\)/.test(gv)
  && /onMounted\(loadLegend\)/.test(gv)
  && /Array\.isArray\(j\.nodes\) && j\.nodes\.length/.test(gv),
  '🔴 研判图谱开屏先取一次图例；取不到就保持空（⛔ 拿空表盖掉已有图例）')

/* ── 案件类型是独立节点（2026-11-15：实测被画成「类型—受害人」两两连线）────
   🔴 类型名被写进 `case` ⇒ 多起案件合并成一个假案件，图看着正常、语义全错。
   类型是案件的属性：`case_of_type` ⛔ 不消耗跳数。 */
assert(/NodeType\("case_type", "案件类型", "indigo", "case_type:"/.test(domPackPy)
  && /EdgeKind\("case_of_type", "案件类型", frozenset\(\{"case"\}\),\s*\n?\s*frozenset\(\{"case_type"\}\), True, \{\}, False, "indigo"\)/.test(domPackPy),
  '🔴 类型是独立节点 `case_type`；案件→类型用 `case_of_type` 且不消耗跳数')
assert(/## 类型 \/ 案件 \/ 枢纽/.test(promptPy)
  && /类型名只能写进 `case_type` 节点，⛔ 塞进 `case`/.test(promptPy)
  && /程序\*\*不会\*\*替你补中间的案件节点/.test(promptPy)
  && /case_of_type/.test(promptPy),
  '🔴 提示词钉住：类型⛔ 冒充案件；案件是枢纽；程序⛔ 自动补中间节点')
assert(/indigo: '#6366f1'/.test(egOpt) && /indigo: '#a5b4fc'/.test(egOpt),
  '🔴 新 token `indigo` 在深浅两套里都有（少一个 ⇒ 类型节点静默回落中性灰）')
for (const kind of ['holds_phone', 'involved_case', 'shares_account']) {
  assert(!gv.includes(kind),
    `🔴 \`GraphView\` 里⛔ 出现词表 kind \`${kind}\`（出现就是抄了一份清单，后端加 kind 时图例会静默少一行）`)
}

/* ── 互不相连 ⇒ 一个共同起点（2026-11-15 用户实测后要求）────────────────
   🔴 根是**画出来的脚手架**，不是实体、不是证据。用户的话：「不再出现那种分散的
   节点，能不能有共同的一个节点，都是基于这个节点展开的」。四条一起才成立：
   只在多组时补 · 每组只挂一根 · ⛔ 计入计数 · 点它⛔ 当真（没有来源行）。 */
assert(/function graphComponents\(/.test(egOpt)
  && /const comps = graphComponents\(nodes, edges\)/.test(egOpt)
  && /const virtualRoot = comps\.length > 1/.test(egOpt),
  '🔴 只有**多于一组**互不相连时才补根（有天然中心还补 ⇒ 多一层假结构）')
assert(/const rootTargets = virtualRoot/.test(egOpt)
  && /comps\.map\(comp => \[\.\.\.comp\]\.sort\(/.test(egOpt)
  && /\[0\]\)\.filter\(Boolean\)/.test(egOpt),
  '🔴 每组只挂**一根**虚线（代表 = 该组关系数最多的点）；⛔ 每个点都连根')
assert(/if \(data\._virtual\) return/.test(gv)
  && /id: ROOT_ID,[\s\S]{0,200}?_virtual: true,/.test(egOpt)
  && /不是实体/.test(egOpt),
  '🔴 根是脚手架：点它⛔ 展开/清空选择，悬浮提示写明「不是实体」')
assert(/const drawnCount = nodes\.length\r?\n/.test(egOpt)
  && egOpt.indexOf('const drawnCount = nodes.length') < egOpt.indexOf('id: ROOT_ID,'),
  '🔴 根⛔ 计入节点数（先计数再补根；否则「先画 N / 共 M」多一个、「画出全部」后还对不上）')
assert(/v-if="hasRoot" class="eg-lg-group eg-rootnote"/.test(gv)
  && /eg-rootnote\{/.test(css)
  && /hasRoot\.value = false/.test(gv),
  '🔴 图例里有一条根说明（不解释 ⇒ 用户会把虚线当查出来的关系），且重新查询要复位')

assert(/source: e\.source,/.test(egOpt) && /target: e\.target,/.test(egOpt),
  '🔴 图的 `links.source/target` 用**节点 id**（按名字连边会被 ECharts 静默丢弃）')

assert(/_steps: stepsOf/.test(egOpt) && /hitSteps\.value = Array\.from\(new Set\(steps\)\)/.test(gv)
  && /selected\.value = first/.test(gv),
  '🔴 双向溯源：点图上的点/边 ⇒ 右栏那几步高亮；点步 ⇒ 图上该步产出的点/边高亮（K1）')

assert(/"provenance": \[prov\],/.test(graphPy),
  '🔴 节点/边都带 `provenance`（K1：没有它，图就是一张不可核实的画）')

/* ── 18~22：不泄露 / 不画悬挂 / custom 单独（K8）────────────────────────── */

assert(!gv.includes('exec_sql'), '🔴 `GraphView` ⛔ 读 `exec_sql`（含 RLS 注入的谓词值）')
assert(!gv.includes('trimmed_columns'),
  '🔴 `GraphView` ⛔ 读被裁列名（只显示 `trimmed_count`；列名本身泄露被保护字段）')
assert(/drawerRow\.trimmed_count/.test(gv), '🔴 抽屉显示「被裁 N 列」而不是列名')

assert(/if edge\.source in self\.nodes and edge\.target in self\.nodes:/.test(graphPy),
  '🔴 悬挂边只进 `pending`、**不画**（两端都存在才入账）')

assert(/type: e\.kind === 'custom' \? 'dashed' : 'solid'/.test(egOpt),
  '🔴 `custom` 边虚线 + 角标（与标准边同形会让图例失去判别力）')
assert(/graph\.custom_edges\.length/.test(gv) && /c\.custom_edges/.test(gv),
  '🔴 `custom` 边**单独计数**，⛔ 并进标准边数')

/* ── 23~27：后端四处硬口径（K11 / K4 / 跳数 / K12）─────────────────────── */

assert(/guard_sql=bound,/.test(gates),
  '🔴 `executor.execute(..., guard_sql=bound)`：`guard_sql` 必须是 RLS 注入前原文（K11）')
assert(/out\.state = "empty"/.test(gates),
  '🔴 0 行时 `out.state = "empty"`（K4：empty 是独立状态，⛔ 并进 ok）')
assert(/raise _err\("bad_kind"/.test(stepPy) && /if ek is None:/.test(stepPy),
  '🔴 词表外 kind ⇒ 拒绝该步（K5：⛔ 降级 custom）')
assert(/if step\.advances_depth and outcome\.state in \("ok", "truncated"\) and advanced:/.test(runner),
  '🔴 跳数只在**成功推进**（新实体用边接回已有图）的步上累减（K9：被拒/空/旁支不消耗跳数）')
assert(/yield _done\(reason=reason, message=message,/.test(runner),
  '🔴 终止原因如实透传（K12：⛔ 写死 depth）')

/* ── 28~30：孤立点纪律（⛔ 不画散点 / ⛔ 不拿叶子推进 / ⛔ 不把叶子递给模型）── */

assert(/const showIsolated = ref\(false\)/.test(gv)
  && /allNodes\.filter\(n => Number\(n\.degree\) > 0 \|\| isSeedNode\(n\)\)/.test(egOpt)
  && /v-model="showIsolated"/.test(gvRaw) && /isolateCount/.test(gv),
  '🔴 0 度节点默认隐藏（种子除外）+ 可开关 —— 全画出来时 force 布局散成一片，'
  + '「很多单独的分支」看不出是没连上还是没查')

assert(/advanced = _crossed_frontier\(graph, step_id, before_ids\)/.test(runner)
  && /and advanced:/.test(runner),
  '🔴 跳数只在「新实体用边接到已有图（种子/前序节点）」时累减 —— '
  + '只产出节点、不连边的旁支是叶子，⛔ 不消耗跳数（K9）')

assert(/孤立节点（没有边接回主图，只是线索，⛔ 不要再以它们为起点）/.test(promptPy)
  && /def _is_seed/.test(promptPy),
  '🔴 回执图摘要把 0 度节点单列成「孤立节点 … ⛔ 不要再以它们为起点」（种子除外）—— '
  + '否则每轮都把叶子 id 递给模型，等于邀请它继续从旁支展开（K9）')

/* ── 32~39：P1 条件研判 + 平台可配词表 ──────────────────────────────────── */

assert(/def system_prompt\([^)]*top_k: int = 10/.test(promptPy)
  && /k = max\(1, int\(top_k\)\)/.test(promptPy)
  && /先聚合/.test(promptPy) && /纯统计步的 `produces` 可以留空/.test(promptPy)
  && /ORDER BY <证据> DESC LIMIT \{k\}/.test(promptPy),
  '🔴 条件问题走「先聚合再 Top-K 展开」，且 K 来自平台配置（⛔ 写死 10）')

assert(!/top_k/.test(graphPy) && /top_k=top_k, max_custom_edges=max_custom,/.test(routePy),
  '🔴 Top-K 只进提示词、⛔ 截断结果图统计（`graph.py` 里不出现 `top_k`）')

assert(/此后只从图上已有节点继续/.test(promptPy)
  && /⛔ 不许再用地区 \/ 类型 \/ 金额/.test(promptPy)
  && /共享实体/.test(promptPy) && /N 个互不相连的案件\/对象/.test(promptPy),
  '🔴 条件问题：Top-K 后只许从图上已有 id 继续（⛔ 重查地区/类型/金额全量）—— '
  + '否则图里会混进另一群互不相干的人；收口查共享实体，没有就如实说明并列')

assert(/def _has_seed_nodes\(graph: Any\)/.test(promptPy)
  && /if \(getattr\(graph, "nodes", None\) or \{\}\) and not _has_seed_nodes\(graph\):/.test(promptPy)
  && /条件问题：Top-K 选定后，后续每一步\*\*只能从上面列出的节点 id 出发展开\*\*/.test(promptPy),
  '🔴 条件问题在每轮回执里再提醒一次（无种子节点 = 条件问题；锚点问题不打扰）')

assert(/"entity_graph_top_k"/.test(registryPy) && /"entity_graph_max_custom_edges"/.test(registryPy),
  '🔴 两个成本旋钮都登记进平台配置注册表（未登记 ⇒ 配置页读不到 / 保存 400）')

assert(/def limits\(\)/.test(sessionPy) && /entity_graph_top_k/.test(sessionPy)
  && /entity_graph_max_custom_edges/.test(sessionPy)
  && /ResultGraph\(max_custom=ctx\.max_custom_edges\)/.test(runner),
  '🔴 custom 边上限从 `Settings` → `RunnerContext` → `ResultGraph(max_custom=…)` 一路接线')

assert(/token = vocab\.set_extra\(custom_vocab\.load_edges\(\)\)/.test(sessionPy)
  && /vocab\.reset_extra\(token\)/.test(sessionPy),
  '🔴 追加词表按请求装载并在 finally 复位（⛔ 不复位 ⇒ 下一个请求看到上一个的词表）')

assert(/if key in vocab\.EDGE_KIND_KEYS or key == vocab\.CUSTOM_KIND:/.test(customPy)
  && /与标准关系重名/.test(customPy) && /def normalize\(/.test(customPy)
  && /def save\(/.test(customPy) && /自定义关系配置无效/.test(customPy),
  '🔴 标准 15 种不可改：与标准 key 重名整份拒绝；库里坏配置 ⇒ 按「没有追加」跑并留 warning')

const putAt = adminPy.indexOf('def put_entity_graph_vocab')
const putBody = putAt < 0 ? '' : adminPy.slice(putAt, adminPy.indexOf('@router.delete'))
assert(putAt > 0 && /_require_super_admin\(request\)/.test(putBody)
  && /except ValueError/.test(putBody) && /status_code=400/.test(putBody)
  && /_audit\(request, username,/.test(putBody),
  '🔴 词表写面只对超管开、坏配置 400 且审计（⛔ 按空间各一套）')

assert(/\/api\/v1\/admin\/entity-graph-vocab/.test(portal)
  && /研判图谱 · 自定义关系/.test(portal) && /标准关系不可改/.test(portal),
  '🔴 平台配置屏有可点的入口卡（端点加了但用户点不进去 = 功能不存在）')
assert(/this\.egvMsg = '❌ ' \+ \(d\.detail \|\| '保存失败'\)/.test(portal),
  '🔴 保存失败逐字回显服务端校验话术（⛔ 吞成「保存失败」）')

/* 🆕 B2/B3/B4：领域包 / 体检 / 零硬编码闸门。守的是「换领域只注册一个包」这条
   可维护性承诺 —— 它一旦退化成 `if domain`，加第二个领域就要动 `entity_graph/` 的代码。 */
assert(/NODE_TYPES: tuple\[NodeType, \.\.\.\] = DEFAULT_PACK\.nodes/.test(vocab)
  && /EDGE_KINDS: tuple\[EdgeKind, \.\.\.\] = DEFAULT_PACK\.edges/.test(vocab)
  && /def set_pack\(/.test(vocab) && /def active_pack\(/.test(vocab)
  && /vocab\.node_types\(\)/.test(read(PROMPT, REPO)),
  '🔴 词表从领域包构建、运行期按请求装包（提示词/图例/校验三处同源）')
assert(/pack_id="public-security"/.test(domPackPy)
  && /primary_tables=\(/.test(domPackPy) && /dict_bindings=\(/.test(domPackPy)
  && /def resolve_pack_id\(/.test(domPackPy)
  && /def merge_pack\(/.test(domPackPy),
  '🔴 领域包带版本与表假设；生效包 = 租户覆盖 → 平台默认 → 默认包（⛔ 未知 id 抛异常）')
assert(/    if degraded:/.test(doctorPy)
  && /report\["status"\] = "unknown"/.test(doctorPy)
  && /report\["missing"\] = missing/.test(doctorPy),
  '🔴 体检端点：降级记 unknown（⛔ 记成缺失）、缺失项带下一步动作')
assert(/@router\.get\("\/bindings"/.test(routePy)
  && /doctor\.check\(schema, pack\)/.test(routePy)
  && /pack = session\.pack_for\(tenant_id\)/.test(routePy),
  '🔴 体检端点存在，且按**本空间生效包**体检（⛔ 永远查默认包）')
assert(/DEMO_TABLES/.test(tabGatePy) && /ast\.Constant/.test(tabGatePy)
  && /check_no_hardcoded_tables\.py/.test(ciYml),
  '🔴 零硬编码闸门：只认会执行的字符串（跳过 docstring）且进 CI')
assert(/\/api\/v1\/entity-graph\/bindings/.test(portal)
  && /研判图谱 · 数据绑定/.test(portal)
  && /if \(s === 'ok'\) return '✅ 绑定齐全'/.test(portal)
  && /if \(s === 'unknown'\) return '❔ 未能读取表结构（未知 ≠ 缺失）'/.test(portal)
  && /this\.loadBindings\(\)/.test(portal),
  '🔴 三态文案：数据绑定卡随配置页加载，「读不到」⛔ 写成「齐全」')

assert(/def relations_block\(schema: Any, relations/.test(promptPy)
  && /relations=ctx\.relations/.test(runner)
  && /def relations\(tenant_id: str\)/.test(sessionPy)
  && /max_parallel_steps=max_parallel, relations=relations,/.test(routePy),
  '🔴 语义层表关联进研判提示词（类型字典接线）：`case_type → case_type_dict` 从列名猜不出来')

assert(/if not relations or getattr\(schema, "degraded", None\):/.test(promptPy)
  && /if a\[0\] not in visible_tables or b\[0\] not in visible_tables:/.test(promptPy)
  && /if a\[1\] not in visible_cols\.get\(a\[0\], set\(\)\)/.test(promptPy)
  && /def _bare_table\(/.test(promptPy)
  && /return str\(name or ""\)\.split\("\."\)\[-1\]\.strip\(\)\.lower\(\)/.test(promptPy),
  '🔴 关联只下发 ACL 后两端都可见的（表 + 列都判）；表结构降级 ⇒ 一律不下发（⛔ 把被裁表/列名写进提示词）；'
  + '比表名必须取裸名 —— 快照存 `db.table`、关系写裸名，不归一 ⇒ 永远 0 条且不报错')

/* ── P1：并行独立步（默认关；开启才教批次形状，硬上限 3）────────────────── */

assert(/entity_graph_max_parallel_steps/.test(configPy)
  && /"entity_graph_max_parallel_steps"/.test(registryPy)
  && /max_parallel = min\(PARALLEL_HARD_CAP, max\(/.test(sessionPy)
  && /max_parallel_steps=max_parallel/.test(routePy),
  '🔴 并行步是平台配置（默认 0=关），路由夹到 `PARALLEL_HARD_CAP` 后进 `RunnerContext`'
  + ' —— 提示词与线程上界必须是同一个数')

assert(/max_parallel: int = 0/.test(promptPy) && /if n > 0:/.test(promptPy)
  && /\*\(\[parallel\] if parallel else \[\]\),/.test(promptPy),
  '🔴 并行关闭时提示词整块不出现（逐字节不变）—— 开启才追加批次形状')

assert(/def _parse_batch\(raw: dict, \*, known_node_ids: set\[str\],/.test(runner)
  && /parse_step\(item, known_node_ids=known_node_ids\)/.test(runner)
  && /known_node_ids=graph\.node_ids\(\), max_n=max_parallel\)/.test(runner)
  && /def batch_rejected_feedback/.test(promptPy)
  && /整批\*\*一步都没有执行\*\*/.test(promptPy),
  '🔴 批内独立性按**批前**节点 id 判：互相引用 ⇒ 整批拒绝（⛔ 执行一半 —— 图会不可解释）')

assert(/results = await asyncio\.gather\(\*\(/.test(runner)
  && /asyncio\.to_thread\(_execute_step, step, gate_ctx, sid\)/.test(runner)
  && /for sid, step, \(outcome, elapsed_ms\) in zip\(ids, batch_steps, results\):/.test(runner)
  && /advancing > depth_left/.test(runner),
  '🔴 批内并发执行、按**声明顺序**合并与发事件（完成顺序不可复现）；跳数在批前预留')

assert(/code="parallel_disabled"/.test(runner) && /steps_left -= \(n - 1\)/.test(runner),
  '🔴 未开启时批次形状被明确拒绝；整批 N 步计入 N 步预算')

/* ── 31：SSE 编码边界（Decimal / 日期 / TIME 不能断流）──────────────────── */

/* 🆕 E2：编码器搬进 `entity_graph/serde.py`（证据包导出要用同一份）⇒ 这里改成
   「路由从共用模块取」而不是「路由自己定义」。判据没变：帧必须带 `default=`。 */
assert(/from \.\.entity_graph\.serde import json_default/.test(routePy)
  && /def json_default\(o: Any\) -> Any:/.test(serdePy)
  && /json\.dumps\(event, ensure_ascii=False, default=json_default\)/.test(routePy)
  && /yield _sse_frame\(event\)/.test(routePy) && /yield _sse_frame\(payload\)/.test(routePy),
  '🔴 每条 SSE 帧都过 `_sse_frame`（`default=json_default` 兜 `Decimal/DATE/TIME`，'
  + '编码器与证据包共用一份） —— 裸 `json.dumps` 会在有数据的那一步断流，前端只看到 `model_error`')

/* ── 29~33：前端行为（401 / 流 / 生命周期）──────────────────────────────── */

assert(/if \(resp\.status === 401\) \{ app\.forceLogin\(\); return \}/.test(gv)
  && !/new EventSource/.test(gv),
  '🔴 走 `fetch + ReadableStream`（`EventSource` 塞不进请求体）；401 走 `app.forceLogin()`')
assert(/const reader = resp\.body\.getReader\(\)/.test(gv),
  '🔴 逐帧读 SSE（`data: ` 前缀、留最后一段在 buffer）')
assert(/export function mountGraph\(/.test(chart) && /inst\.on\('click'/.test(chart),
  '🔴 `lib/chart.js::mountGraph` 复用实例并挂点击回调（每次 init 会攒 canvas）')
assert(/export function disposeGraph\(/.test(chart) && /disposeGraph\(graphEl\.value\)/.test(gv),
  '🔴 卸载时 `disposeGraph`（实例 + window 监听一起收）')

/* 🔴 高亮只有一个方向可走（用户实测报的）：点一步 ⇒ 其余点变暗；再想回到「全部一样亮」
   没有路 —— ECharts 点空白**不一定**触发 click，⛔ 让用户去猜。必须有显式出口，
   且它要清三样（选中步 / 图上命中的步 / 详情栏）；只清详情 ≠ 复位。 */
const clearBlock = (gv.match(/function clearFocus\(\)\s*\{([\s\S]*?)\n\}/) || [])[1] || ''
assert(/v-if="selected > 0 \|\| hitSteps\.length"/.test(gv)
  && /@click="clearFocus"/.test(gv)
  && /selected\.value = 0/.test(clearBlock)
  && /hitSteps\.value = \[\]/.test(clearBlock)
  && /drawer\.value = 0/.test(clearBlock)
  && /nextTick\(drawGraph\)/.test(clearBlock),
  '🔴 高亮要有显式的「显示全部」出口，且清选中步 / 图上命中 / 详情三样')

/* 🔴 「从哪开始看」只能靠圆大小读出来（用户实测提的）：圆必须**按距起点的跳数递减**，
   种子最大。层级走**图上边的 BFS**，⛔ 拿 `provenance.step_id` 当层号 —— 模型一步
   可以同时产出第 1、2 层的点，按步号排会把两层压成一样大。 */
assert(/const seedIds = nodes\.filter\(isSeedNode\)\.map\(n => n\.id\)/.test(egOpt)
  && /const layerOf = new Map\(\)/.test(egOpt)
  && /layerOf\.set\(nb, d \+ 1\)/.test(egOpt)
  && /const SIZE_BY_LAYER = \[36, 28, 22, 17\]/.test(egOpt)
  && /symbolSize: size,/.test(egOpt)
  && /_depth: layer,/.test(egOpt)
  && /层级：起点（种子）/.test(egOpt),
  '🔴 圆大小按**距种子的跳数**递减（种子最大），层级走 BFS；悬浮要能读到层级')

/* 🔴 `labelLayout.hideOverlap` 会**连边标签一起藏**（实测 3 点 2 边只画出 1 个关系名、
   9 条边也只画出 1 个）。边标签本来就按边数 / 选中步 / custom 限了量；再叠一层
   ⇒ 关系名静默消失，用户以为"拖一下字就没了/不动了"。所以只给节点标签。 */
assert(/labelLayout: p => \(p\.dataType === 'edge' \? null : \{ hideOverlap: true \}\)/.test(egOpt),
  '🔴 `hideOverlap` 只作用于节点标签：作用到边标签会**静默藏掉关系名**')

/* ── 深色 ECharts 配色：`dark` 主题只管字/轴，**不管 series 颜色** ──────────
   🔴 只切 `echarts.init(el,'dark')` 不够：九种令牌仍是浅色 hex，压在 `#132238`
   上 blue 3.0 / slate 3.4 / violet 3.7 / teal 4.3 ⇒ 节点、图例、边标签都糊。
   这里直接量对比度，⛔ 别靠"看着是亮色"过。 */
const paletteOf = name => {
  const block = (egOpt.match(new RegExp(`const ${name} = \\{([\\s\\S]*?)\\}`)) || [])[1] || ''
  return Object.fromEntries([...block.matchAll(/(\w+):\s*'(#[0-9a-fA-F]{6})'/g)]
    .map(m => [m[1], m[2]]))
}
const lightPal = paletteOf('TOKEN_COLOR')
const darkPal = paletteOf('TOKEN_COLOR_DARK')
const relLum = hex => {
  const ch = hex.replace('#', '').match(/.{2}/g)
    .map(h => parseInt(h, 16) / 255)
    .map(v => (v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)))
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
}
const contrastOn = (hex, bg) => {
  const [a, b] = [relLum(hex), relLum(bg)].sort((x, y) => y - x)
  return (a + 0.05) / (b + 0.05)
}
assert(Object.keys(lightPal).length === 9
  && Object.keys(darkPal).sort().join() === Object.keys(lightPal).sort().join(),
  '🔴 深色令牌组键集合与浅色一致（少一个 ⇒ 该类型静默回落中性灰）')
const darkBad = Object.entries(darkPal)
  .filter(([, hex]) => contrastOn(hex, '#132238') < 4.5)
  .map(([k, hex]) => `${k} ${contrastOn(hex, '#132238').toFixed(1)}:1`)
assert(darkPal && darkBad.length === 0,
  '🔴 深色令牌在 `#132238` 上对比度 ≥ 4.5（ECharts `dark` 主题不管 series 颜色）'
  + (darkBad.length ? `：${darkBad.join(' / ')}` : ''))
assert(/tokenColor\s*=\s*t\s*=>\s*\(isDarkTheme\(\)\s*\?\s*TOKEN_COLOR_DARK\s*:\s*TOKEN_COLOR\)/.test(egOpt)
  && /isDarkTheme\s*=\s*\(\)\s*=>\s*document\.documentElement\.getAttribute\('data-theme'\)\s*===\s*'dark'/.test(egOpt),
  '🔴 `tokenColor` 按 `data-theme` 选深色一组（两套都是显式色档，⛔ canvas 里不认 `var()`）')

/* ── 33~37：外观层（卡底 ≠ 屏面底 / 七档灯 / 深色 / 窄屏）────────────────── */

const paneRule = (css.match(/\.eg-pane\{([^}]*)\}/) || [])[1] || ''
assert(/background:var\(--c-surface\)/.test(paneRule),
  '🔴 各栏卡底走 `--c-surface`（卡底 ≠ 屏面底）')
const viewRule = (css.match(/\.eg-view\{([^}]*)\}/) || [])[1] || ''
assert(!/background/.test(viewRule),
  '🔴 屏面 `-- eg-view` 自己⛔ 上底色（与卡同 token = 卡片静默消失）')
for (const s of ['queued', 'running', 'ok', 'empty', 'failed', 'denied', 'truncated']) {
  assert(new RegExp(`\\.eg-row\\.st-${s} \\.eg-dot`).test(css),
    `🔴 七档状态灯有 \`${s}\` 的样式（K4：两档必须可辨）`)
}
assert(/\.eg-row\.st-empty \.eg-dot\{[^}]*dashed/.test(css)
  && /\.eg-row\.st-truncated \.eg-dot\{[^}]*solid var\(--c-accent\)/.test(css),
  '🔴 「没有数据」虚线圈 / 「已截断」主色环 —— 形状两重可分，不只靠颜色')
assert(/@media \(max-width:900px\)/.test(css), '🔴 窄屏（≤900px）三栏竖排、整屏一滚')

/* 🔴 2026-11-15 用户拍板：图谱换到左边当主视图，执行过程在右，点一步在最右侧
   再展开一栏详情（三栏工作台）。⛔ 别再退回「过程在左 + 详情盖住过程的底部抽屉」。 */
const graphPaneAt = gv.indexOf('<section class="eg-pane eg-graphpane">')
const stepsPaneAt = gv.indexOf('<section class="eg-pane eg-stepspane">')
const stepsPaneEnd = gv.indexOf('</section>', stepsPaneAt)
const detailPaneAt = gv.indexOf('<section v-if="drawerRow" class="eg-pane eg-detailpane">')
assert(graphPaneAt > 0 && stepsPaneAt > graphPaneAt
  && stepsPaneEnd > stepsPaneAt && detailPaneAt > stepsPaneEnd
  && /eg-detailpane/.test(gv) && /@click="drawer = 0"/.test(gv),
  '🔴 三栏顺序：结果图谱（左，主视图）→ 执行过程（中右）→ 详情（最右，`v-if="drawerRow"`）；'
  + '详情必须是**独立兄弟栏**并带关闭按钮 —— ⛔ 再塞回执行栏里当抽屉（过程与详情没法对照）')

assert(/\.eg-graphpane\{flex:1;min-width:0/.test(css)
  && /\.eg-stepspane\{width:320px;flex-shrink:0/.test(css)
  && /\.eg-detailpane\{width:400px;flex-shrink:0/.test(css),
  '🔴 宽屏三栏：图谱 `flex:1` 占主位，过程 320px、详情 400px 固定；'
  + '⛔ 把图谱写成固定窄栏（主视图被从属栏挤掉）')

const detailRule = (css.match(/\.eg-detailpane\{([^}]*)\}/) || [])[1] || ''
assert(!/position:absolute/.test(detailRule)
  && /@media \(max-width:1200px\)[\s\S]*?\.eg-detailpane\{position:absolute/.test(css)
  && /@media \(max-width:900px\)[\s\S]*?\.eg-detailpane\{position:static/.test(css),
  '🔴 宽屏详情是**真三栏**（⛔ 覆盖层）；只有 ≤1200px 才改右滑浮层，≤900px 回落到竖排')

/* 🔴 P0 收口：节点溯源必须给到**具体行**（`provenance.row_ref` 后端一直有，⛔ 前端丢掉）。 */
assert((egOpt.match(/_prov: prov\.map\(p => \(\{ step_id: p\.step_id, row_ref: p\.row_ref \}\)\)/g) || []).length >= 2,
  '🔴 节点/边都必须把 `row_ref` 带进图数据（`_prov`）—— ⛔ 只带 step_id，点开只能看到「来源#3」')
assert(/function provText\(prov\)/.test(egOpt) && /'（行 ' \+ shown/.test(egOpt)
  && /来源：' \+ esc\(notes\)/.test(egOpt),
  '🔴 悬浮提示的「来源」必须写出具体行（`#3（行 13600010001）`），⛔ 只报步号')
assert(/pickedRefs\.value = prov\.map\(x => \(\{ step_id: Number\(x\.step_id\) \|\| 0, row_ref: x\.row_ref \}\)\)/.test(gv)
  // ⚠️ 窗口 900→2000：A8 在 `onGraphPick` 开头插了「已选实体 / 路径模式」两支（2026-11-22），
  //    判据仍是「点图最终把详情开到来源步」，⛔ 别因为中间多了几行就把这条删掉。
  && /onGraphPick[\s\S]{0,2000}?drawer\.value = first/.test(gv),
  '🔴 点图上节点/边 ⇒ 详情直接开到来源步，并把 `row_ref` 带过去（⛔ 点了图却不开详情）')
assert(/v-if="pickedRefsForStep\.length"[\s\S]{0,400}?eg-refchip/.test(gv)
  && /:class="\{ 'eg-hitrow': isPickedRow\(drawerRow\.step_id, i, r\) \}"/.test(gv)
  && /\.eg-table tr\.eg-hitrow td\{background:/.test(css),
  '🔴 详情栏要写出图上点选带来的来源行，并在结果表里高亮那一行（⛔ 只写数字不标行）')
assert(/function isPickedRow\(stepId, idx, row\)/.test(gv)
  && /r\.startsWith\('#'\)/.test(gv) && /vals\.includes\(r\)/.test(gv),
  '🔴 `row_ref` 两种形状都要认：`#行号` 按下标、映射列的值按单元格相等')

/* 🔴 P0 收口：步骤详情要列「这一步产出了哪些点/边」，⛔ 只写「新增 N 点 / M 边」。 */
assert(/<div class="eg-lab">本步产出<\/div>/.test(gv) && /const stepOut = computed/.test(gv),
  '🔴 步骤详情要有「本步产出」：新增/合并 点与边的四档计数 + 具体名称')
assert(/drawerRow\.delta\.added_nodes\.length/.test(gv)
  && /drawerRow\.delta\.merged_nodes\.length/.test(gv)
  && /drawerRow\.delta\.added_edges\.length/.test(gv)
  && /drawerRow\.delta\.merged_edges\.length/.test(gv),
  '🔴 「本步产出」计数四档分开（新增/合并 × 点/边）—— 合并不等于新增')
assert(/stepOut\.nodes\.slice\(0, 24\)/.test(gv) && /stepOut\.edges\.slice\(0, 16\)/.test(gv)
  && /\.eg-output\{/.test(css) && /\.eg-chip\{/.test(css),
  '🔴 产出要有具体节点/边的名字（截断到 24 点 / 16 边并写出总数），⛔ 只给数字')
assert(/for \(const nid of \[\.\.\.\(delta\.added_nodes \|\| \[\]\), \.\.\.\(delta\.merged_nodes \|\| \[\]\)\]\)/.test(gv),
  '🔴 图还没到（run 中只有 `graph_delta` 的 id）⇒ 用 id 占位，⛔ 猜名字')

/* 🔴 大图渐进：先画前 N，没画完必须如实说，展开是显式操作（⛔ 静默少画/静默画满）。 */
assert(/const MAX_DRAWN = 120/.test(egOpt)
  && /const nodes = renderAll \? ordered : ordered\.slice\(0, maxDrawn\)/.test(egOpt)
  && /maxDrawn: MAX_DRAWN/.test(gv),
  '🔴 大图渐进：一次最多画 120 个节点 —— ⛔ 静默画满整张图（力导向在 200 点上会卡）')
assert(/const rank = n =>/.test(egOpt)
  && /\(rank\(b\) - rank\(a\)\) \|\| \(\(Number\(b\.degree\) \|\| 0\) - \(Number\(a\.degree\) \|\| 0\)\)/.test(egOpt),
  '🔴 渐进画的前 120 个要按「选中的步/种子优先 → 关系数降序」，⛔ 随机切前 120')
assert(/v-if="hiddenCount > 0 \|\| renderAll"/.test(gv) && /还有 \{\{ hiddenCount \}\} 个未画/.test(gv)
  && /@click="renderAll = true"/.test(gv),
  '🔴 没画完要如实写「还有 N 个未画」并给「画出全部」，⛔ 静默少画一块')
assert(/watch\(\[showIsolated, renderAll(, activeLabels)?(, activeCluster)?(, activeMerge)?\]/.test(gv)
  && /renderAll\.value = false/.test(gv)
  && /\.eg-more-btn\{/.test(css),
  '🔴 重新查询要复位「画出全部」，切开关要重画；`eg-more-btn` 要有样式')

/* 🔴 取证摘要：`done.brief` 由后端**确定性**生成（不调模型），前端只下载原文。 */
assert(/from \. import brief as brief_mod/.test(runner)
  && /brief_mod\.brief_markdown\(/.test(runner)
  && /"brief": brief,/.test(runner),
  '🔴 `done` 必须带取证摘要（`done 必须带取证摘要`）：`runner` 调 `brief_markdown` 并放进载荷')
assert(/question=ctx\.question, seeds=ctx\.seeds/.test(runner) && /scope=scope/.test(runner),
  '🔴 摘要要包含问题/起始实体/数据范围 —— ⛔ 只汇总计数（那样无法与审计对账）')
assert(/模型没有给出结论/.test(briefPy) && /_txt\(summary\) if summary else/.test(briefPy),
  '🔴 模型没给结论就如实写「（模型没有给出结论）」，⛔ 程序替它编一句')
assert(/v-if="brief" class="eg-brief-btn"/.test(gv) && /brief\.value = d\.brief \|\| ''/.test(gv)
  && /new Blob\(\[brief\.value\]/.test(gv) && /a\.download = '研判摘要-'/.test(gv)
  && /\.eg-brief-btn\{/.test(css),
  '🔴 取证摘要入口：只在 `done.brief` 到了才出现；下载的必须是后端原文（文件名带 request_id）')

/* ── 38：未验 UI 必须记账（⛔ 写成已验）────────────────────────────────── */

assert(/485\./.test(pending) && /研判图谱/.test(pending) && /GraphView/.test(pending),
  '🔴 `docs/pending-browser-verification.md` 有 485 号条目记这一屏（未验 ⛔ 写成已验）')

/* ── 变异装置（≥6 条，每条都对着本文件的一条判据）─────────────────────── */

const MUTATIONS = [
  // (名字, 目标, [(原文, 改成)], red)
  ['M1 去掉 guard_sql（注入前原文）', '../src/octoever/entity_graph/gates.py',
    [['tenant_id=ctx.tenant_id, guard_sql=bound,', 'tenant_id=ctx.tenant_id,']],
    'guard_sql=bound'],
  ['M2 empty 合并进 ok', '../src/octoever/entity_graph/gates.py',
    [['    elif out.row_count == 0:\n        out.state = "empty"',
      '    elif out.row_count == 0:\n        out.state = "ok"']],
    'out.state = "empty"'],
  ['M3 词表外 kind 降级 custom', '../src/octoever/entity_graph/step.py',
    [['    if ek is None:\n        raise _err("bad_kind", f"关系类型 \'{kind}\' 不在词汇表里",\n                   vocab.vocab_lines())',
      '    if ek is None:\n        kind = vocab.CUSTOM_KIND\n        ek = vocab.CUSTOM']],
    '词表外 kind'],
  ['M4 悬挂边照画', '../src/octoever/entity_graph/graph.py',
    [['if edge.source in self.nodes and edge.target in self.nodes:', 'if True:']],
    '悬挂边只进'],
  ['M5 不再判断是否跨边界（一律算推进）', '../src/octoever/entity_graph/runner.py',
    [['advanced = _crossed_frontier(graph, step_id, before_ids)',
      'advanced = True']],
    '跳数只在'],
  ['M6 done.reason 写死 depth', '../src/octoever/entity_graph/runner.py',
    [['yield _done(reason=reason, message=message,', 'yield _done(reason="depth", message=message,']],
    '终止原因如实'],
  ['M7 节点不带 provenance', '../src/octoever/entity_graph/graph.py',
    [['            "provenance": [prov],', '            "provenance": [],']],
    'provenance'],
  ['M8 界面把 empty 写成成功', 'src/views/GraphView.vue',
    [["  empty: '没有数据',", "  empty: '成功',"]],
    '三档'],
  ['M9 图上点击不再反查步骤', 'src/lib/chart.js',
    [["      inst.on('click'", "      inst.off('click'"]],
    '点击回调'],
  ['M10 SSE 帧丢掉 Decimal 兜底', '../src/octoever/api/routes_entity_graph.py',
    [['json.dumps(event, ensure_ascii=False, default=json_default)',
      'json.dumps(event, ensure_ascii=False)']],
    'SSE 帧都过'],
  ['M11 孤立点全部照画', 'src/lib/entity-graph-option.js',
    [['allNodes.filter(n => Number(n.degree) > 0 || isSeedNode(n))', 'allNodes']],
    '0 度节点默认隐藏'],
  ['M12 旁支也消耗跳数', '../src/octoever/entity_graph/runner.py',
    [['if step.advances_depth and outcome.state in ("ok", "truncated") and advanced:',
      'if step.advances_depth and outcome.state in ("ok", "truncated"):']],
    '跳数只在'],
  ['M13 叶子也当展开起点', '../src/octoever/entity_graph/prompt.py',
    [['lines.append("孤立节点（没有边接回主图，只是线索，⛔ 不要再以它们为起点）："',
      'lines.append("其他节点："']],
    '孤立节点'],
  ['M14 Top-K 写死成 10', '../src/octoever/entity_graph/prompt.py',
    [['k = max(1, int(top_k))', 'k = 10']],
    '条件问题走'],
  ['M15 请求结束不复位追加词表', '../src/octoever/entity_graph/session.py',
    [['        await agen.aclose()\n        vocab.reset_extra(token)',
      '        await agen.aclose()']],
    '按请求装载'],
  ['M16 允许覆盖标准关系', '../src/octoever/entity_graph/custom_vocab.py',
    [['    if key in vocab.EDGE_KIND_KEYS or key == vocab.CUSTOM_KIND:',
      '    if False:']],
    '标准 15 种不可改'],
  ['M17 词表写面丢超管门', '../src/octoever/admin/platform_config_routes.py',
    [['    username, _ = _require_super_admin(request)\n    from ..entity_graph import custom_vocab',
      '    username, _ = ""\n    from ..entity_graph import custom_vocab']],
    '词表写面只对超管开'],
  ['M18 保存失败吞掉校验话术', '../src/octoever/static/user.html',
    [["          this.egvMsg = '❌ ' + (d.detail || '保存失败')",
      "          this.egvMsg = '❌ 保存失败'"]],
    '保存失败逐字回显'],
  ['M19 关联不判列级权限', '../src/octoever/entity_graph/prompt.py',
    [['        if a[1] not in visible_cols.get(a[0], set()) or b[1] not in visible_cols.get(b[0], set()):\n            continue',
      '        if False:\n            continue']],
    '关联只下发'],
  ['M20 路由不把语义层关联传下去', '../src/octoever/api/routes_entity_graph.py',
    [['max_parallel_steps=max_parallel, relations=relations,',
      'max_parallel_steps=max_parallel,']],
    '语义层表关联进研判提示词'],
  ['M21 表名不取裸名（限定名 vs 裸名对不上）', '../src/octoever/entity_graph/prompt.py',
    [['    return str(name or "").split(".")[-1].strip().lower()',
      '    return str(name or "").strip().lower()']],
    '比表名必须取裸名'],
  ['M22 批内独立性不再按批前 id 判', '../src/octoever/entity_graph/runner.py',
    [['                raw, known_node_ids=graph.node_ids(), max_n=max_parallel)',
      '                raw, known_node_ids=None, max_n=max_parallel)']],
    '批内独立性按'],
  ['M23 关闭并行的提示词仍追加批次段', '../src/octoever/entity_graph/prompt.py',
    [['    if n > 0:', '    if True:']],
    '并行关闭时提示词整块不出现'],
  ['M24 整批只计 1 步预算', '../src/octoever/entity_graph/runner.py',
    [['            steps_left -= (n - 1)', '            steps_left -= 0']],
    '整批 N 步计入 N 步预算'],
  ['M25 条件问题不再禁止重查全量', '../src/octoever/entity_graph/prompt.py',
    [['  3. **此后只从图上已有节点继续**', '  3. **继续取数**']],
    '条件问题：Top-K 后只许'],
  ['M26 条件回执不再提醒只按已有 id 展开', '../src/octoever/entity_graph/prompt.py',
    [['    if (getattr(graph, "nodes", None) or {}) and not _has_seed_nodes(graph):',
      '    if False:']],
    '条件问题在每轮回执里再提醒一次'],
  ['M27 图谱栏不再占主位', '../src/octoever/static/css/agent.css',
    [['.eg-graphpane{flex:1;min-width:0;overflow:hidden}',
      '.eg-graphpane{width:400px;flex-shrink:0;overflow:hidden}']],
    '宽屏三栏'],
  ['M28 三栏顺序把图谱与过程对调', 'src/views/GraphView.vue',
    [['<section class="eg-pane eg-graphpane">',
      '<section class="eg-pane eg-stepspane">']],
    '三栏顺序'],
  ['M29 详情栏不选中也常驻', 'src/views/GraphView.vue',
    [['<section v-if="drawerRow" class="eg-pane eg-detailpane">',
      '<section v-if="true" class="eg-pane eg-detailpane">']],
    '三栏顺序'],
  ['M30 图数据不再带 row_ref', 'src/lib/entity-graph-option.js',
    [['row_ref: p.row_ref })),\n      _type: n.type,',
      'row_ref: undefined })),\n      _type: n.type,']],
    '只带 step_id'],
  ['M31 点图不再把来源行带去详情', 'src/views/GraphView.vue',
    [['pickedRefs.value = prov.map(x => ({ step_id: Number(x.step_id) || 0, row_ref: x.row_ref }))',
      'pickedRefs.value = prov.map(x => ({ step_id: Number(x.step_id) || 0, row_ref: null }))']],
    '点了图却不开详情'],
  ['M32 点图不开详情', 'src/views/GraphView.vue',
    [['  drawer.value = first', '  drawer.value = 0']],
    '点了图却不开详情'],
  ['M33 结果表不高亮来源行', 'src/views/GraphView.vue',
    [[':class="{ \'eg-hitrow\': isPickedRow(drawerRow.step_id, i, r) }"', ':class="{}"']],
    '只写数字不标行'],
  ['M34 本步产出退回只报数字', 'src/views/GraphView.vue',
    [['<div class="eg-lab">本步产出</div>', '<div class="eg-lab">本步统计</div>']],
    '本步产出'],
  ['M35 增量 id 不再占位', 'src/views/GraphView.vue',
    [['    for (const nid of [...(delta.added_nodes || []), ...(delta.merged_nodes || [])]) {',
      '    for (const nid of []) {']],
    '用 id 占位'],
  ['M36 大图不再限先画 120', 'src/lib/entity-graph-option.js',
    [['const nodes = renderAll ? ordered : ordered.slice(0, maxDrawn)',
      'const nodes = renderAll ? ordered : ordered.slice(0)']],
    '大图渐进'],
  ['M37 前 N 个随机切', 'src/lib/entity-graph-option.js',
    [['  const ordered = [...pool].sort((a, b) =>\n'
      + '    (rank(b) - rank(a)) || ((Number(b.degree) || 0) - (Number(a.degree) || 0)))',
      '  const ordered = [...pool].sort(() => 0)']],
    '随机切前 120'],
  ['M38 「画出全部」点不动', 'src/views/GraphView.vue',
    [['@click="renderAll = true"', '@click="renderAll = false"']],
    '还有 N 个未画'],
  ['M39 重新查询不复位展开态', 'src/views/GraphView.vue',
    [['  renderAll.value = false', '  renderAll.value = renderAll.value']],
    '复位「画出全部」'],
  ['M40 done 不带取证摘要', '../src/octoever/entity_graph/runner.py',
    [['        "brief": brief,', '        "brief": "",']],
    'done 必须带取证摘要'],
  ['M41 模型没结论时替它编一句', '../src/octoever/entity_graph/brief.py',
    [['_txt(summary) if summary else "（模型没有给出结论）"',
      '_txt(summary or "本次研判未发现异常")']],
    '模型没给结论就如实写'],
  ['M42 摘要不带问题与范围', '../src/octoever/entity_graph/runner.py',
    [['            question=ctx.question, seeds=ctx.seeds, reason=reason, message=message,',
      '            question="", seeds=[], reason=reason, message=message,']],
    '只汇总计数'],
  ['M43 下载的不是后端原文', 'src/views/GraphView.vue',
    [["const blob = new Blob([brief.value], { type: 'text/markdown;charset=utf-8' })",
      "const blob = new Blob([''], { type: 'text/markdown;charset=utf-8' })"]],
    '下载的必须是后端原文'],
  ['M44 取证摘要按钮不出现', 'src/views/GraphView.vue',
    [['<button v-if="brief" class="eg-brief-btn"', '<button v-if="false" class="eg-brief-btn"']],
    '取证摘要入口'],
  ['M45 深色不回落到亮档（仍用浅色 hex）', 'src/lib/entity-graph-option.js',
    [["export const tokenColor = t =>\n  (isDarkTheme() ? TOKEN_COLOR_DARK : TOKEN_COLOR)[t] || '#94a3b8'",
      "export const tokenColor = t =>\n  TOKEN_COLOR[t] || '#94a3b8'"]],
    '按 `data-theme` 选深色一组'],
  ['M46 深色蓝令牌仍是浅色值', 'src/lib/entity-graph-option.js',
    [["blue: '#60a5fa'", "blue: '#4560dd'"]],
    '深色令牌在'],
  ['M47 深色令牌组少一个键', 'src/lib/entity-graph-option.js',
    [["slate: '#94a3b8', teal: '#2dd4bf',", "teal: '#2dd4bf',"]],
    '深色令牌组键集合'],
  ['M48 案件类型边的终点又写回案件', '../src/octoever/entity_graph/vocab.py',
    [['             frozenset({"case_type"}), True, {}, False, "indigo"),',
      '             frozenset({"case"}), True, {}, False, "indigo"),']],
    '类型是独立节点'],
  ['M49 提示词丢掉类型/枢纽段', '../src/octoever/entity_graph/prompt.py',
    [['        ("""## 类型 / 案件 / 枢纽', '        ("""## 类型']],
    '提示词钉住'],
  ['M50 indigo 浅色调成不可辨的深色', 'src/lib/entity-graph-option.js',
    [["  indigo: '#6366f1',", "  indigo: '#000000',"]],
    '新 token `indigo`'],
  ['M51 只有一组也补根', 'src/lib/entity-graph-option.js',
    [['  const virtualRoot = comps.length > 1', '  const virtualRoot = comps.length > 0']],
    '只有**多于一组**'],
  ['M52 根被当成实体（点它会清空选择）', 'src/lib/entity-graph-option.js',
    [["      _virtual: true,\n      _steps: [],\n      _prov: [],\n      _type: '研判入口（非实体）',",
      "      _virtual: false,\n      _steps: [],\n      _prov: [],\n      _type: '研判入口（非实体）',"]],
    '根是脚手架'],
  ['M53 每个点都连到根', 'src/lib/entity-graph-option.js',
    [['    ? comps.map(comp => [...comp].sort((a, b) =>', '    ? nodes.map(comp => [comp].sort((a, b) =>']],
    '每组只挂'],
  ['M54 根被算进节点数', 'src/lib/entity-graph-option.js',
    [['  const drawnCount = nodes.length\n', '  const drawnCount = nodes.length + 1\n']],
    '根⛔ 计入节点数'],
  ['M55 重新查询不复位根', 'src/views/GraphView.vue',
    [['  hasRoot.value = false\n', '\n']],
    '重新查询要复位'],
  ['M56 高亮只关详情不复位', 'src/views/GraphView.vue',
    [['@click="clearFocus"', '@click="drawer = 0"']],
    '显示全部'],
  ['M57 层级不推进（所有点同层）', 'src/lib/entity-graph-option.js',
    [['if (!layerOf.has(nb)) { layerOf.set(nb, d + 1); queue.push(nb) }',
      'if (!layerOf.has(nb)) { layerOf.set(nb, d); queue.push(nb) }']],
    '距种子的跳数'],
  ['M59 对话里登记了图谱帧却没有处理体', 'src/views/ChatView.vue',
    [['  entity_graph(evt, m) {', '  entity_graph_frame(evt, m) {']],
    '必须有处理体'],
  ['M60 done 帧不带图例', '../src/octoever/agent/tools.py',
    [['                 "legend": legend,', '                 "legend": {},']],
    '图例攒下来'],
  ['M61 内嵌卡另写一套画法', 'src/components/EntityGraphInline.vue',
    [['  const r = buildGraphOption({', '  const r = localOption({']],
    '走同一份画法'],
  ['M62 页面自己拼 option', 'src/views/GraphView.vue',
    [['  const r = buildGraphOption({', '  const r = pageOption({']],
    '页面⛔ 自己拼 option'],
  ['M63 落库的图在载荷里被丢键', '../src/octoever/agent/conversation_store.py',
    [['            "graphs": list(row.graphs or []),', '            "graphs": [],']],
    '读侧载荷必须带 `graphs`'],
  ['M64 写侧把「未知」压成空数组', '../src/octoever/agent/conversation_store.py',
    [['                graphs=None if graphs is None else list(graphs),',
      '                graphs=list(graphs or []),']],
    '`append_turn` 收 `graphs`'],
  ['M65 runner 不把图交下落库', '../src/octoever/agent/runner.py',
    [['            graphs=out.get("graphs"),', '            graphs=None,']],
    '必须把它交给 `append_turn`'],
  ['M66 刷新后不重建 m.eg', 'src/views/ChatView.vue',
    [['      eg: (Array.isArray(t.graphs) && t.graphs.length)',
      '      eg: (false && Array.isArray(t.graphs) && t.graphs.length)']],
    '`restore()` 用**同一个**'],
  ['M67 emit 攒帧但丢结果', '../src/octoever/agent/loop.py',
    [['                _remember_graph(graphs, _pending_graphs, data)',
      '                _remember_graph([], {}, data)']],
    '`emit` 里必须真的攒帧'],
  ['M58 hideOverlap 又管到边标签', 'src/lib/entity-graph-option.js',
    [["      labelLayout: p => (p.dataType === 'edge' ? null : { hideOverlap: true }),",
      "      labelLayout: { hideOverlap: true },"]],
    '静默藏掉关系名'],
  ['M68 放大按钮改成重画', 'src/views/GraphView.vue',
    [['@click="zoomBy(1.25)"', '@click="drawGraph"']],
    '四个操作都要接到'],
  ['M69 同一批节点也重建序列', 'src/lib/chart.js',
    [['{ notMerge: !same }', '{ notMerge: true }']],
    '必须走 merge'],
  ['M70 查找只计数不高亮', 'src/lib/chart.js',
    [["inst.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: idx })",
      "inst.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: [] })"]],
    '查找靠 `highlight`'],
  ['M71 去图谱页不带问题', 'src/components/EntityGraphInline.vue',
    [['  app.graphPrefill = props.question ? { question: props.question } : null',
      '  app.graphPrefill = null']],
    '「去图谱页」要把**问题**带过去'],
  ['M72 图谱页不接预填', 'src/views/GraphView.vue',
    [['  question.value = app.graphPrefill.question', "  question.value = ''"]],
    '接住并清掉'],
  ['M73 对话里不记问题', 'src/views/ChatView.vue',
    [['    if (evt.question) eg.question = evt.question',
      '    if (false) eg.question = evt.question']],
    '要先记下来'],
  ['M74 store 不导出预填', 'src/stores/app.js',
    [['  return { activeTab, graphPrefill,', '  return { activeTab,']],
    '换屏的**唯一**通道'],
  ['M75 边标签不摘出 LabelManager', 'src/lib/chart.js',
    [['{ t.disableLabelLayout = true; n++ }', '{ t.disableLabelLayout = false; n++ }']],
    '边标签必须摘出 LabelManager'],
  ['M76 打标后不再渲染一帧', 'src/lib/chart.js',
    [['    if (_unmanageEdgeLabels(g.inst)) {', '    if (false) {']],
    '还要再渲染一帧'],
  ['M77 缩放退回 graphRoam', 'src/lib/chart.js',
    [['  inst.setOption({ series: [{ zoom: next }] })',
      "  inst.dispatchAction({ type: 'graphRoam', seriesIndex: 0, zoom: factor })"]],
    '缩放走'],
  ['M78 内嵌卡挂载不画', 'src/components/EntityGraphInline.vue',
    [['onMounted(() => { nextTick(draw) })', 'onMounted(() => {})']],
    '首次挂载必须'],

  /* 🆕 B2/B3/B4（领域包 / 体检 / 零硬编码闸门）—— 与上面那批同形。 */
  ['M79 体检「读不到」写成齐全', '../src/octoever/static/user.html',
    [["      if (s === 'unknown') return '❔ 未能读取表结构（未知 ≠ 缺失）'",
      "      if (s === 'unknown') return '✅ 绑定齐全'"]],
    '三态文案'],
  ['M80 体检把降级当成缺失', '../src/octoever/entity_graph/doctor.py',
    [['    if degraded:', '    if False:']],
    '体检端点'],
  ['M81 词表退回模块级字面量', '../src/octoever/entity_graph/vocab.py',
    [['NODE_TYPES: tuple[NodeType, ...] = DEFAULT_PACK.nodes',
      'NODE_TYPES: tuple[NodeType, ...] = ()']],
    '词表从领域包构建'],

  /* 🆕 E2 证据包导出。 */
  ['M82 导出时前端另算统计', 'src/views/GraphView.vue',
    [['      stats: stats.value || {},', '      stats: { nodes: graph.value.nodes.length },']],
    '导出用屏上这份 stats'],
  /* 🔴 2026-11-19 改判：回放卡**允许**导出了（用户报障），但必须自己声明缺步骤。
     这条变异删掉的是那个声明 —— 空 `steps` 会被读成"一步都没跑"。 */
  ['M83 回放卡导出不标记缺步骤', 'src/components/EntityGraphInline.vue',
    [['    brief: props.brief || \'\',\n    steps_missing: true,\n',
      '    brief: props.brief || \'\',\n']],
    '回放卡导出必须显式声明'],
  ['M84 内嵌卡不带载荷（导入回来但从不传）', 'src/views/ChatView.vue',
    [['                               :payload="m.eg.payload || null" />',
      '                               />']],
    '把载荷原样交给卡片'],

  /* 🆕 E3 证据强度 + 负证据。 */
  ['M85 强度缺失时回落 0', '../src/octoever/entity_graph/graph.py',
    [['    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):\n        return None',
      '    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):\n        value = 0']],
    '边强度只在**声明且数值**时下发'],
  ['M86 边宽跨 kind 比大小', 'src/lib/entity-graph-option.js',
    [['const r = strengthScale.get(e.kind)', 'const r = strengthScale.get("__all__")']],
    '边宽只在**同一种关系内**缩放'],
  ['M87 零行一律记负证据（不看 intent）', '../src/octoever/entity_graph/runner.py',
    [['    if outcome.state == "empty":', '    if True:']],
    '负证据：`intent` 可省'],
  ['M88 时间线不标「已查无」', 'src/views/GraphView.vue',
    [['class="eg-negchip"', 'class="eg-negchip-x"']],
    '「已查无」要画在过程栏'],
  ['M89 `done` 帧不带 negatives', 'src/views/ChatView.vue',
    [['negatives: evt.negatives || [],', 'negatives: [],']],
    '载荷带 `negatives`'],

  /* 🆕 2026-11-19：路由句。删掉它不会让任何用例红，只会让模型"忘记"这个工具
     —— 症状与本文件守的其它几条相反：**仪表全绿、图上什么都没有**。 */
  ['M90 工具描述丢了路由句', '../src/octoever/agent/tools.py',
    [['**先调用本工具**', '**可以用**']],
    '工具描述必须有路由句'],

  /* 🆕 2026-11-19：部分证据包 —— manifest 把"缺步骤"写死成完整。 */
  ['M91 manifest 把缺步骤写成完整', '../src/octoever/entity_graph/evidence.py',
    [['"steps_complete": not steps_missing,', '"steps_complete": True,']],
    'manifest 必须标记步骤明细缺失'],

  /* 🆕 E4：归因 + 灰度。 */
  ['M92 降级态仍判表列映射错', '../src/octoever/entity_graph/attribution.py',
    [['if cause == CAUSE_SCHEMA and schema_degraded:', 'if False:']],
    'schema 降级落 unknown'],
  ['M93 `done` 不带 failure_buckets', '../src/octoever/entity_graph/runner.py',
    [['"failure_buckets": buckets,', '"failure_buckets": {},']],
    'failure_buckets'],
  ['M94 未知提示词版本原样放行', '../src/octoever/entity_graph/prompt.py',
    [['return v if v in _BUILDERS else PROMPT_VERSION', 'return v']],
    '未知版本回落'],
  ['M95 步骤行不画失败归因', 'src/views/GraphView.vue',
    [['class="eg-cause"', 'class="eg-cause-x"']],
    '失败归因'],

  /* 🆕 E5：节点标签。五条各打一个静默面：阈值边界 / 出厂口径 / 载荷接线 /
     「未判」被写成已判 / 勾选不聚焦。 */
  ['M96 标签阈值边界写成 >', '../src/octoever/entity_graph/labels.py',
    [['value < float(rule.threshold)', 'value <= float(rule.threshold)']],
    '标签判定'],
  ['M97 出厂规则阈值被改小', '../src/octoever/entity_graph/domain_pack.py',
    [['threshold=300000', 'threshold=3000']],
    '出厂四规则'],
  ['M98 节点不带 labels 键', '../src/octoever/entity_graph/runner.py',
    [['node["labels"] = keys', 'node["labels_x"] = keys']],
    'done.labels'],
  ['M99 「未判」被写成已判', 'src/views/GraphView.vue',
    [['labelsEvaluated.value = lb.evaluated !== false',
      'labelsEvaluated.value = true']],
    '未判≠0 命中'],
  ['M100 勾了标签也不聚焦', 'src/lib/entity-graph-option.js',
    [['const labelDim = labelFocus.size > 0', 'const labelDim = false']],
    '标签要画出来'],
  ['M101 金融阈值抄公安', '../src/octoever/entity_graph/finance_pack.py',
    [['threshold=500000', 'threshold=300000']],
    '金融口径四规则'],
  ['M102 金融夜间写死公安时间列', '../src/octoever/entity_graph/finance_pack.py',
    [['time_col="txn_at"', 'time_col="transfer_time"']],
    '金融口径四规则'],
  ['M103 把转账边算进身份关系', '../src/octoever/entity_graph/cluster.py',
    [['"account_card", "shares_account"', '"account_card", "transfers", "shares_account"']],
    '串并案'],
  ['M104 同案共享也算串并案', '../src/octoever/entity_graph/cluster.py',
    [['len(cases) >= 2', 'len(cases) >= 1']],
    '串并案'],
  ['M105 勾了组也不聚焦', 'src/lib/entity-graph-option.js',
    [['const clusterDim = clusterFocus && !(activeIds && activeIds.has(n.id))',
      'const clusterDim = false']],
    '串并案要画出来'],
  ['M106 组色被丢掉（只画类型色）', 'src/lib/entity-graph-option.js',
    [[': (cIdx >= 0 ? clusterColor(cIdx) : ink.surface),',
      ': (cIdx >= 0 ? ink.surface : ink.surface),']],
    '串并案要画出来'],
  ['M107 超出的组被静默吞掉', 'src/views/GraphView.vue',
    [['clustersTruncated.value = Number(cl.truncated) || 0',
      'clustersTruncated.value = 0']],
    '串并案要画出来'],
  ['M108 空值也算相等（全库同姓成同一人）', '../src/octoever/entity_graph/resolve.py',
    [['return bool(va) and bool(vb) and va == vb', 'return va == vb']],
    '实体归一要能确认'],
  ['M109 证件号冲突不否决号码命中', '../src/octoever/entity_graph/resolve.py',
    [['return "conflict" if id_card_conflict(row_a, row_b) else "match"',
      'return "match"']],
    '实体归一要能确认'],
  ['M110 未判被当成 0 个候选', 'src/views/GraphView.vue',
    [['mergeEvaluated.value = mg.evaluated !== false',
      'mergeEvaluated.value = true']],
    '实体归一要画出来'],
  ['M111 台账开关失效（SQL 原文永远落库）', '../src/octoever/utils/entity_graph_run_store.py',
    [['    if keep_sql:', '    if True:']],
    '运行台账要能落库'],
  ['M112 台账不在唯一漏斗写（agent 那条路不记账）', '../src/octoever/entity_graph/session.py',
    [['            if event.get("event") == "done":\n'
      + '                await asyncio.to_thread(_record_run, ctx, pack, event.get("data") or {})',
      '            if False:\n'
      + '                await asyncio.to_thread(_record_run, ctx, pack, event.get("data") or {})']],
    '运行台账要能落库'],
  ['M113 台账关闭被画成「还没有运行记录」', 'src/views/GraphView.vue',
    [["        {{ runsEnabled ? '还没有运行记录' : '运行台账已关闭（平台配置）' }}",
      "        {{ '还没有运行记录' }}"]],
    '运行台账要画出来'],
  ['M114 研判总览越界 import 对话屏（缝 2 焊死）',
    'src/views/investigation/OverviewView.vue',
    [["import { Icons } from '../../components/icons.js'",
      "import { Icons } from '../ChatView.vue'"]],
    '研判总览要能画出来'],
  ['M115 台账领域包 id 读错字段（列永远空串）', '../src/octoever/entity_graph/session.py',
    [['getattr(pack, "pack_id", "")', 'getattr(pack, "id", "")']],
    '研判总览后端缝'],
  // 🔴 空态那颗按钮是**唯一的出路**：tab 键写错 ⇒ 点了什么都不发生、也不报错。
  //    所以键必须逐字钉住（不是「有个按钮」就行）。
  ['M116 空态「去研判图谱」按钮点不动（tab 键拼错）', 'src/views/investigation/OverviewView.vue',
    [["@click=\"app.activeTab = 'graph'\"", "@click=\"app.activeTab = 'grpah'\""]],
    '研判总览要能画出来'],
  // 串并案（批 1）三个静默失效面：tab 键拼错 ⇒ 点了没反应；
  // 转待核走 POST ⇒ 永远删不掉（只覆盖成 confirmed/excluded 之外的非法值或 400）；
  // 两种空态合并 ⇒ 把「没跑过」说成「没有簇」。
  ['M117 串并案 tab 键拼错（点了还是空白）', 'src/App.vue',
    [["key: 'clusters'", "key: 'cluster'"]],
    '串并案要能处置'],
  ['M118 转待核用 POST 而不是 DELETE（永远删不掉）', 'src/views/investigation/ClustersView.vue',
    [["{ method: 'DELETE' }", "{ method: 'POST' }"]],
    '串并案要能处置'],
  ['M119 没跑过与没簇合并（把"没查"说成"没有"）', 'src/views/investigation/ClustersView.vue',
    [['这次没有跨案共享的实体组', '还没有可看的簇']],
    '串并案要能处置'],
  // 驾驶舱（批 2）三个静默失效面：成功运行混进归因 / 空窗口画一排 0 的砖 /
  // 端点读全平台台账。三者都**不报错**，画出来还像模像样。
  ['M120 成功运行被算进失败归因（每个 run 都「归不了因」）',
    '../src/octoever/api/routes_investigation.py',
    [['    failed = [r for r in rows if (r.get("primary_cause") or "")]',
      '    failed = rows']],
    '驾驶舱要能算对'],
  ['M121 空窗口也画一排 0 的砖（把"没跑"说成"失败 0 次"）',
    'src/views/investigation/CockpitView.vue',
    [['v-else-if="sample === 0"', 'v-else-if="false"']],
    '驾驶舱要能画出来'],
  ['M122 驾驶舱读全平台台账（别人的失败率画成自己的）',
    '../src/octoever/api/routes_investigation.py',
    [['    tenant_id = get_tenant(request)\n    days = max(1, min(int(days or 30), 365))',
      '    tenant_id = ""\n    days = max(1, min(int(days or 30), 365))']],
    '驾驶舱要能算对'],
  // 资金链（批 3）三个静默失效面：缺金额当 0 / 两种空态合并 / 重跑不清旧边。
  ['M123 缺金额的边当 0 元（总额与过账凭空出现）',
    'src/views/investigation/FinanceView.vue',
    [['return Number.isFinite(n) ? n : null', 'return Number.isFinite(n) ? n : 0']],
    '资金链要能算对'],
  ['M124「没有资金边」与「有边没金额」合并（把不知道说成没有）',
    'src/views/investigation/FinanceView.vue',
    [['v-else-if="!flowEdges.length"', 'v-else-if="!moneyEdges.length"']],
    '资金链要能画出来'],
  ['M125 换一次运行不清空旧边（上一轮资金链画在新问题上）',
    'src/views/GraphView.vue',
    [['  app.graphNodesById = {}\n  app.graphEdges = []', '  app.graphNodesById = {}']],
    '资金链要能算对'],
  // A8 交互（2026-11-22）三个静默失效面：拿名字当种子取 / 路径按方向搜 / 换图不清旧路径。
  ['M126「从节点继续」拿实体名字当种子值（查出一张空图且不报错）',
    'src/views/GraphView.vue',
    [['seeds.value = [{ type: n.type, id: n.id }]', 'seeds.value = [{ type: n.type, id: n.label }]']],
    '从节点继续只预填'],
  ['M127 路径按有向边搜（A→B 反着走判成不连通）',
    'src/views/GraphView.vue',
    [['    adj.get(e.target).push({ to: e.source, e })\n', '']],
    '当前图内路径'],
  ['M128 换一次运行不清旧路径（上一张图的路径画在新图上）',
    'src/views/GraphView.vue',
    [['  focusNode.value = null\n  pathPicks.value = []\n  lastResultId = 0',
      '  focusNode.value = null\n  lastResultId = 0']],
    '当前图内路径'],
  // 🔴 A2 时间维度（2026-11-22）：三个都不报错，只是「看起来正常」。
  ['M129 没时间的边被当成窗外（未知说成没有）',
    'src/lib/entity-graph-option.js',
    [['if (!sp) { timeStats.untimed++; continue }',
      'if (!sp) { timeStats.outside++; continue }']],
    '时间窗外只变暗'],
  ['M130 时间窗只算统计、不改透明度（窗形同虚设）',
    'src/lib/entity-graph-option.js',
    [['opacity: (dim || outsideTime) ? 0.08 : (e.kind === \'custom\' ? 0.8 : 0.6),',
      'opacity: dim ? 0.08 : (e.kind === \'custom\' ? 0.8 : 0.6),']],
    '时间窗外只变暗'],
  ['M131 换一次运行不清旧时间窗（新图被上一轮窗口静默变暗）',
    'src/views/GraphView.vue',
    [["  lastResultId = 0\n  // 🆕 A2：时间窗同理 —— 旧窗口套在新图上，会把新边静默变暗成「窗外」。\n  timeMode.value = false\n  timeLo.value = ''\n  timeHi.value = ''\n  timeStats.value = null",
      "  lastResultId = 0"]],
    '时间窗要接上'],
  // A9 自动研判（2026-11-22）三个静默失效面：误点即毁 / 失败说成成功 / 试跑同步等。
  ['M132 删除一键就删（误点即毁计划，没有第二次确认）',
    'src/views/investigation/PlansView.vue',
    [['  if (armedId.value !== p.id) {', '  if (false) {']],
    '计划屏的失败面'],
  ['M133 上次失败显示成「上次成功」（失败被静默粉饰）',
    'src/views/investigation/PlansView.vue',
    [["if (p.last_status === 'failed') return '上次失败'",
      "if (p.last_status === 'failed') return '上次成功'"]],
    '计划屏的四档状态与默认时刻'],
  ['M134 试跑端点改回同步等（60s 反代必断，用户再点一次 = 双花）',
    '../src/octoever/api/routes_investigation.py',
    [['async def run_plan_now(request: Request, plan_id: str):',
      'def run_plan_now(request: Request, plan_id: str):']],
    '计划屏的四档状态与默认时刻'],
  // A9 之后（2026-11-23 浏览器验证）补的三处「静默」：起点不存在的实体 / 类型下拉空着 / 路径入口藏起来。
  ['M135 以它为起点把节点 id 当原始值（种子二次归一 ⇒ suspect:suspect:1，起点静默不存在）',
    'src/views/GraphView.vue',
    [["  const rawId = n.id.startsWith(prefix) ? n.id.slice(prefix.length) : n.id",
      '  const rawId = n.id']],
    '从节点继续只预填'],
  ['M136 开屏不取图例（类型下拉在第一次跑完之前永远是空的）',
    'src/views/GraphView.vue',
    [['onMounted(loadLegend)', 'onMounted(() => {})']],
    '研判图谱开屏先取一次图例'],
  ['M137 「路径」钮点下去切了时间窗（钮在操作条、行为接错支）',
    'src/views/GraphView.vue',
    [[':class="{ on: pathMode }" @click="togglePathMode"',
      ':class="{ on: pathMode }" @click="toggleTimeMode"']],
    '当前图内路径：只在本图、无向'],
  ['M138 归一不再剥前缀（节点 id 再归一一次就多一层前缀）',
    '../src/octoever/entity_graph/vocab.py',
    [['    if nt.id_prefix and s.startswith(nt.id_prefix):', '    if False:']],
    'normalize_id` 幂等'],
]


/* ── P2-①：研判图谱进对话（内嵌出图）───────────────────────────────────────
   🔴 这一批的三个静默失效面（都**不报错**）：
   1. **画法分叉**：对话里另写一套 option ⇒ 两张图都能画，口径慢慢不一样；
   2. **登记了不处理**：`STAGES` 加了 `entity_graph`、`ChatView` 没处理体 ⇒ 帧被丢，
      工具卡写「已完成」，图哪里都不出现；
   3. **图例没跟下来**：`legend` 只在 `query_started` 里有，而界面要等 `done` 才有图
      ⇒ 点全画成中性灰、关系名退回 kind 原文。
   每条判据都配了红色变异（M59~M61）。 */
const CHATV = 'src/views/ChatView.vue'
const EGI = 'src/components/EntityGraphInline.vue'
const chatv = stripJs(read(CHATV))
const egiRaw = read(EGI)
const egi = stripJs(egiRaw)
// 🆕 E2 证据包下载器（两个入口共用一份）。
const xhs = read('src/lib/evidence-export.js')
// 🆕 2026-11-19：回放卡的部分证据包 —— manifest 必须自己说出「缺步骤明细」。
const evPy = stripPy(read('src/octoever/entity_graph/evidence.py', REPO))
const evjs = stripJs(read('src/lib/agent-events.js'))
const eventsPy = stripPy(read('src/octoever/agent/events.py', REPO))
const toolsPy = stripPy(read('src/octoever/agent/tools.py', REPO))
const labelsJs = stripJs(read('src/lib/tool-labels.js'))

assert(/= buildGraphOption\(\{/.test(gv) && /from '\.\.\/lib\/entity-graph-option'/.test(gv)
  && !/series: \[\{\s*type: 'graph'/.test(gv) && !/labelLayout/.test(gv),
  '🔴 页面⛔ 自己拼 option：画法只有一份（`lib/entity-graph-option.js`）—— 两份都能画，口径会静默分叉')

assert(/= buildGraphOption\(\{/.test(egi) && /from '\.\.\/lib\/entity-graph-option\.js'/.test(egi)
  && !/series: \[\{\s*type: 'graph'/.test(egi) && !/labelLayout/.test(egi)
  && !/exec_sql/.test(egi) && !/trimmed_columns/.test(egi),
  '🔴 内嵌卡走同一份画法（⛔ 另写一套），且 ⛔ 读 `exec_sql` / 被裁列名')

assert(/'entity_graph'/.test(evjs) && /STAGES\s*=\s*\[[\s\S]*?'entity_graph'/.test(evjs)
  && /HANDLED\s*=\s*\[[\s\S]*?'entity_graph'/.test(evjs),
  '🔴 前端登记 stage 必须**两处都有**（`STAGES` 认它 / `HANDLED` 有去处）')

assert(/CONTRACT_VERSION = 8/.test(evjs) && /^CONTRACT_VERSION = 8/m.test(eventsPy),
  '🔴 契约版本前后端**同批**抬到 8（对不上 ⇒ 每帧一句警告，一片噪声）')

assert(/entity_graph\(evt, m\) \{/.test(chatv)
  && /Object\.assign\(eg, egFromGraphRecord\(\{/.test(chatv)
  && /graph: evt\.graph \|\| \{\}/.test(chatv)
  && /legend: evt\.legend \|\| \{\}/.test(chatv),
  '🔴 `ChatView` 必须有处理体：`done` 才落图、**图例一起收**（缺 ⇒ 点全灰），且归一化走 `egFromGraphRecord()`')

assert(/<EntityGraphInline/.test(chatv) && /from '\.\.\/components\/EntityGraphInline\.vue'/.test(chatv),
  '🔴 图要画**在对话里**：工具卡旁边挂内嵌卡（⛔ 只给一个跳转链接 —— 用户明确否掉的那版）')

assert(/disposeGraph\(el\.value\)/.test(egi) && /onBeforeUnmount/.test(egi),
  '🔴 组件卸载必须 `disposeGraph`（ECharts 实例与 resize 监听一起泄漏）')

assert(/onMounted\(\(\) => \{ nextTick\(draw\) \}\)/.test(egi)
  && /watch\(\(\) => props\.graph, \(\) => \{ nextTick\(draw\) \}/.test(egi),
  '🔴 首次挂载必须 `onMounted(draw)`：刷新恢复的卡是**带图创建**的（`props.graph` 从不变化 ⇒ `watch` 一次都不跑），只有 `watch` 时画布永远空着，而标题/计数/图例照常渲染 —— 现象是「图出来了，刷新之后就没了」')

assert(/"legend": legend,/.test(toolsPy) && /kind == "query_started"[\s\S]{0,300}?legend = /.test(toolsPy),
  '🔴 工具把 `query_started` 的图例攒下来、跟 `done` 一起推 —— 否则对话里的图没有颜色')

/* 🆕 2026-11-19 实测：同一问题两次，模型一次调、一次改走手工 SQL（17 步 sql_query、
   `entity_graph` 0 次）—— 工具装配着、schema 也发了，图照样不出现。判据只能钉在
   描述里的路由句上：它存在，模型才被明确告知「这种情况下第一动作是它」。 */
assert(/先调用本工具/.test(toolsPy) && /串一下/.test(toolsPy),
  '🔴 工具描述必须有路由句（「研判 / 串一下 / 关系网」⇒ **先调用本工具**）—— 漏了 ⇒ 模型改走手工 SQL，图哪里都不出现')

assert(/entity_graph:\s*'查关系图谱'/.test(labelsJs),
  '🔴 工具卡要有中文名（漏了 ⇒ 步骤条直接显示英文 `entity_graph`）')

/* ── P2-① 尾巴：研判图**落库**（2026-11-15）─────────────────────────────
   🔴 这一批的三个静默失效面（同样都不报错）：
   1. **列没建全**：模型 / 迁移 / `ensure_*` 三条腿少一条 ⇒ MySQL 上 `Unknown
      column` 只在真去读那一列时才炸，而 ORM 的 `select` 是全列 ⇒ 整条会话恢复 500；
   2. **写侧没接**：帧攒了、`append_turn` 不收（或把 NULL 压成 `[]`）⇒ 刷新后图没了，
      没有任何红灯；
   3. **读侧没接**：`restore()` 不重建 `m.eg` ⇒ 与第 2 条**症状完全相同**
      （刷新后那张卡凭空消失），只修一处会以为修好了。 */
const MODEL = 'src/octoever/models/agent.py'
const UTIL = 'src/octoever/models/utilities.py'
const STORE = 'src/octoever/agent/conversation_store.py'
const LOOP = 'src/octoever/agent/loop.py'
const AGENT_RUNNER = 'src/octoever/agent/runner.py'
const MIG = 'alembic/versions/9a8b7c6d5e4f_add_agent_turn_graphs.py'
const modelPy = stripPy(read(MODEL, REPO))
const utilPy = stripPy(read(UTIL, REPO))
const storePy = stripPy(read(STORE, REPO))
const loopPy = stripPy(read(LOOP, REPO))
const runnerPy = stripPy(read(AGENT_RUNNER, REPO))
const migPy = fs.readFileSync(path.join(REPO, MIG), 'utf8')

assert(/graphs: Mapped\[list \| None\] = mapped_column\(JSON, nullable=True, default=None\)/.test(modelPy),
  '🔴 `AgentTurn.graphs` 必须可空无 DEFAULT（三态：NULL = 没有这个信息，⛔ 压成 `[]`）')

assert(/_TURN_GRAPHS_DDL = \("graphs", "JSON"\)/.test(utilPy)
  && /_TURN_CHARTS_DDL, _TURN_GRAPHS_DDL\]\)/.test(utilPy),
  '🔴 第三条腿：`ensure_*` 的 DDL 常量 + 接进 `_ensure_columns`（漏了 = 没跑迁移的库上 500）')

assert(/revision: str = '9a8b7c6d5e4f'/.test(migPy)
  && /down_revision[^=]*= 'f5d8a2c4e6b9'/.test(migPy)
  && /if col not in _columns\(_TABLE\)/.test(migPy),
  '🔴 迁移接在当时的 head 上，且带**幂等守卫**（`ensure_*` 可能已经补过 ⇒ 撞 1060）')

assert(/graphs: list \| None = None,/.test(storePy)
  && /graphs=None if graphs is None else list\(graphs\)/.test(storePy),
  '🔴 写侧：`append_turn` 收 `graphs`，且 **NULL 保持 NULL**（⛔ `list(graphs or [])`）')

assert(/"graphs": list\(row\.graphs or \[\]\)/.test(storePy),
  '🔴 读侧载荷必须带 `graphs`（`ChatView.restore()` 靠它重建那张卡）')

assert(/_remember_graph\(graphs, _pending_graphs, data\)/.test(loopPy)
  && /_GRAPHS_MAX = 3/.test(loopPy),
  '🔴 `emit` 里必须真的攒帧（并在 `on_event is None` 早退**之前**），且有上限')

assert((loopPy.match(/"graphs": list\(graphs or \[\]\)/g) || []).length >= 3,
  '🔴 三条出口同形：`_final_result` / `_paused_result` / `_snapshot_payload` 都要带 `graphs`')

assert(/raw_graphs = resume_from\.get\("graphs"\)/.test(loopPy),
  '🔴 恢复路径要接回快照里的图（暂停不写 `agent_turns` 行，图又重算不出来）')

assert(/graphs=out\.get\("graphs"\),/.test(runnerPy),
  '🔴 `runner` 必须把它交给 `append_turn` —— 攒了不落 = 等于没攒')

assert(/function egFromGraphRecord\(rec\)/.test(chatv)
  && /Object\.assign\(eg, egFromGraphRecord\(\{/.test(chatv)
  && /eg: \(Array\.isArray\(t\.graphs\)/.test(chatv),
  '🔴 刷新那一遍：`restore()` 用**同一个** `egFromGraphRecord()` 重建 `m.eg`（两处各拼一份必漂）')

/* ── P2-① 尾巴 2：研判图的**交互**（缩放 / 复位 / 查找 / 存图 + 布局不重排）─────
   🔴 这一批的三个静默失效面：
   1. **交互靠重画实现**：点「放大」就 `setOption(notMerge)` ⇒ 力导向重跑，图当场重排、
      用户的缩放也被复位 —— 比不能缩放更糟，而且**不报错**；
   2. **查找做成过滤**：点从图上消失，"图里少了一块"没有任何解释（同图例那条纪律）；
   3. **「去图谱页」只换屏**：问题没带过去 ⇒ 用户要重打一遍，看起来像按钮没用。
   ⚠️ 下拉框（`开始研判` 那一排）与画布操作条是**两件事**：前者发起研判（花钱），
   后者只动视图。判据要盯住"操作条不触发重画"。 */
const APPSTORE = 'src/stores/app.js'
const appStore = stripJs(read(APPSTORE))

assert(/export function graphZoom\(el, factor\)/.test(chart)
  && /export function graphResetView\(el\)/.test(chart)
  && /export function graphFind\(el, q\)/.test(chart)
  && /export function graphPng\(el, filename\)/.test(chart),
  '🔴 缩放/复位/查找/存图是 `lib/chart.js` 的四个出口（两处屏共用一份，⛔ 页面里各写）')

assert(/function graphSig\(option\)/.test(chart)
  && /const same = g\.sig === sig/.test(chart)
  && /\{ notMerge: !same \}/.test(chart),
  '🔴 节点/边 id 集合不变时必须走 merge（`notMerge` 会重跑力导向 —— 点一步图就重排、缩放也复位）')

assert(/@click="zoomBy\(1\.25\)"/.test(gv) && /@click="zoomBy\(0\.8\)"/.test(gv)
  && /@click="resetView"/.test(gv) && /@keydown\.enter="doFind"/.test(gv) && /@click="savePng"/.test(gv)
  && /graphZoom, graphResetView, graphFind,/.test(gv),
  '🔴 研判图谱页：四个操作都要接到 `lib/chart.js`（⛔ 只画按钮不接线）')

const zoomBlock = (gv.match(/function zoomBy\(f\)\s*\{([\s\S]*?)\n\}/) || [])[1] || ''
const resetBlock = (gv.match(/function resetView\(\)\s*\{([\s\S]*?)\n\}/) || [])[1] || ''
assert(zoomBlock && resetBlock && !/drawGraph/.test(zoomBlock) && !/drawGraph/.test(resetBlock),
  '🔴 操作条只动视图：缩放/复位里⛔ 出现 `drawGraph`（重画 = 重跑力导向 = 图重排）')

assert(/inst\.dispatchAction\(\{ type: 'highlight', seriesIndex: 0, dataIndex: idx \}\)/.test(chart)
  && /inst\.dispatchAction\(\{ type: 'downplay', seriesIndex: 0 \}\)/.test(chart)
  && /没有匹配的实体（图里的点一个都没少）/.test(gv),
  '🔴 查找靠 `highlight` + 先 `downplay`，⛔ 过滤数据 —— 点从图上消失就没有解释了')

assert(/@click="openPage"/.test(egi) && /app\.graphPrefill = props\.question/.test(egi)
  && /app\.activeTab = 'graph'/.test(egi),
  '🔴 内嵌卡「去图谱页」要把**问题**带过去（⛔ 只换屏：用户又得重打一遍）')

assert(/app\.graphPrefill && app\.graphPrefill\.question/.test(gv)
  && /question\.value = app\.graphPrefill\.question/.test(gv)
  && /app\.graphPrefill = null/.test(gv),
  '🔴 图谱页要**接住并清掉**预填的问题（留着 ⇒ 下次进屏旧问题又冒出来）')

assert(/const graphPrefill = ref\(null\)/.test(appStore)
  && /return \{ activeTab, graphPrefill,/.test(appStore),
  '🔴 store 是换屏的**唯一**通道（没有 router）：`graphPrefill` 必须存进去并导出')

assert(/if \(evt\.question\) eg\.question = evt\.question/.test(chatv)
  && /question: rec\.question \|\| ''/.test(chatv)
  && /:question="m\.eg\.question \|\| ''"/.test(chatv),
  '🔴 问题只在 `start` 帧里 ⇒ `ChatView` 要先记下来，内嵌卡才带得走（落库那份在 `graphs[].question`）')

/* 🆕 E2 证据包导出：两个入口共用一份下载器，请求体**就是** `done` 载荷。
   🔴 三条只能靠结构守的红线（都不报错）：
     ① 前端另算统计 ⇒ 包里与屏上不一致；
     ② 刷新恢复的卡也允许导出 ⇒ 包里缺步骤明细，看起来却是完整包；
     ③ 两个入口各拼一次请求体 ⇒ 迟早一处少带 `steps`。 */
assert(/class="eg-export-btn"/.test(gv) && /@click="exportPack"/.test(gv)
  && /stats: stats\.value \|\| \{\}/.test(gv) && /steps: timeline\.value\.map/.test(gv)
  && /import \{ exportEvidence \} from '\.\.\/lib\/evidence-export\.js'/.test(gv),
  '🔴 研判图谱页：导出用屏上这份 stats/graph/steps（⛔ 前端另算），且走共用下载器')

/* 🔴🔴 2026-11-19（用户报障「导出灰掉」后放开）：回放卡**也能导出**，但必须显式
   声明 `steps_missing`。三条静默失效（都不报错）：
   ① 一律灰掉 ⇒ 刷新后那份图永远带不走（用户报的就是这个）；
   ② 悄悄发空 `steps` 不声明 ⇒ 包里 `step_count: 0` 被读成"一步都没跑"，
      而 `stats.steps_used` 明明写着几步；
   ③ 回放卡不带摘要 ⇒ 包里 `brief.md` 写"未携带"，而屏上的卡明明有摘要。 */
assert(/:disabled="!exportPayload \|\| exporting"/.test(egi)
  && /payload: \{ type: Object, default: null \}/.test(egi)
  && /brief: \{ type: String, default: '' \}/.test(egi)
  && /steps_missing: true/.test(egi)
  && /exportEvidence\(exportPayload\.value\)/.test(egi)
  && /刷新恢复的卡片没有步骤明细/.test(egi)
  && /import \{ exportEvidence \} from '\.\.\/lib\/evidence-export\.js'/.test(egi),
  '🔴 内嵌卡：回放卡导出必须显式声明 `steps_missing` 并带上摘要（⛔ 空 steps 冒充完整包）')

assert(/:payload="m\.eg\.payload \|\| null"/.test(chatv)
  && /payload: rec\.payload \|\| null/.test(chatv)
  && /payload: \{\s*termination: evt\.termination/.test(chatv),
  '🔴 `ChatView` 要在 `done` 帧把载荷原样交给卡片；恢复路径没有载荷（落库只存步数）')

assert(/export async function exportEvidence/.test(xhs)
  && /\/api\/v1\/entity-graph\/export/.test(xhs)
  && /Content-Disposition/.test(xhs),
  '🔴 共用下载器只打一次 `POST /entity-graph/export`，文件名以服务端 `Content-Disposition` 为准')

/* 🔴 部分证据包的「如实标记」在服务端：manifest 必须写 `steps_complete: false`
   与原因。⛔ 不能只留 `step_count: 0` —— 那读起来像"一步都没跑"，
   而 `stats.steps_used` 可能写着 5；两个真值源谁也不能覆盖谁。 */
assert(/FORMAT_VERSION = 3/.test(evPy)
  && /"steps_complete": not steps_missing/.test(evPy)
  && /"steps_missing_reason": \(/.test(evPy),
  '🔴 证据包 manifest 必须标记步骤明细缺失（`steps_complete` / `steps_missing_reason`）')

/* 🆕 E3 证据强度 + 负证据。🔴 四条静默失效面（都不报错）：
   ① 强度缺失被画成 0 ⇒ 「没这个量」被读成「量最小」；
   ② 边宽跨 kind 比大小 ⇒ 金额/次数/分数进了同一把尺子；
   ③ 带意图的 0 行只埋在步骤表 ⇒ 「查过了、没有」与「没查」在界面上长得一样；
   ④ 没写意图的 0 行也记负证据 ⇒ 摘要凭空多出结论。 */
assert(/strength: tuple\[str, str\] \| None = None/.test(domPackPy)
  && /EdgeKind\("calls", "通话"[\s\S]{0,220}?\("cnt", "次"\)/.test(domPackPy)
  && /def strength_of\(key: str\)/.test(vocab)
  && /"strength": _strength_dict\(ek\)/.test(vocab),
  '🔴 强度口径声明在词表（`EdgeKind.strength`）并由 `legend()` 随边下发 —— 前端⛔ 另抄一份')

assert(/def _strength_dict\(kind: str, attrs: dict\)/.test(graphPy)
  && /d\["strength"\] = strength/.test(graphPy)
  && /if isinstance\(value, bool\) or not isinstance\(value, \(int, float, Decimal\)\):\s*\n\s*return None/.test(graphPy),
  '🔴 边强度只在**声明且数值**时下发；缺值/非数值 ⇒ 不下发（⛔ 回落 0 = 画成"量最小"）')

assert(/const strengthScale = new Map\(\)/.test(egOpt)
  && /const r = strengthScale\.get\(e\.kind\)/.test(egOpt)
  && /const BASE_W = 1\.4/.test(egOpt)
  && /width: involved \? Math\.max\(2\.6, edgeWidth\(e\) \+ 1\.0\) : edgeWidth\(e\)/.test(egOpt)
  && /不同关系之间/.test(gv),
  '🔴 边宽只在**同一种关系内**缩放（`strengthScale.get(e.kind)`），无强度画基础宽；图例写清"不可跨关系比较"')

assert(/_OPTIONAL_STEP_KEYS = frozenset\(\{"intent"\}\)/.test(stepPy)
  && /intent_raw = raw\.get\("intent"\)/.test(stepPy)
  && /def _note_negative\(negatives: list\[dict\]/.test(runner)
  && /if outcome\.state == "empty":/.test(runner)
  && /"negatives": list\(negatives or \[\]\)/.test(runner)
  && /negatives=negatives or \[\]/.test(runner),
  '🔴 负证据：`intent` 可省；**带 intent 且 0 行**才记，`done.negatives` 与摘要同批下发')

assert(/class="eg-negchip"/.test(gv) && /class="eg-negbox"/.test(gv)
  && /negatives\.value = Array\.isArray\(d\.negatives\)/.test(gv)
  && /negatives: evt\.negatives \|\| \[\]/.test(chatv)
  && /class="eginl-neg"/.test(egi),
  '🔴 「已查无」要画在过程栏 / 详情 / 内嵌卡，且载荷带 `negatives`（⛔ 只躺在步骤表里）')

/* 🆕 边标签跟线：有 `labelLayout`（节点 hideOverlap 要它）时 ECharts 的 LabelManager
   会**把所有标签**收进去并设成全局坐标；节点标签每帧由宿主重算，**边标签没有
   position** ⇒ 缩放/平移时只动线不动字（实测：滚轮放大两档，线位移 100px、字 1px）。
   摘出管理器（`disableLabelLayout`）后边标签回到宿主坐标系，自己跟着线走。
   🔴 名单在 `series:beforeupdate` 才重建 ⇒ 打标当帧还没生效，必须**再渲染一帧**；
   🔴 缩放⛔ 用 `dispatchAction graphRoam`（`update:'none'`，一帧都不重画）。 */
assert(/function _unmanageEdgeLabels\(inst\)/.test(chart)
  && /t\.disableLabelLayout = true/.test(chart)
  && /if \(_unmanageEdgeLabels\(g\.inst\)\)/.test(chart)
  && /g\.inst\.setOption\(\{ series: \[\{ zoom: z \}\] \}\)/.test(chart),
  '🔴 边标签必须摘出 LabelManager（`disableLabelLayout`），打标后还要再渲染一帧，字才跟线')

assert(/inst\.setOption\(\{ series: \[\{ zoom: next \}\] \}\)/.test(chart)
  && !/dispatchAction\(\{ type: 'graphRoam'/.test(chart),
  '🔴 缩放走 `series.zoom`：`graphRoam` 是 `update:"none"`，按钮点了不重画（等于没反应）')

/* ── 🆕 E4：失败归因（五档单主因）+ 提示词灰度 ──────────────────────────────
   三个静默失效面：
   1. 成功步/0 行被归因 ⇒ 分布凭空变大；
   2. schema 降级时仍判「表/列映射错」⇒ 指向去修表名；
   3. 加了 `failure_buckets` 却没人看 ⇒ 算得对，屏幕上还是只有"失败"。 */
const ATTRIB = 'src/octoever/entity_graph/attribution.py'
const attribPy = stripPy(read(ATTRIB, REPO))
assert(/CAUSE_SCHEMA = "schema_mapping"/.test(attribPy)
  && /CAUSE_DRIFT = "drift"/.test(attribPy)
  && /CAUSE_UNKNOWN = "unknown"/.test(attribPy)
  && /if state not in _FAILED_STATES:\n\s+return "", ""/.test(attribPy)
  && /if cause == CAUSE_SCHEMA and schema_degraded:/.test(attribPy)
  && /for cause in CAUSES:/.test(attribPy),
  '🔴 归因：五档 + 成功/空结果不归因 + schema 降级落 unknown + 并列按固定顺序')

assert(/from \. import attribution/.test(runner)
  && /attribution\.summarize\(\n?\s*steps, reason=reason, message=message, schema_degraded=schema_degraded\)/.test(runner)
  && /"failure_buckets": buckets,/.test(runner)
  && /"prompt_version": version,/.test(runner)
  && /attribution\.attach\(steps, schema_degraded=schema_degraded\)/.test(runner),
  '🔴 `done` 要带 `failure_buckets` / `prompt_version` / 逐步 `cause`（⛔ 只在内部算不报）')

assert(/PROMPT_VERSION = "v1"/.test(promptPy)
  && /_BUILDERS = \{"v1": _system_prompt_v1\}/.test(promptPy)
  && /return v if v in _BUILDERS else PROMPT_VERSION/.test(promptPy)
  && /def _system_prompt_v1\(/.test(promptPy)
  && /version=ctx\.prompt_version/.test(runner)
  && /def prompt_version\(\) -> str:/.test(sessionPy)
  && /prompt_version=session\.prompt_version\(\)/.test(routePy)
  && /prompt_version=eg_session\.prompt_version\(\)/.test(toolsPy)
  && /entity_graph_prompt_version: str = "v1"/.test(configPy)
  && (registryPy.match(/"entity_graph_prompt_version"/g) || []).length >= 3,
  '🔴 提示词灰度：v1 逐字节不动 + 未知版本回落 v1 + 每次请求读配置（配置/生效/回报同一个数）')

assert(/class="eg-cause"/.test(gv)
  && /const CAUSE_LABEL = \{/.test(gv)
  && /cause: s\.cause \|\| row\.cause \|\| ''/.test(gv)
  && /\.eg-cause\{/.test(css)
  && /\.eg-row\.st-failed \.eg-cause\{/.test(css),
  '🔴 失败归因要画在步骤行（行上徽标 + 详情文案 + 深色可辨的两档配色）')

/* ── 🆕 E5：节点标签（逐节点判定，四档静默失效面）────────────────────────────
   1. 规则 SQL 自己拼 IN 列表（跳过闸门）⇒ 绕过只读 / 列权限 / RLS / 成本闸；
   2. 「闸门拒了」被当成「0 命中」⇒ 把「没判」读成「干净」；
   3. 大图节点超分批上限被静默截断 ⇒ 后半截永远不带标签；
   4. 后端算了 `done.labels`，界面没接 ⇒ 屏幕上只有点，不知道哪个点被标了。 */
const LABELS = 'src/octoever/entity_graph/labels.py'
const FINANCE = 'src/octoever/entity_graph/finance_pack.py'
const labelsPy = stripPy(read(LABELS, REPO))
const financePy = stripPy(read(FINANCE, REPO))
const CLUSTER = 'src/octoever/entity_graph/cluster.py'
const clusterPy = stripPy(read(CLUSTER, REPO))
// 🆕 E7：实体归一（候选引擎）—— 缺省「两侧都为空也算相等」会让全库同姓氏的人并成一堆。
const RESOLVE = 'src/octoever/entity_graph/resolve.py'
const resolvePy = stripPy(read(RESOLVE, REPO))
assert(/def evaluate\(rules: tuple\[LabelRule, \.\.\.\], nodes: list\[dict\], \*/.test(labelsPy)
  && /from \.gates import run_step/.test(labelsPy)
  && /row\.get\("metric_value"\)/.test(labelsPy)
  && /value < float\(rule\.threshold\)/.test(labelsPy)
  && /MAX_CHUNKS/.test(labelsPy)
  && /只判了前/.test(labelsPy)
  && /def not_evaluated\(reason: str\) -> dict:/.test(labelsPy),
  '🔴 标签判定：走 `gates.run_step` 那套闸（⛔ 自己 execute）+ 阈值 `>=` + 超分批如实上报 + 「未判」单独一档')

assert(/label_rules: tuple\[Any, \.\.\.\] = \(\)/.test(domPackPy)
  && /key="high_freq_call"/.test(domPackPy)
  && /key="big_inflow"/.test(domPackPy)
  && /key="night_active"/.test(domPackPy)
  && /key="fund_aggregation"/.test(domPackPy)
  && /threshold=300000/.test(domPackPy)
  && /entity_graph_labels: bool = True/.test(configPy)
  && /def labels_enabled\(\) -> bool:/.test(sessionPy)
  && /ctx\.label_rules = tuple\(getattr\(pack, "label_rules", \(\)\) or \(\)\)/.test(sessionPy)
  && /labels_mod\.evaluate/.test(runner)
  && /"labels": label_block,/.test(runner)
  && /node\["labels"\] = keys/.test(runner)
  && (registryPy.match(/"entity_graph_labels"/g) || []).length >= 3,
  '🔴 出厂四规则挂在领域包上 + 开关（缺键=开）+ 规则按**本次生效的包**填 + `done.labels` 与节点 `labels` 同批下发')

/* 🆕 E5b：金融口径。三条静默面：① 阈值照抄公安（两库量级差一个量级 ⇒ 全中或全不中）；
   ② 夜间表达式写死 `transfer_time`（金融表里没这列 ⇒ 每次被闸门拒、标签恒不亮）；
   ③ 金融包一条规则都没有（图例只显示「本领域包没有标签规则」，像是功能坏了）。 */
assert(/key="big_transfer"/.test(financePy)
  && /key="night_heavy"/.test(financePy)
  && /key="fund_aggregation"/.test(financePy)
  && /key="high_freq_out"/.test(financePy)
  && /threshold=500000/.test(financePy)
  && /threshold=20,/.test(financePy)
  && /threshold=16,/.test(financePy)
  && /threshold=30,/.test(financePy)
  && /time_col="txn_at"/.test(financePy)
  && financePy.includes('{nodes}'),
  '🔴 金融口径四规则：阈值按本库基线（⛔ 抄公安 30 万/50 次/3 个）+ 夜间按 `txn_at` 渲染 + 走同一套 {nodes} 模板')

/* 🆕 E6：串并案（跨案共享实体）。三个静默面：
   ① 行为边（`transfers` / `calls`）混进身份关系 ⇒ 资金链把全图连成一个巨组，"
      人人都是同伙"且没有任何报错；
   ② 同案共享被当成串并案（1 起案件不是"串"）；
   ③ 后端算了 `done.clusters`，界面/调用方拿不到 ⇒ 功能等于不存在。 */
const attachBlock = (clusterPy.match(/ATTACH_KINDS = frozenset\(\{[\s\S]*?\}\)/) || [''])[0]
assert(attachBlock.length > 0
  && !/transfers|calls|pays/.test(attachBlock)
  && /len\(cases\) >= 2/.test(clusterPy)
  && /cluster_mod\.find\(graph\)/.test(runner)
  && /"clusters": cluster_out,/.test(runner),
  '🔴 串并案：只走身份边（⛔ transfers/calls 不进连通性）+ 跨 ≥2 起案件才算 + `done.clusters` 下发')

/* 🆕 E6b：串并案要**画出来**。后端算了不显示 = 功能等于不存在；三个静默面：
   ① 组只在 `done` 里、界面没接 ⇒ 图上毫无变化且不报错；
   ② 勾了组不聚焦（全亮）⇒ 用户以为「我的组没生效」；
   ③ 超出上限的组被静默吞掉 ⇒ 用户以为「全库只有这么几组」。 */
assert(/clusters = \[\], activeCluster = ''/.test(egOpt)
  && /const clusterDim = clusterFocus && !\(activeIds && activeIds\.has\(n\.id\)\)/.test(egOpt)
  && /clusterColor\(cIdx\)/.test(egOpt)
  && /_clusters: groups/.test(egOpt)
  && /clusters: clusters\.value, activeCluster: activeCluster\.value/.test(gv)
  && /clusters\.value = Array\.isArray\(cl\.clusters\)/.test(gv)
  && /clustersTruncated\.value = Number\(cl\.truncated\) \|\| 0/.test(gv)
  && /@click="toggleCluster\(c\.id\)"/.test(gv)
  && /\.eg-cl-pick\.on\{/.test(css),
  '🔴 串并案要画出来：组色描边 + 图例聚焦（变暗不删点）+ 截断如实计数')

assert(/labelHits = \{\}, activeLabels = \[\]/.test(egOpt)
  && /const labelDim = labelFocus\.size > 0/.test(egOpt)
  && /_labels: mine/.test(egOpt)
  && /\{lg\|/.test(egOpt)
  && /labelHits: labelHits\.value, activeLabels: activeLabels\.value/.test(gv)
  && /lb\.evaluated !== false/.test(gv)
  && /本次未判标签/.test(gv)
  && /labelsNote\.value = labelsEvaluated\.value \? ''/.test(gv)
  && /class="[^"]*eg-lg-pick/.test(gv)
  && /\.eg-lg-pick\.on\{/.test(css)
  && /\.eg-lg-count\{/.test(css),
  '🔴 标签要画出来：节点徽标（值/阈值/口径在悬浮）+ 图例可勾选聚焦（变暗不删点）+ **未判≠0 命中**')

/* 🆕 E7：实体归一（人工确认/驳回/撤消）。这一屏的失败几乎全是**静默**的：
   ① 候选 id 不由服务端重算 ⇒ 伪造一个 id 就能把任意节点对写进留痕表；
   ② 空值当"相等" ⇒ 全库没证件号的人都是同一个人，界面只说"疑似"；
   ③ `evaluated=false` 被并成"0 个候选" ⇒ 屏幕上写「没有可疑的同一人」，而它根本没跑；
   ④ 后端算了 `done.merges`、界面没接 / 接了但点「确认」不落库（点完像没事发生）；
   ⑤ 候选被当成合并 ⇒ 图上的点、边、计数都变了，而人工判断本该只是留痕。 */
assert(/from \.gates import run_step/.test(resolvePy)
  && /def evaluate\(rules: tuple\[MergeRule, \.\.\.\], sources: tuple\[MergeSource, \.\.\.\],/.test(resolvePy)
  && /return bool\(va\) and bool\(vb\) and va == vb/.test(resolvePy)
  && /return "conflict" if id_card_conflict\(row_a, row_b\) else "match"/.test(resolvePy)
  && /def candidate_id\(node_ids: list\[str\], rule_key: str\) -> str:/.test(resolvePy)
  && /"evaluated": False/.test(resolvePy)
  && /if resolve\.candidate_id\(pair, rule\) != candidate_id:/.test(routePy)
  && /resolve_mod\.evaluate/.test(runner)
  && /"merges": merges or resolve_mod\.not_evaluated/.test(runner),
  '🔴 实体归一要能确认：候选全走 `gates.run_step`（⛔ 自己 execute）+ 空值⛔ 算相等 + 证件号冲突否决 + `candidate_id` 服务端重算（伪造 400）+ 未判≠0 候选')
assert(/clusters = \[\], activeCluster = '', merges = \[\], activeMerge = ''/.test(egOpt)
  && /const mergeDim = mergeFocus && !\(activeMergeIds && activeMergeIds\.has\(n\.id\)\)/.test(egOpt)
  && /borderType: mine_m\.length \? 'dashed' : 'solid'/.test(egOpt)
  && /_merges: mine_m/.test(egOpt)
  && /merges: mergeCandidates\.value, activeMerge: activeMerge\.value/.test(gv)
  && /mergeEvaluated\.value = mg\.evaluated !== false/.test(gv)
  && /mergeTruncated\.value = Number\(mg\.truncated\) \|\| 0/.test(gv)
  && /本次未判实体归一/.test(gv)
  && /@click="toggleMerge\(m\.id\)"/.test(gv)
  && /<div class="eg-mg-acts" @click\.stop>/.test(gv)
  && /fetch\('\/api\/v1\/entity-graph\/merges'/.test(gv)
  && /\.eg-mg-row\.on\{/.test(css)
  && /\.eg-mg-btn\.ok:hover:not\(:disabled\)\{/.test(css),
  '🔴 实体归一要画出来：面板（确认/驳回/撤消）+ 图上虚线描边只高亮不改图 + 截断如实计数 + 三态（未判≠0 候选）')

/* 🆕 E8：运行台账（统计 + 步骤摘要）。这一屏的静默面：
   ① 台账写进结果图 / 行样本 ⇒ 变成第二份结果库，还带着业务数据（没人知道它在泄）；
   ② SQL 原文开关失效 ⇒ 台账受众比请求方广，表名与常量默认就该看不见；
   ③ 写台账不在唯一漏斗（`iter_events`）⇒ agent 那条路的运行永远不进台账；
   ④ 保留期清理不按租户 ⇒ 甲空间写一条，顺手删了乙空间的历史；
   ⑤ 前端把 `enabled=false` 渲染成「还没有运行记录」⇒ 平台把它关了却像没人用过。 */
assert(/def summarize_done\(done: dict, \*, keep_sql: bool = False\) -> dict:/.test(runsPy)
  && /if keep_sql:/.test(runsPy)
  && /"steps_summary": json\.dumps/.test(runsPy)
  && !/"rows":/.test(runsPy)
  && /EntityGraphRun\.tenant_id == tenant_id/.test(runsPy)
  && /EntityGraphRun\.created_at < cutoff/.test(runsPy)
  && /if event\.get\("event"\) == "done":/.test(sessionPy)
  && /await asyncio\.to_thread\(_record_run, ctx, pack/.test(sessionPy)
  && /"enabled": bool\(getattr\(settings, "entity_graph_runs_enabled"/.test(routePy),
  '🔴 运行台账要能落库：只存统计+步骤摘要（⛔ 行样本）+ SQL 默认不落 + 唯一漏斗 `iter_events` + 按租户清理/读取')
assert(/const runsOpen = ref\(false\)/.test(gv)
  && /fetch\('\/api\/v1\/entity-graph\/runs\?limit=50'/.test(gv)
  && /runsEnabled\.value = j\.enabled !== false/.test(gv)
  && /运行台账已关闭（平台配置）/.test(gv)
  && /r\.steps_used \}\} 步/.test(gv)
  && /@click="openRun = openRun === r\.id \? '' : r\.id"/.test(gv)
  && /<div v-if="openRun === r\.id" class="eg-run-detail" @click\.stop>/.test(gv)
  && /if \(runsOpen\.value\) loadRuns\(\)/.test(gv)
  && /\.eg-run-row\.open\{/.test(css)
  && /\.eg-run-state\.bad\{/.test(css)
  && /\.eg-runs-btn\.on\{/.test(css),
  '🔴 运行台账要画出来：入口在顶栏、三态（关了≠没跑过）、步骤摘要可展开、卡底与行底可辨')

/* 🆕 研判产品壳 · 三条缝（第一步：总览 + 独立前缀）。守的静默面：
   ① 新端点塞回 `routes_agent.py` ⇒ 将来单卖时从 1900 行循环旁一条条摘端点；
   ② 闸门换了 / 忘了挂 ⇒ 关掉 agent 后总览还能读（或直接 500）；
   ③ 台账 `pack_id` 读成 `pack.id`（DomainPack 只有 `pack_id`）⇒ 这一列永远空串；
   ④ 前端新屏越界 import 对话屏 ⇒ 拆 SPA 时变成拆意大利面；
   ⑤ `enabled=false` 画成「还没有运行记录」/ 未知耗时画成 0 ⇒ 读起来正好相反。 */
const invImports = (invViewRaw.match(/^import .+$/gm) || [])
const invImportsOk = invImports.length > 0 && invImports.every(l =>
  /from '(vue|\.\.\/\.\.\/stores\/app\.js|\.\.\/\.\.\/components\/icons\.js|\.\.\/\.\.\/lib\/[^']+)'$/.test(l))
assert(/APIRouter\(prefix="\/investigation"/.test(invRoutePy)
  && /Depends\(require_module\("agent"\)\)/.test(invRoutePy)
  && /"\/api\/v1\/investigation"/.test(costStorePy)
  && /getattr\(pack, "pack_id", ""\)/.test(invRoutePy)
  && /getattr\(pack, "pack_id", ""\)/.test(sessionPy)
  && /if \(r\.get\("primary_cause"\) or ""\)/.test(invRoutePy)
  && /"avg_elapsed_ms": \(round\(sum\(elapsed\) \/ len\(elapsed\)\) if elapsed else None\)/.test(invRoutePy),
  '🔴 研判总览后端缝：独立前缀 + agent 闸门 + 领域包读 `pack_id` + 失败只认 `primary_cause`')
assert(/defineAsyncComponent\(\(\) => import\('\.\/views\/investigation\/OverviewView\.vue'\)\)/.test(appSrc)
  && /key: 'investigation'/.test(tabsBody)
  && /<InvestigationOverview v-if="app\.activeTab === 'investigation'" \/>/.test(appSrc)
  && /app\.api\('\/api\/v1\/investigation\/overview\?limit=50'\)/.test(invView)
  && invImportsOk
  && /运行台账已关闭/.test(invView)
  && /还没有运行记录/.test(invView)
  && /avg_elapsed_ms == null/.test(invView)
  && /app\.activeTab = 'graph'/.test(invView)
  && /key: 'graph'/.test(tabsBody)
  && /\.inv-tile\{/.test(css)
  && /\.inv-state\.bad\{/.test(css),
  '🔴 研判总览要能画出来：独立目录 + 不越界 import + 三态 + 卡底与行底可辨')
// 🔴 串并案（批 1）的四条静默失效面：
//    ① tab 键拼错 ⇒ 点了没反应；② 转待核用 POST 而不是 DELETE ⇒ 永远删不掉；
//    ③ 「没跑过」与「跑过但没簇」合并成一个空态 ⇒ 把"没查"说成"没有"；
//    ④ 处置记录读失败画成「待确认」 ⇒ 未知说成未判。
assert(/defineAsyncComponent\(\(\) => import\('\.\/views\/investigation\/ClustersView\.vue'\)\)/.test(appSrc)
  && /key: 'clusters'/.test(tabsBody)
  && /<InvestigationClusters v-if="app\.activeTab === 'clusters'" \/>/.test(appSrc)
  && /app\.graphClusters/.test(clView)
  && /\/api\/v1\/investigation\/clusters\/decisions\?cluster_ids=/.test(clView)
  && /method: 'POST'/.test(clView)
  && /clusters\/decisions\/' \+ encodeURIComponent\(c\.id\)/.test(clView)
  && /method: 'DELETE'/.test(clView)
  && /还没有可看的簇/.test(clView)
  && /这次没有跨案共享的实体组/.test(clView)
  && /decOk\.value = false/.test(clView)
  && /\.cv-card\{/.test(css)
  && /\.cv-state\.s-confirmed\{/.test(css),
  '🔴 串并案要能处置：只读本会话的簇 + 决策落库 + 没跑过/没簇两种空态 + 处置读失败≠待确认')
// 🔴 驾驶舱（批 2）的静默失效面：
//    ① 未计时行（elapsed_ms=0）混进分位 ⇒ p50 被 0 拉低（未知当 0）；
//    ② `primary_cause=""` 混进归因 ⇒ 每个成功 run 都被算成「归不了因」；
//    ③ 端点丢 `get_tenant` ⇒ 读全平台台账，把别人的失败率画成自己的；
//    ④ 覆盖写不截断 ⇒ 只统计了前 5000 行却说是全窗口。
const aggBody = (invRoutePy.split('def _cockpit(')[1] || '').split('def cockpit(')[0]
const cockpitBody = (invRoutePy.split('def cockpit(')[1] || '').split('\n@router')[0]
const ckImports = (ckViewRaw.match(/^import .+$/gm) || [])
const ckImportsOk = ckImports.length > 0 && ckImports.every(l =>
  /from '(vue|\.\.\/\.\.\/stores\/app\.js|\.\.\/\.\.\/components\/icons\.js)'$/.test(l))
assert(/@router\.get\("\/cockpit", dependencies=_GATE\)/.test(invRoutePy)
  && /tenant_id = get_tenant\(request\)/.test(cockpitBody)
  && /rows_since\(tenant_id, since, limit=5000\)/.test(cockpitBody)
  && /"truncated": bool\(page\["truncated"\]\)/.test(cockpitBody)
  && /if int\(r\.get\("elapsed_ms"\) or 0\) > 0\]/.test(aggBody)
  && /failed = \[r for r in rows if \(r\.get\("primary_cause"\) or ""\)\]/.test(aggBody)
  && /"by_run": dict\(by_run\)/.test(aggBody)
  && /"by_step": dict\(by_step\)/.test(aggBody)
  && /"p50_elapsed_ms": _pct\(elapsed, 0\.5\)/.test(aggBody)
  && /"pack_version": str\(pack_version or ""\)\[:32\]/.test(runsPy)
  && /"pack_version": row\.pack_version or ""/.test(runsPy)
  && /pack_version=str\(getattr\(pack, "version", ""\) or ""\)/.test(sessionPy)
  && /pack_version: Mapped\[str\] = mapped_column\(String\(32\)/.test(utilPy)
  && /def ensure_entity_graph_run_pack_version_column/.test(utilPy)
  && /ensure_entity_graph_run_pack_version_column/.test(basePy),
  '🔴 驾驶舱要能算对：分位剔 0 + 空主因不进归因 + 只读本空间 + 截断如实 + 版本落库')
assert(/defineAsyncComponent\(\(\) => import\('\.\/views\/investigation\/CockpitView\.vue'\)\)/.test(appSrc)
  && /key: 'cockpit'/.test(tabsBody)
  && /<InvestigationCockpit v-if="app\.activeTab === 'cockpit'" \/>/.test(appSrc)
  && /app\.api\('\/api\/v1\/investigation\/cockpit\?days=' \+ days\.value\)/.test(ckView)
  && ckImportsOk
  && /v-else-if="sample === 0"/.test(ckView)
  && /这个窗口内没有运行记录/.test(ckView)
  && /读取失败：/.test(ckView)
  && /没有可归因的失败/.test(ckView)
  && /fmtMs\(data\.value\?\.summary\?\.p50_elapsed_ms\)/.test(ckView)
  && /未计时的老行不进样本/.test(ckView)
  && /\.ck-tile\{/.test(css)
  && /\.ck-col-fail\{/.test(css)
  && /\.ck-cause-fill\{/.test(css),
  '🔴 驾驶舱要能画出来：独立目录 + 不越界 import + 空窗口不画 0 砖 + 失败不清屏 + 柱/条可辨')
// 🔴 资金链（批 3）的静默失效面：
//    ① 缺金额的边当 0 元求和 ⇒ 总额凭空变小、过账账户凭空出现；
//    ② 「没有资金边」与「有边但没金额」合并成一个空态 ⇒ 把「不知道」说成「没有」；
//    ③ 换一次运行不清空旧边 ⇒ 上一轮的资金链画在新问题上（看着完全正常）。
const finImports = (finViewRaw.match(/^import .+$/gm) || [])
const finImportsOk = finImports.length > 0 && finImports.every(l =>
  /from '(vue|\.\.\/\.\.\/stores\/app\.js|\.\.\/\.\.\/components\/icons\.js)'$/.test(l))
assert(/const graphEdges = ref\(\[\]\)/.test(storeJs)
  && /graphNodesById, graphEdges, graphRunInfo/.test(storeJs)
  && /app\.graphEdges = \(graph\.value\.edges \|\| \[\]\)\.slice\(\)/.test(gv)
  && /app\.graphEdges = \[\]/.test(gv)
  && /const FLOW_KINDS = new Set\(\['transfers', 'pays', 'refund'\]\)/.test(finView)
  && /if \(!st \|\| st\.unit !== UNIT\) return null/.test(finView)
  && /return Number\.isFinite\(n\) \? n : null/.test(finView)
  && /a\.in > 0 && a\.out > 0/.test(finView)
  && /if \(i\.e\.source === o\.e\.target\) continue/.test(finView),
  '🔴 资金链要能算对：只认三类资金边 + 缺金额不补 0 + 过账须双向 + 回环不算链 + 重跑清旧边')
assert(/defineAsyncComponent\(\(\) => import\('\.\/views\/investigation\/FinanceView\.vue'\)\)/.test(appSrc)
  && /key: 'finance'/.test(tabsBody)
  && /<InvestigationFinance v-if="app\.activeTab === 'finance'" \/>/.test(appSrc)
  && finImportsOk
  && /还没有可看的资金关系/.test(finView)
  && /这次没有资金类关系/.test(finView)
  && /没有带金额/.test(finView)
  && /v-else-if="!flowEdges\.length"/.test(finView)
  && /v-else-if="!moneyEdges\.length"/.test(finView)
  && /Math\.min\(i\.amt, o\.amt\)/.test(finView)
  && /\.fin-tile\{/.test(css)
  && /\.fin-pass-net\.is-out\{/.test(css),
  '🔴 资金链要能画出来：独立目录 + 不越界 import + 三种空态分开 + 过账净额两档可辨')
// 🔴 A8 交互（2026-11-22）的两处静默失效面：
//    ① 「从节点继续」自己顺手开跑 ⇒ 点一下图就花一次模型调用（用户没点「开始研判」）；
//    ② 路径按**方向**搜 ⇒ A→B 的边上反着找判成"不连通"，而界面只说"没有路径"。
const continueBody = (gv.split('function continueFromNode(')[1] || '').split('const pathResult = computed')[0]
assert(/const focusNode = ref\(null\)/.test(gv)
  && /if \(!n\.id \|\| !n\.type\)/.test(continueBody)
  && /const prefix = n\.type \+ ':'/.test(continueBody)
  && /n\.id\.startsWith\(prefix\) \? n\.id\.slice\(prefix\.length\) : n\.id/.test(continueBody)
  && /seeds\.value = \[\{ type: n\.type, id: rawId \|\| n\.id \}\]/.test(continueBody)
  && /focusNode\.value = null/.test(continueBody)
  && !/[^a-zA-Z_$]run\s*\(/.test(continueBody)
  && /const isNode = data\.id != null && data\.source === undefined/.test(gv)
  && /_type: n\.type/.test(read('src/lib/entity-graph-option.js'))
  && /@click="continueFromNode"/.test(gv)
  && /只预填，⛔ 不自动开跑/.test(gv),
  '🔴 从节点继续只预填，⛔ 点一下图就花一次模型调用')
assert(/const pathMode = ref\(false\)/.test(gv)
  && /const pathPicks = ref\(\[\]\)/.test(gv)
  && /adj\.get\(e\.target\)\.push\(\{ to: e\.source, e \}\)/.test(gv)
  && /const prev = new Map\(\[\[a, null\]\]\)/.test(gv)
  && /这两个点在当前结果图里不连通 —— ⛔ 不代表数据库里没有路径/.test(gv)
  && /graphHighlightIds\(graphEl\.value, r\.nodes\)/.test(gv)
  && /graphClearFind, graphHighlightIds, graphPng/.test(gv)
  && /export function graphHighlightIds/.test(chartJs)
  && /focusNode\.value = null\n  pathPicks\.value = \[\]\n  lastResultId = 0/.test(gv)
  && /class="eg-tools"[\s\S]{0,1200}?togglePathMode/.test(gv)
  && !/class="eg-pickbar"[\s\S]{0,400}?togglePathMode/.test(gv)
  && /\.eg-pickbar\{/.test(css)
  && /\.eg-pathnote\{/.test(css),
  '🔴 当前图内路径：只在本图、无向、找不到≠数据库没有；入口在右上操作条（⛔ 藏在选点浮条里）')
// 🔴 A2 时间维度（2026-11-22）的三个静默失效面（都**不报错**）：
//    ① 没有时间的关系被当成「窗外」⇒ 未知说成没有；
//    ② 窗外的边/点被删 ⇒ 消失的东西没有解释；跨窗被当窗外 ⇒ 把可能有关的掐掉；
//    ③ 换一次运行不清旧窗口 ⇒ 新图被上一轮的窗口静默变暗。
const optJs = read('src/lib/entity-graph-option.js')
assert(/export function graphTimeBounds/.test(optJs)
  && /export function edgeTimeSpan/.test(optJs)
  && /const outsideTime = !!\(win && sp && \(sp\.end < win\.lo \|\| sp\.start > win\.hi\)\)/.test(optJs)
  && /if \(!sp\) \{ timeStats\.untimed\+\+; continue \}/.test(optJs)
  && /opacity: \(dim \|\| outsideTime\) \? 0\.08/.test(optJs)
  && /spans\.every\(sp => sp\.end < win\.lo \|\| sp\.start > win\.hi\)/.test(optJs)
  && /else if \(sp\.start >= win\.lo && sp\.end <= win\.hi\) timeStats\.inside\+\+/.test(optJs),
  '🔴 时间窗外只变暗⛔删点；无时间的边永不变暗（未知≠没有）；跨窗不算窗外')
assert(/graphTimeBounds, isSeedNode/.test(gv)
  && /timeBounds = computed\(\(\) => graphTimeBounds\(graph\.value\)\)/.test(gv)
  && /只是区间重叠，不代表窗口内确有事件/.test(gv)
  && /:min="timeMin"/.test(gv)
  // 🔴 必须锚在 `run()` 的清空块里：`clearTime()` 里也有同一串赋值，
  //    只匹配那四行 ⇒ 变异「run 不清窗口」照绿（本仓踩过的假绿）。
  && /pathPicks\.value = \[\]\n  lastResultId = 0\n\n  timeMode\.value = false\n  timeLo\.value = ''\n  timeHi\.value = ''\n  timeStats\.value = null/.test(gv)
  && /watch\(\[timeMode, timeLo, timeHi\]/.test(gv)
  && /\.eg-timebar\{/.test(css)
  && /\.eg-timenote\{/.test(css),
  '🔴 时间窗要接上：换图必清旧窗、界面写明「只是区间重叠」')

// 🔴 A9 自动研判（2026-11-22）的三个静默失效面：
//    ① 试跑**同步等**跑完（≤180s）⇒ 反代超时后用户再点一次 = 同一条计划花两次模型钱；
//    ② 保存失败顺手收起面板 ⇒ 用户填了半天的 cron / 种子全丢，界面只说一句红字；
//    ③ 每日上限按 tick 数而不是台账数 ⇒ 计划在同一天无限触发（每次都真花钱）。
const planImports = (planViewRaw.match(/^import .+$/gm) || [])
const planImportsOk = planImports.length > 0 && planImports.every(l =>
  /from '(vue|\.\.\/\.\.\/stores\/app\.js|\.\.\/\.\.\/components\/icons\.js)'$/.test(l))
assert(/defineAsyncComponent\(\(\) => import\('\.\/views\/investigation\/PlansView\.vue'\)\)/.test(appSrc)
  && /key: 'plans'/.test(tabsBody)
  && /<InvestigationPlans v-if="app\.activeTab === 'plans'" \/>/.test(appSrc)
  && planImportsOk
  && /app\.api\('\/api\/v1\/investigation\/plans'\)/.test(planView)
  && /app\.api\('\/api\/v1\/investigation\/plans', \{/.test(planView)
  && /plans\/\$\{p\.id\}\/run/.test(planView)
  && /plans\/\$\{p\.id\}`, \{ method: 'DELETE' \}\)/.test(planView),
  '🔴 自动研判屏要接得上：独立目录 + 不越界 import + 独立前缀四个端点')
assert(/if \(armedId\.value !== p\.id\) \{\n    armedId\.value = p\.id\n    return\n  \}/.test(planView)
  && /planPayload\(p, \{ enabled: !p\.enabled \}\)/.test(planView)
  && /j\.started/.test(planView)
  && /这条计划上一次还在跑/.test(planView)
  && /formErr\.value = '保存失败：'/.test(planView)
  && !/formOpen/.test((planView.split("formErr.value = '保存失败：'")[1] || '').split('} finally')[0])
  && /err\.value = '读取计划失败：'/.test(planView)
  && !/plans\.value = \[\]/.test((planView.split("err.value = '读取计划失败：'")[1] || '').split('}')[0])
  && !/JSON\.stringify/.test(planView),
  '🔴 计划屏的失败面：删除两次点击 · 试跑看 started 而不是等跑完 · 保存失败不收面板 · 读取失败不清屏')
// 🔴 试跑端点在**服务端**必须是 async 且只 `create_task` —— 前端说「已开始」而服务端在同步等，
//    两边不一致时用户看不到任何报错，只会觉得"点了没反应又点了一次"。
const planRunRoute = (stripPy(read(INVROUTE, REPO)).split('def run_plan_now(')[1] || '').split('@router.')[0]
assert(/async def run_plan_now\(/.test(stripPy(read(INVROUTE, REPO)))
  && /await get_investigation_scheduler\(tenant_id\)\.run_now\(plan\)/.test(planRunRoute)
  && /if \(!p\.enabled\) return '已暂停'/.test(planView)
  && /if \(p\.last_status === 'failed'\) return '上次失败'/.test(planView)
  && /'30 7 \* \* \*'/.test(planView)
  && /function cronText\(cron\)/.test(planView)
  && /\.pl-card\{/.test(css)
  && /\.pl-state\.ok\{/.test(css)
  && /\.pl-state\.bad\{/.test(css)
  && /\.pl-form\{/.test(css)
  && /\.pl-preset\.on\{/.test(css),
  '🔴 计划屏的四档状态与默认时刻：已暂停/等待/成功/失败文字可辨 + 默认每天 07:30 + 试跑端点异步')

console.log('研判图谱 P0-4 结构检查')
// 🔴 行首必须是**两个空格**再上标记：`run_all.js::ASSERT_LINE` 按这个形状数断言，
// 少一个空格它数到 0（实测 0 条 ⇒ 与 EXPECTED 对不上 ⇒ 聚合器红）。
for (const m of ok) console.log('  ✅ ' + m)
for (const m of fail) console.log('  🔴 ' + m)
console.log(`\n${ok.length + fail.length} 条断言：${ok.length} 绿 / ${fail.length} 红`)
if (fail.length) process.exit(1)
module.exports = { MUTATIONS }
