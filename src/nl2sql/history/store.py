"""
查询历史持久化存储 —— JSON 文件，与 FewShotStore 模式一致。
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
        return entry


class QueryHistoryStore:
    """线程安全的查询历史存储（JSON 文件持久化）。"""

    def __init__(self, file_path: str | None = None, tenant_id: str = "default"):
        if file_path:
            self._file_path = Path(file_path)
        else:
            self._file_path = settings.project_root / "data" / tenant_id / DEFAULT_HISTORY_FILE
        self._lock = threading.Lock()
        self._entries: list[HistoryEntry] = []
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
        if self._file_path.exists():
            try:
                raw = json.loads(self._file_path.read_text(encoding="utf-8"))
                self._entries = [HistoryEntry.from_dict(e) for e in raw]
                logger.info(f"加载了 {len(self._entries)} 条查询历史")
            except Exception as e:
                logger.warning(f"加载查询历史失败: {e}，将使用空历史")
                self._entries = []
        else:
            self._entries = []

    def _save(self) -> None:
        try:
            data = [e.to_dict() for e in self._entries]
            atomic_write_json(self._file_path, data)
        except Exception as e:
            logger.error(f"保存查询历史失败: {e}")

    # ---- CRUD ----

    def add(self, question: str, sql: str, dialect: str = "SQL",
            row_count: int = 0, from_cache: bool = False,
            insight: str = "", followup_questions: list[str] | None = None,
            analysis_type: str = "", created_by: str = "") -> HistoryEntry:
        """添加一条查询历史。"""
        self._ensure_loaded()
        entry = HistoryEntry(
            id=uuid.uuid4().hex[:12],
            question=question,
            sql=sql,
            created_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
            created_by=created_by,
            dialect=dialect,
            row_count=row_count,
            from_cache=from_cache,
            insight=insight,
            followup_questions=followup_questions or [],
            analysis_type=analysis_type,
        )
        with self._lock:
            self._entries.insert(0, entry)  # 最新在前
            # 超出上限：删除最旧的
            if len(self._entries) > MAX_HISTORY_ENTRIES:
                removed = self._entries[MAX_HISTORY_ENTRIES:]
                self._entries = self._entries[:MAX_HISTORY_ENTRIES]
                logger.debug(f"历史超出上限，删除 {len(removed)} 条旧记录")
            self._save()
        return entry

    def list_all(self, limit: int = 50, offset: int = 0,
                 search: str = "", favorite_only: bool = False) -> list[HistoryEntry]:
        """列出历史记录（支持搜索和过滤）。"""
        self._ensure_loaded()
        with self._lock:
            entries = list(self._entries)

        if favorite_only:
            entries = [e for e in entries if e.favorite]
        if search:
            q = search.lower()
            entries = [e for e in entries if q in e.question.lower() or q in e.sql.lower()]

        return entries[offset:offset + limit]

    def get(self, entry_id: str) -> HistoryEntry | None:
        """获取单条历史。"""
        self._ensure_loaded()
        with self._lock:
            for e in self._entries:
                if e.id == entry_id:
                    return e
        return None

    def delete(self, entry_id: str) -> bool:
        """删除单条历史。"""
        self._ensure_loaded()
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e.id != entry_id]
            if len(self._entries) < before:
                self._save()
                return True
        return False

    def clear(self) -> int:
        """清空所有历史。"""
        self._ensure_loaded()
        with self._lock:
            count = len(self._entries)
            self._entries = []
            self._save()
        return count

    def toggle_favorite(self, entry_id: str) -> bool | None:
        """切换收藏状态，返回新状态（None 表示未找到）。"""
        self._ensure_loaded()
        with self._lock:
            for e in self._entries:
                if e.id == entry_id:
                    e.favorite = not e.favorite
                    self._save()
                    return e.favorite
        return None

    def count(self, favorite_only: bool = False) -> int:
        """历史条目数。"""
        self._ensure_loaded()
        with self._lock:
            if favorite_only:
                return sum(1 for e in self._entries if e.favorite)
            return len(self._entries)
