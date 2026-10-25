# 爬虫（采集引擎）

一句话：平台的**数据供给层**——把公网页面/API 变成抽取引擎的输入，并把结果落成可查的表。原文定性是「**强模块、弱接线**」。

> 本文压缩自 12 份旧文档（见 §9），口径截至 2026-10-24。原文之间数字不一致的地方，本文直接标「原文不一」，不替它拍板。
> 规模原文有三套口径：后端 `src/octoever/crawl/` **31 模块 ~6700 行 / 33 文件 7475 行 / 35 文件 8143 行**；前端 7 视图、组件 12~26 个；crawl 相关迁移 **7~8 个**。

## 1. 采集链路

### 1.1 一次抓取怎么走

```
POST /crawl/sources/{id}/run（或调度器到点）
  → runner.launch_run()      分布式锁单飞 + 配额预检 + 反爬闸 + 写 crawl_runs 行 + 装载增量 seen 基线
  → engine.run_crawl()       按类型抓取/解析/去重；逐 URL 过闸
      → fetcher / renderer / parser
  → drift.record_run()       选择器命中率漂移
  → quality.record_quality() 内容质量护栏
  → runner._resolve_status() 由事实判终局
  → persist.persist_crawl_results()
  → runs_store.finish_run()  回写 status/fetched/produced + 布防重试
  → seen_store.add_seen_urls()（增量源）
```

- `task_id = crawl_runs.id`，串起「任务记录 → 版本快照 → 落库表」。
- 手动入口和调度器**共用** `launch_run`；同源并发有守卫（409）。
- 单 URL 失败隔离，不中断整轮。

### 1.2 五种采集源类型

| 类型 | 要点 |
|---|---|
| `single_page` | 种子即内容，无跨轮 diff |
| `api` | JSON 响应，`data_path`/`url_field`/`html_under_json` |
| `list_page` | 分页模板 `{n}`，可配 POST 直连请求体 |
| `sitemap` | 生成器惰性解析，大 sitemap 用 `iterparse` |
| `whole_site` | BFS 站内递归；`max_depth≤8`、`max_pages≤2000`、`min_content_len`（默认 300）；薄页不产出但仍跟随 |

去重 = **URL + 内容双去重**。`fetch_limit` 控产出上限。

### 1.3 渲染 / 解析分流

| 环节 | 事实 |
|---|---|
| 渲染 | Playwright 可选；未安装自动降级 httpx。`fetch.render` 非空即真（拼错 `palywright` 也会真开浏览器） |
| 取帧 | `fetch.render_wait` 默认 2s，`0`=关闭，钳 30s；有界 networkidle，长轮询不挂死。显式 `0` 必须原样转发（`x or 0` 会吞 0） |
| 解析 | CSS/XPath 自动识别（`//`、`xpath:` 前缀）；翻页 + 编码修复；`_select` 是唯一选择器入口 |
| POST 种子 | 渲染器只发 GET ⇒ POST 种子**强制静态**，每 URL 告警一次；详情页照常抓 |
| 分流粒度 | 解析：入口 > 站点 > 源级，**按键无条件覆盖**；URL 规则恒最优先。传输：站点权威（见 §4.3） |

「入口 > 站点 > 源级」的三种源形态：

| 源形态 | 运行时解析来源 |
|---|---|
| 归属源（`data_source_id` 非空） | `access.effective_source` 把站点 `parse_default` 并进 `parse`；种子 `parse_override` 另发 **URL 规则** |
| 无归属 + `parse_from_ledger=true`（装配源） | 每轮从台账实时重算：站点默认→域名规则，被选种子 override→URL 规则 |
| 无归属 + 缺省/false（手配源） | **台账完全不参与**；`parse_rules` 置 `[]`（含清空存量快照） |

- 详情页只认 `detail_parse` 旁挂表，**仅同 host 继承**（保装配源跨站语义）。
- URL 规则保留行为键 `max_pages`/`include_title`/`include_content`；域名规则照旧剥除。
- `_rules_of` 必须同时收 `urls` 规则，否则 per-link 分流整条失效且不报错。

### 1.4 附件（正文以 PDF/Word 发布）

| 键/开关 | 默认与语义 |
|---|---|
| `attachment_selector` | 留空 = 关闭；同栏目同构可在站点层配一次，归属源继承 |
| `attachment_mode` | `fallback`（默认，正文过短才替换）/ `append`（追加）/ `file_only`（只收原件、不解析、不并正文） |
| `attachment_min_chars` | 200；`0` = 恒用附件；`file_only` 不判阈值 |
| `crawl_attachment_max_mb` | 20；`0` = 不允许下载 |
| `crawl_attachment_ocr` | 默认关；扫描件无文字层 ⇒ 如实记失败；实测单份约 45 秒 |
| 落盘 | `data/{tenant}/crawl_attach/{源id}/{日期}/{sha1[:16]}_{名字}.{ext}`，内容哈希去重，原子写 |
| 保留 | `crawl_attach_ttl_days=7`（`0`=不清理）；删任务不删原件 |
| 导出 | 有附件原件自动改出 zip：`data.csv|xlsx` + `attachments/` + `content/` + `README.txt` |

三个形态要点：
1. **附件在别的域**（对象存储/CDN）必须把该域加进「附加授权域」；不为抓附件自动放宽 SSRF。
2. **只认 8 种后缀**（`.pdf .doc .docx .xls .xlsx .csv .md .txt`）与已知魔数；`html/zip/jpg` 跳过。
3. **一个页面只取第一个可解析附件**（多候选按扩展名优先）。

识别来源三档：① 手工 `attachment_selector`（恒优先）；② 站点「自动识别附件」（默认关，**只在正文容器内找**，必须配 `content_selector`，不做整页兜底）；③ 详情页 URL 自身就是文档（v0.69，只认路径后缀）；④ JS 内嵌媒体数组（v0.72，**双闸**：键名像地址 + 值后缀命中，整页找，与选择器并列去重）。局限：无后缀却返回文档、运行时拼地址、异步接口取回——都判不出来。

### 1.5 落库 / 快照 / 导出 / as-of

- **产出去向** `output.mode` ∈ `db`（缺省/非法归一为 db）/ `none` / `file`；`file_format` ∈ `csv,xlsx`，默认 csv。`mode`/`file_format` 改即重审批；前端新建默认 `none`（后端默认不变）。
- **落库**：`target_table` 默认 = 源 ID；`datasource_id` 空 = 空间默认库；`conflict_strategy` = `skip`（幂等）/ `overwrite`（覆盖）/ `append`（追加）。建表/补列幂等，表名过 `safe_table_name` 白名单。
- **不落库恒留存**：`none`/`file` 完全不碰业务库；产出非空则记一份 `target_table=""` 的空表快照。空表快照 **restore 被禁**。
- **版本快照**：`crawl_versions` 每次落库一条不可变快照（含脱敏配置），单份上限 32MB。
- **TTL 原文不一**：module-description 写 `CRAWL_SNAPSHOT_TTL_DAYS=7`；code-map/capability 写 `30`；handoff 方案记 2026-10-22 已降为 **2 天**（`config.py:136-140`）。以部署机 `.env` 实际值为准。
- **导出**：落库 run 走落库表，未落库走留存快照；无留存 400。**任一单元格超 32767 字 ⇒ 改出 zip**（Excel/WPS 硬上限，openpyxl 会静默截断）。不再「artifact 命中先取现成文件」。
- **as-of**：`apply_asof` 把命中表 FROM 改指影子表 `__asof_{ver}_{token}`，执行后 `drop_shadow_tables`；`gen_result.sql`/缓存/历史一字不动。
- **闭环联动**：`effective_extraction_link()` 为真时 `_ensure_crawl_landing_queryable` 自动注册数据源 + schema 索引 → NL2SQL 可查。

### 1.6 任务终局状态（v0.52）

| 终局 | 判据 | 语义 |
|---|---|---|
| `empty` | `produced==0` 且非增量空轮 | 一条都没提出。**不看 fetched** |
| `partial` | `produced>0` 且（`detail_total>content_hit` 或 outcomes 有 4xx/5xx/error） | 有产出但不完整 |
| `success` | 其余 | 正常跑完 |

- 增量空轮 `all_seen`（`seen_skipped>0 && seen_new==0 && produced==0`）仍 `success`。
- `empty`/`partial` **不进告警与重试谓词**（谓词只认 `status=="error"`）；`partial` 不并入 `bad`。
- 收手 run（cancelled/paused/反爬/异常）**也落 `quality_flags`**，但 `record_quality` 只在成功分支调用——只落库、不告警。
- 失败样本 `failed_urls` ≤20：抓取层（连接/HTTP/黑名单）与提取层（正文/标题 0 命中，`extract:true`）**分槽各 ≤10**。
- 前端「成功率」正名「**可达率**」= `ok/(ok+4xx+5xx+error)`；新增「**采集率**」= `(list_hit+content_hit)/(list_total+detail_total)`，`total==0` 显 `—`。

## 2. 模板与站点档案

### 2.1 三层实体

| 实体 | id | 职责 |
|---|---|---|
| **站点档案 Site** | `sds_*` | 唯一绑域名；已归属源的**全站访问风控唯一权威**（`access` 块）；可选维护入口链接 |
| **解析模板** | `utpl_*` / 内置 6 preset | 跨站点复用、可复制派生；站点/源只绑 **模板 ID 引用**（纯血缘，不触发重审批） |
| **采集源** | `cs_*` | **唯一可调度执行单元**；独立种子/模板血缘/启停/定时/日志/告警 |

### 2.2 四份配置共写 `Tenant.config`（零迁移）

| Store | 语义 | key | 谁写 |
|---|---|---|---|
| CrawlSourceStore | 采集源 | `crawl_sources` | editor 创建、super 审批 |
| CrawlTemplateStore | 用户解析模板 | `crawl_templates` | admin |
| DataSourceStore | 站点台账 | `data_sources` | admin |
| DatasourceStore | NL2SQL 落库连接 | `datasources` | admin |

🔴 `data_source_id`（sds_*）与 `output.datasource_id`（ds_*）**两套语义永不合并**。

meta 表：`crawl_versions`（不可变快照）、`crawl_runs`（任务行，无 CHECK/枚举，新增取值零迁移）、`crawl_seen`（增量已见 URL，append-only）、`platform_settings`（平台键值）。

### 2.3 模板资产

- 目录 = 内置 6 preset（代码只读）+ 本租户用户模板，合并展示，带 `builtin` 标志。
- 平台级覆盖存 `platform_settings['crawl_templates_global']`（`template_store.py:64`）。
- **孤儿守卫扫全部租户**（`template_store.py:439`），有引用 → 409 带引用方名。
- 归一化**硬剥种子/域名/归属站点/凭据**；`output` 剥 `mode`/`file_format`。
- API：`POST/PUT/DELETE /templates`、`POST /templates/{id}/duplicate`（admin）；GET viewer 可读。内置模板改删 → 400。
- **仍未做**：用户自建模板的跨租户共享。

### 2.4 SOP 要点

- **模板单位是「结构同构的一批 URL」（一个源/一个栏目），不是单个 URL。**
- 先做一次结构侦察（2~3 条详情页 + 几个列表页），按栏目分群；异构就拆源。
- 选择器**宁宽勿窄**，逗号多选兜底；`content_selector` 拿不准就留空 = 整页去标签兜底。
- 偏移公式：**K = 2 −（第 2 页 URL 里的数字 X）**。`index_2`→`{n}`、`index_1`→`{n-1}`、`index_0`→`{n-2}`。
- 分页模板必须带落点（`index_{n-1}.html` / `page/{n}` / `?page={n}`）；**只写 `{n}` 会被当 paramJson，静默不翻页且无日志**。
- 先试抓预览 → 小批量 → 再放量。提交审核的自动检查一次报全五项。
- POST 列表接口：种子 = 接口地址，`request_method=POST` + `request_body`（含 `{n}`）。**两键必须同时声明**；只有方法没有体会被写侧折成 GET。没有 `total` 的接口靠短页/空页停，「最大抓取列表页」是唯一现实刹车（广西聚合接口 pageNo=5000 仍有数据）。
- JSONP：回调名是 URL 参数，不是响应字段（吉林 `?callback=result` 的正确 `data_path` 是 `data`，不是 `result.data`）。

### 2.5 入口链接（`urls[]` 行）

- 可编辑键：`url`/`url_desc`/`url_type`/`enabled`/`template_id`(≤64)/`remark`(≤200)/`col_type`/`parse_override`。
- 改 URL → **级联改写**引用该链接的源种子；删链接 → **从源 seeds 摘除**。两条拦截：新 URL 越域 400；摘空某源 400 并点名。站点侧级联**不触发重审批**。
- 台账守卫：域名去重；改主域名/删除有源则 400；台账停用后新建归属拒绝。
- 归属联动：服务端强制 `allowed_domains=[台账主域名]` + 种子须在域内；改归属/敏感字段 → 重审批停用。

## 3. 存续任务与调度

### 3.1 调度

- 独立 `CrawlScheduler`，**60s tick**，镜像 extraction 但新建、不共享状态；cron 匹配收口共享 `utils/cron.cron_match`。
- 只扫 `approved + enabled`；`daily` 整点 / `cron` 命中 → `launch_run(trigger="schedule")`。
- 分布式锁 `crawl:scheduler:{tenant}` 防多实例双 tick；反爬暂停源跳过。
- 每日：快照 TTL、stale 清扫、导出文件 TTL、反爬过期清除。

### 3.2 持续任务

- `continuous=1` 的 `run_id` 是**常驻父行 id**，每轮复用（`start_continuous_round`）。
- **不支持暂停** → 409（父行会被下一 tick 刷回 `running`）。
- 断点续跑靠**源级增量开关**：`incremental=True` 且 `type ∈ {list_page, sitemap}` → `crawl_seen` 跳过已抓 URL。single_page/api/whole_site 不接入。
- 增量入账口径 = **抓取与提取都成功**；正文 0 命中不入基线、下轮重抓（否则选择器写坏 = 整批 URL 永久跳过）。

### 3.3 暂停 / 终止 / 继续

- 两者共用一套协作式收手：`runner.request_signal(run_id, kind)` 置位 `asyncio.Event` → 页边界抛 `CrawlCancelled` → `_persist_partial` 落已抓部分。`request_signal` 是 `_cancel_by_run_id` 与 `_pause_intent` 的**唯一写者**（同一把 `_cancel_lock`）。
- 差别只在 `_pause_intent` 有没有记这一笔：在 → `paused` + `"已暂停，可继续"`；不在 → `cancelled` + `"已手动终止"`。
- 两者都是**终局态**：不告警、不布防重试、可删可导出、**受 TTL 清理**。
- 「继续」= 对该源**重新发起一次采集**（复用 `POST /sources/{id}/run`，后端无 resume 路由），不是游标续跑。
- 三处 UI 入口：任务历史行+抽屉、任务详情抽屉（Dashboard）、采集源管理卡片 ⏸ / 采集源详情任务表。三处**点击即发、无确认框**；返回 `"pausing"` 只是已受理，**不做乐观翻转**，按钮转 spinner + `watch` 待行落 `paused` 复位。「终止」同样三处无确认框；只剩「重试/批量重试」保留二次确认。
- 右上「**启用**」是**调度开关**（`PUT /sources/{id}` 只写 `enabled`，关掉不影响正在跑的这一轮）→ 文案「**停用调度**」/「**已停用**」。「暂停」一词专指任务暂停。
- 自适应心跳：有 running（或受理中的暂停/终止）→ **2s**，空闲 → **15s**；采集源详情、任务历史、源卡片同款。

### 3.4 崩溃恢复（v0.41.1 起分钟级）

- per-source 锁改为 **run 级租约** `_RunLease`：launch 拿锁、整轮持有、finally 释放。进程崩溃 → `GET_LOCK` 连接断开自动释放 → 重启后**下一个 due tick（≤60s）**拿锁成功即接管残留 running 行。
- 普通行 `finish_run error`；持续父行 `fail_continuous_run` 级联账本轮。
- `CRAWL_STALE_RUN_HOURS=24` 语义收窄为每日 `mark_stale_runs` 兜底，**不再决定恢复速度**。
- MySQL 边界：持锁连接空闲超 `wait_timeout`（默认 8h）会掉锁；当前抓取上限 ≤1000 页/轮，单次踩不到。

### 3.5 配额 / 重试 / 告警 / 观测

| 项 | 口径 |
|---|---|
| 配额 | `CRAWL_QUOTA_DAILY_PAGES`（0=不限）；租户本地自然日累计 `crawl_runs.fetched`；启动前拒接 429；运行中 `fetch_budget` 优雅截断；启动预留原子占坑 |
| 重试 | 仅 `schedule`/`schedule_retry`；退避 `min(base·2^(n-1), cap)` = 120s→1800s，max 3 次；配额耗尽退避到次日零点 |
| 告警 | `crawl_failure` / `crawl_anticrawl_pause` / `drift` / `crawl_quota_warn` / `crawl_disk_warn`；渠道 email/webhook/feishu/sms（+ wecom） |
| 观测 | 10 个 `crawl_*` Prometheus 指标，全带 tenant+source；`trace_id` 贯穿 JSON 日志；`CRAWL_METRICS_ENABLED=False` 全 no-op |
| 停机 | `drain_inflight_runs(30)`；`/healthz` 只证明进程活，`/api/v1/health` 才深探依赖 |
| 任务列表 | 服务端分页 `page`/`page_size`（上限 500），返回 `{items,total}` |

## 4. 风控与访问

### 4.1 四层护栏

| 层 | 要点 |
|---|---|
| 合规 | `run_auto_check` 同步四项：结构（种子⊆授权域）/ robots / 可达性 / 选择器命中（list_page 才有）。任一失败 → rejected + 原因 + `last_check`。整体超时 60s。**探测与运行时同通道**（代理/Cookie/请求头/legacy_tls/POST），否则「抓得到、批不下来」 |
| 安全 | SSRF（内网/环回/保留段/裸 IPv6/尾点域名，`CRAWL_ALLOW_INTERNAL_TARGETS` 开关）；全局黑名单**子域同判**；授权域名归一化 `bare_domain`/`host_in_allowed` |
| 反爬 | 403/429 固定退避 30s；连续 4 次（`CRAWL_ANTICRAWL_PAUSE_THRESHOLD`）→ 自动暂停 + 冷却恢复 + 超管 `POST /sources/{id}/resume`；`assert_source_active` 公共闸 |
| 质量 | 空产出/全重复/低文本/低产出率四信号 → 闩锁告警；增量空轮 `all_seen` 豁免 |

- 审批状态机：`draft → auto_check → pending_approval → approved / rejected`；approve 自动 `enabled=True`；rejected 可重提。
- 敏感字段（改即重审批停用）：`seeds`/`allowed_domains`/`output`/`type`/`data_source_id`，以及 `parse` 里的 `request_method`/`request_body` 切片。`fetch` 不在内。
- 超管可关审批流：`crawl_auto_approve`（合规通过即自动批准）。
- `legacy_tls`：老站不支持 RFC 5746，OpenSSL 3.0+ 拒绝首次握手。只置回 `OP_LEGACY_SERVER_CONNECT (0x4)`，**不是 `verify=False`**；证书链与 hostname 校验全程不变。默认关、开启落 WARN；三处出口共用 `legacy_tls_hint()` 文案；Py3.11 用 `getattr(...,0x4)` 兜底；Playwright 路径不适用。

### 4.2 限流与配额

- `rate_per_min` 默认 30，`_RateLimit` **每 run 一个实例** ⇒ 同站 N 个并发 run 合计 **N×rpm**。
- **当前不存在跨 run / 跨源的站点级共享令牌桶**（`crawl/` 内 `token_bucket` 零命中）。
- 建源默认 fetch 9 键：`rate_per_min=30 / timeout=15 / proxy='' / retry=2 / proxies=[] / cookies={} / login={} / render='' / headers={}`；顶层 `user_agent`、`respect_robots=True`。

### 4.3 B 轮：访问风控上收站点（v0.36.0，已落地）

三条拍板口径：

| # | 结论 |
|---|---|
| 1 | **无归属源 = A 部分上收**：站点权威只约束已归属源；无归属源保留源级 `cs.fetch`，存量零迁移 |
| 2 | **上收传输风控**：`rate_per_min/timeout/retry/proxy/proxies/render` + `user_agent`；**会话凭据 `cookies/login/headers` 留源级**（同站多源可不同账号，敏感面不扩大） |
| 3 | **限速 = a 每 run 站点档**：站点定档、各 run 独立；真·全局令牌桶留后续增强 |

- `sds_*` 新增 `access` 块（纯 JSON 零迁移），含 `health` 子块（`paused/paused_until/consecutive_blocks…`）。
- `crawl/access.py:effective_source(source, tenant_id)` = **唯一 merge 点**，幂等；六条路径（runner / scheduler 暂停闸 / compliance 提交+重审批 / preview / 抽取联动）自动一致。
- 反爬暂停**双轨**：已归属 → 写站点 `access.health`（整站冷却 `pause_site`）；无归属 → 维持源级 `cs.anti_crawl`。
- `PUT /data-sources/{ds_id}/access`（admin，**改站点档不触发源重审批**）；`POST /data-sources/{ds_id}/resume`（super）。
- 一次性回填 `scripts/consolidate_site_access.py`（默认 dry-run）：只聚合 **approved+enabled** 的链接源；`rate` 取最小非零；`timeout/retry` 取 max；`proxy` 取非空优先，冲突落清单交 admin。
- 存量盘点（default 租户）：4 源 fetch 全同默认、0 站点内冲突、2 个 active 源全无归属、sds 全无 `access` → **风险≈0、零迁移**。

### 4.4 预览与「验一下」的护栏

| 护栏 | 口径 |
|---|---|
| 每用户限流 | 静态 **10/min**、渲染 **3/min** → 429 + `Retry-After`；进程内内存窗口，重启清零；无超管豁免 |
| 渲染并发 | ≤5（按 running loop 懒建 Semaphore） |
| 快照缓存 | Redis，key = sha1(租户+用户+URL+规则+渲染)，TTL 300s；命中 `cached:true`，**命中同耗预览额度** |
| 超时 | `asyncio.wait_for` **10s** 硬超时 |
| 0 命中归因 | `blocked` / `no_content` / `render_degraded` / `other`；另有 `tls_legacy` |
| 验一下 | `POST /crawl/verify-selectors`，复用同一限流桶；**先查缓存、命中不记限流**（刻意与 `/preview` 反向） |
| 验一下缓存 | 命名空间 `crawl:verify:v1:`，key **剥掉选择器键**、保留 `data_path`/`pagination`/`fetch` 等；只存瘦样本 |
| 三态 | 命中 N / 0 命中 / 选择器无效；`count=None` 只表示无效，**与 0 严格区分** |

## 5. 前端屏幕

独立 Vite 工程 `frontend-crawl/`，产物 hash 提交到 `static/crawl-dist/`，主应用挂 `/crawl-dist` + `/crawl` 壳；零依赖 hash 路由、单 bundle（约 240KB）、ESLint9 + vitest、CI 有「产物与源码一致」硬闸。

| 屏 | 路由 | 干什么 |
|---|---|---|
| 驾驶舱 | `#/dashboard` | KPI 六卡 + 配额进度 + 闭环联动开关（超管）+ 管线四段 + 无源引导 |
| 站点档案 | `#/data-sources` | 台账表格 + 筛选/分页/批量 + 详情抽屉（台账/入口链接/关联源 3 tab） |
| 采集源管理 | `#/sources` | 表格 + 筛选/分页/批量启停删 + 反爬徽标 + 双率（可达率/采集率）+ 运行中 ▶ 原地换 ⏸ |
| 采集源详情 | `#/sources/:id` | 6 分区配置回显（解析卡显示**运行时实际生效值 + 出处**）+ 版本快照 + 本源任务历史（2s/15s 心跳）+ 增量徽标 |
| 任务历史 | `#/tasks` | 服务端分页 + 三筛选（含已暂停/部分采集/未采集到）+ 详情抽屉（失败 URL 分槽）+ 终止/暂停/继续/重试/推送落库/导出 |
| 资源大盘 | `#/usage` | KPI 五卡 + 配额/磁盘预警条 + 近 14 天双柱图 + 按源排行 |
| 审批管理 | `#/approval` | 超管队列（4 项合规明细）+ 「我的提交」 |

- 新建向导：原文 6 步（基础 / 抓取&反爬 / 解析 / 调度&入库 / 产出去向 / 告警）；handoff 落地后追加第 ⑦ 步「下游联动」。
- 试抓预览：右侧草稿规则 + 左侧 iframe 可视化/DOM 高亮 + HTML 快照 + 浏览器渲染模式 + 过程日志；命中 0 有诊断。
- 提示层两层：全局队列（`error`/`warning` 8s、`success` 3s；同文案合并计数；上限 4 条、先挤非 error；右下角）+ 就地失败条（详情页 4 槽、站点抽屉 3 处）。
- 全仓**零原生** `confirm/alert/prompt`；删除按钮**两击武装**（首次变红「确认删除」，4s 自动撤防）；非删除类确认直接执行，信息就地写进界面。
- 样式红线：爬虫侧一切样式只进 `crawl.css`（同名覆盖 `extraction.css` 的 `.toast*`），⛔ 不碰 `app.css`/`extraction.css`。

## 6. 上生产清单

> 基线 v0.41.1（commit `678117b`）；v0.41.2 补监控侧车。适用单机 docker-compose。

### 阶段 0 — 版本与工作区
- [ ] `git describe --tags --always` = 已打 tag 的干净版本；`git status --short` 为空
- [ ] 记住：后端 `.py` **无 `--reload`**，改完必须重启进程

### 阶段 1 — P0 配置
- [ ] `JWT_SECRET` ≥32 字符随机串（不填**拒绝启动**）
- [ ] 首登强制改密；确认默认口令 `@staticpw110` 未被使用
- [ ] `CRAWL_AUTH_BYPASS` 未设 / 为 0
- [ ] 配**至少一个租户级告警渠道**（`/?open=alert-channels`，管理员）——爬虫告警走这一层
- [ ] 渠道类型只从 `wecom/feishu/email/webhook/sms` 里挑（`.env.example` 的 `dingtalk` 是陈旧注释）
- [ ] `CRAWL_PATROL_CHANNELS` 填渠道 type（空 = 不告警）
- [ ] 真触发一条验证到货（临时把 `CRAWL_QUOTA_WARN_PCT` 调 1），验证后改回
- [ ] `content_crypt` 启用前设 `CRAWL_CONTENT_ENCRYPTION_KEY`；接受「正文 `oc1:` 密文不可被 SQL/NL2SQL 检索」
- [ ] 拉起监控侧车 `deploy/monitoring/`；替换 alertmanager 占位；`promtool check rules`
- [ ] 确认三条编排告警能响：进程 down / 容器重启 / OOM（不依赖 `process_start_time_seconds`）
- [ ] 探针接对：`/healthz`=liveness，`/api/v1/health`=readiness

### 阶段 2 — P1 运维闭环
- [ ] 崩溃恢复已事件驱动（run 级租约，≤60s 接管）；`CRAWL_STALE_RUN_HOURS` 无需调低
- [ ] 重启演练：持续任务跑一轮 → kill 容器 → restart → 下一个 due tick 恢复
- [ ] `BACKUP_ENABLED=true` + `backup_dir`/`backup_hour`/`backup_keep_days`
- [ ] 做一次**真恢复演练**并留记录
- [ ] `CRAWL_DISK_DIR` 指向 data/ 实际卷（否则预警测错分区）
- [ ] `CRAWL_DISK_WARN_PCT=85` / `CRAWL_QUOTA_WARN_PCT=80` 按需调
- [ ] 多租户：新租户**首次被访问**才 `ensure_active` 拉起调度；自动化建租户需主动调用

### 阶段 3 — P2 可选
- [ ] 前置 nginx + HTTPS，配 `FORWARDED_ALLOW_IPS`
- [ ] 磁盘占用、content_crypt 体积纳入容量监控

## 7. 待办与已定未做

| 项 | 状态 | 结论 / 边界 |
|---|---|---|
| 入口链接级渲染 `fetch_override` | ✅ 已落地（2026-10-25，O-5，保守接线） | 白名单**只有 `render`/`render_scope`**，不塞 `parse_override`；🔴 `render:""`=**显式关闭** ⇒ 判定用键存在性；详情页按**种子 host** 继承（跨 host 不继承）；站点档案行有「渲染覆盖」徽标；不触发重审批。⚠️ 窗口=**任一链要渲染则该阶段整段串行**，未做按链分组（留二期）。方案与偏离见 `archive/crawl-per-link-render-plan.md` §9；观感/真站点未验（#272） |
| handoff（采集→提取） | ✅ 各批已落（2026-10-22），但**文件头仍写「待开工」** | D2-a/D1-a/D2-b/D1-b/D1-c/D3-a/D3-b 全落；触发 = 真新增 >0 + 有快照 + 有 landing 消费方；默认 `recrawl` 行为逐字节不变。未做：结果表已有重复的处理 UI、真实 MySQL 上前缀索引/LONGTEXT 实测、`content_crypt` 解密分支用例、D4（链路告警文案+差异快照） |
| POST 列表接口 | ✅ 已落（v0.67 / `014b138`） | 键 = `request_method`+`request_body`（同时声明才算）；body 的 `{n}` 驱动翻页、种子恒定；两键进 `_RUNTIME_ONLY_PARSE_KEYS`（可能带 token，不进跨站快照）；合规探针同步 POST。**仍不覆盖**：点击驱动翻页、POST+Playwright、multipart、把密钥放请求体 |
| 选择器「验一下」 | ✅ 已实施（2026-10-24） | `POST /crawl/verify-selectors`；三态；零阻断权；缓存命中不记限流；显式按钮、不挂 watch。**未验**：真站点/浏览器观感（登记在 `pending-browser-verification.md`） |
| 真·站点级全局令牌桶 | ❌ 未做 | 契约字面义，需全局共享限速器 + 跨进程一致性 |
| 用户自建模板跨租户共享 | ❌ 未做 | 内置 preset 平台级覆盖、跨租户孤儿守卫都已落 |
| 模板市场投稿/审核 | ❌ 不做 | 仍为内置只读目录 |
| 前端组件级单测 | ❌ 缺 | store 纯函数有 vitest，组件只有主 UI smoke |
| DAG / 通用编排 | ⛔ 明确不做 | `dag_engine` 已试过一次：节点只有提取、`chain_tasks` 无调度器扫、批量导出 404。v1 只做一级 |
| 文件输出源联动 / 多级下游 / 流式入站 | ⛔ v1 不做 | 链路标 `skipped` + 原因 |
| 深度 DNS 反解 SSRF、schema 索引分布式一致性、多实例调度协调 | 📌 后续方向 | 非缺陷 |

## 8. 红线清单

### 8.1 原文 🔴 / 🔴🔴 条目（19 条，逐条保留）

| # | 一句话结论 | 出处 |
|---|---|---|
| 1 | 门户武装状态**绝不能**叫 `_delArm` 这类下划线开头的名字：模板 `with(_ctx)` + Vue `has` 处理器会判不存在 ⇒ `ReferenceError`，界面「点了没反应」 | crawler-code-map.md |
| 2 | handoff 有**两条施工红线**（连续任务 `task_id` 不是轮次游标；正文超 64KB 静默丢行），设计阶段看不出来，改错静默出错 | crawl-extraction-handoff-plan.md |
| 3 | **D1 与 D2 必须同批上线**；只做一半 = 有事件没人消费，比现状更难排查 | 同上 |
| 4 | handoff **挂起行不能按 `days` 删**（按 `2×days`）：那是「链路断在消费侧」的唯一证据 | 同上 |
| 5 | **`saved` 不是新增数，⛔ 别拿它判触发**：`append` 每行都算、`overwrite` 更新也 +1 ⇒ 高频全量源每趟触发、N 倍 token。要分桶 `inserted/updated/skipped` | 同上 |
| 6 | `persist_crawl_results` 在定终局**之前** ⇒ 投递只看「真新增>0 + 有快照 + 有 landing 消费方」，run 状态判定移到消费侧认领时 | 同上 |
| 7 | 连续任务的 `task_id` 是**常驻父行 id**，不是轮次游标；精确选择器 = `snapshot_id`；快照缺失标 `skipped`，**不许**退化成按父行全取 | 同上 |
| 8 | 稳定表名第 3 档**不能**写 `extract_{task_id}`（每次新 task id ⇒ 每跑一次建一张表）；没有稳定锚点就保持日期表名 | 同上 |
| 9 | 正文超 **64KB 静默丢行**：coltype 文法无 mediumtext/longtext，未声明落 TEXT；加 `longtext` 三处同源，**⛔ 不要截断绕过** | 同上 |
| 10 | `consume_mode` 必须放进 **`source` 字典**（已进 `dedupe_key_for` 指纹）；⛔ 别给 `dedupe_key_for` 加默认 `""` 新形参（所有存量键末尾多一段，重发不再判重） | 同上 |
| 11 | landing + 源输出策略 `skip` ⇒ 老 URL 不重写，内容变了也不会再提取；向导必须提示并给「改为覆盖」入口 | 同上 |
| 12 | 合批窗口是**租户级** `Tenant.config["crawl_handoff_window"]`，不是 `platform_settings`；`0` 是合法值，⛔ 不用 `or`（会静默吃成 300） | 同上 |
| 13 | 接入消费方必须**清掉定时**（事件 + cron 双触发 = 成倍烧 token） | 同上 |
| 14 | 绑定**不再要求源已审批**（draft 也可绑）；代价是源被拒时消费方一直等 ⇒ 响应回吐 `source_status/enabled` + 详情常驻提示 | 同上 |
| 15 | landing 任务**创建时不自动起跑**，否则 `_read_landing` 落第 3 档，把落地表历史全量提取一遍 | 同上 |
| 16 | 两个必须写进方案的事实：① `crawl_extraction_link` **名不副实**（只做 NL2SQL 可查，不拉起提取）② 提取侧 crawl 源今天是**现场重新抓一遍** | 同上 |
| 17 | **爬虫侧一切样式只进 `crawl.css`**，⛔ 不碰 `app.css` / `extraction.css` | 同上 |
| 18 | P1#9（归属源改名被打回重审批）**只有旁证**，没有端到端复核 | crawler-capability-report.md |
| 19 | 审计「逻辑侧」3 个真 P0：取消即泄漏浏览器进程 / 用户可控表名裸拼 ALTER / 两 store 锁从未 acquire——**已全修**，别照清单重做 | crawler-capability-report.md |

### 8.2 原文 ⚠️ / ⛔ 级硬约束（最易踩的 30 条）

| # | 一句话结论 | 出处 |
|---|---|---|
| 1 | 试抓面板的**绿色命中徽标是浏览器按草稿数 DOM 的本地核对**，不代表服务端提取结果；只看 `parse_used` | crawler-module-description.md |
| 2 | 台账接管只对 `parse_from_ledger=true` 生效；手配源必须**清空** `parse_rules`（含存量快照），不是只跳过重算 | 同上 |
| 3 | `legacy_tls` **不是 `verify=False`**；Py3.11 没有常量，必须 `getattr(...,0x4)` | 同上 |
| 4 | 有单元格超 32767 字 ⇒ 改出 zip；**不再**「artifact 命中先取现成文件」 | 同上 |
| 5 | 增量基线入账 = 抓取与提取都成功；正文 0 命中不入基线 | 同上 |
| 6 | `paused`/`cancelled` 是终局态、受 TTL；持续任务暂停 → 409 | 同上 |
| 7 | 「启用」是调度开关，**不影响正在跑的这一轮** | 同上 |
| 8 | `sds_*` 与 `ds_*` **两套数据源语义永不合并** | 同上 |
| 9 | 模板归一化**硬剥种子/域名/凭据**；`output` 剥 `mode`/`file_format` | 同上 |
| 10 | 入口链接改 URL 级联改写、删链接级联摘除；越域/摘空 400；站点侧不触发重审批 | 同上 |
| 11 | 附件在未授权域必须加「附加授权域」，**不为抓附件自动放宽 SSRF** | crawl-template-sop.md |
| 12 | 「自动识别附件」只在正文容器内找、必须配 `content_selector`，**不做整页兜底** | 同上 |
| 13 | 分页模板只写 `{n}`（无落点）⇒ 被当 paramJson，**静默不翻页且无日志** | 同上 |
| 14 | 渲染拼错 `palywright`：写侧非空即真会真开浏览器，试抓按精确串不渲染，**两头静默** | 同上 |
| 15 | 选择器**宁宽勿窄**，逗号兜底；目标是改版还能命中，不是精确到每行 | 同上 |
| 16 | 合规探针必须同步 legacy_tls / POST，否则「抓得到、批不下来」 | 同上 |
| 17 | 无归属源保留源级 `cs.fetch`（部分上收），存量零迁移 | crawl-b-access-consolidation-review.md |
| 18 | 会话凭据 `cookies/login/headers` **留源级**，不上收站点 | 同上 |
| 19 | 限速是「每 run 站点档」，**没有共享桶**；N 并发 = N×rpm | 同上 |
| 20 | 回填只聚合 approved+enabled；`rate` 取最小非零、`timeout/retry` 取 max | 同上 |
| 21 | `useActionError()` 必须返回 `reactive`，**不能解构**；普通对象 ⇒ 红框必渲染但只有 ⚠ 没有文字 | crawler-code-map.md |
| 22 | 正式 run **不捕获**首帧 HTML；`parse_used` 仅 preview 记录，不污染 `quality_flags` | 同上 |
| 23 | 预览 HTML 回传仅内存 ≤2MB；正式 run 不滞留 | crawl-preview-debug-panel-plan.md |
| 24 | `render_wait` 显式 `0` 必须原样转发；降级只能靠 fetcher 标志 + `stats`，**不能扫 logs** | 同上 |
| 25 | 「验一下」：`None ≠ 0`；0 命中只是提示、**不得接进保存闸门**；必须显式按钮 | crawl-selector-verify-plan.md |
| 26 | 「验一下」**先查缓存、命中不记限流**——刻意与 `/preview` 反向，后人别顺手对齐 | 同上 |
| 27 | `fetch_override` 白名单只 `render`/`render_scope`；装配源 `_apply_ledger_rules` 漏改即静默失效 | crawl-per-link-render-plan.md |
| 28 | 入口链接级渲染必须在站点档案**显性标出覆盖**，否则事后查不出「站关了渲染为何还有浏览器在跑」 | 同上 |
| 29 | 生产绝不启用 `CRAWL_AUTH_BYPASS`；默认口令 `@staticpw110` 不得使用 | crawl-production-cutover-checklist.md |
| 30 | content_crypt 正文是 `oc1:` 密文，**不可被 SQL/NL2SQL 检索**；密钥轮换 = 旧行解不开 | 同上 |

## 9. 原文索引

> 原文件归档位置（本批只新增本文，未移动源文件；归档路径为约定落点）。

| 主题 | 归档路径 |
|---|---|
| 现状全景（最重要，含弊病清单/待办） | `docs/archive/crawler-module-description.md` |
| 后端代码地图 / 执行链 / 解析覆盖可见化 | `docs/archive/crawler-code-map.md` |
| 能力报告 + 08-30 双代理审计 + 生产缺口 | `docs/archive/crawler-capability-report.md` |
| 设计草案（ADR D1~D8） | `docs/archive/crawler-design.md` |
| 模板 SOP（分页/附件/POST/排查表） | `docs/archive/crawl-template-sop.md` |
| B 轮访问风控上收评审 | `docs/archive/crawl-b-access-consolidation-review.md` |
| 试抓预览调试面板（P1/P2/P3） | `docs/archive/crawl-preview-debug-panel-plan.md` |
| POST 列表接口方案 | `docs/archive/crawl-post-list-api-plan.md` |
| 选择器「验一下」方案 + 实施记录 | `docs/archive/crawl-selector-verify-plan.md` |
| handoff 实施方案 + 产品方案（文末合并） | `docs/archive/crawl-extraction-handoff-plan.md` |
| 入口链接级渲染方案（未实施） | `docs/archive/crawl-per-link-render-plan.md` |
| 上生产 cutover 清单 | `docs/archive/crawl-production-cutover-checklist.md` |
