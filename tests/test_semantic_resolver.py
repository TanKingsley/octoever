"""语义解析器测试 —— 术语/指标匹配 + Prompt 构建。"""

import tempfile
from pathlib import Path

import pytest

from octoever.semantic.resolver import ResolveResult, SemanticResolver
from octoever.semantic.store import SemanticStore


@pytest.fixture
def resolver():
    """创建带预置数据的 resolver 实例。"""
    store = SemanticStore.__new__(SemanticStore)

    # Use temp file
    import threading
    tmpdir = tempfile.mkdtemp()
    data_dir = Path(tmpdir) / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)
    store._path = data_dir / "semantic.json"
    store._lock = threading.Lock()
    store.terms = []
    store.metrics = []
    store.relations = []
    store.term_folders = []
    store.metric_folders = []
    store._loaded = True  # Skip file load

    # Add test data
    store.add_term("VIP客户", aliases="高价值客户, 大客户",
                   definition="年消费金额大于10000元的客户",
                   sql_fragment="total_amount > 10000", category="客户")
    store.add_term("活跃用户", aliases="活跃, DAU",
                   definition="近30天有登录行为的用户",
                   sql_fragment="last_login > date('now','-30 days')", category="用户")

    store.add_metric("毛利率", aliases="毛利, 利润率",
                     expr="(revenue - cost) / revenue * 100",
                     default_table="orders", default_filter="status='completed'")
    store.add_metric("销售额", aliases="营收, 收入",
                     expr="SUM(total_amount)", default_table="orders")

    store.add_relation(from_col="orders.user_id", to_col="users.id",
                       join_type="LEFT JOIN", description="用户订单关联")

    return SemanticResolver(store)


class TestTermMatching:
    def test_exact_match(self, resolver):
        result = resolver.resolve("查询VIP客户的数量")
        assert len(result.matched_terms) >= 1
        assert any(t.name == "VIP客户" for t in result.matched_terms)

    def test_alias_match(self, resolver):
        result = resolver.resolve("统计大客户的订单")
        assert any(t.name == "VIP客户" for t in result.matched_terms)

    def test_partial_chinese_match(self, resolver):
        result = resolver.resolve("活跃的用户有多少")
        assert any(t.name == "活跃用户" for t in result.matched_terms)

    def test_no_match(self, resolver):
        result = resolver.resolve("今天天气怎么样")
        assert len(result.matched_terms) == 0
        assert len(result.matched_metrics) == 0

    def test_multiple_matches(self, resolver):
        result = resolver.resolve("VIP客户的毛利率是多少")
        assert len(result.matched_terms) >= 1
        assert len(result.matched_metrics) >= 1


class TestMetricMatching:
    def test_metric_name_match(self, resolver):
        result = resolver.resolve("计算毛利率")
        assert any(m.name == "毛利率" for m in result.matched_metrics)

    def test_metric_alias_match(self, resolver):
        result = resolver.resolve("查看利润率趋势")
        assert any(m.name == "毛利率" for m in result.matched_metrics)

    def test_metric_no_false_positive(self, resolver):
        result = resolver.resolve("查询订单列表")
        # "订单" should not match "毛利率" or "销售额"
        assert not any(m.name == "毛利率" for m in result.matched_metrics)


class TestRelationInference:
    def test_relations_included_when_match(self, resolver):
        result = resolver.resolve("VIP客户的订单总额")
        # When terms or metrics match, relations should be included
        assert len(result.matched_relations) >= 1

    def test_no_relations_without_match(self, resolver):
        result = resolver.resolve("xyzabc 12345")
        assert len(result.matched_relations) == 0


class TestPromptBuilding:
    def test_prompt_with_matches(self, resolver):
        result = resolver.resolve("VIP客户的毛利率")
        assert "语义上下文" in result.prompt_snippet
        assert "VIP客户" in result.prompt_snippet
        assert "毛利率" in result.prompt_snippet

    def test_empty_prompt_without_matches(self, resolver):
        result = resolver.resolve("xyz")
        assert result.prompt_snippet == ""

    def test_prompt_contains_relations(self, resolver):
        result = resolver.resolve("VIP客户的订单")
        assert "orders.user_id" in result.prompt_snippet


class TestKeywordGeneration:
    def test_chinese_short_variants(self, resolver):
        """中文长词自动生成2-4字短词变体。"""
        # "活跃用户" is 4 chars, should generate "活跃" variant
        result = resolver.resolve("活跃")
        assert any(t.name == "活跃用户" for t in result.matched_terms)

    def test_english_keywords(self, resolver):
        result = resolver.resolve("统计 DAU")
        assert any(t.name == "活跃用户" for t in result.matched_terms)


class TestResolveResult:
    def test_empty_result(self):
        r = ResolveResult()
        assert r.matched_terms == []
        assert r.prompt_snippet == ""

    def test_result_with_terms(self):
        from octoever.semantic.store import Term
        t = Term(id="t1", name="Test")
        r = ResolveResult(matched_terms=[t])
        assert len(r.matched_terms) == 1
