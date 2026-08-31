"""爬虫落库接线测试 —— datasource_id 落指定库 + 自动注册 + schema 索引。"""

import asyncio
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.extraction.engine_persist import _ensure_crawl_landing_queryable, _save_results_to_db


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _emit(*a):
    pass


def _stub_store(results):
    """最小 ExtractionStore 替身：get_config None、get_results 返回给定结果。"""
    return SimpleNamespace(
        get_config=lambda cid: None,
        get_results=lambda task_id, status="", limit=50: list(results),
        update_result=lambda *a, **k: True,
        update_task=lambda *a, **k: None,
    )


def _crawl_task(**exec_over):
    exec_s = {"target_table": "crawl_cases", "conflict_strategy": "overwrite", **exec_over}
    return SimpleNamespace(
        id="t_crawl_1", config_id="", source={"type": "crawl", "crawl_source_id": "cs_1"},
        exec_settings=exec_s,
    )


_RESULTS = [{
    "id": "r1", "index": 0, "source_ref": "crawl:https://example.com/a",
    "source_content": "原始内容", "extracted": {"title": "标题A", "date": "2026-08-29"},
    "confidence": {}, "model_name": "test-model", "duration_ms": 10,
    "status": "success", "error": "", "created_at": "2026-08-29 10:00:00",
}]


class TestPersistDatasourceId:
    async def _persist(self, tmp_path, task, monkeypatch, records=None, link=None):
        engine = create_engine(f"sqlite:///{tmp_path}/land.db")
        calls = {}

        def fake_connector(tid, datasource_id=None):
            calls["datasource_id"] = datasource_id
            return SimpleNamespace(engine=engine)

        from octoever.extraction import engine_persist

        async def fake_landing(tid, datasource_id, target_table, emit_log):
            calls["landing_ds"] = datasource_id

        # B9：落库接线受「闭环联动」开关门控；引擎在函数内 `from ..crawl.settings import
        # effective_extraction_link`，monkeypatch 源模块属性即生效。link=None=用默认（关）。
        if link is not None:
            import octoever.crawl.settings as crawl_settings
            monkeypatch.setattr(crawl_settings, "effective_extraction_link", lambda: link)
        monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", fake_landing)
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake_connector)
        saved = await _save_results_to_db(task, _stub_store(records or _RESULTS), _emit, tenant_id="default")
        return saved, engine, calls

    def test_datasource_id_passed_to_connector(self, tmp_path, monkeypatch):
        saved, engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(datasource_id="ds_analysis"), monkeypatch, link=True))
        assert saved == 1
        assert calls["datasource_id"] == "ds_analysis"
        assert calls["landing_ds"] == "ds_analysis"
        rows = engine.connect().execute(sa.text("SELECT source_ref, title FROM crawl_cases")).fetchall()
        assert rows[0][0] == "crawl:https://example.com/a"
        assert rows[0][1] == "标题A"

    def test_no_datasource_id_default(self, tmp_path, monkeypatch):
        saved, engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(), monkeypatch, link=True))
        assert saved == 1
        assert calls["datasource_id"] is None
        assert calls["landing_ds"] is None

    def test_link_off_skips_landing_wiring(self, tmp_path, monkeypatch):
        """B9：开关关（默认独立模式）→ 抽取路径也跳过可查性接线，仅写目标库。"""
        saved, engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(datasource_id="ds_analysis"), monkeypatch, link=False))
        assert saved == 1
        assert calls["datasource_id"] == "ds_analysis"
        assert "landing_ds" not in calls  # 未调用 _ensure_crawl_landing_queryable
        rows = engine.connect().execute(sa.text("SELECT source_ref FROM crawl_cases")).fetchall()
        assert rows[0][0] == "crawl:https://example.com/a"

    def test_link_default_off_skips_landing_wiring(self, tmp_path, monkeypatch):
        """B9：不传开关（环境默认关）→ 与 link=False 同行为，不接线。"""
        saved, _engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(datasource_id="ds_analysis"), monkeypatch))
        assert saved == 1
        assert "landing_ds" not in calls

    def test_overwrite_same_source_ref(self, tmp_path, monkeypatch):
        # 两次落库同一 source_ref → overwrite 覆盖，不新增行
        task = _crawl_task()
        asyncio.run(self._persist(tmp_path, task, monkeypatch))
        results2 = [dict(_RESULTS[0], extracted={"title": "标题B", "date": "2026-08-30"})]
        saved2, _engine, _ = asyncio.run(self._persist(tmp_path, task, monkeypatch, records=results2))
        assert saved2 == 1
        rows = _engine.connect().execute(sa.text("SELECT title FROM crawl_cases")).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "标题B"


# ───────────────────────── _ensure_crawl_landing_queryable ─────────────────────────

class TestLandingQueryable:
    async def _run(self, monkeypatch, *, url, ds_id=None, ensure_raise=False):
        from octoever.api import deps
        from octoever.utils.datasource_store import get_datasource_store

        async def fake_ensure(tid, datasource_id=None, db_name=None, db_names=None):
            calls.append(("ensure", tid, datasource_id))
            if ensure_raise:
                raise RuntimeError("embedding down")

        calls = []
        monkeypatch.setattr("octoever.db.tenant_connector.resolve_tenant_database_url", lambda tid: url)
        monkeypatch.setattr(deps, "ensure_schema_indexed", fake_ensure)
        await _ensure_crawl_landing_queryable("default", ds_id, "crawl_cases", _emit)
        return calls, get_datasource_store().list("default")

    def test_auto_registers_default_db_and_indexes(self, monkeypatch):
        calls, dss = asyncio.run(self._run(monkeypatch, url="mysql+pymysql://u:p@h:3306/mydb"))
        assert len(dss) == 1
        assert dss[0]["db_type"] == "mysql" and dss[0]["db_name"] == "mydb"
        assert calls == [("ensure", "default", None)]

    def test_no_duplicate_register(self, monkeypatch):
        from octoever.utils.datasource_store import get_datasource_store
        get_datasource_store().create("default", {
            "name": "已有", "db_type": "mysql", "host": "h", "port": "3306",
            "user": "u", "pass": "p", "db_name": "mydb",
        })
        calls, dss = asyncio.run(self._run(monkeypatch, url="mysql+pymysql://u:p@h:3306/mydb"))
        assert len(dss) == 1  # 未新增
        assert calls == [("ensure", "default", None)]

    def test_specified_datasource_no_auto_register(self, monkeypatch):
        from octoever.utils.datasource_store import get_datasource_store
        created = get_datasource_store().create("default", {
            "name": "分析库", "db_type": "mysql", "host": "h2", "port": "3306",
            "user": "u", "pass": "p", "db_name": "anadb",
        })
        assert created
        calls, dss = asyncio.run(self._run(monkeypatch, url="", ds_id=created["id"]))
        assert calls == [("ensure", "default", created["id"])]  # 指定数据源 → 直接索引
        assert len(dss) == 1  # 未自动注册默认库（url 为空本就无默认库可注册）

    def test_missing_datasource_falls_back_and_registers(self, monkeypatch):
        calls, dss = asyncio.run(self._run(monkeypatch, url="sqlite:///data/dev.db", ds_id="ds_gone"))
        assert len(dss) == 1
        assert dss[0]["db_type"] == "sqlite"
        assert calls == [("ensure", "default", None)]  # 回退默认库

    def test_ensure_failure_swallowed(self, monkeypatch):
        calls, _ = asyncio.run(self._run(monkeypatch, url="", ensure_raise=True))
        # ensure 被调用（先记录再抛）→ 异常被 try/except 吞掉，不冒泡
        assert calls == [("ensure", "default", None)]
