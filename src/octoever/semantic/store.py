"""
语义层配置存储 —— JSON 文件持久化，线程安全。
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
class Term:
    """业务术语：如"高价值客户"、"大促期间"、"活跃用户"。"""
    id: str
    name: str                # 术语名
    aliases: str = ""        # 别名，逗号分隔
    definition: str = ""     # 一句话定义
    sql_fragment: str = ""   # 对应的 SQL 片段
    tags: str = ""           # 标签，逗号分隔
    category: str = ""       # 分组/文件夹
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Term":
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})


@dataclass
class Metric:
    """业务指标：如"毛利率"、"销售额"、"客单价"。"""
    id: str
    name: str                # 指标名
    aliases: str = ""        # 别名
    expr: str = ""           # SQL 表达式
    default_table: str = ""  # 默认关联表
    default_filter: str = "" # 默认过滤条件
    format: str = ""         # number / percentage / currency
    target: str = ""         # 目标值
    category: str = ""       # 分组/文件夹
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Metric":
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})


@dataclass
class Relation:
    """表关联关系。"""
    id: str
    from_col: str = ""       # 来源列，如 orders.user_id
    to_col: str = ""         # 目标列，如 users.id
    join_type: str = "LEFT JOIN"  # LEFT JOIN / INNER JOIN
    description: str = ""    # 说明
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Relation":
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})


class SemanticStore:
    """线程安全的语义层存储。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "semantic.json"
        self._lock = threading.Lock()
        self.terms: list[Term] = []
        self.metrics: list[Metric] = []
        self.relations: list[Relation] = []
        self.term_folders: list[str] = []
        self.metric_folders: list[str] = []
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
                    self.terms = [Term.from_dict(t) for t in raw.get("terms", [])]
                    self.metrics = [Metric.from_dict(m) for m in raw.get("metrics", [])]
                    self.relations = [Relation.from_dict(r) for r in raw.get("relations", [])]
                    self.term_folders = raw.get("term_folders", [])
                    self.metric_folders = raw.get("metric_folders", [])
                    logger.debug(f"📖 语义层配置加载: {len(self.terms)} 术语, {len(self.metrics)} 指标, "
                                 f"{len(self.relations)} 关联, path={self._path}")
                except (json.JSONDecodeError, KeyError) as e:
                    logger.warning(f"⚠️ 语义层配置文件解析失败: {self._path}, error={e}")
            self._loaded = True

    def _save(self) -> None:
        data = {
            "terms": [t.to_dict() for t in self.terms],
            "metrics": [m.to_dict() for m in self.metrics],
            "relations": [r.to_dict() for r in self.relations],
            "term_folders": self.term_folders,
            "metric_folders": self.metric_folders,
        }
        from ..utils.atomic_write import atomic_write_json
        try:
            atomic_write_json(self._path, data)
            logger.debug(f"💾 语义层配置保存: {len(self.terms)} 术语, {len(self.metrics)} 指标, "
                         f"{len(self.relations)} 关联")
        except Exception as e:
            logger.error(f"❌ 语义层配置保存失败: {self._path}, error={e}")
            raise

    def add_folder(self, folder_type: str, name: str) -> bool:
        """添加分组文件夹（追加到末尾，保持顺序）。"""
        self._ensure_loaded()
        name = name.strip()
        if not name:
            return False
        with self._lock:
            target = self.term_folders if folder_type == 'term' else self.metric_folders
            if name not in target:
                target.append(name)  # 追加到末尾
                self._save()
                logger.info(f"📁 语义层文件夹添加: type={folder_type}, name={name}")
            return True

    def delete_folder(self, folder_type: str, name: str) -> bool:
        """删除分组文件夹。"""
        self._ensure_loaded()
        with self._lock:
            target = self.term_folders if folder_type == 'term' else self.metric_folders
            if name in target:
                target.remove(name)
                # 该分组下的条目移到空分组
                items = self.terms if folder_type == 'term' else self.metrics
                moved = 0
                for item in items:
                    if item.category == name:
                        item.category = ''
                        moved += 1
                self._save()
                logger.info(f"📁 语义层文件夹删除: type={folder_type}, name={name}, 移动 {moved} 条目")
                return True
            logger.debug(f"📁 语义层文件夹不存在，无法删除: type={folder_type}, name={name}")
            return False

    # ---- Terms ----

    def add_term(self, name: str, **kwargs) -> Term:
        self._ensure_loaded()
        with self._lock:
            # 去重：同名已存在则跳过
            for existing in self.terms:
                if existing.name == name:
                    logger.debug(f"📖 术语已存在，跳过: name={name}")
                    return existing
            t = Term(id=uuid.uuid4().hex[:8], name=name, created_at=time.strftime("%Y-%m-%d %H:%M:%S"), **kwargs)
            self.terms.append(t)
            self._save()
            logger.info(f"📖 术语添加: name={name}, id={t.id}")
            return t

    def update_term(self, tid: str, **kwargs) -> Term | None:
        self._ensure_loaded()
        with self._lock:
            for t in self.terms:
                if t.id == tid:
                    for k, v in kwargs.items():
                        if hasattr(t, k) and v is not None:
                            setattr(t, k, v)
                    self._save()
                    logger.info(f"📖 术语更新: id={tid}, fields={list(kwargs.keys())}")
                    return t
            logger.debug(f"📖 术语不存在，无法更新: id={tid}")
            return None

    def delete_term(self, tid: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            before = len(self.terms)
            self.terms = [t for t in self.terms if t.id != tid]
            if len(self.terms) < before:
                self._save()
                logger.info(f"📖 术语删除: id={tid}")
                return True
            logger.debug(f"📖 术语不存在，无法删除: id={tid}")
            return False

    # ---- Metrics ----

    def add_metric(self, name: str, **kwargs) -> Metric:
        self._ensure_loaded()
        with self._lock:
            for existing in self.metrics:
                if existing.name == name:
                    logger.debug(f"📏 指标已存在，跳过: name={name}")
                    return existing
            m = Metric(id=uuid.uuid4().hex[:8], name=name, created_at=time.strftime("%Y-%m-%d %H:%M:%S"), **kwargs)
            self.metrics.append(m)
            self._save()
            logger.info(f"📏 指标添加: name={name}, id={m.id}")
            return m

    def update_metric(self, mid: str, **kwargs) -> Metric | None:
        self._ensure_loaded()
        with self._lock:
            for m in self.metrics:
                if m.id == mid:
                    for k, v in kwargs.items():
                        if hasattr(m, k) and v is not None:
                            setattr(m, k, v)
                    self._save()
                    logger.info(f"📏 指标更新: id={mid}, fields={list(kwargs.keys())}")
                    return m
            logger.debug(f"📏 指标不存在，无法更新: id={mid}")
            return None

    def delete_metric(self, mid: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            before = len(self.metrics)
            self.metrics = [m for m in self.metrics if m.id != mid]
            if len(self.metrics) < before:
                self._save()
                logger.info(f"📏 指标删除: id={mid}")
                return True
            logger.debug(f"📏 指标不存在，无法删除: id={mid}")
            return False

    # ---- Relations ----

    def add_relation(self, from_col: str = "", to_col: str = "", **kwargs) -> Relation:
        self._ensure_loaded()
        with self._lock:
            r = Relation(id=uuid.uuid4().hex[:8], from_col=from_col, to_col=to_col,
                         created_at=time.strftime("%Y-%m-%d %H:%M:%S"), **kwargs)
            self.relations.append(r)
            self._save()
            logger.info(f"🔗 关联添加: {from_col} -> {to_col}, id={r.id}")
            return r

    def update_relation(self, rid: str, **kwargs) -> Relation | None:
        self._ensure_loaded()
        with self._lock:
            for r in self.relations:
                if r.id == rid:
                    for k, v in kwargs.items():
                        if hasattr(r, k) and v is not None:
                            setattr(r, k, v)
                    self._save()
                    logger.info(f"🔗 关联更新: id={rid}, fields={list(kwargs.keys())}")
                    return r
            logger.debug(f"🔗 关联不存在，无法更新: id={rid}")
            return None

    def delete_relation(self, rid: str) -> bool:
        self._ensure_loaded()
        with self._lock:
            before = len(self.relations)
            self.relations = [r for r in self.relations if r.id != rid]
            if len(self.relations) < before:
                self._save()
                logger.info(f"🔗 关联删除: id={rid}")
                return True
            logger.debug(f"🔗 关联不存在，无法删除: id={rid}")
            return False


# 全局单例
_stores: dict[str, SemanticStore] = {}
_lock = threading.Lock()


def get_semantic_store(tenant_id: str = "default") -> SemanticStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = SemanticStore(tenant_id=tenant_id)
        return _stores[tenant_id]
