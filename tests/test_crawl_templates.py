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
