"""资产台账读写（批 1）—— 数据地图的「登记面」。

📐 设计稿：`docs/archive/platform-capability-batch1-design.md` §1。

三条护栏（每条都能静默毁掉台账，改动前先读）：

1. 🔴 **内省失败 ≠ 资产消失**。连接不上时调用方只跳过，⛔ 不调本模块的 mark_missing
   分支——否则一次网络抖动就把整个数据源的资产标成 missing。
2. 🔴 **UPSERT 不覆盖人工字段**。`description / owner / tags` 只在 `update_asset()` 里改；
   `display_name` 只在**原值为空**时补。
3. 🔴 **表消失只标 `missing`，⛔ 不删行**。删除由人确认（`status=deprecated` + 人工清理）。

失败一律 fail-soft（调用方捕获 + 计数），因为台账写失败不该让目录页打不开；
但"静默吞"是另一类缺陷 ⇒ 本模块把异常向上抛，由调用点计数并记日志。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from ..models.base import get_meta_session
from ..models.catalog import DataAsset

logger = logging.getLogger(__name__)

#: 人工可改字段 —— 白名单，⛔ 不接受任意列名（防止把内省侧字段改坏）
EDITABLE_FIELDS = ("display_name", "description", "owner", "tags", "status")

#: 合法状态；`missing` 由内省维护，人工也可以改回去（确认表还在）
STATUSES = ("active", "deprecated", "missing")

_MAX_DESCRIPTION = 2000
_MAX_OWNER = 128
_MAX_TAGS = 255


#: 有"库"这一层的连接类型；单库类型（sqlite/文件类）的库名恒为空串
MULTI_DB_TYPES = {"mysql", "postgresql", "oracle", "mssql"}


def asset_db_key(db_type: str, db_name: str, table_db_name: str = "") -> str:
    """台账里 `db_name` 列的**唯一口径**。

    🔴 两条写入路径（目录页 / 同步端点）必须共用本函数。各算各的会把同一张表落成
    两行（`db_name=""` 与 `db_name="x.db"`）——唯一键拦不住，台账会静默重复。
    规则与目录页响应的 `db_name` 字段逐字一致：只有多库类型才带库名。
    """
    if (db_type or "").strip().lower() in MULTI_DB_TYPES:
        return ((table_db_name or db_name or "").strip())
    return ""


def asset_ref(datasource_id: str, db_name: str, table_name: str) -> str:
    """资产的稳定标识 —— 血缘边（批 2）与接口返回共用同一套写法。"""
    return f"asset:{datasource_id or 'space'}:{db_name or ''}.{table_name}"


def _iso(dt: datetime | None) -> str:
    return dt.isoformat(timespec="seconds") if dt else ""


def _clip(value: str, limit: int) -> str:
    return (value or "").strip()[:limit]


def _to_dict(row: DataAsset) -> dict:
    return {
        "id": row.id,
        "datasource_id": row.datasource_id,
        "db_name": row.db_name,
        "table_name": row.table_name,
        "asset_type": row.asset_type,
        "display_name": row.display_name,
        "description": row.description,
        "owner": row.owner,
        "tags": row.tags,
        "status": row.status,
        "first_seen_at": _iso(row.first_seen_at),
        "last_seen_at": _iso(row.last_seen_at),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "ref": asset_ref(row.datasource_id, row.db_name, row.table_name),
    }


def upsert_assets(tenant_id: str, datasource_id: str, db_name: str,
                  tables: list, *, mark_missing: bool = False) -> dict:
    """把一次内省结果并进台账。

    `tables` 是内省出的 `TableInfo` 序列（只用到 `name` / `comment` / `is_view`）。

    ⚠️ `mark_missing=True` 只该在**拿到该数据源的完整表清单**时用（同步端点）；
    目录页传的是**按白名单过滤 + 截断后**的列表，那里必须保持默认 `False`。
    """
    now = datetime.now()
    created = refreshed = 0
    seen: set[str] = set()
    session = get_meta_session()
    try:
        rows = (session.query(DataAsset)
                .filter_by(tenant_id=tenant_id, datasource_id=datasource_id, db_name=db_name)
                .all())
        by_name = {r.table_name: r for r in rows}

        for t in tables:
            name = (getattr(t, "name", "") or "").strip()
            if not name:
                continue
            seen.add(name)
            row = by_name.get(name)
            if row is None:
                comment = (getattr(t, "comment", "") or "").strip()
                session.add(DataAsset(
                    id=uuid.uuid4().hex,
                    tenant_id=tenant_id,
                    datasource_id=datasource_id,
                    db_name=db_name,
                    table_name=name,
                    asset_type="view" if getattr(t, "is_view", False) else "table",
                    display_name=comment[:255],
                    first_seen_at=now,
                    last_seen_at=now,
                    created_at=now,
                    updated_at=now,
                ))
                created += 1
            else:
                # 🔴 只刷内省侧；人工字段一个字节都不动
                row.last_seen_at = now
                if not row.display_name:
                    row.display_name = (getattr(t, "comment", "") or "").strip()[:255]
                if row.status == "missing":
                    # 表又出现了 ⇒ 自动恢复；`deprecated` 是人定的，⛔ 不自动改回来
                    row.status = "active"
                row.updated_at = now
                refreshed += 1

        missing = 0
        if mark_missing:
            for name, row in by_name.items():
                if name not in seen and row.status == "active":
                    row.status = "missing"
                    row.updated_at = now
                    missing += 1

        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    return {"created": created, "refreshed": refreshed, "missing": missing}


def list_assets(tenant_id: str, *, datasource_id: str | None = None,
                q: str = "", owner: str = "", status: str = "",
                limit: int = 200, offset: int = 0) -> dict:
    """按空间列资产；支持按数据源 / 关键字 / 责任人 / 状态筛。"""
    from sqlalchemy import or_

    limit = max(1, min(int(limit or 200), 500))
    offset = max(0, int(offset or 0))

    session = get_meta_session()
    try:
        query = session.query(DataAsset).filter(DataAsset.tenant_id == tenant_id)
        if datasource_id:
            query = query.filter(DataAsset.datasource_id == datasource_id)
        if status:
            query = query.filter(DataAsset.status == status)
        if owner:
            query = query.filter(DataAsset.owner == owner)
        if q:
            like = f"%{q.strip()}%"
            query = query.filter(or_(
                DataAsset.table_name.like(like),
                DataAsset.display_name.like(like),
                DataAsset.description.like(like),
                DataAsset.owner.like(like),
            ))
        total = query.count()
        rows = (query.order_by(DataAsset.table_name.asc())
                .offset(offset).limit(limit).all())
        return {"assets": [_to_dict(r) for r in rows], "total": total,
                "limit": limit, "offset": offset}
    finally:
        session.close()


def assets_for_tables(tenant_id: str, datasource_id: str, db_name: str) -> dict[str, dict]:
    """某数据源/库下 `表名 → 台账行`。目录页用它把人工字段并进响应（一次查询，不 N+1）。

    返回里没有的表 = **未登记**（⛔ 不是"读失败"——读失败由调用方自己兜，别混）。
    """
    session = get_meta_session()
    try:
        rows = (session.query(DataAsset)
                .filter_by(tenant_id=tenant_id, datasource_id=datasource_id, db_name=db_name)
                .all())
        return {r.table_name: _to_dict(r) for r in rows}
    finally:
        session.close()


def get_asset(tenant_id: str, asset_id: str) -> dict | None:
    session = get_meta_session()
    try:
        row = (session.query(DataAsset)
               .filter_by(tenant_id=tenant_id, id=asset_id)
               .one_or_none())
        return _to_dict(row) if row else None
    finally:
        session.close()


def update_asset(tenant_id: str, asset_id: str, patch: dict) -> dict | None:
    """人工编辑。⛔ 只认白名单字段；未知字段直接拒（静默忽略会让人以为改成功了）。"""
    unknown = [k for k in (patch or {}) if k not in EDITABLE_FIELDS]
    if unknown:
        raise ValueError(f"不可编辑的字段: {', '.join(sorted(unknown))}")
    if "status" in patch and patch["status"] not in STATUSES:
        raise ValueError(f"非法状态: {patch['status']}（可选: {', '.join(STATUSES)}）")

    session = get_meta_session()
    try:
        row = (session.query(DataAsset)
               .filter_by(tenant_id=tenant_id, id=asset_id)
               .one_or_none())
        if row is None:
            return None
        if "display_name" in patch:
            row.display_name = _clip(patch["display_name"], 255)
        if "description" in patch:
            row.description = _clip(patch["description"], _MAX_DESCRIPTION)
        if "owner" in patch:
            row.owner = _clip(patch["owner"], _MAX_OWNER)
        if "tags" in patch:
            row.tags = _clip(patch["tags"], _MAX_TAGS)
        if "status" in patch:
            row.status = patch["status"]
        row.updated_at = datetime.now()
        session.commit()
        return _to_dict(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
