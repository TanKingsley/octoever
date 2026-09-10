"""爬虫资源大盘 —— crawl_runs / crawl_versions / 原始 HTML 磁盘占用的只读聚合。

供「资源大盘」页展示：近 14 天每日抓取/产出序列 + 按源排行 + 存储/快照占用。
全部只读，不改写任何表。日期聚合用 func.date()，SQLite 返回字符串、MySQL 返回
date 对象，统一 str() 归一为 "YYYY-MM-DD"。
"""

from __future__ import annotations

import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import case, func, or_

from ..config import settings
from ..models.base import get_meta_session
from ..models.crawl import CrawlRound, CrawlRun, CrawlVersion

# occurrences = continuous=0 的 crawl_runs 行（manual + 历史 legacy schedule）∪ crawl_run_rounds
# 账本全部行。持续任务父行（continuous=1）是累计行**不是 occurrence**，不进日图/按源统计——
# 否则父行累计 fetched/produced/rounds 会双计。以下过滤谓词两处共用。
_OCC_RUN_FILTER = or_(CrawlRun.continuous.is_(None), CrawlRun.continuous != 1)

_DAILY_WINDOW = 14  # 近 14 天每日序列

# D3：目录扫描结果按路径缓存 60s。磁盘占用是慢变量，大盘每次请求全扫（rglob + stat）
# 在 data/{tenant} 变大时成倍放大开销；短 TTL 缓存足够准，避免 stat() 风暴。
_SCAN_TTL_SECONDS = 60
_SCAN_CACHE: dict[str, tuple[float, int]] = {}


def _raw_root(tenant_id: str) -> Path:
    """原始 HTML 根目录（与 engine._default_raw_root 同口径）：data/{tenant}/crawl_raw。"""
    return Path(settings.project_root) / "data" / tenant_id / "crawl_raw"


def _raw_bytes(tenant_id: str) -> int:
    """crawl_raw 目录下所有原始 HTML 文件字节数之和（含日期子目录）。"""
    return _dir_bytes(_raw_root(tenant_id))


def _dir_bytes(root: Path) -> int:
    """目录下所有文件字节数之和（rglob，含子目录；目录不存在返回 0）。

    D3：结果按解析后路径缓存 60s——大盘每次请求全扫（rglob + stat）开销随目录变大
    线性增长，缓存后慢变量显示足够准。
    """
    if not root.exists():
        return 0
    key = str(root)
    now = time.monotonic()
    hit = _SCAN_CACHE.get(key)
    if hit and now - hit[0] < _SCAN_TTL_SECONDS:
        return hit[1]
    total = 0
    for p in root.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            continue
    _SCAN_CACHE[key] = (now, total)
    return total


def _patrol_block() -> dict:
    """平台级巡检只读块：分区级磁盘用量（statvfs 语义正确，docker volume 场景准确）+ 预警阈值。

    磁盘是平台共享资源 → 不带 tenant；路径不可用（配错/容器内路径缺失）→ 全 0 + error 供前端兜底展示。
    """
    disk = {"total": 0, "used": 0, "free": 0, "pct": 0.0, "error": ""}
    try:
        target = str(Path(settings.crawl_disk_dir) if settings.crawl_disk_dir else Path(settings.project_root))
        du = shutil.disk_usage(target)
        disk.update({
            "total": du.total,
            "used": du.used,
            "free": du.free,
            "pct": round(du.used / du.total * 100, 1),
        })
    except OSError as e:
        disk["error"] = str(e)
    return {
        "disk": disk,
        "disk_warn_pct": settings.crawl_disk_warn_pct,
        "quota_warn_pct": settings.crawl_quota_warn_pct,
    }


def compute_usage(tenant_id: str, page: int = 1, page_size: int = 50) -> dict:
    """聚合资源大盘：{totals, daily, by_source, by_source_total, patrol}。

    D3：by_source 按 (page, page_size) 分页（不再 `[:50]` 静默截断），
    返回 by_source_total 供前端「共 N 源 / 查看全部」；page_size 钳制 [1, 1000]。
    """
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 1), 1000))
    session = get_meta_session()
    try:
        # ── 近 N 天每日序列（含今天，空天补 0）──
        today = datetime.now().date()
        start = today - timedelta(days=_DAILY_WINDOW - 1)
        day_map: dict[str, dict] = {}
        for i in range(_DAILY_WINDOW):
            d = (start + timedelta(days=i)).isoformat()
            day_map[d] = {"date": d, "runs": 0, "fetched": 0, "produced": 0,
                          "success": 0, "partial": 0, "empty": 0,
                          "error": 0, "cancelled": 0, "paused": 0}

        # 口径=occurrences：日图不把 continuous 父行累计当"当天发生"（否则每轮后日图虚增）。
        # 由 非 continuous crawl_runs 行（manual + 历史 legacy schedule）∪ 账本 crawl_run_rounds 两源按天相加。
        def _merge_day(rows: list) -> None:
            for r in rows:
                cell = day_map.get(str(r.d))
                if cell is None:
                    continue  # 窗口外行保守跳过
                cell["runs"] += int(r.runs or 0)
                cell["fetched"] += int(r.fetched or 0)
                cell["produced"] += int(r.produced or 0)
                cell["success"] += int(r.success or 0)
                cell["partial"] += int(r.partial or 0)
                cell["empty"] += int(r.empty or 0)
                cell["error"] += int(r.error or 0)
                cell["cancelled"] += int(r.cancelled or 0)
                cell["paused"] += int(r.paused or 0)

        def _day_select(model):
            return [
                func.date(model.started_at).label("d"),
                func.count(model.id).label("runs"),
                func.coalesce(func.sum(model.fetched), 0).label("fetched"),
                func.coalesce(func.sum(model.produced), 0).label("produced"),
                # 完成态按天聚合（running 不进这几者，口径=已完成执行）。
                # 不变式：success+partial+empty+error+cancelled+paused == runs（runs 计全部行）。
                # 各桶互不折叠：partial/empty 是 2026-09-10 新拆的采集成效态（部分采集/未采集到），
                # 折进 success 等于把「没抓到东西」谎报成「正常」；paused 同理不折进 cancelled。
                func.coalesce(func.sum(case((model.status == "success", 1), else_=0)), 0).label("success"),
                func.coalesce(func.sum(case((model.status == "partial", 1), else_=0)), 0).label("partial"),
                func.coalesce(func.sum(case((model.status == "empty", 1), else_=0)), 0).label("empty"),
                func.coalesce(func.sum(case((model.status == "error", 1), else_=0)), 0).label("error"),
                func.coalesce(func.sum(case((model.status == "cancelled", 1), else_=0)), 0).label("cancelled"),
                func.coalesce(func.sum(case((model.status == "paused", 1), else_=0)), 0).label("paused"),
            ]

        day_cut = datetime.combine(start, datetime.min.time())
        _merge_day(session.query(*_day_select(CrawlRun))
                   .filter(CrawlRun.tenant_id == tenant_id, _OCC_RUN_FILTER,
                           CrawlRun.started_at >= day_cut).group_by("d").all())
        _merge_day(session.query(*_day_select(CrawlRound))
                   .filter(CrawlRound.tenant_id == tenant_id,
                           CrawlRound.started_at >= day_cut).group_by("d").all())

        # ── 按源排行（执行次数/抓取/产出/最近一次，fetched 降序）──
        # 口径=occurrences：continuous=1 父行 excluded（累计行非一次执行），并入账本每次执行；
        # runs=执行次数（manual 行数 + 账本轮数），fetched/produced=两源总和。
        def _src_select(model):
            return [
                model.source_id.label("sid"),
                model.source_name.label("sname"),
                func.count(model.id).label("runs"),
                func.coalesce(func.sum(model.fetched), 0).label("fetched"),
                func.coalesce(func.sum(model.produced), 0).label("produced"),
                func.max(model.finished_at).label("last"),
            ]

        def _merge_src(rows: list) -> None:
            for r in rows:
                sid = r.sid or ""
                cell = src_agg.setdefault(sid, {
                    "source_id": sid, "source_name": (r.sname or sid or ""),
                    "runs": 0, "fetched": 0, "produced": 0, "last_run_at": "",
                    "_pick": {"last": "", "name": ""},  # 显示名 = 最近一次执行对应的源名
                })
                cell["runs"] += int(r.runs or 0)
                cell["fetched"] += int(r.fetched or 0)
                cell["produced"] += int(r.produced or 0)
                last = str(r.last or "")
                if last > cell["last_run_at"]:
                    cell["last_run_at"] = last
                if last > cell["_pick"]["last"]:
                    cell["_pick"]["last"] = last
                    cell["_pick"]["name"] = r.sname or sid or ""

        # 按 source_id 归并：run 行的 source_name 是开始时的快照，源改名后旧行仍留旧名——
        # 若把 name 也进聚合键，改一次名排行就裂成两行。只按 sid 并，显示名取最近执行的名称。
        src_agg: dict[str, dict] = {}
        _merge_src(session.query(*_src_select(CrawlRun))
                   .filter(CrawlRun.tenant_id == tenant_id, _OCC_RUN_FILTER)
                   .group_by(CrawlRun.source_id, CrawlRun.source_name).all())
        _merge_src(session.query(*_src_select(CrawlRound))
                   .filter(CrawlRound.tenant_id == tenant_id)
                   .group_by(CrawlRound.source_id, CrawlRound.source_name).all())
        by_source = []
        for sid, cell in src_agg.items():
            cell["source_name"] = cell["_pick"]["name"] or cell["source_name"]
            del cell["_pick"]
            by_source.append(cell)
        by_source.sort(key=lambda x: x["fetched"], reverse=True)
        by_source_total = len(by_source)
        start = (page - 1) * page_size
        by_source_page = by_source[start:start + page_size]

        snapshots = session.query(func.count(CrawlVersion.id)).filter(
            CrawlVersion.tenant_id == tenant_id).scalar() or 0
        # 驾驶舱「采集数据集」口径：全量任务去重的非空落库表数（不含 running 前的空占位）
        distinct_tables = session.query(func.count(func.distinct(CrawlRun.target_table))).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.target_table.isnot(None),
            CrawlRun.target_table != "",
        ).scalar() or 0
        total_runs = sum(s["runs"] for s in by_source)
        total_fetched = sum(s["fetched"] for s in by_source)
        total_produced = sum(s["produced"] for s in by_source)
    finally:
        session.close()

    return {
        "totals": {
            "runs": int(total_runs or 0),
            "fetched": int(total_fetched or 0),
            "produced": int(total_produced or 0),
            "snapshots": int(snapshots or 0),
            "distinct_tables": int(distinct_tables or 0),
            "raw_bytes": _raw_bytes(tenant_id),
        },
        "daily": sorted(day_map.values(), key=lambda x: x["date"]),
        "by_source": by_source_page,
        "by_source_total": by_source_total,
        "patrol": _patrol_block(),
    }
