# 报告定义（B1）：模板 + 两种取数来源（定期 / 当场组合）+ 证据链

> 本批**只出设计稿**（用户 2026-10-27 拍板）。落地范围见 §9，⛔ 本文不含代码改动。
> 上游：[`domain-capability-roadmap.md` §4.2](domain-capability-roadmap.md)、§5 的 B1/B2。
>
> **用户 2026-10-27 定下的两条产品要求**（本稿的骨架）：
> ① 既要**固定模板 + 定期取数生成**，也要支持**把已经查出来的数据组合成报告**；
> ② 报告必须**遵循报告要求** ⇒ 必须有**报告模板**。
> ⇒ 模板不是可选项。
>
> **同日拍板**（见 §10）：模板**先代码写、后做界面**；定期报告落**空间「文件」屏 + 站内通知 + 邮件推送**；
> 定期执行建**每空间一条「定期报告」系统会话**来存产物。

---

## 0. 一句话与三个不

**一句话**：报告的可信度不来自排版，来自**"这一章必须有哪几个数、每个数从哪个口径来、取不到怎么办"**
是**平台声明**的，而不是模型当场决定。

三个 **不**：

- ⛔ **不改 `file_export`**：它服务"把这段内容导成文件"，形态是对的，报告是它的**上游**。
- ⛔ **不内置域专属模板**（用户 2026-10-25 否掉「事故分析模板」：域专属，不是通用能力）。
  ⚠️ 但**模板机制与模板内容要分开看**：机制必须有；模板本批**代码声明**，界面化另起一批（§10）。
- ⛔ **不新造一套取数**：指标槽位只走指标执行器，结果槽位只认**本次会话已经查过**的结果。

---

## 1. 现状（每条带锚点，可复核）

| 事实 | 锚点 |
|---|---|
| 导出正文完全由模型当场组织：章节看心情、漏指标无人发现、数字不可回溯 | `agent/tools.py:2885` → `:2753` |
| 正文上限 20 万字，**没有**任何"章节是否齐全"的校验 | `agent/tools.py:2750` |
| 数据图表的数据源**只有** `ctx.last_query`（同一次 run 最近一次 `sql_query`） | `agent/tools.py:2809` |
| `metric_query` **不写** `ctx.last_query` ⇒ 按指标取的数在报告里**画不出图** | `agent/tools.py:1597-1627` |
| `ctx` 只保留**一份**查询结果；它**必须进恢复快照**（导出要审批，恢复时 ctx 重建，不存就永远画不出图 —— 2026-11-05 修），登记簿仍不进 | `agent/registry.py`（`last_query`）/ `agent/loop.py::_snapshot_payload` |
| 指标执行器自带表达式校验 / 列级权限 / RLS / 脱敏 / 成本防护 | `api/routes_metrics.py:322` |
| 导出物与上传附件同一个桶，走 `AgentAttachmentStore.store()` | `agent/attachments.py:368`、`agent/tools.py:2753` |
| 写工具两把钥匙：`needs_approval=True` **且** `write_op ∈ WRITE_OPS`，缺一即**不装配** | `agent/registry.py:252-253`、`:146`、`:174` |
| 「代码声明 + 出厂空表」有先例（方案层 `SCENARIOS = {}`） | `agent/skills/prompt.py:112`、`:190` |
| 已有**按租户的定时循环**先例（每 60s 检查，标记文件防重跑） | `background.py:44`、`main.py:293`、`utils/email_scheduler.py` |
| 已有**标准 5 字段 cron 匹配**，爬虫与抽取共用同一实现 | `utils/cron.py`、`crawl/scheduler.py:23`、`extraction/scheduler.py:35` |
| ⚠️ `api/routes_schedule.py` 是**调度策略**（优先级/限流/槽位），⛔ 不是"定时跑一个任务"的引擎 | `api/routes_schedule.py:22-90` |

**从这张表得到本设计的两个硬约束**：

1. **出图的通道与取数的通道不是同一个真相源**（`last_query` vs 指标执行器）⇒ §2.4。
2. **"组合已有数据"今天只有一份、还进不了快照**（`last_query` 一次 run 只留最后一次）⇒ §2.5 要加一本**结果登记簿**。

---

## 2. 五个形态决策

### 2.1 报告定义 = `ReportSpec`（**本批代码声明**；界面化是之后的独立一批）

形状照 `ScenarioSpec`（`agent/skills/prompt.py:112`）：`@dataclass(frozen=True)` + 模块级常量表，
**新字段一律追加在最后**（位置传参错位是静默的）。

模板的**最小职责**（也就是"报告要求"的落地方式）：**章节集合与顺序、每章的数据槽位、每章要不要叙述**。
平台据此保证"这份报告一定长成这样"，模型只填文字。

### 2.2 分工：**平台写骨架，模型只写叙述**

| 谁 | 写什么 | 为什么 |
|---|---|---|
| **平台** | 章节标题与顺序、表格、图表、缺口标记 | §4.2 判据是「同一条模板跑两遍**章节标题序列逐字一致**」—— 只有平台写标题，这条才在**结构上必然成立** |
| **模型** | 每章一段定性叙述（可选） | ⛔ 不许写它自己算的数字：数字只来自槽位 |
| **人** | 模板（本批代码声明，见 §10） | 模板 = 对外承诺，见下 |

### 2.3 两种取数来源（用户要求的两条路）

| 来源 | 槽位类型 | 数据从哪来 | 典型场景 |
|---|---|---|---|
| **指标口径** | `MetricSlot` | 指标执行器 `POST /api/v1/metrics/query`（`routes_metrics.py:322`） | 定期周报/月报；同一指标每次都能算出同一个数 |
| **本次会话的查询结果** | `ResultSlot` | 本 run 内 `sql_query` / `metric_query` 已经取回的**结果登记簿**（§2.5） | 用户先查了几张表，说「把刚才这些组合成一份报告」 |

**两条路都必须过闸门**：指标槽位走执行器的列级/行级/脱敏；结果槽位走的是 `sql_query` 当时**已经过完**的
同一套闸门（结果登记簿存的是**出口之后**的行）。⇒ 平台**不存在**第三条"绕过权限直接读库"的路径。

⛔ **模板里永远不许内联表达式**（`expr: sum(case …)`）：那会变成第二个口径真相源，
而报告上看不出差别。指标槽位只能写 `metric: <id/名字>`。

### 2.4 图表：**平台直接画 PNG 内联**，⛔ 不走 `chart` 围栏

`chart` 围栏的数据来自 `ctx.last_query`（`tools.py:2809`），一次 run 只有一份 ⇒ 三个指标的报告
必然有两张图画不出来。解法全部复用既有件：

```
槽位结果 {columns, rows}
   → chart_spec.build_option(spec, dataset)   # utils/chart_spec.py:190，⛔ 不新建 option 构造
   → chart_render._render_one(browser, option) # utils/chart_render.py:69，复用同一个 chromium
   → PNG → doc_export 支持的内联写法 ![说明](data:image/png;base64,…)
```

`_rows_as_dicts`（`chart_spec.py:152`）已经能吃 `{columns, rows}` 两种行形状 ⇒ **执行器不需要加字段**。
渲染失败一律降级成一行说明（⛔ 不在报告里留源码围栏：报告是给人看的）。

### 2.5 「组合已有数据」要加一本**结果登记簿**

今天只有 `ctx.last_query`（`registry.py`）。⚠️ **订正（2026-11-05）**：它原先"刻意不进快照"，
理由是几百行会撑爆快照 —— 但 `file_export` 要审批、恢复时 ctx 由 `ctx_from_snapshot` 重建，
剔掉它等于**每次导出都画不出图**（用户实测两次，含"先查再导"）。现在它**跟着快照走**
（写入侧已按 200 行截过），`pending-browser-verification.md` 406 有完整经过。
组合模式至少要能引用**本次 run 里的前几次**查询，因此：

- `ToolCtx` 新增 `query_results: list[dict]`（`default_factory=list`，**只 append 不改重绑定**，
  与 `last_query` 同一条 `frozen` 纪律）。
- 每条：`{qid, question, columns, rows, sql, row_count, source: "sql"|"metric"}`；
  **上限 10 条**、每条行数沿用 `last_query` 的 200 行上限（多的截断并记 `truncated`）。
- 写入方：`_sql_query` 与 `_metric_query` **各自追加一条**（后者今天连 `last_query` 都不写）。
- 🔴 **登记簿仍不进恢复快照**（10 条 × 200 行，比 `last_query` 还大；`last_query` 自 2026-11-05 起
  必须进 —— 导出审批后要靠它画图）。后果要写清：**恢复后只能走指标槽位**，
  结果槽位标"缺数据：会话已恢复，之前的查询结果不再保留"——⛔ 不许静默换数。
- 模型**看不见**这份寄存器的原始行（不涨 token）。它只看得到 `sql_query` 本来回喂的文本摘要，
  以及 `report_generate` 返回的缺口说明。

---

## 3. 模板字段

```python
@dataclass(frozen=True)
class MetricSlot:
    # 🔴 **可以为空**：空 = 这个槽位由**报告计划**（§4.2）在空间里绑定一个真实指标。
    # 原因见下：代码声明的模板**不可能知道每个空间自己的指标 id**，
    # 写死一个假 id 只会让每份报告都标"缺数据"。
    metric: str = ""
    label: str = ""                    # 文档里的槽位名；绑定后仍以它为准
    dimensions: tuple[str, ...] = ()
    filters: dict[str, tuple[str, ...]] = {}   # 列 → 值数组（与 metric_query 同形）
    time_range: str = "default"        # "default" | "month" | "week" | "last_7d" …（见 §4.2）
    required: bool = True              # False ⇒ 缺数据不标红、整块略过
    chart: dict = {}                   # chart_spec 的 spec；空 = 不出图

@dataclass(frozen=True)
class ResultSlot:
    """取自本次会话里已经查过的结果（用户："把刚才这些组合成一份报告"）。"""
    label: str                         # 槽位名，模型用它填 sources 映射
    columns: tuple[str, ...] = ()      # 期望列（用于校验与自动挑结果；空 = 不校验）
    required: bool = True
    chart: dict = {}
    max_rows: int = 50                 # 文档里最多展示多少行（报告不是明细导出）

@dataclass(frozen=True)
class SectionSpec:
    heading: str                       # 逐字进文档，⛔ 运行期不许改写（判据靠它）
    metrics: tuple[MetricSlot, ...] = ()
    results: tuple[ResultSlot, ...] = ()
    narrative: bool = True
    narrative_hint: str = ""           # 给模型的写作要求（≤ 200 字）

@dataclass(frozen=True)
class ReportSpec:
    id: str                            # ^[a-z][a-z0-9_-]{1,63}$
    name: str
    description: str                   # 给**模型**看的发现面：什么场景该用它
    sections: tuple[SectionSpec, ...]
    format: str = "docx"
    title_template: str = ""           # 例 "交通安全形势周报（{period}）"
    version: str = "1.0.0"             # 进报告与运行记录；改模板必须升
    requires_modules: tuple[str, ...] = ()   # 取值域 = MODULE_TYPES（同 ScenarioSpec 那条注释）
    periodic_default: str = ""         # 建议的 cron（如 "0 8 * * 1"）；空 = 不给默认
```

**声明期自检**（照 `skills/prompt.py` 的既有实现，导入即抛）：

- `sections` 至少 1 章；`heading` 非空且**模板内不重复**（重复 ⇒ 证据链按章对不上）。
- 槽位至少一个（整份报告只有叙述 = 不是报告，是文章）。
- `MetricSlot.label` 必须**非空**（空 metric 的槽位要靠 label 去计划里找绑定，见 §4.2）。
- `ResultSlot.label` 非空且**模板内唯一**（模型按 label 填 sources）。
- `requires_modules` 每个值必须在 `MODULE_TYPES` 里（打错一个字母 = 这道门**永远不生效**）。
- `chart` 的列名只能在运行期校验（缺列 ⇒ 该图降级 + 缺口说明，⛔ 不抛）。

### 3.1 指标槽位**空着**是合法形态：绑定在报告计划里

这是"代码声明的模板 + 租户自己的语义库"之间唯一的接缝：

- 模板里 `MetricSlot.metric` **留空**、只声明 `label` 与分组/时间口径。
- **报告计划**（§4.2）里做一次绑定：`bindings: {"总览.事故起数": "accident_count", …}`
  —— 键 = `章节标题.槽位 label`，值 = 该空间语义库里的真实指标 id/名字。
- 运行期先查绑定：**没绑定 ⇒ 该槽位标缺，原因写「未绑定指标」**（⛔ 不许挑一个"差不多的"指标顶）。
- 即时模式（对话内）同理：模型可以带 `bindings` 参数，或平台按 label 在语义库里**精确同名**匹配
  —— ⚠️ 只认精确同名，模糊匹配是猜。

⇒ 出厂那条通用模板可以**对所有空间都成立**，而不用写死任何人的指标 id。

---

## 4. 两条执行时序

### 4.1 即时生成（对话内，两种来源可混用）

```
用户："把刚才查到的各辖区情况整理成一份周报"
   │
   ├─ ① 模型调 report_generate(report_id, period?, sources={"各区事故": "q3", …})
   │      · 写工具 ⇒ HITL 确认（needs_approval / write_op="create"）
   │      · 确认框显示：模板名 + 章节数 + 将取哪些指标 / 引用哪几次查询（⛔ 不是只问"要不要执行"）
   │
   ├─ ② 平台逐章逐槽位取数
   │      · MetricSlot → 指标执行器（loopback，与 metric_query 同一条端点）
   │      · ResultSlot → 结果登记簿里按 qid 取（qid 不在 ⇒ 缺口，⛔ 不猜别的结果）
   │      · 并发 ≤5、总预算兜住工具超时；超时按"缺数据：超时"
   │
   ├─ ③ 平台组装骨架：标题 / ## 章节 / 表格 / 图表 PNG / ⚠️ 缺数据：<原因>
   ├─ ④ 模型写叙述（**一次**调用；标题 ⛔ 不许改、不许增删章节）
   ├─ ⑤ 合并 → doc_export.export() → AgentAttachmentStore.store()
   └─ ⑥ 落 report_runs（§5）
```

**为什么叙述是一次调用**：每章一次 = N 次模型调用（成本按章线性涨），且章与章互相看不见
（第 3 章要引用第 1 章的数就只能瞎写）。

### 4.2 定期生成（无对话）

```
cron 到点（每租户后台循环，照 background.py:44 的 60s 检查 + 标记文件防重跑）
   │
   ├─ ① 读该空间的「报告计划」：report_id + cron + **指标绑定（§3.1）** + 参数 + 收件人
   ├─ ② **以任务创建者的角色**执行（§6.5）：指标执行器的列级/行级权限按它算
   ├─ ③ 骨架 + 指标槽位（⛔ 定期模式**不接** ResultSlot：没有会话，没有查询结果）
   ├─ ④ 叙述：仍要模型写（模板里 narrative=False 的可全跳过）
   ├─ ⑤ 产物落位（§6.5：空间文件 / 通知 / 邮件）
   └─ ⑥ 落 report_runs（带 trigger="schedule"）
```

**与 `utils/cron.py` 的关系**：直接复用 `cron_match`（爬虫与抽取共用同一份，⛔ 不写第三份实现）。
**与 `api/routes_schedule.py` 的关系**：那个模块是**并发策略**，⛔ 不是任务引擎 ⇒ 不往里塞，
照 `email_scheduler` 那条"每租户一个后台循环 + 标记文件"的先例。

---

## 5. 证据链：每个数字回指一个来源

### 5.1 记录形状（一次 run 一行，`sections_json` 是数组）

```json
{
  "report_id": "weekly_situation", "report_version": "1.0.0",
  "trigger": "chat",                     // chat | schedule
  "sections": [{
    "heading": "事故总体情况",
    "slots": [{
      "kind": "metric", "label": "事故起数", "ok": true,
      "metric": "accident_count", "sql": "SELECT … FROM t_case WHERE …",
      "columns": ["辖区", "事故起数"], "row_count": 6, "value": null,
      "rls_applied": true, "masked_columns": [], "reason": ""
    }, {
      "kind": "result", "label": "各区事故", "ok": true,
      "qid": "q3", "sql": "SELECT …", "columns": ["辖区", "起数"], "row_count": 6,
      "reason": ""
    }]
  }]
}
```

### 5.2 落哪：**新表 `report_runs`**，⛔ 不塞附件旁挂

附件旁挂（`{id}.parsed.txt`）是文本，不可查询、不可比对两次 run ⇒ 满足不了"可被审核"。

> 🔴 **迁移两腿**：本地元库是 alembic 托管（有 `alembic_version` ⇒ `create_all` 被跳过），
> 服务器是 `create_all` 模式。⇒ 新表必须**迁移 + models 声明**两处都有，否则本地 500 /
> 服务器永远没这张表。⛔ 别只写一处。

### 5.3 文档里的呈现

正文只放一句脚注：`数据来源：指标口径 3 项 · 本次查询 2 项（详见 report_runs#<id>）`。
⛔ 不把 SQL 塞进正文——那是给审核方看的。

---

## 6. 装配、可见性、定期执行

### 6.1 新工具 `report_generate`

| 字段 | 取值 | 理由 |
|---|---|---|
| `readonly` | `False` | 产出用户可见的产物（同 `file_export`） |
| `needs_approval` | `True` | 两把钥匙之一 |
| `write_op` | `"create"` | 每次产出新文件 + 一条运行记录 ⇒ 非幂等 |
| `replayable` | `False` | 由 `write_op="create"` **性质推导**（同 `file_export` 那条不变式） |
| `untrusted_output` | `False` | 输入是平台模板与平台自己的查询结果 |

注册进 `TOOL_REGISTRY`（`tools.py:2968`），并同步 `tests/test_agent_tools.py` 的 `MODULE_BUILTINS`
（那条用例断言名单**恰好覆盖**注册表，漏一个就红）。

### 6.2 模板表为空时，工具**不装配**（保留这道闸，但出厂**不再为空**）

理由：装一个"任何 `report_id` 都 404"的工具 = 给模型一个调不动的名字 ⇒ 它撞一轮再回来。
这与本仓"⛔ 不给模型一个调不动的名字"同口径。

**拍板（§10-①）**：B1 随版本带**一条代码声明的通用模板**（「数据概览报告」：总览 / 分项 / 结论，
指标由业务按空间填），所以出厂不再是空表 —— 但是**闸门保留**：
将来如果哪次发版把模板全删了，工具应当安静地消失，而不是变成一个只能报错的入口。
用例 J5 钉这道闸（模板表为空 ⇒ 不装配）。

### 6.3 「报告」这个词已经有两个占用者

| 现有含义 | 锚点 | 与本设计的关系 |
|---|---|---|
| NL2SQL 结果卡上的「下载」→ `Q.exportReport` | `static/js/app.js:1804` / `stores/query-store.js:1469` | **单个结果的导出**，⛔ 不是本设计 |
| `file_export` 说明里的"定版报告=pdf" | `agent/tools.py:2885` | 只是格式说明，⛔ 不改它的文案 |

⇒ 工具名 `report_generate`、界面文案**「生成报告」**；代码标识符统一 `report_*`，⛔ 不用「报表」。

### 6.4 用户从哪里点进去

- **使用面**：对话里说「出一份周报」/「把刚才这些做成报告」。模型据 `description` 选模板 ⇒ 无需新界面。
- **发现面**（有哪些模板）：模板清单随工具 description 进提示词；**本批不加模板管理屏**。
- **定期配置面**（B1d）：至少需要"选模板 + 填 cron + 选收件人"。落点取**调度页新增「报告」板块**
  —— 定期报告的用户心智就是"定时任务"，与爬虫/抽取的计划放在一起最好找。
  ⚠️ 落到实现时仍要按本仓纪律回答一次"用户从哪点进去"，⛔ 别只提交端点。

### 6.5 定期执行的四条硬约束

| # | 约束 | 理由 |
|---|---|---|
| P1 | **按创建者的角色跑**（列级/行级/脱敏都按它），创建者已停用 ⇒ 计划**自动停用并告警** | 后台任务没有请求作用域，权限必须钉死在一个真实用户上；否则要么越权（按超管跑）要么全空（按空角色跑）。⛔ 不许"用系统身份绕过权限" |
| P2 | **同一时刻只跑一次**（照 `email_scheduler` 的标记文件；多副本部署时标记要落共享存储） | 否则多 worker 各跑一遍 ⇒ 一天出三份周报 |
| P3 | **产物必须落在用户找得到的地方**（拍板 §10-②③）：**每空间一条「定期报告」系统会话**存附件 ⇒ 文件屏天然可见；再发**站内通知**与**邮件** | 本仓纪律：加了产出必须答"用户从哪看见"。`conversations` 只按 `tenant_id` 分层、**没有 user_id**（`models/nl2sql.py:12-20`）⇒ 一条空间级系统会话成立；附件桶按 `conversation_id` 分层，所以它天然可用，⛔ 不用新开一个桶 |
| P3a | 站内通知**直接写收件箱**（`alerts/inbox.py::NotificationInbox.add`），⛔ **不套** `task_notice` 那套闸门 | `task_notice` 的中心判据是「用户在场就不写」（`alerts/task_notice.py` 头部）—— 那是为**对话任务**设计的；定时报告的送达场景恰恰是"用户不在场"。硬套会把最该通知的一类消息吞掉 |
| P3b | 邮件复用现有 **SMTP 配置**（`utils/email_scheduler.py` 的 Fernet 加密那套），但**收件人与周期按报告计划走** | ⛔ 不复用看板邮件的 `hour/period` 字段：那是另一件事的配置，共用会互相改 |
| P4 | 失败要**可见**：`report_runs.status` 落失败 + 原因，通知里说明白了才停 | 定时任务最坏的失效形态是"每周静默不出" |

---

## 7. 判据与风险

### 7.1 验收判据（每条都要有能红的用例）

| # | 判据 | 装置 |
|---|---|---|
| J1 | 同模板跑两遍，**章节标题序列逐字一致** | 夹具模板跑两次，比对 `sections[*].heading` |
| J2 | 指标不可见 / 不存在 / 超时 ⇒ 该槽位「缺数据：<原因>」，**⛔ 不写 0、不省略章节** | 夹具让执行器回 404 / 抛超时 |
| J3 | 每个 `ok=true` 槽位都能回指 `metric`（带 `sql`）或 `qid`（带 `sql`） | 断言 evidence 覆盖全部槽位 |
| J4 | 图表数据来自**槽位自己的**结果，⛔ 不读 `ctx.last_query` | 两槽位取不同数据，两张图 option 不同 |
| J5 | 模板表为空 ⇒ `report_generate` **不装配** | `build_tools` 返回集合断言 |
| J6 | 声明期自检：重复 heading / 空 metric / 重复 label / 错的 `requires_modules` ⇒ **导入时抛** | 直接调 `_validate_registry` |
| J7 | 组合模式：`sources` 指向不存在的 qid ⇒ 该槽位标缺，⛔ 不拿别的结果顶 | 登记簿只有 1 条、模板要 2 条 |
| J8 | 定期任务按**创建者角色**执行；创建者停用 ⇒ 不执行且状态为"已停用" | 造两个角色，断言 RLS/列级结果不同 |

**变异**（逐条五元组，红节点必须是上表某一条）：
① 标题改由模型给 ⇒ J1 红；② 缺数据写 0 ⇒ J2 红；③ 绕过执行器直接 `sql_query` ⇒ J3 红；
④ 图表仍读 `ctx.last_query` ⇒ J4 红；⑤ 空表也装配 ⇒ J5 红；⑥ qid 缺失时拿 last_query 顶 ⇒ J7 红；
⑦ 定期任务用超管/系统角色跑 ⇒ J8 红。

### 7.2 风险

| # | 风险 | 缓解 |
|---|---|---|
| R1 | 图表新路径避开 `render_all` 的降级口径 | 复用 `build_option` + `_render_one`；失败降级成一句缺口 |
| R2 | 叙述与数字矛盾（写"大幅上升"而数据是下降） | v1 只写定性 + `narrative_hint` 明令；**不假装解决** |
| R3 | N 槽位 × 执行器 ⇒ 慢 | 并发 ≤5 + 总预算；超时槽位标缺，⛔ 不整份失败 |
| R4 | 模板改了但没升版本 ⇒ 两次报告名同、形状不同 | `version` 进 evidence；升级靠评审（自检管不了） |
| R5 | 空模板表 = 静默死代码（§6.2） | 保留装配闸 + J5；出厂至少一条模板 |
| R6 | 新表迁移两腿（§5.2） | 迁移 + models 同批；本地/服务器两种模式都试 |
| R7 | 定期任务在多副本部署下重复跑 | 标记落共享存储（照 `email_scheduler` 但**要检查它是不是也踩了这个坑**） |
| R8 | 结果登记簿撑大内存/快照 | 上限 10 条 × 200 行；**不进快照**（同 `last_query`），恢复后结果槽位标缺 |

---

## 8. 明确不做

- ⛔ 公文版式（字体字号 / 发文号 / 主送抄送 / 落款）—— 那是 D1，roadmap §4.4 明写排最后。
- ⛔ "叙述里的数字必须可回溯"的自动校验（四舍五入/百分比会大量误报，误报的闸门等于没有闸门）。
- ⛔ 报告差异对比 / 报告中心的版本树（先有 `report_runs`，再说比对）。
- ⛔ 改 `chart` 围栏语义（前端内联渲染 `chart_spec.build_all` 依赖它）。

---

## 9. 分批

| 批 | 内容 | 依赖 | 验收 |
|---|---|---|---|
| **B1a** | `ReportSpec` + 声明期自检 + 指标槽位 + **槽位绑定（§3.1）** + 骨架组装 + 缺口标记 + `report_generate` + `report_runs` 表 | A1（已落） | J1/J2/J3/J5/J6 |
| **B1b** | 结果登记簿（§2.5）+ `ResultSlot` + `sources` 映射 | B1a | J7 |
| **B1c** | 图表槽位（§2.4）+ 叙述合并（§4.1 ④） | B1a | J4 |
| **B1d** | 定期执行：报告计划 + cron + 执行身份 + **系统会话** + 文件屏 + 站内通知 + 邮件推送 | B1a | J8 + P1~P4 |

### 9.1 ✅ B1a 已落地（2026-10-27）

**落点**：`src/octoever/report/{spec,builder,store}.py` · `src/octoever/models/report.py`
（`report_runs`，两腿：`alembic/versions/e4b6c8d0f2a4_add_report_runs.py` + `base.py::ensure_report_runs_table`）
· `agent/tools.py::REPORT_GENERATE` · 判据 `tests/test_report_spec.py`（22 条，变异 6/6 红）。

**与设计稿的三处偏离**（都是实现期决定，记下来免得被当成漏做）：

1. **出厂模板只有「总览 / 分项」两章，`结论` 留到 B1c。** 理由是 B1c 之前叙述由模型写，
   而只有叙述没有槽位的章节在这版**只能渲染一个占位段**——宁可先不出这一章，
   也不出"每个空间打开都看到「（待补）」"的报告。B1c 加回时把 `version` 抬到 `1.1.0`。
2. **单槽位超时不复用 `agent_tool_loopback_outer_timeout`（40s）**，新增
   `agent_tool_report_timeout = 120.0`：一次 run 要取至多 `MAX_SLOTS_PER_REPORT = 12` 个槽位、
   并发 5 ⇒ 三波 × 30s + 导出余量。⛔ 别把这两个数当同一个东西调。
3. **运行记录写在导出之前**（`record_run` → 拼脚注 → `_file_export`），因为文档脚注里的
   `report_runs#<id>` 必须是真的。记录失败 ⇒ 脚注不许写 id、模型话术改成"本次没有留下运行记录"。

**仍未验**：真实浏览器里生成一份报告并下载（见 `docs/pending-browser-verification.md`）。

### 9.2 ✅ B1b 已落地（2026-10-28）

**落点**：`ToolCtx.query_results`（`agent/registry.py`，追加式、frozen 只 append）·
`tools.py::_register_result` / `_result_tag`（`sql_query` 与 `metric_query` **各自登记**）·
`report/spec.py::ResultSlot` + `SectionSpec.results` · `builder.py::_resolve_result` ·
`report_generate` 的 `sources` 入参 · 判据 `tests/test_report_spec.py`（31 条，变异 10/10 红）。

**三处实现期决定**：

1. **`qid` 由模型在工具结果里看见**（`（结果编号 q1）` 这一行）。设计稿 §2.5 只说
   "模型看不见行数据"，但没说它怎么知道 `qid` —— 不给这一行，`sources` 就只能靠猜，
   而猜不出来时模型会拿最近一次结果顶。⇒ 一行文字是**必须**的，不是便利。
2. **编号取「已用最大值 + 1」，⛔ 不是 `len()+1`**：登记簿满了（10 条）会丢最老的，
   `len()+1` 在第 12 次登记时会**复用** q11 —— `sources` 就指到别的查询上，
   而文档表头一模一样。判据 `test_registry_caps_entries_and_never_reuses_a_qid` 钉这条。
3. **`SectionSpec.results` 追加在字段末尾**（设计稿 §3 的语义顺序是"先指标后引用"，
   但构造参数顺序照模块不变式「只许追加」，否则位置传参的既有调用会整列错位）。

**`sources` 的键两种都收**：裸 `label`（§4.1 的写法）与「章节.槽位」（与 `bindings` 同形），
⛔ 只认逐字相等。

### 9.3 ✅ B1c 图表已落（2026-10-28）—— 叙述合并见 §9.5

**落点**：`report/builder.py::_chart_lines`（`build_report(..., render_chart=)` 注入）·
`BuildResult.images` / `.chart_failures` · `utils/chart_render.py::render_option`（单图，
与 `render_all` **共用**锁 / 常量 / 浏览器）· `tools.py::_report_generate._render_chart` ·
`_file_export(..., *, extra_images=)`。判据 `tests/test_report_spec.py`（36 条，变异 **14/14** 红）。

**五处实现期决定**：

1. 🔴 **图片地址就是 `images` 的键**：`chart:report:<章>.<m|r><序>`。`doc_export.image_bytes`
   按**地址原样**查 ⇒ 正文写一个串、字典用另一个串，就会静默得到一个坏链接（导出侧只
   `logger.warning` 后降级成段落）。⛔ 别分别生成两套命名。
2. 🔴 **空结果在 `_render_chart` 本地判**（「这个槽位没有数据，画不了图」）。
   `chart_spec.build_option` 那句原因是写给**模型**的（"先 `sql_query` 再画图"）——
   它会原样进文档，对用户就是一句错话。
3. 🔴 **只有 `docx/pdf/pptx` 传 `render_chart`**。`md`/`txt` 是**原样落正文**，
   `![…](chart:report:…)` 会变成一个指向不存在地址的图片标记。
4. 🔴 **画不出来只留一行说明**（「（图表未能生成：<原因>）」），⛔ **不留 ` ```chart ` 围栏**
   —— 围栏的数据来自 `ctx.last_query`，一次 run 只有一份，多槽位必然把别人的数画成这张图（§2.4）。
5. **渲染器抛异常也在 `builder` 内降级**（「图表渲染出错（X）」）：一张图不该拖垮整份报告。

**当时的三处遗留（叙述合并已在 §9.5 补齐）**：

- ~~叙述合并（§4.1 ④）没做~~ ⇒ 已在 §9.5 落地：出厂模板回到三章、`version` 抬到 `1.1.0`。
- ~~出厂模板没有 `chart` 槽位~~ ⇒ 已在 §9.5 补上（分项槽位，轴由结果集推导）。
- 图表只在**导出件**里，对话屏不内联（内联渲染是另一条路，见 `chart-inline-render-b2`）。

### 9.4 ✅ B1d 定期执行已落（2026-10-28，未提交）

**落点**：

| 腿 | 文件 |
|---|---|
| 计划表 | `models/report_plan.py`（`report_plans`）+ `alembic/versions/f5c7d9e1a3b5_add_report_plans.py` + `models/base.py::ensure_report_plans_table` |
| 计划读写 | `report/plan_store.py`（`ReportPlanStore`；**无进程级缓存** —— 状态是跨实例的） |
| 生成一件事 | `report/runner.py`（`generate_report`：会话 → 组装 → `record_run` → 导出 → 归档） |
| 定时 | `report/scheduler.py`（60s / `distributed_lock(timeout=0)` fail-closed / `last_fired_key` / `asyncio.create_task`） |
| HTTP 面 | `api/routes_reports.py`（7 个端点，前缀 `/api/v1/reports`，闸门 = `require_module("agent")`） |
| 界面 | `frontend-agent/src/views/ReportsView.vue` + `App.vue` 侧栏「报告」（`moduleOn` 组） |
| 判据 | `tests/test_report_schedule.py`（9 条 / 变异 6）· `tests/test_reports_api.py`（13 条 / 变异 5）· `MODULE_GATE_FLOOR["agent"] 29 → 36` |

**六处实现期决定（与 §6.5 的四条约束逐条对应，偏差都在这里）**：

1. 🔴 **产物落在「创建者自己的」系统会话，不是「每空间一条」**（偏离 P3 的字面）。
   理由：附件桶 `AgentAttachmentStore` 的三元组是 `(tenant, username, conversation_id)`，
   `list_for_user` **按用户**列 ⇒ 空间级会话里的附件，**别人在「文件」屏看不到**，
   而"空间级会话"在附件层根本不成立。⇒ 每条计划在**它自己的创建者**名下建一条
   `「定期报告」` 会话（`ensure_system_conversation`，按标题复用）。
   ⚠️ 连带后果：**换创建者 = 换归档位置**，所以 `PUT /plans/{id}` 结构上就改不了
   `created_by`（`ReportPlanPatch` 里没有这个字段）。
2. 🔴 **后台执行**只能绑**指标槽位**，⛔ 绑不了结果槽位：结果槽位引用的是"本次对话里
   查好的那条结果"，而定时执行没有对话。界面上如实写出来，⛔ 不给一个注定落空的输入框。
3. **不做补跑**（catch-up）：错过了那一分钟就跳过，⛔ 不补。补跑会让"一天出三份周报"
   以另一种形式回来，而且用户看到的周期与他配置的周期不再一致。
4. 🔴 **去重键 = `last_fired_key`（`YYYYMMDDHHMM`），用一条带条件的 `UPDATE` 原子占位**
   （`WHERE last_fired_key != 新值`）：`mark_fired` 返回 0 = 别人已经跑过这一分钟。
   ⛔ 别改成"先读后写" —— 多副本下读-写之间正好是两份周报的窗口。
5. 🔴 **创建者不可用时计划自动停用**，⛔ 不降级成系统身份跑（P1 的红线：后台任务必须有
   一个**真实用户**的权限口径）。停用之后仍然**送达一条通知**说清原因 ——
   "悄悄不再跑了"是这类功能最坏的失效形态。
6. **cron 保存时校验「未来 7 天至少触发一次」**：语法合法但永不触发的组合（`0 0 31 2 *`）
   会让用户等一份永远不来的报告。⚠️ 这仍然只是**语法 + 可达性**，不校验时区/夏令时。

**界面（B1d-3）**：侧栏「报告」= 智能调度里的一屏（`moduleOn` 组，⛔ 不是平台配置档）。
① 选模板（依赖模块缺的**灰显**，⛔ 不隐藏）→ ② 绑指标（留空合法 = 缺数据）→
③ 周期/收件人 + 「先试一次」→ ④ 计划列表（启停/编辑/删除，删除是**武装态**）→
⑤ 运行记录。写面（②③④）只对 `admin`+ 渲染；「先试一次」任何登录用户都有
（它按**他自己**的权限取数，走 `trigger="manual"`）。

⚠️ **本节所有界面观感零浏览器验证** ⇒ `docs/pending-browser-verification.md` #329。

### 9.5 ✅ B1c 叙述合并已落（2026-10-28，未提交）

**落点**：`report/narrative.py`（`build_payload` / `write_narrative` / `parse_narrative` /
`sanitize_paragraph`）· `builder.py::build_report(..., narrative=)`（一次调用、注入式）·
`report/runner.py::generate_report`（对话与定期共用）· `tools.py::_report_generate._narrative`
（按剩余预算让路）· `utils/chart_spec.py::derive_spec`（图表轴推导）·
`spec.py` 出厂模板三章 + `version 1.1.0` + 分项槽位带 `{"type":"bar","auto":True}`。
判据 `tests/test_report_spec.py`（43 条，变异 **20/20** 红）。

**七处实现期决定**：

1. 🔴 **整份报告只调一次模型，且在全部取数完成之后、正文渲染之前**。逐章调用 = 成本按章
   线性涨，且章与章互相看不见（`结论` 要引用前两章的数就只能瞎写）。
2. 🔴 **章节标题永远是平台的**。模型只拿到标题清单并原样回键；
   `sanitize_paragraph` 丢掉正文里**所有以 `#` 开头的行**，`build_report` **再筛一遍**只收
   `narrative=True` 的章。第一道防模型"帮忙加章"，第二道防**换个注入口忘了筛** ——
   漏掉的形态是文档里多出一个未知章节，而 J1 在 `ReportSpec` 侧完全看不出来。
3. 🔴 **叙述排在每章数据之后**。理由不是排版：第 2.2 条"模型⛔ 不许自己算数字"**没有代码闸**
   （只能靠提示词）⇒ 让读者能拿紧挨着的表格核对它说的话。这是这条红线唯一的结构性兜底。
4. 🔴 **失败不拖垮报告**：调用失败 / 超时 / 格式不对 ⇒ `BuildResult.narrative_error` 带原因，
   报告照出；工具回喂文本里逐字写「叙述段没有写成」并⛔ 不让模型说成"已写好"。
   **只有零槽位的章**（`结论`）才在正文补一句「（叙述未能生成：<原因>）」 ——
   有数据的章自己能自证，而给一个空标题不给解释会被当成排版错误。
5. 🔴 **叙述要给工具的时间门让路**：`_narrative` 从进函数起算，剩余 < 15s 就**不写**并如实说
   （"本次生成的时间预算不足"）。一份没有叙述的报告仍然有用，一份被超时掐掉的什么都没有。
   ⇒ 后台定期路径没有这道外门，用 `NARRATIVE_TIMEOUT_S`（45s）。
6. **成本记账**：`record_type=RECORD_TYPE_AGENT` + `label="report"`（固定短名 —— `label` 落
   `cost_records.task_id`，是 `String(64)`，⛔ 别把模板 id/时段拼进去）。
   ⛔ 不为叙述新开 `record_type`：那会牵动成本页的分模块口径。
7. 🔴 **出厂模板的 `chart` 只能"推导轴"**：模板的指标是运行期绑定的，**声明期不可能知道列名**，
   而 `build_option` 要求 `x`/`series` 逐字命中列名。⇒ `derive_spec` 收得很窄：
   恰好一列非数值列当横轴、1~4 列数值列当序列，**判不出来就给原因**（⛔ 不猜 —— 猜错的图
   横轴是另一列，"看着挺对"比没有图更误导）。推导结果仍走 `parse_spec`（只有它懂五键清洗）。

**顺带记一笔（免得下次当成 bug 去查）**：`tests/test_report_spec.py` 里的 `MUTATIONS`
用**逐字节锚点**，其中 `B1c-1` 的锚串随本批的渲染循环重构改过 —— 改循环形状时**必须同步**
改它，否则装置报"没红"（= 假绿）。

⚠️ **零浏览器验证** ⇒ #329 ⑦（结论章 + 分项图的观感）。

---

### 9.6 ✅ B2 计划级自定义结构（2026-10-28，未提交）

**能改什么**：章节增删 / 章节改名 / 槽位增删 / 槽位改名 / 每章「让模型写一段」的开关。

**落点**：`spec.py` 的 `_OVERRIDE_KEYS` / `SpecOverrideError` / `override_from_spec` /
`apply_override` / `resolve_spec` · `models/report_plan.py::spec_override_json`
（+ 迁移 `c7e1a4b9d2f6`）· `plan_store.py` 读写 · `routes_reports.py`
（`/generate`、`POST/PUT /plans`）· `scheduler.py::_run` · `runner.generate_report(custom=)` ·
`ReportsView.vue` 的结构编辑器。判据 `test_report_spec.py` +3 ·
`test_report_schedule.py` +3 · `test_reports_api.py` +5；变异 **B2-1~B2-11** 全红。

**六处实现期决定**：

1. 🔴 **覆盖存在「计划」上，不做空间级模板库**。周报与月报本来就是两条计划 ——
   差异放在计划上，就不用回答"改模板要不要动历史"。也不新建第二份模板登记表：
   §10-① 那句"模板 = 平台对外承诺"仍然成立，**出厂模板还是代码声明的**。
2. 🔴 **整份替换 `sections`，不做补丁合并**。补丁要多一层合并逻辑，而合并出来的东西
   没人能一眼看懂；整份替换 + 界面显示当前生效结构，最不容易误会。
3. 🔴 **槽位口径按 label 逐字继承**（`metric` / `metrics` / `dimensions` / `filters` /
   `time_range` / `chart` / `required`），基础模板里没有同名槽位就用一个干净 `MetricSlot`。
   ⛔ 不做模糊匹配：改个标题就把口径换成另一个槽位，是本仓最怕的那类错。
   **章节的 `narrative` / `narrative_hint` 同理按同名标题继承** —— 不继承的话，
   调用方只要不显式带这两个键，「结论」章就从"模型写一段"静默变成一个空标题。
4. 🔴 **结构坏了必须如实失败，⛔ 不许回落到出厂结构**（`resolve_spec` 的返回值就是这条纪律）。
   定期跑的时候结构不合法 ⇒ `last_status=failed` + 原因写进 `last_error` + 通知收件人
   「不会退回出厂结构跑，请修正或恢复出厂」；**⛔ 不自动停用计划**（这是用户能改的事）。
   HTTP 面上分两档：模板不存在 404、结构不合法 400（混成一档会让人去换模板）。
5. 🔴 **PATCH 判"带没带 `spec_override`"必须用 `model_fields_set`**：`null` 是
   **恢复出厂结构**的唯一表达，`is not None` 会把它静默吃掉。前端因此**恒带这个键**。
6. 🔴 **运行记录上打 `+custom`**（`report_version = "1.1.0+custom"`）：结构本身已逐章快照在
   `report_runs.sections` 里，这个标记补的是"一眼可见"—— 否则历史里两行同版本号、
   结构却不一样，看的人只能猜。⚠️ 没有新开列（`sections` 已经是真值，再加一列就是两份真值）。

**前端的四条**：结构编辑器只在 `canPlan` 下出现（结构存在计划行上）；改名时**绑定键跟着搬**
（`_moveBinding`，⛔ 不删旧值也不留两份）；「恢复出厂」= `struct = null`（⛔ 不是把出厂结构复制
一份送上去 —— 那样平台以后改出厂结构，这条计划还钉着今天这份）；「先试一次」也带
`spec_override`，否则试出来的是出厂结构、存下去却是自定义结构。

⚠️ **零浏览器验证** ⇒ #333（结构编辑器的观感与改名搬绑定的手感）。

---

## 10. 拍板记录（2026-10-27）

| # | 问题 | 结论 |
|---|---|---|
| ① | 模板写在哪 | **先代码写，后做界面**：B1 随版本带一条**通用模板**（「数据概览报告」：总览 / 分项 / 结论，指标由业务按空间填）。界面化（空间管理员自建模板 + 版本 + 审核）单独一批，⛔ 不在 B1 里混做 |
| ② | 定期报告的产物与通知 | **空间「文件」屏 + 站内通知 + 邮件推送**（三者都要）。站内走 `alerts/inbox.py` 直接写收件箱（理由见 §6.5 P3a）；邮件复用现有 SMTP 配置，收件人按计划走 |
| ③ | 定期报告存哪 | **每空间一条「定期报告」系统会话**（`conversations` 无 user_id，空间级成立）；附件走同一附件桶，「文件」屏天然可见，用户点进去还能追问 |

**为什么当时要问 ①**（记录一下，免得下一任以为这是无谓的犹豫）：模板表如果一直为空，
`report_generate` **根本不会装配**（§6.2）——不是"生成得差"，是模型压根看不见这个能力。
"必须有模板"这条要求本身不解决它，得先有一条具体的模板存在。

### 仍未定、但不挡开工的一件（实现期决定即可）

1. **定期配置面落点**：建议调度页新增「报告」板块（§6.4）。

> 附带解决掉的一个问题（写这份稿时发现的）：代码声明的模板**不可能知道每个空间自己的指标 id**。
> 如果模板里写死 `metric`，那每份报告在每个空间都会标"缺数据"。⇒ 见 §3.1：
> 模板只声明槽位，**绑定在报告计划里做**。出厂那条通用模板因此对所有空间都成立。
