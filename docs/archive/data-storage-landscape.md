# OctoEver 数据存储全景

> ⚠️ **时效性说明（2026-09-07 代码核实，当前主线 v0.41.x）**：本文基于 **v0.24.10（2026-08-12）** 状态编写，多处已与当前代码不符，**勿作为现状依据**：
>
> - 文中「JSON/MySQL 双后端 + `META_STORE_BACKEND` 开关」（§二）**已废弃删除**——所有 Store 现在直连 SQLAlchemy ORM（`models/`），JSON 文件仅剩历史遗留/一次性迁移产物（`data/<tenant>/*.migrated.bak`）。
> - 元数据表数已 **38 → 47**（新增 crawl/KB/SSO/看板卡片/平台设置等，见下）。
> - 「业务库只读」（§一/§六）**已不成立**：爬虫落库（`crawl/persist.py`）与抽取结果写回（`extraction/engine_persist.py`）都会向业务库建表/写数据。
> - 权威现状以 [models/](../../src/octoever/models/)（SQLAlchemy 定义）+ [alembic/versions/](../../alembic/versions/)（线性链 head `f4a5b6c7d8e9`）为准；新手上手入口见 [onboarding.md](../onboarding.md)。
>
> 更新日期：2026-08-12 | 版本：v0.24.10+（已滞后，见上）

---

## 一、存储架构总览

```
                          ┌──────────────────────┐
                          │    用户请求 / API     │
                          └──────────┬───────────┘
                                     │
         ┌───────────────────────────┼───────────────────────────┐
         │                           │                           │
         ▼                           ▼                           ▼
┌─────────────────┐    ┌───────────────────────┐    ┌──────────────────┐
│  anti_fraud_case │    │    octoever_meta       │    │    ChromaDB       │
│  (业务数据库)     │    │    (元数据库 MySQL)     │    │    (向量数据库)    │
│                  │    │                        │    │                   │
│  • 只读          │    │  • 全部元数据 CRUD      │    │  • 语义缓存        │
│  • SQL 执行      │    │  • 38 张表              │    │  • Few-shot 检索   │
│  • 用户业务数据   │    │  • 可通过开关切 JSON    │    │  • 本地文件存储     │
└─────────────────┘    └───────────────────────┘    └──────────────────┘
                                     │
                                     │ META_STORE_BACKEND=json
                                     │ (回退模式)
                                     ▼
                          ┌───────────────────────┐
                          │  data/{tenant_id}/*.json │
                          │  (JSON 文件存储)          │
                          └───────────────────────┘
```

### 三个数据库的职责

| 数据库 | 类型 | 定位 | 读写 |
|--------|------|------|------|
| `anti_fraud_case` | MySQL 业务库 | 用户业务数据 | **只读**（执行 SQL 查询） |
| `octoever_meta` | MySQL 元数据库 | 平台所有配置/记录 | **读写**（CRUD） |
| ChromaDB | 向量数据库 | 语义缓存 + 向量检索 | **读写**（嵌入存储） |
| `data/*.json` | JSON 文件 | 回退模式（`META_STORE_BACKEND=json`） | 读写 |

---

## 二、后端切换机制

> ⚠️ **本节已失效（2026-09-07）**：`META_STORE_BACKEND` 开关及其 JSON 双后端实现已从代码中删除，现所有 Store 直连 SQLAlchemy ORM。以下为历史快照，仅作回溯参考。

每个 Store 文件包含两套实现：

```python
# 以 extraction/store.py 为例
class _ExtractionStoreJSON:   # JSON 文件读写（原始代码保留）
    ...

class _ExtractionStoreMySQL:  # MySQL 直连读写
    ...

# 模块级开关，由 .env 中的 META_STORE_BACKEND 控制
ExtractionStore = _ExtractionStoreJSON if settings.meta_store_backend == "json" else _ExtractionStoreMySQL
```

**切换方式**：修改 `.env` 中一行即可：

```bash
META_STORE_BACKEND=json   # JSON 文件模式（默认）
META_STORE_BACKEND=mysql  # MySQL 模式（当前）
```

两套后端数据独立，互不影响，可随时来回切换。

---

## 三、MySQL 元数据库全表清单（octoever_meta）

### 3.1 认证与租户（2 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `tenants` | 租户注册信息 | id(PK), name, db_host, db_port, db_name, db_user, db_password, status, config, quota | `utils/tenant_store.py` |
| `users` | 用户账号 | username(PK), tenant_id, password_hash, role, nickname, must_change_password, token_version, last_login_at | `auth/user_store.py` |

**流程**：登录 → `users` 读密码校验 + 写 `last_login_at`；注册 → `tenants` + `users` 写入

### 3.2 NL2SQL 查询（5 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `query_history` | 用户查询历史 | id(PK), tenant_id, question, sql, created_by, favorite, dialect, row_count, from_cache, insight, followup_questions(JSON), analysis_type | `history/store.py` |
| `fewshot_examples` | Few-shot 示例库 | id(PK), tenant_id, question, sql, tags(JSON), is_active, source, usage_count, last_used_at | `fewshot/store.py` |
| `prompt_templates` | Prompt 模板 | id(PK), tenant_id, name, system_prompt, user_prompt, is_default, variables(JSON), analysis_type | `prompt/store.py` |
| `insight_templates` | 洞察分析模板 | id(PK), tenant_id, name, template, analysis_type, is_builtin | `interpreter/template_store.py` |
| `insight_feedback` | 洞察反馈（赞/踩） | id(PK), tenant_id, question, sql, insight_text, rating(up/down), comment | `utils/insight_feedback.py` |

**流程**：

```
用户提问
  → fewshot_examples 检索相似示例（ChromaDB 向量 + MySQL 存储）
  → prompt_templates 读取模板构建 prompt
  → query_history 写入历史记录
  → insight_feedback 用户点赞/踩写入
```

### 3.3 对话系统（2 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `conversations` | 对话会话 | id(PK), tenant_id, title, username, insight_id, created_at, updated_at | `conversation/store.py` |
| `conversation_turns` | 对话轮次 | id(PK), conversation_id(FK→conversations.id CASCADE), tenant_id, role(user/assistant), content, sql, data(JSON), insight, followup_questions(JSON), feedback | `conversation/store.py` |

**流程**：

```
查询完成 → 没有对话则创建 conversations 行 → 每次问答追加 conversation_turns
删除对话 → CASCADE 删除所有 turns
```

### 3.4 语义层（4 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `semantic_terms` | 业务术语定义 | id(PK), tenant_id, name, aliases, definition, sql_fragment, tags, category | `semantic/store.py` |
| `semantic_metrics` | 指标定义 | id(PK), tenant_id, name, aliases, expr, default_table, default_filter, format, target, category | `semantic/store.py` |
| `semantic_relations` | 表关联关系 | id(PK), tenant_id, from_col, to_col, join_type, description | `semantic/store.py` |
| `semantic_folders` | 术语/指标文件夹 | id(Integer PK, auto_increment), tenant_id, name, folder_type(term/metric) | `semantic/store.py` |

**流程**：语义层管理页面 CRUD → SQL 生成时读取术语/指标/关系做语义增强

### 3.5 数据提取（4 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `extraction_configs` | 提取配置（字段定义+prompt） | id(PK), tenant_id, name, mode, fields(JSON), system_prompt, user_prompt, output_example, rule_type, rule_mappings(JSON), block_on_required, usage_count, enabled | `extraction/store.py` |
| `extraction_models` | LLM 模型配置 | id(PK), tenant_id, name, mode, base_url, api_key, model_name, temperature, max_tokens, timeout, today_call_count, call_count_date | `extraction/store.py` |
| `extraction_tasks` | 提取任务 | id(PK), tenant_id, name, config_id, model_id, source(JSON), exec_settings(JSON), status, total/success/failed/pending_count, progress_pct, logs(JSON), failure_items(JSON), cursor(JSON), schedule_history(JSON), actual_concurrency | `extraction/store.py` |
| `extraction_results` | 提取结果（提取+任务链共用） | id(PK), tenant_id, task_id, task_type(extraction/chain), index, source_ref, source_content, extracted(JSON), confidence(JSON), raw_response, status, error, duration_ms, model_name, token_usage, saved_to_db | `extraction/store.py` |

**流程**：

```
创建提取配置 → 配置模型 → 创建任务（指定数据源+执行参数）
  → 执行引擎读取源数据 → 逐条调 LLM 提取 → extraction_results 逐条写入
  → 每日凌晨重置 today_call_count
  → 删除任务时 CASCADE 删除 results + review_records
```

**关键设计**：`extraction_results` 通过 `task_type` 字段区分来源：
- `task_type="extraction"` → 提取任务的结果
- `task_type="chain"` → 任务链的结果

### 3.6 任务链（2 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `chain_tasks` | 链式任务（多步骤 DAG） | id(PK), tenant_id, name, config_id, model_id, source(JSON), exec_settings(JSON), status, total/success/failed/pending_count, progress_pct, logs(JSON), failure_items(JSON), cursor(JSON), policy_id, schedule_history(JSON), actual_concurrency | `chain/store.py` |
| `dag_policies` | DAG 策略定义 | id(PK), tenant_id, name, enabled, policy_type, scope_type, scope_ids(JSON), config(JSON), sort_order, version | `chain/store.py` |

**流程**：

```
创建 DAG 策略（定义多步骤依赖关系）
  → 创建链任务绑定策略 → 按 DAG 拓扑顺序执行
  → 每步结果写入 extraction_results (task_type="chain")
  → 删除任务时 CASCADE 删除 results + review_records
```

### 3.7 告警系统（3 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `alert_channels` | 通知渠道（5 个固定类型） | type(PK: wecom/feishu/email/webhook/sms), tenant_id, name, enabled, config(JSON), connected, status_msg | `alerts/store.py` |
| `alert_rules` | 告警规则 | id(PK), tenant_id, name, enabled, trigger_type, scope_type, scope_ids(JSON), config(JSON), channels(JSON), cooldown_minutes | `alerts/store.py` |
| `alert_history` | 告警发送历史 | id(PK), tenant_id, rule_id, rule_name, task_id, task_name, triggered_at, channel, status, message, error | `alerts/store.py` |

**流程**：

```
首次访问自动创建 5 个默认渠道 → 配置告警规则绑定渠道
  → 后台巡检触发 → alert_history 写入（上限 1000 条）
  → email 渠道自动从 SMTP 配置同步
```

### 3.8 审校系统（4 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `review_rules` | 审校规则 | id(PK), tenant_id, name, enabled, scope_type, scope_ids(JSON), sample_rate, auto_review_enabled, auto_review_rules(JSON) | `review/store.py` |
| `review_auditors` | 审校员 | id(PK), tenant_id, username, status(online/offline/busy), current_task_id, assigned_count, completed_count, last_heartbeat | `review/store.py` |
| `review_records` | 审校记录 | id(PK), tenant_id, task_id, result_id, reviewer, status(pending/reviewed/pass/reject), score, comment, locked_by, locked_at | `review/store.py` |
| `review_logs` | 审校操作日志 | id(PK), tenant_id, record_id, action, operator, detail, from_reviewer, to_reviewer | `review/store.py` |

**流程**：

```
提取/链任务完成 → 按审校规则抽样 → review_records 生成待审记录
  → 审校员认领（锁定机制） → 审校 → review_logs 记录操作
  → get_stats() 用 SQL 聚合（COUNT/AVG）计算审校统计
  → 删除任务时 CASCADE 删除关联的 review_records
```

### 3.9 成本管理（2 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `cost_models` | 模型计费配置 | id(PK), tenant_id, name, identifier(UNIQUE), provider, pricing_mode(token/token_media/request/duration/periodic), enabled, currency, input/output/image/request/duration_price, periodic_cost, budget_period, budget_limit, warn_enabled/type/value/channels, limit_enabled/type/value/action/channels, throttle_rps, blocked_reason, blocked_at, total_calls, today_calls | `cost/store.py` |
| `cost_records` | 单次调用成本记录 | id(PK), tenant_id, record_type(extraction/nl2sql/crawl), model_id, model_name, task_id, task_name, username, input/output_tokens, image_count, duration_ms, cost, currency, status | `cost/store.py` |

**关键设计**：`cost_records` 通过 `record_type` 区分来源（取值集见 `cost/store.py` 的 `RECORD_TYPES`
—— **它是这个维度的唯一定义处**，列是 `String(16)`，加一个模块不需要迁移）：
- `record_type="extraction"` → 数据提取的 LLM 调用（`CostStore` 管理）
- `record_type="nl2sql"` → NL2SQL 查询的 LLM 调用（`_Nl2sqlCostStore` 管理）
- `record_type="crawl"` → 爬虫的 LLM 调用（v0.97 登记；爬虫**当前不调 LLM**，故暂时零记录）
- 其它类型 → 通用 `_GenericRecordStore`（加模块只需在 `RECORD_TYPES` 登记一项）

⚠️ **`record_type` 只做展示维度，不做预算隔离**：`get_all_records()`（预算巡检的唯一数据源）
刻意返回**全部类型**，口径是「一个模型一个预算池」—— 按类型过滤会让那类花销永远不进预算。

**流程**：

```
LLM 调用 → CostTrackingLLM.ainvoke 拦截
  → asyncio.ensure_future 异步写 cost_records（不阻塞用户响应）
  → 后台巡检每 N 秒读 cost_models + cost_records 计算预算使用率
  → 超预算 → 自动暂停模型 / 发送告警
```

**注意**：成本记录使用 `asyncio.ensure_future` 异步写入，`created_at` 取写入时间而非 LLM 调用时间。多条并行 LLM 调用的记录可能不按调用顺序写入。

### 3.10 文档与看板（2 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `docs` | 上传文档 | id(PK), tenant_id, filename, original_name, content, chunk_count, status, tags | `utils/doc_store.py` |
| `boards` | 数据看板 | id(PK), tenant_id, name, description, config(JSON), sort_order | `utils/board_store.py` |

> `board_cards` 表有 FK → `boards.id`（CASCADE DELETE），删除看板时自动删卡片。

### 3.11 文档配置与看板卡片（2 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `doc_config` | 文档分块配置 | tenant_id(PK), chunk_size, chunk_overlap | `utils/doc_store.py` |
| `board_cards` | 看板卡片 | id(PK), board_id(FK→boards.id CASCADE), tenant_id, title, sql, chart_type, position | `utils/board_store.py` |

### 3.12 工具类（5 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `favorites` | 收藏的查询 | id(PK), tenant_id, entry_id, question, sql, group_name | `utils/favorites_store.py` |
| `shares` | 分享的查询 | id(PK), tenant_id, question, sql, insight, columns(JSON), rows(JSON), chart_img, expires_at | `utils/share_store.py` |
| `approvals` | 审批流程 | id(PK), tenant_id, type, target_id, target_name, applicant, approver, status(pending/approved/rejected), reason, comment | `utils/approval_store.py` |
| `annotations` | 数据标注 | id(PK), tenant_id, table_name, column_name, value, label, annotated_by | `annotation/__init__.py` |
| `insight_templates` | 洞察模板 | id(PK), tenant_id, name, template, analysis_type, is_builtin | `interpreter/template_store.py` |

### 3.13 调度策略（1 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `schedule_policies` | 定时任务策略 | id(PK), tenant_id, name, enabled, policy_type, scope_type, scope_ids(JSON), config(JSON), sort_order | `schedule/store.py` |

### 3.14 审计日志（1 张表）

| 表名 | 说明 | 主要字段 | Store 文件 |
|------|------|---------|-----------|
| `audit_log` | 操作审计 | id(PK), tenant_id, username, action, detail, ip_address, created_at | `utils/audit_log.py` |

**注意**：`audit_log` **早已切到 MySQL**（`octoever_meta.audit_log`）。写入主路径是
`utils/audit_log.py::AuditLog.log`（`:258` 起，`session.add` → `flush` → 超限清理 → `commit`），
**全程无任何 JSON 写入**；`data/{tenant_id}/audit_log.json` 只是**一次性存量导入**的来源
（`_migrate_json_once`，`:174`，受 `_migrated` 双检保护、导入后把 JSON 改名为
`audit_log.json.migrated.bak`，失败则保留待重试）。
⛔ 原文写「仍使用 JSON 文件写入、尚未切换到 MySQL」，且 Store 列写 `admin/routes.py`（直写）
—— **两处都已过期**（2026-09-24 订正，磁盘佐证：`audit_log.json` 已不存在，只剩 `.migrated.bak`）。

---

## 四、JSON 文件存储（未入 MySQL 的数据）

⚠️ 原标题是「以下数据**仅使用 JSON 文件**，尚未纳入 MySQL」，下面并排列了 4 项 ——
但其中 3 项**今天已经在 MySQL 里**，且后两项的行内注本来就已经写着「已切 MySQL」
⇒ **表头与表内自相矛盾**，整节读起来像「4 项都还没迁」。**2026-09-24 逐项实核后订正如下**：

| 文件路径 | 说明 | 今天的实况 |
|---------|------|-----------|
| `data/{tenant_id}/semantic_stats.json` | 语义使用统计缓存 | ✅ **仍是 JSON**（唯一的真项）—— 活路径：写 `semantic/resolver.py:91`、读 `api/routes_semantic.py:140` |
| `data/{tenant_id}/audit_log.json` | 审计日志 | ⛔ **已切 MySQL**（`octoever_meta.audit_log`）；文件已不存在，只剩一次性导入的 `audit_log.json.migrated.bak` |
| `data/tenants.json` | 租户列表 | ⛔ **已切 MySQL**（`octoever_meta.tenants`，`utils/tenant_store.py`）；文件已不存在 |
| `data/users.json` | 用户列表 | ⛔ **已切 MySQL**（`octoever_meta.users`，`auth/user_store.py`）；文件已不存在 |

**结论：今天真正"仅 JSON"的只有 `semantic_stats.json` 一项。**
（磁盘佐证：`data/default/` 下只有 `semantic_stats.json` 与 `audit_log.json.migrated.bak`。）

---

## 五、ChromaDB 向量存储

| 存储内容 | 路径 | 用途 |
|---------|------|------|
| 语义缓存（Semantic Cache） | `data/chroma/` | 缓存 SQL 生成结果，相似问题直接返回，避免重复调用 LLM |
| Few-shot 示例向量 | `data/chroma/` | 检索与当前问题最相似的示例，注入 prompt |

ChromaDB 是本地嵌入式向量数据库，不依赖外部服务。数据存储在 `data/chroma/chroma.sqlite3`。

---

## 六、一次 NL2SQL Pipeline 查询的数据流

以"统计各分类的 total_in_flow 总和"为例：

```
用户提问
  │
  ├─ Step 1: Schema 检索
  │   └─ 读: anti_fraud_case (information_schema)
  │
  ├─ Step 1.5: 文档检索
  │   └─ 读: octoever_meta.docs
  │
  ├─ Step 2: Few-shot 检索
  │   ├─ 读: ChromaDB (向量检索)
  │   └─ 读: octoever_meta.fewshot_examples (加载示例)
  │
  ├─ Step 3: 语义缓存查询
  │   └─ 读: ChromaDB (缓存命中则跳过 LLM)
  │
  ├─ Step 4: 上下文 + Prompt 模板
  │   ├─ 读: octoever_meta.prompt_templates
  │   └─ 读: octoever_meta.conversations + conversation_turns (对话上下文)
  │
  ├─ Step 5: LLM 生成 SQL
  │   └─ 写: octoever_meta.cost_records (3 条: precheck + followup + insight)
  │      record_type = "nl2sql"
  │
  ├─ Step 6-7: SQL 校验 + 执行
  │   └─ 读: anti_fraud_case (执行 SQL)
  │
  └─ Step 8: 记录
      ├─ 写: octoever_meta.query_history (1 条)
      ├─ 写: octoever_meta.conversations (新对话 或 追加 turn)
      └─ 写: octoever_meta.conversation_turns (用户问题 + AI 回答)
```

**一次查询 = 5 条写入**，全部落在 `octoever_meta`，业务库 `anti_fraud_case` 只读。

---

## 七、Store 实现清单（21 个）

| # | Store | 文件 | 表数 | 后端模式 |
|---|-------|------|------|---------|
| 1 | TenantStore | `utils/tenant_store.py` | 1 (tenants) | JSON + MySQL |
| 2 | UserStore | `auth/user_store.py` | 1 (users) | JSON + MySQL |
| 3 | QueryHistoryStore | `history/store.py` | 1 (query_history) | JSON + MySQL |
| 4 | FavoritesStore | `utils/favorites_store.py` | 1 (favorites) | JSON + MySQL |
| 5 | ShareStore | `utils/share_store.py` | 1 (shares) | JSON + MySQL |
| 6 | ApprovalStore | `utils/approval_store.py` | 1 (approvals) | JSON + MySQL |
| 7 | AnnotationStore | `annotation/__init__.py` | 1 (annotations) | JSON + MySQL |
| 8 | InsightFeedbackStore | `utils/insight_feedback.py` | 1 (insight_feedback) | JSON + MySQL |
| 9 | DocStore | `utils/doc_store.py` | 2 (docs, doc_config) | JSON + MySQL |
| 10 | BoardStore | `utils/board_store.py` | 2 (boards, board_cards) | JSON + MySQL |
| 11 | FewShotStore | `fewshot/store.py` | 1 (fewshot_examples) | JSON + MySQL |
| 12 | PromptTemplateStore | `prompt/store.py` | 1 (prompt_templates) | JSON + MySQL |
| 13 | InsightTemplateStore | `interpreter/template_store.py` | 1 (insight_templates) | JSON + MySQL |
| 14 | SemanticStore | `semantic/store.py` | 4 (terms, metrics, relations, folders) | JSON + MySQL |
| 15 | ScheduleStore | `schedule/store.py` | 1 (schedule_policies) | JSON + MySQL |
| 16 | AlertStore | `alerts/store.py` | 3 (channels, rules, history) | JSON + MySQL |
| 17 | ReviewStore | `review/store.py` | 4 (rules, auditors, records, logs) | JSON + MySQL |
| 18 | ConversationStore | `conversation/store.py` | 2 (conversations, turns) | JSON + MySQL |
| 19 | ChainStore | `chain/store.py` | 2 (chain_tasks, dag_policies) + 共享 extraction_results | JSON + MySQL |
| 20 | ExtractionStore | `extraction/store.py` | 4 (configs, models, tasks, results) | JSON + MySQL |
| 21 | CostStore + _Nl2sqlCostStore | `cost/store.py` | 2 (cost_models, cost_records) | JSON + MySQL |

---

## 八、关键设计说明

### 8.1 Session 生命周期

MySQL 后端每个方法内创建独立 session，finally 中关闭：

```python
def some_method(self, ...):
    session = get_meta_session()
    try:
        ...
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
```

### 8.2 租户隔离

所有包含 `tenant_id` 列的表，查询时强制过滤：

```python
session.query(Model).filter(Model.tenant_id == self._tenant_id)
```

### 8.3 内存缓存策略

大部分 MySQL 后端首次访问时将数据加载到内存（`_ensure_loaded`），后续读写同时更新 DB + 内存，保证一致性。例外：`ConversationStore` 直接查询 DB（对话数据量大，不适合全量缓存）。

### 8.4 级联删除

以下操作包含级联删除：
- 删除提取/链任务 → 删除 `extraction_results` + `review_records`
- 删除对话 → FK CASCADE 删除 `conversation_turns`
- 删除看板 → FK CASCADE 删除 `board_cards`

### 8.5 数据量限制

| 表 | 上限 | 淘汰策略 |
|----|------|---------|
| `query_history` | 可配置（默认 1000） | 超出删最旧 |
| `alert_history` | 1000 | 超出删最旧 |
| `review_records` | 10000 | 超出删最旧 |
| `review_logs` | 2000 | 超出删最旧 |
| `cost_records` (extraction) | 10000 | 超出删最旧 |
| `cost_records` (nl2sql) | 10000 | 超出删最旧 |
| `shares` | 100 | 超出删最旧 |
| `insight_feedback` | 200 | 超出删最旧 |
