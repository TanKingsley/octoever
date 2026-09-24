# 爬虫板块优化报告（2026-08-30）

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

## 一句话结论

无崩线级事故隐患，但有 3 个真 P0（取消即泄漏浏览器进程 / 用户可控表名裸拼 ALTER / 配置并发写丢更新），以及一批新旧模块口径分裂的 P1。

## 🔴 逻辑侧（后端）

### P0 — 必修（本轮已修，见文末「修复记录」）

| # | 问题 | 位置 | 为什么重要 |
|---|---|---|---|
| 1✓ | 抓取器关闭不在 finally：取消/异常路径泄漏 httpx client + Playwright 浏览器进程 | `crawl/engine.py` run_crawl 末尾 | 调度器每分钟 tick，一个持续出错的渲染源即可耗尽 FD/进程打挂主机 |
| 2✓ | 用户可控表名裸拼 `ALTER TABLE`（f-string 进 `sa.text`） | `crawl/persist.py`、`crawl/versioning.py` | 至少语句被破坏 → 静默丢数据；开 multi-statement 即注入面 |
| 3✓ | 两 store 的 `threading.Lock` 从未 acquire（死锁），`Tenant.config` 读改写整包回写丢更新 | `crawl/source_store.py`、`crawl/data_source_store.py` | 并发 update 时后写者整体覆盖先写者 → 修改被静默丢弃 |

### P1 — 应修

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

### P2 — 可缓

- whole_site 命中率 >100% 致漂移判定失效（list_hit+content_hit 各计页）`crawl/drift.py`
- sitemap 全量 URL 列表一次性物化进内存 `crawl/engine.py`
- as-of 影子表名 `__asof_{id}` 非请求唯一，并发查询碰撞 `crawl/asof.py`
- `run_auto_check` 无整体超时（docstring 声称「带超时」不实）`crawl/compliance.py`
- `incremental`/`extract_config_id`/`fields` 三个死配置键（to_rag 之外的补充）
- 批量导入每行深拷贝整个 Tenant.config + 新 session，O(N²) `crawl/data_source_routes.py`
- fetcher `_decode_response` 与 parser `decode_html` 两套解码实现重复
- preview 不跑 `_resolve_data_source_link`，预览与正式运行授权域名口径不一致
- SSRF 对裸 IPv6 / 尾点域名边缘绕过 `crawl/security.py`

## 🖥️ 前端 UI 侧

### P0（本轮已修）

- **保存采集源无错误处理**：`SourceFormModal.vue` submit 只有 try/finally 无 catch → 失败静默、可能重复创建草稿。
- **批量删除口径自相矛盾**：`SourcesView.vue` 批量删除无状态门槛（单条限定 approved 仅超管）；后端 403 兜底所以非越权，但编辑器批量删 approved 源 → 静默部分失败、sel 清空无提示。

### P1 — 应修

- 数据源列表无 loading/error 态（loading 从未置 true、catch 静默）`stores/dataSources.js`
- 闭环开关首屏显示错误（loadAll 不含 loadCrawlConfig → 恒显示「已关闭」）`stores/sources.js`
- 「数据源」一词同页指两个实体（台账 sds_* vs 落库 ds_*），术语需统一
- 批量启停确认文案与实做不符（只动 approved 行）
- saveSource 成功后 loadAll 连带报失败（loader 不 catch）
- 新模块表单无域名/URL 校验（旧模块有 SSRF 前端拦截，强度断档）

### P2（摘录）

- 死代码：SourceCard/VersionTable/MetricTable 三组件零引用；store 死导出（loadSource/isAdmin/linkedSources）；icons.search；SourcesView 死 emit；App.vue toggleSidebar 死函数
- 全库无 ESC 关闭；纯图标按钮缺 title/aria；硬编码 `#889` 不走设计令牌；快照表格长 JSON 撑破布局；Dashboard 配额 `remaining:null ≤ 0` 误判已用尽；深度链接后编辑可能打开「新建」
- 采集源表格无分页（数据源模块有客户端分页，策略不一致）

## 🔩 跨面事实

- **数据源管理模块（sds_*）零 pytest**：18 个 `test_crawl_*` 全是旧链路，新模块只有未入库的 `/tmp/ws_site/smoke_ds.py`。最大测试盲区。
- **前端工程无 lint/单测脚本**：`frontend-crawl/package.json` 只有 dev/build/preview。
- ~~文档已知待办仍成立：黑名单重定向链未拦、任务历史无分页。~~ ✅ **两条都已修**（2026-09-24 订正）：
  **黑名单重定向链事前拦** = `crawl/fetcher.py::_hook_response`（`:327`，B10 —— 每跳响应先看 `Location`
  目标主机是否命中黑名单，命中即不跟随，**目标域名一个请求都不会发出去**）
  + `_raise_on_blacklist`（`:349`）逐跳兜底；
  **任务历史分页** = `crawl/routes.py::list_crawl_tasks`（`:1577`，`page` / `page_size`，上限 500，返回 `{items, total}`）。
  ⛔ 别照这句去找「没分页」「没拦重定向」的活干。

## 建议下一步（优先级）

1. 抽取链路配额门槛（P1#4，小改）
2. 配额并发双花（P1#5）
3. 数据源模块补 pytest
4. host 端口口径统一（P1#6）+ robots 保守拒绝（P1#7）—— 两个合规一致性

## 修复记录

| 日期 | 项 | 改动 |
|---|---|---|
| 2026-08-30 | P0#1 | engine.py 抓取器 close 移入 try/finally |
| 2026-08-30 | P0#3 | persist.py/versioning.py 表名标识符白名单校验 |
| 2026-08-30 | P0#4 | 两 store 读改写包锁（锁变真锁） |
| 2026-08-30 | 前端 P0 | SourceFormModal submit catch；SourcesView 批量删除状态过滤 + 数量反馈 |
| 2026-08-30 | P1#4 | 抽取链路配额门槛：`_read_crawl` 配额耗尽拒绝 + `fetch_budget` 透传（orchestrator 新增透传） |
| 2026-08-30 | 前端 P1 | `loadAll` 改 allSettled + 补 `loadCrawlConfig`（闭环开关首屏正确、写成功后刷新失败不再误报） |
