# 爬虫采集结果投放可选化 + JSON 列表接口支持（v0.33.0）

自 v0.32.x 爬虫板块 UI 迭代收口后，本版把采集闭环的**投放环节**做成可选与可后置：是否落库、落库到哪个库、或改输出 csv/xlsx 文件，均由任务前（源配置）与任务后（跑完推送）两处配置；同时收窄留存 TTL 以控存储。随附把遗留的「列表源为 API JSON 接口」支持一并落地。

## v0.33.0 — 结果投放可选化 + JSON 列表接口（2026-09-02，105912d）

### 结果投放可选化（output.mode）

- **产出去向三分**（`output.mode ∈ {db,none,file}`）：`db`=落库到目标库（**缺省/非法值统一归一为 db**，存量源/旧 API/存量测试零扰动）；`none`=不落库；`file`=不落库但每跑自动写 csv/xlsx 文件（`output.file_format`，默认 csv）。mode/file_format 均属**敏感字段**，改即触发重新审批。
- **新源默认不落库** = 前端新建向导默认发 `mode:"none"`（后端不改默认，存量不变）；向导⑤改为「产出去向」分段控件（db 显目标表/冲突策略/落库数据库，file 显格式，none 提示跑完可推送或导出）。
- **不落库恒留存**：`none`/`file` 运行**完全不碰 connector/业务库**（零落库、零 NL2SQL 接线），产出非空则留一份**空表留存快照**（`crawl_versions` 记 `target_table=""`，含脱敏后源配置）；run 行落库表列显 `—`，投放状态从留存快照推导（`crawl_runs` 零迁移）。
- **跑后推送落库**（`POST /tasks/{run_id}/deliver/db`，editor）：读该 run 留存快照 → `write_rows_to_table`（与落库路径共用同步写）+ 闭环接线（`effective_extraction_link()` 时 `_ensure_crawl_landing_queryable`）+ 记一条**具体表**快照 + 回填 run 行；守卫 404→running 409→已落库 400→无留存 400→ds 不存在 400。空表留存快照 **restore 被禁**（抛「未落库…先推送落库」），具体表快照可 restore/as-of/NL2SQL 深链。
- **文件导出**（`GET /tasks/{id}/export?format=csv|xlsx`）：落库 run 走落库表、未落库留存 run 走留存快照（产物文件先命中），无留存仍 400；csv 带 UTF-8 BOM + Excel 公式注入防护，`_crawled_at` 不导出。
- **文件输出自动落盘**（新增 `crawl/artifacts.py`）：`output.mode=file` 运行把产出行写 `data/{tenant}/crawl_export/{run_id}_*.csv/xlsx`（原子写 + 跨日命中），调度器每日按 `CRAWL_EXPORT_TTL_DAYS` 清理。
- **TTL 默认收窄 30→7 天**（存储优先，`crawl_snapshot_ttl_days` 统一管所有 `crawl_versions` 快照——含不落库留存与落库源版本历史/restore/as-of 窗口；`crawl_export_ttl_days` 管产物文件）。
- **前端任务面**：新增 `TaskDeliverModal`（任务投放抽屉：推送落库 + 导出文件）；三个任务面（任务历史/详情抽屉/采集源详情）未落库成功 run 显「推送落库」，导出扩展为 target_table 或 success&&produced>0 均可；快照表空表快照标「保留」+ 恢复禁用；store 收敛 admin datasources + delivery/export action。

### 随附：JSON 列表接口支持（先前遗留 WIP 收口）

- `list_page` 源当列表页为**返回条目数组的 API 接口**时：`parse.data_path` 点分路径定位条目数组（`$.`/空=根）、`parse.url_field` 取条目 URL；未显式配置 data_path 时按响应体形态自动探测（`{`/`[` 开头即按 JSON 解析）。
- `crawl/parser.py` 新增 `extract_urls_from_json`（同 `_select` 的 XPath/CSS 双口径复用）；engine 列表分支与 compliance `_selector_check` 同口径（JSON 模式抽条目 URL 验命中，替代 HTML `<a href>` 抽取），JSON 源不再误走 extract_links。
- 前端向导与详情面板补 data_path/url_field 字段；文档 §2.1/§5.2/§5.3 同步。

### 测试与验证

- 新增后端专项 172 用例过（`TestPersistOutputMode`/`TestDelivery`/`TestVersioningDelivery`/JSON 解析/导出守卫），覆盖受影响 5 个 `test_crawl_*` 文件。
- live API 冒烟全流程绿：none 源→立即抓取→`target_table=""`+留存快照→导出 csv/xlsx→`deliver/db`→run 行回填+landed→重复 push 400；file 源→`data/default/crawl_export/{run_id}_*.csv` 落盘。
- module-description 同步：§2.1（33 文件 7475 行，补 artifacts/detect/redact）/§5.4（mode/恒留存/投放/导出）/§5.5/§6/§7.1（31 端点）/§9（TTL 新默认+两个新 env）/§12（26 文件 590 用例）。

## 部署要点

- **无新迁移 / 无新表**：mode 语义走 `Tenant.config` JSON，投放状态从留存快照推导，`crawl_versions`/`crawl_runs` 表结构零改动。
- **新增环境变量**：`CRAWL_EXPORT_TTL_DAYS`（默认 7，导出文件保留天数，0=永久）、`CRAWL_EXPORT_DIR`（默认空=`data/{tenant}/crawl_export`）。
- **默认值变更**：`CRAWL_SNAPSHOT_TTL_DAYS` 默认 30→7（统一管所有 crawl_versions 快照，含落库源版本历史/restore/as-of 窗口——想保留更长历史调回该 env 即可）。
- **升级方式**：`git pull && docker compose restart octoever`（源码 bind mount，无需重建镜像）；`.env` 改动需 `docker compose up -d` 重新创建容器。
