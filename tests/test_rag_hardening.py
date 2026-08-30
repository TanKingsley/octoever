"""RAG 知识库 A1 定向冒烟：重排异步化 + 落库失败孤儿文件清理。

- aretank：检索路径走 httpx.AsyncClient 真异步，不再用同步 Client 阻塞事件循环
- 孤儿文件：文档 add 先落盘后 DB 提交，提交失败必须删盘上文件，不留僵尸占磁盘
"""

from __future__ import annotations

import httpx
import pytest


# ═══ 重排异步化 ═══

@pytest.mark.asyncio
async def test_aretank_uses_async_client(monkeypatch):
    """aretank 走 AsyncClient（await），而不是同步 _http 阻塞事件循环。"""
    from octoever.schema.retriever import RerankerClient

    client = RerankerClient(base_url="http://reranker.test")

    class _Resp:
        status_code = 200

        def json(self):
            return {"scores": [0.9, 0.4]}

    posted: dict = {}

    class _AsyncClient:
        def __init__(self, **kw):
            self._closed = False

        @property
        def is_closed(self):
            return self._closed

        async def post(self, url, json=None):
            posted["url"] = url
            posted["json"] = json
            return _Resp()

    monkeypatch.setattr(httpx, "AsyncClient", _AsyncClient)

    scores = await client.aretank("q", ["d1", "d2"], model="m")
    assert scores == [0.9, 0.4]
    assert posted["url"].endswith("/rerank")
    assert posted["json"] == {"pairs": [("q", "d1"), ("q", "d2")], "model": "m"}
    assert client._client is None, "异步路径不得触碰同步 _http 客户端"


@pytest.mark.asyncio
async def test_aretank_non_200_raises(monkeypatch):
    """服务返回非 200 → aretank raise，由调用方回退余弦排序。"""
    from octoever.schema.retriever import RerankerClient

    client = RerankerClient(base_url="http://reranker.test")

    class _ErrResp:
        status_code = 500
        text = "boom"

    class _AsyncClient:
        def __init__(self, **kw):
            self._closed = False

        @property
        def is_closed(self):
            return self._closed

        async def post(self, url, json=None):
            return _ErrResp()

    monkeypatch.setattr(httpx, "AsyncClient", _AsyncClient)

    with pytest.raises(RuntimeError, match="500"):
        await client.aretank("q", ["d1"])


# ═══ 孤儿文件清理 ═══

class _FailingSession:
    """查询正常返回空、commit 必抛的假 session（模拟 DB 故障）。"""

    def query(self, model):
        class _Q:
            def filter(self, *a, **k):
                return self

            def first(self):
                return None

        return _Q()

    def get(self, model, ident):
        return None

    def add(self, obj):
        pass

    def commit(self):
        raise RuntimeError("db down")

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.mark.asyncio
async def test_add_cleans_orphan_file_when_db_commit_fails(monkeypatch, tmp_path):
    """add 先写盘后提交，DB 提交失败必须删掉刚写的原始文件（防孤儿文件）。"""
    import octoever.models.base as mb
    import octoever.utils.doc_store as ds

    store = object.__new__(ds.DocStore)
    store._tenant_id = "t_orphan"
    store._files_dir = tmp_path / "docs"
    store._files_dir.mkdir(parents=True)

    # add() 内部 `from ..models.base import get_meta_session` —— 必须在这个模块打桩
    monkeypatch.setattr(mb, "get_meta_session", lambda: _FailingSession())

    with pytest.raises(RuntimeError, match="db down"):
        await store.add("a.txt", "hello")

    leftovers = list(store._files_dir.iterdir())
    assert leftovers == [], f"DB 提交失败后应清理孤儿文件，残留: {leftovers}"


@pytest.mark.asyncio
async def test_add_keeps_file_when_db_commit_succeeds(monkeypatch, tmp_path):
    """对照：DB 提交成功则原始文件保留（供后台处理读回），不误删。"""
    import octoever.models.base as mb
    import octoever.utils.doc_store as ds

    store = object.__new__(ds.DocStore)
    store._tenant_id = "t_keep"
    store._files_dir = tmp_path / "docs"
    store._files_dir.mkdir(parents=True)

    created: list = []

    class _OkSession:
        def query(self, model):
            class _Q:
                def filter(self, *a, **k):
                    return self

                def first(self):
                    return None

            return _Q()

        def get(self, model, ident):
            return None

        def add(self, obj):
            created.append(obj)

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(mb, "get_meta_session", lambda: _OkSession())
    # 走 preview_only 避免真起后台处理任务
    entry = await store.add("b.txt", "world", preview_only=True)

    files = list(store._files_dir.iterdir())
    assert len(files) == 1 and files[0].name.endswith(".txt"), "提交成功应保留原始文件"
    assert files[0].read_bytes() == b"world"
    assert entry.status == "pending"
