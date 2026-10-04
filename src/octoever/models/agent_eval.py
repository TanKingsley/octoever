"""效果评估（批 12）—— 评估集 / 回放运行 / 回放条目**四张表**。

📐 权威稿：`docs/agent-effect-evaluation-design.md`（§3.1 / §4.2 定形状，§5 定口径）。

## 🔴🔴 为什么另立四张表，**绝不进 `agent_turns`**

`agent_turns` 是**线上统计的分母**（`agent/stats.py:155-170` 的那条 SELECT）。回放样本
一旦混进去，完成率 / 分桶 / 覆盖率 / 按空间**全部口径被污染**；而且回放是**成批**产出的
（一次 `MAX_CASES 20 × 2 组 × R 次`），足以**淹没**真实流量（本机真实数据只有 133 条）。

⚠️ **别改成「给 `agent_turns` 加一列 `origin` 再过滤」**：那会让**每一个既有读方**
（stats / TTL / 会话 JOIN / `_turn_dict`）都必须记得加 `WHERE origin='live'`，
**漏一处就是静默污染**，而"漏没漏"没有任何闸门能查得到。独立表是**结构性**的，
过滤是**纪律性**的 —— 本仓一贯选前者。

**第二条独立成立的理由是 TTL**：`agent_turns` **在 30 天保留口径内**
（`agent/retention.py` 第 ③ 条），而评估集是**长期资产** —— 被清理掉等于整个评估体系归零。
⇒ 🔴 **本文件四张表全部不入 TTL**，与 `agent_tasks` 同款（`retention.py:35` 那句先例）。
若日后要清理，必须**单独定口径**，⛔ 别顺手挂到现有的 TTL 上。

## 🔴 两条建模纪律（照抄本模块既有决定，别重新发明）

**1. 没有外键、没有 CASCADE。** 理由与 `agent.py` 顶部那两条**逐字相同**：
`models/utilities.py` 的 `ensure_*` 兜底是**逐表** `__table__.create(engine)`，
父表不存在时 MySQL 上直接 FK 报错；且 SQLite 默认 `PRAGMA foreign_keys=OFF`，
依赖级联的用例在 SQLite 上是**空用例**。将来真要删评估集，用显式 DELETE。

**2. 排序一律用 `seq`，⛔ 不用 `created_at`。** `created_at` 是**秒级** `DateTime`
（全仓口径），同秒落两行时 `ORDER BY created_at` 顺序不确定 —— 而评估集的**用例顺序
是有意义的**（同一条问题配同一个 `repeat_idx` 才是配对样本，见设计稿 §5.3）。
⇒ `agent_eval_cases` 自带 `seq`，查询一律 `ORDER BY seq, id`。
`agent_eval_items` 的配对键是 `(case_id, repeat_idx)`，不是时间。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class AgentEvalSet(Base):
    """一个**评估集** = 一批问题（长期资产，⛔ 不入 TTL）。"""

    __tablename__ = "agent_eval_sets"
    __table_args__ = (
        # 列表页按租户查、按「最新在前」排。⚠️ 这里**可以**用 created_at 排序：
        # 它排的是**集合之间**的顺序，同秒并列只会让两个集合换个位置，
        # 不像用例顺序那样破坏配对语义（见模块 docstring 第 2 条）。
        Index("ix_agent_eval_sets_tenant_created", "tenant_id", "created_at"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    # 备注：**这条集子是用来验什么假设的**。留空不是错误（v1 不强制）。
    note: Mapped[str] = mapped_column(Text, default="")
    # 🔴 **是当时创建者的用户名快照，不是外键**（全仓 `created_by` 口径一致）。
    # 用户被删/改名之后这一列**不跟着变** —— 那是刻意的：回放记录要说得清"谁跑的"。
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AgentEvalCase(Base):
    """评估集里的一条问题（`seq` 决定顺序，见模块 docstring 第 2 条）。"""

    __tablename__ = "agent_eval_cases"
    __table_args__ = (
        Index("ix_agent_eval_cases_set_seq", "set_id", "seq"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    # ⚠️ **冗余 tenant_id**（能从 `set_id` 推出）。留着是为了**每条查询都能直接按租户过滤**，
    # ⛔ 不必先 JOIN 一遍 `agent_eval_sets` —— 少一次 JOIN 就少一次"某条路径忘了带租户条件"。
    # 🔴 代价：它必须与父集**始终一致**，写入时由同一处赋值（⛔ 别让调用方各填各的）。
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    set_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AgentEvalRun(Base):
    """一次**回放**（一批用例 × 一套配置快照）。"""

    __tablename__ = "agent_eval_runs"
    __table_args__ = (
        Index("ix_agent_eval_runs_set_created", "set_id", "created_at"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    set_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 🔴 **执行身份**（发起回放的超管用户名）。回放**没有 HTTP 请求** ⇒ 也就**没有
    # `Job` 的那个鉴权时刻**（`agent/runner.py:119-122`：「所有权限判断都必须发生在组装
    # Job 之前」）⇒ 鉴权时刻 = **发起回放的那一刻**，身份**存进这里**、而不是执行时去读。
    username: Mapped[str] = mapped_column(String(64), default="")
    # 人给这次回放起的名字，如 `改指令前`。**对照组就是靠它被人认出来的**。
    label: Mapped[str] = mapped_column(String(128), default="")
    # 🔴 **配置快照 = 对照组的定义**（设计稿 §4.3）。形状
    # `{"agent_config": {...}, "skill_versions": {"<技能 id>": "1.0.0"}}`。
    #
    # 🔴 **必须落库，⛔ 不读"此刻的配置"**：配置是**读时解析**的 ⇒ 管理员改一次勾选，
    # 所有历史回放都会被**按新配置解释**，等于给过去**编造**归因。
    # 这条理由与 `agent_turns.scenario_ids` 那条**逐字同源**（`agent.py` 那句
    # 「记挂上的、⛔ 非勾的」）。
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    # 每条的重复次数 R。⚠️ **v1 落 R=1**（已拍板），但**列照留** —— 加列要三腿同构，
    # 而"重复跑"是评估的常规下一步，⛔ 别等到那时再改 schema。
    repeat: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # running / done / cancelled / failed。⛔ 与 `agent_tasks` 的六态**无关**：
    # 回放没有暂停/恢复/挂起（设计稿 §4.5：后台串行批跑 + 可中止）。
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running", index=True)
    # 进度计数（跑完的条目数 / 计划总数）。**冗余但对"可中止的长跑"必需**：
    # 界面要显示进度，⛔ 不能每 2 秒 `COUNT(*)` 一次 items（那是成批写入的表）。
    done_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 中止请求。🔴 与 `agent_tasks.control_req` **同一形状、同一理由**：控制信号只能走
    # **DB 列 + 执行体边界轮询**，⛔ 别用进程内 `asyncio.Event`（多副本下拿不到，
    # `crawl/runner.py` 那个 409 就是反例）。
    control_req: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AgentEvalItem(Base):
    """回放里的**一条**（一次 case 的一次重复）—— 回放侧的分母。

    🔴 **回放侧没有线上统计那两个洞**（设计稿 §4.4），这条好在**结构上**：
    回放不走 `runner._finish_after_answer`（那里 `if not signal.hit` 刻意**不落**被暂停的
    那一次，见 `runner.py:224-234`）⇒ **每条 case 无论成败都必然产出一行**
    ⇒ 分母就是"跑过的 case"，**没有缺口**（也因此**不需要动 `runner.py`**）。

    🔴 但也**别**因此把本表的读面与 `agent_turns` 的读面混用：两张表的分母定义不同，
    指标**不可跨表相减**。
    """

    __tablename__ = "agent_eval_items"
    __table_args__ = (
        # 🔴 **配对样本的键**：同一条问题、第几次重复。设计稿 §5.3 的口径是
        # 「逐条配对，⛔ 不是两组均值」⇒ 这个索引就是配对 JOIN 的落点。
        Index("ix_agent_eval_items_run_case_rep", "run_id", "case_id", "repeat_idx"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    # ⚠️ 冗余 tenant_id，理由同 `AgentEvalCase`（写入由同一处赋值，⛔ 别各填各的）。
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    case_id: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    # 0 基。v1 恒为 0（R=1），列照留 —— 理由同 `AgentEvalRun.repeat`。
    repeat_idx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # —— 以下五列**逐字对齐 `agent_turns` 的同名列**，⛔ 别改形状/单位 ——
    # 两侧之所以分开建表是**分母不同**（见类 docstring），⛔ 不是"形状不一样"。
    # 保持同形是为了：对比两套配置时，人读的是同一批字段。
    unfinished: Mapped[str] = mapped_column(String(512), default="")
    iters: Mapped[int] = mapped_column(Integer, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    rounds: Mapped[list] = mapped_column(JSON, default=list)
    trace: Mapped[list] = mapped_column(JSON, default=list)
    answer: Mapped[str] = mapped_column(Text, default="")
    # 本次用的技能版本 map，形状与 `agent_turns.skill_versions` **逐字一致**
    # （`{技能 id: "1.0.0"}`）。✅ 回放**天然**拿得到它：快照是这次 run 自己绑定的。
    skill_versions: Mapped[dict] = mapped_column(JSON, default=dict)

    # —— 回放**独有**的三列 ——

    # 执行期**自己累积**的真实用量（含无工具轮），形状
    # `{"in": 8000, "out": 512, "cached": 1024, "cost": 0.15, "cur": "CNY"}`。
    #
    # 🔴 **这就是回放侧没有洞②（成本对不上）的原因**（设计稿 §4.4）：线上那边只能从
    # `cost_records` 反查而 `task_id` 又对不上（`cost/store.py` 把 label 直接当 task_id），
    # 回放是**自己跑的**，执行期直接累加即可。
    #
    # ⚠️ 三态同上：键**可缺** —— `cached` 缺 = **没这个数**（`cached: 0` 才是"一次没命中"）；
    # `cost` 缺 = **算不出钱** ⇒ 界面显示「—」，⛔ 别渲染成 `0.00`。
    usage: Mapped[dict] = mapped_column(JSON, default=dict)

    # 🔴 **回放中被判"拒绝"的工具名单**（`needs_approval=True` 的那些，设计稿 §4.5 已拍板：
    # 回放**没有人在旁边点头** ⇒ 直接判拒绝）。
    #
    # ⛔ **别把它并进 `error`**：那不是错误，是**这条链的既有语义**（线上换个场景也会走
    # 拒绝分支）⇒ 混进 `error` 会让"回放失败率"看起来凭空变高，而实际什么都没坏。
    #
    # 🔴 **三态**：`NULL` = 不知道/未采集（本批之前的行 —— 不过本表是本批新建的，
    # 所以今天是 `[]` 与 `["x"]` 两种）；`[]` = **知道且一次都没被拒**。
    # ⛔ 读侧别把"缺键"当"没拒绝"。
    denied_tools: Mapped[list] = mapped_column(JSON, default=list)

    # 执行期异常文本（截 512，与 `agent_turns.unfinished` 同宽同理由）。
    # ⚠️ 与 `unfinished` **不是一回事**：`unfinished` 是循环自己判的"为什么没出答案"
    # （触顶/超时/…），`error` 是**回放这条链自己抛了**。两条都要留。
    error: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
