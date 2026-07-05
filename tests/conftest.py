"""
共享测试 fixtures：内存 SQLite 数据库 + Mock Embedding Provider。
"""

from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from octoever.embedding import EmbeddingProvider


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
