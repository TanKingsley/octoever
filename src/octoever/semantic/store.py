"""
语义层配置存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import datetime
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)


#: 口径治理列（P1a）：写入时空串归一为 NULL —— 「没填」只有一种表示。
_EMPTY_AS_NULL = ("owner", "version")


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
    # 来源（④ 技能包）：空串 = 手工创建的行。卸载只按 pack_id 匹配，空串行永不被删。
    pack_id: str = ""
    pack_version: str = ""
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
    # 口径类型：`"table"` = 单表 + 表达式（默认，存量行都是这个）；`"sql"` = 一整条只读 SELECT
    # （可 JOIN / 子查询 / CTE，存 `sql_text`，时间窗口用 `{{start}}` / `{{end}}` 占位符）。
    # 🔴 NULL / 空串一律读成 `"table"` —— ALTER 补列时不会给旧行填值（见 `models/semantic.py`）。
    source_kind: str = "table"
    sql_text: str = ""
    # 时间维度声明（A3）：执行器的 `time_range` **只认这一列**。空 = 没声明 ⇒
    # 带时间的问句一律回落自由 SQL（⛔ 别猜列名：猜错是静默算错）。
    time_column: str = ""
    # 可分组列白名单（A3）：**列名逐字**，且必须是 default_table 的列（由执行器校验）。
    # 指标优先只在问题里出现某个列名、且有「按/各/分组」意图时才用它做 GROUP BY。
    group_columns: list[str] = field(default_factory=list)
    format: str = ""         # number / percentage / currency
    target: str = ""         # 目标值
    category: str = ""       # 分组/文件夹
    definition: str = ""     # 指标字典：人工可读定义
    published: bool = True   # 指标字典：发布开关（True 才进业务字典）
    visible_roles: list[str] = field(default_factory=list)  # 指标级 ACL：角色白名单（空=全角色可见）
    # 口径治理（P1a）：台账字段，⛔ 不进提示词（resolver.to_prompt 是白名单）。
    owner: str = ""          # 责任人 / 责任部门（自由文本）
    version: str = ""        # 口径版本，如 v1.2
    # 来源（④ 技能包）—— 语义同 Term.pack_id。
    pack_id: str = ""
    pack_version: str = ""
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Metric":
        # published 缺省保持 True（历史 JSON/导入数据视为已发布），其余缺省空串
        # ⚠️ 列表型字段必须一起列进 `[]` 分支：否则缺键时会拿到空串，
        # 后续 `for c in metric.group_columns` 会逐字符遍历（"district" → d/i/s…）。
        m = cls(**{k: d.get(k, True if k == "published"
                            else ([] if k in ("visible_roles", "group_columns") else ""))
                   for k in cls.__dataclass_fields__.keys()})
        # 存量 JSON / 旧导入没有这两个键（或显式给了 None）⇒ 一律读成"表型"。
        m.source_kind = (str(m.source_kind or "")).strip().lower() or "table"
        m.sql_text = m.sql_text or ""
        return m

    def visible_to(self, role: str) -> bool:
        """指标级 ACL：发布 + 角色白名单 双层过滤。

        规则：
        - 管理侧（admin/super_admin）永远可见
        - visible_roles 非空且角色不在其中 → 不可见（角色白名单拦截）
        - 未发布（草稿）→ 仅数据团队（editor+，level>=40）可见
        - 其余（已发布）→ 全员可见
        """
        from ..utils.permissions import get_role_level
        if role in ("super_admin", "admin") or get_role_level(role) >= 100:
            return True
        if self.visible_roles and role not in self.visible_roles:
            return False
        if not self.published:
            return get_role_level(role) >= 40
        return True


@dataclass
class Relation:
    """表关联关系。"""
    id: str
    from_col: str = ""       # 来源列，如 orders.user_id
    to_col: str = ""         # 目标列，如 users.id
    join_type: str = "LEFT JOIN"  # LEFT JOIN / INNER JOIN
    description: str = ""    # 说明
    # 来源（④ 技能包）—— 语义同 Term.pack_id。
    pack_id: str = ""
    pack_version: str = ""
    created_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Relation":
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})



class SemanticStore:
    """语义层存储（MySQL octoever_meta）。

    4 张表：semantic_terms / semantic_metrics / semantic_relations / semantic_folders。
    """

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._lock = threading.Lock()
        self.terms: list[Term] = []
        self.metrics: list[Metric] = []
        self.relations: list[Relation] = []
        self.term_folders: list[str] = []
        self.metric_folders: list[str] = []
        self._loaded = False

    @property
    def tenant_id(self) -> str:
        """本 store 绑定的空间。语义层变更记录（`semantic/revisions.py`）要拿它落库。"""
        return self._tenant_id

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._load()
            self._loaded = True

    def ensure_loaded(self) -> None:
        """公开的懒加载入口：读 terms/metrics/relations 前调用，确保数据已从库中加载。

        此前只有增删改会触发加载——若进程启动后无人做过增删改，resolver 直接读
        空列表，语义上下文永远不会注入 prompt（语义层形同虚设）。
        """
        self._ensure_loaded()

    def _load(self) -> None:
        from ..models.base import get_meta_session
        from ..models.semantic import (
            SemanticTerm as STModel,
            SemanticMetric as SMModel,
            SemanticRelation as SRModel,
            SemanticFolder as SFModel,
        )

        session = get_meta_session()
        try:
            # Load terms
            term_rows = session.query(STModel).filter(
                STModel.tenant_id == self._tenant_id,
            ).all()
            self.terms = [Term(
                id=r.id, name=r.name or "", aliases=r.aliases or "",
                definition=r.definition or "", sql_fragment=r.sql_fragment or "",
                tags=r.tags or "", category=r.category or "",
                pack_id=r.pack_id or "", pack_version=r.pack_version or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in term_rows]

            # Load metrics
            metric_rows = session.query(SMModel).filter(
                SMModel.tenant_id == self._tenant_id,
            ).all()
            self.metrics = [Metric(
                id=r.id, name=r.name or "", aliases=r.aliases or "",
                expr=r.expr or "", default_table=r.default_table or "",
                default_filter=r.default_filter or "", format=r.format or "",
                # 口径类型：NULL（ALTER 补列后的存量行）/ 空串一律读成 `"table"`。
                source_kind=(r.source_kind or "table"), sql_text=r.sql_text or "",
                time_column=r.time_column or "",
                group_columns=list(r.group_columns) if getattr(r, "group_columns", None) else [],
                target=r.target or "", category=r.category or "",
                definition=r.definition or "",
                published=bool(r.published) if r.published is not None else True,
                visible_roles=list(r.visible_roles) if getattr(r, "visible_roles", None) else [],
                owner=r.owner or "", version=r.version or "",
                pack_id=r.pack_id or "", pack_version=r.pack_version or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in metric_rows]

            # Load relations
            rel_rows = session.query(SRModel).filter(
                SRModel.tenant_id == self._tenant_id,
            ).all()
            self.relations = [Relation(
                id=r.id, from_col=r.from_col or "", to_col=r.to_col or "",
                join_type=r.join_type or "LEFT JOIN", description=r.description or "",
                pack_id=r.pack_id or "", pack_version=r.pack_version or "",
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
            ) for r in rel_rows]

            # Load folders
            folder_rows = session.query(SFModel).filter(
                SFModel.tenant_id == self._tenant_id,
            ).order_by(SFModel.id).all()
            self.term_folders = [r.name for r in folder_rows if r.folder_type == "term"]
            self.metric_folders = [r.name for r in folder_rows if r.folder_type == "metric"]

            logger.debug(f"📖 语义层配置加载(MySQL): {len(self.terms)} 术语, {len(self.metrics)} 指标, "
                         f"{len(self.relations)} 关联")
        finally:
            session.close()

    # ---- Folders ----

    def add_folder(self, folder_type: str, name: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticFolder as SFModel

        self._ensure_loaded()
        name = name.strip()
        if not name:
            return False

        with self._lock:
            target = self.term_folders if folder_type == 'term' else self.metric_folders
            if name in target:
                return True

            session = get_meta_session()
            try:
                row = SFModel(tenant_id=self._tenant_id, name=name, folder_type=folder_type)
                session.add(row)
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            target.append(name)
            logger.info(f"📁 语义层文件夹添加(MySQL): type={folder_type}, name={name}")
            return True

    def delete_folder(self, folder_type: str, name: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.semantic import (
            SemanticFolder as SFModel,
            SemanticTerm as STModel,
            SemanticMetric as SMModel,
        )

        self._ensure_loaded()
        with self._lock:
            target = self.term_folders if folder_type == 'term' else self.metric_folders
            if name not in target:
                logger.debug(f"📁 语义层文件夹不存在，无法删除: type={folder_type}, name={name}")
                return False

            session = get_meta_session()
            try:
                # Delete folder row
                session.query(SFModel).filter(
                    SFModel.tenant_id == self._tenant_id,
                    SFModel.folder_type == folder_type,
                    SFModel.name == name,
                ).delete()

                # Move items to empty category
                moved = 0
                if folder_type == 'term':
                    session.query(STModel).filter(
                        STModel.tenant_id == self._tenant_id,
                        STModel.category == name,
                    ).update({"category": ""})
                    for t in self.terms:
                        if t.category == name:
                            t.category = ''
                            moved += 1
                else:
                    session.query(SMModel).filter(
                        SMModel.tenant_id == self._tenant_id,
                        SMModel.category == name,
                    ).update({"category": ""})
                    for m in self.metrics:
                        if m.category == name:
                            m.category = ''
                            moved += 1

                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            target.remove(name)
            logger.info(f"📁 语义层文件夹删除(MySQL): type={folder_type}, name={name}, 移动 {moved} 条目")
            return True

    # ---- Terms ----

    def add_term(self, name: str, **kwargs) -> Term:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticTerm as STModel

        self._ensure_loaded()
        with self._lock:
            for existing in self.terms:
                if existing.name == name:
                    logger.debug(f"📖 术语已存在，跳过: name={name}")
                    return existing

            tid = uuid.uuid4().hex[:8]
            now = datetime.now()
            now_str = now.strftime("%Y-%m-%d %H:%M:%S")

            session = get_meta_session()
            try:
                row = STModel(
                    id=tid, tenant_id=self._tenant_id, name=name,
                    aliases=kwargs.get("aliases", ""),
                    definition=kwargs.get("definition", ""),
                    sql_fragment=kwargs.get("sql_fragment", ""),
                    tags=kwargs.get("tags", ""),
                    category=kwargs.get("category", ""),
                    # 来源列只由 installer 传入；用户可写的 schema 里没有这两个键
                    # （见 api/schemas.py），否则用户能给自己手工行打标 ⇒ 卸载时被删。
                    pack_id=kwargs.get("pack_id", "") or None,
                    pack_version=kwargs.get("pack_version", "") or None,
                    created_at=now,
                )
                session.add(row)
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            t = Term(id=tid, name=name, created_at=now_str, **kwargs)
            self.terms.append(t)
            logger.info(f"📖 术语添加(MySQL): name={name}, id={t.id}")
            return t

    def update_term(self, tid: str, **kwargs) -> Term | None:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticTerm as STModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(STModel).filter(
                STModel.id == tid,
                STModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in kwargs.items():
                if hasattr(row, k) and v is not None:
                    setattr(row, k, v)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            for t in self.terms:
                if t.id == tid:
                    for k, v in kwargs.items():
                        if hasattr(t, k) and v is not None:
                            setattr(t, k, v)
                    logger.info(f"📖 术语更新(MySQL): id={tid}, fields={list(kwargs.keys())}")
                    return t
        return None

    def delete_term(self, tid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticTerm as STModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(STModel).filter(
                STModel.id == tid,
                STModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            before = len(self.terms)
            self.terms = [t for t in self.terms if t.id != tid]
            if len(self.terms) < before:
                logger.info(f"📖 术语删除(MySQL): id={tid}")
                return True
        return False

    # ---- Metrics ----

    def add_metric(self, name: str, **kwargs) -> Metric:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticMetric as SMModel

        self._ensure_loaded()
        with self._lock:
            for existing in self.metrics:
                if existing.name == name:
                    logger.debug(f"📏 指标已存在，跳过: name={name}")
                    return existing

            mid = uuid.uuid4().hex[:8]
            now = datetime.now()
            now_str = now.strftime("%Y-%m-%d %H:%M:%S")

            session = get_meta_session()
            try:
                row = SMModel(
                    id=mid, tenant_id=self._tenant_id, name=name,
                    aliases=kwargs.get("aliases", ""),
                    expr=kwargs.get("expr", ""),
                    default_table=kwargs.get("default_table", ""),
                    default_filter=kwargs.get("default_filter", ""),
                    # 口径类型：显式写归一后的值（`"table"` / `"sql"`），⛔ 不写 NULL ——
                    # 免得"新行有值、老行 NULL"两种形态在导出/导入里各走一条分支。
                    source_kind=("sql" if (kwargs.get("source_kind") or "").strip().lower() == "sql"
                                 else "table"),
                    sql_text=kwargs.get("sql_text", "") or "",
                    time_column=kwargs.get("time_column", "") or "",
                    group_columns=kwargs.get("group_columns") or [],
                    format=kwargs.get("format", ""),
                    target=kwargs.get("target", ""),
                    category=kwargs.get("category", ""),
                    definition=kwargs.get("definition", ""),
                    published=kwargs.get("published", True),
                    visible_roles=kwargs.get("visible_roles") or [],
                    # 口径治理（P1a）：空串归一成 NULL —— 与历史行同义（没填）
                    owner=kwargs.get("owner") or None,
                    version=kwargs.get("version") or None,
                    # 来源列只由 installer 传入（同 add_term 的注释）
                    pack_id=kwargs.get("pack_id", "") or None,
                    pack_version=kwargs.get("pack_version", "") or None,
                    created_at=now,
                )
                session.add(row)
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            m = Metric(id=mid, name=name, created_at=now_str, **kwargs)
            self.metrics.append(m)
            logger.info(f"📏 指标添加(MySQL): name={name}, id={m.id}")
            return m

    def update_metric(self, mid: str, **kwargs) -> Metric | None:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticMetric as SMModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(SMModel).filter(
                SMModel.id == mid,
                SMModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in kwargs.items():
                if hasattr(row, k) and v is not None:
                    # 口径治理列：空串归一为 NULL（与历史行「没填」同义）
                    setattr(row, k, (v or None) if k in _EMPTY_AS_NULL else v)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            for m in self.metrics:
                if m.id == mid:
                    for k, v in kwargs.items():
                        if hasattr(m, k) and v is not None:
                            setattr(m, k, v or "" if k in _EMPTY_AS_NULL else v)
                    logger.info(f"📏 指标更新(MySQL): id={mid}, fields={list(kwargs.keys())}")
                    return m
        return None

    def delete_metric(self, mid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticMetric as SMModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(SMModel).filter(
                SMModel.id == mid,
                SMModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            before = len(self.metrics)
            self.metrics = [m for m in self.metrics if m.id != mid]
            if len(self.metrics) < before:
                logger.info(f"📏 指标删除(MySQL): id={mid}")
                return True
        return False

    # ---- Relations ----

    def add_relation(self, from_col: str = "", to_col: str = "", **kwargs) -> Relation:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticRelation as SRModel

        self._ensure_loaded()
        with self._lock:
            # 与 add_term / add_metric 同款去重：同一条 (from_col, to_col) 只留一行。
            # 缺这道检查时，重复导入带 relations 的预设包会让关联成倍增长
            # （add_term / add_metric 早已去重，只有这里漏了）。
            for existing in self.relations:
                if existing.from_col == from_col and existing.to_col == to_col:
                    logger.debug(f"🔗 关联已存在，跳过: {from_col} -> {to_col}")
                    return existing

            rid = uuid.uuid4().hex[:8]
            now = datetime.now()
            now_str = now.strftime("%Y-%m-%d %H:%M:%S")

            session = get_meta_session()
            try:
                row = SRModel(
                    id=rid, tenant_id=self._tenant_id, from_col=from_col, to_col=to_col,
                    join_type=kwargs.get("join_type", "LEFT JOIN"),
                    description=kwargs.get("description", ""),
                    # 来源列只由 installer 传入（同 add_term 的注释）
                    pack_id=kwargs.get("pack_id", "") or None,
                    pack_version=kwargs.get("pack_version", "") or None,
                    created_at=now,
                )
                session.add(row)
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            r = Relation(id=rid, from_col=from_col, to_col=to_col, created_at=now_str, **kwargs)
            self.relations.append(r)
            logger.info(f"🔗 关联添加(MySQL): {from_col} -> {to_col}, id={r.id}")
            return r

    def update_relation(self, rid: str, **kwargs) -> Relation | None:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticRelation as SRModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(SRModel).filter(
                SRModel.id == rid,
                SRModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in kwargs.items():
                if hasattr(row, k) and v is not None:
                    setattr(row, k, v)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            for r in self.relations:
                if r.id == rid:
                    for k, v in kwargs.items():
                        if hasattr(r, k) and v is not None:
                            setattr(r, k, v)
                    logger.info(f"🔗 关联更新(MySQL): id={rid}, fields={list(kwargs.keys())}")
                    return r
        return None

    def delete_relation(self, rid: str) -> bool:
        from ..models.base import get_meta_session
        from ..models.semantic import SemanticRelation as SRModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(SRModel).filter(
                SRModel.id == rid,
                SRModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            before = len(self.relations)
            self.relations = [r for r in self.relations if r.id != rid]
            if len(self.relations) < before:
                logger.info(f"🔗 关联删除(MySQL): id={rid}")
                return True
        return False

    # ---- 技能包（④）：按来源批量删除 ----

    def reload(self) -> None:
        """强制从库重读，重建全部内存列表。

        🔴 **批量改库之后必须调用。** 本 store 是「内存缓存 + 写穿透」：`_load()` 只在首次
        加载时读库，之后所有读（`GET /semantic`、`SemanticResolver._build_prompt` 的提示词
        注入）都走内存 list。批量删库而不重读，用户看到的表现是**「点了卸载没反应」** ——
        术语/指标还在列表里、还在往 prompt 里塞，但库里已经没有了。
        单个 `delete_term/metric/relation` 不需要它（那几个方法各自重建了内存 list）。

        持 `self._lock`（与 `_ensure_loaded` 同款）。⚠️ `threading.Lock` **不可重入**，
        所以本方法只能从**未持锁**的路径调用 —— 别在 `_load()`/`_ensure_loaded()` 内部调它。
        """
        with self._lock:
            self._load()
            self._loaded = True

    def delete_by_pack(self, pack_id: str) -> dict[str, int]:
        """删除本租户由 `pack_id` 这个包带来的全部行，返回各段删除条数（④ 技能包卸载）。

        🔴 **`pack_id = ?` 是唯一判据**（设计稿 D5）。绝不能改成「按名字删」「按 category 删」
        —— 手工建的术语与包带来的术语**可以同名同分组**，按名字删会删掉用户自己的数据。
        SQL 里 `NULL = 'x'` 为 NULL 不为真，所以 `pack_id IS NULL` 的历史行（= 手工行）
        **永远不会命中**这条 WHERE，不需要额外的 `IS NOT NULL` 条件。

        🔴 **第一行的空判据守卫生死攸关**：`pack_id=""` 会让 `WHERE pack_id = ''` 命中所有
        「来源是空串」的行（模型里 default 就是空串），任何把它退化成省略 WHERE 条件的重构
        都会**删光本租户的语义层**。这是 D5 的最后一道闸。

        ⚠️ **单进程假设**：本 store 是**进程内**单例，且没有 ① 的 `_features_cache` 那样的
        TTL 兜底。多副本部署时，副本 A 卸载后副本 B 的内存仍陈旧（直到它自己重启）。
        扩副本前需要先给这里补跨进程失效 —— 同 `utils/tenant_features.py:44-52` 登记的那条前置条件。
        """
        empty = {"terms": 0, "metrics": 0, "relations": 0}
        if not pack_id:
            return empty

        from ..models.base import get_meta_session
        from ..models.semantic import (
            SemanticMetric as SMModel,
            SemanticRelation as SRModel,
            SemanticTerm as STModel,
        )

        self._ensure_loaded()          # 锁外先加载（_load 内部会取锁，别嵌套）
        session = get_meta_session()
        try:
            counts: dict[str, int] = {}
            for key, model in (("terms", STModel), ("metrics", SMModel), ("relations", SRModel)):
                counts[key] = session.query(model).filter(
                    model.tenant_id == self._tenant_id,
                    model.pack_id == pack_id,
                ).delete(synchronize_session=False)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        self.reload()                  # 🔴 库删完了，内存必须紧跟，否则「点了卸载没反应」
        if any(counts.values()):
            logger.info(f"🗑️ 技能包卸载(MySQL): pack={pack_id}, {counts}")
        return counts

    def count_by_pack(self, pack_id: str) -> dict[str, int]:
        """统计本租户当前实有的、来自 `pack_id` 的各段行数（列表接口报「实有」用）。"""
        empty = {"terms": 0, "metrics": 0, "relations": 0}
        if not pack_id:
            return empty
        self._ensure_loaded()
        return {
            "terms": sum(1 for t in self.terms if t.pack_id == pack_id),
            "metrics": sum(1 for m in self.metrics if m.pack_id == pack_id),
            "relations": sum(1 for r in self.relations if r.pack_id == pack_id),
        }


# 全局单例
_stores: dict[str, SemanticStore] = {}
_lock = threading.Lock()


def get_semantic_store(tenant_id: str = "default") -> SemanticStore:
    with _lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = SemanticStore(tenant_id=tenant_id)
        return _stores[tenant_id]
