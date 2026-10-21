"""部署三键自洽检查（P0-6）的判据。

钉的是**三种"配错了但不报错"**的组合：域名部署却没配 `FORWARDED_ALLOW_IPS` /
域名不在 `MCP_ALLOWED_HOSTS` / 测试旁路开着。它们全都跑得起来，所以只能靠判据发现。
"""

from __future__ import annotations

import pytest

from octoever.utils.deploy_consistency import check, host_allowed, public_origins

LOCAL_CORS = "http://localhost:8000,http://127.0.0.1:5173"


def _keys(issues):
    return [i["key"] for i in issues]


def test_local_only_is_quiet():
    """纯本地开发（CORS 全是 localhost）⇒ 一个字都不说。这决定它会不会变成噪音。"""
    assert check(LOCAL_CORS, "", "127.0.0.1,localhost", "") == []


def test_wildcard_cors_is_quiet():
    """`CORS_ORIGINS=*` 推不出域名 ⇒ 沉默（拿不到域名就别猜）。"""
    assert public_origins("*") == []
    assert check("*", "", "127.0.0.1,localhost", "") == []


def test_https_domain_needs_forwarded_and_mcp_host():
    """域名 + 两个键都没跟 ⇒ 两条，且顺序是「421 在前」（后果更硬）。"""
    issues = check("https://octo.example.com", "", "127.0.0.1,localhost", "")
    assert _keys(issues) == ["deploy_mcp_host", "deploy_forwarded"]
    assert all(i["level"] in ("critical", "warn") for i in issues)
    assert "421" in issues[0]["text"]


def test_fully_configured_is_quiet():
    """三键都跟上 ⇒ 沉默（否则这条检查永远红，等于没做）。"""
    issues = check("https://octo.example.com", "172.17.0.1",
                   "127.0.0.1,localhost,octo.example.com", "")
    assert issues == []


def test_bare_host_matches_port_form():
    """裸域名与 `域名:端口` 两种写法都算命中（443 的 Host 头不带端口，非标端口才带）。"""
    assert host_allowed("octo.example.com", "octo.example.com:8443")
    assert host_allowed("octo.example.com", "octo.example.com")
    assert not host_allowed("octo.example.com", "other.example.com")
    assert not host_allowed("octo.example.com", "*")   # 🔴 SDK 不支持通配符


def test_http_domain_does_not_ask_for_forwarded():
    """纯 http 的对外来源 ⇒ 不要求 FORWARDED_ALLOW_IPS（那时本来就没有协议可转）。"""
    issues = check("http://octo.example.com:8000", "",
                   "octo.example.com:8000", "")
    assert issues == []


def test_test_bypass_is_always_reported():
    """旁路开着 ⇒ 即使 CORS 全是本地也报 —— 这条与域名无关，是纯粹的"忘了关"。"""
    issues = check(LOCAL_CORS, "", "127.0.0.1,localhost", "1")
    assert _keys(issues) == ["deploy_test_bypass"]
    assert issues[0]["level"] == "critical"


def test_readiness_exposes_it(monkeypatch):
    """超管横幅要能看到（启动日志滚动之后就没人翻了）。"""
    from octoever.admin import readiness
    monkeypatch.setattr(readiness.settings, "cors_origins", "https://octo.example.com")
    monkeypatch.setattr(readiness.settings, "forwarded_allow_ips", "")
    monkeypatch.setattr(readiness.settings, "mcp_allowed_hosts", "127.0.0.1,localhost")
    monkeypatch.setattr(readiness.settings, "test_auth_bypass", "")
    item = readiness._check_deploy()
    assert item is not None
    assert item["key"] == "deploy_consistency"
    assert item["level"] == "critical"


@pytest.mark.parametrize("raw,expect", [
    ("https://A.example.com", [("https", "a.example.com")]),   # 大小写归一
    ("https://a.example.com,https://a.example.com", [("https", "a.example.com")]),  # 去重
    ("a.example.com", [("http", "a.example.com")]),            # 无 scheme ⇒ 当 http
    ("https://localhost:8000", []),                            # 本机不算对外
])
def test_public_origins_parsing(raw, expect):
    assert public_origins(raw) == expect
