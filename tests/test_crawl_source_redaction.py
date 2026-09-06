"""采集源 API 凭据脱敏测试 —— A1：viewer 读不到明文密钥，编辑留空不抹存量凭据。

- 单元：`redact_source_for_api` 剥离 cookies/login/proxy/proxies/敏感请求头，其余配置保留；
- API：viewer GET /sources 与 GET /sources/{id} 不回显任何凭据（store 内部仍含完整配置）；
- 写侧：PUT 带「脱敏后的空值」不覆盖已存凭据；PUT 带新非空值才覆盖（旋转凭据）。
"""

import pytest
from fastapi.testclient import TestClient

from octoever.crawl.redact import redact_source_for_api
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


def _secret_source(**over):
    """带完整凭据的采集源 payload（新建 / 直连 store 用）。"""
    item = {
        "name": "含凭据源",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "fetch": {
            "rate_per_min": 30, "timeout": 15, "retry": 2,
            "proxy": "http://user:pass@proxy.example:8080",
            "proxies": ["http://p1:pass@proxy1.example:80", "http://proxy2.example:80"],
            "cookies": {"sessionid": "abc123"},
            "login": {"url": "https://example.com/login",
                      "form": {"username": "u", "password": "p"}},
            "headers": {"Authorization": "Bearer tok", "cookie": "sid=1", "X-Trace": "abc"},
            "render": "playwright",
        },
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "to_rag": False,
    }
    item.update(over)
    return item


def _new_secret_source():
    from octoever.crawl.source_store import get_crawl_source_store
    return get_crawl_source_store().create(STORE, _secret_source(), "creator")


def _conn_source(**over):
    """带 output.conn（自定义连接直写）口令的采集源 payload。"""
    item = {
        "name": "外部直写源",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "output": {
            "target_table": "out_tbl", "conflict_strategy": "skip", "mode": "db",
            "conn": {"db_type": "mysql", "host": "db.example.com", "port": "3306",
                     "user": "app", "pass": "s3cret", "db_name": "warehouse"},
        },
    }
    item.update(over)
    return item


def _new_conn_source():
    from octoever.crawl.source_store import get_crawl_source_store
    return get_crawl_source_store().create(STORE, _conn_source(), "creator")


# ───────────────────────── 单元：redact_source_for_api ─────────────────────────

class TestRedactFunction:
    def test_strips_all_fetch_credentials(self):
        out = redact_source_for_api(_secret_source())
        f = out["fetch"]
        assert f["proxy"] == ""
        assert f["proxies"] == []
        assert f["cookies"] == {}
        assert f["login"] == {}
        assert f["headers"] == {"X-Trace": "abc"}  # 敏感头剔除，普通头保留
        assert f["render"] == "playwright"          # 非凭据保留
        assert f["rate_per_min"] == 30

    def test_does_not_mutate_original(self):
        src = _secret_source()
        redact_source_for_api(src)
        assert src["fetch"]["proxy"] == "http://user:pass@proxy.example:8080"
        assert src["fetch"]["cookies"] == {"sessionid": "abc123"}
        assert src["fetch"]["headers"]["Authorization"] == "Bearer tok"

    def test_preserves_non_fetch_config_and_extra_keys(self):
        out = redact_source_for_api(_secret_source())
        assert out["name"] == "含凭据源"
        assert out["seeds"] == ["https://example.com/items"]
        assert out["parse"]["selector"] == "li.item a"
        # 调用方在脱敏后追加的运行时字段也要保留（list_sources 补 run_state/data_source_name）
        out2 = redact_source_for_api({"run_state": "running", **_secret_source()})
        assert out2["run_state"] == "running"

    def test_no_fetch_is_safe(self):
        assert redact_source_for_api({"name": "x", "seeds": []}) == {"name": "x", "seeds": []}

    def test_redacts_output_conn_password_keeps_host(self):
        """output.conn 是 DB 口令 → pass 置空；host/库名/用户保留供编辑回显（防空值回传抹口令）。"""
        src = _conn_source()
        out = redact_source_for_api(src)
        c = out["output"]["conn"]
        assert c["pass"] == ""
        assert c["host"] == "db.example.com"
        assert c["user"] == "app"
        assert c["db_name"] == "warehouse"
        assert c["db_type"] == "mysql"
        # 内部存量仍含明文口令（引擎写库照常用）
        assert src["output"]["conn"]["pass"] == "s3cret"

    def test_no_conn_output_safe(self):
        out = redact_source_for_api({"name": "x", "seeds": [], "output": {"target_table": "t"}})
        assert out["output"] == {"target_table": "t"}

    def test_headers_without_sensitive_kept_as_is(self):
        out = redact_source_for_api({"fetch": {"headers": {"X-Trace": "abc", "X-Env": "prod"}}})
        assert out["fetch"]["headers"] == {"X-Trace": "abc", "X-Env": "prod"}


# ───────────────────────── API：读取侧脱敏 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-redact-tests"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("redact_editor", "Editor@12345", "default", role="editor")
    UserStore().create("redact_viewer", "Viewer@12345", "default", role="viewer")


def _client(user, role):
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, 'default', role)}"})


def _stored_source(sid):
    from octoever.crawl.source_store import get_crawl_source_store
    return get_crawl_source_store().get(STORE, sid)


class TestApiRedaction:
    def test_viewer_list_sources_no_secrets(self, _users):
        _new_secret_source()
        r = _client("redact_viewer", "viewer").get("/api/v1/crawl/sources")
        assert r.status_code == 200
        body = r.json()
        assert len(body) == 1
        f = body[0]["fetch"]
        assert f["proxy"] == ""
        assert f["proxies"] == []
        assert f["cookies"] == {}
        assert f["login"] == {}
        assert f["headers"] == {"X-Trace": "abc"}
        # 内部存量仍含完整凭据（引擎照常能用）
        assert _stored_source(body[0]["id"])["fetch"]["proxy"] == "http://user:pass@proxy.example:8080"

    def test_viewer_get_source_no_secrets(self, _users):
        src = _new_secret_source()
        r = _client("redact_viewer", "viewer").get(f"/api/v1/crawl/sources/{src['id']}")
        assert r.status_code == 200
        f = r.json()["fetch"]
        assert f["cookies"] == {}
        assert f["proxy"] == ""
        assert f["login"] == {}

    def test_editor_reads_redacted_too(self, _users):
        _new_secret_source()
        r = _client("redact_editor", "editor").get("/api/v1/crawl/sources")
        assert r.status_code == 200
        assert r.json()[0]["fetch"]["proxy"] == ""

    def test_create_response_redacted(self, _users):
        r = _client("redact_editor", "editor").post("/api/v1/crawl/sources", json=_secret_source())
        assert r.status_code == 200
        f = r.json()["fetch"]
        assert f["cookies"] == {} and f["proxy"] == "" and f["login"] == {}


# ───────────────────────── 写侧：凭据空值保留 ─────────────────────────

class TestUpdatePreservesSecrets:
    def test_put_empty_secrets_preserves_stored(self, _users):
        src = _new_secret_source()
        payload = {
            "name": "含凭据源", "type": "list_page",
            "seeds": ["https://example.com/items"], "allowed_domains": ["example.com"],
            # 脱敏后前端回传形态：凭据字段全空
            "fetch": {"rate_per_min": 60, "proxy": "", "proxies": [],
                      "cookies": {}, "login": {}, "headers": {}},
        }
        r = _client("redact_editor", "editor").put(f"/api/v1/crawl/sources/{src['id']}", json=payload)
        assert r.status_code == 200
        f = _stored_source(src["id"])["fetch"]
        assert f["rate_per_min"] == 60                       # 非凭据字段正常更新
        assert f["proxy"] == "http://user:pass@proxy.example:8080"
        assert f["proxies"] == ["http://p1:pass@proxy1.example:80", "http://proxy2.example:80"]
        assert f["cookies"] == {"sessionid": "abc123"}
        assert f["login"] == {"url": "https://example.com/login",
                              "form": {"username": "u", "password": "p"}}
        assert f["headers"]["Authorization"] == "Bearer tok"  # 敏感头也保留

    def test_put_non_sensitive_headers_merge_keeps_sensitive(self, _users):
        src = _new_secret_source()
        payload = {
            "name": "含凭据源", "type": "list_page",
            "seeds": ["https://example.com/items"], "allowed_domains": ["example.com"],
            "fetch": {"headers": {"X-Trace": "abc"}},  # 前端回传可见的普通头子集
        }
        r = _client("redact_editor", "editor").put(f"/api/v1/crawl/sources/{src['id']}", json=payload)
        assert r.status_code == 200
        h = _stored_source(src["id"])["fetch"]["headers"]
        assert h["Authorization"] == "Bearer tok"   # 未回传的敏感头不被抹掉
        assert h["X-Trace"] == "abc"

    def test_put_new_secret_overwrites_for_rotation(self, _users):
        src = _new_secret_source()
        payload = {
            "name": "含凭据源", "type": "list_page",
            "seeds": ["https://example.com/items"], "allowed_domains": ["example.com"],
            "fetch": {"cookies": {"newsess": "xyz"}, "proxy": "http://user:new@proxy.example:8080"},
        }
        r = _client("redact_editor", "editor").put(f"/api/v1/crawl/sources/{src['id']}", json=payload)
        assert r.status_code == 200
        f = _stored_source(src["id"])["fetch"]
        assert f["cookies"] == {"newsess": "xyz"}
        assert f["proxy"] == "http://user:new@proxy.example:8080"

    def test_store_update_empty_credential_preserved(self):
        """store 层直接验证合并语义（不经 HTTP，防路由层遮蔽）。"""
        from octoever.crawl.source_store import get_crawl_source_store
        src = _new_secret_source()
        store = get_crawl_source_store()
        updated = store.update(STORE, src["id"], {
            "fetch": {"proxy": "", "cookies": {}, "login": {}, "proxies": [], "rate_per_min": 99},
        })
        assert updated["fetch"]["rate_per_min"] == 99
        assert updated["fetch"]["proxy"] == "http://user:pass@proxy.example:8080"
        assert updated["fetch"]["cookies"] == {"sessionid": "abc123"}
        assert updated["fetch"]["login"]["url"] == "https://example.com/login"


class TestOutputConnMerge:
    """output.conn 写侧闭环：pass 空值保留存量、白名单外清空、新口令覆盖。"""

    def _store(self):
        from octoever.crawl.source_store import get_crawl_source_store
        return get_crawl_source_store()

    def test_empty_pass_preserves_stored(self):
        src = _new_conn_source()
        updated = self._store().update(STORE, src["id"], {"output": {"mode": "db", "conn": {
            "db_type": "mysql", "host": "db2.example.com", "port": "3307",
            "user": "app2", "pass": "", "db_name": "wh2"}}})
        c = updated["output"]["conn"]
        assert c["pass"] == "s3cret"                 # 脱敏空回传 = 未改动，保留存量
        assert c["host"] == "db2.example.com"         # 非凭据字段正常更新
        assert c["user"] == "app2" and c["db_name"] == "wh2" and c["port"] == "3307"

    def test_rotate_new_pass_overwrites(self):
        src = _new_conn_source()
        updated = self._store().update(STORE, src["id"], {"output": {"mode": "db", "conn": {
            "db_type": "mysql", "pass": "NEWPASS"}}})
        c = updated["output"]["conn"]
        assert c["pass"] == "NEWPASS"
        assert c["host"] == "db.example.com"         # 未回传字段保留存量

    def test_toggle_off_clears_conn(self):
        src = _new_conn_source()
        updated = self._store().update(STORE, src["id"], {
            "output": {"mode": "db", "conn": {"db_type": ""}}})
        assert updated["output"]["conn"] == {}        # 切回平台数据源 → 显式清 conn

    def test_invalid_conn_type_cleared_on_create(self):
        src = self._store().create(STORE, _conn_source(output={
            "mode": "db", "conn": {"db_type": "oracle", "host": "db.example.com"}}), "creator")
        assert src["output"]["conn"] == {}
