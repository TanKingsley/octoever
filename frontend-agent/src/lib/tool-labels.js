/* 工具名 → 人话。后端 `ToolSpec.name` 是给模型看的标识符，不该直接摆给用户。
 *
 * 🔴 这张表是**纯装饰**（缺键 `labelOf` 回落成裸名，不会坏），所以平台加工具时漏补这里
 * **没有红灯**，也不会有人因此少用工具 —— 只是步骤条上多一个英文标识符。
 * 「工具清单本身」在超管门户那边走的是 `GET /api/v1/admin/mcp-ext` 的 `builtin_tools`
 * （数据驱动，见 `agent/tools.py::builtin_tool_catalog`）：那个地方漏了会**让人无从停用**，
 * 所以不能手写。两处的性质不同，别抄错。
 *
 * ⚠️ **全仓只有这一份**：对话屏（`ChatView.vue` 的步骤条 / 过程卡、TracePanel 的调用行）
 * 与工作台左栏「内部能力包」都要它。2026-09-24 从 `ChatView.vue` 抽出来，理由是本仓的既有教训 ——
 * 「同一个形状两处维护，第二次改必然漏一处」（`App.vue` 装配栏那段注释引的就是这条）。
 * 加工具时**只改这里**。
 */
export const TOOL_LABELS = {
  sql_query: '查询业务库',
  kb_search: '知识库检索',
  kb_list:  '知识库列表',
  // 🆕 P0 目录扩容（`docs/archive/agent-tools-design.md`）
  schema_describe:      '看表与字段',
  schema_preview:       '看样例数据',
  describe_capabilities: '看已开通能力',
  // 🆕 P0 回环档（`agent/tools.py` 里走 `fetch_json` 打自己 REST 的那三个）。
  // 名字与 `builtin_tool_catalog` 的**键**同源；那边是数据驱动的停用面，这里只是显示。
  sources_list:            '采集源列表',
  crawl_quota:             '今日采集额度',
  extraction_configs_list: '提取模板列表',
  // 🆕 写工具批：**第一个写工具**。⚠️ 标签要让人一眼看出"它会改东西"，
  // 别写成「Schema 索引」那种中性词 —— 步骤条上那一刻用户正在看的是
  // 「要不要批准」，而这一步的真实动作是**重建索引**（可感知但幂等）。
  // 🔴 真正的写操作警告**不靠这个标签**：那是 TaskCard 批准条的「不可撤销」tooltip。
  schema_reindex:          '重建表索引',
  // 🆕 P2：**第一个非幂等**的内置工具（`docs/archive/agent-crawl-run-tool-design.md`）。
  // ⚠️ 标签刻意用**动词短语 + 「一轮」**（不是「采集」这个名词）：步骤条上这一刻
  // 用户看的是「要不要批准一次会真的打第三方站点的动作」，名词会读成"采集功能"。
  // 🔴 与上一条同理：真正的警告**不靠这个标签**，它在 `TaskCard` 的批准条上，
  // 而且那一处**分两档**（幂等说"可重放"、非幂等才说"不可撤销"）。
  crawl_run:               '跑一轮采集',
  // 🆕 快照读面：只读、可翻页地读**某一轮采集抓到的明细**。
  // ⚠️ 与 `crawl_run`（『跑一轮采集』）**一字之差就会读混**，所以刻意写成
  // 「读…明细」：一个是**发起**、一个是**看结果**，方向相反。
  crawl_run_snapshot:      '读采集明细',
  // 🆕 P0b：**第三个写工具**，动作是"**建**一个提取任务并启动它"。
  // ⚠️ 与 `extraction_configs_list`（『提取模板列表』）**只差一个词**，必须在标签上
  // 就分开：前者是看一眼，后者会真的建任务、真的逐条调用模型（条目数倍的 token）。
  // 名词化的「提取」会读成"提取功能"，那是这条工具**唯一**不能传达的意思。
  // 🔴 同上：真正的警告不靠这个标签，在 `TaskCard` 批准条（那一处分两档文案）。
  extraction_run:          '建一个提取任务',
  // 🆕 附件批：导出工具（`docs/archive/agent-attachment-design.md` §9）—— 模型把这一轮的
  // 结果写成一份 docx/xlsx/pdf/pptx/csv/md 落到**这次对话**的附件里。
  // ⚠️ 「导出」在本仓已是**采集源导出**的意思（`mcp-ext-server-export-import`、
  // 技能包导出），但那些都在**别的屏**（外部工具 / 技能管理），步骤条上不会同屏出现
  // ⇒ 这里用它是对的；写成「生成文档」反而丢了"它会把文件留下来"这层意思。
  // 🔴 真正的警告不靠这个标签：它是 `write_op="create"` + `replayable=False`
  // ⇒ 批准条上说的是「不可撤销」那一档（同 `crawl_run` / `extraction_run`）。
  file_export:             '导出文件',
  // 🆕 2026-11-08：补齐剩下八条。此前缺键 ⇒ `labelOf` 回落成裸名，而左栏那一行
  // 是「中文名 + id」两个都画 ⇒ 屏幕上出现 `metrics_dictionary metrics_dictionary`
  // （用户 2026-11-08 点名的那个现象）。⛔ 别只补一半。
  metrics_dictionary:      '查指标口径',
  metric_query:            '按指标取数',
  questions_library:       '问题库',
  corpus_examples_list:    '查问答语料',
  notifications_list:      '我的通知',
  load_skill:              '展开技能正文',
  read_skill_file:         '读技能附件',
  report_generate:         '生成报告',
  // 🆕 2026-11-08 结果集运算（`docs/agent-compute-sandbox-design.md` §3）：
  // 三个都作用于**本次运行已有结果的编号**，标签要说清"在已有结果上再加工"，
  // ⛔ 别写成「查询」「统计」那种会读成"又去查了一次库"的词。
  dataset_join:            '关联两份结果',
  dataset_filter:          '筛选结果',
  dataset_aggregate:       '汇总结果',
  // 🆕 2026-11-08 代码执行（`docs/agent-compute-sandbox-design.md` §4）：它跑一段真代码，
  // 产物作为文件留在对话里。标签用动词短语，⛔ 别写成「代码沙箱」——那是**功能名**，
  // 步骤条上用户要看的是"这一步在干什么"。
  // 🔴 真正的警告不靠这个标签：它是 `write_op="create"` + `replayable=False`
  // ⇒ 批准条走「不可撤销」那一档；而且**装配还多一道空间 opt-in**（超管开、缺键=关）。
  run_python:              '执行代码',
  // 🆕 2026-11-08 子智能体（`docs/agent-compute-sandbox-design.md` §5.1）：派一个
  // 独立上下文的小助手去做一件聚焦的子任务，只把摘要带回来。
  // ⚠️ 标签要说清"**派**出去"（这是一个动作，不是"子智能体"这个名词）：步骤条上
  // 用户看到的是"这一步在干什么"。⛔ 别写成「委派任务」——那会读成"把当前任务交给它"。
  run_subagent:            '派个子智能体',
  // 🆕 批 6a：并行派发。标签必须与单发**一眼可分**（用户要知道"这一步同时开了几路"），
  // 但不要写成「批量委派」——那读起来像"把当前任务整体交出去"。
  // ⚠️ 真实并发数由平台设置决定，标签里 ⛔ 不写死数字。
  run_subagents:           '同时派多个子智能体',
  // 🆕 对话推送（`docs/agent-notify-tool-design.md`）：把一条消息真的发到人手里
  // （站内铃铛 / 邮件 / 该用户启用的企微等）。
  // ⚠️ 标签只说**动作**（「发消息给同事」），⛔ 别写成「推送」——那是个技术名词，
  // 用户看不出"会发到谁的手机/邮箱上"。发给别人时批准条会先停一下。
  send_notification:       '发消息给同事',
  // 🆕 P2-①（2026-11-15）：研判图谱 —— 从几个已知实体出发，逐步查库找出它们之间的关系，
  // 图**直接画在对话里**（不是给一个跳转链接）。
  // ⚠️ 标签只说**动作**（「查关系图谱」），⛔ 别写成「实体关系检索」——那是设计稿里的名字，
  // 用户读起来不知道自己在点什么。也不写「图谱分析」：那是名词，看不出会跑好几步查库。
  entity_graph:            '查关系图谱',
}

export function labelOf(name) { return TOOL_LABELS[name] || name }

/* 工具 → 业务分组（**只给左栏「内部能力包」用**）。
 *
 * 🔴 纯装饰，与上面 `TOOL_LABELS` 同一条纪律：缺键回落「其他」，⛔ 不丢行、⛔ 不报错。
 *    平台哪天加一个工具而这里没补 ⇒ 它落进「其他」，照样可见、照样能勾 ——
 *    只是没归到业务组里。**名单的唯一权威仍是后端 `configurable`**，这里只决定"怎么摆"。
 * ⚠️ 判据是**用户会在哪件事上找它**，不是代码模块：`metrics_dictionary` / `metric_query`
 *    归「数据查询」（用户问的是数），`schema_reindex` 归「系统」（它重建索引，不取数）。
 */
export const TOOL_GROUPS = {
  sql_query:               '数据查询',
  schema_describe:         '数据查询',
  schema_preview:          '数据查询',
  describe_capabilities:   '数据查询',
  metrics_dictionary:      '数据查询',
  metric_query:            '数据查询',
  questions_library:       '数据查询',
  corpus_examples_list:    '数据查询',
  sources_list:            '采集',
  crawl_quota:             '采集',
  crawl_run:               '采集',
  crawl_run_snapshot:      '采集',
  extraction_configs_list: '采集',
  extraction_run:          '采集',
  report_generate:         '报告',
  file_export:             '报告',
  // 🆕 结果集运算：用户找它们时想的是"把这个数再算一下" ⇒ 归「数据查询」。
  dataset_join:            '数据查询',
  dataset_filter:          '数据查询',
  dataset_aggregate:       '数据查询',
  // 🆕 代码执行与 `dataset_*` 是同一件事的两档（「在已有结果上再加工」）⇒ 归同一组。
  run_python:              '数据查询',
  kb_search:               '系统',
  kb_list:                 '系统',
  schema_reindex:          '系统',
  notifications_list:      '系统',
  load_skill:              '系统',
  read_skill_file:         '系统',
  // 🆕 子智能体归「系统」：它不取数、不出文件，用户找它时想的是"调度这件事本身"
  // （与 `notifications_list` / `load_skill` 同一类元能力）。⛔ 别归「数据查询」——
  // 那里全是"直接拿到数"的工具，而这个拿到的是**另一个智能体的话**。
  run_subagent:            '系统',
  // 🆕 批 6a：与单发同组（用户找它时想的都是"调度这件事本身"）。
  run_subagents:           '系统',
  // 🆕 对话推送：与 `notifications_list` 一样是**把人/消息接通**的元能力，
  // 不取数、不出文件 ⇒ 归「系统」。⛔ 别归「数据查询」（那组全是直接拿到数的）。
  send_notification:       '系统',
  // 🆕 P2-①：它是**真的去查库**的（逐步写 SQL），与 `sql_query` 同一组。
  entity_graph:            '数据查询',
}

/** 展示顺序。⚠️ 不在表里的组名由调用方追加到末尾（⛔ 不能让那几条整组消失）。 */
export const TOOL_GROUP_ORDER = ['数据查询', '采集', '报告', '系统']
export const TOOL_GROUP_OTHER = '其他'

export function groupOf(name) { return TOOL_GROUPS[name] || TOOL_GROUP_OTHER }

/* 🔴 这里**曾经**有一个 `isBuiltinTool(t) = !name.startsWith('mcp__')`（按名字前缀判内置）。
   步 2 之后它**已删除**，因为它成了一个**陷阱**：按前缀判只是一条启发式，而
   `GET /agent/tools` 的 `configurable` 是服务端从 `TOOL_REGISTRY` 投影出来的
   **权威口径**（还带 `readonly`，并按 `space_toggleable` 筛过）。
   留着两条口径，下一个人问"哪些是内置工具"会得到**两个不同的答案**。
   ⇒ 要这类信息就去读那个字段（`stores/app.js::builtinCatalog`），⛔ 别再按名字猜。
   ⚠️ 顺带记着一条仍成立的教训：`tools` 那四个字段**判不出内置/外部** ——
   内置工具没有 `side_effect`（回落空串），那是"对方没表态"，不是"它是内置的"。 */
