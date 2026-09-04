"""站点级访问风控（B 轮，v0.36）测试 —— 纯核心 + effective_source 合并 + store 剥离/建档 + 路由 RBAC/脱敏。

覆盖拍板口径（docs/crawl-b-access-consolidation-review.md，A/A/a）：
- `sds_*` 站点 `access` = 已归属源全站传输唯一权威（rate/timeout/retry/proxy/proxies/render + UA）；
  会话凭据 cookies/login/headers 留源级；无归属源维持源级 fetch（部分上收）。
- 引擎对已归属源读 `effective_source` 合并出的运行源；快照/持久化仍用原存储源。
- 反爬 403/429 暂停态上收站点级（access.health），无归属维持 cs.anti_crawl（双轨）。
"""

import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from octoever.config import settings
from octoever.crawl.access import (DEFAULT_ACCESS, aggregate_access, assert_site_not_paused,
                                   default_access, default_health, effective_source,
                                   lazy_clear_expired_site_health, resume_site,
                                   site_health_paused)
from octoever.crawl.anticrawl import AntiCrawlBlocked, SourcePaused, is_source_paused
from octoever.crawl.data_source_store import get_data_source_store
from octoever.crawl.security import site_authorized_domains
from octoever.crawl.source_store import _TRANSPORT_KEYS, get_crawl_source_store
from octoever.main import app

STORE = "default"
URLS = "/api/v1/crawl/data-sources"
SRCS = "/api/v1/crawl/sources"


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


def _new_ds(**over):
    item = {"name": "示例站点", "domain": "example.com", "category": "科技"}
    item.update(over)
    return get_data_source_store().create(STORE, item, "creator")


def _cs(**over):
    """直连 store 建采集源（默认不归属 → 源级 fetch 全量；带 data_source_id → create 侧剥离）。"""
    item = {
        "name": "测试源",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "fetch": {
            "rate_per_min": 10, "timeout": 9, "retry": 3,
            "proxy": "http://u:p@src-proxy.example:8080", "proxies": [],
            "cookies": {"sid": "cs-cookie"}, "login": {"url": "https://example.com/login"},
            "headers": {"X-Trace": "cs"}, "render": "playwright",
        },
    }
    item.update(over)
    return get_crawl_source_store().create(STORE, item, "creator")


# ───────────────────────── 纯核心：形状 / 过期 / 翻译 ─────────────────────────

class TestPureAccess:
    def test_default_access_shape(self):
        ac = default_access()
        assert set(ac) == {"rate_per_min", "timeout", "retry", "proxy", "proxies",
                           "render", "user_agent", "health", "updated_at", "updated_by"}
        assert ac["rate_per_min"] == 30 and ac["timeout"] == 15 and ac["retry"] == 2
        assert ac["proxy"] == "" and ac["proxies"] == [] and ac["render"] == ""
        assert ac["user_agent"] == "OctoEverDataBot/1.0"
        assert set(ac["health"]) == {"paused", "paused_at", "paused_until", "reason",
                                     "consecutive_blocks", "last_blocked_at"}
        assert ac["health"]["paused"] is False

    def test_default_access_fresh_copy(self):
        a, b = default_access(), default_access()
        a["rate_per_min"] = 1
        assert b["rate_per_min"] == 30  # 每次新对象，调用方随意改

    def test_site_health_paused(self):
        assert site_health_paused(None) is False
        assert site_health_paused({"paused": False}) is False
        until = (datetime.now() + timedelta(minutes=30)).isoformat()
        assert site_health_paused({"paused": True, "paused_until": until}) is True
        # 到期自动放行
        expired = (datetime.now() - timedelta(minutes=1)).isoformat()
        assert site_health_paused({"paused": True, "paused_until": expired}) is False
        # 畸形不误伤（宁可放行不可错拦）
        assert site_health_paused({"paused": True, "paused_until": "垃圾"}) is False
        assert site_health_paused({"paused": True, "paused_until": ""}) is False

    def test_assert_site_not_paused(self):
        assert_site_not_paused(None)
        from datetime import datetime, timedelta
        until = (datetime.now() + timedelta(minutes=30)).isoformat()
        with pytest.raises(SourcePaused):
            assert_site_not_paused({"paused": True, "paused_until": until, "reason": "连续 403"})

    def test_lazy_clear_expired_site_health(self):
        from datetime import datetime, timedelta
        expired = {"paused": True, "paused_until": (datetime.now() - timedelta(minutes=1)).isoformat(),
                   "reason": "x", "consecutive_blocks": 3}
        patch = lazy_clear_expired_site_health({"access": {"health": expired}})
        assert patch is not None and patch["paused"] is False
        # 未过期 / 未暂停 / 无 access → None
        active = {"paused": True, "paused_until": (datetime.now() + timedelta(minutes=30)).isoformat()}
        assert lazy_clear_expired_site_health({"access": {"health": active}}) is None
        assert lazy_clear_expired_site_health({"access": {"health": {"paused": False}}}) is None
        assert lazy_clear_expired_site_health({"name": "x"}) is None
        assert lazy_clear_expired_site_health(None) is None


# ───────────────────────── 站点授权域名范围（主域 + 附加域，JS/API 跨域扩展） ─────────────────────────

class TestSiteAuthorizedDomains:
    def test_plain_main_only(self):
        assert site_authorized_domains({"domain": "example.com"}) == ["example.com"]
        assert site_authorized_domains({"domain": "https://www.example.com/x"}) == ["example.com"]

    def test_extra_domains_normalized_dedup(self):
        ds = {"domain": "example.com",
              "extra_domains": ["api.example.com", "https://www.api2.example.org/feed",
                                "example.com", "api.example.com", "", " "]}
        # 主域恒在首位；附加域 bare 归一（去 scheme/www/path）、剔空/剔重复/剔与主域相同
        assert site_authorized_domains(ds) == ["example.com", "api.example.com", "api2.example.org"]

    def test_no_extra_same_as_legacy_force(self):
        # 无附加域 → 严格退化为 [主域名]，与旧强制口径一致（存量行为零变化）
        ds = {"domain": "news.example.com", "extra_domains": []}
        assert site_authorized_domains(ds) == ["news.example.com"]


class TestAggregateAccess:
    def test_empty_sources_default(self):
        assert aggregate_access([]) == default_access()

    def _fc(self, **over):
        f = {"rate_per_min": 30, "timeout": 15, "retry": 2, "proxy": "", "proxies": [], "render": ""}
        f.update(over)
        return f

    def test_rate_min_nonzero(self):
        s1 = {"fetch": self._fc(rate_per_min=0)}      # 不限速
        s2 = {"fetch": self._fc(rate_per_min=5)}
        s3 = {"fetch": self._fc(rate_per_min=10)}
        ac = aggregate_access([s1, s2, s3])
        assert ac["rate_per_min"] == 5  # 最小非零（0 不限速不参与取小）

    def test_rate_all_zero_keeps_zero(self):
        ac = aggregate_access([{"fetch": self._fc(rate_per_min=0)},
                               {"fetch": self._fc(rate_per_min=0)}])
        assert ac["rate_per_min"] == 0

    def test_timeout_retry_max(self):
        ac = aggregate_access([{"fetch": self._fc(timeout=5, retry=1)},
                               {"fetch": self._fc(timeout=45, retry=5)}])
        assert ac["timeout"] == 45 and ac["retry"] == 5

    def test_proxy_single_nonempty_wins(self):
        ac = aggregate_access([{"fetch": self._fc(proxy="")},
                               {"fetch": self._fc(proxy="http://p.example:8080")}])
        assert ac["proxy"] == "http://p.example:8080"

    def test_proxy_conflict_left_empty_recorded(self):
        conflicts = []
        ac = aggregate_access([
            {"fetch": self._fc(proxy="http://a.example:8080")},
            {"fetch": self._fc(proxy="http://b.example:8080")},
        ], conflicts=conflicts)
        assert ac["proxy"] == ""  # 绝不明抢第一份 → 交 admin 手择
        assert len(conflicts) == 1 and set(conflicts[0]["values"]) == {
            "http://a.example:8080", "http://b.example:8080"}

    def test_legacy_ds_without_access_defaults(self):
        """聚合永远产出 health 默认态 + UA 默认（回填脚本与 _new_data_source 同源）。"""
        ac = aggregate_access([])
        assert ac["user_agent"] == DEFAULT_ACCESS["user_agent"]
        assert ac["health"] == default_health()


# ───────────────────────── effective_source 合并（引擎运行源唯一 merge 点）─────────────────────────

class TestEffectiveSource:
    def test_unlinked_passthrough_deepcopy(self):
        src = _cs()
        eff = effective_source(src, STORE)
        assert eff is not src and eff == src
        eff["name"] = "篡改"
        assert get_crawl_source_store().get(STORE, src["id"])["name"] == "测试源"

    def test_linked_transport_and_ua_from_site_session_kept(self):
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {
            "rate_per_min": 66, "timeout": 33, "retry": 4,
            "proxy": "http://u:p@site-proxy.example:8080", "render": "playwright",
            "user_agent": "SiteBot/2.0",
        })
        src = _cs(data_source_id=ds["id"])  # create 已剥离 → 源级只留会话键
        eff = effective_source(src, STORE)
        fc = eff["fetch"]
        # 传输字段来自站点
        assert fc["rate_per_min"] == 66
        assert fc["timeout"] == 33
        assert fc["retry"] == 4
        assert fc["proxy"] == "http://u:p@site-proxy.example:8080"
        assert fc["render"] == "playwright"
        # 顶层 UA 随站点
        assert eff["user_agent"] == "SiteBot/2.0"
        # 会话凭据留源级（站点清单不含凭据）
        assert fc["cookies"] == {"sid": "cs-cookie"}
        assert fc["login"]["url"] == "https://example.com/login"
        assert fc["headers"] == {"X-Trace": "cs"}
        # 原存储源不被烘焙站点档（快照仍会话-only）
        stored = get_crawl_source_store().get(STORE, src["id"])
        assert "rate_per_min" not in stored["fetch"]
        assert "proxy" not in stored["fetch"]

    def test_linked_ds_missing_access_uses_default_tier(self, monkeypatch):
        """已归属 + 站点无 access 块（部署间隙旧站点）→ 站点档 = DEFAULT（已归属即站点权威）。"""
        src = _cs(data_source_id="sds_nope")
        monkeypatch.setattr(get_data_source_store(), "get",
                            lambda t, i: {"id": i, "name": "旧站点"})  # 无 access 键
        eff = effective_source(src, STORE)
        assert eff["fetch"]["rate_per_min"] == 30
        assert eff["fetch"]["timeout"] == 15
        assert eff["user_agent"] == "OctoEverDataBot/1.0"

    def test_linked_dangling_ds_passthrough(self, monkeypatch):
        """已归属源指向不存在站点（悬链）→ 保守放行 = 原样返回（不落站点档也不抛）。"""
        src = _cs(data_source_id="sds_deleted")
        monkeypatch.setattr(get_data_source_store(), "get", lambda t, i: None)
        eff = effective_source(src, STORE)
        assert eff["name"] == "测试源"
        assert "proxy" not in eff["fetch"]  # 未上收（站点不存在）

    def test_site_paused_translates_to_anti_crawl(self):
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])
        resume_site(STORE, ds["id"])  # 兜底清状态
        # 直接置暂停态（模拟 pause_site 写出的 health）
        from octoever.crawl.access import pause_site
        pause_site(STORE, ds["id"], "站点改版反爬", 1800)
        eff = effective_source(src, STORE)
        assert eff["anti_crawl"]["paused"] is True
        assert eff["anti_crawl"]["pause_reason"] == "站点改版反爬"  # reason → pause_reason 翻译
        assert eff["anti_crawl"]["paused_until"]
        # cs 自身 anti_crawl 不被站点暂停污染（源级默认块 paused 保持 False）
        cs_own = get_crawl_source_store().get(STORE, src["id"])["anti_crawl"]
        assert cs_own["paused"] is False and cs_own["pause_reason"] == ""

    def test_effective_is_idempotent(self):
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])
        once = effective_source(src, STORE)
        twice = effective_source(once, STORE)
        assert twice == once

    def test_is_source_paused_reads_site_health(self):
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])
        from octoever.crawl.access import pause_site
        pause_site(STORE, ds["id"], "连续 403", 1800)
        eff = effective_source(src, STORE)
        assert is_source_paused(eff) is True  # 既有谓词零改动消费站点暂停
        assert is_source_paused(src) is False  # 存储源自身未暂停

    def test_linked_allowed_domains_scope_live_from_site(self):
        """已归属源授权域名 = 站点实时范围（主域 + 附加域）；站点增/减附加域 → 运行期即时收放。"""
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])  # create 强置 allowed_domains=[主域名]
        assert effective_source(src, STORE)["allowed_domains"] == ["example.com"]
        # 站点在档案编辑加附加域 → 运行源放宽（存储快照不被烘焙，仍是旧 [主域名]）
        get_data_source_store().update(STORE, ds["id"], {"extra_domains": ["api.example.com"]})
        eff = effective_source(src, STORE)
        assert eff["allowed_domains"] == ["example.com", "api.example.com"]
        stored = get_crawl_source_store().get(STORE, src["id"])
        assert stored["allowed_domains"] == ["example.com"]
        # 收回附加域 → 运行源回落到仅主域
        get_data_source_store().update(STORE, ds["id"], {"extra_domains": []})
        assert effective_source(src, STORE)["allowed_domains"] == ["example.com"]

    def test_linked_extra_domain_merge_shape(self):
        """附加域可填完整 URL / 裸域 / 与主域重复 —— effective 归一为裸域去重列表。"""
        ds = _new_ds(extra_domains=["api.example.com", "https://www.api2.example.org/feed",
                                    "example.com"])  # example.com 与主域重复 → 剔
        src = _cs(data_source_id=ds["id"])
        eff = effective_source(src, STORE)
        assert eff["allowed_domains"] == ["example.com", "api.example.com", "api2.example.org"]


# ───────────────────────── 站点 store：access 建档 / 更新白名单 / health 子块 ─────────────────────────

class TestDataSourceAccessStore:
    def test_create_has_default_access(self):
        ds = _new_ds()
        ac = ds["access"]
        assert ac["rate_per_min"] == 30 and ac["user_agent"] == "OctoEverDataBot/1.0"
        assert ac["health"] == default_health()
        assert ac["updated_by"] == ""

    def test_update_access_whitelist_and_clamp(self):
        ds = _new_ds()
        upd = get_data_source_store().update_access(
            STORE, ds["id"],
            {"rate_per_min": -5, "timeout": 0, "retry": 999,
             "user_agent": "", "health": {"paused": True}, "frobnicate": 1}, by="admin")
        ac = upd["access"]
        assert ac["rate_per_min"] == 0          # 钳制非负
        assert ac["timeout"] == 1               # 钳制 ≥1
        assert ac["retry"] == 999               # 钳制非负（不设上限）
        assert ac["user_agent"] == "OctoEverDataBot/1.0"  # UA 空 → 默认
        assert ac["health"]["paused"] is False  # health 不入白名单（update_access 不碰）
        assert ac["updated_by"] == "admin"
        assert "frobnicate" not in ac

    def test_update_access_empty_proxy_keeps_stored(self):
        """写侧空值保留：API 脱敏置空 → 原样回传不抹掉已配代理（镜像源级凭据语义）。"""
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"],
                                              {"proxy": "http://u:p@site.example:8080"}, by="a")
        upd = get_data_source_store().update_access(STORE, ds["id"], {"proxy": ""}, by="a")
        assert upd["access"]["proxy"] == "http://u:p@site.example:8080"

    def test_update_access_missing_returns_none(self):
        assert get_data_source_store().update_access(STORE, "sds_nope", {}) is None

    def test_set_access_health_subblock_only(self):
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {"rate_per_min": 5}, by="a")
        updated = get_data_source_store().set_access_health(
            STORE, ds["id"], {"paused": True, "paused_until": "2099-01-01T00:00:00", "reason": "r"})
        ac = updated["access"]
        assert ac["health"]["paused"] is True and ac["health"]["reason"] == "r"
        assert ac["rate_per_min"] == 5  # 传输字段不被 health 写覆盖

    def test_resume_site_clears_health(self):
        ds = _new_ds()
        resume_site(STORE, ds["id"])
        from octoever.crawl.access import pause_site
        pause_site(STORE, ds["id"], "x", 1800)
        assert get_data_source_store().get(STORE, ds["id"])["access"]["health"]["paused"] is True
        resume_site(STORE, ds["id"])
        fresh = get_data_source_store().get(STORE, ds["id"])
        assert fresh["access"]["health"]["paused"] is False
        assert fresh["access"]["health"]["reason"] == ""
        assert fresh["access"]["health"]["last_blocked_at"] == ""

    def test_pause_site_missing_returns_none(self):
        from octoever.crawl.access import pause_site
        assert pause_site(STORE, "sds_nope", "x", 1800) is None


# ───────────────────────── 采集源 store：链接剥离 / 未归属全量 / link-unlink-re-link ─────────────────────────

class TestSourceStoreStrip:
    def test_unlinked_keeps_full_fetch(self):
        src = _cs()
        fc = src["fetch"]
        assert set(fc) >= {"rate_per_min", "timeout", "retry", "proxy", "proxies",
                           "cookies", "login", "headers", "render"}
        assert fc["proxy"] == "http://u:p@src-proxy.example:8080"

    def test_linked_create_strips_transport(self):
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])
        fc = src["fetch"]
        for k in ("rate_per_min", "timeout", "retry", "proxy", "proxies", "render"):
            assert k not in fc
        assert fc["cookies"] == {"sid": "cs-cookie"}  # 会话键保留
        assert fc["login"]["url"] == "https://example.com/login"
        assert fc["headers"] == {"X-Trace": "cs"}

    def test_link_via_update_strips_transport(self):
        src = _cs()  # 未归属 → 全量 fetch
        ds = _new_ds()
        upd = get_crawl_source_store().update(STORE, src["id"], {"data_source_id": ds["id"]})
        assert "rate_per_min" not in upd["fetch"] and "proxy" not in upd["fetch"]
        assert upd["fetch"]["cookies"] == {"sid": "cs-cookie"}

    def test_unlink_after_strip_keeps_session_only(self):
        """unlink 已剥离源：transport 已不可恢复（站点是权威）→ fetch 仍会话-only，绝不重加。"""
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])
        upd = get_crawl_source_store().update(STORE, src["id"], {"data_source_id": ""})
        assert upd["data_source_id"] == ""
        assert "rate_per_min" not in upd["fetch"] and "proxy" not in upd["fetch"]

    def test_relink_single_put_still_stripped(self):
        """re-link 单 PUT（一个 update 同时改归属 + fetch 传输）→ 终态已归属即剥离。"""
        ds1, ds2 = _new_ds(domain="a.example.com"), _new_ds(domain="b.example.com")
        src = _cs()
        upd = get_crawl_source_store().update(STORE, src["id"], {
            "data_source_id": ds2["id"],
            "fetch": {"rate_per_min": 88, "proxy": "http://u:p@x.example:8080"},
        })
        assert upd["data_source_id"] == ds2["id"]
        assert "rate_per_min" not in upd["fetch"] and "proxy" not in upd["fetch"]

    def test_versioning_config_keys_still_15(self):
        """已归属源剥离后快照/版本仍会话-only：_CONFIG_KEYS 白名单不含新键（零漂移）。"""
        from octoever.crawl.versioning import _CONFIG_KEYS
        assert len(_CONFIG_KEYS) == 15
        assert _TRANSPORT_KEYS == ("rate_per_min", "timeout", "retry", "proxy", "proxies", "render")


# ───────────────────────── 路由层：RBAC + 脱敏 + 暂停注解 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-access-tests"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("ac_admin", "AcAdmin@12345", "default", role="admin")
    UserStore().create("ac_viewer", "AcViewer@12345", "default", role="viewer")
    UserStore().create("ac_super", "AcSuper@12345", "default", role="super_admin")


_ROLE_OF_USER = {"ac_admin": "admin", "ac_viewer": "viewer", "ac_super": "super_admin"}


def _tok(user: str):
    from octoever.auth.jwt_handler import create_token
    return create_token(user, "default", _ROLE_OF_USER[user])


def _client(user: str):
    return TestClient(app, headers={"Authorization": f"Bearer {_tok(user)}"})


class TestAccessRoutes:
    def test_get_data_source_redacts_proxy_keeps_health(self, _users):
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {
            "proxy": "http://u:p@site.example:8080", "user_agent": "SiteBot",
        }, by="admin")
        from octoever.crawl.access import pause_site
        pause_site(STORE, ds["id"], "x", 1800)
        r = _client("ac_viewer").get(f"{URLS}/{ds['id']}")
        assert r.status_code == 200
        body = r.json()
        assert body["access"]["proxy"] == ""          # 代理脱敏（含 userinfo 不得回显）
        assert body["access"]["proxies"] == []
        assert body["access"]["user_agent"] == "SiteBot"
        assert body["access"]["health"]["paused"] is True  # 暂停态可见（维护面要读）
        assert body["access"]["rate_per_min"] == 30

    def test_list_data_sources_redacted(self, _users):
        _new_ds()
        r = _client("ac_viewer").get(URLS)
        assert r.status_code == 200
        assert r.json()[0]["access"]["proxy"] == ""

    def test_put_access_admin_updates(self, _users):
        ds = _new_ds()
        r = _client("ac_admin").put(f"{URLS}/{ds['id']}/access",
                                    json={"rate_per_min": 77, "user_agent": "AdminBot"})
        assert r.status_code == 200
        body = r.json()
        assert body["access"]["rate_per_min"] == 77
        assert body["access"]["user_agent"] == "AdminBot"
        # 已落库
        assert get_data_source_store().get(STORE, ds["id"])["access"]["rate_per_min"] == 77

    def test_put_access_viewer_forbidden(self, _users):
        ds = _new_ds()
        r = _client("ac_viewer").put(f"{URLS}/{ds['id']}/access", json={"rate_per_min": 1})
        assert r.status_code == 403

    def test_put_access_missing_404(self, _users):
        r = _client("ac_admin").put(f"{URLS}/sds_nope/access", json={"rate_per_min": 1})
        assert r.status_code == 404

    def test_resume_super_only(self, _users):
        ds = _new_ds()
        from octoever.crawl.access import pause_site
        pause_site(STORE, ds["id"], "x", 1800)
        # admin 无权限（超管专属，与源级 resume 不同级）
        assert _client("ac_admin").post(f"{URLS}/{ds['id']}/resume").status_code == 403
        assert _client("ac_viewer").post(f"{URLS}/{ds['id']}/resume").status_code == 403
        r = _client("ac_super").post(f"{URLS}/{ds['id']}/resume")
        assert r.status_code == 200
        assert r.json() == {"status": "resumed", "id": ds["id"]}
        assert get_data_source_store().get(STORE, ds["id"])["access"]["health"]["paused"] is False

    def test_resume_missing_404(self, _users):
        assert _client("ac_super").post(f"{URLS}/sds_nope/resume").status_code == 404

    def test_sources_list_annotates_site_paused(self, _users):
        """GET /sources：已归属源附 site_paused/site_paused_until（站点暂停 → 前端徽标）。"""
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])
        r = _client("ac_viewer").get(SRCS)
        assert r.status_code == 200
        item = next(x for x in r.json() if x["id"] == src["id"])
        assert item["site_paused"] is False
        assert item["data_source_name"] == "示例站点"
        # 站点暂停 → 注解翻转
        from octoever.crawl.access import pause_site
        pause_site(STORE, ds["id"], "连续 403", 1800)
        item2 = next(x for x in _client("ac_viewer").get(SRCS).json() if x["id"] == src["id"])
        assert item2["site_paused"] is True
        assert item2["site_paused_until"]


# ───────────────────────── 站点附加授权域名：站点 CRUD / 归属解析 / 序列化 ─────────────────────────

class TestExtraDomainsRoutes:
    def _mk_ds(self, domain="example.com", **over):
        payload = {"name": "跨域站", "domain": domain, "category": "科技"}
        payload.update(over)
        return _client("ac_admin").post(URLS, json=payload)

    def test_ds_create_extra_domains_normalized(self, _users):
        r = self._mk_ds(extra_domains=["api.example.com", "example.com", "https://www.data.example.org/x"])
        assert r.status_code == 200
        body = r.json()
        # bare 归一 + 剔与主域重复项
        assert body["extra_domains"] == ["api.example.com", "data.example.org"]
        # 落库一致（GET 未脱敏此字段）
        got = _client("ac_viewer").get(f"{URLS}/{body['id']}").json()
        assert got["extra_domains"] == ["api.example.com", "data.example.org"]

    def test_ds_extra_domains_editable_even_linked(self, _users):
        """主域名被关联锁死时，附加授权域名仍可随时增补/收回（JS/API 扩展面不受主域锁影响）。"""
        r = self._mk_ds(extra_domains=["api.example.com"])
        assert r.status_code == 200
        ds_id = r.json()["id"]
        _cs(data_source_id=ds_id)  # 归属一个采集源 → 主域名进入锁态
        c = _client("ac_admin")
        assert c.put(f"{URLS}/{ds_id}", json={"domain": "other.example.net"}).status_code == 400  # 主域仍锁
        r2 = c.put(f"{URLS}/{ds_id}", json={"extra_domains": ["api.example.com", "new.example.net"]})
        assert r2.status_code == 200
        assert r2.json()["extra_domains"] == ["api.example.com", "new.example.net"]

    def test_ds_extra_domains_internal_400(self, _users, monkeypatch):
        """附加域与主域名同防线：指向内网/内网惯用后缀 → 400（SSRF 不因「附加域」开口子）。"""
        monkeypatch.setattr(settings, "crawl_allow_internal_targets", False)
        assert self._mk_ds(extra_domains=["10.0.0.5"]).status_code == 400
        assert self._mk_ds(extra_domains=["internal.corp"]).status_code == 400

    def test_linked_source_seed_on_extra_domain_ok(self, _users):
        """绑定源种子指向站点附加授权域名（JS/API 真实请求）→ 提交放行，allowed 存为站点范围。"""
        r = self._mk_ds(extra_domains=["api.example.com"])
        ds_id = r.json()["id"]
        resp = _client("ac_admin").post(SRCS, json={
            "name": "接口源", "type": "list_page", "seeds": ["https://api.example.com/v1/items"],
            "data_source_id": ds_id,
        })
        assert resp.status_code == 200
        body = resp.json()
        assert body["allowed_domains"] == ["example.com", "api.example.com"]

    def test_linked_source_seed_outside_scope_400(self, _users):
        r = self._mk_ds()  # 无附加域
        ds_id = r.json()["id"]
        resp = _client("ac_admin").post(SRCS, json={
            "name": "越界源", "type": "list_page", "seeds": ["https://other.example.net/a"],
            "data_source_id": ds_id,
        })
        assert resp.status_code == 400
        assert "不在归属数据源授权域名内" in resp.json()["detail"]

    def test_sources_list_detail_reflect_site_scope(self, _users):
        """已归属源 allowed_domains 序列化回显站点实时范围（含附加域），与运行放行一致。"""
        r = self._mk_ds(extra_domains=["api.example.com"])
        ds_id = r.json()["id"]
        src = _cs(data_source_id=ds_id)  # 直连 store 建源（快照 allowed=[example.com]）
        item = next(x for x in _client("ac_viewer").get(SRCS).json() if x["id"] == src["id"])
        assert item["allowed_domains"] == ["example.com", "api.example.com"]
        detail = _client("ac_viewer").get(f"{SRCS}/{src['id']}").json()
        assert detail["allowed_domains"] == ["example.com", "api.example.com"]


# ───────────────────────── runner 双轨暂停：已归属 → 封站；无归属 → 封源 ─────────────────────────

class TestRunnerPauseDoubleTrack:
    def _execute_linked_anticrawl(self, monkeypatch):
        """复刻 TestRunnerPause 的 fake-run_crawl 形态，但源已归属站点。"""
        from octoever.crawl.runner import _execute_run
        from octoever.crawl.runs_store import get_run, start_run
        from octoever.crawl import runner as runner_mod
        ds = _new_ds()
        src = get_crawl_source_store().create(STORE, {
            "name": "已归属源",
            "type": "list_page",
            "seeds": ["https://example.com/items"],
            "allowed_domains": ["example.com"],
            "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
            "data_source_id": ds["id"],
        }, "creator")
        sid = src["id"]
        rid = start_run(STORE, sid, src["name"], "schedule")
        runner_mod._run_state[sid] = {"running": True, "run_id": rid}

        async def fake_run_crawl(source, *, emit_log=None, tenant_id=None, fetch_limit=0,
                                 stats=None, cancel_event=None, fetch_budget=None, **kw):
            stats["fetched"] = 2
            stats["anticrawl_blocks"] = 2
            raise AntiCrawlBlocked("连续 2 次 403/429")

        monkeypatch.setattr("octoever.crawl.engine.run_crawl", fake_run_crawl)
        # 告警后台任务不跑（防 alert store 跨用例污染）
        async def _noop(*a, **k):
            return None
        monkeypatch.setattr("octoever.crawl.runner._send_pause_alert", _noop)

        asyncio.run(_execute_run(src, STORE, rid, fetch_limit=10, trigger="schedule"))
        return ds, src, rid

    def test_linked_blocks_pause_site_not_source(self, monkeypatch):
        ds, src, rid = self._execute_linked_anticrawl(monkeypatch)
        # 站点级暂停（health.paused）
        health = get_data_source_store().get(STORE, ds["id"])["access"]["health"]
        assert health["paused"] is True
        assert health["reason"] == "连续 403/429"
        # 源级 anti_crawl 不被污染（双轨）
        fresh = get_crawl_source_store().get(STORE, src["id"])
        assert fresh.get("anti_crawl") is None or fresh["anti_crawl"]["paused"] is False

    def test_linked_site_pause_gates_launch_run(self, monkeypatch):
        """封站后 launch_run（公共闸）直接拒绝 → SourcePaused（已归属源全拦）。"""
        from octoever.crawl.runner import launch_run
        ds = _new_ds()
        src = get_crawl_source_store().create(STORE, {
            "name": "已归属源", "type": "list_page", "seeds": ["https://example.com/items"],
            "allowed_domains": ["example.com"], "data_source_id": ds["id"],
        }, "creator")
        # 站点停用/未审批源不触达 launch_run —— 手工置 enabled（绕过状态机）
        src = get_crawl_source_store().update(STORE, src["id"], {"enabled": True})
        from octoever.crawl.access import pause_site
        pause_site(STORE, ds["id"], "连续 403", 1800)
        with pytest.raises(SourcePaused):
            asyncio.run(launch_run(get_crawl_source_store().get(STORE, src["id"]),
                                   STORE, trigger="manual"))
