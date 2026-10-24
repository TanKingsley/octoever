"""效果评估（批 12）—— 评估集 / 回放运行 / 回放条目**四张表** ＋ 配置变更记录**一张**（批 14b）。

📐 权威稿：`docs/archive/agent-effect-evaluation-design.md`（§3.1 / §4.2 定形状，§5 定口径）。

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
⇒ 🔴 **本文件五张表全部不入 TTL**，与 `agent_tasks` 同款（`retention.py:35` 那句先例）。
若日后要清理，必须**单独定口径**，⛔ 别顺手挂到现有的 TTL 上。

## 🔴 第五张表（`agent_config_changes`，批 14b）**为什么落在本文件**

它是"变更记录"，听起来像审计，其实是**回放时间线的尾端**：上面四张表的
`runs_timeline`（`agent/evaluation.py`）能告诉你"第 N 次回放跑的时候用的是哪份正文"，
但答不出"**我改了、还没跑**"这一格 —— 而那正是调优闭环里最常站的位置。
⇒ 它与评估集**同一生命周期、同一读者、同一不入 TTL 的理由**，⛔ 不是 `audit_log`
的一个分支（那栏记的是"人做了什么操作"，本表记的是"**平台可观测的状态迁移**"，
§4.5.5 已拍板）。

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
from typing import Any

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

    # —— 人工评分（设计稿 §5.4「哪边好由人看」的唯一落点）——

    # 三档：`good` / `fair` / `bad`。🔴 **空串 = 还没评**（⛔ 不是"评了差"）——
    # 这是一个**已知状态**，所以用 `NOT NULL DEFAULT ''` 而不是可空列：
    # 存量行确实"没有评分"，空串正是它的正确读法（与 `rounds` 那种"信息本来不存在
    # 所以必须 NULL"的形状不同，别照抄那边）。
    #
    # 🔴 **评分落在 item（一条答案）上，⛔ 不落配对**：同一条答案换一个比对对象时，
    # 人给的判断不该变；配对级评分会让"哪边好"随"跟谁比"漂。
    rating: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    # 打分人的用户名快照（⛔ 不是外键，同 `created_by` 口径）。
    rated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # 未评 = NULL（与 `rating` 的空串同进同退；清除评分时一并置空）。
    rated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class AgentConfigChange(Base):
    """一次**平台可观测的配置状态迁移**（批 14b）。

    📐 权威稿：`docs/archive/agent-closed-loop-design.md` §4.5。

    ## 它唯一不可替代的贡献是**尾端**

    时间线上相邻两段（`runs_timeline`）已经能看出"这两次用的正文不一样"。
    本表补的是**改了但还没跑回放**的那一次 —— 那种改动今天在任何界面上都不存在。
    ⛔ 别把它当"回填能力"去重复建设：它**不是**时间线的替代品，是它的最后一段。

    ## 只记两种 `kind`，⛔ 不记第三种

    - `skill_body` —— `target` = 技能 id，值是**归因值**（`版本号+内容摘要前 8 位`，
      `skills/uploaded.py::attributed_version`）。
      🔴🔴 **正文绝不入表**：盘是唯一真值。把几万字的正文抄进库里，等于造出
      **第二份真值**，而它一定会与盘漂开（改了盘没记录、restore 换了盘没记录）。
    - `skills_enabled` —— `target` = `''`（一个空间只有一份勾选），值 = 一份勾选列表。

    ⛔ **不记"谁改的"**（§4.5.5 已拍板）：那栏留给 `audit_log`，两处记同一件事必然漂。
    ⛔ **不记内置方案/流程的名册**：那是代码常量，真值是 git。

    ## 🔴🔴 `after` 是**权威值**，`before` 只是**观测值**

    三个 setter（`agent_config_store.py` 的 `set_scenario_ids` / `set_flow_id` /
    `set_uploaded_skill_ids`）**各自 `@_config_locked`**（三次独立加锁），所以
    `before` 只能在锁外读 ⇒ **并发保存会让两条记录的 `before` 相同**。
    🔴 **如实标成"平台观测到的事实"**，⛔ 别为此把三个 setter 收成一次锁 ——
    那是改既有写侧，代价远大于这一栏的精度。

    ## ⚠️ 同秒并列的顺序**不保证**

    `created_at` 是全仓口径的**秒级** `DateTime`（同 `agent_eval_*`）。同一秒内落两行时
    `ORDER BY created_at` 的顺序不确定 ⇒ 🔴 **界面上不许对同日同秒的变更做先后解读**
    （"先改了 A 再改了 B"这种句子在这张表上答不出来）。⛔ 别加 `seq` 来"修"它：
    变更不是有序事件流，是一次次独立的状态迁移。
    """

    __tablename__ = "agent_config_changes"
    __table_args__ = (
        # 🔴 索引写在**模型**上（⛔ 别只写在迁移里）：兜底腿走 `__table__.create`
        # 自动带上，走兜底的库才不会缺索引（同 `ensure_agent_eval_tables` 那段）。
        # 查询形状 = 「本空间最近的 N 条」⇒ 复合索引，⛔ 不给 tenant_id 单开一个。
        Index("ix_agent_config_changes_tenant_created", "tenant_id", "created_at"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    # 🔴 **两种用途，⛔ 别当成"永远是某个空间"**：`skills_enabled` ⇒ 那个空间的 id；
    # `skill_body`（上传 / 卸载技能）⇒ **平台级**，存空串哨兵
    # （`agent/config_changes.py::PLATFORM`）—— 上传技能不属于任何空间，
    # 但它改掉的那份正文影响每一个空间的回放。读面必须**连同**本空间的一起回
    # （`list_changes` 那个 `in_` 就是干这个的）。⚠️ 空串非 NULL 在本仓有先例
    # （`notification_channels.owner_user_id`）。
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # 只有两种取值：`skill_body` / `skills_enabled`（见类 docstring）。
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    # `skill_body` ⇒ 技能 id；`skills_enabled` ⇒ 空串。**不是可空列**：
    # 空串与非空串在 SQL 上是两种形状，而 `skills_enabled` 的"没有目标"
    # 是一个**已知值**，⛔ 不是"不知道"（那才是 NULL 的语义）。
    target: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # 三态：`NULL` = 之前观测不到（没装过 / 读不出），有值 = 观测到的那份。
    #
    # ⚠️ 标注是 `Any` 而**不是** `dict`：这一列**按 `kind` 装两种形状** ——
    # `skill_body` ⇒ 归因值（`str`）、`skills_enabled` ⇒ 一份勾选（`list[str]`）。
    # 🔴 **刻意不套一层 `{"v": ...}`**：套了之后每一条读侧都要先解包（而解错一层
    # 就是静默拿到一个 dict 当版本号显示）。两种形状由 `kind` 唯一决定，
    # 那已经是一个**结构上**的判别式，⛔ 不需要再加一层。
    # ⚠️ `mapped_column(JSON)` 显式给了类型 ⇒ SQLAlchemy 不从标注推导，
    # `Any` 是这里唯一诚实的写法（同 `agent_turns.rounds` 那类列的处理方式）。
    before: Mapped[Any] = mapped_column(JSON, default=None)
    # ⚠️ `after` 也**可空** —— 卸载是另一种终局，那里没有"新状态"。
    after: Mapped[Any] = mapped_column(JSON, default=None)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
