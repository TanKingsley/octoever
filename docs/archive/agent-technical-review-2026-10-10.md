# 智能调度（Agent 模块）· 技术评测报告

> **评测日期**：2026-10-10（当日实测）
> **被测版本**：`git tag` = **v0.175.0** · 提交 `f3cf1621`（`main`）· 工作区干净（仅未跟踪 `data/`）
> **读者**：技术负责人 / 架构评审 / 上线决策人
> **证据纪律**：本报告每条结论**必须带 `文件:行号`**，可用 `git show f3cf1621:<file>` 逐条复核。
> 凡无直证者一律标注 **【推断】** 并写明推断依据；凡**本次未跑**的判据一律标注「未复跑」。

---

## 0 摘要与结论

**一句话**：智能调度是一个**工程质量远高于其年龄**的模块 —— 用 ~2.5 周做出来的 3.1 万行代码，
带 34 份设计稿、4,860 条 pytest 判据、1,375 条前端结构断言与 759 条变异，
在**运行时治理**（六态状态机 + 三把 CAS + 多副本租约 + HITL + 挂起唤醒）上**超出**同规模平台；
但它**现在还不能上线**，卡点不在功能，而在**三件与代码质量无关的事**（见 §0.3）。

### 0.1 结论速览

| 维度 | 评级 | 一句话判据 |
|---|---|---|
| 技术模块与架构 | **A-** | 分层清晰、依赖单向（12 个文件依赖 agent，反向 0）；但 `run_agent` **911 行单函数**把八件事串在一起 |
| 后端 · 运行时 | **B+** | 终止分支 9 条、工具层「永不抛」、熔断按 run 隔离；**静默失败点 ≥ 6 处**是唯一系统性弱点 |
| 后端 · 接口与数据 | **B+** | 端点/鉴权/幂等大多规整；成本归属键 `label="agent"` 是**采错 key** 而非没采 |
| 前端 | **B** | 结构断言与变异装置**很强**（本仓最独特资产）；但恢复路径与实时路径**两处各写一遍**是漂移源 |
| 安全 | **B-** | SSRF/内网/出口脱敏/参数收窄成体系；**旧提交里的真实凭据未轮换**是唯一准出阻断项 |
| 生产可用性 | **C+** | 2 核 4G、无 GPU、6 容器 limit 合计 5.4G ⇒ **能跑、没余量**；语音输入(ASR)零真机验证 |
| 可维护性 | **B** | 文档/代码比异常高（docs/ 4.1M vs 3.1 万行代码）—— 是资产，也是**新的维护面** |

### 0.2 最重要的三件「好事」（对外可引用）

1. **运行时治理超出对照表**：六态状态机 + 三把**窄 CAS** + 跨进程租约 + 心跳对账 + 崩溃收敛
   （`task_store.py:239/283/370` · `runner.py:270-318/1015-1037` · `awaiter.py:189-193`）。
2. **工具层「永不抛」**：`_run_one_tool` 声明并实现业务异常不外溢，重试环带退避与抖动、sleep 前查暂停
   （`loop.py:1602` · `1719-1753`）。
3. **前端结构断言 + 变异装置**：1,375 条断言 / 759 条变异，**每条判据必须配一条能把它打红的变异**
   —— 这套装置在本仓多次抓出「判据写了但装置没接上」的假绿（见 §9.2）。

### 0.3 上线判断（🔴 与完成度**分开**跟踪）

路线图账本记 **26/27 = 96.3%**，但该文档自己写着「**`96.3%` ⛔ 不等于能上线**」
（`docs/archive/agent-platformization-roadmap.md:1139`）。本次核出**两组**阻断项 ——
**代码质量不是卡点，运维面才是**。

**第一组：交付状态（两条已消解）**

| # | 阻断项 | 本次实测状态 |
|---|---|---|
| 1 | 未推提交 / 本地 tag | ✅ **已消解**（未推仅 2 提交 `8cb325d8`/`f3cf1621` + tag `v0.175.0`，**推一下即可**，非技术风险） |
| 2 | `:8000` 未重启 | ⚠️ **纪律项**：无 `--reload`，凡 `.py` 改动必须由用户重启（判据 = 进程启动时刻 > 最新 `.py` mtime） |
| 3 | 🔴 **旧提交里的真实凭据未轮换** | 🔴 **仍未做**。`src/data/alert_channels.json` 已在 `a871d2a9` 停止跟踪，但 `75b7cb9a`/`211a6013` 证明**它仍在 git 历史里** ⇒ **撤销跟踪 ≠ 修好**，CI 闸**不扫历史** |

**第二组：运维阻断（本次新核出，🔴 此前未被单列）**

| # | 阻断项 | 为什么是阻断 |
|---|---|---|
| 4 | 🔴 **备份链路形同虚设** | 备份在 **octoever 容器内**跑 `which mysqldump`，而 `Dockerfile:31-50` **未装 mysql-client** ⇒ 打印「跳过 MySQL 库导出」并返回 False；且默认 `BACKUP_DIR=./backup` 解析到 `/app/backup`（**容器可写层**，`up -d` 即蒸发）⇒ **启用它只会给出「有备份」的假象**（§6.6） |
| 5 | 🔴 **2 核 4G 内存超配** | 6 容器 limit 合计 **5.38 GiB > 4G**；且 **reranker 在 `octoever.depends_on` 里**（要下 1.1GB 模型）⇒ 下载失败 = **整个平台起不来**（§6.1） |
| 6 | 🔴 **HTTPS 部署三键无闸门** | `FORWARDED_ALLOW_IPS`(默认空) / `MCP_ALLOWED_HOSTS`(默认只认 localhost) / `CORS_ORIGINS`(默认 localhost) —— 不配则**邀请链接是 http**、**外部工具全 421**（§6.2） |
| 7 | 🔴 **两把加密密钥不可事后补** | 留空时回退 `jwt_secret` 派生；**回退派生与独立键是两把钥匙** ⇒ 事后补 ⇒ **SMTP 密码静默变空、正文显示 `oc1:...`**（§6.2） |
| 8 | 🔴 **真实语音零验证** | `docs/archive/agent-voice-input-probe-record.md` ⇒ 语音输入**不足以上线** |

> ⇒ **准出条件 = 轮换那批凭据（#3）**，它**不因推送与否而改变**（凭据早已在远端，属历史遗留）。
> ⇒ 但**真正的交付卡点是 #4~#7**：它们与 agent 的业务逻辑无关，**却是灾难时唯一兜底的东西**。
> ⚠️ 其中 **#4 最危险**：它不表现为「缺功能」，而表现为「你以为有备份」。

### 0.4 最该先做的五件事

| # | 事项 | 落点 | 代价 |
|---|---|---|---|
| 1 | 🔴 **修备份链路**：镜像装 `default-mysql-client` 或改宿主侧 dump + `BACKUP_DIR` 指向挂载卷 + **一次恢复演练** | `Dockerfile:31-50` · `config.py:780` · `scripts/backup.py` | 小~中 · **最高优先** |
| 2 | 🔴 **轮换历史凭据** | 运维动作，**无代码** | 小 · **准出条件** |
| 3 | 🔴 **2 核 4G 收口**：默认关 `asr` + 加 swap + 把 `reranker` 移出 `depends_on` | `docker-compose.yml:47-55/102/153/181` | 小 |
| 4 | **外部工具整批静默丢弃**改可见 | `tools.py:3091-3093` + `loader.py:1110-1112` | 小（两处 `except` 各加一次 emit） |
| 5 | **成本归属改键**（`task_id` 恒为字面量 `"agent"`） | `loop.py:176` → `cost/store.py:1668/1716` | 小（3 处，须保留 `or "agent"` 兜底） |

> 紧随其后的两条（同样便宜）：**checkpoint 失败给信号**（`loop.py:2935-2937`）·
> **`run_agent` 拆函数**（`loop.py:3238`，先原地提纯、⛔ 不改行为）。完整清单见 §7。

---

## 1 评测范围、方法与口径

### 1.1 范围

| 层 | 纳入 | 主体文件 · 行数 |
|---|---|---|
| 运行时 | 主循环 · 预算 · 终止 · 工具执行 · 挂起 | `agent/loop.py` **4149** · `runner.py` 1115 · `task_store.py` 1304 · `tools.py` 3210 · `events.py` 128 · `control.py` 328 · `awaiter.py` 304 |
| 接入 | 内置工具 · MCP 客户端/服务端 · 外部能力包 | `agent/registry.py` · `mcp/` 955 · `mcp_ext/` **5010** · `loader.py` |
| 接口与数据 | 用户端点 · 管理端点 · 模型 · 存储 | `api/routes_agent.py` **2620** · `admin/agent_routes.py` · `models/agent.py` · `conversation_store.py` |
| 能力面 | 记忆 · 附件 · 技能 · 方案 · 流程 · 评估 | `agent/memory_*` · `agent/attachments.py` · `agent/skills/*` · `evaluation.py` |
| 前端 | 29 源文件（**14,698 行**）+ 21 份结构检查 | 见 §1.3 |
| 部署 | compose · Dockerfile · run.sh · `.env.example` · retention · backup | 见 §6 |

**不含**：NL2SQL / 提取 / 采集三模块（仅在**依赖关系**处提及）；数据库/Redis/Chroma 自身。
**⛔ 本报告只读**：未改任何 `.py` / `.vue` / CSS，未跑 pytest / 变异 / build。

### 1.2 方法与证据分级

| 级别 | 含义 | 本报告用法 |
|---|---|---|
| 【实测】 | 本次**读到实现** | 直接下结论，带 `文件:行号` |
| 【复现】 | 本次**跑了命令**（行数/计数/`git` 实测） | 数值结论 |
| 【推断】 | 合理但无直证 | 必写明依据，且**不单独作为建议前提** |
| 📌 未验 | **本次没验**（观感/端到端/真机） | 如实登记，**⛔ 不写成已验** |

本次共并行 5 路只读核查（运行时 / 接口与数据 / 前端 / 安全 / 生产运维），
各自独立读代码、独立给锚点；本报告在**合并时逐条复核了会写进结论的头条数字**（见 §1.3 的「复现」列）。

### 1.3 度量口径（一张表；**判据 = 当场实测**）

| 度量 | 值 | 命令口径 |
|---|---|---|
| 后端 `.py` | **299 文件 / 104,903 行** | `find src/octoever -name '*.py' \| wc -l` / `… \| xargs cat \| wc -l` |
| 其中 `agent/` | 24 文件 / **16,706 行** | `cat src/octoever/agent/*.py \| wc -l` |
| MCP 两侧 | `mcp/` 955 · `mcp_ext/` **5,010** | 同上 |
| 单文件冠军 | `agent/loop.py` **4149**（`run_agent` 占 **911**） | `wc -l` · `grep -n '^async def run_agent'`=`:3238` |
| 前端 `src` | 29 文件 / **14,698 行** | `find frontend-agent/src -type f` |
| 前端大屏 Top3 | ExtView 2733 · ChatView 2074 · AgentConfigPanel 1282 | 逐文件 `wc -l` |
| `agent.css` | **3,417 行**（app.css 1356 · extraction.css 1267） | `wc -l src/octoever/static/css/*.css` |
| 前端产物 | `agent-dist/js/index.BeccmEUF.js` = 409,395 字节 | 未 gzip |
| pytest | **283** 测试文件 / **4,860** 个 `def test_` | `grep -rE "^\s*def test_" tests --include='*.py' \| wc -l` |
| 前端结构检查 | **21** 份 / **1,375** 断言 / **759** 变异（+3 份人工探针 17 条另算） | `checks/README.md:8` · 逐份 `mutate.js --list` 相加 |
| 设计文档 | `docs/agent-*.md` **34** 份，`docs/` 合计 **4.1M** | 见 §10 附录 |
| 提交史 | `main` **1,393** 提交（2026-06-25 → 2026-10-10） | `git log --oneline --no-merges main \| wc -l` |

> ⚠️ **pytest「4,860」≠「全量通过数」**：上一次记录在案的全量执行是 **4687 passed / 0 failed**，
> 但**本次未复跑**（本仓纪律：全量 pytest 需先申请、一批一次）。⇒ 本报告**不据此断言当前全绿**。
> 🔴 另有 **5 条 `test_agent_css_scale.py` 判据在 `HEAD` 上就是红的**（越界值在 `agent.css:264`/`:3120`，
> 与本报告无关、与近期改动无关）：`ci.yml:59` 会跑 pytest ⇒ **这条红一直在 CI 上**（详见 §9.3）。

### 1.4 模块年龄（本报告最需要被记住的一条）

| 事实 | 值 | 来源 |
|---|---|---|
| 仓库起点 | 2026-06-25（`4207073d`） | `git log --reverse` |
| **智能调度首次提交** | **2026-09-23**（`a40b014f`「第 4 个模块」，v0.112.0） | `git log --reverse -- src/octoever/agent` |
| 最近一次实质改动 | 2026-10-07（`db012fcc`） | 同上 |
| 触及 agent 相关路径的提交 | **75** | `-- src/octoever/agent frontend-agent/src api/routes_agent.py admin/agent_routes.py` |

⇒ **这个模块只有 ~2.5 周**，却占全仓后端代码的 **16%**（16,706 / 104,903）与前端代码的 **100%**（`frontend-agent/` 专属于它）。
⇒ 评级时必须区分「**设计不成熟**」与「**运行时间不足**」：本模块的问题**绝大多数属于后者**
（缺真实流量、缺真机验证、缺长周期数据），这与「代码写错了」是**两种不同的债**。

---

## 2 技术模块与架构

### 2.1 分层（今天真实的样子）

```
① 接入层  Access    MCP(stdio/http) · 内置 17 工具 · 能力包准入闸门 · 探针
        │           registry.ToolSpec 是唯一接缝（装配期 pre_check / post_process）
② 封装层  Skill     能力包 = 单工具 1:1 的策略外壳；「方案」`scenario` = 指令 + 工具引用
        │           上传技能 = zip 形态、版本闸、配额
③ 运行层  Loop      run_agent（911 行单体）· 六态状态机 · 三把 CAS · 租约 · HITL · 挂起唤醒
        │           预算：15 轮 / 750s / 单工具 12000 字 / 上下文 3 轮 / 入参上界 48000
④ 观测层  Feed      10 个 stage（CONTRACT_VERSION=4）· SSE · agent_turns · 成本 · 审计 · 告警
⑤ 消费面            ChatView · TracePanel · 外部工具屏 · 文件屏 · 任务屏 · 评估屏 · 配置面板
```

**依赖方向是干净的**：依赖 `agent/` 的模块共 **12 个**（`admin/{agent,agent_skill,mcp_ext}_routes.py` ·
`alerts/task_notice.py` · `api/routes_agent.py` · `background.py` · `main.py` · `mcp_ext/{guard,loader}.py` ·
`models/utilities.py` · `utils/tenant_store.py`），**反向 0**。
⇒ agent 不是「塞进主应用的一段代码」，而是**有边界的一层**。

### 2.2 四条能力主线（**别串线做**）

| 主线 | 今天 | 中途 | 终局 |
|---|---|---|---|
| **A 能力封装** | 内置 17 + 能力包（1 服务:1 工具） | 能力包（单工具策略）→ 方案 v1（指令 + 工具集） | 流程编排 → 场景市场 |
| **B 运行骨架** | 固定循环（15 轮 / 750s） | 预算可配 → 轮级可观测 | 运行期钩子 → 子 agent |
| **C 观测闭环** | SSE + 4 张表 | 事件契约 → 成本/指标归属 | 告警驱动 → 效果评估 → 回流 |
| **D 数据面** | 长期记忆 + 会话附件（同形态、四处刻意偏离） | 检索面扩大 | 大资料/PDF 承载 |

两条**硬依赖**（架构上的，不是排期偏好）：
- **A 的终点依赖 B**：没有运行期扩展点，「流程」驱动不起来。
- **C 是 A 的输入**：没有轮级观测与成本归属，就无法评估「这条能力到底好不好用」⇒ **观测先行是数据前提**。

### 2.3 规模热点（= 未来的回归面）

| 文件/函数 | 行数 | 性质 |
|---|---|---|
| `agent/loop.py::run_agent` | **911** | 🔴 巨石：控制检查 + 预算 + 模型流 + 工具执行 + 成本 + 快照 + 流程 + await 全在一个函数体 |
| `agent/loop.py::_note_awaited` | 203 | 次级巨石 |
| `agent/loop.py::_run_one_tool` | 192 | 工具执行的唯一入口（含重试/熔断） |
| `agent/loop.py::_prepare_resume` | 144 | 恢复路径（**与实时路径不是同一段代码**，见 §4.3） |
| `agent/loop.py::_apply_policy_deny` | 111 | 政策降级 |
| `agent/loop.py::_note_round_usage` | 111 | 轮级用量 |
| 前端 `ExtView.vue` | **2733** | 最大单屏（外部工具管理） |
| 前端 `ChatView.vue` | 2074 | 主对话屏（SSE 消费 + 恢复 + 折叠 + 滚动） |

### 2.4 装配与准入（工具怎么进到模型手里）

装配走 `build_tools`（`tools.py:2959-3053`），**两道过滤**：

1. **模块门** `feats.get(name, True)` —— **缺键 = 开**（`tools.py:2959`）；
2. **逐项开关** `_tools_off` —— 读失败 ⇒ `frozenset()` = **全开**（`loop.py:3069-3071`）。

🔴 **外部工具刻意绕过这两道**（D24 设计，`tools.py` 注释）—— 因为它属于另一套治理（能力包准入）。
⚠️ 这意味着「关掉某个模块」**不会**关掉该模块经外部能力包暴露的工具，评审时须知道这条边界。

**空工具集不静默**：`empty_toolset_reason` 会回原因（`tools.py:3121`）；`loader.py:1106-1107` 单包失败只跳该包。
⇒ 这一面**做到了「为空必须给原因」**，是模块的正面样板。

---

## 3 后端

### 3.1 执行引擎 · 主循环

- 【实测】主循环**手写**，非 `AgentExecutor`：`run_agent` **911 行**（`loop.py:3238-4148`），
  迭代体 `for i in range(start_iter, max_iters)` 在 `loop.py:3712`。
- 【实测】**单轮时序**（含行号）：

| 步 | 动作 | 锚点 |
|---|---|---|
| K0 | 控制检查（暂停/终止意图） | `loop.py:3715` |
| — | 上下文预算裁切 | `loop.py:3729` |
| — | 缓冲区/状态复位 | `loop.py:3731-3749` |
| — | `round_start` 事件 | `loop.py:3753` |
| — | 模型流式调用 `_stream_round` | `loop.py:3760`（定义 `:875`） |
| — | `round_end`（带 usage） | `loop.py:3761-3762` |
| — | 用量结算 / 自校准 / 记账 | `loop.py:3785-3798` |
| — | 无工具 ⇒ 退化完成路径 | `loop.py:3835-3853` |
| — | 追加 AIMessage + 登记 pending 行 | `loop.py:3858-3874` |
| K1 | 审批门 | `loop.py:3878` / `3889` |
| — | 竞态检查 → 工具执行 | `loop.py:3892` / `3898` |
| — | 行状态推进 | `loop.py:3903-3908` |
| — | 轨迹落库 + ToolMessage | `loop.py:3920` / `3921-3926` |
| K3 | 轮末检查 / 禁用提示 / 流程驱动 / await 挂起 | `loop.py:3928` / `3940-3962` |

- 【实测】**预算默认值**（`config.py`）：轮数上限 `agent_max_iters=15`（`:201`，租户级 0~30）·
  总超时 `agent_total_timeout=750.0`（`:302`，租户级 30~1200）· 单工具输出上限 `agent_tool_output_max=12000`
  （`:303`）· 上下文轮 `agent_context_turns=3`（`:307`）· 上下文入参上界 `agent_context_input_max=48000`（`:330`，**0 ≠ 关**）。
- 【实测】**终止分支 9 条**，主循环内 4 条落点（本次逐条重定位，⛔ 下面这些行号是当场实测的）：
  ① 轮数耗尽（`unfinished` = 「已达到最大工具调用轮次」）`loop.py:3963-3967` ·
  ② 整体超时 `except TimeoutError` `:3968-3980`（🔴 注释明示**不抛 500**，交出部分答案 + 照常发 `done`） ·
  ③ 控制类异常 `except control._Paused` `:3981-4064`（**按 kind 分派** CONTROL_STOP / POLICY_ABORT / APPROVAL / AWAIT / else 暂停）·
  ④ 正常无工具完成 `:3835-3853`；
  另有 ⑤ **模型调用失败** `loop.py:3823-3824`（warning + `unfinished`） ·
  ⑥ 人工审批不可用 `ApprovalUnavailable`（类定义 `loop.py:2050`）· ⑦ 挂起 `waiting_event` ·
  ⑧ 进程取消 `runner.py:234`（全文件唯一 `task.cancel()` 在 `:1111`） ·
  ⑨ 快照损坏 `SnapshotCorrupt`（类定义 `loop.py:2037`，在 `_prepare_resume` 内抛 `:2092`/`:2098`/`:2106`/`:2108`/`:2115`/`:2145`）。
- 【实测】`_Paused` 这条分支的注释里写死了一处**必须的守卫**：补记被中断那一轮时必须判
  `state["cur"] == iters - 1`，否则会把**上一轮**的话安到这一轮头上（`loop.py:3979+` 与超时那条同源）。
  ⇒ 这类「错轮 + upsert 按 `iter` 去重拦不住」的坑，本模块是**靠注释与守卫**而不是靠类型系统防的。
- 【实测】租户覆盖经 `_effective_budget`（`loop.py:3207`）合并平台默认，**fail-open 回落**平台设置（`:3225+`）。
- 🔴 **耦合的准确形状**（这是 §2.3 那条巨石的可操作判据）：
  - 改「**一次工具执行**」⇒ 要动 `_run_one_tool`(192 行) + 重试/熔断 helper(`971-1060`) + `_truncate`(`1784`) + `registry.ToolSpec`；
  - 改「**预算**」⇒ 要动 `config.py` 多处 + `_effective_budget`(`3207`) + `_apply_context_budget`(`3729`)。
  ⇒ 即：**任何横切关注点都要碰两个以上文件，其中一个必是 `loop.py`。**

### 3.2 错误处理与容错

**正面的两条（本模块最扎实的设计）**

- 【实测】**工具层「永不抛」**：`_run_one_tool` docstring 明确声明（`loop.py:1602`），
  实现捕获后降级为**工具结果文本**；192 行主体内含重试环（`1719-1753`），
  退避 `_RETRY_BACKOFF_S=0.5` ± 0.25 抖动，且 **sleep 前查 G3 暂停**（`loop.py:1748`）—— 细节到位。
- 【实测】**熔断按 run 隔离**：`_ToolBreaker` 每 run 一个实例（`__slots__`，防跨租户泄漏，`loop.py:971`）；
  重试准入需 `spec.replayable ∧ transient`（`loop.py:1011`）；达 `agent_tool_trip_after=3` 跳闸（`:1027`）；
  面朝下阈值 `agent_face_trip_after=2`（`config.py:465`）。

**🔴 静默失败清单（本报告最需要被工程化处理的一条）**

| # | 静默点 | 锚点 | 后果（用户可见表现） |
|---|---|---|---|
| 1 | **外部工具整批装配失败** ⇒ `warning` + `return []` | `tools.py:3091-3093` · `loader.py:1110-1112`（单包失败只跳该包，在 `loader.py:1106-1108`） | 模型这轮**一个外部工具都没有**，界面**无任何报错** ⇒ 用户以为「模型不会用」。⚠️ **fail-open 方向是有意的**（docstring：「绝不致命」「绝不因为外部工具让整轮 agent 失败」）⇒ **问题不在方向，在于没有任何一条路把这件事说到用户面前**（同文件的 `empty_toolset_reason`（`tools.py:3122`）正是为此设计，但这条路径**到不了它**：内置工具还在，工具集不空） |
| 2 | **checkpoint 落库失败** ⇒ `warning` | `loop.py:2935-2937` | 暂停任务**存档丢失、永久不可恢复**（恢复端点会 409），只在用户点「继续」时才暴露。⚠️ **是有意的取舍**（docstring 明写「这比『暂停失败、任务继续跑』更接近用户的意图」）⇒ 问题不在取舍，在**用户当场拿不到信号** |
| 3 | `bump_policy_hit` 失败 ⇒ **hits=0** | `loop.py:3015-3018` | 政策命中计数**归零**（是失真，不是「少一次」） |
| 4 | `_await_ref_of` 读失败 ⇒ `warning` | `loop.py:3146` | 挂起引用读不到，行为退化但无信号 |
| 5 | `_round_usage` 异常 ⇒ 无成本的 entry | `loop.py:1887-1888` | 成本明细**缺一条**，聚合数静默偏小 |
| 6 | **长期记忆缺表 ⇒ 整条功能静默归零** | `models/base.py:250-262`（自陈「全仓最静默的一档」） | 注入与抽取都 fail-quiet，界面与日志无异样 |
| 7 | **成本表缺列 ⇒ 成本模块整体停摆** | `models/base.py:280-296` | `run_cost_patrol` 只留一条 warning ⇒ 预算告警与 `limit_action=block` **永久静默停摆** |
| 8 | **ChromaDB 掉线而 `/api/v1/health` 仍 200** | `api/routes_query.py:164-166` | 仅当 DB 也挂才 503；RAG 与**长期记忆召回**已坏，而编排层认为健康 |

**有意的 fail-open / fail-closed（⛔ 勿按缺陷改）**

| 行为 | 方向 | 锚点 | 理由（代码内已注明） |
|---|---|---|---|
| 检查器异常 ⇒ 放行 | fail-open | `loop.py:1093-1095` | 注释明示为设计 |
| `_tools_off` 读失败 ⇒ 全开 | fail-open | `loop.py:3069-3071` | 缺键=开（同族） |
| `control.check_control` 读失败 ⇒ `""` | fail-open | `control.py:228-230` | 不因存储抖动误停 |
| 恢复路径遇损坏步骤 ⇒ 不恢复 | fail-closed | `loop.py:2158-2299` | 宁可停在暂停态 |
| await 查不到角色 ⇒ `viewer` | fail-closed | `awaiter.py:154-156` | 最小权限 |
| `escalate` 缺 store/row ⇒ 降级 `deny` | fail-closed | `loop.py:3052-3056` | **是设计，⛔ 不是缺口** |

### 3.3 状态一致性与并发（🔵 本模块**超出**同规模平台的一面）

- 【实测】**六态状态机 + 三把窄 CAS**：
  - `claim_resume`：`status='paused'`（`task_store.py:239`）
  - `claim_after_decision`：`status='running' ∧ owner_instance=''`（`task_store.py:283`）
  - `claim_awaited`：`status='waiting_event'`（**无 owner 条件**，`task_store.py:370`）
  - `finish` 亦 CAS owner：`rowcount==0` ⇒ **响亮 warning + 丢弃陈旧写**（`task_store.py:554-596`）—— 这条写法值得推广。
- 【实测】**多副本租约 = MySQL `GET_LOCK` 顾问锁**：`runner._Lease`（`timeout=0` 非阻塞、释放幂等，`runner.py:270-318`）；
  心跳列 `touch_heartbeat`（无 CAS，`task_store.py:598`）；启动对账 `reconcile_on_startup` 谓词 = **租约空 OR 心跳陈旧**（刻意 OR，`runner.py:1015-1037`）。
- 【实测】**崩溃收敛**：`awaiter.sweep_awaited` 靠 CAS 幂等、**刻意不加分布式锁**（`awaiter.py:189-193`）；
  **未知事件种类绝不猜**、只记 warning 等 deadline（`awaiter.py:123-131`）。
- 【实测】**已知竞态窗口**：`mark_hit` 契约 = 取消与标记之间**不得 await**（`control.py:164`）；
  `_race_tool_call` 在取消前 `mark_hit`（`loop.py:2809`）。
- 【实测】**刻意无进程内加速通道**（`asyncio.Event` / 内存标志全无）—— 由 `control.py:5-11` 与
  `agent/__init__.py` 的 **AST 硬闸**钉住（`awaiter.py:8` 引用）⇒ **多副本正确性不是靠自律，是靠装置**。
- ⚠️ 【实测】`claim_awaited` 无 owner 条件 ⇒ 多副本下由**行状态 CAS 兜底**（语义不如另两道显式）。见 §7 P2。

---

### 3.4 接口与鉴权矩阵

**门禁构成（实测）**

| 层 | 机制 | 锚点 | 备注 |
|---|---|---|---|
| 模块门 | `_GATE = [Depends(require_module("agent"))]` | `api/routes_agent.py:178` | ⚠️ 其 docstring 自述「只是给人看的错误信息，**不是安全边界**」（`utils/module_gate.py:37`） |
| 身份 | `_current_user`：`username` 空 ⇒ **400 fail-closed** | `routes_agent.py:195-208` | 绝不回落空串（防 A/B 共用一条线程） |
| 公开前缀 | `_PUBLIC_PREFIXES`（含 `/agent-dist/`）+ `_PUBLIC_EXACT`（含 `/agent`） | `middleware/tenant.py:43-53` / `:55-68` | 🔴 **只放行页面外壳与静态资源**，`/api/v1/agent/*` **不在其中** ⇒ 无匿名业务洞 |
| 角色 | `PUT /config` 需 admin（`:667`）· `PUT /prompt`（`:1168`）· `prompt/rollback`（`:1229`）· **`await-stop` 另需 editor**（`_require_role:2492`） | — | 全模块**唯一**有角色门的业务端点就是 `await-stop` |
| 超管 | `admin/agent_routes.py` 全部（`/agent/stats` 门在 `:70`；eval `:197-489` 的 `_eval_tenant:127-130`） | — | 外部工具配置（`admin/mcp_ext_routes.py`）**全部超管** |
| 跨作用域 | 一律 **404 非 403**（不暴露存在性） | `_require_task:2067-2071` · `POST /run` 的 `conversation_id` 用 `store.owns` 判 404（`:1305-1309`） | ✅ 正确做法 |

> ⚠️ **由矩阵得出的一条重要事实**：agent 的读/写/任务/附件/决策端点（`/run` `:1271` · `/conversation` `:1392` ·
> `/attachments` 全套 `:1569/1713/1849/1903` · `/asr` `:1651` · `/tasks` `:2119/2135/2173` ·
> `pause/stop/viewed` `:2247/2260/2271` · `resume/skip-wait` `:2358/2390` · `decisions approve/reject` `:2597/2611`）
> **只挂 `_GATE`，无角色门** ⇒ **同租户任意登录用户（含 `viewer`）皆可用**。
> 真正的越权防线是各 store 的 `(tenant_id, username)` 作用域，**不是**模块门 —— 这是**有意设计**，
> 但评审时必须知道：**「模块门」不是权限**。

**SSE 契约（实测）**

| 事实 | 锚点 |
|---|---|
| 契约版本 `CONTRACT_VERSION = 4`，`stamp()` **唯一调用点**在序列化那一行（所有帧**含 error** 必经） | `agent/events.py:45/119-128` · `routes_agent.py:1375` |
| stage 全集 10 个 | `agent/events.py:67-78` |
| 载荷键声明 `PAYLOAD_KEYS` 是**全集非必填集**（可少发、不可多发）；`round_start` 的 `omitted` 与 `step/steps` **方向相反** | `agent/events.py:83-116` |
| **终止唯一真值** = `runner.TERMINAL_STAGES`（`events.py:24-25` 明写不另立），恰好一终止由 `_emit_terminal` 统一发；排干循环读到终止即 `break` | `agent/runner.py:102/837-948` · `routes_agent.py:1376-1377` |
| **挂起走 `paused` 不发 `done`** | `agent/runner.py:848-852` |

### 3.5 数据模型、索引与持久化

**表与索引（实测）**：`agent_conversations(62)` · `agent_turns(91)` · `agent_tasks(278)` · `agent_task_checkpoints(394)` ·
`agent_task_decisions(470)` · `agent_policy_hits(554)`（`models/agent.py`）；`agent_memories`（`models/agent_memory.py`）；
`agent_attachments`（`models/agent_attachment.py:63`）；eval 五表 + `agent_config_changes`（`models/agent_eval.py`）；
`agent_prompt_history`（`models/nl2sql.py`）。

| 表 | 索引 | 备注 |
|---|---|---|
| `agent_turns` | `ix_agent_turns_conv_seq(conversation_id, seq)` + tenant_id/conversation_id 单列 | 🔴 **`created_at` 无索引** |
| `agent_tasks` | `ix_agent_tasks_owner_status(tenant_id, username, status)` | ✅ 与 `running_tasks()`/`awaited_tasks()` 的过滤列匹配 |
| checkpoints / decisions / policy_hits | 唯一索引 `(task_id)` / `(task_id,status)` / `(task_id,code)` | ✅ |
| attachments | `(tenant_id,conversation_id)` · `(tenant_id,username)` | ✅ |
| memories | `(tenant_id,username)` · `(tenant_id,username,content_hash)` | ✅ |

🔴 **【推断-性能，缺陷】`agent_turns.created_at` 无索引却被两处高频扫**：
`stats.overview` 按 `created_at >= cutoff` 过滤并 `order_by(created_at desc).limit`（`agent/stats.py:193-200`）；
`retention._purge_terminal` 按 `created_at < cutoff` 删（`agent/retention.py:209-212`）。
⇒ **全表扫随数据量线性恶化**。⚠️ 同类：`agent_conversations.updated_at` 无索引，却被 `list_threads` 排序与 retention 按它过滤（`retention.py:216-222`）。

**持久化截断位（实测，即「回溯能到多细」的边界）**：
工具入参截 160（`loop.py:1800`）· 轮次正文 `_ROUND_TEXT_MAX=200`（`:1820`）· 工具结果截 120（`:1823`）·
会话标题 `question[:40]`（`conversation_store.py:211`）· 恢复答案按 `agent_context_answer_max`（`:611/622`）·
附件预览 `PREVIEW_MAX_CHARS=200_000`（`attachments.py:156`）。

**成本与用量（实测）**：
- 在线记账出口 = `CostTrackingLLM.astream` → `record_llm_usage`（`cost/store.py:1394-1398`）；
  🔴 **`task_id` 直接等于 `label`**（`:1668/1716`）⇒ 在线 agent 记账的 `task_id = label = "agent"` ⇒ **无法按任务对账**。
  ⚠️ **此缺口已明文登记**在 `models/agent_eval.py:188-190`（「cost/store.py 把 label 直接当 task_id」）⇒ **是已知缺口，不是新发现**。
- ✅ **每轮用量确实持久化**：并入 `agent_turns.rounds` JSON（`loop.py:1926-1943`）；
  跨轮合计见 `loop.py:3373-3386`，并**明写**「`rounds[].cost` 之和不等于任务总花销」—— **口径诚实**。

**审计覆盖（实测）**：
- ✅ **已审计**：提问/恢复（`runner.py:873`）· 改配置（`routes_agent.py:1031`）· 改/回滚提示词（`:1204/1261`）·
  删会话（`:1534`）· 清空长期记忆（`:2037`）· `agent.retention`（`retention.py:341`）。
- 🔴 **未审计**：**全部任务控制**（`pause/stop/resume/skip-wait/await-stop`，`:2247-2458`）·
  🔴 **人工确认 `approve`/`reject`**（`:2597/2611`）· 附件全套（`:1569/1765/1826/1947/1967`）·
  会话改名 PATCH（`:1479`）· ASR（`:1651`）· eval run/stop。
  ⇒ **其中 `approve`/`reject` 是「授权一次写操作的人点头」动作，却不留审计行** —— 这是本次审计覆盖面上最该补的一格。
  ⚠️ 附件删除**有意不审计**（源码注释自认 `:1952`，参照「知识库删文档也无审计」）；会话改名同理（只记删除）。
- ✅ 失败通知旁路**不炸主流程**：`_send` 吞投递异常（`alerts/task_notice.py:575`）、写收件箱失败 try/except（`:497`）；
  两道本地闸 `_worth_telling`（`:204`）与 `_stale`（`:172`，在场则**两通道都不出**）；
  无个人渠道时**不回落平台串**，只留一条 `status='failed'` 历史行（`:61-64`）。

**接口健壮性（实测）**：Pydantic 校验（`api/schemas.py:36-215`：`question` 1..2000 · `max_rows` 1..5000 · `kb_ids` ≤5 ·
`title` 1..200 · `system_prompt` 1..20000 · `version_id` ≤64）· 错误码分层（跨作用域 404 / 终态 409 / 受理 202 `:2240-2243` /
控制写失败 503 `:2239`）· 任务控制走 DB `control_req` + CAS（**多副本安全**）。
🔴 **无幂等键**：`POST /run`（懒建会话）与 `POST /conversation`（建行）重复请求会**产生重复行**；附件上传同理。
⚠️ `GET /tasks` `MAX_LIST_TASKS=100` **无分页参数**（`:2127`）；`MAX_LIST_CONVERSATIONS=100`（`conversation_store.py:45`）·
`MAX_RESTORE_TURNS=200`（`:41`）· 附件 `MAX_FILE_BYTES=20MB` / `MAX_BATCH_FILES=10`（`attachments.py:139/145`）。

---

## 4 前端

### 4.1 规模与职责密度

| 文件 | 行数 | 职责数 | 判据 |
|---|---|---|---|
| `ExtView.vue` | **2733** | **≥ 8 项** | 平台总开关+内网白名单(2563) · 服务卡拖拽排序(1887/1933) · 整份写回(2710) · 单卡写回(2666) · 平台写回(2647) · 探针(2470) · 凭据行编辑 · 工具清单 · 能力包 CRUD(2056-2133) · 服务级导出导入(2151/2196) · 三处浮层 |
| `ChatView.vue` | **2074** | SSE 消费 + 恢复 + 折叠 + 滚动 + 附件条 | — |
| `stores/app.js` | **1599** | 全局 store（含 `_cfgTimer`/`_mcpBaseline` 等闭包态） | — |
| `AgentConfigPanel.vue` | 1282 | 左栏六组配置 | — |

🔴 **最大文件 = 最大职责密度**，这不是巧合：`ExtView` 的 8 项职责里，
「服务级导出/导入」与「能力包 CRUD」**没有跨节共享状态** ⇒ 是**可低成本拆出**的两块（见 §7 P1-4）。

### 4.2 状态管理：多处各存一份（漂移点）

【实测】同一份状态确实存在多份，且**大多没有闸门**：

| 状态 | 位置 A | 位置 B | 现状 |
|---|---|---|---|
| 配置真值 | `ExtView.vue` 的**局部** `cfg` | store 的 `agentCfg` | 两屏都能改配置 |
| 预算草稿 | `AgentConfigPanel` 的 `turnsDraft/itersDraft/timeoutDraft/inputMaxDraft` | store `agentCfg` | 有「数字没变一个字节都不发」护栏 |
| 基线 | `ExtView` 每卡 `_baseline/_baseCards`(2006/2016) | `srvSig/platSig/docSig`(1977-2002) | ✅ **docSig 由 srvSig/platSig 拼出**（单来源，正例） |
| 桶标签 | `AgentStatsView.vue:234` 的 `BUCKET_LABELS` | `EvalView.vue:464` **各写一份** | 🔴 都映射后端 `agent/stats.py::_REASON_BUCKETS`，**无闸门** |
| 枚举镜像 | `ExtView.vue:2513` 的 `SE` · `ExtSkillForm.vue:508` 的 `MASK_MODES` · `ToolsView.vue:446` 的 `EXT_PREFIX='mcp__'` | 各自的后端枚举 | 注释承认是**镜像**（非派生） |

✅ **正例也要记住**：`lib/md.js`（渲染防注入）· `lib/format.js::sizeText` · `lib/filetype.js::attIcon` ·
`lib/duration.js::secs` · `lib/useColumnResize.js` · `lib/arm.js` **都只留一份**，并写了「各写一份必然漂移」的理由；
`TaskCard.vue` 同时被对话气泡与 `TasksView` 复用（单实现）。

### 4.3 🔴 SSE 消费：恢复路径与实时路径「两处各写一遍」

**这是前端维度最值钱的发现，也是本报告里最容易被低估的一条。**

事件分派本身是**表驱动**的（`HANDLERS` 对象，`ChatView.vue:1587`；入口 `handleEvent` `:1738`）—— 方向是对的。
但**同一份元数据有两个生产者**：REST 恢复路径（`restore()`）与实时 `done` 帧。本次逐条核对：

| 字段 | 恢复路径 | 实时路径 | 失配后果 |
|---|---|---|---|
| `attempts`（重试次数） | `ChatView.vue:1517` | `:1653` | 历史里的「重试 N 次」与实际不符。🔴 该处注释明写「⛔ **不要用默认值 1 兜底**」——因为 `undefined > 1` 为 false 恰好表示"不显示"，而兜底成 1 会把**未知**说成"确实只试了一次"（两者排障时意思相反） |
| `rounds`（轮级元数据） | `:1544` | `:1710` | 回放的轮内叙述与当时不同 |
| `step`（第 N/M 步） | 读 `meta.rounds`（`:1546-1547`） | 只从实时帧来（`:1636-1637`） | **方向刻意相反**（批 ⑦ 的设计），两个来源 |

🔴 **现状的风险形状**：代码里**已经写了契约**（`ChatView.vue:1515-1516`：「这两处必须同改」；
`lib/agent-events.js:124`：`IGNORED` 已是空对象 ⇒ 那一行「今天永远不会命中」）。
⇒ 即：**不是没意识到，而是只靠注释守着**。这类「注释即契约」在本仓有一串同族
（`EXT_PREFIX` / `MASK_MODES` / `SE` / 两份 `BUCKET_LABELS` / 门户 `index.html:4` 的主题脚本 ↔ `agent-index`）。
**建议**（最小改动）：把这三项抽成 `mergeMeta(t, m)`，`restore` 与 `done` 共调（落点紧邻 `ChatView.vue:1501`）。

另有一条**结构缺口**（非运行期错误）：`HANDLED`（`lib/agent-events.js:53`）与 `IGNORED`（`:90`，**已空**）
合起来定义「每个 stage 只有两种去处」。`IGNORED` 空掉之后，
**「忘了写 handler」与「有意不消费」在行为上都是"什么都不做"** ⇒ 只能靠 `HANDLED` 覆盖满来兜。

### 4.4 错误处理与用户反馈

- 【实测】**`api()` 自己一字不弹**（`stores/app.js:397`，只把 `detail` 提成 message）—— 弹窗归**调用点**，
  该纪律在 `SkillUploadView.vue:475` 与 `ExtSkillForm.vue:502` 有明文。✅ 这条纪律在本模块**执行得很好**。
- 【实测】**三态纪律普遍落地**（防「未读到」渲成「空」）：`ExtView.vue:893`（`s.skills===null` 只解释不渲染）·
  `FilesView.vue:415`（`ok=false` ≠ 空）· `SkillUploadView.vue:161-176` · `ToolsView` 的 `toolsFailed`。
  正例：`SkillUploadView.vue:505`（403 时**清空旧清单**再报错）。
- 【实测】成功**也**可能刻意静默：`ExtView` `moveServer` 成功后 `save(arr, '')`（`:1954`，空串 = 一声不吭，用户拍板）。
- 🔴 **失败被显示成「空/旧」——本仓最贵的一类谎**：

| 位置 | 行为 | 用户读到的 |
|---|---|---|
| `AgentStatsView.vue:300-305` | 有数据时 `load()` **失败不清屏** | 旧数字留在屏上，**像当前值**，无失败提示 |
| `ExtView.vue:2636-2642` | `_reloadOne` 失败**不回滚** | 保存成功但凭据掩码/探针胶囊停在旧值（注释承认「下一次 load 自然归位」） |
| `App.vue:131` | 那条 Header 两态灯 = 自动保存失败的**唯一**反馈 | 🔴 且**零判据** ⇒ **删了全绿** |

### 4.5 性能与容量（前端侧）

- 【实测】`TracePanel.vue:316` 默认**只渲最后一轮**，且**刻意用 `v-if` 不用 `v-show`**（30 轮 = 30 棵 DOM 子树）；
  导出仍导全部 —— 取舍明确。
- 【实测】`TaskCard` trace **懒加载**（`@toggle` + `opened`，`:409`）；`TasksView` 轮询用**自续 `setTimeout` 非 `setInterval`**（`:83`，`POLL_MS=2500`），带 `visibilityState==='visible'` 守卫（`:96`），且只对 `waiting_human` 行拉详情（`:68`）。✅ 这三点是**教科书式**的。
- 【实测】长列表**无虚拟滚动**，一律分页/浮层：`ToolsView` 动态量行区（`measurePageSize` `:698` + `ResizeObserver` `:727`）；
  `SkillUploadView` **固定 `PAGE_SIZE=10`**（`:399`，理由：整屏一个滚动条量不出"行区可用高"）；`ConversationList` 打开即全量渲染。
- 【实测】重计算放在 `computed`：`EvalView.tlMerged`(`:643`) · `TracePanel.build()`(`:336`) ·
  `ExtView.srvSig/docSig`(`:1984`/`:1999`) 每次脏检查 `JSON.stringify` 全服务清单（`cardDirty` `:2023` 亦每卡 stringify）。
  ⇒ **O(服务数 × 工具数)**，常数小；**当前规模下不是问题**，但这是**第一个会在能力包变多时退化**的地方。
- 【实测】CSS 体量：`agent.css` **3417 行**、`!important` **33 处**、`@media` **10 处**。
- 【实测】首屏：`/agent` 只加载 `index.html` + `agent.css` **307KB** + `agent-dist/js/index.*.js` **409KB**
  ≈ **716KB 未压缩**（gzip 后约 200KB 级；`GZipMiddleware` 门槛 1024B，`main.py:522`）。
  ✅ **该页不加载 echarts(1MB) / Vue 运行时** ⇒ **首屏体量健康**。

### 4.6 可访问性

- 【实测】原生 `<details>/<summary>` 大量使用（键盘与 aria 展开态**白送**）：`ChatView` 8 · `AgentConfigPanel` 8 ·
  `ExtSkillForm` 7 · `ExtView` 7 · `TracePanel` 6 · `SkillUploadView` 5 · `AgentStatsView` 4 · `TaskCard` 2。
- 【实测】`tabindex|role=|aria-` 在整个 `frontend-agent/src` **共 7 处**（`ToolsView.vue:17-18/284` ·
  `ChatView.vue` · `SkillUploadView.vue:334` · `ExtView.vue`）。
- 🔴 【实测】**一处注释已过期**：`ToolsView.vue:295-296` 称「本仓 `tabindex`/`role`/`aria-` 是 **0 处**，
  本批不发明这个约定」—— **与事实矛盾**（本文件自己就用了 `aria-`，全仓 7 处）。
  ⇒ 后续开发会据此**放弃** a11y 约定。建议改成事实（本仓零星在用）。
- 【推断】**弹窗无焦点陷阱**：`ExtSkillForm` 是 `v-if` + `position:fixed` 遮罩（`:4`），无 focus trap / `inert`
  ⇒ 键盘 Tab 可逃出弹窗到背景。焦点管理只做了"展开的就地说明滚进视野"（`:576-580`）。
- ✅ 【实测】对比度有**专门阈值测试**：`tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA`
  （被 `SkillUploadView.vue:246-248` 指名引用），WCAG AA **现算**。

### 4.7 工程化：闸门是**资产**，但有一片看不见的区

**资产（本仓最独特的东西）**：
- 产物**入库**（`vite.config.js` `base='/agent-dist/'`、`outDir=../src/octoever/static/agent-dist`），CI 校验一致性。
- 测试形态 = **结构断言**（读源码文本）：`checks/` 下 21 份检查 + `mutate.js`，
  **1,375 条断言 / 759 条变异**；聚合器 `run_all.js`，计数**四处手抄同步**
  （`run_all.js:8` 抬头 · 同文件 `EXPECTED` · `checks/README.md:8` · `ci.yml:97`）。
- 变异装置 `mutate.js`：五元组 `[desc, file, [[old,new]…], [redStrings]]`，锚点要求**唯一**，
  四判决 `ok/empty/wrong/broken` ⇒ **每条判据必须配一条能把它打红的变异**。
- `package.json` **无 TypeScript / 无 eslint / 无 vitest** —— 这是**刻意的**（`run_all.js:12-15` 明文）。

🔴 **闸门看不见的坏形状（先记下，评审时要问"这条谁验"）**：

| # | 坏形状 | 为什么闸门看不见 | 自陈出处 |
|---|---|---|---|
| 1 | **CSS 层叠**：class 挂错一层 ⇒ 子选择器 `>` 静默不匹配 | build 与断言**全绿** | `ExtSkillForm.vue:196-198` · `SkillUploadView.vue:73-74` |
| 2 | **运行时顺序**：`watch` 写在 `ref` 之前 ⇒ TDZ ⇒ **整屏白页** | build / 结构断言 / 变异**全绿**，**只有渲染烟测能抓** | `ExtSkillForm.vue:572-574` |
| 3 | **行为判定**：源码文本答不出 `pct(0.5, 0)` 返回什么 | 故抠成模块给执行判据（`lib/statfmt.js` 抬头） | — |
| 4 | **锚点耦合**：`mutate.js` 要求锚串唯一 ⇒ 测试**反向约束文案** | 两句不能写成一样 | `ExtView.vue:762-763` · `:590` |
| 5 | **产物新鲜度**：改了源码忘 `npm run build` | 靠 `step5` 按独占字面量判 | `ExtView.vue:743-748` |
| 6 | **布局对齐** | 需本机 Chrome；结构断言/build/SSR **三家全绿照量不出** | `run_all.js:266-279` |

🔴 **渲染烟测只覆盖 4 个屏**（ToolsView / AgentConfigPanel / EvalView / TaskCard）；
`run_all.js:39-46` 逐字写着「**ChatView / ExtView / 三个弹窗仍然没有**渲染烟测」。
⇒ **两个最大最复杂的文件（`ExtView` 2733 · `ChatView` 2074）正落在第 2 类盲区里** —— 这是**结构性的假绿区**，不是运气问题。

⚠️ 【实测】另有 **3 份人工探针**（`extview_layout_probe` / `skillsform_layout_probe` / `toolsview_layout_probe`，
共 17 条）**不进 `run_all.js`**、需本机 Chrome ⇒ **CI 上永远不跑**。

---

## 5 安全（防御性内部审计）

> 口径：本节为**仓库所有者对本系统自身的只读审计**，目的是修，不是利用。
> ⛔ 不含可执行载荷，只描述**形状与前提**。

### 5.1 结论

**整体是「成体系」而非「补丁式」**：SSRF 双侧闸门、stdio 子进程 env 白名单、zip 反 slip 两遍式、
上传后缀白名单、凭据 AES-GCM 落库 + 掩码回显 + 导出只导名字、每租户独立向量集合、
`(tenant_id, username)` 作用域 fail-closed、跨作用域一律 404、HITL 双键匹配 —— **这些都在**。
**未发现「仅靠前端隐藏」的端点**（唯一挑字段处 `GET /agent/tools` 是**服务端判角色** `routes_agent.py:297`）。

**残余风险集中在三处**：① **stdio 传输没有出站闸门**；② **配置级后门常量**；③ **CSP 含 `unsafe-inline`/`unsafe-eval`**。
另有 **历史凭据未轮换**（§0.3，准出条件）与**审计覆盖不全**（§3.5）。

### 5.2 认证与权限

- 【实测】全局身份注入在 `TenantMiddleware.dispatch`：先取 JWT 或 API-Key，写 `scope["tenant_id"/"username"/"role"/"api_key_id"]`；
  **API-Key 分支插在 `verify_token` 之前**（`middleware/tenant.py:170/212/227-229`）。
- 【实测】角色阈值 super_admin(200)/admin(100)/analyst(60)/editor(40)/viewer(20)（`utils/permissions.py:56/75/92`）；
  `get_user_info` 多数特性 fail-open，但 `can_configure_external_tools` **fail-closed**（异常 ⇒ False，`:114/126`）——✅ 方向正确。
- 🔴 【实测】**模块门不是安全边界**：`require_module` 的 docstring 自述「只是给人看的错误信息」（`utils/module_gate.py:37`）；
  `needs_approval` 自述「不是平台安全门」（缺任务行时 fail-open）。⇒ **评审时⛔ 勿把这两个当授权边界**。
- 【实测】唯一有角色门的 agent 业务端点是**终止采集**（`_require_role(request,"editor")`，`api/routes_agent.py:2492`）；
  采集侧写操作同样要 editor（`crawl/routes.py:905/734`）。

### 5.3 出站请求面（SSRF / 内网）

- ✅ 【实测】**外部 MCP（http）双侧 SSRF 闸**：**连接 URL 与工具入参 URL 都查**
  （`mcp_ext/guard.py` `host_allowed:93` / `check_url:106` / `make_pre_check:133` / `_candidate_hosts:82`）；
  候选主机取 `urlsplit().hostname` 与 `extract_host` **两路**，防编码绕过。
  内网判定含历史 IPv4 非标写法（`crawl/security.py` `is_internal_host:82` / `_parse_legacy_ipv4:62` / `host_in_allowed:221`，用 `socket.inet_aton` 兼容）。
- 🔴 【实测·中】**stdio 传输没有出站 SSRF 闸门**：`_url_gate` 对 stdio 直接返回 `None`（`mcp_ext/loader.py:168`）。
  **前提** = 超管配置并启用一条 stdio 外部服务。**影响** = 子进程可发起任意出站连接（含内网/回环）。
  ⚠️ **已登记为接受的缺口**（`config_store.py:100-103` 三条边界说明）⇒ 是**有意的暂缓**，不是疏漏。
- ✅ 【实测】**stdio 子进程 env 白名单是本批最重要的控制**：只给 SDK 6 个 ∪ `mcp_ext_stdio_env` ∪ 管理员声明值，
  **`os.environ` 一个字不进**（`mcp_ext/loader.py:188`；docstring 明列保护 `DATABASE_URL`/`JWT_SECRET`/`OPENAI_API_KEY`/`SMTP_PASSWORD`）。
- 【实测】stdio 命令白名单（`_STDIO_COMMANDS`）**自述不是安全边界**，可被 `MCP_EXT_STDIO_COMMANDS` 整体替换
  （`mcp_ext/config_store.py:103`）。真正边界 = 仅超管可改 + 审计 + env 裁剪 + 非 root 容器。
- ✅ 【实测】ASR 转发是**服务端到回环侧车**（`127.0.0.1:8003`，侧车无鉴权但 compose **不 publish 端口**）
  ⇒ **浏览器结构上够不着侧车**（`api/routes_agent.py:1651` docstring + 实现）。
- ✅ 【实测】MCP 服务端 DNS-rebinding 防护：`allowed_hosts` **无通配**，只认精确串或 `host:*`（`main.py:412`）。
  ⚠️ 但默认仅 `127.0.0.1,localhost,…`（`config.py:99`）⇒ 域名部署未配 `MCP_ALLOWED_HOSTS` **全 421**（**可用性问题，非安全缺陷**）。

### 5.4 凭据生命周期

- ✅ 【实测】密钥落库前加密 `oc1:`（AES-GCM，密钥 = `sha256(salt + jwt_secret)`）（`mcp_ext/config_store.py:445`）。
- ✅ 【实测】回显掩码恒为 `********`，绝不回吐明文（`_norm_server` 同文件 `:479` 附近）。
- ✅ 【实测】服务级导出**只导密钥名**、绝不含值（`admin/mcp_ext_routes.py:523`）。
- ✅ 【实测】stdio 子进程看不到平台 `.env` 密钥（见 5.3 的 env 白名单）。
- ⚠️ 【实测】`git ls-files` **未见被跟踪的明文凭据文件**；`alert_channels.json` 未被跟踪（落在 gitignored `data/` 下）；
  仅跟踪 `.env.example`（纯键名无值）与 `scripts/check-leaked-secrets.sh`（CI 闸，🔴 **已知不扫历史**）。
- 🔴 【实测·历史遗留】**`alert_channels.json` 仍存在于 git 历史**（`75b7cb9a` / `211a6013`，
  停止跟踪于 `a871d2a9`）⇒ **撤销跟踪 ≠ 修好**，见 §0.3 阻断项 #3。

### 5.5 多租户隔离（含一处**跨核查冲突的裁决**）

**✅ 已封住的面（实测）**：
- 会话/任务归属校验在服务端，不符**一律 404**（`api/routes_agent.py:1298-1309`；`_require_task:2067` 按作用域取行）。
- 🔴 **HITL 决定要求 `decision_id` 与 `task_id` 同时匹配**（同一 `WHERE`）⇒ 防「拿别人决定 id 批别人的高危调用」（`:2548`）。
- agent 记忆 store 作用域 **fail-closed**：`_scoped`(`memory_store.py:101`) / `_mem_query`(`:106`) / `add`(`:124`) / `purge_tenant`(`:435`)，
  用户名取不到即收窄，**不回落全租户**。
- 附件三维作用域 `(tenant, user, conversation)`，`_scoped` fail-closed（`attachments.py:355`）。
- `recall()` **任何失败一律 `None`**（非 `[]`）⇒ 防「失败当空结果」被误用。
- 🔴 **知识库检索物理隔离 = 每租户独立 Chroma 集合**，`name = f"{tenant_id}_{COLLECTION_NAME}"`（`utils/doc_store.py:113`），
  且 `retrieve()` 用的是 `self._collection_for(...)`（`:1180-1196`）⇒ **集合由 tenant 决定，不由 `kb_id` 决定**。

**⚠️ 裁决一处冲突（本次两路核查给出相反结论，以源码为准）**

| 说法 | 出处 | 本次复核 |
|---|---|---|
| 「`POST /run` 的 `kb_id`/`folder_id` **跨租户读取**，是真实越权」 | 核查 B | ❌ **夸大** |
| 「归属校验缺口存在，但**物理隔离已封顶** ⇒ 不是跨租户读」 | 核查 D | ✅ **成立** |

**事实**：`_resolve_kb_ids` 第 1/2 档**原样透传** `req.kb_id`（`routes_agent.py:216`），代码 docstring **自认**
「1/2 档的越权面今天仍然敞着」（`:240-244`）；但检索只在本租户集合内按 `_kb_where(kb_id)` 过滤（`doc_store.py:1180+`）
⇒ **传入外租户 `kb_id` 取不到外部数据**。
⇒ **定级：低**（**归属校验语义不严谨**，非跨租户读取）。缺口「已登记」为有意暂缓——
原因写在源码里：改动会同时影响 `/query` 系列（同一个 `kb_id` 语义），**属跨模块行为变更，需单独立项**。

### 5.6 提示词注入面

- ✅ 【实测】工具输出统一包 `<untrusted_document>`：循环侧 `_wrap_untrusted`（`loop.py:1111`）+ 注入点（`:3634-3660`）；
  外部 MCP 工具装配 `untrusted_output=True`（`mcp_ext/loader.py:1081-1105`）。
  ⚠️ 只包**远端真的返回了内容**那一档（`loop.py:1756+`）——拒绝/超时/异常文案是我们自己写的，包进去会让标记失去意义，**这是对的**。
- ✅ 【实测】**三层信任分级**：用户问句 = 指令层；历史回答 = 降级信任层 `_HISTORY_FRAME`（`:151`）；系统提示 `_AGENT_SYS`（`:116`）。
- ✅ 【实测】记忆注入先 `_memory_neutralize`（`:178`）防闭合标签，再 `_memory_block`（`:194`）；附件 `_attachments_block`（`:375`）同包裹。
- ✅ 【实测】注入来源覆盖：知识库检索、外部 MCP 工具、长期记忆、会话附件、采集/查询工具结果 —— **均走同一包裹层**。
- ⚠️ 【实测·已知未修】提示词**洗白（laundering）**在代码中登记为已知未修（S3）⇒ **有意的暂缓**，不是未察觉。

### 5.7 变更动作护栏

- ✅ 【实测】写工具 HITL 判据 = **两把钥匙**：`needs_approval` **且** `write_op ∈ WRITE_OPS`（`agent/tools.py:2685/2698`）。
- ✅ 【实测】上传 zip **反 zip-slip 两遍式**（先全量校验、再写）：拒绝对路径 / `..` / 符号链接 / 后缀白名单 / 大小比，
  `MAX_ENTRIES=200`（`agent/skills/zipguard.py:84/229/263/401`）；解析层另有 `resolve() + is_relative_to`（`uploaded.py:659-661`）。
- ✅ 【实测】附件下载 `Content-Disposition` 用 RFC5987 `filename*=` + ASCII 兜底；
  `inline` **白名单式只对 `application/pdf`**，且**按 `Content-Type` 判、非后缀**（`routes_agent.py:1549/1849`）。
- 【实测】政策码 + 严重度表（`agent/policy.py` `POLICY_SEVERITY:73` / `DECLARED_CODES:91` / `repeat_severity:176`）；
  `REPEAT_ESCALATION={}` **出厂默认为空**（`:118`）⇒ **升级表默认不开**。

### 5.8 发现清单（按严重度）

| # | 发现 | 级别 | 位置 | 前提 | 影响 |
|---|---|---|---|---|---|
| **S1** | **stdio 外部服务无出站 SSRF 闸门** | 🔴 中 | `mcp_ext/loader.py:168` | 超管配置并启用 stdio 服务 | 子进程可连任意内网/回环。**唯一能让「外部包」触达内网的路径**（现有 `guard.py` 只管 http 侧） |
| **S2** | **配置级测试后门**：`jwt_secret == "test-bypass"` **且** `test_auth_bypass == "1"` ⇒ 直接 `role=admin` | 🔴 中（命中即高） | `middleware/tenant.py:196-200` | **两个**配置同时误用（`test_auth_bypass` 默认为空） | 无令牌获得 admin。⚠️ 本次复核**订正**：另核查把它写成「请求带测试头」，实为**第二个设置项**；两条件都要满足 ⇒ 概率低于其判断，但**一旦命中即完全鉴权绕过** |
| **S3** | CSP `script-src 'unsafe-inline' 'unsafe-eval'` | ⚠️ 中 | `middleware/security.py:32-42` | 存在 XSS 注入点 | 削弱 XSS 纵深。源码注释已有「预编译门户以摘 `unsafe-eval`」的路线 |
| **S4** | stdio 命令白名单非安全边界（可被整体替换） | ℹ️ 信息 | `mcp_ext/config_store.py:103` | 超管改配置 | **有意设计**，保持「超管 + 审计 + env 裁剪 + 非 root」四件套 |
| **S5** | `kb_id` 1/2 档归属校验缺口 | ⚠️ 低 | `routes_agent.py:216` · `agent/tools.py:264` | 已认证用户 | **物理隔离已封顶**，见 §5.5 裁决 ⇒ 非跨租户读 |
| **S6** | 附件删除 / 会话改名**无审计**；`approve/reject` 与任务控制**无审计** | ⚠️ 低 | `routes_agent.py:1952`（自认）· `:2247-2458` · `:2597/2611` | 已认证用户 | 变更动作审计不完整；**`approve/reject` 最该补** |
| **S7** | MCP 服务端 `tools/list` 不按租户过滤 | ℹ️ 信息 | `mcp/server.py` | — | **有意设计**（列表静态、无租户数据）⇒ 维持 |
| **S8** | `MCP_ALLOWED_HOSTS` 默认仅 localhost | ℹ️ 信息 | `config.py:99` · `main.py:412` | 域名/反代部署 | **可用性问题、非安全缺陷**（全 421） |

**🔴 最该先修的三条**：**S1**（唯一内网触达路径，且是出站方向）→ **S2**（启动自检断言生产密钥 ≠ `test-bypass`，成本极低）→ **S3**（按源码已有路线摘 `unsafe-eval`）。

---

## 6 生产可用性与运维

> 本节是**本报告结论最重**的一节：agent 模块本身的运行期设计扎实（§3.3），
> **风险几乎全部集中在运维面**，且其中一条是**「有备份」的假象**。

### 6.1 部署形态（6 容器 / 2 核 4G）

【实测】容器 **6 个**（`octoever` · `reranker` · `asr` · `chromadb` · `mysql` · `redis`），另有 3 个可选监控 sidecar。

| 服务 | 内存 limit | 端口 publish | 备注 |
|---|---|---|---|
| octoever | 1.5G（`docker-compose.yml:82`） | **8000:8000**（`:21`） | 常驻 ~520M（注释自陈 `:81`） |
| reranker | 1.5G（`:125`） | 🔴 **8002:8002**（`:102`） | 🔴 **对外无鉴权**裸端口 |
| asr | 768M（`:181`） | **不发**（`:153`） | 刻意不发（`:131-141`） |
| chromadb | 1G（`:213`） | 不发（`:193`） | — |
| mysql | 512M（`:241`） | 不发（`:223`） | — |
| redis | 128M（`:263`） | 不发（`:250`） | — |
| **合计** | **5504 MiB ≈ 5.38 GiB** | — | 🔴 **超 4G 宿主 1.38G** |

- 【实测】**CPU limit 合计 7.25 vCPU，宿主只有 2 核** ⇒ 全部超卖（Docker 靠 shares 竞争，不互杀，但会互相拖慢）。
- 【实测】**真正的余量看常驻值**：reranker ~757M + chromadb「HNSW 常驻约向量体积 2-3×」（`:211`）
  两项就可能吃掉 1.7G+，再叠 octoever 的 OCR/torch 峰值（`:79-81`）⇒ 🔴 **2 核 4G 没有余量**。
- 🔴 【实测】**依赖顺序里的反例**：`octoever depends_on` 四个服务 `service_healthy`（`:47-55`），
  其中 **reranker 要下 1.1GB 模型**（`start_period: 300s`）⇒ **reranker 下载失败 = 整个平台起不来**。
  而 asr **刻意不进 depends_on**（`:137-140`，理由：模型缺失不该阻塞平台启动）—— **同一个理由没有用在 reranker 上**。
- 【实测】健康检查：octoever 探 **`/api/v1/health`（深探）**（`:57`），30s/5s/3 次/start 45s；chromadb 用 `/dev/tcp`。
- 【实测】compose **未配 logging driver / max-size**（grep 无 `logging:`）⇒ 容器 json-file 日志**无上限增长**。
- 🔴 【实测】监控叠加层三个 sidecar **全部无 resources limit**（`deploy/monitoring/docker-compose.monitoring.yml:11-52`）
  ⇒ 启用后内存账不再可信；cadvisor `privileged: true` + 挂 `docker.sock` ≈ **宿主 root**（`:36-49`）。

### 6.2 配置面：缺键方向与不可逆点

- 【实测】集中配置 `config.py`，pydantic-settings 单例（`:944`），**进程启动读一次**（uvicorn `reload=False`，`main.py:793`）
  ⇒ **无在线生效**：改 `.env` 要 `up -d`（**⛔ 非 `restart`**，`env_file` 只在重建时重读），改代码默认要重启。
- 🔴 【实测】**缺键 = 开**（含「会删数据」的）：
  `chroma_orphan_sweep_enabled=True`（`:67`，每日**删孤儿集合**）·
  `agent_retention_enabled=True`（`:350`）+ `agent_retention_days=30`（`:339`，**默认每天删 30 天前的会话/轮次/检查点/附件**）·
  `mcp_ext_stdio_enabled` / `mcp_ext_prewarm` / `mcp_ext_metrics_enabled`（`:556`/`:550`/`:530`）·
  `api_key_patrol_enabled`（`:798`）· `auth_cookie_enabled`（`:892`）· `allow_execution=True`（`:128`）
  · 🔴 **租户能力开关 `features` 缺键 = 开**（`utils/tenant_features.py:13/32/78-80`，**全案唯一致命方向**）。
- 【实测】**缺键 = 关**：`backup_enabled=False`（`:779`）· `sso_enabled`（`:903`）· 一串 `crawl_*` 默认关
  （`:700/705/672/741/725/134`）· `auth_cookie_secure=False`（`:894`）。
- 【实测】「**0 ≠ 关**」的反直觉项：`agent_context_input_max=48000` **0 不是关闭**（`:330`）；
  而 `crawl_*_ttl_days` 与各 quota 的 **0 = 关闭/无限**（`:627/642/671/681`）。⇒ **同一个 0，两种语义并存**。
- 【实测】必须手工设、否则出错或拒启动的键：
  - 🔴 `JWT_SECRET` 留空 ⇒ **拒绝启动**（`main.py:66-76` 强制 ≥32 字符 + `sys.exit(1)`）—— **唯一被硬闸拦住的缺失**。
  - 🔴 `MCP_ALLOWED_HOSTS` 默认只认 localhost（`config.py:99`）⇒ **域名/nginx 访问时 MCP 全 421**（**外部工具直接受影响**）。
  - 🔴 `FORWARDED_ALLOW_IPS` 默认 `""`（`:813`）⇒ 反代后拿不到真实协议 ⇒ **邀请链接生成 `http://` 而非 `https://`**；
    且限流按代理 IP 算（**全员共享配额**，某天突然全员 429）。
  - 🔴 `CORS_ORIGINS` 默认 localhost（`:815`）· `MYSQL_ROOT_PASSWORD` 默认 `octoever-root-change-me`（`docker-compose.yml:227`）。
- 🔴 【实测】**一旦用了就别事后补（不可逆）**：`EMAIL_ENCRYPTION_KEY`（`:830`）· `CRAWL_CONTENT_ENCRYPTION_KEY`（`:835`）。
  留空时回退 `jwt_secret` 带盐派生；**回退派生与独立键是两把钥匙** ⇒ 事后补 ⇒ 旧密文解不开
  （**SMTP 密码静默变空串、正文显示 `oc1:...`**）。
- 【实测】漂移风险：`.env` 在 `.gitignore`、**不进 `git pull` diff** ⇒ 升级时「代码新、配置旧」是**唯一不报错的一步**
  （runbook §2.5 给了 `comm` 比对命令）。

### 6.3 升级路径（与元库形态强绑定）

- 【实测】`init_meta_db()`（`main.py:85-86` → `models/base.py:69-88`）：
  **有 `alembic_version` ⇒ 跳过 `create_all`；没有 ⇒ `create_all` 补建缺失表**（`base.py:78-88`）。
  已确认生产是 **create_all 形态（无 `alembic_version`）**。
- 🔴 【实测】`create_all` **只建缺失表、从不给已有表加列** ⇒ 新列全靠启动时一串 `ensure_*_columns` **幂等 ALTER**
  （`base.py:89-300`，agent 侧有 9 个：`ensure_agent_conversation_tables` / `_task_tables` / `_turn_task_columns` /
  `_task_decision_columns` / `_prompt_history_table` / `_eval_tables` / `_memory_table` / `_attachment_table` / `_attachment_columns`）。
  ⇒ **纯新增（建表 + 加列）可在重启时自动补齐**（agent 侧全部属这一类 ✅）。
- 【实测】升级动作：`git pull` → 若 `requirements.txt`/`Dockerfile` 变过则
  `docker compose build octoever reranker asr`（🔴 **三服务同镜像名必须一起 build**，`Dockerfile:19-21` 注释确认会互相覆盖）
  → `up -d`；纯 `src/` 改动 `restart` 即可。⛔ **不跑 `alembic upgrade head`**（会撞 1050）。
- 🔴 【实测】最容易静默出错的两步：① **`.env` 缺新增键**（缺键只表现为功能静默降级）；
  ② **`create_all` 复现不了的迁移**（改主键/列宽/删列/加索引）—— 直接 `stamp head` 会**把它永久跳过**。
  agent 侧风险低；**平台其它模块有 ❌ 实例**（`alert_channels` 换主键）。
- 【实测】回滚：代码可 `git checkout` + restart / 镜像 tag 回退；🔴 **schema 回滚没有**（create_all / stamp 只加不删）。

### 6.4 多副本与并发（agent 支持，但有一圈单副本假设）

- 【实测】**agent 模块设计上支持多副本**，靠三件：① MySQL **advisory lock**（`SELECT GET_LOCK`，独立 NullPool 连接）
  作每任务租约 `agent:task:{id}`（`crawl/locks.py:1-14` · `agent/runner.py:103-109`）；
  ② 控制信号走 **DB 列 + 执行体边界轮询**（`agent/control.py:5-11`，默认 500ms）；
  ③ 启动对账 `reconcile_on_startup(held=...)` 按「**租约空了 或 心跳老**」收敛（`runner.py:1004+`）。
- 🔴 【实测】**单副本假设写死在哪（5 处）**：
  1. **爬虫侧仍不支持**：`crawl/runner.py::request_signal` 用进程内 `asyncio.Event` ⇒ 多副本时终止返回 **409**（`agent/control.py:7-9`）。
  2. 🔴 `docker-compose.yml:19` **写死 `container_name: octoever`** ⇒ `--scale octoever=2` **直接报错**（要先删这行）。
  3. 🔴 `main.py:764-774` 启动时 **`lsof -ti :8000` 并 `SIGKILL` 占用进程** ⇒ 同宿主多副本/多 worker **会互杀**。
  4. **能力开关缓存 `_features_cache` 是进程内的**（`tenant_features.py:51-57`）：写侧清缓存只清到"处理 PUT 的那个副本"，其余靠 45s TTL ⇒ 文档自称「扩副本的又一条前置条件」。
  5. **MCP 熔断计数 / bulkhead 信号量是进程内的**（`config.py:498-505/589-594`）⇒ 多副本下熔断不共享、**限额按副本数放大**。
- 🔴 【实测】**agent 提问没有全局并发上限**：`max_concurrent_tasks`（`config.py:843-844`）只服务 `schedule/engine.py`，
  `runner.start_task` **无信号量** ⇒ 50 人同时问 = **50 条模型调用链**，每问最多 15 轮（`config.py:201`）。

### 6.5 故障域（用户看到什么）

- ✅ 【实测】失败**几乎都降到人话**：模型失败（`loop.py:3824`，⚠️ **含原始英文异常串**）·
  上下文超限（`:3816-3817`）· 整体超时 **不抛 500**、SSE 照发 `done`（`:3968-3980`）·
  轮次用尽（`:3964-3967`）· 暂停/终止/待确认/等采集**五档各自独立文案**（`:4005-4024`）。
- 🔴 【实测】静默/半静默失败点：见 §3.2 表（第 6/7/8 条来自本节）。
  另有：**stdio 外部工具**缺 `MCP_EXT_STDIO_ENV` ⇒ 子进程走官方源 ⇒ `initialize` 60s 超时，
  **报错长得像「第三方挂了」**（`config.py:568-578`）；
  **恢复落在另一副本** ⇒ 装配出的工具集/熔断状态可能与挂起时不同。

### 6.6 备份与保留（🔴 本节最严重的一条）

- 【实测】备份工具 `scripts/backup.py`：产物三件 = `meta`（元库 dump）+ `business`（业务库）+ `data/` tar，
  **排除可再生成目录** `REGENERABLE=(models, chroma, chroma_flat, logs, mysql, huggingface*)`（`:46-47`）。
- 🔴 【实测】**compose 部署下这套备份会静默漏掉数据库**：
  备份逻辑在 **octoever 容器内**跑 `shutil.which("mysqldump")`（`:62-65`），
  而 **Dockerfile 未装 mysql-client/mariadb-client**（`Dockerfile:31-50` apt 清单只有 curl/git/若干 lib）
  ⇒ 找不到 ⇒ **打印「跳过 MySQL 库导出」并返回 False**，`meta_/business_` 两个 SQL 产物**根本不生成**，只剩 data tar。
- 🔴 【实测】**备份目录默认 `./backup`（`config.py:780`）解析为 `/app/backup`（容器内）**，
  **不在** `./data:/app/data` 挂载里 ⇒ 即便生成了产物也落在**容器可写层**，`up -d` 重建即**丢失**。
- 【实测】`backup_enabled=False` **默认关**（`:779`）⇒ 开箱**没有任何自动备份**；要开就得同时解决上面两条。
- 🔴 【实测】`REGENERABLE` 排的是 `chroma`，而 compose 用的目录是 **`data/chroma_server`**（`docker-compose.yml:196`）
  ⇒ **名字对不上 ⇒ 向量库实际会被打进 data tar**（与「chroma 可再生成」的注释不一致：既不减体积，又**意外保住了索引**）。
- 【实测】恢复：`--restore … --force`（`:288-290`），**MySQL 恢复拒绝自动化**、只打印手工命令（`:262-267`），要求先停服务（`:242-245`）。
  🔴 **未见任何"恢复演练"脚本**（`scripts/rollout_rehearse.py` 是滚动**发布**演练，不是恢复演练）。
- 【实测】TTL 与清理：`agent_retention`（**默认开 / 30 天**）删 `agent_task_checkpoints`/`agent_turns`/`agent_conversations`
  + **连带删附件行与磁盘目录**（`retention.py:168-248`）；`agent_paused_max_days=7` 把超期在途任务扫成 `failed`（**不删数据**）。
  护栏：首次动手记 WARNING、转 failed 与删数据**分两条日志**（`retention.py:50-51/93-99`）。
  ⚠️ `_purge_terminal` 的谓词**必须与预测谓词逐字相同**（`retention.py:215-226` 已注明）。

### 6.7 容量与最贵的一步

- 【实测】**最贵的一步 = 模型调用**：每轮 = 一次全价 LLM + 它要的那批工具（**串行**）；
  最坏 **15 轮全价**，且**每轮重发 system + tool schema**。固定前缀实测 **~9.7k token**
  （`config.py:216-233`；`agent_catalog_brief=True` 已砍掉目录块描述，省 2166 token）。
- 【实测】单工具最贵档：`schema_reindex` 外层 **150s**（`:433`）· `sql_query` 90s（`:202`）· 第三方 30s。
- 【实测】会随时间膨胀的存储：`agent_turns`/`conversations`/`attachments`（30 天 TTL 回收）·
  Chroma `agent_memory` 集合（**不随 TTL**，按会话粒度懒回填）·
  `agent_eval_*`/`agent_prompt_history`/`config_changes`（**刻意不入 TTL**，`retention.py:35-43`）。
- 【实测】本地 `data/` **1.9G**（`data/models` 1.1G · `data/default/crawl_raw` 497M · `data/chroma` 140M · `data/logs` 48M）
  —— 其中 `crawl_raw` 属采集模块，**不计入 agent**。
- 【实测】日志 `TimedRotatingFileHandler backupCount=30`（`utils/log_setup.py:90-93`）⇒ 单文件有轮转，但**容器 stdout 没有**（见 §6.1）。

---

## 7 优化建议（P0 / P1 / P2）

> 每条带**落点**与**代价**。⛔ 不含「顺手统一」这类会越过模块边界的动作（若要动，须单独立项）。
> 代价口径：**S** = 1 处 + 用例；**M** = 2~4 处或需同步契约；**L** = 跨文件/跨屏，须先拍板。

### P0 · 上线前必须解决（阻断项）

| # | 事项 | 落点 | 代价 |
|---|---|---|---|
| **P0-1** | 🔴 **轮换 git 历史里的真实凭据** | 运维动作（`75b7cb9a`/`211a6013` 涉及的 SMTP 等）· **无代码** | S · **准出条件** |
| **P0-2** | 🔴 **修备份链路**：镜像装 `default-mysql-client`，或改**宿主侧 dump**；`BACKUP_DIR` **必须指向挂载卷** | `Dockerfile:31-50` · `config.py:780` · `scripts/backup.py:46/62/182` | S~M |
| **P0-3** | 🔴 **补一次恢复演练**（当前**没有任何"恢复演练"脚本**） | 新增脚本（`rollout_rehearse.py` 是**发布**演练，不是恢复） | M |
| **P0-4** | **2 核 4G 内存账收口**：默认关 `asr`；把 `reranker` 移出 `octoever.depends_on` 或加降级开关；提供最小内存档 compose | `docker-compose.yml:47-55/102/153/181` | M |
| **P0-5** | **HTTPS 部署三键**（`FORWARDED_ALLOW_IPS` · `MCP_ALLOWED_HOSTS` 列域名 · `CORS_ORIGINS`）+ **首部署即定两把加密密钥** | `config.py:99/813/815/830/835` | S（配置）+ S（启动自检） |
| **P0-6** | **启动自检**：断言生产 `JWT_SECRET` ≠ `test-bypass`；「域名已配但三键未跟上」发 critical | `middleware/tenant.py:196-200` · `config.py:99/813/815` | S |
| **P0-7** | **真实语音零验证** ⇒ 要么补真机验证，要么**默认关** ASR 上线 | `docs/archive/agent-voice-input-probe-record.md` | S~M |

### P1 · 该做（工程价值高、代价可控）

| # | 事项 | 落点 | 代价 |
|---|---|---|---|
| **P1-1** | 🔴 **外部工具整批静默丢弃**改可见 | `tools.py:3091-3093` + `loader.py:1110-1112`（复用 `tools.py:3121` 的 `empty_toolset_reason` 形态） | S |
| **P1-2** | 🔴 **checkpoint 落库失败**给用户一个信号（取舍本身是对的，缺的是当场反馈） | `loop.py:2935-2937` | S |
| **P1-3** | 🔴 **`run_agent` 911 行拆函数**（先原地提纯、⛔ 不改行为）：抽「工具执行段 3858-3962」与「终止分派段 3963-4064」 | `loop.py:3238` | M（回归面 = 全模块） |
| **P1-4** | 🔴 **成本归属改键**：把 `task_id` 透传进 `CostTrackingLLM`；**必须保留 `or "agent"` 兜底**（降级路径 `task_id=""`） | `loop.py:176` → `cost/store.py:1668/1716` | S（3 处） |
| **P1-5** | **SSE 三字段抽 `mergeMeta(t, m)`**，`restore` 与 `done` 共调（消灭「两处各写一遍」） | `ChatView.vue:1517/1544/1546-1547` ↔ `:1653/1710/1636-1637` | M |
| **P1-6** | **给 `ExtView` 与 `ExtSkillForm` 加最小渲染烟测**（照 `toolsview_render_smoke_check.js` 形状）⇒ 补上 TDZ 白屏类盲区 | `checks/`（`run_all.js:39-46` 明列缺口） | M |
| **P1-7** | **失败不再伪装成「空/旧」**：`AgentStatsView` 失败加显式陈旧横幅；`ExtView._reloadOne` 失败给提示 | `AgentStatsView.vue:300-305` · `ExtView.vue:2636-2642` | S |
| **P1-8** | **`agent_turns.created_at` 加索引**（+ `agent_conversations.updated_at`） | `models/agent.py:103-116` + 迁移两腿同构 | S~M |
| **P1-9** | **`approve`/`reject` 补审计**，并覆盖任务控制动作 | `routes_agent.py:2597/2611` + `:2247-2458` | S |
| **P1-10** | **容器日志加 `max-size`**（否则小盘会涨满） | `docker-compose.yml`（现已无 `logging:`） | S |
| **P1-11** | **stdio 出站闸门**：至少加进程级出站限制（网络策略/代理白名单），并把该缺口写进运维文档 | `mcp_ext/loader.py:168` | M~L |

### P2 · 登记为债（可带着上线，需有台账）

| # | 事项 | 落点 |
|---|---|---|
| P2-1 | `claim_awaited` 补 owner 条件与另两道对齐（**需确认对账不受影响**） | `task_store.py:370` |
| P2-2 | `bump_policy_hit` 失败时**保留上次计数**而非写 0 | `loop.py:3015-3018` |
| P2-3 | `agent` 提问**无全局并发上限**（50 人同时问 = 50 条链路） | `runner.start_task`（无信号量） |
| P2-4 | 多副本化前的**五处单副本假设**（`container_name` · `lsof`+`SIGKILL` · 进程内能力开关缓存 · 进程内熔断/信号量 · 爬虫 409） | §6.4 |
| P2-5 | `POST /run` / `POST /conversation` / 附件上传**无幂等键** | `routes_agent.py:1271/1411/1569` |
| P2-6 | `GET /tasks` 无分页参数（`MAX_LIST_TASKS=100` 硬截） | `routes_agent.py:2127` |
| P2-7 | **a11y 注释已过期**：`ToolsView.vue:295-296` 称「aria 0 处」，实测全仓 7 处 | `ToolsView.vue:295-296` |
| P2-8 | `AgentStatsView` / `EvalView` 两份 `BUCKET_LABELS` 各写一份、无闸门 | `AgentStatsView.vue:234` · `EvalView.vue:464` |
| P2-9 | `ExtView.vue` 2733 行 / 8 职责 ⇒ 先拆**无跨节状态**的「服务级导出导入」 | `ExtView.vue:2151/2196` |
| P2-10 | 弹窗**无焦点陷阱**（Tab 可逃出） | `ExtSkillForm.vue:4` |
| P2-11 | `HTTP` 那 5 条 `test_agent_css_scale.py` 红（见 §9.3）—— ⛔ 修法要**先拍板**「抬白名单 or 改取值」 | `agent.css:264/3120` |
| P2-12 | 「`agent_context_input_max` 的 0 ≠ 关」与「`crawl_*_ttl_days` 的 0 = 关」**两种 0 语义并存** | `config.py:330` vs `:627/642/671/681` |

---

## 8 展望

### 8.1 三条主线（**别串线做**）

| 主线 | 起点（今天） | 中途 | 终局 |
|---|---|---|---|
| **A 能力封装** | 内置 17 + 能力包（1 服务 : 1 工具） | 能力包（单工具策略）→ **方案 v1（指令 + 工具集 + 参数提示 + 版本）** | 流程编排 → 场景市场与分发 |
| **B 运行骨架** | 固定循环（15 轮 / 750s） | 预算可配 → 轮级可观测（**已落**） | **运行期钩子** → 流程编排 → 子 agent |
| **C 观测闭环** | SSE + 4 张表 | 事件契约（**已落 v4**）→ 成本/指标归属（**缺口在键**） | 告警驱动 → 效果评估 → **回流**改善能力与提示词 |

**两条硬依赖**：**A 的终点依赖 B 的钩子**（没有运行期扩展点，「流程」驱动不起来）；
**C 是 A 的输入**（没有轮级观测与成本归属，就无法评估「这条能力好不好用」）。

### 8.2 已经看得见的三块地基（本模块的独特资产）

1. **能力包范式可复用**：`skill_packs/` 的 `manifest.py`（版本/校验/禁键）· `catalog.py`（`updatable` 判定）·
   `installer.py`（install/uninstall）**是通用包管理**，只是今天装的是「内容行」⇒ 未来的 Skill 分发**应当复用它，而不是新造一套**。
2. **前端结构断言 + 变异装置**：这套「**每条判据必须配一条能把它打红的变异**」的纪律，
   在本仓多次抓出假绿（见 §9.2）⇒ **它可以、也应当扩展到 agent 之外**。
3. **状态机 + 三把 CAS + 租约**：这套多副本正确性骨架**已经建成**，
   将来加「子 agent」「并行分支」时是**加法**而不是重写。

### 8.3 需要提前想清楚的三件事

| # | 问题 | 为什么要现在想 |
|---|---|---|
| 1 | **多副本到底要不要** | 若要，§6.4 那**五处单副本假设**必须一次改完（含 `container_name`、`lsof+SIGKILL`、进程内缓存）；若不要，应**写进文档**，避免下一个人误以为已支持 |
| 2 | **事件契约谁拥有** | `CONTRACT_VERSION` 今天靠**两份常量同改**维持（`events.py` ↔ 前端 `lib/agent-events.js:35`）⇒ 版本再抬几次就该有**一处真值 + 一条闸门** |
| 3 | **「能力」这一个词要用几次** | `skills` 已被能力包占、`skill_packs` 被语义包占、方案叫 `scenario` ⇒ **命名空间已经紧张**，再加实体前先定词表 |

---

## 9 风险与未验证清单

### 9.1 风险登记（按后果排序）

| # | 风险 | 触发条件 | 现有缓解 | 缺口 |
|---|---|---|---|---|
| R1 | **灾难时元库不可恢复** | 真出事才发现备份没生成 | 无（`backup_enabled` 默认关） | 🔴 **P0-2/P0-3**：备份在容器内**无 `mysqldump`** 且写容器可写层 |
| R2 | **历史凭据泄漏** | 仓库已公开/已克隆 | 停止跟踪（`a871d2a9`）· CI 闸 | 🔴 **不扫历史** ⇒ **P0-1** |
| R3 | **2 核 4G OOM / 平台起不来** | reranker 下载失败，或模型/采集并发峰值 | 6 容器各有 limit | 🔴 limit 合计 **5.38G > 4G**；reranker 阻塞启动 |
| R4 | **功能静默归零** | `ensure_*` 建表/加列失败（只记 warning） | 逐条 try/except | 🔴 无「功能表可用性」自检 ⇒ §3.2 表 6/7 条 |
| R5 | **SSE 回放与实时对不上** | 三字段之一被改，另一处忘改 | **注释即契约** | 🔴 **无闸门** ⇒ P1-5 |
| R6 | **白屏级 bug 直通 CI** | TDZ / class 挂错层 | 结构断言 + 变异 | 🔴 **两个最大文件无渲染烟测** ⇒ P1-6 |
| R7 | **成本不可按任务对账** | 需要回答「这个任务花了多少」 | 已登记 | 缺口在**键**（`task_id = label`）⇒ P1-4 |
| R8 | **stdio 外部包触达内网** | 超管启用 stdio 服务 | env 白名单 + 非 root 容器 | 🔴 无出站闸门 ⇒ P1-11 |
| R9 | **`run_agent` 改动引发全模块回归** | 任何循环内改动 | 判据多 | 🔴 911 行单体 ⇒ P1-3 |

### 9.2 「假绿」的既有教训（本模块的方法论资产）

本仓已登记**三十八条假绿测试陷阱**（`docs/` 主题），其中与本次评测直接相关的是：
「判据写了」**≠** 「装置接上了」· 「实测为真」**但没当场跑过** · 「全量绿」写进提交而那趟其实 1 failed ·
拿「N 条求和」当「单次」减。
⇒ **本次评测的应对**：报告内**所有会写进结论的头条数字**都当场复跑或 `grep` 复核，
并**在复核中当场订正了两处过期锚点**（见 §10.2）。

### 9.3 📌 未验证清单（⛔ 不得写成已验）

| # | 未验事项 | 为什么重要 |
|---|---|---|
| 1 | **真实语音输入端到端** | `docs/archive/agent-voice-input-probe-record.md`：**零真机验证** ⇒ 不足以上线 |
| 2 | **界面观感**（`pending-browser-verification` 212~226 条） | 含：对话列表浮层会不会被 `.chat-wrap` 的 `overflow-y:hidden` 裁掉 · 外部工具屏「展开态那片底」深色下够不够 · 每张卡那颗保存按钮在脏卡上挤不挤 |
| 3 | **三条布局探针**（`extview/skillsform/toolsview_layout_probe`，17 条） | 🔴 需本机 Chrome、**不进 `run_all.js`** ⇒ **CI 上永远不跑** |
| 4 | **多副本真实跑通** | 设计上支持，但**从未在 2 副本下实跑**（且 5 处单副本假设仍在） |
| 5 | **恢复落在另一副本**时的工具集/熔断一致性 | 「可能与挂起时不同」（`docs/deploy.md:771-775`） |
| 6 | 🔴 **`test_agent_css_scale.py` 5 条红一直在 CI 上** | 越界值 `10px`/`15,16px`/`5,6px`/`3,8px` 在 `agent.css:264` 与 `:3120`；**与本报告无关、与近期改动无关**（`HEAD` 上就是红的）⇒ ⛔ 别当成自己的红；修法需先拍板「抬白名单 or 改取值」 |
| 7 | **全量 pytest 现状** | 上一次记录在案 **4687 passed / 0 failed**，**本次未复跑**（本仓纪律：全量需先申请、一批一次）⇒ 不据此断言当前全绿 |
| 8 | **agent 在真实负载下的表现** | 模块仅 ~2.5 周、无长周期真实流量数据 |

---

## 10 附录

### 10.1 度量口径（可复跑）

```bash
# 规模
find src/octoever -name '*.py' | wc -l                      # 299
find src/octoever -name '*.py' -print0 | xargs -0 cat | wc -l   # 104903
cat src/octoever/agent/*.py | wc -l                         # 16706
find frontend-agent/src -type f -print0 | xargs -0 cat | wc -l  # 14698
wc -l src/octoever/static/css/*.css                         # agent.css 3417

# 判据
grep -rE "^\s*def test_" tests --include='*.py' | wc -l      # 4860
node frontend-agent/checks/run_all.js                        # 21 份 / 1375 断言
node frontend-agent/checks/mutate.js --list <check>.js       # 逐份相加 = 759

# 模块年龄
git log --reverse --format='%h %ad' --date=short --no-merges -- src/octoever/agent | head -1   # a40b014f 2026-09-23
```

### 10.2 本次复核中**当场订正**的四处（保留做档）

| 订正 | 原说法 | 实测 |
|---|---|---|
| 1 | 终止分支「模型失败 `loop.py:1642` · 人工审批 `:1707` · 挂起 `:1762` · 触顶 `:1763`」 | ❌ 这些行号**已过期**（文件已增长）：模型失败实为 `loop.py:3823-3824`；`SnapshotCorrupt` 类定义 `:2037`；`ApprovalUnavailable` `:2050`；`CancelledError` `runner.py:234` |
| 2 | 「写快照失败静默吞在 `loop.py:1239`」 | ❌ **该行不是快照写入**（是 `_scenario_mount`）；真实的 checkpoint 失败静默在 **`loop.py:2935-2937`**，且**是记录在案的取舍** |
| 3 | 核查 B 称 `kb_id` 是「真实跨租户读取」 | ❌ **夸大**：每租户独立 Chroma 集合（`doc_store.py:113`）已物理封顶 ⇒ 定级**低**（§5.5） |
| 4 | 核查 D 称测试后门条件为「请求带测试头」 | ⚠️ 实为**第二个配置项** `test_auth_bypass == "1"`（`middleware/tenant.py:196-200`），两条件都要满足 |

> ⇒ **这四条正是本报告要求「每条结论带 `文件:行号` 并可当场复核」的理由**：
> 不复核的转述会在四轮传递里变成看着很像事实的东西。

### 10.3 设计文档索引（`docs/agent-*.md`，共 34 份）

| 主题 | 文档 |
|---|---|
| 总纲 / 路线 | `agent-design.md` · `agent-platformization-roadmap.md` · `agent-workbench-design.md`（332KB，最大） |
| 运行时 | `agent-await-event-design.md` · `agent-closed-loop-design.md` · `agent-context-budget-design.md` · `agent-flows-design.md` · `agent-policy-termination-design.md` · `agent-retry-breaker-design.md` · `agent-runtime-hooks-design.md` · `agent-param-defaults-design.md` |
| 能力 / 工具 | `agent-tools-design.md`（74KB）· `agent-toolset-container-design.md` · `agent-tool-pruning-design.md` · `agent-scenario-design.md` · `agent-skill-unification-design.md` · `agent-version-distribution-design.md` · `agent-write-tools-design.md` · `agent-skill-card-delivery-design.md` |
| 数据面 | `agent-long-term-memory-design.md` · `agent-attachment-design.md` · `agent-retention-ttl-design.md` |
| 观测 / 驾驶舱 | `agent-cockpit-plan.md` · `agent-cockpit-stage2-design.md` · `agent-cockpit-stage2-risks.md` · `agent-cockpit-observation-phase1.md` · `agent-task-trace-replay-design.md` · `agent-trace-step-display-design.md` · `agent-effect-evaluation-design.md` · `agent-snapshot-tool-design.md` |
| 会话 / 交互 | `agent-conversation-list-design.md` · `agent-crawl-run-tool-design.md` · `agent-voice-input-probe-record.md` |

### 10.4 本报告的**不做**清单

- ⛔ 未改任何 `.py` / `.vue` / CSS；未跑 pytest / 变异装置 / `npm run build`。
- ⛔ 未提交、未推送、未打 tag。
- ⛔ 未对「跨模块」事项下判断（`kb_id` 归属校验、`/query` 系列、白名单取值）——
  这些**需先拍板**，见 §7 P2-11 与 §5.5。

