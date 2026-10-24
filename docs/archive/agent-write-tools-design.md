# 内置写工具（P1/P2/P3）：增改查可、删不行（设计稿）

> ✅ **状态：P1 与 P2 均已施工**（2026-09-25，**均未提交、未部署**）。§10 的
> **步 0–4 全部落地**（机制 + 第一个写工具 `schema_reindex`），
> **步 6（P2 `crawl_run`）也已落地** —— 用户 2026-09-25 拍板「做，但先出设计方案」
> 再「按你的建议改一版」⇒ 方案与施工记录**另立一稿**：
> [`docs/archive/agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md)（其 §14）。
> 本稿的施工记录、实际跑出来的数字、四条新发现见 **§14**。
> §12 第 4・7 条**已结案**（见下表）。
> ⚠️ 当前工作区**未提交**（与步 2b、左栏加宽同一批）。
>
> **本稿不重写** `docs/archive/agent-tools-design.md` §4.7 —— 那两张代价表（`schema_reindex` / `crawl_run`
> 的幂等·配额·审计·闸门四行）与 §4.7.1 的 P1 动手清单**原文有效**，直接引用。本稿新增的是四件它没有的事：
>
> 1. 用户 2026-09-25 新定的口径「**增改查都可以，删就不行**」—— 它落在哪一层、怎么实现；
> 2. 第三个写操作（**提取**）的真实阻塞原因 —— 是**实测缺陷**（R5），不是政策；
> 3. **闸门 A（工具装配）放宽**的完整设计 —— §4.7 只给了判据一行 + 两个待拍板副作用；
> 4. **闸门 B（SQL 执行）的建议形态** —— ⛔ **本稿不落地**，等 §12 拍板。
>
> **解锁条件已满足**：§4.7 末尾那条硬顺序写着「`needs_approval` 的消费点目前未提交 ⇒ 阶段 2 落地前
> 做不了 P1」。**阶段 2 已随 `0de35d2` / v0.117.0 入库**，HITL 全栈在位（§3.1 逐处实测）。
> §13 那次把 `crawl_run` 判成「**缓**（等 HITL 上线后单独拍）」—— **那个"单独拍"就是本稿**。
>
> 用户原话（2026-09-25）：「跑提取任务，爬虫任务，写入数据库等等，**我都希望最终能实现的**」
> 「**增改查都可以，删就不行**」。
>
> 前置：`docs/archive/agent-tools-design.md`（P0，工具目录与回环机制）· `docs/archive/agent-cockpit-stage2-design.md`（HITL）。

---

## §0 三句话结论

1. **写工具的技术前置今天齐了。** HITL 的消费点（`loop.py::_needs_approval` / `_stop_for_approval` K1′）、
   待决表（`bb22cc33dd44` 的 `agent_task_decisions`）、裁决端点、前端处置界面**全部在位**
   ⇒ §4.7 那次「缓」的**唯一**理由已消失，可以重开。
2. **「删不行」不是工具层的事。** 它必须落在 `SQLExecutor.validate`（**闸门 B**）—— 因为 `sql_query`
   是一条**任意 SQL 通道**，只要执行层放开，"删"就绕开**全部**工具闸门从 SQL 进来（§8.1）。
3. **三个愿望里，提取那个卡在一个实测缺陷上，不是政策。** `POST /extraction/tasks`
   **完全没有幂等**（R5，`mcp/server.py` 模块 docstring 原文），而规范假定「客户端断线换新 request id
   重发」**必然发生** ⇒ 直接上就是 N 倍 LLM token。**修法待定，修好之前不发这个工具。**

---

## §1 目标与非目标

### 1.1 目标

- 让智能调度能**发起**平台已有的事务性动作：重建索引（P1）、跑一轮采集（P2）、建/跑提取任务（P3）。
- 口径按用户 2026-09-25 定：**凡是「增」「改」「查」性质的都允许**（含幂等的重建类），**「删」一律不允许**。
- 每一个写操作都必须**在发出去之前有人点头**（HITL），且**可证明无副作用**（闸门位置在 K1′）。

### 1.2 非目标（本稿明确不做）

- ⛔ **不给「删」开任何档位** —— 不开给空间、不开给超管、不做「二次确认后可删」。理由见 §8。
- ⛔ **不做「写入数据库」的设计** —— 用户把它列进了愿望，但它**不在 §4.7 的清单里**，
  且它与「删不行」直接冲突（§8.3）。本稿只把边界和必须回答的问题写下来，不设计。
- ⛔ **不动 ①面**（`/mcp` 那 13 个工具）与 **③面**（外部能力包）。三张工具面各自独立。
- ⛔ **不改 `readonly` 字段的语义**（§5.1 给了理由）。
- ⛔ **零迁移**（本批全部落在既有列/既有表上）。

---

## §2 决策记录

### D1 — 「增改查 / 删」是**语句类型**的区分，不是工具的区分

工具层只能回答「这个工具装不装」。`sql_query` 一个工具就能产出任意语句类型
⇒ **这条口径必须按语句类型实现，不能按工具名实现**。落到 §8。

### D2 — 🔴「删不行」的实现位置 = **闸门 B**（`SQLExecutor.validate`），不是闸门 A

| 若实现错了位置 | 失效形态 |
|---|---|
| 只在闸门 A（工具层）挡 | 模型改用 `sql_query` 写一条 `DELETE` ⇒ **绕开全部工具闸门**，且没有任何红灯 |
| 只在提示词里写 | 对话屏里"用户"就是提问的人，模型可能自己点头 ⇒ 等于没挡 |

⇒ 唯一挡得住的地方是**执行层**。而执行层今天是**白名单 + 黑名单双保险**，白名单那一支是决定性的
（§3.4 实测）。

### D3 — `replayable` 的判据 = **幂等性**，不是「读还是写」

registry 的契约（`agent/registry.py:101-105`）原文：`True` 只对「重调一次也无副作用」的调用成立。
批准后的恢复是**从断点重放这一次调用** ⇒ **非幂等的写工具标 `replayable=True` 就是一次静默双写**
（模型看到的还是"成功"）。逐工具取值见 §6 那张表。

⚠️ 这条不是理论：registry 自己点名了同族陷阱 —— `sql_query` 的 `True` **依赖
`api/pipeline.py:957-963` 的 DML 跳过**，「哪天那个跳过被去掉，这里就变成一个**静默的双写通道**」。

### D4 — 闸门 A 放宽的判据：`readonly or (write_op in WRITE_OPS and needs_approval)`

§4.7 第 2 条给的是「`readonly or needs_approval`」。本稿**收紧一档**：写工具想装配，必须
**同时**满足「操作在允许集合内」**且**「有人工确认」—— 这样「删」是**两道都过不去**，
而不是靠一条口头纪律。见 §5.1。

### D5 — 🔴 `write_op` 只能加在**内置**工具上，⛔ 不能拿外部工具的 `side_effect` 当闸门

内置工具的字段是**我们写的** ⇒ 可信、能当闸门。
外部工具的 `side_effect` 明文规定「**谁都不许读它做判断**」(D24)，因为那个值来自**远端、不可信**。
**这个区别正是前者能当闸门、后者不能的原因** —— 两者形式像，地位相反，别混。

### D6 — 风险排序：`schema_reindex` < `crawl_run` < `extraction_run` < 写 SQL

判据是**「不可逆性」**，不是「写还是读」：

| | 不可逆的部分 | 排序 |
|---|---|---|
| `schema_reindex` | 无（**派生数据，可从数据源重算**，重复调终态相同） | 1 |
| `crawl_run` | 🔴 **不可撤销地烧当日配额** + 真实访问第三方站点 | 2 |
| `extraction_run` | 🔴 **N 倍 LLM token**（无幂等，R5）+ 建新任务行 | 3（**先修 R5**） |
| 写 SQL | 改**业务库**，误写可能无法回滚 | 4（**未设计**） |

### D7 — 写工具与只读工具**共用同一个回环原语**，⛔ 不为写另造一套

`agent/loopback.py::fetch_json`（`loopback.py:59`）已经是回环的唯一实现，窄令牌身份、超时、脱敏、
审计、模块闸门**全在真端点上自动成立**（§5.3 of 那份稿）。写工具只是**换一个 path + 一个 method**。

---

## §3 现状事实（本稿逐条实测，行号对当前工作区）

### 3.1 ✅ HITL 全栈在位（这是「解锁」的依据）

| 层 | 位置 | 做了什么 |
|---|---|---|
| 判据 | `agent/loop.py:938 _needs_approval` | 读出这个工具要不要先问人 |
| 闸门位置 | `agent/loop.py:1040` **K1′** | K1（暂停请求）**之后**、调用**发出去之前** ⇒ 被拦下的调用**可证明无副作用** |
| 停下来 | `_stop_for_approval`（`loop.py:951`） | 落 `agent_task_decisions` 待决行 · 该步记 `STEP_AWAITING` · 任务转 `waiting_human` |
| 表 | 迁移 `bb22cc33dd44`（现查 = **heads**） | 建 `agent_tasks` / `agent_task_checkpoints` / `agent_task_decisions` |
| 裁决 | `api/routes_agent.py:987` `.post("/tasks/{id}/decisions/{did}/approve")` · `:1001` `/reject` | 批准 ⇒ 从断点重放；拒绝 ⇒ 喂「被用户拒绝、别重试」 |
| 查 | `api/routes_agent.py:785 pending_decisions` | 任务详情里带 `pending_decisions` |
| 前端 | `frontend-agent/src/components/TaskCard.vue` · `views/TasksView.vue` | 处置界面已存在 |

### 3.2 三道程序化闸门今天的形状

| # | 闸门 | 位置 | 今天的判据 |
|---|---|---|---|
| A | 工具装配 | `agent/tools.py:1120` | `space_toggleable(s) and s.name not in _tools_off(tenant_id)` |
| A′ | 那个谓词本身 | `agent/tools.py:917 space_toggleable` | **`bool(spec.readonly)`** |
| B | SQL 执行 | `db/executor.py:180 validate` + `:302 execute` | 白名单 `_ALLOWED_STATEMENT_TYPES` + 黑名单 `_FORBIDDEN_STATEMENT_TYPES`，`allow_dml` 时各挪一格 |

⚠️ `space_toggleable` 有**两个消费方**：`build_tools`（装配）与 `builtin_tool_catalog`（门户 chip 的数据源）。
放宽它 = **两边同时放宽**（这是有意的，见 §5.2）。

### 3.3 🔴 那三条「反写工具」用例 —— **本批唯一真闸门**

**这就是今天挡住写的全部力量**（不是权限，是用例）：

| 用例 | 逐字钉死了什么 |
|---|---|
| `tests/test_agent_tools.py:241 test_registry_has_no_write_tools` | `all(s.readonly …)` **且** 逐名 ban 了**四个**：<br>`("crawl_run", "extraction_run", "schema_reindex", "execute_sql")` |
| `tests/test_agent_tools.py:255 test_build_tools_filters_non_readonly` | 第二道闸：哪怕混进候选，装配层也滤掉 |
| `tests/test_agent_control.py:475 test_builtin_tools_are_replayable` | 对**每一个**成员断言：`readonly is True` · `replayable is True` · `needs_approval is False` |

🔴 **注意那张 ban 名单**：`crawl_run` / `extraction_run` / `schema_reindex` / `execute_sql`
—— **恰好就是用户 2026-09-25 说的那三件事加一个写 SQL**。也就是说：**这台平台的既有设计，
把用户想要的东西逐名写在了一张"禁止名单"上**。§5.3 讲这三条用例怎么重写（**语义变了，不是删断言**）。

⚠️ 还有一份**手抄名单**：`tests/test_agent_tools.py:72 MODULE_BUILTINS`（工具 → 模块归属表）。
加工具时**只改这里**（它同时是 §9.4 说的「加工具会被打破的 15 处」之一）。

### 3.4 闸门 B 的真实档位（**写稿当天做不到「只放增改」** —— ✅ 已由 §15 翻案）

```python
_DML_TYPES = {"Insert", "Update", "Delete", "Alter", "Create"}   # db/executor.py:148
```

```python
# db/executor.py:210-211 —— 注意是**成对**挪的
forbidden_set -= self._DML_TYPES
allowed_set   |= self._DML_TYPES
```

| `allow_dml` | 效果 | 谁在用 |
|---|---|---|
| `False` | 五类**全拒** ⇒ `DML_REQUIRES_APPROVAL`（`executor.py:317`） | 内置 `sql_query`（经 `api/pipeline.py:957-963` 跳过执行） |
| `True` | 🔴 **五类全放行**：增、改、**删**、改表、建表 | **已经上线**：`api/routes_approval.py:42`/`:46`（`POST /api/v1/approval/execute`，门 = `role in ("admin","super_admin")`） |

⇒ **「只放增改」这一档不存在。** 打开开关给你的**不只是"增改"**。这正是用户口径与现状的**第一个正面冲突**。

> ✅ **2026-09-25 已翻案** —— 用户拍板「两条路**一起收紧**」，改动与实测见 **§15**。
> 上面那张表两行现在是**历史快照**：`allow_dml=True` 今天只放增改。

### 3.5 ⚠️ `is_dml` 覆盖不到 `Drop` / `Truncate` —— 今天靠黑名单兜住（✅ 该告诫已按 §15 遵守）

`is_dml`（`db/executor.py:151`）判的就是 `_DML_TYPES` 那五类，**不含 `Drop` / `Truncate` /
`Replace` / `Merge`**。今天没出事，只是因为 `validate()` 的黑名单
（`db/executor.py:43-47`）里有它们。

🔴 **推论**：照 `is_dml` 去实现「删不行」，**`DROP TABLE` 会直接漏过去**。
⇒ ⛔ 判据必须走 `validate()` 那套，不能走 `is_dml`。

### 3.6 🔴 提取侧无幂等（R5）—— `mcp/server.py` 模块 docstring 原文

> **实测（R5）后砍掉了一个**：`POST /extraction/tasks` **完全没有幂等**
> （`api/routes_extraction_task.py:101` 每次调用都 `create_task()` 造新行），而提取那套 DB 乐观锁锁的是
> 「同一个任务行的执行权」（`ET.id == task_id`），**拦不住重复提交**。规范移除 SSE 续传之后，
> 「客户端断线换新 request id 重发」是**规范假定会发生的事** —— 直接上就是 N 倍 LLM token。
> **修法待定，修好之前不发这个工具。**
>
> ⚠️ 同一段还写着：「别照设计稿 §6.1 的表把第三个补上。」
> ⇒ 提取那个写工具**不是排队等做，是等技术问题先解决**。§4.3 把它列为**阻塞**。

### 3.7 `crawl_run` 的端点闸门（回环会自动带上，逐条实测 `crawl/routes.py:897`）

| 闸门 | 值 |
|---|---|
| 角色 | `_require_role(request, "editor")`（`:905`）⇒ **viewer 提问会被 403** |
| 源状态 | 非「已批准 + 已启用」⇒ **400**（`:911-912`） |
| 源不存在 | **404**（`:910`） |
| 同源并发 | running ⇒ **409**（docstring `:901`）—— MCP 的 description 明说「**此时不要重试**」 |
| 配额 | `QuotaExceeded` ⇒ **429**（`:918`），**不可撤销** |
| 传参 | `fetch_limit: int | None = None`：**0 ≠ 未传**（0 = 跳过源级配置、直接回全局默认） |

---

## §4 写操作清单（逐件写清「内部是什么 / 机制 / 幂等 / 代价 / 状态」）

### 4.1 P1 — `schema_reindex`（重建 schema 向量索引）

- **内部**：回环 `POST /api/v1/schema/index`（`api/routes_query.py:260`）。§4.7 已核过：`clear_index()` +
  `index_tables()` + `_prune_stale_cache` **都已在那一个端点里**。
- **机制**：回环（R2）。理由 = 模块闸门 + 脱敏 + 审计（§4.7 表）。
- **幂等**：✅ **幂等、可从数据源重算**（不改业务数据、不删任何东西，重复调终态相同）。
- **代价**：不烧配额、无审计丢失风险。⚠️ **可能顶穿 30s 内层超时**（重建大库索引）—— §4.7 已登记。
- **状态**：🟢 **可以施工**。动手清单 = §4.7.1 那四条，**原文有效**，本稿不重复。补两条它没写的：
  - 归属模块 = **`nl2sql`**（`MODULE_BUILTINS["nl2sql"]`）；
  - `TOOL_TIMEOUT_SETTING` 要**单配一档**（漏了会**静默落 30s KB 档**，见 D9 那条纪律），
    且**外层仍须严格大于内层**（§5.5 补记的契约）。

### 4.2 P2 — `crawl_run`（跑一轮采集）

- **内部**：回环 `POST /api/v1/crawl/sources/{source_id}/run`。
  ✅ **参照实现已经存在且在跑**：`mcp/server.py:397 octoever_crawl_run`（含参数拼法、409 文案、
  「0 = 未指定」那条镜像写法 —— 见 §3.7 末行）。
- **机制**：回环。**必须** —— 审计的 `_log(request, …)` 需要 `Request`，直调会丢（§5.3）。
- **幂等**：🔴 **非幂等**（MCP 侧 E22 已钉死 `idempotentHint=False`）⇒ **`replayable=False`**。
- **代价**：🔴 **不可撤销地烧当日配额** + 真实访问第三方站点。§4.7 表 + §10.3 已登记。
- **状态**：🟡 **可以施工**（§13 那次「缓」的理由 = 等 HITL，**今天满足**）。归属模块 = **`crawl`**。
- ⚠️ **角色**：端点要 `editor+`，而回环令牌带的是**提问者本人的角色**（阶段 2 的 `role` 查库现取）
  ⇒ viewer 提问 ⇒ 403。工具的 `description` **必须写明这条**（MCP 那句写得好，可直译），
  否则模型会把 403 说成"平台坏了"。

### 4.3 P3 — `extraction_run`（建/跑提取任务）—— ✅ **2026-09-26 已发布**

- **内部**：回环 `POST /api/v1/extraction/tasks`。
- **幂等**：🔴 原为**完全没有**（§3.6 原文），这是**唯一**卡住它的东西。
  ✅ **2026-09-26 已修** —— 提交端点按请求身份指纹做幂等重放，见
  [`docs/archive/extraction-submit-idempotency-design.md`](extraction-submit-idempotency-design.md)
  （用户拍板：B-1 复用主键零迁移 / 指纹含 `created_by` / 重放回 200+`reused` /
  终态不去重 / 接受服务端推导 / 将来那个工具走「建+跑」）。
- **状态**：✅ **已发布**（用户拍板「现在就发」）。落地位置 `agent/tools.py::EXTRACTION_RUN` +
  `_extraction_run`；过完了 §6 那张表。几处**拍板时的口径**，后来者别当成疏漏：
  - `replayable=False` 是**性质推导**（`write_op=="create"` ⇒ 不可重放），不是选的；
  - **默认任务名必须确定性**（`f"智能提取 · {config_id}"`，⛔ 不含时间戳）——
    R5 的指纹里含 `name`，塞时间戳 = 把去重**静默**关掉；
  - `call_mode` **不暴露**且执行期强制 `"async"`（`"sync"` 会让回环自己阻塞）；
  - ⛔ `/mcp` **不暴露** `octoever_extraction_run`（R5 稿 §8 已定）——
    `tests/test_mcp_annotations.py` 的 `_EXPECTED = 13` 保持 13 就是这条的判据。
  - ⚠️ `schedule_type != "once"` = **周期任务**，而 HITL 确认**只在创建那一次**发生
    ⇒ 一次批准可以造出一笔**持续花钱**的循环。用户知情选择保留该参数面。
- ✅ 相邻那条**已修**（本条原写"本批只登记不修"）：`PUT /api/v1/extraction/tasks/{id}`
  现在有字段白名单（`extraction/store.py::PUT_EDITABLE_FIELDS`，未知键路由层 400 点名）。
  🆕 同一形状也补到了**链侧**：`chain/store.py::CHAIN_TASK_EDITABLE_FIELDS` /
  `CHAIN_RESULT_EDITABLE_FIELDS`，用例 `tests/test_chain_put_whitelist.py`。
  ⇒ ⚠️ **本条曾是一处"部分过期"的登记**（写着"未做"而实际已落地）：判据永远是
  **代码里那个函数在不在**，不是本节这句话。

### 4.4 P4 — 写入数据库 —— ⛔ **本稿不设计**

用户把它列进了愿望，但它：
1. **不在 §4.7 的清单里**（那张表只有 P1/P2）；`tools.py:1109` 那条代码注释也只点名了
   `crawl_run` 与 extraction；
2. 与「删不行」**直接冲突** —— 见 §8.3，那是本稿最重要的一节。

⇒ **单独立项**，前置是 §12 那个拍板。本稿只写下必须回答的四个问题（§8.3）。

---

## §5 闸门 A：放宽的完整设计

### 5.1 判据（唯一实现，仍是 `space_toggleable`）

```python
# agent/tools.py —— 今天
def space_toggleable(spec: ToolSpec) -> bool:
    return bool(spec.readonly)

# 本批
def space_toggleable(spec: ToolSpec) -> bool:
    """空间停用表**管得着**吗 —— 即 `build_tools` 的只读闸门自己。"""
    if spec.readonly:
        return True
    # 🆕 写工具：允许集合 **且** 有人工确认，两条都满足才进得来。
    return spec.write_op in WRITE_OPS and spec.needs_approval
```

**为什么要真改这个函数、而不是在 `build_tools` 里绕开它**：`space_toggleable` 是
「门户画得出的 chip」与「`build_tools` 装得上的工具」的**同一条判据**（`:906-911` 的 docstring 原文）。
绕开它 = 两边各写一份 ⇒ 门户上多出一个**点了没有任何作用**的 chip，而用户以为是自己没保存成功。
（这条失效形态本仓已经踩过并记档。）

### 5.2 ⚠️ 连带影响：**门户那组 chip 会第一次出现写工具**

`builtin_tool_catalog()`（门户 `/admin/mcp-ext` 的 `builtin_tools` 键）与 `build_tools` 用的是**同一个函数**
（那是有意的）。判据一放宽 ⇒ **超管门户的内置工具 chip 上会出现第一个可写工具**。

§4.7 已把这个列为**待拍板**，倾向是「**允许停用**（停用是收紧，方向安全），但勾选框**绝不能**替代 HITL
—— 「启用」不等于「已授权这一次调用」」。**本稿照此执行，并请用户在 §12 一并确认。**

⚠️ 还有一个**必须同时放宽**的地方：`builtin_tool_catalog()` 里
`if space_toggleable(s)` 这条筛选（`tools.py:1006`）—— 不改它，写工具会**只装不上、也没 chip**，
那正是 §5.1 要避免的漂移。

### 5.3 🔴 三条用例怎么重写（**语义变了，不是删断言**）

§4.7.1 第 3 条已经定了调子，本稿落成逐条：

| 用例 | 现在的断言 | 本批改成 | ⛔ 不许怎么做 |
|---|---|---|---|
| `test_registry_has_no_write_tools` | 逐名 ban 四个 | **改名 + 换语义**：`test_registry_write_tools_all_pass_the_approval_gate` —— 对**每一个** `readonly=False` 的成员断言 `needs_approval is True` 且 `write_op in WRITE_OPS`；保留一份**仍然 ban 的名单**（`execute_sql` 之类「删 / 任意 SQL」形态） | ⛔ 只把四个名字从 ban 名单里删掉 |
| `test_build_tools_filters_non_readonly` | 非只读一律滤掉 | **拆两半**：① 非只读 **且未准入**（`write_op` 为空或 `needs_approval=False`）⇒ 仍必须被滤掉 ② 非只读**且两条都满足** ⇒ 必须装配 | ⛔ 删掉这条 |
| `test_builtin_tools_are_replayable` | 断言三项全 `readonly/replayable=True`、`needs_approval=False` | **改成按读写分档的不变式**：`readonly=True` ⇒ `replayable=True` 且 `needs_approval=False`；`readonly=False` ⇒ `needs_approval=True`（`replayable` 按 §6 表逐工具核，**不写死**） | ⛔ 把三项断言一起删 |

🔴 三条都必须**先红后绿**（本仓铁律）。**判据**：改完之后往注册表里塞一个
`readonly=False, needs_approval=False` 的工具 ⇒ **必须红**；塞一个
`readonly=False, write_op="delete"`（允许集合外）的 ⇒ **也必须红**。

### 5.4 `write_op` 字段（`agent/registry.py` 新增）

```python
write_op: str = ""     # ""=只读或未声明；"create"/"update"/"delete"/"ddl"…
```

- **取值由我们写死在内置工具的 `ToolSpec` 上**（D5：可信、能当闸门）。
- ⛔ **外部工具不填、也不许填** —— 它们走 D24 那条「`side_effect` 只回显、不做判断」的既有纪律。
- ⛔ **不加 `Literal` 强类型**（本仓既有字段全用裸 `bool`/`str` + docstring 立契约的写法；
  且 §8 那套取值还没拍板，先别把它冻进类型）。

### 5.5 `WRITE_OPS`（允许集合）—— **本稿只放两个**

```python
WRITE_OPS = frozenset({"create", "update"})     # 「增」「改」
```

🔴 **`delete` 不在里面，且本稿不建议将来加** —— 见 §8。⛔ `ddl`（建表/改表）也**不在**。

### 5.6 前端

🟢 **零改动**（沿用 §4.7.1 第 4 条的结论）：工具名与门户 chip 全由注册表推导。
🟡 **唯一缺口**：中文标签会缺（`ChatView.vue::TOOL_LABELS` 缺键**回落裸名**）⇒ 建议补上
`schema_reindex` / `crawl_run` 两个中文名，**并重新构建 dist**（CI 硬闸，需点名提交）。

---

## §6 写工具的通用契约（每个新写工具都要过这张表）

| 字段 | 规则 | `schema_reindex` | `crawl_run` |
|---|---|---|---|
| `readonly` | **必须 `False`**（它就是闸门 A 的入口条件） | `False` | `False` |
| `write_op` | 必须在 `WRITE_OPS` 内 | `"update"` | `"create"` |
| `needs_approval` | 🔴 **写工具恒 `True`** —— 这是 §4.7 的硬要求，也是它进得来的**通行证** | `True` | `True` |
| `replayable` | **判据 = 幂等性**（D3）。🔴 标错 = 静默双写 | `True`（幂等） | **`False`**（非幂等） |
| `side_effect` | 内置工具**留空 `""`**（那是外部工具的字段） | `""` | `""` |
| handler | 一次 `fetch_json(ctx, method, path, tool=…, params=…)`；**空串整个字段不发** | `POST /api/v1/schema/index` | `POST /api/v1/crawl/sources/{id}/run` |
| `description` | **发现面**：写清"什么时候该用我" + **三条必写**：① 写操作的性质与不可逆点 ② 403/409/429 分别意味着什么、**要不要重试** ③ 需要什么角色 | 见下 | 见下 |
| `TOOL_TIMEOUT_SETTING` | **逐工具一条**，漏了会**静默落 30s KB 档** | 单配一档 | 沿用回环档 |
| `MODULE_BUILTINS`（测试侧） | 归属模块 | `nl2sql` | `crawl` |
| 超级管理员 | 走同一套闸门，**不豁免** | 同左 | 同左 |

**description 的三条必写**（照 `mcp/server.py` 那两条的写法，它们写得很准，可直译）：
- `crawl_run`：「⚠️ 会真实访问第三方站点并消耗当日采集配额，**配额不可撤销**」·
  「同一采集源已有任务在跑时返回 **409，此时不要重试**」·「需要 **editor 及以上**角色；模块未开通返回 403」。
- `schema_reindex`：「索引是**从数据源重新算出来的派生数据**：不改业务数据、**不删任何东西**，
  重复调用终态相同」。

🔴 **绝不在 description 里写租户内容**（不许出现真实库名/表名）—— `mcp/server.py` 纪律 3 原文。

---

## §7 🔴 三条会**静默出事**的边界

### 7.1 `needs_approval` 在**降级路径**上整个不生效

`agent/registry.py:106-130` 原文：它**只在「有任务行」时生效**（`controllable` = `task_id` 非空且 `store` 在）。
唯一的例外是 `runner.start_task` 的**降级路径**：任务行建不出来时（缺表 / DB 抖）按老路径跑完，
`task_id=""` ⇒ **这条闸门整个不生效，标 `True` 等于没标**。

⇒ **这是一条有意的降级**（没有任务行就没有"等谁点头、决定记在哪"），
但**拿它当安全边界的人必须知道有这个边界**。本批的缓解：§9 如实登记，**不假装它不存在**。

### 7.2 `replayable` 标错 = **双写**，且模型看到的是"成功"

见 D3。**本批每个写工具的 `replayable` 取值必须逐工具在 §6 表里显式写下来**，
⛔ 不许"按 read/write 一刀切"。

### 7.3 回环令牌的角色 vs 端点的角色闸门

回环令牌带的是**提问者本人的角色**（阶段 2 的 `role` **查库现取**）⇒ viewer 让 agent 跑采集，
拿到的是端点的 **403**。⇒ 见 §6「description 三条必写」②，**必须把 403 的原因写进 description**，
否则模型会把「你的角色不够」说成「平台故障」，而用户会来报 bug。

---

## §8 闸门 B：「删不行」的实现形态 —— ✅ **已落地**（2026-09-25，见 §15）

### 8.1 为什么必须落在这一层

`sql_query` 是**任意 SQL 通道**：只要执行层放开，"删"就**绕开全部工具闸门**从 SQL 进来。
闸门 A 能做的只是"模型看不见某个工具"，**它挡不住一条 SQL 文本**。

### 8.2 建议改法：**扩白名单，不动黑名单**

```python
# db/executor.py:148 —— 写稿当天（历史快照）
_DML_TYPES = {"Insert", "Update", "Delete", "Alter", "Create"}

# ✅ 实际落地：**再加一个**集合，而不是把 _DML_TYPES 拆了 —— 两者用途不同（见 §15.1）
_DML_TYPES = {"Insert", "Update", "Delete", "Alter", "Create"}  # 检测用（is_dml）
_WRITE_OK  = {"Insert", "Update"}                                # 放行用（validate）
# Delete / Drop / Truncate / Alter / Create / Replace / Merge 永不进入 _WRITE_OK
```

```python
# db/executor.py:210-211 —— 写稿当天（历史快照，**成对**挪整套）
forbidden_set -= self._DML_TYPES
allowed_set   |= self._DML_TYPES

# ✅ 实际落地：仍然成对，但**只对 `_WRITE_OK` 成对**
if allow_dml:
    forbidden_set -= self._WRITE_OK      # ⚠️ 这一行**不能省**
    allowed_set   |= self._WRITE_OK
```

🔴🔴 **本稿原先给的那版是错的，照抄会把 INSERT/UPDATE 一起杀掉。** 原文写的是
「建议：只加白的」+「⛔ 绝不写 `forbidden_set -= _WRITE_OK`」。**实测证明这一版什么也放不进去**：

| | `Insert` | `Update` | `Delete` | `Alter` | `Create` |
|---|---|---|---|---|---|
| 今天（成对挪整套 `_DML_TYPES`） | ✅ | ✅ | ✅ | ✅ | ✅ |
| 本稿字面（只加白的） | ⛔ | ⛔ | ⛔ | ⛔ | ⛔ |
| ✅ 实际落地（只对 `_WRITE_OK` 成对） | ✅ | ✅ | ⛔ | ⛔ | ⛔ |

**根因**：`Insert` / `Update` **同时也在这张黑名单里**（`executor.py:43-47`），
而 `validate()` 的**黑名单检查排在白名单之前**（`executor.py:222-228`）
⇒ 只要不从黑名单里减掉它们，**黑名单先把增改拒了**，白名单加不加都没机会说话。
⇒ 「成对」不是"最脆的地方"，是这个结构**必需的**；真正该改的是**成对挪的是哪个集合**。

**为什么仍然坚持只减 `_WRITE_OK`**：`Delete` / `Alter` / `Create` **刻意不从黑名单里减**
⇒ 黑白两道同时挡住。旧写法「成对挪整套 `_DML_TYPES`」的问题是：它把"允许什么"和"拒绝什么"
绑在**同一个集合**上，改一边必然改另一边 —— 这才是最脆的地方。

### 8.3 🔴🔴 三个后果，**两个必须用户拍板**

1. **会拿掉一条既有能力。** `POST /api/v1/approval/execute`（`routes_approval.py:42`/`:46`，
   门 = `admin`/`super_admin`）**今天就是 `allow_dml=True`** ⇒ 收紧 `_DML_TYPES` 会**同时**让
   「超管批准后能跑 `DELETE` / `ALTER` / `CREATE`」这条**既有功能**消失。
   ⇒ **两条路用同一套口径、还是分开？** 我建议**一起收紧**（否则同一个平台两套规则，
   而用户眼里是同一个"管理员"概念）。**但这是产品决定。**

   ✅ **2026-09-25 用户拍板：一起收紧**（接受「审批通道不再能跑 DELETE/ALTER/CREATE」这条
   既有能力消失）。落地见 **§15**；⚠️ 连带把**提交入口**也一起收了（§15.2）——
   否则队列里会攒「批不动的僵尸条目」。
2. **「写入数据库」与「删不行」直接冲突。** 一旦允许模型生成写 SQL，`DELETE` 就是**一条语句**的事，
   ⛔ 不是"少给一个工具"能挡的。⇒ 两个愿望**不能同时全要**，除非接受"只在 SQL 解析层硬挡删"。
   ⇒ **建议**：写 SQL 这条路，**先只做 `INSERT` / `UPDATE`**；如果将来一定要放开任意写，
   那"删不行"这条口径必须**作废**，而不是靠解析器打补丁。
3. **若真要做写 SQL，必须先答四个问题**（本稿只列，不设计）：
   ① **写的是谁的库**（业务库 = 甲方生产数据，不是平台的库）；
   ② **谁有资格写**（角色 / 空间 / 是否要超管）；
   ③ **模型生成的写语句怎么审**（HITL 只解决"发之前问一句"，不解决"这句话对不对"）；
   ④ **误写怎么回滚**（业务库有没有备份点？`api/routes_approval.py` 那条审批通道有没有回滚语义？）。

---

## §9 本设计**没有**消除的风险（如实写进评审）

1. 🔴 **`needs_approval` 在降级路径上不生效**（§7.1）—— 本批**不修**，只登记。
2. 🔴 **「写工具能被停用」不等于「写工具被授权」**（§5.2）—— 门户那个勾选框是**运营裁剪**，
   不是授权。这个区别**没有任何程序化闸门**，靠文案。
3. **回环的自我依赖**（承 §10.1 of 那份稿）：后台任务调自己的 REST，单副本 + 线程池打满存在
   **自我阻塞**的理论路径。**没有实测过。** 写工具会让它更常发生（写端点通常更慢）。
4. **`crawl_run` 的不可逆配额**（§4.2）—— HITL 让用户**知情**，但**不减少**消耗。
   一个被批准的点错，配额就没了。
5. **工具变多之后模型选不准**（承 §10.4）：现在是 9 个，本批后 11 个，其中**两个是写操作**。
   选错的后果从"答得不好"变成"**做了事**"。⚠️ 没有任何自动化判据，只能人工冒烟。
6. **`test_registry_has_no_write_tools` 那份逐名 ban 名单被改写之后**，
   「四个名字」这道**很硬的**护栏就只剩「不变式」了。这是**合法的代价**（不变式覆盖面更广），
   但要承认：**判据从"点名"变成了"性质"**，性质判据的失效形态是**漏掉一个没想过的性质**。
7. **闸门 B 若按 §8.2 改，`_WRITE_OK` 的成员资格就成了全平台唯一的"能写什么"清单** ——
   而它有**两个消费方在别的模块**（`api/routes_approval.py` 那条审批通道）。
   ⇒ 改它等于**同时改 NL2SQL 那条既有路径**，这一点必须写进 §8.3 那个拍板里。

---

## §10 施工顺序（每步可回退）

| # | 动作 | 之后 pytest | 前置 | 状态 |
|---|---|---|---|---|
| 0 | 基线：`test_agent_*` / `test_mcp_ext_*` / `test_module_routes_coverage` | 全绿 | — | ✅ 全绿 |
| 1 | `registry.py` 加 `write_op` 字段（**默认 `""`**）+ `tools.py` 加 `WRITE_OPS` | 全绿（**此时无人读它**） | — | ✅ |
| 2 | 三条反写工具用例**先重写**（§5.3）⇒ 此时仍全绿（注册表还没写工具） | 全绿 | — | ✅ 实际改了 **5 处**，见 §14.2 |
| 3 | `space_toggleable` 放宽（§5.1）+ `builtin_tool_catalog` 同一处 | 全绿 | 1、2 | ✅ 两者本来**就共用**这一个函数，未新增第二处 |
| 4 | **P1 `schema_reindex`**（照 §4.7.1 四条 + §4.1 两条补充） | 新用例先红后绿 | 3 + **迁移已跑** | ✅ 18/18 变异红，见 §14.4 |
| 5 | 人工冒烟（§11.4）① | — | 用户重启 :8000 | ⏳ **等用户** |
| 6 | **P2 `crawl_run`**（照 §4.2） | 新用例先红后绿 | 5 | ✅ **已施工**（另立批次，见 [`agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md) §14）；15/15 变异红。⚠️ 那份推翻本 §4.2 的**两处**判断：「可直译」是**错的**（它 §2.3）、`_NEXT_STEP` 那句**要管**（它 D6） |
| 7 | 人工冒烟 ② | — | **用户重启 :8000** + 🔴 **`alembic upgrade head`** | ⏳ 等用户 |
| 8 | 设计文档收口 + 更新 `docs/archive/agent-tools-design.md` §11 的「另立批次」那一行 | — | 4–7 | ✅ 本 §14 即此项；P2 完工后两份状态行**又各同步过一次** |
| 9 | **P3 `extraction_run`** | — | 🔴 **R5 修好**（另立项） | ⏸ |
| 10 | **P4 写 SQL** | — | 🔴 §8.3 三个后果拍板 | ⏸ |

✅ **每步都能单独回退**（1–3 是纯机制、4/6 各是一个工具，互不依赖）。

⚠️ **步 4 的「迁移已跑」这一前置实际不成立** —— 见 §14.1：HITL 的表在这批代码里**今天是死的**，
但施工与验证**全都不依赖它**（用例不落库、纯内存断言），所以没有恢复成阻塞。**步 5 破功的时候先查这条。**

---

## §11 验证

命令：`PYTHONPATH=src .venv/bin/python -m pytest <file> -q --no-cov`（**`--no-cov` 必须**）。

### 11.1 头条：**不变式先红后绿**（本仓铁律：没红的用例是空用例）

逐条变异，**每条都必须变红**：

| # | 变异 | 期望红 |
|---|---|---|
| 1 | 往注册表塞 `readonly=False, needs_approval=False` 的工具 | 「通行证 = `needs_approval`」那条 |
| 2 | 往注册表塞 `readonly=False, write_op="delete"` | 「必须在 `WRITE_OPS` 内」那条 |
| 3 | `space_toggleable` 改回 `return bool(spec.readonly)` | 装配层那条（写工具装不上） |
| 4 | `space_toggleable` 改成 `return True` | chip 名单那条（装上了却没 chip） |
| 5 | `schema_reindex` 的 `replayable` 改成 `False`（或 `crawl_run` 的改成 `True`） | §6 表逐工具核对那条 |
| 6 | `crawl_run` 的 `needs_approval` 改成 `False` | 通行证那条 |
| 7 | `crawl_run` 的 handler 把 `fetch_limit=0` 发出去 | 「0 = 未指定」那条 |
| 8 | 写工具的 description 带一个真实库名 | 「不含租户内容」那条 |

⚠️ 变异**本身必须先合法**（本仓踩过：插在 400 路径执行不到的位置 ⇒ 它什么都没测）。

### 11.2 HITL 接线（本批的真价值）

- `crawl_run` 被调用 ⇒ 任务转 `waiting_human` + `agent_task_decisions` 有 `pending` 行 +
  该步是 `STEP_AWAITING`；**批准前那个端点一次都没被调到** —— 照 `tests/test_agent_loopback.py:68-92`
  的既有写法：`monkeypatch.setattr(loopback.httpx, "AsyncClient", …)` 换上一个**把请求记进 `calls`**
  的假客户端 ⇒ 断言 `calls == []`。（⚠️ 本仓不用 `respx`，别引新依赖。）
- 批准 ⇒ 端点被调 **1 次**；拒绝 ⇒ 端点**0 次**，且模型收到的文本含「被拒绝、别重试」。
- 🔴 **`replayable=False` 的工具在中断恢复后不重放**（这条就是 D3 那个双写闸门）。

### 11.3 定向回归

`test_agent_*`（全部）· `test_agent_control.py` · `test_mcp_ext_*`（全部）·
`test_module_routes_coverage.py` · `test_mcp_import_boundary.py`。
⚠️ **既有红（非本批）**：`test_model_pool.py` 与 `test_extraction_hardening` **同跑必红**。

### 11.4 人工冒烟（用户重启 :8000 后）

① 问「表结构变了，重建一下索引」⇒ 应出现**待决卡片**（不是直接执行）⇒ 批准 ⇒ 回「重建完成」；
② 问「帮我跑一轮 XX 采集源」⇒ 待决卡片 ⇒ 批准 ⇒ 回 run_id；**再问一次同一个源**（趁在跑）
⇒ 应回 409 且**不重试**、改用查进度；
③ 用 **viewer** 账号问 ② ⇒ 应回「你的角色不够」而**不是**"平台故障"（验 §7.3）；
④ 超管门户的「内置工具」chip 里**应出现**写工具，且**能停用**（验 §5.2）；
⑤ 停用 `crawl_run` ⇒ 对话里模型看不见它（验闸门 A 与停用表同源）。

---

## §12 待用户拍板

| # | 事项 | 我的建议 | 状态 | 不批的后果 |
|---|---|---|---|---|
| 1 | **门户 chip 是否允许停用写工具**（§5.2） | **允许**（停用是收紧，方向安全） | ✅ **已按建议落地**（`space_toggleable` 一处判据，自动生效） | 超管无法在不改模块的情况下拦住某个写工具 |
| 2 | **`WRITE_OPS` 是否只放 `create`/`update`**（§5.5） | **只放这两个** | ✅ **已按建议落地**（§14.4 有两道用例钉住） | 放 `delete`/`ddl` ⇒ 与用户口径直接矛盾 |
| 3 | 🔴 **闸门 B 两条路是否一起收紧**（§8.3） | **一起收紧**（同一平台一套口径） | ✅ **已按建议落地**（2026-09-25）—— 见 **§15**；`allow_dml=True` 现在**只放增改**，审批通道也不再能跑 DELETE/ALTER/CREATE | 两边口径不同 ⇒ 用户眼里的"管理员"有两套规则 |
| 4 | **`crawl_run` 是否现在做**（§13 那次判「缓」的理由已消失） | **做**（P1 之后） | ✅ **已施工**：方案见 [`agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md)，用户 2026-09-25 采纳其 §11 五条（4 除外），施工记录在该文件 **§14** | 维持现状：一句话触发采集仍然做不到 |
| 5 | **P3 提取是否先修 R5**（§4.3） | **先修 R5 再谈工具** | ✅ **2026-09-25 拍板：先修 R5**（`extraction_run` 工具仍未开工） | 直接上 = N 倍 LLM token |
| 6 | **写 SQL 要不要做**（§8.3 第 3 条四问） | **暂不做** | ✅ **2026-09-25 拍板：维持「暂不做」**（四问未答，本批也未开工） | — |
| 🆕 8 | **`/api/v1/admin/backup` / `/restore` 是否收超管门** | **收**（`admin/routes.py` 的 `backup_data` / `restore_data` 都挂 `_require_admin`，而它们整份读写 `data/default` ⇒ 数据面越权） | ✅ **2026-09-26 已按建议收门**（两个 handler 都换成 `_require_super_admin`，门户两个按钮同步挂 `v-if="isSA"`）—— 施工记录见 **§16**。⚠️ 原措辞「**含真实凭据**」**不准确**，实情见 §16.1 ① | 普通 admin 能整份导出/覆盖 `default` 空间的 JSON 状态，并触发一次**全局**清缓存 |
| 🆕 9 | **Skill 级配额的归属维度** | **先定维度再做**（不定就先做全局配额 = 同一件事做两遍） | ⏸ **2026-09-25 未开工**（用户本轮未选）；**2026-09-27 复核仍未开工** —— 全仓只有 `crawl_quota_*` / `mcp_ext_quota_*` 两套配额，无 skill 级配额实现 | 维度后补 ⇒ 配额记账要重做一遍 |
| 🆕 7 | **幂等的写工具要不要也强制人工确认**（§14.3 发现一） | 本批**保持 `True`**（闸门结构要求），但要改确认文案 | ✅ **按建议落地**（两半都落了）：①**弹**——`needs_approval` 一律 `True` 不动；②**文案分两档**——`TaskCard` 按 `replayable` 说「可以重放」/「不可撤销」，施工记录见 [`agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md) **§11.3 + §14.2**。⚠️ ①面 `mcp/server.py:119` 对同一能力**刻意不弹**，这个**两边口径相反**的事实**仍然成立**（本仓有意为之的两个受众，不是遗漏）——若要统一，那是另一条待办 | — |

---

## §13 本批**不做**（诚实清单）

- ⛔ **不为「删」开任何档位**（连超管也没有，见 §1.2 / §8）
- ⛔ **不设计写 SQL**（§4.4 / §8.3）
- ⛔ **不修 R5**（提取提交端点的幂等，**单独立项**）
- ⛔ **不修 `needs_approval` 的降级路径**（§7.1，只登记）
- ⛔ **不动 ①面**（`/mcp` 13 个工具）与 **③面**（外部能力包）
- ⛔ **不改 `readonly` 字段的语义**（D4 用 `write_op` 正交解决）
- ⛔ **不加新的 DB 表 / 迁移**（HITL 的表已经在了）
- ⛔ **不做「回滚」**（写工具的回滚语义 = 各自端点的既有语义，本批不新增）

---

## §14 施工记录（P1，2026-09-25）

### 14.1 落地了什么

| 文件 | 改动 | 说明 |
|---|---|---|
| `agent/registry.py` | `ToolSpec` 加 `write_op: str = ""` | 末位字段 + 属性 docstring；**与外部能力包的 `side_effect` 无关**（D24：形式像、地位相反） |
| `agent/tools.py` | `WRITE_OPS = frozenset({"create", "update"})` | `delete` / `ddl` **刻意不在**；§14.4 有两道用例钉它 |
| `agent/tools.py` | `space_toggleable` 放宽 | `readonly or (needs_approval and write_op in WRITE_OPS)` |
| `agent/tools.py` | 新 handler `_schema_reindex` + `SCHEMA_REINDEX` 规格 + 进 `TOOL_REGISTRY` + `build_tools` 的 nl2sql 分支 | |
| `agent/tools.py` | `TOOL_TIMEOUT_SETTING["schema_reindex"]` | 外层 150s |
| `agent/loopback.py` | `_INNER_TIMEOUT_SETTING` + `inner_timeout(tool)`，`fetch_json` 改用它 | 内层 120s |
| `config.py` | `agent_tool_schema_index_timeout=120.0` / `agent_tool_schema_index_outer_timeout=150.0` | 见 §14.3 发现一 |
| `frontend-agent/src/lib/tool-labels.js` | `schema_reindex: '重建表索引'` | |
| `frontend-agent/src/views/ToolsView.vue` | 新增第四态「写操作」 | 🔴 **修的是一个真缺陷**，见 §14.3 发现三 |
| `frontend-agent/src/components/AgentConfigPanel.vue` | 只改注释（那段「今天永远亮着」的预言已作废） | 逻辑零改动 |
| `src/octoever/static/agent-dist/` | 重建：`index.YdGGjWc8.js` | 内容哈希换名，`index.html` 同步 |

**实测数字**：定向集 **193 passed**（§11.3 那六个文件）；广域 agent/mcp 回归 **900 passed**。
⚠️ 后者里 `test_model_pool.py` 与 `test_extraction_hardening` 那条**既有红**未触发（没同跑）。

### 14.2 用例改写：实际改了 **5 处**（§5.3 只列了 3 条）

比设计稿多出来两处，**是因为跑了一次广域回归才发现的**（不是设计稿数错了）：

| 原用例 | 改成 | 为什么 |
|---|---|---|
| `test_registry_has_no_write_tools` | `test_registry_write_tools_all_pass_the_approval_gate` + `_NEVER_ASSEMBLED` 哨兵 | 原用例断的是「注册表里没有写工具」，而那句现在**恒假**；换成"每一个写工具都必须两把钥匙齐全"，并把「任意 SQL / 删 / DDL」的名字形式收成一张**禁止表**（触发它就强制回头重读 §12） |
| `test_build_tools_filters_non_readonly` | 参数化 `test_build_tools_gate_needs_both_keys`（4 例） | 4 例分别钉：①只读⇒装配 ②写但无 `write_op`⇒不装配 ③`write_op="delete"`⇒不装配 ④**两把钥匙齐全⇒必须装配**（④是新的，原用例没有"必须装上"这一面） |
| `test_builtin_tools_are_replayable` | `test_builtin_tools_declare_repeatability_explicitly` | 逐条**显式**断言，而不是靠 `all()` 兜 |
| `test_agent_api.py` 里 `all(t["readonly"])` | `[t["name"] for t in … if not t["readonly"]] == ["schema_reindex"]` | 原断言是"全部只读"，恒假；换成**点名清单**（多一个写工具就得改这一行，改的时候必须想一次） |
| `test_configurable_excludes_write_tools` | `test_configurable_includes_only_tools_that_can_be_assembled` | 三条子断言：无钥匙的写工具**不进**、`write_op="delete"` **不进**、有钥匙的写工具**进**，且 `readonly` 如实回吐 |

⛔ **一条断言都没删** —— 每一条都是语义变了所以重写（本仓铁律）。另有 `MODULE_BUILTINS` 夹具、`_BUILTIN` 名单、计数 9/8/10 等**同一批的连带修改**。

### 14.3 四条新发现（施工中冒出来的，设计稿没预见）

**发现一：内层超时必须单配一档，而原稿只提了外层。**
`/api/v1/schema/index` 是**同步阻塞**的（每张表 embed 一遍再 upsert），默认 30s 内层读超时在大库上**必然先到**，
而先到的那一方决定模型看到哪句话 —— 内层先到 ⇒ 模型看到「平台内部接口调用失败（网络或超时）」，
**而服务端其实还在正常跑**（一个把"慢"报成"坏"的假故障，还会诱发模型换个说法重试）。
⇒ 新增 `agent_tool_schema_index_timeout=120s`（内）/ `agent_tool_schema_index_outer_timeout=150s`（外），
仍严格小于 `agent_total_timeout=240`，保住「外层 > 内层」那条不变式。
🔴 内层档与 `agent_tool_schema_timeout`（60s，`schema_describe` 用的）**同名不同物**，`config.py` 里已写清；
失败模式很阴 —— **大库第一次重建必失败、小库永远全绿**。
⇒ `inner_timeout()` 抽成唯一实现，用例必须调它（自己写死 30s 去比外层的用例，在新工具上是**空用例**）。

**发现二：`MCP` 侧对同一个能力**刻意**不弹确认，两边口径今天是反的。**
`mcp/server.py:119` 明文：不给 `schema_reindex` 挂确认，理由是「它非破坏且幂等，加上只会训练用户『闭眼点确认』」。
而 agent 侧 `needs_approval=True` 是**闸门结构的硬要求**（`space_toggleable` 的两把钥匙之一，去掉就等于不许装配）。
⇒ 同一个能力，①面不弹、②面弹。本批**保持 `True`**（不给闸门开后门），但确认卡片上的文案是**无条件**的
「不可撤销」—— 对幂等工具是**假描述**。⇒ §12 第 7 条等拍板（两条路：改文案，或让闸门认幂等）。

**发现三：`ToolsView.vue` 会把新工具标成「未声明只读性」—— 已修。**
`side_effect` 是**外部能力包**的字段，内置工具恒为空串 ⇒ 原回退分支 `t.readonly ? 只读 : unknown`
把 `readonly=false` 的内置写工具直接落到 `unknown`，在「可用能力」屏上显示成一个**看起来像平台配错了**的标记。
⇒ 加第四态 `builtin_write = {label:'写操作'}` 与一行说明（点它会发生什么）。**这是本批引入的真缺陷，不是既有 bug。**

**发现四：`AgentConfigPanel.vue` 那段「今天永远亮着」的预言兑现了。**
上一版注释写着「能进这一栏的工具必然只读 ⇒ 高危标永远画不出来」。
本批**前端一字未改**，那个橙标就自己亮了（判据在后端）。⇒ 注释改写为记录这次兑现，
并写明 🔴 **那一栏的勾选框绝不能替代 HITL 批准**（一个是"能不能被 agent 用"，一个是"这次要不要放行"）。

### 14.4 变异验证：**18/18 全红**

脚本 `/tmp/write_tools_mutate.py`（18 条，覆盖 `tools.py` / `loopback.py` / `config.py` / `routes_agent.py`），
全部落到 §5.1 / §5.5 / §14.3 的判据上，其中：

- `space_toggleable` 改回 `return bool(spec.readonly)` ⇒ 装配用例红
- `space_toggleable` 改成 `return True` ⇒ chip 名单用例红
- `WRITE_OPS` 里加 `"delete"` ⇒ 红
- `_schema_reindex` 的 0 张表当成功报 ⇒ 红（🔴 这条**我第一版的断言是空的**：`"重建完成" not in out or "0" in out`
  会被"0 张表也报成功"的变异蒙混过去，因为它同时含 `"0"`。**在跑之前**改成按分支逐句点名断言）
- `fetch_json` 改回硬编码 `settings.agent_tool_loopback_timeout` ⇒ 内层档用例红
- 内层/外层数字对调 ⇒ 不变式用例红

✅ 5 个文件从 `/tmp` 备份**逐字节 `cmp` 校验还原**（⛔ 全程没用过 `git checkout`）。

### 14.5 本批**没做**（与 §12 一一对应）

> ⚠️ 下面是**本批（P1）收工当天**的清单 —— **是历史快照，不是待办表**。
> 原先标 ⏸ 的三行里**两行**已被后续批次结案（闸门 B → §15；提交/推送 → P2 那批的提交），
> 第三行（人工冒烟）**只剩"人工点一次"这个动作本身**。2026-09-26 复核时它们仍写着 ⏸、
> 与 §15/§16 自相矛盾 ⇒ **部分过期比全过期更险**，已逐行就地订正。

- ✅ ~~📐 **P2 `crawl_run`**~~ —— **2026-09-25 施工完成**（用户拍板「做，先出设计方案」→
  「按你的建议改一版」）：方案与施工记录见
  [`agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md)（它 §14）。
  🔴 那份核代码时推翻本稿两处判断，见它 §2.3 / D6。
- ✅ ~~**闸门 B 收紧**（§8）~~ —— **2026-09-25 施工完成**（`2812f53` = v0.121.0，
  `git merge-base --is-ancestor 2812f53 origin/main` 通过 ⇒ 已推远端）：施工记录见 **§15**。
  本行原先写「一行未改」，在 §15 落地后**已过期**。
- ✅ **「不可撤销」文案 / 幂等写工具要不要弹确认**（§12 第 7 条）—— 由 P2 一并结案：
  `needs_approval` 保持 `True`（闸门结构要求），文案按 `replayable` **分两档**
  （`TaskCard.vue`，见那份 §11.3）。⚠️ ①面**刻意不弹**这一事实仍在。
- ⏸ **人工冒烟**（步 5）—— 前半条**已满足**：`:8000` 已于 **2026-09-26 10:43** 重启
  （PID 48653，晚于 `src/octoever/**` 全部 `.py` 的 mtime）⇒ HITL 接线**已生效**。
  🔴 但「**`alembic upgrade head` 不跑的话 HITL 整条路径是死的**」这句**本身是错的，已更正**
  （2026-09-26 复核）：`models/base.py:222-223` 的 `ensure_agent_task_tables(engine)` 在
  `init_meta_db()` 里**无条件**执行（在 `if not alembic_managed:` **之外**），而 `main.py:86`
  启动即调 `init_meta_db()` ⇒ 三张 `agent_task_*` 表 + 心跳列 + 两列 + 索引**都由兜底补齐**，
  迁移只影响 `alembic_version` 是否诚实，不是"HITL 是死的"。本行原引用 `loop.py:1082`
  的 `controllable = bool(task_id and store is not None)` 说的是另一件事（内存任务行），与迁移无关。
  ⇒ 现在真正欠的只剩「**人工在界面上点一次**」本身（⚠️ 是否点过**无记录可查**）。
- ✅ 记忆已更新（`agent-write-tools-gate-and-p1`）
- ✅ ~~**提交 / 推送**（**均未做**）~~ —— **提交早已完成、且已推远端**：本批所在提交为
  `70c171b`（= v0.120.0），`git merge-base --is-ancestor 70c171b origin/main` 通过。
  本行原先写「均未做」**已过期**。⚠️ 规矩不变：**将来的推送仍要用户明确点名**（点名推 tag，
  ⛔ 不用 `--tags`/`--force`）；未推送时以 `git rev-list --count origin/main..main` 现查。

---

## §15 施工记录（闸门 B「一起收紧」，2026-09-25）

拍板：用户 2026-09-25 采纳 §12 第 3 条的**一起收紧**，并明确接受代价
「超管批准后能跑 `DELETE`/`ALTER`/`CREATE`」这条**既有能力消失**。

### 15.1 ✅ 落地形态：**加一个集合**，不是把 `_DML_TYPES` 拆了

`_DML_TYPES` **不能**动 —— 它还被 `is_dml()` 用着（`executor.py:167`/`:173`），
而 `is_dml` 是 `execute()` 用来把「没走审批的写」劝去审批的那条腿
（`executor.py:314` ⇒ `DML_REQUIRES_APPROVAL`）。缩窄它会让 `DELETE` 的报错退化成
「不允许的 SQL 语句类型」——**用户就找不到该走哪条路了**。⇒ 新增一个**用途不同**的集合：

```python
_DML_TYPES = {"Insert", "Update", "Delete", "Alter", "Create"}  # 检测用（is_dml，刻意保持宽）
_WRITE_OK  = {"Insert", "Update"}                                # 放行用（validate，只有增改）
```

这与 **§3.5 那条告诫逐字一致**（「判据必须走 `validate()` 那套，不能走 `is_dml`」）——
本批的提交入口就是照这条写的（§15.2）。

### 15.2 🔴 连带改：提交入口的准入（**不改就会攒僵尸条目**）

`POST /api/v1/dml/submit` 原先只用 `is_dml` 把关（`routes_approval.py:100-101`），
消息写的是「仅支持提交 INSERT/UPDATE/DELETE 操作」——它**放 DELETE 进队列**。
收紧 execute 之后，这类条目**批到天荒地老也执行不了**（`/{id}/approve` 走同一个 `validate`，
失败时**刻意不改状态** ⇒ 可无限重试、永远失败）。

⇒ 提交入口改用**执行时那一套判据**（`validate(allow_dml=True)`），入口即拒。

⚠️ **已经躺在队列里的历史 DELETE 条目**：有出口（`POST /{entry_id}/reject` 还在），
**不是死局**，但需要人工去拒一下。

### 15.3 🔴 本稿 §8.2 给出的**原生建议是错的**（照抄会杀掉增改）

原文写「建议：只加白的」+「⛔ 绝不写 `forbidden_set -= _WRITE_OK`」。**实测（集合演算 +
真跑 `validate`）证明这一版一个写类型都放不进去**：

| | `Insert` | `Update` | `Delete` | `Alter` | `Create` |
|---|---|---|---|---|---|
| 改动前（成对挪整套 `_DML_TYPES`） | ✅ | ✅ | ✅ | ✅ | ✅ |
| **§8.2 字面（只加白的）** | ⛔ | ⛔ | ⛔ | ⛔ | ⛔ |
| ✅ 实际落地（只对 `_WRITE_OK` 成对） | ✅ | ✅ | ⛔ | ⛔ | ⛔ |

**根因**：`Insert`/`Update` **同时在黑名单里**（`_FORBIDDEN_STATEMENT_TYPES`），
而 `validate()` 的**黑名单检查排在白名单之前** ⇒ 不减黑名单，黑名单先把增改拒了。
⚠️ 这个错误**在改动前不容易看出来**：`allow_dml=False` 时 `Insert` 被拒的理由正是
「禁止的 SQL 操作: Insert」（黑名单那一条），而它照样在 `allowed_set` 里 —— 两个集合
重叠这件事，只有把 `allow_dml=True` 那一支单独跑一遍才会显形。

⇒ 结论修正为：**「成对」不是"最脆的地方"，是这套结构必需的**；该改的是**成对挪哪个集合**。
旧写法真正脆的地方是：它把"允许什么"与"拒绝什么"绑在**同一个集合**上。

### 15.4 变异验证：**7/7 全红**（两个文件各一批）

`executor.py`（`/tmp` 驱动脚本，`red = "failed" in out and "no tests ran" not in out` —— ⛔ 不用 returncode）：

| 变异 | 变红的用例 |
|---|---|
| M1 退回旧写法（成对挪整套） | 3 条（DELETE/ALTER/CREATE 三条参数化） |
| M2 **§8.2 字面**（只加白的） | 2 条（`test_insert_allowed` / `test_update_allowed`） |
| M3 往 `_WRITE_OK` 里塞 `Delete` | 2 条（含结构护栏那条） |
| M4 去掉 `if allow_dml:` 条件 | 2 条（未审批也该拒的增改） |
| M5 缩窄检测集合 `_DML_TYPES` | 5 条（3 条 `is_dml` + 集合关系 + `DML_REQUIRES_APPROVAL`） |

`routes_approval.py`：M6 退回旧口径 ⇒ 3 条红；M7 判据取反 ⇒ 5 条红。
两次跑完都 `cmp` 逐字节校验还原（⛔ 未用 `git checkout`）。

**M5 是本批最有价值的一条**：它证明「别碰检测集合」这个决定**有用例兜着**，
不是一句注释里的自觉。

### 15.5 回归

`test_executor.py` · `test_executor_dml.py` · `test_approval.py` · `test_asof.py` ·
`test_routes.py` · `test_utils.py` · `test_pipeline_record_flag.py` · `test_agent_control.py`
⇒ **148 passed, 2 skipped**；`test_api.py` · `test_integration.py` · `test_execute_curated.py`
⇒ **103 passed**。

⚠️ 顺带核过：`tests/test_approval.py:33` 有一处 `store.submit("q", "DELETE FROM users", ...)`
—— 那是**存储层**用例（`ApprovalStore` 不做 SQL 校验，拒/批是路由层的事），**不受影响**，
本批未改它。

### 15.6 本批**没做**

- ⛔ 没删 `_build_dml_preview` 的 DELETE 那一支（`_rewrite_to_count` 仍能处理 DELETE）——
  只加了一条 ⚠️ 说明它**已不可达**，保留是为了「删不行」若将来翻案时预览能力还在原处
- ⛔ 没动黑名单（`_FORBIDDEN_STATEMENT_TYPES` 逐字未改）
- ⛔ 没改 `is_dml` / `_DML_TYPES`（§15.1 的理由）
- ⏸ **没清理历史队列里已存在的 DELETE 条目**（出口是既有的 `/{id}/reject`，见 §15.2）
- ⏸ §12 第 8/9 条在**本批（2026-09-25）**用户未选。⚠️ **这条是「当时的状态」，别当现值读** ——
  **2026-09-27 复核**：第 8 条（backup 收超管门）**已于 2026-09-26 落地**（见 **§16**；§12 表里已标 ✅）；
  第 9 条（Skill 级配额的归属维度）**仍未开工** —— 现查全仓只有 `crawl_quota_*` 与 `mcp_ext_quota_*`
  两套配额，**没有任何 skill 级配额实现**。

### 15.7 部署

🔴 有 `.py` 改动 ⇒ **请用户重启 :8000**（无 `--reload`，**绝不自己杀**）。本批**零迁移**。
⚠️ **用户可感知的行为变化**：管理员在 `/approval` 屏提交/直接执行 `DELETE`/`ALTER`/`CREATE`
现在会被拒（400）。这是拍板时**明确接受**的代价，不是回归。

---

## §16 施工记录（备份/恢复收门，2026-09-26）

对应 §12 第 8 条。**收门** = [admin/routes.py](../../src/octoever/admin/routes.py) 的
`backup_data` / `restore_data` 由 `_require_admin`（放行 admin + super_admin）改为
`_require_super_admin`；门户 [static/js/app.js](../../src/octoever/static/js/app.js)
工具栏那两个按钮同步挂 `v-if="isSA"`（**连分隔符一起**，否则 admin 那里留一根悬空竖线）。

### 16.1 三条更正（原文措辞不准的地方）

1. 🔴 **「含真实凭据」不成立**（§12 第 8 条的原文）：`data/default` 现实内容只有 4 个
   `.json`（`cost_models` / `db_profile` / `semantic_stats` / `email_schedule`），其中
   `email_schedule.json` 的 `smtp_pass` 是 **Fernet 密文**（存量 XOR 形态读盘即迁移），
   密钥不在包内。**读侧的准确说法**是「别人的空间状态 + 一份离线可攻击的密文」，
   不是明文凭据泄漏。
2. **写侧比读侧重得多**，且原文没提：restore 收尾调 `_clear_tenant_caches()`
   （`api/deps.py:351-358`）—— 它 `cache_clear()` 的是**全部租户**的 LRU 缓存，
   ⚠️ **本仓唯一能从一次 HTTP 请求触发它的端点就是这里**。
3. **包的范围比听上去小**：ZIP 只收 `.json`/`.db` 且跳过点开头的文件 ⇒
   知识库文档（pdf/docx/xlsx/txt/md）、`crawl_raw`（html）、`crawl_attach` **都不进包**。

### 16.2 🔴 收门时撞出的两个**既有**缺陷（都不是本批引入的）

1. **`restore` 的成功路径一直返回 500**：`from ..api.routes import reset_schema_index,
   _clear_tenant_caches` —— 这两个函数在 `api/deps.py`，`api/routes.py` **从来没有过**
   ⇒ `ImportError`。而写文件的循环在**这行之前** ⇒ **文件已经全写完了才报错**，
   用户看到的是「恢复失败 / 请重启服务」都没提示，数据其实已被覆盖。
   同目录 `admin/datasource_routes.py:104` 用的就是正确路径。**已修**。
   ⚠️ 这也解释了为什么此前没人发现：这对端点**一个用例都没有**（本批补了首个成功路径用例）。
2. **非 ZIP 上传 = 500**：`zipfile.BadZipFile` 冒泡成「服务端坏了」，而它是调用方给错了
   ⇒ 改 400 人话。**已修**（与本仓 C 批那处「空体 PUT ⇒ 500」同一类）。

### 16.3 用例与变异

- `tests/test_admin_routes.py` 新增 `TestBackupRestoreGate`（5 条）：admin 下载 ⇒ 403 且
  **不是 zip**、admin 覆盖 ⇒ 403 且**整树 sha256 逐字节未变**、viewer ⇒ 403（地板）、
  超管**往返**（GET 下来的包 POST 回去能复原 + **不删包外文件**）、非 ZIP ⇒ 400。
  🔴 这组用例跑在一个把 `project_root` 换到 tmp 的夹具下 —— `settings.project_root` 是
  **只读 property**（由 `__file__` 推）⇒ 实例属性换不掉；不换的话，做「闸门降回 admin」
  那条变异时会**真的写进仓库的 `data/default`**（那正是收门前的行为）。
- `tests/test_admin_backup_ui_gate.py` 新增 4 条：真编设置弹窗模板（`@vue/compiler-dom`）、
  走 AST 把门钉在那两个 button 节点上（「文件里有 `v-if="isSA"`」在一个**挂错元素**的
  实现上照样绿，本仓犯过这类错），外加源级断言 `backupAll` 判了 `r.ok` 才下载。
- **变异 9/9 全红**（M1/M2 两处闸门、M3 放宽到只认登录、M4 删 400 分支、M5 删 import 修正、
  M6 删按钮 v-if、M7 门换成 `App.can('system_config')`、M8 删分隔符 v-if、M9 删 `r.ok` 守卫）。
  ⚠️ **这 9 条没能证明 `restore_data` 里那三道既有闸门**（变异集一条都没碰过它们）——
  二轮补到 **12/12**，见 **16.6**。

### 16.4 顺带修好的**假成功**

`backupAll` 此前没有 `r.ok` 判断 ⇒ 403/500 的错误 JSON 会被 `r.blob()` 存成
`nl2sql_backup_*.zip` 并报「备份已下载」。门一收，这就是 admin 的**常态路径** ⇒ 一起修
（非 2xx 读 `detail` 报人话、不下载）；`restoreAll` 的失败分支也补上 `detail`。

⚠️ **2026-09-27 追记**：上面那句症状里的**「并报『备份已下载』」已经不存在了** ——
用户拍板把成功提示整个去掉（浏览器的下载条/气泡已经说了，而「下载真的落地了」只有
浏览器知道）。⇒ 现在真存下一个坏包是**完全静默**的，所以上面那条源级断言（`r.ok` 早返回）
**比以往更要紧**，别当历史包袱删掉。剩余两处提到这句已删提示的地方是**有意保留的
移除记录**：`tests/test_admin_backup_ui_gate.py`（钉住「别顺手加回来」，变异 4/4 红）
与 `tests/test_admin_routes.py:923`。

### 16.5 明确没做（登记）

- ⛔ **不**把 `data/default` 参数化成 `data/{tenant_id}`：那是**发明新能力**（任意空间
  管理员可整份覆盖自己空间的 JSON 状态 + 触发 16.1 ② 的**全局**清缓存），不是修越权。
  真备份的正路是 `scripts/backup.py`（全量 + `--force` + 先停服务）。
- ⛔ 另外 5 处同样**丢掉 `_require_admin` 返回值**的地方（`admin/api_key_routes.py:162`、
  `api/routes_crud_stats.py:58/65/75/102`）—— 它们的作用域取自请求/body、**不碰硬编码
  default** ⇒ 只登记。✅ **三轮已按 D② 只补注释**（不改行为），见 §16.7。
- ~~🆕 登记一条：`utils/permissions.py` 的 `"system_config"` / `"user_manage"` 两个
  admin-only 权限键**全仓从未被任何调用点引用**（门户那份 `App.can()` 是前端自己的表）
  ⇒ 疑似死配置键。~~
  🔴 **本条已被推翻**（我当时只 grep 了 Python）：`App.can()` 读的**就是**服务端下发的
  `PERMISSIONS`，前端 8 处在用、后端 2 条用例钉着 ⇒ **不是死键**，见 **§16.7** 的 E③。

### 16.6 二轮复检补修：restore 的三道**既有**闸门此前零用例

用户追问「这一块还需要修吗」后逐行复检 `restore_data`，撞出 16.2 之外的**第三个**既有缺陷。
🔴 而 16.3 那「9/9 全红」**恰好证明不了它**：变异集里**一条都没碰过**这几行（它们在我这次
diff 之外）。**没被变异碰过的分支，绿是零信息** —— 见 `false-green-test-traps`。

1. 🔴 **路径穿越判定写成字符串前缀 = 没防护**：`if not str(target).startswith(str(data_dir.resolve()))`
   —— 前缀**没有分隔符** ⇒ `data/default_evil/x.json` 被判成「在 `data/default` 里」。
   实测（`/tmp` 里逐字复刻那两道判定 + **真造 zip** 走 handler）：条目名
   **`sub/../../default_evil/evil.json`** 两道闸全过，文件落到**隔壁** `data/default_evil/`。
   ⚠️ **别以为点号规则已经管了**：被挡的只有 **`..` 开头**的名字，**中间**带 `..` 的照样进
   —— 这正是该闸门此前**唯一**的漏法。判据必须是**路径层级**：改 `target.is_relative_to(root)`
   （本仓既有先例 `extraction/engine_sources.py:41`）。逃逸面仅限 `data/` 下名字以 `default`
   开头的兄弟目录，且门已收超管 ⇒ **不是提权**，是「明写着『含路径穿越防护』的闸门其实不防护」。
2. **目录条目 ⇒ 500 且已恢复一半**：`zip -r` 造的包**一律带 `dir/` 条目**（自家
   `backup_data` 用 `zf.write(file)` 造包所以没有，但用户拿 `zip -r` 备份就撞上）：`dir/` 先在
   盘上落成**同名文件**，随后真正的 `dir/x.json` 再 `mkdir(parents=True, exist_ok=True)`
   撞上它（`exist_ok` **只对目录生效**）⇒ `FileExistsError` ⇒ 500。已加
   `if name.endswith("/"): continue`。
3. **条目名解析到一个既存目录 ⇒ 500**：如 `x/..` 解析回 `data_dir` 本身 ⇒ `write_bytes`
   打在目录上 ⇒ `IsADirectoryError`。已加 `or target.is_dir()`。

**用例 +3**：隔壁逃逸（同时断言**正常嵌套 `sub/ok.json` 不许被一起挡掉**）、`zip -r` 风格
目录条目、解析到目录的条目。
**变异 12/12 全红**（新增 M10 换回 `startswith` · M11 去掉 `is_dir` · M12 去掉目录条目跳过；
M1~M9 回归确认仍全红）。
ruff **0 → 0**（两个改动文件）、mypy **619 → 617**（−2，全部来自 16.2 那处 import；本轮的
新增代码**零新增错误**）。限定套件 `test_admin_routes` + `test_admin_backup_ui_gate` +
`test_admin_readiness` + `test_module_routes_coverage` = **91 passed**。
⚠️ 变异脚本改用**新**备份名（旧的 `/tmp` 备份是修复前的 `routes.py`，复用会把本轮修复冲掉）。

⚠️ **登记（本批不改 —— 这三条都是策略选择，不替你拍）**：

- `_MAX_DECOMPRESSION_RATIO` 拿**单条目**跟**整个上传包**比（`entry_size > compressed_size * 10`），
  且**没有总解压量上限** ⇒ 50MB 的包可含 N 个各 ~490MB 的条目（deflate 上限约 1032:1）⇒ 几十 GB 落盘。
- 恢复循环**逐条写、无事务**：中途 400/500 ⇒ 留下**恢复一半**的中间态。
- `backup_data` 直接拷**正在写的 SQLite `.db`** ⇒ 撕裂副本。

### 16.7 三轮：用户拍板的四条落地（A① / B① / C② / D②）+ 一条**更正**（E③）

16.5 / 16.6 里我登记了 5 条「只登记不修」，用户逐条拍了：**A① 200MB · B① · C② · D② · E③**。

**A①（解压总量上限）+ B①（两遍法）—— 这两条是一体的**

- 新增 `_MAX_TOTAL_UNCOMPRESSED = 200 * 1024 * 1024`。依据**实测**：`data/default` 里**会进包**
  的文件只有 4 个 json、约 100K ⇒ 上限比真实包大两千倍，正常恢复碰不到它。
- `restore_data` 改**两遍法**：第一遍只校验（越界 / 冲突 / 大小 / 总量），一个字节都不写；
  第二遍才落盘。🔴 只加上限**不加两遍法**最坏：任何"在后面才发现的"失败都留下**半还原**
  的盘面，而用户只拿到 400 —— 他会以为"报错了，应该什么都没变"。
- 🔴 **按剩余额度读**（`src.read(remaining + 1)`），判据是**实际解压字节**，⛔ 不信 zip 头部
  声明的 `file_size`（头可以撒谎）；顺带把内存也一并兜住（否则 5GB 的条目会在检查**之前**
  先进内存 ⇒ OOM 先到）。
- 🔴🔴 **第一遍的职责不止"查大小"**：凡是能让**第二遍中途抛异常**的形状都必须在第一遍挡掉，
  否则两遍法只是把 500 推迟一遍。⇒ 补一个**祖先目录循环**，排掉两张同形的脸（都会让
  `mkdir(parents=True, exist_ok=True)` 抛 `FileExistsError` —— `exist_ok=True` **只对目录生效**）：
  ① 某一级**在本包第一遍里已被排进 `planned`**（包里同时有 `a` 与 `a/b.json`）—— 盘上此刻还
  没有它，`is_file()` **看不见** ⇒ 只能靠 planned 集合发现；② 某一级**在盘上已经是个文件**。
  正常盘面与 `zip -r` 都造不出这两种形状 ⇒ 只有手工包会走到这里（400 人话，此前是 500）。

**C②**：`backup_data` 的 `.db` 后缀过滤**保留**，补注释写明它今天**选不中任何东西**
（`data/default` 里没有 SQLite；全仓唯一那个在 `data/chroma/`，在 `default` **之外**）——
同时写明**为什么要留着**：真要有库落到那里，宁可备份里没有它，也别收一份边写边拷的
**撕裂副本**（撕裂的备份比没有备份更坏，恢复回去是坏库）。

**D②**：5 处丢弃 `_require_admin` 返回值的地方（`admin/api_key_routes.py:162`、
`api/routes_crud_stats.py:58/65/75/102`）**只补注释、不改行为**，注释统一指向同文件里
**反例**（`routes_crud_stats.py:90 get_audit_log` 与 `api_key_routes.py:78/105/120/145`
—— 签名一模一样，但那些要点名"替谁看/建"，**必须**接住返回值，漏接 = 越权）。
⚠️ 纯注释**没有用例**（也写不出有意义的用例）—— 这条的保证只有"注释在现场"。

**E③ ⇒ 我自己的登记被推翻（第 2 次同类翻车）**

16.5 我登记「`system_config` / `user_manage` 两个权限键**全仓从未被引用** ⇒ 疑似死配置键」
—— **是错的**。当时只 grep 了 Python。事实：

- 它俩经 `/api/v1/auth/me`（`utils/permissions.py::get_user_info()` 的 `"permissions": PERMISSIONS`）
  **全量下发**到前端；
- `App.can()`（`static/js/stores/app-store.js:107`）**读的就是这份表**（冷启动兜底表里
  还把这两个键**硬编了一遍**）：
  ```js
  can(permission) { const fallback={…,system_config:100,user_manage:100};
    const levels=Object.keys(this.permissions||{}).length?this.permissions:fallback;
    return this.roleLevel >= (levels[permission]||100); }
  ```
- 前端**8 处在用**：`system_config` 6 处（工具栏「数据源管理」·查询屏「＋连接本空间数据源」·
  设置弹窗空态「打开数据源管理」·告警渠道 tab 门 `canChannels()` ·设置弹窗默认 tab 兜底）、
  `user_manage` 2 处（用户管理面板）；
- 后端还有**两条既有用例钉着**：`tests/test_user_center.py::test_user_manage_admin_only`
  断言 `PERMISSIONS["user_manage"] == 100`、`tests/test_permissions.py:41` 也在用。

**E③ 要的答案 —— 这两个键担在谁身上**（判据是**级别比较**，不是角色白名单）：

| 键 | 阈值 | 放行 | 挡掉 |
|---|---|---|---|
| `system_config` | 100 | `admin`(100) · `super_admin`(200) | `analyst`(60) · `editor`(40) · `viewer`(20) · 未知角色(0) |
| `user_manage` | 100 | 同上 | 同上 |

⇒ 真正可议的**不是"是不是死的"，而是命名**：`system_config` 实际管的是**数据源管理 +
告警渠道**，与"系统配置"没关系；`App.can()` 对**未知键默认阈值 100** ⇒ 改键名/加键都得
同时动前端那份兜底表（`app-store.js:107`），否则会静默收窄到 admin。

**用例与变异**（`tests/test_admin_routes.py` **+6**）：上限常数 = 200MB · 总量超限 400 且盘面为空 ·
**B① 判据**（前一条合法、后一条才炸 ⇒ 整树 sha256 逐字节未变）· 包内自冲突（`a` + `a/b.json`）·
盘上文件挡路 · **阳性对照**（`a/b/c.json` 正常嵌套**不许**被一起挡掉）。
**变异 10/10 全红**：M1 删上限 · M2 回单遍法 · M3 删祖先循环 · M4 常数改 250MB ·
M5 闸门过宽 · M6 换回字符串前缀 · M7 删目录条目跳过 · M8 删 `is_dir()` · M9 闸门降回 admin ·
M10 祖先循环只看 planned、不看盘上文件。全程 `/tmp` 备份 + **`cmp` 逐字节还原**（⛔ 未用 `git checkout`）。
ruff **0 → 0**（4 个改动文件）、mypy **617 → 617**（零增量；逐文件 `admin/routes.py` 11 → 11）。
限定套件 `test_admin_routes` + `test_admin_backup_ui_gate` + `test_module_routes_coverage` +
`test_permissions` + `test_user_center` = **114 passed**。

⚠️ **一条方法论（第 2 次同类翻车）**：我的"全仓从未被引用"来自**只 grep 了 Python** ⇒
「全仓」这个词要有**语言/目录边界**的自觉：本仓的"调用点"至少分布在 `src/**/*.py`、
`src/octoever/static/js/**`、`src/octoever/static/*.html` 三处。同类前科：16.6 之前那条
「`backup` 拷正在写的 SQLite」也是**没实测就登记**（实测 `data/default` 里根本没有 `.db`）。
⇒ **登记一条"疑似死代码/在发生的事"之前，先拿事实贴出来**，贴不出就别写。

### 16.8 部署

🔴 有 `.py` 改动 ⇒ **请用户重启 :8000**（无 `--reload`，**绝不自己杀**）。
`app.js` 是静态文件改完即生效（`?v=` 由 `_cache_version()` 按 mtime 现算，无需手动改）。
**零迁移、零 DDL、无 dist 重建**。

---

## 附：与既有文档的关系

- `docs/archive/agent-tools-design.md` **§4.7** —— 🔴 **本稿的前提，原文有效，不重写**。
  两张代价表、P1 动手清单、`_prune_stale_cache` 那条勘误、超时档那条 ⚠️ 全部沿用。
  本稿只补：`MODULE_BUILTINS` 归属、`TOOL_TIMEOUT_SETTING` 单配一档。
- `docs/archive/agent-tools-design.md` **§11 的「P1 / P2 另立批次」** —— **本稿就是那个批次**。
  ✅ **已回指 + 已同步**（2026-09-25，P2 完工后**二次更新**）：那一行现在写成「**P1 与 P2 都已施工**」
  并分别链到本文件与 [`agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md)；
  该文件开头的状态行同步改过（原文「P1 / P2 仍未开始」→「P2 未开工」→「都已施工」）。
- `docs/archive/agent-tools-design.md` **§13 拍板 3（`crawl_run` 缓）** —— 本稿 §12 第 4 条**请求重开**，
  理由：那次"缓"的唯一条件是「等 HITL 上线」，**HITL 已随 v0.117.0 落地**。
- `docs/archive/agent-cockpit-stage2-design.md` —— `needs_approval` / `replayable` 的**契约原文在
  `agent/registry.py:101-130`**，本稿 D3 / §6 / §7.1 全部照它写。
- `docs/archive/mcp-server-design.md` —— ①面**不动**；但 `server.py:397` / `:427` 那两条写工具
  是**最好的参照实现**（description 的写法可直接直译），R5 那段是**本稿 P3 阻塞的唯一依据**。
- `docs/archive/agent-workbench-design.md` —— 左栏面板是**读面**，本批不改它；
  但 §5.2 那个 chip 出现在**门户**，不在左栏。
