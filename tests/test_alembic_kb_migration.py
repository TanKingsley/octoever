"""
alembic 迁移补全测试 —— doc_folders/knowledge_bases 建表 + docs 补列。

两个场景：
- 全新库升级本迁移：两表全建 + docs 补 kb_id/override/text_chars + 索引。
- 存量库（已被运行期 create_all / ALTER 改过）：逐表逐列跳过，不重复建报 1050/1060。

全链路无法在 SQLite 跑（链中有 MySQL 专有 ALTER COLUMN TYPE），故隔离测本迁移：
把临时库 stamp 到 down_revision（b6c7d8e9f1a2）、预建 docs 表后 `upgrade head`，
只应用本迁移 c5d6e7f8a9b0。
"""

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

_DOWN_REV = "b6c7d8e9f1a2"

_KB_COLS = (
    "id", "tenant_id", "name", "description", "folder_id", "strategy",
    "search_method", "chunk_size", "chunk_overlap", "top_k", "delimiter",
    "parse_method", "parse_model", "embed_model", "rerank_enabled",
    "rerank_model", "rerank_threshold", "rerank_min", "min_score",
    "hybrid_weight", "created_at",
)

_DOCS_DDL = (
    "CREATE TABLE docs ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "filename VARCHAR(256) NOT NULL, file_type VARCHAR(16) NOT NULL, "
    "file_size INTEGER NOT NULL, chunk_count INTEGER NOT NULL, "
    "status VARCHAR(16) NOT NULL, error TEXT NOT NULL, stages JSON NOT NULL, "
    "created_at DATETIME)"
)


def _stamp_at(url: str, pre_create: bool = False) -> str:
    """建 docs 表 + 把 alembic_version stamp 到 down_revision，返回 sqlite url。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(_DOCS_DDL))
        conn.execute(text("CREATE INDEX ix_docs_tenant_id ON docs (tenant_id)"))
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": _DOWN_REV})
        if pre_create:
            # 模拟运行期 create_all 已建的存量：两表以完整 schema 存在 + docs 已有 kb_id
            # （缺 override/text_chars 列，验证迁移补齐缺列、跳过已存在列）
            conn.execute(text(
                "CREATE TABLE doc_folders ("
                "id VARCHAR(12) PRIMARY KEY, tenant_id VARCHAR(64), name VARCHAR(128), "
                "description TEXT, created_at DATETIME)"
            ))
            conn.execute(text(
                "CREATE TABLE knowledge_bases ("
                "id VARCHAR(12) PRIMARY KEY, tenant_id VARCHAR(64), name VARCHAR(128), "
                "description TEXT, folder_id VARCHAR(12), strategy VARCHAR(32), "
                "search_method VARCHAR(32), chunk_size INTEGER, chunk_overlap INTEGER, "
                "top_k INTEGER, delimiter VARCHAR(16), parse_method VARCHAR(32), "
                "parse_model VARCHAR(32), embed_model VARCHAR(64), rerank_enabled BOOLEAN, "
                "rerank_model VARCHAR(64), rerank_threshold FLOAT, rerank_min INTEGER, "
                "min_score FLOAT, hybrid_weight FLOAT, created_at DATETIME)"
            ))
            conn.execute(text("ALTER TABLE docs ADD COLUMN kb_id VARCHAR(12)"))
    eng.dispose()
    return url


def _run_upgrade(url: str) -> None:
    """把 settings.meta_database_url 指向临时 SQLite 后跑 alembic upgrade head。"""
    from octoever.config import settings  # 本地导入：避免收集期引 settings 副作用

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, "head")
    finally:
        settings.meta_database_url = old


def test_upgrade_creates_kb_tables_and_docs_cols():
    """全新库跑本迁移：两张知识库表 + docs 三列 + 索引齐全。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url, pre_create=False)
        _run_upgrade(url)

        insp = inspect(create_engine(url))
        assert {"doc_folders", "knowledge_bases"} <= set(insp.get_table_names())

        kb_cols = {c["name"] for c in insp.get_columns("knowledge_bases")}
        assert set(_KB_COLS) <= kb_cols

        df_cols = {c["name"] for c in insp.get_columns("doc_folders")}
        assert {"id", "tenant_id", "name", "description", "created_at"} <= df_cols

        doc_cols = {c["name"] for c in insp.get_columns("docs")}
        assert {"kb_id", "override", "text_chars"} <= doc_cols

        kb_ix = {ix["name"] for ix in insp.get_indexes("knowledge_bases")}
        assert {"ix_knowledge_bases_tenant_id", "ix_knowledge_bases_folder_id"} <= kb_ix
        doc_ix = {ix["name"] for ix in insp.get_indexes("docs")}
        assert "ix_docs_kb_id" in doc_ix


def test_upgrade_skips_pre_existing_tables():
    """存量库：两表已建 + docs 已有 kb_id → 迁移跳过不报错，补齐缺列/缺索引。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url, pre_create=True)
        _run_upgrade(url)  # 不应因表/列已存在而抛错

        insp = inspect(create_engine(url))
        assert insp.has_table("knowledge_bases") and insp.has_table("doc_folders")
        doc_cols = {c["name"] for c in insp.get_columns("docs")}
        assert {"kb_id", "override", "text_chars"} <= doc_cols  # 缺列补齐
        doc_ix = {ix["name"] for ix in insp.get_indexes("docs")}
        assert "ix_docs_kb_id" in doc_ix  # 缺索引补齐
        kb_ix = {ix["name"] for ix in insp.get_indexes("knowledge_bases")}
        assert "ix_knowledge_bases_tenant_id" in kb_ix
