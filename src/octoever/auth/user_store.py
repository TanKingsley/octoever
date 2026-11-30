"""
用户持久化存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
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
    external_id: str = ""          # SSO：IdP 的 sub（open_id）
    identity_provider: str = ""    # SSO：身份源（"oidc"）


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
            external_id=getattr(row, "external_id", "") or "",
            identity_provider=getattr(row, "identity_provider", "") or "",
        )

    def _ensure_default_users(self, session):
        """Ensure admin and test users exist. Idempotent."""
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        existing = session.query(UserModel).filter(
            UserModel.username.in_(["admin", "test"]),
        ).count()
        if existing < 2:
            now = datetime.now()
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
                session.add(UserSpaceMembership(
                    username="admin", tenant_id="default", role="admin",
                    department="", created_at=now, updated_at=now))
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
                session.add(UserSpaceMembership(
                    username="test", tenant_id="default", role="viewer",
                    department="", created_at=now, updated_at=now))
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

            # 登录锁定对 admin/super_admin 同样生效：杜绝暴力破解（回收路径=邮箱重置/管理员解锁）
            if user.locked_until:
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

            row.failed_login_attempts = (row.failed_login_attempts or 0) + 1
            remaining = max_attempts - row.failed_login_attempts

            if row.failed_login_attempts >= max_attempts:
                from datetime import datetime as _dt, timezone as _tz, timedelta as _td
                lock_time = _dt.now(_tz.utc) + _td(minutes=lockout_minutes)
                row.locked_until = lock_time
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

    # ---- 用户 × 空间成员关系（2026-11-30）------------------------------
    # 🔴 空间权限的唯一权威来源；`super_admin` 是平台级，不走成员表。
    # 🔴 旧 `User.role / tenant_ids` 只做回填与兼容回落。

    _MEMBER_ROLES = frozenset({"admin", "analyst", "editor", "viewer"})

    @classmethod
    def _member_role(cls, role: str | None) -> str:
        role = str(role or "").strip()
        if role == "super_admin":
            return "admin"  # 超管全局；若被降级，空间内不能残留 super_admin
        return role if role in cls._MEMBER_ROLES else "viewer"

    def memberships(self, username: str) -> list[dict]:
        from ..models.base import get_meta_session
        from ..models.core import UserSpaceMembership

        session = get_meta_session()
        try:
            rows = (session.query(UserSpaceMembership)
                    .filter(UserSpaceMembership.username == username)
                    .order_by(UserSpaceMembership.tenant_id.asc()).all())
            return [{"tenant_id": r.tenant_id, "role": r.role,
                     "department": r.department or ""} for r in rows]
        finally:
            session.close()

    def membership(self, username: str, tenant_id: str) -> dict | None:
        from ..models.base import get_meta_session
        from ..models.core import UserSpaceMembership

        if not username or not tenant_id:
            return None
        session = get_meta_session()
        try:
            row = (session.query(UserSpaceMembership)
                   .filter(UserSpaceMembership.username == username,
                           UserSpaceMembership.tenant_id == tenant_id).first())
            if row is None:
                return None
            return {"tenant_id": row.tenant_id, "role": row.role,
                    "department": row.department or ""}
        finally:
            session.close()

    def role_for(self, username: str, tenant_id: str) -> str | None:
        """该用户在该空间的角色。`super_admin` 返回平台级角色；不属于⇒`None`。

        🔴 成员表优先；只有**缺行**时才回落到旧 `User.role`（且必须属于该空间）。
        这是迁移期兼容，⛔ 不能把「成员表说 analyst」回落到「全局 editor」。
        """
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        if not username or not tenant_id:
            return None
        session = get_meta_session()
        try:
            user = session.query(UserModel).filter(
                UserModel.username == username).first()
            if user is None:
                return None
            if (user.role or "") == "super_admin":
                return "super_admin"
            row = (session.query(UserSpaceMembership)
                   .filter(UserSpaceMembership.username == username,
                           UserSpaceMembership.tenant_id == tenant_id).first())
            if row is not None:
                # 防御：成员表里不该有 super_admin（平台级）；若手改库写进来了，
                # 最多按 admin 算，⛔ 让它变成空间内可提权的后门。
                return "admin" if (row.role or "") == "super_admin" else (row.role or "viewer")
            spaces = [user.tenant_id, *(user.tenant_ids or [])]
            return (user.role or "viewer") if tenant_id in spaces else None
        finally:
            session.close()

    def department_for(self, username: str, tenant_id: str) -> str:
        row = self.membership(username, tenant_id)
        return str((row or {}).get("department") or "")

    def set_membership(self, username: str, tenant_id: str, *,
                       role: str | None = None,
                       department: str | None = None) -> dict | None:
        """写一条空间成员关系（角色/部门任一可空）。角色变化 ⇒ `token_version += 1`。

        🔴 只能改**已存在**的成员关系；新增空间走 `sync_spaces` / `create`。
        """
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        if not username or not tenant_id:
            return None
        session = get_meta_session()
        try:
            row = (session.query(UserSpaceMembership)
                   .filter(UserSpaceMembership.username == username,
                           UserSpaceMembership.tenant_id == tenant_id).first())
            if row is None:
                return None
            changed_role = role is not None and role != row.role
            if role is not None:
                row.role = self._member_role(role)
            if department is not None:
                row.department = str(department).strip()[:64]
            row.updated_at = datetime.now()
            if changed_role:
                user = session.query(UserModel).filter(
                    UserModel.username == username).first()
                if user is not None:
                    user.token_version = (user.token_version or 1) + 1
            session.commit()
            return {"tenant_id": row.tenant_id, "role": row.role,
                    "department": row.department or ""}
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def set_memberships(self, username: str, memberships: list[dict]) -> bool:
        """整份写入空间成员集合（删掉不在列表里的空间；逐空间角色/部门）。

        🔴 这是按空间编辑的权威写面；`tenant_ids / tenant_id / User.role` 同步为
        兼容快照（主空间 = 列表第一个），但权限判定只读成员表。
        """
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        rows_in: list[dict] = []
        seen: set[str] = set()
        for item in memberships or []:
            tid = str((item or {}).get("tenant_id") or "").strip()[:64]
            if not tid or tid in seen:
                continue
            seen.add(tid)
            rows_in.append({
                "tenant_id": tid,
                "role": self._member_role((item or {}).get("role")),
                "department": str((item or {}).get("department") or "").strip()[:64],
            })
        if not rows_in:
            raise ValueError("memberships 不能为空")
        session = get_meta_session()
        try:
            user = session.query(UserModel).filter(
                UserModel.username == username).first()
            if user is None:
                return False
            existing = {r.tenant_id: r for r in session.query(
                UserSpaceMembership).filter(
                    UserSpaceMembership.username == username).all()}
            wanted = {r["tenant_id"] for r in rows_in}
            # 🔴 只有「空间集合 / 角色」变了才 bump token_version；
            # 只改部门绝不能把用户（尤其正在编辑自己的管理员）踢下线。
            security_changed = set(existing) != wanted or any(
                existing.get(item["tenant_id"]) is not None
                and existing[item["tenant_id"]].role != item["role"]
                for item in rows_in)
            for tid, row in existing.items():
                if tid not in wanted:
                    session.delete(row)
            now = datetime.now()
            for item in rows_in:
                row = existing.get(item["tenant_id"])
                if row is None:
                    row = UserSpaceMembership(
                        username=username, tenant_id=item["tenant_id"],
                        created_at=now)
                    session.add(row)
                row.role = item["role"]
                row.department = item["department"]
                row.updated_at = now
            user.tenant_ids = [r["tenant_id"] for r in rows_in]
            user.tenant_id = rows_in[0]["tenant_id"]
            # 兼容快照：全局 role 取主空间角色（super_admin 保持平台级）。
            if (user.role or "") != "super_admin":
                user.role = rows_in[0]["role"]
            if security_changed:
                user.token_version = (user.token_version or 1) + 1
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def set_role_all_spaces(self, username: str, role: str) -> bool:
        """旧管理面「改角色」的兼容动作：改全局 + 改**所有已加入空间**。"""
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        member_role = self._member_role(role)
        session = get_meta_session()
        try:
            user = session.query(UserModel).filter(
                UserModel.username == username).first()
            if user is None:
                return False
            user.role = role
            user.token_version = (user.token_version or 1) + 1  # 旧 token 不能带旧角色
            for row in session.query(UserSpaceMembership).filter(
                    UserSpaceMembership.username == username).all():
                row.role = member_role
                row.updated_at = datetime.now()
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def sync_spaces(self, username: str, tenant_ids: list[str],
                    default_role: str | None = None) -> bool:
        """旧管理面「改空间归属」的兼容动作：增删成员行，**保留已有角色/部门**。

        `tenant_ids` 是完整目标集合（⛔ 不是增量）；新加入的空间用 `default_role`
        （缺省取用户当前全局角色）初始化。
        """
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        tids: list[str] = []
        for tid in tenant_ids or []:
            tid = str(tid or "").strip()
            if tid and tid not in tids:
                tids.append(tid)
        session = get_meta_session()
        try:
            user = session.query(UserModel).filter(
                UserModel.username == username).first()
            if user is None:
                return False
            role = self._member_role(default_role or user.role)
            existing = {r.tenant_id: r for r in session.query(
                UserSpaceMembership).filter(
                    UserSpaceMembership.username == username).all()}
            for tid, row in existing.items():
                if tid not in tids:
                    session.delete(row)
            for tid in tids:
                if tid not in existing:
                    session.add(UserSpaceMembership(
                        username=username, tenant_id=tid, role=role,
                        department="", created_at=datetime.now(),
                        updated_at=datetime.now()))
            user.tenant_ids = tids
            user.tenant_id = tids[0] if tids else "default"
            user.token_version = (user.token_version or 1) + 1
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def create(self, username: str, password: str, tenant_id: str = "default",
               tenant_ids: list[str] | None = None, role: str = "user") -> User:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        tids = list(dict.fromkeys(
            str(t).strip() for t in [tenant_id, *(tenant_ids or [])]
            if str(t).strip())) or ["default"]
        session = get_meta_session()
        try:
            now = datetime.now()
            row = UserModel(
                username=username,
                password_hash=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
                tenant_id=tenant_id,
                tenant_ids=tids,
                role=role,
                created_at=now,
            )
            session.add(row)
            member_role = self._member_role(role)
            for tid in tids:
                session.add(UserSpaceMembership(
                    username=username, tenant_id=tid, role=member_role,
                    department="", created_at=now, updated_at=now))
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
            active = row.tenant_id or "default"
            role = self.role_for(username, active) or row.role or "viewer"
            new_token = create_token(username, active, role,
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
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if row:
                row.last_login_at = datetime.now()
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
        """按邮箱找账号。🔴 **大小写不敏感** —— 邮箱不是标识符，用户会随手改大小写；
        精确比较会让「Bob@X.com」查不到「bob@x.com」，症状是"这个邮箱没注册过"。"""
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from sqlalchemy import func

        want = str(email or "").strip().lower()
        if not want:
            return None
        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(
                func.lower(UserModel.email) == want).first()
            return self._orm_to_user(row) if row else None
        finally:
            session.close()

    # ---- SSO / OIDC 身份 ----

    def get_by_identity(self, provider: str, external_id: str) -> User | None:
        """按身份源 + 外部 sub 找 SSO 账号（authoritative 命中）。"""
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        if not provider or not external_id:
            return None
        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(
                UserModel.identity_provider == provider,
                UserModel.external_id == external_id,
            ).first()
            return self._orm_to_user(row) if row else None
        finally:
            session.close()

    def link_identity(self, username: str, provider: str, external_id: str) -> bool:
        """把已存在的本地账号绑定到 SSO 身份（保留其角色/租户/密码）。"""
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel

        session = get_meta_session()
        try:
            row = session.query(UserModel).filter(UserModel.username == username).first()
            if not row:
                return False
            row.identity_provider = provider
            row.external_id = external_id
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def create_sso_user(self, *, username: str, email: str, nickname: str,
                        provider: str, external_id: str, role: str,
                        tenant_id: str) -> User:
        """SSO 自动建号：随机不可用密码 hash（authenticate 返回「密码错误」而非崩溃）、
        免改密、锁定/失败计数清零，身份绑定 (provider, sub)。"""
        import secrets as _secrets
        from datetime import datetime as _dt
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

        tenant_id = self._resolve_sso_tenant(tenant_id)
        now = _dt.now()
        random_pw = bcrypt.hashpw(_secrets.token_urlsafe(32).encode(), bcrypt.gensalt()).decode()
        session = get_meta_session()
        try:
            row = UserModel(
                username=username,
                password_hash=random_pw,
                tenant_id=tenant_id,
                tenant_ids=[tenant_id],
                role=role,
                nickname=nickname or username,
                email=email,
                identity_provider=provider,
                external_id=external_id,
                token_version=1,
                must_change_password=False,
                failed_login_attempts=0,
                locked_until=None,
                created_at=now,
            )
            session.add(row)
            session.add(UserSpaceMembership(
                username=username, tenant_id=tenant_id,
                role=self._member_role(role), department="",
                created_at=now, updated_at=now))
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
        return User(
            username=username, password_hash=random_pw, tenant_id=tenant_id,
            tenant_ids=[tenant_id], role=role, nickname=nickname or username,
            email=email, created_at=now.strftime("%Y-%m-%d %H:%M:%S"),
            token_version=1, external_id=external_id, identity_provider=provider,
        )

    def _resolve_sso_tenant(self, tenant_id: str) -> str:
        """SSO 建号租户不存在时回退 default（default 也不在则直接用请求值兜底）。"""
        try:
            from ..models.base import get_meta_session
            from ..models.core import Tenant as TenantModel
            session = get_meta_session()
            try:
                exists = session.query(TenantModel).filter(
                    TenantModel.tenant_id == tenant_id).first() is not None
            finally:
                session.close()
            if exists:
                return tenant_id
            if tenant_id == "default":
                return "default"
            session = get_meta_session()
            try:
                default_exists = session.query(TenantModel).filter(
                    TenantModel.tenant_id == "default").first() is not None
            finally:
                session.close()
            return "default" if default_exists else tenant_id
        except Exception:
            return tenant_id

    def delete(self, username: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.core import User as UserModel
        from ..models.core import UserSpaceMembership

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
            session.query(UserSpaceMembership).filter(
                UserSpaceMembership.username == username).delete(
                    synchronize_session=False)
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
                row.external_id = user.external_id or None
                row.identity_provider = user.identity_provider or None
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


