# 批 16 · 落库保留 / TTL 口径

> **状态**：✅ **已落地（2026-10-04）** —— 代码：`agent/retention.py` · `config.py`（4 个新键）·
> `background.py::run_agent_retention` · `main.py` lifespan；装置：`tests/test_agent_retention.py`
> （20 用例 / **13 条变异全部实测变红**）。⛔ **未提交、未推**（用户 2026-10-04 拍板）。
> ⚠️ **实施期订正了本文两处**（§5.2 那句「任务行第 30 天才消失」、§5.4 ② 的年龄基准）——
> **以 §5.7「实施订正」为准**，⛔ 别照 §5.2 那句话把任务行也删了。
> **归批**：批 16（阶段 2｜可度量），前置：无。规模 **S**（代码），但**口径是 L**。
> **路线图条目**：`docs/archive/agent-platformization-roadmap.md` §3.6 —— 原文已写死一条红线：
> 「先要一个保留口径（留多久 / 谁能看全文 / 快照要不要留多份）—— **⛔ 别先写代码再倒推口径**」。
> **本文的职责就是先把那三问答掉**，⛔ 不是先给实现。
> ✅ **那一问已答**（D1~D6 见 §6）：**时间 TTL · 30 天默认开 · 快照全文维持现状 ·
> 快照只留一份 · 在途超 7 天转 `failed` · 转 `failed` 走一条批量 CAS**。
> ✅ **§7 的未决项已清零**（D6，2026-10-03）。
>
> **依据**：本文所有代码判断均来自 2026-10-02 的只读核查，逐条带 `文件:行号`。
> ⚠️ 凡是**我没验的**，行内明确标「未验」，⛔ 不写成已验。

---

## §0 为什么本批不能"边写边定"

保留策略不是性能优化，是**一条会静默删数据的规则**。它有三个特点让"先写代码"必然返工：

1. **删错了没有红灯**。清理跑在后台，删早了的表现是「用户回来点继续，任务报 `SnapshotCorrupt`」——
   而那是**几天后**才发生的事，且 UI 上看起来像"快照损坏"，不像"我们删早了"。
2. **口径决定实现形状，不是反过来**。计数上限与时间 TTL 是**两套完全不同的 SQL、两套不同的调度**，
   甚至"什么时候跑"都不一样（写路径顺手清 vs 每日定时扫）。选哪个决定写什么代码。
3. **本仓已有两套范式同时在跑**，而且它们的默认值习惯**相反**（见 §2）——
   不先选，就会复制到"另一套"的习惯，两套并存且都不算错。

---

## §1 现状核查

### 1.1 agent 模块会长大的四张表

| 表 | 一行是什么 | 大文本列 | 锚点 |
|---|---|---|---|
| `agent_turns` | 一轮问答（问句 + 合成答案 + 工具轨迹） | `question` / `answer` 是 `Text`；`trace` 是 JSON | `models/agent.py:91-238` |
| `agent_tasks` | 一次提问的**执行过程**（六态 + 租约 + 心跳） | `question` / `answer` 是 `Text` | `models/agent.py:241-354` |
| `agent_task_checkpoints` | **断点快照 —— 每个任务至多一条** | `payload` JSON：**完整消息列表** | `models/agent.py:357-430` |
| `agent_task_decisions` | 人工确认的每一笔决定 | `args` JSON | `models/agent.py:433-483` |

### 1.2 🔴 有**两处**未截断面，而不是一处

⚠️ **本节初稿写的是「唯一未截断面是 `checkpoint.payload`」—— 那是错的**（2026-10-02 复查订正）：
`question` / `answer` 同样是 `Text` 且**写入时一字不截**，而它们就在**常规读面上**。
把两处都列出来，因为它们对 D3 的答案**相反**：

| 数据 | 截断后的大小 | 在哪读得到 | 锚点 |
|---|---|---|---|
| `agent_turns.trace[].args` | 截 **160** | 读面 | `models/agent.py:122` · `agent/loop.py:819` |
| `agent_turns.trace[].summary` | 截 **120** | 读面 | `models/agent.py:123` · `agent/loop.py:832` |
| `agent_turns.rounds[].text` | 截 **200** | 读面 | `agent/loop.py:824-829` |
| 工具出参（进上下文的） | 另有单次上限 **12000** | 只进模型上下文 | `agent/loop.py:812-816` · `config.py:251` |
| **`agent_turns.question` / `answer`** | 🔴 **无写入截断**（`Text`，`append_turn` 直写原值） | 🔴 **常规读面**（`GET /agent/conversation` · `/tasks/{id}/trace`） | `models/agent.py:113-114` · `conversation_store.py:178-179` · `:407` |
| **`checkpoint.payload.messages`** | 🔴 **无截断** —— 完整消息列表（含 `ToolMessage`） | 仅 `/tasks/{id}/trace` 的 `interrupted_snapshot` | `models/agent.py:363-364` |

⇒ 对 D3 的正确提法：

- **第二个面（快照）今天不是"谁都能看"** —— 它只出现在一个端点的 `interrupted_snapshot` 键里，
  且那个端点先 `_require_task` 钉归属。**D3 问的是要不要收紧它。**
- **第一个面（`answer`）根本不在"保留"的讨论范围里**：它是对话正文，
  用户自己刚说过/看过的东西，**任何清理策略都不能把它当成"敏感全文"**。
  ⚠️ 但它**同样无界**，所以它属于「留多久」那一问（D2），**不属于「谁能看」那一问**。
  两处混为一谈会导致设计出一个"用户看不到自己刚才的答案"的规则。

⚠️ 另注：超管统计面**刻意排除 `answer`**（`agent/stats.py:143-144` 明写「绝不取 `answer`」），
⇒ 平台侧今天本来就不读正文；**这不是本批要改的**，只是说明"谁读得到"的现状比想象的窄。

### 1.3 今天的清理机制：**只有一处，且只覆盖一种情况**

全仓对 agent 四张表**没有任何保留策略**。唯一的删除是：

```python
# runner.py:850 —— 在 signal.hit 且 kind == stop 那一支里
await asyncio.to_thread(job.store.clear_checkpoint, task_id)
```

🔴 **它只清「被用户终止」的任务**，理由写在 `runner.py:773-779`：终止的任务**没有断点可恢复**，
留着会让 `GET /tasks/{id}/trace` 「替一个矛盾作证」。而且注释明写**别把它提到** `_emit_terminal` 顶部 ——
`has_checkpoint` 还被 `reconcile_on_startup` / `mark_stranded` 用来判 `paused` / `failed`。

⇒ **除此之外，快照一律留在库里。** `GET /tasks/{id}/trace` 的 docstring 已经把这个事实记在案
（`routes_agent.py:1427-1433`）：一个「暂停过 → 恢复 → 跑完」的任务，
**库里那行快照是恢复前的旧 payload，不会被清掉**。那就是一份**永不过期的全文副本**。

### 1.4 读面与权限

| 面 | 端点 | 门 | 锚点 |
|---|---|---|---|
| 当前会话（`question` / `answer` 全文 + 截断后的 `trace`/`rounds`） | `GET /agent/conversation` | `_GATE` = `require_module("agent")` + **租户自限 + 用户自限** | `routes_agent.py:1256` · `:147` · `conversation_store.py:235-266` |
| 任务轨迹（含 `interrupted_snapshot`） | `GET /agent/tasks/{task_id}/trace` | `_GATE` + `_require_task`（**归属不符回 404 不回 403**），内部再 `JOIN agent_conversations + username` | `routes_agent.py:1409` · `:1310-1325` |
| 任务详情 / 列表 | `GET /agent/tasks/{id}` · `GET /agent/tasks` | 同上 | `routes_agent.py:1371` · `:1355` |
| 平台统计 | `GET /admin/agent/stats` | 🔴 **仅超管**，且 `stats.overview` **刻意只取 6 列、绝不取 `answer`** | `admin/agent_routes.py:42-61` · `agent/stats.py:137-177` |

✅ **初稿标"未验"的那条已经核了**：`_require_task` 对**他人任务一律 404**，
且**全仓没有按会话 id 枚举、也没有读他人 agent 会话内容的端点** ——
超管那条路也只看聚合数（`admin/agent_routes.py:17-20` 明文「本批不提供看别人会话内容的端点」）。

⇒ 今天的两个未截断面的可见范围都是 **「这条会话/任务的主人」**，
差别只在**平台侧**：超管能看聚合数、**看不到正文**。

---

## §2 🔴 本仓已有的两套保留范式（本文最重要的发现）

路线图的条目名写着「TTL」，**但本仓做过的清理是两套，而且它们不是同一个东西**：

### 范式 A · 计数上限 + 超出删最旧

**做法**：写路径上顺手清 —— `session.add` → `flush` → **查本租户/本键的全部 id，超上限就删最旧的几条** → `commit`。

| 用它的地方 | 上限 | 上限来源 | 锚点 |
|---|---|---|---|
| `audit_log` | 5000 / 租户 | `settings.audit_max_entries` | `utils/audit_log.py:292-299` · `config.py:718` |
| `history`（查询历史） | 500（可配） | `settings.history_max_entries` | `history/store.py:20` · `config.py:713` |
| `approval_store` | 200 | 常量 | `utils/approval_store.py:73` |
| `alerts/inbox` | — | 常量 | `alerts/inbox.py:197` |
| **`agent/prompt_history`** | `MAX_VERSIONS` | 常量 | **`agent/prompt_history.py:96`** |

🔴 **`agent/prompt_history.py::_trim` 是模块内先例，而且它记下了一个坑**：

> 排序键必须是 `(created_at, id)` 而不是只有 `created_at`：后者是**秒级**（本仓全族的既有口径）
> ⇒ 同一秒内连存两次时"哪条最旧"没有确定答案，表现为**"清理偶尔删掉刚存的那条"**。

⚠️ **`audit_log.py:296` 只用 `timestamp.asc()`** —— 它**正好踩在这个坑上**（照抄 `history/store.py` 时没跟上补丁）。
⇒ 这是**已存在的一处缺陷**，登记在案（不属本批，但本批若复用范式 A，⛔ 别照抄 `audit_log` 那一版）。

### 范式 B · 时间 TTL（天）

**做法**：配 `*_ttl_days`，超期就删。⚠️ **触发方式有两种，初稿笼统写成"每日调度器"，不准确**：

| 键 | 默认 | 清什么 | 触发 | 锚点 |
|---|---|---|---|---|
| `crawl_snapshot_ttl_days` | **7** | 版本快照行 | 调度器**每日日闸** | `config.py:126` · `crawl/versioning.py:580` |
| `crawl_export_ttl_days` | **7** | 导出产物文件 | 每日日闸 | `config.py:474` · `crawl/artifacts.py:160` |
| `crawl_tasks_ttl_days` | **0（=关）** | 任务台账三张表 | 每日日闸 | `config.py:471` · `crawl/runs_store.py:794` |
| `extraction_tasks_ttl_days` | **0（=关）** | 提取任务 + 级联结果 | 每日日闸 | `config.py:698` · `extraction/retention.py:24` |
| `extraction_auto_table_ttl_days` | **30** | DROP `extract_result_{YYYYMMDD}` | 每日日闸 | `config.py:702` · `extraction/retention.py:131` |
| **`crawl_attach_ttl_days`** | **7** | 附件原件目录 | 🔴 **每轮采集跑完顺手清**（不是调度器） | `config.py:525` · `crawl/engine.py:946` → `:2792` |
| 逐源 `raw_retention_days` | 7（`or 7` 兜底） | 原始 HTML 日期目录 | 🔴 **每轮采集顺手清** | `crawl/source_store.py:908` · `crawl/engine.py:877` → `:2784` |
| `run_file_cleanup` | **硬编码 7 天** | `data/{tenant}/files` | 后台常驻循环每日 | `background.py:100-123` |

⇒ **触发点选哪个是设计的一部分**：日闸适合"没有请求也要清"的表；
"顺手清"适合"清理用的<u>信息</u>本来就产生于那次操作"的场景（采集跑完时它手里就有源配置）。
🔴 对 checkpoint 而言，这两种**都不完全合适** —— 见 §4。
（"顺手清"那条还有个陷阱：清理用的**信息**得在操作现场就有。批 8b 的流程驱动点已经证明了
"在某个现成的位置顺手做一件别的事"是可行的，但那要求那件事**只依赖当场就有的东西** ——
checkpoint 的保留期依赖"用户还会不会回来"，那信息当场没有。）

**调度基础设施已经有了**（⛔ 全仓**无** APScheduler / celery beat，全是自写 `asyncio` 循环）：

- **日闸范式（推荐）**：`_last_cleanup_day` + `distributed_lock` —— 爬虫侧 `crawl/scheduler.py:231-238`（挂 3 个清理）、
  提取侧 `extraction/scheduler.py:237-249`（调 `extraction/retention.py::run_daily`）。
  ⚠️ 两者都是**逐租户**启动的（`tenant.py:34-49` 的 `ensure_active` 同时拉起 crawl + extraction 调度器）
  ⇒ 清理天然按租户隔离，多副本安全。
- 进程级：`background.py` 的 `run_*(stop: asyncio.Event)` 一族，由 `main.py:150-290` 的 lifespan 拉起
  （`run_file_cleanup` :100、`run_chroma_orphan_sweep` :828 等）。
  ⚠️ 这一族是**全平台一份**，⛔ 不天然带租户维度。

🔴 **范式 B 有一条硬教训写在配置注释里**（`config.py:522`）：

> **`0 = 关闭清理（合法值，不得写 `x or 7` 吞掉）`**

即：`0` 是**有意义的值**，用 `or` 兜底会把它静默变成 7 天 —— 而"我明明关了清理"和"它在删我的数据"之间没有红灯。

### 两套范式的真正差别（⛔ 不是风格问题）

| | 范式 A（计数） | 范式 B（时间） |
|---|---|---|
| 上限由什么决定 | **数据量** | **日历** |
| 一个安静的租户 | 永远不删 | 时间到了照样删 |
| 一个繁忙的租户 | 老数据被挤掉（**可能只有几天**） | 保留完整窗口 |
| 清理时机 | 写路径顺手（有无请求就有清理） | 定时（无请求也照删） |
| 突发流量 | 每写一条查一次全表 id ⇒ **写放大** | 无影响 |
| 适合的数据 | 日志、历史、审批记录 | **带"有效期"语义的数据**（快照/产物/台账） |

⇒ **一个任务快照属于哪一类，正是 D1 要拍的。** 直觉上它像 B（"断点有保质期"），
但 §3 那条冲突会说明它**不能只按日历删**。

---

## §3 口径要拍板的四件事

### D1 · 形状：计数上限，还是时间 TTL？

- **A｜计数上限**（`agent_*_max_entries`）：与 agent 模块内已有的 `prompt_history` 同形；
  代价是**保留时长不确定**（繁忙租户可能只留几天）。
- **B｜时间 TTL**（`agent_retention_days`）：与爬虫侧同形、语义对"断点有保质期"这件事更贴；
  代价是**要挂调度**，且一个不活跃的租户也不会因此少删。
- **C｜两者取一 + 另一条兜底**：⚠️ 我**不推荐** —— 两条闸同时存在时，
  "为什么这条被删了"有两个可能答案，排障成本翻倍。

> **我的建议：B（时间 TTL）**。理由是**语义**不是习惯：快照的保留期是
> 「用户还可能回来恢复的窗口」，那本质上是**时间**，不是条数。
> 计数上限会让"一个租户一个月只暂停了 3 次"和"暂停了 3000 次"有**完全不同的保留时长**，
> 而用户对前者的预期是"三个月后它还在"。

### D2 · 默认值与「0 = 关」

- 爬虫侧**两个默认值都有先例**，而且它们的分界**不是随意的**：

  | 默认**开**（7 天） | 默认**关**（0） |
  |---|---|
  | `crawl_snapshot_ttl_days` · `crawl_export_ttl_days` · `crawl_attach_ttl_days` | `crawl_tasks_ttl_days` · `extraction_tasks_ttl_days` |
  | 都是**产物**：版本快照 / 导出文件 / 附件原件 —— 语义上是**可再生或已被消费**的 | 都是**台账**：任务行 —— 是**记录**，有事后查证价值 |

  ⇒ 🔴 **这条分界正是本批的判据**：`agent_turns` / `agent_task_checkpoints`
  是**台账**（历史问答与执行过程）⇒ 按本仓自己的规律，应落在**默认关**那一档。
  ⛔ 别因为"快照"两个字长得像 `crawl_snapshot_ttl_days` 就归到开的档 ——
  那边的"快照"是**页面版本**（可再生），这边的"快照"是**任务的执行状态**（不可再生）。

- 🔴 **`0` 必须表达"关闭清理"且必须能真的关掉**（`config.py:522` 的教训）：
  ⛔ 不许 `days or 7`，⛔ 不许把 0 当"没配"。
- ✅ **初稿"上线即删存量"的担心已被实测推翻**（§A）：本环境数据只攒了 10 天
  ⇒ **一个"默认 30 天"今天删 0 条**。
  ⚠️ 但这**不构成"默认开更划算"的理由** —— 它只说明**在这个环境里今天没有代价**；
  真正的生产库可能已有几个月存量，那时"默认开"就是一次**不可逆的批量删除**。
  ⇒ 我仍建议 **默认 `0`（关）**：**先让能力可用、由管理员显式打开**，
  而不是替所有租户做一次他们没参与的决定。

### D3 · 谁能看全文

⚠️ **这一问只针对<u>快照</u>，⛔ 不针对对话正文**（§1.2 的两处未截断面要分开处置）。

快照的全文面**已经存在**（§1.4）：`GET /tasks/{id}/trace` 回吐 `interrupted_snapshot`，
范围 = 任务归属者本人。所以这一问的正确提法不是"要不要开全文面"，而是二选一：

- **① 维持现状**：全文 = 任务归属者。保留策略只解决"留多久"。
- **② 收紧**：全文只在**任务仍未终局**时可读（`paused` / `waiting_human` / `waiting_event`），
  终局后 `trace` 只回截断品。⇒ 这会让 §3 的 TTL 变成**第二道闸**，
  ⚠️ 但也**改变了一个已上线端点的契约**，前端 `TracePanel` 要跟着改。

> **我的建议：①（维持现状）**。理由：`interrupted_snapshot` 的**排障价值**恰恰在事后
> （"它当时到底动没动手"），收紧会让最难查的那类问题失去证据；而权限面本身已经收在任务归属者。

### D4 · 快照要不要留多份

**今天已经是"只留一份"，而且那是刻意的建模决定**，不是疏忽：

```python
# models/agent.py:421-422
Index("ix_agent_task_checkpoints_task", "task_id", unique=True),
# 每任务至多一条：恢复只认最新断点，多写一条就是「哪条有效」的歧义
```

⇒ 我的建议：**维持一份**。多份会立刻产生"恢复认哪条"的歧义，而那是 §1.3 那类**静默**故障
（恢复出一个更早的上下文，模型按**过期的**事实继续）。留多份若真有需求，应该是
**归档**（另表/冷存），⛔ 不是在同一张表里放多行。

---

## §4 🔴 一个必须先答的冲突：TTL × 可恢复

这是本批**唯一一个"拍错就会删掉用户数据"**的点：

> **`checkpoint.payload` 是恢复的<u>唯一</u>凭据。**

- 恢复路径**只认它**：`load_checkpoint`（`task_store.py:842`）→ 恢复分支；
  读不到 ⇒ `SnapshotCorrupt`（fail-closed，`models/agent.py:411-415` 明写三个键判型失败一律炸）。
- 而**在途任务可以停很久**：
  - 人工确认 / 挂起等事件的窗口 = `agent_await_deadline_s`（**默认 900 秒**，`config.py:296`）——这一档很短；
  - 但**用户手动 `pause` 的任务没有期限**，它可以躺在 `paused` 态任意长时间，等用户哪天回来点"恢复"。

⇒ **红线：TTL 必须严格大于"任务可能仍在等待恢复"的最长窗口。**
对一个可以永久 `paused` 的状态，**任何有限的 TTL 都会把一部分在途任务变成不可恢复**。

这不是"把天数调大"能解决的，它需要**一条显式的排除规则**。两个选项：

- **① 只清终局任务**：TTL 只作用于**已有终局状态**的任务的快照。
  🔴 **覆盖面比初稿猜的<u>大</u>，不是小**（实测订正，见 §A）：今天库里 31 份快照、
  **126 个任务全是终局态（124 completed + 2 failed）、在途 0 个** ⇒
  **①今天就会命中全部 31 份**。初稿写"缩小到残留快照"是错的 ——
  快照能活到今天，恰恰因为产生它的任务已经是终局态了。
  ⚠️ 它真正的缺口在**将来**：一个用户 `pause` 之后再也不回来，①**永远不清它**。
- **② 按 `agent_tasks.status` 分级**：`paused` / `waiting_human` / `waiting_event`
  **永不 TTL 清理**（它们是在途任务）；其余按 TTL。
  🔴 **但要给在途任务一个上限**，否则一个永远不回来的用户会把快照永久留在库里 ——
  那就把 ① 的问题从"快照"挪到了"任务行"。**这一半是产品决定，⛔ 我不替它拍。**
  ✅ **已拍 = ②**（D5）· 收拢的**扫描范围**实测收窄成 **`paused` / `waiting_human` 两档**
  （`waiting_event` 自带 900 秒过期、永远躺不满 7 天 ⇒ 写进去是死代码）—— 见 §5.4.1。

> **我的建议：②+一个上限**，且那个上限**不是删除**而是**转终局**：
> 超过 `agent_paused_max_days` 的 `paused` 任务，由同一个调度扫成 `failed` +
> 「已超过 N 天未恢复」的说明（`unfinished` 列正好是干这个的，`models/agent.py:128-130`），
> **然后**快照才可被 TTL 清。这样"删快照"这个动作**永远只发生在已终局的任务上**，
> 与 `runner.py:850` 那条既有纪律同向 —— 全仓就不会出现"在途任务被清理"这一档。

---

## §5 方案（**已定稿**，依据 §6 的拍板结果）

### 5.1 形状与配置

- **形状**：D1 = **时间 TTL**（不是计数上限）· D4 = 快照**仍只留一份**。
- **两个新配置**（`config.py`）：

  | 键 | 值 | 含义 |
  |---|---|---|
  | `agent_retention_days` | **30** | 已终局任务的数据留多久 |
  | `agent_paused_max_days` | **7** | 在途任务超过多久未恢复 ⇒ 扫成 `failed` |

  🔴 **`0` 在两个键上都必须是"关闭清理"且必须真的关得掉** —— ⛔ 不许 `days or 30`（`config.py:522` 的教训）。
  ⚠️ **两者都默认<u>开</u>**（D2 拍的是 30，不是 0）⇒ 见 §5.4 的两条必做护栏。

### 5.2 🔴 7 与 30 这两个数合起来的实际语义（**先看这个**）

这是本方案最容易被误解的一点，也是**要写进管理员文档**的一条：

| 期限 | 这个数 | 用户感知 |
|---|---|---|
| **可恢复窗口** | **7 天** | 暂停的任务，第 7 天起**点"恢复"会得到一个 `failed` 的任务** |
| **可查窗口** | **30 天** | 轮次 / 会话 / 已终局任务的快照第 30 天消失<br>⚠️ **「任务行」不入 TTL** —— 原写「任务行与快照第 30 天才消失」，**实施时订正了**，见 §5.7 |

⇒ **「还能不能恢复」与「记录还在不在」是两个不同的期限，而且 7 < 30。**
一个第 8 天回来的用户会看到任务已经 `failed`，**但记录还在** ——
⛔ 如果不说清，他会以为"它自己坏了"。
✅ **缓解**：转 `failed` 时 `unfinished` 字段写一句人话
（那一列本来就是干这个的，`models/agent.py:128-130`），例如
「任务已超过 7 天未恢复，已自动结束；记录保留至 30 天。」——
**这是本方案对用户唯一可见的改动，必须写那句话**。

### 5.3 调度挂点

挂进 `background.py` 的**进程级循环**（照 `run_api_key_patrol` 的形态，`:737-828`），
⛔ **不要挂到 `crawl/scheduler.py` 或 `extraction/scheduler.py` 上**。
🔴 **那是个耦合陷阱**（初稿就是这么写的，已订正）：那两个调度器是**逐租户**由
`tenant.py::ensure_active` 拉起的，名字里也写着各自的模块 ——
挂上去之后，**"没开采集的租户永远不会清理 agent 数据"**，
而表现是"保留策略有时生效有时不生效"，**没有任何红灯**。
✅ `run_api_key_patrol` 给了正确形态：进程级循环 + **自己遍历活跃租户**
（`background.py:759` 的 `for tenant_id in get_tenant_registry().iter_active()`），
与模块开关解耦。⚠️ 代价：多副本下要自己包 `distributed_lock`（爬虫那边是现成的）。

### 5.4 清理动作（顺序不可换）

```
① 超期在途任务扫成 failed：🔴 只扫 paused / waiting_human（见下）且
   age > agent_paused_max_days(7) ⇒ failed + unfinished 说明
   └ 同事务内把该任务仍 pending 的 agent_task_decisions 一并以 rejected 落定
② 按 agent_retention_days(30) 清「已终局任务」的 agent_task_checkpoints
③ 按同一 TTL 清 agent_turns + agent_conversations（🔴 必须同批，见下）
```

- 🔴 **①必须在②之前**（同一次 tick 内），否则②会看到"仍在途但快照已超期"的行，
  而那时要么误删、要么沉默跳过 —— **两条都不响**。
- 🔴 **年龄一律取 `updated_at`，⛔ 不是 `heartbeat_at`**：`paused` / `waiting_human`
  下**没有执行体**，那一列根本不会动（这也正是 `running_tasks()` 的判据在这里用不了的原因，§5.4.2）。
  `updated_at` 落在**最后一次状态写入**上，才是"从这个时刻起就在等用户"的准确起点。
- 🔴 **③ 里 `agent_conversations` 必须与 `agent_turns` 同一条 TTL、同一次清理**
  （§8.4 那条）：`current()` 挑"当前会话"只看 `updated_at`、**与有没有轮次无关**
  ⇒ 只删 turns 会得到**「左栏还有一个会话，点进去是空的」**，静默且像"平台弄丢了记录"。
  顺序：先删 turns，再删 conversation，**同一事务**。

#### 5.4.1 🔴 ① 的扫描范围只有 **`paused` + `waiting_human`** —— ⛔ 不是三档

初稿写的是三档（`paused / waiting_human / waiting_event`）。**已核，去掉 `waiting_event`**：

| 在途态 | 有没有期限 | 扫不扫 | 锚点 |
|---|---|---|---|
| **`paused`** | 🔴 **没有任何期限** —— 用户手动暂停，躺到哪天算哪天 | ✅ 扫 | `models/agent.py:249` · 全仓无 `pause` 超时 |
| **`waiting_human`** | 🔴 **同样没有任何期限** —— 全仓无 deadline / expire / timeout | ✅ 扫（**三档里最该扫的**） | `runner.py:660` 明写「**不是终局**」 |
| `waiting_event` | ✅ **自带过期**：`agent_await_deadline_s` 默认 **900 秒**，`await_expired()` 到点以 `outcome:"unknown"` 放行 | ⛔ **不扫** | `awaiter.py:108-131` · `config.py:296` |

⇒ **`waiting_event` 十几分钟就自己醒了，永远躺不满 7 天** ——
把它写进清理谓词是**死代码**，而更糟的是：`request_control` 的停表分支里
那三列 `await_kind/await_ref/await_deadline` 与 `status == 'waiting_event'`
是**互为充要**的不变式（`task_store.py:184-185` 明写）⇒
一旦将来有人"顺手"把 `waiting_event` 加进谓词而没同时清那三列，
**不变式会被静默破坏**。范围收窄就是这条护栏。

⚠️ **`waiting_human` 被扫掉时的连带面**（这是 ① 里唯一"不只是改状态"的部分）：
它名下可能挂着一条 `agent_task_decisions.status == 'pending'` 的行。
今天它**只被一个只读端点读**（`routes_agent.py:1398-1399`，没有执行体、没有消费者在等它），
但**留着它，和 `runner.py:773-779` 明确要避免的那种形态是同一个东西 —— 让 trace 替一个矛盾作证**
（一个 `failed` 的任务下面挂着一条"待你批准"）。
⇒ **同事务把它落成 `rejected`**，`decided_by` 填 `"system"`（⛔ **不填空串** ——
空串正是"还没人决"的形状，见 `models/agent.py:482` 的列默认值，填空串等于把已决项伪装成未决）。
✅ **收益是一句真话**：用户第 8 天点「批准」拿到的是 **409「该待决项已经决过了」**；
不落定的话他会拿到 `resumed:false` —— 决定**确实生效了**、执行体**确实没接回去**
（`routes_agent.py:1788-1795` 记录了那一档），比 409 难懂得多。
⚠️ 不新增第四种决定状态：`rejected` 是已有三值之一，且它的两个消费者
（`loop.py:1183/1195`）在终局任务上不会被触发。

#### 5.4.2 ① 的写入形状：**一条批量 CAS**（已定，见 §6 D6）

```python
# agent/retention.py（模块级函数，自己开 session —— ⛔ 不是 AgentTaskStore 的方法，见下）
n = (session.query(TaskModel)
     .filter(TaskModel.tenant_id == tid,
             TaskModel.status.in_((STATUS_PAUSED, STATUS_WAITING_HUMAN)),  # 🔴 状态在谓词里
             TaskModel.updated_at < cutoff)                                # 🔴 年龄也在谓词里
     .update({"status": STATUS_FAILED, "unfinished": _EXPIRED_MSG,
              "control_req": CONTROL_NONE, "updated_at": now},
             synchronize_session=False))
```

🔴 **判据必须全在 `WHERE` 里**，⛔ 不许"先 `select()` 出来再逐条判再写" ——
那是 `claim_resume` 的 docstring（`task_store.py:219-222`）点名**不许抄**的形状。

**双向都安全**，而且两个失效方向**都是响的**：

| 谁先动 | 结果 |
|---|---|
| 清理赢 | 用户点「恢复」⇒ `claim_resume` 匹配 **0 行** ⇒ 拿到明确的"不在可恢复状态"（`task_store.py:216`） |
| 用户赢 | 清理匹配 **0 行** ⇒ **一个字节都不改**，下一个 tick 再看 |

✅ **单条 UPDATE 就是一次覆盖整批的 CAS**（SQL 语句本身原子）：一行要么"仍是那个状态、仍超期"⇒ 被翻；
要么已变 ⇒ 原样不动。`rowcount` 就是"这次真的收拢了几个"的直接来源（§5.6 的 audit 用它）。
⚠️ 代价：整批共用**同一句** `unfinished` 文案（写不进各自的天数）。
这是刻意的 —— 清理**不该**为每一行定制文案，那会把一条 UPDATE 变成 N 条。

🔴 **落点不在 `AgentTaskStore` 上**（这一点推翻了 §7 初稿）：
`AgentTaskStore.__init__(tenant_id, username)`，`_scoped()` 的作用域**恒含 `username`**，
且它的 docstring 写着「**所有**任务查询都从这里出发 —— 作用域只在这一处定义」。
清理是**租户级、无用户**的，塞进去只能靠"传个假 username"或"新方法绕开 `_scoped`"——
**两条都在那个不变式上凿洞**（`routes_agent.py:1166/1300`、`runner.py:973`、`awaiter.py:173/224`
五处现有构造点**全部**是真实用户）。⇒ 它是 `agent/retention.py` 里的**模块级函数**，
自持 session、自持租户级查询 —— 与 `extraction/retention.py::run_daily` 同形（§7）。

✅ **同族的既有先例有两处，务必照抄它们的纪律**（⛔ 别自己发明）：
`abandon_unclaimed`（`task_store.py:484-528`，`running`+无主 ⇒ `failed`+`unfinished`，
docstring 明写那个谓词是**安全条件**，否则「就是把一个正在跑的任务抢先打死」）；
`request_control` 的停表分支（`task_store.py:179-202`，**"无执行体也能收拢在途态"的现成原型** ——
同样是"状态入谓词 + 单条 UPDATE + 看 `rowcount` + 清 `control_req` + 写 `unfinished`"）。

### 5.5 两条默认开带来的护栏（**必做**）

D2 拍的是 30 默认开、D5 拍的是 7 默认开 ⇒ **升级后第一次 tick 就会真的动手**。
本环境今天代价为 0（§A：数据只攒了 10 天、在途 0 个），但生产库不一定。所以：

1. **首次清理必须留痕**：每个租户**第一次真的删了行 / 第一次真的转了 `failed`** 时，
   额外记一条 `WARNING` 日志（条数 + 表 + 租户 id）。⛔ 不要只写一条 audit 就完事 ——
   audit 是给人查的，WARNING 是**当天就能在日志里看见**的。
2. **转 `failed` 与删数据分成两条独立日志**：它们一个是改状态、一个是删数据，
   混在一条里出事时说不清是哪一步。

### 5.6 实现纪律（四条）

- **排序键**：一律 `(created_at, id)`，⛔ **别照抄 `audit_log.py:296`**（它只有 `created_at`，见 §2 范式 A 那条坑）。
- **可观测**：每次清理**记一行 audit**（删了几条、哪张表、哪个租户）。
  ⇒ 否则"上周还有的记录今天没了"没有任何查证途径。
  ⚠️ **① 的条数取 `UPDATE` 的 `rowcount`，⛔ 不是"选出来几行"** ——
  这两者在 CAS 下**必须不同**（有行在语句执行前一刻被用户改掉了），
  记成后者会让 audit 比事实多，而那正是排障时唯一的对照物。
- **`paused` 上不写 `control_req` 以外的控制列**：`control_req` 归零是必须的
  （`request_control:194` 同款），但 `await_kind/await_ref/await_deadline`
  **不要顺手清** —— 见 §5.4.1，那三列与 `waiting_event` 互为充要，
  在 `paused`/`waiting_human` 上它们**本来就该是空**；去清它等于假装覆盖了那一档，
  反而掩盖了"范围为什么不含 `waiting_event`"这条设计。

---

## §5.7 实施订正（2026-10-04 · **与本文其余部分冲突时以本节为准**）

落地时核出四处**本文没写死、或本文自己打架**的地方。逐条登记，⛔ 免得日后有人照旧文"修回去"。

### 订正 1 🔴 **`agent_tasks` 行不入 TTL** —— 本文 §5.2 与 §5.4/§8.4 互相矛盾

- §5.2 那张表写：「可查窗口 30 天 | **任务行**与快照第 30 天才消失」。
- 但 §5.4 的**权威动作表只有 ①②③**（快照 / 轮次 / 会话），**没有任务行**；
  §8.4 也把 TTL 管的表枚举成「turns / conversations / checkpoints」**三张**。

⇒ **以 §5.4 / §8.4 的枚举为准**：任务行**只被 ① 改状态**（`paused`/`waiting_human` → `failed`），
**不删行**；`agent_task_decisions` 同理（只被 ① 落定，不删行）。
🔴 **这条已向用户报备**：若"§5.2 才是本意"，补一步删行是小事，但那要**新拍一次**（删的是用户可见的任务列表）。
⚠️ 顺带如实登记：`agent_task_decisions` 的**终局任务**那部分今天**没有任何 TTL**（只被 ① 落定），
它每行 0.55 KB（附录 §A），量级上不构成问题，但它是"三张表之外还有一张会长"的事实。

### 订正 2 🔴 **② 的年龄基准 = 快照自己的 `created_at`**，⛔ 不是任务的 `updated_at`

本文 §5.4 只有一句「年龄一律取 `updated_at`」，而那句是**针对 ① 的任务行**说的
（"`paused` 下没有执行体、心跳列不会动"）。**② 不能照抄**，因为 ① 会把被收拢那行的
`updated_at` 写成**"此刻"**（§5.4.2 的 CAS 形状就是这么写的）：

| ② 若按 | 后果 |
|---|---|
| 任务的 `updated_at < cutoff` | ① 刚转出来的行**当场就不满足年龄** ⇒ **「① 必须在 ② 之前」这条被点名的次序永远观察不到** ⇒ 纪律变成不可测的空话，将来谁调换也没人发现 |
| **快照自己的 `created_at`** ✅ | 次序立刻有效果：**先 ①** ⇒ 任务已 `failed` ⇒ 落进 `terminal_ids` ⇒ 超期快照被清；**先 ②** ⇒ 任务仍是 `paused` ⇒ 静默跳过 |

⚠️ **代价（接受）**：一条**躺了 60 天**才被 ① 收拢的任务，其快照**本轮就被清**
（`created_at` 早就超期）。这是对的 —— 任务已 `failed`、再也恢复不了，
那份"永不过期的全文副本"正是 §1.3 描述的问题本身。
🔴 **② 的 `status ∈ 终局` 闸门**（子查询）也是 ② 自己的，⛔ 不因为年龄换了基准就可以去掉。

### 订正 3 **① 的待决项落定判据 = 「任务已 `failed`」**，比"本轮收拢的那批"宽

§5.4.1 只说了"`waiting_human` 被扫掉时它名下 pending 的决定要落定"。落地时写成
「**该租户下、任务已 `failed` 的、仍然 `pending` 的决定**」⇒ 顺带收拢了**早先几轮**就 `failed` 掉的残留
（用户点过终止、`reconcile_on_startup` 收敛过的）。

- **理由与 §5.4.1 逐字相同**：一个 `failed` 的任务下面挂着"待你批准"，**任何时刻**都是
  「让 trace 替一个矛盾作证」。
- **CAS 下天然安全**：被用户恢复的任务是 `running`、还在等的仍是 `waiting_human` ⇒ 两者都不在集合里。
  ⛔ **别改成"先把候选 id `select` 出来再 `in_`"** —— 那会有一个真实破窗：
  候选行在 `UPDATE` 前一刻被恢复 ⇒ 本次 CAS 一行没改到它，我们却仍把它的待决项 `rejected` 掉
  ⇒ **把用户刚接回去的任务废掉**。有用例钉着（`test_settle_skips_task_that_was_resumed_meanwhile`）。

### 订正 4 §5.1 的「两个新配置」实际是**四个**；§7 点名的「排序键含 `id`」判据**不适用**

- 除 `agent_retention_days` / `agent_paused_max_days` 外，另加
  `agent_retention_interval_seconds`（日闸间隔，下限 1 小时）与 `agent_retention_enabled`（进程级总开关）
  —— 照 `run_api_key_patrol` 那一族的既有形态，不是新发明。
- **「排序键含 `id`」不适用**：`(created_at, id)` 那条纪律（`agent/prompt_history.py::_trim` 的教训）
  是为了给「**取最旧的 N 条**」定一个确定的全序；本模块**从不取最旧的 N 条**，
  它按 `cutoff` 一刀切（`< cutoff` 是布尔谓词，同秒的行要么都超期、要么都不超期）。
  ⇒ ⛔ **别为了对齐 §7 而补一条测不到东西的用例**（用空用例凑数正是本仓最忌的）。

---

## §6 拍板记录（2026-10-03）

| # | 问题 | **拍板结果** |
|---|---|---|
| **D1** | 形状：计数上限 / 时间 TTL | ✅ **时间 TTL** |
| **D2** | 默认值 | ✅ **30 天，默认开**（⛔ 非我建议的 0 —— 已按此落，并因此补了 §5.5 两条护栏） |
| **D3** | 快照全文可见 | ✅ **维持现状**（仅任务归属者，不收紧） |
| **D4** | 快照份数 | ✅ **一份**（维持今天的唯一索引） |
| **D5** | 在途任务 | ✅ **② 分级 + 超期转 `failed`**，`agent_paused_max_days` = 🔴 **7 天** |
| **D6** | 转 `failed` 走不走 CAS | ✅ **走 —— 一条批量 CAS**（状态 + 年龄**全在 `WHERE` 里**）· 范围**只有 `paused` / `waiting_human`** · 落点在 `agent/retention.py` 的模块级函数 · 连带把 pending 决定落成 `rejected`。见 §5.4.1 / §5.4.2 |

⚠️ **D6 的性质要写清**：它不是一次"新建"，是**选了一个已有的形状去照抄**。
两个可抄的先例都在同一份文件里（`request_control` 的停表分支 `task_store.py:179-202`、
`abandon_unclaimed:484-528`），而且**两条都在 docstring 里写明了"为什么谓词是那个样子"**。
⇒ 否决的方案与理由登记如下，⛔ 免得日后有人"简化"回去：

| 被否的方案 | 为什么否 |
|---|---|
| 逐条"先查再判再写" | `claim_resume` 的 docstring **点名不许抄**（`task_store.py:219-222`）；并发下清理与恢复会**两边都通过** |
| 加一个"已过期"标记列（第七态） | 前端状态映射 / `active()` / stats 分桶 / 恢复路径**四处都要认识它** ⇒ 又造出第二处判据 |
| 不做 ①，只清终局任务（退回 D5①） | 今天等价（在途 0 个），但**暂停后不回来的任务永远留着** —— 那正是 D5 要解的问题 |
| 复用既有的启动对账（`running_tasks()`） | ❌ **核过了，不行**：`task_store.py:996-1017` **只扫 `running`**，`paused` 没有执行体、压根不该有心跳 ⇒ 判据在这里不适用 |

⚠️ **如实记录一条**：`agent_paused_max_days = 7` 是我给过的最激进的一档，
拍的时候我提示过"用户隔周才回来会普遍遇到误伤"。
⇒ §5.2 那句 `unfinished` 说明**因此不是可选项**，是这条选择的必要配套。

---

## §7 实施落点

> ✅ **本节已全部执行（2026-10-04）** —— 实际落点与本节**逐条一致**，只有两处补充见 §5.7 订正 4
> （配置键 2 → 4 · 「排序键含 `id`」判据不适用）。
> ⚠️ **`agent_tasks` / `agent_task_decisions` 不删行**这一条**本节没写**，见 §5.7 订正 1。

- `config.py`：两个新键（`agent_retention_days=30` · `agent_paused_max_days=7`，
  注释里写死「0 = 关，⛔ 不得 `or` 兜底」）
- 新文件 `agent/retention.py`（形态照 `extraction/retention.py::run_daily`）——
  🔴 **① 的批量 CAS 也在这里**，⛔ 不是 `AgentTaskStore` 的方法（理由见 §5.4.2）
- `background.py`：新增 `run_agent_retention(stop)` 并挂进 `main.py` 的 lifespan
- `agent/task_store.py`：**零改动**（初稿打算在这里加方法 —— 已按 §5.4.2 移走）
- `tests/test_agent_retention.py`：**每条闸门配一条变异** ——
  至少覆盖：①/② 的顺序、`0` 不被 `or` 吞、`paused` 不被 TTL 直接清、
  `agent_conversations` 与 `agent_turns` 同批、排序键含 `id`、
  🔴 **`waiting_event` 不在 ① 的谓词里**、🔴 **① 的谓词含 `status` 与 `updated_at` 两个条件**
  （去掉任一个 ⇒ 变异必须红）、🔴 **`waiting_human` 被收拢时它那条 pending 决定同批落定**
- 文档：本文件转 ✅ + 路线图 §3.6 与 §5.1 那格划掉

✅ **§7 初稿那条未决已清**（D6，见 §6）：走 CAS、单条批量、范围两档、落点移到 `retention.py`。

---

## §8 本设计**没有**做到的事（如实写，别当待办已清）

1. **`cost_records` 也没有保留策略**（全仓唯一的 `CostRecord` 删除检索**零命中**；
   `CostStore.delete_model` 只删 `cost_models` 不删记录，`cost/store.py:805`）。
   ⚠️ 它**不在本批范围**（不是 agent 模块的表，且成本页有 30 天读时窗），
   但它是同一类问题的另一处 ⇒ **登记在案，⛔ 别以为本批做完就"全平台都有保留了"**。
2. ~~**存量数据的实际量级没有测**~~ ⇒ ✅ **已测（2026-10-03，见附录 §A）**。
   ~~于是"该留多久"是在**没有数据**的情况下做的估计。~~ 实测后 D2 的风险判断**变了**：
   ⚠️ **数据只攒了 10 天** ⇒ **"默认 30 天"今天删 0 条**，
   与我初稿写的"默认开 = 上线即删存量"**不是一回事**。详见 §A 与 D2。
3. **没有给出归档/冷存方案**。本文把 D4 的多份需求推给了"另表/冷存"，那个设计**不在本文**。
4. ~~**没有动 `agent_tasks` / `agent_task_decisions` 的清理细节**~~ ⇒
   ✅ **已定（2026-10-03）**：`agent_tasks` 的收拢谓词与 `agent_task_decisions`
   的连带落定见 **§5.4.1 / §5.4.2**。⚠️ 但**仍没有**给出"三张表是否分开可配"的最终表格 ——
   §5.1 的两个键是**统一**的（`agent_retention_days` 同时管 turns / conversations / checkpoints），
   若将来要拆成三个键，那是**新的一次口径拍板**，⛔ 别当成实现细节顺手拆。
   🔴 **而"要不要一起处理"不是可选项，是必须一起处理的**（2026-10-03 补）：
   `conversation_store.current()` 挑"当前会话"的判据是 **`updated_at` 最新**，
   **与它还有没有轮次无关**（`conversation_store.py:217-226`）⇒
   若 TTL 只删 `agent_turns` 不删 `agent_conversations`，
   用户会看到 **「左栏还有一个会话，点进去是空的」** ——
   ⛔ 不是崩溃、不是报错，是**静默的数据残缺**，而它看起来像"平台把我的聊天记录弄丢了"。
   ⇒ **`agent_conversations` 与 `agent_turns` 必须同一条 TTL、同一次清理里处理**
   （顺序：先删 turns 再删 conversation，且**同一事务**）。
   ⚠️ 另：`turns()` 本身还有读时上限 `MAX_RESTORE_TURNS` —— 那是**读面**的约束，
   ⛔ 与本批的"落库保留"不是一回事，别混。

---

## 附录 §A · 存量实测（2026-10-03，只读 `COUNT(*)` + `information_schema`）

环境：本机 `octoever_meta`。⚠️ **只有一个租户（`default`）**，
⇒ 下面这些数**是单租户的**，⛔ 别当成"全平台规模"。

| 表 | 行数 | 数据 | 索引 | **每行均值** |
|---|---:|---:|---:|---:|
| `agent_conversations` | 5 | 16 KB | 32 KB | 3.2 KB |
| `agent_turns` | 133 | 1552 KB | 64 KB | **~11.7 KB** |
| `agent_tasks` | 126 | 432 KB | 80 KB | 3.4 KB |
| **`agent_task_checkpoints`** | **31** | **1504 KB** | 32 KB | 🔴 **~48 KB** |
| `agent_task_decisions` | 29 | 16 KB | 64 KB | 0.55 KB |

**时间跨度**：`agent_turns.created_at` = **2026-09-23 09:02 → 2026-10-02 23:14**（**10 天**）
⇒ 增长 ≈ **13 轮/天**。

**任务状态分布**（这是 D5 的关键）：`completed` **124** · `failed` **2** ·
🔴 **`paused` / `waiting_human` / `waiting_event` = 0** ⇒ 今天**没有任何在途任务**。

### 三条实测才看得出来的结论

1. 🔴 **checkpoint 是最重的一张表，按每行算**：31 行就吃掉 **1.5 MB**，
   与 133 行的 `agent_turns` **持平**。每行 **~48 KB** —— 它是 `agent_turns` 单行的 **4 倍**。
   ⇒ 「快照要不要留多份」（D4）如果答"要"，**成本是线性翻倍**，不是可忽略的。
2. 🔴 **126 个任务只产生了 31 份快照**（**~25%**）。这与 §1.3 相符：
   `stop` 那一支会清掉快照，所以留下的都是"暂停过/被拦过、且没被终止"的任务。
   ⚠️ 反过来说：**这 31 份里有相当一部分属于"暂停过→恢复→跑完"的残留**——
   正是 §1.3 描述的那种「永不过期的全文副本」。
3. ✅ **D2 的风险被实测推翻了**（初稿的担心不成立）：数据只攒了 **10 天**，
   而 `agent_turns` 里**最老的一行才 10 天** ⇒ **一个"默认 30 天"的 TTL 今天删 0 条**。
   ⇒ 初稿写的"默认开 = 上线即删存量"**在本环境不成立**。
   ⚠️ 但**这不改变原理**：真正上线时数据可能已经攒了几个月，
   "默认值该偏保守还是偏激进"仍是 D2 要拍的 —— 只是**在这个环境里它今天没有代价**。
   按 **13 轮/天** 外推：一年 ≈ 4,700 轮 ≈ **55 MB**（`agent_turns`）+ 同量级的 checkpoint。
   ⇒ **这不是一个"必须马上清否则库会炸"的问题**，而是一个"该有个口径"的问题。
