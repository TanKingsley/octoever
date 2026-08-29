"""Crawl models — 爬虫历史快照（P2-① 快照版本）。

crawl_sources 本体沿用 Tenant.config JSON（定长配置，避免建表），但**版本快照是
append-only 无界历史**，塞 config 会无限膨胀 → 独立建表。每次 crawl 落库记录一条
不可变快照（本次实际写入的行），支持版本列表 / 快照查看 / 超管恢复（回溯到可问）。
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class CrawlVersion(Base):
    __tablename__ = "crawl_versions"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(32), index=True)
    source_name: Mapped[str] = mapped_column(String(128), default="")  # 冗余源名，删源后仍可读
    target_table: Mapped[str] = mapped_column(String(128), default="")
    datasource_id: Mapped[str] = mapped_column(String(64), default="")  # 空 = 空间默认库
    task_id: Mapped[str] = mapped_column(String(32), default="")
    snapshot_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[list] = mapped_column(JSON, default=list)  # 本次写入的行（flattened row_data）
