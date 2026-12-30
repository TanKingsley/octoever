"""
Embedding Provider 测试。
"""

import pytest

from octoever.embedding import SentenceTransformerProvider


class TestSentenceTransformerProvider:
    """测试本地 SentenceTransformer embedding 提供者。"""

    @pytest.fixture
    def provider(self):
        # SentenceTransformer 内部有模型缓存，函数级 scope 不会重复加载
        return SentenceTransformerProvider(model_name="all-MiniLM-L6-v2")

    def test_dimension(self, provider):
        """显式指定的 all-MiniLM-L6-v2 应为 384 维（系统默认已是 bge-small-zh-v1.5/512）。"""
        assert provider.dimension == 384

    @pytest.mark.asyncio
    async def test_embed_single(self, provider):
        emb = await provider.embed_single("SELECT * FROM users")
        assert len(emb) == 384
        assert all(isinstance(v, float) for v in emb)

    @pytest.mark.asyncio
    async def test_embed_batch(self, provider):
        texts = ["query one", "query two", "query three"]
        embeddings = await provider.embed(texts)
        assert len(embeddings) == 3
        assert all(len(e) == 384 for e in embeddings)

    @pytest.mark.asyncio
    async def test_embed_empty_list(self, provider):
        embeddings = await provider.embed([])
        assert embeddings == []


class TestHTTPEmbeddingProvider:
    """HTTP 侧车 provider：embed 走 /embed，返回维度以服务为准。"""

    @pytest.mark.asyncio
    async def test_embed_calls_remote_service(self, monkeypatch):
        import json

        import httpx

        from octoever.embedding.http import HTTPEmbeddingProvider

        monkeypatch.setattr(
            httpx, "get",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no health")),
        )

        def handler(request):
            body = json.loads(request.content.decode("utf-8"))
            n = len(body["texts"])
            return httpx.Response(200, json={
                "vectors": [[0.1, 0.2]] * n,
                "model": body.get("model") or "",
                "dimension": 2,
            })

        provider = HTTPEmbeddingProvider(
            base_url="http://embedding.test",
            model="BAAI/bge-small-zh-v1.5",
        )
        provider._client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler))
        out = await provider.embed(["a", "b"])
        assert out == [[0.1, 0.2], [0.1, 0.2]]
        assert provider.dimension == 2


class TestEmbeddingService:
    @pytest.mark.asyncio
    async def test_embed_endpoint_returns_vectors(self, monkeypatch):
        import httpx

        import octoever.embedding_service as svc

        class FakeModel:
            def encode(self, texts, **kwargs):
                class Arr:
                    def tolist(self):
                        return [[0.5, 0.5] for _ in texts]
                return Arr()

            def get_sentence_embedding_dimension(self):
                return 2

        monkeypatch.setattr(svc, "_resolve_model", lambda model: FakeModel())
        transport = httpx.ASGITransport(app=svc.app)
        async with httpx.AsyncClient(transport=transport,
                                     base_url="http://test") as c:
            r = await c.post("/embed",
                             json={"texts": ["a", "b"], "model": "m"})
        assert r.status_code == 200
        body = r.json()
        assert body["vectors"] == [[0.5, 0.5], [0.5, 0.5]]
        assert body["dimension"] == 2


class TestMockEmbeddingProvider:
    """测试 Mock embedding 提供者（用于其他测试的 mock）。"""

    @pytest.mark.asyncio
    async def test_embed_returns_correct_dimension(self, mock_embedding_provider):
        embeddings = await mock_embedding_provider.embed(["test"])
        assert len(embeddings) == 1
        assert len(embeddings[0]) == 64

    @pytest.mark.asyncio
    async def test_embed_is_deterministic(self, mock_embedding_provider):
        a = await mock_embedding_provider.embed_single("hello")
        b = await mock_embedding_provider.embed_single("hello")
        assert a == b

    @pytest.mark.asyncio
    async def test_embed_different_texts_different_vectors(self, mock_embedding_provider):
        a = await mock_embedding_provider.embed_single("SELECT * FROM users")
        b = await mock_embedding_provider.embed_single("SELECT * FROM orders")
        assert a != b
