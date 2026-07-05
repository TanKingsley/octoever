"""
标注数据存储 —— 人工审核/修正 SQL，构建微调数据集。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Literal

from ..config import settings
from ..utils.atomic_write import atomic_write_json

logger = logging.getLogger(__name__)

DEFAULT_ANNOTATION_FILE = "annotations.json"
AnnotationStatus = Literal["pending", "approved", "rejected", "corrected"]


@dataclass
class Annotation:
    """单条标注记录。"""

    id: str
    question: str
    original_sql: str           # LLM 原始生成
    corrected_sql: str | None = None  # 人工修正后的 SQL
    rating: int = 0             # 1-5 评分，0=未评分
    comment: str = ""           # 审核备注
    reviewer: str = ""          # 审核人
    tags: list[str] = field(default_factory=list)
    status: AnnotationStatus = "pending"
    created_at: str = ""        # ISO 8601
    reviewed_at: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Annotation":
        defaults = {
            "corrected_sql": None, "rating": 0, "comment": "", "reviewer": "",
            "tags": [], "status": "pending", "created_at": "", "reviewed_at": None,
        }
        for k, v in defaults.items():
            d.setdefault(k, v)
        return cls(**{k: d[k] for k in cls.__dataclass_fields__.keys() if k in d})


class AnnotationStore:
    """线程安全的标注存储（JSON 文件持久化）。"""

    def __init__(self, file_path: str | None = None, tenant_id: str = "default"):
        if file_path:
            self._file_path = Path(file_path)
        else:
            self._file_path = settings.project_root / "data" / tenant_id / DEFAULT_ANNOTATION_FILE
        self._lock = threading.Lock()
        self._entries: list[Annotation] = []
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
                self._entries = [Annotation.from_dict(e) for e in raw]
                logger.info(f"加载了 {len(self._entries)} 条标注数据")
            except Exception as e:
                logger.warning(f"加载标注数据失败: {e}")
                self._entries = []
        else:
            self._entries = []

    def _save(self) -> None:
        try:
            data = [e.to_dict() for e in self._entries]
            atomic_write_json(self._file_path, data)
        except Exception as e:
            logger.error(f"保存标注数据失败: {e}")

    # ---- CRUD ----

    def add(self, question: str, original_sql: str, tags: list[str] | None = None) -> Annotation:
        """添加待审核的标注记录。"""
        self._ensure_loaded()
        entry = Annotation(
            id=uuid.uuid4().hex[:12],
            question=question,
            original_sql=original_sql,
            tags=tags or [],
            status="pending",
            created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )
        with self._lock:
            self._entries.insert(0, entry)
            self._save()
        return entry

    def update(self, entry_id: str, **kwargs) -> Annotation | None:
        """更新标注（修正 SQL、评分、状态等）。"""
        self._ensure_loaded()
        with self._lock:
            for e in self._entries:
                if e.id == entry_id:
                    for k, v in kwargs.items():
                        if hasattr(e, k):
                            setattr(e, k, v)
                    # 如果状态变更且非 pending，记录审核时间
                    if "status" in kwargs and kwargs["status"] != "pending":
                        e.reviewed_at = time.strftime("%Y-%m-%d %H:%M:%S")
                    self._save()
                    return e
        return None

    def delete(self, entry_id: str) -> bool:
        """删除标注记录。"""
        self._ensure_loaded()
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e.id != entry_id]
            if len(self._entries) < before:
                self._save()
                return True
        return False

    def get(self, entry_id: str) -> Annotation | None:
        """获取单条标注。"""
        self._ensure_loaded()
        with self._lock:
            for e in self._entries:
                if e.id == entry_id:
                    return e
        return None

    def list_all(self, limit: int = 50, offset: int = 0,
                 status: str | None = None, search: str = "",
                 min_rating: int = 0) -> list[Annotation]:
        """列出标注记录（支持过滤）。"""
        self._ensure_loaded()
        with self._lock:
            entries = list(self._entries)

        if status:
            entries = [e for e in entries if e.status == status]
        if min_rating > 0:
            entries = [e for e in entries if e.rating >= min_rating]
        if search:
            q = search.lower()
            entries = [e for e in entries if q in e.question.lower() or q in e.original_sql.lower()]

        return entries[offset:offset + limit]

    def count(self, status: str | None = None) -> int:
        """标注条目数。"""
        self._ensure_loaded()
        with self._lock:
            if status:
                return sum(1 for e in self._entries if e.status == status)
            return len(self._entries)

    def stats(self) -> dict:
        """标注汇总统计。"""
        self._ensure_loaded()
        with self._lock:
            total = len(self._entries)
            pending = sum(1 for e in self._entries if e.status == "pending")
            approved = sum(1 for e in self._entries if e.status == "approved")
            rejected = sum(1 for e in self._entries if e.status == "rejected")
            corrected = sum(1 for e in self._entries if e.status == "corrected")
            rated = sum(1 for e in self._entries if e.rating > 0)
            avg_rating = (
                round(sum(e.rating for e in self._entries if e.rating > 0) / rated, 2)
                if rated > 0 else 0
            )
            return {
                "total": total,
                "pending": pending,
                "approved": approved,
                "rejected": rejected,
                "corrected": corrected,
                "rated_count": rated,
                "avg_rating": avg_rating,
            }

    def export_training_data(self, status_filter: list[str] | None = None) -> list[dict]:
        """导出为 fine-tuning 格式 (JSONL compatible)。

        只导出已审核通过或已修正的记录，每行 {question, sql}。
        """
        self._ensure_loaded()
        if status_filter is None:
            status_filter = ["approved", "corrected"]
        with self._lock:
            result = []
            for e in self._entries:
                if e.status in status_filter:
                    sql = e.corrected_sql or e.original_sql
                    if sql:
                        result.append({
                            "question": e.question,
                            "sql": sql.strip().rstrip(";") + ";",
                        })
            return result
