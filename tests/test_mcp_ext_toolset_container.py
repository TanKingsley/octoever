"""工具集容器（批 15）：一个能力包 = **一组**工具（原先是**一个**）。

`docs/archive/agent-toolset-container-design.md`。本文件守三件事：

1. **命名三段**（D1）—— `mcp__<服务>__<包>__<工具>`。⛔ 少一段就会装配出同名 ToolSpec，
   而 `_run_one_tool` 的查找**恒取第一个** ⇒ 后 N−1 个永远调不到、界面上却都在、**且不报错**。
   ⇒ 本文件最重的一条是 `test_one_pack_three_tools_all_assembled`：
   它断言的是**三个名字互不相同**，而不只是"有三个"。
2. **兼容读**（D2）—— 老形状 `tool: str` 照样读得出来，且 `tools` 与 `tool` 并存时
   **以 `tools` 为准**（唯一真值钉在 `_norm_skill_tools` 一处）。
3. **兼容映射**（D9）—— `rename_prior_tools` 是"改名之后，在途暂停任务的快照名
   还能不能对上"的唯一实现。⛔ 多工具时**不许猜**。

⚠️ 本文件的装配用例**不复用** `test_mcp_ext_adapter.py` 的 `wired` 夹具（它没有
`skills` 这个维度）—— 这里自己起一个更小的，只 patch 装配路径真正读的三处。
"""

from __future__ import annotations

import time

import pytest

from octoever.agent.registry import ToolCtx
from octoever.mcp_ext import NAME_MAX, loader, rename_prior_tools, tool_name
from octoever.mcp_ext import config_store as cs

# ═══════════════════════════════════════════════════════════
# 1. 命名（D1）
# ═══════════════════════════════════════════════════════════

def test_tool_name_has_three_segments():
    """`mcp__<服务>__<包>__<工具>` —— 三段齐全，且第 2 段是**包 id** 不是工具名。"""
    assert tool_name("srv", "pack", "fetch") == "mcp__srv__pack__fetch"
    # 🔴 同一个远端工具封进两个包 ⇒ **互不撞**（⑥ 起就有的能力，⛔ 别退回两段）
    assert tool_name("srv", "p1", "fetch") != tool_name("srv", "p2", "fetch")


def test_prefix_gate_does_not_count_segments(monkeypatch):
    """🔴 前缀判定**只看 `mcp__`、不看分段数**（D1 连带面 2）。

    两处靠它判定：`_tool_timeout`（外部工具走独立超时旋钮）与 `_tool_catalog`。
    分段数从 2 加到 3 时它们**一行都不用改** —— 但这条性质**没有任何东西在守**，
    直到本用例。

    🔴🔴 **两个旋钮的默认值恰好都是 30.0** ⇒「三段名 == 二段名」在默认配置下
    **恒真、什么都证明不了**（`tests/test_mcp_ext_timeout.py` 头部第 2 条记的是同一件事）。
    这条断言的第一版就是这么写的，它靠一句 `!= builtin` 兜着 —— 而那句被
    `sql_query`（90s）满足了，**绕开了真正要问的那件事**：变异 T2 跑出来是**没红**。
    ⇒ 现在把三个旋钮改成**互不相同**，直接问"它到底取了哪一个"。
    """
    from octoever.agent import loop

    monkeypatch.setattr(loop.settings, "agent_tool_mcp_timeout", 7.5, raising=False)
    monkeypatch.setattr(loop.settings, "agent_tool_kb_timeout", 3.5, raising=False)
    monkeypatch.setattr(loop.settings, "agent_tool_sql_timeout", 11.5, raising=False)

    three = loop._tool_timeout("mcp__srv__pack__fetch")   # 批 15 之后的形状
    two = loop._tool_timeout("mcp__srv__fetch")           # 批 15 之前的形状
    builtin = loop._tool_timeout("sql_query")
    assert three == 7.5, "三段名被当成内置工具了（前缀判定退化成了按段数判）"
    assert two == 7.5, "二段名也必须走外部那一档（老快照还认得出来）"
    assert builtin == 11.5, "内置工具⛔ 不许走外部超时旋钮"


# ═══════════════════════════════════════════════════════════
# 2. 兼容映射（D9）—— 改名之后，在途暂停任务的快照名还能不能对上
# ═══════════════════════════════════════════════════════════

def test_rename_prior_maps_when_pack_now_has_exactly_one_tool():
    """旧名 `mcp__<sid>__<包>` ⇒ 该包现在恰好一个工具 ⇒ 映射到它（**不是"没了"**）。

    ⚠️ 不映射的后果不是"少个优化"：`_note_gone_tools` 会对模型断言
    「以下工具已不可用、不要再调用它们」，而它们一个都没少、只是换了名。
    """
    live = ["mcp__srv__pack__fetch", "sql_query"]
    assert rename_prior_tools(["mcp__srv__pack"], live) == ["mcp__srv__pack__fetch"]


def test_rename_prior_refuses_to_guess_with_multiple_tools():
    """🔴 包里现在有**多个**工具 ⇒ 旧名**没带"是哪个工具"**的信息 ⇒ ⛔ 不许猜。

    这是本函数的**核心判据**：猜错的失效形态是"模型被悄悄换成了另一个工具"，
    比"报不可用"坏得多（前者调用链上没有任何痕迹）。
    变异：把 `len(hit) == 1` 放宽成 `hit[0] if hit else n` ⇒ 红。
    """
    live = ["mcp__srv__pack__a", "mcp__srv__pack__b"]
    assert rename_prior_tools(["mcp__srv__pack"], live) == ["mcp__srv__pack"]


def test_rename_prior_leaves_genuinely_gone_names_alone():
    """包被删了 / 工具全部没装配出来 ⇒ 零候选 ⇒ **原样返回**（它是真的没了）。"""
    assert rename_prior_tools(["mcp__srv__pack"], ["sql_query"]) == ["mcp__srv__pack"]


def test_rename_prior_is_idempotent():
    """已经是三段的名字 / 内置裸名 ⇒ 恒等 ⇒ **对没改过名的部署逐字节无影响**。

    ⚠️ 幂等是**要求**不是巧合：`steps[].tool` 那条路会在**每次**恢复时被映射一遍，
    不幂等就会二次拼接（名字越长越长，而每一次都"看起来正常"）。
    """
    live = ["mcp__srv__pack__fetch", "sql_query", "mcp__srv__solo__only"]
    prior = list(live)
    assert rename_prior_tools(prior, live) == prior
    # 连跑两遍也一样
    assert rename_prior_tools(rename_prior_tools(prior, live), live) == prior


# ═══════════════════════════════════════════════════════════
# 3. 兼容读与去重（D2 / D3）
# ═══════════════════════════════════════════════════════════

def test_norm_skill_reads_the_old_tool_key():
    """老形状（`tool: str`）⇒ 归一成 `tools: [<它>]`（否则升级后老配置**一个包都不挂**）。"""
    sk = cs.skills_of({"skills": [{"id": "a", "tool": "q", "enabled": True}]})
    assert [s["tools"] for s in sk] == [["q"]]


def test_norm_skill_prefers_tools_over_tool():
    """🔴 两个键并存 ⇒ **以 `tools` 为准**。唯一真值钉在 `_norm_skill_tools` 一处。

    不钉的话，将来谁在写侧顺手保留 `tool`，就会出现「两份真值、界面按一份画、
    装配按另一份走」，而**两边都不报错**。
    变异：把 `_norm_skill_tools` 里的分支顺序倒过来（先读 `tool`）⇒ 红。
    """
    sk = cs.skills_of({"skills": [
        {"id": "a", "tools": ["new1", "new2"], "tool": "old", "enabled": True}]})
    assert [s["tools"] for s in sk] == [["new1", "new2"]]


def test_norm_skill_dedupes_tools_inside_a_pack():
    """🔴 包内同一个工具出现两次 ⇒ **留第一个**（D3）。

    不去重的失效形态与包 id 重名**同一个**：装配出两个同名 ToolSpec ⇒
    `_run_one_tool` 恒取第一个 ⇒ 第二个永远调不到，而界面上两个都在。
    变异：删掉 `_norm_skill_tools` 里的 `or t in seen` ⇒ 红。
    """
    sk = cs.skills_of({"skills": [{"id": "a", "tools": ["q", "q"], "enabled": True}]})
    assert [s["tools"] for s in sk] == [["q"]]


def test_norm_skill_drops_a_pack_with_no_usable_tool():
    """归一后一个工具都不剩 ⇒ **丢掉整个包**（同 `_norm_tool` 的"不可辨认"风格）。"""
    assert cs.skills_of({"skills": [{"id": "a", "tools": [], "enabled": True}]}) == []


# ═══════════════════════════════════════════════════════════
# 4. 写侧校验（D2 的"不静默"那一半 + §4.1 的上限）
# ═══════════════════════════════════════════════════════════

def _cfg(skills, sid="srv"):
    return {"enabled": True, "internal_host_allowlist": [],
            "servers": [{"id": sid, "url": "https://mcp.example.com/mcp",
                         "enabled": True, "headers": {},
                         "tools": {"q": {"enabled": True}, "r": {"enabled": True}},
                         "skills": skills}]}


def test_validate_rejects_more_than_max_tools_per_pack():
    """§4.1 的上限：超了在**写侧** 400（界面上看得见，而不是装配时静默丢几个）。"""
    many = [f"t{i}" for i in range(cs.MAX_TOOLS_PER_PACK + 1)]
    with pytest.raises(cs.ConfigError) as e:
        cs.validate(_cfg([{"id": "a", "tools": many, "enabled": True}]))
    assert str(cs.MAX_TOOLS_PER_PACK) in str(e.value)


def test_validate_rejects_duplicate_tool_in_one_pack():
    """同一个工具在包里出现两次 ⇒ 400（与"能力包 id 重复"同族、同处置：拒绝不跳过）。"""
    with pytest.raises(cs.ConfigError) as e:
        cs.validate(_cfg([{"id": "a", "tools": ["q", "q"], "enabled": True}]))
    assert "两次" in str(e.value)


def test_validate_length_is_checked_per_tool():
    """🔴 长度**逐工具算**（D1 连带面 1）。只算某一段的失效形态是
    「一处放宽了、另一处没放宽」，而溢出要到 `bind_tools` 才炸。

    加一个**短**工具进去，超长的那个仍然要被抓到 ⇒ 证明判据是"每个分量各算一次、
    取最长者"，不是"只算列表里第一个"。
    变异：把 `for t in tools:` 那个长度循环改成只算 `tools[0]` ⇒ 红。
    """
    # ⚠️ 工具名自身的正则上限就是 64（`_TOOL_NAME_RE`）⇒ 单个工具名**永远**溢不出
    #    NAME_MAX；溢出只会由"前缀 + 服务 id + 包 id + 工具名"的**累加**造成。
    #    这里刻意用 64（正则恰好放行的最长）+ 1 字符的包 id：总长 5+3+2+1+2+64=77 > 64。
    long_tool = "t" * NAME_MAX
    with pytest.raises(cs.ConfigError) as e:
        cs.validate(_cfg([{"id": "a", "tools": ["q", long_tool], "enabled": True}]))
    assert "过长" in str(e.value)


def test_validate_still_accepts_the_old_tool_shape():
    """⚠️ 老形状仍**合法**（兼容读保证老配置能用）⇒ 写侧不许把它判死。"""
    cs.validate(_cfg([{"id": "a", "tool": "q", "enabled": True}]))


# ═══════════════════════════════════════════════════════════
# 5. 装配（本文件最重的一节）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def wired(monkeypatch):
    """只 patch 装配路径真正读的三处（比 adapter 那份更小：这里不测平台闸门）。"""
    def _wire(servers):
        cfg = {"enabled": True, "internal_host_allowlist": [], "servers": servers}
        monkeypatch.setattr(cs, "load_config", lambda **kw: cfg)
        monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _tid: True)
        monkeypatch.setattr(loader, "mcp_ext_disabled_skills", lambda _tid: frozenset())
    return _wire


@pytest.fixture(autouse=True)
def _clean():
    loader.invalidate()
    yield
    loader.invalidate()


def _server(*, tools, skills):
    return {"id": "srv", "url": "https://mcp.example.com/mcp", "enabled": True,
            "tools": tools, "skills": skills, "crypt_failed": False, "headers": {}}


def _seed(names):
    loader._CACHE["srv"] = loader._Entry(
        tools=[{"name": n, "description": "", "schema": {"type": "object"},
                "readonly": True} for n in names],
        expire_at=time.monotonic() + 60)


def _on(*names):
    """这些远端工具都**勾了启用**（`_tool_blockers` 为空才装配得出来）。"""
    return {n: {"enabled": True} for n in names}


def _names():
    return sorted(s.name for s in loader.external_specs("t", ToolCtx("t", "alice")))


def test_one_pack_three_tools_all_assembled(wired):
    """🔴 **本批的核心判据**：一个包装 3 个工具 ⇒ 装配出 3 个**名字互不相同**的 spec。

    ⛔ 断言不能只数个数（`len(...) == 3`）—— 那对"3 个同名 spec"同样成立，
    而**那正是本批要消灭的失效形态**（后 2 个永远调不到）。
    """
    wired([_server(tools=_on("a", "b", "c"),
                   skills=[{"id": "pack", "tools": ["a", "b", "c"], "enabled": True}])])
    _seed(["a", "b", "c"])
    assert _names() == ["mcp__srv__pack__a", "mcp__srv__pack__b", "mcp__srv__pack__c"]


def test_partial_off_drops_only_that_tool(wired):
    """包内**一个**工具没勾启用 ⇒ **只少那一个**，同包另外两个照挂。

    ⚠️ 这条是 1:N 与 1:1 的**行为分界**：1:1 时代"没勾 = 整包没了"。
    写成 `== []` 的断言证明不了这一点（"一坏全灭"也能过）。
    """
    wired([_server(tools={"a": {"enabled": True}, "b": {"enabled": True},
                          "c": {"enabled": False}},
                   skills=[{"id": "pack", "tools": ["a", "b", "c"], "enabled": True}])])
    _seed(["a", "b", "c"])
    assert _names() == ["mcp__srv__pack__a", "mcp__srv__pack__b"]


def test_whole_pack_dead_still_reports_a_blocker(wired):
    """包内**全部**工具都没勾 ⇒ 与 1:1 时代逐字同义：整包跳过、报码。

    ⚠️ 报码那一支在 `_pack_blockers` 里（目录靠它标"为什么装不上"）——
    这里只断言**装配结果为空**；码本身由 `test_mcp_ext_catalog.py` 系列守。
    """
    wired([_server(tools={"a": {"enabled": False}},
                   skills=[{"id": "pack", "tools": ["a"], "enabled": True}])])
    _seed(["a"])
    assert _names() == []


def test_old_shape_pack_gets_the_new_three_segment_name(wired):
    """老形状（`tool: str`）的包装配出来也是**三段名** —— 兼容读只管读，
    ⛔ 不改名（D1 是**一次性**改名，不是"老包保旧名"）。"""
    wired([_server(tools=_on("q"),
                   skills=[{"id": "pack", "tool": "q", "enabled": True}])])
    _seed(["q"])
    assert _names() == ["mcp__srv__pack__q"]


# ═══════════════════════════════════════════════════════════
# 6. 变异清单（本文件的值全押在"上面那些断言真的守得住"上）
# ═══════════════════════════════════════════════════════════
#
# 🔴 本清单补得晚（批 15b 落地时缺失 ⇒ 那批 20 条断言**全部是空断言**：
#    它们当时全绿，但没有任何一条被证明"改坏了会红"）。补它的过程本身就是判据 ——
#    `T2` 是那批"以为在守、其实谁都没守"的典型（作者在 docstring 里写了
#    "变异：改成按段数判 ⇒ 红"，而全仓当时**没有装置去跑这句话**）。
#
# 跑法：`.venv/bin/python scripts/mutate.py tests/test_mcp_ext_toolset_container.py`

MUTATIONS = [
    # ── D1 命名三段 ────────────────────────────────────────
    (("T1  `tool_name` 退回**两段**（少掉工具分量）—— 编译得动、界面照旧、"
      "而一个包装 3 个工具会装配出 3 个**同名** ToolSpec ⇒ `_run_one_tool` 恒取第一个，"
      "后两个永远调不到且**不报错**"),
     "src/octoever/mcp_ext/__init__.py",
     '    return f"{PREFIX}{server_id}{SEP}{skill_id}{SEP}{tool}"',
     '    return f"{PREFIX}{server_id}{SEP}{skill_id}"',
     "tests/test_mcp_ext_toolset_container.py::test_tool_name_has_three_segments"),

    (("T2  `_tool_timeout` 改按**段数**判外部工具（段数 == 2）—— "
      "三段名当场掉进内置那一支、静默用错超时旋钮，而**只有超时那一刻**才显形"),
     "src/octoever/agent/loop.py",
     ("    if name.startswith(_EXTERNAL_PREFIX):\n"
      "        return settings.agent_tool_mcp_timeout"),
     ('    if name.count("__") == 2:\n'
      "        return settings.agent_tool_mcp_timeout"),
     "tests/test_mcp_ext_toolset_container.py::test_prefix_gate_does_not_count_segments"),

    # ── D9 兼容映射 ────────────────────────────────────────
    (("T3  多工具包里**猜一个**（`hit[0]`）—— 旧名没带「是哪个工具」的信息，"
      "猜错 = 把模型**悄悄换成另一个工具**，调用链上一个字都没有"),
     "src/octoever/mcp_ext/__init__.py",
     "        out.append(hit[0] if len(hit) == 1 else n)",
     "        out.append(hit[0] if hit else n)",
     "tests/test_mcp_ext_toolset_container.py::test_rename_prior_refuses_to_guess_with_multiple_tools"),

    # ── D2/D3 兼容读与去重 ─────────────────────────────────
    (("T4  `_norm_skill_tools` 先读 `tool` 再读 `tools`（两份真值反序）—— "
      "界面按一份画、装配按另一份走，**两边都不报错**"),
     "src/octoever/mcp_ext/config_store.py",
     ('    raw_tools = raw.get("tools")\n'
      "    if isinstance(raw_tools, list):\n"
      "        src: list = raw_tools\n"
      "    else:\n"
      '        one = raw.get("tool")\n'
      "        if not isinstance(one, str):\n"
      "            return None\n"
      "        src = [one]"),
     ('    one = raw.get("tool")\n'
      '    raw_tools = raw.get("tools")\n'
      "    if isinstance(one, str):\n"
      "        src: list = [one]\n"
      "    elif isinstance(raw_tools, list):\n"
      "        src = raw_tools\n"
      "    else:\n"
      "        return None"),
     "tests/test_mcp_ext_toolset_container.py::test_norm_skill_prefers_tools_over_tool"),

    (("T5  `_norm_skill_tools` 不再按工具名去重 —— 包内写两次同一个工具 ⇒ "
      "两个同名 ToolSpec，与 T1 同一种失效形态（换了个入口）"),
     "src/octoever/mcp_ext/config_store.py",
     "        if not isinstance(t, str) or not _TOOL_NAME_RE.match(t) or t in seen:",
     "        if not isinstance(t, str) or not _TOOL_NAME_RE.match(t):",
     "tests/test_mcp_ext_toolset_container.py::test_norm_skill_dedupes_tools_inside_a_pack"),

    # ── §4.1 写侧校验 ──────────────────────────────────────
    (("T6  每包工具上限放宽一格 —— 超出的那一档**静默过闸**（界面上看不出来），"
      "代价推到装配与提示词那一端"),
     "src/octoever/mcp_ext/config_store.py",
     "        if len(tools) > MAX_TOOLS_PER_PACK:",
     "        if len(tools) > MAX_TOOLS_PER_PACK + 1:",
     "tests/test_mcp_ext_toolset_container.py::test_validate_rejects_more_than_max_tools_per_pack"),

    (("T7  长度只算**列表里第一个**工具 —— 只算一段的典型症状："
      "一处放宽了、另一处没有，而溢出要到 `bind_tools` 才炸（整轮问答 500）"),
     "src/octoever/mcp_ext/config_store.py",
     ("        for t in tools:\n"
      "            if len(tool_name(sid, skill_id, t)) > NAME_MAX:"),
     ("        for t in tools[:1]:\n"
      "            if len(tool_name(sid, skill_id, t)) > NAME_MAX:"),
     "tests/test_mcp_ext_toolset_container.py::test_validate_length_is_checked_per_tool"),

    # ── §5 装配（本批的核心） ───────────────────────────────
    (("T8  装配只挂包里的**第一个**工具（`tools` 切成一项）—— 1:N 当场退回 1:1，"
      "而屏幕上三个工具仍然都在、**没有任何报错**；这正是本批要消灭的形态"),
     "src/octoever/mcp_ext/loader.py",
     ('                    for t_name in sk["tools"]:\n'
      '                        tcfg = (s.get("tools") or {}).get(t_name) or {}'),
     ('                    for t_name in sk["tools"][:1]:\n'
      '                        tcfg = (s.get("tools") or {}).get(t_name) or {}'),
     "tests/test_mcp_ext_toolset_container.py::test_one_pack_three_tools_all_assembled"),

    (("T9  拿 `_pack_blockers` 的**原始返回**当布尔（去掉 `_fatal()`）—— "
      "闸门里那两条码是「包内**部分**工具坏了」、**不致命**，当布尔用会把"
      "**整包**跳过 ⇒ 好的那些工具一起没了，而那正是 1:N 要买到的东西"),
     "src/octoever/mcp_ext/loader.py",
     ("                    if _fatal(_pack_blockers(\n"
      "                        tenant_on=True, cfg_on=True, server=s, skill=sk,\n"
      "                        by_remote=by_remote, space_disabled=space_disabled,\n"
      "                        remote_ready=True,\n"
      "                    )):"),
     ("                    if (_pack_blockers(\n"
      "                        tenant_on=True, cfg_on=True, server=s, skill=sk,\n"
      "                        by_remote=by_remote, space_disabled=space_disabled,\n"
      "                        remote_ready=True,\n"
      "                    )):"),
     "tests/test_mcp_ext_toolset_container.py::test_partial_off_drops_only_that_tool"),
]
