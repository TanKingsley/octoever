"""爬虫运行设置测试 —— platform_settings 持久化覆盖 + effective_extraction_link 优先级 + PUT 端点。

- 存储：meta 库 platform_settings（conftest 临时 SQLite，create_all 建表）；
- 优先级：持久化覆盖 > env 默认（crawl_extraction_link）；
- 路由：PUT /crawl/config/extraction_link 仅超管；GET /crawl/config 返回有效值。
"""

import pytest

from octoever.crawl.settings import effective_extraction_link, set_extraction_link
from octoever.utils.settings_store import get_override, set_override


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-crawlsets"


# ───────────────────────── 存储：platform_settings 读写 ─────────────────────────

class TestSettingsStore:
    def test_get_override_none_when_absent(self):
        assert get_override("crawl_extraction_link") is None

    def test_set_get_roundtrip(self):
        set_override("crawl_extraction_link", "true")
        assert get_override("crawl_extraction_link") == "true"
        set_override("crawl_extraction_link", "false")
        assert get_override("crawl_extraction_link") == "false"

    def test_keys_isolated(self):
        set_override("crawl_extraction_link", "true")
        assert get_override("other_key") is None


# ───────────────────────── 优先级：覆盖 > env 默认 ─────────────────────────

class TestEffectiveExtractionLink:
    def test_env_default_when_no_override(self, monkeypatch):
        from octoever.config import settings
        monkeypatch.setattr(settings, "crawl_extraction_link", False)
        assert effective_extraction_link() is False
        monkeypatch.setattr(settings, "crawl_extraction_link", True)
        assert effective_extraction_link() is True

    def test_override_takes_precedence(self, monkeypatch):
        from octoever.config import settings
        monkeypatch.setattr(settings, "crawl_extraction_link", True)   # env 开
        set_extraction_link(False)                                     # 覆盖关
        assert effective_extraction_link() is False
        set_extraction_link(True)                                      # 覆盖开
        assert effective_extraction_link() is True
        monkeypatch.setattr(settings, "crawl_extraction_link", False)  # env 关但覆盖开
        assert effective_extraction_link() is True


# ───────────────────────── 路由：PUT /config/extraction_link ─────────────────────────

class TestLinkRoute:
    _USERS = {"sets_sa": "super_admin", "sets_ed": "editor", "sets_vw": "viewer"}

    def _users(self):
        from octoever.auth.user_store import UserStore
        for u, role in self._USERS.items():
            UserStore().create(u, "Sets@12345", "default", role=role)

    def _token(self, user):
        from octoever.auth.jwt_handler import create_token
        return create_token(user, "default", self._USERS[user])

    def _client(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def _h(self, user):
        return {"Authorization": f"Bearer {self._token(user)}"}

    def test_super_toggles_and_get_reflects(self, _jwt_secret):
        self._users()
        c = self._client()
        h = self._h("sets_sa")
        # 初始：无覆盖 → env 默认 False
        assert c.get("/api/v1/crawl/config", headers=self._h("sets_vw")).json()["extraction_link"] is False
        # 超管开
        j = c.put("/api/v1/crawl/config/extraction_link", json={"enabled": True}, headers=h).json()
        assert j["extraction_link"] is True
        # viewer 读回有效值 True（持久化覆盖生效）
        assert c.get("/api/v1/crawl/config", headers=self._h("sets_vw")).json()["extraction_link"] is True
        # 超管关回
        j = c.put("/api/v1/crawl/config/extraction_link", json={"enabled": False}, headers=h).json()
        assert j["extraction_link"] is False
        assert c.get("/api/v1/crawl/config", headers=self._h("sets_vw")).json()["extraction_link"] is False

    def test_editor_forbidden(self, _jwt_secret):
        self._users()
        c = self._client()
        h = self._h("sets_ed")
        r = c.put("/api/v1/crawl/config/extraction_link", json={"enabled": True}, headers=h)
        assert r.status_code == 403
        assert c.get("/api/v1/crawl/config", headers=self._h("sets_ed")).json()["extraction_link"] is False

    def test_viewer_forbidden(self, _jwt_secret):
        self._users()
        c = self._client()
        r = c.put("/api/v1/crawl/config/extraction_link", json={"enabled": True}, headers=self._h("sets_vw"))
        assert r.status_code == 403

    def test_no_auth_401(self, _jwt_secret):
        self._users()
        c = self._client()
        assert c.put("/api/v1/crawl/config/extraction_link", json={"enabled": True}).status_code == 401
