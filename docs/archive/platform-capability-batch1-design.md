# 平台通用能力补齐 · 批 1 设计稿

> 2026-10-24 起草，**四项全落地**（1-1 / 1-2 / 1-3 / 1-4，2026-10-25，未提交）——
> 实现中改掉的地方见各节「落地补充」，与正文有出入时**以落地补充为准**。
> 四项：资产台账 / 任务级血缘 / 分类分级联动 / 指标服务 API。
> 背景见《交管需求差距评估》那份口头清单：这四项是需求里**与行业无关、且能长在现有模块上**的部分。
> 判断标准：换个行业还得有 ✔ / 现有接缝能复用 ✔ / 补上能同时喂饱多个需求 ✔。

---

## §0 共同前提（四项都适用，先看完再往下）

### 0.1 存储放在哪

本仓已有两种治理信息存储形态，选型有明确分界：

| 形态 | 用在什么上 | 现有例子 |
|---|---|---|
| **元数据库表（ORM）** | 需要**查询 / 聚合 / 联表**的对象 | 数据源、抽取任务、采集运行、成本记录 |
| **租户 JSON 台账** | 只是给某个对象**贴标签**，且读取常在热路径上 | `data_levels.json`、`masking.json`、`column_annotations.json` |

批 1 的分配：

- **资产台账 → 元数据库表**。它要被大屏按资产聚合调用量/质量/成本，JSON 做不到。
- **血缘 → 元数据库表**。要按方向遍历、要按表反查上下游。
- **分级 → 保持 JSON**（不动存储）。本批只加"读分级做决策"的消费点。
- **指标服务 → 不新增存储**。复用语义层已有的 `Metric`。

### 0.2 建表必须两条腿一起走

本仓线上是 **create_all 模式**（`init_meta_db()` 无条件建表，没有 `alembic_version`），但仓库里仍要交 alembic 迁移给跑迁移的用户。三条硬要求：

1. **模型必须 import 进 `models/__init__.py`**。漏了这一行，`create_all` 时那张表**根本不建**，而错误会落在很久以后别人的用例上（`models/__init__.py` 里 `agent_attachment` 那条注释就是踩过的坑）。
2. **alembic 迁移必须带幂等守卫**：`ensure_*` 兜底腿可能已经建过表，`op.create_table` 要能静默跳过。范式照 `alembic/versions/b2c3d4e5f6a7_add_agent_policy_hits.py` 抬头那套"逐表守卫 + 索引补建"。
3. **两条腿的 schema 必须同构**：索引名逐字取自模型的 `__table_args__`。

### 0.3 三条通用纪律

- 🔴 **fail-soft 必须计数**。台账/血缘写入都不许阻断主流程，但"静默吞掉"是另一种缺陷：每类失败各给一个 counter，进 `/metrics`。
- 🔴 **新端点必须同批回答"用户从哪点进去"**。没有入口的能力等于没做（这条是账本里反复出现的教训）。
- 🔴 **改 `.py` 要重启 :8000**（无 `--reload`）。

---

## §1 资产台账（catalog persistence）

### 1.1 要解决什么

现在的"数据地图"是**只读派生**：每次打开从内省结果现拼，不落任何存储（`admin/datasource_catalog.py:3` 明写"不新增任何存储"）。后果：

- 没有资产台账 ⇒ **没有责任人、没有描述、没有更新时间、没有生命周期**；
- 表被删/改名后，历史无从追溯；
- 资产大屏没有统计底座。

### 1.2 数据形状

新表 `data_assets`（`models/catalog.py`）：

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | String(32) PK | |
| `tenant_id` | String(64) idx | |
| `datasource_id` | String(64) idx | 空串 = 空间生成库（`generated_data`） |
| `db_name` | String(128) | |
| `table_name` | String(255) | |
| `asset_type` | String(16) | `table` / `view` / `generated` |
| `display_name` | String(255) | 内省时自动填；**仅当为空时**才更新 |
| `description` | Text | **人填**，内省不覆盖 |
| `owner` | String(128) | **人填** |
| `tags` | String(255) | **人填**，逗号分隔 |
| `status` | String(16) | `active` / `deprecated` / `missing` |
| `first_seen_at` / `last_seen_at` | String(20) | 内省写入 |
| `created_at` / `updated_at` | String(20) | |

唯一键：`(tenant_id, datasource_id, db_name, table_name)`。

**粒度只到表**。列级治理信息继续走 `column_annotations.json` 与 `data_levels.json`——不要给每一列建一行，那会让台账表在宽表库上膨胀到不可维护。

### 1.3 写入接缝

| 时机 | 做什么 | 位置 |
|---|---|---|
| 打开某数据源目录 | 内省结果 → UPSERT（只刷 `last_seen_at` / 空 `display_name`） | `admin/datasource_routes.py` 的 `GET /{ds_id}/catalog` |
| 显式"同步资产" | 对租户下全部数据源跑一遍 UPSERT | 新端点 `POST /catalog/sync` |
| 人工编辑 | 更新 `description/owner/tags/status` | 新端点 `PUT /catalog/assets/{id}` |

🔴 **三条护栏**（每条都能静默毁掉台账）：

1. **内省失败 ≠ 资产消失**。连不上库时只跳过，⛔ 不许把该数据源的行标成 `missing`——否则一次网络抖动就把台账清空。
2. **UPSERT 不许覆盖人工字段**。`description/owner/tags/status` 只在 PUT 里改；`display_name` 只在**原值为空**时补。
3. **表在库里不见了 → 标 `missing`，⛔ 不删行**。删除由人确认（`status=deprecated` + 手工清理任务）。

### 1.4 读接口与入口

- `GET /api/v1/catalog/assets?datasource_id=&q=&owner=&status=&page=`
- `GET /api/v1/catalog/assets/{id}`（含列级详情：内省列 + 分级 + 标注 + 引用）
- 前端入口：复用现有数据地图弹层（`static/js/app.js:3028`），每张表加"登记/编辑"；工具栏加"同步资产"。⛔ 不新建一级导航。

### 1.5 兼容

台账为空时，目录页**照旧走实时内省**，UI 标"未登记"。⇒ 老租户升级后行为不变，台账随使用自然沉淀。

### 1.6 验收判据

| 判据 | 装置 |
|---|---|
| 内省失败后台账行数与 `status` 均不变 | pytest（mock 连接失败） |
| UPSERT 两次不产生重复行；人工字段逐字节不变 | pytest |
| 表消失只变 `status`，行数不变 | pytest |
| 空台账时目录接口仍返回内省结果 | 复用现有目录用例 |

---

## §2 任务级血缘（lineage）

### 2.1 要解决什么

现在的"引用"是**谁在用它**（指标/术语/关联/收藏/语料五类反查，`admin/datasource_catalog.py:69`）。它答不了"这张表的数据从哪来、到哪去"。而这件事的**数据其实已经在库里**：抽取任务知道 source 与 target，爬虫有 `CrawlHandoff`。缺的是把它们写成一张可查询的边表。

### 2.2 数据形状

新表 `data_lineage_edges`：

| 列 | 说明 |
|---|---|
| `id` | PK |
| `tenant_id` | idx |
| `from_ref` | 上游标识：`crawl:<source_id>` / `asset:<datasource_id>:<db>.<table>` / `file:<upload_id>` |
| `to_ref` | 下游标识：同上 |
| `edge_kind` | `crawl_landing` / `extraction` / `manual` |
| `task_id` / `run_id` | 产生这条边的作业（可空） |
| `column_map` | JSON，可空；v1 只留位，⛔ 不解析 |
| `status` | `active` / `stale` |
| `created_at` / `updated_at` | |

唯一键 `(tenant_id, edge_kind, from_ref, to_ref, task_id)`——同名任务重复跑只更新时间，不新增边。

> 用 `kind:identifier` 字符串而不是多态外键：上游可以是爬虫源、文件、另一张表，外键列会变成三个可空列 + 三个索引，查询反而更难写。

### 2.3 写入接缝

| 作业 | 位置 | 写什么 |
|---|---|---|
| 爬虫落库 | `crawl/persist.py` 写出 `target_table` 的那一处 | `crawl:<source_id>` → `asset:…<target>` |
| 抽取落库 | `extraction/engine_persist.py` 建表/写入处 | 源（表或文件或爬虫产物）→ `asset:…<target_table>` |

🔴 **只在真正写出成功后记边**。与"心跳真发出才置位账本"同一条纪律：请求失败、被拦截、目标表没建成，都不许留边——否则血缘图会长出根本不存在的链路。

### 2.4 查询

- `GET /api/v1/catalog/assets/{id}/lineage?direction=up|down&depth=3`
- 遍历用**应用层 BFS**（深度上限 3），不写递归 CTE：SQLite / MySQL 8 / 老 MySQL 对递归 CTE 支持不一致，而这张表规模小、深度浅。
- 返回 `{nodes: [...], edges: [...], truncated: bool}`，前端画简图。

### 2.5 红线

1. 🔴 **v1 明确不做 SQL 解析血缘**。从 SQL 文本推断 source→target 误报率高，一旦把图污染，后面没人敢用。只做"作业执行时声明的事实"。
2. 🔴 **边不做物理删除**。上游消失时保留边并标 `stale`——历史链路本身就是要保留的信息。
3. 🔴 **写入失败不得阻断落库**，但必须计数（`lineage_write_fail_total`）。
4. 🔴 **历史回填单独开工**。可以写脚本从 `crawl_runs` / 抽取任务历史补边，但它必须与"新流生效"分开交付、分开验证；⛔ 不在上线同一批里跑。

### 2.6 验收判据

| 判据 | 装置 |
|---|---|
| 落库成功 → 有边；落库失败 → 无边且计数 +1 | pytest（注入异常） |
| 同任务重复跑 → 边数不变、`updated_at` 变 | pytest |
| 上游表删除 → 边仍在且 `status=stale` | pytest |
| 上下游各能按 depth 截断 | pytest |

### 2.7 落地补充（2026-10-25，实现时定下的细节）

1. **`task_id` 的语义 = "作业身份"，不是"这次运行"**：爬虫传**采集源 id**（重跑同一源不新增边）、
   `run_id` 传本次 run；抽取传抽取任务 id。⇒ 唯一键 `(tenant, kind, from, to, task)` 才真的幂等。
2. **`stale` 的触发点收在「同步资产」**：标完 `missing` 之后调 `mark_stale_for_missing_assets(ds)`，
   只把**该数据源** missing 资产相关的边改状态（🔴 不删行）。目录页**不触发**（它传的是过滤后的列表）。
   边被再次声明时自动回到 `active`。
3. **`db_field` 源的口径**：`_read_db` 走空间默认连接、没有数据源上下文 ⇒ 记成
   `asset:space:<db>.<table>`。⚠️ 与台账里默认库那条 `asset:<datasource_id>:…` **可能 join 不上** ——
   登记为 v1 已知限制，⛔ 不为此改读取路径。
4. **没有稳定标识的源（`server_dir`）v1 不记边** —— 编一个路径当 id 只会制造假链路。
5. **外部 sink（`output.conn` 直写）不记边**：只写不查，不是平台可消费的资产。
6. **BFS 的截断口径**：单层取 `MAX_EDGES+1` 条，超了置 `truncated=true`；界面必须显示
   「图被截断 —— 这里可能不全」。⛔ 静默截断会让残缺的图看起来像全貌。

---

## §3 分类分级联动（level → masking）

### 3.1 要解决什么

分级现在是**纯台账**：`data_levels.json` 存在、前端能打标，但脱敏引擎**根本不读它**（`utils/data_masking.py` 只读 `masking.json`，出口只看 `req.enable_masking`，`api/pipeline.py:1175`）。"开展分类分级"若指合规落地，只登记不算。

### 3.2 方案（v1 取最保守的一条）

**分级只影响出口展示，不影响 SQL、不影响 RLS、不改变数据语义。**

新增配置 `level_policy`（放在 `masking.json` 的兄弟键里，或独立 `level_policy.json`，二者择一，⛔ 别混进 `masking.json` 的规则体）：

```json
{
  "sensitive": {"min_role_level": 40},
  "core": {"min_role_level": 100}
}
```

语义：请求方角色等级 **低于** `min_role_level` 时，该级别的列**强制脱敏**（复用现有脱敏函数，不再新写一套）。

调用点：`pipeline.py:1175` 的出口块改为 `masker.apply(columns, rows, ctx)`，由 `apply` 内部综合：

1. `masking.json` 里显式规则（原有逻辑，优先级最高）；
2. `level_policy` 命中且角色不足（新增）；
3. 否则原样返回。

### 3.3 红线

1. 🔴 **缺键 / 文件不存在 ⇒ 行为与今天逐字节相同**。⚠️ 注意这和「租户能力门控缺键必须=开」**方向相反**——那里缺键要放行用户，这里缺键不能改变查询输出。两条默认值规则别互相套用。
2. 🔴 **只作用于展示出口**。⛔ 不参与 RLS 谓词、⛔ 不参与成本防护判定、⛔ 不影响缓存键（缓存的是原值）。
3. 🔴 **每次因分级而脱敏必须可计数**（`mask_by_level_total{level=}`），否则"到底拦没拦"只能靠翻代码。
4. 🔴 管理员/超管是否豁免：**v1 不豁免**（按 `min_role_level` 正常判），把"谁该看"交给配置，⛔ 不写死例外。

### 3.4 入口

现有分级打标 UI 已在数据地图弹层（`static/js/app.js:3415`）。本批只在其旁加一行说明："该级别会影响低于 X 级用户的**展示脱敏**"，让打标的人知道后果。

### 3.5 验收判据

| 判据 | 装置 |
|---|---|
| 无 `level_policy` 时，输出与改动前逐字节相同 | 现有脱敏用例全绿 |
| 命中 core 且角色不足 → 该列被脱敏，其余列不变 | 新用例 |
| 命中分级但 `enable_masking=false` → **不脱敏**（总开关优先） | 新用例 |
| RLS 谓词、成本防护判定不受分级影响 | 各现有用例 |

### 3.6 落地补充（2026-10-25 实现，与上文有出入的以此为准）

1. **独立文件** `data/{tenant}/level_policy.json`（`LevelPolicyStore`）：`masking.json` 的
   GET 直接把 `{table: {column: rule}}` 整块吐给前端，多一层键会同时改解析与界面形状。
2. **`role_level` 是显式形参**：`apply_with_report(..., role_level=None)`。**不传 = 老行为**
   —— 5 处既有调用点与 3 份用例一个字不改；生产里只有 `api/pipeline.py` 那一处传
   `get_role_level(role)`。`apply()` 原样转发。
3. 🔴 **出口只有列名、没有表名** ⇒ 分级按**列名跨表合并**，同名取**最严**级别
   （`DataLevelStore.column_levels()`）。方向是**多脱敏**，⛔ 不会漏；副作用是同名列
   可能被误伤 —— v1 接受，与字段标注的「同名列跨表共用」是同一类边界。
4. **掩码函数**：列名命中 `MASK_RULES` 关键词 ⇒ 复用那条规则；否则定长兜底 `"***"`。
   分级命中**不看值正则**（级别是承诺，⛔ 不像自动检测那样能放行）。
5. **优先级**：显式规则 > 分级 > 自动检测。显式规则已覆盖的列**不再二次打码**
   （二次打码的幂等性没有保证），也⛔ 不计入分级计数。
6. **计数** `mask_by_level_total{level=}` 按「**真被改过值的列**」计（整列为空 ⇒ 不计），
   否则计数不能当「到底拦没拦」用。
7. **审计**：分级命中的列在 `MaskReport.rules` 里记成 `分级-<显示名>`（如 `分级-核心`），
   `masked_columns` 照常只记列名。
8. **入口**：`mask-config-modal` 顶部一行四个下拉（`GET/POST /api/v1/masking/level-policy`）。
   🔴 **权限读写分离**：读 `masking_config`（60，弹层要能渲染当前值）、写 `system_config`（100，
   与 RLS 同一条纪律）—— 这条配置会改变**所有人**（含管理员）看到的查询结果，分析师若能写，
   就能把自己以上的角色全遮住。非管理员看到的四个下拉是置灰态。同一轮把「敏感未脱敏」的统计口径改成
   **敏感但无保护**（既无规则、该级别也没配闸门）—— 否则配了策略后该数字恒为假警。
9. 用例：`tests/test_level_policy.py`（30 条；10 处变异实测红，其中「缺策略不变」需
   **两处同改**才红 —— 早退那行只省 IO、不改变输出，docstring 已如实写明）。

---

## §4 指标 / 数据集服务 API

### 4.1 要解决什么

平台对外现在只有两条口子：`/query`（自然语言→SQL）和 `/execute`（裸 SQL）。**没有"按指标取数"**——这是对外集成最常用、也最该被治理的形态（口径可控、权限可控、可计费）。

顺带补三个对外可用性缺口：OpenAPI 无 `securityScheme`（Swagger 里没法 Authorize）、API Key `scopes` 恒 null（`models/core.py:118`）、SDK 只有 JWT。

### 4.2 数据形状

不新增存储。请求体：

```
POST /api/v1/metrics/query
{
  "metric": "<id 或 name>",
  "dimensions": ["region", "dt"],
  "filters": {"region": ["A", "B"]},
  "time_range": {"field": "dt", "start": "2026-01-01", "end": "2026-03-31"},
  "limit": 1000
}
```

服务端用 `Metric` 的 `expr / default_table / default_filter` 拼：

```sql
SELECT <dims>, <expr> FROM <default_table>
WHERE <default_filter> AND <filters> AND <time_range>
GROUP BY <dims> LIMIT <limit>
```

字段名走**白名单校验**（表名/列名必须已出现在该数据源的 schema 里），⛔ 不拼裸用户输入。

### 4.3 关键：执行必须复用同一条链

🔴 生成的 SQL 不能新开执行路径，必须依次过：

1. `validator` 只读校验（同 `/execute`）；
2. **RLS 注入**——注入点仍是 `api/pipeline.py:1056` 那一处（SQL 选定后 / 执行前），⛔ 不是每个候选各注一次、⛔ 不是新写一个注入函数；
3. **成本防护**（`utils/query_cost_guard.py`）；
4. 执行 + 出口脱敏（含本批 §3 的分级联动）。

> 这四条少任何一条都是"开了个绕过治理的后门"。特别是 RLS：新增读入口必须逐个确认，账本里已有一条"`/schema/preview` 还没接"的欠账，别再添第二个。

### 4.4 对外契约三件套

| 项 | 做法 |
|---|---|
| **OpenAPI 安全声明** | 自定义 `app.openapi()` 注入 `HTTPBearer` + `ApiKeyAuth`（header `X-API-Key`）。**只声明不改鉴权**——鉴权仍由中间件负责 |
| **API Key scopes** | `scopes` 列从 null 启用为 JSON 数组：`metrics:read` / `assets:read` / `query`。**空 = 全权**（兼容老 key）；非空时按 scope 判，越权 403 |
| **SDK** | `sdk/octoever_sdk/client.py` 加 `metrics.query()` / `assets.list()`，并支持 `api_key=` 构造；顺手修正 README 里失效的 `admin/admin123` 示例 |

### 4.5 红线

1. 🔴 **指标可见性在服务端判**（`Metric.visible_to(role)`），⛔ 不能只靠前端隐藏。
2. 🔴 **未发布指标对非数据团队不可见**——沿用现有 `visible_to` 语义，不另立规则。
3. 🔴 **指标服务也要计费**（`record_type="query"`，成本归属沿用现有 contextvar），否则成本页会出现一个不花钱的黑洞。
4. 🔴 **`/metrics` 端点名称别和 Prometheus 的 `/metrics` 撞**：路径用 `/api/v1/metrics/query`（在 `/api/v1` 下），Prometheus 的在根路径，别搞混。

### 4.6 验收判据

| 判据 | 装置 |
|---|---|
| 指标服务 SQL 命中 RLS（构造有规则租户，结果被过滤） | pytest（变异：去掉注入 ⇒ 必须红） |
| 成本防护能拦住全表扫指标 | pytest（变异：绕过 guard ⇒ 必须红） |
| 未发布指标对普通角色 404/403 | pytest |
| scope 为空的老 key 行为不变；scope 不含 `metrics:read` 时 403 | pytest |
| `/openapi.json` 含 securitySchemes | pytest |

### 4.7 落地补充（2026-10-25 实现，与上文有出入的以此为准）

1. **代码落点**：端点 `api/routes_metrics.py`（前缀 `/api/v1/metrics`）；作用域
   `utils/api_scopes.py`；中间件接线 `middleware/tenant.py::_dispatch_apikey`；
   OpenAPI `main.py::_custom_openapi`；装置 `tests/test_metrics_api.py`（46 条，
   13 处变异实测红）。v1.1 又加了 6 条列表契约用例（见 §4.8）。
2. 🔴 **`record_type="query"` 落不了地（有意偏离 §4.5 第 3 条）**：`cost/store.py`
   的 `RECORD_TYPES` 里没有 `query`，且这里**没有 LLM token 可记** —— 硬塞一行
   0 成本记录只会给成本页造出一批假行。v1 的计费口径**改为**「审计一条
   `指标查询` + `metrics_query_total{tenant,status}` 计数」。要真计费时先给
   `RECORD_TYPES` 定一个「非 token 计费」的形态，别在指标服务里临时加。
3. **白名单是两级**：表/维度/过滤列/时间列必须命中 `get_all_tables_info()`；
   `metric.expr` 里的标识符必须命中该表列 **或** `_EXPR_ALLOWED`（函数/关键字）。
   ⚠️ 扫描前先摘掉单引号字面量（`CASE WHEN s = 'paid'` 的 `paid` 不是标识符），
   否则正常口径会被误判 400。v1 **只支持单表**，跨表口径在这里就是 400 —— 报错
   好过静默算错（`Relation` 留给二期）。
4. **指标值列名固定为 `metric_value`**（⛔ 不用 `metric.name`）：指标名通常是中文，
   而列名走 ASCII 标识符白名单；固定别名让机器调用方的取数形状稳定。
5. **可见性 = 服务端 `Metric.visible_to(role)`，不可见与不存在共用同一个 404**
   （403 等于告诉对方「这个指标存在」）。
6. **作用域是「空 = 全权」**：`NULL` / `[]` ⇒ 不限制（历史 key 全是 NULL，否则
   升级即断）；非空 ⇒ 只能进 `_PATH_RULES` 里登记过的路径，**未映射一律拒**
   （fail-closed）。⚠️ `[""]` 是**写错**，直接 400 —— 静默忽略会把它变成全权限。
   判定有两层（中间件 `check_request_scope` + 端点 `require_api_scope`），
   ⛔ 别以为拆掉一层就该红：只有「未映射路径」那条用例是单层靶子。
7. **`X-API-Key` 头是新增的第二入口**：只认 `oct_` 前缀，与
   `Authorization: Bearer oct_...` 完全等价；非 `oct_` 的值被忽略（不喂给 JWT 解析）。
8. **`/api/v1/metrics` 已登记进 `MODULE_ROUTES["nl2sql"]`**（闸门 `require_module("nl2sql")`）。
   同轮修了**一处既有红**：`/api/v1/column-annotations` 与 `/api/v1/rls` 在 HEAD 上
   没登记进 `NON_MODULE_ROUTES`，`test_module_routes_coverage` 一直红着（不是本批引入）。
9. ✅ **SDK 顺带项（§4.4 第三行）已在 v1.1 做完**（§4.8）：
   `metrics.query()` / `metrics.list()` / `api_key=` 构造。`assets.list()` 仍未做 ——
   它要定「资产目录对机器凭据开哪条读路径」，那是独立产品决策（v1.1 明确了
   「`assets:read` 必须绑管理员用户」，见 `preview-sample-governance-design.md` §5）。

### 4.8 v1.1 落地补充（2026-10-25）

#### v1.1 做了什么

1. ✅ **`GET /api/v1/metrics`** —— 机器读契约（发现指标用）。
   - 逐条 `Metric.visible_to(role)`，不可见 = **不出现**（⛔ 不是 403：
     列表里逐个报错等于报出「还有哪些指标存在」，与查询端点「共用 404」同口径）。
   - ⛔ **不下发 `expr` / `default_filter`**：只给 `id / name / aliases / format /
     target / category / definition / owner / version / default_table / published`。
     要数就调 `POST /query` —— 否则「不新开执行路径」这条红线名存实亡
     （调用方会开始自己拼 SQL）。字段白名单是 `_LIST_FIELDS` 常量，不是 `to_dict()`。
   - `q` 在 `id/name/aliases` 上做大小写不敏感子串匹配，`category` 精确匹配；
     排序固定 `(category, name, id)`。
2. 🔴 **作用域路径改为无尾斜杠**：`_PATH_RULES` 的 `/api/v1/metrics/` → `/api/v1/metrics`。
   `startswith` 因此同时覆盖集合路径与 `/query`。写成带尾斜杠会让**列表端点**对
   只授了 `metrics:read` 的 key 变成「未映射路径」⇒ 读不了自己有权读的清单。
3. ✅ **SDK**：`Client(api_key=...)` 走 `X-API-Key`；`client.metrics.list()` /
   `.query(metric, **kwargs)`。`_Metrics` **刻意没有** `sql=` / `execute=` 方法 ——
   有结构判据钉着（`test_no_sql_entrypoint`）。
4. **装置**：`tests/test_metrics_api.py` +6 条（6 处变异，接入 `MUTATIONS`，
   实测 6/6 红）；新增 `tests/test_sdk_client.py` 7 条（4 处变异，实测 4/4 红）。
   > ⚠️ 本文件此前的 13 处变异是**手工跑的**、没有 `MUTATIONS` 表；下次动
   > `routes_metrics.py` 前先想清楚这 13 条还会不会红（别当成已有装置）。

#### 延后两项（有意，不是漏）

| 项 | 为什么不做 | 什么时候做 |
|---|---|---|
| **结果缓存** | ① 指标服务没有 LLM token，贵的部分不存在；② 缓存键**必须**含策略指纹 + 角色 + 数据源，否则重演 `_sample_cache` 那种「A 的行喂给 B」（见批 1-5）；③ 还要一并设计「改口径 / 改策略后旧缓存失效」两条失效路径 | 真出现高频重复调用时，**先写设计稿**，别当配置开关加 |
| **按 key 用量统计** | 现有 `metrics_query_total{tenant,status}` + 逐条审计已经能答「谁在用、成功率」；按 key 拆分的真实需求是**计费/配额**，而批 1-4 已确认本仓没有「非 token 计费」的形态（§4.7 第 2 条）。光加 Prometheus label 没有读取面 = 加了没人看 | 先定「用量面在哪」（候选：API Key 管理页每行「近 7 天调用 / 失败」列），一次做「采集 + 展示」 |

---

## §5 顺序与依赖

```
1 资产台账 ──→ 2 血缘（to_ref 用资产标识，先有台账更顺；也可用字符串解耦并行）
3 分级联动（独立，可插空档）
4 指标服务（独立；建议放最后，顺带复用 scope 体系）
```

推荐交付顺序 **1 → 2 → 3 → 4**，每项单独一批、单独验收。理由：1 是 2 与后续资产大屏的数据底座；3 改动面最小、风险最低，最适合插在 2 与 4 之间做缓冲；4 的验收最重（涉及对外契约），放最后。

---

## §6 全局验收与登记

- **后端用例**：每项的"验收判据"表各写一组；只跑受影响文件，⛔ 不跑全量。
- **变异**：§4 的三条（RLS / 成本防护 / 可见性）必须各有红色变异，否则是假绿。
- **前端入口**：本批不新增前端视图，只改数据地图弹层与工具栏；改动按"最小验证"走结构检查，⛔ 不手验。
- **观感类**（弹层里的新按钮、血缘简图、说明文案的排版）**一律登记到 `pending-browser-verification.md`**，⛔ 不写"已验"。
- **文档**：落地后更新 `docs/product.md` 数据治理一节 + `docs/README.md` 合并账不需要动（这是新增设计稿，不是合并）。

---

## §7 明确不做（防止范围外溢）

| 不做 | 为什么 |
|---|---|
| SQL 解析血缘 | 误报污染图；v1 只记作业声明的事实 |
| 完整数仓分层（ODS/DWD/DWS/ADS） | 是项目咨询，不是平台能力；平台的正确位置是给"数据集抽象"（批 2） |
| 自动分级识别 | 正则识别当前只用于**建议脱敏规则**，回写分级需要人工确认流，v1 不做 |
| 把分级迁到元数据库 | 热路径外的 JSON 足够，迁移收益为零、风险不为零 |
| 资产台账列级建行 | 宽表库上会膨胀；列级继续走 annotations + levels |
| 血缘历史回填与新流同批 | 回填是独立脚本、独立验证，必须分开 |
| 新开执行路径 | 指标服务必须复用 pipeline 的校验/RLS/成本防护/脱敏四步 |
