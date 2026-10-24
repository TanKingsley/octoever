# OctoEver 功能模块盘点与评分报告

> **⚠️ 本文件是 2026-08-27 的快照**，未随代码演进更新 —— **不能当待办清单用，引用前必须逐条复核**。
>
> **2026-09-24 逐条核完「三、优化优先级路线」的 🔴 P0 五条 ⇒ 实质已全部结清**（当年跨多个提交做完）——
> 但**本文档 P0 段读起来仍像「全未做」**，所以：**别拿它当待办清单**。
>
> | # | P0 条目 | 实核结论（2026-09-24） |
> |---|---|---|
> | 1a | `query_audit` / `/audit-log` 跨租户只给超管 | ✅ **已修** —— `api/routes_crud_stats.py::get_audit_log`：`_require_admin` 取 `is_sa`，非超管按 `tenant_id` 过滤（docstring 自记了这次修复） |
> | 1b | `update_config` 敏感字段从 `_ALLOWED_FIELDS` 移除 | ⚠️ **判据本身作废** —— `_ALLOWED_FIELDS`（`admin/routes.py:99`）**已不是入参白名单**，现在是 `.env` **键集**（`_read_env_file` 用它补齐缺失值）⇒ 按旧描述判不了「修没修」，**要按当前形状重写这条判据再核** |
> | 1c | `test_db_connection` 加租户绑定/白名单 | ✅ **已修** —— `admin/routes.py:597` 起有 `_require_admin` 守卫 |
> | 2 | review 的 `list_rules` / `list_auditors` 补鉴权 | ✅ **已修** —— 两处均已加 `_require_role(request, "analyst")` |
> | 3 | 分享 sid 熵 `hex[:8]` → ≥16 | ✅ **已修** —— `utils/share_store.py:87` `sid = uuid.uuid4().hex`（注释写明「旧 8 位 hex 仅 32bit」）+ `models/utilities.py::ensure_share_columns` 幂等扩列 |
> | 4 | CSV 公式注入防护 + `/analyze` 错误脱敏 | ✅ **已修** —— `routes_query._csv_cell_safe` 与 `crawl/export.py` 同款（`=+-@` 及制表/回车开头加单引号，`export.py:3` 注明同源） |
> | 5 | admin 账号纳入登录锁定 | ✅ **已修** —— `auth/user_store.py:151` 明写「登录锁定对 admin/super_admin 同样生效」 |
>
> ⚠️ **P1/P2 未复核**（那份清单里带 ✅ 的多是**当时**的落地记录，可信度高于 P0 段，但同样别直接照信）。
> 📌 **这一栏的教训本身值得留着**：P0 段没随着修复被划掉，于是一份"全都已修"的清单看起来像"全都未修" ——
> ⚠️ 而按它的旧描述去核（`_ALLOWED_FIELDS` 那条）**会得出错误结论**，因为**判据的形状本身变了**。
>
> 评估日期：2026-08-27 ｜ 评估方式：四个并行探索 agent 对全仓实际代码通读
> 仓库规模：154 个 Python 文件 / 约 3.5 万行后端代码；40 个前端文件；53 个测试文件；主分支 791 个提交（截至 2026-08）。

**总体定性**：核心链路（NL2SQL→校验→执行→洞察）工程化程度高，安全分层与缓存/检索设计可圈可点；但存在"强模块、弱接线"的结构性短板——多项能力做好了没接进线上管线，且管理面有明确的越权漏洞与租户隔离泄漏。建议按 **P0 安全 → P1 一致性/接线 → P2 打磨** 的顺序治理。

## 一、模块评分总览（10 分制）

| # | 模块 | 完善度 | 可用性 | 专业性 |
|---|------|:--:|:--:|:--:|
| 1 | 核心 NL2SQL 生成管线 | 9 | 8 | 9 |
| 2 | 数据源 / 多库接入 | 8 | 7 | 8 |
| 3 | SQL 安全与审批 | 9 | 7 | 9 |
| 4 | Schema 检索 / 语义解析 / 示例召回 | 8 | 7 | 7 |
| 5 | RAG 知识库 | 8 | 6 | 7 |
| 6 | AI 洞察 | 7 | 7 | 6 |
| 7 | 语义缓存 | 9 | 8 | 9 |
| 8 | 多轮对话 / 历史 | 8 | 7 | 7 |
| 9 | 抽取引擎 ETL | 8 | 6 | 6 |
| 10 | 成本计量 / 预算 | 7 | 6 | 6 |
| 11 | 调度 / 邮件 / 后台任务 | 7 | 6 | 6 |
| 12 | 看板 / 分享 / 策展 | 7 | 6 | 6 |
| 13 | 认证 / RBAC / 租户 / 审计 | 8 | 7 | 8 |
| 14 | 告警 / 人工审核 | 6 | 6 | 6 |
| 15 | 前端 UX | 8 | 7 | 6 |
| 16 | 测试 / 工程化 / CI | 7 | 6 | 6 |
| 17 | 文档 / 部署 | 7 | 7 | 6 |

## 二、分模块明细

### 1. 核心 NL2SQL 生成管线 — 9 / 8 / 9
能力：多模型接入 → few-shot 示例召回 → 语义解析上下文 → 生成 → AST 校验 → 执行 → 修复 → 洞察，全程降级式错误处理（[pipeline.py](../../src/octoever/api/pipeline.py)）。
- 亮点：分层安全完整；异常路径都有兜底，任何环节失败不会白屏。
- 短板：`/analyze` 把 `str(e)[:200]` 原样回给客户端（信息泄漏）；缓存 L3 `_llm_fill_variables` 与 `create_sql_agent` agent 模式均为零测试盲区；死代码 `_CHAT_KEYWORDS`、重复 `import platform`。（`sql_fix_max_retries` 死配置已于 2026-08-29 删除，真实重试走 `fix_sql` 内部模型池故障切换）
- 建议：接上修复重试配置并补 L3/agent 模式测试；`/analyze` 错误改走 `error_i18n`。

### 2. 数据源 / 多库接入 — 8 / 7 / 8
能力：多方言识别、租户连接池、多库检索核心。
- 短板：`test_db_connection` 用请求体任意 host/port 组连接串，等于给租户 admin 开 SSRF 探测内网的口子；连接器文档与实现存在漂移。
- 建议：测试连接改为白名单/租户绑定；补连接器文档。

### 3. SQL 安全与审批 — 9 / 7 / 9
能力：sqlglot AST 只读校验 + 危险函数黑名单 + DML 审批流 + 启动期 JWT 弱密钥拒绝（[main.py](../../src/octoever/main.py)）。
- 亮点：这套安全分层是本项目专业度最高的部分。
- 短板：CSV 导出无 Excel 公式注入防护；审批 store 无角色校验（依赖路由层）。
- 建议：CSV 导出对 `=+-@` 开头单元格加转义前缀。

### 4. Schema 检索 / 语义解析 / 示例召回 — 8 / 7 / 7
能力：DDL 向量化检索（FK 关联表展开 + 重排）、行业语义预置（公安/金融/反诈等 7 类）、few-shot 召回。
- 亮点：FK 展开显著提升关联列提问召回；[retriever.py:185-207](../../src/octoever/schema/retriever.py#L185-L207) 是全仓唯一一处 embedding 维度不匹配自动重建的防御点。
- 短板：schema 集合 metadata 只标 cosine、无 `embed_model` 标记，换模型靠"报错→重建"被动兜底；语义命中统计写死 default 租户路径。
- 建议：统一补 `embed_model` 标记；命中统计走租户隔离。

### 5. RAG 知识库 — 8 / 6 / 7
能力：文件 + MySQL + Chroma 三层存储，五级检索流水线（向量→精确→BM25→阈值→HTTP 重排→跨文档去重→邻块上下文），多 embedding 模型按库选择。
- 亮点：混合检索产品化程度高；模型无关删除（按 kb 遍历后缀集合）姿势正确。
- 短板：多 KB 检索已接线上管线（2026-08-29：`NLQueryRequest.kb_id/folder_id` 直达 `retrieve(kb_id=...)`，见 P1-1）；「处理卡死/阻塞/孤儿文件」四项 2026-08-30 全清：`_process` 并发守卫 + `_PROCESS_TASKS` 模块级句柄 + `recover_interrupted_docs` 重启恢复（见 P1-5）；**重排异步化**——`RerankerClient.aretank` 走 `httpx.AsyncClient`，`SchemaRetriever.retrieve`/`DocStore.retrieve` 两处调用点 `await`，30s 同步 IO 不再阻塞事件循环（同步 `rerank` 保留供线程池上下文，如 routes_kb 的 `models()` 已用 `to_thread`）；**孤儿文件清理**——`DocStore.add` DB 提交失败 `unlink(missing_ok=True)` 删掉先落盘的原始文件（幂等、不掩盖原始异常）。
- 建议：多 KB `$in` 过滤（2026-08-29 P1-1 已接）；重排异步化按 `aretank` 落地（`run_in_executor` 不适用——共享 `httpx.Client` 线程不安全，async client 才是正确解）。

### 6. AI 洞察 — 7 / 7 / 6
能力：流式自然语言分析（趋势/排行/对比/摘要）、模板管理、追问生成。
- 短板：`key_metrics` 恒为 `{rows, columns}`，与模板要求脱节；`confidence` 硬编码 medium/high/low，无法作为可信度信号；分析类型靠关键字命中（混叠句不可控）。
- 建议：confidence 对接校验结果；`key_metrics` 支持模板声明的指标聚合。

### 7. 语义缓存 — 9 / 8 / 9
能力：三层命中（正则 → 掩码结构等价替换（0 token）→ LLM 填值）+ 变量兼容校验 + 脏缓存命中即删自愈 + 孤儿句柄刷新重试。
- 亮点：全仓设计最精细的模块，"掩码结构等价才替换"的 `is_compatible` 思路正确。
- 短板：缓存集合无 `embed_model` 标记且无维度兜底（换模型后命中直接抛错走异常路径，不自愈）；`_evict_oldest` 每写一次全量 get 所有 ID 再排序，O(N)；两个同类型占位符顺序颠倒会错位替换出语义相反的 SQL；`prune_invalid` 已接线到 `POST /schema/index`（重建后清脏缓存，2026-08-29）。
- 建议：集合补模型标记 + 维度检测重建；占位符按语义位置匹配；把 `prune_invalid` 接进定时/管理接口。

### 8. 多轮对话 / 历史 — 8 / 7 / 7
能力：代词/省略上下文改写（LLM 失败回退原问题）、最大轮数修剪（防 lost update）、历史增删查/收藏。
- 建议：`build_context_prompt` 加 token 预算控制；清掉 JSON 迁移遗留 shim。

### 9. 抽取引擎 ETL — 8 / 6 / 6
能力：cron 调度 + 任务执行 + 三类 LLM 提供商（Dify/FastGPT/PowerAgent）+ 预算分档 + DAG 拓扑编排 + 结果逐条落库。
- 亮点：单进程内 `_try_claim` 去重 + Semaphore 并发 + 断点续跑，正确性设计完整；单条失败不回滚整批。
- 短板：多 worker 下无跨进程去重（同一任务双份执行/双倍成本）；`_build_model_llm` 在并发下改写全局 `settings.openai_*`，多平台并发互相污染。（`_record_task_cost` 已删除、DAG `_exec_end` 的 export/http_callback 已接线——写盘 `data/{tenant}/exports/` + httpx 回调，2026-08-29）
- 建议：加 DB 级任务乐观锁；全局配置改动改 thread-local 或实例级。

### 10. 成本计量 / 预算 — 7 / 6 / 6
能力：LLM token/费用记录、5 档成本模型、预算超限阻塞 + 触底自动恢复（[background.py:160-249](../../src/octoever/background.py)）。
- 短板：JSON 后端 + 30s 周期刷盘，崩溃丢最多 30s 数据；一条脏 JSON 会被 `except: pass` 吞掉整租户成本记录；NL2SQL 成本绑死 default 租户；ORM 定义了 `cost_records` 表但未真正切换 MySQL（双轨不一致）。
- 建议：切 MySQL 后端；加载时跳过脏行而非整体丢弃。

### 11. 调度 / 邮件 / 后台任务 — 7 / 6 / 6
能力：可调并发 + 抢占式优先级队列 + 每用户限额；定时邮件报表；预热/清理/成本巡逻/文本回填。
- 短板：SMTP 密码 Fernet 对称加密 ✅（2026-08-30 A2a：独立 `EMAIL_ENCRYPTION_KEY` 与 JWT 解耦 + 存量 XOR 懒迁移，见 P2-6）；`run_text_chars_backfill` 失败重试 + 死信台账 ✅（2026-08-30 A2b：退避重试 + 跨重启死信续跑 + 文件缺失保持 NULL，见 P2-6）。
- 建议：实现或删除 `boost_priority`；SMTP 密码改对称加密并租户化。

### 12. 看板 / 分享 / 策展 — 7 / 6 / 6
能力：策展看板（owner/可见性/发布状态）+ 卡片结果缓存 + 分享链接。
- 短板：分享 sid 只有 32 bit 熵（`uuid4().hex[:8]`）且匿名 GET 可读，可枚举爆破；卡片缓存无 TTL；owner 为空的"全员可见"历史兜底与 draft 组合会意外公开。
- 建议：sid 加长到 ≥128 bit 或加访问口令；缓存加 TTL。

### 13. 认证 / RBAC / 租户 / 审计 — 8 / 7 / 8
能力：JWT(HS256) + token 版本号全会话吊销 + 登录锁定 + 强制改密 + 5 级 RBAC 权限点 + 租户隔离 + 操作审计（ContextVar 租户上下文 + MySQL 落库）。
- 亮点：认证链路质量全仓最高——改密即吊销、代理头白名单式信任、JWT 长度强校验 + 启动期配置校验双保险。
- 短板（本报告最重要的发现）：
  - 越权：租户 admin 可读全部租户审计（`query_audit` 只查 `_require_admin` 非 super_admin）；可改全局 .env / `jwt_secret`（`_ALLOWED_FIELDS` 白名单含敏感字段）；可经 `test_db_connection` SSRF 探测内网。
  - admin 账号无登录锁定，可被无限暴力尝试。
  - `audit()` 吞掉一切异常，审计写失败静默（关键操作可能无痕）。
  - 脱敏配置全局单例 + `tenant_id="default"` 硬编码，跨租户生效。
- 建议：按「修复越权 → 补审计覆盖 → 租户化收口」治理。

### 14. 告警 / 人工审核 — 6 / 6 / 6
能力：多渠道（wecom/feishu/email/webhook/sms）+ 条件组 + 升级抑制 + 发送重试与指数退避（少见且正确）。
- 短板：review 的 `list_rules` / `list_auditors` 无任何角色校验（信息泄露）；SMS 签名串硬编码且同步 `requests` 在 async 内阻塞；`timeout_action` 字段无后台超时回收。
- 建议：补路由鉴权；短信签名入配置；审核任务加超时回收。

### 15. 前端 UX — 8 / 7 / 6
能力：无构建 CDN 式 Vue3 多页应用 + AppStore/QueryStore/QuerySchema/QueryHistory 响应式 store。
- 短板：前端零自动化测试；`toast()` 是空操作（[query-store.js](../../src/octoever/static/js/stores/query-store.js)）；login.html 首屏无 data-theme（暗色白闪）；硬编码中文无 i18n；无 prefers-reduced-motion。
- 建议：先修 toast 空操作 + 暗色闪白；关键交互补 DOM 级冒烟测试。

### 16. 测试 / 工程化 / CI — 7 / 6 / 6
能力：后端 51% 覆盖率（门槛 45%），871 个测试；核心模块（executor/validator/pipeline）覆盖扎实。
- 短板：CI 用 `|| true` 吞掉 ruff/mypy 失败，pytest 覆盖率是唯一真实门禁；`reranker_service.py` / `dag_engine.py` / `background.py` / 迁移 / 收藏 / 洞察反馈 0% 覆盖；[architecture.md](../architecture.md) 声称 60% 与实测 51% 漂移；测试盲区集中在缓存 L3 与 agent 模式。
- 建议：CI 去掉 `|| true` 让 lint 真跑；0% 文件各补 ≥1 个冒烟测试；修文档口径。

### 17. 文档 / 部署 — 7 / 7 / 6
能力：架构/部署/排障/资源需求文档齐全，Docker + run.sh 一键启动。
- 短板：多处漂移——chromadb 文档 0.5.23 vs 实际 1.5.9、`docs-panel.html` vs `docs.html`、480px vs 720px 断点、版本 v0.11.4 vs 0.13.5；`run.sh` 内置弱默认口令 `admin/@staticpw110`（有强制改密兜底）。
- 建议：修版本口径；默认口令改为随机生成并首次启动强提示。

## 三、优化优先级路线

### 🔴 P0 — 安全问题，建议立即处理
1. 封死租户 admin 越权：`query_audit` 的 `all_tenants` 改 super_admin 专属；`update_config` 敏感字段（`jwt_secret`/`openai_api_key`/`database_url`）从 `_ALLOWED_FIELDS` 移除；`test_db_connection` 加租户绑定/白名单。
2. 补鉴权盲区：review 的 `list_rules` / `list_auditors` 加 `require_permission`。
3. 分享 sid 熵提升：`hex[:8]` → ≥16 hex 位 + 可选访问口令。
4. CSV 公式注入防护 + `/analyze` 错误信息脱敏。
5. admin 账号纳入登录锁定（当前可无限暴力尝试）。

### 🟡 P1 — 一致性 / 工程债
1. ✅ 多 KB RAG 接入线上管线（2026-08-29：`NLQueryRequest.kb_id/folder_id` → pipeline Step 1.5 + `_build_rag_answer` 传 `doc_store.retrieve(kb_id=...)`，前端 KB 选择器已接线）。
2. ✅ embedding 模型一致性（2026-08-30：`embedding/marker.py` 打 `embed_model`/`embed_dim` 标记，schema/缓存/few-shot 打开时检测不一致删旧重建；commit 4d32092）。
3. ✅ 迁移补全（2026-08-30：`knowledge_bases`/`doc_folders` 进 alembic + `docs.kb_id/override/text_chars` 补列，迁移 c5d6e7f8a9b0 带存在性守卫，兼容运行期 create_all/ALTER 存量库；运行期 kb/migrate 幂等 ALTER 已并存）。
4. ✅ 租户化收口（2026-08-29 爬虫模块收口；同日剩余 5+1 处全部解绑：脱敏 `get_masker(tenant_id)` 按租户落盘、NL2SQL/洞察成本 `CostTrackingLLM`/`_get_nl2sql_store` 透传 tenant、邮件调度 `get_email_scheduler(tenant_id)` per-tenant + 后台遍历活跃租户、`text_chars` 回填遍历活跃租户、semantic 命中统计按租户路径、洞察模板 `InsightAnalyzer`/`FollowupGenerator` 加 tenant 透传）。
5. ✅ doc 处理状态机（2026-08-30：`_launch_process` 登记 + `_PROCESS_TASKS` 模块级句柄跨实例共享（done 回调自动清理）、`add`/`process` 执行中守卫拒绝重复、`recover_interrupted_docs` 重启把残留 processing 标 failed、`drain_doc_processes` 停机排干超时取消，main.py 启动/关闭接线）。
6. ✅ CI 真实化（2026-08-30：去 `|| true` → `scripts/lint-diff.sh` 增量闸（ruff+mypy 只拦改动新增错误，存量债务不阻塞），ci.yml 接 `fetch-depth: 0` 跑 diff；5 个 0% 模块补冒烟 `tests/test_smoke_zero_coverage.py`（reranker 61% / dag_engine 21% / favorites 70% / insight_feedback 93% / background 11%）；修 `test_crawl_batch.py` 两处存量 `fetch_budget` 缺失失败；docs 版本口径 v0.11.4→v0.24.10、chromadb 0.5.23→1.5.9、docs-panel→docs、断点 480→720）。
7. ✅ 死代码清理/接线（2026-08-29：删 `sql_fix_max_retries` / `boost_priority` / `_record_task_cost`；`prune_invalid` 接线到 `POST /schema/index`（重建后清脏缓存，返回 `pruned`）；DAG `_exec_end` 的 `export_file`/`http_callback` 真实现——写盘 `data/{tenant}/exports/` + httpx 回调）。

### 🟢 P2 — 产品化打磨
1. ✅ 可观测性（2026-08-30：新增 `metrics_business.py` 随 pipeline 注册——四计数器 `nl2sql_cache_lookups/validation/sql_repairs/executions_total`（均带 tenant_id，复用 crawl/metrics.py 降级模式）+ 自定义 Collector 每次 scrape 按滑窗实时算三个派生比率 Gauge `nl2sql_cache_hit_rate / repair_rate / false_positive_rate`；BUSINESS_METRICS_ENABLED 逃生口 + RATE_WINDOW 配置；坑=prometheus_client 0.26 的 `Collector` 在 `prometheus_client.registry`、counter family 暴露基础名不带 `_total`、新租户首帧须零基线否则第一个窗口被跳过）。
2. 前端：toast 空操作 ✅（2026-08-30 ④-2a：`toast()` 恢复真实实现——push 进 `Q.toasts` 由 `<toast-container>` 渲染、duration 后自动消失、空/纯空白文本不弹，曾按用户要求整体关闭的注释同步更新）；暗色闪白 ✅（④-2a：login/spaces/user 三页 head 补 `data-theme` 反闪脚本，与 index/board/dashboard/docs/crawl/share 九页口径统一，暗色用户不再首屏白闪）；关键交互 DOM 冒烟 ✅（④-2b：frontend-crawl vitest 接入 main 前端 stores——`node:vm` 注入 Vue/document/localStorage/fetch/confirm 桩按浏览器顺序加载四 store，断言 toast 入列/自动消失/空文本守卫、主题加载应用持久化+toggle 翻转持久化、反闪脚本先于样式表、参数模板保存/应用、清历史 confirm 闸，9 用例全过）；i18n 抽象 ✅（2026-08-30 ④-2c：新增 `js/i18n.js`——键值字典 + fallback 兜底 + `{var}` 插值 + localStorage 持久化 locale；默认 zh 字典为空、`t(key, fallback)` 直接回退调用处中文原文，迁移零风险；迁移 store 层 17 条 toast/交互文案入 en 字典；smoke 测试断言 zh 输出与迁移前逐字一致 + `setLocale('en')` 译文/插值生效；余量：app.js 内联模板等全量文案迁移属后续工作）。
3. 成本 ✅（2026-08-30 ④-3：**④-3a** `cbcfe96` 脏 JSON 按行跳过（`_ensure_loaded`/`_Nl2sqlCostStore._load` 逐行 try/except + `logger.warning`，坏行不再整文件静默丢弃）+ 刷盘窗口 30s→`cost_flush_interval_seconds=5`（sleep 分段响应 stop）+ `flush_all_cost_stores()` 优雅关闭兜底；**④-3b** `store.py` 切 MySQL/DB 后端——meta 库 `cost_models`/`cost_records`（alembic 初始迁移 29c7527092c6 已建表，无需新迁移；实测 live MySQL 已有 3 模型/986 记录），`record_type` 统一提取/NL2SQL 两条记录流（原两个 JSON 文件合一），历史 JSON 首次加载一次性回填 DB（逐行脏跳过、幂等、DB 有数据即跳过）、`add_record` 即时 INSERT（零丢失）、`flush_records`/`flush()` 降为兼容占位；同时清掉两处私有属性泄漏——background 巡检 `store._records`/`_save_models()` 改 `get_all_records()`+新增 `update_runtime_stats()` 持久化周期成本/使用率、`routes_extraction_model` 改名同步删 `_models.pop`/`_save_models()` 直操。测试 `test_cost_store.py` 11 项：脏行/整文件/优雅刷盘/配置默认/回填幂等/CRUD 往返/租户隔离/同表双 record_type 隔离，`--no-cov` 全过）。
4. 抽取引擎 ✅（2026-08-30 ④-4：DB 级任务乐观锁——`ExtractionStore.claim_task`（`chain/store.py` 同款）用单条原子 `UPDATE ... WHERE status IN ('pending','paused','failed','partial')` + rowcount 判定（compare-and-swap，多 worker 防双执行/双倍成本），终结态（completed/cancelled）不可认领、paused/failed/partial 可恢复；`ExtractionEngine._claim_db` 叠加在 `_try_claim`（进程内）之后：DB 认领失败即 `_RUNNING_TASKS.pop` + 发射「任务已在其他 worker 运行」+ `task_done` 归还调度槽 + 让出，DAG 路径与标准路径同口径；`_build_model_llm` 自定义 base_url 分支不再临时改写 `settings.openai_*`——改显式 `provider="openai"/base_url/api_key` 传参构建，并发下多模型互改全局造成互相污染的根因消除。测试 `test_extraction_hardening.py` 5 项：首认领胜出/二次认领失败+内存缓存同步、终结态不可认领+可执行态可恢复、跨租户不可越权抢占、DB 认领失败让出不执行+调度槽归还、自定义模型构建后 `settings.openai_base_url/api_key` 原样（含 SecretStr 明文断言），`test_extraction_engine_concurrency.py` 4 项回归仍过，`--no-cov` 18 全过）。
5. RAG 四坑 ✅（2026-08-30 A1：**重排异步化**——`SchemaRetriever.retrieve`/`DocStore.retrieve` 里 `RerankerClient.rerank` 是同步 `httpx.Client` 阻塞事件循环，新增 `RerankerClient.aretank`（懒建复用 `httpx.AsyncClient`，`is_closed` 自愈重建，`_rerank_payload` 收口 payload），两处调用点改 `await`；坑=共享同步 client 挪线程池仍竞态，异步 client 才是热路径正解（`routes_kb.py:590` 每次 new client 走线程池为安全特例）。**孤儿文件清理**——`DocStore.add` 落库失败 `except` 分支补 `file_path.unlink(missing_ok=True)` 清理已写入的原始文件（失败不掩盖原始 DB 异常）；坑=`add()` 内局部 `from ..models.base import get_meta_session`，测试须 patch `octoever.models.base` 而非 `doc_store`。测试 `test_rag_hardening.py` 4 项：aretank 走异步 client（monkeypatch `httpx.AsyncClient`）/非 200 抛异常/落库失败清孤儿文件/落库成功保文件）。
6. A2 调度邮件后台 ✅（2026-08-30：**A2a** SMTP 密码改 Fernet 对称加密——`email_scheduler.py` 新增 `_encrypt_secret`/`_decrypt_secret`（`cryptography.fernet`，fail-closed），独立 `EMAIL_ENCRYPTION_KEY` 与 `jwt_secret` 解耦（泄漏 JWT 不连带泄邮箱口令、轮换 JWT 不破坏已存密码），未配则回退「带域分隔盐的 jwt_secret 派生」保持存量部署开箱即用；存量 XOR 密文读盘即懒迁移（`_FERNET_PREFIX` 前缀识别，无法识别保留原样待人工处理）；`set_config` 加密落盘、`get_config` 只回 `********`、`_resolve_smtp` 解密运行时还原；config_validator 加「用 SMTP 未设 EMAIL_ENCRYPTION_KEY」警告。测试 `test_email_scheduler.py` 8 项：往返/换钥 fail-closed/与 JWT 解耦/落盘 Fernet+运行时还原/脱敏/XOR 懒迁移/Fernet 不重写/无法识别不动。**A2b** 后台 `run_text_chars_backfill` 失败重试 + 死信台账——单文档最多 `_BACKFILL_ATTEMPTS=3` 次退避重试（瞬时 OCR/DB/解析故障自愈）；重试仍失败写死信台账 `data/{tenant}/backfill_failed.json`（{error, attempts, last_at}），下次启动先重试死信（跨重启不丢）、成功后从台账移除；原始文件缺失保持 NULL 且不进死信（永久失败态）；`ledger_changed` 脏标记控制落盘（全成功不写空文件、移除能持久化）。测试 `test_background_retry.py` 4 项：成功+瞬时故障第 3 次重试成功无死信/写死信后下次启动恢复移除/文件缺失保持 NULL 不进死信/死信文档文件被删从台账移除。
