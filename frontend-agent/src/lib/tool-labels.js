/* 工具名 → 人话。后端 `ToolSpec.name` 是给模型看的标识符，不该直接摆给用户。
 *
 * 🔴 这张表是**纯装饰**（缺键 `labelOf` 回落成裸名，不会坏），所以平台加工具时漏补这里
 * **没有红灯**，也不会有人因此少用工具 —— 只是步骤条上多一个英文标识符。
 * 「工具清单本身」在超管门户那边走的是 `GET /api/v1/admin/mcp-ext` 的 `builtin_tools`
 * （数据驱动，见 `agent/tools.py::builtin_tool_catalog`）：那个地方漏了会**让人无从停用**，
 * 所以不能手写。两处的性质不同，别抄错。
 *
 * ⚠️ **全仓只有这一份**：对话屏（`ChatView.vue` 的步骤条 / 过程卡、TracePanel 的调用行）
 * 与工作台左栏「技能」都要它。2026-09-24 从 `ChatView.vue` 抽出来，理由是本仓的既有教训 ——
 * 「同一个形状两处维护，第二次改必然漏一处」（`App.vue` 装配栏那段注释引的就是这条）。
 * 加工具时**只改这里**。
 */
export const TOOL_LABELS = {
  sql_query: '查询业务库',
  kb_search: '知识库检索',
  kb_list:  '知识库列表',
  // 🆕 P0 目录扩容（`docs/agent-tools-design.md`）
  schema_describe:      '看表与字段',
  schema_preview:       '看样例数据',
  describe_capabilities: '看已开通能力',
  // 🆕 P0 回环档（`agent/tools.py` 里走 `fetch_json` 打自己 REST 的那三个）。
  // 名字与 `builtin_tool_catalog` 的**键**同源；那边是数据驱动的停用面，这里只是显示。
  sources_list:            '采集源列表',
  crawl_quota:             '今日采集额度',
  extraction_configs_list: '提取模板列表',
}

export function labelOf(name) { return TOOL_LABELS[name] || name }

/* 🔴 这里**曾经**有一个 `isBuiltinTool(t) = !name.startsWith('mcp__')`（按名字前缀判内置）。
   步 2 之后它**已删除**，因为它成了一个**陷阱**：按前缀判只是一条启发式，而
   `GET /agent/tools` 的 `configurable` 是服务端从 `TOOL_REGISTRY` 投影出来的
   **权威口径**（还带 `readonly`，并按 `space_toggleable` 筛过）。
   留着两条口径，下一个人问"哪些是内置工具"会得到**两个不同的答案**。
   ⇒ 要这类信息就去读那个字段（`stores/app.js::builtinCatalog`），⛔ 别再按名字猜。
   ⚠️ 顺带记着一条仍成立的教训：`tools` 那四个字段**判不出内置/外部** ——
   内置工具没有 `side_effect`（回落空串），那是"对方没表态"，不是"它是内置的"。 */
