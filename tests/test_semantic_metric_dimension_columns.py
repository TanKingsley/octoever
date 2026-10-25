"""A3：`semantic_metrics` 的两列（`time_column` / `group_columns`）**三条腿**。

1. **模型腿**：`SemanticMetric` 有这两列（`create_all` 的库直接用）；
2. **补列腿**：`ensure_semantic_metric_dimension_columns` 给**已有表**加列。
   🔴 用户服务器是 create_all 模式 ⇒ 迁移在那边**不跑**，这条是唯一生效路径；
   不补就是「一保存指标就 500」，而界面只说一句失败。
3. **迁移腿**：独立迁移 `f0e1d2c3b4a5`，造在它的 `down_revision` 上单跑这一条
   （链上有 MySQL-only 语法，不能升到 head）。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

REV = "f0e1d2c3b4a5"
REV_DOWN = "b7c1d2e3f4a5"


def _cols(url: str, table: str) -> set[str]:
    eng = create_engine(url)
    try:
        return {c["name"] for c in inspect(eng).get_columns(table)}
    finally:
        eng.dispose()


def _bare_metric_table(url: str) -> None:
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text(
                "CREATE TABLE semantic_metrics (id VARCHAR(8) PRIMARY KEY, "
                "tenant_id VARCHAR(64) NOT NULL, name VARCHAR(128))"))
    finally:
        eng.dispose()


def test_model_has_the_columns():
    from octoever.models.semantic import SemanticMetric

    cols = set(SemanticMetric.__table__.columns.keys())
    assert {"time_column", "group_columns"} <= cols


def test_ensure_adds_columns_to_an_existing_table():
    from octoever.models.semantic import ensure_semantic_metric_dimension_columns

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _bare_metric_table(url)
        eng = create_engine(url)
        try:
            added = ensure_semantic_metric_dimension_columns(eng)
            assert added == ["semantic_metrics.time_column",
                             "semantic_metrics.group_columns"]
            assert ensure_semantic_metric_dimension_columns(eng) == [], "二次调用应是 no-op"
        finally:
            eng.dispose()
        assert {"time_column", "group_columns"} <= _cols(url, "semantic_metrics")


def test_migration_is_isolated_and_idempotent():
    from octoever.config import settings

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            with eng.begin() as conn:
                conn.execute(text(
                    "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
                ))
                conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                             {"v": REV_DOWN})
        finally:
            eng.dispose()
        _bare_metric_table(url)

        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ALEMBIC_DIR))
        old = settings.meta_database_url
        settings.meta_database_url = url
        try:
            command.upgrade(cfg, REV)
            assert {"time_column", "group_columns"} <= _cols(url, "semantic_metrics")
            command.upgrade(cfg, REV)  # 幂等：不许撞 "duplicate column"
        finally:
            settings.meta_database_url = old
