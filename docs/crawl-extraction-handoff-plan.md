# 采集 → 提取 工序联动（handoff）· 实施落地方案 v1

> **状态**：🟡 **待开工**（2026-10-22 定稿）。产品行为见 [`docs/crawl-extraction-handoff-prd.md`](crawl-extraction-handoff-prd.md)。
> **依据**：2026-10-21 / 10-22 只读核查，每条判断带 `文件:行号`。⚠️ 未验的地方行内标「未验」。
> **前置**：快照 TTL 已由 7 天降为 2 天（`config.py:136-140`，2026-10-22）。
> **规模**：D1+D2 约 5~8 人日，D3 约 2~3 人日，D4 可延后。
> 🔴 **本文有两条"施工红线"**（§2.3、§4.4），它们在设计阶段看不出来，改错会静默出错。

---

## §0 分批总览

| 批 | 内容 | 依赖 | 交付 |
|---|---|---|---|
| **D1** | 联动事件表 + 落库后置位 + 对账 | 无 | 后端 + 用例 |
| **D2** | 提取侧消费：新读模式 `landing` + 合批 + 认领 + 回写口径 | D1 | 后端 + 用例 |
| **D3** | 链路视图 + 配置面「下游联动」+ 重放 | D1/D2 | 后端 API + 前端 + 结构检查 |
| **D4**（可延后） | 链路级告警文案 + 容量治理（差异快照） | D3 | 后端 |

> 🔴 **D1 与 D2 必须同批上线**。只做一半会出现「有事件没人消费」——比现状更难排查。

---

## §1 数据模型

### 1.1 新表 `crawl_handoffs`（元库）

落 `src/octoever/models/crawl.py`，与 `crawl_runs` / `crawl_versions` 同库。
**每一条 = 「某一趟 run」×「某一个消费它的提取任务」**。

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `tenant_id` | String(64) NOT NULL | |
| `source_id` | String(32) NOT NULL | 采集源 |
| `run_id` | String(32) NOT NULL | `crawl_runs.id`（连续任务 = **父行** id） |
| `round_id` | String(32) DEFAULT '' | 连续任务的轮次账本 id；非连续为空 |
| `snapshot_id` | Integer NULL | `crawl_versions.id` —— **精确取数选择器**（见 §2.3） |
| `extraction_task_id` | String(32) NOT NULL | 消费方 |
| `kind` | String(8) NOT NULL | `db` / `file` |
| `target_table` | String(128) DEFAULT '' | |
| `datasource_id` | String(64) DEFAULT '' | 空 = 空间默认库 |
| `artifact_ref` | String(255) DEFAULT '' | `kind=file` 时用（v1 只记录不消费） |
| `rows_total` | Integer DEFAULT 0 | |
| `rows_new` | Integer DEFAULT 0 | **本次真新增行数**（写行分桶的 `inserted`，⛔ 非 `saved`） |
| `status` | String(16) NOT NULL | `pending/claimed/running/done/failed/skipped/dropped` |
| `reason` | String(255) DEFAULT '' | **跳过/失败必须写**（PRD §5.3 口径） |
| `attempts` | Integer DEFAULT 0 | |
| `claimed_at` / `finished_at` | DateTime NULL | |
| `created_at` | DateTime NOT NULL | |

**索引**：

```
UNIQUE (tenant_id, source_id, run_id, round_id, extraction_task_id)
INDEX  (tenant_id, extraction_task_id, status, created_at)
INDEX  (tenant_id, created_at)
```

唯一键是**幂等的地基**：重复投递、多副本、对账补写，都靠它收敛。

### 1.2 保留

新建 `crawl_handoff_ttl_days = 30`（`config.py`，0=永久），由爬虫调度器**每日清理**
（挂在 `crawl/scheduler.py::_maybe_cleanup` 同一处日闸，与快照 TTL 并列）。

**两档窗口**（`handoff.cleanup_expired_handoffs`）：

- **终局**（done/failed/cancelled）超过 `days` ⇒ 删；
- **挂起**（pending/claimed）超过 `2×days` ⇒ 当孤儿删。
  🔴 挂起行**不能**按 `days` 删：消费侧还没上线时，那些行正是"有回执没人认领"的唯一证据，
  按 TTL 清掉就等于把"链路断在消费侧"这件事擦干净了。

⚠️ **不要**依赖 `crawl_tasks_ttl_days` 清理 run 行 —— 它默认是 `0`（永不清理，`config.py:629`）。

---

## §2 事件产生（D1）

### 2.1 产生位置

在 [`crawl/persist.py`](src/octoever/crawl/persist.py) 的 db 落库分支里，
**落库 + 版本快照都成功之后**写事件（快照写在 `:549`，事件紧随其后）。

顺序不能倒：事件记录的是"已经可读"的事实，先写事件再落库会出现下游读不到数据。

### 2.2 触发条件

```
run 状态 ∈ {success, partial}                 ← 失败/取消不产生；partial **触发**（2026-10-22 拍板）
&& 本次新增 inserted > 0                      ← 只认真新增，见下方红字
&& 该源有 ≥1 个 consume_mode = "landing" 的启用中提取任务
```

不满足第 2 或第 3 条 → **不写事件**（空增量不留噪声）；但有消费方时，链路视图用 run 行的
`quality_flags` 显示"新增 0 条 / 仅更新 N 条，未触发"，不必写事件行。

🔴🔴 **`saved` 不是新增数，⛔ 别拿它判触发**（2026-10-22 核 `persist.py:441-460`）：

- `write_rows_to_table` 的返回值把**三种情况都算进去**：`append` 每行都算；`overwrite` 命中已有行
  走 `UPDATE` 也 `saved += 1`；只有 `skip` 恰好等于新增。
- 后果：高频**全量源**（`overwrite`/`append`）**每趟都会触发**——哪怕一条新数据都没有，
  模型成本随抓取频率线性上涨。这正是要防的 N 倍 token。
- 正确来源：在写行那一步**分桶统计** `inserted / updated / skipped`，用**可选出参**带出
  （不改现有 `int` 返回值 ⇒ 「跑后推送落库」等调用点零影响）。
- `seen_new / seen_skipped` 救不了场：`runner.py:421-423` 只在 `incremental=True` 时并入
  `quality`，**非增量源根本没这两个数**。
- 最终口径（已拍板）：**只按新增触发**。纯更新那趟不触发，链路视图如实写原因。

⚠️ **run 行没有 `saved` 列**（`models/crawl.py:41-83` 只到 `produced`）。
把 `inserted/updated/skipped` 写进 `quality_flags` JSON（**零 DDL**），供对账与链路展示使用。

🔴 **落地时发现的一处顺序事实（与本节上面的四条条件不同）**：`persist_crawl_results`
发生在 `runner` 定终局**之前**，所以**投递那一刻还不知道 run 是 success 还是 partial**。
⇒ 实际做法：**投递只看「真新增 > 0 + 有快照 + 有 landing 消费方」**，`run 状态 ∈ {success, partial}`
这条**移到消费侧认领时判**（join `crawl_runs.status`）。事件表因此可能留下上游最终失败的
pending 行 —— 这不是脏数据，是"数据当时确实可读"的事实，消费侧不认领即可，TTL 自然过期。

### 2.3 🔴 施工红线：连续任务的 `task_id` 不是轮次游标

`runner.py:507/554` 调 `persist_crawl_results(..., task_id=str(run_id))`，
而对**持续任务**（`continuous=1`）`run_id` 是**常驻父行 id**，每轮复用
（`runner.py:265-277` 的 `start_continuous_round`）。

⇒ 落地表里所有轮的行共用同一个 `task_id`，**`WHERE task_id = ?` 取不出"这一轮"**。

**取值选择器因此分两档**：

| 源类型 | 精确选择器 | 取数方式 |
|---|---|---|
| 非连续（manual / 普通定时） | `task_id = run_id` | 读落地表 |
| **连续任务** | **`snapshot_id`** | 读 `crawl_versions.data` |

连续任务若没有快照（超 32MB 被跳过，`versioning.py:304-313`）→ 事件直接标
`skipped` + 原因「本轮快照缺失（超 32MB），无法精确取数」，⛔ **不允许**退化成
"按父行 task_id 全取"——那会把历史所有轮重新抽一遍，是 N 倍 token 事故。

### 2.4 跨库无事务 → 必须有对账

落地表在业务库、事件表在元库，**两者不可能同事务**。所以：

1. 事件写入失败 → 显式 `WARN`，并把 `handoff_error` 写进 run 的 `quality_flags`。
2. 每日对账（挂在爬虫调度器日闸）：扫「近 7 天 `produced > 0 && target_table != ''`，
   且有 landing 消费方、却没有任何 handoff 行」的 run → 补写 `pending`。
3. 对账本身幂等（唯一键兜底），重复补写无副作用。

---

## §3 提取侧消费（D2）

### 3.1 新读模式：`consume_mode`

**这是本方案的核心改动。** 现状 `_read_crawl` 收到 crawl 源就**现场重新抓一遍**
（[engine_sources.py:331](src/octoever/extraction/engine_sources.py#L331) → `run_crawl`）。

新增提取任务数据源字段：

```json
{ "type": "crawl", "crawl_source_ids": ["cs_a"],
  "consume_mode": "recrawl" | "landing" }
```

- **默认 `recrawl`** ⇒ 现有任务行为**逐字节不变**（迁移安全）。
- 只有 `landing` 进入联动：不抓取，按事件里的选择器读已有数据。
- 新建任务时，从采集侧「下游联动」入口创建 → 默认 `landing`。

`landing` 的读取实现（新增 `_read_landing`）：

```
输入：[(run_id, snapshot_id, rows_new), ...]（一批事件）
对每个事件：
  snapshot_id 有值 → 读 crawl_versions.data
  否则           → SELECT * FROM {target_table} WHERE task_id = run_id
映射成 [{ref: source_ref, content, ...自定义字段}]，跨事件按 ref 去重（后到者覆盖）
```

⚠️ `landing` 模式**不消耗抓取配额、不做反爬判定、不发漂移告警** —— 它没有发出任何请求。
这几处判断必须显式分支，⛔ 不要复用 `recrawl` 的路径。

### 3.2 合批

提取调度器每 60s tick 时，对每个 `landing` 任务：

```
pending = 该任务所有 status='pending'
if not pending: 跳过
if len(pending) >= crawl_handoff_min_batch (默认 20): 触发
elif now - min(created_at) >= crawl_handoff_min_wait_seconds (默认 300): 触发
else: 等待
```

配置键：`crawl_handoff_min_wait_seconds = 300`、`crawl_handoff_min_batch = 20`（租户可覆盖）。

界面上显示"已等 N 分钟（窗口 5 分钟）"——延迟必须可见，否则用户以为坏了。

### 3.3 认领与并发

用 CAS 认领，照本仓既有范式（`agent_tasks` 的三把 CAS）：

```sql
UPDATE crawl_handoffs SET status='claimed', claimed_at=:now, attempts=attempts+1
WHERE id=:id AND status='pending'
```

`rowcount == 0` ⇒ 已被别的实例拿走，跳过。多副本、tick 重叠都靠这一句。

### 3.4 执行与收尾

- 单条事件执行失败：`attempts < 3` → 回 `pending`（下一 tick 重试）；否则 `dropped` + 告警。
- 一批事件里只要有一行落库失败 → 该批 `failed`，**不写 `done`**。
  （对照现状：`engine_persist` 单行失败只 WARN 并跳过，`failed_ids` 不计入终态 ——
  联动场景必须把"部分失败"暴露出来，否则链路显示绿、数据缺行。）
- `done` 的判定：该批所有事件都已写入结果表（`saved > 0` 或明确 `skipped` 原因）。

### 3.5 重放

`POST /api/v1/crawl/handoffs/{id}/replay`：

```
status ∈ {failed, skipped, dropped} → 置回 pending，attempts 不清零（防无限重放）
done → 允许重放，但需显式 confirm（会覆盖结果表同 source_ref 的行）
```

重放的取数走同一套选择器；快照已过期时，链路标「数据可能已被后续 run 覆盖」。

### 3.6 落地实现（2026-10-22，D2-b）

- **模块**：`extraction/handoff_consumer.py`，入口 `consume_due(tenant_id)`，挂在
  `extraction/scheduler.py::_tick` 的**能力闸门与分布式锁之内**（提取关掉 ⇒ 不消费）。
- **批量选择器**：子任务的 `source` 里带 `handoff_events = [{handoff_id, run_id,
  snapshot_id, source_id, rows_new}, ...]`，`engine_sources._read_landing` 看到它就逐条
  按回执取数（⛔ 不复用三档选择器 —— 那是"手动提取一遍已落库数据"的语义）。
- **合批窗口**：`settings.crawl_handoff_min_batch`（20）/ `crawl_handoff_min_wait_seconds`
  （300），任务级可用 `exec_settings` 同名键覆盖。
- **认领**：逐条 CAS `WHERE id=? AND status='pending'`；批量 UPDATE 的 rowcount 分不出
  "哪几条被抢走"，而收尾要按 id 回写。
- **租约回收**：`claimed` 超过 `crawl_handoff_claim_ttl_minutes`（60）⇒ 回 `pending`，
  `attempts` **不清零**。
- **收尾**：`completed` 且 `failed_count == 0` ⇒ 整批 `done`；否则 `attempts < 3` 回
  `pending`，用尽转 **`dropped`**（新状态，已并入 `TERMINAL_STATUSES` 与 TTL 清理）。
- **模板互斥**：同一 landing 模板上一批还在 `running` ⇒ 不再攒下一批（跨副本有效，
  靠子任务的 `exec_settings.handoff_template_id` 在元库里判）。
- ⚠️ **连续任务的等待面**：`run_id` 是常驻父行，父行在两轮之间是 `success/partial`、
  轮内是 `running`。窗口很密的高频源可能让旧回执多等一轮 —— 可接受（快照指针仍精确）。

---

## §4 回写口径（D2 内）

### 4.1 稳定表名（PRD D7）

[`engine_persist.py:69-74`](src/octoever/extraction/engine_persist.py#L69-L74) 现在空表名回落
`extract_result_{YYYYMMDD}` —— **每天一张新表**，Schema 索引会无限增长。

改法：

```
1. exec_settings.target_table（显式）
2. source.type == "crawl" 且 consume_mode == "landing" → f"{landing_table}_ext"
3. 其余 → f"extract_result_{YYYYMMDD}"   # ⚠️ 见下方偏离说明
```

🔴 **与本节原稿的刻意偏离（2026-10-22 实施时判定）**：原稿第 3 档写 `extract_{task_id}`，
但**定时任务与联动子任务每次运行都是新 task id** ⇒ 那会变成"每跑一次建一张表"，
比按天更糟、同样让 Schema 索引无限增长。没有稳定锚点时保持既有日期表名，
行为逐字节不变。稳定性只对 landing 路径生效（第 2 档），而那正是 PRD D7 的目标场景。

⚠️ **兼容**：已有表继续可读可写；新落到稳定名的任务首次写入会**新建一张表**，
存量历史数据不会自动迁移。给一次性迁移脚本（可选，v1 只做"新数据进新表"）。

### 4.2 覆盖语义（PRD D2）

`landing` 任务创建时默认 `conflict_strategy = "overwrite"`（按 `source_ref`）。
历史由 `crawl_versions` 兜底（`engine_persist.py:203-233` 已为 crawl 源记录快照）。

### 4.3 不存 `source_content`（PRD D3）

`engine_persist.py:145` 会把喂给模型的全文本再存一遍。联动场景下：

- 业务结果表 **不写 `source_content`**（列保留，值为空，兼容旧读取方）。
- 元库 `extraction_results.source_content` **照旧写**（截断 5 万字，`engine_extract.py:81/281`），
  比对校验读的是它（`engine_review.py:202`），不受影响。
- 开关：`exec_settings.store_source_content`，`landing` 默认 `false`。

### 4.4 🔴 施工红线：正文超 64KB 会静默丢行

coltype 文法只有 `text/varchar/int/bigint/float/double/decimal/date/datetime`
（`crawl/source_store.py` `_FIELD_COLTYPE_KINDS`），**没有 mediumtext/longtext**。
未声明的正文列落 MySQL `TEXT`，上限 64KB；超了 INSERT 抛错，被
`except sa.exc.SQLAlchemyError` 收成一条 WARN（`engine_persist.py:186-189`）⇒ **行静默丢**。

改法：给文法加 `longtext` 一种（`_FIELD_COLTYPE_KINDS` + `_sa_coltype` + `_coltype_ddl`
三处同源），并允许在采集源「解析」里为自定义字段声明 `longtext`。

⛔ 不要用"截断正文"绕过：正文被截断而没人知道，比丢行更难查。

### 4.5 `source_ref` 唯一索引

落地表的幂等是 `SELECT ... WHERE source_ref = ?` 再 INSERT（`persist.py:438-459`），
**没有唯一约束**。并发重放会插重复行。

步骤：

1. 先跑重复检测（只读）：`SELECT source_ref, COUNT(*) FROM {表} GROUP BY source_ref HAVING COUNT(*)>1`
2. 有重复 → 交用户决定保留哪条（⛔ 不自动删数据）
3. 无重复 → 建 `UNIQUE INDEX ux_{table}_source_ref (source_ref)`

⚠️ `source_ref` 是 `String(500)`；MySQL utf8mb4 下索引长度 2000 字节，**超出行格式限制**，
需用前缀索引 `(source_ref(191))` 或改列长。这一条必须在实施时实测确认（**未验**）。

### 4.6 落地实现（2026-10-22，D3-a）

- `engine_persist._result_table_name()`：三级取名，landing 走 `{落地表}_ext`（§4.1 偏离已注明）。
- `engine_persist.ensure_source_ref_unique_index(engine, table)`：返回
  `created / exists / duplicates / no_table / failed`。**自动调用只发生在新表创建时**
  （0 行 ⇒ 不可能有重复）；已有表必须先跑重复检测、由用户决定删哪条（D3-b 的 API 再接）。
- MySQL 走前缀索引 `source_ref(191)`、sqlite 整列；⚠️ 真 MySQL 实例上**仍未实测**。
- `landing` 默认 `overwrite`（`conflict_strategy` 显式配置优先）；默认不写
  `source_content`，可用 `exec_settings.store_source_content=true` 打开。
- `longtext` 三处同源（文法 / `_sa_coltype` / `_coltype_ddl`）+ 采集源列类型下拉。
- ⚠️ **未覆盖**：结果表**已有重复**时的处理 UI（D3-b）；真实 MySQL 上前缀索引与
  `LONGTEXT` 的实测。

---

## §5 前端（D3）

### 5.1 采集源配置面

- 落点：`frontend-crawl` 的源表单，「输出」卡片内新增子块「下游联动」。
- 内容：消费方列表（只读 + 跳转）、触发条件说明、合批窗口、最近 5 趟迷你状态。
- ⛔ 不改 7 步顺序；⛔ 不动告警卡片。
- ⚠️ 该屏已有结构检查与变异装置（`frontend-crawl` 的 checks）——新增判据必须**同时补变异**。

### 5.2 运行详情链路视图

- 落点：`SourceDetailView.vue` 的运行详情展开行。
- 数据源：`GET /api/v1/crawl/runs/{run_id}/handoffs`（一次返回该 run 的全部下游状态）。
- 纪律：状态与原因**全部来自后端**；前端只做渲染与排序。

### 5.3 API 清单

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/crawl/runs/{run_id}/handoffs` | 链路视图 |
| GET | `/crawl/sources/{id}/consumers` | 下游联动块（反向索引 + 最近状态） |
| POST | `/crawl/handoffs/{id}/replay` | 重放 |
| GET/PUT | `/crawl/config/handoff` | 合批窗口（租户级，超管/空间管理） |

### 5.4 提取任务向导的联动形态（landing）

从采集源点「创建提取任务并绑定」→ **复用提取侧现有向导**（`frontend-extraction/src/views/TasksView.vue`），
预填并锁定一部分，⛔ 不新建第二套创建流程。

| 向导步骤 | 联动形态 | 后端字段 |
|---|---|---|
| 数据源 | 锁 `type=crawl` + `crawl_source_ids=[当前源]`；新增单选**「消费方式」** | `source.consume_mode: "recrawl" \| "landing"`，**默认 `recrawl`**（放在 `source` 里，见下方幂等键） |
| 提取配置 ★ | 必须选（字段定义 / 提示词 / 校验） | `config_id`（与普通任务同一口径） |
| 模型配置 ★ | 必须选 | `model_id` |
| 执行设置 | landing 下**隐藏** `fetch_limit`；并发 / 超时 / 重试保留（作用于模型调用） | `exec_settings` |
| 落库 | `save_to_db` 默认开；目标表默认 `{源落地表}_ext`；冲突策略默认 `overwrite`；**保存原文默认关** | `exec_settings.{target_table,conflict,save_source_content}` |
| 调度 | landing 下**整步只读**：「由采集源触发」，**禁止配 cron** | `schedule` 不写 |

**两个入口**：

1. **绑定已有任务** —— 只列 `consume_mode = landing` 的任务；`recrawl` 任务**不进列表**（否则"看似绑上、实际各跑各的"）。
2. **新建任务** —— 走上表向导。

**后端校验（必做，前端锁只是提示）**：

- `consume_mode = landing` 且 `type != crawl` ⇒ 400，reason 明确写"消费已落库数据仅适用于采集源"。
- landing 任务带非空 `schedule.cron` ⇒ 400（双触发会成倍烧模型成本）。
- landing 任务必须能解析到**唯一落地表**（`output.target_table` → `source.id` → `crawl_landing` 三级回退）；解析不出 ⇒ 拒绝创建，⛔ 不回落到 `extract_result_{日期}`。
- 已存在的 `type=crawl` 任务**无 `consume_mode` 键** ⇒ 视作 `recrawl`，行为逐字节不变（照 §7）。

🔴 **幂等键已核（不是猜测）**：`extraction/store.py:243-258` 的 `dedupe_key_for` 收
`tenant_id | created_by | name | config_id | model_id | source | exec_settings`。
**把 `consume_mode` 放进 `source` 字典**（而不是任务顶层字段）⇒ 它自动进了指纹，
`recrawl` 与 `landing` 两个任务不会被判重合并，**且这段代码一行都不用改**。
⛔ 别改成"给 `dedupe_key_for` 加一个默认 `""` 的新形参"——那会让**所有存量键**末尾多一段，
已建任务重发时不再判重。

### 5.5 逐文件改动清单（D3 交付面）

#### frontend-crawl（主视图，链路展示在这里）

| 文件 | 改动 |
|---|---|
| `views/SourceDetailView.vue` | 新增「下游联动」卡片（消费方 / 触发条件 / 合批窗口 / 最近 5 趟迷你状态）· 运行表格加「下游」列或展开行 · 5s 轮询（组件卸载清定时器）· 重放按钮 + 权限门 |
| `views/SourcesView.vue` | 列表加「下游」小徽标（有/无消费方） |
| `lib/api`（现有请求层） | 封装 §5.3 的 4 个新端点 |
| `crawl.css` | `.handoff-*` 样式（⛔ 不碰 `app.css` / `extraction.css`） |
| `checks/` + 变异装置 | 新增判据必须配套变异（该应用已有装置） |

#### frontend-extraction（只做来源与向导）

| 文件 | 改动 |
|---|---|
| `views/TasksView.vue` | 向导加「消费方式」单选 · landing 下隐藏抓取参数 + 调度只读 · 落库默认值 · 任务详情数据源卡片显示触发方式与上游 run 跳转 · 执行记录标注「由 run #N 触发」· 🔴 **选 landing 且该源输出策略是 `skip` 时给明确提示**（老 URL 不重写 ⇒ 内容变了也不会再提取）并给「改为覆盖」入口 |
| `stores/tasks.js` | 创建请求体带 `consume_mode`；支持从采集侧带参进入向导 |
| `extraction.css` | 来源卡片 / 单选控件所需新类（既有红线范围在这里**按本方案解除**，⛔ 不做顺手重构） |

**两个应用都不做**：⛔ 不新建页面 / tab / 导航项；⛔ 不在提取侧复制链路状态（两处维护必然漂移）；
⛔ 不改 7 步顺序、不动告警卡片。

### 5.6 后端落地实现（2026-10-22，D3-b 后端）

- **链路视图** `GET /crawl/runs/{run_id}/handoffs`：`run_id` 按**字符串**比较（连续任务的回执
  共用常驻父行 id）；有回执但 run 已被历史清理时返回 200（链路仍需可读），两者都没有才 404。
- **消费方** `GET /crawl/sources/{source_id}/consumers`：只列 `consume_mode = landing`；
  每个消费方带最近 5 条回执（倒序、只扫最近 500 条）。触发条件作为规则下发
  （`requires_new_rows` + `run_statuses`），⛔ 前端不另写一份。
- **重放** `POST /crawl/handoffs/{handoff_id}/replay`：
  - `pending/claimed` ⇒ **409**（在跑的批次，重放 = 同数据跑两遍）；
  - `done` ⇒ 必须 `{"confirm": true}`，否则 400（会覆盖结果表同 `source_ref` 的行）；
  - `failed/dropped/cancelled` ⇒ 置回 `pending`，**`attempts` 不清零**（防无限重放）；
  - 权限 = `analyst`（与「创建提取任务」同档：重放会真的再跑模型）。
- **合批窗口** `GET|PUT /crawl/config/handoff`：🔴 **租户级**（`Tenant.config["crawl_handoff_window"]`），
  不是平台级 `platform_settings` —— 窗口只影响本空间的模型账单。PUT 权限 = `admin`（空间管理员）。
  `min_batch ∈ [1,500]`、`min_wait_seconds ∈ [0,86400]`；**0 是合法值**（立即触发），
  读取用 `is None` 判缺键，⛔ 不用 `or`（会把 0 静默吃成默认 300 秒）。
- ⚠️ 结果表**已有重复**时的处理 UI 仍未做（`ensure_source_ref_unique_index` 只报 `duplicates`，
  删哪条由用户决定）—— 留给前端批次。

### 5.7 前端落地实现（2026-10-22，D3-b 前端）

**frontend-crawl**

- `SourceDetailView.vue`：「调度与输出」下方新增「下游联动」卡（消费方 / 触发条件 / 合批窗口
  ± 调整表单 / 每消费方最近 5 条回执 + 重放 + 就地错误）；运行表格加「下游」按钮与展开行
  （四态 + 原因 + 重放）。心跳 2s、链路 5s 节流刷新，组件卸载即停。
- `SourcesView.vue`：源列表「下游联动」徽标，判据是后端一次算全集的 `has_consumers`（⛔ 前端 N+1）。
- 「下游联动」空态给深链 `/extraction?crawl_source=<id>&consume=landing`。
- `crawl.css`：`.handoff-*` 一族（爬虫侧样式只进这个文件）。
- **同日追加：配置向导第 ⑦ 步「下游联动」**（用户要求「配置爬取任务时就该有这条子流程」）。
  `SourceFormModal.vue` 的 `STEPS` 由 6 步变 7 步，新增 `v-show="activeStep === 6"` 页。
  ⚠️ **两处共用一份面板**：抽出 `components/HandoffPanel.vue`（消费方 / 触发条件 / 合批窗口 /
  最近回执 / 重放 / 空态深链），详情卡与 ⑦ 步**都渲染它** —— 状态文案、窗口话术、`pending|claimed`
  不可重放这条判据只在 `utils/handoff.js` 里写一次（两处各写一套必然漂移）。
  - `canBind` = `status === 'approved' && enabled`：提取侧只列「已审批 + 已启用」的源，
    不满足时面板保留但把接入深链换成「先创建/审批并启用」的说明（⛔ 别把用户带进空列表）。
  - 新建态没有 id ⇒ 面板只陈述「尚未保存」，不拉接口、不给深链。
  - `initialStep` 的既有调用方（告警总览 → ⑥）索引不变（新增步追加在末尾）。
- **同日再追加：在采集源这一侧直接「选」消费方**（用户追问「为什么还要跳到提取去配」）。
  面板新增「接入提取任务」候选行，读面扩在**同一个** `GET /crawl/sources/{id}/consumers`
  的 `candidates` 字段（⛔ 不让爬虫前端去调提取模块的接口 —— 模块端点归属不破）。
  - 候选 = `source.type == "crawl"` 的提取任务；`bound` 由 `consume_mode == "landing"`
    **且**本源在其源列表里共同判定（只判 landing 会把「消费别的源」显示成已接入）。
  - 写面两个新端点（**跨模块写**，`admin` 级）：
    `POST /crawl/sources/{id}/consumers {extraction_task_id}` ·
    `DELETE /crawl/sources/{id}/consumers/{task_id}`。
  - 接入做三件事，缺一即静默出错：① `crawl_source_ids` 并入本源（保留其它源）；
    ② `consume_mode = "landing"`；③ 🔴 **清掉定时**（事件 + 日历双触发 = 成倍烧 token，
    与后端 `_validate_landing_source` 对新任务的口径一致）。
  - 源未审批/未启用 ⇒ 400（与提取侧「可选采集源」同口径）；非 `crawl` 来源的任务 ⇒ 400。
  - 解除只摘本源；源列表清空 ⇒ 回落 `recrawl`，界面如实说「该任务已无数据源」。
  - 仍保留深链，但只在**候选为空**时出现 —— 新建任务要选提取配置与模型，那属于提取模块。
  - 判据：`TestConsumerBinding` 6 条（含「别的源不能丢」「定时被清」「别的源上不算已接入」
    「撤销最后一个源回落 recrawl」）+ 变异 `HA8`。
- **同日再追加：新建源时就能先选好联动**（用户追问「建源还要等审批完再回来编辑，链路太长」）。
  第 ⑦ 步在「无 id」态不再只是一句说明，而是一份**勾选清单**（`GET /crawl/handoff/candidates`，
  不绑源 ⇒ 不需要先有 id）。勾选只进本地 `pendingConsumers`；源创建成功后由同一个提交动作
  逐个 `POST /crawl/sources/{id}/consumers` 补做绑定。
  - 🔴 **绑定不再要求源已审批**（原来 400）：draft 源跑不起来 ⇒ 联动只是"等"，不是错配。
    代价是**源被拒时消费方会一直等**，所以：① 绑定响应回吐 `source_status`/`source_enabled`；
    ② 详情页对「未审批/未启用 + 有消费方」常驻提示「N 个任务正在等审批」；
    ③ 接入确认框在源不可跑时明说「联动要等审批通过并启用后才会触发」。
  - ⚠️ 绑定失败**不回滚源**（源是主产物）：toast 点名失败数，详情页可重试。
  - 判据：`TestConsumerBinding::test_draft_source_can_bind` +
    `test_candidate_endpoint_without_source`。

**frontend-extraction**

- 向导 Step 0 新增「消费方式」单选（`source.consume_mode`）；landing 时隐藏「每源抓取上限」。
  两条就地警告：① 源的 `output.conflict_strategy != overwrite`（老 URL 不重写 ⇒ 只触发一次）
  ② 源 `output.mode != db`（没有已落库数据可消费，后端本来会 400）。
- Step 3：landing 把「数据落库」「定时执行」两张卡改成只读摘要（覆盖 / 不存原文 / 由采集源触发）。
- `doCreateTask` 提交前再兜一遍 landing 硬约束（界面锁不住直接 POST 与改过的草稿）。
- 深链 `?crawl_source=&consume=landing`：预填并直接打开向导，解析后 `history.replaceState` 去掉 query。

**同一批修掉的一个真实缺陷**（`routes_extraction_task.py::create_task`）

- 🔴 landing 任务**创建时不自动起跑**。原逻辑 `schedule_type == "once"` 就立刻 `run_task`；而
  landing 此时没有 `handoff_events` / `snapshot_id` / `run_id` ⇒ `_read_landing` 落到第 3 档
  「读整张落地表」⇒ 用户在向导点一次「创建并执行」就把落地表历史全量提取一遍。
  回填历史仍可做：在任务列表显式「运行」（第 3 档语义保留）。
- 响应带 `waiting_trigger: true`，界面如实提示「等采集源产生真·新增行后自动运行」。
- 顺带把 `engine` 提到 `try` 外：估算抛异常时原代码会在起跑处 `NameError`（存量隐患）。
- 判据：`test_crawl_handoff_api.py::TestLandingTaskCreation`（正向 = landing 不起跑；
  反向 = recrawl 仍然起跑一次），变异 `HA7`。

---

## §6 测试策略

| 批 | 必测 | 反向验证（变异） |
|---|---|---|
| D1 | 条件表 4 条（成功/失败/空增量/无消费方）；唯一键幂等；连续任务走 snapshot；对账补写 | 把 `rows_new > 0` 改成 `>= 0` ⇒ 空增量也触发，必须红 |
| D2 | `recrawl` 默认不变；`landing` 读取两档选择器；合批阈值；CAS 并发；部分失败不写 done | 把默认 `consume_mode` 改成 `landing` ⇒ 老任务行为变，必须红 |
| D2 | 稳定表名；overwrite 语义；不存 source_content；longtext 三种映射同源 | 把 `{landing}_ext` 改回日期表名 ⇒ 必须红 |
| D3 | 链路 API 六种状态与原因非空；重放只动指定 run | 把 `reason` 字段删掉 ⇒ 前端空白，必须红 |
| D3 | 向导四条后端校验：`landing` + 非 crawl ⇒ 400；`landing` + cron ⇒ 400；解析不出落地表 ⇒ 400；老任务无键 ⇒ 按 `recrawl` | 三条 400 各自去掉一道 ⇒ 必须各自红（⛔ 不允许用同一条断言覆盖三者） |
| D3 | 可绑定列表只含 `consume_mode = landing`；`recrawl`/`landing` 同源两任务不被 dedupe 判重 | 列表筛掉 `consume_mode` 条件 ⇒ 必须红 |
| D3 | 前端结构判据（新增卡片/列/单选）必须**同时补变异** | 无变异的判据不计入通过 |

**成本护栏用例**（必须有）：5 分钟内 3 趟 run → 只 1 次模型调用。
**数据安全用例**（必须有）：重放不改变爬虫 run 数量；落地表行数不变。

---

## §7 迁移与兼容

| 对象 | 处理 |
|---|---|
| 现有提取任务（`type=crawl`） | 无 `consume_mode` ⇒ 按 `recrawl`，行为不变 |
| 现有结果表（`extract_result_*`） | 保留可读；新数据进稳定名表 |
| 现有落地表 | 不迁移；只在建唯一索引前做重复检测 |
| 快照 TTL 2 天 | 重放窗口 = 2 天；界面对过期快照如实标注 |
| `crawl_extraction_link` 开关 | **保持不变**（它只管 NL2SQL 可查性），⛔ 不要复用成联动开关 |

---

## §8 容量

| 项 | 估算 | 控制手段 |
|---|---|---|
| handoff 行 | ~200 字节/行；1000 run/天 ≈ **0.2MB/天** | 30 天 TTL |
| 结果表 | 结构化字段，通常远小于正文 | overwrite + 不存 source_content |
| 快照 | 每趟一份完整副本（最大项） | TTL 2 天；D4 评估差异快照 |

上线前建议先量一次真实占用（PRD §10 第 2 条）。

---

## §9 验收清单（逐条可勾）

- [ ] 非增量源：一趟成功 run → 60s 内出现 pending
- [ ] 空增量 run → 不出现 pending，链路显示「新增 0 条」
- [ ] 上游失败 → 不产生 pending，链路显示「上游失败」原因为空
- [ ] 5 分钟 3 趟 → 1 次提取
- [ ] 连续任务：取数精确到轮，不重抽历史
- [ ] 重放：run 数不变、落地表不变、结果表按 overwrite 更新
- [ ] 重复投递 2 次 → 结果表行数不变
- [ ] 结果表名跨天不变
- [ ] 超长正文（>64KB）落库成功（longtext）
- [ ] 六种状态在链路视图均有非空原因
- [ ] 从采集源「创建提取任务并绑定」：提取配置、模型配置均为必填（漏选不能下一步）
- [ ] landing 任务在向导里**看不到 cron 输入**，且服务端对带 cron 的 landing 任务返回 400
- [ ] 可绑定列表只出现 `consume_mode = landing` 的提取任务
- [ ] 老 `type=crawl` 任务（无 `consume_mode`）新建/执行行为与今天一致

---

## §10 回滚

- **关事件产生**：删/停用 `landing` 任务即可（无 landing 消费方 ⇒ 不写事件）。
- **回滚读模式**：把任务 `consume_mode` 改回 `recrawl`，行为回到今天。
- **表回滚**：`crawl_handoffs` 可整表删除，不涉及既有数据。
- ⚠️ 稳定结果表名与 longtext 是**向前兼容**的改动，不需要回滚；但新表数据不会自动并回旧表。

---

## §11 未决 / 需实测

1. `source_ref` 前缀索引的实际长度（§4.5）—— 需在 MySQL 实测，**未验**。
2. 连续任务的快照缺失率（决定有多少趟会被跳过）。
3. ~~`partial` 是否触发联动~~ —— **2026-10-22 拍板：触发**（已成功落库的行值得提取，链路视图标注上游部分失败）。
4. 稳定表名迁移脚本是否要做存量数据搬迁 —— v1 决定不做。
5. 向导里「目标表默认 `{落地表}_ext`」在有多个消费方时是否要加后缀 —— 默认不加（覆盖语义已定），若用户要并存再看。
6. 「内容变化也触发」的源级开关 —— **2026-10-22 拍板不加**（只按新增），后续有需求再说。

---

## §12 实施进度（按批勾）

> ⚠️ 批序**调整过**：原计划 D1+D2 同批，实际先做 D2 的**读路径**——
> D1 的触发条件要问"有没有 landing 消费方"，而"消费方"这个概念得 D2 先存在；
> 反过来先做读取，每一批都能端到端验证。

| 批 | 内容 | 状态 |
|---|---|---|
| D2-a | `consume_mode` 读路径：`_read_landing` / `_count_landing` / `_landing_target` / `_is_landing` + 分派 + 创建校验 3 条 | ✅ 2026-10-22 落地（`tests/test_extraction_landing.py` 15 条） |
| D1-a | 写行分桶：`write_rows_to_table(..., stats={})` 出参 `inserted/updated/skipped` | ✅ 2026-10-22 落地（`test_crawl_persist.py::TestWriteRowsStats` 5 条） |
| D2-b | 合批窗口 / CAS 认领 / 收尾状态机 | ✅ 2026-10-22 落地（`extraction/handoff_consumer.py` + 调度器接线；`test_extraction_handoff_consumer.py` 10 条；变异 C1~C4 各有红） |
| D1-b | `crawl_handoffs` 表 + 模型 + 迁移 + 落库后投递（`crawl/handoff.py`） | ✅ 2026-10-22 落地（`test_crawl_handoff.py` 9 条，含变异验证：去掉 `rows_new>0` 闸门 ⇒ 2 条红） |
| D1-c | 对账（`crawl_runs.quality_flags` 记分桶）+ TTL 清理（`crawl_handoff_ttl_days=30`） | ✅ 2026-10-22 落地（`runner._merge_write_stats` + `handoff.cleanup_expired_handoffs` 接进调度器每日清理；`TestMergeWriteStats` 4 条 + 清理 4 条；变异 H1/H2/H3/W1 各有红） |
| D3-a | 回写口径：稳定表名 `{landing}_ext` / overwrite / 不存 `source_content` / `longtext` / `source_ref` 唯一索引 | ✅ 2026-10-22 落地（`engine_persist._result_table_name` / `ensure_source_ref_unique_index`；`longtext` 文法三处同源 + 采集源列类型下拉；`test_extraction_landing_persist.py` 8 条；变异 L1~L6 各有红） |
| D3-b（后端） | 链路 API 4 个端点 + 租户级合批窗口 | ✅ 2026-10-22 落地（`crawl/handoff.py` 读面 `list_run_handoffs` / `recent_by_task` / `replay_handoff`；`crawl/settings.py` 租户级 `crawl_handoff_window`；`test_crawl_handoff_api.py` 16 条；变异 HA1~HA6 各有红） |
| D3-b（前端） | 两应用改动（链路视图 / 消费方块 / 重放 / 向导 landing 形态） | ✅ 2026-10-22 落地（详见 §5.7；两应用 `npm run build` 通过、产物已入库；同批修掉 landing「创建即起跑」缺陷，`TestLandingTaskCreation` 2 条 + 变异 HA7 有红） |

**D2-a 明确未盖的角落**：`content_crypt` 开启时的解密分支没有专门用例；快照档（`snapshot_id`）
只验了"缺 run_id 要报错"，真读快照的路径要等 D1 产生带快照 id 的事件后一起验。
