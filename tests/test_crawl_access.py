"""站点级访问风控（B 轮，v0.36）测试 —— 纯核心 + effective_source 合并 + store 剥离/建档 + 路由 RBAC/脱敏。

覆盖拍板口径（docs/archive/crawl-b-access-consolidation-review.md，A/A/a）：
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
                                   runtime_parse_display, site_health_paused,
                                   site_transport_display)
from octoever.crawl.anticrawl import AntiCrawlBlocked, SourcePaused, is_source_paused
from octoever.crawl.data_source_store import get_data_source_store
from octoever.crawl.security import scope_allows, site_authorized_domains, site_fetch_scope
from octoever.crawl.source_store import _TRANSPORT_KEYS, get_crawl_source_store
from octoever.crawl.ua import DEFAULT_UA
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
                           "render", "render_scope", "legacy_tls", "user_agent",
                           "health", "updated_at", "updated_by"}
        assert ac["rate_per_min"] == 120 and ac["timeout"] == 15 and ac["retry"] == 2
        assert ac["proxy"] == "" and ac["proxies"] == [] and ac["render"] == ""
        # 渲染范围：默认 all（= 列表+详情都渲染），与历史行为逐字节一致
        assert ac["render_scope"] == "all"
        assert ac["user_agent"] == DEFAULT_UA
        assert set(ac["health"]) == {"paused", "paused_at", "paused_until", "reason",
                                     "consecutive_blocks", "last_blocked_at"}
        assert ac["health"]["paused"] is False

    def test_default_access_fresh_copy(self):
        a, b = default_access(), default_access()
        a["rate_per_min"] = 1
        assert b["rate_per_min"] == 120  # 每次新对象，调用方随意改（默认 120，config 键同源）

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
        assert eff["fetch"]["rate_per_min"] == 120  # 缺 access → 默认档（config 键 crawl_rate_per_min_default）
        assert eff["fetch"]["timeout"] == 15
        assert eff["user_agent"] == DEFAULT_UA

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
        assert ac["rate_per_min"] == 120 and ac["user_agent"] == DEFAULT_UA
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
        assert ac["user_agent"] == DEFAULT_UA  # UA 空 → 默认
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

    def test_versioning_config_keys_still_16(self):
        """已归属源剥离后快照/版本仍会话-only：_CONFIG_KEYS 白名单不含新键（零漂移）。"""
        from octoever.crawl.versioning import _CONFIG_KEYS
        assert len(_CONFIG_KEYS) == 16
        assert _TRANSPORT_KEYS == ("rate_per_min", "timeout", "retry", "proxy", "proxies",
                                   "render", "render_scope", "legacy_tls")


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
        assert body["access"]["rate_per_min"] == 120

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


# ───────────────────────── 站点「不限制域名」开关（v0.63） ─────────────────────────

class TestUnrestrictedDomainsUnit:
    """纯函数层：抓取范围（受开关影响）与归属域名集（不受影响）必须分开。"""

    def test_fetch_scope_empty_when_unrestricted(self):
        ds = {"domain": "example.com", "extra_domains": ["api.example.com"],
              "unrestricted_domains": True}
        assert site_fetch_scope(ds) == []
        assert scope_allows("anywhere.example.org", site_fetch_scope(ds)) is True

    def test_fetch_scope_unchanged_when_off(self):
        ds = {"domain": "example.com", "extra_domains": ["api.example.com"]}
        assert site_fetch_scope(ds) == ["example.com", "api.example.com"]
        assert scope_allows("other.example.net", site_fetch_scope(ds)) is False
        assert scope_allows("api.example.com", site_fetch_scope(ds)) is True

    def test_attribution_domains_unaffected_by_toggle(self):
        """**反向护栏**：开关只放开抓取，不改归属域名集。

        两者若被合成一个函数，不限制站点的落库行归属列会集体变空、parse_rules 也不再匹配。
        """
        ds = {"domain": "example.com", "extra_domains": ["api.example.com"],
              "unrestricted_domains": True}
        assert site_authorized_domains(ds) == ["example.com", "api.example.com"]

    def test_scope_allows_empty_is_unrestricted(self):
        # 空 scope 的唯一读法：不限（host_in_allowed 的空=全拒 不参与此判断）
        assert scope_allows("evil.example.net", []) is True
        assert scope_allows(None, []) is True


class TestUnrestrictedDomainsEffectiveSource:
    """运行期：开关翻转必须**即时**改变已归属源的实际放行范围（核心陷阱所在）。"""

    def test_clears_stale_restrictive_snapshot(self):
        """开关之前就已审批的源，存储快照是收紧的 [主域名] —— 开开关必须显式清空它。

        旧实现 `if scope:` 在空值时跳过覆盖，等于继续拿旧快照当权威：开关只对新源生效、
        对存量源无声失效（本测试就是钉住这一点）。
        """
        ds = _new_ds()                                   # example.com
        src = _cs(data_source_id=ds["id"])
        get_crawl_source_store().update(STORE, src["id"], {"allowed_domains": ["example.com"]})
        stored = get_crawl_source_store().get(STORE, src["id"])
        assert stored["allowed_domains"] == ["example.com"]   # 存量收紧快照确在
        assert effective_source(stored, STORE)["allowed_domains"] == ["example.com"]  # 关着 → 生效
        # 打开开关 → 运行源立刻变空（= 引擎全放行），存储快照仍不被烘焙
        get_data_source_store().update(STORE, ds["id"], {"unrestricted_domains": True})
        eff = effective_source(get_crawl_source_store().get(STORE, src["id"]), STORE)
        assert eff["allowed_domains"] == []
        assert get_crawl_source_store().get(STORE, src["id"])["allowed_domains"] == ["example.com"]
        # 关掉 → 立刻收回（对称）
        get_data_source_store().update(STORE, ds["id"], {"unrestricted_domains": False})
        assert effective_source(get_crawl_source_store().get(STORE, src["id"]), STORE)["allowed_domains"] == ["example.com"]

    def test_ledger_rules_still_bake_when_unrestricted(self):
        """**反向护栏**：不限制域名不影响「按种子域名烘解析规则」—— 归属与抓取正交。"""
        ds = _new_ds(parse_default={"content_selector": ".site"}, unrestricted_domains=True)
        src = _cs(parse_from_ledger=True, parse={"content_selector": ".src"})
        assert effective_source(src, STORE)["parse_rules"] == [
            {"domains": ["example.com"], "parse": {"content_selector": ".site"}}]


class TestAutoAttachmentEffectiveSource:
    """站点级「自动识别附件」（v0.64）：开关必须**显式拷进**运行源。

    `effective_source` 是站点台账 → 运行源的唯一合并关口，只放行白名单字段
    （`_TRANSPORT_KEYS` / `parse` / `parse_rules` / `user_agent` / `allowed_domains` / `anti_crawl`）。
    新顶层字段漏拷 = 开关存了、UI 显示了、引擎读到的永远是 None（头号静默半失效）。
    """

    def test_flag_copied_into_runtime_source(self):
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"])
        assert effective_source(src, STORE).get("auto_attachment") is None   # 默认关：键都不出现
        get_data_source_store().update(STORE, ds["id"], {"auto_attachment": True})
        eff = effective_source(get_crawl_source_store().get(STORE, src["id"]), STORE)
        assert eff["auto_attachment"] is True
        # 关掉 → 立刻收回（对称）；存储快照本身不被烘焙
        get_data_source_store().update(STORE, ds["id"], {"auto_attachment": False})
        assert effective_source(get_crawl_source_store().get(STORE, src["id"]), STORE) \
            .get("auto_attachment") is None

    def test_flag_is_not_a_parse_key(self):
        """**反向护栏**：它是站点级行为开关，不是解析键。混进 `parse` 会多出一个能与台账
        打架的真相源，并随 `parse_rules` 跨站烘焙给别的源。"""
        ds = _new_ds(auto_attachment=True)
        src = _cs(data_source_id=ds["id"])
        eff = effective_source(src, STORE)
        assert eff["auto_attachment"] is True
        assert "auto_attachment" not in (eff.get("parse") or {})
        assert all("auto_attachment" not in (r.get("parse") or {}) for r in (eff.get("parse_rules") or []))


class TestUnrestrictedDomainsRoutes:
    def _mk(self, **over):
        payload = {"name": "不限制站", "domain": "example.com", "category": "科技"}
        payload.update(over)
        r = _client("ac_admin").post(URLS, json=payload)
        assert r.status_code == 200, r.text
        return r.json()

    def test_seed_outside_scope_ok_then_restricted_again(self, _users):
        ds = self._mk(unrestricted_domains=True)
        c = _client("ac_admin")
        body = {"name": "越界源", "type": "list_page", "seeds": ["https://other.example.net/a"],
                "data_source_id": ds["id"]}
        r = c.post(SRCS, json=body)
        assert r.status_code == 200, r.text
        assert r.json()["allowed_domains"] == []          # 站点范围强置为空 = 不限
        # 关掉开关 → 同一形态的提交恢复 400（对称，且证明确实是开关在起作用）
        c.put(f"{URLS}/{ds['id']}", json={"unrestricted_domains": False})
        r2 = c.post(SRCS, json={**body, "name": "越界源2"})
        assert r2.status_code == 400
        assert "不在归属数据源授权域名内" in r2.json()["detail"]

    def test_csv_style_string_false_not_truthy(self, _users):
        """字符串 `"false"` 必须落库为假 —— 裸 bool("false") 恒真（as_bool 的唯一理由）。"""
        ds = self._mk()
        r = _client("ac_admin").put(f"{URLS}/{ds['id']}", json={"unrestricted_domains": "false"})
        assert r.status_code == 200, r.text
        assert r.json()["unrestricted_domains"] is False
        assert _client("ac_viewer").get(f"{URLS}/{ds['id']}").json()["unrestricted_domains"] is False

    def test_default_off_for_new_and_legacy(self, _users):
        assert self._mk()["unrestricted_domains"] is False

    def test_list_detail_show_empty_scope(self, _users):
        """展示口径：开开关后回显 `[]`（= 不限），**不得**回落到开关之前的收紧快照。

        原实现 `ds_scope.get(dsi) or redacted["allowed_domains"]` 把 [] 当假值 → 回落 →
        详情页显示「只授权 example.com」而实际全放行（展示与实际当场打架）。
        """
        ds = self._mk(unrestricted_domains=True)
        src = _cs(data_source_id=ds["id"])
        get_crawl_source_store().update(STORE, src["id"], {"allowed_domains": ["example.com"]})
        item = next(x for x in _client("ac_viewer").get(SRCS).json() if x["id"] == src["id"])
        assert item["allowed_domains"] == []
        detail = _client("ac_viewer").get(f"{SRCS}/{src['id']}").json()
        assert detail["allowed_domains"] == []

    def test_ssrf_and_blacklist_still_enforced(self, _users, monkeypatch):
        """**反向护栏**：开关只放开「域名范围」，不是万能放行 —— 内网/黑名单照拦。"""
        monkeypatch.setattr(settings, "crawl_allow_internal_targets", False)
        ds = self._mk(unrestricted_domains=True)
        r = _client("ac_admin").post(SRCS, json={
            "name": "内网源", "type": "list_page", "seeds": ["http://10.0.0.5/x"],
            "data_source_id": ds["id"]})
        assert r.status_code == 400
        assert "内网" in r.json()["detail"]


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


class TestEffectiveSourceParseDefault:
    """v0.49.1（定稿顺序 A）：台账（站点/入口）对已归属源 parse 按键**无条件覆盖**——站点 parse_default
    声明的键盖过源级同键（含源显式）；源级只保留台账两层都没声明的键。只作用于运行源，持久化不变。"""

    def test_linked_site_keys_overwrite_source_and_gaps_stay(self):
        ds = _new_ds(parse_default={"content_selector": ".detail", "selector": "ul.a a",
                                    "html_under_json": True})
        src = _cs(data_source_id=ds["id"],
                  parse={"selector": "li.item a", "content_selector": "", "pagination": "?page={n}",
                         "title_selector": "h1.custom"})
        eff = effective_source(src, STORE)
        ep = eff["parse"]
        # 源级空 content_selector / 默认 False 的 html_under_json → 站点默认接管
        assert ep["content_selector"] == ".detail"
        assert ep["html_under_json"] is True
        # 站点声明了 selector → 盖过源级显式非空同键（台账权威，源级不再压制）
        assert ep["selector"] == "ul.a a"
        # 站点没声明的键：源级保留（pagination 显式 / title_selector 显式）
        assert ep["pagination"] == "?page={n}"
        assert ep["title_selector"] == "h1.custom"
        # 持久化源 parse 不被烘焙站点默认（仍是空 content + False html_under_json）
        stored = get_crawl_source_store().get(STORE, src["id"])["parse"]
        assert stored["content_selector"] == ""
        assert stored["html_under_json"] is False

    def test_effective_idempotent_with_parse_default(self):
        ds = _new_ds(parse_default={"content_selector": ".detail", "selector": "a"})
        src = _cs(data_source_id=ds["id"], parse={"selector": "x", "content_selector": ""})
        once = effective_source(src, STORE)
        twice = effective_source(once, STORE)
        assert twice["parse"]["content_selector"] == ".detail"
        assert twice["parse"]["selector"] == "a"  # 站点键恒定接管；二次合并不漂移

    def test_unlinked_not_affected(self):
        """无归属源不受站点 parse_default 影响（解析仍在源级）。"""
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        src = _cs()  # 无 data_source_id → 独立源
        eff = effective_source(src, STORE)
        assert eff["parse"]["content_selector"] == ""

    def test_dangling_site_passthrough_parse_unchanged(self, monkeypatch):
        src = _cs(data_source_id="sds_gone")
        monkeypatch.setattr(get_data_source_store(), "get", lambda t, i: None)
        eff = effective_source(src, STORE)
        assert eff["parse"]["content_selector"] == ""  # 悬链不落默认

    def test_site_behavior_keys_override_source_same_key(self):
        """v0.50：台账声明 include_content=False / max_pages 盖源级同键（行为键并入 A 序逐键覆盖）。"""
        ds = _new_ds(parse_default={"include_content": False, "max_pages": 8})
        src = _cs(data_source_id=ds["id"],
                  parse={"content_selector": ".d", "include_content": True, "max_pages": 9})
        ep = effective_source(src, STORE)["parse"]
        assert ep["include_content"] is False   # 台账 false 声明盖源 true
        assert ep["max_pages"] == 8
        assert ep["content_selector"] == ".d"    # 台账未声明键 → 源级保留

    def test_site_ledger_absent_keeps_source_behavior_keys(self):
        """v0.50 声明式：台账不声明行为键 → 源级 include/max_pages 照旧（绝不静默默认成 true 盖源）。"""
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        src = _cs(data_source_id=ds["id"], parse={"include_content": False, "max_pages": 30})
        ep = effective_source(src, STORE)["parse"]
        assert ep["include_content"] is False
        assert ep["max_pages"] == 30

    def test_unlinked_ledger_note_absent_for_plain_source(self):
        """v0.54：手配源（无标记）也不产出 `_parse_from`（出处由源级自己说了算，无需痕迹）。"""
        _new_ds(parse_default={"content_selector": ".detail"})
        assert "_parse_from" not in effective_source(_cs(), STORE)

    def test_site_fields_fill_only_source_own_wins(self):
        """fields 例外（v0.49.1→v0.50）：台账 fields 仅源级为空时补入；源级自写 → 台账不整表覆盖。"""
        ds = _new_ds(parse_default={"fields": [{"name": "date", "selector": ".date", "type": "text"}]})
        src_own = _cs(data_source_id=ds["id"], parse={"fields": [{"name": "author", "selector": ".a", "type": "text"}]})
        assert [f["name"] for f in effective_source(src_own, STORE)["parse"]["fields"]] == ["author"]
        src_empty = _cs(data_source_id=ds["id"], parse={"fields": []})
        assert [f["name"] for f in effective_source(src_empty, STORE)["parse"]["fields"]] == ["date"]


def _url_rules(eff):
    """从 effective_source 产物里取 URL 规则（入口链接独立解析）。"""
    return [r for r in (eff.get("parse_rules") or []) if r.get("urls")]


class TestEffectiveSourceUrlOverride:
    """v0.58（per-link 真分流）：urls[].parse_override → **URL 规则** `{urls:[seed], parse, origin}`，
    只作用于**那一条种子及其同站详情页**（引擎按 URL 精确命中），**不再摊平进 `parse`**。

    改前（≤v0.57）override 被摊平进整个源的 `parse`：一条 JSON 栏目的 override 会套到同源其余 HTML
    种子上（湖北 gat.hubei.gov.cn 事故），且多 seed 不同 override 时歧义回退、双双失效。
    站点 `parse_default` 仍摊平进 `parse`（它是本站全部种子的兜底）。"""

    def test_seed_match_override_becomes_url_rule_site_fills_base(self):
        """override → URL 规则（最高位）；站点默认仍进 base；两者都没声明的键源级保留。"""
        ds = _new_ds(parse_default={"content_selector": ".detail", "pagination": "?p={n}"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/items",
                                        "parse_override": {"content_selector": " .topic "}})
        src = _cs(data_source_id=ds["id"],
                  parse={"selector": "li.item a", "content_selector": "", "pagination": "",
                         "title_selector": "h1.src"})
        eff = effective_source(src, STORE)
        ep = eff["parse"]
        assert ep["content_selector"] == ".detail"   # override 不再摊平进 base → 站点默认生效
        assert ep["pagination"] == "?p={n}"           # 站点默认盖源级空
        assert ep["selector"] == "li.item a"          # 台账两层都没声明 → 源级显式保留
        assert ep["title_selector"] == "h1.src"       # 同上
        # 入口链接独立解析落在 URL 规则上（trim 归一），只对该 URL 生效
        rules = _url_rules(eff)
        assert len(rules) == 1
        assert rules[0]["urls"] == ["https://example.com/items"]
        assert rules[0]["parse"] == {"content_selector": ".topic"}
        assert rules[0]["origin"]["kind"] == "override" and rules[0]["origin"]["site"] == ds["name"]
        # 持久化源 parse 不被烘焙（仍是空 content）
        assert get_crawl_source_store().get(STORE, src["id"])["parse"]["content_selector"] == ""

    def test_override_applies_only_to_that_seed_not_siblings(self):
        """湖北事故回归：JSON 栏目的 override **不得**泄漏到同源其余（同域名）种子。"""
        ds = _new_ds(parse_default={"selector": "ul.a li a"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/zcwj.json",
                                        "parse_override": {"data_path": "data", "url_field": "URL"}})
        src = _cs(data_source_id=ds["id"],
                  seeds=["https://example.com/zcwj.json", "https://example.com/gg.html"],
                  parse={"data_path": "", "url_field": ""})
        eff = effective_source(src, STORE)
        # base 里**没有** data_path/url_field（此前会被摊平进来 → HTML 种子被当 JSON 解析）
        assert (eff["parse"].get("data_path") or "") == ""
        assert (eff["parse"].get("url_field") or "") == ""
        assert _url_rules(eff)[0]["urls"] == ["https://example.com/zcwj.json"]
        from octoever.crawl.engine import _resolve_parse_for
        rules = eff["parse_rules"]
        assert _resolve_parse_for("https://example.com/zcwj.json", eff["parse"], rules)["data_path"] == "data"
        # 兄弟种子落回站点默认 + 源级，不含 JSON 键 → 按 HTML 解析
        sib = _resolve_parse_for("https://example.com/gg.html", eff["parse"], rules)
        assert (sib.get("data_path") or "") == "" and sib["selector"] == "ul.a li a"

    def test_override_beats_source_explicit_same_key(self):
        """A 序最高位：源级显式非空同键也压不过命中种子的入口 override（规则叠在其上）。"""
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/items",
                                        "parse_override": {"content_selector": ".topic"}})
        src = _cs(data_source_id=ds["id"], parse={"content_selector": "article.src", "selector": ""})
        eff = effective_source(src, STORE)
        from octoever.crawl.engine import _resolve_parse_for
        got = _resolve_parse_for("https://example.com/items", eff["parse"], eff["parse_rules"])
        assert got["content_selector"] == ".topic"

    def test_site_overrides_source_explicit_on_unmatched_seed(self):
        """种子未命中 override 时，站点默认仍按键盖源级显式（A 序：站点 > 源级）。"""
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/other",   # 种子不匹配此行
                                        "parse_override": {"content_selector": ".other"}})
        src = _cs(data_source_id=ds["id"], parse={"content_selector": "article.src", "selector": ""})
        assert effective_source(src, STORE)["parse"]["content_selector"] == ".detail"

    def test_unmatched_seed_override_ignored_default_used(self):
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/other",   # 种子不匹配此行
                                        "parse_override": {"content_selector": ".other"}})
        src = _cs(data_source_id=ds["id"], parse={"content_selector": "", "selector": ""})
        assert effective_source(src, STORE)["parse"]["content_selector"] == ".detail"

    def test_seed_matches_row_without_override_default_used(self):
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/items"})  # 无 override 的行
        src = _cs(data_source_id=ds["id"], parse={"content_selector": "", "selector": ""})
        assert effective_source(src, STORE)["parse"]["content_selector"] == ".detail"

    def test_two_distinct_overrides_each_get_own_url_rule(self, caplog):
        """v0.58：两条种子各带不同 override → 各发各的 URL 规则，**歧义路径消失**（不再回退站点默认）。"""
        import logging
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/a", "parse_override": {"content_selector": ".a"}})
        store.add_url(STORE, ds["id"], {"url": "https://example.com/b", "parse_override": {"content_selector": ".b"}})
        src = _cs(data_source_id=ds["id"], seeds=["https://example.com/a", "https://example.com/b"],
                  parse={"content_selector": ""})
        with caplog.at_level(logging.WARNING, logger="octoever.crawl.access"):
            eff = effective_source(src, STORE)
        by_url = {r["urls"][0]: r["parse"]["content_selector"] for r in _url_rules(eff)}
        assert by_url == {"https://example.com/a": ".a", "https://example.com/b": ".b"}
        assert eff["parse"]["content_selector"] == ".detail"   # base 仍是站点默认
        assert "歧义" not in caplog.text                        # 已无该 WARN 路径

    def test_two_identical_overrides_get_two_rules(self):
        """同值 override 也各按其 URL 发规则（不合并、无歧义判据）。"""
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/a", "parse_override": {"content_selector": ".x"}})
        store.add_url(STORE, ds["id"], {"url": "https://example.com/b", "parse_override": {"content_selector": ".x"}})
        src = _cs(data_source_id=ds["id"], seeds=["https://example.com/a", "https://example.com/b"],
                  parse={"content_selector": ""})
        assert [r["urls"][0] for r in _url_rules(effective_source(src, STORE))] == [
            "https://example.com/a", "https://example.com/b"]

    def test_override_without_site_default_standalone(self):
        ds = _new_ds()  # 无 parse_default → override 独自支撑该源解析（规则在 base 之上叠加）
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/items",
                                        "parse_override": {"content_selector": ".topic"}})
        src = _cs(data_source_id=ds["id"], parse={"content_selector": "", "selector": ""})
        eff = effective_source(src, STORE)
        assert (eff["parse"].get("content_selector") or "") == ""   # base 无（无站点默认）
        from octoever.crawl.engine import _resolve_parse_for
        got = _resolve_parse_for("https://example.com/items", eff["parse"], eff["parse_rules"])
        assert got["content_selector"] == ".topic"

    def test_idempotent_with_override(self):
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/items",
                                        "parse_override": {"content_selector": ".topic"}})
        src = _cs(data_source_id=ds["id"], parse={"content_selector": ""})
        once = effective_source(src, STORE)
        twice = effective_source(once, STORE)
        # 二次合并不漂移：URL 规则仍只有一条、内容不变
        assert _url_rules(twice)[0]["parse"]["content_selector"] == ".topic"
        assert len(_url_rules(twice)) == 1

    def test_override_behavior_keys_ride_url_rule_not_base(self):
        """v0.58 行为键随 override：进 URL 规则（URL 规则**不剥** _RUNTIME_ONLY_PARSE_KEYS），不进 base。"""
        ds = _new_ds(parse_default={"include_content": True, "max_pages": 5})
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/items",
                                        "parse_override": {"include_content": False, "max_pages": 3}})
        src = _cs(data_source_id=ds["id"], parse={"include_content": True, "max_pages": 9})
        ep = effective_source(src, STORE)["parse"]
        assert ep["include_content"] is True and ep["max_pages"] == 5   # base = 站点默认
        rule = _url_rules(effective_source(src, STORE))[0]["parse"]
        assert rule["include_content"] is False and rule["max_pages"] == 3   # 行为键随规则

    def test_override_absent_behavior_keys_keep_site_then_source(self):
        """声明式：override 不声明行为键 → 该 URL 规则不带；落到站点默认 → 再落源级。"""
        ds = _new_ds(parse_default={"include_content": False})   # 站点声明 false
        store = get_data_source_store()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/items",
                                        "parse_override": {"content_selector": ".topic"}})  # override 无 include
        src = _cs(data_source_id=ds["id"], parse={"content_selector": "", "include_content": True})
        eff = effective_source(src, STORE)
        assert eff["parse"]["include_content"] is False   # 站点 false 进 base（override 未声明）
        assert "include_content" not in _url_rules(eff)[0]["parse"]
        assert _url_rules(eff)[0]["parse"]["content_selector"] == ".topic"


# ───────────────────────── v0.54：无归属源的台账接管改为「显式标记专属」─────────────────────────

class TestUnownedLedgerGate:
    """回归 2026-09-11 真故障：无归属 list_page 源**只要种子域名命中台账任一站点**就被烘规则接管
    （`_apply_ledger_rules` 完全不看 data_source_id），用户全程无显式动作 —— 测试源被同域站点
    （实为**另一个**源建的）的后代形式 content_selector 盖掉 → 17 页里 2 页正文 0 命中。

    新语义：只有 `parse_from_ledger=true`（装配屏/回填脚本置位）才接管；手配源台账完全不参与，
    且必须**清空存量快照** —— engine._rules_of 与 compliance._check_selector 都直读该键。"""

    def _site_with_dom(self, dom, **over):
        return _new_ds(domain=dom, **over)

    def test_unmarked_unowned_source_not_taken_over(self):
        """核心回归：无归属 + 无标记 + 同域站点有 parse_default → parse_rules 恒空、parse 不变。"""
        self._site_with_dom("example.com", parse_default={"content_selector": "div.art .trs"})
        src = _cs(parse={"selector": "li.item a", "content_selector": "div.art,div.trs"})
        eff = effective_source(src, STORE)
        assert eff["parse_rules"] == []                                  # 台账不接管
        assert eff["parse"]["content_selector"] == "div.art,div.trs"     # 源级原样生效
        assert "_parse_from" not in eff                                  # 无归属分支不产出该痕迹

    def test_unmarked_unowned_clears_stale_domain_snapshot(self):
        """存量源库里残留的旧「域名命中快照」必须被清 —— 否则合规按快照跳过探测、运行时却已不合并。"""
        self._site_with_dom("example.com", parse_default={"content_selector": ".site"})
        src = _cs(parse={"content_selector": ".src"})
        get_crawl_source_store().update(STORE, src["id"], {"parse_rules": [
            {"domains": ["example.com"], "parse": {"content_selector": ".site"}}]})
        stored = get_crawl_source_store().get(STORE, src["id"])
        assert stored["parse_rules"]                       # 库里确有旧快照（建源即旧语义的形态）
        eff = effective_source(stored, STORE)
        assert eff["parse_rules"] == []                    # 运行源被清（存储源不动）
        assert get_crawl_source_store().get(STORE, src["id"])["parse_rules"] == stored["parse_rules"]

    def test_marked_unowned_source_still_bakes_rules(self):
        """有标记 → 既有行为原样：按种子域名烘出规则，站点改了即时生效。"""
        self._site_with_dom("example.com", parse_default={"content_selector": ".site"})
        src = _cs(parse_from_ledger=True, parse={"content_selector": ".src"})
        rules = effective_source(src, STORE)["parse_rules"]
        assert rules == [{"domains": ["example.com"], "parse": {"content_selector": ".site"}}]

    def test_marker_ignored_when_owned(self):
        """已归属源走站点实时继承，标记无意义（不产出 _parse_from 之外的额外通道）。"""
        ds = _new_ds(parse_default={"content_selector": ".site"})
        src = _cs(data_source_id=ds["id"], parse_from_ledger=True, parse={"content_selector": ".src"})
        ep = effective_source(src, STORE)["parse"]
        assert ep["content_selector"] == ".site"           # 归属分支照旧接管
        assert "_parse_from" in effective_source(src, STORE)

    def test_parse_from_traces_site_keys_override_goes_to_url_rule(self):
        """归属源出处痕迹：v0.58 起 `_parse_from` 只记**站点默认**并进 base 的键（恒 `site`）；
        入口 override 不再进 base，由 URL 规则的 `origin` 表达（见 TestEffectiveSourceUrlOverride）。"""
        ds = _new_ds(parse_default={"content_selector": ".site", "title_selector": ".t"})
        get_data_source_store().add_url(STORE, ds["id"], {
            "url": "https://example.com/items",
            "parse_override": {"content_selector": ".topic"}})
        src = _cs(data_source_id=ds["id"], parse={"title_selector": ".own"})
        eff = effective_source(src, STORE)
        prov = eff["_parse_from"]
        assert prov["site"] == ds["name"]
        # 站点默认声明的两个键都进 base（content_selector 虽被 override 盖，base 仍是站点默认值）
        assert prov["keys"] == {"content_selector": "site", "title_selector": "site"}
        # override 的 content_selector 在 URL 规则里（运行时按 URL 精确叠加，恒优先）
        assert _url_rules(eff)[0]["parse"]["content_selector"] == ".topic"

    def test_parse_from_absent_when_site_declares_nothing(self):
        """站点没声明任何解析键 → 无键可记，不产出空痕迹（面板走源级原口径）。"""
        ds = _new_ds()
        assert "_parse_from" not in effective_source(_cs(data_source_id=ds["id"]), STORE)


# ───────────────────────── 站点档传输值只读回显（site_access）─────────────────────────

class TestSiteTransportDisplay:
    """已归属源的 rate_per_min 等键**在源级根本不存在**（create 侧 _strip_transport 剥离）→
    API 必须回显站点档真实生效值。否则前端按 `fetch.rate_per_min || 0` 兜底会把
    「站点档接管」渲染成「0 次/分」，而 0 是合法的「不限速」值 → 语义被彻底混淆。
    回显块**不含代理**（站点代理可内嵌 user:pass@，属凭据，与 redact 同口径）。"""

    def test_display_follows_site_access(self):
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {
            "rate_per_min": 66, "timeout": 33, "retry": 4, "render": "playwright",
        })
        got = site_transport_display(get_data_source_store().get(STORE, ds["id"]))
        assert got == {"rate_per_min": 66, "timeout": 33, "retry": 4, "render": "playwright",
                       "render_scope": "all", "legacy_tls": False}

    def test_display_never_leaks_proxy_credentials(self):
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {
            "proxy": "http://u:p@site-proxy.example:8080",
            "proxies": ["http://a:b@pool.example:1"],
        })
        got = site_transport_display(get_data_source_store().get(STORE, ds["id"]))
        assert "proxy" not in got and "proxies" not in got
        assert "site-proxy.example" not in repr(got) and "pool.example" not in repr(got)

    def test_display_keeps_zero_rate(self):
        """rate_per_min=0 = 不限速（合法值）→ 原样回显 0，绝不 or 成默认 120（硬红线）。"""
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {"rate_per_min": 0})
        assert site_transport_display(get_data_source_store().get(STORE, ds["id"]))["rate_per_min"] == 0

    def test_display_missing_access_default_tier(self):
        """站点无 access 块（部署间隙旧站点）→ 默认档，与 effective_source 同口径。"""
        got = site_transport_display({"id": "sds_old", "name": "旧站点"})
        assert got["rate_per_min"] == 120 and got["timeout"] == 15 and got["retry"] == 2
        assert got["render"] == ""

    def test_display_none_subkeys_fall_back(self):
        """稀疏旧 access cell：rate_per_min/timeout 显式 None → 回退默认档，不让 None 漂进回显。"""
        got = site_transport_display({"access": {"rate_per_min": None, "timeout": None}})
        assert got["rate_per_min"] == 120 and got["timeout"] == 15


class TestRuntimeParseDisplay:
    """详情页解析卡只读回显（v0.55）：解析卡原本直读源级 parse **快照** —— 可归属源实际跑的是
    站点 parse_default ∪ 入口 override（按键无条件覆盖）、装配源跑的是 parse_rules，
    「显示的选择器不是真正跑的」。本投影 = effective_source 的产物再摊平，与运行/探测/闸同口径
    （不另立第三份合并；存储源 parse 仍是快照事实源）。"""

    def test_owned_site_keys_and_provenance(self):
        ds = _new_ds(name="示例站点", parse_default={"content_selector": ".detail"})
        get_data_source_store().add_url(STORE, ds["id"], {
            "url": "https://example.com/items", "url_type": "list",
            "parse_override": {"title_selector": "h1.ovr"}})
        src = _cs(data_source_id=ds["id"],
                  parse={"selector": "li.item a", "content_selector": ".src",
                         "title_selector": "h1.src", "pagination": "?p={n}"})
        got = runtime_parse_display(src, STORE)
        assert got["mode"] == "site"
        assert got["site"] == "示例站点"
        assert got["parse"]["content_selector"] == ".detail"   # 站点默认盖源级
        assert got["parse"]["selector"] == "li.item a"         # 台账都没声明 → 源级保留
        assert got["parse"]["title_selector"] == "h1.src"      # override 不再摊平进 parse
        # 逐键出处：只记站点默认（恒 site）；入口 override 单独回传
        assert got["from"] == {"content_selector": "site"}
        assert got["url_rules"][0]["urls"] == ["https://example.com/items"]
        assert got["url_rules"][0]["parse"] == {"title_selector": "h1.ovr"}
        assert got["url_rules"][0]["origin"]["kind"] == "override"

    def test_owned_without_declared_keys_still_site_mode(self):
        """最易写错的一格：归属源 + 站点没配解析 → 仍是 site（要提示「站点未声明，按源级生效」），
        不能因 _parse_from 缺席就误判成手配源。"""
        ds = _new_ds()
        src = _cs(data_source_id=ds["id"], parse={"selector": "li.item a"})
        got = runtime_parse_display(src, STORE)
        assert got["mode"] == "site" and got["from"] == {}
        assert got["parse"]["selector"] == "li.item a"              # 生效值 = 源级
        assert not effective_source(src, STORE).get("_parse_from")  # 痕迹确实缺席 —— 判据不靠它

    def test_assembled_source_reports_rules_without_behavior_keys(self):
        """装配源：展示按域名分组的规则；行为键不进规则（_apply_ledger_rules 剥
        _RUNTIME_ONLY_PARSE_KEYS —— 引擎多站路径读 base parse），UI 不该把它当「缺失」。"""
        _new_ds(domain="example.com",
                parse_default={"content_selector": ".site", "max_pages": 8, "include_title": False})
        src = _cs(parse_from_ledger=True, parse={"content_selector": ".src"})
        got = runtime_parse_display(src, STORE)
        assert got["mode"] == "ledger"
        rule = got["rules"][0]
        assert rule["domains"] == ["example.com"]
        assert rule["parse"]["content_selector"] == ".site"
        assert "max_pages" not in rule["parse"] and "include_title" not in rule["parse"]

    def test_manual_source_mode_and_list_pages_default(self):
        """手配源（无归属无标记）：源级即生效值；list_pages_default 由后端下发（settings 可配，
        前端不镜像常量），用于判「源级 max_pages 是否只是默认值」。"""
        src = _cs(parse={"selector": "li.item a"})
        got = runtime_parse_display(src, STORE)
        assert got["mode"] == "source"
        assert got["parse"]["selector"] == "li.item a"
        assert isinstance(got["list_pages_default"], int) and got["list_pages_default"] >= 1

    def test_dangling_link_falls_back_to_source(self, monkeypatch):
        """悬链（站点已删）：按无归属运行 → source 分支，且不抛异常。"""
        src = _cs(data_source_id="sds_gone", parse={"selector": "li.item a"})
        monkeypatch.setattr(get_data_source_store(), "get", lambda t, i: None)
        got = runtime_parse_display(src, STORE)
        assert got["mode"] == "source"
        assert got["parse"]["selector"] == "li.item a"

    def test_route_exposes_runtime_parse(self, _users):
        ds = _new_ds(parse_default={"content_selector": ".detail"})
        src = _cs(data_source_id=ds["id"], parse={"content_selector": ".src"})
        r = _client("ac_viewer").get(f"{SRCS}/{src['id']}")
        assert r.status_code == 200
        rt = r.json()["runtime_parse"]
        assert rt["mode"] == "site"
        assert rt["parse"]["content_selector"] == ".detail"   # 不是源级 .src


class TestSourceSiteAccessRoute:
    def test_list_sources_exposes_site_access_only_when_linked(self, _users):
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {"rate_per_min": 66, "retry": 4})
        linked = _cs(name="归属源", data_source_id=ds["id"])
        free = _cs(name="自由源")
        rows = {r["id"]: r for r in _client("ac_viewer").get(SRCS).json()}
        assert rows[linked["id"]]["site_access"]["rate_per_min"] == 66
        assert rows[linked["id"]]["site_access"]["retry"] == 4
        # 无归属：源级 fetch 才是权威，不带站点回显块
        assert "site_access" not in rows[free["id"]]
        assert rows[free["id"]]["fetch"]["rate_per_min"] == 10

    def test_get_source_exposes_site_access_and_keeps_zero(self, _users):
        ds = _new_ds()
        get_data_source_store().update_access(STORE, ds["id"], {"rate_per_min": 0})
        linked = _cs(name="不限速源", data_source_id=ds["id"])
        r = _client("ac_viewer").get(f"{SRCS}/{linked['id']}")
        assert r.status_code == 200
        assert r.json()["site_access"]["rate_per_min"] == 0   # 0 原样回显（前端据此显示 —）
        assert "rate_per_min" not in r.json()["fetch"]         # 源级确实没有该键（剥离）

    def test_site_access_absent_for_dangling_link(self, _users):
        """悬链（站点已删）：不带 site_access —— 前端落「—」，不假报一个数。"""
        src = _cs(name="悬链源", data_source_id="sds_nope")
        r = _client("ac_viewer").get(f"{SRCS}/{src['id']}")
        assert r.status_code == 200
        assert "site_access" not in r.json()
