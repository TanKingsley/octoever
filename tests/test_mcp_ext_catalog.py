"""左栏「外部能力包」目录（`loader.configurable_external`）—— 恒定源 + 反漂移。

本文件存在的**唯一理由**是这个特性只有一条护栏：

    🔴 `装配出来的外部工具集合` == `目录里 blocked_by 空且 space_disabled 为假 的集合`

没有它，「界面说能装、装配说不能」这类漂移**没有任何红灯**（`agent/tools.py::
space_toggleable` 的 docstring 点的正是这一族）。所以第 1 节是头条，
其余用例每条都写成"改哪一行会红"。

⚠️ 与 `test_mcp_ext_skill_adapter.py` 的分工：那边守**装配条件**（什么情况下不挂），
这边守**目录投影**（界面看到的那些行、以及"装不上是因为哪一层"）。
两边共用同一个 `wired` 夹具 —— 目录的判据必须是装配的**同一个** `_pack_blockers`，
各写一份夹具反而会把这条前提藏起来。
"""

from __future__ import annotations

import time

import pytest

from octoever.mcp_ext import loader


#: 变异的目标文件（下面全是三元组，共用这一个）。
MUTATION_TARGET = "src/octoever/mcp_ext/loader.py"

# 变异清单（本批 = 左栏「外部能力包」目录 + 装配判据）：tests/test_mcp_ext_catalog.py
# 跑法：`.venv/bin/python scripts/mutate.py tests/test_mcp_ext_catalog.py`
# 🔴 原文必须在目标文件里**恰好出现一次**（`count(old) == 1`）—— 装置会拒掉不唯一的锚。
#    这正是 `false-green-test-traps` 第 21 条：改到别处的同一段文本，红了却被读成本条有效。
MUTATIONS = [
    ('B1 tenant_off 支去掉',
     '    if not tenant_on:\n        out.append("tenant_off")\n',
     ''),
    ('B2 platform_off 支去掉',
     '    if not cfg_on:\n        out.append("platform_off")\n',
     ''),
    ('B3 server_off 支去掉',
     '    if not server.get("enabled"):\n        out.append("server_off")\n',
     ''),
    ('B4 skill_off 支去掉',
     '    if not skill.get("enabled"):\n        out.append("skill_off")\n',
     ''),
    ('B5 space_disabled 支去掉',
     '    if skill_key(server["id"], skill["id"]) in space_disabled:\n        out.append("space_disabled")\n',
     ''),
    ('B6 tool_off 支去掉（在 _tool_blockers 里）',
     '    if tcfg.get("enabled") is not True:\n        out.append("tool_off")\n',
     ''),
    # 🪦 B7 退役（2026-10-01）：原文是
    #    ('B7 egress_unset 支去掉',
    #     '    if tcfg.get("data_egress") not in DATA_EGRESS:\n        out.append("egress_unset")\n', '')
    #    口径反转后 `_tool_blockers` 里**再也没有那一支**，锚点会 `anchorError`（不是"没红"）。
    #    ⛔ 别照旧抄回来。**它守的性质没有跟着退役**，只是反过来了：今天要守的是
    #    「⛔ 别把闸门加回来」⇒ 由下面这条 B7⁺ 承担（同槽位、同目标文件，总数不变）。
    # ⚠️ 装置只会报**第一条**红的用例。本条实测先红的是 `test_catalog_matches_assembler`
    #    （它排得靠前），`test_egress_key_is_not_a_gate` 也会红 —— 两条都在守同一件事。
    ('B7⁺ egress 重新变回闸门（catalog 里两条断言都会红）',
     '    out: list[str] = []\n    if tcfg.get("enabled") is not True:\n        out.append("tool_off")\n    return out\n',
     '    out: list[str] = []\n    if tcfg.get("enabled") is not True:\n        out.append("tool_off")\n'
     # ⚠️ 字面量元组而**不是** `DATA_EGRESS`：那个名字已随闸门一起从 loader.py 删掉，
     #    写它只会让变异体抛 `NameError` ⇒ 变成"装置崩了"而不是"判据红了"。
     '    if tcfg.get("data_egress") not in ("none", "business"):\n        out.append("egress_unset")\n'
     '    return out\n'),
    # ⚠️ 替换串用 `t`（**不**用 `skill["tool"]`）：批 15 起这个守卫住在
    #    `_per_tool_blockers` 的逐工具循环里，而 1:N 的包**没有** `tool` 这个键
    #    ⇒ 写 `skill["tool"]` 会 KeyError，被目录那层 `except` 吞成"平台一个包都没有"
    #    ⇒ 变异体变成"装置崩了"而不是"判据红了"（本仓最爱犯的那类假红）。
    ('B8 orphan 去掉三态守卫（冷缓存也报 orphan）',
     '        if remote_ready and t not in (by_remote or {}):',
     '        if t not in (by_remote or {}):'),
    ('B9 orphan_unknown 支去掉（冷缓存静默判成可装）',
     '    if not remote_ready:\n        out.append("orphan_unknown")\n',
     ''),
    ('B10 前两段对调（tenant_off / platform_off 互换）',
     '    if not tenant_on:\n        out.append("tenant_off")\n    if not cfg_on:\n        out.append("platform_off")\n',
     '    if not cfg_on:\n        out.append("platform_off")\n    if not tenant_on:\n        out.append("tenant_off")\n'),
    ('B11 装配侧不再看 space_disabled（装配与目录就此分家）',
     '                        by_remote=by_remote, space_disabled=space_disabled,\n                        remote_ready=True,',
     '                        by_remote=by_remote, space_disabled=(),\n                        remote_ready=True,'),
    ('B12 目录把 blocked_by 恒清空',
     '                    "blocked_by": blocked,',
     '                    "blocked_by": [],'),
    ('B13 目录的 space_disabled 恒假',
     '                    "space_disabled": key in space_disabled,',
     '                    "space_disabled": False,'),
    ('B14 目录不再画平台侧停用的包（照 build_tools 的 specs 取名单的老毛病）',
     '                blocked = _pack_blockers(',
     '                if sk.get("enabled") is False:\n                    continue\n                blocked = _pack_blockers('),
    ('B15 陈旧停用键那一段整个去掉（管理员再无清除入口）',
     '        for key in sorted(space_disabled - platform_keys):',
     '        for key in sorted(()):'),
    ('B16 fail-quiet 守卫**套在整个循环外面**（行消失 —— 我第一版写错的样子）',
     '        trust_gone = bool(cfg["servers"])\n        for key in sorted(space_disabled - platform_keys):',
     '        trust_gone = bool(cfg["servers"])\n        for key in (sorted(space_disabled - platform_keys)\n                    if cfg["servers"] else []):'),
    ('B17 去掉 fail-quiet（平台零服务也断言 pack_gone）',
     '"blocked_by": ["pack_gone" if trust_gone else "pack_gone_unknown"],',
     '"blocked_by": ["pack_gone"],'),
    ('B18 读面改成解密（load_config() 默认解密）',
     '    try:\n        cfg = config_store.load_config(decrypt=False)\n        # 🔴 全局两层**照实读**（不早退）',
     '    try:\n        cfg = config_store.load_config()\n        # 🔴 全局两层**照实读**（不早退）'),
    ('B19 目录行里带上 url（泄露地址）',
     '                    "space_disabled": key in space_disabled,',
     '                    "space_disabled": key in space_disabled,\n                    "url": s.get("url"),'),
    ('B20 目录不再吞异常（左栏读炸就拖垮对话屏）',
     'logger.warning(f"[mcp_ext] 投影外部能力包目录失败: {e}")\n        return []',
     'logger.warning(f"[mcp_ext] 投影外部能力包目录失败: {e}")\n        raise'),
    # 🔄 2026-10-01（陈旧缓存批）：目录侧"远端清单可用"退回 `fresh()`
    # ⇒ 与装配侧分家 ⇒ 屏上「左栏说这个包装不上、右栏它就在清单里」。
    # 判据是本文件的三态用例 ②（过期但成功过的条目必须 `blocked_by == []` 且照挂）。
    ('B21 目录的 remote_ready 退回 `fresh()`（与装配侧分家）',
     '            remote_ready = entry is not None and entry.usable()',
     '            remote_ready = entry is not None and entry.fresh()'),

    # ═══ 🆕 批 15（15b）：部分工具坏了 —— 三面各守一条 ══════════════════════════
    # 这三条刻意**各打一个面**（装配面 / 目录的 assemblable / 上报面）：
    # 只守其中一两个的话，另外那面怎么改都是绿的，而症状在界面上（"装不上" /
    # "少了几个没说明"）—— 那正是本仓最贵的一类失效。
    ('B22 部分坏不再上报（界面看不见少了哪几个）',
     '    elif any(per_tool_codes):\n',
     '    elif False:\n'),
    # ⚠️ 换成 `if (_pack_blockers(`（而不是 `if _pack_blockers(`）：
    #    括号要配平，否则变异体是语法错 ⇒ 判成"装置崩了"。
    ('B23 装配闸门不过 `_fatal()`（部分坏 ⇒ 整包跳过，好的工具一起没了）',
     '                    if _fatal(_pack_blockers(',
     '                    if (_pack_blockers('),
    ('B24 `assemblable` 判 `blocked_by` 空不空（装得上的包显示成装不上）',
     '                    "assemblable": not _fatal(blocked),',
     '                    "assemblable": not blocked,'),
]

#: 工具级的"显式同意"（准入层）。**别 inline 写字面量**：它与
#: `test_mcp_ext_skill_adapter._OK` 是同一份口径，改了要一起改。
_OK = {"enabled": True, "data_egress": "none"}


@pytest.fixture
def wired(monkeypatch):
    """同 `test_mcp_ext_skill_adapter.py::wired`（那边有完整交代），独立一份避免跨文件耦合。"""
    import octoever.mcp_ext.config_store as cs

    def _wire(servers, *, off=None, enabled=True, tenant_on=True):
        cfg = {"enabled": enabled, "internal_host_allowlist": [], "servers": servers}
        monkeypatch.setattr(cs, "load_config", lambda **kw: cfg)
        monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _t: tenant_on)
        monkeypatch.setattr(loader, "mcp_ext_disabled_skills",
                            lambda _t: frozenset(off or ()))
        return cfg

    return _wire


@pytest.fixture(autouse=True)
def _clean():
    loader.invalidate()
    yield
    loader.invalidate()


def _server(sid="srv", *, url="https://mcp.example.com/mcp", tools=None,
            skills=None, enabled=True):
    s = {"id": sid, "url": url, "enabled": enabled,
         "tools": tools if tools is not None else {}, "crypt_failed": False, "headers": {}}
    if skills is not None:
        s["skills"] = skills
    return s


def _pack(skill_id="a", tool="q", *, enabled=True, name="", **kw):
    """**旧形状**（单项 `tool`）—— 本文件刻意继续用它：1:1 的存量配置走的正是兼容读
    那条路（`_norm_skill_tools`），整份旧用例因此顺带当了兼容读的回归网。"""
    return {"id": skill_id, "tool": tool, "enabled": enabled, "name": name, **kw}


def _pack_multi(skill_id, *tools, enabled=True, name=""):
    """🆕 批 15：**新形状**（`tools` 数组，一个包 N 个工具）。"""
    return {"id": skill_id, "tools": list(tools), "enabled": enabled, "name": name}


def _tool(name="q", **kw):
    return {"name": name, "description": kw.pop("description", "远端说明"),
            "schema": kw.pop("schema", {"type": "object"}),
            "readonly": kw.pop("readonly", True)}


def _seed(sid, tools, *, expire_at=None):
    """种一个**成功且新鲜**的发现缓存（默认 60s 后过期）。"""
    loader._CACHE[sid] = loader._Entry(
        tools=list(tools), expire_at=expire_at or (time.monotonic() + 60))


def _rows(tenant="t"):
    return loader.configurable_external(tenant)


def _by_key(rows):
    return {r["key"]: r for r in rows}


# ═══════════════════════════════════════════════════════════
# 1. 🔴 头条：反漂移
# ═══════════════════════════════════════════════════════════

def test_catalog_matches_assembler(wired):
    """🔴 **装配出来的**集合 == 目录里 `blocked_by` 空且 `space_disabled` 为假的集合。

    这是本特性**唯一的护栏**：它把"界面画得出"与"装配挂得上"钉成同一件事。

    ## 夹具要有判别力 —— 否则这条是恒真的空用例

    🔴 **变异：改 `_pack_blockers` 里任意一条判据 ⇒ 当场红。**
    ⚠️ 但只有在场上有**每一种阻断各一例**时才成立：全是"能装"的话，
    两个集合都是全量、恒等。⇒ 下面这份夹具刻意摆齐五种阻断形态
    （服务停 / 包停 / 工具没勾 / 远端没这个工具 / 本空间停用）。

    🔄 **2026-10-01**：原来这里还有第六例「没表态出境」（包 id 就叫 `egress_unset`）。
    口径反转后它**不再是阻断例**，但**没有删** —— 它翻到装配侧当了**正面对照**
    （包 id 改叫 `missing_egress`），下面那条 `in assembled` 正是钉它的。
    ⇒ 这一格从"守闸门存在"改成"守闸门**不许回来**"，两次都在这份夹具里。
    """
    # 这一列刻意**具名**（而不是内联进 `wired`）：下面要拿它逐条推出期望的工具名 ——
    # 名字的第 3 段就是这里声明的远端工具名，而它**不可反解**
    # （`server_id` 自己就允许 `_`，`mcp__a__b__c` 分不清边界）。
    on_packs = [_pack("ok", tool="q"),
                _pack("tool_off", tool="off_tool"),
                # 🔴 缺 `data_egress` 的**正面对照**：它必须进得了装配
                _pack("missing_egress", tool="no_egress"),
                _pack("orphan", tool="gone"),
                _pack("skill_off", tool="q", enabled=False),
                _pack("space_off", tool="q"),
                # 🆕 批 15：两个**部分坏**的包（好工具 + 坏工具）—— 它们是这一版
                # 判别力的来源：不摆它们，"包级 fatal 过滤"与"判 blocked_by 空不空"
                # 两种实现全都给出同样的集合（差异只在有部分码时才显形）。
                _pack_multi("multi_off", "q", "off_tool"),
                _pack_multi("multi_orphan", "q", "gone")]
    wired(
        # ⚠️ `gone` **要登记**（勾了启用、只是远端没有）：不登记的话它会**同时**撞上
        # `tool_off`（`_tool_blockers` 读的是"这个工具在不在启用表里"）⇒
        # `multi_orphan` 会报成两条部分码，下面那条逐条断言就说不清是哪一条在起作用。
        [_server("on", tools={"q": _OK, "off_tool": {"enabled": False, "data_egress": "none"},
                              "no_egress": {"enabled": True}, "gone": _OK},
                 skills=on_packs),
         _server("srvoff", tools={"q": _OK}, skills=[_pack("a", tool="q")], enabled=False)],
        off={"on/space_off"},
    )
    _seed("on", [_tool("q"), _tool("off_tool"), _tool("no_egress")])
    _seed("srvoff", [_tool("q")])   # 🔴 连停用服务的缓存也种上：它必须**不进目录**

    assembled = sorted(s.name for s in loader.external_specs("t", None))
    rows = _rows()
    # 🔴 **批 15：反漂移的"单位"从包变成工具。**
    # 1:N 之后「这个包装得上」**不再等于**「它的每个工具都挂上了」：部分坏掉的包
    # 照装、只是少几个工具。⇒ 判据逐字对齐后端那两句 —— 包级过**致命码**过滤、
    # 工具级看目录行 `tools[]` 里那一条的 `available`。
    # ⛔ **别写 `not r["blocked_by"]`**：部分码让一个**装得上**的包 `blocked_by` 非空，
    # 那种实现会把 `multi_off` / `multi_orphan` 从两侧**同时**去掉 ⇒ 仍然相等、
    # 仍然绿 —— 这正是本次升级要堵的那个口子（旧写法在这份夹具下也是绿的）。
    # ⚠️ 两个码名**写字面量**（⛔ 不 import `loader.PARTIAL_BLOCKERS`：期望值取自
    # 被测对象 = 恒真的假绿断言，逐字同 `configurable_external` docstring 那条纪律）。
    PARTIAL = ("tools_partial_off", "tools_partial_orphan")
    want = sorted(
        f"mcp__{r['server_id']}__{r['skill_id']}__{t['name']}"
        for r in rows if not r["space_disabled"]
        and not [c for c in r["blocked_by"] if c not in PARTIAL]
        for t in (r["tools"] or []) if t["available"])
    # 两侧都非空：否则"两个空集合相等"也是一条恒真的假绿。
    assert assembled, "夹具没判别力：装配侧一个都没有"
    # 🔴 判别力**不在装配侧的条数上** —— 这份夹具刻意只让少数几个包过全闸门
    # （其余每条各撞一种阻断），"装配侧 ≥2"是**写错了的门槛**（我第一版就是）。
    # 真正的判别力来自"目录里同时有多条被阻断的行"：一个把 `blocked_by` 恒清空的
    # 实现会让下面那两个集合都变成全量、仍然相等 ⇒ 那种实现只能靠这个下限打红。
    blocked = [r for r in rows if [c for c in r["blocked_by"] if c not in PARTIAL]
               or r["space_disabled"]]
    assert len(blocked) >= 4, f"夹具没判别力：只有 {len(blocked)} 条被阻断"
    # 🔴 **缺 `data_egress` 不再是阻断** —— 这句是那一次口径反转的正身。
    # ⚠️ 它**不进**下面那条"两侧集合相等"的判据：那条只比较集合，一个把
    # `missing_egress` 重新判成阻断的实现会让两侧**同时**少掉它，仍然相等。
    # ⇒ 必须有一条**指名道姓**的断言（变异 B7⁺ ⇒ 红）。
    assert "mcp__on__missing_egress__no_egress" in assembled, \
        "缺 data_egress 的工具被挡在装配之外了 —— 闸门又回来了？"

    # 工具名与键的对应也必须一致（`tool_name` 的第 2 段是**能力包 id**、第 3 段是
    # **远端工具名** —— 批 15 起三段齐全；⛔ 少一段就会装配出同名 spec 而**不报错**）
    assert assembled == want

    # 🔴 逐条盯住那两个**部分坏**的包：好工具**必须挂上**、坏的必须**只少它自己**。
    # 少了这段的话，一个"部分坏 ⇒ 整包跳过"的实现只是让 `assembled` 少两个名字，
    # 而上面那条集合相等会**跟着一起少**（期望值也是从同一份目录推的）⇒ 仍然绿。
    assert "mcp__on__multi_off__q" in assembled, "部分坏掉的包被整包跳过了（好的工具一起没了）"
    assert "mcp__on__multi_orphan__q" in assembled, "同上（孤儿那一支）"
    assert "mcp__on__multi_off__off_tool" not in assembled
    assert "mcp__on__multi_orphan__gone" not in assembled
    # …而它们**必须报出**那两条码（⛔ 不报的话界面看不见"少了几个"）
    assert _by_key(rows)["on/multi_off"]["blocked_by"] == ["tools_partial_off"]
    assert _by_key(rows)["on/multi_orphan"]["blocked_by"] == ["tools_partial_orphan"]


def test_catalog_matches_assembler_when_all_blocked(wired):
    """反漂移的**边界**：全部装不上 ⇒ 两侧都空。

    ⚠️ 与前一条配套：只留前一条的话，一个"永远回空目录"的实现会在
    夹具齐全时**恰好**与装配一致（因为装配也只剩一个）—— 而把两侧都清空时，
    恒空的实现与恒全量的实现都过不了这一条。两条一起才有判别力。
    """
    wired([_server("a", tools={"q": _OK}, skills=[_pack("x", tool="q")])],
          tenant_on=False)
    _seed("a", [_tool("q")])

    assert loader.external_specs("t", None) == []
    rows = _rows()
    assert len(rows) == 1, "目录**照样要列出**那一行（否则没有任何地方能看见它）"
    assert rows[0]["blocked_by"] == ["tenant_off"]
    assert rows[0]["assemblable"] is False


def test_platform_off_is_reported(wired):
    """🔴 平台级总开关与空间级开关是**两道**，各自有码（`platform_off` / `tenant_off`）。

    两条的修法在**不同的屏**上（一个在平台配置、一个在空间管理），合成一个码
    会让管理员找错地方。⚠️ 这条是补写的：写变异清单时才发现 `wired(enabled=False)`
    此前**一次都没被用过** ⇒ `platform_off` 那一行是唯一没有任何用例钉着的判据。
    变异：去掉 `_pack_blockers` 里 `if not cfg_on:` 那一支 ⇒ 红。
    """
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q")])], enabled=False)
    _seed("srv", [_tool("q")])

    assert loader.external_specs("t", None) == []
    rows = _rows()
    assert rows[0]["blocked_by"] == ["platform_off"]
    assert rows[0]["assemblable"] is False
    # 反漂移也照样成立（两边都空）
    assert [r["key"] for r in rows
            if not r["blocked_by"] and not r["space_disabled"]] == []


# ═══════════════════════════════════════════════════════════
# 2. 恒定源：停用的那一行**不许消失**
# ═══════════════════════════════════════════════════════════

def test_catalog_keeps_disabled_rows(wired):
    """🔴 本空间停用了一个包 ⇒ 装配少一个、而**目录一行不少**。

    变异：目录照 `build_tools` 的 `specs`（或 `external_specs`）取名单 ⇒ 那行消失。
    那正是"**再也没有勾回来的入口**"。
    """
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q"), _pack("b", tool="q")])],
          off={"srv/b"})
    _seed("srv", [_tool("q")])

    assert sorted(s.name for s in loader.external_specs("t", None)) == ["mcp__srv__a__q"]
    rows = _by_key(_rows())
    assert set(rows) == {"srv/a", "srv/b"}, "停用的那一行必须仍在目录里"
    assert rows["srv/b"]["space_disabled"] is True
    assert rows["srv/b"]["blocked_by"] == ["space_disabled"]
    assert rows["srv/a"]["space_disabled"] is False


def test_catalog_keeps_platform_disabled_rows(wired):
    """平台侧关掉的服务 / 包，目录里**也要出现**（用户拍板 2：全部列出并标原因）。

    变异：循环里对 `not s["enabled"]` / `not sk["enabled"]` 加 `continue` ⇒ 红。
    """
    wired([_server("off", tools={"q": _OK}, skills=[_pack("a", tool="q")], enabled=False),
           _server("on", tools={"q": _OK}, skills=[_pack("b", tool="q", enabled=False)])])
    _seed("off", [_tool("q")])
    _seed("on", [_tool("q")])

    rows = _by_key(_rows())
    assert set(rows) == {"off/a", "on/b"}
    assert rows["off/a"]["blocked_by"] == ["server_off"]
    assert rows["on/b"]["blocked_by"] == ["skill_off"]


# ═══════════════════════════════════════════════════════════
# 3. 逐条原因：**拆分**、顺序、三态
# ═══════════════════════════════════════════════════════════

def test_egress_key_is_not_a_gate(wired):
    """🔴 **`data_egress` 不是准入条件** —— 缺键照样装配（2026-10-01 口径反转）。

    ## 这条用例的前身与它为什么翻转

    前身是 `test_tool_off_and_egress_unset_are_reported_separately`：那时 `_tool_blockers`
    有第二支，`data_egress` 缺键 ⇒ `egress_unset` ⇒ 不装配。**退役的理由**（见 `_tool_blockers`
    的墓志）：那一支只判成员资格，而 `none` 与 `business` **都放行** ⇒ 它拦不住任何东西，
    唯一的效力是逼管理员逐工具点一下下拉。

    ⚠️ 所以这条用例**不是**被删掉、是**反过来**：同一个夹具，今天钉的是
    「缺键 ⇒ `blocked_by` 空 ⇒ 进得了装配」。

    🔴 **夹具三条工具刻意摆成"只有 `enabled` 能改变结论"**：t1 表了态但没勾启用、
    t2 缺键但勾了启用、t3 缺键且没勾启用。⇒ 谁把闸门加回来，t2 当场红；
    谁把 `enabled` 那支去掉，t1/t3 当场红。

    变异：B7⁺（把 `egress_unset` 那一支加回 `_tool_blockers`）⇒ 红。
    """
    wired([_server(tools={"t1": {"enabled": False, "data_egress": "none"},
                          "t2": {"enabled": True},                      # 🔴 缺 `data_egress`
                          "t3": {"enabled": False}},                    # 🔴 缺键 + 没勾
                 skills=[_pack("p1", tool="t1"), _pack("p2", tool="t2"), _pack("p3", tool="t3")])])
    _seed("srv", [_tool("t1"), _tool("t2"), _tool("t3")])

    rows = _by_key(_rows())
    assert rows["srv/p1"]["blocked_by"] == ["tool_off"]
    # 🔴 **这一行是本次变更的正身**：缺 `data_egress` 不再产生任何码。
    assert rows["srv/p2"]["blocked_by"] == []
    assert rows["srv/p2"]["assemblable"] is True
    # 缺键**不会**额外加一个码 —— 阻断原因仍然只有"没勾启用"这一条。
    assert rows["srv/p3"]["blocked_by"] == ["tool_off"]
    # 反漂移顺带成立：p2 真的进得了装配（不只是目录说它能装）
    assert "mcp__srv__p2__t2" in sorted(s.name for s in loader.external_specs("t", None))


def test_block_order_follows_assembly(wired):
    """原因按装配闸门的顺序排（从最外层往里）—— 顺序是契约，两条行钉满十个码。

    🔴 **这一条是补写过的，记一下为什么**：第一版只有一条行（租户关 + 缓存冷），
    它的 `blocked_by` 里**从来没有同时出现过 `tenant_off` 与 `platform_off`**
    ⇒ 把这两段对调，整份用例**全绿**。「顺序是契约」那句当时是**没有用例撑着的空话**
    —— 这正是"没红的用例是空用例"那条纪律要抓的东西。
    ⇒ 现在用两条行把**每一个码的位置**都夹住：

    | 行 | 场景 | 钉住的相对次序 |
    |---|---|---|
    | `srv/a` | 五层全坏 + 缓存冷 | 三个整层码 → `orphan_unknown` → 包级 → 工具级 |
    | `srv/b` | 清单新鲜 + 包停 + 空间停 + 工具没勾 + 远端无此工具 | 工具级 → `orphan`（**最后**） |

    ⚠️ `orphan` 与 `orphan_unknown` **不可能同行**（前者要 `remote_ready`、后者要反过来）
    ⇒ 只能拆两行，合并成一行会写成恒假。

    🔄 **2026-10-01 起两条行各少一个码**（原为十一 / 十二个）：`egress_unset` 随口径反转
    退役（见 `_tool_blockers` 的墓志）。⚠️ 夹具里那两条工具**本来就缺 `data_egress`**，
    所以这次改动**只删期望值、没动夹具** —— 工具级今天在 `tool_off` 之后**再没有别的码**
    ⇒ 末尾那个位置钉的仍是"工具级排在包级之后"。

    变异：调换 `_pack_blockers` 里任意两段的先后 ⇒ 红（B10 就是这样抓出来的）。
    """
    wired([_server(tools={}, skills=[_pack("a", tool="q", enabled=False)],
                   enabled=False)],
          tenant_on=False, enabled=False, off={"srv/a"})
    rows = _by_key(_rows())
    assert rows["srv/a"]["blocked_by"] == [
        "tenant_off", "platform_off", "server_off", "orphan_unknown",
        "skill_off", "space_disabled", "tool_off"]
    # ⚠️ 上面末尾**没有** `orphan`：缓存冷 ⇒ `remote_ready` 为假，`orphan` 是**三态**
    #    判据（见 `test_orphan_is_three_state_not_guessed`），此时**绝不猜**。

    # 第二条行：清单**新鲜**，于是 `orphan` 才出现 —— 且必须排在最末
    wired([_server("s2", tools={}, skills=[_pack("b", tool="q", enabled=False)])],
          off={"s2/b"})
    _seed("s2", [_tool("other")])
    assert _by_key(_rows())["s2/b"]["blocked_by"] == [
        "skill_off", "space_disabled", "tool_off", "orphan"]


def test_orphan_is_three_state_not_guessed(wired):
    """🔴 发现缓存**冷** ⇒ 只报 `orphan_unknown`，**绝不猜成 `orphan`**。

    猜成"不是孤儿"（= 可装配）会让界面显示一个装不上的包；猜成"是孤儿"会让管理员
    去删一个**本来就对**的配置。⚠️ 与 `orphans_by_server` 的判据**刻意不同**
    （那边 `entry.error` 为空即报）—— 见 `_pack_blockers` 的 docstring。

    变异：缺缓存时回 `assemblable: true` / 或报成 `orphan` ⇒ 红。

    🔄 2026-10-01：**"过期"从②里搬走了** —— 判据由 `fresh()` 改成 `usable()`，
    于是「上次发现**成功过**、只是 TTL 到点」不再算"不知道"（那一份远端清单就在
    手里，与新鲜条目是同一个依据）。⚠️ 这不是把三态压成两态：**冷**（从没成功过，
    含上次发现失败）照样是 `orphan_unknown`，① 那一半一条没松。
    ② 改成断言"过期但成功 ⇒ 能装配"—— 它与装配侧**必须**同判据，
    否则屏上是「左栏说这个包装不上、右栏它就在清单里」（见 `_Entry.usable()`）。
    """
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q")])])
    # ① 冷缓存 ⇒ 不知道 ⇒ 只报 orphan_unknown，且**不装配**
    assert _by_key(_rows())["srv/a"]["blocked_by"] == ["orphan_unknown"]
    assert loader.external_specs("t", None) == []
    # ② 🔄 过期但**成功过** ⇒ 清单就在手里 ⇒ 不报 orphan，且**照挂**
    _seed("srv", [_tool("q")], expire_at=time.monotonic() - 1)
    assert _by_key(_rows())["srv/a"]["blocked_by"] == []
    assert [s.name for s in loader.external_specs("t", None)] == ["mcp__srv__a__q"]
    # ③ 新鲜且远端**没有**这个工具 ⇒ 才是真的 orphan
    _seed("srv", [_tool("other")])
    assert _by_key(_rows())["srv/a"]["blocked_by"] == ["orphan"]


# ═══════════════════════════════════════════════════════════
# 3d. 🆕 批 15：部分工具坏了（不致命）—— 码、数组、装配三面必须同说一件事
# ═══════════════════════════════════════════════════════════

def test_partial_tools_are_reported_but_not_fatal(wired):
    """🔴 包里的工具**一部分**坏了 ⇒ 包**照装**（好的那些挂上、坏的只少它自己），
    同时报**不致命**的码 + 逐工具数组说清"是哪几个"。

    ## 为什么不复用 `tool_off` / `orphan`

    那两条 1:1 时代的意思**整包**装不上。1:N 之后同一条码要表达"只是少几个"，
    ⇒ 界面会说"装不上"（而它正挂着工具）、`assemblable` 也会跟着判错。
    这与 `pack_gone` / `orphan` 刻意分开是同一条理由：**同一个字两个意思**。

    ## 变异（三面各一条，缺的那面会假绿）

    ① 让"部分坏"复用 `tool_off` / `orphan`（即去掉 `_pack_blockers` 里那两条新码）
       ⇒ `external_specs` 的 `_fatal(...)` 闸门拦下整包 ⇒ 好工具也不挂 ⇒ 红；
    ② 让 `assemblable` 判「`blocked_by` 空不空」⇒ 两条都 `False`（而装配明明挂了）
       ⇒ 界面显示"装不上"、连勾选框都不给 ⇒ 红；
    ③ 让目录行的 `tools` 退回**字符串数组**（15a 的临时形状）⇒ 下面按 `t["name"]`
       取值当场 `TypeError` ⇒ 红。
    """
    wired([_server(tools={"q": _OK,
                          "off": {"enabled": False, "data_egress": "none"},
                          "gone": _OK},
                 skills=[_pack_multi("p_off", "q", "off"),
                         _pack_multi("p_orphan", "q", "gone")])])
    # 远端只有 q：`off` 在、但没勾启用；`gone` 已下架 ⇒ 一个包各撞一种"部分坏"。
    _seed("srv", [_tool("q"), _tool("off")])

    rows = _by_key(_rows())
    # ── 码：两条新码，**不带工具名**（前端码表是逐字面量映射，带参数掉进兜底分支）──
    assert rows["srv/p_off"]["blocked_by"] == ["tools_partial_off"]
    assert rows["srv/p_orphan"]["blocked_by"] == ["tools_partial_orphan"]
    # ── 不致命：`assemblable` 必须为真（否则界面不给勾选框、又说它装不上）──
    assert rows["srv/p_off"]["assemblable"] is True
    assert rows["srv/p_orphan"]["assemblable"] is True
    # ── 数组：形状逐项 `name` / `available` / `blocked_by`，能用时 `blocked_by` 为 None
    #    （照抄场景的 catalog）──
    assert rows["srv/p_off"]["tools"] == [
        {"name": "q", "available": True, "blocked_by": None},
        {"name": "off", "available": False, "blocked_by": ["tool_off"]}]
    assert rows["srv/p_orphan"]["tools"] == [
        {"name": "q", "available": True, "blocked_by": None},
        {"name": "gone", "available": False, "blocked_by": ["orphan"]}]
    # ── 装配：好的挂上、坏的**只少它自己**（⛔ 不是整包跳过）──
    assert sorted(s.name for s in loader.external_specs("t", None)) == [
        "mcp__srv__p_off__q", "mcp__srv__p_orphan__q"]


def test_all_tools_bad_still_reports_the_fatal_codes(wired):
    """反面对照：**全部**工具都坏 ⇒ 仍然是那两条**致命**码（与 1:1 时代逐字同义）。

    🔴 少了这条，一个"只要 `tools` 非空就一律报部分码"的实现全绿 ——
    而它的表现是**装不上的包看着能用**（界面给勾选框、`assemblable` 为真）。
    """
    wired([_server(tools={"off": {"enabled": False, "data_egress": "none"},
                          "q": _OK},
                 skills=[_pack_multi("p_all_off", "off", "gone")])])
    _seed("srv", [_tool("q"), _tool("off")])     # `gone` 远端没有 ⇒ 两坏俱在

    row = _by_key(_rows())["srv/p_all_off"]
    # 顺序照装配闸门的顺序（工具级内部：`tool_off` 在前、`orphan` 在后）
    assert row["blocked_by"] == ["tool_off", "orphan"]
    assert row["assemblable"] is False
    assert loader.external_specs("t", None) == []


# ═══════════════════════════════════════════════════════════
# 4. 陈旧停用键（平台已无此包）
# ═══════════════════════════════════════════════════════════

def test_stale_keys_are_listed_and_marked(wired):
    """🔴 本空间停用过、而平台**已无此包**的键必须列出来。

    门户既有口径：不画出来，管理员**没有任何地方**能清掉它。
    变异：去掉差集那一段 ⇒ 红。
    """
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q")])], off={"srv/gone"})
    _seed("srv", [_tool("q")])

    rows = _by_key(_rows())
    assert set(rows) == {"srv/a", "srv/gone"}
    gone = rows["srv/gone"]
    assert gone["blocked_by"] == ["pack_gone"]
    assert gone["space_disabled"] is True, "必须是「停用中」⇒ 前端才画得出可用的勾选框"
    assert gone["name"] is None and gone["tools"] is None and gone["enabled"] is None


def test_stale_marking_is_fail_quiet_on_empty_platform(wired):
    """🔴 平台**一个服务都没有**（读失败与它**返回值同形**）⇒ 不敢断言 `pack_gone`。

    `config_store.load_config` 的读失败回落成 `_EMPTY`（与"平台零服务"完全同形）
    ⇒ 无守卫时一次库抖动会把**每一条**停用记录都标成"平台已无此包"。
    宁可不说（打错的 ⚠ 比不打更糟）。⚠️ 这一条与门户那份**有意不同**（那份没有守卫）。

    🔴 这条用例钉的是**两件**事，两个变异各打红一件：
      ① `blocked_by` 不许是 `pack_gone` —— 变异：去掉 `trust_gone` 守卫 ⇒ 红。
      ② 行**必须照画**（它是唯一能清掉那些键的地方）—— 变异：把守卫套在**整个循环**
         外面（我第一版就是这么写的，且注释还写着"行照画不误"）⇒ 这条的第一行断言红。
         那个写法的症状是"平台零服务时这批键**永远清不掉**"，且**不报错**。
    """
    wired([], off={"gone/x", "also_gone/y"})
    rows = _by_key(_rows())
    assert set(rows) == {"gone/x", "also_gone/y"}, "行必须照画（否则这批键永远清不掉）"
    for r in rows.values():
        assert r["blocked_by"] == ["pack_gone_unknown"], "平台零服务时不许断言「平台已无此包」"
        assert r["space_disabled"] is True   # ⇒ 前端照常画得出可用的勾选框（唯一清法）
        assert r["assemblable"] is False


# ═══════════════════════════════════════════════════════════
# 5. 形状：字段恰好、且**绝不含地址与凭据**
# ═══════════════════════════════════════════════════════════

def test_row_shape_is_exact_and_leaks_nothing(wired):
    """🔴 行的键**恰好九个**，且没有 `url` / `headers` / 服务名 / 凭据。

    ⚠️ 期望值**写死在这里**，⛔ 不许 import loader 的常量当期望 ——
    期望值取自被测对象 = 恒真的假绿断言。
    变异：把 server 条目原样回吐（带上 `url`）⇒ 红。
    """
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q", name="查法条")])])
    _seed("srv", [_tool("q")])
    row = _rows()[0]

    assert set(row) == {"key", "server_id", "skill_id", "name", "tools",
                        "enabled", "assemblable", "blocked_by", "space_disabled"}
    assert row["key"] == "srv/a"          # `skill_key` 的唯一实现拼的
    assert row["name"] == "查法条"
    assert row["enabled"] is True
    assert row["assemblable"] is True
    # 🔴 结构性保证：整个返回值里**一个**敏感串都不出现
    import json
    blob = json.dumps(_rows(), ensure_ascii=False)
    for bad in ("url", "headers", "mcp.example.com", "oc1:", "allowlist"):
        assert bad not in blob, f"目录里不该出现 {bad!r}"


def test_loader_does_not_ask_for_decryption(wired, monkeypatch):
    """🔴 目录走 `load_config(decrypt=False)`（读面不解密凭据）。

    变异：改成 `load_config()` ⇒ 红。
    ⚠️ 这条同时钉住那个**静默变空**的风险：`_norm_server` 若哪天改成
    "只有 decrypt 时才填 skills"，这里会因为拿到空 servers 而红。
    """
    import octoever.mcp_ext.config_store as cs

    # ⚠️ 先 `wired(...)` **再**装 spy：`wired` 内部就是往同一个属性上装 lambda，
    #    顺序反了会把 spy 整个盖掉 ⇒ `seen` 恒空 ⇒ 这条看着在测、其实是空用例。
    wired([_server(tools={"q": _OK}, skills=[_pack("a", tool="q")])])
    _seed("srv", [_tool("q")])

    seen = []
    real = cs.load_config          # ← 夹具装上去的那个

    def spy(**kw):
        seen.append(kw.get("decrypt"))
        return real(**kw)

    monkeypatch.setattr(cs, "load_config", spy)

    rows = _rows()
    assert seen, "spy 没被调到（装反了 ⇒ 这条是空用例）"
    assert seen == [False], f"读面不该解密（实际 decrypt={seen}）"
    assert [r["key"] for r in rows] == ["srv/a"], "decrypt=False 下目录**不许变空**"


def test_catalog_never_raises(monkeypatch):
    """🔴 平台配置读炸了 ⇒ 回空表，**绝不抛**（左栏读不到不能拖垮对话屏）。"""
    import octoever.mcp_ext.config_store as cs

    def boom(**kw):
        raise RuntimeError("db down")

    monkeypatch.setattr(cs, "load_config", boom)
    assert loader.configurable_external("t") == []
