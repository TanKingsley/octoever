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
class ToolCallFact:
    """一次工具调用的**硬事实**（`TaskNotice.tool_calls` 的元素）。

    🔴 这三个字段全部是**平台自己观测到的**，与模型说了什么无关 —— 这正是它存在的意义
    （见 `TaskNotice.tool_calls`）。⚠️ 于是它**没有 `args`**：入参可能含凭据，且设计稿
    §7.5 明禁把入参带出控制信号；通知要的只是「**有没有动手**」。

    ⚠️ `is_write` 的**三态语义**在类型上表达不出来，读的人必须知道：`True` = 平台确认是
    写操作；`False` = 平台**没把它标成**写操作（可能是只读，也可能是**外部工具** ⇒ 未知）。
    ⛔ 文案里不许把 `False` 说成「只读」；说「未调用任何**写**操作」是如实的（平台口径）。
    """

    name: str
    #: 平台观测到的执行结果（`False` = 抛了异常/超时/被拒 —— 就是「没办成」）。
    ok: bool
    #: `spec.write_op in WRITE_OPS`（`tools.py`）。见类 docstring 的三态语义。
    is_write: bool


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
    #: ⚠️ **两个通道共用它**（2026-09-28 用户拍板：站内与站外同源）。全仓唯一读它的地方
    #: 是 `alerts/task_notice.py::_stale`，而 `_stale` 在 `deliver_task_notice` 里
    #: **只有一次**调用、就在写站内行之前 ⇒ 在场/不在场**同时**决定站内行与站外推送。
    last_viewed_at: datetime | None
    #: 🆕 这一轮的**残缺标记**（`agent_tasks.unfinished`，空串 = 正常答完）。
    #:
    #: 🔴 **投递侧必须看它，⛔ 不许只看 `status`**：`status='completed'` 的唯一含义是
    #: 「模型把话说完了」—— 它在「模型如实回答『我没等到那件事，状态未知』」时**照样为真**。
    #: 只看 `status` 就会把那种任务渲染成「✅ 任务已完成」，而**同一个信封的
    #: `answer` 正文里写着「状态未知」** ⇒ 标题与正文自相矛盾，站外那一路还收不回。
    #: （2026-09-28 用户报障的原句：界面上出现「你问「x」的那条任务已完成」。）
    #:
    #: ⚠️ 它**不是**「任务有没有失败」：`error` / `cancelled` 那种采集没成功但**答案完整**
    #: 的轮次，这一列是**空**（判据与理由见 `loop._await_unfinished`）。
    #: ⚠️ 位置在 `last_viewed_at` **之后**是必须的：dataclass 不许「有默认值的字段
    #: 排在没默认值的字段前面」（否则 import 当场 TypeError）。
    unfinished: str = ""
    #: 🆕 领域引用：`waiting_human` 时是 `agent_task_decisions.id`，其余档恒 `""`。
    #: 只用来算站内通知的幂等键（同一任务**可以**多次请求确认 ⇒ 键必须含它）。
    ref: str = ""
    #: 🆕 这一轮**是不是被一个等待的终局唤醒的**（`loop.run_agent(await_outcome=…)` 非空）。
    #:
    #: 🔴 它的唯一用途是**站外推送的闸门**（2026-09-28 用户报障，见设计稿 §9.12）：
    #: 推送存在的理由是「用户走开 ⇒ 结果好了叫他回来」，而**只有真的等过某件事**才会
    #: 发生「他走开了」。当场答完的那一轮（模型跑几个只读工具就回话）推出去，得到的是
    #: 「✅ 任务已完成：爬一批新浪新闻」——而采集一次都没起，模型只是**在正文里说它起了**。
    #: 平台没有「你交代的事办成了没」这个事实（`status` 与 `unfinished` 都只描述模型那一轮），
    #: 于是只能收窄**触发**：不确定办成没，就不打扰。
    #: 🔴 **它管两个通道**（2026-09-28 用户第二句报障后改为同源）：以前站内行「永远写」，
    #: 于是一句「你好」这种当场答完的轮次也留一行铃铛；现在 `_worth_telling` 先看它
    #: ⇒ 当场答完且没等过任何事的轮次**站内与站外都不出**。
    #:
    #: ⚠️ 它**不是**「用户有没有看」：那个是 `last_viewed_at`，两条判据互相独立。
    #: ⚠️ 它**查不到历史**：`agent_tasks.await_kind` 的不变式是 `!= '' ⟺ waiting_event`，
    #: 恢复即清空 ⇒ 终局那一刻库里读不出来，只能由循环**当场**传（`loop.py`）。
    awaited: bool = False
    #: 🆕 本次任务**调用过的工具**（`(name, ok, is_write)` 三元组的元组，见 `ToolCallFact`）。
    #:
    #: 🔴 它存在的唯一理由：**让推送能揭穿「模型说它做了」**。上面的假「已完成」不是文案
    #: 写错，是平台的推送替模型的话背了书 —— 而平台手里其实有硬事实（它自己调过哪些工具），
    #: 只是此前**没有这条管道**（`runner._notify_terminal` 手里没有 `out`）。
    #: ⇒ 通知层拿到它，就能在正文里写「本次任务调用：sources_list（成功）、crawl_quota（成功）
    #: / **未调用任何写操作**」。用户不必懂工具名，看得懂的是第二行。
    #:
    #: ⚠️ 是**整个任务**的（恢复路径会把暂停前的调用回填进 `out["agent_trace"]`）⇒
    #: 文案写「本次任务」而不是「本轮」，⛔ 别改措辞。
    #: ⚠️ `is_write=False` 对**外部 MCP 工具**是**如实**而非保证：平台的 `write_op` 只覆盖
    #: 内置工具，外部工具一律 `""` ⇒ 平台**不知道**它写不写。⛔ 别把 `False` 读成「只读」。
    #: ⚠️ `waiting_human` 那一档**刻意不填**（设计稿 §7.5：那一档正文不许提工具名/入参）。
    tool_calls: tuple[ToolCallFact, ...] = ()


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
