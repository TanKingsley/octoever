"""能力包（⑥，界面名「能力包」）的**装配方向**：驱动是能力包，不是远端工具表。

⑤ 的装配是「遍历远端发现结果，一个个挂上」；⑥ 反转成「遍历**平台配置里的能力包**，
去远端发现结果里查它封装的那个工具」。这不是换个写法，是**语义变化**：

| | ⑤ | ⑥ |
|---|---|---|
| 远端**新增**一个工具 | 自动变成可调工具 | **不再自动**（要管理员封包） |
| 同一个工具两套规矩 | 表达不了 | ✅ 封两个包 |
| 工具名里的那一截 | 远端工具名 | **能力包 id**（合成包逐字等于远端名 ⇒ 老配置名字不变） |

本文件守的是**装配条件**（"什么情况下不挂"），安全属性优先：

· **五道闸门**：平台 `enabled` + 服务 `enabled` + 空间总开关 + 空间逐包**停用表**
  + 工具 `enabled` —— 本文件补的是**第四道**（空间逐包）。
  🔄 2026-10-01：原来还有第六道 `data_egress` 已表态，已随口径反转退役
  （见 `loader._tool_blockers` 的墓志）；
· **孤儿**（包指向的远端工具没了）⇒ 不挂，且**不影响同一台服务上的其它包**；
· **一个包配坏了只少这一个工具** —— 不是让整个空间的全部外部工具下线。

## 🔴 本文件最容易写成空用例的两处

① 空间侧闸门：`off=` 给了某一个包 ⇒ 断言必须是**「那个包不在、其它包还在」**。
只断言整个列表为空的话，"停用表被读回成白名单"（一个元素就全灭）也能过
—— 那个实现等于把本功能整个关掉。
② 逐包 try：必须**真的让某一个包抛异常**（本文件用 `make_post_process` 打桩），
只断言"坏包不在"同样是空用例 —— 那个包本来就可能因为别的原因不在。

## ⚠️ 夹具的默认值是**退化值**

`wired()` 默认给**空停用集 = 全开** —— 与生产"库里没这个键"的回落**完全同形**
⇒ 删掉夹具里那行 `monkeypatch.setattr`，只有显式传 `off=` 的那几条会红
（本文件第 2 节的用例**天然就是那个 canary**，不用另加）。
"""

from __future__ import annotations

import time

import pytest

from octoever.mcp_ext import loader

SEP = "mcp__"


def _server(sid="srv", *, url="https://mcp.example.com/mcp", tools=None,
            skills=None, enabled=True):
    s = {"id": sid, "url": url, "enabled": enabled,
         "tools": tools if tools is not None else {}, "crypt_failed": False, "headers": {}}
    if skills is not None:
        s["skills"] = skills
    return s


def _pack(skill_id="a", tool="q", *, enabled=True, name="", description="", **kw):
    return {"id": skill_id, "tool": tool, "enabled": enabled,
            "name": name, "description": description, **kw}


def _tool(name="q", *, description="远端说明", **kw):
    return {"name": name, "description": description,
            "schema": kw.pop("schema", {"type": "object"}),
            "readonly": kw.pop("readonly", True)}


#: 工具级的"显式同意"（准入层，⑥ 一个字没改）。
_OK = {"enabled": True, "data_egress": "none"}


@pytest.fixture
def wired(monkeypatch):
    """把装配路径的外部依赖换成可控的（同 `test_mcp_ext_adapter.py` 的那只，多一个 `off`）。

    `off=None`（默认）⇒ 「本空间**一个包都没停用**」= 全开（停用表的缺键语义）。
    要测空间侧那道闸门时显式传一个集合 —— 而**必须**同时断言
    "停用的那个不在、没停的那个还在"，否则「闸门恒为关」或「一个元素就全灭」都能过
    （见模块 docstring）。
    """
    import octoever.mcp_ext.config_store as cs

    def _wire(servers, *, off=None, enabled=True, tenant_on=True):
        cfg = {"enabled": enabled, "internal_host_allowlist": [], "servers": servers}
        monkeypatch.setattr(cs, "load_config", lambda **kw: cfg)
        monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _t: tenant_on)
        # 🔴 走**模块级名字**（`loader.mcp_ext_disabled_skills`）—— 生产代码也必须这么调，
        # 写成全限定的 `tenant_mcp_ext.mcp_ext_disabled_skills(...)` 时 monkeypatch 打不中，
        # 于是这些用例会去读真库（拿到空集合 = 全开）而**仍然是绿的**。
        monkeypatch.setattr(loader, "mcp_ext_disabled_skills",
                            lambda _t: frozenset(off or ()))
        return cfg

    return _wire


def _seed(sid, tools):
    loader._CACHE[sid] = loader._Entry(tools=list(tools), expire_at=time.monotonic() + 60)


@pytest.fixture(autouse=True)
def _clean():
    loader.invalidate()
    yield
    loader.invalidate()


def _names():
    return sorted(s.name for s in loader.external_specs("t", None))


# ═══════════════════════════════════════════════════════════
# 1. 1:N —— 本层的核心动机
# ═══════════════════════════════════════════════════════════

def test_one_remote_tool_wrapped_into_two_skills(wired):
    """🔴 同一个远端工具封装成**两个**能力包 ⇒ 两个独立工具，名字互不撞。

    这是"装配驱动反转"最直观的证据：⑤ 的实现里一个远端工具**只能**产出一个 spec
    （名字就是 `mcp__<sid>__<远端名>`），1:N 在那套结构里**根本表达不出来**。
    变异：装配循环改回「遍历 `entry.tools`」⇒ 这里只出一个 spec ⇒ 红。
    """
    wired([_server(tools={"q": _OK},
                   skills=[_pack("law_search", tool="q", name="查法条", description="查中国法律法规"),
                           _pack("case_search", tool="q", name="查判例", description="查司法判例")])])
    _seed("srv", [_tool("q")])

    specs = {s.name: s for s in loader.external_specs("t", None)}
    assert set(specs) == {"mcp__srv__law_search__q", "mcp__srv__case_search__q"}
    # 两个包各自的说明**不串味**：模型就是靠这个决定用哪个
    # （描述是外部工具**唯一**的发现面，见 registry.py）。
    assert "中国法律法规" in specs["mcp__srv__law_search__q"].description
    assert "司法判例" in specs["mcp__srv__case_search__q"].description
    # 🔴 两个包封的是**同一个**远端工具 `q` ⇒ 名字的第 3 段一模一样，
    # 区分它们的只剩**第 2 段（包 id）**与描述。这正是"第 2 段必须是包 id"的理由。
    assert "q" in specs["mcp__srv__law_search__q"].description


def test_two_skills_on_two_servers_do_not_collide(wired):
    """不同服务上的同名能力包 id ⇒ 靠 `server_id` 前缀隔离（与 ⑤ 同款命名空间）。"""
    wired([_server(sid="a", tools={"q": _OK}, skills=[_pack("x", tool="q")]),
           _server(sid="b", tools={"q": _OK}, skills=[_pack("x", tool="q")])])
    _seed("a", [_tool("q")])
    _seed("b", [_tool("q")])
    assert _names() == ["mcp__a__x__q", "mcp__b__x__q"]


# ═══════════════════════════════════════════════════════════
# 2. 空间侧逐包**停用表**（第四道闸门）—— **必须逐包判，不是全局开关**
# ═══════════════════════════════════════════════════════════

def test_space_gate_is_per_skill_not_all_or_nothing(wired):
    """🔴 空间只停用了其中一个包 ⇒ **只有那个不挂，其余照挂**。

    （⑥ 翻转前这条断言的是反过来的 `["mcp__srv__a__q"]`；翻转后同一个场景的正确结果
    是 `["mcp__srv__b__r"]` —— 这正是"停用表 vs 白名单"可执行的那一处差别。）

    变异：把 `skill_key(...) in space_disabled` 那行摘掉 ⇒ 断言红；
    写成 `not in`（把停用表读回成白名单）⇒ 断言红；
    改成"只要 `space_disabled` 非空就一个都不挂" ⇒ 断言红。
    """
    wired([_server(tools={"q": _OK, "r": _OK},
                   skills=[_pack("a", tool="q"), _pack("b", tool="r")])],
          off={"srv/a"})
    _seed("srv", [_tool("q"), _tool("r")])
    assert _names() == ["mcp__srv__b__r"], "停用的那个没停掉，或一停就全灭"


def test_space_disabled_everything_means_nothing(wired):
    """🔴 把平台可用的包**全部**停用 ⇒ 一个都不挂（`mcp_ext.disabled_skills` 的极端值）。

    这是 `empty_toolset_reason` 第三支**唯一**能触发的方式
    （翻转前那一支由"缺键 = 关"的升级悬崖触发，现在没有那个悬崖了）
    —— 用户可见的症状仍是"什么都没有"，所以那一支仍然必须存在，
    只是文案从"一个包都没启用"改成了"把全部能力包都停用了"
    （见 `test_agent_tools.py`）。

    变异：把 `loader.py` 里 `if skill_key(...) in space_disabled: continue` 那行摘掉 ⇒ 红。
    """
    wired([_server(tools={"q": _OK, "r": _OK},
                   skills=[_pack("a", tool="q"), _pack("b", tool="r")])],
          off={"srv/a", "srv/b"})
    _seed("srv", [_tool("q"), _tool("r")])
    assert _names() == []


def test_space_disabling_nothing_is_not_disabling_everything(wired):
    """🔴 **缺省即全开**：`off=None`（库里根本没这个键的形态）⇒ 全部包照挂。

    这一条是翻转本身的证据。翻转前 `space_keys` 缺省 = 空 ⇒ **零个包**
    （升级悬崖）；翻转后同一个缺省 = **全部包**。谁把停用表改回白名单，
    这条与 `test_space_gate_is_per_skill_not_all_or_nothing` 会一起红。

    ⚠️ 它同时是 `wired` 夹具的 canary 之一（夹具默认值与生产回落值同形）。
    """
    wired([_server(tools={"q": _OK, "r": _OK},
                   skills=[_pack("a", tool="q"), _pack("b", tool="r")])])
    _seed("srv", [_tool("q"), _tool("r")])
    assert _names() == ["mcp__srv__a__q", "mcp__srv__b__r"]


def test_space_key_is_server_scoped(wired):
    """🔴 键里有 `server_id`：停用 `a/q` 不能把 `b/q` 也停掉。

    变异：`skill_key` 只用 skill_id（丢掉 server_id）⇒ 本用例断言红
    （`b/q` 会一起消失）。
    这是"两个服务各有同名工具"时的越权面，不是命名美观问题：
    空间管理员停用 A 服务上的工具，不该连带停掉 B 服务上同名的那个。
    """
    wired([_server(sid="a", tools={"q": _OK}, skills=[_pack("q", tool="q")]),
           _server(sid="b", tools={"q": _OK}, skills=[_pack("q", tool="q")])],
          off={"a/q"})
    _seed("a", [_tool("q")])
    _seed("b", [_tool("q")])
    assert _names() == ["mcp__b__q__q"]


def test_pack_own_switch(wired):
    """包自己的 `enabled`（第五道闸门的一层）：关掉的包不装配，同服务的别的包照挂。"""
    wired([_server(tools={"q": _OK, "r": _OK},
                   skills=[_pack("a", tool="q"),
                           _pack("b", tool="r", enabled=False)])])
    _seed("srv", [_tool("q"), _tool("r")])
    assert _names() == ["mcp__srv__a__q"]


# ═══════════════════════════════════════════════════════════
# 3. 准入层**一个字没改**：能力包不是绕开工具级声明的后门
# ═══════════════════════════════════════════════════════════

def test_skill_does_not_bypass_tool_level_consent(wired):
    """🔴 封了包 ≠ 可以装配：工具级的**勾了启用**仍然逐条要过。

    为什么值得一条用例：能力包看起来是"更高层、更具体"的配置，很自然会被当成
    **替代**工具行那一堆开关（设计稿 §3.1 初稿就是这么想的 —— 见 M1 的教训：
    "更高层"的配置一旦能让底层那道安全声明消失，它就是一条 fail-open 通道）。

    🔄 **2026-10-01 口径反转后本条的夹具翻了个面**：前身用的是"勾了启用但没表态出境"
    （靠 `data_egress` 那道闸门打红）—— 那一支已退役，用它就恒绿了。
    ⇒ 现在改用 `enabled: False` 来证**同一个性质**：包封上了，工具级不点头**照样装不上**。
    ⛔ 别因为"出境那条没了"就把这条用例删掉 —— 它守的是"**包不是后门**"，
    这道性质与是哪一条工具级判据无关。

    变异：把 `_tool_blockers` 里 `if tcfg.get("enabled") is not True` 那一支摘掉 ⇒ 红
    （`tests/test_mcp_ext_catalog.py` 的 B6 就是这条）。
    """
    wired([_server(tools={"q": {"enabled": False}},           # 工具级没点头
                   skills=[_pack("a", tool="q")])])
    _seed("srv", [_tool("q")])
    assert _names() == [], "工具级没勾启用，封了包却装上了"


def test_skill_on_a_tool_with_no_platform_entry_is_dropped(wired):
    """服务配置里**没有** `tools[远端名]` 这一段 ⇒ 不装配。

    这不是"多余的一层"：`tools[名]` 就是那六道闸门里的准入声明所在处
    —— 远端发现出一个**新**工具时，它**不会**自动出现在 `tools` 里，
    所以哪怕管理员已经封了包，也要先在工具行上勾启用、表了态才生效。
    """
    wired([_server(tools={}, skills=[_pack("a", tool="q")])])
    _seed("srv", [_tool("q")])
    assert _names() == []


def test_disabled_server_and_platform_still_win(wired):
    """服务级 / 平台级开关**仍然优先于能力包**（能力包不能把它们顶开）。"""
    pack = [_pack("a", tool="q")]
    _seed("srv", [_tool("q")])

    wired([_server(tools={"q": _OK}, skills=pack, enabled=False)])
    assert _names() == []

    wired([_server(tools={"q": _OK}, skills=pack)], enabled=False)
    assert _names() == []

    wired([_server(tools={"q": _OK}, skills=pack)], tenant_on=False)
    assert _names() == []


# ═══════════════════════════════════════════════════════════
# 4. 孤儿：远端没这个工具 ⇒ 不挂，**且不连累同服务的其它包**
# ═══════════════════════════════════════════════════════════

def test_orphan_skill_is_not_assembled(wired):
    """包指向的远端工具在发现结果里没有 ⇒ 跳过它（不是报错、不是挂个空壳）。"""
    wired([_server(tools={"q": _OK, "gone": _OK},
                   skills=[_pack("a", tool="q"), _pack("b", tool="gone")])])
    _seed("srv", [_tool("q")])                       # 远端只有 q 了
    assert _names() == ["mcp__srv__a__q"], "孤儿包被装配了，或它把同服务的其它包一起带走了"


def test_orphan_does_not_look_like_a_model_facing_error(wired):
    """🔴 孤儿**不是**"调用时报错"—— 而是**压根没有这个工具**。

    这个区别是安全方向的：一个"装配上了、一调用就报错"的孤儿，会让模型在
    **每一轮**都试一次（浪费预算，且它会拿错误文本去猜），而管理员看到的
    只是"模型总在胡说"。所以这里断言的是**名字集合**，不是"调用失败"。
    """
    wired([_server(tools={"gone": _OK}, skills=[_pack("b", tool="gone")])])
    _seed("srv", [_tool("q")])
    assert _names() == []


# ═══════════════════════════════════════════════════════════
# 5. 逐包隔离：一个包配坏了**只少这一个工具**
# ═══════════════════════════════════════════════════════════

def test_a_broken_skill_only_drops_that_skill(wired, monkeypatch):
    """🔴 某个包在装配期抛异常 ⇒ 只跳过它，**同一空间的其它外部工具照常可用**。

    ⚠️ 为什么这条不是空用例：本用例**真的**让 `bad` 那个包抛
    （打桩 `postproc.make_post_process`，它在循环体内、被 try 罩着）。
    只断言"坏包不在结果里"是**无效**的 —— 那个包本来就可能因为别的原因不在。
    变异：把循环体内那个 try 挪到**循环外**（或去掉）⇒ 整个空间的工具全没了 ⇒ 红。
    ⚠️ 也正因为有这一层，`_describe` / `make_pre_check` 之类"包装期"的实现
    可以放心地不做自身兜底：一处配错 = 一个工具消失，不是一屋子工具消失。
    """
    import octoever.mcp_ext.postproc as postproc

    real = postproc.make_post_process

    def _boom(skill):
        if skill["id"] == "bad":
            raise RuntimeError("模拟配坏了的包")
        return real(skill)

    monkeypatch.setattr(loader.postproc, "make_post_process", _boom)
    wired([_server(tools={"q": _OK, "r": _OK},
                   skills=[_pack("bad", tool="q"), _pack("good", tool="r")])])
    _seed("srv", [_tool("q"), _tool("r")])
    assert _names() == ["mcp__srv__good__r"]


# ═══════════════════════════════════════════════════════════
# 6. 描述：能力包写的 > 远端给的，**但不写也不拒装**
# ═══════════════════════════════════════════════════════════

def test_description_prefers_skill_and_falls_back_to_remote(wired):
    """🔴 包没写说明 ⇒ **回落远端**，不是拒绝装配。

    拿"管理员有没有写文案"当准入门槛是错的 —— 与 ⑤ D24 那条同源
    （当时也差点拿"远端有没有声明只读"当准入条件）。少写文案的代价应该是
    "描述不好"，不是"这个工具用不了"。
    """
    wired([_server(tools={"q": _OK, "r": _OK},
                   skills=[_pack("a", tool="q", name="查法条", description="包写的说明"),
                           _pack("b", tool="r")])])       # 完全没写文案
    _seed("srv", [_tool("q", description="远端说明"), _tool("r", description="远端说明")])
    by = {s.name: s for s in loader.external_specs("t", None)}
    assert "包写的说明" in by["mcp__srv__a__q"].description
    assert "远端说明" in by["mcp__srv__b__r"].description
    # 头部**恒**回显服务 id 与远端工具名 —— 批 15 之后名字里**已经都有**了，
    # 但描述是模型**唯一**能读到的长文本（`registry.py`），所以两边都要给。
    assert "srv" in by["mcp__srv__b__r"].description and "r" in by["mcp__srv__b__r"].description


def test_both_empty_falls_back_to_a_sentence_not_none(wired):
    """两边都没写 ⇒ 兜底句（而不是空描述 —— 空描述让模型完全无从判断）。"""
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q")])])
    _seed("srv", [_tool("q", description="")])
    desc = loader.external_specs("t", None)[0].description
    assert desc.strip() and desc != "mcp__srv__a__q"


def test_output_is_marked_untrusted(wired):
    """外部工具的返回**恒**打不可信标（与只读标记无关：只读说的是"对方不改数据"，
    与"对方返回的内容能不能信"是两件事）。"""
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q")])])
    _seed("srv", [_tool("q")])
    assert loader.external_specs("t", None)[0].untrusted_output is True


# ═══════════════════════════════════════════════════════════
# 7. 说明的**长度上限**：每个字付两次、每一轮都付（见 config.py 的成本账）
# ═══════════════════════════════════════════════════════════

_HEAD = "【外部工具：srv / q】"


def _solo(wired, monkeypatch, *, limit, remote="", pack=None, pack_name=""):
    """装**一个**包，返回它的 `ToolSpec.description`（上限夹到 `limit`）。"""
    from octoever.config import settings

    monkeypatch.setattr(settings, "mcp_ext_description_max", limit)
    wired([_server(tools={"q": _OK},
                   skills=[_pack("a", tool="q", name=pack_name,
                                 description=(pack if pack is not None else ""))])])
    _seed("srv", [_tool("q", description=remote)])
    return loader.external_specs("t", None)[0].description


def test_long_remote_description_is_capped_to_the_configured_limit(wired, monkeypatch):
    """🔴 说明是唯一发现面 ⇒ 它**同时**进 schema 与目录，**每个字符付两次**，且每轮都付。

    断言长度**恰好**等于配置的上限（不是"变短了"）：只断言"变短"的话，
    把上限写成硬编码、配置项被无视的实现照样能过 —— 那条配置存在的意义正是
    不同部署能自己调（远端话多/话少差别极大）。

    变异：`_cap_desc` 里直接 `return body` ⇒ 红。
    """
    desc = _solo(wired, monkeypatch, limit=100, remote="甲" * 5000)
    assert desc == _HEAD + "甲" * 100 + loader._DESC_CUT, desc[:50]


def test_head_survives_truncation(wired, monkeypatch):
    """🔴 截断**只作用于 body**：头部（`server_id / 远端名 / 能力包名`）必须完整保留。

    ⑥ 起工具名是**能力包 id**、远端名不再出现在名字里 ⇒ 头部是排障时唯一能把
    「模型调的是哪个包」对上远端那一屏的线索。截断它是**用可观测性换 token**。

    变异：把 `f"{head}{_cap_desc(body)}"` 改成对整个 `head + body` 截断 ⇒ 红。

    🔴 断言必须**精确到字符数**，不能只写「以 head 开头 + 有截断标记」——
    头部（本例 19 字符）短于上限时，"连头一起截"的实现**照样满足那两条**
    （实测：那样写就是一条空用例，变异跑不红）。
    """
    desc = _solo(wired, monkeypatch, limit=80, remote="甲" * 3000,
                 pack="乙" * 3000, pack_name="查法条")
    assert desc == _HEAD + "「查法条」" + "乙" * 80 + loader._DESC_CUT, desc[:60]


def test_pack_written_description_is_capped_too(wired, monkeypatch):
    """能力包写的说明**同样**受限。

    优先级是「能力包写的 > 远端给的」（见 §6），但**优先级不是免检通道**：
    管理员在输入框里写 3000 字，与远端写 3000 字，对每轮成本是**同一件事** ——
    而且它比远端那份更该被夹住，因为它没有天然上限（远端至少还有个 `tools/list` 的规模）。

    变异：给能力包那一支开后门（`if _packed := (skill or {}).get("description"): return f"{head}{_packed}"`
    —— "管理员自己写的，可信"）⇒ 红。
    """
    desc = _solo(wired, monkeypatch, limit=100, remote="远端说明",
                 pack="乙" * 5000)
    assert desc == _HEAD + "乙" * 100 + loader._DESC_CUT, desc[:50]


def test_exactly_at_the_limit_is_not_marked_as_truncated(wired, monkeypatch):
    """边界：恰好等于上限 ⇒ **不**加截断标记。

    这条不是凑数：标记是给模型的信号（"这段说明不完整"），
    在不该出现的地方出现会让模型怀疑一段**完整**的说明 —— 而它正是选工具的依据。
    """
    desc = _solo(wired, monkeypatch, limit=100, remote="甲" * 100)
    assert desc == _HEAD + "甲" * 100, desc[:50]
    assert loader._DESC_CUT not in desc


def test_zero_means_the_floor_not_unlimited(wired, monkeypatch):
    """⛔ 本文件别处用 `0 = 不限`（如每日配额），这条**刻意相反**：0 走 80 的下限。

    上限存在的意义就是堵一个**静默的**成本口子（无红灯）⇒ 允许用 0 关掉它，
    等于把这个口子原样还回去。方向与配额那条相反是**有意的**，不是不一致。

    变异：`max(80, int(...))` 改成 `int(...)`（0 即不限）⇒ 红。
    """
    desc = _solo(wired, monkeypatch, limit=0, remote="甲" * 500)
    assert loader._DESC_CUT in desc
    assert len(desc) == len(_HEAD) + 80 + len(loader._DESC_CUT), len(desc)


def test_catalog_line_reuses_the_same_capped_text(wired, monkeypatch):
    """运行时目录那一行与 `bind_tools` 的 schema 用的是**同一个** `spec.description`
    ⇒ 截断一次、两边同时生效。

    🔴 这条钉的是那个**耦合**（就是"每个字付两次"那笔账的落点）：哪天有人在目录侧
    另取一份原始说明，就变成"schema 截了、目录没截" —— 白截，且**不会红**。

    🆕 2026-10-06 🔴 **这个耦合只在回退档里成立。** `settings.agent_catalog_brief`
    已翻成 `True` ⇒ 默认档**只列名字、一个字描述都不抄**，"两边同一份截断"在那里是
    **空条件**（描述压根不进目录）。所以要**显式传 `False`** 才测得到这个耦合；
    反过来，默认档要钉的是「描述**不在**目录里」—— 哪天有人"顺手"把描述加回去，
    省下的那 2166 token 会**静默**长回来（目录与 schema 又是一模一样两份、无红灯）。

    变异：让目录侧取 `tool.get("description")` 原值（或在 `_describe` 之外再拼一遍）⇒ 红。
    """
    from octoever.agent.loop import _tool_catalog

    limit = 100
    _solo(wired, monkeypatch, limit=limit, remote="甲" * 5000)
    spec = loader.external_specs("t", None)[0]

    # 🔴 回退档：显式 `False`。⛔ 别写 `_tool_catalog([spec])`（那是默认档，见上）。
    cat = _tool_catalog([spec], False)
    assert "甲" * limit in cat            # 上限之内的部分在
    assert loader._DESC_CUT in cat        # 而且**带着**截断标记（模型要知道它不完整）
    assert "甲" * (limit + 1) not in cat  # 超出的部分两处都没漏出去

    # 🔴 瘦身档：名字照旧在，描述**一个字节都不许在**（那是本档唯一省下的东西）。
    lean = _tool_catalog([spec], True)
    assert spec.name in lean, "瘦身档把名字砍了 —— 工具会在模型的「世界观」里消失"
    assert "甲" not in lean, "瘦身档又把描述抄回来了 ⇒ 2166 token/次 的收益静默还回去了"
