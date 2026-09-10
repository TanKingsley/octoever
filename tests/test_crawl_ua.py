"""默认 User-Agent 唯一事实源一致性测试（2026-09 改真 Chrome UA，防各模块字面量再漂移）。

只做纯断言（无 DB / 无网络）：确保默认值是真实浏览器令牌串，且各采集模块的兜底默认
与 source_store / templates 的建源默认全部指向同一 ua.DEFAULT_UA。
"""

from octoever.crawl.ua import DEFAULT_UA


def _assert_real_browser_ua(ua: str):
    # 完整 Chrome 桌面令牌串：平台段 + WebKit 内核段 + 版本段 + Safari 兼容段缺一不可
    assert ua.startswith("Mozilla/5.0 (")
    assert "AppleWebKit/537.36 (KHTML, like Gecko)" in ua
    assert " Chrome/" in ua
    assert ua.endswith(" Safari/537.36")
    # 不再是自报机器人令牌
    assert "DataBot" not in ua
    assert "bot" not in ua.lower()


def test_default_ua_is_real_browser_token():
    _assert_real_browser_ua(DEFAULT_UA)


def test_all_backend_fallbacks_share_single_source():
    from octoever.crawl import compliance, engine, fetcher, robots
    from octoever.crawl.access import UA_DEFAULT

    _assert_real_browser_ua(DEFAULT_UA)
    assert UA_DEFAULT == DEFAULT_UA                  # 站点档默认
    assert engine._UA_DEFAULT == DEFAULT_UA          # 引擎兜底
    assert fetcher._UA_DEFAULT == DEFAULT_UA         # 真实请求头兜底
    assert robots._UA_DEFAULT == DEFAULT_UA          # robots 探测
    assert compliance._UA_DEFAULT == DEFAULT_UA      # 合规探测


def test_source_and_template_defaults_use_single_source():
    from octoever.crawl.source_store import _new_source
    from octoever.crawl.templates import TEMPLATES

    # 建源默认（source_store._new_source 未带 user_agent → DEFAULT_UA）
    item = {"name": "X", "seeds": ["https://example.com/a"]}
    src = _new_source(item, created_by="tester")
    assert src["user_agent"] == DEFAULT_UA
    _assert_real_browser_ua(src["user_agent"])
    # 六个预置模板的 UA 全部同源
    assert len(TEMPLATES) >= 6
    for t in TEMPLATES:
        assert t["source"]["user_agent"] == DEFAULT_UA
