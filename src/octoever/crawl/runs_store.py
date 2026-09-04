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
from ..models.crawl import CrawlRun

logger = logging.getLogger(__name__)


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
    }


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
        scheduled = False
        cur_n = int(row.retry_count or 0)
        if status == "error" and retry_policy and cur_n < int(retry_policy.get("max_retries", 0)):
            base = max(1, int(retry_policy.get("base_seconds", 120) or 120))
            cap = max(base, int(retry_policy.get("cap_seconds", 1800) or 1800))
            n = cur_n + 1
            row.retry_count = n
            row.next_retry_at = datetime.now() + timedelta(seconds=min(base * (2 ** (n - 1)), cap))
            scheduled = True
        else:
            row.next_retry_at = None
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


def _sum_fetched_today(tenant_id: str) -> int:
    """今天（本地自然日 00:00 起）该租户 crawl_runs.fetched 之和（配额用量口径）。"""
    from sqlalchemy import func
    start = datetime.combine(datetime.now().date(), dtime.min)
    session = get_meta_session()
    try:
        total = session.query(func.coalesce(func.sum(CrawlRun.fetched), 0)).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.started_at >= start,
        ).scalar()
        return int(total or 0)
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
    """
    from sqlalchemy import update

    cutoff = datetime.now() - timedelta(hours=max(1, int(stale_hours or 24)))
    session = get_meta_session()
    try:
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
        session.commit()
        return int(result.rowcount or 0)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def list_runs(tenant_id: str, source_id: str | None = None, page: int = 1,
              page_size: int = 20, status: str = "", time_range: str = "") -> tuple[list[dict], int]:
    """任务列表（started_at 倒序），支持分页 + 状态/时间过滤。返回 (items, total)。

    - page / page_size：分页（page_size 上限 500，服务端翻页，前端不再全量拉取）
    - status：running / success / error / cancelled（空 = 全部）
    - time_range：1h / 24h / 7d（按 started_at 最近 N 小时）或 YYYY-MM-DD（该自然日，空 = 全部）
    """
    session = get_meta_session()
    try:
        q = session.query(CrawlRun).filter(CrawlRun.tenant_id == tenant_id)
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
        total = q.count()
        page = max(1, int(page))
        page_size = max(1, min(int(page_size), 500))
        rows = q.order_by(CrawlRun.started_at.desc(), CrawlRun.id.desc()).offset(
            (page - 1) * page_size
        ).limit(page_size).all()
        return [_row_to_dict(r) for r in rows], total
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
