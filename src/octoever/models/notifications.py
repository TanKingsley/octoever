"""站内通知收件箱（`user_notifications`）。

## 🔴 为什么不是 `alert_history` 加两列

`alert_history`（`models/alerts.py`）是**发送流水**：一行 = 一次投递尝试，
**行上没有 owner 列、没有已读列**（个人可见性只能靠反查规则表模拟，
见 `api/routes_alerts.py::_other_private_rule_ids`）。收件箱要问的是另一个问题：
「**发给我的**、还没读过的是哪些」。两个问题的形状不同 ⇒ 两张表。
⛔ 别把两者合并：合并会立刻造出「同一行既是别人的投递记录又是我的未读」这种行。

## 🔴 本表的中心不变式：**行只在「值得说 + 用户不在场」时写**（2026-09-28 翻转）

⚠️ **它曾经是「站内行永远写、绝不判在场」，同日被用户推翻**：理由逐字见
`alerts/task_notice.py::_worth_telling` 与设计稿 §9.12 ④ —— 用户的原话是
「一般的消息没有必要站点提醒吧，我就发送个『你好』，也提醒一下你觉得合适吗」。
现在两个通道**同源**：先过 `_worth_telling`（值不值得说）再过 `_stale`（在不在场），
两关都过才出，站内与站外要么都有、要么都没有。

🔴 **两处判定都不在本表、也不在 `alerts/inbox.py`** —— 它们都在**调用方**
`alerts/task_notice.py::deliver_task_notice` 里，且 `_stale` 全模块只有那一次调用。

⚠️ **类型隔离本身**（旧不变式里唯一仍然成立的一半）**保留**：写入侧的信封
`InboxItem` 结构上仍然没有 `last_viewed_at`、`add()` 仍然只收它一个 ——
本模块**够不到**在场值，改判据只能改调用方，⛔ 别在这里加一句 `if _stale(...)`。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class UserNotification(Base):
    """一条「发给某个用户」的站内通知。

    ⚠️ **它不是告警**：不经过 `deliver_alert`、不选渠道、不写 `alert_history`。
    产出方目前只有智能调度任务（`alerts/task_notice.py`），但本表刻意是**平台设施**
    （端点归 `NON_MODULE_ROUTES`）—— 产出方以后会变，届时不该因此搬表。
    """

    __tablename__ = "user_notifications"
    __table_args__ = (
        # 🔴 幂等键。唯一约束是**唯一的**竞态安全实现 —— 先 SELECT 再 INSERT 是 TOCTOU
        # （两个执行体可能同时写同一条终局）。
        # ⚠️ 三列里的 owner_user_id **必须是空串语义之外的有值列**：本表不存在租户级行
        # （见 `alerts/inbox.py` 构造器的 ValueError）。若把它改成可空，MySQL 唯一索引里
        # NULL 互不相等 ⇒ 这条约束**形同虚设**（同键能存无数行），正是 `AlertChannel` 记着的那条教训。
        UniqueConstraint("tenant_id", "owner_user_id", "dedupe_key",
                         name="uq_user_notifications_dedupe"),
        # 列表查询（created_at DESC）与保留上限的裁剪共用这一条。
        # ⚠️ 未读数（`read_at IS NULL`）**刻意不单建索引**：它先被这条索引收窄到
        # 「这一个用户的行」（≤ `_RETENTION` 条），再判 read_at 是纯内存过滤。
        Index("ix_user_notifications_owner_created",
              "tenant_id", "owner_user_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: 收件人。**用空串而非 NULL** 只是给 DDL 一个确定的形状 —— 本表的行**永远有值**，
    #: 空串在构造层就被拒（`NotificationInbox.__init__`）。
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 事件种类。🔴 **刻意复用 `agent_tasks.status` 的词表**（`agent/task_store.py` 的
    #: `STATUS_*`）：`completed` / `failed` / `waiting_human`。
    #: 再造一套（`task_done` / `task_approval`）会立刻产生「两张词表谁映射谁」的漂移。
    #: ⛔ `paused` / `waiting_event` / `running` **永不出现**（它们不是终局、也不需要用户动手）。
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    #: 关联的任务行 id。用于排障与将来的深链（`/agent` 今天还不吃 query，见设计稿 §5.4）。
    task_id: Mapped[str] = mapped_column(String(12), nullable=False, default="")
    #: 领域引用：`waiting_human` 行填 `agent_task_decisions.id`，终局行填 `""`。
    #: ⚠️ 与 `dedupe_key` **分开**：后者是内部唯一令牌（格式归写入侧所有），
    #: 前者是一个真实存在的外键值（将来要在抽屉里直接批准/拒绝，要的是它）。
    ref_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 🔴 `title` / `body` 落的是**渲染好的文案快照**，不是读时现取的派生品。
    #: 收益：抽屉列表不必 JOIN `agent_tasks`，也不必处理「任务行不在了」的降级分支。
    #: ⚠️ 代价如实登记：模板改了之后**老行仍显示旧措辞**（可接受 —— 通知本来就是
    #: 一份「当时发生了什么」的记录）。
    title: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    #: 🔴 幂等键，两类前缀（判据见 `alerts/inbox.py::dedupe_key_of`）：
    #: `terminal:<task_id>` / `approval:<decision_id>`。
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)
    #: **`NULL` = 未读。** 本仓状态迁移一律用时间戳表达（`decided_at` / `last_viewed_at`），
    #: `NULL` 一致地表示「这件事从没发生」；用布尔 `read` 会丢掉「什么时候读的」。
    read_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
