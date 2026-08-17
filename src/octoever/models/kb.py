"""
知识库模型 —— 分组文件夹 + 知识库（业务文档二级层级）。

唯一合法层级：根目录 → 分组文件夹 / 知识库
- DocFolder：纯业务聚合容器，仅一级、禁止嵌套，不存文档、无配置、无向量规则。
- KnowledgeBase：核心业务容器，唯一可存文档的单元，内嵌独立分块/检索配置。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class DocFolder(Base):
    __tablename__ = "doc_folders"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    folder_id: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)  # None = 根目录
    # 独立分块 / 检索配置（原全局 doc_config 迁移到默认知识库）
    strategy: Mapped[str] = mapped_column(String(32), default="auto")
    search_method: Mapped[str] = mapped_column(String(32), default="vector")
    chunk_size: Mapped[int] = mapped_column(Integer, default=500)
    chunk_overlap: Mapped[int] = mapped_column(Integer, default=50)
    top_k: Mapped[int] = mapped_column(Integer, default=3)
    delimiter: Mapped[str] = mapped_column(String(16), default="")
    parse_method: Mapped[str] = mapped_column(String(32), default="auto", nullable=False)
    parse_model: Mapped[str] = mapped_column(String(32), default="", nullable=False)  # 解析模型（ocr→rapidocr 等），预留
    # 向量模型：空 = 跟随系统默认 settings.embedding_model；显式非默认模型 → 独立后缀 collection
    embed_model: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    # 重排配置（检索运行时实时生效）：开关 / 模型 / 阈值
    rerank_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rerank_model: Mapped[str] = mapped_column(String(64), default="", nullable=False)  # 空 = 用默认已部署模型
    rerank_threshold: Mapped[float] = mapped_column(Float, default=0.7, nullable=False)  # 0~1，重排分低于此丢弃（至少保底 rerank_min）
    rerank_min: Mapped[int] = mapped_column(Integer, default=10, nullable=False)  # 精排返回 Top-K：重排后最终返回分片数（也是阈值过滤的保底数），防空结果
    # 检索相似度 / 混合权重（实时生效，与 rerank 同属检索策略）
    min_score: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)      # 检索相似度阈值 0~1（0 = 不过滤）：仅保留相似度 ≥ 阈值的片段
    hybrid_weight: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)  # 混合检索向量权重 0~1（关键词权重 = 1-此值）
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
