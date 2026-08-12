"""
DML 审批存储 —— 支持 JSON 文件和 MySQL 两种后端，含 SSE 推送通知。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass, field

from ..config import settings

logger = logging.getLogger(__name__)

# SSE 通知队列（全局，所有审批操作都推送）
_notify_queues: list[asyncio.Queue] = []
_notify_lock = threading.Lock()


def subscribe() -> asyncio.Queue:
    """SSE 订阅：返回一个新的通知队列。"""
    q: asyncio.Queue = asyncio.Queue()
    with _notify_lock:
        _notify_queues.append(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    """取消订阅。"""
    with _notify_lock:
        try:
            _notify_queues.remove(q)
        except ValueError:
            pass


def _notify(event: dict) -> None:
    """向所有已连接的 SSE 客户端推送通知。"""
    with _notify_lock:
        dead: list[asyncio.Queue] = []
        for q in _notify_queues:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            try:
                _notify_queues.remove(q)
            except ValueError:
                pass


@dataclass
class ApprovalEntry:
    id: str = ""
    question: str = ""
    sql: str = ""
    submitter: str = ""
    status: str = "pending"  # pending | approved | rejected
    reviewer: str = ""
    created_at: str = ""
    reviewed_at: str = ""
    error: str = ""          # 执行失败的错误信息



class ApprovalStore:
    """审批存储（MySQL octoever_meta）。"""

    MAX_ENTRIES = 200

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    def _orm_to_entry(self, row) -> ApprovalEntry:
        return ApprovalEntry(
            id=row.id,
            question=row.question or "",
            sql=row.sql or "",
            submitter=row.submitter or "",
            status=row.status or "pending",
            reviewer=row.reviewer or "",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            reviewed_at=row.reviewed_at.strftime("%Y-%m-%d %H:%M:%S") if row.reviewed_at else "",
            error=row.error or "",
        )

    def submit(self, question: str, sql: str, submitter: str) -> ApprovalEntry:
        import uuid as _uuid
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import ApprovalEntry as ApprovalModel

        entry_id = _uuid.uuid4().hex[:12]
        session = get_meta_session()
        try:
            row = ApprovalModel(
                id=entry_id,
                tenant_id=self._tenant_id,
                question=question,
                sql=sql,
                submitter=submitter,
                status="pending",
                created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        logger.info(f"审批已提交: id={entry_id}, by={submitter}")
        _notify({"type": "new_approval", "id": entry_id, "submitter": submitter})
        return self._orm_to_entry(row)

    def list_pending(self) -> list[ApprovalEntry]:
        from ..models.base import get_meta_session
        from ..models.utilities import ApprovalEntry as ApprovalModel

        session = get_meta_session()
        try:
            rows = session.query(ApprovalModel).filter(
                ApprovalModel.tenant_id == self._tenant_id,
                ApprovalModel.status == "pending",
            ).all()
            return [self._orm_to_entry(r) for r in rows]
        finally:
            session.close()

    def history(self, username: str = "") -> list[ApprovalEntry]:
        from ..models.base import get_meta_session
        from ..models.utilities import ApprovalEntry as ApprovalModel

        session = get_meta_session()
        try:
            q = session.query(ApprovalModel).filter(
                ApprovalModel.tenant_id == self._tenant_id,
            )
            if username:
                q = q.filter(ApprovalModel.submitter == username)
            return [self._orm_to_entry(r) for r in q.all()]
        finally:
            session.close()

    def approve(self, entry_id: str, reviewer: str) -> ApprovalEntry | None:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import ApprovalEntry as ApprovalModel

        session = get_meta_session()
        try:
            row = session.query(ApprovalModel).filter(
                ApprovalModel.id == entry_id,
                ApprovalModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            row.status = "approved"
            row.reviewer = reviewer
            row.reviewed_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            session.commit()
            entry = self._orm_to_entry(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        logger.info(f"审批已通过: id={entry_id}, by={reviewer}")
        _notify({"type": "approval_result", "id": entry_id, "status": "approved"})
        return entry

    def reject(self, entry_id: str, reviewer: str) -> ApprovalEntry | None:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import ApprovalEntry as ApprovalModel

        session = get_meta_session()
        try:
            row = session.query(ApprovalModel).filter(
                ApprovalModel.id == entry_id,
                ApprovalModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            row.status = "rejected"
            row.reviewer = reviewer
            row.reviewed_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            session.commit()
            entry = self._orm_to_entry(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        logger.info(f"审批已拒绝: id={entry_id}, by={reviewer}")
        _notify({"type": "approval_result", "id": entry_id, "status": "rejected"})
        return entry

    def get(self, entry_id: str) -> ApprovalEntry | None:
        from ..models.base import get_meta_session
        from ..models.utilities import ApprovalEntry as ApprovalModel

        session = get_meta_session()
        try:
            row = session.query(ApprovalModel).filter(
                ApprovalModel.id == entry_id,
                ApprovalModel.tenant_id == self._tenant_id,
            ).first()
            return self._orm_to_entry(row) if row else None
        finally:
            session.close()


# ── 全局单例 ─────────────────────────────────────────────────────────────

_stores: dict[str, ApprovalStore] = {}
_lock = threading.Lock()


def get_approval_store(tenant_id: str = "default") -> ApprovalStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ApprovalStore(tenant_id=tenant_id)
        return _stores[tenant_id]
