"""③ 的工具注解与「发现面不按调用者过滤」。

**注解不是装饰。** 客户端（尤其带确认框的那些）会照 `destructiveHint` 决定要不要
弹窗、照 `readOnlyHint` 决定要不要缓存。而 MCP 规范里 `destructiveHint` **默认是
true** —— 省略它 = 每一次无害查询都弹一个「此操作可能造成破坏」的确认框。

**`tools/list` 必须对所有调用者逐字节相同。** 这是 §10.2 的结论：工具清单是**能力
形状**，不是租户数据。按角色裁剪清单有两个坏处：① 调用者换一把权限更低的 key 时，
模型手里那份「我知道能做什么」的认知突然失效；② 要裁剪就得在 MCP 层镜像一份角色
表，而那份表一定会跟 `require_permission` 走散。真正的裁剪发生在**调用时**
（回环到真端点，由 `require_module` / `require_permission` 说了算）。
"""

from __future__ import annotations

import json

import pytest

from octoever.auth.api_key_store import get_api_key_store
from octoever.auth.user_store import UserStore
from octoever.mcp.server import build_mcp_server

#: 现代（无状态）协议版本 —— 2026-07-28 起每个请求自带信封，没有 initialize 握手。
_PROTOCOL_VERSION = "2026-07-28"

#: 11 个只读工具 + 2 个写工具。
_EXPECTED = 13

#: 🔴 **逐工具**的注解期望：(read_only, destructive, idempotent, open_world)。
#:
#: **不写成「所有工具都 X」**。P0 时那样写是成立的 —— 因为那批 11 个全是只读 ——
#: 但那是一种「碰巧成立的普适断言」：加进第一个写工具就整条作废，而那时候最省事的
#: 修法往往是把断言放宽到「至少有一个是只读的」，于是它再也测不到东西。
#: 逐条写死，任何一个注解被改动都必须来改这张表。
#:
#: ⚠️ 这张表是**期望**不是**描述**：它由 `test_annotations_match_expectations` 比对，
#: 不是从被测对象里生成出来的（生成出来的表永远等于自身，测不出任何东西）。
_ANNOTATIONS: dict[str, tuple[bool, bool, bool, bool]] = {
    # ── 只读组（readOnly=True / destructive=False / idempotent=True / closedWorld）──
    "octoever_query": (True, False, True, False),
    "octoever_schema_describe": (True, False, True, False),
    "octoever_schema_preview": (True, False, True, False),
    "octoever_kb_list": (True, False, True, False),
    "octoever_kb_search": (True, False, True, False),
    "octoever_sources_list": (True, False, True, False),
    "octoever_crawl_status": (True, False, True, False),
    "octoever_crawl_quota": (True, False, True, False),
    "octoever_extraction_configs_list": (True, False, True, False),
    "octoever_extraction_status": (True, False, True, False),
    "octoever_describe_capabilities": (True, False, True, False),
    # ── 写组 ──
    # 采集：真实打第三方站点 + 不可撤销地烧配额 ⇒ destructive=True；
    # open_world=True（它真的与开放互联网交互）；
    # 🔴 幂等 = **False**（E22）：同源守卫只在「那一轮还在跑」时把重发挡成 409，
    # 且是拒绝而非复用 run ⇒ 隔一会儿再发**会真的起第二轮**。
    "octoever_crawl_run": (False, True, False, True),
    # 重建向量索引：派生数据、不改业务数据 ⇒ destructive=False；重复调终态相同 ⇒ 幂等。
    "octoever_schema_reindex": (False, False, True, False),
}

#: 写工具的集合。用来把「新增写工具」变成一件需要**显式**改测试的事。
_WRITE_TOOLS = {"octoever_crawl_run", "octoever_schema_reindex"}


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret",
                        "test-secret-for-mcp-annotations-0123456789", raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)


def _issue(username: str, role: str) -> str:
    if UserStore().get(username) is None:
        UserStore().create(username, "Dummy@12345", "default", role=role)
    _row, plain = get_api_key_store().generate(
        username=username, tenant_id="default", name="注解用例")
    return plain


def _tools_sync() -> list:
    import anyio
    return anyio.run(lambda: build_mcp_server().list_tools())


def _rpc(client, method: str, params: dict | None = None, rid: int = 1):
    """发一个符合 **2026-07-28 无状态信封**的 JSON-RPC 请求（E17）。

    缺 `params._meta` 里的保留键会被 SDK 判 400 —— 那是**协议要求**，不是我们的
    代码问题，所以夹具里必须带上，否则测不到我们真正想测的东西。
    """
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
    return client.post(
        "/mcp",
        json=body,
        headers={"mcp-protocol-version": _PROTOCOL_VERSION, "mcp-method": method},
    )


# ══ 1. 注解 ═══════════════════════════════════════════════════════════

def test_tool_count_is_thirteen():
    """工具数钉死 —— 悄悄少一个（比如某个装饰器写漏）比多一个更危险。"""
    tools = _tools_sync()
    assert len(tools) == _EXPECTED, f"工具数变了：{[t.name for t in tools]}"


def test_annotation_table_covers_exactly_the_shipped_tools():
    """🔴 期望表与线上工具**互为一体两面**：多一个工具就得多一行，少一个就多一行。

    没有这条的话，新加的工具可以完全不被注解测试覆盖 —— 而「新加的工具」
    恰恰是最可能把 `destructive_hint` 写漏的那个。
    """
    names = {t.name for t in _tools_sync()}
    assert names == set(_ANNOTATIONS), (
        f"期望表与线上工具对不上。\n"
        f"  只在线上：{sorted(names - set(_ANNOTATIONS))}\n"
        f"  只在表里：{sorted(set(_ANNOTATIONS) - names)}"
    )


def test_annotations_match_expectations():
    """逐工具比对四个注解位。任何一处改动都必须来改 `_ANNOTATIONS`。"""
    actual = {
        t.name: (t.annotations.read_only_hint, t.annotations.destructive_hint,
                 t.annotations.idempotent_hint, t.annotations.open_world_hint)
        for t in _tools_sync()
    }
    diff = [
        f"{n}: 期望 {_ANNOTATIONS[n]} 实际 {actual[n]}"
        for n in sorted(set(actual) & set(_ANNOTATIONS))
        if actual[n] != _ANNOTATIONS[n]
    ]
    assert not diff, "注解与期望表不符：\n  " + "\n  ".join(diff)


def test_destructive_hint_is_never_none():
    """🔴 省略 `destructiveHint` 等于 `true` ⇒ 每次无害查询都弹确认框。

    这条比上面那张表更宽：它不关心某工具该是什么值，只关心**没有一个工具是
    「没写」**（`None`）。表管「写对没有」，这条管「写了没有」。
    """
    offenders = [t.name for t in _tools_sync() if t.annotations.destructive_hint is None]
    assert not offenders, f"这些工具的 destructive_hint 没显式写：{offenders}"


def test_write_group_is_exactly_the_expected_two():
    """🔴 写组只能有这两个。

    `octoever_extraction_run` **是故意缺席的** —— `POST /extraction/tasks`
    实测没有幂等（每次调用造一个新任务行），在规范移除 SSE 续传之后，
    客户端重发就是 N 倍 LLM token。**这个用例就是那条决定的守卫**：
    谁照着设计稿 §6.1 的表把第三个写工具补上，这里当场红。
    """
    writes = {t.name for t in _tools_sync() if not t.annotations.read_only_hint}
    assert writes == _WRITE_TOOLS, (
        f"写工具集合变了：{sorted(writes)}。\n"
        f"新增写工具前请先确认它的底层端点**有幂等**（见 server.py 顶部 R5 那段）。"
    )


def test_only_crawl_run_carries_requires_user_interaction(mcp_client):
    """🔴 人工确认标记**只挂 `octoever_crawl_run`**，且必须过线。

    **为什么标准注解不够**：`ToolAnnotations` 四个位里没有「必须人工确认」这一维。
    `destructiveHint` 只说「会不会造成破坏」，客户端**可以**据此直接跳过确认。
    而爬虫要的是**无条件的人类在场**（防 agent 自主循环触发采集，§9 R6），
    所以走 Anthropic 专有扩展 —— 落在 `_meta` 里。

    两个失效方向都要防：
    - **少了它** ⇒ agent 可以自己把配额烧光（这条工具的破坏是不可撤销的）；
    - **多挂了它** ⇒ 每个非破坏工具都弹确认框，用户被训练成闭眼点确认，
      于是真该看的那一次也被忽略。

    验证的是**线上序列化后的形态**：请求方是 `tools/list` 的 HTTP 响应，
    键名是 `_meta`（带下划线）。本地对象上挂好了、线上被 SDK 丢掉，也是一种
    静默失效 —— 所以不能只 `list_tools()` 就完事。
    """
    with mcp_client(headers={"Authorization": f"Bearer {_issue('ann_meta', 'viewer')}"}) as c:
        r = _rpc(c, "tools/list")
    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    tools = (r.json().get("result") or {}).get("tools") or []

    flagged = {
        t["name"] for t in tools
        if (t.get("_meta") or {}).get("anthropic/requiresUserInteraction") is True
    }
    assert flagged == {"octoever_crawl_run"}, (
        f"人工确认标记该且只该挂在 octoever_crawl_run 上，实得 {sorted(flagged)}"
    )


def test_descriptions_never_pin_volatile_sets_as_enum():
    """🔴 §6.6：会变的集合**不许写成 `enum`**。

    `kb_id` / `datasource_id` / `source_id` 这类取值随租户数据变化的参数，一旦写成
    枚举就等于把「今天某个租户的数据」冻进工具契约 —— 明天新建一个知识库，
    模型手里的工具定义就过期了，而且**报的是参数非法**，看着像调用方写错了。
    """
    offenders = []
    for t in _tools_sync():
        for name, spec in (t.input_schema or {}).get("properties", {}).items():
            if "enum" in spec:
                offenders.append(f"{t.name}.{name}={spec['enum']}")
    assert not offenders, "工具参数里出现了枚举（会变的值不许冻结）：\n  " + "\n  ".join(offenders)


# ══ 2. 发现面不按调用者过滤（§10.2）══════════════════════════════════

@pytest.mark.parametrize("method", ["tools/list"])
def test_tools_list_is_identical_for_viewer_and_admin(mcp_client, method):
    """逐字节相同：一把 viewer key 和一把 admin key 看到**完全一样**的工具清单。

    注意这里 viewer 也能**调通** `/mcp` 本身 —— MCP 层不做角色判定，只读工具人人
    可用；能不能真正拿到数据由内层端点的 `require_permission` 决定。
    """
    viewer = _issue("ann_viewer", "viewer")
    admin = _issue("ann_admin", "admin")

    with mcp_client(headers={"Authorization": f"Bearer {viewer}"}) as c:
        rv = _rpc(c, method)
    with mcp_client(headers={"Authorization": f"Bearer {admin}"}) as c:
        ra = _rpc(c, method)

    assert rv.status_code == 200, f"viewer 的 {method} 失败（{rv.status_code}）：{rv.text[:300]}"
    assert ra.status_code == 200, f"admin 的 {method} 失败（{ra.status_code}）：{ra.text[:300]}"

    # 比 **序列化后的正文**，不是比解析结果：后者会把键序差异吞掉，而键序差异
    # 恰恰说明清单被重排过。
    assert _canonical(rv) == _canonical(ra), (
        "工具清单随调用者变了 —— §10.2 要求发现面不按角色过滤"
    )


def _canonical(resp) -> str:
    """取出 tools 数组并按 name 排序后序列化，忽略请求 id 之类的传输噪声。"""
    payload = resp.json()
    result = payload.get("result") or {}
    tools = result.get("tools") or []
    return json.dumps(sorted(tools, key=lambda t: t["name"]), ensure_ascii=False, sort_keys=True)


def test_tools_list_actually_returns_the_tools(mcp_client):
    """反向断言：上面那条比的是两份**内容**，若两边都是空清单也会「相同」。

    所以这里必须证明清单真的非空、且工具名对得上。
    """
    with mcp_client(headers={"Authorization": f"Bearer {_issue('ann_probe', 'viewer')}"}) as c:
        r = _rpc(c, "tools/list")

    assert r.status_code == 200, f"{r.status_code}: {r.text[:300]}"
    tools = (r.json().get("result") or {}).get("tools") or []
    names = {t["name"] for t in tools}

    assert len(names) == _EXPECTED, f"清单里的工具数不对：{sorted(names)}"
    assert names == {t.name for t in _tools_sync()}, "线上清单与本地构建的清单不一致"

    # 注解要**真的**过线（线上序列化成 camelCase）
    for t in tools:
        ann = t.get("annotations") or {}
        ro, de, idem, ow = _ANNOTATIONS[t["name"]]
        assert ann.get("readOnlyHint") is ro, f"{t['name']} 线上 readOnlyHint 不对：{ann}"
        assert ann.get("destructiveHint") is de, f"{t['name']} 线上 destructiveHint 不对：{ann}"
        assert ann.get("idempotentHint") is idem, f"{t['name']} 线上 idempotentHint 不对：{ann}"
        assert ann.get("openWorldHint") is ow, f"{t['name']} 线上 openWorldHint 不对：{ann}"
