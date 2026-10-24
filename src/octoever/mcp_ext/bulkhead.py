"""外部工具的**并发隔离**（bulkhead，D14 / 设计稿 §7.2）。

一条外部工具调用**同时占一条连接**。没有上限时，「同时有多少条在途」完全由
**用户点得多快**决定 —— 一次提问内部的工具调用是**串行**的（`agent/loop.py:410`
逐个 `await`），所以并发只来自「很多人同时问」。50 个人同时点就是 50 条连接打到
同一个第三方上，而**平台侧一个红灯都没有**：症状只是"最近又慢又贵"。

## 🔴 这不是限流（别与 §7.2 另一行并成一条）

| | 量纲 | 装置 |
|---|---|---|
| bulkhead（本模块） | **同时在途数** | 信号量 |
| 限流 | **单位时间的请求数** | 滑窗（本仓**有意不做**，与 HTTP 层 120/min 重复） |

打满并发 ≠ 打满 QPS：一次调用可能占着名额 30 秒而只发一个请求。

## 形状：按 running loop 懒建（照 `crawl/fetcher.py:192-205`）

键 = `(loop, 名字)`。**生产**单 uvicorn loop ⇒ 进程级；**测试**里每个
`TestClient`/`asyncio.run` 都拿新 loop ⇒ 各自计数，天然隔离（也避免
`asyncio.Semaphore` 跨 loop 复用那个 "attached to a different loop" 崩溃）。
⛔ 别改成裸模块 dict（`extraction/engine_budget.py` 那种）—— 那个形状在测试里会串。

## 🔴 上限是**每副本**的

信号量在进程内 ⇒ 配 `per_tenant=8` 部署 3 个副本 = 上游实际最多被打 24 条。
多副本下**不是失效**（不像熔断：A 的成功清不掉 B 的计数），是**限额被放大**。
⇒ 缓解办法是「配置值除以副本数」，不是「修实现」。已登记在
`docs/archive/agent-cockpit-stage2-risks.md` §0.3（扩容时必须逐个处理的那张表）。

## 三档判定与记账的关系

拿名额**失败** ⇒ `BulkheadFull`，且这一支**在 `loader._handler` 的记账区之外**
（与 :789 的 SSRF 拒绝同一口径）：**对方从未收到请求** ⇒ 不计熔断失败、不计调用配额。
只记一个**独立**指标（`mcp_ext_bulkhead_full_total`）—— 不记的话运维只能看到
"最近变慢了"，而真正的原因（有人被打满、请求压根没出去）在日志里一个字都没有。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from ..config import settings
from . import metrics

logger = logging.getLogger(__name__)

#: 全局那把信号量的键。🔴 用 NUL 前缀是为了与 `tenant_id` **绝不撞名** ——
#: 两者共用一张 `_sems`，而租户 id 来自 DB 主键（不可能含 NUL）。
_GLOBAL = "\x00__global__"

#: 🆕 STDIO 专属那把（2026-09-30）。同 `_GLOBAL` 的理由用 NUL 前缀。
#:
#: 🔴 为什么 stdio 要单独一把：全局那把 `mcp_ext_bulkhead_global=32` 是照
#: 「轻量 HTTP 调用」定的，而一次 stdio 调用 = **一整个解释器进程**（node 基线
#: ~100MB 常驻）。32 个并发 node ≈ 3GB，而 compose 给容器 1.5G ⇒ 不是"变慢"，
#: 是**整个应用被 OOM 杀掉**（连问答/采集/提取一起陪葬）。
#: 容量走 `mcp_ext_stdio_concurrency`（默认 4），**不**复用上面的 `_limits()` ——
#: 那是外部工具的三个旋钮，混进来会让"HTTP 排队超时"这类语义串味。
_STDIO = "\x00__stdio__"

#: 排队最多能分到的外层预算比例。见 `_limits()` 里那段"夹取"的注释。
_WAIT_BUDGET_RATIO = 0.8

#: `_limits()` 读配置失败时的回落（fail-open）。与 `config.py` 的默认值同值。
_DEFAULTS: tuple[int, int, float] = (32, 8, 5.0)

#: `_stdio_cap()` 读配置失败时的回落。⚠️ 这个方向与上面的 fail-open **相反**：
#: 这条上限存在的唯一理由是**别把容器撑爆**，读不到配置时"不限"等于把那条理由关掉。
_STDIO_DEFAULT_CAP = 4


class BulkheadFull(Exception):
    """拿不到并发名额 ⇒ 本平台**主动拒绝**，对方服务侧没有任何变化。

    🔴 **绝不能是 `TimeoutError` 子类**。两处会据此误标它：

    1. `mcp_ext/errors.py::is_transient` 把 `TimeoutError` 认作「暂时性故障」
       ⇒ 会**给外部服务记一次熔断失败**（攒够阈值就跳闸，而跳闸波及整个空间）。
    2. `agent/loop.py:413 except TimeoutError` 会把它渲染成「工具 X 执行超时」——
       而那句**就是模型读到的东西**，模型会据此判断"对方服务慢/挂了"，
       进而做出完全错误的下一步（去重试、去道歉、去换条路）。

    文案里**故意不含「超时」二字**：这两条判定都只能靠文本语义分不开的地方，
    我们至少让自己的文本一眼可辨。`tests/test_mcp_ext_bulkhead.py` 把这条钉住。
    """

    def __init__(self, scope: str, cap: int) -> None:
        self.scope = scope
        self.cap = cap
        where = "本空间" if scope == "tenant" else "全平台"
        # 措辞按 scope 换一个"主体"：stdio 那一把卡的**不是对方服务**，是**本机的
        # 子进程数** —— 说"外部工具并发已满"会把人引去查第三方（方向完全错）。
        # ⚠️ 两个非 stdio 分支拼出来的句子与从前**逐字相同**（有用例钉 `并发已满`）。
        kind = "本地子进程" if scope == "stdio" else "外部工具"
        super().__init__(
            f"{kind}并发已满（{where}同时在途上限 {cap} 条），本次请求**未发出**。"
            "对方服务侧没有任何变化，不是对方故障；稍等片刻重试同一个工具通常就能成功，"
            "也可以先基于已有信息作答。"
        )


@dataclass(frozen=True)
class Slot:
    """一次调用占住的名额（按 acquire 的顺序）。

    🔴 还名额必须**传这个对象**（`release(slot)`），不要按名字去 `_sems` 里重查：
    配置改小上限时信号量会被**重建**，重查会还到新对象上 ⇒ 旧对象的名额永久泄漏
    而新对象被多还（`Semaphore.release` 会抛 `ValueError`）。
    """

    sems: tuple[asyncio.Semaphore, ...]


#: `(loop, 键) -> (信号量, 建它时的上限)`。存上限是为了让"改了配置"能生效（见 `_sem`）。
_sems: dict[tuple[asyncio.AbstractEventLoop, str], tuple[asyncio.Semaphore, int]] = {}


def _limits() -> tuple[int, int, float]:
    """现读三个旋钮 ⇒ `(全局上限, 每空间上限, 排队超时秒)`。

    ⚠️ **每次现读，不缓存**（同 `breaker._cfg()`）：测试要能 monkeypatch，
    且这三个值改完不该要重启进程。

    🔴 配置坏掉 ⇒ 回落默认值（fail-**open**）：外部工具是**附属**能力，
    配置抖动不该把它整块卸载掉。

    🔴 **排队超时夹在外层预算以内**：外层 `asyncio.wait_for(..., agent_tool_mcp_timeout)`
    包着整个 `_handler`（`agent/loop.py:408-410`），**排队也在里面**。配得比它大，
    先到点的必然是外层 ⇒ 用户看到的仍是「执行超时」，这个旋钮等于白配。
    留 20% 给拨号与调用本身（外层那点预算不是全给排队的）。
    """
    try:
        g = max(0, int(settings.mcp_ext_bulkhead_global))
        pt = max(0, int(settings.mcp_ext_bulkhead_per_tenant))
        w = max(0.0, float(settings.mcp_ext_bulkhead_wait_timeout))
    except Exception:  # noqa: BLE001 —— 配置坏掉不该让外部工具装配层炸
        return _DEFAULTS
    try:
        budget = float(settings.agent_tool_mcp_timeout)
    except Exception:  # noqa: BLE001
        budget = 0.0
    if budget > 0:
        w = min(w, budget * _WAIT_BUDGET_RATIO)
    return g, pt, w


def _stdio_cap() -> int:
    """stdio 专属那把的上限（每次现读，同 `_limits()`）。

    🔴 **读配置失败 ⇒ 回落 4，不是"不限"**：这条上限存在的唯一理由是别把容器撑爆，
    读不到配置就把它关掉，等于把唯一的保护交给一次配置抖动。
    """
    try:
        return max(0, int(settings.mcp_ext_stdio_concurrency))
    except Exception:  # noqa: BLE001
        return _STDIO_DEFAULT_CAP


def _sem(key: str, cap: int) -> asyncio.Semaphore | None:
    """取该键的信号量；`cap <= 0` 返回 None（= **不限**，与 `mcp_ext_quota_*` 同惯例）。

    ⚠️ 上限变了就**重建**（不是调整旧对象 —— 公开 API 改不了 `Semaphore` 的初值）。
    在途调用仍持有旧对象，而 `release(slot)` 还的是**它自己拿的那个对象** ⇒ 不会串。
    单 loop 内读改写之间**没有 await**，所以不需要锁（同 `crawl/preview_limits.py`）。
    """
    if cap <= 0:
        return None
    hit = _sems.get((asyncio.get_running_loop(), key))
    if hit is None or hit[1] != cap:
        hit = (asyncio.Semaphore(cap), cap)
        _sems[(asyncio.get_running_loop(), key)] = hit
    return hit[0]


def _give_back(sems) -> None:
    """归还名额。🔴 **绝不抛** —— 两个调用点都在 `finally` / `except` 里，
    抛出去会**替换掉正在传播的那个异常**（尤其是 `CancelledError`，暂停语义全靠它）。"""
    for s in reversed(list(sems)):
        try:
            s.release()
        except Exception as e:  # noqa: BLE001 —— 多还了（`Semaphore` 会抛 ValueError）
            logger.warning(f"[mcp_ext] bulkhead 归还名额失败（并发计数可能偏移，"
                           f"重启即恢复）: {e}")


async def _take(sem: asyncio.Semaphore, wait: float, scope: str, cap: int) -> None:
    """拿一把信号量，拿不到 ⇒ `BulkheadFull`。"""
    if wait <= 0:
        # 「不等待」= 有名额就拿、没有就立刻拒。
        # ⚠️ 不能写成 `wait_for(sem.acquire(), 0)`：超时 <= 0 时 `wait_for` 会**直接**
        #    抛 TimeoutError（协程还没跑起来），于是 `0` 变成"永远拒绝一切"。
        # 判空与 acquire 之间没有 await ⇒ 单 loop 内不会插队。
        if sem.locked():
            raise BulkheadFull(scope, cap)
        await sem.acquire()
        return
    # 🔴 **必须用 `asyncio.timeout()`，⛔ 绝不用 `asyncio.wait_for()`。** 实测踩过：
    # `wait_for` 有一个**吞掉外部取消**的分支（`.venv` 的 3.11.15
    # `asyncio/tasks.py:477-479`，在 :436 的 `wait_for` 体内）：
    #
    #     except exceptions.CancelledError:
    #         if fut.done():
    #             return fut.result()      # ← 内层已经成功时，外部的取消在这里被静默吃掉
    #
    # 取消恰好落在「内层 `acquire()` 刚成功、外层还没恢复」那一拍时（`wait_for` 的
    # 内层是 `ensure_future(...)`，即使名额空着也多一个调度回合 ⇒ 这一拍**够宽、会被撞上**），
    # `wait_for` 会正常返回把取消吞了 ⇒ 本函数**继续去拿第二把信号量**、取消迟到 `wait` 秒，
    # 而且已经拿到的那把在中途一直占着。阶段 2 的暂停正是 `tool_task.cancel()`，
    # 所以这不是理论问题。`tests/test_mcp_ext_bulkhead.py` 里那条取消用例就是撞出来的。
    #
    # `asyncio.timeout()` 靠 `uncancel() <= self._cancelling` 区分「**我自己**到点了」
    # 与「**别人**取消了我」，前者翻成 `TimeoutError`、后者原样穿透（三种情形实测过）。
    try:
        async with asyncio.timeout(wait):
            await sem.acquire()
    except TimeoutError as e:
        raise BulkheadFull(scope, cap) from e


async def acquire(tenant_id: str, *, stdio: bool = False) -> Slot:
    """占名额。🔴 拿不到就抛 `BulkheadFull`（**不是** `TimeoutError`）。

    `stdio=True` ⇒ **再**取第三把（`_STDIO`，容量 `mcp_ext_stdio_concurrency`）。
    容量为 0 时 `_sem` 返回 `None` ⇒ 跳过，所以"不限"照样能表达。
    ⚠️ 排序是 空间 → 全局 → stdio：**最紧的那把最后取、最先还**（`_give_back` 反向释放），
    于是"本机进程数"这个最稀缺的资源占得最短。

    🔴 **顺序 = 先空间、后全局**（反直觉，但反过来会坏）：全局优先的话，
    一个空间的 100 个排队者会**先霸占完全部全局名额**、再堵在自己的空间闸门上，
    别的空间就**干等** —— 全局上限于是不再是公平性装置。空间优先把"霸占量"
    钳在 `per_tenant` 以内（多出来的排在自己空间那把上，不占全局）。

    🔴 **必须在这里回滚已拿到的名额**：CPython 的 `Semaphore.acquire` 只保证
    「被取消的**那一次**不泄漏」（`.venv` 3.11 的 `asyncio/locks.py`：
    `except CancelledError: if not fut.cancelled(): self._value += 1; ...`），
    **已经拿到的它不管**。取消/暂停完全可能恰好落在"等全局那把"那一刻
    （阶段 2 的暂停就是 `tool_task.cancel()`）⇒ 不回滚的话，那个空间的名额
    **永久少一个**，直到进程重启，且日志里一个字都没有。
    """
    global_cap, tenant_cap, wait = _limits()
    # 不是 stdio 就是 0 ⇒ `_sem` 返回 None ⇒ 那一轮 `continue`。
    # ⚠️ 刻意**不**在循环里写条件：这个 for 的元组形状是几条变异锚定的对象，
    # 保持"纯字面量"最不容易在下一次改动时被顺手改坏。
    stdio_cap = _stdio_cap() if stdio else 0
    held: list[asyncio.Semaphore] = []
    try:
        for key, cap, scope in ((tenant_id, tenant_cap, "tenant"),
                                (_GLOBAL, global_cap, "global"),
                                (_STDIO, stdio_cap, "stdio")):
            sem = _sem(key, cap)
            if sem is None:      # 该档 0 = 不限
                continue
            await _take(sem, wait, scope, cap)
            held.append(sem)
    except BaseException as e:  # noqa: BLE001 —— 🔴 BaseException：`CancelledError` 也要回滚
        _give_back(held)
        if isinstance(e, BulkheadFull):
            # 被拒是一次**可观测事件**。⚠️ 只记这一个独立指标，**不碰 `record_call`**
            # （对方从未收到请求，按调用量口径记会凭空多出一堆"失败调用"）。
            metrics.record_bulkhead_full(tenant_id, e.scope)
        raise
    return Slot(tuple(held))


def release(slot: Slot) -> None:
    """归还 `acquire` 拿到的名额。🔴 绝不抛（调用点是 `_handler` 的 `finally` **第一句**）。"""
    _give_back(slot.sems)


def reset() -> None:
    """清空全部信号量。**给测试用**（进程内单例，用例之间必须隔离，同 `breaker.reset()`）。"""
    _sems.clear()
