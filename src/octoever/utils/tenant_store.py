"""
空间（租户）存储 —— JSON 文件持久化，全局元数据。

数据位置: data/tenants.json（根级别，空间是全局概念而非 per-tenant）
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings

logger = __import__("logging").getLogger(__name__)


@dataclass
class Tenant:
    """空间记录。"""
    id: str
    name: str
    description: str = ""
    created_at: str = ""
    user_count: int = 0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "created_at": self.created_at,
        }


class TenantStore:
    """线程安全的空间存储。"""

    def __init__(self):
        self._path = Path(settings.project_root) / "data" / "tenants.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._tenants: dict[str, Tenant] = {}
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
                    for item in raw:
                        t = Tenant(
                            id=item["id"],
                            name=item.get("name", item["id"]),
                            description=item.get("description", ""),
                            created_at=item.get("created_at", ""),
                        )
                        self._tenants[t.id] = t
                except (json.JSONDecodeError, KeyError):
                    self._tenants = {}
            # 确保默认空间存在
            if "default" not in self._tenants:
                import time as _time
                self._tenants["default"] = Tenant(
                    id="default",
                    name="默认空间",
                    description="系统默认空间",
                    created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
                )
                self._save()
            self._refresh_user_counts()
            self._loaded = True

    def _save(self) -> None:
        items = [t.to_dict() for t in self._tenants.values()]
        self._path.write_text(
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _refresh_user_counts(self) -> None:
        """从 users.json 统计各空间用户数（按 tenant_ids 列表计数）。"""
        try:
            users_path = Path(settings.project_root) / "data" / "users.json"
            if users_path.exists():
                users = json.loads(users_path.read_text(encoding="utf-8"))
                counts: dict[str, int] = {}
                for u in users:
                    tids = u.get("tenant_ids", [u.get("tenant_id", "default")])
                    for tid in tids:
                        counts[tid] = counts.get(tid, 0) + 1
                for tid, t in self._tenants.items():
                    t.user_count = counts.get(tid, 0)
        except Exception:
            pass

    def list_all(self) -> list[Tenant]:
        self._ensure_loaded()
        with self._lock:
            self._refresh_user_counts()
            return sorted(
                self._tenants.values(),
                key=lambda t: (t.id != "default", t.name),
            )

    def get(self, tenant_id: str) -> Tenant | None:
        self._ensure_loaded()
        with self._lock:
            return self._tenants.get(tenant_id)

    def exists(self, tenant_id: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            return tenant_id in self._tenants

    def create(self, tenant_id: str, name: str, description: str = "") -> Tenant | None:
        """创建新空间。返回 None 表示 ID 已存在。"""
        import time as _time
        self._ensure_loaded()
        with self._lock:
            if tenant_id in self._tenants:
                return None
            t = Tenant(
                id=tenant_id,
                name=name,
                description=description,
                created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
                user_count=0,
            )
            self._tenants[tenant_id] = t
            self._save()
            logger.info(f"空间已创建: id={tenant_id}, name={name}")
            return t

    def update(self, tenant_id: str, name: str | None = None,
               description: str | None = None) -> Tenant | None:
        """更新空间名称/描述。返回 None 表示不存在。"""
        self._ensure_loaded()
        with self._lock:
            t = self._tenants.get(tenant_id)
            if t is None:
                return None
            if name is not None:
                t.name = name
            if description is not None:
                t.description = description
            self._save()
            logger.info(f"空间已更新: id={tenant_id}")
            return t

    def delete(self, tenant_id: str) -> bool:
        """删除空间。返回 False 表示有用户存在或空间不存在。"""
        self._ensure_loaded()
        with self._lock:
            if tenant_id == "default":
                return False  # 不可删除默认空间
            if tenant_id not in self._tenants:
                return False
            self._refresh_user_counts()
            if self._tenants[tenant_id].user_count > 0:
                return False  # 有用户存在，不允许删除
            del self._tenants[tenant_id]
            self._save()
            logger.info(f"空间已删除: id={tenant_id}")
            return True

    def user_count(self, tenant_id: str) -> int:
        self._ensure_loaded()
        with self._lock:
            self._refresh_user_counts()
            t = self._tenants.get(tenant_id)
            return t.user_count if t else 0


# 全局单例
_store: TenantStore | None = None
_lock = threading.Lock()


def get_tenant_store() -> TenantStore:
    global _store
    with _lock:
        if _store is None:
            _store = TenantStore()
        return _store
