"""分页模板配置期预览（`crawl/pagination_lint.py`）纯函数测试。

背景：`{n-K}` 的偏移 K 此前没有任何即时反馈，用户得自己数站点第 2 页 URL 里的编号；
且「模板只写 `{n}` 没有落点」会被 `_is_paramjson_pagination` 当 JSON 片段 → **静默不翻页**。
本模块把这两件事变成保存前的可见诊断（展开走 `engine._expand_page_url` 同一实现）。

端点测试在 tests/test_crawl_source.py::TestPreviewPaginationEndpoint。
"""

import pytest

from octoever.crawl import pagination_lint
from octoever.crawl.pagination_lint import explain_pagination

SEED = "https://hnga.example/zfxxgk/zc/index.html"


# ───────────────────────── 分类与诊断 ─────────────────────────

class TestKinds:
    def test_empty_template_is_single_page(self):
        r = explain_pagination(SEED, "")
        assert (r["ok"], r["kind"]) == (True, "empty")
        assert r["pages"] == [] and r["total"] == 0

    def test_empty_template_wins_over_missing_seed(self):
        """两个都空时按「单页」说，不按「缺种子」说 —— 空模板本就合法（默认单页）。"""
        assert explain_pagination("", "")["kind"] == "empty"

    def test_blank_seed_asks_for_one(self):
        r = explain_pagination("", "page/{n}")
        assert r["ok"] is False and r["kind"] == "no_seed"

    @pytest.mark.parametrize("tpl", ["{n}", "{n-1}", "{n+1}", "{n-9}", "  {n-1}  "])
    def test_bare_placeholder_is_flagged_not_silent(self, tpl):
        """本次要暴露的坑：只有占位没落点 → 报错并指路，而不是静默零页。"""
        r = explain_pagination(SEED, tpl)
        assert r["ok"] is False and r["kind"] == "bare_placeholder"
        assert "静默不翻页" in r["message"]

    def test_css_follow_is_honestly_not_previewable(self):
        """「下一页」CSS 选择器逐页跟随目标链接，无法静态展开 —— 如实说，不猜。"""
        r = explain_pagination(SEED, "a.next")
        assert r["ok"] is True and r["kind"] == "follow"
        assert r["pages"] == [] and "无法预先预览" in r["message"]

    def test_invalid_paramjson_names_the_shape(self):
        r = explain_pagination(SEED, '{"pageNo":')
        assert r["ok"] is False and r["kind"] == "invalid_paramjson"
        assert '"pageNo"' in r["message"]

    def test_relative_template_needs_http_seed(self):
        r = explain_pagination("example.com/index.html", "index_{n}.html")
        assert r["ok"] is False and r["kind"] == "bad_seed"

    def test_absolute_template_does_not_need_seed(self):
        """整条 http 模板与种子无关 —— 即便种子不是 URL 也应能展开。"""
        r = explain_pagination("", "page/{n}")
        assert r["kind"] == "no_seed"          # 仍先要求种子（预览锚点）
        r2 = explain_pagination("weird-seed", "https://b.example/p/{n}.html")
        assert r2["ok"] is True and r2["kind"] == "numbered"
        assert r2["pages"][0]["url"] == "https://b.example/p/2.html"


# ───────────────────────── K 偏移对照（本特性的核心） ─────────────────────────

class TestOffsetContrast:
    """K = 2 −（站点第 2 页 URL 里的数字）。三种常见形态各验一遍手算结果。"""

    def test_k0_index_2(self):
        """站点第 2 页 index_2.html → 写 {n}。"""
        r = explain_pagination("https://a.example/col/index.html", "index_{n}.html")
        assert r["pages"][0]["url"] == "https://a.example/col/index_2.html"

    def test_k1_henan_index_1(self):
        """河南政务站：第 2 页是 index_1.html → 写 {n-1}。"""
        r = explain_pagination(SEED, "index_{n-1}.html")
        assert r["ok"] and r["kind"] == "numbered"
        urls = [p["url"] for p in r["pages"]]
        assert urls[0] == "https://hnga.example/zfxxgk/zc/index_1.html"
        assert urls[1] == "https://hnga.example/zfxxgk/zc/index_2.html"

    def test_k2_zero_based(self):
        """0 基站点：种子 index.html 是第 1 页，第 2 页 index_0.html → 写 {n-2}（带落点，不是裸占位）。

        注意 `{n-2}` 在 n=2 求值为 0 → 该页不存在被跳过，故展开的第一条是 n=3 的 index_1.html
        —— 它正是站点第 2 页（0 基编号）。跳过这件事会写进 note。
        """
        r = explain_pagination("https://a.example/col/index.html", "index_{n-2}.html", max_pages=4)
        assert [p["n"] for p in r["pages"]] == [3, 4]
        assert [p["url"] for p in r["pages"]] == [
            "https://a.example/col/index_1.html",
            "https://a.example/col/index_2.html",
        ]
        assert "被跳过" in r["note"]

    def test_k_negative_plus(self):
        """第 2 页 index_3.html → 写 {n+1}。"""
        r = explain_pagination("https://a.example/col/index.html", "index_{n+1}.html")
        assert r["pages"][0]["url"] == "https://a.example/col/index_3.html"


# ───────────────────────── 页数预算与截断 ─────────────────────────

class TestBounds:
    def test_max_pages_is_honored(self):
        """「最大抓取列表页」**含种子页**（engine.resolve_list_pages 口径）——
        max_pages=3 → 种子 + 2 条生成页，故生成页列表只有 n=2/3。"""
        r = explain_pagination(SEED, "page/{n}", max_pages=3)
        assert r["total"] == 2 and [p["n"] for p in r["pages"]] == [2, 3]

    def test_default_and_ceiling_clamp(self):
        """默认 50；超上限按 ceiling 钳（与 engine.resolve_list_pages 同源）。"""
        assert explain_pagination(SEED, "page/{n}")["total"] == 49  # 默认 50 含种子页
        assert explain_pagination(SEED, "page/{n}", max_pages=99999)["total"] == 199  # 钳到 200 含种子
        assert explain_pagination(SEED, "page/{n}", max_pages=0)["total"] == 49      # 0 = 未设 → 默认

    def test_shown_is_capped_and_truncated_flagged(self):
        """截断**只看 `truncated`/`total`** —— note 里不再重复文案（摘要形态下「仅显示前 10 条」
        是错的：前端正常态只显示前 2 条，note 只留「有页被跳过」这一件事）。"""
        r = explain_pagination(SEED, "page/{n}")  # 共 49 条
        assert r["truncated"] is True and r["total"] == 49
        assert len(r["pages"]) == pagination_lint._SHOWN
        assert r["note"] == ""          # 无页被跳过 → 无说明

    def test_small_total_not_truncated(self):
        r = explain_pagination(SEED, "page/{n}", max_pages=4)
        assert r["truncated"] is False and r["note"] == ""

    def test_budget_declared_only_for_explicit_budget(self):
        """`total` 是「预算 −1」，只有**本层显式声明预算**时它才代表会抓多少页 → 才允许展示。

        入口链接层的 `parse_override` 里没有 `max_pages` 键 → `max_pages` 恒传 None →
        `total` 恒 49（默认 50 减种子），与归属源真实会抓的页数无关。前端据 `budget_declared`
        隐藏该计数（2026-09-12 用户报的「总是显示 49 条」）。
        """
        # 未声明（None / 0 / 非法 / 布尔）→ False：total 只是默认预算的副产物，不该当站内页数展示
        for undeclared in (None, 0, "0", "", "abc", True, False):
            r = explain_pagination(SEED, "page/{n}", undeclared)
            assert r["budget_declared"] is False, undeclared
        # 显式正整数 → True（含被 ceiling 钳掉的大值：用户确实声明过预算）
        for declared in (3, "3", 99999):
            assert explain_pagination(SEED, "page/{n}", declared)["budget_declared"] is True, declared

    def test_budget_declared_present_on_every_kind(self):
        """形状稳定：无论哪条分支，前端都读得到这个键（缺键会被当 falsy → 计数静默消失）。"""
        for seed, tpl in ((SEED, ""), ("", "page/{n}"), (SEED, "{n}"), (SEED, "a.next"),
                          (SEED, '{"pageNo":{n}}'), (SEED, '{"pageNo":1}'),
                          (SEED, "page/{n}"), ("not-a-url", "page/{n}")):
            assert "budget_declared" in explain_pagination(seed, tpl)

    def test_skipped_pages_note_when_k_too_large(self):
        """偏移过大（n−K<1）的页不存在 → 最早可展开页后移，须给出说明而不是静默少几页。

        `skipped` 是**结构化信号**：前端据此决定「一行摘要」还是铺完整清单，
        不去 match note 的措辞（那等于镜像后端判定）。"""
        r = explain_pagination("https://a.example/col/index.html", "index_{n-5}.html", max_pages=10)
        assert r["pages"][0]["url"].endswith("index_1.html")
        assert r["skipped"] is True and "被跳过" in r["note"]

    def test_skipped_is_false_for_normal_expansion(self):
        assert explain_pagination(SEED, "page/{n}")["skipped"] is False
        assert explain_pagination(SEED, "index_{n-1}.html")["skipped"] is False

    def test_skipped_is_false_for_every_non_numbered_kind(self):
        """非编号模板（含报错态）一律 skipped=False —— 前端靠它判断「要不要铺清单」。"""
        assert explain_pagination(SEED, "")["skipped"] is False                  # empty
        assert explain_pagination(SEED, "{n}")["skipped"] is False               # bare_placeholder
        assert explain_pagination(SEED, "a.next")["skipped"] is False            # follow
        assert explain_pagination("", "page/{n}")["skipped"] is False            # no_seed

    def test_no_expandable_page_reports_it(self):
        """偏移大到所有页都求值 <1 → 报错（这是配置错，不是「没页可翻」）。"""
        r = explain_pagination("https://a.example/col/index.html", "index_{n-99}.html", max_pages=3)
        assert r["ok"] is False and r["kind"] == "numbered" and r["total"] == 0
        assert "翻不出任何页" in r["message"]

    def test_budget_of_one_is_not_an_error(self):
        """最大抓取列表页 = 1 = 只要种子页 —— 正常配置，不能报成偏移错。"""
        r = explain_pagination(SEED, "page/{n}", max_pages=1)
        assert r["ok"] is True and r["total"] == 0
        assert "只有种子页" in r["message"]


# ───────────────────────── 与引擎同源（不复制实现） ─────────────────────────

class TestSharesEngineImpl:
    def test_expansion_matches_engine_verbatim(self):
        """预览的 URL 必须与引擎 `_expand_page_url` 逐字一致 —— 单一实现，禁止本模块另写分支。"""
        from octoever.crawl.engine import _expand_page_url
        tpl = "index_{n-1}.html"
        r = explain_pagination(SEED, tpl, max_pages=5)
        for p in r["pages"]:
            assert p["url"] == _expand_page_url(SEED, tpl, p["n"])

    def test_paramjson_matches_engine_verbatim(self):
        from octoever.crawl.engine import _expand_page_url
        seed = "https://a.example/u?paramJson=" + "%7B%22pageNo%22%3A1%7D"
        tpl = '{"pageNo":{n},"pageSize":15}'
        r = explain_pagination(seed, tpl, max_pages=4)
        assert r["kind"] == "paramjson"
        for p in r["pages"]:
            assert p["url"] == _expand_page_url(seed, tpl, p["n"])

    def test_resolve_list_pages_is_patched_at_module_level(self, monkeypatch):
        """守卫：钳制走的是**本模块导入的那个** resolve_list_pages（改全局默认能反映到预览）。"""
        monkeypatch.setattr(pagination_lint, "resolve_list_pages", lambda _cfg: 4)
        assert explain_pagination(SEED, "page/{n}")["total"] == 3
