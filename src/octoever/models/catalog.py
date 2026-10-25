"""资产台账（批 1）—— 数据地图从「只读派生」升级为「登记台账 + 实时内省叠加」。

🔴 与 `admin/datasource_catalog.py` 的分工，别混：

- **本表 = 台账**：谁负责、干什么用、什么状态。**人工维护**，一次登记长期有效。
- **内省 = 结构**：表/列/类型的实时形状。每次打开都重新查，⛔ 不落库。

为什么必须落库（而不是塞 `Tenant.config` JSON）：资产大屏要按资产聚合调用量/质量/成本，
JSON 做不到；而且表的生命周期（新增/消失）本来就是无界历史。

📐 设计稿：`docs/archive/platform-capability-batch1-design.md` §1。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class DataAsset(Base):
    __tablename__ = "data_assets"
    # ⚠️ 索引**全部**写在这里（列上不加 `index=True`）—— 迁移那边逐条照抄这一份，
    #    两条腿（create_all / alembic）的索引集合必须同构。
    #    唯一索引是**正确性锚**：内省并发两次也不该落两行（先查后写的竞态由数据库兜住）。
    __table_args__ = (
        Index("ux_data_assets_identity",
              "tenant_id", "datasource_id", "db_name", "table_name", unique=True),
        Index("ix_data_assets_tenant_ds", "tenant_id", "datasource_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # 空串 = 空间生成库（generated_data）；非空 = `datasources` 里的数据源 id
    datasource_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    db_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    table_name: Mapped[str] = mapped_column(String(255), nullable=False)

    asset_type: Mapped[str] = mapped_column(String(16), default="table")   # table / view / generated

    # ── 内省侧（自动维护）────────────────────────────────────────────
    # 显示名：建行时取表注释，没注释回落表名；**只在原值为空时**才被内省更新
    display_name: Mapped[str] = mapped_column(String(255), default="")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    # ── 人工侧（内省**绝不覆盖**）────────────────────────────────────
    description: Mapped[str] = mapped_column(Text, default="")
    owner: Mapped[str] = mapped_column(String(128), default="")
    tags: Mapped[str] = mapped_column(String(255), default="")             # 逗号分隔

    # active / deprecated / missing
    #   missing = 内省时没再见到（**只标不删**，删除要人确认）
    #   deprecated = 人工标记的下线/废弃（内省不会把它改回来）
    status: Mapped[str] = mapped_column(String(16), default="active")

    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class DataLineageEdge(Base):
    """任务级血缘边：**作业自己声明的事实**，不是从 SQL 猜出来的。

    📐 设计稿：`docs/archive/platform-capability-batch1-design.md` §2。

    三条红线（改动前先读）：
    1. 🔴 **只在真正写出成功后记边** —— 请求失败/被拦截/目标表没建成都不许留边。
    2. 🔴 **边不做物理删除**：上游消失时标 `stale`，历史链路本身就是要保留的信息。
    3. 🔴 **v1 不做 SQL 解析**（误报率高，一旦污染图就没人敢用）。

    `from_ref` / `to_ref` 用 `kind:identifier` 字符串（`crawl:` / `asset:` / `file:`），
    ⛔ 不用多态外键：上游可能是爬虫源/文件/另一张表，三个可空列 + 三个索引只会让查询更难写。
    """

    __tablename__ = "data_lineage_edges"
    # ⚠️ 与 `DataAsset` 同一纪律：索引全写在这里，迁移逐条照抄。
    #    唯一键让"同名任务重复跑"只更新时间，不新增边。
    #
    # 🔴 **唯一键建在 `ref_key` 上，不是那五列本身**（2026-10-25 修）：
    #    直接对 `tenant_id + edge_kind + from_ref(512) + to_ref(512) + task_id`
    #    建唯一索引，在 MySQL/utf8mb4 下是 **4736 字节**，超过 InnoDB 3072 上限
    #    ⇒ `ERROR 1071`，索引根本建不出来（SQLite 不报错，所以测试全绿、线上缺失）。
    #    `ref_key` = 那五列的 sha256（见 `admin/lineage.py::lineage_ref_key`），
    #    64 字符定长，语义不变。
    __table_args__ = (
        Index("ux_data_lineage_identity", "tenant_id", "ref_key", unique=True),
        Index("ix_data_lineage_from", "tenant_id", "from_ref"),
        Index("ix_data_lineage_to", "tenant_id", "to_ref"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)

    #: 上游/下游标识，见模块 docstring
    from_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    to_ref: Mapped[str] = mapped_column(String(512), nullable=False)

    #: 身份哈希 = sha256(tenant_id | edge_kind | from_ref | to_ref | task_id)。
    #: 🔴 唯一键落在它上面（原因见 `__table_args__` 的注释）。
    ref_key: Mapped[str] = mapped_column(String(64), nullable=False, default="")

    #: crawl_landing / extraction / manual
    edge_kind: Mapped[str] = mapped_column(String(32), nullable=False)

    #: 产生这条边的作业（可空：手动登记没有任务）
    task_id: Mapped[str] = mapped_column(String(64), default="")
    run_id: Mapped[str] = mapped_column(String(64), default="")

    #: JSON 字符串，可空；v1 只留位，⛔ 不解析
    column_map: Mapped[str] = mapped_column(Text, default="")

    #: active / stale —— stale = 上游已消失，边保留
    status: Mapped[str] = mapped_column(String(16), default="active")

    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
