"""智能调度（第 4 个模块）的会话与轮次。

## 🔴 为什么**不复用** `conversations` / `conversation_turns`

那两张表是**为 NL2SQL 设计的**，而且有四个读者面，**没有一个会区分来源**：

| 读者 | 位置 | agent 轮写进去会怎样 |
|---|---|---|
| 左栏会话列表 | `static/js/stores/query-store.js` `loadConversations()` | agent 会话出现在**数据问答**左栏，带轮数与标题 |
| 点开重建消息流 | `query-store.js` `switchConversation()` | 按 `analysis_type` 分支：不是 `rag` 就渲染成结果卡 ⇒ **空 SQL 的结果卡** |
| 导出 | `query-store.js` `exportConv()` | MD 里多出空的 ```` ```sql ```` 代码块 |
| **自动跳转** | `query-store.js` `resumeLastConversation()` | 挑 `turn_count>0` 的最新会话 ⇒ **agent 线程可能顶掉用户上次真正在用的问答会话** |

要复用就得在四处都加过滤（前后端都有读者、且有回归风险），所以单开两张表。

## 🔴 两个刻意的建模决定

**1. `conversation_id` 是普通列，不是外键、没有 CASCADE。** 两个原因，任一个都够：

- `models/utilities.py` 的 `ensure_*` 兜底是**逐表** `__table__.create(engine)` —— 父表不存在时
  在 MySQL 上直接 FK 报错（`Base.metadata.create_all` 会拓扑排序所以没事，这正是 `ensure_*`
  独有的坑）；
- SQLite 默认 `PRAGMA foreign_keys=OFF`，**CASCADE 静默失效** ⇒ 任何依赖级联的 SQLite
  用例都是空用例（MySQL 上绿、SQLite 上留孤儿）。

本批**没有删除端点**，FK 纯装饰。将来真要「删线程」，用两条显式 DELETE，别指望级联。

**2. 排序一律用 `seq`，不用 `created_at`。** `created_at` 是**秒级** `DateTime`（全仓口径），
同一秒落两轮时 `ORDER BY created_at` 顺序不确定 —— 而「取最近 N 轮」和「整段还原」
都靠它。`seq` 在线程内自增，查询一律 `ORDER BY seq, id`。

## 3. 阶段 2：任务生命周期（`agent_tasks` + 两张子表）

阶段 1（观测）只做事后回看；阶段 2 让一次提问成为一个**有生命周期、可暂停、可恢复**的任务。
`AgentTurn` 是**一轮问答的结果**，`AgentTask` 是**这次提问的执行过程** —— 两者 1:1 但**职责不同**，
所以 `agent_turns.task_id` 只是一条**子链接**（可空），不是替代。

**🔴 `agent_tasks.control_req` 是「多副本可用」的唯一实现。**
控制信号**只能走 DB 列 + 执行体边界轮询** —— 全仓已有一处反例：`crawl/runner.py` 的
`request_signal` 用**进程内** `asyncio.Event`，拿不到就 409「多副本部署暂不支持跨进程收手」
（`crawl/routes.py:1931-1948`），`docs/deploy.md` 也因此写着「请勿扩多副本」。
agent 任务必须走 DB，否则那句「支持多副本」当场变假，而重做的成本是重写整条控制路径。

**🔴 断点快照另立 `agent_task_checkpoints`，绝不塞进 `AgentTurn`。**
上面那条「只存最终答案，不存工具轮次的中间消息」的顾虑，靠的是
`conversation_store.history()` **不读**工具结果；而 `history()` 正是把 `AgentTurn`
回灌给模型的地方。⇒ 快照一旦进 `AgentTurn`，那条建模决定立刻失效，
「孤儿工具结果被模型当成事实」就会复活。**新表 + `history()` 一字不改 = 该顾虑结构性不成立**，
而不是靠自觉。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class AgentConversation(Base):
    """一条 agent 会话线程（D1：**每人只保留一条当前线程**，不做会话列表）。

    「新对话」= **轮转到新的一条**（不是清空当前这条）—— 旧线程仍在库里，
    只是没有 UI 能走到它（这是「不做会话列表」的直接代价，不是遗漏）。
    「哪条是当前线程」由 `updated_at` 最新决定，因此**轮转后必须立刻有一条新行**，
    否则用户点完「新对话」再刷新会退回旧线程。
    """

    __tablename__ = "agent_conversations"
    __table_args__ = _MYSQL

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 🔴 会话归属到**人**。取不到用户名时由端点层 400 挡掉（照抄 routes_alerts._current_user），
    # **绝不回落空串** —— 空串在 (tenant_id, username) 下是一个桶，
    # 会让同租户所有无用户名的调用者共用一条线程，A 的问答被 B 看到。
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    # 🔴 该用户的第几条线程（`(tenant_id, username)` 内自增）—— **排序的兜底判据**。
    # `updated_at` 是秒级 DateTime：用户点完「新对话」若在同一秒内刷新，
    # `ORDER BY updated_at DESC` 会**随机**拿回旧线程，「新对话」看起来没生效。
    # 排序一律 `updated_at DESC, seq DESC, id DESC`（见 `AgentConversationStore.current`）。
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # 决定「哪条是当前线程」；每次落一轮都要同步推进
    # 🔴 P1-8：加索引 —— 会话列表与「取当前线程」都按它倒序（`current()` 的
    # `ORDER BY updated_at DESC, seq DESC, id DESC`），行数上去后是全表 filesort。
    # 与迁移 `c0d1e2f3a4b5` **逐字同构**（`__table__.create` 与 `op.create_index` 两条腿，
    # 见本文件 `ix_agent_turns_conv_seq` 那段注释；运行期补建在
    # `utilities.py::ensure_agent_time_indexes`）。
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None, index=True)


class AgentTurn(Base):
    """一轮问答：用户问句 + 合成答案 + 工具轨迹。

    🔴 **只存最终答案，不存工具轮次的中间消息。** 回灌历史的正确性依赖这一点：
    历史里若是出现 `ToolMessage` 或带 `tool_calls` 的 `AIMessage`，
    就会有**没有对应请求的工具结果**混进上下文，模型会把它当成事实（见 `agent/loop.py`）。
    """

    __tablename__ = "agent_turns"
    __table_args__ = (
        # 🔴 这个复合索引**定义在模型里**（不是只写在迁移里）：
        # `ensure_*` 走 `__table__.create`、迁移走 `op.create_index`，两条腿必须产出**同构**
        # 的 schema。只写在迁移里的话，那个「重启了新代码但没跑迁移」的库会缺这个索引。
        Index("ix_agent_turns_conv_seq", "conversation_id", "seq"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    # 🔴 线程内自增，**排序的唯一依据**（created_at 是秒级，同秒并列时顺序不确定）
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    question: Mapped[str] = mapped_column(Text, default="")
    answer: Mapped[str] = mapped_column(Text, default="")
    # agent_trace：一笔一个工具调用，字段由 `agent/loop.py` 的 `trace.append` 定义。
    # 前端**恢复时按它重绘过程卡** —— 所以它与 SSE `tool_result` 事件**共有的那几个键**
    # （`tool` / `ok` / `elapsed_ms` / `summary`）必须逐字一致，
    # 否则「实时渲染的样子」和「刷新后恢复的样子」会不一样。
    #
    # 🔴 **实际字段有七个，不是三个**（旧注释只列了共有的三个，会让下一个人以为
    # 「trace 里没有入参」而放弃一个本来做得成的功能）：
    #   `tool` · `iter`（0 基轮次号，2026-09 起）· `args`（截断 160）·
    #   `ok` · `elapsed_ms` · `summary`（截断 120）· 🆕 `attempts`（2026-10，批 10）
    # `iter` 与 `args` **只在库里**，SSE 事件里没有（那边用 `idx="轮.slot"` 表达轮次）
    # ⇒ 加字段时**不必**回头改 SSE 事件，但**必须**同步本注释与
    # `agent/conversation_store.py::_turn_dict` 的注释（两处都是字段表的副本）。
    # 🔴 `attempts` 是**唯一一个"可以有可以没有"的键**：它记录这次调用**实际试了几次**
    # （1 = 没重试，2 = 重试过一次，来源见 `loop.py::_run_one_tool` 的返回值）。
    # 本行上线前写下的那些 `trace` 行里**没有这个键** ⇒ 读方必须按「**不知道**」渲染
    # （前端显示 `—`），⛔ **绝不 `|| 1`** —— 那会把"未知"说成"确实只试了一次"。
    trace: Mapped[list] = mapped_column(JSON, default=list)
    # 🆕 S10b-B2：这一轮答案里那些 ```chart 围栏的**已建成 ECharts option**
    # —— `[{"src": 围栏源码, "option": {...}}]`。
    #
    # 🔴 **存 option 而不是存结果集**：图上的每个数都出自从 `sql_query` 的**真实行**，
    # 而 option 是平台用 `utils/chart_spec.build_option()` 拼出来的（模型只给了列名映射）。
    # 存 option ⇒ 刷新后 `restore()` 与实时的 `done` 帧**画出来是同一张图**；
    # 存结果集 ⇒ 每次刷新都要在服务端重算一遍，且多一份可能被误当"答案"的数据副本。
    #
    # 🔴 **可空、无 DEFAULT**（与 `rounds` / `scenario_ids` / `skill_versions` 逐字同款）：
    # `NULL` = **没有这个信息**（加这一列之前的存量行），`[]` = 知道、且这一轮没有可画的图。
    # ⛔ 别写 `DEFAULT '[]'`：那会把"当时根本没有这一列"写成"当时确认没有图"。
    # ⚠️ 与那边不同的是：这一列的读面**当下就有**（前端内联渲染），
    # 所以 `_turn_dict` 里**必须有它**（与 `scenario_ids` 的"只采集不读"相反）。
    charts: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)
    # 🆕 P2-①（2026-11-15）：这一轮里 `entity_graph` 工具产出的**研判图**
    # —— `[{"idx", "question", "seeds", "graph", "legend", "stats", "steps",
    #      "truncated", "brief", "termination"}]`。
    #
    # 🔴 **为什么必须落库**：图是这一轮答案的**证据本身**（点 / 关系 / 取证摘要），
    # 实时那一遍由 SSE `entity_graph` 帧直接画在对话里；不落库的话刷新一次
    # 图就没了，只剩一行「查关系图谱」的工具卡 —— 用户会以为检索失败过。
    # 与 `charts` 是**同一个问题的同一种解法**（见上一列的注释）。
    #
    # 🔴 **存整张图，不存结果集**：`graph` / `legend` 就是当时下发给前端的那两个
    # 对象（工具在 `done` 帧里发的原样），刷新后 `restore()` 画出来与实时同一张
    # 图。⛔ 别改成"存种子、刷新时重跑研判"：那会多一次真实取数，且两次之间
    # 数据可能变了 —— 用户看到的就不再是"他问那一刻"的图。
    #
    # 🔴 **三态与 `charts` 逐字同款**：`NULL` = 没有这个信息（加这一列之前的存量行），
    # `[]` = 知道、且这一轮没有图（没调这个工具 / 调了但一帧 done 都没收到）。
    # ⛔ 别写 `DEFAULT '[]'`。
    # ⚠️ 读面同样**当下就有**（`ChatView.restore()` 重画）⇒ `_turn_dict` 里必须有它。
    graphs: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)
    # 触顶/超时原因**文本**（不是 bool）—— 刷新恢复后仍要看得到这条排障信息。
    # ⚠️ 非空的轮次**不进下一轮的历史**（截断的结论当完整答案回灌，模型会把半截当事实）。
    unfinished: Mapped[str] = mapped_column(String(512), default="")
    iters: Mapped[int] = mapped_column(Integer, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    # 🆕 阶段 2：产生这一轮的**任务**（子链接，可空 —— 阶段 1 的存量行与
    # 不产生 task 的老路径都留空）。**不是外键**，理由同 `conversation_id`。
    task_id: Mapped[str] = mapped_column(String(12), default="", index=True)
    # 🆕 阶段 2：本轮实际用的 max_iters。
    #
    # 🔴 **这是「阶段 2 准入闸门第三个子项」从「结构上判不了」变成可判的唯一手段。**
    # `admin/agent_routes.py` 的统计按「触顶」分桶，判据是 `iters == max_iters`；
    # 而在此之前 `max_iters` 是**读时**从 `settings` 取的（`stats.py:171`）——
    # 配置一改，**历史数据的分桶全错**（昨天 4 轮触顶的记录，今天按 8 算就成了「轮次不够」，
    # 而这两者的处置方向**正好相反**：一个是「该加轮次」，一个是「模型有故障」）。
    # ⇒ 必须随行落库，读侧不再碰 `settings`。
    #
    # ⚠️ **`0` = 未知**（阶段 1 的存量行、以及加这一列之前的所有行）。迁移**不回填**
    # —— 那些行生成时的 `agent_max_iters` 是多少，今天已经不可知，按当前配置**编一个**
    # 会让复盘拿到一个看起来精确的错数（正是这条列要消灭的东西）。
    # ⇒ 读侧必须把 `max_iters <= 0` 当**未知**处理，不要参与「触顶 / 轮次不够」的分桶。
    max_iters: Mapped[int] = mapped_column(Integer, default=0)
    # 🆕 本轮实际用的**总预算**（毫秒，`loop.py` 的 `total_timeout` 那个值）。
    #
    # 与上面 `max_iters` **同一条理由、同一批次**：统计侧要判「这一轮是不是**超时**结束的」，
    # 而判据是 `elapsed_ms >= total_timeout*1000`。在加这一列之前，那个阈值是**读时**
    # 从 `settings.agent_total_timeout` 取的 —— 配置一改，**历史行的判定语义就变了**：
    # 昨天真超时的行，今天阈值调大 ⇒ 变成「没超时」，而这两种结论的处置方向**相反**
    # （一个是「预算给少了 / 该排查为什么这么慢」，一个是「正常完成」）。
    # ⇒ 与 `max_iters` 一样：**随行落库，读侧不再碰 `settings`**。
    #
    # 🔴 **单位是毫秒**，与 `elapsed_ms` 对齐（设置项 `agent_total_timeout` 是**秒**，
    # 写入时乘 1000）。⛔ 别在列里存秒 —— 列名已经带了单位，存错单位不会有任何红灯，
    # 只会在很久以后表现为「超时判定几乎从不成立」。
    #
    # ⚠️ **`0` = 未知**（加这一列之前的所有行）。迁移**不回填**，理由逐字同 `max_iters`：
    # 按当前配置给存量行编一个值，会让复盘拿到一个**看起来精确的错数**。
    # ⇒ 读侧必须把 `total_timeout_ms <= 0` 当**未知**处理，**不要**去比大小
    # （未知 + 比较 = 把每一行都判成"没超时"，正是这条列要消灭的东西）。
    total_timeout_ms: Mapped[int] = mapped_column(Integer, default=0)
    # 🆕 **每一轮模型说了什么 + 这一轮的模型耗时与用量** —— 形状
    # `[{"iter": 0, "text": "…", "ms": 12340, "in": 8000, "out": 512,
    #    "cached": 1024, "cost": 0.15, "cur": "CNY", "step": 1, "steps": 3}]`
    # （`iter` 0 基，与 `trace` 每行的 `iter` 同源同值；`text` 由 `loop.py` 截断）。
    # 定义处是 `agent/loop.py::run_agent` 里的 `rounds` 列表。
    #
    # 🔴 **键是可选的，读侧必须容忍缺键**（⛔ 别当 0 / 别当空串）：
    #  · `text` 缺 = 那一轮只要了工具、一句正文都没写（很常见）；
    #  · `ms`/`in`/`out` 缺 = 该轮采集失败（**不影响本轮**，见 `_round_usage`）；
    #  · `cached` 缺 = **没这个数**，`cached: 0` 才是"一次没命中"（三态，`NULL ≠ 0`）；
    #  · `cost` 缺 = **算不出钱**（未启用模型 / 包月模式 / 匹配不到唯一模型）——
    #    面板显示「—」，⛔ 别渲染成 `0.00`：那是把"不知道"画成"免费"。
    #  · 没有 `ms` 的**历史行**（本批之前落的）只有 `iter`/`text` ⇒ 补不了，按未知显示。
    #  · 🆕 `step`/`steps` 缺 = **这一轮没挂在任何流程上**（或老行 / 步号读不出）——
    #    界面**整列不出现**，⛔ 别显示成「第 1 步」（`step` 是 **0 基**，`0` 是**合法的
    #    第一步** ⇒ 写成 0 会让"没挂流程"与"第 1 步"长得一样）。`step` 存 0 基、
    #    界面显示 `step + 1`。⚠️ `steps`（总步数 M）与 `step` **同一时刻取、同一行落**
    #    —— `spec` 刻意不进快照，让读侧拿 `flow_id` 现查会造出第二个真值源，
    #    且流程改版后**历史行会显示成"新的 M"**。见 `loop.py::_flow_step_at`。
    #
    # 🔴 **一行 = 一轮**（`iter` 去重），由**两条独立写路**各写一次（模型一返回时写用量、
    # 本轮工具跑完之后写正文）⇒ 两处都只能**按键合并**，⛔ 谁都不许整行替换
    # （替换 = 后写的把先写的抹掉，而两条都是正常路径，不会报错）。
    #
    # 🔴 **只收「要了工具的轮」**（与正文那条口径一致）：零工具的最终答案轮在 `trace`
    # 里没有行，而面板是按 `trace` 的 `iter` 分组的 ⇒ 记了就是一行并不进任何分组的孤儿。
    # ⚠️ 因此 `sum(rounds[].cost)` **小于**任务总花销（差的正是答案轮，往往最贵）
    # —— 要"这个任务花了多少"看成本页，⛔ 别拿这里求和。
    #
    # 🔴 **存在的理由**：Trace 面板按轮分组**早就有**（标题 =「第 N 轮 · M 次调用 · 成功/失败」），
    # 但那只说得出这一轮**干了什么**，说不出**想干什么** —— 而「为什么又开了一轮」的直接证据
    # 只有模型那一轮的正文。在加这一列之前它**不落库**（`trace` 每行只有
    # `tool/iter/args/ok/elapsed_ms/summary`，最后那个是**工具输出**的摘要）⇒ 刷新后
    # 那一轮为什么存在永远无从还原。2026-09-26 用户拍板：正文落库并在面板显示。
    #
    # 🔴 **落的是正文（`content`），不是 `reasoning_content`** —— 思考仍然不落库、
    # 面板仍然不做思考视图（那三处注释说的是思考，改完仍然为真）。
    #
    # 🔴⛔ **绝不回灌给模型**：本类 docstring 那条「只存最终答案，不存工具轮次的中间消息」
    # 约束的是 `messages`/历史（`history()` 只读 `question`/`answer`/`unfinished`），
    # 这一列**不进**那条路。把这段当 assistant 消息喂回上下文，等于重新打开
    # `loop.py::_HISTORY_FRAME` 就是为堵住的那个注入洗白口子。
    #
    # ⚠️ **`| None` 不是可选的**：`Mapped[list]` 会被推导成 `NOT NULL`，而 ensure 腿/迁移腿
    # 只能给已有表加出**可空**列（存量行是 NULL）⇒ 写成非 Optional 就是 `create_all` 与
    # `ALTER TABLE` 两条腿**不同构**。今天的迁移用例只比**列名**，这种分歧会静默出货。
    # ⇒ 读侧必须 `list(row.rounds or [])` 兜 NULL。
    rounds: Mapped[list | None] = mapped_column(JSON, default=list)
    # 🆕 **归因列**：这一轮**模型实际看见**的方案 id（`["data_qa"]`）。
    #
    # 🔴 它存在的唯一理由：没有它，「这条方案到底好不好用」**答不出来** —— 统计能给出
    # 窗口内的完成率 / 轮次 / 耗时，但**分不出**哪些轮次装了方案 A。那不是口径没写，
    # 是**分组的键不存在**（`scenario_ids` 在此之前只活在租户配置里，而配置是**读时解析**的：
    # 改一次勾选，所有历史任务都会被按新配置解释 —— 即**编造**归因）。
    #
    # 🔴 **记的是「挂上了哪几条」，不是「管理员勾了哪几条」**（`scenarios.mounted_ids`
    # 而不是 `enabled_ids`）：一条方案可能被模块开关、或"引用的工具一个都没装配"整条挡掉
    # ⇒ 它的指令**一个字都没进提示词**。拿意图归因会把"根本没生效"记成"生效了但没用"，
    # 而这两者的处置方向**相反**（一个去查装配，一个去改指令）。
    #
    # ⚠️ **三态，`NULL` = 未知**（先例 `rounds`：可空、无 DEFAULT）：
    #  · `NULL` = 没有这个信息 —— 加这一列之前的存量行；`run_agent` 读配置那一步炸了；
    #    以及**从旧快照恢复**的轮次（快照里没这个键，恢复又**不重读**配置）。
    #  · `[]` = 有这个信息、且这一轮一条方案都没挂上。
    # ⇒ 读侧必须把 `NULL` **排除**在分组之外，⛔ 不许当 `[]` 参与"没装方案"那一桶
    # （同 `max_iters = 0` 那条「未知 ≠ 零」的纪律；把读配置失败记成"没装方案"
    # 正是这一列要消灭的那类错结论）。
    #
    # ⚠️ `| None` 不是可选的（理由逐字同 `rounds`）：`Mapped[list]` 会被推导成 `NOT NULL`，
    # 而 ensure 腿 / 迁移腿只能给已有表加出**可空**列 ⇒ 两条腿不同构，且会静默出货。
    #
    # 📌 **本列暂不进 REST**（`conversation_store.py::_turn_dict` 里没有它）：
    # 这一批只做**采集**，读面（按方案分组的评估）是批 8 的事 —— 没有生产消费者
    # 就不付前端契约成本。⛔ 别顺手加进 `_turn_dict`（三态会在那儿被 `or []` 抹掉）。
    scenario_ids: Mapped[list | None] = mapped_column(JSON, default=list)
    # 🆕 批 13 · **版本列**（`{技能 id: "1.0.0"}`）—— 上一列的同批搭档。
    #
    # 🔴 **它存在的全部理由**：「同一列 id 下混着两个版本的样本」是看不见的。改了
    # 一条技能的正文之后，历史轮次与新轮次**记在同一个 id 上**，而"这次改动让 Agent
    # 变好了还是变坏了"（批 12 效果评估）**永远答不出来** —— 不是口径没写，是
    # **分组的键不存在**（与上一列当年那条理由同构，见迁移 `c1d2e3f4a5b6` 的抬头）。
    #
    # 🔴 形状是 **map ⛔ 不是 list**：`scenario_ids` 是有序列表、且只是**挂上的**一个子集
    # ⇒ 两个列表的对应关系**只能靠顺序**，顺序一变（或将来任何一处重排）**版本就串到
    # 别的技能头上**，而形状上看不出来。map 让这个错**结构上不可能**。
    #
    # 🔴 三态与 `scenario_ids` **同源、同一次判断**（⛔ 不是各判各的）：
    # `NULL` = **不知道**（加这一列之前的存量行 / 读配置炸了 / 从旧快照恢复）
    # `{}` = 知道、且这一轮一条技能都没挂上。⇒ 读侧把 `NULL` **排除**在分组之外。
    # ⚠️ **恢复路径**上多一种**真实的部分未知**：老快照有 id、没版本 ⇒ 这一列 `NULL`
    # 而上一列有值。那不是矛盾（见 `loop.py` 恢复分支那段注释）。
    #
    # ⚠️ 版本取自**装配时那一个 spec 对象**（`mounted_marks`，与写下 system 文本的
    # 是同一份）⇒ "段落里写了 A 的 v2、记的却是 v3"在结构上不可能。
    #
    # ⚠️ `| None` 不是可选的（理由逐字同 `rounds` / `scenario_ids`）：`Mapped[dict]`
    # 会被推导成 `NOT NULL`，而 ensure 腿 / 迁移腿只能加出**可空**列 ⇒ 两条腿不同构。
    #
    # 📌 **本列暂不进 REST**（`conversation_store.py::_turn_dict` 里没有它），
    # 与 `scenario_ids` 同一处置：这一批只做**采集**，读面是批 12 的事 ——
    # 没有生产消费者就不付前端契约成本。⛔ 别顺手加进 `_turn_dict`（三态会在那儿被 `or {}` 抹掉）。
    skill_versions: Mapped[dict | None] = mapped_column(JSON, default=dict)
    # 仅展示用，**不参与排序**（⚠️ 线程内排序一律用 `seq`，见本文件开头第 2 条）
    # 🔴 P1-8：加索引不是为了排序，而是**按时间窗清理 / 回看**（保留策略、统计的
    # 「最近 N 天」）—— `agent_turns` 是 append-only 的大表，按 `created_at` 扫全表
    # 会随历史单调变慢。与迁移 `c0d1e2f3a4b5` 逐字同构，运行期补建见
    # `utilities.py::ensure_agent_time_indexes`。
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None, index=True)


class AgentTask(Base):
    """一次提问的**执行过程**（阶段 2）：状态机 + 跨进程控制信道。

    六个状态（`status`）：

    | 状态 | 含义 | 谁写 | 出口 |
    |---|---|---|---|
    | `running` | 执行体持有，正在跑 | `agent/runner.py` | 终态 / `paused` / `waiting_human` / `waiting_event` |
    | `waiting_human` | 撞上 `needs_approval` 的工具，等人点头 | 同上（K1′ 的 `control.raise_for_approval`） | 批准 / 拒绝 ⇒ `running` |
    | 🆕 `waiting_event` | 在等一个**外部事件**（今天只有：那条采集 run 跑完） | 同上（K3 之后，工具结果已拿到） | 采集终局 / 超期 ⇒ `running`（`claim_awaited`） |
    | `paused` | 被暂停，断点已落库，可恢复 | 同上（收到 `control_req='pause'`） | `POST /resume` ⇒ `running` |
    | `completed` | 正常收尾（含触顶/超时那种「有答案但有 unfinished」的收尾） | 同上 | 终态 |
    | `failed` | 终止 / 快照损坏 / 无断点的崩溃残留 / 人工决定落了却接不回去 | 同上 + `reconcile_on_startup` | 终态 |

    🔴 **`paused` / `waiting_human` / `waiting_event` 是三条不同的路**（各有一把
    **自己的** CAS 谓词：`claim_resume` 写死 `status='paused'`、`claim_after_decision`
    写死 `running`+无主、`claim_awaited` 写死 `status='waiting_event'`）：
    在界面上三者都是「停住了」，所以很容易被合并 —— 而合并的后果是各自放行一次
    **根本不该继续**的东西。⛔ 别为了「少一个状态」把它们并起来。

    🔴 **`waiting_event` 并进 `paused` 是最坏的一种合并**：用户点一次「恢复」就会把
    一个**采集还没跑完**的任务放行 —— 模型随后拿到的是一份不存在的「采集结果」，
    而它会照样分析、照样给出结论。这比「当初就没等」更坏：那个至少是诚实的。

    🔴 **`control_req` 是唯一的控制信道**（`''` / `'pause'` / `'stop'`）。
    端点写这一列就返回 202，**绝不阻塞等执行体**；执行体在 K0–K3 四个边界轮询。
    ⛔ 不要在这里加进程内的 `asyncio.Event` 加速 —— 那会让「多副本」下另一半副本
    永远看不到这条请求，而失败形态是**静默的**（用户点了暂停，任务照跑）。

    ⚠️ `waiting_human` 期间这两个端点写进去的控制请求**没有消费者**（那段没有执行体
    在轮询）—— `stop` 由 `request_control` 当场落终态兜住，`pause` 则是一条死信号，
    由 `decide` / `claim_after_decision` 两处清空来收口（它们都在写状态的同时
    `control_req = ''`）。这个「先写后清」的形状是**有意**的：等待期间用户点暂停
    不该被拒（他会以为按钮坏了），而清了它才能保证恢复后不会一秒又停下。
    """

    __tablename__ = "agent_tasks"
    __table_args__ = (
        # 「某人的活跃任务」列表面（`GET /agent/tasks`）走它
        Index("ix_agent_tasks_owner_status", "tenant_id", "username", "status"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 归属到**人**，理由同 `AgentConversation.username`（取不到一律 400，绝不回落空串）
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running", index=True)
    # 🔴 跨进程控制信道本体：端点写、执行体在边界轮询
    control_req: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    # 抢到执行权的副本标识。**所有终态写入都是 CAS on 这一列** ——
    # 租约可能因 DBA 改 `wait_timeout` / 中间代理而**静默丢失**，
    # 所以必须在写入时再确认一次「这行仍然是我的」，rowcount=0 就大声记日志而不是盲写。
    owner_instance: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    answer: Mapped[str] = mapped_column(Text, default="")
    unfinished: Mapped[str] = mapped_column(String(512), default="")
    iters: Mapped[int] = mapped_column(Integer, default=0)
    # 恢复了几次。**展示用**，不参与任何判定（幂等靠 CAS，不靠它）。
    resume_count: Mapped[int] = mapped_column(Integer, default=0)
    # 🆕 执行体的心跳（每 `agent_task_heartbeat_s` 秒推进一次，与状态无关）。
    #
    # 🔴 **为什么不能省这一列、只靠 `IS_USED_LOCK` 探租约**：租约是 MySQL advisory lock，
    # 进程**正常**退出 / 被 SIGKILL 时连接随之关闭、锁立刻释放，探针看得见。
    # 但**半开的 TCP 连接**（A 还活着、MySQL 也还活着，中间那条会话静默死了）下
    # MySQL 仍认为那把锁被持有 ⇒ 探针恒说「有人持着」⇒ 那条 `running` 行
    # **永远收敛不掉**（界面永远转圈），而 `reconcile_on_startup` 正是为它写的。
    # 心跳是那个场景下**唯一**还看得见的信号。
    #
    # ⚠️ **刻意不复用 `updated_at`**：本仓已经因为「一个时间列兼顾两种语义」吃过亏
    # （爬虫侧 `updated_at` 被迫收窄成「最后一次用户写入」）。心跳是**机器**在写、
    # 状态迁移是**逻辑**在写 —— 混在一列里，将来没人能回答「这行 30 秒前动过，
    # 是有人操作了还是执行体还在喘气」。
    #
    # 🔴 对账判据是「租约探针说**没人持**」**或**「心跳**老于**
    # `agent_task_heartbeat_s * agent_task_stranded_grace`」，两者取**或**。
    # ⚠️ **这个「或」与初版计划稿写的「与」相反，且是写代码时发现并改的**：
    # 正常关机时执行体不落终态、租约随连接关闭立刻释放、心跳停在最后一次 tick ——
    # 取「与」的话，快速重启（宽限期内）时两个信号都不满足，那一行**永远收敛不掉**，
    # 而 `reconcile_on_startup` 只在启动跑一次 ⇒ 界面上它就永远转圈。
    # 完整推导见 `agent/runner.py::reconcile_on_startup` 的 docstring
    #（两个信号各自充分：探针覆盖崩溃/关机/SIGKILL，心跳覆盖半开 TCP 下探针撒谎）。
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    # ── 🆕 「在等什么」—— 只有 `waiting_event` 期间非空 ─────────────────────
    #
    # 🔴 **为什么不塞进 `agent_task_checkpoints.payload`**（`decision_id` 的先例是塞快照）：
    # 收敛器（`agent/awaiter.py`）必须**跨租户、跨用户**扫出所有等待中的任务，而
    # `AgentTaskStore` 的每个查询都过 `_scoped()`（租户 + 用户双条件）。塞快照的话，
    # 收敛器要么绕开 `_scoped` 去读**可能很大**的 payload，要么干脆失明。
    # 落成列之后，收敛器只读 `agent_tasks` 一张表、一句 WHERE。
    #
    # ⚠️ **不做 `await_*` 这一组时零成本**：空串/NULL 是绝大多数行的取值。
    await_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    await_ref: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # 等待的截止时间。NULL = 无截止（⚠️ 实际落库时**一定会给值**，见 `agent/awaiter.py`：
    # 「永远不醒」是这一整套里唯一不可接受的结局，所以超期必须能自己醒过来）。
    await_deadline: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    # ── 🆕 「在场」—— 通知判据的**唯一载体** ────────────────────────────────
    #
    # 🔴 **这一列存在的理由：服务端今天查不到「连接还在不在」**。uvicorn 的 `send()`
    # 遇到断连是**静默丢弃**（`return`，不抛），连接断了也**不取消**任务 ⇒
    # SSE 生成器永远不知道自己已经被抛下，它会继续往虚空里 `emit`。
    # 所以「有人在看」这件事**必须由客户端主动落库**（`POST /agent/tasks/{id}/viewed`，
    # 对话屏在任务非终态期间定时打）。
    #
    # ⚠️ **别拿「任务在不在本副本的 `_TASKS` 里」代替**：那说的是**执行体在不在**，
    # 不是**人在不在** —— 两个问题在「用户关掉标签页、任务继续跑」时答案相反。
    last_viewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AgentTaskCheckpoint(Base):
    """断点快照：**每个任务至多一条**（`task_id` 唯一）。

    `payload` 是 JSON，形状由 `agent/loop.py::_snapshot_payload` 定义
    （**那边是唯一定义处，这里是给人读的副本 —— 改那边要同步这里**）：

    ```
    {"messages":  [...],   # 到断点为止的完整消息列表（含 ToolMessage）
     "steps":     [...],   # 每个工具调用一行，见下
     "tool_names":[...],   # 断点时的工具集
     "iters":     N,       # 断点发生在第几轮
     "question":  "...",   # 让 payload 自解释，排障时不依赖任务行还在不在
     "ctx":       {...},   # 当初那次提问的**服务端口径**（数据源/脱敏/行数上限/as_of）
                           # + `last_query` 与 `query_results`（审批恢复后要用的数据）
     "rounds":    [...]}   # 🆕 每轮模型正文 `[{iter, text}]`，见下
     # 🆕 还有 "scenario_ids": [...]|null —— 暂停那一刻**模型看见的方案**
     #（`null` = 未知）。恢复时**不重读**空间配置，靠它接回原值，
     # ⛔ 见 `AgentTurn.scenario_ids` 的三态。
    ```

    `steps` 每项 = `{id, iter, slot, tool, args, state, out_final, ok, elapsed_ms}`
    （`ok`/`elapsed_ms` 是 `done` 之后才有的，`pending` 行上没有），其中：

    - `state` 有**六**档：`done`（结果已拿到）/ `interrupted`（调用中被暂停且**可重放**
      ⇒ 恢复时真的重跑）/ `interrupted_unknown`（**默认**：不可重放 ⇒ 恢复时喂一条
      「结果未知」的 ToolMessage）/ `pending`（模型要求了、还没发出去）/
      `awaiting`（🆕 HITL：**已经轮到它、但被人工确认闸门拦下** ⇒ 恢复时按那一行的
      `decision_id` 去查人的决定：批准 = 与 `interrupted` 逐字同路地**重放**，
      拒绝 = 喂一条「被用户明确拒绝、别重试」的 ToolMessage 并就地改写成 `skipped`；
      **查不到决定 ⇒ `SnapshotCorrupt`**，fail-closed）/ `skipped`（🆕 判定为不执行，
      已用「未执行」回填）。
      ⚠️ `awaiting` 行上**多一个 `decision_id` 键**（`decision_statuses` 的键，
      也是恢复时唯一的取回途径 —— 少写它，恢复时任务白挂一次）。它只在这一档上有，
      其余各行没有这个键。
      ⚠️ 快照里**正常执行永远写不出 `skipped`** —— 看到它就说明这一轮的上下文
      是从断点重建出来的（`agent/loop.py` 的 `STEP_SKIPPED` 有完整理由）；
      `awaiting` 则相反：它**只由正常执行写出**（`loop.py::_stop_for_approval`），
      恢复时那一行不会被留成 `awaiting`。
    - 🔴 `out_final` 存的是**已 `_truncate` 且已 `_wrap_untrusted` 之后**的文本
      —— 恢复时若重做后处理，`untrusted_output` 那类会被**双重包裹**
      （`agent/loop.py` 的 `_wrap_untrusted` docstring 明写「两边都包 = 双重包装」，
      且 `tests/test_agent_loop.py` 有钉子盯它）。
    - `id`/`iter`/`slot` 是恢复时**对齐回 `messages`** 用的：`id` 是 `tool_call.id`
      （每个必须恰好回填一条 `ToolMessage`），`slot` 是它在同一轮里的下标。

    `tool_names` 是断点时的工具集：恢复可能落到**另一个副本**、或工具已被平台/空间停用
    ⇒ 消失的工具要**如实告知模型**，不假装它还在（进程内熔断/缓存状态**无法对账**，
    这是本设计明确没有消除的风险）。

    `ctx` 🔴 **是计划稿没列、写代码时补上的**：业务口径（`datasource_id` / `db_name` /
    `enable_masking` / `max_rows` / `as_of`）属于**当初那次提问**，恢复请求里没有它们 ——
    不存就只能按空口径跑完，而那是**答案静默换了口径**（没有任何地方会报错）。
    恢复时的合并规则：业务口径来自本列，**认证事实（租户/用户/角色）一律来自
    恢复请求本身**（见 `agent/loop.py::ctx_from_snapshot`）。

    🆕 `rounds` **是这里唯一一个「形状不对也不 fail-closed」的键** 🔴：`messages` /
    `steps` / `ctx` 判断失败一律 `SnapshotCorrupt`（错了会破坏上下文或编造事实），
    而 `rounds` 判型失败只记 warning 当空 —— 它是**纯展示**的，为它让一个本来能恢复的
    任务 `failed`（用户丢掉暂停下来的那次工作）代价远大于收益。⛔ 别按别的键的尺子
    去"统一"它，那两条尺子的分界线写在 `agent/loop.py::run_agent` 的恢复分支里。
    ⚠️ 存量快照**没有这个键**（加它之前落的）—— 那是正常情况，不是损坏。
    """

    __tablename__ = "agent_task_checkpoints"
    __table_args__ = (
        # 每任务至多一条：恢复只认最新断点，多写一条就是「哪条有效」的歧义
        Index("ix_agent_task_checkpoints_task", "task_id", unique=True),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(12), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AgentTaskDecision(Base):
    """HITL 待决/已决：撞上 `needs_approval` 的工具时停下来等人点头（阶段 2）。

    形状照 `models/utilities.py` 的 `approvals`（DML 审批）—— 那已经是本仓
    「**停下来 → 落 MySQL → 在另一个 HTTP 请求里放行 → 再执行**」的对口范式，
    且提出请求的那条 SSE 早就结束了。

    🔴 **「一次性授权」落在哪一列**：不是 `grant_id`，而是**这一行的 `status`**。
    闸门是 `decide` 的第一句 CAS（谓词写死 `status='pending'`，`rowcount==1` 才算拿到
    这次授权），它与下面改 `agent_tasks` 的那句**在同一个事务里** ⇒ 没有窗口，
    两次并发批准只有一次能过。

    ⚠️ **`grant_id` 现状是「只写不读」**：服务端签发、落库、`GET` 时剥掉，
    但**今天没有任何地方拿它做判断**（批准端点收的是 `decision_id`）。
    它留在表里是为**跨用户 HITL**（批准人 ≠ 提问人）预留的凭证位 —— 那时
    「谁批准」不再由 URL 上的拥有者作用域保证，需要一件能被核验的东西。
    ⇒ **别把它当现行闸门**，也别因为「没人用」就顺手删列（列在，迁移不用再来一次）。

    🔴 **它只负责「决定落了」，不负责「接着跑」**：任务行被放回 `running` 且
    **`owner_instance` 同时置空**，执行体由**端点**在返回之前用
    `runner.begin_after_decision`（内部 CAS = `claim_after_decision`，谓词
    `status='running' AND owner_instance=''`）重新认领。两步必须分开写：起执行体是
    另一个协程、另一条调用栈，SQL 事务里等不了它。
    ⇒ 崩溃窗口的残留形态是 `running` + 无主 + 租约空，由 `reconcile_on_startup`
    收敛成 `paused`（有断点）/ `failed`（没有）—— 而不是卡在 `running` 骗人。

    ⛔ **绝不接受客户端携带的「我已确认」标记**（那等于把高危工具的门交给客户端）。
    决定行绑 `(task_id, decision_id)`、**不绑工具** —— 绑工具的话，用户确认一次
    就能对**别的任务**复用同一把钥匙。

    ## 🆕 批 11：`reason_code` + `reason` —— **为什么要他来批**

    在这之前，待决行只说得清「批哪个工具、什么入参」，**说不了「为什么轮到你」**。
    对 `needs_approval` 那条路这没问题（理由就是工具本身高危）；但批 11 起多了
    **政策升级**那条路：同一个待决界面，用户可能是被一个 `ssrf_internal` 拦下来的，
    也可能是同一个码**第 3 次**命中才升上来的 —— 而两者在界面上**长得一模一样**。

    🔴 **两列分工，⛔ 不是冗余**：`reason` 是**给人看的那句话**（`PolicyDeny` 的原文，
    闸门里人写的），`reason_code` 是给机器判的有限枚举（`policy.CODE_*`）。
    ⚠️ **⛔ 别只留 `reason_code` 靠前端按码拼文案** —— `policy.py` 的 docstring 里那条
    纪律写死了：`code` 只用来**判**、不来**生成**文案（同一个码在不同上下文里措辞不同）。
    ⚠️ 也⛔ 别只留 `reason`：那样"这一行是政策升级出来的吗"只能靠文本比对，
    正是 `policy.py` 存在的理由。

    ## 🔴 `''` 是**如实**的取值，不是"编一个像事实的默认值"

    两列都 `NOT NULL DEFAULT ''`（补列必须带 `DEFAULT`，否则 MySQL 严格模式报 1364）。
    存量行回填成 `''` = **「这条待决行不是政策升级出来的」** —— 而那是**真的**：
    政策升级这条路（`_apply_policy_deny` 的 `escalate` 档）在批 11 之前不存在。
    ⇒ 这一处与 `rounds` / `total_timeout_ms` 那两条「拒绝编默认值」**不矛盾**：
    那两条防的是"给**未知**编一个**像已知**的值"，而这里 `''` 表达的是**确定的无**。
    """

    __tablename__ = "agent_task_decisions"
    __table_args__ = (
        # 「某任务还有没有待决」与「某任务的所有决定」两个查询面
        Index("ix_agent_task_decisions_task_status", "task_id", "status"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    # 🔴 服务端签发的一次性授权令牌。**今天只写不读**（见类 docstring）：
    # 从不接受客户端传回，`GET` 时也剥掉 ⇒ 它既不在请求体里、也不在响应里。
    # 留列是为跨用户 HITL 预留的凭证位，别当现行闸门、也别顺手删。
    grant_id: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    tool: Mapped[str] = mapped_column(String(128), default="")
    # 待批的入参。**原样存**（审批人必须看得到自己要批什么），展示层负责截断。
    args: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    decided_by: Mapped[str] = mapped_column(String(64), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # 🆕 批 11：这次为什么要人来批（见上面那段）。
    # `''` = **不是政策升级出来的**（`needs_approval` 那条路 / 批 11 之前的存量行）。
    # ⚠️ 48 与 `AgentPolicyHit.code` **同宽**（两处存的是同一个枚举）。
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False, default="")
    #: 闸门里那句人写的拒绝原文（`str(deny)`），逐字存、⛔ 不重新生成。
    #: 512 是上限：今天最长的拒绝文案约 80 字，留足余量而不用 `TEXT`
    #: （`TEXT` 在 MySQL 上不进行内、读它有额外一次 IO，而这一列是**审批人每次都在读**的）。
    reason: Mapped[str] = mapped_column(String(512), nullable=False, default="")


class AgentPolicyHit(Base):
    """🆕 批 11：**政策命中的计数台账** —— 同一任务 × 同一码命中了几次（§10 ③④）。

    ## 这张表补的是「认得出**它在试探**」这件事

    `POLICY_SEVERITY` 只说"这一条该拒"，说不了"**这是第几次**"。而单次越界多半是
    模型笔误（⇒ 拒绝就够了），**同一任务内重复捶**才是它在试探（⇒ 该停下来问人）。
    计数落在**任务 × 码**这一格上，正是为了答后者。

    ## 🔴 为什么不复用 `_ToolBreaker`（批 10 那个）

    两件事的**处置方向相反**：熔断问「这个**服务**坏了吗」（处置=摘工具），
    政策命中问「这个**模型**在试探吗」（处置=升级人审 / 终止）。共用一份计数会把
    两组阈值搅在一起 —— 而它们**今天就已经是分开的**（`loop.py` 的判据本来就是两条）。
    ⚠️ **顺带订正一处措辞**（落地实测）：设计稿 §10 ④ 写的是"不复用批 10 **熔断表**"，
    但 `_ToolBreaker` **不是表、是进程内对象**（`loop.py:619`）⇒ 那句话里"表"字是虚的。
    决策本身（**另开一份、不共用**）不变，此处记一笔免得下一个人去找那张不存在的表。

    ## 🔴 只有 (task_id, code) 唯一索引，且它**是**正确性锚

    计数靠"先查后写"（同一个任务内的调用是**串行**的：租约保证一个任务只有一个执行体，
    而循环内一次只跑一个工具调用）⇒ 复合唯一索引是让"并发下也不会落两行"这件事
    **由数据库兜住**，⛔ 不靠调用方自觉。⚠️ `hits` 那列不是一个可累加的账 —
    它必须与"有没有这一行"一起读，两处对不上就是漂了。

    ## ⚠️ 与 `agent_tasks` 一样**不入 TTL**（登记项，⛔ 不是遗漏）

    `agent/retention.py` §5.4 那张权威动作表管三张表 + 两张子表，**没有本表**
    （`agent_tasks` 自己也不入）。⇒ 本表的增长正比于**真实拦截次数**、⛔ 不正比于流量
    （一条 policy 都不命中就一行都不写），而且它同时是一份**命中台账**，
    天然属于"要留证"的那种数据。**若要清理它，必须单独定口径**（与 `agent_eval_*`
    同一处境：不清理是有意的，不是忘了）。
    """

    __tablename__ = "agent_policy_hits"
    __table_args__ = (
        # 🔴 索引写在**模型**上（⛔ 别只写在迁移里）：兜底腿走 `__table__.create`
        # 自动带上，走兜底的库才不会缺索引（同 `ensure_agent_eval_tables` 那段）。
        # 🔴 **unique=True 是这张表的正确性锚**，不是性能优化（见类 docstring）。
        Index("ix_agent_policy_hits_task_code", "task_id", "code", unique=True),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(12), nullable=False)
    # `policy.py` 的 `CODE_*` 之一。⚠️ 长度按**最长那个码**留余量：码是代码里的常量，
    # 加长它是一次发版 ⇒ 列宽不该成为"加一个码"的隐性门槛（`String(48)` 足够）。
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    # 累计命中次数（≥1 才有这一行）。⚠️ 它**不是** `count(*)` 的缓存 ——
    # 一次命中只写一行、`hits` 自增，行数与命中次数**不相等**（别拿行数当计数）。
    hits: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # 排序/展示用这一列（同 `agent_config_changes`：秒级，同秒并列顺序**不保证**）。
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
