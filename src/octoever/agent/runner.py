"""阶段 2 的**后台执行体** —— 一次提问成为一个有名字、可被找到、可被收敛的任务。

## 🔴 为什么需要这一层（阶段 1 的实测结论，与本仓既有注释相反）

`api/routes_agent.py` 原先那条「客户端断开 ⇒ `_drive()` 被取消，所以要把落库抢在取消
之前」的注释**是错的**。按装机版本（uvicorn 0.52.1）逐行核过：

· HTTP 三条协议对外广告的 `spec_version` 是 **2.3**（只有 websocket 是 2.4）；
· `httptools_impl.py:466-468` 的 `send()` 遇到断连是 **静默 `return`**，不抛；
· `connection_lost`（`:116-131`）**只置一个标志位**，全文件唯一的 `task.cancel()`
  是 keep-alive 定时器。

而 `_drive()` 是 `create_task` 出来的**独立 task** ⇒ 父任务被取消也不连带它。

**所以现状不是「计算被取消了」，而是「计算活了下来，但成了不可见、不可控、
不可恢复的孤儿」** —— SSE 往虚空里发，跑到底照常落库，用户刷新回来看不到它、
停不掉它，进程重启彻底丢。

⇒ 本模块要补的不是「让它活下来」（它本来就活着），而是**登记 + 控制面 + 断点**。
这也是为什么暂停**不能**指望断连来触发 —— 必须显式取消（见 `agent/control.py`）。

## 🔴 控制信号一律走 DB 列，本模块**不做**进程内加速

见 `agent/control.py` 的文件头。`_TASKS` 这个进程内登记表**只用于两件事**：
排干（关机）与「本副本还认不认得这个任务」。⛔ **绝不能用它传控制信号**
（暂停 / 终止）—— 那会让多副本下另一半副本永远看不到请求，且**失败是静默的**。

## 🔴 降级路径：任务行建不出来时，**照常回答**

`start_task` 的第一件事是建一行 `agent_tasks`。那一步失败（缺表 / DB 抖）时
**不能让整次提问失败** —— 用户要的是答案，任务行只是编排与观测的载体。
所以：建行失败 ⇒ 记 warning、`task_id=""`、走**与阶段 1 逐字相同**的老路径跑完。
代价是这一次没有暂停/恢复能力，但这个代价是**用户可见的正确降级**，
而「因为记不上一笔编排账就丢掉一个已经能生成的答案」不是。
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from . import control
from .conversation_store import AgentConversationStore
from .events import STAGE_DONE, STAGE_PAUSED, STAGE_TASK
from .loop import SnapshotCorrupt, ctx_from_snapshot, run_agent

# 🆕 终局通知：**只有这个接缝**（`notifier.py` 的 docstring 写着为什么不能直接
# `from ..alerts...` —— AST 白名单闸门会当场打红）。
from .notifier import TaskNotice, ToolCallFact, notify_terminal
from .registry import ToolCtx
from .task_store import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PAUSED,
    STATUS_RUNNING,
    STATUS_WAITING_EVENT,
    STATUS_WAITING_HUMAN,
    AgentTaskStore,
    heartbeat_interval_seconds,
    heartbeat_is_stale,
    running_tasks,
)

if TYPE_CHECKING:  # 只为类型标注 —— 运行时不 import（见 `Job.request`）
    from fastapi import Request

logger = logging.getLogger(__name__)

#: 本副本的标识（写进 `agent_tasks.owner_instance`，也是租约归属的可读线索）。
#: 🔴 用「主机名 + pid」而不是随机 uuid：排障时要能从这一列直接看出
#: **是哪个副本、哪一次进程**写的那一行，随机值做不到这件事。
INSTANCE_ID = f"{socket.gethostname()[:40]}:{os.getpid()}"[:64]

#: 进程内登记：`task_id -> 执行它的 asyncio.Task`。**只为排干与本地收敛用**。
_TASKS: dict[str, asyncio.Task] = {}

#: 本模块自己发出的两个流终止阶段（发的地方是 `_emit_terminal`，用的是这两个常量 ——
#: 所以元组与实发值**不可能漂移**）。
#: 🆕 批 5：**三个常量的定义搬去了 `agent/events.py`**（那里是契约的唯一声明处），
#: 本模块只重导入。⛔ 读取点不必改 —— `runner.STAGE_*` 照旧，`tests/` 里那些引用也照旧。
#: ⚠️ 但下面那个 `TERMINAL_STAGES` **留在这里**：终止语义的单一真值就该长在发帧的
#: 这个模块里（`events.py` 只登记"有这些 stage"，**不碰"哪些是终止"**）。
#: 🆕 流**开头**那一帧：把任务 id 交给前端（发的地方是 `start_task`）。
#:
#: 🔴 为什么必须有它：「调用中暂停」要的是 `POST /tasks/{id}/pause`，而 `task_id`
#: 在此之前**只出现在终止帧里**（`paused` / `done`）—— 那两个时刻任务已经停了。
#: 没有这一帧，前端在模型正跑着的时候**没有按钮可点**（只剩「轮询 `GET /tasks`
#: 按问题原文猜是哪一条」那种会认错行的写法）。
#:
#: ⚠️ 它**不是**终止阶段，**绝不能**加进 `TERMINAL_STAGES`：
#: 加了排干循环会读完第一帧就 `break` ⇒ 客户端拿到一个立刻结束的空流。
#: （不认识这一帧的老前端在 if/else 链里静默忽略，与阶段 1 行为逐字一致。）
#: ⚠️ 路由的排干循环据此决定何时 `break`（`api/routes_agent.py::_TERMINAL_STAGES`
#: 由它派生）。这里加了阶段而那边没加，客户端会挂在一条永不结束的 SSE 上
#: （界面**永远转圈**，而日志里一切正常）。
TERMINAL_STAGES = (STAGE_DONE, STAGE_PAUSED)


def lease_name(task_id: str) -> str:
    """每条任务的独占租约名。

    ⚠️ 前缀 `agent:task:` 与爬虫的数字锁名（`crawl:scheduler:*` / `run:*`）**不重叠**
    —— 两族共用同一个 MySQL 服务器的 advisory lock 空间，名字撞上会互相挡。
    """
    return f"agent:task:{task_id}"


@dataclass
class Job:
    """一次任务执行的**全部输入** —— 由路由层在流开始之前组装好。

    🔴 这里每一项都已经过校验（会话归属、用户名、数据源口径），执行体**不再做鉴权**：
    它跑在一个后台 task 里，那时 HTTP 请求可能已经结束了，`Request` 的 scope 不再是
    可靠的真值来源。**所有权限判断都必须发生在组装 `Job` 之前。**
    """

    store: AgentTaskStore
    conversation_id: str
    question: str
    ctx: ToolCtx
    #: 会话历史（`AgentConversationStore.history()` 的产物）—— 流开始前取好
    history: list = field(default_factory=list)
    #: 落轮次用。与 `store` 是**两个不同作用域的东西**（一个是任务、一个是会话），
    #: 刻意不合并：会话 store 的生命周期比任务长得多。
    conv_store: AgentConversationStore | None = None
    request_id: str = ""
    #: 只为 `audit_action`（它读 `request.scope`）。测试里可为 None ⇒ 跳过审计。
    #: ⚠️ 标成 `Request` 而不是 `object`：`audit_action` 的形参就是它，
    #: 写成 `object` 会让 mypy 在调用处报 arg-type（本批的 CI 增量闸会拦）。
    request: Request | None = None
    #: 🆕 这次执行是**恢复**一次暂停过的任务。
    #:
    #: 🔴 它只影响审计那一行文案（写成「恢复提问」）—— 因为「一次提问恰好一条审计」
    #: 是本仓已有用例钉死的不变量，而恢复**必然**产生第二条（第一次执行在挂起时
    #: 就已经写过了）。不标出来的话，超管在审计里会看到同一个问题出现两次、
    #: 没有任何解释，然后去查一个不存在的重复提问。
    resumed: bool = False


async def start_task(job: Job, emit: Callable[[dict], None]) -> str:
    """建行 → 登记 → 跑 → 落终态。**调用方 `await` 它**（它就是执行体）。

    返回 `task_id`（降级时为 `""`）。

    ⚠️ **不自己 `create_task`**：执行体就是调用方那个 task
    （`routes_agent.event_stream` 里 `create_task(_drive())` 出来的那个）。
    这样阶段 1 那个「断连不取消」的既有事实**原样成立**，本批不需要动它。
    """
    task_id = ""
    try:
        task_id = await asyncio.to_thread(
            job.store.create, job.conversation_id, job.question, owner=INSTANCE_ID)
    except Exception as e:  # noqa: BLE001 —— 见模块 docstring 的降级路径
        logger.warning(f"[{job.request_id}] 建任务行失败，本次提问降级为无任务模式：{e}")

    if task_id:
        # 🆕 第一时间把 id 交给前端（见 `STAGE_TASK` 的注释：没有它就没有
        # 「调用中暂停」的按钮）。降级路径**不发**这一帧 —— 那时 `task_id` 是空串，
        # 发一个空 id 会让前端渲染出一组必然 404 的按钮。
        emit({"stage": STAGE_TASK, "task_id": task_id, "task_status": STATUS_RUNNING,
              "conversation_id": job.conversation_id})

    await _execute(job, task_id, emit)
    return task_id


async def _execute(job: Job, task_id: str, emit: Callable[[dict], None], *,
                   resume_from: dict | None = None, prior_answer: str = "",
                   await_outcome: dict | None = None) -> None:
    """建行 / 恢复之后的**公共执行体**：登记 → 装信号 → 心跳 → 跑 → 终局。

    ⚠️ 两条入口（`start_task` / `_resume`）只差 `resume_from` / `prior_answer` /
    `await_outcome` 三个入参 —— **其余每一个字节都必须同形**。尤其是装信号那一段：
    它的错法（`bind` 的对象不是终局判定读的那个）是**静默**的，而恢复路径上少一次
    `bind` 会表现成「恢复之后暂停再也不会生效」，没有任何报错。

    🆕 `await_outcome`：这次恢复是**等到了那件事**之后被唤醒的 ⇒ 把它带给
    `run_agent` 注入成一条如实的正文（见 `loop._note_awaited`）。`None` = 普通恢复
    （用户点「恢复」/ 人工决定之后那条路），模型看到的东西与从前一字不差。
    """
    current = asyncio.current_task()
    if task_id and current is not None:
        _TASKS[task_id] = current

    # 🔴 信号必须在 `run_agent` 启动**之前**装好，且全程只翻 `.hit`
    # （`wait_for` 内部 `create_task` 会拷贝 context —— 见 `control.py` 文件头）。
    signal = control.new_signal()
    token = control.bind(signal)

    hb: asyncio.Task | None = None
    if task_id:
        hb = asyncio.create_task(_heartbeat_loop(job.store, task_id))
        # 🔴 引用留住，否则 CPython 会在下一条语句之后回收它（本仓既有教训：
        # 「任务被 GC 掉」的表现是心跳静默停摆，而界面上一切正常）。
        _HEARTBEATS.add(hb)
        hb.add_done_callback(_HEARTBEATS.discard)

    t0 = time.perf_counter()
    try:
        # ⚠️ 暂停信号**不走实参**，只走上面那次 `bind` 装进 contextvar 的那个对象
        # （见 `control.py` 文件头：`wait_for` 内部 `create_task` 会拷贝 context，
        # 所以载体必须是**引用共享的可变对象**，而不是一个布尔值）。
        # 传一个 `signal=` 实参进来会给人「信号靠这条实参送达」的错觉，
        # 而真正让它送达的是那次 bind —— 少一处的写法会静默失效。
        # 挂起的判据 = `signal.hit`（`_emit_terminal` 读），断点由 `run_agent` 落
        # （只有它手里有 messages），所以 `store`/`task_id` 必须传进去。
        out = await run_agent(job.question, job.ctx, history=job.history,
                              on_event=emit, store=job.store, task_id=task_id,
                              resume_from=resume_from, await_outcome=await_outcome)
        # 🔴 恢复的那一次若**没生成任何答案**，不许把上一次留下的部分答案抹成空串：
        # 库里那一份是用户已经在第一次的流里**看见过**的内容，而 `finish` 会照写
        # `answer` —— 不管它，刷新之后那条任务就成了一条没有答案的空白行。
        # 判据是「新答案为空」而不是「这次又暂停了」：空答案在**每一条**降级路径上
        # 都会出现（再挂起一次 / 触顶 / 整体超时 / 模型调用失败），而它们在
        # 「该给用户看什么」这件事上完全一致 —— 都是「上一次那半段 + 一句说明」。
        # （正常跑完的空答案不会走到这里：循环末尾本来就会兜一句
        #  「模型没有返回任何内容」，见 `loop.run_agent`。）
        if resume_from is not None and prior_answer and not (out.get("answer") or "").strip():
            out["answer"] = prior_answer
        # 🔴 被暂停/终止的那一次**不落轮次**：它没有答案（`answer` 只是半截），
        # 而「恢复跑完」才会落那一行 —— 计划的冒烟判据是「暂停再恢复 ⇒
        # `agent_turns` **只有一行**」，在这里多落一行就是两行。
        # （`history()` 本来会跳过 `unfinished` 非空的轮次，所以这不影响上下文；
        #  这里排除它是为了**计数与复盘**的口径，不是为了污染。）
        if not signal.hit:
            _finish_after_answer(job, task_id, out, t0)
        await _emit_terminal(job, emit, task_id, out, t0, signal)
    except asyncio.CancelledError:
        # 真取消（关机排干 / 进程关闭）。**不落终态**：让这一行留在 `running`，
        # 由下次启动的对账按「租约空了」收敛 —— 那是对账存在的全部意义，
        # 在这里抢着写一个 `failed` 反而会与接管方打架（见 `task_store.finish`）。
        raise
    except Exception:
        # 裸 except 是**有意**的：流已经开始，状态码改不了，任何异常都只能
        # 降级成流内的一条 error 事件（与阶段 1 逐字相同）。
        # 🆕 它也是**快照损坏**（`loop.SnapshotCorrupt`）的落点：恢复时结构不合法
        # ⇒ 这里落 `failed`，而 `run_agent` 在抛之前**没有发出任何模型请求**。
        if task_id:
            await asyncio.to_thread(
                job.store.finish, task_id, status=STATUS_FAILED, owner=INSTANCE_ID,
                unfinished="智能调度处理失败，请检查服务日志。")
        raise
    finally:
        control.unbind(token)
        if hb is not None:
            hb.cancel()
        if task_id:
            _TASKS.pop(task_id, None)


# ═══════════════════════════════════════════════════════════
#  恢复（暂停过的任务的第二条入口）
# ═══════════════════════════════════════════════════════════

#: `begin_resume` 起的那些 task 的强引用。**与 `_TASKS` 是两件事**：
#: `_TASKS` 的键是 `task_id`（排干与本地收敛用），这里只解决「`create_task` 出来的
#: 对象在登记进 `_TASKS` **之前**被 GC 掉」那一个窗口 —— 恢复路径上
#: `_resume` 的第一句是 `await to_thread(store.get, ...)`，在它跑完之前
#: `_TASKS` 里还没有任何东西指向这个 task。
#: （同 `_HEARTBEATS` 的教训：被 GC 掉的表现是**静默**的，不是报错。）
_BACKGROUND: set[asyncio.Task] = set()


class _Lease:
    """手动驱动的任务租约（形状照 `crawl/runner.py::_RunLease`）。

    ## 🔴 为什么不能 `async with`

    租约必须在**请求里**拿到（抢不到立刻 409、零状态变更），却必须活到
    **后台执行体跑完**为止 —— 那是两个不同的协程、两条不同的调用栈。
    `async with` 一退出就还锁 ⇒ 要么在请求里先还（等于没锁），
    要么把整个执行体塞进请求的 `with` 块（那正是本模块要避免的形状）。
    所以拆成显式的 `acquire()` / `release()`。

    ## 🔴 `timeout=0`（非阻塞）不是省事，是语义

    抢不到只说明**另一个副本正在恢复它**，那是 409 而不是「等一会儿就好」——
    等待会让两个 HTTP 请求串在同一个锁上，最坏要等一整个任务的执行时间。

    ⚠️ `release()` **幂等**：早退路径（CAS 没赢、快照坏掉）与执行体的 `finally`
    各调一次，只有第一次生效。重复 `__aexit__` 会抛（asyncio 的 `Lock.release`
    对未持有的锁抛 `RuntimeError`），那会**盖掉真正的原因**。
    """

    def __init__(self, cm):
        #: `crawl.locks.distributed_lock` 的产物（异步上下文管理器）。
        #: 🔴 它由**组装根**注入，本模块不 import `crawl.*` —— 见
        #: `reconcile_on_startup` 的 `held` 参数那两条理由（AST 硬闸 +
        #: 租约名折叠只能有一份）。
        self._cm = cm
        self._held = False
        self._released = False

    async def acquire(self) -> bool:
        """非阻塞抢锁。返回是否拿到（**异常按没拿到处理** —— 见 docstring）。"""
        if self._released:
            return False
        try:
            self._held = bool(await self._cm.__aenter__())
        except Exception as e:  # noqa: BLE001 —— 抢不到就该 409，不该 500
            logger.warning(f"[agent] 抢任务租约异常（按未获锁处理）：{e}")
            self._held = False
        return self._held

    async def release(self) -> None:
        if self._released or not self._held:
            return
        self._released = True
        try:
            await self._cm.__aexit__(None, None, None)
        except Exception as e:  # noqa: BLE001 —— 还锁失败只该记日志
            logger.warning(f"[agent] 释放任务租约异常（忽略）：{e}")


async def _claim_and_start(job: Job, task_id: str, emit: Callable[[dict], None], *,
                           lock: Callable, claim: Callable[[str, str], bool],
                           unclaimed_dead_end: str = "",
                           await_outcome: dict | None = None) -> str:
    """`begin_resume` / `begin_after_decision` 的**公共主体**：五步顺序是契约。

    ## 🔴 顺序固定：读断点 → 抢租约 → CAS 认领 → 建 ctx → 注册 → `create_task`

    1. **读断点**（`load_checkpoint`）：没有 ⇒ `'no_checkpoint'`，**零状态变更**。
       放在最前面是有意的 —— 「无法恢复」这件事不该留下任何副作用。
    2. **抢租约**（`timeout=0`）：抢不到 ⇒ `'busy'`。两个副本同时在恢复同一个任务时，
       输的那个必须**连 CAS 都不做**（见下面那条断言）。
    3. **CAS 认领**（`claim` 注入，两个入口的谓词不同）：`rowcount==1` 才算赢，
       否则 `'conflict'` + 还锁。🔴 这是**真正的幂等闸门**，绝不能改成
       「先 `get()` 判状态再写」—— 那样两个并发请求都能通过，任务跑两遍、
       有副作用的外部工具被调两次。
    4. **建 ctx**（`ctx_from_snapshot`）：坏快照要在**起执行体之前**失败。这一步
       必须在 CAS **之后** —— 落 `failed` 用的是 `finish`，而它是 CAS on
       `owner_instance`，owner 正是第 3 步写进去的那个值。
    5. **注册 + `create_task`**：`_execute` 自己会登记进 `_TASKS`；
       这里的 `_BACKGROUND` 只补那之前的 GC 窗口。

    Args:
        lock: `(租约名, timeout) -> 异步上下文管理器`。🔴 **由组装根注入**
            （路由层传 `crawl.locks.distributed_lock`）：`agent/` 不许 import
            `crawl.*`（`tests/test_agent_tools.py` 的 AST 硬闸会拦，函数内懒导入
            也拦），而租约名的折叠函数（`crawl/locks.py::_lock_key`）只能有一份。
            ⚠️ 恢复是**抢**锁（`timeout=0`），不是探 —— 探完再抢之间那个窗口
            足够两个并发请求都以为自己是赢家。
        claim: `(task_id, owner) -> bool`，即那把 CAS。两个入口各自注入自己的谓词
            （见 `begin_resume` / `begin_after_decision`）。
        unclaimed_dead_end: **非空**时，`'no_checkpoint'` 那条路会额外把任务落成
            `failed`（`abandon_unclaimed`，谓语 `owner_instance=''`）。
            🔴 只有人工决定那条路需要它，理由见 `begin_after_decision` 的 docstring。
    """
    payload = await asyncio.to_thread(job.store.load_checkpoint, task_id)
    if not payload:
        # 没有断点 ⇒ 没有恢复的起点。
        if unclaimed_dead_end:
            # ⚠️ 只有**已决定但接不回去**的那条路会走到这里（见 `unclaimed_dead_end`）。
            # `abandon_unclaimed` 的谓词带 `owner_instance=''`，所以若另一个副本
            # 已经认领了它，这次写入一个字节都改不到 —— 那是我们要的（别打死在跑的）。
            done = await asyncio.to_thread(
                job.store.abandon_unclaimed, task_id, reason=unclaimed_dead_end)
            logger.warning(f"[agent] 任务 {task_id} 的人工决定已落但断点不见了，"
                           f"{'已置为失败' if done else '已被别人认领，不处置'}")
        return "no_checkpoint"

    lease = _Lease(lock(lease_name(task_id), 0.0))
    if not await lease.acquire():
        return "busy"

    if not await asyncio.to_thread(claim, task_id, INSTANCE_ID):
        await lease.release()
        return "conflict"

    # ⚠️ 顺序说明：`load_checkpoint` 只按 `tenant_id` 收窄（不含 `username`），
    # 所以上面那一行**可能**读到同租户里别人的快照。但它只在 CAS **赢了之后**
    # 才会被使用 —— 输的那条路径直接 `'conflict'` 返回，payload 一个字节都不外泄。
    try:
        ctx = ctx_from_snapshot(payload, job.ctx)
    except SnapshotCorrupt as e:
        logger.warning(f"[agent] 任务 {task_id} 的断点快照无法重建口径，已置为 failed：{e}")
        await asyncio.to_thread(
            job.store.finish, task_id, status=STATUS_FAILED, owner=INSTANCE_ID,
            unfinished="断点快照已损坏，无法恢复。")
        await lease.release()
        return "corrupt"

    task = asyncio.create_task(_resume(replace(job, ctx=ctx, resumed=True),
                                       task_id, emit, payload, lease,
                                       await_outcome=await_outcome))
    _BACKGROUND.add(task)
    task.add_done_callback(_BACKGROUND.discard)
    return "started"


async def begin_resume(job: Job, task_id: str, emit: Callable[[dict], None], *,
                       lock: Callable) -> str:
    """恢复一条 `paused` 任务。返回 `'started'` / `'busy'` / `'conflict'` /
    `'no_checkpoint'` / `'corrupt'` —— **全是返回值，不抛**（路由层负责翻译状态码）。

    Args:
        lock: `(租约名, timeout) -> 异步上下文管理器`。🔴 **由组装根注入**
            （路由层传 `crawl.locks.distributed_lock`），理由与
            `reconcile_on_startup` 的 `held` 完全相同：`agent/` 不许 import
            `crawl.*`（`tests/test_agent_tools.py` 的 AST 硬闸会拦，函数内懒导入
            也拦），而租约名的折叠函数（`crawl/locks.py::_lock_key`）只能有一份。
            ⚠️ 恢复是**抢**锁（`timeout=0`），不是探 —— 探完再抢之间那个窗口
            足够两个并发请求都以为自己是赢家。

    ## 🔴 顺序固定：读断点 → 抢租约 → CAS → 建 ctx → 注册 → `create_task`

    五步缺一不可，且**不能换序** —— 完整推导在 `_claim_and_start` 的 docstring
    （本函数与 `begin_after_decision` 共用那段主体，只差注入进去的谓词）。

    本入口的 CAS 是 **`claim_resume`**，谓词写死 `status='paused'`。

    ## 🔴 快照要在这一侧校验一遍 ctx（虽然 `run_agent` 也会校验）

    `ctx_from_snapshot` 抛 `SnapshotCorrupt` 时，任务**不能**留在 `paused`：
    它的快照已经不可用，永远恢复不了，界面上是一条**永远点不动**的暂停行。
    所以这里落 `failed`（与「孤儿快照 ⇒ fail-closed 置 failed」是同一条处置，
    只是发现得早一点）。

    ⚠️ `messages`/`steps` 的结构校验（`_missing_rows`）不在这里重复 ——
    它要做完整的一次反序列化，重复一遍等于把快照解析写两处。
    那条路径上 `run_agent` 抛 `SnapshotCorrupt` ⇒ `_execute` 落 `failed`，
    **在发出任何模型请求之前**（见 `loop.py::_prepare_resume` 的调用位置）。
    两条路径落到的状态相同，只是发现的时机不同。

    ⚠️ `'no_checkpoint'` 在这条路径上**不改状态**：这条行要么本来就不该被恢复
    （`paused` 只可能由挂起产生，而挂起必然落快照），要么快照被人工删了 ——
    两种情况下「原样留在 paused + 409」都比「猜一个状态」诚实。
    """
    return await _claim_and_start(
        job, task_id, emit, lock=lock,
        claim=lambda tid, owner: job.store.claim_resume(tid, owner=owner))


async def begin_after_decision(job: Job, task_id: str, emit: Callable[[dict], None], *,
                               lock: Callable) -> str:
    """人工决定（批准 / 拒绝）之后**把执行体接回去**。返回值同 `begin_resume`。

    ## 🔴 为什么要第二个入口，而不是复用 `begin_resume`

    两个入口的**状态完全不同**：恢复那条是 `paused`（用户点的「恢复」按钮），
    这条是 `waiting_human → running`（`decide` 在它自己的事务里改的）。
    CAS 的谓词在那里写死 `status='paused'`（**绝不能放宽**，见 `claim_resume`），
    所以这里只能注入另一把：`claim_after_decision`，谓词
    `status='running' AND owner_instance=''`。

    ## 🔴 批准与拒绝**走同一条路**

    两者都要继续跑：批准 ⇒ 那一次调用真的执行；拒绝 ⇒ 喂模型一句「被用户拒绝」
    让它换条路。把拒绝做成「任务失败」会浪费整条上下文 —— 用户拒的只是**一次调用**，
    他想要的答案还在后面。真正决定接着干什么的是快照里那一行的状态
    （`loop._prepare_resume` 按 `decision_statuses` 分派）。

    ## 🔴 唯一与 `begin_resume` 不同的一处：没有断点 ⇒ 落 `failed`

    这条路上的「没有断点」是**已经决定、但接不回去**：任务行此刻是
    `running` + 无主（`decide` 清空的）+ 租约空 —— 界面上显示「运行中」而
    **没有任何人在跑它**，用户还控制不了它（`stop` 只会往没人读的信号列里写请求）。
    留着它就是留一个纯粹的谎，所以当场落 `failed` 并说明原因
    （`store.abandon_unclaimed`，谓词带 `owner_instance=''` ⇒ 抢不过正在跑的副本）。

    ⚠️ 恢复那条路**不能**这么干：`paused` 是一个稳定的、诚实的状态
    （「暂停了，但没有可恢复的起点」），把它改成 `failed` 反而是丢信息。
    """
    return await _claim_and_start(
        job, task_id, emit, lock=lock,
        claim=lambda tid, owner: job.store.claim_after_decision(tid, owner=owner),
        unclaimed_dead_end="人工确认已完成，但断点快照不在了，无法继续本次任务。")


async def begin_awaited(job: Job, task_id: str, emit: Callable[[dict], None], *,
                        outcome: dict, lock: Callable) -> str:
    """等待中的任务**到点了**（采集跑完 / 超期 / 用户点了「跳过等待，继续」）⇒ 接回去跑完。

    返回值同 `begin_resume`（`'started'` / `'busy'` / `'conflict'` /
    `'no_checkpoint'` / `'corrupt'`）—— **全是返回值，不抛**。

    ## 🔴 第三个入口，第三个 CAS：`claim_awaited`

    三个入口的状态互不相同，各有一把写死谓词的钥匙（⛔ 谁都不许放宽成 `IN (...)`）：

    | 入口 | 起始状态 | CAS 谓词 |
    |---|---|---|
    | `begin_resume` | `paused` | `status='paused'` |
    | `begin_after_decision` | `running` + 无主 | `status='running' AND owner_instance=''` |
    | **`begin_awaited`** | `waiting_event` | `status='waiting_event'`（**不带 owner 条件**，见 `claim_awaited`）|

    ## 🔴 `outcome` 是**必填**，没有默认值

    唤醒方**必须**说清楚「那件事最后怎么了」—— 模型在挂起前收到的最后一句是
    「抓取在后台进行、不等它抓完」，不讲结果的唤醒等于让它**凭空猜**，
    而它会猜「已经抓完了」（然后基于一份不存在的采集结果做分析）。
    三档来源：`awaiter.decide_outcome`（探到的终局 / 超期）、
    `/skip-wait` 路由（`outcome='unknown'`，用户主动不等）。
    ⛔ 别给它加一个「不知道就留空」的默认值 —— 那正是上面那条谎的入口。

    ## 🔴 「跳过等待，继续」与自动唤醒**共用这一条路**

    同一个 CAS、同一个 `_resume`、同一个注入点，只差 `outcome` 的取值。
    另写一条「跳过等待」的路径 = 那三段各存一份（本仓对「唯一实现」的既有纪律）。

    ## ⚠️ 与另外两条入口一样：没有断点 ⇒ **不改状态**

    `waiting_event` 必然伴随快照（挂起时 `_save_checkpoint` 落过），所以
    `'no_checkpoint'` 只可能是快照被人工删了 ⇒ 原样留在 `waiting_event` + 让调用方
    报错，比替它猜一个状态诚实。⛔ **不用 `unclaimed_dead_end`**：那个参数是给
    「已决定但接不回去」用的（`begin_after_decision`），这里没有「已决定」这件事。
    """
    return await _claim_and_start(
        job, task_id, emit, lock=lock,
        claim=lambda tid, owner: job.store.claim_awaited(tid, owner=owner),
        await_outcome=outcome)


async def _resume(job: Job, task_id: str, emit: Callable[[dict], None],
                  payload: dict, lease: _Lease,
                  await_outcome: dict | None = None) -> None:
    """恢复执行体（`begin_resume` / `begin_after_decision` 起的那个 task）。

    ⚠️ 它**不被 `await`**（`create_task` 出来的），所以异常在这里收住 ——
    `_execute` 已经把终态落好了，异常继续往上走只会让事件循环在 GC 时打一条
    「Task exception was never retrieved」，那是给排障添噪声而不是添信息。
    🔴 `job.resumed` 已经在 `_claim_and_start` 里置好（审计文案靠它区分
    「提问」与「恢复提问」）。
    """
    prior = ""
    try:
        row = await asyncio.to_thread(job.store.get, task_id)
        prior = (row or {}).get("answer") or ""
    except Exception as e:  # noqa: BLE001 —— 读不到旧答案只是少一层兜底
        logger.warning(f"[agent] 恢复任务 {task_id} 时读旧答案失败：{e}")

    try:
        await _execute(job, task_id, emit, resume_from=payload, prior_answer=prior,
                       await_outcome=await_outcome)
    except asyncio.CancelledError:
        # 真取消（关机排干）—— 与 `_execute` 的处置一致：不落终态、原样穿透。
        raise
    except Exception as e:  # noqa: BLE001 —— 见 docstring
        logger.warning(f"[agent] 恢复任务 {task_id} 的执行体异常结束：{e}")
    finally:
        await lease.release()


#: 心跳 task 的强引用（防 GC，见 `start_task` 里的注释）
_HEARTBEATS: set[asyncio.Task] = set()

#: 长期记忆抽取 task 的强引用 —— **与 `_HEARTBEATS` 逐字同一个理由**：
#: `create_task` 的返回值不留引用，CPython 会在下一条语句之后回收它，而
#: 「任务被 GC 掉」的表现是**静默**的：抽取不发生、成本不记、界面上一切正常
#: （既有教训见 `start_task` 里那段注释与 `_RESUMES`）。
_EXTRACTIONS: set[asyncio.Task] = set()


def _schedule_memory_extraction(job: Job, out: dict) -> None:
    """把长期记忆的抽取甩到后台（设计稿 §6.1）。**⛔ 绝不阻塞答案路径。**

    ✅ 触发点选在 `_finish_after_answer` 里、`append_turn` **成功之后** ——
    于是两个"不该抽"的场景都是**白拿**的，不必在这里各抄一遍条件：

    - 「暂停 / 终止的那一次」：调用点本来就带 `if not signal.hit:`（见 `run_task`）；
    - 「轮次没落库」：`append_turn` 的 `False` 有三种成因 —— DB 抖动、线程不属于你、
      线程没了。后两种意味着**这条会话已经被删了** ⇒ 抽出来就是一条「来源已不存在」
      的记忆，只能靠「来源已过期」那条路才删得掉；第一种则会让抽取**写进同一个抖动的库**。
      两种都不值得花这次 token。

    🔴 抽的是 `job.question` + `out["answer"]` 这一对（**不是** `history`）：
    记忆要的是"这一轮说了什么"，历史那几轮**早就抽过了**（每轮都抽，§6.1）。

    ⚠️ 与 `_finish_after_answer` 的其余部分**同步**不同，这里起的是一个**后台协程**：
    它要 await 一次真实的 LLM 调用（秒级），而答案此刻已经在用户屏幕上了
    （`_emit_terminal` 就在紧接着的下一句）。用 `await asyncio.to_thread(...)` 也
    不阻塞事件循环，但那会把**这一次 run 的收尾**（以及关机排干）白白拖后几秒
    —— 抽取是本条链路上最不重要的一步，它没有理由延长任何人的等待。
    """
    if job.conv_store is None or not job.conversation_id:
        return
    try:
        from .memory_extract import extract_memories

        task = asyncio.create_task(extract_memories(
            job.question, out.get("answer") or "",
            tenant_id=job.ctx.tenant_id, username=job.ctx.username,
            conversation_id=job.conversation_id,
        ))
    except Exception as e:  # noqa: BLE001 —— 调度失败同 §6.1：记日志、不冒泡
        logger.warning(f"[{job.request_id}] 记忆抽取未调度: {e}")
        return
    _EXTRACTIONS.add(task)
    task.add_done_callback(_EXTRACTIONS.discard)


async def _heartbeat_loop(store: AgentTaskStore, task_id: str) -> None:
    """每 `agent_task_heartbeat_s` 秒推一次心跳，直到被取消。

    🔴 **与工具调用无关地独立走**：它要证明的是「这个进程还活着且还在管这个任务」，
    所以**必须在长工具调用期间也继续跳** —— 那正是最需要它的场景
    （一次 `sql_query` 可以占住线程 90 秒）。
    ⚠️ 用 `to_thread`（写 DB 不能让事件循环卡住流式输出）；失败只记日志不退出循环
    ——一次写失败不该让这个任务从此失去活性信号。
    """
    interval = heartbeat_interval_seconds()
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(store.touch_heartbeat, task_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 —— 见 docstring
            logger.warning(f"[agent] 心跳循环出错（任务 {task_id}）：{e}")


def _out_elapsed_ms(out: dict, t0: float) -> int:
    """这个任务**跨所有尝试**的墙钟（毫秒）。

    🔴 优先用 `run_agent` 报回来的 `elapsed_ms` —— 它把暂停 / 人工确认之前那几次
    尝试也累计了（快照里接力，见 `loop._snapshot_payload`）。`t0` 只量**这一次**
    尝试，而 `file_export` 这类 `needs_approval` 的工具**每次都先暂停** ⇒ 只量
    最后一段会把总耗时报小一个数量级（实测 70s 的任务报成 5.9s）。
    ⚠️ 手搓 `out` 的用例没有这个键 ⇒ 回落墙钟（与从前逐字一致）。
    """
    v = out.get("elapsed_ms")
    if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
        return v
    return round((time.perf_counter() - t0) * 1000)


def _finish_after_answer(job: Job, task_id: str, out: dict, t0: float) -> None:
    """落会话轮次。**同步**（在事件循环里直接调）—— 与阶段 1 的位置逐字一致。

    ⚠️ 落库失败**不许连累答案**：`append_turn` 自己吞异常只记日志并返回 bool，
    这里再包一层是防它之外的意外（如 import 失败）把正常流程带崩。

    🆕 末尾还**排一个后台 task**（长期记忆抽取，见 `_schedule_memory_extraction`）。
    ⛔ 别因为这个就往上面那行"同步"里加 `await` —— 函数本身仍然同步返回，
    排出去的那件事不在这条路径的等待链上。
    """
    if job.conv_store is None:
        return
    try:
        ok = job.conv_store.append_turn(
            job.conversation_id,
            question=job.question,
            answer=out["answer"],
            trace=out["agent_trace"],
            unfinished=out["unfinished"],
            iters=out["iters"],
            # 🆕 同 `_emit_terminal` 的 `total_elapsed_ms`：`run_agent` 的这份含
            # **暂停前那几次尝试**，而 `t0` 只量最后一段（见那个函数里的注释）。
            elapsed_ms=_out_elapsed_ms(out, t0),
            task_id=task_id,
            # 🔴 本轮**实际**用的轮次上限，落库而不是读时现取 `settings`
            # （`stats.py` 的「触顶」分桶靠它；配置一改，历史分桶就全错，而
            #  「该加轮次」与「模型有故障」的处置方向**相反**）。见 `models/agent.py`。
            max_iters=out.get("max_iters", 0),
            # 🆕 孪生列：本轮**实际**用的总预算（毫秒）。理由同 `max_iters`
            # —— 落库而不是读时现取 `settings`，否则配置一改历史行的判定就漂。
            # ⚠️ `.get(..., 0)` 的兜底口径与上面一致：**缺键 = 未知（0）**，
            # ⛔ 不许写成"取不到就用当前设置替它编一个"。
            total_timeout_ms=out.get("total_timeout_ms", 0),
            # 🆕 每轮模型正文（`[{iter, text}]`）—— 面板按轮显示「这一轮想干什么」。
            # ⚠️ `.get("rounds") or []` 不是 `.get("rounds", [])`：**两者在这里等价**
            # （下面没有别的 `or` 分支），写 `or` 是明确**把 `None` 也当空**，
            # 与列的可空性（存量行 = NULL）同一口径，读的人不必回头确认列注释。
            # ⚠️ 与 `max_iters`/`total_timeout_ms` 的 `0` 一样，**缺键 = 没有这个信息**，
            # 别在这里"用当前配置编一个"。
            rounds=out.get("rounds") or [],
            # 🆕 归因列：本轮**模型实际看见**的方案 id。
            # 🔴 `.get("scenario_ids")` **不带默认值** —— 缺键要落 `NULL`（未知），
            # ⛔ 不是 `[]`（"知道、且一条都没挂"）。这与上面 `max_iters`/`total_timeout_ms`
            # 用 `0` 当未知是同一件事的两种写法：那两列是**非空**列，只能拿哨兵值表示未知。
            # ⚠️ 注意它与紧邻的 `rounds` **写法不同**（那个是 `or []`）：`rounds` 的三态
            # 在 REST 侧已经被收敛成两态（`_turn_dict` 的 `or []`），而复用它的写法会
            # 把这一列的"未知"第一道口子上就抹掉。⛔ 别为了"看起来一致"改成 `or []`。
            scenario_ids=out.get("scenario_ids"),
            # 🆕 版本 map（`{技能 id: "1.0.0"}`）。**与上一列逐字同款**：
            # ⛔ `.get(...)` 不带默认值 —— 缺键要落 `NULL`（版本未知），
            # 不是 `{}`（"知道、且一条都没挂"）。两列是一行上的两个字段，
            # 三态必须一起成立（见 `AgentTurn.skill_versions` 的注释）。
            skill_versions=out.get("skill_versions"),
            # 🆕 S10b-B2：答案里的图（`[{"src", "option"}]`）。**不带默认值** ——
            # 缺键落 `NULL`（未知 / 手搓 `out` 的调用方），⛔ 不是 `[]`（"知道、且没有图"）。
            # 同 `scenario_ids`/`skill_versions` 的三态，理由逐字相同。
            charts=out.get("charts"),
            # 🆕 P2-①：这一轮的研判图（`entity_graph` 的 done 帧攒下来的）。
            # 🔴 与 `charts` 一样**不带默认值** —— 缺键落 `NULL`（未知），
            # ⛔ 不是 `[]`（"知道、且没有图"）。手搓 `out` 的用例就走这条。
            # ⚠️ 恢复过的任务这里含**快照接回来的**那几张（见 `_snapshot_payload`）。
            graphs=out.get("graphs"),
        )
        if not ok:
            logger.warning(f"[{job.request_id}] 会话 {job.conversation_id} 轮次未落库")
        else:
            # 🆕 长期记忆抽取（§6.1）：**只在这一轮真的落了库之后**才排（理由见
            # `_schedule_memory_extraction` 的 docstring）。它起的是后台 task
            # ⇒ 本函数仍然是「同步、不阻塞答案」的那一个。
            _schedule_memory_extraction(job, out)
    except Exception:
        # 裸 except 是**有意**的（见上：落库失败不许连累答案）。
        # ⚠️ 这里**不加** `noqa: BLE001` —— 下面调了 `logger.exception`，ruff 对
        # 「记了堆栈的裸 except」本就放行；加了反而会被 RUF100 报成无用指令
        # （同 `api/routes_agent.py` 里那条注释）。
        logger.exception(f"[{job.request_id}] 落库抛出未预期异常")


def _tool_facts(out: dict) -> tuple[ToolCallFact, ...]:
    """`out["tool_calls"]`（`loop._tool_call_facts` 的裸三元组）→ 信封的 `ToolCallFact`。

    🔴 **转换点就在这里、只有这一个**：循环层出于 AST 白名单的理由（`agent/loop.py`
    不 import `notifier`，见 `notifier.py` 的模块 docstring）只传裸元组，信封的形状由
    本函数兑现。⇒ 两处字段顺序若对不上，**没有任何一条静态检查会发现** ——
    用例 `test_b15` 用真 store 走一遍端到端来钉这一点。

    ⚠️ 读不出来（缺键 / 形状不对）⇒ 返回空元组并记一条 warning，**不是**抛异常：
    通知是支线，而这里离终局落库只隔一次 `await`（见 `_notify_terminal` 的 docstring）。
    """
    try:
        return tuple(ToolCallFact(str(t[0]), bool(t[1]), bool(t[2]))
                     for t in (out.get("tool_calls") or ()))
    except Exception as e:  # noqa: BLE001 —— 支线，见 docstring
        logger.warning(f"[agent] 读工具轨迹失败（本次通知不带它）：{e}")
        return ()


async def _notify_terminal(job: Job, task_id: str, status: str,
                           *, ref: str = "",
                           awaited: bool = False,
                           tool_calls: tuple[ToolCallFact, ...] = ()) -> None:
    """落库**之后**，把这条任务通知交给注入的通知器（`notifier.py`）。

    ## 🔴 位置：CAS 成功之后，而且必须**重读一行**

    `last_viewed_at` 的判据是**这一刻**的值，⛔ 不是循环开始时那份
    （用户完全可能是在任务快跑完时看的它）。所以这里读的是刚写完的那一行。

    ## 🔴 只在**三档**发

    `completed` / `failed`（终局）+ `waiting_human`（要用户点头，**不是终局**）。
    ⛔ `paused` / `waiting_event` 一条都不发（它们后面还会有动作，而且用户马上要
    按按钮），在那两档上发通知 = 把「你可以去看了」发给一个**其实还没结束**的任务。

    ⚠️ 这里**不判**哪一档该出站内行、哪一档该站外推送 —— 那是投递侧的判定
    （`alerts/task_notice.py`）。本函数只负责「把信封递出去」。

    ## 🆕 两个只能从 `out` 来的事实（2026-09-28 用户报障批）

    `awaited` / `tool_calls` **都不落库、也不在任何一张表里**（理由见各自的注释与
    `notifier.ToolCallFact`）⇒ 只能由调用方从 `out` 里取出来**当场**递。⛔ 别想着
    「先存进 `agent_tasks` 再加一列」：`await_kind` 的教训就在那儿（那列的不变式是
    `!= '' ⟺ waiting_event`，恢复即清空 ⇒ 「曾等过」在终局那一刻读不出来）。

    ⚠️ 两个参数都有默认值 ⇒ **手工构造的调用点（用例）行为与改动前一致**；
    也就是说「忘了传」不会被任何开关拦下，只会在用例里露出来 —— 这正是
    `test_b15`（真 store 端到端）存在的理由。

    ## ⚠️ 调用者必须 `await`，而慢的那一半在注入侧

    真投递（`deliver_alert` 带 `timeout=15` × `retries=3` ⇒ 最坏 ~45s）由
    `alerts/task_notice.py` **自己** `create_task` 出去并持强引用 —— 本函数只等
    「信封递出去」那一瞬间。`notify_terminal` 自己**永不抛**（见它的 docstring），
    所以这里不需要再包一层 try。

    ⚠️ `notice_row` 读失败 ⇒ `None` ⇒ **静默跳过**：读不到行只是「这次不通知」，
    ⛔ 绝不能因此让终局落库这件事看起来失败（它已经成功了）。
    """
    try:
        row = await asyncio.to_thread(job.store.notice_row, task_id)
    except Exception as e:  # noqa: BLE001 —— 见 docstring
        logger.warning(f"[agent] 读通知行失败（任务 {task_id}）：{e}")
        return
    if not row:
        return
    await notify_terminal(TaskNotice(
        task_id=task_id,
        tenant_id=str(row.get("tenant_id") or ""),
        username=str(row.get("username") or ""),
        # ⚠️ 用**刚落到库里**的 status，不是传进来的那个：两者的区别只可能在
        # 「CAS 没赢」时出现（另一个执行体已经写了终态），而那种情况下我们连
        # 通知都不该发 —— 真发的那个是赢了 CAS 的那一边。
        status=str(row.get("status") or status),
        question=str(row.get("question") or ""),
        answer=str(row.get("answer") or ""),
        last_viewed_at=row.get("last_viewed_at"),
        # 🆕 这一轮的残缺标记。🔴 **必须递给投递侧**：`status` 只说明"模型把话说完了"，
        # 而「挂起等的采集没等到」恰恰是在 `completed` 下的**残缺**轮次
        # （判据见 `loop._await_unfinished`）—— 只看 `status` 就会对用户说
        # 「✅ 任务已完成」，而正文里写着"状态未知"。
        unfinished=str(row.get("unfinished") or ""),
        # ⚠️ 来自**控制信号**（`loop.py` K1′ 把 `decision_id` 塞进 `mark_hit` 的 ref），
        # 不是从 `row` 里读的：`notice_row` 是**八字段窄投影**（`task_store.py`），
        # 里面没有 decision。⛔ 别为了这个去撑开它 —— 那是另一批的事。
        ref=ref or "",
        # 🆕 两个**只能从 `out` 拿**的事实（它们都不落库，见各自的注释）：
        # `awaited` 是站外推送的闸门，`tool_calls` 是「模型说它做了」的唯一反证。
        # ⚠️ 默认值让**手工构造的信封**（用例、老调用点）行为与改动前逐字一致：
        # `awaited=False` ⇒ 若 `completed` 且完整，则**不推**（见 `task_notice`）。
        awaited=bool(awaited),
        tool_calls=tool_calls,
    ))


#: 🔴 `signal.kind` → `(落库状态, 给用户看的 note)`。**中断分档的唯一真值表**。
#:
#: ⚠️ **本表此前是一个 `if/elif/elif/else` 链，末尾的 `else` 是敞着的** —— 新加一种
#: 中断原因**不报错、不崩**，而是静默落成 `paused`。那不是崩溃，是**说谎**：
#: 界面上会出现一个「恢复」按钮（`TaskCard.vue`），用户点一下，
#: `claim_resume`（谓词 `status='paused'`）就把一个**平台刚判定不该继续**的任务放行了。
#: ⇒ 收成表：加档必须**也加在这里**，而「加了 `control.KINDS`、忘了加本表」
#: 由 `tests/test_agent_terminal_dispatch.py` 当场打红（表 ∪ {默认档} ≡ `control.KINDS`）。
#:
#: ⛔ **别把人工确认并进 `paused`**：两者的**唯一出口不同**。`paused` 的出口是
#: 「恢复」（谓词 `status='paused'`），人工确认的出口是「批准/拒绝」
#: （谓词 `status='waiting_human'`）—— 用户的动作不是同一个按钮，界面上要渲染的
#: 也是待决卡片而不是恢复按钮。混在一起的话，恢复端点会把一个「尚未决定」的任务
#: 当成「用户已经决定要继续」放行 ⇒ 那条被拦下的高危调用**在执行体从没拿到批准的
#: 情况下被重放**。`task_store` 那两个谓词是分开写死的，这里落的状态必须与它们对齐。
_TERMINAL_BY_KIND: dict[str, tuple[str, str]] = {
    control.CONTROL_STOP: (STATUS_FAILED, "任务已被终止。"),
    control.KIND_APPROVAL: (STATUS_WAITING_HUMAN, "任务在等待人工确认，批准后会从断点继续。"),
    # 🆕 第四档：不是任何人按的按钮，是执行体自己在 K3′ 决定停下来等一件事。
    # ⛔ 别并进 `paused`（出口不同：`paused` 的出口是「恢复」按钮，谓词
    # `status='paused'`；这一档的出口是**采集终局 / 超期 / 「跳过等待，继续」**，
    # 谓词 `status='waiting_event'`）。并进去的后果不是报错，而是用户点一次
    # 「恢复」就把一个**采集还没跑完**的任务放行 —— 模型拿到一个不存在的
    # 「采集结果」，比现状（诚实的「没等」）更坏。
    # ⚠️ `await_kind` / `await_ref` / `await_deadline` **不在这里写**：
    # 它们由 `loop` 在抛 `_Paused` **之前**经 `store.set_awaited` 落好
    # （只有循环手里有 ref，见 `control.raise_for_await` 的 docstring）。
    # `_emit_terminal` 是**状态列**的唯一写入者，不是等待信息的。
    control.KIND_AWAIT: (STATUS_WAITING_EVENT,
                         "任务正在等待采集完成，采集结束后会自动继续。"),
    # 🆕 第五档（批 11）：政策拦截判「终止」。⚠️ **落 `failed` 与 `stop` 同档**，
    # 但 note 逐字不同 —— 复用 `stop` 会让审计与通知说「任务已被终止」，
    # 而用户根本没点过终止（那一档的语义是**用户动作**）。
    # ⚠️ 文案取自 `control.POLICY_ABORT_NOTE` 而**不是**在此写第二份：
    # 同一个串还要进 `loop.py`（写 `agent_turns.unfinished`）与统计桶表前缀，
    # 三处漂移的后果是"统计里查不到、界面上看得见"。见该常量的注释。
    control.KIND_POLICY_ABORT: (STATUS_FAILED, control.POLICY_ABORT_NOTE),
}

#: 表里没有的 kind 落这里 —— 今天只有 `""`（信号没命中，本函数不会被走到）与
#: `pause`。⚠️ 它是 `paused` 的**唯一**来源，`claim_resume` 的谓词依赖它。
_TERMINAL_DEFAULT: tuple[str, str] = (STATUS_PAUSED, "任务已暂停，可以恢复继续。")

#: 🔴 **「没有断点可恢复」的那几档** —— 判据不是"是不是失败"，是"用户能不能接着跑"。
#: 清快照与「带工具轨迹的失败通知」都挂在这一档上（见下面 `stopped` 那一支的长注释）。
_NO_CHECKPOINT_KINDS: frozenset[str] = frozenset({
    control.CONTROL_STOP,
    # 🆕 政策终止与 `stop` 同理：它落 `failed`，而 `failed` **没有恢复出口**
    # （`claim_resume` 的谓词是 `status='paused'`）。不留快照的**理由**与 `stop` 逐字相同：
    # 留着的话，「按任务维度回放」会给一个**已终止**的任务回吐 `interrupted_snapshot`
    # —— 端点在替一个矛盾作证。见下面 `clear_checkpoint` 那一支的长注释。
    control.KIND_POLICY_ABORT,
})


async def _emit_terminal(job: Job, emit: Callable[[dict], None], task_id: str,
                         out: dict, t0: float,
                         signal: control.PauseSignal) -> None:
    """审计 + 落终态 + **流的最后一个事件**。

    🔴 **不变式：一次流恰好一个终止事件**（`done` / `error` / `paused`）。
    路由那条排干循环是「读到终止就 break」，所以这里漏发一个，
    客户端就会挂在一条永不结束的 SSE 上（不是报错，是**永远转圈**）。
    这就是本函数必须同时管落库与发事件的原因 —— 它们不能分家，
    分家就会出现「落了终态但没发事件」这种只表现为界面卡死的状态。

    🔴 挂起/终止**不发 `done`**：`done` 的语义是「答完了」，
    在一条没有答案的流上发它，前端会渲染成一个空的回答（而真相是任务停住了、
    可以恢复）。改用新阶段 `paused`（载荷见下），它是**新增**阶段，
    既有前端不认识 ⇒ 会忽略它并随流关闭收尾 —— 这正是本轮（前端批次之前）
    想要的降级：**不假装答完，也不假装失败**。

    ⚠️ `task_id` / `task_status` 是**只追加**的字段（阶段 1 的载荷一字不动，
    既有前端不读也不坏；任务列表用 `GET /agent/tasks`，不读 SSE）。
    """
    if job.request is not None:
        # 🔴 **恰好一条**审计：工具内部的 `run_pipeline` 走 `record=False` 不写审计
        # （见 `api/pipeline.py` 的 `record` docstring），所以这次提问在审计里只有这一行。
        # 轨迹进 detail，便于事后复盘模型调了什么。
        # ⚠️ 审计失败**不许连累答案**：下面那个 try 是它的全部射程。
        _trace = "；".join(
            f"{t['tool']}({'成功' if t['ok'] else '失败'},{t['elapsed_ms']}ms)"
            for t in out["agent_trace"]
        )
        try:
            # 🔴 **必须函数内懒导入**：`from ..api.deps import ...` 在模块层会触发
            # `octoever.api.__init__` → `routes` → `routes_agent` → 本模块，
            # 而此时本模块只初始化到一半 ⇒ `AttributeError: partially initialized
            # module`（实测）。本仓既有先例：`mcp_ext/loader.py` 里的 `ToolSpec` 同理。
            from ..api.deps import audit_action

            audit_action(
                job.request, "智能调度",
                # 🆕 恢复的那一次**必须**能一眼看出来：恢复必然产生第二条审计
                # （第一条写在下挂时那一次），而两次的 `question` 逐字相同 ——
                # 不区分的话超管会以为同一个问题被问了两次，去查一个不存在的重复。
                f"{'恢复提问' if job.resumed else '提问'}: {job.question[:80]}"
                + (f" | 工具: {_trace}" if _trace else " | 未调用工具")
                + (f" | 未完成: {out['unfinished']}" if out["unfinished"] else ""),
            )
        except Exception as e:  # noqa: BLE001 —— 审计失败不该让答案发不出去
            logger.warning(f"[{job.request_id}] 写审计失败：{e}")

    if signal.hit:
        # 🔴 **分档表在模块级 `_TERMINAL_BY_KIND`**（kind → `(状态, note)`），这里只**用**它。
        # ⛔ 别在本处重新散成 `if kind == ...`：散开就回到了"新档静默掉进 `else`"那个坑
        # —— 完整性用例守的是**那张表**，不是这里的分支。
        #
        # ⚠️ `stop` 的「**没有断点可恢复**」不是靠它落的 `failed` 实现的：
        #    循环层**照样落**快照（`loop.py` 的 `except control._Paused` 不按 `p.kind` 分叉），
        #    是**任务层**在这一支里把它清掉的（见下面 `clear_checkpoint`）。
        #    ⛔ 旧注释写的是「`stop` 不落快照」—— 那是**假的**，实测见
        #    `test_a_real_stop_leaves_no_checkpoint_end_to_end`。
        stopped = signal.kind in _NO_CHECKPOINT_KINDS
        status, note = _TERMINAL_BY_KIND.get(signal.kind, _TERMINAL_DEFAULT)
        if task_id:
            await asyncio.to_thread(
                job.store.finish, task_id, status=status, owner=INSTANCE_ID,
                # 🔴 **照写已生成的部分答案**：它已经推到前端了，丢在库里会让
                # 「刷新之后这一行什么都没有」—— 用户明明看见模型说了一半。
                # 恢复跑完时终态那次 `finish` 会把它覆盖成最终答案。
                answer=out["answer"], unfinished=note, iters=out["iters"])
            # 🆕 **两档**告知发起人（第三档 `completed` 在下面那个 `if task_id` 里）：
            #
            # · 终止（`failed`）—— 是**终局**，只此一次；载荷在这一档是完整的
            #   （执行体在场、`out` 刚拿到），而且「失败了」比「成功了」更值得说一句。
            #   （见 `docs/archive/agent-await-event-design.md` §6.4 那张表。）
            # · 人工确认（`waiting_human`）—— **不是终局**，但它是一次「要你点头」的
            #   邀请，正是站内收件箱存在的理由之一。⚠️ 它**两半都出**（站内行 + 站外推送，
            #   后者 2026-09-28 拍板加上）：这一档时效性最强，用户不在场时不推就等于
            #   任务卡死而他永远不知道。判据仍在 `alerts/task_notice.py::_stale`。
            #   `ref=signal.ref` = 那条待决行主键 ⇒ 同一任务**第二次**请求确认才不会被
            #   幂等键吃掉（见 `alerts/inbox.py::dedupe_key_of`）。
            #
            # ⛔ `paused` / `waiting_event` 仍然**一条都不发**（`test_agent_task_notice.py`
            #    的 b6 钉着）：两者后面都还有动作，用户也马上要按按钮 —— 给它们发
            #    「你可以去看了」是把人叫到一个其实还没结束的任务上。
            if stopped:
                # 🔴 **终止 ⇒ 清掉循环层刚落的那份快照。**
                #
                # 循环层**有意不与任务层分叉**：它不知道「留不留」的策略
                # （`loop._save_checkpoint` 的三种中断一视同仁），策略在任务层 ——
                # 于是「`stop` 没有断点可恢复」这句话必须**由这里兑现**。
                # 少了这一步的后果**不是报错、也不是界面异常**，而是：
                # ① `resume` 端点会看到一个有断点的 `failed` 任务；
                # ② 🆕 「按任务维度回放」（`GET /tasks/{id}/trace`）会给一个**已终止**
                #    的任务回吐一份 `interrupted_snapshot` —— 端点在替一个矛盾作证
                #    （`runner` 明说终止没有断点可恢复）。这一条是**实测**的：
                #    `test_a_real_stop_leaves_no_checkpoint_end_to_end`。
                #
                # ⚠️ **只在这一支清**，⛔ 别顺手提到 `_emit_terminal` 顶部：
                # `has_checkpoint` 还被 `reconcile_on_startup` 与 `mark_stranded`
                # 用来判 `paused` / `failed` ⇒ 提前清会把**真的可恢复**的任务
                # 在对账时误判成残留。
                # ⚠️ `clear_checkpoint` 自己 fail-quiet（删不掉只记 warning）⇒ 这里不必再包。
                await asyncio.to_thread(job.store.clear_checkpoint, task_id)
                # 🆕 终止也带工具轨迹：这一档恰恰最需要它（「它到底动没动手」）。
                # ⛔ 不带 `awaited` —— 那只是 `completed` 档的闸门（`failed` 恒推）。
                await _notify_terminal(job, task_id, status, tool_calls=_tool_facts(out))
            elif signal.kind == control.KIND_APPROVAL:
                # ⛔ **刻意不传 `tool_calls`**：`waiting_human` 的正文不许提工具名与入参，
                # 这是设计稿 §7.5 的明文，也是本档与另外两档的唯一区别
                # （`test_b14` 钉着）。要看到底是什么操作，去任务屏的待决卡片。
                await _notify_terminal(job, task_id, status, ref=signal.ref)
        emit({"stage": STAGE_PAUSED, "task_id": task_id, "task_status": status,
              "conversation_id": job.conversation_id, "text": note})
        return

    if task_id:
        await asyncio.to_thread(
            job.store.finish, task_id, status=STATUS_COMPLETED, owner=INSTANCE_ID,
            answer=out["answer"], unfinished=out["unfinished"], iters=out["iters"])
        # 🆕 「任务已完成，可登录查看」—— 本批要的就是这一条。
        # 🔴 两个事实都**必须**带（2026-09-28 用户报障）：
        # `awaited` 决定这一档还推不推 —— 没等过任何东西的当场答完**只出站内行**
        # （判据在 `alerts/task_notice.py`，这里只递事实）；`tool_calls` 让推送能
        # 说出「本次任务调用：… / 未调用任何写操作」，也就是**不替模型的话背书**。
        await _notify_terminal(job, task_id, STATUS_COMPLETED,
                               awaited=bool(out.get("awaited")),
                               tool_calls=_tool_facts(out))
    emit({
        "stage": STAGE_DONE,
        "conversation_id": job.conversation_id,
        "answer": out["answer"],
        "agent_trace": out["agent_trace"],
        "tools_available": out["tools_available"],
        "note": out["note"],
        "unfinished": out["unfinished"],
        "iters": out["iters"],
        # 🆕 每轮模型正文（`[{iter, text}]`）—— Trace 面板把它按 `iter` 并进轮分组，
        # 实时那一遍与刷新后走 REST 的那一遍**必须是同一份形状**
        # （前端两处各取一次：`done` 事件取这里，`restore()` 取 `agent_turns.rounds`）。
        # 🔴 **必须 `.get`**：`run_agent` 的返回里现在有这个键，但**用例会手搓返回值**
        # （`test_agent_resume.py` 那条脚本化结果就没有它，而它照样走到这个 done 帧）
        # ⇒ 直取是 KeyError：一条**只有测试才复现**的 500，线上永远看不见。
        "rounds": out.get("rounds") or [],
        # 🆕 S10b-B2：正文里那些 ```chart 围栏的**已建成 ECharts option**
        # （`[{"src": 围栏源码, "option": {...}}]`）。前端拿它把围栏**就地**画成图，
        # 并把每张图做成可下载的 PNG。真实数据来自同一次 run 的 `sql_query`
        # （`loop.py::_inline_charts`），⛔ 前端不重算 option（与导出侧**同一份实现**）。
        # 🔴 **必须 `.get`**：手搓 `out` 的用例（同上面 `rounds` 那条）没有这个键。
        # ⚠️ 空数组 = 这一轮没有可画的图（也可能是画不出来）⇒ 前端保留围栏源码。
        "charts": out.get("charts") or [],
        # 🆕 2026-11-08：总耗时取 `run_agent` 报的那个数（它把**暂停前那几次尝试**
        # 也累计进去了）。⛔ 别退回 `perf_counter() - t0`：`t0` 是**每次尝试**各起
        # 一个的，而人工确认（`file_export` 必经）会断流再恢复 ⇒ 那个写法会把
        # 一个 70s 的任务显示成最后那 5.9s（用户报障「总耗时计算不对」）。
        # ⚠️ 手搓 `out` 的用例（同上）没有这个键 ⇒ 回落墙钟，形状不变。
        "total_elapsed_ms": _out_elapsed_ms(out, t0),
        "task_id": task_id,
        # 降级（没建成任务行）时如实说是空的，而不是编一个没有对应行的状态
        "task_status": STATUS_COMPLETED if task_id else "",
    })


# ═══════════════════════════════════════════════════════════
#  启动对账
# ═══════════════════════════════════════════════════════════

async def reconcile_on_startup(*, held: Callable[[str], bool]) -> dict:
    """收敛上次进程留下的 `running` 行（**进程起不来也要能跑**）。

    Args:
        held: `租约名 -> 是否仍被持有`。🔴 **必须由组装根注入**
            （`main.py` 传 `crawl.locks.lock_is_held`），原因有两条，缺一不可：

            1. **`agent/` 不许 import `crawl.*`** ——
               `tests/test_agent_tools.py::test_no_write_capable_imports` 是 AST 硬闸
               （禁的是「能不可撤销烧配额的写操作包」），而且它 `ast.walk` 整个文件，
               **函数内懒导入照样拦**。本模块第一版就是那么写的，当场红。
            2. **租约名的折叠函数只能有一份**（`crawl/locks.py::_lock_key`）：
               本模块只负责给出名字（`lease_name`），折叠由那一边做。
               自己再写一份 `IS_USED_LOCK` 查询 = 两处折叠各说各话，
               而漂移的后果是**探针去问一个没人持有的名字 ⇒ 对账把另一个副本
               正在跑的任务判死**（任务被跑两遍、有副作用的外部工具被调两次）。

            ⚠️ 恢复路径（`begin_resume`）的 `lock` 参数是**同一条纪律的第二个出口**：
            它要**抢**租约（`timeout=0`）而不是探，但注入方式一模一样
            （路由层传 `crawl.locks.distributed_lock`）。
            ⛔ 不要为了图省事在 `agent/` 里 import `crawl.locks`。


    判据是 **`租约空了` 或 `心跳很老`**（**或**，不是与 —— 见下），
    取到就收敛：有断点转 `paused`（可恢复），无断点转 `failed`。

    ## 🔴 为什么是「或」——这一段与计划稿写得不同，是写代码时发现的

    计划稿写的是「租约探不到 **且** 心跳老」。那个**与**有一个确定性的洞：
    执行体在**正常关机**时（`drain_agent_tasks` 超时取消，见本文件末尾）**不落终态**，
    行留在 `running`、租约随连接关闭立刻释放，而心跳停在最后一次 tick。
    此时**快速重启**（宽限期内，默认 90s 内）⇒ 探针说「没人持」、心跳说「还新鲜」
    ⇒ **两个信号都不满足，这行永远收敛不掉**，而 `reconcile_on_startup` 只在启动跑一次
    ⇒ 界面上它就永远转圈。这不是罕见路径，是**每次重启都快于 90 秒**就会中的。

    换成「或」之后两个信号各自成立即收敛，它们证明的事**本来就各自充分**：

    - **探针说「没人持」** ⇒ 没有任何副本打算执行它。这是**主判据**（普通崩溃、
      正常关机、SIGKILL —— 进程一死连接就断，锁立刻释放，MySQL 侧准确）。
      ⚠️ 它**刻意不受宽限期约束**：宽限是给心跳那一路的，给探针加宽限就是上面那个洞。
    - **心跳很老** ⇒ 持有者的进程**不再推进这一列**了。这是给「探针**撒谎**」准备的
      —— 半开 TCP 连接下 MySQL 仍认为锁被持有（`models/agent.py` 的 `heartbeat_at`
      那一段有完整论证）。宽限期（`agent_task_stranded_grace` × 心跳间隔）就守在这一路：
      它要挡住的是「刚建好、心跳循环还没跳第一下」那一小段窗口
      （`create()` 已经把 `heartbeat_at` 写成了当前时间，所以那个窗口实际很窄）。

    ⚠️ **本进程正在跑的任务不会被误杀**：本次启动 `_TASKS` 必然是空的（进程刚起），
    而别的副本在跑的任务要么探针说「有人持」、要么心跳新鲜。两路都不成立才收敛
    —— 那正是「对方真的没了」。
    ⚠️ 收敛**不做 owner CAS**（对账的前提就是 owner 没了），但 `mark_stranded` 内部
    对 `status='running'` 做了 CAS ⇒ 两个副本同时启动并跑对账时只有一个能改。

    ⚠️ **不抛**：对账失败不该拦住服务启动。返回统计供日志使用。
    """
    _TASKS.clear()      # 进程刚起，之前的登记全是上一个进程的
    stats = {"checked": 0, "paused": 0, "failed": 0, "kept": 0}
    try:
        rows = await asyncio.to_thread(running_tasks)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[agent] 启动对账扫描失败（非致命）：{e}")
        return stats

    for row in rows:
        stats["checked"] += 1
        tid = row["id"]
        try:
            taken = await asyncio.to_thread(held, lease_name(tid))
            stale = heartbeat_is_stale(row.get("heartbeat_at"))
            if taken and not stale:
                stats["kept"] += 1
                continue        # 另一个副本真的在跑，别碰
            store = AgentTaskStore(row["tenant_id"], row["username"])
            has_ckpt = await asyncio.to_thread(store.has_checkpoint, tid)
            status = await asyncio.to_thread(
                _mark_stranded_row, tid, has_ckpt)
            stats["paused" if status == "paused" else "failed"] += 1
            logger.warning(
                f"[agent] 启动对账：任务 {tid}（{row['tenant_id']}/{row['username']}）"
                f"没有活着的执行体（租约{'在' if taken else '空'}、"
                f"心跳{'新鲜' if not stale else '陈旧'}）⇒ 已收敛为 {status}")
        except Exception as e:  # noqa: BLE001 —— 单条失败不影响其余
            logger.warning(f"[agent] 启动对账处理任务 {tid} 失败：{e}")
    if stats["checked"]:
        logger.info(
            f"[agent] 启动对账完成：扫描 {stats['checked']} 条残留 running，"
            f"收敛为 paused {stats['paused']} / failed {stats['failed']}，"
            f"保留（有活执行体）{stats['kept']}")
    return stats


def _mark_stranded_row(task_id: str, has_checkpoint: bool) -> str:
    """`mark_stranded` 的模块级包装 —— 只为让 `asyncio.to_thread` 能直接调它
    （`to_thread` 传关键字参数也可以，但包一层让上面那段读起来是同步的）。"""
    from .task_store import mark_stranded

    return mark_stranded(task_id, has_checkpoint=has_checkpoint)


async def drain_agent_tasks(timeout: float = 30.0) -> int:
    """关机时等在跑的 agent 任务收尾（照抄 `crawl.runner.drain_inflight_runs`）。

    超时后**取消**剩下的；被取消的任务**不落终态**（见 `start_task` 的
    `except CancelledError`），留在 `running` 由下次启动的对账收敛。

    ⚠️ **不做断点**：给「关机」写快照是个更大的决定（要不要把半截工具调用也存下来），
    本批明确不做 —— 代价是关机时刻的任务恢复不了，如实记在这里。
    返回被强制取消的条数。
    """
    # 🔴 取 `_TASKS` 与 `_BACKGROUND` 的**并集**：恢复路径上有一个很窄的窗口
    # （`_resume` 的第一句 `to_thread(store.get, ...)` 跑完之前），那个 task
    # 已经在跑、但还没登记进 `_TASKS`（登记发生在 `_execute` 里）。
    # 只看 `_TASKS` 的话，正在这个窗口里关机就会漏排干一个真的在跑的任务 ——
    # 后果不是崩溃（下次启动的对账会收敛它），而是一条白写的残留行。
    # 同一个 task 可能同时出现在两处（`_execute` 登记进 `_TASKS` 之后、
    # `_BACKGROUND` 的 done 回调丢弃它之前），所以要去重 —— `asyncio.Task`
    # 的哈希就是**对象标识**（它没有自定义 `__eq__`），正是这里要的语义。
    pending = [t for t in dict.fromkeys((*_TASKS.values(), *_BACKGROUND)) if not t.done()]
    if not pending:
        return 0
    logger.info(f"[agent] 排干 {len(pending)} 个在跑的 agent 任务（最长 {timeout:.0f}s）")
    _done, still = await asyncio.wait(pending, timeout=timeout)
    for t in still:
        t.cancel()
    if still:
        logger.warning(f"[agent] {len(still)} 个 agent 任务超时被取消，"
                       f"状态留给下次启动的对账收敛")
    return len(still)
