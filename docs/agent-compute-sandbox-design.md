# 智能调度：确定性计算 · 代码沙箱 · 子智能体（设计稿）

> **状态**：设计稿（2026-11-08）· **批 1~6b 已落地（2026-11-08，`v0.206.0`）**，阶段 3 的三块（确定性计算 / 沙箱 / 子智能体含并行与后台派发）全部落地。
> 落地记录：§4.9（批 3）、§4.10（批 4）、§5.4（批 5）、§5.2 的 6a / 6b 两段；批 1/2 见 `docs/pending-worklist.md` F-14。
> **起因**：用户 2026-11-08 提出三块都要做 ——
> ① 「没有代码的确定性计算」② `run_python` + 沙箱 ③ 子智能体 / 并行编排。
> **上游**：[`archive/agent-platformization-roadmap.md`](archive/agent-platformization-roadmap.md)
> （Loop / Skill / Feed 差距矩阵）、[`archive/agent-flows-design.md`](archive/agent-flows-design.md)
> （流程层：轮间驱动点）、[`archive/agent-scenario-design.md`](archive/agent-scenario-design.md)（方案层）。
> **一句话**：三个阶段**依赖顺序不可颠倒**；阶段 1 零风险、吃掉大部分真实需求，
> 阶段 2 才真正引入执行面与合规面，阶段 3 最后。
> **强烈建议**：阶段 1 先跑一段真实对话，用数据回答「`dataset_*` 够不够」，
> 再决定阶段 2 是否值得做。

---

## §0 先把三个概念钉住

| 概念 | 回答的问题 | 今天有没有 |
|---|---|---|
| **确定性计算工具** | 服务端能对结果集做哪些**固定运算**（关联/过滤/汇总） | ⛔ 没有（只有 `sql_query` 一条路） |
| **沙箱** | 代码**在哪跑**（文件/网络/权限/资源边界） | ⛔ 没有 |
| **子智能体** | **谁**在跑（独立上下文 + 独立循环 + 工具白名单） | ⛔ 没有 |
| 并行 | 多个任务**怎么调度**（同时跑） | ⛔ 没有 |

🔴 **沙箱不能当子智能体**：它没有思考能力，只是一段代码的执行容器。
🔴 **子智能体不是沙箱**：它可以在**同一个进程内**跑，也可以在沙箱里跑，两者正交。
🔴 **并行不是沙箱**：它是调度层的能力，和隔离边界无关。

---

## §1 目标与非目标

### 目标

1. 让模型能对**多个结果集**做确定性运算，而不必把逻辑硬编进 SQL 或靠语言模型"心算"。
2. 在**受控**前提下允许任意 Python 代码执行一次（低频率、需审批、无网络）。
3. 让一次任务能拆出**受预算约束的子任务**，为将来的并行做准备。

### 非目标（明确不做）

- ⛔ **不做"每次对话都跑代码"**：`run_python` 默认关、需审批、有配额；提示词引导优先用
  `sql_query` / `dataset_*`。
- ⛔ **v1 不做 PTC 工具桥接**（沙箱里的代码**不能回调** `sql_query` 等工具）——
  那需要把工具调用协议搬进沙箱，工程量和攻击面都翻倍。v1 只接受**注入的 qid 数据文件**。
- ⛔ **不做远程沙箱服务**（E2B 之类）：内网/私有化部署，数据出不去。
- ⛔ **不做 Docker-in-Docker**：主服务不挂 docker socket。
- ⛔ **不做无限递归的子智能体**：深度**封顶 2 层**（父 → 子 → 孙；孙不能再派）。
  ⚠️ 2026-11-08 用户拍板由 1 层放宽到 2 层 —— 两道防线（白名单滤除 + handler `>=`）见 §5.1。
- ⛔ **不改现有 22 个内置工具的行为**；新增工具一律**尾部追加**。

---

## §2 现状（对着代码核过的五条事实）

1. **结果登记簿已经有了**：`ToolCtx.query_results` = `q1/q2…`，最多 **10 条 × 200 行**
   （[`registry.py`](../src/octoever/agent/registry.py) 的 `ToolCtx`）。
   模型**只能看到"结果编号 q1"，看不到行数据**；`report_generate` 已经靠它按 qid 取数。
   ⇒ 阶段 1 与阶段 2 都应当**复用**它，⛔ 不新造第二套结果集。

2. **登记簿不进恢复快照**：
   [`loop.py`](../src/octoever/agent/loop.py) 的 `_snapshot_payload` 里显式
   `{k: v for k, v in asdict(ctx).items() if k != "query_results"}`。
   当初的理由是报告槽位"恢复后按缺数据如实标缺"。**这对 `run_python` 是致命的**（见 §4.1）。

3. **装配有两道筛，且 `space_toggleable` 是硬闸门**：
   `build_tools` 最后一行是
   `[s for s in specs if space_toggleable(s) and s.name not in _tools_off(tenant_id)]`。
   `space_toggleable` = `readonly` **或**（`needs_approval` **且** `write_op ∈ {"create","update"}`）。
   🔴🔴 **新工具若两个条件都不满足，会被无声丢弃** —— 不报错、不红、界面上什么都没有。
   加工具时必须先回答"它落不落进 `space_toggleable`"。

4. **停用表缺键 = 全开**：`builtin_tools_off` 是"买了但不想要"的裁剪表，
   读不到时**fail-open**（全开）。⇒ 新加的、可停用的工具会**自动出现在所有空间**。
   对危险工具，这与"默认关"的要求**方向相反**，必须另加一道 opt-in（见 §6.2）。

5. **审批是现成的**：`ToolSpec.needs_approval` 在循环里落到 K1′ 暂停
   （`loop.py::_needs_approval` / `_stop_for_approval`），恢复走快照重建 `ToolCtx`；
   评测回放路径对 `needs_approval` 的工具**一律判拒绝**（设计稿 §4.5 已拍板）。

---

## §3 阶段 1：确定性计算工具（零沙箱、零合规风险）

### 3.1 三个工具的形状

| 工具 | 入参（只暴露业务参数） | 输出 |
|---|---|---|
| `dataset_join` | `left` / `right`（qid）、`on`（列名数组）、`how`（`inner` / `left`） | 新 qid |
| `dataset_filter` | `source`（qid）、`where`（**结构化条件数组**：`{col, op, value}`） | 新 qid |
| `dataset_aggregate` | `source`、`group_by`（列名数组）、`aggs`（`[{col, fn}]`，`fn ∈ sum/avg/min/max/count`） | 新 qid |

🔴 **⛔ 不收 SQL 字符串、不收表达式字符串**：`op` 走白名单
（`= != > >= < <= in contains`），由 Python 逐行求值。
⇒ 没有代码执行面，**不需要沙箱**，也不存在注入。

### 3.2 数据与登记

- 结果一律回写 `ctx.query_results`，**直接复用 `_register_result`**（10 条 × 200 行）。
  🔴 **落地时订正（2026-11-08）**：草稿写的是"满了就拒绝"，但登记簿的既有语义是
  **丢最旧、编号不回收**，且被 `tests/test_report_spec.py` 逐字钉住。
  另造一套"满了拒绝"会让 `sql_query` 用掉几条之后 `dataset_filter` 突然不可用，
  而模型不知道边界在哪。⇒ 派生结果**沿用同一条语义**；引用已让位的编号会得到
  `_dataset_missing()` 的明确错误（"没有结果编号 q1"），不是静默空。
- 工具结果文本 = **结果编号 + `N 行 × M 列` + 前 50 行样例**（与
  `_format_query_result` 同一档：`_MAX_ROWS_TO_MODEL`）。草稿原写"只写编号、
  不塞行数据"，落地时发现那样模型**答不出任何问题**（没有"再看行"的工具），
  ⇒ 收窄成"样例 ≤ 50 行，登记簿 ≤ 200 行"。
- **0 行是合法结果**，如实说"0 行"；⛔ 不能与"缺数据"混为一谈。
- 列名/类型不匹配 ⇒ 返回**可读的错误**（"q1 没有列 amount"），⛔ 不抛异常（工具永不抛）。

### 3.3 装配与闸门

- 归 **`agent` 桶**（`build_tools` 的第 4 条分支）——它们是"对调度结果的加工"，不属于问数本身。
  ⚠️ 与现有 `report_generate` 同理：**只读、无副作用**。
- `readonly=True` ⇒ 自动落进 `space_toggleable`，可被空间停用表裁剪；
  **不需要审批**。
- 三处名单必须同改：`build_tools` 函数体、它的 docstring 镜像表、
  `tests/test_agent_tools.py::MODULE_BUILTINS`。

### 3.4 判据

- 新增 `tests/test_agent_datasets.py`（✅ 已落地，20 条断言 / 3 条变异全红）：
  关联（内/左、一对多、空表、无匹配）、过滤（八种 op、AND、类型混用）、
  汇总（分组、未分组、日期 min/max 回落文本）、登记簿（第 11 条丢最旧且拒旧编号）、
  可链式、列不存在、装配闸门。
- 该文件带 `MUTATIONS`（照 py 侧既有形状，`scripts/mutate.py` 实跑 3/3 红）：
  - 去掉 `op` 白名单校验（未知比较符落进数值分支）⇒ 必须红
  - 去掉 10 条上限 ⇒ 必须红
  - 把空表当"缺数据"返回 ⇒ 必须红
- ⚠️ 连带面（加工具必须同批改）：`TOOL_TIMEOUT_SETTING`（三条 `agent_tool_kb_timeout`）、
  `frontend-agent/src/lib/tool-labels.js`（标签 + 分组）、
  `tests/test_agent_api.py` 逐字名单与 `count`（22→25）、
  `tests/test_agent_config_api.py` 的三个计数、`tests/test_mcp_ext_degrade.py::_BUILTIN`。
- ⚠️ 已知**非本批**红：`tests/test_agent_mcp_catalog.py::test_catalog_brief_keeps_every_name`
  在 HEAD 就红（`report.spec.catalog_text()` 的多行模板清单被测试当成工具名），
  与本批无关，别当成自己的回归。

### 3.5 风险

| # | 风险 | 症状 | 缓解 |
|---|---|---|---|
| 1-1 | 模型滥用：SQL 能做的也来调 `dataset_*` | 多绕一步、答案变慢 | 工具描述写"仅在需要跨结果集运算时用"；系统提示词优先 `sql_query` |
| 1-2 | 结果集膨胀 | 内存与上下文成本上升 | 10 条 × 200 行硬上限，超限拒绝并说明 |
| 1-3 | 类型混用静默出错（`"12"` vs `12`） | 关联结果悄悄为空 | 比较前做显式类型归一，并在结果里回一句"按文本比较" |
| 1-4 | 新增工具让**默认提示词变长** | 前缀缓存失效，全体变慢 | 只追加在目录尾部；开关打开才进目录（见 §6.3） |

---

## §4 阶段 2：`run_python` + 沙箱 sidecar

### 4.1 🔴 决策点 R1（必须先拍板，否则返工）

**问题**：`run_python` 要审批 ⇒ 每次都先暂停（K1′）⇒ 恢复时 `ToolCtx` 由快照重建，
而 `query_results` **被剔除** ⇒ 沙箱拿到的数据永远是空的。

> ✅ **已拍板并落地（2026-11-08）：方案 A。** `_snapshot_payload` 现在存整份
> `asdict(ctx)`；`ctx_from_snapshot` 原样恢复登记簿（认证事实仍取本次请求）。
> 判据：`tests/test_report_spec.py` 三条 —— 快照带 `last_query` + `query_results`、
> JSON 往返后仍在、**老快照缺键 ⇒ 空簿但仍可恢复**（⛔ 不是 `SnapshotCorrupt`）。
> 变异 `B1b-4/5`（分别剔掉 `last_query` / `query_results`）实跑 **2/2 如期红**。
> 连带订正：`report/builder.py` 里「恢复过 ⇒ 登记簿为空」那句注释（已不成立）。

**三个选项**：

| 方案 | 做法 | 代价 |
|---|---|---|
| **A（推荐）** | 把 `query_results` 也放进快照（上限已有，体积与已进快照的 `last_query` 同级） | 改 `_snapshot_payload` 的剔除逻辑；报告槽位"恢复后缺数据"的两条用例要同步改口径 |
| B | 结果落 run 级临时文件，快照只存路径 | 多一套落盘、清理、权限与残留风险；低频场景不值 |
| C | 恢复后按 qid 重跑原 SQL 取数 | 数据可能已变；RLS/脱敏要重走一遍；语义上"同一次 run 的数据"不再成立 |

**推荐 A**，并把口径写清：恢复后用的就是**暂停那一刻**的数据（与 `last_query` 完全一致），
⛔ 不是"重新查了一遍"。若选 A，需同时确认快照体积上限（10×200 行）不会被撑爆。

### 4.2 工具形状

```
run_python(code: str, datasets: [qid, ...], timeout_s?: int)   # timeout_s ≤ 10
```

- `datasets` 里的每个 qid 写成 `/work/data/<qid>.csv`（UTF-8，带表头）；
  代码从固定路径读取 ⇒ **模型不需要知道数据内容，只需要知道路径**。
- stdout / stderr 截断到 **8000 字**；完整输出写进执行日志（不进展示）。
- `/work/out/` 里的文件经现有附件桶落盘（`data/{tenant}/agent_attach/{conversation_id}/`），
  单个 **≤ 20MB**，超出拒绝。
- **`needs_approval=True`（每次）**，且 `write_op="create"`（否则 §2.3 的 `space_toggleable`
  会把它**静默丢掉**）。审批弹窗显示：代码前 2000 字 + 用到的 qid + 预计超时。
- 评测回放：沿用现有规则 —— `needs_approval` 的工具在回放里**判拒绝**（不静默放行）。

### 4.3 沙箱形态（2 核 4G 的现实）

新增一个 compose 服务 `sandbox`（**不放进主应用镜像**，避免把 pandas 带进主服务的依赖面）：

```yaml
sandbox:
  image: octoever-sandbox:py311   # python:3.11-slim + pandas/numpy
  read_only: true
  tmpfs: [/tmp:size=64m]
  mem_limit: 512m
  cpus: 1
  pids_limit: 64
  network_mode: none               # 关键：没有网卡
  user: "10001:10001"              # 非 root
  # ⛔ 不挂 docker socket、不挂宿主目录
```

> 🔴 **落地形态与上面这段 yaml 有两处偏离**（以 `docker-compose.yml` 为准，别照抄这段）：
> ① 容器**不以 10001 起**：server 以 root 起（要在命名卷里建 socket 并 chmod），
> 每个执行体再经 `preexec_fn` 降到 10001；② `tmpfs` 是 `/tmp` 48m + **`/work` 128m**，
> 且 `cap_drop: ALL` 只加回 `SETUID / SETGID / CHOWN / DAC_OVERRIDE`。
> 🔴 由此得出一条顺序契约：**`/work` 下的目录必须先 `chmod` 再 `chown`**。
> 没有 CAP_FOWNER 时，目录一旦 chown 给 10001，root 再 chmod 就是
> `[Errno 1] Operation not permitted`，而这一步在脚本启动之前 ⇒ 每次 `run_python`
> 都报「沙箱内部错误」。判据 `test_work_subdirs_chmod_before_chown` + 变异 `SB-6`。

体积账：空闲 sidecar ≈ 30–40MB；跑一次 pandas ≈ 150–250MB ⇒ `mem_limit 512m` 是底线，
**并发必须为 1**，否则会和现有 6 个容器（octoever / reranker / asr / chromadb / mysql / redis）
抢内存，最坏把主服务一起 OOM。

### 4.4 通信方式

`network_mode: none` ⇒ 没有网卡，不能用 HTTP。两条可行路：

| 方式 | 做法 | 评价 |
|---|---|---|
| **A（推荐）** | 共享一个**unix socket**（compose volume 挂同一目录），sidecar 监听、主服务连接 | 无网络面；权限靠文件模式；实现简单 |
| B | 独立 `internal: true` 网络 | 容器间可达 ⇒ 沙箱代码理论上能打我们自己的 API（SSRF），必须再加白名单 |

### 4.5 资源与并发

- **并发 1**：跨进程 `flock` 排队（照 `mcp` stdio 传输那套现成经验），
  ⛔ 不能用进程内 `asyncio.Semaphore` —— 多 worker 各有一个，等于没限。
- 每次执行前清 `/tmp`；子进程用 `RLIMIT_AS / RLIMIT_CPU / RLIMIT_NOFILE` 再兜一层。
- 超时**杀进程组**（`start_new_session=True` + `os.killpg`），防子进程逃逸。
- 排队上限：队列长度 > 3 时直接返回"沙箱忙，稍后再试"（不无限排队）。

### 4.6 审批 / 审计 / 配额

- **审批**：每次（不设"记住这次"）。审批人看到的是代码原文与 qid 清单。
- **审计**：`audit_log.log(user, "agent.run_python", detail)`，detail 记
  `run_id / code_sha1 / qids / 耗时 / 退出码 / stdout 字节数`。
  ⛔ **不存代码正文**（可能夹带凭据）；需要复核时按 sha1 对回 `agent_turns.trace`。
- **配额**：租户每日次数上限（建议 **50**）+ 单次超时 10s；超出直接拒绝并说明。
- **开关**：见 §6.2（独立的 opt-in 表，⛔ 不靠停用表）。

### 4.7 残余风险（必须写进产品说明）

1. **同容器内两次任务之间的隔离是"软件级"的**：没有 bwrap/nsjail 时，只靠
   "只读根 + 每次清 `/tmp` + 独立子进程"。恶意代码理论上可以在只读根外留下东西？
   —— 不能写根，只能写 `/tmp`，而 `/tmp` 每次清空 ⇒ 跨任务污染面很小，但**不是零**。
   如果宿主允许（`SYS_ADMIN` 或开启 userns），优先在容器内再套一层 **bwrap**；
   ⛔ 不要为此把容器改成 `privileged`。
2. **审批人未必看得懂代码**：审批是"知情"不是"审查"。真正的边界是沙箱本身
   ⇒ 默认关、只对需要的空间开、输出一律按不可信处理。
3. **数据外带**：无网络，但 stdout 可以打印数据给模型看。范围受"注入了哪些 qid"限制
   （≤10×200 行），与今天 `sql_query` 把数据给模型同级。
4. **模型把 SQL 能干的活写成 Python**：靠工具描述 + 开关控制，不靠代码。

### 4.8 判据

- 单测（假沙箱客户端）：超时、退出码非 0、stdout 截断、qid 不存在、超配额、审批取消。
- 集成测（`SANDBOX_INTEGRATION=1` 才跑，CI 默认跳过）：
  **断网**（代码里 `socket.create_connection` 必须失败）、**OOM**（申请 1GB 必须失败）、
  **超时杀进程组**（父进程死了子进程不能活）、**只读根**（写 `/` 必须失败）。
- 变异：去掉 `network_mode:none` 的配置检查应红；把并发 1 改成 4 应红；
  把 `needs_approval` 去掉应红（审批闸门）。

### 4.9 批 3 落地记录（2026-11-08）

新增三个文件 + 两处配置：

| 文件 | 作用 |
| --- | --- |
| `src/octoever/agent/sandbox_server.py` | **标准库 only** 的 sidecar（4 字节长度帧 + JSON）；可在容器里单独跑 |
| `src/octoever/agent/sandbox.py` | 主服务客户端：跨进程 `flock` 排队 + 有界等待 + **永不抛异常** |
| `sandbox/Dockerfile` | `python:3.11-slim` + pandas/numpy；compose 用仓库根 context 以 COPY 源文件 |
| `docker-compose.yml` | `sandbox` 服务（`network_mode:none` / `read_only` / 两个 tmpfs / 512M / 0.5–1 CPU / `pids: 64`）+ `sandbox_run` 命名卷（两边都挂 `/run/sandbox`） |
| `config.py` + `settings_registry.py` | `agent_sandbox_socket / queue_wait / max_waiters / default_timeout`（全 hot、desc 齐全、**不进 `_WRITABLE`**） |

判据：`tests/test_agent_sandbox.py` **17 passed / 1 skipped**（跳过的是容器边界：
断网 + 只读根，`SANDBOX_INTEGRATION=1` 才跑）。变异 **SB-1~SB-5 全红**：
killpg、stdout 截断、软链过滤、qid 白名单、超时夹紧。

实现时的几处**偏离/补充**（都以代码注释为准）：

1. **排队在客户端**：server 是单线程 accept，但「同时排队人数 > N 就拒绝」必须在
   客户端做（进程内 semaphore 在多 worker 下等于没限）。用 `data/sandbox/run.lock`
   的 `flock` + `waiters/` 排队牌；等满 `agent_sandbox_queue_wait` 就回 `busy`。
2. **stdout/stderr 先落文件再截断**：用 `PIPE` + `communicate()` 的话，一段
   `while True: print(...)` 会先撑爆 **sidecar 自己**，超时杀进程都轮不到。
   日志放 `/work/.sandbox_log/`，只读回前 8000 字符。
3. **server 以 root 起、执行体降权**：compose 命名卷里的 socket 目录归 root，
   非 root 建不出 socket。`preexec_fn` 里 `setgroups/setgid/setuid` 到 10001，
   并只把 `SETUID/SETGID/CHOWN/DAC_OVERRIDE` 四 Cap 加回来。
4. **`--clear-tmp` 是显式开关**：本机跑 server（测试/调试）会误删自己 `/tmp` 下的
   文件，所以只在镜像 CMD 里打开。
5. **`RLIMIT_AS` 只压软上限、尽力而为**：macOS 不允许抬硬上限，写 `(x, x)` 会让
   `preexec_fn` 抛 ValueError（执行体全起不来）；物理上限仍由容器 cgroup 兜。
6. **`pids: 64` 写在 `deploy.resources.limits` 下**：service 级 `pids_limit`
   与 compose 的 deploy 段同时出现会被判 "distinct values"（`docker compose config` 报错）。

⚠️ **未在本机验证**（必须在一台能跑 compose 的机器上补）：
容器内断网 / 只读根 / 512M 下 pandas 的内存余量 / 并发 1 的真实排队行为。
`docker compose build sandbox && docker compose up -d sandbox` 后在主服务容器里
`python -c "import asyncio; from octoever.agent.sandbox import ping; print(asyncio.run(ping()))"`
应回 `{'ok': True, 'pong': True, ...}`。

### 4.10 批 4 落地记录（2026-11-08）

`run_python` 工具本身 + 空间 opt-in + 超管开关。**两道闸（装配 / 执行）与一张 opt-in 表**：

| 文件 | 改动 |
| --- | --- |
| `src/octoever/agent/tools.py` | `RUN_PYTHON` ToolSpec（`readonly=False` / `needs_approval=True` / `write_op="create"` / `replayable=False`）+ `_run_python` handler；`build_tools` 里**仅当** `_run_python_on(tenant_id)` 才追加，位置在 `dataset_*` 之后、`file_export` 之前 |
| `src/octoever/utils/agent_config_store.py` | `run_python_on / set_run_python_on / take_run_python_quota`；模块级 `run_python_on_of`（**只认字面 `True`**） |
| `src/octoever/config.py` + `settings_registry.py` | `agent_run_python_daily_limit`（默认 50/天）+ `agent_tool_run_python_timeout`（60s，盖住 排队 20 + 执行 10 + 读余量 15）；全 hot、desc 齐全、**不进 `_WRITABLE`** |
| `src/octoever/api/schemas.py` + `admin/tenant_routes.py` | `TenantUpdateRequest.run_python_on`（`None` = 这一次不动它）、`TenantOut.run_python_on`（恒下发显式 bool）；更新时写审计 `修改租户代码执行` |
| `src/octoever/static/user.html`（空间管理 tab） | 租户列表新增「代码执行」列：编辑态是勾选框、只读态是「已开通」/「未开通」徽章（⚠️ 2026-11-08 从孤儿页 `spaces.html` 搬来，该页已删） |
| `frontend-agent/src/lib/tool-labels.js` | `run_python: '执行代码'` / 归「数据查询」组（纯装饰，缺键回落裸名） |
| `tests/test_agent_run_python.py` | 13 条判据 + `RP-1~RP-6` 六条变异 |

实现口径（都以代码注释为准）：

1. **缺键 = 关，且只认字面 `True`**：`1` / `"true"` 都不算开 —— 手改过的库不能静默
   打开执行面（`run_python_on_of`）。
2. **装配与执行是两道闸**：`build_tools` 不装只是"模型看不到"；审批恢复、评测回放等
   路径可能拿到一个不在本轮工具集里的 `ToolSpec` ⇒ handler 每次**重新读** opt-in，
   读不到 / 异常一律按关处理（fail-closed）。
3. **配额判上限与自增在同一把 `_config_locked` 锁里**（元库那一行 `FOR UPDATE`），
   记录 `agent_config["run_python_day"] = {"date": "YYYY-MM-DD", "used": int}`；
   **跨日重置**。`day=` 实参只给用例用（生产不传）。
4. **沙箱的任何失败都不假设已经执行**：`not_ready` / `busy` / `timeout` / `invalid`
   各回一句**模型能照做**的中文（"没有执行"、"不要反复重试"）。
5. **数据只按 qid 注入**：`rows` 的每个单元格先 `_py_cell` 转 JSON 安全标量
   （`Decimal` / `datetime` → `str`），写成 `/work/data/<qid>.csv`；qid 不存在就拒绝，
   ⛔ 不猜、⛔ 不回落空表。
6. **产物落现有附件桶**：`/work/out/` 里的文件 `AgentAttachmentStore.store(...)` 进
   `data/{tenant}/agent_attach/{conversation_id}/`；单文件 ≤20MB、最多 10 个。
   落盘失败**如实回报"没有保存"**，⛔ 不假装成功。
7. **审计只记摘要**：`agent.run_python` 的 detail 记 `code_sha1`（12 位）/ qids /
   耗时 / 退出码 / stdout 字节数，**⛔ 不存代码正文**（可能夹带凭据）。
8. **审批沿用现有通用卡**（`TaskCard` 展开 args 的 JSON，代码原文可见；
   `replayable=False` ⇒ 批准条走「不可撤销」那一档）。⚠️ 设计稿 §4.2 说的
   "只显示代码前 2000 字"**没有单独做**：现有卡片没有按工具定制的渲染层，为一个工具
   新开一层不划算。**未目验**（见下）。
9. **左栏「内部能力包」会看到 `run_python`**, 即使本空间没开通：那张目录是
   **平台恒定清单**（`configurable_builtins` 不过租户闸，既有判据
   `len(configurable) == 26` 钉着）。它只能被**预先停用**，⛔ 勾上也不会装配 ——
   真正开通只在超管页。这是"平台有、你还没开"的如实呈现，不是漏接线。

判据与验证：

- `tests/test_agent_run_python.py` **13 passed**；`RP-1~RP-6` **6/6 红**，
  逐字节还原后复跑 13 passed。
- 连带面：`tests/test_agent_tools.py` 的 `MODULE_BUILTINS` 补 `run_python`，
  `_stub_features` 里把 `_run_python_on` 钉成 `True`（撑满目录 vs 装配的既等判据）；
  `tests/test_agent_config_api.py` 的 `configurable` 计数 25 → **26**。
- `tests/test_agent_mcp_catalog.py::test_catalog_brief_keeps_every_name`：工具名解析
  现在**只认登记在案的名字** —— `report_generate` 的描述里有「可用模板」多行
  markdown 列表（同样以 `-` 加空格开头），旧写法会把它们当成额外工具。⚠️ 这不是放宽判据：
  期望集合直接由入参推导（`_CATALOG_BUILTINS` + 外部工具），两档各自**全等**。
- 受影响 12 份文件合跑 **414 passed**（不是全量 pytest）。
- `npm run test`（结构检查）全绿；`npm run build` 重建 `agent-dist`（含批 1 的三个
  `dataset_*` 标签，此前源码改了但产物没跟上）。

⚠️ **未目验**（已进 `docs/pending-browser-verification.md`）：超管页「代码执行」列的
勾选/徽章、批准卡上代码的可读性、执行后文件出现在「文件」板块、超管勾上后左栏
`run_python` 的停用 chip 行为。

> 部署提醒：本批改了 `.py`，需要重启主服务（:8000）才生效；沙箱服务本身未变，
> 容器边界的四项仍按 §4.9 的"未在本机验证"处理。

---

## §5 阶段 3：子智能体（先顺序，后并行）

### 5.1 顺序版

```
run_subagent(task: str, tools?: [名字], max_iters?: int, max_seconds?: int)
```

- 复用**现有的 `run_agent` 循环**，不是新引擎：独立 messages、独立预算、
  白名单工具（v1 只允许**只读**：`schema_describe` / `schema_preview` /
  `metrics_dictionary` / `metric_query` / `sql_query` / `kb_search` / `dataset_*`）。
  ⚠️ 前四个是 2026-11-08 第三次真跑补的（原先只有后五个 ⇒ 子任务「查清口径、
  涉及哪几张表」根本做不了），见 §5.8。
- 返回**摘要**（≤ 2000 字），⛔ 不回传完整对话与行数据。
- 硬护栏：递归深度 **2**（父 → 子 → 孙；孙不能再开）。
  🆕 2026-11-08 用户拍板由 1 抬到 2：第一道防线是 `_spawn_subagent` 造子 ctx 时
  按深度把 `run_subagent` 滤掉（那一层看不到这个工具），第二道是 handler 的
  `subagent_depth >= _SUBAGENT_MAX_DEPTH`。⚠️ 每层各有一份预算，且每层每次派发
  都扣**同一个**日配额计数器 ⇒ 总成本仍由配额封顶。
  `max_iters` / `max_seconds` 各受平台设置封顶（默认 **8 轮 / 300 秒**，
  `agent_subagent_max_iters` / `agent_subagent_max_seconds`，每次派发现读）、
  token 预算独立且计入父任务的成本归属（`label` 带父 task id）。
  ⚠️ 2026-11-08 三次调整：4 → 6 →（升为设置项）**8**。真跑里"表结构 + 指标口径 +
  知识库文档"三件事是**串行**的（不看到表结构就不知道该查什么口径）
  ⇒ 3 次工具调用 + 1 次作答恰好把 4 轮用光、零交付。
  轮次预算是**工具调用**的预算，查证类任务天然吃轮；且**秒数必须先够**
  （只加轮次是空旋钮：每轮 ~8~12s，60 秒撑不到 5 轮）。
  🔄 同日用户再把秒数 120 → **300**（一个口径 = 查指标字典 + 看表结构 + 试查，
  120 秒只够两三轮）；外层超时随之上抬：单发 **340s**（300 + 收口 25 + 余量 15）、
  并行 **350s**（300 + 25 + 25）。三者关系由
  `test_settings_registry.py::test_外层超时盖得住子智能体自身预算` 钉着。
- 取消传播：父任务终止/暂停 ⇒ 子任务一起终止（复用现有 CAS，⛔ 不新造状态）。
- 事件：新增 `parent_step` 字段，TracePanel 按父轮次分组；未知字段按既有向前兼容处理。
- 工具属性：`readonly=True`（白名单只读，所以这个标注是诚实的）；
  是否需要审批：**不需要**，但有配额与超时。

### 5.2 并行版 `run_subagents`（批 6a）与后台派发（批 6b）

**2026-11-08 拍板**（三个岔路口，用户选定）：

| 决定 | 取值 |
|---|---|
| 对谁开放 | **每空间 opt-in，缺键 = 关**（照 `run_python_on` 那套），超管页多一列「并行派发」 |
| 并发数 | **平台设置** `agent_subagent_max_parallel`，**默认 2、可调 1~8**、hot 现读；⛔ 不开放给模型传 |
| 父层空闲 | **同批做后台派发**（拆成 6a / 6b 两个可独立验证的子批） |

#### 6a 并行（父层仍然等）

```
run_subagents(tasks: [{task, tools?}, …]) → 一份合并摘要
```

- **不是新执行路径**：`_run_subagent` 里"建子 ctx → `run_agent` → 拼摘要"三段抽成
  `_spawn_subagent()`，单发与并行共用；并行只是 `asyncio.gather` 多份。
- `tasks` 份数 **≤ `agent_subagent_max_parallel`**（一波跑完，⛔ 不排多波：
  排波会让墙钟变成 波数 × 单发时长，直接冲破外层工具超时）。
- **配额逐个扣**（每份一次 `take_subagent_quota`）。扣到第 k 份失败 ⇒ **只派前 k−1 份**
  并在摘要头如实写「第 k~N 份没有派出：今天次数用完」，⛔ 不静默少派。
- **取消**：`gather(..., return_exceptions=True)` 只吞 `Exception`；`CancelledError`
  必须**原样上抛**（父任务暂停/终止时子运行不能继续烧 token）。用 `finally` 兜底取消
  所有在飞子任务，⛔ 不把取消吞成"某个子任务失败"。
- **聚合**：`子任务 1：…` / `子任务 2：…`，失败项如实标失败（⛔ 不吞）；
  每份摘要上限 = `_SUBAGENT_SUMMARY_CHARS / 份数`（否则第一份吃光预算）。
- **进度**：`subagent_progress` 载荷加 `sub`（第几份）与 `task_label`（截断后的任务名）。
  ⇒ 事件契约 **6 → 7**。前端在父层那一行下面按 `sub` 分三串（第 N 轮 / 正在调 X / 完成）。
- **外层超时**：新增 `agent_tool_run_subagents_timeout`（默认 = 单发那份 + 10 秒，
  因为并发墙钟 ≈ 最慢那一份，不是求和）。⚠️ 2 核机器上 N 份并发会互相拖慢，
  留的余量要比单发宽。

#### 6b 后台派发（父层不再等）

```
run_subagents(tasks: […], background: true) → 立刻返回句柄（"已派出 2 个，稍后投递"）
```

- **投递箱**：`_outbox` 挂在本次 run 上（⛔ 全局）。子运行完成 ⇒ 把结果塞进投递箱；
  主循环在**每轮模型调用之前** drain 一次，插一条 **`SystemMessage`**。
  🔴 ⛔ 不许伪装成 `ToolMessage`：那一次 `tool_call` 已经回应过，再插一条 =
  破坏"每个 `tool_call.id` 恰好一条 `ToolMessage`"的结构约束（网关直接 400）。
- **父层收尾时仍未完成** ⇒ **取消**并如实说明（⛔ 不许变成"晚一点再等"）：
  答案尾部/`unfinished` 里写「还有 N 个子任务没跑完，已取消」。
- **取消与快照**：父任务暂停/终止 ⇒ `finally` 里 cancel 全部在飞子运行；
  快照里只记**事实**（"派出了 N 个，其中 M 个被中断"），⛔ 不把子运行的对话塞进快照。
- **成本**：子运行的用量在**投递时**并入父任务 `usage_total`；即使被取消也要并入
  （token 真花了）。`label` 仍带父 task id。
- **进度**：后台子运行与父层自己的轮次**同时**在动 ⇒ `sub` 编号必须能让前端把
  两串分开显示（同一行里两个进度轴）。

#### 两条共同红线

1. 🔴 **不许有孤儿协程**：任务结束/取消/异常三条路径都要把在飞子任务取消干净。
   子运行 `store=None` ⇒ 进程重启后**没有任何东西能把它们捡回来**，"丢了"这件事
   必须在父任务的答案/库里如实写一句，⛔ 不许静默消失。
2. 🔴 **日配额是唯一成本闸门**：并行 × 后台会把 token 峰值乘上去，配额必须
   **在派发之前**扣（扣不到就不派），⛔ 不许"先跑再记账"。

#### ✅ 6a 已落地（2026-11-08）—— 与上面草稿的四处**刻意偏离**

| 草稿写的 | 落地做法 | 为什么 |
|---|---|---|
| `subagent_progress` 加 `sub` + `task_label` | **只加 `sub`** | `idx` 已经是父屏唯一的行身份；任务名在 `tool_call.args` 里已经有一份，再加一份 = 同一事实两处回答，且会把任务描述（可能夹带业务数据）**推进事件流** |
| `gather(..., return_exceptions=True)` | **不加** `return_exceptions` | `_spawn_subagent` 自己 `except Exception` 把每个子运行的失败**归一成结果字典** ⇒ 走到 `gather` 的只剩 `CancelledError`，必须让它掀翻整批（这才是取消传播）。`return_exceptions=True` 会把取消**变成某个子任务的返回值** —— 正是草稿第一条红线禁止的形状 |
| tasks 份数 > 并发上限 ⇒ 排多波 | **直接拒绝**（`⛔ 一次最多派 N 个`） | 排波的墙钟 = 波数 × 单子预算，而外层超时只有一个数；乘出来必然冲破，症状是一句笼统的工具超时 |
| 每份摘要上限 `总预算 / 份数`（未定总预算） | 总预算 **4000 字** / 份数，下限 300 | `agent_tool_output_max`（12000）会先截断，而那种截断在**循环层**、模型只看到"最后几个没了" |

落地清单：

| 文件 | 改动 |
| --- | --- |
| `src/octoever/agent/tools.py` | `_spawn_subagent()`（单发/并行共用）+ `_subagent_tools_arg()`（共用解析器）+ `_run_subagents` handler + `RUN_SUBAGENTS` spec + `_subagent_parallel_cap()` + `_subagents_parallel_on()`（fail-closed）；`build_tools` 里 **opt-in 才装**（`file_export` 之前）；`TOOL_REGISTRY` / `TOOL_TIMEOUT_SETTING` 各一条；镜像表同步 |
| `src/octoever/config.py` | `agent_subagent_max_parallel`（默认 2，1~8）+ `agent_tool_run_subagents_timeout`（170s） |
| `src/octoever/settings_registry.py` | 两项 hot + 可写 + desc；🔴 加在 **SR3 锚点之外**（那三行是变异唯一锚点，插进去会让它变空操作） |
| `src/octoever/utils/agent_config_store.py` | `subagents_parallel_on` / `set_subagents_parallel_on` / `subagents_parallel_on_of`（缺键 = 关） |
| `src/octoever/api/schemas.py` + `admin/tenant_routes.py` + `static/user.html`（空间管理 tab） | `TenantOut` / `TenantUpdateRequest` / 三处回显 / 空间列表多一列「并行子智能体」（`None` = 不动它）；⚠️ 2026-11-08 从孤儿页 `spaces.html` 搬来 |
| `src/octoever/agent/events.py` + `loop.py` | 契约 **6 → 7**（`subagent_progress` 加 `sub`）；`_subagent_sink(emit, idx, sub=None)`，`sub is None` ⇒ **一个键都不写**；`_sink.with_sub(n)` 给并行那几路盖序号 |
| `frontend-agent/` | `agent-events.js` 版本 7；`ChatView` 按 `sub` 给文案加「子N · 」前缀、按路记轮号（单发文案逐字不变）；`tool-labels.js` 加 `run_subagents: '同时派多个子智能体'` / 「系统」组；T2 变异锚串同步；产物已重建 |
| `tests/` | `test_agent_subagent.py` +6 条判据（opt-in / 真并发 / 超上限拒绝 / 一项写错全不派 / 逐个扣配额 / `sub` 帧）+ 变异 `SUB-23~26`；`MODULE_BUILTINS` / 可配置目录 27→28 / `_stub_features` 补 stub；`test_settings_registry.py` 两处补判；`test_agent_flow_step.py` 契约 5→7（此前**已是红的**，与 events.py 的 6 脱节） |

验证：受影响 8 份用例 **235 passed**；变异 7/7 如期红（其中 SUB-23 第一版判据是**空的**，
改成"同时在场峰值 = 2"之后才红 —— 这正是"判据写了 ≠ 装置接上了"那条）。前端 28 份结构检查
2016 条断言全绿，`vite build` 通过。⚠️ **界面未目验** ⇒ 已进 `pending-browser-verification.md`。

#### ✅ 6b 已落地（2026-11-08）—— 一处**必要的偏离**：不插第二条 `SystemMessage`

草稿写的是「每轮模型调用前 drain，插一条 `SystemMessage`」。对着装机的 `langchain_anthropic`
源码核过后，这条路**走不通**：

```python
# langchain_anthropic/chat_models.py::_format_messages
if system and (i := idx) is not None and ...:
    raise ValueError("Received multiple non-consecutive system messages.")
```

⇒ 在消息列表中间再插一条 `SystemMessage`，网关会在下一次调用直接 400。**落地做法**：把回执
**追加到 `messages[0]` 那条 system 的正文尾部**（与 `_note_disabled_tools` / `_note_gone_tools` /
`_drive_flow` 同形）。代价是**每次投递都会让前缀缓存失效一次**（system 变了），换来的是结构正确。
⛔ 不许"为了省缓存"改成 `HumanMessage`/`ToolMessage`：后者正是红线一（每个 `tool_call.id` 恰好一条
`ToolMessage`）禁止的形状。

| 草稿写的 | 落地做法 | 为什么 |
|---|---|---|
| 每轮 drain ⇒ 插一条新 `SystemMessage` | **追加到 `messages[0]`** | 见上：多 system 非连续 ⇒ `ValueError` ⇒ 网关 400 |
| 成本"在投递时"并入父任务 | **子运行每轮就把用量记进父投递箱**（`usage_sink`），父层一次性合并 | 被取消的子运行**没有返回值**；只在投递时记 ⇒ 取消那部分 token 凭空消失。每轮记 + 合并一次 = 取消的也算上 |
| 收尾说明写进答案尾部/`unfinished` | 写进答案尾部（`pending_note`） | `unfinished` 是**落库字段**且有自己的消费方；答案尾部是用户当场看得见的位置，且暂停态会续跑，续跑时不该带一份过期说明 |

落地清单：

| 文件 | 改动 |
| --- | --- |
| `src/octoever/agent/loop.py` | `_SubagentOutbox`（`dispatch` / `_on_done` / `drain` / `cancel_all` / `settled` / `pending_note` / `usage`）+ `_SUBAGENT_OUTBOX` contextvar（**在 `try` 之前 set**，否则 `asyncio.wait_for` 建的 Task 继承不到）+ `_note_background_results`（`phase="done"` 收行文案、`_wrap_untrusted` 包裹、6000 字总帽）+ `_accrue_child_usage`（`usage_merged` 一次性）+ `_settle_background`（**幂等**：暂停路径与 `finally` 各调一次）；`run_agent` 新增 `usage_sink`；暂停分支与正常收尾都并用量、写说明 |
| `src/octoever/agent/tools.py` | `_spawn_subagent` 读 `_SUBAGENT_OUTBOX` → `usage_sink`；`_run_subagents` 新增 `background` 分支（**无投递箱 ⇒ 拒绝且不扣配额**，choke 在扣配额之前）；`RUN_SUBAGENTS` schema 加 `background` |
| `frontend-agent/src/views/ChatView.vue` | `subagent_progress` 新增 `phase === 'done'` 分支：收掉那一行的进度文案（否则「正在调 X」永远挂着） |
| `tests/test_agent_subagent.py` | +6 条判据（立刻返回 / 无投递箱拒绝 / 下一轮投递 / 收尾取消 / 用量挂箱 / 只并一次）+ 变异 `SUB-27~31` |

验证：`test_agent_subagent.py` **41 passed**；变异 **5/5 如期红**；受影响 6 份用例 **233 passed**
（子集覆盖率 22.58% < 45% 的门槛是跑子集必现，不是用例红）。前端 28 份结构检查 2016 条断言全绿，
`vite build` 通过，产物已重建。⚠️ **后台派发的界面未目验** ⇒ 已进 `pending-browser-verification.md`。

#### 🔧 2026-11-08 调参（用户拍板）：秒数 120 → 300 · 递归 1 → 2 层

| 项 | 旧 | 新 | 连带面 |
|---|---|---|---|
| `agent_subagent_max_seconds` | 120 | **300** | 外层单发 `agent_tool_run_subagent_timeout` 160 → **340**；并行 `agent_tool_run_subagents_timeout` 170 → **350**（都按"自身预算 + 收口 25 + 余量"重算） |
| 递归深度 | 1 | **2**（父 → 子 → 孙） | `_SUBAGENT_MAX_DEPTH`；`_SUBAGENT_SPAWN_TOOL` 只在 `child_depth < 2` 时进子运行默认白名单；`_spawn_subagent` 到上限时滤掉并回落取数白名单；handler 用 `>=` 拒绝。`_run_subagents`（并行）**仍只在主智能体这一层**。 |

判据：`test_agent_subagent.py` **45 passed**（+4：depth=2 拒绝 / depth=1 可再派 /
depth=0 的子运行默认工具含 `run_subagent` / 到上限的子运行拿不到它 / 并行子运行默认也含它）、
`test_settings_registry.py` **20 passed**；受影响 6 份用例全绿
（subagent 45 / settings 20 / tools+loop+flow 116 / mcp_catalog）。
变异 `SUB-3 / SUB-32 / SUB-33 / SUB-34 / SR3 / SR4` **6/6 红**。
⚠️ 改了工具描述（默认秒数与层数、新增「典型触发」一行）⇒ 全体租户的
**前缀缓存一次性失效**（本批只发生一次；⛔ 别为此再单独改描述）。

⚠️ **已知形态（本轮不修）**：子运行（depth=1）派孙运行（depth=2）时，孙运行按
**平台预算**（300s）派发，而子运行自己**剩余**的时间可能更少 —— 外层工具超时 340s
只在"子运行这一层"的总超时上兜底。症状是"子运行晚派孙辈 ⇒ 子运行先被自己的超时
掐断，孙辈被取消"，已花的 token 照记。这是**成本浪费**、不是正确性问题；
根治要把"剩余预算"传进 `ToolCtx`（快照形状会变）⇒ 另开一批，⛔ 别在本批顺手加字段。

### 5.3 判据

- 单测：预算截断、深度拒绝、取消传播、成本归属、失败汇总。
- 结构检查：TracePanel 子任务分组的文案与选择器。
- 变异：去掉深度限制应红；把失败项从汇总里吞掉应红。

### 5.4 批 5 落地记录（2026-11-08，`run_subagent` 顺序版）

| 文件 | 改动 |
| --- | --- |
| `src/octoever/agent/registry.py` | `ToolCtx` 新增 `subagent_tools`（**`tuple`**）/ `subagent_depth` / `task_id`；顺手订正一条**过期注释**（`query_results` 自批 2 起**进**快照） |
| `src/octoever/agent/tools.py` | `_run_subagent` handler + `RUN_SUBAGENT` spec；`_SUBAGENT_ALLOWED_TOOLS` / 硬上限常量；`build_tools` 末尾按 `ctx.subagent_tools` 收窄（**连同外部工具一起筛**）；装配进 `agent` 桶（`file_export` 之前）；`TOOL_REGISTRY` + `TOOL_TIMEOUT_SETTING` 各一条；docstring 镜像表同步 |
| `src/octoever/agent/loop.py` | `run_agent` 新增 `limit_iters` / `limit_seconds`（**只做 `min()`**）；入口 `replace(ctx, task_id=task_id)` |
| `src/octoever/config.py` + `settings_registry.py` | `agent_subagent_daily_limit`（默认 20/天）+ `agent_tool_run_subagent_timeout`（110s）+ 🆕 `agent_subagent_max_iters`（8）/ `agent_subagent_max_seconds`（90）；四项全 hot + 可写、desc 齐全 |
| `src/octoever/utils/agent_config_store.py` | `take_subagent_quota`（子键 `subagent_day`，与 `run_python_day` **分开记账**）；`take_run_python_quota` / 它共用 `_take_daily_quota` |
| `frontend-agent/src/lib/tool-labels.js` | `run_subagent: '派个子智能体'` / 归「系统」组（纯装饰，缺键回落裸名） |
| `tests/test_agent_subagent.py` | 18 条判据 + `SUB-1~SUB-10` 十条变异 |
| `tests/test_agent_tools.py` / `test_agent_api.py` / `test_agent_config_api.py` / `test_mcp_ext_degrade.py` | `MODULE_BUILTINS` / 逐字清单 / 计数器 26→27 / 25→26、24→25 / `_BUILTIN` 各补一条 |

实现口径（都以代码注释为准）：

1. **复用 `run_agent`，不是新引擎**：子运行 = 同一条循环 + 一份被收窄的 `ToolCtx`。
   `store=None` ⇒ 不写控制面、不存快照；`task_id=ctx.task_id` ⇒ 成本仍记在**父任务**上。
2. **白名单是 `ctx` 字段，不是新参数**：`run_agent` 里没有第二个工具注入点
   ⇒ 判据落在 `build_tools` 的**最后一步**（放前面会被后面几条 `specs +=` 加回来）。
3. **白名单外的名字 ⇒ 明确拒绝**，⛔ 不静默过滤（模型会以为自己查过）。白名单是
   `sql_query` / `kb_search` / `dataset_*` 五个，`run_subagent` **不在里面**。
4. **两道递归防线**：白名单里没有它自己（第一道）+ `subagent_depth > 0` 直接拒绝（第二道）。
5. **预算只许收紧**：`max_iters` / `max_seconds` 夹到平台设置之内（默认 8 / 90，
   每次派发现读）；`run_agent` 的 `limit_*` 也只 `min()`
   ⇒ 一个坏掉的调用方最多把这一轮压得很小。
6. **子运行拿的是全新登记簿**：`query_results` / `last_query` 换成新对象。共享的话，
   子智能体查到的 `q1` 会挤进父层，父层随后用它做代码执行/画图，**没有任何红灯**。
7. **取消靠父层 `_race_tool_call` 的 cancel**，`CancelledError` 原样抛出
   （⛔ 不被 `except Exception` 吃掉）。**配额在拒绝之前不扣**，被取消的那次**已扣**
   （它可能已经花掉 token —— 如实记账，不退款）。
8. **`deny_approval=True`**：白名单今天没有要审批的工具，这是**纵深**闸门
   （将来谁往白名单加写工具，子运行会直接拒绝而不是弹审批/真跑）。
9. **审计只记用量**：`agent.run_subagent` 记父任务 id / 工具 / 轮次 / 耗时 / 摘要字数，
   ⛔ 不记任务描述与摘要正文。
10. **摘要 ≤2000 字、失败如实标注**：`unfinished` / 子运行的 `note` 都带回；
    `untrusted_output=True`（摘要可能夹带子智能体抄回的第三方原文）。
11. **默认装配、不需要 opt-in**：与 `dataset_*` 同档（§6.3 的订正：只有危险/低频工具
    才该走 opt-in）。默认提示词**变长一行**（一次性前缀缓存失效，与 `dataset_*` 同性质）。

**有意偏离设计稿的两处（都已拍板，记在这里免得下次当成漏做）**：

- **事件面不做 `parent_step`、不转发子运行的 SSE**（设计稿 §5.1 最后一条说"新增
  `parent_step` 字段，TracePanel 按父轮次分组"）。v1 的 Trace 上是**一行**
  `run_subagent` 调用，`summary` 里带子运行的轮次与耗时。理由：转发子帧要动事件契约
  版本号与前端分组两层，而"子运行里具体哪一轮干了什么"对用户的第一问
  （"这答案哪来的/花了多少"）不是必需 —— 需要时再按设计稿补，⛔ 别在批 6 顺手做一半。
  ⚠️ **2026-11-08 部分收回**（见 §5.6）：现在转发**三档进度**（第几轮 / 正在调什么 /
  调完没成），挂在父层那一行的 `idx` 上。**仍未做** `parent_step`、仍未转发正文
  （`llm_delta` / `think`）—— 那两条照旧不做，别把"进步度"读成"转发子帧已经开放"。
- **左栏「内部能力包」会看到 `run_subagent`**：那张目录是**平台恒定清单**
  （`configurable_builtins` 不过租户闸）。它**默认装**，所以勾掉是真的会生效
  （与 `run_python` 那种"看着在、勾了没用"不同）。

判据与验证：

- `tests/test_agent_subagent.py` **18 passed**；`SUB-1~SUB-10` **10/10 红**，
  逐字节还原后复跑 18 passed。
- 连带面：`test_agent_tools.py`（`MODULE_BUILTINS`）、`test_agent_api.py`（逐字清单
  `count` 25→26）、`test_agent_config_api.py`（`configurable` 26→27、两处 `count`）、
  `test_mcp_ext_degrade.py`（`_BUILTIN`）。受影响 44 份文件合跑 **1326 passed**。
  ⚠️ 中途发现 `build_tools` 的既有用例会传 `ctx=None` ⇒ 白名单判据用 `getattr`
  （否则 5 条与子智能体无关的用例一起红）。
- `npm run test`（结构检查）全绿（28 份 / 2015 条）；`npm run build` 重建 `agent-dist`。

⚠️ **未目验**（已进 `docs/pending-browser-verification.md` #457）：步骤条/过程卡上
「派个子智能体」这一行、Trace 里那一行带摘要的 `run_subagent` 调用、摘要被截断时的提示。

### 5.5 批 5 修正（2026-11-08，第一次真跑撞出来的两条）

**现象**：父智能体派出的子智能体「跑了 4 轮，轮次用尽，正文是空的」，只带回来一句
「没有可用外部工具」，父层据此认为"子智能体没有工具可用"，自己重查了一遍。

三条原因，都是实现缺陷，不是模型不配合：

| # | 缺陷 | 位置 | 修法 |
|---|---|---|---|
| ① | **假告警**：`external_tools_note` 的判据是"`specs` 里有没有 `mcp__` 开头的工具"，而子运行的白名单里**永远没有**外部工具（设计使然）⇒ 它每次都回一句「外部服务是通的，但它下面**没有挂上任何能力包**」。那句对子智能体是**假的**，而且父层挂着包跑得好好的时它照样这么说 ⇒ 把人引去改配置 | `loop.py` 调用点 | 子运行（`ctx.subagent_tools is not None`）**不发** external note；`empty_toolset_reason` 照发（工具集真为空时那条是事实） |
| ② | **零交付**：触顶时 `answer` 取的是**最后一轮的正文**，而子智能体常把每一轮都花在工具调用上 ⇒ 空串。主智能体还能追问，子智能体**只有这段正文** | `loop.py` 末尾 | **收口轮**（`_closing_turn`）：触顶且一个字都没有时补一次**不带工具**的调用（`_build_agent_llm(ctx, [], ...)` 不 `bind_tools`），只让它把已查到的写成结论。**不占 `max_iters`**，失败不抛 |
| ③ | **预算定小了**：默认 3 轮 / 硬上限 4 轮，而"表结构 + 指标口径 + 知识库文档"是**串行**三件事 ⇒ 3 次工具调用 + 1 次作答恰好用光 | `tools.py` 常量 | 变成平台设置：默认 **8 轮 / 90 秒**，外层超时 110 秒；两档**每次派发现读**（hot + 可写）。设计稿 §5.1 已同步。🔄 当晚第二次真跑后又抬到 **120 秒 / 外层 160 秒**（见 §5.7） |

**配置面**（2026-11-08）：`agent_subagent_daily_limit` / `agent_tool_run_subagent_timeout` /
`agent_subagent_max_iters` / `agent_subagent_max_seconds` 四项
在「用户中心 › 平台配置 › 智能调度」里**可写了**（hot，改完即生效，不用重启）。
前两项原本只在 `_HOT`、不在 `_WRITABLE` ⇒ 界面有值、徽章写着「热生效」、**却没有输入框**，
也不说为什么；后两项（轮次 / 秒数）同日从 `tools.py` 常量升为设置项。
判据：`tests/test_settings_registry.py::test_子智能体配额与超时可写且热生效`
+ `test_外层超时盖得住子智能体自身预算`（钉住"外层 > 自身秒数 + 10"）。

⚠️ **轮次与秒数必须成对调**：一轮模型调用连工具约 8~12s，只加轮次 = 跑到一半忽然超时；
外层超时（默认 110s）必须大于自身秒数，否则外层先掐断、收口轮跑不完。
递归已被两道防线堵死（白名单没有 `run_subagent` + `subagent_depth`）
⇒ 这两项是**成本旋钮**，不再按"防自我复制"的平台常量对待。

**纪律（这批新增）**：

- 🔴 **收口轮只对子运行**（`ctx.subagent_tools is not None`）。主智能体触顶那条文案承诺了
  "以下是已取得的证据"，多跑一轮会改它的成本与界面时序 ⇒ 那是另一批的事，⛔ 别顺手放开。
- 🔴 **收口轮的测试必须用同一个 `_ScriptedLLM` 实例**：收口轮会**再 build 一个** LLM，
  工厂每次返回新对象的话 `calls` 从 0 重数、拿到第 1 轮脚本（一条工具调用）⇒ 用例会以
  "收口轮没用"的样子红 —— **红错了地方**。
- 🔴 **触顶这件事不因为补出了结论就被抹掉**：`unfinished` 里那句
  「已达到最大工具调用轮次」照旧（它是 `stats` 分桶与 `history()` 的判据）。

判据与验证：`tests/test_agent_subagent.py` **20 passed**；`SUB-1~SUB-12` **12/12 红**，
逐字节还原后复跑 20 passed；波及面 31 份文件合跑 **780 passed**；ruff / mypy 相对 HEAD 增量 0。

### 5.6 子运行进度可见（2026-11-08，契约版本 5 → 6）

**现象**：子智能体跑起来之后，主智能体那一屏**什么都不动** —— 过程条上就一行
「派个子智能体」卡着，最长 ~90–120 秒（那是**当时**的预算；今默认 300 秒，见 §5.1）。
用户的原话是「主 agent 啥都没做呢？」：
看起来像死掉，实际是父循环在 `await` 那个工具（顺序版的固有形态，见 §5.2 的并行版）。

⚠️ **这不是批 6 能解决的问题**：并行只缩短**墙钟**，父循环照样在 `await`。
要解决"父层同时继续思考"得让派发变成异步任务 + 结果回灌，那是另一个形态
（设计稿 §5.2 也没承诺）。这一批解决的是它的**表象**：把子运行进行到哪一步说出来。

| 文件 | 改动 |
| --- | --- |
| `src/octoever/agent/events.py` | `CONTRACT_VERSION` 5 → **6**；新增 `STAGE_SUBAGENT_PROGRESS`（排在 `tool_result` 与 `done` 之间）；`PAYLOAD_KEYS` = `{idx, phase, iter, tool, ok}` |
| `src/octoever/agent/loop.py` | `_SUBAGENT_EVENT_SINK`（contextvar）+ `_subagent_sink()`（翻译器，只认三档）；`_run_one_tool` 里 `tool_idx = f"{round_idx}.{slot}"`，调用 handler 前 set、`finally` reset |
| `src/octoever/agent/tools.py` | `_run_subagent` 从 contextvar 取回调，作为 `on_event` 交给子 `run_agent` |
| `frontend-agent/src/lib/agent-events.js` | `CONTRACT_VERSION = 6`；`STAGES` 增一项；`HANDLED` 增一项（**必须处理**，不能登记为不消费） |
| `frontend-agent/src/views/ChatView.vue` | `subagent_progress` 处理体：按 `idx` 找到父层那一行，写 `p.subagent` 文案；`tool_result` 里清空 |
| `src/octoever/static/css/agent.css` | `.proc-head .sub`（11px / muted / 单行省略） |

实现口径（都以代码注释为准）：

1. **只转发三档**：`round`（第几轮）/ `tool`（正在调什么）/ `tool_done`（成没成）。
   子运行的 `llm_delta` / `think` / `round_end` **一律不转发** —— 转发的后果是子智能体的
   正文混进父层的流式回答里，用户会看到两段互相矛盾的话在同一个气泡里长出来。
2. **`idx` 是父子共用的行标识**：`f"{round_idx}.{slot}"`，与 `tool_call` / `tool_result`
   同一份 ⇒ 前端不需要新字段去认"哪一行"，也就不需要新的一套分组键（`parent_step` 仍不做）。
3. **通道是 contextvar，不是 `ToolCtx` 字段**：`ToolCtx` 是 frozen 且**进快照**
   （批 2 的 `asdict`），回调函数既不可序列化、也不该进库。
   🔴 set 必须在 `asyncio.wait_for` **之前** —— `wait_for` 会把 handler 包成一个 Task，
   Task 复制创建那一刻的 context；设在里面等于没设。`finally` 里 reset（成功/失败/取消都覆盖）。
4. **翻译器归 loop.py，不归 tools.py**：`tests/test_agent_events.py` 那条 AST 判据要求
   每个 stage 都从 `EMITTERS`（loop.py / runner.py / routes_agent.py）里以常量发出
   ⇒ 在 tools.py 里 emit 会当场红（而且它是"只进不出"的载荷白名单之外）。
5. **契约版本两边同抬**：形状变了（新 stage + 新键）就抬版本；`<6` 的服务端不发这一帧
   ⇒ 前端只是没有进度行，**不是错误**（`frameIssue` 只在 stage 不认识时才报警）。

判据与验证：`tests/test_agent_events.py` + `tests/test_agent_subagent.py` **30 passed**；
`SUB-5/13/14/15/16` 五条（含"预算不被夹"、"冻结预算"、"丢掉 `on_event`"、
"reset 写成 pass"、"放行 `llm_delta`"）5/5 红；受影响 148 passed。
前端 `agentevent_struct_check.js` 加一条判据（`subagent_progress` **有人处理**）并配 T17 变异，
`npm run test` **28 份 / 2016 条全绿**，`npm run build` 已重建 `agent-dist`。

⚠️ **未目验**（已进 `docs/pending-browser-verification.md` #457 ⑨）：子运行期间父层那一行
出现「第 N 轮 · 正在调 X」、`tool_result` 到达后清空、深色模式下的可读性。

### 5.7 超时也必须收口（2026-11-08 第二次真跑，三条缺陷）

**现象**：第二次派子智能体仍然零交付 —— 「跑到 5 轮、90 秒超时，只留下一句
『最后核实各表记录数』」。用户自己用 `schema_describe` / `schema_preview` /
`metrics_dictionary` / `kb_search` / `sql_query` 查出了答案，**与子智能体无关**。

对着代码核过，是三个**互相独立**的缺陷（少修任何一个，症状都还在）：

| # | 缺陷 | 位置 | 修法 |
|---|---|---|---|
| ① | **只给「轮次用尽」收口，不给「时间用尽」收口**。真跑里子智能体根本摸不到 8 轮上限 —— 90 秒先到（5 轮 ≈ 90s） | `loop.py` 的收口轮判据 | 新增 `_timed_out`，与 `_hit_iter_cap` **并列**；两条失败路径都走收口轮，系统提示分两档措辞（轮次用尽 / 时间用尽） |
| ② | 收口轮的闸门是「**正文为空**」。超时/触顶时 `answer` 取的是**最后一轮的正文**，而那一轮是**调了工具的轮** —— 它的正文是开场白（「最后核实各表记录数」），非空 ⇒ 闸门不开 | 同上 | 判据改成「**这次运行有没有走到最终答案轮**」（= `_hit_iter_cap or _timed_out`）。⛔ 「非空 ⇒ 已有结论」是错的：那两句是两件事 |
| ③ | 超时发生在**工具执行中途** ⇒ `messages` 末尾的 `AIMessage` 有 `tool_calls` 没有对应 `ToolMessage`。收口轮在这条上下文上再问一次会被网关 **400** 拒掉 | `loop.py` | 新增 `_fill_missing_tool_results()`：只补末尾那条未回应的调用，补的是**说明**（「本次运行超时，这一步没有取得结果。」）⛔ 不是空串 |

**预算随之调整**（`config.py` / `settings_registry.py`）：

- `agent_subagent_max_seconds` **90 → 120**（那次 5 轮就吃掉 90 秒，查表 + 查口径 +
  查知识库是串行的）。
- `agent_tool_run_subagent_timeout` **110 → 160**。🔴 「外层 − 自身」那一段**不再是余量**，
  而是**收口轮的预算**：`_subagent_closing_budget()` = `min(25, 外层 − 自身 − 5)`，
  再由 `_closing_turn(timeout=...)` 用 `asyncio.wait_for` 卡住。
  反过来配（外层 < 自身 + 收口轮）⇒ 收口轮被外层掐断，**已经查到的证据一起丢**，
  比不做还糟 —— 用例 `test_外层超时盖得住子智能体自身预算` 钉着
  （`外层 − 自身 ≥ 25 + 5`）。
- 收口轮**不吃** `max_seconds`（它是探索预算）；`closing_seconds` 是独立形参。

**两句话的措辞也改了**：

- 超时那条 `unfinished` 对子运行说「子运行没有跑完，只带回了它最后一条消息」，
  ⛔ 不再说「可以追问以继续」（子运行已经返回，追问不了）。
  🔴 **前缀必须仍是「处理超时」** —— `stats._REASON_BUCKETS` 按前缀分桶，
  换个字面量 = 给统计表加了一个没人分流的桶（`test_agent_stats` 的完整性判据会红）。
- `_run_subagent` 的摘要前缀按**有没有 `answer`** 分叉：有结论说「中途结束」，
  没结论才说「没有得出结论」。两句话同时出现在一份摘要里，父模型会**相信告警**、
  把下面的结论丢掉。

判据与验证：`tests/test_agent_subagent.py` **27 passed**，变异 `SUB-1~SUB-19`
**19/19 红**（新增 SUB-17 超时不收口 / SUB-18 不补工具结果 / SUB-19 有结论仍说没结论）；
`tests/test_settings_registry.py` 20 passed，`SR-1~SR-4` 4/4 红；受影响 7 份文件
**220 passed**（`test_agent_stats` 那条完整性判据当场抓到过新文案，已按它的规矩落前缀）。

### 5.8 收口轮跑起来了，但它仍然"查不明白"（2026-11-08 第三次真跑）

**现象**：第三次派子智能体，用户看到的还是「只留一句『改为分别查询各子表字段』，
没有任何结论带回来」。

**这次先把事实核清了**（证据：`audit_log` 的 `agent.run_subagent` 行 +
`data/logs/octoever.log` + `agent_turns`）：

| 事实 | 证据 |
|---|---|
| 收口轮**确实跑了**、而且**写出了 1171 字** | 审计行 `轮次=3 耗时=62919ms 摘要=1171字`；日志 `17:58:47 整体超时（>60s）` → `17:58:50 [成本] … duration=2665ms` → `完成 iters=3 elapsed=62918ms` |
| 这次的预算是 **60 秒**（不是 120） | 日志 `整体超时（>60s）`；父模型当轮自述「这次会把它的轮次和时限压小」⇒ 是**模型自己把 `max_seconds` 收窄到 60** |
| 子智能体手里**没有** `schema_describe` / `schema_preview` / `metrics_dictionary` / `metric_query` | 审计行 `工具=sql_query,kb_search,dataset_join,dataset_filter,dataset_aggregate`；而 `_SUBAGENT_ALLOWED_TOOLS` 当时正是这五个 |

⇒ 收口轮不是这次的病因（上一批修的那三条是真的、也生效了）。这次的病因有两条：

| # | 缺陷 | 位置 | 修法 |
|---|---|---|---|
| ① | **白名单缺了"查口径/查结构"的四个只读工具**。用户派的子任务**就是**「查清『案件数量』的口径、涉及哪几张表」，而它只能拿 `sql_query` 猜表名 ⇒ 3 轮 7 次查询全花在试错上，到点被掐断 | `tools.py::_SUBAGENT_ALLOWED_TOOLS` | 加 `schema_describe` / `schema_preview` / `metrics_dictionary` / `metric_query`（四个都是 `readonly=True` + `replayable=True`；`metric_query` 走指标端点那一条，列级权限 / RLS / 脱敏全在服务端，比自己拼 SQL 更安全） |
| ② | **子运行不知道自己有几轮几秒**。它把每一轮都当成"还能继续查" ⇒ 最后一轮还在写开场白。收口轮只能在**工具已经收走**之后补写 | `loop.py::_subagent_budget_note` | 子运行首跑的 `messages[0]` 追加一段：`N 轮 / M 秒`、先调最有用的一枪（口径先 `metrics_dictionary`，表结构先 `schema_describe`）、**最后一轮不要再调工具**、来不及查的如实写"没查到" |

**顺带一个模型侧的坑**：`run_subagent` 的 `max_seconds` 说明此前只写「只能往下收」，
模型把它理解成"调小可以避免超时"，于是**主动**把 120 收成 60 —— 正好提前被掐断。
说明改成「⛔ 不要为了『避免超时』把它调小」。

**判据**：`tests/test_agent_subagent.py` **29 passed**，新增变异 `SUB-20`（白名单缺四个）/
`SUB-21`（不发预算段）/ `SUB-22`（预算段不判子运行，主智能体也长出"你只有 N 轮"），
`--only` 三条 **3/3 红**、还原后 29 passed。

⚠️ 修的时候**没有真跑**：1171 字里到底写了什么，源码侧拿不到（子运行 `store=None`、
`agent_turns.trace` 的 `summary` 只留 121 字）⇒ 当时只按"缺少工具 + 不知道预算"
这两个可证事实修，不声称"已修好"。

✅ **2026-11-08 18:26 真跑通过**（同一份代码，重启后第一次派发）：

| 项 | 值 | 说明 |
|---|---|---|
| 工具 | `schema_describe, schema_preview, metrics_dictionary, metric_query, sql_query` | 🔴 白名单**确实换成了新的**（上一次是 `sql_query,kb_search,dataset_*`） |
| 轮次 / 耗时 | 5 轮 / **45829ms** | 在 120 秒内自己跑完 |
| 摘要 | **3257 字** | 父层拿到的是真结论 |
| 收口轮 | **没有触发**（日志无「子运行收口轮」行、无「整体超时」行、`unfinished=False`） | ⇒ 它是**自己收的尾**，不是被掐断后补写的 |

⇒ 此前几轮的病根确认是"**查不明白**"（没有结构/口径工具），不是"收口不动"
（收口轮那三条修复是必要的，但不是这一档的主因）。

---

## §6 跨阶段的装配红线（三处最容易静默的地方）

### 6.1 `space_toggleable` 陷阱

新工具必须落在 `readonly=True` **或**（`needs_approval=True` **且** `write_op ∈ {"create","update"}`）
里，否则 `build_tools` **根本不装配它**，且**没有任何红灯**
（页面照常打开、聊天照常能答，只是模型永远看不到那个工具）。

### 6.2 「默认关」与停用表方向相反

- 模块闸门：**缺键 = 开**（存量空间不能被升级关掉）。
- 停用表：**缺键 = 全开**（空间自动跟随平台新增工具）。
- ⇒ 一个新危险工具如果按常规加，会**默认出现在所有空间**，只靠审批拦。
- ⇒ `run_python` 必须走**独立 opt-in 表**（例如 `agent_config["run_python_on"]` 或独立的
  `builtin_tools_on` 白名单），**缺键 = 关**。这一条与模块闸门相反，是**刻意**的：
  新增的是"执行面"，不是既有模块。

### 6.3 提示词与缓存

新工具只应在**开关打开时**才追加进 `_tool_catalog`。
否则默认配置下系统提示词变长 ⇒ **全体租户的前缀缓存失效**（本仓已有这条教训）。
⇒ 默认配置下的提示词必须**逐字节不变**；开启后变长是预期的，但要按灰度上线。

🔴 **本条的适用范围（阶段 1 落地后订正）**：它约束的是**危险/低频工具**
（`run_python` 这类要独立 opt-in 的）。`dataset_*` 是默认开的纯只读加工，
目录里多三行是**一次性**的提示词变化（发版时全体缓存失效一次，之后稳定）——
这与"按租户开关逐次变长"不是一回事。⛔ 不要为了守这条去给它们加 opt-in：
默认关 ⇒ 模型永远看不到工具，阶段 1 的"先用真实对话量一量够不够"就无从谈起。

### 6.4 三处名单 + 计数

每加一个内置工具，同时改：
1. `build_tools` 函数体（真正的装配）
2. 它的 docstring 镜像表
3. `tests/test_agent_tools.py::MODULE_BUILTINS`
4. 若该工具出现在结构检查/前端标签里：`tool-labels.js`（中文名）+ 对应 `checks/`

---

## §7 风险总表

| 阶段 | 风险 | 是否静默 | 严重度 | 缓解 |
|---|---|---|---|---|
| 1 | 模型误用计算工具 | 否（多一轮可见） | 低 | 工具描述 + 提示词 |
| 1 | 结果集超限 | 否（拒绝并说明） | 低 | 10×200 硬上限 |
| 2 | 新工具不装配（`space_toggleable`） | 🔴 **是** | 高 | §6.1 先判 + 用例钉住"工具出现在目录里" |
| 2 | 新工具全平台默认可用（停用表 fail-open） | 🔴 是 | 高 | §6.2 独立 opt-in 表 |
| 2 | 恢复后数据为空（快照剔除 `query_results`） | 🔴 **是**（沙箱收到空数据也"成功"） | 高 | ✅ 已消除：§4.1 方案 A 已落地（登记簿进快照）；阶段 3 仍要保留"qid 不存在就拒绝"的入口校验 |
| 2 | 沙箱逃逸 / 残留 | 否（可审计） | 高 | 容器 + rlimits + 清 tmp；有 bwrap 优先 |
| 2 | 内存挤爆主服务 | 否（OOM 可见） | 高 | 512m + 并发 1 + 队列上限 |
| 2 | 提示词缓存失效 | 是（变慢） | 中 | §6.3 开关打开才进目录 |
| 3 | token 爆炸 | 是（账单） | 中 | 预算/轮次/超时三重上限 |
| 3 | 取消不传播 | 🔴 是（后台继续烧） | 高 | 复用 CAS + 用例钉住 |
| 3 | Trace 变深难读 | 否 | 低 | `parent_step` 分组 + 默认收起 |

---

## §8 分批与工时

| 批 | 内容 | 依赖 | 工时 |
|---|---|---|---|
| **1** | `dataset_join/filter/aggregate` + 登记簿复用 + 判据/变异 | 无 | ✅ 已落地（`v0.206.0`） |
| **2** | 决策点 R1（登记簿进快照）+ 快照用例 + 报告槽位用例同步 | 1 | ✅ 已落地（方案 A，`v0.206.0`） |
| **3** | sandbox sidecar + unix socket runner + 限额 + 集成测 | 2 | ✅ 已落地（`v0.206.0`；见 §4.9） |
| **4** | `run_python` + 审批 + 附件落盘 + 前端卡片 + opt-in 开关 | 3 | ✅ 已落地（`v0.206.0`；见 §4.10） |
| **5** | `run_subagent`（顺序） | 1 | ✅ 已落地（`v0.206.0`；见 §5.4） |
| **6** | `run_subagents`（并行，并发 2）+ 6b 后台派发 | 5 | ✅ 已落地 6a/6b（`v0.206.0`；见 §5.2） |
| | **合计** | | **≈7–14 人日** |

> 口径：熟悉本仓的工程师人日，含自测与用例，不含评审与灰度观察。

---

## §9 明确不做

- ⛔ 不做"每次对话都跑代码"。
- ⛔ 不做 PTC 工具桥接（v1）。
- ⛔ 不做远程沙箱、不做 DinD。
- ⛔ 不做递归子智能体、不做 DAG/并行分支（流程层保持线性）。
- ⛔ 不改现有 22 个工具的行为与默认提示词（默认配置逐字节不变）。
- ⛔ 不把 pandas 装进主应用镜像。

---

## §10 要你拍板的四个岔路口

1. **R1 登记簿进快照**：接受"恢复后用暂停那一刻的数据"吗？（推荐 A）
2. **沙箱通信**：unix socket（推荐）还是独立 internal 网络？
3. **默认开关**：`run_python` 平台默认关、由超管按空间开 —— 接受吗？
4. **配额**：每日 50 次 / 单次 10s / 并发 1 —— 这三个数合适吗？

---

## §11 验证纪律

- 每批自带判据与变异（py 侧 `MUTATIONS` + `scripts/mutate.py`；前端结构检查 + `mutate.js`）。
- 涉及 UI 的批次：`node checks/run_all.js`（当前 **2015 / 28**）必须在 `npm run build` **之前**跑，
  产物入库。
- 沙箱集成测默认不进 CI（需要 Docker）；用 `SANDBOX_INTEGRATION=1` 显式开启。
- 所有界面改动未目验前进 `docs/pending-browser-verification.md`，⛔ 不写成"已验"。
