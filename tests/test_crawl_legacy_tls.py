"""老式 TLS 服务端兼容开关（legacy_tls）测试。

覆盖用户报的 `ConnectError: [SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED]`（老 IIS 服务端
不支持 RFC 5746 安全重协商，OpenSSL 3.0+ 默认拒绝首次握手）：

- SSL 上下文：置回 `OP_LEGACY_SERVER_CONNECT`（0x4），**证书链与 hostname 校验全程不变**
  （≠ `verify=False`）—— 这是本开关的安全口径，必须回归守住；
- **默认路径零变化**：`legacy_tls=False` 时不传 `verify`（httpx 默认上下文）；
- 配置登记：`_TRANSPORT_KEYS` 站点权威 + 归属源写库被剥离 + `effective_source` 从站点档合并回来；
- 诊断共用同一事实源：`legacy_tls_hint()` 纯函数 → `/detect`、preview_diagnosis、`_conn_fail_reason`。
"""

import asyncio
import inspect
import ssl

import pytest

from octoever.crawl import compliance
from octoever.crawl.access import (SITE_DISPLAY_KEYS, default_access, effective_source,
                                   site_transport_display)
from octoever.crawl.data_source_store import _normalize_access, get_data_source_store
from octoever.crawl.engine import _conn_fail_reason
from octoever.crawl.fetcher import (LEGACY_TLS_ERR, CrawlFetcher, _legacy_tls_context,
                                    legacy_tls_hint)
from octoever.crawl.preview_diagnosis import diagnose_zero_hits
from octoever.crawl.source_store import (_TRANSPORT_KEYS, _normalize_fetch, _strip_transport,
                                         as_bool, get_crawl_source_store)

STORE = "default"
OP_LEGACY_SERVER_CONNECT = getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
# 真实报错样本（httpx 把 SSLError 包成 ConnectError，特征串原样透传）
_RAW_ERR = ("[SSL: UNSAFE_LEGACY_RENEGOTIATION_DISABLED] unsafe legacy renegotiation disabled"
            " (_ssl.c:1006)")


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每例先清空 meta 库（autouse），此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


# ── SSL 上下文本身 ─────────────────────────────────────────────────────────

def _ctx_of(fetcher: CrawlFetcher) -> ssl.SSLContext:
    return fetcher._clients[0]._transport._pool._ssl_context


def test_legacy_context_sets_flag_keeps_verification():
    ctx = _legacy_tls_context()
    assert ctx.options & OP_LEGACY_SERVER_CONNECT, "必须置回 0x4（否则老式服务端握手仍被拒）"
    assert ctx.verify_mode == ssl.CERT_REQUIRED, "这不是 verify=False：证书链校验必须照常"
    assert ctx.check_hostname is True, "hostname 校验必须照常"


def test_fetcher_default_path_unchanged():
    """关闭时不传 verify —— 与历史行为逐字节一致（httpx 默认上下文）。"""
    f = CrawlFetcher()
    assert f._tls_kw == {}
    assert not (_ctx_of(f).options & OP_LEGACY_SERVER_CONNECT)


def test_fetcher_legacy_tls_reaches_client():
    f = CrawlFetcher(legacy_tls=True)
    assert isinstance(f._tls_kw.get("verify"), ssl.SSLContext)
    ctx = _ctx_of(f)
    assert ctx.options & OP_LEGACY_SERVER_CONNECT
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_fetcher_legacy_tls_applies_to_every_client():
    """代理池每个 client 都要带上（否则走代理的请求仍被拒）。"""
    f = CrawlFetcher(legacy_tls=True, proxies=["http://127.0.0.1:1", "http://127.0.0.1:2"])
    assert len(f._clients) == 2
    for c in f._clients:
        assert c._transport._pool._ssl_context.options & OP_LEGACY_SERVER_CONNECT


def test_login_client_uses_same_tls(monkeypatch):
    """登录 POST 打的是同一台主机 —— 这里自建的 client 也必须带同一套 TLS 口径。"""
    import httpx
    seen: dict = {}

    class _FakeResp:
        status_code = 200
        cookies = {}

    class _FakeClient:
        def __init__(self, **kw):
            seen.update(kw)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            return _FakeResp()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
    f = CrawlFetcher(legacy_tls=True, login={"url": "https://gat.example.cn/login", "form": {"u": "x"}})
    asyncio.run(f._do_login())
    assert isinstance(seen.get("verify"), ssl.SSLContext)
    assert seen["verify"].options & OP_LEGACY_SERVER_CONNECT


# ── 纯函数：特征串识别 + 宽松布尔 ────────────────────────────────────────────

def test_legacy_tls_hint_hit_miss_and_none():
    hint = legacy_tls_hint(f"ConnectError: {_RAW_ERR}")
    assert LEGACY_TLS_ERR in _RAW_ERR
    assert "站点档案" in hint and "TLS" in hint          # 人话里给出「去哪儿开」的指引
    assert legacy_tls_hint("ConnectError: [Errno 61] Connection refused") == ""
    assert legacy_tls_hint("") == ""
    assert legacy_tls_hint(None) == ""


@pytest.mark.parametrize("value,expected", [
    (None, False), (False, False), (True, True),
    ("", False), ("0", False), ("false", False), ("False", False), ("否", False), ("关", False),
    ("1", True), ("true", True), ("True", True), ("yes", True), ("on", True), ("是", True),
])
def test_as_bool_csv_strings(value, expected):
    """CSV 导入传进来的是**字符串** —— 裸 `bool("false")` 恒为 True，会把「关」读成「开」。"""
    assert as_bool(value) is expected


# ── 配置登记 / 站点权威 / 剥离与合并 ────────────────────────────────────────

def test_transport_keys_and_defaults():
    assert "legacy_tls" in _TRANSPORT_KEYS           # 站点权威键（归属源随站点档）
    assert "legacy_tls" in SITE_DISPLAY_KEYS         # 非凭据，可 API 只读回显
    assert default_access()["legacy_tls"] is False   # 存量站点解析出 False → 行为零变化
    assert site_transport_display({})["legacy_tls"] is False


def test_normalize_fetch_keeps_flag_and_reads_csv_strings():
    assert _normalize_fetch({"legacy_tls": True})["legacy_tls"] is True
    assert _normalize_fetch({"legacy_tls": "false"})["legacy_tls"] is False   # 回归 bool("false") 陷阱
    assert _normalize_fetch({})["legacy_tls"] is False


def test_normalize_access_keeps_flag():
    assert _normalize_access({"legacy_tls": True})["legacy_tls"] is True
    assert _normalize_access({"legacy_tls": "否"})["legacy_tls"] is False


def test_strip_transport_drops_flag_for_owned_source():
    """归属源写库时传输键一律不落库（引擎读站点档）——legacy_tls 必须同族，否则源级压过站点。"""
    assert "legacy_tls" not in _strip_transport({"legacy_tls": True, "cookies": {"a": "1"}})


def test_effective_source_merges_flag_from_site():
    ds = get_data_source_store().create(STORE, {"name": "老站", "domain": "gat.example.cn"}, "creator")
    get_data_source_store().update_access(STORE, ds["id"], {"legacy_tls": True})
    src = get_crawl_source_store().create(STORE, {
        "name": "归属源", "type": "list_page", "seeds": ["https://gat.example.cn/list"],
        "allowed_domains": ["gat.example.cn"], "data_source_id": ds["id"],
        "parse": {"selector": "li a"}, "fetch": {"legacy_tls": True},
    }, "creator")
    assert "legacy_tls" not in (src.get("fetch") or {}), "归属源写库应被剥离"
    assert effective_source(src, STORE)["fetch"]["legacy_tls"] is True


def test_effective_source_unowned_keeps_source_level():
    src = get_crawl_source_store().create(STORE, {
        "name": "独立源", "type": "list_page", "seeds": ["https://standalone.example.cn/list"],
        "allowed_domains": ["standalone.example.cn"],
        "parse": {"selector": "li a"}, "fetch": {"legacy_tls": True},
    }, "creator")
    assert effective_source(src, STORE)["fetch"]["legacy_tls"] is True


# ── 诊断：同一事实源被 /detect、试抓预览、run 失败原因共用 ────────────────────

def test_preview_diagnosis_recognizes_legacy_tls():
    out = diagnose_zero_hits(stats={"fetched": 0}, logs=[f"WARN 抓取失败: {_RAW_ERR}"])
    assert out["kind"] == "tls_legacy"
    assert "TLS" in out["message"]
    assert out["suggests_render"] is False   # 该场景渲染不是解法，别误导用户去切渲染


def test_conn_fail_reason_replaces_raw_ssl_with_human_text():
    msg = _conn_fail_reason(RuntimeError(_RAW_ERR))
    assert LEGACY_TLS_ERR not in msg          # 不可读的原始串不再直接露给用户
    assert "TLS" in msg and "兼容" in msg
    # 其余错误保持原口径
    plain = _conn_fail_reason(RuntimeError("Connection refused"))
    assert plain == "连接失败: RuntimeError: Connection refused"


# ── 合规探测通道必须同步（否则「开了开关仍过不了自动检查」= 端到端白做）──────

def test_compliance_probe_forwards_legacy_tls(monkeypatch):
    captured: dict = {}

    async def fake(url, *, timeout, user_agent, legacy_tls=False, **kw):
        captured["legacy_tls"] = legacy_tls
        return 200, "User-agent: *\nAllow: /\n<html><body></body></html>"

    monkeypatch.setattr(compliance, "_httpx_fetcher", fake)
    source = {"name": "老站", "seeds": ["https://gat.example.cn/"], "allowed_domains": ["gat.example.cn"],
              "parse": {"selector": "li a"}, "fetch": {"legacy_tls": True}}
    asyncio.run(compliance.run_auto_check(source))
    assert captured["legacy_tls"] is True


def test_compliance_fetcher_signature_has_flag():
    assert inspect.signature(compliance._httpx_fetcher).parameters["legacy_tls"].default is False
