"""爬虫删源联动 DROP 落库表（B5-A③）——默认关 crawl_drop_table_on_source_delete。

A③ 语义：删除采集源时，若源产出去向 mode==db（确实写业务表）且全局开关开启 → DROP 该源实际
写入的目标表（表名/引擎与落库路径完全同源）。护栏：mode 非 db / 目标表不存在 / 平台数据源已被删
（绝不回退默认库 drop 同名表）/ 引擎不可达 → 跳过，删源本身不受影响（drop 失败仅降级记录）。

测试分两层：
- helper 级 drop_source_target_table（内联 sqlite conn 直写外部库，不碰 meta）覆盖返回矩阵；
- 端点级 DELETE /crawl/sources/{id}：验证开关 off→表保留、on→表被 drop（真正的接线证明）。
meta 库由 conftest 重定向到临时 SQLite；此处补回 default 租户行（datasource_gone 判定读
Tenant.config）。
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from octoever.config import settings
from octoever.crawl.persist import drop_source_target_table
from octoever.main import app

STORE = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库（autouse），此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-drop-table"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("drop_editor", "Editor@12345", "default", role="editor")


def _tok(user: str):
    from octoever.auth.jwt_handler import create_token
    return create_token(user, "default", {"drop_editor": "editor"}[user])


def _client(user: str):
    return TestClient(app, headers={"Authorization": f"Bearer {_tok(user)}"})


def _seed_table(db_file) -> None:
    """在临时 sqlite 建一张将被 drop 的目标表。"""
    with create_engine(f"sqlite:///{db_file}").begin() as conn:
        conn.execute(sa.text("CREATE TABLE ext_tbl (source_ref TEXT, title TEXT)"))


def _tables(db_file) -> set[str]:
    return set(sa.inspect(create_engine(f"sqlite:///{db_file}")).get_table_names())


def _source_body(db_file: str, *, mode: str = "db", **over) -> dict:
    """带内联 sqlite conn 产出去向的源体（list_page，公开种子不触发 SSRF 拦截）。"""
    item = {
        "name": "删除联动源", "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "fields": ["title", "url"],
        "output": {
            "mode": mode,
            "target_table": "ext_tbl",
            "conflict_strategy": "skip",
            "conn": {"db_type": "sqlite", "db_name": db_file},
        },
    }
    item.update(over)
    return item


def _create_draft(db_file: str, **over) -> str:
    c = _client("drop_editor")
    r = c.post("/api/v1/crawl/sources", json=_source_body(str(db_file), **over))
    assert r.status_code == 200, r.text
    return r.json()["id"]


# ───────────────────────── helper 级：drop_source_target_table ─────────────────────────

class TestDropHelper:
    def test_drops_inline_db_target_table(self, tmp_path):
        """mode=db + 内联 sqlite conn：目标表存在 → DROP，返回 dropped=True。"""
        db_file = tmp_path / "drop.db"
        _seed_table(db_file)
        source = {"id": "cs_drop", "output": {
            "mode": "db", "target_table": "ext_tbl",
            "conn": {"db_type": "sqlite", "db_name": str(db_file)},
        }}
        assert drop_source_target_table(STORE, source) == {
            "dropped": True, "table": "ext_tbl", "reason": ""}
        assert "ext_tbl" not in _tables(db_file)

    def test_non_db_mode_skips(self, tmp_path):
        """mode=none/file 不产生业务表 → 跳过（删源不该碰任何库表）。"""
        db_file = tmp_path / "skip.db"
        _seed_table(db_file)
        for mode in ("none", "file"):
            source = {"id": "cs_skip", "output": {
                "mode": mode, "target_table": "ext_tbl",
                "conn": {"db_type": "sqlite", "db_name": str(db_file)},
            }}
            res = drop_source_target_table(STORE, source)
            assert res["dropped"] is False and res["reason"] == "mode_not_db"
        assert "ext_tbl" in _tables(db_file)  # 未被误删

    def test_missing_table_is_noop(self, tmp_path):
        """目标表不存在（未落库过 / 已手动删）→ 空操作返回，不报错。"""
        db_file = tmp_path / "never.db"
        source = {"id": "cs_new", "output": {
            "mode": "db", "target_table": "ext_tbl",
            "conn": {"db_type": "sqlite", "db_name": str(db_file)},
        }}
        assert drop_source_target_table(STORE, source)["reason"] == "table_not_exists"

    def test_gone_platform_datasource_never_falls_back_to_default(self):
        """显式平台 datasource_id 已被删 → 跳过（get_connector 会回退默认库，同名表可能属他库）。"""
        source = {"id": "cs_ds", "output": {
            "mode": "db", "target_table": "ext_tbl",
            "datasource_id": "ds_0123456789ab",  # 不存在 → get_datasource_store().get 返 None
        }}
        assert drop_source_target_table(STORE, source)["reason"] == "datasource_gone"


# ───────────────────────── 端点级：DELETE /sources/{id} 接线 ─────────────────────────

class TestDeleteSourceDropsTable:
    def test_toggle_off_keeps_table(self, tmp_path, _users):
        """开关默认关：删源 → 表保留（A③ 默认不破坏）。"""
        db_file = tmp_path / "keep.db"
        _seed_table(db_file)
        src_id = _create_draft(db_file)
        assert settings.crawl_drop_table_on_source_delete is False  # 默认关
        r = _client("drop_editor").delete(f"/api/v1/crawl/sources/{src_id}")
        assert r.status_code == 200
        assert "ext_tbl" in _tables(db_file)

    def test_toggle_on_drops_table(self, tmp_path, _users, monkeypatch):
        """开关开启 + mode=db 源：删源联动 DROP 该源目标表。"""
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_drop_table_on_source_delete", True)
        db_file = tmp_path / "drop_api.db"
        _seed_table(db_file)
        src_id = _create_draft(db_file)
        r = _client("drop_editor").delete(f"/api/v1/crawl/sources/{src_id}")
        assert r.status_code == 200
        assert r.json()["status"] == "deleted"
        assert "ext_tbl" not in _tables(db_file)

    def test_toggle_on_but_non_db_source_keeps_table(self, tmp_path, _users, monkeypatch):
        """开关开启但源 mode=file（不落业务表）→ drop 跳过，表不动（护栏仍生效）。"""
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_drop_table_on_source_delete", True)
        db_file = tmp_path / "skip_api.db"
        _seed_table(db_file)
        src_id = _create_draft(db_file, mode="file")
        r = _client("drop_editor").delete(f"/api/v1/crawl/sources/{src_id}")
        assert r.status_code == 200
        assert "ext_tbl" in _tables(db_file)
