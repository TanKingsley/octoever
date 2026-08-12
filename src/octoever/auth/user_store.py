"""
用户持久化存储 —— JSON 文件，管理用户/密码/租户映射。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, asdict, field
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
    tenant_id: str = "default"
    tenant_ids: list[str] = field(default_factory=lambda: ["default"])
    role: str = "user"          # admin | analyst | editor | viewer
    # 账户概览
    nickname: str = ""          # 显示名
    email: str = ""             # 邮箱（用于邀请）
    avatar: str = ""            # 头像（base64 data URL）
    created_at: str = ""        # ISO datetime，注册时间
    last_login_at: str = ""     # ISO datetime，最近登录
    # 安全
    token_version: int = 1      # JWT 失效控制，密码修改时递增
    totp_secret: str = ""       # TOTP 密钥
    totp_enabled: bool = False  # 是否已启用二次验证
    must_change_password: bool = False  # 首次登录强制修改密码
    failed_login_attempts: int = 0      # 连续登录失败次数
    locked_until: str = ""              # 锁定到期时间（ISO datetime）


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
    """线程安全的用户存储。支持跨进程 Token 失效（通过文件 mtime 检查）。"""

    def __init__(self, file_path: str | None = None):
        self._file_path = Path(file_path or settings.project_root / "data" / DEFAULT_USERS_FILE)
        self._lock = threading.Lock()
        self._users: dict[str, User] = {}
        self._loaded = False
        self._mtime: float = 0  # 上次加载时文件的修改时间

    def _ensure_loaded(self):
        # 1. 已加载但文件被其他进程修改 → 强制重读（保障跨进程 token_version 一致性）
        if self._loaded:
            try:
                current_mtime = self._file_path.stat().st_mtime
                if current_mtime > self._mtime + 0.01:  # 容忍浮点误差
                    self._loaded = False
            except FileNotFoundError:
                pass  # 文件不存在则保持当前内存数据

        if self._loaded:
            return

        with self._lock:
            # 2. 双重检查：防止多个线程同时发现过期后重复加载
            if self._loaded:
                return
            if self._file_path.exists():
                import json
                try:
                    raw = json.loads(self._file_path.read_text(encoding="utf-8"))
                    # 多租户迁移：补齐 tenant_ids 字段
                    for u in raw:
                        if "tenant_ids" not in u or not u["tenant_ids"]:
                            u["tenant_ids"] = [u.get("tenant_id", "default")]
                        if "tenant_id" not in u:
                            u["tenant_id"] = u["tenant_ids"][0] if u["tenant_ids"] else "default"
                    self._users = {u["username"]: User(**u) for u in raw}
                except Exception:
                    self._users = {}
            if not self._users:
                # 创建默认管理员
                self._users["admin"] = User(
                    username="admin",
                    password_hash=bcrypt.hashpw(b"@staticpw110", bcrypt.gensalt()).decode(),
                    tenant_id="default",
                    tenant_ids=["default"],
                    role="super_admin",
                    must_change_password=True,
                )
                # 创建体验账户
                self._users["test"] = User(
                    username="test",
                    password_hash=bcrypt.hashpw(b"Aa123456", bcrypt.gensalt()).decode(),
                    tenant_id="default",
                    tenant_ids=["default"],
                    role="viewer",
                )
                self._save()
            # 3. 记录加载时的 mtime
            try:
                self._mtime = self._file_path.stat().st_mtime
            except FileNotFoundError:
                self._mtime = 0
            self._loaded = True

    def _save(self):
        """持久化并更新 mtime，避免后续 _ensure_loaded 误判为外部变更而回退数据。"""
        data = [asdict(u) for u in self._users.values()]
        atomic_write_json(self._file_path, data)
        try:
            self._mtime = self._file_path.stat().st_mtime
        except FileNotFoundError:
            self._mtime = 0

    def authenticate(self, username: str, password: str) -> tuple[bool, User | None, str]:
        """验证用户名密码。返回 (成功, 用户, 错误信息)。

        错误信息可能为：
        - "用户不存在"
        - "账户已被锁定，请 {} 后重试"
        - "密码错误，还可尝试 {} 次"
        - "密码错误，账户已被锁定"
        """
        self._ensure_loaded()
        with self._lock:
            user = self._users.get(username)
        if not user:
            return False, None, "用户不存在"

        # admin/super_admin 不参与锁定（防止唯一管理员被锁后无法解锁）
        is_admin = (user.role in ("admin", "super_admin"))

        # 检查是否被锁定
        if not is_admin and user.locked_until:
            from datetime import datetime as _dt, timezone as _tz
            try:
                locked_dt = _dt.fromisoformat(user.locked_until)
                if locked_dt > _dt.now(_tz.utc):
                    return False, user, f"账户已被锁定，请 {locked_dt.strftime('%H:%M')} 后重试"
            except (ValueError, TypeError):
                pass  # 时间格式坏了，继续校验

        max_attempts = settings.max_login_attempts
        lockout_minutes = settings.login_lockout_minutes

        if bcrypt.checkpw(password.encode(), user.password_hash.encode()):
            # 登录成功 → 重置失败计数
            user.failed_login_attempts = 0
            user.locked_until = ""
            self._save()
            return True, user, ""

        # admin 不累加失败计数（防止唯一管理员被锁）
        if is_admin:
            return False, user, "密码错误"

        # 登录失败 → 累加计数
        user.failed_login_attempts = user.failed_login_attempts + 1
        remaining = max_attempts - user.failed_login_attempts

        if user.failed_login_attempts >= max_attempts:
            from datetime import datetime as _dt, timezone as _tz, timedelta as _td
            user.locked_until = (_dt.now(_tz.utc) + _td(minutes=lockout_minutes)).isoformat()
            self._save()
            return False, user, f"密码错误，账户已被锁定 {lockout_minutes} 分钟"

        self._save()
        return False, user, f"密码错误，还可尝试 {remaining} 次"

    def get(self, username: str) -> User | None:
        self._ensure_loaded()
        with self._lock:
            return self._users.get(username)

    def create(self, username: str, password: str, tenant_id: str = "default",
               tenant_ids: list[str] | None = None, role: str = "user") -> User:
        self._ensure_loaded()
        with self._lock:
            tids = tenant_ids if tenant_ids else [tenant_id]
            user = User(
                username=username,
                password_hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
                tenant_id=tenant_id,
                tenant_ids=tids,
                role=role,
            )
            self._users[username] = user
            self._save()
        return user

    def list_all(self) -> list[User]:
        self._ensure_loaded()
        with self._lock:
            return list(self._users.values())

    def list_by_tenant(self, tenant_id: str) -> list[User]:
        """返回指定租户下的所有用户（检查 tenant_ids 列表）。"""
        self._ensure_loaded()
        with self._lock:
            return [u for u in self._users.values() if tenant_id in u.tenant_ids]

    def change_password(self, username: str, old_password: str, new_password: str) -> tuple[bool, str | None]:
        """修改用户密码（验证旧密码 + 写入新哈希 + 递增 token_version）。
        返回 (True, new_token) 或 (False, None)。"""
        ok, user, _ = self.authenticate(username, old_password)
        if not ok or user is None:
            return False, None
        self._ensure_loaded()
        with self._lock:
            user.password_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
            user.token_version += 1
            user.must_change_password = False  # 已修改密码，清除强制修改标记
            self._save()
        # 签发新 token（旧 token 因 tv 不匹配立即失效）
        from .jwt_handler import create_token
        new_token = create_token(user.username, user.tenant_id, user.role, token_version=user.token_version)
        return True, new_token

    def record_login(self, username: str):
        """记录登录时间。"""
        self._ensure_loaded()
        import time
        with self._lock:
            user = self._users.get(username)
            if user:
                user.last_login_at = time.strftime("%Y-%m-%d %H:%M:%S")
                self._save()

    def update_profile(self, username: str, nickname: str | None = None,
                       email: str | None = None, avatar: str | None = None) -> bool:
        """更新用户账户信息。返回 True=成功。"""
        self._ensure_loaded()
        with self._lock:
            user = self._users.get(username)
            if not user:
                return False
            if nickname is not None:
                user.nickname = nickname
            if email is not None:
                # 检查邮箱唯一性
                for other in self._users.values():
                    if other.username != username and other.email == email and email:
                        return False
                user.email = email
            if avatar is not None:
                user.avatar = avatar
            self._save()
        return True

    def get_by_email(self, email: str) -> User | None:
        """按邮箱查找用户。"""
        self._ensure_loaded()
        with self._lock:
            for u in self._users.values():
                if u.email == email and email:
                    return u
        return None

    def delete(self, username: str) -> bool:
        """删除用户。保护最后一位 admin 不可删除。"""
        self._ensure_loaded()
        with self._lock:
            if username not in self._users:
                return False
            # 至少保留 1 名管理员（admin 或 super_admin）
            admins = [u for u in self._users.values() if u.role in ("admin", "super_admin")]
            if len(admins) <= 1 and username in {a.username for a in admins}:
                return False
            del self._users[username]
            self._save()
            return True
