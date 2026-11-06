"""指标字典测试 —— semantic_metrics 加 definition/published 字段 + GET /semantic/dictionary 端点。

指标字典 = 语义层业务侧策展视图：数据团队补人工定义 + 打发布，
业务(viewer)只看到已发布指标。复用 semantic_metrics 单一数据源。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.semantic.store import SemanticStore

USERS = [("editor1", "editor"), ("viewer1", "viewer")]


@pytest.fixture
def tokens():
    """创建不同角色用户并签发 token。"""
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-dict-tests"
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    for u, role in USERS:
        UserStore().create(u, "Dict@12345", "default", role=role)
    return {u: create_token(u, "default", r) for u, r in USERS}


@pytest.fixture
def client(tokens):
    def _c(role: str):
        return TestClient(app, headers={"Authorization": f"Bearer {tokens[role]}"})
    return _c


@pytest.fixture
def seeded_store():
    """强制 default 租户语义层单例重读（清空缓存），从干净 meta DB 开始。"""
    from octoever.semantic.store import get_semantic_store
    st = get_semantic_store("default")
    st._loaded = False
    st.terms = []
    st.metrics = []
    st.relations = []
    st.term_folders = []
    st.metric_folders = []
    return st


def _seed(store):
    store.add_metric("销售额", aliases="营收, 收入", definition="成交订单金额总和",
                     expr="SUM(total_amount)", default_table="orders",
                     default_filter="status='completed'", format="currency",
                     target="1亿", category="营收")
    store.add_metric("毛利率", aliases="毛利, 利润率",
                     definition="毛利占营业收入的比例，反映盈利能力",
                     expr="(revenue-cost)/revenue*100", default_table="orders",
                     format="percentage", category="盈利")
    # 草稿指标：未发布，不应出现在字典
    store.add_metric("草稿指标", definition="不应出现", expr="x",
                     published=False, category="营收")


class TestMetricDictFields:
    """store 层：definition / published 默认值与持久化。"""

    def test_add_metric_defaults_published_and_empty_definition(self):
        st = SemanticStore(tenant_id="test-dict")
        m = st.add_metric("销售额", expr="SUM(x)")
        assert m.published is True
        assert m.definition == ""

    def test_add_metric_persists_definition_and_unpublish(self):
        st = SemanticStore(tenant_id="test-dict")
        st.add_metric("销售额", definition="成交订单金额总和", published=False, expr="SUM(x)")
        s2 = SemanticStore(tenant_id="test-dict")
        s2._ensure_loaded()
        assert len(s2.metrics) == 1
        m = s2.metrics[0]
        assert m.definition == "成交订单金额总和"
        assert m.published is False

    def test_update_metric_dict_fields(self):
        st = SemanticStore(tenant_id="test-dict")
        m = st.add_metric("销售额", expr="SUM(x)")
        st.update_metric(m.id, definition="新定义", published=False)
        s2 = SemanticStore(tenant_id="test-dict")
        s2._ensure_loaded()
        assert s2.metrics[0].definition == "新定义"
        assert s2.metrics[0].published is False

    def test_to_dict_includes_dict_fields(self):
        st = SemanticStore(tenant_id="test-dict")
        m = st.add_metric("销售额", definition="定义", published=False, expr="SUM(x)")
        d = m.to_dict()
        assert d["definition"] == "定义"
        assert d["published"] is False


class TestDictionaryEndpoint:
    """API 层：dictionary 只返回已发布指标，含定义/分类分组。"""

    def test_returns_only_published_with_dict_fields(self, client, seeded_store):
        _seed(seeded_store)
        r = client("viewer1").get("/api/v1/semantic/dictionary")
        assert r.status_code == 200
        d = r.json()
        names = [m["name"] for m in d["metrics"]]
        assert "销售额" in names
        assert "毛利率" in names
        assert "草稿指标" not in names          # 未发布不进字典
        assert d["total"] == 2
        assert d["published_only"] is True
        m = next(x for x in d["metrics"] if x["name"] == "销售额")
        assert m["definition"] == "成交订单金额总和"
        assert m["category"] == "营收"
        # 字典字段白名单（不含 created_at / published 等配置字段）
        # P1a：口径治理的 owner / version 随字典下发（⛔ 不进提示词）
        # A3：time_column / group_columns 一并下发（业务要知道"这个数按哪个时间轴、能按什么分组"）
        # 🆕 2026-11-05：`source_kind` 只用于"这条指标能不能加分组"这一个判据
        # （SQL 型指标的分组写在 SQL 里，带维度会 400）。⛔ 仍然**不**下发 `sql_text`。
        assert set(m.keys()) == {"id", "name", "aliases", "definition", "expr",
                                 "default_table", "default_filter", "format", "target", "category",
                                 "owner", "version", "time_column", "group_columns",
                                 "source_kind"}
        assert "sql_text" not in m

    def test_categories_grouping_only_nonempty(self, client, seeded_store):
        _seed(seeded_store)
        d = client("viewer1").get("/api/v1/semantic/dictionary").json()
        assert "营收" in d["categories"]
        assert "盈利" in d["categories"]
        assert "未分组" not in d["categories"]   # 空分类由前端归「未分组」，后端只回非空

    def test_empty_dictionary(self, client, seeded_store):
        d = client("viewer1").get("/api/v1/semantic/dictionary").json()
        assert d["metrics"] == []
        assert d["total"] == 0
        assert d["categories"] == []

    def test_viewer_role_can_read(self, client, seeded_store):
        _seed(seeded_store)
        assert client("viewer1").get("/api/v1/semantic/dictionary").status_code == 200
