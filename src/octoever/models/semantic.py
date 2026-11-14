"""Semantic layer — terms, metrics, relations, folders."""

import logging
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

logger = logging.getLogger(__name__)


class SemanticTerm(Base):
    __tablename__ = "semantic_terms"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    aliases: Mapped[str] = mapped_column(String(512), default="")
    definition: Mapped[str] = mapped_column(Text, default="")
    sql_fragment: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(256), default="")
    category: Mapped[str] = mapped_column(String(64), default="")
    # 上级术语（层级，语义层 ③）：**可空**，NULL = 顶层。只做术语层级，指标/关联不参与。
    # 🔴 父子链的任何写入都必须过环检测（`store.would_create_cycle`）——
    # 成环不会报错，只会让解析器的父链永不终止（解析器另有 visited 兜底，见 resolver）。
    parent_id: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # 来源（④ 技能包）：本行由哪个包带来。**可空、绝不回填**（R5）——
    # NULL = 手工创建的行。这个区分是卸载的**唯一**安全判据：
    # 卸载只 `DELETE WHERE pack_id = ?`，NULL 的行永不被触碰（D5）。
    # ⚠️ 回填会把手工行标成包行，卸载时被删；所以迁移里只有 ADD COLUMN，没有数据迁移。
    pack_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pack_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SemanticMetric(Base):
    __tablename__ = "semantic_metrics"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    aliases: Mapped[str] = mapped_column(String(512), default="")
    expr: Mapped[str] = mapped_column(Text, default="")
    default_table: Mapped[str] = mapped_column(String(128), default="")
    # ── 口径类型（2026-10-30）：`"table"` = 老的「单表 + 表达式」；`"sql"` = 一整条只读 SELECT
    # （可 JOIN / 子查询 / CTE），存 `sql_text`。🔴 **NULL / 空串一律读成 `"table"`** ——
    # 存量行没有这个值，靠 DEFAULT 回填是假象（create_all 模式补列时不会给旧行填值）。
    source_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sql_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_filter: Mapped[str] = mapped_column(String(256), default="")
    # 时间维度 / 可分组列（A3）：执行器与指标优先只认声明过的，⛔ 不猜列名。
    time_column: Mapped[str] = mapped_column(String(128), default="")
    group_columns: Mapped[list | None] = mapped_column(JSON, default=list)
    format: Mapped[str] = mapped_column(String(32), default="number")
    target: Mapped[str] = mapped_column(String(64), default="")
    category: Mapped[str] = mapped_column(String(64), default="")
    definition: Mapped[str] = mapped_column(Text, default="")     # 指标字典：人工可读定义
    published: Mapped[bool] = mapped_column(Boolean, default=True)  # 指标字典：发布开关（True 才进业务字典）
    visible_roles: Mapped[list | None] = mapped_column(JSON, default=list)  # 指标级 ACL：角色白名单（空=全角色可见）
    # 口径治理（P1a）：台账字段，**⛔ 不进提示词**（resolver.to_prompt 是白名单）。
    # 可空：历史行为 NULL，与「没填负责人」同义。
    owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 来源（④ 技能包）—— 语义同 SemanticTerm.pack_id，见那里的注释。
    pack_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pack_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SemanticRelation(Base):
    __tablename__ = "semantic_relations"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    from_col: Mapped[str] = mapped_column(String(256), default="")
    to_col: Mapped[str] = mapped_column(String(256), default="")
    join_type: Mapped[str] = mapped_column(String(16), default="LEFT JOIN")
    description: Mapped[str] = mapped_column(String(512), default="")
    # 来源（④ 技能包）—— 语义同 SemanticTerm.pack_id，见那里的注释。
    pack_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pack_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SemanticRevision(Base):
    """语义层变更记录（O-7 草稿/审核 + O-8 快照/回滚），**追加式、永不原地改**。

    设计：`docs/semantic-change-review-design.md` §3.1。四件事共用这一张表：
    草稿（`status=pending`）、审核流、版本快照、改前改后审计。

    🔴 **待审改动只活在这张表里**，⛔ 不给正式三表加 `status` 列 —— 那会让每条读路径
    都必须记得过滤，漏一处就是「草稿进了提示词」且零报错（设计稿 §6.6）。
    `resolver` 只读 `store.terms/metrics/relations` ⇒ pending 天然不可见。

    🔴 `payload` 是**目标全量**（不是 diff），`before` 是**提交那一刻正式表的全量值**
    （`create` 为 NULL）。改前改后、并发 CAS（提交后别人先改了 ⇒ 拒绝落地）都靠这两列。
    `delete` 时 `payload={}`，`before` 仍有旧值 ⇒ 回滚/恢复 = 追加 `create`。

    ⚠️ 技能包（`pack_id`）的安装/卸载**不记** revision（设计稿 §4.5）：包是平台发的货，
    不是人在编辑口径；它们已有的准入门是 manifest 校验与 `pack_id` 卸载判据。
    """
    __tablename__ = "semantic_revisions"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_kind: Mapped[str] = mapped_column(String(16), nullable=False)   # term / metric / relation
    entity_id: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)        # create / update / delete
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 同一次导入 / 整批审核共用。⚠️ 只为分组，⛔ 不加唯一约束（一批多条是正常形态）。
    batch_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="ui")          # ui / import / rollback
    note: Mapped[str] = mapped_column(String(256), default="")
    submitted_by: Mapped[str] = mapped_column(String(64), default="")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    reviewed_by: Mapped[str] = mapped_column(String(64), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    review_note: Mapped[str] = mapped_column(String(512), default="")


class SemanticFolder(Base):
    __tablename__ = "semantic_folders"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    folder_type: Mapped[str] = mapped_column(String(16), default="term")  # "term" | "metric"


def ensure_semantic_metric_standard_columns(engine) -> list[str]:
    """给已有 semantic_metrics 表补口径治理列（P1a：`owner` / `version`，幂等）。

    🔴 用户服务器是 **create_all 模式**（没有 `alembic_version`），升级时不跑迁移
    ⇒ 这条 `ensure_*` 是那边**唯一会生效**的加列路径。范式照
    `ensure_semantic_metric_acl_column`，内部复用 `models/utilities.py::_ensure_columns`。

    ⚠️ 只加列、不回填：NULL 就是「没填」，⛔ 不要写默认值或回填脚本。
    """
    from .utilities import _ensure_columns

    return [f"semantic_metrics.{c}" for c in
            _ensure_columns(engine, "semantic_metrics", _METRIC_STANDARD_COLS)]


def ensure_semantic_metric_acl_column(engine) -> list[str]:
    """给已有 semantic_metrics 表补 visible_roles 列（指标级 ACL，幂等，跨 SQLite/MySQL）。

    与 ensure_board_columns 同一模式：create_all 不碰已有表，先自省再 ALTER。
    visible_roles 存角色白名单（JSON 数组），空 = 全角色可见（一旦 published）。
    默认空 = 与指标字典既有行为一致（存量发布指标全员可见，不做多余拦截）。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    inspector = sa_inspect(engine)
    added: list[str] = []
    with engine.connect() as conn:
        existing = {c["name"] for c in inspector.get_columns("semantic_metrics")}
        if "visible_roles" not in existing:
            conn.execute(sa_text("ALTER TABLE semantic_metrics ADD COLUMN visible_roles JSON"))
            added.append("semantic_metrics.visible_roles")
        conn.commit()
    if added:
        logger.info(f"📋 semantic_metrics 表补列: {', '.join(added)}")
    return added


#: 口径治理列（P1a）。**可空、无默认值**：NULL = 没填，⛔ 不要给 DEFAULT ''。
_METRIC_STANDARD_COLS = [("owner", "VARCHAR(64)"), ("version", "VARCHAR(32)")]

#: 口径类型列（SQL 型指标）。**可空、无默认值**：NULL/空串 = 表型（存量行逐字节不变）。
_METRIC_SOURCE_COLS = [("source_kind", "VARCHAR(16)"), ("sql_text", "TEXT")]


def ensure_semantic_metric_source_columns(engine) -> list[str]:
    """给已有 semantic_metrics 表补 `source_kind` / `sql_text`（SQL 型指标，幂等）。

    与 `ensure_semantic_metric_dimension_columns` 同一个挂载点（`models/base.py`）：
    用户服务器是 **create_all 模式**（无 `alembic_version`）⇒ 迁移在那边不跑，
    这条 `ensure_*` 是它**唯一会生效**的加列路径。不补就是「一保存 SQL 型指标就 500」。
    """
    from .utilities import _ensure_columns

    return [f"semantic_metrics.{c}" for c in
            _ensure_columns(engine, "semantic_metrics", _METRIC_SOURCE_COLS)]


#: 时间维度 / 可分组列（A3）。`time_column` 空串 = 没声明（**不是**「默认用某列」）。
#: `group_columns` 存 JSON 数组；NULL/空数组都读成 `[]`，与「没声明」同义。
_METRIC_DIMENSION_COLS = [("time_column", "VARCHAR(128)"), ("group_columns", "JSON")]


def ensure_semantic_metric_dimension_columns(engine) -> list[str]:
    """给已有 semantic_metrics 表补 `time_column` / `group_columns`（A3，幂等）。

    🔴 与 `ensure_semantic_metric_standard_columns` 同一个挂载点（`models/base.py`）：
    用户服务器是 **create_all 模式**（无 `alembic_version`）⇒ 迁移在那边不跑，
    这条 `ensure_*` 是它**唯一会生效**的加列路径。不补就是「一保存指标就 500」。
    """
    from .utilities import _ensure_columns

    return [f"semantic_metrics.{c}" for c in
            _ensure_columns(engine, "semantic_metrics", _METRIC_DIMENSION_COLS)]


#: ④ 技能包的来源列。**可空、无默认值** —— `pack_id IS NULL` 就是「手工行」这个语义本身，
#: 给它一个 DEFAULT '' 会让存量行变成「来源是空串的包行」，卸载判据就废了（R5）。
_PACK_COLS = [("pack_id", "VARCHAR(64)"), ("pack_version", "VARCHAR(16)")]


def ensure_semantic_pack_columns(engine) -> list[str]:
    """给三张语义表补 `pack_id` / `pack_version` 来源列（④ 技能包，幂等，跨 SQLite/MySQL）。

    🔴 **只加列，绝不回填**：历史行的 `pack_id IS NULL` 语义**正确** = 手工创建。
    写一段「数据迁移」去回填，等于把手工行标成包行，卸载时被一并删掉（设计稿 R5）。

    与 `ensure_semantic_metric_acl_column` 同一个挂载点（`models/base.py`），但内部
    **复用** `models/utilities.py::_ensure_columns` —— 本仓已有三份各自复刻的
    「自省 + ALTER」逻辑，不要再复刻第四份。
    """
    from .utilities import _ensure_columns

    added: list[str] = []
    for table in ("semantic_terms", "semantic_metrics", "semantic_relations"):
        added += [f"{table}.{c}" for c in _ensure_columns(engine, table, _PACK_COLS)]
    return added


#: 术语层级列（语义层 ③）。**只加列、不回填**：存量行 NULL = 顶层，语义正确。
_TERM_PARENT_COLS = [("parent_id", "VARCHAR(8)")]


def ensure_semantic_term_parent_column(engine) -> list[str]:
    """给 `semantic_terms` 补 `parent_id`（术语层级，幂等，跨 SQLite/MySQL）。

    `create_all` 只建缺失的表、**从不给已有表加列** ⇒ 「重启新代码但没跑迁移」时，
    这条腿是唯一的补列路径。缺列的失败形态是语义库整页 500（`GET /semantic` 一读术语就炸）。

    与 `ensure_semantic_pack_columns` 同一个挂载点（`models/base.py`），并复用
    `models/utilities.py::_ensure_columns` —— 别再复刻第四份「自省 + ALTER」。
    """
    from .utilities import _ensure_columns

    return [f"semantic_terms.{c}"
            for c in _ensure_columns(engine, "semantic_terms", _TERM_PARENT_COLS)]


def ensure_semantic_revisions_table(engine) -> bool:
    """缺 `semantic_revisions` 表时按其模型建表（幂等，跨 SQLite/MySQL）。

    防的是「重启新代码但迁移没 upgrade」。这张表是语义层**草稿 / 审核 / 快照**的唯一载体
    （`status=pending` 的改动只活在它里面，正式三表刻意没有 `status` 列）。

    🔴 缺表的失败形态是**语义库整页 500**，而且报错指不到这里：`GET /semantic` 会顺带
    查 `revisions.pending_count()`，那句 `.count()` **没有兜底**（计数是审核面的判据，
    吞掉就变成「看起来没有待审」）⇒ `Table ... doesn't exist` 直接把语义库首屏打死。
    界面上看起来是「语义库坏了」，不是「少一张表」。
    live DB 已 `alembic upgrade` 时是 no-op。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "semantic_revisions" in inspector.get_table_names():
        return False
    SemanticRevision.__table__.create(engine)  # type: ignore[attr-defined]
    logger.info("🕓 semantic_revisions 表已创建（幂等兜底：语义草稿/审核/快照）")
    return True


#: 指标字典两列（`d6e7f8a9b0c1`）。`definition` 走**可空**（与迁移一致）：
#: 迁移那条腿写的就是 `nullable=True`，而 MySQL 的 TEXT 在老 8.0 补丁级上不能带普通 DEFAULT
#: ⇒ 这里加 `NOT NULL DEFAULT ''` 会在部分版本上直接 ALTER 失败。NULL 与 '' 在读侧等价：
#: `store.py` 装载时 `definition=r.definition or ""` 已归一。
#: 🔴 `published` **必须 DEFAULT 1**：补列前存量指标对业务字典是可见的，补成 0 等于
#: 一次没人要求的全量下架。
_METRIC_DICT_COLS = [("definition", "TEXT"),
                     ("published", "BOOLEAN NOT NULL DEFAULT 1")]


def ensure_semantic_metric_dict_columns(engine) -> list[str]:
    """给已有 `semantic_metrics` 表补指标字典两列（`definition` / `published`，幂等）。

    🔴 与 `ensure_semantic_metric_standard_columns` 同一个挂载点、同一个理由：
    用户服务器是 create_all 模式，迁移在那边不跑，这条是**唯一会生效**的加列路径。
    缺列的形态同样是**语义库整页 500**（映射列必定进 SELECT ⇒ 1054 Unknown column）——
    而 1054 的文案里只有列名，没有任何线索指向「升级没跑完」。
    """
    from .utilities import _ensure_columns

    return [f"semantic_metrics.{c}" for c in
            _ensure_columns(engine, "semantic_metrics", _METRIC_DICT_COLS)]


# ── 互斥约束（语义层 ②）───────────────────────────────────────────────────

class SemanticExclusion(Base):
    """两条业务术语互斥：同一对象不能同时属于两者（如「流入」与「流出」）。

    🔴 **成对只存一行**：写入时按 id 字典序把小的放 `a_term_id`、大的放 `b_term_id`。
    若允许 (a,b) 与 (b,a) 并存，同一约束会在提示词里说两遍，而删掉其中一条之后
    另一条还在 ⇒ 用户看到的是「删了没反应」。
    `reason` 会**逐字进提示词**，所以读侧要像 `sql_fragment` 一样过列级权限那道扫。
    """

    __tablename__ = "semantic_exclusions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "a_term_id", "b_term_id",
                         name="uq_semantic_exclusions_pair"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    a_term_id: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    b_term_id: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(256), default="")
    # 来源（④ 技能包）—— 语义同 `SemanticTerm.pack_id`：NULL = 手工创建，卸载永不触碰。
    pack_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pack_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


def ensure_semantic_exclusions_table(engine) -> bool:
    """缺 `semantic_exclusions` 表时按其模型建表（幂等，跨 SQLite/MySQL）。互斥约束 ②。

    🔴 缺表的失败形态与 `semantic_revisions` 同档：**语义库整页 500**。`GET /semantic`
    会把互斥列表一起下发（前端要在条目卡片上标「互斥」），那句查询没有兜底 ⇒
    `Table ... doesn't exist` 直接把语义库首屏打死，而报错指不到「升级没跑完」。

    ⚠️ 也不许把「读互斥」写成 fail-quiet 来绕：互斥**看不见**与「这两条本来就不互斥」
    逐字相同，而前者会让模型在提示词里拿不到约束、静默按老样子答。
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    if "semantic_exclusions" in inspector.get_table_names():
        return False
    SemanticExclusion.__table__.create(engine)  # type: ignore[attr-defined]
    logger.info("⛔ semantic_exclusions 表已创建（幂等兜底：术语互斥约束）")
    return True
