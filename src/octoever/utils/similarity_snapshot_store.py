"""全库串并挖掘的结果快照（`entity_graph_similarity_snapshots`）。

## 为什么与运行台账分表

挖掘**不是一次研判运行**：没有线索、不建图、不调模型。写成 `entity_graph_runs`
行会让驾驶舱的三个分母（运行数 / 步数 / 失败率）一起变味。

## 三态（与全库挖掘载荷一一对应）

- 有带 payload 的行 ⇒ `evaluated=True`；
- 只有降级行 ⇒ `evaluated=False` + `degraded` 原因码；
- 没有行 ⇒ **从没挖过**（⚠️ 与「挖过、0 组」不是一回事）。

🔴 `latest_*` 一律**优先取最近一条带 payload 的行**（与台账
`latest_similarity` 同一条理由）：最近一次挖掘降级了，不代表上一次的真候选簇
作废 —— 成员集合没变，簇 id 就还认。

## 写路径纪律

挖掘是**旁路后台任务**，写快照 fail-soft（记 warning 继续）：⛔ 不许因为存不下
结果就让调度循环反复报错。读路径失败同样返回 `None`（"没有快照"），
⛔ 不许抛给串并屏。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import Any

__all__ = ["latest_any", "latest_with_payload", "save", "update_payload"]

logger = logging.getLogger(__name__)

#: 每个租户保留多少份快照（历史只用于排查；串并屏永远只看最近一份）。
KEEP = 20


def _row_dict(row) -> dict[str, Any]:
    payload = None
    raw = getattr(row, "payload", None)
    if raw:
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            payload = None
    return {
        "id": row.id,
        "created_at": getattr(row, "created_at", None),
        "run_by": getattr(row, "run_by", "") or "",
        "trigger": getattr(row, "trigger", "") or "",
        "evaluated": getattr(row, "evaluated", None),
        "degraded": getattr(row, "degraded", "") or "",
        "case_count": int(getattr(row, "case_count", 0) or 0),
        "payload": payload if isinstance(payload, dict) else None,
    }


def _query(tenant_id: str):
    """`(session, base_query, model)`；租户为空 ⇒ 三项都 `None`。

    🔴 模型必须一起返回：只在 `_query` 里局部 import，调用方拼过滤条件时会
    `NameError` —— 而它被 fail-soft 吞掉，表现成「没有快照」（静默空）。
    """
    from ..models.base import get_meta_session
    from ..models.utilities import EntityGraphSimilaritySnapshot

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        return None, None, None
    session = get_meta_session()
    base = session.query(EntityGraphSimilaritySnapshot).filter(
        EntityGraphSimilaritySnapshot.tenant_id == tenant_id)
    return session, base, EntityGraphSimilaritySnapshot


def latest_with_payload(tenant_id: str) -> dict[str, Any] | None:
    """最近一条**有候选簇 JSON** 的快照；没有 ⇒ `None`。"""
    session, base, model = _query(tenant_id)
    if session is None:
        return None
    try:
        row = (base.filter(model.payload.isnot(None), model.payload != "")
               .order_by(model.created_at.desc()).first())
        return _row_dict(row) if row is not None else None
    except Exception as e:  # noqa: BLE001 —— 读快照失败只等于"没有快照"
        logger.warning("串并挖掘快照读取失败（tenant=%s）：%s", tenant_id, e)
        return None
    finally:
        session.close()


def latest_any(tenant_id: str) -> dict[str, Any] | None:
    """最近一条快照（含降级行）；没有 ⇒ `None`。"""
    session, base, model = _query(tenant_id)
    if session is None:
        return None
    try:
        row = base.order_by(model.created_at.desc()).first()
        return _row_dict(row) if row is not None else None
    except Exception as e:  # noqa: BLE001
        logger.warning("串并挖掘快照读取失败（tenant=%s）：%s", tenant_id, e)
        return None
    finally:
        session.close()


def save(tenant_id: str, *, evaluated: bool, payload: dict | None,
         degraded: str = "", case_count: int = 0, run_by: str = "",
         trigger: str = "mine", at: datetime | None = None) -> bool:
    """落一份快照（fail-soft）。返回是否写入成功。

    🔴 `payload` 只在 `evaluated=True` 时写；降级行留 `NULL` —— 这样
    `latest_with_payload` 能找到上一次的真候选簇（与台账同一条规则）。
    """
    from ..models.base import get_meta_session
    from ..models.utilities import EntityGraphSimilaritySnapshot

    tenant_id = str(tenant_id or "").strip()
    if not tenant_id:
        return False
    body = None
    if evaluated:
        try:
            body = json.dumps(payload if isinstance(payload, dict) else {},
                              ensure_ascii=False)
        except (TypeError, ValueError) as e:
            logger.warning("串并挖掘快照序列化失败（tenant=%s）：%s", tenant_id, e)
            return False
    row = EntityGraphSimilaritySnapshot(
        id=uuid.uuid4().hex[:32],
        tenant_id=tenant_id,
        created_at=at or datetime.now(),  # noqa: DTZ005 —— 与台账同一时区口径
        run_by=str(run_by or "")[:64],
        trigger=str(trigger or "mine")[:16],
        evaluated=bool(evaluated),
        degraded=str(degraded or "")[:32],
        case_count=max(0, int(case_count or 0)),
        payload=body,
    )
    session = get_meta_session()
    try:
        session.add(row)
        session.commit()
    except Exception as e:  # noqa: BLE001 —— 存不下不拖死调度
        session.rollback()
        logger.warning("串并挖掘快照写入失败（tenant=%s）：%s", tenant_id, e)
        return False
    finally:
        session.close()
    _prune(tenant_id)
    # 🆕 新快照 = 串并价值可能变化：只重判「暂不具备条件」名单。best-effort，
    # 失败只记日志，⛔ 不能让挖掘结果因为重判失败而丢掉。
    if (evaluated and isinstance(payload, dict)
            and payload.get("clusters")):
        try:
            from .personnel_store import (
                AUTO_REJUDGE_MAX_CONDITIONAL, rejudge_all_conditional,
            )

            rejudge_all_conditional(
                tenant_id, username=run_by or "snapshot",
                max_conditional=AUTO_REJUDGE_MAX_CONDITIONAL)
        except Exception as e:  # noqa: BLE001
            logger.warning("快照更新后自动重判失败（tenant=%s）：%s",
                           tenant_id, e)
    return True


def update_payload(snapshot_id: str, payload: dict) -> bool:
    """原地回填某份快照的候选簇 JSON（补 `center` 等）。失败返回 False。"""
    from ..models.base import get_meta_session
    from ..models.utilities import EntityGraphSimilaritySnapshot

    try:
        body = json.dumps(payload if isinstance(payload, dict) else {},
                          ensure_ascii=False)
    except (TypeError, ValueError):
        return False
    session = get_meta_session()
    try:
        row = (session.query(EntityGraphSimilaritySnapshot)
               .filter(EntityGraphSimilaritySnapshot.id == snapshot_id)
               .first())
        if row is None:
            return False
        row.payload = body
        session.commit()
        return True
    except Exception as e:  # noqa: BLE001
        session.rollback()
        logger.warning("串并快照回填失败（id=%s）：%s", snapshot_id, e)
        return False
    finally:
        session.close()


def _prune(tenant_id: str) -> None:
    """只留最近 `KEEP` 份（尽力而为）。"""
    from ..models.base import get_meta_session
    from ..models.utilities import EntityGraphSimilaritySnapshot

    session = get_meta_session()
    try:
        stale = (session.query(EntityGraphSimilaritySnapshot.id)
                 .filter(EntityGraphSimilaritySnapshot.tenant_id == tenant_id)
                 .order_by(EntityGraphSimilaritySnapshot.created_at.desc())
                 .offset(KEEP).all())
        if not stale:
            return
        ids = [r[0] for r in stale]
        (session.query(EntityGraphSimilaritySnapshot)
         .filter(EntityGraphSimilaritySnapshot.id.in_(ids))
         .delete(synchronize_session=False))
        session.commit()
    except Exception as e:  # noqa: BLE001 —— 清理失败不影响结果
        session.rollback()
        logger.warning("串并挖掘快照清理失败（tenant=%s）：%s", tenant_id, e)
    finally:
        session.close()
