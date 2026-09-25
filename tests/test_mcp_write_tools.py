"""③ P0b —— 两个写工具：`octoever_crawl_run` 与 `octoever_schema_reindex`。

## 为什么写组只有两个（这条本身就是被测对象）

设计稿 §6.1 的表里写组是**三个**。实测（R5）之后砍掉了 `octoever_extraction_run`：
`POST /extraction/tasks` **完全没有幂等**（每次调用 `create_task()` 造一个新 id 的行），
而提取那套 DB 乐观锁锁的是「同一个任务行的执行权」（`ET.id == task_id`），
**拦不住重复提交**。规范移除 SSE 续传后，「断线换新 request id 重发」是规范假定
会发生的事 ⇒ 直接上就是 N 倍 LLM token。

砍掉是**有意的**，所以这里有一条用例专门守着它不许被「照表补齐」
（`test_mcp_annotations.py::test_write_group_is_exactly_the_expected_two`）。

## 为什么本文件**不做真回环**

真回环要有个真 :8000 在监听（`settings.mcp_loopback_url` 默认就是它）。在测试里发
真回环 = 打到用户正在跑的那个开发服务器上，可能**真的发起一轮采集、真的烧掉配额**。
所以这里的 `loopback` 一律换成假的（与 `test_mcp_describe_skill_packs.py` 同款），
本文件只测 MCP 层**自己**该负责的那部分：路径、参数、错误文案。

角色闸门（viewer 调不动写工具）是**真端点**的属性，不是 MCP 层的 —— 所以用
in-process 的 `TestClient` 直接打那个端点来钉它。那条路径不发回环，是安全的，
也是 §13.1 第 3 条在「测试环境没有独立服务器」这个前提下的唯一可脚本化形态。
"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from octoever.main import app
from octoever.mcp import server as mcp_server

#: 现代（无状态）协议版本 —— 2026-07-28 起每个请求自带信封，没有 initialize 握手。
_PROTOCOL_VERSION = "2026-07-28"

JWT_SECRET = "test-secret-for-mcp-write-tools-0123456789"


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """关掉 test-bypass 并钉一个 jwt_secret。

    🔴 bypass 开着的时候，任何「这个角色能不能调」的判定都会退化成「都能」，
    于是权限用例变成**空用例**（本仓记过档的坑）。
    """
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


class _Resp:
    def __init__(self, status_code: int = 200, text: str = "{}"):
        self.status_code = status_code
        self.text = text


def _install(monkeypatch, responder=None) -> list[dict]:
    """把 `mcp_server.loopback` 换成假的，返回**捕获到的调用**列表。"""
    calls: list[dict] = []

    async def _fake(ctx, method, path, **kw):
        calls.append({
            "method": method, "path": path,
            "params": kw.get("params"), "json": kw.get("json"),
            "tool": kw.get("tool"),
        })
        return responder(path) if responder else _Resp()

    monkeypatch.setattr(mcp_server, "loopback", _fake)
    return calls


# ── 用真 MCP 路由把工具调起来（这样才能测到「线上到底发了什么」）──

def _rpc(client, method: str, params: dict | None = None, rid: int = 1):
    """发一个符合 **2026-07-28 无状态信封**的 JSON-RPC 请求（E17）。

    🔴 `tools/call` 除了 `mcp-method` 还必须带 **`mcp-name`**，且它要与 body 里的
    `params.name` 逐字相同 —— 否则 SDK 直接判
    `mcp-name header does not match the request body's 'name' parameter`（400）。
    `tools/list` 没有这一步，所以照抄那边的 `_rpc` 会在这里 400。
    """
    headers = {"mcp-protocol-version": _PROTOCOL_VERSION, "mcp-method": method}
    if method == "tools/call" and params and params.get("name"):
        headers["mcp-name"] = params["name"]

    body = {
        "jsonrpc": "2.0",
        "id": rid,
        "method": method,
        "params": {
            **(params or {}),
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": _PROTOCOL_VERSION,
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }
    return client.post("/mcp", json=body, headers=headers)


def _call(mcp_client, tool: str, arguments: dict) -> str:
    """调一个工具并取出它返回给模型的文本。"""
    from octoever.auth.api_key_store import get_api_key_store
    from octoever.auth.user_store import UserStore

    username = "wt_caller"
    if UserStore().get(username) is None:
        UserStore().create(username, "Dummy@12345", "default", role="admin")
    _row, plain = get_api_key_store().generate(
        username=username, tenant_id="default", name="写工具用例")

    with mcp_client(headers={"Authorization": f"Bearer {plain}"}) as c:
        r = _rpc(c, "tools/call", {"name": tool, "arguments": arguments})

    assert r.status_code == 200, f"{r.status_code}: {r.text[:400]}"
    payload = r.json()
    assert "error" not in payload, f"tools/call 报错：{payload.get('error')}"
    content = (payload.get("result") or {}).get("content") or []
    text = "\n".join(str(c.get("text", "")) for c in content)
    assert text, f"{tool} 返回了空文本：{payload}"
    return text


# ══ 1. 目标端点与参数 ═════════════════════════════════════════════════

def test_crawl_run_hits_the_run_endpoint(monkeypatch, mcp_client):
    """打错端点（比如收到 `/crawl/tasks` 或漏了 `/sources`）⇒ 红。"""
    calls = _install(monkeypatch)
    _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc"})

    assert len(calls) == 1, calls
    assert calls[0]["method"] == "POST"
    assert calls[0]["path"] == "/api/v1/crawl/sources/src_abc/run"
    assert calls[0]["tool"] == "octoever_crawl_run"


def test_crawl_run_omits_fetch_limit_when_unspecified(monkeypatch, mcp_client):
    """🔴 **本文件最重要的一条。**

    端点的签名是 `fetch_limit: int | None = None`，而
    `resolve_fetch_limit` 对 `0` 的分支是「回全局默认」、对 `None` 才是
    「回**源级配置**」（`crawl/engine.py:427`）。

    所以把 0 发出去 = **悄悄替用户忽略他在该采集源上设的单轮抓取条数** ——
    不报错、不告警，只是抓少/抓多了。这正是本仓记过档的 `x or 60` 吞 0 那一类坑。

    判据是 `params is None`（整条 query string 都不发），不是「值不是 0」。
    """
    calls = _install(monkeypatch)
    _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc"})
    assert calls[0]["params"] is None, (
        f"没传 fetch_limit 时不该发出任何 query 参数，实得 {calls[0]['params']!r}"
    )


def test_crawl_run_omits_explicit_zero_too(monkeypatch, mcp_client):
    """🔴 显式传 0 也一样：0 在这里的语义是「未指定」，不是「抓 0 条」。

    与上一条分开写，因为它们是两条不同的代码路径 —— 只测「不传」的话，
    `if fetch_limit:`（下面那种 truthiness 写法）仍然会绿。
    """
    calls = _install(monkeypatch)
    _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc", "fetch_limit": 0})
    assert calls[0]["params"] is None, (
        f"fetch_limit=0 不该发出去（它会让后端跳过源级配置），实得 {calls[0]['params']!r}"
    )


def test_crawl_run_sends_positive_fetch_limit(monkeypatch, mcp_client):
    """反向：真的想覆盖时才发 —— 上面两条不是靠「什么都不发」蒙混过关。"""
    calls = _install(monkeypatch)
    _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc", "fetch_limit": 50})
    assert calls[0]["params"] == {"fetch_limit": 50}


def test_schema_reindex_hits_the_index_endpoint(monkeypatch, mcp_client):
    calls = _install(monkeypatch)
    _call(mcp_client, "octoever_schema_reindex", {})

    assert calls[0]["method"] == "POST"
    assert calls[0]["path"] == "/api/v1/schema/index"
    assert calls[0]["tool"] == "octoever_schema_reindex"


def test_schema_reindex_omits_empty_scope_params(monkeypatch, mcp_client):
    """🔴 空串一律**整个字段不发**（与 `octoever_query` 同一条纪律）。

    这几个字段后端是 `str | None`：传空串会落到「指定了一个空库名」的路径上，
    而不是「用默认」。
    """
    calls = _install(monkeypatch)
    _call(mcp_client, "octoever_schema_reindex",
          {"datasource_id": "", "db_name": "", "db_names": ""})
    assert calls[0]["params"] is None, (
        f"全空时不该发任何 query 参数，实得 {calls[0]['params']!r}"
    )


def test_schema_reindex_passes_scope_when_given(monkeypatch, mcp_client):
    calls = _install(monkeypatch)
    _call(mcp_client, "octoever_schema_reindex",
          {"datasource_id": "ds_1", "db_names": "a,b"})
    assert calls[0]["params"] == {"datasource_id": "ds_1", "db_names": "a,b"}


# ══ 2. 409 / 429 的文案（§7.3：必须能终止重试循环）═══════════════════

def test_crawl_run_409_tells_the_model_not_to_retry(monkeypatch, mcp_client):
    """🔴 同源并发守卫的 409 对写工具是**正常业务结果**，不是故障。

    通用文案里 429 的兜底是「请稍后重试」，409 的兜底是「状态冲突」——
    对这条路径来说两句都是**错的指令**：重试永远不会成功，正确动作是去看
    那一次进行中的 run。模型读到一个「说了等于没说」的兜底就会开始换参数重试。
    """
    _install(monkeypatch, lambda path: _Resp(
        409, json.dumps({"detail": "该采集源已有任务在运行中（run_id=1234）"},
                        ensure_ascii=False)))
    text = _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc"})

    assert "不要重试" in text, text
    assert "octoever_crawl_status" in text, f"没告诉模型下一步用什么查：{text}"
    assert "请稍后重试" not in text, f"给写工具留了「稍后重试」这条错指令：{text}"


def test_crawl_run_429_says_retry_is_useless(monkeypatch, mcp_client):
    _install(monkeypatch, lambda path: _Resp(
        429, json.dumps({"detail": "今日采集配额已用尽（1200/1200）"}, ensure_ascii=False)))
    text = _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc"})

    assert "重试无用" in text, text
    assert "octoever_crawl_quota" in text, f"没告诉模型去哪看用量：{text}"


def test_409_hint_is_scoped_to_crawl_run(monkeypatch, mcp_client):
    """🔴 反向断言：别的工具拿到 409 时**不该**出现采集专属的提示。

    没有这条的话，把 `_NEXT_STEP` 写成「不管谁问 409 都说去看采集任务」
    也是绿的 —— 而那会让模型在提取/知识库的 409 上去查一个不存在的东西。
    """
    _install(monkeypatch, lambda path: _Resp(409, '{"detail":"状态冲突"}'))
    text = _call(mcp_client, "octoever_schema_reindex", {})

    assert "octoever_crawl_status" not in text, f"采集专属提示泄漏到了别的工具：{text}"


def test_crawl_run_409_no_longer_points_at_a_run_id_that_is_not_there(
        monkeypatch, mcp_client):
    """🔴 那句「响应体里会带 run_id，直接用它」**必须彻底消失**（2026-09-25 更正）。

    `crawl/routes.py:919-922` 抛的是 `HTTPException(409, detail=str(e))`
    ⇒ 响应体**只有** `{"detail": …}`，**没有任何 run_id**（活动 run 的 id 在
    **另一个进程**的 `_run_state` 里，这一侧根本不知道）。
    而 `octoever_crawl_status` 的 `run_id` 是**必填位置参数**（`server.py:332`）
    ⇒ "拿响应体里的 run_id 去查"这条路**不存在**：原句在教模型去一个不存在的
    字段里找东西（本仓点名的「假描述陷阱」）。

    🔴 **本用例断言的是"旧句不在"，⛔ 不是"新句在"**：只断新句的话，把新句
    **追加**在旧句后面照样绿 —— 而旧句仍在骗人。⚠️ 连上面那条
    `test_crawl_run_409_tells_the_model_not_to_retry` 也拦不住这种变异，
    因为它只断「有『不要重试』和『octoever_crawl_status』」。

    变异：把「响应体里会带 run_id」加回 `_NEXT_STEP` ⇒ 红。
    """
    _install(monkeypatch, lambda path: _Resp(409, '{"detail":"该采集源已有任务在运行中"}'))
    text = _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc"})

    for forbidden in ("响应体里会带 run_id", "直接用它"):
        assert forbidden not in text, (
            f"409 文案里又出现了那句假描述「{forbidden}」：{text}")
    # 正向：改后的指路必须落在一个**真的存在**的字段上
    assert "run_state" in text and "octoever_sources_list" in text, (
        f"改后的指路没落到 sources_list 的 run_state 上：{text}")


def test_400_is_reported_as_a_business_rejection_not_an_unexpected_code(
        monkeypatch, mcp_client):
    """400（源未批准/未启用、参数不合法）是**正常业务拒绝**，不许说成"意外状态码"。

    少了这一支，`map_status` 会落到最后那句「返回了**意外的**状态码 400」——
    而「这个采集源还没被批准」是一次完全正常的拒绝，说成"意外"会把用户和模型
    一起引去查平台故障（**方向完全错**，本仓反复记档的那类失效）。

    🔴 同时**不许**带「重试无用」：400 有两个来源（参数不合法 ⇒ 改参数就能过 /
    当前状态不允许 ⇒ 改了也没用），**API 的 detail 分得清、这一层分不清**
    ⇒ 与 403 同一条纪律：不在这里猜，把 `detail` 原样带出去。

    变异：删掉 `if status == 400` 那一支 ⇒ 红（落回「意外的状态码」）。
    """
    _install(monkeypatch, lambda path: _Resp(
        400, json.dumps({"detail": "采集源未批准，无法执行"}, ensure_ascii=False)))
    text = _call(mcp_client, "octoever_crawl_run", {"source_id": "src_abc"})

    assert "意外的状态码" not in text, f"把一次正常业务拒绝说成了平台异常：{text}"
    assert "采集源未批准" in text, f"API 给的 detail 没有原样带出去：{text}"
    assert "重试无用" not in text, f"这一层分不清 400 的两种来源，不该替用户下结论：{text}"


def test_400_branch_also_covers_the_read_only_tools(monkeypatch, mcp_client):
    """⚠️ 400 那一支是 `map_status` 的**公共**分支，⛔ 不是采集专属的。

    单独写一条是因为上一条的变异（在 `if status == 400` 里顺手加一个
    `tool == "octoever_crawl_run"` 的条件）在只测采集的用例下**也是绿的**，
    而症状是别的工具拿到 400 时又说回"意外的状态码"。

    变异：给那一支加工具名条件 ⇒ 红。
    """
    _install(monkeypatch, lambda path: _Resp(
        400, json.dumps({"detail": "datasource_id 不合法"}, ensure_ascii=False)))
    text = _call(mcp_client, "octoever_schema_reindex", {"datasource_id": "x"})

    assert "意外的状态码" not in text, f"非采集工具拿到 400 又被说成异常：{text}"
    assert "datasource_id 不合法" in text, text


# ══ 3. 发现面（§6.6 纪律二：description 是发现面）══════════════════════

def test_write_tools_are_marked_in_their_description(monkeypatch, mcp_client):
    """写工具的 description 必须以「【写操作】」开头。

    模型的**行为提示**靠它（先向用户确认）；写成与只读工具一样的口吻，
    等于让 agent 静默地替用户烧配额。注解那层客户端未必消费（§6.2 证据冲突），
    但 description 是每个客户端都会塞进上下文的东西。
    """
    import anyio
    tools = {t.name: t for t in anyio.run(lambda: mcp_server.build_mcp_server().list_tools())}

    for name in ("octoever_crawl_run", "octoever_schema_reindex"):
        assert tools[name].description.startswith("【写操作】"), (
            f"{name} 的 description 没标【写操作】：{tools[name].description[:60]!r}"
        )
    # 只读工具不许沾这个前缀（否则「先问用户」会对每一次查询生效）
    offenders = [n for n, t in tools.items()
                 if n not in ("octoever_crawl_run", "octoever_schema_reindex")
                 and t.description.startswith("【写操作】")]
    assert not offenders, f"只读工具被标成了写操作：{offenders}"


def test_describe_capabilities_reports_the_write_tools(monkeypatch):
    """🔴 §6.6：新工具不加进发现面 = **模型永远不知道它存在**。

    `describe_capabilities` 是「会变的东西从 schema 挪到返回值」的那个出口，
    工具清单就在它的返回值里 —— 加了工具却不更新它，是这套设计里最容易静默
    过期的一处（不会报错，只是能力少一个）。
    """
    async def _fake(ctx, method, path, **kw):
        return _Resp(200, "{}")

    monkeypatch.setattr(mcp_server, "loopback", _fake)
    out = json.loads(asyncio.run(mcp_server._describe_capabilities(object())))

    listed = {t["name"]: t for t in out["tools"]}
    assert listed["octoever_crawl_run"].get("write") is True
    assert listed["octoever_schema_reindex"].get("write") is True
    # 只读工具不许被标成写（标错会让模型对无害查询也先问一遍）
    assert "write" not in listed["octoever_query"]

    assert "本工具集为只读" not in out["note"], "发现面还在声称整套是只读的"
    assert "不包含" in out["note"]


# ══ 4. 角色闸门（真端点；in-process，不发回环）══════════════════════════

def test_run_endpoint_rejects_viewer_with_403():
    """🔴 §13.1 第 3 条：绑 viewer 的凭据调写工具必须 403。

    这里打的是**真端点** —— 写工具的价值全在「内层端点会真的判一次角色」，
    MCP 层自己不做任何角色判定（做了就是在第二处镜像那张角色表）。
    """
    client = TestClient(app, headers={
        "Authorization": f"Bearer {_token('wt_viewer', 'viewer')}"})
    r = client.post("/api/v1/crawl/sources/any-source/run")
    assert r.status_code == 403, f"{r.status_code}: {r.text[:300]}"


def test_editor_passes_the_role_gate_and_gets_404_for_unknown_source():
    """反向：editor 拿到的是 **404**（源不存在）而不是 403。

    这条比上一条更关键 —— 只测 403 的话，把端点改成「谁都 403」也是绿的。
    404 证明请求**真的越过了角色闸门**，只是源不存在；而这条路径**不会发起采集**
    （`store.get` 返回 None 就返回了），所以拿它做测试是安全的。
    """
    client = TestClient(app, headers={
        "Authorization": f"Bearer {_token('wt_editor', 'editor')}"})
    r = client.post("/api/v1/crawl/sources/does-not-exist-xyz/run")
    assert r.status_code == 404, f"{r.status_code}: {r.text[:300]}"
