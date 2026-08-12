"""
Metadata database engine and session factory (singletons).

Follows the project's existing singleton-with-lock pattern
(see get_cost_store, get_extraction_store, etc.).
"""

from __future__ import annotations

import threading

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ..config import settings


class Base(DeclarativeBase):
    pass


# ── Engine singleton ──────────────────────────────────────────────────

_meta_engine: Engine | None = None
_engine_lock = threading.Lock()


def get_meta_engine() -> Engine:
    global _meta_engine
    if _meta_engine is None:
        with _engine_lock:
            if _meta_engine is None:
                _meta_engine = create_engine(
                    settings.meta_database_url,
                    echo=False,
                    pool_size=5,
                    max_overflow=10,
                    pool_recycle=1800,
                    pool_pre_ping=True,
                )
    return _meta_engine


# ── Session factory singleton ─────────────────────────────────────────

_MetaSessionFactory: sessionmaker | None = None
_session_lock = threading.Lock()


def _get_meta_session_factory() -> sessionmaker:
    global _MetaSessionFactory
    if _MetaSessionFactory is None:
        with _session_lock:
            if _MetaSessionFactory is None:
                _MetaSessionFactory = sessionmaker(bind=get_meta_engine())
    return _MetaSessionFactory


def get_meta_session() -> Session:
    """Return a new SQLAlchemy Session.  Caller is responsible for closing it."""
    return _get_meta_session_factory()()


# ── Convenience (dev / testing only) ──────────────────────────────────

def init_meta_db() -> None:
    """Create all tables if they don't exist.

    For **development / testing** only.
    Production must use Alembic migrations.
    """
    Base.metadata.create_all(bind=get_meta_engine())
