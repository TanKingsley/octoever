"""预置采集源模板市场测试 —— 目录完整性与 GET /crawl/templates 路由。"""

import octoever.main  # noqa: F401  先按正确顺序加载 app（直接 import crawl.routes 会触发 octoever.api 包循环导入）

import pytest

from octoever.crawl.templates import CATEGORIES, TEMPLATES, get_template
from octoever.crawl.source_store import SOURCE_TYPES


class TestCatalog:
    def test_non_empty_and_unique_ids(self):
        assert len(TEMPLATES) >= 3
        ids = [t["id"] for t in TEMPLATES]
        assert len(ids) == len(set(ids))

    def test_required_fields(self):
        for t in TEMPLATES:
            for key in ("id", "name", "category", "description", "hint", "source"):
                assert t.get(key), f"模板 {t.get('id')} 缺 {key}"

    def test_source_type_valid(self):
        for t in TEMPLATES:
            assert t["source"]["type"] in SOURCE_TYPES, f"模板 {t['id']} 类型非法"

    def test_source_shape_editable(self):
        """source 结构须与前端表单可合并：嵌套键齐全、可选值合法。"""
        for t in TEMPLATES:
            s = t["source"]
            assert isinstance(s["parse"], dict) and "selector" in s["parse"]
            assert isinstance(s["fetch"], dict) and "rate_per_min" in s["fetch"]
            assert s["schedule"]["type"] in ("daily", "cron", "manual")
            assert s["output"]["conflict_strategy"] in ("skip", "overwrite", "append")

    def test_no_dead_login_keys(self):
        """C2：模板 fetch 不再携带 login_url/login_form 死键（引擎读 fetch.login dict，
        前端表单 blank() 自带该两字段默认，模板无需冗余空值）。"""
        for t in TEMPLATES:
            fetch = t["source"].get("fetch", {})
            assert "login_url" not in fetch, f"模板 {t['id']} 仍带 login_url 死键"
            assert "login_form" not in fetch, f"模板 {t['id']} 仍带 login_form 死键"

    def test_get_template(self):
        assert get_template(TEMPLATES[0]["id"]) is TEMPLATES[0]
        assert get_template("no_such_template") is None

    def test_categories_grouped(self):
        assert CATEGORIES  # 非空
        assert set(CATEGORIES) == {t["category"] for t in TEMPLATES}


# ── 模板 source 补齐必填字段后应能通过创建校验 ──

def _as_source_payload(t):
    s = t["source"]
    base = {
        "name": t["name"] + "-测试",
        "seeds": ["https://example.com/seed"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "incremental": True,
        "to_rag": False,
        "raw_retention_days": 7,
        "extract_config_id": "",
        "fields": s.get("fields") or [],
        "drift": s.get("drift") or {"enabled": False, "threshold": 50, "consecutive": 3, "channels": []},
    }
    base.update({k: v for k, v in s.items() if k not in base})
    return base


class TestApplyPayload:
    def test_template_source_passes_validation(self):
        """模板结构 + 用户填种子/域名 = 合法创建 payload（_validate_source 全过）。"""
        from octoever.crawl.routes import _validate_source
        for t in TEMPLATES:
            payload = _as_source_payload(t)
            _validate_source(payload)  # 不抛 = 通过


# ── 路由 ──

class TestRoutes:
    @pytest.fixture(autouse=True)
    def _jwt_secret(self, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-templates")

    def _client(self, role="viewer"):
        from octoever.main import app
        from fastapi.testclient import TestClient
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        UserStore().create(f"tp_{role}", "Tp12345@!", "default", role=role)
        token = create_token(f"tp_{role}", "default", role)
        return TestClient(app), {"Authorization": f"Bearer {token}"}

    def test_list_templates(self):
        c, h = self._client()
        r = c.get("/api/v1/crawl/templates", headers=h)
        assert r.status_code == 200
        arr = r.json()
        assert isinstance(arr, list) and len(arr) == len(TEMPLATES)
        assert all("source" in t and t["source"]["type"] for t in arr)

    def test_get_one_template(self):
        c, h = self._client()
        tid = TEMPLATES[0]["id"]
        r = c.get(f"/api/v1/crawl/templates/{tid}", headers=h)
        assert r.status_code == 200
        assert r.json()["id"] == tid

    def test_get_missing_template_404(self):
        c, h = self._client()
        assert c.get("/api/v1/crawl/templates/nope", headers=h).status_code == 404


# ───────────────── A 轮 v0.35：用户模板（租户级）+ cs/url 血缘 ─────────────────

import octoever.main  # noqa: F401  (再确保 app 导入序，防 api 包循环)


@pytest.fixture(autouse=True)
def _seed_tenant_default():
    """conftest 每测先清空 meta 库（autouse），此处补回 default 租户行（写路径 store 需要）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id="default", name="default", database_url=""))
        session.commit()
    finally:
        session.close()


def _tpl_store():
    from octoever.crawl.template_store import get_crawl_template_store
    return get_crawl_template_store()


def _src_store():
    from octoever.crawl.source_store import get_crawl_source_store
    return get_crawl_source_store()


def _ds_store():
    from octoever.crawl.data_source_store import get_data_source_store
    return get_data_source_store()


def _user_tpl_payload(**over):
    payload = {
        "name": "测试模板",
        "category": "自定义",
        "description": "演示用模板",
        "hint": "种子填列表页",
        "source": {
            "type": "list_page",
            "parse": {"selector": "a[href]", "content_selector": ".content", "pagination": ""},
            "fetch": {"rate_per_min": 20, "timeout": 15, "retry": 1},
            "schedule": {"type": "daily", "hour": 9, "cron": ""},
            "output": {"conflict_strategy": "skip"},
            "drift": {"enabled": False, "threshold": 50, "consecutive": 3, "channels": []},
            "alerts": {"enabled": False, "channels": []},
            "respect_robots": True,
            "raw_retention_days": 7,
        },
    }
    payload.update(over)
    return payload


def _min_source(**over):
    item = {
        "name": "血缘测试源",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
    }
    item.update(over)
    return item


class TestUserTemplateStore:
    def test_create_returns_normalized_user_template(self):
        it = _tpl_store().create("default", _user_tpl_payload(), "creator")
        assert it is not None and it["id"].startswith("utpl_")
        assert it["name"] == "测试模板" and it["created_by"] == "creator"
        s = it["source"]
        # 禁含种子/域名/归属/运行开关，output 无 mode（applyTemplate 走 db 分支），凭据剥空
        assert "seeds" not in s and "allowed_domains" not in s and "data_source_id" not in s
        assert "incremental" not in s and "mode" not in s["output"]
        assert s["output"]["datasource_id"] == "" and s["output"]["target_table"] == ""
        assert s["fetch"]["cookies"] == {} and s["fetch"]["login"] == {}
        assert sorted(s.keys()) == [
            "alerts", "drift", "fetch", "output", "parse",
            "raw_retention_days", "respect_robots", "schedule", "type", "user_agent",
        ]

    def test_create_empty_name_raises(self):
        import pytest as _pytest
        with _pytest.raises(ValueError):
            _tpl_store().create("default", {"name": "  "}, "creator")

    def test_create_forbidden_seeds_raises(self):
        import pytest as _pytest
        with _pytest.raises(ValueError):
            _tpl_store().create("default", _user_tpl_payload(seeds=["https://x.com/"]), "creator")
        with _pytest.raises(ValueError):
            _tpl_store().create("default", _user_tpl_payload(allowed_domains=["x.com"]), "creator")
        with _pytest.raises(ValueError):
            _tpl_store().create("default", _user_tpl_payload(data_source_id="sds_1"), "creator")

    def test_update_whitelist_and_normalize(self):
        it = _tpl_store().create("default", _user_tpl_payload(), "creator")
        import pytest as _pytest
        with _pytest.raises(ValueError):  # 审计/系统字段禁写
            _tpl_store().update("default", it["id"], {"created_by": "hacker"})
        with _pytest.raises(ValueError):
            _tpl_store().update("default", it["id"], {"builtin": True})
        upd = _tpl_store().update("default", it["id"], {"name": "改名模板", "source": {"type": "api"}})
        assert upd["name"] == "改名模板"
        assert upd["source"]["type"] == "api"
        assert _tpl_store().update("default", "no_such", {"name": "x"}) is None

    def test_catalog_merges_builtin_and_user(self):
        it = _tpl_store().create("default", _user_tpl_payload(name="目录测试"), "creator")
        cat = _tpl_store().catalog("default")
        assert len(cat) == len(TEMPLATES) + 1
        assert all(t["builtin"] is True for t in cat[: len(TEMPLATES)])
        user_item = next(t for t in cat if t["id"] == it["id"])
        assert user_item["builtin"] is False and user_item["name"] == "目录测试"
        # 读单条（resolve 内置 + 用户）
        assert _tpl_store().resolve("default", "gov_notice")["builtin"] is True
        assert _tpl_store().resolve("default", it["id"])["builtin"] is False
        assert _tpl_store().resolve("default", "no_such") is None

    def test_tenant_isolation(self):
        it = _tpl_store().create("default", _user_tpl_payload(), "creator")
        # 另一租户（无模板行）目录只有内置、resolve 看不到 default 的用户模板
        cat_other = _tpl_store().catalog("other")
        assert len(cat_other) == len(TEMPLATES)
        assert _tpl_store().resolve("other", it["id"]) is None

    def test_delete_orphan_guard_source_then_url(self):
        it = _tpl_store().create("default", _user_tpl_payload(), "creator")
        tid = it["id"]
        src = _src_store().create("default", _min_source(template_id=tid), "c")
        import pytest as _pytest
        with _pytest.raises(ValueError) as e1:
            _tpl_store().delete("default", tid)
        assert "采集源" in str(e1.value)
        # 解绑源引用后，sds url 引用继续拦
        assert _src_store().delete("default", src["id"]) is True
        ds = _ds_store().create("default", {"name": "站点台账", "domain": "example.com"}, "c")
        u = _ds_store().add_url("default", ds["id"],
                                {"url": "https://example.com/", "template_id": tid, "remark": "x"})
        with _pytest.raises(ValueError) as e2:
            _tpl_store().delete("default", tid)
        assert "站点" in str(e2.value) and "example.com" in str(e2.value)
        # url 解绑（template_id 清空）后可删
        assert _ds_store().update_url("default", ds["id"], u["id"], {"template_id": ""})
        assert _tpl_store().delete("default", tid) is True
        assert _tpl_store().delete("default", tid) is False  # 已删

    def test_duplicate_builtin_and_user(self):
        dup = _tpl_store().duplicate("default", "gov_notice", "c")
        assert dup is not None and dup["id"].startswith("utpl_")
        assert "（副本）" in dup["name"]
        assert dup["source"]["type"] == "list_page"
        assert "seeds" not in dup["source"]
        # 用户模板复制
        it = _tpl_store().create("default", _user_tpl_payload(name="来源模板"), "c")
        dup2 = _tpl_store().duplicate("default", it["id"], "c")
        assert dup2["name"].startswith("来源模板")
        assert _tpl_store().duplicate("default", "no_such", "c") is None

    def test_source_template_id_default_and_snapshot_kept(self):
        src = _src_store().create("default", _min_source(template_id="gov_notice"), "c")
        assert src["template_id"] == "gov_notice"
        no_ref = _src_store().create("default", _min_source(name="无血缘源"), "c")
        assert no_ref["template_id"] == ""
        from octoever.crawl.versioning import _CONFIG_KEYS, _sanitize_config
        assert "template_id" in _CONFIG_KEYS
        conf = _sanitize_config({"name": "x", "type": "list_page", "seeds": ["https://x/"],
                                 "template_id": "gov_notice", "created_at": "t"})
        assert conf.get("template_id") == "gov_notice"


# ── 路由：admin 管理 + viewer 读合并目录 + cs/url 血缘校验 ──

class TestUserTemplateAPI:
    _ROLES = {"utpl_admin": "admin", "utpl_viewer": "viewer", "utpl_editor": "editor"}

    @pytest.fixture(autouse=True)
    def _jwt(self, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-user-tpl")

    @pytest.fixture
    def _users(self):
        from octoever.auth.user_store import UserStore
        for user, role in self._ROLES.items():
            UserStore().create(user, "Utpl@12345!", "default", role=role)

    def _c(self, user: str):
        from octoever.main import app
        from fastapi.testclient import TestClient
        from octoever.auth.jwt_handler import create_token
        return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, 'default', self._ROLES[user])}"})

    def _mk_tpl(self, **over):
        r = self._c("utpl_admin").post("/api/v1/crawl/templates", json=_user_tpl_payload(**over))
        assert r.status_code == 200, r.text
        return r.json()

    def test_admin_create(self, _users):
        it = self._mk_tpl()
        assert it["id"].startswith("utpl_") and it["builtin"] is False
        assert "seeds" not in it["source"] and it["source"]["type"] == "list_page"

    def test_viewer_editor_forbidden(self, _users):
        for role in ("utpl_viewer", "utpl_editor"):
            assert self._c(role).post("/api/v1/crawl/templates",
                                      json=_user_tpl_payload()).status_code == 403

    def test_post_forbidden_seeds_400(self, _users):
        r = self._c("utpl_admin").post("/api/v1/crawl/templates", json=_user_tpl_payload(seeds=["https://x/"]))
        assert r.status_code == 400

    def test_list_merges_and_get_user(self, _users):
        it = self._mk_tpl(name="路由目录模板")
        cat = self._c("utpl_viewer").get("/api/v1/crawl/templates").json()
        assert len(cat) == len(TEMPLATES) + 1
        got = next(t for t in cat if t["id"] == it["id"])
        assert got["builtin"] is False and got["name"] == "路由目录模板"
        one = self._c("utpl_viewer").get(f"/api/v1/crawl/templates/{it['id']}")
        assert one.status_code == 200 and one.json()["builtin"] is False

    def test_update_rename(self, _users):
        it = self._mk_tpl()
        assert self._c("utpl_viewer").put(f"/api/v1/crawl/templates/{it['id']}",
                                          json={"name": "hack"}).status_code == 403
        r = self._c("utpl_admin").put(f"/api/v1/crawl/templates/{it['id']}",
                                      json={"name": "改名路由模板"})
        assert r.status_code == 200 and r.json()["name"] == "改名路由模板"

    def test_update_builtin_readonly_400(self, _users):
        r = self._c("utpl_admin").put("/api/v1/crawl/templates/gov_notice", json={"name": "x"})
        assert r.status_code == 400

    def test_delete_guard_409_via_source(self, _users):
        it = self._mk_tpl(name="待删模板")
        # editor 建源引用该模板（血缘合法）
        c = self._c("utpl_editor")
        src = c.post("/api/v1/crawl/sources", json=_min_source(template_id=it["id"])).json()
        assert src["template_id"] == it["id"]
        # 删除模板 → 409（被采集源引用）
        r = self._c("utpl_admin").delete(f"/api/v1/crawl/templates/{it['id']}")
        assert r.status_code == 409 and "采集源" in r.json()["detail"]
        # 删源后模板可删
        assert c.delete(f"/api/v1/crawl/sources/{src['id']}").status_code == 200
        assert self._c("utpl_admin").delete(f"/api/v1/crawl/templates/{it['id']}").status_code == 200

    def test_delete_builtin_400_and_missing_404(self, _users):
        assert self._c("utpl_admin").delete("/api/v1/crawl/templates/gov_notice").status_code == 400
        assert self._c("utpl_admin").delete("/api/v1/crawl/templates/no_such").status_code == 404

    def test_duplicate_routes(self, _users):
        it = self._mk_tpl()
        dup = self._c("utpl_admin").post("/api/v1/crawl/templates/gov_notice/duplicate")
        assert dup.status_code == 200 and "（副本）" in dup.json()["name"]
        dup2 = self._c("utpl_admin").post(f"/api/v1/crawl/templates/{it['id']}/duplicate")
        assert dup2.status_code == 200 and dup2.json()["id"] != it["id"]
        assert self._c("utpl_viewer").post("/api/v1/crawl/templates/gov_notice/duplicate").status_code == 403
        assert self._c("utpl_admin").post("/api/v1/crawl/templates/no_such/duplicate").status_code == 404

    def test_source_create_valid_and_invalid_template_ref(self, _users):
        it = self._mk_tpl(name="源血缘模板")
        c = self._c("utpl_editor")
        # 用户模板 + 内置模板都合法
        assert c.post("/api/v1/crawl/sources", json=_min_source(template_id=it["id"])).status_code == 200
        assert c.post("/api/v1/crawl/sources", json=_min_source(template_id="gov_notice")).status_code == 200
        # 不存在 → 400
        bad = c.post("/api/v1/crawl/sources", json=_min_source(template_id="no_such"))
        assert bad.status_code == 400 and "模板不存在" in bad.json()["detail"]

    def test_url_template_id_and_remark(self, _users):
        a = self._c("utpl_admin")
        ds = a.post("/api/v1/crawl/data-sources",
                    json={"name": "模板站", "domain": "example.com", "category": "其他"}).json()
        ds_id = ds["id"]
        # 附内置模板 + 超长备注（截 200）
        u = a.post(f"/api/v1/crawl/data-sources/{ds_id}/urls",
                   json={"url": "https://example.com/", "url_type": "list",
                         "template_id": "gov_notice", "remark": "r" * 250}).json()
        assert u["template_id"] == "gov_notice" and len(u["remark"]) == 200
        # 不存在的模板 → 400（添加与更新都拦）
        bad = a.post(f"/api/v1/crawl/data-sources/{ds_id}/urls",
                     json={"url": "https://example.com/list", "template_id": "no_such"})
        assert bad.status_code == 400 and "模板不存在" in bad.json()["detail"]
        up = a.put(f"/api/v1/crawl/data-sources/{ds_id}/urls/{u['id']}",
                   json={"template_id": "no_such"})
        assert up.status_code == 400
        # viewer 可读 url 字段；清空血缘后可正常更新
        urls = self._c("utpl_viewer").get(f"/api/v1/crawl/data-sources/{ds_id}/urls").json()
        assert urls[0]["template_id"] == "gov_notice" and urls[0]["remark"] == "r" * 200
        clr = a.put(f"/api/v1/crawl/data-sources/{ds_id}/urls/{u['id']}", json={"template_id": ""})
        assert clr.status_code == 200 and clr.json()["template_id"] == ""


# ── 超管全局改/删内置 preset（平台级 override + hide，platform_settings 持久，跨租户）──

# 模块常量引用而非类字面量，绕 RUF012（类属性可变默认值只盯字面量）
_BGO_ROLES = {"bgo_admin": "admin", "bgo_super": "super_admin", "bgo_viewer": "viewer"}


class TestBuiltinGlobalOverride:
    """超管 PUT 内置 = 全局覆盖（所有租户市场同步改版）；DELETE 内置 = 全租户隐藏。
    admin 打内置仍 400（存量口径，见 TestUserTemplateAPI）。conftest 每测清 meta 库，
    platform_settings 随之清空，无需单独清理覆盖 key。"""

    _ROLES = _BGO_ROLES

    @pytest.fixture(autouse=True)
    def _jwt(self, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-builtin-override")

    @pytest.fixture
    def _users(self):
        from octoever.auth.user_store import UserStore
        for user, role in self._ROLES.items():
            UserStore().create(user, "Bgo@12345!", "default", role=role)

    def _c(self, user: str):
        from fastapi.testclient import TestClient

        from octoever.auth.jwt_handler import create_token
        from octoever.main import app
        return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, 'default', self._ROLES[user])}"})

    def _cat_ids(self, tenant="default"):
        return [t["id"] for t in _tpl_store().catalog(tenant)]

    def test_super_put_overrides_builtin_globally(self, _users):
        c = self._c("bgo_super")
        r = c.put("/api/v1/crawl/templates/gov_notice",
                  json={"name": "政务通知（平台改版）", "category": "政务公开"})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["builtin"] is True and j["overridden"] is True
        assert j["name"] == "政务通知（平台改版）"
        # 顺序/数量不变：gov_notice 仍居首但内容已替换
        assert self._cat_ids() == [t["id"] for t in TEMPLATES]
        got = _tpl_store().catalog("default")[0]
        assert got["name"] == "政务通知（平台改版）" and got["overridden"] is True
        # 全局生效：另一租户目录同样见改版
        other = next(t for t in _tpl_store().catalog("other") if t["id"] == "gov_notice")
        assert other["name"] == "政务通知（平台改版）"
        # 血缘 resolve 也走改版内容
        assert _tpl_store().resolve("default", "gov_notice")["name"] == "政务通知（平台改版）"

    def test_admin_put_builtin_still_400(self, _users):
        # 存量口径保持：admin 改内置 → 系统只读 400（不是 403）
        assert self._c("bgo_admin").put("/api/v1/crawl/templates/gov_notice",
                                        json={"name": "x"}).status_code == 400
        assert self._c("bgo_admin").delete("/api/v1/crawl/templates/gov_notice").status_code == 400

    def test_super_delete_builtin_hides_globally_and_restore_via_put(self, _users):
        c = self._c("bgo_super")
        # 无引用 → 200 全局隐藏
        r = c.delete("/api/v1/crawl/templates/news")
        assert r.status_code == 200 and r.json() == {"status": "hidden", "id": "news"}
        assert "news" not in self._cat_ids() and "news" not in self._cat_ids("other")
        assert len(self._cat_ids()) == len(TEMPLATES) - 1
        assert _tpl_store().resolve("default", "news") is None
        # 隐藏后：详情 404、复制 404
        assert c.get("/api/v1/crawl/templates/news").status_code == 404
        assert c.post("/api/v1/crawl/templates/news/duplicate").status_code == 404
        # 对隐藏中内置再 PUT = 恢复可见并覆盖（文档化恢复入口）
        r = c.put("/api/v1/crawl/templates/news", json={"name": "新闻资讯（复恢）"})
        assert r.status_code == 200
        assert "news" in self._cat_ids() and len(self._cat_ids()) == len(TEMPLATES)

    def test_super_delete_builtin_guard_409_when_referenced(self, _users):
        # 建一个引用 gov_notice 的源（血缘合法）→ 全租户守卫拦全局隐藏
        src = _src_store().create("default", _min_source(template_id="gov_notice"), "c")
        assert src["template_id"] == "gov_notice"
        r = self._c("bgo_super").delete("/api/v1/crawl/templates/gov_notice")
        assert r.status_code == 409 and "采集源" in r.json()["detail"]
        assert "default·采集源" in r.json()["detail"]  # 跨租户前缀标注
        # 解绑后可隐藏
        assert _src_store().delete("default", src["id"]) is True
        assert self._c("bgo_super").delete("/api/v1/crawl/templates/gov_notice").status_code == 200

    def test_duplicate_uses_effective_builtin(self, _users):
        # 无覆盖时复制内置照旧可用；覆盖后复制内容来自改版预设
        self._c("bgo_super").put("/api/v1/crawl/templates/gov_notice",
                                 json={"name": "政务公告（改版）"})
        dup = _tpl_store().duplicate("default", "gov_notice", "c")
        assert dup is not None and dup["name"].startswith("政务公告（改版）")
        assert self._c("bgo_super").put("/api/v1/crawl/templates/gov_notice",
                                        json={"seeds": ["https://x/"]}).status_code == 400
