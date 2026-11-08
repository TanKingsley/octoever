"""`run_subagent`（子智能体）的判据 —— 设计稿 `docs/agent-compute-sandbox-design.md` §5.1 / §5.3。

## 本文件守的六条不变式（每条坏了都**没有红灯**，只有"模型在胡说"）

1. 🔴 **只读白名单**：子智能体拿不到写工具。
   点名的工具不在白名单里时**必须明确拒绝**（⛔ 别静默丢掉 —— 丢了模型会
   以为自己有那个工具，然后写出一条"已用 X 查过"的假结论）。
2. 🔴 **递归深度 2**（2026-11-08 用户拍板：父 → 子 → 孙）：
   `ctx.subagent_depth >= 2` ⇒ 直接拒绝，且**不调用** `run_agent`。
   第一道防线是 `_spawn_subagent` 造子 ctx 时把 `run_subagent` 滤掉
   （那一层看不到这个工具），这一层是第二道 —— 防模型凭记忆瞎调。
3. 🔴 **预算只许收紧**：平台设置（`agent_subagent_max_iters` /
   `agent_subagent_max_seconds`）是上限，模型传参只能往下压；且 `run_agent` 的
   `limit_iters` / `limit_seconds` **只做 `min()`**（⛔ 不能把租户预算放大）。
   两档**每次派发现读** —— 改设置当场生效，不用重启。
4. 🔴 **子运行是另一个上下文**：`query_results` / `last_query` 必须是**新对象**。
   共享的话，子智能体查到的 q1 会挤进父层登记簿，父层随后拿它去做代码执行/画图，
   而**没有任何地方会报错**。
5. 🔴 **成本归属父任务**：`run_agent` 入口把 `task_id` 填进 `ctx`，`_run_subagent`
   再把它传给子运行（`store=None` ⇒ 只影响成本标签，不碰父任务那一行）。
6. 🔴 **取消必须传播**：父循环 cancel 这次调用时 `CancelledError` 要**原样抛出去**；
   被 `except Exception` 吃掉的话，父任务"已暂停"而子智能体还在后台烧 token。

⚠️ 全部用例都不碰真实 `data/`、不调真实模型（同 `tests/test_agent_loop.py` 的脚手架）。
"""

from __future__ import annotations

import asyncio
import json
import time

import pytest
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

import octoever.agent.loop as L
from octoever.agent import tools as T
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.config import settings

TENANT = "t-subagent"
USER = "u-subagent"
CONV = "c-subagent-1"


# ── 夹具 ──────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """钉住模块闸门与停用表。

    ⚠️ 不钉的话：模块闸门**缺键 = 开**、停用表**缺键 = 全开** ⇒ 用例照样绿，
    但走的不是"全模块开 + 无停用"这一档。
    """
    import octoever.utils.tenant_features as tf
    import octoever.utils.tenant_mcp_ext as tme

    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": False,
                                      "crawl": False, "extraction": False})
    monkeypatch.setattr(tme, "builtin_tools_off", lambda _tid: frozenset())


@pytest.fixture
def tenant():
    """建一个空间（每个用例从"没有配额记录"的干净状态出发）。"""
    from octoever.utils.tenant_store import get_tenant_store

    store = get_tenant_store()
    if not store.exists(TENANT):
        store.create(TENANT, "子智能体测试", "")
    return TENANT


def _ctx(**kw) -> ToolCtx:
    return ToolCtx(tenant_id=TENANT, username=USER, conversation_id=CONV, **kw)


def _run(args: dict, ctx: ToolCtx) -> str:
    return asyncio.run(T._run_subagent(args, ctx))


#: `run_agent` 的正常返回形状（只保留 `_run_subagent` 真正读的那几个键）。
_OK = {
    "answer": "子结论：A 库有 3 张业务表。",
    "iters": 2, "elapsed_ms": 120, "unfinished": "", "note": "",
}


def _fake_agent(monkeypatch, *, result=None, exc=None):
    """把子运行换成可观察的假函数（`_run_subagent` 里是**函数内 import** ⇒ 打 L 上的属性即可）。"""
    calls: list[dict] = []

    async def _run_agent(question, ctx, **kw):
        calls.append({"question": question, "ctx": ctx, **kw})
        if exc is not None:
            raise exc
        return dict(result if result is not None else _OK)

    monkeypatch.setattr(L, "run_agent", _run_agent)
    return calls


def _no_agent(monkeypatch):
    """断言"根本没走到子运行"：一旦被调用就**炸**。"""

    async def _boom(*a, **kw):  # pragma: no cover —— 走到就是用例失败
        raise AssertionError("这条路径不该调用 run_agent")

    monkeypatch.setattr(L, "run_agent", _boom)


# ── 1. 装配：默认装、且是只读 ────────────────────────────────────────────────

def test_run_subagent_is_readonly_and_assembled_by_default(tenant):
    """默认装配（不需要 opt-in）+ `readonly=True`（否则 `space_toggleable` 静默丢弃）。

    变异 SUB-1：把 `RUN_SUBAGENT` 的 `readonly` 改成 `False` 而不补另两把钥匙
    ⇒ 装配结果里没有它 ⇒ 本用例红。
    """
    names = [s.name for s in T.build_tools(TENANT, _ctx())]
    assert "run_subagent" in names, (
        "默认没有装配 run_subagent —— 要么被 `space_toggleable` 静默丢了（readonly 写错），"
        "要么 build_tools 那行被删了"
    )
    spec = T.TOOL_REGISTRY["run_subagent"]
    assert spec.readonly is True
    assert spec.needs_approval is False
    assert spec.replayable is False, "⛔ 子运行可能已经花掉配额与 token，不重放"
    assert spec.untrusted_output is True, "摘要可能夹带子智能体抄回来的第三方原文"


def test_白名单包含表结构与指标口径四个只读工具():
    """2026-11-08 第三次真跑：子任务正是「查清案件数量的口径、涉及哪几张表」，
    而白名单里**只有** `sql_query` / `kb_search` / `dataset_*` —— 它没有
    `schema_describe` / `schema_preview` / `metrics_dictionary` / `metric_query`
    ⇒ 3 轮 7 次查询全花在拿 `sql_query` 猜表名上，到点被掐断。

    变异 SUB-20：把这四个从 `_SUBAGENT_ALLOWED_TOOLS` 里删掉 ⇒ 本用例红
    （症状只有"派了也查不明白"，没有别的红灯）。
    """
    for name in ("schema_describe", "schema_preview",
                 "metrics_dictionary", "metric_query"):
        assert name in T._SUBAGENT_ALLOWED_TOOLS, (
            f"{name} 不在子智能体白名单里 —— 它查表结构/口径只能靠猜")
        assert T.TOOL_REGISTRY[name].readonly is True
    # 🔴 派发说明书**必须跟着白名单走**（⛔ 别手抄第二份）：
    # 两边漂移的形态是「模型被告知没有这些工具」⇒ 它干脆不派。
    desc = T.RUN_SUBAGENT.description
    for name in ("schema_describe", "metrics_dictionary"):
        assert name in desc, f"run_subagent 的说明书没提 {name}"


def test_白名单里没有它自己():
    """递归的第一道防线：`_SUBAGENT_ALLOWED_TOOLS` 里绝不能有 `run_subagent`。"""
    assert "run_subagent" not in T._SUBAGENT_ALLOWED_TOOLS
    # 白名单里的每一个都必须真的存在且只读（拼错一个名字 = 子运行静默少一个工具）
    for name in T._SUBAGENT_ALLOWED_TOOLS:
        spec = T.TOOL_REGISTRY[name]
        assert spec.readonly is True, f"{name} 不是只读，不该进子智能体白名单"


# ── 2. build_tools 的白名单收窄 ───────────────────────────────────────────────

def test_build_tools_按_ctx_白名单收窄(monkeypatch):
    """`ctx.subagent_tools` 给了 ⇒ 只留白名单里的（模块闸门仍然先生效）。

    变异 SUB-2：删掉 `build_tools` 末尾那个 `if ctx.subagent_tools is not None` 过滤
    ⇒ 子智能体拿到全部工具 ⇒ 本用例红。
    """
    import octoever.utils.tenant_features as tf

    monkeypatch.setattr(tf, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": True,
                                      "crawl": True, "extraction": True})
    ctx = _ctx(subagent_tools=("sql_query", "dataset_filter"))
    names = [s.name for s in T.build_tools(TENANT, ctx)]
    assert names == ["sql_query", "dataset_filter"], (
        f"白名单没生效（拿到 {names}）—— 子智能体会看到并调用它不该有的工具"
    )

    # 🔴 模块闸门**先生效**：白名单点名的工具如果模块没开通，照样不装
    import octoever.utils.tenant_features as tf2

    monkeypatch.setattr(tf2, "get_features",
                        lambda _tid: {"agent": True, "nl2sql": False,
                                      "crawl": False, "extraction": False})
    names2 = [s.name for s in T.build_tools(TENANT, _ctx(subagent_tools=("sql_query",)))]
    assert names2 == [], "白名单不该绕过模块闸门"


def test_主智能体不受白名单影响(tenant):
    """`subagent_tools is None` ⇒ 与今天逐字节一致（主链路零风险的证据）。"""
    plain = [s.name for s in T.build_tools(TENANT, _ctx())]
    assert "run_subagent" in plain and "file_export" in plain


# ── 3. 递归深度（2 层：父 → 子 → 孙）────────────────────────────────────────

def test_深度到上限直接拒绝且不调用子运行(tenant, monkeypatch):
    """变异 SUB-3：去掉 handler 开头那道 `subagent_depth` 判断 ⇒ 递归打开 ⇒ 本用例红。"""
    _no_agent(monkeypatch)
    out = _run({"task": "查一下 A 库有几张表"}, _ctx(subagent_depth=2))
    assert out.startswith("⛔")
    assert "最多 2 层" in out


def test_深度1的子智能体还能再派一层(tenant, monkeypatch):
    """2 层递归的**正面**判据：子运行（depth=1）派孙运行（depth=2）必须放行。

    ⚠️ 这条与上一条是一对：只改上限成 2 却忘了放开 handler，症状是"第二层永远
    派不出去"，而所有既有用例全绿（它们都只测 depth=1 拒绝）。
    """
    calls = _fake_agent(monkeypatch)
    out = _run({"task": "查一下 A 库有几张表"}, _ctx(subagent_depth=1))
    assert not out.startswith("⛔")
    assert calls and calls[0]["ctx"].subagent_depth == 2


def test_第一层子运行拿得到再派工具(tenant, monkeypatch):
    """2 层递归的另一半：父层派出的子运行（depth=1）默认白名单里要有 `run_subagent`。

    只放开 handler、却忘了在默认工具集里追加 ⇒ 孙辈永远派不出去（模型根本
    看不到这个工具），而所有既有用例全绿。
    """
    calls = _fake_agent(monkeypatch)
    _run({"task": "查一下 A 库有几张表"}, _ctx())
    assert calls, "子运行没有被调用"
    assert T._SUBAGENT_SPAWN_TOOL in calls[0]["ctx"].subagent_tools, (
        f"depth=1 的子运行拿不到 {T._SUBAGENT_SPAWN_TOOL}，"
        f"实得 {calls[0]['ctx'].subagent_tools!r}")


def test_到上限的子运行拿不到再派工具(tenant):
    """第一道防线：`_spawn_subagent` 要把 `run_subagent` 从孙运行的白名单里滤掉。

    🔴 判据必须是**子运行实际装配到的工具**（`ctx.subagent_tools`），不是"常量里有没有"：
    只改 `_SUBAGENT_ALLOWED_TOOLS` 而忘了滤除，孙运行照样能再派，直到把日配额吃光。
    """
    seen: dict = {}

    async def _fake_run_agent(question, ctx, **kw):
        seen["tools"] = tuple(ctx.subagent_tools or ())
        return dict(_OK)

    import octoever.agent.loop as L

    orig = L.run_agent
    L.run_agent = _fake_run_agent
    try:
        out = asyncio.run(T._spawn_subagent(
            "查一下 A 库有几张表", list(T._SUBAGENT_ALLOWED_TOOLS) + ["run_subagent"],
            _ctx(subagent_depth=1), 4, 60, closing_seconds=10))
    finally:
        L.run_agent = orig
    assert out["error"] is None
    assert "run_subagent" not in seen["tools"], (
        f"孙运行（depth=2）不该拿到 run_subagent，实得 {seen['tools']!r}")


def test_并行派发的子运行默认也能再派一层(tenant, monkeypatch):
    """与单发同一条：并行派出的子运行（depth=1）默认工具集里也要有 `run_subagent`。

    只改了单发那处默认追加、忘了并行这一处 ⇒ 描述说"每个子运行还能再派一层"、
    实际并行子运行永远派不出孙辈 —— 而所有既有用例全绿。
    """
    seen: list[list[str]] = []

    async def _fake_spawn(task, tools, ctx, max_iters, max_seconds, *,
                          closing_seconds, on_event=None):
        seen.append(list(tools))
        return {"iters": 1, "answer": "ok", "unfinished": "", "note": "",
                "elapsed_ms": 1, "error": None, "usage": None}

    monkeypatch.setattr(T, "_spawn_subagent", _fake_spawn)
    out = _run_many({"tasks": ["查 A"]}, _ctx())
    assert not out.startswith("⛔"), out
    assert seen, "并行派发没有调用 _spawn_subagent"
    assert T._SUBAGENT_SPAWN_TOOL in seen[0], (
        f"并行子运行的默认工具集缺 {T._SUBAGENT_SPAWN_TOOL}，实得 {seen[0]!r}")


# ── 4. 白名单校验：明确拒绝，不静默丢 ────────────────────────────────────────

def test_点名不可用的工具会明确拒绝且不派发(tenant, monkeypatch):
    """变异 SUB-4：把 `bad` 那段改成 `tools = [n for n in tools if n in ALLOWED]`
    （静默过滤）⇒ 本用例红 —— 模型会以为自己有 `crawl_run` 而拿到一份没查过的结论。
    """
    _no_agent(monkeypatch)
    out = _run({"task": "跑一轮采集", "tools": ["crawl_run"]}, _ctx())
    assert out.startswith("⛔")
    assert "crawl_run" in out, "拒因里必须点名那个不可用的工具"
    # 配额**没有被消耗**：拒绝发生在派发之前（第一次真扣配额应当是 used=1）
    from octoever.utils.agent_config_store import get_agent_config_store

    ok, used, _cap = get_agent_config_store().take_subagent_quota(TENANT, 20)
    assert ok and used == 1, f"被拒绝的调用吃掉了当日配额（used={used}）"


def test_空任务被拒绝(tenant, monkeypatch):
    _no_agent(monkeypatch)
    assert _run({"task": "   "}, _ctx()).startswith("⛔")
    assert _run({"task": "x" * (T._SUBAGENT_MAX_TASK_CHARS + 1)}, _ctx()).startswith("⛔")


# ── 5. 预算：只许收紧 ────────────────────────────────────────────────────────

def test_预算被夹到平台上限并原样传给子运行(tenant, monkeypatch):
    """平台设置是上限：传 99 / 999 ⇒ 压到设置值；不传 ⇒ 按设置值。

    变异 SUB-5：去掉 `min(cap_iters, raw_iters)` ⇒ 99 传下去 ⇒ 本用例红。
    """
    calls = _fake_agent(monkeypatch)
    monkeypatch.setattr(settings, "agent_subagent_max_iters", 8)
    monkeypatch.setattr(settings, "agent_subagent_max_seconds", 90)

    _run({"task": "算一下", "max_iters": 99, "max_seconds": 999}, _ctx())
    assert calls[0]["limit_iters"] == 8
    assert calls[0]["limit_seconds"] == 90

    calls.clear()
    _run({"task": "算一下", "max_iters": 3, "max_seconds": 30}, _ctx())
    assert calls[0]["limit_iters"] == 3, "模型自己压小的值不该被放大回上限"
    assert calls[0]["limit_seconds"] == 30

    calls.clear()
    _run({"task": "算一下"}, _ctx())
    assert calls[0]["limit_iters"] == 8
    assert calls[0]["limit_seconds"] == 90


def test_子智能体预算每次派发现读设置(tenant, monkeypatch):
    """改平台设置**当场生效**（不用重启、不用重建工具）—— 这正是把它们放进
    「平台配置」的前提；读点若挪回模块导入期的常量，本用例红。

    变异 SUB-13：把 `_subagent_budget()` 换成模块级常量 ⇒ 第二次派发仍是 5 ⇒ 红。
    """
    calls = _fake_agent(monkeypatch)
    monkeypatch.setattr(settings, "agent_subagent_max_iters", 5)
    monkeypatch.setattr(settings, "agent_subagent_max_seconds", 50)
    _run({"task": "算一下"}, _ctx())
    assert calls[0]["limit_iters"] == 5
    assert calls[0]["limit_seconds"] == 50

    monkeypatch.setattr(settings, "agent_subagent_max_iters", 9)
    monkeypatch.setattr(settings, "agent_subagent_max_seconds", 120)
    calls.clear()
    _run({"task": "算一下"}, _ctx())
    assert calls[0]["limit_iters"] == 9
    assert calls[0]["limit_seconds"] == 120


@pytest.mark.asyncio
async def test_limit_只做_min_不放宽(monkeypatch):
    """`run_agent` 的 `limit_iters` / `limit_seconds` **只**能把预算压小。

    变异 SUB-6：把 `min(max_iters, int(limit_iters))` 改成直接赋值
    ⇒ `limit_iters=999` 会把租户预算放大到 999 轮 ⇒ 本用例红。
    """
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [])
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "没有工具")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: _ScriptedLLM([_say("答")]))
    monkeypatch.setattr(settings, "agent_max_iters", 6)
    monkeypatch.setattr(settings, "agent_total_timeout", 100.0)

    out = await L.run_agent("你好", _ctx(), limit_iters=999, limit_seconds=0)
    assert out["max_iters"] == 6, "limit_iters 把租户预算放大了（它只该收紧）"

    out = await L.run_agent("你好", _ctx(), limit_iters=2, limit_seconds=5.0)
    assert out["max_iters"] == 2
    assert out["total_timeout_ms"] == 5_000


# ── 6. 子运行是另一个上下文 ──────────────────────────────────────────────────

def test_子运行拿到的是全新登记簿(tenant, monkeypatch):
    """`query_results` / `last_query` 必须是**新对象**。

    变异 SUB-7：`replace(...)` 里删掉这两行 ⇒ 子运行与父层共享容器：
    子智能体查到的 q1 会出现在父层登记簿里，父层随后 `run_python`/画图用的就是
    **子智能体查的数**，而没有任何地方会报错。
    """
    calls = _fake_agent(monkeypatch)
    parent_rows = [{"qid": "q1", "columns": ["a"], "rows": [[1]]}]
    parent_last = {"columns": ["a"], "rows": [[1]], "sql": "select 1"}
    ctx = _ctx(query_results=parent_rows, last_query=dict(parent_last))
    _run({"task": "查 B 库"}, ctx)

    child = calls[0]["ctx"]
    assert child.query_results == [], "子运行继承了父层的登记簿"
    assert child.query_results is not ctx.query_results, "两个上下文共用了同一个列表对象"
    assert child.last_query == {}, "子运行继承了父层的 last_query"
    assert ctx.query_results == parent_rows, "父层登记簿被改动了"
    assert ctx.last_query == parent_last, "父层 last_query 被改动了"
    assert child.subagent_depth == ctx.subagent_depth + 1
    # 🆕 递归 2 层：depth=1 的子运行还会拿到"再派一层"的工具（见
    # `test_第一层子运行拿得到再派工具`）；到上限那一层会被滤掉。
    assert set(child.subagent_tools) == (
        set(T._SUBAGENT_ALLOWED_TOOLS) | {T._SUBAGENT_SPAWN_TOOL})


def test_子运行不看父对话且无任务行(tenant, monkeypatch):
    """`store=None`（不写控制面/快照）+ 不传 `history` + 成本归属父任务。"""
    calls = _fake_agent(monkeypatch)
    _run({"task": "独立任务"}, _ctx(task_id="task-42"))
    kw = calls[0]
    assert kw["store"] is None
    assert kw["task_id"] == "task-42", "成本归属必须落在父任务上"
    assert kw["deny_approval"] is True, "子运行没有审批人 ⇒ 需要审批的工具一律拒绝"
    assert "history" not in kw, "⛔ 子运行不该看到父对话"


@pytest.mark.asyncio
async def test_run_agent_把_task_id_填进_ctx(monkeypatch):
    """🔴 成本归属的实现点：`run_agent` 入口 `replace(ctx, task_id=...)`。

    路由层建 `ctx` 时任务行还不存在 ⇒ 这是**唯一**能把 task id 送到工具 handler
    面前的地方。`_run_subagent` 靠它把子运行的成本记到父任务上。

    变异 SUB-9：删掉 `run_agent` 里那句 `_dc_replace` ⇒ handler 看到空串
    ⇒ 子运行的成本压回 `"agent"`（父任务账单少一块，且没有任何红灯）⇒ 本用例红。
    """
    seen: dict = {}

    async def _probe(args, ctx):
        seen["task_id"] = ctx.task_id
        return "ok"

    spec = ToolSpec(name="probe", description="探针",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=_probe)
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [spec])
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    # `build_tools` 里没有它 ⇒ 不会有"外部工具整批没挂上"的提示；这条用例不关心
    monkeypatch.setattr(L, "external_tools_note", lambda tid, specs: "")
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: _ScriptedLLM([_call("probe", {}), _say("答")]))

    out = await L.run_agent("你好", _ctx(), store=None, task_id="task-42")
    assert out["answer"] == "答"
    assert seen.get("task_id") == "task-42", (
        f"工具 handler 看到的 task_id 是 {seen.get('task_id')!r} —— "
        "子智能体的成本会记到 \"agent\" 上而不是父任务"
    )


# ── 7. 取消传播 ──────────────────────────────────────────────────────────────

def test_取消异常原样抛出(tenant, monkeypatch):
    """`CancelledError` 是 `BaseException` ⇒ 不能被 `except Exception` 吃掉。

    变异 SUB-8：把 `except Exception` 改成 `except BaseException`（或在中间加一层
    吞异常的 `finally: return ...`）⇒ 父任务"已暂停"而子运行继续烧 token ⇒ 本用例红。
    """
    _fake_agent(monkeypatch, exc=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        _run({"task": "算一下"}, _ctx())


def test_子运行异常变成一句模型能照做的话(tenant, monkeypatch):
    """工具契约：**永不抛**（除取消）。"""
    _fake_agent(monkeypatch, exc=RuntimeError("boom"))
    out = _run({"task": "算一下"}, _ctx())
    assert out.startswith("⛔")
    assert "不要假设它已经查过" in out


# ── 8. 配额 ──────────────────────────────────────────────────────────────────

def test_日配额用尽后拒绝且与_run_python_分开记账(tenant, monkeypatch):
    """配额是唯一的成本闸门：`limit=1` ⇒ 第二次拒绝。

    同时钉住"分开记账"：`subagent_day` 与 `run_python_day` 是两个子键，
    共用的话任何一边跑满都会把另一边锁死（而两件事的成本量级完全不同）。
    """
    calls = _fake_agent(monkeypatch)
    monkeypatch.setattr(settings, "agent_subagent_daily_limit", 1)
    assert calls == []
    first = _run({"task": "第一件"}, _ctx())
    assert not first.startswith("⛔"), first
    second = _run({"task": "第二件"}, _ctx())
    assert second.startswith("⛔") and "已用完" in second
    assert len(calls) == 1, "配额用尽后仍然派发了"

    from octoever.utils.agent_config_store import get_agent_config_store

    store = get_agent_config_store()
    ok, used, _cap = store.take_run_python_quota(TENANT, 5, day="2026-01-01")
    assert ok and used == 1, "run_python 的配额被 subagent 的记录影响了（两本账被合并）"


def test_配额读取失败时不放行(tenant, monkeypatch):
    """fail-closed：读不到配额就当"没配额"（⛔ 不是放行）。"""
    from octoever.utils.agent_config_store import get_agent_config_store

    def _boom(*a, **kw):
        raise RuntimeError("db down")

    monkeypatch.setattr(get_agent_config_store(), "take_subagent_quota", _boom)
    _no_agent(monkeypatch)
    out = _run({"task": "算一下"}, _ctx())
    assert out.startswith("⛔") and "没有派发" in out


# ── 9. 回传摘要：截断 + 如实标注 ─────────────────────────────────────────────

def test_摘要截断且如实回传未完成(tenant, monkeypatch):
    long_answer = "字" * (T._SUBAGENT_SUMMARY_CHARS + 50)
    _fake_agent(monkeypatch, result={
        "answer": long_answer, "iters": 4, "elapsed_ms": 60_000,
        "unfinished": "已达到最大工具调用轮次（4 轮）", "note": "",
    })
    out = _run({"task": "算一下"}, _ctx())
    assert "已达到最大工具调用轮次" in out, "未完成必须如实回传，⛔ 不能只给半截答案"
    assert "已截断" in out
    assert len(out) < T._SUBAGENT_SUMMARY_CHARS + 400, "摘要没截断 —— 等于把整段回传"


def test_审计只记用量不记正文(tenant, monkeypatch):
    """⛔ 不落任务描述与摘要正文（可能夹带业务数据）。"""
    recorded: list[str] = []

    def _audit(user, action, detail, **kw):
        recorded.append(f"{action}|{detail}")

    import octoever.utils.audit_log as AL

    monkeypatch.setattr(AL, "audit", _audit)
    _fake_agent(monkeypatch)

    secret_task = "查一下客户张三的涉案金额"
    _run({"task": secret_task}, _ctx(task_id="task-7"))
    assert recorded, "没有写审计"
    blob = "\n".join(recorded)
    assert "agent.run_subagent" in blob and "task-7" in blob
    assert secret_task not in blob, "任务描述进了审计（可能夹带业务数据）"
    assert "子结论" not in blob, "摘要正文进了审计"


# ── 8. 触顶交付 + 外部工具假告警（2026-11-08 真跑撞出来的两条）────────────────

@pytest.mark.asyncio
async def test_子运行不发外部工具的假告警(monkeypatch):
    """① 子运行**不带** `external_tools_note`，父运行照发。

    `external_tools_note` 的判据是"`specs` 里有没有 `mcp__` 开头的工具"，而子运行的
    白名单里**永远没有**外部工具（设计使然）⇒ 它每次都会回一句「外部服务是通的，
    但它下面没有挂上任何能力包」。那句对子智能体是**假的**，且会把父模型引到
    "子智能体没有工具可用" + "去改配置"上去。

    变异 SUB-11：去掉 `ctx.subagent_tools is not None` 那道闸 ⇒ 本用例红。
    """
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [T.RUN_SUBAGENT])
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "external_tools_note",
                        lambda tid, specs: "外部服务是通的，但它下面没有挂上任何能力包")
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: _ScriptedLLM([_say("答")]))

    parent = await L.run_agent("你好", _ctx())
    assert "没有挂上任何能力包" in parent["note"], "父运行的那条提示不该被这道闸影响"

    child = await L.run_agent("你好", _ctx(subagent_tools=("sql_query",)))
    assert child["note"] == "", (
        f"子运行带回了外部工具的假告警：{child['note']!r} —— "
        "它的白名单里永远没有外部工具（设计使然），不是管理员忘挂包"
    )


@pytest.mark.asyncio
async def test_子运行触顶后用收口轮带回结论(monkeypatch):
    """② 轮次用尽 + 一个字的正文都没有 ⇒ 补一次**不带工具**的收口轮。

    真跑：子智能体把 4 轮全花在工具调用上，触顶那一轮的正文是空串 ⇒ 父层收到
    「跑了 4 轮、什么都没有」。主智能体还能追问，子智能体是**零交付**。

    变异 SUB-12：把收口轮那道 `if` 关掉 ⇒ `answer` 是空串 ⇒ 本用例红。
    """
    async def _probe(args, ctx):
        return "ok"

    spec = ToolSpec(name="probe", description="探针",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=_probe)
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [spec])
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "external_tools_note", lambda tid, specs: "")
    # 🔴 必须是**同一个实例**：收口轮会**再 build 一个** LLM，工厂每次返回新对象的话
    #    `calls` 从 0 重数、拿到的还是第 1 轮的脚本（一条工具调用）⇒ 收口轮永远
    #    产不出正文，用例会以"收口轮没用"的样子红 —— 红错了地方。
    shared = _ScriptedLLM([_call("probe", {}), _call("probe", {}),
                           _say("结论：口径见 A 表")])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: shared)

    out = await L.run_agent("你好", _ctx(subagent_tools=("probe",)), limit_iters=2)
    assert out["answer"] == "结论：口径见 A 表", (
        f"触顶后没有带回结论，answer={out['answer']!r} —— 收口轮没生效"
    )
    assert shared.calls == 3, f"模型被调了 {shared.calls} 次（应是 2 轮 + 1 收口轮）"
    # 事实照旧如实：触顶这件事不能因为补出了结论就被抹掉
    assert "已达到最大工具调用轮次" in out["unfinished"]


@pytest.mark.asyncio
async def test_子运行超时也用收口轮带回结论(monkeypatch):
    """②-b **时间**用尽（不是轮次用尽）同样必须收口。

    第二次真跑的形态：5 轮吃掉 90 秒 ⇒ `TimeoutError` ⇒ `answer` = 被掐断那轮的正文
    =「最后核实各表记录数」（一句开场白）。它**非空**，所以"正文为空才收口"那道闸
    根本不会开 —— 父层收到的就是那句开场白。

    变异 SUB-17：`_timed_out` 不置真 ⇒ 本用例红（答案退回开场白）。
    """
    async def _slow(args, ctx):
        await asyncio.sleep(5)   # 故意超过下面那个 limit_seconds
        return "ok"

    spec = ToolSpec(name="probe", description="探针",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=_slow)
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [spec])
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "external_tools_note", lambda tid, specs: "")
    shared = _ScriptedLLM([_call("probe", {}), _say("结论：只查到 A 表有三行")])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: shared)

    out = await L.run_agent("你好", _ctx(subagent_tools=("probe",)),
                            limit_iters=4, limit_seconds=0.2, closing_seconds=2)
    assert out["answer"] == "结论：只查到 A 表有三行", (
        f"超时后没有带回结论，answer={out['answer']!r} —— 收口轮没在超时这条路上生效")
    # 事实照旧如实，而且必须是**给父模型看**的那一版（"可以追问以继续"对子运行是假话）
    assert "处理超时" in out["unfinished"], out["unfinished"]
    assert "追问" not in out["unfinished"], (
        "子运行的说明不能写给终端用户的那一版 —— 它已经返回了，追问不了")


@pytest.mark.asyncio
async def test_超时收口前补齐被中断那轮的缺失工具结果(monkeypatch):
    """超时发生在**工具执行中途** ⇒ 末尾那条 AI 消息的调用没有回应。

    不补齐的话，收口轮在这条上下文上再问一次会被 OpenAI 兼容网关 400 拒掉
    （`tool_calls` 必须逐条回应）⇒ "补了收口轮还是没结论"，而且看不出原因。

    变异 SUB-18：不补直接拿 `messages` ⇒ 收口轮看到的是对不上的上下文 ⇒ 本用例红。
    """
    async def _slow(args, ctx):
        await asyncio.sleep(5)
        return "ok"

    spec = ToolSpec(name="probe", description="探针",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=_slow)
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [spec])
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "external_tools_note", lambda tid, specs: "")
    shared = _ScriptedLLM([_call("probe", {}), _say("结论")])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: shared)

    await L.run_agent("你好", _ctx(subagent_tools=("probe",)),
                      limit_iters=4, limit_seconds=0.2, closing_seconds=2)

    last = shared.seen[-1]
    calls = {tc["id"] for m in last
             if isinstance(m, AIMessage) and getattr(m, "tool_calls", None)
             for tc in m.tool_calls}
    answered = {m.tool_call_id for m in last if isinstance(m, ToolMessage)}
    assert calls <= answered, (
        f"收口轮拿到的上下文里有没回应的 tool_call：{sorted(calls - answered)} —— "
        "网关会直接 400，收口轮白跑")
    filled = [m for m in last if isinstance(m, ToolMessage)
              and "超时" in str(m.content)]
    assert filled, "缺失的那条结果补的是说明（不是空串），模型才知道它没跑完"


def test_子运行有结论时不说没有结论(tenant, monkeypatch):
    """收口轮补出了结论 ⇒ 摘要里说「中途结束」，⛔ 不说「没有得出结论」。

    两句话在同一个摘要里会打架（下面紧跟的就是那段结论），而父模型会**倾向于
    相信告警**、把结论当没发生 ⇒ 又绕回去自己重查一遍（真跑里见过）。

    变异 SUB-19：`head` 恒为「没有得出结论」⇒ 本用例红。
    """
    _fake_agent(monkeypatch, result={
        "answer": "结论：A 表 3 行",
        "iters": 5, "elapsed_ms": 90000,
        "unfinished": "处理超时（超过 120 秒）。子运行没有跑完，只带回了它最后一条消息。",
        "note": "",
    })
    out = _run({"task": "查 A 表"}, _ctx())
    assert "中途结束" in out, out
    assert "没有得出结论" not in out, (
        "摘要一边说没有结论、一边把结论贴在下面 —— 父模型会相信前一句")


@pytest.mark.asyncio
async def test_子运行开头就知道自己的轮次与秒数(monkeypatch):
    """子智能体**看不到**自己的预算时，会把每轮都当成"还能继续查" ⇒ 永远差一轮。

    第三次真跑的形态：3 轮 60 秒，最后一轮还在写「改为分别查询各子表字段」这种
    开场白。收口轮确实跑了（1171 字），但它只能在已经没有工具的情况下补写。

    变异 SUB-21：删掉 `run_agent` 里追加 `_subagent_budget_note` 那一段 ⇒ 本用例红。
    变异 SUB-22：去掉 `ctx.subagent_tools is not None` 这道守卫 ⇒ 主智能体的提示词
    也长出一段"你只有 N 轮" ⇒ 本用例第二半红。
    """
    spec = ToolSpec(name="probe", description="探针",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=lambda a, c: "ok")
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [spec])
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "external_tools_note", lambda tid, specs: "")

    child_llm = _ScriptedLLM([_say("结论")])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: child_llm)
    await L.run_agent("你好", _ctx(subagent_tools=("probe",)),
                      limit_iters=4, limit_seconds=30)
    sys_text = str(child_llm.seen[0][0].content)
    assert "本次子任务的预算" in sys_text, (
        "子运行的系统提示里没有预算段 —— 它不知道自己只有几轮几秒")
    assert "4 轮" in sys_text and "30 秒" in sys_text, sys_text[-400:]
    assert "最后一轮不要再调工具" in sys_text

    parent_llm = _ScriptedLLM([_say("答")])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: parent_llm)
    await L.run_agent("你好", _ctx(), limit_iters=2, limit_seconds=30)
    assert "本次子任务的预算" not in str(parent_llm.seen[0][0].content), (
        "主智能体也被塞了子运行那一段 —— 它能被追问，预算是用户看得见的那个")


def test_补齐工具结果只动末尾那条未回应的调用():
    """`_fill_missing_tool_results` 的单元判据：补缺、不动已回应、不原地改。"""
    ai = AIMessage(content="", tool_calls=[
        {"id": "c1", "name": "probe", "args": {}},
        {"id": "c2", "name": "probe", "args": {}},
    ])
    msgs = [SystemMessage(content="SYS"), HumanMessage(content="Q"), ai,
            ToolMessage(content="ok", tool_call_id="c1", name="probe")]
    out = L._fill_missing_tool_results(msgs, "（超时）")
    assert len(out) == len(msgs) + 1
    assert out[-1].tool_call_id == "c2" and out[-1].content == "（超时）"
    assert len(msgs) == 4, "⛔ 不能原地改（调用方可能还拿着原列表）"
    # 都成对 ⇒ 原样返回同一个对象（不要为"没缺"再造一份）
    paired = msgs + [ToolMessage(content="ok", tool_call_id="c2", name="probe")]
    assert L._fill_missing_tool_results(paired, "x") is paired


# ── 7. 进度转发：子运行那 ~90 秒里父流不能沉默 ────────────────────────────────
#
# 真跑观感：子智能体跑着的时候，父屏只有一行 `run_subagent` 卡在那里最长 90 秒，
# 看起来像"主 agent 死掉了"。后端把子循环的三档进度（轮开始 / 正在调什么 / 调完没成）
# 翻成 `subagent_progress` 挂到**父层那一行**上。两条判据分别守：
#   ① 通道接上了没有（`_run_subagent` 真的把回调交给了子循环）；
#   ② 翻译对不对（父层那一行的 `idx`、三档、以及**不转发子循环的正文**）。

def test_子运行把进度回调交给子循环(tenant, monkeypatch):
    """`_run_one_tool` 塞进 contextvar 的回调 ⇒ 必须原样当 `on_event` 传给子循环。

    变异 SUB-14：去掉 `on_event=_progress` ⇒ 父流那 90 秒又变沉默 ⇒ 本用例红。
    """
    calls = _fake_agent(monkeypatch)
    seen: list[dict] = []

    def _sink(evt: dict) -> None:
        seen.append(evt)

    tok = L._SUBAGENT_EVENT_SINK.set(_sink)
    try:
        _run({"task": "算一下"}, _ctx())
    finally:
        L._SUBAGENT_EVENT_SINK.reset(tok)

    assert calls[0].get("on_event") is _sink, (
        "子循环没拿到父层的进度通道 ⇒ 跑着的时候父屏又是一行卡着")


@pytest.mark.asyncio
async def test_子运行进度被翻成父流三档且不转发正文():
    """`_run_one_tool` 期间子循环的帧 → `subagent_progress`（轮 / 工具 / 工具完成）。

    🔴 三件事一起判，缺一条都会以"看起来正常"的样子坏掉：
      · `idx` 必须是**父层那一行**（`round.slot`）—— 挂错了行 = 进度画在别的工具下；
      · `llm_delta` **不许**转发 —— 子智能体的正文透传进父流，父屏会当成
        "这一轮模型又说了这些话"（那是另一个上下文的内容）；
      · 跑完必须**还原**通道 —— 不还原的话下一发工具会继续用它，进度挂到上一行上。

    变异 SUB-15：把 `finally` 里的 reset 换成 `pass` ⇒ 最后那条断言红。
    变异 SUB-16：把 `STAGE_TOOL_CALL` 那一支放宽到含 `STAGE_LLM_DELTA` ⇒ 正文被转发 ⇒ 红。
    """
    frames: list[dict] = []

    async def _handler(_a, _c):
        sink = L._SUBAGENT_EVENT_SINK.get()
        assert sink is not None, "调用工具期间没有进度通道（`_run_one_tool` 没接）"
        sink({"stage": "round_start", "iter": 2})
        sink({"stage": "tool_call", "tool": "sql_query"})
        sink({"stage": "llm_delta", "text": "子智能体的正文，不该出现在父流里"})
        sink({"stage": "tool_result", "tool": "sql_query", "ok": False})
        return "ok"

    spec = ToolSpec(name="sql_query", description="探针",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, handler=_handler)
    await L._run_one_tool({"name": "sql_query", "args": {}}, [spec], _ctx(),
                          1, 0, frames.append)

    prog = [f for f in frames if f.get("stage") == "subagent_progress"]
    assert [f["phase"] for f in prog] == ["round", "tool", "tool_done"], (
        f"三档进度不对：{[f.get('phase') for f in prog]}")
    assert all(f.get("idx") == "1.0" for f in prog), (
        f"进度没挂在父层那一行上：idx={[f.get('idx') for f in prog]}")
    assert prog[0].get("iter") == 2
    assert prog[1].get("tool") == "sql_query"
    assert prog[2].get("tool") == "sql_query" and prog[2].get("ok") is False
    assert "不该出现在父流里" not in repr(frames), "子循环的正文被透传进父流了"

    assert L._SUBAGENT_EVENT_SINK.get() is None, (
        "工具跑完没还原通道 ⇒ 下一发工具的进度会挂到上一行上")


# ── 11. 🆕 批 6a：并行派发（`run_subagents`）──────────────────────────────────

def _run_many(args: dict, ctx: ToolCtx) -> str:
    return asyncio.run(T._run_subagents(args, ctx))


def test_run_subagents_要空间显式开通且是只读(tenant, monkeypatch):
    """🔴 与单发**方向相反**：并行默认**不装**（缺键 = 关），要超管在本空间开通。

    判据同 `run_python`：并行一次起 N 条模型调用 + N 条工具链，默认开给所有空间
    = 一次提问把资源与账单同时翻 N 倍。
    """
    monkeypatch.setattr(T, "_subagents_parallel_on", lambda _t: False)
    names = [s.name for s in T.build_tools(TENANT, _ctx())]
    assert "run_subagents" not in names, "缺键 = 关，默认不该装"
    assert "run_subagent" in names, "单发不受影响"

    monkeypatch.setattr(T, "_subagents_parallel_on", lambda _t: True)
    specs = T.build_tools(TENANT, _ctx())
    spec = next(s for s in specs if s.name == "run_subagents")
    assert spec.readonly is True, "白名单全是只读工具 ⇒ readonly 必须如实为真"
    assert spec.needs_approval is False and spec.replayable is False
    # 白名单里**不许**有它自己（否则并行派发可以无限复制）
    assert "run_subagents" not in T._SUBAGENT_ALLOWED_TOOLS


def test_并行派发是真并发不是串行(tenant, monkeypatch):
    """两个子运行必须**同时在跑** —— 串行的话这个用例会超时。

    变异 SUB-23：`asyncio.gather(...)` 换成 `[await _one(...) for ...]` ⇒ 红。
    """
    monkeypatch.setattr(settings, "agent_subagent_max_parallel", 4)
    started: list[str] = []
    active = 0
    peak = 0

    async def _run_agent(question, ctx, **kw):
        nonlocal active, peak
        started.append(question)
        active += 1
        peak = max(peak, active)
        try:
            # 🔴 让出事件循环：串行执行时这里 peak 只会停在 1。
            await asyncio.sleep(0.05)
            return dict(_OK)
        finally:
            active -= 1

    monkeypatch.setattr(L, "run_agent", _run_agent)
    out = asyncio.run(T._run_subagents(
        {"tasks": ["查 A", "查 B"]}, _ctx()))
    assert len(started) == 2, f"只起了 {len(started)} 个"
    assert peak == 2, f"同时在跑的最多只有 {peak} 个 —— 并行被写成了串行"
    assert "执行失败" not in out
    assert "子任务 1" in out and "子任务 2" in out


def test_超过并发上限直接拒绝且一个都不派(tenant, monkeypatch):
    """🔴 不做"分波跑"：波数 × 单子预算会把外层超时算穿（见 `config.py` 该字段）。"""
    monkeypatch.setattr(settings, "agent_subagent_max_parallel", 2)
    calls = _fake_agent(monkeypatch)
    out = _run_many({"tasks": ["a", "b", "c"]}, _ctx())
    assert out.startswith("⛔") and "最多派 2 个" in out
    assert calls == [], "超上限仍然派发了"


def test_有一项写错就一个都不派(tenant, monkeypatch):
    """先全部解析完再派：否则"一部分跑了、一部分没跑"无法解释，且配额已经花掉。"""
    calls = _fake_agent(monkeypatch)
    out = _run_many({"tasks": ["好的", {}]}, _ctx())
    assert "第 2 项" in out and out.startswith("⛔")
    assert calls == []


def test_并行派发逐个扣配额_用完的那几个不派(tenant, monkeypatch):
    """配额与单发**共用一本账**，而且是**逐个**扣：第二次就没了 ⇒ 第二个不派。"""
    monkeypatch.setattr(settings, "agent_subagent_daily_limit", 1)
    calls = _fake_agent(monkeypatch)
    out = _run_many({"tasks": ["查 A", "查 B"]}, _ctx())
    assert len(calls) == 1, f"配额只有 1 次却派了 {len(calls)} 个"
    assert "子任务 1" in out
    assert "没有派发" in out and "子任务 2" in out, (
        "配额用尽的那个必须**如实**回传（⛔ 不是静默消失）")


def test_并行进度帧带上第几路(tenant):
    """并行的 N 路共用父层同一个 `idx` ⇒ 每帧必须带 `sub`，否则父屏混成一句。

    🔴 单发那条路径**不发** `sub`（帧与契约 6 逐字节相同）——变异 SUB-24：
    无条件写 `frame["sub"] = sub` ⇒ 单发帧多出一个 `None` 键 ⇒ 红。
    """
    frames: list[dict] = []
    base = L._subagent_sink(frames.append, "1.0")
    base({"stage": "round_start", "iter": 1})
    assert "sub" not in frames[-1], "单发不该带 sub（老前端与契约 6 的帧要逐字节相同）"

    second = base.with_sub(2)
    second({"stage": "round_start", "iter": 3})
    assert frames[-1]["sub"] == 2 and frames[-1]["idx"] == "1.0"
    assert frames[-1]["phase"] == "round" and frames[-1]["iter"] == 3


# ── 批 6b：后台派发（父层不再等）─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_后台派发立刻返回且不等待子运行(tenant, monkeypatch):
    """`background=true` ⇒ 起协程后**立刻**返回，⛔ 父层不 await（设计稿 §5.2 6b）。

    🔴 判据是**墙钟**：子运行 sleep 30 秒，而这次调用必须在 1 秒内返回 ——
    "看起来很快"不是判据（变异 SUB-27：把后台分支改成 `await asyncio.gather(...)` ⇒ 红）。
    """
    monkeypatch.setattr(settings, "agent_subagent_max_parallel", 4)

    async def _slow(question, ctx, **kw):
        await asyncio.sleep(30)
        return dict(_OK)

    monkeypatch.setattr(L, "run_agent", _slow)
    outbox = L._SubagentOutbox()
    tok = L._SUBAGENT_OUTBOX.set(outbox)
    try:
        t0 = time.monotonic()
        out = await T._run_subagents(
            {"tasks": ["查 A", "查 B"], "background": True}, _ctx())
        elapsed = time.monotonic() - t0
    finally:
        L._SUBAGENT_OUTBOX.reset(tok)
        await outbox.cancel_all()

    assert elapsed < 1.0, f"后台派发等了 {elapsed:.2f}s —— 父层仍在前台 await"
    assert "已把 2 个" in out and "后台" in out
    assert "#1" in out and "#2" in out, "回执上必须给出编号（否则投递时对不上号）"


def test_后台派发没有投递箱时拒绝且不扣配额(tenant, monkeypatch):
    """🔴 投递箱取不到 ⇒ 这次派发**没有落地的地方**，扣了配额就是白扣。

    变异 SUB-28：把 `if outbox is None:` 那道闸门去掉 ⇒ `outbox.dispatch` 抛
    `AttributeError` ⇒ 本用例红。
    """
    calls = _fake_agent(monkeypatch)
    out = _run_many({"tasks": ["查 A"], "background": True}, _ctx())
    assert out.startswith("⛔") and "投递箱" in out, out
    assert calls == [], "没有投递箱却真的派了子运行"
    # 没扣配额：紧接着的前台派发仍然派得出去（配额真被扣过的话这里会少一份）
    assert _run_many({"tasks": ["查 A"]}, _ctx()).startswith("并行派出")


@pytest.mark.asyncio
async def test_后台结果在下一轮模型调用前投递进系统提示词(tenant, monkeypatch):
    """结果只能以**平台投递**进上下文，且**追加进同一条 System**（⛔ 不插新 system）。

    🔴 判据三条：
    ① 下一轮模型看到的系统提示词里有那份摘要（投递确实发生在模型调用**之前**）；
    ② 摘要**被不可信块包着**（子智能体的措辞是第三方文本）；
    ③ 整份上下文仍然**只有一条** `SystemMessage` —— anthropic 通道对非连续
       system 消息直接 400（`_note_background_results` 的 docstring）。

    变异 SUB-29：`messages[0] = SystemMessage(...)` 那一行换成 `pass` ⇒ ①②红。
    """
    async def _probe(args, ctx):
        return "ok"

    spec = ToolSpec(name="run_subagents", description="派子智能体",
                    input_schema={"type": "object", "properties": {}},
                    readonly=True, replayable=False, handler=T._run_subagents)
    probe = ToolSpec(name="probe", description="探针",
                     input_schema={"type": "object", "properties": {}},
                     readonly=True, handler=_probe)
    monkeypatch.setattr(L, "build_tools", lambda tid, ctx: [spec, probe])
    monkeypatch.setattr(L, "_agent_sys_prompt", lambda tid: "SYS")
    monkeypatch.setattr(L, "empty_toolset_reason", lambda tid: "")
    monkeypatch.setattr(L, "external_tools_note", lambda tid, specs: "")

    async def _fake_spawn(task, tools, ctx, max_iters, max_seconds, *,
                          closing_seconds, on_event=None, usage_sink=None):
        await asyncio.sleep(0)
        return {"iters": 2, "answer": "子结论：A 库有 3 张表。", "unfinished": "",
                "note": "", "elapsed_ms": 12, "error": None, "usage": None}

    monkeypatch.setattr(T, "_spawn_subagent", _fake_spawn)
    # 三轮：派发 → 一个探针（给子运行留出完成的时间）→ 答案
    shared = _ScriptedLLM([
        _call("run_subagents", {"tasks": ["查 A"], "background": True}),
        _call("probe", {}),
        _say("结论：A 库有 3 张表"),
    ])
    monkeypatch.setattr("octoever.llm.langchain_agent._build_llm",
                        lambda **kw: shared)

    out = await L.run_agent("你好", _ctx(), limit_iters=5)
    assert shared.calls == 3, f"模型被调了 {shared.calls} 次"
    system = shared.seen[2][0]
    assert isinstance(system, SystemMessage)
    assert "后台子任务 #1" in system.content, "第三轮没看到投递"
    assert "子结论：A 库有 3 张表。" in system.content
    assert "<untrusted_document" in system.content, "子智能体的措辞必须包不可信块"
    assert sum(isinstance(m, SystemMessage) for m in shared.seen[2]) == 1, (
        "⛔ 不许插新的 SystemMessage —— 非连续 system 在 anthropic 通道上直接 400")
    assert out["answer"] == "结论：A 库有 3 张表"


@pytest.mark.asyncio
async def test_收尾取消在飞子运行且说明只算一次():
    """红线 1：收尾要把在飞协程取消**干净**；说明是**事实**，且幂等（暂停 + finally 各调一次）。

    变异 SUB-30：`_settle_background` 里去掉 `await outbox.cancel_all()` ⇒ 红。
    """
    outbox = L._SubagentOutbox()

    async def _forever():
        await asyncio.sleep(30)

    for i in (1, 2):
        outbox.dispatch(_forever(), {"seq": i, "sub": i, "task": "查 A", "idx": None})
    assert outbox.inflight == 2
    await L._settle_background(outbox)
    assert outbox.inflight == 0, "在飞子运行没有被取消干净（孤儿协程）"
    assert "2 个后台子任务" in outbox.pending_note
    # 幂等：第二次不能把说明覆盖成空串
    await L._settle_background(outbox)
    assert "2 个后台子任务" in outbox.pending_note


@pytest.mark.asyncio
async def test_子运行的用量挂到父任务的投递箱(tenant, monkeypatch):
    """🔴 用量**边跑边记**（`usage_sink`）：被取消的子运行没有返回值，
    只有这条通道能把已经花掉的 token 记到父任务头上。
    """
    calls = _fake_agent(monkeypatch)
    outbox = L._SubagentOutbox()
    tok = L._SUBAGENT_OUTBOX.set(outbox)
    try:
        await T._run_subagents({"tasks": ["查 A"]}, _ctx())
    finally:
        L._SUBAGENT_OUTBOX.reset(tok)
    assert calls, "没派出去"
    assert calls[0].get("usage_sink") is outbox.usage, (
        "子运行没拿到父任务的用量累加器 ⇒ 取消时那部分 token 会凭空消失")


def test_子运行用量并进父任务合计且只并一次():
    outbox = L._SubagentOutbox()
    outbox.usage.update({"in": 100, "out": 40, "cached": 0, "cost": 0.5, "cur": "CNY"})
    total = {"in": 10, "out": 5, "cached": None, "cost": 0.1, "cur": ""}
    L._accrue_child_usage(total, outbox)
    assert (total["in"], total["out"]) == (110, 45)
    assert total["cost"] == 0.6 and total["cur"] == "CNY"
    assert total["cached"] == 0, "拿到的 `0` 要如实记成 0（三态，⛔ 不是 None）"
    # 两条出口（暂停 / 正常结束）都会调 ⇒ 必须只并一次
    L._accrue_child_usage(total, outbox)
    assert total["in"] == 110


# ── 脚手架（同 `tests/test_agent_loop.py`，只保留本文件用得到的那几块）────────

def _say(text: str) -> list[AIMessageChunk]:
    return [AIMessageChunk(content=text)]


class _ScriptedLLM:
    model_name = "agent-model"

    def __init__(self, rounds: list[list[AIMessageChunk]]):
        self.rounds = rounds
        self.calls = 0
        #: 每次调用收到的 `messages`（浅拷贝一份外层列表）—— 供"收口轮看到的
        #: 上下文对不对"那类判据用（`test_超时收口前补齐…`）。
        self.seen: list[list] = []

    def bind_tools(self, tools):
        return self

    async def astream(self, messages, **kw):
        idx = min(self.calls, len(self.rounds) - 1)
        self.calls += 1
        self.seen.append(list(messages))
        for chunk in self.rounds[idx]:
            await asyncio.sleep(0)
            yield chunk


def _call(name: str, args: dict) -> list[AIMessageChunk]:
    raw = json.dumps(args, ensure_ascii=False)
    return [
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": name, "args": raw[:len(raw) // 2], "id": f"c_{name}", "index": 0}]),
        AIMessageChunk(content="", tool_call_chunks=[
            {"name": None, "args": raw[len(raw) // 2:], "id": None, "index": 0}]),
    ]


# ── 变异清单（`scripts/mutate.py tests/test_agent_subagent.py`）─────────────────

MUTATIONS = [
    ("SUB-1 子智能体不再只读（readonly=False 而两把钥匙没补 ⇒ 静默装不上/可装写工具）",
     "src/octoever/agent/tools.py",
     "    readonly=True,\n    handler=_run_subagent,",
     "    readonly=False,\n    handler=_run_subagent,",
     "tests/test_agent_subagent.py::test_run_subagent_is_readonly_and_assembled_by_default"),

    ("SUB-2 build_tools 不再按 ctx 白名单收窄（子智能体拿到全部工具）",
     "src/octoever/agent/tools.py",
     ("    _whitelist = getattr(ctx, \"subagent_tools\", None)\n"
      "    if _whitelist is not None:\n"
      "        picked = [s for s in picked if s.name in _whitelist]\n"
      "    return picked"),
     ("    _whitelist = getattr(ctx, \"subagent_tools\", None)\n"
      "    if False:\n"
      "        picked = [s for s in picked if s.name in _whitelist]\n"
      "    return picked"),
     "tests/test_agent_subagent.py::test_build_tools_按_ctx_白名单收窄"),

    ("SUB-3 去掉递归深度闸门（子智能体可以无限自我复制）",
     "src/octoever/agent/tools.py",
     ("    # ① 递归闸门（第二道；第一道是 `_spawn_subagent` 造子 ctx 时按深度滤掉\n"
      "    # `run_subagent`）。深度 2 = 父 → 子 → 孙，孙这一层不能再派。\n"
      "    if ctx.subagent_depth >= _SUBAGENT_MAX_DEPTH:\n"),
     ("    # ① 递归闸门（第二道；第一道是 `_spawn_subagent` 造子 ctx 时按深度滤掉\n"
      "    # `run_subagent`）。深度 2 = 父 → 子 → 孙，孙这一层不能再派。\n"
      "    if False:\n"),
     "tests/test_agent_subagent.py::test_深度到上限直接拒绝且不调用子运行"),

    ("SUB-4 白名单外的工具被静默过滤（模型以为自己查过）",
     "src/octoever/agent/tools.py",
     "    bad = [n for n in tools if n not in _SUBAGENT_ALLOWED_TOOLS]\n    if bad:\n",
     ("    tools = [n for n in tools if n in _SUBAGENT_ALLOWED_TOOLS]\n"
      "    bad = []\n    if bad:\n"),
     "tests/test_agent_subagent.py::test_点名不可用的工具会明确拒绝且不派发"),

    ("SUB-5 max_iters 不夹平台上限（99 轮传进子运行）",
     "src/octoever/agent/tools.py",
     ("    raw_iters = args.get(\"max_iters\")\n"
      "    if isinstance(raw_iters, bool) or not isinstance(raw_iters, int):\n"
      "        max_iters = cap_iters\n"
      "    else:\n"
      "        max_iters = max(1, min(cap_iters, raw_iters))\n"),
     ("    raw_iters = args.get(\"max_iters\")\n"
      "    if isinstance(raw_iters, bool) or not isinstance(raw_iters, int):\n"
      "        max_iters = cap_iters\n"
      "    else:\n"
      "        max_iters = max(1, raw_iters)\n"),
     "tests/test_agent_subagent.py::test_预算被夹到平台上限并原样传给子运行"),

    ("SUB-6 limit_iters 直接赋值（把租户预算放大而不是收紧）",
     "src/octoever/agent/loop.py",
     "    if limit_iters > 0:\n        max_iters = min(max_iters, int(limit_iters))\n",
     "    if limit_iters > 0:\n        max_iters = int(limit_iters)\n",
     "tests/test_agent_subagent.py::test_limit_只做_min_不放宽"),

    ("SUB-7 子运行与父层共用登记簿（子智能体查的数挤进父层）",
     "src/octoever/agent/tools.py",
     "        query_results=[],\n        last_query={},\n",
     "",
     "tests/test_agent_subagent.py::test_子运行拿到的是全新登记簿"),

    ("SUB-8 把取消也吞掉（父任务已暂停、子运行还在烧 token）",
     "src/octoever/agent/tools.py",
     "    except Exception as e:  # noqa: BLE001 —— 工具绝不抛；取消是 BaseException，不在此列\n",
     "    except BaseException as e:  # noqa: BLE001 —— 变异：连取消也吞\n",
     "tests/test_agent_subagent.py::test_取消异常原样抛出"),

    ("SUB-9 run_agent 入口不把 task_id 填进 ctx（子运行成本记到 \"agent\"）",
     "src/octoever/agent/loop.py",
     ("    if task_id:\n        from dataclasses import replace as _dc_replace\n\n"
      "        ctx = _dc_replace(ctx, task_id=task_id)\n"),
     ("    if False:\n        from dataclasses import replace as _dc_replace\n\n"
      "        ctx = _dc_replace(ctx, task_id=task_id)\n"),
     "tests/test_agent_subagent.py::test_run_agent_把_task_id_填进_ctx"),

    ("SUB-10 日配额上限不再拦（无限次派发）",
     "src/octoever/utils/agent_config_store.py",
     "            if used >= cap:\n",
     "            if False:\n",
     "tests/test_agent_subagent.py::test_日配额用尽后拒绝且与_run_python_分开记账"),

    ("SUB-11 子运行也发外部工具的假告警（父层被引去改配置）",
     "src/octoever/agent/loop.py",
     ("    note = (empty_toolset_reason(ctx.tenant_id) if not specs\n"
      "            else (\"\" if ctx.subagent_tools is not None\n"
      "                  else external_tools_note(ctx.tenant_id, specs)))"),
     ("    note = (empty_toolset_reason(ctx.tenant_id) if not specs\n"
      "            else external_tools_note(ctx.tenant_id, specs))"),
     "tests/test_agent_subagent.py::test_子运行不发外部工具的假告警"),

    ("SUB-12 触顶后不收口（子运行零交付：跑满 N 轮、正文为空）",
     "src/octoever/agent/loop.py",
     "    if ctx.subagent_tools is not None and (_hit_iter_cap or _timed_out):\n",
     "    if (False and ctx.subagent_tools is not None\n            and (_hit_iter_cap or _timed_out)):\n",
     "tests/test_agent_subagent.py::test_子运行触顶后用收口轮带回结论"),

    ("SUB-13 预算在首次派发后冻结（平台配置改了不生效，还要重启）",
     "src/octoever/agent/tools.py",
     "    iters = int(getattr(settings, \"agent_subagent_max_iters\", 8) or 8)\n",
     ("    iters = int(getattr(settings, \"agent_subagent_max_iters\", 8) or 8)\n"
      "    if getattr(_subagent_budget, \"_frozen\", None) is None:\n"
      "        _subagent_budget._frozen = iters\n"
      "    iters = _subagent_budget._frozen\n"),
     "tests/test_agent_subagent.py::test_子智能体预算每次派发现读设置"),

    ("SUB-14 子循环拿不到进度通道（父流那 90 秒又变沉默）",
     "src/octoever/agent/tools.py",
     "            on_event=on_event,\n",
     "            on_event=None,\n",
     "tests/test_agent_subagent.py::test_子运行把进度回调交给子循环"),

    ("SUB-15 工具跑完不还原进度通道（下一发工具的进度挂到上一行）",
     "src/octoever/agent/loop.py",
     "                        _SUBAGENT_EVENT_SINK.reset(_sink_tok)\n",
     "                        pass\n",
     "tests/test_agent_subagent.py::test_子运行进度被翻成父流三档且不转发正文"),

    ("SUB-16 子循环的正文被透传进父流（父屏把它当成自己这一轮说的话）",
     "src/octoever/agent/loop.py",
     "        elif stage == STAGE_TOOL_CALL:\n",
     "        elif stage in (STAGE_TOOL_CALL, STAGE_LLM_DELTA):\n",
     "tests/test_agent_subagent.py::test_子运行进度被翻成父流三档且不转发正文"),

    ("SUB-17 超时这条失败路径不收口（真跑里最常见的那一档照旧零交付）",
     "src/octoever/agent/loop.py",
     "        _timed_out = True\n",
     "        _timed_out = False\n",
     "tests/test_agent_subagent.py::test_子运行超时也用收口轮带回结论"),

    ("SUB-18 超时收口前不补齐缺失的工具结果（网关 400，补了也白补）",
     "src/octoever/agent/loop.py",
     ("            _close_msgs = _fill_missing_tool_results(\n"
      "                messages, \"（本次运行超时，这一步没有取得结果。）\")\n"),
     "            _close_msgs = messages\n",
     "tests/test_agent_subagent.py::test_超时收口前补齐被中断那轮的缺失工具结果"),

    ("SUB-19 有结论时仍说「没有得出结论」（父模型信告警、把结论丢掉）",
     "src/octoever/agent/tools.py",
     ("        head = \"⚠️ 它**没有得出结论**：\" if not answer "
      "else \"⚠️ 它**中途结束**：\"\n"),
     "        head = \"⚠️ 它**没有得出结论**：\"\n",
     "tests/test_agent_subagent.py::test_子运行有结论时不说没有结论"),

    ("SUB-20 白名单里没有表结构与指标口径（子任务只能拿 sql_query 猜表名）",
     "src/octoever/agent/tools.py",
     ("    \"schema_describe\", \"schema_preview\",\n"
      "    \"metrics_dictionary\", \"metric_query\",\n"),
     "",
     "tests/test_agent_subagent.py::test_白名单包含表结构与指标口径四个只读工具"),

    ("SUB-21 子运行开头不告诉它预算（每轮都当还能继续查 ⇒ 永远差一轮）",
     "src/octoever/agent/loop.py",
     ("        messages[0] = SystemMessage(\n"
      "            content=str(messages[0].content or \"\")\n"
      "            + _subagent_budget_note(max_iters, total_timeout))\n"),
     "        pass\n",
     "tests/test_agent_subagent.py::test_子运行开头就知道自己的轮次与秒数"),

    ("SUB-22 预算段不判子运行（主智能体的提示词也长出一段「你只有 N 轮」）",
     "src/octoever/agent/loop.py",
     "    if ctx.subagent_tools is not None and resume_from is None:\n",
     "    if resume_from is None:\n",
     "tests/test_agent_subagent.py::test_子运行开头就知道自己的轮次与秒数"),

    # ── 🆕 批 6a：并行派发 ──
    ("SUB-23 并行写成串行（N 个子运行排队跑，总耗时叠成 N 倍）",
     "src/octoever/agent/tools.py",
     ("    results = await asyncio.gather(\n"
      "        *[_one(job, i) for i, job in enumerate(allowed, start=1)])\n"),
     ("    results = [await _one(job, i)\n"
      "               for i, job in enumerate(allowed, start=1)]\n"),
     "tests/test_agent_subagent.py::test_并行派发是真并发不是串行"),

    ("SUB-24 单发帧也带一个 `sub=None`（契约 6 的帧不再是逐字节相同的）",
     "src/octoever/agent/loop.py",
     ("        if sub is not None:\n            frame[\"sub\"] = sub\n"),
     ("        frame[\"sub\"] = sub\n"),
     "tests/test_agent_subagent.py::test_并行进度帧带上第几路"),

    ("SUB-25 并行派发不需要空间开通（所有存量空间升级后静默多出一个工具）",
     "src/octoever/agent/tools.py",
     ("        if _subagents_parallel_on(tenant_id):\n"
      "            specs += [RUN_SUBAGENTS]\n"),
     "        specs += [RUN_SUBAGENTS]\n",
     "tests/test_agent_subagent.py::test_run_subagents_要空间显式开通且是只读"),

    ("SUB-26 并行派发不看配额（一次调用就能把日配额吃穿）",
     "src/octoever/agent/tools.py",
     ("        if not ok:\n"
      "            skipped.append(f\"子任务 {i}：今天的派发次数已用完（{used}/{quota_cap}），未派发\")\n"
      "            continue\n"),
     ("        if False:\n"
      "            skipped.append(f\"子任务 {i}：今天的派发次数已用完（{used}/{quota_cap}），未派发\")\n"
      "            continue\n"),
     "tests/test_agent_subagent.py::test_并行派发逐个扣配额_用完的那几个不派"),

    # ── 🆕 批 6b：后台派发 ──
    ("SUB-27 后台派发写回前台（父层照旧 await ⇒ 「后台」只是一句谎话）",
     "src/octoever/agent/tools.py",
     ("            outbox.dispatch(\n"
      "                _spawn_subagent(\n"
      "                    job[\"task\"], job[\"tools\"], ctx, job[\"max_iters\"],\n"
      "                    job[\"max_seconds\"], closing_seconds=job[\"closing\"],\n"
      "                    on_event=_sink_for(sub)),\n"),
     ("            await _spawn_subagent(\n"
      "                job[\"task\"], job[\"tools\"], ctx, job[\"max_iters\"],\n"
      "                job[\"max_seconds\"], closing_seconds=job[\"closing\"],\n"
      "                on_event=_sink_for(sub))\n"),
     "tests/test_agent_subagent.py::test_后台派发立刻返回且不等待子运行"),

    ("SUB-28 没有投递箱也照派（结果永远投不出去，配额白扣）",
     "src/octoever/agent/tools.py",
     "        if outbox is None:\n",
     "        if False:\n",
     "tests/test_agent_subagent.py::test_后台派发没有投递箱时拒绝且不扣配额"),

    ("SUB-29 投递不落到上下文里（子运行跑完了，模型永远看不到）",
     "src/octoever/agent/loop.py",
     ("    messages[0] = SystemMessage(content=str(messages[0].content or \"\") + \"\".join(parts))\n"
      "    return True\n"),
     "    return True\n",
     "tests/test_agent_subagent.py::test_后台结果在下一轮模型调用前投递进系统提示词"),

    ("SUB-30 收尾不取消在飞子运行（孤儿协程继续烧 token）",
     "src/octoever/agent/loop.py",
     "    await outbox.cancel_all()\n    outbox.pending_note = ",
     "    outbox.pending_note = ",
     "tests/test_agent_subagent.py::test_收尾取消在飞子运行且说明只算一次"),

    ("SUB-31 子运行的用量不挂父任务（取消时已经花掉的 token 凭空消失）",
     "src/octoever/agent/tools.py",
     "            usage_sink=usage_sink,\n",
     "            usage_sink=None,\n",
     "tests/test_agent_subagent.py::test_子运行的用量挂到父任务的投递箱"),

    # ── 🆕 递归 2 层（2026-11-08 用户拍板）──
    ("SUB-32 孙运行没被滤掉 `run_subagent`（第二层起能无限续派，直到吃光日配额）",
     "src/octoever/agent/tools.py",
     ("    if child_depth >= _SUBAGENT_MAX_DEPTH:\n"
      "        child_tools = [t for t in child_tools if t != _SUBAGENT_SPAWN_TOOL]\n"),
     ("    if False:\n"
      "        child_tools = [t for t in child_tools if t != _SUBAGENT_SPAWN_TOOL]\n"),
     "tests/test_agent_subagent.py::test_到上限的子运行拿不到再派工具"),

    ("SUB-33 第一层子运行没拿到再派工具（递归写着 2 层，实际上只有 1 层）",
     "src/octoever/agent/tools.py",
     ("        # 判据是**子运行的深度**（`ctx.subagent_depth + 1`），不是当前深度。\n"
      "        if ctx.subagent_depth + 1 < _SUBAGENT_MAX_DEPTH:\n"
      "            tools.append(_SUBAGENT_SPAWN_TOOL)\n"),
     ("        # 判据是**子运行的深度**（`ctx.subagent_depth + 1`），不是当前深度。\n"
      "        if False:\n"
      "            tools.append(_SUBAGENT_SPAWN_TOOL)\n"),
     "tests/test_agent_subagent.py::test_第一层子运行拿得到再派工具"),

    ("SUB-34 并行派出的子运行没拿到再派工具（单发有、并行没有 ⇒ 描述与行为不一致）",
     "src/octoever/agent/tools.py",
     ("            # 并行派发本身只在主智能体这一层（上面的闸门），所以这里恒为真；\n"
      "            # 写成同一个条件是为了将来上限变化时两端不漂。\n"
      "            if ctx.subagent_depth + 1 < _SUBAGENT_MAX_DEPTH:\n"
      "                tools.append(_SUBAGENT_SPAWN_TOOL)\n"),
     ("            # 并行派发本身只在主智能体这一层（上面的闸门），所以这里恒为真；\n"
      "            # 写成同一个条件是为了将来上限变化时两端不漂。\n"
      "            if False:\n"
      "                tools.append(_SUBAGENT_SPAWN_TOOL)\n"),
     "tests/test_agent_subagent.py::test_并行派发的子运行默认也能再派一层"),
]
