"""🔴 **降级可见**（P1-1 / P1-2，2026-10-10 技术评测报告）：

- P1-1：外部工具**整批**没挂上时，用户必须得到一句话 —— 原先只有 `logger.warning`。
- P1-2：断点快照**落库失败**时必须当场告诉用户 —— 原先要等到点「继续」拿 409 才知道。
- P1-4：成本归属的 `label` 必须是**任务 id**（不是恒定的字面量 `"agent"`）。

## 为什么单独一个文件

这三条是**同一类**改动：**"某件事静默失败了" ⇒ 给一条可见信号**。它们各自的落点分散在
`agent/tools.py` / `agent/loop.py`，但守的是同一条纪律 ——「为空/失败必须给原因」。
（同族先例：`tools.py::empty_toolset_reason`，它的五种出口由 `test_agent_tools.py` 守。）

## 变异说明（本仓铁律：**没红的用例是空用例**）

| 用例 | 变异 | 应该怎么红 |
|---|---|---|
| `test_挂了外部工具就闭嘴` | 去掉 `external_tools_note` 第一行的前缀判断 | 变红（会去读 `status()`，而本用例把它换成抛异常的桩） |
| `test_平台没开_或没配服务` | 去掉那两支行 | 变红（会报出"都不配置"的假警报） |
| `test_空间自己关了外部工具` | 去掉 `mcp_ext_enabled` 那一支 | 变红（用户自己关的闸被说成故障） |
| `test_超配额优先于不可用` | 把配额那支挪到 `servers_ready <= 0` 之后 | 变红（额度用完被说成"服务不可用"，处置方向相反） |
| `test_服务都不可用` | 去掉 `ready <= 0` 那支 | 变红（落到兜底，指向"去挂包"这个不存在的操作） |
| `test_没发现到任何工具` | 去掉 `discovered <= 0` 那支 | 变红（同上） |
| `test_被空间把包全停用了` | 去掉 `avail and not usable` 那支 | 变红（说成"你没挂包"） |
| `test_run_agent_两条出口都在` | 把 `note = ...` 改回 `"" if specs else ...` | 变红（AST 里找不到 `external_tools_note`） |
| `test_save_checkpoint_带上了推流回调` | 去掉调用点的 `on_event=emit` | 变红 |
| `test_成本_label_是任务_id` | 把 `label=lbl` 改回 `label="agent"` | 变红 |
| `test_成本_label_兜底` | 去掉 `or "agent"` | 变红（降级路径上会写成空串） |
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

import octoever.agent.loop as L
from octoever.agent.registry import ToolCtx
from octoever.agent.tools import external_tools_note

_LOOP_SRC = Path(L.__file__).read_text(encoding="utf-8")

#: `loader.status()` 的**健康**形状（各用例只覆盖自己关心的那几个键）。
_BASE = {
    "platform_enabled": True,
    "servers_configured": 1,
    "servers_ready": 1,
    "discovered": 3,
    "last_error": "",
    "quota_limit": 0,
    "quota_used": 0,
    "breaker_open_servers": [],
}


def _st(**kw) -> dict:
    return {**_BASE, **kw}


def _builtin(name: str = "sql_query") -> SimpleNamespace:
    return SimpleNamespace(name=name)


def _external() -> SimpleNamespace:
    return SimpleNamespace(name="mcp__s1__p1__do")


@pytest.fixture
def _patch(monkeypatch):
    """把 `loader` 的三个观测点换成桩（**只打桩，不装真库**）。"""

    def _install(status=None, enabled=True, gates=(3, 3)):
        status = _st() if status is None else status
        monkeypatch.setattr("octoever.mcp_ext.loader.status", lambda tid: status)
        monkeypatch.setattr("octoever.mcp_ext.loader.mcp_ext_enabled", lambda tid: enabled)
        monkeypatch.setattr("octoever.mcp_ext.loader.skills_gate_summary", lambda tid: gates)

    return _install


# ═══════════════════════════════════════════════════════════
#  1. 正常态：**一个字都不说**（说出去就是噪音）
# ═══════════════════════════════════════════════════════════

def test_挂了外部工具就闭嘴(monkeypatch):
    """🔴 只要挂上了**任何一个**外部工具 ⇒ 返回 `""`。

    这条同时守**代价**：健康路径上**不读 `status()`**。所以这里的桩是**抛异常**的 ——
    真去读了就会当场炸，而不是"多查一次库"这种看不出来的便宜。
    """
    def _boom(tid):
        raise AssertionError("外部工具已经挂上了，这一行不该走到 status()")

    monkeypatch.setattr("octoever.mcp_ext.loader.status", _boom)
    assert external_tools_note("t1", [_builtin(), _external()]) == ""


def test_平台没开_或没配服务(_patch):
    """平台没开通 / 平台一个服务都没配 ⇒ **不说**。

    与工具集为空那支**刻意相反**：那边总要说点什么（否则用户只看到"答非所问"），
    这边内置工具还在、模型答得出话 —— 把"你还没配外部工具"推给每个普通用户是噪音。
    """
    _patch(status=_st(platform_enabled=False))
    assert external_tools_note("t1", [_builtin()]) == ""
    _patch(status=_st(servers_configured=0))
    assert external_tools_note("t1", [_builtin()]) == ""


def test_空间自己关了外部工具(_patch):
    """本空间把「外部工具」这整个闸关掉 ⇒ 不说（是人的动作，且当场可见）。"""
    _patch(enabled=False)
    assert external_tools_note("t1", [_builtin()]) == ""


# ═══════════════════════════════════════════════════════════
#  2. 六支要说的话（顺序 = 可行动性）
# ═══════════════════════════════════════════════════════════

def test_超配额优先于不可用(_patch):
    """🔴 超配额必须排在"服务都不可用"**之前**。

    配额用尽时 `servers_ready` 也恰好是 0（装配层同形）⇒ 排后面就永远命中不了，
    新写的文案是**死代码**。而两句的处置方向正好相反：等明天 / 去修服务。
    """
    _patch(status=_st(quota_limit=100, quota_used=100, servers_ready=0, discovered=0))
    out = external_tools_note("t1", [_builtin()])
    assert "已达上限" in out and "明日自动恢复" in out
    assert "不可用" not in out


def test_正在跳闸(_patch):
    _patch(status=_st(breaker_open_servers=["s1"], servers_ready=0, discovered=0))
    out = external_tools_note("t1", [_builtin()])
    assert "暂时暂停" in out and "s1" in out


def test_服务都不可用(_patch):
    _patch(status=_st(servers_ready=0, discovered=0, last_error="connect timeout"))
    out = external_tools_note("t1", [_builtin()])
    assert "1 个外部服务" in out and "connect timeout" in out


def test_没发现到任何工具(_patch):
    """服务是通的，但一个工具都没发现到 ⇒ 指向"重新检测"，⛔ 不是"去挂包"。"""
    _patch(status=_st(servers_ready=1, discovered=0))
    out = external_tools_note("t1", [_builtin()])
    assert "重新检测" in out and "挂上任何能力包" not in out


def test_被空间把包全停用了(_patch):
    """`avail and not usable` ⇒ "你去重启用"，与"你还没挂包"是两句不同的话。"""
    _patch(gates=(3, 0))
    out = external_tools_note("t1", [_builtin()])
    assert "把全部能力包都停用了" in out


def test_没挂任何能力包(_patch):
    """兜底：服务通了、工具发现了、包也没被停 ⇒ 剩下唯一解释是"没挂上去"。"""
    _patch()
    out = external_tools_note("t1", [_builtin()])
    assert "没有挂上任何能力包" in out


def test_两支互斥_工具集为空时不走这个函数(_patch):
    """⛔ 本函数**不是**给"工具集为空"用的 —— 那种情况归 `empty_toolset_reason`。

    判据在调用点（`"" if specs else ...` 的反面）。这条只钉住一件事：
    空 `specs` 时本函数**也**返回 `""`（前缀判断先失败），不会抢那一支的话。
    变异：把前缀判断改成"`specs` 里没有 mcp__ 就继续说" ⇒ 这里会冒出一句话。
    """
    _patch()
    assert external_tools_note("t1", []) == ""


# ═══════════════════════════════════════════════════════════
#  3. 接线（AST）—— 判据写了 ≠ 装置接上了
# ═══════════════════════════════════════════════════════════

def _func(name: str):
    for node in ast.walk(ast.parse(_LOOP_SRC)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"loop.py 里找不到 {name}")


def test_run_agent_两条出口都在():
    """🔴 `run_agent` 里那条 `note` 必须**两支都有**。

    只有 `empty_toolset_reason` 一支的话，**内置工具还在 ⇒ `specs` 非空 ⇒ 它永远不触发**
    —— 这正是 P1-1 的缺口本身（"管理员配完 server 什么都没发生"）。
    """
    calls = {c.func.id for c in ast.walk(_func("run_agent"))
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    assert "empty_toolset_reason" in calls
    assert "external_tools_note" in calls, "非空那一支没接上 ⇒ 外部工具整批丢了也不说话"


def test_save_checkpoint_带上了推流回调():
    """🔴 P1-2：`_save_checkpoint` 的调用点必须把 `emit` 传进去。

    少了它，落库失败就只有一条 `logger.warning` —— 界面上是一次**看不出异常的暂停**，
    用户点「继续」才拿到 409。
    """
    kws = [k.arg for c in ast.walk(_func("run_agent"))
           if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
           and c.func.id == "_save_checkpoint" for k in c.keywords]
    assert "on_event" in kws, "调用点没传 emit ⇒ 那条提示发不出去"


def test_落库失败真的会发一帧_think(monkeypatch, caplog):
    """把 `store.save_checkpoint` 打成抛异常 ⇒ `on_event` 必须收到一帧 `think`。"""
    from octoever.agent.events import STAGE_THINK

    seen: list[dict] = []

    class _Store:
        def save_checkpoint(self, *a, **kw):
            raise RuntimeError("disk full")

    L._save_checkpoint(_Store(), "t-1", [], [], [], 1, "q", ToolCtx(tenant_id="t1"),
                       on_event=seen.append)
    assert len(seen) == 1, seen
    assert seen[0]["stage"] == STAGE_THINK
    assert "无法恢复" in seen[0]["text"]
    assert seen[0]["step"] == "0"   # 事件 schema 要求这对键同时在


def test_推流失败不连累落库失败(monkeypatch):
    """⛔ `on_event` 自己抛异常时，`_save_checkpoint` **不许**跟着抛。

    两件事是两件事：推流坏了，快照该没落库还是没落库 —— 用户的排障不能因为
    推送通道出问题而多一条假的崩溃。
    """
    class _Store:
        def save_checkpoint(self, *a, **kw):
            raise RuntimeError("disk full")

    def _bad_emit(_evt):
        raise RuntimeError("SSE 断了")

    L._save_checkpoint(_Store(), "t-1", [], [], [], 1, "q", ToolCtx(tenant_id="t1"),
                       on_event=_bad_emit)   # 不抛就是通过


# ═══════════════════════════════════════════════════════════
#  4. 成本归属（P1-4）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _capture(monkeypatch):
    seen: dict = {}

    class _Proxy:
        def set_context(self, **kw):
            seen.update(kw)

    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm", lambda **kw: object())
    monkeypatch.setattr(L, "wrap_llm", lambda inner, **kw: seen.update(kw) or _Proxy())
    return seen


def test_成本_label_是任务_id(_capture):
    """🔴 `label` 一路落到 `cost_records.task_id`/`task_name`（`cost/store.py:1716`）。

    恒为 `"agent"` 的话，一个空间的所有 agent 成本都压在同一个 key 上，
    明细里答不出"这条是哪次任务花的"。
    """
    L._build_agent_llm(ToolCtx(tenant_id="t1"), [], "task-42")
    assert _capture["label"] == "task-42"


def test_成本_label_兜底(_capture):
    """🔴 `or "agent"` **必须留着**：建行失败时的降级路径 `task_id=""`。

    没有兜底 ⇒ 那一档的成本记录 `task_id` 是空串，成本页上会出现一撮
    **无法归属**的行（比归错更糟：连"是 agent 花的"都看不出来）。
    """
    L._build_agent_llm(ToolCtx(tenant_id="t1"), [], "")
    assert _capture["label"] == "agent"
