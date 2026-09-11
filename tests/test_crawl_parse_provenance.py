"""试抓预览「实际生效解析」出处回传（_match_rule_for / _note_parse_used）测试。

背景（2026-09-11 真故障）：源级正文选择器被站点台账 parse_default 按键无条件盖掉，而
试抓面板里的命中徽标是**浏览器本地拿草稿选择器数 DOM**、与服务端提取无关 —— 面板显示
「命中 1 ✓」，正式 run 却按站点规则抽出 0，用户只看到 content=0 无从归因。

本组锁死两件事：
- `_match_rule_for` 与 `_resolve_parse_for` 的选择口径严格一致（重构后逐字节等价）；
- `stats["parse_used"]` 只说真话：值来自哪一层、被盖掉的键只有「值真的不同」才列，
  且**只在 preview 记**（正式 run 的 stats 要落 quality_flags，不能混进诊断字段）。
"""

import asyncio

from octoever.crawl.engine import (
    _PARSE_USED_MAX,
    _match_rule_for,
    _note_parse_used,
    _resolve_parse_for,
    run_crawl,
)

STORE = "default"


class StubFetcher:
    """按 URL 返回 (status, body) 的抓取器桩；记录调用序列（仿 test_crawl_seen）。"""

    def __init__(self, mapping=None, fail=None):
        self.mapping = mapping or {}
        self.fail = set(fail or [])
        self.calls = []

    async def fetch(self, url):
        self.calls.append(url)
        if url in self.fail:
            raise ConnectionError("conn refused")
        return self.mapping.get(url, (404, ""))


def _rule_source(**over):
    """list_page 源 + 一条命中 example.com 的站点解析规则。

    源级 content_selector 与站点级**不同**、title_selector 与站点级**相同** —— 正好覆盖
    「被盖掉」与「站点也声明了但同值」两种情形。
    """
    src = {
        "id": "cs_rulesrc",
        "name": "解析出处测试源",
        "status": "approved",
        "enabled": True,
        "type": "list_page",
        "seeds": ["https://example.com/list"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {
            "selector": "li.item a",
            "content_selector": ".src-content",
            "title_selector": ".same-title",
        },
        "parse_rules": [{
            "domains": ["example.com"],
            "parse": {"content_selector": ".site-content", "title_selector": ".same-title"},
        }],
        "raw_retention_days": 7,
    }
    src.update(over)
    return src


LIST_HTML = ('<html><head><title>列表页</title></head><body>'
             '<ul><li class="item"><a href="/a">甲</a></li></ul></body></html>')
# 同一页同时放源级与站点级两种正文容器 —— 抽到哪个就是哪层在生效（端到端证明，非仅看记账）
DETAIL_A = ('<html><head><title>详情甲</title></head><body>'
            '<div class="src-content">源级正文</div>'
            '<div class="site-content">站点正文</div></body></html>')


# ───────────────────────── _match_rule_for / _resolve_parse_for ─────────────────────────

def test_match_rule_for_picks_first_hit_and_merges():
    rules = [
        {"domains": ["other.com"], "parse": {"content_selector": ".other"}},
        {"domains": ["example.com"], "parse": {"content_selector": ".site"}},
    ]
    hit = _match_rule_for("https://news.example.com/a", rules)
    assert hit is rules[1]                      # 首条命中即返回
    assert hit is _match_rule_for("https://example.com/a", rules)  # 子域同判（host_in_allowed）

    eff = _resolve_parse_for("https://example.com/a", {"content_selector": ".src"}, rules)
    assert eff["content_selector"] == ".site"   # 规则键覆盖源级
    assert eff is not rules[1]["parse"]         # 返回新 dict，不改入参


def test_match_rule_for_none_paths_fall_back_to_base():
    base = {"content_selector": ".src"}
    assert _match_rule_for("https://example.com/a", []) is None
    assert _match_rule_for("not-a-url", [{"domains": ["example.com"], "parse": {}}]) is None
    assert _match_rule_for("https://example.com/a", [{"domains": [], "parse": {}}]) is None
    assert _match_rule_for("https://example.com/a", [{"domains": ["other.com"], "parse": {}}]) is None
    # 无命中 → 原样返回 base（同一对象，既有快路径行为不变）
    assert _resolve_parse_for("https://other.com/a", base, [{"domains": ["example.com"], "parse": {}}]) is base


# ───────────────────────── stats["parse_used"]（preview） ─────────────────────────

def test_preview_records_parse_used_with_site_provenance(tmp_path):
    src = _rule_source()
    f = StubFetcher({"https://example.com/list": (200, LIST_HTML),
                     "https://example.com/a": (200, DETAIL_A)})
    stats: dict = {}
    items = asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                                  stats=stats, preview=True))

    # 端到端：抽到的是**站点级**容器的正文 —— 证明记账说的就是真跑的那个选择器
    assert [i["content"] for i in items] == ["站点正文"]

    used = stats["parse_used"]
    list_rows = [r for r in used if r["stage"] == "list"]
    detail_rows = [r for r in used if r["stage"] == "detail"]
    assert len(list_rows) == 1 and len(detail_rows) == 1

    assert list_rows[0]["source"] == "site:example.com"
    assert list_rows[0]["selector"] == "li.item a"      # 规则未声明 selector → 落回源级
    # 列表阶段的**选链**用 selector（未被盖），但正文键在这一层同样被规则盖掉了 —— 照记，
    # 面板的卡级汇总要靠它（「本卡 N 项被接管」不该漏掉列表阶段看到的那次）
    assert list_rows[0]["overridden"] == ["content_selector"]
    assert list_rows[0]["title_selector"] == ".same-title"   # 两层同值 → 不算被盖

    d = detail_rows[0]
    assert d["url"] == "https://example.com/a"
    assert d["content_selector"] == ".site-content"     # 实际生效值 = 站点级
    assert d["title_selector"] == ".same-title"
    assert d["source"] == "site:example.com"
    # 只有**值真的不同**的键才算「被盖掉」：title 两层同值 → 不进 overridden
    assert d["overridden"] == ["content_selector"]


def test_preview_parse_used_empty_overridden_when_values_agree(tmp_path):
    src = _rule_source()
    src["parse"]["content_selector"] = ".site-content"   # 源级与站点级同值
    f = StubFetcher({"https://example.com/list": (200, LIST_HTML),
                     "https://example.com/a": (200, DETAIL_A)})
    stats: dict = {}
    asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                          stats=stats, preview=True))
    assert all(r["overridden"] == [] for r in stats["parse_used"])
    assert stats["parse_used"][-1]["source"] == "site:example.com"  # 来源照记，只是不算「盖掉」


def test_preview_without_rules_records_source_provenance(tmp_path):
    src = _rule_source(parse_rules=[])
    f = StubFetcher({"https://example.com/list": (200, LIST_HTML),
                     "https://example.com/a": (200, DETAIL_A)})
    stats: dict = {}
    asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                          stats=stats, preview=True))
    used = stats["parse_used"]
    assert used and all(r["source"] == "source" for r in used)
    assert used[-1]["content_selector"] == ".src-content"          # 无规则 → 源级生效


def test_non_preview_run_does_not_record_parse_used(tmp_path):
    """正式 run 的 stats 会被 runner 拿去落 quality_flags —— 诊断字段必须不出现。"""
    src = _rule_source()
    f = StubFetcher({"https://example.com/list": (200, LIST_HTML),
                     "https://example.com/a": (200, DETAIL_A)})
    stats: dict = {}
    asyncio.run(run_crawl(src, fetcher=f, raw_root=tmp_path, tenant_id=STORE, stats=stats))
    assert "parse_used" not in stats


def test_note_parse_used_caps_and_tolerates_missing_stats():
    stats: dict = {}
    for i in range(_PARSE_USED_MAX + 5):
        _note_parse_used(stats, f"https://example.com/{i}", "detail", {}, {}, None)
    assert len(stats["parse_used"]) == _PARSE_USED_MAX
    _note_parse_used(None, "https://example.com/x", "detail", {}, {}, None)  # 不抛


# ───────────────────── 归属源「ledger」出处（v0.54：台账值被并进 base parse）─────────────────────

def test_note_parse_used_carries_ledger_prov_when_present():
    """归属源：台账值在 effective_source 里被静默并进 base parse（rules 恒空）→ 不带 prov 就会
    把站点来的值标成「源级配置」。prov 只在 keys 非空时落，免得无台账来源的行多带一个空对象。"""
    stats: dict = {}
    prov = {"site": "示例站点", "keys": {"content_selector": "site"}}
    _note_parse_used(stats, "https://example.com/a", "detail", {}, {"content_selector": ".site"}, None, prov)
    assert stats["parse_used"][0]["ledger"] == prov

    _note_parse_used(stats, "https://example.com/b", "detail", {}, {}, None, {"site": "x", "keys": {}})
    assert "ledger" not in stats["parse_used"][1]      # 空 keys = 无出处可说，不落字段
    _note_parse_used(stats, "https://example.com/c", "detail", {}, {}, None, None)
    assert "ledger" not in stats["parse_used"][2]


def test_preview_records_ledger_prov_for_owned_source(tmp_path, monkeypatch):
    """端到端：归属源的预览行带 `ledger` 逐键出处（面板据此显示「站点『X』解析默认」）。"""
    from octoever.crawl import access as access_mod
    from octoever.crawl.data_source_store import get_data_source_store
    from octoever.crawl.source_store import get_crawl_source_store
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()

    ds = get_data_source_store().create(STORE, {
        "name": "出处站点", "domain": "example.com", "category": "科技",
        "parse_default": {"content_selector": ".site-content"}}, "creator")
    src = _rule_source(parse_rules=[])
    src["data_source_id"] = ds["id"]
    src["parse"]["content_selector"] = ".src-content"
    # 归属源运行前必过 effective_source（routes.preview_crawl 同口径）→ 台账值并进 parse + 记痕迹
    run_src = access_mod.effective_source(src, STORE)
    assert run_src["_parse_from"]["keys"] == {"content_selector": "site"}

    f = StubFetcher({"https://example.com/list": (200, LIST_HTML),
                     "https://example.com/a": (200, DETAIL_A)})
    stats: dict = {}
    items = asyncio.run(run_crawl(run_src, fetcher=f, raw_root=tmp_path, tenant_id=STORE,
                                  stats=stats, preview=True))
    assert [i["content"] for i in items] == ["站点正文"]     # 确实按台账值抽的
    d = [r for r in stats["parse_used"] if r["stage"] == "detail"][0]
    assert d["source"] == "source"                            # rules 空 → 出处只能靠 prov
    assert d["ledger"] == {"site": "出处站点", "keys": {"content_selector": "site"}}
    assert d["content_selector"] == ".site-content"
