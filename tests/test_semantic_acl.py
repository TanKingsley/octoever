"""指标级 ACL 测试 —— visible_roles 角色白名单 + visible_to() 双层过滤。

堵两个泄漏口：
1. 草稿指标（published=False）此前会经 SemanticResolver 注入 viewer 的 LLM prompt
2. 受限指标（visible_roles 白名单）此前对非白名单角色同样可见

规则（store.Metric.visible_to）：
- 管理侧（admin/super_admin）永远可见
- visible_roles 非空且角色不在其中 → 不可见
- 未发布（草稿）→ 仅数据团队（level>=40）可见
- 其余（已发布 + 无白名单）→ 全员可见
"""

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.semantic.store import Metric, SemanticStore

USERS = [("editor1", "editor"), ("viewer1", "viewer"), ("analyst1", "analyst")]


@pytest.fixture
def tokens():
    """创建不同角色用户并签发 token。"""
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-acl-tests"
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    for u, role in USERS:
        UserStore().create(u, "Acl@12345", "default", role=role)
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
    store.add_metric("销售额", definition="成交订单金额总和", expr="SUM(total_amount)",
                     default_table="orders", category="营收")
    # 草稿指标：未发布，viewer 不可见，数据团队可见
    store.add_metric("草稿指标", definition="不应进 viewer prompt", expr="x",
                     published=False, category="营收")
    # 受限指标：仅 editor 可见（viewer 与 analyst 都不可见）
    store.add_metric("客单价", definition="订单金额/订单数", expr="SUM(amount)/COUNT(id)",
                     visible_roles=["editor"], category="营收")


class TestVisibleTo:
    """store 层：visible_to(role) 双层过滤规则。"""

    def test_admin_and_super_admin_always_visible(self):
        st = SemanticStore(tenant_id="test-acl")
        draft = st.add_metric("草稿", expr="x", published=False)
        restricted = st.add_metric("受限", expr="y", visible_roles=["editor"])
        for r in ("admin", "super_admin"):
            assert draft.visible_to(r) is True
            assert restricted.visible_to(r) is True

    def test_draft_visible_to_data_team_only(self):
        st = SemanticStore(tenant_id="test-acl")
        m = st.add_metric("草稿", expr="x", published=False)
        assert m.visible_to("viewer") is False
        assert m.visible_to("editor") is True
        assert m.visible_to("analyst") is True

    def test_published_unrestricted_visible_to_all(self):
        st = SemanticStore(tenant_id="test-acl")
        m = st.add_metric("销售额", expr="SUM(x)", published=True)
        for r in ("viewer", "editor", "analyst", "admin"):
            assert m.visible_to(r) is True

    def test_whitelist_restricts_visibility(self):
        st = SemanticStore(tenant_id="test-acl")
        m = st.add_metric("受限指标", expr="SUM(x)", published=True,
                          visible_roles=["editor"])
        assert m.visible_to("viewer") is False
        assert m.visible_to("analyst") is False
        assert m.visible_to("editor") is True

    def test_from_dict_default_visible_roles_empty_list(self):
        # 历史 JSON/导入数据无 visible_roles 键 → 默认空列表（非字符串"[]"）
        m = Metric.from_dict({"id": "x", "name": "历史指标", "expr": "SUM(x)"})
        assert m.visible_roles == []
        assert m.visible_roles is not None

    def test_visible_roles_persists_across_reload(self):
        st = SemanticStore(tenant_id="test-acl")
        st.add_metric("受限指标", expr="SUM(x)", published=True,
                      visible_roles=["viewer", "editor"])
        s2 = SemanticStore(tenant_id="test-acl")
        s2._ensure_loaded()
        m = next(x for x in s2.metrics if x.name == "受限指标")
        assert m.visible_roles == ["viewer", "editor"]
        assert m.visible_to("viewer") is True
        assert m.visible_to("analyst") is False

    def test_update_metric_visible_roles(self):
        st = SemanticStore(tenant_id="test-acl")
        m = st.add_metric("受限指标", expr="SUM(x)", published=True)
        st.update_metric(m.id, visible_roles=["editor"])
        s2 = SemanticStore(tenant_id="test-acl")
        s2._ensure_loaded()
        assert s2.metrics[0].visible_roles == ["editor"]


class TestResolverAcl:
    """resolver 层：viewer 的 prompt 只注入可见指标（堵草稿/受限泄漏）。"""

    def _build(self, role):
        st = SemanticStore(tenant_id="test-acl-resolver")
        st.add_metric("销售额", expr="SUM(total_amount)", published=True)
        st.add_metric("草稿指标", expr="x", published=False)
        st.add_metric("客单价", expr="SUM(amount)/COUNT(id)", published=True,
                      visible_roles=["editor"])
        from octoever.semantic.resolver import SemanticResolver
        return SemanticResolver(store=st, role=role)

    def test_viewer_resolver_excludes_draft_and_restricted(self):
        resolver = self._build("viewer")
        r = resolver.resolve("本月销售额是多少")
        names = [m.name for m in r.matched_metrics]
        assert "销售额" in names
        assert "草稿指标" not in names
        assert "客单价" not in names

    def test_editor_resolver_sees_draft_but_not_viewer_only(self):
        st = SemanticStore(tenant_id="test-acl-resolver")
        st.add_metric("销售额", expr="SUM(total_amount)", published=True)
        st.add_metric("草稿指标", expr="x", published=False)
        st.add_metric("访客数", expr="COUNT(DISTINCT uid)", published=True,
                      visible_roles=["viewer"])
        from octoever.semantic.resolver import SemanticResolver
        resolver = SemanticResolver(store=st, role="editor")
        r = resolver.resolve("草稿指标的表达式是什么")
        assert [m.name for m in r.matched_metrics] == ["草稿指标"]
        r2 = resolver.resolve("访客数多少")
        assert [m.name for m in r2.matched_metrics] == []  # editor 不在 viewer 白名单

    def test_admin_resolver_sees_everything(self):
        st = SemanticStore(tenant_id="test-acl-resolver")
        st.add_metric("草稿指标", expr="x", published=False)
        st.add_metric("客单价", expr="SUM(x)", published=True, visible_roles=["editor"])
        from octoever.semantic.resolver import SemanticResolver
        resolver = SemanticResolver(store=st, role="admin")
        r = resolver.resolve("客单价草稿指标")
        assert {m.name for m in r.matched_metrics} == {"草稿指标", "客单价"}


class TestDictionaryAcl:
    """API 层：dictionary 按角色过滤（published + visible_to）。"""

    def test_viewer_dict_excludes_editor_restricted_and_draft(self, client, seeded_store):
        _seed(seeded_store)
        d = client("viewer1").get("/api/v1/semantic/dictionary").json()
        names = [m["name"] for m in d["metrics"]]
        assert "销售额" in names
        assert "客单价" not in names      # editor-only 受限
        assert "草稿指标" not in names    # 未发布
        assert d["total"] == 1

    def test_editor_dict_includes_editor_restricted_but_not_draft(self, client, seeded_store):
        # 字典是「已发布」前门：草稿指标 editor 也看不到；但 editor-only 受限指标可见
        _seed(seeded_store)
        d = client("editor1").get("/api/v1/semantic/dictionary").json()
        names = [m["name"] for m in d["metrics"]]
        assert "销售额" in names
        assert "客单价" in names
        assert "草稿指标" not in names
        assert d["total"] == 2

    def test_analyst_dict_excludes_editor_only(self, client, seeded_store):
        _seed(seeded_store)
        d = client("analyst1").get("/api/v1/semantic/dictionary").json()
        names = [m["name"] for m in d["metrics"]]
        assert "客单价" not in names
        assert "销售额" in names
