"""报告**自定义模板** `report_templates`（S4）—— 「另存为」的落点。

一行 = 本空间把某个**出厂模板**另存出来的一份结构（`structure_json` 与计划里的
`spec_override` **同形**：`{sections, title_template, format, layout}`）。

## 三条 🔴

1. **出厂模板不在这张表里**。出厂模板是代码常量（`report/spec.py::REPORTS`），
   这张表只存**空间自己的**派生模板 ⇒ 「出厂模板只读」不是一条校验，是**结构上
   没有写入口**（写端点一律先拒内置 id，见 `routes_reports.py`）。
2. **`structure_json` 存的是"相对出厂模板的差量"，⛔ 不是 materialize 之后的整份
   spec**。整份 spec 会把 `requires_modules` / `visual` / `cover` 冻在当时那一版，
   出厂模板日后修了依赖模块清单，自定义模板会安静地继续按旧清单跑。
3. **另存时 `base_id` 只许是出厂模板**。允许"从自定义再另存"会让链式继承无法回答
   「这一份到底继承了什么」，而本仓最怕的正是那种"看着一样、口径悄悄换了"。

## 两条腿（同 `report_runs` / `report_plans`）

本地元库是 alembic 托管 ⇒ `alembic/versions/a9c1e3f5b7d2_add_report_templates.py`；
服务器是 create_all 模式 ⇒ `models/__init__.py` 带进 `Base.metadata`，
已存在的库再靠 `ensure_report_templates_table()` 兜底。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class ReportTemplate(Base):
    """一行 = 本空间的一份自定义报告模板。"""

    __tablename__ = "report_templates"
    __table_args__ = (
        Index("ix_report_templates_tenant", "tenant_id"),
        _MYSQL,
    )

    #: `tpl_<12 位十六进制>`。🔴 前缀是**判据**：解析时"先出厂、后自定义"，
    #: 两者撞 id 的后果是自定义模板**永远取不到**（而且没有任何报错）。
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: 另存自哪个**出厂**模板（材料化时 `apply_override(get_report(base_id), structure)`）。
    base_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    structure_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 🆕 2026-10-31（用户：「支持自建，所有用户」）：可见范围。
    #: `"space"` = 全空间可见可用（管理员建的/提升的）；
    #: `"private"` = 只有 `created_by` 本人看得到、选得到（管理员可看全部并可提升）。
    #: 🔴 **DDL 默认必须是 `'space'`**：这一列出现之前的自定义模板都是全空间在用的，
    #: 默认成 `private` 会把存量模板从普通用户的列表里**静默藏掉**（计划照跑，只是看不见）。
    #: ⚠️ 解析（`resolve_for_tenant`）**不看这一列** —— 计划到点由调度器按 tenant 跑，
    #: 按人过滤会让"某人建的私有模板计划"在下一期找不到模板（见 template_store）。
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default="space")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.now, onupdate=datetime.now)


def ensure_report_templates_table(engine) -> list[str]:
    """缺 `report_templates` 时按模型建表（幂等，跨 SQLite/MySQL）。

    🔴 缺表的失败形态是**"另存"报 500、别的都正常**：出厂模板照用、计划照跑，
    只有自定义模板那几条路坏 —— 而用户在界面上看到的是"保存失败"，
    很容易被当成"这功能还没做好"而不是"库没升级"。
    """
    from sqlalchemy import inspect as sa_inspect

    created: list[str] = []
    inspector = sa_inspect(engine)
    if ReportTemplate.__tablename__ in set(inspector.get_table_names()):
        # 🔴 `create_all` 只建缺失的表，**不会给已有表加列**。这一列的 DDL 默认值
        # 必须是 `'space'`（= 列出现之前的语义），⛔ 不能沿用模型层的"新行默认"。
        existing = {c["name"] for c in inspector.get_columns(ReportTemplate.__tablename__)}
        if "visibility" not in existing:
            from sqlalchemy import text as sa_text

            with engine.connect() as conn:
                conn.execute(sa_text(
                    "ALTER TABLE report_templates "
                    "ADD COLUMN visibility VARCHAR(16) NOT NULL DEFAULT 'space'"))
                conn.commit()
        return created
    ReportTemplate.__table__.create(engine)  # type: ignore[attr-defined]
    created.append(ReportTemplate.__tablename__)
    return created
