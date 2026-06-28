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


_MIN_PASSWORD_LENGTH = 8


def validate_password_strength(password: str) -> str | None:
    """校验密码强度。返回 None=通过，否则返回错误提示。"""
    if len(password) < _MIN_PASSWORD_LENGTH:
        return f"密码至少 {_MIN_PASSWORD_LENGTH} 个字符"
    has_alpha = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not has_alpha:
        return "密码需包含字母"
    if not has_digit:
        return "密码需包含数字"
    return None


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

    def change_password(self, username: str, old_password: str, new_password: str) -> bool:
        """修改用户密码（验证旧密码 + 写入新哈希）。返回 True=成功。"""
        ok, user = self.authenticate(username, old_password)
        if not ok or user is None:
            return False
        self._ensure_loaded()
        with self._lock:
            user.password_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
            self._save()
        return True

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
