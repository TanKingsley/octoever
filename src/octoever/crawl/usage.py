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

from sqlalchemy import case, func

from ..config import settings
from ..models.base import get_meta_session
from ..models.crawl import CrawlRun, CrawlVersion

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


def _data_bytes(tenant_id: str) -> int:
    """该租户 data/{tenant} 目录全量字节数（原始 HTML + 文件上传 + 向量库等，大盘展示口径）。"""
    return _dir_bytes(Path(settings.project_root) / "data" / tenant_id)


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
                          "success": 0, "error": 0, "cancelled": 0}

        day_rows = session.query(
            func.date(CrawlRun.started_at).label("d"),
            func.count(CrawlRun.id).label("runs"),
            func.coalesce(func.sum(CrawlRun.fetched), 0).label("fetched"),
            func.coalesce(func.sum(CrawlRun.produced), 0).label("produced"),
            # 驾驶舱成功/失败/终止按天聚合（running 不进这三者，口径=已完成任务）
            func.coalesce(func.sum(case((CrawlRun.status == "success", 1), else_=0)), 0).label("success"),
            func.coalesce(func.sum(case((CrawlRun.status == "error", 1), else_=0)), 0).label("error"),
            func.coalesce(func.sum(case((CrawlRun.status == "cancelled", 1), else_=0)), 0).label("cancelled"),
        ).filter(
            CrawlRun.tenant_id == tenant_id,
            CrawlRun.started_at >= datetime.combine(start, datetime.min.time()),
        ).group_by("d").all()
        for r in day_rows:
            key = str(r.d)
            if key in day_map:
                day_map[key] = {
                    "date": key,
                    "runs": int(r.runs or 0),
                    "fetched": int(r.fetched or 0),
                    "produced": int(r.produced or 0),
                    "success": int(r.success or 0),
                    "error": int(r.error or 0),
                    "cancelled": int(r.cancelled or 0),
                }

        # ── 按源排行（运行/抓取/产出/最近一次，fetched 降序）──
        src_rows = session.query(
            CrawlRun.source_id.label("sid"),
            CrawlRun.source_name.label("sname"),
            func.count(CrawlRun.id).label("runs"),
            func.coalesce(func.sum(CrawlRun.fetched), 0).label("fetched"),
            func.coalesce(func.sum(CrawlRun.produced), 0).label("produced"),
            func.max(CrawlRun.finished_at).label("last"),
        ).filter(CrawlRun.tenant_id == tenant_id).group_by(CrawlRun.source_id, CrawlRun.source_name).all()
        by_source = [{
            "source_id": r.sid or "",
            "source_name": (r.sname or r.sid or ""),
            "runs": int(r.runs or 0),
            "fetched": int(r.fetched or 0),
            "produced": int(r.produced or 0),
            "last_run_at": str(r.last) if r.last else "",
        } for r in src_rows]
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
            "data_bytes": _data_bytes(tenant_id),
        },
        "daily": sorted(day_map.values(), key=lambda x: x["date"]),
        "by_source": by_source_page,
        "by_source_total": by_source_total,
        "patrol": _patrol_block(),
    }
