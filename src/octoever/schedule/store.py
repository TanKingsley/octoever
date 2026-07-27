"""调度管理 —— 数据模型与 JSON 持久化。"""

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
    policy_type: str = "priority"  # priority | rate_limit | task_chain | scheduled_reserve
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
# 存储层
# ═══════════════════════════════════════════════════════════

class ScheduleStore:
    """调度数据持久化存储（JSON 文件）。"""

    def __init__(self, tenant_id: str = "default"):
        base = Path(settings.project_root) / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "schedule_policies.json"
        self._policies: dict[str, SchedulePolicy] = {}
        self._lock = threading.Lock()
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    data = json.loads(self._path.read_text())
                    self._policies = {e["id"]: SchedulePolicy(**e) for e in data}
                except Exception:
                    pass
            self._loaded = True

    def _save(self) -> None:
        data = [{"id": p.id, "name": p.name, "enabled": p.enabled,
                 "policy_type": p.policy_type, "scope_type": p.scope_type,
                 "scope_ids": p.scope_ids, "config": p.config,
                 "sort_order": p.sort_order, "created_at": p.created_at, "updated_at": p.updated_at}
                for p in self._policies.values()]
        self._path.write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def list(self) -> list[SchedulePolicy]:
        self._ensure_loaded()
        return sorted(self._policies.values(), key=lambda p: p.sort_order)

    def get(self, pid: str) -> SchedulePolicy | None:
        self._ensure_loaded()
        return self._policies.get(pid)

    def create(self, p: SchedulePolicy) -> SchedulePolicy:
        self._ensure_loaded()
        if not p.id:
            p.id = _hash_id(p.name + _now())
        p.created_at = p.created_at or _now()
        p.updated_at = _now()
        with self._lock:
            self._policies[p.id] = p
            self._save()
        return p

    def update(self, pid: str, data: dict) -> SchedulePolicy | None:
        self._ensure_loaded()
        p = self._policies.get(pid)
        if not p:
            return None
        allowed = {"name", "enabled", "policy_type", "scope_type", "scope_ids", "config", "sort_order"}
        for k, v in data.items():
            if k in allowed:
                setattr(p, k, v)
        p.updated_at = _now()
        with self._lock:
            self._save()
        return p

    def delete(self, pid: str) -> bool:
        self._ensure_loaded()
        if pid not in self._policies:
            return False
        with self._lock:
            del self._policies[pid]
            self._save()
        return True


# ── 单例 ──

_stores: dict[str, ScheduleStore] = {}
_store_lock = threading.Lock()


def get_schedule_store(tenant_id: str = "default") -> ScheduleStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ScheduleStore(tenant_id)
        return _stores[tenant_id]
