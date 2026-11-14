"""NL2SQL 效果评估 —— **五张表**：评估集 / 用例 / 回放批次 / 逐条结果 / 标注决定。

## 为什么另立一套表，而不是复用 `agent_eval_*` 或 `query_history`

`query_history` 是**线上流量的流水账**：没有"标准答案"，也没有"同一批问题被反复问"的形状。
评估要的是**同一组问题、多批次、可比** —— 这正是它和流水的区别。混进流水表就永远
答不出"这次改动之后正确率是升是降"，而**每一个既有读方**（历史列表、统计、导流）
都得记得过滤，漏一处就是静默污染（这条理由与 `agent_eval.py` 抬头逐字同源）。

`agent_eval_*` 是**智能调度**的评估：字段是 `trace` / `usage` / `denied_tools`，
判据是"任务做完没做完"。NL2SQL 的判据是**结果集是否一致**，需要的列
（`expected_sql` / `result_match` / `cols_match` / `expected_row_count`）在那边**一个都没有**。
⇒ 不是"多几列"，是**判据不同**；合表只能得到一张一半列永远为空、两套口径互相看不懂的表。

## 三条建模纪律（照抄本模块既有决定）

**1. 没有外键、没有 CASCADE。** 理由与 `agent.py` / `agent_eval.py` 顶部逐字相同：
`models/utilities.py` 的 `ensure_*` 兜底是逐表 `__table__.create(engine)`，
父表不存在时 MySQL 上直接 FK 报错；SQLite 默认 `PRAGMA foreign_keys=OFF`，
依赖级联的用例在 SQLite 上是空用例。删评估集走显式 DELETE。

**2. 排序一律用 `seq`。** `created_at` 是秒级 `DateTime`，同秒落两行的顺序不确定；
而用例顺序**是有意义的**（与评估集的录入顺序一致，报告按它读）。

**3. 不入 TTL。** 评估集与回放是**长期资产**：被现有 30 天口径清理掉，等于"改前/改后"
的对比基线归零。若日后要清理，必须单独定口径，⛔ 别顺手挂到 `agent/retention.py`。

## 第五张表：`nl2sql_eval_reviews`

历史对话是**候选**，不是标准答案（拿模型当时生成的 SQL 当标准答案 = 用被测物定义
正确答案）。标注队列把「候选」交给人确认：采纳 ⇒ 建一条 `cases`，放弃 ⇒ 只留决定。
本表**只存决定**、不复制问题与 SQL —— 候选本身就在 `conversation_turns` 里，
复制一份会立刻开始漂移。⚠️ 待标注 = `conversation_turns` 减去本表已决定的
`source_id`，再减去问题已经进了 `cases` 的（同名问题不重复问人）。

⚠️ **所有失败都可以是"表不存在"**：评估的读面在表缺失时只会列不出东西，
看着像"还没跑过"，而写面要到录完用例点保存才 500。⇒ `ensure_nl2sql_eval_tables`
那条腿不可省（`models/base.py::init_meta_db`）。
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class NL2SQLEvalSet(Base):
    """一个评估集 = 一批「问题 + 标准 SQL」。**长期资产，⛔ 不入 TTL。**"""

    __tablename__ = "nl2sql_eval_sets"
    __table_args__ = (
        Index("ix_nl2sql_eval_sets_tenant", "tenant_id", "created_at"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 评估在**哪个数据源/库**上跑。空 = 该空间的默认库（与线上请求同一条解析路径）。
    datasource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    db_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    db_names: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class NL2SQLEvalCase(Base):
    """评估用例：一条自然语言问题 + 它的**标准 SQL**。"""

    __tablename__ = "nl2sql_eval_cases"
    __table_args__ = (
        Index("ix_nl2sql_eval_cases_set", "set_id", "seq"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    set_id: Mapped[str] = mapped_column(String(32), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    expected_sql: Mapped[str] = mapped_column(Text, nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class NL2SQLEvalRun(Base):
    """一次回放 = 在某一时刻、某一版配置下，把整个评估集跑一遍。"""

    __tablename__ = "nl2sql_eval_runs"
    __table_args__ = (
        Index("ix_nl2sql_eval_runs_set", "set_id", "created_at"),
        Index("ix_nl2sql_eval_runs_tenant", "tenant_id", "created_at"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    set_id: Mapped[str] = mapped_column(String(32), nullable=False)
    username: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # 人写的批次说明：`"改值索引前"` / `"v0.183 召回 TopK=8"`。对比表按它读。
    label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    # 产出这份结果的配置快照（模型名、候选数、TopK、缓存开关……）。
    # ⚠️ 它是**证据**不是契约：读的时候缺键一律当"未知"，⛔ 别按某几个键必存在来写代码。
    config_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    total_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    done_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 终局汇总（正确率 / 执行率 / 平均置信度 / 分类计数）。中途为 NULL。
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class NL2SQLEvalReview(Base):
    """标注决定：一条历史对话候选被采纳为标准答案，或被放弃。

    🔴 **只存决定，不复制候选**。候选本体在 `conversation_turns`；复制一份问题与 SQL
    会立刻开始漂移。待标注列表 = 对话轮次 **减去** 本表里已决定的 `source_id`，
    再减去问题已存在于 `nl2sql_eval_cases` 的（同一个问题不重复问人）。

    `decision`：`adopted`（已建用例）| `rejected`（不采纳）。
    """

    __tablename__ = "nl2sql_eval_reviews"
    __table_args__ = (
        Index("ix_nl2sql_eval_reviews_tenant", "tenant_id", "source", "created_at"),
        Index("ix_nl2sql_eval_reviews_source", "source", "source_id"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    # 候选来源。v1 只有 `turn`（conversation_turns）；留字段是为了不重做表。
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="turn")
    source_id: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, default="adopted")
    # 采纳时落到哪条用例（拒绝时为空串）。
    case_id: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    # 采纳时**实际写入**的标准 SQL（标注人可能改写过，与候选 SQL 不必相同）。
    expected_sql: Mapped[str] = mapped_column(Text, nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reviewed_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class NL2SQLEvalItem(Base):
    """回放里的一条：生成的 SQL、执行结果、与标准 SQL 结果集的比对结论。"""

    __tablename__ = "nl2sql_eval_items"
    __table_args__ = (
        Index("ix_nl2sql_eval_items_run", "run_id", "created_at"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    run_id: Mapped[str] = mapped_column(String(32), nullable=False)
    case_id: Mapped[str] = mapped_column(String(32), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 问题与标准 SQL 在这里**再存一份**：用例日后被编辑/删除，历史批次仍要能复现当时的判据。
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    expected_sql: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sql: Mapped[str] = mapped_column(Text, nullable=False, default="")
    validation_errors: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    exec_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    from_cache: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 指标口径（A2）—— **三态**，⛔ 别用 `nullable=False, default=False`：
    #   True  = 问题命中了语义指标（`pipeline` 返回的 `metric_hit` 非空）
    #   False = 没命中
    #   None  = 未知（历史批次、或那一版 pipeline 还没这个字段）
    # 命中率的**分母只能是"记录过的条目"**，把 None 当 False 会让旧批次
    # 把新指标的命中率拉成 0 —— 与 `accuracy` 那条「没测≠全错」是同一条纪律。
    metric_hit: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # 命中 ≠ 采用：True 表示这条 SQL **由口径直接生成**（未调用模型）。
    # 两个数分开报，才能回答「命中后到底用上了吗」。
    metric_first: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # 失败归因（O-13）：`recall_miss` / `hallucination` / `exec_error` /
    # `result_mismatch` / `unknown`；`''` / NULL = 这条没失败或没归因（旧行）。
    # 归类规则与顺序见 `nl2sql_eval.classify_cause` —— 顺序本身是判据
    # （降级态**必须** unknown，⛔ 不许判成 recall_miss）。
    cause: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cause_detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # 语义层术语命中数（O-10#4「无匹配术语」的判据）。**三态**：
    #   0    = 解析成功但一个术语都没匹配上（去看语义层配置）
    #   >0   = 命中数
    #   None = 未知（语义解析失败 / 旧批次）—— ⛔ 别当 0，那是「解析失败」不是「没配」
    semantic_terms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 标准 SQL 自己跑得通吗？跑不通的条目**不进正确率分母** —— 否则评估测的是标准答案。
    expected_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    expected_row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 核心判据：两侧结果**逐行多重集**比较（顺序无关）。None = 无法判（某侧没跑通）。
    result_match: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # 列名是否一致（顺序无关）。与 result_match **分开报**：列名不同但值一致，
    # 说明模型换了别名 —— 对业务是等价的，对下游拼表不是。别把两者合成一个数。
    cols_match: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # 宽松判据：值对、只是多给了展示列（枚举解码名 / 编码列）也算对。
    # 🔴 与 `result_match` **并列上报**，⛔ 不替代它 —— 严格口径是历史批次的基线。
    #   None = 没判定（标准 SQL 跑不通 / 截断 / 旧批次没有这一列）
    relaxed_match: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    match_detail: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    usage: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    elapsed_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 人工抽验（与 agent 评估同款三列；`''` = 未评）。
    rating: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    rated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    rated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)

    @property
    def outcome(self) -> str:
        """三分类：正确 / 结果不符 / 未能判定。报告按它分桶。"""
        if self.result_match is True:
            return "match"
        if self.result_match is False:
            return "mismatch"
        return "unknown"
