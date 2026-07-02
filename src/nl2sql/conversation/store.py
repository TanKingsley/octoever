"""
多轮对话持久化存储 —— JSON 文件，管理会话和对话轮次。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path

from ..config import settings
from ..utils.atomic_write import atomic_write_json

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
    """线程安全的多轮对话存储（JSON 文件持久化）。

    两个文件：
    - conversations.json  → [{id, title, created_at, updated_at}, ...]
    - conversation_turns.json → [{id, conversation_id, question, sql, created_at}, ...]
    """

    def __init__(self, file_path: str | None = None, tenant_id: str = "default"):
        base = Path(file_path) if file_path else settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._conv_path = base / DEFAULT_CONVERSATION_FILE
        self._turns_path = base / "conversation_turns.json"
        self._lock = threading.Lock()
        self._conversations: list[Conversation] = []
        self._turns: list[ConversationTurn] = []
        self._loaded = False

    # ---- Persistence ----

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._load()
            self._loaded = True

    def _load(self) -> None:
        for path, target, cls in [
            (self._conv_path, "_conversations", Conversation),
            (self._turns_path, "_turns", ConversationTurn),
        ]:
            if path.exists():
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    setattr(self, target, [cls.from_dict(e) for e in raw])
                except Exception as e:
                    logger.warning(f"加载 {path.name} 失败: {e}")

    def _save(self) -> None:
        for path, data in [
            (self._conv_path, [c.to_dict() for c in self._conversations]),
            (self._turns_path, [t.to_dict() for t in self._turns]),
        ]:
            try:
                atomic_write_json(path, data)
            except Exception as e:
                logger.error(f"保存 {path.name} 失败: {e}")

    # ---- Conversation CRUD ----

    def create(self, title: str = "") -> Conversation:
        """创建新对话。"""
        self._ensure_loaded()
        conv = Conversation(
            id=uuid.uuid4().hex[:12],
            title=title or "新对话",
            created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            updated_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )
        with self._lock:
            self._conversations.insert(0, conv)
            self._save()
        return conv

    def list_all(self) -> list[Conversation]:
        """列出所有对话（按更新时间倒序）。"""
        self._ensure_loaded()
        with self._lock:
            return sorted(self._conversations, key=lambda c: c.updated_at, reverse=True)

    def get(self, conv_id: str) -> Conversation | None:
        """获取单个对话。"""
        self._ensure_loaded()
        with self._lock:
            for c in self._conversations:
                if c.id == conv_id:
                    return c
        return None

    def delete(self, conv_id: str) -> bool:
        """删除对话及其所有轮次。"""
        self._ensure_loaded()
        with self._lock:
            before = len(self._conversations)
            self._conversations = [c for c in self._conversations if c.id != conv_id]
            self._turns = [t for t in self._turns if t.conversation_id != conv_id]
            if len(self._conversations) < before:
                self._save()
                return True
        return False

    def update_title(self, conv_id: str, title: str) -> None:
        """更新对话标题。"""
        self._ensure_loaded()
        with self._lock:
            for c in self._conversations:
                if c.id == conv_id:
                    c.title = title
                    c.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")
                    self._save()
                    return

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
        """添加一轮对话。自动更新对话标题（第一轮）+ 时间戳。"""
        self._ensure_loaded()
        with self._lock:
            # 验证对话存在
            conv = None
            for c in self._conversations:
                if c.id == conv_id:
                    conv = c
                    break
            if conv is None:
                return None

            # 第一轮且未手动命名时，用问题作为标题
            existing_turns = [t for t in self._turns if t.conversation_id == conv_id]
            if not existing_turns and not conv.title.strip():
                conv.title = question[:40] + ("..." if len(question) > 40 else "")

            conv.updated_at = time.strftime("%Y-%m-%d %H:%M:%S")

            turn = ConversationTurn(
                id=uuid.uuid4().hex[:12],
                conversation_id=conv_id,
                question=question,
                sql=sql,
                created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                row_count=row_count,
                columns=columns or [],
                columns_summary=columns_summary,
                executed=executed,
                execution_error=execution_error or "",
                key_insight=key_insight,
                insight=insight,
                followup_questions=followup_questions or [],
                analysis_type=analysis_type,
                rows=rows or [],
            )
            self._turns.append(turn)

            # 限制最大轮次
            conv_turns = [t for t in self._turns if t.conversation_id == conv_id]
            if len(conv_turns) > MAX_TURNS_PER_CONVERSATION:
                oldest = sorted(conv_turns, key=lambda t: t.created_at)[:len(conv_turns) - MAX_TURNS_PER_CONVERSATION]
                for old in oldest:
                    self._turns.remove(old)

            self._save()
            return turn

    def get_turns(self, conv_id: str, limit: int = MAX_CONTEXT_TURNS) -> list[ConversationTurn]:
        """获取对话的最近 N 轮（用于 LLM 上下文）。"""
        self._ensure_loaded()
        with self._lock:
            turns = [t for t in self._turns if t.conversation_id == conv_id]
            turns.sort(key=lambda t: t.created_at)
            return turns[-limit:] if len(turns) > limit else turns

    def get_all_turns(self, conv_id: str) -> list[ConversationTurn]:
        """获取对话的所有轮次。"""
        self._ensure_loaded()
        with self._lock:
            turns = [t for t in self._turns if t.conversation_id == conv_id]
            turns.sort(key=lambda t: t.created_at)
            return turns

    def count_turns(self, conv_id: str) -> int:
        """对话轮次数。"""
        self._ensure_loaded()
        with self._lock:
            return sum(1 for t in self._turns if t.conversation_id == conv_id)

    def build_context_prompt(self, conv_id: str) -> str:
        """构建对话上下文字符串，供 LLM prompt 使用。

        包含历史问答对和执行结果摘要，帮助 LLM 理解指代关系：
        "这个品类"、"按周拆分" 等代词可以通过上一轮结果中的列名和数据来解析。
        """
        turns = self.get_turns(conv_id, limit=MAX_CONTEXT_TURNS)
        if not turns:
            return ""

        lines = ["## Conversation History (previous Q&A in this session)"]
        for i, t in enumerate(turns, 1):
            lines.append(f"Q{i}: {t.question}")
            lines.append(f"SQL{i}: {t.sql}")
            if t.key_insight:
                # 截断过长的洞察
                insight = t.key_insight[:200] + "..." if len(t.key_insight) > 200 else t.key_insight
                lines.append(f"Result{i}: {insight}")
            elif t.columns_summary:
                lines.append(f"Result{i}: [{t.row_count} rows, columns: {t.columns_summary}]")
        lines.append("")
        lines.append("Use the conversation history to understand pronouns, references, and context.")
        lines.append("When the user says 'this', 'that', 'these', 'it', refer to the most recent result columns and data.")
        lines.append("The current question may refer to entities, categories, or conditions from previous results.")
        return "\n".join(lines)
