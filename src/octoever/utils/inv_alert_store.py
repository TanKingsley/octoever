"""研判**业务预警**的落库面（总览「实时预警流」）。

## 它不是什么

- ⛔ **不是平台告警**（`alerts/` + `alert_history` 那套是通知规则/渠道/投递流水）。
- ⛔ **不是运行台账**（`entity_graph_runs` 只存统计摘要，结果图刻意不落库）。
- ⛔ **不是失败归因**（E4 的 `primary_cause` 是运维口径，不进业务预警流）。

## 三个静默失效点（本模块的判据）

1. **没判标签被读成「没有预警」**：`done.labels.evaluated = False`（没有执行器 /
   闸门拒 / 未启用）时一条都不写，但**必须**把原因留到台账
   （`labels_evaluated` / `labels_reason`），否则界面把「没查」画成「平安」。
2. **每次重跑都变成新预警**：去重键必须**实体级**
   （`tenant|source|category|entity_id`），⛔ 含运行 id —— 否则一屏全是同一条。
3. **「本次图里没有」被当成风险消失**：预警**只由 ack / 保留期 / 人工排除簇**关闭；
   ⛔ 不因某次运行没再出现而自动关闭（换个种子跑出来的图不含它 ≠ 风险解除）。

## 写入形态

只从 `entity_graph/session.py::_record_run`（`iter_events` 的唯一漏斗）调用，
**fail-soft**：任何异常只记日志，⛔ 不许打断 SSE 流。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

__all__ = [
    "ack",
    "last_run",
    "purge_expired",
    "recent",
    "record_from_done",
]

logger = logging.getLogger(__name__)

#: 一次运行最多落多少条预警（labels 已按 CHUNK×MAX_CHUNKS 有界，这里再兜一道）。
MAX_ALERTS_PER_RUN = 500
#: 簇成员最多存几个（界面只用来展开，⛔ 存全量：簇本身可以有几十个节点）。
MAX_MEMBERS = 16
#: `inv_alert_hits` 每个预警最多留几条（保留期之外的第二道闸）。
MAX_HITS_PER_ALERT = 50
CLUSTER_CATEGORY = "cluster"
CLUSTER_LABEL = "串并案"


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _settings():
    from ..config import settings

    return settings


def _tenant_of(tenant_id: Any) -> str:
    return str(tenant_id or "").strip()


def _num(value: Any) -> str:
    """数值展示：`7.0` → `7`，`300000.0` → `300000`（⛔ 用 `%g` 之外的花活）。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(f)) if f == int(f) else ("%.2f" % f).rstrip("0").rstrip(".")


def dedupe_key(tenant_id: str, source: str, category: str, entity_id: str) -> str:
    """实体级去重键（🔴 ⛔ 含 run_id：否则每次重跑都是新预警）。"""
    raw = "%s|%s|%s|%s" % (tenant_id, source, category, entity_id)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()  # noqa: S324 —— 去重键，非安全用途


def _iso(dt: datetime | None) -> str:
    return dt.isoformat(timespec="seconds") if dt else ""


def _label_events(done: dict) -> tuple[list[dict], str]:
    """`done.labels` ⇒ 事件列表 + 没判的原因（`evaluated=True` 时原因为空串）。"""
    block = done.get("labels") or {}
    if not bool(block.get("evaluated")):
        reasons = [str(s.get("reason") or "") for s in (block.get("skipped") or [])]
        reason = "；".join(r for r in reasons if r)[:200]
        return [], (reason or "本次未判标签")
    out: list[dict] = []
    for hit in block.get("hits") or []:
        node_id = str(hit.get("node_id") or "")
        if not node_id:
            continue
        entity_type, _, entity_value = node_id.partition(":")
        label = str(hit.get("label") or hit.get("key") or "预警")
        unit = str(hit.get("unit") or "")
        value = hit.get("value")
        threshold = hit.get("threshold")
        title = "%s：%s 命中 %s%s（阈值 %s%s）" % (
            label, node_id, _num(value) if value is not None else "—", unit,
            _num(threshold) if threshold is not None else "—", unit)[:200]
        out.append({
            "source": "label",
            "category": str(hit.get("key") or "")[:32],
            "category_label": label[:64],
            "title": title,
            "entity_type": entity_type[:32],
            "entity_value": (entity_value or node_id)[:128],
            "entity_id": node_id[:192],
            "members": None,
            "member_count": 0,
            "value": float(value) if value is not None else None,
            "threshold": float(threshold) if threshold is not None else None,
            "unit": unit[:16],
        })
    return out, ""


def _cluster_events(done: dict) -> list[dict]:
    """`done.clusters.clusters` ⇒ 事件列表（每个簇一条，去重键用簇 id）。"""
    block = done.get("clusters") or {}
    out: list[dict] = []
    for c in block.get("clusters") or []:
        cid = str(c.get("id") or "")
        if not cid:
            continue
        nodes = [str(n) for n in (c.get("nodes") or [])]
        label = str(c.get("label") or "") or "跨案共享实体"
        out.append({
            "source": "cluster",
            "category": CLUSTER_CATEGORY,
            "category_label": CLUSTER_LABEL,
            "title": ("%s（%s）" % (label, cid))[:200],
            "entity_type": "cluster",
            "entity_value": "",
            "entity_id": cid[:192],
            "members": json.dumps(nodes[:MAX_MEMBERS], ensure_ascii=False),
            "member_count": int(c.get("size") or len(nodes)),
            # 簇没有值/阈值 ⇒ NULL（⛔ 写 0：0 是一个真实的数）。
            "value": None,
            "threshold": None,
            "unit": "",
        })
    return out


def _excluded_clusters(tenant_id: str, cluster_ids: list[str]) -> set[str]:
    """人工排除过的簇（写入时跳过；⛔ 不改已有行状态：系统不替人下结论）。"""
    if not cluster_ids:
        return set()
    from ..models.utilities import EntityGraphClusterDecision

    session = _session()
    try:
        rows = session.query(EntityGraphClusterDecision.cluster_id).filter(
            EntityGraphClusterDecision.tenant_id == tenant_id,
            EntityGraphClusterDecision.cluster_id.in_(cluster_ids),
            EntityGraphClusterDecision.decision == "excluded").all()
        return {str(r[0]) for r in rows}
    except Exception:  # noqa: BLE001 —— 排除表读失败按「没排除」走，⛔ 拦写入
        logger.warning("研判预警：读串并案处置失败（按未排除处理）", exc_info=True)
        return set()
    finally:
        session.close()


def record_from_done(*, tenant_id: str, done: dict | None, run_id: str = "",
                     plan_id: str = "", trigger: str = "manual",
                     now: datetime | None = None) -> dict:
    """把一次运行的 `done` 变成预警流（**fail-soft**、**幂等**）。

    返回 `{events, created, hits, skipped, truncated, ok}`；失败时 `ok=False`。
    `skipped` 非空 = 本次没判标签的原因（读面要显示出来，⛔ 当成 0 条预警）。
    """
    from ..models.utilities import InvAlert, InvAlertHit

    tenant_id = _tenant_of(tenant_id)
    out = {"events": 0, "created": 0, "hits": 0, "skipped": "", "truncated": 0,
           "ok": False}
    if not tenant_id:
        return out
    try:
        label_events, skipped = _label_events(done or {})
        events = label_events + _cluster_events(done or {})
        out["skipped"] = skipped
        if len(events) > MAX_ALERTS_PER_RUN:
            out["truncated"] = len(events) - MAX_ALERTS_PER_RUN
            events = events[:MAX_ALERTS_PER_RUN]
        out["events"] = len(events)
        if not events:
            out["ok"] = True
            return out

        excluded = _excluded_clusters(
            tenant_id,
            [e["entity_id"] for e in events if e["source"] == "cluster"])
        stamp = now or datetime.now()  # noqa: DTZ005 —— 元库本地时间口径
        session = _session()
        try:
            for ev in events:
                if ev["source"] == "cluster" and ev["entity_id"] in excluded:
                    # 人工排除的簇：⛔ 不写、⛔ 也不改已有行（系统不替人下结论）。
                    continue
                key = dedupe_key(tenant_id, ev["source"], ev["category"],
                                 ev["entity_id"])
                row = session.query(InvAlert).filter(
                    InvAlert.tenant_id == tenant_id,
                    InvAlert.dedupe_key == key).first()
                if row is None:
                    row = InvAlert(
                        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                        source=ev["source"], category=ev["category"],
                        category_label=ev["category_label"], title=ev["title"],
                        entity_type=ev["entity_type"],
                        entity_value=ev["entity_value"],
                        entity_id=ev["entity_id"], members=ev["members"],
                        member_count=ev["member_count"], value=ev["value"],
                        threshold=ev["threshold"], unit=ev["unit"],
                        dedupe_key=key, hits=1, status="open",
                        run_id=run_id[:32], plan_id=plan_id[:32],
                        first_seen_at=stamp, last_seen_at=stamp,
                        created_at=stamp, updated_at=stamp)
                    session.add(row)
                    session.flush()
                    out["created"] += 1
                else:
                    # 🔴 只更新「仍在命中」的信号，⛔ 不重置 status
                    # （已确认的预警后续命中只更新次数/时间，界面在「全部」里能看到）。
                    row.hits = int(row.hits or 0) + 1
                    row.last_seen_at = stamp
                    row.updated_at = stamp
                    row.run_id = run_id[:32]
                    row.plan_id = plan_id[:32]
                    if ev["value"] is not None:
                        row.value = ev["value"]
                    if ev["threshold"] is not None:
                        row.threshold = ev["threshold"]
                session.add(InvAlertHit(
                    id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                    alert_id=row.id, run_id=run_id[:32], plan_id=plan_id[:32],
                    source=ev["source"], value=ev["value"],
                    threshold=ev["threshold"], fired_at=stamp))
                out["hits"] += 1
                if int(row.hits or 0) > MAX_HITS_PER_ALERT:
                    # 第二道闸：只留最近 N 条触发明细（保留期之外再加一道，
                    # 防「每分钟都在命中」的预警把明细表撑大）。
                    stale = [r[0] for r in session.query(InvAlertHit.id).filter(
                        InvAlertHit.tenant_id == tenant_id,
                        InvAlertHit.alert_id == row.id,
                    ).order_by(InvAlertHit.fired_at.desc())
                        .offset(MAX_HITS_PER_ALERT).all()]
                    if stale:
                        session.query(InvAlertHit).filter(
                            InvAlertHit.id.in_(stale)).delete(
                                synchronize_session=False)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        purge_expired(tenant_id)
        out["ok"] = True
        return out
    except Exception:  # noqa: BLE001 —— 旁路，⛔ 不许打断研判
        logger.warning("研判预警：写入失败（不影响本次研判结果）", exc_info=True)
        return out


def purge_expired(tenant_id: str, *, days: int | None = None,
                  hit_days: int | None = None) -> int:
    """删本租户过期预警与触发明细。`days <= 0` ⇒ 不清理。返回删除的预警条数。"""
    from ..models.utilities import InvAlert, InvAlertHit

    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return 0
    settings = _settings()
    if days is None:
        days = int(getattr(settings, "entity_graph_alert_retention_days", 90) or 0)
    if hit_days is None:
        hit_days = int(getattr(
            settings, "entity_graph_alert_hit_retention_days", 30) or 0)
    n = 0
    session = _session()
    try:
        if int(days) > 0:
            cutoff = datetime.now() - timedelta(days=int(days))  # noqa: DTZ005
            n = session.query(InvAlert).filter(
                InvAlert.tenant_id == tenant_id,
                InvAlert.last_seen_at < cutoff).delete(synchronize_session=False)
        if int(hit_days) > 0:
            cutoff_h = datetime.now() - timedelta(days=int(hit_days))  # noqa: DTZ005
            session.query(InvAlertHit).filter(
                InvAlertHit.tenant_id == tenant_id,
                InvAlertHit.fired_at < cutoff_h).delete(synchronize_session=False)
        session.commit()
        return int(n or 0)
    except Exception:  # noqa: BLE001 —— 清理失败不影响写入
        session.rollback()
        logger.warning("研判预警：清理过期行失败（不影响本次写入）", exc_info=True)
        return 0
    finally:
        session.close()


def last_run(tenant_id: str) -> dict | None:
    """最近一次运行台账（预警流的生成器状态）。没有运行 ⇒ `None`（⛔ 假行）。

    `labels_evaluated` 可能是 `None`（升级前的老行）= **未知**，⛔ 当 False。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return None
    session = _session()
    try:
        row = (session.query(EntityGraphRun)
               .filter(EntityGraphRun.tenant_id == tenant_id)
               .order_by(EntityGraphRun.created_at.desc()).first())
        if row is None:
            return None
        return {
            "id": row.id,
            "at": _iso(row.created_at),
            "labels_evaluated": getattr(row, "labels_evaluated", None),
            "labels_reason": getattr(row, "labels_reason", "") or "",
        }
    except Exception:  # noqa: BLE001 —— 读面失败由调用方转成 500，⛔ 空列表
        logger.warning("研判预警：读最近运行失败", exc_info=True)
        return None
    finally:
        session.close()


def _item(row, excluded: set[str]) -> dict:
    try:
        members = json.loads(row.members) if row.members else []
    except (TypeError, ValueError):
        members = []
    return {
        "id": row.id,
        "source": row.source or "",
        "category": row.category or "",
        "category_label": row.category_label or "",
        "title": row.title or "",
        "entity_type": row.entity_type or "",
        "entity_value": row.entity_value or "",
        "entity_id": row.entity_id or "",
        "members": members,
        "member_count": int(row.member_count or 0),
        "value": row.value,
        "threshold": row.threshold,
        "unit": row.unit or "",
        "hits": int(row.hits or 0),
        "status": row.status or "open",
        "acked_by": row.acked_by or "",
        "acked_at": _iso(row.acked_at),
        "run_id": row.run_id or "",
        "plan_id": row.plan_id or "",
        "first_seen_at": _iso(row.first_seen_at),
        "last_seen_at": _iso(row.last_seen_at),
        # 簇被人工排除 ⇒ 界面提示；⛔ 不因此把行改成已确认。
        "cluster_excluded": (row.source == "cluster"
                             and (row.entity_id or "") in excluded),
    }


def recent(tenant_id: str, *, limit: int = 20, since: datetime | None = None,
           status: str = "open", source: str = "") -> dict:
    """本空间的预警流（按 `last_seen_at` 倒序）。返回 `{items, total, as_of}`。"""
    from ..models.utilities import InvAlert, EntityGraphClusterDecision

    tenant_id = _tenant_of(tenant_id)
    limit = max(1, min(int(limit or 20), 100))
    if not tenant_id:
        return {"items": [], "total": 0, "as_of": _iso(datetime.now())}  # noqa: DTZ005
    session = _session()
    try:
        q = session.query(InvAlert).filter(InvAlert.tenant_id == tenant_id)
        if status and status != "all":
            q = q.filter(InvAlert.status == status)
        if source:
            q = q.filter(InvAlert.source == source)
        if since is not None:
            q = q.filter(InvAlert.last_seen_at > since)
        total = q.count()
        rows = (q.order_by(InvAlert.last_seen_at.desc())
                .limit(limit).all())
        cluster_ids = [r.entity_id for r in rows if r.source == "cluster"]
        excluded: set[str] = set()
        if cluster_ids:
            try:
                excluded = {str(r[0]) for r in session.query(
                    EntityGraphClusterDecision.cluster_id).filter(
                        EntityGraphClusterDecision.tenant_id == tenant_id,
                        EntityGraphClusterDecision.cluster_id.in_(cluster_ids),
                        EntityGraphClusterDecision.decision == "excluded").all()}
            except Exception:  # noqa: BLE001 —— 只是少一个提示位
                excluded = set()
        return {
            "items": [_item(r, excluded) for r in rows],
            "total": int(total or 0),
            "as_of": _iso(datetime.now()),  # noqa: DTZ005
        }
    finally:
        session.close()


def ack(tenant_id: str, alert_id: str, username: str) -> dict | None:
    """确认一条预警。不存在 ⇒ `None`（路由转 404）。"""
    from ..models.utilities import InvAlert

    tenant_id = _tenant_of(tenant_id)
    alert_id = str(alert_id or "").strip()
    if not tenant_id or not alert_id:
        return None
    session = _session()
    try:
        row = session.query(InvAlert).filter(
            InvAlert.tenant_id == tenant_id,
            InvAlert.id == alert_id).first()
        if row is None:
            return None
        row.status = "ack"
        row.acked_by = str(username or "")[:64]
        row.acked_at = datetime.now()  # noqa: DTZ005
        row.updated_at = row.acked_at
        session.commit()
        return {"id": row.id, "status": row.status,
                "acked_by": row.acked_by, "acked_at": _iso(row.acked_at)}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


