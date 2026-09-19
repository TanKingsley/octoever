"""「遵守 robots.txt」= 审批侧合规闸的开关（2026-09-18）。

背景（实测事故）：重庆 `gaj.cq.gov.cn` 的 WAF 对 `/robots.txt` 返 403、同一站的正文页返 200。
compliance 把 401/403 一律读成「站点禁止爬虫访问」硬拒（`_robots_check`，从严，比 RFC 9309
「4xx = Unavailable ⇒ crawler MAY access」严一档），而该源的 robots 又**关不掉** ——
「遵守 robots.txt」这个勾选框过去只作用于运行时（engine 建不建 `RobotsChecker`），
审批侧的 `_robots_check` 从来不读它。于是「关了也过不了审批」。

本文件守住三条：
1. `respect_robots` 为假 → robots 项**整项跳过**，且**一个请求都不发**；
2. 为真（含缺键的存量源）→ 老规矩一字不变（403 仍从严拒、Disallow 仍拦）；
3. 该开关已入敏感字段 → 改它触发重审批，且走的是**布尔分支**
   （落进 seeds/allowed_domains 那个 `for x in ...` 会 TypeError，整条保存链路 500）。
"""

import asyncio

from octoever.crawl.compliance import run_auto_check

_SEED = "https://gaj.cq.gov.cn/zwgk/zfxxgkml/index.html"


def _sens(old: dict, req: dict) -> bool:
    """`routes._sensitive_changed` 的懒加载入口。

    ⚠️ 必须**函数内 import**，且**先 import `octoever.main`**：`crawl.routes` 顶层
    `from ..api.deps import get_tenant`，而 `octoever.api.routes` 又回头
    `from ..crawl.routes import router` —— 直接先导入 `crawl.routes` 会半初始化环。
    走 `octoever.main` 让 api 侧先装配完（同 `test_crawl_blacklist.py` 的 `_client()`）。
    """
    import octoever.main  # noqa: F401
    from octoever.crawl.routes import _sensitive_changed
    return _sensitive_changed(old, req)


class _Stub:
    """`run_auto_check` 的 fetcher 桩：robots.txt 走 `robots_status/body`，其余种子恒 200。"""

    def __init__(self, robots_status: int = 200, robots_body: str = "") -> None:
        self.robots_status = robots_status
        self.robots_body = robots_body
        self.calls: list[str] = []

    async def __call__(self, url: str, *, timeout, user_agent):
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            return self.robots_status, self.robots_body
        return 200, "<html><body>ok</body></html>"

    @property
    def robots_calls(self) -> list[str]:
        return [u for u in self.calls if u.endswith("/robots.txt")]


def _source(**over) -> dict:
    s = {"name": "重庆源", "type": "single_page", "seeds": [_SEED],
         "allowed_domains": ["gaj.cq.gov.cn"]}
    s.update(over)
    return s


def _robots_item(result: dict) -> dict:
    return next(i for i in result["items"] if i["name"] == "robots.txt")


# ───────────────────────── 关闭 → 整项跳过 ─────────────────────────

def test_disabled_skips_item_and_sends_no_robots_request():
    """关掉就是关掉：连探测都不发（WAF 那 403 不再产生任何后果）。"""
    stub = _Stub(robots_status=403)
    result = asyncio.run(run_auto_check(_source(respect_robots=False), fetcher=stub))

    assert result["ok"] is True
    item = _robots_item(result)
    assert item["ok"] is True
    assert "跳过" in item["detail"] and "关闭" in item["detail"]  # 不是沉默的绿勾
    assert stub.robots_calls == []                                # 一个请求都没发
    assert stub.calls                                              # 但可达性探测照跑


def test_disabled_detail_names_the_submitter_choice():
    """超管审批队列里看到的是「跳过（提交人已关闭…）」，不是「校验通过」。"""
    stub = _Stub()
    item = _robots_item(asyncio.run(run_auto_check(_source(respect_robots=False), fetcher=stub)))
    assert "已关闭" in item["detail"]
    assert "通过" not in item["detail"]


# ───────────────────────── 打开（含缺键）→ 老行为不变 ─────────────────────────

def test_missing_key_defaults_to_respecting():
    """存量源 / 模板源都没有这个键 → 按「遵守」算，403 仍从严拒。"""
    stub = _Stub(robots_status=403)
    result = asyncio.run(run_auto_check(_source(), fetcher=stub))  # 不带 respect_robots

    item = _robots_item(result)
    assert item["ok"] is False and "403" in item["detail"]
    assert result["ok"] is False
    assert stub.robots_calls == ["https://gaj.cq.gov.cn/robots.txt"]


def test_explicit_true_still_rejects_403():
    stub = _Stub(robots_status=403)
    result = asyncio.run(run_auto_check(_source(respect_robots=True), fetcher=stub))
    assert _robots_item(result)["ok"] is False


def test_disallow_still_blocks_when_respected():
    stub = _Stub(robots_body="User-agent: *\nDisallow: /zwgk/")
    result = asyncio.run(run_auto_check(_source(respect_robots=True), fetcher=stub))
    assert _robots_item(result)["ok"] is False


# ───────────────────────── 敏感字段（改它要重审批） ─────────────────────────

class TestSensitiveField:
    def test_flip_triggers_reapproval(self):
        assert _sens({"respect_robots": True}, {"respect_robots": False}) is True
        assert _sens({"respect_robots": False}, {"respect_robots": True}) is True

    def test_same_value_is_not_a_change(self):
        assert _sens({"respect_robots": True}, {"respect_robots": True}) is False

    def test_missing_old_key_normalizes_to_true(self):
        """存量源没有该键（= 遵守）：前端回传 true 不算改动，回传 false 才算。"""
        assert _sens({}, {"respect_robots": True}) is False
        assert _sens({}, {"respect_robots": False}) is True

    def test_key_absent_from_payload_is_not_a_change(self):
        """前端整块没带这个键（如模板路径）→ 跳过，不能凭缺省值判成改动。"""
        assert _sens({"respect_robots": False}, {}) is False

    def test_no_typeerror_from_list_branch(self):
        """回归：布尔若落进 seeds/allowed_domains 分支，`for x in True` 会 TypeError。"""
        assert _sens({"respect_robots": True}, {"respect_robots": False}) is True
        assert _sens(
            {"respect_robots": True, "seeds": ["https://a.com"]},
            {"respect_robots": False, "seeds": ["https://a.com"]}) is True
