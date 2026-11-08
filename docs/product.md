# 产品与平台能力

> 把 `docs/` 下 14 份产品/平台能力设计稿压成这一份。**只压缩，不创作**：阈值、默认值、字段名、端点路径照原文。
> 状态：多数已落地（截至 2026-10-23，部分未提交）。`nl2sql-commercial-gap-analysis.md` 是草案、**未开工**；`module-assessment.md` 是**过期快照**，分数不能当现状。
> 红线集中在 §6：🔴 = 必须遵守，🔴🔴 = 违反会静默出事。

---

## 1. 模块地图

### 1.1 有哪些业务模块

| 模块 | key | 干什么 | 端点归属 |
|---|---|---|---|
| 数据问答 | `nl2sql` | 自然语言转 SQL、执行、导出、报表 | 没有统一前缀，逐条枚举 |
| 信息提取 | `extraction` | 按模板从文本/文件里抽字段 | `/api/v1/extraction/` |
| 爬虫采集 | `crawl` | 抓站点、解析、落库 | `/api/v1/crawl/` |
| 智能调度 | `agent` | 工具编排、多轮任务、长期记忆 | `/api/v1/agent` |

判据分两层，别混：

- 进不进业务口径：看有没有 **`record_type`** 业务流水。
- 给不给能力开关：看**有没有自己的屏、有没有用户动作、能不能整块关掉**。

所以两个集合不相等：`RECORD_TYPES` 有 5 项（`extraction` / `nl2sql` / `crawl` / `agent` / `agent_memory`），`MODULE_TYPES` 只有 4 项。差的是 `agent_memory`（长期记忆）——纯后台花销，没有屏也没有用户动作，只该出现在计费口径里。

> 2026-10-06 踩过：能力开关原本直接从 `RECORD_TYPES` 派生，长期记忆一上线，界面凭空多出一个「开关」，点了没有任何效果。这就是**假开关**。

### 1.2 能力开关怎么工作

| 环节 | 做法 |
|---|---|
| 存哪 | `tenants.features`，JSON 列，可空，ORM `default=dict` |
| 怎么读 | `features_of()`：`{k: bool(raw.get(k, True)) for k in MODULE_KEYS}` |
| 缺键 | **一律当开**（唯一正确的默认值） |
| 缓存 | `get_features()`，TTL `45.0` 秒；另有 `invalidate_features()` |
| 服务端拦 | `require_module(name)` 依赖 ⇒ HTTP 403 |
| 执行层拦 | 三个咽喉：`run_pipeline`（问答）、`launch_run`（爬虫）、`run_task`（提取） |
| 路由归属 | `MODULE_ROUTES` + `matches_module()`：精确匹配，或「前缀 + `/`」的段边界 |
| 永不加闸 | `/health`、`/system`、`/admin/` |
| 写接口 | `PUT /api/v1/admin/tenants/{id}`，**按键合并** |
| 写界面 | `/user?tab=spaces`（唯一入口；`/spaces` 只是 307 跳转到它） |
| 门户读法 | `features[mod] === false`；读失败即放行 |

`MODULE_ROUTES` 的真实内容：

- `crawl` → `/api/v1/crawl/`
- `extraction` → `/api/v1/extraction/`（归属用前缀，**挂闸仍逐端点**）
- `nl2sql` → 显式枚举：`/api/v1/query`、`/query/stream`、`/execute`、`/execute-curated`、`/export`、`/format-sql`、`/polish-text`、`/generate-report`、`/analyze`、`/schema`、`/schema/index`、`/schema/profile`、`/schema/preview/`
- `agent` → `/api/v1/agent`

### 1.3 关掉之后会发生什么

- 新任务不再产生。
- 接口返回 403，**不是 500**。
- 历史数据原样保留；在跑的任务跑完。
- 已启动的重试链会继续跑：默认 3 次、退避上限 1800 秒 ⇒ **最长约 1 小时**才彻底安静。
- 续跑入口必须放行（D2：重试不算新任务）：`resume`、`dequeue`、`retry`。其中 `retry` 是死值（`retry_failed` 不走 `run_task`）；真正会卡死的是 **`dequeue`** —— 关闭前已排队的任务不 `dequeue` 就永远 pending。

### 1.4 过期快照提醒

`module-assessment.md` 头部自己写着：**2026-08-27 的快照，不能当待办清单用**。2026-09-24 复核时，它列的 5 条 P0 已全部修完；P1/P2 **没有复核**。里面 17 个模块的评分（核心 NL2SQL 9/8/9、告警 6/6/6 之类）只是历史参考，**不是现状**。

---

## 2. 数据治理

四条线互不替代：看得见（数据地图）、说得清（分级 + 字段标注）、管得住（RLS）、扛得住（成本防护）。另加一条字典治理，服务的是对外交付。

### 2.1 数据地图（P1b）—— 看得见

- 端点：`GET /admin/datasources/{ds_id}/catalog?db_name=&refresh=0`，复用已有内省缓存。
- 只读：**不执行 `COUNT(*)`、不抽样、不写任何库**。
- 表范围只按问答用的白名单；管理员想看全部，先改表范围，**地图里没有「显示全部」后门**。
- 引用识别用**标识符边界匹配**，不走 SQL AST：`orders` 不能命中 `orders_archive`。
- 引用统计失败显示「—」，**不显示 0**（未知 ≠ 零）。
- 大库截断到 500 张表；只有 `refresh=1` 才重新内省；内省走 `asyncio.to_thread`。
- 入口：数据源管理 → 每行「目录」→ 弹层 `ds-catalog-modal`。

### 2.2 分级台账（P2a）—— 说得清「敏不敏感」

- 存储：`data/{tenant}/data_levels.json`，**与 `masking.json` 分文件**。
- 级别：`public` / `internal` / `sensitive` / `core`，外加 `""` = **未分级**。
- 接口：`GET` / `POST /masking/levels`，权限门 `masking_config`。
- 统计口径：`共 N 列 · 已分级 M · 未分级 N-M · 敏感未脱敏 K`。K 是本能力最直接的价值——把「说了要管、其实没管」的列当场列出来。
- v1 只展示与统计，**不改任何出口行为**：pipeline 的脱敏逻辑一字不动。
- 不做表级继承（一张「案件表」里也有公开的行政区划代码）；不做自动检测（正则认得出手机号，认不出「核心」）。
- 未分级必须显示「未分级」并单独计数，**绝不回落成 `public`**。

### 2.3 字段标注（P0-4）—— 说得清「是什么值」

- 存储：`data/{tenant}/column_annotations.json`，**与分级、脱敏都分文件**。
- 三个字段：`description`（业务含义，优先于库注释）、`enum_values`（已知取值）、`range{min,max}`（值域，**字符串**）。
- 三条写规则：三项全空 ⇒ 删掉该列（列全空连表键一起删）；值域不做数值校验；文件解析失败按「没有标注」处理，**再保存一次是唯一恢复路径**。
- 已知边界：键是**表名、不带库名** ⇒ 同名列跨库共用标注，MySQL 多库里两个 `orders` 会互相覆盖。登记为已知限制，未修。
- 落盘上限：单字段枚举 500、描述 500 字、总字符 4000（超出整条丢弃并 WARNING）。
- 提示词注入三条：只注入本次 schema 里出现的表；没有标注就返回空串（提示词逐字节不变，前缀缓存不失效）；枚举单字段截到 50 并提示总数（`MAX_ENUM_IN_PROMPT`）。
- 接口：`/api/v1/column-annotations`（+ `/export`、`/import`、`/lint`），门 `masking_config`。路径**不叫** `/annotations`——那个被 NL2SQL 标注先注册了。
- CSV 表头：`table,column,description,enum_values,range_min,range_max`；枚举格是 JSON 数组，也接受 `paid|refunded`；带 BOM；上限 2 MB；导入一次落盘；空记录 = 清除；本来没有的算 `skipped`；错误必须带行号（从 2 起）。
- 体检三条（只报告、不阻断）：`enum_breaking_char`（取值含 `/` 或换行）、`enum_over_prompt_limit`（>50）、`range_inverted`（min/max 都是数字且 min>max）。
- 界面：编辑器**贴在被点的那一列正下方**，不是挂在整张表末尾。

### 2.4 行级权限 RLS —— 管得住

- 存储：`data/{tenant}/rls_policies.json`（无表、无迁移）。
- 规则字段：`datasource`（**必填**）、`db`、`table`、`column`、`op`（`=` / `in` / `like` 前缀）、`source`（`user` / `role` / `tenant` / `user_attr` / `literal`）、`key`、`values`、`on_missing`（`deny` 默认 / `empty`）、`enabled`。单规则取值上限 `RLS_MAX_VALUES = 500`。
- 注入点：pipeline **Step 6.9**，SQL 选定之后、执行之前；且必须在**缓存写入之前**。缓存/历史/语料/评估集一律存未注入的原始 SQL。
- 已覆盖：`/execute`、`/execute-curated`、`/schema/profile`。**未覆盖**：`/schema/preview`、DML 审批链。导出不需要（导出的是已执行结果）。
- fail-closed 按命中规则生效：文件不存在 = 不过滤；JSON 坏 = 全拒；`on_missing=deny` = 403；`empty` = 恒假谓词；覆盖率不足 = 403 `RLS_COVERAGE`。
- 接口：`GET /rls/policies`（门 `masking_config`，60）、`PUT /rls/policies`（门 `system_config`，100，必须带 `enabled` + `rules`，**文件损坏时唯一恢复路径**）、`POST /rls/preview`（只读 dry-run，不 import 执行器）。
- 评估回放：`eval_mode=True` ⇒ super_admin 绕过，`rls_mode="bypass_eval"`、`audit_enabled=False`。绕过是显式开关 + 审计，不是隐式。

### 2.5 查询成本防护（P0-2）—— 扛得住

定位：拦住「一条 `SELECT * FROM 大表` 把数据库打满」。**不是**优化器，**不是**权限机制。

- 三条**同时**成立才拦：① EXPLAIN 里有全表扫描节点；② 该节点估算行数 ≥ 阈值；③ 语句**根节点**没有 `WHERE` / `HAVING` / `LIMIT`。
- 判定顺序：方言支持 → 配置开着 → 根节点过滤（纯 AST，不连库）→ EXPLAIN。过滤判定在前，绝大多数查询零额外往返。
- fail-open 四类：EXPLAIN 失败、方言不支持、估算行数未知、SQL 解析失败。全是**放行**，但失败是静默的 ⇒ 必须盯 `query_cost_guard_failopen_total{tenant_id, dialect}`。
- 平台默认：`QUERY_COST_GUARD_ENABLED=true`、`MAX_SCAN_ROWS=5_000_000`（`0` / 负数 = **关**）、`EXPLAIN_TIMEOUT_MS=2000`、`WHITELIST` 空。
- 租户覆盖：`Tenant.config["query_cost_guard"]`，可写 `enabled` / `max_scan_rows` / `whitelist`。缺键回落**平台值**；白名单是**并集**（租户只能加）。
- 出口：用户文案 `查询已被成本防护拦截：<原因>`；审计只存 `sql_hash`；指标 `query_cost_guard_blocked_total{tenant_id, table}`。
- 边界：`/schema/preview` 不受防护；开了 RLS 的数据源上，注入的 `WHERE` 会让 `is_filtered()` 判成「有过滤」⇒ 成本防护不生效；租户覆盖没有界面。

### 2.6 语义字典治理（P1a）—— 对外交付

- 指标字典补可选字段：`owner`（String(64)）、`version`（String(32)），以及可选的 `standard_code` / `effective_at` / `source`。
- 这些字段**只进 `to_dict()` 与字典接口，绝不进提示词**（`_build_prompt` 是白名单式拼装，只有 `name` / `expr` / `default_table` / `default_filter`）。
- 体检：`GET /semantic/lint`，错误码 `no_expr` / `no_table` / `table_out_of_scope` / `bad_expr` / `dup_code` / `no_owner` / `no_definition`。**只报告，不阻断发布**。
- 导入：默认草稿（`published=false`）；导入前必须预览（新增/覆盖/跳过各多少条）；不导入凭据、脱敏、分级、`tenant_id`。
- 三腿同构：ORM + alembic（revision `d1e2f3a4b5c7`）+ `ensure_semantic_metric_standard_columns`。判据是「在没有 `alembic_version` 的库上启动新代码，功能可用」。

### 2.7 治理明确不做什么

⛔ 不新增「数据治理」模块；⛔ 不做元数据中心 / 全链路血缘；⛔ 不做审批流；⛔ 不做定时质量任务；⛔ 不做信创适配；⛔ 不做自动分级；⛔ 分级不塞进 `masking.json`；⛔ 治理字段不进提示词；⛔ 业务字典不加新权限门（「已发布 + `visible_roles`」就是边界）。

---

## 3. 对外集成

### 3.1 API Key（对外凭据）

一句话：给机器客户端一把**长期有效、可单独吊销**的凭据。JWT 天生只能满足前者。

| 项 | 结论 |
|---|---|
| 形态 | `Authorization: Bearer oct_…`，值 = `secrets.token_urlsafe(32)` |
| 存储 | `ApiKey` 独立表（`models/core.py`）：`id String(12)` 主键、`key_hash String(128)` 唯一、`key_prefix String(16)`、`scopes` 可空、`expires_at` 空 = 永不过期、`revoked_at` |
| 哈希 | **sha256**，不是 bcrypt；只存哈希；明文只显示一次 |
| 绑定 | **必须绑真实 User 行**（架构逼出来的，不是「更稳妥的选择」） |
| 租户 | 单租户；`key.tenant_id` 必须 ∈ 用户可访问租户 |
| 插入点 | `extract_token` 之后、`verify_token` 之前 |
| 校验 | 6 步：哈希命中 → 未吊销 → 未过期 → User 仍存在 → 租户匹配 → （**不校验** `token_version`） |
| 缓存 | 不缓存，每请求实查 |
| 吊销 | 置 `revoked_at`，**只影响该集成**；同一用户的 JWT 会话与其它 key 全部无感 |
| 管理面 | `/user?tab=api-keys`，自包含在 `user.html`；路由 `/api/v1/admin/api-keys` |
| 安全 | 必须 HTTPS；key 不进 URL；建 key 时 role ≤ 创建者；审计不记明文 |

### 3.2 通知渠道分层（租户级 / 个人级）

目标：把通知渠道从「平台单例」改成租户级 + 用户级两层，并补上原本缺失的**受众**概念。

| 层 | 职责 | 落地 |
|---|---|---|
| ① 渠道类型 | `wecom` / `feishu` / `email` / `webhook` / `sms` | 平台常量，不可配 |
| ② 渠道实例 | 谁的机器人、谁的 SMTP、谁的短信签名 | `alert_channels`，主键改为 `id`，加 `owner_user_id DEFAULT ''`，唯一键 `(tenant_id, owner_user_id, type)` |
| ③ 受众 | 这条告警发给谁 | 订阅表 `alert_subscriptions`（`target_type` = `rule` / `source` / `cost_model`）+ 发起人自动种子 |
| ④ 引用方 | 提取规则、爬虫源、成本模型、巡检 | 继续按**类型**引用，调用点语法一行不改；运行时由 `resolve_instances()` 解析成实例并按 id 去重 |

- 叠加，**不是替换**：租户级 + 个人级都发。
- 个人级没配 = `skipped`，**绝不回落**平台串。
- 个人邮件只覆盖 `to_addrs`，其余沿用。
- `owner_user_id` 用空串 `''` 而不是 `NULL`（MySQL 唯一索引里 NULL 互不相等）。
- 巡检渠道租户级化：额度类巡检规则按租户懒建行（`ensure_patrol_rule`）；磁盘类仍留在平台。符号 `rule_id` **不是**规则行主键（`String(12)`）；写侧护栏 `_protect_patrol_fields` 是唯一正确性边界。
- 凭据往返：`_HIDDEN_CONFIG_KEYS` + `_preserve_hidden_credentials()`；提交里缺这个键 = 保持原值。

---

## 4. NL2SQL 质量

### 4.1 效果评估 v1（已落地，v0.183.0）

- 正确率判据：**结果行多重集相等**（同值同重），再人工抽查。列是否对得上单独记在 `cols_match`。
- 预期就是错的条目排除在外。**正确率分母 = 可判定条目**；分母为 0 时 `accuracy=None`，**不是 0**。
- 回放必须 `record=False` + `eval_mode=True`，关掉：历史/审计/会话、缓存读写、few-shot 自动入库、解读/追问/解释、空结果诊断、LLM 语义置信度校验。
- 五张表，含 `nl2sql_eval_reviews`；评估数据不走 30 天 TTL。
- 3 路候选是默认；1 路与 3 路**不可比**（`config_snapshot` 里记着配置）。
- 状态：`ok` / `failed` / `unrecorded`。**报错文本优先于「已执行」**（有 25 个这样的轮次）。
- 采纳要幂等，且**必须把数据源钉进评估集**（以后数据源不匹配 → 400）；拒绝只存决定。
- 一个评估集同时只能跑一批（409）；并发闸**落库**，判活看 60 分钟内是否启动，否则自动置失败且不写 accuracy。
- 待标注用减法时必须 `NOT EXISTS`，不能用 `NOT IN`。
- 入口：`/dashboard` 质量块右上角 → `/nl2sql-eval`（admin / super_admin）。

### 4.2 商用差距对照（草案，未开工）

自评：语义治理 ~70%、推理 ~90%、安全 ~65%（最大差距）、可观测 ~85%、集成 ~75%。

| 优先级 | 事项 | 估工 |
|---|---|---|
| P0 | RLS | 8–12 天 |
| P0 | 成本防护 | 4–6 天 |
| P0 | 审计敏感命中 | 2–3 天 |
| P0 | 字段标注 | 8–10 天 |
| P1 | 提示词版本 / 灰度 | 3–5 天 / 3–5 天 |
| P1 | 数据源心跳 | 2–3 天 |
| P1 | 慢查询 / 拒绝量 | 2 天 |
| P2 | NL2MQL2SQL | 20+ 天 |
| P2 | Hive / Doris | 8–10 天 |

非目标：完整 ETL 血缘、定时质量、多源整合、元数据中心 / 网关。顺序：RLS → 成本防护（审计同批）→ 字段标注单独一批。**这四件 P0 后续都落地了**（见 §2）。

### 4.3 few-shot 语料链路

链路：收藏 → 发布 → 入库 → 检索命中 → 回流。

- **索引是尾沿**（核心顺序不变式）：入库时先写 DB、最后写向量；删除时先删向量、最后删 DB。
- 「认领」用标签 `fav:<fav_id>`，不用 `md5(question+sql)` 的 id（内容一变 id 就变）。
- 发布门槛 `library`（40），写入语料门槛 `template`（60）。非静默：前端六种状态（ingested / indexed:false / skipped 等）。
- 校验：语法错硬拦（400）；表/字段不在白名单只警告，打 `unverified` 标签。
- 检索闸（第五轮，默认关）：policy 层默认 `human_only=True`、`min_similarity=0.5`；retriever 层默认关；过采样 `max(top_k*10, 50)`；参数名 `fewshot_human_only`，**不拿 `record` 当「这是用户提问」**。
- 回写只在 `published=True` 时发生；`PUT /examples/{id}` 复用旧 id；空 question / 空 SQL → 400。
- 分页与展示：`GET /examples` 的 `source` 有 `curated` / `auto_agent` / `auto` / `manual`，外加 `unknown`；没有 `created_at` 字段，只能显示「收藏于」。
- 界面：语料是语义层弹层的第 5 个 tab（`corpus-panel`）；三个动作成功时**一条提示都不发**，失败才弹。

---

## 5. 数据与存储

**结论先行**：元数据库（ORM）是唯一权威；JSON 文件只剩少数「每租户一份」的配置；向量在 ChromaDB。

| 类型 | 位置 | 说明 |
|---|---|---|
| 元数据库 | 关系库（用户服务器是 MySQL），以 ORM `models/` + Alembic 定义为准 | 表数约 47。用户服务器（2026-11-06 实测）**有** `alembic_version`，但停在 `a1b2c3d4e5f6`、落后真实结构约 3 个月 ⇒ `create_all` 一直被跳过，新表靠运行期 `ensure_*` 兜底 |
| 向量库 | `data/chroma/chroma.sqlite3` | 语料、记忆、文档分块 |
| 租户配置 | `data/{tenant}/*.json` | `data_levels.json`、`column_annotations.json`、`rls_policies.json`、`masking.json`、`docs.json`、`semantic_stats.json` 等 |
| 上传文件 | `data/{tenant}/docs/{doc_id}.{ext}` | 业务文档管理器 |
| 业务库 | 外部数据源 | 通过连接器访问；RLS / 成本防护都作用在这条线上 |

几个容易记错的点：

- `data-storage-landscape.md` **本身已过期**：它描述的「JSON/MySQL 双后端 + `META_STORE_BACKEND`」早已删除，所有 Store 都走 ORM；表数从 38 变成 47。以 `models/` + `alembic` 为准。
- 纯 JSON 的统计只剩 `data/{tenant}/semantic_stats.json`（配置类 JSON 仍是每租户一份文件）。
- 用户服务器上**只有 `ensure_*` 守卫能生效**：`create_all` 建库不跑迁移，新代码读旧表会缺列。所以「迁移 + ensure_*」两边都要写。
- 行数上限：`query_history` 默认 1000、`alert_history` 1000、`review_records` 10000、`review_logs` 2000、`cost_records` 每类 10000、`shares` 100、`insight_feedback` 200。
- 租户注销有数据级联（表 + 集合），顺序是**先表后集合**；空 `tenant_id` 是共享桶，别当成某个租户。
- 业务文档管理器：格式 PDF / DOCX / TXT / MD / HTML / CSV / XLSX；单文件 50 MB、最多 10 个；分块 500 / 重叠 50 / top-k 3；三种切块策略里 **Semantic 未实现**（`doc_chunker.py` 只映射 recursive，属 P2 缓做，不是漏做）。

---

## 6. 红线清单

> 原文共 **260 处** 🔴/🔴🔴 标记。同一结论在不同章节重复出现的合并成一条；无法合并的实现细节保留在 §1–§5 正文。
> 行首标 🔴🔴 的 12 条，对应原文 13 处双红线（租户 `_tick` 那条在勘误表与正文各出现一次）。

### 6.1 租户能力开关（tenant-capability-design.md）

| 一句话结论 | 出处 |
|---|---|
| 🔴🔴 存量租户升级瞬间没有 `features` 键 ⇒ **缺键必须=开**；必须有测试断言空 config 的三个模块都可用 | tenant-capability-design.md |
| 显式失效只在单进程成立；扩副本前必须改成 TTL-only 或引入失效广播 | tenant-capability-design.md |
| 热路径读配置必须缓存，且必须带 TTL 兜底 | tenant-capability-design.md |
| 能力键直接用 `MODULE_TYPES` 的取值，不许另起一套（`crawler` / `crawl` 混用会成长期隐患） | tenant-capability-design.md |
| `MODULE_TYPES`（能力，4 项）与 `RECORD_TYPES`（计费，5 项）必须分开，加计费项不许让能力开关跟着长 | tenant-capability-design.md |
| 第 5 个「模块」办不到是对的：`agent_memory` 没有屏、没有用户动作 | tenant-capability-design.md |
| 🔴🔴 爬虫 `_tick` 只能把**源循环**包进闸门；`_retry_due_runs` 留在闸门外，否则杀掉禁用租户全部到期重试 | tenant-capability-design.md |
| 🔴🔴 放行集合是 `{resume, dequeue, retry}`；`retry` 是死值，漏掉 `dequeue` 会让已排队任务永远 pending | tenant-capability-design.md |
| 提取前缀不许整片挂闸：`/tasks/{id}/retry`、`/tasks/{id}/resume` 是 D2 的续跑入口 | tenant-capability-design.md |
| `run_pipeline` 抛 `HTTPException`，两个调用方各要补一条 `except HTTPException`，否则 403 被吞成 500；SSE 那条连状态码都改不了 | tenant-capability-design.md |
| 闸门必须按「调用来源」判定；`origin in ("resume","retry")` 的写法自相矛盾 | tenant-capability-design.md |
| 闸门抛 `RuntimeError`，不要新造异常类型 | tenant-capability-design.md |
| 调度器里 `except RuntimeError` 会 `reschedule_retry(+5min)` ⇒ 那不是安全网，是隐形死循环 | tenant-capability-design.md |
| 提取 `_tick` 与 `_catch_up` 两处都要早退；`_tick` 的早退放在 `_maybe_cleanup` **之后** | tenant-capability-design.md |
| 不要用中间件按路径字符串匹配 | tenant-capability-design.md |
| 不要在 `routes_query.py` 上挂整片 router 依赖：会连带 `/health` 一起拦，把容器打成 unhealthy；`/system`、`/health` 永不加闸 | tenant-capability-design.md |
| 匹配必须「精确 or 段边界」，不许裸 `startswith`：`/api/v1/export` 不能命中 `/api/v1/export-report` | tenant-capability-design.md |
| `GET /api/v1/extraction/tasks/{id}/progress` 是 SSE，会触发 `run_task(origin="resume")`，不是只读查询 | tenant-capability-design.md |
| 门户的 `can()` 不能复用；判断写 `features[mod] === false`，不能写 `!feats[mod]`（读失败要放行） | tenant-capability-design.md |
| 数据问答没有入口可隐藏（门户 `/` 本身就是问数）⇒ 整页空态是必须项 | tenant-capability-design.md |
| `TenantOut` 不是 `from_orm`，是在 `tenant_routes.py` 手写的 | tenant-capability-design.md |
| `PUT /admin/tenants/{id}` 语义写死为**按键合并**；省略 `features` 或传 `{}` 都不等于全关 | tenant-capability-design.md |
| 审计的 `"修改租户能力"` 必须进 `CATEGORY_MAP`；两个白名单要同时摘 | tenant-capability-design.md |
| 开关名字有误导性：任何按名字判 `extraction` 的实现都是错的；联动 guard 判 **`nl2sql`** | tenant-capability-design.md |
| `ensure_schema_indexed` 是自愈的（集合不一致即清空重建）⇒ 关闭期间落库的表，重开后下一次查询自动补齐 | tenant-capability-design.md |
| 迁移里别写 `nullable=False`，否则失去「可回滚」性质，回滚时要额外处理存量行 | tenant-capability-design.md |
| 测试下限用按模块声明的 `MODULE_GATE_FLOOR`，替代绝对的 `n >= 5` | tenant-capability-design.md |
| 孤儿页 `static/spaces.html` 已于 2026-11-08 删除（无人链接），写侧界面只有 `user.html?tab=spaces`；`/spaces` 保留 307 给旧书签 | tenant-capability-design.md |
| 验收钉死两条：关 `extraction` 后 `POST /tasks/{id}/retry` 仍返回 200；关 `nl2sql` 后 `POST /query` 返回 403 而非 500 | tenant-capability-design.md |
| 「缺键=开」意味着每上一个商业分层新模块都默认开通 ⇒ 发布说明必须点名，否则客户把账单多一项当 bug | tenant-capability-design.md |
| 新模块必须有属于自己路径前缀的端点，否则会变成一个「没有端点、因而关不掉」的模块 | tenant-capability-design.md |

### 6.2 数据治理（data-governance-product-design.md）

| 一句话结论 | 出处 |
|---|---|
| 🔴🔴 **缺级别必须显示「未分级」并单独计数，绝不回落成 `public`**——这是本能力唯一致命的失败方式 | data-governance-product-design.md |
| 数据地图只读：不执行 `COUNT(*)`、不抽样、不写库 | data-governance-product-design.md |
| 白名单之外的表不出现；不给「显示全部」后门 | data-governance-product-design.md |
| 引用识别用标识符边界匹配，`orders` 不能命中 `orders_archive` | data-governance-product-design.md |
| 引用统计失败显示「—」，不显示 0 | data-governance-product-design.md |
| 分级 v1 不改任何出口行为，脱敏逻辑一字不动 | data-governance-product-design.md |
| 不做表级继承；不自动检测级别 | data-governance-product-design.md |
| 分级必须独立文件，不塞进 `masking.json` | data-governance-product-design.md |
| 「敏感未脱敏 K」是本能力最直接的价值：把「说了要管、其实没管」的列当场列出来 | data-governance-product-design.md |
| `owner` / `version` 这些治理字段对问数准确率是 0 收益，价值全在对外交付；没交付场景就跳过 P1a | data-governance-product-design.md |
| 2026-10-23 跳过 Step 0 直接做 P1a：不改变决定的判据是仪式，不是判据 | data-governance-product-design.md |
| 治理字段绝不能进提示词（`_build_prompt` 是白名单） | data-governance-product-design.md |
| 体检不阻断发布，否则历史指标会一夜之间「不合规」，用户第一反应是关掉 lint | data-governance-product-design.md |
| 导入的指标默认草稿 `published=false`，必须人工发布 | data-governance-product-design.md |
| 导入前必须预览（新增/覆盖/跳过计数），不做静默合并 | data-governance-product-design.md |
| 不导入凭据、不导入脱敏与分级、不导入 `tenant_id` | data-governance-product-design.md |
| 三腿同构的唯一判据：在没有 `alembic_version` 的库上启动新代码功能可用；只改 ORM + 迁移等于没改 | data-governance-product-design.md |
| 业务字典不新增权限门，「已发布 + `visible_roles`」就是边界 | data-governance-product-design.md |
| fail-soft 会把导入错误吞成「—」⇒ 喂真 store 的用例才拦得住，接口测试会失明 | data-governance-product-design.md |
| 🔴🔴 迁移 revision ID 会撞：加迁移前必须先 grep 候选 ID（`d1e2f3a4b5c6` 曾被占用） | data-governance-product-design.md |
| 文档里的 `to_prompt()` 不存在，真实符号是 `_build_prompt` | data-governance-product-design.md |
| 空串 ↔ NULL 的归一要写两处（`add_metric` 与 `update_metric`），否则「没填」有两种表示 | data-governance-product-design.md |
| `GET /semantic/lint` 必须有界面入口（语义层指标 tab 的搜索行），否则能力对用户不存在 | data-governance-product-design.md |
| 分级的入口必须找得到：按钮要写「脱敏与分级」，不能只写「脱敏」 | data-governance-product-design.md |
| 编辑表单要贴在对应条目卡片正下方；展开/收起要有可见变化 | data-governance-product-design.md |
| 左栏不能写死 175px；`flex:1` 的 input 必须 `min-width:0`，否则按钮被整块推出可视区 | data-governance-product-design.md |
| 导入/导出图标按动作配对（导出=download、导入=upload），不能只 grep 图标名 | data-governance-product-design.md |
| 删除一律两击武装；表单内删除用独立键 `semform`，不能与卡片同键 | data-governance-product-design.md |
| 责任人候选不是白名单：照旧可手填，后端保存一个字都不校验 | data-governance-product-design.md |

### 6.3 行级权限 RLS（rls-design.md）

| 一句话结论 | 出处 |
|---|---|
| 🔴🔴 注入必须是唯一收口点 `apply_rls()`，漏一个入口就是静默越权 | rls-design.md |
| 注入点在 SQL 选定后、执行前（Step 6.9），且必须在缓存写入之前；缓存/历史/语料/评估集存原始 SQL | rls-design.md |
| 缓存键不改；策略指纹进缓存键弊大于利（将来若做结果缓存，指纹才必须进结果缓存键） | rls-design.md |
| 规则必带 `datasource` 维度 | rls-design.md |
| fail-closed 按命中规则生效：文件不存在=不过滤；JSON 坏=全拒；deny=403；empty=恒假；覆盖率不足=403 `RLS_COVERAGE` | rls-design.md |
| `/rls/preview` 是只读 dry-run，不 import 执行器 | rls-design.md |
| PUT 是文件损坏时唯一的恢复路径，必须带 `enabled` + `rules` | rls-design.md |
| 审计不记用户属性值；绕过只在「本来会过滤」时审计 | rls-design.md |
| 空态必须说人话（评估回放时要说清是 bypass） | rls-design.md |
| 评估回放 `eval_mode=True` ⇒ super_admin 绕过、`rls_mode="bypass_eval"`、`audit_enabled=False` | rls-design.md |
| `/schema/preview` 与 DML 审批链未覆盖，口径上要说清楚 | rls-design.md |
| sqlglot 细节：`.this` 取 From 第一张表；`where(..., append=True, copy=False)`；谓词必须带 `db`；只注入该表自己的 Select；CTE 名跳过 | rls-design.md |
| 模板串里写 `<!-- -->` 注释时绝不能用反引号 | rls-design.md |
| 热重载 stat 指纹用 `(mtime_ns, size, inode)`，原子写会换 inode | rls-design.md |

### 6.4 查询成本防护（query-cost-guard-design.md）

| 一句话结论 | 出处 |
|---|---|
| 三条同时成立才拦；「根节点」是有意的，子查询里的 WHERE 不算 | query-cost-guard-design.md |
| 根节点过滤判定必须在 EXPLAIN 之前，让绝大多数查询零额外往返 | query-cost-guard-design.md |
| fail-open 四类一律放行；失败是静默的，必须靠 `failopen_total` 发现「看着开着、其实没拦」 | query-cost-guard-design.md |
| sqlglot 不认 `postgresql` / `mariadb` ⇒ 这两个库上防护从没生效过且全绿；方言翻译表必须同步 | query-cost-guard-design.md |
| 缺键回落**平台值**，不是回落「关」 | query-cost-guard-design.md |
| 白名单是并集，租户只能加；否则租户把表全加进去等于关掉防护 | query-cost-guard-design.md |
| 阈值 `0` / 负数 = 关，不是「每条都拦」 | query-cost-guard-design.md |
| 审计只存 SQL 哈希，不落原文 | query-cost-guard-design.md |
| 指标不设独立开关（多一个键就多一处升级时 `.env` 漂移的机会） | query-cost-guard-design.md |
| Oracle 的 `PLAN_TABLE` 是共享表：必须带随机 statement_id，并在 `finally` 删自己的行 | query-cost-guard-design.md |
| `/schema/preview` 不受防护；RLS 注入的 WHERE 会让成本防护静默不生效 | query-cost-guard-design.md |

### 6.5 字段标注（column-annotations-design.md）

| 一句话结论 | 出处 |
|---|---|
| 与分级、脱敏分文件；混存会让每次读提示词都去解一份大 JSON | column-annotations-design.md |
| 三项全空 ⇒ 删除该列（列全空连表键一起删） | column-annotations-design.md |
| 值域保持字符串，不做数值校验 | column-annotations-design.md |
| 同名列跨库共用标注（键是表名、不带库名），已知限制未修 | column-annotations-design.md |
| 只注入本次 schema 里出现的表 | column-annotations-design.md |
| 没有标注 ⇒ 返回空串 ⇒ 提示词逐字节不变，前缀缓存不失效 | column-annotations-design.md |
| 枚举进提示词单字段截到 50 并提示总数（`MAX_ENUM_IN_PROMPT`） | column-annotations-design.md |
| 🔴🔴 路径必须叫 `/column-annotations`：`/annotations` 被 NL2SQL 标注先注册，部分能用最骗人；必须补装配层判重测试 | column-annotations-design.md |
| 导入一次落盘；空记录 = 清除；本来没有的算 `skipped`；错误带行号（从 2 起） | column-annotations-design.md |
| 编辑器贴在被点的那一列正下方，不能挂整张表末尾 | column-annotations-design.md |
| 🔴🔴 `computed` 绝不能当函数调用：`annEnumCount()` 会让 Vue 卸掉子树，弹层消失且不自愈 | column-annotations-design.md |
| 「清除标注」判正在编辑的那一列，不能判整张表 | column-annotations-design.md |
| 解析失败按「没有标注」处理，并显示「—（读取失败）」；再保存是唯一恢复路径 | column-annotations-design.md |

### 6.6 对外凭据（api-key-design.md）

| 一句话结论 | 出处 |
|---|---|
| 必须绑真实 User 行——这是唯一不破坏现有代码假设的选择 | api-key-design.md |
| 必须校验 `key.tenant_id ∈ user 可访问租户`，否则会写出「归属指向 B、数据落在 A」的脏数据 | api-key-design.md |
| key 必须独立表，不能放 `Tenant.config`：`last_used_at` 每请求写会锁租户行 | api-key-design.md |
| 只存 `sha256`，明文只显示一次；审计不得记录明文 | api-key-design.md |
| 必须 HTTPS；key 不进 URL，不要为「方便 MCP」复活 `?token=` | api-key-design.md |
| 每请求 6 项校验，**不校验** `token_version`（改密码不影响 key） | api-key-design.md |
| 吊销单把 key 只影响该集成；同一用户的 JWT 会话与其它 key 无感——这是核心承诺，必须专门断言 | api-key-design.md |
| 建 key 时防提权：只能绑 role ≤ 创建者的用户 | api-key-design.md |
| API key 路径直接 return，不走滑动续期；不能碰 `maybe_reissue_token`、刷新 cookie、`?token=` 三处 | api-key-design.md |
| 迁移与 `ensure_api_keys_table` **两边都写**，否则线上缺表 502；`ensure_*` 要容忍表已存在 | api-key-design.md |
| 不要 `alembic downgrade` 丢表：已签发的 key 会静默失效，审计线索也没了 | api-key-design.md |
| 限流不能把旧 `RateLimitMiddleware` 搬进内层（会丢掉防未认证洪水那层）；正解是新增 `KeyRateLimitMiddleware`，两层两个类 | api-key-design.md |
| 审计的 `api_key_id` 走 contextvar，不能给 `audit()` 加参数（几十处调用点手里没有 request） | api-key-design.md |
| MCP server 必须走 HTTP 回环，不得直接 import 内部函数，否则 key 校验和模块门控一起被绕过 | api-key-design.md |
| 孤儿页 `static/spaces.html` 已删（2026-11-08）⇒ 别再"去 `spaces.html` 加一列"，加到 `user.html?tab=spaces` | api-key-design.md |
| `grep` 时别只搜 `settings.api_key`：fixture 里用的是局部别名 `_s` | api-key-design.md |
| 角色从 User 行取实时值；`request.scope["tenant_id"] = key.tenant_id`，不是 `user.tenant_id` | api-key-design.md |
| `Authorization: Bearer `（只有前缀和空格）能过检查、剥出空串 ⇒ `caller_token` 必须判空，否则会盖掉真因 | api-key-design.md |
| 「明文是随机的」必须有测试守着：它是「用 sha256 不用 bcrypt」的全部论证前提 | api-key-design.md |

### 6.7 通知渠道分层（notification-channels-plan.md）

| 一句话结论 | 出处 |
|---|---|
| 租户级与个人级是**叠加，不是替换** | notification-channels-plan.md |
| 个人级没配 = `skipped`，绝不回落平台串 | notification-channels-plan.md |
| `owner_user_id` 用空串 `''` 而不是 `NULL`（MySQL 唯一索引里 NULL 互不相等） | notification-channels-plan.md |
| 订阅的 `user_id` 绝不从 body 读；`_current_user` 缺失 → 400 | notification-channels-plan.md |
| 符号 `rule_id` 不是规则行主键（`String(12)`），写侧只能靠 `_protect_patrol_fields` 兜 | notification-channels-plan.md |
| 巡检渠道停用/清空 ⇒ 跳过，绝不回落平台串 | notification-channels-plan.md |
| 凭据往返不能被静默抹掉（`_HIDDEN_CONFIG_KEYS` + `_preserve_hidden_credentials`） | notification-channels-plan.md |

### 6.8 效果评估（nl2sql-evaluation.md）

| 一句话结论 | 出处 |
|---|---|
| 状态判定的优先级：报错文本赢过「已执行」 | nl2sql-evaluation.md |
| 任何回流都必须把「当前评估集里的问题」排除在 few-shot 之外 | nl2sql-evaluation.md |

### 6.9 商用差距对照（nl2sql-commercial-gap-analysis.md，草案）

| 一句话结论 | 出处 |
|---|---|
| 🔴🔴 原红线「RLS 指纹必须进缓存键」**已被 `rls-design.md` 订正**：注入点后移 ⇒ 缓存键不改 | nl2sql-commercial-gap-analysis.md |
| fail-closed：策略读失败或无命中时拒绝或按空集，不能回落「不过滤」 | nl2sql-commercial-gap-analysis.md |
| 评估集回放要固定策略，否则正确率不可比 | nl2sql-commercial-gap-analysis.md |
| 管理员绕过必须显式开关 + 审计，不能隐式 | nl2sql-commercial-gap-analysis.md |
| EXPLAIN 自身要有超时，且方言要单独分支（Oracle 用 `EXPLAIN PLAN FOR`） | nl2sql-commercial-gap-analysis.md |
| 阈值可配 + 可加白名单，否则报表类正常大查询会被误杀 | nl2sql-commercial-gap-analysis.md |
| 审计存 SQL 摘要/哈希，不存完整 SQL | nl2sql-commercial-gap-analysis.md |
| 字段级信息只记「列名 + 规则名」，不记脱敏前的值 | nl2sql-commercial-gap-analysis.md |
| 枚举值进提示词要限量（如 50 截断并提示） | nl2sql-commercial-gap-analysis.md |
| 值域先只做提示，不做强校验 | nl2sql-commercial-gap-analysis.md |
| 标注文件与 `data_levels.json` 分文件 | nl2sql-commercial-gap-analysis.md |

### 6.10 few-shot 语料（fewshot-corpus-design.md）

| 一句话结论 | 出处 |
|---|---|
| 顺序不变式「索引是尾沿」：入库 DB 先、向量后；删除向量先、DB 后 | fewshot-corpus-design.md |
| 认领用标签 `fav:<fav_id>`，不用随内容变化的 md5 id | fewshot-corpus-design.md |
| 校验失败或权限不足都不改 `published` | fewshot-corpus-design.md |
| `DELETE /favorites/by-question` 是死的（被同名路由遮蔽），本批刻意不修 | fewshot-corpus-design.md |
| 不能只再调一次 `build_index`：它是纯 upsert，永远清不掉历史幽灵 | fewshot-corpus-design.md |
| `add_example` 必须补 `_ensure_init()`，否则冷进程 AttributeError 500 | fewshot-corpus-design.md |
| 下架出库不带 60 门槛（有意的不对称：40 级能清自己的派生物） | fewshot-corpus-design.md |
| 模板表达式不得有裸 `_x` / `$x`（运行时 `with(_ctx)` 不可见） | fewshot-corpus-design.md |
| 🔴🔴 两击武装的状态住在两个对象上，模板必须读对那一份 | fewshot-corpus-design.md |
| `_EXPECT_COUNT["app.js"]` 是硬钉死的哨兵（38 → 39） | fewshot-corpus-design.md |
| 语料屏三个动作成功时一条提示都不发，失败才弹 | fewshot-corpus-design.md |
| `FewShotStore(file_path=…)` 完全忽略 `file_path`，实际按 `tenant_id` 定位 | fewshot-corpus-design.md |
| 变异驱动不能搜 pytest 断言正文（`pytest -q` 不打印），要改判 AST 语句数 | fewshot-corpus-design.md |
| `DELETE /examples/{id}` 必须删向量；`GET /examples` 必须收 `template` 门 | fewshot-corpus-design.md |
| 🔴🔴 语料屏「点删除没反应」有两个独立根因，要一起修 | fewshot-corpus-design.md |
| JS 模板串的注释里写反引号 ⇒ 模板提前闭合，`node --check` 直接 SyntaxError | fewshot-corpus-design.md |
| 两个标签名互换是真的结构错，不是「搬了一块」 | fewshot-corpus-design.md |
| 检索闸默认值必须分两层（policy 层开、retriever 层默认关） | fewshot-corpus-design.md |
| 不拿 `record` 当「这是用户提问」的判据（语义是落历史/审计/成本） | fewshot-corpus-design.md |
| 摘标要带条件：候选白名单为空时不能当「全都不存在」 | fewshot-corpus-design.md |
| `favs=None`（收藏侧读失败）与 `fav=None`（真被删了）必须分开报 | fewshot-corpus-design.md |
| 没有「收录时间」字段，只能显示 `Favorite.created_at` 并叫「收藏于」 | fewshot-corpus-design.md |
| 前端必须看 `r.ok`，不能只 catch 网络错；否则失败完全静默 | fewshot-corpus-design.md |
| 不许 `@blur` 保存、不许裸 `@keydown.enter`；成功不能静默 | fewshot-corpus-design.md |
| 全量套件里有一批 `caplog` 用例集体假红，污染源未定位 | fewshot-corpus-design.md |
| `published` 今天不是死的（驱动 `GET /favorites/library`、`board.html`、`POST /query/execute-curated`）；缺的是反馈回路 | fewshot-corpus-design.md |
| 删注释时别把 `rightTab: 'history'` 键一起删成注释：`undefined` 会让首页右栏整块空白，且不报错、compile 照样绿 | fewshot-corpus-design.md |
| 布局归位只改 depth、没改 `v-if` / `v-for` / prop；顺手修好的宽度挤压是副产品，不是新功能 | fewshot-corpus-design.md |
| 有 `.py` 改动必须请用户重启 :8000（无 `--reload`，不要自己杀进程） | fewshot-corpus-design.md |

### 6.11 提取提交幂等（extraction-submit-idempotency-design.md）

| 一句话结论 | 出处 |
|---|---|
| 根因是 `task.id = hash(name + 当前秒)`：跨秒建两行，同秒 PK 冲突 500 | extraction-submit-idempotency-design.md |
| 执行层的锁救不了它：`claim_task` 只对同一行幂等，缺口在**建行** | extraction-submit-idempotency-design.md |
| `create_task` 是调度器与提交接口共用的，不能全局改 | extraction-submit-idempotency-design.md |
| 方案 B：用「请求身份指纹」做 `dedupe_key`（租户 + 创建人 + 名称 + 配置 + 模型 + 稳定化 source/exec_settings） | extraction-submit-idempotency-design.md |
| 非终态（pending/running/paused）⇒ 重放只读，返回 200 + `reused: true` | extraction-submit-idempotency-design.md |
| 终态（completed/failed/partial/cancelled）⇒ 生成新 id | extraction-submit-idempotency-design.md |
| 重放分支**只返回、绝不写它一个字段**（技能包装载器 UPDATE 既有行已被否掉的先例） | extraction-submit-idempotency-design.md |
| 不用 409：调用方会把「其实已提交」读成「没成功」，换个参数重试 | extraction-submit-idempotency-design.md |
| 🔴🔴 静默合并是产品取舍，只在第一个还没跑完时合并 | extraction-submit-idempotency-design.md |
| PK 冲突捕获要窄（只接 IntegrityError），不能沿用 `rollback; raise` 全吞 | extraction-submit-idempotency-design.md |
| `_hash_id` 是 `md5[:12]` = 48 bit，存在「不同任务判成同一次」的静默路径；重放只读是最后防线 | extraction-submit-idempotency-design.md |
| 不选方案 A（客户端幂等键）：没有任何调用方能配合，且要新列/新迁移 | extraction-submit-idempotency-design.md |
| 零迁移；`dedupe_key` 默认为空 = 老派生，调度器建行逐字不变 | extraction-submit-idempotency-design.md |
| `TASK_STATUSES` 里是 `completed`，不是 `success` | extraction-submit-idempotency-design.md |
| `/resume` 不接受终态；模型拿不到 `task_id`；这些是另一件事 | extraction-submit-idempotency-design.md |
| 终态重跑也不能用 `_hash_id(name + _now())`（同秒照样撞 PK 500），实测实现掺了 `uuid4().hex[:8]` | extraction-submit-idempotency-design.md |
| 重放标记必须 `dataclasses.replace(cached, reused=True)` 返回副本，否则会改掉第一次调用方手里的对象 | extraction-submit-idempotency-design.md |
| `PUT /tasks/{id}` 的 `setattr` 没有白名单（同族的「写路径缺闸门」），本批只登记、不顺手改 | extraction-submit-idempotency-design.md |
| 有 `.py` 改动要请用户重启 :8000；零迁移 | extraction-submit-idempotency-design.md |

### 6.12 模块盘点（module-assessment.md，过期快照）

| 一句话结论 | 出处 |
|---|---|
| 本文件是 2026-08-27 快照，**不能当待办清单**；2026-09-24 复核 P0 五条已全部结清，P1/P2 未复核 | module-assessment.md |
| 它的 `_ALLOWED_FIELDS` 判据已过期（现在是 `.env` 键集） | module-assessment.md |

---

## 7. 原文索引

| 主题 | 原文 |
|---|---|
| 按租户能力开关 | `docs/archive/tenant-capability-design.md` |
| 数据治理总设计（地图 / 分级 / 字典） | `docs/archive/data-governance-product-design.md` |
| 行级权限 RLS | `docs/archive/rls-design.md` |
| 查询成本防护 | `docs/archive/query-cost-guard-design.md` |
| 字段标注 | `docs/archive/column-annotations-design.md` |
| 对外凭据 API Key | `docs/archive/api-key-design.md` |
| 通知渠道分层 | `docs/archive/notification-channels-plan.md` |
| NL2SQL 效果评估 v1 | `docs/archive/nl2sql-evaluation.md` |
| 商用差距对照 | `docs/archive/nl2sql-commercial-gap-analysis.md` |
| few-shot 语料 | `docs/archive/fewshot-corpus-design.md` |
| 业务文档管理器 | `docs/archive/prd-doc-manager.md` |
| 模块盘点（过期快照） | `docs/archive/module-assessment.md` |
| 数据存储全景（本身已过期） | `docs/archive/data-storage-landscape.md` |
| 提取提交幂等 | `docs/archive/extraction-submit-idempotency-design.md` |

> `docs/archive/` 目录目前尚未建立，14 份原文件仍在 `docs/` 根下。归档时按上表路径移动即可。
