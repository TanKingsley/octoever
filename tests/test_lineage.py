"""任务级血缘（批 1-2）测试 —— 写作幂等、stale 只标不删、BFS 截断与方向。

对应 `docs/archive/platform-capability-batch1-design.md` §2.6：

- 同任务重复跑 → 边数不变、`updated_at` 变；
- 上游表消失 → 边仍在且 `status=stale`（⛔ 不删行）；
- 上下游各能按 depth 截断（`truncated` 如实上报）。

⚠️ 本轮**只测"声明的事实"**：v1 不做 SQL 解析，所以这里也没有"从 SQL 推边"的用例 ——
那种断言只会把误报焊成契约。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from octoever.admin import lineage as lin
from octoever.admin.asset_catalog import list_assets, update_asset, upsert_assets
from octoever.db.connector import TableInfo
from octoever.main import app
from octoever.models.base import get_meta_session
from octoever.models.catalog import DataLineageEdge
from octoever.models.core import Tenant

_URL = "/api/v1/admin/catalog/assets/{}/lineage"


def _seed_tenant(tenant_id: str = "default") -> None:
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=tenant_id, name=tenant_id, database_url=""))
        session.commit()
    finally:
        session.close()


def _tables(*names: str) -> list[TableInfo]:
    return [TableInfo(name=n, columns=[], foreign_keys=[], comment="", is_view=False)
            for n in names]


def _edge_count(tenant_id: str = "default") -> int:
    session = get_meta_session()
    try:
        return session.query(DataLineageEdge).filter_by(tenant_id=tenant_id).count()
    finally:
        session.close()


class TestRecordEdge:
    def test_same_task_is_idempotent_and_refreshes_time(self):
        _seed_tenant()
        assert lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1",
                               task_id="task1") is True
        first = _edge_row("task1")
        assert first.status == "active"

        assert lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1",
                               task_id="task1", run_id="run2") is True
        assert _edge_count() == 1                          # 🔴 不新增边
        second = _edge_row("task1")
        assert second.updated_at >= first.updated_at
        assert second.run_id == "run2"                     # 最新一次作业覆盖 run_id

    def test_different_task_is_a_different_edge(self):
        _seed_tenant()
        lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1", task_id="t1")
        lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1", task_id="t2")
        assert _edge_count() == 2

    def test_ref_key_is_written_and_heals_a_legacy_row(self):
        """🔴 写入必须带身份哈希；旧行（ref_key 为空）再声明一次要被治好，⛔ 不新增行。

        空 `ref_key` 是唯一索引**管不住**的行：不带哈希写入的话，同一身份会落两行，
        然后第二行与旧行在索引眼里互不相同，谁也不会报错。
        """
        _seed_tenant()
        expect = lin.lineage_ref_key("default", "extraction", "crawl:cs1",
                                     "asset:ds1:.t1", "task1")
        lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1",
                        task_id="task1")
        assert _edge_row("task1").ref_key == expect

        # 模拟回填前的存量行
        session = get_meta_session()
        try:
            session.query(DataLineageEdge).update({"ref_key": ""})
            session.commit()
        finally:
            session.close()

        lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1",
                        task_id="task1")
        assert _edge_count() == 1
        assert _edge_row("task1").ref_key == expect

    def test_replaying_a_stale_edge_reactivates_it(self):
        _seed_tenant()
        lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1", task_id="t1")
        _set_status("stale")
        # 上游又出现了 ⇒ 再声明一次必须回到 active（否则链路永远停在过期态）
        lin.record_edge("default", "extraction", "crawl:cs1", "asset:ds1:.t1", task_id="t1")
        assert _edge_row("t1").status == "active"

    def test_rejects_unknown_kind_and_empty_refs(self):
        _seed_tenant()
        with pytest.raises(ValueError, match="非法边类型"):
            lin.record_edge("default", "sql_parsed", "a", "b")
        with pytest.raises(ValueError, match="两端"):
            lin.record_edge("default", "extraction", "", "asset:ds1:.t1")

    def test_safe_record_never_raises_and_counts(self, monkeypatch):
        calls = {"n": 0}

        class _Fake:
            def labels(self, **_):
                return self

            def inc(self):
                calls["n"] += 1

        monkeypatch.setattr(lin, "_WRITE_FAIL", _Fake())

        def _boom(*a, **k):
            raise RuntimeError("db down")

        monkeypatch.setattr(lin, "record_edge", _boom)
        assert lin.safe_record_edge("default", "extraction", "a", "b") is False
        assert calls["n"] == 1          # 🔴 fail-soft 不等于静默


class TestStale:
    def test_missing_asset_marks_edges_stale_but_keeps_them(self):
        _seed_tenant()
        upsert_assets("default", "ds1", "", _tables("src", "dst"))
        by_name = _assets_by_name()
        src, dst = by_name["src"], by_name["dst"]
        lin.record_edge("default", "extraction", src["ref"], dst["ref"], task_id="t1")

        update_asset("default", dst["id"], {"status": "missing"})
        marked = lin.mark_stale_for_missing_assets("default", "ds1")

        assert marked == 1
        assert _edge_count() == 1                       # 🔴 行没删
        assert _edge_row("t1").status == "stale"

    def test_scoped_to_datasource(self):
        _seed_tenant()
        upsert_assets("default", "ds1", "", _tables("dst"))
        dst = _assets_by_name()["dst"]
        lin.record_edge("default", "extraction", "crawl:c1", dst["ref"], task_id="t1")

        update_asset("default", dst["id"], {"status": "missing"})
        assert lin.mark_stale_for_missing_assets("default", "ds_other") == 0
        assert lin.mark_stale_for_missing_assets("default", "ds1") == 1


class TestGraph:
    def _chain(self):
        """crawl:c1 → B → C"""
        _seed_tenant()
        upsert_assets("default", "ds1", "", _tables("b", "c"))
        b, c = _assets_by_name()["b"], _assets_by_name()["c"]
        lin.record_edge("default", "extraction", "crawl:c1", b["ref"], task_id="t1")
        lin.record_edge("default", "extraction", b["ref"], c["ref"], task_id="t2")
        return b, c

    def test_up_follows_sources(self):
        _, c = self._chain()
        g = lin.lineage_graph("default", c["id"], direction="up", depth=1)
        assert {n["ref"] for n in g["nodes"]} == {c["ref"], _assets_by_name()["b"]["ref"]}
        assert g["truncated"] is False

        deep = lin.lineage_graph("default", c["id"], direction="up", depth=3)
        assert "crawl:c1" in {n["ref"] for n in deep["nodes"]}
        assert deep["nodes"][-1]["depth"] == 2          # 逐层推进，不是全表

    def test_down_follows_consumers(self):
        b, _ = self._chain()
        g = lin.lineage_graph("default", b["id"], direction="down", depth=1)
        refs = {n["ref"] for n in g["nodes"]}
        assert refs == {b["ref"], _assets_by_name()["c"]["ref"]}

    def test_depth_is_clamped(self):
        _, c = self._chain()
        assert lin.lineage_graph("default", c["id"], depth=99)["depth"] == lin.MAX_DEPTH

    def test_truncated_flag_is_truthful(self, monkeypatch):
        b, c = self._chain()
        monkeypatch.setattr(lin, "MAX_EDGES", 1)
        g = lin.lineage_graph("default", c["id"], direction="up", depth=3)
        assert g["truncated"] is True                   # 🔴 界面必须能说"可能不全"

    def test_missing_asset_returns_none(self):
        _seed_tenant()
        assert lin.lineage_graph("default", "nope") is None


class TestSeams:
    """落库接缝：**只有真正写出成功**才留边（失败/空产出都不许留）。"""

    def test_crawl_persist_success_writes_edge(self, tmp_path, monkeypatch):
        from types import SimpleNamespace

        import sqlalchemy as sa
        from sqlalchemy import create_engine

        from octoever.crawl.persist import persist_crawl_results

        _seed_tenant()
        engine = create_engine(f"sqlite:///{tmp_path}/lin.db")
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda tid, datasource_id=None: SimpleNamespace(engine=engine))
        source = {"id": "cs_lin", "name": "源", "output": {"target_table": "crawl_lin"}}
        items = [{"ref": "crawl:https://a", "content": "正文", "_url": "https://a", "_title": "甲"}]

        res = asyncio.run(persist_crawl_results("default", source, items, task_id="77"))
        assert res["saved"] == 1

        edge = _edge_row("cs_lin")          # task_id = 源 id（重跑不新增边）
        assert edge.edge_kind == "crawl_landing"
        assert edge.from_ref == "crawl:cs_lin"
        assert edge.to_ref.endswith(".crawl_lin")
        assert edge.run_id == "77"

    def test_crawl_persist_empty_产出_writes_no_edge(self, tmp_path, monkeypatch):
        from types import SimpleNamespace

        from sqlalchemy import create_engine

        from octoever.crawl.persist import persist_crawl_results

        _seed_tenant()
        engine = create_engine(f"sqlite:///{tmp_path}/lin_empty.db")
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda tid, datasource_id=None: SimpleNamespace(engine=engine))
        source = {"id": "cs_lin2", "name": "源", "output": {"target_table": "crawl_lin2"}}

        asyncio.run(persist_crawl_results("default", source, [], task_id="78"))
        assert _edge_count() == 0           # 🔴 没写出 ⇒ ⛔ 不留边

    def test_extraction_persist_success_writes_edge(self, tmp_path, monkeypatch):
        from types import SimpleNamespace

        from sqlalchemy import create_engine

        from octoever.extraction.engine_persist import _save_results_to_db
        from tests.test_crawl_persist import _crawl_task, _stub_store, _RESULTS

        _seed_tenant()
        engine = create_engine(f"sqlite:///{tmp_path}/lin_ext.db")
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda tid, datasource_id=None: SimpleNamespace(engine=engine))
        monkeypatch.setattr("octoever.extraction.engine_persist._ensure_crawl_landing_queryable",
                            lambda *a, **k: None)

        saved = asyncio.run(_save_results_to_db(
            _crawl_task(), _stub_store(_RESULTS), lambda *a: None, tenant_id="default"))
        assert saved == 1

        edge = _edge_row("t_crawl_1")
        assert edge.edge_kind == "extraction"
        assert edge.from_ref == "crawl:cs_1"
        assert edge.to_ref.endswith(".crawl_cases")

    def test_extraction_persist_no_rows_writes_no_edge(self, tmp_path, monkeypatch):
        from types import SimpleNamespace

        from sqlalchemy import create_engine

        from octoever.extraction.engine_persist import _save_results_to_db
        from tests.test_crawl_persist import _crawl_task, _stub_store

        _seed_tenant()
        engine = create_engine(f"sqlite:///{tmp_path}/lin_ext_empty.db")
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda tid, datasource_id=None: SimpleNamespace(engine=engine))

        saved = asyncio.run(_save_results_to_db(
            _crawl_task(), _stub_store([]), lambda *a: None, tenant_id="default"))
        assert saved == 0
        assert _edge_count() == 0


class TestApi:
    @pytest.fixture
    def client(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-lineage-tests"
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore

        UserStore().create("admin", "Admin@12345", "default", role="admin")
        token = create_token("admin", "default", "admin")
        return TestClient(app, headers={"Authorization": f"Bearer {token}"})

    def test_shape_and_404(self, client):
        _seed_tenant()
        upsert_assets("default", "ds1", "", _tables("dst"))
        asset = _assets_by_name()["dst"]
        lin.record_edge("default", "extraction", "crawl:c1", asset["ref"], task_id="t1")

        body = client.get(_URL.format(asset["id"])).json()
        assert body["root"] == asset["ref"] and body["direction"] == "up"
        assert "crawl:c1" in {n["ref"] for n in body["nodes"]}

        assert client.get(_URL.format("nope")).status_code == 404

    def test_bad_direction_is_400(self, client):
        _seed_tenant()
        upsert_assets("default", "ds1", "", _tables("dst"))
        asset = _assets_by_name()["dst"]
        assert client.get(_URL.format(asset["id"]), params={"direction": "left"}).status_code == 400


# ---------------------------------------------------------------- helpers


def _edge_row(task_id: str) -> DataLineageEdge:
    session = get_meta_session()
    try:
        return (session.query(DataLineageEdge)
                .filter_by(task_id=task_id).one())
    finally:
        session.close()


def _set_status(status: str) -> None:
    session = get_meta_session()
    try:
        for row in session.query(DataLineageEdge).all():
            row.status = status
        session.commit()
    finally:
        session.close()


def _assets_by_name() -> dict[str, dict]:
    return {a["table_name"]: a for a in list_assets("default")["assets"]}


# ── 变异装置（`scripts/mutate.py tests/test_lineage.py`）─────────────────────
#: 🔴 每条都必须**实测红**并逐字节还原；red node 只用本文件里真能红的那条。
MUTATIONS = [
    ("L1 新建边不写 ref_key（空串 ⇒ 唯一索引管不住同一身份）",
     "src/octoever/admin/lineage.py",
     "                task_id=task_id,\n                ref_key=ref_key,",
     "                task_id=task_id,",
     "tests/test_lineage.py::TestRecordEdge::test_ref_key_is_written_and_heals_a_legacy_row"),
    ("L2 命中已有边时不补 ref_key（回填前的旧行永远治不好）",
     "src/octoever/admin/lineage.py",
     "            row.ref_key = ref_key\n",
     "",
     "tests/test_lineage.py::TestRecordEdge::test_ref_key_is_written_and_heals_a_legacy_row"),
]
