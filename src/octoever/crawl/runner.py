"""爬虫运行启动器 —— 手动「立即抓取」与定时调度共用的运行入口。

一次运行 = crawl_runs 任务行（持久化）+ run_crawl + 漂移评估 + 落库/版本快照 + 完成回写。
task_id = crawl_runs.id，让「任务记录 → 版本快照 → 落库表」血缘可追踪。

_run_state 原在 routes.py（进程内存态，GET /sources 的 run_state 展示），迁至此以便
调度器与路由共用同一并发守卫（运行中 → 不重复启动）。

run 级租约（2026-09-06）：per-source 分布式锁从「仅建行临界区持有」改为「整轮执行持有」
（launch 获取、_execute_run finally 释放）。进程崩溃 → GET_LOCK 随连接自动释放 → 重启后
首个 launch 拿到锁即知无活持有者，running 残留可直接接管（不再等 crawl_stale_run_hours 超窗）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time

from ..config import settings
from ..utils.tracing import trace_context
from . import metrics
from .engine import resolve_fetch_limit
from .locks import distributed_lock

logger = logging.getLogger(__name__)

# 引擎/记录层 emit 级别的落日志映射：SUCCESS 归 INFO、WARN/WARNING 归 WARNING（不塌缩成 INFO）
_EMIT_LOG_LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "SUCCESS": logging.INFO,
                    "WARN": logging.WARNING, "WARNING": logging.WARNING, "ERROR": logging.ERROR}

# 运行状态（进程内）：source_id -> {running, started_at, finished_at, fetched, produced, error, run_id}
_run_state: dict[str, dict] = {}
_run_state_lock = asyncio.Lock()

# 手动收手信号：run_id -> asyncio.Event（POST /crawl/tasks/{run_id}/stop|pause 置位，
# run_crawl 边界检查后抛出 CrawlCancelled → _execute_run 按**意图**回写终局状态：
# 在 _pause_intent 里 → status=paused（任务暂停，可「继续」）；否则 status=cancelled（手动终止）。
# 两者共用同一套收手机制（页边界检查 + _persist_partial 把已抓部分落库），只差终局状态。）
_cancel_by_run_id: dict[int, asyncio.Event] = {}
# 任务暂停意图（与 cancelled 区分）；**只由 request_signal 在 _cancel_lock 内写入**
_pause_intent: set[int] = set()
# 🆕 关机意图；**只由 _signal_shutdown_stops 在 _cancel_lock 内写入**。
#
# 🔴 为什么需要它：停机排干现在**也走 `request_signal(…, "stop")`**（那条已验的协作式
# 收手），于是收手分支再也分不出「用户点的终止」和「关机」—— 两者 status 都是
# `cancelled`，但 error 文案不同，而「谁停的」是要如实写进任务行的事实
# （写成「已手动终止」＝替一个没按过按钮的人作证）。形状与 `_pause_intent` 相同，
# 清理点也相同（`_execute_run` 的 finally，同一个临界区）。
_shutdown_intent: set[int] = set()
_cancel_lock = asyncio.Lock()

# 优雅停机：当前在跑任务集合（launch_run create_task 后入集，done_callback 出集）。
# shutdown 时 drain_inflight_runs **先发协作式终止信号**（保住已抓部分），超时仍未
# 收手的才硬取消；硬取消落到 _execute_run 的 asyncio.CancelledError 分支 —— 那是
# **唯一一条不保留已抓部分的**（`run_crawl` 把 items 挂在异常上，而 CancelledError
# 是 BaseException ⇒ 两个 except 都捕不到），回写失败由 stale 清扫兜底。
_INFLIGHT: set[asyncio.Task] = set()


class _RunLease:
    """per-source 运行租约：launch 持有、_execute_run finally 释放；进程崩溃连接断开自动释放。

    手动驱动 distributed_lock 的 async CM（launch 获取、后台任务跨协程收尾释放），
    release() 幂等 —— launch 早退异常路径与任务 finally 都会各调一次，仅首个生效。

    MySQL：GET_LOCK 随独立 NullPool 连接存活；进程死 → 连接关 → 锁自动释放（崩溃恢复前提）。
    SQLite/非 MySQL：进程内 threading.Lock，单进程语义（进程内 _run_state 仍是第一守卫）。
    """

    def __init__(self, name: str, timeout: float = 5.0):
        self._cm = distributed_lock(name, timeout)
        self._held = False
        self._released = False

    async def acquire(self) -> bool:
        if self._released:
            return False
        self._held = await self._cm.__aenter__()
        return self._held

    async def release(self) -> None:
        if self._released or not self._held:
            return
        self._released = True
        try:
            await self._cm.__aexit__(None, None, None)
        except Exception as e:
            # 释放失败不致命：GET_LOCK 随连接关闭兜底释放（D7 语义）
            logger.warning("⚠️ 运行租约释放异常（连接关闭兜底释放）: %s", e)


def get_run_state(source_id: str) -> dict:
    """供路由 enrich GET /sources 的 run_state 字段（不在运行时则空 dict）。"""
    return _run_state.get(source_id, {})


def get_run_progress(run_id: int) -> dict | None:
    """运行中任务行的实时进度（fetched / produced / detail_total / detail_started）。

    引擎 on_progress 每抓一页节流同步进 _run_state（runner 进程内），DB 的 fetched/produced
    只在收尾 finish_run 回写 —— 路由对 running 行用它做 live 覆盖。非 running / 未知 → None。

    🆕 `detail_total` / `detail_started`（2026-09-28）：详情阶段的分母与已投递数，**只有**
    详情阶段有值（`detail_total == 0` ⟺ 还在枚举/准备，还没有分母）。智能调度那条「等待采集
    完成」的百分比进度条就吃这一对 —— 它读的是**本进程**的实况，所以：① 非 running / 采集
    已收尾 / 这条 run 由**另一个副本**执行 ⇒ `None`，界面如实退回不定条（⛔ 别回落成 0%）。
    """
    for st in _run_state.values():
        if st.get("run_id") == run_id and st.get("running"):
            return {"fetched": int(st.get("fetched") or 0),
                    "produced": int(st.get("produced") or 0),
                    "detail_total": int(st.get("detail_total") or 0),
                    "detail_started": int(st.get("detail_started") or 0)}
    return None


async def _push_run_progress(source_id: str, p: dict) -> None:
    """引擎 `on_progress` 的落点：把实况写进进程内 `_run_state`。

    🔴 **与 `get_run_progress` 是一对，摆在紧邻处**（键名必须成对 —— 2026-09-28 加
    `detail_*` 时这条链上本来没有任何用例，「写点漏了一个键」当时是全绿的）。
    ⚠️ 同一 task 内单线程执行，无需额外加锁。
    ⚠️ **两个 `detail_*` 键原样透传 `0`**：`0` 在这里是**有意义的值**（= 还没进详情阶段
    ⇒ 还没有分母），⛔ 别写成 `or None`、也别改成「非零才写这一键」—— 那会让「枚举期」
    与「拿不到实况」在界面上同形，而它们该说的话不同（详见 `get_run_progress` 的 docstring）。
    """
    cur = _run_state.get(source_id)
    if cur and cur.get("running"):
        cur["fetched"] = int(p.get("fetched") or 0)
        cur["produced"] = int(p.get("produced") or 0)
        cur["detail_total"] = int(p.get("detail_total") or 0)
        cur["detail_started"] = int(p.get("detail_started") or 0)


def is_running(source_id: str) -> bool:
    cur = _run_state.get(source_id)
    return bool(cur and cur.get("running"))


def get_cancel_event(run_id: int) -> asyncio.Event | None:
    """返回 run_id 对应的收手信号（任务不在运行中/未知 → None）。**只读**访问器。"""
    return _cancel_by_run_id.get(run_id)


async def request_signal(run_id: int, kind: str) -> bool:
    """向运行中的任务发出收手信号：kind = "stop"（终止）| "pause"（任务暂停）。

    返回 False = 本进程没有该 run 的信号（未在运行 / 由其它实例执行）。

    **本函数是 `_pause_intent` 与 `_cancel_by_run_id` 的唯一写者**：两者必须在同一临界区内
    一起改。否则 pause 落在 `_execute_run` finally 清理之后，会往 `_pause_intent` 里塞一个
    永不被移除的 run_id（run_id 不复用 → 单调泄漏）。
    """
    async with _cancel_lock:
        evt = _cancel_by_run_id.get(run_id)
        if evt is None:
            return False
        if kind == "pause":
            _pause_intent.add(run_id)
        evt.set()
        return True


def get_running_run_ids() -> set[int]:
    """本进程正跑的任务 run_id 集合（调度器 stale 清扫排除长抓取，防误杀）。"""
    return {int(st["run_id"]) for st in _run_state.values()
            if st.get("running") and st.get("run_id")}


def _running_count() -> int:
    """当前正在运行的采集源数（进程内），供 crawl_running_sources Gauge。"""
    return sum(1 for st in _run_state.values() if st.get("running"))


async def launch_run(source: dict, tenant_id: str, *, trigger: str, fetch_limit: int | None = None,
                     initial_retry_count: int = 0, continuous: bool = False,
                     reuse_run_id: int | None = None) -> dict:
    """创建任务行 + 置运行态 + 后台执行。已在运行 → 抛 RuntimeError（路由转 409）。

    手动端点与调度器共用；source 必须是 approved + enabled（调用方负责校验）。
    当日配额已用尽 → 抛 QuotaExceeded（RuntimeError 子类）：手动端点转 429，调度器跳过。

    `continuous`（真·单行持续任务，2026-09-05）：有定时的源，调度/重试轮次 find-or-reuse
    一条 `continuous=1` 常驻父行（start_continuous_round），不再逐轮 start_run 新行；
    manual / 历史分支 continuous=False 走原路径。`reuse_run_id` 仅日志断言用（重试复用父行）。
    配额 reserve 在 continuous 下写进**轮次账本行** fetched 占坑，不污染父行累计。

    run 级租约单飞（2026-09-06 起）：per-source 锁（crawl:run:{tenant}:{sid}）launch 获取、
    整轮执行持有、_execute_run finally 释放（_RunLease）。进程崩溃 → GET_LOCK 连接断开自动释放 →
    重启后首个 launch 拿到锁即知无活持有者，DB 里 running 残留行**直接接管**（不再等
    `crawl_stale_run_hours` 超窗，崩溃恢复改下一个 due tick）；活实例持锁则抢锁失败 → 409。
    `initial_retry_count`：重试链继承的已累计尝试数（调度重试阶段传入），使 max_retries 全局有效。
    """
    from .quota import QuotaExceeded, budget
    from .runs_store import (fail_continuous_run, find_active_run, finish_run,
                             finish_continuous_round, start_continuous_round, start_run)
    from ..utils.tenant_features import is_enabled

    # 🔴 能力闸门（商业分层）：模块未开通 ⇒ 拒绝启动**新**工作。
    # 放在抢配额锁**之前**：被拦时不烧配额、不抢锁、不建任务行。
    # `trigger="schedule_retry"` 放行 —— 失败重试是「已进入系统的工作」的续跑，不是新工作（决策 D2）。
    #
    # 必须抛 RuntimeError，**不要新造异常类型**：调用方对它已有既定待遇 ——
    #   调度器（scheduler.py:133）→ due_skipped += 1 + warning，**不建失败 run、不发告警**；
    #   手动路由（routes.py:913-916）→ HTTP 409。
    # 自造异常会掉进 scheduler.py:136 的 `except Exception` → 每分钟每源一条 ERROR，
    # 日志里看着像故障、实际是正常行为，运维会被误导。
    #
    # ⚠️ 反向耦合：scheduler.py:202 的 `except RuntimeError` 会 reschedule_retry(+5min)。
    # 所以 `schedule_retry` 若哪天被误拦，不是静默丢弃，而是**每 5 分钟无限重排**（不报错、不告警）。
    if trigger != "schedule_retry" and not is_enabled(tenant_id, "crawl"):
        raise RuntimeError("模块未开通：爬虫采集")

    # 配额原子预留（B7）：租户级分布式锁内串行化「查余额 → 建行预留」，两个源并发启动
    # 不能同时过检（原实现先查余额、落账在 finish_run，跨源并发各读到同一余额 → 超配额）。
    # 锁覆盖到 start_run 写入预留为止（微秒级，不含抓取）；finish_run 按真实 fetched 回写
    # 覆盖预留、差额释放。抢锁失败（锁服务抖动/高并发瞬间）→ 回退不预留旧口径，仅靠
    # fetch_budget 兜底限流（预留是防双花的主动防线，罕见降级可接受）。
    async with distributed_lock(f"crawl:quota:{tenant_id}", timeout=5) as quota_ok:
        # 配额预算先于建任务行：剩余 ≤ 0 → 拒绝启动（不产生任务行，避免「占坑 0 抓取」）
        budget_remaining = budget(tenant_id)
        if budget_remaining is not None and budget_remaining <= 0:
            metrics.quota_denied(tenant_id)
            raise QuotaExceeded(f"每日抓取配额已用尽（{budget_remaining} 页剩余），请明日再试或调整配额")
        reserve = budget_remaining if quota_ok else None  # 预留=当日剩余预算；未获锁不预留

        # 反爬暂停冷却期：源级 paused **或** 所属站点级 paused（B 轮双轨闸）且未到期 →
        # SourcePaused（RuntimeError 子类，路由统一转 409）。定时/手动「立即抓取」全拦；
        # preview 不经过此（试抓探测性，误伤源）。
        from .access import assert_run_active
        assert_run_active(source, tenant_id)

        sid = source["id"]
        cancel_event = asyncio.Event()
        # 单轮抓取条数：显式 override > 源级 fetch_limit（表单逐源可设）> 全局默认；钳到配置上限
        limit = resolve_fetch_limit(source, fetch_limit)
        # 同进程守卫快检：本进程正在跑该源 → 立即 409（不走租约 5s 抢锁失败的慢路径）
        cur = _run_state.get(sid)
        if cur and cur.get("running"):
            raise RuntimeError("该采集源正在抓取中，请稍候")
        lease: _RunLease | None = None
        try:
            # run 级租约：launch 获取、_execute_run finally 释放（整轮持有）。进程崩溃 →
            # GET_LOCK 连接断开自动释放 → 重启后首个 launch 拿锁即知无活持有者 → 残留可直接接管；
            # 活实例持锁 → 5s 抢锁失败 → 409（同源单飞，比 age 启发更强）。
            lease = _RunLease(f"crawl:run:{tenant_id}:{sid}", timeout=5)
            if not await lease.acquire():
                # 未获锁 = 活实例正在跑同源，或锁服务异常（D7 起 fail-closed）→ 无法保证单飞，拒绝
                raise RuntimeError("该采集源正在抓取中（或分布式锁暂不可用），请稍候")
            async with _run_state_lock:
                cur = _run_state.get(sid)
                if cur and cur.get("running"):
                    raise RuntimeError("该采集源正在抓取中，请稍候")
                # 跨进程单飞（DB 侧）：持锁成功 ⟹ 无活持有者 ⟹ running 残留行必属崩溃进程 → 直接接管
                existing = find_active_run(tenant_id, sid)
                if existing:
                    if existing.get("continuous"):
                        fail_continuous_run(existing["id"], "运行被接管：前持有进程已退出（崩溃残留）")
                    else:
                        finish_run(existing["id"], status="error", fetched=0, produced=0,
                                   error="运行被接管：前持有进程已退出（崩溃残留）")
                    logger.info("[爬取运行][%s] 接管崩溃残留 running 行: run_id=%s", sid, existing["id"])
                if continuous:
                    started = start_continuous_round(
                        tenant_id, sid, source.get("name", ""), trigger=trigger,
                        reserve_fetched=reserve)
                    run_id = int(started["run_id"])
                    round_id = int(started["round_id"])
                    if reuse_run_id and run_id != int(reuse_run_id):
                        logger.warning("[爬取运行][%s] 持续任务父行漂移（期望 %s 实得 %s），以 DB 为准",
                                       sid, reuse_run_id, run_id)
                else:
                    run_id = start_run(tenant_id, sid, source.get("name", ""), trigger,
                                       retry_count=initial_retry_count, reserve_fetched=reserve)
                    round_id = None
                _run_state[sid] = {
                    "running": True,
                    "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "finished_at": "",
                    "fetched": 0,
                    "produced": 0,
                    "error": "",
                    "run_id": run_id,
                }
                metrics.set_running(tenant_id, _running_count())
                async with _cancel_lock:
                    _cancel_by_run_id[run_id] = cancel_event
            task = asyncio.create_task(_execute_run(source, tenant_id, run_id, limit, cancel_event,
                                                    budget_remaining, trigger=trigger,
                                                    continuous=continuous, round_id=round_id,
                                                    lease=lease))
        except BaseException:
            # 早退（acquire 失败 / 建行前异常 / create_task 失败）：任务未生成，只有这里释放租约；
            # release() 幂等，正常路径由 _execute_run finally 释放
            if lease is not None:
                await lease.release()
            raise
    # 登记在跑任务：优雅停机排干 + 完成即出集（done_callback 收到 task 参数，set.discard 直接吞）
    _INFLIGHT.add(task)
    task.add_done_callback(_INFLIGHT.discard)
    return {"run_id": run_id, "trigger": trigger, "fetch_limit": limit}


async def _signal_shutdown_stops() -> int:
    """给本进程在跑的每个采集发一次**协作式终止**信号，返回真的发出去了几个。

    ## 🔴 为什么不能直接 `cancel()`（2026-09-28 改）

    `cancel()` 落到的 `except asyncio.CancelledError` 分支是**唯一一条不保留已抓部分**
    的（原因见 `_INFLIGHT` 上方那段）。**实测代价**：2026-09-28 一次重启让一轮
    74 页的采集无痕消失 —— 任务行只剩一句「服务关闭（优雅停机排干超时）」、
    `crawled_versions` 零行，于是「看看已抓到的部分」这件事**物理上做不到**
    （不是找不到，是当时就没存）。

    `request_signal(…, "stop")` 正是「终止」按钮走的那条**已验的**路：引擎在页边界
    收手 → `CrawlCancelled` → `_persist_partial` + 快照。⛔ **不复用 `"pause"`**：
    那会把终局状态从 `cancelled` 改成 `paused`，而 `paused` **不在**
    `agent/awaiter.py::_CRAWL_TERMINAL` 里 ⇒ 一条正等着这个 run 的智能调度任务
    会在重启后继续干等（默认 15 分钟）才醒。**关机不是「可继续」，是「被打断了」。**

    ⚠️ 只登记**真的发出去**的那些：`request_signal` 返回 False = 本进程没有这个 run
    的信号（`_run_state` 与 `_cancel_by_run_id` 之间有一瞬的窗口，见 `launch_run`）。
    不判返回值的话，收手分支会替一条**根本没收到信号**的 run 写关机文案 ——
    那正是本函数要避免的「替别人作证」。
    """
    sent = 0
    for run_id in get_running_run_ids():
        if not await request_signal(run_id, "stop"):
            continue
        async with _cancel_lock:
            _shutdown_intent.add(run_id)
        sent += 1
    if sent:
        logger.info("[爬取运行] 优雅停机：已向 %d 个在跑任务发出协作式终止信号"
                    "（已抓部分会落库 ＋ 记快照；超时仍未收手的才硬取消）", sent)
    return sent


async def drain_inflight_runs(timeout: float = 30) -> int:
    """优雅停机排干在跑抓取任务：等待 _INFLIGHT 全部完成，最长 timeout 秒。

    ## 🆕 先发协作式终止信号，超时才硬取消（2026-09-28）

    顺序**不能反**：先 `_signal_shutdown_stops()` 再等那 30 秒。旧实现只有
    「等 30s → `cancel()`」，而那 30 秒是**白等**的（任务在跑，不会因为有人在等
    就结束），到头来还走了唯一一条丢数据的路。现在这 30 秒用来让每个 run 在
    下一个页边界自己收手（落已抓部分 + 记快照）。

    ⚠️ 硬取消**保留为兜底**，不是备胎：信号落在引擎最后一个边界检查之后、
    或单页耗时超过 timeout 时，它仍是唯一的收手手段（那时**确实**保不住
    —— 这不是本次能修的，如实留着）。

    返回超时剩余任务数（0 = 全部排干）。
    """
    if not _INFLIGHT:
        return 0
    pending = list(_INFLIGHT)
    await _signal_shutdown_stops()
    logger.info("[爬取运行] 优雅停机：等待 %d 个在跑任务排干（最长 %ss）…", len(pending), timeout)
    done, not_done = await asyncio.wait(pending, timeout=timeout)
    if not_done:
        logger.warning("[爬取运行] 优雅停机超时：%d 个任务未在 %ss 内完成，取消（stale 清扫兜底）",
                       len(not_done), timeout)
        for t in not_done:
            t.cancel()
        await asyncio.gather(*not_done, return_exceptions=True)
    else:
        logger.info("[爬取运行] 优雅停机：%d 个在跑任务全部排干", len(pending))
    return len(not_done)


def _cancelled_outcome(run_id: int) -> tuple[str, str]:
    """协作式收手（`CrawlCancelled`）的终局 `(status, error)` —— **唯一判定点**。

    | 谁发的收手 | status | error |
    |---|---|---|
    | `POST /tasks/{id}/pause` | `paused` | 已暂停，可继续 |
    | `POST /tasks/{id}/stop` | `cancelled` | 已手动终止 |
    | 🆕 关机排干（`_signal_shutdown_stops`）| `cancelled` | 服务关闭（优雅停机）|

    🔴 **三个输入必须分开**：这一列是用户查「这轮为什么没了」的**唯一线索**。
    2026-09-28 那次就是靠「服务关闭（优雅停机排干超时）」反推出「是被重启杀的、
    不是被暂停点停的」；改成协作式收手之后，要是关机和终止共用一句文案，
    下一个人只会看到「已手动终止」，而**真相再也查不出来**。

    ⚠️ 关机那句**不带「排干超时」**：走到这里是协作式收手（30s 内收住了），
    硬取消那条才是超时兜底 —— 两句说的事实不同，别为了少一个字符串合并。
    """
    if run_id in _pause_intent:
        return "paused", "已暂停，可继续"
    if run_id in _shutdown_intent:
        return "cancelled", "服务关闭（优雅停机）"
    return "cancelled", "已手动终止"


def _finalize_quality(stats: dict, items: list, source: dict, incremental: bool) -> dict:
    """计算质量指标并把**原始计数**并入 quality（异常路径也调 —— 收手 run 不再空 quality_flags）。

    2026-09-10：从成功分支抽出，供四个 except 分支复用。并入的键：
    - `outcomes`：URL 级 ok/4xx/5xx/error 计数（engine._tally_attempt），前端据此算真实成功率
    - `list_total/list_hit/detail_total/content_hit`：分阶段命中**原始计数**（engine 埋点）。
      刻意不并入 `drift.hit_rate` —— 它在 total==0 时返回 100.0 是假值；让前端用原始计数
      自己算，total==0 显示 `—`。
    - 增量源额外并入 `seen_new/seen_skipped`（任务面「本轮新增 X / 跳过已见 Y」+ all_seen 豁免）

    **本函数只算不告警**：`record_quality`（闩锁/推送）仍只在成功分支调用。
    """
    from .quality import evaluate_quality

    try:
        quality = evaluate_quality(stats, items, source)
        outcomes = stats.get("outcomes")
        if outcomes:
            quality["outcomes"] = outcomes
        for key in ("list_total", "list_hit", "detail_total", "content_hit"):
            val = stats.get(key)
            if val is not None:
                quality[key] = int(val or 0)
        if incremental:
            quality["seen_new"] = int(stats.get("seen_new") or 0)
            quality["seen_skipped"] = int(stats.get("seen_skipped") or 0)
        return quality
    except Exception as e:
        # 防御：本函数会在 except 分支里调用，自身抛异常会顶掉原始终局状态
        logger.warning("质量指标计算异常（按空 quality 落库）: %s: %s", type(e).__name__, e)
        return {}


def _merge_write_stats(quality: dict | None, persist: dict | None) -> dict | None:
    """把落库分桶（`inserted/updated/skipped`）并进 `quality_flags`（**零 DDL**）。

    🔴 为什么必须记：`crawl_runs` 没有 `saved` 列，而「这一趟到底新增了几条」是对账与链路
    视图的唯一依据。⚠️ 只认 `rows_inserted`——`saved` 把 UPDATE 也算进去，
    拿它当"有出新数据"会让高频全量源每趟都触发下游提取。
    合并发生在写行**之后**（`_finalize_quality` 早于 persist），所以只能在这里补。
    """
    if not isinstance(quality, dict) or not isinstance(persist, dict):
        return quality
    ws = persist.get("write_stats")
    if not isinstance(ws, dict):
        return quality
    for key in ("inserted", "updated", "skipped"):
        if key in ws:
            quality[f"rows_{key}"] = int(ws.get(key) or 0)
    return quality


def _resolve_status(quality: dict | None) -> str:
    """由质量事实判定成功类终局状态：empty（未采集到）/ partial（部分采集）/ success。

    这两个状态**刻意不进告警与重试谓词**（只认 `status == "error"`，见本文件 finally 与
    runs_store 的重试链）—— 采集不到要暴露在任务面，但不该触发失败告警/自动重试；
    质量告警链路（quality.bad 连续 N 次）继续兜底。
    """
    q = quality or {}
    if q.get("no_data"):
        return "empty"
    if q.get("partial"):
        return "partial"
    return "success"


async def _execute_run(source: dict, tenant_id: str, run_id: int, fetch_limit: int,
                       cancel_event: asyncio.Event | None = None,
                       fetch_budget: int | None = None,
                       trigger: str = "manual", continuous: bool = False,
                       round_id: int | None = None,
                       lease: _RunLease | None = None) -> None:
    """后台执行：run_crawl → 漂移评估 → 落库/快照 → 任务行完成回写。异常写 error 不悬挂。

    手动终止（stop 端点置位 cancel_event → run_crawl 抛 CrawlCancelled）按
    status=cancelled 回写，与普通失败区分。fetch_budget=当日剩余配额预算（None=不限）。

    `trigger`：决定失败是否布防自动重试（仅 schedule/schedule_retry），并据此在
    **终局失败**（非取消、且重试已耗尽）时触发采集任务失败告警。
    `continuous`/`round_id`：持续任务轮次 —— 收尾不 terminalize 而是调
    finish_continuous_round（父行累加 fetched/produced + 刷新最近一轮，轮次写账本）。
    """
    from .access import effective_source, pause_site
    from .anticrawl import AntiCrawlBlocked, pause_source
    from .engine import CrawlCancelled, _INCREMENTAL_TYPES, run_crawl
    from .drift import hit_rate, record_run
    from .persist import persist_crawl_results
    from .quality import record_quality
    from .runs_store import finish_continuous_round, finish_run, is_retryable_error
    from . import seen_store

    sid = source["id"]
    def emit(level: str, msg: str) -> None:
        # 引擎/记录层 WARN/ERROR 按真实级别落日志，不再统一塌缩成 INFO（便于日志系统按级别告警/过滤）
        lv = str(level or "").upper() or "INFO"
        logger.log(_EMIT_LOG_LEVELS.get(lv, logging.INFO),
                   "[爬取运行][%s][run:%d] %s: %s", sid, run_id, lv, msg)
    status = "success"
    error = ""
    persist: dict = {}
    fetched = 0
    produced = 0
    failed_urls: list = []
    quality: dict | None = None
    suppress_failure_alert = False  # 反爬暂停已单独告警（crawl_anticrawl_pause），跳过通用失败告警
    # 持续增量（v0.34）：仅「发现新 URL」的列表/站点地图源且源级开关打开才生效；
    # 装载失败降级空基线=本轮全量，不挡抓取主流程。
    incremental = (source.get("type") in _INCREMENTAL_TYPES
                   and bool(source.get("incremental")))
    seen_baseline: set[str] = set()
    newly_seen: list[str] = []
    if incremental:
        try:
            seen_baseline = seen_store.load_seen_urls(tenant_id, sid)
        except Exception as e:
            logger.warning("[爬取运行][%s] 增量基线装载失败（本轮按全量）: %s", sid, type(e).__name__)
    async def _persist_partial(items_part: list) -> None:
        """v0.50 中途终结保留已抓部分（手动终止/中途报错）：把 run_crawl 异常上挂的 items 落库，
        任务行 produced/落库表按已抓部分回填 → 任务页可见「已成功的部分」。
        非空才落（空产出保底不建表）；失败只告警、不改写终止/报错原状态。
        ⚠️ 反爬暂停分支不调用；**服务排干会调用**（2026-09-28 起走协作式收手，
        唯一不保留已抓部分的是「排干超时被硬取消」那条兜底路，见 `_signal_shutdown_stops`）。"""
        nonlocal produced, persist
        if not items_part:
            return
        produced = len(items_part)
        try:
            p = await persist_crawl_results(tenant_id, source, items_part, task_id=str(run_id))
            if p.get("target_table"):
                persist = p  # finally 回填任务行落库表深链用
            if p.get("error"):
                logger.warning("[爬取运行][%s] 部分落库写失败: %s", sid, p["error"])
        except Exception as pe:
            logger.warning("[爬取运行][%s] 部分落库异常: %s", sid, f"{type(pe).__name__}: {pe}")

    t0 = time.monotonic()
    # trace_id = 任务行 id，JSON 日志格式下该运行内全部模块日志自动携带（任务 ↔ 日志可关联）
    with trace_context(f"run-{run_id}"):
        try:
            stats: dict = {}
            # B 轮唯一 merge 点：已归属源 → 站点 access 覆盖传输字段 + UA（会话凭据留源级）。
            # 只喂 run_crawl；record_run/persist/quality/alerts 仍用原存储 source（快照不烘焙站点档）。
            run_source = effective_source(source, tenant_id)
            # 实时进度回传：引擎每抓一页节流同步进进程内运行态（fetched/produced/detail_*）。
            # 落点抽成了模块级 `_push_run_progress`（与读者 `get_run_progress` 并排），
            # 这样「写入的键」与「读出的键」能在一个用例里对着断言 —— 这条链此前没有用例。
            # 路由侧读取后对 running 任务行做 live 覆盖 → 任务页 / 驾驶舱 3s 轮询即见实况
            # （DB 行只在收尾回写）。
            items = await run_crawl(run_source, emit_log=emit, tenant_id=tenant_id,
                                    fetch_limit=fetch_limit, stats=stats,
                                    cancel_event=cancel_event, fetch_budget=fetch_budget,
                                    seen_baseline=seen_baseline if incremental else None,
                                    seen_out=newly_seen if incremental else None,
                                    on_progress=lambda p: _push_run_progress(sid, p))
            failed_urls = stats.get("failed_urls", [])
            try:
                await record_run(source, stats, emit_log=emit, tenant_id=tenant_id)
            except Exception as e:
                logger.warning("[爬取运行][%s] 漂移评估失败: %s", sid, type(e).__name__)
            # 命中率 Gauge 不 gate 在 drift.enabled（观测独立于告警规则）
            metrics.set_hit_rate(sid, tenant_id, hit_rate(stats))
            # 内容质量护栏：空产出/全重复/低文本 标注 + 连续 N 次全空告警
            quality = _finalize_quality(stats, items, source, incremental)
            # 任务状态如实反映采集成效（2026-09-10）：由质量事实判定 empty / partial / success。
            # 判定只影响任务行 status 与前端展示，**不进告警与重试谓词**（谓词只认 error）。
            status = _resolve_status(quality)
            try:
                await record_quality(source, stats, quality, emit_log=emit, tenant_id=tenant_id)
            except Exception as e:
                logger.warning("[爬取运行][%s] 质量评估失败: %s", sid, type(e).__name__)
            fetched = int(stats.get("fetched") or 0)
            produced = len(items)
            if status != "success":
                emit("WARN", f"本轮采集成效判定为 {status}（产出 {produced} 条 / 抓取 {fetched} 页）")
            persist = await persist_crawl_results(tenant_id, source, items, task_id=str(run_id))
            if persist.get("error"):
                error = persist["error"]
            logger.info("[爬取运行][%s] 完成: 产出 %d 条, 落库 %d/%d",
                        sid, produced, persist.get("saved", 0), produced)
        except CrawlCancelled as e:
            # 收手意图判别（pause 端点 / stop 端点 / 🆕关机排干）：收手机制完全相同
            # （页边界收手 + `_persist_partial`），只差终局状态与那句 error ——
            # 判定收在 `_cancelled_outcome` **一处**，因为它现在有**三个**输入了，
            # 散在这里必然漂。
            # paused 同样是终局态 → 不发失败告警（谓词只认 error）、不布防重试（同上）、受 TTL 清理。
            status, error = _cancelled_outcome(run_id)
            paused = status == "paused"
            # run_crawl 抛异常 → 上方「fetched = stats[...]」未执行；收手时补抓已抓取部分
            fetched = int(stats.get("fetched") or 0)
            failed_urls = stats.get("failed_urls", [])
            logger.info("[爬取运行][%s] 已%s (run_id=%s, fetched=%s)",
                        sid, "暂停" if paused else "手动终止", run_id, fetched)
            # v0.50：终止前已 _emit 的部分落库保留（run_crawl 把 items 挂在异常上）
            await _persist_partial(list(getattr(e, "items", None) or []))
            # 收手 run 也落 quality（含 outcomes + 分阶段命中计数）——不再留空串，否则这些页
            # 连成功率的**分母**都进不去（生产库 117 页 cancelled run 的 outcomes 曾为 None）。
            # 只落库**不告警**：record_quality 仍只在成功分支调用（2026-09-10）。
            quality = _finalize_quality(stats, list(getattr(e, "items", None) or []), source, incremental)
        except AntiCrawlBlocked as e:
            # 反爬自适应：连续 403/429 → 任务行 error + 落暂停态 + 单独告警（不布防重试，避免空耗配额）
            status = "error"
            error = "反爬自动暂停：连续 403/429 被判定为反爬拦截"
            suppress_failure_alert = True
            logger.warning("[爬取运行][%s] 反爬拦截终止本轮: %s", sid, e)
            fetched = int(stats.get("fetched") or 0)
            failed_urls = stats.get("failed_urls", [])
            # 反爬收手也落 quality（同 CrawlCancelled；本分支不调 _persist_partial，produced 恒 0）
            quality = _finalize_quality(stats, list(getattr(e, "items", None) or []), source, incremental)
            try:
                # B 轮双轨暂停：已归属源 → 封所属站点（整站冷却，告警引用站点名）；
                # 无归属源 → 维持源级暂停（现状）。
                dsi = (source.get("data_source_id") or "").strip()
                if dsi:
                    ds = pause_site(tenant_id, dsi, "连续 403/429",
                                    settings.crawl_anticrawl_pause_seconds)
                    site_name = (ds or {}).get("name") or dsi
                    emit("WARN", f"已暂停所属站点 {site_name}（整站冷却 "
                                 f"{settings.crawl_anticrawl_pause_seconds}s）")
                    asyncio.create_task(_send_pause_alert(source, tenant_id, sid,
                                                          site_name=site_name))
                else:
                    from .source_store import get_crawl_source_store
                    pause_source(get_crawl_source_store(), tenant_id, sid, "连续 403/429",
                                 settings.crawl_anticrawl_pause_seconds)
                    emit("WARN", f"已暂停源 {sid}（冷却 {settings.crawl_anticrawl_pause_seconds}s）")
                    asyncio.create_task(_send_pause_alert(source, tenant_id, sid))
            except Exception as pe:
                logger.warning("[爬取运行][%s] 暂停状态写失败: %s", sid, type(pe).__name__)
        except asyncio.CancelledError:
            # 服务关闭（优雅停机排干超时取消）→ 按 cancelled 回写；CancelledError 是 BaseException，
            # 必须显式 except（上方 except Exception 捕不到）。finish_run 为同步调用，finally 内
            # 不受再取消影响；回写失败由既有 stale 清扫兜底。
            status = "cancelled"
            error = "服务关闭（优雅停机排干超时）"
            fetched = int(stats.get("fetched") or 0)
            failed_urls = stats.get("failed_urls", [])
            logger.info("[爬取运行][%s] 服务关闭取消 (run_id=%s, fetched=%s)", sid, run_id, fetched)
            # 服务排干取消同样落 quality（CancelledError 不携带 items → 按已抓计数与空产出记）
            quality = _finalize_quality(stats, [], source, incremental)
        except Exception as e:
            status = "error"
            error = f"{type(e).__name__}: {e}"
            logger.error("[爬取运行][%s] 失败: %s", sid, type(e).__name__, exc_info=True)
            # 与取消/反爬分支同口径补抓已抓计数（run_crawl 抛异常 → 上方 fetched 赋值未执行）
            fetched = int(stats.get("fetched") or 0)
            failed_urls = stats.get("failed_urls", [])
            # v0.50：中途报错同样保留已抓部分（run_crawl 阶段异常把 items 挂在异常上）
            await _persist_partial(list(getattr(e, "items", None) or []))
            # 报错 run 也落 quality（同 CrawlCancelled）；status 仍是 error，谓词不受影响
            quality = _finalize_quality(stats, list(getattr(e, "items", None) or []), source, incremental)
        finally:
            try:
                # 失败自动重试布防：仅定时触发的可重试失败，finish_run 内原子写 next_retry_at
                retry_policy = None
                if status == "error" and is_retryable_error(error, trigger):
                    retry_policy = {
                        "max_retries": settings.crawl_retry_max_retries,
                        "base_seconds": settings.crawl_retry_base_seconds,
                        "cap_seconds": settings.crawl_retry_cap_seconds,
                    }
                # 写行分桶并入 quality_flags：quality 在上面的成功/异常分支已算好，
                # 而 persist 的结果比它晚 ⇒ 只能在这个收尾点补（两个 finish 分支共用）。
                quality = _merge_write_stats(quality, persist)
                if continuous and round_id:
                    result = finish_continuous_round(
                        run_id, round_id, status=status, fetched=fetched, produced=produced,
                        error=error,
                        target_table=persist.get("target_table", ""),
                        datasource_id=persist.get("datasource_id", ""),
                        failed_urls=failed_urls, retry_policy=retry_policy,
                        quality_flags=json.dumps(quality, ensure_ascii=False)
                        if quality is not None else "")
                else:
                    result = finish_run(run_id, status=status, fetched=fetched, produced=produced,
                                        error=error,
                                        target_table=persist.get("target_table", ""),
                                        datasource_id=persist.get("datasource_id", ""),
                                        failed_urls=failed_urls, retry_policy=retry_policy,
                                        quality_flags=json.dumps(quality, ensure_ascii=False)
                                        if quality is not None else "")
            except Exception as e:
                logger.error("[爬取运行][%s] 任务行回写失败: %s", sid, type(e).__name__)
                result = {"scheduled": False}
            # 持续增量：收尾把本轮新抓 URL 追加进源基线——success/error/cancelled 都回写
            # 已抓部分（skip=run 开头的基线集，去重免重复插）；写失败只 WARN，绝不影响任务收尾。
            if incremental and newly_seen:
                try:
                    added = seen_store.add_seen_urls(tenant_id, sid, newly_seen, skip=seen_baseline)
                    if added:
                        logger.info("[爬取运行][%s] 增量基线回写: +%s URL（基线 %s）",
                                    sid, added, len(seen_baseline) + added)
                except Exception as e:
                    logger.warning("[爬取运行][%s] 增量基线回写失败: %s", sid, type(e).__name__)
            # 终局失败（非取消、且未布防自动重试、且非反爬暂停单独告警路径）→ 异步发告警
            if status == "error" and not result.get("scheduled") and not suppress_failure_alert:
                asyncio.create_task(_send_failure_alert(source, tenant_id, run_id, error))
            # 任务级可观测性：时长 Histogram + 结果分类 Counter + 运行中 Gauge
            metrics.run_finished(sid, tenant_id, status, time.monotonic() - t0)
            metrics.set_running(tenant_id, _running_count())
            async with _cancel_lock:
                _cancel_by_run_id.pop(run_id, None)
                _pause_intent.discard(run_id)
                # 🆕 与上一条同一临界区、同一理由（run_id 不复用，留着也只会
                # 让一条未来的 run 撞上一个陈旧的关机意图）
                _shutdown_intent.discard(run_id)
            _run_state[sid].update({
                "running": False,
                "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "fetched": fetched,
                "produced": produced,
                "error": error,
            })
            # 释放 run 级租约（2026-09-06）：终局回写行之后才释放锁 → 不存在「锁空 + 行仍 running」
            # 窗口；CancelledError / 普通异常都走本 finally → 都释放。进程崩溃则由连接断开兜底。
            if lease is not None:
                await lease.release()


async def _send_crawl_alert(source: dict, tenant_id: str, message: str, *,
                            rule_id: str, rule_name: str, task_id: str,
                            success_prefix: str, warn_tag: str, event: str) -> None:
    """反爬暂停 / 任务失败告警共用发送链路（D9）。

    event 对应告警规则事件（task_failed / anticrawl_pause），渠道与受众经 alerts_rules.alert_rule_spec
    取该事件规则（rules 缺省回退旧 alerts.enabled/channels）；未启用/无渠道 → 静默跳过；整体
    try/except，告警失败绝不影响运行收尾。deliver_alert → 盖 rule 元数据 → add_history
    全在此收敛，调用方只传 message 与 rule/task 元数据。Quota/取消天然不进此路径。
    """
    try:
        from .alerts_rules import alert_rule_spec
        channels, audience = alert_rule_spec(source, event)
        if not channels:
            return
        from ..alerts.senders import deliver_alert
        from ..alerts.store import get_alert_store
        store = get_alert_store(tenant_id)
        # 爬虫是定时自动跑，**没有发起人**；受众 = 显式订阅该采集源的人（∪ 空集）
        entries = await deliver_alert(
            store, channels, message,
            audience=audience,
            target_type="source", target_id=source.get("id", "") or "",
        )
        for entry in entries:
            entry.rule_id = rule_id
            entry.rule_name = rule_name
            entry.task_id = task_id
            entry.task_name = source.get("name", "")
            store.add_history(entry)
        if entries:
            logger.info("[爬取运行][%s] %s channels=%s", source.get("id"), success_prefix, channels)
    except Exception as e:
        logger.warning("[爬取运行][%s] %s: %s", source.get("id"), warn_tag, type(e).__name__)


async def _send_failure_alert(source: dict, tenant_id: str, run_id: int, error: str) -> None:
    """采集任务终局失败告警：源配置 `alerts` 未启用/无渠道 → 静默跳过。"""
    message = (f"采集任务失败（终局，重试已耗尽）：采集源「{source.get('name', '')}」"
               f" run_id={run_id}。错误：{error}")
    await _send_crawl_alert(
        source, tenant_id, message,
        rule_id="crawl_failure", rule_name="采集任务失败告警", task_id=str(run_id),
        success_prefix=f"失败告警已发送: run_id={run_id}",
        warn_tag="失败告警异常（不影响运行收尾）",
        event="task_failed",
    )


async def _send_pause_alert(source: dict, tenant_id: str, source_id: str, *,
                            site_name: str = "") -> None:
    """反爬自动暂停告警（rule_id=crawl_anticrawl_pause）：渠道取源 alerts，未启用/无渠道 → 跳过。

    B 轮双轨：已归属源封站时传 site_name，消息引用站点名（整站冷却）。
    """
    if site_name:
        message = (f"采集源「{source.get('name', '')}」所属站点「{site_name}」连续 403/429 被判定"
                   f"为反爬拦截，站点已自动暂停（整站冷却 {settings.crawl_anticrawl_pause_seconds}s "
                   f"后自动恢复）。请检查站点是否改版 / 反爬升级，或超管手动恢复站点。")
    else:
        message = (f"采集源「{source.get('name', '')}」连续 403/429 被判定为反爬拦截，"
                   f"已自动暂停（冷却 {settings.crawl_anticrawl_pause_seconds}s 后自动恢复）。"
                   f"请检查站点是否改版 / 反爬升级，或超管手动恢复。")
    await _send_crawl_alert(
        source, tenant_id, message,
        rule_id="crawl_anticrawl_pause", rule_name="反爬自动暂停告警", task_id=source_id,
        success_prefix=f"反爬暂停告警已发送: source={source_id}",
        warn_tag="反爬暂停告警异常（不影响运行收尾）",
        event="anticrawl_pause",
    )
