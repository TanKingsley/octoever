"""
用户持久化存储 —— JSON 文件，管理用户/密码/租户映射。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, asdict
from pathlib import Path

import bcrypt

from ..config import settings
from ..utils.atomic_write import atomic_write_json

logger = logging.getLogger(__name__)

DEFAULT_USERS_FILE = "users.json"


@dataclass
class User:
    username: str
    password_hash: str
    tenant_id: str
    role: str = "user"  # "admin" | "user"


class UserStore:
    """线程安全的用户存储。"""

    def __init__(self, file_path: str | None = None):
        self._file_path = Path(file_path or settings.project_root / "data" / DEFAULT_USERS_FILE)
        self._lock = threading.Lock()
        self._users: dict[str, User] = {}
        self._loaded = False

    def _ensure_loaded(self):
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._file_path.exists():
                import json
                try:
                    raw = json.loads(self._file_path.read_text(encoding="utf-8"))
                    self._users = {u["username"]: User(**u) for u in raw}
                except Exception:
                    self._users = {}
            if not self._users:
                # 创建默认管理员
                self._users["admin"] = User(
                    username="admin",
                    password_hash=bcrypt.hashpw(b"admin123", bcrypt.gensalt()).decode(),
                    tenant_id="default",
                    role="admin",
                )
                self._save()
            self._loaded = True

    def _save(self):
        data = [asdict(u) for u in self._users.values()]
        atomic_write_json(self._file_path, data)

    def authenticate(self, username: str, password: str) -> tuple[bool, User | None]:
        """验证用户名密码。"""
        self._ensure_loaded()
        with self._lock:
            user = self._users.get(username)
        if not user:
            return False, None
        if bcrypt.checkpw(password.encode(), user.password_hash.encode()):
            return True, user
        return False, None

    def get(self, username: str) -> User | None:
        self._ensure_loaded()
        with self._lock:
            return self._users.get(username)

    def create(self, username: str, password: str, tenant_id: str, role: str = "user") -> User:
        self._ensure_loaded()
        with self._lock:
            user = User(
                username=username,
                password_hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
                tenant_id=tenant_id,
                role=role,
            )
            self._users[username] = user
            self._save()
        return user

    def list_all(self) -> list[User]:
        self._ensure_loaded()
        with self._lock:
            return list(self._users.values())

    def delete(self, username: str) -> bool:
        if username == "admin":
            return False  # 保护默认管理员
        self._ensure_loaded()
        with self._lock:
            if username in self._users:
                del self._users[username]
                self._save()
                return True
        return False
