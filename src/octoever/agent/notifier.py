"""任务通知的**注入接缝**（挂起唤醒批的「完成提醒」那一半）。

⚠️ 本模块只**递信封**，不决定发不发、更不写任何一行：站内收件箱与站外推送的**两份产出**
都在同一个投递函数里（`alerts/task_notice.py::deliver_task_notice`）—— `agent/` 这侧
刻意不知道有「站内/站外」这件事（⛔ 也**不许**知道：`octoever.alerts` 不在
`test_agent_tools.py` 的白名单里，这里 import 它当场红）。

## 🔴 为什么必须是注入，不能直接 import

`tests/test_agent_tools.py::_violations` 是**白名单**闸门，`ast.walk` 整个文件
（连函数内的懒导入都拦）：

    _ALLOWED_OCTOEVER = {"config", "utils", "models", "cost", "llm", "db", "metrics_business"}

`octoever.alerts` 不在里面 ⇒ 在 `runner.py` 里写一句
`from ..alerts.senders import deliver_alert` 会**当场把这个用例打红**
（这是好事：它逼着投递策略待在 alerts 那一侧）。

本仓既有的注入先例：`ScheduleEngine.set_executor`（`tenant.py:48`）、
`reconcile_on_startup(*, held=...)`、`begin_resume(*, lock=...)`、
`mcp/client.py` 的 caller_token。同一个形状，同一个理由。

## 🔴 两件事这个模块**刻意不做**

1. **不做判定**（「该不该推」）。判定是**投递策略**，住在 `alerts/task_notice.py`
   —— 它要读 `agent_presence_window_s`、要判 `last_viewed_at`。放这里会让
   `agent/` 知道通知的事，而这份通知单是 alerts 的产物。本模块只**递信封**。
2. **不抛**。终局落库是主线，通知是支线：支线炸了**绝不能**把主线带下水。
   没接 notifier（单测、未接线的部署）⇒ 静默跳过，不是错误。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskNotice:
    """一条「任务到了一个要告诉你的时刻」的信封。**扁平**，字段全是那一刻手里就有的东西。

    ⚠️ 曾叫 `TerminalNotice`（只有终局两档时）；站内通知批之后它有**三档**，且
    `waiting_human` 只在**站外推送的那一半**之外单独出站内行 ⇒ 名字里的 `Terminal`
    变成了假话，故改名。⛔ 别再叫回 `TerminalNotice`。

    🔴 它**只带事实，不带措辞**：文案由投递侧自己写。理由是这个信封会跨到
    `alerts/`（邮件正文、企微卡片都从它派生），而「怎么跟用户说」是通知的事。

    ⚠️ **没有 `role`**：通知的收件人是发起人本人（用户拍板），与角色无关；
    带上它只会让投递侧有理由去做「按角色决定发不发」这种没人要求过的事。

    ⚠️ `last_viewed_at` **必须由调用方重新读一行拿到**（`store.get(task_id)`），
    ⛔ 不许用循环开始时那份 —— 那一份是**挂起前**的，而用户恰恰可能是在
    等待期间/收尾期间看的这条任务。判在场用的是**终局这一刻**的值。
    """

    task_id: str
    tenant_id: str
    username: str
    #: `completed` / `failed` / `waiting_human` —— ⚠️ **只有这三档**会走到这里
    #: （见 `runner._emit_terminal`）。`paused` / `waiting_event` / `running` **永不出现**：
    #: 前两档是「还能自己醒过来的停」，第三档不是终局，它们都不会走到 `_emit_terminal`。
    #: 🔴 词表刻意与 `agent_tasks.status` 是**同一套串**（`task_store.py`），
    #: ⛔ 别在这里另造 `task_done` / `task_approval` 之类的近义词。
    status: str
    question: str
    answer: str
    #: 终局那一刻重读到的「最后一次有人看这条任务」的时间；`None` = **从没看过**。
    #: ⚠️ **只有站外推送那一半读它** —— 站内行永远写、绝不判在场（见 `alerts/inbox.py`）。
    last_viewed_at: datetime | None
    #: 🆕 领域引用：`waiting_human` 时是 `agent_task_decisions.id`，其余档恒 `""`。
    #: 只用来算站内通知的幂等键（同一任务**可以**多次请求确认 ⇒ 键必须含它）。
    ref: str = ""


#: 投递函数。`None` = 没接线（测试 / 未接入部署）⇒ `notify_terminal` 静默返回。
_notifier: Callable[[TaskNotice], Awaitable[None]] | None = None


def set_notifier(fn: Callable[[TaskNotice], Awaitable[None]] | None) -> None:
    """由**组装根**（`main.py`）调用一次，把投递策略接上。

    ⚠️ 允许传 `None`（解绑）：用例之间要互相隔离，没有这个口子就会变成
    「一个用例装了 notifier，后面所有用例都带着它跑」那种跨用例污染。
    """
    global _notifier
    _notifier = fn


def has_notifier() -> bool:
    """有没有接线。**只给用例与排障用** —— 生产代码别拿它当分支条件。"""
    return _notifier is not None


async def notify_terminal(notice: TaskNotice) -> None:
    """递一条任务通知。**永不抛**（见模块 docstring 第 2 条）。

    🔴 **调用方必须 `await` 它**（不是 `create_task`）：慢的那一半
    （网络发送、重试）由**投递侧自己** fire-and-forget 出去并持强引用
    （见 `alerts/task_notice.py`）。这里若也 `create_task`，那条 task 的返回值
    没人持有 ⇒ 可能被 GC 回收 ⇒ **告警静默不发**（本仓记过档：`crawl/runner.py`
    的 `_INFLIGHT` 就是为这件事存在的）。
    """
    fn = _notifier
    if fn is None:
        return
    try:
        await fn(notice)
    except Exception as e:  # noqa: BLE001 —— 见模块 docstring：支线绝不带崩主线
        logger.warning(f"[agent] 终局通知投递失败（任务 {notice.task_id}）：{e}")
