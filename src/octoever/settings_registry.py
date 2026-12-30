"""平台配置注册表（V1：只读）。

`config.py::Settings` 的 **231 个字段**在这里逐个登记：属于哪个界面板块、
能否热改、是否含凭据。**这是唯一真值源** —— 界面板块与顺序由本模块下发，
⛔ 前端不再维护第二份"字段 → 板块"映射。
⚠️ 这里的数字会随字段增删过期 —— 真值 = `tests/test_settings_registry.py` 的字段集，
⛔ 别把它当判据手抄到别处。

## 为什么需要它

`Settings` 是 pydantic-settings，值来自 `.env` / 环境变量，改必须重启；
只有 7 个功能自己造了 `platform_settings` 覆盖。本模块是"前端可改配置"的
**地基**：先把全部字段摊开、如实标注，再谈写入。

## 四档 + 一个 V1 专用态

| apply | 含义 |
|---|---|
| `hot` | 读取发生在调用时，改了下一问/下一次请求即生效 |
| `rebuild` | 值生效，但必须重建客户端/连接（LLM、向量库、Redis、邮件、SSO） |
| `restart` | 进程启动期读一次（import 期或建 app 时）⇒ 只能重启 |
| `bootstrap` | 连"读配置"都依赖它（元库地址、根密钥、监听端口）⇒ 永远留在 `.env` |
| `unverified` | **V1 不猜**：还没确认真实生效路径，V2 逐项验证后才允许写 |

🔴 `unverified` 是刻意加的：本仓最不能接受的失败是"界面说已生效、实际没有"。
V1 只读，所以宁可大部分字段先标"未验证"，也不要凭字段名猜一个 `hot`。

## 三条纪律

1. **覆盖完整性**：每个 `Settings` 字段都必须能解析出板块（`tests/test_settings_registry.py`）。
   新增字段没登记 ⇒ 测试红，⛔ 没有默认板块。
2. **import 期读点**：模块顶层读了值的字段必须是 `restart`/`bootstrap`
   （同一条用例用 AST 扫）。判据是"真的执行了这条读"，不是字段名像不像。
3. **凭据**：`secret=True` 的字段，API **永不返回明文**，只回"是否已设置"。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Apply = Literal["hot", "rebuild", "restart", "bootstrap", "unverified"]

#: 界面板块（顺序 = 左侧子导航顺序）。key 稳定，title 可改。
GROUPS: tuple[tuple[str, str], ...] = (
    ("model", "模型与提示词"),
    ("retrieval", "检索与向量"),
    ("query", "查询与执行"),
    ("agent", "智能调度"),
    ("mcp_ext", "外部 MCP"),
    ("crawl", "数据采集"),
    ("extraction", "智能提取"),
    ("security", "安全与访问"),
    ("patrol", "通知与巡检"),
    ("service", "服务与存储"),
)

GROUP_KEYS = tuple(k for k, _ in GROUPS)
GROUP_TITLES = dict(GROUPS)


@dataclass(frozen=True)
class SettingSpec:
    name: str
    group: str
    subgroup: str
    apply: Apply = "unverified"
    secret: bool = False
    #: 字段自身的人话说明（这个旋钮干什么）—— 每个字段都必须有。
    desc: str = ""
    #: 这一档**生效方式**的解释（改完要不要重启 / 重建）—— `hot` 为空。
    reason: str = ""
    #: V2 写面：**只有置位为 True 的字段**允许通过 `PUT /admin/platform-settings` 改。
    #: `hot` 只是候选 —— 写入前必须逐个确认"读点在调用时"，所以这里是一张**更小的白名单**。
    writable: bool = False
    #: 「另有前端入口」的键（见 `EDIT_AT_TARGETS`）；空 = 本页是唯一编辑面。
    #: ⚠️ 它**不改变** `writable`：本页依旧只读，只是告诉用户该去哪改。
    edit_at: str = ""


# ══════════════════════════════════════════════════════════
#  分类
# ══════════════════════════════════════════════════════════

#: 连读配置都依赖的字段：只能留在 .env。⛔ 永远不给写入口。
_BOOTSTRAP = {
    "api_host", "api_port", "database_url", "meta_database_url",
    "jwt_secret", "email_encryption_key", "crawl_content_encryption_key",
    "platform_secret_key",
    "tenants", "server_dir_root", "test_auth_bypass",
}

#: 进程启动期读一次的字段（含 AST 扫出的 import 期读点）。
_RESTART = {
    "log_format", "cors_origins", "mcp_allowed_hosts",
    "rate_limit_per_minute", "rate_limit_per_key_per_minute",
    "rate_limit_trusted_proxies", "forwarded_allow_ips",
    "upload_max_batch", "audit_max_entries", "history_max_entries",
    "conversation_max_turns", "conversation_context_turns",
    # asr 是**独立进程**（sidecar），主应用改了也传不过去
    "asr_port",
}

#: 需要重建客户端/连接的字段。**V3 逐个复核过读点**：原来 40 个里 15 个其实每次
#: 请求/每次装配都现读（SSO 11 + `asr_service_url` + stdio 3）⇒ 已归 `_HOT`。
#: 留在这里的每条都写了"要重建什么"，⛔ 别按字段名猜：
#: - `llm_provider` / `openai_base_url` / `ollama_base_url`：`interpreter/__init__.py`
#:   把轻量 LLM **按角色缓存在 `_light_llms`** ⇒ 改了会出现"主链路走新端点、
#:   解读走旧端点"（`llm/langchain_agent.py:117` + `interpreter/__init__.py:96`）。
#: - `embedding_provider` / `embedding_model`：`utils/doc_store.py` 按模型缓存 provider
#:   （`:107/:137-140`），且管线还持有自己那份实例 ⇒ 改了是新旧混用。
#: - `chroma_persist_dir` / `chroma_server_host` / `chroma_server_port`：模块级 `_client`
#:   建一次就复用（`chroma.py:61-85`）；换地址要重建，且**新地址不可达会静默降级成桩**
#:   ⇒ 要开放必须先让界面能看见降级（V3b）。
#: - `reranker_service_url`：主应用侧只在 `RerankerClient.__init__` 读一次
#:   （`schema/retriever.py:43`），实例被 `SchemaRetriever` 与 `doc_store` 各自缓存
#:   ⇒ V4e 起可写，靠 `_reset_llm_clients` 清掉这两处缓存。
#: - `reranker_model_name` / `reranker_local_dir`：**侧车进程**（`reranker_service.py`）
#:   启动时加载模型，主应用改了传不过去 ⇒ 仍关（同 ASR 理由）。
#: - `asr_model_kind` / `asr_local_dir` / `asr_num_threads`：识别器**加载一次**后常驻
#:   （`asr_service.py:89-118`），换模型要重新 `load_recognizer`。
#: - `smtp_*`：设置页 `email_schedule.json` **优先**，`.env` 只是逐项回退
#:   （`utils/email_scheduler.py:161-168`）⇒ 界面上改了可能被它盖住；且
#:   `alerts/store._sync_email_from_config` 会把 .env 值同步进告警配置。
#: - `llm_provider` / `openai_base_url` / `ollama_base_url`：读点在客户端构造时，
#:   但 V4b 的 `_reset_llm_clients` 已能丢掉全部持有客户端的缓存 ⇒ 可写（V4d）。
#: - 密钥类：`sso_client_secret` 每次请求现拼 ⇒ `_HOT`（V4a）；`openai_api_key` /
#:   `anthropic_api_key` / `redis_url` / `mcp_ext_stdio_env` 读点在调用时、只是**缓存**
#:   握着旧值 ⇒ 归 `_HOT` 并配写后钩子（V4b）。`llm_models` / `smtp_password` 仍关
#:   （前者有独立写面，后者会被 `email_schedule.json` 盖住）。
_REBUILD = {
    "llm_provider",
    "openai_base_url", "ollama_base_url", "llm_models",
    "embedding_provider", "embedding_model", "embedding_service_url",
    "chroma_persist_dir", "chroma_server_host", "chroma_server_port",
    "reranker_service_url", "reranker_model_name",
    "reranker_local_dir", "asr_model_kind",
    "asr_local_dir", "asr_num_threads",
    "smtp_host", "smtp_port", "smtp_username", "smtp_password", "smtp_from_addr",
}

#: V1 里**有把握**改了立刻生效的字段——都是调用时读的阈值/开关/预算。
#: ⚠️ V2 开放写入前要逐项复核（尤其带模块级缓存的），复核不过就退回 unverified。
_HOT = {
    # 查询与防护
    "query_cost_guard_enabled", "query_cost_guard_max_scan_rows",
    "query_cost_guard_explain_timeout_ms", "query_cost_guard_whitelist",
    "sql_timeout", "max_result_rows", "sql_fix_timeout",
    "sql_fix_enabled", "sql_fix_max_retries",
    # 链路熔断：`api/nl2sql_breaker._cfg()` 每次现读（同 `mcp_ext/breaker.py`）
    "nl2sql_breaker_enabled", "nl2sql_breaker_failures", "nl2sql_breaker_cooldown",
    # 🆕 研判图谱 / 全库串并挖掘：读点都在每次请求现读
    # （相似度上限在 `entity_graph/similarity_run.py::max_cases`）
    "entity_graph_similarity_max_cases", "entity_graph_similarity_max_clusters",
    "entity_graph_similarity_profile", "entity_graph_similarity_escape",
    "entity_graph_similarity_text_guard", "entity_graph_similarity_text_guard_min",
    "entity_graph_similarity_cluster_narrative",
    "entity_graph_similarity_cluster_narrative_max_clusters",
    "entity_graph_similarity_cluster_narrative_concurrency",
    "entity_graph_similarity_fallback",
    "entity_graph_similarity_fallback_margin",
    "entity_graph_similarity_fallback_weight",
    "entity_graph_similarity_fallback_max_pairs",
    "entity_graph_similarity_fallback_concurrency",
    "entity_graph_similarity_cohesion_gate",
    "entity_graph_similarity_max_pairs_per_case",
    "entity_graph_similarity_text_policy", "entity_graph_similarity_summary",
    "entity_graph_similarity_summary_max_cases",
    "entity_graph_similarity_summary_concurrency",
    "entity_graph_similarity_implicit", "entity_graph_similarity_implicit_max_cases",
    "entity_graph_similarity_implicit_concurrency",
    "entity_graph_similarity_feature_cache_ttl",
    "entity_graph_similarity_action", "entity_graph_similarity_action_max_cases",
    "entity_graph_similarity_action_concurrency",
    "investigation_control_evaluate_interval_seconds",
    "entity_graph_case_knowledge",
    "entity_graph_default_depth", "entity_graph_max_depth",
    "entity_graph_default_steps", "entity_graph_max_steps",
    "entity_graph_top_k", "entity_graph_max_custom_edges",
    "entity_graph_max_parallel_steps", "entity_graph_pack",
    "entity_graph_prompt_version", "entity_graph_labels",
    "entity_graph_merge_rules", "entity_graph_runs_enabled",
    "entity_graph_run_keep_sql", "entity_graph_run_retention_days",
    "entity_graph_alert_retention_days", "entity_graph_alert_hit_retention_days",
    "entity_graph_ds_probe_retention_days",
    # 检索
    "fewshot_min_similarity", "schema_sample_rows", "rerank_min_count",
    "cache_enabled", "cache_similarity_threshold", "doc_retrieval_enabled",
    "db_profile_enabled", "db_profile_in_sql_prompt", "db_profile_max_chars",
    # 智能调度
    "agent_max_iters", "agent_total_timeout", "agent_context_turns",
    "agent_context_answer_max", "agent_context_input_max",
    "agent_tool_output_max", "agent_tool_retry_max", "agent_tool_trip_after",
    "agent_tool_mcp_timeout", "agent_tool_sql_timeout", "agent_tool_kb_timeout",
    "agent_tool_schema_timeout", "agent_paused_max_days",
    # 🆕 agent 侧本体增强：`agent/tools.py::_sql_query` 每次调用现读 ⇒ hot + 可写
    "agent_use_ontology",
    # 🆕 叙述阶段动态检索：读点在 `report/enrich.py::tools_enabled`（每次叙述调用）
    "agent_report_narrative_tools",
    # 🆕 2026-11-06 报告链预算：读点逐个核过，全部在**调用时**
    # （`chart_render.render_timeout/total_budget`、`narrative.narrative_timeout`、
    # `enrich.enrich_seconds/enrich_rounds`、`free_plan.planner_timeout`；
    # `agent_tool_report_timeout` 在 `agent/tools.py` 每次生成时读）
    "agent_chart_render_timeout", "agent_chart_render_total_budget",
    "agent_report_narrative_timeout", "agent_report_narrative_enrich_seconds",
    "agent_report_narrative_enrich_rounds", "agent_report_planner_timeout",
    "agent_tool_report_timeout",
    # 🆕 P2-① 研判图谱：外层超时走 `TOOL_TIMEOUT_SETTING` → `_tool_timeout`
    # （每次调用现取），内层预算由 handler 现算 ⇒ 改完即生效。
    "agent_tool_entity_graph_timeout",
    # 🆕 代码沙箱：socket 连接/排队/超时都在 `agent/sandbox.py` 的**每次调用**现读
    # （socket 路径与排队档属部署拓扑，⛔ 不进 `_WRITABLE`：界面上改成别的路径
    #   只会静默变成「沙箱未就绪」）
    "agent_sandbox_socket", "agent_sandbox_queue_wait",
    "agent_sandbox_max_waiters", "agent_sandbox_default_timeout",
    # 🆕 代码沙箱配额：`agent/tools.py::_run_python` 每次调用现读
    "agent_run_python_daily_limit",
    "agent_tool_run_python_timeout",
    # 🆕 对话推送：配额在 `agent/tools.py::_send_notification` 每次调用现读；
    # 外层超时走 `TOOL_TIMEOUT_SETTING` → `loop.py::_tool_timeout`（每次调用现取）
    "agent_notify_daily_limit", "agent_tool_notify_timeout",
    # 🆕 子智能体：配额 / 轮次 / 时长 / 外层超时都在 `agent/tools.py::_run_subagent`
    # 每次调用现读（`_subagent_budget()`）
    "agent_subagent_daily_limit", "agent_tool_run_subagent_timeout",
    "agent_subagent_max_iters", "agent_subagent_max_seconds",
    # 🆕 批 6a：并行派发 —— 并发上限在 `_run_subagents` 每次现读；
    # 整批外层超时走 `TOOL_TIMEOUT_SETTING` → `_tool_timeout`（每次调用现取）
    "agent_subagent_max_parallel", "agent_tool_run_subagents_timeout",
    # 外部 MCP
    "mcp_ext_read_timeout", "mcp_ext_connect_timeout", "mcp_ext_discovery_ttl",
    "mcp_ext_bulkhead_global", "mcp_ext_bulkhead_per_tenant",
    "mcp_ext_bulkhead_wait_timeout", "mcp_ext_quota_daily_calls",
    "mcp_ext_quota_per_server_calls", "mcp_ext_quota_warn_pct",
    "mcp_ext_breaker_failures", "mcp_ext_breaker_cooldown",
    "mcp_ext_stdio_enabled", "mcp_ext_stdio_commands", "mcp_ext_stdio_concurrency",
    # 安全与访问（SSO）—— V3 复核：`sso_config_from_settings()` **每次请求现拼**；
    # OIDC 的 `_discovery_cache` / `_jwks_cache` 都按 issuer / jwks_uri 分键
    # （`auth/oidc.py:123-141`）⇒ 换 issuer 不会命中旧缓存，不需要 reset。
    "sso_enabled", "sso_provider", "sso_oidc_issuer", "sso_client_id",
    "sso_redirect_uri", "sso_scope", "sso_auto_create_user", "sso_default_role",
    "sso_default_tenant", "sso_email_domain", "sso_label",
    # V4a：SSO 客户端密钥同样每次请求现拼 ⇒ 与上面 11 个同档（只是值加密落库）
    "sso_client_secret",
    # ASR：主应用侧只存**侧车地址**，每次转写现拼 URL（`api/routes_agent.py:1688`）；
    # 模型/线程是侧车自己的事，留 `_REBUILD`。
    "asr_service_url",
    # 采集
    "crawl_quality_min_text_len", "crawl_quality_consecutive",
    "crawl_quality_max_dedup_ratio", "crawl_quality_ratio_enabled",
    "crawl_quality_min_ratio", "crawl_quota_daily_pages",
    "crawl_rate_per_min_default", "crawl_concurrency",
    "crawl_retry_max_retries", "crawl_retry_base_seconds", "crawl_retry_cap_seconds",
    "crawl_anticrawl_enabled", "crawl_anticrawl_pause_threshold",
    "crawl_anticrawl_pause_seconds", "crawl_anticrawl_backoff_seconds",
    # 保留与巡检
    "audit_retention_days", "audit_retention_enabled", "audit_retention_interval_seconds",
    "agent_retention_days", "agent_retention_enabled", "agent_retention_interval_seconds",
    "datasource_heartbeat_enabled", "datasource_heartbeat_interval_seconds",
    "cost_patrol_interval_seconds", "cost_patrol_log_interval_seconds",
    "api_key_patrol_enabled", "api_key_patrol_interval_seconds", "api_key_idle_days",
    # 指标 / 历史 / 多轮
    "stats_max_trend_days", "stats_top_tables_limit", "sse_rows_cap",
    "conversation_context_enabled", "conversation_rewrite_min_len",
    # V4b：读点都在调用时，旧值只是被**缓存**握着 ⇒ 写后钩子把缓存丢掉即生效。
    # - 两个 API Key：`_build_llm` / `embedding/openai.py:41` 在**构造时**读；
    #   6 处客户端缓存见 `_HOOKS`（`_reset_llm_clients` 的 docstring）。
    # - `redis_url`：`redis_client._ensure()` 每次都读，但连接建一次就复用。
    # - `mcp_ext_stdio_env`：`mcp_ext/loader.py:215` **每次 spawn** 现读（会话不缓存）。
    "openai_api_key", "anthropic_api_key", "redis_url", "mcp_ext_stdio_env",
}

#: V2 可写白名单（`writable=True`）。
#:
#: 入选条件（三条全中）：① 读点在**每次请求/每轮**，不在启动期；② 标量（bool/int/float/str），
#: 一个字符串就能完整表达；③ **不含凭据** —— 唯一例外是 `_SECRET_WRITABLE`
#: （V4a 起：凭据可写，但值加密落库、永不回显、审计不记值）。
#: ⇒ 除那一个例外，全是查询执行、检索、智能调度预算这几类参数。
#:
#: ⚠️ 刻意**不含**（每条都当场 grep 过读点，⛔ 不是按名字猜的）：
#: - `rate_limit_*`：中间件**构造时**读 ⇒ restart。
#: - 巡检/保留/心跳共 17 个（`cost_patrol_*` / `api_key_patrol_*` / `datasource_heartbeat_*` /
#:   `agent_retention_*` / `audit_retention_*`）：后台循环**启动时**算好 `sleep(interval)`
#:   并判 `enabled`，改了要重启才换循环；其中 `*_days` 虽然每轮现读，一轮最长 24h
#:   ⇒ 界面写「立即可用」就是谎报（`background.py:178/810/872/934/1053`）。
#: - `crawl_concurrency`：每个**采集任务的 run 起点**读一次（`engine.py:1602`）⇒ 在跑的源不变。
#: - `crawl_retry_*`：策略在写 run 行时**快照**进 `retry_policy`（`runner.py:655-657`
#:   → `runs_store.py:110-112`）⇒ 只影响新任务。
#: - `crawl_rate_per_min_default`：**两条路各读各的** —— `templates.py:17` 是模块级
#:   `RATE = int(rate_default())`（重启才变），其余调用点现读 ⇒ 改了只生效一半。
#: 这些虽然语义上是"调一下就好的参数"，但**改了不一定生效**，放进写面就是造
#: "界面说已生效、实际没有"。要放开某个字段，先 grep 读点确认在调用时，再加进来并补用例。
_WRITABLE = {
    # 查询执行与成本防护
    "sql_timeout", "max_result_rows", "sql_fix_timeout",
    "sql_fix_enabled", "sql_fix_max_retries",
    # 链路熔断：`api/nl2sql_breaker._cfg()` 每次现读（同 `mcp_ext/breaker.py`）
    "nl2sql_breaker_enabled", "nl2sql_breaker_failures", "nl2sql_breaker_cooldown",
    "query_cost_guard_enabled", "query_cost_guard_max_scan_rows",
    "query_cost_guard_explain_timeout_ms", "query_cost_guard_whitelist",
    # 🆕 全库串并挖掘：上限/增强开关都是成本旋钮（读点在每次挖掘请求）
    "entity_graph_similarity_max_cases", "entity_graph_similarity_max_clusters",
    "entity_graph_similarity_profile", "entity_graph_similarity_escape",
    "entity_graph_similarity_text_guard", "entity_graph_similarity_text_guard_min",
    "entity_graph_similarity_cluster_narrative",
    "entity_graph_similarity_cluster_narrative_max_clusters",
    "entity_graph_similarity_cluster_narrative_concurrency",
    "entity_graph_similarity_fallback",
    "entity_graph_similarity_fallback_margin",
    "entity_graph_similarity_fallback_weight",
    "entity_graph_similarity_fallback_max_pairs",
    "entity_graph_similarity_fallback_concurrency",
    "entity_graph_similarity_cohesion_gate",
    "entity_graph_similarity_max_pairs_per_case",
    "entity_graph_similarity_text_policy", "entity_graph_similarity_summary",
    "entity_graph_similarity_summary_max_cases",
    "entity_graph_similarity_summary_concurrency",
    "entity_graph_similarity_implicit", "entity_graph_similarity_implicit_max_cases",
    "entity_graph_similarity_implicit_concurrency",
    "entity_graph_similarity_feature_cache_ttl",
    "entity_graph_similarity_action", "entity_graph_similarity_action_max_cases",
    "entity_graph_similarity_action_concurrency",
    "investigation_control_evaluate_interval_seconds",
    "entity_graph_case_knowledge",
    "entity_graph_default_depth", "entity_graph_max_depth",
    "entity_graph_default_steps", "entity_graph_max_steps",
    "entity_graph_top_k", "entity_graph_max_custom_edges",
    "entity_graph_max_parallel_steps", "entity_graph_pack",
    "entity_graph_prompt_version", "entity_graph_labels",
    "entity_graph_merge_rules", "entity_graph_runs_enabled",
    "entity_graph_run_keep_sql", "entity_graph_run_retention_days",
    "entity_graph_alert_retention_days", "entity_graph_alert_hit_retention_days",
    "entity_graph_ds_probe_retention_days",
    # 检索与缓存
    "schema_sample_rows", "fewshot_min_similarity", "rerank_min_count",
    "cache_enabled", "cache_similarity_threshold", "doc_retrieval_enabled",
    "db_profile_enabled", "db_profile_in_sql_prompt", "db_profile_max_chars",
    # 智能调度预算
    "agent_max_iters", "agent_total_timeout", "agent_context_turns",
    "agent_context_answer_max", "agent_context_input_max",
    "agent_tool_output_max", "agent_tool_retry_max", "agent_tool_trip_after",
    "agent_tool_mcp_timeout", "agent_tool_sql_timeout", "agent_tool_kb_timeout",
    "agent_tool_schema_timeout", "agent_paused_max_days",
    # 🆕 agent 侧本体增强：读点在 `agent/tools.py::_sql_query` 每次调用 ⇒ 可写
    "agent_use_ontology",
    # 🆕 2026-11-08 子智能体：四个读点都在**每次派发时** —— 配额 / 轮次 / 时长在
    # `_run_subagent` 的 `_subagent_budget()` 现读；外层超时走 `TOOL_TIMEOUT_SETTING`
    # → `getattr(settings, ...)`（`loop.py::_tool_timeout`，每次调用现取）
    # ⇒ 与报告链那七档同档：hot + 可写。
    # ⚠️ 轮次与时长必须**成对调**（轮次加了秒数没加 ⇒ 秒数先耗尽，改轮次等于没改）；
    # 外层超时必须**大于**子智能体自身秒数，否则外层先掐断、收口轮来不及跑。
    # 递归封在 2 层（父→子→孙；孙不能再派，见 `tools._SUBAGENT_MAX_DEPTH`），
    # 所以这几个是**成本旋钮**，不是安全墙。
    "agent_subagent_daily_limit", "agent_tool_run_subagent_timeout",
    "agent_subagent_max_iters", "agent_subagent_max_seconds",
    # 🆕 批 6a：并行派发。⚠️ **单独一行** —— 上面三行是 SR3 变异的唯一锚点
    # （`tests/test_settings_registry.py`），插进去会让那条变异找不到原文
    # （"原文校验不过" = 变异变成空操作，判据静默失效）。
    "agent_subagent_max_parallel", "agent_tool_run_subagents_timeout",
    # 🆕 对话推送：配额在 `agent/tools.py::_send_notification` 每次调用现读 ⇒ 可写
    # （成本旋钮，与子智能体配额同档）。
    # ⚠️ 外层超时 `agent_tool_notify_timeout` **刻意不可写**：它必须盖住最多 10 人
    # 逐个发送（每人单封最长 10s），改小 ⇒ 工具被外层掐断、用户只看到半截结果。
    "agent_notify_daily_limit",
    # 🆕 叙述阶段动态检索（读点在 `report/enrich.py::tools_enabled`，改完即生效）
    "agent_report_narrative_tools",
    # 🆕 2026-11-06 报告链预算 —— 同 `_HOT`，改完即生效
    "agent_chart_render_timeout", "agent_chart_render_total_budget",
    "agent_report_narrative_timeout", "agent_report_narrative_enrich_seconds",
    "agent_report_narrative_enrich_rounds", "agent_report_planner_timeout",
    "agent_tool_report_timeout",
    # 🆕 P2-① 研判图谱：外层超时走 `TOOL_TIMEOUT_SETTING` → `_tool_timeout`
    # （每次调用现取），内层预算由 handler 现算 ⇒ 改完即生效。
    "agent_tool_entity_graph_timeout",
    # 多轮 / 指标出口
    "conversation_context_enabled", "conversation_rewrite_min_len",
    "sse_rows_cap", "stats_max_trend_days", "stats_top_tables_limit",
    # 外部 MCP —— 读点逐个核过，全部在**调用时**
    # 熔断：`_cfg()` 每次现读（`mcp_ext/breaker.py:53-65`，注释明写"改完不该要重启"）
    "mcp_ext_breaker_failures", "mcp_ext_breaker_cooldown",
    # 并发舱壁：`_limits()` 每次现读，且 `_sem()` 在 **cap 变了**时重建信号量
    # （`mcp_ext/bulkhead.py:121-147`、`:162-173`）⇒ ⚠️ V2a 曾按"限流器可能缓存"排除，
    # 那条是**猜的**，读点证明相反
    "mcp_ext_bulkhead_global", "mcp_ext_bulkhead_per_tenant",
    "mcp_ext_bulkhead_wait_timeout",
    # 配额：`usage.daily_calls()` / `per_server_calls()` 每次调用（`mcp_ext/usage.py:49-62`）
    "mcp_ext_quota_daily_calls", "mcp_ext_quota_per_server_calls",
    # 连接与发现：`build_client()` 每建一次客户端（`loader.py:130-150`）；
    # read_timeout 还在 `_handler` / `run_skill_once` 每次带下去（`:1517/:1953`）；
    # 发现 TTL 每次判缓存（`:366`）
    "mcp_ext_connect_timeout", "mcp_ext_read_timeout", "mcp_ext_discovery_ttl",
    # 采集 —— 反爬与质量：逐失败 / 逐页读，⛔ 不在 run 起点
    "crawl_anticrawl_enabled", "crawl_anticrawl_pause_threshold",
    "crawl_anticrawl_pause_seconds", "crawl_anticrawl_backoff_seconds",
    "crawl_quality_min_text_len", "crawl_quality_consecutive",
    "crawl_quality_max_dedup_ratio", "crawl_quality_ratio_enabled",
    "crawl_quality_min_ratio",
    # 采集日配额：`quota.daily_pages()` 每次判（`crawl/quota.py:21-24`）
    "crawl_quota_daily_pages",
    # 安全与访问（SSO，V3）—— `api/routes_auth.py:103` 每次请求现拼配置；
    # 缓存按 issuer 分键 ⇒ 改完下一次登录页/回跳即用新值
    "sso_enabled", "sso_provider", "sso_oidc_issuer", "sso_client_id",
    "sso_redirect_uri", "sso_scope", "sso_auto_create_user", "sso_default_role",
    "sso_default_tenant", "sso_email_domain", "sso_label",
    # 外部 MCP stdio 进程（V3）—— 开关/命令每次装配现读（`mcp_ext/config_store.py:129-139`），
    # 上限每次现读（`mcp_ext/bulkhead.py:150-160`）⇒ 最多等一次装配缓存（45s）
    "mcp_ext_stdio_enabled", "mcp_ext_stdio_commands", "mcp_ext_stdio_concurrency",
    # 语音（V3）—— 只放**侧车地址**：主应用每次转写现拼 URL（`api/routes_agent.py:1688`）；
    # 模型/线程/目录属于侧车，改了主应用传不过去 ⇒ 仍不可写
    "asr_service_url",
    # 向量库（V3b）—— 档位仍是 `rebuild`，**可写是因为有写后钩子**：
    # `utils/settings_overrides._HOOKS` 在写成功后调 `chroma.reset_client()`
    # 丢掉共享 `_client`（`chroma.py:54-66`），下一次取客户端按新配置重建。
    # 🔴 重建是惰性的：新地址不可达 ⇒ 降级成桩（检索退化、写变 no-op），
    # 这句话由钩子写进 `PUT` 响应的 `notes`，界面必须原样显示。
    "chroma_persist_dir", "chroma_server_host", "chroma_server_port",
    # LLM 接入（V4d）—— 档位仍是 `rebuild`（读点在客户端构造时：
    # `llm/langchain_agent.py:140/158/176`、`embedding/openai.py:42`），
    # **可写是因为 V4b 的 `_reset_llm_clients` 会丢掉所有持有模型客户端的缓存**
    # （主引擎 / 轻量 LLM / RAG 模型池 / doc_store / memory_index / embedding provider）。
    # ⛔ `embedding_provider` / `embedding_model` 不在此列：换模型 = 向量维度变，旧集合作废。
    # ⛔ `llm_models` 仍关：它有自己的写面（模型池页），不开第二个真值源。
    "llm_provider", "openai_base_url", "ollama_base_url",
    # 重排服务地址（V4e）—— 档位仍 `rebuild`：`RerankerClient.__init__` 读一次，
    # 实例缓存在 `SchemaRetriever._reranker`（随租户 LRU）与 `doc_store._reranker`；
    # `_reset_llm_clients` 两处都清。⛔ 型号/本地目录属侧车进程，仍不可写。
    "reranker_service_url",
    # 凭据（V4a / V4b）—— 可写，但与上面全部不同：**值加密落库、永不回显、审计不记值**。
    # 入选条件多一条：不加进来就不许写（`_SECRET_WRITABLE` 是唯一入口）。
    # - `sso_client_secret`：`sso_config_from_settings()` 每次请求现拼（`auth/oidc.py:357-365`）。
    # - 两个 API Key / `redis_url`：读点在调用时，缓存由 `_reset_llm_clients` / `_reset_redis` 丢。
    # - `mcp_ext_stdio_env`：每次 spawn 现读（`mcp_ext/loader.py:215`）；⚠️ 整段 JSON 替换，
    #   **不与默认值合并**（界面已写清），且值含下载镜像，清空=回默认。
    "sso_client_secret", "openai_api_key", "anthropic_api_key",
    "redis_url", "mcp_ext_stdio_env",
}

#: 值里含凭据 / 口令 / 内嵌密钥的字段：API 永不回明文。
_SECRET = {
    "openai_api_key", "anthropic_api_key", "llm_models",
    "database_url", "meta_database_url", "redis_url",
    "smtp_password", "sso_client_secret", "jwt_secret",
    "email_encryption_key", "crawl_content_encryption_key",
    "platform_secret_key",
    "test_auth_bypass", "tenants", "mcp_ext_stdio_env",
}

#: 允许写入的**凭据**字段（V4a）。🔴 这是唯一能突破 `_WRITABLE` 第③条的地方：
#: 值走 `utils/secret_box` 加密落库、读面永不回显、审计/响应不记值。
#: 加进来的条件（比普通可写字段更严）：① 读点在调用时；② `settings_overrides` 能
#: 在 `apply_overrides` 里解密；③ 根钥缺失时必须 **fail-closed**（不许退化成明文应用）。
_SECRET_WRITABLE = {
    "sso_client_secret",    # 每次请求现拼（`auth/oidc.py:357-365`）
    # V4b：读点在调用时，旧值只被缓存握着 ⇒ 写后钩子负责丢缓存
    "openai_api_key", "anthropic_api_key",   # `_reset_llm_clients`
    "redis_url",                             # `_reset_redis`
    "mcp_ext_stdio_env",                     # 无缓存：每次 spawn 现读
}

#: **另有前端入口**的字段：在这一页只读（⛔ 不在 `_WRITABLE` 里），但别的界面能改。
#:
#: 🔴 为什么要这张表：`unverified` 只说"这里不开放"，用户看不出"那我去哪改"。
#: 采集那两个尤其容易误会 —— 它们**真能**在采集驾驶舱改（写的是 `settings_store` 覆盖，
#: 所以本页「来源」列会显示「平台库」），在本页却仍是纯文本。
#:
#: 值 = `EDIT_AT_TARGETS` 的键。⚠️ 加进来**不等于**能在这页写：`writable` 一个字都不动。
_EDIT_AT: dict[str, str] = {
    "sql_gen_model": "model_config",
    "light_model": "model_config",
    "crawl_extraction_link": "crawl_approval",
    "crawl_auto_approve": "crawl_approval",
}

#: 入口键 → (界面名, 地址)。地址是**前端路由**，两处各有约定：
#: - `/?open=model-config`：主 SPA 的 `settings-modal` 直接落「LLM」tab（`app.js` 深链处理）
#: - `/crawl#/approval`：采集 SPA 的 hash 路由（`frontend-crawl/src/router.js`）
#: ⚠️ 改路由/改屏名时**两边同改**（闸门只验得动形状，验不动"点开是不是那一屏"）。
EDIT_AT_TARGETS: dict[str, tuple[str, str]] = {
    "model_config": ("系统设置 › 模型选择", "/?open=model-config"),
    "crawl_approval": ("采集驾驶舱 › 审批管理", "/crawl#/approval"),
}


def edit_at_target(name: str) -> dict[str, str] | None:
    """字段的「另有入口」说明；没有 = **`None`**（界面据此不渲染链接）。

    🔴 这里**绝不能回 `{}`**：JSON 的 `{}` 在 JS 里是**真值**，`v-if="f.edit_at"` 会照样渲染，
    于是每一行都长出一条 `去「undefined」修改` 的链接 —— 222 行全挂、且零报错。
    空 dict 也不是"空"，⛔ 别拿它当"没有"。
    """
    target = EDIT_AT_TARGETS.get(_EDIT_AT.get(name, ""))
    if not target:
        return None
    return {"label": target[0], "href": target[1]}


#: 每个字段的**人话说明**：这个配置项到底是干什么的。
#:
#: 🔴 与 `reason` 是两件事，界面分两处展示：
#: - `desc` = **字段自身**的用途（"单条 SQL 执行超时（秒）"）—— 每个字段都必须有；
#: - `reason` = **这一档生效方式**的解释（"进程启动时读一次，改完需重启"）——
#:   `hot` 不需要解释，其余四档必须有（见闸门 4）。
#: ⛔ 别把两者合成一句：合了之后「这个旋钮干什么」和「改完要不要重启」只能二选一。
#: 新增 `Settings` 字段时**必须同时补这里** —— `test_闸门1_每个字段都有人话说明` 会红。
_DESC: dict[str, str] = {
    # ── 模型与提示词 › 模型接入 ──
    "llm_provider": "LLM 提供方：openai / anthropic / ollama",
    "openai_api_key": "OpenAI 兼容接口的 API Key（llm_provider=openai 时使用）",
    "anthropic_api_key": "Anthropic API Key（llm_provider=anthropic 时使用）",
    "openai_base_url": "OpenAI 兼容服务的接口地址（DeepSeek / 本地 vLLM 等代理）",
    "ollama_base_url": "本地 Ollama 服务地址（llm_provider=ollama 时使用）",
    "llm_models": "多模型池 JSON：按优先级故障切换；空 = 只用单模型配置",
    "llm_failover_cooldown": "模型生成失败后的冷却秒数，冷却期内跳过该模型",
    # ── 模型与提示词 › 生成参数 ──
    "sql_gen_model": "SQL 生成主模型名",
    "sql_gen_mode": "SQL 生成方式：direct=一次直出 / agent=多步工具编排",
    "sql_gen_candidates": "多候选并行生成数（越大选对概率越高，成本也越高）",
    "light_model": "轻量模型：结果解读 / 追问改写 / 打分等任务",
    "llm_max_tokens": "单次模型输出 token 上限（含思考内容）",
    "llm_max_retries": "SDK 自动重试次数（0=不重试）",
    "llm_reasoning_effort": "思考档位：low/high/max 开启思考，none 关闭（更快）",
    # ── 服务与存储 › 连接与地址 ──
    "database_url": "业务数据库连接串（被查询的那份数据）",
    "meta_database_url": "元数据库连接串（用户 / 租户 / 审计 / 成本等平台自身数据）",
    "redis_url": "Redis 地址；空串 = 禁用缓存（不可用会自动降级为 no-op）",
    "redis_snapshot_cache_ttl": "试抓预览快照缓存秒数（按 URL + 规则）",
    "api_host": "HTTP 监听地址（0.0.0.0 = 所有网卡）",
    "api_port": "HTTP 监听端口",
    "mcp_allowed_hosts": "MCP 服务端 Host 白名单（逗号分隔，非通配；域名部署须列真实域名）",
    "mcp_loopback_base_url": "MCP 工具回环调用的基址；空 = http://127.0.0.1:{api_port}",
    "api_key_idle_days": "API Key 多久未使用算空置（天，供空置巡检）",
    # ── 检索与向量 › 向量与模型 ──
    "embedding_provider": "Embedding 提供方：local / openai / http",
    "embedding_model": "Embedding 模型名（中文检索推荐 bge-small-zh）",
    "embedding_service_url": "HTTP Embedding 侧车服务地址（provider=http 时使用）",
    "chroma_persist_dir": "本地 ChromaDB 持久化目录（未配 server host 时使用）",
    "chroma_server_host": "独立 ChromaDB 服务地址；空 = 用本地持久化客户端",
    "chroma_server_port": "独立 ChromaDB 服务端口",
    "chroma_orphan_sweep_enabled": "每日清扫已删数据源残留的孤儿集合（可重建缓存，不含用户数据）",
    "reranker_service_url": "精排（Reranker）服务地址",
    "reranker_model_name": "精排模型名（由侧车进程加载）",
    "reranker_local_dir": "精排模型本地目录（由侧车进程加载）",
    "asr_service_url": "语音识别（ASR）侧车服务地址",
    "asr_port": "ASR 侧车监听端口",
    "asr_model_kind": "ASR 模型类型：paraformer / sense_voice / zipformer_ctc",
    "asr_local_dir": "ASR 模型本地目录",
    "asr_num_threads": "ASR 推理线程数上限（模型载入后运行时改不回去）",
    # ── 检索与向量 › 检索与缓存 ──
    "cache_enabled": "语义缓存总开关",
    "doc_retrieval_enabled": "SQL 管线是否整合文档检索（知识库）",
    "cache_similarity_threshold": "语义缓存命中阈值（余弦距离）",
    "fewshot_min_similarity": "Few-shot 示例召回下限（低于它不进提示词）",
    "schema_sample_rows": "每张表带几行样例（0=不带，提示词更小）",
    "rerank_min_count": "候选数达到该值才启用 HTTP 精排",
    "db_profile_enabled": "数据库表概览（全库中文理解）总开关",
    "db_profile_in_sql_prompt": "是否把表概览注入 SQL 生成提示词",
    "db_profile_max_chars": "表概览注入 SQL 提示词的长度上限（字符）",
    # ── 查询与执行 › 执行与防护 ──
    "allow_execution": "是否允许真正执行 SQL（关 = 只生成不执行）",
    "sql_timeout": "单条 SQL 执行超时（秒）",
    "max_result_rows": "单次查询最大返回行数",
    "query_cost_guard_enabled": "查询成本防护总开关（执行前 EXPLAIN 判全表扫描）",
    "query_cost_guard_max_scan_rows": "估算扫描行数达到该值才可能拦截",
    "query_cost_guard_explain_timeout_ms": "EXPLAIN 自身超时（毫秒）",
    "query_cost_guard_whitelist": "永不拦截的表（逗号分隔，可写 db.table）",
    "sql_fix_timeout": "SQL 修复单次 LLM 超时（秒）",
    "sql_fix_enabled": "校验失败后是否允许 LLM 修复（关 = 只做规则表名修复；⛔ 这不是熔断）",
    "sql_fix_max_retries": "单次请求最多几轮 LLM 修复（1 = 历史行为；0 等价于关）",
    "nl2sql_breaker_enabled": "查询链路熔断总开关（连续失败后自动短路，⛔ 不是自修复开关）",
    "nl2sql_breaker_failures": "模型/执行各自连续几次失败后熔断",
    "nl2sql_breaker_cooldown": "熔断冷却秒数，到期后半开只放一个试探",
    # ── 查询与执行 › 研判图谱 ──
    # 读点：`api/routes_entity_graph.py` 每次请求现读 ⇒ 热生效。
    "entity_graph_default_depth": "研判图谱：请求未指定跳数时用几跳（成本与圈层大小的默认档）",
    "entity_graph_max_depth": "研判图谱：平台允许的最大跳数（请求体超限会被夹到这个值）",
    "entity_graph_default_steps": "研判图谱：请求未指定步数时用几步（一步 = 一次模型生成 + 一次 SQL）",
    "entity_graph_max_steps": "研判图谱：平台允许的最大步数（硬上限，防长时间取数）",
    "entity_graph_top_k": "研判图谱：条件聚合后最多展开几个证据最强的对象（只进提示词，不截断统计）",
    "entity_graph_max_custom_edges": "研判图谱：单次查询最多画几条自定义关系（标准关系不占这个额度）",
    "entity_graph_max_parallel_steps": "研判图谱：一批最多几步互不依赖的取数（0=关闭并逐步取数；默认 5；上限 20，20 是压测上限不是建议默认）",
    "entity_graph_pack": "研判图谱：默认领域包（决定节点类型/关系词表与体检表清单；内置 public-security 公安、finance 金融；空间可在租户配置里覆盖）",
    "entity_graph_prompt_version": "研判图谱：提示词版本（灰度通道；每次请求现读；未知值回落 v1；当前只有 v1）",
    "entity_graph_labels": "研判图谱：节点标签开关（按领域包规则打「高频通话/资金归集」等标；关掉只是不判标签，研判照跑；缺键=开）",
    "entity_graph_merge_rules": "研判图谱：实体归一的判等规则（逗号分隔，可 id_card/phone/name_birth；空串=关；规则阈值由领域包声明，租户只能开关）",
    "entity_graph_similarity_max_cases": "全库串并挖掘：单次最多读多少起案件（超出=整块降级，不采样；默认 2000，覆盖当前演示库 1162 起）",
    "entity_graph_similarity_max_clusters": "全库串并挖掘：单次最多返回多少个候选簇（默认 100；0=不限；阈值已先筛过，这里只是返回体量旋钮）",
    "entity_graph_similarity_profile": "全库串并挖掘：相似度口径档位（v7=五槽位，默认，会丢弃文本权重；v6=旧八维，可显式回落；抽取覆盖不足或未标定时切 v7 会改变召回）",
    "entity_graph_similarity_escape": "全库串并挖掘：逃生通道（共享手机号/账户/卡/设备时豁免时间与空间，仍保留类型门；默认关；会改变候选簇，先测量再开）",
    "entity_graph_similarity_text_guard": "全库串并挖掘：v7 文本否决（正文相似度低于阈值时不生成边；默认开，缺文本不否决；阈值需标定）",
    "entity_graph_similarity_text_guard_min": "全库串并挖掘：文本否决的最低正文相似度（0~1，默认 0.55；越低越宽松，需按真实案对扫）",
    "entity_graph_similarity_cluster_narrative": "全库串并挖掘：簇级模型说明（聚完簇后对每个簇调模型写 150~300 字理由；默认开；失败回退规则文案）",
    "entity_graph_similarity_cluster_narrative_max_clusters": "全库串并挖掘：簇级模型说明单次最多处理多少个簇（超出=整批不写，回退规则文案；默认 100）",
    "entity_graph_similarity_cluster_narrative_concurrency": "全库串并挖掘：簇级模型说明并发数（1~10，默认 5；每簇一次模型调用）",
    "entity_graph_similarity_fallback": "全库串并挖掘：S4 兜底维（只对 eps 附近的边调 LLM 精判；same 抬分、different 删边、失败保留原分；默认开）",
    "entity_graph_similarity_fallback_margin": "全库串并挖掘：兜底精判的 eps 邻域宽度（默认 0.05；只判 score 在 eps±该值内的边）",
    "entity_graph_similarity_fallback_weight": "全库串并挖掘：兜底 same 的抬分权重（0~0.30，默认 0.10；按 1-score 抬分并保证过 eps）",
    "entity_graph_similarity_fallback_max_pairs": "全库串并挖掘：单次最多精判多少条边（默认 100；只取离 eps 最近的边）",
    "entity_graph_similarity_fallback_concurrency": "全库串并挖掘：兜底精判并发数（1~10，默认 5）",
    "entity_graph_similarity_cohesion_gate": "全库串并挖掘：簇凝聚闸门（off=只保留字段；mark=标「需复核」默认；drop=直接剔除低凝聚/长链簇；标定前别开 drop）",
    "entity_graph_similarity_max_pairs_per_case": "全库串并挖掘：每案保留多少条最强候选边（默认 5，0=不限；调小省时但可能截掉真同伙，需真实案对标定）",
    "entity_graph_similarity_text_policy": "全库串并挖掘：文本来源策略（auto=按包声明兜底；require_report=所有案件必须有报案正文，否则本次拒绝，避免用类型模板/受害人描述凑文本）",
    "entity_graph_similarity_summary": "全库串并挖掘：警情概要模型兜底（off=只用规则抽句；auto=规则概要不足 60 字/缺事实/长文无句读时才调模型；always=每案都调）",
    "entity_graph_similarity_summary_max_cases": "全库串并挖掘：概要模型兜底单次最多处理多少起（超出只处理前 N 起并如实回报）",
    "entity_graph_similarity_summary_concurrency": "全库串并挖掘：概要模型兜底并发（1~20，默认 5）",
    "entity_graph_similarity_implicit": "全库串并挖掘：隐性特征抽取开关（用模型抽案由/渠道/工具等字段装不下的特征；与动作抽取同时开启时合并为一次模型调用；默认开；空间可在租户配置里覆盖）",
    "entity_graph_similarity_implicit_max_cases": "全库串并挖掘：隐性特征单次最多抽多少起案件（案件数超出=本次不抽、0 次调用；0=不限；默认 2000，每案一次模型调用，注意成本）",
    "entity_graph_similarity_implicit_concurrency": "全库串并挖掘：隐性特征同时在途的模型调用数（1~20，默认 5；每案一次调用，注意供应商限流与成本）",
    "entity_graph_similarity_feature_cache_ttl": "全库串并挖掘：动作 / 隐性特征（含合并抽取）缓存 TTL 秒数（Redis 优先，默认 30 天；Redis 不可用时仅进程内 + 磁盘）",
    "entity_graph_similarity_action": "全库串并挖掘：动作指纹抽取开关（用模型抽「交解冻费→交保证金」这类有序动作，作为独立 action 维；默认开；空间可在租户配置里覆盖）",
    "entity_graph_similarity_action_max_cases": "全库串并挖掘：动作指纹单次最多抽多少起案件（案件数超出=本次不抽、0 次调用；0=不限；默认 2000；全量调用耗时/成本较高）",
    "entity_graph_similarity_action_concurrency": "全库串并挖掘：动作指纹同时在途的模型调用数（1~20；默认 5；20 是压测上限，会直接并发打模型，注意供应商限流）",
    "investigation_control_evaluate_interval_seconds": "重点人员布控定时评估间隔（秒；0=关闭；默认 3600。只读人员索引并写命中，不下发外部系统）",
    "entity_graph_case_knowledge": "研判图谱：案例知识开关（确认并案后生成待审草稿，人工审核入库后可被检索；默认关；关闭态⛔ 不建草稿、检索端点 404；空间可在租户配置里覆盖）",
    # ── 查询与执行 › 研判图谱 › 运行台账（E8）──
    # 读点：`utils/entity_graph_run_store`（每次写入现读）⇒ 热生效。
    "entity_graph_runs_enabled": "研判图谱：运行台账开关（每次跑完记一条统计+步骤摘要；结果图仍不落库；缺键=开）",
    "entity_graph_run_keep_sql": "研判图谱：台账步骤摘要是否落 SQL 原文（默认关：台账受众比请求方广，SQL 含业务表名与常量）",
    "entity_graph_run_retention_days": "研判图谱：运行台账保留天数（0=不清理；写入时顺手清本空间过期行）",
    # ── 查询与执行 › 研判图谱 › 预警流 ──
    # 读点：`utils/inv_alert_store` / `utils/inv_probe_store`（每次写入现读）⇒ 热生效。
    "entity_graph_alert_retention_days": "研判预警流：预警保留天数（按最后命中时间算；0=不清理）",
    "entity_graph_alert_hit_retention_days": "研判预警流：触发明细（inv_alert_hits）保留天数（0=不清理；每个预警另限最近 50 条）",
    "entity_graph_ds_probe_retention_days": "研判数据源：探测流水（inv_ds_probes）保留天数（0=不清理；供 24h 可用率）",
    # ── 数据采集 › 抓取与限额 ──
    "crawl_allow_internal_targets": "允许采集指向内网 / 环回地址（默认拦截，SSRF 防护）",
    "crawl_domain_blacklist": "全局域名黑名单（逗号分隔，支持 *. 前缀；空=不启用）",
    "crawl_quota_daily_pages": "每租户每日抓取页数配额；0=不限",
    "crawl_whole_site_max_pages": "整站递归默认最大页数（源级可覆盖）",
    "crawl_whole_site_max_depth": "整站递归默认最大深度（源级可覆盖）",
    "crawl_whole_site_min_content_len": "整站递归默认最小正文长度（低于视为空页）",
    "crawl_fetch_limit_default": "list_page / sitemap 单轮默认抓取条数",
    "crawl_fetch_limit_ceiling": "单轮抓取条数可配上限（硬顶）",
    "crawl_list_pages_default": "单轮默认最多抓取的列表页数",
    "crawl_list_pages_ceiling": "单轮列表页数可配上限（硬顶）",
    "crawl_rate_per_min_default": "默认抓取限速（次 / 分钟）；0=不限速",
    "crawl_concurrency": "单源内抓取并发上限；0/1=串行",
    "crawl_auto_check_timeout_seconds": "提交审核时自动合规检查的整体超时（秒）",
    "crawl_continuous_schedule": "定时源复用同一条常驻任务行（关=每轮新建任务行）",
    "crawl_stale_run_hours": "running 行超过多少小时视为进程崩溃残留",
    # ── 数据采集 › 附件与清理 ──
    "crawl_snapshot_ttl_days": "版本快照保留天数；0=永久保留",
    "crawl_tasks_ttl_days": "任务台账 / 轮次 / 去重基线保留天数；0=关闭清理",
    "crawl_export_ttl_days": "导出文件产物保留天数；0=关闭清理",
    "crawl_export_dir": "导出产物根目录；空 = data/{tenant}/crawl_export",
    "crawl_attachment_max_mb": "单个附件大小上限（MB）；0=不允许下载附件",
    "crawl_attachment_ocr": "PDF 无文字层时是否转 OCR（较慢且可能 OOM）",
    "crawl_attach_dir": "附件原件落盘根目录；空 = data/{tenant}/crawl_attach",
    "crawl_attach_ttl_days": "附件原件保留天数；0=关闭清理",
    "crawl_drop_table_on_source_delete": "删除采集源时是否连带 DROP 其落库目标表（破坏性，默认关）",
    # ── 数据采集 › 联动 ──
    "crawl_handoff_ttl_days": "采集→提取联动回执保留天数；0=关闭清理",
    "crawl_handoff_min_batch": "联动合批条数：攒够这么多条就触发",
    "crawl_handoff_min_wait_seconds": "联动合批最长等待秒数（最老一条等满即触发）",
    "crawl_handoff_claim_ttl_minutes": "联动回执认领租约（分钟），超时视为崩溃残留收回",
    # ── 智能调度 › 运行预算 ──
    "agent_model": "智能调度编排模型；空 = 回落 sql_gen_model",
    "agent_max_iters": "单次任务最大轮次（跨恢复累计，平台默认值）",
    "agent_use_ontology": "智能调度查数时启用本体增强（表加权/补表 + 关联键提醒；默认开）",
    "agent_catalog_brief": "工具目录只列名字、不抄描述（省前缀 token）",
    "agent_total_timeout": "单次执行体墙钟预算（秒，每次恢复重开）",
    "agent_context_turns": "带最近几轮「问句 + 答案」进上下文",
    "agent_context_answer_max": "每条历史答案进上下文的字符上限",
    "agent_context_input_max": "单次模型调用输入 token 上限（0 不是关闭）",
    "agent_paused_max_days": "在途任务超过多少天未恢复扫成 failed（不删数据）",
    "max_concurrent_tasks": "全局最大并发任务数；0=不限",
    "max_concurrent_tasks_per_user": "单用户最大并发任务数；0=不限",
    # ── 智能调度 › 工具与超时 ──
    "agent_tool_sql_timeout": "sql_query 工具超时（秒，含修复重试叠加）",
    "agent_tool_kb_timeout": "kb_search 工具超时（秒）",
    "agent_tool_schema_timeout": "schema_describe / schema_preview 读超时（秒）",
    "agent_tool_output_max": "单个工具结果进后续上下文的字符上限",
    "agent_tool_loopback_timeout": "回环工具内层读超时（秒）",
    "agent_tool_loopback_outer_timeout": "回环工具外层超时（秒，必须大于内层）",
    "agent_tool_schema_index_timeout": "schema_reindex 内层读超时（秒，大库首次可能很慢）",
    "agent_tool_schema_index_outer_timeout": "schema_reindex 外层超时（秒，必须大于内层）",
    "agent_tool_report_timeout": "report_generate 外层超时（秒，一次要取多个槽位）",
    "agent_tool_entity_graph_timeout": (
        "entity_graph（对话里出研判图）外层超时（秒，须大于研判自身预算；"
        "与默认步数是同一个预算的两半）"),
    "agent_sandbox_socket": "代码沙箱的 unix socket 路径（须与 compose 命名卷一致）",
    "agent_sandbox_queue_wait": "沙箱排队最多等几秒，等满即回「沙箱忙」",
    "agent_sandbox_max_waiters": "沙箱同时排队人数上限；0=只按等待时长兜底",
    "agent_sandbox_default_timeout": "run_python 的默认超时（秒，硬上限 10）",
    "agent_run_python_daily_limit": "每个空间每天最多执行几次 run_python（按本地日期切日）",
    "agent_tool_run_python_timeout": "run_python 外层超时（秒，须盖住排队+执行+读余量）",
    "agent_notify_daily_limit": (
        "每个空间每天最多成功推送到几人（按本地日期切日；一次多收件人按人数计）"),
    "agent_tool_notify_timeout": (
        "send_notification 外层超时（秒，须盖住最多 10 人的逐个发送）"),
    "agent_subagent_daily_limit": "每个空间每天最多派几次子智能体（按本地日期切日）",
    "agent_subagent_max_iters": (
        "子智能体最多跑几轮（工具调用轮次；轮次用尽会再要一轮「只写结论」的收口）"),
    "agent_subagent_max_seconds": (
        "子智能体的探索预算（秒）—— 须与轮次成对调；到点会再补一轮「只写结论」的收口"),
    "agent_tool_run_subagent_timeout": (
        "run_subagent 外层超时（秒，须大于自身预算 + 收口轮约 25 秒）"),
    "agent_subagent_max_parallel": (
        "一次最多并发派几个子智能体（同时是单次调用的任务数上限；1~8）"),
    "agent_tool_run_subagents_timeout": (
        "run_subagents 整批外层超时（秒，等于单个子运行的最坏耗时，⛔ 不乘并发数）"),
    "agent_report_narrative_tools": (
        "报告叙述阶段是否允许模型按需检索知识库（只查制度/流程/背景，"
        "⛔ 不取数；本空间可用 tenants.config 的同名键覆盖）"),
    "agent_chart_render_timeout": "单张数据图表的渲染超时（秒）；超时该图降级为源码块",
    "agent_chart_render_total_budget": (
        "一次导出里所有图表的渲染总预算（秒）；单图还受剩余预算封顶"),
    "agent_report_narrative_timeout": (
        "报告叙述单次模型调用的超时（秒）；两遍式每章各受一次"),
    "agent_report_narrative_enrich_seconds": (
        "叙述前知识库检索的时限（秒，从叙述预算里切一块，⛔ 不额外加时间）"),
    "agent_report_narrative_enrich_rounds": (
        "叙述前知识库检索的最多往返轮数（不含最后那次收口调用）"),
    "agent_report_planner_timeout": (
        "自由规划（不用模板出报告）那一次模型调用的超时（秒）"),
    "agent_tool_mcp_timeout": "单个外部 MCP 工具超时（秒）",
    "agent_tool_retry_max": "工具失败后最多再试几次（默认 1）",
    "agent_tool_trip_after": "同一工具本次任务累计失败几次就摘掉",
    # ── 智能调度 › 保留 ──
    "agent_retention_days": "已终局任务的落库保留天数；0=关闭清理",
    "agent_retention_interval_seconds": "清理循环日闸间隔（秒，下限 1 小时）",
    "agent_retention_enabled": "智能调度数据清理总开关",
    # ── 智能调度 › 任务与心跳 ──
    "agent_task_poll_ms": "执行体查控制信号的间隔（毫秒）",
    "agent_task_heartbeat_s": "执行体写心跳的间隔（秒）",
    "agent_task_stranded_grace": "对账宽限 = 心跳间隔 × 本值（几个周期没心跳才收敛）",
    "agent_awaiter_poll_s": "等待外部事件任务的扫描间隔（秒）",
    "agent_await_deadline_s": "等待外部事件的兜底截止（秒，到点无条件唤醒）",
    "agent_presence_window_s": "多久内看过任务算「用户在场」（秒，决定是否推通知）",
    "agent_loopback_token_ttl": "回环内部窄令牌有效期（秒）",
    "agent_face_trip_after": "累计几个工具被摘掉后本次任务不再提供工具",
    # ── 外部 MCP › 熔断与限额 ──
    "mcp_ext_output_max_bytes": "外部工具出站响应累计字节上限",
    "mcp_ext_description_max": "单条外部工具说明的字符上限（超长截断）",
    "mcp_ext_breaker_failures": "连续几次暂时性故障后熔断该外部服务",
    "mcp_ext_breaker_cooldown": "熔断冷却秒数，到期后半开试探",
    "mcp_ext_metrics_enabled": "外部 MCP 指标采集总开关",
    # ── 外部 MCP › 连接与超时 ──
    "mcp_ext_discovery_ttl": "工具发现缓存 TTL（秒，服务端未给时使用）",
    "mcp_ext_connect_timeout": "外部 MCP 建连超时（秒）",
    "mcp_ext_read_timeout": "外部 MCP 单次读超时（秒）",
    "mcp_ext_prewarm": "启动时后台预热工具发现缓存（关=重启后第一问少挂外部工具）",
    # ── 外部 MCP › 并发与配额 ──
    "mcp_ext_bulkhead_global": "全部外部工具同时在途上限（每副本）；0=不限",
    "mcp_ext_bulkhead_per_tenant": "单空间同时在途上限；0=不限",
    "mcp_ext_bulkhead_wait_timeout": "拿不到并发名额时排队秒数；0=立即拒绝",
    "mcp_ext_quota_daily_calls": "每空间每日外部工具调用上限；0=无限",
    "mcp_ext_quota_per_server_calls": "单个外部服务每日调用上限；0=无限",
    "mcp_ext_quota_warn_pct": "每日配额用量预警线（%）",
    # ── 外部 MCP › stdio 进程 ──
    "mcp_ext_stdio_enabled": "允许以 stdio 方式启动外部 MCP 服务（子进程）",
    "mcp_ext_stdio_commands": "允许启动的解释器白名单（逗号分隔，留空=内置表）",
    "mcp_ext_stdio_env": "强加给 stdio 子进程的环境变量 JSON（整段替换，勿放凭据）",
    "mcp_ext_stdio_concurrency": "stdio 子进程全局在途上限（每个都很吃内存）；0=不限",
    # ── 数据采集 › 自动化 ──
    "crawl_extraction_link": "落库后自动注册数据源并触发 schema 索引（采集→查询闭环）",
    "crawl_auto_approve": "合规检查通过后免人工审批直接通过（关=走完整审批流）",
    # ── 数据采集 › 反爬与重试 ──
    "crawl_retry_max_retries": "定时运行失败后的全局重试上限；0=不重试",
    "crawl_retry_base_seconds": "首次重试退避秒数（之后按 2^n 指数增长）",
    "crawl_retry_cap_seconds": "重试退避上限（秒）",
    "crawl_anticrawl_enabled": "反爬自适应总开关（连续 403/429 自动暂停源）",
    "crawl_anticrawl_pause_threshold": "连续多少次 403/429 触发暂停",
    "crawl_anticrawl_pause_seconds": "源暂停冷却时长（秒，到期自动恢复）",
    "crawl_anticrawl_backoff_seconds": "单次 403/429 后的固定退避秒数",
    # ── 数据采集 › 质量与巡检 ──
    "crawl_metrics_enabled": "采集指标采集总开关（关=全部降级 no-op）",
    "crawl_quality_min_text_len": "产出平均正文长度低于此值视为空壳；0=不判定",
    "crawl_quality_consecutive": "连续几次质量异常才触发告警",
    "crawl_quality_max_dedup_ratio": "内容 hash 去重率高于此值判为重复页",
    "crawl_quality_ratio_enabled": "启用 produced/fetched 比例口径",
    "crawl_quality_min_ratio": "比例口径下低于此值判为 ratio_low",
    "crawl_usage_patrol_interval_seconds": "配额 / 磁盘巡检间隔（秒）",
    "crawl_quota_warn_pct": "每日抓取配额用量预警线（%）",
    "crawl_disk_warn_pct": "磁盘使用率预警线（%）",
    "crawl_disk_dir": "磁盘检测路径；空 = 项目根目录",
    "crawl_patrol_channels": "预警发送渠道（逗号分隔）；空 = 不告警",
    # ── 查询与执行 › 指标与历史 ──
    "business_metrics_enabled": "NL2SQL 业务指标采集总开关",
    "business_metrics_rate_window_seconds": "派生比率指标的滑动窗口秒数",
    "sse_rows_cap": "SSE 流式响应最大行数",
    "stats_max_trend_days": "监控趋势最大天数",
    "stats_top_tables_limit": "热门表 Top N 条数",
    "history_max_entries": "查询历史最大保留条数（每租户）",
    # ── 智能提取 › 提取参数 ──
    "extraction_metrics_enabled": "智能提取指标采集总开关",
    "extraction_raw_response_limit": "提取结果保存的模型原始输出最大字符数；0=不截断",
    "extraction_tasks_ttl_days": "提取任务 / 结果台账保留天数；0=关闭清理",
    "extraction_auto_table_ttl_days": "自动结果表保留天数；0=关闭清理（只删自动表）",
    # ── 数据采集 › 渲染 ──
    "crawl_render_wait_default": "浏览器渲染取帧前等待 JS 数据落地的默认秒数",
    "crawl_preview_render_timeout_seconds": "试抓预览渲染模式单请求硬超时（秒）",
    # ── 服务与存储 › 路径与备份 ──
    "backup_enabled": "每日自动备份总开关",
    "backup_dir": "备份产物目录",
    "backup_keep_days": "备份保留天数",
    "backup_hour": "每日备份执行小时（0-23）",
    "server_dir_root": "server_dir 数据源允许读取的根目录；空 = 禁用该数据源",
    "upload_max_batch": "知识库上传单批最大文件数",
    # ── 安全与访问 › 限流与代理 ──
    "rate_limit_per_minute": "每 IP 每分钟请求上限；0=不限",
    "rate_limit_per_key_per_minute": "每 API Key 每分钟请求上限；0=不限",
    "rate_limit_trusted_proxies": "可信反向代理 IP（逗号分隔，决定是否采信 X-Forwarded-For）",
    "forwarded_allow_ips": "uvicorn 信任的反向代理 IP（逗号分隔，空=不信任 XFF）",
    "cors_origins": "CORS 允许来源（逗号分隔，* 仅开发用）",
    # ── 通知与巡检 › 巡检 ──
    "api_key_patrol_enabled": "API Key 空置巡检总开关（只告警、不吊销）",
    "api_key_patrol_interval_seconds": "API Key 空置巡检间隔（秒）",
    "api_key_patrol_channels": "空置告警发送渠道（逗号分隔）；空 = 不发",
    "datasource_heartbeat_enabled": "数据源心跳探活总开关",
    "datasource_heartbeat_interval_seconds": "数据源心跳间隔（秒，下限 300）",
    "cost_patrol_interval_seconds": "成本巡检间隔（秒）",
    "cost_patrol_log_interval_seconds": "成本日志打印间隔（秒）；0=每次打印",
    "cost_flush_interval_seconds": "成本记录批量刷盘间隔（秒）",
    # ── 服务与存储 › 日志与租户 ──
    "log_format": "日志格式：text 纯文本 / json 结构化",
    "tenants": "租户→数据库连接串的 JSON 映射；空 = 所有租户共用默认库",
    # ── 通知与巡检 › 邮件通道 ──
    "smtp_host": "SMTP 服务器地址",
    "smtp_port": "SMTP 端口（587=STARTTLS）",
    "smtp_username": "SMTP 登录用户名",
    "smtp_password": "SMTP 登录密码（不回显；邮件配置页里的值优先）",
    "smtp_from_addr": "发件人地址",
    # ── 安全与访问 › 密钥 ──
    "email_encryption_key": "邮件配置密码的独立加密密钥（空=由 jwt_secret 派生）",
    "crawl_content_encryption_key": "采集落库正文加密的独立密钥（空=由 jwt_secret 派生）",
    "platform_secret_key": "平台配置密钥类字段的根钥（必须固定；缺钥只禁用密钥写面）",
    # ── 查询与执行 › 多轮上下文 ──
    "conversation_max_turns": "每个对话最大轮数",
    "conversation_context_turns": "LLM 上下文携带最近几轮",
    "conversation_context_enabled": "多轮上下文理解总开关（判别 + 改写）",
    "conversation_rewrite_min_len": "问题超过该长度且无代词时判为自包含、免 LLM 改写",
    # ── 服务与存储 › 数据保留 ──
    "audit_max_entries": "审计日志每租户最大条数",
    "audit_retention_days": "审计日志时间保留天数；0=关闭清理",
    "audit_retention_enabled": "审计日志清理总开关",
    "audit_retention_interval_seconds": "审计清理循环日闸间隔（秒）",
    # ── 安全与访问 › 认证与会话 ──
    "max_users_per_tenant": "每租户最大用户数",
    "invite_token_expire_hours": "邀请链接有效小时数",
    "max_login_attempts": "密码连续错误多少次后锁定账号",
    "login_lockout_minutes": "账号锁定分钟数",
    "jwt_secret": "JWT 签名密钥（换掉会让所有已登录会话失效）",
    "jwt_refresh_hours": "token 剩余不足该小时数时滑动续期",
    "test_auth_bypass": "测试认证旁路（仅测试环境设 1；生产必须空）",
    "auth_cookie_enabled": "登录响应是否写 httpOnly 会话 Cookie",
    "auth_cookie_name": "会话 Cookie 名称",
    "auth_cookie_secure": "Cookie 仅 HTTPS 传输（反代 TLS 部署应开）",
    "auth_cookie_samesite": "Cookie SameSite：lax / strict / none",
    "auth_cookie_max_age_hours": "会话 Cookie 有效小时数",
    # ── 安全与访问 › SSO ──
    "sso_enabled": "SSO / OIDC 单点登录总开关",
    "sso_provider": "SSO 类型：generic=标准 OIDC / feishu=飞书式",
    "sso_oidc_issuer": "OIDC Issuer（generic 模式必填）",
    "sso_client_id": "OIDC 客户端 ID",
    "sso_client_secret": "OIDC 客户端密钥（不回显）",
    "sso_redirect_uri": "OIDC 回调地址；空 = 按请求地址自动推导",
    "sso_scope": "OIDC 授权 scope",
    "sso_auto_create_user": "SSO 首登且账号不存在时自动建号",
    "sso_default_role": "自动建号的默认角色",
    "sso_default_tenant": "自动建号的默认租户",
    "sso_email_domain": "可选邮箱域名白名单（如 @company.com）",
    "sso_label": "登录页 SSO 按钮文案",
}

#: 例外：前缀规则猜错、但必须归到别处的字段。
_EXPLICIT_GROUP = {
    "crawl_content_encryption_key": "security",
    "email_encryption_key": "security",
    "platform_secret_key": "security",
    "max_concurrent_tasks": "agent",
    "max_concurrent_tasks_per_user": "agent",
    "cost_flush_interval_seconds": "patrol",
    "investigation_control_evaluate_interval_seconds": "patrol",
}


def _group_of(name: str) -> str | None:
    if name in _EXPLICIT_GROUP:
        return _EXPLICIT_GROUP[name]
    if name.startswith(("llm_", "openai_", "anthropic_", "ollama_", "sql_gen_")) \
            or name == "light_model":
        return "model"
    if name.startswith("agent_") or name == "max_concurrent_tasks" \
            or name == "max_concurrent_tasks_per_user":
        return "agent"
    if name.startswith("mcp_ext_"):
        return "mcp_ext"
    if name.startswith("crawl_") and name != "crawl_content_encryption_key":
        return "crawl"
    if name.startswith("extraction_"):
        return "extraction"
    if name.startswith(("embedding_", "chroma_", "reranker_", "asr_",
                        "db_profile_", "cache_")) \
            or name in {"fewshot_min_similarity", "schema_sample_rows",
                        "rerank_min_count", "doc_retrieval_enabled"}:
        return "retrieval"
    if name.startswith(("entity_graph_",)):
        # 🆕 研判图谱（实体关系检索）：与查询共用执行链路与防护，归「查询与执行」。
        return "query"
    if name.startswith(("sql_timeout", "query_cost_guard_", "conversation_",
                        "stats_", "business_metrics_", "nl2sql_breaker_")) \
            or name in {"allow_execution", "max_result_rows", "sql_fix_timeout",
                        "sql_fix_enabled", "sql_fix_max_retries",
    # 链路熔断：`api/nl2sql_breaker._cfg()` 每次现读（同 `mcp_ext/breaker.py`）
    "nl2sql_breaker_enabled", "nl2sql_breaker_failures", "nl2sql_breaker_cooldown",
                        "sse_rows_cap", "history_max_entries"}:
        return "query"
    if name.startswith(("rate_limit_", "jwt_", "auth_cookie_", "sso_")) \
            or name in {"forwarded_allow_ips", "cors_origins", "max_login_attempts",
                        "login_lockout_minutes", "test_auth_bypass",
                        "max_users_per_tenant", "invite_token_expire_hours",
                        "email_encryption_key", "crawl_content_encryption_key"}:
        return "security"
    if name.startswith(("smtp_", "api_key_patrol_", "datasource_heartbeat_",
                        "cost_patrol_")) or name == "cost_flush_interval_seconds":
        return "patrol"
    if name.startswith(("database_url", "meta_database_url", "api_", "mcp_",
                        "backup_", "audit_", "server_dir_root", "upload_",
                        "redis_")) or name in {"log_format", "tenants"}:
        return "service"
    return None


def _subgroup_of(group: str, name: str) -> str:
    if name.startswith("entity_graph_"):
        # 单开一张卡：这四档是一组（默认/上限 × 跳数/步数），拆开看会看不出耦合。
        return "研判图谱"
    if group == "model":
        return "模型接入" if name in {
            "llm_provider", "openai_api_key", "anthropic_api_key",
            "openai_base_url", "ollama_base_url", "llm_models",
            "llm_failover_cooldown",
        } else "生成参数"
    if group == "retrieval":
        return "向量与模型" if name.startswith(
            ("embedding_", "chroma_", "reranker_", "asr_")) else "检索与缓存"
    if group == "query":
        if name.startswith(("conversation_",)):
            return "多轮上下文"
        if name.startswith(("stats_", "business_metrics_")) \
                or name in {"history_max_entries", "sse_rows_cap"}:
            return "指标与历史"
        return "执行与防护"
    if group == "agent":
        if name == "agent_use_ontology" or name.startswith("agent_tool_"):
            return "工具与超时"
        if name.startswith(("agent_report_", "agent_chart_")):
            return "报告链"
        if name.startswith("agent_retention_"):
            return "保留"
        if name.startswith(("agent_task_", "agent_awaiter_", "agent_await_",
                            "agent_presence_", "agent_loopback_token_ttl",
                            "agent_face_trip_after")):
            return "任务与心跳"
        return "运行预算"
    if group == "mcp_ext":
        if name.startswith("mcp_ext_stdio_"):
            return "stdio 进程"
        if name.startswith("mcp_ext_bulkhead_") or name.startswith("mcp_ext_quota_"):
            return "并发与配额"
        if name.startswith("mcp_ext_breaker_") or name in {
            "mcp_ext_metrics_enabled", "mcp_ext_output_max_bytes",
            "mcp_ext_description_max",
        }:
            return "熔断与限额"
        return "连接与超时"
    if group == "crawl":
        if name.startswith("crawl_handoff"):
            return "联动"
        if name.startswith(("crawl_anticrawl", "crawl_retry")):
            return "反爬与重试"
        if name.startswith("crawl_quality") or name in {
            "crawl_usage_patrol_interval_seconds", "crawl_quota_warn_pct",
            "crawl_disk_warn_pct", "crawl_disk_dir", "crawl_patrol_channels",
            "crawl_metrics_enabled",
        }:
            return "质量与巡检"
        if name.startswith(("crawl_attachment", "crawl_attach", "crawl_tasks_ttl",
                            "crawl_export", "crawl_snapshot_ttl",
                            "crawl_drop_table")):
            return "附件与清理"
        if name.startswith(("crawl_render", "crawl_preview")):
            return "渲染"
        if name in {"crawl_extraction_link", "crawl_auto_approve"}:
            return "自动化"
        return "抓取与限额"
    if group == "extraction":
        return "提取参数"
    if group == "security":
        if name.startswith("sso_"):
            return "SSO"
        if name.startswith("rate_limit_") or name in {
            "forwarded_allow_ips", "cors_origins",
        }:
            return "限流与代理"
        if name in {"email_encryption_key", "crawl_content_encryption_key",
                    "platform_secret_key"}:
            return "密钥"
        return "认证与会话"
    if group == "patrol":
        return "邮件通道" if name.startswith("smtp_") else "巡检"
    if group == "service":
        if name.startswith("backup_") or name in {
            "server_dir_root", "upload_max_batch",
        }:
            return "路径与备份"
        if name.startswith("audit_"):
            return "数据保留"
        if name in {"log_format", "tenants"}:
            return "日志与租户"
        return "连接与地址"
    return ""


def _apply_of(name: str) -> Apply:
    """优先级：bootstrap > restart > rebuild > hot > unverified。"""
    if name in _BOOTSTRAP:
        return "bootstrap"
    if name in _RESTART:
        return "restart"
    if name in _REBUILD:
        return "rebuild"
    if name in _HOT:
        return "hot"
    return "unverified"


def _reason_of(name: str, apply: Apply, *, writable: bool) -> str:
    if apply == "bootstrap":
        return "启动期依赖它（端口 / 元库 / 根密钥），只能改 .env 并重启"
    if apply == "restart":
        return "进程启动时读一次，改完需重启"
    if apply == "rebuild":
        return "保存后会自动重建对应客户端 / 连接；已登记写后钩子的字段可直接保存"
    if apply == "unverified":
        return "尚未逐项确认读取时机，暂不开放修改（避免「界面说已生效、实际没有」）"
    if not writable:
        # 🔴 `hot` 只说明"改了立刻生效"，**不说明"这一页能改"**。两者不是一回事：
        # 剩下的这几位要么是平台常量（沙箱拓扑、进程数），要么改错会让功能
        # **静默不可用**（socket 路径改成别的 ⇒ 沙箱永远"未就绪"）。
        # 不写这一句的话，界面上是「一个值 + 热生效徽章 + 没有输入框 + 为什么不给改
        # 一个字都没有」—— 与本仓「为空必须给原因」的纪律冲突。
        return ("读点在调用时（改完确实立刻生效），但**本页未开放修改** —— "
                "这类字段是平台常量，或改错会让功能静默不可用；请按部署说明在 `.env` 里改")
    return ""


def build_registry(field_names) -> dict[str, SettingSpec]:
    """把 `Settings.model_fields` 的字段名映射成注册表。

    ⚠️ `field_names` 由调用方传入（测试传真实字段集），本模块**不 import settings** ——
    避免注册表被 `config.py` 反向依赖，也避免"导入顺序决定注册表内容"。
    """
    out: dict[str, SettingSpec] = {}
    for name in field_names:
        group = _group_of(name)
        if group is None:
            # 不进注册表 ⇒ 闸门 1 会红。⛔ 不要在这里兜底成某个板块。
            continue
        apply = _apply_of(name)
        out[name] = SettingSpec(
            name=name, group=group, subgroup=_subgroup_of(group, name),
            apply=apply, secret=name in _SECRET,
            desc=_DESC.get(name, ""),
            reason=_reason_of(name, apply, writable=name in _WRITABLE),
            writable=name in _WRITABLE,
            edit_at=_EDIT_AT.get(name, ""),
        )
    return out


def unknown_fields(field_names) -> list[str]:
    """没有被任何板块接住的字段（闸门 1 的报错明细）。"""
    return sorted(n for n in field_names if _group_of(n) is None)


# ══════════════════════════════════════════════════════════
#  视图（供 API / 前端）
# ══════════════════════════════════════════════════════════


def mask_value(spec: SettingSpec, value) -> tuple[str, bool]:
    """返回 `(展示值, 是否已设置)`。凭据类永不回明文。"""
    raw = _display(value)
    if spec.secret:
        return "", bool(raw)
    return raw, bool(raw)


def _display(value) -> str:
    import json

    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, ensure_ascii=False)
        except Exception:  # noqa: BLE001 —— 展示面不因一个值崩掉
            return str(value)
    return str(value)


def group_views(specs: dict[str, SettingSpec]) -> list[dict]:
    """按 `GROUPS` 顺序生成板块骨架（含子分组与计数）。

    子分组的顺序 = 字段在 `specs` 里的出现顺序（即 `Settings` 字段定义顺序），
    ⛔ 不排序：配置项按定义位置相邻比按字母排更好找。
    """
    buckets: dict[str, dict[str, list[SettingSpec]]] = {
        key: {} for key, _ in GROUPS
    }
    for spec in specs.values():
        buckets.setdefault(spec.group, {}).setdefault(spec.subgroup, []).append(spec)
    out = []
    for key, title in GROUPS:
        subs = buckets.get(key) or {}
        if not subs:
            continue
        out.append({
            "key": key,
            "title": title,
            "count": sum(len(v) for v in subs.values()),
            "subgroups": [{"title": t, "count": len(v)} for t, v in subs.items()],
        })
    return out
