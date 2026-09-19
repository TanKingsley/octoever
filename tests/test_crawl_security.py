"""采集源 SSRF 防护单元测试 —— crawl/security.py 纯函数。

覆盖 URL/裸域名/host:port 的主机抽取与内网判定（IPv4 私有/环回/链路本地/保留、
IPv6 环回/ULA/链路本地、内网惯用主机名后缀），以及 find_internal_targets 聚合。
"""

import ipaddress
import socket

import pytest

from octoever.crawl.security import (
    bare_domain,
    extract_host,
    find_internal_targets,
    host_in_allowed,
    is_internal_host,
)


class TestExtractHost:
    def test_url(self):
        assert extract_host("https://example.gov.cn/list") == "example.gov.cn"

    def test_url_with_port(self):
        assert extract_host("http://192.168.1.10:8080/a") == "192.168.1.10"

    def test_bare_domain(self):
        assert extract_host("example.gov.cn") == "example.gov.cn"

    def test_host_port(self):
        assert extract_host("127.0.0.1:8765") == "127.0.0.1"

    def test_userinfo_stripped(self):
        assert extract_host("http://user:pass@example.com/x") == "example.com"

    def test_ipv6_brackets(self):
        assert extract_host("http://[::1]:8765/x") == "::1"

    def test_bare_ipv6(self):
        """P2-B2：裸 IPv6（无方括号）—— `http://::1/` 旧实现会退回 `split(":",1)[0]` 得到 "http"。"""
        assert extract_host("http://::1/") == "::1"
        assert extract_host("http://::ffff:127.0.0.1/x") == "::ffff:127.0.0.1"

    def test_bare_ipv6_with_userinfo(self):
        """P2-B2：userinfo + 裸 IPv6 —— host 组 `[^/:?#\s]+` 会把 "user" 误当 host，须先剥 userinfo。"""
        assert extract_host("http://user:pass@::1/") == "::1"

    def test_trailing_dot(self):
        """P2-B2：尾点域名（example.com.）与裸域同判。"""
        assert extract_host("http://example.com./x") == "example.com"
        assert extract_host("example.com.") == "example.com"

    def test_blank(self):
        assert extract_host("") is None


class TestIsInternalHost:
    @pytest.mark.parametrize("host", [
        "127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.1",
        "169.254.1.1", "100.64.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255",
        "::1", "fe80::1", "fc00::1", "fd12:3456::1",
    ])
    def test_private(self, host):
        assert is_internal_host(host), f"应判定为内网: {host}"

    @pytest.mark.parametrize("host", [
        "8.8.8.8", "114.114.114.114", "1.1.1.1", "2001:4860:4860::8888",
    ])
    def test_public_ip(self, host):
        assert not is_internal_host(host), f"不应判定为内网: {host}"

    @pytest.mark.parametrize("host", [
        "::10.0.0.1",        # IPv4-compatible IPv6，高 96 位全 0 → 内嵌 10.0.0.1 私有
        "::ffff:10.0.0.1",   # IPv4-mapped：Python 已把 is_global 归到内嵌 v4
        "::ffff:127.0.0.1",  # mapped 环回
        "::",                # 未指定
    ])
    def test_embedded_ipv4_internal(self, host):
        """P2-B2：IPv6 里内嵌的内网 IPv4（::a.b.c.d / ::ffff:a.b.c.d）必须判内网。"""
        assert is_internal_host(host), f"应判定为内网: {host}"

    @pytest.mark.parametrize("host", [
        "::ffff:8.8.8.8",    # mapped 公网 IP → 仍是外网
        "::ffff:1.2.3.4",
        "2001:4860:4860::8888",  # 合法全局 IPv6，低 32 位非内网形态
    ])
    def test_mapped_public_external(self, host):
        assert not is_internal_host(host), f"不应判定为内网: {host}"

    def test_trailing_dot_hostname_not_internal(self):
        assert not is_internal_host("example.com.")

    # ═══ 非标准 IPv4 写法（v0.98）═══
    #
    # `ipaddress` 只认点分四段十进制，但这些 BSD `inet_aton` 遗产写法**操作系统照样解析成
    # 真实地址** —— 内核会连到 127.0.0.1，而闸门放行。修前这四种全漏（见
    # `test_alerts_api_permissions.py` 那条 canary）。

    @pytest.mark.parametrize("host", [
        "2130706433",    # 十进制整数 = 127.0.0.1
        "0x7f000001",    # 十六进制
        "0177.0.0.1",    # 八进制首段
        "127.1",         # 短式（两段）
        "0177.1",        # 短式 + 八进制
        "127.0.1",       # 短式（三段）
        "0",             # 0.0.0.0 未指定地址
        "10.1",          # 短式 → 10.0.0.1 私有
        "3232235777",    # 十进制 = 192.168.1.1 私有
        "2851995648",    # 十进制 = 169.254.0.0 链路本地
    ])
    def test_legacy_ipv4_forms_are_internal(self, host):
        assert is_internal_host(host), f"应判定为内网（非标准 IPv4 写法）: {host}"

    @pytest.mark.parametrize("host", [
        "134744072",     # 十进制 = 8.8.8.8
        "0x08080808",    # 十六进制 = 8.8.8.8
        "8.8",           # 短式 = 8.0.0.8，公网
    ])
    def test_legacy_ipv4_public_forms_are_not_internal(self, host):
        """🔴 反向用例：假阳性会让**所有正常渠道/采集源都存不下去**，与漏判同样致命。"""
        assert not is_internal_host(host), f"不应判定为内网（公网地址的变形）: {host}"

    @pytest.mark.parametrize("legacy,dotted", [
        ("2130706433", "127.0.0.1"),
        ("0x7f000001", "127.0.0.1"),
        ("0177.0.0.1", "127.0.0.1"),
        ("127.1", "127.0.0.1"),
        ("0177.1", "127.0.0.1"),
        ("0", "0.0.0.0"),
        ("134744072", "8.8.8.8"),
        ("0x08080808", "8.8.8.8"),
        ("3232235777", "192.168.1.1"),
    ])
    def test_legacy_forms_agree_with_os_resolution(self, legacy, dotted):
        """🔴 真正要守的不变式：我们的判据 = **内核建连时看到的地址**。

        不写死「2130706433 就是 127.0.0.1」这种映射表（那是把 inet_aton 的规则抄一遍，
        抄错一处就多一个绕过），而是断言本层的判据与 `socket.inet_aton`（`getaddrinfo`
        用的同一套规则）解析结果一致。
        """
        assert socket.inet_aton(legacy) == socket.inet_aton(dotted), (
            f"{legacy} 与 {dotted} 在操作系统眼里不是同一个地址")
        assert is_internal_host(legacy) == is_internal_host(dotted), (
            f"判定不一致：{legacy} 与 {dotted} 是同一个地址")
        assert ipaddress.IPv4Address(socket.inet_aton(legacy)) == ipaddress.IPv4Address(dotted)

    def test_non_ip_hostname_still_falls_through(self):
        """变形写法分支不能把普通域名/畸形串吃掉（in 失败要老实回落主机名判定）。"""
        for host in ("example.com", "www.gov.cn", "1.2.3.4.5", "", "99999999999999999999"):
            assert not is_internal_host(host), f"不应判定为内网: {host}"

    def test_bare_ipv6_via_extract(self):
        """P2-B2：整链路——裸 IPv6 目标（含 userinfo）经 extract_host 后判内网。"""
        assert is_internal_host(extract_host("http://::1/"))
        assert is_internal_host(extract_host("http://user:pass@::10.0.0.1/"))

    @pytest.mark.parametrize("host", [
        "localhost", "a.local", "svc.internal", "intra.intranet", "nas.lan",
        "printer.corp", "router.home", "db.localdomain",
    ])
    def test_internal_hostnames(self, host):
        assert is_internal_host(host), f"主机名应判定为内网: {host}"

    @pytest.mark.parametrize("host", [
        "example.com", "www.gov.cn", "news.example.org", "api.example.net",
    ])
    def test_public_hostnames(self, host):
        assert not is_internal_host(host), f"主机名不应判定为内网: {host}"

    def test_roundtrip_via_extract(self):
        assert is_internal_host(extract_host("https://127.0.0.1:8765/list"))
        assert not is_internal_host(extract_host("https://example.gov.cn/list"))


class TestFindInternalTargets:
    def test_mixed_list(self):
        out = find_internal_targets([
            "https://example.gov.cn/a", "https://10.0.0.2/b", "svc.internal",
        ])
        assert out == ["https://10.0.0.2/b", "svc.internal"]

    def test_bare_ipv6_targets(self):
        """P2-B2：裸 IPv6 / 尾点黑名单目标经聚合也拦得住。"""
        out = find_internal_targets([
            "http://::1/", "http://::ffff:192.168.1.1/", "https://example.com./a",
        ])
        assert out == ["http://::1/", "http://::ffff:192.168.1.1/"]

    def test_empty(self):
        assert find_internal_targets(["https://a.com/x", "b.com"]) == []

    def test_none_safe(self):
        assert find_internal_targets(None) == []
        assert find_internal_targets([1, None, "https://localhost/x"]) == ["https://localhost/x"]


class TestBareDomain:
    def test_full_url(self):
        assert bare_domain("https://news.baidu.com/") == "news.baidu.com"
        assert bare_domain("https://www.baidu.com/x?y=1#f") == "baidu.com"

    def test_bare_keeps_port(self):
        assert bare_domain("127.0.0.1:8765") == "127.0.0.1:8765"

    def test_credentials_and_case(self):
        assert bare_domain("HTTP://User:PASS@Sub.Example.com:8080/p") == "sub.example.com:8080"

    def test_trailing_dot(self):
        """P2-B2：尾点域名剥掉尾点（example.com. → example.com）。"""
        assert bare_domain("https://news.baidu.com./x") == "news.baidu.com"
        assert bare_domain("example.com.") == "example.com"

    def test_blank(self):
        assert bare_domain("") == ""
        assert bare_domain("   ") == ""


class TestHostInAllowed:
    def test_exact(self):
        assert host_in_allowed("news.baidu.com", ["news.baidu.com"])
        assert host_in_allowed("baidu.com", ["baidu.com"])

    def test_subdomain_covered_by_parent(self):
        # 子域同判：baidu.com 授权 → news.baidu.com 放行（与黑名单语义一致）
        assert host_in_allowed("news.baidu.com", ["baidu.com"])
        assert host_in_allowed("www.baidu.com", ["baidu.com"])

    def test_full_url_entry_normalized(self):
        # 授权项填了完整 URL 也等价裸域名（本次修复的根因场景）
        assert host_in_allowed("news.baidu.com", ["https://news.baidu.com/"])

    def test_outside_domain_rejected(self):
        assert not host_in_allowed("evil.com", ["baidu.com"])
        assert not host_in_allowed("evil-baidu.com", ["baidu.com"])  # 连字符不误判为子域

    def test_port_url_matches_portless_entry(self):
        # B4 口径统一：端口 URL 与无端口授权条目同判（两侧去端口后按主机名子域判定）
        assert host_in_allowed("example.com:8080", ["example.com"])
        assert host_in_allowed("http://example.com:8080/x", ["https://example.com/"])

    def test_port_entry_matches_routes_extract_host(self):
        # B4 口径统一：routes 层 host_in_allowed(extract_host(seed), [ds.domain]) 对
        # 「端口授权域名」（bare_domain 留端口存）不再误拒 —— create 放行与运行时同口径
        assert host_in_allowed(extract_host("http://127.0.0.1:8765/x"), ["127.0.0.1:8765"])
        assert host_in_allowed("news.example.com:8443", ["example.com:8080"])

    def test_blank_safe(self):
        assert not host_in_allowed("", ["baidu.com"])
        assert not host_in_allowed(None, ["baidu.com"])
        assert not host_in_allowed("news.baidu.com", [])
