"""语义解析器测试 —— 术语/指标匹配 + Prompt 构建。"""

import pytest

from octoever.semantic.resolver import ResolveResult, SemanticResolver
from octoever.semantic.store import SemanticStore


@pytest.fixture
def resolver():
    """创建带预置数据的 resolver 实例（meta DB 后端）。"""
    store = SemanticStore(tenant_id="test-resolver")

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


class TestPublicSecurityPreset:
    """公安预设包（2026-11-01 反诈已并入）：把用户失败查询的业务词映射到真实 schema 列（P1 治本）。"""

    @pytest.fixture
    def resolver(self):
        from octoever.semantic.presets import INDUSTRY_PRESETS
        from octoever.semantic.store import SemanticStore

        store = SemanticStore(tenant_id="test-antifraud-preset")
        preset = INDUSTRY_PRESETS["公安"]
        for t in preset["terms"]:
            store.add_term(t["name"], aliases=t.get("aliases", ""),
                           definition=t.get("definition", ""),
                           sql_fragment=t.get("sql_fragment", ""),
                           category=t.get("category", ""), tags=t.get("tags", ""))
        for m in preset["metrics"]:
            store.add_metric(m["name"], aliases=m.get("aliases", ""), expr=m.get("expr", ""),
                             default_table=m.get("default_table", ""),
                             default_filter=m.get("default_filter", ""),
                             format=m.get("format", ""), target=m.get("target", ""),
                             category=m.get("category", ""))
        for r in preset.get("relations", []):
            store.add_relation(r.get("from_col", ""), r.get("to_col", ""),
                               join_type=r.get("join_type", "LEFT JOIN"),
                               description=r.get("description", ""))
        return SemanticResolver(store)

    def test_region_inflow_query_resolves(self, resolver):
        """现场查询「不同地区的流入分布哪里最高」应命中反诈术语/指标，
        prompt 注入真实列名（native_place / total_in_flow），而非让 LLM 裸猜。"""
        result = resolver.resolve("不同地区的流入分布哪里最高？")
        names = [t.name for t in result.matched_terms]
        assert "地区" in names and "流入" in names
        assert any(m.name == "流入总额" for m in result.matched_metrics)
        assert "case_suspect.native_place" in result.prompt_snippet
        assert "case_account.total_in_flow" in result.prompt_snippet
        assert "case_suspect.suspect_id" in result.prompt_snippet  # 关联注入

    def test_category_inflow_query_resolves(self, resolver):
        result = resolver.resolve("各分类的流入占总流入的比例是多少？")
        names = [t.name for t in result.matched_terms]
        assert "账户分类" in names
        assert any(m.name == "流入总额" for m in result.matched_metrics)

    def test_account_type_query_resolves(self, resolver):
        result = resolver.resolve("各账户类型的账户数量分别有多少？")
        names = [t.name for t in result.matched_terms]
        assert "账户分类" in names
        assert "case_account.account_type" in result.prompt_snippet


class TestEnsureLoaded:
    def test_resolve_triggers_lazy_load(self, monkeypatch):
        """回归（P1）：resolver 读取 store 前必须触发懒加载。
        此前进程启动后无人增删改时 store.terms 是空列表，语义上下文永不注入 prompt，
        反诈术语形同虚设。"""
        from octoever.semantic.store import SemanticStore, Term

        store = SemanticStore(tenant_id="test-lazyload")

        def fake_load():
            store.terms = [Term(id="t1", name="流入", aliases="转入, 入账",
                                definition="资金进入账户，聚合看 case_account.total_in_flow",
                                sql_fragment="", category="资金流向")]
            store.metrics = []
            store.relations = []

        monkeypatch.setattr(store, "_load", fake_load)
        assert store._loaded is False  # 尚未加载
        result = SemanticResolver(store).resolve("不同地区的流入分布")
        assert any(t.name == "流入" for t in result.matched_terms)
        assert "case_account.total_in_flow" in result.prompt_snippet
