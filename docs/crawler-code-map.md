# 爬虫模块后端代码地图

> 目的：给后续开发/排查的人一张「后端代码在哪、各文件干什么、一次运行怎么走」的导航图。
> 适用范围：`src/octoever/crawl/`（约 4200 行）。前端独立工程在 `frontend-crawl/`，不在此文档范围。
> 更新日期：2026-08-30（对应 commit 007936b）

## 0. 一眼总览

```
crawl/
├── routes.py        对外 HTTP 端点（616 行，最厚）
├── runner.py        统一运行启动器（手动端点与调度器共用入口）
├── engine.py        抓取引擎 —— 核心中的核心
├── fetcher.py       网络层（httpx / 重试 / 代理 / Cookie / 自定义头）
├── renderer.py      JS 渲染（playwright）
├── parser.py        解析器（CSS / XPath 自动识别 + 翻页 + 字段映射）
├── orchestrator.py  多源并发批量（ResizableSemaphore）
│
├── compliance.py    提交审核自动检查（结构 / robots / 可达性 / 选择器）
├── security.py      SSRF 防护 + 全局黑名单子域同判 + 授权域名归一化
├── robots.py        robots.txt 解析 + 运行时尊重
├── metrics.py       抓取统计计数
│
├── persist.py       落库（建表/补列幂等 + 冲突策略 + 版本快照 + 闭环接线）
├── versioning.py    crawl_versions 不可变快照（恢复/删除/TTL）
├── asof.py          as-of 时间回溯（NL2SQL 影子表 __asof_{ver}）
├── export.py        任务结果导出 CSV（BOM + 公式注入防护）
├── runs_store.py    crawl_runs 任务表读写
│
├── scheduler.py     定时调度（daily / cron 命中触发）
├── cronviz.py       cron 可视化（describe + 未来命中扫描）
├── settings.py      闭环联动有效值（meta 库覆盖 > env 默认）
├── quota.py         每日抓取配额
├── usage.py         资源大盘只读聚合
├── templates.py     6 类预置源模板
├── drift.py         漂移告警评估
└── source_store.py  采集源状态机 + 存取层（配置存 Tenant.config JSON）
```

---

## 1. 入口 & 对外 API —— routes.py

对外**所有** HTTP 端点都在 [routes.py](src/octoever/crawl/routes.py)（616 行）。按功能分：

| 端点（前缀 `/api/v1/crawl`） | 作用 |
|---|---|
| `GET/POST /sources`、`PUT/DELETE /sources/{id}` | 采集源 CRUD |
| `POST /sources`（draft）、`POST /sources/{id}/submit` | 提交审核 → 同步跑 `run_auto_check` → pending_approval / rejected |
| `POST /sources/{id}/approve`、`/reject` | 超管两级审批 |
| `POST /sources/{id}/run` | 立即抓取（走 runner） |
| `POST /sources/{id}/stop` | 终止运行中任务（cancel_event 置位） |
| `POST /preview` | 试抓预览（跳过审批门槛、不写原始 HTML、小样本） |
| `GET /tasks`、`GET /tasks/{id}`、`POST /tasks/{id}/stop`、`GET /tasks/{id}/export` | 任务历史 / 详情 / 终止 / 导出 CSV |
| `GET /versions`、`POST /versions/{id}/restore`、`DELETE /versions/{id}` | 版本快照 |
| `GET /config`、`PUT /config/extraction_link` | 运行配置 + 闭环联动运行时开关（仅超管） |
| `GET /quota`、`GET /usage`、`GET /templates` | 配额用量 / 资源大盘 / 模板市场 |

**审批状态机**（source_store.py 定义常量）：
`draft → (submit) → auto_check → pending_approval → (approve) approved / (reject) rejected`，rejected 可重新提交。

---

## 2. 抓取核心执行链

### 2.1 runner.py —— 统一运行启动器

[runner.py](src/octoever/crawl/runner.py) 是「一次抓取」的统一入口，**手动端点与调度器共用**：
`task_id = crawl_runs.id` 串起血缘（任务记录 → 版本快照 → 落库表）。

```
launch_run(source, tenant, trigger, fetch_limit)
  ① runs_store.start_run()  → 写 crawl_runs 行(status=running, trigger=manual|schedule) → run_id
  ② 置 _run_state（并发守卫；运行中 → 不重复启动）
  ③ asyncio.create_task(_execute_run(...))

_execute_run:
  items = run_crawl(source, stats=stats)        # engine.py
  record_run(source, stats)                      # drift.py 漂移评估
  persist_crawl_results(...)                     # persist.py 落库+快照+可查性
  runs_store.finish_run(...)                     # 回写 status/fetched/produced/error
```

### 2.2 engine.py —— 抓取引擎（核心）

[engine.py](src/octoever/crawl/engine.py)（415 行）核心函数 `run_crawl(source, ...)`，一次运行内完成：

- **种子展开**：遍历 seeds → 列表页 → 详情页（`list_page`/`sitemap`/`api` 类型）
- **运行时合规红线**（`_may_fetch`）：
  1. 授权域名硬校验（`_allowed` → `host_in_allowed`，子域同判）
  2. 全局域名黑名单（`is_blacklisted_host`，任何源不可越界）
  3. robots.txt 尊重（`RobotsChecker`）
- **反爬**：限速 `rate_per_min`、代理池、静态 Cookie、表单登录、可选 JS 渲染
- **配额预算**：`fetch_budget` 快照，跑满优雅截断 + `quota_hit`
- **失败隔离**：单 URL 失败不中断；`stats["failed_urls"]` 收集 → 任务详情展示
- **漂移评估**：产出率与历史对比，异常连续触发告警

### 2.3 网络 / 渲染 / 解析

| 文件 | 要点 |
|---|---|
| [fetcher.py](src/octoever/crawl/fetcher.py) | httpx AsyncClient；跟随重定向；重试策略；`fetch.headers` 自定义请求头；代理池轮换 |
| [renderer.py](src/octoever/crawl/renderer.py) | playwright 无头渲染（`render` 配置项） |
| [parser.py](src/octoever/crawl/parser.py) | 解析器 `_select` 自动识别 CSS / XPath；翻页规则；字段映射抽取；产出 `{ref, url, title, content, ...}` |

### 2.4 orchestrator.py —— 多源并发批量

[orchestrator.py](src/octoever/crawl/orchestrator.py) 的 `run_crawl_batch`：多源并发抓取，复用 `ResizableSemaphore` 控并发；单源失败隔离（不影响其他源）；跨源 ref 去重。

---

## 3. 合规 / 安全 / 反爬

| 文件 | 要点 |
|---|---|
| [compliance.py](src/octoever/crawl/compliance.py) | `run_auto_check(source)` 同步四项：① 结构（种子⊆授权域名、URL 合法）② robots.txt ③ 种子可达性 ④ 选择器命中（list_page 才有）。任一失败 → rejected + 原因 + `last_check` 明细。**注意：这是源配置自洽性校验，与角色无关，超管同样被拦** |
| [security.py](src/octoever/crawl/security.py) | SSRF 防护 `find_internal_targets`（内网/环回/保留段/内网后缀，由 `CRAWL_ALLOW_INTERNAL_TARGETS` 开关控制）；全局黑名单 `is_blacklisted_host`（**子域同判**：`example.com` 封 `sub.example.com`）；`bare_domain` + `host_in_allowed`（授权域名归一化 + 子域匹配，2026-08-30 修复） |
| [robots.py](src/octoever/crawl/robots.py) | `parse_robots` / `robots_allows`（最长前缀 + Allow 覆盖同级 Disallow）/ `RobotsChecker`（按 origin 缓存，供运行时逐 URL 判定）；`domain_of` / `origin_of` 工具 |
| [metrics.py](src/octoever/crawl/metrics.py) | 抓取计数：fetched / list / detail / skip / error 等 |

---

## 4. 数据落库 & 版本

| 文件 | 要点 |
|---|---|
| [persist.py](src/octoever/crawl/persist.py) | `persist_crawl_results`：解析 output 配置（`target_table` 默认=源 ID、`datasource_id` 空=空间默认库、`conflict_strategy` ∈ skip/overwrite/append）；建表/补列幂等（复用 versioning `build_typed_table` + 幂等 ALTER ADD）；写快照；**闭环联动**：`effective_extraction_link()` 为真时 `_ensure_crawl_landing_queryable`（自动注册数据源 + schema 索引 → NL2SQL 立即可查） |
| [versioning.py](src/octoever/crawl/versioning.py) | `crawl_versions` 不可变快照：`record_snapshot`（每次落库）；详情 / 超管恢复（upsert 回落库表）/ 删除；TTL 每日清理 |
| [asof.py](src/octoever/crawl/asof.py) | **as-of 时间回溯**：NL2SQL 问数页选版本快照 → pipeline Step 7b 局部 `exec_sql` 改写指影子表 `__asof_{ver}`；不碰 `gen_result.sql` / 缓存 / 历史；影子表零残留 |
| [export.py](src/octoever/crawl/export.py) | 任务结果导出 CSV：`run_rows_csv`（BOM + Excel 公式注入防护 + max_rows） |
| [runs_store.py](src/octoever/crawl/runs_store.py) | `crawl_runs` 任务表：`start_run` / `finish_run` / `list_runs(tenant, source_id, limit)` / `get_run`；配额 `_sum_fetched_today` |

**数据模型**：`crawl_runs`、`crawl_versions` 定义在 [models/crawl.py](src/octoever/models/crawl.py)，迁移在 [alembic/versions/](alembic/versions/)；采集源配置存租户 `Tenant.config` JSON（不建表）。

---

## 5. 调度 & 配置 & 运维

| 文件 | 要点 |
|---|---|
| [scheduler.py](src/octoever/crawl/scheduler.py) | `CrawlScheduler`：60s tick；扫 approved+enabled 源；`daily`（hour 整点）或 `cron`（复用 `utils/cron.py::cron_match`）命中 → `launch_run(trigger="schedule")`；`_last_triggered` 内存防同分钟双跑；懒启动（首次 API 命中 start） |
| [cronviz.py](src/octoever/crawl/cronviz.py) | cron 可视化：`describe`（人话）+ `next`（未来 366 天命中扫描） |
| [settings.py](src/octoever/crawl/settings.py) | 闭环联动**有效值**：`effective_extraction_link()` = meta 库 `platform_settings` 覆盖 > env `CRAWL_EXTRACTION_LINK`；`set_extraction_link` 写持久化 |
| [quota.py](src/octoever/crawl/quota.py) | 每日抓取配额：`CRAWL_QUOTA_DAILY_PAGES`（0=不限）；`runs_store._sum_fetched_today` 本地自然日累计；引擎预算快照启动拒接 → 429 |
| [usage.py](src/octoever/crawl/usage.py) | 资源大盘只读聚合：近 14 天（`func.date`）、按源排行、快照数、磁盘占用 |
| [templates.py](src/octoever/crawl/templates.py) | 6 类预置源模板：`source` 与表单同构，直接回填 |
| [drift.py](src/octoever/crawl/drift.py) | 漂移告警：产出率 vs 阈值连续 N 次触发，通知渠道 |

---

## 6. 一次「立即抓取」的执行链路

```
POST /api/v1/crawl/sources/{id}/run
  → routes.py
      → runner.launch_run()
          → runs_store.start_run()          # 写 crawl_runs 行（status=running）
          → engine.run_crawl()              # 抓取+解析
              → fetcher.py                  # 网络（httpx / 代理 / Cookie / 头）
              → renderer.py                 # 需要时 JS 渲染
              → parser.py                   # CSS / XPath 解析 + 字段映射
              → security/robots 每 URL 判定   # 授权域名 / 黑名单 / robots
          → drift.record_run()              # 漂移评估
          → persist.persist_crawl_results() # 落库 + 版本快照
              → versioning.record_snapshot()
              → [闭环开] _ensure_crawl_landing_queryable()  # 注册数据源 + schema 索引
          → runs_store.finish_run()         # 回写 status / fetched / produced / error
```

## 7. 关键配置项（env）

| 环境变量 | 默认 | 用途 |
|---|---|---|
| `CRAWL_ALLOW_INTERNAL_TARGETS` | `False` | SSRF 防护开关（True=自托管内网采集放行） |
| `CRAWL_SNAPSHOT_TTL_DAYS` | `30` | 版本快照保留天数（0/负=永久） |
| `CRAWL_DOMAIN_BLACKLIST` | `""` | 全局域名黑名单（逗号分隔，子域同判） |
| `CRAWL_QUOTA_DAILY_PAGES` | `0` | 每日抓取配额（0=不限） |
| `CRAWL_EXTRACTION_LINK` | `False` | 闭环联动 env 默认值（meta 库运行时开关可覆盖） |

## 8. 排查常用入口

- **看一次抓取失败原因**：`GET /crawl/tasks/{id}` → `error` / `failed_urls` / `fetched` / `produced`
- **看提交为何被拒**：`GET /crawl/sources/{id}` → `reject_reason` + `last_check.items[]` 明细
- **看闭环联动当前状态**：`GET /crawl/config` → `extraction_link`（有效值）；超管在驾驶舱滑动开关切换
- **看定时任务是否触发**：`GET /crawl/tasks?trigger=schedule`；`cronviz` 描述下一个命中时间
