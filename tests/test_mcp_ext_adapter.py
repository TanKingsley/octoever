"""远端工具 → `ToolSpec` 的适配（⑤）：**装配条件是白名单，缺一条就不挂**。

本文件守的是「什么情况下**不**装配」——这是安全属性，不是功能：
· 远端没说只读（或注解缺失/畸形）⇒ 不挂（fail-closed）；
· 管理员没勾启用 ⇒ 不挂（工具级只有**这一条**；🔄 2026-10-01 起 `data_egress` 只是声明）；
· 名字 / schema 畸形 ⇒ 单条跳过（不是让 `bind_tools` 炸）。

## 🔴 本文件最重要的一条：只读判定必须用**真的 SDK 对象**验

`ToolAnnotations` 的字段是 **snake_case**（`read_only_hint`），camelCase 只是
**构造期的校验别名**，用属性读不出来。⇒ 一个写 `getattr(ann, "readOnlyHint", None)`
的实现**不报错、恒为 None**，结果是"所有远端工具永远不是只读 ⇒ 一个都装配不上"，
而管理员只看到一句"没有可用的工具"。
`test_read_only_hint_real_sdk_shape` 用真对象钉死；用 `SimpleNamespace` 造的假对象
**测不出这个错**（因为假对象是照着你写错的那个名字造的）。
"""

from __future__ import annotations

import time

import pytest

from octoever.mcp_ext import loader


def _server(sid="srv", *, url="https://mcp.example.com/mcp", tools=None, enabled=True):
    return {"id": sid, "url": url, "enabled": enabled, "tools": tools or {},
            "crypt_failed": False, "headers": {}}


def _tool(name="fetch_page", *, description="取一个页面", schema=None, readonly=True):
    """**发现缓存**里的一条（已适配过的纯数据 dict）。"""
    return {"name": name, "description": description,
            "schema": schema if schema is not None else {"type": "object"},
            "readonly": readonly}


#: 「没传 schema」与「传了 schema=None」是两件事 —— 后者正是要测的畸形输入之一。
_UNSET = object()


def _remote(name="fetch_page", *, description="取一个页面", schema=_UNSET, readonly=True):
    """造一个**属性式**的远端工具对象 —— 真的 SDK `Tool` 也是属性式的。

    ⚠️ **别用 dict 冒充**：`_adapt_tool` 读的是属性（`getattr(t, "name")`），
    传 dict 会让每条都走进"名字不合法 ⇒ 跳过"的分支 ——
    表现是**一堆本该通过的用例全红**（好在是红；反向的坑是全部静默跳过却全绿）。
    """
    from types import SimpleNamespace

    return SimpleNamespace(
        name=name, description=description,
        input_schema={"type": "object"} if schema is _UNSET else schema,
        annotations=SimpleNamespace(read_only_hint=True) if readonly else None,
    )


@pytest.fixture
def wired(monkeypatch):
    """把装配路径的四处外部依赖换成可控的：平台配置 / 租户开关 / 空间停用表 / 发现缓存。

    🔴 **`mcp_ext_disabled_skills` 必须一起 patch**（⑥ 加的空间侧逐能力包闸门）。
    它是**停用表**：默认值取**空集 = 全开** —— 保持既有用例的原意（它们测的是
    **平台侧**那几道闸门，不是空间侧这道）。

    🔴🔴 **这个默认值是"退化值"**：空集既是夹具默认值、也是生产读库失败的回落值、
    还是"库里根本没写这个键"的常态 ⇒ **把上面那行 `monkeypatch.setattr` 整个删掉，
    本文件其余用例仍然全绿**（翻转前不是这样：旧夹具的默认值要真算一遍 `skills_of`）。
    ⇒ 用 `test_wired_space_gate_are_live`（本文件末尾）显式传一个**非空**停用集来兜底，
    那是唯一会因此变红的地方。**别把这里改成非空默认值** —— 那会让本文件几十个
    测平台侧闸门的用例一起被空间侧噪声污染。
    """
    import octoever.mcp_ext.config_store as cs

    def _wire(servers, *, allow=(), enabled=True, tenant_on=True, off=None):
        cfg = {"enabled": enabled, "internal_host_allowlist": list(allow),
               "servers": servers}
        monkeypatch.setattr(cs, "load_config", lambda **kw: cfg)
        monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _tid: tenant_on)
        # 🔴 走**模块级名字**（`loader.mcp_ext_disabled_skills`）—— 生产代码也必须这么调，
        # 写成全限定的 `tenant_mcp_ext.mcp_ext_disabled_skills(...)` 时 monkeypatch 打不中。
        monkeypatch.setattr(loader, "mcp_ext_disabled_skills",
                            lambda _tid: frozenset(off or ()))
        return cfg

    return _wire


def _seed_cache(sid, tools, *, fresh=True):
    loader._CACHE[sid] = loader._Entry(
        tools=list(tools), expire_at=time.monotonic() + (60 if fresh else -1))


@pytest.fixture(autouse=True)
def _clear_cache():
    loader.invalidate()
    yield
    loader.invalidate()


# ═══════════════════════════════════════════════════════════
# 只读判定（fail-closed）
# ═══════════════════════════════════════════════════════════

def test_read_only_hint_real_sdk_shape():
    """🔴 **用真的 SDK 对象**验只读判定（否则测不出 camelCase 字段名那个坑）。"""
    from mcp_types import Tool, ToolAnnotations

    def _annot(**kw):
        return Tool(name="t", inputSchema={"type": "object"},
                    annotations=ToolAnnotations(**kw))

    assert loader._adapt_tool(_annot(readOnlyHint=True))["readonly"] is True
    # 注解在、但没说只读 ⇒ 非只读（MCP 的语义默认就是"有副作用"）
    assert loader._adapt_tool(_annot())["readonly"] is False
    # 显式声明破坏性 ⇒ 即使还写了只读，也**加严**成非只读
    assert loader._adapt_tool(_annot(readOnlyHint=True, destructiveHint=True))["readonly"] is False
    # 注解整个缺失（历史 server）⇒ 非只读
    assert loader._adapt_tool(
        Tool(name="t", inputSchema={"type": "object"}))["readonly"] is False


def test_read_only_hint_accepts_plain_dict():
    """裸 dict 形式的注解也认（不同 SDK 版本 / 手工构造），**语义不变**：非字面 True 就是假。"""
    assert loader._hint_is_true({"read_only_hint": True}, "read_only_hint") is True
    assert loader._hint_is_true({"readOnlyHint": True}, "read_only_hint") is True
    assert loader._hint_is_true({"read_only_hint": "true"}, "read_only_hint") is False
    assert loader._hint_is_true({"read_only_hint": 1}, "read_only_hint") is False
    assert loader._hint_is_true(None, "read_only_hint") is False


def test_non_readonly_tool_IS_assembled_because_readonly_is_not_a_gate(wired):
    """🔴 **D24：只读不再是装配条件。** 非只读的远端工具**照样装**。

    这条用例与它上一版**结论正好相反**（原来断言 `== []`），翻转的理由：

    - `readOnlyHint` 是**对方自己填的**，声明 `true` 零信息量（想被调用的服务都会写）
      ⇒ 拿它当准入挡不住任何恶意方，只挡住"忘了写注解"的正经服务。实测 Arcade 官方
      demo 的 `annotations` 整个是 `None` ⇒ 一个工具都装不上，功能等于不存在。
    - 真正的风险面是**数据出境**，由「管理员逐工具勾启用」管住 —— 🔄 2026-10-01 起
      口径（`data_egress`）**退出了准入层**，它今天是一句声明，不是闸门
      （见 `loader._tool_blockers` 的墓志）；上面这条翻转与那条翻转**是同一族论证**：
      "对方自己填的标签"不构成准入，能构成准入的是**管理员显式点头**。

    ⚠️ 这条**必须是端到端的**（走 `external_specs` 而不是只看 `_adapt_tool`）：
    只读闸门有**两处**——适配器里那处、以及 `agent/tools.py::build_tools` 末尾
    `[s for s in specs if s.readonly]` 那处。只摘一处的话，这里照样绿，
    而实际装配路径上一个工具都不会出现（那正是这个 bug 最初的表现）。

    变异：把任一处闸门加回去 ⇒ 变红。
    """
    wired([_server(tools={"danger": {"enabled": True, "data_egress": "business"}})])
    _seed_cache("srv", [_tool(name="danger", readonly=False)])
    specs = loader.external_specs("t", None)
    assert [s.name for s in specs] == ["mcp__srv__danger__danger"]
    assert specs[0].readonly is False, "如实回显（对方没说只读）—— 但不再是装配条件"


def test_side_effect_survives_into_the_tool_spec(wired):
    """🔴 三态要**一路传到 `ToolSpec`** —— 能力清单（`GET /agent/tools`）就靠它。

    `readonly=False` 单独一个布尔区分不出「对方标为可写」和「对方什么都没说」，
    所以 `side_effect` 不能只活在探针的返回里：装配出的那条 spec 也得带着它，
    否则前端只能退回两态（D24 落地时的原话：这是唯一剩下的一处措辞不一致）。
    """
    wired([_server(tools={"a": {"enabled": True, "data_egress": "none"},
                          "b": {"enabled": True, "data_egress": "none"}})])
    _seed_cache("srv", [_tool(name="a", readonly=False),
                        {**_tool(name="b", readonly=False), "side_effect": "write"}])
    by = {s.name: s for s in loader.external_specs("t", None)}
    assert by["mcp__srv__a__a"].side_effect == "unknown", "没表态就是 unknown，别替它说 write"
    assert by["mcp__srv__b__b"].side_effect == "write"


def test_side_effect_fallback_never_invents_a_write():
    """`_side_effect` 的回落分支只服务**手工构造/历史缓存**，且**绝不无中生有**。

    🔴 判据是"不许把 `unknown` 抬成 `write`"：`write` 是对方**逆着自己利益**说的
    唯一一句话 ⇒ 值得单独提醒；凭空造一个出来，等于把这条提醒变成噪音，
    真出现时也没人看了。

    变异：把回落写成 `"write" if not readonly else "read"` ⇒ 第一条断言变红。
    """
    assert loader._side_effect({"readonly": False}) == "unknown"
    assert loader._side_effect({"readonly": True}) == "read"
    # 显式给了三态就照抄（连"现值不在三态里"这种脏数据也要按未知处理，不能照抄）
    assert loader._side_effect({"readonly": False, "side_effect": "write"}) == "write"
    assert loader._side_effect({"readonly": False, "side_effect": "??"}) == "unknown"


def test_build_tools_keeps_the_gate_for_builtins_only(monkeypatch):
    """🔴 `build_tools` 里那道只读筛**只作用于内置工具**，外部工具从筛子外面过（D24）。

    这条钉的是**筛子的作用域**，两侧都要有判别力：

    - 内置的非只读项 ⇒ **被拦**（§3.4 那道闸门留着）；
    - 外部的非只读项 ⇒ **不被拦**（若筛子包住了全部，这条会红 —— 而那正是
      "管理员全勾了、工具一个都不挂"的原样复现）。

    变异：把 `return [s for s in specs if s.readonly] + _external_specs(...)`
    写回 `specs = builtins + external; return [s for s in specs if s.readonly]` ⇒ 红。
    """
    from octoever.agent import tools as agent_tools
    from octoever.agent.registry import ToolSpec

    async def _h(_args, _ctx):
        return ""

    def _spec(name, readonly):
        return ToolSpec(name=name, description="d", input_schema={"type": "object"},
                        readonly=readonly, handler=_h)

    monkeypatch.setitem(agent_tools.__dict__, "SQL_QUERY", _spec("builtin_rw", False))
    monkeypatch.setitem(agent_tools.__dict__, "KB_SEARCH", _spec("builtin_ro", True))
    monkeypatch.setitem(agent_tools.__dict__, "KB_LIST", _spec("builtin_ro2", True))
    monkeypatch.setattr(agent_tools, "_external_specs",
                        lambda _t, _c: [_spec("mcp__x__write", False)])
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _t: {"nl2sql": True})

    names = [s.name for s in agent_tools.build_tools("t", None)]
    assert "builtin_ro" in names and "builtin_ro2" in names
    assert "builtin_rw" not in names, "内置工具的非只读项必须仍然被拦（§3.4）"
    assert "mcp__x__write" in names, "外部工具不该被只读筛拦下（D24）"


# ═══════════════════════════════════════════════════════════
# 命名
# ═══════════════════════════════════════════════════════════

def test_tool_name_is_namespaced(wired):
    """名字 = `mcp__<server_id>__<remote_name>`。**server_id 由管理员定**，不由远端决定。"""
    wired([_server(sid="legal", tools={"q": {"enabled": True, "data_egress": "none"}})])
    _seed_cache("legal", [_tool(name="q")])
    specs = loader.external_specs("t", None)
    assert [s.name for s in specs] == ["mcp__legal__q__q"]
    assert specs[0].readonly is True
    assert specs[0].untrusted_output is True, "外部返回值必须交给循环层包不可信块"
    assert specs[0].pre_check is not None, "外部工具必须带面 2 的入参闸门"


def test_two_servers_same_remote_name_do_not_collide(wired):
    """两个 server 有同名工具 ⇒ 靠前缀隔离，互不覆盖（这是命名空间设计的全部意义）。"""
    wired([_server(sid="a", tools={"q": {"enabled": True, "data_egress": "none"}}),
           _server(sid="b", tools={"q": {"enabled": True, "data_egress": "none"}})])
    _seed_cache("a", [_tool(name="q")])
    _seed_cache("b", [_tool(name="q")])
    names = sorted(s.name for s in loader.external_specs("t", None))
    assert names == ["mcp__a__q__q", "mcp__b__q__q"]


@pytest.mark.parametrize("bad", ["has space", "有中文", "a" * 80, "", "semi;colon"])
def test_malformed_remote_tool_name_skipped(bad):
    """远端名字不合法 ⇒ **跳过这一条**（+ WARNING），不是让整批装配失败。"""
    assert loader._adapt_tool(_remote(name=bad)) is None


def test_overlong_final_name_skipped():
    """长度按**最终名字**算（含 server_id）—— 24 位 id + 40 位工具名拼出来就超 64 了。"""
    assert loader._adapt_tool(_remote(name="t" * 40), "s" * 24) is None
    assert loader._adapt_tool(_remote(name="t" * 10), "s" * 24) is not None


@pytest.mark.parametrize("schema", [
    None, {}, {"type": ""}, "not-a-dict", {"properties": {}},
])
def test_malformed_schema_skipped(schema):
    """schema 畸形 ⇒ 跳过（畸形 schema 会让 `bind_tools` / 各家网关炸，且不是我们该猜的东西）。"""
    assert loader._adapt_tool(_remote(name="ok", schema=schema)) is None


def test_external_ref_schema_skipped():
    """含**外部** `$ref` 的 schema 跳过（解析会被拖到我们控制不了的地方）。
    只指向自身 `#/...` 的 `$ref` 是正常的，要放行。"""
    external = {"type": "object", "properties": {"a": {"$ref": "https://evil.com/s.json"}}}
    assert loader._adapt_tool(_remote(name="ok", schema=external)) is None
    internal = {"type": "object", "properties": {"a": {"$ref": "#/definitions/x"}},
                "definitions": {"x": {"type": "string"}}}
    assert loader._adapt_tool(_remote(name="ok", schema=internal)) is not None


# ═══════════════════════════════════════════════════════════
# 装配条件（逐条 fail-closed）
# ═══════════════════════════════════════════════════════════

def test_tool_gate_is_enabled_only(wired):
    """🔴 工具级「显式同意」= **勾了启用**，仅此一条（2026-10-01 口径反转）。

    ## 前身与它为什么翻转

    前身叫 `test_tool_needs_explicit_consent`，判据是"勾了启用 **+** 声明了数据出境口径"。
    **退役理由**见 `loader._tool_blockers` 的墓志：那一支只判成员资格，而 `none` 与
    `business` **都放行** ⇒ 拦不住任何东西，只是逼管理员逐工具点一下下拉。

    🔴 **别把这条读成"数据出境不用管了"**：`data_egress` 仍在（下拉、导出、探针指纹都在），
    只是**降级成一句声明** —— 缺键按 `business` 记（`config_store._norm_tool`）。
    设计稿 §5.5 那条顾虑（运行时判不出模型往参数里塞什么）**没有被推翻**，
    被推翻的是"用一道空闸门来表达它"这个做法。

    🔴 **夹具三项刻意摆成只有 `enabled` 能改变结论**：a 表了态且勾了、b 缺键但勾了、
    c 表了态但没勾。⇒ 谁把闸门加回来，b 当场红；谁把 `enabled` 那支去掉，c 当场红。

    变异：`tests/test_mcp_ext_catalog.py` 的 **B7⁺**（把 `egress_unset` 加回 `_tool_blockers`）⇒ 红。
    """
    _seed_cache("srv", [_tool(name="a"), _tool(name="b"), _tool(name="c")])
    wired([_server(tools={
        "a": {"enabled": True, "data_egress": "business"},   # ✅ 勾了 + 表了态
        "b": {"enabled": True},                              # ✅ 勾了，**缺 `data_egress`** ⇒ 也装
        "c": {"enabled": False, "data_egress": "business"},   # ✗ 没勾启用 ⇒ 唯一被拦的
    })])
    assert [s.name for s in loader.external_specs("t", None)] == ["mcp__srv__a__a", "mcp__srv__b__b"]


def test_server_and_platform_switches(wired):
    """平台总开关 / server 开关 / 租户开关 **三道**，任一为关都不装配。"""
    tools = {"q": {"enabled": True, "data_egress": "none"}}
    _seed_cache("srv", [_tool(name="q")])

    wired([_server(tools=tools)], enabled=False)          # 平台关
    assert loader.external_specs("t", None) == []

    wired([_server(tools=tools, enabled=False)])          # server 关
    assert loader.external_specs("t", None) == []

    wired([_server(tools=tools)], tenant_on=False)        # 租户没开通
    assert loader.external_specs("t", None) == []

    wired([_server(tools=tools)])                         # 三道全开
    assert [s.name for s in loader.external_specs("t", None)] == ["mcp__srv__q__q"]


def test_wired_space_gate_is_live(wired):
    """🔴 **夹具自检**：`off=` 真的被装配路径读到了（第四道闸门存在）。

    为什么单独要这一条：本夹具的**默认值与生产回落值相同**（空停用集 = 全开，
    见 `wired` 的 docstring）⇒ 把夹具里那行 `monkeypatch.setattr` 整个删掉，
    本文件其余用例**仍然全绿**。这条是唯一会因此变红的地方。

    变异（两种都会红）：删掉夹具里那行 setattr；把 `loader.py` 里
    `if skill_key(...) in space_disabled: continue` 摘掉。
    """
    _seed_cache("srv", [_tool(name="q"), _tool(name="r")])
    wired([_server(tools={"q": {"enabled": True, "data_egress": "none"},
                          "r": {"enabled": True, "data_egress": "none"}})],
          off={"srv/q"})
    # 🔴 断言的是「**只**少这一个」：写成 `== []` 的话，"一个元素就全灭"
    # （把停用表读成白名单）也能过。
    assert [s.name for s in loader.external_specs("t", None)] == ["mcp__srv__r__r"]


def test_crypt_failed_server_not_assembled(wired):
    """🔴 凭据解不开 ⇒ **整个 server 不装配**（fail-closed）。

    拿半个头（或当空头）去连第三方 = 用错误的身份去调，比不调更糟。

    ⚠️ 注意这里的做法：先用一个**新鲜的好缓存**证明它本来会被装配，
    再跑真实 `refresh()`（不 stub —— stub 掉就等于没测这条），然后断言装配不到。
    变异：把 `crypt_failed` 那条分支删掉 ⇒ refresh 会去连（这里连不上，用一个不可能连通的地址）
    ⇒ 也会进失败分支 —— 所以本用例真正的判别力在**断言刷新后不再使用旧缓存**。
    """
    import asyncio

    tools = {"q": {"enabled": True, "data_egress": "none"}}
    srv = _server(tools=tools)
    wired([srv])
    _seed_cache("srv", [_tool(name="q")])
    assert [s.name for s in loader.external_specs("t", None)] == ["mcp__srv__q__q"]

    srv["crypt_failed"] = True
    errors = asyncio.run(loader.refresh())
    assert errors and "凭据" in errors["srv"], errors
    assert loader.external_specs("t", None) == [], "解密失败后仍在用陈旧缓存装配"


# ═══════════════════════════════════════════════════════════
# 结果格式化（只有 TextContent 进上下文）
# ═══════════════════════════════════════════════════════════

def test_only_text_content_enters_context():
    """🔴 只有 `TextContent` 进模型上下文。

    二进制块（Image/Audio/EmbeddedResource/ResourceLink）塞进 prompt 既爆上下文
    又是注入面 ⇒ 只回一句"未纳入上下文"。
    变异：把 `if btype == "text"` 改成"什么都拼进去" ⇒ 变红。
    """
    from mcp_types import CallToolResult, ImageContent, TextContent

    text, is_err = loader._format_result(CallToolResult(content=[
        TextContent(type="text", text="正文"), ImageContent(type="image", data="aGk=", mimeType="image/png"),
    ]))
    assert "正文" in text and "未纳入上下文" in text
    assert "aGk=" not in text, "二进制内容泄进了模型上下文"
    assert is_err is False


def test_is_error_is_read_explicitly():
    """🔴 必须**显式读 `is_error`**，不能"有 content 就算成功"。

    否则远端业务错误会被当成正常结果，模型会拿它当数据结论。
    变异：忽略 `is_error` ⇒ 变红。
    """
    from mcp_types import CallToolResult, TextContent

    _text, is_err = loader._format_result(CallToolResult(
        content=[TextContent(type="text", text="城市不存在")], isError=True))
    assert is_err is True


def test_structured_content_preferred_and_serialized():
    from mcp_types import CallToolResult

    text, is_err = loader._format_result(CallToolResult(
        content=[], structured_content={"n": 1}, isError=False))
    assert '"n": 1' in text and is_err is False


def test_input_required_is_reported_honestly():
    """🔴 新一代协议里"远端要求先回答问题"是**正常返回**（`InputRequiredResult`），
    不是错误。不处理它的话会读成"成功返回空结果"，而事实是它**从未执行**。
    """
    from mcp_types import InputRequiredResult

    text, is_err = loader._format_result(
        InputRequiredResult(input_requests={}, request_state="s"))
    assert is_err is True
    assert "未产生任何结果" in text or "不支持" in text


def test_empty_result_still_says_something():
    from mcp_types import CallToolResult

    text, is_err = loader._format_result(CallToolResult(content=[]))
    assert text and is_err is False


def test_description_carries_server_namespace():
    """`description` 是外部工具**唯一的发现面** ⇒ 必须带上 server 名（模型要能说清来源）。"""
    d = loader._describe("legal", {"name": "q", "description": "查法条"})
    assert "legal" in d and "查法条" in d
    # 远端没给说明时也要有一句（不能是空字符串 —— 模型会完全无视这个工具）
    assert loader._describe("legal", {"name": "q", "description": ""}).strip()
