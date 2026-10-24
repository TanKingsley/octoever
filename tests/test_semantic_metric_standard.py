"""口径治理（P1a）测试 —— `owner` / `version` 三腿落地 + 指标体检。

红线（`docs/archive/data-governance-product-design.md` §6）：
- 两个字段是**台账**，⛔ 不进提示词（`_build_prompt` 输出逐字节不变）；
- 空串与 NULL 同义（“没填”只有一种表示）；
- `ensure_*` 是 create_all 模式下唯一生效的加列路径，必须幂等；
- lint **只报告、⛔ 不阻断发布**；表范围白名单为空 ⇒ 不报 `table_out_of_scope`。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.models.base import get_meta_session
from octoever.models.semantic import SemanticMetric as SMModel
from octoever.semantic.resolver import ResolveResult, SemanticResolver
from octoever.semantic.store import Metric, SemanticStore, get_semantic_store

TENANT = "test-standard"


@pytest.fixture
def store():
    return SemanticStore(tenant_id=TENANT)


# ---- 存储层 ----

class TestStoreColumns:
    def test_roundtrip_and_to_dict(self, store):
        m = store.add_metric("毛利率", expr="SUM(a)/SUM(b)", default_table="orders",
                             owner="数据组", version="v1.2")
        assert m.owner == "数据组" and m.version == "v1.2"
        d = m.to_dict()
        assert d["owner"] == "数据组" and d["version"] == "v1.2"

        # 重新加载（真 ORM 列，不是内存对象）
        s2 = SemanticStore(tenant_id=TENANT)
        s2._ensure_loaded()
        got = [x for x in s2.metrics if x.id == m.id][0]
        assert got.owner == "数据组" and got.version == "v1.2"

    def test_empty_string_is_null(self, store):
        """空串归一为 NULL：⛔ 不要落成 ''（否则「没填」有两种表示）。"""
        m = store.add_metric("空责任", expr="1", owner="", version="")
        session = get_meta_session()
        try:
            row = session.query(SMModel).filter(SMModel.id == m.id).first()
            assert row.owner is None and row.version is None
        finally:
            session.close()

    def test_update_and_clear(self, store):
        m = store.add_metric("可改", expr="1", owner="甲", version="v1")
        store.update_metric(m.id, owner="乙", version="v2")
        s2 = SemanticStore(tenant_id=TENANT)
        s2._ensure_loaded()
        got = [x for x in s2.metrics if x.id == m.id][0]
        assert got.owner == "乙" and got.version == "v2"

        store.update_metric(m.id, owner="", version="")
        session = get_meta_session()
        try:
            row = session.query(SMModel).filter(SMModel.id == m.id).first()
            assert row.owner is None and row.version is None, "清除必须落成 NULL，⛔ 不是空串"
        finally:
            session.close()
        s3 = SemanticStore(tenant_id=TENANT)
        s3._ensure_loaded()
        got = [x for x in s3.metrics if x.id == m.id][0]
        assert got.owner == "" and got.version == ""

    def test_legacy_null_row_loads_as_empty(self):
        """老行（NULL）读出来是空串，不是 None、也不报错。"""
        m = SemanticStore(tenant_id=TENANT).add_metric("老行", expr="1")
        session = get_meta_session()
        try:
            session.query(SMModel).filter(SMModel.id == m.id).update(
                {SMModel.owner: None, SMModel.version: None})
            session.commit()
        finally:
            session.close()
        s = SemanticStore(tenant_id=TENANT)
        s._ensure_loaded()
        got = [x for x in s.metrics if x.id == m.id][0]
        assert got.owner == "" and got.version == ""


class TestPromptUnchanged:
    def test_build_prompt_byte_identical(self):
        """字段填满也不许多一个字 —— `_build_prompt` 是白名单。"""
        m = Metric(id="abcdef12", name="毛利率", expr="(rev-cost)/rev*100",
                   default_table="orders", default_filter="status='completed'",
                   owner="数据组", version="v9.9")
        r = SemanticResolver(store=SemanticStore(tenant_id=TENANT), tenant_id=TENANT)
        out = r._build_prompt(ResolveResult(matched_metrics=[m]))
        assert out == (
            "## 语义上下文（已匹配的业务定义，优先使用）\n"
            "\n"
            "### 匹配的业务指标\n"
            "- **毛利率**：表达式 `(rev-cost)/rev*100`\n"
            "  默认表: `orders`\n"
            "  默认过滤: `status='completed'`\n"
            "\n"
            "**注意**：如果上述定义中的列名不存在于 Schema，请忽略该条定义。"
        )
        assert "数据组" not in out and "v9.9" not in out


# ---- 三腿：ensure_* ----

class TestEnsureColumns:
    def test_legacy_table_gets_columns_idempotently(self, tmp_path):
        from sqlalchemy import create_engine, inspect, text

        from octoever.models.semantic import ensure_semantic_metric_standard_columns

        eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
        with eng.connect() as conn:
            conn.execute(text(
                "CREATE TABLE semantic_metrics (id VARCHAR(8) PRIMARY KEY, tenant_id VARCHAR(64))"))
            conn.commit()

        added = ensure_semantic_metric_standard_columns(eng)
        assert sorted(added) == ["semantic_metrics.owner", "semantic_metrics.version"]
        cols = {c["name"] for c in inspect(eng).get_columns("semantic_metrics")}
        assert {"owner", "version"} <= cols

        # 幂等：第二遍一条也不加（不抛 "duplicate column"）
        assert ensure_semantic_metric_standard_columns(eng) == []


# ---- 接口 ----

class TestApi:
    @pytest.fixture
    def client(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-standard-tests"
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore

        UserStore().create("std_analyst", "Std@12345", "default", role="analyst")
        token = create_token("std_analyst", "default", "analyst")
        return TestClient(app, headers={"Authorization": f"Bearer {token}"})

    @pytest.fixture(autouse=True)
    def _fresh_store(self):
        st = get_semantic_store("default")
        st._loaded = False
        st.terms, st.metrics, st.relations = [], [], []
        st.term_folders, st.metric_folders = [], []

    def test_create_update_and_dictionary(self, client):
        r = client.post("/api/v1/semantic/metrics", json={
            "name": "立案数", "expr": "COUNT(*)", "default_table": "cases",
            "definition": "当期立案的案件数", "published": True,
            "owner": "法制支队", "version": "v1.0",
        })
        assert r.status_code == 200, r.text
        mid = r.json()["id"]
        assert r.json()["owner"] == "法制支队"

        d = client.get("/api/v1/semantic/dictionary").json()
        item = [m for m in d["metrics"] if m["id"] == mid][0]
        assert item["owner"] == "法制支队" and item["version"] == "v1.0"

        r = client.put(f"/api/v1/semantic/metrics/{mid}", json={"owner": "", "version": "v1.1"})
        assert r.status_code == 200
        assert r.json()["owner"] == "" and r.json()["version"] == "v1.1"

    def test_lint_rules(self, client):
        ok = {"expr": "SUM(amount)", "default_table": "orders", "definition": "口径",
              "published": True, "owner": "数据组", "version": "v1"}
        client.post("/api/v1/semantic/metrics", json={"name": "健康指标", **ok})
        client.post("/api/v1/semantic/metrics", json={"name": "无表达式", "expr": "",
                                                      "published": True})
        client.post("/api/v1/semantic/metrics", json={
            "name": "无默认表", "expr": "amount + 1", "published": True})
        client.post("/api/v1/semantic/metrics", json={
            "name": "坏表达式", "expr": "SUM(", "published": True})
        client.post("/api/v1/semantic/metrics", json={
            "name": "草稿", "expr": "", "published": False})

        body = client.get("/api/v1/semantic/lint").json()
        codes = {(i["name"], i["code"]) for i in body["items"]}
        assert ("健康指标", "no_owner") not in codes and ("健康指标", "no_definition") not in codes
        assert ("无表达式", "no_expr") in codes
        assert ("无默认表", "no_table") in codes
        assert ("坏表达式", "bad_expr") in codes
        assert ("无表达式", "no_owner") in codes
        # 草稿完全不参与（⛔ 不给草稿派「不合规」）
        assert not any(i["name"] == "草稿" for i in body["items"])
        # 表范围白名单为空 ⇒ **不报**越界（空 = 全部表，不是「全部越界」）
        assert not any(i["code"] == "table_out_of_scope" for i in body["items"])

    def test_lint_reports_out_of_scope(self, client):
        from octoever.models.base import get_meta_session
        from octoever.models.core import Tenant
        from octoever.utils.datasource_store import get_datasource_store

        session = get_meta_session()
        try:
            if session.query(Tenant).filter(Tenant.tenant_id == "default").first() is None:
                session.add(Tenant(tenant_id="default", name="default", database_url=""))
                session.commit()
        finally:
            session.close()

        created = get_datasource_store().create("default", {
            "name": "范围源", "db_type": "sqlite", "db_name": "x.db"})
        get_datasource_store().set_table_scope("default", created["id"], "x.db", ["users"])
        client.post("/api/v1/semantic/metrics", json={
            "name": "越界指标", "expr": "COUNT(*)", "default_table": "orders",
            "definition": "x", "owner": "x", "published": True})

        body = client.get("/api/v1/semantic/lint").json()
        hit = [i for i in body["items"] if i["code"] == "table_out_of_scope"]
        assert any(i["name"] == "越界指标" for i in hit)

    def test_owner_options_are_tenant_scoped(self, client):
        """责任人候选 = 本空间用户名；⛔ 不跨空间。只是候选项，接口不校验手填。"""
        from octoever.auth.user_store import UserStore
        UserStore().create("std_owner_in", "Std@12345", "default")
        UserStore().create("std_owner_out", "Std@12345", "other-tenant")

        r = client.get("/api/v1/semantic/owners")
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert "std_owner_in" in items
        assert "std_owner_out" not in items
        assert all(isinstance(x, str) and x for x in items)

    def test_owner_options_requires_permission(self):
        c = TestClient(app)
        assert c.get("/api/v1/semantic/owners").status_code in (401, 403)

    def test_lint_requires_permission(self):
        c = TestClient(app)
        assert c.get("/api/v1/semantic/lint").status_code in (401, 403)

    def test_lint_is_read_only(self, client):
        client.post("/api/v1/semantic/metrics", json={
            "name": "只读检查", "expr": "1", "published": True})
        before = len(client.get("/api/v1/semantic").json()["metrics"])
        client.get("/api/v1/semantic/lint")
        after = len(client.get("/api/v1/semantic").json()["metrics"])
        assert before == after
