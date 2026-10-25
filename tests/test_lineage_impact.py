"""血缘影响面（`lineage_impact`）测试 —— 删除数据源 / 停用表之前的那个决策点。

口径（写进用例是为了不被"顺手改宽松"）：

- 一条边两端**各归各的数据源**：上游侧算 `out_*`（删了断下游），下游侧算 `in_*`（删了断生产）；
- `crawl:` / `file:` **不归属任何数据源**，但**可以作为对端**被数进 `out_tables` / `in_tables`
  —— 删表之后那条文件也就没人生产了，这正是不该漏掉的那部分；
- 两端同属一个库（库内派生）时两侧都计，但 `stale` 只计一次；
- 图是**作业自己声明的**，所以空结果只说明"没有已登记的血缘"，⛔ 不等于安全。

⚠️ 这里不做「从 SQL 推断」的用例：v1 明确不解析 SQL，那种断言只会把误报焊成契约。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from octoever.admin import lineage as lin
from octoever.main import app
from octoever.models.base import get_meta_session
from octoever.models.catalog import DataLineageEdge
from octoever.models.core import Tenant

_URL = "/api/v1/admin/catalog/impact"


def _seed_tenant(tenant_id: str = "default") -> None:
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
        session.commit()
    finally:
        session.close()


def _mark_stale(*task_ids: str) -> None:
    """直接把边标成 stale（模拟"上游表已不在"），⛔ 不走删除。"""
    session = get_meta_session()
    try:
        for row in session.query(DataLineageEdge).filter(
                DataLineageEdge.task_id.in_(task_ids)).all():
            row.status = "stale"
        session.commit()
    finally:
        session.close()


class TestImpact:
    def test_上下游各算各的_对端的非资产引用也计入(self):
        _seed_tenant()
        # crawl → dsA: 数据源在生产侧
        lin.record_edge("default", "extraction", "crawl:c1", "asset:dsA:.t1", task_id="t1")
        # dsA → dsB: dsA 的下游、dsB 的上游
        lin.record_edge("default", "extraction", "asset:dsA:.t1", "asset:dsB:.t2", task_id="t2")
        # dsB → file: 文件也是 dsB 的下游（删表后这份文件没人生产）
        lin.record_edge("default", "manual", "asset:dsB:.t2", "file:f1", task_id="t3")

        by = lin.lineage_impact("default")["by_datasource"]

        a = by["dsA"]
        assert (a["out_edges"], a["out_tables"]) == (1, 1)   # 🔴 出到 dsB
        assert (a["in_edges"], a["in_tables"]) == (1, 1)     # 作业 crawl:c1 往里写
        assert a["tasks"] == 2                               # t1 + t2
        assert a["stale"] == 0

        b = by["dsB"]
        assert (b["out_edges"], b["out_tables"]) == (1, 1)   # 🔴 对端是 file: —— 仍是下游
        assert (b["in_edges"], b["in_tables"]) == (1, 1)
        assert b["tasks"] == 2

    def test_租户隔离(self):
        _seed_tenant()
        _seed_tenant("other")
        lin.record_edge("default", "extraction", "asset:dsA:.t1", "asset:dsB:.t2", task_id="t1")
        lin.record_edge("other", "extraction", "asset:dsA:.t1", "asset:dsX:.tx", task_id="t9")

        imp = lin.lineage_impact("default")
        assert imp["scanned_edges"] == 1
        assert "dsX" not in imp["by_datasource"]
        assert imp["by_datasource"]["dsB"]["in_edges"] == 1

    def test_库内派生两侧都计但_stale_只计一次(self):
        _seed_tenant()
        lin.record_edge("default", "extraction", "asset:dsA:.a", "asset:dsA:.b", task_id="t1")
        _mark_stale("t1")

        a = lin.lineage_impact("default")["by_datasource"]["dsA"]
        assert (a["out_edges"], a["in_edges"]) == (1, 1)
        assert a["tasks"] == 1
        assert a["stale"] == 1          # 🔴 不是 2：一条边只失效一次

    def test_两端都不是资产引用时完全不进口径(self):
        _seed_tenant()
        lin.record_edge("default", "extraction", "crawl:c1", "file:f1", task_id="t1")
        imp = lin.lineage_impact("default")
        assert imp == {"by_datasource": {}, "scanned_edges": 0}


class TestApi:
    @pytest.fixture
    def client(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-lineage-impact"
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore

        UserStore().create("admin", "Admin@12345", "default", role="admin")
        token = create_token("admin", "default", "admin")
        return TestClient(app, headers={"Authorization": f"Bearer {token}"})

    def test_端点返回与直接调用一致(self, client):
        _seed_tenant()
        lin.record_edge("default", "extraction", "crawl:c1", "asset:dsA:.t1", task_id="t1")

        r = client.get(_URL)
        assert r.status_code == 200
        assert r.json() == lin.lineage_impact("default")
        assert r.json()["by_datasource"]["dsA"]["in_edges"] == 1


# ---------------------------------------------------------------- 变异

MUTATIONS = [
    ("MI1 影响面去掉租户过滤（把别人的边算进本租户的删除影响）",
     "src/octoever/admin/lineage.py",
     ("                .filter(DataLineageEdge.tenant_id == tenant_id,\n"
      "                        or_(DataLineageEdge.from_ref.like(_ASSET_PREFIX + \"%\"),"),
     ("                .filter(\n"
      "                        or_(DataLineageEdge.from_ref.like(_ASSET_PREFIX + \"%\"),"),
     "tests/test_lineage_impact.py::TestImpact::test_租户隔离"),

    ("MI2 上下游弄反（删库时把「往它写」当成「吃它的」）",
     "src/octoever/admin/lineage.py",
     ("        if src:\n"
      "            b = _b(src)\n"
      "            b[\"out_edges\"] += 1"),
     ("        if src:\n"
      "            b = _b(src)\n"
      "            b[\"in_edges\"] += 1"),
     "tests/test_lineage_impact.py::TestImpact::test_上下游各算各的_对端的非资产引用也计入"),

    ("MI3 只认 asset→asset 的边（漏掉 crawl 生产 / file 消费的那一半）",
     "src/octoever/admin/lineage.py",
     "                        or_(DataLineageEdge.from_ref.like(_ASSET_PREFIX + \"%\"),\n"
     "                            DataLineageEdge.to_ref.like(_ASSET_PREFIX + \"%\")))",
     "                        or_(DataLineageEdge.from_ref.like(_ASSET_PREFIX + \"%\"),\n"
     "                            DataLineageEdge.to_ref.like(_ASSET_PREFIX + \"%\"))\n"
     "                        & DataLineageEdge.from_ref.like(_ASSET_PREFIX + \"%\")\n"
     "                        & DataLineageEdge.to_ref.like(_ASSET_PREFIX + \"%\"))",
     "tests/test_lineage_impact.py::TestImpact::test_上下游各算各的_对端的非资产引用也计入"),
]
