"""
共享测试 fixtures：内存 SQLite 数据库 + Mock Embedding Provider。
"""

from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from octoever.embedding import EmbeddingProvider


# ---- SQLite DateTime 宽松处理器 ----
# 生产代码大量用 'YYYY-MM-DD HH:MM:SS' 字符串写 DateTime 列（review_records / review_logs
# / audit_log 等，MySQL 会隐式转换）。SQLite 的 DATETIME bind 处理器严格拒绝字符串 →
# 这些路径在测试环境无法插库。这里给测试库的 SQLite DATETIME 打宽松补丁，贴近生产行为。

def _install_sqlite_datetime_coercion() -> None:
    import datetime as _dt
    import sqlalchemy.dialects.sqlite.base as _sqb

    if getattr(_sqb.DATETIME, "_lenient_patched", False):
        return
    _orig_bind = _sqb.DATETIME.bind_processor

    def _lenient_bind(self, dialect):
        strict = _orig_bind(self, dialect)

        def _process(value):
            if value is None or isinstance(value, _dt.datetime):
                return strict(value) if strict else value
            if isinstance(value, _dt.date) and not isinstance(value, _dt.datetime):
                return strict(value) if strict else value
            try:
                parsed = _dt.datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
                return strict(parsed) if strict else parsed
            except (ValueError, TypeError):
                return value  # 无法解析则原样兜底（正常路径不会触发）

        return _process

    _sqb.DATETIME.bind_processor = _lenient_bind
    _sqb.DATETIME._lenient_patched = True

# ---- Mock Embedding Provider ----

class MockEmbeddingProvider(EmbeddingProvider):
    """返回基于文本 hash 的确定性向量，不依赖真实模型。"""

    def __init__(self, dimension: int = 64):
        self._dimension = dimension

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._hash_embed(t) for t in texts]

    def _hash_embed(self, text: str) -> list[float]:
        """基于 MD5 hash 生成确定性向量。"""
        h = hashlib.md5(text.encode()).digest()
        vec = []
        for i in range(self._dimension):
            byte_val = h[i % len(h)]
            vec.append((byte_val / 127.5) - 1.0)  # 归一化到 [-1, 1]
        return vec

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def model_name(self) -> str:
        return "mock-embedding-test"
# 所有 store 现在走 get_meta_session()（SQLAlchemy 单例引擎，绑定 settings.meta_database_url）。
# 测试必须重定向到临时 SQLite，绝不读写真实 MySQL（octoever_meta），并在每个测试前清空。

_ORIG_META_DATABASE_URL: str | None = None


@pytest.fixture(scope="session", autouse=True)
def _meta_db_session(tmp_path_factory):
    """把元数据库重定向到临时 SQLite 文件，并建全量表（仅一次）。"""
    import octoever.models as _models  # noqa: F401  # 注册全部 ORM 表
    import octoever.models.base as _mb
    from octoever.config import settings

    global _ORIG_META_DATABASE_URL
    _install_sqlite_datetime_coercion()  # 测试库允许字符串写 DateTime（贴近 MySQL 隐式转换）
    _ORIG_META_DATABASE_URL = settings.meta_database_url
    db_path = tmp_path_factory.mktemp("meta") / "meta_test.db"
    settings.meta_database_url = f"sqlite:///{db_path}"
    _mb._meta_engine = None
    _mb._MetaSessionFactory = None
    _mb.Base.metadata.create_all(bind=_mb.get_meta_engine())
    yield
    settings.meta_database_url = _ORIG_META_DATABASE_URL
    _mb._meta_engine = None
    _mb._MetaSessionFactory = None


@pytest.fixture(autouse=True)
def _clean_meta_db(_meta_db_session):
    """每个测试前清空所有 meta 表，保证 store 测试从干净状态开始。"""
    from octoever.models.base import Base, get_meta_session

    session = get_meta_session()
    try:
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(table.delete())
        session.commit()
    finally:
        session.close()


# ---- 测试数据库 ----

SAMPLE_TABLES_SQL = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT,
    department_id INTEGER
);

CREATE TABLE departments (
    id INTEGER PRIMARY KEY,
    dept_name TEXT NOT NULL
);

CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    total REAL NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id)
);

INSERT INTO users (id, name, email, department_id) VALUES
    (1, 'Alice', 'alice@example.com', 1),
    (2, 'Bob', 'bob@example.com', 1),
    (3, 'Charlie', 'charlie@example.com', 2);

INSERT INTO departments (id, dept_name) VALUES
    (1, 'Engineering'),
    (2, 'Marketing');

INSERT INTO orders (id, user_id, total, created_at) VALUES
    (1, 1, 99.9, '2024-01-15'),
    (2, 1, 49.5, '2024-02-20'),
    (3, 2, 199.0, '2024-03-10');
"""


@pytest.fixture(scope="session")
def test_engine() -> Engine:
    """创建内存 SQLite 数据库，带示例表和数据。"""
    engine = create_engine("sqlite:///:memory:", echo=False)
    for statement in SAMPLE_TABLES_SQL.strip().split(";\n"):
        stmt = statement.strip()
        if stmt:
            with engine.connect() as conn:
                conn.execute(text(stmt))
                conn.commit()
    return engine


@pytest.fixture
def mock_embedding_provider() -> MockEmbeddingProvider:
    """提供 Mock Embedding Provider。"""
    return MockEmbeddingProvider(dimension=64)
