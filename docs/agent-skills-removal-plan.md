# 技能收敛执行计划 —— 拆除「方案」与「流程」，只留上传技能

> 2026-10-05。**本稿只产文档，⛔ 不动任何代码。**
> **用户拍板的决策**（2026-10-05）：
> ① 接受 `default_args`（强制压参）随方案一起消失 —— `crawl_run` 本来就另有
>    源级配置 → 全局默认 → 上限 2000 三层兜底（`crawl/engine.py:413-427`）；
> ② 内置那两条内容（`data_qa` / `site_briefing`）**删干净**，出厂零技能。
>
> **与 `docs/agent-skill-card-delivery-design.md` 的关系**：那份主张"给内置方案加名片投递
> （保留内容在代码里）"，已被本决策**取代**。那份文档保留作**否决记录**（它记下了
> "为什么不走那条路"），⛔ 不要再按它开工。
>
> ⚠️ 锚点写法：首次出现写全路径，之后写 `模块.py:行号`。行号取自 2026-10-05 的 `HEAD`。

---

## §0 一句话结论

**删掉「方案」与「流程」两套机制，只留「上传技能」那一条投递路径（名片 + `load_skill`）。**

| | 结果 |
|---|---|
| 概念数 | **3 → 2**（技能 = 名片，一个实体） |
| 代码 | 整文件删 **1381 行**（`prompt.py` 726 + `staged.py` 655），另有多文件瘦身 |
| 内容源 | 内置两条删掉 ⇒ **出厂零技能**；以后一切内容都走上传（可编辑 / 有版本 / 有审计） |
| 接受的两项损失 | `default_args` 强制压参（批 17 整套）· 流程的"平台持有进度"与 TracePanel 步号（批 ⑦ 回退） |
| 数据面 | **一行不动** —— 照撤「技能」那次的先例：**代码全删，列与迁移刻意保留** |

---

## §1 盘点方法（以及这份清单**会漏什么**）

方法：在 `src/` 下按关键词 `-rln` 盘点 + 逐文件命中计数。

🔴 **关键词盘点会漏掉"用通用词命名的下游"。** 本仓已经抓到一处实证：
批 ⑦ 的**流程步号**在载荷里叫 `step` / `steps`（`loop.py:500`），字面**没有 "flow"**
⇒ 按 `flow_id` / `FlowSpec` 盘是**盘不到**它的，而它是要一起拆的。

⇒ **动手前必须再盘一次通用词**（见 §2 第八项）。这是这份清单里**唯一已知的盲区**，
不要跳过。

---

## §2 删除清单

### 第一项 · 整文件删除（1381 行）

| 文件 | 行数 |
|---|---|
| `src/octoever/agent/skills/prompt.py` | 726 |
| `src/octoever/agent/skills/staged.py` | 655 |

**保留不动**：`card.py`(247) · `uploaded.py`(866) · `zipguard.py`(416) ·
`frontmatter.py`(144) —— 这四份是**上传面**，本次一根手指都不碰。

### 第二项 · `agent/loop.py`（86 命中，本次最大的一处）

| 要拆的 | 锚点 |
|---|---|
| `_scenario_mount()` | `loop.py:851` |
| `_flow_mount()` / `_flow_mount_block()` | `loop.py:992`、`1022-1023` |
| `_drive_flow()` | `loop.py:1109-1162` |
| `_flow_step_at()` / `_flow_step_note()`（批 ⑦） | `loop.py:1165`、`1200-1208` |
| `_flow_spec_on_resume()` | `loop.py:1074` |
| `_forced_args_on_resume()` / `_apply_forced()`（批 17） | `loop.py:936`、`968-989` |
| 调用点：挂载三连 + 归因合并 | `loop.py:3196-3231` |
| 调用点：恢复路径 | `loop.py:3167-3181` |
| 调用点：每轮驱动 | `loop.py:3544` |
| 载荷两处 `frame["step"]/["steps"]` | `loop.py:500`、`526` |
| 快照 `flow` 键 | `loop.py:2536`（`_snapshot_payload`） |

### 第三项 · `skills/` 包内部瘦身

| 文件 | 命中 | 要做的事 |
|---|---|---|
| `skills/catalog.py` | 28 | 三份配额校验 → 只剩上传那一份；`max_ids` / `max_steps` 回吐去掉 |
| `skills/registry.py` | 10 | 合并表只剩上传那批（动手时确认对外导出面） |
| `skills/spec.py` | 8 | 只留上传要用的常量与 `version_label` |
| `skills/__init__.py` | 11 | 导出面瘦身 |

### 第四项 · 配置面

| 文件 | 命中 | 备注 |
|---|---|---|
| `utils/agent_config_store.py` | 22 | `scenario_block` / `flow_block` 两个方法；⚠️ **两个键本身留**（见 §3） |
| `agent/config_changes.py` | 3 | 批 14 的配置变更记录 —— 记录面要跟着去掉这两类键 |
| `api/schemas.py` | 2 | 请求/响应模型里那两个字段 |

### 第五项 · API 与消费面

| 文件 | 命中 |
|---|---|
| `api/routes_agent.py` | 15 |
| `agent/evaluation.py` | 10 |
| `agent/conversation_store.py` | 4 |
| `admin/agent_routes.py` | 3 |
| `agent/runner.py` | 2 |
| `agent/events.py` | 2 |

### 第六项 · 前端

| 文件 | 命中 | 要做的事 |
|---|---|---|
| `components/AgentConfigPanel.vue` | 11 | 「技能」组**整块重做**：删掉方案复选段（`:505`）与流程单选段（`:535-570`），只剩上传那一段 |
| `stores/app.js` | 2 | 两个配置字段 |
| `views/EvalView.vue` | 1 | 评估屏里的方案引用 |
| `checks/step2b_struct_check.js` | 15 | 钉着技能组的断言 + 变异 |
| `checks/agentconfig_render_smoke_check.js` | 6 | 同上 |
| `checks/eval_render_smoke_check.js` | 3 | 同上 |
| `checks/run_all.js` | 6 | `EXPECTED` 表 |
| `checks/README.md` | 14 | 编年史 + 那张表 |

### 第七项 · 数据与列 —— 🔴 **留，一行不动**

照**撤「技能」那次的先例**（代码全删，`e0f1a2b3c4d5` 迁移与 `tenants.skills` 列刻意保留）：

- `models/agent.py`（8+2 命中）的 `agent_turns.scenario_ids` 列 —— **留**
- `models/utilities.py`(3) / `models/agent_eval.py`(3) 的 DDL —— **留**
- `agent_config` 里已存的 `scenario_ids` / `flow_id` 值 —— **留**（读侧不再读）
- 旧快照里的 `flow` 键 —— **留**（读侧不再读）

⛔ **不写迁移去清**。理由同那次：清数据是**不可逆**的，而留着不读是零风险。

### 第八项 · 🔴 通用词下游（关键词盘不出来的那批）

| 要拆的 | 锚点 |
|---|---|
| 载荷 `step` / `steps` 两处 | `loop.py:492`、`500`、`526`、`1208` |
| 事件契约版本（两份常量**必须同改**） | `agent/events.py:45` 与 `frontend-agent/src/lib/agent-events.js:35`（现均为 `CONTRACT_VERSION = 4`） |
| TracePanel 显示「第 N 步 / 共 M 步」 | `components/TracePanel.vue:186`、`404-406`、`434-436` |
| ChatView 的 `roundSteps` | `views/ChatView.vue:1134-1136` |
| 配置面板流程行「N 步」 | `components/AgentConfigPanel.vue:561` |

⚠️ **这一项必须再扫一遍**：上面是本次扫到的，但不保证是全部 ——
任何"读了这两个键、但变量名里没有 flow/scenario"的地方都会漏。

### 第九项 · 测试

**整文件删除**：`test_agent_flows.py`(46) · `test_agent_flow_step.py`(4) ·
`test_agent_scenarios.py`(21) · `test_agent_param_defaults.py`(11) ·
`test_agent_scenario_attribution.py`(53)（归因列还在，但这套用例的主体随方案消失）

**要改**：`test_agent_config_api.py`(7) · `test_agent_skill_card.py`(7) ·
`test_agent_closed_loop.py`(5) · `test_agent_eval_routes.py`(4) ·
`test_agent_conversation_store.py`(3) · `test_agent_config_changes.py`(1) ·
`test_agent_eval_replay.py`(1) · `test_agent_pause.py`(1) · `test_mcp_ext_degrade.py`(2) ·
三个 alembic 迁移用例(2/1/2)

⚠️ 另有 `run_all.js` / `checks/README.md` / `ci.yml:97` **四处手抄计数**要同步 ——
**先实测再写，⛔ 别在旧串上加 delta**。

### 第十项 · 文档状态行（本仓纪律：部分过期比全过期更险）

这五份要各加一条状态行，指明其描述的机制**已于 2026-10-05 拆除**：

`docs/agent-scenario-design.md` · `docs/agent-flows-design.md` ·
`docs/agent-param-defaults-design.md` · `docs/agent-trace-step-display-design.md` ·
`docs/agent-skill-unification-design.md`（这份要另加：§「方案/流程降级为内置来源」的
路线**已被本决策取代**）

---

## §3 ⚠️ 一处必须显式记账的东西：**旧配置键的静默复活**

`agent_config` 里已经存着 `scenario_ids` / `flow_id` 的空间，删代码后：

- 读侧不再读 ⇒ **静默失效**（正确，在途任务也不受影响）
- 但**值还在**。前端拆掉那两段之后，管理员**看不见它们了**

🔴 **本仓对这件事有血的先例**：上传技能那次记过一条 ——「卸载**不改**空间侧名单 ⇒
真危险是**同 id 再传 = 静默复活**」（`uploaded-skill-tenant-reach`）。

⇒ 同型的风险在**将来**：若哪天方案/流程机制被加回来，这些空间会**静默地重新生效**
（管理员从没重新勾过）。两条路，动手前定一条：

- **A（推荐）**：R1 里**顺手清掉**存量配置里的这两个键 —— 一次性、可脚本化、可验证
- **B**：不清，但在本文档 + 那五份设计稿里**显式记一笔**："这两个键在存量配置里仍有值，
  将来加回机制会静默复活"

---

## §4 分批

| 批 | 内容 | 结束时的状态 |
|---|---|---|
| **R1 后端断链** | §2 第一~五、八项（后端侧）+ 第九项的后端用例 | 方案/流程**不再生效**，配置键与列**还留着** |
| **R2 前端拆组** | §2 第六、八项（前端侧） | 「技能」组只剩上传；步号显示与 `CONTRACT_VERSION` 处理完 |
| **R3 清尾巴** | §2 第九项尾巴（计数三处手抄同步）+ 第十项文档状态行 + §3 的 A 或 B | 全仓 grep 干净 |
| **R4（可选，单独）** | §3 B 若选了 B，这一批做清理 | — |

🔴 **R1 与 R2 之间不要插别的批**：后端停了、前端还在显示，中间态是**谎报**。

---

## §5 每批的验证（删东西比加东西更依赖装置）

**本仓纪律：每条"这里不该再有了"都必须配一条判据 + 红色变异** ——
否则**删不干净没有任何红灯**（删东西的失效形态恰恰是静默的）。

- **R1**：全量 pytest（`≥30` 处命中的用例改完）；`command grep -rn "scenario_ids\|flow_id" src/` 只剩"保留项"（§2 第七项）与本文档
- **R2**：结构检查**必须在 build 之前**；`npm run build` 后**产物必须入库**
- **R3**：三处手抄计数**实测后再写**；五份文档的状态行**当场 `command grep` 回读**

---

## §6 风险

| # | 风险 | 缓解 |
|---|---|---|
| 1 | **关键词盘点漏下游** | §2 第八项单列，动手前再扫一遍通用词 |
| 2 | **旧配置键静默复活** | §3 显式拍 A 或 B |
| 3 | **在途任务**：暂停中的任务快照带 `flow` 键，恢复时不再接流程 | 已知且可接受（任务能跑完，只是没有步号与流程约束）；⛔ 不要为此写迁移 |
| 4 | **删过头**：`card.py` / `uploaded.py` / `zipguard.py` / `frontmatter.py` 一行都不该动 | 本文档第一项已写明保留清单 |
| 5 | **批 14 配置变更记录**跟着少两类键 | 第九项已列；照实改 |
| 6 | `CONTRACT_VERSION` 两份常量**必须同改** | 第八项已列两处锚点；对不上会被 `agent-events.js` 当场认出 |

---

## §7 要你确认

1. §3 选 **A（顺手清掉存量键）** 还是 **B（留着 + 记账）**？—— 我倾向 A
2. §4 的 **R1/R2/R3** 分批认不认？R4 要不要留
3. §2 第七项"数据与列一行不动"认不认（沿用撤技能的先例）
4. 动手前要不要我**先跑一遍 §2 第八项的通用词扫描**，把清单补全再开工
