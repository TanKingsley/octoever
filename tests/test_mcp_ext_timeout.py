"""外部工具的**超时**与**出站字节上限**（⑤，设计稿 §7.1 / §6.6 / D12）。

## 🔴 这里守的是"整轮预算不被一个第三方吃光"

数字全部来自实测（`mcp==2.2.0`）：

| 旋钮 | 值 | 为什么是这个值 |
|---|---|---|
| SDK 默认读超时 `MCP_DEFAULT_SSE_READ_TIMEOUT` | **300s** | 🔴 **小于** `agent_total_timeout = 750s`（10-02 抬档后；240 时代它更大、300 时代相等，**每一次翻面结论都不变**） |
| `agent_tool_mcp_timeout` | 30s | 单工具上限（与 KB 同阶，但**必须是独立旋钮**） |
| `mcp_ext_read_timeout` | 60s | 自建 client 的读超时（读超时的语义是「每次读」，不是总耗时） |

⇒ 三个结论，每条都有用例：

1. **必须自建 `httpx2.AsyncClient` 并显式给四个超时** —— 否则 SDK 的 300s 会顶穿整轮预算，
   用户等四分钟最后拿到一个（看起来像模型自己编的）"什么都没查到"的答案；
2. **`mcp__*` 走的是独立旋钮**，不是 KB 那个 —— 让第三方继承 KB 的配置，
   等于"调 KB 超时会连带改第三方调用行为"（`_tool_timeout` 里那段注释）；
3. **出站字节上限在"读的过程中"中断**，不是读完再截断（`_truncate` 是在拿到之后跑的，
   一个 500 MB 的响应在那之前已经进内存了；SDK 的 4 MiB 是**服务端入站**的限制，管不着出站）。

⚠️ 第 2 条有个陷阱：`agent_tool_kb_timeout` 与 `agent_tool_mcp_timeout` 的**默认值都是 30.0**
⇒ "两者相等"的断言是**空用例**。本文件一律把它们 monkeypatch 成**不同值**。
"""

from __future__ import annotations

import asyncio
import time

import httpx2
import pytest

import octoever.agent.loop as L
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.config import settings
from octoever.mcp_ext import errors, loader


# ═══════════════════════════════════════════════════════════
# 1. 超时旋钮的分派：外部工具走**自己那一档**
# ═══════════════════════════════════════════════════════════

def test_external_tools_use_their_own_knob(monkeypatch):
    """🔴 `mcp__*` 走 `agent_tool_mcp_timeout`，与 KB **不是同一个旋钮**。

    变异：把 `_tool_timeout` 里那条前缀分支删掉 / 改成 `name in (...)` 名单 ⇒ 变红。
    （⚠️ 两个默认值都是 30.0 ⇒ 必须 monkeypatch 成不同的值，否则这条断言恒真、是空用例。）
    """
    monkeypatch.setattr(settings, "agent_tool_mcp_timeout", 11.0, raising=False)
    monkeypatch.setattr(settings, "agent_tool_kb_timeout", 22.0, raising=False)
    monkeypatch.setattr(settings, "agent_tool_sql_timeout", 33.0, raising=False)

    assert L._tool_timeout("mcp__legal__fetch") == 11.0
    assert L._tool_timeout("mcp__srv__q") == 11.0
    # 前缀判定：**没见过的**外部工具名也走这一档（不是靠一张名单）
    assert L._tool_timeout("mcp__brand_new__whatever") == 11.0
    assert L._tool_timeout("kb_search") == 22.0
    assert L._tool_timeout("kb_list") == 22.0
    assert L._tool_timeout("sql_query") == 33.0


def test_mcp_prefix_does_not_swallow_builtin_names():
    """内置工具名**一个都不以 `mcp__` 开头**（前缀判定不会误伤内置工具）。"""
    from octoever.agent.tools import TOOL_REGISTRY
    from octoever.mcp_ext import PREFIX

    assert all(not n.startswith(PREFIX) for n in TOOL_REGISTRY), list(TOOL_REGISTRY)


# ═══════════════════════════════════════════════════════════
# 2. 挂死的远端必须在预算内回来（工具级超时真的生效）
# ═══════════════════════════════════════════════════════════

def _ctx() -> ToolCtx:
    return ToolCtx(tenant_id="t_to", username="alice")


def test_hung_remote_returns_within_the_budget(monkeypatch):
    """🔴 一个挂死的远端**不能**把用户卡在那里：工具这一轮失败，整轮照跑。

    这里把工具超时压到 0.2s（`_run_one_tool` 读的就是 `_tool_timeout`），
    handler sleep 5s ⇒ 断言"**真的提前回来了**"，而不只是"返回了超时文案"
    （后者在"等满 5s 再报超时"的实现下也绿 —— 那正是要防的）。
    """
    monkeypatch.setattr(L, "_tool_timeout", lambda _name: 0.2)
    cancelled = []

    async def _hang(args, ctx):
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        return "不该走到这里"

    spec = ToolSpec(name="mcp__legal__slow", description="d",
                    input_schema={"type": "object"}, readonly=True, handler=_hang,
                    untrusted_output=True)

    t0 = time.perf_counter()
    # ⚠️ 第 4 个 `attempts`（批 10 加）本文件不看 —— 但**必须显式解出来**，
    # ⛔ 不用 `[:3]` 切片：切片会把"将来再加一个返回值"变成静默取前三个，
    # 而显式解包下一次改 arity 时当场红（批 10 那次就是因为没解、整文件静默不执行）。
    out, ok, _ms, _attempts = asyncio.run(L._run_one_tool(
        {"name": spec.name, "args": {}}, [spec], _ctx(), 1, 1, lambda _e: None))
    elapsed = time.perf_counter() - t0

    assert ok is False
    assert elapsed < 2.0, f"挂死的远端把这一轮拖了 {elapsed:.1f}s"
    assert "超时" in out
    assert cancelled == [True], "超时后没有真正取消掉那个调用"


def test_timeout_text_is_not_wrapped_as_untrusted(monkeypatch):
    """超时文案是**我们自己写的** ⇒ 不进不可信块（同 KB 的错误文案那条）。

    否则 `<untrusted_document>` 这个标记不再等于"以下内容来自平台外部"。
    """
    monkeypatch.setattr(L, "_tool_timeout", lambda _name: 0.05)

    async def _hang(args, ctx):
        await asyncio.sleep(3)

    spec = ToolSpec(name="mcp__legal__slow", description="d",
                    input_schema={"type": "object"}, readonly=True, handler=_hang,
                    untrusted_output=True)
    out, ok, _ms, _attempts = asyncio.run(L._run_one_tool(
        {"name": spec.name, "args": {}}, [spec], _ctx(), 1, 1, lambda _e: None))
    assert ok is False and "<untrusted_document" not in out


# ═══════════════════════════════════════════════════════════
# 3. 出站 client：四个超时都要显式给
# ═══════════════════════════════════════════════════════════

def test_client_timeouts_are_explicit_and_within_the_round_budget():
    """🔴 **自建 client 的读超时必须在整轮预算之内**。

    这是全案最容易漏的一条：SDK 的默认读超时是 **300s**，而整轮预算 240s ⇒
    不自建 client 的话，"一个挂死的第三方"= 用户等四分钟。
    变异：把 `build_client` 里的 `timeout=` 参数删掉 ⇒ 立即变红（拿到的会是 5s/…的 httpx 默认，
    而不是这里的旋钮值）。
    """
    client = loader.build_client({"headers": {}, "url": "https://mcp.example.com/mcp"})
    try:
        assert client.timeout.read == settings.mcp_ext_read_timeout
        assert client.timeout.connect == settings.mcp_ext_connect_timeout
        assert client.timeout.read < settings.agent_total_timeout, (
            "单次读超时 >= 整轮预算 ⇒ 一个挂死的第三方能把整轮预算吃光")
        # 单个工具的调用上限同样要在整轮预算之内（否则第二轮就没预算了）
        assert settings.agent_tool_mcp_timeout < settings.agent_total_timeout
        assert client.follow_redirects is False, "跟随重定向 = 绕过面 1 的地址校验"
    finally:
        asyncio.run(client.aclose())


def test_client_carries_credentials_and_is_capped():
    """凭据头进 client + **字节上限真的挂在了 transport 上**（不是"配了旋钮没人用"）。"""
    client = loader.build_client({"headers": {"Authorization": "Bearer s3cr3t"}})
    try:
        assert client.headers.get("Authorization") == "Bearer s3cr3t"
        assert isinstance(client._transport, loader._CappedTransport)
        assert client._transport._cap == max(1024, int(settings.mcp_ext_output_max_bytes))
    finally:
        asyncio.run(client.aclose())


# ═══════════════════════════════════════════════════════════
# 4. 字节上限：**累计**判定，且在读的过程中中断
# ═══════════════════════════════════════════════════════════

class _FakeStream:
    def __init__(self, chunks):
        self._chunks = chunks
        self.closed = False

    async def __aiter__(self):
        for c in self._chunks:
            yield c

    async def aclose(self):
        self.closed = True


def _drain(stream, limit=100):
    async def _go():
        got = []
        async for chunk in stream:
            got.append(chunk)
            if len(got) > limit:  # pragma: no cover —— 防跑飞
                break
        return got
    return asyncio.run(_go())


def test_cap_is_cumulative_not_per_chunk():
    """🔴 上限按**累计**字节数算，不是"每个 chunk 单独看"。

    变异：把 `self._n += len(chunk)` 改成 `if len(chunk) > self._cap`
    ⇒ 本用例变红（每块 6 字节都小于 10，于是一路读完，直到把整个响应吞进来）。
    """
    stream = loader._CappedStream(_FakeStream([b"x" * 6] * 4), cap=10)
    with pytest.raises(errors.ResponseTooLarge) as ei:
        _drain(stream)
    assert ei.value.cap == 10


def test_cap_passes_through_when_under_the_limit():
    """没超限 ⇒ 内容**原样**透传（不是截断，也不是空）。"""
    chunks = [b"abc", b"de"]
    assert _drain(loader._CappedStream(_FakeStream(chunks), cap=1024)) == chunks


def test_cap_error_text_tells_the_model_what_to_do():
    """错误文本的第一读者是模型 ⇒ 要说清"别再重复调用它"（重复调用 = 再吃一次带宽）。"""
    text = errors.describe_exception(errors.ResponseTooLarge(4 * 1024 * 1024), "fetch_page")
    assert "4 MB" in text
    assert "不要重复调用" in text


def test_describe_exception_never_raises():
    """🔴 `describe_exception` 自身**永不抛**（`_run_one_tool` 的契约寄存在它身上）。

    连一个"根本不是异常"的东西塞进去也只能拿到一句兜底文本。
    """
    class _Weird(BaseException):
        def __str__(self):          # 让它自己炸
            raise ValueError("boom in str")

    out = errors.describe_exception(_Weird(), "x")
    assert isinstance(out, str) and out


@pytest.mark.parametrize("exc,expect", [
    (TimeoutError(), "超时"),
    (httpx2.ConnectError("boom"), "连不上"),
    (errors.ResponseTooLarge(1024 * 1024), "过大"),
])
def test_error_texts_are_distinguishable(exc, expect):
    """三种失败要给**三句不同的话**：管理员/模型的下一步动作完全不同
    （调超时 / 查网络 / 换入参），文本糊成一句就失去了排障价值。"""
    assert expect in errors.describe_exception(exc, "t")
