"""
洞察反馈存储 —— 用户对 AI 洞察质量的 👍👎 评价。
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
    """线程安全的洞察反馈存储（JSON 文件持久化，追加模式）。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "insight_feedback.json"
        self._lock = threading.Lock()
        self._items: list[InsightFeedback] = []
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    raw = json.loads(self._path.read_text(encoding="utf-8"))
                    self._items = [InsightFeedback.from_dict(e) for e in raw]
                    logger.debug(f"💡 洞察反馈加载: {len(self._items)} 条, path={self._path}")
                except (json.JSONDecodeError, KeyError) as e:
                    logger.warning(f"⚠️ 洞察反馈文件解析失败: {self._path}, error={e}")
                    self._items = []
            self._loaded = True

    def _save(self) -> None:
        data = [f.to_dict() for f in self._items]
        try:
            self._path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error(f"❌ 洞察反馈保存失败: {self._path}, error={e}")
            raise

    def add(self, question: str, sql: str, insight_text: str,
            rating: str, comment: str = "") -> InsightFeedback:
        self._ensure_loaded()
        with self._lock:
            # 同一问题+洞察只保留最新评价（upsert）
            for existing in self._items:
                if existing.question == question and existing.insight_text[:200] == insight_text[:200]:
                    existing.rating = rating
                    existing.comment = comment[:200]
                    existing.created_at = time.strftime("%Y-%m-%d %H:%M:%S")
                    self._save()
                    logger.debug(f"💡 洞察反馈更新(upsert): id={existing.id}, rating={rating}")
                    return existing
            # 新记录
            fb = InsightFeedback(
                id=uuid.uuid4().hex[:12],
                question=question,
                sql=sql,
                insight_text=insight_text[:500],
                rating=rating,
                comment=comment[:200],
                created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            self._items.append(fb)
            if len(self._items) > 200:
                self._items = self._items[-200:]
            self._save()
            logger.info(f"💡 洞察反馈添加: id={fb.id}, rating={rating}, question={question[:50]}...")
            return fb

    def stats(self) -> dict:
        """统计反馈数据。"""
        self._ensure_loaded()
        with self._lock:
            total = len(self._items)
            up = sum(1 for f in self._items if f.rating == "up")
            down = total - up
            return {"total": total, "up": up, "down": down,
                    "rate": round(up / total * 100, 1) if total > 0 else 0}


# 全局单例
_stores: dict[str, InsightFeedbackStore] = {}
_lock = threading.Lock()


def get_insight_feedback_store(tenant_id: str = "default") -> InsightFeedbackStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = InsightFeedbackStore(tenant_id=tenant_id)
        return _stores[tenant_id]
