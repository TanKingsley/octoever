"""③ 的回环客户端 —— 令牌从哪来、往哪发、以及**绝不能**从哪来。

三件事分开钉：

1. **令牌只从 HTTP 请求头取**。工具有一个 `token` 参数，模型就能给自己挑一把别人
   的 key —— 那就把身份选择权交给了不可信输入。这里用 AST 断言**所有 MCP 工具的
   参数里都没有凭据类字段**，并且 `caller_token` 的签名里根本没有第二个入口。
2. **回环是真的 TCP，不是 `ASGITransport`**。换掉它第一能跑、测试也绿，但 ① 的模块
   闸门与 ② 的密钥校验会**静默失效**（见 client.py 顶部那段承重墙说明）。
3. **回环地址是能连上的那个**。`api_host` 是 `0.0.0.0`（绑定地址，用来连是错的），
   所以回环基址必须是单独的设置（R11）。
"""

from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path

import pytest

from octoever.config import settings
from octoever.mcp import client as mcp_client
from octoever.mcp.client import caller_token

MCP_DIR = Path(__file__).resolve().parent.parent / "src" / "octoever" / "mcp"
SERVER_PY = MCP_DIR / "server.py"

#: 参数名一旦出现在工具签名里，就等于把凭据变成了模型可填的输入。
_FORBIDDEN_PARAMS = {
    "token", "api_key", "apikey", "key", "authorization", "auth",
    "secret", "password", "credential", "credentials",
}


class _Ctx:
    """最小 Context 桩 —— `caller_token` 只碰 `headers` 这一个属性。"""

    def __init__(self, headers):
        self.headers = headers


# ══ 1. 令牌只从请求头来 ═══════════════════════════════════════════════

def test_caller_token_reads_authorization_header():
    assert caller_token(_Ctx({"authorization": "Bearer oct_abc123"})) == "oct_abc123"
    # 大小写不敏感：不同 ASGI 实现给的大小写不一样
    assert caller_token(_Ctx({"Authorization": "Bearer oct_abc123"})) == "oct_abc123"


def test_caller_token_requires_single_argument():
    """🔴 签名里**只有 ctx** —— 没有第二个参数可以塞进一把 key。

    这是「令牌不可由工具参数提供」在调用侧的形态：函数根本没有接收入参的口子。
    """
    params = list(inspect.signature(caller_token).parameters)
    assert params == ["ctx"], f"caller_token 的签名多出了参数：{params}"


@pytest.mark.parametrize("headers", [
    None,                                                # 完全没有请求上下文
    {},                                                  # 有上下文但没有头
    {"authorization": "oct_abc"},                        # 少了 Bearer 前缀
    {"authorization": "Basic dXNlcjpwYXNz"},             # 完全不同的认证方案
    {"authorization": "Bearer "},                        # 前缀在但令牌为空
])
def test_caller_token_raises_clearly_on_missing_credential(headers):
    """缺凭据要**响亮地失败**，不能返回空串。

    返回空串会变成一次没有 Authorization 的回环调用，下游得到 401 —— 而那个 401
    会被 `errors.map_status` 解释成「你的凭据无效」，把人引到完全错误的方向
    （真实原因是中间件没盖住 /mcp）。
    """
    with pytest.raises(RuntimeError) as ei:
        caller_token(_Ctx(headers))
    assert "TenantMiddleware" in str(ei.value) or "Authorization" in str(ei.value), (
        f"异常信息没说明白：{ei.value}"
    )


def test_no_tool_accepts_a_credential_parameter():
    """🔴 AST 钉死：11 个工具的参数里**不许出现任何凭据类名字**。

    写这条是因为它是**唯一一条不写就没人会想起来**的约束：加一个 `token: str = ""`
    参数能让工具在测试里好用得多（不用造请求头），代价是模型可以指定用谁的 key。
    """
    tree = ast.parse(SERVER_PY.read_text(encoding="utf-8"), filename=str(SERVER_PY))
    offenders: list[str] = []
    seen: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("octoever_"):
            continue
        seen.append(node.name)
        names = {a.arg for a in node.args.args} | {a.arg for a in node.args.kwonlyargs}
        bad = names & _FORBIDDEN_PARAMS
        if bad:
            offenders.append(f"{node.name}: {sorted(bad)}")
    assert len(seen) == 11, f"预期 11 个工具，实得 {len(seen)}：{seen}"
    assert not offenders, "工具有凭据类参数（模型可自选身份）：\n  " + "\n  ".join(offenders)


def test_no_tool_schema_exposes_a_credential_field():
    """上一条查的是源码，这条查的是**真正发给客户端的 schema**。"""
    import anyio

    from octoever.mcp.server import build_mcp_server

    async def _collect():
        return await build_mcp_server().list_tools()

    tools = anyio.run(_collect)
    for t in tools:
        props = set((t.input_schema or {}).get("properties", {}))
        assert not (props & _FORBIDDEN_PARAMS), f"{t.name} 的 schema 暴露了凭据字段：{props & _FORBIDDEN_PARAMS}"
        assert "ctx" not in props, f"{t.name} 的 schema 里漏出了 ctx（SDK 应自动剥离）"


# ══ 2. 回环是真的 TCP ═════════════════════════════════════════════════

def test_client_uses_real_httpx_not_asgi_transport():
    """🔴 `ASGITransport` 一出现，设计的三条价值就全没了，而且**不会报错**。

    ⚠️ 查的是 **AST 里的引用**而不是源码字符串 —— client.py 的说明里**故意**写着
    「不许换成 ASGITransport」，用 `in src` 判定会被自己的注释判红。
    """
    tree = ast.parse((MCP_DIR / "client.py").read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "ASGITransport" not in names, (
        "client.py 用了 ASGITransport —— ② 的密钥校验与 ① 的模块闸门会静默失效"
    )
    assert "AsyncClient" in names, "client.py 没有用 httpx 的客户端"


def test_loopback_sends_caller_token_and_tool_name(monkeypatch):
    """回环请求必须带 `Authorization`（调用者身份）与工具名（审计维度）。"""
    captured: dict = {}

    class _FakeClient:
        def __init__(self, **kw):
            captured["init"] = kw

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def request(self, method, url, **kw):
            captured.update(method=method, url=url, **kw)
            return "FAKE_RESPONSE"

    monkeypatch.setattr(mcp_client.httpx, "AsyncClient", _FakeClient)

    import anyio
    ctx = _Ctx({"authorization": "Bearer oct_loopback"})
    resp = anyio.run(lambda: mcp_client.loopback(
        ctx, "GET", "/api/v1/schema", tool="octoever_schema_describe"))

    assert resp == "FAKE_RESPONSE"
    assert captured["method"] == "GET"
    assert captured["url"] == settings.mcp_loopback_url + "/api/v1/schema"
    sent = {k.lower(): v for k, v in captured["headers"].items()}
    assert sent["authorization"] == "Bearer oct_loopback"
    assert sent["x-octoever-mcp-tool"] == "octoever_schema_describe", (
        f"工具名没有随请求发出（审计维度就断了）：{sorted(sent)}"
    )
    assert captured["init"]["timeout"] == mcp_client.LOOPBACK_TIMEOUT


def test_loopback_does_not_leak_token_into_body():
    """令牌只走头，**绝不出现在 body/query 里**（否则会被打进访问日志）。

    ⚠️ 判据是**整个模块**而不是某个函数。令牌的取用点已经从 `loopback` 挪到了
    `_request_headers`（流式与非流式共用）；只查单个函数的写法会退化成
    **永远绿的假用例** —— 那个函数里已经没有 `caller_token` 了，「每一处都在
    头部」就成了空真。查全模块对「新增第三条调用路径时把令牌用在别处」也拦得住。
    """
    src = inspect.getsource(mcp_client)
    hits = [ln for ln in src.splitlines()
            if "caller_token(" in ln and not ln.lstrip().startswith("def ")]
    assert hits, "模块里找不到 caller_token 的取用点 —— 这条判据本身失效了"
    for line in hits:
        assert "Authorization" in line, (
            f"caller_token 的返回值被用在了非头部位置：{line.strip()}"
        )


# ══ 3. 回环地址必须连得上（R11）═══════════════════════════════════════

def test_loopback_url_is_connectable_not_a_bind_address():
    """🔴 `api_host` 常是 `0.0.0.0`（**绑定**地址）—— 拿它去连是错的。"""
    url = settings.mcp_loopback_url
    assert url, "回环基址为空"
    assert "0.0.0.0" not in url, f"回环基址用了绑定地址，连不上：{url}"
    assert url.startswith("http://"), f"回环基址不是 http URL：{url}"


def test_loopback_url_has_no_trailing_slash():
    """拼接是 `url + path`，尾斜杠会拼出 `//api/v1/...`。"""
    assert not settings.mcp_loopback_url.endswith("/")


# ══ 4. 长耗时端点必须走流式 ═══════════════════════════════════════════
#
# 🔴 这一节的由来是一个**真实炸过的 bug**（2026-09-22，MCP Inspector 实测）：
# `octoever_query` 本来打非流式的 `/api/v1/query`，而那条端点要**整条 NL2SQL
# 流水线跑完才吐第一个字节**；httpx 的读超时是**每次读**的超时 ⇒ 必然 ReadTimeout。
# 当时 client.py 的注释还写着「/query 走 SSE，不在这条路径上」—— 注释与代码矛盾，
# 而那个矛盾正是 bug 本身。
#
# 所以下面钉的不是「实现细节」，是**那条端点选择**：它一旦被改回去，这个文件必须红。

def test_sse_event_parses_data_lines_and_ignores_the_rest():
    """SSE 里注释行与空行是**正常内容**，不是错误。

    本仓的流首条就是 `:ok`（强制 flush，防 iOS Safari 缓冲）。把它当错误会让
    **每一次查询都失败**。
    """
    assert mcp_client._sse_event('data: {"stage":"schema"}') == {"stage": "schema"}
    assert mcp_client._sse_event(":ok") is None            # SSE 注释
    assert mcp_client._sse_event("") is None               # 空行
    assert mcp_client._sse_event("event: ping") is None    # 非 data 行
    assert mcp_client._sse_event("data: {坏JSON") is None   # 畸形事件
    assert mcp_client._sse_event("data: [1,2]") is None     # 合法 JSON 但不是对象
    assert mcp_client._sse_event("data:") is None           # 空的 data 行


class _FakeStreamResp:
    def __init__(self, status_code=200, lines=(), body=b"", encoding="utf-8"):
        self.status_code = status_code
        self._lines = list(lines)
        self._body = body
        self.encoding = encoding

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aread(self):
        return self._body


class _FakeStreamCtx:
    def __init__(self, resp, captured, kw):
        self._resp, self._captured, self._kw = resp, captured, kw

    async def __aenter__(self):
        self._captured.update(self._kw)
        return self._resp

    async def __aexit__(self, *exc):
        return False


class _FakeStreamClient:
    """够用的 `AsyncClient` 桩：只实现 `stream()`。"""

    def __init__(self, resp, captured):
        self._resp, self._captured = resp, captured
        self.init_kw: dict = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def stream(self, method, url, **kw):
        # 注意是**同步**方法 —— httpx 的 `Client.stream()` 返回一个异步上下文
        # 管理器，不是协程。写成 `async def` 会让这里抛 TypeError 而不是断言失败。
        self._captured.update(method=method, url=url)
        return _FakeStreamCtx(self._resp, self._captured, kw)


def _run_stream(monkeypatch, resp, on_event=None, **call_kw):
    """把 `loopback_stream` 跑在一个假 client 上，返回 (结果, 捕获到的请求)。"""
    import anyio

    captured: dict = {}
    holder: dict = {}

    def _factory(**kw):
        holder["init"] = kw
        fake = _FakeStreamClient(resp, captured)
        return fake

    monkeypatch.setattr(mcp_client.httpx, "AsyncClient", _factory)
    ctx = _Ctx({"authorization": "Bearer oct_stream"})
    result = anyio.run(lambda: mcp_client.loopback_stream(
        ctx, "POST", "/api/v1/query/stream", tool="octoever_query",
        json={"question": "x"}, on_event=on_event, **call_kw))
    return result, captured, holder.get("init", {})


def test_stream_read_timeout_is_the_stream_one_not_the_metadata_one(monkeypatch):
    """🔴 **本 bug 的核心回归**：超时必须覆盖「事件间隔」而不是「总耗时」。

    用 `LOOPBACK_TIMEOUT`（30s）的读超时去打一条分钟级的流水线，就是当初炸掉
    那个 bug 的全部成因。这条用例把两个常量钉死成**不同**的值，并断言流式路径
    用的是大的那个 —— 有人把它们合并、或把流式改回 `LOOPBACK_TIMEOUT` 时会红。
    """
    assert mcp_client.LOOPBACK_STREAM_READ_TIMEOUT > mcp_client.LOOPBACK_TIMEOUT, (
        "流式读超时不大于非流式超时 —— 那说明有人把它们合成了一个值"
    )
    resp = _FakeStreamResp(lines=['data: {"stage":"done","sql":"SELECT 1"}'])
    _, _, init = _run_stream(monkeypatch, resp)
    timeout = init["timeout"]
    assert timeout.read == mcp_client.LOOPBACK_STREAM_READ_TIMEOUT, (
        f"流式回环用的读超时是 {timeout.read}，不是 LOOPBACK_STREAM_READ_TIMEOUT"
    )
    assert timeout.connect == 10.0, "连接超时不该跟着读超时一起放大"


def test_stream_returns_terminal_payload_and_strips_stage(monkeypatch):
    """终态 `done` 的正文给模型，`stage` 是传输层字段要剥掉。"""
    lines = [
        ":ok",
        'data: {"stage":"schema","status":"done"}',
        'data: {"stage":"llm","status":"done"}',
        'data: {"stage":"done","sql":"SELECT 1","row_count":3}',
    ]
    result, captured, _ = _run_stream(monkeypatch, _FakeStreamResp(lines=lines))
    assert result.status_code == 200
    payload = json.loads(result.text)
    assert "stage" not in payload, "传输层的 stage 字段漏给了模型"
    assert payload["sql"] == "SELECT 1" and payload["row_count"] == 3
    assert captured["url"].endswith("/api/v1/query/stream")


def test_stream_forwards_only_stage_events_to_the_callback(monkeypatch):
    """进度只转发阶段切换 —— `llm_delta` / `think` 太密，转发会把进度变刷屏。"""
    lines = [
        ":ok",
        'data: {"stage":"schema","status":"done"}',
        'data: {"stage":"llm_delta","phase":"sql","cand":"SEL"}',
        'data: {"stage":"think","text":"推理碎片"}',
        'data: {"stage":"execution","status":"done"}',
        'data: {"stage":"done","sql":"SELECT 1"}',
    ]
    seen: list[str] = []

    async def _on_event(ev):
        seen.append(ev["stage"])

    result, _, _ = _run_stream(monkeypatch, _FakeStreamResp(lines=lines), on_event=_on_event)
    assert result.status_code == 200
    # `loopback_stream` 只负责**把事件交出去**，「转发哪些」是 server.py 的
    # `_STAGE_PROGRESS` 决定的（见 test_mcp_annotations 里的进度用例）。
    assert seen == ["schema", "llm_delta", "think", "execution"], (
        f"事件没有被逐个交给回调，或终态后仍在读：{seen}"
    )


def test_stream_stops_reading_at_the_terminal_event(monkeypatch):
    """收到 `done` 就该停止读流 —— 终态之后的东西不属于本次结果。"""
    lines = [
        'data: {"stage":"done","sql":"SELECT 1"}',
        'data: {"stage":"done","sql":"这是终态之后的行，绝不该被读到"}',
    ]
    result, _, _ = _run_stream(monkeypatch, _FakeStreamResp(lines=lines))
    assert json.loads(result.text)["sql"] == "SELECT 1"


def test_stream_error_event_becomes_readable_text(monkeypatch):
    """流**内**的 error 事件（响应头已发出，改不了状态码）要自己翻译。"""
    lines = [
        'data: {"stage":"execution","status":"error"}',
        'data: {"stage":"error","error":"查询处理失败，请检查服务日志"}',
    ]
    result, _, _ = _run_stream(monkeypatch, _FakeStreamResp(lines=lines))
    assert result.status_code == 200, "流内错误不是 HTTP 错误，状态码早就是 200 了"
    payload = json.loads(result.text)
    assert "查询处理失败" in payload["error"]


def test_stream_without_terminal_event_says_so(monkeypatch):
    """流断了却没说结果 —— 必须**明说**，不能返回半截 JSON 让模型自己猜。"""
    result, _, _ = _run_stream(monkeypatch, _FakeStreamResp(
        lines=['data: {"stage":"schema"}', 'data: {"stage":"llm"}']))
    assert result.status_code == 200
    assert "中断" in json.loads(result.text)["error"]


def test_stream_passes_4xx_through_so_text_can_map_it(monkeypatch):
    """🔴 流开始**之前**被拦下时拿到的仍是真 HTTP 状态码。

    依赖级的模块闸门（`require_module` 挂在 router 上）在 `StreamingResponse`
    开始之前就抛了 HTTPException ⇒ 403 走的是普通响应，于是 `server._text()`
    那套「当前空间未开通该模块」的中文映射**对 query 依然生效**。
    这条一旦断，① 的模块闸门在 query 工具上就只剩一句英文的 Forbidden。
    """
    resp = _FakeStreamResp(status_code=403, body=b'{"detail":"\\u672a\\u5f00\\u901a"}')
    result, _, _ = _run_stream(monkeypatch, resp)
    assert result.status_code == 403
    # 复用主路径的翻译，而不是在流式这条路上另写一份
    from octoever.mcp.server import _text
    assert "无权访问" in _text(result, "octoever_query")


def test_progress_callback_failure_does_not_fail_the_query(monkeypatch):
    """🔴 进度转发失败**绝不能**连坐查询结果 —— 前者是锦上添花，后者是必需品。"""
    async def _boom(_ev):
        raise RuntimeError("客户端没带 progressToken 之类的原因")

    lines = [
        'data: {"stage":"schema"}',
        'data: {"stage":"done","sql":"SELECT 1"}',
    ]
    result, _, _ = _run_stream(monkeypatch, _FakeStreamResp(lines=lines), on_event=_boom)
    assert result.status_code == 200
    assert json.loads(result.text)["sql"] == "SELECT 1"


def test_stage_progress_covers_every_pipeline_stage():
    """🔴 进度映射必须覆盖流水线**真实**发出的阶段。

    漏一个的后果是**静默的** —— 进度条少一格，没有报错、没有日志，只有盯着看
    的人觉得「怎么卡在这儿了」。而给 pipeline 加阶段是常事，所以这条用例的真
    正作用是：让「加阶段的人」当场看见这里也需要一起改。

    只读 `pipeline.py` 的源码文本，**不 import 它**（这个测试文件不受 MCP 的
    import 红线约束，但把业务模块拉进 import 只会让用例变慢、变脆）。
    """
    import re

    from octoever.mcp.server import _STAGE_PROGRESS

    pipeline_py = (Path(__file__).resolve().parent.parent
                   / "src" / "octoever" / "api" / "pipeline.py")
    emitted = set(re.findall(
        r'_emit\(\{"stage":\s*"([a-z_]+)"', pipeline_py.read_text(encoding="utf-8")))
    assert emitted, "没从 pipeline.py 扫到任何 stage —— 判据本身失效了（正则或写法变了）"

    # `think` / `llm_delta` 是**刻意不转发**的：逐 token / 逐片段，转发会把进度
    # 变成刷屏。它们在 HTTP 层照样起作用（把连接焐热、让读超时不断重置），
    # 只是不进进度通知 —— 「为什么要流式」与「转发什么」是两件事。
    deliberately_ignored = {"think", "llm_delta"}
    missing = emitted - deliberately_ignored - set(_STAGE_PROGRESS) - {"done", "error"}
    assert not missing, (
        f"这些 pipeline 阶段没有进度映射，进度条会**静默**少格：{sorted(missing)}。"
        f"请加进 server._STAGE_PROGRESS，或加进本用例的 deliberately_ignored 并写明理由。"
    )


def test_query_tool_targets_the_streaming_endpoint():
    """🔴 源码级兜底：`octoever_query` 不许打回非流式的 `/api/v1/query`。

    `'"/api/v1/query"'`（带闭合引号）与 `'"/api/v1/query/stream"'` 不会互相误匹配，
    所以这条判据是精确的。这是本文件里唯一一条不依赖假 client 的 —— 它就是
    为了在别人「顺手把它改回同步调用」时立刻红。
    """
    src = SERVER_PY.read_text(encoding="utf-8")
    assert '"/api/v1/query/stream"' in src, "octoever_query 没有走流式端点"
    assert '"/api/v1/query"' not in src, (
        "octoever_query 又打回了非流式 /api/v1/query —— 那条要整条流水线跑完才"
        "吐第一个字节，会把 httpx 的读超时直接顶穿（2026-09-22 实测炸过）"
    )
