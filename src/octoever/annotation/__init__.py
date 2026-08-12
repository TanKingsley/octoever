"""
标注数据存储 —— 支持 JSON 文件和 MySQL 两种后端。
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
    """标注存储（MySQL octoever_meta）。

    Note: The ORM model stores *rating* as a string (String(16)),
    but the Python dataclass uses int. We convert on the fly.
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    def _orm_to_annotation(self, row) -> Annotation:
        # rating is stored as string in MySQL
        try:
            rating = int(row.rating) if row.rating else 0
        except (ValueError, TypeError):
            rating = 0
        return Annotation(
            id=row.id,
            question=row.question or "",
            original_sql=row.original_sql or "",
            corrected_sql=row.corrected_sql or None,
            rating=rating,
            comment=row.comment or "",
            reviewer=row.reviewer or "",
            tags=row.tags if row.tags else [],
            status=row.status or "pending",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            reviewed_at=row.reviewed_at.strftime("%Y-%m-%d %H:%M:%S") if row.reviewed_at else None,
        )

    def add(self, question: str, original_sql: str, tags: list[str] | None = None) -> Annotation:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        ann_id = uuid.uuid4().hex[:12]
        session = get_meta_session()
        try:
            row = AnnotationModel(
                id=ann_id,
                tenant_id=self._tenant_id,
                question=question,
                original_sql=original_sql,
                tags=tags or [],
                status="pending",
                created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            session.add(row)
            session.commit()
            return self._orm_to_annotation(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update(self, entry_id: str, **kwargs) -> Annotation | None:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        session = get_meta_session()
        try:
            row = session.query(AnnotationModel).filter(
                AnnotationModel.id == entry_id,
                AnnotationModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in kwargs.items():
                if k == "rating":
                    v = str(v)  # store as string in MySQL
                if hasattr(row, k):
                    setattr(row, k, v)
            if "status" in kwargs and kwargs["status"] != "pending":
                row.reviewed_at = _time.strftime("%Y-%m-%d %H:%M:%S")
            session.commit()
            return self._orm_to_annotation(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete(self, entry_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        session = get_meta_session()
        try:
            row = session.query(AnnotationModel).filter(
                AnnotationModel.id == entry_id,
                AnnotationModel.tenant_id == self._tenant_id,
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

    def get(self, entry_id: str) -> Annotation | None:
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        session = get_meta_session()
        try:
            row = session.query(AnnotationModel).filter(
                AnnotationModel.id == entry_id,
                AnnotationModel.tenant_id == self._tenant_id,
            ).first()
            return self._orm_to_annotation(row) if row else None
        finally:
            session.close()

    def list_all(self, limit: int = 50, offset: int = 0,
                 status: str | None = None, search: str = "",
                 min_rating: int = 0) -> list[Annotation]:
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        session = get_meta_session()
        try:
            q = session.query(AnnotationModel).filter(
                AnnotationModel.tenant_id == self._tenant_id,
            )
            if status:
                q = q.filter(AnnotationModel.status == status)
            if min_rating > 0:
                q = q.filter(AnnotationModel.rating >= str(min_rating))
            if search:
                pattern = f"%{search}%"
                q = q.filter(
                    (AnnotationModel.question.like(pattern)) |
                    (AnnotationModel.original_sql.like(pattern))
                )
            rows = q.offset(offset).limit(limit).all()
            return [self._orm_to_annotation(r) for r in rows]
        finally:
            session.close()

    def count(self, status: str | None = None) -> int:
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        session = get_meta_session()
        try:
            q = session.query(AnnotationModel).filter(
                AnnotationModel.tenant_id == self._tenant_id,
            )
            if status:
                q = q.filter(AnnotationModel.status == status)
            return q.count()
        finally:
            session.close()

    def stats(self) -> dict:
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        session = get_meta_session()
        try:
            base = session.query(AnnotationModel).filter(
                AnnotationModel.tenant_id == self._tenant_id,
            )
            total = base.count()
            pending = base.filter(AnnotationModel.status == "pending").count()
            approved = base.filter(AnnotationModel.status == "approved").count()
            rejected = base.filter(AnnotationModel.status == "rejected").count()
            corrected = base.filter(AnnotationModel.status == "corrected").count()

            # For avg_rating, load into Python since rating is a string column
            all_rows = base.filter(AnnotationModel.rating != "").filter(
                AnnotationModel.rating != "0",
            ).all()
            ratings = []
            for r in all_rows:
                try:
                    v = int(r.rating)
                    if v > 0:
                        ratings.append(v)
                except (ValueError, TypeError):
                    pass
            rated = len(ratings)
            avg_rating = round(sum(ratings) / rated, 2) if rated > 0 else 0

            return {
                "total": total,
                "pending": pending,
                "approved": approved,
                "rejected": rejected,
                "corrected": corrected,
                "rated_count": rated,
                "avg_rating": avg_rating,
            }
        finally:
            session.close()

    def export_training_data(self, status_filter: list[str] | None = None) -> list[dict]:
        from ..models.base import get_meta_session
        from ..models.utilities import Annotation as AnnotationModel

        if status_filter is None:
            status_filter = ["approved", "corrected"]

        session = get_meta_session()
        try:
            rows = session.query(AnnotationModel).filter(
                AnnotationModel.tenant_id == self._tenant_id,
                AnnotationModel.status.in_(status_filter),
            ).all()
            result = []
            for r in rows:
                sql = r.corrected_sql or r.original_sql
                if sql:
                    result.append({
                        "question": r.question or "",
                        "sql": sql.strip().rstrip(";") + ";",
                    })
            return result
        finally:
            session.close()


