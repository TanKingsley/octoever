# 爬虫板块生产就绪 + 用户体验评估（2026-08-30）

来源：结合 `docs/crawler-optimization.md` 审计结论 + 本轮生产就绪核实（metrics/告警/重试/备份/部署实测）。

## 一、上生产缺什么

### P0 — 上线门槛（不做会出事）

| # | 缺口 | 现状 | 后果 |
|---|---|---|---|
| 1 | 任务硬失败无告警 | `crawl/runner.py` 异常路径只写任务行 error；漂移告警仅覆盖选择器命中率（`crawl/drift.py`） | 站点宕/反爬拒绝/超时 → 无人知晓，数据静默中断 |
| 2 | 调度无重试/退避 | `crawl/scheduler.py` 每分钟 tick，一次瞬时错误直接判 task error | 目标站抖动一次 = 丢一批数据 + 告警疲劳 |
| 3 | 调度器进程内、无分布式锁 | 定时调度跑在 app 进程内，无 Redis/DB 锁 | 扩 2 个 worker 双触发；单实例 = 单点 |
| 4 | 无备份/恢复方案 | 无定时 DB/文件备份、无恢复演练 | 数据全丢无兜底 |

### 本轮 P0 修复记录（2026-08-30，commit f9ef640）

| # | 修复 | 落地 |
|---|---|---|
| 1 | 任务硬失败告警 | `runner._send_failure_alert`：仅**终局失败**（`status=error 且未布防自动重试`）发告警 → 瞬时失败自动重试不骚扰、重试成功后无重复告警；复用 drift 同款告警链路（盖 rule_id=`crawl_failure` / task 元数据 → add_history），Quota/取消天然不发。源配置新增 `alerts`（enabled/channels），前端 SourceFormModal 步骤⑥「告警」页配置 |
| 2 | 调度重试/退避 | `runs_store.finish_run` 折入 retry 决策：`next_retry_at = now + min(base·2^(n-1), cap)`（默认 base 120s / cap 1800s / max 3 次，`CRAWL_RETRY_*` 可配）；`is_retryable_error` 仅对 `schedule`/`schedule_retry` 且不含 配额/不存在/非法 等终局标记；`crawl_runs` 新列 `retry_count`/`next_retry_at`（迁移 `a5b6c7d8e9f0` + `ensure_crawl_run_retry_columns` 幂等补列）；前端 TasksView 失败行「待重试 HH:MM」徽标 + 抽屉重试次数 |
| 3 | 分布式锁 | 新建 `crawl/locks.py`：MySQL advisory lock（GET_LOCK）独立 NullPool 引擎（不能复用 `get_meta_engine`——pool_recycle 会静默丢锁）+ SQLite 回退进程内锁；调度器 `_tick` 用 `crawl:scheduler:{tenant}` 锁（timeout=0）多实例单 tick；`launch_run` 用 `crawl:run:{tenant}:{sid}` 锁（timeout=5s）+ DB `find_active_run` 单飞（>24h 视为崩溃残留→标记失效放行）；调度器每日 `mark_stale_runs` 清扫（排除本进程正跑） |
| 4 | 备份/恢复 | 新建 `scripts/backup.py`：mysqldump（`--single-transaction`，凭据走 `MYSQL_PWD` 不进 argv）+ sqlite `.backup` API + data/ 打包（排除 models/chroma*/logs/mysql/hugging*）；`*.tmp → os.replace` 原子落盘；`.backup.lock` 防并发；`--restore` 拒绝在线恢复（需 `--force`）；`background.run_backup` 每日定时（`BACKUP_ENABLED` 门控，`data/.last_backup` 防同日重复）；恢复流程见 `docs/backup-recovery.md` |

验证：`/tmp/ws_site/smoke_p0.py` 39 项全过（重试布防/backoff 指数/耗尽终局/claim 原子/互斥锁/stale 清扫/告警安全返回/备份幂等）；`smoke_dash.py` + `smoke_ds.py` 回归全过；live MySQL `crawl_runs` 已确认新列 + 新代码启动日志无锁告警。

### P1 — 重要（本轮 2026-08-30 全部落地，commit f9ef640）

| # | 缺口 | 落地 |
|---|---|---|
| 5 | 可观测性 | `utils/tracing.py` ContextVar trace_id（JSON 日志 `"trace_id":"run-N"`，任务间不串扰）；`crawl/metrics.py` 新增 5 指标：`crawl_run_duration_seconds` Histogram（p95 告警阈值）、`crawl_runs_total{status}` Counter（失败事件打点；status 原值透传，含 `partial`/`empty` —— 折进 success 会让「没抓全/没抓到」在监控面冒充正常）、`crawl_run_hit_rate` Gauge、`crawl_running_sources` / `crawl_queue_depth` Gauge（label tenant/source）；runner `_execute_run` finally 收尾 + scheduler `_tick` 统计跳过的源数入队深；`CRAWL_METRICS_ENABLED=false` 全 no-op |
| 6 | 反爬自适应 | `crawl/anticrawl.py`：`AntiCrawlBlocked`/`SourcePaused` + `pause_source`/`is_source_paused`（runtime `anti_crawl` 存 Tenant.config，零迁移）；engine `_get` 对 403/429 固定退避（`CRAWL_ANTICRAWL_BACKOFF_SECONDS`，**0 或 30 的 `x or 60` 吞 0 坑已修**）+ 连续 `CRAWL_ANTICRAWL_PAUSE_THRESHOLD` 次抛阻断；runner `_execute_run` 捕获 → status=error「反爬自动暂停」+ 异步告警（rule_id=`crawl_anticrawl_pause`）；`launch_run` 公共闸 `assert_source_active` 定时+手动全拦（409）；scheduler 跳过暂停源计队深；extraction `_read_crawl`/`orchestrator._run_one` 兜底；超管 `POST /sources/{id}/resume`；预览不持久化暂停 |
| 7 | 内容质量护栏 | `crawl/quality.py`：`evaluate_quality`（fetched>0 且 produced==0→`empty`、平均文本 < `CRAWL_QUALITY_MIN_TEXT_LEN`→`low_text`、内容 hash 去重率 > `CRAWL_QUALITY_MAX_DEDUP_RATIO`→重复页、`ratio` 口径默认关）+ `record_quality` 连续 `CRAWL_QUALITY_CONSECUTIVE` 次全空才闩锁告警（rule_id=`crawl_quality`，drift 同款闩锁）；`crawl_runs` 新列 `quality_flags`（迁移 `b6c7d8e9f1a2` + `ensure_crawl_run_quality_columns` 幂等）；任务行 status 保持 success 不误判 |
| 8 | 新版块零测试 + 前端无质量闸 | 后端：`tests/test_crawl_data_source.py`（store 全方法 + 路由层 CRUD/批量导入/SSRF 黑名单 400/viewer 403）；前端：`frontend-crawl/` ESLint 9 flat config（`eslint.config.mjs`）+ vitest 单测（`parseMetrics` 纯函数 7 用例）+ `npm run lint/test/build` 三脚本；CI 新增 `frontend-crawl` job（npm ci → lint → test → build → **`git diff --exit-code -- src/octoever/static/crawl-dist/` 提交产物一致性硬闸，绝不用 `\|\| true`**）；Makefile 加 `frontend-crawl-{lint,test,build}` |
| 9 | 配额/磁盘无预警 | `background.run_usage_patrol`：分布式锁 `crawl:usage_patrol`（timeout=0 多实例收敛）+ 等 60s 启动延迟；配额 `CRAWL_QUOTA_WARN_PCT`% 越线告警（key 带租户+日期）、磁盘分区级 `shutil.disk_usage` `CRAWL_DISK_WARN_PCT`% 越线告警（key 平台级+日期），去重落 platform_settings；rule_id=`crawl_quota_warn`/`crawl_disk_warn`；`/crawl/usage` 返回 `patrol` 块（磁盘用量+预警阈值）供前端进度条；`CRAWL_PATROL_CHANNELS` 空=不告警 |

前端最小 UI：SourceCard「已暂停至 HH:MM」徽标（客户端过期即隐，同服务端惰性恢复口径）、TasksView「空产出」质量徽标+抽屉质量行、UsageView 配额/磁盘进度条（越过阈值变色）。

验证：`tests/test_crawl_metrics.py`/`test_crawl_anticrawl.py`/`test_crawl_quality.py`/`test_crawl_usage_patrol.py`/`test_crawl_data_source.py` 全过（含 **engine 详情页 `except Exception` 不吞 `AntiCrawlBlocked`**、`x or 60` 吞 0、`launch_run` 对 paused 源抛 SourcePaused、extraction 兜底、磁盘去重 key 平台级）；crawl 全量回归 + `/tmp/ws_site/smoke_p0.py` 39 项 + `smoke_dash.py`/`smoke_ds.py` 全过；live `/crawl/usage` 已见 `patrol.disk.pct=85.7` 越过 85% 预警线 → 前端 UsageView 磁盘条琥珀色。

### P2 — 增强（2026-08-30 四组全做，commit f9ef640；②a 任务历史分页 commit a53aef9；②b 零停机发布编排演练见 docs/zero-downtime-deploy.md）

| 组 | 落地 |
|---|---|
| A 后端健壮性 | whole_site 命中率 >100% 修（`list_total` 每页 +1、正文/出链命中互斥不再同时 +2）；`run_auto_check` 整体超时（`CRAWL_AUTO_CHECK_TIMEOUT_SECONDS` 默认 60s，py3.11 下 `TimeoutError` 走既有 `except Exception → reject`）；sitemap 全量物化改生成器（lxml `iterparse` 事件流 + `el.clear()`，大 sitemap 不驻留 DOM/URL 列表）；as-of 影子表名加 `request_token` 唯一化（并发 DROP 不再互踩）；两套解码收口 `parser.decode_html`（fetcher 从 Content-Type 取 declared）；死配置键 `fields/extract_config_id/incremental` 三写 + 白名单删净；批量导入 O(N²) 改 `create_batch`/`add_url_batch` 单写批方法 |
| B 采集正确性 | 黑名单重定向链拦截（httpx `resp.history` 逐跳 host 命中即 `BlacklistBlocked` → blocked 计数不计重试，B1）；SSRF 裸 IPv6 / 尾点域名 / IPv4-compatible IPv6（`packed[:12]==\0*12` 门控，B2）；preview 与正式运行同授权口径（先 `_resolve_data_source_link` 再校验，B3） |
| C 前端清理 | 删 `SourceCard/VersionTable/MetricTable` 3 死组件 + 死导出/死图标；**P1「已暂停至 HH:MM」徽标迁入 SourcesView 表格状态列**（补 P1 的账）；全局 `v-escape` ESC 关闭 8 弹窗 + 关闭按钮 `title="关闭"`；采集源表格分页；Dashboard 配额 `null<=0` 误判三分支；颜色令牌 `--c-hint` + 快照 JSON 换行；表单死键字段删除（与 A 组同删） |
| D 生产交付 | 快照脱敏补齐 proxy/proxies userinfo（`urlparse` 剥 `user:pass@` 保留 host[:port]，D1）；优雅关闭 `drain_inflight_runs(30)` + `_execute_run` CancelledError 按 cancelled 回写（D2）；根路径 `/healthz` 存活探针（不查 DB，编排 liveness 用，D3）；secrets 明文折衷文档（D4） |

- **secrets 明文是设计折衷，非待办**：源配置 `fetch.headers/proxy/cookies/login` 需引擎运行时真值，明文存 meta 库，生产依赖库文件权限；快照与 API 返回均已脱敏（cookies/login 置空占位、敏感头键剥离、proxy userinfo 剥除）。
- **零停机发布编排已演练（②b）**：`scripts/rollout_rehearse.py` 双 worker（8111/8112）并发触发同一源 → 恰好 1×200 + 1×409（跨进程单飞守卫 = `distributed_lock` + `find_active_run`）；SIGINT 持有在跑任务的 worker → 任务排干为 success、另一实例 /healthz 仍 200。运维手册见 docs/zero-downtime-deploy.md。
- 剩余待办：任务历史分页已做（②a，commit a53aef9）；零停机**编排演练已做**（②b）。

### 已达标（不用重做）

- 安全基线：SSRF/域名黑名单/表名注入白名单/越权守卫 已扎实（含 007936b 授权域名、本轮 safe_table_name + B2 裸 IPv6/尾点域名）
- 数据生命周期：原始 HTML 7 天 TTL、快照 TTL、asof 影子表清理 均有
- 交付可用：`/healthz` 存活探针 + 优雅关闭排干在跑任务（D2/D3，compose readiness 仍接 `/api/v1/health`）；零停机演练 ②b 通过（单飞守卫跨进程 + SIGINT 排干）
- Alembic 迁移在；CI（ruff + mypy + pytest + docker build + **frontend-crawl 前端闸**）齐
- 18 个 `test_crawl_*` 覆盖核心引擎（persist/security/quota/drift/batch/whole_site/templates…）+ 本轮 5 个新测试文件

## 二、用户体验 / 认知成本诊断

**病根：运维功能模型平铺给了业务用户。**

### 三个实证

1. **「数据源」名词三撞车**：侧边栏同时有 数据源管理（台账 sds_）、采集源管理、任务历史，采集源里还有「落库数据库（NL2SQL）」输出目标 → 用户看到两个「数据源」入口，不知道谁管谁。
2. **三套正交状态**：一行采集源上 状态pill（草稿/待审批/已批准）× 启用开关 × 最近运行 三个互不相关维度。
3. **五步向导全程高级参数**：新建要懂 类型/种子URL/允许域名/robots/限速/并发/XPath/cron/黑名单/配额/原始HTML保留 —— 运维词汇表。

### 三个推高门槛的设计选择

- 审批流（新建→提交→审批→批准→启用）：单管理员自服务场景 = 纯摩擦
- 归属数据源联动（先建台账才能归属）：业务用户无「台账」心智
- 模板不是默认路径：空白向导是主按钮，6 个模板藏二级弹窗

### 修复方向（可落地）

| 方向 | 做法 | 收益 |
|---|---|---|
| A. 两级界面 | ✅ 已落地（1d4da14）：新建默认「简单模式」：粘 URL → 自动识别（POST /crawl/detect）→ 保存；XPath/cron/黑名单/配额/raw retention 收进「高级模式」折叠 | 认知成本砍 70% |
| B. 模板优先 | ✅ 已落地（1d4da14）：顶栏新建默认弹模板市场（含「直接新建」跳简单模式）；自动识别按 URL 推荐模板可一键应用回填；空态引导卡补模板入口 | 起步即落地 |
| C. 术语收敛 | 「数据源」只留一个：台账→站点档案、落库→输出目标、采集源→采集任务 | 消灭最大歧义源 |
| D. 状态合并 | ✅ 已落地（384fe06）：非超管只见「运行中/已停止/异常」折叠态（审批/启用细节灰色小字后缀），启用开关列仅超管显示 | 列表一眼看懂 |
| E. 引导 | ✅ 已落地（384fe06）：采集源/站点台账空态给「这样开始」三步示例（含域名 code 提示） | 降低首跑失败 |
| F. 角色折叠 | ✅ 已落地（1cb8382）：超管驾驶舱开关可关审批流，合规通过即自动批准（复用 platform_settings 机制） | 单用户场景去重 |

## 建议下一步（优先级）

> 修复方向 A-F **已全部落地**：**A 简单模式 + B 模板优先**（1d4da14）、**C 术语收敛**（86380ee）、**D 状态合并**（384fe06）、**E 引导**（384fe06）、**F 角色折叠**（1cb8382）。本节诊断的体验瓶颈均已消除，无剩余方向项。

1. **P2 收尾**：任务历史分页（②a，commit a53aef9）与零停机发布编排演练（②b，scripts/rollout_rehearse.py 双 worker 并发单飞 + SIGINT 排干全过）均已完成 —— 见 docs/zero-downtime-deploy.md
