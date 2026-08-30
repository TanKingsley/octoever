"""
embedding 集合模型标记 —— 换模型后 schema/缓存/few-shot 集合自动重建（自愈）测试。
"""

import tempfile

import pytest

from octoever.cache import SemanticCache
from octoever.db.connector import TableInfo
from octoever.embedding.marker import (
    collection_model_mismatch,
    stamp_collection,
)
from octoever.schema.retriever import SchemaRetriever
from tests.conftest import MockEmbeddingProvider


def _cleanup_collection(holder) -> None:
    """尽力删除测试集合（跨用例可能残留同名库，失败忽略）。"""
    try:
        holder._client.delete_collection(holder._collection_name)
    except Exception:  # noqa: BLE001,S110  尽力删除，残留库由下个用例重建时兼容
        pass


class _FakeCollection:
    """记录 metadata / modify 调用的最小假集合（模拟 chroma Collection）。"""

    def __init__(self, metadata=None):
        self._metadata = dict(metadata or {})
        self.modified = []

    @property
    def metadata(self):
        return self._metadata

    def modify(self, metadata=None):
        self.modified.append(metadata)
        self._metadata = dict(metadata or {})


def _table(name: str, columns: list[str], fks: list[dict] | None = None) -> TableInfo:
    cols = [
        {"name": c, "type": "TEXT" if c != "id" else "INTEGER",
         "nullable": c != "id", "primary_key": c == "id", "comment": None}
        for c in columns
    ]
    return TableInfo(name=name, columns=cols, foreign_keys=fks or [])


TABLES = [
    _table("users", ["id", "name", "email"]),
    _table("orders", ["id", "user_id", "total"],
           [{"column": "user_id", "referred_table": "users", "referred_column": "id"}]),
]


class TestMarkerHelpers:
    """marker 工具函数：stamp / mismatch 判定。"""

    def test_stamp_collection_sets_model_and_dim(self):
        # chroma modify 会整包替换 metadata（hnsw:* 建库配置被剥掉、其余键保留合并）
        col = _FakeCollection({"hnsw:space": "cosine", "owner": "qa"})
        stamp_collection(col, MockEmbeddingProvider(dimension=64))
        assert col._metadata["embed_model"] == "mock-embedding-test"
        assert col._metadata["embed_dim"] == 64
        assert col._metadata["owner"] == "qa"      # 非 hnsw 既有键保留
        assert "hnsw:space" not in col._metadata   # hnsw:* 是建库配置，不随 modify 传
        assert col.modified                        # 确实调用了 modify

    def test_stamp_collection_skips_on_no_metadata(self):
        col = _FakeCollection()
        stamp_collection(col, MockEmbeddingProvider(dimension=64))
        assert col._metadata.get("embed_dim") == 64

    def test_mismatch_on_dim_change(self):
        col = _FakeCollection({"embed_model": "mock-embedding-test", "embed_dim": 512})
        assert collection_model_mismatch(col, MockEmbeddingProvider(dimension=64))

    def test_mismatch_on_model_change_same_dim(self):
        # 同维度换模型也要重建（模型名不同 → 向量语义空间不同）
        col = _FakeCollection({"embed_model": "old-model", "embed_dim": 64})
        assert collection_model_mismatch(col, MockEmbeddingProvider(dimension=64))

    def test_matching_marker_not_mismatch(self):
        col = _FakeCollection({"embed_model": "mock-embedding-test", "embed_dim": 64})
        assert not collection_model_mismatch(col, MockEmbeddingProvider(dimension=64))

    def test_legacy_no_marker_not_mismatch(self):
        # 旧集合（首次打标记前）不主动删：大概率仍是当前模型数据，维度错位由运行时兜底
        assert not collection_model_mismatch(
            _FakeCollection({"hnsw:space": "cosine"}), MockEmbeddingProvider(dimension=64))

    def test_empty_metadata_not_mismatch(self):
        assert not collection_model_mismatch(_FakeCollection(), MockEmbeddingProvider(dimension=64))


class TestSchemaRetrieverSelfHeal:
    """SchemaRetriever 打开集合时打标记 + 换模型主动重建。"""

    @pytest.mark.asyncio
    async def test_first_open_stamps_marker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            r = SchemaRetriever(provider=MockEmbeddingProvider(dimension=64), persist_dir=tmpdir)
            assert r._collection.metadata["embed_model"] == "mock-embedding-test"
            assert r._collection.metadata["embed_dim"] == 64
            _cleanup_collection(r)

    @pytest.mark.asyncio
    async def test_reopen_with_new_dim_rebuilds_and_stamps(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            r1 = SchemaRetriever(provider=MockEmbeddingProvider(dimension=64), persist_dir=tmpdir)
            await r1.index_tables(TABLES)
            assert r1._collection.count() == 2

            # 换维度模型重开 → 构造时删旧重建空集合 + 标记更新
            r2 = SchemaRetriever(provider=MockEmbeddingProvider(dimension=128), persist_dir=tmpdir)
            assert r2._collection.metadata["embed_dim"] == 128
            assert r2._collection.count() == 0  # 旧向量不可用，已清空待 ensure_schema_indexed 重新索引
            _cleanup_collection(r1)

    @pytest.mark.asyncio
    async def test_same_model_reopen_keeps_data(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            r1 = SchemaRetriever(provider=MockEmbeddingProvider(dimension=64), persist_dir=tmpdir)
            await r1.index_tables(TABLES)
            r2 = SchemaRetriever(provider=MockEmbeddingProvider(dimension=64), persist_dir=tmpdir)
            assert r2._collection.count() == 2  # 同模型重开不删数据
            _cleanup_collection(r1)


class TestSemanticCacheSelfHeal:
    """SemanticCache 打开集合时打标记 + 换模型主动清空（自愈）。"""

    @pytest.mark.asyncio
    async def test_store_then_reopen_with_new_dim_wipes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            c1 = SemanticCache(provider=MockEmbeddingProvider(dimension=64), persist_dir=tmpdir, threshold=0.5)
            await c1.store("本月销售总额", "SELECT SUM(total) FROM orders")
            assert c1._collection.count() == 1
            assert c1._collection.metadata["embed_dim"] == 64

            c2 = SemanticCache(provider=MockEmbeddingProvider(dimension=128), persist_dir=tmpdir, threshold=0.5)
            assert c2._collection.metadata["embed_dim"] == 128
            assert c2._collection.count() == 0  # 换模型清空缓存，按新模型重新积累
            _cleanup_collection(c1)
