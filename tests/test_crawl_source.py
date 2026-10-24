"""爬虫采集源测试 —— 状态机 + 自动合规检查器 + API 两级审批。"""

import re

import pytest
from fastapi.testclient import TestClient

from octoever.config import settings
from octoever.crawl.compliance import run_auto_check
from octoever.crawl.source_store import (
    STATUS_APPROVED,
    STATUS_AUTO_CHECK,
    STATUS_DRAFT,
    STATUS_PENDING_APPROVAL,
    STATUS_REJECTED,
    get_crawl_source_store,
)
from octoever.main import app

STORE = "default"  # 测试租户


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


def _sample_source(**over):
    item = {
        "name": "示例列表页",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "fields": ["title", "url"],
        "to_rag": False,
    }
    item.update(over)
    return item


def _new_source(**over):
    return get_crawl_source_store().create(STORE, _sample_source(**over), "creator")


# ───────────────────────── 状态机（store 层） ─────────────────────────

class TestStateMachine:
    def test_create_defaults(self):
        it = _new_source()
        assert it["status"] == STATUS_DRAFT
        assert it["enabled"] is False
        assert it["type"] == "list_page"
        assert it["last_check"] == {"status": "", "checked_at": "", "items": []}
        assert it["respect_robots"] is True
        assert it["raw_retention_days"] == 7

    def test_create_parse_max_pages_normalized(self, monkeypatch):
        """v0.48：parse.max_pages（list_page 列表页预算）create 落库归一——缺省/0/非法回全局默认，超上限钳 ceiling。"""
        from octoever import config as _cfg
        monkeypatch.setattr(_cfg.settings, "crawl_list_pages_default", 50)
        monkeypatch.setattr(_cfg.settings, "crawl_list_pages_ceiling", 200)
        assert _new_source()["parse"]["max_pages"] == 50  # 缺省 → 全局默认
        assert _new_source(parse={"max_pages": 7})["parse"]["max_pages"] == 7  # 自定义透传
        assert _new_source(parse={"max_pages": 0})["parse"]["max_pages"] == 50  # 0 = 未设
        assert _new_source(parse={"max_pages": "x"})["parse"]["max_pages"] == 50  # 非法 → 默认
        assert _new_source(parse={"max_pages": 500})["parse"]["max_pages"] == 200  # 超上限 → 钳 ceiling

    def test_update_parse_max_pages_normalized(self, monkeypatch):
        """update 侧同口径钳制（与 create 共用 _normalize_parse，B8 同款双路径收口）。"""
        from octoever import config as _cfg
        monkeypatch.setattr(_cfg.settings, "crawl_list_pages_default", 50)
        monkeypatch.setattr(_cfg.settings, "crawl_list_pages_ceiling", 200)
        it = _new_source()
        upd = get_crawl_source_store().update(STORE, it["id"], {"parse": {"max_pages": 0}})
        assert upd["parse"]["max_pages"] == 50
        upd = get_crawl_source_store().update(STORE, it["id"], {"parse": {"max_pages": 400}})
        assert upd["parse"]["max_pages"] == 200

    def test_submit_advances_to_auto_check(self):
        it = _new_source()
        s = get_crawl_source_store().submit(STORE, it["id"])
        assert s["status"] == STATUS_AUTO_CHECK
        assert s["reject_reason"] == ""

    def test_finish_check_ok_to_pending_approval(self):
        store = get_crawl_source_store()
        it = _new_source()
        store.submit(STORE, it["id"])
        fin = store.finish_check(STORE, it["id"], {
            "ok": True, "items": [{"name": "结构校验", "ok": True, "detail": "ok"}], "reject_reason": "",
        })
        assert fin["status"] == STATUS_PENDING_APPROVAL
        assert fin["last_check"]["status"] == "ok"

    def test_finish_check_fail_to_rejected(self):
        store = get_crawl_source_store()
        it = _new_source()
        store.submit(STORE, it["id"])
        fin = store.finish_check(STORE, it["id"], {
            "ok": False,
            "items": [{"name": "robots.txt", "ok": False, "detail": "Disallow"}],
            "reject_reason": "robots.txt 禁止抓取",
        })
        assert fin["status"] == STATUS_REJECTED
        assert fin["reject_reason"] == "robots.txt 禁止抓取"
        assert fin["last_check"]["status"] == "fail"

    def test_approve(self):
        store = get_crawl_source_store()
        it = _new_source()
        store.submit(STORE, it["id"])
        store.finish_check(STORE, it["id"], {"ok": True, "items": [], "reject_reason": ""})
        ap = store.approve(STORE, it["id"], "sa")
        assert ap["status"] == STATUS_APPROVED
        assert ap["approved_by"] == "sa"
        assert ap["approved_at"]
        # 批准即启用：引擎（approved+enabled）与抽取任务向导（approved+enabled 过滤）都依赖它
        assert ap["enabled"] is True

    def test_reject_with_reason(self):
        store = get_crawl_source_store()
        it = _new_source()
        store.submit(STORE, it["id"])
        store.finish_check(STORE, it["id"], {"ok": True, "items": [], "reject_reason": ""})
        rej = store.reject(STORE, it["id"], "sa", "来源不可信")
        assert rej["status"] == STATUS_REJECTED
        assert rej["reject_reason"] == "来源不可信"

    def test_rejected_can_resubmit(self):
        store = get_crawl_source_store()
        it = _new_source()
        store.submit(STORE, it["id"])
        store.finish_check(STORE, it["id"], {"ok": False, "items": [], "reject_reason": "bad"})
        assert store.get(STORE, it["id"])["status"] == STATUS_REJECTED
        s = store.submit(STORE, it["id"])
        assert s["status"] == STATUS_AUTO_CHECK

    def test_submit_reapproval_clears_approval(self):
        """敏感字段编辑 → 已批准源回到 auto_check：停用 + 清空审批痕迹，审批不可绕过。"""
        store = get_crawl_source_store()
        it = _new_source()
        store.submit(STORE, it["id"])
        store.finish_check(STORE, it["id"], {"ok": True, "items": [], "reject_reason": ""})
        store.approve(STORE, it["id"], "sa")
        re = store.submit_reapproval(STORE, it["id"])
        assert re["status"] == STATUS_AUTO_CHECK
        assert re["enabled"] is False
        assert re["approved_by"] == ""
        assert re["approved_at"] == ""
        assert re["reject_reason"] == ""

    def test_invalid_transition_returns_none(self):
        """draft 不能 approve；auto_check 不能重复 submit；rejected 不能再 submit 两次后仍走 finish。"""
        store = get_crawl_source_store()
        it = _new_source()
        # draft → approve：非法
        assert store.approve(STORE, it["id"], "sa") is None
        # submit → 再 submit：非法
        store.submit(STORE, it["id"])
        assert store.submit(STORE, it["id"]) is None

    def test_list_pending_only_pending(self):
        store = get_crawl_source_store()
        a = _new_source(name="A")
        b = _new_source(name="B")
        store.submit(STORE, a["id"])
        store.finish_check(STORE, a["id"], {"ok": True, "items": [], "reject_reason": ""})
        assert [x["id"] for x in store.list_pending(STORE)] == [a["id"]]
        store.approve(STORE, a["id"], "sa")
        store.submit(STORE, b["id"])
        store.finish_check(STORE, b["id"], {"ok": True, "items": [], "reject_reason": ""})
        assert [x["id"] for x in store.list_pending(STORE)] == [b["id"]]

    def test_update_and_delete(self):
        store = get_crawl_source_store()
        it = _new_source()
        upd = store.update(STORE, it["id"], {"name": "改名", "parse": {"selector": "a.link"}})
        assert upd["name"] == "改名"
        assert upd["parse"]["selector"] == "a.link"
        assert store.delete(STORE, it["id"]) is True
        assert store.get(STORE, it["id"]) is None

    def test_output_conn_normalized(self):
        """output.conn 形态钳制：白名单 db_type 落小写 + 键 trim；非法/空 → {}（=走平台数据源）。"""
        store = get_crawl_source_store()
        it = store.create(STORE, _sample_source(output={
            "mode": "db",
            "conn": {"db_type": "MySQL", "host": " H ", "port": "3306", "user": "u",
                     "pass": "pw", "db_name": " d "}}), "creator")
        c = it["output"]["conn"]
        assert c["db_type"] == "mysql" and c["host"] == "H" and c["db_name"] == "d"
        assert c["port"] == "3306" and c["user"] == "u" and c["pass"] == "pw"
        # 非法 / 缺省 db_type → conn 置空（不误按内联路由）
        it2 = store.create(STORE, _sample_source(
            output={"mode": "db", "conn": {"db_type": "oracle", "host": "h"}}), "creator")
        assert it2["output"]["conn"] == {}
        it3 = store.create(STORE, _sample_source(output={"mode": "none"}), "creator")
        assert it3["output"]["conn"] == {}


# ───────────────────────── update 子键钳制（B8） ─────────────────────────

class TestUpdateSubkeyClamp:
    """update 对 fetch/parse/schedule 与 create 同源钳制：坏值/越界值在写侧被纠正。"""

    def test_update_fetch_clamps_bad_values(self):
        it = _new_source()
        upd = get_crawl_source_store().update(STORE, it["id"], {
            "fetch": {"rate_per_min": "abc", "timeout": 0, "retry": -5},
        })
        f = upd["fetch"]
        assert f["rate_per_min"] == 120  # 垃圾串 → 默认 120（config 键 crawl_rate_per_min_default）
        assert f["timeout"] == 1         # 0 越界 → 钳到 1
        assert f["retry"] == 0           # 负数 → 钳到 0

    def test_update_fetch_valid_values_kept(self):
        it = _new_source()
        upd = get_crawl_source_store().update(STORE, it["id"], {
            "fetch": {"rate_per_min": 5, "timeout": 20, "retry": 3, "proxy": "http://p.example:80"},
        })
        f = upd["fetch"]
        assert f["rate_per_min"] == 5 and f["timeout"] == 20 and f["retry"] == 3
        assert f["proxy"] == "http://p.example:80"

    def test_update_fetch_preserves_existing_credentials_on_partial_patch(self):
        """B8 回归（A1）：部分 patch 不抹存量凭据——合并后钳制不丢 cookies/headers。"""
        it = _new_source(fetch={"cookies": {"sid": "s1"},
                                "headers": {"Authorization": "Bearer t", "X-Trace": "a"}})
        upd = get_crawl_source_store().update(STORE, it["id"], {"fetch": {"rate_per_min": 7}})
        assert upd["fetch"]["cookies"] == {"sid": "s1"}
        assert upd["fetch"]["headers"] == {"Authorization": "Bearer t", "X-Trace": "a"}
        assert upd["fetch"]["rate_per_min"] == 7

    def test_update_parse_strips_whitespace(self):
        it = _new_source()
        upd = get_crawl_source_store().update(STORE, it["id"], {
            "parse": {"selector": "  a.link  ", "content_selector": "", "pagination": ""},
        })
        assert upd["parse"]["selector"] == "a.link"
        # 未传子键保持原值
        assert upd["parse"]["content_selector"] == ""

    def test_update_schedule_clamps_hour_and_type(self):
        it = _new_source()
        upd = get_crawl_source_store().update(STORE, it["id"], {
            "schedule": {"type": "DAILY", "hour": 25},
        })
        s = upd["schedule"]
        assert s["type"] == "daily"      # 小写归一
        assert s["hour"] == 23           # 越界 → 钳到 23

    def test_update_schedule_garbage_hour_defaults(self):
        it = _new_source()
        upd = get_crawl_source_store().update(STORE, it["id"], {
            "schedule": {"hour": "abc"},
        })
        assert upd["schedule"]["hour"] == 8   # 垃圾串 → 默认 8


# ───────────────────────── 自动合规检查器 ─────────────────────────

class StubFetcher:
    """按 URL 映射返回 (status, body) 的抓取器桩。"""

    def __init__(self, mapping=None, fail=None):
        self.mapping = mapping or {}
        self.fail = fail or []  # 抛异常（模拟网络错误）的 URL
        self.calls = []

    async def __call__(self, url, *, timeout, user_agent):
        self.calls.append(url)
        if url in self.fail:
            raise ConnectionError("conn refused")
        return self.mapping.get(url, (404, ""))


class TestCompliance:
    def test_structural_seed_outside_domains(self):
        src = _sample_source(seeds=["https://evil.com/x"])
        res = _StubRun(src)
        assert res["ok"] is False
        assert "不在授权名单" in res["reject_reason"]

    def test_structural_subdomain_covered_by_parent(self):
        # 子域同判：授权 example.com → 种子 news.example.com 放行
        src = _sample_source(seeds=["https://news.example.com/items"])
        fetcher = StubFetcher({
            "https://news.example.com/robots.txt": (404, ""),
            "https://news.example.com/items": (200, '<html><body><ul><li class="item"><a href="/a">A</a></li></ul></body></html>'),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True

    def test_structural_allowed_field_accepts_full_url(self):
        # 授权域名填了完整 URL 也通过（归一化裸域名比对）
        src = _sample_source(seeds=["https://news.example.com/items"],
                             allowed_domains=["https://news.example.com/"])
        fetcher = StubFetcher({
            "https://news.example.com/robots.txt": (404, ""),
            "https://news.example.com/items": (200, '<html><body><ul><li class="item"><a href="/a">A</a></li></ul></body></html>'),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True

    def test_structural_no_seeds(self):
        src = _sample_source(seeds=[])
        res = _StubRun(src)
        assert res["ok"] is False
        assert "种子" in res["reject_reason"]

    def test_robots_403_rejects(self):
        src = _sample_source()
        fetcher = StubFetcher({"https://example.com/robots.txt": (403, "")})
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "403" in res["reject_reason"]

    def test_robots_disallow_rejects(self):
        src = _sample_source()  # seed https://example.com/items
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (200, "User-agent: *\nDisallow: /items"),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "robots" in res["reject_reason"]

    def test_robots_404_no_restriction(self):
        src = _sample_source()
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, '<html><body><ul><li class="item"><a href="/a">A</a></li></ul></body></html>'),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True  # 404 视为无 robots 限制，剩余检查通过

    def test_reachability_500_fails(self):
        src = _sample_source()
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (500, ""),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "可达性失败" in res["reject_reason"]

    def test_network_error_fails(self):
        src = _sample_source()
        fetcher = StubFetcher(fail=["https://example.com/robots.txt"])
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "无法确认 robots" in res["reject_reason"]

    def test_selector_miss_fails(self):
        src = _sample_source(parse={"selector": "table.rows tr"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, "<html><body><p>无表格</p></body></html>"),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "选择器" in res["reject_reason"]

    def test_selector_hit_passes(self):
        src = _sample_source()
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, '<html><body><ul><li class="item"><a href="/a">A</a></li></ul></body></html>'),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        names = [i["name"] for i in res["items"]]
        # 配置自检（零 IO，2026-09-14）插在结构校验之后、网络检查之前：站点挂了也不该掩盖配置里的错
        assert names == ["结构校验", "配置自检", "robots.txt", "种子可达性", "选择器命中"]
        assert all(i["ok"] for i in res["items"])

    def test_selector_xpath_passes(self):
        # B5：XPath 选择器源不再被自动合规检查误拒（复用 parser._select 的 XPath/CSS 双口径）
        src = _sample_source(parse={"selector": "//li[@class='item']/a"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, '<html><body><ul><li class="item"><a href="/a">A</a></li></ul></body></html>'),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        sel = next(i for i in res["items"] if i["name"] == "选择器命中")
        assert sel["ok"] is True

    def test_selector_xpath_miss_fails(self):
        # B5：XPath 命中检查同样生效（未命中 → 拒绝），语义与 CSS 一致
        src = _sample_source(parse={"selector": "//div[@class='nope']"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, "<html><body><p>无匹配</p></body></html>"),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "选择器" in res["reject_reason"]

    def test_json_list_hit_passes(self):
        # JSON 列表源（新浪 feed 类）：列表接口返回条目数组，data_path/url_field 抽 URL → 放行
        src = _sample_source(parse={"data_path": "result.data", "url_field": "url"})
        payload = ('{"result":{"data":[{"title":"甲","url":"https://example.com/a"},'
                   '{"title":"乙","url":"https://example.com/b"}]}}')
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, payload),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        sel = next(i for i in res["items"] if i["name"] == "选择器命中")
        assert sel["ok"] is True
        assert "2 个条目" in sel["detail"]

    def test_json_list_miss_fails_with_path_hint(self):
        # data_path/url_field 与接口结构不匹配 → 拒绝，原因带路径/字段名便于排查
        src = _sample_source(parse={"data_path": "result.items", "url_field": "link"})
        payload = '{"result":{"data":[{"url":"https://example.com/a"}]}}'
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, payload),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "data_path" in res["reject_reason"]

    def test_json_list_auto_root_array_passes(self):
        # 未配 data_path 但接口根即数组 → 自动按 JSON 探测放行
        src = _sample_source(parse={})
        payload = '[{"title":"甲","url":"https://example.com/a"}]'
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, payload),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        sel = next(i for i in res["items"] if i["name"] == "选择器命中")
        assert sel["ok"] is True

    def test_json_html_under_json_hit_passes(self):
        # JSON 壳裹 HTML（异步 CMS 列表）：data_path 落点是 HTML 字符串 + html_under_json + selector → 放行
        src = _sample_source(parse={"data_path": "data.html", "url_field": "url",
                                    "selector": ".page-content li a.fl", "html_under_json": True})
        import json as _json
        html = ('<div class="page-content"><ul><li class="cf"><a class="fl" href="/art/a.html">甲</a></li>'
                '<li class="cf"><a class="fl" href="/art/b.html">乙</a></li></ul></div>')
        payload = _json.dumps({"code": "200", "data": {"html": html}}, ensure_ascii=False)
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, payload),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        sel = next(i for i in res["items"] if i["name"] == "选择器命中")
        assert sel["ok"] is True
        assert "2 个条目" in sel["detail"]

    def test_json_html_under_json_miss_fails(self):
        # 同形态但选择器不匹配（html_under_json）→ 拒绝，原因带 data_path/selector 便于排查
        src = _sample_source(parse={"data_path": "data.html", "url_field": "url",
                                    "selector": "a.nope", "html_under_json": True})
        import json as _json
        payload = _json.dumps({"code": "200",
                               "data": {"html": '<div class="page-content"><a class="nope2" href="/x">x</a></div>'}},
                              ensure_ascii=False)
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, payload),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "data_path" in res["reject_reason"]
        src = _sample_source(type="api", parse={})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, "{}"),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        sel = next(i for i in res["items"] if i["name"] == "选择器命中")
        assert sel["detail"].startswith("跳过")


def _item(res, name):
    return next(i for i in res["items"] if i["name"] == name)


_LIST_HTML = '<html><body><ul><li class="item"><a href="/a">A</a></li></ul></body></html>'

# 条目链接由 JS 生成（上海政策解读的真实形态）：`_select` 命中，而 `extract_links` 因为
# `_push` 过滤 `javascript:` 返回 [] —— 正是「合规通过、实跑产出 0」那份样本。
_JS_LIST_HTML = ('<html><body><ul id="NewsListUL">'
                 '<li><a class="ppk" href="javascript:toXxs(\'aabbcc\')">甲解读</a></li>'
                 '<li><a class="ppk" href="javascript:toXxs(\'ddeeff\')">乙解读</a></li>'
                 '</ul></body></html>')
_JS_PARSE = {"selector": "ul#NewsListUL li a",
             "link_url_regex": r"toXxs\('([0-9a-f]+)'\)",
             "link_url_template": "/detail?pa={1}"}


class TestComplianceDiagnostics:
    """2026-09-14：检查不再「一次只报一个错」，且拒审文案给**证据**而不是猜测。

    三组：P1 汇总所有失败项 / P2 配置自检（零 IO）/ P3 0 命中带样本页实况。
    """

    # ── P1：不短路 ──

    def test_reports_all_failures_at_once(self):
        """robots + 可达性 + 选择器 三个都坏 → 一次报全，而不是只报第一个。"""
        # 三个独立的坏点各一处：robots 403 / 一个种子不可达 / 选择器 0 命中。
        # 第 2 个种子必须**可达**，否则走「全不可达 → 跳过选择器」分支，就只剩两项了。
        src = _sample_source(seeds=["https://example.com/items", "https://example.com/items2"],
                             parse={"selector": "table.rows tr"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (403, ""),
            "https://example.com/items": (200, "<html><body><p>无表格</p></body></html>"),
            "https://example.com/items2": (404, ""),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert res["reject_reason"].startswith("共 3 项未通过：")
        for name in ("robots.txt", "种子可达性", "选择器命中"):
            assert name in res["reject_reason"]
        assert [i["name"] for i in res["items"] if not i["ok"]] == ["robots.txt", "种子可达性", "选择器命中"]

    def test_single_failure_keeps_plain_reason(self):
        """只有一项失败时 retain 原文（不与旧行为分叉：前端与既有断言逐字不变）。"""
        src = _sample_source()
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (403, ""),
            "https://example.com/items": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert res["reject_reason"].startswith("https://example.com/robots.txt 返回 403")
        assert "共" not in res["reject_reason"]

    def test_skip_selector_when_all_seeds_unreachable(self):
        """种子**全**不可达 → 跳过选择器探测（不再重复烧 N 次超时），该项记「跳过」。"""
        src = _sample_source()
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (500, ""),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert _item(res, "选择器命中")["ok"] is True
        assert _item(res, "选择器命中")["detail"].startswith("跳过")
        # 关键：不再对同一个不可达种子重探一次
        assert fetcher.calls.count("https://example.com/items") == 1
        assert _item(res, "种子可达性")["detail"].startswith("可达性失败（1/1 个种子）")

    def test_partial_unreachable_still_probes_selector(self):
        """只要还有可达种子，选择器检查照跑（不能因为个别种子坏就放弃整项诊断）。"""
        src = _sample_source(seeds=["https://example.com/items", "https://example.com/items2"],
                             parse={"selector": "li.item a"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (500, ""),
            "https://example.com/items2": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert _item(res, "种子可达性")["detail"].startswith("可达性失败（1/2 个种子）")
        assert _item(res, "选择器命中")["ok"] is True  # 第 1 个种子 500，第 2 个命中

    # ── P2：配置自检（零 IO）──

    def test_config_check_bare_placeholder_rejected(self):
        """`{n}` 单独成串 → 引擎当 paramJson 解析失败 → 静默不翻页。提交时就该拦。"""
        src = _sample_source(parse={"selector": "li.item a", "pagination": "{n}"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        cfg = _item(res, "配置自检")
        assert cfg["ok"] is False
        assert "没有落点" in cfg["detail"]
        # 其余检查照跑且通过 —— 证明它没短路掉网络检查
        assert _item(res, "选择器命中")["ok"] is True

    def test_config_check_valid_pagination_passes(self):
        src = _sample_source(parse={"selector": "li.item a", "pagination": "index_{n}.html"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        assert _item(res, "配置自检")["detail"] == "配置自检通过"

    def test_config_check_render_typo_rejected(self):
        """`render` 写侧无白名单：拼错会「真渲染但预览不渲染」——两个都静默，只能在这里点破。"""
        src = _sample_source(fetch={"render": "palywright"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        detail = _item(res, "配置自检")["detail"]
        assert "palywright" in detail
        assert "非空即真" in detail

    def test_config_check_render_ok_passes(self):
        src = _sample_source(fetch={"render": "playwright"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True

    def test_config_check_scope_without_render_rejected(self):
        """`render_scope=list_only` 却没开渲染 = 该设置完全不生效（用户以为「只渲染列表页」）。"""
        src = _sample_source(fetch={"render": "", "render_scope": "list_only"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "该设置不会生效" in _item(res, "配置自检")["detail"]

    def test_config_check_runs_even_when_site_dead(self):
        """配置自检排在网络检查前且不短路 —— 站点挂了也不该掩盖配置里的错。"""
        src = _sample_source(parse={"selector": "li.item a", "pagination": "{n}"})
        fetcher = StubFetcher(fail=["https://example.com/robots.txt", "https://example.com/items"])
        res = _StubRun(src, fetcher)
        assert _item(res, "配置自检")["ok"] is False
        assert _item(res, "robots.txt")["ok"] is False

    # ── P2：链接正则（v0.85）──

    def _run_link_url(self, parse):
        src = _sample_source(parse={"selector": "ul#NewsListUL li a", **parse})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, _JS_LIST_HTML),
        })
        return _StubRun(src, fetcher)

    def test_config_check_link_url_unpaired_rejected(self):
        """半配对 = 引擎不启用正则 → 静默退回普通抽取，在提交时就该拦下。"""
        res = self._run_link_url({"link_url_regex": r"toXxs\('([0-9a-f]+)'\)"})
        assert res["ok"] is False
        detail = _item(res, "配置自检")["detail"]
        assert "成对" in detail and "URL 模板" in detail

    def test_config_check_link_url_bad_regex_rejected(self):
        res = self._run_link_url({"link_url_regex": "([", "link_url_template": "/d?pa={1}"})
        assert res["ok"] is False
        assert "编译失败" in _item(res, "配置自检")["detail"]

    def test_config_check_link_url_group_count_rejected(self):
        """0 个捕获组（没括号）：模板里的 `{1}` 无处安放。"""
        res = self._run_link_url({"link_url_regex": r"toXxs\('[0-9a-f]+'\)",
                                  "link_url_template": "/d?pa={1}"})
        assert res["ok"] is False
        assert "恰好 1 个捕获组" in _item(res, "配置自检")["detail"]

    def test_config_check_link_url_missing_placeholder_rejected(self):
        res = self._run_link_url({"link_url_regex": r"toXxs\('([0-9a-f]+)'\)",
                                  "link_url_template": "/d?pa"})
        assert res["ok"] is False
        assert "{1}" in _item(res, "配置自检")["detail"]

    def test_config_check_link_url_bare_relative_rejected(self):
        """裸相对模板会 urljoin 出重复路径段 —— 实测过的坑，保存前拦下。"""
        res = self._run_link_url({"link_url_regex": r"toXxs\('([0-9a-f]+)'\)",
                                  "link_url_template": "wzXxfbGj/detail?pa={1}"})
        assert res["ok"] is False
        assert "重复路径" in _item(res, "配置自检")["detail"]

    def test_config_check_link_url_valid_passes(self):
        res = self._run_link_url(_JS_PARSE)
        assert res["ok"] is True
        assert _item(res, "配置自检")["detail"] == "配置自检通过"

    def test_link_url_regex_hits_are_reported(self):
        """配对了 → 抽链真出得来，且把条数报出来（用户据此确认「正则确实用上了」）。"""
        res = self._run_link_url(_JS_PARSE)
        detail = _item(res, "选择器命中")["detail"]
        assert "选择器命中 2 个元素" in detail and "链接正则抽出 2 条" in detail

    def test_link_url_regex_zero_match_blocks_with_evidence(self):
        """**本特性的核心判据**：选择器命中 ≠ 抽得到链接。

        `_select` 命中 2 个元素（老判据会判通过），而正则在这批锚点上一处不中 → 实跑必产出 0 条。
        必须阻断，并给出「锚点上到底挂着什么」的证据，而不是让用户猜正则哪里写错了。
        """
        res = self._run_link_url({"selector": "ul#NewsListUL li a",
                                  "link_url_regex": r"openDetail\('(\d+)'\)",
                                  "link_url_template": "/d?id={1}"})
        assert res["ok"] is False
        detail = _item(res, "选择器命中")["detail"]
        assert "一处也没命中" in detail
        assert "javascript:toXxs('aabbcc')" in detail  # 证据：真实的属性值

    def test_link_url_regex_zero_match_when_selector_hits_only_nav(self):
        """选择器打偏到导航链上（普通 href）—— 正则 0 命中同样要报，不能因「有产出」就放行。"""
        src = _sample_source(parse={"selector": "li.item a",
                                    "link_url_regex": r"toXxs\('([0-9a-f]+)'\)",
                                    "link_url_template": "/d?pa={1}"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, _LIST_HTML),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "一处也没命中" in _item(res, "选择器命中")["detail"]

    # ── P3：0 命中给证据，不给猜测 ──

    def test_zero_hit_reports_page_evidence(self):
        src = _sample_source(parse={"selector": "table.rows tr"})
        page = ('<html><body><p>无表格</p><a href="/x.html">x</a>'
                '<a href="/y.html">y</a><a href="/doc/z.pdf">z</a></body></html>')
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, page),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        detail = _item(res, "选择器命中")["detail"]
        assert "3 个 `<a>`" in detail
        assert "1 个指向可解析文档" in detail
        assert "站点可能改版" not in detail  # 猜测文案已撤

    def test_zero_hit_no_links_points_at_render_or_data_path(self):
        src = _sample_source(parse={"selector": "table.rows tr"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, "<html><body><div id='app'></div></body></html>"),
        })
        res = _StubRun(src, fetcher)
        assert "一个链接都没有" in _item(res, "选择器命中")["detail"]

    def test_zero_hit_on_render_source_flags_false_reject(self):
        """渲染源：探测侧从不渲染 → 0 命中不能当拒审依据（原实现是**假拒绝**）。"""
        src = _sample_source(parse={"selector": "table.rows tr"}, fetch={"render": "playwright"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, "<html><body><div id='app'></div></body></html>"),
        })
        res = _StubRun(src, fetcher)
        detail = _item(res, "选择器命中")["detail"]
        assert "本检查走 http 级" in detail
        assert "不能证明实跑也 0 命中" in detail

    def test_zero_hit_mentions_embedded_js_media_count(self):
        """辽宁形态：文档链接只在页面 JS 里 —— 顺带把条数报出来（附件链路会收，列表条目不收）。"""
        src = _sample_source(parse={"selector": "table.rows tr"})
        page = ("<html><body><div id='app'></div><script>"
                "attachHuilanMediaArray.push({'src':'/gat/a.docx','title':'甲.docx','type':'ATTACHMENT'})"
                "</script></body></html>")
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, page),
        })
        res = _StubRun(src, fetcher)
        assert "内嵌媒体数组里" in _item(res, "选择器命中")["detail"]

    def test_json_body_with_selector_gets_data_path_hint(self):
        """响应其实是接口数据、源里却只配了选择器 → 直接点破该改 data_path。"""
        src = _sample_source(parse={"selector": "table.rows tr"})
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, '{"code":200,"data":{"list":[]}}'),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is False
        assert "应改配 `data_path`" in _item(res, "选择器命中")["detail"]


def _StubRun(src, fetcher=None):
    import asyncio
    return asyncio.run(run_auto_check(src, fetcher=fetcher))


# ───────────────────────── API 两级审批 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-admin-tests"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("crawl_editor", "Editor@12345", "default", role="editor")
    UserStore().create("crawl_viewer", "Viewer@12345", "default", role="viewer")
    UserStore().create("crawl_sa", "SaAdmin@12345", "default", role="super_admin")


_ROLE_OF_USER = {"crawl_editor": "editor", "crawl_viewer": "viewer", "crawl_sa": "super_admin"}


def _tok(user: str):
    from octoever.auth.jwt_handler import create_token
    return create_token(user, "default", _ROLE_OF_USER[user])


def _client(user: str):
    return TestClient(app, headers={"Authorization": f"Bearer {_tok(user)}"})


@pytest.fixture(autouse=True)
def _preview_guard_off(monkeypatch):
    """P3 预览护栏隔离：禁缓存（routes.preview_cache_* 置 no-op，防真实 Redis 快照跨用例复用——
    同 payload 用例间复用会让 run_crawl 桩不再被调、断言落空）+ 限流窗口清零（每用例独立额度）。"""
    import octoever.crawl.routes as _routes
    from octoever.crawl import preview_limits
    monkeypatch.setattr(_routes, "preview_cache_get", lambda key: None)
    monkeypatch.setattr(_routes, "preview_cache_set", lambda *a, **k: False)
    preview_limits.reset()


class TestCrawlAPI:
    def test_create_as_editor(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json=_sample_source())
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_DRAFT
        assert r.json()["name"] == "示例列表页"

    def test_create_as_viewer_forbidden(self, _users):
        c = _client("crawl_viewer")
        r = c.post("/api/v1/crawl/sources", json=_sample_source())
        assert r.status_code == 403

    def test_submit_to_pending(self, _users, monkeypatch):
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        _ok_check(monkeypatch)
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == STATUS_PENDING_APPROVAL

    def test_submit_auto_check_fail_rejects(self, _users, monkeypatch):
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()

        async def fake_fail(source, fetcher=None):
            return {"ok": False, "items": [{"name": "robots.txt", "ok": False, "detail": "x"}],
                    "reject_reason": "robots.txt 禁止抓取"}

        monkeypatch.setattr("octoever.crawl.routes.run_auto_check", fake_fail)
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_REJECTED
        assert r.json()["reject_reason"] == "robots.txt 禁止抓取"

    def test_pending_queue_and_approve_super_only(self, _users, monkeypatch):
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        _ok_check(monkeypatch)
        c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        # 非超管看不了审批队列
        assert _client("crawl_editor").get("/api/v1/crawl/sources/pending").status_code == 403
        # 非超管不能批准
        assert _client("crawl_editor").post(f"/api/v1/crawl/sources/{src['id']}/approve").status_code == 403
        # 超管看到队列
        pend = _client("crawl_sa").get("/api/v1/crawl/sources/pending")
        assert pend.status_code == 200
        assert [s["id"] for s in pend.json()] == [src["id"]]
        # 超管批准
        ap = _client("crawl_sa").post(f"/api/v1/crawl/sources/{src['id']}/approve")
        assert ap.status_code == 200
        assert ap.json()["status"] == STATUS_APPROVED
        got = _client("crawl_editor").get(f"/api/v1/crawl/sources/{src['id']}").json()
        assert got["approved_by"] == "crawl_sa"
        # 批准即启用：approved+enabled 才能被抽取任务向导选中、被引擎抓取
        assert got["enabled"] is True

    def test_approve_from_wrong_status_400(self, _users):
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        # draft 直接批准 → 400
        r = _client("crawl_sa").post(f"/api/v1/crawl/sources/{src['id']}/approve")
        assert r.status_code == 400

    def test_super_reject_with_reason(self, _users, monkeypatch):
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        _ok_check(monkeypatch)
        c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        r = _client("crawl_sa").post(f"/api/v1/crawl/sources/{src['id']}/reject", json={"reason": "重复来源"})
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_REJECTED
        assert r.json()["reject_reason"] == "重复来源"

    def test_edit_approved_requires_super(self, _users, monkeypatch):
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        _ok_check(monkeypatch)
        c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        _client("crawl_sa").post(f"/api/v1/crawl/sources/{src['id']}/approve")
        # 普通 editor 改已批准 → 403
        patch = _sample_source(name="绕过审批")
        r = _client("crawl_editor").put(f"/api/v1/crawl/sources/{src['id']}", json=patch)
        assert r.status_code == 403
        # 超管改 → 200
        r2 = _client("crawl_sa").put(f"/api/v1/crawl/sources/{src['id']}", json=patch)
        assert r2.status_code == 200
        assert r2.json()["name"] == "绕过审批"

    def test_delete_approved_requires_super(self, _users, monkeypatch):
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        _ok_check(monkeypatch)
        c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        _client("crawl_sa").post(f"/api/v1/crawl/sources/{src['id']}/approve")
        assert _client("crawl_editor").delete(f"/api/v1/crawl/sources/{src['id']}").status_code == 403
        assert _client("crawl_sa").delete(f"/api/v1/crawl/sources/{src['id']}").status_code == 200

    def test_validation_requires_seeds(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json={"name": "空种子", "type": "list_page"})
        assert r.status_code == 400

    def test_validation_allows_empty_allowed_domains(self, _users):
        """授权域名可留空（=不限域名）：不带 allowed_domains 也能创建（引擎 _allowed 空数组=全放行）。"""
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json=_sample_source(allowed_domains=[]))
        assert r.status_code == 200
        assert r.json()["allowed_domains"] == []

    # ── SSRF 防护（新建/修改拦截内网目标，对齐 PRD） ──

    def test_create_blocks_internal_ip(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json=_sample_source(
            seeds=["https://127.0.0.1:8765/items"], allowed_domains=["127.0.0.1:8765"]))
        assert r.status_code == 400
        assert "内网" in r.json()["detail"]

    def test_create_blocks_private_segment(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json=_sample_source(
            seeds=["http://192.168.1.10:8080/a"], allowed_domains=["192.168.1.10"]))
        assert r.status_code == 400
        assert "内网" in r.json()["detail"]

    def test_create_blocks_internal_hostname(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json=_sample_source(
            seeds=["https://svc.internal/a"], allowed_domains=["svc.internal"]))
        assert r.status_code == 400
        assert "内网" in r.json()["detail"]

    def test_create_public_ok(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json=_sample_source())
        assert r.status_code == 200

    def test_create_internal_allowed_when_flag_off(self, _users, monkeypatch):
        """CRAWL_ALLOW_INTERNAL_TARGETS=True（自托管合法内网采集）→ 放行。"""
        monkeypatch.setattr(settings, "crawl_allow_internal_targets", True)
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/sources", json=_sample_source(
            seeds=["https://127.0.0.1:8765/items"], allowed_domains=["127.0.0.1:8765"]))
        assert r.status_code == 200

    # ── 试抓预览：POST /crawl/preview ──

    def test_preview_editor_ok(self, _users, monkeypatch):
        async def fake_run(*a, **kw):
            return [{"_url": "https://example.com/a", "_title": "标题A", "content": "内容A"}]
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", fake_run)
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/preview?fetch_limit=5", json=_sample_source())
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["count"] == 1
        assert body["fetched"] == 0
        assert body["items"][0]["title"] == "标题A"
        assert body["items"][0]["url"] == "https://example.com/a"
        # 引擎未捕获首页 HTML（fake 未写 stats）→ html 回传空串，形状稳定
        assert body["html"] == ""
        assert body["html_url"] == ""

    def test_preview_echoes_html_and_force_render(self, _users, monkeypatch):
        """force_render='playwright' → effective_source 合并后强制写 fetch.render，且 html 随 stats 回传。"""
        seen = {}

        async def fake_run(*a, **kw):
            seen["source"] = a[0]
            kw["stats"]["first_html"] = "<html><body>真实页内容B</body></html>"
            kw["stats"]["first_url"] = "https://example.com/b"
            return [{"_url": "https://example.com/b", "_title": "标题B", "content": "内容B"}]
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", fake_run)
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/preview", json=_sample_source(force_render="playwright"))
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["html"] == "<html><body>真实页内容B</body></html>"
        assert body["html_url"] == "https://example.com/b"
        assert (seen["source"].get("fetch") or {}).get("render") == "playwright", \
            "force_render 白名单命中 → run_source.fetch.render 应被强制覆盖"

    def test_preview_force_render_whitelist_ignored(self, _users, monkeypatch):
        """force_render 非白名单值 → 被忽略，run_source 不带 playwright 渲染覆盖。"""
        seen = {}

        async def fake_run(*a, **kw):
            seen["source"] = a[0]
            return []
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", fake_run)
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/preview", json=_sample_source(force_render="boom"))
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert (seen["source"].get("fetch") or {}).get("render") != "playwright", \
            "force_render 非法值必须被白名单忽略"

    def test_preview_viewer_forbidden(self, _users):
        c = _client("crawl_viewer")
        r = c.post("/api/v1/crawl/preview", json=_sample_source())
        assert r.status_code == 403

    def test_preview_blocks_internal_target(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/preview", json=_sample_source(
            seeds=["https://127.0.0.1:8765/x"], allowed_domains=["127.0.0.1:8765"]))
        assert r.status_code == 400
        assert "内网" in r.json()["detail"]

    def test_preview_missing_name_400(self, _users):
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/preview", json=_sample_source(name=""))
        assert r.status_code == 400

    def test_preview_exception_returns_ok_false(self, _users, monkeypatch):
        async def boom(*a, **kw):
            raise RuntimeError("fetch exploded")
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", boom)
        c = _client("crawl_editor")
        r = c.post("/api/v1/crawl/preview", json=_sample_source())
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False
        assert "fetch exploded" in body["message"]

    def _approved_internal_source(self):
        """绕过路由守卫经 store 建一个已批准+启用的内网源（模拟既存内网测试数据）。"""
        store = get_crawl_source_store()
        src = store.create(STORE, _sample_source(
            name="内网测试源", seeds=["https://127.0.0.1:8765/items"],
            allowed_domains=["127.0.0.1:8765"]), "creator")
        store.submit(STORE, src["id"])
        store.finish_check(STORE, src["id"], {"ok": True, "items": [], "reject_reason": ""})
        store.approve(STORE, src["id"], "crawl_sa")
        return src["id"]

    def test_update_internal_existing_ordinary_only_ok(self, _users):
        """既存内网测试源改普通字段（seeds/domains 未变）→ 直接生效且保持 approved，不误伤。"""
        c = _client("crawl_sa")
        sid = self._approved_internal_source()
        patch = _sample_source(name="内网测试源-改限速", seeds=["https://127.0.0.1:8765/items"],
                               allowed_domains=["127.0.0.1:8765"], fetch={"rate_per_min": 5})
        r = c.put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_APPROVED
        assert r.json()["enabled"] is True

    def test_update_internal_blocks_new_target(self, _users):
        """既存内网源改 seeds 指向另一内网地址 → 400。"""
        c = _client("crawl_sa")
        sid = self._approved_internal_source()
        patch = _sample_source(name="换内网", seeds=["https://10.0.0.5/x"],
                               allowed_domains=["127.0.0.1:8765"])
        r = c.put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 400
        assert "内网" in r.json()["detail"]

    # ── 敏感字段编辑 → 重新审批（已批准源不可绕过审批） ──

    def _approved_public_source(self, monkeypatch):
        _ok_check(monkeypatch)
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        _client("crawl_sa").post(f"/api/v1/crawl/sources/{src['id']}/approve")
        return src["id"]

    def test_sensitive_edit_goes_to_reapproval(self, _users, monkeypatch):
        """已批准源改种子 URL → 200 但状态回到 pending_approval、停用并清空审批痕迹。"""
        c = _client("crawl_sa")
        sid = self._approved_public_source(monkeypatch)
        patch = _sample_source(name="换种子", seeds=["https://example.org/items"],
                               allowed_domains=["example.org"])
        r = c.put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == STATUS_PENDING_APPROVAL
        assert body["seeds"] == ["https://example.org/items"]
        got = _client("crawl_editor").get(f"/api/v1/crawl/sources/{sid}").json()
        assert got["enabled"] is False
        assert got["approved_by"] == ""
        assert got["approved_at"] == ""

    def test_ordinary_edit_keeps_approved(self, _users, monkeypatch):
        """已批准源只改普通字段（名称）→ 直接生效，保持 approved+enabled。"""
        c = _client("crawl_sa")
        sid = self._approved_public_source(monkeypatch)
        patch = _sample_source(name="只改名")
        r = c.put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == STATUS_APPROVED
        assert body["enabled"] is True
        assert body["name"] == "只改名"

    # ── 请求形态（parse.request_method/request_body）→ 敏感重审批（v0.67） ──

    def test_post_request_shape_edit_triggers_reapproval(self, _users, monkeypatch):
        """给已批准源加/改直连 POST 请求体 → 敏感：请求形态变了，抓的就不是同一批数据了。"""
        c = _client("crawl_sa")
        sid = self._approved_public_source(monkeypatch)
        patch = _sample_source(name="改请求形态", parse={
            "selector": "", "content_selector": "", "pagination": "",
            "request_method": "POST", "request_body": '{"pageNo":{n},"pageSize":20}',
        })
        r = c.put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_PENDING_APPROVAL
        assert _client("crawl_editor").get(f"/api/v1/crawl/sources/{sid}").json()["enabled"] is False

    def test_get_request_shape_is_not_sensitive(self, _users, monkeypatch):
        """**归一化必须两边同口径**：存量源的 request_method 落库是字面 `"GET"`，而前端没配过时
        根本不带这个键（`""`）—— 若按字面比，**每次改个名保存都会被无端打回重新审批**。
        """
        store = get_crawl_source_store()
        sid = self._approved_public_source(monkeypatch)
        stored = store.get(STORE, sid)["parse"]
        assert stored.get("request_method") == "GET" and stored.get("request_body") == ""
        # 只改名 + parse 里显式回写 GET、以及完全不回写 request_method —— 两种都不算敏感
        for parse in ({"selector": "", "content_selector": "", "pagination": "",
                       "request_method": "GET"},
                      {"selector": "", "content_selector": "", "pagination": ""}):
            r = _client("crawl_sa").put(f"/api/v1/crawl/sources/{sid}",
                                        json=_sample_source(name="只改名", parse=parse))
            assert r.status_code == 200
            assert r.json()["status"] == STATUS_APPROVED, parse

    def test_edit_legacy_source_without_output_not_sensitive(self, _users, monkeypatch):
        """旧版源无 output 键：前端补默认 output 块 → 不应误判为敏感字段变化而触发重新审批。"""
        store = get_crawl_source_store()
        src = store.create(STORE, _sample_source(name="旧源"), "creator")
        store.submit(STORE, src["id"])
        store.finish_check(STORE, src["id"], {"ok": True, "items": [], "reject_reason": ""})
        store.approve(STORE, src["id"], "crawl_sa")
        _strip_key(STORE, src["id"], "output")
        patch = _sample_source(name="旧源改限速", fetch={"rate_per_min": 5})
        patch["output"] = {"datasource_id": "", "target_table": "", "conflict_strategy": "skip"}
        r = _client("crawl_sa").put(f"/api/v1/crawl/sources/{src['id']}", json=patch)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == STATUS_APPROVED
        assert body["enabled"] is True
        assert body["name"] == "旧源改限速"

    # ── 自定义连接（output.conn，只写不查）→ 敏感重审批（不含口令） ──

    def test_switch_to_custom_conn_triggers_reapproval(self, _users, monkeypatch):
        """平台数据源源切换为自定义连接（db_type 命中白名单）→ 敏感，回 pending 停用。"""
        c = _client("crawl_sa")
        sid = self._approved_public_source(monkeypatch)
        patch = _sample_source(name="改外部直写", output={
            "datasource_id": "", "target_table": "", "conflict_strategy": "skip", "mode": "db",
            "conn": {"db_type": "mysql", "host": "db.example.com", "user": "app",
                     "pass": "s", "db_name": "wh"}})
        r = c.put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_PENDING_APPROVAL
        assert _client("crawl_editor").get(f"/api/v1/crawl/sources/{sid}").json()["enabled"] is False

    def test_conn_pass_rotation_not_sensitive(self, _users, monkeypatch):
        """口令轮换不改「写哪」：conn 目标字段与存量一致、仅 pass 变 → 非敏感，保持 approved。"""
        store = get_crawl_source_store()
        sid = self._approved_public_source(monkeypatch)
        store.update(STORE, sid, {"output": {"mode": "db", "conn": {
            "db_type": "mysql", "host": "db.example.com", "port": "3306",
            "user": "app", "pass": "OLD", "db_name": "wh"}}})
        patch = _sample_source(name="旋转口令", output={
            "datasource_id": "", "target_table": "", "conflict_strategy": "skip", "mode": "db",
            "conn": {"db_type": "mysql", "host": "db.example.com", "port": "3306",
                     "user": "app", "pass": "NEW", "db_name": "wh"}})
        r = _client("crawl_sa").put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == STATUS_APPROVED
        assert body["enabled"] is True
        assert store.get(STORE, sid)["output"]["conn"]["pass"] == "NEW"

    def test_conn_target_change_triggers_reapproval(self, _users, monkeypatch):
        """conn 目标字段（库名）与存量不同 → 敏感（即便 db_type 没变）。"""
        store = get_crawl_source_store()
        sid = self._approved_public_source(monkeypatch)
        store.update(STORE, sid, {"output": {"mode": "db", "conn": {
            "db_type": "mysql", "host": "db.example.com", "user": "app",
            "pass": "OLD", "db_name": "wh1"}}})
        patch = _sample_source(name="换库", output={
            "datasource_id": "", "target_table": "", "conflict_strategy": "skip", "mode": "db",
            "conn": {"db_type": "mysql", "host": "db.example.com", "user": "app",
                     "pass": "OLD", "db_name": "wh2"}})
        r = _client("crawl_sa").put(f"/api/v1/crawl/sources/{sid}", json=patch)
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_PENDING_APPROVAL

    # ── E4 审批流可关（gaps F）：开关开启 → 自动检查通过即批准，免人工 ──

    def test_submit_auto_approves_when_enabled(self, _users, monkeypatch):
        """开关开启 + 自动检查通过 → 提交后直接 approved+enabled（免超管审批）。"""
        monkeypatch.setattr("octoever.crawl.routes.effective_auto_approve", lambda: True)
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        _ok_check(monkeypatch)
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == STATUS_APPROVED
        got = c.get(f"/api/v1/crawl/sources/{src['id']}").json()
        assert got["enabled"] is True
        assert got["approved_by"] == "crawl_editor"

    def test_submit_still_pending_when_disabled(self, _users, monkeypatch):
        """开关关闭（默认）→ 行为不变：通过自动检查仍进 pending_approval 等人工审批。"""
        monkeypatch.setattr("octoever.crawl.routes.effective_auto_approve", lambda: False)
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        _ok_check(monkeypatch)
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_PENDING_APPROVAL
        got = c.get(f"/api/v1/crawl/sources/{src['id']}").json()
        assert got["enabled"] is False

    def test_submit_auto_approve_check_fail_still_rejects(self, _users, monkeypatch):
        """开关开启但自动检查不通过 → 仍拒审，绝不自动批准。"""
        monkeypatch.setattr("octoever.crawl.routes.effective_auto_approve", lambda: True)
        c = _client("crawl_editor")
        src = c.post("/api/v1/crawl/sources", json=_sample_source()).json()

        async def fake_fail(source, fetcher=None):
            return {"ok": False, "items": [{"name": "robots.txt", "ok": False, "detail": "x"}],
                    "reject_reason": "robots.txt 禁止抓取"}

        monkeypatch.setattr("octoever.crawl.routes.run_auto_check", fake_fail)
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/submit")
        assert r.status_code == 200
        assert r.json()["status"] == STATUS_REJECTED

    def test_sensitive_edit_auto_approves_when_enabled(self, _users, monkeypatch):
        """开关开启 + 已批准源改敏感字段 → 重新检查通过即回 approved（仍先停用再恢复）。"""
        monkeypatch.setattr("octoever.crawl.routes.effective_auto_approve", lambda: True)
        store = get_crawl_source_store()
        src = store.create(STORE, _sample_source(name="已批准源"), "creator")
        store.submit(STORE, src["id"])
        store.finish_check(STORE, src["id"], {"ok": True, "items": [], "reject_reason": ""})
        store.approve(STORE, src["id"], "crawl_sa")
        _ok_check(monkeypatch)
        patch = _sample_source(name="换种子", seeds=["https://example.org/items"],
                               allowed_domains=["example.org"])
        r = _client("crawl_sa").put(f"/api/v1/crawl/sources/{src['id']}", json=patch)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == STATUS_APPROVED
        assert body["enabled"] is True

    # ── E4 配置端点：PUT /config/auto_approve（仅超管） ──

    def test_auto_approve_config_endpoint(self, _users):
        """GET 带 auto_approve；非超管 PUT 403；超管切换后 GET 反映新值。"""
        assert _client("crawl_viewer").get("/api/v1/crawl/config").json()["auto_approve"] is False
        assert _client("crawl_editor").put("/api/v1/crawl/config/auto_approve",
                                           json={"enabled": True}).status_code == 403
        r = _client("crawl_sa").put("/api/v1/crawl/config/auto_approve", json={"enabled": True})
        assert r.status_code == 200
        assert r.json()["auto_approve"] is True
        assert _client("crawl_viewer").get("/api/v1/crawl/config").json()["auto_approve"] is True
        # 写回关闭，避免污染后续用例
        _client("crawl_sa").put("/api/v1/crawl/config/auto_approve", json={"enabled": False})


def _ok_check(monkeypatch):
    async def fake_ok(source, fetcher=None):
        return {"ok": True, "items": [{"name": "结构校验", "ok": True, "detail": "ok"},
                                      {"name": "robots.txt", "ok": True, "detail": "ok"},
                                      {"name": "种子可达性", "ok": True, "detail": "ok"},
                                      {"name": "选择器命中", "ok": True, "detail": "ok"}],
                "reject_reason": ""}
    monkeypatch.setattr("octoever.crawl.routes.run_auto_check", fake_ok)


# ───────────────────────── 漂移配置 / 运行态持久化 ─────────────────────────

def _strip_key(tenant_id, source_id, key):
    """直接把采集源某项从 Tenant.config 里抠掉，模拟旧版无该键的源。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == tenant_id).first()
        cfg = row.config
        for it in cfg.get("crawl_sources") or []:
            if it.get("id") == source_id:
                it.pop(key, None)
                break
        row.config = cfg
        session.commit()
    finally:
        session.close()


class TestDriftStore:
    def test_create_defaults_drift(self):
        src = _new_source()
        assert src["drift"] == {"enabled": False, "threshold": 50, "consecutive": 3, "channels": [],
                                # 受众闸门默认 'user'（零订阅时与 'tenant' 等价，见设计 §3.2）
                                "audience": "user"}
        assert src["drift_state"] == {"consecutive_low": 0, "last_rate": 100.0,
                                      "last_checked_at": "", "triggered": False}

    def test_create_normalizes_drift(self):
        src = _new_source(drift={"enabled": True, "threshold": 130, "consecutive": 0,
                                 "channels": ["webhook", "  ", "email"]})
        assert src["drift"]["threshold"] == 100  # 夹取到 100
        assert src["drift"]["consecutive"] == 1  # 夹取到 ≥1
        assert src["drift"]["channels"] == ["webhook", "email"]  # 去空白

    def test_update_edits_drift_merges(self):
        src = _new_source(drift={"enabled": True})
        updated = get_crawl_source_store().update(STORE, src["id"], {"drift": {"threshold": 30}})
        assert updated["drift"]["threshold"] == 30
        assert updated["drift"]["enabled"] is True  # 未传字段保留

    def test_update_clamps_drift_values(self):
        """PUT 越界 drift → update 路径与 create 同源钳制（防直接写库越界值）。"""
        src = _new_source(drift={"enabled": True, "threshold": 50, "consecutive": 3})
        updated = get_crawl_source_store().update(STORE, src["id"],
                                                  {"drift": {"threshold": 130, "consecutive": 0}})
        assert updated["drift"]["threshold"] == 100  # 夹取到 100
        assert updated["drift"]["consecutive"] == 1  # 夹取到 ≥1
        assert updated["drift"]["enabled"] is True   # 部分合并保留 base

    def test_update_old_source_without_drift_key_ok(self):
        """旧源无 drift 键 → update 补 dict 不崩。"""
        src = _new_source()
        _strip_key(STORE, src["id"], "drift")
        updated = get_crawl_source_store().update(STORE, src["id"], {"drift": {"threshold": 30}})
        assert updated["drift"]["threshold"] == 30

    def test_update_runtime_writes_internal_only(self):
        src = _new_source()
        state = {"consecutive_low": 2, "last_rate": 10.0, "last_checked_at": "2026-01-01T00:00:00",
                 "triggered": True}
        updated = get_crawl_source_store().update_runtime(STORE, src["id"], {"drift_state": state})
        assert updated["drift_state"] == state
        # 用户 update() 不触碰 drift_state
        renamed = get_crawl_source_store().update(STORE, src["id"], {"name": "改名"})
        assert renamed["drift_state"] == state
        assert renamed["drift_state"]["triggered"] is True

    def test_update_runtime_missing_source_returns_none(self):
        assert get_crawl_source_store().update_runtime(STORE, "cs_no_such", {"drift_state": {}}) is None


# ───────────────────────── parse_rules（v0.49：跨站源按 URL 归属的解析快照）─────────────────────────

# ───────────────────────── parse_from_ledger（v0.54：无归属源台账接管开关）─────────────────────────

class TestParseFromLedgerStore:
    """入库/更新布尔化 + 默认 false —— 与 content_crypt 同族（非敏感、不触发重审批、不进 _CONFIG_KEYS）。"""

    def test_create_default_false(self):
        assert _new_source()["parse_from_ledger"] is False
        assert _new_source(parse_from_ledger=True)["parse_from_ledger"] is True

    def test_update_bool_coerces_falsy(self):
        """布尔化（content_crypt 同口径）：0/"" 归 False，真值归 True，不落非布尔。
        （None 被 update 的 `is not None` 闸当作「不下发」跳过，与所有键同口径 —— 故不在此列。）"""
        it = _new_source()
        store = get_crawl_source_store()
        store.update(STORE, it["id"], {"parse_from_ledger": True})
        for falsy in (0, ""):
            got = store.update(STORE, it["id"], {"parse_from_ledger": falsy})["parse_from_ledger"]
            assert got is False, f"{falsy!r} 应归 False"
        assert store.update(STORE, it["id"], {"parse_from_ledger": 1})["parse_from_ledger"] is True

    def test_not_in_versioning_config_keys(self):
        from octoever.crawl.versioning import _CONFIG_KEYS
        assert "parse_from_ledger" not in _CONFIG_KEYS


class TestParseRulesStore:
    def test_create_normalized_domains_dedup_and_whitelist(self):
        """parse_rules 落库归一：domains bare_domain 去重保序，parse 只收站点级键；空规则条目丢弃。"""
        it = _new_source(parse_rules=[
            {"domains": ["https://example.com/a", "news.example.com", "example.com"],
             "parse": {"content_selector": ".detail", "max_pages": 99, "selector": " "}},
            {"domains": [], "parse": {"html_under_json": True}},
            "垃圾",
        ])
        assert it["parse_rules"] == [
            {"domains": ["example.com", "news.example.com"], "parse": {"content_selector": ".detail"}},
        ]

    def test_create_missing_parse_rules_empty(self):
        assert _new_source()["parse_rules"] == []

    def test_update_normalized_and_clear(self):
        it = _new_source()
        get_crawl_source_store().update(STORE, it["id"], {"parse_rules": [
            {"domains": ["gov.example"], "parse": {"selector": "ul a", "content_selector": ".c"}}]})
        got = get_crawl_source_store().get(STORE, it["id"])["parse_rules"]
        assert got == [{"domains": ["gov.example"], "parse": {"selector": "ul a", "content_selector": ".c"}}]
        get_crawl_source_store().update(STORE, it["id"], {"parse_rules": []})
        assert get_crawl_source_store().get(STORE, it["id"])["parse_rules"] == []


class TestComplianceParseRules:
    def test_full_check_skips_selector_for_rules_source(self):
        """装配异构源（parse_rules 非空 + base selector 对单站必 miss）→ 自动检查跳过 per-site 采样放行。"""
        src = _sample_source(parse={"selector": "table.rows tr"})  # base 命中在本页必失败
        src["parse_rules"] = [{"domains": ["gov.example"], "parse": {"selector": "div.g a"}}]
        fetcher = StubFetcher({
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/items": (200, "<html><body><p>无表格</p></body></html>"),
        })
        res = _StubRun(src, fetcher)
        assert res["ok"] is True
        sel = next(i for i in res["items"] if i["name"] == "选择器命中")
        assert sel["ok"] is True and "跳过" in sel["detail"]

    def test_selector_check_skip_does_not_probe(self):
        """_selector_check 直连：带合法规则 → 直接跳过，一个种子都不探测。"""
        import asyncio
        from octoever.crawl.compliance import _selector_check

        calls: list[str] = []

        async def fake_fetcher(url, *, timeout, user_agent):
            calls.append(url)
            return 200, "<html></html>"

        src = _sample_source(parse={"selector": "table.rows tr"})
        src["parse_rules"] = [{"domains": ["gov.example"], "parse": {"selector": "a"}}]
        ok, detail = asyncio.run(_selector_check(src, fake_fetcher, 5, "OctoEverDataBot/1.0"))
        assert ok is True and "跳过" in detail
        assert calls == []  # 不发起任何探测请求

    # ── JSONP 列表接口（v0.73）──
    # 2026-09-14 吉林省公安厅：`infogate.jl.gov.cn/govsearch/jsonp/zf_jd_list.jsp?callback=result`
    # 响应 `result({"num":210,"nPage":1,"data":[…]})`，被自动检查判「未返回可用条目」而拒审。
    _JL_BODY = ('result({"num":210,"nPage":1,"data":['
                '{"puburl":"http://xxgk.jl.gov.cn/a.html","title":"甲"},'
                '{"puburl":"http://xxgk.jl.gov.cn/b.html","title":"乙"}]})')

    def _run_check(self, payload, parse):
        import asyncio

        from octoever.crawl.compliance import _selector_check

        src = _sample_source(seeds=["https://gov.example/jsonp/list.jsp?page=1"], parse=parse)

        async def fetch(url, *, timeout, user_agent, method="GET", body=None):
            return 200, payload  # 形参 `body` 是请求体，别与外层 payload 撞名

        return asyncio.run(_selector_check(src, fetch, 5, "OctoEverDataBot/1.0"))

    def test_jsonp_list_interface_is_recognised(self):
        """JSONP 壳必须剥得掉 —— 不剥就是「引擎抓不到、审批也过不了」的死结（吉林那次）。"""
        ok, detail = self._run_check(self._JL_BODY, {
            "selector": "", "content_selector": ".detail", "pagination": "",
            "data_path": "data", "url_field": "puburl"})
        assert ok is True, detail
        assert "命中 2 个条目" in detail

    def test_callback_name_as_data_path_is_named_as_the_cause(self):
        """`data_path=result.data` 是最容易踩的那个坑（占位符就这么写的）：回调名是 URL 参数、
        **不是 JSON 字段**。文案必须点破 + 把响应顶层键列出来，否则用户只会看到「路径可能不匹配」。"""
        ok, detail = self._run_check(self._JL_BODY, {
            "selector": "", "content_selector": ".detail", "pagination": "",
            "data_path": "result.data", "url_field": "puburl"})
        assert ok is False
        assert "没落到数组" in detail and "顶层键是 num、nPage、data" in detail
        assert "回调函数名" in detail

    def test_non_json_response_is_a_separate_verdict(self):
        """「响应根本不是 JSON/JSONP」与「路径写错了」是两件事 —— 给用户的下一个动作完全不同。"""
        import asyncio

        from octoever.crawl.compliance import _selector_check

        src = _sample_source(parse={"selector": "", "content_selector": ".detail", "pagination": "",
                                    "data_path": "data", "url_field": "puburl"})

        async def fetch(url, *, timeout, user_agent, method="GET", body=None):
            return 200, "<html><body>这是个页面不是接口</body></html>"

        ok, detail = asyncio.run(_selector_check(src, fetch, 5, "OctoEverDataBot/1.0"))
        assert ok is False and "既不是 JSON" in detail and "接口地址而不是页面地址" in detail

    def test_selector_check_uses_post_for_post_seed(self):
        """声明 POST 直连的列表种子：探测**必须也发 POST**（发 GET 会被服务端拒 → 端到端批不下来）。

        与 legacy_tls 同族的坑：合规探测自建抓取通道，引擎改了它不改 = 「配好了却过不了自动检查」。
        """
        import asyncio
        import json
        from octoever.crawl.compliance import _selector_check

        seen: list[tuple] = []
        rows = [{"doc_pub_url": "https://gov.example/art/1.shtml"},
                {"doc_pub_url": "https://gov.example/art/2.shtml"}]

        async def fake_fetcher(url, *, timeout, user_agent, method="GET", body=None):
            seen.append((url, method, body))
            return 200, json.dumps({"code": 200, "data": {"list": rows}})

        src = _sample_source(seeds=["https://gov.example/irs/front/list"], parse={
            "selector": "", "content_selector": ".detail", "pagination": "",
            "data_path": "data.list", "url_field": "doc_pub_url",
            "request_method": "POST", "request_body": '{"pageNo":{n},"pageSize":20}',
        })
        ok, detail = asyncio.run(_selector_check(src, fake_fetcher, 5, "OctoEverDataBot/1.0"))
        assert ok is True, detail
        # 第 1 页的体（`{n}` 渲染成 1）—— 探测只探首页，不翻页
        assert seen == [("https://gov.example/irs/front/list", "POST", '{"pageNo":1,"pageSize":20}')]

    def test_compliance_probe_forwards_post_kwargs(self):
        """闭包通道同样要转发：`run_auto_check` 的默认 fetcher 签名漏了 method/body 就直接 TypeError。"""
        import asyncio
        import inspect
        import json
        from octoever.crawl import compliance

        captured: dict = {}

        async def fake(url, *, timeout, user_agent, method="GET", body=None, **kw):
            captured["method"], captured["body"] = method, body
            return 200, json.dumps({"code": 200, "data": {"list": [{"doc_pub_url": "https://gov.example/a"}]}})

        mp = pytest.MonkeyPatch()
        mp.setattr(compliance, "_httpx_fetcher", fake)
        try:
            src = _sample_source(seeds=["https://gov.example/irs/front/list"],
                                 allowed_domains=["gov.example"], parse={
                "selector": "", "content_selector": ".detail", "pagination": "",
                "data_path": "data.list", "url_field": "doc_pub_url",
                "request_method": "POST", "request_body": '{"pageNo":{n}}',
            })
            asyncio.run(compliance.run_auto_check(src))
        finally:
            mp.undo()
        assert captured == {"method": "POST", "body": '{"pageNo":1}'}
        p = inspect.signature(compliance._httpx_fetcher).parameters
        assert p["method"].default == "GET" and p["body"].default is None


# ───────────────────────── 采集源复制（POST /sources/{id}/duplicate）─────────────────────────

class TestDuplicateSource:
    """复制 = 服务端读**未脱敏**原源全量拷贝 → 复用 create() 落一条新 draft 源。

    核心断言是**凭据保真**：前端预填再 POST 这条路必然丢凭据（写侧「空值保留」按 source_id
    回填存量，新源没有存量可回填），所以复制只能由后端做 —— 这条测试就是防日后有人
    「顺手」把实现挪回前端。
    """

    @staticmethod
    def _with_credentials(**over):
        return _new_source(
            name="含凭据源",
            parse_from_ledger=True,  # v0.54：非默认值才验得出复制链路真搬了这个键
            fetch={
                "rate_per_min": 33, "timeout": 22, "retry": 3,
                "cookies": {"sid": "s3cr3t-cookie"},
                "login": {"username": "robot", "password": "p@ss"},
                "proxy": "http://user:pass@proxy.example:8080",
                "proxies": ["http://p1:1", "http://p2:2"],
                "headers": {"Authorization": "Bearer sk-abc", "X-Trace": "t1"},
            },
            output={
                "mode": "db", "target_table": "t_demo", "conflict_strategy": "update",
                "conn": {"db_type": "mysql", "host": "db.example", "port": "3306",
                         "user": "u", "pass": "conn-secret", "db_name": "d"},
            },
            **over,
        )

    def test_duplicate_copies_all_config_and_credentials(self, _users):
        c = _client("crawl_editor")
        base = c.post("/api/v1/crawl/sources", json=self._with_credentials()).json()
        # 复制前先搅乱运行时态：副本必须重置而非继承
        get_crawl_source_store().update_runtime(STORE, base["id"], {
            "drift_state": {"consecutive_low": 5, "last_rate": 12.0, "last_checked_at": "x", "triggered": True},
            "anti_crawl": {"paused": True, "paused_at": "x", "paused_until": "y",
                           "pause_reason": "反爬", "consecutive_blocks": 9, "last_blocked_at": "x"},
        })

        r = c.post(f"/api/v1/crawl/sources/{base['id']}/duplicate")
        assert r.status_code == 200
        dup = r.json()

        # ① 身份/审批态：全新 id、副本名、draft、未启用、不继承审批
        assert dup["id"] != base["id"]
        assert dup["name"] == "含凭据源（副本）"
        assert dup["status"] == STATUS_DRAFT
        assert dup["enabled"] is False
        assert dup["approved_by"] == "" and dup["approved_at"] == ""

        # ② 业务配置逐键相等
        for k in ("type", "seeds", "allowed_domains", "data_source_id", "respect_robots",
                  "user_agent", "parse", "parse_rules", "schedule", "incremental",
                  "content_crypt", "parse_from_ledger", "fetch_limit", "raw_retention_days", "crawl", "drift", "alerts"):
            assert dup[k] == base[k], f"复制丢失/篡改了 {k}"

        # ③ 运行时态重置（不继承原源的漂移/反爬暂停）
        fresh = get_crawl_source_store().get(STORE, dup["id"])
        assert fresh["drift_state"]["consecutive_low"] == 0
        assert fresh["drift_state"]["triggered"] is False
        assert fresh["anti_crawl"]["paused"] is False
        assert fresh["anti_crawl"]["consecutive_blocks"] == 0
        assert fresh["last_check"] == {"status": "", "checked_at": "", "items": []}

        # ④ 响应已脱敏（凭据不回流前端）
        assert dup["fetch"]["cookies"] == {}
        assert dup["fetch"]["login"] == {}
        assert dup["fetch"]["proxy"] == ""
        assert dup["fetch"]["proxies"] == []
        assert "Authorization" not in dup["fetch"]["headers"]
        assert dup["fetch"]["headers"]["X-Trace"] == "t1"  # 普通头保留回显
        assert dup["output"]["conn"]["pass"] == ""

        # ⑤ 凭据保真（store 直读，绕过脱敏）—— 这条是前端预填方案做不到的
        orig = get_crawl_source_store().get(STORE, base["id"])
        assert fresh["fetch"]["cookies"] == orig["fetch"]["cookies"] == {"sid": "s3cr3t-cookie"}
        assert fresh["fetch"]["login"] == orig["fetch"]["login"] == {"username": "robot", "password": "p@ss"}
        assert fresh["fetch"]["proxy"] == orig["fetch"]["proxy"] == "http://user:pass@proxy.example:8080"
        assert fresh["fetch"]["proxies"] == orig["fetch"]["proxies"] == ["http://p1:1", "http://p2:2"]
        assert fresh["fetch"]["headers"]["Authorization"] == "Bearer sk-abc"
        assert fresh["fetch"]["headers"]["X-Trace"] == "t1"
        assert fresh["output"]["conn"]["pass"] == "conn-secret"
        # 传输参数也原样带过（未归属源不被 _strip_transport 剥离）
        assert fresh["fetch"]["rate_per_min"] == 33
        assert fresh["fetch"]["timeout"] == 22

        # ⑥ 原源未被改动
        assert orig["name"] == "含凭据源"
        assert orig["drift_state"]["consecutive_low"] == 5

    def test_duplicate_name_override(self, _users):
        c = _client("crawl_editor")
        base = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        r = c.post(f"/api/v1/crawl/sources/{base['id']}/duplicate", json={"name": "  改名的副本  "})
        assert r.status_code == 200
        assert r.json()["name"] == "改名的副本"

    def test_duplicate_empty_body_uses_default_name(self, _users):
        """前端一律发 {}（部分客户端空 body 会 422）—— 无 name 时回落「原名（副本）」。"""
        c = _client("crawl_editor")
        base = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        r = c.post(f"/api/v1/crawl/sources/{base['id']}/duplicate", json={})
        assert r.status_code == 200
        assert r.json()["name"] == "示例列表页（副本）"

    def test_duplicate_viewer_forbidden(self, _users):
        c = _client("crawl_editor")
        base = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        r = _client("crawl_viewer").post(f"/api/v1/crawl/sources/{base['id']}/duplicate")
        assert r.status_code == 403

    def test_duplicate_requires_token(self, _users):
        c = _client("crawl_editor")
        base = c.post("/api/v1/crawl/sources", json=_sample_source()).json()
        r = TestClient(app).post(f"/api/v1/crawl/sources/{base['id']}/duplicate")
        assert r.status_code == 401

    def test_duplicate_missing_source_404(self, _users):
        r = _client("crawl_editor").post("/api/v1/crawl/sources/cs_nope/duplicate")
        assert r.status_code == 404


# ───────────────────────── 选择器语法闸门（v0.52，2026-09-11 湖北事故复盘） ─────────────────────────
#
# 事故：入口链接里配的标题选择器 `//div[@class="content"]//h2 ｜//div[@class="article"]//h2`
# 中 `｜` 是全角 U+FF5C（XPath 并集须用半角 `|`）→ 表达式非法 → 运行时 `_select` 吞成 0 命中 →
# 静默回退 `<title>`，用户只看到"抽不出来"。闸门把这一刻提前到保存时 400。
# 纯函数口径见 tests/test_crawl_selector_lint.py。

BAD_UNION = '//div[@class="content"]//h2 ｜//div[@class="article"]//h2'
GOOD_UNION = '//div[@class="content"]//h2 | //div[@class="article"]//h2'
_SRC = "/api/v1/crawl/sources"


class TestSelectorLintGate:
    def test_create_bad_title_selector_400_names_the_key(self, _users):
        r = _client("crawl_editor").post(_SRC, json=_sample_source(
            parse={"selector": "li.item a", "title_selector": BAD_UNION}))
        assert r.status_code == 400
        # 400 的 detail 是**纯字符串**且点名键 —— 前端把错误体拍平成一行文字，结构化 detail 会渲染成 [object Object]
        assert "标题选择器" in r.json()["detail"]
        assert "｜" in r.json()["detail"]

    def test_create_bad_entry_selector_400(self, _users):
        r = _client("crawl_editor").post(_SRC, json=_sample_source(
            parse={"selector": "div["}))
        assert r.status_code == 400
        assert "条目选择器" in r.json()["detail"]

    def test_create_bad_field_selector_400(self, _users):
        r = _client("crawl_editor").post(_SRC, json=_sample_source(
            parse={"selector": "li.item a", "fields": [{"name": "作者", "selector": BAD_UNION}]}))
        assert r.status_code == 400
        assert "作者" in r.json()["detail"]

    def test_create_bad_parse_rule_selector_400(self, _users):
        r = _client("crawl_editor").post(_SRC, json=_sample_source(
            parse_rules=[{"match": "example.com", "parse": {"content_selector": BAD_UNION}}]))
        assert r.status_code == 400
        assert "解析规则" in r.json()["detail"]

    def test_good_union_passes(self, _users):
        r = _client("crawl_editor").post(_SRC, json=_sample_source(
            parse={"selector": "li.item a", "title_selector": GOOD_UNION}))
        assert r.status_code == 200

    def test_pagination_template_and_json_paths_not_linted(self, _users):
        """`pagination` 是模板（`page/{n}`）、`data_path`/`url_field` 是 JSON 路径 ——
        误 lint 会把完全合法的配置判死（这是本闸门最危险的方向）。"""
        r = _client("crawl_editor").post(_SRC, json=_sample_source(
            parse={"selector": "li.item a", "pagination": "page/{n}",
                   "data_path": "result.data", "url_field": "url"}))
        assert r.status_code == 200

    def test_fullwidth_inside_quoted_literal_not_blocked(self, _users):
        """引号内的全角是合法的（`contains(text(),"（一）")`）—— 零误报的底线。"""
        r = _client("crawl_editor").post(_SRC, json=_sample_source(
            parse={"selector": '//h2[contains(text(),"（一）")]'}))
        assert r.status_code == 200

    def test_update_source_bad_selector_400(self, _users):
        c = _client("crawl_editor")
        src = c.post(_SRC, json=_sample_source()).json()
        r = c.put(f"{_SRC}/{src['id']}", json=_sample_source(
            parse={"selector": "li.item a", "title_selector": BAD_UNION}))
        assert r.status_code == 400
        assert "标题选择器" in r.json()["detail"]

    def test_preview_still_runs_with_bad_selector(self, _users, monkeypatch):
        """⚠️ **预览绝不能一起拦**：试抓是排查通道，草稿一错就 400 会把排查回路自己堵死
        （`_validate_source(lint_selectors=False)` 就是为这条留的开关）。"""
        async def fake_run(*a, **kw):
            return [{"_url": "https://example.com/a", "_title": "标题A", "content": "内容A"}]
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", fake_run)
        r = _client("crawl_editor").post("/api/v1/crawl/preview", json=_sample_source(
            parse={"selector": "li.item a", "title_selector": BAD_UNION}))
        assert r.status_code == 200
        assert r.json()["ok"] is True


class TestValidateSelectorsEndpoint:
    """POST /crawl/validate-selectors —— 行内提示的数据源（零 IO，不接预览限流器）。"""

    URL = "/api/v1/crawl/validate-selectors"

    def test_editor_ok_and_results_keyed_by_opaque_key(self, _users):
        r = _client("crawl_editor").post(self.URL, json={"selectors": {
            "title_selector": BAD_UNION, "selector": "li.item a", "fields.0": "div[",
        }})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False
        assert body["results"]["title_selector"]["ok"] is False
        assert body["results"]["title_selector"]["kind"] == "fullwidth"
        assert body["results"]["selector"] == {
            "ok": True, "kind": "ok", "message": "", "char": "", "code": "", "suggest": ""}
        assert body["results"]["fields.0"]["kind"] == "syntax"

    def test_warning_tier_returned_with_ok_true(self, _users):
        """警告级（语法能过但含引号外全角）**不拦**，但要回传 —— 否则行内提示无从渲染。"""
        r = _client("crawl_editor").post(self.URL, json={"selectors": {"s": "div ｜ p"}})
        body = r.json()
        assert body["ok"] is True
        assert body["results"]["s"]["ok"] is True
        assert body["results"]["s"]["kind"] == "fullwidth_warn"
        assert body["results"]["s"]["message"]

    def test_empty_selectors_omitted(self, _users):
        r = _client("crawl_editor").post(self.URL, json={"selectors": {"a": "", "b": "   "}})
        assert r.status_code == 200
        assert r.json() == {"ok": True, "results": {}}

    def test_viewer_forbidden(self, _users):
        r = _client("crawl_viewer").post(self.URL, json={"selectors": {"s": "li a"}})
        assert r.status_code == 403

    def test_requires_token(self, _users):
        assert TestClient(app).post(self.URL, json={"selectors": {"s": "li a"}}).status_code == 401

    def test_non_dict_selectors_400(self, _users):
        r = _client("crawl_editor").post(self.URL, json={"selectors": ["li a"]})
        assert r.status_code == 400
        assert "对象" in r.json()["detail"]

    def test_too_many_keys_400(self, _users):
        r = _client("crawl_editor").post(self.URL, json={
            "selectors": {f"k{i}": "li a" for i in range(65)}})
        assert r.status_code == 400
        assert "64" in r.json()["detail"]


class TestPreviewPaginationEndpoint:
    """POST /crawl/preview-pagination —— 分页模板配置期预览（零 IO，不接预览限流器）。"""

    URL = "/api/v1/crawl/preview-pagination"

    def test_editor_gets_expansion(self, _users):
        r = _client("crawl_editor").post(self.URL, json={
            "seed": "https://a.example/col/index.html", "template": "index_{n-1}.html",
            "max_pages": 4})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["kind"] == "numbered"
        assert [p["url"] for p in body["pages"]] == [   # max_pages=4 含种子 → 3 条生成页
            "https://a.example/col/index_1.html",
            "https://a.example/col/index_2.html",
            "https://a.example/col/index_3.html",
        ]

    def test_bare_placeholder_diagnosed(self, _users):
        """本次特性的核心：`{n}` 静默不翻页这件事必须被**说出来**。"""
        r = _client("crawl_editor").post(self.URL, json={
            "seed": "https://a.example/col/index.html", "template": "{n}"})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False and body["kind"] == "bare_placeholder"
        assert "静默不翻页" in body["message"]

    def test_viewer_forbidden(self, _users):
        r = _client("crawl_viewer").post(
            self.URL, json={"seed": "https://a.example", "template": "p{n}"})
        assert r.status_code == 403

    def test_requires_token(self, _users):
        r = TestClient(app).post(self.URL, json={"seed": "https://a.example", "template": "p{n}"})
        assert r.status_code == 401

    def test_missing_fields_do_not_500(self, _users):
        """入参全缺（前端首屏 / 清空输入）→ 恒 200 + 结构化结果，不能 500。"""
        r = _client("crawl_editor").post(self.URL, json={})
        assert r.status_code == 200 and r.json()["kind"] == "empty"

    def test_overlong_input_truncated_not_500(self, _users):
        """超长入参被钳制（端点无 IO，但不能让它变成内存放大器）。"""
        r = _client("crawl_editor").post(self.URL, json={
            "seed": "https://a.example/" + "x" * 5000, "template": "p{n}" + "y" * 5000})
        assert r.status_code == 200
        assert len(r.json()["pages"][0]["url"]) < 4200

    def test_non_string_fields_coerced(self, _users):
        """前端可能传来 null / 数字 → str() 兜住，不抛（种子为 null → 按缺种子处理）。"""
        r = _client("crawl_editor").post(self.URL, json={"seed": None, "template": 123})
        assert r.status_code == 200 and r.json()["kind"] == "no_seed"


class TestLinkUrlParseKeys:
    """`link_url_regex`/`link_url_template`（v0.85）的两处白名单 —— 漏一处就是**静默丢弃**。

    源级 `_normalize_parse` 是**硬编码闭合 dict**（不在返回里就没）；台账层要看 `_SITE_PARSE_KEYS`。
    两边都验，因为「配了却没存上」在本仓是反复栽过的形态。
    """

    RX = r"toXxs\('([0-9a-f]+)'\)"
    TPL = "/shga/wzXxfbGj/detail?pa={1}"

    def test_source_level_save_keeps_both_keys(self):
        it = _new_source(parse={"selector": "ul li a", "link_url_regex": self.RX,
                                "link_url_template": self.TPL})
        assert it["parse"]["link_url_regex"] == self.RX
        assert it["parse"]["link_url_template"] == self.TPL

    def test_missing_keys_default_to_empty(self):
        """缺键 → 空串（不是 None）：引擎 `(x or "").strip()` 与合规判定都按空串口径。"""
        parse = _new_source()["parse"]
        assert parse["link_url_regex"] == "" and parse["link_url_template"] == ""

    def test_non_string_input_is_treated_as_unset(self):
        """接口直调 / CSV 导入送来的 dict 若被 `str()` 成 Python repr 存下去，就是一条**必然编译失败**
        的假正则 —— 宁可当没配（同 `_request_body_value` 的判据）。"""
        it = _new_source(parse={"selector": "ul li a", "link_url_regex": {"a": 1},
                                "link_url_template": ["/d?pa={1}"]})
        assert it["parse"]["link_url_regex"] == "" and it["parse"]["link_url_template"] == ""

    def test_ledger_layer_carries_both_keys(self):
        """结构性键族：站点解析默认 / 入口链接 override 都要能带（同 data_path/url_field）。"""
        from octoever.crawl.source_store import _normalize_parse_rules, _normalize_site_parse

        site_parse = _normalize_site_parse({"selector": "ul li a", "link_url_regex": self.RX,
                                            "link_url_template": self.TPL})
        assert site_parse["link_url_regex"] == self.RX
        assert site_parse["link_url_template"] == self.TPL

        # 域名规则（站点解析默认快照）只带结构键 —— 这两把键属结构族，必须留住
        rules = _normalize_parse_rules([{"domains": ["example.com"], "parse": site_parse}])
        assert rules[0]["parse"]["link_url_regex"] == self.RX

        # URL 规则（入口链接 override）同样带得住
        rules2 = _normalize_parse_rules([{"urls": ["https://example.com/list"], "parse": site_parse}])
        assert rules2[0]["parse"]["link_url_template"] == self.TPL


class TestPreviewLinkUrlEndpoint:
    """POST /crawl/preview-link-url —— 链接正则配置期预览（零 IO，不接预览限流器）。"""

    URL = "/api/v1/crawl/preview-link-url"
    RX = r"toXxs\('([0-9a-f]+)'\)"
    TPL = "/shga/wzXxfbGj/detail?pa={1}"

    def test_valid_pair_passes(self, _users):
        r = _client("crawl_editor").post(self.URL, json={
            "link_url_regex": self.RX, "link_url_template": self.TPL})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["kind"] == "ok"
        # 候选属性顺序由后端下发，前端不自己列一份
        assert body["attr_order"] == ["href", "onclick", "data-url"]

    def test_unpaired_diagnosed(self, _users):
        r = _client("crawl_editor").post(self.URL, json={
            "link_url_regex": self.RX, "link_url_template": ""})
        assert r.status_code == 200
        assert r.json()["kind"] == "unpaired"

    def test_samples_are_tried_and_shown(self, _users):
        """贴几段真实属性值 → 回显拼出来的 URL（填完即见，不用先存再试抓）。"""
        r = _client("crawl_editor").post(self.URL, json={
            "link_url_regex": self.RX, "link_url_template": self.TPL,
            "samples": ["javascript:toXxs('aabbcc')", "#"]})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["tested"] is True
        assert body["results"] == [{"value": "javascript:toXxs('aabbcc')",
                                    "url": "/shga/wzXxfbGj/detail?pa=aabbcc"}]

    def test_zero_hit_samples_blocked(self, _users):
        r = _client("crawl_editor").post(self.URL, json={
            "link_url_regex": self.RX, "link_url_template": self.TPL, "samples": ["/a?id=1"]})
        assert r.status_code == 200
        assert r.json()["kind"] == "no_match"

    def test_viewer_forbidden(self, _users):
        r = _client("crawl_viewer").post(
            self.URL, json={"link_url_regex": self.RX, "link_url_template": self.TPL})
        assert r.status_code == 403

    def test_requires_token(self, _users):
        r = TestClient(app).post(self.URL, json={"link_url_regex": self.RX})
        assert r.status_code == 401

    def test_missing_fields_do_not_500(self, _users):
        """入参全缺（前端首屏 / 清空输入）→ 恒 200 + 结构化结果，不能 500。"""
        r = _client("crawl_editor").post(self.URL, json={})
        assert r.status_code == 200 and r.json()["kind"] == "empty"

    def test_non_string_fields_coerced(self, _users):
        r = _client("crawl_editor").post(self.URL, json={
            "link_url_regex": None, "link_url_template": 123})
        assert r.status_code == 200 and r.json()["kind"] == "empty"

    def test_overlong_input_truncated_not_500(self, _users):
        """超长入参被钳制（端点无 IO，但不能让它变成内存放大器）。"""
        r = _client("crawl_editor").post(self.URL, json={
            "link_url_regex": "x" * 5000, "link_url_template": "/d?pa={1}" + "y" * 5000})
        assert r.status_code == 200
        assert r.json()["kind"] in ("group_count", "bad_regex")

    def test_samples_capped(self, _users):
        """样本最多 20 条 —— 不接预览限流，尺寸上限就是唯一的护栏。"""
        r = _client("crawl_editor").post(self.URL, json={
            "link_url_regex": self.RX, "link_url_template": self.TPL,
            "samples": ["javascript:toXxs('%02x')" % i for i in range(50)]})
        assert r.status_code == 200
        assert len(r.json()["results"]) <= 5  # _SHOWN


class TestPreviewSelectorHits:
    """试抓预览的 `selector_hits`（v0.52）：面板徽标改吃**服务端**计数后的数据源。

    此前徽标是 iframe 本地按草稿数 DOM —— 与运行时 lxml 是两套引擎，且只能数列表页，
    title/content 选择器作用在详情页上根本覆盖不到。
    """

    def _preview(self, monkeypatch, stats_writer, **parse_over):
        async def fake_run(*a, **kw):
            stats_writer(kw["stats"])
            return [{"_url": "https://example.com/a", "_title": "标题", "content": "正文"}]
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", fake_run)
        parse = {"selector": "li.item a"}
        parse.update(parse_over)
        return _client("crawl_editor").post(
            "/api/v1/crawl/preview?fetch_limit=5", json=_sample_source(parse=parse)).json()

    @staticmethod
    def _samples(stats):
        stats["first_html"] = ('<ul><li class="item"><a href="/a">A</a></li>'
                               '<li class="item"><a href="/b">B</a></li></ul>')
        stats["first_url"] = "https://example.com/list"
        stats["detail_html"] = ('<html><body><h2 class="t">标题</h2>'
                                '<div class="content mt20">正文</div></body></html>')
        stats["detail_url"] = "https://example.com/a"

    def test_counts_per_page_kind(self, _users, monkeypatch):
        body = self._preview(monkeypatch, self._samples, title_selector="h2.t",
                             content_selector="div.content")
        hits = {h["key"]: h for h in body["selector_hits"]}
        assert hits["selector"]["page"] == "list" and hits["selector"]["count"] == 2
        assert hits["title_selector"]["page"] == "detail" and hits["title_selector"]["count"] == 1
        assert hits["content_selector"]["count"] == 1

    def test_exact_class_equality_trap_only_bites_xpath(self, _users, monkeypatch):
        """**只有真实页面判得出的那一类**（语法完全合法，故 lint 永远抓不到）。

        样本页里是 `<div class="content mt20">`：
        - CSS `div.content` 按**类列表**匹配 → 1 命中；
        - XPath `//div[@class="content"]` 是**精确等值** → 0 命中。
        同一个意图两种语法结果相反 —— 湖北事故的第二半就是撞在这里（第一半是全角 `｜`）。
        """
        css = self._preview(monkeypatch, self._samples, content_selector="div.content")
        xp = self._preview(monkeypatch, self._samples, content_selector='//div[@class="content"]')
        assert {h["key"]: h for h in css["selector_hits"]}["content_selector"]["count"] == 1
        h = {x["key"]: x for x in xp["selector_hits"]}["content_selector"]
        assert h["count"] == 0 and "0 命中" in h["error"]

    def test_detail_html_never_leaks_into_payload(self, _users, monkeypatch):
        """`detail_html` 上限 2MB 且与 `html` 高度重复 —— 进 payload 会让 Redis 快照值翻倍。"""
        body = self._preview(monkeypatch, self._samples, title_selector="h2.t")
        assert "detail_html" not in body
        assert "标题" in body["html"] or body["html"]  # 列表页样本照常回传

    def test_invalid_selector_reports_error_not_zero(self, _users, monkeypatch):
        """非法表达式 → `count: None` + error。**不能是 0**：「选择器写错」与「页面里没有」
        给用户的下一步动作完全相反。"""
        body = self._preview(monkeypatch, self._samples, title_selector=BAD_UNION)
        h = {x["key"]: x for x in body["selector_hits"]}["title_selector"]
        assert h["count"] is None
        assert "选择器无效" in h["error"] and "XPathEvalError" in h["error"]

    def test_missing_sample_page_reported_not_zero(self, _users, monkeypatch):
        """只抓到列表页（详情页没走到）→ 详情项说明原因，而不是假 0。"""
        def only_list(stats):
            stats["first_html"] = "<ul><li class=\"item\"><a href=\"/a\">A</a></li></ul>"
            stats["first_url"] = "https://example.com/list"
        body = self._preview(monkeypatch, only_list, title_selector="h2.t")
        h = {x["key"]: x for x in body["selector_hits"]}["title_selector"]
        assert h["count"] is None and "未抓到样本页" in h["error"]

    def test_disabled_field_reported_as_not_run(self, _users, monkeypatch):
        """「默认抓取字段」关掉标题 → 选择器整段不执行。不说清的话，用户会把"没跑"读成"选择器坏了"。"""
        body = self._preview(monkeypatch, self._samples,
                             title_selector="h2.t", include_title=False)
        h = {x["key"]: x for x in body["selector_hits"]}["title_selector"]
        assert h["count"] is None and "未勾选" in h["error"]

    def test_attachment_selector_still_runs_when_content_off(self, _users, monkeypatch):
        """v0.70 解绑：正文关**不再**等于附件不下载 —— 附件选择器照常执行、照常计数。

        旧断言是「未勾选/未执行」，那是从「正文关 = 不要正文」推出来的，并非契约原文（契约只讲
        「每页仍产出一行、正文留空」），而且与「取材」档的文案「只下载原件，不并入正文」正面冲突。
        真跑过却报 0 命中是**有效诊断**；报「未执行」反而把用户引去改一条其实生效的配置。
        """
        def detail(stats):
            stats["detail_html"] = '<div class="content"><a href="/a.pdf">甲.pdf</a></div>'
            stats["detail_url"] = "https://example.com/a"
        body = self._preview(monkeypatch, detail,
                             content_selector=".content", attachment_selector="div.content a",
                             include_content=False)
        h = {x["key"]: x for x in body["selector_hits"]}["attachment_selector"]
        assert h["count"] == 1 and h["page"] == "detail"

    def test_attachment_selector_counted_on_detail_sample(self, _users, monkeypatch):
        """正文开着 → 附件选择器按**详情页样本**计数（与正文选择器同页同口径）。"""
        def detail(stats):
            stats["detail_html"] = ('<div class="content"><a href="/a.pdf">甲.pdf</a>'
                                    '<a href="/b.docx">乙.docx</a></div>')
            stats["detail_url"] = "https://example.com/a"
        body = self._preview(monkeypatch, detail, attachment_selector="div.content a")
        h = {x["key"]: x for x in body["selector_hits"]}["attachment_selector"]
        assert h["count"] == 2 and h["page"] == "detail"

    def test_attachment_selector_zero_but_embedded_js_array_has_docs(self, _users, monkeypatch):
        """v0.72：附件选择器 0 命中**不等于**收不到附件 —— 地址可能只写在页面 JS 的媒体数组里。

        辽宁形态：DOM 里的附件链接是 `document.write` 现拼的 → 样本页 `<a>` 恒 0。若面板只报一个
        干巴巴的「样本页上 0 命中」，用户会照着这个其实跑得通的 0 去改选择器（湖北事故的同族假信号）。
        """
        def detail(stats):
            stats["detail_html"] = (
                '<div class="content"><p>正文</p><div class="news-attachment"></div></div>'
                "<script>var m=[];m.push({'src':'/gat/x.docx','title':'甲通知.docx'});</script>")
            stats["detail_url"] = "https://example.com/a"
        body = self._preview(monkeypatch, detail, attachment_selector="div.content a")
        h = {x["key"]: x for x in body["selector_hits"]}["attachment_selector"]
        assert h["count"] == 0                      # 选择器确实是 0（不是坏，是页面上真没有）
        assert "JS 内嵌数组里有 1 个文档链接" in h["error"]

    def test_other_keys_zero_hit_message_unchanged(self, _users, monkeypatch):
        """这条提示**只给附件选择器**：正文/标题选择器 0 命中就是 0 命中，没有第二条来源。"""
        def detail(stats):
            stats["detail_html"] = "<div class='x'></div><script>var m=[];m.push({'src':'/a.pdf'});</script>"
            stats["detail_url"] = "https://example.com/a"
        body = self._preview(monkeypatch, detail, content_selector="div.content",
                             attachment_selector="div.content a")
        hits = {x["key"]: x for x in body["selector_hits"]}
        assert hits["content_selector"]["error"] == "样本页上 0 命中"
        # 同一条正文 0 命中，但附件那条要带上 JS 数组的提示
        assert "JS 内嵌数组" in hits["attachment_selector"]["error"]

    def test_draft_differs_from_effective(self, _users, monkeypatch):
        """**事故的形状**：站点台账/入口链接覆盖了源级，服务端按台账抽 0，而用户本地草稿看着没问题。
        故必须 both：按生效值数 + 对草稿另数一份，并标 `used:false`（用的不是你填的那个）。"""
        def with_ledger(stats):
            self._samples(stats)
            stats["parse_used"] = [
                {"url": "https://example.com/a", "stage": "detail", "source": "site:example.com",
                 "selector": "li.item a", "title_selector": BAD_UNION, "content_selector": ""},
            ]
        body = self._preview(monkeypatch, with_ledger, title_selector="h2.t")
        h = {x["key"]: x for x in body["selector_hits"]}["title_selector"]
        assert h["used"] is True          # 生效值 ≠ 草稿值
        assert h["selector"] == BAD_UNION  # 面板要显示的是**服务端用的那个**
        assert h["count"] is None and "选择器无效" in h["error"]
        assert h["draft"] == "h2.t" and h["draft_count"] == 1  # 草稿在同一张样本页上另数一份
        assert h["source"] == "site:example.com"

    def test_same_value_marks_not_used(self, _users, monkeypatch):
        body = self._preview(monkeypatch, self._samples, title_selector="h2.t")
        h = {x["key"]: x for x in body["selector_hits"]}["title_selector"]
        assert h["used"] is False and h["draft_count"] is None

    # ── Jpage 内嵌列表：条目选择器必须数在**派生文档**上 ──

    @staticmethod
    def _jpage_samples(stats):
        """原始页无列表 DOM（选择器在其上恒 0）、派生文档有 —— 两者并存时的口径分叉。"""
        stats["first_html"] = ('<html><body><div class="list"></div>'
                               '<script type="text/xml"><recordset><record><![CDATA['
                               '<li class="item"><a href="/a">A</a></li>]]></record></recordset>'
                               '</script></body></html>')
        stats["first_url"] = "https://example.com/list"
        stats["list_parse_html"] = ('<!DOCTYPE html><html><body><li class="item"><a href="/a">A</a></li>'
                                    '<li class="item"><a href="/b">B</a></li></body></html>')
        stats["list_parse_url"] = "https://example.com/list"
        stats["list_parse_records"] = 2

    def test_jpage_counts_on_derived_document(self, _users, monkeypatch):
        """数在原始 first_html 上会显示「条目选择器 0 命中」而引擎其实抽到 2 条 —— 事故的镜像形态。"""
        body = self._preview(monkeypatch, self._jpage_samples)
        h = {x["key"]: x for x in body["selector_hits"]}["selector"]
        assert h["count"] == 2 and h["error"] == ""

    def test_jpage_derived_document_exposed_for_panel(self, _users, monkeypatch):
        """面板要渲染派生 DOM（原始页会被剥掉 <script>，在那上面高亮永远出不来）。"""
        body = self._preview(monkeypatch, self._jpage_samples)
        assert body["jpage"]["records"] == 2
        assert 'class="item"' in body["jpage"]["html"]
        # 原始页仍照常回传（含内嵌 script）：归档/对照基准不能被派生文档顶掉
        assert 'type="text/xml"' in body["html"]
        assert 'type="text/xml"' not in body["jpage"]["html"]

    def test_jpage_absent_when_not_derived(self, _users, monkeypatch):
        """未派生（普通页面）→ jpage 为 None，条目数照旧数在 first_html 上（逐字节回归）。"""
        body = self._preview(monkeypatch, self._samples)
        assert body["jpage"] is None
        assert {x["key"]: x for x in body["selector_hits"]}["selector"]["count"] == 2

    def test_empty_selector_reports_fallback_chain(self, _users, monkeypatch):
        body = self._preview(monkeypatch, self._samples)
        h = {x["key"]: x for x in body["selector_hits"]}["content_selector"]
        assert h["count"] is None and "回退链" in h["error"]

    def test_always_four_entries_with_stable_shape(self, _users, monkeypatch):
        """空 stats（引擎啥也没抓到）也发四项 —— 面板按固定键渲染，少一项就错位。

        顺序即面板渲染顺序，且 `attachment_selector`（v0.63 附件正文）恒在末位不动前面的键。
        """
        body = self._preview(monkeypatch, lambda s: None)
        assert [h["key"] for h in body["selector_hits"]] == \
            ["selector", "title_selector", "content_selector", "attachment_selector"]


# ───────────────────────── 选择器「验一下」（匹配级） ─────────────────────────

class TestVerifySelectors:
    """`POST /crawl/verify-selectors` —— 输入框旁「验一下」的后端。

    与 `/preview` 的分工：预览返回整页样本与日志；本端点只回**逐键计数**（三态），
    且缓存 key **剥掉选择器键**（改一个字再点必须复用样本页）。
    """

    URL = "/api/v1/crawl/verify-selectors"

    @pytest.fixture(autouse=True)
    def _verify_cache_off(self, monkeypatch):
        """默认禁缓存：真实 Redis 快照跨用例复用会让 run_crawl 桩不再被调、断言静默落空。"""
        import octoever.crawl.routes as _routes
        monkeypatch.setattr(_routes, "verify_cache_get", lambda key: None)
        monkeypatch.setattr(_routes, "verify_cache_set", lambda *a, **k: False)

    @staticmethod
    def _default_samples(stats):
        stats["fetched"] = 2
        stats["first_html"] = ('<ul><li class="item"><a href="/a">A</a></li>'
                               '<li class="item"><a href="/b">B</a></li></ul>')
        stats["first_url"] = "https://example.com/list"
        stats["detail_html"] = ('<html><body><h2 class="t">标题</h2>'
                                '<div class="content"><a href="/a.pdf">甲.pdf</a></div></body></html>')
        stats["detail_url"] = "https://example.com/a"

    def _verify(self, monkeypatch, parse, stats_writer=None, **over):
        """发一次校验。`stats_writer` 缺省 = 列表页 + 详情页两份样本齐全；
        传 `lambda s: None` = 引擎什么样本页都没抓到。"""
        writer = self._default_samples if stats_writer is None else stats_writer
        async def fake_run(*a, **kw):
            writer(kw["stats"])
            return [{"_url": "https://example.com/a", "_title": "标题", "content": "正文"}]
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", fake_run)
        return _client("crawl_editor").post(
            self.URL, json=_sample_source(parse=parse, **over))

    def test_three_states_hit_zero_invalid(self, _users, monkeypatch):
        """命中 / 0 命中 / 选择器无效 三态必须分得开（None ≠ 0 是硬纪律）。"""
        r = self._verify(monkeypatch, {
            "selector": "li.item a",
            "title_selector": "h2.t",
            "content_selector": "div.nope",          # 语法合法、页面上真没有
            "attachment_selector": BAD_UNION,        # 语法就错
        })
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["cached"] is False
        res = body["results"]
        assert res["selector"]["count"] == 2
        assert res["title_selector"]["count"] == 1
        assert res["content_selector"]["count"] == 0
        assert res["attachment_selector"]["count"] is None
        assert "选择器无效" in res["attachment_selector"]["error"]
        # 0 命中是一条**结论**，不是错误：error 只放解释文案，前端据 count==0 判琥珀
        assert "0 命中" in res["content_selector"]["error"]

    def test_cache_hit_does_not_touch_site_nor_quota(self, _users, monkeypatch):
        """缓存命中 ⇒ 完全不真抓、也**不**扣限流额度（与 /preview 的刻意反向，见端点 docstring）。"""
        import octoever.crawl.routes as _routes

        samples = {"ok": True, "fetched": 1, "list_html": "<ul><li class='item'><a href='/a'>A</a></li></ul>",
                   "list_url": "https://example.com/list",
                   "detail_html": '<div class="content">正文</div>',
                   "detail_url": "https://example.com/a"}
        monkeypatch.setattr(_routes, "verify_cache_get", lambda key: dict(samples))
        quota = []
        monkeypatch.setattr(_routes, "allow_preview",
                            lambda *a, **k: quota.append(1))

        async def must_not_run(*a, **kw):
            raise AssertionError("缓存命中不应真打目标站")
        monkeypatch.setattr(_routes, "run_crawl", must_not_run)

        r = _client("crawl_editor").post(self.URL, json=_sample_source(
            parse={"selector": "li.item a", "content_selector": "div.content"}))
        assert r.status_code == 200
        body = r.json()
        assert body["cached"] is True
        assert body["results"]["selector"]["count"] == 1
        assert body["results"]["content_selector"]["count"] == 1
        assert quota == [], "缓存命中不得消耗预览额度"

    def test_cache_miss_writes_thin_sample_only(self, _users, monkeypatch):
        """写缓存的必须是**瘦样本**（不含整页 payload）—— 否则每次命中都反序列化 ≤2MB。"""
        import octoever.crawl.routes as _routes
        written = {}

        def record(key, value, ttl=None):
            written.update(key=key, value=value)
            return False
        monkeypatch.setattr(_routes, "verify_cache_set", record)
        r = self._verify(monkeypatch, {"selector": "li.item a"})
        assert r.status_code == 200
        assert set(written["value"]) == {"ok", "fetched", "list_html", "list_url",
                                         "detail_html", "detail_url"}
        assert "items" not in written["value"] and "logs" not in written["value"]

    def test_rate_limited_returns_429_with_retry_after(self, _users, monkeypatch):
        import octoever.crawl.routes as _routes

        def deny(*a, **k):
            raise _routes.RateLimitedError("试抓预览过于频繁", retry_after=17)
        monkeypatch.setattr(_routes, "allow_preview", deny)
        r = self._verify(monkeypatch, {"selector": "li.item a"})
        assert r.status_code == 429
        assert r.headers.get("Retry-After") == "17"

    def test_timeout_returns_ok_false(self, _users, monkeypatch):
        import asyncio
        import octoever.crawl.routes as _routes
        monkeypatch.setattr(_routes, "_PREVIEW_TIMEOUT_SECONDS", 0.01)

        async def slow(*a, **kw):
            await asyncio.sleep(5)
        monkeypatch.setattr(_routes, "run_crawl", slow)
        r = _client("crawl_editor").post(self.URL, json=_sample_source(parse={"selector": "li.item a"}))
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False and body["cached"] is False
        assert "超时" in body["message"]

    def test_exception_returns_ok_false(self, _users, monkeypatch):
        async def boom(*a, **kw):
            raise RuntimeError("fetch exploded")
        monkeypatch.setattr("octoever.crawl.routes.run_crawl", boom)
        r = _client("crawl_editor").post(self.URL, json=_sample_source(parse={"selector": "li.item a"}))
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False and "fetch exploded" in body["message"]

    def test_viewer_forbidden(self, _users):
        r = _client("crawl_viewer").post(self.URL, json=_sample_source(parse={"selector": "li.item a"}))
        assert r.status_code == 403

    def test_disabled_field_reports_not_run(self, _users, monkeypatch):
        r = self._verify(monkeypatch, {"title_selector": "h2.t", "include_title": False})
        row = r.json()["results"]["title_selector"]
        assert row["count"] is None and "未勾选" in row["error"]

    def test_single_page_list_selector_not_applicable(self, _users, monkeypatch):
        """单页源没有列表阶段 ⇒ 条目选择器写「不适用」，别写成"重试"（那是让用户做无用功）。"""
        def detail_only(stats):   # 单页源的种子直接进详情阶段，引擎不会留下列表页样本
            stats["detail_html"] = '<div class="content">正文</div>'
            stats["detail_url"] = "https://example.com/a"
        r = self._verify(monkeypatch, {"selector": "li.item a"}, stats_writer=detail_only,
                         type="single_page")
        row = r.json()["results"]["selector"]
        assert row["count"] is None and "不适用" in row["error"]

    def test_fields_only_when_selector_present(self, _users, monkeypatch):
        r = self._verify(monkeypatch, {
            "fields": [{"name": "作者", "selector": "span.author"},
                       {"name": "空字段", "selector": ""}],
        })
        res = r.json()["results"]
        assert "fields.0" in res and res["fields.0"]["count"] == 0
        assert "fields.1" not in res, "空选择器不该出现（输入框旁本来就没有可点的按钮）"

    def test_verify_cache_key_strips_selectors_only(self):
        """key 口径：选择器键剥掉（改一个字复用样本页）；抓取/解析结构键保留（否则拿旧样本骗人）。"""
        from octoever.crawl.preview_cache import verify_cache_key

        def key(parse):
            return verify_cache_key("default", "crawl_editor",
                                    {"type": "list_page", "seeds": ["https://example.com/l"],
                                     "parse": parse}, 3, "")

        base = {"selector": "li.item a", "title_selector": "h2.t", "pagination": ""}
        assert key(base) == key({**base, "selector": "li.item b"})
        assert key(base) == key({**base, "title_selector": "h3.t"})
        # 结构键变了 ⇒ 样本页会变 ⇒ 必须换 key
        assert key(base) != key({**base, "data_path": "$.data.list"})
        assert key(base) != key({**base, "pagination": "index_{n}.html"})
        # 自定义字段：只剥 selector，字段名/类型仍在 key 里
        f1 = {**base, "fields": [{"name": "作者", "selector": "span.a", "type": "text"}]}
        assert key(f1) == key({**base, "fields": [{"name": "作者", "selector": "span.b", "type": "text"}]})
        assert key(f1) != key({**base, "fields": [{"name": "来源", "selector": "span.a", "type": "text"}]})


# ───────────────────────── 目标表名（落库） ─────────────────────────

class TestTargetTableName:
    """表名会**裸拼**进 DDL ⇒ 只放 ASCII；留空则由系统按「crawl_源ID后6位」生成。

    生成只在**建源时做一次**：表名必须按源稳定（增量去重 / 下游联动 / `_ext` 结果表都按它定位），
    ⛔ 不能在落库时重算。
    """

    def test_blank_table_gets_readable_default(self):
        src = _new_source(output={"mode": "db", "target_table": ""})
        tt = src["output"]["target_table"]
        assert re.fullmatch(r"crawl_[a-z0-9]{6}", tt), tt
        assert tt.endswith(src["id"][-6:])

    def test_default_is_stable_across_reads(self):
        src = _new_source(output={"mode": "db"})
        tt = src["output"]["target_table"]
        assert get_crawl_source_store().get(STORE, src["id"])["output"]["target_table"] == tt

    def test_explicit_table_kept_verbatim(self):
        src = _new_source(output={"mode": "db", "target_table": "crawl_manual"})
        assert src["output"]["target_table"] == "crawl_manual"

    def test_non_ascii_table_rejected_before_run(self, _users):
        """中文表名在保存时就 400 —— ⛔ 别等落库时静默回退成源 id（界面/库里两个名字）。"""
        r = _client("crawl_editor").post(
            "/api/v1/crawl/sources",
            json=_sample_source(output={"mode": "db", "target_table": "新浪测试1022"}))
        assert r.status_code == 400, r.text
        assert "字母、数字、下划线" in r.json()["detail"]

    def test_suggest_is_source_id_only(self):
        """2026-10-22 简化：名字只留 `crawl_` + 源 ID 后 6 位（类型/日期不再进表名）。"""
        from octoever.crawl.versioning import suggest_table_name
        assert suggest_table_name(source_id="cs_abc123def456") == "crawl_def456"

    def test_clearing_table_reverts_to_auto_name(self):
        """清空表名 = 改回自动命名（2026-10-22 用户反馈：以前空串被 `_merge_output` 静默忽略，
        界面写着「留空则自动命名」却永远清不掉旧长表名）。"""
        from octoever.crawl.versioning import suggest_table_name
        store = get_crawl_source_store()
        src = _new_source(output={"mode": "db", "target_table": "crawl_list_page_20261022_deadbe"})
        assert store.update(STORE, src["id"], {"output": {"target_table": ""}})
        stored = store.get(STORE, src["id"])["output"]["target_table"]
        assert stored == "", f"空表名必须真落空，不能保留旧值: {stored!r}"
        # 落库路径按源 ID 现算，同源恒同名
        assert suggest_table_name(source_id=src["id"]) == "crawl_" + src["id"][-6:]
