"""
查询收藏夹存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


@dataclass
class Favorite:
    """一条收藏。"""
    id: str
    name: str            # 展示名称
    question: str        # 原始自然语言问题
    sql: str             # 生成的 SQL
    group: str = "默认"   # 分组名
    created_at: str = ""
    insight: str = ""
    followup_questions: list[str] = field(default_factory=list)
    analysis_type: str = ""
    published: bool = False  # 问题库发布开关（True 才进业务侧问题库）

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Favorite":
        fav = cls(**{k: d.get(k, "" if k not in ("group", "followup_questions", "published") else
                              ("默认" if k == "group" else ([] if k == "followup_questions" else False)))
                      for k in cls.__dataclass_fields__.keys()})
        if not isinstance(fav.followup_questions, list):
            fav.followup_questions = []
        if not isinstance(fav.insight, str):
            fav.insight = ""
        if not isinstance(fav.analysis_type, str):
            fav.analysis_type = ""
        if not isinstance(fav.published, bool):
            fav.published = bool(fav.published)
        return fav



class FavoritesStore:
    """收藏夹存储（MySQL octoever_meta）。

    数据库 favorites 表用 group_name 列存储分组名。
    groups 通过 DISTINCT group_name 推导，不从 JSON groups 列表读取。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id

    def _orm_to_favorite(self, row) -> Favorite:
        return Favorite(
            id=row.id,
            name=row.name or "",
            question=row.question or "",
            sql=row.sql or "",
            group=row.group_name if row.group_name else "默认",
            created_at=row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "",
            insight=row.insight or "",
            followup_questions=row.followup_questions if row.followup_questions else [],
            analysis_type=row.analysis_type or "",
            published=bool(row.published) if getattr(row, "published", None) is not None else False,
        )

    def list_all(self, group: str = "", published: bool | None = None) -> list[Favorite]:
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        session = get_meta_session()
        try:
            q = session.query(FavModel).filter(
                FavModel.tenant_id == self._tenant_id,
            )
            if group:
                q = q.filter(FavModel.group_name == group)
            if published is not None:
                q = q.filter(FavModel.published.is_(published))
            q = q.order_by(FavModel.created_at.desc())
            return [self._orm_to_favorite(r) for r in q.all()]
        finally:
            session.close()

    def list_groups(self) -> list[str]:
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        session = get_meta_session()
        try:
            rows = session.query(FavModel.group_name).filter(
                FavModel.tenant_id == self._tenant_id,
            ).distinct().all()
            groups = [r[0] for r in rows if r[0]]
            if "默认" not in groups:
                groups.insert(0, "默认")
            return groups
        finally:
            session.close()

    def add_group(self, name: str) -> bool:
        """Group existence is implicit via group_name values — always succeeds."""
        name = name.strip()
        if not name:
            return False
        # Groups are derived from favorites.group_name; we don't store them separately
        logger.info(f"⭐ 收藏分组添加: name={name}")
        return True

    def rename_group(self, old_name: str, new_name: str) -> bool:
        if old_name == "默认":
            return False
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        session = get_meta_session()
        try:
            count = session.query(FavModel).filter(
                FavModel.tenant_id == self._tenant_id,
                FavModel.group_name == old_name,
            ).update({FavModel.group_name: new_name})
            session.commit()
            logger.info(f"⭐ 收藏分组重命名: {old_name} -> {new_name}, 移动 {count} 条")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete_group(self, name: str) -> bool:
        if name == "默认":
            return False
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        session = get_meta_session()
        try:
            count = session.query(FavModel).filter(
                FavModel.tenant_id == self._tenant_id,
                FavModel.group_name == name,
            ).update({FavModel.group_name: "默认"})
            session.commit()
            logger.info(f"⭐ 收藏分组删除: name={name}, 移动 {count} 条到默认")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def add(self, name: str, question: str, sql: str,
            group: str = "默认",
            insight: str = "",
            followup_questions: list[str] | None = None,
            analysis_type: str = "",
            published: bool = False) -> Favorite:
        import time as _time
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        group = (group or "默认").strip()
        session = get_meta_session()
        try:
            # Dedup: same question+sql → update insight
            existing = session.query(FavModel).filter(
                FavModel.tenant_id == self._tenant_id,
                FavModel.question == question,
                FavModel.sql == sql,
            ).first()
            if existing:
                if insight and not existing.insight:
                    existing.insight = insight
                    existing.followup_questions = followup_questions or []
                    existing.analysis_type = analysis_type or ""
                    session.commit()
                    logger.debug(f"⭐ 收藏已存在，更新 insight: id={existing.id}, name={name}")
                return self._orm_to_favorite(existing)

            fav_id = uuid.uuid4().hex[:12]
            row = FavModel(
                id=fav_id,
                tenant_id=self._tenant_id,
                name=name,
                question=question,
                sql=sql,
                group_name=group,
                created_at=_time.strftime("%Y-%m-%d %H:%M:%S"),
                insight=insight,
                followup_questions=followup_questions or [],
                analysis_type=analysis_type or "",
                published=bool(published),
            )
            session.add(row)
            session.commit()
            logger.info(f"⭐ 收藏添加: name={name}, id={fav_id}, group={group}")
            return self._orm_to_favorite(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update(self, fav_id: str, **kwargs) -> Favorite | None:
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        # Map dataclass field names to ORM column names
        field_map = {"group": "group_name"}
        session = get_meta_session()
        try:
            row = session.query(FavModel).filter(
                FavModel.id == fav_id,
                FavModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in kwargs.items():
                if v is not None:
                    col = field_map.get(k, k)
                    if hasattr(row, col):
                        setattr(row, col, v)
            session.commit()
            logger.debug(f"⭐ 收藏更新: id={fav_id}, fields={list(kwargs.keys())}")
            return self._orm_to_favorite(row)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get(self, fav_id: str) -> Favorite | None:
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        session = get_meta_session()
        try:
            row = session.query(FavModel).filter(
                FavModel.id == fav_id,
                FavModel.tenant_id == self._tenant_id,
            ).first()
            return self._orm_to_favorite(row) if row else None
        finally:
            session.close()

    def delete(self, fav_id: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        session = get_meta_session()
        try:
            row = session.query(FavModel).filter(
                FavModel.id == fav_id,
                FavModel.tenant_id == self._tenant_id,
            ).first()
            if row:
                session.delete(row)
                session.commit()
                logger.info(f"⭐ 收藏删除: id={fav_id}")
                return True
            return False
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete_by_question(self, question: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.utilities import Favorite as FavModel

        session = get_meta_session()
        try:
            count = session.query(FavModel).filter(
                FavModel.tenant_id == self._tenant_id,
                FavModel.question == question,
            ).delete()
            session.commit()
            if count > 0:
                logger.info(f"⭐ 收藏按问题删除: question={question[:50]}..., 移除 {count} 条")
                return True
            return False
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


# ── 全局单例 ─────────────────────────────────────────────────────────────

_stores: dict[str, FavoritesStore] = {}
_lock = threading.Lock()


def get_favorites_store(tenant_id: str = "default") -> FavoritesStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = FavoritesStore(tenant_id=tenant_id)
        return _stores[tenant_id]
