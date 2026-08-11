"""
查询收藏夹存储 —— 保存常用问题+SQL，支持分组。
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

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Favorite":
        fav = cls(**{k: d.get(k, "" if k not in ("group", "followup_questions") else ("默认" if k == "group" else []))
                      for k in cls.__dataclass_fields__.keys()})
        if not isinstance(fav.followup_questions, list):
            fav.followup_questions = []
        if not isinstance(fav.insight, str):
            fav.insight = ""
        if not isinstance(fav.analysis_type, str):
            fav.analysis_type = ""
        return fav


class FavoritesStore:
    """线程安全的收藏夹存储（JSON 文件持久化）。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "favorites.json"
        self._lock = threading.Lock()
        self._items: list[Favorite] = []
        self._groups: list[str] = ["默认"]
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
                    if isinstance(raw, dict):
                        self._items = [Favorite.from_dict(e) for e in raw.get("items", [])]
                        self._groups = raw.get("groups", ["默认"])
                    else:
                        # 兼容旧格式（纯列表）
                        self._items = [Favorite.from_dict(e) for e in raw]
                        self._groups = list(set(f.group for f in self._items))
                        if "默认" not in self._groups:
                            self._groups.insert(0, "默认")
                    logger.debug(f"⭐ 收藏数据加载: {len(self._items)} 条, {len(self._groups)} 分组, path={self._path}")
                except (json.JSONDecodeError, KeyError) as e:
                    logger.warning(f"⚠️ 收藏配置文件解析失败: {self._path}, error={e}")
                    self._items = []
                    self._groups = ["默认"]
            self._loaded = True

    def _save(self) -> None:
        data = {
            "items": [f.to_dict() for f in self._items],
            "groups": self._groups,
        }
        try:
            self._path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error(f"❌ 收藏数据保存失败: {self._path}, error={e}")
            raise

    def list_all(self, group: str = "") -> list[Favorite]:
        self._ensure_loaded()
        with self._lock:
            items = [f for f in self._items if not group or f.group == group]
            return sorted(items, key=lambda f: f.created_at, reverse=True)

    def list_groups(self) -> list[str]:
        self._ensure_loaded()
        with self._lock:
            return list(self._groups)

    def add_group(self, name: str) -> bool:
        self._ensure_loaded()
        name = name.strip()
        if not name or name in self._groups:
            return False
        with self._lock:
            self._groups.append(name)
            self._save()
            logger.info(f"⭐ 收藏分组添加: name={name}")
            return True

    def rename_group(self, old_name: str, new_name: str) -> bool:
        self._ensure_loaded()
        if old_name == "默认" or new_name in self._groups:
            return False
        with self._lock:
            if old_name in self._groups:
                idx = self._groups.index(old_name)
                self._groups[idx] = new_name
                moved = 0
                for f in self._items:
                    if f.group == old_name:
                        f.group = new_name
                        moved += 1
                self._save()
                logger.info(f"⭐ 收藏分组重命名: {old_name} -> {new_name}, 移动 {moved} 条")
                return True
            return False

    def delete_group(self, name: str) -> bool:
        self._ensure_loaded()
        if name == "默认":
            return False
        with self._lock:
            if name in self._groups:
                self._groups.remove(name)
                # 把该分组下的收藏移回"默认"
                moved = 0
                for f in self._items:
                    if f.group == name:
                        f.group = "默认"
                        moved += 1
                self._save()
                logger.info(f"⭐ 收藏分组删除: name={name}, 移动 {moved} 条到默认")
                return True
            return False

    def add(self, name: str, question: str, sql: str,
            group: str = "默认",
            insight: str = "",
            followup_questions: list[str] | None = None,
            analysis_type: str = "") -> Favorite:
        self._ensure_loaded()
        group = (group or "默认").strip()
        with self._lock:
            # 防重复：同 question+sql 已存在则更新 insight 后返回
            for existing in self._items:
                if existing.question == question and existing.sql == sql:
                    if insight and not existing.insight:
                        existing.insight = insight
                        existing.followup_questions = followup_questions or []
                        existing.analysis_type = analysis_type or ""
                        self._save()
                        logger.debug(f"⭐ 收藏已存在，更新 insight: id={existing.id}, name={name}")
                    return existing
            if group not in self._groups:
                self._groups.append(group)
            fav = Favorite(
                id=uuid.uuid4().hex[:12],
                name=name,
                question=question,
                sql=sql,
                group=group,
                created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                insight=insight,
                followup_questions=followup_questions or [],
                analysis_type=analysis_type,
            )
            self._items.append(fav)
            self._save()
            logger.info(f"⭐ 收藏添加: name={name}, id={fav.id}, group={group}")
            return fav

    def update(self, fav_id: str, **kwargs) -> Favorite | None:
        self._ensure_loaded()
        with self._lock:
            for f in self._items:
                if f.id == fav_id:
                    for k, v in kwargs.items():
                        if hasattr(f, k) and v is not None:
                            setattr(f, k, v)
                    self._save()
                    logger.debug(f"⭐ 收藏更新: id={fav_id}, fields={list(kwargs.keys())}")
                    return f
            logger.debug(f"⭐ 收藏不存在，无法更新: id={fav_id}")
            return None

    def delete(self, fav_id: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            before = len(self._items)
            self._items = [f for f in self._items if f.id != fav_id]
            if len(self._items) < before:
                self._save()
                logger.info(f"⭐ 收藏删除: id={fav_id}")
                return True
            logger.debug(f"⭐ 收藏不存在，无法删除: id={fav_id}")
            return False

    def delete_by_question(self, question: str) -> bool:
        """按问题文本删除收藏。"""
        self._ensure_loaded()
        with self._lock:
            before = len(self._items)
            self._items = [f for f in self._items if f.question != question]
            removed = before - len(self._items)
            if removed > 0:
                self._save()
                logger.info(f"⭐ 收藏按问题删除: question={question[:50]}..., 移除 {removed} 条")
                return True
            return False


# 全局单例
_stores: dict[str, FavoritesStore] = {}
_lock = threading.Lock()


def get_favorites_store(tenant_id: str = "default") -> FavoritesStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = FavoritesStore(tenant_id=tenant_id)
        return _stores[tenant_id]
