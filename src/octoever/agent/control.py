"""阶段 2：**跨进程**的暂停/终止信号。

## 🔴 这个文件的存在理由，一句话

控制信号只能走 **DB 列（`agent_tasks.control_req`）+ 执行体边界轮询**。
本仓已有一处反例：`crawl/runner.py::request_signal` 用**进程内** `asyncio.Event`，
拿不到就 409「多副本部署暂不支持跨进程收手」（`crawl/routes.py:1931-1948`），
`docs/deploy.md` 也因此写着「请勿扩多副本」。agent 任务**明确要求支持多副本**
⇒ 这里⛔ **绝不允许**出现 `asyncio.Event` / 内存标志 / 全局信号表之类的加速通道：
它们会让另一半副本永远看不到请求，而失败形态是**静默的**（用户点了暂停，任务照跑、
界面显示「已暂停」）。轮询的每次 SELECT 就是「支持多副本」的代价本体。

## 🔴 那个会静默失效的写法（本文件最值得读的一段）

「暂停」= 取消在途的工具调用。取消**之前**必须让被取消的那一方知道
「这是平台主动暂停，不是故障」—— 否则 `mcp_ext/loader.py` 会给外部服务
记一次熔断失败、并照样扣配额（见 `mcp_ext/errors.py` 里那段已被本批**推翻**的
「可以接受」注释）。

直觉写法是 `_PAUSED.set(True)`，**那是错的，而且错得没有声音**：
`loop.py:367` 的 `asyncio.wait_for` 内部会 `create_task`，而 **task 会拷贝当前
context** ⇒ 在 `cancel()` **之后** `contextvar.set(...)`，那个 task 的上下文里
看到的仍是旧值。症状 = 暂停能停住，但每次都误记一次熔断 + 一次配额。

⇒ 载体必须是 **contextvar 里存一个引用共享的可变对象**（`PauseSignal`）：
`copy_context` 拷贝的是 **映射**，不是对象 —— 翻 `.hit` 翻的是**同一个对象**，
所以晚设置也看得见。`new_signal()` 必须在 `run_agent` 启动**之前**调，
且全程只翻 `.hit`，**绝不**重新 `set` 一个新对象（那等于又回到上面那个坑）。
`tests/test_agent_control.py` 与暂停用例钉死这一条。
"""

from __future__ import annotations

import asyncio
import contextvars
import logging

from .task_store import CONTROL_PAUSE, CONTROL_STOP, poll_interval_seconds

logger = logging.getLogger(__name__)

#: `signal.kind` 的**第三档** —— ⚠️ **只出现在暂停信号上，不是 `control_req` 列的取值**。
#:
#: 那一列只有 `''/pause/stop`（`task_store.request_control` 会 `ValueError` 拒绝别的值），
#: 因为人工确认**不是「用户点了个按钮之后执行体去停」**：它是执行体走到闸门时
#: **自己**停下来的，没有任何控制请求可读。所以这个值只可能由
#: `raise_for_approval` 写进信号对象，永远不会出现在 DB 里。
KIND_APPROVAL = "approval"

#: `signal.kind` 的**第四档** —— 🆕 在等一个外部事件（今天只有：那条采集 run 跑完）。
#:
#: ⚠️ 与 `KIND_APPROVAL` 同样是**只出现在信号对象上、不是 `control_req` 列的取值**：
#: 它不是「用户点了个按钮之后执行体去停」，而是执行体自己在 K3（工具结果已拿到）
#: 之后决定停下来 —— 没有任何控制请求可读。⛔ 别把它写进 DB 的那一列。
KIND_AWAIT = "await"

#: `signal.kind` 的**第五档** —— 🆕 政策拦截判「终止」（批 11）。
#:
#: ⚠️ 同样是**只出现在信号对象上、不是 `control_req` 列的取值**。
#:
#: 🔴 **⛔ 不许复用 `CONTROL_STOP`**：那一档的语义是**用户动作**
#: （`task_store.request_control` 那条路径），复用会让**审计与通知说「任务已被终止」**，
#: 而用户根本没点过终止 —— 他会去查自己什么时候按的。这一档是**执行体自己**
#: 在政策闸门上决定停下来的，两者在审计里必须分得开。
#: ⚠️ 但它**落的任务状态与 `stop` 相同**（`failed`）：本批 ⛔ 不新增任务状态
#: （六态与 `TERMINAL_STATUSES` 是既有多处依赖的真值）。「kind 分得开、状态共享」
#: 正是 `runner._TERMINAL_BY_KIND` 存在的理由 —— kind 记**原因**，状态记**后果**。
KIND_POLICY_ABORT = "policy_abort"

#: 🔴 政策终止的**用户可见文案** —— **一个字符串，两个消费者**
#: （`loop` 写 `agent_turns.unfinished` 用于统计分桶；`runner` 写
#: `agent_tasks.unfinished` 用于界面与通知）。
#:
#: ⚠️ 本仓另两档（`stop` / `pause`）的文案是**两处各自写死**的，靠用例钉"逐字一致"
#: （`test_agent_await_event.py::test_a10` 那条注释）。这一档**刻意不那样**：
#: 政策终止是本批新加的、且它会**同时**进统计桶表（前缀）与界面 ⇒ 两处一旦漂移，
#: 后果是"统计里查不到、界面上看得见"的分叉。放一个常量在这里，漂移在**结构上
#: 不可能**，⛔ 不需要再写一条比对两处的用例。
POLICY_ABORT_NOTE = "任务因触发平台策略被终止。"

#: 🔴 `signal.kind` 的**完整取值集** —— 声明的、可被用例读的**一个**真值。
#:
#: ⚠️ 加这一条的**理由不是整洁**：`runner._emit_terminal` 的分档末尾是一个敞着的
#: `else`（落 `paused`）⇒ 新加一种中断原因**不报错、不崩**，而是**静默落成「可恢复」**
#: ——「平台刚判定不该继续的任务，用户点一下「恢复」就被放行了」。
#: 这个元组让「加了档、忘了改分档」变成**用例能当场抓到**的东西
#: （`tests/test_agent_terminal_dispatch.py`：表 ∪ {默认档} 必须恰好等于本元组）。
#:
#: ⛔ **别把它写进 DB**：前两档（`pause`/`stop`）才是 `control_req` 列的取值
#: （`task_store.request_control` 会 `ValueError` 拒绝别的）；后面几档只可能由
#: 执行体自己写进信号对象（理由见各自上方）。`""` = 还没命中。
KINDS: tuple[str, ...] = ("", CONTROL_PAUSE, CONTROL_STOP,
                          KIND_APPROVAL, KIND_AWAIT, KIND_POLICY_ABORT)

#: 🔴 存的是**引用共享的可变对象**，不是布尔值 —— 理由见文件头。别改成 `ContextVar[bool]`。
_SIGNAL: contextvars.ContextVar[PauseSignal | None] = contextvars.ContextVar(
    "agent_pause_signal", default=None)


class PauseSignal:
    """平台主动中断的信号载体（**可变**，全程引用共享）。

    ⚠️ **不要**在建好之后重新 `set` 一个新对象到 contextvar —— 那只对**当前**
    上下文生效，已经 `create_task` 出去的那些（`wait_for` 里的 handler、
    `await_control`）看不到，正是文件头那个静默失效。
    """

    __slots__ = ("hit", "kind", "ref")

    def __init__(self) -> None:
        #: 执行体是否已经决定中断。`_run_one_tool` 那条链上的**唯一**判据。
        self.hit = False
        #: 取值见模块级 `KINDS`（**唯一真值**）—— 只是给调用方看原因，判定一律用 `.hit`
        self.kind = ""
        #: 🆕 中断的**领域引用**：人工确认时是 `agent_task_decisions.id`，其余档恒 `""`。
        #: 只给站内通知算幂等键用（`alerts/inbox.py::dedupe_key_of`），**不参与任何判定**。
        #: 与 `.kind` 同源同刻地翻（见 `mark_hit` 那条纪律），所以放在同一个对象上而不是
        #: 另一个新机制里 —— `PauseSignal` 是引用共享的，`create_task` 出去的上下文也能看到。
        self.ref = ""


def new_signal() -> PauseSignal:
    """建一个信号对象。**必须在 `run_agent` 启动之前**调（见文件头）。"""
    return PauseSignal()


def bind(sig: PauseSignal) -> contextvars.Token:
    """把信号挂到当前上下文。返回的 token 用于 `unbind`（`finally` 里调）。"""
    return _SIGNAL.set(sig)


def unbind(token: contextvars.Token) -> None:
    """恢复上一个上下文值。⚠️ 失败不抛、也不记日志 —— 它只可能因为 token
    被重复使用而出错（`reset` 对已用过的 token 抛 `ValueError`），
    而那发生在 `finally` 里：在那里抛出来会**盖掉真正的原因**，
    记一条日志则会在每个异常路径上多一条没有信息量的噪声。"""
    try:
        _SIGNAL.reset(token)
    except Exception:  # noqa: BLE001, S110 —— 见 docstring：这里的静默是刻意的
        pass


def current() -> PauseSignal | None:
    """当前上下文的信号对象（没有 = 这条路径不是阶段 2 的任务）。"""
    return _SIGNAL.get()


def pause_hit() -> bool:
    """🔴 **`mcp_ext/loader.py` 的暂停旁路唯一读的就是它。**

    含 `stop` —— 暂停与终止都是**平台主动中断**，都不是「这个外部服务出故障了」，
    所以两者都不该记熔断失败、都不该扣配额。判据是 `.hit`（**引用共享对象的属性**），
    不是 `current() is not None`：后者在「信号装好了但还是故障取消」时为真，
    会把真故障的熔断也吞掉。

    ⚠️ `mcp_ext` 侧必须**函数内懒导入**本函数（与 `loader.py:508` 的
    `from ..agent.registry import ToolSpec` 同一先例），不要在模块顶层 import ——
    那会引入 `agent ↔ mcp_ext` 的 import 环。
    """
    sig = _SIGNAL.get()
    return bool(sig is not None and sig.hit)


def mark_hit(kind: str, *, ref: str = "") -> None:
    """把当前上下文里的信号对象翻成 `hit`（并记下原因与领域引用）。

    🔴 **契约是「`cancel()` 与这次翻标记之间不许有 `await`」**，不是「两行的先后」。
    被取消的那个 handler 在 `except BaseException` 里读 `pause_hit()` 来决定
    「这是平台暂停还是真故障」（`mcp_ext/loader.py` 的旁路）⇒ 翻标记只要**晚于**
    它读的那一刻，这次取消就会被当成**真故障**：给外部服务记一次熔断失败、
    照常扣一次配额。症状不是「停不住」，而是「用户每点一次暂停，就误伤一个外部服务
    和一次配额」。

    ⚠️ **实测结论，别写反**：把 `mark_hit(...)` 与 `cancel()` 两行**单纯对调**是
    **无害的** —— 两行之间没有 `await`，被取消的协程拿不到执行机会，
    所以对调后它读到的仍然是 `True`（变异验证里 P3 因此改成了「在两者之间插入一次
    `await`」，那才是会红的那一版）。**先翻标记**的写法是为了扛住后来的重构：
    谁在中间插一句 `await`（记一条日志、报一个 metric 都可能），对调过的写法
    立刻静默失效，而这个写法不会。

    ⚠️ 只翻 `.hit` / `.kind` / `.ref`，**绝不 `_SIGNAL.set(新对象)`**（文件头那段）。
    没有信号（老路径）时**静默返回**：那不是错误，只是这条路径不需要它。

    `ref` 是**领域引用**（今天只有 `raise_for_approval` 传，值为 `decision_id`），
    ⛔ **不参与任何判定** —— 判定一律只用 `.hit`。没传时一律写回 `""`（不做
    「保留上一次的值」）：四条档位里只有一档有 ref，保留只会让「那时到底是哪一条
    待决行」变得不可推理。
    """
    sig = _SIGNAL.get()
    if sig is not None:
        sig.hit = True
        sig.kind = kind or CONTROL_PAUSE
        sig.ref = ref or ""


class _Paused(Exception):
    """平台主动中断（暂停/终止）的控制流信号。

    🔴 **是普通 `Exception` 子类，刻意不是 `CancelledError`**：
    两者混在一起，`except Exception` 与「真取消」就会互相冒充 ——
    真取消（进程关闭 / 上层超时）必须原样穿透到 task 层，
    而这个是**要**被 `run_agent` 捕获、转成一份正常返回值的。

    与 `CancelledError` 的第三个区别：`CancelledError` 是 `BaseException`，
    `loop.py` 里所有 `except Exception`（`:373` / `:486`）都不会接它 ⇒
    本类反而**必须**确认调用链上没有 `except Exception` 挡路（`run_agent` 自己的
    `except TimeoutError` 在 `:539`，接不住它 ⇒ 它会一路穿出 `run_agent`）。
    """

    def __init__(self, kind: str) -> None:
        super().__init__(f"platform interruption: {kind}")
        self.kind = kind or CONTROL_PAUSE


def check_control(store, task_id: str) -> str:
    """**单次**读控制信号（K0/K1/K3 三个边界走它，非阻塞路径）。

    返回 `''` / `'pause'` / `'stop'`。

    🔴 **读失败一律 fail-open（返回 `''`）**：暂停是**用户的便利**，
    而读不到就等于「没有请求」——反过来（读失败就停）会让一次 DB 抖动把所有
    在跑的任务集体停住，代价方向完全不同。记一条 warning 就够，**绝不抛**。
    """
    if not task_id:
        return ""
    try:
        return store.control_of(task_id) or ""
    except Exception as e:  # noqa: BLE001 —— 见上面 fail-open
        logger.warning(f"[agent] 读控制信号失败（任务 {task_id}）：{e}")
        return ""


def raise_if_requested(store, task_id: str) -> None:
    """边界点的标准写法（K0/K1/K3）：有请求就**先翻标记**再抛 `_Paused`。

    🔴 翻标记这一步不能省：终局判定读的是 `signal.hit`（`runner._emit_terminal`），
    少了它，一次暂停会**照常走完并落 `completed`** —— 用户看到「答完了」，
    而任务其实停住了、还能恢复。这样就不会有下一处再写一遍翻标记的代码。
    """
    kind = check_control(store, task_id)
    if kind in (CONTROL_PAUSE, CONTROL_STOP):
        mark_hit(kind)
        raise _Paused(kind)


def raise_for_policy_abort() -> None:
    """🆕 批 11：政策拦截判「终止」⇒ 翻 `KIND_POLICY_ABORT` + 抛 `_Paused`。**永不返回**。

    🔴 与 `raise_if_requested` / `raise_for_approval` **同一形状**（先翻标记再抛，
    理由同那两条：终局判定读的是 `signal.hit`，少了它这次终止会被当成「正常跑完」
    ⇒ 任务落 `completed`，而平台刚刚判定它**不该继续**）。

    ⛔ **不新增任务状态**：这一档落与 `CONTROL_STOP` **相同**的 `failed`
    （六态与 `TERMINAL_STATUSES` 是既有多处依赖的真值）。分档表在
    `runner._TERMINAL_BY_KIND`：**kind 记原因，状态记后果**。

    ⛔ 别拿 `CONTROL_STOP` 顶替：那一档的语义是**用户动作**，复用会让审计与通知说
    「任务已被终止」而用户没点过 —— 他会去查自己什么时候按的（见 `KIND_POLICY_ABORT`）。
    """
    mark_hit(KIND_POLICY_ABORT)
    raise _Paused(KIND_POLICY_ABORT)


def raise_for_approval(decision_id: str) -> None:
    """K1′ 的人工确认闸门：翻标记 + 抛 `_Paused`。**永不返回**。

    `decision_id` **必传**（不是可选默认值）：它是站内通知幂等键里那一半
    （`approval:<decision_id>`）—— 缺了它，同一任务**第二次**请求确认会被键去重掉，
    用户永远看不到第二次要点头的事（见 `alerts/inbox.py::dedupe_key_of`）。
    传空串不报错但退化成「按 task_id 去重」，所以调用方的 `row["decision_id"]`
    必须真的是待决行主键（`loop.py` 的 K1′ 已按此写）。

    🔴 与 `raise_if_requested` **同一形状**，理由也是同一条：**先翻标记再抛**。
    终局判定读 `signal.hit`（`runner._emit_terminal`），少了它这次暂停会被当成
    「正常跑完」⇒ 任务落 `completed`，而它其实停在等人点头 —— 用户看到「答完了」，
    待决行却还挂在那里。

    🔴 调用方**必须先把待决行与快照里的 `awaiting` 标记写完**再调本函数：
    `_Paused` 一抛，`run_agent` 立刻落快照，之后再补就来不及了
    （快照里没有 `decision_id` ⇒ 恢复时读不到决定 ⇒ fail-closed 置 `failed`）。
    """
    mark_hit(KIND_APPROVAL, ref=decision_id)
    raise _Paused(KIND_APPROVAL)


def raise_for_await() -> None:
    """K3′ 的等待闸门：翻标记 + 抛 `_Paused`。**永不返回**。

    🔴 与 `raise_if_requested` / `raise_for_approval` **同一形状**，理由也是同一条：
    **先翻标记再抛**。终局判定读 `signal.hit`（`runner._emit_terminal`），
    少了它这次中断会被当成「正常跑完」⇒ 任务落 `completed`，而它其实停在等采集
    —— 用户看到「答完了」，而答案里**根本没有采集数据**。

    🔴 调用方**必须先把 `await_kind` / `await_ref` / `await_deadline` 三列写完**再调本函数
    （`store.set_awaited(...)`，见 `loop.py` 的 K3′）。与 `raise_for_approval` 那条
    「先把待决行写完」是同一条纪律，理由也一样：`_Paused` 一抛，`run_agent` 立刻落快照
    并返回 —— 之后再补就来不及了。缺这三列的后果是收敛器**永远扫不到这条任务**
    （它按 `status='waiting_event'` + `await_ref` 找），而任务就永久停在那个状态上。
    """
    mark_hit(KIND_AWAIT)
    raise _Paused(KIND_AWAIT)


async def await_control(store, task_id: str) -> str:
    """轮询到有控制请求为止，返回 `'pause'` / `'stop'`。

    只给「调用进行中」那个竞速用（`loop.py` 的 K2）：它与工具调用 `asyncio.wait`
    竞速，先完成的那一方决定下一步。

    🔴 **查询走 `asyncio.to_thread`**：这里是事件循环，同一时刻还在**流式**推
    SSE delta。直接同步查 MySQL 会在每次轮询时把 token 流卡住一小下
    （500ms 一次 × 整轮），表现为「回答一顿一顿的」。
    ⚠️ 代价是它和 `sql_query` 的 `run_in_executor` 共用默认线程池（见
    `db/executor.py:375`）—— 轮询查询很小，这个开销是可接受的。

    ⚠️ **本函数自身被取消是正常的**（工具先返回了，竞速的另一方取消它）；
    `CancelledError` 原样穿透，不做任何吞掉。
    """
    interval = poll_interval_seconds()
    while True:
        try:
            kind = await asyncio.to_thread(store.control_of, task_id) or ""
        except Exception as e:  # noqa: BLE001 —— fail-open，理由同 `check_control`
            logger.warning(f"[agent] 轮询控制信号失败（任务 {task_id}）：{e}")
            kind = ""
        if kind in (CONTROL_PAUSE, CONTROL_STOP):
            return kind
        await asyncio.sleep(interval)
