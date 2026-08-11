"""
DML 审批存储 —— JSON 文件持久化，SSE 推送通知。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass, field

from ..config import settings
from .atomic_write import atomic_write_json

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
    """线程安全的审批存储。"""

    _MAX_ENTRIES = 200

    def __init__(self, tenant_id: str = "default"):
        from pathlib import Path
        self._path = Path(settings.project_root) / "data" / tenant_id / "approvals.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._entries: list[ApprovalEntry] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    self._entries = [ApprovalEntry(**r) for r in raw]
                except Exception:
                    self._entries = []
            self._loaded = True

    def _save(self) -> None:
        import dataclasses
        data = [dataclasses.asdict(e) for e in self._entries[-self._MAX_ENTRIES:]]
        atomic_write_json(self._path, data)

    def submit(self, question: str, sql: str, submitter: str) -> ApprovalEntry:
        """提交审批。"""
        import uuid
        from datetime import datetime, timezone
        self._ensure_loaded()
        entry = ApprovalEntry(
            id=uuid.uuid4().hex[:12],
            question=question,
            sql=sql,
            submitter=submitter,
            status="pending",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with self._lock:
            self._entries.append(entry)
            self._save()
        logger.info(f"审批已提交: id={entry.id}, by={submitter}")
        # 通知所有 admin
        _notify({"type": "new_approval", "id": entry.id, "submitter": submitter})
        return entry

    def list_pending(self) -> list[ApprovalEntry]:
        """admin 查看待审批列表。"""
        self._ensure_loaded()
        return [e for e in self._entries if e.status == "pending"]

    def history(self, username: str = "") -> list[ApprovalEntry]:
        """查看审批历史。username 为空返回全部，非空返回该用户的。"""
        self._ensure_loaded()
        if username:
            return [e for e in self._entries if e.submitter == username]
        return list(self._entries)

    def approve(self, entry_id: str, reviewer: str) -> ApprovalEntry | None:
        """批准。"""
        self._ensure_loaded()
        from datetime import datetime, timezone
        with self._lock:
            for e in self._entries:
                if e.id == entry_id:
                    e.status = "approved"
                    e.reviewer = reviewer
                    e.reviewed_at = datetime.now(timezone.utc).isoformat()
                    self._save()
                    logger.info(f"审批已通过: id={entry_id}, by={reviewer}")
                    _notify({"type": "approval_result", "id": entry_id, "status": "approved"})
                    return e
        return None

    def reject(self, entry_id: str, reviewer: str) -> ApprovalEntry | None:
        """拒绝。"""
        self._ensure_loaded()
        from datetime import datetime, timezone
        with self._lock:
            for e in self._entries:
                if e.id == entry_id:
                    e.status = "rejected"
                    e.reviewer = reviewer
                    e.reviewed_at = datetime.now(timezone.utc).isoformat()
                    self._save()
                    logger.info(f"审批已拒绝: id={entry_id}, by={reviewer}")
                    _notify({"type": "approval_result", "id": entry_id, "status": "rejected"})
                    return e
        return None

    def get(self, entry_id: str) -> ApprovalEntry | None:
        self._ensure_loaded()
        for e in self._entries:
            if e.id == entry_id:
                return e
        return None


# 全局单例
_stores: dict[str, ApprovalStore] = {}
_lock = threading.Lock()


def get_approval_store(tenant_id: str = "default") -> ApprovalStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ApprovalStore(tenant_id=tenant_id)
        return _stores[tenant_id]
