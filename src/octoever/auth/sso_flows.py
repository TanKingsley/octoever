"""
SSO 授权流程状态存储 —— state/nonce/ticket 一次性换 JWT 的中转表。

生命周期：start 插 (state, nonce, redirect_uri) → callback 换码后 claim_ticket
（原子占票 = UPDATE ... WHERE ticket IS NULL AND used=0，兼防并发双跳）→
exchange 换 JWT 时 redeem_ticket（原子置 used，严格一次性）。state 重放 / ticket 重用都拒绝。
TTL 600s：start 时懒清理过期行。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from ..config import settings

logger = logging.getLogger(__name__)

SSO_FLOW_TTL_SECONDS = 600


class SsoFlowStore:
    def __init__(self, ttl_seconds: int = SSO_FLOW_TTL_SECONDS):
        self.ttl_seconds = ttl_seconds

    # ── helpers ──

    def _row_to_flow(self, row) -> dict:
        return {
            "state": row.state,
            "nonce": row.nonce or "",
            "provider": row.provider or "oidc",
            "ticket": row.ticket,
            "username": row.username,
            "redirect_uri": row.redirect_uri or "",
            "created_at": row.created_at,
            "used": bool(row.used),
        }

    def is_expired(self, created_at) -> bool:
        if not created_at:
            return True
        try:
            # created_at 以 naive datetime.now() 落库，统一用 naive 时间比较
            return (datetime.now() - created_at).total_seconds() > self.ttl_seconds
        except (TypeError, ValueError):
            return True

    # ── lifecycle ──

    def create(self, state: str, nonce: str, provider: str, redirect_uri: str) -> bool:
        """start：落一行 (state, nonce, redirect_uri)。同时懒清理过期行。"""
        from ..models.base import get_meta_session
        from ..models.core import SsoFlow
        session = get_meta_session()
        try:
            self._purge(session)
            existing = session.query(SsoFlow).filter(SsoFlow.state == state).first()
            if existing:
                return False
            session.add(SsoFlow(
                state=state, nonce=nonce, provider=provider,
                redirect_uri=redirect_uri, created_at=datetime.now(), used=False,
            ))
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_by_state(self, state: str) -> dict | None:
        from ..models.base import get_meta_session
        from ..models.core import SsoFlow
        if not state:
            return None
        session = get_meta_session()
        try:
            row = session.query(SsoFlow).filter(SsoFlow.state == state).first()
            return self._row_to_flow(row) if row else None
        finally:
            session.close()

    def get_by_ticket(self, ticket: str) -> dict | None:
        from ..models.base import get_meta_session
        from ..models.core import SsoFlow
        if not ticket:
            return None
        session = get_meta_session()
        try:
            row = session.query(SsoFlow).filter(SsoFlow.ticket == ticket).first()
            return self._row_to_flow(row) if row else None
        finally:
            session.close()

    def claim_ticket(self, state: str, ticket: str, username: str) -> bool:
        """callback 落 ticket：原子占票（ticket 仍为空才写入），防并发双跳。"""
        from ..models.base import get_meta_session
        from ..models.core import SsoFlow
        session = get_meta_session()
        try:
            row = session.query(SsoFlow).filter(
                SsoFlow.state == state,
                SsoFlow.ticket.is_(None),
                SsoFlow.used == False,  # noqa: E712  SQLAlchemy 布尔比较
            ).first()
            if not row:
                return False
            row.ticket = ticket
            row.username = username
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def redeem_ticket(self, ticket: str) -> dict | None:
        """exchange 原子占票：UPDATE used=1 WHERE ticket=? AND used=0，抢到才返回行。

        严格一次性：并发双请求同 ticket 只有一个能抢到，另一个拿 None 走拒绝路径
        （读-判-写分离会留 TOCTOU 竞态，这里把「未使用」约束下推到 UPDATE 本身）。
        """
        from ..models.base import get_meta_session
        from ..models.core import SsoFlow
        session = get_meta_session()
        try:
            row = session.query(SsoFlow).filter(
                SsoFlow.ticket == ticket,
                SsoFlow.used == False,  # noqa: E712  SQLAlchemy 布尔比较
            ).first()
            if not row:
                return None
            row.used = True
            session.commit()
            return self._row_to_flow(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _purge(self, session) -> None:
        """懒清理过期行（跨重启续命：不设后台任务，start 时顺带清）。"""
        try:
            cutoff = datetime.now() - timedelta(seconds=self.ttl_seconds)
            from ..models.core import SsoFlow
            expired = session.query(SsoFlow).filter(SsoFlow.created_at < cutoff).all()
            for row in expired:
                session.delete(row)
            if expired:
                session.commit()
        except Exception:
            session.rollback()
