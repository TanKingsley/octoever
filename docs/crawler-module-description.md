# 爬虫采集模块完整描述文档（现状基线）

> 状态：**现状全景描述**（2026-08-31 全量代码核实），非设计稿。
> 用途：系统性优化的基线。所有板块/功能/弊病均以当前代码为准，文档声称为辅、核实为主。
> 关联：crawler-design.md（设计草案）、crawler-code-map.md（后端导航）、crawler-capability-report.md（能力报告）、crawler-optimization.md（双代理审计）、crawler-production-gaps.md（生产缺口评估）。

---

## 0. 一句话定位

爬虫采集模块是平台的**数据供给层**：把公网页面/API 变成「抽取引擎的输入 + 落库可查的表」，补上「公网数据从哪来」这一段。**强模块、弱接线**——功能完成度很高（后端 30 文件 6427 行，前端 30 文件，7 次数据迁移），但「谁写配置、谁读配置、谁触发可查性」的边界含糊，存在一批安全/正确性/维护性弊病（见 §10）。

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

### 2.1 后端（`src/octoever/crawl/`，30 文件 6427 行）

按职责分 6 组：

| 组 | 文件 | 一句话职责 |
|---|---|---|
| 执行链 | routes.py(695) / runner.py(348) / engine.py(563) / fetcher.py(174) / renderer.py(59) / parser.py(224) / orchestrator.py(96) | 对外端点 / 统一启动器 / 抓取引擎（核心） / 网络层 / JS 渲染 / 解析器 / 多源并发批量 |
| 合规·安全·反爬·质量 | compliance.py(201) / security.py(195) / robots.py(100) / anticrawl.py(123) / quality.py(137) / drift.py(117) / metrics.py(166) | 自动检查 / SSRF+黑名单+授权域 / robots 尊重 / 反爬自适应暂停 / 内容质量护栏 / 漂移告警 / Prometheus 指标 |
| 数据落库·版本 | persist.py(143) / versioning.py(363) / asof.py(190) / export.py(45) / runs_store.py(333) | 落库+闭环接线 / 快照版本+恢复+TTL / 时间回溯 / CSV 导出 / 任务表读写+重试+配额累计 |
| 调度·配置·运维 | scheduler.py(213) / cronviz.py(78) / settings.py(31) / quota.py(46) / usage.py(156) / templates.py(153) / locks.py(139) | 60s 定时 / cron 可视化 / 闭环开关有效值 / 每日配额 / 资源大盘 / 模板市场 / 分布式锁 |
| 站点台账 | data_source_store.py(531) / data_source_routes.py(309) | 站点资产台账（sds_*）CRUD + 入口链接 + 采集源归属联动 |
| 元 | `__init__.py` | 包说明 |

### 2.2 前端（`frontend-crawl/`，独立 Vite 工程）

- **7 视图**：驾驶舱 / 数据源管理 / 采集源管理 / 采集源详情 / 任务历史 / 资源大盘 / 审批管理
- **13 组件**：SourceFormModal(778 行 6 步向导) / TemplateMarketModal / CheckDetailModal / RejectModal / ConfirmModal / ApprovalQueue / SnapshotModal / DataSourceDetailDrawer / DataSourceFormModal / DataSourceImportModal / KpiRow / PipelineStrip / icons.js
- **5 stores**：sources / dataSources / confirm / ui / app
- **工程**：零依赖 hash 路由（自研，无 vue-router）、单 bundle（240KB 无 code-splitting）、ESLint9 flat + vitest 4 测试文件、产物 hash 提交 `static/crawl-dist/`（CI 硬闸保证与源码同步）。

---

## 3. 数据模型与存储

### 3.1 三种配置共写 `Tenant.config` JSON（零迁移）

| Store | 语义 | config key | id 前缀 | 谁写 |
|---|---|---|---|---|
| CrawlSourceStore（`crawl/source_store.py`） | 采集源 | `crawl_sources` | `cs_` | editor 创建、super 审批 |
| DataSourceStore（`crawl/data_source_store.py`） | **站点台账**（业务资产：名称/主域名/分类/标签/入口链接） | `data_sources` | `sds_` | admin |
| DatasourceStore（`utils/datasource_store.py`） | **NL2SQL 落库连接** | `datasources` | `ds_` | admin |

**关键区分**：一个采集源内部同时挂两种引用——顶层 `data_source_id`(sds_*，台账归属，联动强制授权域名) 与 `output.datasource_id`(ds_*，落库目标库)。两套数据源语义**永不合并**（`data_source_store.py:1-17` 模块头显式警告）。

### 3.2 meta 库表

| 表 | 用途 | 关键列 |
|---|---|---|
| `crawl_versions` | 每次落库记一条不可变快照 | id/tenant/source_id/source_name/target_table/datasource_id/task_id/snapshot_at/row_count/data(JSON)/config(脱敏源配置) |
| `crawl_runs` | 一次抓取 = 一条任务行 | status(running/success/error/cancelled)/trigger(manual/schedule)/fetched/produced/error/failed_urls(JSON)/retry_count/next_retry_at/quality_flags |
| `platform_settings` | 平台级键值：配置覆盖 + 巡检去重账本 | setting_key(PK)/value/updated_at |

### 3.3 迁移链（7 个 crawl 相关，线性无分支）

`e2f3a4b5c6d7`(crawl_versions) → `f1d2e3f4a5b6`(crawl_runs) → `a2b3c4d5e6f7`(failed_urls) → `a3b4c5d6e7f8`(versions.config) → `a4b5c6d7e8f9`(platform_settings) → `a5b6c7d8e9f0`(retry) → `b6c7d8e9f1a2`(quality_flags) → 后置迁移钉住。

### 3.4 其他存储

- **原始 HTML**：`data/{tenant}/crawl_raw/{source}/{日期}/{url_hash}.html`，单文件 ≤2MB，默认留 7 天自动清理。
- **落库表**：按 `output.target_table` 建表，`source_ref` 第一列（血缘一等公民，`ref = crawl:{url}` 稳定键）。

---

## 4. 权限模型（复用 JWT + RBAC，无新权限体系）

| 角色 | level | 爬虫侧能力 |
|---|---|---|
| viewer | 20 | 读：源列表/详情、任务历史、版本、模板、配额、大盘、cron 预览 |
| editor | 40 | 建/改/删采集源（草稿与未批准）、立即抓取、试抓预览、提交审核、终止任务 |
| admin | 100 | 站点台账（sds_*）读写 |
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
  → runner.launch_run()            # 分布式锁单飞 + 配额预检 + 反爬闸 + 写 crawl_runs 行
  → engine.run_crawl()             # 按 5 种类型抓取/解析/去重
      → fetcher()                  # httpx 异步 / 代理池轮换 / Cookie / 表单登录 / 自定义头 / 重定向链黑名单
      → renderer()                 # playwright 可选（未装自动降级）
      → parser()                   # CSS/XPath 自动识别 + 翻页 + 编码修复 + sitemap 生成器
      → 每 URL 判定                 # 授权域名 / 黑名单 / robots / 限速 / 配额预算 / 反爬退避
  → drift.record_run()             # 选择器命中率漂移评估
  → quality.record_quality()       # 内容质量护栏（空产出等）
  → persist.persist_crawl_results()# 建表/补列幂等 + 冲突策略 + 快照 + 闭环接线
  → runs_store.finish_run()        # 回写 status/fetched/produced + 失败重试布防
```

**5 种采集源类型**：`single_page` / `api` / `list_page`（分页模板 `{n}`）/ `sitemap`（生成器惰性）/ `whole_site`（BFS 站内递归，`crawl` 块 max_depth≤8/max_pages≤2000/min_content_len，薄页不产出但仍跟随）。URL + 内容双去重；`fetch_limit` 产出上限；单 URL 失败隔离 + `failed_urls` 样本收集（≤20）；手动终止（cancel_event → CrawlCancelled → 按 cancelled 回写）。

### 5.3 四层护栏

| 层 | 实现 | 要点 |
|---|---|---|
| 合规 | compliance.py | 提交自动检查 + 黑名单探测前拒绝；探测走与运行时同通道（代理/Cookie/请求头） |
| 安全 | security.py | SSRF（内网/环回/保留段/裸 IPv6/尾点域名，`CRAWL_ALLOW_INTERNAL_TARGETS` 开关）；全局黑名单（子域同判）；授权域名归一化（bare_domain/host_in_allowed） |
| 反爬 | anticrawl.py + fetcher | 403/429 固定退避 → 连续超阈值自动暂停源 + 冷却恢复 + 超管手动 resume；代理池/静态 Cookie/表单登录/JS 渲染全可配置默认关 |
| 质量 | quality.py + drift.py | 内容 hash 去重率 / 低文本 / 空产出标记；连续 N 次全空闩锁告警；选择器命中率漂移告警（连续低命中只告一次） |

### 5.4 落库 / 快照 / as-of / 导出

- **落库**（`persist.py`）：输出配置 `datasource_id`(ds_*，空=空间默认库) / `target_table`(默认=源 ID) / `conflict_strategy`(skip 幂等 / overwrite 覆盖 / append 追加)；建表/补列幂等（表名经 `safe_table_name` 白名单）；N 行 N+1 查询（无批量）。
- **闭环联动**：`effective_extraction_link()` 为真时 `_ensure_crawl_landing_queryable`（自动注册数据源 + schema 索引 → NL2SQL 立即可查）。**注意**：抽取路径对 crawl 源**无条件**接线，直落路径受开关门控（见 §10-B12）。
- **快照**（`versioning.py`）：每次落库 `record_snapshot` 一条不可变快照（含脱敏后源配置）；超管 `restore`（按 source_ref upsert 回落库表）；TTL 每日清理（`CRAWL_SNAPSHOT_TTL_DAYS=30`）。
- **as-of 时间回溯**（`asof.py` + pipeline Step 7b）：NL2SQL 问数带 `as_of`（版本 id 或 ISO 时间）→ `apply_asof` 把命中表的 FROM 改指影子表 `__asof_{ver}_{token}`（token 防并发碰撞）→ 执行后 `drop_shadow_tables` 零残留；`gen_result.sql`/缓存/历史一字不动。
- **导出**（`export.py`）：任务落库表 → CSV（UTF-8 BOM + Excel 公式注入防护 + max_rows）。守卫顺序 running→409 先于无表→400。

### 5.5 调度 / 配额 / 预警 / 运维

- **调度**（`scheduler.py`）：独立 60s tick（镜像 extraction 形态，但**是新建的** CrawlScheduler，非复用）；扫 approved+enabled 源，daily 整点 / cron（共享 `utils/cron.cron_match`）命中 → `launch_run(trigger="schedule")`；`_retry_due_runs` 原子捞起重试行（指数退避 120s→1800s，max 3 次，仅 schedule 触发重试）；每日快照 TTL + stale 清扫 + 反爬过期清除。分布式锁 `crawl:scheduler:{tenant}` 防多实例双 tick。
- **配额**（`quota.py`）：`CRAWL_QUOTA_DAILY_PAGES`(0=不限)，租户级本地自然日 `crawl_runs.fetched` 累计；启动前预算拒接 → 429；运行中 `fetch_budget` 循环顶优雅截断。
- **告警**（复用 alerts 链路）：任务终局失败（`crawl_failure`）/ 反爬暂停（`crawl_anticrawl_pause`）/ 漂移（`drift`）/ 配额越线 + 磁盘越线（`crawl_quota_warn` / `crawl_disk_warn`），渠道 = email/webhook/feishu/sms。
- **观测**（`metrics.py` + `utils/tracing.py`）：10 个 `crawl_*` Prometheus 指标（抓取/解析失败/去重/产出/新鲜度/运行时长/命中率/在跑源/队深），全带 tenant+source 标签；`trace_id` 贯穿 JSON 日志。
- **备份**（`scripts/backup.py`）：mysqldump/sqlite .backup + data/ 打包，原子落盘，每日定时（`BACKUP_ENABLED` 门控）。恢复流程见 docs/backup-recovery.md。
- **分布式锁**（`locks.py`）：MySQL GET_LOCK（独立 NullPool 引擎）+ SQLite 进程内锁回退。
- **优雅停机**：`drain_inflight_runs(30)` 排干在跑任务（CancelledError 按 cancelled 回写）；`/healthz` 存活探针（不查 DB）。

### 5.6 站点台账（数据源管理，sds_*）

- 站点资产台账 CRUD + 入口链接（嵌套 su_）+ 批量导入；名称/主域名/业务分类/标签/备注。
- **归属联动**（`_resolve_data_source_link`）：采集源归属台账 → 服务端强制 `allowed_domains=[台账主域名]` + 种子须在域内；改归属/敏感字段 → 重新审批停用。
- 守卫：域名去重；改主域名/删除有源则 400；入口链接被 seeds 精确引用禁止改名/删除；台账停用后新建归属拒绝。

---

## 6. 前端板块描述

| 视图 | 路由 | 能力 |
|---|---|---|
| 驾驶舱 | #/dashboard | KPI 六卡（总数/待审批/启用/累计产出/成功率/新鲜度）+ 配额用量进度条（三分支态）+ 闭环联动开关（超管）+ 管线四段带聚合统计 + 无源引导卡 |
| 数据源管理 | #/data-sources | 站点台账表格 + 搜索/分类/启用态筛选 + 客户端分页 + 批量启停/删除 + 详情抽屉（台账/入口链接/关联采集源 3 tab）+ 表单/批量导入弹窗 |
| 采集源管理 | #/sources | 表格 + 搜索/状态/类型筛选 + 客户端分页 + 多选批量启停/删除（approved 超管口径 + 跳过提示）+ 反爬暂停徽标 + 超管恢复 + 最近运行（live run_state 优先）+ 防双击 |
| 采集源详情 | #/sources/:id | 全配置 6 分区回显 + 立即抓取 + 反爬恢复 + 本源版本快照表 + 本源任务历史 + NL2SQL 深链 |
| 任务历史 | #/tasks | **服务端分页** + 源/状态/时间三筛选 + 详情抽屉（失败 URL 样本/重试次数/质量标记）+ 手动终止 + 重试（二次确认）+ 导出 CSV + 落库表深链 + 运行中 3s 轮询 |
| 资源大盘 | #/usage | KPI 五卡 + 配额/磁盘预警进度条（阈值变色）+ 近 14 天抓取/产出双柱图（手写 CSS 无图表库）+ 按源排行 |
| 审批管理 | #/approval | 超管队列（4 项合规明细 chip + 批准/拒绝）+ 「我的提交」按创建人过滤 |

**新建向导 = 6 步右侧抽屉**：①基础（名称/类型/归属数据源/种子 URL/授权域名/robots/UA）②抓取&反爬（限速/超时/重试/代理/代理池/JS 渲染/Cookies/请求头/登录）③解析（条目/内容/分页选择器，CSS+XPath）④调度&入库（daily/cron/manual + cron 实时预览 + 原文保留天数）⑤输出配置（目标表/冲突策略/落库数据库）⑥告警（漂移 + 任务失败两组渠道）。含模板回填横幅、敏感字段重审批横幅、SSRF/黑名单前端镜像、试抓预览弹窗。模板市场入口在顶栏「从模板创建」（空态引导卡无模板入口）。

**跨页联动**：驾驶舱「运行记录」/详情页「在任务历史查看全部」→ 任务页筛选 chip；落库表/快照 → NL2SQL 工作台深链（`nl2sql_preset_table` localStorage，只传**表名**不带 as-of）。

---

## 7. API 端点全集（前缀 `/api/v1/crawl`）

### 7.1 采集源 + 配置（`routes.py`，28 端点）

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | /config | viewer | 运行配置（TTL/SSRF/黑名单/闭环有效值） |
| PUT | /config/extraction_link | super_admin | 切闭环联动（持久化） |
| GET | /quota · /usage · /templates · /templates/{id} · /cron/describe | viewer | 配额 / 大盘 / 模板 / cron 可视化 |
| GET | /sources · /sources/{id} | viewer | 源列表（附 run_state）/ 详情 |
| GET | /sources/pending | super_admin | 审批队列 |
| POST | /sources | editor | 新建草稿 |
| PUT | /sources/{id} | editor/super | 更新（approved 需超管；toggle-only 跳校验） |
| POST | /sources/{id}/run · /submit · /approve · /reject · /resume | editor/super | 立即抓取 / 提交审核 / 批准 / 拒绝 / 恢复暂停 |
| POST | /preview | editor | 试抓预览（小样本，不落库不写原始 HTML） |
| DELETE | /sources/{id} | editor/super | 删除（approved 需超管） |
| GET | /versions · /versions/{id} | viewer | 版本列表 / 详情 |
| POST | /versions/{id}/restore | super_admin | 恢复快照落库表 |
| DELETE | /versions/{id} | super_admin | 删版本 |
| GET | /tasks · /tasks/{id} · /tasks/{id}/export | viewer | 任务列表（分页+过滤）/ 详情 / 导出 CSV |
| POST | /tasks/{id}/stop | editor | 终止任务 |

### 7.2 站点台账（`data_source_routes.py`，11 端点）

| 方法 | 路径 | 权限 | 作用 |
|---|---|---|---|
| GET | /data-sources · /data-sources/{id} | viewer | 台账列表 / 详情 |
| POST | /data-sources · /data-sources/batch-import | admin | 新建 / 批量导入 |
| PUT / DELETE | /data-sources/{id} | admin | 更新（改域名有源拒）/ 删除（有源拒） |
| GET | /data-sources/{id}/urls · /{id}/sources | viewer | 入口链接列表 / 关联采集源 |
| POST | /data-sources/{id}/urls · /urls/batch | admin | 添加链接 / 批量导入 |
| PUT / DELETE | /data-sources/{id}/urls/{url_id} | admin | 改 / 删链接 |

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
| CRAWL_SNAPSHOT_TTL_DAYS | 30 | 快照保留天数（0/负=永久） |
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

**采集源级配置**存 `Tenant.config` JSON（fetch/parse/schedule/output/drift/crawl/alerts…），非 env。**运行时平台开关**存 meta 库 `platform_settings`（闭环联动 + 巡检去重账本）。

---

## 10. 已知弊病清单（2026-08-31 代码核实）

> 分级：**A 安全/数据完整性（必修）** > B 功能正确性 > C 死配置/文档漂移 > D 结构/维护性 > E 体验/认知成本。
> 标注 ✅ = 已落地（附 commit）；◐ = 文档声称已修但实际只修了一半或口径不一致；❌ = 明确未修。

### A 安全 / 数据完整性

| # | 弊病 | 位置 | 后果 |
|---|---|---|---|
| A1 | **viewer 可读采集源明文密钥**：GET /sources 与 GET /sources/{id} 原样返回 `fetch.proxy`（内嵌 `user:pass@`）/ `fetch.cookies` / `fetch.login`（账号密码）/ `fetch.headers`（Authorization 等）。production-gaps D4「API 返回已脱敏」**失实**（只有快照 versioning._sanitize_config 脱敏了） | routes.py:283-314 | 任何 viewer 都能拿到全部采集源的登录凭据/代理口令 → 横向越权 |
| A2 | **告警 rule_id 列宽截断**：AlertHistory.rule_id 是 VARCHAR(12)，crawl 写入 `crawl_failure`(13)/`crawl_anticrawl_pause`(22)/`crawl_quota_warn`(16)/`crawl_disk_warn`(15) 全超长（仅 `drift` 安全）。MySQL 严格模式 DataError 被调用方吞掉 → **渠道已发但历史不落**；background.py:526 把异常当「已尝试」返回 True → 当天去重键照写、**后续巡检被静默抑制**。SQLite 因 VARCHAR 不强制长度而掩盖 | models/alerts.py:58 + 迁移 29c7527092c6:42 | 告警台账静默丢数据 + 配额/磁盘预警在线上静默停摆 |
| A3 | **Tenant.config 跨 store 并发写丢 key**：datasource_store / data_source_store / source_store 三 store 对同一行 Tenant.config 各自「深拷贝读→改→整包写回」，锁仅各自实例内 threading 锁，**无跨 store/跨进程锁**（无 SELECT FOR UPDATE）。并发写不同 key 互相覆盖；data_source_store 的 `_save_config` 用 `row.config=dict(cfg)` 未深拷贝（datasource_store 修过「内容相等视为无变化」坑、台账未同步） | source_store.py:196 / data_source_store.py:82 / datasource_store.py:54 | 并发建台账 + 建落库连接时丢 key；多实例部署完全无防护 |

### B 功能正确性

| # | 弊病 | 位置 | 后果 |
|---|---|---|---|
| B1 | **前端「落库数据库」下拉断链**：SourceFormModal 调 `/api/v1/datasources`（404），实际端点是 `/api/v1/admin/datasources` → 下拉恒 404、永远回退手填 ds_id 文本输入。能力报告「输出配置数据源下拉」承诺是坏的 | SourceFormModal.vue:472 | 用户必须手填库 id，极易配错目标库 |
| B2 | **质量护栏名不副实**：quality.py 只有 `empty` 驱动告警闩锁；`low_text`/`dedup_ratio` 只进 quality_flags 展示、从不触发；`crawl_quality_max_dedup_ratio`/`ratio_enabled`/`min_ratio` 三个配置键**全库零读取**（死键）。文档声称「空产出/全重复/低文本」三信号实际是 1 信号 + 2 展示字段 | quality.py:39-111 + config.py:156-158 | 重复页泛滥/低质量页不告警，与文档承诺不符 |
| B3 | **robots 网络错误 = 放行（文档与代码自相矛盾）**：robots.py:60 docstring 说「网络失败保守拒绝」，但 `_load` 失败存 `{}`、`allow()` 对空规则直接 `return True`；且失败时把 origin 缓存成 `{}` 污染本次运行后续判定。compliance 侧（compliance.py:88-89）反而是保守拒绝——**同一模块两套口径** | robots.py:60,78-98 | 目标站 robots.txt 服务抖动时，违反 robots 协议抓取 |
| B4 | **host 归一化三口径分裂**（optimization P1#6 未修）：`extract_host`（去端口，security.py:30）/ `domain_of`（留端口，robots.py:53）/ `bare_domain`（留端口，security.py:161）并存；routes.py:116 传 extract_host 进 host_in_allowed（其注释要求留端口），engine 运行时 `_allowed` 用 domain_of、黑名单用 extract_host——同一 URL 三处三种 host | security.py / robots.py / engine.py:293,299 / routes.py:116 / compliance.py:70 | 同源 create 放行 / compliance 拒绝 / 运行时拦截，端口源行为不可预测 |
| B5 | **XPath 源被自动合规检查误拒**（P1#8 未修）：parser._select 已支持 XPath，compliance._selector_check 仍用 `doc.cssselect()` → XPath 选择器源引擎能跑、提交审批永远被拒 | compliance.py:140 | XPath 源无法通过审批（自相矛盾） |
| B6 | **列表/sitemap/整站单页错误无容错**（P1#10 未修）：list_page/sitemap/whole_site 三处 `await _get` 裸调无 try/except，单页连接错误整轮 error；与「单 URL 失败不中断」声明（code-map 2.2）矛盾。仅详情循环有容错 | engine.py:369,402,454 | 目标站一个超时 URL 即丢整批数据 |
| B7 | **配额 check-then-act 并发双花**（P1#5 未修）：launch_run 先查余额、实际落账在 finish_run；两个不同源并发启动可同时过检 → 超配额。且 budget 预扣 vs fetched 后记口径错位：失败请求扣预算却不计 fetched | runner.py:83 + engine.py:250-267 | 配额制形同虚设（跨源并发场景）；配额被失败请求提前耗尽 |
| B8 | **update 子键无钳制**（P1#11 未修）：source_store.update 对 fetch/parse/schedule 裸合并、顶层键直赋，无 create 同源钳制；PUT 可把 rate_per_min 写成垃圾、schedule.hour 越界 | source_store.py:300-324 | 坏值打爆运行与调度；create/update 校验不同源 |
| B9 | **抽取/直落两条落库路径联动开关不对称**：抽取路径 engine_persist.py:154-155 对 crawl 源**无条件**做可查性接线；直落路径 persist.py:134 受 effective_extraction_link 门控（默认关）。同一份 crawl 数据走两条路径，schema 索引行为不同——开关只对一半生效 | engine_persist.py:154 / persist.py:134 | 「闭环联动」开关语义按路径漂移，用户难以预期 |
| B10 | **黑名单重定向是「抓后拦」**：follow_redirects=True 已把请求发到黑名单域才查 resp.history → 对黑名单域请求已实际发生，仅放弃结果（V2 应 event_hook 事前拦） | fetcher.py:99-103 | 合规面：黑名单域被访问了才拦截 |
| B11 | **调度重试死循环**：`_retry_due_runs` 配额耗尽时 `reschedule_retry(+5min)`，配额长期不恢复则该行**每 5 分钟永久重排期**，不报错不终局 | scheduler.py:136-138 | 脏任务行无限挂起 |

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
| D2 | data_source_store 硬编码键名 `"crawl_sources"`（与 source_store._CONFIG_KEY 重复字面量，不同步即漂移） | data_source_store.py:128 |
| D3 | usage `by_source[:50]` 截断无分页；`_raw_bytes` rglob 全盘扫描慢（大盘每次请求全扫） | usage.py:28-59,154 |
| D4 | 两套 `get_tenant` 实现重复（行为一致但易漂移） | api/deps.py:46 vs routes_extraction_utils.py:35 |
| D5 | `_ensure_crawl_landing_queryable` 反向依赖 `admin.routes._parse_db_url`（抽取引擎耦合 admin 域） | engine_persist.py:249 |
| D6 | schema 索引缓存 `_SCHEMA_INDEXED` 进程内 dict：无 TTL/上限/分布式一致性；每次落库仍触发全量内省 + Chroma 集合比对，并发首查可能双重建 | api/deps.py:331,391 |
| D7 | GET_LOCK 失败降级「无锁放行」（locks.py:107-116）→ 锁服务异常时单飞静默失效；SQLite 回退仅进程内 | locks.py |
| D8 | persist 与 versioning 两处重复 `ALTER TABLE ... ADD COLUMN` f-string 进 sa.text（表名已白名单、列名固定集合，不可注入但重复） | persist.py:93 / versioning.py:305 |
| D9 | 告警发送两段几乎逐字重复（runner._send_failure_alert / _send_pause_alert） | runner.py:289-348 |
| D10 | platform_settings 语义混用（配置覆盖 + 巡检去重账本），无 key 前缀治理 | settings_store.py / background.py |

### E 体验 / 认知成本

| # | 弊病 | 位置 |
|---|---|---|
| E1 | **「数据源」术语三撞车**：侧边栏「数据源管理」= 台账 sds_*，采集源表单「落库数据库（NL2SQL）」= ds_*，任务抽屉「数据源」= ds_*；gaps doc C 方向「台账→站点档案」改名**未实施** | App.vue:157-173 + SourceFormModal:256 |
| E2 | ✅ 已落地（384fe06）：非超管状态折叠为「运行中/已停止/异常」折叠态（审批/启用细节灰色小字后缀），启用开关列仅超管显示；采集源名下方重复 pill 已移除 | SourcesView.vue |
| E3 | **6 步向导全程高级参数**：运维词汇表（类型/种子/授权域名/robots/限速/并发/XPath/cron/黑名单/配额/原始 HTML 保留…）；模板非默认路径（空态引导卡无模板入口）；gaps doc A/B 方向（简单模式/模板优先）**未实施** | SourceFormModal.vue |
| E4 | ✅ 已落地（1cb8382）：新增 `crawl_auto_approve` 开关（超管可关审批流，合规检查通过即自动批准启用；复用 platform_settings，PUT /crawl/config/auto_approve） | ApprovalView + source_store 状态机 |
| E5 | ✅ 已落地（53789e0）：配额加载态（quotaLoaded 就绪前不显「未启用」）、列表骨架屏（skel-row shimmer）、详情深链竞态（loading 骨架先于 not-found）、TasksView 刷新 busy 绑定 | 各视图 |
| E6 | ✅ 已落地（6854d40）：8 弹窗（含嵌套 dialog）补 role/aria-modal/aria-label；图标按钮 title 补 aria-label | components/ |
| E7 | ✅ 已落地（07592f0）：.anti-pause/.ts-quality/.quality-hint/.bar-warn 换 warning token；死 CSS .view-all-bar/.notice/.tag-row/.tag-clickable/.pct-warn/.note-warn 删除 | crawl.css |

---

## 11. 优化方向（分层建议，供下一份优化计划展开）

> 以下仅为方向，具体排期/方案需另出计划文档。与 docs/crawler-optimization.md、crawler-production-gaps.md 的 A-F 方向互补。

**P0 — 安全/数据完整性（先修）**
1. A1 采集源明文密钥脱敏：GET /sources 列表/详情返回前按 `_sanitize_config` 同款白名单剥 cookies/login/proxy userinfo/凭据头（`_resolve_data_source_link` 前不动引擎真值）；**编辑回显走单独端点**（editor+）。
2. A2 rule_id 列宽：扩到 VARCHAR(64) 或改用短规则 id；background 巡检「异常当已尝试」改「异常不写去重键」。
3. A3 Tenant.config 写锁统一：三 store 抽公共 `_locked` mixin + `SELECT ... FOR UPDATE`（或 meta 库单行锁表），跨 store 写路径串行化。

**P1 — 功能正确性**
4. B1 断链修复：SourceFormModal 改 `/api/v1/admin/datasources`（顺带对齐后端权限）。
5. B2 质量全信号：low_text/dedup_ratio 接入闩锁与告警，删或启用三个死配置键。
6. B3 robots 保守拒绝 + B4 host 口径统一（抽一个 `normalize_host`）+ B5 XPath 合规复用 parser._select。
7. B6 列表/sitemap/整站单页容错（复用详情循环的 try/except 模式）。
8. B7 配额原子预留（start_run 时 `UPDATE ... SET fetched += budget` 预留，或 finish 时按实际回写差额）。
9. B9 两条落库路径开关统一（抽取路径也走 effective_extraction_link）。

**P2 — 结构 / 死配置**
10. ✅ C1/C2/C3 死键清理 + C4/C5 已落地（commit 见表）；✅ D1 store mixin 抽取（随 A3）；剩 **D3 usage 分页 + 索引；D4/D5 重复实现收敛；D6-D10**。

**体验（gaps doc A-F）**
11. A 简单模式（粘 URL 自动识别）+ B 模板优先（新建默认弹模板 + 空态引导）；C 术语收敛；E/F 空态引导 + 审批流可关。

---

## 12. 测试与验证基线

- **后端专项**：**24 个 `tests/test_crawl_*.py`，526 用例**（状态机/合规/引擎/反爬/落库/调度/并发/快照/as-of/指标/漂移/安全/配额/模板/大盘/台账/黑名单/重试）。
- **前端**：vitest 4 个测试文件（confirm/parseMetrics/tasksPaging/main-ui-smoke——最后者耦合主前端静态产物与已提交 dist，dist 一旧即失真）+ ESLint9 零告警 + CI 前端闸（`git diff --exit-code -- crawl-dist/` 硬闸）。
- **手工冒烟**：`/tmp/ws_site/smoke_p0.py`（39 项）、`smoke_ds.py`（台账 + 前端回归）、`smoke_dash.py`。
- **已知测试盲区**：数据源台账（sds_*）模块零 pytest（`test_crawl_data_source.py` 为补上后新增，覆盖 store 全方法 + 路由层）；前端无组件级单测（store 纯函数有）。

---

> 本文件为现状基线，任何优化改动落地后需同步刷新本文件 §10 的弊病清单状态。
