"""
洞察反馈存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


@dataclass
class InsightFeedback:
    """一条洞察反馈。"""
    id: str
    question: str
    sql: str
    insight_text: str
    rating: str          # "up" | "down"
    comment: str = ""
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "InsightFeedback":
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})



class InsightFeedbackStore:
    """洞察反馈存储（MySQL octoever_meta）。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    def _orm_to_feedback(self, row) -> InsightFeedback:
        return InsightFeedback(
            id=row.id,
            question=row.question or "",
            sql=row.sql or "",
            insight_text=row.insight_text or "",
            rating=row.rating or "",
            comment=row.comment or "",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
        )

    def add(self, question: str, sql: str, insight_text: str,
            rating: str, comment: str = "") -> InsightFeedback:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightFeedback as IFModel

        session = get_meta_session()
        try:
            # Upsert: same question + first 200 chars of insight
            existing = session.query(IFModel).filter(
                IFModel.tenant_id == self._tenant_id,
                IFModel.question == question,
                IFModel.insight_text.like(insight_text[:200] + "%"),
            ).first()
            if existing:
                existing.rating = rating
                existing.comment = comment[:200]
                existing.created_at = _time.strftime("%Y-%m-%d %H:%M:%S")
                session.commit()
                logger.debug(f"💡 洞察反馈更新(upsert): id={existing.id}, rating={rating}")
                return self._orm_to_feedback(existing)

            fb_id = uuid.uuid4().hex[:12]
            row = IFModel(
                id=fb_id,
                tenant_id=self._tenant_id,
                question=question,
                sql=sql,
                insight_text=insight_text[:500],
                rating=rating,
                comment=comment[:200],
                created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            session.add(row)
            session.flush()
            # Enforce max 200
            with session.no_autoflush:
                all_ids = [r[0] for r in session.query(IFModel.id).filter(
                    IFModel.tenant_id == self._tenant_id,
                ).order_by(IFModel.created_at.asc()).all()]
            if len(all_ids) >= 200:
                for old_id in all_ids[:len(all_ids) - 199]:
                    session.query(IFModel).filter(IFModel.id == old_id).delete()
            session.commit()
            logger.info(f"💡 洞察反馈添加: id={fb_id}, rating={rating}, question={question[:50]}...")
            return self._orm_to_feedback(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def stats(self) -> dict:
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightFeedback as IFModel

        session = get_meta_session()
        try:
            total = session.query(IFModel).filter(
                IFModel.tenant_id == self._tenant_id,
            ).count()
            up = session.query(IFModel).filter(
                IFModel.tenant_id == self._tenant_id,
                IFModel.rating == "up",
            ).count()
            down = total - up
            return {
                "total": total, "up": up, "down": down,
                "rate": round(up / total * 100, 1) if total > 0 else 0,
            }
        finally:
            session.close()

    def list_all(self) -> list[InsightFeedback]:
        """返回所有洞察反馈记录。"""
        return list(self._items)

    def _ensure_loaded(self) -> None:
        """兼容 JSON 后端的公开方法（MySQL 无需预加载）。"""
        pass

    @property
    def _items(self) -> list[InsightFeedback]:
        """兼容旧路由中直接访问 ._items 的属性。"""
        from ..models.base import get_meta_session
        from ..models.nl2sql import InsightFeedback as IFModel
        session = get_meta_session()
        try:
            rows = session.query(IFModel).filter(
                IFModel.tenant_id == self._tenant_id,
            ).order_by(IFModel.created_at.desc()).all()
            return [self._orm_to_feedback(r) for r in rows]
        finally:
            session.close()


# ── 全局单例 ─────────────────────────────────────────────────────────────

_stores: dict[str, InsightFeedbackStore] = {}
_lock = threading.Lock()


def get_insight_feedback_store(tenant_id: str = "default") -> InsightFeedbackStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = InsightFeedbackStore(tenant_id=tenant_id)
        return _stores[tenant_id]
