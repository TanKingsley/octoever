"""对外集成凭据（API Key）的持久化存储。

一把 key = 一个**真实 User 行**的长期身份，用来给外部 agent / 自动化脚本调用。
与 JWT 的关键差异：

* **不随密码轮换失效**。改密码只让 `token_version` 前进，JWT 全灭，key 照用
  （D6，用户 2026-09-22 拍板）。要连坐吊销走显式的 `revoke_all_for_user`。
* **明文只出现一次**。库里只有 `sha256(明文)`，签发响应之后再也拿不回来。
  这也是 `revoke` 而不是「重新显示」的原因。

🔴 存 `sha256` 不存 bcrypt：明文是 `secrets.token_urlsafe(32)`（32 字节 CSPRNG，
无字典可猜），而它**每个请求**都要校验一次 —— bcrypt 的慢在这里是纯开销，
换不来任何实际强度（没有低熵口令需要抗爆破）。
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import time
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

#: key 明文前缀。中间件靠它把 key 与 JWT 分流（JWT 是 `eyJ...`）。
API_KEY_PREFIX = "oct_"

#: `last_used_at` 的写节流窗口。这个字段每请求都可能变，但只有「最近用过」这个
#: 粗粒度信息有价值，没必要每个请求都写一次库。
TOUCH_INTERVAL = timedelta(minutes=5)

#: 用量按天留多久。界面只展示 7 天，多留一些是为了「上周到底谁在打」还能翻；
#: 过期行在 `usage_summary()` 读路径上顺手删（见那里的注释）。
USAGE_RETENTION_DAYS = 30

#: 列表接口永不返回的列 —— 泄露 hash 等于把暴力破解的靶子递出去。
_SECRET_COLUMNS = ("key_hash",)


def _hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def _new_id() -> str:
    """12 字符主键，与 cost / alerts / review 三张核心表同款宽度。"""
    return hashlib.md5(f"{time.time_ns()}{secrets.token_hex(8)}".encode()).hexdigest()[:12]


class ApiKeyStore:
    """api_keys 表的读写。方法都自开会话、自关会话（与 UserStore 同款形状）。"""

    # ── 签发 ──────────────────────────────────────────────────────────

    def generate(
        self,
        *,
        username: str,
        tenant_id: str,
        name: str = "",
        created_by: str = "",
        expires_at: datetime | None = None,
        scopes: list[str] | None = None,
    ) -> tuple[dict, str]:
        """签发一把新 key，返回 `(行字典, 明文)`。

        🔴 **明文只在这个返回值里存在一次** —— 调用方必须把它交给用户，
        之后库里再也找不回来（只有 sha256）。

        `scopes` 为空/NULL = **不限制**（见 `utils/api_scopes.py`）。
        """
        from ..models.base import get_meta_session
        from ..models.core import ApiKey as ApiKeyModel

        from ..utils.api_scopes import normalize_scopes

        scopes = normalize_scopes(scopes)
        plaintext = API_KEY_PREFIX + secrets.token_urlsafe(32)
        key_id = _new_id()
        row = ApiKeyModel(
            id=key_id,
            tenant_id=tenant_id,
            username=username,
            key_hash=_hash_key(plaintext),
            key_prefix=plaintext[:12],
            name=name,
            scopes=scopes,
            created_by=created_by,
            created_at=datetime.now(),
            expires_at=expires_at,
        )
        session = get_meta_session()
        try:
            session.add(row)
            session.commit()
            return self._orm_to_dict(row), plaintext
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 校验路径（热） ────────────────────────────────────────────────

    def get_by_hash(self, key_hash: str) -> dict | None:
        """按 sha256 取一行（含 hash 本身，供中间件判定）。走唯一索引。"""
        from ..models.base import get_meta_session
        from ..models.core import ApiKey as ApiKeyModel

        session = get_meta_session()
        try:
            row = (
                session.query(ApiKeyModel)
                .filter(ApiKeyModel.key_hash == key_hash)
                .first()
            )
            return self._orm_to_dict(row) if row else None
        finally:
            session.close()

    def touch(self, key_id: str, *, now: datetime | None = None) -> None:
        """只更新 `last_used_at`。中间件按 `TOUCH_INTERVAL` 节流后才调。

        🔴 **整个函数体都在 try 里**，包括取会话与 import。这个方法是**热路径**
        （每个带 key 的请求都要过），而它写的是观测数据、不是授权依据 ——
        因为「库连不上」而让一个本该成功的请求 500，是拿可用性换一条无关紧要的
        时间戳。`session` 可能压根没建起来，所以回滚/关闭都要判空。
        """
        session = None
        try:
            from ..models.base import get_meta_session
            from ..models.core import ApiKey as ApiKeyModel

            session = get_meta_session()
            session.query(ApiKeyModel).filter(ApiKeyModel.id == key_id).update(
                {ApiKeyModel.last_used_at: now or datetime.now()}
            )
            session.commit()
        except Exception:
            if session is not None:
                try:
                    session.rollback()
                except Exception:  # noqa: BLE001  回滚都失败就没什么可做的了
                    pass
            logger.warning("⚠️ api_keys.last_used_at 更新失败: id=%s", key_id[:12], exc_info=True)
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:  # noqa: BLE001
                    pass

    # ── 用量（按天） ──────────────────────────────────────────────────

    def record_usage(self, key_id: str, *, ok: bool, now: datetime | None = None) -> None:
        """给「近 N 天调用 / 失败」记一笔（写入方只有指标服务，见调用处注释）。

        🔴 与 `touch()` 同一条纪律：**整个函数体在 try 里**。这是观测数据，不是授权
        依据 —— 记账写失败绝不能把一次成功的指标查询变成 500。

        ⚠️ 先 UPDATE 后 INSERT：并发下两个请求都看不到行时会双双 INSERT，后到的那个
        撞主键 —— 捕获后**重试一次 UPDATE**。不这样做的话，第一次并发 = 一条 500。
        """
        session = None
        ts = now or datetime.now()
        try:
            from sqlalchemy.exc import IntegrityError

            from ..models.base import get_meta_session
            from ..models.core import ApiKeyUsage as UsageModel

            day = ts.strftime("%Y%m%d")
            session = get_meta_session()

            def _bump() -> int:
                return (
                    session.query(UsageModel)
                    .filter(UsageModel.key_id == key_id, UsageModel.day == day)
                    .update(
                        {
                            UsageModel.calls: UsageModel.calls + 1,
                            UsageModel.failures: UsageModel.failures + (0 if ok else 1),
                            UsageModel.last_at: ts,
                        },
                        synchronize_session=False,
                    )
                )

            if _bump() == 0:
                try:
                    session.add(UsageModel(
                        key_id=key_id, day=day, calls=1,
                        failures=0 if ok else 1, last_at=ts,
                    ))
                    session.commit()
                except IntegrityError:      # 并发插入撞主键 ⇒ 回滚后重试更新
                    session.rollback()
                    _bump()
                    session.commit()
            else:
                session.commit()
        except Exception:
            if session is not None:
                try:
                    session.rollback()
                except Exception:  # noqa: BLE001
                    pass
            logger.warning("⚠️ api_key_usage 记账失败: id=%s", (key_id or "")[:12], exc_info=True)
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:  # noqa: BLE001
                    pass

    def usage_summary(self, key_ids: list[str], *, days: int = 7,
                      now: datetime | None = None) -> dict[str, dict]:
        """按 key 汇总最近 `days` 天（含今天）的调用与失败。

        返回 `{key_id: {"calls": n, "failures": n, "last_at": datetime|None}}`；
        **没有任何用量的 key 不在返回里**，由调用方补零（而不是在这里预填，那样
        调用方分不清「零次」与「查不到这个 key」）。

        🔴 顺手做留存：早于 `USAGE_RETENTION_DAYS` 的行在这里删掉。放读路径是因为
        它由管理员手动触发、频率极低，而单独挂一个巡检任务要多一套启停与配置
        （这份数据丢了也只是少一段历史，不值得）。
        """
        key_ids = [k for k in (key_ids or []) if k]
        if not key_ids:
            return {}
        days = max(1, min(int(days or 7), 90))
        ts = now or datetime.now()
        since = (ts - timedelta(days=days - 1)).strftime("%Y%m%d")
        expire = (ts - timedelta(days=USAGE_RETENTION_DAYS)).strftime("%Y%m%d")

        from ..models.base import get_meta_session
        from ..models.core import ApiKeyUsage as UsageModel

        session = get_meta_session()
        try:
            session.query(UsageModel).filter(UsageModel.day < expire).delete(
                synchronize_session=False)
            rows = (
                session.query(UsageModel)
                .filter(UsageModel.key_id.in_(key_ids), UsageModel.day >= since)
                .all()
            )
            # ⚠️ 聚合必须在 `commit()` **之前**读完：commit 会让 ORM 实例过期，
            # 之后只读作用域外再碰属性就是 `DetachedInstanceError`（实测踩过）。
            out: dict[str, dict] = {}
            for row in rows:
                agg = out.setdefault(row.key_id, {"calls": 0, "failures": 0, "last_at": None})
                agg["calls"] += int(row.calls or 0)
                agg["failures"] += int(row.failures or 0)
                if row.last_at and (agg["last_at"] is None or row.last_at > agg["last_at"]):
                    agg["last_at"] = row.last_at
            session.commit()
        finally:
            session.close()

        return out

    # ── 管理面 ────────────────────────────────────────────────────────

    def list(self, tenant_id: str | None = None, *, include_revoked: bool = True) -> list[dict]:
        """列表。🔴 **永不返回 `key_hash`**（见 `_SECRET_COLUMNS`）。

        `tenant_id=None` 表示不过滤租户（仅超管路径可走到）。
        """
        from ..models.base import get_meta_session
        from ..models.core import ApiKey as ApiKeyModel

        session = get_meta_session()
        try:
            q = session.query(ApiKeyModel)
            if tenant_id is not None:
                q = q.filter(ApiKeyModel.tenant_id == tenant_id)
            if not include_revoked:
                q = q.filter(ApiKeyModel.revoked_at.is_(None))
            rows = q.order_by(ApiKeyModel.created_at.desc()).all()
            return [{k: v for k, v in self._orm_to_dict(r).items() if k not in _SECRET_COLUMNS} for r in rows]
        finally:
            session.close()

    def get(self, key_id: str) -> dict | None:
        """按 id 取一行（含 `key_hash`，供吊销时校验归属）。"""
        from ..models.base import get_meta_session
        from ..models.core import ApiKey as ApiKeyModel

        session = get_meta_session()
        try:
            row = session.query(ApiKeyModel).filter(ApiKeyModel.id == key_id).first()
            return self._orm_to_dict(row) if row else None
        finally:
            session.close()

    def revoke(self, key_id: str, revoked_by: str = "") -> bool:
        """吊销一把 key。**幂等**：已吊销的再调返回 `False`（不覆盖原吊销人与时间）。"""
        from ..models.base import get_meta_session
        from ..models.core import ApiKey as ApiKeyModel

        session = get_meta_session()
        try:
            n = (
                session.query(ApiKeyModel)
                .filter(ApiKeyModel.id == key_id, ApiKeyModel.revoked_at.is_(None))
                .update({ApiKeyModel.revoked_at: datetime.now(), ApiKeyModel.revoked_by: revoked_by})
            )
            session.commit()
            return n == 1
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def revoke_all_for_user(self, tenant_id: str, username: str, revoked_by: str = "") -> int:
        """吊销某人在某租户下的**全部**未吊销 key，返回条数。

        这是 D6 的核选项：改密码**不**连坐吊销 key，要连坐只能显式调这里
        （且有独立审计记录）。
        """
        from ..models.base import get_meta_session
        from ..models.core import ApiKey as ApiKeyModel

        session = get_meta_session()
        try:
            n = (
                session.query(ApiKeyModel)
                .filter(
                    ApiKeyModel.tenant_id == tenant_id,
                    ApiKeyModel.username == username,
                    ApiKeyModel.revoked_at.is_(None),
                )
                .update({ApiKeyModel.revoked_at: datetime.now(), ApiKeyModel.revoked_by: revoked_by})
            )
            session.commit()
            return n
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── 内部 ──────────────────────────────────────────────────────────

    def _orm_to_dict(self, row) -> dict:
        return {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "username": row.username,
            "key_hash": row.key_hash,
            "key_prefix": row.key_prefix,
            "name": row.name or "",
            "scopes": row.scopes,
            "created_by": row.created_by or "",
            "created_at": row.created_at,
            "last_used_at": row.last_used_at,
            "expires_at": row.expires_at,
            "revoked_at": row.revoked_at,
            "revoked_by": row.revoked_by,
        }


_store: ApiKeyStore | None = None


def get_api_key_store() -> ApiKeyStore:
    """进程内单例（与 `get_*_store()` 家族一致）。"""
    global _store
    if _store is None:
        _store = ApiKeyStore()
    return _store
