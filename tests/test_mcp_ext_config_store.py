"""外部工具的平台级配置：加密落库 / 脱敏出参 / 空值保留 / 校验（⑤ P0b）。

三条不变式（写在 `config_store.py` 的模块 docstring 里），本文件逐条钉：

1. **读不出来 = 关**（配置坏 / 未配置 / 读库失败 ⇒ "没有外部工具"，绝不是"拿半份配置去连"）；
2. **凭据加密落库，解不开 = 该 server 不装配**（fail-closed）；
3. **写侧空值保留**（前端把 `GET` 的掩码原样回传时不能把凭据冲成 `********`）。

⚠️ 本文件里对**凭据不进日志/不进 API** 的断言是安全属性，不是风格问题。
"""

from __future__ import annotations

import json

import pytest

from octoever.mcp_ext import config_store as cs
from octoever.utils.settings_store import get_override


#: 变异的目标文件（下面全是三元组，共用这一个）。
MUTATION_TARGET = "src/octoever/mcp_ext/config_store.py"

# 变异清单（2026-10-01「数据出境口径不再是准入条件」那一批）：tests/test_mcp_ext_config_store.py
# 跑法：`.venv/bin/python scripts/mutate.py tests/test_mcp_ext_config_store.py`
# 🔴 这两条守的是**形状产地**那半边：口径退出准入层之后，`_norm_tool` 仍必须
#    把缺键归一到 `business` —— 否则「界面显示的」「库里存的」「导出文件里的」三个形状
#    各不相同，而**装配层完全看不见这个漂移**（它今天只读 `enabled`）。
#    ⚠️ 闸门那半边（`loader._tool_blockers`）由 `test_mcp_ext_catalog.py` 的 B7⁺ 守。
MUTATIONS = [
    # ① 兜底整个丢掉 ⇒ `data_egress` 这个键会**从归一结果里消失**。
    #    这守的是"缺键也必须**有**一个口径"，不是"兜哪一档"。
    ('C1 缺 data_egress 时不再兜底（键直接消失）',
     '        out["data_egress"] = egress.strip().lower()\n'
     '    else:\n'
     '        out["data_egress"] = "business"      # 🔄 缺键 / 不认得 ⇒ 含业务数据\n',
     '        out["data_egress"] = egress.strip().lower()\n'),
    # ② 兜错档 ⇒ 缺键的工具被记成"不含业务数据"。
    #    🔴 这是**更危险**的那一种：形状齐全、键也在，只是悄悄把管理员的沉默
    #    解释成了**对他最不利**的那一档（"没声明"被读成"没数据"，而设计稿 §5.5
    #    要的恰恰是相反的保守方向）。
    ('C2 兜底兜成 "none"（替管理员声明"不含业务数据"）',
     '        out["data_egress"] = "business"      # 🔄 缺键 / 不认得 ⇒ 含业务数据\n',
     '        out["data_egress"] = "none"\n'),
]


def _cfg(*, enabled=True, servers=None, allow=None):
    return {"enabled": enabled,
            "internal_host_allowlist": list(allow or []),
            "servers": list(servers or [])}


def _srv(sid="legal", *, url="https://mcp.example.com/mcp", headers=None,
         tools=None, enabled=True):
    return {"id": sid, "url": url, "enabled": enabled,
            "headers": headers or {}, "tools": tools or {}}


# ═══════════════════════════════════════════════════════════
# 1. 读不出来 = 关
# ═══════════════════════════════════════════════════════════

def test_never_configured_means_disabled():
    """从未配置 ⇒ 未启用 + 空 server 列表（这是绝大多数部署的常态）。"""
    cfg = cs.load_config()
    assert cfg["enabled"] is False and cfg["servers"] == []


@pytest.mark.parametrize("junk", ["", "{", "[]", "null", '"str"', "123"])
def test_broken_config_means_disabled(junk):
    """🔴 配置坏掉（JSON 非法 / 形状不对）⇒ **按未启用处理**。

    绝不"尽力解析"：拿一份残缺配置去连第三方，比不连危险得多。
    变异：`load_config` 里读不到时返回 `{"enabled": True}` 之类 ⇒ 变红。
    """
    from octoever.utils.settings_store import set_override

    set_override(cs.KEY, junk)
    cfg = cs.load_config()
    assert cfg == {"enabled": False, "internal_host_allowlist": [], "servers": []}


def test_read_failure_means_disabled(monkeypatch):
    """读库抛异常 ⇒ 也是"关"（绝不冒泡：这是请求路径上的函数）。"""
    def _boom(_key):
        raise RuntimeError("db down")

    monkeypatch.setattr(cs, "get_override", _boom)
    assert cs.load_config()["enabled"] is False


# ═══════════════════════════════════════════════════════════
# 2. 加密落库 + 解不开 = 不装配
# ═══════════════════════════════════════════════════════════

def test_credentials_encrypted_at_rest_and_decrypted_on_read():
    """🔴 凭据**只在库里是密文**：明文既不落盘、也不进 `GET`。"""
    cs.save_config(_cfg(servers=[_srv(headers={"Authorization": "Bearer s3cr3t"})]))

    raw = get_override(cs.KEY)
    assert "Bearer s3cr3t" not in raw, "明文凭据落库了"
    assert "oc1:" in raw, "凭据没有被加密（前缀不是 crawl/content_crypt 的 oc1:）"

    srv = cs.get_server("legal")
    assert srv["headers"] == {"Authorization": "Bearer s3cr3t"}
    assert srv["crypt_failed"] is False


def test_undecryptable_credentials_flag_fail_closed():
    """🔴 解不开（换过 `jwt_secret` / 手写脏值）⇒ `crypt_failed=True`，由装配侧整台不挂。

    拿半个头或空头去连第三方 = 用错误的身份去调，比不调更糟。
    变异：`_decrypt_headers` 里把失败的键当空值塞回去（不置标志）⇒ 变红。
    """
    from octoever.utils.settings_store import set_override

    set_override(cs.KEY, json.dumps(_cfg(servers=[_srv(headers={"X-Key": "oc1:not-real-cipher"})])))
    srv = cs.get_server("legal")
    assert srv["crypt_failed"] is True, "解不开的凭据没被标记为失败"


def test_api_view_never_returns_credentials():
    """`GET` 只回**名字 + 掩码** + `credentials_set`，值一律 `********`。"""
    cs.save_config(_cfg(servers=[_srv(headers={"Authorization": "Bearer s3cr3t"})]))
    view = cs.config_for_api()
    srv = view["servers"][0]
    assert srv["headers"] == {"Authorization": cs._MASK}
    assert srv["credentials_set"] is True
    assert "s3cr3t" not in json.dumps(view), "脱敏后的视图里仍有明文凭据"


def test_api_view_reports_no_credentials_when_none():
    cs.save_config(_cfg(servers=[_srv()]))
    srv = cs.config_for_api()["servers"][0]
    assert srv["headers"] == {} and srv["credentials_set"] is False


# ═══════════════════════════════════════════════════════════
# 3. 写侧空值保留（三种意图要分清）
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("incoming,expected", [
    (None, {"A": "old", "B": "b"}),            # 键不存在 ⇒ 整体不动
    ({}, {}),                                  # 空对象 ⇒ **整体清空**
    ({"A": ""}, {"A": "old", "B": "b"}),       # 空串 ⇒ 保留原值
    ({"A": cs._MASK}, {"A": "old", "B": "b"}),  # 掩码 ⇒ 保留原值
    ({"A": None}, {"B": "b"}),                 # null ⇒ 删键
    ({"A": "new"}, {"A": "new", "B": "b"}),    # 有值 ⇒ 替换
])
def test_merge_headers_semantics(incoming, expected):
    """🔴 **掩码/空串保留原值** —— 前端把 `GET` 的掩码原样回传时不能把凭据冲掉。

    （采集源那侧踩过同一族的坑；`{}` 与"键不存在"必须区分开，否则"清空全部"
    这个操作没有合法表达方式。）
    变异：把 `v == "" or v == _MASK` 那条 `continue` 删掉 ⇒ 参数化里两行变红。
    """
    assert cs.merge_headers({"A": "old", "B": "b"}, incoming) == (None if incoming is None else expected)


def test_mask_roundtrip_keeps_credentials():
    """端到端：`GET` → 原样 `PUT` 回来 ⇒ 凭据**不变**（这是最常发生的一次交互）。"""
    cs.save_config(_cfg(servers=[_srv(headers={"Authorization": "Bearer s3cr3t"})]))
    view = cs.config_for_api()
    view["servers"][0]["url"] = "https://mcp2.example.com/mcp"   # 顺手改个别的字段

    cs.save_config(view, prev=json.loads(get_override(cs.KEY)))
    srv = cs.get_server("legal")
    assert srv["headers"] == {"Authorization": "Bearer s3cr3t"}, "掩码回传把凭据冲掉了"
    assert srv["url"] == "https://mcp2.example.com/mcp"


def test_clearing_all_headers():
    """`{}` = 清空全部（对象要清空必须整体置空）。"""
    cs.save_config(_cfg(servers=[_srv(headers={"A": "1", "B": "2"})]))
    cs.save_config(_cfg(servers=[_srv(headers={})]), prev=json.loads(get_override(cs.KEY)))
    assert cs.get_server("legal")["headers"] == {}


# ═══════════════════════════════════════════════════════════
# 校验（错误消息是给管理员看的，要能照着改）
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("cfg,frag", [
    (_cfg(servers=[_srv("BAD ID")]), "id"),
    (_cfg(servers=[_srv("ok"), _srv("ok")]), "重复"),
    (_cfg(servers=[_srv(url="ftp://x/y")]), "http://"),
    (_cfg(servers=[_srv(headers={"A": "x\r\nInjected: 1"})]), "换行"),
    (_cfg(servers=[_srv(headers={"Bad Name": "x"})]), "头名"),
    (_cfg(servers=[_srv(tools={"q": {"data_egress": "whatever"}})]), "data_egress"),
    (_cfg(allow=["10.0.0.0/8"]), "白名单"),
    (_cfg(allow=[""]), "空白"),
])
def test_validate_rejects(cfg, frag):
    """非法配置 ⇒ `ConfigError`，消息里点出是哪个 server 的哪个字段（管理员要照着改）。"""
    with pytest.raises(cs.ConfigError) as ei:
        cs.validate(cfg)
    assert frag in str(ei.value)


def test_validate_rejects_cidr_explicitly():
    """🔴 **CIDR 形式的内网白名单被明确拒绝**（不是静默当字符串匹配）。

    按网段放行要另写一份网段匹配 = 又一份判定实现，本批不做。
    静默接受 `10.0.0.0/8` 会让人以为"整个网段放行了"，而实际匹配的是字面串 —— 那是**虚假的安全感**。
    """
    with pytest.raises(cs.ConfigError) as ei:
        cs.validate(_cfg(allow=["10.0.0.0/8"]))
    assert "逐主机" in str(ei.value)


# ═══════════════════════════════════════════════════════════
# 白名单条目的形态：**归一后语义不变的收下，会变成"永不命中"的拒掉**
# ═══════════════════════════════════════════════════════════

def test_allowlist_accepts_a_pasted_url_and_actually_matches():
    """🔴 管理员手边那条完整地址（`http://127.0.0.1:8000/mcp`）**要能直接粘**。

    这是最可能发生的一次输入 —— 地址就写在同一屏的「地址」格里。
    `_host_key` 本来就负责去 scheme/端口/路径，而且 `host_in_allowed` 匹配时两侧
    也都经它 ⇒ 端口**从不参与匹配**，归一不丢信息。

    ⚠️ 断言分两层，缺一不可：
    ① 存下来的是**裸主机名**（界面上看得见"端口被去掉了"）；
    ② 用它去问 `host_allowed` 时**真的放行** —— 只断言 ① 的话，
       一个把条目原样存下的实现（靠匹配侧归一）也绿，但界面会一直显示那条 URL。

    变异：把 `_norm_allowlist` 换回 `_as_str_list` ⇒ ① 变红。
    """
    from octoever.mcp_ext.guard import host_allowed

    cs.save_config(_cfg(allow=["http://127.0.0.1:8000/mcp", "http://10.1.2.3:9999/x"]))
    allow = cs.load_config()["internal_host_allowlist"]
    assert allow == ["127.0.0.1", "10.1.2.3"], f"没归一成裸主机名：{allow}"

    assert host_allowed("127.0.0.1", allow) is True, "存下来的条目居然不生效"
    assert host_allowed("10.1.2.3", allow) is True


def test_allowlist_dedupes_after_normalization():
    """同一条主机被写成 URL 与裸名 ⇒ 只留一条（否则界面看起来像配了两个东西）。"""
    cs.save_config(_cfg(allow=["corp.local", "http://corp.local:8080/x"]))
    assert cs.load_config()["internal_host_allowlist"] == ["corp.local"]


def test_allowlist_rejects_a_glob_star_because_it_would_never_match():
    """🔴 **`*.corp.local` 必须被拒，不能收下。**

    条目**本身就是「含子域」语义**（`corp.local` 已经放行 `a.corp.local`），
    而 `*` **不是**通配语法：`_host_key('*.corp.local')` 原样保留它，
    拿 `*.corp.local` 去比 `news.corp.local` **恒为假**。

    收下的后果不是"少放行一个"，而是**永不命中** —— 管理员以为配好了，
    实际所有子域都被拦，而错误只在日志里表现为"内网地址不在白名单"（与本文件
    拒绝 CIDR 是同一条理由：虚假的覆盖感）。

    下面第二条断言把这个理由**钉在测试里**：它证明的正是"收下就死"这件事。
    若哪天 `crawl/security` 真的支持了通配符，这条会红 —— 那时该来这里重新拍板。
    """
    from octoever.crawl.security import host_in_allowed

    assert host_in_allowed("news.corp.local", ["*.corp.local"]) is False, (
        "通配符其实能命中？那本用例的前提（收下=永不命中）不成立，需要重新拍板")

    with pytest.raises(cs.ConfigError) as ei:
        cs.validate(_cfg(allow=["*.corp.local"]))
    assert "子域" in str(ei.value), "消息要告诉管理员该写什么（去掉 `*.` 就够了）"


def test_allowlist_rejects_entries_that_are_not_hosts():
    """含空格（典型是地址段 `10.0.0.0 - 10.0.0.255`）⇒ 拒。

    这类条目归一后仍是字面串 ⇒ 永不命中，同 CIDR。
    """
    with pytest.raises(cs.ConfigError) as ei:
        cs.validate(_cfg(allow=["10.0.0.0 - 10.0.0.255"]))
    assert "空格" in str(ei.value)


def test_allowlist_keeps_ipv6_loopback():
    """⚠️ `::1` 里带冒号 —— 所以**不能**用「含 `:` 就拒」来防 URL。

    IPv6 是这条白名单的真实成员（内网 MCP 监听 `[::1]` 是常态），
    拿冒号当判据会把它误杀。
    """
    from octoever.mcp_ext.guard import host_allowed

    cs.save_config(_cfg(allow=["::1", "[fd00::1]"]))
    allow = cs.load_config()["internal_host_allowlist"]
    assert allow == ["::1", "fd00::1"]
    assert host_allowed("::1", allow) is True


def test_save_rejects_plaintext_credential_leak(monkeypatch):
    """🔴 加密失败 ⇒ **抛**，绝不静默存明文。

    变异：把 `_encrypt_headers` 里的 raise 改成 `out[k] = v` ⇒ 变红。
    """
    import octoever.crawl.content_crypt as cc
    monkeypatch.setattr(cc, "encrypt_text", lambda v: v)   # 模拟加密器坏掉

    with pytest.raises(cs.ConfigError) as ei:
        cs.save_config(_cfg(servers=[_srv(headers={"Authorization": "Bearer s3cr3t"})]))
    assert "明文" in str(ei.value)
    assert get_override(cs.KEY) is None, "加密失败后仍然写了库"


def test_save_invalidates_discovery_cache():
    """🔴 配置写完必须**主动失效**发现缓存 —— 否则配完要等满 TTL 才生效。

    变异：把 `save_config` 末尾那句 `loader.invalidate()` 删掉 ⇒ 变红。
    """
    from octoever.mcp_ext import loader

    loader._CACHE["legal"] = loader._Entry(tools=[{"name": "x"}], expire_at=9e9)
    cs.save_config(_cfg(servers=[_srv()]))
    assert loader._CACHE == {}, "写完配置发现缓存没失效 ⇒ 管理员会以为「配了没反应」"


def test_save_roundtrip_preserves_tool_flags():
    """工具级的三个字段（enabled / data_egress / url_fields）原样往返。

    🔄 **2026-10-01 翻转**：`del` 这一格原来断言的是
    `"data_egress" not in tools["del"]`（"没表态的工具**不该**被塞上默认口径"）。
    口径反转后 `_norm_tool` **必须**给缺键的工具兜一个 `business` ⇒ 断言反过来。
    ⛔ 别把它改回去：那个键今天**是**形状的一部分（读 / 存 / 导出三个面同时看它）。

    🔴 **兜哪一档是有方向的**：必须是 `business`（含业务数据），⛔ 不是 `none` ——
    详见 `_norm_tool` 的 docstring（"宁可多声明一层，也不少声明一层"）。
    两条变异各守一半：**C1**（键消失）· **C2**（兜成 `none`）。
    """
    cs.save_config(_cfg(servers=[_srv(tools={
        "fetch": {"enabled": True, "data_egress": "business", "url_fields": ["url", "next"]},
        "del": {"enabled": False},
    })]))
    tools = cs.get_server("legal")["tools"]
    assert tools["fetch"]["enabled"] is True
    assert tools["fetch"]["data_egress"] == "business"
    assert tools["fetch"]["url_fields"] == ["url", "next"]
    assert tools["del"]["enabled"] is False
    # 🔴 缺键 ⇒ 兜 `business`（不是"没有这个键"，更不是 `none`）
    assert tools["del"]["data_egress"] == "business", \
        "没表态的工具必须被兜成「含业务数据」—— 那是更保守的那一档"
