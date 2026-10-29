"""
共享测试 fixtures：内存 SQLite 数据库 + Mock Embedding Provider。
"""

from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from octoever.embedding import EmbeddingProvider
from octoever.agent.skills import prompt as _P
from octoever.agent.skills import staged as _F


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


# ═══════════════════════════════════════════════════════════
#  长期记忆的**向量层**在测试里一律走假的（2026-10-06，设计稿 §13c）
# ═══════════════════════════════════════════════════════════

class FakeChromaCollection:
    """记忆索引的假集合 —— 只实现 `agent/memory_index.py` 用到的那几个方法。

    🔴 **为什么必须用假的、⛔ 不接真 Chroma**（与 `test_fewshot_retriever` 的选择相反，
    那边是有意接真的）：

    1. **跨用例会串**：conftest 没有 chroma 的持久目录隔离 ⇒ 真集合是**整台机器一份**，
       前一个用例写进去的行会漏进下一个用例。那种失败表现为「单跑绿、整文件红」——
       正是本仓记过的那个陷阱形状。
    2. **模型**：真 provider 首次 `embed()` 会加载 SentenceTransformer（秒级、可能要联网）。

    ⚠️ 它**算余弦相似度**（不是直接返回插入顺序）：`_sync` 的顺序与召回顺序必须能分开，
    否则"按相关性排"这条判据在假集合上恒真 = 空用例。
    """

    def __init__(self):
        self.rows: dict[str, tuple[str, dict, list[float]]] = {}

    @property
    def metadata(self) -> dict:
        return {}

    def modify(self, **kwargs) -> None:  # marker.stamp_collection 会调
        pass

    def get(self, where=None, **kwargs) -> dict:
        ids = self._match(where)
        return {"ids": ids, "metadatas": [self.rows[i][1] for i in ids]}

    def upsert(self, ids=None, embeddings=None, documents=None, metadatas=None, **kwargs) -> None:
        for n, i in enumerate(ids or []):
            self.rows[i] = (documents[n], metadatas[n], embeddings[n])

    def delete(self, ids=None, where=None, **kwargs) -> None:
        """🆕 支持 `where=`（会话附件按 `(会话, 附件)` 删向量那条走的就是它）。

        ⚠️ 真 chroma 的 `delete` **两种都收**，而假客户端原先只有 `ids=` ⇒
        `attachment_index.purge()` 在这边会走成 AttributeError → 被那条
        "只记 warning" 的 `except` 吞掉 ⇒ **用例只会看到"删了但没删掉"，
        而看不出是桩缺方法**。同 `list_collections` 那次（见下面那段注释）。
        """
        targets = list(ids or []) + ([i for i in self._match(where)] if where else [])
        for i in targets:
            self.rows.pop(i, None)

    def query(self, query_embeddings=None, n_results=10, where=None, **kwargs) -> dict:
        qv = (query_embeddings or [[]])[0]
        cands = [(self._cos(qv, self.rows[i][2]), i) for i in self._match(where)]
        cands.sort(key=lambda t: -t[0])
        top = [i for _, i in cands[:n_results]]
        # 🆕 同时回 `documents`（真 chroma 一直有）。⚠️ 少了它，附件召回的用例
        # 只能拿到 id、拿不到片段正文 ⇒ 断言只能退化成"调到了"，测不出"召回的是哪一片"。
        return {"ids": [top], "documents": [[self.rows[i][0] for i in top]]}

    # ── 内部 ──
    def _match(self, where) -> list[str]:
        return [i for i, (_, m, _) in self.rows.items()
                if not where or all(m.get(k) == v for k, v in where.items())]

    @staticmethod
    def _cos(a: list[float], b: list[float]) -> float:
        if not a or not b:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = sum(x * x for x in a) ** 0.5
        nb = sum(x * x for x in b) ** 0.5
        return dot / (na * nb) if na and nb else 0.0


class FakeChromaClient:
    """假客户端：**同名集合只建一次** —— 一次用例里多个 `MemoryIndex` 实例要看到同一份数据。"""

    def __init__(self):
        self.collections: dict[str, FakeChromaCollection] = {}

    def get_or_create_collection(self, name, **kwargs) -> FakeChromaCollection:
        return self.collections.setdefault(name, FakeChromaCollection())

    def delete_collection(self, name) -> None:
        self.collections.pop(name, None)

    def get_collection(self, name) -> FakeChromaCollection:
        """🆕 按名取（不建）。⚠️ 真 chroma 在集合**不存在**时会抛 —— 这里照带这个形状，
        否则"先探存在再取"那两条删除路径在测试里永远只能走到成功那一支。"""
        if name not in self.collections:
            raise ValueError(f"Collection {name} does not exist")
        return self.collections[name]

    def list_collections(self) -> list[str]:
        """🆕 空间注销级联要用（`memory_index.purge_tenant` 先探存在再删）。
        ⚠️ 真 chroma 在集合**不存在**时 `delete_collection` 会抛 ⇒ 那个探存在不是可选的，
        假客户端也得把这个形状带上，否则那条分支在测试里永远走不到。"""
        return list(self.collections)


@pytest.fixture(autouse=True)
def _metric_result_cache_isolation():
    """指标结果缓存是**进程级**的 ⇒ 每个用例前后各清一次。

    ⚠️ 不清的两种假绿/假红都很难看：同一个 `{"metric": "m1"}` 在不同用例里被 mock 成
    不同结果（有的连 executor 都换了）⇒ 后一个用例读到前一个的行，**断言照样通过**，
    而它验的其实是上一个用例。与 `_memo` / `_stores` 那几处是同一类坑。
    """
    from octoever.utils.metric_result_cache import clear

    clear()
    yield
    clear()


@pytest.fixture(autouse=True)
def _memory_vector_isolation(monkeypatch):
    """把长期记忆的向量层接到假 provider + 假客户端上（**每个用例一份**）。

    ⚠️ 只 patch `octoever.agent.memory_index` 与 `octoever.chroma` 这两处 ——
    别的模块（fewshot / schema）拿的是真东西，⛔ 别改成 patch
    `create_embedding_provider`（那会波及全仓，且单例已缓存时根本不生效）。
    """
    import octoever.chroma as chroma_mod
    import octoever.agent.memory_index as mi

    provider = MockEmbeddingProvider()
    client = FakeChromaClient()
    monkeypatch.setattr(mi, "_shared_provider", lambda: provider)
    monkeypatch.setattr(chroma_mod, "get_chroma_client", lambda *a, **kw: client)
    return client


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


# ═══════════════════════════════════════════════════════════
#  出厂技能样本（🆕 2026-10-05 起由**测试自带**）
# ═══════════════════════════════════════════════════════════
#
# 🔴 出厂「方案 / 流程」注册表已清空（用户拍板"只删内容、留机制"，
#    见 `docs/archive/agent-skills-removal-plan.md` §0.5）。此前多个测试文件把生产注册表里的
#    `data_qa` / `site_briefing` / `data_qa_steps` 当**样本**用 —— 清空后它们集体变成
#    `KeyError`：机制没坏，**是样本没了**。
#
# ⇒ 样本搬到这里，**沿用同样的 id**（载荷里的 `{"scenario_ids": ["data_qa"]}` 与各处
#    断言因此一处都不用改），测的仍然是同一套机制。
#
# ⚠️ **一份共享**，⛔ 别各文件各抄一份：这些 id 同时出现在**请求载荷**与**断言**里，
#    各抄必漂 —— 而漂的表现是"某个文件的样本少了个字段，恰好它的断言也放宽了"，
#    **没有任何红灯**。
# ⚠️ ⛔ **绝不 autouse 到全仓**：那会让"注册表里到底有什么"这类断言拿**测试样本**
#    当答案，是标准的假绿。要用的文件自己显式声明一个 `_skill_samples` 夹具。

#: 出厂两条方案（原 `skills/prompt.py:178` 的 `SCENARIOS`，逐字搬来）。
SAMPLE_SCENARIOS = {
    s.id: s
    for s in (
        _P.ScenarioSpec(
            id="data_qa",
            name="数据问答与解读",
            description="取数前先看表结构、口径写在结论里、数字用表格给 —— 让每一次问答都可复核。",
            instruction=(
                "本空间启用了「数据问答与解读」方案。回答涉及数据的问题时，按下面的秩序做：\n"
                "1. **先看结构再取数**：写 SQL 之前先用 `schema_describe` 确认相关表的列名与含义，"
                "⛔ 不要凭列名猜业务含义。\n"
                "2. **口径要写在结论里**：说明这个数字覆盖的时间范围、过滤条件、以及分母是什么。"
                "如果问题里没有给时间范围，**先按最合理的范围取一次并明确写出你用了哪个范围**，"
                "再问用户要不要换。\n"
                "3. **数字用表格给**，不要只写一句话结论；关键数字后面括注它的口径。\n"
                "4. 取不到数时**如实说取不到**（表不存在 / 权限不足 / 结果为空），"
                "⛔ 不要用相近的表或字段凑一个看起来合理的答案。"
            ),
            tools=("schema_describe", "schema_preview", "sql_query"),
            params=("取数前先问清时间范围与筛选条件；`sql_query` 只接受单条 SELECT，"
                    "⛔ 不要写多语句或改数据的语句。"),
            requires_modules=("nl2sql",),
            # 批 17：这一条**刻意一条 `default_args` 都不声明** —— 它引用到的三个工具里
            # 业务入参只有 `sql_query.question` 与 `schema_preview.table_name`，两个都是
            # 必填且只能由模型填的。⇒ "不声明"在这里是**结论**不是漏填。
        ),
        _P.ScenarioSpec(
            id="site_briefing",
            name="站点公告简报",
            description="按站点汇总最新公告，逐条给出来源链接；正文解析需要空间自备外部能力包。",
            instruction=(
                "本空间启用了「站点公告简报」方案。整理站点内容时，按下面的秩序做：\n"
                "1. **先列出可用采集源**（`sources_list`），再决定抓哪个；⛔ 不要凭空说出站点名。\n"
                "2. 每条公告**都要能指回它的来源**（站点名 + 链接）；拿不到链接的条目要说明"
                "「这一条拿不到原文链接」，⛔ 不要用站点的首页链接顶替。\n"
                "3. 汇总时按**发布时间倒序**；时间缺失的条目排在最后并标注「时间未知」，"
                "⛔ 不要用抓取时间冒充发布时间。\n"
                "4. 正文解析所需的工具若本次不可用，**只给标题与链接**，"
                "并如实告知用户「这一项能力当前不可用」，⛔ 不要根据标题推测正文内容。"
            ),
            tools=("sources_list", "crawl_run", "mcp__crawl__article_parse__extract"),
            params=("采集任务较慢，先跟用户确认站点范围与条数上限再发起；"
                    "一次不要同时发起多个采集任务。"),
            requires_modules=("crawl",),
            # 批 17：本样本里**唯一**一个真正值得强制压的值（`crawl_run.fetch_limit`
            # 自身的默认 `0` = "沿用该源自己的配置"）。⚠️ `20` 是产品口径，不是算出来的。
            default_args={"crawl_run": {"fetch_limit": 20}},
        ),
    )
}

#: 出厂那条流程（原 `skills/staged.py:202` 的 `FLOWS`，逐字搬来）。
#:
#: ⚠️ 它同时是「流程**不该**用来干什么」的样板：这是**纯问答**，`nl2sql` 那套
#:    永远不会中断 ⇒ "跨中断持有进度"这条腿用不上。留着它是因为它**恰好**把
#:    `next_if` 分支、多步、末步无工具这几个机制点都用上了，测试要靠它。
SAMPLE_FLOWS = {
    f.id: f
    for f in (
        _F.FlowSpec(
            id="data_qa_steps",
            name="数据问答三步走",
            description="把「先看结构 → 再取数 → 再复核口径」定成有序步骤，逐步推着走。",
            requires_modules=("nl2sql",),
            steps=(
                _F.StepSpec(
                    id="inspect",
                    summary="先确认表结构，⛔ 不凭列名猜业务含义",
                    tools=("schema_describe",),
                    # 唯一在走的 `next_if`：拿不到表结构就**别去取数**，直接跳到末步如实作答。
                    # ⚠️ 目标只能是**已存在的步 id**（没有"结束流程"哨兵）。
                    next_if=(_F.Predicate(_F.PRED_TOOL_FAILED, to="review",
                                          tool="schema_describe"),),
                    instruction=(
                        "看结构：这一步**只做一件事**，用 `schema_describe` 确认相关表的列名与含义。"
                        "⛔ 不要在这一步就写 SQL、也不要用 `sql_query`。"
                        "表结构确认清楚之后，平台会给你下一步的指示。"
                    ),
                ),
                _F.StepSpec(
                    id="query",
                    summary="按已确认的列名取数",
                    tools=("sql_query",),
                    instruction=(
                        "取数：上一步已经确认过表结构。现在用 `sql_query` 取数：只写**单条 SELECT**。"
                        "列名一律用上一步**实际看到**的那些，⛔ 不要凭印象拼。"
                        "取不到就如实说取不到（表不存在 / 权限不足 / 结果为空）。"
                    ),
                ),
                _F.StepSpec(
                    id="review",
                    summary="把口径写进结论、数字用表格给",
                    tools=(),
                    instruction=(
                        "复核口径并作答：**不要再调用任何工具**。把结论写出来，"
                        "并且必须带上三件事：\n"
                        "1. 这个数字覆盖的**时间范围**与**过滤条件**；\n"
                        "2. **分母**是什么；\n"
                        "3. 数字用**表格**给，⛔ 不要只写一句话结论。\n"
                        "如果问题里没给时间范围，明确写出你用了哪个范围，并问用户要不要换。\n"
                        "⚠️ 如果你是被**直接送到这一步**的（上一步没做成，取数没跑），"
                        "那就如实说明是哪一步没做成、因此这次给不出可信的取数结果，"
                        "并说明可以怎么排查（例如换一个数据源，或补上库名/表名）。"
                        "⛔ 不要凭列名猜业务含义硬写 SQL，也**不要编一个看起来合理的数字**。"
                    ),
                ),
            ),
        ),
    )
}


@pytest.fixture
def install_skill_samples(monkeypatch):
    """把上面两份出厂样本临时装回注册表，测试结束自动还原。

    用它 = 声明"本用例测的是**机制**，样本是自带的"。要用的文件写成：

        @pytest.fixture(autouse=True)
        def _skill_samples(install_skill_samples):
            ...
    """
    for _sid, _spec in SAMPLE_SCENARIOS.items():
        monkeypatch.setitem(_P.SCENARIOS, _sid, _spec)
    for _fid, _spec in SAMPLE_FLOWS.items():
        monkeypatch.setitem(_F.FLOWS, _fid, _spec)
    return SAMPLE_SCENARIOS, SAMPLE_FLOWS
