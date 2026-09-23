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
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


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
    # 🔴 **实际字段有六个，不是三个**（旧注释只列了共有的三个，会让下一个人以为
    # 「trace 里没有入参」而放弃一个本来做得成的功能）：
    #   `tool` · `iter`（0 基轮次号，2026-09 起）· `args`（截断 160）·
    #   `ok` · `elapsed_ms` · `summary`（截断 120）
    # `iter` 与 `args` **只在库里**，SSE 事件里没有（那边用 `idx="轮.slot"` 表达轮次）
    # ⇒ 加字段时**不必**回头改 SSE 事件，但**必须**同步本注释与
    # `agent/conversation_store.py::_turn_dict` 的注释（两处都是字段表的副本）。
    trace: Mapped[list] = mapped_column(JSON, default=list)
    # 触顶/超时原因**文本**（不是 bool）—— 刷新恢复后仍要看得到这条排障信息。
    # ⚠️ 非空的轮次**不进下一轮的历史**（截断的结论当完整答案回灌，模型会把半截当事实）。
    unfinished: Mapped[str] = mapped_column(String(512), default="")
    iters: Mapped[int] = mapped_column(Integer, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    # 仅展示用，**不参与排序**
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
