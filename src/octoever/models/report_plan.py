"""报告计划 `report_plans` —— 定期报告（B1d）。

一行 = 一个"这份模板、这个 cron、这批收件人、由这个人创建"的计划。

## 三条 🔴 与 `report_runs` 不同的地方

1. **`created_by` 是执行身份**，不是"谁点的按钮"。后台任务没有请求作用域，
   回环令牌必须钉在一个**真实用户**上（`auth/jwt_handler.create_task_token`
   空用户名直接 `ValueError`）⇒ 列级/行级/脱敏都按创建者当时的口径跑。
2. **`last_fired_key` 是跨实例的去重标记**（`YYYYMMDDHHMM`）。光靠
   `distributed_lock` 只串行化"重叠 tick"，两个实例相位漂移在同分钟非重叠各 tick
   一次仍会双跑 —— 抽取调度器用 `schedule_history` 补了这个洞，报告没有历史数组，
   于是把"本分钟已触发"直接落成计划表的一列。⛔ 别改用 `data/{tenant}/.last_*`
   那种本机标记文件（多副本各写各的）。
3. **`recipients_json` 里两种东西混放**：空间内**用户名**（走站内通知 + 该用户的邮箱）
   与裸**邮箱串**（只发邮件）。判据只看有没有 `@`。

## 两条腿（同 `report_runs`）

本地元库是 alembic 托管 ⇒ `alembic/versions/f5c7d9e1a3b5_add_report_plans.py`；
服务器是 create_all 模式 ⇒ `models/__init__.py` 带进 `Base.metadata`，
已存在的库再靠 `ensure_report_plans_table()` 兜底。
"""

import logging
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

logger = logging.getLogger(__name__)

_MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class ReportPlan(Base):
    """一行 = 一条定期报告计划。"""

    __tablename__ = "report_plans"
    __table_args__ = (
        Index("ix_report_plans_tenant_enabled", "tenant_id", "enabled"),
        Index("ix_report_plans_tenant_creator", "tenant_id", "created_by"),
        _MYSQL,
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: `REPORTS` 里的模板 id。⚠️ 内置模板本身仍是**代码声明**的（`report/spec.py`），
    #: 这里存的是"用哪一份 + 本条计划对它的结构调整"（见下一列），⛔ 不是整份模板副本。
    report_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 🆕 B2：本条计划的自定义结构（章节 / 标题 / 槽位 label / 是否叙述），JSON 文本。
    #: 空/NULL = 按内置模板原样跑。🔴 形状与校验在 `report/spec.py::apply_override`，
    #: ⛔ 别在这里另写一套解析。存这一列的理由：周报与月报要长得不一样，
    #: 而它们本来就是两条计划 —— 差异放在计划上，才不用回答"改模板要不要动历史"。
    spec_override_json: Mapped[str] = mapped_column(Text, nullable=True)
    #: 🆕 批 3：叙述文风提示词（`prompt_templates.id`，`kind=report_narrative`）。
    #: 空 = 只用代码里的合规红线（①），不套任何文风（②）。
    prompt_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 🆕 **保存时**那一版（版本序列在 `prompt_template_history` 里）。
    #: 🔴 运行时用**当前**版本（编辑立刻生效），两者不一致就在回执/屏上写明漂移。
    prompt_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    #: 5 段 cron（与抽取/爬虫共用 `utils/cron.cron_match`）。空 = 不排程。
    cron: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: `{章节标题.槽位名: 指标id}` 的 JSON 文本。
    #: 🔴 批 7 起存的是**指标 id**（保存计划时解析）：名字会被改、也能被同名顶替，
    #: 而"报告换了数、文档上看不出来"就发生在这一刻（`report/bindings.py`）。
    bindings_json: Mapped[str] = mapped_column(Text, nullable=True)
    #: 🆕 批 7：保存计划时的**口径快照**，`{槽位: {id,name,expr,default_table}}` 的 JSON 文本。
    #: 运行时逐槽位比对 ⇒ 定义被改过就在报告正文第一屏写「口径变更」。
    #: 空/NULL = 这条计划建于本批之前（**没有基线** ⇒ 不报漂移，⛔ 也不写"无漂移"）。
    metric_snapshot_json: Mapped[str] = mapped_column(Text, nullable=True)
    #: 🆕 视觉档（`utils/doc_theme.THEMES`）。`""` = **跟随模板**（⛔ 不是"不加视觉层"：
    #: 模板自己可能声明了 business，计划留空就该继承它）。
    visual: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: 🆕 装帧覆盖（封面 + 页眉页脚页码）。**三态**：`NULL` = 跟随模板；
    #: `True`/`False` = 本条计划显式要/不要。⚠️ 用可空布尔而不是 `""`：
    #: 「跟着模板走」与「明确不要封面」必须分得开，否则模板以后改了封面设置，
    #: 那些"当初没表态"的计划会静默跟着变，而用户以为自己钉死了。
    cover: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    #: `["用户名", "a@b.c"]` 的 JSON 文本。
    recipients_json: Mapped[str] = mapped_column(Text, nullable=True)
    #: 🔴 执行身份：回环令牌只认真实用户。
    created_by: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: 🔴 跨实例同分钟去重（`YYYYMMDDHHMM`）。先写它再执行。
    last_fired_key: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    #: `ok` | `partial` | `failed` | `disabled`
    last_status: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    last_error: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


def ensure_report_plans_table(engine) -> list[str]:
    """缺 `report_plans` 时按模型建表（幂等，跨 SQLite/MySQL）。

    🔴 缺表的失败形态比 `report_runs` 更隐蔽：**计划页永远是空的**，
    用户以为"我没配过"，而实际上是建表腿没跑到 —— 定时报告的整条能力静默消失。
    """
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    created: list[str] = []
    inspector = sa_inspect(engine)
    if ReportPlan.__tablename__ in set(inspector.get_table_names()):
        # 🔴 `create_all` 只建缺失的表，**不会给已有表加列**。少这一段的话，
        # 老库上 `spec_override_json` 永远不存在 ⇒ 每次读计划都 500 / 或（更糟）
        # 被某处的 `except` 吞成"这条计划没有自定义结构"。
        existing = {c["name"] for c in inspector.get_columns(ReportPlan.__tablename__)}
        if "spec_override_json" not in existing:
            with engine.connect() as conn:
                conn.execute(sa_text(
                    "ALTER TABLE report_plans ADD COLUMN spec_override_json TEXT"))
                conn.commit()
            logger.info("📋 report_plans 表补列: spec_override_json")
        # 🆕 批 3：叙述文风提示词钉版（缺列 ⇒ 计划页 500，与上面同一个失败形态）
        # 🆕 视觉档：缺列 ⇒ 老计划上用户选过的风格**凭空消失且不报错**（列表照常出）。
        # 🆕 装帧三态：`NULL` = 跟随模板。⚠️ DDL 里必须**可空且无默认值**——
        # 写成 `NOT NULL DEFAULT 0` 之后，"跟着模板"就永远表达不出来了。
        for col, ddl in (("prompt_id", "VARCHAR(64) NOT NULL DEFAULT ''"),
                         ("prompt_version", "INTEGER NOT NULL DEFAULT 0"),
                         ("visual", "VARCHAR(32) NOT NULL DEFAULT ''"),
                         ("cover", "TINYINT(1) NULL DEFAULT NULL")):
            if col in existing:
                continue
            with engine.connect() as conn:
                conn.execute(sa_text(
                    f"ALTER TABLE report_plans ADD COLUMN {col} {ddl}"))
                conn.commit()
            logger.info(f"📋 report_plans 表补列: {col}")
        # 🆕 批 7：保存计划时的**口径快照**（`{槽位: {id,name,expr,default_table}}`）。
        # 缺列 ⇒ 漂移比对永远拿到空快照 ⇒ **永远报"没漂移"**，
        # 而真实形态是"有人改了指标定义、这份报告每期都在悄悄换尺子"。
        if "metric_snapshot_json" not in existing:
            with engine.connect() as conn:
                conn.execute(sa_text(
                    "ALTER TABLE report_plans ADD COLUMN metric_snapshot_json TEXT"))
                conn.commit()
            logger.info("📋 report_plans 表补列: metric_snapshot_json")
        return created
    ReportPlan.__table__.create(engine)  # type: ignore[attr-defined]
    created.append(ReportPlan.__tablename__)
    return created
