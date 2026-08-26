"""
查询历史持久化存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_FILE = "query_history.json"
MAX_HISTORY_ENTRIES = settings.history_max_entries


@dataclass
class HistoryEntry:
    """单条历史记录。"""

    id: str
    question: str
    sql: str
    created_at: str  # ISO 8601
    created_by: str = ""        # 执行查询的用户名
    favorite: bool = False
    dialect: str = "SQL"
    row_count: int = 0
    from_cache: bool = False
    insight: str = ""
    followup_questions: list[str] = field(default_factory=list)
    analysis_type: str = ""
    rag_meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "HistoryEntry":
        entry = cls(**{k: d.get(k, v.default if v.default is not field(default_factory=...) else None)
                       for k, v in cls.__dataclass_fields__.items()})
        if not isinstance(entry.followup_questions, list):
            entry.followup_questions = []
        if not isinstance(entry.insight, str):
            entry.insight = ""
        if not isinstance(entry.analysis_type, str):
            entry.analysis_type = ""
        if not isinstance(entry.rag_meta, dict):
            entry.rag_meta = {}
        return entry



class QueryHistoryStore:
    """查询历史存储（MySQL octoever_meta）。"""

    def __init__(self, file_path: str | None = None, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    def _orm_to_entry(self, row) -> HistoryEntry:
        return HistoryEntry(
            id=row.id,
            question=row.question or "",
            sql=row.sql or "",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            created_by=row.created_by or "",
            favorite=bool(row.favorite),
            dialect=row.dialect or "SQL",
            row_count=row.row_count or 0,
            from_cache=bool(row.from_cache),
            insight=row.insight or "",
            followup_questions=row.followup_questions if row.followup_questions else [],
            analysis_type=row.analysis_type or "",
            rag_meta=row.rag_meta if row.rag_meta else {},
        )

    def add(self, question: str, sql: str, dialect: str = "SQL",
            row_count: int = 0, from_cache: bool = False,
            insight: str = "", followup_questions: list[str] | None = None,
            analysis_type: str = "", created_by: str = "",
            rag_meta: dict | None = None) -> HistoryEntry:
        from ..models.base import get_meta_session
        from ..models.nl2sql import HistoryEntry as HistoryModel

        entry_id = uuid.uuid4().hex[:12]
        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        session = get_meta_session()
        try:
            row = HistoryModel(
                id=entry_id,
                tenant_id=self._tenant_id,
                question=question,
                sql=sql,
                created_at=now,
                created_by=created_by,
                dialect=dialect,
                row_count=row_count,
                from_cache=from_cache,
                insight=insight,
                followup_questions=followup_questions or [],
                analysis_type=analysis_type,
                rag_meta=rag_meta or {},
            )
            session.add(row)
            session.flush()
            # Enforce max entries
            with session.no_autoflush:
                all_ids = [r[0] for r in session.query(HistoryModel.id).filter(
                    HistoryModel.tenant_id == self._tenant_id,
                ).order_by(HistoryModel.created_at.asc()).all()]
            if len(all_ids) > MAX_HISTORY_ENTRIES:
                for old_id in all_ids[:len(all_ids) - MAX_HISTORY_ENTRIES]:
                    session.query(HistoryModel).filter(HistoryModel.id == old_id).delete()
            session.commit()
            return HistoryEntry(
                id=entry_id, question=question, sql=sql, created_at=now_str,
                created_by=created_by, dialect=dialect, row_count=row_count,
                from_cache=from_cache, insight=insight,
                followup_questions=followup_questions or [],
                analysis_type=analysis_type,
                rag_meta=rag_meta or {},
            )
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def list_all(self, limit: int = 50, offset: int = 0,
                 search: str = "", favorite_only: bool = False) -> list[HistoryEntry]:
        from ..models.base import get_meta_session
        from ..models.nl2sql import HistoryEntry as HistoryModel

        session = get_meta_session()
        try:
            q = session.query(HistoryModel).filter(
                HistoryModel.tenant_id == self._tenant_id,
            )
            if favorite_only:
                q = q.filter(HistoryModel.favorite == True)
            if search:
                pattern = f"%{search}%"
                q = q.filter(
                    (HistoryModel.question.like(pattern)) |
                    (HistoryModel.sql.like(pattern))
                )
            q = q.order_by(HistoryModel.created_at.desc())
            return [self._orm_to_entry(r) for r in q.offset(offset).limit(limit).all()]
        finally:
            session.close()

    def get(self, entry_id: str) -> HistoryEntry | None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import HistoryEntry as HistoryModel

        session = get_meta_session()
        try:
            row = session.query(HistoryModel).filter(
                HistoryModel.id == entry_id,
                HistoryModel.tenant_id == self._tenant_id,
            ).first()
            return self._orm_to_entry(row) if row else None
        finally:
            session.close()

    def delete(self, entry_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.nl2sql import HistoryEntry as HistoryModel

        session = get_meta_session()
        try:
            row = session.query(HistoryModel).filter(
                HistoryModel.id == entry_id,
                HistoryModel.tenant_id == self._tenant_id,
            ).first()
            if row:
                session.delete(row)
                session.commit()
                return True
            return False
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def clear(self) -> int:
        from ..models.base import get_meta_session
        from ..models.nl2sql import HistoryEntry as HistoryModel

        session = get_meta_session()
        try:
            count = session.query(HistoryModel).filter(
                HistoryModel.tenant_id == self._tenant_id,
            ).delete()
            session.commit()
            return count
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def toggle_favorite(self, entry_id: str) -> bool | None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import HistoryEntry as HistoryModel

        session = get_meta_session()
        try:
            row = session.query(HistoryModel).filter(
                HistoryModel.id == entry_id,
                HistoryModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            row.favorite = not row.favorite
            session.commit()
            return row.favorite
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def count(self, favorite_only: bool = False) -> int:
        from ..models.base import get_meta_session
        from ..models.nl2sql import HistoryEntry as HistoryModel

        session = get_meta_session()
        try:
            q = session.query(HistoryModel).filter(
                HistoryModel.tenant_id == self._tenant_id,
            )
            if favorite_only:
                q = q.filter(HistoryModel.favorite == True)
            return q.count()
        finally:
            session.close()

    def _ensure_loaded(self) -> None:
        """兼容 JSON 后端的公开方法（MySQL 无需预加载）。"""
        pass

    @property
    def _entries(self) -> list[HistoryEntry]:
        """兼容旧路由中直接访问 ._entries 的属性。"""
        return self.list_all(limit=0)


