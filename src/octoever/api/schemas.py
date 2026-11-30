"""
API 请求 / 响应 Pydantic 模型。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# ---- Request ----

class NLQueryRequest(BaseModel):
    question: str = Field(..., description="用户的自然语言问题", min_length=1, max_length=2000)
    dialect: str = Field(default="SQL", description="目标 SQL 方言，如 MySQL, PostgreSQL, SQLite")
    execute: bool = Field(default=False, description="是否直接执行生成的 SQL")
    include_explanation: bool = Field(default=False, description="是否返回 SQL 的解释")
    include_insight: bool = Field(default=True, description="是否生成数据洞察和推荐追问")
    top_k_schema: int = Field(default=8, ge=1, le=50, description="Schema 检索的 Top-K 表数")
    top_k_fewshot: int = Field(default=5, ge=0, le=20, description="Few-shot 检索的 Top-K 示例数")
    conversation_id: str | None = Field(default=None, description="多轮对话 ID，为空则单次查询")
    prompt_template_id: str | None = Field(default=None, description="Prompt 模板 ID，为空则使用默认模板")
    insight_template_id: str | None = Field(default=None, description="洞察模板 ID，为空则使用默认模板")
    enable_masking: bool = Field(default=False, description="是否启用数据脱敏")
    qa_mode: str = Field(default="sql", description="sql | rag：sql 走 NL2SQL 管线，rag 直接基于知识库回答")
    kb_id: str | None = Field(default=None, description="RAG 问答使用的知识库 id；为空用租户默认知识库")
    folder_id: str | None = Field(default=None, description="RAG 按文件夹检索：跨其下全部知识库召回；与 kb_id 互斥，同时传时 folder_id 优先")
    datasource_id: str | None = Field(default=None, description="数据源 id；为空使用空间默认库")
    db_name: str | None = Field(default=None, description="数据源下的库名；仅实例级数据源使用，为空使用该数据源自身库名")
    db_names: list[str] | None = Field(default=None, description="实例级 MySQL 数据源多选库名；≥2 个触发跨库模式，与 db_name 互斥")
    max_rows: int | None = Field(default=None, ge=1, le=5000, description="本次查询返回行数上限；为空使用全局 max_result_rows")
    as_of: str | None = Field(default=None, description="时间回溯：crawl 版本 id（整数串）或 ISO 时间串；命中目标表快照则按该时刻数据执行（不改现网表）")
    use_ontology: bool = Field(default=False, description="本体增强（实验）：提示词的关联列表只给本次命中的连表子图；开启后使用独立语义缓存。关闭=与原先完全一致")
    # 🔴 评测可比性用：多候选是**随机源**（0.0/0.5/0.8 三路取最优）。同一配置重跑会
    # 因为候选不同而抖几道题，这个抖动会淹没 3~5pp 的 A/B 差异。为空 = 用全局配置。
    sql_candidates: int | None = Field(default=None, ge=1, le=5,
                                       description="本次 SQL 生成候选数（评测固定为 1 用）；为空使用全局配置")


class AgentRunRequest(BaseModel):
    """智能调度的一次提问。

    🔴 **这里刻意没有 `qa_mode` / `execute` / `include_insight`**：
    选哪条路、要不要执行、要不要生成洞察，全部由**模型在循环里自己决定**
    （`agent/loop.py`）。暴露成入参就等于把「自主决策」又交回给了调用方，
    模块也就失去了存在理由。

    ⚠️ **`conversation_id` 不违反上面那条**，别照着「入参越少越好」把它删掉 ——
    两者判据不同：`qa_mode` / `execute` 决定**这次怎么跑**（那是模型的活），
    `conversation_id` 只决定**这轮接在哪段历史后面**（那是调用方的活，模型无从知晓）。
    它**不参与任何决策**，只用于取历史 + 落库。

    下面这些字段是**服务端上下文**，会原样进 `ToolCtx` 交给工具用 ——
    模型**看不到也改不了**（工具入参 schema 里没有它们，见 `agent/tools.py`）。
    """
    # 🔴 2026-10-21：**刻意不设上限**（原 `max_length=2000` 已去掉，用户拍板）。
    # 粘贴长材料、整段合同这类正常用法不该被协议层 422 挡掉。
    # 真正兜住"发太多"的是循环里的上下文预算（`agent_context_input_max`：超限只丢
    # 最老的工具结果，⛔ 不拒绝输入）与 provider 自己的窗口。
    # ⛔ 别再把 2000 加回来：它拦的是正常输入，而不是异常输入。
    question: str = Field(..., description="用户的一句话需求", min_length=1)
    # 🔴 **归属校验在服务端**（`(tenant_id, username)` 双重过滤，不符一律 404）——
    # 这个 id 从客户端来，直接拿去查库等于绕开租户隔离（见 `agent/conversation_store.py`）。
    # 传 `null` ⇒ 懒建一条新线程，`done` 事件里回吐真实 id。
    conversation_id: str | None = Field(
        default=None, description="接着哪条会话线程；为空则新建一条")
    datasource_id: str | None = Field(default=None, description="数据源 id；为空使用空间默认库")
    db_name: str | None = Field(default=None, description="数据源下的库名；仅实例级数据源使用")
    db_names: list[str] | None = Field(default=None, description="实例级 MySQL 数据源多选库名")
    kb_id: str | None = Field(default=None, description="检索使用的知识库 id；为空用租户默认库")
    folder_id: str | None = Field(default=None, description="按文件夹检索：跨其下全部知识库召回；与 kb_id 互斥，folder_id 优先")
    enable_masking: bool = Field(default=False, description="是否启用数据脱敏（工具查询继承此口径）")
    max_rows: int | None = Field(default=None, ge=1, le=5000, description="工具查询返回行数上限")
    as_of: str | None = Field(default=None, description="时间回溯：crawl 版本 id 或 ISO 时间串")


class AgentConversationRenameRequest(BaseModel):
    """`PATCH /agent/conversations/{conv_id}` —— 给一条会话线程改标题。

    ⚠️ **`min_length=1` 挡不住"全是空格"**：`"   "` 长度是 3，能过 Pydantic，
    而它 `strip()` 之后是空串 —— 那正是必须拒的形状（端点层再判一次 ⇒ **400**）。
    🔴 **理由不是洁癖**：空标题会被 `append_turn` 的
    `if not conv.title or conv.title == "新对话"` 当成"还没起过名"，
    下一轮提问直接覆盖成 `question[:40]` ⇒ 用户看到**「我改的名字自己变回去了」**。
    ⇒ `min_length=1` 与端点层的 `strip()` 判断**不是重复**，是两道不同的闸。

    ⚠️ `max_length` 取 `String(200)` 的**列宽**（`conversation_store.MAX_CONVERSATION_TITLE`），
    ⛔ **不是**自动标题那个 40 —— 自动标题只写 40 是"首句截断"的口径，
    手写的名字没有理由受同一个限制。**手抄派生值**：动列宽要回来改这里。
    """
    title: str = Field(..., min_length=1, max_length=200,
                       description="新的线程标题；trim 后不得为空")


class AgentConfigRequest(BaseModel):
    """工作台左栏的**写面**（`PUT /api/v1/agent/config`）—— 一个面板一次保存**四组**。

    🔴 **四个字段都是「只在带了才写」**（`None` = 这次不动它），不是「缺省 = 清空」。
    照 `admin/tenant_routes.py` 处理 `mcp_ext` 的既有口径：不带某个键的调用方
    （例如只想改知识库的脚本、或将来某次只提交一半的表单）**不该把另一组抹掉**。
    ⛔ 别为了"省一次分支"写成 `disabled_tools or []` —— 那是**静默清空**。

    🔴 **`kb_ids` 的 `max_length` 是权威上限之一**（另一处在
    `utils/agent_config_store.py::MAX_KB_IDS`，前端禁用计数也照它）。三处同一条口径：
    这里是**协议层**（超了 422）、store 是**落盘层**（防绕过协议层的调用方）、
    前端是**交互层**（到 5 个就点不动，别让用户填完才被拒）。
    """

    disabled_tools: list[str] | None = Field(
        default=None,
        description="内置工具的**停用表**（裸名，如 schema_preview）。列出来的算停用；"
                    "传空数组 = 全部恢复启用。⛔ 与「外部工具」的授权开关无关。")
    disabled_skills: list[str] | None = Field(
        default=None,
        # 🔴 **形状校验不在协议层做**（这里没有 pattern / 数组长度限制）：
        # 唯一判据是 `admin/tenant_routes.py::_parse_disabled_skills`（键形状、去重、排序），
        # 两个写面**共用那一份**。在这里再写一条 pattern = 第二份真值，
        # 漂移形态是"两条路的形状口径不同"（见本类上面那条同款告诫）。
        description="外部**能力包**的停用表（键形状 `<服务id>/<能力包id>`，如 legal/law_search）。"
                    "列出来的算停用；传空数组 = 全部恢复启用。"
                    "⛔ 与内置工具那张表（裸名）是**两张独立**的表，别合并、别互相覆盖。")
    kb_ids: list[str] | None = Field(
        default=None, max_length=5,
        description="本空间默认检索的知识库 id（最多 5 个）。空数组 = 走租户默认库。"
                    "每个 id 都必须属于本空间，否则整个请求 400。")
    context_turns: int | None = Field(
        default=None, ge=0, le=30,
        # 🔴 范围是**与 store 同源的第二道**（权威在
        # `utils/agent_config_store.py::MIN/MAX_CONTEXT_TURNS`，前端滑块也照它）。
        # ⛔ 别把下界写成 `ge=1`：`0` 是**合法且有意义的**取值（"这一轮不带上历史"）。
        description="回答时回灌多少轮历史（0~30）。`0` = 不带上历史；"
                    "不传 = 这次不动它（**不是**清空）。"
                    "因为 `0` 与「不传」是两件事：前者是明确要求，后者只是这次没提到它。")
    max_iters: int | None = Field(
        default=None, ge=1, le=30,
        # 🔴 范围是**与 store 同源的第二道**（权威在
        # `utils/agent_config_store.py::MIN/MAX_AGENT_ITERS`，前端滑块也照它）。
        # 🔄 上限 8 → 30（2026-10-02）：**它与 CSS 色档数不再相等**，刻意接受
        # "第 9 轮起颜色重复"（相邻两段仍必不同色，因为档数 8 ≥ 2）。
        # ⛔ 唯一还成立的耦合是「色档数 == `TracePanel.vue` 的取模数」，与这里无关。
        # ⛔ 下界不是 0：0 轮 = 一次模型调用都不发，那是"关掉这个功能"，归模块开关管。
        # ⚠️ 抬这个数要顺带复核 `MAX_TOTAL_TIMEOUT_S >= 上限 × 25`（现在 1200 ≥ 750）。
        description="一条任务最多跑多少轮（1~30）。不传 = 这次不动它（**不是**恢复默认）。")
    total_timeout_s: float | None = Field(
        default=None, ge=30.0, le=1200.0,
        # 🔴 同上：权威在 `utils/agent_config_store.py::MIN/MAX_TOTAL_TIMEOUT_S`。
        # ⚠️ 单位是**秒**（与 `GET /agent/config` 回吐的 `total_timeout_s` 同单位），
        # ⛔ 别在这里收毫秒 —— 换算错误在"跑得久"与"跑一半被切"之间看不出区别。
        # 🔴 它与 `max_iters` 是**一对**：路由层会拿**生效的那一对**过
        # `agent_config_store.budget_mismatch`，不自洽 ⇒ 400。
        description="一轮对话的服务端总预算（秒，30~1200）。不传 = 这次不动它。"
                    "必须撑得下 `max_iters` 轮（每轮最坏约 25s），否则整个请求 400。")
    context_input_max: int | None = Field(
        default=None, ge=16000, le=1000000,
        # 🔴 范围是**与 store 同源的第二道**（权威在
        # `utils/agent_config_store.py::MIN/MAX_CONTEXT_INPUT_MAX`）。
        # 🆕 批 9：**输入 token 上限** —— ⛔ 它不是"模型窗口"，有意不引入那个概念
        # （用户要理解的是"这次能发多少进去"，而"窗口减输出预留再乘系数"是三道弯的算术）。
        # 🔴 下界 16000 **不是随手取的**：闸门判的是「输入估算 + 输出预留 ≤ 上限」，
        # 预留 ≈ `1.5 × llm_max_tokens`(8192) ≈ 12288 ⇒ 下界必须 > 预留，
        # 否则这个值一配进去，**任何**输入都判超限 ⇒ 每轮都在裁剪。
        # 🔴 **`0` ⛔ 不是"关闭"**（与 `context_turns` 的 0 语义**相反**）：
        # 放开这个口子 = 每轮把几十万 token 静默发出去且没有红灯，故 `ge` 兜住了它。
        # 顺带一提：`ge=16000` 这条本身就使得 `0` 在协议层就被拒 —— 那是有意的第二道。
        description="单次任务里、一次模型调用最多发进去多少 token（16000~1000000）。"
                    "不传 = 这次不动它（**不是**关闭闸门，也**不是**恢复默认）。")
    skill_ids: list[str] | None = Field(
        default=None, max_length=9,
        # 🔄 S3′：`scenario_ids`（多选）+ `flow_id`（互斥单选）**合成一条线**。
        # 🔄 S5′b：+ `uploaded_skill_ids`（多选，**第三份配额**）。
        # 🔴 上限 9 = `MAX_SCENARIO_IDS`(3) + `MAX_STAGED`(1) + `MAX_UPLOADED_IDS`(**5**)，
        # （🔄 2026-10-05 上传那份 3→5 ⇒ 7→9。⚠️ 这个数是**派生**的，
        #  改任何一个上游常量都要回来重算 —— 它是本仓少数几处手抄的派生值之一。）
        # 权威分别在 `agent/skills/prompt.py` / `catalog.py` / `card.py`
        # （⛔ 别在这里重算，也别把它当成"总上限"—— 真正的上限是按类分判的，
        # 这个数只挡"一次提交明显过量"）。
        # ⛔ **不是**"想启用几条就几条"：真正按模式分别卡的是**路由层**
        # （`skills.catalog.validate_and_split` —— 拆分依据 `drive_mode` 与校验依据
        # 是同一个，两处各写一遍必然漂移）。协议层只挡"明显不可能"的。
        # ⚠️ 传**不在注册表里**的 id / 超过 3 条「方案」/ 超过 1 条「流程」⇒ 400，
        # 由那一个函数统一报（⛔ 别在这里复制一份判定 —— 那是第二个真值）。
        description="要启用的技能 id（「方案」最多 3 条 +「流程」最多 1 条，合计 ≤4）。"
                    "不传 = 这次不动它（**不是**清空）；传空表 = **把全部技能关掉**。"
                    "因为 `[]` 与「不传」是两件事：前者是明确要求，后者只是这次没提到它。"
                    "传平台没有的 id ⇒ 400（⛔ 不静默丢掉：写侧悄悄丢 ⇒ "
                    "「我点了保存，勾没勾上，也不报错」）。")
    mcp_ext_baseline: dict | None = Field(
        default=None,
        description="**内容 CAS**：本面板上次读到的两张停用表（照 `GET /agent/config` 的 "
                    "`disabled_tools` / `disabled_skills` 原样回传）。与库里的当前值不一致 "
                    "⇒ 409「有人在你编辑期间改过」，请回读后重试。"
                    "⛔ 不传 = 不判定（旧调用方行为逐字不变）。")


class AgentPromptRequest(BaseModel):
    """`PUT /api/v1/agent/prompt` —— 保存智能调度的**系统提示词**。

    🔴 **只接一个字段，且是整份覆盖**（不是 patch）：提示词是**一段文本**，
    "改一个字"和"重写一遍"在存储上无法区分，而且用户是按整段在编辑框里改的。
    ⛔ 别为了让"只改一处"更省事而做成 diff/patch —— 那要求服务端理解文本语义。

    ⚠️ **这个 body 里没有任何"工具清单"字段**（见 `routes_agent.py::get_agent_prompt`
    的红线）：工具清单是每轮**运行时**由 `agent/loop.py::_tool_catalog(specs)` 拼出来的，
    它随空间开关/外部能力包现算。让它可写 = 让用户把一份**会过期的清单**冻进提示词，
    表现为"我在左栏关掉了一个工具，模型却还在调它"（清单里还写着）。
    """

    system_prompt: str = Field(
        ..., min_length=1, max_length=20000,
        description="整份系统提示词。**空串会被拒（400/422）** —— 存成空会让"
                    "`get_aux_prompt` 的 `if tpl and tpl.system_prompt` 静默回落到内置种子，"
                    "表现为「我明明清空保存了，它还是老样子」。要恢复内置原文请显式保存它。")


class AgentPromptRollbackRequest(BaseModel):
    """`POST /api/v1/agent/prompt/rollback` —— 把某个**历史版本**写回当前值。

    🔴 回滚是**写操作**（`POST` 而不是 `GET`），且本身**也会先留档当前值**
    （见 `agent/prompt_history.py` 的模块 docstring）⇒ 点错了能再点回去。
    """

    version_id: str = Field(..., min_length=1, max_length=64,
                            description="`GET /agent/prompt` 返回的历史条目 id。"
                                        "不属于本空间/本模板 ⇒ 404。")


class TrainExampleRequest(BaseModel):
    question: str = Field(..., min_length=1)
    sql: str = Field(..., min_length=1)
    tag: str | None = None
    description: str = ""


class TrainBatchRequest(BaseModel):
    examples: list[TrainExampleRequest] = Field(..., min_length=1, max_length=100)
    tag: str | None = None


class ExampleUpdateRequest(BaseModel):
    """语料条目编辑（`PUT /examples/{example_id}`）。

    两个字段都可选（只改一个也行），但**至少要有一个非空** —— 都空就是无意义的请求。
    🔴 这里**不能照抄 `TrainExampleRequest` 的 `min_length=1`**：那个约束由 pydantic 抛 422，
    而本条路径要求 400（"哪个字段错了"由路由自己说人话，见 `update_example`）。
    """

    question: str | None = Field(default=None, description="新问题；不传 = 不改")
    sql: str | None = Field(default=None, description="新 SQL；不传 = 不改")


class ExecuteSQLRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=10000)
    limit: int | None = Field(default=None, ge=1, le=10000)
    board_name: str | None = Field(default=None, description="来源看板名称（看板卡片执行时传入，用于审计标注）")
    datasource_id: str | None = Field(default=None, description="数据源 id；为空使用空间默认库")
    db_name: str | None = Field(default=None, description="数据源下的库名；仅实例级数据源使用，为空使用该数据源自身库名")
    db_names: list[str] | None = Field(default=None, description="实例级 MySQL 数据源多选库名；≥2 个触发跨库模式，与 db_name 互斥")


class ExecuteCuratedRequest(BaseModel):
    """点选即查：按已发布策展来源执行 SQL（viewer 可调，不接前端任意 SQL）。

    前端只传来源 id，SQL 由服务端从「已发布问题库收藏 / 当前用户可见看板卡片」
    解析后执行——比 /execute 多一层来源校验，viewer 拿不到任意直查能力。
    """
    source_type: str = Field(..., description="favorite | card")
    favorite_id: str | None = Field(default=None, description="问题库收藏 id（source_type=favorite 必填）")
    board_id: str | None = Field(default=None, description="看板 id（source_type=card 必填）")
    card_id: str | None = Field(default=None, description="看板卡片 id（source_type=card 必填）")


class ExportRequest(BaseModel):
    columns: list[str] = Field(..., min_length=1)
    rows: list[list[Any]] = Field(default_factory=list)
    format: str = Field(default="xlsx", description="xlsx | csv")


# ---- Response ----

class SQLResult(BaseModel):
    question: str = ""
    effective_question: str = ""  # 多轮上下文改写后的自包含问题（未改写时=question）
    retrieval_query: str = ""  # 方案 b：检索用紧凑关键词（schema/doc/few-shot 用）
    sql: str
    explanation: str = ""
    executed: bool = False
    columns: list[str] = []
    rows: list[list[Any]] = []
    row_count: int = 0
    truncated: bool = False
    execution_error: str | None = None
    validation_errors: list[str] = []
    # 本体关联提醒（warn-only）：**不影响** `is_valid`；关闭本体时恒空。
    validation_warnings: list[str] = []
    # O-6：schema 内省不完整导致校验放宽时的说明 {reason, tables}；正常路径为 None
    schema_degraded: dict[str, Any] | None = None
    retry_count: int = 0
    from_cache: bool = False
    conversation_id: str | None = None
    insight: str = ""
    followup_questions: list[str] = []
    analysis_type: str = ""
    total_elapsed_ms: int = 0
    history_id: str = ""
    confidence: dict[str, Any] | None = None  # 置信度评分 {score, level, details, warnings}
    sources: list[dict[str, Any]] = Field(default_factory=list, description="RAG 引用来源卡片（doc_name/score/...）；非 RAG 为空")
    snippets: list[dict[str, Any]] = Field(default_factory=list, description="RAG 召回的文档片段（doc_name/chunk_index/text/...），前端展开折叠；非 RAG 为空")
    reliability: dict[str, Any] | None = Field(default=None, description="RAG 答案可靠性判定 {level: high|medium|low, score, reason, basis}；非 RAG 为空")
    self_check: dict[str, Any] | None = Field(default=None, description="RAG LLM 自检 {grounded, confidence, used, reason}；生成失败/未开启时为空")
    as_of_note: str = Field(default="", description="时间回溯说明：按版本快照执行时的徽章文案；未回溯为空")
    # 行级权限（RLS）：`sql` 字段给的是**注入后真正执行**的那一份；
    # 留痕（缓存/历史/语料/评估集）仍是未注入的原始 SQL，与这两个字段正交。
    rls_applied: bool = Field(default=False, description="本次执行的 SQL 是否被行级权限注入过")
    rls_rules: list[dict[str, Any]] = Field(
        default_factory=list,
        description="命中的行级权限规则 [{rule_id, table, column}]；未注入为空")


class SchemaInfo(BaseModel):
    tables: list[dict[str, Any]]
    ddl: str


class HealthResponse(BaseModel):
    status: str  # "ok" | "degraded" | "down"
    database_connected: bool
    database_dialect: str = ""
    table_count: int = 0
    engine: str = ""
    model: str = ""
    llm_configured: bool = False
    chroma_ok: bool = False
    embedding_ok: bool = False
    embedding_model: str = ""


# ---- History / Favorites ----

class HistoryEntryOut(BaseModel):
    id: str
    question: str
    sql: str
    created_at: str
    favorite: bool = False
    dialect: str = "SQL"
    row_count: int = 0
    from_cache: bool = False
    insight: str = ""
    followup_questions: list[str] = []
    analysis_type: str = ""
    rag_meta: dict = {}


class HistoryListOut(BaseModel):
    entries: list[HistoryEntryOut]
    total: int
    favorite_count: int


class HistoryStatsOut(BaseModel):
    total: int
    favorite_count: int


# ---- Annotation ----

class AnnotationCreate(BaseModel):
    question: str = Field(..., min_length=1)
    original_sql: str = Field(..., min_length=1)
    tags: list[str] = []


class AnnotationUpdate(BaseModel):
    corrected_sql: str | None = None
    rating: int = Field(default=0, ge=0, le=5)
    comment: str = ""
    reviewer: str = ""
    status: str = "pending"  # pending | approved | rejected | corrected


class AnnotationOut(BaseModel):
    id: str
    question: str
    original_sql: str
    corrected_sql: str | None = None
    rating: int = 0
    comment: str = ""
    reviewer: str = ""
    tags: list[str] = []
    status: str = "pending"
    created_at: str = ""
    reviewed_at: str | None = None


class AnnotationListOut(BaseModel):
    entries: list[AnnotationOut]
    total: int
    stats: dict[str, Any] = {}


# ---- Stats / Dashboard ----

class DashboardOut(BaseModel):
    overview: dict[str, Any]
    daily_trend: list[dict[str, Any]]
    top_tables: list[dict[str, Any]]
    dialect_distribution: list[dict[str, Any]]
    cache: dict[str, Any]
    annotations: dict[str, Any]
    # NL2SQL 质量（评估集 / 最近回放 / 趋势）。⚠️ 默认空 dict：表未建或没跑过评估时
    # 前端按「还没跑过」渲染，⛔ 别让整页因为这一块 500。
    nl2sql_eval: dict[str, Any] = {}
    # P1-4 慢查询 / 拒绝量。形状：{"execution": {...}, "cost_guard": {...}}。
    # ⚠️ 两块都是**进程内**计数（重启清零），前端必须把这句话显示出来。
    perf: dict[str, Any] = {}


# ---- Conversation ----

class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: str = ""
    updated_at: str = ""
    turn_count: int = 0


class ConversationTurnOut(BaseModel):
    id: str
    conversation_id: str
    question: str
    sql: str
    created_at: str = ""
    row_count: int = 0
    columns: list[str] = []
    columns_summary: str = ""
    executed: bool = False
    execution_error: str = ""
    key_insight: str = ""
    insight: str = ""
    followup_questions: list[str] = []
    analysis_type: str = ""
    rows: list = []
    rag_meta: dict = {}


class ConversationDetailOut(BaseModel):
    id: str
    title: str
    created_at: str = ""
    updated_at: str = ""
    turns: list[ConversationTurnOut]


# ---- Prompt Templates ----

class PromptTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    system_prompt: str = Field(..., min_length=1)
    user_prompt: str = ""
    is_default: bool = False


class PromptTemplateUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    user_prompt: str | None = None
    is_default: bool | None = None


class PromptTemplateOut(BaseModel):
    id: str
    name: str
    description: str = ""
    system_prompt: str = ""
    user_prompt: str = ""
    is_default: bool = False
    created_at: str = ""
    updated_at: str = ""
    #: 当前版本号（P1-1）。从历史表推出来（最大 version + 1，没有历史 = 1）。
    version: int = 1


class PromptTemplateUpdateOut(PromptTemplateOut):
    """PUT 的响应：模板本身 + **这次有没有把旧值留档成功**。

    🔴 留档是 fail-quiet 的（见 `prompt/history.py::record`）；如果界面不说，
    用户会以为有回滚点 —— 而那时它恰好是空的。⛔ 别给列表复用这个模型
    （列表里没有"这一次保存"这回事）。
    """
    snapshot_saved: bool = True


class PromptTemplateRollbackRequest(BaseModel):
    #: 要把哪一版写回来（`GET /prompts/{id}/history` 里的 version）。
    version: int = Field(..., ge=1)


class PromptVariablesOut(BaseModel):
    variables: dict[str, str]


# ---- Auth ----

class AuthLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=1)


class ForgotPasswordRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)


class SSOExchangeRequest(BaseModel):
    ticket: str = Field(..., min_length=1, max_length=128)


# ---- SQL ----

class FormatSQLRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=10000)


# ---- Conversation ----

class ConversationUpdateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


# ---- Insight Templates ----

class InsightTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    insight_system_prompt: str = ""
    followup_system_prompt: str = ""
    is_default: bool = False
    json_format: bool = False
    json_template: str = ""  # 自定义 JSON 卡片模板


class InsightTemplateUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    insight_system_prompt: str | None = None
    followup_system_prompt: str | None = None
    is_default: bool | None = None
    json_format: bool | None = None
    json_template: str | None = None


# ---- Semantic Layer ----

class SemanticTermCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    aliases: str = ""
    definition: str = ""
    sql_fragment: str = ""
    tags: str = ""
    category: str = ""
    # 上级术语 id（层级 ③）。空 = 顶层。🔴 必须声明，否则 Pydantic 静默丢键 ⇒ 存进去永远是顶层。
    parent_id: str = ""


class SemanticTermUpdate(BaseModel):
    name: str | None = None
    aliases: str | None = None
    definition: str | None = None
    sql_fragment: str | None = None
    tags: str | None = None
    category: str | None = None
    # `""` 是**有效值**（清空上级 = 回到顶层），所以这里**不能**用 `exclude_none` 之外的默认吞掉
    parent_id: str | None = None


class SemanticMetricCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    aliases: str = ""
    expr: str = ""
    default_table: str = ""
    default_filter: str = ""
    # 口径类型：`"table"`（缺省）= 单表 + 表达式；`"sql"` = 一整条只读 SELECT（可 JOIN）。
    # 🔴 漏声明这两个字段 ⇒ Pydantic 默认**静默忽略**未知键 ⇒ 存进去永远是表型。
    source_kind: str = "table"
    sql_text: str = ""
    time_column: str = ""  # 时间维度列：执行器 time_range 只认它（空=没声明 ⇒ 带时间的问句回落）
    group_columns: list[str] = Field(default_factory=list)  # 可分组列白名单（列名逐字）
    format: str = ""
    target: str = ""
    category: str = ""
    definition: str = ""   # 指标字典：人工可读定义
    published: bool = True  # 指标字典：发布开关（False=草稿，不进业务字典）
    owner: str = ""        # 口径治理：责任人/责任部门（⛔ 不进提示词）
    version: str = ""      # 口径治理：口径版本，如 v1.2（⛔ 不进提示词）


class SemanticMetricUpdate(BaseModel):
    name: str | None = None
    aliases: str | None = None
    expr: str | None = None
    default_table: str | None = None
    default_filter: str | None = None
    source_kind: str | None = None
    sql_text: str | None = None
    time_column: str | None = None
    group_columns: list[str] | None = None
    format: str | None = None
    target: str | None = None
    category: str | None = None
    definition: str | None = None
    published: bool | None = None
    owner: str | None = None     # 口径治理：传空串 = 清除（落库为 NULL）
    version: str | None = None


class SemanticRelationCreate(BaseModel):
    from_col: str = Field(..., min_length=1)
    to_col: str = Field(..., min_length=1)
    join_type: str = "LEFT JOIN"
    description: str = ""


class SemanticRelationUpdate(BaseModel):
    from_col: str | None = None
    to_col: str | None = None
    join_type: str | None = None
    description: str | None = None


class SemanticRevisionReview(BaseModel):
    """审核 / 回滚的请求体。驳回时 `note` **必填**（路由层转 400，业务层不 import fastapi）。"""
    note: str = ""


class SemanticReviewConfig(BaseModel):
    """审核开关。`enabled` 无默认值：⛔ 别给默认 —— 字段漏传时静默关掉审核，
    正在等审的改动会被当成「已通过」的前提全变了。缺字段就该 422。"""
    enabled: bool = Field(...)


# ---- Admin ----

class AdminMembershipIn(BaseModel):
    """用户在一个空间里的角色/部门（管理面写入口）。"""
    tenant_id: str = Field(..., min_length=1, max_length=64)
    role: str = Field("viewer", max_length=32)
    department: str = Field("", max_length=64)


class AdminCreateUserRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1)
    tenant_id: str = "default"
    tenant_ids: list[str] = Field(default_factory=lambda: ["default"])
    role: str = "viewer"
    nickname: str = ""
    email: str = ""
    # 🆕 按空间角色/部门；提供时覆盖 tenant_ids + role 的单一角色语义。
    memberships: list[AdminMembershipIn] | None = None


class AdminUpdateUserRequest(BaseModel):
    role: str | None = None
    nickname: str | None = None
    email: str | None = None
    tenant_ids: list[str] | None = None
    # 🆕 完整空间成员集合（删掉不在列表里的空间；角色/部门逐空间写）。
    memberships: list[AdminMembershipIn] | None = None


# ---- Auth / Profile ----

class ProfileUpdateRequest(BaseModel):
    nickname: str | None = None
    email: str | None = None
    avatar: str | None = None


class TOTPVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=6)


class TOTPDisableRequest(BaseModel):
    password: str = Field(..., min_length=1)
    code: str = Field(..., min_length=6, max_length=6)


class SessionOut(BaseModel):
    id: str
    device: str = "Current session"
    ip: str = ""
    created_at: str = ""
    current: bool = True


# ---- Admin Invite ----

class InviteRequest(BaseModel):
    email: str = Field(..., min_length=1, max_length=200)
    role: str = Field(default="viewer")
    tenant_id: str = "default"


class InviteAcceptRequest(BaseModel):
    password: str = Field(..., min_length=1)
    nickname: str = ""


# ---- Audit ----

class AuditQueryParams(BaseModel):
    type: str = ""
    username: str = ""
    date_from: str = ""
    date_to: str = ""
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


# ---- Masking ----

class MaskingConfigRequest(BaseModel):
    rules: dict[str, str] = Field(default_factory=dict)


# ---- Email Schedule ----

class EmailScheduleRequest(BaseModel):
    enabled: bool = False
    to: str = ""
    subject: str = "NL2SQL 数据日报"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    hour: int = Field(default=9, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    board_id: str = ""
    period: str = "daily"
    weekdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    monthday: int = Field(default=1, ge=1, le=28)


# ---- Board ----

class BoardCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    cards: list[dict] = Field(default_factory=list)


class BoardUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    cards: list[dict] | None = None


# ---- Tenant / Space Management ----

class TenantCreateRequest(BaseModel):
    id: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(..., min_length=1, max_length=100)
    description: str = ""
    database_url: str = ""
    # 🆕 行业类型 = 研判领域包 id（`domain_pack.pack_ids()` 里的一个）。
    # 🔴 **只决定研判界面与图谱领域包**，⛔ 不碰数据源：建空间时选「港口」不会自动
    # 接上海关库，也不写 `config["datasources"]` —— 行业 ≠ 数据源（后者要显式接线）。
    # `""` = 跟随平台默认（⛔ 不是"没有行业"）。
    industry: str = ""

class TenantUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    database_url: str | None = None
    # 🆕 行业类型 = 研判领域包 id。`None` = 这一次不动它；`""` = **清除覆盖**
    # （回落平台默认）；未知 id 由路由 **400** 拒绝（静默忽略会让人以为"换行业了"）。
    # 🔴 只写 `config["entity_graph"]["pack"]`，⛔ 不碰数据源/语义包（那两件事各有各的入口）。
    industry: str | None = None
    # 按租户能力开关（商业分层）。语义 = **按键合并**，不是整体替换：
    # 传 {"crawl": False} 只有爬虫被关，另外两个模块**不受影响**。
    # （反面教材：告警渠道的 config 是整体替换，少回传一个键就等于删掉它 —— 这里刻意不那样。）
    # 未知键在路由里**拒绝**（400），不静默忽略：静默忽略会让人以为「已经关掉了」而其实没关。
    features: dict[str, bool] | None = None
    # 是否开通「外部工具」（⑤ 外部 MCP 客户端）{"enabled": bool}。同样按键合并。
    # 🔴 **与 features 的默认值方向相反**：这里缺键 = 关（未开通），
    # 所以**前端回显时拿到的一定是归一后的显式 `{"enabled": false}`**（见 TenantOut）——
    # 否则前端只能靠"键不存在"去猜，而猜错的方向是把第三方工具面开给客户。
    # ⑥ 起多一个 `disabled_skills` 子键（**停用表**，数组）：
    # `{"enabled": bool, "disabled_skills": ["<服务id>/<能力包id>", ...]}`。
    # 🔴 **与 `enabled` 的默认值方向相反**：`enabled` 缺键 = 关（**授权**：允不允许把数据
    # 发给平台外）；`disabled_skills` 缺键 / 空数组 = **全开**（**运营裁剪**：平台已决定要用的
    # 那批包，本空间不想要哪个）。授权必须先给过，裁剪才有意义 ⇒ 两者方向相反不是笔误。
    # ⚠️ 元素必须是**字符串**且形状为 `<服务id>/<能力包id>`（路由里 400 拒绝其它类型）。
    # 🔴 遗留的 `skills` 键（本批之前的门户页发的白名单形状）**不在白名单里 ⇒ 400**，
    # 这正是"老页面静默全开"那个窗口被结构性关掉的地方，别为兼容把它加回来。
    # 🔴🔴 本批多第三个子键 `disabled_tools`（**内置**工具的停用表，裸名数组）：
    # `{"enabled": bool, "disabled_skills": [...], "disabled_tools": [...]}`。
    # ⚠️ **它与 `enabled` 在语义上毫无关系**（内置工具是平台自带的，不需要任何授权），
    # 借这一列纯粹是为了**零迁移**。方向同 `disabled_skills`：缺键 / 空数组 = **全开**。
    # ⚠️ 元素必须是**裸工具名**且**不含 `/`** —— 带 `/` 的键写进来会永远匹配不上任何内置工具
    # （读侧是两个独立函数），所以路由里 400 拒绝。
    mcp_ext: dict | None = None
    # 🔴 **内容 CAS（乐观并发）**：把「你打开这一屏时看到的 `mcp_ext`」（照 `_mcp_ext_out`
    # 的原样回传，即 `{"enabled": bool, "disabled_skills": [...], "disabled_tools": [...]}`）
    # 一起发回来。服务端在落库**之前**拿它与库里的**当前值**比（两侧过同一套归一函数），
    # 不一致 ⇒ **409 + 一句人话**，而不是静默覆盖。
    # 修的缺陷：两个写面（超管门户 / 空间工作台）都是「GET 存草稿 → 改 → 整份 PUT」，
    # 而 `tenant_store.update` 是顶层按键合并 ⇒ 输的那边**不报错**、改动无声消失。
    # ⚠️ **可选**：不传 = 不判定 ⇒ 旧调用方行为逐字不变（⛔ 别把它设成必填，
    # 那会让所有现存脚本 422）。只有 `mcp_ext` 也在同一次请求里时才判定。
    # ⚠️ 只比**出现过的子键**：`{"disabled_skills": [...]}` 这种部分基线是合法的。
    mcp_ext_baseline: dict | None = None
    # 🆕 代码执行（`run_python`）的空间 opt-in。**缺键 = 这一次不动它**（同本端点
    # `None` 的既有语义），⛔ 不是"关掉"。语义与 `features` **相反**：
    # 这里缺键 = 不表态（默认关闭），而不是"缺键 = 开"。
    # 🔴 它落在 `Tenant.config["agent_config"]["run_python_on"]`，**不是** `features`：
    # features 是商业分层（买了哪个模块），这个是"开不开一个执行面"，两者的默认方向
    # 与失效后果都不同，混在一起迟早写反。
    run_python_on: bool | None = None
    # 🆕 批 6a：**并行派发**（`run_subagents`）的空间 opt-in。语义与 `run_python_on`
    # 逐字相同：**缺键 = 这一次不动它**，⛔ 不是"关掉"。
    # 🔴 落在 `Tenant.config["agent_config"]["subagents_parallel_on"]`（**缺键 = 关**）。
    # ⚠️ 它与单发 `run_subagent`（默认装）**方向相反**：并行 = 同时起 N 条子运行，
    # 是资源/成本闸门 ⇒ 必须显式开通。
    subagents_parallel_on: bool | None = None
    # 🆕 研判壳的**空间默认配色**：`{"palette": "archive|command|gov"}`。
    # 落在 `Tenant.config["investigation"]["palette"]`（缺键 = archive）。
    # ⚠️ 语义同本端点全体：**缺键 = 这一次不动它**，⛔ 不是"恢复档案台"。
    # 未知键 / 不在白名单的值 ⇒ 400（⛔ 静默回落 = 管理员以为配上了）。
    # 🔴 与产品用户主题 `nl2sql-theme`（明/暗）是**两个键、两个维度**，⛔ 别合并。
    investigation: dict | None = None
    # 🆕 空间级**角色显示名**（权限码不变）。`None` = 这一次不动；
    # 传了就是整份五键覆盖（缺键的码回落默认）。未知码由路由 400。
    role_labels: dict[str, str] | None = None

class TenantOut(BaseModel):
    id: str
    name: str
    description: str = ""
    database_url: str = ""
    created_at: str = ""
    user_count: int = 0
    # ✅ 已按「缺键 = 开」归一化（utils.tenant_features.features_of）—— 三个键恒存在。
    # 存量租户读出来是 {}，直接下发空 dict 会让前端把三个模块都画成关闭。
    features: dict[str, bool] = Field(default_factory=dict)
    # ✅ 已归一化 —— 恒为
    # `{"enabled": bool, "disabled_skills": [], "disabled_tools": []}`（**两张停用表，缺键 = 全开**）。
    # 🔴 本 dict 里**三个键的默认方向不一致**（`enabled` 缺键 = 关；
    # 两张 `disabled_*` 缺键 = 开），别顺手抄 features 的写法（抄错 = 前端以为已开通）。
    # 🔴 两张停用表**恒在**（哪怕空数组）：缺了它前端画不出停用态 ——
    # 而空数组在新语义下是"**全开**"，画错的方向是把这个空间的工具全画成停用。
    # ⚠️ 三处手写的 `TenantOut(...)`（list / create / update）都必须经 `_mcp_ext_out` 回显，
    # 别在某个分支里手拼这个 dict —— 漏一个键的症状是"前端保存一次就把停用记录全丢掉"。
    mcp_ext: dict = Field(default_factory=lambda: {"enabled": False,
                                                   "disabled_skills": [],
                                                   "disabled_tools": []})
    # 🆕 代码执行是否开通（`Tenant.config["agent_config"]["run_python_on"]`）。
    # 🔴 **恒下发显式 bool**（同 `mcp_ext` 的理由）：缺键的语义是"关"，让前端靠
    # "键不存在"去猜，猜错的方向就是给客户静默开一个执行面。
    run_python_on: bool = False
    # 🆕 批 6a：并行派发是否开通。**恒下发显式 bool**（同 `run_python_on` 的理由：
    # 缺键的语义是"关"，让前端靠"键不存在"去猜，猜错就是静默开了一个 N 倍资源的口子）。
    subagents_parallel_on: bool = False
    # 🆕 研判壳的空间默认配色 —— **恒下发**（缺键语义是 archive，前端不该靠猜）。
    # 形状 `{"palette": <生效值>, "source": space|invalid|default}`：
    # `invalid` = 库里存了白名单外的值，生效值已回落 archive，但**要让超管看见配错了**。
    investigation: dict = Field(default_factory=lambda: {"palette": "archive",
                                                          "source": "default"})
    # 🆕 行业类型（研判领域包）——**恒下发**，形状
    # `{"pack": <库里显式配的值，没配则 "">, "effective": <生效 id>,
    #   "label": <生效包中文名>, "source": space|default|invalid}`。
    # 🔴 必须同时给 `pack`（显式值）与 `source`：只给生效值的话，「没选行业」与
    # 「显式选了公安」长得一模一样，编辑下拉会把它画成已选。
    # `invalid` = 库里存了已下线/不存在的包，生效值已回落默认包，但要让人看见配错了。
    industry: dict = Field(default_factory=lambda: {"pack": "", "effective": "",
                                                     "label": "", "source": "default"})
    # 🆕 五键角色显示名（已归一，恒在）；权限码另见 `role`。
    role_labels: dict[str, str] = Field(default_factory=dict)

class TenantSwitchRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1, max_length=64)


# ---- Pagination ----

class PaginationParams(BaseModel):
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
