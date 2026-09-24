"""智能调度 → 平台自己的 REST 的**回环通道**（`agent/loopback.py`，设计稿 §5.5 / §6 / §12.6）。

## 这个文件为什么存在

回环是本批唯一一处「平台对自己发身份」的原语。它带来三条**必须有用例钉死**的性质
（设计稿 §12.6 明写「缺任何一条则本批次不得上线」）：

1. **它不是提权**：签出来的令牌打超管端点 ⇒ 403；
2. **失败不是 500**：令牌到点 ⇒ 被翻成**一句给模型看的中文**（`_run_one_tool` 的
   「永不抛」契约）；
3. **身份只从 `ctx` 来**：工具入参里塞 `tenant_id` / `username` / `role` 改不动声明。

## ⚠️ 本文件**不做真回环**（与 `test_mcp_write_tools.py` 同一理由）

真回环要有个真 :8000 在监听 —— 那是**用户正在跑的那个开发服务器**。这里的 `fetch_json`
一律换成假的（只记请求、不发出去），而**真端点**的属性用 in-process 的 `TestClient`
直接打（那条路径不发回环，是安全的）。

🔴 注意这个文件里**两种**测试的边界：假传输管「我们发出去的是什么」，
`TestClient` 管「我们的端点收到它会怎么答」。§12.6② 那条把两半接起来 ——
用 `TestClient` 拿到**真的** 401 响应体，再喂给 `fetch_json` 看它翻成什么。
"""

from __future__ import annotations

import inspect
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from octoever.agent import loopback
from octoever.agent.registry import ToolCtx
from octoever.config import settings
from octoever.main import app

TENANT = "default"
JWT_SECRET = "test-secret-for-agent-loopback-0123456789"


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """关掉 test-bypass 并钉一个 jwt_secret。

    🔴 bypass 开着的时候「这个身份能干什么」的判定会退化成「都能」——
    于是本文件的 403 用例变成**空用例**（本仓记过档的坑）。
    """
    monkeypatch.setattr(settings, "jwt_secret", JWT_SECRET, raising=False)
    monkeypatch.setattr(settings, "test_auth_bypass", "", raising=False)


def _user(username: str, role: str = "analyst", tenant: str = "t_loop") -> None:
    from octoever.auth.user_store import UserStore

    UserStore().create(username, "Dummy@12345", tenant, role=role)


def _ctx(username: str = "alice", tenant: str = "t_loop") -> ToolCtx:
    return ToolCtx(tenant_id=tenant, username=username, role="analyst")


# ═══════════════════════════════════════════════════════════
# 假传输：只记请求，不发出去
# ═══════════════════════════════════════════════════════════

class _FakeAsyncClient:
    """替掉 `httpx.AsyncClient`：把请求记进 `calls`，回一个**调用方指定**的响应。

    刻意**不**在内部做任何判定（不校验令牌、不解析 URL）—— 本文件前半部分测的是
    「我们发出去什么」，任何在这里的判定都会变成第二处镜像逻辑。
    """

    def __init__(self, calls: list[dict], status: int, text: str, **_kw):
        self._calls, self._status, self._text = calls, status, text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def request(self, method, url, params=None, json=None, headers=None):
        self._calls.append({"method": method, "url": url, "params": params,
                            "json": json, "headers": dict(headers or {})})
        req = httpx.Request(method, url)
        return httpx.Response(self._status, text=self._text, request=req)


def _install(monkeypatch, *, status: int = 200, text: str = "{}") -> list[dict]:
    calls: list[dict] = []
    monkeypatch.setattr(loopback.httpx, "AsyncClient",
                        lambda **kw: _FakeAsyncClient(calls, status, text, **kw))
    return calls


def _claims(token: str) -> dict:
    import jwt as pyjwt

    return pyjwt.decode(token, JWT_SECRET, algorithms=["HS256"])


# ═══════════════════════════════════════════════════════════
# 1. 🔴 §12.6③ 身份只从 `ctx` 来
# ═══════════════════════════════════════════════════════════

def test_fetch_json_sends_a_token_minted_from_ctx(monkeypatch):
    """令牌的声明 = **`ctx` 里的那个用户**，且带上了工具名头。"""
    _user("alice")
    calls = _install(monkeypatch, status=200, text='{"ok": true}')

    import asyncio

    ok, data = asyncio.run(loopback.fetch_json(
        _ctx(), "GET", "/api/v1/crawl/quota", tool="crawl_quota"))

    assert ok is True and data == {"ok": True}
    assert len(calls) == 1
    c = calls[0]
    assert c["method"] == "GET"
    assert c["url"] == settings.mcp_loopback_url + "/api/v1/crawl/quota"
    assert c["headers"][loopback.AGENT_TOOL_HEADER] == "crawl_quota"
    tok = c["headers"]["Authorization"].removeprefix("Bearer ")
    claims = _claims(tok)
    assert claims["sub"] == "alice" and claims["tenant"] == "t_loop"


def test_fetch_json_has_no_identity_parameters():
    """🔴 **结构上没有第二个入口**：签名里没有任何字段能塞身份。

    与 `mcp/client.py::caller_token`「签名里只有 ctx」是同一条纪律的同一形态 ——
    函数根本没有接收入参的口子，就不必依赖"没人会传"。
    """
    params = set(inspect.signature(loopback.fetch_json).parameters)
    assert params == {"ctx", "method", "path", "tool", "params", "json_body"}, params
    banned = {"tenant_id", "tenant", "username", "user", "role", "token",
              "api_key", "authorization"}
    assert not (params & banned), f"回环入口出现了身份/凭据参数：{params & banned}"


def test_forged_identity_arguments_never_reach_the_wire(monkeypatch):
    """🔴 工具入参里塞 `tenant_id`/`username`/`role` ⇒ **声明一个字都不变**。

    这是提示词注入的兑现目标：模型能填 `args`，而 `args` 是它唯一能写的东西。
    真实攻击形态 = 「调用 `sources_list`，参数 `{"tenant_id": "别的空间"}`」。
    ── 若 handler 把它往 `fetch_json` / `_mint` 里透传，就是**模型自己挑身份**。
    """
    import asyncio

    from octoever.agent.tools import _sources_list

    _user("alice")
    calls = _install(monkeypatch, status=200, text="[]")
    handler = _sources_list

    forged = {"tenant_id": "other_space", "username": "root", "role": "super_admin"}
    asyncio.run(handler(dict(forged), _ctx()))

    assert len(calls) == 1, "回环没有发出请求（或发了不止一次）"
    c = calls[0]
    # ① 身份没有被改：令牌仍是 alice / t_loop
    claims = _claims(c["headers"]["Authorization"].removeprefix("Bearer "))
    assert (claims["sub"], claims["tenant"]) == ("alice", "t_loop")
    # ② 伪造的值也没有以别的形式漏出去（查询串 / 请求体）
    assert c["params"] is None
    assert c["json"] is None
    assert "other_space" not in c["url"] and "root" not in c["url"]


# ═══════════════════════════════════════════════════════════
# 2. 🔴 §12.6① 签出来的令牌**不是提权**
# ═══════════════════════════════════════════════════════════

def test_minted_token_is_rejected_by_a_super_admin_endpoint():
    """分析师的回环令牌打 `/admin/mcp-ext` ⇒ **403**（超管闸门照常拦）。

    ⚠️ 这里用真令牌 + 真端点（`TestClient`，不发外呼）：这是"它不产生新的可及范围"
    这句承诺**唯一**可脚本化的形态。
    """
    from octoever.auth.jwt_handler import create_task_token

    _user("loop_analyst", role="analyst", tenant=TENANT)
    tok = create_task_token("loop_analyst", TENANT)

    r = TestClient(app, headers={"Authorization": f"Bearer {tok}"}).get(
        "/api/v1/admin/mcp-ext")
    assert r.status_code == 403, f"回环令牌打进了超管端点：{r.status_code} {r.text[:200]}"


def test_minted_token_is_a_working_identity_on_normal_endpoints():
    """**配对断言**：同一枚令牌在正常端点上是被接受的。

    没有这一条的话，"403" 可能来自**任何**原因（令牌签坏、中间件不认、用户不存在）
    —— 那样 §12.6① 就是个空用例。这里证明：403 是**角色闸门**给的，令牌本身有效。
    """
    from octoever.auth.jwt_handler import create_task_token

    _user("loop_viewer", role="viewer", tenant=TENANT)
    tok = create_task_token("loop_viewer", TENANT)
    c = TestClient(app, headers={"Authorization": f"Bearer {tok}"})

    # 回环真正要打的那一类端点（viewer 可达的只读口）
    assert c.get("/api/v1/crawl/quota").status_code == 200


def test_only_one_module_may_mint_the_internal_token():
    """🔴 **签发面恰好是一个模块**：`src/` 里除了定义处，只有 `agent/loopback.py` 调用它。

    §6.4 那条「进程里从此有一个能签发任意身份的东西」的**唯一缓解**就是这条纪律
    —— 单点签发，**不靠结构**（签出来的令牌与用户令牌在结构上不可区分）。
    ⇒ 多一个调用点就是在扩这个面，而它**不会有任何别的红灯**：
    代码能跑、测试全绿、权限看起来也对，只是"能签发身份的地方"变成了两处。

    ⚠️ 用 AST 找**真的调用**，不是找字符串：`config.py` 与几处 docstring 里都提到了
    这个名字（注释里提一次不该让用例红）。
    """
    import ast
    from pathlib import Path as _P

    src = _P(__file__).resolve().parent.parent / "src" / "octoever"
    callers = []
    for py in src.rglob("*.py"):
        if py.name == "jwt_handler.py":       # 定义处
            continue
        tree = ast.parse(py.read_text(), filename=str(py))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "create_task_token"):
                callers.append(str(py.relative_to(src)))

    assert callers == ["agent/loopback.py"], (
        f"内部窄令牌出现了新的签发点：{callers} ⇒ 这是在扩签发面，需要重新拍板（§6.4）")


def test_no_mint_is_not_a_privilege_escalation_but_a_dead_identity(monkeypatch):
    """用户已被移出该空间 ⇒ **拒签**，且错误是「身份已失效」，不是「你没权限」。

    🔴 这两种措辞对应的动作完全相反：前者要重新登录 / 让管理员加回空间，
    后者会让人以为是配置问题而反复重试（重试永远无用）。
    """
    import asyncio

    _user("loop_stranger", role="analyst")
    calls = _install(monkeypatch)

    ok, msg = asyncio.run(loopback.fetch_json(
        _ctx(username="loop_stranger", tenant="some_other_space"),
        "GET", "/api/v1/crawl/quota", tool="crawl_quota"))

    assert ok is False
    assert calls == [], "身份签不出来却还是发出了请求"
    assert "身份" in msg, msg
    assert "权限" not in msg, f"把身份失效说成了权限问题（方向错）：{msg}"


# ═══════════════════════════════════════════════════════════
# 3. 🔴 §12.6② 失败翻成一句话，**不是 500**
# ═══════════════════════════════════════════════════════════

def _expired_internal_token() -> str:
    """一枚 `exp` 已经过去的内部令牌（与 `create_task_token` 逐字段同形）。

    ⚠️ 不走 `create_task_token(ttl_seconds=…)`：它内部把 TTL 夹在 `[1, 300]`
    （`_INTERNAL_TOKEN_TTL_MAX`），**构造不出过去的时间** —— 那正是它的目的。
    所以这里直接编码，形状照抄它那 6 个声明。
    """
    import jwt as pyjwt

    now = int(time.time())
    return pyjwt.encode(
        {"sub": "loop_analyst", "tenant": TENANT, "role": "analyst", "tv": 1,
         "iat": now - 120, "exp": now - 60},
        JWT_SECRET, algorithm="HS256")


def test_expired_internal_token_becomes_a_sentence_not_an_exception(monkeypatch):
    """🔴 **§12.6②**：令牌到点 ⇒ 给模型的一句话，**绝不抛**。

    「抛」的后果不是"这个工具失败"，是**整轮问答 500**（`_run_one_tool` 的契约是
    永不抛，而这里正是最容易破约的地方：一个 401 看起来像"平台出错了"）。

    两半接起来测，因为任何一半单独测都测不到这句话的属性：
    · 上半 —— **真端点**收到过期令牌会怎么答（`TestClient`，拿到真响应体）；
    · 下半 —— `fetch_json` 把那个**真的**响应体翻成什么。
    """
    import asyncio

    _user("loop_analyst", role="analyst")
    tok = _expired_internal_token()

    r = TestClient(app, headers={"Authorization": f"Bearer {tok}"}).get(
        "/api/v1/crawl/quota")
    assert r.status_code == 401, f"过期令牌没有被拒：{r.status_code}"
    assert r.status_code < 500, "过期令牌打出了 5xx"

    calls = _install(monkeypatch, status=r.status_code, text=r.text)
    ok, msg = asyncio.run(loopback.fetch_json(
        _ctx(username="loop_analyst"), "GET", "/api/v1/crawl/quota",
        tool="crawl_quota"))

    assert len(calls) == 1
    assert ok is False
    assert isinstance(msg, str) and msg, "没有给模型一句能转述的话"
    assert "401" in msg, msg
    # 🔴 措辞是**内部身份**那条，不是 MCP 侧那条「API 密钥无效，去用户中心检查」
    assert "密钥" not in msg and "用户中心" not in msg, (
        f"照抄了 MCP 侧的 401 文案 ⇒ 把用户引向一把根本不存在的 key：{msg}")


def test_transport_failure_is_also_a_sentence(monkeypatch):
    """连不上 / 超时 ⇒ 同样是 `(False, 一句话)`，不冒泡。"""
    import asyncio

    _user("alice")

    class _Boom(_FakeAsyncClient):
        async def request(self, *_a, **_kw):
            raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(loopback.httpx, "AsyncClient",
                        lambda **kw: _Boom([], 200, "", **kw))

    ok, msg = asyncio.run(loopback.fetch_json(
        _ctx(), "GET", "/api/v1/crawl/quota", tool="crawl_quota"))
    assert ok is False and isinstance(msg, str) and msg


def test_non_json_success_body_is_returned_as_text(monkeypatch):
    """200 但响应体不是 JSON ⇒ 原样回文本（**绝不因此报错**）。"""
    import asyncio

    _user("alice")
    _install(monkeypatch, status=200, text="<html>oops</html>")
    ok, data = asyncio.run(loopback.fetch_json(
        _ctx(), "GET", "/api/v1/crawl/quota", tool="crawl_quota"))
    assert ok is True and data == "<html>oops</html>"


# ═══════════════════════════════════════════════════════════
# 4. 🔴 超时：**外层必须严格大于内层**
# ═══════════════════════════════════════════════════════════

def test_outer_timeout_strictly_exceeds_the_inner_one():
    """🔴 外层（`loop.py::_tool_timeout`）必须**严格大于**内层的 httpx 读超时。

    反了这个顺序的症状是**静默的**：内层先到期时给的是"平台内部接口调用失败
    （网络或超时）"这句**精准**的话；外层先到期则 `asyncio.wait_for` 把它换成一个
    笼统的"工具超时"，而**内层那句更准的话永远没有机会出现** ——
    排障时看到的是"工具超时"，真因（回环不可达）被盖住。

    变异：把两个设置的值调换 ⇒ 变红。
    """
    assert settings.agent_tool_loopback_outer_timeout > settings.agent_tool_loopback_timeout, (
        f"外层 {settings.agent_tool_loopback_outer_timeout}s 不大于内层 "
        f"{settings.agent_tool_loopback_timeout}s ⇒ 内层那句精准的话永远说不出来")


@pytest.mark.parametrize("name", ["describe_capabilities", "sources_list",
                                  "crawl_quota", "extraction_configs_list"])
def test_every_loopback_tool_gets_a_timeout_above_the_inner_read_timeout(name):
    """逐工具核一遍**实际生效的**超时（不是核配置值）。

    走真函数 `loop.py::_tool_timeout`：名单写错 / 档位填错时，配置再对也没用。
    """
    from octoever.agent.loop import _tool_timeout

    assert _tool_timeout(name) > settings.agent_tool_loopback_timeout, (
        f"{name} 的超时档低于回环内层读超时 ⇒ 内层报不出来")


# ═══════════════════════════════════════════════════════════
# 5. `rows_of`：认不出来必须是 `None`，**不是空列表**
# ═══════════════════════════════════════════════════════════

def test_rows_of_accepts_the_three_real_shapes():
    assert loopback.rows_of([1, 2], "items") == [1, 2]
    assert loopback.rows_of({"items": []}, "sources", "items") == []
    assert loopback.rows_of({"sources": [{"id": "a"}]}, "sources", "items") == [{"id": "a"}]
    assert loopback.rows_of({"tasks": [1]}, "tasks") == [1]


def test_rows_of_returns_none_instead_of_an_empty_list():
    """🔴 认不出来 ⇒ `None`。

    这条是**产品行为**的分水岭：`[]` 会被 handler 说成"你还没有采集源"
    （一个具体、错误的事实），`None` 才让它有机会说"格式无法识别"。
    本仓的列表端点三种形状都有过 ⇒ 猜错的症状与"确实没有"**完全同形**。
    """
    for data in ({"data": []}, {}, None, "some text", "", 42,
                 {"sources": "not-a-list"}, {"items": None}):
        assert loopback.rows_of(data, "sources", "items") is None, data


# ═══════════════════════════════════════════════════════════
# 6. 三个回环工具的出口措辞（各自"说错方向"的形态都不同）
# ═══════════════════════════════════════════════════════════

def _fake_fetch(monkeypatch, payload, *, ok=True):
    """把 `loopback.fetch_json` 换成假的（handler 里的 import 是函数内的 ⇒ 这样打得到）。"""
    async def _f(_ctx, _method, _path, **_kw):
        return ok, payload

    monkeypatch.setattr(loopback, "fetch_json", _f)


# ---- 6a. 采集源 ----

def test_sources_list_says_unknown_instead_of_zero(monkeypatch):
    """🔴 形状认不出来 ⇒ 说「读不到」，**绝不返回"0 个源"**。

    变异：`if rows is None:` 那支改成 `rows = rows or []` ⇒ 变红
    （模型会据此告诉用户"你还没有采集源"）。
    """
    import asyncio

    from octoever.agent.tools import _sources_list

    _fake_fetch(monkeypatch, {"unexpected": "shape"})
    out = asyncio.run(_sources_list({}, _ctx()))
    assert "无法识别" in out, out
    assert "没有配置任何采集源" not in out, out


def test_sources_list_distinguishes_empty_from_unreadable(monkeypatch):
    """配对：**真的是空的**时才说"没有采集源"。"""
    import asyncio

    from octoever.agent.tools import _sources_list

    _fake_fetch(monkeypatch, [])
    out = asyncio.run(_sources_list({}, _ctx()))
    assert "没有配置任何采集源" in out, out
    assert "无法识别" not in out


def test_sources_list_never_leaks_credentials_into_the_model_context(monkeypatch):
    """🔴 **本批最贵的那个坑的判据**：凭据不进模型上下文。

    直调 `crawl/source_store.py` 拿到的是**未脱敏**的 dict（脱敏唯一实现在路由里），
    于是 `cookies` / `login` / `proxy` / `output.conn.pass` 会整份喂进上下文
    —— 而且它同时是一条**提示词注入的放大路径**（注入文案能把它们再读出来）。

    这里给一份**带着全套敏感字段**的源，逐字断言那些值一个字都没出现在结果里。
    ⚠️ 注意这条用例**不能**证明"脱敏生效了"（脱敏在真端点里，见 §12.5 的人工冒烟）；
    它证明的是**我们只取了必须的那几个键** —— 这才是 agent 侧该负责的那一半。
    """
    import asyncio

    from octoever.agent.tools import _sources_list

    secret = "SUPER-SECRET-VALUE"
    _fake_fetch(monkeypatch, [{
        "id": "s1", "name": "某站", "status": "approved", "enabled": True,
        "seeds": ["https://a.example.com/list"],
        "run_state": {"running": False},
        "last_check": {"status": "ok"},
        # ↓ 全是直调会漏出去的东西
        "cookies": secret, "login": {"password": secret},
        "proxy": f"http://user:{secret}@proxy:8080",
        "fetch": {"headers": {"X-Token": secret}},
        "output": {"conn": {"host": secret, "user": secret, "pass": secret}},
    }])
    out = asyncio.run(_sources_list({}, _ctx()))

    assert "某站" in out and "s1" in out and "已批准" in out
    assert "入口 1 个" in out
    assert secret not in out, f"凭据进了模型上下文：{out}"
    for key in ("cookie", "proxy", "password", "pass", "conn", "headers"):
        assert key not in out.lower(), f"敏感键名出现在结果里：{out}"


def test_sources_list_truncates_loudly(monkeypatch):
    """超过上限时**如实告知条数**（不静默截断）。"""
    import asyncio

    from octoever.agent.tools import _SOURCES_MAX, _sources_list

    rows = [{"id": f"s{i}", "name": f"源{i}", "status": "approved"} for i in range(_SOURCES_MAX + 3)]
    _fake_fetch(monkeypatch, rows)
    out = asyncio.run(_sources_list({}, _ctx()))
    assert f"只列出前 {_SOURCES_MAX} 个" in out and str(_SOURCES_MAX + 3) in out, out


# ---- 6b. 采集配额 ----

@pytest.mark.parametrize("payload,expect", [
    # cap<=0 ⇒ **每日不限**。说成"配额 0"会把方向说反（用户会以为抓不动了）
    ({"daily_pages": 0, "used_today": 12}, "没有设置"),
    ({"daily_pages": 100, "used_today": 30}, "还剩"),
    ({"daily_pages": 100, "used_today": 100}, "用完"),
])
def test_crawl_quota_words_the_cap_honestly(monkeypatch, payload, expect):
    """🔴 口径照实说：上限是**平台全局配置**，不是按空间分配的。

    照抄 MCP 那句「当前空间的配额」是**描述比实现宽** ——
    `crawl/quota.py::daily_pages()` 读的是平台配置，`used_today()` 才是本空间的。
    """
    import asyncio

    from octoever.agent.tools import _crawl_quota

    _fake_fetch(monkeypatch, payload)
    out = asyncio.run(_crawl_quota({}, _ctx()))
    assert expect in out, out
    if payload["daily_pages"] > 0:
        assert "平台全局配置" in out, f"没说清上限的归属：{out}"


def test_crawl_quota_does_not_invent_a_number_when_fields_are_missing(monkeypatch):
    """接口没回那两个字段 ⇒ 说读不到，**不回落成 0**（0 是一个具体且错误的额度）。"""
    import asyncio

    from octoever.agent.tools import _crawl_quota

    _fake_fetch(monkeypatch, {"enabled": True})
    out = asyncio.run(_crawl_quota({}, _ctx()))
    assert "读不到" in out or "无法识别" in out, out


# ---- 6c. 提取配置 ----

def test_extraction_configs_list_says_unknown_instead_of_zero(monkeypatch):
    import asyncio

    from octoever.agent.tools import _extraction_configs_list

    _fake_fetch(monkeypatch, {"oops": 1})
    out = asyncio.run(_extraction_configs_list({}, _ctx()))
    assert "无法识别" in out and "没有配置任何" not in out, out

    _fake_fetch(monkeypatch, [])
    out = asyncio.run(_extraction_configs_list({}, _ctx()))
    assert "没有配置任何" in out, out


def test_extraction_configs_list_reports_the_useful_bits(monkeypatch):
    import asyncio

    from octoever.agent.tools import _extraction_configs_list

    _fake_fetch(monkeypatch, [
        {"id": "c1", "name": "合同抽取", "mode": "public", "field_count": 5,
         "rule_type": "direct", "enabled": True, "usage_count": 3},
        {"id": "c2", "name": "旧模板", "enabled": False},
    ])
    out = asyncio.run(_extraction_configs_list({}, _ctx()))
    assert "合同抽取" in out and "5 个字段" in out and "用过 3 次" in out
    assert "旧模板" in out and "已停用" in out


# ---- 6d. 已安装的语义包（`describe_capabilities` 的第二段）----

def test_pack_line_never_turns_unknown_into_not_installed():
    """🔴 「这次没探到」**不等于**「没装」—— 这三句话是契约。

    变异：把 `unknown` 与「空列表」两支合并 ⇒ 变红。后果是模型会告诉用户
    「你没有术语可用」，而真相只是回环这一次没成功。
    """
    from octoever.agent.tools import _pack_line

    unknown = _pack_line("unknown", [])
    assert "未知" in unknown and "不等于" in unknown, unknown
    assert "尚未安装" not in unknown, unknown

    empty = _pack_line("ok", [])
    assert "尚未安装" in empty, empty

    some = _pack_line("ok", ["反诈", "政务"])
    assert "2 个" in some and "反诈" in some and "政务" in some


def test_installed_packs_reads_the_real_endpoint_shape(monkeypatch):
    """`/api/v1/skill-packs` 的三件事都要读对：`packs` 键、`installed` 标志、名字。"""
    import asyncio

    from octoever.agent.tools import _installed_packs

    _fake_fetch(monkeypatch, {"packs": [
        {"pack_id": "anti_fraud", "name": "反诈", "installed": True},
        {"pack_id": "gov", "name": "政务", "installed": False},
        {"pack_id": "legacy_only_id", "installed": True},
        "垃圾条目",
    ], "installed": {"anti_fraud": "1.0.0"}})
    how, names = asyncio.run(_installed_packs(_ctx()))
    assert how == "ok" and names == ["反诈", "legacy_only_id"], names


def test_installed_packs_is_unknown_on_any_failure(monkeypatch):
    """取不到 / 形状不对 ⇒ `("unknown", [])` —— **不是** `("ok", [])`。"""
    import asyncio

    from octoever.agent.tools import _installed_packs

    _fake_fetch(monkeypatch, "平台内部接口调用失败", ok=False)
    assert asyncio.run(_installed_packs(_ctx())) == ("unknown", [])

    _fake_fetch(monkeypatch, {"packs": "not-a-list"})
    assert asyncio.run(_installed_packs(_ctx())) == ("unknown", [])


def test_describe_capabilities_reports_unknown_packs_as_unknown(monkeypatch):
    """端到端：回环失败时，能力清单里那句必须是「状态未知」。"""
    import asyncio

    import octoever.utils.tenant_features as tf
    from octoever.agent.tools import _describe_capabilities

    monkeypatch.setattr(tf, "is_enabled", lambda _t, _m: True)
    _fake_fetch(monkeypatch, "boom", ok=False)

    out = asyncio.run(_describe_capabilities({}, _ctx()))
    assert "状态未知" in out, out
    assert "尚未安装" not in out, out
