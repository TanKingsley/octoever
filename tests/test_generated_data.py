"""「生成数据专用库」（每空间一个）—— 哨兵解析 / 幂等创建 / 联动继承同库。

背景：爬虫/提取未指定数据源时落 `settings.database_url`（业务库），生成表与业务表混在一起。
拍板改为每空间一个专用库；`output.datasource_id == __generated__` 是唯一触发方式。
"""

from __future__ import annotations

import threading
import types

import pytest

from octoever.crawl.persist import resolve_output_datasource_id
from octoever.extraction.engine_persist import _resolve_task_datasource
from octoever.utils import generated_data


class _FakeDSStore:
    def __init__(self, items=None):
        self.items = [dict(i) for i in (items or [])]

    def tenant_write_lock(self, tenant_id):
        return threading.RLock()

    def list(self, tenant_id):
        return [dict(i) for i in self.items]

    def get(self, tenant_id, ds_id):
        return next((dict(i) for i in self.items if i["id"] == ds_id), None)

    def create(self, tenant_id, item):
        new = {"id": f"ds_{len(self.items) + 1}", **item}
        self.items.append(new)
        return dict(new)


class _FakeGStore:
    def __init__(self, rec=None):
        self.rec = dict(rec or {})

    def get(self, tenant_id):
        return dict(self.rec)

    def set(self, tenant_id, *, datasource_id, db_name):
        self.rec = {"datasource_id": datasource_id, "db_name": db_name}
        return True


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    ds_store = _FakeDSStore()
    g_store = _FakeGStore()
    monkeypatch.setattr("octoever.utils.datasource_store.get_datasource_store", lambda: ds_store)
    monkeypatch.setattr("octoever.utils.generated_data_store.get_generated_data_store", lambda: g_store)
    monkeypatch.setattr("octoever.db.tenant_connector.resolve_tenant_database_url",
                        lambda tenant_id: "sqlite:///base.db")
    # SQLite 的"库"= 文件路径：指到 tmp，别在仓库 data/ 下留垃圾
    monkeypatch.setattr(generated_data, "_sqlite_path", lambda tenant_id: str(tmp_path / f"{tenant_id}.db"))
    return ds_store, g_store


# ═══════════════ 哨兵解析 ═══════════════

def test_resolve_empty_and_inline_mean_no_datasource():
    assert resolve_output_datasource_id("default", {}) is None
    assert resolve_output_datasource_id("default", {"datasource_id": ""}) is None
    # 自定义连接（外部 sink）即使写了哨兵也不归属平台数据源
    assert resolve_output_datasource_id(
        "default", {"datasource_id": "__generated__",
                    "conn": {"db_type": "sqlite", "db_name": "x.db"}}) is None


def test_resolve_plain_datasource_passthrough():
    assert resolve_output_datasource_id("default", {"datasource_id": "ds_x"}) == "ds_x"


def test_resolve_generated_without_record_raises(monkeypatch):
    """⛔ 生成库不存在时**不能**回落默认库：回落等于把污染原样写回业务库。"""
    monkeypatch.setattr("octoever.utils.generated_data.generated_datasource_id",
                        lambda tenant_id, create=False: None)
    with pytest.raises(ValueError, match="生成数据专用库"):
        resolve_output_datasource_id("default", {"datasource_id": "__generated__"})


def test_resolve_generated_with_record(monkeypatch):
    monkeypatch.setattr("octoever.utils.generated_data.generated_datasource_id",
                        lambda tenant_id, create=False: "ds_gen")
    assert resolve_output_datasource_id("default", {"datasource_id": "__generated__"}) == "ds_gen"


# ═══════════════ 幂等创建 ═══════════════

def test_ensure_creates_once_then_reuses(fakes):
    ds_store, g_store = fakes
    item = generated_data.ensure_generated_datasource("default")
    assert item["id"] == "ds_1"
    assert item["db_name"].endswith("default.db")
    assert g_store.rec["datasource_id"] == "ds_1"

    again = generated_data.ensure_generated_datasource("default")
    assert again["id"] == "ds_1"
    assert len(ds_store.items) == 1


def test_ensure_adopts_existing_datasource_when_binding_lost(fakes):
    """绑定 JSON 丢了（或上次建到一半崩了）⇒ 按 (名字, 库名) 认领，不重复建源。"""
    ds_store, g_store = fakes
    ds_store.items.append({
        "id": "ds_old", "name": generated_data.GENERATED_DS_NAME,
        "db_name": generated_data._sqlite_path("default"),
    })
    item = generated_data.ensure_generated_datasource("default")
    assert item["id"] == "ds_old"
    assert g_store.rec["datasource_id"] == "ds_old"
    assert len(ds_store.items) == 1


def test_ensure_surfaces_create_failure(monkeypatch, fakes):
    """建库失败必须抛（调用方据此中止落库），⛔ 不能静默返回 None 让写路径回落默认库。"""
    ds_store, g_store = fakes
    monkeypatch.setattr(generated_data, "_create_database",
                        lambda parts, name: (_ for _ in ()).throw(RuntimeError("无建库权限")))
    with pytest.raises(RuntimeError, match="无建库权限"):
        generated_data.ensure_generated_datasource("default")
    # 建库失败 ⇒ 既不该留半截数据源，也不该留绑定
    assert ds_store.items == []
    assert g_store.rec == {}


def test_generated_db_name_is_safe_and_bounded():
    assert generated_data.generated_db_name("default") == "octoever_generated_default"
    assert generated_data.generated_db_name("a/b c") == "octoever_generated_a_b_c"
    assert len(generated_data.generated_db_name("x" * 100)) <= 64


# ═══════════════ 提取结果默认跟落地表同库 ═══════════════

def _patch_source(monkeypatch, output: dict):
    monkeypatch.setattr(
        "octoever.crawl.source_store.get_crawl_source_store",
        lambda: types.SimpleNamespace(get=lambda tenant, sid: {
            "id": sid, "output": output}),
    )


def test_landing_result_inherits_landing_datasource(monkeypatch):
    """🔴 结果表必须跟落地表同库，否则总表视图静默不建（跨库 join 也不可移植）。"""
    _patch_source(monkeypatch, {"mode": "db", "datasource_id": "ds_land"})
    source = {"type": "crawl", "consume_mode": "landing", "crawl_source_ids": ["cs1"]}
    assert _resolve_task_datasource("default", {}, source, True) == "ds_land"


def test_landing_explicit_datasource_wins(monkeypatch):
    _patch_source(monkeypatch, {"mode": "db", "datasource_id": "ds_land"})
    source = {"type": "crawl", "consume_mode": "landing", "crawl_source_ids": ["cs1"]}
    assert _resolve_task_datasource("default", {"datasource_id": "ds_other"}, source, True) == "ds_other"


def test_landing_inherits_generated_sentinel(monkeypatch):
    _patch_source(monkeypatch, {"mode": "db", "datasource_id": "__generated__"})
    monkeypatch.setattr("octoever.utils.generated_data.generated_datasource_id",
                        lambda tenant_id, create=False: "ds_gen")
    source = {"type": "crawl", "consume_mode": "landing", "crawl_source_ids": ["cs1"]}
    assert _resolve_task_datasource("default", {}, source, True) == "ds_gen"


def test_non_landing_uses_generated_when_provisioned(monkeypatch):
    """非联动提取没有落地表可继承：结果默认落生成库（**已开通**时）。

    未开通 ⇒ None（空间默认库），保持加这个功能之前的行为；且此处**绝不建库**。
    """
    _patch_source(monkeypatch, {"mode": "db", "datasource_id": "ds_land"})
    source = {"type": "crawl", "consume_mode": "recrawl", "crawl_source_id": "cs1"}

    monkeypatch.setattr("octoever.utils.generated_data.generated_datasource_id",
                        lambda tenant_id, create=False: None)
    assert _resolve_task_datasource("default", {}, source, False) is None

    calls = []

    def _gen(tenant_id, create=False):
        calls.append(create)
        return "ds_gen"

    monkeypatch.setattr("octoever.utils.generated_data.generated_datasource_id", _gen)
    assert _resolve_task_datasource("default", {}, source, False) == "ds_gen"
    assert calls == [False], "读/落库路径不能顺手建库"


def test_landing_inheritance_does_not_create_generated_db(monkeypatch):
    """读/继承路径绝不建库：生成库被删时抛 ValueError，把任务判失败，⛔ 不空库重建。"""
    _patch_source(monkeypatch, {"mode": "db", "datasource_id": "__generated__"})
    monkeypatch.setattr("octoever.utils.generated_data.generated_datasource_id",
                        lambda tenant_id, create=False: None)
    source = {"type": "crawl", "consume_mode": "landing", "crawl_source_ids": ["cs1"]}
    with pytest.raises(ValueError, match="生成数据专用库"):
        _resolve_task_datasource("default", {}, source, True)


def test_real_store_roundtrip_sqlite(tmp_path, monkeypatch):
    """真 store（meta SQLite）走一遍：建库→注册数据源→记绑定→第二次复用。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    from octoever.utils.datasource_store import get_datasource_store
    from octoever.utils.generated_data_store import get_generated_data_store

    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()

    monkeypatch.setattr("octoever.db.tenant_connector.resolve_tenant_database_url",
                        lambda tid: "sqlite:///base.db")
    monkeypatch.setattr(generated_data, "_sqlite_path",
                        lambda tid: str(tmp_path / "gen" / "default.db"))

    item = generated_data.ensure_generated_datasource("default")
    assert item["db_name"] == str(tmp_path / "gen" / "default.db")
    assert (tmp_path / "gen").is_dir()  # sqlite「建库」= 建父目录（文件由首次连接创建）

    stored = get_datasource_store().get("default", item["id"])
    assert stored is not None and stored["name"] == generated_data.GENERATED_DS_NAME
    assert get_generated_data_store().get("default")["datasource_id"] == item["id"]

    again = generated_data.ensure_generated_datasource("default")
    assert again["id"] == item["id"]
    assert len(get_datasource_store().list("default")) == 1
