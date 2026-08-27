"""
分享存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


@dataclass
class Share:
    """一条分享。kind='card' 单卡；kind='board' 整板合集（cards 存每张卡片快照）。"""
    id: str
    question: str
    sql: str
    insight: str = ""
    columns: list = None
    rows: list = None
    chart_img: str = ""
    kind: str = "card"
    cards: list = None
    created_at: str = ""
    expires_at: str = ""

    def __post_init__(self):
        if self.columns is None: self.columns = []
        if self.rows is None: self.rows = []
        if self.cards is None: self.cards = []

    def to_dict(self) -> dict:
        d = asdict(self)
        d["rows"] = d["rows"][:500]  # 单卡最多展示500行
        if self.kind == "board" and isinstance(self.cards, list):
            # 整板合集：每张卡片行数也封顶，避免分享页一次性拉爆
            d["cards"] = [dict(c) if isinstance(c, dict) else {} for c in self.cards]
            for c in d["cards"]:
                rows = c.get("rows")
                if isinstance(rows, list):
                    c["rows"] = rows[:500]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Share":
        defaults = {"columns": [], "rows": [], "cards": []}
        return cls(**{k: d.get(k, defaults.get(k, "")) for k in cls.__dataclass_fields__.keys()})



class ShareStore:
    """分享存储（MySQL octoever_meta）。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    def _orm_to_share(self, row) -> Share:
        return Share(
            id=row.id,
            question=row.question or "",
            sql=row.sql or "",
            insight=row.insight or "",
            columns=row.columns if row.columns else [],
            rows=row.rows if row.rows else [],
            chart_img=row.chart_img or "",
            kind=(row.kind or "card") if hasattr(row, "kind") else "card",
            cards=row.cards if hasattr(row, "cards") and row.cards else [],
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            expires_at=row.expires_at.strftime("%Y-%m-%d %H:%M:%S") if row.expires_at else "",
        )

    def create(self, question: str, sql: str, insight: str = "",
               columns: list | None = None, rows: list | None = None,
               chart_img: str = "", expire_days: int = 0,
               kind: str = "card", cards: list | None = None) -> Share:
        from ..models.base import get_meta_session
        from ..models.utilities import Share as ShareModel

        sid = uuid.uuid4().hex  # 128bit 熵，防匿名读取被枚举爆破（旧 8 位 hex 仅 32bit）
        now = datetime.now()
        expires_at = None
        if expire_days > 0:
            expires_at = now + timedelta(days=expire_days)

        session = get_meta_session()
        try:
            row = ShareModel(
                id=sid,
                tenant_id=self._tenant_id,
                question=question,
                sql=sql,
                insight=insight,
                columns=columns or [],
                rows=(rows or [])[:500],
                chart_img=chart_img,
                kind=kind or "card",
                cards=cards or [],
                created_at=now,
                expires_at=expires_at,
            )
            session.add(row)
            session.flush()
            # Enforce max 100 entries
            with session.no_autoflush:
                all_ids = [r[0] for r in session.query(ShareModel.id).filter(
                    ShareModel.tenant_id == self._tenant_id,
                ).order_by(ShareModel.created_at.asc()).all()]
            if len(all_ids) > 100:
                for old_id in all_ids[:len(all_ids) - 100]:
                    session.query(ShareModel).filter(ShareModel.id == old_id).delete()
            session.commit()
            logger.info(f"🔗 分享创建: id={sid}, question={question[:50]}..., expire_days={expire_days}")
            return self._orm_to_share(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get(self, sid: str) -> Share | None:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import Share as ShareModel

        session = get_meta_session()
        try:
            row = session.query(ShareModel).filter(
                ShareModel.id == sid,
                ShareModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            s = self._orm_to_share(row)
            if s.expires_at and s.expires_at < _time.strftime("%Y-%m-%d %H:%M:%S"):
                return None
            return s
        finally:
            session.close()

    def delete(self, sid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import Share as ShareModel

        session = get_meta_session()
        try:
            row = session.query(ShareModel).filter(
                ShareModel.id == sid,
                ShareModel.tenant_id == self._tenant_id,
            ).first()
            if row:
                session.delete(row)
                session.commit()
                logger.info(f"🔗 分享删除: id={sid}")
                return True
            return False
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def list_all(self) -> list[Share]:
        """返回所有分享记录。"""
        return list(self._items.values())

    def _ensure_loaded(self) -> None:
        """兼容 JSON 后端的公开方法（MySQL 无需预加载）。"""
        pass

    @property
    def _items(self) -> dict[str, Share]:
        """兼容旧路由中直接访问 ._items 的属性。"""
        from ..models.base import get_meta_session
        from ..models.utilities import Share as ShareModel
        session = get_meta_session()
        try:
            rows = session.query(ShareModel).filter(
                ShareModel.tenant_id == self._tenant_id,
            ).all()
            return {r.id: self._orm_to_share(r) for r in rows}
        finally:
            session.close()


# ── 全局单例 ─────────────────────────────────────────────────────────────

_stores: dict[str, ShareStore] = {}
_lock = threading.Lock()


def get_share_store(tenant_id: str = "default") -> ShareStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = ShareStore(tenant_id=tenant_id)
        return _stores[tenant_id]
