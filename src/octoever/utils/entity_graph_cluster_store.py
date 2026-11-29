"""串并案处置留痕（专题屏）：确认并案 / 排除 / 转待核。

## 为什么只落决策、不落图

簇本身是 E6 每次运行**重算**出来的（`entity_graph/cluster.py`），结果图按
E8 的口径不落库。这张表只回答「人看过这个簇，说了什么」，⛔ 不存成员载荷、
⛔ 不改变图。成员集合不变时簇 id 稳定（`sha1(排序后的节点 id)[:8]`），
所以上一轮的处置下一轮还能对上。

## 三条口径（与 E7 `entity_graph_merges` 同形）

1. **一个簇只留最新一次判断**：唯一键 `(tenant_id, cluster_id)`，
   再判一次 = 覆盖（带 `updated_at`），⛔ 不追加历史行。
2. **转待核 = 删行**：界面回到"还没判"；⛔ 不写一个 `pending` 状态。
3. **簇 id 只做格式校验**：它由 E6 算、前端原样回传；服务端手里没有图，
   **不能重算**，所以只挡 `cluster:<8 hex>` 的形状，⛔ 假装能挡伪造成员。

## 失败形态

写路径**不 fail-soft**：用户点了没落库必须当场报错（500 带原因），
⛔ 不能吞掉后界面显示已确认 —— 那是把"没留痕"伪装成"留了痕"。
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime

__all__ = [
    "DECISIONS",
    "clear",
    "decide",
    "for_clusters",
    "recent",
]

logger = logging.getLogger(__name__)

#: 只有两档。`pending`（没判）在库里**没有行** —— 缺席就是没判。
DECISIONS = ("confirmed", "excluded")

#: `cluster.py::_cluster_id` 的固定形状：`cluster:` + sha1 前 8 位。
_CLUSTER_RE = re.compile(r"^cluster:[0-9a-f]{8}$")

#: 簇成员上限（S6 回测按全连接展开成对 ⇒ 上限也是成本闸：500 成员 = 12 万对）。
MAX_MEMBERS = 500


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _clean_cluster_id(cluster_id: str) -> str:
    cid = str(cluster_id or "").strip()
    if not _CLUSTER_RE.match(cid):
        # 形状不对 ⇒ 不写库。前端拿到的是 done.clusters[].id，不该出现别的值。
        raise ValueError("cluster_id 形状不对（应为 cluster:<8 位十六进制>）")
    return cid


def _clean_members(members: list | None) -> list[str] | None:
    """簇成员（案件 id）→ 去重后的字符串列表。`None` = 调用方没给（保留旧值）。

    🔴 **只校验形状**：服务端手里没有图，验不了成员真伪（取舍见模块注释）。
    但形状坏了仍当场 400 —— S6 回测下游会把乱数据当成标注对，
    静默存进去等于给未来的调参一个假真值。
    """
    if members is None:
        return None
    out: list[str] = []
    seen: set[str] = set()
    for m in members:
        if isinstance(m, bool) or not isinstance(m, (str, int)):
            # ⚠️ 刻意是 `ValueError`（同 `session.normalize_seeds`）：路由只把
            # `ValueError` 翻成 400，换异常类型会让一次坏入参变成 500。
            raise ValueError(  # noqa: TRY004
                "members 只收案件 id（字符串 / 整数）")
        key = str(m).strip()
        if not key:
            raise ValueError("members 里有空 id")
        if key in seen:
            raise ValueError(f"members 里案件 id 重复：{key}")
        seen.add(key)
        out.append(key)
    if len(out) > MAX_MEMBERS:
        raise ValueError(f"members 超过 {MAX_MEMBERS} 个（簇不可能这么大）")
    if out and len(out) < 2:
        raise ValueError("members 至少 2 个（一个成员不构成簇）")
    return out


def _row_dict(row) -> dict:
    try:
        members = json.loads(row.members) if getattr(row, "members", "") else []
    except (TypeError, ValueError):
        members = []
    return {
        "cluster_id": row.cluster_id,
        "decision": row.decision,
        "username": row.username or "",
        "note": row.note or "",
        #: 老行（加列之前）没有成员 ⇒ `[]` = 没记，⛔ 当"这簇没有成员"。
        "members": members if isinstance(members, list) else [],
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def decide(tenant_id: str, username: str, *, cluster_id: str,
           decision: str, note: str = "", members: list | None = None) -> dict:
    """写入一次判断（同簇覆盖）。非法输入 ⇒ `ValueError`（路由转 400）。

    `members` = 该簇的成员案件 id（S6 回测用）；`None` ⇒ 保留库里已有的那份，
    ⛔ 用一次没带成员的重判把之前记下的成员抹掉（旧前端就不发这个字段）。
    """
    from ..models.utilities import EntityGraphClusterDecision

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        raise ValueError("缺 tenant_id")
    cid = _clean_cluster_id(cluster_id)
    dec = str(decision or "").strip()
    if dec not in DECISIONS:
        raise ValueError("decision 只有 confirmed / excluded（转待核走 DELETE）")
    clean_members = _clean_members(members)
    now = datetime.now()  # noqa: DTZ005
    s = _session()
    try:
        row = (s.query(EntityGraphClusterDecision)
               .filter(EntityGraphClusterDecision.tenant_id == tenant_id,
                       EntityGraphClusterDecision.cluster_id == cid)
               .first())
        if row is None:
            row = EntityGraphClusterDecision(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id, cluster_id=cid,
                created_at=now)
            s.add(row)
        row.decision = dec
        row.username = str(username or "")[:64]
        row.note = str(note or "")[:255]
        if clean_members is not None:
            row.members = json.dumps(clean_members, ensure_ascii=False)
        row.updated_at = now
        s.commit()
        return _row_dict(row)
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def clear(tenant_id: str, cluster_id: str) -> bool:
    """转待核：删行。返回是否真删了一行（没判过的簇 ⇒ False）。"""
    from ..models.utilities import EntityGraphClusterDecision

    tenant_id = str(tenant_id or "").strip()
    cid = _clean_cluster_id(cluster_id)
    if not tenant_id:
        return False
    s = _session()
    try:
        n = (s.query(EntityGraphClusterDecision)
             .filter(EntityGraphClusterDecision.tenant_id == tenant_id,
                     EntityGraphClusterDecision.cluster_id == cid)
             .delete(synchronize_session=False))
        s.commit()
        return bool(n)
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def for_clusters(tenant_id: str, cluster_ids: list[str]) -> list[dict]:
    """这批簇各自的判断（缺席 = 还没判）。非法 id 静默跳过（读路径不必炸）。"""
    from ..models.utilities import EntityGraphClusterDecision

    tenant_id = str(tenant_id or "").strip()
    ids = []
    for cid in cluster_ids or []:
        try:
            ids.append(_clean_cluster_id(cid))
        except ValueError:
            continue
    if not tenant_id or not ids:
        return []
    s = _session()
    try:
        rows = (s.query(EntityGraphClusterDecision)
                .filter(EntityGraphClusterDecision.tenant_id == tenant_id,
                        EntityGraphClusterDecision.cluster_id.in_(ids))
                .all())
        return [_row_dict(r) for r in rows]
    finally:
        s.close()


def recent(tenant_id: str, *, limit: int = 200) -> list[dict]:
    """本空间最近的处置清单（「已处理」面板用）。"""
    from ..models.utilities import EntityGraphClusterDecision

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        return []
    limit = max(1, min(int(limit or 200), 500))
    s = _session()
    try:
        rows = (s.query(EntityGraphClusterDecision)
                .filter(EntityGraphClusterDecision.tenant_id == tenant_id)
                .order_by(EntityGraphClusterDecision.updated_at.desc())
                .limit(limit)
                .all())
        return [_row_dict(r) for r in rows]
    finally:
        s.close()
