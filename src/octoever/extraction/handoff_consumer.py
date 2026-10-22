"""联动事件的**消费侧**（D2-b）：合批 · CAS 认领 · 启动提取 · 收尾。

事件由爬虫侧在落库成功后写入（`crawl/handoff.py`），本模块在提取调度器每 tick（60s）
扫描一次，按合批窗口把待认领回执攒成一批，**认领后新建一个一次性提取子任务**执行。

## 三个关键决定

1. **合批两条件任一满足**：攒够 `min_batch` 条，或最老一条等满 `min_wait_seconds`。
   只按条数 ⇒ 低频源（一天两三条）的回执永远等不到。
2. **认领是 CAS**（`WHERE id=? AND status='pending'`）：多副本 / tick 重叠时
   `rowcount == 0` 就跳过。同一批回执不会被两个实例各跑一遍。
3. **上游 run 终局在这里判**（不在投递时）：`persist_crawl_results` 早于 `finish_run`，
   投递那一刻 run 往往还是 `running`。所以：
   - run 还是 `running` ⇒ **留在 pending 等下一 tick**（⛔ 别当失败撤回）；
   - run 是 `success` / `partial` ⇒ 可认领；
   - run 是 `error` / `cancelled` / `empty` ⇒ 撤回（`cancelled`），不烧模型。

## 收尾口径

- 任务 `completed` **且** `failed_count == 0` ⇒ 整批 `done`；
- 否则 `attempts < MAX_ATTEMPTS` ⇒ 回 `pending`（下一 tick 重试），
  用尽 ⇒ `dropped` + WARN（链路视图能看见"这批永远没成"）。
  🔴 **部分失败也是 failed**：把"一半行没写进去"标成 done，链路会显示绿而数据缺行。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import update

from ..config import settings
from ..crawl.handoff import is_batch_child
from ..crawl.runs_store import get_run
from ..models.base import get_meta_session
from ..models.crawl import CrawlHandoff
from .engine_sources import _is_landing
from .store import ExtractionTask, get_extraction_store

logger = logging.getLogger(__name__)

#: 单批重试上限（认领时 `attempts += 1`，用尽转 `dropped`，⛔ 不清零）
MAX_ATTEMPTS = 3

#: 认领时认的 run 终局（与 `crawl.handoff.TRIGGER_RUN_STATUSES` 同源语义）
_OK_RUN_STATUSES = ("success", "partial")

#: 还没定终局 / 还要等下一 tick 的 run 状态
_WAIT_RUN_STATUSES = ("running", "pending", "queued", "retrying")


def _now() -> datetime:
    return datetime.now()


def _landing_tasks(tasks: list[ExtractionTask]) -> list[ExtractionTask]:
    """能被当作**联动模板**的任务：落地模式，且不是某一批的子任务。

    🔴 子任务本身也是 landing（它继承模板的 `source`），但它是**消费的结果**、只跑一次。
       不排除的话，`enqueue_handoffs` 会给它投回执，这里又会把它当模板克隆新子任务
       ⇒ 子任务数按趟翻倍。见 `crawl.handoff.is_batch_child`。
    """
    return [t for t in tasks
            if _is_landing(t.source or {}) and not is_batch_child(t.exec_settings)]


def _busy_templates(tasks: list[ExtractionTask]) -> set[str]:
    """正在跑的联动子任务属于哪个模板。

    ⚠️ 跨副本也有效（`list_tasks` 读的是同一个元库）—— 只靠内存标记会在
       `--scale` 下退化成"每个副本各批一组"。同一模板并发两批会同时写同一张结果表。
    """
    return {
        str((t.exec_settings or {}).get("handoff_template_id") or "")
        for t in tasks
        if t.status == "running" and (t.exec_settings or {}).get("handoff_template_id")
    }


def _reclaim_stale(task_id: str, ttl_minutes: int) -> int:
    """认领租约过期 ⇒ 收回 pending（attempts 不清零）。崩溃/重启后的残留靠这条收敛。"""
    if not ttl_minutes or ttl_minutes <= 0:
        return 0
    before = _now() - timedelta(minutes=int(ttl_minutes))
    session = get_meta_session()
    try:
        n = session.execute(
            update(CrawlHandoff)
            .where(
                CrawlHandoff.extraction_task_id == task_id,
                CrawlHandoff.status == "claimed",
                CrawlHandoff.claimed_at < before,
            )
            .values(status="pending", claimed_at=None, updated_at=_now())
        ).rowcount or 0
        session.commit()
        return int(n)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _pending(task_id: str, limit: int = 500) -> list[CrawlHandoff]:
    session = get_meta_session()
    try:
        return session.query(CrawlHandoff).filter(
            CrawlHandoff.extraction_task_id == task_id,
            CrawlHandoff.status == "pending",
        ).order_by(CrawlHandoff.id).limit(limit).all()
    finally:
        session.close()


def _fail(ids: list[int], status: str, reason: str) -> int:
    """把一批回执改成终局/待重试态（不动 attempts —— 它在认领时已经加过）。"""
    if not ids:
        return 0
    session = get_meta_session()
    try:
        now = _now()
        vals: dict = {"status": status, "reason": reason[:500], "updated_at": now}
        if status == "pending":
            vals["claimed_at"] = None       # 放回待认领：清租约，但也别把 finished_at 写上
        else:
            vals["finished_at"] = now
        n = session.execute(
            update(CrawlHandoff).where(CrawlHandoff.id.in_(ids)).values(**vals)
        ).rowcount or 0
        session.commit()
        return int(n)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _claim(ids: list[int]) -> list[int]:
    """CAS 认领：只把**仍是 pending** 的那些改成 claimed，返回真正拿到的 id。

    🔴 逐条 CAS（而不是一条 `WHERE id IN (...)`）：批量 UPDATE 的 rowcount 只说总数，
       分不出"哪几条被别的实例抢走了"；而收尾要按 id 回写，拿不准就不能启动。
    """
    if not ids:
        return []
    got: list[int] = []
    session = get_meta_session()
    try:
        now = _now()
        for hid in ids:
            n = session.execute(
                update(CrawlHandoff)
                .where(CrawlHandoff.id == hid, CrawlHandoff.status == "pending")
                .values(status="claimed", claimed_at=now, updated_at=now,
                        attempts=CrawlHandoff.attempts + 1)
            ).rowcount
            if n:
                got.append(hid)
        session.commit()
        return got
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _split_by_run_status(
    tenant_id: str, rows: list[CrawlHandoff],
) -> tuple[list[CrawlHandoff], list[int], set[int]]:
    """按上游 run 终局把待认领行分成「可认领」与「要撤回」，并标出手动运行的。

    第三个返回值是**手动运行**（`trigger=manual`）的回执 id 集合：用户点「立即运行」
    是一次性动作，落库完成就该开始提取，⛔ 不该再排队等合批窗口。
    定时 / 失败重试仍走窗口（高频小增量不该每趟都烧一次模型）。
    """
    cache: dict[str, dict] = {}
    ready: list[CrawlHandoff] = []
    cancel: list[int] = []
    manual: set[int] = set()
    for r in rows:
        rid = str(r.run_id or "")
        if rid not in cache:
            try:
                run = get_run(tenant_id, rid) or {}
                cache[rid] = {"status": str(run.get("status") or ""),
                              "trigger": str(run.get("trigger") or "")}
            except Exception as e:  # noqa: BLE001 单条查不到按"等"处理，下一 tick 再判
                logger.warning("联动认领：查上游 run 状态失败 run=%s: %s", rid, e)
                cache[rid] = {"status": "running", "trigger": ""}
        info = cache[rid]
        st = info["status"]
        if st in _OK_RUN_STATUSES:
            ready.append(r)
            if info["trigger"] == "manual":
                manual.add(r.id)
        elif st in _WAIT_RUN_STATUSES or not st:
            continue                      # 还没定终局（persist 早于 finish_run）
        else:
            cancel.append(r.id)           # error / cancelled / empty
    return ready, cancel, manual


def _events_of(rows: list[CrawlHandoff]) -> list[dict]:
    return [
        {
            "handoff_id": r.id,
            "run_id": str(r.run_id or ""),
            "snapshot_id": int(r.snapshot_id or 0) or None,
            "source_id": str(r.source_id or ""),
            "rows_new": int(r.rows_new or 0),
        }
        for r in rows
    ]


async def _run_and_settle(tenant_id: str, task_id: str, handoff_ids: list[int]) -> None:
    """执行联动子任务并按结果收尾那一批回执。"""
    engine = None
    try:
        from .engine import get_extraction_engine
        engine = get_extraction_engine(tenant_id)
        await engine.run_task(task_id, origin="schedule")
    except Exception as e:  # noqa: BLE001 子任务异常不能冒泡到调度循环
        logger.warning("联动提取执行异常 task=%s: %s: %s", task_id, type(e).__name__, e)

    ok = False
    try:
        store = get_extraction_store(tenant_id)
        task = store.get_task(task_id)
        # `partial` 也收尾：待人工复核（pending_review）会被算进 failed_count，
        # 但它不是运行失败 —— 同一批数据重跑只会重复烧模型、且解决不了枚举问题。
        # 只有真·failed 结果才回 pending 重试。
        ok = bool(task) and task.status in ("completed", "partial")
        if ok:
            ok = not store.get_results(task_id, status="failed", limit=1)
    except Exception as e:  # noqa: BLE001
        logger.warning("联动收尾：读子任务状态失败 task=%s: %s", task_id, e)

    if ok:
        _fail(handoff_ids, "done", "")
        return

    # 失败：attempts 用尽转 dropped，否则回 pending 等下一 tick
    session = get_meta_session()
    try:
        rows = session.query(CrawlHandoff.id, CrawlHandoff.attempts).filter(
            CrawlHandoff.id.in_(handoff_ids or [-1])).all()
    finally:
        session.close()
    retry = [hid for hid, att in rows if int(att or 0) < MAX_ATTEMPTS]
    dropped = [hid for hid, att in rows if int(att or 0) >= MAX_ATTEMPTS]
    if retry:
        _fail(retry, "pending", "提取未完成，等待重试")
    if dropped:
        _fail(dropped, "dropped", f"已重试 {MAX_ATTEMPTS} 次仍未完成")
        logger.warning("联动事件放弃重试: task=%s 条数=%s", task_id, len(dropped))


async def consume_due(tenant_id: str, now: datetime | None = None) -> int:
    """扫所有 landing 任务，按合批窗口认领并**启动**（不等待）提取。返回启动批次数。

    调用方：`extraction/scheduler.py::_tick`（已过能力闸门与分布式锁）。
    """
    now = now or _now()
    store = get_extraction_store(tenant_id)
    tasks = store.list_tasks(limit=9999)
    busy = _busy_templates(tasks)
    # 租户级窗口（`Tenant.config["crawl_handoff_window"]`，空间管理员可调）优先，
    # 缺键回落 env；每 tick 只读一次，不随模板重复查库。
    try:
        from ..crawl.settings import effective_handoff_window
        window = effective_handoff_window(tenant_id)
    except Exception:                     # 读配置失败不该让联动停摆 ⇒ 回落 env 默认
        window = {"min_batch": settings.crawl_handoff_min_batch,
                  "min_wait_seconds": settings.crawl_handoff_min_wait_seconds}
    started = 0
    for tpl in _landing_tasks(tasks):
        if tpl.id in busy:
            continue                      # 上一批还在跑：等它收尾再攒下一批
        exec_s = tpl.exec_settings or {}
        try:
            _reclaim_stale(tpl.id, settings.crawl_handoff_claim_ttl_minutes)
        except Exception as e:  # noqa: BLE001 单模板清理失败不影响其它模板
            logger.warning("联动认领租约清理失败 task=%s: %s", tpl.id, e)
        rows = _pending(tpl.id)
        if not rows:
            continue
        ready, cancel_ids, manual_ids = _split_by_run_status(tenant_id, rows)
        if cancel_ids:
            _fail(cancel_ids, "cancelled", "上游采集未成功，跳过提取")
        if not ready:
            continue

        # ⚠️ 用 `is None` 判缺键，⛔ 不用 `or`：`min_wait_seconds = 0`（立即触发）是合法配置，
        #    会被 `or` 静默吃成"还要等默认的 300 秒"。
        _mb = exec_s.get("handoff_min_batch")
        _mw = exec_s.get("handoff_min_wait_seconds")
        min_batch = int(window["min_batch"] if _mb is None else _mb)
        min_wait = int(window["min_wait_seconds"] if _mw is None else _mw)
        # 🔴 窗口数的是**新增行数**，⛔ 不是回执条数：一趟采集只产生一条回执，
        #    按条数算会让单趟采集永远凑不够批量、只能干等满 min_wait。
        new_rows = sum(int(r.rows_new or 0) for r in ready)
        oldest = min(r.created_at or now for r in ready)
        waited = (now - oldest).total_seconds()
        # 手动「立即运行」不排队：采集落库完成 ⇒ 下一 tick 直接认领。
        if not manual_ids and new_rows < min_batch and waited < min_wait:
            continue                      # 窗口未到：下一 tick 再看

        got = _claim([r.id for r in ready])
        if not got:
            continue                      # 全被别的实例抢走
        claimed = [r for r in ready if r.id in set(got)]
        child = ExtractionTask(
            name=f"{tpl.name} (联动 {len(claimed)} 条)",
            config_id=tpl.config_id,
            model_id=tpl.model_id,
            source={**(tpl.source or {}), "handoff_events": _events_of(claimed)},
            exec_settings={
                **exec_s,
                "schedule_type": "once",      # 子任务只跑这一批，⛔ 不再参与定时
                "handoff_template_id": tpl.id,
                "handoff_ids": got,
            },
            created_by=tpl.created_by,
        )
        try:
            child = store.create_task(child)
        except Exception as e:  # noqa: BLE001 建行失败 ⇒ 立刻把回执放回去，别晾成孤儿
            logger.error("联动子任务建行失败 task=%s: %s", tpl.id, e)
            _fail(got, "pending", "创建提取子任务失败，等待重试")
            continue
        logger.info("⏰ 联动触发提取: [%s] 回执=%s 新增行=%s 已等=%.0fs",
                    tpl.name, len(got), new_rows, waited)
        asyncio.create_task(_run_and_settle(tenant_id, child.id, got))
        started += 1
    return started
