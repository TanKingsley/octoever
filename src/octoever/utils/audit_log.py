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
            e = AuditEntry(id=uuid.uuid4().hex[:8], timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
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

    def action_types(self) -> list[dict]:
        """返回已有的操作类型及其颜色和计数（英文旧名自动归并到中文名）。"""
        # 旧英文 → 新中文映射（兼容历史数据）
        legacy_map = {
            "login": "登录",
            "query": "查询",
            "config": "配置变更",
            "user_mgmt": "用户管理",
            "role_change": "角色变更",
            "password_change": "密码修改",
            "user_invite": "邀请用户",
            "session_revoke": "会话注销",
            "totp_enable": "启用二次验证",
            "totp_disable": "关闭二次验证",
            "email": "邮件配置",
            "execute": "SQL执行",
            "analyze": "轻量分析",
            "semantic": "语义层配置",
            "board": "看板管理",
            "favorite": "收藏管理",
            "share": "分享管理",
            "fewshot": "示例管理",
            "annotation": "标注管理",
            "feedback": "洞察反馈",
            "report": "报告导出",
        }
        # 预定义颜色映射（按中文名）
        colors = {
            "登录":       {"bg": "#d1fae5", "fg": "#065f46"},
            "密码修改":   {"bg": "#fef3c7", "fg": "#92400e"},
            "会话注销":   {"bg": "#f1f5f9", "fg": "#475569"},
            "用户管理":   {"bg": "#fee2e2", "fg": "#991b1b"},
            "角色变更":   {"bg": "#ffedd5", "fg": "#9a3412"},
            "邀请用户":   {"bg": "#ccfbf1", "fg": "#0f766e"},
            "配置变更":   {"bg": "#fef9c3", "fg": "#854d0e"},
            "邮件配置":   {"bg": "#e0f2fe", "fg": "#0369a1"},
            "查询":       {"bg": "#eef2ff", "fg": "#4f46e5"},
            "SQL执行":    {"bg": "#ede9fe", "fg": "#7c3aed"},
            "轻量分析":   {"bg": "#cffafe", "fg": "#0e7490"},
            "报告导出":   {"bg": "#ffe4e6", "fg": "#be123c"},
            "语义层配置": {"bg": "#fce7f3", "fg": "#9d174d"},
            "看板管理":   {"bg": "#dbeafe", "fg": "#1e40af"},
            "收藏管理":   {"bg": "#fef3c7", "fg": "#b45309"},
            "分享管理":   {"bg": "#dcfce7", "fg": "#15803d"},
            "示例管理":   {"bg": "#f3e8ff", "fg": "#7c3aed"},
            "标注管理":   {"bg": "#ecfccb", "fg": "#4d7c0f"},
            "洞察反馈":   {"bg": "#fff7ed", "fg": "#c2410c"},
        }
        self._ensure_loaded()
        with self._lock:
            counts: dict[str, int] = {}
            for e in self._entries:
                name = legacy_map.get(e.action, e.action)  # 归并旧英文名
                counts[name] = counts.get(name, 0) + 1
        result = []
        for action, count in sorted(counts.items(), key=lambda x: -x[1]):
            c = colors.get(action, {"bg": "#f5f5f4", "fg": "#78716c"})
            result.append({"action": action, "count": count, "bg": c["bg"], "fg": c["fg"]})
        return result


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


def get_action_types() -> list[dict]:
    """获取已有的操作类型（供 API 使用）。"""
    try:
        return get_audit_log().action_types()
    except Exception:
        return []
