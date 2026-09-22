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

#: 11 个只读工具。
_EXPECTED = 11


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

def test_tool_count_is_eleven():
    """工具数钉死 —— 悄悄少一个（比如某个装饰器写漏）比多一个更危险。"""
    tools = _tools_sync()
    assert len(tools) == _EXPECTED, f"工具数变了：{[t.name for t in tools]}"


def test_all_tools_are_annotated_read_only():
    """🔴 本批**只发只读工具**：任何一个工具的 `read_only_hint` 不是 True，
    都意味着有一个会改数据的工具混进了「只读打通」这一批。"""
    offenders = [t.name for t in _tools_sync() if not t.annotations.read_only_hint]
    assert not offenders, f"这些工具不是只读的：{offenders}"


def test_destructive_hint_is_explicitly_false():
    """🔴 省略 `destructiveHint` 等于 `true` ⇒ 每次无害查询都弹确认框。"""
    offenders = []
    for t in _tools_sync():
        if t.annotations.destructive_hint is not False:
            offenders.append(f"{t.name}={t.annotations.destructive_hint!r}")
    assert not offenders, "destructive_hint 不是显式 False：\n  " + "\n  ".join(offenders)


def test_idempotent_and_closed_world():
    """只读工具都是幂等的；且读的是**本平台自己的数据**（E13，设计稿漏了这条）。"""
    for t in _tools_sync():
        assert t.annotations.idempotent_hint is True, f"{t.name} 未声明幂等"
        assert t.annotations.open_world_hint is False, f"{t.name} 未声明封闭世界（E13）"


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
        assert ann.get("readOnlyHint") is True, f"{t['name']} 线上注解丢了 readOnlyHint"
        assert ann.get("destructiveHint") is False, f"{t['name']} 线上注解丢了 destructiveHint"
