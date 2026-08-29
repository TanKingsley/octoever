"""
集中配置管理 —— 从 .env / 环境变量读取，通过 pydantic-settings 校验。
"""

from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- LLM ----
    llm_provider: Literal["openai", "anthropic", "ollama"] = "openai"
    openai_api_key: str = "sk-your-api-key"
    anthropic_api_key: str = ""
    openai_base_url: str | None = "https://api.deepseek.com/v1"
    ollama_base_url: str = "http://localhost:11434"
    sql_gen_model: str = "deepseek-chat"
    sql_gen_mode: Literal["direct", "agent"] = "direct"
    sql_gen_candidates: int = 3        # 多候选并行生成数（wall-clock 不变，提升选对概率）
    light_model: str = "deepseek-v4-flash"
    llm_max_tokens: int = 8192         # 单次 LLM 输出上限。曾 2048：deepseek 思考(reasoning_content)会把预算全烧光，
                                       # 出现「输出 0 字符、只思考不写 SQL」→ 候选全空 → 前端报『查询未返回有效 SQL』。
                                       # 8192 给「思考 + 最终 SQL 答案」留足空间；输出超长场景由 prompt 约束而非硬截断。
    llm_max_retries: int = 2           # openai SDK 自动重试次数（0=关闭；重试会叠加服务端延迟）
    llm_reasoning_effort: str = "low"  # deepseek-v4-flash 思考档位：low/high/max=开启思考（供前端实时展示思考链），
                                       # none=关闭（最快）。注意 high 会对修复提示跑出 2 万+ token 的内部推理（实测 205s）
    # 多模型池（按优先级故障切换）：JSON 数组字符串，每项
    # {"key","name","provider","model","base_url","api_key","enabled","priority","tags"}。
    # provider 除 openai/anthropic/ollama（走 _build_llm）外，还支持 poweragent/dify/fastgpt——
    # 即「智能提取-模型配置」同步进来的定制业务平台（走 extraction.engine_providers 适配器），
    # 条目可带 agent_id/access_key/secret_key/sign_method/callback_url（poweragent）、
    # app_id/authorization（fastgpt）、authorization/dify_inputs（dify）等专属字段。
    # tags: 用途标签数组，含 "light" 表示该模型可用于轻量模型场景（洞察解读/追问/评分/自检等），
    # 轻量任务按池内 light 条目故障切换，池内无 light 条目或全部失败时回退 light_model 单模型。
    # 池为空时行为与单模型（llm_provider/openai_api_key/sql_gen_model）完全一致。
    llm_models: str = ""
    # 失败模型冷却秒数：某模型生成失败后冷却期内跳过，冷却结束自动恢复进轮询
    llm_failover_cooldown: int = 60

    # ---- 数据库 ----
    database_url: str = "sqlite:///./data/dev.db"

    # ---- 元数据数据库（OctoEver 自身存储） ----
    # 从环境变量 META_DATABASE_URL 读取，不再硬编码任何凭证
    meta_database_url: str = ""

    # ---- Embedding ----
    embedding_provider: Literal["local", "openai"] = "local"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"

    # ---- 向量库 ----
    chroma_persist_dir: str = "./data/chroma"
    chroma_server_host: str = ""     # 为空则用本地 PersistentClient
    chroma_server_port: int = 8000

    # ---- Reranker 服务 ----
    reranker_service_url: str = "http://localhost:8002"
    reranker_model_name: str = "BAAI/bge-reranker-base"
    reranker_local_dir: str = "data/models/bge-reranker-base"

    # ---- API ----
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # ---- 语义缓存 ----
    cache_enabled: bool = True
    doc_retrieval_enabled: bool = True  # 管线是否整合文档检索
    cache_similarity_threshold: float = 0.08

    # ---- Schema 检索 ----
    schema_sample_rows: int = 2         # 每表样例行数（0=不带样例，schema prompt 更小）
    rerank_min_count: int = 6           # 检索候选数 ≥ 该值才启用 HTTP 精排（小候选集直接余弦排序，省延迟）

    # ---- 数据库表概览（全库中文理解，指纹缓存）----
    db_profile_enabled: bool = True         # 总开关
    db_profile_in_sql_prompt: bool = True   # 是否注入 SQL 生成 schema 提示词（meta 问答不受此控）
    db_profile_max_chars: int = 1500        # SQL 生成注入长度上限（控制 token 成本；meta 问答不限）

    # ---- 安全 ----
    allow_execution: bool = True
    sql_timeout: int = 30
    max_result_rows: int = 1000

    # 采集源 SSRF 防护：True=放行指向内网/环回/保留网段的采集目标（自托管合法内网采集等场景）。
    # 默认 False=拦截（crawl/security.py，routes 新建/修改目标时校验）。已有内网测试源不受影响。
    crawl_allow_internal_targets: bool = False

    # 版本快照 TTL（天）：超期快照由爬虫调度器每日自动清理。0=关闭清理（永久保留）。
    crawl_snapshot_ttl_days: int = 30

    # 全局域名黑名单（逗号分隔）：这些域名的采集目标在任何源里都会被拒绝——
    # 新建/修改源 400，合规检查拒绝，运行期动态发现的 URL 也被引擎跳过（防列表页外链到黑名单域）。
    # 空=不启用。条目支持 *.xxx 前缀 / www. / 大小写归一化，子域同判（example.com 封 example.com 与 sub.example.com）。
    crawl_domain_blacklist: str = ""

    # 租户级每日抓取配额（页数）：当天（本地自然日）crawl_runs.fetched 之和达到该值后，
    # 新运行被拒绝（手动 429 / 调度跳过）、进行中的运行在预算内优雅停止。
    # 0=每日无限（默认，行为零变化）。
    crawl_quota_daily_pages: int = 0

    # 整站递归（whole_site）安全上限默认值：源级 crawl 配置缺省时的兜底。
    # 前端表单开关可逐源覆盖，引擎侧仍钳制到硬顶（max_depth≤8、max_pages≤2000、min_content_len≥1）。
    crawl_whole_site_max_pages: int = 500
    crawl_whole_site_max_depth: int = 4
    crawl_whole_site_min_content_len: int = 300

    # 爬虫 → 抽取引擎联动开关：True=落库后自动注册数据源 + 触发 schema 索引
    # （闭环接线，爬虫落库表可被 NL2SQL 立即查询）；
    # False=爬虫板块完全独立自洽（默认），落库仅写目标库，不自动注册/索引——
    # 需查询时手动把目标库配为数据源或由后续闭环接线补齐。
    crawl_extraction_link: bool = False

    # server_dir 数据源允许读取的根目录（为空则禁用该数据源，防止任意文件读取）
    server_dir_root: str = ""

    # API 鉴权（为空则不启用）
    api_key: str = ""
    # 速率限制：每分钟每 IP 最大请求数（0=不限，默认 120）
    rate_limit_per_minute: int = 120
    # 可信反向代理 IP（逗号分隔）。仅当直连对端是这些 IP 时才采信 X-Forwarded-For。
    # 反向代理（Nginx/Docker 网桥）部署时应配置，否则所有客户端会塌缩为代理 IP。
    rate_limit_trusted_proxies: str = ""
    # uvicorn 反向代理信任（逗号分隔的代理 IP）。为空则完全不信任 X-Forwarded-*，
    # request.client 保持真实对端 IP，客户端伪造 XFF 无法绕过限流（推荐默认）。
    # 经 Nginx 等反代部署时填代理 IP（如 172.17.0.1），才能生成正确的 https 链接、
    # 并按真实客户端 IP 限流。应与 rate_limit_trusted_proxies 保持一致。
    forwarded_allow_ips: str = ""
    # CORS 允许来源：逗号分隔，如 "https://example.com,http://localhost:8000"。* 表示全部（仅开发）
    cors_origins: str = "http://localhost:8000,http://localhost:5173"
    # 日志格式：text=纯文本（默认）| json=结构化 JSON
    log_format: str = "text"

    # ---- 全局通知配置 ----
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_addr: str = ""

    # ---- 成本巡检 ----
    cost_patrol_interval_seconds: int = 120      # 巡检间隔（秒）
    cost_patrol_log_interval_seconds: int = 3600 # 日志打印间隔（秒），0=每次打印

    # ---- 调度 ----
    max_concurrent_tasks: int = 3           # 全局最大并发任务数（0=不限）
    max_concurrent_tasks_per_user: int = 0  # 单用户最大并发任务数（0=不限）

    # ---- 限制与阈值 ----
    sql_fix_timeout: float = 45.0       # 单次 LLM 修复超时上限（s），超时放弃修复明确报错，避免"看似卡死"的静默等待
    upload_max_batch: int = 20          # 知识库上传单批最大文件数（文件/文件夹模式共用，.env UPLOAD_MAX_BATCH）
    sse_rows_cap: int = 500             # SSE 流式响应行数截断
    extraction_raw_response_limit: int = 5000  # 智能提取结果保存的模型原始输出最大字符数；空或 0 = 不截断（.env EXTRACTION_RAW_RESPONSE_LIMIT）

    @field_validator("extraction_raw_response_limit", mode="before")
    @classmethod
    def _raw_limit_empty_means_unlimited(cls, v):
        # 留空（EXTRACTION_RAW_RESPONSE_LIMIT=）视为不截断，0 同样不截断
        if isinstance(v, str) and v.strip() == "":
            return 0
        return v
    stats_max_trend_days: int = 90      # 监控趋势最大天数
    stats_top_tables_limit: int = 50    # 热门表 Top N
    history_max_entries: int = 500      # 查询历史最大条数
    conversation_max_turns: int = 100   # 每对话最大轮数
    conversation_context_turns: int = 5 # LLM 上下文最近轮数
    conversation_context_enabled: bool = True  # 多轮上下文理解总开关（判别+改写）
    conversation_rewrite_min_len: int = 40     # 超过此长度且无代词标记 → 判自包含，免 LLM
    audit_max_entries: int = 5000       # 审计日志最大条数

    # ---- 成员管理 ----
    max_users_per_tenant: int = 50       # 每租户最大用户数
    invite_token_expire_hours: int = 24  # 邀请链接有效时长

    # ---- 安全 ----
    max_login_attempts: int = 10         # 密码错误次数上限（达到后锁定，可走邮箱重置）
    login_lockout_minutes: int = 15      # 锁定时间（分钟）

    # ---- 多租户 ----
    jwt_secret: str = "octoever-dev-secret-change-in-production"
    jwt_refresh_hours: int = 6  # 滑动续期阈值：token 剩余 <6h 时随响应头 X-Refresh-Token 签发新 token，活跃会话不掉线
    # 测试认证旁路：仅测试环境显式设为 "1" 时生效（配合 jwt_secret="test-bypass"）
    test_auth_bypass: str = ""
    # 租户配置: {"tenant_a": {"database_url": "postgresql://..."}}
    # 为空则所有用户共享默认数据库
    tenants: str = ""

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parent.parent.parent


# 全局单例
settings = Settings()
