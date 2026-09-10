"""爬虫任务表 crawl_runs 读写 —— 持久化运行记录（任务历史页数据源）。

一次「立即抓取」（trigger=manual）或定时调度（trigger=schedule）对应一条任务行：
start_run 写 running 行，任务执行完 finish_run 回写状态/抓取数/产出/错误/落库目标。
与 crawl_versions 同走 meta 库 get_meta_session 模式，append-only 无界历史独立建表。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, time as dtime, timedelta

from ..models.base import get_meta_session
from ..models.crawl import CrawlRound, CrawlRun, CrawlSeen

logger = logging.getLogger(__name__)

# 保留名：持续任务内部键（不入轮次账本数据列；保留列/版本合并时也按此过滤）
_CONTINUOUS_RESERVED = frozenset({"ref", "source_ref", "task_id", "id", "index",
                                  "_crawled_at", "_title", "_url"})


def _parse_failed(raw: str) -> list:
    """失败 URL 样本：Text 列存 JSON 字符串，读回解析为 [{url, reason}]（容错空/损坏）。"""
    if not raw:
        return []
    try:
        arr = json.loads(raw)
        return arr if isinstance(arr, list) else []
    except Exception:
        logger.warning("crawl_runs.failed_urls JSON 解析失败，已忽略")
        return []


def _parse_json_obj(raw: str | None) -> dict:
    """quality_flags：Text 列存 JSON 字符串，读回解析为 dict（容错空/损坏）。"""
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        logger.warning("crawl_runs.quality_flags JSON 解析失败，已忽略")
        return {}


def _row_to_dict(r: CrawlRun) -> dict:
    return {
        "id": r.id,
        "tenant_id": r.tenant_id,
        "source_id": r.source_id,
        "source_name": r.source_name,
        "status": r.status,
        "trigger": r.trigger,
        "started_at": str(r.started_at) if r.started_at else "",
        "finished_at": str(r.finished_at) if r.finished_at else "",
        "fetched": r.fetched or 0,
        "produced": r.produced or 0,
        "error": r.error or "",
        "target_table": r.target_table or "",
        "datasource_id": r.datasource_id or "",
        "failed_urls": _parse_failed(r.failed_urls or ""),
        "retry_count": int(r.retry_count or 0),
        "next_retry_at": str(r.next_retry_at) if r.next_retry_at else "",
        "quality_flags": _parse_json_obj(getattr(r, "quality_flags", "") or ""),
        # 真·单行持续任务：continuous=1 常驻父行 + 已并轮次（rounds）。manual 行恒 False/0。
        "continuous": bool(getattr(r, "continuous", None) or 0),
        "rounds": int(getattr(r, "rounds", None) or 0),
    }


def _round_to_dict(r: CrawlRound) -> dict:
    """轮次账本行 → occurrence dict（形状对齐 crawl_runs 行，供 occurrences 消费方/前端复用）。"""
    return {
        "id": r.id,
        "tenant_id": r.tenant_id,
        "source_id": r.source_id,
        "source_name": r.source_name,
        "status": r.status,
        "trigger": r.trigger,
        "started_at": str(r.started_at) if r.started_at else "",
        "finished_at": str(r.finished_at) if r.finished_at else "",
        "fetched": r.fetched or 0,
        "produced": r.produced or 0,
        "error": r.error or "",
        "target_table": r.target_table or "",
        "datasource_id": r.datasource_id or "",
        "failed_urls": _parse_failed(r.failed_urls or ""),
        "retry_count": 0,  # 账本轮无重试语义（重试布防在父行单行）
        "next_retry_at": "",
        "quality_flags": _parse_json_obj(getattr(r, "quality_flags", "") or ""),
        "continuous": False,
        "rounds": int(r.round_no or 0),
        "round_of": int(r.run_id or 0),  # 所属连续父行 id（普通 crawl_runs 行无此键）
        "round_no": int(r.round_no or 0),
    }


def _apply_retry_schedule(status: str, cur_retry_count: int, retry_policy: dict | None):
    """失败自动重试退避布防（finish_run 与 finish_continuous_round 共用同段逻辑）。

    status=error 且 retry_policy 且 累计 < max 时：退避 = now + min(base*2^(n-1), cap)，
    返回 (new_count, next_at|None, scheduled)。与 config 的跨行链式上限语义一致——
    持续任务在单行上累加 retry_count，同样受 crawl_retry_max_retries 全局约束。
    """
    scheduled = False
    new_count = int(cur_retry_count or 0)
    next_at = None
    if status == "error" and retry_policy and new_count < int(retry_policy.get("max_retries", 0)):
        base = max(1, int(retry_policy.get("base_seconds", 120) or 120))
        cap = max(base, int(retry_policy.get("cap_seconds", 1800) or 1800))
        n = new_count + 1
        new_count = n
        next_at = datetime.now() + timedelta(seconds=min(base * (2 ** (n - 1)), cap))
        scheduled = True
    return new_count, next_at, scheduled


def start_run(tenant_id: str, source_id: str, source_name: str, trigger: str,
              retry_count: int = 0, reserve_fetched: int = 0) -> int:
    """写一条 running 任务行，返回 run_id（作为版本快照的 task_id 血缘键）。

    `retry_count`：重试链继承的已累计尝试数（调度重试阶段把 claim 到的原行计数值传进来，
    使 max_retries 成为跨行全局上限，而不是每行重置）。
    `reserve_fetched`：配额原子预留（B7）——把运行预算预写进 fetched 列，使 `_sum_fetched_today`
    在运行期间即包含本行占坑，后续并发启动的源看到剩余额度被占用；finish_run 按实际抓取量
    回写覆盖，差额（未用完的预留）随之释放。None = 未启用配额/抢锁失败，不预留（fetched=0）。
    """
    session = get_meta_session()
    try:
        run = CrawlRun(
            tenant_id=tenant_id,
            source_id=source_id,
            source_name=(source_name or "")[:128],
            status="running",
            trigger=(trigger or "manual")[:20],
            started_at=datetime.now(),
            finished_at=None,
            fetched=max(0, int(reserve_fetched or 0)),
            produced=0,
            error="",
            target_table="",
            datasource_id="",
            retry_count=int(retry_count or 0),
            next_retry_at=None,
        )
        session.add(run)
        session.commit()
        session.refresh(run)
        return run.id
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def finish_run(run_id: int, *, status: str, fetched: int, produced: int,
               error: str = "", target_table: str = "", datasource_id: str = "",
               failed_urls: list | None = None,
               quality_flags: str = "",
               retry_policy: dict | None = None) -> dict:
    """任务执行完毕回写：状态/抓取/产出/错误/落库目标 + finished_at。

    `failed_urls`：失败 URL 样本 `[{url, reason}]`，JSON 序列化存 Text 列。
    `retry_policy`：`{"max_retries","base_seconds","cap_seconds"}` —— 仅当本次
    `status=="error"` 且 `retry_count < max_retries` 时布防下一次重试（`next_retry_at =
    now + min(base*2^(n-1), cap)` 并 `retry_count += 1`），否则置终局（next_retry_at=None）。
    返回 `{"scheduled": bool, "retry_count": int, "next_retry_at": str}`，调用方据此决定
    是否发终局失败告警（scheduled=True 说明会自动重试，不发，避免瞬时失败骚扰）。
    """
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(CrawlRun.id == run_id).first()
        if row is None:
            return {"scheduled": False, "retry_count": 0, "next_retry_at": ""}
        row.status = (status or "success")[:20]
        row.finished_at = datetime.now()
        row.fetched = int(fetched or 0)
        row.produced = int(produced or 0)
        row.error = (error or "")[:2000]
        row.target_table = (target_table or "")[:128]
        row.datasource_id = (datasource_id or "")[:64]
        row.failed_urls = json.dumps(failed_urls or [], ensure_ascii=False)[:8000]
        if quality_flags:
            row.quality_flags = (quality_flags or "")[:4000]
        # 失败自动重试布防（与终局判定同一次 commit，防「终端错误但未布防」的半态）
        new_count, next_at, scheduled = _apply_retry_schedule(status, row.retry_count, retry_policy)
        row.retry_count = new_count
        row.next_retry_at = next_at
        session.commit()
        return {
            "scheduled": scheduled,
            "retry_count": int(row.retry_count or 0),
            "next_retry_at": str(row.next_retry_at) if row.next_retry_at else "",
        }
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def update_run_delivery(run_id: int, *, target_table: str, datasource_id: str) -> bool:
    """跑后推送落库成功 → 回填该 run 行的落库目标（target_table/datasource_id）。

    原本只有 finish_run 写这两列；投放可选化后，mode=none/file 的 run 收尾时为空串
    （未落库），用户跑后经 deliver/db 推送成功再回填。只改两列，不动状态/时间戳。
    """
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(CrawlRun.id == run_id).first()
        if row is None:
            return False
        row.target_table = (target_table or "")[:128]
        row.datasource_id = (datasource_id or "")[:64]
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ── 真·单行持续任务（2026-09-05）：常驻父行 + 轮次账本 ──


def find_continuous_run(tenant_id: str, source_id: str) -> dict | None:
    """该源最近一条 continuous=1 常驻父行（无 → None）。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.source_id == source_id,
            CrawlRun.continuous == 1,
        ).order_by(CrawlRun.started_at.desc()).first()
        return _row_to_dict(row) if row else None
    finally:
        session.close()


def start_continuous_round(tenant_id: str, source_id: str, source_name: str, *,
                           trigger: str = "schedule", reserve_fetched: int = 0) -> dict:
    """开启一轮持续任务执行：find-or-create 常驻父行 + 同事务插轮次账本行。

    返回 {"run_id","round_id","round_no"}。父行 fetched/produced 是**累计值**，本函数
    **不改它们**；配额 reserve 占坑写进账本行 fetched（收尾覆盖实际），绝不污染累计。

    守卫（都抛 RuntimeError，调度器 catch 转 due_skipped / 路由转 409）：
    - 父行 running & finished_at IS NULL → 活跃轮正在进行（正常应被 find_active_run 提前挡）；
    - 父行 resting=error 且 next_retry_at 未清（自动重试已布防/尚待 claim）→ 普通调度轮不得抢
      （重试 claim 原子置 NULL 后才放行复用，宁可让重试先收尾，避免双轮抢同一父行）。
    """
    now = datetime.now()
    session = get_meta_session()
    try:
        parent = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.source_id == source_id,
            CrawlRun.continuous == 1,
        ).order_by(CrawlRun.started_at.desc()).first()
        if parent is None:
            parent = CrawlRun(
                tenant_id=tenant_id, source_id=source_id,
                source_name=(source_name or "")[:128],
                status="running", trigger=(trigger or "schedule")[:20],
                started_at=now, finished_at=None,
                fetched=0, produced=0, error="", target_table="", datasource_id="",
                retry_count=0, next_retry_at=None,
                continuous=1, rounds=0,
            )
            session.add(parent)
            session.flush()  # 取 parent.id
        else:
            if parent.status == "running" and parent.finished_at is None:
                raise RuntimeError("该采集源正在抓取中，请稍候")
            if parent.status == "error" and parent.next_retry_at is not None:
                raise RuntimeError("该采集源失败自动重试排期中，本轮调度先跳过")
            # resting → 翻活跃轮：仅刷 status/时间，**累计 fetched/produced 保持不动**
            parent.status = "running"
            parent.started_at = now
            parent.finished_at = None
        round_no = int(parent.rounds or 0) + 1
        round_row = CrawlRound(
            tenant_id=tenant_id, run_id=parent.id, source_id=source_id,
            source_name=(source_name or "")[:128], round_no=round_no,
            trigger=(trigger or "schedule")[:20], status="running",
            started_at=now, finished_at=None,
            fetched=max(0, int(reserve_fetched or 0)), produced=0,
            error="", target_table="", datasource_id="",
        )
        session.add(round_row)
        session.commit()
        return {"run_id": parent.id, "round_id": round_row.id, "round_no": round_no}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def finish_continuous_round(run_id: int, round_id: int, *, status: str, fetched: int,
                            produced: int, error: str = "", target_table: str = "",
                            datasource_id: str = "", failed_urls: list | None = None,
                            quality_flags: str = "",
                            retry_policy: dict | None = None) -> dict:
    """一轮持续任务收尾：账本行回写终局 + 父行累加/刷新（同一 commit）。

    父行：rounds+1、fetched/produced 累加本轮、status/时间/error/failed_urls/quality_flags/
    target_table/datasource_id 覆盖为最近一轮；失败自动重试布防在**父行单行上累加**
    retry_count（helper 同段逻辑，不再另开行）。返回 finish_run 同形
    {"scheduled","retry_count","next_retry_at"}（调度器/告警分支复用）。
    """
    session = get_meta_session()
    try:
        round_row = session.query(CrawlRound).filter(
            CrawlRound.id == round_id, CrawlRound.run_id == run_id).first()
        if round_row is None:
            return {"scheduled": False, "retry_count": 0, "next_retry_at": ""}
        now = datetime.now()
        round_row.status = (status or "success")[:20]
        round_row.finished_at = now
        round_row.fetched = int(fetched or 0)
        round_row.produced = int(produced or 0)
        round_row.error = (error or "")[:2000]
        round_row.target_table = (target_table or "")[:128]
        round_row.datasource_id = (datasource_id or "")[:64]
        round_row.failed_urls = json.dumps(failed_urls or [], ensure_ascii=False)[:8000]
        if quality_flags:
            round_row.quality_flags = (quality_flags or "")[:4000]

        parent = session.query(CrawlRun).filter(CrawlRun.id == run_id).first()
        if parent is None:
            session.commit()
            return {"scheduled": False, "retry_count": 0, "next_retry_at": ""}
        parent.rounds = int(parent.rounds or 0) + 1
        parent.fetched = int(parent.fetched or 0) + int(fetched or 0)
        parent.produced = int(parent.produced or 0) + int(produced or 0)
        parent.status = (status or "success")[:20]
        parent.started_at = parent.started_at or now  # 保持本轮开始（建行时已置）
        parent.finished_at = now
        parent.error = (error or "")[:2000]
        parent.target_table = (target_table or "")[:128]
        parent.datasource_id = (datasource_id or "")[:64]
        parent.failed_urls = json.dumps(failed_urls or [], ensure_ascii=False)[:8000]
        if quality_flags:
            parent.quality_flags = (quality_flags or "")[:4000]
        new_count, next_at, scheduled = _apply_retry_schedule(status, parent.retry_count,
                                                              retry_policy)
        parent.retry_count = new_count
        parent.next_retry_at = next_at
        session.commit()
        return {
            "scheduled": scheduled,
            "retry_count": int(parent.retry_count or 0),
            "next_retry_at": str(parent.next_retry_at) if parent.next_retry_at else "",
        }
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def fail_continuous_run(run_id: int, reason: str) -> bool:
    """把运行超时/崩溃残留的连续父行标失效（父行 error+finished），并级联其 running 账本行。

    对齐手动语义（launch_run 对超期 active run 调 finish_run 标失效后再放行新轮）。
    """
    session = get_meta_session()
    try:
        parent = session.query(CrawlRun).filter(CrawlRun.id == run_id).first()
        if parent is None or parent.continuous != 1:
            return False
        if parent.status == "running" and parent.finished_at is None:
            parent.status = "error"
            parent.finished_at = datetime.now()
            parent.error = (reason or "")[:2000]
        # 级联：该 run_id 下仍未收尾的账本行同标 error（崩溃残留 round）
        from sqlalchemy import update
        session.execute(
            update(CrawlRound)
            .where(CrawlRound.run_id == run_id,
                   CrawlRound.status == "running",
                   CrawlRound.finished_at.is_(None))
            .values(status="error", finished_at=datetime.now(),
                    error=(reason or "")[:2000])
        )
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _sum_fetched_today(tenant_id: str) -> int:
    """今天（本地自然日 00:00 起）该租户抓取用量（配额口径）= occurrences 的 fetched 之和。

    occurrences = continuous=0 的 crawl_runs 行 ∪ crawl_run_rounds 账本全部行 —— 持续任务
    父行（continuous=1）是**累计行不是 occurrence**，其 fetched 是历史累计，绝不能计入今日
    配额（否则每天 08:00 跑完后今日用量会虚高到历史总量）。账本轮在开始时带 reserve 占坑、
    收尾覆盖实际（与旧 start_run 预留在 fetched 占坑的语义一致，只是搬到账本）。
    """
    from sqlalchemy import func, or_

    start = datetime.combine(datetime.now().date(), dtime.min)
    session = get_meta_session()
    try:
        plain = session.query(func.coalesce(func.sum(CrawlRun.fetched), 0)).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.started_at >= start,
            or_(CrawlRun.continuous.is_(None), CrawlRun.continuous != 1),
        ).scalar()
        rounds = session.query(func.coalesce(func.sum(CrawlRound.fetched), 0)).filter(
            CrawlRound.tenant_id == tenant_id,
            CrawlRound.started_at >= start,
        ).scalar()
        return int(plain or 0) + int(rounds or 0)
    finally:
        session.close()


# ── 失败自动重试（P0 生产加固） ──

_RETRY_NON_RETRYABLE_MARKERS = ("配额", "QuotaExceeded", "不存在", "未启用", "非法", "ValueError", "反爬")


def is_retryable_error(error: str, trigger: str) -> bool:
    """判定失败是否值得自动重试：仅定时触发的运行，且错误不含配置/配额类终局标记。

    瞬时网络/解析类失败（ConnectError、超时、5xx、选择器命中后解析异常等）→ True；
    Quota/配置错误/源不存在 等 → False（重试不会解决，避免空耗配额）。
    """
    if (trigger or "").strip() not in ("schedule", "schedule_retry"):
        return False
    if not error:
        return False
    return not any(m in error for m in _RETRY_NON_RETRYABLE_MARKERS)


def find_active_run(tenant_id: str, source_id: str) -> dict | None:
    """该源最近一条仍在 running 的任务行（跨进程单飞 DB 侧检查 / 崩溃恢复依据）。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.source_id == source_id,
            CrawlRun.status == "running",
            CrawlRun.finished_at.is_(None),
        ).order_by(CrawlRun.started_at.desc()).first()
        return _row_to_dict(row) if row else None
    finally:
        session.close()


def list_due_retries(tenant_id: str, now: datetime | None = None, limit: int = 20) -> list[dict]:
    """到期的失败重试行（调度器重试阶段每 tick 扫描）。"""
    now = now or datetime.now()
    session = get_meta_session()
    try:
        rows = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.status == "error",
            CrawlRun.next_retry_at.isnot(None),
            CrawlRun.next_retry_at <= now,
        ).order_by(CrawlRun.next_retry_at.asc()).limit(max(1, min(int(limit), 100))).all()
        return [_row_to_dict(r) for r in rows]
    finally:
        session.close()


def claim_due_retry(run_id: int) -> bool:
    """原子捞起到期重试：仅当仍是 error 且 next_retry_at 到期才置 NULL，防多实例重复捞起。

    单条 UPDATE 在 MySQL/SQLite 都是原子语句 —— 谁 rowcount==1 谁 launch，其余竞争方拿 False。
    """
    from sqlalchemy import update

    now = datetime.now()
    session = get_meta_session()
    try:
        result = session.execute(
            update(CrawlRun)
            .where(
                CrawlRun.id == run_id,
                CrawlRun.status == "error",
                CrawlRun.next_retry_at.isnot(None),
                CrawlRun.next_retry_at <= now,
            )
            .values(next_retry_at=None)
        )
        session.commit()
        return bool(result.rowcount == 1)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reschedule_retry(run_id: int, when: datetime) -> bool:
    """把已 claim 的重试行重新排期（配额拦截等场景恢复，避免静默丢重试）。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(CrawlRun.id == run_id).first()
        if row is None:
            return False
        row.next_retry_at = when
        session.commit()
        return True
    finally:
        session.close()


def mark_stale_runs(tenant_id: str, stale_hours: int, exclude_run_ids: set[int] | None = None) -> int:
    """清扫崩溃残留的 running 行（>stale_hours 且非本进程正跑）→ 标记 error，释放单飞占位。

    `exclude_run_ids`：本进程 `_run_state` 里仍在跑的任务 id，长抓取不能被误杀。
    跨实例场景 >stale_hours 的远实例运行被标记失效是预期的崩溃恢复语义。
    continuous=1 父行被标失效时，**级联**其 run_id 下 running 账本轮同标 error
    （父行与账本一致，避免账本悬挂 running 计入统计）。
    """
    from sqlalchemy import update

    cutoff = datetime.now() - timedelta(hours=max(1, int(stale_hours or 24)))
    session = get_meta_session()
    try:
        # 先取受影响 continuous 父行 id（级联账本用）
        query = session.query(CrawlRun.id).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.status == "running",
            CrawlRun.finished_at.is_(None),
            CrawlRun.started_at < cutoff,
            CrawlRun.continuous == 1,
        )
        if exclude_run_ids:
            query = query.filter(CrawlRun.id.notin_(exclude_run_ids))
        continuous_ids = [r[0] for r in query.all()]
        q = update(CrawlRun).where(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.status == "running",
            CrawlRun.finished_at.is_(None),
            CrawlRun.started_at < cutoff,
        ).values(status="error", finished_at=datetime.now(),
                 error="运行超时被标记为失效（进程可能已崩溃）")
        if exclude_run_ids:
            q = q.where(CrawlRun.id.notin_(exclude_run_ids))
        result = session.execute(q)
        if continuous_ids:
            session.execute(
                update(CrawlRound)
                .where(CrawlRound.run_id.in_(continuous_ids),
                       CrawlRound.status == "running",
                       CrawlRound.finished_at.is_(None))
                .values(status="error", finished_at=datetime.now(),
                        error="运行超时被标记为失效（进程可能已崩溃）")
            )
        session.commit()
        return int(result.rowcount or 0)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _apply_run_filters(q, source_id: str | None, status: str, time_range: str):
    """list_runs / sum_runs 共用的过滤谓词（source_id + status + time_range），避免口径漂移。"""
    if source_id:
        q = q.filter(CrawlRun.source_id == source_id)
    if status:
        q = q.filter(CrawlRun.status == status)
    if time_range:
        hours = {"1h": 1, "24h": 24, "7d": 7 * 24}.get(time_range)
        if hours:
            q = q.filter(CrawlRun.started_at >= datetime.now() - timedelta(hours=hours))
        elif len(time_range) == 10 and time_range[4:5] == "-" and time_range[7:8] == "-":
            # 任务页热力图下钻：time=YYYY-MM-DD → 该自然日 [00:00, 次日 00:00)（与 presets 同本地时区口径）
            try:
                day = datetime.strptime(time_range, "%Y-%m-%d")
            except ValueError:
                day = None
            if day:
                q = q.filter(CrawlRun.started_at >= day,
                             CrawlRun.started_at < day + timedelta(days=1))
    return q


def list_runs(tenant_id: str, source_id: str | None = None, page: int = 1,
              page_size: int = 20, status: str = "", time_range: str = "") -> tuple[list[dict], int]:
    """任务列表（started_at 倒序），支持分页 + 状态/时间过滤。返回 (items, total)。

    - page / page_size：分页（page_size 上限 500，服务端翻页，前端不再全量拉取）
    - status：running / success / partial / empty / error / cancelled / paused（空 = 全部）
    - time_range：1h / 24h / 7d（按 started_at 最近 N 小时）或 YYYY-MM-DD（该自然日，空 = 全部）
    """
    session = get_meta_session()
    try:
        q = session.query(CrawlRun).filter(CrawlRun.tenant_id == tenant_id)
        q = _apply_run_filters(q, source_id, status, time_range)
        total = q.count()
        page = max(1, int(page))
        page_size = max(1, min(int(page_size), 500))
        rows = q.order_by(CrawlRun.started_at.desc(), CrawlRun.id.desc()).offset(
            (page - 1) * page_size
        ).limit(page_size).all()
        return [_row_to_dict(r) for r in rows], total
    finally:
        session.close()


def sum_runs(tenant_id: str, source_id: str | None = None, status: str = "",
             time_range: str = "") -> tuple[int, int]:
    """与 list_runs 同一过滤下的全量求和（fetched 抓取页 / produced 产出条）。

    供任务历史工具栏汇总——数字对整段筛序统计，不随分页截断；与列表逐行累加口径一致
    （含持续父行的多轮累计，不含账本轮单行，同 list_runs 的 parent-row 视图）。
    """
    from sqlalchemy import func

    session = get_meta_session()
    try:
        q = (session.query(func.coalesce(func.sum(CrawlRun.fetched), 0),
                           func.coalesce(func.sum(CrawlRun.produced), 0))
             .filter(CrawlRun.tenant_id == tenant_id))
        q = _apply_run_filters(q, source_id, status, time_range)
        fetched, produced = q.one()
        return int(fetched or 0), int(produced or 0)
    finally:
        session.close()


def list_occurrences(tenant_id: str, source_id: str | None = None, page: int = 1,
                     page_size: int = 20, status: str = "", time_range: str = "") -> tuple[list[dict], int]:
    """occurrences 列表（started_at 倒序）：非 continuous crawl_runs 行 ∪ 账本 crawl_run_rounds 全部行。

    持续任务父行（continuous=1，累计行）**不是 occurrence**，不在此列——它代表"一条持续任务"
    而非一次执行；一次执行 = manual/历史 schedule 行 或 持续任务的一轮（账本行）。账本行形状对齐
    crawl_runs 行（多 round_of 指向所属父行）。供近期事件线/热力图/按源明细（view=runs）消费。

    **分页下推**：两表各按 (started_at DESC, id DESC) 取 top-N（N = 页尾下标 = (page-1)*size+size），
    内存合并后切页 —— 不再把全量历史 `.all()` 回来再排（旧实现的开销随历史总量增长，而调用方
    view=runs 是按 2s 轮询的）。正确性：并集的 top-N 只可能来自各表自身的 top-N（若 x 属并集
    top-N 且在 A 表，则排在 x 前的并集元素不足 N 个，故 A 表内排在 x 前的也不足 N 个），故两侧
    截断不改变前 N 名；合并仍用同一 key、同一拼接顺序（runs 在前、rounds 在后）+ Python stable sort
    → 页内结果与旧全量实现逐行一致。total 改两侧 COUNT 相加（不再靠 len(items)）。
    started_at 可空：SQL 的 DESC 把 NULL 排最后（SQLite/MySQL 均视 NULL 最小），_row_to_dict 落 ""，
    而 "" 也小于任何日期串 → 两侧口径一致，不引入顺序漂移。
    """
    from sqlalchemy import or_

    def _decorate(q, model):
        if source_id:
            q = q.filter(model.source_id == source_id)
        if status:
            q = q.filter(model.status == status)
        if time_range:
            hours = {"1h": 1, "24h": 24, "7d": 7 * 24}.get(time_range)
            if hours:
                q = q.filter(model.started_at >= datetime.now() - timedelta(hours=hours))
            elif len(time_range) == 10 and time_range[4:5] == "-" and time_range[7:8] == "-":
                # 热力图下钻：time=YYYY-MM-DD → 该自然日 [00:00, 次日 00:00)
                try:
                    day = datetime.strptime(time_range, "%Y-%m-%d")
                except ValueError:
                    day = None
                if day:
                    q = q.filter(model.started_at >= day,
                                 model.started_at < day + timedelta(days=1))
        return q

    session = get_meta_session()
    try:
        page = max(1, int(page))
        page_size = max(1, min(int(page_size), 500))
        start = (page - 1) * page_size
        need = start + page_size  # 页尾下标：两侧各取这么多条即足够定出本页

        q = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            or_(CrawlRun.continuous.is_(None), CrawlRun.continuous != 1))
        q = _decorate(q, CrawlRun)
        total = q.count()
        run_rows = (q.order_by(CrawlRun.started_at.desc(), CrawlRun.id.desc())
                    .limit(need).all())

        q2 = session.query(CrawlRound).filter(CrawlRound.tenant_id == tenant_id)
        q2 = _decorate(q2, CrawlRound)
        total += q2.count()
        round_rows = (q2.order_by(CrawlRound.started_at.desc(), CrawlRound.id.desc())
                      .limit(need).all())

        # 时间倒排；同刻按 id 倒排（run 行 id 与账本行 id 都是 int，稳定同构）。
        # runs 在前 + stable sort → 同刻同 id 时与旧实现一致仍是 runs 行在先。
        items = [_row_to_dict(r) for r in run_rows] + [_round_to_dict(r) for r in round_rows]
        items.sort(key=lambda x: (x["started_at"], x["id"]), reverse=True)
        return items[start:start + page_size], total
    finally:
        session.close()


def delete_runs(tenant_id: str, ids: list) -> dict:
    """批量删除任务历史行（crawl_runs，append-only 台账清理）+ **级联清理该任务的留存快照 / 导出产物**。

    删掉的东西：
    - `crawl_runs` 记录行本身（持续父行另级联删其轮次账本 crawl_run_rounds）；
    - **留存快照** `crawl_versions`（`task_id = str(run_id)` 精确定位）—— 见
      `versioning.delete_snapshots_for_runs`。注意连带后果：源档案「版本」页、NL2SQL
      **as-of 时间回溯**点（`latest_snapshot_before`）、`output.mode=none` 的导出兜底都会少掉
      这些版本 —— 用户已确认「删任务要同步删快照」；
    - **导出产物文件** `data/{tenant}/crawl_export/{run_id}_{date}.{csv,xlsx}`（文件名前缀即
      run_id，精确归属）。
    **不动的**：已落库的**业务表数据**（属业务库，与任务台账无关）；抓取**原始 HTML**
    （按「源 + 日期 + URL hash」存，跨任务共享且同日同 URL 覆盖，**无法按 run 归属** —— 只由
    `raw_retention_days` TTL 与删源联动清理，见 engine.cleanup_expired_raw）。

    运行中的行跳过不删（runner 收尾仍需回写该行，删了会静默丢状态）。**在用的持续任务父行**
    （其源仍 approved+enabled）计入 `skipped_continuous` 跳过不删——持续任务正被调度，先停用/删源
    再清理。不存在/非本租户 id 幂等忽略。

    级联清理在 crawl_runs 行**提交删除之后**执行，且各自失败只记警告不抛（留孤儿快照/文件无害，
    TTL 会兜底；不能让"行已删掉"的删除操作反过来报失败）。
    返回 {deleted, skipped_running, skipped_continuous, snapshots, artifacts}。
    """
    try:
        ids = [int(i) for i in (ids or []) if int(i) > 0]
    except (TypeError, ValueError):
        return {"deleted": 0, "skipped_running": [], "skipped_continuous": [],
                "snapshots": 0, "artifacts": 0}
    if not ids:
        return {"deleted": 0, "skipped_running": [], "skipped_continuous": [],
                "snapshots": 0, "artifacts": 0}
    session = get_meta_session()
    try:
        rows = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.id.in_(ids),
        ).all()
        running = sorted(r.id for r in rows if r.status == "running")
        deletable: list[CrawlRun] = []
        skipped_continuous: list[int] = []
        for r in rows:
            if r.status == "running":
                continue
            if r.continuous == 1:
                if _source_still_active(tenant_id, r.source_id):
                    skipped_continuous.append(r.id)
                    continue
            deletable.append(r)
        for r in deletable:
            if r.continuous == 1:  # 级联删轮次账本
                session.query(CrawlRound).filter(CrawlRound.run_id == r.id).delete()
            session.delete(r)
        session.commit()
        deleted_ids = [r.id for r in deletable]
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 行已删定，再做不可归属回滚的清理（懒 import 避免模块循环）
    snapshots = artifacts_removed = 0
    if deleted_ids:
        try:
            from .versioning import delete_snapshots_for_runs
            snapshots = delete_snapshots_for_runs(tenant_id, deleted_ids)
        except Exception:
            logger.warning("任务留存快照级联删除异常: tenant=%s", tenant_id, exc_info=True)
        try:
            from .artifacts import remove_run_artifacts
            artifacts_removed = remove_run_artifacts(tenant_id, deleted_ids)
        except Exception:
            logger.warning("任务导出产物级联删除异常: tenant=%s", tenant_id, exc_info=True)
    return {"deleted": len(deleted_ids), "skipped_running": running,
            "skipped_continuous": skipped_continuous,
            "snapshots": snapshots, "artifacts": artifacts_removed}


def _source_still_active(tenant_id: str, source_id: str) -> bool:
    """源仍在 approved+enabled（持续任务在用判定）。懒 import 避免模块循环。"""
    try:
        from .source_store import STATUS_APPROVED, get_crawl_source_store
        s = get_crawl_source_store().get(tenant_id, source_id)
        return bool(s and s.get("status") == STATUS_APPROVED and s.get("enabled"))
    except Exception:
        return True  # 读源失败时保守跳过删除（不误删在用任务）


def cleanup_expired_tasks(tenant_id: str, ttl_days: int) -> tuple[int, int, int]:
    """任务台账 TTL（B5-A①）：超期收尾的 crawl_runs / crawl_run_rounds / crawl_seen 清理。

    ttl_days<=0（默认）→ 关闭，原样返回 (0,0,0)。返回 (deleted_runs, deleted_rounds, deleted_seen)。

    口径（保守对齐 delete_runs / 增量语义，破坏性默认关）：
    - crawl_runs：删**非 running 且 finished_at 超期**的行。continuous=1 常驻父行其源仍在
      approved+enabled（在用持续任务）→ 保留父行（其 finished_at 每轮刷新，正常不会超期，
      保护覆盖「源在但站点暂停/静默 N 天」边界）；父行删除则级联删其轮次账本（防悬挂 running）。
    - crawl_run_rounds：删 **finished_at 超期**的轮次（含在用持续任务的旧轮——轮次账本是
      occurrence 台账，历史窗口收窄到 TTL，父行 rounds 累计计数不回溯，round_no 单调不受影响）。
      running 轮（finished_at IS NULL）不动，交由 stale 清扫/收尾路径处理。
    - crawl_seen：只删**源已不在 approved+enabled** 的残留基线（删源路径本身已 clear，此处兜底
      停用/未启用源的存量）。在用增量源的基线**绝不按时间裁剪**——first_seen_at 只在插入时写、
      从不在重抓时刷新，裁剪会让全站当新 URL 重抓、破坏增量语义。
    """
    if not ttl_days or int(ttl_days) <= 0:
        return (0, 0, 0)
    cutoff = datetime.now() - timedelta(days=int(ttl_days))  # noqa: DTZ005 库列朴素时间，与 finish_run 同口径
    session = get_meta_session()
    deleted_runs = deleted_rounds = deleted_seen = 0
    try:
        # 1) crawl_runs：超期收尾行；在用持续父行保留；父行删除级联账本
        # 注：paused（任务暂停）同样是 finished_at 非空的终局态 → 一并被 TTL 清走，
        # 保留期到点后行连同「继续」入口一起消失。**刻意不做特例**，与其它终局态一致。
        rows = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.status != "running",
            CrawlRun.finished_at.isnot(None),
            CrawlRun.finished_at < cutoff,
        ).all()
        cascade_run_ids: list[int] = []
        for r in rows:
            if r.continuous == 1 and _source_still_active(tenant_id, r.source_id):
                continue  # 在用持续任务父行：保留（防断连续血缘/轮次归属）
            if r.continuous == 1:
                cascade_run_ids.append(r.id)
            session.delete(r)
            deleted_runs += 1
        if cascade_run_ids:
            session.query(CrawlRound).filter(
                CrawlRound.run_id.in_(cascade_run_ids)).delete(synchronize_session=False)
        # 2) crawl_run_rounds：超期轮次独立裁剪（不依赖父行删除）
        deleted_rounds = int(
            session.query(CrawlRound).filter(
                CrawlRound.tenant_id == tenant_id,
                CrawlRound.finished_at.isnot(None),
                CrawlRound.finished_at < cutoff,
            ).delete(synchronize_session=False) or 0)
        # 3) crawl_seen：只清「源已停用/未启用」的残留基线
        active_ids: set[str] = set()
        try:
            from .source_store import STATUS_APPROVED, get_crawl_source_store
            for s in get_crawl_source_store().list(tenant_id):
                if s.get("status") == STATUS_APPROVED and s.get("enabled"):
                    active_ids.add(s.get("id", ""))
        except Exception:  # noqa: BLE001 读失败按「不裁剪」保守跳过，绝不误清在用基线
            logger.warning("B5-A① 读在用源集失败，跳过 crawl_seen TTL: tenant=%s", tenant_id)
            active_ids = {"__error__"}  # 哨兵：读失败则不裁剪（保守）
        if "__error__" not in active_ids:
            q_seen = session.query(CrawlSeen).filter(
                CrawlSeen.tenant_id == tenant_id,
                CrawlSeen.first_seen_at.isnot(None),
                CrawlSeen.first_seen_at < cutoff,
            )
            if active_ids:
                q_seen = q_seen.filter(CrawlSeen.source_id.notin_(active_ids))
            deleted_seen = int(q_seen.delete(synchronize_session=False) or 0)
        session.commit()
        return (deleted_runs, deleted_rounds, deleted_seen)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_run(tenant_id: str, run_id: int) -> dict | None:
    """任务详情。不存在 / 非本空间返回 None。"""
    session = get_meta_session()
    try:
        row = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.id == run_id,
        ).first()
        return _row_to_dict(row) if row else None
    finally:
        session.close()
