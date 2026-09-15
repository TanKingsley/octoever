"""链接正则配置期预览（`crawl/link_url_lint.py`）纯函数测试。

背景：条目链接由 JS 生成（`<a href="javascript:toXxs('<hex>')">`）时，普通抽取把整条丢弃，而
合规只看 `_select` 命中数 → **审批通过、实跑产出 0**（上海政策解读实测 15/0）。本模块把
「这对配置能不能用」变成保存前的可见诊断，判据走 `parser.link_url_verdict`（与运行时同一份）。

端点测试在 tests/test_crawl_source.py::TestPreviewLinkUrlEndpoint。
"""

from octoever.crawl import link_url_lint
from octoever.crawl.link_url_lint import explain_link_url
from octoever.crawl.parser import _LINK_URL_ATTRS, _LINK_URL_VALUE_MAX, link_url_verdict

RX = r"toXxs\('([0-9a-f]+)'\)"
TPL = "/shga/wzXxfbGj/detail?pa={1}"


# ───────────────────────── 分类与诊断 ─────────────────────────

class TestKinds:
    def test_both_empty_is_the_feature_off(self):
        r = explain_link_url("", "")
        assert (r["ok"], r["kind"]) == (True, "empty")
        assert r["tested"] is False and r["results"] == []

    def test_valid_pair_is_ok(self):
        r = explain_link_url(RX, TPL)
        assert (r["ok"], r["kind"]) == (True, "ok")

    def test_unpaired_blocks(self):
        """半配对 = 引擎不启用正则 → 静默退回普通抽取，必须拦下。"""
        for a, b in ((RX, ""), ("", TPL)):
            r = explain_link_url(a, b)
            assert r["ok"] is False and r["kind"] == "unpaired"
            assert "成对" in r["message"]

    def test_unpaired_names_which_one_is_missing(self):
        assert "URL 模板" in explain_link_url(RX, "")["message"]
        assert "正则" in explain_link_url("", TPL)["message"]

    def test_bad_regex_blocks(self):
        r = explain_link_url("([", TPL)
        assert r["ok"] is False and r["kind"] == "bad_regex"
        assert "编译失败" in r["message"]

    def test_group_count_must_be_exactly_one(self):
        """0 个（没括号）与 2 个（多括了一段）都拦 —— 模板里只有 `{1}` 一个落点。"""
        for bad in (r"toXxs\('[0-9a-f]+'\)", r"toXxs\('([0-9a-f]+)([0-9a-f]{2})'\)"):
            r = explain_link_url(bad, TPL)
            assert r["ok"] is False and r["kind"] == "group_count"
            assert "恰好 1 个捕获组" in r["message"]

    def test_missing_placeholder_blocks(self):
        r = explain_link_url(RX, "/shga/wzXxfbGj/detail")
        assert r["ok"] is False and r["kind"] == "no_placeholder"
        assert "{1}" in r["message"]

    def test_bare_relative_head_blocks(self):
        r = explain_link_url(RX, "wzXxfbGj/detail?pa={1}")
        assert r["ok"] is False and r["kind"] == "rel_template"
        assert "重复路径" in r["message"]

    def test_placeholder_only_template_is_allowed(self):
        """`{1}` 单独成串：捕获组自己就是一条根相对路径 —— head 为空，urljoin 拼得对，不拦。"""
        assert explain_link_url(r"go\('([^']+)'\)", "{1}")["kind"] == "ok"

    def test_absolute_template_is_allowed(self):
        assert explain_link_url(RX, "https://gaj.sh.gov.cn/detail?pa={1}")["kind"] == "ok"


# ───────────────────────── 样本试跑 ─────────────────────────

class TestSamples:
    SAMPLES = ["javascript:toXxs('aabbcc')", "javascript:toXxs('ddeeff')", "#", "/real?id=1"]

    def test_hits_are_shown_with_rendered_urls(self):
        r = explain_link_url(RX, TPL, self.SAMPLES)
        assert r["ok"] is True and r["tested"] is True
        assert [x["url"] for x in r["results"]] == [
            "/shga/wzXxfbGj/detail?pa=aabbcc", "/shga/wzXxfbGj/detail?pa=ddeeff"]

    def test_zero_hits_blocks(self):
        """配置**语法**没问题、样本上一条不中 —— 最危险的形态（看着通过、实跑产出 0）。"""
        r = explain_link_url(RX, TPL, ["/real?id=1", "#"])
        assert r["ok"] is False and r["kind"] == "no_match"
        assert "一条都没命中" in r["message"]

    def test_no_samples_means_not_tested(self):
        """没给样本 = 没试过，与「试了 0 命中」必须分得开（前端据此决定要不要说「一条都没中」）。"""
        r = explain_link_url(RX, TPL)
        assert (r["ok"], r["tested"], r["results"]) == (True, False, [])

    def test_oversize_sample_is_dropped_like_the_runtime_does(self):
        """超长样本按运行时的同一上限丢弃 —— 否则会出现「体检说能中、实跑中不了」。"""
        long_sample = "toXxs('aabbcc')" + "x" * (_LINK_URL_VALUE_MAX + 1)
        r = explain_link_url(RX, TPL, [long_sample])
        assert (r["ok"], r["kind"]) == (False, "no_match")

    def test_invalid_pair_does_not_try_samples(self):
        r = explain_link_url("([", TPL, self.SAMPLES)
        assert (r["ok"], r["tested"], r["results"]) == (False, False, [])


# ───────────────────────── 判据同源 ─────────────────────────

class TestSharesOneImpl:
    def test_verdict_is_the_only_judgement(self):
        """`explain_link_url` 的 ok 必须**恒等于** `link_url_verdict` 的结论 —— 两处各判各的
        必然分叉（本仓 legacy_tls / compliance 漏同步那类静默失败的通用形态）。"""
        cases = [("", ""), (RX, TPL), (RX, ""), ("", TPL), ("([", TPL), ("toXxs", TPL),
                 (RX, "/detail"), (RX, "rel/detail?pa={1}"), (r"go\('([^']+)'\)", "{1}")]
        for a, b in cases:
            kind, _msg = link_url_verdict(a, b)
            assert explain_link_url(a, b)["ok"] is (kind in ("empty", "ok")), (a, b, kind)

    def test_attr_order_is_exported_not_mirrored(self):
        """候选属性顺序由后端下发，前端照它渲染提示 —— 不让前端自己列一份。"""
        assert explain_link_url(RX, TPL)["attr_order"] == list(_LINK_URL_ATTRS)
        assert link_url_lint._SHOWN >= 1
