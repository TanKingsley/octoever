"""
多轮对话持久化存储 —— 支持 JSON 文件和 MySQL 两种后端。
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

DEFAULT_CONVERSATION_FILE = "conversations.json"
MAX_TURNS_PER_CONVERSATION = settings.conversation_max_turns
MAX_CONTEXT_TURNS = settings.conversation_context_turns


@dataclass
class ConversationTurn:
    """单轮对话（一问一答）。"""

    id: str
    conversation_id: str
    question: str
    sql: str
    created_at: str = ""
    row_count: int = 0
    columns: list = field(default_factory=list)
    columns_summary: str = ""
    executed: bool = False
    execution_error: str = ""
    key_insight: str = ""
    insight: str = ""
    followup_questions: list = field(default_factory=list)
    analysis_type: str = ""
    rows: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ConversationTurn":
        str_fields = ("created_at", "columns_summary", "key_insight", "insight", "analysis_type", "execution_error")
        list_fields = ("columns", "followup_questions", "rows")
        turn = cls(**{k: d.get(k, "" if k in str_fields else 0 if k == "row_count" else False if k == "executed" else [] if k in list_fields else "") for k in cls.__dataclass_fields__.keys()})
        for f in list_fields:
            if not isinstance(getattr(turn, f), list):
                setattr(turn, f, [])
        for f in ("insight", "analysis_type", "execution_error"):
            if not isinstance(getattr(turn, f), str):
                setattr(turn, f, "")
        return turn


@dataclass
class Conversation:
    """一个对话会话。"""

    id: str
    title: str           # 自动取第一轮问题（截断）
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Conversation":
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})



class ConversationStore:
    """多轮对话存储（MySQL octoever_meta）。

    2 张表：conversations / conversation_turns（FK CASCADE DELETE）。
    """

    def __init__(self, file_path: str | None = None, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    def _orm_to_conv(self, row) -> Conversation:
        return Conversation(
            id=row.id,
            title=row.title or "",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            updated_at=row.updated_at.strftime("%Y-%m-%d %H:%M:%S") if row.updated_at else "",
        )

    def _orm_to_turn(self, row) -> ConversationTurn:
        return ConversationTurn(
            id=row.id,
            conversation_id=row.conversation_id,
            question=row.question or "",
            sql=row.sql or "",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            row_count=row.row_count or 0,
            columns=row.columns if row.columns else [],
            columns_summary=row.columns_summary or "",
            executed=bool(row.executed),
            execution_error=row.execution_error or "",
            key_insight=row.key_insight or "",
            insight=row.insight or "",
            followup_questions=row.followup_questions if row.followup_questions else [],
            analysis_type=row.analysis_type or "",
            rows=row.rows if row.rows else [],
        )

    # ---- Conversation CRUD ----

    def create(self, title: str = "") -> Conversation:
        from ..models.base import get_meta_session
        from ..models.nl2sql import Conversation as ConvModel

        conv_id = uuid.uuid4().hex[:12]
        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")

        session = get_meta_session()
        try:
            row = ConvModel(
                id=conv_id, tenant_id=self._tenant_id,
                title=title or "新对话",
                created_at=now, updated_at=now,
            )
            session.add(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        return Conversation(id=conv_id, title=title or "新对话", created_at=now_str, updated_at=now_str)

    def list_all(self) -> list[Conversation]:
        from ..models.base import get_meta_session
        from ..models.nl2sql import Conversation as ConvModel

        session = get_meta_session()
        try:
            rows = session.query(ConvModel).filter(
                ConvModel.tenant_id == self._tenant_id,
            ).order_by(ConvModel.updated_at.desc()).all()
            return [self._orm_to_conv(r) for r in rows]
        finally:
            session.close()

    def get(self, conv_id: str) -> Conversation | None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import Conversation as ConvModel

        session = get_meta_session()
        try:
            row = session.query(ConvModel).filter(
                ConvModel.id == conv_id,
                ConvModel.tenant_id == self._tenant_id,
            ).first()
            return self._orm_to_conv(row) if row else None
        finally:
            session.close()

    def delete(self, conv_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.nl2sql import Conversation as ConvModel

        session = get_meta_session()
        try:
            row = session.query(ConvModel).filter(
                ConvModel.id == conv_id,
                ConvModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            # FK CASCADE will delete turns
            session.delete(row)
            session.commit()
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update_title(self, conv_id: str, title: str) -> None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import Conversation as ConvModel

        session = get_meta_session()
        try:
            session.query(ConvModel).filter(
                ConvModel.id == conv_id,
                ConvModel.tenant_id == self._tenant_id,
            ).update({"title": title, "updated_at": datetime.now()})
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---- Turns ----

    def add_turn(
        self, conv_id: str, question: str, sql: str,
        row_count: int = 0, columns_summary: str = "", key_insight: str = "",
        insight: str = "", followup_questions: list | None = None,
        analysis_type: str = "",
        columns: list | None = None, executed: bool = False,
        execution_error: str = "",
        rows: list | None = None,
    ) -> ConversationTurn | None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import Conversation as ConvModel
        from ..models.nl2sql import ConversationTurn as TurnModel

        turn_id = uuid.uuid4().hex[:12]
        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")

        session = get_meta_session()
        try:
            # Verify conversation exists
            conv = session.query(ConvModel).filter(
                ConvModel.id == conv_id,
                ConvModel.tenant_id == self._tenant_id,
            ).first()
            if not conv:
                return None

            # First turn: auto-title
            existing_count = session.query(TurnModel).filter(
                TurnModel.conversation_id == conv_id,
            ).count()
            if existing_count == 0:
                conv.title = question[:40] + ("..." if len(question) > 40 else "")

            conv.updated_at = now

            # Add turn
            turn_row = TurnModel(
                id=turn_id, tenant_id=self._tenant_id,
                conversation_id=conv_id,
                question=question, sql=sql,
                created_at=now, row_count=row_count,
                columns=columns or [], columns_summary=columns_summary,
                executed=executed, execution_error=execution_error or "",
                key_insight=key_insight, insight=insight,
                followup_questions=followup_questions or [],
                analysis_type=analysis_type, rows=rows or [],
            )
            session.add(turn_row)
            session.flush()

            # Enforce max turns per conversation
            with session.no_autoflush:
                all_turn_ids = [r[0] for r in session.query(TurnModel.id).filter(
                    TurnModel.conversation_id == conv_id,
                ).order_by(TurnModel.created_at.asc()).all()]
            if len(all_turn_ids) > MAX_TURNS_PER_CONVERSATION:
                for old_id in all_turn_ids[:len(all_turn_ids) - MAX_TURNS_PER_CONVERSATION]:
                    session.query(TurnModel).filter(TurnModel.id == old_id).delete()

            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        return ConversationTurn(
            id=turn_id, conversation_id=conv_id,
            question=question, sql=sql, created_at=now_str,
            row_count=row_count, columns=columns or [],
            columns_summary=columns_summary, executed=executed,
            execution_error=execution_error or "",
            key_insight=key_insight, insight=insight,
            followup_questions=followup_questions or [],
            analysis_type=analysis_type, rows=rows or [],
        )

    def get_turns(self, conv_id: str, limit: int = MAX_CONTEXT_TURNS) -> list[ConversationTurn]:
        from ..models.base import get_meta_session
        from ..models.nl2sql import ConversationTurn as TurnModel

        session = get_meta_session()
        try:
            rows = session.query(TurnModel).filter(
                TurnModel.conversation_id == conv_id,
                TurnModel.tenant_id == self._tenant_id,
            ).order_by(TurnModel.created_at.desc()).limit(limit).all()
            turns = [self._orm_to_turn(r) for r in rows]
            turns.reverse()  # Return in chronological order
            return turns
        finally:
            session.close()

    def get_all_turns(self, conv_id: str) -> list[ConversationTurn]:
        from ..models.base import get_meta_session
        from ..models.nl2sql import ConversationTurn as TurnModel

        session = get_meta_session()
        try:
            rows = session.query(TurnModel).filter(
                TurnModel.conversation_id == conv_id,
                TurnModel.tenant_id == self._tenant_id,
            ).order_by(TurnModel.created_at.asc()).all()
            return [self._orm_to_turn(r) for r in rows]
        finally:
            session.close()

    def count_turns(self, conv_id: str) -> int:
        from ..models.base import get_meta_session
        from ..models.nl2sql import ConversationTurn as TurnModel

        session = get_meta_session()
        try:
            return session.query(TurnModel).filter(
                TurnModel.conversation_id == conv_id,
                TurnModel.tenant_id == self._tenant_id,
            ).count()
        finally:
            session.close()

    def build_context_prompt(self, conv_id: str) -> str:
        """构建对话上下文字符串，供 LLM prompt 使用。"""
        turns = self.get_turns(conv_id, limit=MAX_CONTEXT_TURNS)
        if not turns:
            return ""

        lines = ["## Conversation History (previous Q&A in this session)"]
        for i, t in enumerate(turns, 1):
            lines.append(f"Q{i}: {t.question}")
            lines.append(f"SQL{i}: {t.sql}")
            if t.key_insight:
                insight = t.key_insight[:200] + "..." if len(t.key_insight) > 200 else t.key_insight
                lines.append(f"Result{i}: {insight}")
            elif t.columns_summary:
                lines.append(f"Result{i}: [{t.row_count} rows, columns: {t.columns_summary}]")
        lines.append("")
        lines.append("Use the conversation history to understand pronouns, references, and context.")
        lines.append("When the user says 'this', 'that', 'these', 'it', refer to the most recent result columns and data.")
        lines.append("The current question may refer to entities, categories, or conditions from previous results.")
        return "\n".join(lines)


# ── 单例 ─────────────────────────────────────────────────────────────────

_stores: dict[str, ConversationStore] = {}
_store_lock = threading.Lock()


def get_conversation_store(tenant_id: str = "default") -> ConversationStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ConversationStore(tenant_id=tenant_id)
        return _stores[tenant_id]
