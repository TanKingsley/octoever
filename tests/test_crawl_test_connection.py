"""采集源「自定义连接」测试连接端点 —— POST /crawl/sources/test-connection。

- 权限：editor+（保存/改 conn 同写面 —— editor 本就能配该 conn 并让引擎真实直写，预检不新增越权面）；
- 校验：conn.db_type 白名单外/空 → 400；db_name（库名 / sqlite 文件路径）必填 → 400；
- 真实探针：sqlite 目标文件不存在时 SELECT 1 会建 0 字节文件 → 探完删除（不留副作用）；
- 存量口令兜底：source_id 命中且存量 conn 同 db_type 时，pass 空（API 脱敏回传）用存量口令真连，不改存储；
- 失败口径：HTTP 200 + ok=False + error/hint（与 admin test_db_connection 同风格）。
"""

import pytest
from fastapi.testclient import TestClient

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
    _config.settings.jwt_secret = "test-secret-for-conn-tests"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("conn_editor", "Editor@12345", "default", role="editor")
    UserStore().create("conn_viewer", "Viewer@12345", "default", role="viewer")


def _tok(user, role):
    from octoever.auth.jwt_handler import create_token
    return create_token(user, "default", role)


def _client(user, role):
    return TestClient(app, headers={"Authorization": f"Bearer {_tok(user, role)}"})


def _conn(**over):
    item = {"db_type": "mysql", "host": "db.example.com", "port": "3306",
            "user": "app", "pass": "", "db_name": "warehouse"}
    item.update(over)
    return item


def _stored_source(sid):
    from octoever.crawl.source_store import get_crawl_source_store
    return get_crawl_source_store().get(STORE, sid)


def _mk_source(**output_over):
    from octoever.crawl.source_store import get_crawl_source_store
    out = {"mode": "db", "target_table": "out_tbl", "conflict_strategy": "skip",
           "conn": {"db_type": "mysql", "host": "db.example.com", "port": "3306",
                    "user": "app", "pass": "s3cret", "db_name": "warehouse"}}
    out.update(output_over)
    item = {
        "name": "直写外部源", "type": "list_page",
        "seeds": ["https://example.com/items"], "allowed_domains": ["example.com"],
        "output": out,
    }
    return get_crawl_source_store().create(STORE, item, "creator")


class TestSourceTestConnection:
    def test_requires_editor_role(self, _users):
        """viewer 与匿名不可测连接（连通性预检与保存 conn 同权限面）。"""
        body = {"source_id": "", "conn": _conn()}
        assert _client("conn_viewer", "viewer").post(
            "/api/v1/crawl/sources/test-connection", json=body).status_code == 403
        assert TestClient(app).post(
            "/api/v1/crawl/sources/test-connection", json=body).status_code in (401, 403)

    def test_400_when_db_type_missing_or_unsupported(self, _users):
        c = _client("conn_editor", "editor")
        assert c.post("/api/v1/crawl/sources/test-connection", json={"conn": _conn(db_type="")}).status_code == 400
        assert c.post("/api/v1/crawl/sources/test-connection", json={"conn": _conn(db_type="oracle")}).status_code == 400
        assert c.post("/api/v1/crawl/sources/test-connection", json={}).status_code == 400  # 无 conn

    def test_400_when_db_name_empty(self, _users):
        c = _client("conn_editor", "editor")
        assert c.post("/api/v1/crawl/sources/test-connection",
                      json={"conn": _conn(db_name="")}).status_code == 400
        assert c.post("/api/v1/crawl/sources/test-connection",
                      json={"conn": _conn(db_type="sqlite", db_name="")}).status_code == 400

    def test_sqlite_ok_and_no_leftover_file(self, _users, tmp_path):
        """sqlite 目标文件不存在：SELECT 1 建临时文件 → 探完删除；成功消息带 ms + 目标标签。"""
        target = tmp_path / "probe_conn.db"
        assert not target.exists()
        r = _client("conn_editor", "editor").post("/api/v1/crawl/sources/test-connection", json={
            "source_id": "", "conn": _conn(db_type="sqlite", db_name=str(target)),
        })
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert isinstance(body["ms"], int) and body["ms"] >= 0
        assert "连接成功" in body["message"] and "SQLite" in body["message"]
        assert not target.exists()  # 无副作用：不留 0 字节空文件

    def test_sqlite_dir_missing_reports_error(self, _users, tmp_path):
        """目录不存在 → 可读错误（ok False + hint），不 500。"""
        bad = tmp_path / "no_such_dir" / "probe.db"
        r = _client("conn_editor", "editor").post("/api/v1/crawl/sources/test-connection", json={
            "source_id": "", "conn": _conn(db_type="sqlite", db_name=str(bad)),
        })
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False
        assert body["error"] and body["hint"]

    def test_unreachable_mysql_reports_error_not_500(self, _users):
        """真实 TCP 连不上（本机 1 端口必然拒绝）→ ok False + error/hint，HTTP 仍 200。"""
        r = _client("conn_editor", "editor").post("/api/v1/crawl/sources/test-connection", json={
            "source_id": "", "conn": _conn(host="127.0.0.1", port="1", db_name="none", user="x", **{"pass": "y"}),
        })
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False
        assert body["error"] and body["hint"]

    def test_empty_pass_backfills_stored_password(self, _users, monkeypatch):
        """编辑态 pass 恒空回传：source_id 命中且同 db_type → 用存量口令真连（不改存储）。"""
        seen = {}

        def fake_probe(conn):
            seen["conn"] = conn
            return True, 12, "", ""

        import octoever.crawl.routes as _routes
        monkeypatch.setattr(_routes, "_probe_output_conn", fake_probe)
        src = _mk_source()  # 存量 conn.pass = "s3cret"
        c = _client("conn_editor", "editor")
        r = c.post("/api/v1/crawl/sources/test-connection", json={
            "source_id": src["id"],
            "conn": _conn(**{"pass": ""}),  # API 脱敏回显形态
        })
        assert r.status_code == 200
        assert r.json()["ok"] is True
        assert seen["conn"]["pass"] == "s3cret"     # 已回填存量口令
        assert _stored_source(src["id"])["output"]["conn"]["pass"] == "s3cret"  # 存储未被改写

    def test_no_backfill_without_source_id_or_type_mismatch(self, _users, monkeypatch):
        """无 source_id（新源未保存）/ 存量 db_type 不一致 → pass 保持空直连。"""
        seen = []

        def fake_probe(conn):
            seen.append(conn)
            return True, 3, "", ""

        import octoever.crawl.routes as _routes
        monkeypatch.setattr(_routes, "_probe_output_conn", fake_probe)
        c = _client("conn_editor", "editor")
        # 新源（未保存，无 source_id）
        r = c.post("/api/v1/crawl/sources/test-connection", json={"conn": _conn()})
        assert r.status_code == 200 and r.json()["ok"] is True
        # 存量源但测试不同 db_type（切去测试 sqlite）→ 不挪用 mysql 口令
        src = _mk_source()
        r2 = c.post("/api/v1/crawl/sources/test-connection", json={
            "source_id": src["id"],
            "conn": _conn(db_type="sqlite", db_name="/tmp/whatever.db", **{"pass": ""}),
        })
        assert r2.status_code == 200 and r2.json()["ok"] is True
        assert seen[0]["pass"] == "" and seen[1]["pass"] == ""
