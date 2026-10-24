"""挂起唤醒的**唯一收敛器**：把「在等某个外部事件」的 agent 任务推回 `running`。

## 🔴 为什么是「轮询落库行」，而不是爬虫跑完时回调

本批唯一的架构级决定，三条独立理由指向同一个答案（完整推导见
`docs/archive/agent-await-event-design.md` §1，这里只留索引）：

1. **`agent/` 不许 import `crawl.*`** —— AST 硬闸（`agent/__init__.py:8`，
   `runner.py:676-691` 连函数内懒导入都拦）。回调要写在 `crawl/runner.py` 里
   然后 import agent 那边的东西 ⇒ 直接撞红线。本仓既有解法是**注入**
   （`distributed_lock` / `lock_is_held` / `held`），注入只能传进来一个**查询函数**。
2. **进程内事件会静默漏掉三处终局**（崩溃残留接管 / stale 清扫 /
   `fail_continuous_run`）—— 那三处都在 `_execute_run` 的 `finally` **之外**，
   钩子方案在它们上面**永远不会唤醒**，而症状是「任务一直挂着」。
3. **多副本下进程内事件必坏**，且本仓对此有成文硬纪律
   （`agent/control.py:5-11`：「⛔ 绝不允许出现 `asyncio.Event` / 内存标志 /
   全局信号表之类的加速通道……失败形态是**静默的**」）。

⇒ 本模块的形状就是 `control.py` 那条纪律的镜像：**唯一载体是 DB 行，
唯一动作是 CAS**。多副本各跑一遍是安全的 —— 抢不到 CAS 的副本什么都不做。

## 🔴 `probe` / `role_of` / `lock` 三样都由组装根注入（`main.py`）

本模块对 crawl 与 auth **零依赖**：`probe` 是 `crawl.runs_store.get_run` 的只读封装，
`role_of` 读用户库拿**当下**的角色，`lock` 是 `crawl.locks.distributed_lock`。
⛔ 别在这里 `from ..crawl import ...` —— 那正是上面第 1 条要避免的东西。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from . import task_store
from .task_store import AWAIT_KIND_CRAWL_RUN, await_expired

logger = logging.getLogger(__name__)

#: 🔴 采集 run 的**终局**状态（`models/crawl.py:61` 那七个里的一部分）。
#:
#: 逐条理由见 `_crawl_outcome`：`error` 要额外看它有没有布防重试，而
#: `paused` / `running` **刻意不在这里**（前者爬虫可再续、后者是字面意思）。
_CRAWL_TERMINAL = frozenset({"success", "partial", "empty", "cancelled"})


def _crawl_outcome(row: dict | None) -> dict | None:
    """一条 `crawl_runs` 行 ⇒ 「能不能唤醒」；不能唤醒回 `None`。

    ## 🔴 逐条给理由（这张表就是本模块的判据本体）

    | `status` | 判定 | 理由 |
    |---|---|---|
    | `success` / `partial` / `empty` | 唤醒 | 三种收尾（`runner._resolve_status`）|
    | `error` **且** 已布防重试 | ⛔ **继续等** | `_apply_retry_schedule` 会再跑一轮 ⇒ 它不是终局 |
    | `error`（无重试） | 唤醒（**失败**）| 重试用尽 / 不可重试 ⇒ 这就是结局 |
    | `cancelled` | 唤醒（**被终止**）| 停机接管或用户终止 |
    | `paused` | ⛔ **继续等** | 爬虫的「任务暂停」**可再继续**（任务历史能点「继续」）⇒ 不是终局，由 deadline 兜底 |
    | `running` | ⛔ 继续等 | 字面意思 |
    | `continuous=1` 的父行 | ⛔ **永不唤醒** | 持续任务是永久累加行、**没有终局**（`rounds` 每轮 +1）⇒ 只能靠 deadline（防御性：`crawl_run` 工具打的是 manual 端点，恒 `continuous=0`）|
    | 行不存在（`probe` 回 `None`）| ⛔ 继续等 + **记 warning** | id 自增不删 ⇒ 正常不会发生；真发生了只能是库被人工改过，由 deadline 兜底 |

    ⚠️ **顺序**：`continuous` 与 `next_retry_at` 两条都在读 `status` **之前**判 ——
    它们是**比 status 更强的条件**（一条 `error` + 已布防重试的行，只看 status 会
    当场唤醒，而它几分钟后会自己再跑一轮 ⇒ 模型基于一份**马上要过期的**结果做分析）。
    """
    if row is None:
        return None
    if int(row.get("continuous") or 0):
        # 持续任务的父行永远没有终局。⚠️ 这条**不可省**：真遇到时它不是「等一会儿
        # 就好」，而是「等一辈子都不会醒」—— 只能让 deadline 把它捞出来。
        return None
    if row.get("next_retry_at"):
        # 🔴 **判真假，⛔ 不判 `is not None`**：注入进来的那份行是
        # `crawl/runs_store.py::_row_to_dict` 造的，它把没布防重试的行写成 **`""`**
        # （`str(r.next_retry_at) if r.next_retry_at else ""`）—— 判 `is not None`
        # 会让**每一条 error 都永远不唤醒**（表现 = 任务挂着直到 deadline），
        # 而那正是本模块最容易写错、又最难在用例里发现的一处（`""` 与 `None`
        # 在真实探测器上都长得像「有空值」）。
        return None
    status = str(row.get("status") or "")
    if status not in _CRAWL_TERMINAL and status != "error":
        return None
    detail = {
        "source_name": str(row.get("source_name") or ""),
        "fetched": int(row.get("fetched") or 0),
        "produced": int(row.get("produced") or 0),
        "error": str(row.get("error") or ""),
        "target_table": str(row.get("target_table") or ""),
        "status": status,
    }
    return {"kind": AWAIT_KIND_CRAWL_RUN, "ref": str(row.get("id") or ""),
            "outcome": status, "reason": "", "detail": detail}


async def decide_outcome(row: dict, probe: Callable[[str, str], dict | None]) -> dict | None:
    """这条等待中的任务**现在能不能醒**。能 ⇒ 回一份待注入的结果；不能 ⇒ `None`。

    🔴 **超期是兜底，不是正常出口**：它唤醒任务但**不许假装知道结果**
    （`outcome="unknown"`，见 `loop._note_awaited` 的那张表）—— 这是
    `interrupted_unknown` 那条既有纪律的同一条：不可知的事就说不可知。

    ⚠️ `probe` 抛异常按「查不到」处理（记 warning + 继续等）：一条库抖动不该把
    任务当场叫醒、并告诉模型一个它其实不知道的「状态未知」。
    """
    kind = str(row.get("await_kind") or "")
    ref = str(row.get("await_ref") or "")
    try:
        probed = await asyncio.to_thread(probe, str(row.get("tenant_id") or ""), ref)
    except Exception as e:  # noqa: BLE001 —— 见 docstring
        logger.warning(f"[agent] 查询等待中的事件失败（任务 {row.get('id')}，"
                       f"{kind}:{ref}）：{e}")
        probed = None

    if kind == AWAIT_KIND_CRAWL_RUN:
        outcome = _crawl_outcome(probed if isinstance(probed, dict) else None)
        if outcome is not None:
            return outcome
        if probed is None and not await_expired(row.get("await_deadline")):
            # 查不到 ≠ 结束了。⚠️ 只有**超期**才把「查不到」升级成「状态未知」。
            logger.warning(f"[agent] 等待中的采集 run 查不到（任务 {row.get('id')}，"
                           f"run_id={ref}）—— 继续等，由 deadline 兜底")
    elif kind:
        # 未知的事件种类（将来新增了 kind 却忘了在这里加分支）。
        # 🔴 **绝不猜**：不唤醒、只记一条，等 deadline。
        logger.warning(f"[agent] 未知的等待事件种类 {kind!r}（任务 {row.get('id')}）")

    if await_expired(row.get("await_deadline")):
        return {"kind": kind, "ref": ref, "outcome": "unknown",
                "reason": "deadline", "detail": {}}
    return None


async def _ctx(tenant_id: str, username: str, role_of: Callable[[str, str], str]):
    """唤醒用的 `ToolCtx` —— **只填认证事实三项**，业务口径由快照合并。

    🔴 **`role` 必须现查**（`role_of` 注入），⛔ 不许用快照里那一份：
    `ctx_from_snapshot` / `_resume_job` 两处 docstring 都写着「认证事实一律来自
    **本次**请求，从快照里恢复身份等于让一条旧快照带着旧权限复活」。
    这条唤醒没有 HTTP 请求可依，所以「当下」= **现在去用户库里读一次**
    （与中间件 `request.scope["role"] = user.role` 的「活值」口径同源）。
    """
    from .registry import ToolCtx

    try:
        # ⚠️ **`to_thread` 不是洁癖**：`role_of` 由组装根注入，实现是**同步的库读**
        # （`auth/user_store.py::UserStore.get`）。直接在协程里调 = 在事件循环上做
        # 阻塞 I/O，而这条扫描**每条等待中的任务都要查一次**；探测那一路
        # （`decide_outcome`）已经这么做了，两边保持同一个口径。
        role = str(await asyncio.to_thread(role_of, tenant_id, username) or "")
    except Exception as e:  # noqa: BLE001 —— 查不到角色不该让任务永远醒不过来
        logger.warning(f"[agent] 唤醒时查角色失败（{tenant_id}/{username}）：{e}")
        role = ""
    # 🔴 查不到 ⇒ `viewer`（**最小权限**），不是「编一个更高的」也不是「不唤醒」：
    # 这一段只影响唤醒后**剩下几轮**里的工具权限，fail-closed 的方向是降权。
    return ToolCtx(tenant_id=tenant_id, username=username, role=role or "viewer")


async def _job_for(row: dict, row_full: dict, role_of: Callable[[str, str], str]):
    """给一条等待中的任务组装恢复用的 `Job`（`runner.Job`）。

    🔴 **问题与线程 id 从 `store.get(task_id)` 现读**（`row_full`），⛔ **不扩宽**
    `awaited_tasks()` 的投影：那个扫描是**跨租户**的（见它的 docstring），
    把用户的问题原文捞进一个跨租户的列表里，是为省一次查询而放大的暴露面。
    这里这两项是**按 (租户, 用户) 收窄的单行读**，与 `get` 完全同一条读面。
    """
    from . import runner
    from .conversation_store import AgentConversationStore

    tenant_id = str(row.get("tenant_id") or "")
    username = str(row.get("username") or "")
    return runner.Job(
        store=task_store.AgentTaskStore(tenant_id, username),
        conversation_id=str(row_full.get("conversation_id") or ""),
        # ⚠️ 用**行里**的问题原文（同 `_resume_job`）：恢复不是一次新提问，
        # 而快照链（再挂起时会重新落盘）必须保持逐字一致。
        question=str(row_full.get("question") or ""),
        ctx=await _ctx(tenant_id, username, role_of),
        conv_store=AgentConversationStore(tenant_id, username),
    )


async def sweep_awaited(*, probe: Callable[[str, str], dict | None],
                        role_of: Callable[[str, str], str],
                        lock: Callable[..., object] | None = None,
                        wake: Callable[..., Awaitable[str]] | None = None) -> int:
    """扫一遍等待中的任务，把该醒的唤醒。返回**本轮真正唤醒的条数**。

    ## 🔴 幂等靠 CAS，不靠「只有一个副本在跑」

    多副本各跑一遍是**设计允许**的：`claim_awaited` 的 `rowcount==1` 是唯一裁判
    （与 `claim_resume` / `claim_after_decision` 同一个形状）。所以本函数**不需要**
    分布式锁 —— 加一把锁反而会引入「锁没拿到就不唤醒」的静默漏醒。

    Args:
        probe: `(tenant_id, ref) -> dict | None`，由组装根注入（见模块 docstring）。
        role_of: `(tenant_id, username) -> role`，同上。
        lock: 唤醒执行体时要抢的那把租约工厂（`(名, timeout) -> 异步上下文管理器`）。
            默认取组装根注入的那把；两边都没有 ⇒ **抛**（⛔ 不静默降级成不唤醒，
            那会让「一条都不醒」看起来跟「本来就没有等待中的任务」一模一样）。
        wake: 实际起执行体的那个入口，默认 `runner.begin_awaited`。
            ⚠️ 可注入**只为了用例**：真路径上它必须是同一把 CAS 的同一段主体。

    ⚠️ 单条任务上的任何异常**只影响那一条**（记 warning 继续下一条）：
    一条坏行不该让排在它后面的所有任务都永远醒不过来。
    """
    from . import runner

    lock_fn = lock if lock is not None else _lock
    if lock_fn is None:
        raise RuntimeError("agent awaiter 的租约未注入（main.py 应调 awaiter.set_lock）")

    rows = await asyncio.to_thread(task_store.awaited_tasks)
    if not rows:
        return 0
    wake_fn = wake or runner.begin_awaited
    woken = 0
    for row in rows:
        task_id = str(row.get("id") or "")
        try:
            outcome = await decide_outcome(row, probe)
            if outcome is None:
                continue
            store = task_store.AgentTaskStore(str(row.get("tenant_id") or ""),
                                             str(row.get("username") or ""))
            row_full = await asyncio.to_thread(store.get, task_id)
            if row_full is None:
                # 扫描与重读之间行被删了 / 作用域对不上了。⚠️ 不抛、下一条。
                logger.warning(f"[agent] 唤醒时读不到任务行 {task_id}，跳过")
                continue
            job = await _job_for(row, row_full, role_of)
            # ⚠️ `emit=lambda _e: None`：唤醒这条路**没有 SSE 流**（发起它的不是
            # 任何 HTTP 请求）。答案由 `finish(answer=…)` 落库，前端靠「任务翻终态
            # ⇒ 重新拉一次」拿到它 —— 与 `_resume_job` 的取舍逐字相同。
            res = await wake_fn(job, task_id, lambda _e: None,
                                outcome=outcome, lock=lock_fn)
            if res == "started":
                woken += 1
                logger.info(f"[agent] 唤醒等待中的任务 {task_id}"
                            f"（{outcome['kind']}:{outcome['ref']} ⇒ {outcome['outcome']}）")
            else:
                # 抢不到 CAS 是**正常**的（另一个副本先醒了它，或者用户在这中间
                # 点了「跳过等待，继续」/「终止」）。记 debug 就够，⛔ 别记 warning。
                logger.debug(f"[agent] 任务 {task_id} 未能唤醒：{res}")
        except Exception as e:  # noqa: BLE001 —— 见 docstring：只影响这一条
            logger.warning(f"[agent] 唤醒任务 {task_id} 时出错：{e}")
    return woken


# ═══════════════════════════════════════════════════════════
#  组装根注入（`main.py`）
# ═══════════════════════════════════════════════════════════

#: `(租户, ref) -> 那一行的只读 dict | None`
_probe: Callable[[str, str], dict | None] = lambda _t, _r: None
#: `(租户, 用户名) -> 角色`（**现查**，见 `_ctx`）
_role_of: Callable[[str, str], str] = lambda _t, _u: ""
#: `(租约名, timeout) -> 异步上下文管理器`
_lock: Callable[..., object] | None = None


def configure(*, probe: Callable[[str, str], dict | None] | None = None,
              role_of: Callable[[str, str], str] | None = None,
              lock: Callable[..., object] | None = None) -> None:
    """组装根注入三个协作者。每项都可单独缺省（用例只换其中一项）。

    ⚠️ **三个都可以不注入**，而后果刻意是**什么都不唤醒**（probe 默认恒 `None`）
    或**当场抛**（lock）—— 前者是「平台还没接上采集」，后者是「接错了」，
    两者必须表现不同（见 `sweep_awaited` 的 `lock` 那条）。
    """
    global _probe, _role_of, _lock
    if probe is not None:
        _probe = probe
    if role_of is not None:
        _role_of = role_of
    if lock is not None:
        _lock = lock


async def awaiter_loop(interval: float | None = None) -> None:
    """常驻循环：每 `agent_awaiter_poll_s` 秒扫一遍。**永不退出**（除非被取消）。

    ⚠️ **与执行体里那个 500ms 的轮询刻意不同量级**：那个读的是**自己那一行**
    （便宜、要快），这个是**跨任务扫表**且等待本身是分钟级的。取 15s 的理由与
    `agent_task_heartbeat_s` 同源 —— 快一倍只是多扫一倍的空表。

    ⚠️ 循环**先睡后扫**：进程刚起来时 `reconcile_on_startup` 正在收敛残留行，
    此刻立刻扫一遍只会与它对同一批行抢 CAS（抢到了也无害，纯属白做）。
    """
    from ..config import settings

    period = float(interval if interval is not None else settings.agent_awaiter_poll_s)
    period = max(1.0, period)
    while True:
        await asyncio.sleep(period)
        try:
            n = await sweep_awaited(probe=_probe, role_of=_role_of, lock=_lock)
            if n:
                logger.info(f"[agent] 唤醒 {n} 条等待中的任务")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 —— 常驻循环抛出去就是一条没人看的 traceback
            logger.warning(f"[agent] 唤醒巡检出错：{e}")
