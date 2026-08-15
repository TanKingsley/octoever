"""
用户持久化存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, asdict, field
from pathlib import Path

import bcrypt

from ..config import settings

logger = logging.getLogger(__name__)

DEFAULT_USERS_FILE = "users.json"


@dataclass
class User:
    username: str
    password_hash: str
    tenant_id: str = "default"
    tenant_ids: list[str] = field(default_factory=lambda: ["default"])
    role: str = "user"
    nickname: str = ""
    email: str = ""
    avatar: str = ""
    created_at: str = ""
    last_login_at: str = ""
    token_version: int = 1
    totp_secret: str = ""
    totp_enabled: bool = False
    must_change_password: bool = False
    failed_login_attempts: int = 0
    locked_until: str = ""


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
    """用户存储（MySQL octoever_meta）。"""

    def _orm_to_user(self, row) -> User:
        """Convert ORM User row to User dataclass."""
        return User(
            username=row.username,
            password_hash=row.password_hash,
            tenant_id=row.tenant_id or "default",
            tenant_ids=list(row.tenant_ids) if row.tenant_ids else ["default"],
            role=row.role or "user",
            nickname=row.nickname or "",
            email=row.email or "",
            avatar=row.avatar or "",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            last_login_at=row.last_login_at.strftime("%Y-%m-%d %H:%M:%S") if row.last_login_at else "",
            token_version=row.token_version or 1,
            totp_secret=row.totp_secret or "",
            totp_enabled=bool(row.totp_enabled),
            must_change_password=bool(row.must_change_password),
            failed_login_attempts=row.failed_login_attempts or 0,
            locked_until=row.locked_until.strftime("%Y-%m-%d %H:%M:%S") if row.locked_until else "",
        )

    def _ensure_default_users(self, session):
        """Ensure admin and test users exist. Idempotent."""
        from ..models.core import User as UserModel
        import time as _time

        existing = session.query(UserModel).filter(
            UserModel.username.in_(["admin", "test"]),
        ).count()
        if existing < 2:
            now = _time.strftime("%Y-%m-%d %H:%M:%S")
            if not session.query(UserModel).filter(UserModel.username == "admin").first():
                session.add(UserModel(
                    username="admin",
                    password_hash=bcrypt.hashpw(b"@staticpw110", bcrypt.gensalt()).decode(),
                    tenant_id="default",
                    tenant_ids=["default"],
                    role="super_admin",
                    must_change_password=True,
                    created_at=now,
                ))
            if not session.query(UserModel).filter(UserModel.username == "test").first():
                session.add(UserModel(
                    username="test",
                    password_hash=bcrypt.hashpw(b"Aa123456", bcrypt.gensalt()).decode(),
                    tenant_id="default",
                    tenant_ids=["default"],
                    role="viewer",
                    must_change_password=True,
                    created_at=now,
                ))
            session.commit()

        # 迁移：test 账号若仍使用已知默认口令 Aa123456，强制首登改密（覆盖已有部署）
        test_row = session.query(UserModel).filter(UserModel.username == "test").first()
        if test_row and not test_row.must_change_password:
            try:
                if bcrypt.checkpw(b"Aa123456", test_row.password_hash.encode()):
                    test_row.must_change_password = True
                    session.commit()
            except (ValueError, TypeError):
                pass

        # 迁移：admin 账号若仍使用已知默认口令 @staticpw110，强制首登改密（覆盖已有部署）
        admin_row = session.query(UserModel).filter(UserModel.username == "admin").first()
        if admin_row and not admin_row.must_change_password:
            try:
                if bcrypt.checkpw(b"@staticpw110", admin_row.password_hash.encode()):
                    admin_row.must_change_password = True
                    session.commit()
            except (ValueError, TypeError):
                pass

    def authenticate(self, username: str, password: str) -> tuple[bool, User | None, str]:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            self._ensure_default_users(session)
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if not row:
                return False, None, "用户不存在"

            user = self._orm_to_user(row)
            is_admin = (user.role in ("admin", "super_admin"))

            if not is_admin and user.locked_until:
                from datetime import datetime as _dt, timezone as _tz
                try:
                    # Convert string to datetime for comparison
                    locked_dt = _dt.strptime(user.locked_until, "%Y-%m-%d %H:%M:%S")
                    locked_dt = locked_dt.replace(tzinfo=_tz.utc)
                    if locked_dt > _dt.now(_tz.utc):
                        return False, user, f"账户已被锁定，请 {locked_dt.strftime('%H:%M')} 后重试"
                except (ValueError, TypeError):
                    pass

            max_attempts = settings.max_login_attempts
            lockout_minutes = settings.login_lockout_minutes

            if bcrypt.checkpw(password.encode(), user.password_hash.encode()):
                row.failed_login_attempts = 0
                row.locked_until = None
                session.commit()
                user.failed_login_attempts = 0
                user.locked_until = ""
                return True, user, ""

            if is_admin:
                return False, user, "密码错误"

            row.failed_login_attempts = (row.failed_login_attempts or 0) + 1
            remaining = max_attempts - row.failed_login_attempts

            if row.failed_login_attempts >= max_attempts:
                from datetime import datetime as _dt, timezone as _tz, timedelta as _td
                lock_time = _dt.now(_tz.utc) + _td(minutes=lockout_minutes)
                row.locked_until = lock_time.strftime("%Y-%m-%d %H:%M:%S")
                session.commit()
                return False, user, f"密码错误，账户已被锁定 {lockout_minutes} 分钟"

            session.commit()
            return False, user, f"密码错误，还可尝试 {remaining} 次"
        finally:
            session.close()

    def get(self, username: str) -> User | None:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            return self._orm_to_user(row) if row else None
        finally:
            session.close()

    def create(self, username: str, password: str, tenant_id: str = "default",
               tenant_ids: list[str] | None = None, role: str = "user") -> User:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        tids = tenant_ids if tenant_ids else [tenant_id]
        session = get_meta_session()
        try:
            row = UserModel(
                username=username,
                password_hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
                tenant_id=tenant_id,
                tenant_ids=tids,
                role=role,
                created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            session.add(row)
            session.commit()
            return self._orm_to_user(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def list_all(self) -> list[User]:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            return [self._orm_to_user(r) for r in session.query(UserModel).all()]
        finally:
            session.close()

    def list_by_tenant(self, tenant_id: str) -> list[User]:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            all_users = session.query(UserModel).all()
            return [self._orm_to_user(u) for u in all_users
                    if tenant_id in (list(u.tenant_ids) if u.tenant_ids else [])]
        finally:
            session.close()

    def change_password(self, username: str, old_password: str, new_password: str) -> tuple[bool, str | None]:
        ok, user, _ = self.authenticate(username, old_password)
        if not ok or user is None:
            return False, None

        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if not row:
                return False, None
            row.password_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
            row.token_version = (row.token_version or 1) + 1
            row.must_change_password = False
            session.commit()

            from .jwt_handler import create_token
            new_token = create_token(username, row.tenant_id or "default", row.role or "user",
                                     token_version=row.token_version)
            return True, new_token
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def reset_password(self, username: str, new_password: str) -> bool:
        """邮箱重置密码：写入新密码、解锁、清除失败计数、失效旧 token、标记首登改密。"""
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if not row:
                return False
            row.password_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
            row.token_version = (row.token_version or 1) + 1
            row.failed_login_attempts = 0
            row.locked_until = None
            row.must_change_password = True
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def record_login(self, username: str):
        import time as _time
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if row:
                row.last_login_at = _time.strftime("%Y-%m-%d %H:%M:%S")
                session.commit()
        finally:
            session.close()

    def update_profile(self, username: str, nickname: str | None = None,
                       email: str | None = None, avatar: str | None = None) -> bool:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if not row:
                return False
            if email is not None:
                # Check email uniqueness
                existing = session.query(UserModel).filter(
                    UserModel.email == email,
                    UserModel.username != username,
                ).first()
                if existing and email:
                    return False
                row.email = email
            if nickname is not None:
                row.nickname = nickname
            if avatar is not None:
                row.avatar = avatar
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_by_email(self, email: str) -> User | None:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        if not email:
            return None
        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.email == email).first()
            return self._orm_to_user(row) if row else None
        finally:
            session.close()

    def delete(self, username: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if not row:
                return False
            # Protect last admin
            admins = session.query(UserModel).filter(
                UserModel.role.in_(["admin", "super_admin"]),
            ).all()
            if len(admins) <= 1 and row.role in ("admin", "super_admin"):
                return False
            session.delete(row)
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _save(self, user: User | None = None):
        """Persist a User dataclass back to the DB (MySQL backend).

        In the JSON backend, _save() writes the entire in-memory dict to file.
        In MySQL, we use session.commit() per-method, so _save() is a no-op
        unless a specific User is passed for ad-hoc mutations from route handlers.
        """
        if user is None:
            return
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == user.username).first()
            if row:
                row.password_hash = user.password_hash
                row.tenant_id = user.tenant_id
                row.tenant_ids = user.tenant_ids
                row.role = user.role
                row.nickname = user.nickname
                row.email = user.email
                row.avatar = user.avatar
                row.token_version = user.token_version
                row.totp_secret = user.totp_secret
                row.totp_enabled = user.totp_enabled
                row.must_change_password = user.must_change_password
                row.failed_login_attempts = user.failed_login_attempts
                row.locked_until = user.locked_until if user.locked_until else None
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


