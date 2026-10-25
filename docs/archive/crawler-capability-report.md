# 爬虫板块能力报告与跨板块影响评估

> 状态：验收基线 ｜ 日期：2026-08-31（C6 漂移刷新）｜ 覆盖范围：`src/octoever/crawl/*`（后端）+ `frontend-crawl/*`（前端独立 Vite 工程）
> 关联文档：[crawler-design.md](crawler-design.md)（设计草案）、[crawler-code-map.md](crawler-code-map.md)（后端代码导航图）、[module-assessment.md](module-assessment.md)（全模块盘点）、[data-storage-landscape.md](data-storage-landscape.md)（存储全景）

---

## 1. 概述：定位与闭环

爬虫板块是平台的**数据供给层**，不是孤立系统。它复用既有「治理层（抽取引擎）+ 消费层（NL2SQL / RAG 问答）」闭环，补上「公网数据从哪来」这一段：

```
公网 → 爬虫(供给) ──①──→ 抽取引擎(治理) ──→ 落库成表 ──②──→ 租户数据源 ──→ NL2SQL/RAG 问答(消费)
        抓取/解析                   结构化/审核               注册可查                解读数据
```

- **① 供给**：爬虫把公网页面/API 变成抽取引擎的输入 `[{ref: "crawl:{url}", content}]`（`engine_sources._read_source` 新增 `crawl` 源类型，单源 + 多源并发批量）。
- **② 可查**：爬虫落库表自动注册为数据源 + 进 schema 索引（`engine_persist._ensure_crawl_landing_queryable`）→ NL2SQL 立即能问；另提供版本快照 as-of 时间回溯。

**代码规模**（2026-08-31 实测）：后端 `src/octoever/crawl/` 31 个模块 ~6700 行；前端 `frontend-crawl/` 7 视图 + 12 组件 + 5 stores；爬虫专项测试 24 个文件 **526 用例**（2026-09-10 已增至 39 个文件 **1053 用例**）。全量回归基线 **1342 passed / 2 skipped**（2026-08-29 实测，此后 crawl 专项新增测试持续扩展、未重跑全量）。

---

## 2. 后端能力清单（31 模块）

### 2.1 采集源生命周期与治理

| 能力 | 模块 | 说明 |
|---|---|---|
| 采集源状态机 | `source_store.py` | 采集源存 Tenant.config JSON（不建表）；状态机 `draft → auto_check → pending_approval → approved/rejected`；CRUD / 提交 / 审批 / 启停 / 敏感字段编辑重新审批 |
| 自动合规检查 | `compliance.py` | 4 项检查：结构 / robots.txt / 可达性 / 选择器命中；`find_blacklisted` 命中黑名单**探测前拒绝**；检查与运行同通道（代理/Cookie/请求头） |
| 超管审批 | `routes.py` | approve/reject 仅 super_admin；approved 源再编辑/删除/启停限超管；提交人「我的提交」视图 |
| 运行时合规红线 | `engine.py` | `allowed_domains` 硬校验 + robots.txt 尊重 + `rate_per_min` 限速强制生效 |

### 2.2 爬取引擎与反爬

| 能力 | 模块 | 说明 |
|---|---|---|
| 引擎 `run_crawl` | `engine.py` | 4 类型：`single_page` / `api` / `list_page`（分页模板 `{n}`）/ `sitemap`；URL + 内容双去重；`fetch_limit`；`stats` 命中统计；原始 HTML 落盘 + 7 天 TTL 清理（可配置） |
| 抓取器 | `fetcher.py` | httpx 重试退避 / 代理 / UA / 自定义请求头；`stats["fetched"]` 真实计数 |
| 反爬 | `fetcher.py` / `renderer.py` | **代理池**（多代理轮询 + 连接失败故障切换）/ **静态 Cookie 注入** / **表单自动登录** / **懒加载 JS 渲染**（playwright，未装自动降级），全部可配置默认关 |
| 反爬自适应 | `anticrawl.py` | 403/429 连续阻断 → 源自动暂停 + 冷却到期自动恢复 + 超管手动恢复（`POST /sources/{id}/resume`）；`assert_source_active` 公共闸（手动/定时/引擎/orchestrator 全走同一判定）；四层护栏默认全关 |
| 解析器 | `parser.py` | CSS + **XPath 自动识别**（`//`/`xpath:` 前缀）；HTML→文本 / 链接抽取 / sitemap / API JSON 展开；编码修复 |
| robots | `robots.py` | 解析 / 最长前缀匹配 / 运行时缓存；compliance 复用同一套 |

### 2.3 任务编排 / 调度 / 并发

| 能力 | 模块 | 说明 |
|---|---|---|
| 统一运行启动器 | `runner.py` | 手动 + 定时共用 `launch_run`；一次运行 = `crawl_runs` 任务行 + run_crawl + 漂移评估 + 落库/快照 + 完成回写，`task_id = crawl_runs.id` 串血缘；同源并发守卫 409 |
| 任务表持久化 | `runs_store.py` | start / finish / list / get；trigger 区分 manual/schedule；失败 URL 样本 JSON 列 |
| 定时调度 | `scheduler.py` | 60s tick；daily / cron / manual 匹配；`*/1` cron 自动触发验证过；每日快照 TTL 清理；镜像 extraction.scheduler 形态 |
| 多源并发批量 | `orchestrator.py` | 单任务并发跑多源（1~20，复用 ResizableSemaphore）；单源异常隔离不拖垮整批；跨源按 `ref` 去重 |
| 手动终止 | `engine.py` / `runner.py` / `routes.py` | `cancel_event` 置位 → 抓取边界抛 `CrawlCancelled` → 按 `cancelled` 回写（已抓部分保留） |
| 任务暂停 | 同上（`POST /tasks/{id}/pause`） | 与终止**共用同一套收手机制**，只差 `runner._pause_intent` 一个意图标记 → 按 `paused` 回写 + `error="已暂停，可继续"`（已抓部分照常落库）。**「继续」= 重新发起一次采集**（复用 `/sources/{id}/run`），不是游标续跑；真·断点续跑靠源级「增量」开关（`incremental=True` 且类型属 `list_page`/`sitemap` → `crawl_seen` 跳过已抓 URL）。paused 为终局态：不告警、不布防重试、受 TTL 清理；**持续任务（continuous）不支持暂停**（409）。**三处入口**：「任务历史」行 + 详情抽屉 ⏸、「任务详情抽屉」组件（DashboardView）、「采集源管理」卡片 ⏸ 与「采集源详情」本源任务历史表 —— 三处**点击即发、无确认框**，受理后按钮转 spinner「暂停已受理」／「终止已受理」（终止同样三处无确认框）。「继续」同样三处入口、同样无确认框（如实说明由 `stores/sources.js` 的 `resumeTip()` 单源下发）。右上「**启用**」开关是**调度开关**（只写 `enabled`，关掉不影响正在跑的这一轮）→ 文案已改「**停用调度**」/「**已停用**」，「暂停」一词专指任务暂停 |
| 任务终局状态 | `quality.py` / `runner.py` | `runner._resolve_status(quality)` 按**事实**判终局：`no_data`（`produced==0` 且非增量空轮 `all_seen`）→ `empty`「未采集到」；`partial`（`produced>0` 且 `detail_total>content_hit`，或 outcomes 有 4xx/5xx/error）→ `partial`「部分采集」；否则 `success`。原先 `success` 只是**初值**（只有异常路径才改写），于是「抓了 N 页一条没提出」也显示「完成」。`empty`/`partial` **不进告警与重试谓词**（谓词只认 `error`），`partial` 也不并入 `bad`。收手 run（cancelled/paused/反爬/意外异常）**也落 `quality_flags`**（含 outcomes + list/detail/content 原始计数），但 `record_quality` 仍只在成功分支调用 —— 只落库、不告警。**定位到具体 URL**：`failed_urls` 样本（≤20）含提取层失败（正文/标题选择器 0 命中，带 `extract:true`），与抓取层失败分槽各 ≤10 —— 此前「部分页面未提取到内容」只有计数没有清单 |

### 2.4 落库 / 快照 / 可查性

| 能力 | 模块 | 说明 |
|---|---|---|
| 立即抓取落库 | `persist.py` | 输出配置 `datasource_id / target_table / conflict_strategy`（skip 幂等 / overwrite 覆盖 / append 追加）；建表/补列幂等；落库即产出（独立模式）。闭环联动（自动注册数据源 + schema 索引 → NL2SQL 立即可查）按开关接线：env `CRAWL_EXTRACTION_LINK` **或** 运行时 UI 开关（超管 `PUT /crawl/config/extraction_link` → meta 库 `platform_settings` 持久化，覆盖 > env，重启不丢，立即生效） |
| 版本快照 | `versioning.py` | `crawl_versions` 每次落库记录不可变快照（含脱敏后源配置）；列表/详情/超管恢复（upsert 回落库表）；快照 TTL 每日清理 |
| as-of 时间回溯 | `asof.py` | NL2SQL 问数选版本快照 → pipeline Step 7b 局部 `exec_sql` 改写指影子表 `__asof_{ver}`；`gen_result.sql` 一字不动；影子表零残留 |
| 结果导出 | `export.py` | 任务落库表 → CSV（UTF-8 BOM + Excel 公式注入防护 + max_rows） |

### 2.5 治理 / 观测 / 安全 / 工具

| 能力 | 模块 | 说明 |
|---|---|---|
| 漂移告警 | `drift.py` | 选择器命中率监控 → alerts 通道通知 + AlertHistory；触发闩锁（持续偏低只告警一次） |
| 内容质量护栏 | `quality.py` | 空产出 / 全重复 / 低文本 / 低产出率 四信号检测 → 告警（B2 全信号接入闩锁；只进 `quality_flags` 不改变成功状态） |
| 凭据脱敏 | `redact.py` | API 边界一次性脱敏：GET /sources 响应绝不回显 cookies/login/proxy userinfo/凭据头；引擎内部仍走 store 直读完整配置；写侧空值保留闭环 |
| 分布式锁 | `locks.py` | MySQL advisory lock（独立 NullPool 连接持有临界区）；SQLite 回退进程内 Lock；调度器单 tick + per-source 单飞跨进程互斥 |
| 站点台账 | `data_source_store.py` / `data_source_routes.py` | 数据源 = 站点资产台账（`sds_*`，零迁移），采集源可归属（`data_source_id` 1:N）；与 NL2SQL 落库连接（`ds_*`）严格区分 |
| 观测指标 | `metrics.py` | 项目首批业务级 Prometheus 埋点：抓取结果 / 解析失败 / 去重 / 产出 / 数据新鲜度，全带 tenant+source 标签 |
| 抽样人工确认 | `routes.py` 联动 extraction | crawl 源走抽取任务的 sampling/敏感字段审核闸门（review desk 有来源徽章区分） |
| SSRF 防护 | `security.py` | 内网/环回/保留网段拦截（新建/修改/预览三重校验 + 前端镜像）；`CRAWL_ALLOW_INTERNAL_TARGETS` 开关 |
| 全局域名黑名单 | `security.py` | 逗号分隔 + 子域同判；新建/修改/预览 400 + compliance 探测前拒绝 + 引擎运行时跳过 + 前端红色警告，四点防御 |
| 每日抓取配额 | `quota.py` | 租户级自然日 `crawl_runs.fetched` 累计；启动前预算拒接 → 429；运行中 `fetch_budget` 循环顶优雅截断（已抓部分照常产出） |
| cron 可视化 | `cronviz.py` | `describe_cron` 人话描述 + 未来 3 次执行时间；共享 `utils/cron.cron_match` 与抽取调度同实现 |
| 试抓预览 | `routes.py` | 草稿也能验选择器；不落库/不写快照/不写原始 HTML；小样本 + 过程日志 |
| 模板市场 | `templates.py` | 6 类预置源模板（政务公告/新闻/博客/API/sitemap/单页），`source` 与表单同构可直接回填 |
| 资源大盘 | `usage.py` | 只读聚合：近 14 天每日抓取/产出 + 按源排行 + 快照数 + crawl_raw 磁盘占用 |

---

## 3. 前端能力清单（`frontend-crawl/` 独立 Vite 工程）

产物 hash 入 `src/octoever/static/crawl-dist/`，由主应用挂载 `/crawl-dist` + `/crawl` 壳，部署零构建。复用平台设计令牌（`--c-*` 明暗双主题），不依赖主前端工程。

| 视图 | 路由 | 能力 |
|---|---|---|
| 驾驶舱 | `#/dashboard` | KPI 卡 + 配额卡（真实用量进度条/用尽态）+ 闭环联动开关（超管）+ 管线四阶段带统计 + 空态引导卡（无源时引导新建）；卡片墙/最近版本/超管指标表已随改版移除 |
| 采集源管理 | `#/sources` | 表格 + 搜索/状态/类型三筛选 + 多选批量启停/删除（滑出底栏）+ 启停开关 + 立即抓取（**运行中原地换「暂停本次抓取」**，走 `POST /tasks/{id}/pause`，**点击即发无确认框**、受理后转 spinner「暂停已受理」；持续任务/账本轮显示禁用态 + tooltip） + 敏感字段编辑重新审批横幅 + 可达率/采集率双率 |
| 采集源详情 | `#/sources/:id` | 全配置 6 分区回显 + 本源版本快照 + **本源任务历史（2s 自适应心跳：有 running → 2s 刷实时 `fetched/produced` 并带跳动动效、同时刷 `src.run_state`；空闲 → 15s 兜底；新增/编辑）** |
| 任务历史 | `#/tasks` | 采集源/状态/时间三筛选器（状态含「已暂停 / 部分采集 / 未采集到」）+ 详情抽屉（含失败 URL 样本：抓取层 + **提取层选择器未命中**，分槽各 ≤10）+ 手动终止 + **暂停 / 继续 / 终止（三者均无确认框；继续的如实说明挂按钮 title，标注是「断点续跑」还是「从头重抓」，据源级 incremental + 类型白名单；终止受理后转「终止已受理」）** + 自适应心跳（running → 2s 出实时 `fetched/produced`；空闲 → 15s 兜底）+ 重试（保留二次确认；`error` 与 `empty`）+ 结果导出 CSV（`success`/`partial`） + 落库表深链 NL2SQL |
| 资源大盘 | `#/usage` | KPI 五卡 + 近 14 天抓取/产出双柱图（手写 CSS 无图表库）+ 按源占比排行 |
| 审批管理 | `#/approval` | 超管队列（4 项合规明细 chip）+ 「我的提交」按创建人过滤 |

- **新建/编辑表单**：抓取反爬/解析（CSS+XPath）/调度+cron 可视化预览/输出配置（数据源下拉+冲突策略）/告警，全量前端镜像后端校验（SSRF / 黑名单 / JSON 解析）；**真向导：一页一步，顶部步骤条导航 + 上一步/下一步**（①采集基本信息 ②抓取&反爬 ③解析 ④调度&入库 ⑤输出配置 ⑥告警），必填字段未填标红并跳所在步骤。
- **「从模板创建」**：模板市场弹窗 → 选中回填表单结构/选择器 + 提示横幅，填种子/域名即走正常链路。
- **试抓预览**：表单页脚一键小样本抓取，结果弹窗（条目 + 过程日志 + 选择器排查指引）。
- **跨页联动**：驾驶舱「运行记录」→ 任务页筛选 chip；落库表/快照 → NL2SQL 工作台深链（`nl2sql_preset_table` localStorage + `Q.deeplinkTable`）。
- **零依赖 hash 路由**（无 vue-router）+ 弹窗状态抽 `stores/ui.js` 跨视图共享 + 自适应心跳（采集源卡片 2s/15s；任务历史 2s/15s —— 有 running 时 2s 刷实时进度，空闲 15s 兜底）。

---

## 4. API 端点清单（39 个，前缀 `/api/v1/crawl`；27 个 routes.py + 12 个 data_source_routes.py）

| 方法 | 路径 | 权限 | 用途 |
|---|---|---|---|
| GET | `/config` | viewer | 快照 TTL / SSRF 开关 / 域名黑名单 |
| PUT | `/config/extraction_link` | super | 闭环联动运行时开关（持久化 platform_settings） |
| GET | `/quota` | viewer | 每日配额用量 |
| GET | `/usage` | viewer | 资源大盘聚合 |
| GET | `/templates` · `/templates/{id}` | viewer | 预置模板目录 |
| GET | `/cron/describe?expr=` | viewer | cron 表达式可视化 |
| GET | `/sources` · `/sources/pending` · `/sources/{id}` | viewer / super | 源列表（含 run_state）/ 审批队列 / 详情 |
| POST | `/sources` | editor | 新建草稿 |
| PUT | `/sources/{id}` | editor / super | 更新（含 toggle-only 启停） |
| POST | `/sources/{id}/run` | editor | 立即抓取（429 配额 / 409 并发） |
| POST | `/sources/{id}/resume` | super | 反爬暂停源手动恢复（自动审批门槛，`assert_source_active` 放行） |
| POST | `/sources/{id}/submit` · `/approve` · `/reject` | editor / super | 提交审核 / 批准 / 拒绝 |
| POST | `/preview` | editor | 试抓预览 |
| GET/POST/PUT/DELETE | `/data-sources` · `/data-sources/{ds_id}` | viewer/editor | 站点台账 CRUD（`sds_*`，编辑删除有守卫） |
| GET/POST/PUT/DELETE | `/data-sources/{ds_id}/urls` · `/urls/{url_id}` · `/urls/batch` · `/batch-import` | editor | 台账种子 URL 管理 + 批量导入（单写锁） |
| GET | `/data-sources/{ds_id}/sources` | viewer | 台账归属的采集源列表 |
| GET | `/versions` · `/versions/{id}` | viewer | 版本列表 / 快照详情 |
| POST | `/versions/{id}/restore` | super | 超管恢复快照落库表 |
| DELETE | `/sources/{id}` · `/versions/{id}` | editor / super | 删除源 / 删除版本 |
| GET | `/tasks` · `/tasks/{id}` | viewer | 任务列表 / 详情 |
| GET | `/tasks/{id}/export` | viewer | 任务结果 CSV 导出 |
| POST | `/tasks/{id}/stop` | editor | 手动终止运行中任务（→ `cancelled`） |
| POST | `/tasks/{id}/pause` | editor | 任务暂停（→ `paused`，任务历史可「继续」；持续任务 409，跨实例 409） |

权限模型复用既有 JWT + RBAC：**viewer 只读 / editor 创建·触发 / super_admin 审批·恢复·删 approved·启停**，无新权限体系。

---

## 5. 配置项（`config.py`，全部有安全默认值）

| 环境变量 | 类型 | 默认 | 用途 |
|---|---|---|---|
| `CRAWL_ALLOW_INTERNAL_TARGETS` | bool | `False` | SSRF 防护开关（True=自托管内网采集放行） |
| `CRAWL_SNAPSHOT_TTL_DAYS` | int | `30` | 版本快照保留天数（每日清理，0/负=永久） |
| `CRAWL_DOMAIN_BLACKLIST` | str | `""` | 全局域名黑名单（逗号分隔，子域同判） |
| `CRAWL_QUOTA_DAILY_PAGES` | int | `0` | 租户每日抓取配额（0=不限） |
| `CRAWL_EXTRACTION_LINK` | bool | `False` | 爬虫→抽取引擎联动：True=落库后自动注册数据源+入 schema（闭环接线，NL2SQL 立即可查）；**默认 False=爬虫板块独立自洽**，仅落库到目标库，数据源注册/索引留待闭环接线或手动配置。**运行时可用 UI 开关覆盖**（超管，`PUT /crawl/config/extraction_link`，持久化到 meta 库 `platform_settings`，优先级高于 env，重启不丢） |

采集源级配置（限速/反爬/解析/调度/输出/漂移）存租户 `Tenant.config` JSON，非环境变量。

运行时平台级开关存 meta 库 `platform_settings` 表（`setting_key`/`value`/`updated_at`），非环境变量：`get_override(key)` 返回 None=未覆盖 → 回退 env 默认；`set_override(key, value)` upsert 持久化，重启不丢。有效值解析见 `crawl/settings.py::effective_extraction_link`（覆盖 > env）。

---

## 6. 数据模型与存储

| 存储 | 位置 | 说明 |
|---|---|---|
| `crawl_sources` | meta 库 `Tenant.config` JSON | 采集源配置本体（定长，不建表） |
| `crawl_versions` | meta 库表 | 不可变快照：id/tenant/source/target_table/datasource_id/task_id/snapshot_at/row_count/data(JSON)/config(脱敏后配置) |
| `crawl_runs` | meta 库表 | 任务行：id/tenant/source/**status(running/success/partial/empty/error/cancelled/paused)**/trigger/started_at/finished_at/fetched/produced/error/target_table/datasource_id/failed_urls(JSON)/quality_flags(JSON) —— 无 CHECK/枚举约束，新增取值零迁移（`partial`/`empty` 语义见 §2.3「任务终局状态」） |
| 原始 HTML | 磁盘 `data/{tenant}/crawl_raw/{source}/{日期}/{url_hash}.html` | 单文件 ≤2MB，默认留 7 天自动清理 |
| 落库表 | 租户分析库 | 按 `output.target_table` 建表，`source_ref` 第一列（血缘一等公民） |

**迁移**：7 个 crawl 相关 Alembic（线性无分支）：

- `f1d2e3f4a5b6` crawl_runs 任务表 / `e2f3a4b5c6d7` crawl_versions 快照表 / `a2b3c4d5e6f7` failed_urls 列 / `a3b4c5d6e7f8` 快照 config 列 / `a5b6c7d8e9f0` crawl_runs retry 链（retry_count/next_retry_at/initial_retry_count） / `b6c7d8e9f1a2` quality 护栏列（quality_flags） / `a4b5c6d7e8f9` platform_settings 运行时开关表。

当前基线：crawl_runs 12 行、crawl_versions 13 行（验收冒烟残留）。

---

## 7. 质量与测试

- **专项测试**：**39 个 `tests/test_crawl_*.py`，1053 用例**（状态机/合规/引擎/反爬/落库/调度/并发/快照/as-of/指标/漂移/安全/配额/模板/资源大盘/台账/黑名单重定向/配额重试/**任务终局状态判定**）。
- **全量回归**：**1342 passed / 2 skipped**（2026-08-29 实测基线；此后 crawl 专项新增测试持续扩展，未重跑全量）。
- **端到端验收链**：新建→审批→手动抓取→任务行→版本→落库→NL2SQL COUNT 命中 ✅；as-of 回溯 ✅；调度自动触发 ✅；模板建源→审批→抓取 ✅；配额 429 ✅；黑名单/SSRF 拦截 ✅。

---

## 8. 对既有板块的影响评估

### 8.1 结论先行

爬虫是**干净的分层 + 受控的耦合**：供给层 → 治理层 → 消费层单向依赖。crawl 自身自包含（独立路由 `/api/v1/crawl/*`、独立前端工程、独立配置面），对既有板块的接入点全部是**「复用既有能力」而非「侵入式改动」**。全量回归基线（2026-08-29）1342 通过即证明既有模块行为未改变；此后 crawl 专项测试只增 crawl 内用例，未重跑全量。

**2026-08-29 拆分决策**：爬虫与抽取引擎**默认解耦**（`CRAWL_EXTRACTION_LINK=False`，独立模式）。爬虫板块先独立成型：落库只写目标库，不做数据源自动注册 / schema 索引 / NL2SQL 接线；闭环（爬虫落库 → 自动可查）是终极目标，后续把该开关打开即可恢复，无需改代码。cron 匹配逻辑收口到共享 `utils/cron.py`，crawl 不再 import extraction（仅当开关打开时懒加载 `_ensure_crawl_landing_queryable` 一处接线）。反向（extraction 可选消费 crawl 源的「公网爬取」任务）保留，与独立模式正交。

**运行时 UI 开关（2026-08-29 追加）**：闭环联动不再只靠 env。新增 meta 库 `platform_settings` 持久化表 + `PUT /crawl/config/extraction_link`（超管）——驾驶舱配额提示行旁有滑动开关，点按即写持久化覆盖、立即生效（`crawl/settings.py::effective_extraction_link`：覆盖 > env，重启不丢）。非超管只读展示联动状态，无开关；PUT 返回 403。闭环开启的语义与 env 完全一致（落库自动注册数据源 + 入 schema），只是触发点从「改 env 重启」变成了「点开关即生效」。

### 8.2 逐板块影响明细

| 板块 | 影响性质 | 具体接线 / 风险 |
|---|---|---|
| **抽取引擎（治理层）** | 🟢 新增分支 | `engine_sources._read_source` 加 `crawl` 源类型（单源 + 多源并发）；`engine_persist` 加 crawl 落库分支 + 快照按源域名归属。**既有 DB/文件/上传路径零改动**。crawl 数据同样走抽样/敏感审核闸门（正向）。 |
| **NL2SQL / RAG（消费层）** | 🟢 默认解耦（可开关） | 默认独立模式：落库表**不**自动注册数据源/入 schema（`CRAWL_EXTRACTION_LINK=False`），NL2SQL 需手动配数据源或等闭环接线；开关打开后恢复自动 `ensure_schema_indexed` + 自动注册 → 立即可问。as-of 只改 Step 7b 局部 `exec_sql`，`gen_result.sql`/缓存/历史不动。**风险（仅联动开启时）**：connector 表清单缓存（`get_all_tables_info(use_cache=True)`）——新落库表有时需重启后端或等缓存刷新才可问。 |
| **调度系统** | 🟢 同构独立 | `crawl/scheduler.py` 镜像 extraction scheduler，**两套独立 tick**，不共享状态；cron 匹配收口共享 `utils/cron.cron_match`，双方同实现（无双实现漂移），crawl 不再 import extraction。 |
| **租户生命周期** | 🟢 并列挂载 | `tenant.ensure_active/shutdown` 在 extraction scheduler 旁并列 start/stop crawl scheduler；懒启动语义不变。 |
| **告警** | 🟡 共用命名空间 | crawl 漂移复用 `alerts.send_alert_to_channels` + `AlertHistory(rule_id="drift")`。**观察**：若未来 extraction 也出漂移告警且同用 `rule_id="drift"` 会混流，需加来源字段区分（当前仅 crawl 使用，无冲突）。 |
| **观测指标** | 🟢 前缀隔离 | crawl 5 个指标系列 `crawl_*` 全带 tenant+source 标签进共享 Prometheus 注册表；`/metrics` 仍走 JWT。无标签冲突。 |
| **meta 库 schema** | 🟡 部署依赖 | `models/__init__` 注册 crawl → 新增 2 表 + 2 列。**部署链要求**：`alembic upgrade head` 需对齐；旧环境 head 滞后时先 `alembic stamp` 对齐（已有踩坑记录）。 |
| **认证 / RBAC** | 🟢 复用不新增 | 全部走既有 JWT + `_require_role`（viewer/editor/super），无新权限模型，不透支 auth。 |
| **前端主平台** | 🟢 独立 + 少量分支 | `/crawl` + `/crawl-dist` 挂载；统一 SPA 壳导航含 crawl 入口；`frontend-extraction` TasksView 向导加「公网爬取」源类型分支 + 落库表/快照深链。**crawl 前端是独立 Vite 工程，主前端代码零改动**；唯一耦合是 `nl2sql_*` localStorage 键约定。 |
| **存储 / 资源** | 🟡 资源叠加 | crawl_raw 磁盘（有 TTL）+ 任务/快照表增长（有 TTL）+ 定时任务 + 并发（独立于 extraction 并发池）。**观察**：与 extraction 同时高峰会叠加资源消耗；配额只限 crawl 自身。 |
| **安全面** | 🟢 正向加固 | SSRF / 全局黑名单 / 配额 / 审批 / 配置快照脱敏（剥离 cookies/login/凭据头）把新引入的公网抓取能力**门控起来**；黑名单在 compliance 与 engine 双保险，对 extraction 跑 crawl 源同样生效（正确的隔离）。 |

### 8.3 需要关注的风险清单（按优先级）

1. **🟡 meta 库迁移对齐**（部署）：crawl 依赖 7 个 Alembic 迁移，升级部署必须 `alembic upgrade head`；多环境 head 漂移是既存工程债（全模块评估 P1 迁移补全）。
2. **🟡 NL2SQL 可查性缓存**（体验，仅联动开启时）：新落库表依赖 schema 索引缓存一致性；极新表可能需重启后端才可问（已记录 `get_all_tables_info` 缓存坑）。默认独立模式下不触发，此风险暂不暴露。
3. **🟡 资源叠加**（运维）：磁盘 + 并发 + 定时任务叠加；已由 TTL/配额治理，但无全局资源预算，需观察峰值。
4. **🟢 低危观察**：crawl 漂移 `rule_id="drift"` 告警命名空间；crawl 前端独立工程需随主版本同步构建部署（产物已入库，实为一次性）。

---

## 9. 已知边界 / 待办（非影响面，供排期）

- ✅ 黑名单重定向链未拦截 → **已修**（B10，event_hook 事前拦，302 进黑名单域即抛 BlacklistBlocked 且不发请求）。
- ✅ `to_rag` 死配置 → **已删**（C1，全链路移除）。
- ✅ 任务历史无分页 → **已修**（`GET /tasks` 支持 `page/page_size` 分页）。
- 模板市场为内置只读目录，无用户投稿/审核（PRD 默认内置预置）——仍成立。
- 前端组件级单测缺失（store 纯函数有 vitest；组件仅主 UI smoke 覆盖）——仍成立。
- ✅ **选择器匹配级校验**（2026-09-13 记录，用户报广西 `gat.gxzf.gov.cn` 入口
  `//div[class="zfxxgk-more"]//li/a`）→ **已实施**（2026-10-24）：每个选择器输入框旁一颗「验一下」，
  走 `POST /crawl/verify-selectors`（复用试抓预览的样本页与 `parser.count_matches`），三态
  「命中 N / 0 命中 / 选择器无效」，零阻断权。方案与实施记录见 **`docs/archive/crawl-selector-verify-plan.md`**。
  ⚠️ 浏览器端观感仍是未验项（`docs/pending-browser-verification.md`）。
- ✅ **渲染（`fetch.render`）可按键入口链接粒度配置 → 已实施**（2026-10-25，O-5，保守接线）。
  **下面是记录当时的现状，留作决策痕迹**：那时 `render`/`render_scope` 属 `_TRANSPORT_KEYS`（B 轮**上收站点**），
  入口链接行只有 `parse_override`（v0.58 下沉的是**解析**）。且「采集源级」那个开关对**已归属**源是摆设
  （`linkLocked` 灰 + `_strip_transport` 剥离），真正生效的只有站点档与**未归属**源。缺口成立的两个旁证：
  ① 湖北 `gat.hubei.gov.cn` 同域名下 JSON 栏目 + HTML 栏目（v0.58 已为解析做了 URL 级分流，渲染没跟上）；
  ② **拆源绕不过去**（传输键站点权威，同站两源共享一份 `access`）。
  **落地形态**：URL 行新增 `fetch_override`（白名单只 `render`/`render_scope`），引擎逐 URL 决定是否渲染；
  任一链要渲染则**该阶段整段串行**（按链分组与窗口重推留二期）。方案与实施记录见
  **`docs/archive/crawl-per-link-render-plan.md` §9**。
  ⚠️ 浏览器观感与真实站点**零验证**（验证债 #272）。
- ✅ **列表接口是 POST 的站点不支持 → 已修**（v0.67 / `014b138`，2026-09-24 追记）。
  下面是**记录当时的现状与判据**，留作决策痕迹 —— **「缺的只是用 POST 去拿」这句已经不成立**：
  `crawl/engine.py::resolve_post_request`（`:509`）落地了直连 POST，配置键 = `request_method` + `request_body`
  （两个必须同时声明）。方案与边界见 `docs/archive/crawl-post-list-api-plan.md`（该文件头部也已改标 ✅）。
  ⚠️ 本节**②「翻页是否也是 POST（点按钮触发）」那条仍然成立** —— 直连 POST **不驱动点击**，
  按钮翻页的站点依然不在覆盖范围内（那是 Playwright 点击驱动，另一件事）。

  **以下为 2026-09-11 的原始记录（历史，勿当待办）**：
  **列表接口是 POST 的站点不支持**（2026-09-11 记录，用户报 `gat.jiangxi.gov.cn` 类站点：列表 JS 动态渲染 + POST 取数）。
  **现状**：出站请求**全是 GET**（唯一 POST 是 `fetcher._do_login` 的表单自动登录，只发一次只为拿 Cookie）；
  `fetcher.fetch(url)` 无 method/body，`renderer.fetch` 是 `page.goto` 亦 GET。**JSON 响应解析早已支持**
  （`list_page` 的 `data_path`/`url_field`/`html_under_json` + `pagination` 的 `{n}`/`paramJson` 翻页，见 §2.2），
  **缺的只是「用 POST 去拿」**。
  **先确认三件事再排期**（很可能无需开发）：① 那个 POST 是否由页面自身 JS 发出且结果渲染进 DOM → 是则
  `render=playwright` + `list_page` 选择器**零代码**可解（Chromium 在沙箱内自己发 POST）；② 翻页是否也是 POST（点按钮触发）→ 是则
  **POST 支持也救不了**（不会驱动点击），需 Playwright 点击/滚动驱动，复杂度高一个量级；③ 响应形态与请求体是否静态
  （页码能否挪到 URL query —— 能则 `{n}` 模板今天就够）。
  **若确需开发，最小闭环 ~2–2.5 人日**：`fetcher.fetch` 支持 method/body（登录/重试/代理池路径不回归）；
  配置登记（`_normalize_fetch`/`_normalize_site_parse` 是**显式重建 dict，不登记静默丢**；需定归 `_TRANSPORT_KEYS`
  站点权威还是 parse 层，body 支持 `{n}` 才能翻页）；**`compliance._httpx_fetcher` 必须同步**（否则自动检查用 GET
  探测判不可达 → 批不下来，同 legacy_tls 之坑）；前端请求方法/请求体输入；安全面（body 可能带凭据 →
  `routes._SENSITIVE_FIELDS` 重审批 + 快照脱敏）；测试+文档。**不含** Playwright 驱动点击翻页（另算）。
  → **2026-09-13 三问已确认**（① 非 JS 内发 ② 页码在**静态**请求体、非点击触发 ③ 请求体静态）→ 判为**可做**，
  已出方案挂待办：设计决策、逐文件改动清单与边界见 **`docs/archive/crawl-post-list-api-plan.md`**。
  → ✅ **2026-09-13 已实施（v0.67）**。落地形态与小节内预估的差异（以代码为准）：
  - **键归 `parse`（非 `_TRANSPORT_KEYS`）**：`request_method`（`"GET"`/`"POST"`，缺省 GET）+ `request_body`
    （字符串，页码占位 `{n}`/`{n±K}` 写在值里，故**翻页由请求体驱动、种子 URL 恒定**）。站点权威只到
    「站点解析默认 / 入口链接独立解析」这一层，**未**上收传输层。
  - **两键进 `_RUNTIME_ONLY_PARSE_KEYS`**：`request_body` 可能带 token，**绝不进跨站装配快照**（跨站源只能用源级默认）；
    入口链接 `parse_override`（URL 规则）天然单 URL，保留这两键。
  - **成因配对是硬约束**：`resolve_post_request(eff)` 只在 method 为 POST **且** body 非空串时才返回 `("POST", body)`。
    为避免「配了却不生效且不报错」，`source_store` 在 `_normalize_parse` / `_normalize_site_parse` **两个写侧口子**把
    「只有方法没有体」折成 `GET`（= 存储层的「没声明」）；前端源表单保存前就地红字拦下、台账层 `lpIssues` 红字拦下。
  - **POST 种子强制静态**：渲染只发 GET，故 POST 种子走 httpx 直连（每 URL 首次告警一次）；详情页照常静态抓。
  - **`compliance._httpx_fetcher` 已同步**：探针 stub 契约 `fetcher(url, *, timeout, user_agent, method=..., body=...)`，
    按种子的 POST 形态探测（否则 GET 探针判不可达 → 批不下来，同 legacy_tls 之坑）。
  - **重审批**：`routes._parse_sensitive_key` 对 `parse` 取敏感切片（method **只区分「是不是 POST」**、body 原样比）→
    普通编辑不再误判为敏感变更，改请求形态才打回 `pending_approval`。
  - **首个实站**：广西公安厅政策文件栏（`gat.gxzf.gov.cn`，`POST /irs/front/list`，`pageSize` 上限 20、**无 `total`**
    → 短页/空页即停）。

---

<!-- ⬇️ 合并自 `docs/crawler-optimization.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## 爬虫板块优化报告（2026-08-30）

来源：双代理并行审计（后端 crawl/ 27 文件 + 前端 frontend-crawl/src 33 文件）+ 高危项人工代码复核（✓ 标记）。
状态：~~审计完成，P0 已修。P1/P2 待排期。~~ → ✅ **2026-09-24 订正：P0 / P1 / P2 已全部落地。**

> 主提交 = `f9ef640`「feat(crawl): P0/P1/P2 爬虫生产加固**全量落地**（未再拆期，三层同树）」
> （2026-08-30，88 files / +6598），另有 2026-08-31 的 B 轮收口
> （`d7f4365` B10 · `07c36d5` B3/B4/B5 · `6cc9e33` B8 · `a6a38e0` B6 · `7b02635` B7）。
> 逐条核过落点，例如：`security.py:34` 的 `extract_host`（host 端口口径）· `robots.py:85`（网络失败→保守拒绝）·
> `compliance.py:466`（B5 复用运行时选择器口径）· `engine.py:2048`（单页失败不冒泡整轮）·
> `versioning.py:83`（快照剥 proxy 内嵌凭据）· `asof.py:160`（影子表名带 request_token）·
> `fetcher.py:394`（解码唯一入口，不再本地重复实现）。
> 🔴 **唯一只有旁证的一条**是 P1#9（归属源改名被打回重审批）：`crawl/routes.py:192-193` 的注释明写
> 「必须跑在 `_sensitive_changed` 之前……**不误触发重新审批**」，但**没有端到端复核**。
> ⛔ **别照着下面的清单重做一遍** —— 本文件留作**审计期记录**（当时发现什么、判据是什么）。
> ⚠️ 本文件自己的「修复记录」表只回填到 2026-08-30 的 P0/P1#4，**后面的落地没回填**：以提交为准，别以本表为准。

### 一句话结论

无崩线级事故隐患，但有 3 个真 P0（取消即泄漏浏览器进程 / 用户可控表名裸拼 ALTER / 配置并发写丢更新），以及一批新旧模块口径分裂的 P1。

### 🔴 逻辑侧（后端）

#### P0 — 必修（本轮已修，见文末「修复记录」）

| # | 问题 | 位置 | 为什么重要 |
|---|---|---|---|
| 1✓ | 抓取器关闭不在 finally：取消/异常路径泄漏 httpx client + Playwright 浏览器进程 | `crawl/engine.py` run_crawl 末尾 | 调度器每分钟 tick，一个持续出错的渲染源即可耗尽 FD/进程打挂主机 |
| 2✓ | 用户可控表名裸拼 `ALTER TABLE`（f-string 进 `sa.text`） | `crawl/persist.py`、`crawl/versioning.py` | 至少语句被破坏 → 静默丢数据；开 multi-statement 即注入面 |
| 3✓ | 两 store 的 `threading.Lock` 从未 acquire（死锁），`Tenant.config` 读改写整包回写丢更新 | `crawl/source_store.py`、`crawl/data_source_store.py` | 并发 update 时后写者整体覆盖先写者 → 修改被静默丢弃 |

#### P1 — 应修

| # | 问题 | 位置 |
|---|---|---|
| 4✓ | 抽取引擎链路绕过每日配额（不传 fetch_budget、不写 crawl_runs） | `extraction/engine_sources.py` `_read_crawl` |
| 5✓ | 配额并发双花：启动前查余额、完成后才落账（check-then-act） | `crawl/runner.py` `launch_run` + `runs_store._sum_fetched_today` |
| 6 | host 端口口径分裂：extract_host（去端口）vs domain_of（留端口）→ 同一源 create 放行 / compliance 拒绝 / 运行时拦截 | `crawl/security.py` vs `crawl/robots.py` |
| 7 | robots.txt 网络错误被当「无限制」放行，与「保守拒绝」文档及 compliance 口径矛盾 | `crawl/robots.py` `_load`/`allow` |
| 8 | XPath 选择器源被自动合规检查误拒（仅 cssselect，引擎支持 XPath） | `crawl/compliance.py` `_selector_check` |
| 9 | 归属 DS 的已批准源改名即被打回重新审批（强制收拢 allowed_domains 副作用被判敏感） | `crawl/routes.py` `_resolve_data_source_link` |
| 10 | 列表/sitemap/整站循环对单页网络错误无容错（详情循环有）→ 单页超时整轮 error | `crawl/engine.py` list_page/sitemap/whole_site |
| 11 | update 对 fetch/parse/schedule 子键无 create 同源钳制，坏值打爆运行与调度 | `crawl/source_store.py` update |
| 12 | 配置快照脱敏漏剥 `fetch.proxy` 内嵌代理凭据（userinfo 原样进每 run 一份的快照） | `crawl/versioning.py` |

#### P2 — 可缓

- whole_site 命中率 >100% 致漂移判定失效（list_hit+content_hit 各计页）`crawl/drift.py`
- sitemap 全量 URL 列表一次性物化进内存 `crawl/engine.py`
- as-of 影子表名 `__asof_{id}` 非请求唯一，并发查询碰撞 `crawl/asof.py`
- `run_auto_check` 无整体超时（docstring 声称「带超时」不实）`crawl/compliance.py`
- `incremental`/`extract_config_id`/`fields` 三个死配置键（to_rag 之外的补充）
- 批量导入每行深拷贝整个 Tenant.config + 新 session，O(N²) `crawl/data_source_routes.py`
- fetcher `_decode_response` 与 parser `decode_html` 两套解码实现重复
- preview 不跑 `_resolve_data_source_link`，预览与正式运行授权域名口径不一致
- SSRF 对裸 IPv6 / 尾点域名边缘绕过 `crawl/security.py`

### 🖥️ 前端 UI 侧

#### P0（本轮已修）

- **保存采集源无错误处理**：`SourceFormModal.vue` submit 只有 try/finally 无 catch → 失败静默、可能重复创建草稿。
- **批量删除口径自相矛盾**：`SourcesView.vue` 批量删除无状态门槛（单条限定 approved 仅超管）；后端 403 兜底所以非越权，但编辑器批量删 approved 源 → 静默部分失败、sel 清空无提示。

#### P1 — 应修

- 数据源列表无 loading/error 态（loading 从未置 true、catch 静默）`stores/dataSources.js`
- 闭环开关首屏显示错误（loadAll 不含 loadCrawlConfig → 恒显示「已关闭」）`stores/sources.js`
- 「数据源」一词同页指两个实体（台账 sds_* vs 落库 ds_*），术语需统一
- 批量启停确认文案与实做不符（只动 approved 行）
- saveSource 成功后 loadAll 连带报失败（loader 不 catch）
- 新模块表单无域名/URL 校验（旧模块有 SSRF 前端拦截，强度断档）

#### P2（摘录）

- 死代码：SourceCard/VersionTable/MetricTable 三组件零引用；store 死导出（loadSource/isAdmin/linkedSources）；icons.search；SourcesView 死 emit；App.vue toggleSidebar 死函数
- 全库无 ESC 关闭；纯图标按钮缺 title/aria；硬编码 `#889` 不走设计令牌；快照表格长 JSON 撑破布局；Dashboard 配额 `remaining:null ≤ 0` 误判已用尽；深度链接后编辑可能打开「新建」
- 采集源表格无分页（数据源模块有客户端分页，策略不一致）

### 🔩 跨面事实

- **数据源管理模块（sds_*）零 pytest**：18 个 `test_crawl_*` 全是旧链路，新模块只有未入库的 `/tmp/ws_site/smoke_ds.py`。最大测试盲区。
- **前端工程无 lint/单测脚本**：`frontend-crawl/package.json` 只有 dev/build/preview。
- ~~文档已知待办仍成立：黑名单重定向链未拦、任务历史无分页。~~ ✅ **两条都已修**（2026-09-24 订正）：
  **黑名单重定向链事前拦** = `crawl/fetcher.py::_hook_response`（`:327`，B10 —— 每跳响应先看 `Location`
  目标主机是否命中黑名单，命中即不跟随，**目标域名一个请求都不会发出去**）
  + `_raise_on_blacklist`（`:349`）逐跳兜底；
  **任务历史分页** = `crawl/routes.py::list_crawl_tasks`（`:1577`，`page` / `page_size`，上限 500，返回 `{items, total}`）。
  ⛔ 别照这句去找「没分页」「没拦重定向」的活干。

### 建议下一步（优先级）

1. 抽取链路配额门槛（P1#4，小改）
2. 配额并发双花（P1#5）
3. 数据源模块补 pytest
4. host 端口口径统一（P1#6）+ robots 保守拒绝（P1#7）—— 两个合规一致性

### 修复记录

| 日期 | 项 | 改动 |
|---|---|---|
| 2026-08-30 | P0#1 | engine.py 抓取器 close 移入 try/finally |
| 2026-08-30 | P0#3 | persist.py/versioning.py 表名标识符白名单校验 |
| 2026-08-30 | P0#4 | 两 store 读改写包锁（锁变真锁） |
| 2026-08-30 | 前端 P0 | SourceFormModal submit catch；SourcesView 批量删除状态过滤 + 数量反馈 |
| 2026-08-30 | P1#4 | 抽取链路配额门槛：`_read_crawl` 配额耗尽拒绝 + `fetch_budget` 透传（orchestrator 新增透传） |
| 2026-08-30 | 前端 P1 | `loadAll` 改 allSettled + 补 `loadCrawlConfig`（闭环开关首屏正确、写成功后刷新失败不再误报） |

---

<!-- ⬇️ 合并自 `docs/crawler-production-gaps.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## 爬虫板块生产就绪 + 用户体验评估（2026-08-30）

来源：结合 `docs/archive/crawler-capability-report.md` 审计结论 + 本轮生产就绪核实（metrics/告警/重试/备份/部署实测）。

### 一、上生产缺什么

#### P0 — 上线门槛（不做会出事）

| # | 缺口 | 现状 | 后果 |
|---|---|---|---|
| 1 | 任务硬失败无告警 | `crawl/runner.py` 异常路径只写任务行 error；漂移告警仅覆盖选择器命中率（`crawl/drift.py`） | 站点宕/反爬拒绝/超时 → 无人知晓，数据静默中断 |
| 2 | 调度无重试/退避 | `crawl/scheduler.py` 每分钟 tick，一次瞬时错误直接判 task error | 目标站抖动一次 = 丢一批数据 + 告警疲劳 |
| 3 | 调度器进程内、无分布式锁 | 定时调度跑在 app 进程内，无 Redis/DB 锁 | 扩 2 个 worker 双触发；单实例 = 单点 |
| 4 | 无备份/恢复方案 | 无定时 DB/文件备份、无恢复演练 | 数据全丢无兜底 |

#### 本轮 P0 修复记录（2026-08-30，commit f9ef640）

| # | 修复 | 落地 |
|---|---|---|
| 1 | 任务硬失败告警 | `runner._send_failure_alert`：仅**终局失败**（`status=error 且未布防自动重试`）发告警 → 瞬时失败自动重试不骚扰、重试成功后无重复告警；复用 drift 同款告警链路（盖 rule_id=`crawl_failure` / task 元数据 → add_history），Quota/取消天然不发。源配置新增 `alerts`（enabled/channels），前端 SourceFormModal 步骤⑥「告警」页配置 |
| 2 | 调度重试/退避 | `runs_store.finish_run` 折入 retry 决策：`next_retry_at = now + min(base·2^(n-1), cap)`（默认 base 120s / cap 1800s / max 3 次，`CRAWL_RETRY_*` 可配）；`is_retryable_error` 仅对 `schedule`/`schedule_retry` 且不含 配额/不存在/非法 等终局标记；`crawl_runs` 新列 `retry_count`/`next_retry_at`（迁移 `a5b6c7d8e9f0` + `ensure_crawl_run_retry_columns` 幂等补列）；前端 TasksView 失败行「待重试 HH:MM」徽标 + 抽屉重试次数 |
| 3 | 分布式锁 | 新建 `crawl/locks.py`：MySQL advisory lock（GET_LOCK）独立 NullPool 引擎（不能复用 `get_meta_engine`——pool_recycle 会静默丢锁）+ SQLite 回退进程内锁；调度器 `_tick` 用 `crawl:scheduler:{tenant}` 锁（timeout=0）多实例单 tick；`launch_run` 用 `crawl:run:{tenant}:{sid}` 锁（timeout=5s）+ DB `find_active_run` 单飞（>24h 视为崩溃残留→标记失效放行）；调度器每日 `mark_stale_runs` 清扫（排除本进程正跑） |
| 4 | 备份/恢复 | 新建 `scripts/backup.py`：mysqldump（`--single-transaction`，凭据走 `MYSQL_PWD` 不进 argv）+ sqlite `.backup` API + data/ 打包（排除 models/chroma*/logs/mysql/hugging*）；`*.tmp → os.replace` 原子落盘；`.backup.lock` 防并发；`--restore` 拒绝在线恢复（需 `--force`）；`background.run_backup` 每日定时（`BACKUP_ENABLED` 门控，`data/.last_backup` 防同日重复）；恢复流程见 `docs/backup-recovery.md` |

验证：`/tmp/ws_site/smoke_p0.py` 39 项全过（重试布防/backoff 指数/耗尽终局/claim 原子/互斥锁/stale 清扫/告警安全返回/备份幂等）；`smoke_dash.py` + `smoke_ds.py` 回归全过；live MySQL `crawl_runs` 已确认新列 + 新代码启动日志无锁告警。

#### P1 — 重要（本轮 2026-08-30 全部落地，commit f9ef640）

| # | 缺口 | 落地 |
|---|---|---|
| 5 | 可观测性 | `utils/tracing.py` ContextVar trace_id（JSON 日志 `"trace_id":"run-N"`，任务间不串扰）；`crawl/metrics.py` 新增 5 指标：`crawl_run_duration_seconds` Histogram（p95 告警阈值）、`crawl_runs_total{status}` Counter（失败事件打点；status 原值透传，含 `partial`/`empty` —— 折进 success 会让「没抓全/没抓到」在监控面冒充正常）、`crawl_run_hit_rate` Gauge、`crawl_running_sources` / `crawl_queue_depth` Gauge（label tenant/source）；runner `_execute_run` finally 收尾 + scheduler `_tick` 统计跳过的源数入队深；`CRAWL_METRICS_ENABLED=false` 全 no-op |
| 6 | 反爬自适应 | `crawl/anticrawl.py`：`AntiCrawlBlocked`/`SourcePaused` + `pause_source`/`is_source_paused`（runtime `anti_crawl` 存 Tenant.config，零迁移）；engine `_get` 对 403/429 固定退避（`CRAWL_ANTICRAWL_BACKOFF_SECONDS`，**0 或 30 的 `x or 60` 吞 0 坑已修**）+ 连续 `CRAWL_ANTICRAWL_PAUSE_THRESHOLD` 次抛阻断；runner `_execute_run` 捕获 → status=error「反爬自动暂停」+ 异步告警（rule_id=`crawl_anticrawl_pause`）；`launch_run` 公共闸 `assert_source_active` 定时+手动全拦（409）；scheduler 跳过暂停源计队深；extraction `_read_crawl`/`orchestrator._run_one` 兜底；超管 `POST /sources/{id}/resume`；预览不持久化暂停 |
| 7 | 内容质量护栏 | `crawl/quality.py`：`evaluate_quality`（fetched>0 且 produced==0→`empty`、平均文本 < `CRAWL_QUALITY_MIN_TEXT_LEN`→`low_text`、内容 hash 去重率 > `CRAWL_QUALITY_MAX_DEDUP_RATIO`→重复页、`ratio` 口径默认关）+ `record_quality` 连续 `CRAWL_QUALITY_CONSECUTIVE` 次全空才闩锁告警（rule_id=`crawl_quality`，drift 同款闩锁）；`crawl_runs` 新列 `quality_flags`（迁移 `b6c7d8e9f1a2` + `ensure_crawl_run_quality_columns` 幂等）；任务行 status 保持 success 不误判 |
| 8 | 新版块零测试 + 前端无质量闸 | 后端：`tests/test_crawl_data_source.py`（store 全方法 + 路由层 CRUD/批量导入/SSRF 黑名单 400/viewer 403）；前端：`frontend-crawl/` ESLint 9 flat config（`eslint.config.mjs`）+ vitest 单测（`parseMetrics` 纯函数 7 用例）+ `npm run lint/test/build` 三脚本；CI 新增 `frontend-crawl` job（npm ci → lint → test → build → **`git diff --exit-code -- src/octoever/static/crawl-dist/` 提交产物一致性硬闸，绝不用 `\|\| true`**）；Makefile 加 `frontend-crawl-{lint,test,build}` |
| 9 | 配额/磁盘无预警 | `background.run_usage_patrol`：分布式锁 `crawl:usage_patrol`（timeout=0 多实例收敛）+ 等 60s 启动延迟；配额 `CRAWL_QUOTA_WARN_PCT`% 越线告警（key 带租户+日期）、磁盘分区级 `shutil.disk_usage` `CRAWL_DISK_WARN_PCT`% 越线告警（key 平台级+日期），去重落 platform_settings；rule_id=`crawl_quota_warn`/`crawl_disk_warn`；`/crawl/usage` 返回 `patrol` 块（磁盘用量+预警阈值）供前端进度条；`CRAWL_PATROL_CHANNELS` 空=不告警 |

前端最小 UI：SourceCard「已暂停至 HH:MM」徽标（客户端过期即隐，同服务端惰性恢复口径）、TasksView「空产出」质量徽标+抽屉质量行、UsageView 配额/磁盘进度条（越过阈值变色）。

验证：`tests/test_crawl_metrics.py`/`test_crawl_anticrawl.py`/`test_crawl_quality.py`/`test_crawl_usage_patrol.py`/`test_crawl_data_source.py` 全过（含 **engine 详情页 `except Exception` 不吞 `AntiCrawlBlocked`**、`x or 60` 吞 0、`launch_run` 对 paused 源抛 SourcePaused、extraction 兜底、磁盘去重 key 平台级）；crawl 全量回归 + `/tmp/ws_site/smoke_p0.py` 39 项 + `smoke_dash.py`/`smoke_ds.py` 全过；live `/crawl/usage` 已见 `patrol.disk.pct=85.7` 越过 85% 预警线 → 前端 UsageView 磁盘条琥珀色。

#### P2 — 增强（2026-08-30 四组全做，commit f9ef640；②a 任务历史分页 commit a53aef9；②b 零停机发布编排演练见 docs/zero-downtime-deploy.md）

| 组 | 落地 |
|---|---|
| A 后端健壮性 | whole_site 命中率 >100% 修（`list_total` 每页 +1、正文/出链命中互斥不再同时 +2）；`run_auto_check` 整体超时（`CRAWL_AUTO_CHECK_TIMEOUT_SECONDS` 默认 60s，py3.11 下 `TimeoutError` 走既有 `except Exception → reject`）；sitemap 全量物化改生成器（lxml `iterparse` 事件流 + `el.clear()`，大 sitemap 不驻留 DOM/URL 列表）；as-of 影子表名加 `request_token` 唯一化（并发 DROP 不再互踩）；两套解码收口 `parser.decode_html`（fetcher 从 Content-Type 取 declared）；死配置键 `fields/extract_config_id/incremental` 三写 + 白名单删净；批量导入 O(N²) 改 `create_batch`/`add_url_batch` 单写批方法 |
| B 采集正确性 | 黑名单重定向链拦截（httpx `resp.history` 逐跳 host 命中即 `BlacklistBlocked` → blocked 计数不计重试，B1）；SSRF 裸 IPv6 / 尾点域名 / IPv4-compatible IPv6（`packed[:12]==\0*12` 门控，B2）；preview 与正式运行同授权口径（先 `_resolve_data_source_link` 再校验，B3） |
| C 前端清理 | 删 `SourceCard/VersionTable/MetricTable` 3 死组件 + 死导出/死图标；**P1「已暂停至 HH:MM」徽标迁入 SourcesView 表格状态列**（补 P1 的账）；全局 `v-escape` ESC 关闭 8 弹窗 + 关闭按钮 `title="关闭"`；采集源表格分页；Dashboard 配额 `null<=0` 误判三分支；颜色令牌 `--c-hint` + 快照 JSON 换行；表单死键字段删除（与 A 组同删） |
| D 生产交付 | 快照脱敏补齐 proxy/proxies userinfo（`urlparse` 剥 `user:pass@` 保留 host[:port]，D1）；优雅关闭 `drain_inflight_runs(30)` + `_execute_run` CancelledError 按 cancelled 回写（D2）；根路径 `/healthz` 存活探针（不查 DB，编排 liveness 用，D3）；secrets 明文折衷文档（D4） |

- **secrets 明文是设计折衷，非待办**：源配置 `fetch.headers/proxy/cookies/login` 需引擎运行时真值，明文存 meta 库，生产依赖库文件权限；快照与 API 返回均已脱敏（cookies/login 置空占位、敏感头键剥离、proxy userinfo 剥除）。
- **零停机发布编排已演练（②b）**：`scripts/rollout_rehearse.py` 双 worker（8111/8112）并发触发同一源 → 恰好 1×200 + 1×409（跨进程单飞守卫 = `distributed_lock` + `find_active_run`）；SIGINT 持有在跑任务的 worker → 任务排干为 success、另一实例 /healthz 仍 200。运维手册见 docs/zero-downtime-deploy.md。
- 剩余待办：任务历史分页已做（②a，commit a53aef9）；零停机**编排演练已做**（②b）。

#### 已达标（不用重做）

- 安全基线：SSRF/域名黑名单/表名注入白名单/越权守卫 已扎实（含 007936b 授权域名、本轮 safe_table_name + B2 裸 IPv6/尾点域名）
- 数据生命周期：原始 HTML 7 天 TTL、快照 TTL、asof 影子表清理 均有
- 交付可用：`/healthz` 存活探针 + 优雅关闭排干在跑任务（D2/D3，compose readiness 仍接 `/api/v1/health`）；零停机演练 ②b 通过（单飞守卫跨进程 + SIGINT 排干）
- Alembic 迁移在；CI（ruff + mypy + pytest + docker build + **frontend-crawl 前端闸**）齐
- 18 个 `test_crawl_*` 覆盖核心引擎（persist/security/quota/drift/batch/whole_site/templates…）+ 本轮 5 个新测试文件

### 二、用户体验 / 认知成本诊断

**病根：运维功能模型平铺给了业务用户。**

#### 三个实证

1. **「数据源」名词三撞车**：侧边栏同时有 数据源管理（台账 sds_）、采集源管理、任务历史，采集源里还有「落库数据库（NL2SQL）」输出目标 → 用户看到两个「数据源」入口，不知道谁管谁。
2. **三套正交状态**：一行采集源上 状态pill（草稿/待审批/已批准）× 启用开关 × 最近运行 三个互不相关维度。
3. **五步向导全程高级参数**：新建要懂 类型/种子URL/允许域名/robots/限速/并发/XPath/cron/黑名单/配额/原始HTML保留 —— 运维词汇表。

#### 三个推高门槛的设计选择

- 审批流（新建→提交→审批→批准→启用）：单管理员自服务场景 = 纯摩擦
- 归属数据源联动（先建台账才能归属）：业务用户无「台账」心智
- 模板不是默认路径：空白向导是主按钮，6 个模板藏二级弹窗

#### 修复方向（可落地）

| 方向 | 做法 | 收益 |
|---|---|---|
| A. 两级界面 | ✅ 已落地（1d4da14）：新建默认「简单模式」：粘 URL → 自动识别（POST /crawl/detect）→ 保存；XPath/cron/黑名单/配额/raw retention 收进「高级模式」折叠 | 认知成本砍 70% |
| B. 模板优先 | ✅ 已落地（1d4da14）：顶栏新建默认弹模板市场（含「直接新建」跳简单模式）；自动识别按 URL 推荐模板可一键应用回填；空态引导卡补模板入口 | 起步即落地 |
| C. 术语收敛 | 「数据源」只留一个：台账→站点档案、落库→输出目标、采集源→采集任务 | 消灭最大歧义源 |
| D. 状态合并 | ✅ 已落地（384fe06）：非超管只见「运行中/已停止/异常」折叠态（审批/启用细节灰色小字后缀），启用开关列仅超管显示 | 列表一眼看懂 |
| E. 引导 | ✅ 已落地（384fe06）：采集源/站点台账空态给「这样开始」三步示例（含域名 code 提示） | 降低首跑失败 |
| F. 角色折叠 | ✅ 已落地（1cb8382）：超管驾驶舱开关可关审批流，合规通过即自动批准（复用 platform_settings 机制） | 单用户场景去重 |

### 建议下一步（优先级）

> 修复方向 A-F **已全部落地**：**A 简单模式 + B 模板优先**（1d4da14）、**C 术语收敛**（86380ee）、**D 状态合并**（384fe06）、**E 引导**（384fe06）、**F 角色折叠**（1cb8382）。本节诊断的体验瓶颈均已消除，无剩余方向项。

1. **P2 收尾**：任务历史分页（②a，commit a53aef9）与零停机发布编排演练（②b，scripts/rollout_rehearse.py 双 worker 并发单飞 + SIGINT 排干全过）均已完成 —— 见 docs/zero-downtime-deploy.md
