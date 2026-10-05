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
_ORIG_MCP_EXT_PREWARM: bool | None = None


@pytest.fixture(scope="session", autouse=True)
def _meta_db_session(tmp_path_factory):
    """把元数据库重定向到临时 SQLite 文件，并建全量表（仅一次）。

    🔴 顺带在**同一个位置**关掉外部工具的启动预热（`settings.mcp_ext_prewarm`）——
    与本 fixture 重定向 `meta_database_url` 是**同一条理由同一个做法**：两者都会
    **真外呼 / 真落盘**，而配置是全局的、跨测试残留的。

    ⚠️ 不关的话，每一次 `TestClient(app)` 进 lifespan 都会向**上一个测试残留的配置**里的
    第三方拨一次号（`main.py` 的 `_app_lifespan` → `mcp_ext/loader.py::prewarm`）。
    这与"测试不该依赖网络"是同一条纪律，与下面那个 SQLite 重定向是同一个形状。
    """
    import octoever.models as _models  # noqa: F401  # 注册全部 ORM 表
    import octoever.models.base as _mb
    from octoever.config import settings

    global _ORIG_META_DATABASE_URL, _ORIG_MCP_EXT_PREWARM
    _install_sqlite_datetime_coercion()  # 测试库允许字符串写 DateTime（贴近 MySQL 隐式转换）
    _ORIG_META_DATABASE_URL = settings.meta_database_url
    _ORIG_MCP_EXT_PREWARM = settings.mcp_ext_prewarm
    settings.mcp_ext_prewarm = False
    db_path = tmp_path_factory.mktemp("meta") / "meta_test.db"
    settings.meta_database_url = f"sqlite:///{db_path}"
    _mb._meta_engine = None
    _mb._MetaSessionFactory = None
    _mb.Base.metadata.create_all(bind=_mb.get_meta_engine())
    yield
    settings.meta_database_url = _ORIG_META_DATABASE_URL
    settings.mcp_ext_prewarm = _ORIG_MCP_EXT_PREWARM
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


# ---- MCP 测试夹具（③）----

@pytest.fixture
def mcp_client():
    """工厂：造一个**带新鲜 MCP session manager** 的 TestClient。

    「为什么不能直接 `TestClient(app)`」：MCP 的 `session_manager.run()` **每个实例
    只能进一次**（SDK 里的硬性 check），而 `octoever.main._mcp` 是进程级单例 ——
    同一个进程里第二个用到 lifespan 的用例必然撞 `RuntimeError`。

    做法：用 `octoever.main.build_mcp_http_app`（**与生产同一份装配代码**）新建一个
    实例，再把 `app.router` 上那两条 `/mcp` 路由临时指向它。路由、中间件栈、装配参数
    全是真的，只有 server 实例是新的 —— 所以 `streamable_http_path="/"` 之类的关键
    参数仍然只有一处定义，不会为可测性抄出第二份。
    """
    import contextlib

    from starlette.routing import Route

    from octoever.main import _McpPathShim, app, build_mcp_http_app
    from octoever.mcp.server import build_mcp_server

    @contextlib.contextmanager
    def _factory(base_url: str = "http://127.0.0.1:8000", **kwargs):
        server = build_mcp_server()
        shim = _McpPathShim(build_mcp_http_app(server))

        @contextlib.asynccontextmanager
        async def _mcp_only_lifespan(_app):
            async with server.session_manager.run():
                yield

        routes = app.router.routes
        saved = [
            (i, r) for i, r in enumerate(routes)
            if getattr(r, "path", None) in ("/mcp", "/mcp/{rest:path}")
        ]
        assert len(saved) == 2, f"预期有两条 /mcp 路由，实得 {len(saved)}"
        for i, r in saved:
            routes[i] = Route(r.path, endpoint=shim)

        original_lifespan = app.router.lifespan_context
        app.router.lifespan_context = _mcp_only_lifespan
        try:
            from fastapi.testclient import TestClient
            with TestClient(app, base_url=base_url, **kwargs) as client:
                yield client
        finally:
            app.router.lifespan_context = original_lifespan
            for i, r in saved:
                routes[i] = r

    return _factory
