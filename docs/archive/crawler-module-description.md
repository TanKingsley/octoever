# 爬虫采集模块完整描述文档（现状基线）

> 状态：**现状全景描述**（2026-08-31 全量代码核实），非设计稿。
> 用途：系统性优化的基线。所有板块/功能/弊病均以当前代码为准，文档声称为辅、核实为主。
> 关联：crawler-design.md（设计草案）、crawler-code-map.md（后端导航）、crawler-capability-report.md（能力报告）、crawler-optimization.md（双代理审计）、crawler-production-gaps.md（生产缺口评估）。

---

## 0. 一句话定位

爬虫采集模块是平台的**数据供给层**：把公网页面/API 变成「抽取引擎的输入 + 落库可查的表」，补上「公网数据从哪来」这一段。**强模块、弱接线**——功能完成度很高（后端 33 文件 7475 行，前端 39 文件，7 次数据迁移），但「谁写配置、谁读配置、谁触发可查性」的边界含糊，存在一批安全/正确性/维护性弊病（见 §10）。

---

## 1. 模块定位与闭环

```
公网 → 爬虫(供给) ──①──→ 抽取引擎(治理) ──→ 落库成表 ──②──→ 租户数据源 ──→ NL2SQL/RAG 问答(消费)
        抓取/解析                   结构化/审核               注册可查                解读数据
```

- **① 供给**：爬虫把页面/API 变成 `[{ref:"crawl:{url}", content, _crawled_at, ...}]`。它是抽取引擎的**第 5 种数据源类型**（`extraction/engine_sources.py` `_read_crawl`），不是独立 pipeline。
- **② 可查**：落库表自动注册数据源 + 进 schema 索引（`_ensure_crawl_landing_queryable`）→ NL2SQL 可问；另有版本快照 + as-of 时间回溯。
- **默认解耦**：`CRAWL_EXTRACTION_LINK=False`（独立模式）时，爬虫**直落路径**只写目标库、不自动接 NL2SQL；闭环是终极目标，开关/超管 UI 可随时打开。

### 三条接线（与平台其他部分的关系）

| 接线 | 内容 |
|---|---|
| API 层 | 两个 router 挂 `/api/v1/crawl`（`crawl/routes.py` + `crawl/data_source_routes.py`）；`/crawl-dist` 静态站 + `/crawl` 页面壳（`main.py:334-346`，显式页面注册表，无 SPA catch-all） |
| 数据层 | 采集源 `cs_` / 站点台账 `sds_` / NL2SQL 落库连接 `ds_` 三种配置全塞 `Tenant.config` JSON（零迁移）；无界历史进 `crawl_versions` / `crawl_runs` 两张 meta 表 + `platform_settings` 键值表 |
| 能力层 | 抽取引擎 `_read_crawl` 消费 crawl 源；落库侧 `_ensure_crawl_landing_queryable` 打通 NL2SQL；`crawl/asof.py` 在 pipeline Step 7b 做 SQL 改写实现时间回溯 |

---

## 2. 板块总览

### 2.1 后端（`src/octoever/crawl/`，35 文件 8143 行）

按职责分 7 组：

| 组 | 文件 | 一句话职责 |
|---|---|---|
| 执行链 | routes.py(985) / runner.py(379) / engine.py(679) / fetcher.py(222) / renderer.py(69) / parser.py(288) / orchestrator.py(96) | 对外端点（含增量基线重置 + v0.35 模板管理） / 统一启动器（装载/回写已见基线） / 抓取引擎（核心，增量 diff + v0.37 render_wait） / 网络层（渲染取帧稳定化转发） / JS 渲染（domcontentloaded + 有界 networkidle 等数据） / 解析器 / 多源并发批量 |
| 合规·安全·反爬·质量 | compliance.py(216) / security.py(207) / robots.py(103) / anticrawl.py(123) / quality.py(202) / drift.py(117) / metrics.py(166) / redact.py(56) | 自动检查 / SSRF+黑名单+授权域 / robots 尊重 / 反爬自适应暂停 / 内容质量护栏（含增量空轮 all_seen 豁免） / 漂移告警 / Prometheus 指标 / API 凭据脱敏 |
| 配置存储 | source_store.py(559) / template_store.py(345) / detect.py(106) | 采集源 cs_* Tenant.config CRUD（敏感字段重审批 / output 归一 / incremental 白名单）/ 用户解析模板 `utpl_*` CRUD（孤儿守卫 + 复制派生 + 凭据/去向硬剥） / 简单模式 URL→类型+模板自动识别 |
| 数据落库·版本·导出·增量基线 | persist.py(212) / versioning.py(400) / asof.py(190) / export.py(336) / runs_store.py(358) / artifacts.py(94) / seen_store.py(98) | 落库+闭环接线 / 快照版本+恢复+TTL / 时间回溯 / CSV/Excel 文件导出（表+快照两源；单元格守卫 + 超长正文自动外置 zip） / 任务表读写+重试+配额累计+投放状态回填 / 导出文件产物落盘（原子写+跨日命中）+ TTL / 已见 URL 增量基线读写删（crawl_seen meta 表） |
| 调度·配置·运维 | scheduler.py(245) / cronviz.py(78) / settings.py(48) / quota.py(46) / usage.py(187) / templates.py(147) / locks.py(148) | 60s 定时 / cron 可视化 / 闭环开关 / 每日配额 / 资源大盘 / 模板市场 / 分布式锁 |
| 站点台账 | data_source_store.py(499) / data_source_routes.py(309) | 站点资产台账（sds_*）CRUD + 入口链接 + 采集源归属联动 |
| 元 | `__init__.py` | 包说明 |

### 2.2 前端（`frontend-crawl/`，独立 Vite 工程）

- **7 视图**：驾驶舱 / 数据源管理 / 采集源管理 / 采集源详情 / 任务历史 / 资源大盘 / 审批管理
- **26 组件**：SourceFormModal(1216 行 6 步向导) / TemplateMarketModal（含 admin 管理视图） / TemplateEditModal（v0.35 三来源取餐编辑器） / TaskDetailDrawer / TaskDeliverModal / SnapshotModal / CheckDetailModal / RejectModal / ConfirmModal / ApprovalQueue / DataSourceDetailDrawer / DataSourceFormModal / DataSourceImportModal / UrlLinkEditor / LedgerParseEditor / ParseOverrideField / ColTypeField / ColTypeVocabModal / SiteSelect / PreviewDebugPanel / KpiRow / PipelineStrip / QuickCreateCard / RiskAlertItem / WorkflowNodeCard / **InlineErr**（v0.56 就地失败条） / icons.js
- **5 stores**：sources / dataSources / confirm / ui / app
- **工程**：零依赖 hash 路由（自研，无 vue-router）、单 bundle（240KB 无 code-splitting）、ESLint9 flat + vitest 10 测试文件、产物 hash 提交 `static/crawl-dist/`（CI 硬闸保证与源码同步）。

---

## 3. 数据模型与存储

### 3.1 四种配置共写 `Tenant.config` JSON（零迁移）

| Store | 语义 | config key | id 前缀 | 谁写 |
|---|---|---|---|---|
| CrawlSourceStore（`crawl/source_store.py`） | 采集源 | `crawl_sources` | `cs_` | editor 创建、super 审批 |
| CrawlTemplateStore（`crawl/template_store.py`，v0.35） | **解析模板用户资产**（内置 6 preset 仍读代码 `templates.py`，两者合并目录展示） | `crawl_templates` | `utpl_` | admin |
| DataSourceStore（`crawl/data_source_store.py`） | **站点台账**（业务资产：名称/主域名/分类/标签/入口链接，链接行带 `template_id`+`remark`） | `data_sources` | `sds_` | admin |
| DatasourceStore（`utils/datasource_store.py`） | **NL2SQL 落库连接** | `datasources` | `ds_` | admin |

**关键区分**：一个采集源内部同时挂两种引用——顶层 `data_source_id`(sds_*，台账归属，联动强制授权域名) 与 `output.datasource_id`(ds_*，落库目标库)。两套数据源语义**永不合并**（`data_source_store.py:1-17` 模块头显式警告）。v0.35 起第三、四键共存：`crawl_templates` 用户模板与 `crawl_sources`/`data_sources` 同 cell（整 cell 深拷贝写回，先例 `data_source_store._sources()`），存量零迁移。

### 3.2 meta 库表

| 表 | 用途 | 关键列 |
|---|---|---|
| `crawl_versions` | 每次落库记一条不可变快照 | id/tenant/source_id/source_name/target_table/datasource_id/task_id/snapshot_at/row_count/data(JSON)/config(脱敏源配置) |
| `crawl_runs` | 一次抓取 = 一条任务行 | status(running/success/partial/empty/error/cancelled/paused)/trigger(manual/schedule)/fetched/produced/error/failed_urls(JSON)/retry_count/next_retry_at/quality_flags —— `paused` = 任务暂停（与 `cancelled` 同为终局态，`finished_at` 非空）；无 CHECK/枚举约束，新增取值零迁移。**注意 `crawl_run_rounds.status` 不含 paused**（持续任务不支持暂停）。**`partial`/`empty` 是采集成效判定**（见 §5「任务终局状态」），不是「进程是否崩」——`success` 原先只是初值，抓了 N 页一条没提出也显示「完成」，v0.52 起如实拆出 |
| `crawl_seen` | 增量源「已见 URL」持久基线（append-only 无界，逐源） | id/tenant_id/source_id/url/first_seen_at |
| `platform_settings` | 平台级键值：配置覆盖 + 巡检去重账本 | setting_key(PK)/value/updated_at |

### 3.3 迁移链（8 个 crawl 相关，线性无分支）

`e2f3a4b5c6d7`(crawl_versions) → `f1d2e3f4a5b6`(crawl_runs) → `a2b3c4d5e6f7`(failed_urls) → `a3b4c5d6e7f8`(versions.config) → `a4b5c6d7e8f9`(platform_settings) → `a5b6c7d8e9f0`(retry) → `b6c7d8e9f1a2`(quality_flags) → `c4d5e6f7a8b9`(crawl_seen + **孤儿 incremental 键清理**)。全局 alembic 链线性无分支，quality_flags 之后还隔若干平台迁移（ACL/收藏/SSO/rule_id 加宽 `a7b8c9d0e1f2` 等），v0.34 链头即 `c4d5e6f7a8b9`（startup 不自动 migrate，需手动 `alembic upgrade head`）。

### 3.4 其他存储

- **原始 HTML**：`data/{tenant}/crawl_raw/{source}/{日期}/{url_hash}.html`，单文件 ≤2MB，默认留 7 天自动清理。
- **落库表**：按 `output.target_table` 建表，`source_ref` 第一列（血缘一等公民，`ref = crawl:{url}` 稳定键）。

---

## 4. 权限模型（复用 JWT + RBAC，无新权限体系）

| 角色 | level | 爬虫侧能力 |
|---|---|---|
| viewer | 20 | 读：源列表/详情、任务历史、版本、模板、配额、大盘、cron 预览 |
| editor | 40 | 建/改/删采集源（草稿与未批准）、立即抓取、试抓预览、提交审核、终止任务、**任务暂停**（POST /tasks/{id}/pause）、**重置增量基线**（DELETE /sources/{id}/seen）、建源绑 `template_id` 血缘（只引用，不能建模板） |
| admin | 100 | 站点台账（sds_*）读写、**解析模板（`utpl_*`）新建/编辑/复制/删除** |
| super_admin | 200 | 审批 approve/reject、恢复快照、删除 approved 源/版本、恢复反爬暂停源、切闭环开关、启停 approved 源 |

写权限**有意不对称**：采集源写=editor，台账写=admin，approved 源改/删=super_admin。权限 helper 仅 `_require_role`（`routes_extraction_utils.py:10`，level 表）+ 本地 `_require_super_admin`。

---

## 5. 后端功能描述

### 5.1 采集源生命周期（两级审批）

状态机：`draft →(submit)→ auto_check → pending_approval →(approve) approved /(reject) rejected`，rejected 可重新提交；approve 自动置 `enabled=True`。

- **自动检查**（`compliance.run_auto_check`，同步）：① 结构（种子⊆授权域名、URL 合法）② robots.txt ③ 种子可达性 ④ 选择器命中（list_page 才有）。任一失败 → rejected + 原因 + `last_check` 明细。有整体超时（`CRAWL_AUTO_CHECK_TIMEOUT_SECONDS=60`）。
- **运行时合规红线**（`engine._may_fetch`，每次抓取强制）：授权域名硬校验（子域同判 + 支持填完整 URL/根域）+ 全局域名黑名单 + robots.txt 尊重。
- **敏感字段编辑重新审批**：已启用源改 seeds/allowed_domains/output/type/data_source_id → 自动打回重审并停用。

### 5.2 抓取执行链

```
POST /crawl/sources/{id}/run (或调度器)
  → runner.launch_run()            # 分布式锁单飞 + 配额预检 + 反爬闸 + 写 crawl_runs 行 + 增量源装载持久 seen 基线
  → engine.run_crawl()             # 按 5 种类型抓取/解析/去重（增量源跨轮已见 URL diff）
      → fetcher()                  # httpx 异步 / 代理池轮换 / Cookie / 表单登录 / 自定义头 / 重定向链黑名单 / legacy_tls 老式重协商兼容
      → renderer()                 # playwright 可选（未装自动降级）
      → parser()                   # CSS/XPath 自动识别 + 翻页 + 编码修复 + sitemap 生成器
      → 每 URL 判定                 # 授权域名 / 黑名单 / robots / 限速 / 配额预算 / 反爬退避 / 增量基线命中（list_page/sitemap）
  → drift.record_run()             # 选择器命中率漂移评估
  → quality.record_quality()       # 内容质量护栏（空产出等；增量空轮 all_seen 豁免）
  → runner._resolve_status()       # 由 quality 事实判终局：no_data→empty / partial→partial / 否则 success
  → persist.persist_crawl_results()# 按 output.mode 分发：db→写表+具体快照+闭环接线；none/file→不碰业务库，产出非空留空表留存快照（file 另写产物文件，详见 §5.4）
  → runs_store.finish_run()        # 回写 status/fetched/produced + 失败重试布防
  → seen_store.add_seen_urls()     # 增量源把本轮新抓 URL 写回 crawl_seen 基线（success/partial/empty/error/cancelled/paused 都写已抓部分；基线装载失败=空基线全量兜底）
```

**老式 TLS 服务端兼容（`legacy_tls`）**：老政府站 / 老 IIS 不支持 RFC 5746 安全重协商，OpenSSL 3.0+ 默认拒绝**首次握手**，报 `ConnectError: [SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED]`（用户 2026-09-11 报的江西省厅即此类）。开关置回 `OP_LEGACY_SERVER_CONNECT`（`0x4`）即可采集 —— **不是 `verify=False`**：证书链与 hostname 校验全程不变（只放宽「服务端不支持 RFC 5746 时还允不允许完成首次握手」，残留风险 = 重协商阶段 MITM 前缀注入，对公开只读页面可接受）；默认关、开启落 WARN。生效层级 = **站点档案「访问风控」权威 + 源级兜底**（与限速/超时/重试/代理/渲染同族，归属源随站点档）。**合规探测通道同步透传**，否则「开了开关仍过不了自动检查 → 批不下来 → 端到端白做」。三处出口共用同一份人话文案（`fetcher.legacy_tls_hint()` 单一事实源）：①「自动识别」直接给指引（**用户最可能撞在这**，此刻还没有源配置可开）；②试抓预览 0 命中归因出 `kind="tls_legacy"`；③正式 run 的 `failed_urls[].reason` 由 `engine._conn_fail_reason()` 把不可读原始串换成人话（顺带修掉 `[:120]` 截断 SSL 细节）。**Py3.11 没有 `ssl.OP_LEGACY_SERVER_CONNECT`**（3.12 才加）→ `getattr(..., 0x4)` 兜底。Playwright 渲染路径不适用（Chromium 自带 RFC 5746 回退）。

**任务终局状态口径（v0.52）**：`status` 原先是**初值 `success`**，只有异常路径才改写 → 「success」实际等于「进程没崩」，于是「抓了 N 页一条没提出」也在任务历史显示「完成」（生产库近 30 条 run 里 23/49 条 `success && produced==0`）。现由 `runner._resolve_status(quality)` 依 `quality.py` 的**事实字段**判定：

| 终局 | 判据 | 语义 |
|---|---|---|
| `empty` | `produced == 0` 且非增量空轮（`no_data`） | 一条都没提出。**不看 `fetched`** —— 0 页请求也 0 产出（全被 robots/黑名单拦）同样算 |
| `partial` | `produced > 0` 且（`detail_total > content_hit` 或 outcomes 有 4xx/5xx/error） | 有产出但不完整 |
| `success` | 其余 | 正常跑完 |

- `partial` 用**事实判定**，不引入「命中率 < X%」这类人为阈值。`miss_detail`/`content_hit` 只在引擎「有真实选择器信号」时计数，整页兜底源两者恒 0 → 不误判。
- **增量空轮豁免**：`all_seen`（`seen_skipped>0 && seen_new==0 && produced==0`）0 产出是常态 → 仍 `success`。
- **`empty`/`partial` 不进告警与重试谓词**（谓词只认 `status=="error"`，一字未改）：不触发任务失败告警、不布防自动重试；质量告警链路（`rule_id=crawl_quality`，连续 N 次 `bad`）照旧兜底。`partial` **不并入 `bad`** —— 并进去会让「部分采集」开始告警，属行为扩大。
- **收手 run 也落 `quality_flags`**（cancelled / paused / 反爬 / 意外异常四个分支都调 `runner._finalize_quality`，含 `outcomes` 与 `list_total/list_hit/detail_total/content_hit` 原始计数），不再留空串 —— 此前一条 117 页的 cancelled run 连采集率分母都进不去。**但 `record_quality`（告警）仍只在成功分支调用**：只落库、不告警。
- **能看到「是哪几条」**：任务详情抽屉的「失败 URL 样本」（≤20）**含提取层失败** —— 正文选择器 0 命中、标题选择器 0 命中（回退 `<title>`）都会记一条带 `extract:true` 的样本，与抓取层失败（连接/HTTP/黑名单）**分槽各 ≤10**。此前空正文只递增 `metrics.parse_fail` 与 `miss_detail` 计数、**不记 URL**，`partial` 只有数字没有清单。
- **不回填历史行**：新状态只对新跑的 run 生效。
- 前端「成功率」**正名为「可达率」**（口径 = `ok/(ok+4xx+5xx+error)`，即 HTTP < 400 比例，**不是**采集成功率）；新增「**采集率**」= `(list_hit+content_hit)/(list_total+detail_total)`（聚合 `crawl_runs.quality_flags` 原始计数，`total==0` 显 `—`）。**不落 `drift.hit_rate`** —— 它在 `total==0` 时返回 `100.0` 是假值，故落原始计数让前端自己算。

**手动终止 vs 任务暂停（共用一套收手机制）**：两者都是协作式收手 —— `runner.request_signal(run_id, kind)` 置位 `asyncio.Event` → 引擎在抓取边界抛 `CrawlCancelled` → `_persist_partial` 把已抓部分落库。**唯一差别是 `runner._pause_intent` 里有没有记这一笔**：在 → `status=paused` + `error="已暂停，可继续"`；不在 → `status=cancelled` + `"已手动终止"`。`request_signal` 是那两个容器的**唯一写者**（同一把 `_cancel_lock` 内一起改），否则暂停落在 finally 清理之后会永久泄漏 run_id。paused 是终局态：不触发失败告警、不布防自动重试（谓词都只认 `status=="error"`）、可删可导出、**受 TTL 清理**（保留期到点行连同「继续」入口一起消失，刻意不做特例）。**「继续」= 对该源重新发起一次采集**（复用 `POST /sources/{id}/run`，后端无 resume 路由），不是游标续跑；真·断点续跑靠源级「增量」开关（`incremental=True` 且 `type ∈ {list_page, sitemap}` → `crawl_seen` 跳过已抓 URL），前端按同一白名单如实标注按钮后果。**持续任务（continuous）不支持暂停**（父行会被下一 tick 的 `start_continuous_round` 刷回 `running`）→ 409。

**三处入口 + 措辞分家（2026-09-10）**：暂停当前这一轮有**三处**入口 —— ①「任务历史」行上 ⏸（原有）+ 其详情抽屉；②「任务详情抽屉」组件（`TaskDetailDrawer.vue`，DashboardView 用）；③「采集源管理」卡片上 ⏸（运行中时 ▶「立即抓取」**原地换成** ⏸，走同一个 `POST /tasks/{id}/pause`，run_id 取自 `store.runs` 的 running 行；持续任务/账本轮显示**禁用态 + tooltip** 而非可点的死路）+「采集源详情」本源任务历史表。三处 ⏸ **都不弹确认框、点击即发**，状态改由按钮自身表达：后端返回的 `"pausing"` 只是**已受理**（引擎在页边界才收手，此刻 run 行仍是 `running`，乐观翻成 paused 会说谎），故按钮转 spinner + 「**暂停已受理**」，`watch` 在行落 `paused` 后自动复位。**「终止」也是这三处、也无确认框**（受理后转 spinner「终止已受理」；仅剩「重试/批量重试」保留二次确认）。**「继续」同样是这三处入口、同样无确认框**，如实说明（断点续跑 vs 从头重抓 + `append` 警告）由 `stores/sources.js` 的 `resumeTip(t)` **单源下发** —— 本会话踩过的坑：只改一处 → 用户两次报「还有弹窗」。而右上「**启用**」开关是**调度开关**（`PUT /sources/{id}` 只写 `enabled`，关掉**不影响正在跑的这一轮**），故其文案从「暂停调度」改为「**停用调度**」、胶囊「已暂停」改「**已停用**」—— 「暂停」一词**专指任务暂停**，避免两个正交语义混用（这是该 UI 的主要误读源）。

**解析优先级 = 「入口 > 站点 > 源级」，按键无条件覆盖（v0.49.1 起；v0.53 补可见化；v0.54 台账接管显式化；v0.58 入口链接级真分流）**：归属源的站点 `parse_default` 由 `access.effective_source` **merge 进源级 `parse`**（全种子兜底；`fields` 唯一例外：站点 fields 只在源级为空时补入），带 `parse_override` 的种子**另发一条 URL 规则**进 `parse_rules`；无归属装配源则由 `_apply_ledger_rules` 每轮实时重算 `parse_rules`（站点默认 → 域名规则，被选种子 override → URL 规则），引擎 `_resolve_parse_for` = `base ∪ 域名规则 ∪ URL 规则`（URL 规则恒最优先），逐 URL 分流。**v0.58 修的是粒度错配**：≤v0.57 override 被**摊平进整源 `parse`**（存储是 URL 精确、解析却是整源）→ 同域名的其它栏目种子被这条 JSON override 污染（湖北 `gat.hubei.gov.cn` 事故：`data_path=data` 套到两条 HTML 种子 → 合规检查拿 HTML 当 JSON → 0 条、源批不下来）。现 override **只作用于那一条入口链接及其详情页**（详情靠 `run_crawl` 局部 `detail_parse` 旁挂表按「发现它的种子」归属，**仅同 host 继承**以保住装配源跨站语义）；**行为键随 override**（`max_pages`/`include_title`/`include_content` 随 URL 规则，域名规则仍剥除）；`engine._rules_of` 同步收 `urls` 规则（否则分支不进）、`compliance._selector_check` 含 URL 规则时改**逐种子探测**（纯域名规则老装配源维持跳过，不追溯判失败）。**v0.54：台账接管只对打了 `parse_from_ledger=true` 的无归属源生效** —— 此前判据是「种子域名命中台账任一站点」（`_apply_ledger_rules` **不看 `data_source_id`**），于是「我没关联站点」≠「不受站点台账影响」：只为测试建的源撞上同域站点就被接管，用户全程无显式动作（源 `cs_b2d58e08b52f` 17 页 2 页 `content=0` 的根因）。现手配源 `parse_rules` 运行期恒 `[]`（**含清空存量域名命中快照** —— `engine._rules_of` 与 `compliance._check_selector` 都直读它，留着会「合规按快照跳过探测、运行时却已不合并」）。标记**唯一置位入口 = 装配屏**（`SourceFormModal.runAssemble`），存量装配源走 `scripts/backfill_parse_from_ledger.py`（固定 id、默认 dry-run）。**可见化**：v0.53 起「谁在生效」在**四处**直接可见：① 采集源表单 ③解析 卡（逐键「运行时实际用」+ 出处 + 「源级此处填的运行时**不生效**」，卡级汇总只在取值真的不同时出；v0.54 补 `.ce-ledger-note` 中性反向说明「有同域站点但本源未启用台账解析，本表选择器不会被它覆盖」）；② 试抓预览面板「服务端实际生效的解析」块（渲染后端 `parse_used`，**不是前端镜像**；v0.54 出处标签优先读后端 `ledger` 痕迹 —— 归属源的台账值是被静默并进 `parse` 的，否则会被错标成「源级配置」）；③ 站点档案 卡③（有 N 个关联采集源时反向提示「本层非空即无条件盖过源级同键」）；④ **采集源详情页「解析」卡**（v0.55）——此前该卡直读源级 `parse` **快照**，归属源显示的是「不是真正跑的」选择器；现改读 `GET /sources/{id}` 的 `runtime_parse`（= `access.runtime_parse_display`，内部即 `effective_source` 的产物再摊平，**不另立第三份合并**），逐行给生效值 + 出处标签，被盖掉的键标「源级此处填的 X 运行时**不生效**」；装配源改按域名分组列 `parse_rules`（行为键不进规则，UI 不标「缺失」）；站点在册但未声明解析时是中性说明「按源级生效」而非告警（`from` 为空是**合法常态**，故 mode 判据用「`data_source_id` + 站点查得到」而**非** `_parse_from` 是否缺席）。⚠️ **试抓面板的绿色命中徽标是浏览器按你当前草稿数 DOM 的本地核对，不代表服务端提取结果** —— 这是「我明明测试是可以的」的来源；服务端实际用哪个选择器只看 `parse_used`。

**5 种采集源类型**：`single_page` / `api` / `list_page`（分页模板 `{n}`）/ `sitemap`（生成器惰性）/ `whole_site`（BFS 站内递归，`crawl` 块 max_depth≤8/max_pages≤2000/min_content_len，薄页不产出但仍跟随）。URL + 内容双去重；`fetch_limit` 产出上限；单 URL 失败隔离 + `failed_urls` 样本收集（≤20，**抓取层与提取层各 ≤10 分槽**：连接/HTTP 错误，以及正文·标题选择器 0 命中 —— 两类排查方向不同，混在一槽会让高频的正文 miss 挤掉 HTTP 失败样本）。

**持续增量（v0.34，list_page/sitemap 专用）**：源级 `incremental` 开关（默认 false=旧全量行为零扰动）打开后，每轮仍抓列表页/解析 sitemap（便宜、命中率口径不变），**只对未抓过的新 detail 发详情请求**（`seen_baseline` 命中即跳过计 `seen_skipped`），新抓成功 URL 经 `seen_out` 回写 `crawl_seen` 基线（HTTP≥400 失败下轮重试）；`fetch_limit` 仍钳详情量。**入账口径 = 抓取与提取都成功**（2026-09-10 修）：正文选择器 0 命中 → 该行被 `_emit` 丢弃（产出 0 条）→ **不入基线、下轮重抓**（此前 HTTP<400 即入账，选择器写坏 = 整批 URL 被判死刑且永不自愈）；代价是选择器坏掉期间每轮重抓这批 URL，改好即自动补齐。全已见空轮（fetched>0 且 seen_skipped>0 且 produced==0）→ `quality_flags.all_seen` 豁免（不判 empty/bad，免短间隔告警噪声）；列表页真失效（0 链接、seen_skipped==0）仍告警。**边界**：single_page/api（种子即内容，无跨轮 diff）、whole_site（URL-only 会漏改版）不接入；preview/试抓不套基线；URL-only 语义（内容指纹比较默认关、另轮）。重置：`DELETE /sources/{id}/seen`（editor）清基线 → 下一轮恢复全量重抓；删源自动连带清基线。

### 5.3 四层护栏

| 层 | 实现 | 要点 |
|---|---|---|
| 合规 | compliance.py | 提交自动检查 + 黑名单探测前拒绝；探测走与运行时同通道（代理/Cookie/请求头/**legacy_tls** —— 不同步的话开了开关的源仍会被自动检查判不可达，批不下来） |
| 安全 | security.py | SSRF（内网/环回/保留段/裸 IPv6/尾点域名，`CRAWL_ALLOW_INTERNAL_TARGETS` 开关）；全局黑名单（子域同判）；授权域名归一化（bare_domain/host_in_allowed） |
| 反爬 | anticrawl.py + fetcher | 403/429 固定退避 → 连续超阈值自动暂停源 + 冷却恢复 + 超管手动 resume；代理池/静态 Cookie/表单登录/JS 渲染全可配置默认关 |
| 质量 | quality.py + drift.py | 内容 hash 去重率 / 低文本 / 空产出标记；连续 N 次全空闩锁告警；选择器命中率漂移告警（连续低命中只告一次）；**增量空轮 all_seen 豁免**（seen_skipped>0 且 produced==0 不判 empty/bad——列表页照抓成功 ≠ 抓取失效，短间隔调度不刷告警）；另出 `no_data`/`partial` **仅供任务行状态判定**，**不驱动告警**（见 §5.2 任务终局状态口径） |

### 5.4 落库 / 快照 / as-of / 导出 / 投放

- **产出去向 mode**（`output.mode` ∈ `db`/`none`/`file`）：`db`=落库到目标库（**缺省/非法值统一归一为 `db`**，存量/旧 API 零扰动）；`none`=不落库；`file`=不落库但每跑自动写文件。`output.file_format ∈ {csv,xlsx}`（仅 file 时有义，默认 csv）。mode 属**敏感字段**（改即重新审批）；「新源默认不落库」= 前端新建默认发 `mode:"none"`，后端不改默认。
- **落库**（`persist.py`）：`write_rows_to_table`（同步 upsert/skip/append 循环，db 路径与跑后推送共用）＋目标 `datasource_id`(ds_*，空=空间默认库) / `target_table`(默认=源 ID) / `conflict_strategy`(skip 幂等 / overwrite 覆盖 / append 追加)；建表/补列幂等（表名经 `safe_table_name` 白名单）。
- **不落库恒留存**：`none`/`file` 运行**完全不碰 connector/业务库**，产出非空则 `record_snapshot(target_table="", datasource_id="")` 留一份空表快照（含脱敏后源配置）；run 行回填 `target_table=""` → 落库表列显 `—`，投放状态从留存快照推导（`crawl_runs` 零迁移）。快照 TTL 每日清理（`CRAWL_SNAPSHOT_TTL_DAYS=7`，**统一管所有 crawl_versions 快照**，含落库源的版本历史/restore/as-of 窗口）。
- **文件输出**（`export.py` + `artifacts.py`）：file 运行把产出行写 `data/{tenant}/crawl_export/`（`CRAWL_EXPORT_DIR` 可覆盖）`{run_id}_*.csv/xlsx`（UTF-8 BOM + Excel 公式注入防护，`_crawled_at` 不导出；**有单元格超 32767 字时改出 `.zip`**——表格 + `content/*.txt` 完整正文）；跑后任意 run 均可从落库表或留存快照重新导出；按 `CRAWL_EXPORT_TTL_DAYS=7` 每日清理。
- **跑后投放**（`routes.py`）：`POST /tasks/{run_id}/deliver/db`（editor）读该 run 留存快照 → `write_rows_to_table` + 闭环接线（`effective_extraction_link()` 时 `_ensure_crawl_landing_queryable`）+ 记一条**具体表**快照 + 回填 run 行；守卫 404→running 409→已落库 400→无留存 400→ds 不存在 400。同 task 可能两条快照（空表留存 + 具体投放）——**空表快照 restore 被禁**（`restore_version` 抛「未落库…先推送落库」），具体表快照可 restore/as-of/NL2SQL 深链。
- **闭环联动**：`effective_extraction_link()` 为真时 `_ensure_crawl_landing_queryable`（自动注册数据源 + schema 索引 → NL2SQL 立即可查）。**注意**：抽取路径对 crawl 源**无条件**接线，直落路径受开关门控（见 §10-B12）；推送落库路径同受开关门控。
- **as-of 时间回溯**（`asof.py` + pipeline Step 7b）：NL2SQL 问数带 `as_of`（版本 id 或 ISO 时间）→ `apply_asof` 把命中表的 FROM 改指影子表 `__asof_{ver}_{token}`（token 防并发碰撞）→ 执行后 `drop_shadow_tables` 零残留；`gen_result.sql`/缓存/历史一字不动。
- **导出**（`export.py`）：`GET /tasks/{id}/export?format=csv|xlsx`（默认 csv）——`target_table` 非空走落库表；为空则读留存快照生成；**无留存仍 400**（保 `test_export_guards`）。守卫顺序 running→409 先于无表→400。**单元格守卫**统一剥控制字符 + 超 32767 字截断标注；**命中超限格时自动改出 zip**（`data.csv|xlsx` + `content/*.txt` 完整正文 + `README.txt`），无超限则单文件不变 —— 根因是 Excel/WPS 单元格硬上限 32767（超了打开即串行错位）、openpyxl 静默截断。**不再「artifact 命中先取现成文件」**（产物按旧口径生成，回吐会把脏文件原样发出去）。下载文件名以服务端 `Content-Disposition` 为准（前端 `utils/download.js`）。

### 5.5 调度 / 配额 / 预警 / 运维

- **调度**（`scheduler.py`）：独立 60s tick（镜像 extraction 形态，但**是新建的** CrawlScheduler，非复用）；扫 approved+enabled 源，daily 整点 / cron（共享 `utils/cron.cron_match`）命中 → `launch_run(trigger="schedule")`；`_retry_due_runs` 原子捞起重试行（指数退避 120s→1800s，max 3 次，仅 schedule 触发重试）；每日快照 TTL + stale 清扫 + 导出文件 TTL（`cleanup_expired_export`）+ 反爬过期清除。分布式锁 `crawl:scheduler:{tenant}` 防多实例双 tick。
- **配额**（`quota.py`）：`CRAWL_QUOTA_DAILY_PAGES`(0=不限)，租户级本地自然日 `crawl_runs.fetched` 累计；启动前预算拒接 → 429；运行中 `fetch_budget` 循环顶优雅截断。
- **告警**（复用 alerts 链路）：任务终局失败（`crawl_failure`）/ 反爬暂停（`crawl_anticrawl_pause`）/ 漂移（`drift`）/ 配额越线 + 磁盘越线（`crawl_quota_warn` / `crawl_disk_warn`），渠道 = email/webhook/feishu/sms。
- **观测**（`metrics.py` + `utils/tracing.py`）：10 个 `crawl_*` Prometheus 指标（抓取/解析失败/去重/产出/新鲜度/运行时长/命中率/在跑源/队深），全带 tenant+source 标签；`trace_id` 贯穿 JSON 日志。
- **备份**（`scripts/backup.py`）：mysqldump/sqlite .backup + data/ 打包，原子落盘，每日定时（`BACKUP_ENABLED` 门控）。恢复流程见 docs/backup-recovery.md。
- **分布式锁**（`locks.py`）：MySQL GET_LOCK（独立 NullPool 引擎）+ SQLite 进程内锁回退。
- **优雅停机**：`drain_inflight_runs(30)` 排干在跑任务（CancelledError 按 cancelled 回写）；`/healthz` 存活探针（不查 DB）。

### 5.6 站点台账（数据源管理，sds_*）

- 站点资产台账 CRUD + 入口链接（嵌套 su_）+ 批量导入；名称/主域名/业务分类/标签/备注。
- **归属联动**（`_resolve_data_source_link`）：采集源归属台账 → 服务端强制 `allowed_domains=[台账主域名]` + 种子须在域内；改归属/敏感字段 → 重新审批停用。
- 守卫：域名去重；改主域名/删除有源则 400；台账停用后新建归属拒绝。
- **入口链接 → 采集源种子级联同步**（2026-09-11，口径翻转）：被 seeds 精确引用的入口链接
  **改 URL → 级联改写**引用源的对应种子、**删链接 → 从**引用源的 seeds **摘除**（同锁同事务原子落地，
  不再「被引用即 400」）。两条拦截：① 改写后新 URL 主机不在站点授权域名内 → 400（改后会被运行时
  域名闸静默拦掉）；② 删除会让某源变成零种子 → 400 并点名该源（`_validate_source` 硬要求 ≥1）。
  **站点侧级联豁免重新审批**（不经 `source_store.update` → 不触发 `submit_reapproval`）；
  源表单手动解除归属仍走原重审批路径。结果经响应体 `cascaded_sources` 回传，前端行内中性说明（不 toast）。
- **入口链接血缘 + 备注（v0.35）**：`urls[*]` 行新增 `template_id`（≤64，空=清血缘）+ `remark`（≤200）两键（`add_url`/`add_url_batch`/`_URL_EDITABLE_KEYS`/`update_url`，存量缺键与 `""` 等值零迁移）；路由层校验 template_id 命中模板目录否则 400（`_check_url_template`）。`cs_*.template_id` 同型血缘（见 §5.7）。

### 5.7 解析模板资产（v0.35，用户模板 `utpl_*`）

- **资产定位**：解析模板 = 跨站点复用、支持复制派生的结构预设。内置 6 preset（`crawl/templates.py` 代码，只读）+ 本租户用户模板（`Tenant.config["crawl_templates"]`）→ **合并目录**展示（项带 `builtin` 标志）。站点预设/采集源最终只绑 **模板 ID 引用**（纯血缘：改它不改运行时行为、不触发重审批，不进 `_SENSITIVE_FIELDS`）。
- **存储**（`template_store.py`）：`CrawlTemplateStore(TenantConfigStoreMixin)`，id `utpl_{uuid12}`。`create/update/delete/duplicate/catalog/resolve`；delete **孤儿守卫**（同 cfg 扫 `crawl_sources[*].template_id` + `data_sources[*].urls[*].template_id`，有引用 → 409 带引用方名，只扫本租户）。
- **安全归一化**：source 归一到十键全量同构；**硬剥种子/域名/归属站点/凭据**（fetch.cookies/login/headers 敏感头滤除、proxy/proxies 剥 userinfo）——GET /templates 对 viewer 无脱敏，模板绝不落明文；`output` 剥 `mode`/`file_format`（防复制内置应用后落库默认漂移）。
- **API（admin，routes.py）**：`POST /templates` / `PUT /templates/{id}`（白名单顶层键）/ `DELETE /templates/{id}`（孤儿守卫 409）/ `POST /templates/{id}/duplicate`；`GET /templates[/{id}]` 合并目录（viewer 可读）。内置模板编辑/删除 → 400（系统只读）。

---

## 6. 前端板块描述

| 视图 | 路由 | 能力 |
|---|---|---|
| 驾驶舱 | #/dashboard | KPI 六卡（总数/待审批/启用/累计产出/成功率/新鲜度）+ 配额用量进度条（三分支态）+ 闭环联动开关（超管）+ 管线四段带聚合统计 + 无源引导卡 |
| 数据源管理 | #/data-sources | 站点台账表格 + 搜索/分类/启用态筛选 + 客户端分页 + 批量启停/删除 + 详情抽屉（台账/入口链接/关联采集源 3 tab，入口行模板徽标+备注回显、URL 弹窗模板下拉+备注输入）+ 表单/批量导入弹窗（preset 行只读血缘徽标） |
| 采集源管理 | #/sources | 表格 + 搜索/状态/类型筛选 + 客户端分页 + 多选批量启停/删除（approved 超管口径；跳过项**静默**不弹 warning）+ 反爬暂停徽标 + 超管恢复 + 最近运行（live run_state 优先）+ 防双击 + **双率**（「可达率」= HTTP<400 比例（`ratePct`，原名「成功率」正名）；「采集率」= `(list_hit+content_hit)/(list_total+detail_total)`，聚合 `quality_flags` 原始计数、`total==0` 显 `—`）+ 最近一次终局的 部分采集/未采集到 徽标 + **运行中 ▶ 原地换 ⏸「暂停本次抓取」**（卡片上直接暂停当前这一轮，走 `POST /tasks/{id}/pause`，**点击即发、无确认框**；受理后按钮转 spinner「暂停已受理」，待 run 行落 `paused` 自动复位；持续任务/账本轮显示禁用态 + tooltip 说明） |
| 采集源详情 | #/sources/:id | **本源任务历史有 2s 自适应心跳**（有 running → 2s 刷实时 `fetched/produced` 并带跳动动效、同时刷 `src.run_state`；空闲 → 15s 兜底）+ 全配置 6 分区回显（含产出去向 mode/file_format；「解析」卡 v0.55 起显示**运行时实际生效值 + 逐键出处**——归属源随站点台账、装配源按域名列规则，源级快照被盖掉的键当场点名）+ 立即抓取 + 反爬恢复 + 本源版本快照表（空表快照标「保留」+ 恢复禁用）+ 本源任务历史（**可暂停/继续 —— 第三处入口，均无确认框**；继续的如实说明挂按钮 `title`，走 `store.resumeTip(r)`；受理后按钮转「暂停已受理」/ 推送落库 / 导出文件）+ NL2SQL 深链 + **增量模式徽标 + 已见 N 条·重置基线**（list_page/sitemap 增量源，editor） |
| 任务历史 | #/tasks | **服务端分页** + 源/状态/时间三筛选（状态含「已暂停 / 部分采集 / 未采集到」）+ 详情抽屉（失败 URL 样本 —— **含正文/标题选择器未命中**的提取层失败，与抓取层失败分槽/重试次数/质量标记）+ 手动终止 + **任务暂停 / 继续**（**两者均无确认框，三处入口共用**：暂停点击即发、受理后按钮转 spinner「暂停已受理」；继续的如实说明由 `stores/sources.js` 的 `resumeTip()` 单源下发给按钮 `title`，标注「断点续跑」还是「从头重抓」，据源级 `incremental` + 类型白名单 `list_page`/`sitemap`，`append` 策略再追一句重复行警告）+ 重试（**保留**二次确认，**`error` 与 `empty` 可重试**）+ **推送落库**（未落库留存 run，editor）+ 导出 CSV/Excel（`success`/`partial` 且有产出）+ 落库表深链 + **自适应心跳**（有 running → 2s 刷新实时进度 `fetched/produced`；空闲 → 15s 兜底，别处跑完的轮次自动回显）+ **增量「新增 X · 跳过已见 Y」pill + 空轮「全已见」文案**（quality_flags 轻量展示） |
| 资源大盘 | #/usage | KPI 五卡 + 配额/磁盘预警进度条（阈值变色）+ 近 14 天抓取/产出双柱图（手写 CSS 无图表库）+ 按源排行 |
| 审批管理 | #/approval | 超管队列（4 项合规明细 chip + 批准/拒绝）+ 「我的提交」按创建人过滤 |

**新建向导 = 6 步右侧抽屉**：①基础（名称/类型/归属数据源/种子 URL/授权域名/robots/UA）②抓取&反爬（限速/超时/重试/代理/代理池/JS 渲染/**渲染等待(s)**/Cookies/请求头/登录）③解析（条目/内容/分页选择器，CSS+XPath；**逐键「被站点接管」徽标 + 运行时实际生效值 + 出处**，取值与源级不同时卡级汇总警示 —— v0.53）④调度&入库（daily/cron/manual + **监控频率快捷项**（5/15/30/60 分钟 · 每 2/6/24 小时 → 一键填 cron，复用实时预览）+ **增量模式开关**（仅 list_page/sitemap 显示：只抓新增 URL）+ cron 实时预览 + 原文保留天数）⑤**产出去向**（不落库 / 落库到数据库 / 输出到文件分段控件——db 显目标表/冲突策略/落库数据库；file 显文件格式 csv/xlsx；none 提示「跑完可从任务推送落库或导出文件」；新源默认**不落库**）⑥告警（漂移 + 任务失败两组渠道）。含模板回填横幅（选中模板落 `template_id` 血缘 + 回填结构）、敏感字段重审批横幅（mode/file_format 改即重审批）、SSRF/黑名单前端镜像、试抓预览弹窗。模板市场入口在顶栏「从模板创建」（空态引导卡无模板入口）；**v0.35 admin 管理视图**：头部「新建模板」+ 内置/自定义 tag + 自定义卡 编辑/复制/删除；**TemplateEditModal**（新建 = 内置基座 / 从采集源导入 / 复制模板三来源取餐 + 精简字段；编辑 = 元数据 + 结构字段，调度/去向等沿基座保留）。quick 从站点选入口链接带模板徽标，选中即血缘下落（`pickUrl` 只落 `template_id`，不自动套模板结构）。

**跨页联动**：驾驶舱「运行记录」/详情页「在任务历史查看全部」→ 任务页筛选 chip；落库表/快照 → NL2SQL 工作台深链（`nl2sql_preset_table` localStorage，只传**表名**不带 as-of）。

**提示层（v0.56 重做，两层）**：① **全局提示队列**（`stores/app.js` 的 `t()` + `App.vue`）——
`error` **常驻到手动关闭**（本模块已把告知型提示全删，留下的全是「用户需据此改变行为」的失败
回执，3s 闪走等于没提示且无处回看）；`warning` 8s；同级别同文案**合并计数**（批量逐条失败不再
堆一串相同长条）；同屏上限 4 条、超量**优先挤掉非 error**；带级别图标 + `×` + 多条时「全部关闭」；
位置从顶部居中改**右下**（失败不再自走，顶中会永久压住页头）。CSS 只能从 `crawl.css` **同名覆盖**
`extraction.css` 的 `.toast*`（后者是跨模块共用红线，见 §2.2 前端）。② **就地失败条**
（`utils/actionError.js` + `components/InlineErr.vue` / `.inline-err`）——**详情面**（采集源详情页
各卡、站点详情抽屉）的动作失败改长在触发它的卡片里：详情页 4 槽（运行卡「恢复采集」/增量基线/
版本快照「恢复」/任务历史「终止·暂停·导出」），站点抽屉 3 处（入口链接保存复用既有 `cascadeNote`
红字槽、导出、导入弹窗内读文件/提交）。**列表行内不给槽位的仍走全局提示**（行内表格没有位置，
且任务行已用按钮自状态表达受理结果）；`store.runSource`/`resumeSite` 自吞异常并统一弹提示，
其调用方**不再复读一遍**（原先两处双弹，现只一条）。

---

## 7. API 端点全集（前缀 `/api/v1/crawl`）

### 7.1 采集源 + 配置（`routes.py`，36 端点）

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | /config | viewer | 运行配置（TTL/SSRF/黑名单/闭环有效值） |
| PUT | /config/extraction_link | super_admin | 切闭环联动（持久化） |
| GET | /quota · /usage · /templates · /templates/{id} · /cron/describe | viewer | 配额 / 大盘 / 模板（内置+用户合并目录，带 builtin 标志）/ cron 可视化 |
| POST | /templates | admin | **新建用户模板**（v0.35；source 安全归一化，禁种子/域名/凭据） |
| PUT / DELETE | /templates/{id} | admin | **改**（顶层白名单 + source 全量归一化）/ **删**（孤儿守卫 409；内置模板 400 只读） |
| POST | /templates/{id}/duplicate | admin | **复制派生**（内置/用户皆可，name 加「（副本）」） |
| GET | /sources · /sources/{id} | viewer | 源列表（附 run_state）/ 详情（list_page/sitemap 增量源附 `seen_count`；v0.55 附 `runtime_parse` = 运行时实际生效的解析 + 逐键出处，**只挂详情不挂列表**——每源都要读一次台账，列表路径会退化成 O(N²)） |
| GET | /sources/pending | super_admin | 审批队列 |
| POST | /sources | editor | 新建草稿 |
| PUT | /sources/{id} | editor/super | 更新（approved 需超管；toggle-only 跳校验） |
| POST | /sources/{id}/run · /submit · /approve · /reject · /resume | editor/super | 立即抓取 / 提交审核 / 批准 / 拒绝 / 恢复暂停 |
| POST | /preview | editor | 试抓预览（小样本，不落库不写原始 HTML）；**P3 护栏**（9c5e36f）：每用户限流（静态 10/min·渲染 3/min→429+Retry-After，内存窗口）→ Redis 5min 快照缓存（key=租户+用户+URL+规则+渲染，命中带 cached:true）→ 10s 硬超时 → 0 命中 diagnosis 归因（blocked/no_content/render_degraded/other）；**v0.53 响应新增 `parse_used[]`**（仅 preview 记）= 服务端**真实生效**的解析 + 出处（`site:<域名>` / `source`；v0.54 归属源另带 `ledger` 逐键痕迹）+ `overridden` 被盖键，供面板与草稿并排对照；细节见 crawl-preview-debug-panel-plan §4 |
| DELETE | /sources/{id} | editor/super | 删除（approved 需超管；**连带清该源 crawl_seen 基线**） |
| DELETE | /sources/{id}/seen | editor | 重置增量基线（返回 {status:reset, deleted:n}；源不存在 404） |
| GET | /versions · /versions/{id} | viewer | 版本列表 / 详情 |
| POST | /versions/{id}/restore | super_admin | 恢复快照落库表 |
| DELETE | /versions/{id} | super_admin | 删版本 |
| GET | /tasks · /tasks/{id} | viewer | 任务列表（分页+过滤）/ 详情 |
| GET | /tasks/{run_id}/export?format=csv\|xlsx | viewer | 导出——落库 run 走落库表、未落库留存 run 走留存快照；**有单元格超 32767 字则返回 zip**（表 + content/*.txt）；无留存 400 |
| GET | /tasks/{run_id}/delivery | viewer | 投放信息（landed / retained{id,row_count,snapshot_at} / mode / default_format / artifact） |
| POST | /tasks/{run_id}/deliver/db | editor | 推送落库（读留存快照 → 写表+闭环接线+记具体表快照+回填 run 行） |
| POST | /tasks/{id}/stop | editor | 终止任务（→ `cancelled`）；无进程内信号时 409 |
| POST | /tasks/{id}/pause | editor | 任务暂停（→ `paused`）；**持续任务 409**、跨实例/未运行 409、跨租户 404。返回 `{"status":"pausing"}`（已受理、引擎在页边界收手，与 stop 的 `"stopping"` 同款语义） |

### 7.2 站点台账（`data_source_routes.py`，11 端点）

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | /data-sources · /data-sources/{id} | viewer | 台账列表 / 详情 |
| POST | /data-sources · /data-sources/batch-import | admin | 新建 / 批量导入 |
| PUT / DELETE | /data-sources/{id} | admin | 更新（改域名有源拒）/ 删除（有源拒） |
| GET | /data-sources/{id}/urls · /{id}/sources | viewer | 入口链接列表 / 关联采集源 |
| POST | /data-sources/{id}/urls · /urls/batch | admin | 添加链接 / 批量导入（行可带 `template_id`+`remark`，无效模板 400） |
| PUT / DELETE | /data-sources/{id}/urls/{url_id} | admin | 改（改 `template_id` 空=清血缘，改 `remark` 截断 200；改 URL → 级联改写引用源种子，越域/撞车 400）/ 删链接（级联摘除引用源种子，会摘空源 400）——两者响应均带 `cascaded_sources` |

---

## 8. 集成接线要点

| 接线 | 现状 |
|---|---|
| 抽取引擎 | crawl = 第 5 种数据源类型（鸭子类型，无硬编码枚举）。`engine_sources._read_crawl`：单源 `crawl_source_id` / 多源 `crawl_source_ids`（走 orchestrator）。配额门槛 + 反爬兜底已接。抽取任务「公网爬取」前端枚举存在（`frontend-extraction` TasksView） |
| NL2SQL 可查性 | `_ensure_crawl_landing_queryable`（engine_persist.py:229-269）：目标库不存在回退默认库 WARN → 默认库未注册自动注册 → `ensure_schema_indexed`。schema 索引缓存为进程内 dict（无 TTL/分布式一致性，见弊病 D25） |
| as-of | pipeline Step 7b 局部 `exec_sql` 改写指影子表；`gen_result.sql`/缓存/历史不动；执行后清影子表 |
| 调度/租户生命周期 | `tenant.ensure_active` 并列启动 extraction + crawl 两套调度器；`shutdown` 逆序停止 + `drain_inflight_runs` |
| 告警命名空间 | drift 用 `rule_id="drift"`，其余 crawl 用 `crawl_*` 前缀（⚠️ 但列宽 12 装不下，见弊病 A2） |
| 观测 | crawl 指标前缀隔离进共享 Prometheus 注册表；`/metrics` 走 JWT |
| 前端壳 | `/crawl-dist` 静态挂载 + `/crawl` 显式页面注册（`_PAGES`）；主前端零代码改动，唯一耦合是 `nl2sql_*` localStorage 键约定 |

---

## 9. 配置项

**env（config.py，均有安全默认值）**：

| 环境变量 | 默认 | 用途 |
|---|---|---|
| CRAWL_ALLOW_INTERNAL_TARGETS | False | SSRF 防护开关 |
| CRAWL_SNAPSHOT_TTL_DAYS | 7 | 版本快照保留天数（统一管含不落库留存；0/负=永久） |
| CRAWL_EXPORT_TTL_DAYS | 7 | 导出文件产物保留天数（0/负=永久） |
| CRAWL_EXPORT_DIR | "" | 导出文件目录（空=`data/{tenant}/crawl_export`） |
| CRAWL_DOMAIN_BLACKLIST | "" | 全局域名黑名单（子域同判） |
| CRAWL_QUOTA_DAILY_PAGES | 0 | 租户每日配额（0=不限） |
| CRAWL_EXTRACTION_LINK | False | 闭环联动 env 默认（meta 库覆盖 > env） |
| CRAWL_ANTICRAWL_BACKOFF_SECONDS / PAUSE_THRESHOLD | 30 / 4 | 反爬退避与暂停阈值 |
| CRAWL_AUTO_CHECK_TIMEOUT_SECONDS | 60 | 自动检查整体超时 |
| CRAWL_QUALITY_* | 见 config | 质量护栏阈值（⚠️ 3 键零读取，见弊病 B5） |
| CRAWL_RETRY_BASE_SECONDS/CAP/MAX_ATTEMPTS | 120/1800/3 | 失败重试退避 |
| CRAWL_QUOTA_WARN_PCT / CRAWL_DISK_WARN_PCT | 85 | 配额/磁盘预警线 |
| CRAWL_PATROL_CHANNELS | "" | 巡检告警渠道（空=不告警） |
| CRAWL_METRICS_ENABLED | True | 指标开关（False 全 no-op） |
| CRAWL_WHOLE_SITE_MAX_DEPTH/PAGES/MIN_CONTENT_LEN | 8/2000/300 | 整站递归硬顶缺省 |
| BACKUP_ENABLED | False | 每日备份开关 |

**采集源级配置**存 `Tenant.config` JSON（fetch/parse/schedule/output/drift/crawl/alerts/incremental…），非 env。其中 `fetch.legacy_tls`（布尔，v0.57）= 兼容老式 TLS 服务端，**默认 false**（存量源缺键=行为零变化）；同键在站点档案 `access`（`sds_*`）也有，归属源以站点档为权威（详见 §5.2）。其中 `incremental`（布尔，v0.34）仅 list_page/sitemap 有义，**默认 false**（存量源缺键=全量重抓，行为零扰动）；true 时引擎跨轮只抓新 detail，已见 URL 存 meta 表 `crawl_seen`（见 §3.2）。**运行时平台开关**存 meta 库 `platform_settings`（闭环联动 + 巡检去重账本）。

---

## 10. 已知弊病清单（2026-08-31 代码核实）

> 分级：**A 安全/数据完整性（必修）** > B 功能正确性 > C 死配置/文档漂移 > D 结构/维护性 > E 体验/认知成本。
> 标注 ✅ = 已落地（附 commit）；◐ = 文档声称已修但实际只修了一半或口径不一致；❌ = 明确未修。

### A 安全 / 数据完整性

| # | 弊病 | 位置 | 后果 |
|---|---|---|---|
| A1 | ✅ 已落地（bfe0051）：采集源凭据脱敏 + 编辑留空不抹存量凭据（redact_source_for_api 白名单剥 fetch 凭据，引擎仍读完整值） | routes.py + crawl/redact.py | 已消除 |
| A2 | ✅ 已落地（17a6502）：rule_id 加宽 VARCHAR(64)（迁移 a7b8c9d0e1f2）+ 巡检发送异常不写去重键、下一轮重试 | models/alerts.py + background.py | 已消除 |
| A3 | ✅ 已落地（1282c42）：三 store 共享租户 RLock + SELECT FOR UPDATE + deepcopy 写回（TenantConfigStoreMixin） | source_store / data_source_store / datasource_store | 已消除 |

### B 功能正确性

| # | 弊病 | 位置 | 后果 |
|---|---|---|---|
| B1 | ✅ 已落地（3134a90）：落库数据库下拉端点断链修复（SourceFormModal 改 `/api/v1/admin/datasources`） | SourceFormModal.vue | 已消除 |
| B2 | ✅ 已落地（5dc9bec）：质量护栏全信号——low_text/dedup_ratio 接入闩锁与告警，三死配置键启用 | quality.py + config.py | 已消除 |
| B3 | ✅ 已落地（07c36d5）：robots 网络错误保守拒绝，docstring 与代码口径统一 | robots.py | 已消除 |
| B4 | ✅ 已落地（07c36d5）：host 匹配口径归一（security.py `_host_key` 统一全链路） | security.py / engine.py / compliance.py | 已消除 |
| B5 | ✅ 已落地（07c36d5）：XPath 源合规复用 parser._select，审批放行 | compliance.py | 已消除 |
| B6 | ✅ 已落地（a6a38e0）：列表/sitemap/整站单页连接错误不再中断整轮 | engine.py | 已消除 |
| B7 | ✅ 已落地（7b02635）：配额启动预留原子占坑，check-then-act 并发双花消除 | runner.py + engine.py | 已消除 |
| B8 | ✅ 已落地（6cc9e33）：update 子键同源钳制（fetch/parse/schedule 复用 create 钳制，凭据空值保留） | source_store.py | 已消除 |
| B9 | ✅ 已落地（2730115）：抽取/直落两路径统一走 effective_extraction_link | engine_persist.py / persist.py | 已消除 |
| B10 | ✅ 已落地（d7f4365）：黑名单重定向改 event_hook 事前拦（httpx response hook），不再「抓后拦」 | fetcher.py | 已消除 |
| B11 | ✅ 已落地（4d9b0ad）：调度重试配额耗尽退避到配额重置点，不再死循环挂起 | scheduler.py | 已消除 |

### C 死配置 / 文档漂移

| # | 弊病 | 位置 |
|---|---|---|
| C1 | ✅ 已落地（20eaad8）：`to_rag` 死配置键全链路移除（source_store 编辑白名单/默认值 + versioning _CONFIG_KEYS + 6 模板 + 前端表单/render 重建 dist） | 20eaad8 |
| C2 | ✅ 已落地（1452147）：6 类模板 fetch 删 `login_url`/`login_form` 死键（引擎只读 `fetch.login` dict） | 1452147 |
| C3 | ✅ 已落地（5dc9bec）：三死键随 B2 全信号启用——low_text/dedup_high/ratio_low 接入闩锁与告警 | 5dc9bec |
| C4 | ✅ 已落地（17d8430）：_CONFIG_KEYS 补 `crawl`/`alerts`，快照可还原 whole_site 行为与告警配置 | 17d8430 |
| C5 | ✅ 已落地（c26a825）：前端镜像消费后端 `allow_internal_targets`（新建全量校验、编辑仅校验改动字段；开关未加载时按默认 False 拦，口径与后端一致） | c26a825 |
| C6 | ✅ 已落地（本提交）：capability-report 规模/视图/驾驶舱/端点/迁移/测试基线刷新；code-map 补端点与 6 个缺失文件；design D4 改「独立 CrawlScheduler 镜像同构 + cron 收口共享」；C1/C3/D1 状态同步 | 各文档 |

### D 结构 / 维护性

| # | 弊病 | 位置 |
|---|---|---|
| D1 | ✅ 已落地（1282c42）：三 store 接 TenantConfigStoreMixin（共享租户 RLock + SELECT FOR UPDATE + deepcopy 写回） | 1282c42 |
| D2 | ✅ 已落地（5eac9b3）：采集源列表键名单点事实源（data_source_store 改读 source_store._CONFIG_KEY） | data_source_store.py |
| D3 | ✅ 已落地（820cf0b）：大盘按源分页 + 目录扫描 TTL 缓存 | usage.py |
| D4 | ✅ 已落地（9366080）：两套 get_tenant 收敛，routes_extraction_utils 薄委托 deps | api/deps.py + routes_extraction_utils.py |
| D5 | ✅ 已落地（12684b6）：三份 DB URL 解析/拼接收敛 utils/db_url.py 单点事实源 | engine_persist.py + admin.routes |
| D6 | ✅ 已落地（c2a5679）：schema 索引缓存加 TTL/上限/并发锁，稳态省 Chroma 往返 | api/deps.py |
| D7 | ✅ 已落地（37b75f9）：GET_LOCK 失败改 fail-closed（锁服务异常不放行）+ 超长锁名折叠越界修复 | locks.py |
| D8 | ✅ 已落地（3ae520c）：落库补列与版本恢复补列共用 add_missing_columns | persist.py / versioning.py |
| D9 | ✅ 已落地（2e66ebc）：runner 反爬暂停/任务失败告警共用 _send_crawl_alert | runner.py |
| D10 | ✅ 已落地（3aaa8ce）：巡检去重账本独立 API，与配置覆盖语义分离 + 强制 key 前缀 | settings_store.py / background.py |

### E 体验 / 认知成本

| # | 弊病 | 位置 |
|---|---|---|
| E1 | ✅ 已落地（86380ee）：「数据源」术语收敛——台账改称「站点档案」（侧边栏/标题/表单），消灭最大歧义源 | App.vue + DataSourcesView + SourceFormModal |
| E2 | ✅ 已落地（00b7e9d + 384fe06）：单行状态不再重复渲染（名称旁 pill 移除）；非超管折叠为「运行中/已停止/异常」折叠态（审批/启用细节灰色小字后缀），启用开关列仅超管显示 | SourcesView.vue |
| E3 | ✅ 已落地（1d4da14）：两级界面 + 模板优先（gaps doc A+B）——新建默认「简单模式」粘 URL → 自动识别（POST /crawl/detect + crawl/detect.py）→ 保存，XPath/cron/黑名单/配额收进「高级模式」；顶栏新建默认弹模板市场（含「直接新建」跳简单模式），空态引导卡补手动新建 + 模板入口；识别推荐模板可一键应用回填 | SourceFormModal + crawl/detect.py + TemplateMarketModal |
| E4 | ✅ 已落地（1cb8382）：新增 `crawl_auto_approve` 开关（超管可关审批流，合规检查通过即自动批准启用；复用 platform_settings，PUT /crawl/config/auto_approve） | ApprovalView + source_store 状态机 |
| E5 | ✅ 已落地（53789e0）：配额加载态（quotaLoaded 就绪前不显「未启用」）、列表骨架屏（skel-row shimmer）、详情深链竞态（loading 骨架先于 not-found）、TasksView 刷新 busy 绑定 | 各视图 |
| E6 | ✅ 已落地（6854d40）：8 弹窗（含嵌套 dialog）补 role/aria-modal/aria-label；图标按钮 title 补 aria-label | components/ |
| E7 | ✅ 已落地（07592f0）：.anti-pause/.ts-quality/.quality-hint/.bar-warn 换 warning token；死 CSS .view-all-bar/.notice/.tag-row/.tag-clickable/.pct-warn/.note-warn 删除 | crawl.css |

---

## 11. 历史优化方向 —— 已全部落地

> 第 10 节弊病清单曾列出的 P0/P1/P2/体验四层优化方向**已逐项落地**（commit 见第 10 节各表）：A1-A3、B1-B11、C1-C6、D1-D10、E1-E7 全部 ✅；gaps doc 六方向 A-F 也全部 ✅。本节保留原方向清单作回溯对照。

### P0 — 安全 / 数据完整性

- ✅ A1 采集源明文密钥脱敏（bfe0051）——`crawl/redact.py` 白名单剥凭据，编辑留空不抹存量。
- ✅ A2 rule_id 列宽加宽 VARCHAR(64) + 巡检异常不写去重键（17a6502）。
- ✅ A3 Tenant.config 跨 store 写串行化（1282c42，TenantConfigStoreMixin）。

### P1 — 功能正确性

- ✅ B1 落库数据库下拉断链修复（3134a90）。
- ✅ B2 质量护栏全信号（5dc9bec）。
- ✅ B3+B4+B5 robots 保守拒绝 / host 口径归一 / XPath 审批放行（07c36d5）。
- ✅ B6 列表/sitemap/整站单页容错（a6a38e0）。
- ✅ B7 配额原子预留（7b02635）。
- ✅ B9 两路径联动开关统一（2730115）。

### P2 — 结构 / 死配置

- ✅ C1-C6 死键清理 + 文档漂移修正；✅ D1-D10 结构债全清（commit 见表）。

### 体验（gaps doc A-F）

- ✅ A 简单模式 + B 模板优先（1d4da14）；✅ C 术语收敛（86380ee）；✅ D/E 状态折叠 + 空态引导（384fe06）；✅ F 审批流可关（1cb8382）。

> 超出弊病清单的后续方向（非缺陷）：深度 DNS 反解 SSRF 校验（security.py V2，域名解析后才指向内网者）、schema 索引缓存分布式一致性（当前 TTL 进程内）、多实例调度协调。

---

## 12. 测试与验证基线

- **后端专项**：**39 个 `tests/test_crawl_*.py`，1053 用例**（状态机/合规/引擎/反爬/落库+投放可选化/调度/并发/快照/as-of/指标/漂移/安全/配额/模板/大盘/台账/黑名单/重试/**任务终局状态 test_crawl_status.py**（`_resolve_status` 矩阵 / 收手 run 落 quality 且不告警 / 成功路径三态）+ **持续增量 test_crawl_seen.py 17 用例** + **v0.35 用户模板 test_crawl_templates.py +20 用例**（store 归一化/租户隔离/孤儿守卫/RBAC/url 两键）+ **v0.36 站点访问风控 test_crawl_access.py +42 用例**（effective_source 合并/悬链放行/暂停翻译/取档规则/RBAC/脱敏）与 scheduler +6（站点暂停/清扫接线）+ **试抓预览 P3 护栏 test_crawl_preview_guards.py +26 用例**（限流纯函数/429 集成/超时/缓存命中短路与 key 稳定性/诊断归因各 kind/渲染并发≤5/degrade 回退）+ **v0.37 渲染取帧稳定化 test_crawl_render_wait.py +16 用例**（engine 兜底=settings 默认/显式优先/显式 0 关闭/垃圾回退/钳 30s + fetcher 转发（显式 0 原样）+ renderer 有界等待时序/超时不挂死/0·负跳过 + source_store normalize + 缓存 key 按 render_wait 区分））。
- **前端**：vitest 10 个测试文件（confirm/parseMetrics/tasksPaging/actionError/download/main-ui-smoke——最后者耦合主前端静态产物与已提交 dist，dist 一旧即失真）+ ESLint9 零告警 + CI 前端闸（`git diff --exit-code -- crawl-dist/` 硬闸）。
- **手工冒烟**：`/tmp/ws_site/smoke_p0.py`（39 项）、`smoke_ds.py`（台账 + 前端回归）、`smoke_dash.py`、`smoke_incremental.py`（v0.34 增量两轮 live 21 项）、`/tmp/smoke_tpl_v035.py`（v0.35 模板实体化 live MySQL **22 PASS**：复制派生/合并目录/RBAC/url 血缘往返/孤儿守卫 409→解绑 200）。
- **已知测试盲区**：数据源台账（sds_*）模块零 pytest（`test_crawl_data_source.py` 为补上后新增，覆盖 store 全方法 + 路由层）；前端无组件级单测（store 纯函数有）。

---

## 13. 后续待办（A 轮已落地 v0.35.0；B 轮已落地 v0.36.0，2026-09-03）

> 三层实体职责契约定稿后，A 轮「模板实体化 + 入口链接增强」两个决策点于 **v0.35.0** 落地（feat `cc257c2`，版本记录 `docs/versions/10-爬虫解析模板实体化-v0.35.0.md`）；B 轮「访问风控上收站点」于 **v0.36.0** 落地（feat `0938ee4`，版本记录 `docs/versions/11-爬虫访问风控上收站点-v0.36.0.md`）。此处保留契约基线 + 决策记录 + 各轮落地后的剩余增强。

### 三层实体职责契约（核心）

| 实体 | 职责 |
|---|---|
| **站点档案 Site**（sds_*） | 唯一绑定域名；**已归属采集源的全站访问风控唯一权威**（`access` 块 = rate/timeout/retry/proxy/proxies/render + UA + 站点级反爬暂停 health，B 轮 v0.36 上收落地；**真·跨 run 共享令牌桶的契约字面义未做**，见 B 轮剩余增强），同域名全部已归属源强制共用、不可被源单独覆盖；可选维护**静态快捷预设配方**（seed_url + template_id + remark，仅作新建填充快照，无运行/调度/生命周期）——A 轮已落地入口链接 `template_id`+`remark` 两键（血缘与备注）；**改删同步存量采集源的种子**（2026-09-11 口径翻转：改 URL 级联改写、删链接级联摘除引用源的 seeds，站点侧不触发重审批） |
| **解析模板 ParserTemplate** | 独立维护、跨站点复用、支持复制派生；站点预设与采集源最终都只绑**模板 ID 引用**。A 轮落地范围：**租户级**（`Tenant.config["crawl_templates"]` + 内置 6 preset 读代码合并目录，admin 维护，删除守卫只扫本租户）；**MVP 裁剪**（不做完整结构表单编辑器，三来源取餐=内置基座/从源导入/复制模板 + 精简字段）。**平台级全局共享 / 跨租户扫引用** —— ⚠️ **2026-09-24 订正：这两半已落地**（内置 preset 平台级覆盖存 `platform_settings['crawl_templates_global']`，`template_store.py:64`；跨租户扫引用守卫 `template_store.py:439`「扫描**全部租户** cfg……跨租户前缀标注」）。**仍未做的是「用户自建模板的跨租户共享」**，不是契约字面义（见决策点 1） |
| **采集源 CrawlSource**（cs_*） | **唯一可调度执行单元**：独立种子/模板绑定/启停/定时/日志/告警；创建来源=①站点预设配方自动回填后成独立实例（此后与预设彻底解耦）或②完全自定义；一旦创建，与站点预设互不影响。A 轮已落地 `cs_*.template_id` 纯血缘引用（改它不改运行时、不重审批） |

### A 轮：模板实体化 + 入口链接增强 —— ✅ 已落地 v0.35.0（cc257c2）

- **① 解析模板实体化**：新 `CrawlTemplateStore`（`template_store.py`，租户级 config 键 `crawl_templates`）；`GET /templates`（内置+用户合并目录，带 `builtin` 标志）/ `POST` / `PUT /templates/{id}` / `DELETE`（**孤儿守卫 409**：被站点 url 或采集源 `template_id` 引用则拒，detail 列引用方）/ `POST /templates/{id}/duplicate`（复制派生，内置可复制）；`cs_*.template_id`（可空，纯血缘）+ versioning `_CONFIG_KEYS` 补成 15 键；用户模板归一化**硬剥种子/域名/凭据**、output 剥 mode/file_format（安全 + 落库默认不漂移）。前端 TemplateMarketModal 管理视图 + 新 TemplateEditModal（三来源取餐 MVP）；采集源表单/quick pickUrl 血缘下落。
- **② 入口链接加 template_id/remark（选项 2）**：`_URL_EDITABLE_KEYS` + `add_url/add_url_batch/update_url` 加两键（`template_id` ≤64 可空、`remark` ≤200），存量零迁移（缺键与 `""` 等值）；路由层校验模板存在（400）；前端站点详情抽屉 URL 弹窗模板下拉 + 备注、行徽标/备注展示、preset-row 只读徽标、`syncUrls` 双键保真防抹除。

### B 轮：访问风控上收站点 —— ✅ 已落地 v0.36.0（0938ee4，2026-09-03）

- **已拍板口径**（2026-09-02，评审 `docs/archive/crawl-b-access-consolidation-review.md`，A/A/a 落地）：① 无归属源=**A 部分上收**——`cs.fetch` 非全废弃，无归属是契约「完全自定义」建源的合法例外（存量零迁移）；② 上收范围=**A 传输风控**（rate_per_min/timeout/retry/proxy/proxies/render + UA），会话凭据 cookies/login/headers **留源级**（同站多源可不同账号、敏感面不扩大）；③ 限速语义=**a 每 run 站点档**（不做跨 run 共享桶）；④ 一次性回填取档规则；⑤ 无归属源前端只读引导提示。
- **落地形态**：`sds_*` 新增 `access` 块（`default_access()` 全量模板含 `health` 子块，纯 JSON 零迁移）；纯核心 `crawl/access.py` `effective_source(source, tenant_id)` = **唯一 merge 点**（幂等：已归属→站点传输键覆盖进运行源 fetch + UA 随站 + `health.paused` 翻译成运行源 anti_crawl；无归属/悬链→原样）；引擎/合规探测/反爬闸对已归属源统一读运行源（runner/orchestrator/scheduler/engine_sources/routes.preview/合规探测全接线，探测通道与运行通道一致）；**反爬暂停上收站点级双轨**——已归属 403/429 连续超阈值写 `access.health`（整站冷却，`pause_site`），无归属维持源级 `cs.anti_crawl`；`PUT /data-sources/{ds_id}/access`（admin，改站点档**不触发源重审批**）+ `POST /data-sources/{ds_id}/resume`（super_admin，站点级恢复管理端入口补位）；一次性回填 `crawl.access.aggregate_access` + `scripts/consolidate_site_access.py`（整 cell 单次加锁、幂等、默认 dry-run）。
- **前端**：站点详情抽屉「访问风控」区（admin 编辑 + 反爬暂停横幅 + 超管恢复）；建源/编辑源已归属→传输字段只读继承（提示去站点档案改）+ 会话凭据仍可填，无归属→软提示；归属站点进敏感字段集合（改即重审批）。
- **存量盘点**（live MySQL，default 租户）：4 源 fetch 全同默认、0 站点内冲突、2 个 active 源全无归属、sds 全无 access → **存量聚合风险≈0、按拍板口径零迁移**（R1/R4/R5/R6 存量零变化，R2/R3 无实际变化面）。
- **剩余增强**（非排期承诺）：真·站点级全局令牌桶（跨 run 共享、按域键控——契约「限流令牌桶」合并流量治理字面义，需引擎加全局共享限速器 + 跨进程一致性）；平台级/跨租户模板共享（决策点 1）—— ⚠️ **2026-09-24 订正：内置 preset 的平台级覆盖与跨租户扫引用**都已落地**（`template_store.py:64` 的 `crawl_templates_global` / `:439` 扫全部租户的孤儿守卫）；**仍未做的是用户自建模板的跨租户共享**。⇒ **本条里唯一仍成立的是上面那条「真·站点级全局令牌桶」**（`src/octoever/crawl/` 内 `token_bucket` / `令牌桶` **零命中**，已复核）。
- **测试**：`tests/test_crawl_access.py` **+42 用例**（effective 合并/悬链/暂停翻译/取档规则/RBAC/脱敏）+ scheduler +6；module-description 同步见 §2.1/§3/§5 数据源 access 相关描述与本 §13。

### 决策点结果（2026-09-02 已拍板，A 轮按此落地）

1. **模板作用域 = 租户级**：`Tenant.config` 新键 `crawl_templates`（第三键共存），admin 维护，删除守卫只扫本租户（⚠️ **2026-09-24 订正：契约字面义的平台级 `platform_settings` + 跨租户扫引用**都已落地**（`template_store.py:64` / `:439`）；**仍未做的是用户自建模板的跨租户共享**——如后续需要再上收）。
2. **A 轮接受 MVP 裁剪**：模板编辑器不做完整结构表单，改「从现有采集源一键存为模板」+「复制内置再改」+精简字段表单（省 0.5~1 天，落地见 §5.6/§6 与 v0.35.0 版本记录）。

---

> 本文件为现状基线，任何优化改动落地后需同步刷新本文件 §10 的弊病清单状态。
