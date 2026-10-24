# 按任务维度回放 Trace（补一条读面，不加数据源）

> 起因（2026-09-28，用户原话）：「把#17#18的都出下方案稿，然后再去落地」。
> #18 登记的原话：「**按任务维度回放 Trace 没有数据源**」——
> 判据是「`clear_checkpoint`（`task_store.py:624`）**零调用者**（死代码）；
> `_save_checkpoint` 唯一调用点在 `loop.py:1665`、**只在暂停时**跑 ⇒ **正常跑完的任务没有步级快照**」。
> 本稿是该批的**权威设计稿**。⚠️ **上面那条判据有一半是错的**，见 §0.3 —— 侦察先纠正了自己。

---

## §0 缺口是什么（先把事实摆齐）

### 0.1 今天与「轨迹」有关的落库只有两处

| 表 | 粒度 | 一行是什么 | 写入点 | 谁能读 |
|---|---|---|---|---|
| `agent_turns` | **轮次级**（行内 `trace` 是**工具调用级**） | 一次问答 + `trace:[{tool,iter,args,ok,elapsed_ms,summary}]` + `rounds:[{iter,text}]` | `conversation_store.append_turn`（`conversation_store.py:100`）← `runner._finish_after_answer`（`runner.py:573/582`） | `GET /agent/conversation` —— **只按当前会话取**（`routes_agent.py:1014`），连 `conversation_id` 入参都没有 |
| `agent_task_checkpoints` | **步级** | **整个快照塞进一列 `payload`**（`models/agent.py:370-381`），含 `messages` / `steps`(6 档 `state`) / `tool_names` / `iters` / `ctx` / `rounds` | `loop.py:1665`（经 `_save_checkpoint`，`loop.py:1127`） | **只有恢复流程**：`runner.py:354` 的 `begin_resume`。**没有读端点** |

### 0.2 🔴 缺的是**读面**，不是数据源（本批的中心判断）

`agent_turns.task_id`（`models/agent.py:135`）是一列**写了、索引了、从没被读过**的列：

| 证据 | 现查结果 |
|---|---|
| **写** | `models/agent.py:135` `task_id: Mapped[str] = mapped_column(String(12), default="", index=True)`；调用点 `runner.py:582` **确实传了** `task_id=task_id` ⇒ 生产里**填得上**（⛔ 不是恒空串 —— 这一条决定了本批成不成立，先查了） |
| **索引** | `index=True` ⇒ 单列索引 `ix_agent_turns_task_id` **已经在**（两条腿同构，见该表 `__table_args__` 的注释纪律） |
| **读** | 🔴 全仓 `grep -rn 'TurnModel\.task_id' src/` ⇒ **零命中**。没有任何过滤/查询用过这一列 |

⇒ **本批零迁移、零写路径改动。** 要做的事是给一条已经存在的列补读面。
⚠️ 设计稿自己也承认过这个缺口：`agent-cockpit-stage2-design.md:455-456`
「`AgentTurn.task_id` 这一列仍没有读面：写了，但没有任何界面按任务串起逐轮轨迹。」

### 0.3 ⚠️ 两条**修正**（我原先转述给用户的判据不准，以本节为准）

1. **「`_save_checkpoint` 只在暂停时跑」不准。** `loop.py:1665` 唯一调用点是对的，
   但它在 `except control._Paused as p:`（`loop.py:1660`）里**不按 `p.kind` 分叉** ——
   而 `control.py:203-205` 把 `CONTROL_PAUSE` 与 `CONTROL_STOP` 放在**同一处** `raise _Paused(kind)`，
   `raise_for_approval`（`control.py:227`）与 `raise_for_await`（`control.py:245`）同样。
   `loop.py:1662-1663` 的注释逐字写着「三种暂停（终止 / 等人工确认 / 暂停）都走这里 …… **不按 `p.kind` 分叉**」。
   ⇒ 准确的说法是：**正常跑完不落快照，任何平台中断都落。**
2. **由此带出一条真 bug（本批另外登记，见 §5）**：终止（`stop`）的任务**留下了孤儿快照行**，
   而 `runner.py:722` 的注释写着「`stop` …… **没有断点可恢复**（`stop` 不落快照）」——
   **两者互相矛盾**，且 `tests/test_agent_pause.py:605-608` 早已把契约写成
   「留不留是任务层的策略（`stop` ⇒ 清掉）」，**任务层从来没实现过这一步**
   （`clear_checkpoint` 在生产里零调用者，唯一调用是 `tests/test_agent_control.py:391`）。

### 0.4 两处数据**互补**，不是重复

| 信息 | `agent_turns.trace` | `checkpoint.payload.steps` |
|---|---|---|
| 工具调用 | ✅ 但**只有成功返回的**才 append（`loop.py:1603`） | ✅ 全部，含 `pending` / `interrupted` / `interrupted_unknown` / `skipped` / `awaiting` 六档 `state`（`loop.py:590-609`） |
| 入参 | ⚠️ 截断 160（`_brief_args`） | ✅ **原始 dict** |
| 结果 | ⚠️ `summary` 截断 120 | ✅ 完整 `out_final` |
| 模型每轮正文 | ✅ `rounds`（落库，跨刷新稳定） | ✅ 但**只有被中断那一轮**的补记（`loop.py:1656-1660`） |
| 完整 `messages` 消息表 | ⛔ **刻意不存**（`models/agent.py:35-47`） | ✅ 有（langchain 序列化） |
| `tool_names` / `ctx` | ⛔ 无 | ✅ 有 |
| 生命周期 | 一个任务一条，**永久** | **unique 索引**（`models/agent.py:373`）⇒ **只留最新一份**；`stop` 的还清不掉（§5） |
| 时序 | ✅ `created_at` + `elapsed_ms`（**整轮**） | ⛔ **步级无时间戳** |

⇒ **正常跑完的任务，`turns` 够用且是权威的**；**中断中的任务，只有快照有步级 `state`**。
两个都返回，但要**分别标注**，⛔ 不能混成一个「就是完整轨迹」的数组。

---

## §1 交付物 ①：`GET /api/v1/agent/tasks/{task_id}/trace`

### 1.1 契约

```
GET /api/v1/agent/tasks/{task_id}/trace        # 门：与 GET /tasks/{task_id} 同（_GATE）
→ 200 {
    "task_id": "…",
    "turns": [                                   # 按 seq 正序（时间序）
      { "seq", "question", "answer", "trace":[…], "rounds":[…],
        "unfinished", "iters", "elapsed_ms", "created_at" }
    ],
    "interrupted_snapshot": null                 # 或 { "steps":[…], "iters", "created_at" }
  }
404  任务不属于当前用户 / 不存在（`_require_task`，与既有端点同一条教义）
```

### 1.2 逐条说清不显然的

- **复用 `_require_task(request, task_id)`**（`routes_agent.py:1118` 用法）⇒ 403/404 的口径、
  作用域、`_GATE` 全部与既有端点一致，⛔ 不新写一份所有权判断。
- 🔴 **`turns` 的查询必须带所有权校验，⛔ 不能只按 `task_id + tenant_id` 过滤。**
  `conversation_store.turns()`（`conversation_store.py:225`）的 docstring 逐字记着这条教训：
  「只按 `conversation_id` + `tenant_id` 过滤是不够的：同租户的**另一个用户**拿同一个 id 就能读到
  —— 而 `tenant_id` 相同恰恰是最常见的情况。（这是写完首版后被 `test_another_user_cannot_read_turns`
  抓出来的真实漏洞。）」。本批的新查询**照同一条办**：`JOIN agent_conversations` 且
  `ConvModel.username == self._username`。
  ⚠️ 即使 `_require_task` 已经钉过任务归属，这一条**仍要加** —— 两道判据同源时是冗余，
  不同源时是唯一的护栏；而代价只是一次已在同一事务里的 JOIN。
- **`interrupted_snapshot` 的键名刻意长**：`steps` 里含 `state`（六档）与**未完成的调用**，
  但它是「**中断那一刻**的样子」，⛔ **不是**「任务的最终轨迹」。
  🔴 一个「暂停过 → 恢复 → 跑完」的任务，**这行快照仍在库里、且是恢复前的旧 payload**
  （`clear_checkpoint` 无人调用）⇒ 若叫 `snapshot` 或 `steps`，前端会把它画成时间线的末段。
- **`trace` 原样透传**：`_turn_dict`（`conversation_store.py:330`）已经是既有的窄投影，
  且它的注释钉着「与 SSE `tool_result` 事件共有的键必须逐字一致」——
  本批**复用它**，⛔ 不另写一份序列化（另写一份 = 上面那条一致性当场破掉）。
- **不返回** `messages` / `ctx` / `tool_names`：它们是快照里最重的三块
  （`messages` 是整段上下文），且是**调试/恢复用**的内部形状，⛔ 不进面向界面的端点。
  ⚠️ 代价如实登记：`ctx` 里的 `tenant_id` 等也不外泄，这半边是收益。
- 🔴 **落地时补的一层（本节写稿时漏了）：`steps` 里的每一行同样要收窄。**
  快照的每步是 `{iter, slot, tool, state, ok, elapsed_ms, args, out_final}` ——
  `args` 是**未脱敏的原始入参**、`out_final` 是完整结果。只做顶层那一层的话，
  这两样会**从步级绕上来**（顶层 `messages` 被挡掉、而同一个东西躺在 `steps[].args` 里）。
  落法是 `task_store.py:_step_for_trace(row)`（模块级函数，⛔ 不进类体），只放
  `iter` / `slot` / `tool` / `state` / `ok` / `elapsed_ms` 六个键，`id` 也丢掉。
  ⚠️ 两条**刻意**的性质，都被用例钉着：
  - `ok` **缺席 ≠ 失败**：`row.get("ok")` 不是 `bool` 就回 `None`，⛔ **不 `bool(...)` 兜底** ——
    兜底会把「没跑完的那一步」画成一次**失败调用**（六档 `state` 里的 `interrupted_unknown`
    恰恰没有 `ok`）。
  - `elapsed_ms` 同理（非 `int` ⇒ `None`），前端 `secs()` 把 `null` 渲染成 `—`。
- **分页**：⛔ 不做。一个任务的轮次是「一个会话里被 `if not signal.hit` 挡过的那几轮」
  （`runner.py:229-230`），量级是个位数。⚠️ 但**要有上限**：照 `turns()` 的 `limit=MAX_RESTORE_TURNS`
  取同一个常量，⛔ 不新造一个数。

### 1.3 端点归模块：**留在 agent 模块**（与 §1.2 的 `_require_task` 同族）

与「站内通知中心」那条**刻意不同**，理由：收件箱是平台设施（产出方以后会变、关掉智能调度
不该 403 掉已收到的通知）；而**任务轨迹是智能调度的核心读面**，关掉该模块 ⇒ 这个端点本来就该 403。
⚠️ 因此 `MODULE_GATE_FLOOR["agent"]` 会 +1 —— 改动落在 `tests/test_module_routes_coverage.py`，
**必须同步**（那条闸门就是防「新端点忘了进门」的）。

---

## §2 交付物 ②：`conversation_store.turns_by_task(task_id, limit)`

新方法，与 `turns()` **并排**、共用 `_turn_dict`：

```python
def turns_by_task(self, task_id: str, limit: int = MAX_RESTORE_TURNS) -> list[dict]:
    """某个**任务**产生的轮次，按 `seq` 正序。

    🔴 与 `turns()` 同一条所有权纪律：`JOIN agent_conversations` 且
    `ConvModel.username == self._username` —— ⛔ 不许只按 `task_id + tenant_id` 过滤。
    🔴 `task_id` 为**空串**的行必须排除（阶段 1 存量行与不产生 task 的老路径都留空，
    `models/agent.py:135`）：少了这一句，一次查询会把**所有历史无任务轮次**都捞回来。
    """
```

- 🔴 **空串那一句是本方法最容易漏的一行**，且漏了的表现是「没有任务的任务读出一大堆别人的轮次」
  —— 与 §1.2 的越权是同一个形状。用例必须钉它。
- `ORDER BY seq`（⛔ 不是 `created_at`）：沿用 `turns()` 的理由（秒级并列时顺序不确定）。
- ⚠️ **`seq` 是「线程内」自增**（`models/agent.py:110` 注释），跨会话不单调。
  一个任务的轮次**理论上**可能跨会话（同一用户在不同会话里发起同名任务？**不成立** ——
  `runner.py:582` 传的 `task_id` 唯一对应一次 `create`）。
  ⇒ 本批**按 `created_at, seq` 双键排序**兜底，并把这条写进 docstring（⛔ 不假装 `seq` 全局有序）。

---

## §3 前端：**本批做**（2026-09-28 用户拍板「连前端一起做」）

落点是 `frontend-agent` 的**任务屏**（不是对话屏 —— 轨迹是**任务**的属性）。
但该 SPA 有几条必须先认下来的既有约束：

| 约束 | 证据 | 对落法的影响 |
|---|---|---|
| **没有 vue-router** | `App.vue:158` 明写「不引 vue-router」 | ⛔ 不新增路由；回放只能挂在**已有的任务屏**里（展开/弹层） |
| **无 query/hash 路由** | `stores/app.js:156` 「D25 修订后已无 hash/query 路由」 | ⛔ 不做深链（「从通知点进某个任务」仍只能落到屏） |
| **无 eslint / vitest** | `ci.yml:95-96` | 🔴 唯一真检查 = **结构 AST + 变异**（本批正好与 #17 同批 ⇒ 用新收进仓的 `frontend-agent/checks/`） |
| **dist 必须同批提交** | `ci.yml` 的 `git diff --exit-code agent-dist/` | 改了 `src/` 必须 `npm run build` + 点名提交产物 |

### 3.1 形状（最小可用，⛔ 不做时间线可视化）

在既有任务卡的详情区加一块「**轨迹**」折叠区：

- 数据：`GET /api/v1/agent/tasks/{id}/trace`（§1）。
- 内容：按 `turns` 逐轮渲染 —— 每轮 `question` / `answer` 摘要 + 该轮 `trace` 的
  `tool` / `ok` / `elapsed_ms` / `summary`（**与对话屏 `TracePanel` 共有的键**，
  所以复用同一套渲染口径，⛔ 不新造一份视觉）。
- `interrupted_snapshot` 非空时**另起一段**并显式标注「**中断时的快照**」
  —— ⛔ 不许与 `turns` 混排成一条时间线（§1.2 那条的理由）。
- 空态：`turns` 与 `interrupted_snapshot` 都空 ⇒ 写「这个任务没有留下轨迹」
  （⛔ 不是空白 —— §4-1 是**已知**会命中这一条的路径）。
- ⛔ **不新增 toast**（沿用本仓「只留失败类」口径）；失败按既有 `api()` 调用点的口径处理。

### 3.2 落地成的样子（2026-09-28，含三条写稿时没定的）

- 组件是 `src/components/TaskCard.vue` 里一个新 `<details class="tk-trace">`，**靠 `showTrace` 开着**
  （默认 `false`）—— 只有任务屏传 `show-trace`，对话屏那两处不传（右栏 `TracePanel` 已在摆同一批数据）。
  `details` 的 `toggle` 事件**收起时也触发** ⇒ 处理器必须判 `e.target.open`（⚠️ ⛔ 别用 `hasFocus()`/`blur`）。
- 🔴 **懒取数**：展开时才 `GET …/trace`。任务屏一屏最多 100 张卡（`MAX_LIST_TASKS`）⇒
  挂载即取就是一屏 100 个请求。收起态因此**什么数字都不显示**。
  ⚠️ 重试判据是 `if (trace.value) return`，⛔ **不能写 `trace.value || traceErr.value`**
  —— 那样一次网络抖动之后这块就永远是「读取失败」。
- 视觉另起一份 `.tk-tr-*`（`static/css/agent.css`）：既有的 `.tp-*` 规则**全挂在 `.trace-panel` 下**
  （380px 定宽 + 左边框 + 自滚动），搬进来会把一张卡撑成一个面板。
  真正共享的是**口径**而不是选择器：同一个 `secs()`（`lib/duration.js`，⛔ 别就地写 `toFixed`）、
  同一条判失败的方式（只有**显式** `ok === false` 才算失败 —— `!r.ok` 会把「缺席」也算成失败）。
- ⛔ **不新增 toast**（沿用本仓「只留失败类」口径）；失败经 store 的 `_silent` 旁路，
  错误文案落在折叠区自己身上。

### 3.3 唯一的真检查

`frontend-agent/checks/task_trace_struct_check.js`（30 条断言，已进 `run_all.js`）+ 变异 **9/9 红**：
删折叠区 · **把快照挪进轮次循环（混排）** · 删空态文案 · 数据源改回 `/agent/conversation` ·
`showTrace` 默认改成 `true` · `trace.value || traceErr.value` 挡住重试 · 去掉 `e.target.open` ·
`ok === false` 写成 `!r.ok` · 就地写 `toFixed`。
⚠️ 如实登记：**渲染本身仍然无人测** —— 结构检查只能钉「这一段在不在、选择器对不对」，
⛔ 别把它读成「前端有测试了」。

---

## §4 已知缺口（诚实清单，⛔ 不是待办）

1. **`stop` / 触顶 / 模型失败的任务没有 `turns` 行**：`runner.py:229-230` 的 `if not signal.hit: return`
   让「中断的任务」**不落轮次**（设计稿 `agent-cockpit-stage2-design.md:450-454` 已点名）
   ⇒ 这类任务本端点回 `turns: []`（`interrupted_snapshot` 可能非空，这恰恰是它存在的理由）。
   🔴 **落地时发现这条比写稿时以为的更宽：在任务屏上 `turns` 恒为 `[]`。**
   两件事相乘 —— ① `task_store.active()` 的 `~status.in_(TERMINAL_STATUSES)` ⇒ **任务屏只列未终局的任务**；
   ② 中断的任务（`paused` / `waiting_human` / `waiting_event` / `stopped`，即任务屏上剩下的全部）
   **从不追加轮次行**（`runner.py:222-235`）⇒ 屏上**没有任何一张卡**能同时满足「有 `turns`」。
   后果：本批落地的**轮次那半段渲染在选择器层面正确、但今天取不到数据**，
   任务屏上真正会渲染的只有 `interrupted_snapshot` 那半段（空态文案也因此是常态而非异常）。
   ⚠️ 这不是本批的返工项 —— 数据源是对的、契约是对的，缺的是**一个会列已终局任务的屏**
   （`agent-cockpit-stage2-design.md:23` 的「阶段 3（干预面与前端）」；任务屏自己
   已经把用户指过去了，`TasksView.vue:7`：「已经结束的任务不在这里：复盘要去门户的驾驶舱看逐轮轨迹」）。
   ⛔ 别为此把任务屏的过滤放开（那会把 100 张卡的历史任务压到这一屏上）。
2. **步级无时间戳**：`steps` 每行只有 `iter` / `slot`，没有 `started_at` / `ended_at`
   ⇒ 回放不出工具调用的**耗时分布**（只有整轮 `elapsed_ms`）。补它要改 `loop.py` 的记账结构。
3. **只留最新一份快照**：`ix_agent_task_checkpoints_task` 是 unique（`models/agent.py:373`）
   + upsert 覆盖（`task_store.py:597-613`）⇒ 第二次中断会抹掉第一次。
4. **没有 LLM 调用级记录**（模型名 / token / 单次延迟）：全仓无落库点。
5. **`reasoning_content` 明确不落库**（`TracePanel.vue:394`）。

---

## §5 🆕 独立登记：`stop` 的孤儿快照（本批**修**，理由见下）

### 5.1 事实（三条互相对不上）

| 处 | 说的是 |
|---|---|
| `loop.py:1662-1663` | 三种中断**都**落快照，**不按 `kind` 分叉** |
| `runner.py:722` 注释 | 「`stop` —— `failed`，**没有断点可恢复**（`stop` 不落快照）」 |
| `tests/test_agent_pause.py:605-608` | 契约：「留不留是任务层的策略（**`stop` ⇒ 清掉**）」 |

**实际行为**：循环层照落（`loop.py:1665`）、任务层从不清理（`clear_checkpoint` 零调用者）
⇒ 被终止的任务在 `agent_task_checkpoints` 里**留下一条没人要的孤儿快照**。

### 5.2 为什么本批修它（而不是只登记）

因为 §1 的端点**读这张表**。孤儿快照会让一个「已终止」的任务回吐一份
`interrupted_snapshot`，而 `runner.py:722` 明说它没有断点可恢复 —— **端点在替一个矛盾作证**。
修法 = 在 `runner._emit_terminal` 的 `CONTROL_STOP` 分支加一次 `clear_checkpoint`
（照契约原文），使 `runner.py:722` 的注释**变成真的**。

⚠️ **两条必须先做的事**：
1. `tests/test_agent_runner.py:334` 那条「终止不该留断点」是**直接构造 `signal` 调 `_emit_terminal`**、
   **从没跑过 `run_agent`** ⇒ 它测不到落快照那条路。本批必须补一条**端到端**用例
   （真跑一次 `run_agent` + `stop`，断言 `has_checkpoint` 为假）。
   🔴 侦察报告把「实际会留孤儿」标为**静态推断、未实测** —— 这条端到端用例正是把它**实测**掉的那一步。
   ⚠️ **若实测发现它其实不留孤儿**，则 §5 的修法作废，改为**只改注释**（并把这个结论写进本稿）。
2. 快照不能被清得太早：`has_checkpoint` 还被 `reconcile_on_startup`（`runner.py:888`）与
   `mark_stranded`（`task_store.py:1053`）用来判 `paused` / `failed` ⇒ 清理**只加在
   `CONTROL_STOP` 这一支**，⛔ 不许顺手在 `_emit_terminal` 顶部清。

---

## §6 不做（诚实清单）

1. ⛔ **不建步级表**（`agent_task_steps` 之类）。理由：`turns.trace` 已经把「成功返回的调用」
   按轮存下来了（这正是既有形态），新建一张表 = 新写路径 + 新迁移 + 双写一致性，
   而它换来的边际信息（未完成步子的 `state`）在**中断**这个场景下已由快照覆盖。
   ⚠️ 若将来要做「步级时间戳 / 跨任务统计」，那时才需要它 —— **登记为条件待办**。
2. ⛔ **不做时间线可视化 / 深链**（§3.1、§3 的约束表）—— 只做「任务屏里的轨迹折叠区」。
   ⛔ 不新增路由、不读 query（该 SPA 没有这些机制）。
3. ⛔ **不返回 `messages` / `ctx` / `tool_names`**（§1.2）。
4. ⛔ **不改 `agent_turns` 的写入**（`if not signal.hit` 那个洞留给 §4-1 登记，
   修它等于改 SSE 的落库语义，是另一批的事）。
5. ⛔ **不做跨任务的轨迹检索**（「所有失败的采集任务各调了哪些工具」）—— 那是报表，不是回放。

---

## §7 落地顺序（✅ 全部完成，2026-09-28）

1. ✅ `conversation_store.turns_by_task`（含空串排除 + JOIN 所有权）+ 单测。
2. ✅ `GET /agent/tasks/{task_id}/trace`（`_require_task` + `interrupted_snapshot`）+ 单测。
3. ✅ `tests/test_module_routes_coverage.py` 的 `MODULE_GATE_FLOOR["agent"]` **+1**。
4. ✅ §5 的 `stop` 清理 + **端到端**用例（先跑，后改 —— 见 §5.2 第 1 条）。
5. ✅ 前端（§3）：任务屏的轨迹折叠区 + `npm run build` + **点名提交 `agent-dist/`**。
6. ✅ 结构 AST + 变异（落进 #17 交付的 `frontend-agent/checks/`）。
7. ✅ 改 `docs/archive/agent-cockpit-stage2-design.md:455-456`（那条「没有读面」变成已补）。

⚠️ 第 5/6 步的**实际形态**见 §3.2/§3.3；第 4 步之外**多补了一层**
（§1.2 末尾的 `_step_for_trace` 步级收窄）—— 那是落地时才发现 §1.2 写漏的地方，不是新功能。

## §8 验证

- 单测：越权（同租户另一用户）读不到 · `task_id=""` 的行**不出现** · 排序 `created_at, seq` ·
  404 与既有端点同形 · `interrupted_snapshot` 在无快照时为 `null`。
- 🔴 **变异（每条必须红）**：删 `ConvModel.username` 那半段 ⇒ 越权用例红 ·
  删空串排除 ⇒ 「历史无任务轮次」用例红 · 把 `interrupted_snapshot` 改名 ⇒ **前端契约用例红** ·
  `ORDER BY` 只留 `seq` ⇒ 跨会话排序用例红 · **`steps` 不逐行收窄 ⇒ 红**（T8）·
  **`ok` 被 `bool(...)` 兜底 ⇒ 红**（T9）。
  ✅ 实测 `scripts/mutate.py` **9/9 红**（`MUTATIONS` 常量 + `count(old)==1` 机械校验）。
- 端到端：真 `run_agent` 跑一个 `stop`，断言终止后 `has_checkpoint()` 为假（§5.2）。
- 🔴 前端结构 AST + 变异（每一条必须红）：删轨迹折叠区 ⇒ 红 · 把 `interrupted_snapshot`
  混进 `turns` 的渲染分支 ⇒ 红 · 空态文案去掉 ⇒ 红 · 数据源改成 `/agent/conversation` ⇒ 红。
  ⚠️ 变异要**相对那条切片**做（`false-green-test-traps` 第 21 条）。
  ✅ 实测 `/tmp/js_mutate_trace.sh` **9/9 红**（M1~M10，M7 空号）。
  🔴 **装置自己的空用例已堵**：第一版 M2 的 python 崩了 ⇒ 副本没写出来 ⇒ 检查「读不到文件」
  照样非 0 退出 ⇒ 被记成「红了」。现在驱动要求**副本与基线不同**（比 card+store 那一对）
  **且输出里至少一条 🔴** —— 否则算「检查自己崩了」。⚠️ 该驱动**未进仓**，见
  `frontend-agent/checks/README.md` 的债务清单。
- ⚠️ 本批含 `.py` ⇒ **届时现查** `lsof -t -iTCP:8000 -sTCP:LISTEN` + `ps -o lstart` 与 `.py` mtime，
  **请用户重启 :8000**；⛔ 别照抄上一批的结论（上一批现查后发现用户已经重启过）。
- ⚠️ 提交只在用户要求时；⛔ 别 `git add -A`（有未跟踪的 `data/`）。
