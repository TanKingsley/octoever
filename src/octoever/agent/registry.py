"""智能调度（agent）的工具注册表。

🔴 **这个 `ToolSpec` 就是「外部接入」的唯一接缝。** 外部 MCP server 的工具只需
适配成同一个 `ToolSpec`，循环 / 三层超时 / 输出截断 / 成本记账 / 不可信块包装
全部复用，`loop.py` **一行都不用改**。✅ 这个契约已兑现 —— 外部工具的实现见
`octoever/mcp_ext/`（`loader.py` 造 `ToolSpec`，`guard.py` 提供 `pre_check`）。
预判的坑见 docs/archive/agent-design.md §八，最终的形状见 docs/archive/mcp-client-design.md §4.6。

🔴 **注册表是白名单，且不动态注册。** 模型只能调这里**已在列表里**的工具；
`build_tools` 是唯一的装配入口，模型给不出一个"凭名字要一个工具"的路径。
⚠️ **外部工具不进 `TOOL_REGISTRY`** —— 它是"随配置变化"的集合，只从
`build_tools` 的返回值合并（`tests/test_agent_tools.py` 断言该表恒等于
`MODULE_BUILTINS` 展平后的那份清单，**不是**写死的几个名字）。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ToolCtx:
    """工具运行的服务端上下文（**不是**模型能碰的东西）。

    🔴 **授权类字段一律不进 `input_schema`**：`tenant_id` / `username` / `role` /
    `enable_masking` / `max_rows` 只能由**外层 HTTP 请求**派生。模型的入参只暴露
    `question` / 检索关键词这类业务输入。

    ⚠️ **范围选择类不在这条红线里**（原先那句把它们和授权类并列，比代码严）：`schema_reindex`
    的 `datasource_id` / `db_name` / `db_names` 是**刻意**让模型填的（它自己的 docstring：
    「模型只有在用户**明确**提到某个数据源/某个库时才该填这三个参数」），handler 从
    `args` 读、后端再在**本空间内**解析 ⇒ 越不了权。本类字段的名单（今天只有那一个工具）
    由 `tests/test_agent_api.py::test_tools_endpoint_exposes_input_schema` 钉着 ——
    多一个工具开始收它们，那条用例会红。

    理由不是洁癖：这几个键只要模型能填，它就能自己决定**以谁的身份、在哪个空间、
    按不按脱敏、最多取多少行**去查 —— 而 agent 恰恰是提示词注入的兑现目标
    （KB 文档 analyst 就能上传，内容会进模型上下文）。同
    `mcp/client.py` 的「token 永不从工具参数取」，是同一族红线。
    """

    tenant_id: str
    username: str = ""
    role: str = "viewer"
    # 数据源范围：run_pipeline 走**关键字参数**（它不从 req 读这三个）
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None
    # 以下走 NLQueryRequest 的既有字段（run_pipeline 从 req 读它们）
    # 🔴 `kb_id` 是**联合类型**，不是笔误：`folder_id` 那条路径**今天就在往里塞列表**
    # （`tools.py::_kb_search` 的 folder 分支把文件夹下全部库展开后赋值），
    # 而工作台左栏的「多选知识库」也走同一条路。注解原先写的是 `str | None`，
    # 一直是**漏的**（类型上说不通，运行时靠 `test_retrieve` 本来就收列表而侥幸成立）
    # ⇒ 本批顺手订正，别看到它就把调用方"改回"单值。
    kb_id: str | list[str] | None = None
    folder_id: str | None = None
    enable_masking: bool = False
    max_rows: int | None = None
    as_of: str | None = None
    # 🆕 导出批（`file_export`）：**这次执行属于哪条会话线程**。
    #
    # 🔴 存在的唯一理由：导出物要落进 `data/{tenant}/agent_attach/{conv}/`
    # —— 与上传的附件**同一个桶**（`docs/archive/agent-attachment-design.md` §9：
    # 「同一个板块、同一套生命周期」），而那个目录名就是会话 id。
    # ⛔ `task_id` 顶不了它：一次 run 会写新线程（懒建）也可以续问旧线程，
    # 两者不是一对一；而附件的作用域维度是按**会话**定义的（§4 D3 三维度）。
    #
    # ⚠️ **空串是合法值**（= 没有会话上下文）：`GET /agent/tools` 的装配 ctx 与
    # 评测回放那条路都不带会话 ⇒ 导出工具在这两条路上会如实回一句"存不进去"，
    # ⛔ 不是抛异常（工具永不抛那条约定的形状）。
    # ⚠️ 它**不在** `input_schema` 里（本类头部的红线对新增字段一样有效：
    # 模型若能自己填会话 id，它就能把文件写到**别人的**会话目录下）。
    # ✅ 恢复路径不用改：快照落的是 `asdict(ctx)`（`loop.py:2659`），
    # 还原时按 `fields(ToolCtx)` 过滤（`ctx_from_snapshot`）⇒ 本字段自动往返。
    conversation_id: str = ""

    # 🆕 数据图表（`file_export` 的 ```chart 围栏）：**同一次 run 里最近一次 `sql_query`
    # 的结构化结果**。键：`columns` / `rows` / `question` / `sql` / `row_count`。
    #
    # 🔴🔴 **模型看不见这里。** 它拿到的仍是 `_format_query_result()` 拼的文本，
    # 这里只留给导出侧画图 —— 所以 token 一分不涨，而图里的每个点都能追溯到真实行
    # （这才是「模型只给映射」那条契约的兑现方式，见 `utils/chart_spec.py`）。
    #
    # ⚠️ **本类 `frozen=True` ⇒ 不能 `ctx.last_query = {...}`**（会抛 FrozenInstanceError）。
    # 写入方是 `tools.py::_sql_query`，做法是 `ctx.last_query.clear()/update()` ——
    # frozen 只挡**重绑定**，不挡改 dict 内容。⛔ 别为了让赋值能跑就把 frozen 去掉：
    # 那层保护挡的是工具改 `tenant_id` / `enable_masking` 这类授权字段。
    #
    # 🔴🔴 **必须进恢复快照**（`loop.py::_snapshot_payload` 保留本键）：`file_export`
    # 要审批 ⇒ 每次导出都先暂停再恢复，ctx 由快照重建。剔掉它 = 导出侧永远拿到空 dict
    # = 图表永远画不出来（2026-11-05 用户实测）。写入侧已按 200 行截过，体积可控。
    last_query: dict = field(default_factory=dict)

    # 🆕 报告 B1b：**本次 run 的结果登记簿**（最多 10 条 × 200 行）。
    #
    # 每条形如 `{qid, source, question, metric, columns, rows, sql, row_count,
    # rls_applied, masked_columns}`；`qid` 形如 `q1`/`q2`，按登记顺序递增。
    # `report_generate` 的 `sources` 参数就是「槽位 label → qid」的映射。
    #
    # 🔴🔴 **模型看不见行数据**（不进工具结果文本），只看得到模型那句「结果编号 q1」。
    # 与 `last_query` 同一个理由：几百行进上下文既没用又贵，而报告里的每个数都能
    # 由 `qid` 回指到 `sql`。
    #
    # ⚠️ `ToolCtx` 是 `frozen=True` ⇒ 只 `append()`，⛔ 别重绑定（同 `last_query`）。
    # 🔴 **进恢复快照**（设计稿 R1 方案 A，2026-11-08 落地）：`loop.py` 存的是整份
    # `asdict(ctx)` ⇒ 「暂停那一刻的数据」能在恢复后继续被 `run_python` / 报告槽位用。
    # ⛔ 别照着旧注释以为它被剔掉：剔掉的表现是沙箱收到空数据也"成功"，
    # 而那**没有任何红灯**。
    query_results: list = field(default_factory=list)

    # 🆕 子智能体（阶段 3）：**本次 run 允许装配的工具白名单**（`None` = 主智能体，不限制）。
    #
    # 🔴 它存在的唯一理由：`run_agent` 内部只会调 `build_tools(tenant_id, ctx)`，
    # 没有第二个注入点 ⇒ 子智能体要收紧工具集，只能把白名单**跟着 ctx 走**。
    # 判据在 `tools.py::build_tools` 的最后一步（⛔ 别在 handler 里"事后过滤"：
    # 那时模型已经看到过 schema，工具在它眼里存在过）。
    #
    # ⚠️ 只收**内置工具裸名**；外部工具（`mcp__*`）不在 v1 白名单里，自然被滤掉。
    # ⚠️ 用 `tuple` 而**不是** `frozenset`：`ctx` 会被 `asdict()` 进断点快照，
    # `json.dumps(frozenset)` 直接抛 ⇒ 一条只在"子智能体恰好也被快照"时才炸的雷。
    # 白名单 ≤ 十几个元素，`in tuple` 的 O(n) 无所谓。
    subagent_tools: tuple[str, ...] | None = None

    # 🆕 子智能体嵌套深度（主智能体 = 0）。**硬护栏**：≥1 时 `run_subagent` 直接拒绝。
    # 🔴 白名单里本来就不含 `run_subagent`（递归的第一道防线）；这一层是**第二道**，
    # 防的是将来有人出于好意把 `run_subagent` 加进白名单 —— 那时这里会拦住，
    # 而不是让一次提问无限自我复制。
    subagent_depth: int = 0

    # 🆕 当前任务行 id。由 `loop.run_agent` 在**入口处**用 `replace()` 填好
    # （路由层建 ctx 时任务行还不存在）⇒ 工具 handler 能读到它，子智能体的
    # 成本归属才能落在**父任务**的 label 上（设计稿 §5.1「计入父任务」）。
    #
    # ⚠️ 空串是合法值（降级路径没有任务行）⇒ 成本标签回落 `"agent"`（既有兜底）。
    # ⛔ 它**不是授权字段**：模型碰不到 ctx，也不进任何工具 schema。
    task_id: str = ""


@dataclass(frozen=True)
class ToolSpec:
    """一个可被模型调用的工具。

    Attributes:
        name: 内置工具用裸名。🔴 **外部工具必须带命名空间前缀**
            （如 `mcp__<server>__<tool>`）—— 否则与内置撞名时白名单会失效。
        description: **发现面** —— 模型完全据此决定用不用、用哪个。要写清
            "什么时候该用我"，不是写实现。
        input_schema: JSON Schema（只含业务入参，见 `ToolCtx` 的红线）
        readonly: **内置工具**的装配闸门（§3.4）：非只读的内置工具在有人工确认闸门
            之前一律不装配（`build_tools` 那一行就是闸门）。🔴 **外部工具不走这道闸门**
            （D24）—— 它们的准入是「逐工具勾了启用 + 表态了数据出境口径」，
            这里的值只是**如实回显**给管理面做标签用（`mcp_ext/loader.py::_side_effect_of`）。
        handler: `async (args, ctx) -> str`；返回值是**给模型看的文本**
        pre_check: 入参前置闸门，**由适配器用闭包注入**（见 `mcp_ext/guard.py`）。
            🔴 **返回文本 = 拒绝**（那段文本按正常工具结果回喂给模型），返回 `None` = 放行。
            🔴 **绝不抛** —— `_run_one_tool` 的契约是"永不抛"（`loop.py:234`），
            拒绝与工具自身报错走**同一条**回喂路径，模型据此换个做法。
        post_process: 结果后处理（清洗 / 格式统一），在**截断之前**跑。
            🟡 分工线：**工具特有的**处理放这里，**通用的**（截断 + 不可信块包装）
            留在循环层统一做，不靠每个适配器自觉。
        side_effect: 🔴 **单纯的回显字段，谁都不许读它做判断**（D24）。取值是
            `"read"` / `"write"` / `"unknown"` 三态，外加 `""` = 非外部工具（内置三工具都不填）。
            它存在的唯一理由是**能力清单要如实标注**（`GET /api/v1/agent/tools` 里那个
            只读/可写 chip）：`readonly=False` 单看一个布尔会把「对方标了可写」与
            「对方什么都没说」压成同一句话，而那两件事的管理含义正好相反
            （前者是对方逆着自己利益说的唯一一句真话，后者零信息量）。
            ⇒ 判定**只有一个实现**：`mcp_ext/loader.py::_side_effect_of`（读远端对象）
            → `_side_effect`（读适配后的 dict）。**别在这里再算一次。**
        untrusted_output: 该工具的返回值要不要由**循环层**包成不可信块。
            🔴 默认 `False`。KB 工具**自己**逐片段包 `<untrusted_document source=…>`
            （比循环层能生成的更丰富，见 `tools.py::_kb_search`）⇒ 这里留 False 才不会双重包装；
            MCP 外部工具返回值来源不可控 ⇒ 置 `True`，交给循环层统一包。
        replayable: 🆕 阶段 2 —— **被「调用中暂停」打断后，能不能再调一次**。
            🔴 **绝不能用 `side_effect` 代替它**：那个字段是「单纯的回显」，
            谁都**不许读它做判断**（D24 的成文红线），而且它的取值是远端的**自述**
            （对方标 `write` 的唯一价值就是那句真话，不等于「未标就是只读」）。
            这里要的是一个**平台侧自己拍的**、可以承担后果的判断，两者不是一回事。

            语义 = **「重调一次是无害的」**（幂等 / 只读 / 可安全重复），不是「能重试」：
            `True` ⇒ 恢复时**真的重放**这次调用；
            `False`（**默认**）⇒ **不重放**，喂一条 `tool_call_id` 对齐的 `ToolMessage`：
            「该调用在平台暂停时被中断，**结果未知**，不要假定它没有发生」。
            ⚠️ 默认 `False` 是 fail-closed 方向：**在途被取消的写操作到底有没有落到第三方，
            原则上不可知** ⇒ 默认措辞是「未知」而不是「没发生」，模型不会据此以为可以重做。

            🔴 **`True` 只对「重调一次也无副作用」的调用成立 —— 改它之前先确认那件事还成立。**
            典型陷阱：`sql_query` 的 `True` **依赖 `pipeline.py` Step 7a 永不执行 DML**；
            哪天那个跳过被去掉，这里就变成一个**静默的双写通道**（模型看到的仍是查询结果）。
            `tests/test_agent_tools.py` 钉死了内置三工具的取值。
        needs_approval: 🆕 阶段 2 —— 该工具在**发出去之前**必须停下来等人点头（HITL）。

            ## ✅ 本批已接线（此条曾是「只落旗标、循环里没人读」—— **已翻案**）

            `True` ⇒ 循环**不调它**：落一条 `agent_task_decisions` 待决行 + 把这一步
            记成 `STEP_AWAITING`（快照里带 `decision_id`），任务转 `waiting_human`。
            批准 ⇒ 执行体从断点**重放**这一次调用（与 `STEP_INTERRUPTED` 共用
            `_run_one_tool`）；拒绝 ⇒ 喂一条「被用户拒绝、别重试」的 `ToolMessage`
            让它换条路。唯一实现：`loop.py::_needs_approval` / `_stop_for_approval`
            与 `_prepare_resume` 里的 `awaiting` 分支。

            ⚠️ **它只在「有任务行」时生效**（`loop.py` 的 `controllable`——
            `task_id` 非空且 `store` 在）。唯一的例外是 `runner.start_task` 的
            **降级路径**：任务行建不出来时（缺表 / DB 抖）它按老路径跑完，
            `task_id=""` ⇒ 这条闸门**整个不生效**，标 `True` 等于没标。
            这是有意的降级（没有任务行就没有「等谁点头、决定记在哪」这件事），
            但拿它当安全边界的人必须知道有这个边界。

            🔴 **闸门的位置**（`loop.py` 的主循环）：在 K1（`raise_if_requested`）
            **之后**、调用**发出去之前** —— 已经请求暂停的任务不该再产生一条待决行，
            而这一步还没发出任何请求 ⇒ 被拦下的调用**可证明无副作用**。

            ## 🔴 但它**不是**平台的准入闸门（fail-open 是被迫的，且会一直是）

            默认 `False`，且平台侧已有的六道闸门（启用开关 / 数据出境 / `url_fields`
            白名单 / `allow_args`+`deny_args` / 熔断 / 配额）才是真正的准入。
            这道闸门是**给用户自己加的**额外一层（比如那个工具会改对方系统里的数据），
            ⇒ 它**不承担**「防止模型乱调」的职责，别把安全论证建立在它上面。
        write_op: 🆕 写工具批 —— **这个工具会做哪一类事**（`""` = 只读，或未声明）。
            取值由**我们写死在内置工具的 `ToolSpec` 上**，取值域 = `tools.py::WRITE_OPS`
            （今天只有 `"create"` / `"update"`）。

            🔴 **它是装配闸门的第二把钥匙**（`tools.py::space_toggleable`）：非只读的
            内置工具想装配，必须 `needs_approval is True` **且** `write_op in WRITE_OPS`
            —— **两条同时满足**。所以「删」（`"delete"`）是**两道都过不去**，
            而不是靠一条口头纪律；`needs_approval` 单独一把钥匙是可以被将来某个
            "我就想让它自动跑"的需求绕开的，两把一起才拦得住。

            ⛔ **外部工具不填、也不许拿 `side_effect` 顶上。** 那个字段明文
            「**谁都不许读它做判断**」（D24），因为它的取值是**远端的自述**、不可信；
            而这里的取值是**平台自己拍的**、可以承担后果。**形式像，地位相反** ——
            这就是前者能当闸门、后者不能的原因。
            （`side_effect` 那段还有一句同源的话：`replayable` 也「绝不能用
            `side_effect` 代替」。同一族红线。）

            ⚠️ **改这个字段 = 改安全边界。** 往 `WRITE_OPS` 里加一个取值，或给一个
            已装配的写工具换 `write_op`，都要重新过评审
            （`docs/archive/agent-write-tools-design.md` §8 / §12）。
        awaits_event: 🆕 挂起唤醒批 —— **调完我之后，任务要停下等一件事**。

            `""`（默认）= 不等。非空 = **事件种类名**（取值域 =
            `task_store.AWAIT_KIND_*`，今天只有 `"crawl_run"`），收敛器
            （`agent/awaiter.py`）据此决定拿什么去问它的 `probe`。

            ## 🔴 挂起点在**结果拿到之后**（K3′），不是发出之前

            直觉上「等」应该发生在调用**之前**（那是最干净的边界），但那是错的：
            这类工具（`crawl_run`）的语义是「**启动**一件后台的事并秒回一个句柄」，
            在发出前挂起 = 任务停住、而**采集压根没开始** —— 用户批准之后什么也不会发生。

            所以判据是：**一次成功的工具调用返回之后、下一轮模型调用之前**，
            若本字段非空且能从结果里取到 ref ⇒ 停。此时「那件事」已经在跑了。

            ## 🔴 与 `replayable=False` 的组合是**天然正确**的（不是巧合）

            `crawl_run` 是 `replayable=False`（重放 = 再烧一次当日配额）。挂起发生在
            **结果拿到之后** ⇒ 快照里那一步是 `done` ⇒ 恢复时按 `done` 回放**结果文本**，
            **不会二次调用端点**。⇒ 「不可重放」与「可挂起等待」在这里不冲突。
            ⚠️ 但这条组合**必须有用例钉住**（`tests/test_agent_await_event.py`）：它正是
            本批最贵的误伤面 —— 一旦挂起点被挪到 K1，重放就会真的发生。
            ⛔ **别为了「让挂起更早发生」把它挪到 K1。**

            ⚠️ **它只在「有任务行」时生效**（同 `needs_approval`）：任务行建不出来时
            走降级路径（`task_id=""`）⇒ 没有人能唤醒它 ⇒ 标了也等于没标。
        await_ref_of: 从**工具返回的文本**里取 ref 的**纯函数**（`str -> str`）。
            `crawl_run` 是 `tools.py::_crawl_run_ref`（认它自己写下的那段 `run_id=`）。

            ⚠️ **为什么读文本、不读端点返回的 JSON**：`ToolSpec.handler` 的契约是
            `async (args, ctx) -> str`，**JSON 对象根本不过这条边界**（`_crawl_run`
            在 handler 内部就把它写成了给模型看的中文）。想拿到那个 dict，要么改
            handler 契约（波及每一个内置工具 + MCP 适配器），要么在 `loopback` 里
            开一个隐式旁路（比文本耦合更坏）。⇒ **取文本**，代价是**工具必须把自己的
            ref 写成可机械认出的形状**：`crawl_run` 让生产侧与消费侧共用
            `tools.py::_AWAIT_REF_TAG` 一个常量，两处就在**同一个文件里挨着**。

            🔴 **必须是声明在注册表里的性质，⛔ 不许在循环里写
            `if spec.name == "crawl_run"`** —— 与 `replayable` / `needs_approval` /
            `write_op` 同一族：新工具套用同一套准入时，判据要能**逐条从注册表读出来**，
            而不是散在循环里的特例（`test_registry_write_tools_all_pass_the_approval_gate`
            就是按这个形状写的）。

            ⚠️ **取到空串 = 这一次不挂起**（端点没给 run_id / 这次调用失败了 ⇒ 没有可等
            的东西），而不是「挂起等一个空 id」——后者会让任务干等到 deadline 才醒。
            ⚠️ 因此**它天然对失败调用免疫**：失败文案里没有那个标记，ref 恒为空。
    """

    name: str
    description: str
    input_schema: dict
    readonly: bool
    handler: Callable[[dict, ToolCtx], Awaitable[str]]
    pre_check: Callable[[dict], str | None] | None = None
    post_process: Callable[[str], str] | None = None
    side_effect: str = ""
    untrusted_output: bool = False
    replayable: bool = False
    needs_approval: bool = False
    write_op: str = ""
    # 🆕 挂起唤醒批 —— 🔴 **新字段一律追加在最后**：`ToolSpec` 有 11 个字段，
    # 但**位置传参**并非不可能（`mcp_ext/loader.py` 也造这个对象）。插在中间会让
    # 一个位置调用方的第 N 个实参静默落到别的字段上 —— 而 `write_op` 恰好在末尾，
    # 被顶掉的表现是「那个工具突然不再是写工具、装配闸门第二把钥匙失效」，
    # 一声不响。这条纪律对新字段永远适用，不是本次的偶然。
    awaits_event: str = ""
    await_ref_of: Callable[[str], str] | None = None
    # 🆕 对话推送批 —— **按入参**决定这次要不要停下来问人。
    #
    # `None`（默认）= 沿用 `needs_approval`，行为与加这个字段之前**逐字节相同**。
    # 非 `None` = `(args, ctx) -> bool`：`needs_approval` 为真时**再**过这一道，
    # 返回 `True` 才落待决行。
    #
    # 🔴 **为什么需要它，而不是"自发时把 `needs_approval` 设成 False"**：
    # 装配是两把钥匙（`needs_approval` **且** `write_op ∈ WRITE_OPS`），
    # 把 `needs_approval` 降成 False 会让工具**整个装不上**（`space_toggleable`），
    # 而不是"自发时不问"。
    #
    # 🔴 **谓词必须纯函数、零 I/O**：它在**调用发出去之前**被判（`loop._needs_approval`），
    # 里面查库/发请求会把"要不要审批"变成一个可以失败的状态，而失败的方向不可控。
    # 猜不出来就返回 `True`（fail-closed）；`_needs_approval` 也会把谓词抛异常
    # 当作 `True` 处理。
    #
    # ⚠️ **签名带 `ctx`**（不是设计稿初稿的单参闭包）：`ToolSpec` 是模块级单例，
    # 没法把"当前是谁"闭包进去；`ctx` 是内存对象，读它不算 I/O。
    #
    # ⚠️ **回放拒绝对它免疫**：`loop._run_one_tool` 里 `deny_approval` 那一支
    # 仍然只看 `needs_approval`（一律拒绝）—— 无人值守的回放没有"批准"这条路。
    approval_if: Callable[[dict, ToolCtx], bool] | None = None

    def to_llm_tool(self) -> dict:
        """转成 LangChain `bind_tools(...)` 认的 OpenAI function 形态。

        `ChatOpenAI` / `ChatAnthropic` 都接受这种 dict；不引入 pydantic 模型，
        是为了让**外部工具**也能用同一套（它们的 schema 本来就是 JSON Schema 字符串）。
        """
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }
