"""STDIO 传输的 MCP 接入（2026-09-30 批）—— 判据层。

本批是**一次有意的红线反转**（`mcp_ext` 此前只有 Streamable HTTP，且 stdio 被写成
"永不实现"）。反转的代价必须由判据钉住，而不是靠注释里那几句话。本文件守五条：

1. **缺键 ⇒ http**（存量配置反过来的默认值等于"升级即静默起子进程"）；
2. **环境变量裁剪**（子进程只拿 SDK 白名单那几个 + 平台默认 + 管理员声明的，
   ⛔ 绝不见 `os.environ` —— 平台自己的 `.env` 里有 DATABASE_URL / JWT_SECRET）；
3. **闸门没有放宽**：`_url_gate` 跳过的是**调用**，`guard.check_url` 与两个 scheme
   常量一个字都没改；
4. **凭据走同一套**：stdio 的 `env` 与 HTTP 的 `headers` 共用 `oc1:` 加密 / 合并 /
   `crypt_failed` fail-closed；
5. **体积闸门在 stdio 上也在**（HTTP 那条 `_CappedTransport` 是 httpx 专用的）；
6. **出厂可运行性**（文件末尾那一节）：`.env.example` 必须能**直接当 `.env` 用**（它自己曾经
   就是一启动就崩的来源），以及解释器白名单 ⇄ Dockerfile **逐项对齐** —— 客户不必另装任何东西。

## 手法：打桩**源模块属性**

`_transport` 里那三个 `from mcp... import ...` 是**函数内**的 ⇒ `monkeypatch.setattr`
到 `mcp.client.stdio.stdio_client` 上就生效。⛔ 把它们提到模块顶层会让本文件的
全部假传输**静默失效**（真的去拨号/起进程），而"失败"看起来像环境问题。

另外每条用例都把 http 那一侧换成**"被调用即失败"**：若有代码路径偷偷走了 http 分支，
要当场红，而不是静默出网（慢、且结果依赖环境）。

⚠️ 真起子进程的那条端到端在 `tests/test_mcp_ext_stdio_integration.py`。
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager

import pytest

from octoever.config import settings
from octoever.mcp_ext import breaker, bulkhead, errors, guard
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader as loader_mod


@pytest.fixture(autouse=True)
def _clean_state():
    """信号量与熔断态都是**进程内单例** ⇒ 用例之间必须隔离。"""
    bulkhead.reset()
    breaker.reset()
    loader_mod._STDIO_HEAL_LAST.clear()   # 自愈冷却也是进程内单例
    yield
    bulkhead.reset()
    breaker.reset()
    loader_mod._STDIO_HEAL_LAST.clear()


def _on(monkeypatch, *, enabled=True, commands="npx,python,python3", concurrency=4, env=None):
    monkeypatch.setattr(settings, "mcp_ext_stdio_enabled", enabled)
    monkeypatch.setattr(settings, "mcp_ext_stdio_commands", commands)
    monkeypatch.setattr(settings, "mcp_ext_stdio_concurrency", concurrency)
    monkeypatch.setattr(settings, "mcp_ext_stdio_env", env or {})


# ═══════════════════════════════════════════════════════════
# 夹具：假的 stdio 传输 + 假的会话
# ═══════════════════════════════════════════════════════════

@asynccontextmanager
async def _cm(value=None):
    yield value


def _no_http(monkeypatch):
    """http 那一侧换成"被调用即失败"（见模块 docstring）。"""
    def _boom(*a, **kw):
        raise AssertionError("stdio 条目走了 http 分支（build_client / streamable_http）")

    import mcp.client.streamable_http as _http_mod

    monkeypatch.setattr(loader_mod, "build_client", _boom)
    monkeypatch.setattr(_http_mod, "streamable_http_client", _boom)


def _install_stdio(monkeypatch):
    """假 `stdio_client`：记下收到的 `StdioServerParameters`，只 yield `(None, None)`。"""
    import mcp.client.stdio as _stdio_mod

    seen: list[dict] = []

    @asynccontextmanager
    async def _fake(params, errlog=None):
        seen.append({"params": params, "errlog": errlog})
        yield (None, None)

    monkeypatch.setattr(_stdio_mod, "stdio_client", _fake)
    _no_http(monkeypatch)
    return seen


class _TextBlock:
    type = "text"

    def __init__(self, text):
        self.text = text


class _CallResult:
    is_error = False
    result_type = "tool_result"

    def __init__(self, text="远端返回的一句话", structured=None):
        self.content = [_TextBlock(text)]
        self.structured_content = structured


class _FakeSession:
    """够 `_handler` / `_discover_once` 跑完全程的最小假会话。"""

    def __init__(self, *a, result=None, list_result=None, probe=None, **kw):
        self._result = result if result is not None else _CallResult()
        self._list = list_result
        self._probe = probe
        self.calls: list[tuple] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def call_tool(self, name, args, read_timeout_seconds=None):
        self.calls.append((name, args))
        if self._probe is not None:
            self._probe()
        return self._result

    async def list_tools(self):
        return self._list


def _install_session(monkeypatch, make):
    """把 `ClientSession` 换成 `make()` 造出来的那个；`_negotiate` 变空操作。"""
    import mcp.client.session as _session_mod

    from octoever.mcp_ext import loader as lm

    holder = {}

    class _Factory:
        def __init__(self, *a, **kw):
            holder["s"] = make()

        async def __aenter__(self):
            return holder["s"]

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(_session_mod, "ClientSession", _Factory)

    async def _noop(session):
        return None

    monkeypatch.setattr(lm, "_negotiate", _noop)
    return holder


def _stdio_server(sid="demo", *, command="python3", args=None, env=None, cwd=""):
    return {"id": sid, "transport": "stdio", "url": "", "command": command,
            "args": list(args or []), "cwd": cwd, "env": dict(env or {}),
            "enabled": True, "tools": {}, "skills": [], "crypt_failed": False,
            "headers": {}}


# ═══════════════════════════════════════════════════════════
# 1. transport 判定：缺键 ⇒ http
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("server,expected", [
    ({}, "http"),                                        # 缺键（存量配置的形状）
    ({"transport": "http"}, "http"),
    ({"transport": "stdio"}, "stdio"),
    ({"transport": "sse"}, "http"),                      # 不认识 ⇒ http
    ({"transport": None}, "http"),
    ({"transport": 123}, "http"),
])
def test_transport_key_absent_means_http(server, expected):
    """🔴 **缺键 ⇒ http**，⛔ 绝不"缺键 ⇒ stdio"。

    反过来的默认值会让一次平台升级 = 静默开始起子进程（存量配置里没有这个键），
    而那正是本批最不能出的错。
    """
    assert loader_mod._transport_of(server) == expected


# ═══════════════════════════════════════════════════════════
# 2. 两条路互斥（stdio 绝不构造 httpx client）
# ═══════════════════════════════════════════════════════════

async def test_stdio_never_builds_an_http_client(monkeypatch):
    """stdio 分支**绝不**碰 `build_client` / `streamable_http_client`。

    变异：把 `_transport` 的 stdio 分支删掉（落回 http）⇒ 假 `build_client` 抛 ⇒ 红。
    """
    _on(monkeypatch)
    seen = _install_stdio(monkeypatch)

    async with loader_mod._transport(_stdio_server(), errlog=1234) as (read, write):
        assert (read, write) == (None, None)

    assert len(seen) == 1, "假 stdio_client 没被调到（走的不是 stdio 分支？）"
    assert seen[0]["params"].command == "python3"
    # errlog 原样透传（生产是 DEVNULL，管理面是 sys.stderr）
    assert seen[0]["errlog"] == 1234


async def test_http_entry_still_goes_through_the_http_client(monkeypatch):
    """反向（成对）：http 条目**不碰** stdio_client。

    ⚠️ 这条是上面那条的对照组 —— 只钉"stdio 走 stdio"的话，一个"所有条目都走 stdio"
    的实现也会全绿。
    """
    import mcp.client.stdio as _stdio_mod

    def _boom(*a, **kw):
        raise AssertionError("http 条目走了 stdio 分支")

    monkeypatch.setattr(_stdio_mod, "stdio_client", _boom)
    monkeypatch.setattr(loader_mod, "build_client", lambda s: _cm("client"))

    import mcp.client.streamable_http as _http_mod

    monkeypatch.setattr(_http_mod, "streamable_http_client",
                        lambda url, http_client=None: _cm(("R", "W")))

    server = {"id": "h", "transport": "http", "url": "https://example.com/mcp"}
    async with loader_mod._transport(server) as (read, write):
        assert (read, write) == ("R", "W")


# ═══════════════════════════════════════════════════════════
# 3. 环境变量裁剪（本批最重要的一条控制）
# ═══════════════════════════════════════════════════════════

def test_stdio_params_never_inherit_os_environ(monkeypatch):
    """🔴 子进程的环境 = 平台默认 ∪ 管理员声明的，**`os.environ` 一个字都不进**。

    平台自己的 `.env` 里有 `DATABASE_URL` / `JWT_SECRET` / `OPENAI_API_KEY` /
    `SMTP_PASSWORD`，而本仓今天所有**其它**运行期子进程都是继承整份 `os.environ` 的
    ⇒ 这一条不加，接一个社区 MCP server 就等于把这些凭据交给它。

    变异：把 `os.environ` 合并进 `_stdio_params` 的 env（"顺手补个 PATH"）⇒ 红
    （SDK 自己会给 PATH，见那个函数的注释）。
    """
    _on(monkeypatch)
    monkeypatch.setenv("MCP_EXT_TEST_SECRET", "s3cr3t")

    p = loader_mod._stdio_params(_stdio_server(command="/usr/bin/python3"))
    assert "MCP_EXT_TEST_SECRET" not in p.env
    assert "PATH" not in p.env, "PATH 由 SDK 的 get_default_environment() 提供，我们不该自己塞"
    assert set(p.env) == {"HOME"}, f"多出来的键：{sorted(set(p.env) - {'HOME'})}"


def test_stdio_params_injects_a_writable_home(monkeypatch):
    """🔴 `HOME` 必须由我们注入且**可写**。

    镜像里 `useradd octoever` 没有 `-m` ⇒ `USER octoever` 之后 HOME 指向不可写路径，
    `npx`/`uvx` 建不了缓存，报错长得**像网络故障**（管理员会去查镜像源）。
    """
    _on(monkeypatch)
    home = loader_mod._stdio_params(_stdio_server()).env["HOME"]
    assert os.path.isdir(home), f"HOME 目录没被建出来：{home}"
    assert home.endswith("octoever-mcp-home")


def test_stdio_params_platform_defaults_then_admin_overrides(monkeypatch):
    """平台默认（`MCP_EXT_STDIO_ENV`）先铺、管理员声明的**后合并** ⇒ 管理员赢。

    顺序反了的话"运维钉的镜像源"会**静默压掉**管理员在界面上填的那个
    （界面照旧显示他填的值）。
    """
    _on(monkeypatch, env={"NPM_CONFIG_REGISTRY": "https://platform-mirror"})
    srv = _stdio_server(env={"NPM_CONFIG_REGISTRY": "https://admin-choice",
                             "MY_TOKEN": "t0k"})
    p = loader_mod._stdio_params(srv)
    assert p.env["NPM_CONFIG_REGISTRY"] == "https://admin-choice"
    assert p.env["MY_TOKEN"] == "t0k"


def test_stdio_params_platform_can_pin_home(monkeypatch):
    """`MCP_EXT_STDIO_ENV` 给了 HOME 就听它的（运维要在卷上钉缓存目录时用）。"""
    _on(monkeypatch, env={"HOME": "/tmp/octoever-pinned-home"})
    p = loader_mod._stdio_params(_stdio_server())
    assert p.env["HOME"] == "/tmp/octoever-pinned-home"


@pytest.mark.parametrize("cwd,expected", [("", None), ("  ", None), ("/tmp/x", "/tmp/x")])
def test_stdio_params_cwd_empty_means_inherit(monkeypatch, cwd, expected):
    """空 `cwd` ⇒ `None`（继承平台进程的 cwd），⛔ 不是空串。

    空串会在 `open_process` 那一侧变成 `chdir("")` 而失败，报错是 `FileNotFoundError`。
    """
    _on(monkeypatch)
    assert loader_mod._stdio_params(_stdio_server(cwd=cwd)).cwd == expected


# ═══════════════════════════════════════════════════════════
# 4. 闸门：跳过的是**调用**，不是放宽**闸门**
# ═══════════════════════════════════════════════════════════

def test_url_gate_skips_stdio_without_ever_calling_check_url(monkeypatch):
    """stdio 条目**从不调用** `guard.check_url`。

    为什么必须跳过：`check_url` 回答的是「**我们**能不能拨这个地址」，而 stdio 条目的
    `url` 恒为空串 ⇒ 它会返回"地址为空"，于是**每一次 stdio 调用都被拦**，
    而且是"安全策略拒绝"这种吓人的说法。

    变异：把 `_url_gate` 改成无条件转调 `check_url` ⇒ 假 `check_url` 抛 ⇒ 红。
    """
    def _boom(*a, **kw):
        raise AssertionError("stdio 条目调用了 guard.check_url")

    monkeypatch.setattr(guard, "check_url", _boom)
    assert loader_mod._url_gate(_stdio_server(), []) is None


def test_url_gate_still_gates_http(monkeypatch):
    """反向：http 条目照旧过闸（含内网白名单这条主路径）。"""
    http = {"id": "h", "transport": "http", "url": "http://10.0.0.5/mcp"}
    assert loader_mod._url_gate(http, []), "内网地址被放行了"
    assert loader_mod._url_gate(http, ["10.0.0.5"]) is None
    # 非 http(s) 的 scheme 照旧拒 —— 支持新传输**没有**放宽 URL 校验
    assert loader_mod._url_gate({"transport": "http", "url": "ftp://x/y"}, [])


def test_scheme_allowlists_are_untouched():
    """🔴 两个常量**都没有**出现 stdio / file / ftp 之类的字样。

    它们改一个就同时改掉了 URL 校验与 SSRF 闸门的语义（`guard._ALLOWED_SCHEMES`
    是运行时那道、`config_store._URL_SCHEMES` 是配置面那道）。
    变异：任一常量里加进 "stdio" ⇒ 红。
    """
    assert "stdio" not in guard._ALLOWED_SCHEMES
    assert "stdio" not in cs._URL_SCHEMES
    assert set(cs._URL_SCHEMES) == {"http://", "https://"}


# ═══════════════════════════════════════════════════════════
# 5. 体积闸门（stdio 没有 `_CappedTransport`）
# ═══════════════════════════════════════════════════════════

def test_cap_allows_result_under_the_cap(monkeypatch):
    monkeypatch.setattr(settings, "mcp_ext_output_max_bytes", 4096)
    loader_mod._cap_stdio_result(_CallResult("短文本"))       # 不抛


def test_cap_raises_over_the_cap(monkeypatch):
    monkeypatch.setattr(settings, "mcp_ext_output_max_bytes", 1024)
    big = "x" * 5000
    with pytest.raises(errors.ResponseTooLarge):
        loader_mod._cap_stdio_result(_CallResult(big))


def test_cap_counts_structured_content_too(monkeypatch):
    """`structured_content` 也算 —— 与 `_format_result` 取**同一批字段**。

    只算 text 块的话会出现"算进上限的东西不给模型、给模型的东西不算进上限"。
    """
    monkeypatch.setattr(settings, "mcp_ext_output_max_bytes", 1024)
    with pytest.raises(errors.ResponseTooLarge):
        loader_mod._cap_stdio_result(_CallResult("短", structured={"k": "y" * 5000}))


def test_cap_counts_utf8_bytes_not_characters(monkeypatch):
    """按 **UTF-8 字节**算（中文一个字 3 字节）—— 按字符算会漏掉 3 倍。"""
    monkeypatch.setattr(settings, "mcp_ext_output_max_bytes", 1024)
    with pytest.raises(errors.ResponseTooLarge):
        loader_mod._cap_stdio_result(_CallResult("中" * 500))


def test_response_too_large_is_not_transient():
    """🔴 确定性失败**不跳闸**（与 HTTP 那条 cap 口径一致）。

    记进去的话"对方返回太大"会伪装成"服务挂了"，把管理员引向第三方的日志。
    """
    assert errors.is_transient(errors.ResponseTooLarge(10)) is False


# ═══════════════════════════════════════════════════════════
# 6. `_handler`：正路 / 记账 / 第三把名额
# ═══════════════════════════════════════════════════════════

def _tenant_ok():
    return True


async def test_handler_stdio_happy_path(monkeypatch):
    """stdio 的一次成功调用：返回文本、熔断**没有**被记失败。"""
    _on(monkeypatch)
    _install_stdio(monkeypatch)
    _install_session(monkeypatch, lambda: _FakeSession())
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_global", 0)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_per_tenant", 0)

    h = loader_mod._make_handler(_stdio_server(), "echo_env", [], "t1")
    out = await h({"name": "X"}, None)
    assert out == "远端返回的一句话"
    assert breaker.snapshot()["breaker_fails"] == {}


async def test_handler_stdio_large_result_is_human_text_and_no_breaker_failure(monkeypatch):
    """体积超限 ⇒ 模型读到**人话**，且**不记熔断**。

    `ResponseTooLarge` 是确定性失败（`is_transient` 为假在 §5 钉过）——
    这里钉的是它在 `_handler` 里的**效果**：文案来自 `describe_exception`（不是裸异常），
    熔断计数**一动不动**。
    """
    _on(monkeypatch)
    _install_stdio(monkeypatch)
    _install_session(monkeypatch,
                     lambda: _FakeSession(result=_CallResult("x" * 5000)))
    monkeypatch.setattr(settings, "mcp_ext_output_max_bytes", 1024)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_global", 0)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_per_tenant", 0)

    h = loader_mod._make_handler(_stdio_server(), "echo_env", [], "t1")
    with pytest.raises(RuntimeError) as ei:
        await h({}, None)
    msg = str(ei.value)
    assert "ResponseTooLarge" not in msg, f"模型读到了裸异常名：{msg}"
    assert "上限" in msg or "过大" in msg, f"文案没有说人话：{msg}"
    assert breaker.snapshot()["breaker_fails"] == {}


async def test_handler_stdio_takes_the_third_slot(monkeypatch):
    """stdio 调用期间**第三把信号量是满的**（本机子进程数上限真的被占了）。

    为什么单为 stdio 加一把：32 个并发 node ≈ 3GB，而 compose 给容器 1.5G
    ⇒ 不是"变慢"，是**整个应用被 OOM 杀掉**（连其它模块一起）。

    变异：`_handler` 里 `bulkhead.acquire(tenant_id, stdio=stdio)` 的 `stdio=` 去掉
    ⇒ 这把没人占 ⇒ 红。
    """
    _on(monkeypatch, concurrency=1)
    _install_stdio(monkeypatch)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_global", 0)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_per_tenant", 0)

    state = {}

    def _probe():
        sem = bulkhead._sem(bulkhead._STDIO, 1)
        state["locked"] = sem.locked()

    _install_session(monkeypatch, lambda: _FakeSession(probe=_probe))

    h = loader_mod._make_handler(_stdio_server(), "echo_env", [], "t1")
    await h({}, None)
    assert state.get("locked") is True, "stdio 那第三把名额在调用期间没有被占住"


async def test_http_handler_does_not_take_the_third_slot(monkeypatch):
    """反向：http 调用**不占**第三把（否则 http 会被本机进程数上限误伤）。"""
    _install_stdio(monkeypatch)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_global", 0)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_per_tenant", 0)
    monkeypatch.setattr(settings, "mcp_ext_stdio_concurrency", 1)
    monkeypatch.setattr(loader_mod, "build_client", lambda s: _cm("client"))

    import mcp.client.streamable_http as _http_mod

    monkeypatch.setattr(_http_mod, "streamable_http_client",
                        lambda url, http_client=None: _cm((None, None)))

    state = {}

    def _probe():
        sem = bulkhead._sem(bulkhead._STDIO, 1)
        state["locked"] = sem.locked()

    _install_session(monkeypatch, lambda: _FakeSession(probe=_probe))

    srv = {"id": "h", "transport": "http", "url": "https://example.com/mcp",
           "headers": {}, "tools": {}, "skills": [], "crypt_failed": False}
    h = loader_mod._make_handler(srv, "remote", [], "t1")
    await h({}, None)
    assert state.get("locked") is False


def test_stdio_concurrency_sheds_with_its_own_scope(monkeypatch):
    """第三把满了 ⇒ `BulkheadFull` 且 `scope == "stdio"`（文案里**不含"超时"**）。

    它与空间/全局两把**各自独立**：这条路被拒时另外两把可能还空着。
    """
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_global", 0)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_per_tenant", 0)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_wait_timeout", 0.0)
    monkeypatch.setattr(settings, "mcp_ext_stdio_concurrency", 1)

    async def main():
        first = await bulkhead.acquire("t1", stdio=True)
        with pytest.raises(bulkhead.BulkheadFull) as ei:
            await bulkhead.acquire("t2", stdio=True)
        assert ei.value.scope == "stdio"
        assert "并发已满" in str(ei.value)
        assert "超时" not in str(ei.value)
        bulkhead.release(first)

        # 还回去之后同一个键就能再拿 —— 说明它真的只是一把信号量，不是闩锁
        again = await bulkhead.acquire("t3", stdio=True)
        bulkhead.release(again)

    asyncio.run(main())


async def test_discover_once_uses_stdio_transport(monkeypatch):
    """发现路径（PUT 之后的预热）走的是同一条接缝。"""
    _on(monkeypatch)
    seen = _install_stdio(monkeypatch)

    class _Tool:
        name = "echo_env"
        description = "回声"
        # RUF012 只盯**类属性上的可变字面量**；这是 SDK 那个 dataclass 的形状，
        # 改实例属性反而离真东西更远 ⇒ 就地抑制。
        input_schema = {"type": "object", "properties": {"name": {"type": "string"}}}  # noqa: RUF012

    class _ListResult:
        tools = [_Tool()]  # noqa: RUF012 —— 同上，照 SDK 的 `ListToolsResult` 形状写
        next_cursor = None
        ttl_ms = 1000

    _install_session(monkeypatch, lambda: _FakeSession(list_result=_ListResult()))

    tools, ttl = await loader_mod._discover_once(_stdio_server())
    assert [t["name"] for t in tools] == ["echo_env"]
    assert ttl == 1.0
    assert len(seen) == 1


# ── 包缓存自愈（2026-10-29）────────────────────────────────────────────
# 现网三次 `server=… 发现失败: Connection closed`，两次真因是 `<stdio HOME>/.cache/uv`
# 里留下「uv 认为有效、其实缺文件」的 archive（2026-10-25 cryptography、2026-10-29 urllib3）。
# 下面四条钉住：**只认签名** / **只清那一个目录** / **只重试一次** / **不误伤**命令写错那类。
# 最后一条是反向对照组 —— 少了它，一个"任何失败都清缓存"的实现也会全绿，
# 而那种实现在命令写错时会让管理员白等一次几百 MB 的全量重建。

_UV_BROKEN = (
    "error: Failed to install: urllib3-2.8.0-py3-none-any.whl (urllib3==2.8.0)\n"
    "  cause: failed to open file `/tmp/octoever-mcp-home/.cache/uv/archive-v0/x/"
    "urllib3-2.8.0.dist-info/WHEEL`: No such file or directory (os error 2)\n"
)


class _OneToolList:
    """照 SDK 的 `ListToolsResult` 形状写（同上面 `test_discover_once_uses_stdio_transport`）。"""

    class _Tool:
        name = "echo_env"
        description = "回声"
        input_schema = {"type": "object", "properties": {}}  # noqa: RUF012

    tools = [_Tool()]  # noqa: RUF012
    next_cursor = None
    ttl_ms = 1000


def _home_with_broken_cache(tmp_path):
    home = tmp_path / "mcp-home"
    (home / ".cache" / "uv" / "archive-v0").mkdir(parents=True)
    (home / "keep.txt").write_text("x", encoding="utf-8")
    return home


def test_uv_cache_corruption_signature():
    """判据必须**窄**：uv 的两句原文 + 缓存路径，缺一不可。"""
    assert loader_mod._stdio_cache_corruption(_UV_BROKEN) is True
    assert loader_mod._stdio_cache_corruption(
        "error: failed to open file `/h/.cache/uv/archive-v0/y/WHEEL`") is True
    # 反向：同样"一字未回"，但 stderr 没点名包缓存 ⇒ 不是缓存坏（别去清）
    for text in ("", "Connection closed",
                 "ModuleNotFoundError: No module named 'mcp'",
                 "failed to install",                       # 只提安装、没有缓存路径
                 "npm ERR! code ENOTFOUND registry.npmjs.org"):
        assert loader_mod._stdio_cache_corruption(text) is False, text


def test_heal_only_deletes_the_uv_cache_dir(tmp_path):
    """⛔ 只许删 `<HOME>/.cache/uv`：删多了就是"清缓存"变成"删用户的 HOME"。"""
    home = _home_with_broken_cache(tmp_path)
    srv = _stdio_server(env={"HOME": str(home)})
    cleared = asyncio.run(loader_mod._heal_stdio_uv_cache(srv))
    assert cleared == str(home / ".cache" / "uv")
    assert not (home / ".cache" / "uv").exists()
    assert (home / "keep.txt").exists()
    assert loader_mod._stdio_heal_stamp(srv) > 0


def test_heal_is_rate_limited_per_cache_dir(tmp_path):
    """清完又坏（反复装不上）时**停下并叫人**，⛔ 不进入"发现一次、重建一次"的抖动。"""
    home = _home_with_broken_cache(tmp_path)
    srv = _stdio_server(env={"HOME": str(home)})
    assert asyncio.run(loader_mod._heal_stdio_uv_cache(srv))
    (home / ".cache" / "uv" / "archive-v0").mkdir(parents=True)   # 又坏了一次
    assert asyncio.run(loader_mod._heal_stdio_uv_cache(srv)) == ""
    assert (home / ".cache" / "uv").exists(), "冷却期内不许再清"


def test_heal_lock_file_survives_the_cleanup(tmp_path):
    """🔴 锁文件必须在**被删目录之外**：放 `.cache/uv` 里就是"锁随目标一起消失"，
    第二个副本会立刻认为没人清理（`flock` 建在已被删掉的文件上）。"""
    home = _home_with_broken_cache(tmp_path)
    srv = _stdio_server(env={"HOME": str(home)})
    lock = home / ".cache" / "uv.heal.lock"
    assert not str(lock).startswith(str(home / ".cache" / "uv") + "/")
    assert asyncio.run(loader_mod._heal_stdio_uv_cache(srv))
    assert lock.exists(), "清完之后锁文件还在（它是跨进程冷却的唯一载体）"
    assert (home / "keep.txt").exists()


def test_heal_skips_when_another_process_holds_the_lock(tmp_path):
    """多副本共用 HOME：另一个进程正在清 ⇒ 这边**跳过**（再清一遍会把它的重建也删掉）。"""
    home = _home_with_broken_cache(tmp_path)
    srv = _stdio_server(env={"HOME": str(home)})
    lock_path = home / ".cache" / "uv.heal.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+") as fh:
        fcntl = pytest.importorskip("fcntl")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        # ⚠️ 把共享戳拨到"很久以前"：否则**跨进程冷却那条**会替锁挡下这次清理
        # （两条红线各自独立，别让后一条把前一条焊成绿）。
        old = time.time() - 10_000
        os.utime(lock_path, (old, old))
        try:
            assert asyncio.run(loader_mod._heal_stdio_uv_cache(srv)) == ""
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    assert (home / ".cache" / "uv").exists(), "别人在清的时候本地不许动手"


def test_heal_respects_another_process_recent_cleanup(tmp_path):
    """跨进程冷却：进程内那张表只记得住**自己**清过什么。"""
    home = _home_with_broken_cache(tmp_path)
    srv = _stdio_server(env={"HOME": str(home)})
    lock_path = home / ".cache" / "uv.heal.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("", encoding="utf-8")
    # 假装是"另一个副本 10 秒前刚清过"（进程内表是空的 —— 它确实没在这台进程里清过）
    loader_mod._STDIO_HEAL_LAST.clear()
    assert asyncio.run(loader_mod._heal_stdio_uv_cache(srv)) == ""
    assert (home / ".cache" / "uv").exists()


def test_heal_refreshes_the_shared_stamp(tmp_path):
    """清完要把锁文件的 mtime 顶到"现在"——否则别的副本读不到"刚清过"。"""
    home = _home_with_broken_cache(tmp_path)
    srv = _stdio_server(env={"HOME": str(home)})
    lock_path = home / ".cache" / "uv.heal.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text("", encoding="utf-8")
    old = time.time() - 10_000
    os.utime(lock_path, (old, old))
    assert asyncio.run(loader_mod._heal_stdio_uv_cache(srv))
    assert time.time() - os.path.getmtime(lock_path) < 60


def test_heal_still_works_without_fcntl(tmp_path, monkeypatch):
    """`fcntl` 不可用（Windows）⇒ 退回进程内互斥，⛔ 别因此放弃自愈。"""
    home = _home_with_broken_cache(tmp_path)
    srv = _stdio_server(env={"HOME": str(home)})
    monkeypatch.setattr(loader_mod, "_fcntl", None)
    assert asyncio.run(loader_mod._heal_stdio_uv_cache(srv)) == str(home / ".cache" / "uv")


def _install_stdio_writing(monkeypatch, text, calls):
    """假 `stdio_client`：第一次往 errlog 写 `text` 再抛 `CONNECTION_CLOSED`，之后正常。"""
    import mcp.client.stdio as _stdio_mod

    @asynccontextmanager
    async def _fake(params, errlog=None):
        calls.append(params)
        if len(calls) == 1:
            if text:
                errlog.write(text.encode("utf-8"))
                errlog.flush()
            raise _connection_closed()
        yield (None, None)

    monkeypatch.setattr(_stdio_mod, "stdio_client", _fake)
    _no_http(monkeypatch)


async def test_discover_heals_broken_cache_and_retries_once(monkeypatch, tmp_path):
    """缓存损坏 ⇒ 清掉 + **重试一次** + 这一次发现成功。"""
    _on(monkeypatch)
    home = _home_with_broken_cache(tmp_path)
    calls: list = []
    _install_stdio_writing(monkeypatch, _UV_BROKEN, calls)
    _install_session(monkeypatch, lambda: _FakeSession(list_result=_OneToolList()))

    tools, ttl = await loader_mod._discover_once(_stdio_server(env={"HOME": str(home)}))
    assert [t["name"] for t in tools] == ["echo_env"]
    assert ttl == 1.0
    assert len(calls) == 2, f"应当只重试一次（实际起了 {len(calls)} 次子进程）"
    assert not (home / ".cache" / "uv").exists(), "坏缓存没被清掉"


async def test_discover_does_not_heal_when_stderr_blames_something_else(monkeypatch, tmp_path):
    """反向：stderr 没点名包缓存 ⇒ ⛔ 一次都不重试、缓存原封不动。

    这一条是"只认签名"的对照组：没有它，把 `_stdio_cache_corruption` 改成
    `return True` 的实现也会全绿，而它会对着"命令写错"反复清几百 MB。
    """
    from mcp import MCPError

    _on(monkeypatch)
    home = _home_with_broken_cache(tmp_path)
    calls: list = []
    _install_stdio_writing(monkeypatch, "ModuleNotFoundError: No module named 'yfinance_mcp'", calls)
    _install_session(monkeypatch, lambda: _FakeSession(list_result=_OneToolList()))

    with pytest.raises(MCPError):   # 假 transport 在 `__aenter__` 里抛，原样冒上来
        await loader_mod._discover_once(_stdio_server(env={"HOME": str(home)}))
    assert len(calls) == 1
    assert (home / ".cache" / "uv").exists(), "签名不匹配却动了缓存"


# ═══════════════════════════════════════════════════════════
# 7. 配置层：schema / 校验 / 丢条目 / 加密 / 脱敏
# ═══════════════════════════════════════════════════════════

def _cfg(servers):
    return {"enabled": True, "internal_host_allowlist": [], "servers": servers}


def _entry(**kw):
    base = {"id": "demo", "transport": "stdio", "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-everything"], "cwd": ""}
    base.update(kw)
    return base


def test_stdio_round_trip_persists_transport_and_encrypts_env(monkeypatch):
    """stdio 条目落库：有 `transport`、**没有** `url`/`headers`、`env` 是密文。"""
    _on(monkeypatch)
    from octoever.utils.settings_store import get_override

    cs.save_config(_cfg([_entry(env={"API_KEY": "sk-live-123"})]))
    raw = get_override(cs.KEY)
    assert "sk-live-123" not in raw, "环境变量的明文落库了"
    assert "oc1:" in raw
    item = json.loads(raw)["servers"][0]
    assert item["transport"] == "stdio"
    assert "url" not in item and "headers" not in item, "两条传输的字段集必须互斥"
    assert item["command"] == "npx" and item["args"][0] == "-y"

    srv = cs.get_server("demo")
    assert srv["transport"] == "stdio"
    assert srv["env"] == {"API_KEY": "sk-live-123"}
    assert srv["headers"] == {} and srv["url"] == ""
    assert srv["crypt_failed"] is False


def test_stdio_env_crypt_failure_is_fail_closed(monkeypatch):
    """🔴 环境变量解不开 ⇒ `crypt_failed=True`（由装配侧**整台不挂**）。

    ⛔ 不能"当空值继续"：那会用一份**缺了凭据**的环境去起子进程 ——
    对方要么拒绝（还好），要么以匿名身份做事（更糟），而两种都看不出来原因。
    """
    _on(monkeypatch)
    from octoever.utils.settings_store import set_override

    set_override(cs.KEY, json.dumps(_cfg([_entry(env={"API_KEY": "oc1:not-real"})])))
    assert cs.get_server("demo")["crypt_failed"] is True


@pytest.mark.parametrize("bad", [
    {"transport": "sse"},                       # 不认识的传输
    {"transport": ""},
    {"command": ""},                            # 没命令
    {"command": "   "},
    {"command": None},
])
def test_load_config_drops_unusable_stdio_entries(monkeypatch, bad):
    """🔴 **读**的时候就把整条丢掉（`load_config` 从不重跑 `validate`）。

    手工改过的库、被旧版本回写的配置、总闸关掉之后又打开的那一刻 —— 这些值都只能
    在读侧判。⛔ 绝不能"当成 http 试试"（那会得到一个 `url` 为空的 http 条目，
    装配期去拨一个空地址）。

    变异：`_norm_server` 里把这几条 `return None` 改成 `transport = "http"` ⇒ 红。
    """
    _on(monkeypatch)
    from octoever.utils.settings_store import set_override

    set_override(cs.KEY, json.dumps(_cfg([_entry(**bad)])))
    assert cs.load_config()["servers"] == []


def test_kill_switch_off_drops_stdio_entries(monkeypatch):
    """总闸关掉 ⇒ 库里的 stdio 条目**读不出来**（`status()` 的 `stdio_enabled` 是解释）。"""
    _on(monkeypatch, enabled=False)
    from octoever.utils.settings_store import set_override

    entry = {"id": "demo", "transport": "stdio", "command": "npx", "args": [], "cwd": ""}
    set_override(cs.KEY, json.dumps(_cfg([entry])))
    assert cs.load_config()["servers"] == []

    with pytest.raises(cs.ConfigError) as ei:
        cs.validate(_cfg([entry]))
    assert "STDIO" in str(ei.value) or "stdio" in str(ei.value).lower()


def test_legacy_payload_without_transport_still_loads(monkeypatch):
    """存量配置（**没有** `transport` 键）照旧读到，且被补成 http。"""
    _on(monkeypatch)
    from octoever.utils.settings_store import set_override

    set_override(cs.KEY, json.dumps(_cfg([{
        "id": "legal", "url": "https://mcp.example.com/mcp",
        "headers": {}, "tools": {}, "enabled": True}])))
    srv = cs.get_server("legal")
    assert srv["transport"] == "http" and srv["url"] == "https://mcp.example.com/mcp"
    assert srv["command"] == "" and srv["args"] == [] and srv["env"] == {}


@pytest.mark.parametrize("command", [
    "/bin/sh", "curl", "wget", "python3 -c 'import os'", "bash",
    "../../bin/npx", "python3\nrm -rf /", "python3\x00x", "n" + "p" * 300,
])
def test_validate_rejects_commands_outside_the_allowlist(monkeypatch, command):
    """解释器白名单 + 控制字符 + 超长。

    🔴 白名单**不是安全边界**（`npx <任意包>` 与 `python -c '<任意代码>'` 本来就等于
    任意代码执行）—— 它拦的是**手滑**（把 `/bin/sh`、`curl` 填进来）。
    真正的边界是超管独占 + 环境变量裁剪 + 非 root 容器。
    """
    _on(monkeypatch)
    with pytest.raises(cs.ConfigError):
        cs.validate(_cfg([_entry(command=command)]))


def test_validate_accepts_absolute_paths_of_whitelisted_interpreters(monkeypatch):
    """绝对路径放行（运维要在白名单里钉 `/opt/node/bin/npx`）。"""
    _on(monkeypatch, commands="/opt/node/bin/npx,python3")
    cs.validate(_cfg([_entry(command="/opt/node/bin/npx", args=["-y"])]))
    assert cs._stdio_commands()[0] == "/opt/node/bin/npx"


def test_settings_override_replaces_the_whole_allowlist(monkeypatch):
    """`MCP_EXT_STDIO_COMMANDS` 非空 ⇒ **整体替换**（不是追加）。

    ⚠️ 于是被换掉的解释器就**不合法**了 —— 这条用例把那个后果也说清楚：
    这是运维的显式动作，不是"再放行几个"。
    """
    _on(monkeypatch, commands="python3")
    with pytest.raises(cs.ConfigError):
        cs.validate(_cfg([_entry(command="npx")]))
    cs.validate(_cfg([_entry(command="python3")]))


@pytest.mark.parametrize("args", [
    ["a"] * 65,                       # 条数超限
    ["x" * 3000],                     # 单条超长
    ["ok", 123],                      # 非字符串
    ["bad\narg"],                     # 换行
    ["bad\x00arg"],                   # NUL
])
def test_validate_rejects_bad_args(monkeypatch, args):
    _on(monkeypatch)
    with pytest.raises(cs.ConfigError):
        cs.validate(_cfg([_entry(args=args)]))


@pytest.mark.parametrize("env", [
    {"1BAD": "x"},                    # 名字不以字母/下划线开头
    {"A-B": "x"},                     # 名字含连字符
    {"OK": "line1\nline2"},           # 值含换行
    {"OK": "x" * 5000},               # 值超长
    {"OK": 123},                      # 值非字符串
    "not-a-dict",
])
def test_validate_rejects_bad_env(monkeypatch, env):
    _on(monkeypatch)
    with pytest.raises(cs.ConfigError):
        cs.validate(_cfg([_entry(env=env)]))


def test_validate_rejects_stdio_entry_with_url_or_headers(monkeypatch):
    """🔴 反向（两条传输的字段集**互斥**）：stdio 条目填了地址/请求头 ⇒ 400。

    静默丢弃比 400 更糟：填了说明这个人脑子里的模型是 HTTP，那份配置多半还缺别的东西。
    """
    _on(monkeypatch)
    with pytest.raises(cs.ConfigError):
        cs.validate(_cfg([_entry(url="https://x/mcp")]))
    with pytest.raises(cs.ConfigError):
        cs.validate(_cfg([_entry(headers={"X": "y"})]))


def test_validate_rejects_http_entry_with_stdio_fields(monkeypatch):
    """对称的那一半：http 条目填了 command/args/env/cwd ⇒ 400。

    ⚠️ **空值放行**（SPA 会把两套字段都建出来，只是按 transport 决定填哪一套）
    —— 拿"键存在"当判据会把一次正常保存打成 400。
    """
    _on(monkeypatch)
    http = {"id": "h", "url": "https://x/mcp", "transport": "http"}
    cs.validate(_cfg([dict(http)]))                       # 缺键：过
    cs.validate(_cfg([dict(http, command="", args=[], env={}, cwd="")]))   # 空值：过
    for extra in ({"command": "npx"}, {"args": ["-y"]}, {"env": {"A": "b"}},
                  {"cwd": "/tmp"}):
        with pytest.raises(cs.ConfigError):
            cs.validate(_cfg([dict(http, **extra)]))


def test_validate_rejects_unknown_transport(monkeypatch):
    _on(monkeypatch)
    with pytest.raises(cs.ConfigError) as ei:
        cs.validate(_cfg([{"id": "h", "url": "https://x/mcp", "transport": "sse"}]))
    assert "http" in str(ei.value) and "stdio" in str(ei.value)


@pytest.mark.parametrize("incoming,expected", [
    (None, None),                      # 键不存在 ⇒ 整体不动（`None` 是那个语义的值）
    ({}, {}),                          # 空对象 ⇒ 整体清空
    ({"A": ""}, {"A": "old"}),         # 空串 ⇒ 保留原值
    ({"A": cs._MASK}, {"A": "old"}),   # 掩码回传 ⇒ 保留原值
    ({"A": None}, {}),                 # null ⇒ 删掉
    ({"A": "new"}, {"A": "new"}),      # 有值 ⇒ 替换
])
def test_env_merge_keeps_the_four_intents(monkeypatch, incoming, expected):
    """stdio 的 `env` 与 HTTP 的 `headers` **共用** `merge_headers`（逐字复用）。

    分叉成两份实现的话，迟早演化成"一边保留原值、一边把凭据冲成掩码串"。
    """
    _on(monkeypatch)
    assert cs.merge_headers({"A": "old"}, incoming) == expected


def test_config_for_api_masks_env_and_echoes_the_command():
    """`GET` 的口径：`env` 只给**名字 + 掩码**，而 `command` / `args` / `cwd` 必须回显。

    不回显 `args` 的后果与 `skills` 那条同源：SPA 下一次保存发回空数组
    ⇒「管理员只改了个启用开关，启动参数就被清空了」。
    """
    cs.save_config(_cfg([{
        "id": "demo", "transport": "stdio", "command": "npx",
        "args": ["-y", "pkg"], "cwd": "/tmp", "enabled": True,
        "env": {"API_KEY": "sk-live"}, "tools": {},
    }]))
    view = cs.config_for_api()["servers"][0]
    assert view["transport"] == "stdio"
    assert view["command"] == "npx" and view["args"] == ["-y", "pkg"] and view["cwd"] == "/tmp"
    assert view["env"] == {"API_KEY": cs._MASK}
    assert view["credentials_set"] is True
    assert "sk-live" not in json.dumps(view)
    # `url` 那一格恒空（前端据此知道该渲染哪一套输入框）
    assert view["url"] == "" and view["headers"] == {}


def test_config_for_api_http_entry_reports_no_credentials_when_none():
    """反向：http 条目（没配过凭据）⇒ `credentials_set is False`、`env` 为空表。"""
    cs.save_config(_cfg([{"id": "h", "url": "https://x/mcp", "headers": {},
                          "tools": {}, "enabled": True}]))
    view = cs.config_for_api()["servers"][0]
    assert view["transport"] == "http"
    assert view["credentials_set"] is False
    assert view["env"] == {} and view["headers"] == {}


def test_get_put_round_trip_keeps_stdio_credentials(monkeypatch):
    """GET → PUT 回环不能把 env 冲掉（掩码串按"保留原值"处理）。

    🔴 这是"界面上什么都没改、保存一下凭据就没了"的那条路。
    """
    _on(monkeypatch)
    cs.save_config(_cfg([_entry(env={"API_KEY": "sk-live"})]))
    view = cs.config_for_api()["servers"][0]
    cs.save_config(_cfg([{**view, "args": list(view["args"])}]))
    assert cs.get_server("demo")["env"] == {"API_KEY": "sk-live"}


# ═══════════════════════════════════════════════════════════
# 6. 出厂可运行性：客户照文档 `cp .env.example .env` 之后必须**能起来**
#    （2026-09-30 用户：「我希望 docker 直接起来，不需要客户另外安装」）
# ═══════════════════════════════════════════════════════════

def test_stdio_env_empty_string_means_unset_not_a_crash():
    """`MCP_EXT_STDIO_ENV=`（留空）必须被当成"没配"，⛔ 不能让它去走 JSON 解析。

    🔴 这不是洁癖：本字段是 **dict**，pydantic-settings 会把空串当成"待解析的 JSON"
    ⇒ 抛 `SettingsError` ⇒ **整个平台拒绝启动**（⛔ 不是"这一项作废、其余照常"）。
    而 `.env.example` 在 2026-09-30 之前逐字发的是 `MCP_EXT_STDIO_ENV=` 空行，客户流程
    第一步就是 `cp .env.example .env` ⇒ 照文档装完**起不来**，报的还是一句 setting 名字。
    ⚠️ 别拿 `TENANTS=`（同样发空行、同样留空没事）类推：那个字段声明成 `str`，空串天然
    合法 —— "留空没事"这条经验**不能**跨字段套用，判的是字段类型。

    变异：删掉 `config.Settings._stdio_env_empty_means_unset` 那只 `field_validator`
    ⇒ 本用例第一行就抛 SettingsError 变红。
    """
    from octoever.config import Settings

    assert Settings(_env_file=None, mcp_ext_stdio_env="").mcp_ext_stdio_env == {}
    # 纯空白串同理（有人会写成 `MCP_EXT_STDIO_ENV=   `）
    assert Settings(_env_file=None, mcp_ext_stdio_env="  ").mcp_ext_stdio_env == {}
    # 正对照：真值不许被这只校验器吃掉 —— 否则"留空不炸"就变成"配了也不生效"
    assert Settings(_env_file=None,
                    mcp_ext_stdio_env={"HOME": "/x"}).mcp_ext_stdio_env == {"HOME": "/x"}


def test_env_example_is_loadable_as_the_real_env(monkeypatch):
    """出厂模板 `.env.example` 必须**能直接当 `.env` 用**（文档第一步就是 `cp` 它）。

    读的是**模板文件本身**并整个过一遍 Settings 的解析 ⇒ 任何一项被写成该字段解析不了的
    值都在这里红，而不是等客户装完起不来。本用例正是这么抓到 `MCP_EXT_STDIO_ENV=` 空行的
    ——它只在那一个字段上炸，肉眼扫一遍模板绝对看不出来。
    ⛔ 别把它改成"只扫 `MCP_EXT_` 开头的行"：漏掉的正是别的字段上的同类坑。

    变异：把模板里那一项的值改坏（`MCP_EXT_STDIO_ENV={"HOME"` → `MCP_EXT_STDIO_ENV=`）
    ⇒ SettingsError ⇒ 红。
    """
    from pathlib import Path

    from octoever.config import Settings

    # ⚠️ 本机 shell 若导出过它，会盖掉模板值（本用例唯一的环境依赖）⇒ 先清掉
    monkeypatch.delenv("MCP_EXT_STDIO_ENV", raising=False)
    root = Path(__file__).resolve().parents[1]
    s = Settings(_env_file=str(root / ".env.example"))
    # 出厂值必须**在**：钉镜像源 + 持久 HOME 就靠它（空了 = "客户自己想办法"）
    assert s.mcp_ext_stdio_env.get("HOME") == "/app/data/mcp-home"
    assert "NPM_CONFIG_REGISTRY" in s.mcp_ext_stdio_env


def test_stdio_env_default_carries_download_mirrors(monkeypatch):
    """🔴 两条**下载源镜像**必须是 `mcp_ext_stdio_env` 的**代码默认值**（2026-10-07 抬上来）。

    为什么值得做成判据、而不是只留在 `.env.example` 里：模板只保护**新**部署
    （`cp .env.example .env`），而**升级**部署手里是**旧 `.env`** —— 少这一项 ⇒ 子进程退回
    `registry.npmjs.org` ⇒ `npx` 卡在 TCP 连接上、`initialize` 握手 60s 后超时，而报错长得
    **像第三方服务挂了**。2026-10-07 现网原样踩到过：
    `server=yfinance_mcp 发现失败: Request 'initialize' timed out`（排查绕了很远）。

    同时钉住**反面**：`HOME` ⛔ 不许进这个默认值。`/app/data/mcp-home` 是 Docker 专属路径，
    非 Docker 跑（`run.sh`）时它建不出来 ⇒ 同样是"报错像网络故障"，而且是从"配置得挺对"
    变成**悄悄坏掉**（见 `_stdio_params` 那段注释）。要持久缓存由 `.env` 显式给。

    变异：S9 —— 把 `mcp_ext_stdio_env` 的默认值改回 `{}` ⇒ 本用例红。
    """
    from octoever.config import Settings

    # 本机 shell 若导出过它，会盖掉默认值（与上面那条用例同一条环境依赖）⇒ 先清掉
    monkeypatch.delenv("MCP_EXT_STDIO_ENV", raising=False)
    s = Settings(_env_file=None)
    assert s.mcp_ext_stdio_env.get("NPM_CONFIG_REGISTRY"), (
        "NPM_CONFIG_REGISTRY 不在代码默认值里 ⇒ 拿旧 .env 升级的部署会静默退回官方源")
    assert s.mcp_ext_stdio_env.get("UV_DEFAULT_INDEX")
    assert "HOME" not in s.mcp_ext_stdio_env, (
        "HOME 不许进代码默认值：/app/data/mcp-home 是 Docker 专属路径，"
        "非 Docker 部署会因此静默坏掉")


# 白名单命令 → 「出厂镜像里它从哪来」的**逐字封条**（在 Dockerfile 的**指令行**上找）。
# 🔴 这张表是**显式登记**，⛔ 不是"搜到字面量就算过"：新加一个白名单命令时，要么在
#    Dockerfile 里真装上并在下面指认一行，要么登记进 `_BASE_IMAGE_PROVIDES`（基底自带）
#    —— 两条都是一次人工表态，这正是本用例要的效果。
# ⚠️ `uv` 与 `uvx` 共用同一条：uvx（= uv tool run）由 `uv` 这个包一起装上，没有独立安装行。
_IMAGE_PROVIDES: dict[str, list[str]] = {
    "node": ["COPY --from=node_src /usr/local/bin/node /usr/local/bin/node"],
    "npm": ["ln -sf ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm"],
    "npx": ["ln -sf ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx"],
    "bun": ["COPY --from=bun_src /usr/local/bin/bun /usr/local/bin/bun"],
    "bunx": ["ln -sf /usr/local/bin/bun /usr/local/bin/bunx"],
    "uv": ["\nuv\n"],
    "uvx": ["\nuv\n"],
}
_BASE_IMAGE_PROVIDES = {"python", "python3", "python3.11"}


def test_stdio_whitelist_matches_what_the_image_actually_provides():
    """白名单里的每个命令，出厂镜像里都得**说得出从哪来**（封条见 `_IMAGE_PROVIDES`）。

    🔴 结构性根因就在这条缝里：`_STDIO_COMMANDS` 认 `bun`/`bunx`，而镜像里没有 ⇒
    存得下、调用时才 `FileNotFoundError`，而界面上"没装"与"配错了"长得一模一样
    （2026-09-30 用户报障 `yfinance-mcp` 的原文）。
    ⚠️ 本用例**不证明**镜像里真有那个二进制（那要 `docker build`，构造机上没有）。它证明的是
    「白名单与 Dockerfile **没有各说各话**」：新加一个命令，必须有人回头表态一次。
    封条取的是 Dockerfile 的**指令行**（整行注释已被剥掉）⇒ 把 COPY 那行注释掉**不会假绿**。

    变异：删掉 Dockerfile 里 bun 那两行（COPY + ln）⇒ `bun`/`bunx` 的封条消失 ⇒ 红。
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    raw = (root / "Dockerfile").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in raw.splitlines() if not ln.lstrip().startswith("#")]
    text = "\n" + "\n".join(lines) + "\n"

    # 双向对齐：白名单 ⇄ 封条表（表里留着一个已删的命令 = 没人发现的白条；
    # 白名单里多一个没登记的 = 就是 bun 那年那个坑）
    assert set(_IMAGE_PROVIDES) | _BASE_IMAGE_PROVIDES == set(cs._STDIO_COMMANDS)
    # 基底自带那几个的前提：基底还是 3.11。换了基底 ⇒ `python3.11` 在白名单里就是假话
    assert "FROM python:3.11-slim-bookworm" in text, "基底镜像换了 ⇒ 白名单里的 python3.11 要跟着改"
    for cmd, needles in _IMAGE_PROVIDES.items():
        for needle in needles:
            assert needle in text, f"{cmd} 在镜像里的来源（{needle!r}）已从 Dockerfile 消失"


def test_compose_build_args_are_identical_across_services_sharing_the_image():
    """共用 `octoever:latest` 镜像名的**每一个** service（现为 octoever / reranker / asr）
    ⇒ 同名构建参数**必须逐字相同**。

    不同值时，**后构建的那个把同名镜像覆盖掉**，几个容器跑的是同一份镜像内容 —— 症状是
    "reranker 那边有 node、octoever 这边没有"（或反过来），**没有任何报错**。⛔ 别把这条
    读成"reranker 用不上 bun 所以无所谓"：正因为共用镜像名，它用不上也得跟着传同一个值。

    封条 = "这几行在文件里出现的次数 == 共用该镜像的 service 数"，份数**从 `image:` 行推**。
    🔴 ⛔ **别把份数写死**：2026-10-07 加 `asr` 那批（`bff983d4`）让份数 2 → 3，写死的 `2`
    当场变红；同一批还把变异 S8 的锚点变成"出现两次"（装置**拒绝**该条）⇒ 一条判据废掉 +
    一条变异失效，两个都没人发现（`ci.yml:59` 跑 pytest ⇒ main 的 CI 一直是红的）。
    变异 S8：把某一个 service 的 `BUN_IMAGE` 改成别的值 ⇒ 该行只剩 n-1 份 ⇒ 红。
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "docker-compose.yml").read_text(encoding="utf-8")
    n = text.count("image: octoever:latest")
    assert n >= 2, f"至少应有 octoever / reranker 两个 service 共用该镜像，实际 {n} 个"
    for line in ("NODE_IMAGE: ${NODE_IMAGE:-node:20-bookworm-slim}",
                 "BUN_IMAGE: ${BUN_IMAGE:-oven/bun:1-debian}"):
        assert text.count(line) == n, f"`{line}` 应 {n} 个 service 各一份（逐字相同），实际 {text.count(line)} 份"


# ── 归因方向：`CONNECTION_CLOSED` **不是**「对方回了一个错」────────────────────────
# 2026-10-10 抓到的真实形状：`uvx --with mcp<2 yfinance-mcp` 在本机 Python 3.10 上
# **import pydantic 就炸** ⇒ 子进程当场退出 ⇒ 管道提前关闭 ⇒ SDK 抛
# `MCPError(code=-32000, message="Connection closed")` ⇒ 平台把它渲染成
# 「这属于**该外部服务**的报错」。真凶在本机（解释器太旧），而那句文案会把管理员
# 指向 yfinance 的日志。下面四条钉住：**同一类异常，归因方向随传输不同**，
# 且判据是**错误码**而不是**异常文本**。
#
# 🔴 归因文案之外，`is_transient` **也**按传输分了（同日拍板）：stdio 的 `CONNECTION_CLOSED`
#    **不计入熔断**（那十有八九是管理员改配置就能修的确定性错，而熔断是 per-server、**全平台
#    共享**的 ⇒ 一个空间配错会让所有空间的工具一起停），HTTP 的同名异常**照旧计入**。
#    ⇒ 同一个 `transport` 形参同时喂**文案**与**熔断**两处，判据必须同源：下面的用例把两侧一起钉。


def _connection_closed():
    from mcp import MCPError
    from mcp_types.jsonrpc import CONNECTION_CLOSED

    return MCPError(code=CONNECTION_CLOSED, message="Connection closed")


def test_stdio_connection_closed_points_at_the_local_subprocess():
    """stdio 「一字未回」⇒ 先查**本机那条命令**，⛔ 不许说成"该外部服务的报错"。"""
    text = errors.describe_exception(_connection_closed(), "yfinance_mcp", transport="stdio")
    assert "子进程" in text
    assert "本机" in text
    assert "该外部服务" not in text
    # 🔴 2026-10-25 现网新增的一类死因：**包缓存损坏**也会表现成"一字未回"
    #    （uv 中断过的安装留下「认为有效、其实缺包」的环境 ⇒ import 当场炸）。
    #    ⛔ 别删这句 —— 没有它，管理员会把缓存问题一路查到第三方去。
    assert ".cache/uv" in text, "没提包缓存损坏这条路（现网真踩过）"


def test_http_connection_closed_does_not_blame_the_service_either():
    """非 stdio 同样是「没等到应答」⇒ 同样**不做强归因**；也⛔ 不许照抄 stdio 那句
    （HTTP 这边根本没有子进程这回事）。

    第三格是**缺省值**：调用点不知道自己传输时也必须能翻（向后兼容 `transport=""`）。
    """
    for transport in ("http", ""):
        text = errors.describe_exception(_connection_closed(), "t", transport=transport)
        assert "该外部服务" not in text
        assert "子进程" not in text
        assert "连接" in text


def test_connection_closed_is_keyed_on_the_code_not_the_message():
    """🔴 判**错误码**，⛔ 不判文本 —— 文本是 SDK 的措辞、会随版本漂，码是协议常量。

    两条对照（互为反面）：
      · 码对、文本**被改掉** ⇒ 必须仍走新文案；
      · 文本对、码**是别的** ⇒ 必须仍走旧文案（"返回了协议层错误…该外部服务"）。
    """
    from mcp import MCPError
    from mcp_types.jsonrpc import CONNECTION_CLOSED

    by_code = MCPError(code=CONNECTION_CLOSED, message="SDK 把这句措辞改了")
    assert "子进程" in errors.describe_exception(by_code, "t", transport="stdio")

    by_text = MCPError(code=-32001, message="Connection closed")
    text = errors.describe_exception(by_text, "t", transport="stdio")
    assert "子进程" not in text
    assert "该外部服务" in text


def test_other_protocol_errors_keep_the_older_wording():
    """新分支**不许吃掉整类** `MCPError`：对方真的回了一个错 ⇒ 仍然归因给对方。"""
    from mcp import MCPError

    text = errors.describe_exception(MCPError(code=-32601, message="Method not found"),
                                     "t", transport="stdio")
    assert "该外部服务" in text
    assert "子进程" not in text


# ── 熔断归因：同一异常，**熔断**按传输取相反结论 ────────────────────────────────
# 与上面那一组的区别：上面钉的是**说给模型听的话**，这里钉的是**记不记这次失败**。
# 判据（`is_transient`）与文案（`_describe`）同源同参 —— 分界线都是 stdio vs 非 stdio。


def test_stdio_connection_closed_is_not_counted_toward_the_breaker():
    """stdio 的「子进程没起来」= **确定性**配置错 ⇒ **不计**入熔断；非 stdio 照旧计入。

    🔴 第三格是**缺省值**，它防的是一种静默改语义：`agent/loop.py::_is_transient`
    （喂**重试**）和 `tests/test_mcp_ext_breaker.py` 的整张表都**不传** transport，
    若把缺省值改成 `"stdio"`，那些调用点的行为会被**悄悄**改掉而没有任何用例变红。
    """
    assert errors.is_transient(_connection_closed(), transport="stdio") is False
    assert errors.is_transient(_connection_closed(), transport="http") is True
    assert errors.is_transient(_connection_closed(), transport="") is True


def test_the_stdio_break_on_connection_closed_does_not_swallow_the_rest():
    """⛔ 新分支不许把整类 `MCPError` 一起降级 —— 它只该吃掉 stdio 的 `CONNECTION_CLOSED`：
    版本不兼容照旧不计（本来就该），**别的**协议错误（对方真回了一个错）照旧计入熔断。
    """
    from mcp import MCPError
    from mcp_types.jsonrpc import UNSUPPORTED_PROTOCOL_VERSION

    assert errors.is_transient(
        MCPError(code=UNSUPPORTED_PROTOCOL_VERSION, message="x"), transport="stdio") is False
    assert errors.is_transient(
        MCPError(code=-32601, message="Method not found"), transport="stdio") is True


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 跑法：`.venv/bin/python scripts/mutate.py tests/test_mcp_ext_stdio.py`
# 锚点用的是**跨文件复合**形状（这四条分别落在 loader.py 与 config_store.py）——
# 见 `scripts/mutate.py` 的 `_is_compound`。装置对 `count(old) != 1` 是**拒绝**。
MUTATIONS = [
    ("S1  缺 transport 键 ⇒ stdio（默认值反过来）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '    t = server.get("transport")\n    return t if t in config_store.TRANSPORTS else "http"',
            '    t = server.get("transport")\n    return t if t in config_store.TRANSPORTS else "stdio"')]),
    ], ["tests/test_mcp_ext_stdio.py::test_transport_key_absent_means_http"]),

    ("S2  子进程继承整份 os.environ（凭据直接交出去）", [
        ("src/octoever/mcp_ext/loader.py", [(
            ('    env.update({k: v for k, v in (server.get("env") or {}).items()\n'
            '                if isinstance(k, str) and isinstance(v, str)})'),
            '    env.update({**os.environ, **{k: v for k, v in (server.get("env") or {}).items()}})')]),
    ], ["tests/test_mcp_ext_stdio_integration.py::test_subprocess_env_is_scrubbed"]),

    ("S3  跳过解释器白名单（command 随便填）", [
        ("src/octoever/mcp_ext/config_store.py", [(
            '    if ".." in command or (command not in allowed and base not in allowed):',
            '    if False:')]),
    ], ["tests/test_mcp_ext_stdio.py::test_validate_rejects_commands_outside_the_allowlist"]),

    ("S4  stdio 也被 url 闸门拦（没有地址 ⇒ 每次调用都被拒）", [
        ("src/octoever/mcp_ext/loader.py", [(
            ('    if _transport_of(server) == "stdio":\n        return None\n'
            '    return guard.check_url(server.get("url") or "", allowlist)'),
            '    return guard.check_url(server.get("url") or "", allowlist)')]),
    ], ["tests/test_mcp_ext_stdio.py::test_url_gate_skips_stdio_without_ever_calling_check_url"]),

    # ⚠️ S5~S7 是**出厂可运行性**那三条（`.env.example` / Dockerfile 也在这三条的射程里）——
    #    它们改的不是 `.py` 而是模板与镜像描述，正是"没人测所以漂了很久"的那类文件。
    ("S5  MCP_EXT_STDIO_ENV 留空 ⇒ 走 JSON 解析 ⇒ 整个平台起不来", [
        ("src/octoever/config.py", [(
            ('        if isinstance(v, str) and v.strip() == "":\n            return {}'),
            '        if False:\n            return {}')]),
    ], ["tests/test_mcp_ext_stdio.py::test_stdio_env_empty_string_means_unset_not_a_crash"]),

    ("S6  .env.example 里那一项的值改坏（模板自己不能当 .env 用）", [
        (".env.example", [(
            'MCP_EXT_STDIO_ENV={"HOME":"/app/data/mcp-home"',
            'MCP_EXT_STDIO_ENV=')]),
    ], ["tests/test_mcp_ext_stdio.py::test_env_example_is_loadable_as_the_real_env"]),

    ("S7  镜像里不再提供 bun/bunx（白名单与 Dockerfile 各说各话）", [
        ("Dockerfile", [(
            ('COPY --from=bun_src /usr/local/bin/bun /usr/local/bin/bun\n'
             'RUN ln -sf /usr/local/bin/bun /usr/local/bin/bunx'),
            '')]),
    ], ["tests/test_mcp_ext_stdio.py::test_stdio_whitelist_matches_what_the_image_actually_provides"]),

    # ⚠️ 锚点必须带**上一行的注释**才唯一：那三行 arg 现在在 octoever/reranker/asr 里各有一份，
    #    光用三行做锚 ⇒ `count(old) == 3` ⇒ 装置拒绝（2026-10-07 加 `asr` 时正是这么废掉的）。
    #    这里取 asr 那段（它上面的注释与 reranker 那段不同）。
    ("S8  只给 asr 传了另一个 BUN_IMAGE（同名镜像后构建者覆盖前者）", [
        ("docker-compose.yml", [(
            ("        # 同 octoever/reranker：同名镜像**必须同值**（详见上面那两段注释）\n"
             "        ENABLE_PLAYWRIGHT: ${ENABLE_PLAYWRIGHT:-0}\n"
             "        NODE_IMAGE: ${NODE_IMAGE:-node:20-bookworm-slim}\n"
             "        BUN_IMAGE: ${BUN_IMAGE:-oven/bun:1-debian}"),
            ("        # 同 octoever/reranker：同名镜像**必须同值**（详见上面那两段注释）\n"
             "        ENABLE_PLAYWRIGHT: ${ENABLE_PLAYWRIGHT:-0}\n"
             "        NODE_IMAGE: ${NODE_IMAGE:-node:20-bookworm-slim}\n"
             "        BUN_IMAGE: ${BUN_IMAGE:-oven/bun:1}"),
        )]),
    ], ["tests/test_mcp_ext_stdio.py::test_compose_build_args_are_identical_across_services_sharing_the_image"]),

    # ⚠️ S9 与 S5/S6 **方向相反**：那两条改的是"出厂模板/解析"，这条改的是**代码默认值**。
    #    少了两条下载源 ⇒ 子进程退回 `registry.npmjs.org` ⇒ `npx` 卡住、"initialize" 超时，
    #    而报错长得像第三方服务的问题（2026-10-07 现网原样踩到）。
    #    锚点必须带下面那个 `}` 才唯一（上面两行在 `.env.example` 里也有一份，但那是另一个文件；
    #    同一文件里这两行只出现在这个默认值里）。
    ("S9  下载源镜像退回代码默认 `{}`（拿旧 .env 升级的部署静默退回官方源）", [
        ("src/octoever/config.py", [(
            ('        "NPM_CONFIG_REGISTRY": "https://registry.npmmirror.com",\n'
             '        "UV_DEFAULT_INDEX": "https://pypi.tuna.tsinghua.edu.cn/simple",\n'
             '    }'),
            '    }')]),
    ], ["tests/test_mcp_ext_stdio.py::test_stdio_env_default_carries_download_mirrors"]),

    # ⚠️ S10/S11 是**同一条判据的两个决定**，分开钉：S10 钉"判码还是判文本"，
    #    S11 钉"这一支还在不在"。两者都**不会**碰旧用例（旧用例根本不构造
    #    `CONNECTION_CLOSED`）—— 正是"判据写了但装置没接上"最容易漏的形状。
    ("S10 `CONNECTION_CLOSED` 改判异常文本（SDK 改措辞 ⇒ 静默退回错误归因）", [
        ("src/octoever/mcp_ext/errors.py", [(
            '        if code == CONNECTION_CLOSED:',
            '        if str(getattr(exc, "message", "") or "") == "Connection closed":')]),
    ], ["tests/test_mcp_ext_stdio.py::test_connection_closed_is_keyed_on_the_code_not_the_message"]),

    ("S11 `CONNECTION_CLOSED` 那一支失效（退回「这属于该外部服务的报错」）", [
        ("src/octoever/mcp_ext/errors.py", [(
            ('        if code == CONNECTION_CLOSED:\n'
             '            return _describe_connection_closed(tool_name, transport)'),
            ('        if False:\n'
             '            return _describe_connection_closed(tool_name, transport)'))]),
    ], ["tests/test_mcp_ext_stdio.py::test_stdio_connection_closed_points_at_the_local_subprocess",
        "tests/test_mcp_ext_stdio.py::test_http_connection_closed_does_not_blame_the_service_either",
        "tests/test_mcp_ext_stdio.py::test_connection_closed_is_keyed_on_the_code_not_the_message"]),

    # ⚠️ S12/S13 又是**同一条判据（熔断）的两个决定**，分开钉 —— 与 S10/S11 完全同构：
    #    S12 钉「stdio 那一档还在不在」，S13 钉「它有没有吃掉整类 MCPError」。
    ("S12 stdio 的 `CONNECTION_CLOSED` 照旧计入熔断（配置错伪装成服务挂了 ⇒ 全平台停摆）", [
        ("src/octoever/mcp_ext/errors.py", [(
            ('        return not (code == UNSUPPORTED_PROTOCOL_VERSION\n'
             '                    or (code == CONNECTION_CLOSED and transport == "stdio"))'),
            '        return code != UNSUPPORTED_PROTOCOL_VERSION')]),
    ], ["tests/test_mcp_ext_stdio.py::test_stdio_connection_closed_is_not_counted_toward_the_breaker"]),

    ("S13 熔断那一档吃掉整类 `MCPError`（对方真回了错也不计 ⇒ 死站永不跳闸）", [
        ("src/octoever/mcp_ext/errors.py", [(
            ('        return not (code == UNSUPPORTED_PROTOCOL_VERSION\n'
             '                    or (code == CONNECTION_CLOSED and transport == "stdio"))'),
            '        return False')]),
    ], ["tests/test_mcp_ext_stdio.py::test_the_stdio_break_on_connection_closed_does_not_swallow_the_rest"]),

    # S14 钉的是**文案里那条排查路径**（不是整支）：2026-10-25 现网的真因是 uv 缓存损坏，
    # 只留"解释器 / 包没下到 / HOME"三条会把人引偏。⛔ 别拿"整支还在"当已覆盖 —— S11 管那个。
    ("S14 stdio 文案里【包缓存损坏】那条排查路径被删掉（只剩解释器/HOME）", [
        ("src/octoever/mcp_ext/errors.py", [(
            '                "包没下下来、包缓存损坏（清掉子进程 HOME 下的 `.cache/uv` 让它重建）、"\n',
            '                "包没下下来、"\n')]),
    ], ["tests/test_mcp_ext_stdio.py::test_stdio_connection_closed_points_at_the_local_subprocess"]),

    # ── 包缓存自愈（2026-10-29）────────────────────────────────────────
    # S15 钉**判据的窄度**：放宽成"任何失败都清缓存" ⇒ 反向那几条红。
    # S16 钉**重试那一步真的接上了**（自愈清了但不重试 = 白清一次、下次照样坏）。
    # S17 钉**生产路径也捕获 stderr**（DEVNULL 扔掉 ⇒ 自愈永远触发不了，而所有用例里
    #     只有这一条会红 —— 其余用例都不看 stderr）。
    ("S15 包缓存判据放宽成 `return True`（命令写错也去清几百 MB）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '    return ".cache/uv" in low or "archive-v0" in low',
            '    return True')]),
    ], ["tests/test_mcp_ext_stdio.py::test_uv_cache_corruption_signature"]),

    ("S16 清完缓存却不重试（自愈变成白清一次）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '                return await _discover_once(server, errlog=errlog, _allow_heal=False)',
            '                pass')]),
    ], ["tests/test_mcp_ext_stdio.py::test_discover_heals_broken_cache_and_retries_once"]),

    ("S17 生产路径不捕获子进程 stderr（自愈永远触发不了）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '    sink = tempfile.TemporaryFile() if _transport_of(server) == "stdio" else None',
            '    sink = None')]),
    ], ["tests/test_mcp_ext_stdio.py::test_discover_heals_broken_cache_and_retries_once"]),

    # S18~S21 钉**跨进程**那一层（多副本共用一个 HOME）。这一层没有它时：
    # 两个副本各自清一遍、各自全量重建几百 MB；而**任何一条用例都不会红**（单进程永远绿）。
    # S18 锁文件放错目录 ⇒ 随目标一起被删，第二个副本立刻认为"没人清"。
    # S19 拿不到锁也照清 ⇒ 把别人的重建成果删掉。
    # S20 只认进程内的冷却表 ⇒ 别的副本刚清过，这边再清一遍。
    # S21 清完不顶 mtime ⇒ 别的副本读不到"刚清过"。
    ("S18 锁文件放进将被删掉的 uv 目录（锁随目标一起消失）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '    return os.path.join(os.path.dirname(_stdio_uv_cache(server)), "uv.heal.lock")',
            '    return os.path.join(_stdio_uv_cache(server), "uv.heal.lock")')]),
    ], ["tests/test_mcp_ext_stdio.py::test_heal_lock_file_survives_the_cleanup"]),

    ("S19 拿不到跨进程锁也照清（把别人正在重建的缓存删掉）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '            if not got:\n',
            '            if False:\n')]),
    ], ["tests/test_mcp_ext_stdio.py::test_heal_skips_when_another_process_holds_the_lock"]),

    ("S20 冷却只看本进程（别人刚清过也照清）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '            if 0 < aged < _STDIO_HEAL_COOLDOWN:\n',
            '            if False:\n')]),
    ], ["tests/test_mcp_ext_stdio.py::test_heal_respects_another_process_recent_cleanup"]),

    ("S21 清完不刷新共享戳（别的副本读不到「刚清过」）", [
        ("src/octoever/mcp_ext/loader.py", [(
            '                os.utime(_stdio_heal_lock_path(server), None)\n',
            '                pass\n')]),
    ], ["tests/test_mcp_ext_stdio.py::test_heal_refreshes_the_shared_stamp"]),
]
