# 智能体驾驶舱 · 阶段 2 **后端地基**：实现记录与偏离表

> **这是什么**：阶段 2 后端地基的**实现文档**（不是计划、不是评审输入）。
> 计划稿是会话内产物、评审输入是 [`agent-cockpit-stage2-risks.md`](agent-cockpit-stage2-risks.md)（六问全量风险登记）。
> 本文回答的是**第三个问题**：**实际盖出来的是什么样，与计划稿差在哪，哪些是刻意没做的**。
>
> **写作时点**：2026-09-24 上午；**已提交** —— `0de35d2` / **`v0.117.0`**（三块**合成一个提交**：
> 本文的阶段 2 地基 + 工具目录 P0 + D11 说明上限），**未推送**。
> ⚠️ 这一行原文写的是「**未提交**（工作区状态）。前端批次**未开始**」—— 那是**写作时点**的实况。
> 前端批次后来在**同一提交**里做完了（偏离见 **§7.1**、仍敞着的见 **§8.4**，§434 也记了这处翻转）；
> 本文正文里凡带「未提交 / 未开始 / 工作区」字样的表述，一律以此行为准。
> ⚠️ 本文的行号是**写作时实测**的，会漂；结论不会。凡「必读某文件头」的地方，
> 去看**文件头**而不是本文 —— 那份注释与代码一起改动，本文不会。

## 0. 一句话

把「一次提问」从**绑在 HTTP 响应上的生成器**，变成一条**有生命周期（`agent_tasks`）、
可暂停（断点快照）、可恢复（幂等 CAS）、可多副本控制（DB 列 + 边界轮询）**的任务；
HITL（人工确认）**已接线** —— 标了 `needs_approval` 的工具真的会在发出去之前停下来等人点头，
批准后从断点重放那一次调用（此前只落了旗标与端点，见 §8.1 的翻案记录）。

阶段 1（观测）只回答「**刚才**发生了什么」；本阶段回答「**现在**能不能让它停/继续/汇报」。
阶段 3（干预面与前端）不在本批。

---

## 1. 动手前实测的四件事（**全部与既有注释相反或未覆盖**）

计划稿把它们写在最前面，实现时逐条核过 —— **三条成立、一条被证伪的注释已删**。

### 1.1 🔴 `routes_agent.py:204-205` 那条注释**是错的**（按「删除」处理，别当事实保留）

原注释说「客户端中途断开 ⇒ `task` 会被取消」。按装机版本（uvicorn 0.52.1）逐行核过：

- 三条 HTTP 协议的 `spec_version` **是 `2.3`**（`asgi` 只有 websocket 是 `2.4`）；
- `httptools_impl` 的 `send()` 遇到断连是 **`return`（静默丢弃）**，**不抛** `ClientDisconnected`；
- `connection_lost` **只置 `connection.cycle.disconnected = True`**，该文件里唯一的
  `task.cancel()` 属于 keep-alive 定时器；
- 执行体是 `create_task` 出来的**独立 task** ⇒ 父任务被取消**不连带它**。

⇒ **真实状况是「计算活了下来，却成了不可见、不可控、不可恢复的孤儿」**：SSE 往虚空里发，
审计与 `append_turn` 照常落库，用户刷新回来**看不到它、停不掉它**，重启进程**彻底丢**。

**对设计的影响**：不需要为「活下来」把执行体搬出请求任务（它已经活着）；需要的是
**登记 + 控制面 + 断点**。同时它意味着暂停**不能指望断连来取消** —— 必须显式 `cancel()`。

### 1.2 🔴 「暂停」会**误伤熔断与配额** —— 本批最危险的静默副作用（已修）

`mcp_ext/errors.py` 里 `is_transient(CancelledError) is True`，这是**有意的**：
`loop.py` 的 `asyncio.wait_for` 到点时，handler 内部收到的是 `CancelledError` 而不是
`TimeoutError`，不认它**超时这类故障永远不跳闸**。其 docstring 曾写「进程关闭/客户端断开
时的取消也会计一次，可以接受：那是内存态，随进程一起消失」。

⇒ 本批把「取消」从**进程级意外**变成**用户点一下就发生的常规事件**，那条前提当场失效。
不处理的话，用户点一次暂停就会：

1. `loader.py` 给该外部服务 **记一次熔断失败**（攒够阈值就跳闸，而熔断是六道准入闸门之一，
   **波及整个空间**）；
2. `finally` 里的 `usage.record(ok=False)` + `metrics.record_call` —— **暂停照样吃配额**。

**已修**：`loader.py` 加**暂停旁路**（`agent.control.pause_hit()`，函数内懒导入，
不引入 `agent ↔ mcp_ext` 环），`errors.py` 那段「可以接受」的注释**已改写为被推翻**。
判别力由 `tests/test_agent_pause.py` 的熔断计数 + 配额用例承担。

### 1.3 取消**能**干净穿透（`CancelledError` 是 `BaseException`）—— 唯一要动的是 `loader.py`

`_run_one_tool` / `_run_pre_check` / `_run_post_process` / `loop.py` 的异常处理全是
`except Exception` ⇒ **不接** `CancelledError`，穿透。`loader.py` 里那段**已经**原样重抛。
🔴 唯一在取消路径上**做了判断**的是「记不记熔断、记成哪一档」⇒ 旁路只加在那里。
⚠️ 因此 `_run_one_tool` 的契约「**永不抛**」要为取消补一句例外 —— 真取消仍然是真取消，
绝不能与「平台主动暂停」（`_Paused`，一个普通 `Exception` 子类）混为一谈。

### 1.4 `ToolSpec` 加字段是安全的（已证）

九个既有字段尾部全有默认值，四个构造点全用关键字实参 ⇒ 新增
`replayable: bool = False` / `needs_approval: bool = False` 不动任何既有调用。

---

## 2. 数据模型（`models/agent.py` + 迁移 `bb22cc33dd44`）

| 表 / 列 | 作用 | 关键点 |
|---|---|---|
| **`agent_tasks`** | 任务父行，🆕 **六态**（第六态见下）| `status` ∈ `running/waiting_human/paused/completed/failed` · 🆕 `waiting_event` · **`control_req` ∈ `''/pause/stop`（跨进程控制信道本体）** · `owner_instance` · `heartbeat_at` · `resume_count` · 🆕 `await_kind` / `await_ref` / `await_deadline` / `last_viewed_at` |
| 🆕 第六态与四个新列 | **不是本批**（本批只到五态）| 由 [`agent-await-event-design.md`](agent-await-event-design.md) 加：`waiting_event` = 「在等采集跑完」，出口是**第三把 CAS `claim_awaited`**（谓词 `status='waiting_event'`）。🔴 三态**同样不能合并**，理由与 §8.1 第 2 条**同源**（出口不同 = 谁按的按钮不同） |
| **`agent_task_checkpoints`** | 断点快照，`task_id` **唯一** | `payload` = `{messages, steps, tool_names, iters, question, ctx}` |
| **`agent_task_decisions`** | HITL 待决/已决 | `grant_id`（服务端签发，⚠️ **今天只写不读**，见 §8.1）· `status` ∈ `pending/approved/rejected` |
| `agent_turns.task_id` | 轮次 → 任务的子链接 | ⛔ **不是外键**（任务行会被清理，轮次不该被连带删） |
| `agent_turns.max_iters` | **本轮实际**用的轮次上限 | 🔴 `0` = 未知，**刻意不回填存量行**（那些行生成时的配置今天已不可知，编一个会让复盘拿到「看起来精确的错数」） |

### 🔴 为什么 checkpoint 另立新表，而不是塞进 `AgentTurn`

`models/agent.py::AgentTurn` 有一条**刻意的建模决定**：不存工具轮次的中间消息 ——
理由是「历史里若出现 `ToolMessage` 或带 `tool_calls` 的 `AIMessage`，就会有
**没有对应请求的工具结果**混进上下文，模型会把它当成事实」，而
`conversation_store.history()`（跳过 `unfinished` 非空的轮次）正是把内容**回灌给模型**的路径。

⇒ 断点快照**绝不能进 `history()` 的读路径**。新表 + `history()` **一字不改**
= 这条顾虑**结构性不成立**，而不是靠自觉。
判别力由 `tests/test_agent_resume.py::test_a_checkpoint_never_reaches_the_model_history` 承担
（变异 = 让 `history()` 顺带 join 快照表 ⇒ 红）。

### 两条腿必须同构

运行期 `create_all` 可能已经建过表（「重启了新代码但没跑迁移」是常态）⇒ 迁移里全部 DDL
用**自省守卫**包住，且**索引名必须与模型 `__table_args__` 逐字一致**（否则 MySQL 报
duplicate key name）。`agent_turns` 的补列**必须带 `DEFAULT`**。

---

## 3. 执行体：`agent/runner.py` + `agent/control.py`

```
runner.start_task(job, emit)     # 建行 → 登记 → 跑 → 落终态；**调用方 await**（它就是执行体）
runner.begin_resume(job, id, …)  # 抢租约 → CAS → 建 ctx → create_task(_resume)
runner.reconcile_on_startup()    # 启动对账
runner.drain_agent_tasks()       # 优雅停机排干
```

- **登记**：`_TASKS`（进程内注册表，只为取消/收敛，**不做控制**）∪ `_BACKGROUND`
  （`begin_resume` 到 `_execute` 之间那个窗口里的 task —— 漏了它，排干会漏掉刚受理的那条）。
- **终态写入一律 CAS on `owner_instance`**，`rowcount == 0` ⇒ **大声记日志**而不是盲写
  （租约可能因 DBA 改 `wait_timeout` / 中间代理而**静默丢失**）。
- **`_execute` 是 `start_task` 与 `_resume` 的**唯一共用体**** —— 这样「暂停/终止/恢复」
  三条路走的终局逻辑**不可能漂移**。

### 3.1 🔴 控制信号只能走 DB 列（用户决策 1）

`control.py` 文件头把理由写死了：本仓已有一处反例（`crawl/runner.py::request_signal`
用进程内 `asyncio.Event`，拿不到就 409「多副本部署暂不支持跨进程收手」）⇒ agent 这边
⛔ **绝不允许**出现 `asyncio.Event` / 内存标志 / 全局信号表之类的加速通道：
它们会让另一半副本**永远看不到**请求，而失败形态是**静默的**（用户点了暂停、任务照跑、
界面显示「已暂停」）。轮询的每次 SELECT 就是「支持多副本」的**代价本体**。

### 3.2 🔴 那个会静默失效的写法（本批最值得读的一段）

「暂停」= 取消在途的工具调用。取消**之前**必须让被取消的那一方知道
「这是平台主动暂停，不是故障」。直觉写法是 `_PAUSED.set(True)`，**那是错的**：
`loop.py` 的 `asyncio.wait_for` 内部会 `create_task`，而 **task 会拷贝当前 context**
⇒ 在 `cancel()` **之后** `contextvar.set(...)`，那个 task 看到的仍是旧值。
症状 = 暂停能停住，但**每次都误记一次熔断 + 一次配额**。

⇒ 载体必须是 **contextvar 里存一个引用共享的可变对象**（`PauseSignal`）：
`copy_context` 拷贝的是**映射**不是对象，翻 `.hit` 翻的是**同一个对象**。
`new_signal()` 必须在 `run_agent` 启动**之前**调，全程只翻 `.hit`，
⛔ **绝不重新 `set` 一个新对象**。
判别力由 `tests/test_agent_pause.py::test_k2_marks_the_hit_before_cancelling` 承担
（变异 = 把 `mark_hit` 挪到 `cancel()` 之后 ⇒ 熔断计数用例红）。

### 3.3 对账：判据是「**或**」，不是「与」

`status='running'` 的行在启动时收敛，若 **① 它的租约探不到** **或** **② 心跳过期**
⇒ 有断点转 `paused`，无断点转 `failed`。

- ① 是**主判据**，覆盖「正常关机后快速重启」（租约立刻释放、心跳还新鲜）—— 这正是常见形态。
- ② 是**兜底**：半开 TCP 连接下 MySQL 仍认为 advisory lock 被持有，那时心跳是**唯一**
  还看得见的活性信号。（所以 `heartbeat_at` 不是冗余的锁探针。）
- 宽限是**乘数**（`agent_task_heartbeat_s × agent_task_stranded_grace`）而不是绝对值：
  改心跳频率时宽限跟着走，不会出现「心跳调到 5s、宽限还是 90s」那种两处各自调的状态。

---

## 4. 「调用中暂停」（用户决策 2）

### 4.1 四个检查点

| 点 | 位置 | 拦下什么 |
|---|---|---|
| **K0** | 每轮开始前 | 轮次边界暂停 |
| **K1** | 每个工具调用**之前** | 还没发出去的调用（最便宜、无副作用） |
| **K2** | 调用**进行中** | 🔴 **用户要的那一个** |
| **K3** | 工具返回**之后** | 结果已拿到，转 `waiting_human` 的落点 |
| **K3′** | 模型调用返回之后（**仅退化路径**：该轮没有工具调用） | 🆕 计划稿没有 |

**模型调用本身不中途取消**：半截输出无意义且不可重放 ⇒ 暂停在它返回后的**边界**生效。
⚠️ 那个边界**在两条路径上不是同一个点**：有工具调用时是 **K1**（下一轮的第一个调用之前），
退化路径（模型直接给答案、循环要 `break`）下才是 **K3′**。少了 K3′，
「模型调用期间点的暂停」在退化路径上会**落到循环之后的某个尾部边界**，
表现为「任务答完了、界面却显示暂停过」。

### 4.2 竞速（K2）与**顺序契约**

对每个工具调用并发起两个 task：真调用 与 **控制轮询**，`FIRST_COMPLETED` 决定谁赢。
轮询赢 ⇒ **先 `mark_hit()` 再 `cancel()`**，`gather(..., return_exceptions=True)`
吞掉 `CancelledError`，然后抛 `_Paused`（普通 `Exception` 子类，**不与真取消混淆**）。

🔴 顺序是契约，理由见 §3.2。`finally` 里还要补收那个可能已在途的 `tool_task`
（否则是个悬挂 task，`-W error` 下会变成噪音）。

### 4.3 快照存**最终字节**

`steps[].out_final` 是 **已 `_truncate` 且已 `_wrap_untrusted` 之后**的文本。
恢复时**绝不重做后处理**，否则 `untrusted_output` 那类会被**双重包裹**
（`loop.py` 的 docstring 明写「两边都包 = 双重包装」）。
判别力：恢复后 `out_final.count("<untrusted_document") == 1`。

每步另有 `state` ∈ `done / interrupted / interrupted_unknown / pending / **skipped**`
（`skipped` 🆕 只在恢复路径里出现：一次**新的**暂停让尚未恢复的那些行**定格**为「未执行」，
而不是留在 `pending` 里 —— 否则第二次暂停的快照看起来像「还没轮到我」，而事实是那一轮结束了）。

`tool_names` 也存：恢复时工具可能已被平台/空间停用 ⇒ **消失的工具如实告知模型**，不假装还在。

### 4.4 `replayable`（用户决策 3）

| 值 | 调用中被打断 | 恢复时 |
|---|---|---|
| `True` | `interrupted` | **真的重放**（唯一实现 = 重新 `_run_one_tool`） |
| `False`（**默认**） | `interrupted_unknown` | 不重放，喂一条 `tool_call_id` 对齐的 `ToolMessage`：「该调用在平台暂停时被中断，**结果未知**，不要假定它没有发生」 |

🔴 **绝不能用 `side_effect` 代替它**：那个字段是「单纯的回显」，谁都**不许读它做判断**（D24 成文红线），
且它的取值是远端的**自述**。这里要的是**平台侧自己拍的**、可以承担后果的判断。

⚠️ **`sql_query` 的 `True` 依赖 `pipeline.py` Step 7a 永不执行 DML** ——
哪天那个跳过被去掉，这里就变成一个**静默的双写通道**（模型看到的仍是查询结果）。
这条耦合在 `registry.py` 的字段 docstring 里写明，并由
`tests/test_agent_control.py::test_builtin_tools_are_replayable` 钉死取值。

平台侧配置落在**已有的工具级适配 dict**（`mcp_ext/config_store.py` 那批
`enabled`/`data_egress`/`url_fields`/`allow_args`/`deny_args` 同处），**缺键 = False**（fail-closed）。

> 🔴⚠️ **2026-10-01 澄清（别按「缺键 = False」一刀切读）**：上面那句「缺键 = False」**不适用于同一个 dict 里的 `data_egress`** —— 它已退出准入层，**缺键 ⇒ 视为 `business`（含业务数据）**，且**照常装配**。⛔ 别把它读进「fail-closed」那一类；`enabled` / `allow_args` / `deny_args` 那几件缺键仍然是 `False`。见 `docs/archive/ext-view-ia-refactor-prd.md` §9。

---

## 5. 恢复

### 5.1 🔴 上下文重建的**结构约束**

按 `steps` 顺序拼回 `AIMessage(tool_calls=[...])` + 逐条对齐的 `ToolMessage`。
OpenAI 兼容网关要求：**每个 `tool_call.id` 恰好一条 `ToolMessage`**，且**顺序与 `tool_calls` 一致**
—— 不满足会 **400**。

三种状态各自的处置：
- `interrupted`（可重放）⇒ 真重放；
- `interrupted_unknown` ⇒ 「结果未知」；
- `pending` ⇒ 「未执行」。

🔴 **`pending` 不许替模型补跑**：那一轮模型要的四份结果只回来了一份，替它决定「把剩下的补完」
等于**替模型编排** —— 它可能早就不需要那个结果了。如实说「未执行」，让它下一轮自己决定
（代价是一次模型调用，换的是不做主张）。

### 5.2 孤儿快照 **fail-closed**

快照里某轮有 N 个 `tool_calls` 但不足 N 条结果（写坏/被截断），或重复结果，或 `ctx` 缺失
⇒ `SnapshotCorrupt` ⇒ 任务置 `failed` 且 **不发出任何请求**（判据：`llm.calls == 0`）。

### 5.3 两源合并 ctx（业务口径 vs 认证事实）

- **业务口径**（`datasource_id`/`db_name`/`db_names`/`kb_id`/`folder_id`/`enable_masking`/
  `max_rows`/`as_of`）来自**快照** —— 用户在上面看到的那些口径，就是它跑完时的口径；
- **认证事实**（`tenant_id`/`username`/`role`）**一律来自本次请求**
  —— 从上一次请求的快照里恢复身份，等于让一条旧快照带着旧权限复活。

`ctx_from_snapshot(payload, auth)` 是**唯一的合并点**：白名单过滤快照字段后
`data.update(认证事实)`（顺序在后 = 覆盖）。

⚠️ 快照的 `ctx` 是**计划稿里没有的**（§7 偏离 k）：不存它的话，恢复出来的口径会
静默退回默认值 —— 那是「用户选了脱敏，恢复后不脱敏」这一类**无提示的错误**。

### 5.4 🔴 幂等（三层，缺一不可）

1. **CAS**：`UPDATE … SET status='running' WHERE id=:id AND status='paused'` ⇒
   `rowcount==1` 才算赢，否则 **409**。🔴 判定**必须落在 `WHERE` 里** ——
   「先 `get()` 再判 `status` 再写」的形状（`utils/approval_store.py` 就是那样写的）
   **允许两个并发都通过**。
2. **每任务租约单飞**：`agent:task:{id}`，`timeout=0`，抢不到 ⇒ 409、**零状态变更**。
   顺序固定 **抢租约 → CAS → 建 ctx → `create_task`**。
3. **一次性授权**（只 HITL 路径需要）：闸门是**决定行的 `status='pending'` CAS**
   （`task_store.decide`），与 **`claim_after_decision`** 的
   `running AND owner_instance=''` 合成两步。⛔ 计划稿说的 `grant_id` 不是闸门
   （它只写不读，见 §8.1 第 5 条）。两条谓词都**写死在 `WHERE` 里**，分别对应
   「同一件事只能被决定一次」与「同一行只能被一个副本认领一次」。

**早退顺序也是契约**：`load_checkpoint` 在 CAS **之前** ⇒ 「没有断点」这条路径
**零状态变更**（不会出现「CAS 赢了但恢复不了」的半死状态）。

### 5.5 恢复的审计与轮次

- **审计加「恢复提问」前缀**：恢复**必然**产生第二条审计（第一条写在下挂那一次），
  而两次的 `question` 逐字相同 —— 不区分的话超管会以为同一个问题被问了两次。
- **挂起/终止那一次不落轮次**：它没有答案（`answer` 只是半截）⇒
  冒烟判据「暂停再恢复 ⇒ `agent_turns` **只有一行**」成立。
- **恢复后没生成任何答案**（再挂起/触顶/超时/模型失败）⇒ **留住上一次的半截答案**：
  库里那份是用户已经在第一次的流里**看见过**的内容，抹成空串会让刷新后看到一条空白任务。
  判据是「新答案为空」而不是「这次又暂停了」—— 那些降级路径在「该给用户看什么」上完全一致。

---

## 6. 接口

| 方法 + 路径 | 权限 | 状态码 |
|---|---|---|
| `POST /agent/tasks/{id}/pause` · `/stop` | `require_module("agent")` + **所有者作用域** | **202**（`'signalled'` / `'stopped'`）· 409（终态）· 404 |
| `POST /agent/tasks/{id}/resume` | 同上 | **202** · 409（`busy`/`conflict`/`no_checkpoint`/`corrupt`，**四种各自的文案**）|
| `POST /agent/tasks/{id}/decisions/{did}/approve` · `/reject` | 同上 | 200 · 404 · 409 |
| `GET /agent/tasks` · `GET /agent/tasks/{id}` | 同上 | 200 |

- **202 而不是 200**：202 只代表**请求已被受理**（信号写进 DB 了 / CAS 赢了），
  **不代表执行体已经处理完**。给 200 会诱使前端以为「已暂停」。
  ⚠️ `'stopped'`（在 `paused`/`waiting_human` 上当场落终态）**也是 202**：
  让两者状态码不同会诱使前端按状态码分支，写错就是「点了终止没反应」。
- **越权一律 404 不是 403**：作用域写在 `AgentTaskStore._scoped` 的 `WHERE` 里，
  别人的行**从来没有被读进过进程**。403 等于承认这条 id 存在、可被枚举。
- **`grant_id` 绝不回吐**（`GET /tasks/{id}` 里剥掉）：它是服务端签发的一次性凭证，
  交到客户端手里就等于提供了一个「我说我已确认」的 bearer 值 ——
  而本批的红线正是**绝不让客户端自称已确认**（客户端批准用 `decision_id`）。
  ⚠️ 但它**今天只写不读**（没有任何地方拿它做判断）：真正的「一次性」是
  `status='pending'` 那条 CAS。见 §8.1 第 5 条 —— 别把它当现行闸门。
- **`decide` 的 404 / 409 分工**：`(task_id, decision_id)` 组合**存在但非 `pending`** ⇒ 409；
  **不存在 / 不属于本任务** ⇒ 404。CAS 的 `rowcount == 0` 分不出这两者，
  所以失败路径上补一次**只读**探测（没有 TOCTOU 后果：两种结果都只是换一句话，状态早就不动了）。
  ⚠️ 探测**必须带 `task_id`**，否则「别人任务上的决定」会被报成「已决」，等于承认那个 id 存在。
- **`require_permission` 用不上**（`utils/permissions.py` 是普通函数不是依赖）；
  暂停/停止的正当守卫本来就是**所有权**。
- **跨用户 HITL 本批不做**（要做必须新增**独立**权限 —— ⛔ 绝不复用「能配 MCP」那个：
  「能配置外部工具」与「能读业务会话」是两件事）。

`POST /agent/run` 的 `_drive` 改为**委托** `runner.start_task()`；`done` 载荷只**追加**
`task_id`/`task_status`（老前端不读也不坏）。

🔴 **但 SSE 形状并非「一字不动」**（前端批次里改了，见 §7-A）：新增**流的第一帧**

| 阶段 | 载荷 | 说明 |
|---|---|---|
| `task` | `{task_id, task_status, conversation_id}` | 🆕 **不是**终止阶段 —— 唯一目的是把 `task_id` 交给前端 |

理由：「调用中暂停」要的是 `POST /tasks/{id}/pause`，而 `task_id` 在此之前**只出现在终止帧
里**（`paused`/`done`）—— 那两个时刻任务**已经停了**。不加这一帧，模型正跑着的时候前端
**没有 id 可点**，只剩「轮询 `GET /tasks`、按问题原文猜是哪一行」那种**会认错行**的写法
（同一个工具被给出相同入参是常态）。

⚠️ ⛔ **绝不能把 `STAGE_TASK` 加进 `TERMINAL_STAGES`**：加了排干循环会读完第一帧就 `break`
⇒ 客户端拿到一个**立刻结束的空流**。老前端在 if/else 链里静默忽略它 ⇒ 与阶段 1 逐字一致。
`start_task` 的**降级路径**（`task_id == ""`）不发这一帧 —— 与「有任务行才有闸门」同一条边界。

**明确不做**：订阅式 `GET /tasks/{id}/stream`（前端轮询 `GET /agent/tasks/{id}` 就够；
可重连的 token 级流要追加事件表，写放大极大）· `agent_task_events` 表 · 跨用户 HITL。

---

## 7. 🔴 实现相对计划稿的偏离（**逐条**）

> 本仓惯例是把这类偏离写成表（`docs/archive/agent-design.md`、`docs/archive/mcp-skill-design.md` 同款）。
> 这里的每一条都是**实现时才发现**的，不是偏好。

| # | 计划稿说 | 实际做 | 为什么 |
|---|---|---|---|
| a | — | `crawl/locks.py` 只读 `lock_is_held()` | 对账需要「探一次租约」，而既有 `distributed_lock` 是上下文管理器形态 |
| b | 未提 | `agent_tasks.heartbeat_at` 列 + 两条配置（心跳间隔、宽限乘数） | 半开 TCP 下 `IS_USED_LOCK` 仍为真 ⇒ 心跳是对账**唯一**还看得见的活性信号 |
| c | 对账判据「与」 | **「或」** | ① 租约空 ② 心跳老，任一成立即收敛。① 才是主判据（正常快速重启的形态） |
| d | — | `control.mark_hit()` 单独成函数 | 顺序契约（§3.2）需要一个**唯一**的翻旗点，散在循环里迟早有人写反 |
| e | — | `task_store._now()` 单点 `noqa: DTZ005` | 全仓时间列都是 naive 秒级；豁免写在**一处**，而不是 12 个调用点各写一遍 |
| f | K2 只记状态 | **K2 必须同时写行状态** | 只记 `state` 的话，恢复时那一行的 `ok/elapsed_ms` 无处可考 |
| g | K0–K3 | 新增 **K3′**（模型调用返回后） | 计划稿的「模型调用不中途取消」否则会变成「这段时间点暂停没反应」 |
| h | 快照 `{idx, tool, args, state, out_final}` | 还有 `iter`/`slot`/`id`，且 `done` 行带 `ok`/`elapsed_ms` | 恢复要**回填 trace**；缺 `ok` 会把「成功」读成「失败」（那是编造一个结论） |
| i | `_race_tool_call` 竞速 | `finally` 里补收在途 `tool_task` | 否则悬挂 task；`-W error` 下变噪音 |
| j | 一轮 3 个调用、第 2 个前暂停 ⇒ `len(steps)==1` | **记录全部 `pending` 行** | 「剩下两个从未被调用」这件事必须**在快照里可见**，否则恢复时无法重建那条 `AIMessage`（网关会 400） |
| **k** | 快照只有 `messages`/`steps`/`tool_names` | **新增 `ctx`** | 不存 ⇒ 恢复后口径静默退回默认值（「用户选了脱敏，恢复后不脱敏」） |
| l | — | step 行 `ok`/`elapsed_ms` + 恢复时**回填 trace** | 复盘要看到「这一轮调了什么」，而 `AgentTurn` 刻意不存工具轮次 |
| m | — | 新增 `STEP_SKIPPED` 与 `SnapshotCorrupt` | 前者：第二次暂停要让未恢复的行**定格**；后者：fail-closed 需要**一个可识别的异常类型**（不能靠 `KeyError`） |
| n | — | `_append_trace` 统一 trace 生成 | trace 有两处生产者（正常轮 / 恢复回填），两份实现必然漂移 |
| **o** | 端点 10 个（下限 10） | **11 个**（下限 11） | 计划稿把 pause/stop 数成**一个**；表里实际是 4 老 + 7 新。按实际个数写，`MODULE_GATE_FLOOR` 里留了完整交代 |
| p | HITL 在 §4.3 有一整套（含 `agent_tasks.grant_id` 列） | 第一段只落旗标与端点；**循环那一段后来补上了**（见 §8.1） | 计划稿引用的 `agent_tasks.grant_id` 列**并不存在**（grant 落在 decision 行上）⇒ 那一段要先重新设计，所以分两步落 |
| q | — | 恢复的审计文案加「恢复提问」前缀 | 见 §5.5 |
| r | — | `drain_agent_tasks` 取 `_TASKS ∪ _BACKGROUND` | 漏 `_BACKGROUND` ⇒ 排干会漏掉「刚受理、还没进 `_TASKS`」那一条 |
| s | 空答案兜底「只在再暂停」 | 放宽到**所有空答案降级路径** | 再挂起/触顶/超时/模型失败在「该给用户看什么」上完全一致 |
| t | 「端点立刻 202」 | 代码初版**漏了** `status_code=202`（返回 200） | 已修：三处路由都显式 `status_code=202`；用例逐条钉死（变异 = 去掉 ⇒ 红） |
| **u** | 批准 = 「decision 行 CAS + task 行 CAS」两步 | **第二步单独成一次认领**（`claim_after_decision`，谓词 `running AND owner_instance=''`），由**端点**在返回前调 `runner.begin_after_decision` | 起执行体是另一个协程，塞不进 SQL 事务；且 `claim_resume` 的 `paused` 谓词**不能放宽**（放宽 = 幂等被打穿）⇒ 只能另立一个精确谓词 |
| **v** | 未提 `decide` 要动 `owner_instance` | `decide` 在改状态的同时**把 `owner_instance` 置空** | 不清空的话上一任副本的名字还留在列上 ⇒ 新执行体认领失败 ⇒ 任务停在 `running` 而**没有任何人在跑它**（界面显示「运行中」，`stop` 也只能往没人读的信号列里写）。顺带这也让崩溃窗口可收敛 |
| **w** | 恢复路径只有 `interrupted` 一档要处置 | 新增 `STEP_AWAITING` + 行上的 `decision_id` | 复述「批准 ⇒ 重放」需要知道**停在哪一条决定上**；而 `decision_id` 存在快照 JSON 里 ⇒ **零迁移**（`_snapshot_payload` 是唯一定义处） |
| **x** | — | 「决定落了但接不上执行体」回 **200 + `resumed:false`** | 决定真的落了；回 5xx 会让客户端以为没落而反复重提（第二次是 409，用户看到的是「重复提交」这种假故障）。种子由 `reconcile_on_startup` 兜 |
| **y** | 未提 waiting 期间的控制请求 | `waiting_human` 上 `stop` 当场落终态、`pause` 成为**死信号**（由 `decide` / `claim_after_decision` 两处清空收口） | 等待期间没有执行体在轮询 ⇒ `pause` 无人消费；而**拒绝它**会让用户以为按钮坏了。先写后清 = 既接受这次点击、又不让恢复后一秒又停下 |
| **z** | — | `loop.py::controllable` 提到**恢复分支之前**定义 | 恢复分支要用它决定「要不要去读人工决定」；放到底下就是一条只在恢复路径上触发的 `UnboundLocalError`（本批真踩到过） |

### 7.1 前端批次（阶段 2 收尾）的偏离

> 前端那份计划稿是「只加界面、不动后端」。下面两条**动了后端与既有缺陷**，都是动手时才发现的。

| # | 计划稿说 | 实际做 | 为什么 |
|---|---|---|---|
| **A** | 「SSE 形状一字不动」 | 🔴 `runner.start_task` 增发**首帧** `task` | 没有它，「调用中暂停」**没有按钮可点**（`task_id` 此前只在终止帧里）。详见 §6 |
| **B** | 只加界面 | 🔴 顺带修了 `ExtView.save()` **静默抹掉** `needs_approval`/`replayable` 的既有缺陷 | `_norm_skill` 是严格 `is True`，而 `save()` **每次提交整个 `skills` 列表**、字段来自一份显式列举 ⇒ 少一个字段 = 那个闸门**悄悄回到 fail-closed 默认**，界面还显示「✅ 已保存」。**四处必须同改**：`ExtView.skillFromApi` / `save()` 载荷 / `ExtSkillForm._init` / `submit()` |
| **C** | — | 任务卡抽成 `TaskCard.vue` **唯一**一份渲染实现 | 同一条任务要在「对话」与「任务」两屏都画；抄两份必然漂移（本仓既有教训） |
| **D** | — | 轮询的**第一跳立即**（`setTimeout 0`，不是等一个 `interval`） | 调用方都在「状态刚变了」那一刻起轮（收到 `paused` 帧 / 流断了），手里那张卡是**帧里那点字段拼的** ⇒ 等一个间隔会让一条 `waiting_human` 的任务显示着「等你确认」却**没有批准按钮**。⚠️ 不能用同步 `tick()`：调用方是在本函数**返回之后**才把停止函数记进表里，同步跑完顺序就反了 ⇒ 表里留下一条**已经结束**的登记 ⇒ `watchTask(id)` 见「已经在轮」就早退 ⇒ **那条任务再也不会被轮询** |
| **E** | 未提断连后的处置 | 流断了但**没有终止帧** ⇒ 前端接手轮询那条**仍在跑**的服务端任务 | §1.1 已实测「断连不取消」；阶段 1 里它只是「不可见、不可控的孤儿」，现在它至少**看得见、停得掉**（它照样花着钱、落着库） |
| **F** | — | 202 之后**绝不重画消息流**；只在 `completed` + 同线程 + 未在发送时才 reload | 202 时任务**还在跑**，重画会把气泡抹掉；而 `stop` 那一次**不落 `agent_turns` 行** ⇒ 无条件重画会让用户的提问**凭空消失** |
| **G** | — | `waiting_human` **不渲染「恢复」按钮** | 恢复端点的 CAS 谓词写死 `status='paused'`（§8.1 第 2 条）⇒ 给了按钮等于「让一次**没有人批准过**的高危调用被放行」的第一眼入口，且点下去只会 409。⛔ 别为「少一个按钮」把两者合成一个「继续」 |
| **H** | — | 🔴 轮询的 `onEnd` 分**三档**，`err.reason` 是契约：404 = **唯一**能断言「它不在了」的一档；`timeout`/`unreachable` **只说明这一路轮询停了** | 自审时发现的真缺陷：一条 `waiting_human` 的任务**天生**会等人等到 20 分钟超时，而初版把超时与 404 一样当「没了」处理 ⇒ 界面**对着一条还挂着待决项的任务**说「查不到了」，并把那张**带「批准」按钮的卡**从对话里抹掉（服务端那条调用还在等人点头）。这一档必须留着卡片，措辞只到「自动刷新停了」为止 |
| **I** | — | 🔴 修 `.chat-col` **缺 `min-height:0`** —— 冒烟时「输入框凭空消失」的**根因** | 归属 `1ba4c99`/v0.116.0（阶段 1 加轨迹面板时引入的 `.chat-col` 包装层），**不是本批**；本批新加的 `.chat-tasks` 排在输入框上方，把这个潜伏的坑踩响了。机理：`.chat-col` 在**纵向** `.chat-wrap`（「对话」屏）里是 flex item，`min-height:auto` 解析成**内容最小高度** ⇒ 消息流一长（或有几张待决卡）它就不再压缩内层、而是**自己长高**越过容器，由 `.main{overflow:hidden}` 把排在最后的 `.composer` 裁到视口外 —— **不报错、不留滚动条**。🔴 **为什么读代码读不出来**：同一份数据在「执行轨迹」屏**完全正常**（那一屏 `.chat-wrap.with-trace` 是横向 flex，高度由 `align-items:stretch` 给定）⇒ **两屏表现相反，别按那一屏下结论**。证据（无头 chromium 实测，非推理）：1440×900 下「对话」屏注入 2 轮对话 + 3 张待决卡 ⇒ `.composer` 是 `top=1196 / bottom=1302`（视口 900）且正中 ``elementFromPoint`` 返回 `null`。变异：加 `.chat-wrap{overflow:hidden}` **不修**（仍 1302）；改成 `.chat-col{min-height:0}` 四个变体**全部回到 900** |

---

## 8. 本设计**没有**做到的事（如实写，别当待办已清）

### 8.1 ✅ HITL 的 producer **已接线**（此条曾是本批最大的诚实缺口 —— **已翻案**）

`ToolSpec.needs_approval=True` 现在**真的会停下来**：K1′ 闸门落一条待决行、把这一步记成
`STEP_AWAITING`（快照里带 `decision_id`）、任务转 `waiting_human`；批准 ⇒ 从断点**重放**
这一次调用（与 `interrupted` 逐字同路），拒绝 ⇒ 回一条「被用户明确拒绝、别重试」的
`ToolMessage`。唯一实现：`loop.py::_needs_approval` / `_stop_for_approval` /
`_prepare_resume` 的 `awaiting` 分支；`runner.begin_after_decision` + `claim_after_decision`
是「决定落了之后由谁起执行体」那一段。

**接线时才发现、值得单列的几件事：**

1. 🔴 **闸门在 K1（`raise_if_requested`）之后**：已经请求暂停的任务不该再产生一条待决行，
   而这一步还没发出任何请求 ⇒ **被拦下的调用可证明无副作用**。
2. 🔴 **`paused` 与 `waiting_human` 的两个出口不能合并**：界面上两者都是「停住了」，
   但恢复端点的 CAS 谓词写死 `status='paused'` ⇒ 拿恢复端点**取不出**待决任务。
   合并的后果是**一次没有人批准过的高危调用被放行**（把待决任务推回 `running`）。
   🆕 **这条纪律后来被第三个状态再次验证**：`waiting_event`（等采集跑完）是
   **第三把彼此不可合并的钥匙**，合并的后果是「放行一次**采集还没跑完**的任务、
   模型拿到一个不存在的采集结果」—— 比现状（诚实地没等）更坏，因为那是**编**。
   见 [`agent-await-event-design.md`](agent-await-event-design.md) §2.1。
3. 🔴 **「决定落了」与「接着跑」必须分两段**（`decide` 一个事务 + 端点一次 CAS）：
   起执行体是另一个协程、另一条调用栈，SQL 事务里等不了它。崩溃窗口的残留形态
   （`running` + 无主 + 租约空）由 `reconcile_on_startup` 收敛，而不是卡在 `running` 骗人。
   ⚠️ 因此**决定接口在「接不上执行体」时回的是 200 + `resumed:false`**，**不是 5xx**：
   决定真的落了，5xx 会让客户端以为没落而反复重提（第二次就是 409）。
4. ⚠️ **闸门只在「有任务行」时生效**（`controllable`）。唯一例外是
   `runner.start_task` 的**降级路径**（任务行建不出来 ⇒ `task_id=""`）—— 那条路上
   标 `True` 等于没标。这是有意的降级，但**拿它当安全边界的人必须知道这个边界**。
5. ⚠️ **`grant_id` 落地成了「只写不读」**（见 §6）：真正的「一次性」由
   `status='pending'` 那条 CAS 承担，grant 是给**跨用户 HITL** 预留的凭证位。
   ⛔ 别把它当现行闸门，也别因为没人用就顺手删列。

🔴 **它仍然不是平台的准入闸门**：平台侧六道闸门（启用开关 / 数据出境 / `url_fields` /
`allow_args`+`deny_args` / 熔断 / 配额）才是准入。这道是**给用户自己加的**一层额外确认，
⛔ 别把安全论证建立在它上面。

### 8.2 多副本下**仍未解决**的（已写进 [`deploy.md`](../deploy.md) §「已知限制 · 任务控制」）

1. **进程内状态各副本各说各话**：熔断计数、`loader._CACHE`、`tenant_mcp_ext` 的 45s 缓存
   （且 fail-open）。恢复请求落到**另一个**副本时，装配出的工具集与熔断状态可能与挂起时不同。
   🔴 **熔断状态无法对账** —— 它压根没落库。设计上只能做到「不假设它们相同」。
2. **每个在跑任务多占一条 MySQL 连接**（租约用独立 `NullPool` 引擎，刻意的：
   `pool_recycle`/`pool_pre_ping` 会在持锁期间静默回收连接 ⇒ 丢锁）。

### 8.3 其它

- **暂停不减少数据库压力**：`sql_query` 走 `run_in_executor`，取消只是不再等，
  线程跑完为止、连接照占 ⇒ 「调用中暂停」的收益是**纯 UX**。
- **被取消的写工具到底有没有落到第三方，原则上不可知**。设计只承诺「如实告诉模型结果未知」，
  **不承诺「没副作用」**，也不承诺测得到。
- ✅ **挂起延迟的第三态已落**（曾写「前端批次未开始」）：`TaskCard.vue` 的状态表
  把 `running + control_req='pause'` 渲染成**「暂停中…」**、`'stop'` 渲染成**「终止中…」**
  —— 判据是服务端回读的 `control_req` 列，**不是**本地的乐观猜测。
  202 = 「请求已受理」，界面**绝不**据此改状态（§6 那三条调用方契约写在 `stores/app.js`）。

### 8.4 前端批次之后**仍然**敞着的（如实写）

1. 🔴 **「恢复之后又失败」的任务没有任何历史面**。它不在 `/agent/tasks`（那只回**非终态**），
   而 `stop` / 触顶 / 模型失败那次**不落 `agent_turns` 行**（阶段 1 的口径）⇒ 它的
   `unfinished` 理由**只在那一次看着流的会话里可见**，刷新即失。
   ⛔ 别把「任务屏能找回它」当成历史面 —— 那是两个不同的东西。
   （要补就得给终态任务一个入口，或让失败轮次也落 turn；两者都改阶段 1 的口径，故不在本批。）
   🆕 **2026-09-28 部分收口**：`GET /agent/tasks/{id}/trace` + 任务屏的轨迹折叠区已落地
   （`agent-task-trace-replay-design.md`）⇒ **数据已经取得到**（`interrupted_snapshot` 那半段
   正是为这一条造的），**缺的只剩一个会列终态任务的屏**。⛔ 该端点回这类任务时 `turns` 是 `[]`，
   所以「按任务回放逐轮」在这条路径上仍然复现不出东西。
2. ✅ **`AgentTurn.task_id` 这一列现在有读面了**（2026-09-28）：`conversation_store.turns_by_task()`
   + `GET /agent/tasks/{id}/trace` + 任务屏的轨迹折叠区。
   ⚠️ 但**在读面上仍近乎不可达**：任务屏只列非终态任务，而非终态任务从不落轮次行
   （`runner.py:222-235`）⇒ 今天没有任何一张卡能渲染出 `turns`；真正按任务看逐轮**仍然**要等
   阶段 3 那个会列终态任务的界面。⚠️ 阶段 1 的驾驶舱依旧按会话看。
3. **前端批次只覆盖 `frontend-agent/`**：门户（手写页、无构建）没动。

---

## 9. 验证

**定向回归（一字不改仍绿）**：`test_agent_*`（全部）· `test_mcp_ext_*`（全部）·
`test_module_routes_coverage.py` · `test_mcp_import_boundary.py` · `test_cost_*`。
HITL 接线那一批另起 `tests/test_agent_approval.py`（17 条：闸门位置 / 批准重放 /
拒绝不执行 / 决定缺失 fail-closed / 决定表的读面 / 认领 CAS / 三个端点）。
⚠️ `tests/test_agent_resume.py` 的 `_FakeTaskStore` 因此补了一个 `decision_statuses`
—— **循环层的 store 契约从两个读面长到三个**，假 store 少一个方法就是一堆 `AttributeError`。

**变体验证（本仓铁律：没红的用例是空用例）**：本批对 14 处实现各做一次定点破坏，
逐条确认对应用例**变红**；HITL 接线又对**另外 16 处**各破坏一次。
其中有判别力的几处：

| 变异 | 该红的用例 |
|---|---|
| 路由去掉 `status_code=202`（暂停 / 恢复） | 端点层 202 用例 ×2 |
| `GET /tasks/{id}` 回吐 `grant_id` | 「grant_id 不泄给客户端」 |
| `active()` 不筛终态 | 「列表只回非终态」 |
| `decide` 丢掉 `task_id` 匹配 / 丢掉 `pending` 谓词 / 不区分 404 | 三条决定用例（各红一条） |
| `request_control` 不再当场落终态 / 终态不再 409 | 两条停止用例 |
| `claim_resume` 谓词放宽成 `IN ('paused','running')` | 幂等 CAS 用例 |
| `begin_resume` 跳过断点检查 | 「没有断点 ⇒ 409 且**不改状态**」 |
| `_scoped` 丢掉用户名作用域 | 「别人的任务处处 404」 |
| `history()` 顺带 join 快照表 | 「快照永不进模型上下文」 |
| `_execute` 不保留上一次的半截答案 | 「再挂起也留住半截答案」 |
| **K1′ 闸门挪到调用发出之后** | 「被拦下的调用可证明无副作用」（假工具计数器） |
| **K1′ 闸门挪到 K1 暂停检查之前** | 「已经请求暂停的任务不再产生待决行」 |
| **`claim_resume` 谓词放宽到含 `waiting_human`** | 「恢复端点取不出待决任务」 |
| **`claim_after_decision` 去掉 `owner_instance=''`** | 「不许抢已认领的行」 |
| **`abandon_unclaimed` 去掉同一个谓词** | 「不许杀已被认领的行」 |
| **`decision_statuses` 去掉 `tenant_id` 过滤** | 「决定表按任务读且带租户」（**靠直接播种一条别租户的诱饵行**才判得出来） |

**测不到的（诚实清单）**：生产真实断连（中间有 nginx/网关/移动网络，可能有第三种终止路径）·
MCP SDK 的 anyio 清理在所有版本/传输下都界内完成 · **真进程被 SIGKILL**
（crawl 也是同一个洞，只能照「插一条残留行 + 跑接管」的水平做）·
`IS_USED_LOCK` 对「死进程半开 TCP 连接」的判断准确性（所以心跳兜底必须与它同时存在）·
被取消的写工具是否真的落到了第三方 · **长期驻留任务的连接/内存泄漏（只有 soak 能说）**。

**CI 闸门**：`scripts/lint-diff.sh` 是**按文件增量**的 —— 第一批 `ruff` 对所有改动文件
0 新增、`mypy` 627 → 627（95 文件，多 checked 3 个 = 三个新模块，**零新增错误**）。
HITL 接线后重跑同口径：`ruff` 0 新增 —— ⚠️ **新用例的红是跑两遍才拿到真结果的**：
第一遍 `mypy`/`ruff` **不在 PATH 上**，脚本把「两个空计数」判成了通过（
`grep -c` 对不存在的输出返回 0）。挂上 `.venv/bin` 才亮出 `tests/test_agent_approval.py`
的 3 条（未用 import / `DTZ005` / `PLR0402` 别名 import），修完再跑仍 `mypy` 627 → 627。
🔴 **别把「脚本说通过」当成跑过了** —— 先确认工具真的在 PATH 上。
（`mypy` 只扫 `src/octoever/`，所以新用例文件不进 checked 集，多出来的 3 个仍是三个新模块。）
⚠️ `alembic/versions/` 不在该脚本的扫描范围（`grep -E '^(src|tests)/'`），
新迁移沿用 alembic 模板的 `Union` 写法（全仓 35 个迁移同款）。

**前端批次后重跑同口径**：`ruff` 0 新增（⚠️ `tests/test_agent_api.py` 那 **3 条存量**
—— `I001`/`RUF012`/`F401` —— 曾经敞着；**2026-09-28 已修掉**，见下）· `mypy` **627 → 627**。

🔴 **行号纠正（2026-09-28 实测）**：上面这行原文写的是「都在 596–623 行」——
**实测是 633 / 647 / 660**（同一段既有用例，文件在中间长过）。改这条不是洁癖：
本仓已经记过「**部分过期比全过期更险**」——一个差了三四十行的定位，下一个人照着去找
会先怀疑自己找错了文件。修法照 `scripts/lint-diff.sh` 的口径（只增不减 ⇒ 修掉是下降，必放行）：
`I001`/`F401` 走 `--fix`，`RUF012` 手改成**实例属性**（与同用例里 `_Req` 的形状一致，
也省一次 `ClassVar` 导入）⇒ 现查 `ruff check --ignore=E501,F841 tests/test_agent_api.py`
= **All checks passed**。

🔴 **本批改了 `frontend-agent/` 源码 ⇒ 触发 dist 硬闸**：必须 `npx vite build` 重新构建
并**点名提交产物**（`src/octoever/static/agent-dist/index.html` + 新的内容哈希 bundle
`js/index.DVVgpvyE.js` + 被 `emptyOutDir` 删掉的旧 bundle `js/index.C3zYUdbK.js`）。
⚠️ 这一行原写的**新** bundle 名 `js/index.DUnJCNTh.js` 是**中间某次构建**的产物名，
从未进过提交 —— 真产物以 `src/octoever/static/agent-dist/js/` 下**实际存在的那个**为准。
⚠️ `static/css/agent.css` 是**手写**的（不在 vite 产物里），改完即生效、不进闸门
—— 但**要一起提交**（§7.1-I 那条修复就在这个文件里，且**只需刷新浏览器**，
不用重启 :8000）。

## 10. 部署

🔴 **有迁移**：`alembic upgrade head`（**哈希现查** `alembic heads`，本批是 `bb22cc33dd44`；
别写死、别 grep 全目录）。运行期有懒补表，忘了也起得来，但**配额/对账会不对**。

🔴 有 `.py` 改动 ⇒ **请重启 :8000**（无 `--reload`，绝不自己杀）。
⚠️ 前端批次新增了首帧 `task`（§6）⇒ **这次重启不是可选的**：不重启就没有那个 id，
界面上的「暂停/终止」按钮不会出现（旧进程照常服务，只是没有按钮）。

**人工冒烟 · 现在可以**在智能调度 `/agent` 界面里点着走**（重启 :8000 之后）：

⚠️ **第 0 步（每次都要）**：**硬刷新一次浏览器**。本批改的 `agent.css` 是静态文件、
改完即生效（`?v=` 由 mtime 驱动），但**不刷新就还是旧样式** ——
2026-09-24 冒烟时那句「对话界面看不到输入框」就是它（§7.1-I）：旧 CSS 里
`.chat-col` 缺 `min-height:0`，消息流一长输入框就被裁到视口外（无报错、无滚动条）。
刷新后若仍看不到，先按 §7.1-I 的两条**判据**分：① 那一屏是「对话」还是「执行轨迹」
（后者结构上不会犯这个错）；② `elementFromPoint` 打不打得中 `.composer`。

① 起一个长任务 ⇒ 首帧把 `task_id` 交给前端 ⇒ **气泡下面立刻有「暂停 / 终止」**
（⛔ 别用「按问题原文认行」的写法核对，见 §6）；
② 点暂停 ⇒ 按钮变**「暂停中…」**（`control_req='pause'` 的服务端回读，不是本地猜测）
⇒ 走到检查点后转「已暂停」 + 快照落库；
③ 点恢复 ⇒ 继续跑完，**且 `agent_turns` 只有一行**；
④ 连点两次恢复 ⇒ 第二次 409、工具只被调一次；
⑤ 点终止 ⇒ `failed`（⚠️ 这一次**不落 `agent_turns`** ⇒ 刷新后那条提问不会再出现，见 §8.4-1）；
⑥ 刷新页面 / 切到「任务」屏 ⇒ **那条没走完的任务找得回来**（「任务」屏只列非终态）；
⑦ 起一个会撞上 `needs_approval` 工具的任务 ⇒ 任务卡显示**「等待你确认」**并**就地列出待决入参**
（`<pre>` 纯文本，⛔ 绝不 `v-html`）；**批准** ⇒ 从断点继续跑完；**拒绝** ⇒ 模型收到
「被用户明确拒绝、别重试」并换条路走。⚠️ 界面**不会**给 `waiting_human` 渲染「恢复」按钮（§7.1-G）。
⑧ 重启 :8000 ⇒ 对账把残留 `running` 收敛成 `paused`（有快照）/`failed`（无）。

**前置（⑦ 需要）**：先有一条 `needs_approval` 的能力包 —— 它在
**`/agent` → 「外部工具」** 屏（`ExtView.vue`，后端 `GET/PUT /api/v1/admin/mcp-ext`）里，
⚠️ **不是**「可用能力」屏（那是模型侧的只读清单）。勾上「需要人工确认」并**保存** ——
🔴 这个复选框是本批补的（§7.1-B：此前**保存一次就会被静默抹掉**，界面还显示「✅ 已保存」）。
没有真实外部服务时可用 `scripts/dev_fake_mcp_server.py`（假 MCP 服务 + 调用计数，
「拒绝之后它一次都没被调过」的第一手证据在那里，那份文件的 docstring 列了平台侧要配的三处）。
