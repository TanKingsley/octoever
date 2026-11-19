"""SSE 事件的**契约**：stage 常量表 + 载荷声明 + 契约版本。

## 为什么要有这个文件

判据不是"有没有这张表"，而是**「加一个 stage 要改几处」**。本批之前，stage 是一串
散在 `loop.py` / `runner.py` / `routes_agent.py` 里的字符串字面量：想加一个就得在
四个文件里各搜一遍，**漏一处不报错** —— 前端 `handleEvent` 是一条 if/else 链，
多出来的帧被**静默忽略**（界面照常转，只是少了一块内容，没有人会收到任何信号）。
轮级事件（批 2/3）正是撞在这上面：后端发了，前端那半没接，而两边都全绿。

⇒ 把"有哪些 stage、每一帧带哪些键"收成**一份可被机器读的声明**，
`tests/test_agent_events.py` 拿它当判据。

## 三条不变式

1. **每个 stage 都在 `STAGES` 里**，且发帧的地方**只准用常量**（⛔ 不再写字面量）。
2. **每一帧都带 `v = CONTRACT_VERSION`**。载荷形状一改就抬版本 —— 前端按 `v` 决定
   怎么解，而不是靠"能不能读到某个键"猜。
3. **载荷键不超出 `PAYLOAD_KEYS` 的声明**（**只进不出**：声明里有的键可以不发，
   发出去的键必须在声明里）。多出来的键说明有人随手塞了字段而没更新契约。

## ⛔ 本文件**不做**什么

- **不碰终止语义**。`TERMINAL_STAGES` 仍然是 `runner.py` 里的**单一真值**
  （漏发终止帧 = 界面永远转圈），这里只是**引用**那些常量，绝不另立一份。
- **不引入 pydantic / dataclass 载荷**：`llm_delta` 是**每 40 字一批**的热路径，
  构造开销要贴着 0。帧仍然是普通 dict。
- **不改订阅方式**：仍然是"一个 dict 丢进队列 → 序列化 → `data:` 行"。
"""

from __future__ import annotations

#: 契约版本。**载荷形状改了必须 +1**（加键也算 —— 那是"只进不出"里"进"的那一半）。
#: 前端按它决定怎么解帧；不认识的高版本应当**如实说出来**（见 `ChatView.handleEvent`）。
#: ⚠️ **版本史**：1 = 批 4 定稿；**2 = 批 10**（`tool_result` 加 `attempts`）；
#: **3 = 批 9**（`round_start` 加 `omitted`）；**4 = 批 ⑦**（`round_start` / `round_end`
#: 各加 `step` / `steps` —— 轮级**流程步号**，见 `loop.py::_flow_step_at`）。
#: 抬版本的理由逐字见不变式 2 —— 加键也算，因为前端要能**按版本**决定怎么解，
#: 而不是靠"能不能读到某个键"去猜（猜错的表现是：老服务端的帧被新前端当成
#: "重试了 0 次"或"没重试"读出来，两者都不是事实）。
#: 🔴 **3 是一次"同一版号只抬一次"的实例**：批 9（`omitted`）与设计稿 ⑦（实时步号）
#: 都要抬，而 ⑦ 还没落地 ⇒ 本批抬到 3，⑦ 落地时抬到 4。⛔ 不许两批各自写死「2→3」。
#: ✅ **4 = 批 ⑦ 落地**（`round_start` / `round_end` 各加 `step` / `steps`）——
#: 按上面那条约定**从 3 抬到 4**，⛔ 不是把 ③ 那行改回「2→3」。
#: ✅ **5 = S10b-B2**（`done` 加 `charts`）—— 同样按约定抬到 5。
#: 前端按版本走兼容分支：`<5` 的服务端不发 `charts`，对话屏里 ```chart 围栏
#: 就按源码显示（不是错误，是旧服务端）。
#: 🆕 **7 = 并行派发**（`subagent_progress` 多了可选键 `sub` = 第几个子运行）。
#: 🔴 加**可选**键也算改形状：前端要能按版本决定"多路进度怎么摆"，⛔ 不是靠
#: "读不读得到 `sub`"去猜。`<7` 的服务端不发这个键 ⇒ 前端按单路处理（行为同 6）。
#: 🆕 **6 = 子智能体进度**（新增 stage `subagent_progress` —— 子运行期间父流不再沉默）。
#: 子循环的帧**不直接透传**（那会与父层的 `llm_delta` / `tool_call` 混流，父屏把它
#: 当成自己的轮次）⇒ 只翻成三档"第几轮 / 正在调什么 / 调完没有"，挂在**父层那一行
#: 工具调用**的 `idx` 上。`<6` 的服务端不发这一帧 ⇒ 前端只是没有进度行，不是错误。
#: 🆕 8（P2-①）：新增 `entity_graph` 这一档（研判图谱在对话里出图）。
#: 🔴 三条**同批**改，少一条就会两头对不上：
#: ① 这里的常量与 `PAYLOAD_KEYS`；② `agent-events.js` 的 `CONTRACT_VERSION`
#: 与 `STAGES`；③ `ChatView` 的处理体（不认识 ⇒ 控制台一句 `frameIssue`，
#: 图上什么都不出现，而流是绿的）。
CONTRACT_VERSION = 8

# ── stage 常量表 ────────────────────────────────────────────────────────────
#: 流的第一帧：把 `task_id` 交给前端 —— 没有它，模型跑着的时候**没有暂停按钮可点**
#: （暂停端点要的就是这个 id，而它此前只出现在终止帧里，那时任务已经停了）。
STAGE_TASK = "task"
#: 模型增量。`text` 是**对外说的话**（进答案），`reasoning` 是**模型思考**
#: （进思考卡）—— 两者是两种东西，⛔ 别合并。
STAGE_LLM_DELTA = "llm_delta"
#: **平台**的话（工具集为空的原因 / 任务状态），与模型的思考不同一条通道。
STAGE_THINK = "think"
STAGE_ROUND_START = "round_start"
STAGE_ROUND_END = "round_end"
STAGE_TOOL_CALL = "tool_call"
STAGE_TOOL_RESULT = "tool_result"
#: 🆕 6：子智能体的**进度**（子运行期间最长 ~90s，父流原本一片沉默，
#: 观感上就是"主 agent 卡住了"）。🔴 只有三档、只挂 `idx`：
#: `phase=round`（第几轮开始了）/ `tool`（正在调哪个工具）/ `tool_done`（调完没成）。
#: ⛔ 子循环的正文 / 思考 / 参数**一律不转发** —— 那是另一个上下文的内容，
#: 透传会让父屏把它当成本轮自己的输出。
STAGE_SUBAGENT_PROGRESS = "subagent_progress"
#: 🆕 8：研判图谱（P2-①）。工具 `entity_graph` 在**对话里**出图所需的全部载荷都在
#: 这一帧里 —— 它走的是子智能体那条 contextvar 通道（`loop._subagent_sink`），
#: 但**只补 `idx`、其余原样透传**（⛔ 不像子运行那样"只翻三档"：这里要带的是
#: 整张图，而它不是另一个上下文的正文）。
#: 三档 `phase`：`start`（种子/预算已定）/ `step`（第几步跑完）/ `done`（整张图 +
#: 摘要 + 收口原因）。前端只在 `done` 时真正画图，前两档只喂进度文案。
STAGE_ENTITY_GRAPH = "entity_graph"
#: ⚠️ 下面三个**同时是终止帧**（见 `runner.TERMINAL_STAGES`，那里才是判据）。
STAGE_DONE = "done"
STAGE_PAUSED = "paused"
#: 流已经开始之后才出的错 —— 状态码改不了，只能降级成流内的一帧。
STAGE_ERROR = "error"

#: **全部** stage。`tests/test_agent_events.py` 用它钉住"源码里不再有裸字面量"。
STAGES: tuple[str, ...] = (
    STAGE_TASK,
    STAGE_LLM_DELTA,
    STAGE_THINK,
    STAGE_ROUND_START,
    STAGE_ROUND_END,
    STAGE_TOOL_CALL,
    STAGE_TOOL_RESULT,
    STAGE_SUBAGENT_PROGRESS,
    STAGE_ENTITY_GRAPH,
    STAGE_DONE,
    STAGE_PAUSED,
    STAGE_ERROR,
)

#: 每一帧**允许**出现的业务键（不含 `stage` 与 `v` —— 那两个由契约统一保证）。
#: ⚠️ 这是**全集不是必填集**：声明里有的键可以不发，发出去的键必须在声明里。
#: 判据在 `tests/test_agent_events.py`（端到端跑一次流，逐帧比）。
PAYLOAD_KEYS: dict[str, frozenset[str]] = {
    STAGE_TASK: frozenset({"task_id", "task_status", "conversation_id"}),
    STAGE_LLM_DELTA: frozenset({"phase", "step", "cand", "reasoning", "text"}),
    STAGE_THINK: frozenset({"text", "step"}),
    # 🆕 批 9：`omitted` = 到这一轮为止**本 run 累计被省略的工具结果条数**（0 = 一条都没
    # 省略过），**总是发**。⚠️ 判据与 `attempts` 逐字同形：一个"没省略"的轮与一个
    # "老服务端不发这个键"的轮在下游是两件事（前者确定没省略，后者**未知**）
    # ⇒ ⛔ 别改成"只在 > 0 时发"。它回答的是"这次回答是在被裁剪过的上下文上给出的吗"
    # —— 同一个问题两次回答不一样时，复盘者会去怀疑技能与模型，而真凶可能是这个。
    # 🆕 批 ⑦：`step` / `steps` = 这一轮挂在流程的**哪一步**（0 基）与**共几步**，
    # 取的是**轮开始那一刻**的快照（`loop.py::_flow_step_at`，⛔ 不是轮末推进后的值）。
    # 🔴 **没挂流程 / 读不出 ⇒ 这一对键根本不发**（⛔ 不发 `step: 0` —— `0` 是合法的
    # 第一步，发了就变成"第 1 步"，与"没挂流程"分不开）。⇒ 与 `omitted` 的"总是发"
    # **方向相反**；判据：下游对"未知"和"没挂流程"的**行为相同**（都不显示），
    # 所以这里不需要三态，缺键就够。
    STAGE_ROUND_START: frozenset({"iter", "iters", "omitted", "step", "steps"}),
    STAGE_ROUND_END: frozenset({"iter", "iters", "elapsed_ms", "ok",
                                "step", "steps"}),
    STAGE_TOOL_CALL: frozenset({"tool", "args", "idx"}),
    # 🆕 批 10：`attempts` = **实际尝试次数**（1 = 没重试），**总是发**。
    # ⚠️ 判据：一个"没重试"的调用与一个"老服务端不发这个键"的调用，在下游是
    #    两件事（前者确定只试了 1 次，后者未知）⇒ ⛔ 别只在重试时发。
    STAGE_TOOL_RESULT: frozenset({"tool", "ok", "summary", "elapsed_ms", "idx",
                                  "attempts"}),
    # 🆕 6：子智能体进度。`idx` = **父层那一行**工具调用的行号（`round.slot`）——
    # 前端靠它把进度挂到正确的行上（⛔ 别另起一套"子任务 id"：那一行的 `idx` 已经
    # 是父屏唯一的身份）。三档 `phase` 各自只带自己的键：
    # `round` → `iter`；`tool` → `tool`；`tool_done` → `tool` + `ok`。
    # 🆕 7：并行派发时多一个**可选** `sub`（第几个子运行，1 起）。⚠️ 单发那条
    # 路径**不发**这个键（帧与 6 逐字节相同）；`sub is None` ⇒ 一个键都不写。
    STAGE_SUBAGENT_PROGRESS: frozenset({"idx", "phase", "iter", "tool", "ok",
                                        "sub"}),
    # 🆕 8：研判图谱。`steps` = **步记录列表**（只有 `done` 发）；`max_steps` 是
    # 本次允许多少步（只有 `start` 发）—— ⛔ 两者不同义，别合并成一个键。
    STAGE_ENTITY_GRAPH: frozenset({
        "idx", "phase", "question", "seeds", "depth", "max_steps",
        "count", "step", "ok", "graph", "steps", "stats", "truncated",
        "brief", "legend", "termination",
    }),
    STAGE_PAUSED: frozenset({"task_id", "task_status", "conversation_id", "text"}),
    STAGE_DONE: frozenset({
        "task_id", "conversation_id", "answer", "agent_trace", "tools_available",
        "note", "unfinished", "iters", "total_elapsed_ms", "rounds",
        # 🆕 S10b-B2：正文里那些 ```chart 围栏的已建成 option
        # （`[{"src", "option"}]`）。**总是发**（没有图就是 `[]`）——
        # 与 `attempts`/`omitted` 同一条判据：一个"这轮没有图"的答案与一个
        # "老服务端不发这个键"的答案，在下游是两件事（前者确定没图，后者未知）。
        "charts",
        # 降级路径（没建成任务行）这里是**空串**而不是编一个没有对应行的状态
        # —— 「未知 ≠ 某个值」，与 `task_id` 是同一个口径。
        "task_status",
    }),
    STAGE_ERROR: frozenset({"error", "code"}),
}


def stamp(frame: dict) -> dict:
    """给一帧盖上契约版本，**就地**返回同一个 dict。

    🔴 唯一的调用点是 `api/routes_agent.py` 的 SSE 序列化那一行 —— 那是**所有**帧
    （含 `error` 那一帧，它不是经 `emit` 走的）的必经之路。放在那里而不是每个 emit
    点各写一遍：11 个调用点里漏一个，症状是"某一类帧没有版本"，而前端只会把它
    当成旧服务端，**静默**走兼容分支。
    """
    frame["v"] = CONTRACT_VERSION
    return frame
