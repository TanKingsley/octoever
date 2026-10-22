"""爬虫 → 提取的联动事件（`crawl_handoffs`）。

这个模块只做三件事：**找消费方**、**投递回执**、**保证表在**。
⛔ 它不搬正文、不调用模型、不启动提取 —— 那是消费侧（D2）的活。

## 为什么事件不存内容

落库那一刻，正文已经有一份真值在落地表里（业务库），并且同一批行还进了一份
版本快照（`crawl_versions`）。事件再存一遍就是**第三份副本**；而按 `snapshot_id`
取快照就能拿到"这一趟/这一轮"的精确行集，比在事件里塞内容更准（连续任务的
`run_id` 是常驻父行 id，分不开轮次）。

## 顺序不变式

**先落库 + 记快照，再投递事件**。反过来会出现"下游被叫醒但读不到数据"。
本模块的调用点就在 `persist_crawl_results` 里快照成功之后。

## 触发条件（2026-10-22 拍板）

- 真·新增行 > 0（`write_stats["inserted"]`，⛔ 不是 `saved`——它把 UPDATE 也算进去）；
- 且该源有 ≥1 个 `consume_mode = "landing"` 的提取任务；
- `partial` 也投递；run 的成败**留给消费侧认领时判**（persist 早于 runner 定终局）。
"""

from __future__ import annotations

from datetime import datetime

from ..models.base import get_meta_engine, get_meta_session
from ..models.crawl import CrawlHandoff

#: pending=待认领 · claimed=已被某个消费轮次拿走 · done=已写入结果表
#: failed=提取失败（可重放） · dropped=重试用尽放弃（可显式重放）
#: cancelled=上游终局不满足条件被撤回
HANDOFF_STATUSES = ("pending", "claimed", "done", "failed", "dropped", "cancelled")

#: 终局 = 不再自动变化的那几档（TTL 按 `days` 删；其余按 2×TTL 当孤儿收）
TERMINAL_STATUSES = ("done", "failed", "dropped", "cancelled")

#: 消费侧认领时只认这两种 run 终局（persist 时还没定终局，见模块 docstring）
TRIGGER_RUN_STATUSES = ("success", "partial")


def _ensure_table() -> None:
    """兜底建表（`checkfirst=True`，幂等）。

    ⚠️ 与 `init_meta_db()` 的 create_all **不是重复劳动**：alembic 模式下 create_all 会跳过，
       而"重启了新代码但没跑迁移"是这个仓的常态。缺表的表现是**联动静默不工作**，
       排查时一个字都不会提到缺表，所以这条腿不能省。
    """
    CrawlHandoff.__table__.create(bind=get_meta_engine(), checkfirst=True)


def is_batch_child(exec_settings) -> bool:
    """是不是「某一批回执」克隆出来的子任务（`exec_settings.handoff_template_id` 有值）。

    🔴 **子任务不是消费方**：它只处理自己被派发的那几条回执，由 `consume_due` 直接起跑。
       若把子任务也算成 landing 消费方，下一趟采集会给它**再投一条回执** ⇒ 它又被当成模板
       克隆一个新子任务 ⇒ 子任务数按趟翻倍（1 → 2 → 4 …），每趟都成倍烧模型。
    """
    es = exec_settings if isinstance(exec_settings, dict) else {}
    return bool(str(es.get("handoff_template_id") or "").strip())


def landing_consumers(tenant_id: str, source_id: str) -> list[dict]:
    """该采集源上所有「消费已落库数据」的提取任务（`source.consume_mode = "landing"`）。

    ⚠️ **在 Python 里过滤 `source`**：它是 JSON 列，SQL 侧的 JSON 查询在 MySQL/SQLite
       两种方言上写法不同，为一条低频查询引入方言分支不划算。
    ⚠️ 不看任务状态：landing 任务是**模板**，由事件驱动运行；是否该跑由消费侧判。
    ⚠️ 排除批次子任务（见 `is_batch_child`）——它们是消费的**结果**，不是消费方。
    """
    from ..extraction.engine_sources import _crawl_source_ids
    from ..models.extraction import ExtractionTask as ET

    session = get_meta_session()
    try:
        rows = session.query(ET.id, ET.name, ET.source, ET.exec_settings).filter(
            ET.tenant_id == tenant_id,
        ).all()
    finally:
        session.close()
    out: list[dict] = []
    for tid, name, source, exec_settings in rows:
        src = source if isinstance(source, dict) else {}
        if str(src.get("type") or "") != "crawl":
            continue
        if str(src.get("consume_mode") or "").strip().lower() != "landing":
            continue
        if is_batch_child(exec_settings):
            continue
        if source_id not in _crawl_source_ids(src):
            continue
        out.append({"id": tid, "name": name or ""})
    return sorted(out, key=lambda c: c["id"])


def crawl_candidate_tasks(tenant_id: str, source_id: str | None = None) -> list[dict]:
    """可以在**采集源这一侧**被选为消费方的提取任务（2026-10-22 追加）。

    ⚠️ 只列 `source.type == "crawl"` 的任务：消费落库数据的语义只对采集源成立，
       把文件 / 库表任务列出来 = 让用户点一个必 400 的按钮。
    ⚠️ 绑定态由 `consume_mode == "landing"` **且**本源在它的源列表里共同决定 ——
       只判 `landing` 会把"消费别的源"的任务显示成已接入。
    ⚠️ 排除批次子任务（`(联动 N 条)`）：它们继承模板的源列表，会冒充"已接入的消费方"，
       而且**只会越攒越多** —— 让用户把一个一次性子任务当成可长期接入的任务。
    """
    from ..extraction.engine_sources import _crawl_source_ids
    from ..models.extraction import ExtractionTask as ET

    session = get_meta_session()
    try:
        rows = session.query(ET.id, ET.name, ET.source, ET.exec_settings, ET.created_at).filter(
            ET.tenant_id == tenant_id,
        ).all()
    finally:
        session.close()
    out: list[dict] = []
    for tid, name, source, exec_settings, created_at in rows:
        src = source if isinstance(source, dict) else {}
        if str(src.get("type") or "") != "crawl":
            continue
        landing = str(src.get("consume_mode") or "").strip().lower() == "landing"
        ids = _crawl_source_ids(src)
        es = exec_settings if isinstance(exec_settings, dict) else {}
        if is_batch_child(es):
            continue
        sched_type = str(es.get("schedule_type") or "once").strip().lower()
        out.append({
            "id": tid, "name": name or "",
            # 新建源时还没有 id ⇒ 传 None，全部按「未接入」回吐（选择器用）
            "bound": bool(source_id and landing and source_id in ids),
            "consume_mode": "landing" if landing else "recrawl",
            "source_ids": ids,
            # 接入会**清掉定时**（landing + cron = 双触发、成倍烧 token）⇒ 界面要先讲清楚
            "has_schedule": bool(str(es.get("schedule_cron") or "").strip()
                                 or sched_type not in ("", "once")),
            # 列表按**创建时间倒序**：任务一多，最近建的那条才是用户想接的
            "created_at": created_at.isoformat(sep=" ", timespec="seconds") if created_at else "",
        })
    return sorted(out, key=lambda c: (c["created_at"], c["name"], c["id"]), reverse=True)


def _consumer_edit(tenant_id: str, source_id: str, task_id: str) -> tuple[dict, dict]:
    """读出任务行并做「能不能当消费方」的前置判断，返回 (原 source, exec_settings)。"""
    from ..extraction.store import get_extraction_store

    t = get_extraction_store(tenant_id).get_task(task_id)
    if t is None:
        raise ValueError("提取任务不存在")
    src = t.source if isinstance(t.source, dict) else {}
    if str(src.get("type") or "") != "crawl":
        raise ValueError("只有数据源为「公网爬取」的提取任务才能消费已落库数据")
    es = t.exec_settings if isinstance(t.exec_settings, dict) else {}
    return src, es


def bind_consumer(tenant_id: str, source_id: str, task_id: str) -> dict:
    """把**已有**的提取任务接为某一采集源的消费方。

    做三件事（缺一条都会静默出错）：
      1. `source.crawl_source_ids` 并入本源（保留原有的其它源 ⇒ 一条任务可消费多源）；
      2. `source.consume_mode = "landing"`（否则事件来了也不认领）；
      3. **清掉定时**：landing 任务还挂 cron ⇒ 事件与日历双触发，成倍烧模型 token
         （后端 `_validate_landing_source` 对新建任务正是这么拦的，这里同口径）。
    """
    from ..extraction.engine_sources import _crawl_source_ids
    from ..extraction.store import get_extraction_store

    src, es = _consumer_edit(tenant_id, source_id, task_id)
    ids = _crawl_source_ids(src)
    if source_id not in ids:
        ids.append(source_id)
    new_src = dict(src)
    new_src["crawl_source_ids"] = ids
    new_src.pop("crawl_source_id", None)  # 归一化：只用列表形态，⛔ 别留两份真值
    new_src["consume_mode"] = "landing"
    sched_type = str(es.get("schedule_type") or "once").strip().lower()
    cleared = bool(str(es.get("schedule_cron") or "").strip() or sched_type not in ("", "once"))
    new_es = dict(es)
    new_es["schedule_type"] = "once"
    new_es["schedule_cron"] = ""
    get_extraction_store(tenant_id).update_task(
        task_id, {"source": new_src, "exec_settings": new_es})
    return {"id": task_id, "source_ids": ids, "cleared_schedule": cleared}


def unbind_consumer(tenant_id: str, source_id: str, task_id: str) -> dict:
    """解除绑定。源列表清空 ⇒ 消费方式回落 `recrawl`（缺键=recrawl 的同一默认）。

    ⚠️ 不清也算数：任务此时没有任何采集源，不会被事件触发，也跑不了 recrawl ——
       界面必须如实说"该任务已无数据源，需重新配置"，⛔ 别说成"已恢复原样"。
    """
    from ..extraction.engine_sources import _crawl_source_ids
    from ..extraction.store import get_extraction_store

    src, _es = _consumer_edit(tenant_id, source_id, task_id)
    ids = [i for i in _crawl_source_ids(src) if i != source_id]
    new_src = dict(src)
    new_src["crawl_source_ids"] = ids
    new_src.pop("crawl_source_id", None)
    if not ids:
        new_src["consume_mode"] = "recrawl"
    get_extraction_store(tenant_id).update_task(task_id, {"source": new_src})
    return {"id": task_id, "source_ids": ids,
            "consume_mode": new_src.get("consume_mode", "landing")}


def landing_consumer_source_ids(tenant_id: str) -> set[str]:
    """本空间**存在 landing 消费方**的采集源 id 集合（列表页「下游」徽标用）。

    一次查询算全集，⛔ 别在源列表循环里逐源调 `landing_consumers`（N+1）。
    ⚠️ 与 `landing_consumers` 同口径：排除批次子任务（模板解绑后子任务还留着旧源列表，
       不排除的话「下游」徽标会一直亮着）。
    """
    from ..extraction.engine_sources import _crawl_source_ids
    from ..models.extraction import ExtractionTask as ET

    session = get_meta_session()
    try:
        rows = session.query(ET.source, ET.exec_settings).filter(ET.tenant_id == tenant_id).all()
    finally:
        session.close()
    out: set[str] = set()
    for source, exec_settings in rows:
        src = source if isinstance(source, dict) else {}
        if str(src.get("type") or "") != "crawl":
            continue
        if str(src.get("consume_mode") or "").strip().lower() != "landing":
            continue
        if is_batch_child(exec_settings):
            continue
        out.update(_crawl_source_ids(src))
    return out


def cleanup_expired_handoffs(tenant_id: str, days: int) -> tuple[int, int]:
    """删超期的联动事件。返回 (终局行数, 孤儿行数)。

    - **终局**（done / failed / cancelled）超过 `days` 天 ⇒ 删；
    - **挂着的**（pending / claimed）超过 `2×days` ⇒ 当孤儿删（消费方被删除/长期不运行）。
      ⚠️ 不按 `days` 删挂起行：那样「消费侧还没上线」期间的事件会被自己清掉，
      而链路视图要能看见"有回执一直没人认领"。
    """
    from datetime import timedelta

    from sqlalchemy import delete

    if not days or days <= 0:
        return (0, 0)
    now = datetime.now()
    terminal_before = now - timedelta(days=int(days))
    orphan_before = now - timedelta(days=int(days) * 2)
    session = get_meta_session()
    try:
        # 兜底建表：全新库/未跑迁移时这条腿不能让每日清理抛异常
        _ensure_table()
        terminal = session.execute(
            delete(CrawlHandoff).where(
                CrawlHandoff.tenant_id == tenant_id,
                CrawlHandoff.status.in_(TERMINAL_STATUSES),
                CrawlHandoff.created_at < terminal_before,
            )
        ).rowcount or 0
        orphan = session.execute(
            delete(CrawlHandoff).where(
                CrawlHandoff.tenant_id == tenant_id,
                CrawlHandoff.status.in_(("pending", "claimed")),
                CrawlHandoff.created_at < orphan_before,
            )
        ).rowcount or 0
        session.commit()
        return (int(terminal), int(orphan))
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _iso(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S") if value else ""


def _row_dict(row: CrawlHandoff, task_name: str = "") -> dict:
    """回执的外部形状（界面直出）。

    🔴 `status` / `reason` **原样转出**：链路视图只做渲染，⛔ 不在这里改写成人话 ——
       前端与后端各造一套文案，两边必然漂移。
    """
    return {
        "id": int(row.id),
        "source_id": row.source_id or "",
        "source_name": row.source_name or "",
        "run_id": row.run_id or "",
        "snapshot_id": int(row.snapshot_id or 0),
        "target_table": row.target_table or "",
        "extraction_task_id": row.extraction_task_id or "",
        "extraction_task_name": task_name,
        "status": str(row.status or ""),
        "reason": row.reason or "",
        "attempts": int(row.attempts or 0),
        "rows_new": int(row.rows_new or 0),
        "rows_updated": int(row.rows_updated or 0),
        "rows_skipped": int(row.rows_skipped or 0),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "claimed_at": _iso(row.claimed_at),
        "finished_at": _iso(row.finished_at),
    }


def _task_name_map(tenant_id: str, task_ids) -> dict[str, str]:
    """回执 → 提取任务名（界面显示"哪个消费方"）。查不到给空串，不编名字。"""
    from ..models.extraction import ExtractionTask as ET

    ids = [str(t) for t in task_ids if t]
    if not ids:
        return {}
    session = get_meta_session()
    try:
        rows = session.query(ET.id, ET.name).filter(
            ET.tenant_id == tenant_id, ET.id.in_(ids)).all()
        return {str(tid): (name or "") for tid, name in rows}
    finally:
        session.close()


def list_run_handoffs(tenant_id: str, run_id: str) -> list[dict]:
    """某一趟 run 的全部下游回执（链路视图）。

    ⚠️ `run_id` 是字符串（连续任务 = 常驻父行 id），⛔ 不要按 int 比较。
    """
    _ensure_table()
    session = get_meta_session()
    try:
        rows = session.query(CrawlHandoff).filter(
            CrawlHandoff.tenant_id == tenant_id,
            CrawlHandoff.run_id == str(run_id),
        ).order_by(CrawlHandoff.id).all()
        names = _task_name_map(tenant_id, {r.extraction_task_id for r in rows})
        return [_row_dict(r, names.get(r.extraction_task_id, "")) for r in rows]
    finally:
        session.close()


def recent_by_task(tenant_id: str, source_id: str, *, per_task: int = 5,
                   scan: int = 500) -> dict[str, list[dict]]:
    """该采集源上每个消费任务最近 `per_task` 条回执（倒序）。

    只扫最近 `scan` 条：这是"迷你状态"面板，⛔ 不是历史报表 —— 全表扫会随 TTL 内
    数据量线性变慢，而面板上永远不会显示第 6 条。
    """
    _ensure_table()
    session = get_meta_session()
    try:
        rows = session.query(CrawlHandoff).filter(
            CrawlHandoff.tenant_id == tenant_id,
            CrawlHandoff.source_id == source_id,
        ).order_by(CrawlHandoff.id.desc()).limit(int(scan)).all()
    finally:
        session.close()
    out: dict[str, list[dict]] = {}
    for r in rows:
        bucket = out.setdefault(r.extraction_task_id or "", [])
        if len(bucket) < per_task:
            bucket.append(_row_dict(r))
    return out


#: 可重放的状态；`done` 另外要求显式 confirm（会覆盖结果表同 source_ref 的行）
REPLAYABLE_STATUSES = ("failed", "dropped", "cancelled")


def replay_handoff(tenant_id: str, handoff_id: int, *, confirm_done: bool = False) -> dict:
    """把一条回执置回 `pending`，交给下一 tick 重新认领。

    返回 `{ok, status, attempts, error}`；`error` ∈ not_found / in_flight /
    confirm_required / bad_status（路由据此映射 HTTP 码）。

    🔴 **attempts 不清零**：清空 = 无限重放，一个坏快照能被点成无限循环烧模型成本。
    """
    _ensure_table()
    session = get_meta_session()
    try:
        row = session.query(CrawlHandoff).filter(
            CrawlHandoff.tenant_id == tenant_id,
            CrawlHandoff.id == int(handoff_id),
        ).first()
        if row is None:
            return {"ok": False, "error": "not_found"}
        status = str(row.status or "")
        if status in ("pending", "claimed"):
            return {"ok": False, "error": "in_flight", "status": status}
        if status == "done" and not confirm_done:
            return {"ok": False, "error": "confirm_required", "status": status}
        if status != "done" and status not in REPLAYABLE_STATUSES:
            return {"ok": False, "error": "bad_status", "status": status}
        row.status = "pending"
        row.claimed_at = None
        row.finished_at = None
        row.claim_token = ""
        row.reason = ""
        row.updated_at = datetime.now()
        attempts = int(row.attempts or 0)
        session.commit()
        return {"ok": True, "status": "pending", "attempts": attempts}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def enqueue_handoffs(*, tenant_id: str, source: dict, run_id: str, snapshot_id: int | None,
                     target_table: str, datasource_id: str, write_stats: dict | None) -> int:
    """投递回执。返回**新写入**的事件条数（已存在的不重复写）。

    调用方必须包 try/except：**投递失败绝不能让抓取失败**（抓取已经成功、数据已经可读，
    联动是增量能力）。失败会以 WARN 落到 run 日志里。
    """
    rows_new = int((write_stats or {}).get("inserted") or 0)
    if rows_new <= 0:
        return 0  # 空增量 / 纯更新：不制造噪声，链路视图用 quality_flags 显示原因
    if not snapshot_id:
        # 没有快照就没有"这一趟"的精确指针（连续任务的 run_id 分不开轮次）⇒ 宁可不投递
        return 0
    sid = str(source.get("id") or "")
    consumers = landing_consumers(tenant_id, sid)
    if not consumers:
        return 0

    _ensure_table()
    now = datetime.now()
    written = 0
    session = get_meta_session()
    try:
        for c in consumers:
            exists = session.query(CrawlHandoff.id).filter(
                CrawlHandoff.tenant_id == tenant_id,
                CrawlHandoff.source_id == sid,
                CrawlHandoff.run_id == str(run_id)[:32],
                CrawlHandoff.snapshot_id == int(snapshot_id),
                CrawlHandoff.extraction_task_id == c["id"],
            ).first()
            if exists:
                continue
            session.add(CrawlHandoff(
                tenant_id=tenant_id,
                source_id=sid,
                source_name=str(source.get("name") or "")[:128],
                run_id=str(run_id)[:32],
                snapshot_id=int(snapshot_id),
                target_table=target_table or "",
                datasource_id=datasource_id or "",
                rows_new=rows_new,
                rows_updated=int((write_stats or {}).get("updated") or 0),
                rows_skipped=int((write_stats or {}).get("skipped") or 0),
                status="pending",
                extraction_task_id=c["id"],
                created_at=now,
                updated_at=now,
            ))
            written += 1
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return written
