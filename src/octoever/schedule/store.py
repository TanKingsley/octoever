"""
调度管理 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import hashlib
import json
import threading
import time as _time
from dataclasses import dataclass, field
from pathlib import Path
from ..config import settings


def _hash_id(text: str) -> str:
    return hashlib.md5(text.strip().encode()).hexdigest()[:12]


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")


# ═══════════════════════════════════════════════════════════
# 数据模型
# ═══════════════════════════════════════════════════════════


@dataclass
class SchedulePolicy:
    """调度策略 —— 支持优先级/限流/任务链/定时预留 4 种类型。"""

    id: str = ""
    name: str = ""              # 策略名称
    enabled: bool = True

    # ── 基础 ──
    policy_type: str = "priority"  # priority | rate_limit | scheduled_reserve
    scope_type: str = "all"        # all | config | user
    scope_ids: list[str] = field(default_factory=list)

    # ── 配置（JSON，按类型结构不同）──
    config: dict = field(default_factory=dict)

    # 优先级策略 config 示例：
    # {"default_priority":5, "boost_conditions":[...], "preemption":true}

    # 限流策略 config 示例：
    # {"dimension":"global","max_concurrent":10,"overflow":"queue",
    #  "max_queue":100,"queue_timeout":30,"reserved_slots":3}

    # 任务链 config 示例：
    # {"nodes":[...], "checkpoint":true, "max_retry":3}

    # 定时预留 config 示例：
    # {"reserved_slots":3, "slots":[{start:"02:00",end:"06:00",repeat:"daily"}]}

    sort_order: int = 0
    created_at: str = ""
    updated_at: str = ""


# ═══════════════════════════════════════════════════════════
# JSON backend
# ═══════════════════════════════════════════════════════════

class ScheduleStore:
    """调度数据持久化存储（MySQL octoever_meta）。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._lock = threading.Lock()
        self._policies: dict[str, SchedulePolicy] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._load()
            self._loaded = True

    def _load(self) -> None:
        from ..models.base import get_meta_session
        from ..models.schedule import SchedulePolicy as SPModel

        session = get_meta_session()
        try:
            rows = session.query(SPModel).filter(
                SPModel.tenant_id == self._tenant_id,
            ).all()
            self._policies = {}
            for r in rows:
                p = SchedulePolicy(
                    id=r.id, name=r.name or "", enabled=bool(r.enabled),
                    policy_type=r.policy_type or "priority",
                    scope_type=r.scope_type or "all",
                    scope_ids=r.scope_ids if r.scope_ids else [],
                    config=r.config if r.config else {},
                    sort_order=r.sort_order or 0,
                    created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                )
                self._policies[p.id] = p
        finally:
            session.close()

    def list(self) -> list[SchedulePolicy]:
        self._ensure_loaded()
        return sorted(self._policies.values(), key=lambda p: p.sort_order)

    def get(self, pid: str) -> SchedulePolicy | None:
        self._ensure_loaded()
        return self._policies.get(pid)

    def create(self, p: SchedulePolicy) -> SchedulePolicy:
        from ..models.base import get_meta_session
        from ..models.schedule import SchedulePolicy as SPModel

        self._ensure_loaded()
        if not p.id:
            p.id = _hash_id(p.name + _now())
        p.created_at = p.created_at or _now()
        p.updated_at = _now()

        session = get_meta_session()
        try:
            row = SPModel(
                id=p.id, tenant_id=self._tenant_id, name=p.name,
                enabled=p.enabled, policy_type=p.policy_type,
                scope_type=p.scope_type, scope_ids=p.scope_ids,
                config=p.config, sort_order=p.sort_order,
                created_at=p.created_at, updated_at=p.updated_at,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._policies[p.id] = p
        return p

    def update(self, pid: str, data: dict) -> SchedulePolicy | None:
        from ..models.base import get_meta_session
        from ..models.schedule import SchedulePolicy as SPModel

        self._ensure_loaded()
        allowed = {"name", "enabled", "policy_type", "scope_type", "scope_ids", "config", "sort_order"}

        session = get_meta_session()
        try:
            row = session.query(SPModel).filter(
                SPModel.id == pid,
                SPModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in data.items():
                if k in allowed and hasattr(row, k):
                    setattr(row, k, v)
            row.updated_at = _now()
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            p = self._policies.get(pid)
            if p:
                for k, v in data.items():
                    if k in allowed:
                        setattr(p, k, v)
                p.updated_at = _now()
                return p
        return None

    def delete(self, pid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.schedule import SchedulePolicy as SPModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(SPModel).filter(
                SPModel.id == pid,
                SPModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            if pid in self._policies:
                del self._policies[pid]
                return True
        return False


# ── 单例 ──

_stores: dict[str, ScheduleStore] = {}
_store_lock = threading.Lock()


def get_schedule_store(tenant_id: str = "default") -> ScheduleStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ScheduleStore(tenant_id)
        return _stores[tenant_id]
