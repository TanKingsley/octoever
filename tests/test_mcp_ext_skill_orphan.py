"""**孤儿能力包**的信号（⑥ D12）：包指向的远端工具在发现结果里没有了。

两个出口，都**不进 `status()`**：
· `loader.orphans_by_server()` —— 管理面 `GET /api/v1/admin/mcp-ext` 的顶层 `orphans`；
· `loader.probe()` —— 探针那一屏的 `orphans`（用**本次**发现的结果算）。

## 🔴 为什么不做进 `status()`

`status()` 的键集合被 `test_mcp_ext_status_keys.py` 钉死为**恰好 10 个**，且它在
`empty_toolset_reason` 的**热路径**上；而孤儿要遍历「全部 server × 缓存条目」——
放进去等于**每问一次都算一遍**，可绝大多数空间根本没用外部工具。

## 🔴 判据是 `entry is not None and not entry.error`，**不是** `entry.fresh()`

`fresh()` = `bool(tools) and monotonic() < expire_at`。
· **发现失败**时 `refresh()` 会 `_CACHE.pop(sid)` 后写 `_Entry(error=err)`
  （`tools` 默认空）⇒ "发现失败不报孤儿"是**结构性**的，不需要额外判断；
· 但 `fresh()` 要求**还有工具且没过期** ⇒ **陈旧但成功的条目恒为 False**
  ⇒ 拿它当闸门会让这个信号**几乎永远不出现**（而管理员打开那一屏就是为了看它）。

## ⚠️ 已知副作用（**接受**）

远端把工具**全删了** ⇒ `tools` 为空 ⇒ `fresh()` 为假、`error` 为空 ⇒ 这里**照报**
（所有包都是孤儿）。保守方向正确：宁可漏报，也不能把「远端挂了」误报成
「你的工具被下架了」—— 管理员会去删一个本来正确的配置。
"""

from __future__ import annotations

import asyncio
import time

import pytest

from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import loader

_OK = {"enabled": True, "data_egress": "none"}


def _packs(*ids, tool="q"):
    return [{"id": i, "tool": tool, "enabled": True} for i in ids]


@pytest.fixture
def wired(monkeypatch):
    def _wire(servers, *, off=None):
        cfg = {"enabled": True, "internal_host_allowlist": [], "servers": servers}
        monkeypatch.setattr(cs, "load_config", lambda **kw: cfg)
        monkeypatch.setattr(loader, "mcp_ext_enabled", lambda _t: True)
        # 🔴 空间侧那道闸门（⑥）是**停用表**，默认空集 = 全开 —— 本文件测的是**孤儿**
        # 信号，不是空间侧那道闸门 ⇒ 默认全开。
        # ⚠️ 🔴 **这个默认值是退化值**（与生产"库里没这个键"的回落同形）⇒ 删掉这一行，
        # 本文件其余用例仍然全绿。靠 `test_wired_space_gate_is_live`（文件末尾）兜底。
        monkeypatch.setattr(loader, "mcp_ext_disabled_skills",
                            lambda _t: frozenset(off or ()))
        return cfg

    return _wire


@pytest.fixture(autouse=True)
def _clean():
    loader.invalidate()
    yield
    loader.invalidate()


def _server(sid="srv", *, tools=("q",), skills=None, enabled=True):
    return {"id": sid, "url": "https://mcp.example.com/mcp", "enabled": enabled,
            "tools": {t: dict(_OK) for t in tools},
            "skills": skills if skills is not None else _packs("a"),
            "crypt_failed": False, "headers": {}}


def _seed(sid, names, *, error="", expire_in=60.0):
    loader._CACHE[sid] = loader._Entry(
        tools=[{"name": n, "description": "", "schema": {"type": "object"},
                "readonly": True} for n in names],
        expire_at=time.monotonic() + expire_in, error=error)


def _orphans():
    return loader.orphans_by_server()


# ═══════════════════════════════════════════════════════════
# 1. 什么时候有信号
# ═══════════════════════════════════════════════════════════

def test_stale_but_successful_entry_still_reports(wired):
    """🔴 **陈旧但成功**的发现结果照样报孤儿（这就是不能用 `fresh()` 的那条）。

    `fresh()` 在这种条目上恒为 False（`expire_at` 已经过去）⇒ 用它当闸门时
    这个管理员**唯一能自助查这件事**的信号就几乎永远不出现。
    变异：把判据改成 `entry.fresh()` ⇒ 本用例红。
    """
    wired([_server(skills=_packs("a", tool="q") + _packs("b", tool="gone"))])
    _seed("srv", ["q"], expire_in=-1)                    # 已过期，但发现是**成功**的
    assert _orphans() == {"srv": [{"skill_id": "b", "remote_tool": "gone"}]}, \
        "陈旧但成功的条目没报孤儿（或把好包也报成了孤儿）"


def test_all_gone_still_reports(wired):
    """远端把工具**全删了** ⇒ 每个包都是孤儿（已知副作用，接受）。"""
    wired([_server(skills=_packs("a", "b"))])
    _seed("srv", [])
    assert len(_orphans()["srv"]) == 2


def test_no_orphans_no_key(wired):
    """没有孤儿的服务**不出现**在那个 dict 里（前端不用判空数组）。"""
    wired([_server(tools=("q",), skills=_packs("a", tool="q"))])
    _seed("srv", ["q"])
    assert _orphans() == {}


def test_only_non_empty_servers_listed(wired):
    """一台有孤儿、一台没有 ⇒ 只有前者出现（逐服务独立，不是一个全局布尔）。"""
    wired([_server(sid="a", tools=("q",), skills=_packs("x", tool="q")),
           _server(sid="b", tools=("r",), skills=_packs("y", tool="gone"))])
    _seed("a", ["q"])
    _seed("b", ["r"])
    assert set(_orphans()) == {"b"}


# ═══════════════════════════════════════════════════════════
# 2. 🔴 反向断言：**发现失败**不许报孤儿（本文件最重要的一条）
# ═══════════════════════════════════════════════════════════

def test_discovery_failure_never_reports_orphans(wired):
    """🔴 发现**失败** ⇒ **一个字都不许报**。

    为什么这条比正向那条重要：把"远端挂了"误报成"你的工具被下架了"，
    管理员会照着这个信号去**删一个本来正确的配置** —— 而远端恢复之后，
    那个工具**再也不会回来**（配置已经删了）。
    变异：判据里去掉 `or entry.error` 那半（或改成只看 `entry is None`）⇒ 本用例红。
    """
    wired([_server(skills=_packs("a"))])
    _seed("srv", [], error="连接超时")          # 发现失败：空工具表 + error
    assert _orphans() == {}, "发现失败被报成了孤儿"


def test_cold_cache_reports_nothing(wired):
    """**冷缓存**（根本没有条目）⇒ 不报（"还没发现过"不是"远端没有这个工具"）。

    这是"为什么不能只看 `tools` 为空"的另一半：`_Entry()` 的默认 `tools=[]`，
    与"发现成功但对方真的没工具"在数据上同形。
    """
    wired([_server(skills=_packs("a"))])
    assert _orphans() == {}


def test_disabled_server_is_not_reported(wired):
    """关掉的服务不报孤儿（它本来就不装配，报出来是噪声）。"""
    wired([_server(skills=_packs("a", tool="gone"), enabled=False)])
    _seed("srv", ["q"])
    assert _orphans() == {}


def test_orphan_signal_never_raises(wired, monkeypatch):
    """🔴 这个信号是"锦上添花"的 ⇒ 它自己炸了不许影响调用方（管理面端点没有兜底）。

    变异：去掉 `orphans_by_server` 最外层那个 try/except ⇒ 本用例红
    （线上表现是整个管理面 500，而病因只是"统计孤儿"这一步）。
    """
    monkeypatch.setattr(cs, "skills_of",
                        lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    _seed("srv", ["q"])
    assert _orphans() == {}


# ═══════════════════════════════════════════════════════════
# 3. 探针：用**本次**发现的结果算，且四个出口形状统一
# ═══════════════════════════════════════════════════════════

def _probe(server, found):
    async def _fake(_s, **kw):
        return found, 300.0
    return _fake


def test_probe_uses_this_run_result_not_the_cache(wired, monkeypatch):
    """🔴 探针的 `orphans` 用**本次**发现结果算，**不是**查缓存。

    管理员点"重新检测"的**全部意义**就是"以现在这一刻为准"。拿缓存算的话，
    刚修好的孤儿会继续显示为孤儿 —— 而那一屏的全部作用就是让他确认"现在好了"。
    变异：把 `orphans` 改成 `orphans_by_server().get(sid, [])` ⇒ 本用例红。
    """
    srv = _server(skills=_packs("a", tool="q"))
    wired([srv])
    _seed("srv", [])                       # 缓存里**没有** q（陈旧）
    monkeypatch.setattr(loader, "_discover_once",
                        _probe(srv, [{"name": "q", "description": "", "readonly": True,
                                      "schema": {"type": "object"}}]))
    out = asyncio.run(loader.probe(srv))
    assert out["ok"] is True
    assert out["orphans"] == [], "探针用的是缓存，而不是本次发现的结果"


def test_probe_reports_orphans_from_this_run(wired, monkeypatch):
    """反向（成对）：本次结果里**确实没有**那个工具 ⇒ 报出来。"""
    srv = _server(skills=_packs("a", tool="gone"))
    wired([srv])
    monkeypatch.setattr(loader, "_discover_once",
                        _probe(srv, [{"name": "q", "description": "", "readonly": True,
                                      "schema": {"type": "object"}}]))
    out = asyncio.run(loader.probe(srv))
    assert out["orphans"] == [{"skill_id": "a", "remote_tool": "gone"}]


@pytest.mark.parametrize("server,found", [
    # ① 地址被内网闸门拒（探针在拨号前就返回）
    ({"id": "srv", "url": "http://10.0.0.5/mcp", "enabled": True, "tools": {},
      "skills": _packs("a"), "headers": {}}, None),
    # ② 凭据解密失败
    ({"id": "srv", "url": "https://mcp.example.com/mcp", "enabled": True, "tools": {},
      "skills": _packs("a"), "crypt_failed": True, "headers": {}}, None),
])
def test_probe_failure_exits_carry_an_empty_orphans_key(wired, server, found):
    """🔴 三个失败出口**都带** `orphans: []` —— 形状统一，前端不必判键是否存在。

    （前端拿 `undefined` 去 `v-for` 在某些写法下会渲染出"一条空行"，
    而那一屏的信息密度已经很高了。）
    变异：失败出口不写这个键 ⇒ 本用例红。
    """
    wired([server])
    out = asyncio.run(loader.probe(server))
    assert out["ok"] is False
    assert out["orphans"] == []
    # `tools` 数组**一个字不动**（既有探针用例与那一屏的渲染都靠它）
    assert out["tools"] == []


def test_probe_connection_error_also_carries_orphans(wired, monkeypatch):
    """第三个失败出口：连接异常（`_discover_once` 抛）。"""
    srv = _server(skills=_packs("a"))
    wired([srv])

    async def _boom(_s, **kw):
        raise RuntimeError("连不上")

    monkeypatch.setattr(loader, "_discover_once", _boom)
    out = asyncio.run(loader.probe(srv))
    assert out["ok"] is False and out["orphans"] == [] and out["tools"] == []


def test_wired_space_gate_is_live(wired):
    """🔴 **夹具自检**：`off=` 真的被装配路径读到了（第四道闸门存在）。

    为什么单独要这一条：夹具的**默认值与生产回落值相同**（空停用集 = 全开）
    ⇒ 把夹具里那行 `monkeypatch.setattr` 整个删掉，本文件其余用例**仍然全绿**
    （它们测的是孤儿信号，与空间侧闸门无关）。这条是唯一会因此变红的地方。

    变异（两种都会红）：删掉夹具里那行 setattr；把 `loader.py` 里
    `if skill_key(...) in space_disabled: continue` 摘掉。
    """
    wired([_server(tools=("q", "r"), skills=_packs("a", tool="q") + _packs("b", tool="r"))],
          off={"srv/a"})
    _seed("srv", ["q", "r"])
    # 🔴 断言「**只**少这一个」：写成 `== []` 的话"一个元素就全灭"也能过。
    assert [s.name for s in loader.external_specs("t_orph", None)] == ["mcp__srv__b__r"]
