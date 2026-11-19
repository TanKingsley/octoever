"""外部工具的**降级**：外部工具永远不能让整轮问答失败（⑤）。

## 🔴 为什么这个文件比"功能能跑"更重要

`build_tools` 的返回值决定整轮 agent 能不能跑（两个调用点：`loop.run_agent`、
`api/routes_agent.py`）。外部工具是**增强**，不是唯一路径 ⇒
配置坏、连不上、发现失败、代码有 bug —— **任何一种都不允许变成"问答挂了"**。

三层降级，每层都要有兜底：
1. 平台配置读不出来 ⇒ 未启用（`load_config` 归一）；
2. 某个 server 失败 ⇒ 只丢它（`refresh` 每台独立 try）；
3. `mcp_ext` 整包出问题 ⇒ `agent/tools.py::_external_specs` 再吞一层。

**并且**：失败时**绝不用陈旧缓存**装配（工具名/schema 变了之后照旧装配，
调用必然失败，而失败原因看起来像"工具出错"—— 比不挂更糟）。

🔄 2026-10-01：**"发现失败"和"缓存过期"是两件事，别再混着读这条纪律。**
- **失败**（`refresh` 抛异常）⇒ `refresh` 把条目 pop 掉、重写成 `tools` 为空的
  `_Entry(error=err)` ⇒ 那一轮**不挂**（上面那句话说的就是它）。
- **过期**（TTL 到点、上一次发现是**成功**的）⇒ 条目里的工具**一个都没少**，
  只是"该再去发现一次"了 ⇒ **照挂**，末尾补一次后台刷新（stale-while-revalidate）。
  原先两种都走 `fresh()` 一个闸门 ⇒ 每 300s 一次的**第一次读**把成功过的数据也丢了，
  屏上表现为「可用能力」列表条数跳变、要刷新整页才好。见 `loader._Entry.usable()`。
⚠️ 这两句必须成对读：只改其中一边，另一边就会以"降级更保守了"的样子悄悄退化。

⚠️ 本文件里"没能挂上外部工具"与"问答仍然成功"必须**成对**断言：
只断言前者的话，一个"抛异常导致 500"的实现也能过（因为断言里没有"成功"这一半）。
"""

from __future__ import annotations

import asyncio
import time

import pytest

from octoever.agent.registry import ToolCtx
from octoever.agent.tools import build_tools, empty_toolset_reason
from octoever.mcp_ext import loader

#: 内网地址 ⇒ 面 1 在**拨号之前**就拦下（本文件绝不产生真实外呼）。
_INTERNAL_URL = "http://127.0.0.1:1/mcp"

# 变异清单（本批 = 陈旧缓存的装配语义）：tests/test_mcp_ext_degrade.py
# 跑法：`.venv/bin/python scripts/mutate.py tests/test_mcp_ext_degrade.py`
# 🔴 原文必须在目标文件里**恰好出现一次**（装置机械校验 `count(old) == 1`）——
#    这正是 `false-green-test-traps` 第 21 条：改到别处的同一段文本，红了却被读成本条有效。
# ⚠️ 这里**不设** `MUTATION_TARGET`：设了就只能写三元组、没法点名判据用例
#    （`mutate.py` 的元组分派里，带默认目标时 4 元组会被当成形状错误拒掉）。
# ⚠️ 目标路径**必须写字面量**：装置走 `ast.literal_eval` 抠清单，模块级常量会当场报
#    `malformed node or string`（已踩）。
MUTATIONS = [
    ('G1 装配闸门退回 `fresh()`（过期即当没有 —— 本批修掉的那个 bug，外部工具会整段消失）',
     "src/octoever/mcp_ext/loader.py",
     '            if entry is None or not entry.usable():\n',
     '            if entry is None or not entry.fresh():\n'),
    ('G2 `status()` 的"就绪"退回 `fresh()`（连通数与工具数当场打架：连通 0 · 工具 1）',
     "src/octoever/mcp_ext/loader.py",
     '        if s["enabled"] and (entries.get(s["id"]) or _Entry()).usable():\n',
     '        if s["enabled"] and (entries.get(s["id"]) or _Entry()).fresh():\n'),
]

#: `nl2sql` 开着、未开通外部工具时的**内置**工具清单。
#: 🔴 本文件里它是一条**不变式**的右边：不管外部工具怎么坏，左边必须恒等于它。
#: ⚠️ 加内置工具时要来这里补一条（与 `docs/archive/agent-tools-design.md` §9.4 那份 15 处清单同源）
#: —— 这正是"改工具目录必然要逐处过一遍"的验收清单本身，不是可以绕开的噪音。
_BUILTIN = ["sql_query", "kb_search", "kb_list",
            "schema_describe", "schema_preview", "describe_capabilities",
            # 🆕 平台资产读面（三个都归 nl2sql，只读）：外部工具坏掉时它们照常装配
            # —— 「外部 MCP 挂了 ⇒ 连指标口径都查不到了」同样是会被当成
            # 平台整体故障报上来的症状，而它与外部工具毫无关系。
            # 🆕 指标取数（`metric_query`）：与字典成对 ⇒ 位置紧跟它。
            # 「外部 MCP 挂了 ⇒ 连按口径取数都不行」同样会被当成平台整体故障报上来。
            "metrics_dictionary", "metric_query",
            "questions_library", "corpus_examples_list",
            # 🆕 写工具批：**唯一一个非只读**的内置工具，归 nl2sql。
            # 放在这里不是顺手：它**同样**必须与外部工具的生死无关 ——
            # 「外部 MCP 挂了 ⇒ 连重建索引都不能用了」是一条会被当成
            # "平台整体故障"报上来的症状，而真因只在一行日志里。
            "schema_reindex",
            # 🆕 回环档（与外部工具无关 ⇒ 「外部工具坏 ⇒ 它们照挂」对它们同样成立）
            "sources_list", "crawl_quota",
            # 🆕 P2 写工具：**非幂等**、要人工确认，但"要不要确认"与
            # "外部 MCP 是不是挂了"是**两件无关的事** —— 外部工具全灭时
            # 这一条**照样**要被装配出来（有没有人点头是闸门 A 与 HITL 的事）。
            "crawl_run",
            # 🆕 快照读面：与外部工具无关，同上。位置照 `build_tools` 的装配序
            # （⛔ 不是字典序）—— 它紧跟 `crawl_run`，因为读的是同一个采集任务的行。
            "crawl_run_snapshot",
            # 🆕 P0b 写工具：同上 —— 「外部 MCP 挂了 ⇒ 连提取都不能建了」同样是
            # 一条会被当成平台整体故障报上来的症状，而它与外部工具毫无关系。
            "extraction_configs_list", "extraction_run",
            # 🆕 站内通知：第 4 桶（`agent`）。⚠️ 这一条**没有外部工具故障的豁免理由**
            # 上的特殊性，它只是因为本文件断言的是「**全部**内置工具一个不少」
            # —— 少一条就红，而那正是本文件存在的意义。
            "notifications_list",
            # 🆕 技能收敛 L2（`load_skill` / `read_skill_file`）：同上 —— 它们是
            # **平台自己的**技能名片与文件读面，与外部 MCP 的生死毫无关系。
            # ⚠️ 补在这里是**补一笔旧账**（不是批 15 的产物）：这两个工具加进来时
            # 本清单没跟着补 ⇒ 本文件那三条 `== _BUILTIN` 的断言**一直是红的**，
            # 而它与外部工具装配无关。留着会让"15a 的影响面全绿"这句话说不出口。
            "load_skill", "read_skill_file",
            # 🆕 结果集运算（`dataset_*`）：同上 —— 它们加工的是本次 run 的
            # 登记簿，与外部 MCP 的生死无关。位置照 `build_tools` 的装配序
            # （⛔ 字典序）：本桶尾部仍是 `file_export` / `report_generate`。
            "dataset_join", "dataset_filter", "dataset_aggregate",
            # 🆕 子智能体（阶段 3）：默认装配、与外部 MCP 的生死无关 ——
            # 它派出去的那一层只读白名单同样只走平台自己的工具。
            "run_subagent",
            # 🆕 对话推送批（`send_notification`）：**补一笔旧账** —— 它加进
            # `build_tools` 时本清单没跟着补，于是本文件那三条断言**一直是红的**
            # （错误信息看起来像"外部工具故障连累了内置工具"，实际只是漏登记）。
            # 与 `test_agent_tools.py` 里 `load_skill` 那次旧账同形。
            "send_notification",
            # 🆕 P2-① 研判图谱：与外部 MCP 的生死无关（它只走平台自己的
            # 连接器与只读闸门）。位置照 `build_tools` 装配序。
            "entity_graph",
            # 🆕 导出批（`file_export`）：同上 —— 「外部 MCP 挂了 ⇒ 连文件都导不出来」
            # 同样是一条会被当成平台整体故障报上来的症状。
            # 🆕 B1a（`report_generate`）：同族 —— 它取数走的是平台自己的指标执行器，
            # 与外部工具毫无关系。
            "file_export", "report_generate"]


def _ctx() -> ToolCtx:
    return ToolCtx(tenant_id="t_deg", username="alice")


@pytest.fixture(autouse=True)
def _clean():
    loader.invalidate()
    loader._refresh_task = None          # 全局 task 句柄会跨用例残留，每次都清
    yield
    loader.invalidate()
    loader._refresh_task = None


# ═══════════════════════════════════════════════════════════
# 1. 平台配置读不出来 ⇒ 未启用（且不影响内置工具）
# ═══════════════════════════════════════════════════════════

def test_config_explosion_never_reaches_the_agent(monkeypatch):
    """🔴 配置层抛任何异常 ⇒ 外部工具为空，**且内置工具一个不少地照常装配**。

    变异：去掉 `loader.external_specs` 最外层那个 try/except ⇒ 变红
    （线上表现是「智能调度整个 500」，而不只是"外部工具不可用"）。
    """
    import octoever.mcp_ext.config_store as cs
    monkeypatch.setattr(cs, "load_config", lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _t: True)

    assert loader.external_specs("t_deg", _ctx()) == []
    names = [s.name for s in build_tools("t_deg", _ctx())]
    assert names == _BUILTIN, f"外部工具故障连累了内置工具：{names}"


def test_not_configured_means_builtin_tools_only():
    """完全没有配置（绝大多数部署的现状）⇒ 外部工具一个都不挂，**内置工具一个不少**。

    ⚠️ 这里走的是**真**的 `mcp_ext_enabled`（不 stub）：租户 `t_deg` 没有那一列 ⇒ 未开通 ⇒
    外部工具为空。承重墙 #3 在装配层的这一句 —— 但注意它守的是**外部工具那一半**：
    翻转 ⑥ 与"新增内置工具"之后，"装配结果与加本功能之前完全一致"这句已不再成立
    （内置清单变长了）。变的是清单长度，不变的是**外部工具为空**。
    """
    names = [s.name for s in build_tools("t_deg", _ctx())]
    assert names == _BUILTIN


# ═══════════════════════════════════════════════════════════
# 2. 租户开关先判 —— 不是为了省事，是为了**热路径不多查库**
# ═══════════════════════════════════════════════════════════

def test_tenant_switch_short_circuits_before_reading_config(monkeypatch):
    """🔴 租户开关**先判**：没开通的空间，连平台配置都不去读。

    为什么这个顺序值得一条用例：`load_config` 每次都要查一次库，
    而它在**每一次问答**的装配路径上。租户开关是进程内 TTL 缓存，
    先问它 ⇒ 绝大多数租户（没开通外部工具）在热路径上零额外查询。

    变异：把 `external_specs` 里两段调换顺序（先 `load_config` 再判租户）⇒ 变红。
    """
    import octoever.mcp_ext.config_store as cs

    calls: list[str] = []

    def _spy(**kw):
        calls.append("load_config")
        return {"enabled": True, "internal_host_allowlist": [], "servers": []}

    monkeypatch.setattr(cs, "load_config", _spy)
    monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _t: False)

    assert loader.external_specs("t_deg", _ctx()) == []
    assert calls == [], "租户没开通，却仍然去读了平台配置"


# ═══════════════════════════════════════════════════════════
# 3. 发现失败 ⇒ **不用陈旧缓存**；缓存过期 ⇒ **照用**（🔄 2026-10-01 拆开，见 docstring）
# ═══════════════════════════════════════════════════════════

def _server(sid="srv", *, url=_INTERNAL_URL, tools=None):
    """一个平台配置里的 server 条目（`load_config` 的产出形状）。

    ⚠️ 默认地址是**内网**的：本文件的所有失败路径都要求"在拨号之前就被拦下"，
    否则用例会真的去连 `mcp.example.com`（慢、且依赖外网）。
    """
    return {"id": sid, "url": url, "enabled": True,
            "tools": tools if tools is not None else {"q": {"enabled": True, "data_egress": "none"}},
            "crypt_failed": False, "headers": {}}


def _wire(monkeypatch, servers, *, off=None):
    import octoever.mcp_ext.config_store as cs
    cfg = {"enabled": True, "internal_host_allowlist": [], "servers": servers}
    monkeypatch.setattr(cs, "load_config", lambda **kw: cfg)
    monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _t: True)
    # 🔴 ⑥ 起空间侧还有一道**逐能力包**的闸门（`mcp_ext.disabled_skills`）。本文件测的是
    # **退化行为**（配置炸了 / 发现失败 / 缓存过期），全部发生在平台侧 ⇒
    # 这里一律让"空间一个包都没停用"（= 全开）。
    # ⚠️ 🔴 **这个默认值是退化值**：它与生产"库里没这个键"的回落**完全同形**
    # ⇒ 把下面那行 `monkeypatch.setattr` 整个删掉，本文件其余用例**仍然全绿**。
    # ⇒ 靠 `test_wired_space_gate_is_live`（本文件末尾）显式传一个**非空**停用集兜底。
    # **别把默认值改成非空** —— 那会让这里每一个测平台侧退化路径的用例被空间侧噪声污染。
    monkeypatch.setattr(loader, "mcp_ext_disabled_skills",
                        lambda _t: frozenset(off or ()))


def test_failed_discovery_clears_stale_cache_and_still_runs(monkeypatch):
    """🔴 发现失败 ⇒ 丢掉缓存里那份旧的 ⇒ **这一轮不装配**（不是用陈旧工具名硬撑）。

    变异：把 `refresh` 失败分支里的 `_CACHE.pop(...)` 去掉 ⇒
    这条断言会变红（旧缓存仍 fresh，工具照旧挂上）。
    """
    _wire(monkeypatch, [_server()])
    loader._CACHE["srv"] = loader._Entry(
        tools=[{"name": "q", "description": "", "schema": {"type": "object"}, "readonly": True}],
        expire_at=time.monotonic() + 60)
    assert [s.name for s in loader.external_specs("t_deg", _ctx())] == ["mcp__srv__q__q"]

    errors = asyncio.run(loader.refresh())

    assert "srv" in errors and errors["srv"], errors
    assert loader.external_specs("t_deg", _ctx()) == [], "发现失败后仍在用陈旧缓存装配"
    # 且**内置工具不受影响**（成对断言，见文件 docstring）
    assert [s.name for s in build_tools("t_deg", _ctx())] == _BUILTIN


def test_expired_cache_still_assembles_and_schedules_refresh(monkeypatch):
    """🔄 过期的缓存 ⇒ **照样挂**（用的是上次成功发现的那一份）+ **后台**刷一次。

    2026-10-01 翻案。这条**原先断言的是 `specs == []`**（"过期 = 当没有"）——
    它与"发现**失败**不挂"共用一个 `fresh()` 闸门，于是每 300s TTL 到点后的
    **第一次读**把**成功过**的远端清单也丢了：前端「可用能力」列表条数跳变
    （外部行整段消失）、而且**要刷新整页才好**（刷新时后台那轮早跑完了），
    可 `_CACHE` 里的 `tools` 一个都没少 —— 丢的从来不是坏数据。

    🔴 这条与上面 `test_failed_discovery_clears_stale_cache_and_still_runs`
    **必须成对**：那条守"失败不挂"，这条守"过期照挂"。少一条的话，把闸门改回
    `fresh()`、或者干脆改成恒真，都各有一种坏法是**绿的**。

    变异：装配闸门 `entry.usable()` → `entry.fresh()` ⇒ 本用例红（`specs` 变空）。
    """
    _wire(monkeypatch, [_server()])
    loader._CACHE["srv"] = loader._Entry(
        tools=[{"name": "q", "description": "", "schema": {"type": "object"}, "readonly": True}],
        expire_at=time.monotonic() - 1)          # 已过期，但上次发现是**成功**的

    async def _scenario():
        specs = loader.external_specs("t_deg", _ctx())
        task = loader._refresh_task
        if task is not None:
            await task          # 后台任务确实被排上了（且这一次调用**没有等它**）
        return specs, task

    specs, task = asyncio.run(_scenario())
    assert [s.name for s in specs] == ["mcp__srv__q__q"], \
        "过期缓存没被拿去装配 —— 成功过的数据被当成失败了"
    assert task is not None, "过期后没有安排后台刷新 ⇒ 这一份陈旧值会一直用下去"


def test_status_surfaces_last_error(monkeypatch):
    """`status()` 要把**最近一次失败的原文**带出来（它会被拼进给用户看的那句话）。"""
    _wire(monkeypatch, [_server()])
    asyncio.run(loader.refresh())
    st = loader.status()
    assert st["platform_enabled"] is True
    assert st["servers_configured"] == 1
    assert st["servers_ready"] == 0
    assert st["last_error"], "失败原因没被记下来 ⇒ 管理员只能翻日志"


def test_status_ready_and_discovered_agree_on_stale(monkeypatch):
    """🔴 同一个 `status()` 里 `servers_ready` 与 `discovered` **不许打架**（🔄 2026-10-01）。

    过期但**成功过**的条目：装配侧照挂（`_Entry.usable()`）⇒ 它当然算"就绪"。
    原先 `servers_ready` 用的是 `fresh()`、而 `discovered` 数的是 `e.tools`
    （**不看新鲜度**）⇒ 过期那一窗口里，同一屏上摆着「连通 0 · 工具 12」。
    两个数都是从 `_CACHE` 同一份快照上算的，说不一致就不一致。

    变异：`status()` 里的 `.usable()` → `.fresh()` ⇒ 本用例红（ready 变 0、discovered 仍是 1）。
    """
    _wire(monkeypatch, [_server()])
    loader._CACHE["srv"] = loader._Entry(
        tools=[{"name": "q", "description": "", "schema": {"type": "object"}, "readonly": True}],
        expire_at=time.monotonic() - 1)          # 已过期，但上次发现是**成功**的
    st = loader.status()
    assert st["discovered"] == 1, "工具数是 0 —— 那条过期条目里的工具被当成不存在了"
    assert st["servers_ready"] == 1, \
        "过期但**挂得上**的服务没被算成就绪 ⇒ 屏上是「连通 0 · 工具 1」这种自相矛盾"


# ═══════════════════════════════════════════════════════════
# 4. 探针：配了但用不了时的唯一自助排障入口
# ═══════════════════════════════════════════════════════════

def test_probe_reports_why_not_eligible(monkeypatch):
    """探针要**逐个工具**给出「为什么不能用」 —— 否则管理员只能翻日志。

    ⚠️ 这里刻意用一个**配都没配**的工具（`rw` 在 `tools` 里根本没有它那一行）：
    D24 之后"只读"不再是装配条件，🔄 2026-10-01 之后"数据出境口径"也不再是
    ⇒ 「rw 装不上」的原因只剩**没勾启用**这一条，而且要落在 `reason` 里
    （`note` 是提醒，不是拒绝理由）。

    🔴 **`rw` 是"缺键"的极端形态**（连 `tools` 那一行都没有）：它必须报 `tool_off`，
    ⛔ **不许**报出"没声明数据出境口径"那种已经退役的理由。
    """
    import octoever.mcp_ext.config_store as cs

    async def _fake_discover(server, **kw):
        return ([{"name": "ro", "description": "d", "schema": {"type": "object"},
                  "readonly": True}, {"name": "rw", "description": "d",
                  "schema": {"type": "object"}, "readonly": False}],
                60.0)

    monkeypatch.setattr(loader, "_discover_once", _fake_discover)
    monkeypatch.setattr(cs, "load_config", lambda **kw: {
        "enabled": True, "internal_host_allowlist": [], "servers": []})

    res = asyncio.run(loader.probe({
        "id": "srv", "url": "https://mcp.example.com/mcp",
        "tools": {"ro": {"enabled": True, "data_egress": "none"}},   # rw 一条都没配
    }))
    assert res["ok"] is True
    by = {t["name"]: t for t in res["tools"]}
    assert by["ro"]["eligible"] is True
    assert by["rw"]["eligible"] is False
    assert "启用" in by["rw"]["reason"]
    assert "出境" not in by["rw"]["reason"], (
        "报了「数据出境口径」—— 那道闸门 2026-10-01 已退役，它不该再出现在**拒绝理由**里")
    assert "只读" not in by["rw"]["reason"], (
        "只读已经降级成标签（D24）—— 它不该再出现在**拒绝理由**里")


def test_probe_separates_the_refusal_reason_from_the_side_effect_note(monkeypatch):
    """🔴 探针的输出里，**拒绝理由**（`reason`）与**副作用提醒**（`note`）是两件事。

    这是 D24 落地后最容易写错的一处：把"只读"从 reason 挪走时，很容易顺手
    整段删掉，于是管理员再也看不到"对方自己标成写操作"这个**唯一值得信**的信号。

    ⚠️ 判据要用**同一个工具**上两条都在的情形：未声明只读（⇒ note 非空）
    **且**没勾启用（⇒ reason 非空）—— 两栏各说各的，互不吞并。
    """
    import octoever.mcp_ext.config_store as cs

    async def _fake_discover(server, **kw):
        return ([{"name": "w", "description": "d", "schema": {"type": "object"},
                  "readonly": False, "side_effect": "write"},
                 {"name": "u", "description": "d", "schema": {"type": "object"},
                  "readonly": False, "side_effect": "unknown"}],
                60.0)

    monkeypatch.setattr(loader, "_discover_once", _fake_discover)
    monkeypatch.setattr(cs, "load_config", lambda **kw: {
        "enabled": True, "internal_host_allowlist": [], "servers": []})

    res = asyncio.run(loader.probe({"id": "srv", "url": "https://x/mcp", "tools": {}}))
    by = {t["name"]: t for t in res["tools"]}
    # 两个都没勾启用 ⇒ reason 一样；但三态必须**按对方自己说的**分开
    assert by["w"]["eligible"] is False and by["u"]["eligible"] is False
    assert by["w"]["side_effect"] == "write" and by["u"]["side_effect"] == "unknown", (
        "三态塌成两态了（write / unknown 混为一谈）")
    assert "副作用" in by["w"]["note"], "对方明说非只读 ⇒ 要提醒管理员"
    assert by["u"]["note"] == "", (
        "未表态**不是**警告 —— 标签栏已经写了「未声明」，再逐条刷一句话会把真警告淹掉")


def test_probe_error_has_no_credentials(monkeypatch):
    """🔴 探针失败的错误文本**不含凭据**（它会原样回给前端）。"""
    import octoever.mcp_ext.config_store as cs

    monkeypatch.setattr(cs, "load_config", lambda **kw: {
        "enabled": True, "internal_host_allowlist": [], "servers": []})
    res = asyncio.run(loader.probe({
        "id": "srv", "url": "http://10.0.0.5/mcp",     # 内网 ⇒ 被面 1 拦下
        "headers": {"Authorization": "Bearer super-secret"},
    }))
    assert res["ok"] is False
    assert "super-secret" not in str(res)


# ═══════════════════════════════════════════════════════════
# 5. 空工具集必须说清原因
# ═══════════════════════════════════════════════════════════

def _stub_features(monkeypatch, feats):
    """`build_tools` / `empty_toolset_reason` 都是**函数内** import ⇒ patch 源模块即可。"""
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def test_reason_distinguishes_not_configured_from_not_ready(monkeypatch):
    """🔴 三支文案必须**互不相同**，因为排障路径完全不同：

    · 模块没开通 ⇒ 去空间管理开开关；
    · 平台未配置任何外部服务 ⇒ 去配；
    · 配了但都不可用 ⇒ 去查外部服务通不通 / 去点「检测」。
    """
    import octoever.mcp_ext.config_store as cs

    _stub_features(monkeypatch, {"nl2sql": False})
    assert "数据问答" in empty_toolset_reason("t_deg")        # 模块没开通（优先级最高）

    _stub_features(monkeypatch, {"nl2sql": True})
    monkeypatch.setattr(cs, "load_config", lambda **kw: {
        "enabled": True, "internal_host_allowlist": [], "servers": []})
    r1 = empty_toolset_reason("t_deg")
    assert "未配置" in r1, r1

    monkeypatch.setattr(cs, "load_config", lambda **kw: {
        "enabled": True, "internal_host_allowlist": [], "servers": [_server()]})
    r2 = empty_toolset_reason("t_deg")
    assert "不可用" in r2, r2
    assert r1 != r2


def test_reason_falls_back_when_status_explodes(monkeypatch):
    """解释失败也不该让问答失败（这一层同样是「绝不抛」）。"""
    import octoever.mcp_ext.config_store as cs
    _stub_features(monkeypatch, {"nl2sql": True})
    monkeypatch.setattr(cs, "load_config", lambda **kw: (_ for _ in ()).throw(RuntimeError("x")))
    assert "没有可用的工具" in empty_toolset_reason("t_deg")


def test_wired_space_gate_is_live(monkeypatch):
    """🔴 **夹具自检**：`_wire(off=...)` 真的被装配路径读到了（第四道闸门存在）。

    为什么单独要这一条：`_wire` 的**默认值与生产回落值相同**（空停用集 = 全开）
    ⇒ 把夹具里那行 `monkeypatch.setattr` 整个删掉，本文件其余用例**仍然全绿**。
    这条是唯一会因此变红的地方。

    变异（两种都会红）：删掉夹具里那行 setattr；把 `loader.py` 里
    `if skill_key(...) in space_disabled: continue` 摘掉。
    """
    _wire(monkeypatch, [_server(tools={"q": {"enabled": True, "data_egress": "none"},
                                       "r": {"enabled": True, "data_egress": "none"}})],
          off={"srv/q"})
    loader._CACHE["srv"] = loader._Entry(
        tools=[{"name": "q", "description": "", "schema": {"type": "object"}, "readonly": True},
               {"name": "r", "description": "", "schema": {"type": "object"}, "readonly": True}],
        expire_at=time.monotonic() + 60)
    # 🔴 断言「**只**少这一个」：写成 `== []` 的话"一个元素就全灭"也能过。
    assert [s.name for s in loader.external_specs("t_deg", _ctx())] == ["mcp__srv__r__r"]
