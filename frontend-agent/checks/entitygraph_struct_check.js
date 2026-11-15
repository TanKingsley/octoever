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
const RUNNER = 'src/octoever/entity_graph/runner.py'
const GATES = 'src/octoever/entity_graph/gates.py'
const GRAPH = 'src/octoever/entity_graph/graph.py'
const STEP = 'src/octoever/entity_graph/step.py'
const ROUTE = 'src/octoever/api/routes_entity_graph.py'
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
const chart = stripJs(read(CHART))
const css = stripCss(read(CSS, REPO))
const vocab = stripPy(read(VOCAB, REPO))
const runner = stripPy(read(RUNNER, REPO))
const gates = stripPy(read(GATES, REPO))
const graphPy = stripPy(read(GRAPH, REPO))
const stepPy = stripPy(read(STEP, REPO))
const routePy = stripPy(read(ROUTE, REPO))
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

/* ── 案件类型是独立节点（2026-11-15：实测被画成「类型—受害人」两两连线）────
   🔴 类型名被写进 `case` ⇒ 多起案件合并成一个假案件，图看着正常、语义全错。
   类型是案件的属性：`case_of_type` ⛔ 不消耗跳数。 */
assert(/NodeType\("case_type", "案件类型", "indigo", "case_type:"/.test(vocab)
  && /EdgeKind\("case_of_type", "案件类型", frozenset\(\{"case"\}\),\s*\n?\s*frozenset\(\{"case_type"\}\), True, \{\}, False, "indigo"\)/.test(vocab),
  '🔴 类型是独立节点 `case_type`；案件→类型用 `case_of_type` 且不消耗跳数')
assert(/## 类型 \/ 案件 \/ 枢纽/.test(promptPy)
  && /类型名只能写进 `case_type` 节点，⛔ 塞进 `case`/.test(promptPy)
  && /程序\*\*不会\*\*替你补中间的案件节点/.test(promptPy)
  && /case_of_type/.test(promptPy),
  '🔴 提示词钉住：类型⛔ 冒充案件；案件是枢纽；程序⛔ 自动补中间节点')
assert(/indigo: '#6366f1'/.test(gv) && /indigo: '#a5b4fc'/.test(gv),
  '🔴 新 token `indigo` 在深浅两套里都有（少一个 ⇒ 类型节点静默回落中性灰）')
for (const kind of ['holds_phone', 'involved_case', 'shares_account']) {
  assert(!gv.includes(kind),
    `🔴 \`GraphView\` 里⛔ 出现词表 kind \`${kind}\`（出现就是抄了一份清单，后端加 kind 时图例会静默少一行）`)
}

/* ── 互不相连 ⇒ 一个共同起点（2026-11-15 用户实测后要求）────────────────
   🔴 根是**画出来的脚手架**，不是实体、不是证据。用户的话：「不再出现那种分散的
   节点，能不能有共同的一个节点，都是基于这个节点展开的」。四条一起才成立：
   只在多组时补 · 每组只挂一根 · ⛔ 计入计数 · 点它⛔ 当真（没有来源行）。 */
assert(/function graphComponents\(/.test(gv)
  && /const comps = graphComponents\(nodes, edges\)/.test(gv)
  && /const virtualRoot = comps\.length > 1/.test(gv),
  '🔴 只有**多于一组**互不相连时才补根（有天然中心还补 ⇒ 多一层假结构）')
assert(/const rootTargets = virtualRoot/.test(gv)
  && /comps\.map\(comp => \[\.\.\.comp\]\.sort\(/.test(gv)
  && /\[0\]\)\.filter\(Boolean\)/.test(gv),
  '🔴 每组只挂**一根**虚线（代表 = 该组关系数最多的点）；⛔ 每个点都连根')
assert(/if \(data\._virtual\) return/.test(gv)
  && /id: ROOT_ID,[\s\S]{0,200}?_virtual: true,/.test(gv)
  && /不是实体/.test(gv),
  '🔴 根是脚手架：点它⛔ 展开/清空选择，悬浮提示写明「不是实体」')
assert(/drawnCount\.value = nodes\.length\r?\n/.test(gv)
  && gv.indexOf('drawnCount.value = nodes.length') < gv.indexOf('id: ROOT_ID,'),
  '🔴 根⛔ 计入节点数（先计数再补根；否则「先画 N / 共 M」多一个、「画出全部」后还对不上）')
assert(/v-if="hasRoot" class="eg-lg-group eg-rootnote"/.test(gv)
  && /eg-rootnote\{/.test(css)
  && /hasRoot\.value = false/.test(gv),
  '🔴 图例里有一条根说明（不解释 ⇒ 用户会把虚线当查出来的关系），且重新查询要复位')

assert(/source: e\.source,/.test(gv) && /target: e\.target,/.test(gv),
  '🔴 图的 `links.source/target` 用**节点 id**（按名字连边会被 ECharts 静默丢弃）')

assert(/_steps: stepsOf/.test(gv) && /hitSteps\.value = Array\.from\(new Set\(steps\)\)/.test(gv)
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

assert(/type: e\.kind === 'custom' \? 'dashed' : 'solid'/.test(gv),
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
  && /allNodes\.filter\(n => Number\(n\.degree\) > 0 \|\| isSeedNode\(n\)\)/.test(gv)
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

assert(/def _limits\(\)/.test(routePy) && /entity_graph_top_k/.test(routePy)
  && /entity_graph_max_custom_edges/.test(routePy)
  && /ResultGraph\(max_custom=ctx\.max_custom_edges\)/.test(runner),
  '🔴 custom 边上限从 `Settings` → `RunnerContext` → `ResultGraph(max_custom=…)` 一路接线')

assert(/extra_token = vocab\.set_extra\(custom_vocab\.load_edges\(\)\)/.test(routePy)
  && /vocab\.reset_extra\(extra_token\)/.test(routePy),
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

assert(/def relations_block\(schema: Any, relations/.test(promptPy)
  && /relations=ctx\.relations/.test(runner)
  && /def _relations\(tenant_id: str\)/.test(routePy)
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
  && /max_parallel = min\(PARALLEL_HARD_CAP, max\(/.test(routePy)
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

assert(/def _json_default/.test(routePy)
  && /json\.dumps\(event, ensure_ascii=False, default=_json_default\)/.test(routePy)
  && /yield _sse_frame\(event\)/.test(routePy) && /yield _sse_frame\(payload\)/.test(routePy),
  '🔴 每条 SSE 帧都过 `_sse_frame`（`default=_json_default` 兜 `Decimal/DATE/TIME`）'
  + ' —— 裸 `json.dumps` 会在有数据的那一步断流，前端只看到 `model_error`')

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
assert(/const seedIds = nodes\.filter\(isSeedNode\)\.map\(n => n\.id\)/.test(gv)
  && /const layerOf = new Map\(\)/.test(gv)
  && /layerOf\.set\(nb, d \+ 1\)/.test(gv)
  && /const SIZE_BY_LAYER = \[36, 28, 22, 17\]/.test(gv)
  && /symbolSize: size,/.test(gv)
  && /_depth: layer,/.test(gv)
  && /层级：起点（种子）/.test(gv),
  '🔴 圆大小按**距种子的跳数**递减（种子最大），层级走 BFS；悬浮要能读到层级')

/* 🔴 `labelLayout.hideOverlap` 会**连边标签一起藏**（实测 3 点 2 边只画出 1 个关系名、
   9 条边也只画出 1 个）。边标签本来就按边数 / 选中步 / custom 限了量；再叠一层
   ⇒ 关系名静默消失，用户以为"拖一下字就没了/不动了"。所以只给节点标签。 */
assert(/labelLayout: p => \(p\.dataType === 'edge' \? null : \{ hideOverlap: true \}\)/.test(gv),
  '🔴 `hideOverlap` 只作用于节点标签：作用到边标签会**静默藏掉关系名**')

/* ── 深色 ECharts 配色：`dark` 主题只管字/轴，**不管 series 颜色** ──────────
   🔴 只切 `echarts.init(el,'dark')` 不够：九种令牌仍是浅色 hex，压在 `#132238`
   上 blue 3.0 / slate 3.4 / violet 3.7 / teal 4.3 ⇒ 节点、图例、边标签都糊。
   这里直接量对比度，⛔ 别靠"看着是亮色"过。 */
const paletteOf = name => {
  const block = (gv.match(new RegExp(`const ${name} = \\{([\\s\\S]*?)\\}`)) || [])[1] || ''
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
assert(/tokenColor\s*=\s*t\s*=>\s*\(isDarkTheme\(\)\s*\?\s*TOKEN_COLOR_DARK\s*:\s*TOKEN_COLOR\)/.test(gv)
  && /isDarkTheme\s*=\s*\(\)\s*=>\s*document\.documentElement\.getAttribute\('data-theme'\)\s*===\s*'dark'/.test(gv),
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
assert((gv.match(/_prov: prov\.map\(p => \(\{ step_id: p\.step_id, row_ref: p\.row_ref \}\)\)/g) || []).length >= 2,
  '🔴 节点/边都必须把 `row_ref` 带进图数据（`_prov`）—— ⛔ 只带 step_id，点开只能看到「来源#3」')
assert(/function provText\(prov\)/.test(gv) && /'（行 ' \+ shown/.test(gv)
  && /来源：' \+ esc\(notes\)/.test(gv),
  '🔴 悬浮提示的「来源」必须写出具体行（`#3（行 13600010001）`），⛔ 只报步号')
assert(/pickedRefs\.value = prov\.map\(x => \(\{ step_id: Number\(x\.step_id\) \|\| 0, row_ref: x\.row_ref \}\)\)/.test(gv)
  && /onGraphPick[\s\S]{0,900}?drawer\.value = first/.test(gv),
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
assert(/const MAX_DRAWN = 120/.test(gv)
  && /const nodes = renderAll\.value \? ordered : ordered\.slice\(0, MAX_DRAWN\)/.test(gv),
  '🔴 大图渐进：一次最多画 120 个节点 —— ⛔ 静默画满整张图（力导向在 200 点上会卡）')
assert(/const rank = n =>/.test(gv)
  && /\(rank\(b\) - rank\(a\)\) \|\| \(\(Number\(b\.degree\) \|\| 0\) - \(Number\(a\.degree\) \|\| 0\)\)/.test(gv),
  '🔴 渐进画的前 120 个要按「选中的步/种子优先 → 关系数降序」，⛔ 随机切前 120')
assert(/v-if="hiddenCount > 0 \|\| renderAll"/.test(gv) && /还有 \{\{ hiddenCount \}\} 个未画/.test(gv)
  && /@click="renderAll = true"/.test(gv),
  '🔴 没画完要如实写「还有 N 个未画」并给「画出全部」，⛔ 静默少画一块')
assert(/watch\(\[showIsolated, renderAll\]/.test(gv) && /renderAll\.value = false/.test(gv)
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
    [['json.dumps(event, ensure_ascii=False, default=_json_default)',
      'json.dumps(event, ensure_ascii=False)']],
    'SSE 帧都过'],
  ['M11 孤立点全部照画', 'src/views/GraphView.vue',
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
  ['M15 请求结束不复位追加词表', '../src/octoever/api/routes_entity_graph.py',
    [['            await agen.aclose()\n            vocab.reset_extra(extra_token)',
      '            await agen.aclose()']],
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
  ['M30 图数据不再带 row_ref', 'src/views/GraphView.vue',
    [['      // 🔴 带上 `row_ref`：点开节点要能看到**具体是哪一行**，⛔ 只报 step 号。\n'
      + '      _prov: prov.map(p => ({ step_id: p.step_id, row_ref: p.row_ref })),',
      '      // 🔴 带上 `row_ref`：点开节点要能看到**具体是哪一行**，⛔ 只报 step 号。\n'
      + '      _prov: prov.map(p => ({ step_id: p.step_id })),']],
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
  ['M36 大图不再限先画 120', 'src/views/GraphView.vue',
    [['const nodes = renderAll.value ? ordered : ordered.slice(0, MAX_DRAWN)',
      'const nodes = renderAll.value ? ordered : ordered.slice(0)']],
    '大图渐进'],
  ['M37 前 N 个随机切', 'src/views/GraphView.vue',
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
  ['M45 深色不回落到亮档（仍用浅色 hex）', 'src/views/GraphView.vue',
    [["const tokenColor = t => (isDarkTheme() ? TOKEN_COLOR_DARK : TOKEN_COLOR)[t] || '#94a3b8'",
      "const tokenColor = t => TOKEN_COLOR[t] || '#94a3b8'"]],
    '按 `data-theme` 选深色一组'],
  ['M46 深色蓝令牌仍是浅色值', 'src/views/GraphView.vue',
    [["blue: '#60a5fa'", "blue: '#4560dd'"]],
    '深色令牌在'],
  ['M47 深色令牌组少一个键', 'src/views/GraphView.vue',
    [["slate: '#94a3b8', teal: '#2dd4bf',", "teal: '#2dd4bf',"]],
    '深色令牌组键集合'],
  ['M48 案件类型边的终点又写回案件', '../src/octoever/entity_graph/vocab.py',
    [['             frozenset({"case_type"}), True, {}, False, "indigo"),',
      '             frozenset({"case"}), True, {}, False, "indigo"),']],
    '类型是独立节点'],
  ['M49 提示词丢掉类型/枢纽段', '../src/octoever/entity_graph/prompt.py',
    [['        ("""## 类型 / 案件 / 枢纽', '        ("""## 类型']],
    '提示词钉住'],
  ['M50 indigo 浅色调成不可辨的深色', 'src/views/GraphView.vue',
    [["  indigo: '#6366f1',", "  indigo: '#000000',"]],
    '新 token `indigo`'],
  ['M51 只有一组也补根', 'src/views/GraphView.vue',
    [['  const virtualRoot = comps.length > 1', '  const virtualRoot = comps.length > 0']],
    '只有**多于一组**'],
  ['M52 根被当成实体（点它会清空选择）', 'src/views/GraphView.vue',
    [["      _virtual: true,\n      _steps: [],\n      _prov: [],\n      _type: '研判入口（非实体）',",
      "      _virtual: false,\n      _steps: [],\n      _prov: [],\n      _type: '研判入口（非实体）',"]],
    '根是脚手架'],
  ['M53 每个点都连到根', 'src/views/GraphView.vue',
    [['    ? comps.map(comp => [...comp].sort((a, b) =>', '    ? nodes.map(comp => [comp].sort((a, b) =>']],
    '每组只挂'],
  ['M54 根被算进节点数', 'src/views/GraphView.vue',
    [['  drawnCount.value = nodes.length\n', '  drawnCount.value = nodes.length + 1\n']],
    '根⛔ 计入节点数'],
  ['M55 重新查询不复位根', 'src/views/GraphView.vue',
    [['  hasRoot.value = false\n', '\n']],
    '重新查询要复位'],
  ['M56 高亮只关详情不复位', 'src/views/GraphView.vue',
    [['@click="clearFocus"', '@click="drawer = 0"']],
    '显示全部'],
  ['M57 层级不推进（所有点同层）', 'src/views/GraphView.vue',
    [['if (!layerOf.has(nb)) { layerOf.set(nb, d + 1); queue.push(nb) }',
      'if (!layerOf.has(nb)) { layerOf.set(nb, d); queue.push(nb) }']],
    '距种子的跳数'],
  ['M58 hideOverlap 又管到边标签', 'src/views/GraphView.vue',
    [["      labelLayout: p => (p.dataType === 'edge' ? null : { hideOverlap: true }),",
      "      labelLayout: { hideOverlap: true },"]],
    '静默藏掉关系名'],
]

console.log('研判图谱 P0-4 结构检查')
// 🔴 行首必须是**两个空格**再上标记：`run_all.js::ASSERT_LINE` 按这个形状数断言，
// 少一个空格它数到 0（实测 0 条 ⇒ 与 EXPECTED 对不上 ⇒ 聚合器红）。
for (const m of ok) console.log('  ✅ ' + m)
for (const m of fail) console.log('  🔴 ' + m)
console.log(`\n${ok.length + fail.length} 条断言：${ok.length} 绿 / ${fail.length} 红`)
if (fail.length) process.exit(1)
module.exports = { MUTATIONS }
