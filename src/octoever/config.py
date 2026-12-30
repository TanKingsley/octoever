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
    #: local=进程内 SentenceTransformer；openai=OpenAI 兼容 API；
    #: http=独立 embedding 侧车（src/octoever/embedding_service.py）。
    embedding_provider: Literal["local", "openai", "http"] = "local"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_service_url: str = "http://localhost:8004"

    # ---- 向量库 ----
    chroma_persist_dir: str = "./data/chroma"
    chroma_server_host: str = ""     # 为空则用本地 PersistentClient
    chroma_server_port: int = 8000

    # chroma 孤儿集合日扫（B5-A②）：True=后台每日扫一次，删除「确证孤儿」集合——数据源已删后
    # 残留的 table_schemas / sql_cache 等可重建缓存集合（schema 索引/语义缓存会按需重建，非用户数据）。
    # 带 embed 后缀的 KB 业务集合（business_docs，用户上传数据）不在清扫范围。默认开。
    chroma_orphan_sweep_enabled: bool = True

    # ---- Redis（试抓预览快照缓存等；不可用自动降级 no-op，见 utils/redis_client.py）----
    redis_url: str = "redis://127.0.0.1:6379/0"  # 空串 = 禁用缓存
    redis_snapshot_cache_ttl: int = 300          # 试抓预览「URL+规则」快照缓存秒数（与 PRD 5min 一致；P2 消费）

    # ---- Reranker 服务 ----
    reranker_service_url: str = "http://localhost:8002"
    reranker_model_name: str = "BAAI/bge-reranker-base"
    reranker_local_dir: str = "data/models/bge-reranker-base"

    # ---- ASR 服务（语音输入，src/octoever/asr_service.py）----
    # 独立侧车，形状照 reranker。⚠️ 端口 8002 已被 reranker 占用 ⇒ 这里用 8003。
    asr_service_url: str = "http://localhost:8003"
    asr_port: int = 8003
    # 模型类型决定走哪个 sherpa-onnx 工厂，见 asr_service.py 的 BUILDERS。
    # ⚠️ 只有 sense_voice 自带标点；paraformer / zipformer_ctc 是纯声学模型，无标点。
    asr_model_kind: str = "paraformer"
    asr_local_dir: str = "data/models/paraformer-zh-small"
    # 🔴 只是"上限"，不是保底：实测模型载入路径会自己改线程数，且运行时 setter **压不回来**
    #   ⇒ 真要钉死线程数得在**进程启动前**给 `OMP_NUM_THREADS`（见 asr_service.py §线程）。
    asr_num_threads: int = 4

    # ---- API ----
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # ---- MCP 服务端（③）----
    # DNS-rebinding 保护的 Host 白名单（逗号分隔）。🔴 **不是通配匹配**：SDK 只认
    # 精确串，或 `host:*` 这种端口通配；写 `*` 一个都匹配不上，结果是所有请求 421。
    # 默认只放行本机 —— 本仓的部署形态（nginx 在同机反代）下这足够；跨机反代要把
    # 真实域名**和**带端口的写法都列上，如 `mcp.example.com,mcp.example.com:*`。
    mcp_allowed_hosts: str = "127.0.0.1,localhost,127.0.0.1:8000,localhost:8000"

    # MCP 工具回环调用自己的基址。🔴 **不能复用 `api_host`** —— 那是**绑定地址**
    # （默认 `0.0.0.0`），不是可连接地址，拿它拼 URL 必然连不上。留空则用
    # `http://127.0.0.1:{api_port}`。
    mcp_loopback_base_url: str = ""

    # ---- 语义缓存 ----
    cache_enabled: bool = True
    doc_retrieval_enabled: bool = True  # 管线是否整合文档检索
    cache_similarity_threshold: float = 0.08

    # ---- Few-shot 语料 ----
    # 召回相似度下限（`1 - 余弦距离`）。低于它的示例**不进 prompt**。
    # 默认 0.5 与知识库检索的 `doc_store._DEFAULT_MIN_SCORE` 同档；`0` = 不过滤。
    # 🔴 这是**用户问答**召回闸门的一半（另一半是「只召非自动示例」，见
    # `FewShotRetriever.retrieve_prompt`）。被它挡空时 `retrieve()` 会留一条带数字的 warning。
    fewshot_min_similarity: float = 0.5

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

    # 🆕 P0-2 查询成本防护（`utils/query_cost_guard.py`）：执行前跑一次 EXPLAIN，
    # 只在**明显全表扫描**时拒绝 —— 判据是「计划里有全表扫描节点 ∧ 估算行数 ≥ 阈值
    # ∧ 查询里没有任何 WHERE/HAVING/LIMIT」，三者同时成立才拦（⛔ 不一刀切）。
    # 🔴 **EXPLAIN 失败一律放行并记日志**：拿不到计划不等于查询有问题，
    #    误杀正常的查询比漏拦一条贵得多（用户看到的是"查询用不了"）。
    # ⚠️ 默认开：关掉等于这个功能不存在，而默认关的防护功能通常永远不会被打开。
    query_cost_guard_enabled: bool = True
    # 估算扫描行数的门槛。默认 500 万：只拦"一看就是全量导出"的查询。
    query_cost_guard_max_scan_rows: int = 5_000_000
    # EXPLAIN 自身的超时（毫秒）—— 这条是**防护的防护**：计划生成也可能卡住。
    query_cost_guard_explain_timeout_ms: int = 2000
    # 永不拦截的表（逗号分隔，`users` 或 `db.users` 都认，大小写不敏感）。
    # 用途：小字典表 / 元数据表 —— 它们全表扫也不贵，但估算行数可能很大。
    query_cost_guard_whitelist: str = ""

    # 采集源 SSRF 防护：True=放行指向内网/环回/保留网段的采集目标（自托管合法内网采集等场景）。
    # 默认 False=拦截（crawl/security.py，routes 新建/修改目标时校验）。已有内网测试源不受影响。
    crawl_allow_internal_targets: bool = False

    # 版本快照 TTL（天）：超期快照由爬虫调度器每日自动清理。0=关闭清理（永久保留）。
    # 🔴 2026-10-22 由 7 天降到 2 天（用户拍板，单机存储紧张）。crawl_versions 是**每趟 run 一份
    # 完整行集副本**（不是差异），高频全量源按 7 天留能到 GB 级。代价：可回溯/可重放窗口缩到
    # 2~3 天（清理是每日一次，所以实际介于 2 天与 3 天之间）；要长回溯的部署请显式调回。
    crawl_snapshot_ttl_days: int = 2

    # 联动事件 TTL（天）：`crawl_handoffs` 是**回执**（不存正文，~200 字节/行），30 天足够复盘
    # 与重放；超期由爬虫调度器每日清理。0=关闭清理。
    # 🔴 只删**终局**行（done/failed/cancelled）；挂着的 pending/claimed 另按 2×TTL 当孤儿收走
    # —— 否则消费方被删后那些行会永远留着。
    crawl_handoff_ttl_days: int = 30

    # 联动合批窗口：消费侧（landing 提取任务）每 tick（60s）看一次待认领回执。
    # 🔴 **两个条件任一满足即触发**：攒够 `min_batch` 条，或最老一条已等满
    # `min_wait_seconds`。只按条数会让低频源的回执永远等不到（一天 2 条的源）。
    # 界面必须显示「已等 N 分钟（窗口 M 分钟）」—— 延迟不可见 = 用户以为坏了。
    crawl_handoff_min_batch: int = 20
    crawl_handoff_min_wait_seconds: int = 300
    # 认领租约：claimed 超过这么久还没收尾 ⇒ 当崩溃残留收回 pending（attempts 不清零）。
    # ⚠️ 必须明显大于一次单批提取的典型耗时；太小会让两批同时跑、重复写结果表。
    crawl_handoff_claim_ttl_minutes: int = 60

    # ---- 智能调度（agent，第 4 个模块）----
    # 编排用的模型。**刻意不从模型池里自动挑**：池里的 poweragent/dify/fastgpt 这类
    # 不保证支持 tool calling，自动挑中的表现是「从不调工具」—— 不报错、只是永远退化成
    # 普通对话，排障时极其难定位。要换模型请显式改这一项。
    agent_model: str = ""
    # 每轮全价（一次模型调用 + 它要的那批工具，见 `loop.py` 的 `for i in range(...)`）。
    # 🆕 2026-09-26：**4 → 5**。起因是一次实测触顶样本（4 轮 / 7 次工具 / 100.67s
    # 仍无结论）—— 4 这个数是按**三个内置工具**（sql + kb + 补充检索）估的，
    # 而工具目录已扩到回环档那一批（`sources_list` / `crawl_run` / `extraction_configs_list` …）
    # ⇒ 同一个问句要走的步子变多了，旧估值偏小。
    # 🆕 2026-09-28：**5 → 8**。起因是「采集跑完自动接着走提取」那条路轮次不够 ——
    # 🔴 轮次是**跨恢复累计**的（快照带回 `iters`，见 `loop.py` 的 `start_iter`，
    # ⛔ 每次唤醒**不是**全新预算）：一次「发起采集(1 轮) → 撞确认闸门 → 批准 →
    # 挂起等采集(又 1 轮) → 唤醒」之后只剩 3 轮，而醒来要走完「读数据 → 认模板名 →
    # 发起提取」正好吃满 3 轮、零余量（实测样本：21:32:46 那条唤醒只用了 1 轮就收尾）。
    # ⚠️ **与 `agent_total_timeout` 是耦合的**：加轮次 = 加最坏耗时。5 轮 × 那次实测的
    # ~25s/轮 ≈ 125s，仍在**当时那个 240s** 之内；但**一个吃满自己那一档的工具**（`schema_reindex`
    # 外层 150s）本来就能把整轮预算吃掉大半 ⇒ 再往上加轮次时必须同时复核那个预算，
    # 否则症状会从「触顶」变成「处理超时」（两个桶、两种处置方向）。
    # 🆕 **2026-10-02：这条耦合第一次有了可执行的判据** ——
    # `utils/agent_config_store.py::budget_mismatch`（空间管理员在左栏改这两个值时，
    # `PUT /agent/config` 拿**生效的那一对**去校验，不自洽 ⇒ 400 并给出算式）。
    # ⚠️ 下面那些算例仍然是**平台默认档**（`.env`）的复核：租户改的是**自己空间**的值，
    # 不改变平台默认这一对的自洽性，但**改平台默认时这一段照样要重算**
    # （判据里那个 `MIN_SECONDS_PER_ITER = 25s` 就是从这里那次实测取的）。
    # ✅ **5 → 8 这次的复核**：8 × 25s ≈ 200s，仍在 240s 内；而「某一轮里有个吃满
    # 自己预算的工具」那种形状**在 5 轮时就已经会撞 240s** ⇒ 抬高轮次**没有新增**
    # 「处理超时」这条失败模式，只是让正常任务更接近上限。
    # 🔴 **2026-09-28 同日，用户拍板把这个预算也抬了：240 → 300**（定义处那段写了理由）——
    # 也就是上面这条复核的结论**只维持了几分钟**。两次改动合起来的效果是：轮次的账
    # 与墙钟的账**同时放宽**，`触顶` 与 `处理超时` 两个桶的边界都往后挪了。
    # ⚠️ 但那条耦合本身没消失：**再往上一档（轮次或预算任一）必须重新算一遍**。
    # （前端不用跟着改：它的中止预算是**跟着本值算的**（+60s，见 `ChatView.vue` 的
    # `ABORT_SLACK_MS`）。⚠️ 唯一的例外是 `FALLBACK_ABORT_MS` —— 那是「读不到配置时」
    # 的兜底常量，**没有**跟着走，2026-09-28 已同步抬到 360s。）
    # ⚠️ 代价如实登记：最坏成本 = 15 次全价模型调用（每次重发 system + 工具 schema）。
    # 这是**有意**的花费：触顶的任务本来就是要加轮次的那一批。
    # ⚠️ 历史行不受影响：`AgentTurn.max_iters` 是**逐行落库**的 ⇒ 驾驶舱分桶不漂移。
    # 🆕 **2026-10-02：本值是「没配过的空间用多少」的默认值**（与 `agent_context_turns`
    # 同款：平台默认 3、空间可设 0~30）。空间管理员可在左栏「预算」组把自己空间设到
    # `agent_config_store.MAX_AGENT_ITERS`（= **30**）以内，**当场生效**。
    # ⛔ 但改**本行**仍然要重启（`settings` 是进程启动时读一次的）。
    #
    # 🆕 **2026-10-02 同日第二次抬档：8 → 15**（用户：「最多轮次改为最高 15」，随后
    # 又拍「最高 30、前端默认 15」⇒ 本默认值 = 15，可设上限 = 30）。
    # ✅ **耦合复核（当天，与上面那条 25s/轮的口径同源）**：
    #   · 默认这一对 15 × 25s = 375s ≤ **750s**（同日把 `agent_total_timeout` 由
    #     300 抬到 750；几小时后一度压到 600、**同日第四次又收回 750**）⇒ 自洽，
    #     留了 375s 余量给"某一轮里有个吃重工具"。
    #   · 上限那一对 **30 × 25s = 750s ≤ 预算上界 1200s** ⇒ 自洽，余量 450s。
    #     🔴 收上界到 900 那次曾让这条**恰好相等**（750 = 750，靠闭区间 `>=` 擦边放行）
    #     ⇒ 右端那一档形同虚设；同日第四次抬到 1200 就是要把这段余量还回来。
    #   · ⛔ 再往上抬轮次（或把 `MIN_SECONDS_PER_ITER` 调大）**必须重算这一段**，
    #     否则会出现"平台默认这一对不自洽、而没有任何闸门拦得住"的形状 ——
    #     `budget_mismatch` 只拦**写面**（租户改值那一下），⛔ 拦不住本文件里的默认值。
    # 🔴 **色档不再跟着走**：`MAX_AGENT_ITERS` 以前**等于** `agent.css` 的轮次色档数
    # （8 档，`.tp-round.rc0~rc7`）。2026-10-02 用户拍板**保持 8 档**、上限抬到 30
    # ⇒ 一条任务跑过 8 轮之后，左边条的**颜色会开始重复**（相邻两段仍必不同色，
    # 因为 8 ≥ 2）。理由：色相环上 30 等分相邻两色人眼分不出，扩档只是让判据变绿。
    # ⚠️ 那条判据（`test_轮次颜色档数_不少于轮次上限`）当天跟着改了口径，
    # 见它自己的 docstring —— ⛔ 别再把它当成"档数必须 ≥ 上限"。
    agent_max_iters: int = 15
    # 🆕 🔴 **agent 侧默认启用本体增强**（平台级参数，可在「平台配置 › 智能调度」热改）。
    # 只作用于 agent 的 `sql_query` 工具；手动问答仍由查询设置里的开关按次决定。
    # 读点：`agent/tools.py::_sql_query` **每次调用现读** ⇒ 平台配置改完即生效。
    agent_use_ontology: bool = True
    agent_tool_sql_timeout: float = 90.0  # sql_query：内含 sql_timeout(30) + sql_fix_timeout(45) 最坏叠加
    agent_tool_kb_timeout: float = 30.0   # kb_search：对齐 mcp/client.py 的 30s
    # 🆕 `schema_describe` / `schema_preview` 的读超时。🔴 **必须与 sql / kb 都分开**：
    # 这两个是**业务库元数据内省**，成本量级由库的大小决定 —— 首次
    # `get_all_tables_info()` 是 N+1 次内省（每表一次），几百张表的库上十几秒很正常；
    # 而之后走 5 分钟缓存就是毫秒级。用 KB 的 30s 会让大库**第一次问必失败**，
    # 而"第一次必失败、再问就好"是最难被当成 bug 报上来的症状之一。
    # ⚠️ 它**不**包含 `sql_query` 那种「生成 + 修复重试」的叠加（那是 sql 档独有的），
    # 所以不需要 90s；60s 是「大库首次内省跑得完」与「不把整轮预算吃光」之间的取值。
    agent_tool_schema_timeout: float = 60.0
    # 🆕 2026-10-06：`loop.py::_tool_catalog` 的**瘦身档** —— 目录块只列工具名、**不抄描述**。
    #
    # ## 为什么有这一档
    # 用户问「内置工具会不会默认把提示词塞进去、白占 token」。实测（`cl100k_base`，
    # 2026-10-06）：一次请求的**固定前缀 ≈ 9.7k token**，其中
    # `_tool_catalog` 的目录块 **3433**、19 个工具的 JSON schema **5793**、种子提示词 **500**。
    # 🔴 **而目录块里那 16 条描述，与同一次请求 schema 里发的是同一段文字** ——
    # 即约 **3.4k token 是纯重复**。目录块只列名之后 **128 token**（省 3305 —— ⚠️ 这里全是
    # `cl100k` 尺子；**请求实测是 2166**，见下面「默认已翻成 True」那节，⛔ 别把两把尺子混用）。
    #
    # ## 为什么这不是"随手删冗余"
    # 目录块**必须留着**：`_AGENT_SYS` 是可编辑、惰性种子化的客户资产，它逐条硬编码了
    # 三个内置工具的用法 ⇒ 新工具不写进目录，模型**基本不会用**（schema 发了也不用）。
    # 本档只砍**描述**，⛔ 不砍**名字**：语义在 schema 里一条不少，目录负责的是
    # 「这些工具存在」这件事本身。所以两档的**工具名集合必须逐个相等**（`tests/` 钉住）。
    #
    # ## 🔴 2026-10-06：**默认已翻成 True**（用户拍板「直接翻」）
    # 🔴 **两把尺子的数⛔ 别混用**（2026-10-06 复核发现）：`cl100k_base` 估目录块
    # **3433 → 128**（−3305）；而**请求实测**（deepseek 分词器，`prompt_tokens`）
    # 是 **7031 → 4865**，即 **−2166**。差 **1.53 倍，全在分词器上** —— 它对中文的
    # 压缩强于 cl100k（同批佐证：19 个工具块 cl100k 5782 → API 4510，比值 1.28，不是 1）。
    # ⇒ **对外该说 2166**；3305 只是 cl100k 尺子下的一种量法。
    # 用户侧对照：一条 `input=12352 / cached=9472` 的 agent 记录里，稳定前缀就是那 9472
    #（跨问不变 ⇒ 自动前缀缓存命中）。
    #
    # 🔴 **`False` 仍然是**回退档，且必须**一直能用** —— 显式传 `False` 要逐字节
    # 回吐加这一档之前的形状。翻回去的动作是「改这一行 → 重启」，⛔ 不是改代码逻辑。
    # 判据：`tests/test_agent_mcp_catalog.py::test_catalog_rollback_tier_keeps_descriptions`
    #（它守的就是"这一档随时退得回去"）。
    #
    # ✅ **模型行为已验（2026-10-06，`probe --catalog` 新档）** —— 同问句 / 同工具 /
    # **零历史**，只改目录块，样本 = 24 条真调过工具的轮次：
    #   · **工具调用率 91.7%(True) vs 95.8%(False)** —— 差的就 1 轮，且那两轮是同一个
    #     **2 字退化问句「看下」**（无主语）⇒ ⛔ 不是"描述没了就不调"的系统性退化；
    #   · **选型命中 58.3% vs 54.2%** —— 瘦身档**不劣**；
    #   · 24 轮里 **9 轮选型不同** ⇒ 这个块**确实**会影响模型行为，但**不是变差**。
    # ⇒ **无证据表明有害 ⇒ 维持 `True`。** ⚠️ n=24 · 零历史 · 单租户 ⇒ 只够看方向。
    # 复核命令：`scripts/probe-prompt-cache.py --catalog --tenant <t> --limit 24`。
    # ⚠️ 本值来自 `settings` ⇒ 改它要**重启**（无 `--reload`），不能在线 A/B。
    agent_catalog_brief: bool = True
    # 一整轮对话（= **一次执行体**，不是整个任务）的墙钟总预算。
    # 🔴 **每次恢复都重开**（`asyncio.timeout` 在 `run_agent` 里，一次恢复一次），
    # ⛔ 与 `agent_max_iters` 不同 —— 那个是**跨恢复累计**的（见上面那段）。
    # 🆕 2026-09-28：**240 → 300**。理由：上面 5 → 8 之后典型最坏值到了 ~200s，
    # 与 240s 之间只剩 40s 余量，而「某一轮里有个吃重工具」（`schema_reindex` 外层
    # 150s、`schema_index` 120s）本来就贴着上限 ⇒ 抬到 300 是给那种形状留余量，
    # 不是为了放宽「触顶」（那是轮次的账）。
    # ✅ 复核过、**没有外部约束**：`docs/deploy.md` 的 nginx 是 `proxy_read_timeout 3600s`
    #（SSE 要求），不会先掐；前端中止定时器**跟着本值算**（本值 + 60s 缓冲，
    # 见 `routes_agent.py` 下发 `total_timeout_s` 那段）⇒ 改这一处就够，不用改前端算式。
    # ⚠️ 代价：用户最坏多等 60s 才拿到那句体面的降级说明（超时是**降级**不是报错）。
    # 🆕 **2026-10-02：本值同样是「默认值」** —— 空间可在 `MIN/MAX_TOTAL_TIMEOUT_S`
    # （30~1200s）内覆盖，且**与轮次上限成对校验**（见上面那条）。
    # 🔴 租户改完，`GET /agent/config` 回吐的是**该空间生效值** ⇒ 工作台页脚那句
    # 「单轮最长 N 分钟」与客户端中止定时器都跟着走（两者本来就由同一个值推出）。
    #
    # 🆕 **2026-10-02 同日第二次抬档：300 → 750**（与 `agent_max_iters` 8 → 15 同批）。
    # ✅ **为什么是 750**：上面那条的算例要求"最高轮次 30 也撑得下" ⇒ 30 × 25s = 750。
    # **750 是那个下界本身**，不是留了余量的取值 —— 于是 (30, 750) 与 (15, 750) 都自洽，
    # 而"想跑满 30 轮"这件事**不需要再单独调预算**（少一个会静默踩到的坑）。
    # ✅ **复核过、仍然没有外部约束**：nginx `proxy_read_timeout 3600s`（SSE 要求）
    # 远在上方；前端中止定时器**跟着本值算**（750 + 60 = 810s < 3600s）。
    # 🔴 **但有一处例外必须同改**：`ChatView.vue` 的 `FALLBACK_ABORT_MS` ——
    # 那是"读不到配置时"的兜底常量，**不跟本值走**。2026-09-28 那次它从
    # 240+60 抬到了 360_000；同日第二次 810_000 → 第三次 660_000 → 🔄 **第四次回到
    # 810_000**（= 本值 750 + 60s）。⛔ 它永远 = **本值 + 60s**，本值一动它就要动。
    # ⚠️ 漏改的症状是**静默**的：兜底比真实预算更紧 ⇒ 该由服务端体面降级的那一轮，
    # 被客户端先掐成「已取消」，而后端还在算（白花钱）。这条注释就是它的哨兵。
    # ⚠️ 代价如实登记：用户最坏多等 9 分钟才拿到那句体面的降级说明
    #（超时是**降级**不是报错）；每轮成本不变，**能跑的时长**变长。
    #
    # 🔄 **2026-10-02 同日第三次（用户看过界面之后）：默认 750 → 600、上限 1800 → 900**
    # 起因=用户问「单轮从 30s 到 30 分钟是不是太长，撑得住吗」。先答**撑得住**
    #（实测过机制，不是推断）：SSE 无服务端截止（只在终止事件上 break）、nginx
    # `proxy_read_timeout 3600s` 在上方、心跳 30s 一推而残留判据是「90s 没心跳」
    #（**判据是心跳不是时长**，跑多久都不会被对账误杀）、执行体在后台 asyncio task
    # 里不占请求句柄、uvicorn 单进程无 worker timeout。
    # 🔴 这一段**至今有效**，是本值所有取值的依据，⛔ 别当过期注释删掉。
    #
    # 🔄🔴 **同日第四次（用户第二次看界面后拍板）：默认 600 → 750、上限 900 → 1200**
    #   · **上限为什么是 1200**：900 恰好 = 30 × 25 的典型天花板 ⇒ 滑块拉到最右端与
    #     停在中段，**实际能跑的时长没区别**（都受 30 轮限制），右端那一段是假的。
    #     1200 才给"连续命中慢工具"（同一轮内多个工具是**串行**的）这种形状留出余量。
    #   · **默认为什么收回 750**：第三次压到 600 时如实登记的代价（真把 ~10 轮花在慢
    #     工具上会以「整轮超时」而不是「轮次用尽」结束）**就此撤销**。750/1200 = 62.5%，
    #     仍不贴着上限坐 ⇒ 第三次那条「默认值不该贴上限」的理由照样满足，两头都对。
    #   · ⛔ **1800 不恢复**：它要每轮均值 60s 才够得到，仍是碰不到的安全阀。
    # 🔴 **三处同源，改一处要一起改**：本值、`MIN/MAX_TOTAL_TIMEOUT_S`（store）、
    # `api/schemas.py` 的 `ge/le`。✅ 上界仍然 ≥ `MAX_AGENT_ITERS × MIN_SECONDS_PER_ITER`
    #（1200 ≥ 30 × 25 = 750）⇒「把轮次拉到最高」这一档依然可达，耦合闸门不会锁死它。
    agent_total_timeout: float = 750.0
    agent_tool_output_max: int = 12000    # 单个工具结果进后续轮上下文的字符上限
    # 多轮上下文：把最近 N 轮的「问句 + 它自己的答案」原文拼进模型 messages。
    # 🔴 3 轮足够覆盖「那按这个口径再重算一次」「换成华东区」这类追问；
    #    调大会让**每次提问**的输入 token 随轮数线性涨（历史是成本）。
    agent_context_turns: int = 3
    # 每条历史答案的字符上限，超出截断并标注「…（答案过长已截断）」。
    # 🔴 不设上限的话，一次长答案（工具产出被合成后常有几千字）会连着后续每一轮复利。
    agent_context_answer_max: int = 1000
    # 🆕 批 9：**单次 run 内，一次模型调用最多允许发进去多少 token**（没配过的空间用这个默认值）。
    #
    # 🔴 它是「**输入上限**」，⛔ 不是"模型窗口" —— 有意不引入"窗口"这个概念：
    #    用户要理解的是"这次能发多少进去"；而"窗口 128k 减输出预留 8k 再乘 0.8"
    #    是一道**三道弯的算术**，配错一格就得到荒谬的结果（批 9 设计稿 §4.4）。
    #
    # ⚠️ **默认值怎么来的**：本仓默认 provider 是 OpenAI 兼容的 deepseek（64k 窗口）。
    #    输出要占额度（`llm_max_tokens` = 8192，且工具调用的参数也算输出）
    #    ⇒ 预留按 **1.5 × 8192 ≈ 12k** 计，64k − 12k ≈ 52k，**取 48000 再留一点余量**。
    #    ⚠️ 它不是"最优值"而是**保守值**：本闸门触发时模型会**真的丢信息**（§5.2 L1），
    #    宁可晚触发。真接 128k/1M 窗口的租户请自己在空间配置里调大。
    #
    # 🔴 **`0` ⛔ 不是"关闭"** —— 与本文件别处"0 表示不限"的惯例**相反**，
    #    理由与 `mcp_ext_description_max` 那条**逐字同形**（见下面那段）：
    #    这个口子一旦放开就是**静默的成本泄漏**（每轮把几十万 token 发出去、且没有任何红灯）。
    #    ⇒ 用它时必须**夹下限**（消费点与 `_cap_desc` 同款），"关掉"只能由**库里的 `None`**
    #    （= 这个空间没配过 ⇒ 回落本默认值）表达，⛔ 不许用 `0`。
    # ⚠️ 与 `agent_context_turns` 那条「`n <= 0` ⇒ `return []`」**不是**同一回事：
    #    那个 0 表示"不带历史"，**不带历史不会多花钱**。
    agent_context_input_max: int = 48000
    # 🆕 批 16：**已终局**任务的落库保留天数（`agent_turns` / `agent_conversations` /
    # `agent_task_checkpoints` / `agent_tasks` / `agent_task_decisions` 同一个 TTL）。
    # 🔴 **`0` = 关闭清理，是合法值，⛔ 不得写 `or 30` 吞掉**（教训见 `crawl_attach_ttl_days`
    #    上面那段）：用 `or` 兜底会让"我明明关了清理"与"它在删我的数据"之间**没有红灯**。
    # ⚠️ **默认<u>开</u>**（30 天，2026-10-03 拍板）—— 与爬虫侧"台账类默认关"的规律**相反**，
    #    依据是设计稿 §6 D2：本批口径由管理员显式选择「时间 TTL」，不再按计数上限那一族。
    #    ⇒ 因此**必配**两条护栏（见 `agent/retention.py`）：首次真的动手记 WARNING、
    #      转 `failed` 与删数据**分两条日志**。
    agent_retention_days: int = 30
    # 🆕 批 16：**在途任务**（`paused` / `waiting_human`）超过多少天未恢复 ⇒ 扫成 `failed`。
    # 🔴 它**不是**"清理"：这一步只改状态、不删数据，删快照仍然**只发生在已终局的任务上**。
    # ⚠️ 两个数合起来的语义：**可恢复窗口 = 7 天，可查窗口 = 30 天**（7 < 30）⇒
    #    第 8 天回来的用户会看到任务已 `failed` 但记录还在 ⇒ 转 `failed` 时**必须在
    #    `unfinished` 里写人话**（那是这一档唯一的用户可见改动，设计稿 §5.2）。
    # 🔴 `0` 同样是「关闭」，⛔ 不得 `or 7`。
    agent_paused_max_days: int = 7
    # 🆕 批 16：清理循环的日闸间隔（秒）。下限 1 小时（这是个「天」级的事）。
    agent_retention_interval_seconds: int = 86400
    # 🆕 批 16：进程级清理总开关（默认开）。关掉时**连循环都不进**（仿 `api_key_patrol_enabled`）。
    agent_retention_enabled: bool = True
    # 🆕 阶段 2：执行体查 `agent_tasks.control_req` 的间隔（毫秒）。
    # 🔴 **这是「多副本可用」的代价本体** —— 控制信号走 DB 列，没有推送通道，只能轮询。
    #    500ms 是「用户感知不到延迟」与「每任务每秒 2 次 SELECT」之间的折中；
    #    调到 100ms 以下只是白烧 DB 查询，**不会更早生效**（工具调用本身是秒级的）。
    # ⚠️ 只在**有 task_id** 的路径上轮询（老的 `POST /agent/run` 零变化），
    #    所以这条配置不会给普通问答带来任何额外查询。
    agent_task_poll_ms: int = 500
    # 🆕 阶段 2：执行体推进 `agent_tasks.heartbeat_at` 的间隔（秒）。
    # 🔴 它**不是**冗余的锁探针：半开 TCP 连接下 MySQL 仍认为 advisory lock 被持有，
    #    那时心跳是对账**唯一**还看得见的活性信号（见 `models/agent.py` 该列）。
    # ⚠️ 与轮询间隔（500ms）**刻意不同量级**：轮询是读（便宜、要快），
    #    心跳是**写**（每任务每分钟 2 次 UPDATE）；按轮询频率写会把 DB 打爆，且毫无必要
    #    —— 对账要分辨的是「活着」与「死了几分钟」，不是「活着」与「死了半秒」。
    agent_task_heartbeat_s: int = 30
    # 🆕 对账的宽限：心跳老于 `agent_task_heartbeat_s * 本值` 才允许收敛（默认 3 个周期）。
    # 🔴 乘数而不是绝对值：改心跳频率时宽限跟着走，不会出现「心跳调到 5s、宽限还是 90s」
    #    那种两处各自调、谁也不知道对不对的状态。
    agent_task_stranded_grace: int = 3
    # 🆕 收敛器（`agent/awaiter.py`）扫「等待外部事件」的任务的间隔（秒）。
    # 🔴 **与 `agent_task_poll_ms`(500ms) 刻意不同量级**，理由与心跳那条同源但更强：
    #    500ms 那次读的是**执行体自己那一行**（便宜、要快，用户在等），
    #    这一次是**跨任务扫表**（`WHERE status='waiting_event'`），而它等的东西
    #    —— 一轮采集 —— 是**分钟级**的。15s 的清醒度在有 5 个任务同时挂起时
    #    也只有每 15 秒 5 行的读，而"更早发现采集完了"对用户毫无意义
    #    （他连页面都不在）。
    # ⚠️ 这个值**同时**是「手动 `skip-wait` 之外最快的自动唤醒延迟」，
    #    别调到分钟级：等待中的任务在界面上是「停住了」，超过 ~30s 的响应会让用户
    #    以为它坏了，而采集通常几十秒到几分钟就结束。
    agent_awaiter_poll_s: int = 15
    # 🆕 等待外部事件的**兜底截止**（秒）。到点**无条件唤醒**，并把结果如实地标成
    #    「状态未知」（⛔ 绝不假装知道它跑完了）。
    # 🔴 **这一项是这套机制里唯一不可省的**：没有它，一条 `crawl_runs` 行若因为
    #    任何原因永远不进入终局（进程被 kill 时正在写、`paused` 后没人点继续、
    #    将来某天出现持续任务的父行），任务就会**永久停在 `waiting_event`**
    #    —— 而它的症状是「界面永远转圈、用户什么也做不了」，比「不等」更坏。
    # ⚠️ 900s 是按「采集实测几分钟 + 余量」定的；**调小会让正常的长采集被腰斩**
    #    （唤醒后模型只知道「状态未知」，等于白等一场）。
    agent_await_deadline_s: int = 900
    # 🆕 「用户还在场」的判定窗口（秒）：终局那一刻若 `last_viewed_at` 落在
    #    这个窗口内，就**不推**通知（他正看着屏幕，答案会直接出现在界面上）。
    # 🔴 **不变式：前端心跳间隔必须显著小于它** —— 心跳是 15s（`ChatView.vue`），
    #    窗口 60s ⇒ 用户关掉标签页后，最迟 60s 内的终局就不再被当成「在场」。
    #    把窗口调到接近心跳间隔会让判定**在边缘抖动**（同一屏有时推、有时不推）。
    # ⚠️ `last_viewed_at IS NULL`（**从没看过**：API 发起、或没来得及打第一次心跳）
    #    一律判**不在场 ⇒ 推**。失败方向朝「推」，不朝「静默不推」。
    agent_presence_window_s: int = 60

    # ---- 智能调度 → 平台自己的 REST（回环，见 docs/archive/agent-tools-design.md §5.5 / §6）----
    # 回环工具（`sources_list` / `crawl_quota` / `extraction_configs_list` / `describe_capabilities`
    # 的语义包半段）的读超时（秒）。照 `mcp/client.py::LOOPBACK_TIMEOUT` 的 30s ——
    # 这几个端点都是「算完才吐第一个字节」的元数据查询，30 秒绰绰有余。
    # ⚠️ 这条与 `agent_tool_kb_timeout` **刻意分开**：回环要过一整趟本进程的 HTTP 栈
    #    （含中间件与本进程的线程池），让"KB 检索调快了"连带改变回环行为是错的耦合。
    # 🔴 它**不覆盖** `/query/stream` 那种流式端点 —— 本批的回环工具里没有流式的
    #    （`sql_query` 走的是进程内直调，不是回环），所以不需要 `LOOPBACK_STREAM_READ_TIMEOUT`
    #    那条"每次读"的教训。真要加流式回环工具，必须**同时**加一条流式读超时（E20）。
    agent_tool_loopback_timeout: float = 30.0
    # 🔴 **外层**（`loop.py::_tool_timeout` 给 `asyncio.wait_for` 的那一档）**必须大于**
    # 上面那条内层读超时。先到点的是谁决定了模型看到哪句话：
    # 内层到点会返回一句准确的「平台内部接口调用失败（网络或超时）」，
    # 而外层到点只会说「工具超时」——**把真正的原因丢掉**，且症状是
    # 「偶发超时」而没有一条日志指向回环。40 = 30（内层）+ 签发令牌/查库/建连的余量。
    agent_tool_loopback_outer_timeout: float = 40.0
    # 🆕 写工具批：`schema_reindex`（回环 `POST /api/v1/schema/index`）的**内层**读超时。
    # 🔴 **必须单独一档，⛔ 不能继承回环那 30s** —— 上面那 30s 的论证前提是
    #    「算完才吐第一个字节的**元数据查询**」，而这个端点**不是**：它是
    #    **同步阻塞**的（`routes_query.py::index_schema` 直接
    #    `await retriever.index_tables(tables)`，`schema/retriever.py` 里对**每张表**
    #    embed 一遍再 upsert 进向量库）。
    #    几百张表的库上跑几十秒到几分钟都正常，30s 的失效形态是
    #    **大库第一次重建必失败、小库永远全绿** —— 又是一条"只有大客户才撞得上、
    #    而撞上时看起来像偶发网络问题"的坑。
    # ⚠️ 与 `agent_tool_schema_timeout`(60s) **同名不同物**：那一个管的是
    #    `schema_describe` / `schema_preview`（**读**内省缓存），完全不走回环。
    #    两个名字像到会被顺手复用，所以这条注释必须留在这里。
    agent_tool_schema_index_timeout: float = 120.0
    # 🔴 外层的同一条不变式：**严格大于**上面那档（论证见
    #    `agent_tool_loopback_outer_timeout` 那段 —— 先到点的是谁决定模型看到哪句话）。
    # ⚠️ 120 + 30 = 150，仍在 `agent_total_timeout`(750) 之内，但**一次重建会吃掉
    #    整轮预算的五分之一**（750 之前是 300 ⇒ 那时是一半，240 时是六成）—— 这是**刻意**的：这个工具
    #    天生就是"慢且必须等"的那一类，把外层压小只会让大库拿到一句笼统的"工具超时"
    #    而不是内层的准确诊断。
    agent_tool_schema_index_outer_timeout: float = 150.0
    # 🆕 B1a：`report_generate`（报告生成）的外层超时。它**一次要打好几次回环**：
    # 每个指标槽位一次 `POST /api/v1/metrics/query`（并发 ≤5），最后再走一次导出。
    # ⇒ 不能沿用 `agent_tool_loopback_outer_timeout`（40s，那是**一次**调用的档）：
    # 12 个槽位按 5 并发是 3 波，每波内层最多 30s，40s 的失效形态是
    # 「槽位一多就必然顶穿，而模型拿到的只是一句笼统的工具超时」。
    # 120 = 3 波 × 30s + 导出余量。⚠️ 与槽位总数上限（`report/spec.MAX_SLOTS_PER_REPORT`）
    # 是同一个预算的两半 —— 改任意一边都要重算另一边。
    agent_tool_report_timeout: float = 120.0
    # 🆕 P2-①：`entity_graph`（研判图谱进对话）的外层超时。
    # 🔴 与 `run_subagent` 同一条算式：外层**必须大于**研判自己那段预算，否则先到点
    # 的是外层，模型拿到的只是一句笼统的「工具超时」，而研判本来能带着
    # 「跳数用尽 / 到了时间预算」的收口说明回来（信息量更大的结果被更差的覆盖）。
    # handler 里内层取 `max(20, 本值 - 20)`（`agent/tools.py::_entity_graph`）。
    # ⚠️ 它与 `entity_graph_default_steps` × 单步耗时是同一个预算的两半：
    # 步数调大而这里不动 ⇒ 最后一步经常跑不完（收口原因会写「时间预算用尽」）。
    # 🆕 2026-11-29 步数默认 8→10（上限 30）⇒ 外层同步 120→150（内层 130s，约 13s/步）。
    agent_tool_entity_graph_timeout: float = 150.0
    # 🆕 2026-11-05：报告**叙述阶段**是否允许模型按需检索知识库（默认关）。
    # 关 ⇒ 叙述只写文字，与加这个能力之前逐字节一致；开 ⇒ 模型自己判断要不要查，
    # 只给它 `kb_search` / `kb_list`（`report/enrich.py`），⛔ 不给任何数据工具。
    # 本空间可用 `Tenant.config["report_narrative_tools"]`（JSON 布尔）覆盖这一档。
    # ⚠️ 读点是**每次叙述调用**（`report/enrich.py::tools_enabled`）⇒ 可热改。
    agent_report_narrative_tools: bool = False
    # 🆕 2026-11-06：报告链的**四档预算**（平台配置 › 智能调度 › 报告链）。
    # 全部在**调用时现读**（`utils/chart_render.py::render_timeout`、
    # `report/narrative.py::narrative_timeout`、`report/enrich.py::max_seconds/max_rounds`、
    # `report/free_plan.py::planner_timeout`）⇒ 改完即生效，⛔ 不用重启。
    # 🔴 这四档决定的是**超时与成本**，不是业务口径：
    #    调大 ⇒ 复杂图 / 长报告 / 更充分的检索能跑完，代价是撞上外层
    #    `agent_tool_report_timeout`（120s）或反向代理 60s 时**整份产物**一起失败；
    #    调小 ⇒ 更早降级（图变源码块 / 章节标缺数据 / 规划直接失败）。
    # ⚠️ 单图预算仍受**总预算剩下的部分**封顶（`render_all` 里 `min(single, left)`）：
    #    只抬单图、总预算不动 ⇒ 第一张图之后仍会被总预算截住。两档要一起看 ——
    #    这正是界面把它们放在同一张卡里的原因。
    agent_chart_render_timeout: float = 10.0
    agent_chart_render_total_budget: float = 10.0
    agent_report_narrative_timeout: float = 45.0
    agent_report_narrative_enrich_seconds: float = 12.0
    agent_report_narrative_enrich_rounds: int = 2
    agent_report_planner_timeout: float = 45.0
    # 内部窄令牌的 TTL（秒）。见 `auth/jwt_handler.py::create_task_token`。
    # 🔴 **这是那条风险论证唯一的有效期约束**（一个泄漏的令牌几分钟后自己死掉），
    #    别为了"少签几次"调大它；`create_task_token` 里另有 300s 的硬上限再夹一次。
    agent_loopback_token_ttl: int = 60

    # ── 🆕 代码沙箱（`docs/agent-compute-sandbox-design.md` §4.3–§4.5）──
    # 主服务 → sidecar 的 unix socket 路径。🔴 **必须与 compose 里 `sandbox_run`
    # 命名卷的挂载点一致**（两个容器各挂 `/run/sandbox`）；本地非 Docker 跑时
    # 这个路径不存在 ⇒ `run_python` 如实回「沙箱未就绪」，⛔ 不是抛异常。
    agent_sandbox_socket: str = "/run/sandbox/sandbox.sock"
    # 拿不到执行锁时最多等多久（秒）。⚠️ 这是**有界排队**，不是排队长度上限：
    # 等满就回「沙箱忙，稍后再试」，⛔ 不让一次工具调用把整轮预算耗在排队上。
    agent_sandbox_queue_wait: float = 20.0
    # 同时排队的人数上限（锁被占、正在等的人数）。设计稿 §4.5 的口径是「队列 > 3 拒绝」，
    # 这里取 3；`0` = 不按人数拒绝（只靠 `agent_sandbox_queue_wait` 兜底）。
    agent_sandbox_max_waiters: int = 3
    # 单次执行超时（秒）的默认值。**硬上限 10 写在两端**（client/server 都夹紧）：
    # 这是给「模型没写 timeout_s」用的默认档，不是上限旋钮。
    agent_sandbox_default_timeout: int = 10
    # 每个空间**每天**最多执行几次 `run_python`（按本地日期切日）。
    # 🔴 这是**成本/滥用闸**，不是安全边界（安全边界是沙箱本身 + 每次审批）：
    # 超了直接拒绝并说明，⛔ 不要静默降级成"换个工具接着跑"。
    # 读点在 `agent/tools.py::_run_python` 每次调用现读（`_HOT`）。
    agent_run_python_daily_limit: int = 50
    # `run_python` 的外层超时（秒）。必须盖住**三段时间之和**：
    # 排队（`agent_sandbox_queue_wait` 20s）+ 执行（硬上限 10s）+ 客户端读余量（15s）
    # ⇒ 45s 是贴边，60s 留一档。⛔ 别拿 `agent_sandbox_default_timeout` 当外层档：
    # 那是**内层执行**的旋钮，外层取它会让"排队等满了"的那次调用被外层先杀掉，
    # 而模型只看到笼统的"工具超时"（沙箱本来能回一句「沙箱忙」）。
    agent_tool_run_python_timeout: float = 60.0
    # 每个空间**每天**最多派几次子智能体（按本地日期切日）。
    # 🔴 它是**成本闸**，不是安全边界：子智能体只允许只读工具，但每一次都真的
    # 花模型调用与工具调用 ⇒ 无限派 = 一次提问把账单翻几倍。
    agent_subagent_daily_limit: int = 20
    # 🆕 对话推送批（`send_notification`）：每个空间**每天**最多成功送达几人。
    # 🔴 它是**滥用闸**，不是安全边界（安全边界是「发给别人必审批」+ 收件人限本空间）：
    # 超了整次调用直接拒绝并说明，⛔ 不做"发一半"。
    # 计数口径 = **成功送达的收件人数**（站内 + 站外只算一个人一次，⛔ 不按渠道乘）。
    # 读点在 `agent/tools.py::_send_notification` 每次调用现读。
    agent_notify_daily_limit: int = 50
    # `send_notification` 的外层超时（秒）。⛔ 别沿用 `agent_tool_kb_timeout`：
    # 邮件腿是 smtplib 同步发送，`send_single` 内部单封最多 10s；一次最多
    # `tools.py::MAX_NOTIFY_RECIPIENTS`(10) 人 ⇒ 最坏 100s。
    # ⚠️ 与收件人上限是**同一个预算的两半**，改一边要重算另一边。
    agent_tool_notify_timeout: float = 120.0
    # 🆕 2026-11-08：子运行的**轮次上限**（同时是"模型没填 max_iters 时的默认值"）。
    # 它**不再是平台常量**：递归已被两道防线堵死（白名单里没有 `run_subagent`
    # + `subagent_depth`），所以这里只是**成本旋钮**，与父智能体的 `agent_max_iters`
    # 同档（hot + 可写）。每个模型轮次 = 一次带完整系统提示词 + 工具目录的调用。
    agent_subagent_max_iters: int = 8
    # 子运行自己的**探索预算**（秒）。⚠️ 必须与轮次匹配：一轮模型调用连工具约 8~12s，
    # 8 轮 ≈ 70~90s。🔄 **2026-11-08 第二次真跑 90 → 120**：那次 5 轮就吃掉 90 秒
    # （查表 + 查口径 + 查知识库是串行的），到点交出的只是一句开场白
    # 「最后核实各表记录数」。🔄 **同日用户再抬 120 → 300**：真实子任务常要串行查
    # 多张表 + 多套口径（一个口径 = 查指标字典 + 看表结构 + 试查），120 秒只够两三轮。
    # ⚠️ 收口轮**不吃这一段**（见 `_subagent_closing_budget`）。
    # ⚠️ 这只是**单次派发**的预算：父任务整体仍受 `agent_total_timeout`(750s) 兜底。
    agent_subagent_max_seconds: int = 300
    # `run_subagent` 的外层超时（秒）。必须**大于** 自身预算 + **收口轮** + 余量
    # ⇒ 340（300 + 25 + 15）。⚠️ 内层 `run_agent` 会自己到点返回降级结果，外层只是兜
    # "它没按时回来"；反过来写（外层 < 内层 + 收口轮）= 收口轮被外层掐断，
    # 已经查到的证据一起丢（那是"超时零交付"的第二形态，比不做还糟）。
    # 🔴 三者的关系由用例钉着
    # （`test_settings_registry.py::test_外层超时盖得住子智能体自身预算`）。
    agent_tool_run_subagent_timeout: float = 340.0
    # 🆕 批 6a：**一次最多并发派几个**子智能体（`run_subagents`）。
    # 🔴 它同时是两个数：① 并发度（`asyncio.gather` 同时跑几个）；
    # ② **单次调用最多几个任务** —— 超过就直接拒绝、让模型拆成多次调用。
    # 后者不是偷懒：一批 N 个若分几"波"跑，最坏耗时 = 波数 × 单子预算（325s = 300 + 收口），
    # 而外层超时（下面那条）只有一个数，改两遍就等于没改。
    # 上限 8 = 用户明确给的范围（2026-11-08：「可调 1～8」）；默认 **2** 是保守值：
    # 本机 2 核 4G，每条子运行都在跑模型调用 + SQL。⚠️ 读点每次现读（hot）。
    agent_subagent_max_parallel: int = 2
    # `run_subagents` 的外层超时（秒）。🔴 **与单发同一条算式**：
    # 子运行是**并发**的 ⇒ 整批的最坏耗时 = 最慢那一个 = 自身预算 + 收口轮 + 余量
    # ⇒ 350（300 + 25 + 25）。⛔ 别乘并发数：那是"把并行写成串行"的算术，
    # 乘出来会让模型在真实的并发场景里永远等不到结果就先被外层杀掉。
    # 🔴 与 `agent_subagent_max_seconds` 的关系由用例钉着（见
    # `test_settings_registry.py::test_外层超时盖得住子智能体自身预算`）。
    agent_tool_run_subagents_timeout: float = 350.0

    # ---- 外部工具（`mcp_ext/`，第三方的 MCP server）----
    # 单工具上限。🔴 **必须独立于 `agent_tool_kb_timeout`** —— 让第三方继承 KB 的旋钮，
    # 等于「将来调 KB 超时会连带改变第三方调用的行为」。默认与 KB 同阶。
    # ⚠️ SDK 自带的默认读超时是 **300s**（`MCP_DEFAULT_SSE_READ_TIMEOUT`），
    #    曾是 `agent_total_timeout` 的**同一档**（2026-09-28 那次两者都是 300 ⇒ 相等；
    #    240 时代它严格更大）。🔄 **2026-10-02 起又变回"更小"**：本预算抬到 750 ⇒
    #    SDK 那 300s 现在只占整轮的四成。🔴 **但结论一个字没变，别把它读成"安全了"**：
    #    那个 SDK 值是**逐次读**的，而整轮预算覆盖的是**所有轮** ⇒ 不自建 http client
    #    的话，一个挂死的第三方**一次读**照样能把预算啃掉一大块（而且是**每一轮**都啃）。
    #    我们仍然自建 client（`agent_tool_mcp_timeout` = 30s），这条提醒是它的理由。
    agent_tool_mcp_timeout: float = 30.0
    # ── 🆕 批 10：工具级重试 / 循环级熔断（`docs/archive/agent-retry-breaker-design.md`）──
    # 单次工具调用失败后**最多再试几次**。默认 1 = 最多两次尝试（今天是一次都不重试）。
    # 🔴 为什么**不跟空间走**（与 `agent_max_iters`/`agent_total_timeout` 相反，这是刻意的）：
    #    它是「平台怎么对待第三方故障」的**口径**，不是业务参数；可配 ⇒ 某个空间能把
    #    自己配成"永不熔断"，**等于把闸门关掉**。
    # ⚠️ 次数上限受观感支配，不是预算：MCP 工具单次 30s（`agent_tool_mcp_timeout`）⇒
    #    3 次尝试 = 单轮最坏 90 秒**一声不响**。总预算 750s 容得下，屏幕前的人容不下。
    agent_tool_retry_max: int = 1
    # 同一个工具在**本次任务内**累计几次「暂时性失败」就摘掉它。
    # 🔴 键 = **工具名**、寿命 = **单个 run**、**不落库** —— 与 `mcp_ext/breaker.py`
    #    （per-`server_id`、平台级共享、进程内长期）是**两个东西**，⛔ 别合并
    #    （键/寿命/动作三样都不同，只能**单向汇报**，见设计稿 §4.1/§4.4）。
    agent_tool_trip_after: int = 3
    # 累计**几个**工具被摘掉 ⇒ 本次任务不再提供任何工具。
    # ⚠️ 动作是「拒绝执行 + 如实回话」，**⛔ 不是终止任务**（工具失败永不致命）。
    agent_face_trip_after: int = 2
    # 出站响应的累计字节上限。SDK 只有**服务端入站**的 4 MiB，出站一个字节都不限。
    mcp_ext_output_max_bytes: int = 4 * 1024 * 1024
    # 单条工具**说明**的字符上限（远端给的与能力包写的**都**算）。超出即截断 + 留标记。
    # 🔴 为什么必须有这条：说明是外部工具**唯一**的发现面（`loader.py::_describe`），
    #    所以它**同时**进 `bind_tools` 的 schema 与运行时目录 —— **每个字符付两次**，
    #    🔴 **2026-10-05 订正**：这里原写"而且**每一轮都付**"—— **错了**。provider 自动开着
    #    **前缀缓存**（`agent-tools-design.md` D11 补记 2026-09-24 对同一端点实测：同前缀第 2 次
    #    命中 93%，**流式路径同样命中**）⇒ 第 2~N 轮只付残差。但**首轮恒全额**（开头改一个字符
    #    就整体归零），且缓存是 best-effort ⇒ **未命中的那一次就是全额**。
    #    加这条之前它**完全无上限**：⚠️ **算例，非实测**：30 个工具 × 4000 字 ⇒ 每轮 ≈ 48 万 token，
    #    ×4 轮就是百万级输入，而**没有任何红灯** —— 症状只会是"这个空间最近又慢又贵"，
    #    排查方向会被引到模型或数据库上去。
    # ⚠️ 与上面那条是两件事：`mcp_ext_output_max_bytes` 管**调用返回**，这条管**发现面**。
    # ⚠️ 取值**不是**「0 = 不限」（本文件别处用 0 表示不限）：这个口子一旦放开就是静默的
    #    成本泄漏，所以下面 `_cap_desc` 里用它时**夹了下限 80**，⛔ 0 不等于关闭上限。
    # 🆕 **2026-10-05：600 → 1500**。原值 600 是在"每轮全额"的旧成本模型下拍的，而那个模型
    #    已被 D11 补记推翻 ⇒ 理由收窄成「**收住尾部的确定性**」：① 首轮恒全额；② 缓存
    #    best-effort，未命中那一次即全额；③ 病态上界一次未命中就已很贵；④ 命中单价低但仍计费。
    #    抬高它的直接理由：600 字 ≈ 100~150 英文词，对官方 reference server / GitHub / 数据库
    #    这类真 MCP 服务**会切掉真东西**（用法、参数语义、示例）。⚠️ 1500 **不是新拍的** ——
    #    `agent-tools-design.md` 那张成本表里本就有「10 个外部工具 × 1500 字」这一档。
    #    ⚠️ 下限 80 与「0 ≠ 关闭」两条**原样保留**（见下面那段）。
    mcp_ext_description_max: int = 1500
    # 工具发现缓存的本地 TTL（秒）。服务端给了 `ttl_ms` 时以它为准；给 0 或没给才用这个。
    mcp_ext_discovery_ttl: float = 300.0
    # 建连/读/写/池四个超时（秒）—— 交给自建的 `httpx2.AsyncClient`。
    # ⚠️ 读超时的语义是「**每次读**」，不是总耗时。
    mcp_ext_connect_timeout: float = 10.0
    mcp_ext_read_timeout: float = 60.0
    # 并发隔离（bulkhead，D14 / 设计稿 §7.2）：**同时在途**的外部工具调用条数上限。
    # 🔴 不是限流 —— 量纲是「同一时刻有几条连接」（信号量），不是「每分钟几次」（滑窗）。
    #    一次调用可能占着名额 30 秒而只发一个请求。
    # ⚠️ 这是**每副本**上限：信号量在进程内 ⇒ 配 8 再开 3 个副本，上游实际可能被打 24 条。
    #    多副本下它**不是失效**（不像熔断：A 的成功清不掉 B 的计数），是**限额被放大**
    #    ⇒ 缓解办法是「这个数除以副本数」，见 docs/archive/agent-cockpit-stage2-risks.md §0.3。
    # 三条的 `0` 一律 = **不限**（与 `mcp_ext_quota_*` 同惯例）—— 逃生阀，行为回到加 bulkhead 之前。
    # 🔴 为什么需要它：一次提问内部的工具调用是**串行**的（`agent/loop.py:410` 逐个 await），
    #    所以并发只来自「很多人同时问」。50 个人同时点 = 50 条连接打到同一个第三方，
    #    而平台侧**一个红灯都没有**（症状只是"最近又慢又贵"）。
    mcp_ext_bulkhead_global: int = 32
    # 单个空间的在途上限（防一个空间占满全局）。取名额的顺序是**先空间、后全局**
    # —— 反过来的话，一个空间的排队者会先霸占完全部全局名额再堵在自己那把上，别的空间干等。
    mcp_ext_bulkhead_per_tenant: int = 8
    # 拿不到名额时**排队等**多久（秒）才放弃；`0` = 不排队，没有名额就立刻拒。
    # ⚠️ 内部会**夹到 `agent_tool_mcp_timeout` 的 80% 以内**：外层 `wait_for` 包着整个
    #    `_handler`（含排队），配得比它大 ⇒ 先到点的是外层，用户看到的仍是「执行超时」。
    # 到点的拒绝是一条**独立文案**（含「并发已满」、不含「超时」），且**不计熔断、不计配额**
    # —— 对方从未收到这次请求。见 `mcp_ext/bulkhead.py::BulkheadFull`。
    mcp_ext_bulkhead_wait_timeout: float = 5.0
    # ---- 外部工具的 P1 加固：硬配额 / 熔断 / 指标 ----
    # 每日调用量上限（**按空间**，本地自然日）。🔴 **0 = 无限**（默认，行为与加配额前逐字节一致）。
    # 三处必须协作才等价于 crawl 的同一语义：这里归一化 >= 0 + `quota.remaining` 里
    # `cap <= 0 ⇒ None` + 默认值 0。少一处就变成「默认把外部工具全关掉」。
    mcp_ext_quota_daily_calls: int = 0
    # 单个外部服务的每日上限（0 = 无限）。防一个坏 server 吃光整个空间的额度。
    # ⚠️ 触发时只停**那一个** server，不牵连其余。
    mcp_ext_quota_per_server_calls: int = 0
    # 用量巡检预警线（%）。复用 `background.run_usage_patrol`，渠道也复用 crawl_patrol_channels。
    mcp_ext_quota_warn_pct: int = 80
    # 熔断：**连续**多少次「暂时性故障」后暂停该 server。🔴 确定性失败不计
    # （`isError` / 401/403 / 响应过大 / 配置错）—— 见 `mcp_ext/errors.is_transient`。
    mcp_ext_breaker_failures: int = 5
    # 跳闸冷却（秒）。到期后**惰性**半开（无定时器）；下一次成功即清零。
    mcp_ext_breaker_cooldown: float = 60.0
    mcp_ext_metrics_enabled: bool = True
    # 🔴 **凭据绝不进这里**（`mcp_ext` 的 headers 存在 platform_settings 且加密落库）——
    # 留一个 env 写死凭据的口子，等于绕过 `/admin/mcp-ext` 的脱敏与审计。
    #
    # ---- 启动期预热发现缓存（2026-10-05）----
    # 🔴 默认**开**。发现缓存是**进程内存**（`loader.py::_CACHE`，重启即空），
    # 而左栏「外部能力包」读的就是它：不预热的话，重启后**第一次**进那一栏，
    # 每个包都挂着 `orphan_unknown`（"远端清单未就绪（要平台管理员在「外部工具」屏点一次检测）"），
    # 几秒后**自己就好** —— 但它写成了"要人工点一次检测"，是个假因果。
    # 预热把那个窗口从「用户第一次打开面板」挪到「服务刚起来、还没人看」。
    #
    # 🔴 **为什么它必须可关**：`loader.py` 头部原本写死"任何情况下启动都不外呼"，理由不是
    # 保守，是**测试期没有隔离手段** —— 预热要求启动时向配置里的第三方**无条件**拨号，
    # 而配置是全局、跨测试残留的 ⇒ 每一次 `TestClient(app)` 进 lifespan 都会真的外呼一次
    # （实测：`TestClient(` 出现在 86 个测试文件里）。那个前提现在解决了：
    # `tests/conftest.py` 的 session 级 autouse fixture 把它置 `False`
    # （与它重定向 `meta_database_url` 是**同一个先例、同一个位置**）。
    #
    # ⚠️ 它**既不是安全开关、也不改任何装配行为**：只决定启动那一刻要不要排一次后台发现。
    # 关掉 ⇒ 回到旧行为（重启后第一问少挂外部工具，第二次才有）。
    mcp_ext_prewarm: bool = True
    #
    # ---- STDIO 传输（2026-09-30 起；此前是写死的红线，见 config_store 那处注释）----
    # 能力总闸。**默认开**（与「开箱即用」一致：镜像里已内置 node/uv）。
    # 关掉 ⇒ `config_store.validate` 对 stdio 条目返 400、`_norm_server` 在**读**的时候丢弃它。
    # ⚠️ 真正的门不是它，而是「只有超管能改 `/admin/mcp-ext`」+ 子进程环境变量裁剪 + 非 root 容器。
    mcp_ext_stdio_enabled: bool = True
    # 允许启动的解释器白名单（逗号分隔，匹配 `os.path.basename(command)`）。
    # 留空 = 用内置表（`config_store._STDIO_COMMANDS`）；非空 = **整体替换**（运维可钉绝对路径）。
    # 🔴 **这不是安全边界**：`npx`/`python` 本身就是任意代码启动器，它只防手滑。
    mcp_ext_stdio_commands: str = ""
    # 平台**强加**给每个 stdio 子进程的环境变量（先于管理员在 `/admin/mcp-ext` 里声明的 env，
    # 后者可覆盖它）。用途只有一个：镜像/网络相关基线。
    # ⚠️ `HOME` 若不给，平台会回落到 `<临时目录>/octoever-mcp-home` 并自动建目录 ——
    #    镜像里 `useradd octoever` **没有 `-m`**，不注入 HOME 的话 `npx`/`uvx` 建不了缓存，
    #    报错长得像网络故障。
    # 🔴 **本项只放非凭据变量**（同上：凭据走 `/admin/mcp-ext` 的加密 env，不进这里）。
    #
    # 🔴 **出厂默认值 = 两条下载源镜像**（2026-10-07）。此前这里是 `{}`，镜像配置**只**写在
    #    `.env.example` ⇒ 从**旧模板**抄来的 `.env`（升级场景，本仓最常发生的一种）会静默
    #    退回 `registry.npmjs.org`：子进程卡在 TCP 连接上、`initialize` 握手 60s 后超时，
    #    而报错长得**像第三方服务的问题**。现网原样踩到过一次 ——
    #    `server=yfinance_mcp 发现失败: Request 'initialize' timed out`，
    #    排查绕了很远（先怀疑包名、再怀疑白名单、最后才查到 `.env` 缺这一行）。
    #    ⇒ 抬成代码默认：**任何缺这一项的 `.env` 都自动拿到它**，与旧模板无关。
    #    ⚠️ 与库里的值**整体替换**（不是逐键合并）⇒ 要自定义源就得把整条 JSON 写全，
    #       只写 `{"HOME":…}` 会把下面这两条**一起丢掉**。
    #    ⚠️ 想彻底不要镜像（境外部署想要官方源）：`.env` 里写 `MCP_EXT_STDIO_ENV=`（空串
    #       ⇒ 下面那个 validator 归 `{}` ⇒ 真的什么都不强加）。
    mcp_ext_stdio_env: dict[str, str] = {
        # ⛔ **别把 `HOME` 也放进这个默认值**：`/app/data/mcp-home` 是 **Docker 专属路径**，
        #    本地非 Docker 跑（`run.sh`）时它建不出来/不可写 ⇒ `npx`/`uvx` 建不了缓存、
        #    报错又长得**像网络故障**，正是 `_stdio_params` 那段注释警告的形状，
        #    而且是**从"配置得挺对"变成"悄悄坏掉"**。不给 HOME 时 `_stdio_params` 会回落到
        #    `<临时目录>/octoever-mcp-home` 并**建得出来**（任何平台都可写，只是不持久）。
        #    要持久缓存是**部署侧**的事，由 `.env.example` 那行显式给（那里同时给了 HOME）。
        "NPM_CONFIG_REGISTRY": "https://registry.npmmirror.com",
        "UV_DEFAULT_INDEX": "https://pypi.tuna.tsinghua.edu.cn/simple",
    }
    # STDIO 专属的**全局在途上限**。🔴 为什么不复用 `mcp_ext_bulkhead_global`(32)：
    #    那个数是按「轻量 HTTP 连接」定的，而一次 stdio 调用 = **一整个解释器进程**
    #    （node 常驻 50–100MB）。32 个并发 node ≈3GB，而 compose 给容器 1.5G
    #    ⇒ 会把**整个应用** OOM 掉。`0` = 不限（与 bulkhead 三条同惯例）。
    # ⚠️ 它叠在 bulkhead 之上（先拿空间/全局名额，再拿这一把），不是替代关系。
    mcp_ext_stdio_concurrency: int = 4

    @field_validator("mcp_ext_stdio_env", mode="before")
    @classmethod
    def _stdio_env_empty_means_unset(cls, v):
        """`MCP_EXT_STDIO_ENV=`（留空）必须当成"没配"，⛔ 不能让它走 JSON 解析。

        dict 字段的空串会被 pydantic-settings 当作**待解析的 JSON** ⇒ 抛
        `SettingsError: error parsing value for field "mcp_ext_stdio_env"` ⇒
        **整个平台拒绝启动**（⛔ 不是"这一项留空、其余照常"）。
        🔴 这不是假想：`.env.example` 在 2026-09-30 之前逐字发的是 `MCP_EXT_STDIO_ENV=` 空行，
        而客户流程就是 `cp .env.example .env` —— 那行 = 一启动就崩。
        ⚠️ 与 `tenants`（同样发空行）的差别在**类型**：那个字段声明成 `str`，空串天然合法，
        所以「留空没事」这条经验**不能**跨字段套用。
        """
        if isinstance(v, str) and v.strip() == "":
            return {}
        return v

    @property
    def agent_effective_model(self) -> str:
        """编排模型：未显式配置时回落到 SQL 生成模型。

        单独一个属性而不是调用点各写一遍 `or` —— 漏写一处就会静默用上别的模型。
        """
        return self.agent_model or self.sql_gen_model

    # 任务台账 TTL（天，B5-A①）：超期收尾任务行由爬虫调度器每日自动清理。
    # 覆盖 crawl_runs / crawl_run_rounds（真·单行持续任务轮次账本）/ crawl_seen（增量去重基线）
    # 三张无界表：历史是 feature（任务页/batch 删除已可人工清理），0=关闭清理（默认，行为不变）。
    # 开启后：非 running 且 finished_at 超期的任务行删除；continuous=1 常驻父行其源仍在
    # approved+enabled（在用持续任务）时保留父行但按 TTL 裁剪其历史轮次；crawl_seen 按
    # first_seen_at 裁剪（超期 URL 视作未见过，增量源会重抓——旧页内容已在快照/落库表，无丢失）。
    crawl_tasks_ttl_days: int = 0

    # 文件输出（output.mode=file）产物 TTL（天）：超期导出文件由爬虫调度器每日自动清理。0=关闭清理。
    crawl_export_ttl_days: int = 7
    # 文件输出产物根目录：空 = data/{tenant_id}/crawl_export（相对 settings.project_root）。
    crawl_export_dir: str = ""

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

    # list_page / sitemap 单轮抓取详情条数：默认值 + 可配上限（配置文件/环境变量可改）。
    # 前端表单「单轮抓取条数」逐源覆盖（source.fetch_limit），引擎/runner 解析优先级 =
    # 运行时显式值 > 源级配置 > 本默认，再钳到本上限。整站（whole_site）产出闸同吃本默认，
    # 实际受各源 crawl.max_pages 页数预算主导。
    crawl_fetch_limit_default: int = 2000
    crawl_fetch_limit_ceiling: int = 2000

    # list_page 单轮最多抓取的列表页数（含种子页，整轮全局预算）：默认值 + 可配上限。
    # 前端表单「最大抓取列表页」逐源覆盖（source.parse.max_pages，0/空=回本默认），
    # 引擎 resolve_list_pages 再钳到本上限。`{n}` 展开与「下一页」CSS 跟随共用同一预算；
    # 末页后自然断（空页 / 展开页 404），预算只兜底不空打。
    crawl_list_pages_default: int = 50
    crawl_list_pages_ceiling: int = 200

    # 详情页附件（PDF 等文档）两道全局闸。附件**只在**源/站点层显式配了
    # `parse.attachment_selector` 时才下载（默认关 → 零存量影响），这里管上限与 OCR：
    # - crawl_attachment_max_mb：单附件硬上限（MB）。**0 = 合法值「不允许下载附件」**，
    #   负数/非法回落 20 —— 不得写 `x or 20` 吞掉 0（同 rate_per_min 的 0 家族坑）。
    #   超限走流式当即拒（AttachmentTooLarge），不先把整个响应收进内存。
    # - crawl_attachment_ocr：PDF 无文字层（扫描件）时是否转 OCR。默认关——doc_parser 自陈
    #   512M 容器会 OOM，且耗时是文本层的几十倍；开启是「这个源确实要」的显式决定。
    crawl_attachment_max_mb: int = 20
    crawl_attachment_ocr: bool = False

    # 附件**原件**落盘（与上面「抽文本并入正文」是两件事：原件落盘服务于导出交付）。
    # - crawl_attach_dir：原件根目录。空 = data/{tenant_id}/crawl_attach（相对 project_root），
    #   与 crawl_export_dir 同形。落盘布局 {root}/{source_id}/{YYYY-MM-DD}/{sha1[:16]}_{文件名}.{ext}。
    #   内容哈希命名 → 同文件天然只存一份；跨日可能重复（口径与 engine.cleanup_expired_raw 一致）。
    # - crawl_attach_ttl_days：超期日期目录随轮清理。**0 = 关闭清理（合法值，不得写 `x or 7` 吞掉）**。
    #   附件原件**只吃 TTL、不随删任务级联**——附件跨 run/跨源共享，按 run 归属会误删他轮引用。
    crawl_attach_dir: str = ""
    crawl_attach_ttl_days: int = 7

    # 抓取限速默认值（次/分钟）：所有默认档共用此键——新建源表单、无 fetch 后端归一、
    # 站点默认访问档、模板预设、引擎兜底。0 = 不限速（合法，不得用 `x or 30` 吞 0）。
    crawl_rate_per_min_default: int = 120

    # 单源内抓取并发上限：detail/list_page/whole_site 三阶段共享。0/1 = 串行；
    # fetch.render（playwright）配置时引擎自动退回串行（renderer 惰性初始化有竞态 + 全局并发 cap=5）。
    crawl_concurrency: int = 8

    # 提交审核 / 敏感字段重审时的自动合规检查整体超时（秒）。
    # run_auto_check 内部多轮网络探测（robots + 可达性 + 选择器），单请求超时兜不住整体：
    # 站点慢/挂起时拖住提交请求，超时后按「检查未通过」处理（拒审），不让请求无限悬挂。
    crawl_auto_check_timeout_seconds: int = 60

    # 爬虫 → 抽取引擎联动开关：True=落库后自动注册数据源 + 触发 schema 索引
    # （闭环接线，爬虫落库表可被 NL2SQL 立即查询）；
    # False=爬虫板块完全独立自洽（默认），落库仅写目标库，不自动注册/索引——
    # 需查询时手动把目标库配为数据源或由后续闭环接线补齐。
    crawl_extraction_link: bool = False

    # 审批流可关（E4）：True=提交合规检查通过后直接置 approved（免人工审批）；
    # False=走完整审批流（默认）——draft→submit→auto_check→pending_approval→approve。
    # 超管可在驾驶舱运行时切换，meta 库持久化覆盖（重启不丢）。
    crawl_auto_approve: bool = False

    # 爬虫运行失败重试（P0 生产加固）：仅对定时触发的运行（trigger=schedule/schedule_retry）生效，
    # 瞬时网络类失败指数退避重试；Quota/配置类失败不重试。0=关闭自动重试（默认行为不变）。
    crawl_retry_max_retries: int = 3          # 链式全局重试上限（跨行累计）
    crawl_retry_base_seconds: int = 120       # 首次退避基数（2^n 指数）
    crawl_retry_cap_seconds: int = 1800       # 退避上限（30 分钟）

    # 真·单行持续任务（2026-09-05）：True=有定时的源，调度/重试轮次复用一条常驻父行
    # （crawl_runs.continuous=1）累加，不再逐轮新建任务行；False=退回旧语义每轮新行。
    # 现存的 continuous 父行在 False 下当静态历史行、不再被复用 —— 这是本特性的回退开关。
    crawl_continuous_schedule: bool = True

    # 跨进程单飞 + 崩溃恢复：running 行超过此小时数视为进程崩溃残留（调度器清扫/新启动放行）。
    crawl_stale_run_hours: int = 24

    # 源删除联动 drop 落库表（B5-A③）：True=删除采集源时，若其 output 配置了落库目标表
    # （output.mode=db 且 target_table 非空），一并 DROP 该目标表（目标数据源内同名表）。
    # 破坏性操作默认关；开启后删源会把落库表数据一并清除（表内还有同源多轮/手动抓取的全部数据）。
    # 快照（crawl_versions）/ 轮次账本仍保留——表删除后版本快照数据照常可导出，只是不再可问。
    crawl_drop_table_on_source_delete: bool = False

    # 爬虫观测指标总开关（P1 可观测性）：False=全部指标降级 no-op（逃生口），默认开。
    crawl_metrics_enabled: bool = True

    # 业务观测指标（P2 可观测性）：NL2SQL 管线质量信号（缓存命中率/修复率/假阳率）。
    # False=全部指标降级 no-op（逃生口）；rate_window 控制派生比率 Gauge 的滑窗秒数。
    business_metrics_enabled: bool = True
    business_metrics_rate_window_seconds: int = 600

    # 智能提取观测指标总开关（B6 可观测性）：False=全部指标降级 no-op（逃生口），默认开。
    extraction_metrics_enabled: bool = True

    # 反爬自适应（P1 #6）：连续 403/429 超阈值 → 源自动暂停 + 冷却自动恢复 + 超管手动恢复。
    # 默认关（零行为变化）；开启后引擎 `_get` 对 403/429 退避，连续 pause_threshold 次终止本轮并
    # 落暂停态（anti_crawl runtime），定时/手动/提取全路径被拦，暂停期结束自动放行。
    crawl_anticrawl_enabled: bool = False      # 总开关
    crawl_anticrawl_pause_threshold: int = 5   # 连续 403/429 多少次触发暂停
    crawl_anticrawl_pause_seconds: int = 1800  # 暂停冷却时长（秒），到期自动恢复
    crawl_anticrawl_backoff_seconds: int = 60  # 单次 403/429 后的退避时长（秒，固定值）

    # JS 渲染取帧稳定化（v0.37）：fetch.render="playwright" 取帧（page.content）前，等 JS 异步数据
    # 落地的最长秒数（有界 networkidle，页面提前 idle 立即返回；预算耗尽不挂死照样返回当前 DOM）。
    # fetch_cfg 缺失 render_wait 键时兜底此值；源级 fetch.render_wait 显式覆盖；显式 0 = 关闭稳定化。
    # 15s 定稿（2026-09-03 v0.37.2）：坏网络/慢接口页首屏 XHR 落地常在 5~15s，5s 会提前截帧拿不到数据；
    # networkidle 到点即回、健康页不受影响；永不 idle 页以 15s 为每页空等上限（引擎另钳 0..30）。
    crawl_render_wait_default: float = 15.0

    # 试抓预览「渲染模式」单请求整次硬墙（v0.37.2）：browser 渲染预览的预算（静态预览仍走 routes
    # _PREVIEW_TIMEOUT_SECONDS=10s）。JS 动态页坏网络下单页 goto+等数据落地可能数十秒——60s 让渲染
    # 预览真正等到数据，而非被 10s 墙误报「目标页响应过慢/渲染过重」；仍受每用户渲染限流(3/min)与
    # 渲染并发(≤5)约束，非无上限。
    crawl_preview_render_timeout_seconds: float = 60.0

    # 内容质量护栏（P1 #7）：跑完一次运行评估 fetched>0 且 produced==0（空产出）等质量信号，
    # 连续 crawl_quality_consecutive 次全空才发告警（rule_id=crawl_quality，源 alerts 渠道）。
    # 任务行 status 保持 success，quality_flags 列标注。0 产出 + 低文本 + 高去重率三个信号可独立开关。
    crawl_quality_min_text_len: int = 50      # 产出文本平均长度低于此值视为「空壳」（0=不判定）
    crawl_quality_consecutive: int = 3        # 连续质量异常多少次触发告警闩锁（empty/low_text/dedup/ratio 任一信号）
    crawl_quality_max_dedup_ratio: float = 0.9  # 内容 hash 去重率高于此值视为重复页 → dedup_high 信号
    crawl_quality_ratio_enabled: bool = False # produced/fetched 比例口径（fetched 混列表页不纯）默认关
    crawl_quality_min_ratio: float = 0.1      # 比例口径启用时 ratio 低于此值 → ratio_low 信号

    # 配额/磁盘巡检（P1 #9）：后台 run_usage_patrol 周期检查，跨过阈值发告警 + 按日去重
    # （platform_settings 落 dedup key：配额带租户+日期，磁盘平台级+日期）。配额 0=无限跳过；
    # 磁盘用分区级 shutil.disk_usage（docker volume 语义正确），crawl_disk_dir 空=project_root。
    crawl_usage_patrol_interval_seconds: int = 300  # 巡检间隔
    crawl_quota_warn_pct: int = 80                   # 每日配额用量百分比预警线
    crawl_disk_warn_pct: int = 85                    # 磁盘使用率预警线
    crawl_disk_dir: str = ""                         # 磁盘检测路径（空=project_root）
    crawl_patrol_channels: str = ""                  # 预警渠道（逗号分隔；空=不告警）

    # 每日自动备份（P0 生产加固）：False=关闭（默认，行为不变）。scripts/backup.py 全量备份
    # meta 库 + 业务库 + data/ 珍贵目录，产物落 backup_dir，保留 backup_keep_days 天。
    backup_enabled: bool = False
    backup_dir: str = "./backup"
    backup_keep_days: int = 14
    backup_hour: int = 3

    # server_dir 数据源允许读取的根目录（为空则禁用该数据源，防止任意文件读取）
    server_dir_root: str = ""

    # 速率限制：每分钟每 IP 最大请求数（0=不限，默认 120）
    rate_limit_per_minute: int = 120
    # ② P1：每分钟每 **API Key** 最大请求数（0=不限，默认 120）。只对带 key 的请求生效，
    # JWT 浏览器用户不受影响（他们不写 scope["api_key_id"]）。
    # 存在意义：MCP 网关把多个外部客户聚合成一个源 IP（客户机 → 网关 → 我们），
    # 只有 IP 维度时所有客户共享同一个配额，一个客户打满则全体遭殃。
    # ⚠️ 与 IP 层共用「回环豁免」的前提是 MCP_LOOPBACK_BASE_URL 仍是回环地址；
    #    若改成容器桥接 IP 或域名，回环请求会被计入 ⇒ 一次工具调用计 2 次，等效配额减半。
    rate_limit_per_key_per_minute: int = 120
    # ② P1：API Key 空置巡检。默认开（渠道为空时静默，等于不打扰）。
    # 🔴 **只告警、永不自动吊销** —— 机器集成可能是季节性的，自动禁用会造成生产事故。
    api_key_patrol_enabled: bool = True
    # 巡检间隔（秒）。默认每天一轮；下限 1 小时（这是「天」级的事）。
    api_key_patrol_interval_seconds: int = 86400
    # 多久没用算「空置」（天）。判据基准 = last_used_at or created_at（新签发的 key
    # 从创建时间起算，否则「刚签发还没接入」会被每轮误报）。
    api_key_idle_days: int = 90
    # 空置告警的发往渠道（逗号分隔；**空 = 不发**，与 crawl_patrol_channels 同惯例）。
    api_key_patrol_channels: str = ""
    # 🆕 P1-3 数据源心跳：定时探活，结果落 `tenants.config["datasources"][i].health`。
    # 默认**开**：只做一次 `SELECT 1`（毫秒级），失败才写告警历史。
    datasource_heartbeat_enabled: bool = True
    # 巡检间隔（秒），默认 15 分钟；**下限 300 秒** —— 更密只会白烧连接，
    # 而且探测本身会占用目标库的连接数。
    datasource_heartbeat_interval_seconds: int = 900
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
    # 日志格式：text=纯文本（默认）| json=结构化 JSON（收紧为 Literal：设错启动即抛，尽早暴露）
    log_format: Literal["text", "json"] = "text"

    # ---- 全局通知配置 ----
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_addr: str = ""

    # 邮件配置（email_schedule.json）里 SMTP 密码的独立加密密钥。
    # 用 Fernet 对称加密替代旧的「JWT secret XOR」——密钥必须与 jwt_secret 解耦：
    # 改 JWT 密钥不破坏已存密码，泄漏 JWT 密钥也不连带泄出邮箱口令。
    # 留空时回退到「带域分隔盐的 jwt_secret 派生」以保证存量部署开箱即用；生产建议显式设置。
    email_encryption_key: str = ""

    # 采集落库正文压缩加密（crawl content_crypt）的独立密钥。
    # 与 jwt_secret / email 键解耦：泄漏任一不连带泄出正文；换钥 = 旧正文解不开（读侧 WARN 返回密文原串），
    # 生产应设为随机固定值并长期锁定。留空回退「带域分隔盐的 jwt_secret 派生」开箱即用。
    crawl_content_encryption_key: str = ""

    # 平台配置（`platform_settings`）里**密钥类字段落库加密**的根钥（V4a）。
    # 🔴 与 jwt_secret / email / crawl 三把钥匙**解耦，且不回落任何派生**：
    #    回落 = 换 jwt_secret 会连带把已落库密钥全变成解不开；也避免"加密键事后补"那个坑。
    # 🔴 缺键时**只有密钥写面不可用**（其余 239 个字段照常），已落库密文 fail-closed。
    # 🔴 一旦写过密钥就**不能换**（旧密文解不开）——换钥必须先走重加密流程（V4c）。
    platform_secret_key: str = ""

    # ---- 成本巡检 ----
    cost_patrol_interval_seconds: int = 120      # 巡检间隔（秒）
    cost_patrol_log_interval_seconds: int = 3600 # 日志打印间隔（秒），0=每次打印
    cost_flush_interval_seconds: int = 5         # 成本记录批量刷盘间隔（秒），默认 5s 收窄窗口

    # ---- 调度 ----
    max_concurrent_tasks: int = 3           # 全局最大并发任务数（0=不限）
    max_concurrent_tasks_per_user: int = 0  # 单用户最大并发任务数（0=不限）

    # ---- 限制与阈值 ----
    sql_fix_timeout: float = 45.0       # 单次 LLM 修复超时上限（s），超时放弃修复明确报错，避免"看似卡死"的静默等待
    sql_fix_enabled: bool = True        # 校验失败后是否允许「LLM 修复」（关 = 只做规则表名修复，⛔ 不是熔断）
    sql_fix_max_retries: int = 1        # 单次请求最多几轮 LLM 修复（1 = 与历史行为逐字节一致；0 等价于关）
    # ── 链路熔断（O-15）：连续失败自动短路，冷却后半开只放一个试探 ──
    # ⚠️ 这不是 sql_fix_enabled 那种「人按的开关」；默认 5 次/60 秒 = 只有已经连续坏掉时
    #    才会提前短路，正常路径逐字节不变。
    nl2sql_breaker_enabled: bool = True      # 查询链路熔断总开关（关=每次照旧各失败一次）
    nl2sql_breaker_failures: int = 5         # 连续几次失败后跳闸（llm / execution 各自计数）
    nl2sql_breaker_cooldown: float = 60.0    # 跳闸冷却秒数，到期后半开只放一个试探
    # ── 🆕 研判图谱（实体关系检索 v0.3，`entity_graph/`）──
    # 🔴 四个键决定的是**成本与圈层大小**，不是业务口径。读点全部在**每次请求**现读
    #    （`api/routes_entity_graph.py`）⇒ 改完即生效，⛔ 不用重启。
    # 请求体可带 `depth`/`steps`，一律夹到 `[1, max_*]`（超限收敛并回 `clamped`，⛔ 报错）。
    # 默认值取 5/10 的理由（2026-11-29 用户调整；原 2/8）：一步 = 一次模型生成 + 一次 SQL；
    # 现场研判要「种子 → 一跳 → 二跳 → 再回连」并带上几条旁支，8 步常常查不完就停。
    # 8/30 是平台上限：30 步 ≈ 30 次生成，是单次请求的成本红线 —— 再抬要先问成本。
    # ⚠️ 这两个数只是**出厂默认**；空间若在「平台配置」里存过覆盖值，仍以覆盖值为准。
    entity_graph_default_depth: int = 5     # 请求未指定跳数时的默认值
    entity_graph_max_depth: int = 8         # 平台允许的最大跳数
    entity_graph_default_steps: int = 10    # 请求未指定步数时的默认值
    entity_graph_max_steps: int = 30        # 平台允许的最大步数（硬上限，防止无限取数）
    # 🆕 P1：条件研判的「先聚合、再从证据最强的若干个对象展开」。
    # 只进**提示词**（模型据此写 SQL 的 LIMIT），不是程序侧硬截断 —— 硬截断会把
    # 聚合步的统计数字改小，而那正是条件研判要看的结论。
    entity_graph_top_k: int = 10            # 条件聚合后最多展开几个对象
    # 🆕 P1：custom 边上限从 `graph.py::MAX_CUSTOM` 抬成平台可配（默认仍是 20）。
    entity_graph_max_custom_edges: int = 20  # 单次查询最多几条自定义关系
    # 🆕 P1：并行独立步。0 = 关；默认 **5**（2026-11-30 用户拍板）；开 = 一次可输出
    # 至多 N 步互不依赖的批次，批内 SQL 有界并发。N 同时是「一批最多几步」与线程上限，
    # 代码里再夹到 `runner.PARALLEL_HARD_CAP`（20）—— 多条 SQL 同时打业务库，
    # 20 是压测上限，不是建议默认；默认 5 兼顾收益与 2C4G/MySQL 连接池。
    entity_graph_max_parallel_steps: int = 5
    # 🆕 B2 领域包：平台默认用哪套画图口径（节点类型 / 关系词表 + 体检表清单）。
    # 租户可在 `Tenant.config["entity_graph"]["pack"]` 覆盖（一个租户一个演示场景）。
    # 🔴 值必须是 `entity_graph.domain_pack.DOMAIN_PACKS` 里登记的 id；未知 id 只记
    #    warning 并回落默认包 —— ⛔ 不能让一个拼错的配置把研判图谱整体关掉。
    entity_graph_pack: str = "public-security"
    # 🆕 E4 提示词灰度：**每次请求**读一次，未知值回落 `v1`（⛔ 不报错、不关模块）。
    # v1 = 引入灰度前的提示词，逐字节不变 ⇒ 默认值与不配这个键等价。
    # `done.prompt_version` 报的是**真正生效**的版本（回落后的值），不是这里写的值。
    entity_graph_prompt_version: str = "v1"
    # 🆕 E5 节点标签：按领域包自带规则给图上节点打「涉诈/风险」标（高频通话等）。
    # 每次请求现读；关掉只是不判标签，研判本身照跑。缺键 = **开**。
    # 🔴 阈值属于平台口径（随包下发），租户只能整体开关，⛔ 不能改数字。
    entity_graph_labels: bool = True
    # 🆕 E7 实体归一：启用哪几条判等规则（逗号分隔；规则本身与阈值由领域包声明）。
    # 每次请求现读；**空串 = 关**（⛔ 缺键不要关：默认值就是三条全开）。
    # 🔴 顺序由**领域包**决定（证件号 > 号码 > 姓名+生日），这里只决定"开哪些"，
    #    写反顺序不会改变优先级 —— 免得管理员配一次顺序把强规则挤到后面。
    entity_graph_merge_rules: str = "id_card,phone,name_birth"
    # 🆕 S5 全库串并挖掘：**不再挂在图谱运行上**（2026-12-01 解耦）。
    # 触发只来自 `entity_graph/similarity_mine.py` 的显式配置 / 定时 / 「立即挖掘」。
    # 单次最多读多少起案件做相似度。超出 ⇒ 整块降级为 `too_many_cases`（⛔ 采样：
    # 抽一批算完再报「全量」会把簇的规模说小，且没有任何地方会报错）。
    entity_graph_similarity_max_cases: int = 2000
    # 单次最多返回多少个候选簇（按簇排序截断）。默认 **100**；**0 = 不限**。
    # 阈值已经先筛过一轮，这里只是返回体量的成本旋钮，⛔ 不是质量阈值。
    entity_graph_similarity_max_clusters: int = 100
    # 🆕 相似度口径档位：`v7`（默认，五槽位）/ `v6`（旧八维，可显式回落）。
    # v7 会把 `text` 权重**丢弃**（⛔ 不再当独立维），只保留结构/抽取子信号。
    # 🔴 2026-12-02 用户拍板默认切 v7：抽取覆盖不足或未标定时召回会变，
    #    上线后必须盯簇数/误并；要复现旧结果把本项改成 `v6`。
    entity_graph_similarity_profile: str = "v7"
    # 🆕 逃生通道：共享强标识（手机/账户/卡/设备）豁免时间+空间，保留类型门。
    # 默认关；打开后每案多 4 次标识查询（分批 IN），且会改变候选簇。
    entity_graph_similarity_escape: bool = False
    # 🆕 v7 文本否决（2026-12-02 用户拍板默认开）：五槽位不算 text 权重，
    # 但两段正文明显不同时不靠剩余维硬凑成边；缺文本 ⇒ 不否决。
    # 🔴 .55 是起点，必须用真实案对看误杀后再调；embedding 不可用时退 bigram。
    entity_graph_similarity_text_guard: bool = True
    entity_graph_similarity_text_guard_min: float = 0.55
    # 🆕 簇级模型说明（2026-12-02 用户拍板）：聚完簇只对**簇**调模型写
    # 「为什么判为同一串案线索」，150~300 字；失败/超预算回退规则文案。
    entity_graph_similarity_cluster_narrative: bool = True
    entity_graph_similarity_cluster_narrative_max_clusters: int = 100
    entity_graph_similarity_cluster_narrative_concurrency: int = 5
    # 🆕 S4 兜底维（2026-12-02 用户拍板）：只对 eps 附近的边调 LLM 精判；
    # same ⇒ 按权重抬分并保证过 eps，different ⇒ 删边，失败 ⇒ 保留原分。
    entity_graph_similarity_fallback: bool = True
    entity_graph_similarity_fallback_margin: float = 0.05
    entity_graph_similarity_fallback_weight: float = 0.10
    entity_graph_similarity_fallback_max_pairs: int = 100
    entity_graph_similarity_fallback_concurrency: int = 5
    # 🆕 凝聚校验闸门：`off` 只保留字段 / `mark` 标 review_required（默认）/
    # `drop` 直接从候选簇里剔除。标定前默认 mark，⛔ 静默拆簇。
    entity_graph_similarity_cohesion_gate: str = "mark"
    # 🆕 每案保留多少条最强候选边（召回/性能旋钮；0 = 不限）。默认 5，
    # 需用真实复核案对标定；⛔ 为省时间盲目调小，真同伙可能排在 top5 之外。
    entity_graph_similarity_max_pairs_per_case: int = 5
    # 🆕 文本来源策略：`auto`（默认，按包声明 COALESCE/兜底）/
    # `require_report`（所有案件都必须有报案正文，否则本次整块拒绝）。
    entity_graph_similarity_text_policy: str = "auto"
    # 🆕 概要模型兜底：`off` / `auto`（规则不达标才调）/ `always`。
    # `auto` 不会在规整数据上白调；生产口语化长文才触发。
    entity_graph_similarity_summary: str = "auto"
    entity_graph_similarity_summary_max_cases: int = 2000
    entity_graph_similarity_summary_concurrency: int = 5
    # 🆕 S3 隐性特征抽取（LLM 抽「字段装不下」的手法特征）：默认**开**，
    # 租户可在 `Tenant.config["entity_graph"]["similarity_implicit"]` 覆盖。
    # 🔴 只在**全库挖掘**跑到时才读；图谱查询不会触发。
    # 与动作抽取同时开启时合并成一次模型调用（见 combined_features）。
    entity_graph_similarity_implicit: bool = True
    # 单次最多抽多少起案件。案件数**超过就不抽**（0 次调用，状态 `skipped_budget`），
    # ⛔ 抽前 N 起再因「不全」丢弃（白花钱）；也⛔ 部分合并（见 implicit_features 抬头）。
    # ⚠️ 2000 是成本上限：每案一次模型调用，打开隐性特征前先确认预算。
    entity_graph_similarity_implicit_max_cases: int = 2000
    # 隐性特征并发（1~20，默认 5）；每案一次模型调用，打开前注意预算。
    entity_graph_similarity_implicit_concurrency: int = 5
    # 动作 + 隐性特征合并抽取的缓存 TTL（秒）；Redis 不可用时降级进程内。
    entity_graph_similarity_feature_cache_ttl: int = 2592000
    # 🆕 v5 动作指纹（LLM 抽骗子要求受害人做的有序动作 → 独立 `action` 维）：
    # 默认**开**（用户 2026-11-30 拍板）。租户可在
    # `Tenant.config["entity_graph"]["similarity_action"]` 覆盖。
    # 🔴 只在**全库挖掘**跑到、且领域包声明了 `action` 维时才抽。
    entity_graph_similarity_action: bool = True
    # 单次最多抽多少起案件。超过 ⇒ **整批不抽**（0 次调用，状态 `skipped_budget`）；
    # 默认 2000（与 `entity_graph_similarity_max_cases` 同档，覆盖当前演示库 1162 起）；
    # 0 = 不限（仍受相似度案件上限约束）。
    entity_graph_similarity_action_max_cases: int = 2000
    # 同时在途的动作抽取调用数（夹在 1~20；默认 **5**，2026-11-30 用户拍板）。
    # 全库 558 起约 7~8 分钟；20 是压测上限，会直接并发打模型，注意供应商限流。
    entity_graph_similarity_action_concurrency: int = 5
    # 🆕 重点人员布控定时评估（批 3）：0=关闭；默认 3600 秒（每小时一次）。
    # 只读人员索引 + 写命中；不会拉取/改写客户业务库，也不下发外部系统。
    investigation_control_evaluate_interval_seconds: int = 3600
    # 🆕 S8a 案例知识 RAG（确认并案 → 草稿 → 人审入库）：平台总开关，默认**关**。
    # 租户可在 `Tenant.config["entity_graph"]["case_knowledge"]` 覆盖（布尔）。
    # 🔴 缺键 = **关**：关闭态**零写入**（连草稿行都不建）、检索端点 404。
    # 读点在每次请求（`entity_graph/case_knowledge.py::switch`）⇒ 改完即生效。
    entity_graph_case_knowledge: bool = False
    # 🆕 E8 运行台账：每次研判跑完落一条「统计 + 步骤摘要」（结果图仍不落库）。
    # 缺键 = **开**；写台账 fail-soft（旁路遥测，⛔ 不许打断 SSE 流）。
    entity_graph_runs_enabled: bool = True
    # 步骤摘要里是否落 SQL 原文。默认**关** —— 台账受众比请求方广，
    # SQL 带业务表名与常量；要排查再临时打开。
    entity_graph_run_keep_sql: bool = False
    # 保留天数；0 = 不清理（历史是 feature）。写入时顺手清本租户过期行。
    entity_graph_run_retention_days: int = 30
    # 🆕 2026-11-29 研判预警流：`inv_alerts` / `inv_alert_hits` 的保留天数
    # （0 = 不清理）。写入时顺手清本租户过期行 —— 与台账同一手法，不需要后台任务。
    entity_graph_alert_retention_days: int = 90
    entity_graph_alert_hit_retention_days: int = 30
    # 🆕 数据源探测流水 `inv_ds_probes` 的保留天数（0 = 不清理）。
    entity_graph_ds_probe_retention_days: int = 7
    upload_max_batch: int = 20          # 知识库上传单批最大文件数（文件/文件夹模式共用，.env UPLOAD_MAX_BATCH）
    sse_rows_cap: int = 500             # SSE 流式响应行数截断
    extraction_raw_response_limit: int = 5000  # 智能提取结果保存的模型原始输出最大字符数；空或 0 = 不截断（.env EXTRACTION_RAW_RESPONSE_LIMIT）
    # 智能提取任务/结果台账 TTL（天，B5-A④）：超期收尾的 extraction_tasks/extraction_results 由
    # 后台每日清理。0=关闭清理（默认，历史是 feature）。开启后仅删非活跃任务（非 periodic 常驻），
    # 其落库业务表数据（固定 target_table / 自动表）不动——自动表另行按下方 TTL 清。
    extraction_tasks_ttl_days: int = 0
    # 自动结果表 TTL（天，B5-A④）：extraction 无固定 target_table 时每日建 extract_result_{YYYYMMDD}
    # 自动表，超期旧表由后台每日 DROP。0=关闭清理。默认 30 天——自动表每日新增，需定期回收；
    # **只删自动表**（前缀 extract_result_ + 8 位日期），固定 target_table / 用户建的业务表绝不误删。
    extraction_auto_table_ttl_days: int = 30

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
    audit_max_entries: int = 5000       # 审计日志最大条数（**每租户计数上限**，与下面那条并存）
    # 🆕 P0-3：审计日志的**时间**保留（天，默认 30，2026-10-23 拍板）。
    # 🔴 计数上限与时间保留是**两把锁、都要有用**：计数上限只兜"一个活跃租户涨到 5000 条"，
    #    治不了"很多租户 × 长期低速增长"；反过来时间保留治不了"一天灌 10 万条"。
    # 🔴 **`0` = 关闭清理，是合法值，⛔ 不得写 `or 30` 吞掉**（同 `agent_retention_days` 的教训）。
    # ⚠️ 这是个**删数据**的开关且默认开 ⇒ 首次真的删掉行时额外记一条 WARNING
    #    （见 `background.py::_audit_retention_once`）。
    audit_retention_days: int = 30
    # 进程级清理总开关（默认开）。关掉时**连循环都不进**（仿 `agent_retention_enabled`）。
    audit_retention_enabled: bool = True
    # 清理循环的日闸间隔（秒）。下限 1 小时（这是个「天」级的事）。
    audit_retention_interval_seconds: int = 86400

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
    # ---- B3 会话 httpOnly cookie（浏览器主通道；Authorization header 仍兼容自动化/测试/脚本）----
    # 凭据收敛进 httpOnly cookie → JS 不可读，消掉「XSS → 盗 localStorage token」主链路；
    # EventSource 同源自动携带 → SSE 不再需要 ?token= URL 传参（middleware 已移除该兜底）。
    auth_cookie_enabled: bool = True        # 登录/换租户/改密/续期响应自动 Set-Cookie
    auth_cookie_name: str = "octoever_session"
    auth_cookie_secure: bool = False        # 反代 TLS/HTTPS 部署置 True（否则 http 内网收不到 secure cookie）
    auth_cookie_samesite: str = "lax"       # lax | strict | none（单主机自托管 Lax 已挡跨站 fetch 携 cookie → CSRF 免疫）
    auth_cookie_max_age_hours: int = 24     # 与 jwt DEFAULT_EXPIRE_HOURS 同拍；中间件滑动续期时滚动刷新
    # 租户配置: {"tenant_a": {"database_url": "postgresql://..."}}
    # 为空则所有用户共享默认数据库
    tenants: str = ""

    # ---- SSO / OIDC 单点登录 ----
    # provider: generic=标准 OIDC(discovery+id_token 验签)；feishu/lark=飞书式(显式端点+userinfo 拉身份，无 discovery)
    sso_enabled: bool = False
    sso_provider: str = "generic"
    sso_oidc_issuer: str = ""           # generic 模式必填；feishu/lark 无需
    sso_client_id: str = ""
    sso_client_secret: str = ""
    sso_redirect_uri: str = ""          # 空 → 按 request.base_url 自动推导
    sso_scope: str = "openid profile email"
    sso_auto_create_user: bool = True   # SSO 首登且账号不存在时自动建号（业务侧免等待）
    sso_default_role: str = "viewer"    # 自动建号的默认角色
    sso_default_tenant: str = "default" # 自动建号的默认租户
    sso_email_domain: str = ""          # 可选白名单（如 "@company.com"），不匹配拒绝自动建号
    sso_label: str = "企业 SSO"         # 登录页按钮文案

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parent.parent.parent

    @property
    def mcp_allowed_hosts_list(self) -> list[str]:
        """`mcp_allowed_hosts` 的 CSV 展开，去掉空项。

        🔴 **过滤空串是必须的**：`allowed_hosts` 里混进一个 `""` 不会报错，
        但会让 SDK 的 host 校验多一条永远匹配不上的规则，掩盖配置写错这件事。
        `"*"` 也一并剔除 —— SDK 没有通配，留着它只会让人误以为配了「全放行」。
        """
        raw = [h.strip() for h in (self.mcp_allowed_hosts or "").split(",")]
        return [h for h in raw if h and h != "*"]

    @property
    def mcp_loopback_url(self) -> str:
        """MCP 工具回环调用的基址（无尾斜杠）。**与同名字段是两个东西**：字段是
        用户在 .env 里填的原始值（可能为空串），本属性是展开后的可用地址。

        留空回落到 `http://127.0.0.1:{api_port}`。**刻意不回落 `api_host`** ——
        它是绑定地址（`0.0.0.0`），不是可连接地址。
        """
        v = (self.mcp_loopback_base_url or "").strip().rstrip("/")
        return v or f"http://127.0.0.1:{self.api_port}"


# 全局单例
settings = Settings()
