# 公网数据爬虫模块设计草案

> 状态：设计草案 ｜ 日期：2026-08-29 ｜ 定位：数据供给层
> 背景：平台已有「治理层（抽取引擎）+ 消费层（NL2SQL/RAG 问答）」，缺「供给层」——公网数据从哪来。本草案回答：爬虫怎么加、怎么接线、缺什么功能、合规红线。
>
> ⚠️ **本文为历史设计草案，部分决策已被实现阶段修订**（2026-08-31 标注）：① D4 已改——不再复用 `ExtractionScheduler`，独立 `CrawlScheduler`（同构镜像，cron 匹配收口共享 `utils/cron.cron_match`）；② 爬虫与抽取引擎默认解耦（`CRAWL_EXTRACTION_LINK=False` 独立模式，非「爬虫=抽取引擎新源类型」）；③ `to_rag` 死配置键已全链路移除（见下 D6/§4.4/§10）。其余设计（状态机/合规红线/审批/快照）与实现一致。

## 1. 核心判断：闭环的后半程已经建好

```
公网 → 爬虫(供给,全新) ──①──→ 抽取引擎(治理,已有) ──→ 落库成表 ──②──→ 租户数据源 ──→ NL2SQL/RAG 问答(消费,已有)
        获取数据                    结构化数据                    注册可查                解读数据
```

三层闭环成立。**治理层和消费层不用重建**——抽取引擎已经把「DB/文件 → LLM 结构化 → 落库成表」完整做完了。爬虫真正的价值是当抽取引擎的**新数据源（供给方）**，而不是再做一个孤立系统。

### 为什么这个判断成立（代码依据）

- 抽取引擎输入契约是「数据源 → `[{ref, content}]`」：[engine_sources.py:128-142](../../src/octoever/extraction/engine_sources.py#L128-L142) 的 `_read_source` 返回 `[{ref, content}, ...]`，`ref` 就是溯源串（`db:{table}:{pk}` / `file:{name}` / `dir:{path}`）。
- 抽取引擎输出契约是「结构化 → 落库成表」：[engine_persist.py:15-162](../../src/octoever/extraction/engine_persist.py#L15-L162) 的 `_save_results_to_db` 自动建 `target_table`，**第一列就是 `source_ref`（血缘已是一等公民）**，且 `conflict_strategy=skip/overwrite/append` 按 `source_ref` 去重——天然支持增量更新。
- 调度/并发/审核/预算全部内置：`ExtractionScheduler`（once/hourly/daily/weekly/cron + 重叠保护 + 补齐）、`ResizableSemaphore` 并发、`engine_review._trigger_review` 审核门、`engine_budget` 预算门。

**结论**：爬虫只要产出 `[{ref, content}]`，整个治理链（抽取 → 审核 → 预算 → 落库 → 可查）白嫖。

## 2. 总体架构

### 2.1 新增模块：`src/octoever/crawl/`

爬虫是独立领域（抓取/解析/robots/代理），单独成模块，但**只通过一处接口**与现有系统耦合：

```
crawl/
  __init__.py
  source_store.py      # CrawlSource 采集源 CRUD（一等实体）
  engine.py            # 爬取引擎：fetch + parse + dedup + robots + 限速 → [{ref, content}]
  fetcher.py           # httpx 异步抓取、重试退避、代理、UA 轮换
  parser.py            # HTML→markdown、CSS 选择器、噪音剔除、编码修复
  robots.py            # robots.txt 解析与尊重、域白名单
  drift.py             # 选择器命中率检测 → 布局漂移告警
  compliance.py        # PIPL 敏感字段标记（对接 review 门）
```

### 2.2 接线点（只改 3 处现有代码）

| # | 位置 | 改动 |
|---|---|---|
| ① | [engine_sources.py:131](../../src/octoever/extraction/engine_sources.py#L131) | `_read_source` 加 `src_type == "crawl"` 分支 → `_read_crawl(source)` |
| ② | [engine_persist.py:18-22](../../src/octoever/extraction/engine_persist.py#L18-L22) | `_save_results_to_db` 支持 `exec_settings.datasource_id` → `get_connector(tenant_id, datasource_id)`，让抽取结果落到指定数据源 |
| ③ | 任务创建/落库后 | 结果落库的库若未注册为租户数据源 → 自动注册（`DatasourceStore.create`）+ 触发 schema 索引（`ensure_schema_indexed`），NL2SQL 才查得到 |

其余全部复用。

## 3. 数据模型

### 3.1 `CrawlSource`（一等实体，新增）

与 `DatasourceStore`（[datasource_store.py](../../src/octoever/utils/datasource_store.py)）并列，存 `Tenant.config["crawl_sources"]` JSON：

```json
{
  "id": "cs_xxxx",
  "name": "公安通报",
  "status": "approved",                    // draft → auto_check → pending_approval → approved / rejected
  "approved_by": "", "approved_at": "",    // 超管审核人/时间
  "enabled": true,
  "type": "list_page",               // list_page | single_page | sitemap | api | whole_site
  "seeds": ["https://example.gov/cases"],
  "allowed_domains": ["example.gov"],   // 合规红线：只抓授权域
  "respect_robots": true,
  "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",  // 默认=真实桌面 Chrome UA（唯一事实源 crawl/ua.py；站点/源可显式覆盖）
  "fetch": {"rate_per_min": 30, "timeout": 15, "proxy": "", "retry": 2, "render": ""},
  "parse": {"selector": ".case-item", "content_selector": ".detail", "pagination": "?page={n}"},
  "schedule": {"type": "daily", "cron": "", "hour": 8},
  "output": {"datasource_id": "", "target_table": "", "conflict_strategy": "overwrite"},  // 落库目标（实现期新增）
  "crawl": {"max_depth": 4, "max_pages": 500, "min_content_len": 300},  // whole_site 上限（实现期新增）
  "alerts": {"enabled": false, "channels": []},   // 失败/反爬告警（实现期新增）
  "raw_retention_days": 7,             // 原始 HTML 留存天数（近 7 天）
  "drift": {"enabled": true, "threshold": 50, "consecutive": 3, "channels": []},  // 漂移告警（实现期新增）
  "created_at": "", "created_by": ""
}
```

**授权域名（`allowed_domains`）**：可留空 = **不限域名**（引擎 `_allowed` 空数组全放行）；非空时逐 URL 校验（子域同判 + 支持填完整 URL）。留空对 whole_site 意味着 BFS 会跟随外链爬出主站，表单有醒目风险提示。

**整站递归（`whole_site`）**：从种子 URL 出发，BFS 跟随站内链接递归抓取，产出=内容达阈值的页面（薄页面不产出但仍跟随其链接）。

- 配置块 `"crawl": {"max_depth": 4, "max_pages": 500, "min_content_len": 300}` —— 安全上限，前端表单可逐源覆盖，引擎侧钳制到硬顶（depth≤8、pages≤2000、content_len≥1），env 缺省兜底 `CRAWL_WHOLE_SITE_MAX_DEPTH/PAGES/MIN_CONTENT_LEN`
- 跟随过滤：静态资源扩展名（jpg/css/pdf/js/zip 等，`_is_asset_url`）、越出授权域名（子域同判）、全局黑名单、robots.txt 均不跟随
- 循环边界：`max_pages` 抓取预算 + `fetch_limit` 产出上限 + 每日配额 + cancel 信号，任一触发即优雅停止
- 与其它类型共用 `_get`/`_emit` 全链路（限速/配额/统计/去重/原始 HTML 落盘），第二段详情循环对空 `detail_urls` 自然跳过

### 3.2 融入现有 `ExtractionTask`

爬虫**不是新任务类型**，而是 `DataSource.type == "crawl"` 的新源，配置直接复用：

- `ExtractionTask.source = {"type": "crawl", "crawl_source_id": "cs_xxx", "fetch_limit": 500}`
- `ExtractionTask.exec_settings = {..., "target_table": "crawl_cases", "conflict_strategy": "overwrite"}`（增量时用 overwrite）
- ~~调度走现有 `ExtractionScheduler`（`schedule_type/cron`），不用新写调度器~~ → **实现期已改**：独立 `CrawlScheduler`（同构镜像 + cron 匹配收口共享 `utils/cron.cron_match`，见顶部标注与 D4）

## 4. 接口契约（关键决策）

### 4.1 爬虫输出 = `[{ref, content}]`

```
[
  {"ref": "crawl:https://example.gov/cases/001", "content": "# 通报\n2026-08-29 ..."},
  {"ref": "crawl:https://example.gov/cases/002", "content": "...", "_crawled_at": "2026-08-29T00:12:00"},
]
```

- `ref = crawl:{url}`（**稳定键**，不带时间戳）——`conflict_strategy=overwrite` 按它覆盖，增量重抓同一 URL 就更新同一行
- 时间戳放 `_crawled_at` 透传，落库时写入 `created_at`/扩展列，血缘兼顾「哪个 URL + 什么时间」

### 4.2 血缘闭环

`target_table` 的 `source_ref` 列已存在（[engine_persist.py:55](../../src/octoever/extraction/engine_persist.py#L55)），值 = `crawl:{url}`。问答结果若落到该表，反查 `source_ref` 即可溯源。**建议**：抽取配置里把 `source_ref` 加注释「来源 URL」，并做一个「血缘查询」管理接口（输入问题 → 输出命中的 URL 列表）。

### 4.3 落库选库

MVP 落**租户默认库**（`get_connector(tenant_id)`，天然可查）；接线 ② 后支持 `exec_settings.datasource_id` 落到指定分析库。

### 4.4 数据分流（已拍板：落库优先，RAG 手动）

- **默认**：爬取 → 抽取 → 落库成表（进 NL2SQL），全自动。
- **RAG 手动**：~~`CrawlSource.to_rag` 默认 `false`~~（该键已随 C1 删除）。当前爬虫**不进 RAG**（落库即终点）；若未来要文档问答，走独立嵌入链路（全模块 P1 embed 模型标记），无需回归采集源配置。

## 5. 复用清单（已存在 → 爬虫白嫖）

| 能力 | 现有实现 | 对爬虫的意义 |
|---|---|---|
| 调度 | ~~[scheduler.py:93-304](../../src/octoever/extraction/scheduler.py#L93-L304)~~ → 已改：crawl 自持 `CrawlScheduler`（同构镜像），cron 匹配收口共享 `utils/cron.cron_match` | 一次/每日/cron/重叠保护照搬；两套独立 tick 不共享状态（见 D4） |
| 并发 | [engine.py:393-464](../../src/octoever/extraction/engine.py#L393-L464) `ResizableSemaphore` | 抓取+抽取的并发控制 |
| 审核门 | [engine_review.py:10-43](../../src/octoever/extraction/engine_review.py#L10-L43) `_trigger_review` | 敏感抽取字段 → pending_review（PIPL 闸门） |
| 预算门 | [engine_budget.py](../../src/octoever/extraction/engine_budget.py) | 抓取/抽取成本记录 + 拦截/降级 |
| 落库 | [engine_persist.py:15-162](../../src/octoever/extraction/engine_persist.py#L15-L162) | 建表/增量覆盖/血缘列 |
| 失败重试 | `engine.py:retry_failed` + `max_retries` | 抓取失败任务重试 |
| 数据源 | [datasource_store.py](../../src/octoever/utils/datasource_store.py) | 落库库注册为租户数据源 |

## 6. 新增功能清单（爬虫侧，按优先级）

### P0 — 合规门（反诈场景的命门）

1. **采集源两级审批**（已拍板：用户创建 + 自动审核 + 超管审核）：`CrawlSource` 生命周期 `draft → auto_check → pending_approval → approved / rejected`。
   - **自动审核**：提交即触发——拉取目标站 `robots.txt` 解析并记录、校验域名可达、seeds 可抓取、选择器能命中内容（抓 1 个样本页验证）。任一失败 → 自动 rejected 并给出原因。
   - **超管审核**：自动检查通过后转 `pending_approval`，由超级管理员人工批准才可启用；批准记录（`approved_by/at`）落审计。
2. **域白名单 + robots.txt 尊重**：`allowed_domains` 硬校验，只抓授权域；robots.txt 缓存解析，`Disallow` 路径跳过——运行时同样强制，不只审批时检查。
3. **抓取频率上限**：`rate_per_min` 全局限速，不把来源打挂。
4. **PIPL 敏感字段闸门**：抽取配置声明个人敏感字段（身份证/手机号/住址等），命中即走 `_trigger_review` → `pending_review`，人工确认后才入库。
5. **数据准确度**：爬取入库前支持抽样预览/人工确认（复用 review 模块）；「错误数据害人」的语境下这是硬要求。

### P1 — 爬虫引擎本体

1. **抓取** `fetcher.py`：httpx 异步 + 重试退避 + 超时 + 代理/UA 轮换；JS 渲染页留 `playwright` 可选后端（P2）。
2. **解析** `parser.py`：HTML→markdown、CSS 选择器（列表页 + 详情页）、分页、编码修复、导航/广告噪音剔除。
3. **去重**：URL hash + 内容 hash 双去重——同一 URL 内容没变就不重抓、不变更 `created_at`。
4. **漂移告警** `drift.py`：每次抓取统计选择器命中率，连续 N 次低于阈值 → 触发 `alerts` 模块（站点改版最常见，命中率陡降是信号）。
5. **原始响应留存**（已拍板：留近 7 天）：每次抓取的原始 HTML 落 `crawl_raw/{source_id}/{yyyy-mm-dd}/{url_hash}.html`，供纠纷举证/重新解析；后台任务按 `raw_retention_days=7` 每日清理超期文件。

### P2 — 增量 / 版本 / 反爬

1. **增量 + 版本**：`conflict_strategy=overwrite` 按稳定 `ref` 更新；可选快照表保留历史版本（`crawl_versions`），问答可回溯某时刻数据。
2. **反爬**：代理池、验证码/无头浏览器、登录态（Cookie/Session）——全部可配置化，默认关闭。
3. **观测指标**：抓取成功率 / 解析失败率 / 去重率 / 数据新鲜度，进现有 Prometheus `/metrics`。

## 7. 落库后如何被问答发现（接线 ③ 详解）

抽取结果落库成 `target_table` 后，NL2SQL 要能查到它，需要：

1. 该库已在 `Tenant.config["datasources"]` 注册（MVP 用租户默认库则天然满足）；
2. schema 索引里包含该表——pipeline 每次查询懒调 `ensure_schema_indexed`（[pipeline.py:400-402](../../src/octoever/api/pipeline.py#L400-L402)），新表会在首次查询时被索引；
3. **建议**：任务落库成功后主动调一次 `ensure_schema_indexed` + 打 `[crawl] 新表已入 schema: {target_table}`，让「建表 → 可查」无感知。

## 8. 分期路线

### Phase 1 — MVP（打通闭环，最小可用）
- `CrawlSource` CRUD + `engine_sources` 加 `crawl` 源类型
- 静态页抓取（列表页 + 详情页选择器）+ HTML→markdown + 去重
- 域白名单 + robots.txt + 频率上限（合规红线必须先于功能）
- 落租户默认库 + `conflict_strategy` + 自动 schema 索引
- 抽取任务创建 UI（复用现有提取任务表单，源类型选「公网爬取」）

**验收**：配一个真实站点 → 抓取 → LLM 抽取 → 落库 → NL2SQL 问到「最近一周通报了哪些案件」。

### Phase 2 — 增量与治理
- 增量调度 + `overwrite` 去重 + 漂移告警
- PIPL 敏感字段 → review 门 + 抽样人工确认
- 爬取指标面板

### Phase 3 — 反爬与版本
- 代理池 / 无头浏览器 / 登录态
- 快照版本 + 时间回溯问答
- 多爬虫并发编排（复用 `dag_engine`）

## 9. 关键决策记录（ADR）

| # | 决策 | 理由 |
|---|---|---|
| D1 | 爬虫=抽取引擎的新源类型，**不建独立 pipeline** | 治理层已完整，重复造轮子 = 造孤岛（评估报告核心教训：强模块弱接线） |
| D2 | `source_ref = crawl:{url}` **稳定键**（不带时间戳） | 增量覆盖（`conflict_strategy=overwrite`）按它去重；时间戳走 `_crawled_at` |
| D3 | MVP 落租户默认库，后续 `datasource_id` | 默认库天然可查，最短路程打通闭环 |
| D4 | ~~调度复用 `ExtractionScheduler`，不新写调度器~~ → **已改（实现期）**：独立 `CrawlScheduler`（crawl/scheduler.py，同构镜像 extraction scheduler），cron 匹配收口共享 `utils/cron.cron_match` | 两套独立 tick 不共享状态；解耦后 crawl 不再 import extraction；`utils/cron` 保证 cron 语义单实现不漂移 |
| D5 | 合规红线（域白名单 + robots + 频率上限）**先于功能落地** | 反诈/公安场景数据合规不可回退 |
| D6 | 数据分流：**落库默认，RAG 手动**（`to_rag=false`）→ **`to_rag` 已删（C1）**：死配置键全链路移除；RAG 如需接入走未来 embed 链路（全模块 P1） | 结构化问答是主场景；文档问答按需显式开启 |
| D7 | 采集源审批 = **用户创建 + 自动合规检查 + 超管人工批准** 两级门 | 自动查 robots/可达性/选择器命中，过检再进人工；审批记录落审计 |
| D8 | 原始 HTML **留存近 7 天**，后台每日清理 | 纠纷举证/重新解析；过期即删控存储与合规风险 |

## 10. 已拍板决策（产品确认）

1. **数据形态**：首要**落库**（结构化进 NL2SQL，自动）；RAG 手动勾选（`to_rag`）——**该键已随 C1 删除**，落库即终点；未来文档问答走独立嵌入链路。
2. **采集源合规**：**用户可创建**；创建后**自动审核**（访问目标站解析 robots 协议、校验可达/可抓/选择器命中），自动通过后仍需**超级管理员审核**批准才启用。
3. **原始 HTML**：**留存近 7 天**，每日清理超期。

> 实现阶段的待办由此确定：CrawlSource 状态机（draft→auto_check→pending_approval→approved/rejected）+ 自动合规检查器 + 超管审批接口，为 Phase 1 的头等实现项。
