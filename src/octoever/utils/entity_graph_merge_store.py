"""实体归一留痕（E7）：确认 / 驳回 / 撤消。

## 为什么不合并节点

研判图谱的候选对是**启发式**的（证件号/号码/姓名生日），错了比不做更糟 ——
所以这张表只回答「人看过这个候选，说了什么」，⛔ 不改变图、不改变节点 id。

## 三条口径

1. **一个候选只留最新一次判断**：唯一键 `(tenant_id, candidate_id)`，
   再判一次 = 覆盖（带 `updated_at`），⛔ 不追加历史行。
2. **撤消 = 删行**：界面回到"还没判"；⛔ 不写一个 `undone` 状态让人去猜。
3. **候选 id 必须由服务端重算**：路由拿节点对 + 规则重新算 sha1 与请求里的
   `candidate_id` 比对，反了就是伪造（详见 `routes_entity_graph`）。

## 失败形态

写路径**不 fail-soft**：用户点"确认"没落库必须当场报错（500 带原因），
⛔ 不能吞掉后界面显示已确认 —— 那是把"没留痕"伪装成"留了痕"。
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

__all__ = [
    "DECISIONS",
    "decide",
    "for_candidates",
    "recent",
    "undo",
]

logger = logging.getLogger(__name__)

#: 只有两档。`pending`（没判）在库里**没有行** —— 缺席就是没判，⛔ 别补一个 pending。
DECISIONS = ("confirmed", "rejected")


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _row_dict(row) -> dict:
    return {
        "candidate_id": row.candidate_id, "rule": row.rule,
        "node_ids": [row.node_a, row.node_b], "decision": row.decision,
        "username": row.username or "", "note": row.note or "",
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def decide(tenant_id: str, username: str, *, candidate_id: str, rule: str,
           node_ids: list[str], decision: str, note: str = "") -> dict:
    """写入一次判断（同候选覆盖）。非法输入 ⇒ `ValueError`（路由转 400）。"""
    from sqlalchemy.exc import IntegrityError

    from ..models.utilities import EntityGraphMerge

    if decision not in DECISIONS:
        raise ValueError(f"decision 只能是 {DECISIONS}")
    if len(node_ids) != 2 or node_ids[0] == node_ids[1]:
        raise ValueError("node_ids 必须是两个不同的节点")
    tenant_id = str(tenant_id or "")
    if not tenant_id:
        raise ValueError("缺少租户")
    now = datetime.now()  # noqa: DTZ005 —— 元库时间列是不带时区的本地时间（历史口径）

    session = _session()
    try:
        row = session.query(EntityGraphMerge).filter(
            EntityGraphMerge.tenant_id == tenant_id,
            EntityGraphMerge.candidate_id == candidate_id).first()
        if row is None:
            row = EntityGraphMerge(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                candidate_id=candidate_id, rule=rule,
                node_a=node_ids[0], node_b=node_ids[1],
                created_at=now)
            session.add(row)
        row.rule = rule
        row.node_a, row.node_b = node_ids[0], node_ids[1]
        row.decision = decision
        row.username = str(username or "")
        row.note = str(note or "")[:255]
        row.updated_at = now
        session.commit()
        out = _row_dict(row)
    except IntegrityError:
        # 两个进程同时插入同一个候选：回滚后按"覆盖"再写一遍（唯一键是最终护栏）。
        session.rollback()
        row = session.query(EntityGraphMerge).filter(
            EntityGraphMerge.tenant_id == tenant_id,
            EntityGraphMerge.candidate_id == candidate_id).one()
        row.decision = decision
        row.username = str(username or "")
        row.note = str(note or "")[:255]
        row.updated_at = now
        session.commit()
        out = _row_dict(row)
    finally:
        session.close()
    return out


def undo(tenant_id: str, candidate_id: str) -> bool:
    """撤消一次判断（删行）。没有这条判断 ⇒ `False`（路由回 404）。"""
    from ..models.utilities import EntityGraphMerge

    session = _session()
    try:
        row = session.query(EntityGraphMerge).filter(
            EntityGraphMerge.tenant_id == str(tenant_id or ""),
            EntityGraphMerge.candidate_id == candidate_id).first()
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True
    finally:
        session.close()


def for_candidates(tenant_id: str, candidate_ids: list[str]) -> dict[str, dict]:
    """这批候选各自的判断（没判的不在返回里 —— 缺席 = 没判）。"""
    from ..models.utilities import EntityGraphMerge

    ids = [c for c in (candidate_ids or []) if c][:200]
    if not ids:
        return {}
    session = _session()
    try:
        rows = session.query(EntityGraphMerge).filter(
            EntityGraphMerge.tenant_id == str(tenant_id or ""),
            EntityGraphMerge.candidate_id.in_(ids)).all()
        return {r.candidate_id: _row_dict(r) for r in rows}
    finally:
        session.close()


def recent(tenant_id: str, limit: int = 200) -> list[dict]:
    """本空间最近的判断（按更新时间倒序；面板的"已处理"清单）。"""
    from ..models.utilities import EntityGraphMerge

    session = _session()
    try:
        rows = session.query(EntityGraphMerge).filter(
            EntityGraphMerge.tenant_id == str(tenant_id or "")).order_by(
            EntityGraphMerge.updated_at.desc()).limit(max(1, min(500, limit))).all()
        return [_row_dict(r) for r in rows]
    finally:
        session.close()
