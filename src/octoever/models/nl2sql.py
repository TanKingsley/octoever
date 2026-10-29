"""NL2SQL conversation, history, few-shot, prompt templates."""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    turns: Mapped[list["ConversationTurn"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan"
    )


class ConversationTurn(Base):
    __tablename__ = "conversation_turns"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(
        String(12), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    columns: Mapped[list] = mapped_column(JSON, default=list)
    columns_summary: Mapped[str] = mapped_column(String(512), default="")
    executed: Mapped[bool] = mapped_column(Boolean, default=False)
    execution_error: Mapped[str] = mapped_column(Text, default="")
    key_insight: Mapped[str] = mapped_column(Text, default="")
    insight: Mapped[str] = mapped_column(Text, default="")
    followup_questions: Mapped[list] = mapped_column(JSON, default=list)
    analysis_type: Mapped[str] = mapped_column(String(64), default="")
    rows: Mapped[list] = mapped_column(JSON, default=list)
    rag_meta: Mapped[dict] = mapped_column(JSON, default=dict)

    conversation: Mapped["Conversation"] = relationship(back_populates="turns")


class HistoryEntry(Base):
    __tablename__ = "query_history"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    dialect: Mapped[str] = mapped_column(String(32), default="SQL")
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    from_cache: Mapped[bool] = mapped_column(Boolean, default=False)
    insight: Mapped[str] = mapped_column(Text, default="")
    followup_questions: Mapped[list] = mapped_column(JSON, default=list)
    analysis_type: Mapped[str] = mapped_column(String(64), default="")
    rag_meta: Mapped[dict] = mapped_column(JSON, default=dict)


class FewShotExample(Base):
    __tablename__ = "fewshot_examples"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    tables: Mapped[list] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(String(512), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)


class PromptTemplate(Base):
    __tablename__ = "prompt_templates"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(String(512), default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    user_prompt: Mapped[str] = mapped_column(Text, default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    #: 🆕 批 3（报告提示词管理层）：**谁建的**。空串 = 空间公共（存量行全是空 ⇒
    #: 行为不变）。个人模板只在建它的人的计划里出现 —— 列表对别人**不出现**，
    #: ⛔ 不是"出现但不可点"（那等于泄露了别人怎么写口径）。
    owner: Mapped[str] = mapped_column(String(128), default="")
    #: 🆕 `tenant` 空间公共 / `personal` 私有。个人模板**不参与 `is_default`**
    #: （默认项是"新建时的预置"，个人靠显式选择）。
    scope: Mapped[str] = mapped_column(String(16), default="tenant")
    #: 🆕 这条模板属于哪条链：`nl2sql`（存量全是它）/ `report_narrative`。
    #: 🔴 不加这一列 ⇒ 报告的文风模板会出现在问数的提示词下拉里，反之亦然，
    #: 而两边都不会报错（各自只是多了一个"看起来能用但填不上"的选项）。
    kind: Mapped[str] = mapped_column(String(32), default="nl2sql")


class AgentPromptHistory(Base):
    """`agent` 系统提示词的**历史版本**（工作台「提示词」分组的快照 / 回滚）。

    ## 为什么是独立一张表，而不是给 `prompt_templates` 加列

    `prompt_templates` 是**问数模板库**（用户能建 N 个、能选默认）——一个"当前值"语义的
    表。历史版本是**一对多**的时间序列，塞进去要么用 JSON 列（就没法按版本排序/分页），
    要么加 `prev_id` 自链表（那等于把这张表变成两份语义混用）。
    独立表还有个直接好处：**删模板时历史不必跟着走**（历史是审计物证，
    ⛔ 别让它随被审计对象一起消失）。

    ## 🔴 `tpl_id` **不是外键**（与 `agent_turns.conversation_id` 同一条理由）

    外键会让「删掉模板」变成"要么删不掉、要么历史级联消失"，而这两条都不是我们要的。
    它只是一个**命名空间内的字符串引用**：`agent_default_<md5(tenant)[:6]>`（见
    `api/deps.py::get_aux_prompt`）。

    ## ⚠️ 存的是**被替换掉的旧值**，不是新值

    语义是"保存前先给旧值留档"（见 `api/routes_agent.py::put_agent_prompt`）——
    这样"回滚到某一条"就是"把那条的内容写回去"，而**回滚本身也会走同一条留档路径**
    （⇒ 回滚可撤销，不会把当前值凭空丢掉）。⛔ 别改成存新值：那样"最新一条"与
    "当前值"永远重复，而**当前值反而没有留档**（它才是要保护的那个）。
    """

    __tablename__ = "agent_prompt_history"
    # ⚠️ **元组形态**（本文件其余模型用的是裸 dict）：`RUF012` 警告的是"可变的类属性"
    # ——dict 挂在类上，运行期谁改一下就是**全局**生效。元组是不可变的，于是这条
    # 警告从**根上**不成立（不是加 noqa 压掉）。SQLAlchemy 两种形态都认（元组末尾
    # 那个 dict 就是表参数），schema 产出逐字相同。
    __table_args__ = ({"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},)

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    # 🔴 查询主键：历史一律**按模板 id**取（跨租户不可能撞 —— 模板 id 里带了租户哈希）
    tpl_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # ⚠️ 冗余存一份租户：`tpl_id` 里的哈希**不能反解**，没有它就答不出"这行属于谁"，
    # 而多租户下"答不出归属"等于不能清理、不能审计。与 `agent_turns.tenant_id` 同款。
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    # 操作人用户名（审计：出事了要答"谁在什么时候把提示词改成了这样"）
    author: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class PromptTemplateHistory(Base):
    """问数 Prompt 模板的**历史版本**（版本号 / 快照 / 回滚，P1-1）。

    ## 与 `agent_prompt_history` 的关系：同一套语义、**不同一张表**

    那张存的是**单条**系统提示词（每个空间一份）；这张存的是**多模板库**里每个模板的历史
    （`prompt_templates` 允许用户建 N 个）。两者都遵循「保存前先给**旧值**留档」，但
    快照的**宽度不同**：模板有四段可编辑内容（名称/说明/System/User），只存 `system_prompt`
    会让「回滚」只退回一半 —— 名称还是新的、User Prompt 还是新改的，用户以为全回去了。

    ## 🔴 `version` 存在这里，**没有**给 `prompt_templates` 加列

    本仓的用户部署是 **create_all 模式**（没有 `alembic_version`）：`create_all` 只建缺失的表，
    **不会给已存在的表加列**。给 `prompt_templates` 加 `version` 就得再补一条 `ensure_*_column`
    兜底腿，而版本号本身是**历史序列的属性** —— 现存 histories 的最大 version + 1 就是当前版本，
    没有第二条真值源。⛔ 别改成"主表加列 + 两处同步"：那样漂移的形态是「界面显示 v3、
    历史里最新是 v2」，且永远不会报错。

    ## ⚠️ `template_id` **不是外键**（与 `agent_prompt_history.tpl_id` 同一条理由）

    删模板时历史**必须留存**（它是审计物证：谁在什么时候把它改坏了）。外键会让删除
    要么失败、要么级联抹掉证据，两条都不是要的。
    """

    __tablename__ = "prompt_template_history"
    __table_args__ = ({"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},)

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    #: 被留档的模板 id（`prompt_templates.id`，12 位 hex 或 `agent_default_*` 这类辅助 id）
    template_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: 冗余存租户：模板 id 里**没有**租户哈希（与 `agent_prompt_history.tpl_id` 不同）
    #: ⇒ 没有这一列就答不出归属，清理与审计都做不了。
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: 这一份快照对应的版本号（1 起）。当前版本 = 本表最大 version + 1。
    version: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(String(512), default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    user_prompt: Mapped[str] = mapped_column(Text, default="")
    #: 操作人（审计：出事了要答"谁把它改成这样"）
    author: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class InsightTemplate(Base):
    __tablename__ = "insight_templates"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(String(512), default="")
    insight_system_prompt: Mapped[str] = mapped_column(Text, default="")
    followup_system_prompt: Mapped[str] = mapped_column(Text, default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    json_format: Mapped[str] = mapped_column(String(64), default="")
    json_template: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class InsightFeedback(Base):
    __tablename__ = "insight_feedback"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, default="")
    sql: Mapped[str] = mapped_column(Text, default="")
    insight_text: Mapped[str] = mapped_column(Text, default="")
    rating: Mapped[str] = mapped_column(String(16), default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
