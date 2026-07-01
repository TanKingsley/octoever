"""
操作审计日志 —— JSON 文件持久化，记录关键操作。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

import logging

from ..config import settings

logger = logging.getLogger(__name__)
MAX_ENTRIES = settings.audit_max_entries


@dataclass
class AuditEntry:
    """一条审计日志。"""
    id: str
    timestamp: str
    user: str
    action: str       # query | config | semantic | user_mgmt | login
    detail: str       # 操作描述
    ip: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class AuditLog:
    """线程安全的审计日志存储（环形缓冲，最多500条）。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "audit_log.json"
        self._lock = threading.Lock()
        self._entries: list[AuditEntry] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded: return
        with self._lock:
            if self._loaded: return
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    self._entries = [AuditEntry(**e) for e in raw[-MAX_ENTRIES:]]
                except Exception as e:
                    logger.warning(f"审计日志读取失败: {e}")
                    self._entries = []
            self._loaded = True

    def _save(self) -> None:
        data = [e.to_dict() for e in self._entries[-MAX_ENTRIES:]]
        from .atomic_write import atomic_write_json
        atomic_write_json(self._path, data)

    def log(self, user: str, action: str, detail: str, ip: str = "") -> AuditEntry:
        self._ensure_loaded()
        with self._lock:
            e = AuditEntry(id=uuid.uuid4().hex[:8], timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
                           user=user, action=action, detail=detail, ip=ip)
            self._entries.append(e)
            if len(self._entries) > MAX_ENTRIES:
                self._entries = self._entries[-MAX_ENTRIES:]
            self._save()
            return e

    def list(self, limit: int = 100, action: str = "") -> list[AuditEntry]:
        self._ensure_loaded()
        with self._lock:
            items = self._entries
            if action:
                items = [e for e in items if e.action == action]
            return list(reversed(items[-limit:]))


# 全局单例
_store: AuditLog | None = None
_lock = threading.Lock()


def get_audit_log() -> AuditLog:
    global _store
    if _store is None:
        with _lock:
            if _store is None:
                _store = AuditLog()
    return _store


def audit(user: str, action: str, detail: str, ip: str = "") -> None:
    """便捷记录函数。"""
    try:
        get_audit_log().log(user, action, detail, ip)
    except Exception as e:
        logger.warning(f"审计日志写入失败: {e}")


def list_audit_logs(limit: int = 500, action: str = "") -> list[dict]:
    """获取审计日志列表（供 API 使用）。返回 dict 列表以便 JSON 序列化。"""
    try:
        entries = get_audit_log().list(limit=limit, action=action)
        return [e.to_dict() for e in entries]
    except Exception:
        return []
