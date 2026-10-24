# 挂起唤醒（C 批）：让调度任务**等采集跑完**再自己继续，跑完提醒发起人

> **这是什么**：本批的**实现文档**（不是计划、不是评审输入）。计划稿是会话内产物。
> 前置：[`agent-cockpit-stage2-design.md`](agent-cockpit-stage2-design.md)（阶段 2 后端地基
> —— 任务生命周期 / 断点 / 幂等 CAS / HITL 都是它的产物，本批是**在这个骨架上加第六态**）·
> [`agent-crawl-run-tool-design.md`](agent-crawl-run-tool-design.md)（`crawl_run` 工具本体）·
> [`agent-workbench-design.md`](agent-workbench-design.md)（前端对话屏）。
>
> **写作时点**：2026-09-28；HEAD = `4c65309` = **`v0.134.0`**（已推送）。
> 本批**未提交**，工作区状态。目标版本号 **v0.135.0**。
> ⚠️ 文中的行号是**写作时实测**的，会漂；结论不会。凡「必读某文件头」的地方，
> 去看**文件头**而不是本文 —— 那份注释与代码一起改动，本文不会。

## 0. 一句话

给 agent 任务加**第六态 `waiting_event`**：工具调用**拿到结果之后**（不是之前）挂起、
把「在等哪条 crawl run」**落成两个列**，由**后台收敛器轮询 `crawl_runs` 行**判定终局、
用**第三把窄 CAS** 抢到唯一执行权后从断点恢复；恢复时给模型注入一条
**「你等的那件事结束了，结果是 X」**的如实正文，让它接着把分析做完。
任务真**终局**时，给**发起人本人**推一条站外提醒（邮件/企微），
但**只在他已经不在场时**推 —— 在场事实由对话屏心跳落库。

**没有它时的实况**：用户在 `/agent` 说「拿到 X 源的采集数据再分析」，模型调 `crawl_run`
⇒ 端点**秒回** `run_id` ⇒ 工具返回文本明写「抓取在**后台**进行、不等它抓完」并叫模型**别等**
⇒ 模型当轮收尾，用户拿到一句「已开始采集，稍后自己去看」，**分析这件事没做**。
若模型硬等，则撞 `agent_max_iters`（**现值 8**，2026-09-28 由 5 改；见
`config.py` 那条注释里的耦合复核）/ `agent_total_timeout`（**现值 300s**，2026-09-28
由 240 改）而触顶，
而采集要**几分钟** ⇒ **结构上不可能等到**。

⇒ 这不是模型能力问题，是**本仓根本没有「等」这个动作**：`run_id` 只作为字符串进模型上下文、
**不落任何列**，且 `agent/` 被 AST 硬闸禁止 import `crawl.*`（见 §1 第 1 条）。

---

## 1. 唯一的架构级决定：**轮询落库行**，而不是「爬虫终局时回调」

三条独立理由指向同一个答案。这一条定了，剩下的都只是接线。

1. 🔴 **`agent/` 不许 import `crawl.*`** —— AST 白名单硬闸
   （`agent/__init__.py` 的模块 docstring；`runner.py` 里那段「连函数内懒导入都拦」的
   说明）。回调要写在 `crawl/runner.py` 里并 import agent 侧的东西 ⇒ **直接撞红线**。
   本仓既有解法是**注入**（`distributed_lock` / `lock_is_held` / `held`，
   形状照 `crawl/runner.py::_RunLease`）—— 而注入只能传进来一个**查询函数**，
   不能反向回调。
2. 🔴 **进程内事件会静默漏掉三处终局**。`_execute_run` 的 `finally` 只覆盖在跑的那些分支；
   另有**三处**在它之外写终局：崩溃残留接管、`runs_store` 的 stale 清扫、
   `fail_continuous_run`。钩子方案在这三条路径上**永远不会唤醒**，
   而症状是「任务一直挂着」—— 静默。
3. 🔴 **多副本下进程内事件必坏**，且本仓对此有成文硬纪律：
   `agent/control.py` 开头把 crawl 的 `request_signal` 立为**反例**并写死
   「⛔ 绝不允许出现 `asyncio.Event` / 内存标志 / 全局信号表之类的加速通道……
   失败形态是**静默的**」。

**而落库行是现成的**：`crawl_runs.status` + `finished_at` 在 `finish_run` 里 commit，
且回写在释放 run 租约**之前**。
⇒ **本批对 `crawl/` 零改动**，也不碰那条 AST 红线。

**反面代价（如实登记）**：唤醒延迟 = 轮询周期（默认 15s），且多一次库往返。
对一个「等几分钟」的场景，15s 的清醒度毫无意义 —— 用户连页面都不在。

---

## 2. 状态机：第六态 `waiting_event`（**零 DDL 加状态**）

`agent_tasks.status` 是 `String(16)` 且**无 CHECK 约束** ⇒ `waiting_event`（13 字符）
不需要任何 DDL；词表在 `agent/task_store.py` 里加一个常量，
**⛔ 不进 `TERMINAL_STATUSES`**。

| 状态 | 谁能让它离开 | 断点 | 出口（CAS） |
|---|---|---|---|
| `paused` | 用户点「恢复」 | 有 | `claim_resume` —— 谓词 `status='paused'` |
| `waiting_human` | 人批准 / 拒绝 | 有 | `decide` + `claim_after_decision` —— 谓词 `status='running' AND owner_instance=''` |
| 🆕 `waiting_event` | **采集终局** / 超期 / 用户「跳过等待，继续」 | 有 | 🆕 `claim_awaited` —— 谓词 `status='waiting_event'`（**不带 owner 条件**） |

### 2.1 🔴 三态绝不能合并，也绝不能把三把谓词放宽成一个 `IN (...)`

**出口不同**（谁按的按钮不同）。把 `waiting_event` 并进 `paused` 的后果是：
用户点一次「恢复」就把一个**采集还没跑完**的任务放行，模型拿到一个**不存在的**
「采集结果」—— 比现状更坏，因为那是**编**（现状至少是诚实的「没等」）。
这与阶段 2 记下的 `paused` / `waiting_human` 不合并是**同一条纪律**。

`claim_awaited` 刻意**不带 owner 条件**：挂起的任务**没有执行体**
（不在任何副本的 `_TASKS` 里），`owner_instance` 那一列此刻是**旧副本的名字**，
不是「有人在跑它」。带上它 ⇒ 换过副本部署过的任务**永远醒不过来**。

### 2.2 必须逐个处理的 switch（漏一个的症状写在括号里）

| 位置 | 改动 | 漏了会怎样 |
|---|---|---|
| `request_control` 的 `stop` 分支 | 等待三态都纳入 | **点了终止没反应**（等待期无执行体轮询 `control_req`，只能当场落终态）|
| `_emit_terminal` | 第四档：`KIND_AWAIT → waiting_event` + 写 `await_*` 两列 | 落成 `paused` ⇒ 用户能放行一次没跑完的采集 |
| `begin_resume` 的 409 文案 | 加一句指名道姓的「任务正在等待采集完成」 | 用户看到无机质的 `conflict` |
| `reconcile_on_startup` | **不动**（只收敛 `running`） | 若也去碰 `waiting_event` = **两份收敛实现**（本仓对「唯一实现」的纪律）|
| `TaskCard.vue` 状态表 | 「等待采集完成」+ 「跳过等待，继续」按钮 | 界面显示英文原串 / 等待期只剩「等 15 分钟」或「杀掉」 |
| `GET /agent/tasks` | 零改动（只筛终态 ⇒ 自动可见） | — |
| 🆕 `POST /agent/tasks/{id}/viewed` | 打「在场」时间戳 | 通知判据恒为「不在场」⇒ **人人都会收到提醒** |
| 🆕 `POST /agent/tasks/{id}/skip-wait` | 「跳过等待，继续」 | 见上 |
| 路由注册顺序 | 两个新端点注册在 `/{task_id}` 之前 | **404 吃掉**（本仓有前科：`/chains/export`，见 §9-7）|
| 🆕 等待期三颗键的**图标与 hover 填充** | `TaskCard.vue` 的 `go` / `danger` / `leave` 三档 + `agent.css` 三段 | 三颗键只能靠读字分辨 —— 这正是 2026-09-28 报障时被读错的那一步 |

> 🆕 **等待期三颗键的视觉约定**（2026-09-28，用户当天两条报障带出来的）
>
> | 键 | 图标 | hover 填充 |
> |---|---|---|
> | 跳过等待，继续 | `play`（▶ 往前走）| 蓝（`go`）|
> | 终止采集 #N | `stop`（■ 方块）| 红（`danger`，唯一不可撤销的那一件）|
> | 结束对话 / 终止 | `stop`（同上）| 琥珀（`leave`，等待期）／红（`danger`，其余状态）|
>
> 🔴 **「结束对话」与「终止采集」同形是用户拍板的结果**，不是漏改：他先问「为啥是同一个
> svg」、改成 `logout` 门形之后又说「要不还是都用同一个 svg 吧」。⛔ 别再按"两两不同"去
> 改回来 —— 区分这两颗键的责任在**文案与 hover 色相**上（两处都有断言）。
> ⚠️ `icons.js` 里那个 `logout` 同时被删（零引用）；`pause` 是同一批顺出来的另一处撞脸
> （「暂停」原先也用方块，而方块属于不可恢复的「终止」）。
> ⚠️ 判据分两处：**结构**在 `frontend-agent/checks/task_end_truthfulness_check.js`（哪颗键挂
> 哪档、图标是不是那两个），**色对与对比度**在 `tests/test_agent_css_scale.py::
> test_三颗键的_hover_填充各自达_AA`（现算两个主题，深色那两个浅底 token 要解 `color-mix`）。
>
> 🆕 **说明块**（那几行"哪颗键干什么"）：外面套一圈**浅虚线框**（`.tk-legend`），键名用
> `<b>` + `--c-accent`。🔴 键名**不**用斜体：中文没有真斜体，浏览器只是把字强行倾斜
> —— 用户看过之后的问题是「目前是斜体吗」，认不出来就等于没强调。
> ⚠️ 框里**不许加底色**（加底 = 把 11px 的 `--c-text-muted` 挪到一个没验过的底上）；
> 框线也**不许用 `--c-border`**（对卡片底只有 1.12:1 / 1.03:1，深色下等于没画）。
> 色对由 `test_虚线框在两个主题下都看得见` 现算。

---

## 3. 落点：「在等什么」= **四个新列**（不塞快照）

### 3.1 为什么是列，不是 `agent_task_checkpoints.payload`

阶段 2 的先例是「`decision_id` 塞快照 ⇒ 零迁移」。本批**刻意不照抄**：

- 🔴 收敛器必须**跨租户、跨用户**找出所有等待中的任务，而 `AgentTaskStore` 的每个查询
  都过 `_scoped()`（`tenant_id` + `username` 双条件）。塞快照 ⇒ 收敛器要么绕开 `_scoped`
  去读**可能很大**的 payload，要么**失明**。
  **两列让收敛器只读 `agent_tasks` 一张表、一句 WHERE。**
- 任务屏要显示「在等哪条 run」⇒ 列比 JSON 好用。
- **单一事实源**：唤醒判定只认列里的 `ref`，⛔ 快照里不再放一份（两份必然漂移）。

```
await_kind      String(32)  NOT NULL DEFAULT ''   非空 = 正在等某种外部事件（今天只有 'crawl_run'）
await_ref       String(64)  NOT NULL DEFAULT ''   该事件的标识（crawl run_id）
await_deadline  DateTime    NULL                  NULL = 无截止（⚠️ 落库时一定会给值）
last_viewed_at  DateTime    NULL                  「在场」事实：最后一次有人看这条任务
```

`last_viewed_at` 与等待无关，是**通知判据**的载体（§6），但同样落在这张表上：
终局那一刻 `_emit_terminal` 手上就是这条任务的 store，**同一张表、同一个 store、
零新查询路径**。

🔴 **两个字符串列 `NOT NULL DEFAULT ''`** —— `ALTER TABLE ... ADD COLUMN ... NOT NULL`
在 MySQL 严格模式下**必须**带默认值（否则 1364），而存量行回填成 `''`
恰好就是它们本来的语义。🔴 **两个时间列刻意可空、无默认** —— `NULL` 本身就是有意义的
取值（「从未心跳 / 从未被看过」），编一个 `'1970-01-01'` 会让读侧拿到一个
**看起来是事实**的错结论（通知会因此判「他在看」⇒ 静默失声）。

### 3.2 两条腿同构 + 一条迁移

- `models/agent.py` 加四列；
- `models/base.py::init_meta_db()` 里**无条件**调的 `ensure_agent_task_tables()`
  里懒补这四列（与 `ensure_cost_record_cache_columns` 同款兜底）⇒ **重启即自愈**；
- 外加一条 alembic 迁移 `a8b9c0d1e2f3`，DDL 用自省守卫包住（幂等），
  与运行期那四个常量**逐字一致**。

两条腿各管一半：**迁移**管「先 upgrade 再重启」，**运行期兜底**管「先重启再 upgrade」
（生产库的 `alembic_version` 长期落后于实际 schema）。缺列的失败形态是
**整个智能调度页 500**，不是「少个功能」—— 它们是 ORM 映射列，映射列**必定**进 SELECT。

### 3.3 收敛器 `agent/awaiter.py` = 唯一实现

```python
async def sweep_awaited(*, probe, role_of, lock=None, wake=None) -> int:
```

- **`probe(租户, ref) -> 行 dict | None` 由组装根注入**（`main.py` 传 crawl 侧的只读行查询）
  ⇒ agent 侧**零 `crawl` import**，AST 闸门保持绿。
- **`role` 也现查**（同类注入）：唤醒没有 HTTP 请求可依，「当下」= 现在去用户库读一次。
  查不到 ⇒ 落到 `viewer`（**最小权限**，fail-closed 方向是降权，不是「不唤醒」）。
- **幂等靠 CAS，不靠「只有一个副本在跑」**：不需要分布式锁 —— 加锁反而会引入
  「锁没拿到就不唤醒」的静默漏醒。
- **单条任务的异常只影响那一条**（记 warning 继续下一条）：一条坏行不该让排在它后面的
  所有任务永远醒不过来。

#### 终局谓词（**这张表就是本模块的判据本体**）

| `crawl_runs.status` | 判定 | 理由 |
|---|---|---|
| `success` / `partial` / `empty` | ✅ 终局，唤醒 | 三种收尾 |
| `error` **且**已布防重试 | ⛔ **继续等** | `_apply_retry_schedule` 会再跑一轮 ⇒ 不是终局 |
| `error`（无重试）| ✅ 唤醒（**失败**）| 重试用尽 / 不可重试 ⇒ 这就是结局 |
| `cancelled` | ✅ 唤醒（**被终止**）| 停机接管或用户终止 |
| `paused` | ⛔ **继续等** | 爬虫的「任务暂停」**可再继续**（任务历史能点「继续」）⇒ 不是终局，由 deadline 兜底 |
| `running` / 行不存在 | ⛔ 继续等 | 字面意思 / id 自增不删 ⇒ 只可能是库被人工改过，记 warning + deadline 兜底 |
| `continuous=1` 的父行 | ⛔ **永不唤醒** | 持续任务是永久累加行、**没有终局**（`rounds` 每轮 +1）⇒ 只能靠 deadline。⚠️ 防御性：`crawl_run` 工具打的是 manual 端点，恒 `continuous=0` |

⚠️ **顺序**：`continuous` 与 `next_retry_at` 两条都在读 `status` **之前**判 ——
它们是**比 status 更强的条件**（一条 `error` + 已布防重试的行，只看 status 会当场唤醒，
而它几分钟后会自己再跑一轮 ⇒ 模型基于一份**马上要过期**的结果做分析）。

🔴 **`next_retry_at` 判真假，⛔ 不判 `is not None`**：注入进来的那份行由
`crawl/runs_store.py::_row_to_dict` 造，它把没布防重试的行写成 **`""`**
（`str(r.next_retry_at) if r.next_retry_at else ""`）—— 判 `is not None` 会让
**每一条 `error` 都永远不唤醒**（表现 = 任务挂着直到 deadline），而这是本模块最容易写错、
又最难在用例里发现的一处（`""` 与 `None` 在真实探测器上都长得像「有空值」）。

#### 调度

- 常驻循环照 `background.py` 的既有巡检模式，新配置 `agent_awaiter_poll_s = 15`。
  ⚠️ **与 `agent_task_poll_ms`(500ms) 刻意不同量级**：那个读的是**执行体自己那一行**
  （便宜、要快），这个是**跨任务扫表**且等待是分钟级。
- 循环**先睡后扫**：进程刚起来时 `reconcile_on_startup` 在收敛残留行，
  此刻立刻扫只会与它抢 CAS（抢到了也无害，纯属白做）。

---

## 4. 挂起点与恢复点

### 4.1 挂起点：**K3′·await** —— 结果已拿到之后，不是 K1

🔴 位置是本设计的要点：K1（工具**发出前**）是最干净的边界，但那里采集**还没启动**
—— 在 K1 挂起等于「用户批准后任务停住、采集压根没跑」。

⇒ 挂起判据：**一次成功的工具调用返回之后、下一轮模型调用之前**，若
`spec.awaits_event` 非空且能从结果里取到 `ref` ⇒ 抛 `control._Paused(kind=KIND_AWAIT)`。
既有 `except control._Paused` 会自动落快照并返回 `paused=True`，
**主循环一个字都不用改**（HITL 的 K1′ 是同一个反例的正面用法）。

⚠️ **判据全部从注册表读出来**（`spec.awaits_event` / `spec.await_ref_of`），
⛔ 不写 `if spec.name == "crawl_run"` 这种按名字的特例 —— 与 `replayable` /
`needs_approval` 同类，必须是**可在注册表里逐条读出来的性质**。

### 4.1b 🔴 挂起点有**两处**，不是一处（2026-09-28 用户报障后补的那一处）

**症状**：在智能调度里让 agent 跑一轮采集 ⇒ 界面弹出「是否批准 `crawl_run`」⇒
点批准 ⇒ **界面立刻显示「任务已完成」**，而工具返回的原话明明写着
「抓取在**后台**进行、不等它抓完」。这条正是本批要消灭的那个症状，**在批准那条路上复发**。

**成因是位置**：被批准的那次调用由 `_prepare_resume` 执行，而 `_prepare_resume` 跑在
`run_agent` 的**主循环之外** ⇒ §4.1 那处 K3′·await 判据**盖不到它** ⇒ 没人看这一步要不要
等 ⇒ 直接进下一轮 ⇒ 模型按工具原话收尾 ⇒ 落 `completed`。

🔴 **这不是边角情况，而是真实链路上唯一的到达方式**：真 `CRAWL_RUN` 是
`needs_approval=True`（[tools.py:1296](../../src/octoever/agent/tools.py#L1296)）⇒
**每一次**调它都必然先进 K1′ 闸门等人点头 ⇒ **每一次**都从 `_prepare_resume` 里被放出来。
A1（不经确认的挂起）覆盖的是另一条路，两条都必须有。

⇒ 恢复入口在进主循环**之前**再判一次：

```python
    try:
        # K3′·await（恢复入口）—— 刚刚在 `_prepare_resume` 里真跑过的那一步
        if controllable:
            await _suspend_for_await(store, task_id, specs, resumed)
        async with asyncio.timeout(total_timeout):      # ⚠️ 必须在它之前
```

配套三处（缺一条这条修复就是假的）：

| 改动 | 漏了的后果 |
|---|---|
| `_prepare_resume` 回传 `executed`（`interrupted` 重放 + `awaiting` 批准两支**真跑过**的行） | 拿不到「刚跑过哪一行」⇒ 判据无从下手 |
| 调用方解 4 元组（`resumed`） | 同上（只多解一个名字，但**空表 = 永不挂起**，静默） |
| `iters = start_iter`（原本写死 `0`） | 恢复入口这次挂起**没进过主循环** ⇒ 重新落的快照轮次号被清零，`agent_tasks.iters` 与 Trace 面板一起显示「第 0 轮被中断」 |

⚠️ 位置必须在 `async with asyncio.timeout(...)` **之前**：这不是「跑一轮」，是补判上一次
暂停之前那一步的后果 —— 套进超时里等于把用户的批准也计进本轮预算，且超时会把一次
**已经发生**的挂起改写成降级答案。

⚠️ `_suspend_for_await` 本身**一个字都没改**（它按行判，不关心行是哪来的）——
唯一实现仍然只有一份，这正是「回传行列表」而不是「在这里另写一段判据」的理由。

### 4.2 恢复点：注入一条**如实**的正文

恢复路径有现成先例：`_note_gone_tools` 在 `_prepare_resume` 之后往 `messages` 里
补一条平台通知。本批加它的兄弟 `_note_awaited(messages, outcome)`，**逐档如实**
（照 `crawl_run` handler 那条「绝不把失败说成成功」的纪律）：

| 结果 | 注入的正文（要点） |
|---|---|
| `success` | 已完成：抓取 X 条、产出 Y 条，数据已入库 |
| `partial` | 已完成但**不完整**（漏抓 / 有失败页）：X / Y |
| `empty` | 已完成但**本轮 0 产出** |
| `error` | **失败**：`<error 原文>` |
| `cancelled` | 被**终止** |
| 超期 / 用户点了「跳过等待，继续」| 在你等的时限内**没有结束，状态未知**；⛔ 不要假定它已完成或没发生 |

🔴 **不替模型做主张**：不自动分析、不自动重试采集、不自动换源 —— 只把事实交代清楚，
下一轮由模型自己决定（同「pending 不替模型补跑」那条纪律）。

🆕 **2026-09-28 追加（快照读面批，用户点头要，权威稿 = `docs/archive/agent-snapshot-tool-design.md` §4）**：
三个"已完成"档各多一支 `tail` —— **`target_table` 非空**时说「数据已写入 `X`。」；
否则（**没落库**、`ref` 非空、`produced` > 0）说「本轮数据**没有落库**（该采集源配置为
只留存快照）；可用 `crawl_run_snapshot` 读这一轮的明细（run_id=…）。」。
两支**互斥**（`elif`），`produced` 为 0（含 `empty` 档）时**不邀请**模型去读一份空快照。
本表原先**没有任何断言**（全仓 `你等的采集任务` 零命中）⇒ 该批自带 A13 / A13b / A13c 三条用例。

### 4.3 与 `replayable=False` 的交互（**本批最贵的误伤面**）

`crawl_run` 是 `replayable=False`。**挂起发生在结果拿到之后** ⇒ 快照里那一步是 `done`
⇒ 恢复时按 `done` 回放**结果文本**，**不会二次调用端点**。

这条组合**天然正确**，但它正是本批最贵的误伤面（重放 = 再烧一次当日配额），
故有用例点名钉住（A2），且它的判据是**可观察的后果**（模型拿到的是快照里的文本），
不是「调用计数」—— 因为 `_missing_rows` 与 `_prepare_resume` 的 dispatch
是**两道独立的闸**，任何单点变异都造不出真正的第二次端点调用（见 §7）。

### 4.4 预算（⚠️ 代价如实登记）

等待期间**没有执行体**（不在 `_TASKS` 里）⇒ `asyncio.timeout` 与 `max_iters`
**都没在跑**；恢复时 `run_agent` 被重新进入 ⇒ **全新一段墙钟**（现值 300s，2026-09-28
由 240 改），但轮次预算**接着算**、不重开（见 §9 第 3 条那次订正）。
墙钟那一瓣是既有 resume 语义，本批免费拿到。
⚠️ 代价：反复「采集→等待→唤醒」可以把一个任务的墙钟拉得很长。本批**不加限流**
（`resume_count` 已在列上可观测）。

---

## 5. 工具与配置的接线

### 5.1 `ToolSpec` 加两个声明式字段（今天只有 `crawl_run` 标）

```python
awaits_event: str = ""                              # 事件种类名（今天只有 "crawl_run"）
await_ref_of: Callable[[dict], str] | None = None    # 从端点 JSON 取 ref 的**纯函数**
```

`_crawl_run` 已在解析同一份 JSON（`data.get("run_id")`）⇒
`await_ref_of=lambda d: str(d.get("run_id") or "")`。
`_run_one_tool` 需要把 ref 透出来（它今天只返回文本）⇒ 返回值加一个 meta
（**加法改动**，既有两个调用点不受影响）。

### 5.2 配置

| 键 | 默认 | 理由 |
|---|---|---|
| `agent_awaiter_poll_s` | 15 | 跨任务扫表 + 分钟级等待（与 500ms 的**读自己那一行**刻意不同量级）|
| `agent_await_deadline_s` | 900 | 🔴 **唯一不可省的一项**：没有它，一条 `crawl_runs` 行若因任何原因永不进入终局，任务就**永久停在 `waiting_event`** —— 症状是「界面永远转圈、用户什么也做不了」，比「不等」更坏。900s 按「采集实测几分钟 + 余量」定；**调小会让正常的长采集被腰斩** |
| `agent_presence_window_s` | 60 | 「还在场」的判定窗口。🔴 **不变式：前端心跳 15s 必须显著小于它**（4 倍余量），否则判定在边缘抖动 |

### 5.3 等待期间的三个出口

- **「恢复」→ 409 + 一句人话**（谓词写死 `waiting_event`，天然取不出）。
- **「终止」→ 当场 `failed`**（§2.2 那条）。
- 🆕 **「跳过等待，继续」→ `POST .../skip-wait`**：**复用同一条唤醒路径**
  （同一把 `claim_awaited` CAS、同一个恢复入口），只是把注入的正文换成
  **「用户选择不再等待；采集状态未知」**（§4.2 的超期那一档）。
  - ⛔ **绝不顺手替模型补一次采集状态查询**；也**不取消那条 crawl run**
    （它该跑完就跑完，采到的数据落在采集侧，用户去「爬虫采集」照样看得见）。
  - 记 `resume_count+1`，与自动唤醒同口径。
  - 并发免费正确：用户点「跳过等待，继续」的同一瞬间采集刚好跑完、收敛器也醒了它 ——
    `claim_awaited` 只有一个赢家，输的那个什么都不做（前端拿到 409，刷新即可）。

---

## 6. 通知：任务终局 → 告知发起人

### 6.0 拍板结果（四条，全部按推荐）

| # | 决定 | 落进代码是什么 |
|---|---|---|
| 1 | 本批 = **C 本体 + 站外提醒**（站内通知中心留后批）| 只做 `deliver_alert` 那条路；**不建通知表** |
| 2 | 站外**只发发起人本人** | `deliver_alert(..., owner_user_id=<发起人>)` |
| 3 | 判据 = **落库「在场」+ 前端心跳** | 新列 `last_viewed_at` + `POST .../viewed` + 对话屏 15s 定时器 |
| 4 | 等待期**做「跳过等待，继续」** | §5.3 |

### 6.1 🔴 判据为什么必须先「造出来」：服务端今天查不到连接在不在

用户选的判据是「看**连接还在不在**」。实测本仓的语义**相反**：
uvicorn 的 `send()` 遇到断连是 **`return`（静默丢弃）**、不抛异常，
断连**不取消**任务（阶段 2 §1.1 已逐行核过）⇒ **SSE 生成器永远不知道自己已被抛下**，
它继续往虚空里 `emit`。「有人在看」这件事**今天不存在任何载体**。

⛔ **不许拿「任务在不在本副本的 `_TASKS` 里」代替** —— 那说的是**执行体在不在**，
不是**人在不在**。

⇒ 造一个**落库的在场事实**：
- 新列 `agent_tasks.last_viewed_at`；
- 🆕 `POST /agent/tasks/{id}/viewed` —— 🔴 **必须是 POST，不许让 GET 顺手写**
  （本仓有前科：`GET /progress` 因写副作用出过 bug，已改成纯只读）。同一个 GET 会被轮询、
  被预取、被缓存层重放 ⇒ 让读顺手写时间戳 = **用一个不可控的频率伪造在场事实**。
- 前端：**对话屏在任务非终态期间每 15s 打一次心跳**（含 `waiting_event` 期间
  —— 那正是最需要它的时段）。判据是「**被 `watchTask` 盯着的任务**」，
  ⛔ 不是「这一屏开着」—— ⚠️ **这句话第一版写得太满了，见 §6.1b**。
- 判定在**注入侧**做（通知策略是 alerts 的事，不是状态机的事）：
  `last_viewed_at` 为 `NULL`（**从没看过**，含 API 发起 / 没来得及打第一次心跳）
  ⇒ 判**不在场 ⇒ 推**。⚠️ **失败方向朝推，不朝「静默不推」**。

### 6.1b 🔴🔴 「页还开着」≠「有人在看」：心跳补两条代理量（2026-09-28 用户报障后收紧）

**症状**：人不在那块屏前，服务端仍报「任务 `c939853863a0` 的发起人还在场
（`last_viewed_at=2026-09-28 01:19:34`）⇒ 不推送」，**非要关掉页面才判离场**。
日志里那一跳距终局只 2 秒 —— 它不是陈旧值，是真的在持续打。

**根因**：第一版的判据 = 「这条任务的对话屏组件还挂载着」，而 `setInterval`
在**页开着但没人看**时照跳：

| 场景 | 浏览器行为 | 第一版判成 |
|---|---|---|
| 页在**另一块显示器**上开着 / 窗口被别的窗口盖住 | **根本不降频**（仍是 active tab，`visibilityState === 'visible'`） | 在场（错） |
| 标签页切到后台 / 最小化 | 定时器降到 ~1 次/分，而 1 分**恰好压在**服务端 60s 窗口上 | 碰运气 |
| 关掉页面 | 组件卸载 ⇒ 停跳 ⇒ 60s 后过期 | 离场（对） |

**修法**（`ChatView.vue`，两条**代理量** —— 网页**物理上**测不到眼球）：

1. **页在后台**：`visibilityState === 'hidden'` ⇒ 这一跳不发（`visibilitychange` 切回来立刻补一跳）；
2. **本机 60s 内没有任何输入**：`mousemove/mousedown/wheel/keydown/touchstart/scroll`
   （+ 窗口重新获得焦点）记时间戳，`IDLE_MS` 内没有 ⇒ 这一跳不发。

两条合并成**唯一判据入口** `presenceAllowed()`，`pingPresence()` 先判后发；
「从离场回到在场」时立刻补一跳（`if (!presenceOn) pingPresence()`）——
否则「人刚回来、任务恰好在这 15s 里跑完」会被判成不在场。

🔴 **两条都朝「判你离场」偏，也就是更容易推** —— 与 §6.1 那条「失败方向朝推」
同向；⛔ 方向反过来（把在场放宽）等于让通知**静默不发**，那正是这一列存在的理由。
🪤 **代价如实登记**：盯着长答案读、手不动，也会被判离场而多推一条。

⛔ **刻意不用「窗口有没有焦点」（`document.hasFocus()`）**：两块屏正常使用时焦点
常在另一个窗口，那会把**真正在看的人**判成离场；同理**不听 `blur`**。

🪤 **两个数是一对不变式，跨文件**：前端 `PRESENCE_MS = 15s` · `IDLE_MS = 60s`
vs 服务端 `agent_presence_window_s = 60` ⇒ 闸门 `tests/test_agent_presence_heartbeat.py`
把这三个数一起断言（改任一个都要同时看另两个）。

### 6.2 三个必须一起做的前端配套（否则这一半是假的）

1. **心跳**（上条）。
2. 🔴 **任务从非终态翻成终态时，对话屏要把答案拉回来**。等待中的任务**没有开着的流**
   （收到 `waiting_event` 那一帧后流就关了）⇒ 不补这一段，用户会「看着屏幕、
   心跳算他在场、于是不推通知、而界面上什么都不变」——
   **通知与界面同时沉默**，是本设计最坏的失效形态。
   （实现：`watchTask` 的终态分支只对 `completed` 调 `reloadFromServer()`；
   其它终态保留屏幕上的东西 —— 服务端的轮次行是「跑完才落」的，
   被终止的任务照着服务端重画会把用户的问题连同半截答案一起抹掉。）
3. `TaskCard` 增加 `waiting_event` 的文案与「跳过等待，继续」按钮。

### 6.3 投递：**必须注入**（`agent/` 不许 import `alerts.*`）

🔴 `tests/test_agent_tools.py::_violations` 是**白名单**闸门，
`_ALLOWED_OCTOEVER = {"config","utils","models","cost","llm","db","metrics_business"}`
⇒ `octoever.alerts` 会被判「禁止 import 业务模块」而**当场变红**。
⇒ 照 `ScheduleEngine.set_executor` 那个既有形状，**由组装根注入**：

- 🆕 `agent/notifier.py`（唯一接缝）：`set_notifier` / `notify_terminal` / `TerminalNotice`。
  🔴 它**只递信封、不做判定**（判定是投递策略，住 alerts），且**永不抛**
  （终局落库是主线，通知是支线）。
- 🆕 `alerts/task_notice.py`（实现侧，住 alerts 因为它才是**投递策略**）：
  窗口判在场 → 不在场才投 → `deliver_alert(store, _targets(store, username), msg,
  owner_user_id=username)` → 每个返回的 `AlertHistory` 盖
  `rule_id="agent_task_done"` 后 `store.add_history`。
  ⚠️ 投递清单 = `_targets()` = **该用户亲手启用过的那些个人渠道**（平台共 5 档：
  企微/飞书/邮件/Webhook/短信，`store.py::_ensure_default_channels` 的 `name_map`）；
  一档都没启用 ⇒ 回落到**一档**去留那条「未配置或未启用，本条告警没有发出去」的记录
  （**只能一条** —— 给全集就是每条任务刷 5 条红行）。
  🔴 **第一版写死 `["email","wecom"]` 且理由错了**（注释说「`webhook` 不在渠道表里」
  —— 它在，`senders.py` 5 个 sender 齐全）⇒ 「只启用了飞书」这种完全正常的配置
  会**一个渠道都不走**：用户 2026-09-28 报的「配了渠道却没收到」正是这一条。

🔴 **慢半必须 fire-and-forget 且持强引用**：`deliver_alert` 自带 `timeout=15` ×
`retries=3` ⇒ 最坏 ~45 秒，绝不能让这 45 秒挂在终局那条路上（`finish` 已落库，
但 SSE 的 `done` 帧还压在这里 ⇒ 界面要多转 45 秒）。
照 `crawl/runner.py::_INFLIGHT` 的 `asyncio.create_task(...)` + **强引用集合**
——裸 `create_task` 的返回值可被 GC 回收、**告警静默不发**。
⛔ **通知失败绝不能反噬终局**：`notify_terminal` 内部 `try/except` 只记 warning。

### 6.4 挂在**哪一处**终局：一条，其余三条如实登记

agent 的终局写入**不止一个口**：

| 写入点 | 本批发不发 | 理由 |
|---|---|---|
| `_emit_terminal` 的 **completed** 分支 | ✅ **发** | 用户要的就是这一条：「任务已完成，可登录查看」|
| `_emit_terminal` 的 **stop → failed** | ✅ 发 | 执行体在场、载荷完整；且「失败了」比「成功了」更值得告知 |
| `request_control` 的 stop 分支 | ⛔ 不发 | **用户刚亲手按的按钮**（等待期没有执行体轮询 ⇒ 只能当场落终态），他就在界面上 |
| `reconcile_on_startup` / `mark_stranded` | ⛔ 不发 | **异常收尸**（进程崩过 / 重启对账），载荷不完整；且同一 `failed` 终态在任务列表里照样看得见 |

⇒ 挂点 = `_emit_terminal` 里 `finish(...)` **CAS 成功之后**，按 `task_id` 用
`job.store.get()` **重读一行**（要**新鲜**的 `last_viewed_at`，⛔ 不许用循环开始时的旧行）
⇒ 组装 `TerminalNotice` ⇒ `await notify_terminal(...)`。
⚠️ 只在 `status in {completed, failed}` 发（`paused` / `waiting_human` /
`waiting_event` 都不是终局）。
🆕 **本句已被后续批次改掉两次，读到这里请连着看**：站内通知批（§7-8）让
`waiting_human` 也走 `_emit_terminal`（它仍不是终局，但是一次「要你点头」）；
随后 2026-09-28 用户拍板让它**站外也推**（§9.8）。⚠️ `paused` / `waiting_event`
**两条始终不发**，这一半没变过（`test_agent_task_notice.py::test_b6` 钉着）。

### 6.5 收件人与「静默失声」的如实交代

- 走 `owner_user_id=` ⇒ **个人规则**分支：① 租户级基线、② 订阅者 ∪ 发起人
  **两段整体跳过**，**只发他本人的个人渠道**。
- 🔴 **代价必须说清**：他**没配过个人渠道** ⇒ 只留一条 `status='failed'` 的历史行、
  **实际收不到**。这是**有意选择**（不打扰别人 > 保证送达）。
  ⛔ **不要偷偷加租户级回落** —— 回落 = 「某人的任务完成」进租户群，与本决定相反。
- 收件人只能从 `agent_tasks.username` 取（🔴 `crawl_runs` **没有 `created_by` 列**）。
- `deliver_alert` **不落库**，返回的 `AlertHistory` 必须由调用方盖元数据后 `add_history`。

### 6.6 已有链路为何不够（省得重造）

- `check_and_trigger` 的**唯一生产调用点**是提取任务收尾 ⇒ **agent 任务的终局
  根本没挂过它**，这就是「完成提醒」缺的那一段。
- `task_status: completed` 与 `metric: duration > 1min` 今天**已经能表达** ⇒
  **不需要新增 `trigger_type`**。⚠️ 但本批**不走规则引擎**（那需要给 agent 任务造
  「规则可匹配的产出方」= 一大块），走的是上面的**定向投递**；规则引擎那条路登记在 §9。
- ⛔ `alert_subscriptions.target_type` 只有 `rule|source|cost_model`（模型里明文拒绝
  `task`）⇒ **别加 `task` 档**，用发起人种子代替。

---

## 7. 验证（本仓铁律：没红的用例是空用例）

| 文件 | 用例数 | 变异数 | 全部打红 |
|---|---|---|---|
| `tests/test_agent_await_event.py` | 23（A1~A12） | 21 + 5（A12） | ✅ |
| `tests/test_agent_task_notice.py` | 15（B1~B10） | 15 | ✅ |
| `tests/test_alembic_agent_task_await_migration.py` | 8 | 8 | ✅ |

🆕 **A12**（§4.1b）是那个用户报障的墓碑，也是本文件里唯一同时满足
「K1′ 闸门真拦下 + 真 handler + 真 `_crawl_run_ref` 解析」的端到端用例；
`tests/test_agent_approval.py::test_crawl_run_is_not_sent_until_someone_approves`
里追加了同款断言（它用的是真 `CRAWL_RUN` spec）。**两条互为佐证**：
A12 的变异（删掉恢复入口那段）会**同时**打红两边，实测确认。

几条**判据本身**值得单独记下来（它们决定了用例测的是什么）：

- **A2 的判据是「模型拿到的是快照里的文本」，不是「调用计数」**。`replayable=False`
  不被重放由**两道独立的闸**共同保证（重放集合按 `ToolMessage` 是否存在来定；
  而 dispatch 只重放 `interrupted` / `approved-awaiting` 两档，`done` 落到 `else`
  ⇒ `工具 X 未执行` + `STEP_SKIPPED`）⇒ **任何单点变异都造不出真正的第二次端点调用**。
  所以用例断言的是**可观察的后果**，docstring 里如实写明了这一点。
- **A1 的变异是复合的**（把挂起点挪到 K1：既要挪代码块、又要能让它落 `interrupted`）。
- **B 组不打桩 `_stale` 本身**，而是端到端断言「假 `deliver_alert` 有没有被调用」
  —— 单位置的 `_stale` 用例对「收件人」「慢半」「异常不反噬」这几条**零判别力**。
- 🔴 **「被测值由谁生产」这条陷阱在本批复现了**：假 LLM 的 `content` 恒非空 ⇒
  无法用它验证「工具轮不写正文」。A 组涉及正文的用例一律走**端到端**。

定向回归（本批已跑，**全绿**）：`tests/test_agent_*.py` 全部 +
`tests/test_crawl_runs.py` + `tests/test_module_routes_coverage.py` +
`tests/test_alembic_*.py`，共 **334 + 48 passed**。

⚠️ 全量 pytest 约 13 分钟，**跑前先告知用户、一批最多一次**。

---

## 8. 拍板项（**本轮已全部拍定，不再重议**）

| # | 问题 | 结论 |
|---|---|---|
| 1 | 本批做到哪一步 | **C 本体 + 站外提醒**；站内通知中心单独一批 |
| 2 | 站外发给谁 | **只发发起人本人**（`owner_user_id`），代价 = 没配个人渠道就收不到，如实登记 |
| 3 | 「该不该推」怎么落地 | **落库「在场」+ 前端心跳**（新列 + `POST /viewed` + 对话屏定时器）|
| 4 | 等待期能否「跳过等待，继续」 | **做**（`POST .../skip-wait`，复用唤醒路径，结果记「未知」）|

⚠️ **本轮另外考虑过、但没问也没做的一条**（若想要，说一声即可加）：
**「任务开始等待时」也推一条**（「任务已挂起去等采集，你可以先走」）。
它其实比完成时才推更贴合「不愿干等」的初衷，但会让一个任务**推两条**。
本批按用户原话「任务已完成，可登录查看」**只做完成那条**。

---

## 9. 不做与只登记（诚实清单）

1. ⛔ **不动 `crawl/` 任何一行**（本批对爬虫模块零改动）。
2. ⛔ **不给持续任务唤醒**（父行无终局）—— 今天 `crawl_run` 打的是 manual 端点 ⇒
   不会遇到；防御性谓词 + deadline 兜底，登记。
3. ⚠️ **每段的墙钟预算是全新的，轮次预算不是**（2026-09-28 订正，原稿把两者写成
   一回事——**那一半是错的**）：`asyncio.timeout`（现值 300s，2026-09-28 由 240 改）
   在 `run_agent` 里**每次恢复
   重开**，而 `max_iters` 是**整个任务累计**的（快照带回 `iters`，`for i in
   range(start_iter, max_iters)`；实测「挂起前 2 轮 ⇒ 唤醒后 `完成 iters=3`」）。
   ⇒ 反复「采集→等待→唤醒」**同时**拉长墙钟**和**吃轮次，且后者不可再补
   （这正是 2026-09-28 把 `agent_max_iters` 5 → 8 的原因）。本批仍不加限流。
4. ⚠️ **两个新列的读面必须是窄的**：`awaited_tasks()` 跨租户扫描只回
   「谁 / 等什么 / 等到什么时候」（⛔ **不回 `question` 与 `answer`**），
   问题原文按 (租户, 用户) 收窄后单独读一次。
5. ⛔ **不替模型编排**（§4.2）。
6. 📌 **登记不做：「先抓再分析」的另一条路（提取的 `crawl` 源）**。
   `extraction_run(source={"type":"crawl",...})` 是全平台唯一一条「真抓 → 拿内容 →
   交 LLM → 出结构化结果」串起来的链路。它**今天也不等** —— 但方向相反：
   它是**同步再抓一轮**（再烧一次当日配额），不是「等用户已经点过的那轮」；
   ⚠️ 且它必然撞 agent 回环超时（40s 外层 / 30s 内层）⇒ 真实抓取跑不完。
   **将来若要修**：走「提取任务也进 `waiting_event`」而非本批的 `probe(crawl_run)`。
7. 📌 **登记不做（写本文时顺手核出的两个既有缺陷，与 C 无关，均已复现）**：
   - 🔴 链任务的**批量导出按钮是坏的**：`frontend-extraction/src/views/DagView.vue`
     里那个 `batchExportChain()` 拼出 `GET /api/v1/chains/export?ids=…`，
     而 `routes_chains.py` **只有 `POST /{task_id}/export`（导出**结果**）**、
     **从未注册过 `GET /chains/export`** ⇒ 落到 `GET /{task_id}`、
     把 `"export"` 当 id ⇒ 404。
   - 🔴 链任务的**「调度」列是死配置**：建链时非 `once` 的 `schedule_type`
     **什么都不做**（`routes_chains.py` 里那段只有 `if schedule_type == "once"`），
     而全仓**没有任何调度器扫 `chain_tasks`**（两个 60s tick 分别只扫
     `extraction_tasks` 与 crawl 源）⇒ 用户填了「每天」的链任务**永远不会被触发**。
8. ✅ **站内通知中心 —— 2026-09-28 已落地**（本批只做站外，那一半是**紧随其后的另一批**，
   与本批的改动在同一个未提交工作区里）。落地形状与本条的登记**逐条对应**：
   新表 `user_notifications`（含未读列 `read_at`）+ 仓库 `alerts/inbox.py` +
   四个读接口 `/api/v1/notifications{/unread-count,/read,/read-all}` +
   入口 = **门户顶栏 status-bar 的铃铛 + 抽屉**（`css/notify.css` 新开一份，
   ⛔ 不碰 `app.css`）。闸门：`tests/test_agent_inbox_notice.py`（触发层）·
   `tests/test_user_notifications_store.py` · `tests/test_notifications_api.py` ·
   `tests/test_alembic_user_notifications_migration.py` · `tests/test_portal_notify.py`。
   两处**偏离本条登记**，如实记在这里：
   - 铃铛抽屉写在**既有的 `status-bar` 组件**里（不是新组件）⇒
     `tests/test_portal_templates_compile.py` 的 `_EXPECT_COUNT["app.js"]` **仍是 39**。
   - ✅ **`waiting_human` 也做站外推送 —— 2026-09-28 用户拍板，当天办结**
     （此前只出站内行）。两处一起改了，**缺一不可**：
     ① `alerts/task_notice.py::_PUSH_STATUSES` 加进这一档；
     ② `_message()` 的二元 `done = status == "completed"` 拆成**三支**
     （不然用户收到的是一封说他任务**失败**的推送，而同时收件箱里写着「需要你确认」）。
     判据 = `tests/test_agent_inbox_notice.py` 的两条成对用例
     （不在场 ⇒ 推；在场 ⇒ 不推）+ `tests/test_agent_task_notice.py::test_b11/b12`。
     ⚠️ 改档还顺手给 `_message` 加了第二道网：**认不出的档返回 `""` ⇒ 不投递**
     （失败方向朝「不说」而不是「说错」，与模块其它判定刻意相反）。
   - 中心不变式：**站内行永远写、绝不判在场**（落法是类型隔离 —— `InboxItem` 结构上
     没有 `last_viewed_at`，⛔ 谁想在这里判在场会先撞上「那个值拿不到」）。
     🔴 **本条已于 2026-09-28 当天被用户推翻**（在它落地后的第二句报障里）：
     站内与站外**同源** ⇒ 站内行不再「永远写」。类型隔离那一条**没有被推翻**
     （`InboxItem` 仍然没有在场字段、`_write_inbox` 仍然只收一个形参），
     接手的是「`_stale` 全模块只有一次调用」。**读的时候以 §9.12 ④ 为准。**
9. ⚠️ **「在场」的定义是窄的**（**两个方向都会错**，都登记）：
   - **窄的一头**：只有**对话屏在跑这条任务时**才打心跳。用户在**任务列表页**
     盯着一条运行中的任务 ⇒ **不算在场** ⇒ 终局仍会推一条。
     （列表页有轮询，但那是 `GET`、**不许写**；且它不指向某一条任务。）
   - 🆕 **宽的一头（2026-09-28 用户报障后已收紧，见 §6.1b）**：它还**测不到
     「眼球在不在」**——人离开电脑但**页开着且 60s 内有输入**（比如手搭在鼠标上
     滚了别的窗口、或刚敲完字走开）仍会算在场。可用的代理量只有那几个
     （页可见 / 本机近期有输入），**加不出更精确的**。
   登记，**不假装它精确**。
   🆕 **闸门** = `tests/test_agent_presence_heartbeat.py`（9 条：判据入口 / 两条代理量 /
   第一跳不被自己拦下 / 回到在场补跳 / 挂摘对齐 / 卸载摘监听 / 全前端只有一处写在场 /
   两个数成对 / 产物不陈旧），**11 条变异全红**（逐条写在文件头）。
10. 📌 **不走规则引擎**（§6.6）：⛔ 别顺手把规则引擎接上。
11. ✅ **`waiting_human` 不发通知** —— **本条已于 2026-09-28 被用户推翻并当场办结**
    （改 `_PUSH_STATUSES` + `_message` 两处，判据见 §9.8）。原话保留可见：
    「「任务需要你确认」其实很值得推」—— 它当时被登记为将来项，后来正是按这句话做的。
12. 🆕 🔴 **「完成提醒」不再替模型背书 —— 2026-09-28 用户报障批（代码与本条即 §9.12）**

    报障原话：**「为啥我说爬一批数据，也能收到提醒，还没开始跑呢」**。日志里其实是
    **两次**推送，成因完全不同：

    - **事件 A（本批修掉）**：17:26:54 用户问「爬一批新浪新闻」⇒ 模型只调了**两个只读工具**
      就在正文里写「已经起采集了」⇒ 17:26:59 `[agent] 完成 … unfinished=False`
      ⇒ 推送抬头「✅ 智能调度任务已完成」，而**采集一次都没起**。
      根因是**结构性**的：通知的触发条件是「任务行进终局」，可它手里的全部事实只有
      `status` 与 `unfinished` —— **两者都只描述「模型那一轮」，描述不了
      「用户交代的事办没办」**。
      ⚠️ 同一天的**前一半**报障（界面/推送只看 `status` ⇒ 把「模型如实说它不知道」
      也写成「已完成」）已经先修掉了，落法就是 `alerts/task_notice.py::_is_done`；
      **它堵不住这一半** ——
      这一档 `status='completed'`、`unfinished=''`，在旧判据下**完全合法**。
      🔴 **判「有没有真起采集」的硬判据**：`crawl_run` 带 `needs_approval=True`，
      真被调用过就**停在 `waiting_human`**（`_stop_for_approval` 永不返回）
      ⇒ 日志里**不会有** `[agent] 完成`。这条比模型的正文可信。
    - **事件 B（本批不修，登记）**：19:55「就是这个」⇒ 撞人工确认闸门 ⇒ 任务转
      `waiting_human` ⇒ **推送立刻发出**（采集 19:55:42 才开跑）。这是 §9.8 / §9.11
      那次改动的直接后果（那一档现在站外也推），**用户本轮选择先不碰**。

    三个拍板（缺一不可）：

    - **① 收窄触发**：站外「完成提醒」**只在这一轮是被「某个等待的终局」唤醒过**时才发。
      判据 = `out["awaited"]`（`loop.py` 里 `isinstance(await_outcome, dict)`，
      ⛔ 不是 `bool(...)` —— 空 dict 的语义是「唤醒载荷异常」，那一轮同样不是用户等来的）。
      🔴 「曾等过」**在终局时查不到**：`agent_tasks.await_kind` 的不变式是
      `!= '' ⟺ waiting_event`、恢复即清空 ⇒ 这个事实**只能由循环层当场传出来**，
      ⛔ 别想着事后查库。
      闸门落在 `deliver_task_notice`（今天 = `_worth_telling` 的第二条判据）。
      ⚠️ **本句当天的原稿是「位置必须在 `_write_inbox` 之后，站内行永远写那条不变式
      不受它影响」—— 那个位置**同日就被推翻了**，见下面 ④**：
      `_write_inbox` 反而挪到了**两道闸之后**（站内行与站外推送同源）。
      ⛔ **只卡「✅ 答完了」这一档**：`failed` / `waiting_human` / 残缺的 `completed`
      **照出**。
    - **② 附工具轨迹**：正文加两行「**系统看到的事实**」，放在**模型说的话之前**
      （顺序反了的话用户先信了那句「已经帮你起好了采集」，再看工具名也未必反应得过来）：
      `本次任务调用：a（成功）、b（失败）` + 写操作三档
      （`未调用任何写操作` / `已执行写操作：crawl_run` / `写操作未成功：crawl_run`），
      超过 6 个逐点名的工具写「…（共 N 次）」**自报截断**。
      这是**唯一能揭穿谎报**的东西 —— 机器判不了意图，但一行「未调用任何写操作」
      比正文那句硬，**用户自己能看出矛盾**。
      ⚠️ `write_op` 全仓**无任何持久化点**（只活在装配好的 `specs` 里）⇒ 只能在
      `loop.py` 现算随 `out["tool_calls"]` 递出；`runner._notify_terminal` 那条路
      当时手里**没有 `out`** ⇒ 要新开一条管道（C 的全部成本就在这里，
      ⚠️ 元组位置靠 `runner._tool_facts` 手工对齐，**静态检查看不出来**，靠端到端用例 b15 钉）。
      ⚠️ 外部 MCP 工具的 `write_op == ""` ⇒ `is_write=False`，语义是
      「平台**不知道**它写不写」，⛔ 别读成「只读」；文案照此只说「未调用任何**写**操作」。
      ⚠️ 写的是「本次**任务**调用」不是「本轮」：`out["agent_trace"]` 是**整个任务**的
      （恢复路径会把暂停前的调用回填进来）。
      ⛔ **`waiting_human` 那一档一个字都不给**（§7.5：禁的是**入参**，工具名同样不给）。
    - **③ 站内铃铛跟着诚实化**：同一档（`_is_done` 且 `awaited=False`）抬头降级成
      「✅ **本轮回答已生成**」，⛔ 不再写「任务已完成」—— 它陈述的是平台**确知**的那件事
      （模型答完了、结果出来了），而不是替模型背书。
      ⚠️ 站内正文**刻意比站外短**（一句话、结论在摘要之前），⛔ 别去「统一」两者：
      载体是 `.notify-item-body`（`static/css/notify.css`），它只有
      `-webkit-line-clamp: 2`、**没有** `white-space: pre-line`
      ⇒ `\n` 会折成空格、且只显示两行。
    - **④ 两个通道同源（2026-09-28 **同日第二句**报障，用户拍板）**：
      用户原话 —— 「其实一般的消息没有必要站点提醒吧，我就发送个**你好**，也提醒一下
      你觉得合适吗？**站内提醒的前提是**缺失有任务在跑**，然后用户**不在当前页面**的时候，
      其实说实话和**站外提醒的逻辑应该是一样的啊**」。
      ⇒ 站内收件箱行**不再「永远写」**：两条通道共用**同一道闸**
      （`task_notice._worth_telling`：档 + `awaited`）与**同一个在场判据**
      （`_stale`），**要么都出、要么都不出**。
      ⚠️ 这**推翻了本文件 §9.8 里那条中心不变式**「站内行永远写、绝不判在场」
      （落法是类型隔离）—— 那条不变式当时是对的（它防的是「判在场那两处各写一遍」），
      但用户要的是**同源**，于是它连**方向**一起换了；同一批接手的性质是
      「`_stale` 全模块**只有一次调用**、且排在 `_write_inbox` 之前」
      （结构用例 `test_the_two_channels_share_one_presence_call`）。
      落法：`deliver_task_notice` 从「① 写行 → ② 判档 → ③ 判在场 → 投递」
      改成「① 值得说吗 → ② 判在场 → ③ 写行 + 投递」。
      ⚠️ 顺序里**没有**一处是装饰：`_worth_telling` 在写行之前 ⇒ 不值得说的档
      一件产出都不留；`_stale` 在写行之前 ⇒ 在场的用户顶栏里也不会多一行。
      🔴 **新代价（用户显式选择的方向：少打扰 > 留台账）**：他在屏幕前把任务跑完
      ⇒ **站内与站外都没有任何记录**，事后想翻「刚才那条跑完了没有」**翻不到**。
      ⛔ 别加「但 `completed` 还是写一行吧」那种折中 —— 那正是用户要去掉的噪声。

    **代价如实登记（⛔ 别只记好处）**：

    - 🔴 **几分钟长、但不等待任何后台作业的提问**（例如连跑几轮 `sql_query`）⇒
      用户走开会**收不到**推送。而且这不是「少推一条」那么轻：推送存在的理由是
      「他走开了叫他回来」，而这条闸门**故意不看在场时间戳**（`done && !awaited`
      直接不推）⇒ `_stale` 对它**已经失效**，没有兜底。
      ⛔ 不引入耗时阈值当补丁（魔法数）。
    - 🔴 **点「恢复」后跑很久再走开** ⇒ 同样收不到（那一轮 `awaited=False`）。
    - ⚠️ 工具行会把**工具名**投给站外渠道。评估：工具名既不是凭据也不是入参，接受。
    - ⚠️ **事件 B 本批不修**。

    ⚠️ **既有用例必须显式给 `awaited=True`**：否则 `done && !awaited` 会让闸门
    **提前返回**、`_stale` 再也红不了 ⇒ 用例**假绿**
    （这是本批唯一一处「修 bug 顺手把别人变成空用例」的风险，已在两个文件的用例里
    逐条写清）。④ 之后**名单变长了**，如实记下（都是被这条闸门「提前返回」影响到的）：
    `test_agent_task_notice.py` 的 `b1`/`b2`/`b3`/`b4`/`b4b`/`b4c`/`b4d`/`b13b`/`b15`
    ＋ `test_agent_inbox_notice.py` 的 `test_a_present_user_gets_neither_a_row_nor_a_push`
    与 `test_a_broken_inbox_does_not_break_the_terminal`（**最后这一条最容易漏**：
    它走 `_emit_terminal`，不显式给 `awaited=True` 的话 `NotificationInbox` 根本不会被
    构造 ⇒ 那个 `_boom` 永远不被调到 ⇒ 用例变成**恒绿**）。
    闸门 = `test_agent_task_notice.py::test_b13/b13b/b13c/b13d/b14/b14b/b15` ＋
    `test_agent_inbox_notice.py::test_a_quick_round_writes_nothing_at_all` /
    `test_the_bell_copy_stays_honest_if_it_is_ever_written` /
    `test_a_present_user_gets_neither_a_row_nor_a_push` /
    `test_a_waiting_task_seen_on_screen_gets_nothing_at_all` /
    `test_a_non_terminal_status_gets_nothing_at_all` /
    `test_a_broken_inbox_does_not_swallow_the_push` /
    `test_the_two_channels_share_one_presence_call`；
    变异 N19~N31 全部打红（⚠️ **只重跑受影响的那几条**：
    `scripts/mutate.py … --only N19,N20,N20b,N21,N21b,N26,N27,N28,N30,N31` —— 全量一遍是几分钟）。

13. ⛔ **`/skip-wait` 不取消那条 crawl run**：采集照跑完、数据落在采集侧。
    收敛器将来扫到那条 run 的终局也没关系 —— 那时任务已不在 `waiting_event`
    ⇒ `claim_awaited` 的谓词天然取不到，**无需额外处理**。

14. 🆕 🔴 **终止之后不许再说「后台执行中」—— 2026-09-28 第三句报障（`run_id=244` 那一轮）**

    报障原话：**「我采集暂停，确实后台没有继续跑了。但是输出信息有误：已经对湖南省公安厅•
    列表页（…）发起了采集，任务号 run_id=244，**后台执行中**……等它跑完，我按老规矩把前几条
    明细整理给你。」** 时间线（`data/logs/octoever.log`，现查）：23:41:44 挂起等
    `crawl_run:244` ⇒ 23:42:22 用户点**「终止采集」**（`已手动终止 … fetched=76`、
    快照 `ver_id=171 / rows=37`）⇒ 23:42:30 唤醒（`crawl_run:244 ⇒ cancelled`）
    ⇒ 23:42:31 `[agent] 完成 iters=3 tools=2 unfinished=False`。
    ⚠️ 用户说的是"暂停"，日志里是**终止**（卡片上那颗键只能终止、⛔ 不能暂停 ——
    `paused` 不是终局，按下去对话会干等到 deadline）。

    **两处成因都在 `loop._note_awaited` 的正文里**（不是模型凭空生成，也不是接线掉了 ——
    探针实跑过：注入的正文确实带「被终止了」）：

    - **① 自相矛盾**：原文把 `cancelled` 并进 `error`/`unknown` 那句
      「不要假定它已经完成，**也不要假定它没有发生**」⇒ 上一句刚说"被终止了"、
      下一句又说"不要假定它没有发生"；而模型上下文里**最后一条**消息恰好是
      `crawl_run` 的 ToolMessage「抓取在**后台**进行、不等它抓完」
      ⇒ 两句话一凑，读出来的就是"它还在跑"。
      ⇒ 拆档：`error`/`unknown` 保留那句（对它们是对的），`cancelled` 换成
      「**它不会有任何后续结果了**：⛔ 不许说它「还在跑」「后台执行中」，
      也不许承诺「等它跑完再整理明细」」。
    - **② 这一档不在「数据在哪儿」那两支里**：被终止的那一轮**已经抓到的部分照样落了库 /
      落了快照**（`_persist_partial` + `record_snapshot`，本轮 76 抓 / 37 产）
      ⇒ 「数据在哪儿」与 `partial` **一模一样**。把它排除在外 = 模型手里有一份**能读**
      的数据却不知道它在哪儿，只剩"等它跑完"这一句 —— 而那是个**永远不会兑现**的承诺
      （用户既等不到东西、也不知道自己等不到）。
      ⇒ 两支的 `state in (...)` 里都加 `"cancelled"`；头部补上一句「已经抓到的部分保留着：
      抓取 N 条、产出 M 条」。

    ⚠️ **仍存的张力（如实登记）**：事实写在**第一条 System message** 上，而最后一条消息
    仍然是那句"后台进行"。这一批选择了**加强文案**而不是**改注入位置**，理由是
    `_note_awaited` 的两条既有纪律（拼进第一条 System message、⛔ 不新增 system message）
    与「恢复出来的请求体要与从未暂停过的那一轮越像越好」；把结果改成**尾消息**会是更强的
    杠杆，但它要动的正是 A2 钉着的那条不变式（快照回放**逐字**）。⛔ 别自拍。

    判据：`tests/test_agent_await_event.py::test_a15_a_terminated_wait_says_it_is_over_and_where_the_data_is`
    （判据全部落在**注入给模型的那条 System message** 上）；变异 **M34**（把 `cancelled`
    退回那句"不要假定"＝**把缺陷原样装回去**）· **M35**（未落库那一支去掉 `cancelled`）·
    **M36**（已落库那一支去掉 `cancelled` ⇒ 落进下一支**说假话**）· **M37**（不报条数）
    —— 四条实测全红，收尾逐字节还原。
    ⚠️ 改这两支的**形状**必须回来改 A1/A2/A3 三条老变异的锚（锚是逐字校验的，
    「锚找不到」与「没红」在报告上长得一样）。

---

## 10. 改动清单

**后端 · `agent/`（主战场）**

| 文件 | 改什么 |
|---|---|
| `agent/task_store.py` | 词表加 `STATUS_WAITING_EVENT`（**不进 `TERMINAL_STATUSES`**）；`request_control` 的 stop 分支纳入；🆕 `claim_awaited` / `set_awaited` / `touch_viewed` / `awaited_tasks`（**窄投影**）/ `await_expired`；模块级常量 `AWAIT_KIND_CRAWL_RUN` |
| `agent/loop.py` | K3′ 挂起判据（`_suspend_for_await` / `_await_ref_of`）；`_note_awaited`；`_run_one_tool` 透出 ref（**加法**）|
| `agent/runner.py` | `_emit_terminal` 第四档 `KIND_AWAIT` → `waiting_event` + 写 `await_*` 两列；🆕 `begin_awaited`；终局 CAS 成功后**重读行**再 `await notify_terminal(...)` |
| `agent/tools.py` | `ToolSpec` 加 `awaits_event` / `await_ref_of`；只给 `CRAWL_RUN` 标上 |
| `agent/control.py` | 🆕 `KIND_AWAIT`（与 `KIND_APPROVAL` 并列）|
| `agent/registry.py` | `ToolSpec` 两个新字段 |
| 🆕 `agent/awaiter.py` | `sweep_awaited` / `decide_outcome` / `awaiter_loop` / `configure` |
| 🆕 `agent/notifier.py` | `set_notifier` / `notify_terminal` / `TerminalNotice` |

**后端 · 装配与模型**

| 文件 | 改什么 |
|---|---|
| `models/agent.py` | 4 个新列 |
| `models/utilities.py` | `ensure_agent_task_tables()` 里**懒补这 4 列** + 四个 DDL 常量 |
| 🆕 `alembic/versions/a8b9c0d1e2f3_add_agent_task_await_columns.py` | **自省守卫**包住的加列迁移（`server_default` 齐备）|
| `config.py` | `agent_awaiter_poll_s=15` / `agent_await_deadline_s=900` / `agent_presence_window_s=60` |
| `api/routes_agent.py` | 🆕 `POST /tasks/{id}/viewed`、`POST /tasks/{id}/skip-wait`（**注册在 `/{task_id}` 之前**）；`/resume` 的指名道姓 409 |
| `main.py` | 组装根：`awaiter.configure(probe=…, role_of=…, lock=…)` + `notifier.set_notifier(deliver_task_notice)` + 起 `awaiter_loop`；停机 `drain_task_notices(30)` |
| 🆕 `alerts/task_notice.py` | 投递策略（`_stale` / `_message` / `deliver_task_notice` / `_send` / `drain_task_notices`）|

**前端 · `frontend-agent/`**（dist 必须与源码**同批提交**）

| 文件 | 改什么 |
|---|---|
| `src/views/ChatView.vue` | 非终态期间每 15s 打心跳（`ensurePresence` / `pingPresence` / `stopPresence`）；终态时把答案拉回来（`reloadFromServer`）；🆕 **`presenceAllowed` + `noteActivity` + `startActivityWatch`/`stopActivityWatch`**（§6.1b 的两条代理量） |
| `src/components/TaskCard.vue` | `waiting_event` 文案 + 「跳过等待，继续」按钮 |
| `src/stores/app.js` | `markViewed` / `skipWait` 两个新端点 |

**测试**

| 文件 | 内容 |
|---|---|
| 🆕 `tests/test_agent_await_event.py` | A1–A12（挂起点 / **批准那条路** / 终局谓词 / CAS / 超期 / stop / 409 / 并发）|
| 🆕 `tests/test_agent_task_notice.py` | B1–B10（在场窗口 / 收件人 / 异常不反噬 / GET 只读 / 注入边界 /「跳过等待，继续」）|
| 🆕 `tests/test_alembic_agent_task_await_migration.py` | 存量库补列 / 存量行取值 / 幂等 / 两条腿同构 / 缺表跳过 / downgrade |
| 🆕 `tests/test_agent_presence_heartbeat.py` | 🆕 **§6.1b 的收紧**（前端无测试运行器 ⇒ 源码级闸门）：在场判据入口 / 两条代理量 / 第一跳 / 补跳 / 挂摘对齐 / 卸载摘监听 / 只有一处写在场 / 两个数成对 / 产物不陈旧 |

---

## 11. 本批自己踩的坑（给下一个人）

> 🆕 第 3 条 = 2026-09-28 用户第二次报障（「在场」判据）后补的。

0. 🔴🔴 **「挂起点加了一个」≠「挂起点覆盖了所有路」**（用户 2026-09-28 报障，§4.1b）。
   K3′ 加在主循环里、A1 端到端绿 —— 而**真实链路上那一步根本不走主循环**。
   通用形态：本仓的 `_prepare_resume` 是**第二个执行点**（它有自己的 `_run_one_tool`
   调用），任何「跑完一个工具之后」的判据都必须在**两处**存在。
   ⚠️ 更值钱的教训在**用例的构造**上：A1 的假 spec **没带 `needs_approval`**
   ⇒ 它走的是一条真 `crawl_run` **永远走不到**的路（真 spec 是 `needs_approval=True`）
   ⇒ 22 个用例全绿而功能在线上是坏的。**假 spec 与真 spec 的字段差集，就是覆盖漏洞的位置**
   —— 对准入类字段（`needs_approval` / `replayable` / `write_op`）尤其要逐字段对齐。
1. 🔴 **alembic `revision` 号撞号**。第一版给迁移随手取 `a7b8c9d0e1f2`，
   而 8 月那条 `a7b8c9d0e1f2_widen_alert_history_rule_id.py` **已经占了这个号**
   ⇒ `alembic heads` 报 `Revision ... is present more than once`、返回**两个 head**、
   `upgrade head` **直接拒绝执行**。
   `down_revision` 那一行是对的 —— 错的只是**自己的号**。
   ⚠️ 验收方式：改完**现查** `ScriptDirectory.get_heads()`，必须**恰好一个**、
   且它就是新迁移。**别抄号**，也别只对 `down_revision`。
2. 🔴 **新迁移的夹具不能手抄 DDL**。本迁移是父版本的**直接子节点**、且全仓只有它动这四列
   ⇒ 「`ensure_agent_task_tables` 当前建出来的表 **减去**这四列」**逐字**就是父版本形状。
   手抄一份常量会在下次给 `agent_tasks` 加列时**静默漂移**，而漂移的方向恰好是
   「夹具比真实父版本多了列」—— 测出来的东西就不是存量库了
   （夹具里那句 `assert set(_NEW_COLS) <= _cols(url)` 是自证，别删）。
3. 🔴🔴 **「这一列写进去了」≠「它反映的是那件事实」**（用户 2026-09-28 报障，§6.1b）。
   心跳那条链路**每一环都是对的**：`setInterval` 在跳、`POST /viewed` 回 200、
   `last_viewed_at` 每 15s 刷新、`_stale` 的窗口判据也正确 —— 可它测的那件事
   （「组件还挂载着」）**不是**下游要用的那件事（「你还在看」）。
   ⚠️ 这类错的形态是**全链路绿 + 功能静默失效**：没有任何一环会报错，
   而用户那边看到的是「没看屏幕也不推」。
   ⇒ 判据造出来之后，必须**回头问一句「它测的是不是我真正想知道的那件事」**，
   而不是「这条链通没通」。同族的还有：`NULL` 判成在场、代理量与心跳间隔的
   数量级关系（这几个数**跨文件**，必须一起断言，见 §6.1b 末尾）。
4. 🔴 **给一条路径加「早返回」时，先查「谁会因此永远走不到下一句」**（§9.12 那一批）。
   `done && !awaited` 那道闸门落在 `_stale` **之前** ⇒ 两条原本**靠 `_stale` 打红**的
   既有用例（`test_b1`、站内那条）再也到不了那里 ⇒ **变异再也打不红它们 = 白送的空用例**。
   而失败形态是**静默的**：用例照样绿、跑得还更快。
   ⇒ 修法不是删用例，是给它们显式补上新事实（`awaited=True`），并把「为什么必须显式」
   写进用例本身（下一个人删掉那个参数时才会看见理由）。
   通则：**新闸门夹在哪两句之间，就等于宣告「这之间的东西从此不再被那些用例覆盖」**。
5. ⚠️ **变异锚点会因为「你给同一段代码加了参数」而失效，而重锚时只挪第一行 = 假红**。
   本批给 `_notify_terminal(...)` 那次调用加了两个实参 ⇒ 三行的调用语句整体位移，
   N8 的旧锚点「一次都没出现」。若只把**第一行**挪过去，剩下两行悬空
   ⇒ 打出来的是 **SyntaxError**，看起来也是「红」，但它证明不了任何东西。
   ⇒ **多行语句的重锚必须整条搬**，并在变异里写一句注释说明「语法错误的红不是我要的红」。
   （这是本仓「见到绿先怀疑变异没到岗」那条的镜像：**见到红也要先看是哪种红**。）
   🔄 **本仓记录的反面翻转：另外两个变异的锚点搬进新函数时一字未动**
   （`_worth_telling` 那两行原样搬过去）⇒ N19/N21/N21b **不必重锚**。
   为什么能这样：**搬函数时把判据那一行整行搬走**，而不是"顺手改写一下"。
6. 🔴🔴 **一个 `try/except` 写在注释里的「理由」可能是错的，而它的用例照样绿**
   （§9.12 ④ 那一批，装置第二次兑现）。
   `_write_inbox` 的 `except Exception` 注释写的是「支线绝不带崩主线」，
   对应用例 `test_a_broken_inbox_does_not_break_the_terminal` 也照此写了变异清单 ——
   装置实测**那条变异打不红它**：把 `except Exception` 收窄成 `ZeroDivisionError`，
   用例依然绿。原因是**主线另有第二道网**（`notifier.notify_terminal` 自己包着 try/except），
   异常根本到不了 `_emit_terminal` ⇒ 「支线带崩主线」这个形状**在这一层不可能发生**。
   ⚠️ 那这个 `try/except` 保的是什么？**同一条路上的另一半**：异常穿出去的话
   `_message` / `_send` 都在它后面，**站外推送也一起没了**（用户两个通道都没收到，
   而他正是那个走开了的人）。⇒ 修法是**换一个 red 节点**（新用例
   `test_a_broken_inbox_does_not_swallow_the_push`）+ **改源码里那句注释**，
   而不是删掉这条变异。
   通则：**「这条兜底保的是谁」是一个可以被证伪的断言** —— 变异装置的价值不只是
   「测试非空」，还在于它能把**注释里编出来的因果**打回原形。
   ⛔ 遇到「红了，但红的不是这条」时，先分清是**锚点漂了**还是**理由本身错了**：
   前者改锚点，后者要改**注释与用例的站位**。
