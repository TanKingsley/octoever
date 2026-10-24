# P2 · `crawl_run`：让对话触发一轮采集（设计方案）

> ✅ **状态：已施工**（2026-09-25，**未提交、未部署**）。§11 五条按建议全部采纳（4 除外）。
> 🔴 **施工记录见 §14**（含 15/15 后端变异 + 5/5 前端变异、6 处既有断言按新语义重写、
> 以及一条**我自己驱动脚本里的假红**）。施工前请先读 **§11** 与 **§13**。
> 上一批（闸门 A 放宽 + P1 `schema_reindex`）已施工**未提交**，见
> [`docs/archive/agent-write-tools-design.md`](agent-write-tools-design.md)（施工记录 §14）。
> 本稿是那份 §10 步 6、§12 第 4 条那个「待拍板」的答案的**展开**，不是它的重写 ——
> 凡两份文件冲突，**以本稿为准**（它核的是今天的代码）。

---

## §1 先说「不可替代性」（本仓铁律：新功能先答这个）

**用户原话（2026-09-25）**：「跑提取任务，爬虫任务，写入数据库等等，我都希望最终能实现的。」

**今天做不到吗？** 做不到。②面今天只有 `sources_list` / `crawl_quota` 两个**读**工具 ——
用户说「帮我跑一轮 XX 采集源」，模型只能回答「请你去『爬虫采集』界面点一下」。

**别的路走不通吗？**

| 替代路 | 为什么不够 |
|---|---|
| ①面 `octoever_crawl_run` | 它服务的是**外部 MCP 客户端**（Claude Code 之类），不是本产品的对话屏。对话屏的用户不会去配 MCP |
| 让模型教用户去界面点 | 这正是今天的行为，也就是用户提这个需求的原因 |
| 新开一个「采集」专用端点 | ⛔ 那是第二套闸门栈（脱敏 / 审计 / 模块 / 角色各存一份），本仓已记过账 |

⇒ **②面是唯一的路，而工具是它唯一的形式。**

⚠️ **诚实的那一面（必须写进评审）**：这条能力的**收益是「省一次点击」**，
代价是「把一台**不可撤销的配额燃烧器**接进了对话」。它不像 `schema_reindex`
（从数据源可重算、不烧配额、不打外部站点）。本稿后半段的保守设计
（强制人工批准、描述里逼模型先报源名、409 不重试、`replayable=False`）
全都是为这一条服务的 —— **如果评审时觉得代价大于收益，正确的结论是「不做」**，
而不是"做个不弹确认的简化版"。

---

## §2 已核实的实现事实（逐条带证据，不凭原稿 §4.2）

### 2.1 端点：`crawl/routes.py:897 POST /api/v1/crawl/sources/{source_id}/run`

| 事实 | 证据 |
|---|---|
| 🔴 **不阻塞请求**（后台跑、秒回 run_id） | 路由 docstring `:899`「（不阻塞请求）」；①面 description「后台执行、立即返回 run_id」 |
| 角色闸门 `editor+` | `:905 _require_role(request, "editor")` |
| 源不存在 ⇒ **404** | `:910` |
| 非「已批准 + 已启用」⇒ **400** | `:911-912` |
| 配额耗尽 ⇒ **429**，文案自带下一步 | `:915-918`；`runner.py:191`「每日抓取配额已用尽（N 页剩余），请明日再试或调整配额」 |
| 同源已在跑 ⇒ **409** | `:919-922` |
| 查询参数 `fetch_limit: int \| None = None` | `:898` —— **0 ≠ 未传**（0 = 跳过源级配置、直接回全局默认） |
| 响应体 | `:924` `{"status":"started","id":…,"fetch_limit":…,"run_id":…}` —— 🔴 **409/429 的响应体里没有 `run_id`**（见 §7 发现三） |

### 2.2 🔴 它**非幂等**，而且理由比原稿写的更强

原稿 §4.2 只说「MCP 侧 E22 已钉死 `idempotentHint=False`」。实际机制（已逐行核过）：

- **同源并发守卫只挡"那一轮真的还在跑"**：进程内快检 `runner.py:205-207`
  （`_run_state` 里 `running` ⇒ 抛「该采集源正在抓取中，请稍候」）+ 跨进程 `_RunLease`
  （`:213-216`，抢不到锁 ⇒ 「正在抓取中（或分布式锁暂不可用），请稍候」）。
- **它不是"返回同一个 run"，是拒绝**；而 `find_active_run` 的命中被当成**崩溃残留接管**
  （`:222+`），不是复用。
- ⇒ **连发两次（第一次已跑完）会真的起第二轮采集，真的再烧一次配额。**

⚠️ **第二条 409 文案的语义不是"有人正在跑"** —— 分布式锁不可用时也是这一条，
即「**无法保证单飞，所以拒绝**」。模型照字面理解会说成「已经有人跑着了」，而事实可能是
锁服务故障。本稿不为此新增分支（那要改 `crawl` 模块），只在 description 里写成
「稍后再试或告诉用户上一次可能还在跑」，**不把两种原因说成一种**。

### 2.3 ②面**已经**有进度可见性 —— 所以不需要新增读工具

`tools.py::_source_line`（`sources_list` 的每一行）**已经**在
`run_state.running` 为真时输出「正在采集」。⇒ 409 之后的诚实引导是
**`sources_list`**，不是新增一个 `crawl_status`。

🔴 **这正是不能直译 ①面文案的地方**：①面那句「改用 `octoever_crawl_status(run_id)` 查询进度」
在②面**没有对应物**（`MODULE_BUILTINS["crawl"]` 只有 `sources_list` / `crawl_quota`）。
原稿 §4.2 说「MCP 那句写得好，可直译」—— **那一句是错的**，本稿 §4 给出改写版。

### 2.4 插入点（全部已核，**不需要**任何新端点 / 新配置 / 新迁移）

| 位置 | 现值 | 变成 |
|---|---|---|
| `TOOL_REGISTRY`（`tools.py`） | 10 个 | + `CRAWL_RUN` |
| `build_tools` 的 crawl 档（`tools.py:1269-1270`） | `[SOURCES_LIST, CRAWL_QUOTA]` | + `CRAWL_RUN` |
| `TOOL_TIMEOUT_SETTING` | 10 条 | + `"crawl_run": "agent_tool_loopback_outer_timeout"` |
| `_INNER_TIMEOUT_SETTING`（`loopback.py`） | 只有 `schema_reindex` | **不动**（见 §3 D4） |
| `frontend-agent/src/lib/tool-labels.js` | —— | + `crawl_run: '跑一轮采集'` |
| 门户 chip / 空间停用表 / `ToolsView.vue` | —— | **零改动**（`space_toggleable` 与写操作第四态已经在了） |
| 🆕 `mcp/errors.py` | 无 400 分支；409 文案含假 run_id | §11.1 / §11.2 |
| 🆕 `api/routes_agent.py:786` | 剥 `grant_id` 的字典推导式 | + `replayable`（§11.3） |
| 🆕 `frontend-agent/src/components/TaskCard.vue` | `:30` tooltip / `:39` 说明无条件写「不可撤销」 | 按 `replayable` 分两档（§11.3） |

### 2.5 已有的两条护栏会自动覆盖它（上一批的机制成立）

- `space_toggleable` = `readonly or (needs_approval and write_op in WRITE_OPS)`
  ⇒ 只要两条钥匙齐，**装配、门户 chip、左栏目录三处同时**认它（**同一份判据**）。
- `test_registry_write_tools_all_pass_the_approval_gate` 逐条核注册表
  ⇒ **不需要**为它新增注册表级用例（它自动被覆盖）。✅ 这是上一批设计的红利。

---

## §3 设计决定（逐条给理由 + 被否掉的替代方案）

**D1 · 走回环，不直调。** 与 P1 同因：直调 `crawl/runner.py::launch_run` 会绕开
**脱敏 / 审计 `_log(request,…)` / 模块闸门 / 角色校验**四道全在路由里的东西。
⚠️ 本次审计尤其重要 —— 这是一次**真实打第三方站点**的动作。
**否掉**：直调（少一次 HTTP，代价是四道闸门各存一份）。

**D2 · `replayable=False`（显式写，不靠默认）。** `registry.py::ToolSpec.replayable`
默认就是 `False`，但本仓纪律是**每个工具显式声明**（`tests/test_agent_control.py` 有专门用例）。
`False` 的语义（已核 `loop.py:829-837`）：调用**在途**时被平台暂停/关机打断 ⇒ 那一行落
`interrupted_unknown` ⇒ **恢复时不重放**，模型被告知「结果未知」。对 crawl_run 这是**唯一正确**的取值 ——
重放 = 再起一轮采集、再烧一次配额，而模型会把它读成"成功"。
**否掉**：`replayable=True`（那是**双写**，见 `docs/archive/agent-write-tools-design.md` §7.2）。

**D3 · `needs_approval=True` + `write_op="create"`。**
`write_op` 是**准入标签**（决定能不能装配），不是语义分类；`crawl_run` **创建**一行
`crawl_runs` 任务 ⇒ `create`。⚠️ 真正管住它的是 `needs_approval`，不是这个标签 ——
本稿不因为它"只是 create"就放松任何东西。
**否掉**：不加 `needs_approval`（那它根本装配不上 —— 两把钥匙缺一，`space_toggleable` 直接不装）。

**D4 · 🔴 不新增超时档。** 与 P1 的关键区别：那个端点是**同步阻塞**的（所以要 120s/150s），
而这个端点**秒回**（§2.1 第一行）⇒ 沿用 `agent_tool_loopback_outer_timeout`（40s，外层）
配 `agent_tool_loopback_timeout`（30s，内层）。**外层仍严格大于内层**这条不变式自动成立。
**否掉**：照抄 P1 加一档（凭空多一个没有理由的例外，正是 `config.py` 反复警告的那种）。

**D5 · 🟡 `fetch_limit` 要不要暴露给模型 —— 见 §11 拍板项 1。** 本稿倾向**暴露**、
且镜像①面那条「0 = 未指定」纪律（`> 0` 才发）。
⚠️ 反方理由也真实：让模型按 `fetch_limit` 决定"抓多少"＝让**模型**决定烧多少配额。
端点已把值钳到全局配置上限（`runner.py::resolve_fetch_limit`），所以是有界的，但**不是无害的**。

**D6 · 409 / 429 的引导写在 `description` 里，⛔ 不动 `mcp/errors.py::_NEXT_STEP`。**
那张表按 `("octoever_crawl_run", 409/429)` 建键，②面传的是**裸名** `"crawl_run"`
⇒ 查不到 ⇒ 模型拿到的是通用文案（没有"不要重试"、没有指路）。两条修法：
- ✅ **本稿取的路**：把引导写进 `description`（它每一轮都在模型上下文里，比错误文案更早生效）。
- ⛔ 否掉：改 `_NEXT_STEP` 的键/加②面键 —— ①面文案里那几个**工具名**（`octoever_crawl_status` /
  `octoever_crawl_quota`）在②面全都不存在，照抄就是第二份翻译、且**内容还是错的**（§2.3）。

**D7 · 归属模块 `crawl`，工具名 `crawl_run`（裸名）。** 与 `sources_list` / `crawl_quota` 一致；
⛔ 不叫 `run_crawl` / `crawl_start`（"归哪个模块"问的是这个能力属于谁）。
⚠️ `_NEVER_ASSEMBLED` 哨兵表（`tests/test_agent_tools.py:252`）里**没有** `crawl_run` —— 它拦的是
**任意 SQL / 删 / DDL** 的形态，本条是有边界的具体能力。

**D8 · handler 只打**一次**回环，不为了拿源名再调 `sources_list`。**
理由不是省一次调用：第二次调用**失败**时，handler 只能报"失败"，
而**那一轮采集其实已经真的启动了** —— 「已启动但我说不出来」是最坏的输出。
⇒ 结果里带 `id` 与 `run_id`；**源名由模型自己说**（它调之前刚列过源，见 §4）。
**否掉**：handler 内先查名字（引入"报失败但已发生"的窗口）。

**D9 · 零迁移、零新端点、零新配置。** HITL 的表已经在了（`bb22cc33dd44`）；
本批只碰工具层 + 前端一个 label。

---

## §4 交付物：`description` 与 `input_schema` 全文（本批的核心）

```python
CRAWL_RUN = ToolSpec(
    name="crawl_run",
    description=(
        "【写操作】立刻对指定的采集源跑一轮采集，后台执行、立即返回 run_id，不等抓完。"
        "⚠️ 这是**不可撤销**的操作：会真实访问第三方站点，并消耗当日采集配额"
        "（配额只减不增，重发一次就是再烧一次）。\n"
        "调用前必须做两件事："
        "① 用 sources_list 确认这个源**存在**、并记住它的**名字**，source_id 不要凭印象编；"
        "② 在回答里**写明你要跑的是哪一个源**（用那名字），"
        "让用户能在确认框弹出前核对是哪个源。\n"
        "只对「已批准且启用」的采集源有效（否则 400）；源不存在 404。\n"
        "同一源已有一轮在跑时返回 409 —— **不要重试**：用 sources_list 看该源是否标着「正在采集」，"
        "并如实告诉用户上一次可能还在跑（也可能是平台暂无法保证单源串行，稍后再试）。\n"
        "当日配额用尽返回 429 —— **重试无用**（次日才重置），可用 crawl_quota 看用量。\n"
        "⚠️ 需要 editor 及以上角色；角色不够或模块未开通会返回 403 —— "
        "那是**权限问题、不是平台故障**，如实说，别换个说法重试。\n"
        "fetch_limit 留空（或 0）＝沿用该采集源自己配置的单轮抓取条数（**推荐留空**）；"
        "只有用户明确要求临时覆盖时才传正数。"
    ),
    input_schema={
        "type": "object",
        "properties": {
            "source_id": {
                "type": "string",
                "description": "采集源 id，取自 sources_list 的输出（形如 src_xxxx）",
            },
            "fetch_limit": {
                "type": "integer",
                "default": 0,
                "description": "单轮抓取条数上限。0 或留空 = 沿用该源的自身配置（推荐）",
            },
        },
        "required": ["source_id"],
    },
    readonly=False,
    handler=_crawl_run,
    replayable=False,      # 🔴 D2：非幂等，重放 = 再烧一次配额
    needs_approval=True,   # 🔴 D3：每一次都要人点头
    write_op="create",
)
```

**handler 的形状纪律（照 `_schema_reindex` 逐条对）**：

| 情况 | 输出 |
|---|---|
| 回环失败（含 403/404/400/409/429） | 直接回 `str(data)` —— 那已经是**给人看的中文**（`loopback._explain`）。⛔ **绝不再包一层"调用失败"** |
| 200 但**不是 dict** | 「采集启动接口返回了无法识别的格式，**无法确认这一轮是否已启动**。请如实告知用户去「爬虫采集」界面确认。」 |
| `status != "started"` | ⛔ **不许当成功**：「接口返回了预期外的状态（…），**无法确认是否已启动**」 |
| `run_id` 缺失/非数字 | 同上（🔴 「已启动」这句话必须由 `run_id` 的存在**证明**） |
| 正常 | 「已开始采集：源 `id`，本轮单轮抓取条数 N（沿用源配置/临时覆盖），任务号 run_id=…。抓取在后台进行，稍后可在「爬虫采集」界面看进度。」 |

⚠️ **`fetch_limit` 的 0-规则**：照①面 `mcp/server.py:404-410` 的写法 ——
`if int(args.get("fetch_limit") or 0) > 0: params["fetch_limit"] = …`。
**宁可少发一个参数，也不要把 0 发出去**（发出去 = 悄悄替用户忽略他在源上设的单轮条数）。

---

## §5 非幂等的中断语义（三种场景，分别落到哪一行）

| 场景 | 机制（已核） | 结果 |
|---|---|---|
| 调用**在途**时平台暂停 / 关机排干 | `loop.py:849-852`，`spec.replayable=False` ⇒ 落 `interrupted_unknown` | **不重放**；恢复时模型收到「结果未知，不要假定它没发生」（`:829-837`） |
| 调用**之前**被人拒绝 | `_prepare_resume` 分支 `loop.py:751-757` ⇒ `skipped` | 模型收到「工具 X 被用户拒绝」（`_MSG_REJECTED`） |
| 调用**之前**被人批准 | `_prepare_resume` 分支 `loop.py:743-750` ⇒ 走 `_run_one_tool` **恰好一次** | 端点被调 **1 次**（⚠️ 这条路径**不经过** `_race_tool_call`，所以批准后的执行不在"调用中暂停"的窗口里） |

⛔ **本批不做**：给 `interrupted_unknown` 加"自动查证"（比如恢复时自动列一次源看有没有在跑）。
它看起来贴心，实际是把一次**不可知的副作用**猜成已知 —— 与那条状态存在的理由直接冲突。

---

## §6 HITL 接线（本批的真价值，与 P1 同一套）

已核的链：`loop.py:1198`（`controllable and _needs_approval`）→ `_stop_for_approval`
（`:951`：**先落待决行 → 再把 `decision_id` 写进这一行 → 再 `_Paused`**，顺序是契约）
→ 前端 `GET /tasks/{id}` 的 `pending_decisions`（`routes_agent.py:785`，
🔴 **`grant_id` 被剥掉**；`args` 以**不可信文本**下发）→ 批准/拒绝
（`routes_agent.py:987` / `:1001`）→ 恢复时 `_prepare_resume` 处置。

🔴 **两道前置，缺一整个闸门是死的**（与 P1 同）：

1. `controllable = bool(task_id and store is not None)`（`loop.py:1082`）
   ⇒ **降级路径（`task_id=""`）上 `needs_approval` 完全不生效** ⇒ 质检那条路径能**无确认直接烧配额**。
   本仓已登记（`agent-write-tools-design.md` §7.1），本批**不改**，但风险等级从"理论"升到"真的会花钱"。
2. 待决表来自迁移 `bb22cc33dd44` —— **至今没跑过** ⇒ 表不存在 ⇒ `add_decision` 失败 ⇒
   `ApprovalUnavailable`（fail-closed，整轮失败）。⇒ **施工可做、人工冒烟必卡**。

⚠️ **待决卡片上只有 `{"source_id": "src_xxx"}`，平台不查名字**（`add_decision` 只存 `args`）。
⇒ 用户批准时看到的是一个 **id**。缓解 = §4 的第②条要求（模型必须在自己那句话里报源名，
而那句话就在卡片上方）；根治 = 展示层按 id 反查名字（**跨模块，本批不做**，登记在 §12 待办）。

---

## §7 三条**新发现**（核代码时冒出来的，原稿都没有）

**发现一 · ①面 `_NEXT_STEP` 的 409 引导教模型索取一个不存在的字段。**
`mcp/errors.py:45-49` 写着「改用 `octoever_crawl_status` 查询那次采集的进度
（**响应体里会带 run_id，直接用它**）」。而 `routes.py:919-922` 抛的是
`HTTPException(409, detail=str(e))` —— 响应体只有 `{"detail": "该采集源正在抓取中，请稍候"}`，
**没有任何 run_id**（那一轮的活动 run_id 在**另一个进程**手里，这一侧根本不知道）。
⇒ 这是本仓方法论点名的**假描述**（「贴不出那行就别写」）。
**本批不静默改①面**（§13「不动①面」是上一批的拍板）⇒ 列为拍板项 2。

**发现二 · `map_status` 没有 400 分支。**
`mcp/errors.py:57-95` 有 401/403/404/409/422/429/5xx，**没有 400**
⇒ 落到最后那句「调用失败：{tool} 返回了**意外的状态码 400**」。
而「源未批准/未启用」是一次**完全正常**的业务拒绝，说成"意外"会让模型以为平台出了毛病。
🔴 这条**同时命中 P1**（`schema_reindex` 的 400 也一样）。⇒ 拍板项 3。

**发现三 · ②面拿不到 ①面那两条"别重试"的引导**（机制见 D6）。
不是漏配，是**键的名字空间不同**（①面 `octoever_*` / ②面裸名）。
本稿的处置是写进 `description`；⚠️ 代价要说清：**错误文案里的引导比 description 晚生效**
（description 在每轮的请求里，模型每次都看得到；错误文案只在那一次返回后出现）。

---

## §8 会改到的既有断言（6 处，**语义变了不是删断言**）

| # | 文件:行 | 现在 | 改成 |
|---|---|---|---|
| 1 | `tests/test_agent_tools.py:73` | `MODULE_BUILTINS["crawl"] = ["sources_list","crawl_quota"]` | + `"crawl_run"`（**顺序 = `build_tools` 插入顺序**） |
| 2 | `tests/test_agent_api.py:118` | `count == 10` | `11` |
| 3 | `tests/test_agent_api.py:120` | 非只读清单 `== ["schema_reindex"]` | `["schema_reindex", "crawl_run"]` |
| 4 | `tests/test_agent_config_api.py:158/179/180` | `9` / `8` / `10` | `10` / `9` / `11` |
| 5 | `tests/test_agent_control.py:475` | `test_builtin_tools_declare_repeatability_explicitly` 断言**每个**内置工具 `replayable is True` | 🔴 **语义变了**：改成**两类**都要显式声明 —— 只读工具必须 `True`；**写工具必须与它的端点幂等性一致**，`crawl_run` 必须 `False` |
| 6 | `tests/test_mcp_ext_degrade.py::_BUILTIN` | 10 个名字 | + `crawl_run` |

⚠️ **第 5 条是本批唯一一条"世界观变了"的断言**：上一批之后"内置工具全可重放"仍然成立
（`schema_reindex` 幂等），`crawl_run` 是**第一个不可重放的内置工具**。
⛔ 不许把它降级成 `if name == "crawl_run"` 的白名单 —— 那等于把这条不变式删了。
**正确写法**：只读 ⇒ `replayable is True`；非只读 ⇒ **必须显式且与端点语义一致**（`schema_reindex=True` / `crawl_run=False`，逐名点出）。

✅ **不需要改**的（上一批机制的红利，逐条核过）：
`test_registry_write_tools_all_pass_the_approval_gate` ·
`test_build_tools_gate_needs_both_keys` · `test_timeout_table_covers_every_registered_builtin`
（由注册表推导）· `test_outer_timeout_strictly_exceeds_the_inner_one`（同上）·
`_CATALOG_BUILTINS` 相关的门户 chip 用例（同样由注册表推导）。

---

## §9 验证（本仓铁律：没红的用例是空用例）

命令：`PYTHONPATH=src .venv/bin/python -m pytest <file> -q --no-cov`（**`--no-cov` 必须**）。

### 9.1 头条：**批准之前，那个端点一次都没被调到**

照 `tests/test_agent_loopback.py` 的既有写法 —— `monkeypatch.setattr(loopback.httpx, "AsyncClient", …)`
换上一个**把请求记进 `calls`** 的假客户端（⚠️ 本仓**不用 `respx`**，别引新依赖）：

- `crawl_run` 被调用 ⇒ 任务转 `waiting_human` + `pending_decisions` 里有 `pending` 行 +
  该步是 `STEP_AWAITING` + **`calls == []`**（端点零次）；
- 批准 ⇒ `calls` **恰好 1 条**，且 method/path/params 正确；
- 拒绝 ⇒ `calls == []`，且模型收到的那句话含「被拒绝」；
- 🔴 **`replayable=False` 的后果**：构造一次 `interrupted_unknown` 的恢复
  ⇒ **`calls` 里没有重放**（这条就是双写闸门）。

### 9.2 逐条变异（每条都要能打红，**变异本身必须先合法**）

| # | 变异 | 期望红 |
|---|---|---|
| 1 | `CRAWL_RUN.needs_approval` 改 `False` | 注册表准入那条（`test_registry_write_tools_all_pass_the_approval_gate`） |
| 2 | `CRAWL_RUN.replayable` 改 `True` | §8 第 5 条 + 9.1 最后一条 |
| 3 | `write_op` 改 `"delete"` | `WRITE_OPS` 那条 |
| 4 | handler 把 `fetch_limit=0` 发出去 | 「0 = 未指定」那条 |
| 5 | handler 在非 200 时编一句"已启动" | 「绝不把失败说成成功」那条 |
| 6 | handler 在 `run_id` 缺失时仍说"已启动" | 同上（**与 5 分开**：两条不同的谎） |
| 7 | description 里删掉「不要重试」（409） | description 契约那条（**按句点名断言，不是 `in` 一个词**） |
| 8 | description 里删掉「editor 及以上角色」 | 同上（§7.3 那条：403 必须能被说成权限问题） |
| 9 | `build_tools` 的 crawl 档不挂 `CRAWL_RUN` | 装配那条 |
| 10 | `TOOL_TIMEOUT_SETTING` 漏掉 `crawl_run` | 超时表覆盖那条 |
| 11 | §11.1：把①面 409 文案改回带「响应体里会带 run_id」 | 文案契约那条 |
| 12 | §11.2：删掉 `map_status` 的 400 分支 | 400 那条（⚠️ 必须**先确认**该变异落到「意外的状态码」那句上，见下） |
| 13 | §11.3：`pending_decisions` 不送 `replayable` | 「缺失 ⇒ 按不可撤销」那条 |
| 14 | §11.3：认不出的工具名回 `True` | fail-closed 那条（🔴 **这条最有价值** —— 说轻了 = 让用户对着真·不可撤销的调用闭眼点批准） |

⚠️ **第 7/8 条不要写成 `assert "不要重试" in desc`** —— 那种断言在"整段被替换成别的文案"时
仍然是绿的。**按句点名**（本仓在 P1 上刚踩过这个：一条 `or` 写法把 0 张表的变异放过去了）。

### 9.3 定向回归

`test_agent_*`（全部）· `test_mcp_ext_*`（全部）· `test_module_routes_coverage.py`。
⚠️ **既有红（非本批）**：`test_model_pool.py` 与 `test_extraction_hardening` **同跑必红**。

### 9.4 人工冒烟（🔴 依赖用户重启 :8000 + **迁移已跑**）

① 问「帮我跑一轮『XX』这个采集源」⇒ 应出现**待决卡片**（不是直接执行），
   且模型那句话里**写着源名** ⇒ 批准 ⇒ 回「已开始…run_id」⇒ 去「爬虫采集」界面确认真在跑；
② **趁在跑**再问一次同一个源 ⇒ 应回 409、**不重试**、并改用 `sources_list` 说明"上一次还在跑"；
③ 用 **viewer** 账号问 ① ⇒ 应回「你的角色不够」而**不是**"平台故障"；
④ 停用 `crawl_run` ⇒ 对话里模型看不见它（验闸门 A 与停用表同源）；
⑤ 超管门户的「内置工具」chip 里**应出现**「跑一轮采集」且**能停用**（零前端改动）。

---

## §10 风险（🔴 产品风险在工程风险**之前**）

### 产品风险

1. 🔴 **烧错源**。模型拿错 `source_id`（用户说「那个政府网站」而空间里有三个）⇒
   **不可撤销地**打第三方站点 + 烧配额。缓解有四层，但**没有一层是"拦住"**：
   ① 每次强制人工批准；② 描述要求先列源、并在答复里写明源名；
   ③ 卡片上方就是模型那句话（用户能核对）；④ 409/400 不重试。
   ⚠️ **剩下的空洞**：待决卡片本身**只有 id**（§6 末）—— 一个不看上文、直接点"批准"的用户
   等于闭眼签字。⇒ 这是本稿最大的未解产品风险，**登记在 §12**。
2. 🔴 **一次对话烧光当日配额**。模型可以连续对不同源发多次调用（每次都要批准，但批准是廉价的）。
   本稿**不加**节流：每次批准**已经**是一道人工闸，再叠一层"每会话最多 N 次"就是
   第二道镜像策略（本仓不主张）。⇒ 但要如实说：**"批准疲劳"是这个设计真实的失效模式**。
3. 🔴 **批准疲劳 / 狼来了**（与上一批共振）。`schema_reindex`（幂等、非破坏）也弹确认
   ⇒ 用户会开始闭眼点"批准"，而这正是①面拒绝对 `schema_reindex` 挂确认的理由
   （`mcp/server.py:119`）。加上 `crawl_run`（**真的**不可撤销）之后，
   两种确认长得**一模一样** ⇒ 训练出的那个反射会用在真正危险的那一个上。
   ⇒ 与 `agent-write-tools-design.md` §12 第 7 条是**同一个问题的两面**，建议**一起拍**。
4. **审计里分不出"模型触发"与"人点按钮"**。`fetch_json` 带了
   `X-Octoever-Agent-Tool` 头，但 `crawl` 侧的 `_log(request, …)` 读的是**自己的**请求上下文
   ⇒ 落库的是「提问者发起的立即抓取（trigger=manual）」，与界面上点按钮**同形**。
   本批**不解**（改 `crawl` 的日志是另一个模块），如实登记：事后无法区分是谁按的。
5. **模型把 409 说成"平台坏了"**：缓解 = §4 description 逐句写明；残留风险 = 模型不读描述（无法根治）。

### 工程风险

6. 🔴 **降级路径（`task_id=""`）上确认闸门整体不生效**（§6 第 1 条）⇒ 那条路径能无确认烧配额。
   既有登记，本批不放宽也不修。
7. 🔴 **迁移 `bb22cc33dd44` 没跑 ⇒ 整个 HITL 是死的**：待决行写不下去 ⇒
   `ApprovalUnavailable` ⇒ 整轮失败。**fail-closed 是对的**（总比无确认执行好），
   但症状是"问答直接失败"，排障时容易被当成 agent 坏了。⇒ 冒烟前必须先跑迁移。
8. **外层 40s 超时会取消在途请求** —— 本端点秒回，实际不会触发；但若哪天它变成阻塞式
   （比如改成"等这一轮跑完"），**必须同时**给它配一档（照 P1 的 120/150）。
   本条写进代码注释，不许只留在文档里。
9. 6 处既有断言的连带修改（§8），其中第 5 处是**语义级**的。

---

## §11 拍板结果（2026-09-25）

用户原话：「**那么就按照你的建议来改一版呗**」⇒ 下表五条**全部按建议采纳**，
其中 1/2/3/5 进入本批范围，4 保持「本批不做」。

| # | 事项 | 结论 | 落到哪 |
|---|---|---|---|
| 1 | `fetch_limit` 要不要暴露给模型 | ✅ **暴露**，镜像①面的「0 = 未指定」 | §4 schema + §4 handler 的 `> 0` 闸 + §9.2 变异 4 |
| 2 | 🔴 ①面 `_NEXT_STEP` 那句假 run_id | ✅ **就地修**（删「响应体里会带 run_id，直接用它」，改成指路 `octoever_crawl_status`） | §11.1 |
| 3 | `map_status` 加 400 分支 | ✅ **加**（⚠️ 顺带修好 P1 的 `schema_reindex`） | §11.2 |
| 4 | 待决卡片显示源名 | ⛔ **本批不做**（跨模块展示层；先定「按 id 反查名字」归谁） | §12 待办 |
| 5 | 确认文案：区分「不可撤销」与「幂等可重放」 | ✅ **做**（卡片按 `replayable` 分两档文案） | §6.5 |

### 11.1 ①面 409 文案修正（拍板项 2）

`mcp/errors.py:45-49` 现文：

> 该采集源已有一轮采集正在进行中（同源并发守卫）。**不要重试**，改用
> `octoever_crawl_status` 查询那次采集的进度（**响应体里会带 run_id，直接用它**）。

🔴 后半句是**假的**：`crawl/routes.py:919-922` 抛的是
`HTTPException(409, detail=str(e))` ⇒ 响应体只有 `{"detail": …}`，
**没有任何 run_id**（活动 run 的 id 在**另一个进程**手里，这一侧根本不知道）。

**改法**：删掉那个括号，改成「改用 `octoever_crawl_status` 查询**活跃中**的那一轮
（不带 run_id 时它回最近一条）」—— ⚠️ **落地前必须先核 `octoever_crawl_status` 的真实签名**：
若它要求 `run_id` 必填，那这一句就**不能这样改**（会变成第二句假描述），
正确的改法是直接删掉整个括号、只留「改用 `octoever_crawl_status` 查看」。

⚠️ 这是本批唯一一处**碰①面**的改动，且限这**一行文案**：不碰工具集、不碰注解、不碰 `tools/list`。

### 11.2 `map_status` 的 400 分支（拍板项 3）

`mcp/errors.py:82-95` 今天有 401/403/404/409/422/429/5xx，**没有 400** ⇒ 落到最后那句
「调用失败：{tool} 返回了**意外的状态码 400**」。

**改法**（插在 404 之前，与既有顺序一致）：

```python
if status == 400:
    return f"调用失败：请求被拒绝（400）。{detail or '参数或当前状态不允许这次调用'}。"
```

🔴 **为什么不带「重试无用」**：400 有两种来源 —— 「参数不合法」（改参数就能过）
与「当前状态不允许」（如源未批准，改了参数也没用），**API 的 detail 分得清、这一层分不清**
（与 403 那条注释同一条纪律：不在这里猜）。⇒ 只说事实，把 `detail` 原样带出去。

### 11.3 §6.5 确认卡片分两档（拍板项 5）

**问题**（与 `agent-write-tools-design.md` §12 第 7 条同一题）：卡片今天**无条件**写
「批准之后这条调用会真的发出去，且**不可撤销**」（`TaskCard.vue:30` 的 tooltip 与 `:39` 的说明）。
而 `schema_reindex` 是**幂等**的 —— ①面 `mcp/server.py:119` 对同一个能力**刻意不弹**确认，
理由正是「加上只会训练用户闭眼点确认」。⇒ 同一个能力两边口径相反，
而**训练出来的那个"闭眼点批准"反射，最终会用在真的不可撤销的那一个（`crawl_run`）上**。

**方案：把 `replayable` 送到卡片上，文案分两档。**（⛔ 不是"取消确认"——
`needs_approval` 仍然一律为 `True`，那是闸门的结构要求，见 §3 D3）

| 档 | 判据 | 文案 |
|---|---|---|
| **不可撤销**（默认 / 未知） | `replayable` 不是 `True` | 保持今天这句 |
| **幂等可重放** | `replayable is True` | 「批准之后这条调用会真的发出去。这是**幂等**操作：重复执行结果相同，不会造成额外影响。」 |

🔴 **默认必须是"不可撤销"那一档**（fail-closed）：`replayable` 缺失 / 工具名不认识 /
解析失败，一律按不可撤销显示。**说轻了**的后果是用户以为可以随便点，
而真实后果是又烧一次配额 —— 比"说重了"坏得多。

**怎么解析（不写迁移）**：在 `routes_agent.py::get_task`（`:786` 那个剥 `grant_id` 的
字典推导式）里逐行补一个 `replayable` 字段：
- 内置工具（`TOOL_REGISTRY` 里有）⇒ `spec.replayable`，**代码常量、不会变**；
- 外部能力包（`mcp__*`）⇒ 该 skill 配置里的 `replayable`（`_norm_skill` 已归一化）；
- 认不出来 ⇒ **`False`**。

⛔ **不把它落进 `agent_task_decisions`**（那要新写一列 = 一条迁移），
理由：`replayable` 对内置工具是常量、对外部能力包是配置，**读时解析足够**；
而落库只多出一条"什么时候写的、之后改没改"的歧义。

⚠️ **诚实边界**：若平台在任务挂起期间改了那个外部能力包的 `replayable`，
卡片文案可能与该次执行**当时**的取值不同。**本批接受**（内置工具不受影响，
而外部能力包的 `replayable` 默认是 `False` ⇒ 往安全的方向偏）。

---

## §12 本批**不做**（诚实清单）

- ⛔ **不做提取（P3）** —— 仍卡在 R5（提交端点无幂等，`agent-write-tools-design.md` §4.3）
- ⛔ **不做写 SQL（P4）** —— 仍等 §8.3 那三条拍板
- ⛔ **不加节流**（每会话 N 次之类的镜像策略，理由见风险 2）
- ⛔ **不给 `interrupted_unknown` 加"自动查证"**（§5 末）
- ⛔ **不动 `crawl` 模块的任何一行**（含它的 `_log` 审计缺列，风险 4）
- ⛔ **不动①面的其他任何东西**（拍板项 2 只改 `_NEXT_STEP` 那一行文案：
  不碰工具集、不碰注解、不碰 `tools/list`）
- 🔴 **不取消任何一次确认**（拍板项 5 只改**文案分档**；`needs_approval` 仍然一律 `True`）
- ⛔ **不做待决卡片显示源名**（拍板项 4；跨模块的展示层改动，先定「按 id 反查名字」归谁）
- ⛔ **不新增读工具**（`sources_list` 已能看见「正在采集」，§2.3）
- ⛔ **零迁移 / 零新端点 / 零新配置档**

---

## §13 施工顺序（每步可回退）

| # | 动作 | 之后 pytest | 前置 |
|---|---|---|---|
| 0 | 基线：`test_agent_*` 全绿 | 全绿 | — |
| 1 | `TOOL_TIMEOUT_SETTING` + `CRAWL_RUN` 规格 + `_crawl_run` handler + 注册表 + `build_tools` crawl 档 | 新用例先红后绿 | 拍板项 1 |
| 2 | §11.1 ①面 409 文案（⚠️ **先核 `octoever_crawl_status` 的签名**）+ §11.2 `map_status` 400 分支 | 各自先红后绿 | — |
| 3 | §11.3 卡片分档：`routes_agent.py` 送 `replayable` + `TaskCard.vue` 两档文案 | 后端用例先红后绿 | — |
| 4 | §8 那 6 处既有断言**按新语义**重写 | 全绿 | 1 |
| 5 | 变异验证（§9.2 十条 + §11 三条各自的变异，全部打红；`/tmp` 备份逐字节还原，⛔ **绝不 `git checkout`**） | — | 2–4 |
| 6 | 前端一行 label + `npm run build` + **点名提交** dist | — | 3、4 |
| 7 | 人工冒烟（§9.4） | — | **用户重启 :8000** + **`alembic upgrade head`** |
| 8 | 设计文档收口（`agent-write-tools-design.md` §10 步 6 / §12 第 4・7 条改状态） | — | 7 |

✅ **每步可单独回退**；1–6 全都**不依赖** :8000 重启（用例纯内存断言）。
⚠️ 步 2 与 1 无依赖关系，可先做（它是**既存缺陷**的修正，且同时修好 P1）。

✅ **每步可单独回退**；1–4 全都**不依赖** :8000 重启（用例纯内存断言）。

---

## 附：与既有文档的关系

- [`docs/archive/agent-write-tools-design.md`](agent-write-tools-design.md) —— **本稿是它的 §10 步 6 的展开**。
  机制（闸门 A 两把钥匙 / `write_op` / HITL 接线 / `replayable` 语义）**全部沿用**，本稿只补 P2 特有的部分。
  🔴 它与本稿冲突的两处**以本稿为准**：§4.2 的「MCP 那句可直译」（错，见 §2.3）与
  「`_NEXT_STEP` 那条不管」（错，见 D6）。
- `docs/archive/agent-tools-design.md` **§11** —— 回环档的通用契约（脱敏 / 审计 / 窄令牌）原文有效。
- `docs/archive/mcp-server-design.md` —— ①面**不动**；`server.py:397 octoever_crawl_run` 是**参照实现**，
  但只参照**结构与措辞风格**，⛔ 工具名与错误文案的名字空间不同（§7 发现三）。
- 迁移 `bb22cc33dd44` —— HITL 待决表的来源，**至今未跑**（见风险 7）。

---

## §14 施工记录（2026-09-25）

按 §13 的 8 步走完，**8/8 落地**。本批**零迁移**；工作树里另有上一批（闸门 A 放宽 +
P1 `schema_reindex`）的未提交改动，两者**一起**未提交、未部署。

### 14.1 落了什么

| 落点 | 文件 | 内容 |
|---|---|---|
| 工具本体 | `agent/tools.py` | `CRAWL_RUN` 规格（四标志）+ `_crawl_run` handler + 注册表 + `TOOL_TIMEOUT_SETTING` + `build_tools` crawl 档 + 模块 docstring 行 |
| `replayable` 解析 | `agent/tools.py` | 新 `tool_replayable(name)`：内置查 `TOOL_REGISTRY`，外部转 `mcp_ext.external_replayable`，**其余 fail-closed 回 `False`** |
| 外部包的 `replayable` | `mcp_ext/loader.py` | 新 `external_replayable(name)`，返回 `bool \| None` |
| 送上面板 | `api/routes_agent.py` | `get_task` 的 `pending_decisions` 每行多一位 `replayable` |
| ①面文案 | `mcp/errors.py` | 409 那句的**假 run_id** 就地删；新增 `400` 分支（插在 404 之前） |
| 卡片分档 | `TaskCard.vue` | `canReplay` / `approveTitle` + `.tk-dim` 两支文案 |
| 标签 | `lib/tool-labels.js` | `crawl_run: '跑一轮采集'` |

### 14.2 🔴 §11.3 的落地改法：**不落库，读时解析**

原稿说「把 `replayable` 送到卡片上」，但**没定它存哪**。施工时逐条核过：

- `agent_task_decisions` **没有空列**可借 ⇒ 落库就要加迁移。本批既然定了**零迁移**，就不能落。
- 🔴 **更不能塞进 `args` 混过去**：`task_store.py:481` 是 `frozen = {k: str(v)[:200] …}`
  ⇒ `False` 会变成**非空字符串 `"False"`**，在 JS 里是 **truthy** —— 比原来那个 bug 还坏
  （把不可撤销的说成可重放，方向正好错在危险的那一侧）。而且 `args` 是**不可信文本边界**，
  往里塞服务端事实是概念污染。

⇒ 定为**读时解析、三源、fail-closed**：

| 工具 | 来源 | 判据 |
|---|---|---|
| 内置 | `TOOL_REGISTRY`（代码常量，零 I/O） | `spec.replayable` |
| 外部 `mcp__*` | `load_config(decrypt=False)` | **枚举** `tool_name(sid, kid)` 比对 |
| 其余 | —— | `False`（⛔ 不是 `None`、⛔ 不是 `True`） |

🔴 **为什么必须枚举而不是拆名字**：`tool_name()` 拼出来的名字**不可反解** ——
`server_id` 自己可能含 `_`，从 `mcp__a_b_c` 拆不出「服务是 `a_b`」还是「服务是 `a`」。
（这条是本批新发现的、写进 docstring 的约束。）

🔴 **为什么外部那条不走装配的七道闸门**：`replayable` 是一条**纯配置事实**。
若让它跟着熔断 / 配额 / 发现缓存的状态走，同一张卡片在两种状态下会说两句话。

⚠️ `load_config` 无缓存 ⇒ 这一位每次 `get_task` 都真读一次盘。已核 `stores/app.js:415-525`：
`get_task` **只在任务处于活动态时被轮询**，不是热路径 ⇒ 可接受。**若哪天它上了别的热路径，
这里要加缓存**（登记为待办，本批不做）。

### 14.3 既有断言按新语义重写（6 处）

`crawl_run` 在**两个测试夹具里原本是个假名字**（占位用的"不存在的工具"）。把它做成真工具后，
那些夹具从"顺手写的"变成**红的**（不是行为回归，是**夹具腐烂**）。逐处重写：

| # | 文件 | 原来拿 `crawl_run` 当什么 | 改成 |
|---|---|---|---|
| 1 | `test_agent_tools.py` | `MODULE_BUILTINS` 里没有它 ⇒ 模块用例漏了一个工具 | 补进 crawl 档 |
| 2 | `test_agent_tools.py` | `unsafe_write_tool`（×2）—— 编的"不安全的写工具" | 换 `another_gone_tool`，**仍不存在** |
| 3 | `test_mcp_ext_degrade.py` | `_BUILTIN` 名单缺它 | 补上 |
| 4 | `test_agent_api.py` | 工具数写死 | 11；并断言**非只读的恰有两个** |
| 5 | `test_agent_config_api.py` | 三处数量 10/9 | 11/10/11 |
| 6 | `test_agent_control.py` | 「每个内置工具都要 `replayable is True`」的**旧不变式** | 改成**性质推导**的两类不变式（见下） |

🔴 第 6 条是本批**最有价值的一次改写**。旧不变式是「内置工具**全部**幂等」——
`crawl_run` 一来它必然红。**正确的改法不是给 `crawl_run` 开个白名单**（那份名单会在
下一个非幂等工具出现时**静默通过**），而是换成可由标志推导的性质：

```
write_op == "create"  ⇒  replayable is False
```

这条**不需要维护**，且新加一个非幂等写工具时会**自动**被钉住。

### 14.4 变异验证

🔴 铁律：**没红的用例是空用例**。逐文件备份到 `/tmp`，跑完 `cmp` **逐字节校验还原**
（⛔ 全程**没有** `git checkout`）。

- 后端 **15/15 全红**（`/tmp/mutate_p2.py`，含 §9.2 的十条 + §11 三条 + 后加两条）
- 前端 **5/5 全红**（`/tmp/taskcard_mutate.js` → `/tmp/taskcard_replayable_check.js`，
  23 条 AST 断言，走 `@vue/compiler-sfc`）

🔴 **顺带抓到我自己的假红**：驱动脚本原本判 `red = p.returncode != 0`。而**节点 id 写错**时
pytest 也是非零退出（exit 4 + "no tests ran"）—— 于是「属性表漏掉 `crawl_run`」那条变异被
记成 ✅，**实际上那条例用名根本不存在**（真名是 `test_timeout_table_covers_every_registered_builtin`，
我写成了 `test_every_builtin_tool_has_a_timeout_entry`）。已改成

```python
red = "failed" in stdout and "no tests ran" not in out
```

并把用例名改正。这与 `false-green-test-traps` 里那批是同一个形状：**验证器自己的绿不算绿**。

另外两条同类修正：`TaskCard.vue` 里其实有**两个** `.tk-dim`（另一个在别的分支），
拿"文件里第一处"断言就是**测错对象**（且恒绿）⇒ 改成按祖先链锁定待决项那一支，
并加一条**阳性对照**（`allDims.length >= 2`，否则"只找到一处"也是假绿）。

### 14.5 回归与产物

- `pytest tests/ -k "agent or mcp"` ⇒ **917 passed**
- `+ test_module_routes_coverage.py test_mcp_annotations.py test_mcp_import_boundary.py` ⇒ 26 passed
- 构建产物 `src/octoever/static/agent-dist/js/index.BW41UP1q.js`（240.97 kB），
  `index.html` 已指向它；产物内含 `crawl_run` / 「跑一轮采集」/「可以重放」/「不可撤销」

### 14.6 本批**没做**（诚实清单）

- §11 拍板项 **4**（待决卡片显示采集源名）—— 跨模块展示层，先要定「按 id 反查名字」归谁
- `load_config` 那一层的**缓存**（见 14.2 的 ⚠️）
- **①面工具集任何改动**（本批只碰了 `errors.py` 的两行文案 + 一个 400 分支）
- 委托「跑提取任务 / 写业务库」那类工具 —— 各自独立设计稿
- 提交与推送（⛔ 只在用户要求时）

### 14.7 部署前置（用户侧）

1. 🔴 **重启 :8000** —— 本批 + 上一批都改了 `.py`，进程无 `--reload`（**绝不自己杀**）。
2. 🔴 **`alembic upgrade head`**（哈希**现查**）。⚠️ 阶段 2 的 `bb22cc33dd44`
   **至今没跑过** ⇒ `agent_task_decisions` 不存在 ⇒ `loop.py:1082` 的 `controllable`
   拿不到任务行 ⇒ **HITL 的批准路径整条是死的**，`crawl_run` 会卡在 `waiting_human`
   且没有任何出口。**这是本批能否人工冒烟的前提**，不是可选项。
3. 🔴 dist **点名提交**（`index.html` + `js/index.BW41UP1q.js` + 删 `js/index.DZC93J8m.js`），
   否则 `ci.yml` 的 dist 闸门当场红。
4. 人工冒烟：§9.4 的 ①~⑤。
