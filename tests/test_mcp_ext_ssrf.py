"""外部工具（⑤）的 SSRF 闸门 —— **两个面**，两条都必须有判别力。

| 面 | 是什么 | 谁去请求 | 闸门在哪 |
|---|---|---|---|
| 面 1 | 我们要连的 MCP server 地址 | **我们** | `guard.check_url`（写配置时 + **连接前**） |
| 面 2 | **工具参数里的 URL** | **远端** | `guard.make_pre_check`（`_run_one_tool` 里，**调用之前**） |

## 面 2 为什么是真缺口

政企客户的 MCP server 常常**就部署在同一内网**（甚至同一集群）。模型生成
`http://127.0.0.1:8000/api/v1/...` ⇒ **远端以它的身份（内网互信 / 无认证）去请求我们的 API**
= 经第三方绕回打自己。所以入参校验不是"帮远端挡枪"，是保护我们自己。

## 🔴 本文件的判别力在哪（最容易写成空用例的一处）

「pre_check 拒了内网地址」这条，若只断言「返回了拒绝文本」，那么一个
**"先拨号、拿到结果之后再拒绝"** 的实现**照样绿**。唯一有判别力的断言是
**「远端一次都没被调用」** —— 见 `test_pre_check_denies_before_any_remote_call`
（用 `_run_one_tool` + 一个记账用的 handler，断言记账为 0）。

## 🔴 绝不重写判定

`is_internal_host` 在本仓**修过绕过漏洞**（判据从正则改成 `socket.inet_aton`）。
本文件里那组「非标准 IPv4」用例就是那次修复的回归钉 —— 它们同时也钉住
**我们没有在 `mcp_ext` 里另写一份判定**（另写一份的话，这组必然漏掉几个写法）。

## 🆕 批 11 起还管第三个面：**连接前**那次复检的**可见性**（文件末尾 §面 1·连接前）

上面那张表里"面 1 的闸门在**连接前**"这一格，原来只被当**纯函数**测过
（`test_mcp_ext_stdio.py` 那两条：返回理由 / 返回 `None`）—— **没有一条**看着
"它到得了模型"。那三条在文件末尾，判据与两条变异见 §7.1。
⚠️ 它们的由来是一句**被实测推翻**的设计稿断言，缘由写在那一节的抬头里。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.agent.registry import ToolSpec
from octoever.agent.loop import _run_one_tool
from octoever.mcp_ext import guard


# ═══════════════════════════════════════════════════════════
# 面 1：要连的地址
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000/mcp",
    "http://localhost:8000/mcp",
    "http://169.254.169.254/latest/meta-data/",   # 云元数据服务
    "http://10.0.0.5:8080/mcp",
    "http://192.168.1.10/mcp",
    "http://[::1]:8000/mcp",
])
def test_internal_url_rejected_without_whitelist(url):
    """内网 / 环回地址，白名单为空 ⇒ **拒**（且原因是人话，管理员知道该去哪加白名单）。"""
    reason = guard.check_url(url, [])
    assert reason, f"内网地址被放行了：{url}"
    assert "内网" in reason or "环回" in reason


@pytest.mark.parametrize("url", [
    "http://2130706433/mcp",        # 127.0.0.1 的十进制写法
    "http://0x7f000001/mcp",        # 十六进制
    "http://0177.0.0.1/mcp",        # 八进制
    "http://127.1/mcp",             # 短写法
])
def test_nonstandard_ipv4_forms_also_rejected(url):
    """🔴 **非标准 IPv4 写法**必须一起拦住。

    这四种写法曾经**全部绕过**本仓的 SSRF 判定（判据后来改成 `socket.inet_aton`）。
    它们在这里的作用是双重的：
    ① 钉住那次修复不回归；② 钉住 `mcp_ext/guard.py` **只 import、没重写** ——
    一旦有人"顺手"在 MCP 模块里另写一份判定，这组用例就会红。
    """
    assert guard.check_url(url, []), f"非标准 IPv4 写法绕过了判定：{url}"


@pytest.mark.parametrize("url", [
    "https://mcp.example.com/mcp",
    "http://mcp.example.com:3000/mcp",
    "https://8.8.8.8/mcp",
])
def test_public_url_allowed(url):
    """公网一律放行 —— 白名单**只**作用于"已被判为内网"的 host，绝不参与公网判定。"""
    assert guard.check_url(url, []) is None


@pytest.mark.parametrize("url", [
    # 🔴 解析器差异绕过：`extract_host` 看到 evil.com（公网），
    # 而 URL 规范意义下的 host 是 127.0.0.1 —— **httpx 连的就是后一个**。
    "http://127.0.0.1#@evil.com/",
    "http://127.0.0.1?@evil.com/",
    "http://evil.com#@127.0.0.1/",
    "http://127.0.0.1/@evil.com/",
])
def test_parser_differential_bypass_blocked(url):
    """🔴 **两个解析器的差异不得成为绕过路径。**

    这一组是**真实发现**：初版 `guard.check_url` 只看 `extract_host`，
    于是 `http://127.0.0.1#@evil.com/` 被判成"公网 evil.com" ⇒ **放行**，
    而 httpx 会连 **127.0.0.1**。

    修法是 `_candidate_hosts()`：两种解读**全都要过闸**，任一落在内网就拒。
    变异：把 `_candidate_hosts` 改回只看 `extract_host`（或只看 `urlsplit`）⇒ 本组变红。
    """
    reason = guard.check_url(url, [])
    assert reason, f"解析器差异绕过了判定：{url}"


def test_url_without_host_rejected():
    """`http://` 这种"有 scheme 没 host"的地址要**当场**拒，而不是留到连接期才炸。

    （初版这里也有洞：`extract_host("http://")` 返回 `"http"` —— 一个非空字符串 ——
    于是被判成"公网 host http"而放行。）
    """
    for url in ("http://", "https://", "http:///path", "http://?q=1"):
        assert guard.check_url(url, []), f"无 host 的地址被放行了：{url}"


def test_scheme_and_host_checked():
    """非 http(s) 的 scheme 与解析不出 host 的地址都要拒。

    🆕 2026-09-30（stdio 批）：这条断言**一个字都没改** —— 支持新传输**没有放宽闸门**。
    ⚠️ 但措辞要纠正一处旧误导：这里以前写着"（stdio 之类）"，而 stdio 走的是
    `loader._url_gate` **跳过调用**这条路（它的 `url` 恒为空串，压根没有"我们的拨号地址"
    这个概念）⇒ 它**从不经过** `check_url`。这两件事的差别很要紧：
    跳过的是**调用**，不是**闸门**（`_ALLOWED_SCHEMES` 与 `config_store._URL_SCHEMES`
    两个常量都没动，见 `config_store.py` 那处 2026-09-30 反转记录）。
    """
    assert guard.check_url("ftp://example.com/x", [])
    assert guard.check_url("file:///etc/passwd", [])
    assert guard.check_url("", [])
    assert guard.check_url("http://", [])


# ═══════════════════════════════════════════════════════════
# 内网白名单（S2：允许内网 MCP，但走显式 host 白名单）
# ═══════════════════════════════════════════════════════════

def test_whitelist_allows_internal_host_and_subdomains():
    """白名单命中（含子域）⇒ 放行；**未命中仍然拒**（双向都要钉）。

    变异：把 `host_allowed` 写成「白名单非空就放行一切」⇒ 后半条变红。
    """
    assert guard.check_url("http://mcp.corp.local/mcp", ["corp.local"]) is None
    assert guard.check_url("http://corp.local/mcp", ["corp.local"]) is None
    # 未命中：白名单里有别的条目，不代表这个 host 被放行
    assert guard.check_url("http://10.0.0.5/mcp", ["corp.local"])
    assert guard.check_url("http://a.corp.local/mcp", ["other.local"])


def test_whitelist_does_not_widen_public_side():
    """🔴 白名单**绝不扩宽公网侧**：配了一条公网 host 不会让内网 host 跟着放行。

    变异：把 `host_allowed` 写成 `return host_in_allowed(host, allowlist) or True` 之类，
    或干脆不调 `is_internal_host`（"白名单是唯一判据"）⇒ 第一条变红。
    """
    assert guard.check_url("http://10.0.0.5/mcp", ["example.com"])
    assert guard.check_url("https://example.com/mcp", ["example.com"]) is None


def test_suffix_confusion_not_allowed():
    """`xcorp.local` 不能命中白名单条目 `corp.local`（子域匹配不是"后缀字符串包含"）。"""
    assert guard.check_url("http://xcorp.local/mcp", ["corp.local"])


# ═══════════════════════════════════════════════════════════
# 面 2：工具参数里的 URL
# ═══════════════════════════════════════════════════════════

def test_pre_check_blocks_internal_url_argument():
    """参数里指向内网 ⇒ 拒，且文案明说「**本次未调用外部服务**」（模型才知道真的没发生）。"""
    pre = guard.make_pre_check("srv", ["url"], [])
    reason = pre({"url": "http://127.0.0.1:8000/api/v1/admin/users"})
    assert reason
    assert "未调用" in reason, "拒绝文案没告诉模型「远端一次都没被调用」"


def test_pre_check_allows_public_url_argument():
    pre = guard.make_pre_check("srv", ["url"], [])
    assert pre({"url": "https://example.com/page"}) is None


def test_pre_check_ignores_non_url_fields_and_missing():
    """只查**管理员写死的字段名**，不做"像不像 URL"的猜测。

    🔴 这条钉住的是设计取舍：绝不"正则扫所有参数"。所以：
    · 没配 `url_fields` ⇒ 什么都不查（哪怕参数里明摆着一个内网地址）；
    · 配了字段但值既不是 URL 也不是主机名 ⇒ 放行（让远端报它自己的参数错误，我们不猜）。
    """
    assert guard.make_pre_check("srv", [], [])({"url": "http://127.0.0.1:8000/"}) is None
    pre = guard.make_pre_check("srv", ["url"], [])
    assert pre({"url": "不是地址"}) is None
    assert pre({}) is None
    assert pre({"url": None}) is None
    assert pre({"url": "   "}) is None


def test_pre_check_blocks_bare_internal_host_argument():
    """🔴 **裸主机名 / 裸 IP** 也要拦 —— 远端可能直接把它当 host 去取。

    ⚠️ 这条只有"两个解析器都问"才成立：`urlsplit("10.0.0.5").hostname` 是 `None`
    （没有 scheme），光靠它就会放行；是 `extract_host` 那一侧取出了 `10.0.0.5`。
    变异：把 `_candidate_hosts` 改成只用 `urlsplit` ⇒ 变红。
    """
    pre = guard.make_pre_check("srv", ["target"], [])
    assert pre({"target": "10.0.0.5"}), "裸内网 IP 被放行了"
    assert pre({"target": "127.0.0.1:8000/admin"}), "裸内网 host:port 被放行了"
    # 公网裸主机名放行（远端会报它自己的参数错误，我们不猜）
    assert pre({"target": "api.example.com"}) is None


def test_pre_check_parser_differential_blocked():
    """面 2 同理：一个参数值里的两种 host 解读，任一落在内网就拒。"""
    pre = guard.make_pre_check("srv", ["url"], [])
    assert pre({"url": "http://127.0.0.1#@evil.com/"}), "面 2 被解析器差异绕过"


def test_pre_check_blocks_non_http_scheme():
    pre = guard.make_pre_check("srv", ["target"], [])
    assert pre({"target": "file:///etc/passwd"})
    assert pre({"target": "gopher://127.0.0.1:6379/_x"})


def test_pre_check_respects_whitelist():
    """面 2 与面 1 共用同一道判据 ⇒ 白名单对内网入参同样生效（否则会出现
    "配得进去但调不动"或反过来的分叉）。"""
    assert guard.make_pre_check("srv", ["url"], ["corp.local"])(
        {"url": "http://api.corp.local/v1"}) is None
    assert guard.make_pre_check("srv", ["url"], ["other.local"])(
        {"url": "http://api.corp.local/v1"})


# ═══════════════════════════════════════════════════════════
# 🔴 判别力所在：**远端一次都不能被调用**
# ═══════════════════════════════════════════════════════════

def _run(spec: ToolSpec, args: dict):
    """跑一次 `_run_one_tool`（同步包装，避免 pytest-asyncio 依赖）。

    ⚠️ 只回**前三个** `(out, ok, elapsed_ms)`：`_run_one_tool` 还有第 4 个
    `attempts`（批 10 加重试时新加的），本文件的判据一条都不看它。

    🔴 **本包装曾经漏跟一次，代价值得记**：批 10 把返回值从 3 元组改成 4 元组时
    这里没跟 ⇒ 下面三个调用点在**收集执行期**就 `ValueError: too many values to unpack`
    ⇒ **本文件整个不执行**，而默认不跑全量 pytest ⇒ 直到批 11 动同一个面才发现。
    所以这里**显式解 4 个再回 3 个**（⛔ 不用 `[:3]` 切片）：切片会让"将来再加一个
    返回值"变成静默取前三个，而显式解包下一次改 arity 时**当场红**。
    """
    from octoever.agent.registry import ToolCtx

    ctx = ToolCtx(tenant_id="t_ssrf", username="alice")
    out, ok, elapsed_ms, _attempts = asyncio.run(_run_one_tool(
        {"name": spec.name, "args": args}, [spec], ctx, 1, 1, lambda _e: None))
    return out, ok, elapsed_ms


def test_pre_check_denies_before_any_remote_call():
    """🔴 被 pre_check 拦下时，**远端 handler 一次都没被调用**。

    这是面 2 唯一有判别力的断言。只断言"返回了拒绝文本"是**空用例**：
    「先调用、拿到结果、再返回拒绝文本」的实现照样能过那条断言。
    变异：把 `_run_one_tool` 里 pre_check 挪到 `await spec.handler(...)` **之后** ⇒ 变红。
    """
    calls: list[dict] = []

    async def _handler(args, ctx) -> str:
        calls.append(args)          # 真的拨号了才会记账
        return "远端结果"

    spec = ToolSpec(
        name="mcp__srv__fetch",
        description="d", input_schema={"type": "object"}, readonly=True,
        handler=_handler,
        pre_check=guard.make_pre_check("srv", ["url"], []),
    )
    out, ok, _ms = _run(spec, {"url": "http://169.254.169.254/latest/meta-data/"})

    assert calls == [], "被拦下的调用仍然拨号到了远端 —— SSRF 闸门形同虚设"
    assert ok is False, "拒绝要进 trace 的 ok=False（审计轨迹里要看得见）"
    assert "未调用" in out


def test_pre_check_denial_is_not_fatal_and_model_can_retry():
    """拒绝走**正常回喂路径**（永不抛）：模型能看到原因并换个做法。

    变异：让 pre_check 的拒绝改成 raise ⇒ 「工具抛异常」分支的文案变了 ⇒ 变红
    （且更糟：异常路径下不会把拒绝原因原样交给模型）。
    """
    async def _handler(args, ctx) -> str:
        return "不应该被调用"

    spec = ToolSpec(
        name="mcp__srv__fetch", description="d",
        input_schema={"type": "object"}, readonly=True, handler=_handler,
        pre_check=guard.make_pre_check("srv", ["url"], []),
    )
    out, ok, _ = _run(spec, {"url": "http://10.0.0.5/"})
    assert ok is False
    assert "10.0.0.5" in out, f"拒绝原因没原样回喂给模型：{out!r}"


def test_pre_check_own_failure_means_allow_not_deny():
    """🔴 闸门**自己出错**时按「放行」处理。

    两个理由（写在 `loop._run_pre_check` 的 docstring 里）：校验器故障与"入参真的危险"
    是两件事；且 `_run_one_tool` 的契约是永不抛。安全上可接受，因为**面 1 那道闸门
    在 handler 内部**，即使这里失手，真正拨号那一层还会再查一次。

    变异：把 `_run_pre_check` 的 except 改成 `return "..."`（拒绝）⇒ 变红。
    """
    calls: list[str] = []

    def _broken_pre_check(args):
        raise RuntimeError("配置形状变了 / 正则炸了")

    async def _handler(args, ctx) -> str:
        calls.append("called")
        return "远端结果"

    spec = ToolSpec(
        name="mcp__srv__t", description="d", input_schema={"type": "object"},
        readonly=True, handler=_handler, pre_check=_broken_pre_check,
    )
    out, ok, _ = _run(spec, {})
    assert calls == ["called"], "闸门自身故障被当成了「入参危险」"
    assert ok is True


def test_pre_check_returns_none_by_default():
    """没有 `pre_check` 的工具（三个内置工具）零影响 —— 默认值就是"没有这道闸门"。"""
    assert ToolSpec(
        name="x", description="d", input_schema={}, readonly=True,
        handler=lambda a, c: None,
    ).pre_check is None


# ═══════════════════════════════════════════════════════════
# 🆕 批 11（§10 ⑤）：面 1 的**连接前**那一次复检 —— 拒绝必须到得了模型
# ═══════════════════════════════════════════════════════════
#
# ## 🔴 这批的起因是一句**被实测推翻**的话，记在这里免得被再抄一遍
#
# 设计稿 §1.2 写着：面 1 的拒绝「**不产生 `tool_result`** ⇒ **模型看不见**这次拦截」。
# 照它做，就该"新开一条让模型看见的路"。**实测：那句话是错的。**
#
# `loader._make_handler` 里那句 `raise RuntimeError(f"外部服务地址被安全策略拒绝：{reason}")`
# 会一路冒到 `loop._run_one_tool` 的 `except Exception`（`loop.py:1194`）⇒ 被兜成
# `ok=False` 的**失败文案**，与超时/异常那两种结局走同一条路 ⇒ **它本来就产生 `tool_result`**，
# 文案里还带着那句可操作的指引（"请由超级管理员把主机名加进内网地址白名单"）。
#
# ⇒ 面 C 真正缺的**不是行为，是证据**：全仓只有 `test_mcp_ext_stdio.py` 那两条把
# `_url_gate` 当**纯函数**测（返回理由 / 返回 `None`），**没有任何一条**看着"它到得了模型"。
# 所以本节的判据是**回归钉**，⛔ 不是新功能。
#
# ## 另一半（发现期）刻意不管
#
# `refresh()`（`loader.py:657`）里那次 `_url_gate` 拒绝了 ⇒ 该 server 缓存成 error 条目
# ⇒ **零工具**。这是**装配**失败、不是拦截：模型侧对它 fail-quiet（目录里没有它，
# 与"工具坏了"同一档），管理员侧 `probe`（`loader.py:1831-1833`）**显式**回
# 「外部服务地址被安全策略拒绝：…」。⇒ 与「场景工具缺失对模型 fail-quiet / 对管理员
# fail-loud」是同一条既定口径，**不在本批改**。

def _gated_spec(monkeypatch, *, url="http://10.0.0.5/mcp", allowlist=()):
    """造一个走**真** `_make_handler` 的 spec，并给"拨号"与"排队"各装一个记账器。

    两个记账器都是**同步**触发的（`_transport` 那支故意写成同步函数）：`async with`
    会先**同步调用**它 ⇒ 一旦走进那一行，`dialed` 当场非空 —— 而"协程体没被 await"
    那种写法会让记账**静默不发生**，变异体反而看不出来。
    """
    from octoever.mcp_ext import loader

    dialed: list[str] = []
    queued: list[str] = []

    def _no_transport(server, **_kw):
        dialed.append(server["id"])
        raise RuntimeError("闸门没拦住 —— 真的走到拨号那一行了")

    async def _no_acquire(tenant_id, **_kw):
        queued.append(tenant_id)

    monkeypatch.setattr(loader, "_transport", _no_transport)
    monkeypatch.setattr(loader.bulkhead, "acquire", _no_acquire)

    server = {"id": "s1", "url": url}
    spec = ToolSpec(
        name="mcp__s1__remote_a", description="d", input_schema={"type": "object"},
        readonly=True,
        handler=loader._make_handler(server, "remote_a", list(allowlist), "t_ssrf"),
        untrusted_output=True,
    )
    return spec, dialed, queued


def test_conn_time_gate_reaches_the_model_as_a_tool_result(monkeypatch):
    """🔴 连接前闸门拒绝 ⇒ **模型看得见**（`ok=False` + 拒绝理由进 `out`）。

    这条钉的是"**拒绝不静默**"：一个 `return ""` 式的实现会让模型拿到一次**空结果**
    ——它会以为自己查过了、只是没查到，于是拿这个"空白"当结论继续说下去。
    （配置可能在写入之后被绕过 API 直接改库、DNS 也可能已经变了 ⇒ 这一支**可达**，
     不是理论分支。）

    变异（§10 ⑤ 的连接前面）：
      · **C1** 把 `raise RuntimeError(...)` 换成 `return ""` ⇒ 本条的可见性断言红；
      · **C2** 把 `reason = _url_gate(server, allowlist)` 换成 `reason = None`
        ⇒ 闸门整个没接上 ⇒ 三条断言全红。
    """
    spec, _dialed, _queued = _gated_spec(monkeypatch)
    out, ok, _ms = _run(spec, {})

    assert ok is False, f"被安全闸门拒绝的调用被当成了成功：{out!r}"
    assert "外部服务地址被安全策略拒绝" in out, (
        f"拒绝理由没进模型看到的那段文本 ⇒ 模型会把它当成一次普通失败：{out!r}")
    # 理由是**给管理员的可操作指引**，⛔ 不能只剩一句"被拒了"
    assert "内网" in out and "白名单" in out, out


def test_conn_time_gate_fires_before_dialing_and_before_the_bulkhead(monkeypatch):
    """🔴 两件事都必须在**闸门之后**：拨号、以及占并发名额。

    「先排队再判地址」的形态很隐蔽：功能上仍然拒绝，但**安全闸门开始吃配额**
    —— 管理员会发现额度被一堆从未发生的调用耗尽（`loader.py:1453-1454` 那条注释
    写死了这个口径，它的理由是配额是"调用量"口径）。⇒ 断言 `queued` 为空。
    ⚠️ 同一件事在记录层还有一条：这一支**不进记账区**（不计熔断）。那条的装置在
    `test_mcp_ext_bulkhead.py` 里，本文件不重复。
    """
    spec, dialed, queued = _gated_spec(monkeypatch)
    _run(spec, {})

    assert dialed == [], f"闸门放行了这次调用，真的去连了：{dialed}"
    assert queued == [], f"闸门排在占名额**之后** ⇒ 安全拒绝在吃调用配额：{queued}"


def test_conn_time_gate_still_lets_a_whitelisted_host_through(monkeypatch):
    """成对的一半：**白名单里的主机照常放行**（否则"闸门生效"就成了"什么都拦"）。

    这条不拨真的网：`_no_transport` 会在**拨号那一行**当场抛，所以它在测的是
    「**越过了闸门**」（`dialed` 非空），⛔ 不是在测"白名单主机应该报错"。
    （同一个地址，只把 `10.0.0.5` 加进白名单 ⇒ 行为从"拒"翻成"放行"，
     两次差的**只有名单这一个变量**。）
    """
    spec, dialed, _queued = _gated_spec(monkeypatch, allowlist=["10.0.0.5"])
    _run(spec, {})
    assert dialed == ["s1"], "白名单里的主机被闸门拦下了（那片白名单等于没生效）"


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
MUTATIONS = [
    # 🔴 C1 打**可见性**：拒绝照常发生（仍旧不拨号、不排队），只是**不说**了。
    #    这是本节唯一有判别力的方向 —— `dialed`/`queued` 两条断言在这个变异下**仍然绿**，
    #    因为"静默跳过"与"如实拒绝"在**副作用**上完全一样，区别只在那句话。
    ("C1 连接前闸门的拒绝改成静默（`return \"\"`）",
     "src/octoever/mcp_ext/loader.py",
     '            raise RuntimeError(f"外部服务地址被安全策略拒绝：{reason}")',
     '            return ""  # 变异：静默跳过',
     ("tests/test_mcp_ext_ssrf.py"
      "::test_conn_time_gate_reaches_the_model_as_a_tool_result")),
    # 🔴 C2 打**接线**：闸门还在（函数没删），但调用点不再用它 ⇒ 会真的去拨号、去排队。
    #    这条同时打红"不吃配额"那一条 —— C1 打不红它，两条互补。
    ("C2 闸门没接上（调用点不再用 `_url_gate` 的结果）",
     "src/octoever/mcp_ext/loader.py",
     "        reason = _url_gate(server, allowlist)",
     "        reason = None  # 变异：闸门没接上",
     ("tests/test_mcp_ext_ssrf.py"
      "::test_conn_time_gate_fires_before_dialing_and_before_the_bulkhead")),
]
