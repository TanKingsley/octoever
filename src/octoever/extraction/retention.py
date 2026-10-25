"""智能提取存储生命周期（B5-A④）——任务/结果台账 TTL + 自动结果表保留。

后台由 extraction/scheduler.py 的每日清理钩子触发（镜像 crawl scheduler 的 _maybe_cleanup
日闸）。两类清理都**破坏性默认关**（extraction_tasks_ttl_days=0 / extraction_auto_table_ttl_days
默认 30 天只管自动表，固定 target_table / 用户建的业务表绝不误删）：
- cleanup_expired_tasks：删超期收尾的 extraction_tasks + 级联 extraction_results / 审核记录；
  保留：running 任务、常驻定时父行（exec_settings.schedule_type != "once"，删了会断调度源）。
- cleanup_expired_auto_tables：对租户**每个可达落库引擎**（空间默认库 + datasource_store 全部
  数据源）扫 `extract_result_{YYYYMMDD}` **自动表**，日期早于保留窗口的 DROP。只认整名精确匹配
  `extract_result_` + 8 位日期，`extract_result_xxx`/用户自建表（固定 target_table 语义）不匹配不删。
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

#: 自动表名两代形态：`extract_result_{YYYYMMDD}`（老：当天所有任务共用）
#: 与 `extract_result_{YYYYMMDD}_{token}`（新：每个任务一张，token 由请求指纹派生）。
#: 🔴 后缀**必须**在这条正则里 —— 否则新形态的表永远不匹配 ⇒ **永不回收**，一天一天堆下去。
_AUTO_TABLE_RE = re.compile(r"^extract_result_(\d{8})(?:_[a-z0-9]{1,12})?$")


def cleanup_expired_tasks(tenant_id: str, ttl_days: int) -> dict:
    """删除超期收尾的 extraction_tasks（含级联 results/审核）。返回 {tasks, results}。

    ttl_days<=0（默认）→ 关闭。只删：
    - status != running（跑中的任务收尾仍需回写该行）；
    - exec_settings.schedule_type ∈ ("once", "", None) —— 常驻定时父行（daily/hourly/weekly/cron）
      是调度源，删了会让该定时任务消失，**永不参与 TTL**；
    - 且 finished_at 早于截止时间（无 finished_at 的 partial 等终局形态不删，保守）。
    """
    if not ttl_days or int(ttl_days) <= 0:
        return {"tasks": 0, "results": 0}
    cutoff = datetime.now() - timedelta(days=int(ttl_days))  # noqa: DTZ005 本地自然日口径
    from ..models.base import get_meta_session
    from ..models.extraction import ExtractionResult as ER
    from ..models.extraction import ExtractionTask as ET
    from .store import get_extraction_store

    store = get_extraction_store(tenant_id)
    session = get_meta_session()
    try:
        rows = session.query(ET.id, ET.exec_settings).filter(
            ET.tenant_id == tenant_id,
            ET.status != "running",
            ET.finished_at.isnot(None),
            ET.finished_at < cutoff,
        ).all()
        task_ids = []
        for tid, exec_settings_raw in rows:
            exec_s = exec_settings_raw or {}
            sched = (exec_s.get("schedule_type") or "").strip()
            if sched and sched != "once":
                continue  # 常驻定时父行：删了会断调度源，永不参与 TTL
            task_ids.append(tid)
        if not task_ids:
            return {"tasks": 0, "results": 0}
        results_n = session.query(ER).filter(
            ER.tenant_id == tenant_id,
            ER.task_id.in_(task_ids),
        ).delete(synchronize_session=False)
        session.query(ET).filter(
            ET.tenant_id == tenant_id,
            ET.id.in_(task_ids),
        ).delete(synchronize_session=False)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 内存缓存同步（bulk delete 不碰 ORM 对象）
    with store._lock:
        for tid in task_ids:
            store._tasks.pop(tid, None)

    # 审核记录级联（store.delete_task 同款：review_store 独立于 meta 任务表）
    review_n = 0
    for tid in task_ids:
        try:
            from ..review.store import get_review_store
            review_n += get_review_store(tenant_id).delete_records_by_task(tid) or 0
        except Exception as e:  # noqa: BLE001 单任务审核清理失败不阻断
            logger.warning("B5-A④ 清理审核记录失败: task=%s err=%s", tid, e)
    if task_ids:
        logger.info("B5-A④ 任务台账 TTL 清理: tenant=%s, days=%s, tasks=%s results=%s review=%s",
                    tenant_id, ttl_days, len(task_ids), results_n, review_n)
    return {"tasks": len(task_ids), "results": int(results_n or 0)}


def _iter_write_engines(tenant_id: str):
    """租户所有可达落库引擎：空间默认库 + datasource_store 全部数据源。

    engine_persist 的落库目标是 get_connector(tenant, exec_s.datasource_id)——即默认库或指定
    数据源；自动表可能出现在任一被用过的引擎里 → 全枚举。单个引擎连不上（宿主机不可达等）
    返回空，由调用方各自 try。
    """
    from ..db.tenant_connector import get_connector
    from ..utils.datasource_store import get_datasource_store

    seen: set[tuple] = set()
    # 空间默认库
    try:
        eng = get_connector(tenant_id).engine
        seen.add(eng.url)
        yield eng
    except Exception as e:  # noqa: BLE001 默认库连不上跳过
        logger.warning("B5-A④ 空间默认库引擎不可达（跳过自动表扫描）: tenant=%s err=%s", tenant_id, e)
    for item in get_datasource_store().list(tenant_id):
        ds_id = item.get("id")
        if not ds_id:
            continue
        try:
            eng = get_connector(tenant_id, ds_id).engine
        except Exception as e:  # noqa: BLE001
            logger.warning("B5-A④ 数据源引擎不可达（跳过）: tenant=%s ds=%s err=%s", tenant_id, ds_id, e)
            continue
        try:
            url = eng.url
        except Exception:  # noqa: BLE001 桩/坏引擎无 .url
            url = None
        if url in seen:
            continue  # 同库（默认即某数据源）不重复扫
        if url is not None:
            seen.add(url)
        yield eng


def cleanup_expired_auto_tables(tenant_id: str, ttl_days: int) -> int:
    """DROP 超期 `extract_result_{YYYYMMDD}` 自动表，返回删除张数。ttl_days<=0 → 关闭。"""
    if not ttl_days or int(ttl_days) <= 0:
        return 0
    import sqlalchemy as sa

    cutoff = (datetime.now() - timedelta(days=int(ttl_days))).date()  # noqa: DTZ005 本地自然日口径
    dropped = 0
    for engine in _iter_write_engines(tenant_id):
        try:
            inspector = sa.inspect(engine)
            tables = inspector.get_table_names()
        except Exception as e:  # noqa: BLE001 引擎连接失败跳过
            logger.warning("B5-A④ 扫描自动表失败（跳过该引擎）: tenant=%s err=%s", tenant_id, e)
            continue
        for name in tables:
            m = _AUTO_TABLE_RE.match(name)
            if not m:
                continue
            try:
                day = datetime.strptime(m.group(1), "%Y%m%d").date()  # noqa: DTZ007 纯日期无时区
            except ValueError:
                continue  # 非法日期段：不动（非标准自动表命名）
            if day >= cutoff:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(sa.text(f"DROP TABLE IF EXISTS {name}"))
                dropped += 1
                logger.info("B5-A④ DROP 超期自动表: tenant=%s table=%s (保留 %s 天)",
                            tenant_id, name, ttl_days)
            except Exception as e:  # noqa: BLE001 单表 DROP 失败不阻断
                logger.warning("B5-A④ DROP 自动表失败: tenant=%s table=%s err=%s", tenant_id, name, e)
    if dropped:
        logger.info("B5-A④ 自动表保留清理完成: tenant=%s, days=%s, dropped=%s", tenant_id, ttl_days, dropped)
    return dropped


def run_daily(tenant_id: str) -> dict:
    """extraction scheduler 每日清理入口：任务台账 TTL + 自动表保留。返回各项删除数。"""
    from ..config import settings

    out: dict = {"tasks": {}, "auto_tables": 0}
    if settings.extraction_tasks_ttl_days:
        try:
            out["tasks"] = cleanup_expired_tasks(tenant_id, settings.extraction_tasks_ttl_days)
        except Exception as e:  # noqa: BLE001 单块失败不阻断另一块
            logger.warning("B5-A④ 任务台账 TTL 清理失败: tenant=%s err=%s", tenant_id, e)
    if settings.extraction_auto_table_ttl_days:
        try:
            out["auto_tables"] = cleanup_expired_auto_tables(tenant_id, settings.extraction_auto_table_ttl_days)
        except Exception as e:  # noqa: BLE001
            logger.warning("B5-A④ 自动表保留清理失败: tenant=%s err=%s", tenant_id, e)
    return out
