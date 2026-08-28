"""
语义缓存测试 —— 含变量掩码 + Layer 1-3 覆盖。
"""

import tempfile

import pytest

from octoever.cache import SemanticCache


class TestSemanticCache:
    """语义缓存核心逻辑。"""

    @pytest.fixture
    def cache(self, mock_embedding_provider):
        with tempfile.TemporaryDirectory() as tmpdir:
            c = SemanticCache(
                provider=mock_embedding_provider,
                persist_dir=tmpdir,
                threshold=0.5,
            )
            yield c
            try:
                c._client.delete_collection(c.COLLECTION_NAME)
            except Exception:
                pass

    @pytest.mark.asyncio
    async def test_lookup_empty_cache(self, cache):
        result = await cache.lookup("查询所有用户")
        assert result.source == "miss"
        assert result.from_cache is False

    @pytest.mark.asyncio
    async def test_store_and_lookup_direct(self, cache):
        """无变量问题 → 直接命中。"""
        await cache.store("统计每个部门的员工人数", "SELECT dept_id, COUNT(*) FROM emp GROUP BY dept_id;")
        result = await cache.lookup("统计每个部门的员工人数")
        assert result.source == "cache_direct"
        assert result.from_cache is True
        assert "COUNT" in result.sql

    @pytest.mark.asyncio
    async def test_store_empty_skipped(self, cache):
        await cache.store("", "SELECT 1;")
        await cache.store("test", "")
        assert cache.stats()["total_entries"] == 0

    @pytest.mark.asyncio
    async def test_stale_handle_self_heal(self, cache):
        """孤儿句柄自愈：集合被外部删库后，lookup/store 应自动刷新句柄而非静默失败。"""
        name = f"{cache._collection_name}"
        await cache.store("统计每个部门的员工人数", "SELECT dept_id, COUNT(*) FROM emp GROUP BY dept_id;")
        assert cache.stats()["total_entries"] == 1

        # 模拟外部删库：同一客户端删除同名集合，缓存句柄变成孤儿
        cache._client.delete_collection(name)
        with pytest.raises(Exception) as exc_info:
            cache._collection.query(
                query_embeddings=[[0.0] * 64], n_results=1,
                include=["metadatas", "documents", "distances"],
            )
        assert "does not exist" in str(exc_info.value).lower()

        # lookup 应自愈：刷新句柄 → 新集合为空 → miss（不抛错）
        result = await cache.lookup("统计每个部门的员工人数")
        assert result.source == "miss"
        # store 应自愈：刷新句柄后写入成功，且旧记录被清空后仅剩新记录
        await cache.store("查询订单数量", "SELECT COUNT(*) FROM orders;")
        assert cache.stats()["total_entries"] == 1
        hit = await cache.lookup("查询订单数量")
        assert hit.source == "cache_direct"
        assert "orders" in hit.sql

    @pytest.mark.asyncio
    async def test_dissimilar_misses(self, cache):
        await cache.store("查询用户", "SELECT * FROM users;")
        result = await cache.lookup("统计订单总额")  # 完全不同
        assert result.source == "miss"

    @pytest.mark.asyncio
    async def test_dimension_mismatch_self_heal(self):
        """维度错位自愈：集合以旧模型(64维)创建，当前模型(512维)读写抛维度错误，
        lookup/store 应删除重建集合而非一直报错（缓存静默失效）。"""
        from octoever.cache import SemanticCache
        from tests.conftest import MockEmbeddingProvider

        with tempfile.TemporaryDirectory() as tmpdir:
            # 阶段 1：64 维模型写入缓存
            c64 = SemanticCache(
                provider=MockEmbeddingProvider(dimension=64),
                persist_dir=tmpdir,
                threshold=0.5,
            )
            await c64.store("统计每个部门的员工人数", "SELECT dept_id, COUNT(*) FROM emp GROUP BY dept_id;")
            assert c64.stats()["total_entries"] == 1

            # 阶段 2：换 512 维模型，同一 persist_dir → 旧集合维度不匹配
            c512 = SemanticCache(
                provider=MockEmbeddingProvider(dimension=512),
                persist_dir=tmpdir,
                threshold=0.5,
            )
            # 直接 query 应抛维度错误（证明确实不匹配）
            with pytest.raises(Exception) as exc_info:
                c512._collection.query(
                    query_embeddings=[await MockEmbeddingProvider(dimension=512).embed_single("查询")],
                    n_results=1,
                    include=["metadatas"],
                )
            assert "dimension" in str(exc_info.value).lower()

            # lookup 应自愈：重建集合 → 空 → miss（不抛错）
            result = await c512.lookup("统计每个部门的员工人数")
            assert result.source == "miss"
            assert result.from_cache is False
            # store 应自愈：重建后写入成功，且按 512 维可重新命中
            await c512.store("统计每个部门的员工人数", "SELECT dept_id, COUNT(*) FROM emp GROUP BY dept_id;")
            assert c512.stats()["total_entries"] == 1
            hit = await c512.lookup("统计每个部门的员工人数")
            assert hit.source == "cache_direct"
            assert "COUNT" in hit.sql

    def test_stats(self, cache):
        stats = cache.stats()
        assert "total_entries" in stats

    @pytest.mark.asyncio
    async def test_clear(self, cache):
        assert cache.clear() == 0
        await cache.store("test", "SELECT 1;")
        assert cache.clear() == 1
        assert cache.stats()["total_entries"] == 0

    def test_masker_accessible(self, cache):
        from octoever.cache.variable_masker import VariableMasker
        assert isinstance(cache.masker, VariableMasker)

    @pytest.mark.asyncio
    async def test_prune_invalid(self, cache):
        """清理脏条目：引用幻觉表（users 不存在于 schema）的缓存被删，合法条目保留。"""
        from octoever.validator import SQLValidator

        await cache.store("统计员工人数", "SELECT dept_id, COUNT(*) FROM emp GROUP BY dept_id;")
        await cache.store("查询用户", "SELECT id, name, email FROM users;")  # users 是幻觉表
        assert cache.stats()["total_entries"] == 2

        removed = cache.prune_invalid(
            SQLValidator(), {"emp"}, {"emp": {"dept_id"}})
        assert removed == 1, f"应删除 1 条幻觉表缓存，实际 {removed}"
        assert cache.stats()["total_entries"] == 1
        hit = await cache.lookup("统计员工人数")
        assert hit.source == "cache_direct"

    @pytest.mark.asyncio
    async def test_prune_invalid_dry_run(self, cache):
        """dry-run：统计但不删除。"""
        from octoever.validator import SQLValidator

        await cache.store("查询用户", "SELECT id FROM users;")
        removed = cache.prune_invalid(SQLValidator(), {"emp"}, {"emp": {"id"}}, dry_run=True)
        assert removed == 1
        assert cache.stats()["total_entries"] == 1  # 未删除

    @pytest.mark.asyncio
    async def test_remove_single_entry(self, cache):
        """按 (question, sql) 定位删除单条：与 store() 用同款 id 规则。"""
        sql = "SELECT dept_id, COUNT(*) FROM emp GROUP BY dept_id;"
        await cache.store("统计员工人数", sql)
        assert cache.stats()["total_entries"] == 1
        cache.remove("统计员工人数", sql)
        assert cache.stats()["total_entries"] == 0


class TestCacheWithVariableSubstitution:
    """变量掩码 + 替换端到端测试。"""

    @pytest.fixture
    def cache(self, mock_embedding_provider):
        with tempfile.TemporaryDirectory() as tmpdir:
            c = SemanticCache(
                provider=mock_embedding_provider,
                persist_dir=tmpdir,
                threshold=0.5,
            )
            yield c
            try:
                c._client.delete_collection(c.COLLECTION_NAME)
            except Exception:
                pass

    @pytest.mark.asyncio
    async def test_number_variable_substitution(self, cache):
        """数值变量替换: 100→500。"""
        await cache.store(
            "查询金额大于100的订单",
            "SELECT * FROM orders WHERE amount > 100;",
        )
        result = await cache.lookup("查询金额大于500的订单")
        assert result.source == "cache_substituted"
        assert "amount > 500" in result.sql
        assert result.from_cache is True

    @pytest.mark.asyncio
    async def test_string_variable_substitution(self, cache):
        """字符串变量替换: '张三'→'李四'。"""
        await cache.store(
            "查询'张三'的订单",
            "SELECT * FROM orders WHERE user_name = '张三';",
        )
        result = await cache.lookup("查询'李四'的订单")
        assert result.source == "cache_substituted"
        assert "'李四'" in result.sql

    @pytest.mark.asyncio
    async def test_date_variable_substitution(self, cache):
        """日期变量替换。"""
        await cache.store(
            "查询2024-06-22的订单",
            "SELECT * FROM orders WHERE date = '2024-06-22';",
        )
        result = await cache.lookup("查询2024-06-21的订单")
        assert result.source == "cache_substituted"
        assert "2024-06-21" in result.sql

    @pytest.mark.asyncio
    async def test_multiple_variable_substitution(self, cache):
        """多变量同时替换。"""
        await cache.store(
            "查询2024-06-22金额大于100的订单",
            "SELECT * FROM orders WHERE date = '2024-06-22' AND amount > 100;",
        )
        result = await cache.lookup("查询2024-06-15金额大于500的订单")
        assert result.source == "cache_substituted"
        assert "2024-06-15" in result.sql
        assert "amount > 500" in result.sql

    @pytest.mark.asyncio
    async def test_time_expression_triggers_layer3(self, cache):
        """时间表达式替换失败 → Layer 3。"""
        await cache.store(
            "查询昨天的订单",
            "SELECT * FROM orders WHERE date = '2024-06-22';",
        )
        result = await cache.lookup("查询前天的订单")
        # 时间表达式不可直接替换，应触发 Layer 3
        assert result.source in ("cache_llm_fill_needed", "miss")
        if result.source == "cache_llm_fill_needed":
            assert result.cached_sql_template is not None
            assert result.cached_original_q is not None

    @pytest.mark.asyncio
    async def test_different_variable_structure_misses(self, cache):
        """不同变量结构的问题不应命中替换。"""
        await cache.store(
            "查询金额大于100的订单",
            "SELECT * FROM orders WHERE amount > 100;",
        )
        result = await cache.lookup("查询'张三'的订单")  # STR 替换 NUM
        assert result.source == "miss"

    @pytest.mark.asyncio
    async def test_repeated_lookup_consistent(self, cache):
        """多次查找同一问题应稳定命中（缓存不因重复查询而失效）。"""
        await cache.store("查询所有用户", "SELECT * FROM users;")
        r1 = await cache.lookup("查询所有用户")
        r2 = await cache.lookup("查询所有用户")
        assert r1.source == "cache_direct"
        assert r2.source == "cache_direct"
        assert r1.sql == "SELECT * FROM users;"
        assert r2.sql == r1.sql
