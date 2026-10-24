# 智能调度（Agent）

一句话：让模型在一个受控循环里自己决定调哪个工具、调几次，最后给出一份带证据的答案。

它是四个业务模块之一（问答 / 提取 / 采集 / 智能调度），有自己的端点前缀 `/api/v1/agent`，能被模块开关整体关掉（`require_module("agent")`）：关掉后入口消失、接口 403、页面空态。工具按四个桶装配：`nl2sql` / `crawl` / `extraction` / `agent`。

> 读法：本文只做压缩，不新增判断。数字、状态名按各设计稿原文；同一件事在不同稿里演进过的，写成「当时 → 现在」。两稿结论冲突的地方不擅自裁决，直接并列（典型一处见 §3 成本归属）。

## 1. 运行时

### 1.1 一次问答的骨架

- 入口 `run_agent`（`agent/loop.py`，主循环 4149 行）。每轮：拼 `messages` → `llm.bind_tools(tools).astream(...)` → 收 `tool_calls` → 逐个执行 → 结果回填 → 下一轮。
- `messages[0]` 的拼装顺序是定死的：`_agent_sys_prompt` → `_tool_catalog` → `scenario_text` → `flow_text` → `_ROUND_NARRATION`。工具目录在运行时拼，不属于可编辑提示词。
- 结构约束：每个 `tool_call.id` 恰好一条 `ToolMessage`；`messages` 后半段只允许追加；能改的只有「某条消息的 `content`」或「整条 `messages[0]`」。这条约束把「删最老消息」这类省 token 的办法直接堵死。
- 工具执行有 6 个检查点：K0 每轮开始、K1 每次工具调用前、K1′ 人工确认放行后、K2 调用中、K3 工具返回后、K3′ 模型返回后（只在降级路径上用）。
- 恢复时把快照与当前请求合并：业务值取快照，身份事实（租户 / 用户 / 角色）永远取当前请求；唯一合并点是 `ctx_from_snapshot(payload, auth)`。

### 1.2 预算与超时

默认值和租户可调区间（值以 `config.py` 与路线图为准）：

| 键 | 默认 | 区间 / 说明 |
|---|---|---|
| `agent_max_iters` | 15 | 租户 0–30；下限 `MIN_AGENT_ITERS=1`；历史 4→5→8→15 |
| `agent_total_timeout` | 750s | 租户 30–1200；历史 240→300→750 |
| `MIN_SECONDS_PER_ITER` | 25s | 预算换算用；`30×25=750` 是 30 轮与 1200s 的硬约束 |
| `FALLBACK_ABORT_MS` | 810_000 | 默认超时 + 60s，前端兜底 |
| `agent_tool_output_max` | 12000 字符 | 单条工具结果上限；截断下限硬夹 `max(1000, …)` |
| `agent_context_turns` | 3 | 回灌历史轮数 |
| `agent_context_answer_max` | 1000 | 单条历史答案截断 |
| `agent_context_input_max` | 48000 token | 0 不等于关；越界在读侧不夹取 |
| `agent_tool_retry_max` | 1 | 最多两次尝试 |
| `agent_tool_trip_after` | 3 | 工具级熔断阈值 |
| `agent_face_trip_after` | 2 | 工具面级熔断阈值 |
| `agent_tool_mcp_timeout` | 30s | 按 `mcp__` 前缀命中，外部工具不继承 KB 的旋钮 |
| `agent_await_deadline_s` | 900s | 挂起等待上限，超期自行唤醒 |
| `agent_presence_window_s` | 60s | 判定「人在不在」的窗口 |

- 超时不抛 500：返回已完成证据 + 明确「未完成」说明，SSE 仍然发 `done`。单工具超时把错误回喂模型，其余工具照跑。
- 预算是硬闸：剩余时间不足一次超时上限就不重试，并如实写「本次任务剩余时间不足，未重试」。
- 恢复时墙钟重开，轮次预算接着算（挂起前 2 轮、唤醒后完成时 `iters=3`，实测过）。

### 1.3 九条终止分支

| 分支 | 去向 | 备注 |
|---|---|---|
| 轮次耗尽 | `completed` + `unfinished=iters_exhausted` | `loop.py` 3963–3967 |
| 总超时 | `completed` + `unfinished=timeout` | 不抛 500，照发 `done` |
| `_Paused`（暂停/停止/审批/等待） | 交 `_emit_terminal` 分档 | 四档见 §1.4 |
| 正常完成 | `completed` | 有答案、无未完成标记 |
| 模型调用失败 | `completed` + `unfinished=llm_error` | 宽 `except` 兜住 |
| 审批不可用 | `waiting_human` | `ApprovalUnavailable` |
| 等待外部事件 | `waiting_event` | 挂起，不进终态集 |
| 进程取消 | `failed` | `runner.py` 的取消路径 |
| 快照损坏 | `failed` | `SnapshotCorrupt` |

- 终止只有唯一收口 `_emit_terminal`（`runner.py`）。任何新终止档必须同时改 `control.py` 的 kind 取值集与 `runner.py` 的分档；只加抛点会静默掉进 `else` 变成 `paused`，界面出现「恢复」按钮去放行一个平台判定不该继续的任务。
- `TERMINAL_STATUSES` 只有 `{completed, failed}`。超时与触顶在服务端状态上就是 `completed`，前端不能拿 `status != 'completed'` 当「还在跑」。

### 1.4 六态、三把 CAS 与租约

- 六态：`running` / `waiting_human` / `paused` / `completed` / `failed` / `waiting_event`。第三态之后不再新增。
- 三把窄 CAS：`claim_resume`（`status='paused'`）、`claim_after_decision`（`status='running' AND owner_instance=''`）、`claim_awaited`（`status='waiting_event'`，刻意不带 owner 条件——挂起任务不在任何副本的 `_TASKS` 里，带上就永远醒不过来）。三态不能合并，谓词也不能放宽成一个 `IN (...)`，出口不同。
- `finish` 也走 CAS；`rowcount==0` 要大声告警并丢弃这次过期写入，不能静默覆盖。
- 租约是 MySQL `GET_LOCK`（超时 0），不是 Redis、不是内存表。启动对账的判据是「租约不在 **或** 心跳过期」；等待收敛器 `sweep_awaited` 刻意不加分布式锁（幂等靠 CAS）。
- 幂等三层：WHERE 里的 CAS、`agent:task:{id}` 租约（`NullPool`）、决定只生效一次的 CAS。`grant_id` 从不回给客户端，一次性由 `status='pending'` 的 CAS 承载。
- 控制信号只走数据库列 `control_req` + 执行体边界轮询，绝不用进程内 `asyncio.Event`。多副本下进程内事件必坏，还会静默漏掉三处终局（崩溃残留接管、stale 清扫、失败收尾）。
- 11 个任务端点；暂停/停止/恢复回 202。越权一律 404 不是 403（403 等于承认 id 存在，可枚举）。

### 1.5 挂起与唤醒

- 挂起点**两处**：主循环，以及恢复入口（`_prepare_resume` 之后、`asyncio.timeout(total_timeout)` 之前）。少一处，真实链路就覆盖不到——`crawl_run` 恒需人工确认，每次都由恢复入口放出来。
- 挂起时机必须在拿到工具结果之后；挂在调用前等于采集压根没跑。
- 唤醒由 `agent/awaiter.py::sweep_awaited` 轮询（15s）：`success/partial/empty` 唤醒，`error` 已布防重试继续等、无重试唤醒，`cancelled` 唤醒，`paused/running/行不存在` 继续等，`continuous=1` 永不唤醒。
- `next_retry_at` 判真假不判 `is not None`（探测器可能写成空串）；`continuous` 与它必须在读 `status` 之前判。
- 「人在不在」服务端查不到：uvicorn 的 `send()` 断连静默 return，不抛也不取消任务。所以 `POST /viewed` 必须 POST（GET 会被轮询/预取/缓存重放），`last_viewed_at` 为 `NULL` 判不在场、朝「推」的方向偏。前端 `PRESENCE_MS=15s`、`IDLE_MS=60s` 与服务端 60s 是一对不变式，要一起断言。
- 通知是支线：`notifier` 只递信封、不做判定、永不抛；`finish` CAS 成功后才发；慢半用 fire-and-forget 且持强引用（裸 `create_task` 可被 GC）。通知失败绝不反噬终局。
- 站内与站外同源：同一道闸、同一个在场判据，要么都出、要么都不出。只在「这一轮确实被某个等待的终局唤醒过」时才发，判据 `out["awaited"]` 用 `isinstance(..., dict)` 不是 `bool(...)`。通知正文先放系统看到的事实（工具轨迹），再放模型说的话。
- `waiting_human` 绝不告诉模型任何入参（连工具名都不给）；终止之后不许说「后台执行中」，`cancelled` 必须是「它不会有任何后续结果了」。`/skip-wait` 绝不取消那条 crawl run。

### 1.6 重试与熔断

- 工具失败不是异常，而是一条正常结果。重试只判四个出口：工具名不存在（不重试）、闸门显式拒绝（不重试）、超时（重试）、handler 异常（看 `is_transient`）。
- 三重门同时成立才重试：G1 `replayable=True`、G2 暂时性错误或超时、G3 平台没有暂停请求（`control.pause_hit()`，判 `.hit` 不判 `current() is not None`）。
- 退避固定 0.5s ± 0.25s 抖动，且必须先检查暂停再睡；写成「先 sleep 再重试」会忽略暂停。重试包装不许 `except BaseException`（会堵死取消通道）；也不许用模块级全局代替形参（多租户并发会让 A 空间摘掉 B 空间的工具）。
- 写工具永不自动重试，统一由 G1 兜住。用户拒绝的那次不重试；用户批准的那次也只跑一次（授权的是这一次）。
- 熔断两级：工具级同 run 累计 3 次暂时性失败；工具面级两个工具被摘。计数判据是 G2 ∧ G3，**不含 G1**。三类不计：工具名不存在、闸门显式拒绝、根本没拨出去号（bulkhead 被 shed / 配额不可用 / 平台暂停）。
- 熔断动作是「拒绝执行 + 如实回话」，不是「从清单里摘掉」（装配期一次性，摘不掉）。文案必须说清「本次任务」。熔断不终止任务，不新增 `unfinished` 桶。
- 装配层熔断与循环级熔断不是一件事（键、寿命、动作、触发全不同），不合并不复用状态。循环级熔断纯内存，重启清零无害。

### 1.7 上下文预算

- 现状不是「完全没有 token 数字」：有事后计量（每轮 prompt token 进 `rounds[]` 与 `usage_total`），缺的是发送前估算、上限与比较。
- 估算口径：上一轮实测 `in` + 自校准系数（上一轮字符数 / provider 报的 token 数），第一轮保守按 1 字符 ≈ 1 token 上界。不引 tokenizer。
- 处置阶梯 L0–L4，落地只做 L1：把最老 `ToolMessage` 的 `content` 换成省略说明，保留 `tool_call_id`，条数不变；第二次省略必须推进到下一条。
- 每一档都不删消息；被省略的内容必须留痕，用户侧也要有一句话（`round_start.omitted` 与 `rounds[]` 同时写）。超了但没得裁就如实说「没裁」，不许记成裁过。
- 闸门放在唯一模型调用点之前，不放进 `_stream_round` 内部；省略函数必须返回新列表、原列表逐字不变；每次裁剪前现判 `control.raise_if_requested`。
- 估算抛异常 ⇒ 原样返回、不裁、留日志（这才是 fail-open 该管的情况）。usage 缺失不许当 0（等于静默关掉预算），用保守上界照常判。
- 0 不许当关闭：越界不在读侧夹取，否则「我设了 100」与「按 16000 在跑」之间没有任何红灯。「关掉」只能由显式 `None` 表达。
- 快照存裁剪后的那一份（快照 = 模型看到的东西）。新预算必须进 `config_snapshot` 与 `budgets_differ`，否则两组跑在不同上限上而报告看不出。

### 1.8 政策拦截

- 拦截被建模成一种工具结果：循环里没有「拦截」概念，只有「工具返回一段话且 `ok=False`」。所以判据不能看 `ok`（超时/报错/熔断都置它）。
- 统一出口 `_run_pre_check(spec, args)`：返回 `str` = 拒绝，`None` = 放行；**自身抛异常按放行**（fail-open，这条契约不动）。
- 码表 `PolicyVerdict(code, severity, message)`，`code` 十项（`ssrf_internal`、`ssrf_redirect`、`host_not_allowed`、`arg_forbidden`、`arg_undeclared`、`arg_too_long`、`arg_not_in_enum`、`unknown_tool`、`replay_denied`、`tool_disabled`），`severity` 三档：`deny`（默认，逐字不变）/ `escalate`（复用 `_stop_for_approval`，落 `waiting_human`，批准后放行这一次）/ `abort`（新增 kind，落 `failed`，不新增第七态）。
- `abort` 必须回到 `_emit_terminal` 收口，绕过就是流永不终止、前端永久转圈。新 kind 的审计文案不许写成「用户终止」。
- 回放里 `escalate` 必须降级成 `deny` 并如实记（无人值守，不能弹人审）。政策命中另开一张表，阈值表出厂为空；`hits == 0` 是「数不出来」不是「第 0 次」。
- 政策拦截与熔断问的是两个问题（这次调用该不该发生 vs 这个服务坏了吗），政策命中不被熔断吸收；也不给政策拦截加熔断。不做「政策配置界面」，政策来源仍是代码声明表（加一条 = 一次发版）。

### 1.9 两个注入面：流程与强制参数

- 流程（`flows.py`）不是工作流引擎：没有 DAG、没有并行、没有变量求值，步骤线性；只引用已有工具名，绝不新声明工具；只往 `messages[0]` 追加一句「下一步干什么」，不拦截、不改写任何调用。
- 流程与「方案」互斥叠加：方案是提示层，流程是互斥步骤序列，不塞进同一个 dict。流程单选，存 `agent_config["flow_id"]` 单个字符串，缺键 = 未启用（白名单）。
- 驱动点在轮体末尾（工具循环跑完、下一轮 `for` 之前），不在 `_stream_round` 里。分支 `next_if` 有序、第一条命中者胜；谓词优先于失败策略（倒过来 `tool_failed` 永远不可达）。`on_fail` v1 只有 `stop` / `skip`。
- 上限：`MAX_FLOW_STEPS=5`、`MAX_STEP_CHARS=400`（超了直接报错不截断）、`MAX_FLOW_CHARS=2000`。步数 > 租户 `max_iters` ⇒ 整条不挂载 + `budget_too_small`；`max_iters=None` 不挡（fail-open，方向与模块门相反）。
- 快照三态不许 `or {}` / `or []`：`None`=未知、`{"flow_id": null}`=没挂、带 `step`=挂着停在第 N 步。恢复后不重算第几步，逐字接回，但预算按当前租户重判一次。
- 强制参数（`forced_args`）语义是**强制覆盖**：值挂方案不挂工具（`ToolSpec` 是 frozen），并值点必须在 `_run_one_tool` 内部、且在 `pre_check` 之前（闸门要校验真正发出去的那份 args），四个调用点一处都不能漏。
- 冲突在配置期拒绝（`validate_and_split`，400），后端强制不靠提示词。恢复时取「值按当前声明、id 集按快照」的折中。强制过的键必须可区分，否则复盘者把平台干预当成模型能力。字段名就叫 `forced_args`，不用温和名字装强制行为。
- 不做：不生成/不覆盖 `input_schema`，不给外部工具压参数，不新增租户配置键，不做用户可改的默认值界面。

## 2. 工具与外部接入

### 2.1 17 个内置工具

- 全部经 `TOOL_REGISTRY` 静态注册（不动态注册），统一适配成 `ToolSpec`：`name / description / input_schema / readonly / handler`，另有 `pre_check`、`post_process`、`side_effect`（`"" / read / write / unknown`）、`untrusted_output`、`write_op`、`needs_approval`、`replayable`、`awaits_event`。
- 四桶装配：`nl2sql`、`crawl`、`extraction`、`agent`；`build_tools(tenant_id, ctx)` 是唯一装配入口，全仓只有两处调用。
- 已知内置工具包括 `sql_query`（走 `run_pipeline(record=False)`，关解读/追问）、`kb_search`（纯检索）、`kb_list`、`schema_reindex`、`crawl_run`、`crawl_run_snapshot`、`extraction_run`、`file_export` 等；内置 13→17 是逐步扩的。
- 三个名字与 MCP 服务端撞名：`octoever_query`、`octoever_kb_search`、`octoever_kb_list`。外部工具必须带 `mcp__<server>__<tool>` 前缀，否则白名单失效（`_run_one_tool` 按 `s.name == name` 找 spec）。
- `readonly` 闸门只作用于内置工具；外部工具从筛子外面过。`readonly` 当外部工具装配闸门是取错信号：`readOnlyHint=true` 零信息量，且 `annotations` 可能整个是 `None` ⇒ 一个都装不上。
- 工具块只占上下文 10.1%（19 个工具 schema = 4510 token / 48000）；50 个工具才 25.4%。上下文爆炸的主力是消息区，不是工具清单。
- 工具集为空时接口仍可用，但响应与 `GET /agent/tools` 都明说 `empty_toolset_reason`，不静默退化。

### 2.2 写工具与人工确认（HITL）

- 三个写工具：`schema_reindex`（幂等，`write_op="update"`）、`crawl_run`（`create`，非幂等，烧配额）、`extraction_run`（`create`）。全部 `needs_approval=True`。
- `WRITE_OPS = {"create", "update"}`；delete / DDL 刻意排除，「不许删」在闸门 B（`SQLExecutor.validate`）里执行。
- `space_toggleable(s)` 必须写成 `readonly or (write_op in WRITE_OPS and needs_approval)`。`write_op=""` 时 `"" in {...}` 为假 ⇒ 工具永不装配，且**零报错**。
- 流程：`_needs_approval` → K1′ 闸门 → `_stop_for_approval` 落待决行（`agent_tasks` / `agent_task_checkpoints` / `agent_task_decisions`，迁移 `bb22cc33dd44`）→ 前端审批 → approve/reject 端点 → `_prepare_resume` 放行。
- 待决行恢复时查不到决定，必须 fail-closed 记 `skipped`。批准后那次调用一次都不重试。
- HITL 不是平台准入闸：六道门是启用开关 / 数据出域 / `url_fields` / allow+deny args / 熔断 / 配额。
- 外部 MCP 工具 `write_op` 恒为空串，平台根本不知道它写不写；`replayable` 完全来自管理员手填。

### 2.3 能力包（1 工具 : 1 包）

- 一个能力包 = 一个外部工具 + 它的规则/后处理。工具名 `mcp__<server>__<pack>__<tool>`，`MAX_TOOLS_PER_PACK=12`。
- 授权键仍是 `skill_key=<server>/<pack>`；`skill_id` 是机器名，改名不许动它（工具名是缓存键、审计文本、成本 `label`、超时判据共用的标识）。
- 装配五条同时成立：平台 `enabled` + server `enabled` + 空间 `enabled` + 工具 `enabled` + 逐能力包 `enabled`。`data_egress` 已于 2026-10-01 退出闸门。
- 缺键方向：平台 `mcp_ext.enabled` 缺键 = **停用**（fail-closed）；空间 `disabled_skills`、`disabled_tools` 缺键 = **全开**（fail-open）。同一个 dict 里两个子键方向相反是有依据的（授权 vs 运营裁剪），别当笔误去统一。
- `description` 给模型（发现面）、`rules` 给执行层（编译成 `pre_check` 的机器判据）。「只能爬政务网站」写成提示词是产品风险，写成白名单才是工程实现。
- 规则是封闭谓词集：`hosts` / `allow_args` / `deny_args` / `max_len` / `one_of`，参数名正则必须含 `_`（`_ARG_RE`），否则真实的 `channel_id` 会被整片拒掉。自由正则整条砍掉（`_run_pre_check` 是同步函数跑在 async 上下文，ReDoS 卡的是整个进程）。
- `hosts: []` 恒 400，没有特例——两种解释都说得通，而猜错的方向是静默放开。`hosts` 与内网闸门是两道判据绝不合并；`url_fields` 留工具级，搬进包会让 SSRF 闸门静默消失。
- 后处理只做声明式、绝不执行脚本（RCE 面）。脱敏是「尽力而为」，界面必须这么写，不许写成「保证脱敏」。
- 孤儿：远端下架工具会让它所有包同时失效。闸门是 `entry is not None and not entry.error`，**不是** `fresh()`（陈旧但成功的条目 `fresh()` 恒 False，信号几乎永远不出现）。发现缓存失败时不许报孤儿。孤儿不进 `status()`（那 10 个键被钉死且在问答热路径上）。
- 三条「不装配」出口同形：发现失败 / 熔断跳闸 / 超配额 ⇒ 不装配 + `empty_toolset_reason` 人话原因，且必须排在 `servers_ready == 0` 之前。

### 2.4 工具集容器（1:N）

- 能力包从 `tool: str` 扩成 `tools: [...]`，一个容器最多 12 个工具；名字永远三段 `mcp__<server>__<pack>__<tool>`，`skill_key` 不变。
- `tools` 优先于旧的 `tool`；按工具名去重；兼容映射只覆盖单工具老包；不重写历史。
- 新阻断码 `tools_partial_off` / `tools_partial_orphan`：部分关停/部分孤儿不整包拒绝，但要把「哪些没装上」说清楚。
- `url_fields` 仍留工具级——搬进容器级会让「给同一个工具新建第二个容器但没填 URL 参数」时 SSRF 闸门消失。
- 界面与装配共用同一份 `_pack_blockers()`，这是唯一防漂移护栏；没有它，「界面说能装、装配说不能」一个红灯都没有。

### 2.5 MCP 客户端（把别人的工具接进来）

- 落点是 `ToolSpec` 接缝，通过 `raw.bind_tools([s.to_llm_tool() ...])`，不碰 `create_sql_agent`、不需要 `langchain-mcp-adapters`、`loop.py` 一行都不用改。新代码放 `src/octoever/mcp_ext/`，不放 `src/octoever/mcp/`（后者有 import 边界断言）。
- 传输：HTTP 用 `streamable_http_client`（SDK 没有 `headers` 形参，凭据头必须经自建 `httpx2.AsyncClient` 注入）；stdio 是受门控的独立能力（2026-09-30 反转，原「绝不支持 stdio」作废）。
- stdio 五道约束：仅超管可改 + 每次 PUT 落审计；子进程环境变量白名单裁剪（fail-closed）；容器内非 root + 进程组统一关停；`command` basename 白名单（防手滑，不是安全边界）；出站体积与并发上限（默认 4，32 个 node ≈3GB vs 容器 1.5G）。stdio 绕过 SSRF 是已接受并记账的缺口，靠部署侧网络策略兜。
- 🔴 `MCP_EXT_STDIO_ENV` 绝不能留空：它是 dict 字段，空串被 pydantic-settings 当待解析 JSON ⇒ `SettingsError` ⇒ **整个平台拒绝启动**。下载源镜像已是代码默认；旧 `.env` 缺它会让 `npx` 卡住，看着像第三方挂了。
- `Connection closed` 要按传输归因；stdio 不计入熔断（`transport` 形参只有熔断消费者传）。
- SSRF 两面都查：要连的地址，以及**工具参数里的 URL**。第二面要查哪些参数由管理员配置时写死，绝不靠模型自觉，也不正则扫所有像 URL 的串。内网白名单只对已被判为内网的 host 生效，是例外放行表不是准入表；`*.corp.local`、CIDR 显式拒绝。
- 凭据：AES-256-GCM（`oc1:` 前缀），解密失败 fail-closed 不装配；绝不把租户/用户身份或平台 API Key/JWT 发给第三方；不声明 `sampling`/`elicitation`/`roots`（不传回调，反向请求的凭证问题不存在）。
- 连接生命周期钉在单次工具调用，绝不跨请求缓存；不自建 `http_client` 必踩 SDK 默认 300s 读超时 ≥ 总预算。
- 结果：必须显式读 `is_error`；只有 `TextContent` 进上下文，二进制只回一句「未纳入上下文」；出站大小自己限（SDK 没有出站上限），在读的过程中中断。
- 稳定性：框架层一律不自动重试（错误回喂模型）；并发隔离用 bulkhead 不用队列（循环同步等结果）；`_take` 用 `asyncio.timeout()` 不用 `wait_for()`（后者有吞取消的分支）；先空间后全局；上限是每副本的（配 8 × 3 副本 = 上游最多 24 条）。
- 熔断纯内存 per-server、不落库；只有连接失败/超时/协议错/5xx 算失败，业务 `isError` 不算；只挂调用路径不挂 `refresh()`；半开试探失败立刻回跳闸。超时到达时被调方收到的是 `CancelledError`（`BaseException`），写 `except Exception` 在超时这个最主要故障形态上永远不跳闸。
- 配额：`mcp_ext_quota_daily_calls=0` = 无限；落 `mcp_ext_calls` 表，`started_at` 用本地自然日；读库失败 fail-open（配额是成本控制不是安全控制）。被 guard 拦下、被 `pre_check` 拒的调用不记。迁移不回填任何行。
- 发现缓存优先服务端 `ttl_ms`，未给或为 0 则本地默认 300s；只认 `cache_scope='private'`；三处填（写配置时有界 await 20s、后台刷新、启动预热）。写后必须 `invalidate_mcp_ext(tenant_id)`（`tenant_mcp_ext._cache` 45s TTL，不调就「改完等 45 秒才生效」）。
- 指标：`mcp_ext_calls_total`、`mcp_ext_tool_duration_seconds`、`mcp_ext_breaker_open_total`、`mcp_ext_quota_denied_total`、`mcp_ext_bulkhead_full_total{scope}`。不新增 `record_type`、不把 MCP 调用塞进 `cost_records`（不耗我们的 LLM token）；MCP 层不写审计（审计由 HTTP 请求那一层写）。
- 有意不做：出站关键词审计（DLP，词表归谁维护从未定义，只会是虚假的覆盖感）；参数侧脱敏（`DataMasker` 要求二维表 + 列名命中，正则必漏且误）；平台侧工具串联编排（agent 循环本来就在做）。
- 前端 XSS：答案正文是 `marked` 渲染、需 DOMPurify；第三方工具返回恶意 HTML + 提示词要求摘抄原文，`<img onerror=…>` 会执行。前端 `render()` 必须先 `replace(/</g, '&lt;')` 再 parse。

### 2.6 MCP 服务端（把平台能力暴露出去）

- 形态：挂现有 FastAPI `app.mount("/mcp", …)`，不新增容器；ASGI shim + 两条 `Route`，`/mcp` 与 `/mcp/` 都回 200；`streamable_http_app()` 必须传 `streamable_http_path="/"`。
- 协议 `2026-07-28`（无状态）：移除 initialize / `Mcp-Session-Id` / SSE 续传，POST-only，GET 405；必需 `MCP-Protocol-Version` / `Mcp-Method` / `Mcp-Name` 头且与 body 自洽，否则 `HeaderMismatch(-32020)` + 400；必须实现 `server/discover`。
- 工具面：13 个（11 只读 + 2 写：`octoever_crawl_run`、`octoever_schema_reindex`）；`octoever_extraction_run` 不发（`POST /extraction/tasks` 完全没有幂等，N 次重发 = N 倍 LLM token）。
- 鉴权复用 API key，两道关卡（`/mcp` 确认身份，内层 `/api/v1/...` 再确认角色与模块）；工具实现必须走 HTTP 回环，不得 import 业务模块——走内部 import 会让 API key 校验、租户能力门控、角色门槛、审计四项一起失效。这条用 import 图断言测试钉死；也不要 `ASGITransport` 直连（它让同进程与跨进程的差别消失）。
- 三个照字面写就不可用的坑：`streamable_http_app()` 内部已挂 `/mcp`（不传 `path="/"` 会变 `/mcp/mcp` 404）；子应用 lifespan 永远不跑（必须在 `main.py` 的 lifespan 里进 `session_manager.run()`）；SDK 默认 DNS-rebinding 保护只允许 localhost（nginx 后带真实 Host 一律 421，必须显式 `TransportSecuritySettings`，且 `_validate_host` 没有通配，写 `"*"` 一个 host 都匹配不上）。
- 裸 `/mcp` 不匹配 `Mount` 正则，Starlette 回 307 而 httpx 默认不跟随 ⇒ 客户端直接失败。
- `tools/list` 不得因连接而异 ⇒ 不按租户过滤。关掉 `crawl` 后仍回全部 13 个，agent 会看到它调不动的工具——这是规范硬性约束，不是缺陷。
- 注解：`readOnlyHint` 默认 false、`destructiveHint` 默认 **true**（省略它 = 每次无害查询都弹确认框）、`idempotentHint` 默认 false、`openWorldHint` 默认 true。`crawl_run` 的 `idempotentHint=False`（并发守卫只在「那一轮真在跑」时 409，是拒绝语义不是复用语义）。`requiresUserInteraction` 只挂 `crawl_run` 一个，且用户点「本次会话都允许」后就失效。
- 会变的集合不许写成 `enum`（模板/知识库/数据源 id 全部自由字符串）；`description` 是发现面不是文档，且不能含租户相关内容。
- 409 / 429 必须映射成模型能读懂的中文，并按工具区分（「不要重试，改用 status」）。`test-retrieve` 与 `retrieve` 是同实现两承诺，别去重。
- `octoever_query` 走 `POST /query/stream`（SSE），读超时另立 120s；非流式整条流水线分钟级，30s 必炸。流式 `sse_rows_cap=500`，非流式 `max_result_rows=1000`。
- 不做：OAuth 2.1 / RFC 9728、MCP Tasks 扩展、resources/prompts、OpenAPI 自动生成、暴露 `/execute`、按租户过滤 `tools/list`。

### 2.7 技能收敛：一实体、两模式

- 一个技能实体，两种驱动模式：`prompt`（一段可编辑提示词）/ `staged`（多步）。`SkillSpec` 字段 id/name/description/version/drive_mode/source/body/files/tools/requires_modules；staged 另加 steps/on_fail/next_if。
- 「方案」（`scenario`）是内置来源的一种，不是可上传技能：代码声明 vs 上传，方向相反，不能直接改。正确路径是新建实体 + 把方案注册表降级成内置源。
- 方案上限：`MAX_SCENARIO_IDS=3`、`MAX_INSTRUCTION_CHARS=1200`、`MAX_PARAMS_CHARS=300`、`MAX_FLOW_STEPS=5`、`MAX_STEP_CHARS=400`、`MAX_FLOW_CHARS=2000`、`mcp_ext_description_max=1500`。
- 方案白名单缺键 = **关**（与租户 `features` 缺键=开相反）。`atScenCap` 到上限是置灰，不是静默忽略。
- 后端蛇形键必须逐个翻成驼峰；整块透传会让左栏 `AgentConfigPanel` 整块空白，而 build / 917 条断言 / 变异全绿。
- 三层加载：L1 名称卡在目录里；L2 正文按需加载（未做）；L3 附件按需加载（路径已有）。
- `steps > max_iters` ⇒ 整条技能不挂载 + `blocked_by: budget_too_small`。
- 场景来源是 `SCENARIOS = {}` 出厂空 ⇒ 「方案」那份配额是空转的；别抬 `MAX_SCENARIO_IDS`、别合并两份配额（上传技能 3→5 是另一份）。

### 2.8 版本与分发

- `agent_turns.skill_versions` 是 JSON map `{skill_id: version}`，不是列表；三态 `NULL`（未知）/ `{}`（没挂）/ 有值。迁移 `d2e3f4a5b6c7`。
- 归因键的缺口：版本号可以不升而内容已变。绑定改用 `content_digest` / `dir_digest`（上传件），**不是** `_fingerprint`（`(路径, mtime_ns)`，改内容不改 mtime 检测不到）。落地形状 = `版本号+内容摘要前 8 位`，有摘要的版本值恒带摘要。
- 导出：`GET /api/v1/admin/agent/skills/{skill_id}/export`，一个技能一个 zip，文件名 `skill_<id>_<version>.zip`；没有 `/skills/import`（上传就是导入）。往返判据是 `dir_digest` 相等，不是逐字节相同。
- 服务级导出只导凭据的**名字**，不导 headers/env；掩码绝不落成凭据；导入撞 id 只跳过；stdio 导入强制 `enabled=false`；内网 URL 仍导入但带 `ssrf_warning`。

### 2.9 上传 zip 的六道闸

- 形状：一个 zip = 一个技能，根目录 `SKILL.md`，不许嵌套 zip、不许有多余文件；`scripts/` 永不执行。
- 大小：`MAX_UPLOAD_BYTES` 2MB→20MB，`MAX_TOTAL_UNCOMPRESSED` 8MB→48MB，峰值内存约 68MB。
- `MAX_ENTRIES` 只数「可处理条目」（`_skipped()` 之后），不能写 `len(infolist())`。
- 六道解压保护：zip-slip、条目数、解压后总大小、类型、符号链接、嵌套 zip。
- 版本闸（V2）：同 `(id, version)` + 不同 digest ⇒ 拒绝；digest 对解压后的逻辑条目算，不对 zip 字节算；闸在 `overwrite` 之前；`_read_dir` 抛异常时 fail-open；同 id 不同版本走覆盖。
- `version` 缺失 = `None`，这正是 V2 闸的钥匙；永远不要把两个 `None` 当成同一个版本。缺失后果不对称（不写 ⇒ 吊销）。
- 导出文件名回落值必须是 ASCII。
- 同 id 再传 = 静默复活：卸载不改空间侧名单，真危险在这里；前端判 `n>0` 而不是 `overwrite`。

## 3. 观测 · 成本 · 评估

### 3.1 事件面

- SSE 契约 `CONTRACT_VERSION=4`，只增不改：`done.answer` 是权威全文；`done` 还带 `agent_trace / tools_available / note / unfinished / iters / total_elapsed_ms`。首条 `":ok\n\n"` 注释必须照抄并 flush（防 iOS Safari 缓冲）。
- stage 有 `think` / `llm_delta` / `tool_call{tool,args,idx}` / `tool_result{tool,ok,summary,elapsed_ms,idx}` / `round_start` / `round_end` / `done` / `error` 等。工具结果的 `attempts/retried` 是 v2 加的；`round_start/end` 的 `step/steps` 是 v3；`rounds[]` 的步号是 v4。
- `rounds[]` 形状 `{iter,text,ms,in,out,cached,cost,cur}`，按 `iter` 归组，不按数组下标（`rounds` 与 `trace` 是两条数组，下标一定错位且看不出来）。`NULL ≠ []`，两者都要留：写入侧 `None if rounds is None else list(rounds)`，ORM 写 `Mapped[list | None]`。
- 每轮模型正文要单独落：工具轮约 83% 不写正文，光落 `content` 拿不到东西，必须再拼 `_ROUND_NARRATION`（实测无指示 6 个工具轮 → 1 条说明，加指示 9 → 9）。落的是正文不是 `reasoning_content`，标签用「模型说」不用「思路」。
- 轨迹五字段 `{tool, args, ok, elapsed_ms, summary}`：`args` 截 160 字、`summary` 截 120 字；完整 IN/OUT 未做。`out_final` 存的是已截断、已包不可信块的最终字节，展示时不能再包一次。`args` 从不脱敏，导出文件必须自带这条警告。

### 3.2 Trace 面板

- 四格汇总：轮 / 工具调用 / 失败调用 / 未得出结论；筛选三档（全部 / 仅异常 / 仅工具调用）。汇总数字数的是本线程全部轮次，**与筛选无关**（跟着筛选走会把「失败调用 3」缩成 1）。
- 「第 N 轮」层默认 `open`：这一屏就是拿来逐条读 args 的。外层改叫「迭代 N 次」（数的是模型循环），与汇总卡的「轮」（问答轮次）不是一回事。嵌套 `<details>` 用原生行为，别改手写状态机。
- 取色按出现顺序 `idx % 5`，不按 `iter`（老数据 `iter` 是 `null`）；五个中间调色不需要深色覆盖。颜色只说明「第几段」，不是语义字段。
- 筛选一激活就自动展开全部命中（单方向，切回「全部」不自动收起）。定位粒度是「轮次」，靠 `messages` 下标 `data-mi` 不靠轮次 id（`done` 帧不带行 id）。导出范围是全部轮次，与筛选无关；导出文件自带 `_warning / _truncation / _excluded / _turn_id_gap` 四句边界说明。
- 过程卡折叠判据是「这一轮还需要你动作吗」：还在跑 / 暂停 / 等人工确认 / 等采集 ⇒ 展开；已终结 ⇒ 收起；用户点过之后永久听他的。三态必须用宽松的 `!= null`（`undefined` 不能被读成「用户明确选了关」）；不许用 `@toggle` 记意图（设置 `open` 时浏览器也会派发 toggle，合成事件会把三态钉成「用户开过」⇒ 跑完永不收起）。处理函数写取反（click 默认动作在派发之后才切换 `open`）。
- `busy()` 判的是卡终态：`m.task ? !isTerminal(m.task.status) : !!m.unfinished`。不许判「有没有卡」（`m.task` 写进去就不会自己消失 ⇒ 走过一次暂停的轮次永远展开），也不许拿 `status !== 'completed'`（超时/触顶服务端状态正是 `completed`）。`m.unfinished` 只留在没有卡的那一支。
- 收起的是证据不是结论：超时/触顶/终止的说明落在 `.answer-foot`（`<details>` 外面），失败另有 `m.err` 横幅；单张失败的过程卡仍自己撑开（另一条判据，别合并）。
- 右栏默认展开并记住选择：初值读 `localStorage['oe_agent_trace_open']`，判据是 `!== '0'`（不是 `=== '1'`）；左栏刻意不持久化。

### 3.3 统计与驾驶舱

- `GET /api/v1/admin/agent/stats`，默认 30 天，`days` 夹在 [1,365]。
- `unfinished` 五桶 + 兜底：`llm_error` / `iters_exhausted` / `timeout` / `empty_answer` / `await_unknown` / `other`，判据是**文案前缀**。它有四个赋值点（模型失败、轮次耗尽、超时、空答案），不能按 `iters >= max` 反推。
- 驾驶舱阶段 1 只做观测，不改运行时。阶段 2 的已知风险：5 处单实例假设；bulkhead 全局 32 / 每空间 8 是**每进程**的；熔断在内存；`tenant_mcp_ext` 45s TTL fail-open；恢复要反转「不持久化消息」这个旧决定——这是最大风险。
- `routes_agent.py` 里「断开会取消任务」的注释是错的：uvicorn 不取消，任务会变孤儿。暂停可能误触熔断/配额，修法是 `agent.control.pause_hit()`。

### 3.4 任务级回放

- `GET /api/v1/agent/tasks/{task_id}/trace`，回 `turns` + `interrupted_snapshot`。查询必须 JOIN `agent_conversations` 过滤 username，并排除空 `task_id`；`ok` 缺键不等于 false。
- 展开时才懒加载；任务屏最多 100 张卡。任务列表屏的 `turns` 恒为 `[]`（终态任务不在列表、被中断的任务从不追加 turns），这不是 bug。

### 3.5 成本记账

- 缓存命中 token 只做展示、不折价（拍板走 ①）；`cached_tokens` 可空，`NULL`（不知道）≠ `0`（知道是零）。
- 四个「压平点」必须一起改：非流式 shim、流式 shim、`CostTrackingLLM.astream`、通用 `astream`（后者故意不动）。漏一个，成本就系统性高估。
- ORM 映射列必进 SELECT：缺列不是「少个字段」，而是整个成本模块停摆。迁移必须有存在性守卫。
- 分母 ≤ 0 时命中率回 `None`，不是 0。展示名用「前缀缓存」（与 NL2SQL 的缓存不是同一件事）。
- 前缀缓存的关键结论：删尾命中率 89.0%、删头 25.4%、头尾互换 21.0%、改 system 10.3%。成本取决于「多少 token 是新的」，少发 39% 反而可能贵一倍。k 非单调，拐点 5。
- 归属口径冲突（两稿并列，不裁决）：技术评审把 `label="agent"` / `task_id=label="agent"` 列为 P1-4 错键；路线图明确说这已经撤下，改动属于语义变更不是修 bug。

### 3.6 效果评估

- 四张评估表（sets / cases / runs / items）+ 变更日志 `agent_config_changes`（第五张）。独立建表，不写 `agent_turns`：TTL 会擦掉评估，回放会灌爆线上统计。
- 只产出对照，不产出结论：不算胜出方、不算改善幅度、不做显著性、没有 LLM-as-judge、没有 A/B、没有自动调参。对比页必须逐字带「单次、配对观察，不是随机实验」。
- `NULL` 与 `[]` 分组要分开；`iters` 不能当质量指标。回放必须 `record=False` + `eval_mode=True`，串行、无 SSE、拒绝需审批的工具。
- 正确率分母是「可判定条目」，分母为 0 时回 `None` 不是 0。数据源必须在采纳时钉进评估集，不能回查。`POST /runs` 失败收尾不写 summary。并发闸要落库且判活（60 分钟）。删用例必须连决定一起删。回流 few-shot 必须排除评估集。
- 归因：`scenario_ids` 记「挂上的」不是「勾的」；版本绑定用内容摘要；变更表只记归因值不记正文，变了才记，记录失败绝不阻断保存，`before` 是观测值、`after` 是权威值，`after = NULL` 是「明确没有了」不是「读不出」。

### 3.7 保留期 TTL

- `agent_retention_days=30`、`agent_paused_max_days=7`，两个默认都开；`0` = 关闭（绝不许写 `x or 30`）。
- 顺序：先清扫过期在跑任务 → 置 `failed` 并把待决决定置 `rejected` → 再清检查点 → 最后同一事务里清 turns 与 conversations。
- 只对 `paused` / `waiting_human` 生效，不含 `waiting_event`（它 900s 自己过期）。所有谓词进 WHERE，一次批量 CAS。
- 任务行与决定行不做 TTL 删除。检查点年龄按它自己的 `created_at` 算；单行约 48KB，31 行约 1.5MB，约 25% 的任务有检查点。评估表不入 TTL。

## 4. 记忆与会话

### 4.1 长期记忆

- MySQL `agent_memories` 是唯一真值，向量集合可重建。源数据 30 天 TTL ⇒ 抽取只能在**写侧**做，懒回填就是全部；空桶也必须 `_sync`。
- 注入走 `_HISTORY_FRAME` 的同类信任框架：记忆内容必须包成 `<untrusted_document>` 数据，不能当指令。记忆派生自用户输入，当可信文本注入 = 用户能给自己下跨会话存活的持久化毒。
- `recall()` 任何失败一律回 `None`，不是 `[]`（`[]` 会被读成「确实没有记忆」）。两张表不平级：一张是权威、一张可重建。
- `where` 不是安全边界，`known` 交集是唯一越权防线。上限：每轮注入 3 条、最多注入 50 条、候选池 500。
- v2 判重：模型只见编号不见 id（伪造 id 结构上做不到）；`isinstance(True, int)` 为真，`"replaces": true` 不显式挡会静默替换第 1 条；旧行保留不删，新行继承旧来源；hash 判重优先于替换。
- 空间注销要级联删：先表后集合（本仓第一条租户注销的数据级联）。空 `tenant_id` 是共享桶。`retention.py` 日扫绝不碰用户数据集合。记忆表/集合免 TTL。
- 没有记忆开关；`agent_memory` 只在 `RECORD_TYPES` 里，不在 `MODULE_TYPES` 里（判据 = 有没有自己的屏与用户动作）。

### 4.2 会话附件

- 三类：图片 / 小文本 / 大文本。白名单 md/txt/csv/xlsx/xls/pdf/docx/doc/png/jpg/jpeg/webp/gif，zip 排除。阈值：8000 字符分大小、每轮注入 6000 字符、单文件 20MB、每批 10 个、检索 top-k 4–6。
- 存 `data/{tenant}/agent_attach/{conversation}/{attachment}.{ext}`，**绝不落** `data/{tenant}/files`（那里 7 天会 unlink）。
- 与长期记忆同形态但四处必须偏离：恢复路径必须重新注入（记忆是恢复即用）、多一维 `conversation_id`、绝不落 files 目录、别用第四个 `upload`。
- 每问都重新注入；两条 SystemMessage 分开、绝不合并。检索范围 ≠ 可见性（不能因为搜到了就当用户看得见）。
- 导出工具 `file_export`：七种格式，`MAX_EXPORT_CHARS=200_000`，`write_op="create"`，不可重放；`space_toggleable=False` 意味着永不装配。
- 预览贴屏底：`.fl-split` 上不能有 `flex-wrap`。

### 4.3 对话列表

- 4 个端点（列表 / 读取 / 改名 / 删除）。越权 404 不是 403。空线程必须在 SQL 里 LIMIT 之前筛掉。
- 改名拒空串，且不 bump `updated_at`。删除审计只记 id + 轮数，不记标题（标题是用户内容）。删除必须同时清 `conversationId` 与 `messages`；当前线程正在发送时删除按钮禁用。
- 删除是「武装态」：但 `.armed` 会输给 `:hover:not(:disabled)`，两个选择器必须并列。列表不能存全局，必须导出 store 动作。
- 浮层不能住在 `.msg-area` 里，要自带 `max-height` 与自己的滚动。`resetScrollAnchor()` 有第三个调用点；切线程必须补 `scrollToEnd()`。
- 不承诺「全部历史」；原地编辑轮次未做。空线程筛法有**两道**护栏，变异别写「join→outerjoin」（照绿）。

## 5. 界面

### 5.1 调试工作台

- 三栏：左配置 460 / 中对话 300 / 右 Trace 380，栏宽上限 530、下限 300。侧栏 188px → 50px 图标态。四栏最小宽度之和 = 1192；窄屏门 `TRACE_DEFAULT_MIN_W=1032`。右栏可拖 240–700，不持久化；左栏也不持久化。
- `.chat-col` 必须有 `min-width:300px`（原 `min-width:0` 能一路压到 0，正是「中栏变空白」的成因）。`.chat-wrap` 改 `overflow-x:auto` 后必须显式写 `overflow-y:hidden`（`overflow-x` 非 visible 会让 `overflow-y:visible` 计算成 auto）。`min-height:0` 管的是纵向被裁，与 `min-width:0` 是两回事。
- 门：左栏 Agent 配置 + Header = `admin`+（`level >= 100`，写数字不写角色名；取不到 `level` = 0，fail-closed）；右侧「观测」开关对所有能进这一屏的人开放。
- 「技能管理」屏取 `canConfigureExternal`，不取 `moduleOn`（装上的技能是平台级的，模块关掉时恰恰最需要它）。
- 两屏合一（对话 / 调试）有一条硬阻塞：`canConfigureExternal` 是超管专属，删「对话」tab 而不动这道门 ⇒ 除超管外所有人都没有对话屏；门必须降到 `moduleOn`。
- 左栏「技能」= 内置工具，能力包不进左栏。只补一个 `disabled` 字段不够：`build_tools` 在装配时就滤掉停用的 ⇒ 行从响应里消失 ⇒ 再也没有勾回来的入口；必须另起 `configurable` 投影（源 `TOOL_REGISTRY`，不经停用表）。
- 普通/高危判据是 `readonly`，不是 `side_effect === 'write'`（后者对内置工具恒假，一屏全是「普通」而看不出是 bug）。橙标结构性亮不起来（能进这栏的工具必然只读），别造假字段。
- 写面 `PUT /api/v1/agent/config`（不是重定向到 /admin），写后必调 `invalidate_mcp_ext(tenant_id)`；`disabled_tools` 是停用表，前端两个 toggle 都发整表。`configurable_external` 只给 admin+，非 admin 回 `null` 不是 `[]`。
- 十个阻断码里空间管理员只能处置 `space_disabled` 一条；其余一律灰色 `.cfg-note`。`pack_gone` 与 `pack_gone_unknown` 必须是两条（合并后一次库抖动会让每条停用记录都显示成「平台已无此包」）。陈旧停用键必须并入（差集），否则管理员没有任何地方能清掉它。
- 知识库上限 5，三层同口径（pydantic 422 / store / 前端 `kb_max` 由接口下发）。归属校验「一份实现、两个方向」：写侧 400 指名哪几个，读侧返回交集；绝不是「查不到就返回空」。读路径优先级 `folder_id` > `kb_id` > `config.kb_ids` > 空；`folder_id` 必须原样透传 `req.kb_id`（哪怕 `None`）。
- 「⚠ 此处检不到」判据是「生效向量模型 ≠ 系统默认」，不是「配置里填了 embed_model」；两个事实必须来自服务端，取不到时两个标记都不打。默认库 id 前端算不出来（服务端 md5），也不许按名字猜。`_RAG_TOP_K=10` 硬编码影响所有 RAG 路径，要放开是行为变更。
- 自动保存：800ms 防抖 + 两态灯（正在保存 / 保存失败），不表示「脏」；离开只在保存失败时拦；不弹「是否保存」。Header 那盏灯是自动保存失败的唯一反馈，别当死代码删。
- 「可用能力」屏：`.tools-main` 与 `.tools-detail` 必须是兄弟（嵌套 = 共用一个滚动条，右栏常驻失效）。四列 `160 + 1fr + 56 + 56`，堆叠断点 1080。`.tv-list{flex:1; min-height:0}` 是「只显示一条」与「两个滚动条」的唯一修法；分页条数 = `clientHeight ÷ offsetHeight`，至少 1。
- 读写四档（`ro/rw/unk`），不是两档；`unk` 压进 `ro` 是把「不知道」伪装成「确定只读」。筛选键取 `t.eff.cls` 不是 label。红边两支合一：`side_effect === 'write'` 或 `!side_effect && !readonly`。选中键是名字不是下标。
- 外部行标识：名字前缀 `mcp__` 灰色 + 外部药丸实心；实心那对色用 `--c-on-accent`，不准写死 `#fff`（深色下白字只剩 2.98:1，而闸门会放行）。内置档保持浅底（两档长一样等于没做标识）。
- 样式：对比度分母一律 `--c-bg`（最坏），不是 `--c-surface`；深色 `--c-accent` 不能取 `#818cf8`（会把品牌渐变塌成纯色）；字号/行高/gap/圆角是闭集（8 档字号）；文字色只准 token 或白；深色规则必须真接通（`index.html` 补主题脚本，与门户逐字节相同）。`test_agent_css_scale.py` 18 条，改 `agent.css` 时注意 HEAD 上已有 5 条红，别当成自己的。
- 能力包管理面住在「外部工具」屏，不在「可用能力」屏（2026-09-29 反转）。两屏之间要来回切一次，这是认下来的代价。

### 5.2 「外部工具」屏（UI/IA 两版 PRD 的关系）

- UI PRD（2026-09-30 批）是施工主体，落地批次包括：收纳、文案搬迁 + 胶囊、胶囊持久化、工具列表折叠、整卡折叠、10 秒瞬时探针提示、移除即保存、服务级导出/导入。IA PRD（2026-10-01）是在它之上做信息架构，**不替代**它；IA 计划的第 9/10/11 批从未做。UI PRD 后来变成逐批施工日志（到第 60 批）。
- 胶囊四态；指纹是连接面的 `sha256[:16]`，用真实解密后的凭据算，归一化必须跟 `_norm_server` 走。
- 导出 JSON 只带 `secret_keys` 名字，不带 headers/env；导入撞 id 只跳过；stdio 导入强制 `enabled=false`；内网 URL 仍导入但带 `ssrf_warning`。
- 警示横幅常驻、永不折叠；`data_egress` 是工具级。探针消息必须可选可复制，不是 toast。
- `skills` 键在不在 = 删不删：误发 `[]` 会静默删光全平台能力包且返回 200、提示是绿的。`newServer()` 里 `skills: []` 只能出现一次；载荷里 `skills` 只能展开一次；半边读不到就不许发这个键（`null` = 没读到，`[]` = 读到了确实空）。`tools` 键与 `headers` 同样必须整份回环。
- 勾选框不许挂 `@click.prevent`（旧断言反着写，等于焊成绿）。`Object.keys(数组)` 会产出数字下拉，合法 `"3"` 过正则 ⇒ 200 绿但永不装配（孤儿）。图标 key 被删会静默清空图标。`.ext-field > label` 子选择器多套一层 wrapper 就静默失效。
- 每个删除键都要武装；武装键含 server 下标；`press()` 在 `row.del=true` 之前；`row.del=true` 在 `await save` 之前；移除只在成功后。工具行删除随「全部保存」生效，不是立即。`delBtns` 少一个 `delTool(` 会静默通过。
- IA 版把 `data_egress` 移出准入层：缺键/未知 ⇒ 视为 `business` 且照常装配。这是有意反转，但「用默认值替管理员做声明」这句话仍然成立；两个生产方（`_tool_blockers`、`_norm_tool`）必须同改。
- dirty 不能靠 JSON 字符串比较；只用一个 `saving` 标志；拖拽哨兵必须是 `null`；`:key="si"` 是有意的；`.ext-view` 不再滚、`.ext-body` 滚（在 `scrollTop=0` 量永远是绿的）；复选框判「第一个元素子节点」走 AST，不用 indexOf。

### 5.3 语音输入

- 选型 `sherpa-onnx` + `paraformer-zh-small`。杠杆在运行时不在模型：torch+funasr 494.9MB vs sherpa-onnx 28.8MB；包 74.3MB，常驻 225.1MB（探针）/ 266.2MB（服务）；18.58s 音频 0.14s 出结果。
- 浏览器够不着 8003 ⇒ 必须主进程代理；未就绪回 503；compose 不发端口、不进 `depends_on`。`torch.set_num_threads` 在模型加载后再调无效。
- 真实语音质量零验证；Linux x86 未测。这是已知边界，不写成已验。

## 6. 已经否决的方案（⛔ 别再做）

- **运行时钩子层（v1）** —— 2026-10-02 当天作废：0 个生产消费者，v1 只读/否决驱动不了编排，驱动器有状态且恢复会重放；空表逐字节等价，死代码不留任何信号。相关代码（`agent/hooks.py` 164 行 + 测试）同批拆除。
- **钩子 v2（允许改写 messages / args / 结果）** —— 否决：改写 args 打穿 HITL 的 TOCTOU（批准 A 执行 B），改写 messages 打穿上下文裁剪与快照对齐，改写结果让不可信标记说谎。
- **按问题裁剪工具集** —— 2026-10-06 当天双重否决：k=5 时 66.7% 的轮次会丢掉真正用到的工具（47% 轮次需要 ≥2 个非核心工具，只有 1 个非核心位）；工具块只占上下文 10.1%，「工具多导致上下文爆炸」不成立。
- **「技能」= 提示词片段** —— 当天撤下；迁移与 `tenants.skills` 列保留。⛔ 绝不复用那列：旧功能上线过一天，列里可能有 dict 值，宽容解读 = 静默开通第三方工具面。
- **技能卡片投递** —— 当天撤下，未进入实现；相关内容只留在本文索引里，别按旧稿复工。
- **agent 复用 `/query/stream` + 加模式按钮** —— 否决：那条路径已归 NL2SQL，复用会让 agent 没有自己的端点，从而成为关不掉的模块。
- **用 `AgentExecutor`** —— 否决：`CostTrackingLLM` 不是 Runnable、同步阻塞事件循环、无法逐轮推 SSE 与记账。
- **能力包搬家到「可用能力」屏** —— 2026-09-29 反转：管理面搬回「外部工具」屏；可用能力只用于呈现模型真能调的清单。
- **能力包并进「可用能力」列表（五轨道 / 未装配补行 / 服务分组抬头）** —— 同一晚整体反转：用户要「扁平 + 开关不在这里开 + 只做呈现」。
- **能力包级独立导入/导出端点** —— 2026-10-01 整条删掉：服务级导出本来就带 `skills`，两节几乎一样的按钮只会让人以为要导两次。
- **能力包导入往已存在服务里追加包** —— 一并放弃，从此没有「给平台已有服务补挂包」的通道，别当待办补。
- **常驻说明收进遮罩浮层** —— 改回就地展开：用户不想再开一个弹窗。
- **筛选栏「不许下拉、只用输入框 + 分段按钮」** —— 翻转：那条禁令对自绘浮层成立，对原生 `<select>` 不成立（弹层在页面绘制树之外）。
- **面板标题「执行轨迹」/ tab 名「调试工作台」** —— 撤销；标题改「Trace 观测」，tab 两屏合一后只留「对话」。
- **「保存」按钮 + 离页问「是否保存」** —— 改为 800ms 防抖自动保存 + 两态灯；自动保存下弹窗是死代码。
- **环境变量分组 / 持久记忆开关** —— 删除或本批不画：前者答不上「删掉损失什么」，后者是一个子系统（抽取→存储→召回）且是新的提示词回灌路径，画了也点不动。
- **技能「两层字段隔离」** —— 本批只做一层：不建应用实体，第二层没有持有者，两套 UI 会像同一开关的两份拷贝。
- **右栏 Trace 默认关闭（PRD 原文）** —— 改为默认展开 + 记住选择：这一栏正是本屏区别于普通聊天的内容。
- **换页药丸 v1（白字 + 同色相 -700 档）** —— 上线当天被否：`#a16207` 落在渐变中段「暗且脏」，可读不等于好看；v2 改为底提亮、字压深。
- **「不新开第 10 个检查文件」** —— 白屏批翻转：白屏判据的本质是「得有人执行它」。
- **936px 门槛** —— 当时算错（没算中栏）；真门槛 1238 / 现在 1192。
- **MCP 第一稿落点 `create_sql_agent(extra_tools=...)`** —— 推翻：落点选错，第三方工具注入后果重一个量级；智能调度才是当初留好的接缝。
- **MCP 独立 Skill / 技能管理层与 1:N 包装** —— 不做：`ToolSpec` 加两个可选字段就够，1:N 会稀释发现面、让模型静默选错。
- **平台侧工具串联编排** —— 不做：agent 循环本来就在做，两套调度器会打架。
- **MCP 调用走独立异步队列** —— 改 bulkhead：循环同步等结果，丢队列 = 卡死。
- **`destructiveHint` 危险操作拦截 / 外部回调凭证校验** —— 不做：注解是远端自述；不传三个回调就不会有反向请求。
- **正则扫参数里所有像 URL 的串** —— 否决：既漏（编码/拼接绕过）又误（正文链接被拦），还给虚假覆盖感。
- **租户级 MCP 配置** —— 不做：租户能配 = 能让服务器去连任意地址，SSRF 直接放大器。
- **OAuth 2.1 / RFC 9728、MCP Tasks 扩展、resources/prompts、SSE 回退/WebSocket、OpenAPI 自动生成、暴露 `/execute`、按租户过滤 `tools/list`** —— 全部不做：现有 API key 够用；SDK v2 明确移除 Tasks；规范硬性禁止连接相关的 `tools/list`；200+ 端点与无 securityScheme 让自动生成不可用。
- **MCP 服务端发 `octoever_extraction_run`** —— 不发：`POST /extraction/tasks` 完全没有幂等，N 次重发 = N 倍 LLM token。
- **MCP 拆独立进程 / 用 `ASGITransport` 直连** —— 不做：拆了鉴权与门控两道闸门同时消失，直连会让「同进程」与「跨进程」的差别消失、将来拆分不报错。
- **空间侧能力包白名单** —— 翻成停用表：白名单造成升级悬崖（上线后已开通空间的能力包数为 0，与「没开通」「发现失败」完全同形）。
- **`url_fields` 上移进能力包、`hosts: []` 解释成「不限制」、自由正则、后处理脚本、审计开关、平台指定开放空间** —— 全部否决：分别会让 SSRF 闸门消失、静默放开、ReDoS 卡死进程、变成 RCE 面、审计本身有漏洞、构成静默代决。
- **技能配置做数据迁移** —— 不做：读时归一，写第一次之后库里就是新形状。
- **自动打分 / LLM-as-judge、A/B 框架、自动调参、建议/结论表、评估集自动取样、定期回放 v1** —— 全部不做：契约就是「只产出对照，不产出结论」。
- **变更表记整份快照 / 内置方案变更也记表 / 变更行混进 `timeline`** —— 否决：会再造第三份真值、真值本在 git、还会迫使改已落地的断言。
- **「配置面必须在该模块关掉时仍可达」** —— 要求本身不成立：那个场景没有用户，两件事各自的家都可达。
- **门户「系统配置 → 外部工具」屏 / 深链 `?open=external-tools`** —— 整块删除并搬进智能调度 SPA，深链删掉以免悬空引用。
- **复活「Skill / 技能」这个产品词** —— 不做：本仓用过两次、死过一次；统一叫「外部工具」，界面里另有一个「能力包」。

## 7. 红线清单

> 一行一条（同主题的邻近条目可并列），结论取自原文，不新增判断。出处只写文件名，全文路径见 §8。

| 主题 | 红线结论 | 出处 |
|---|---|---|
| 定位 | 这是会与问答重叠的功能，必须主动防重叠；定位收窄成「一句话里既有数字又有说法」，不宣传成万能入口；上线后看真实使用率，没人用就砍。 | agent-design.md |
| 定位 | 退化路径必须和数据问答一样快：1 次 LLM 调用；先跑规划轮、或第一轮用非流式 `ainvoke`，都是必须避开的反模式。 | agent-design.md |
| 定位 | 缺键=开的红利只对业务模块成立；`agent_memory` 没有自己的屏与用户动作，照走只会长出假开关。 | agent-design.md |
| 定位 | 发布说明必须点名「智能调度默认对存量空间开通」，否则客户把账单当 bug。 | agent-design.md |
| 定位 | 非只读工具在有人工确认闸门之前一律不装配；工具集为空时仍可用，但响应与工具接口都必须明说 `empty_toolset_reason`，不静默退化。 | agent-design.md |
| 定位 | 编排模型必须显式配置：模型池里的 `poweragent`/`dify`/`fastgpt` 不一定支持 tool calling，挑中表现为「从不调工具」的静默故障。 | agent-design.md |
| 定位 | 独立端点让 `require_module("agent")` 第一次有地方可挂；复用 `/query/stream` 会让它变成关不掉的模块。 | agent-design.md |
| 定位 | 系统里第一个「模块依赖模块」是 `build_tools`，动态装配一次做好。 | agent-design.md |
| 记账 | `bind_tools` 会绕过成本代理（`CostTrackingLLM.__getattr__` 转发给内层裸 llm）⇒ 必须先绑后包。 | agent-design.md |
| 记账 | `record=False` 下能力闸门绝不能关；B6 `request_finished` 要关（工具子查询不是用户请求），但 `stage_duration`/`cache`/`validation`/`repair`/`llm_tokens` 不关（关 `llm_tokens` = 运维看板漏报）。 | agent-design.md |
| 记账 | 循环开始前必须 `set_context(label="agent", username=…, tenant_id=…)`，漏了花销静默落 `default` 空间；审计恰好一条（工具内 `record=False` 不写）。 | agent-design.md |
| 记账 | 新端点不受 `SQLResult` 的 pydantic 白名单约束；将来非流式复用必须在 schema 里声明，否则未声明键被丢弃。 | agent-design.md |
| 事件面 | 首条 SSE 注释 `":ok\n\n"` 必须照抄并强制 flush，防 iOS Safari 缓冲。 | agent-design.md |
| KB 检索 | `doc_store.test_retrieve` 异常时返回 `[{"error": "..."}]` 而不是抛出，不查 `"error"` 键会把错误当检索结果（表现为「检索到了但答不出」）。 | agent-design.md |
| KB 检索 | 开重排时首行插 `{"source": "info"}` 说明行，必须按 `source == "info"` 滤掉；每条正文截 300 字符 ⇒ `top_k` 不能小（默认 8）；`retrieve()` 返回拼好的扁平字符串，不能用于逐块包不可信块。 | agent-design.md |
| 安全 | 工具入参绝不暴露 `tenant_id`/`username`/`execute`/`enable_masking`/`max_rows`/`as_of`，全部服务端派生；`kb_id` 不进 `kb_search` 的 schema（能指定知识库就能绕开用户选定的检索范围）。 | agent-design.md |
| 安全 | 注册表白名单、不动态注册；迭代上限 + 三层超时 + 工具输出截断；轨迹落 `done.agent_trace`；前端 `render()` 必须先 `replace(/</g,'&lt;')` 再 parse。 | agent-design.md |
| 安全 | 外部工具出站 SSRF 只调 `crawl/security.py::is_internal_host`，别动 `extract_host`；外部工具名必须加 `mcp__` 前缀；凭据绝不进 `Tenant.config`。 | agent-design.md |
| 前端 | SPA 必须自己拉 `/auth/me` 判 `features.agent`；判据写 `feats.agent === false` 不是 `!feats.agent`（请求失败落空对象，`!` 把 fail-open 变 fail-closed）；SSE 用 `fetch`+`ReadableStream` 不用 `EventSource`；门户一律 `App.featureOn('agent')` 不用 `App.can('agent')`。 | agent-design.md |
| P1 会话 | `conversation_id` 来自客户端 ⇒ 作用域必须进 SQL 的 WHERE，不是取回再比对；不符一律 404 不是 403；`username` 取不到 ⇒ 400，绝不回落空串（空串是一个桶）。 | agent-design.md |
| P1 会话 | 绝不回灌工具轮次，只回灌 `Human(问句)`/`AI(答案)` 交替；校验必须在 `return StreamingResponse` 之前（流一旦开始改不了状态码）。 | agent-design.md |
| P1 会话 | 排序用 `seq` 不用 `created_at`（秒精度、同秒顺序不定）；「当前线程」判据 `updated_at DESC, seq DESC`；`turns()` 必须 JOIN 会话表过滤 `username`。 | agent-design.md |
| P1 会话 | 不要外键、不要 CASCADE（`ensure_*` 逐表建表会 FK 报错，SQLite 默认 `PRAGMA foreign_keys=OFF`，CASCADE 静默失效）；索引声明在模型 `__table_args__`，迁移只做守卫补建。 | agent-design.md |
| P1 会话 | `unfinished` 轮次整条不进历史（截断答案回灌会被当事实继续推）；答案超 `agent_context_answer_max` 截断时必须补「…（答案过长已截断）」。 | agent-design.md |
| P1 会话 | 有历史时插固定 `_HISTORY_FRAME`，三层信任分开：工具输出=不可信 / 历史助手回答=历史（降权）/ 用户问句=指令；用户问句不能包 `untrusted_document`；框架是降级不是消除。 | agent-design.md |
| P1 会话 | 落库不能放进 `_drive()` 的裸 `try`：单独 `try/except` 只记日志，且在 `queue.put(done)` 之前完成；有迁移的批次先 `alembic upgrade head` 再重启。 | agent-design.md |
| P1 会话 | `build_history_digest` 绝不能用：`_turn_summary` 只认 `key_insight`/`columns_summary`/`row_count`，agent 轮三者都没有 ⇒ 每轮回灌成 `R1: [0 rows]` 而用例「看起来通过」。 | agent-design.md |
| 预算 | 默认 15 次 / 750s 这一对没有闸门，改它要手算；`context_turns` 与 `max_iters` 正交，别改回互相耦合。 | agent-platformization-roadmap.md |
| 终止 | 终止不是统一动作：新档必须同时改 `control.py` 的 kind 取值集与 `runner.py` 的分档；只加抛点会静默掉进 `else` 变成 `paused`，出现「恢复」按钮放行平台判定不该继续的任务。 | agent-policy-termination-design.md |
| 终止 | `abort` 落 `failed`，不新增第七态（`TERMINAL_STATUSES` 被统计/告警/前端/TTL/对账多处按它判）；必须回到 `_emit_terminal` 收口，绕过 = 流永不终止、前端永久转圈。 | agent-policy-termination-design.md |
| 状态机 | 六态三把 CAS 的谓词出口不同，不能合并成一个 `IN (...)`；`claim_awaited` 刻意不带 owner 条件（挂起任务不在任何副本的 `_TASKS` 里，带上永远醒不过来）。 | agent-await-event-design.md |
| 状态机 | `finish` 的 `rowcount==0` 要大声告警并丢弃过期写入；租约是 MySQL `GET_LOCK`，启动对账看「租约不在或心跳过期」；`sweep_awaited` 刻意不加分布式锁。 | agent-cockpit-stage2-risks.md |
| 状态机 | 控制信号只走 DB 列 `control_req` + 边界轮询，绝不用进程内 `asyncio.Event`；多副本下进程内事件必坏，还会静默漏掉三处终局。 | agent-await-event-design.md |
| 状态机 | `agent/` 不许 import `crawl.*`（AST 白名单硬闸），只能注入查询函数；否则会把采集模块拖进调度循环。 | agent-await-event-design.md |
| 状态机 | `request_control` 的 stop 分支必须纳入等待三态（否则点终止没反应）；`_emit_terminal` 必须有第四档 `KIND_AWAIT → waiting_event` 并写 `await_*` 两列（落成 `paused` 会让用户放行没跑完的采集）；`reconcile_on_startup` 不动。 | agent-await-event-design.md |
| 状态机 | 新端点必须注册在 `/{task_id}` 之前，否则 404 吃掉；`POST /viewed` 必须是 POST，不许 GET 顺手写。 | agent-await-event-design.md |
| 挂起 | 挂起点必须在拿到结果之后（K1 处采集还没启动，等于采集压根没跑）；挂起点有两处：主循环 + 恢复入口，且在 `asyncio.timeout` 之前（否则把批准计进本轮预算，超时会把已发生的挂起改成降级答案）。 | agent-await-event-design.md |
| 挂起 | `_prepare_resume` 必须回传 `executed`，调用方解 4 元组，且 `iters = start_iter`（原本写死 0）；判据全从注册表读（`spec.awaits_event`/`await_ref_of`），不写 `if spec.name == "crawl_run"`。 | agent-await-event-design.md |
| 挂起 | 恢复注入正文只拼进第一条 System message，不新增 system message；不替模型做主张：不自动分析、不自动重试采集、不自动换源。 | agent-await-event-design.md |
| 挂起 | 两个字符串列必须 `NOT NULL DEFAULT ''`（MySQL 严格模式 ADD COLUMN NOT NULL 需默认值）；两个时间列刻意可空无默认：`NULL` 本身有意义（编 `'1970-01-01'` 会让通知判「他在看」⇒ 静默失声）。 | agent-await-event-design.md |
| 挂起 | 缺列的失败形态是整个智能调度页 500（ORM 映射列必进 SELECT）；收敛器必须能跨租户跨用户扫，所以「在等什么」落列不塞快照；唤醒判定只认列里的 `ref`，快照不再放一份。 | agent-await-event-design.md |
| 收敛器 | 幂等靠 CAS 不靠分布式锁（加锁会引入「锁没拿到就不唤醒」的静默漏醒）；单条任务异常只影响那一条，记 warning 继续；循环先睡后扫。 | agent-await-event-design.md |
| 收敛器 | `continuous` 与 `next_retry_at` 必须在读 `status` 之前判（是比 status 更强的条件）；`next_retry_at` 判真假不判 `is not None`（判错会让每条 `error` 永远不唤醒）。 | agent-await-event-design.md |
| 在场 | 「连接还在不在」服务端查不到：uvicorn `send()` 断连静默 return、不抛、不取消任务；不许拿「任务在不在本副本 `_TASKS` 里」代替「人在不在」。 | agent-await-event-design.md |
| 在场 | `last_viewed_at` 为 `NULL` ⇒ 判不在场 ⇒ 推；失败方向朝推不朝静默。两条代理量（`visibilityState==='hidden'`、本机无输入）都朝判离场偏；刻意不用 `document.hasFocus()`、不听 `blur`。 | agent-await-event-design.md |
| 在场 | 前端 `PRESENCE_MS=15s`、`IDLE_MS=60s` 与服务端 `agent_presence_window_s=60` 是一对不变式，必须一起断言；任务从非终态翻终态时对话屏必须把答案拉回来，否则「通知与界面同时沉默」。 | agent-await-event-design.md |
| 通知 | `notifier` 只递信封、不做判定、永不抛（终局落库是主线，通知是支线）；慢半必须 fire-and-forget 且持强引用（裸 `create_task` 可被 GC ⇒ 告警静默不发）；通知失败绝不反噬终局。 | agent-await-event-design.md |
| 通知 | 不偷偷加租户级回落：个人渠道没配就只留一条 `status='failed'` 历史行，实际收不到；收件人只能从 `agent_tasks.username` 取（`crawl_runs` 没有 `created_by` 列）。 | agent-await-event-design.md |
| 通知 | 只有 `completed`/`failed`/`waiting_human` 三档发通知，`paused`/`waiting_event` 始终不发；幂等键 `approval:<decision_id>`，否则多副本下重复通知。 | agent-await-event-design.md |
| 诚实化 | 站外「完成提醒」只在这一轮确实被某个等待的终局唤醒过时才发，判据 `out["awaited"]` 用 `isinstance(..., dict)` 不是 `bool(...)`；「曾等过」在终局时查不到，只能由循环层当场传出。 | agent-await-event-design.md |
| 诚实化 | 通知正文必须附「系统看到的事实」工具轨迹，且放在模型说的话之前；站内与站外必须同源（同一道闸 + 同一个在场判据）；站内铃铛同档抬头降级成「本轮回答已生成」，不写「任务已完成」。 | agent-await-event-design.md |
| 诚实化 | `write_op` 全仓无持久化点，只能循环层现算随 `out["tool_calls"]` 递出；外部 MCP 工具 `write_op == ""` 语义是「平台不知道它写不写」，不是「只读」。 | agent-await-event-design.md |
| 诚实化 | `waiting_human` 那一档一个字都不给（禁的是入参，工具名同样不给）；终止之后不许说「后台执行中」，`cancelled` 必须换成「它不会有任何后续结果了」；`/skip-wait` 绝不取消那条 crawl run。 | agent-await-event-design.md |
| 方法论 | 「挂起点加了一个」不等于「覆盖了所有路」，假 spec 与真 spec 的字段差集就是漏洞位置；新迁移 `revision` 号先 `grep` 现查 `get_heads()` 必须恰好一个；夹具不能手抄 DDL，要「当前建表减新列」推导。 | agent-await-event-design.md |
| 方法论 | 「这一列写进去了」不等于「它反映的是那件事实」（全链路绿 + 功能静默失效）；给路径加早返回先查谁会因此永远走不到下一句；多行语句重锚必须整条搬；注释里的 try/except 理由可能是错的，要换 red 节点而不是删变异；既有用例必须显式给 `awaited=True`。 | agent-await-event-design.md |
| 政策 | 拦截被建模成一种工具结果（`ok=False` + 一段话）；`ok` 不能当判据（超时/报错/熔断都置它）；「终止」不是一个统一动作，新档不许只加抛点。 | agent-policy-termination-design.md |
| 政策 | `deny` 档默认且必须与今天逐字节等价；`escalate` 必须复用 `_stop_for_approval` 同一台机器，批准后必须是「放行这一次」，待决行查不到决定 fail-closed `skipped`。 | agent-policy-termination-design.md |
| 政策 | `abort` 必须新增一档 `signal.kind`，不许复用 `stop`（会让审计与通知说「任务已被终止」而用户没点过）；新 kind 的通知幂等键另起，审计文案不许写「用户终止」。 | agent-policy-termination-design.md |
| 政策 | 熔断问「这个服务坏了吗」，政策拦截问「这次调用该不该发生」—— 政策命中不该被熔断吸收；一个已知留档症状：模型可以反复捶一个 401 的工具若干轮，平台不阻止、不升级、不终止。 | agent-policy-termination-design.md |
| 政策 | 码表不许靠文案比对认它（`evaluation.py` 的 `DENY_MARK` 是反面先例）；`guard.py` 的正向契约保持不变，结构化包装放在 `loop.py` 出口。 | agent-policy-termination-design.md |
| 政策 | 回放里 `escalate` 绝不能弹人审，必须降级成 deny 并如实记；`hits == 0` 是「数不出来」（表缺/撞唯一索引）不是「第 0 次」；只在有声明时记账 ⇒ 台账永远长不起来 ⇒ 每次都记。 | agent-policy-termination-design.md |
| 政策 | 加索引时照模型数（`index=True`）别照 `__table_args__` 数；前端标签不许拿「有没有理由」判 `reason_code`（否则工具自带的确认被标成政策拦截 = 撒谎）；次数附注必须在写待决行时拼进去；`escalate` 拿不到「人」时只能降级 `deny`，改 `abort` 会让「批准 = 任务被打死」。 | agent-policy-termination-design.md |
| 政策 | 不做政策配置界面（来源仍是代码声明表，加一条 = 一次发版）、不动 NL2SQL 的 SQL 写闸门、不给政策拦截加熔断、不改任何既有拒绝文案的措辞。 | agent-policy-termination-design.md |
| 重试 | 工具失败不是异常而是一条正常结果，重试要判四个出口里哪个值得再拨号；`replayable` 是必要条件不是充分条件（它答「重调一次有无害」，不是「能重试」）。 | agent-retry-breaker-design.md |
| 重试 | G1 的依赖链必须一起搬：`sql_query` 的 `replayable=True` 前提是 `pipeline.py` Step 7a 永不执行 DML，否则是静默双写通道。 | agent-retry-breaker-design.md |
| 重试 | 平台主动中断必须先于重试判据；不许「先 sleep 再重试」（退避期间的暂停请求会被忽略）；用 `control.pause_hit()`（判 `.hit`）不用 `raise_if_requested`。 | agent-retry-breaker-design.md |
| 重试 | 重试包装不许 `except BaseException`（会静默堵死取消通道）；次数默认 1 是观感不是预算（30s×3 = 单轮最坏 90 秒一声不响）；预算计算要自己再调 `_tool_timeout(name)`，别抄第二份分支表。 | agent-retry-breaker-design.md |
| 重试 | 写工具绝不自动重试（统一由 G1 兜住，不另立名单）；外部 MCP 工具 `write_op` 恒空串，`replayable` 完全来自管理员手填；把 `replayable` 语义扩大成「每次暂时性失败都自动重拨」必须同改配置面文案。 | agent-retry-breaker-design.md |
| 重试 | 被用户拒绝的那次不重试；被批准的那次也一次都不重试（授权的是这一次，不是长期通行证）；恢复路径两处不重试，主循环两条（含 `_race_tool_call` 内）都要重试。 | agent-retry-breaker-design.md |
| 重试 | 不许用模块级全局代替形参（多租户并发会让 A 空间的失败摘掉 B 空间的工具）；形参必须放最后（`_prepare_resume` 按位置传参，插中间会静默错位）。 | agent-retry-breaker-design.md |
| 熔断 | 装配层熔断与循环级熔断不是同一件事（键、寿命、动作、触发全不同），不合并不复用状态。 | agent-retry-breaker-design.md |
| 熔断 | 计数判据是 G2 ∧ G3，不含 G1（写工具超时 3 次会被摘掉，但一次都不会被重试）；工具名不存在不计；闸门显式拒绝不计；根本没拨出去号不计。 | agent-retry-breaker-design.md |
| 熔断 | 动作是「拒绝执行 + 如实回话」，不是「从工具清单里摘掉」（装配期一次性）；两条文案都必须说清「本次任务」；熔断不终止任务、不新增 `unfinished` 桶；痕迹走 trace/rounds。 | agent-retry-breaker-design.md |
| 熔断 | 单向汇报三条限制：只报暂时性、不报业务错误、只写不读；两个默认值意味着行为有变，必须显式写进发布说明。 | agent-retry-breaker-design.md |
| 契约 | `attempts` 缺键 = 未知 ≠ 1，前端判据 `> 1`，绝不回落到默认 1；三处必须同改：实时抄、恢复读回、两屏模板。 | agent-retry-breaker-design.md |
| 验证 | V3 前提钉必须两层：源码断言 `DML_REQUIRES_APPROVAL` 仍在 + 行为层真跑一次 DML；V3 红了先去看 `pipeline.py`，别先怀疑重试。 | agent-retry-breaker-design.md |
| 验证 | 定期/可配是 V10 的前提：阈值一旦做成租户级可配，回放快照带策略立刻从「另立」变成「必须先做」；批 9/10/11 同在 `loop.py` 内部，连续做完再跑一次全量。 | agent-retry-breaker-design.md |
| 上下文 | 「今天完全没有 token 数字」是错的：有事后计量、无事前预算、无上限；「加上限就行」也是错的：messages 后半段有结构约束，删最老消息这条路堵死。 | agent-context-budget-design.md |
| 上下文 | 本批动作只能是两种形状：改写某条消息的 `content`，或整条替换 `messages[0]`；模型池不能当窗口来源（`ModelEntry` 无窗口字段）；`CostModel.context_limit`（默认 4096）也不能当窗口来源。 | agent-context-budget-design.md |
| 上下文 | 单次 run（含恢复）内 messages 条数严格不减、`messages[0]` 字符数严格不减；基准必须是实测值，增量只是估算，系数用「上一轮字符数 / provider 说的 token 数」自校准。 | agent-context-budget-design.md |
| 上下文 | 不引 tokenizer；usage 缺失不许当 0（等于永不触发、静默关掉）；估算抛异常 ⇒ 原样返回、不裁、留日志；超了但没得裁 ⇒ 如实说「没裁」，不许算进 `omitted`。 | agent-context-budget-design.md |
| 上下文 | 闸门放在唯一模型调用点之前，别放进 `_stream_round` 内部；每一档都不删消息；被省略的内容必须留痕，用户侧也要有一句话；每次裁剪前现判 `control.raise_if_requested`。 | agent-context-budget-design.md |
| 上下文 | 真正随轮数线性增长的只有 `ToolMessage` 的累积；省略函数必须返回新列表、原列表逐字不变；第二次省略必须推进到下一条（不推进 = 卡死在同一格、每轮白省一次）。 | agent-context-budget-design.md |
| 上下文 | 0 与缺键必须分开（老帧没有 `omitted` 是未知不是「没裁过」）；`rounds` 一格与 `round_start.omitted` 是两个写面必须同改；快照必须存裁剪后的那一份。 | agent-context-budget-design.md |
| 上下文 | 新预算必须进 `config_snapshot` 且进 `budgets_differ`；0 不许当关闭（读侧夹下限），越界绝不在读侧夹取（把 100 夹成 16000 会让设定与实跑之间没有红灯）。 | agent-context-budget-design.md |
| 上下文 | 与重试/熔断两层不共用状态；`CONTRACT_VERSION` 不许两批各自写死「2→3」，同批只抬一次；不做 LLM 摘要、不做跨 run 窗口、不动装配层、不做自动换模型。 | agent-context-budget-design.md |
| 上下文 | L2 落地时核出无事可做（两处追加点已有守卫），降级成只补装置；不顺手修「快照记创建时的值、执行读当前值」这条既有缝。 | agent-context-budget-design.md |
| 强制参数 | 今天全仓没有任何「往 args 补键」的代码；循环里根本不知道谁在驱动这次调用（方案只以一段文本活在 `messages[0]`）。 | agent-param-defaults-design.md |
| 强制参数 | 并值必须落在 `_run_one_tool` 内部（不是调用点，漏恢复路径两条 = 同一件事两个说法），且在 `pre_check` 之前（闸门要校验真正发出去的那份 args），不许只加在 `else:` 分支。 | agent-param-defaults-design.md |
| 强制参数 | 恢复时 `forced` 必须重新算、不从快照读旧值（本批语义是按当前配置强制；实现取了「值当前、id 集快照」的折中）；读侧必须自己再判一次冲突，不许静默降级成「都不压」。 | agent-param-defaults-design.md |
| 强制参数 | 强制的那几个键必须可区分（否则复盘者把平台干预当成模型能力）；字段名必须叫 `forced_args`；`default_args` 不能塞进 `params`；`ToolSpec` 不加字段（值挂方案不挂工具）。 | agent-param-defaults-design.md |
| 强制参数 | 将来若允许方案给外部工具压参数，必须在配置期对着该包 `allow_args` 判一次，否则运行期被闸门静默拒绝；不做「声明」那一半、不做上传技能那半、不新增租户配置键、不做用户可改界面。 | agent-param-defaults-design.md |
| 流程 | 流程只推「下一步该干什么」这一句指令，不碰闸门、不碰工具、不碰结果；只引用已有工具名，绝不新声明工具。 | agent-flows-design.md |
| 流程 | 不是工作流引擎（无 DAG、无并行、无变量与表达式求值）、不是钩子（不拦截不改写）、不是「方案」的替代；流程互斥单选、存单个字符串、缺键 = 未启用。 | agent-flows-design.md |
| 流程 | 驱动点不在 `_stream_round` 里、不在 `before_llm` 位置；只追加 `messages[0]`，不改 `messages` 结构。 | agent-flows-design.md |
| 流程 | 快照三态不许 `or {}` / `or []`；恢复后不重算第几步，逐字从快照接回；恢复路径也重判一次预算，已注入的几步不回收。 | agent-flows-design.md |
| 流程 | 不许自然语言条件（不可判定、失效形态静默）；谓词优先于失败策略（倒过来 `tool_failed` 永远不可达）；`to` 只能指向本流程已存在步 id，没有「结束流程」哨兵。 | agent-flows-design.md |
| 流程 | 「没做成」判据必须保守：声明的工具全都试过、一个都没成才算失败；`retry` 留给批 10；不加「整条流程要确认」这类新挂起语义；注入只能是目标那一步。 | agent-flows-design.md |
| 流程 | 步数 > 租户 `max_iters` ⇒ 整条不挂载 + `budget_too_small`；`max_iters=None`（未知）⇒ 不挡（fail-open，方向与模块门相反）；装配面与管理面必须共用同一个 `_resolve`。 | agent-flows-design.md |
| 流程 | 空串是「关掉流程」的唯一表达，`pickFlow('')` 必须真发出去（真值判 ⇒ 用户点「不启用」静默关不掉）；该文件不是「方案」误发 `[]`，两条守卫形状相同、结论别互相照抄。 | agent-flows-design.md |
| 流程 | 检查器收尾必须是 `process.stdout.write(…, () => process.exit(1))`，否则管道下截断尾部 ⇒ 整文件变异静默失效。 | agent-flows-design.md |
| 流程 | 不做钩子 v2、不做 `retry`/熔断、不做自然语言条件、不加整条确认、不加归因列、不做并行/DAG/子 agent、不碰 9 条终止分支的单一真值。 | agent-flows-design.md |
| 闭环 | 批 12 不是设计稿而是已经跑着的实物，批 14 踩在它上面；`eval_report.py` 只产出对照、不产出结论，全仓没有「建议/推荐/回流」面，也没有 A/B/灰度/自动调参。 | agent-closed-loop-design.md |
| 闭环 | 「调优」的两个目标物都不归平台管（内置指令是代码字面量、上传技能磁盘是唯一真值）；界面必须说清「人改、平台记」，不算「改善幅度/胜负」，对比页必须逐字带「单次、配对观察，不是随机实验」。 | agent-closed-loop-design.md |
| 闭环 | 缺的那一格是：版本号可以不升而内容已经变了，环因此闭不上；拿 `_fingerprint` 当版本绑定凭据是最贵的错（改内容不改 mtime 检测不到）。 | agent-closed-loop-design.md |
| 闭环 | 有摘要的版本值恒带摘要，不许「有就带、没有就裸版本」两种写法；`skill_versions` 的 `NULL`/`{}`/有值三态在新值形状下仍要可区分；加摘要之前的历史行必须仍能被读出。 | agent-closed-loop-design.md |
| 闭环 | 出参名不能用存储子键名（`flow_id` 让产物级负断言变红，改叫 `enabled_flow`）；断言要判整句，不能匹配到邻居的字。 | agent-closed-loop-design.md |
| 变更表 | 变更表不是一个大件，唯一不可替代的贡献是「改了、还没跑回放」那格；正文绝不入表，只记归因值；两列取值形状按 `kind` 分派，形状对不上不报错 ⇒ 必须有用例钉住。 | agent-closed-loop-design.md |
| 变更表 | `W1` 是「一条」不是「三条」；变了才记（`before == after` 不落行）；记录失败绝不阻断保存、也绝不吞掉当成功；`before` 是观测值、`after` 是权威值。 | agent-closed-loop-design.md |
| 变更表 | 表不是操作审计，不记「谁改的」；界面不许对同秒两条做先后解读；变更行必须按时刻插在两次回放之间、不许全排尾；不把变更行混进 `timeline`；`after = NULL` 是「明确没有了」不是「读不出」。 | agent-closed-loop-design.md |
| 闭环基础设施 | 定期回放要自己遍历活跃租户，不许挂到 `crawl/scheduler.py` 或 `extraction/scheduler.py`；控制信号只能走 DB 列 + 边界轮询；定期回放前必须先有「回放花了多少钱」的数。 | agent-closed-loop-design.md |
| 闭环基础设施 | 迁移必须隔离验证（临时库造在 `down_revision` 上只跑这一条，不写 `upgrade head`）；加第五张表要同步改「四张表不入 TTL」那句；索引写在模型列定义里，别只写在迁移里。 | agent-closed-loop-design.md |
| 闭环 | 不做自动打分/LLM-as-judge、A/B 框架、自动调参、建议/结论表、评估集自动取样；不动 `agent_turns` 写侧、不改线上成本归属、不做「回滚/撤销」；变更表不记「谁改的」、不记内置方案名册变更。 | agent-closed-loop-design.md |
| 内置工具 | 17 个内置工具分四桶装配，全部静态注册、不动态注册；`build_tools` 是唯一装配入口，全仓只有两处调用。 | agent-tools-design.md |
| 内置工具 | 三个名字与 MCP 服务端撞名（`octoever_query`/`octoever_kb_search`/`octoever_kb_list`）；外部工具必须带 `mcp__<server>__<tool>` 前缀，否则白名单失效。 | agent-tools-design.md |
| 内置工具 | `readonly` 闸门只作用于内置工具，外部工具从筛子外面过；`readonly` 当外部工具装配闸门是取错信号（`readOnlyHint=true` 零信息量，`annotations` 可能整个是 `None` ⇒ 一个都装不上）。 | mcp-client-design.md |
| 内置工具 | 工具块只占上下文 10.1%（19 个工具 schema = 4510 token / 48000），50 个才 25.4%，前 4 个 schema 占 47%，边际约 242 token/工具/请求；上下文爆炸的主力是消息区。 | agent-tools-design.md |
| 内置工具 | 工具集为空时接口仍可用，但必须明说 `empty_toolset_reason`，不静默退化。 | agent-design.md |
| 内置工具 | 内置 13→17 是逐步扩的；新增内置读函数绝不碰 `enabled`（`enabled` 只属于工具目录的启停）。 | agent-tools-design.md |
| 内置工具 | `disabled_tools` 是停用表（缺键 = 全开）；`mcp_ext.enabled` 缺键 = 关；`disabled_skills` 缺键 = 全开——三个方向各自成立，别统一。 | agent-workbench-design.md |
| 内置工具 | `mcp_ext_description_max` 600→1500，下限 80，0 不等于关闭。 | agent-tools-design.md |
| 内置工具 | 工具名、描述、schema 都是模型的发现面：描述没改，模型永远不知道新能力存在；`description` 不能含租户相关内容。 | mcp-server-design.md |
| 内置工具 | 会变的东西要作为「工具的返回值」暴露，不能作为「工具的定义」固化；会变的集合不许写成 `enum`。 | mcp-server-design.md |
| 写工具 | 三个写工具：`schema_reindex`（幂等、`update`）、`crawl_run`（`create`、非幂等、烧配额）、`extraction_run`（`create`），全部 `needs_approval=True`。 | agent-write-tools-design.md |
| 写工具 | `WRITE_OPS = {"create","update"}`，delete/DDL 刻意排除；「不许删」在闸门 B（`SQLExecutor.validate`）里执行。 | agent-write-tools-design.md |
| 写工具 | `space_toggleable(s)` 必须是 `readonly or (write_op in WRITE_OPS and needs_approval)`；`write_op=""` 时永不装配且**零报错**。 | agent-write-tools-design.md |
| 写工具 | HITL 流程：`_needs_approval` → K1′ 闸门 → `_stop_for_approval` 落待决行 → 前端审批 → approve/reject → `_prepare_resume` 放行；表 `agent_tasks`/`agent_task_checkpoints`/`agent_task_decisions`，迁移 `bb22cc33dd44`。 | agent-write-tools-design.md |
| 写工具 | 待决行恢复时查不到决定必须 fail-closed 记 `skipped`；批准后那次调用一次都不重试。 | agent-policy-termination-design.md |
| 写工具 | HITL 不是平台准入闸：六道门是启用开关 / 数据出域 / `url_fields` / allow+deny args / 熔断 / 配额。 | agent-write-tools-design.md |
| 写工具 | 外部 MCP 工具 `write_op` 恒为空串，平台根本不知道它写不写；`replayable` 完全来自管理员手填。 | agent-retry-breaker-design.md |
| 写工具 | `crawl_run` 的 409 有两个成因（正在跑 / 锁拿不到），不许混为一谈；409/429 响应体不带 `run_id`；`fetch_limit=0` 不许发出去。 | agent-crawl-run-tool-design.md |
| 写工具 | 采集快照工具叫 `crawl_run_snapshot`，`crawl_snapshot_ttl_days=7`；`limit` 默认 10 / 最大 30，单元格 500 字符，每块 8000 字符。 | agent-snapshot-tool-design.md |
| 写工具 | 快照工具 `available=true && total=0` 按设计不可达；判空要看原始字段。 | agent-snapshot-tool-design.md |
| 写工具 | 写到一半失败要如实收尾，不能把 `write_op` 落库（全仓没有持久化点）。 | agent-await-event-design.md |
| 能力包 | 一个能力包 = 一个外部工具 + 规则/后处理；工具名 `mcp__<server>__<pack>__<tool>`，`MAX_TOOLS_PER_PACK=12`，授权键 `skill_key=<server>/<pack>`。 | skill-pack-design.md |
| 能力包 | 装配五条同时成立：平台 `enabled` + server `enabled` + 空间 `enabled` + 工具 `enabled` + 逐能力包 `enabled`；`data_egress` 已于 2026-10-01 退出闸门。 | mcp-skill-design.md |
| 能力包 | `skill_id` 是机器名，改名不许动它（工具名是缓存键、审计文本、成本 `label`、超时判据共用的标识）。 | mcp-skill-design.md |
| 能力包 | `description` 给模型（发现面），`rules` 给执行层（编译成 `pre_check` 的机器判据）；「只能爬政务网站」写成提示词是产品风险，写成白名单才是工程实现。 | mcp-skill-design.md |
| 能力包 | 规则是封闭谓词集 `hosts`/`allow_args`/`deny_args`/`max_len`/`one_of`；参数名正则必须含 `_`，否则真实的 `channel_id` 被整片拒掉。 | mcp-skill-design.md |
| 能力包 | 自由正则整条砍掉：`_run_pre_check` 是同步函数跑在 async 上下文，`(a+)+$` 卡住的是整个进程，Python `re` 没有超时参数。 | mcp-skill-design.md |
| 能力包 | `hosts: []` 恒 400，没有特例——两种解释都说得通，猜错的方向是静默放开；`hosts` 与内网闸门是两道判据绝不合并，`url_fields` 留工具级。 | mcp-skill-design.md |
| 能力包 | 规则并集只加严不放行；`gate_fields = 工具级 url_fields ∪ 包里填了非空 hosts 的参数`。 | mcp-skill-design.md |
| 能力包 | 后处理只做声明式、绝不执行脚本（RCE 面）；脱敏是「尽力而为」，界面必须这么写，不许写「保证脱敏」。 | mcp-skill-design.md |
| 能力包 | 后处理必须对任意字符串安全（超时/异常文案里嵌着远端可控内容，且不保证是 JSON/HTML）；`pre_check` 的拒绝文案不过收尾（有意：`max_chars` 会截掉那句指引）。 | mcp-skill-design.md |
| 能力包 | `hosts` 拒的断言必须是「远端一次都没被调用」（spy 到 transport），不是「返回了拒绝文本」——后者在「先拨号再拒绝」的实现下也绿。 | mcp-skill-design.md |
| 能力包 | `description` 是注入面但不许裹进不可信块（第三方文本 vs 平台管理员文本信任级不同）；界面必须明说「这段会被模型直接读到」并限长 2000 字符。 | mcp-skill-design.md |
| 能力包 | 孤儿闸门是 `entry is not None and not entry.error`，不是 `fresh()`（陈旧但成功的条目 `fresh()` 恒 False，信号几乎永远不出现）；发现缓存失败时不许报孤儿；孤儿不进 `status()`。 | mcp-skill-design.md |
| 能力包 | `space_disabled` 闸门必须在 `for sk` 循环体内、`sk["enabled"]` 之后——顺序即契约；写成 `not in` 是静默全关且现有用例不会全红。 | mcp-skill-design.md |
| 能力包 | `_snapshot` 读库失败回落 `_FAIL_CLOSED = (False, frozenset())`；新语义下「空集」单独看 = 全开，fail-closed 完全依赖两个值同源同败，必须用端到端断言钉它。 | mcp-skill-design.md |
| 能力包 | 命名纪律：函数名一律带 `off`/`disabled`，不允许再出现 `skills_on`（反义名会让读的人「修」成 `not in`，静默全关且无红灯）。 | mcp-skill-design.md |
| 能力包 | 配置面不回显 `disabled_skills` ⇒ 前端保存一次就把停用表全丢掉 = 静默全开；遗留 `skills` 键 ⇒ 未知键 400。 | mcp-skill-design.md |
| 能力包 | 三条「不装配」出口同形：发现失败 / 熔断跳闸 / 超配额 ⇒ 不装配 + `empty_toolset_reason` 人话原因，且排在 `servers_ready == 0` 之前。 | mcp-client-design.md |
| 能力包 | 服务级导出只导凭据名字，不导 headers/env；掩码绝不落成凭据；导入撞 id 只跳过；stdio 导入强制 `enabled=false`；内网 URL 仍导入但带 `ssrf_warning`。 | ext-view-ui-refactor-prd.md |
| 容器 | 能力包从 `tool: str` 扩成 `tools: [...]`，一个容器最多 12 个工具；名字永远三段，`skill_key` 不变。 | agent-toolset-container-design.md |
| 容器 | `tools` 优先于旧的 `tool`；按工具名去重；兼容映射只覆盖单工具老包；不重写历史。 | agent-toolset-container-design.md |
| 容器 | 新阻断码 `tools_partial_off` / `tools_partial_orphan`：部分关停/部分孤儿不整包拒绝，但必须说清哪些没装上。 | agent-toolset-container-design.md |
| 容器 | `url_fields` 仍留工具级——搬进容器级会让「同一工具新建第二个容器但没填 URL 参数」时 SSRF 闸门消失。 | agent-toolset-container-design.md |
| 容器 | 界面与装配共用同一份 `_pack_blockers()`，这是唯一防漂移护栏；没有它「界面说能装、装配说不能」一个红灯都没有。 | agent-workbench-design.md |
| 技能包 | `skill_packs` 缺键 = **未安装**（与 `features` 的缺键=开相反）；manifest 是纯数据、不含代码。 | skill-pack-design.md |
| 技能包 | 卸载只按 `pack_id = ?`；撞名只跳过、绝不 UPDATE；不许有 `changed:0` 提前返回。 | skill-pack-design.md |
| 技能包 | 拒绝 password/token/secret/api_key 这类键名；不回填 `pack_id`。 | skill-pack-design.md |
| MCP 客户端 | 落点是 `ToolSpec` 接缝，不碰 `create_sql_agent`、不需要 `langchain-mcp-adapters`、`loop.py` 一行都不用改；新代码放 `mcp_ext/`，不放有 import 边界断言的 `mcp/`。 | mcp-client-design.md |
| MCP 客户端 | 「代码无感知 ≠ 模型无感知」：工具名进上下文、`description` 是唯一发现面，换来源 = 改配置 + 重调描述 + 重看模型行为。 | mcp-client-design.md |
| MCP 客户端 | `side_effect` 只许读、不许判断：判定只有 `loader._side_effect_of` 一个实现，任何地方都不许再算一次。 | mcp-client-design.md |
| MCP 客户端 | 出站 SSRF 两个面都要查：要连的地址、工具参数里的 URL；第二面查哪些参数由管理员配置时写死，绝不靠模型自觉。 | mcp-client-design.md |
| MCP 客户端 | 别在 MCP 模块重写 SSRF 判定（这份代码修过绕过漏洞，判据从正则改为 `socket.inet_aton`，第二份实现必然漂移）。 | mcp-client-design.md |
| MCP 客户端 | 内网白名单只对已被判为内网的 host 生效，是例外放行表不是准入表，绝不放宽 `is_internal_host`；`*.corp.local`、CIDR 显式拒绝。 | mcp-client-design.md |
| MCP 客户端 | 绝不把平台内部凭据/身份发给第三方：`ToolCtx` 的租户/用户/角色一律不进请求头，不复用 API Key/JWT/`jwt_secret`。 | mcp-client-design.md |
| MCP 客户端 | 不声明 `sampling`/`elicitation`/`roots` ⇒ 服务端框架抛 `MISSING_REQUIRED_CLIENT_CAPABILITY` 硬拒绝 ⇒「反向请求的凭证问题」不存在。 | mcp-client-design.md |
| MCP 客户端 | 注解只用于加严、永不放行（SDK 文档原话：客户端不应基于 `ToolAnnotations` 做工具使用决策）。 | mcp-client-design.md |
| MCP 客户端 | 闸门有两处、必须同时摘掉：`loader.external_specs` 与 `tools.py` 末尾的 `[s for s in specs if s.readonly]`；只摘一处测试照样绿，线上是「全勾了、一个都不挂」。 | mcp-client-design.md |
| MCP 客户端 | 不可信块统一在循环层包，不依赖每个适配器自觉；结果侧没有「脱敏」能在 `post_process` 做（`DataMasker` 要求二维表 + 列名命中），不要塞通用脱敏正则。 | mcp-client-design.md |
| MCP 客户端 | 最要紧的是别把「没有脱敏」写成「已有脱敏」：一个漏报的合规控制比没有控制更危险。 | mcp-client-design.md |
| MCP 客户端 | `data_egress` 缺键 ⇒ 视为 `business`、照常装配，别加回来——存量里「勾了启用、从没表态过」的裸工具会一夜之间全部不装配，而屏上不报错。 | mcp-client-design.md |
| MCP 客户端 | 出站关键词审计（DLP）有意不做：词表归谁维护从未定义，只会是恒空计数器/虚假覆盖感；但别因此把逐工具勾选也删掉。 | mcp-client-design.md |
| MCP 客户端 | `postproc.py` 的 `MASK_MODES` 是结果侧内容脱敏（拿到结果之后、截断之前），别把它当「模型给的 SQL」的入站护栏（方向说反过一次）。 | mcp-client-design.md |
| MCP 客户端 | 答案正文 `v-html` 必须过 DOMPurify：第三方返回恶意 HTML + 提示词要求摘抄原文，`<img onerror=…>` 会执行。 | mcp-client-design.md |
| MCP 客户端 | 凭据解密失败 fail-closed（不装配该 server），不是当空值继续；凭据绝不进前端/镜像/代码，`config.py` 不设这个配置项。 | mcp-client-design.md |
| MCP 客户端 | 凭据头必须经自建 `httpx2.AsyncClient(headers=…)` 注入（`streamable_http_client` 没有 `headers` 形参）；头值要校验拒绝 `\r\n`。 | mcp-client-design.md |
| MCP 客户端 | stdio 是 2026-09-30 反转出的受门控能力，原「绝不支持 stdio」的两条理由没被推翻、只是换了处置；绕过 SSRF 是已接受并记账的缺口，靠部署侧网络策略兜。 | mcp-client-design.md |
| MCP 客户端 | stdio 五道约束：仅超管可改 + 每次 PUT 落审计；子进程环境变量白名单裁剪 fail-closed；非 root + 进程组统一关停；`command` basename 白名单（防手滑不是安全边界）；出站体积与并发上限。 | mcp-client-design.md |
| MCP 客户端 | `_URL_SCHEMES` 与 `_ALLOWED_SCHEMES` 仍是 http/https 两个字面量，都不能动；`transport` 缺键 ⇒ `"http"`，绝不缺键 ⇒ stdio。 | mcp-client-design.md |
| MCP 客户端 | 连接生命周期钉在单次工具调用，绝不跨请求缓存；进程级长驻连接池绝不（跨租户复用 + 长期持有第三方凭据 + 断线状态成新故障源）。 | mcp-client-design.md |
| MCP 客户端 | 不自建 `http_client` 必踩：SDK 默认读超时 300s ≥ 总预算（读超时是「每次读」）；默认工具超时 `MCP_DEFAULT_TIMEOUT=30s`、SSE 读超时 300s；`BulkheadFull` 不是 `TimeoutError`，别按超时归类。 | mcp-client-design.md |
| MCP 客户端 | 发现缓存优先服务端 `ttl_ms`，未给或为 0 则本地 300s；只认 `cache_scope='private'`；三处填：写配置时有界 await 20s、后台刷新、启动预热。 | mcp-client-design.md |
| MCP 客户端 | `ToolAnnotations` 是对象不是 dict、字段 snake_case；`CallToolResult` 必须显式读 `is_error`（默认 False），不能「有 content 就算成功」。 | mcp-client-design.md |
| MCP 客户端 | 只有 `TextContent` 进上下文；图片/音频/资源链接只回一句「该工具返回了一份<类型>内容，未纳入上下文」，绝不把 base64 塞进 prompt。 | mcp-client-design.md |
| MCP 客户端 | SDK 没有出站大小上限（4 MiB 是服务端入站），出站必须自己限字节并在读的过程中中断；`ttl_ms` 默认 0 = 立即过期，不要当永久。 | mcp-client-design.md |
| MCP 客户端 | stdio 两个 transport 的 import 必须在函数内：提到模块顶层 = 给 `mcp.client.*` 打桩静默失效 =「全绿但全假」。 | mcp-client-design.md |
| MCP 客户端 | `HOME` 只给子进程注入，绝不改成 Dockerfile 全局 `ENV HOME`（会把 HF/sentence-transformers 缓存一起搬走）；镜像 ENV 到不了子进程，唯一通道是 `.env` 的 `MCP_EXT_STDIO_ENV`。 | mcp-client-design.md |
| MCP 客户端 | `MCP_EXT_STDIO_ENV` 绝不能留空：空串被当待解析 JSON ⇒ `SettingsError` ⇒ 整个平台拒绝启动；不能拿 `TENANTS=` 这类 str 字段类推。 | mcp-client-design.md |
| MCP 客户端 | stdio 白名单里有、镜像里没有 ⇒ `FileNotFoundError`，而「没装」与「配错了」界面一模一样；新加白名单命令必须回头表态。 | mcp-client-design.md |
| MCP 客户端 | 别以为 COPY 二进制就与基底无关：bun 动态链接 glibc，症状是容器里 `GLIBC_x.yz not found`，构建期不报。 | mcp-client-design.md |
| MCP 客户端 | 任何情况下 `build_tools` 都必须返回可用列表，绝不因为外部 server 而抛；配置写入时必须失效缓存（不能只靠 TTL）。 | mcp-client-design.md |
| MCP 客户端 | 发现失败/缓存过期 ⇒ 不装配外部工具（陈旧工具名照旧装配 = 调用必失败且看起来像「工具出错」）；保存结果不能取决于第三方连不连得上（HTTP 照常 200、配置照常落库）。 | mcp-client-design.md |
| MCP 客户端 | `_AGENT_SYS` 是可编辑、惰性种子化的，工具目录必须程序化注入（在可编辑提示词之后追加不可编辑清单），不改种子文本。 | mcp-client-design.md |
| MCP 客户端 | 外部工具必须有独立旋钮 `agent_tool_mcp_timeout`，按 `mcp__` 前缀判；`pre_check` 不抛异常、返回一段文本（抛了就得改 loop，等于放弃接缝）。 | mcp-client-design.md |
| MCP 客户端 | 分工线：`pre_check`/`post_process` 在适配器内，截断 + 不可信块包装统一在循环层。 | mcp-client-design.md |
| MCP 客户端 | 租户总开关必须「缺键 = 关」，不得放进 `features` 的「缺键 = 开」语义——写成 `feats.get("mcp", True)` 会让所有存量空间被静默开通第三方工具面，是全案唯一「写错就变成安全事故」的地方。 | mcp-client-design.md |
| MCP 客户端 | 角色/权限判定不镜像到 MCP 层；绝不能把「每请求更新」的字段放进 `Tenant.config`（`last_used_at` 教训：每次写整行 `FOR UPDATE` ⇒ 该租户全部 config 写串行化）。 | mcp-client-design.md |
| MCP 客户端 | 框架层一律不自动重试工具调用（错误回喂模型，由模型决定换问法）；并发隔离用 bulkhead 不用异步队列（循环同步等结果，丢队列 = 卡死）。 | mcp-client-design.md |
| MCP 客户端 | bulkhead `_take` 必须用 `asyncio.timeout()` 不能用 `wait_for()`（后者有吞外部取消的分支，会继续去拿第二把名额）；`acquire` 必须有 `except BaseException: 还掉已拿到的; raise`。 | mcp-client-design.md |
| MCP 客户端 | bulkhead 顺序先空间、后全局（反直觉）：全局优先时一个空间的排队者先霸占完全部全局名额；上限是每副本的（配 8 + 3 副本 = 上游最多被打 24 条）。 | mcp-client-design.md |
| MCP 客户端 | 熔断纯内存 per-server、不落库（重启清零无害）；只有连接失败/超时/协议错/5xx 算失败，业务 `isError` 不算（算进去 ⇒ 一次参数写错就跳闸、模型再也看不到工具）。 | mcp-client-design.md |
| MCP 客户端 | 熔断只挂调用路径、不挂 `refresh()`（否则一次宕机被数两次）；半开试探失败立刻回跳闸，不是重新攒满 N 次。 | mcp-client-design.md |
| MCP 客户端 | 超时到达时被调方收到的是 `CancelledError`（`BaseException`）不是 `TimeoutError`；写 `except Exception` 在超时这个最主要故障形态上永远不跳闸，而配额照记。 | mcp-client-design.md |
| MCP 客户端 | 硬配额读库失败 fail-open（配额是成本控制不是安全控制）；不能复用 `remaining()`（它吞异常返回 0，恰好把「读库失败」判成「额度用尽」），`within()` 直接调会抛的 `_count()`。 | mcp-client-design.md |
| MCP 客户端 | 配额口径是调用量不是成功率：`ok`/`elapsed_ms` 只做排查，绝不进配额口径；`started_at` 用本地自然日；迁移不回填任何行（回填假历史会让升级当天直接超限）。 | mcp-client-design.md |
| MCP 客户端 | 被 guard 拦下、被 `pre_check` 拒的调用不记（记了 = 安全闸门在吃配额）；计数点 = `_handler` 的 `finally` 且在 guard 之后。 | mcp-client-design.md |
| MCP 客户端 | 告警挂后台用量巡检、不接 `alerts/`（后者是任务级，MCP 调用没有 task）；`_send_patrol_alert` 的 `rule_id` 必须从二元表达式改成显式映射，否则新 kind 静默归到磁盘那支。 | mcp-client-design.md |
| MCP 客户端 | 不要承诺「第三方配额预警」：对方额度看不见，只能做我方调用量的代理指标，说成配额预警是虚假的覆盖感。 | mcp-client-design.md |
| MCP 客户端 | 探针里只有 `side_effect == "write"` 才给 `note`；`unknown` 刻意返回空串（逐条刷会把真警告淹掉）。 | mcp-client-design.md |
| MCP 客户端 | 不新增 `record_type`、不把 MCP 调用塞进 `cost_records`（不耗我们的 LLM token，耗的是第三方配额）；MCP 层不写审计（由 HTTP 请求那一层写）。 | mcp-client-design.md |
| MCP 客户端 | 新增 action 必须同时进 `CATEGORY_MAP` 与 `CATEGORY_ORDER`；参数脱敏按配置的键名白名单不用正则；只存摘要不存大结果；`detail` 里绝不出现凭据。 | mcp-client-design.md |
| MCP 客户端 | 新建 `mcp_ext_calls` 表：配额必须跨重启跨进程（Prometheus 计数器重启即丢，`audit_log` 没有租户×服务的可聚合形状）。 | mcp-client-design.md |
| MCP 客户端 | 不复活「Skill/技能」这个词（用过两次、死过一次），统一叫「外部工具」；1:N 包装会稀释发现面，模型选错是静默走不同约束不是报错。 | mcp-client-design.md |
| MCP 客户端 | 响应解析绝不是自由脚本（在服务器上跑用户提供的代码与 stdio 同级）；外部来源不能混进 `snippets`（会算错可靠性分、把 `had_hits` 语义弄糊）。 | mcp-client-design.md |
| MCP 客户端 | 「设计稿写了」不等于「实现里有」，判据只能是 `grep` 不是记忆；别把 bulkhead 跟「租户/全局限流：有意不做」并成一条（同时在途数 ≠ 单位时间请求数）。 | mcp-client-design.md |
| MCP 客户端 | 服务端 stdio 薄桥的旧理由「平台禁止 spawn 子进程」已作废，只剩「没有真实客户端提出过这个需求」。 | mcp-client-design.md |
| MCP 服务端 | 挂现有 FastAPI `app.mount("/mcp", …)`，不新增容器；ASGI shim + 两条 `Route`，`/mcp` 与 `/mcp/` 都回 200。 | mcp-server-design.md |
| MCP 服务端 | `streamable_http_app()` 必须传 `streamable_http_path="/"`，否则真实端点变 `/mcp/mcp` 404；子应用 lifespan 永远不跑，必须在 `main.py` 的 lifespan 里进 `session_manager.run()`，否则每次调用 `RuntimeError: Task group is not initialized`。 | mcp-server-design.md |
| MCP 服务端 | SDK 默认 DNS-rebinding 保护只允许 localhost ⇒ nginx 后带真实 Host 一律 421，必须显式 `TransportSecuritySettings`；`_validate_host` 没有通配，写 `"*"` 一个 host 都匹配不上。 | mcp-server-design.md |
| MCP 服务端 | 裸 `/mcp` 不匹配 `Mount` 正则（`^/mcp/(?P<path>.*)$`）⇒ 307，而 httpx 默认不跟随 ⇒ 客户端直接失败。 | mcp-server-design.md |
| MCP 服务端 | 协议 `2026-07-28` 无状态：移除 initialize/`Mcp-Session-Id`/SSE 续传，POST-only、GET 405；必需 `MCP-Protocol-Version`/`Mcp-Method`/`Mcp-Name` 且与 body 自洽，否则 400；必须实现 `server/discover`。 | mcp-server-design.md |
| MCP 服务端 | 测试夹具必须带 `params._meta` 的两个保留键（`protocolVersion`、`clientCapabilities`）；`mcp` 依赖漏了不是「MCP 不可用」而是整个应用起不来（`main.py` 模块级 import）。 | mcp-server-design.md |
| MCP 服务端 | 工具实现必须走 HTTP 回环、不得 import 业务模块：走内部 import 会让 API key 校验、租户能力门控、角色门槛、审计四项一起失效；用 import 图断言钉死，这是本篇唯一必须写测试的红线。 | mcp-server-design.md |
| MCP 服务端 | 不要用 `ASGITransport` 直连 app：它让「同进程」与「跨进程」的差别消失，将来拆容器代码照常工作；真 HTTP 在拆分时会立刻失败。 | mcp-server-design.md |
| MCP 服务端 | 中间件包裹整个 app 包括 mount 的子应用 ⇒ `/mcp` 走完整 `TenantMiddleware`；拆独立进程这两道闸门就都没了，是一次静默的安全降级。 | mcp-server-design.md |
| MCP 服务端 | 不要把 `/mcp` 加进 `_PUBLIC_PREFIXES`/`_PUBLIC_EXACT`（不在里面默认就是受保护的）；只支持 static token 时绝对不要发 `WWW-Authenticate`（会把客户端误导进 OAuth 发现流程然后卡死）。 | mcp-server-design.md |
| MCP 服务端 | `tools/list` 不得因连接而异 ⇒ 不按租户过滤。关掉 `crawl` 后仍返回全部 13 个工具、agent 会看到调不动的工具，这是规范硬性约束不是缺陷。 | mcp-server-design.md |
| MCP 服务端 | 不能拆两个 `describe_capabilities`：拆两档会让 viewer 永远看到一个调不动的工具，把 403 代价从模块级放大到角色级；已装技能包必须进它的返回值。 | mcp-server-design.md |
| MCP 服务端 | 注解语义默认：`readOnlyHint=false`、`destructiveHint=true`（省略 = 每次无害查询都弹确认框）、`idempotentHint=false`、`openWorldHint=true`；11 个只读工具显式 `open_world_hint=False`。 | mcp-server-design.md |
| MCP 服务端 | 装饰器收的是 `ToolAnnotations` 对象不是 dict，字段 snake_case（`read_only_hint` 等），序列化到线上才是 camelCase；SDK v2 的 `FastMCP` 旧路径是墓碑模块，import 会 `ModuleNotFoundError`。 | mcp-server-design.md |
| MCP 服务端 | `crawl_run` 的 `idempotentHint=False`（并发守卫只在「那一轮真在跑」时 409，是拒绝语义不是复用语义）；`requiresUserInteraction` 只挂它一个，且用户点「本次会话都允许」后就失效。 | mcp-server-design.md |
| MCP 服务端 | `annotations` 是工具级的：把 SELECT 和 DELETE 塞进同一工具，整个工具会被标成破坏性，无害查询也触发确认弹窗。 | mcp-server-design.md |
| MCP 服务端 | `octoever_query` 必须走 `POST /query/stream`（SSE），读超时另立 120s；非流式整条流水线分钟级，30s 必炸；流式 `sse_rows_cap=500`，非流式 `max_result_rows=1000`。 | mcp-server-design.md |
| MCP 服务端 | `octoever_extraction_run` 不发：`POST /extraction/tasks` 完全没有幂等，N 次重发 = N 倍 LLM token；DB 乐观锁锁的是执行权，拦不住重复提交。 | mcp-server-design.md |
| MCP 服务端 | 409/429 必须映射成模型能读懂的中文并按工具区分（「不要重试，改用 status」）；通用 429 兜底「请稍后重试」对写工具恰恰是错误指令。 | mcp-server-design.md |
| MCP 服务端 | `test-retrieve` 与 `retrieve` 是同实现、两承诺，别去重：删或改任一处 = 替「试检索」调试面板改契约。 | mcp-server-design.md |
| MCP 服务端 | OpenAPI 里没有 securityScheme，自动生成出来的工具描述不含鉴权信息；200+ 端点远超 5–15 区间 ⇒ 自动生成不做。 | mcp-server-design.md |
| MCP 服务端 | IP 限流缺口：MCP 网关会把多个外部客户聚合成一个源 IP；按 key 限流需先调中间件顺序。 | mcp-server-design.md |
| MCP 服务端 | 跨调用状态必须由我们自己 mint 显式 handle 当普通工具参数传（`run_id`/`task_id`），不能靠连接会话。 | mcp-server-design.md |
| MCP 服务端 | MCP 层不登记审计 action：回环调用已在真端点上审计过，再 import `utils.audit_log` 会为一条无新信息量的记录破坏 import 红线。 | mcp-server-design.md |
| MCP 服务端 | 按角色裁剪能力改成「能力探针」（拿真实端点的 200/403 判定）：按角色裁剪等于把角色表镜像到第二处，一定会跟 `require_permission` 走散。 | mcp-server-design.md |
| 技能 | 一个技能实体、两种驱动模式（`prompt` / `staged`）；`SkillSpec` 承载 id/name/description/version/drive_mode/source/body/files/tools/requires_modules。 | agent-skill-unification-design.md |
| 技能 | 「方案」不能直接改成 skill：代码声明 vs 上传，方向相反；正确路径是新建实体 + 把方案注册表降级成内置源。 | agent-skill-unification-design.md |
| 技能 | 方案上限 `MAX_SCENARIO_IDS=3`、`MAX_INSTRUCTION_CHARS=1200`、`MAX_PARAMS_CHARS=300`；白名单缺键 = 关（与租户 `features` 相反）；`atScenCap` 到上限是置灰不是静默忽略。 | agent-scenario-design.md |
| 技能 | 后端蛇形键必须逐个翻成驼峰，整块透传会让左栏 `AgentConfigPanel` 整块空白，而 build/917 条断言/变异全绿。 | agent-scenario-design.md |
| 技能 | 三层加载：L1 名称卡在目录里，L2 正文按需加载（未做），L3 附件按需加载（路径已有）。 | agent-skill-unification-design.md |
| 技能 | `steps > max_iters` ⇒ 整条技能不挂载 + `blocked_by: budget_too_small`。 | agent-skill-unification-design.md |
| 技能 | 出厂 `SCENARIOS = {}` ⇒「方案」那份配额是空转的；别抬 `MAX_SCENARIO_IDS`、别合并两份配额（上传技能 3→5 是另一份）。 | uploaded-skill-quota-five.md |
| 技能 | 技能管理屏的门取 `canConfigureExternal` 不取 `moduleOn`（装上的技能是平台级的，模块关掉时恰恰最需要它）；「上传技能」是搬不是抄，门户里别加回来。 | agent-workbench-design.md |
| 版本 | `agent_turns.skill_versions` 是 map `{skill_id: version}` 不是列表，三态 `NULL`/`{}`/有值；迁移 `d2e3f4a5b6c7`。 | agent-version-distribution-design.md |
| 版本 | 版本号可以不升而内容已变；绑定用 `content_digest`/`dir_digest`，绝不用 `_fingerprint`（改内容不改 mtime 检测不到）。 | agent-closed-loop-design.md |
| 版本 | 有摘要的版本值恒带摘要，不许「有就带、没有就裸版本」两种写法；加摘要之前的历史行必须仍能被读出。 | agent-closed-loop-design.md |
| 版本 | 导出是一个技能一个 zip，文件名 `skill_<id>_<version>.zip`；没有 `/skills/import`（上传就是导入）；往返判据是 `dir_digest` 相等不是逐字节相同。 | agent-version-distribution-design.md |
| 上传 | 一个 zip = 一个技能，根目录 `SKILL.md`，不许嵌套 zip、不许多余文件；`scripts/` 永不执行。 | uploaded-skill-zip-gotchas.md |
| 上传 | 大小 2MB→20MB、解压后 8MB→48MB（峰值约 68MB）；`MAX_ENTRIES` 只数「可处理条目」，不能写 `len(infolist())`。 | uploaded-skill-zip-gotchas.md |
| 上传 | 六道解压保护：zip-slip、条目数、解压后总大小、类型、符号链接、嵌套 zip。 | uploaded-skill-zip-gotchas.md |
| 上传 | V2 闸：同 `(id, version)` + 不同 digest ⇒ 拒绝；digest 对解压后的逻辑条目算，不对 zip 字节算；闸在 `overwrite` 之前；`_read_dir` 抛异常时 fail-open；同 id 不同版本走覆盖。 | uploaded-skill-zip-gotchas.md |
| 上传 | `version` 缺失 = `None` 正是 V2 闸的钥匙；永远不要把两个 `None` 当成同一版本；缺失后果不对称（不写 ⇒ 吊销）。 | uploaded-skill-zip-gotchas.md |
| 上传 | 导出文件名回落值必须 ASCII；同 id 再传 = 静默复活，前端判 `n>0` 不是 `overwrite`。 | uploaded-skill-tenant-reach.md |
| 记忆 | MySQL `agent_memories` 是唯一真值，向量集合可重建；源数据 30 天 TTL ⇒ 抽取只能在写侧做，懒回填就是全部，空桶也必须 `_sync`。 | agent-long-term-memory-design.md |
| 记忆 | 记忆内容必须包成 `<untrusted_document>` 数据，不能当指令；它派生自用户输入，当可信文本注入 = 用户能给自己下跨会话存活的持久化毒。 | agent-long-term-memory-design.md |
| 记忆 | `recall()` 任何失败一律回 `None` 不是 `[]`；两张表不平级，一张权威、一张可重建；`where` 不是安全边界，`known` 交集是唯一越权防线。 | agent-long-term-memory-design.md |
| 记忆 | 上限：每轮注入 3 条、最多注入 50 条、候选池 500；v2 判重模型只见编号不见 id，`isinstance(True,int)` 为真 ⇒ `"replaces": true` 不显式挡会静默替换第 1 条。 | agent-long-term-memory-design.md |
| 记忆 | 旧行保留不删、新行继承旧来源；hash 判重优先于替换。空间注销先表后集合；空 `tenant_id` 是共享桶；`retention.py` 日扫绝不碰用户数据集合。 | agent-long-term-memory-design.md |
| 记忆 | 没有记忆开关；`agent_memory` 只在 `RECORD_TYPES` 里、不在 `MODULE_TYPES` 里（判据 = 有没有自己的屏与用户动作）。 | cost-vs-capability-scope-split.md |
| 附件 | 三类（图片/小文本/大文本）；白名单 md/txt/csv/xlsx/xls/pdf/docx/doc/png/jpg/jpeg/webp/gif，zip 排除；阈值 8000 分大小、每轮注入 6000、单文件 20MB、每批 10 个、top-k 4–6。 | agent-attachment-design.md |
| 附件 | 存 `data/{tenant}/agent_attach/…`，绝不落 `data/{tenant}/files`（那里 7 天会 unlink）；恢复路径必须重新注入、多一维 `conversation_id`、绝不用第四个 `upload`。 | agent-attachment-design.md |
| 附件 | 每问都重新注入；两条 SystemMessage 分开绝不合并；检索范围 ≠ 可见性（搜到了不等于用户看得见）。 | agent-attachment-design.md |
| 附件 | `file_export` 七种格式、`MAX_EXPORT_CHARS=200_000`、`write_op="create"`、不可重放；`space_toggleable=False` 意味着永不装配；预览贴屏底时 `.fl-split` 上不能有 `flex-wrap`。 | agent-attachment-design.md |
| 会话 | 列表 4 个端点；越权 404 不是 403；空线程必须在 SQL 里 LIMIT 之前筛掉；改名拒空串且不 bump `updated_at`。 | agent-conversation-list-design.md |
| 会话 | 删除审计只记 id + 轮数，不记标题；删除必须同时清 `conversationId` 与 `messages`；当前线程正在发送时删除按钮禁用。 | agent-conversation-list-design.md |
| 会话 | 删除是武装态，但 `.armed` 会输给 `:hover:not(:disabled)`，两个选择器必须并列；列表不能存全局，必须导出 store 动作；浮层不能住 `.msg-area`，要自带 `max-height` 与滚动。 | agent-conversation-list-design.md |
| 会话 | `resetScrollAnchor()` 有第三个调用点；切线程必须补 `scrollToEnd()`；不承诺「全部历史」；原地编辑轮次未做；空线程筛法有两道护栏，变异别写「join→outerjoin」（照绿）。 | agent-conversation-list-design.md |
| 事件面 | 契约只增不改，`done.answer` 是权威全文；首条 SSE 注释必须照抄并 flush。 | agent-design.md |
| 事件面 | `rounds[]` 按 `iter` 归组不按数组下标（两条数组下标一定错位且看不出来）；`NULL ≠ []` 两者都要留，ORM 必须声明可空（写成非空会推导成 NOT NULL）。 | agent-workbench-design.md |
| 事件面 | 工具轮约 83% 不写正文，光落 `content` 拿不到东西，必须再拼 `_ROUND_NARRATION`；落正文不是 `reasoning_content`，标签用「模型说」不用「思路」。 | agent-rounds-per-round-note.md |
| 事件面 | 轨迹五字段 `{tool,args,ok,elapsed_ms,summary}`，`args` 截 160、`summary` 截 120；`out_final` 已截断已包不可信块，展示不能再包一次；`args` 从不脱敏，导出文件必须自带这条警告。 | agent-workbench-design.md |
| Trace 面板 | 四格汇总（轮/工具调用/失败调用/未得出结论）数的是本线程全部轮次，与筛选无关；筛选三档，一激活自动展开全部命中（单方向）。 | agent-workbench-design.md |
| Trace 面板 | 「第 N 轮」层默认 `open`；外层叫「迭代 N 次」（模型循环），与汇总卡的「轮」（问答轮次）不是一回事；嵌套 `<details>` 用原生行为。 | agent-workbench-design.md |
| Trace 面板 | 取色按出现顺序 `idx % 5` 不按 `iter`（老数据 `iter` 是 `null`）；颜色只说明第几段不是语义字段；定位靠 `messages` 下标 `data-mi` 不靠轮次 id。 | agent-workbench-design.md |
| Trace 面板 | 导出范围是全部轮次、与筛选无关；文件自带 `_warning`/`_truncation`/`_excluded`/`_turn_id_gap`；顶部收起态也必须自带「args 从不脱敏」与「严禁外发」。 | agent-workbench-design.md |
| 折叠 | 判据是「这一轮还需要你动作吗」：还在跑/暂停/等人工确认/等采集 ⇒ 展开，已终结 ⇒ 收起，用户点过之后永久听他的。 | agent-workbench-design.md |
| 折叠 | 三态必须用宽松 `!= null`（`undefined` 不能读成「用户明确选了关」）；不许用 `@toggle` 记意图（设置 `open` 浏览器也会派发 toggle）；处理函数写取反。 | agent-workbench-design.md |
| 折叠 | `busy()` 判卡终态 `m.task ? !isTerminal(m.task.status) : !!m.unfinished`；不许判「有没有卡」、不许用 `status !== 'completed'`；`m.unfinished` 只留在没有卡的那一支。 | agent-workbench-design.md |
| 折叠 | 收起的是证据不是结论（说明在 `.answer-foot`、失败另有 `m.err`）；单张失败卡仍自己撑开（另一条判据，别合并）。 | agent-workbench-design.md |
| 统计 | `GET /admin/agent/stats` 默认 30 天、`days` 夹 [1,365]；`unfinished` 五桶 + 兜底按文案前缀判，有四个赋值点，不能按 `iters >= max` 反推。 | agent-cockpit-observation-phase1.md |
| 驾驶舱 | 阶段 1 只观测不改运行时；阶段 2 已知风险：5 处单实例假设、bulkhead 是每进程的、熔断在内存、`tenant_mcp_ext` 45s TTL fail-open、恢复要反转「不持久化消息」的旧决定。 | agent-cockpit-stage2-risks.md |
| 驾驶舱 | `routes_agent.py` 里「断开会取消任务」的注释是错的（uvicorn 不取消，任务变孤儿）；暂停可能误触熔断/配额，修法是 `control.pause_hit()`。 | agent-cockpit-stage2-risks.md |
| 回放 | `GET /agent/tasks/{id}/trace` 回 `turns` + `interrupted_snapshot`；查询必须 JOIN `agent_conversations` 过滤 username、排除空 `task_id`；`ok` 缺键不等于 false。 | agent-task-trace-replay-design.md |
| 回放 | 展开时才懒加载；任务屏最多 100 张卡；任务列表屏的 `turns` 恒为 `[]`（终态任务不在列表、被中断任务不追加 turns），不是 bug。 | agent-task-trace-replay-design.md |
| 成本 | 缓存命中 token 只做展示不折价；`cached_tokens` 可空，`NULL`（不知道）≠ `0`（知道是零）。 | cost-cache-token-design.md |
| 成本 | 三个压平点必须一起改：非流式 shim、流式 shim、`CostTrackingLLM.astream`；第四个通用 `astream` 故意不动。漏一个成本就系统性高估。 | cost-cache-token-design.md |
| 成本 | ORM 映射列必进 SELECT：缺列不是少个字段，而是整个成本模块停摆；迁移必须有存在性守卫；分母 ≤ 0 时命中率回 `None` 不是 0。 | cost-cache-token-design.md |
| 成本 | 展示名用「前缀缓存」（与 NL2SQL 的缓存不是同一件事）；删尾命中 89.0%、删头 25.4%、头尾互换 21.0%、改 system 10.3%；成本取决于多少 token 是新的。 | prompt-cache-prefix-order.md |
| 成本 | k 非单调、拐点 5；工具块只占 10.1%，上下文爆炸主力是消息区。 | agent-tool-pruning-design.md |
| 成本 | 归属口径冲突不裁决：技术评审把 `label="agent"` 列为 P1-4 错键；路线图说该改动已撤下、属于语义变更不是修 bug。 | agent-technical-review-2026-10-10.md |
| 评估 | 四张评估表 + 变更日志第五张；独立建表不写 `agent_turns`（TTL 会擦掉评估、回放会灌爆线上统计）。 | agent-effect-evaluation-design.md |
| 评估 | 只产出对照不产出结论：不算胜出方/改善幅度/显著性，没有 LLM-as-judge/A-B/自动调参；对比页必须带「单次、配对观察，不是随机实验」。 | agent-closed-loop-design.md |
| 评估 | `NULL` 与 `[]` 分组分开；`iters` 不能当质量指标；回放必须 `record=False` + `eval_mode=True`，串行、无 SSE、拒绝需审批工具。 | agent-effect-evaluation-design.md |
| 评估 | 正确率分母是「可判定条目」，分母 0 回 `None` 不是 0；数据源必须在采纳时钉进评估集；`POST /runs` 失败收尾不写 summary；并发闸落库且判活 60 分钟；删用例连决定一起删；回流 few-shot 排除评估集。 | nl2sql-eval-loop.md |
| TTL | `agent_retention_days=30`、`agent_paused_max_days=7` 默认都开；`0` = 关闭（绝不写 `x or 30`）。 | agent-retention-ttl-design.md |
| TTL | 顺序：清扫过期在跑任务 → 置 `failed` + 待决决定 `rejected` → 清检查点 → 同一事务清 turns 与 conversations；只对 `paused`/`waiting_human` 生效，不含 `waiting_event`。 | agent-retention-ttl-design.md |
| TTL | 所有谓词进 WHERE、一次批量 CAS；任务行与决定行不做 TTL 删除；检查点年龄按自己的 `created_at` 算；单行约 48KB、31 行约 1.5MB、约 25% 任务有检查点；评估表不进 TTL。 | agent-retention-ttl-design.md |
| 工作台布局 | 三栏 460/300/530，右栏 380 可拖 240–700，侧栏 188→50；四栏最小宽之和 1192，窄屏门 1032；两栏**宽度**都不持久化，但右栏**展开态**持久化（`localStorage` 判 `!== '0'`），左栏开合不持久化。 | agent-workbench-design.md |
| 工作台布局 | `.chat-col` 必须 `min-width:300px`（原 `min-width:0` 能压到 0，正是中栏变空白的成因）；`.chat-wrap` 改 `overflow-x:auto` 后必须显式 `overflow-y:hidden`；`min-height:0` 管纵向，与 `min-width:0` 是两回事。 | agent-workbench-design.md |
| 工作台门 | 左栏配置 + Header = `admin`+（`level >= 100`，写数字不写角色名；取不到 `level` = 0，fail-closed）；「观测」开关对所有能进这屏的人开放。 | agent-workbench-design.md |
| 工作台门 | 两屏合一有硬阻塞：`canConfigureExternal` 是超管专属，删「对话」tab 而不动这道门 ⇒ 除超管外都没对话屏，门必须降到 `moduleOn`。 | agent-workbench-design.md |
| 左栏工具 | 左栏「技能」= 内置工具，能力包不进左栏；只补 `disabled` 字段不够：装配时就滤掉 ⇒ 行从响应消失 ⇒ 没有勾回来的入口，必须另起 `configurable` 投影。 | agent-workbench-design.md |
| 左栏工具 | 普通/高危判据是 `readonly` 不是 `side_effect === 'write'`（后者对内置工具恒假）；橙标结构性亮不起来，别造假字段；`needs_approval` 不进响应。 | agent-workbench-design.md |
| 左栏工具 | 写面 `PUT /agent/config`（不是重定向 /admin），写后必调 `invalidate_mcp_ext`；`disabled_tools` 是停用表，两个 toggle 都发整表；`configurable_external` 只给 admin+，非 admin 回 `null` 不是 `[]`。 | agent-workbench-design.md |
| 左栏工具 | 十个阻断码里空间管理员只能处置 `space_disabled`；`pack_gone` 与 `pack_gone_unknown` 必须两条（合并后一次库抖动会让每条停用记录都显示成「平台已无此包」）；陈旧停用键必须并入差集。 | agent-workbench-design.md |
| 知识库 | 上限 5，三层同口径（pydantic 422 / store / 前端 `kb_max` 由接口下发）；归属校验一份实现两个方向（写侧 400 指名、读侧返回交集），绝不是「查不到就返回空」。 | agent-workbench-design.md |
| 知识库 | 读路径优先级 `folder_id` > `kb_id` > `config.kb_ids` > 空；`folder_id` 必须原样透传 `req.kb_id`（哪怕 `None`）；到上限只禁用未勾选的。 | agent-workbench-design.md |
| 知识库 | 「⚠ 此处检不到」判据是「生效向量模型 ≠ 系统默认」，不是「配置里填了 embed_model」；两个事实必须来自服务端，取不到时两个标记都不打。 | agent-workbench-design.md |
| 知识库 | 默认库 id 前端算不出来（服务端 md5），也不许按名字猜；`_RAG_TOP_K=10` 硬编码影响所有 RAG 路径，要放开是行为变更。 | agent-workbench-design.md |
| 保存 | 800ms 防抖自动保存 + 两态灯（正在保存/保存失败），不表示「脏」；离开只在保存失败时拦；不弹「是否保存」；Header 那盏灯是失败的唯一反馈，别当死代码删。 | agent-workbench-design.md |
| 保存 | `PUT /config` 原子性：两组校验全部前置、再依次落库（一组非法 ⇒ 两组都不写）；同一列有第三个写面 ⇒ 谁最后保存谁赢且输的不报错，正式解要独立写端点或乐观锁。 | agent-workbench-design.md |
| 可用能力屏 | `.tools-main` 与 `.tools-detail` 必须是兄弟（嵌套 = 共用滚动条，右栏常驻失效）；四列 `160 + 1fr + 56 + 56`，堆叠断点 1080。 | agent-workbench-design.md |
| 可用能力屏 | `.tv-list{flex:1; min-height:0}` 是「只显示一条」与「两个滚动条」的唯一修法；分页条数 = `clientHeight ÷ offsetHeight`（至少 1）。 | agent-workbench-design.md |
| 可用能力屏 | 读写四档 `ro/rw/unk`，不是两档（`unk` 压进 `ro` = 把不知道伪装成确定只读）；筛选键取 `t.eff.cls` 不是 label；红边两支合一：`side_effect==='write'` 或 `!side_effect && !readonly`；选中键是名字不是下标。 | agent-toolsview-list-detail.md |
| 可用能力屏 | 外部行用名字前缀灰 + 外部药丸实心；实心那对色用 `--c-on-accent`，不准写死 `#fff`（深色下白字只剩 2.98:1，而闸门会放行）；内置档保持浅底。 | agent-workbench-design.md |
| 样式 | 对比度分母一律 `--c-bg`（最坏），不是 `--c-surface`；深色 `--c-accent` 不能取 `#818cf8`（会把品牌渐变塌成纯色）；`--c-on-accent` 不拆 token。 | agent-workbench-design.md |
| 样式 | 字号/行高/gap/圆角是闭集（8 档字号）；文字色只准 token 或白；深色规则必须真接通（`index.html` 补主题脚本、与门户逐字节相同）。 | agent-workbench-design.md |
| 样式 | `grep` 计数不等于规则数（注释里的提及会多算）；判据必须判「声明在不在」不是字符串包含；`extraction.css` 红线仍成立，这次是一次性豁免不延展。 | agent-workbench-design.md |
| 外部屏 UI | 落地批次包括：收纳、文案搬迁+胶囊、胶囊持久化、工具列表折叠、整卡折叠、10 秒瞬时探针、移除即保存、服务级导出/导入；UI PRD 后来变成逐批施工日志。 | ext-view-ui-refactor-prd.md |
| 外部屏 UI | 胶囊四态；指纹是连接面的 `sha256[:16]`，用真实解密凭据算，归一化跟 `_norm_server` 走。 | ext-view-ui-refactor-prd.md |
| 外部屏 UI | 警示横幅常驻永不折叠；`data_egress` 是工具级；探针消息必须可选可复制不是 toast。 | ext-view-ui-refactor-prd.md |
| 外部屏 UI | `skills` 键在不在 = 删不删：误发 `[]` 静默删光全平台能力包且 200 绿；`newServer()` 的 `skills: []` 只出现一次、载荷里只展开一次；半边读不到不许发这个键；`tools` 与 `headers` 同样整份回环。 | agent-workbench-design.md |
| 外部屏 UI | 勾选框不许挂 `@click.prevent`；`Object.keys(数组)` 产出数字下拉，合法 `"3"` 过正则 ⇒ 200 绿但永不装配；图标 key 被删会静默清空图标；`.ext-field > label` 多套一层 wrapper 静默失效。 | ext-view-ui-refactor-prd.md |
| 外部屏 UI | 每个删除键都武装，武装键含 server 下标；`press()` 在 `row.del=true` 之前、`row.del=true` 在 `await save` 之前、移除只在成功后；工具行删除随「全部保存」生效；`delBtns` 少 `delTool(` 静默通过。 | ext-view-ui-refactor-prd.md |
| 外部屏 IA | IA 版是在 UI 版之上做信息架构、不替代它；计划的第 9/10/11 批从未做。 | ext-view-ia-refactor-prd.md |
| 外部屏 IA | `data_egress` 移出准入层：缺键/未知 ⇒ `business` 且照常装配；这是有意反转，但「用默认值替管理员做声明」仍成立；两个生产方必须同改。 | ext-view-ia-refactor-prd.md |
| 外部屏 IA | dirty 不能靠 JSON 字符串比较；只用一个 `saving` 标志；拖拽哨兵必须是 `null`；`:key="si"` 是有意的。 | ext-view-ia-refactor-prd.md |
| 外部屏 IA | `.ext-view` 不再滚、`.ext-body` 滚（在 `scrollTop=0` 量永远绿）；复选框判「第一个元素子节点」走 AST 不用 indexOf；`_silent` 只隐藏全局进度不缩短等待。 | ext-view-ia-refactor-prd.md |
| 语音 | 选型 `sherpa-onnx` + `paraformer-zh-small`；杠杆在运行时（torch+funasr 494.9MB vs 28.8MB）；包 74.3MB，常驻 225.1MB（探针）/266.2MB（服务）。 | agent-voice-input-probe-record.md |
| 语音 | 浏览器够不着 8003 ⇒ 必须主进程代理；未就绪回 503；compose 不发端口、不进 `depends_on`；`torch.set_num_threads` 模型加载后再调无效。 | asr-voice-input-selection.md |
| 语音 | 真实语音质量零验证、Linux x86 未测，这是已知边界，不写成已验。 | agent-voice-input-probe-record.md |
| 参数界面 | 预算滑块是 `type="range"`，必须显式 `step="1"`（默认步长在 16000–1000000 量程上一刀跳 9840）；上下界由后端下发；单独提交不并进 `commitBudget`。 | agent-context-budget-design.md |
| 参数界面 | 记忆轮数是本稿唯一真正要动后端的配置项（`agent_context_turns` 是进程级 Settings，全仓没有按租户覆盖）；「持久记忆」不是布尔值而是一个子系统 + 一条新的提示词回灌路径，本批不实现。 | agent-workbench-design.md |
| 装置 | 前端必须点名提交 `static/agent-dist/`（内容哈希换名，漏了过不了 CI dist 闸门）；有 `.py` 改动必须请用户重启 :8000（无 `--reload`，绝不自己杀）。 | agent-workbench-design.md |
| 装置 | 重构先跑既有用例全绿再动新代码；「没红的用例是空用例」；没变红先怀疑变异再怀疑用例（`update(..., mcp_ext={})` 是顶层按键合并，什么都没改）；变异本身必须先合法。 | agent-workbench-design.md |
| 装置 | 断言「某处不发 X」不能拿全文 `test(src)`（注释和别的块里也有）；新增一个条件之后必须重跑该文件全部变异；`process.exit(1)` 会丢未落地的写入，收尾用 `process.exitCode = 1`。 | agent-workbench-design.md |
| 装置 | 取元素辅助函数一律容空 + `uncaughtException` 兜底；检查器读 `index.html` 指向的 hash 前先 `existsSync`（否则抛栈、一条 ❌ 都没有）。 | agent-workbench-design.md |
| 装置 | AST：`v-if`/`v-for` 是 type 7（DIRECTIVE），9/10/11 是结构性节点；`<template v-for>` 是一个元素节点；`{{ x }}` 独占一段是 type 5；`:class="'rc'+(…)"` 是 type 8（没有 `.content`）；静态属性是 type 6，`propSource` 只认 type 7 ⇒ 那条 `size` 闸门恒绿。 | vue-sfc-template-ast-root.md |
| 装置 | SFC 模板 AST 的根是 `type:0` 容器，第一行必须 `= ast.children[0]`；写成 `walk([ast])` 一个元素都遍历不到 ⇒ 断言恒红（恒红不是静默）⇒ 先怀疑装置再怀疑被测物。 | vue-sfc-template-ast-root.md |
| 装置 | 跑变异前先 `--preflight`（每处必须恰好命中 1 次）；锚文本必须从改后的文件重新生成、别冻结；锚点要锚「这一批没动过的东西」；`--only` 非数字 token 精确优先，没匹配上当场 `die`。 | mutation-harness-batch1-inlined.md |
| 装置 | 变异改动文件后 `mtime` 会变新、`git diff` 可能是空 ⇒ 别拿 mtime 当「我改过它」的证据；`str.replace(old,new,0)` 是替换 0 次不是全部。 | mtime-criterion-false-positive-after-mutation.md |
| 装置 | 「源码里有这一段」不等于「这一段跑得起来」：build 不执行 setup、结构断言只断在不在、变异只证明断言不是空的 ⇒ 静态检查在这一类上结构性失明，补法是真跑。 | agent-workbench-design.md |
| 装置 | 白屏真身：`watch()` 第一个实参在注册那一刻求值，读未初始化的 `const` ⇒ TDZ ⇒ 整屏白页；TDZ 守卫必须下潜到 `ObjectMethod`（key=setup）的 body，扫 `program.body` 恒空。 | agent-workbench-design.md |
| 装置 | 烟雾检查：软链 `node_modules` 必须在 build 之后（`--emptyOutDir` 会清掉）；内容断言必须逐字；它不替代结构断言、不测交互，也看不见「一页几行」⇒ 要另开真 CSS + 真 Chrome 的量尺，拿不到 Chrome 时红着退出。 | agent-workbench-design.md |
| 装置 | 手抄计数一律按实跑打印值回填、不推导，且同步五处：`run_all.js` 总数、逐项和、`CHECKS` 描述、`checks/README.md`、`ci.yml:97`、本文档/`MEMORY.md`。 | checks-count-sync.md |
| 假绿 | 空 catch 判空是死断言（改 AST 语句数）；一个 `sorted()` 能让单跑必绿；变异期望红串不能照自己的话写；变异 red 的形状要写五元组；断言不能照自己写错的模板抄（焊绿）。 | false-green-test-traps.md |
| 假绿 | 「全量绿」不能写进提交而那趟其实 1 failed；拿「N 条求和」当「单次」减是错的；判「某处不发 X」要抠函数体不是全文件 grep。 | false-green-test-traps.md |
| 工作台骨架 | 左栏不要再渲染一次 `ExtView`（一份清单两个写法，第二次改就漏一处）；`TracePanel` 早已是 `.chat-col` 的兄弟节点，「独立第三栏」只是加把手 + 换开关。 | agent-workbench-design.md |
| 工作台骨架 | 侧栏是唯一的换屏入口（无 vue-router，`activeTab` 状态机），撤掉 ⇒ 任务/可用能力/外部工具/调试工作台全部不可达；50px 图标态功能完全相同。 | agent-workbench-design.md |
| 工作台骨架 | 图标判据是「渲成 50px 并排看」不是纸面推形；`brain`→`robot` 只换本模块那个；「六个图标形状互不相似」里的数字是判据，别改成 `\d+`。 | agent-workbench-design.md |
| 工作台骨架 | `nav-sep` 的「技能管理」与「外部工具」同一组（都是平台配置），不是第三个分组；改名后 `key` 仍是 `upload`；`upload` 只挂上传卡卡头，别挂回侧栏。 | agent-workbench-design.md |
| 工作台骨架 | `TRACE_DEFAULT_MIN_W` 是四栏最小宽之和不是拍脑袋；`reserve` 只夹初值、不在 resize 时重夹；936px 门槛当年算错（没算中栏），真门槛 1238/现在 1192。 | agent-workbench-design.md |
| 工作台骨架 | 切屏 `onBeforeUnmount` 会 `abort()` 掐断客户端流，服务端不受影响（`_drive()` 是 `create_task` 脱离响应）；「切回来能捞到」是按 P1 落库推断、没有实测。 | agent-workbench-design.md |
| 工作台骨架 | 侧栏右边缘 `.sidebar-resize` 看着能拖实际拖不动是有意留的（`startResize()` 空函数），不是 bug；两条路等用户挑。 | agent-workbench-design.md |
| 工作台文案 | 面板标题「执行轨迹」→「Trace 观测」，但正文「这是执行轨迹回放」那句不动（说的是数据性质）；UI 名「调试工作台」作为 tab 名已撤，别改成「工作台」。 | agent-workbench-design.md |
| 左栏分组 | 分组仍是 5 组（提示词 / 外部能力包 / 技能 / 知识库 / 记忆）；「分组 2b」是历史编号，位置变了编号没变；与 PRD 五个编号不再一一对应（缺 5 是有意的）。 | agent-workbench-design.md |
| 能力包读面 | 未装配的包不许伪造读写，那一格是 `—`（`SE_NONE` 不在 `SE` 里，断言钉 `SE` 恰 4 个）；管理端点没有远端注解，拿不到 `side_effect`/`readonly`。 | agent-workbench-design.md |
| 能力包读面 | 右栏「入参」三态不许压成两态（拿不到 / 真没有 / 对方没说），压成两态会把第一支渲染成假结论；拿不到回 `null` 不是 `[]`；只读顶层 `properties`，不递归不解析 `$ref`。 | agent-workbench-design.md |
| 能力包读面 | `input_schema` 只发业务入参、只做提示不做闸门；畸形/超大 schema 在装载期已硬闸（≤64KB、`$ref` 只许 `#/`）；不动 `configurable_builtins()`（别回吐 `needs_approval`/`write_op`）。 | agent-workbench-design.md |
| 能力包读面 | 键名写成驼峰会静默少一段、界面看着正常 ⇒ 靠跨文件 wire-name 断言钉住；前端不许自己拼 `mcp__${sid}__${skid}`（拼错没有红灯，只让去重静默失效）。 | agent-workbench-design.md |
| 能力包读面 | `tool_name` 由后端下发，不动 `_norm_skill`；`EXT_PREFIX` 收一处并去读后端 `PREFIX` 逐字比对；名字切两截后 `pre + rest` 必须逐字等于原名，内置行不切。 | agent-workbench-design.md |
| 试跑 | 试跑分段：SSRF 闸门/入参规矩/出口脱敏真跑，并发名额占，每日配额/熔断/指标不碰；绝不复用 `_make_handler`（它的 finally 把 release + record + usage 焊死）。 | agent-workbench-design.md |
| 试跑 | `_run_out` 有 `error` 就把 `ok` 从 `None` 推成 `False`（否则五种失败全显示成「未执行」）；试跑不落 `mcp_ext_calls`、不吃配额、不碰熔断/指标。 | agent-workbench-design.md |
| 导出 | 服务级导出不带工具级配置（`enabled`/`data_egress`/`url_fields`）——「导出了但不生效」的字段比没有更坏。 | agent-workbench-design.md |
| 产品边界 | 不新做「按会话/按次选用哪些能力」（平台两根轴都是空间级）；不加对话屏清单；不给非超管加任何写面；管理面从「看清单那屏」挪到「配连接那屏」⇒ 两屏要来回切一次。 | agent-workbench-design.md |
| 样式细节 | 深色 `--c-accent` 不取 `#818cf8`；头像底与字必须同时不翻；`.nav-item:hover` 的 `#eff6ff` 在深色下是近白块（与 `extraction.css` 共有的 bug）；字号/行高/gap/圆角闭集，别逐字抄 `extraction.css`/`crawl.css`。 | agent-workbench-design.md |
| 样式细节 | 字面量颜色只准 `#fff`（反着写，任何硬编码都会红）；新 token 对没有闸门看着，改色要自己重算；装饰收口留的是「品牌标记」一个来源，不是「留一条能对上 extraction 的规则」。 | agent-workbench-design.md |
| 样式细节 | 深色规则数是 10 不是 11（多出的一行是注释提及）；判据必须判「声明在不在」不是字符串包含；「两个 SPA 并排无色差」管的是 token 的值，不是规则逐字相同。 | agent-workbench-design.md |
| 布局细节 | 筛选栏 `flex-wrap:wrap` 必需；`.tv-list` 有 `overflow:hidden` ⇒ 筛选栏不许有自绘浮层（原生 `<select>` 不在此列，但这是规格推理 + 待真机确认，不写成已证；且 `<select>` 不许带 `size`/`multiple`）。 | agent-workbench-design.md |
| 布局细节 | 「介绍」列必须单行截断，`min-width:0` 是 grid item 的自动最小尺寸闸，不用 `-webkit-line-clamp`，补偿是 `:title`。 | agent-workbench-design.md |
| 布局细节 | 不加 `tabindex`/`role`/`aria-*`（本仓 0 处，不发明新约定，代价=键盘用户拿不到右栏，本批接受）；本仓 `position:sticky` 0 处，不为这屏新开手法。 | agent-workbench-design.md |
| 布局细节 | 换页栏不搬进行区、不放卡外面；`.tv-list{flex:1}` 是「只显示一条」的唯一修法；`.tv-list` 的 `min-height:0` 防两个滚动条并存。 | agent-workbench-design.md |
| 布局细节 | 标题/intro/指路块三处 `flex:none`，卡 `flex:1; min-height:0`；「筛没了」那句必须在行区里；窄屏 ≤1080 行区翻回 `overflow-y:visible`，两份声明同步。 | agent-workbench-design.md |
| 布局细节 | 卡是 `.tools-main` 的最后一个元素子节点（卡下面再长元素 ⇒ 兜底滚动条醒来）；指路块的门必须带 `!app.toolsFailed`（`toolsLoaded` 在失败态也是 true，两句会互相打脸）。 | agent-workbench-design.md |
| 布局细节 | `!hasExternal` 的事实句逐字保留，不复用 `empty_toolset_reason`（它够不着「内置有、外部没有」）；`?` 住在 `<h2>` 里，`canHint` 一处门两处用，空态那行不跟着收进浮层。 | agent-workbench-design.md |
| 布局细节 | 彩虹药丸 v2 底提亮、字压深；`--grad-page` 里的 `var(--c-surface)` 在声明处解析，主题必须挂在 `document.documentElement`；换页栏三处刻意不照抄爬虫。 | agent-workbench-design.md |
| 布局细节 | `goJump` 不自己夹第二次（夹取全交给 `gotoPage`）；py 闸门看不见 `background:` 渐变与 `color:#fff`，靠 js 封条守；`color-scheme:dark` 是全仓唯一一处声明，原生下拉箭头由 UA 画。 | agent-workbench-design.md |
| 布局细节 | 不给既有三个 `<select>` 顺手补 `color-scheme`（登记为债）、不加 `outline:none`、不用 `appearance:none`；「清除」类名 `.tv-flt-clear` 别退回旧名（旧名零断言读，会被静默清理成 UA 灰按钮）。 | agent-workbench-design.md |
| 负断言 | 「可用能力」只读的唯一机械凭据是负断言：模板 0 处 `.tv-svc`/`.tv-op`/`.cap-sec`，脚本 0 处 `app.api(`、不引用 `ExtSkillForm`、无 `useArmConfirm`；写负断言前先把注释挖空。 | agent-workbench-design.md |
| 施工纪律 | 一处静默 bug：把结果写在 `capServers` computed 的包装对象上，下一次重算整份回退，表现是「我删的包自己回来了」；一律落在 `capRaw` 上。 | agent-workbench-design.md |
| 施工纪律 | 「一个外部行都没有」有四种同形成因（只配远端/包被挡/空间关了外部/平台刚重启/压根没配），形状相同不等于成因相同；读时机才是真身（`bootstrap()` 只取一次、冷缓存返回 `[]` ⇒ 改读路径：`onMounted` 重读 + 6s 后只给一次机会 + `onUnmounted` 清定时器）。 | agent-workbench-design.md |
| 施工纪律 | 「不做出站预热」已解除（`mcp_ext_prewarm` + `main.py` 已调 `prewarm()`），后端预热与前端重读是互补的两半。 | agent-workbench-design.md |
| 施工纪律 | 注释里逐字写块注释终止符会让 `node --check` 在几百行后报错；模板串里写反引号会提前闭合；一次遍历同时数两个东西时注释里的字面量会截断宿主。 | agent-workbench-design.md |
| 施工纪律 | 检查器里 `if (capSecEl) { … }` 整块：类名一改就一条都不跑也不报红 ⇒ 必须另加「这个节还在」的独立断言；dist 指纹必须覆盖新段，`index.html` 指的 hash 必须真存在。 | agent-workbench-design.md |
| 施工纪律 | `agent.css` 不进包 ⇒ 类名出现在 bundle 只可能来自模板，可做干净的负断言指纹；跨文件封条直接读后端源文件那一行（`_describe` 的 `head`、`config_store` 的 `tool_name`、`mcp_ext` 的 `PREFIX`）。 | agent-workbench-design.md |
| 施工纪律 | 「挂起点加了一个」类错误要按假 spec 与真 spec 的字段差集找漏洞；一条「没红」的变异改的可能用例不是实现（文件级查重被兜住 ⇒ 断言没判别力）；用例的判别力来自顺序不是断言。 | agent-workbench-design.md |
| 施工纪律 | 巨型锚文本会跟着被钉对象一起变 ⇒ 锚点命中 0 次是空操作不是红；必须从改后的文件重新生成；换根/改结构后逐条回看旧变异锚点还在不在。 | agent-workbench-design.md |

## 8. 原文索引

本次压缩覆盖 40 份源文档。下表是「归档后」的目标路径；本次任务**没有移动、改名或删除任何源文件**，`docs/archive/` 目录当前尚未建立。

| 主题 | 状态 | 原文 |
|---|---|---|
| 总体与模块定位 | P0/P1 已落地 | `docs/archive/agent-design.md` |
| 运行时骨架 / 循环 / 记账 | 设计稿 + 多批落地 | `docs/archive/agent-flows-design.md` |
| 挂起唤醒 / 通知 / 在场 | 已落地（v0.135.0 目标批次） | `docs/archive/agent-await-event-design.md` |
| 政策拦截与终止分档 | 已拍板 + 部分落地 | `docs/archive/agent-policy-termination-design.md` |
| 重试与熔断 | 设计稿（落地记录在 §10） | `docs/archive/agent-retry-breaker-design.md` |
| 上下文预算 | 已拍板 + 落地 | `docs/archive/agent-context-budget-design.md` |
| 强制参数默认值 | 已落地 | `docs/archive/agent-param-defaults-design.md` |
| 闭环归因 / 变更表 | 14a/14c 落地，14b 设计 | `docs/archive/agent-closed-loop-design.md` |
| 运行时钩子（作废） | ⛔ 已作废 | `docs/archive/agent-runtime-hooks-design.md` |
| 工具目录 / 17 内置 | 已落地 | `docs/archive/agent-tools-design.md` |
| 写工具与 HITL | 已落地 | `docs/archive/agent-write-tools-design.md` |
| 采集触发工具 | 已落地 | `docs/archive/agent-crawl-run-tool-design.md` |
| 采集快照读工具 | 设计 + 落地 | `docs/archive/agent-snapshot-tool-design.md` |
| 能力包（1:1） | 已落地 | `docs/archive/skill-pack-design.md` |
| 工具集容器（1:N） | 15a–15d 落地 | `docs/archive/agent-toolset-container-design.md` |
| MCP 客户端 | 已落地 | `docs/archive/mcp-client-design.md` |
| MCP 服务端 | 已落地 | `docs/archive/mcp-server-design.md` |
| 平台 Skill 层 / 能力包 | 已落地 | `docs/archive/mcp-skill-design.md` |
| 技能收敛（一实体两模式） | S1–S7′ 全落地 | `docs/archive/agent-skill-unification-design.md` |
| 技能机制拆除 | 已暂停，只删内容 | `docs/archive/agent-skills-removal-plan.md` |
| 方案（scenario） | 已落地 | `docs/archive/agent-scenario-design.md` |
| 版本与分发 | V1–V4 落地 | `docs/archive/agent-version-distribution-design.md` |
| 按问题裁剪工具集（否决） | ⛔ 当天否决 | `docs/archive/agent-tool-pruning-design.md` |
| 观测阶段 1 | 已落地 | `docs/archive/agent-cockpit-plan.md` |
| 驾驶舱阶段 2 | 已落地（未推） | `docs/archive/agent-cockpit-stage2-design.md` |
| 驾驶舱阶段 2 风险 | 风险登记 | `docs/archive/agent-cockpit-stage2-risks.md` |
| Trace 步号显示 | 已落地 | `docs/archive/agent-trace-step-display-design.md` |
| 任务级轨迹回放 | 已落地 | `docs/archive/agent-task-trace-replay-design.md` |
| 缓存命中 token 口径 | 已批准并实现 | `docs/archive/cost-cache-token-design.md` |
| 效果评估 | 设计待批 | `docs/archive/agent-effect-evaluation-design.md` |
| 保留期 TTL | 已落地 | `docs/archive/agent-retention-ttl-design.md` |
| 长期记忆 | 批 1–5 落地 | `docs/archive/agent-long-term-memory-design.md` |
| 会话附件 | A–F 全落地 | `docs/archive/agent-attachment-design.md` |
| 对话列表 | 三批落地 | `docs/archive/agent-conversation-list-design.md` |
| 调试工作台 | PRD 落地设计 + 施工记录 | `docs/archive/agent-workbench-design.md` |
| 外部工具屏 UI（第一版） | 已批准 + 逐批施工日志 | `docs/archive/ext-view-ui-refactor-prd.md` |
| 外部工具屏 IA（第二版） | 待批准，不替代 UI 版 | `docs/archive/ext-view-ia-refactor-prd.md` |
| 语音输入选型 | 探针记录，真实语音未验 | `docs/archive/agent-voice-input-probe-record.md` |
| 平台化路线图 | 26/27 = 96.3% | `docs/archive/agent-platformization-roadmap.md` |
| 技术评审批次基线 | 2026-10-10 基线 | `docs/archive/agent-technical-review-2026-10-10.md` |

### 8.1 近似重复、可考虑合并的源文件

- **路线图 vs 各批次设计稿**：`agent-platformization-roadmap.md` 几乎逐批复述了 ⑨/⑧/⑬/⑮/⑭ 的要点，且自身状态行有互相矛盾处（批 14b 与批 15）。保留路线图作为排期与账本，细节以各设计稿为准。
- **驾驶舱三件**：`agent-cockpit-plan.md`、`agent-cockpit-stage2-design.md`、`agent-cockpit-stage2-risks.md` 在阶段 1 数据面、Trace 数据源、单实例假设上大段重叠；按「计划 / 实施 / 风险」三份并存即可，别再复制第 4 份。
- **外部工具屏两版 PRD**：`ext-view-ui-refactor-prd.md` 与 `ext-view-ia-refactor-prd.md` 在汇总行、保存/脏标记、卡片警示、拖拽、计数链路上重复；IA 版已声明不替代 UI 版，建议保留主从关系。
- **工具四件**：`agent-tools-design.md`、`agent-write-tools-design.md`、`agent-crawl-run-tool-design.md`、`agent-snapshot-tool-design.md` 在回环 HTTP、HITL、超时与配额上重复；合并时以 `ToolSpec` 契约做唯一接口。
- **技能三件**：`agent-skill-unification-design.md`、`agent-skills-removal-plan.md`、`agent-version-distribution-design.md` 在实体、配额、版本历史上重复；拆除计划已暂停，保留它作为「已删内容清单」。
- **MCP 三件方向不同**：客户端 / 服务端 / Skill 层不是重复，唯一交叉是 `mcp` 依赖与 `describe_capabilities`，合并会丢掉方向相反的风险面。
