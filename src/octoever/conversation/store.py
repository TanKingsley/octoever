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
    rag_meta: dict = field(default_factory=dict)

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
        if not isinstance(turn.rag_meta, dict):
            turn.rag_meta = {}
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
            rag_meta=row.rag_meta if row.rag_meta else {},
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

    def list_with_counts(self) -> list[tuple[Conversation, int]]:
        """一次 LEFT JOIN + GROUP BY 返回全部会话及各自轮次数（updated_at 倒序）。

        替代 list_all + 逐条 count_turns 的 N+1（后者每条会话都新开一次 session + COUNT 查询，
        会话数百时单请求即数百次 DB 往返，首页 /conversations 慢的根因）。语义与
        list_all + count_turns 一致：0 轮会话 turn_count=0，顺序同 updated_at 倒序。
        """
        from sqlalchemy import func as sa_func
        from ..models.base import get_meta_session
        from ..models.nl2sql import Conversation as ConvModel, ConversationTurn as TurnModel

        session = get_meta_session()
        try:
            rows = (
                session.query(ConvModel, sa_func.count(TurnModel.id))
                .outerjoin(TurnModel, TurnModel.conversation_id == ConvModel.id)
                .filter(ConvModel.tenant_id == self._tenant_id)
                .group_by(ConvModel.id)
                .order_by(ConvModel.updated_at.desc())
                .all()
            )
            return [(self._orm_to_conv(c), int(n or 0)) for c, n in rows]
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
        rag_meta: dict | None = None,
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
                rag_meta=rag_meta or {},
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
            rag_meta=rag_meta or {},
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

    def get_query_turns(self, conv_id: str, limit: int = MAX_CONTEXT_TURNS) -> list[ConversationTurn]:
        """获取最近 N 轮「携带真实查询」的对话（过滤闲聊/meta 等无 SQL 轮次）。

        多轮上下文理解的锚点不该机械取上一轮——上一轮可能是 chat/meta 或生成失败。
        这里多取几轮再过滤，保证过滤后仍能凑满 limit 个查询轮。
        RAG 轮次（analysis_type=="rag"）同样视为有效上下文轮次，纳入多轮理解。
        """
        raw = self.get_turns(conv_id, limit=max(limit * 3, 30))
        return [t for t in raw if (t.sql or "").strip() or t.analysis_type == "rag"][-limit:]

    def get_context_turns(self, conv_id: str, limit: int = MAX_CONTEXT_TURNS) -> list[ConversationTurn]:
        """多轮**上下文改写**用的轮次：查询轮 + 结构问答轮（meta）+ RAG 轮。

        🔴 为什么必须和 `get_query_turns` 分开：meta 轮存的是**空 SQL**（它不是一次查询），
        但它是「这张表 / 这个表」唯一的指代来源 ——
        「介绍下 case_info 表」→「看下这张表前五行数据」，后一句要走 SQL 生成，
        而生成上下文原先只认有 SQL 的轮次 ⇒ 指代在改写阶段就断了，模型只能自己猜一张表。
        这里把 meta 轮一并交给上下文改写（摘要取 `key_insight`，meta 轮里它带表名）。

        ⛔ 别把这个口径并进 `get_query_turns`：它同时决定编辑模式的 `last_sql`，
        meta 轮混进去会让「把刚才的查询改一下」拿到一句表结构说明。
        """
        raw = self.get_turns(conv_id, limit=max(limit * 3, 30))
        return [t for t in raw
                if (t.sql or "").strip() or t.analysis_type in ("rag", "meta")][-limit:]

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
        """构建对话上下文字符串（按权重排版），供 LLM prompt 使用。

        最近一轮给完整 SQL + 结果（最重要的参照，模型天然最依赖它）；
        更早轮次只留问题 + 一行结果摘要（控 token、降噪音）——这就是"前一轮权重最大"。
        只纳入有 SQL 的查询轮，闲聊/meta 轮不进入生成上下文。
        """
        turns = self.get_query_turns(conv_id, limit=MAX_CONTEXT_TURNS)
        if not turns:
            return ""

        def _result_line(t: ConversationTurn, max_len: int = 100) -> str:
            if t.key_insight:
                insight = t.key_insight.replace("\n", " ").strip()
                return insight[:max_len] + ("…" if len(insight) > max_len else "")
            if t.columns_summary:
                return f"[{t.row_count} rows, columns: {t.columns_summary}]"
            return f"[{t.row_count} rows]"

        lines = ["## 对话上下文（最近多轮 Q/A，越靠后越接近当前问题）"]
        last_idx = len(turns) - 1
        for i, t in enumerate(turns):
            if i == last_idx:
                lines.append("-- 最近一轮（最重要，重点参考）:")
                lines.append(f"Q: {t.question}")
                if t.sql:
                    lines.append(f"SQL: {t.sql}")
                lines.append(f"结果: {_result_line(t)}")
            else:
                lines.append(f"-- 早前第 {i + 1} 轮:")
                lines.append(f"Q: {t.question}")
                lines.append(f"结果: {_result_line(t, 80)}")
        lines.append("")
        lines.append("理解代词、省略与延续时，优先以最近一轮为准；更早轮次用于补全话题背景。")
        lines.append("当前问题可能引用前面轮次的实体、类别或查询条件。")
        return "\n".join(lines)


# ── 单例 ─────────────────────────────────────────────────────────────────

_stores: dict[str, ConversationStore] = {}
_store_lock = threading.Lock()


def get_conversation_store(tenant_id: str = "default") -> ConversationStore:
    with _store_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ConversationStore(tenant_id=tenant_id)
        return _stores[tenant_id]
