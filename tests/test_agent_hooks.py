"""运行期钩子（批 7）—— 四个插入点 · 只读+否决 · 空表逐字节等价。

设计稿 ⇒ `docs/agent-runtime-hooks-design.md`。

## 这一层存在的理由，以及本文件守的四条

判据不是"有没有接缝"，而是**加一条策略要改几个文件**。所以本文件最值钱的一条是
`test_拒绝的钩子让模型收到那段文案且工具一次都没被调用`：它证明「一条新策略只写进
`HOOK_REGISTRY`、⛔ 不碰 `loop.py`」这句话**在真实循环上成立**。

1. 🔴 **记挂载点不记实现**：本文件**全程跑真 `run_hooks`**，只把数据源
   （`hooks._HOOKS_BY_POINT`）换成按用例造的 —— ⛔ 不要图省事去 patch `L.run_hooks`：
   那样"钩子根本没被调"与"被调了但返回值没用"这两种错**测不出来**，而它们
   正是这一层最不能有的错（症状全是**静默**的）。
2. 🔴 **空表必须逐字节等价**：`HOOK_REGISTRY` 为空时行为与没有这一层时相同。
   这是本层唯一能把风险压到零的性质。
3. 🔴 **成对纪律**：`after_llm` 在**失败轮**上也要跑一次（与 `round_start/round_end`
   同一条规矩）。少跑那一次，症状是"崩掉的那一轮没有观测"，而那是最需要观测的一轮。
4. 🔴 **只吞 `Exception`、⛔ 不吞 `BaseException`**：吞掉 `CancelledError` 会把
   暂停/关机排干变成**静默卡死**。

⚠️ `tool_names` / `iter` 之类载荷字段本文件只抽查，**逐字钉死**留给契约用例；
这里要守的是**语义**（谁被跑、谁被短路、坏钩子放不放行）。
"""

from __future__ import annotations

import asyncio

import pytest

import octoever.agent.hooks as H
from tests.test_agent_pause import FakeStore, Tools, _calls, _run, _run_seen, _say, _ScriptedLLM
from tests.test_agent_pause import env as _env_fixture
from tests.test_agent_pause import signal as _signal_fixture

# 🔴 别名 import + 模块级别名赋值（与 `test_agent_rounds.py` 同一处理）：
# 用例把 `env` / `signal` 写成形参，直接 `from … import env` 会被 ruff 的 F811
# 判成"形参遮蔽同名 import"，而新文件要过 `scripts/lint-diff.sh` 的增量闸。
env = _env_fixture
signal = _signal_fixture

#: 用例里点名的那条工具（内置裸名）。
_TOOL = "sql_query"


class _Probe:
    """一条探针钩子：记下它看到的载荷，并按需给返回值 / 抛异常。

    ⚠️ 它**必须无状态吗**？—— 不，但它的状态只活在一次用例里（进程内），
    ⛔ 绝不可以是"跨调用记忆"那种设计（设计稿 §4.4 的可重入红线）。
    """

    def __init__(self, point: str, *, verdict=None, boom=None, log: list | None = None,
                 hook_id: str | None = None, priority: int = 100):
        self.point = point
        self.verdict = verdict
        self.boom = boom
        self.log = log if log is not None else []
        self.calls: list[dict] = []
        self.id = hook_id or f"probe_{point}_{id(self)}"
        self.priority = priority

    def fn(self, payload: dict) -> str | None:
        # 🔴 浅拷贝：载荷是"快照式的 dict"（`messages` 是引用，见设计稿 §2.1）。
        # 不拷贝的话，循环随后 append 的助手消息会**倒灌**进这里记的那份。
        self.calls.append(dict(payload))
        self.log.append(self.id)
        if self.boom is not None:
            raise self.boom
        return self.verdict

    def spec(self) -> H.HookSpec:
        return H.HookSpec(id=self.id, point=self.point, fn=self.fn,
                          priority=self.priority, desc="探针")


def _install(monkeypatch, *probes: _Probe) -> None:
    """把这一组探针装成"当前注册表"。⚠️ 走**真的** `_build_sorted`（排序与自检一起被测到）。"""
    monkeypatch.setattr(H, "_HOOKS_BY_POINT", H._build_sorted(tuple(p.spec() for p in probes)))


class _RecordingLLM(_ScriptedLLM):
    """记下**每一次** `astream` 收到的消息文本 —— 「模型收到了什么」只能这样断言。"""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.seen: list[list[str]] = []

    async def astream(self, messages, **kw):
        self.seen.append([str(getattr(m, "content", "")) for m in messages])
        async for chunk in super().astream(messages, **kw):
            yield chunk


class _BoomLLM:
    """第一次 `astream` 就抛 —— 用来走 `after_llm` 的**失败**那一支。"""

    model_name = "boom-model"

    def bind_tools(self, tools):
        return self

    async def astream(self, messages, **kw):
        raise RuntimeError("模型网关不通")
        yield  # pragma: no cover —— 让它仍是个生成器函数


# ═══════════════════════════════════════════════════════════
# 0. 空表：默认状态 + 逐字节等价的锚
# ═══════════════════════════════════════════════════════════

def test_默认注册表是空的四个点都返回放行():
    """🔴 `HOOK_REGISTRY` 为空是**合法且默认**的状态。

    这条不是走过场：它同时钉住"⛔ 别顺手在生产里注册一条钩子"——
    真有生产钩子时它会红，而那时应该做的是**更新这条用例并写清理由**，
    不是删断言。
    """
    assert H.HOOK_REGISTRY == ()
    for point in H.ALL_POINTS:
        assert H.run_hooks(point, {}) is None


@pytest.mark.asyncio
async def test_空表下一次带工具的问答行为不变(env):
    """空表下跑完整一轮（模型 → 工具 → 模型出答案）：照常出答案、工具照跑。"""
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    out = await _run(env, store, [_say("先查一下。") + _calls(_TOOL), _say("答案。")],
                     [t.spec(_TOOL)])
    assert out["paused"] is False
    assert out["answer"] == "答案。"
    assert t.n == {_TOOL: 1}


# ═══════════════════════════════════════════════════════════
# 1. 四个点都真的被跑到
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_四个点在一次带工具的问答里全部被跑到(env, monkeypatch):
    """⭐ 接缝的**存在性**：模型前后 + 工具前后，四个点各至少一次。

    ⚠️ 少了任何一个，就是一个"文档里写了、代码里没有"的点 —— 而那类是
    最难发现的：没人会去数。
    """
    logs: list = []
    probes = [_Probe(p, log=logs) for p in H.ALL_POINTS]
    _install(monkeypatch, *probes)
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    await _run(env, store, [_say("先查一下。") + _calls(_TOOL), _say("答案。")],
               [t.spec(_TOOL)])

    hit = {p.point for p in probes if p.calls}
    assert hit == set(H.ALL_POINTS), f"这几个点一次都没跑：{set(H.ALL_POINTS) - hit}"


# ═══════════════════════════════════════════════════════════
# 2. ⭐ 唯一有能动性的点：before_tool 的**否决**
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_拒绝的钩子让模型收到那段文案且工具一次都没被调用(env, monkeypatch):
    """⭐⭐ **本文件最值钱的一条** —— 它就是这一层的立论：

    一条策略**只写进 `HOOK_REGISTRY`**（⛔ 不碰 `loop.py`），就能让某类工具一律不执行，
    并把原因如实告诉模型。两句断言缺一不可：
    - `t.n == {}` —— handler **一次都没被拨号**（否决必须是**拒绝执行**，不是"执行了但把结果藏起来"）；
    - 第二轮模型收到的消息里**有那段文案** —— 不喂回去，模型会以为工具成功了、
      然后基于一个不存在的结果**编一个答案**。
    """
    deny_text = "这个空间不允许执行数据查询，请直接说明你需要哪些字段。"
    _install(monkeypatch, _Probe(H.POINT_BEFORE_TOOL, verdict=deny_text))
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    llm = _RecordingLLM([_say("先查一下。") + _calls(_TOOL), _say("好的。")])
    out = await _run_seen(env, store, llm, [t.spec(_TOOL)])

    assert t.n == {}, "钩子拒绝了，工具却还是被调用了"
    assert out["answer"] == "好的。"
    joined = "\n".join("\n".join(m) for m in llm.seen)
    assert deny_text in joined, "拒绝文案没有回喂给模型 —— 它会以为工具成功了"


@pytest.mark.asyncio
async def test_钩子抛异常时该次调用照常放行(env, monkeypatch):
    """🔴 **校验器的故障 ≠ 这个入参危险**（逐字照 `_run_pre_check` 的取舍）。

    坏钩子的症状长这样：**每次调用都被放行、日志里每轮一行 WARNING**。
    这条用例钉的是"放行"那一半；WARNING 由 `caplog` 那半不在这里（本仓有成例，
    见 `test_agent_*` 里 caplog 的用法），因为真正致命的是**行为**不是日志。
    """
    _install(monkeypatch, _Probe(H.POINT_BEFORE_TOOL, boom=RuntimeError("钩子自己坏了")))
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    out = await _run(env, FakeStore(), [_say("先查一下。") + _calls(_TOOL), _say("答案。")],
                     [t.spec(_TOOL)])
    assert t.n == {_TOOL: 1}, "钩子抛异常把这次调用也带走了 —— fail-open 没了"
    assert out["answer"] == "答案。"


@pytest.mark.asyncio
async def test_一条坏钩子不拖垮同一轮里后面的钩子(env, monkeypatch):
    """异常是**逐条隔离**的：坏的那条跳过，后面的照跑（"继续跑下一条"）。"""
    good = _Probe(H.POINT_BEFORE_LLM, hook_id="good", priority=200)
    _install(monkeypatch, _Probe(H.POINT_BEFORE_LLM, boom=RuntimeError("坏"), priority=100), good)
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    await _run(env, store, [_say("直接答。")], [t.spec(_TOOL)])
    assert good.calls, "前面的钩子抛了异常，后面的**一条都没跑**"


@pytest.mark.asyncio
async def test_第一条拒绝之后后面的不再跑(env, monkeypatch):
    """短路：`before_tool` 上第一条返回 `str` 即停。

    ⚠️ 这条与"顺序有意义"是同一件事的两面 —— 所以排序必须**确定**（下一条用例）。
    """
    logs: list = []
    _install(monkeypatch,
             _Probe(H.POINT_BEFORE_TOOL, verdict="拒绝", hook_id="first", priority=10, log=logs),
             _Probe(H.POINT_BEFORE_TOOL, hook_id="second", priority=20, log=logs))
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    await _run(env, store, [_say("先查一下。") + _calls(_TOOL), _say("答案。")],
               [t.spec(_TOOL)])
    assert logs == ["first"], f"短路没生效（跑过的钩子：{logs}）"


@pytest.mark.asyncio
async def test_按优先级排序且同优先级按声明序(env, monkeypatch):
    """排序键 = `(priority, 声明序)`；同值**保持声明序**（`sorted` 是稳定的）。

    ⚠️ 声明序在这里刻意**与 priority 相反**：`low`(10) 声明在后、`high`(20) 声明在前
    ⇒ 若实现丢掉 priority、或把声明序当成主键，跑出来的顺序**都不对**。
    两条同 priority 的 `tie_a` / `tie_b` 再钉住"稳定"那一半。
    """
    logs: list = []
    _install(monkeypatch,
             _Probe(H.POINT_BEFORE_LLM, hook_id="high", priority=20, log=logs),
             _Probe(H.POINT_BEFORE_LLM, hook_id="low", priority=10, log=logs),
             _Probe(H.POINT_BEFORE_LLM, hook_id="tie_a", priority=30, log=logs),
             _Probe(H.POINT_BEFORE_LLM, hook_id="tie_b", priority=30, log=logs))
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    await _run(env, store, [_say("直接答。")], [t.spec(_TOOL)])
    # 一轮只跑一次 ⇒ 取第一次出现的四连
    assert logs[:4] == ["low", "high", "tie_a", "tie_b"], f"顺序不对：{logs[:4]}"


# ═══════════════════════════════════════════════════════════
# 3. 成对纪律：失败轮的 after_llm / 被拒的 after_tool
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_模型调用失败时_after_llm_也要跑一次(env, monkeypatch):
    """🔴 与 `round_start`/`round_end` **同生共死**：不许"有事才跑"。

    少跑失败那一次，症状是"**崩掉的那一轮没有观测**" —— 而那正是最需要观测的一轮。
    """
    probe = _Probe(H.POINT_AFTER_LLM)
    _install(monkeypatch, probe)
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    out = await _run_seen(env, store, _BoomLLM(), [t.spec(_TOOL)])

    assert out["paused"] is False
    assert probe.calls, "模型调用失败的那一轮，after_llm 一次都没跑"
    assert probe.calls[0]["ok"] is False
    assert "模型网关不通" in str(probe.calls[0]["error"])


@pytest.mark.asyncio
async def test_工具被拒时_after_tool_也跑且看到的是最终文案(env, monkeypatch):
    """🔴 `after_tool` 写在**四条结局的汇流点**上 ⇒ 被拒那一路也跑到。

    ⚠️ 口径是**模型将看到的那一段**：钩子看到的 `out` 必须与回喂给模型的**逐字节相同**。
    这条同时挡住两种错法：把钩子挪进成功分支（跑不到）、
    或者拿"原始返回值"当口径（"我们截断/包裹了什么"就没人能回答）。
    """
    deny_text = "这个空间不允许执行数据查询。"
    probe = _Probe(H.POINT_AFTER_TOOL)
    _install(monkeypatch, _Probe(H.POINT_BEFORE_TOOL, verdict=deny_text), probe)
    store = FakeStore()
    t = Tools(store, names=(_TOOL,))
    await _run(env, store, [_say("先查一下。") + _calls(_TOOL), _say("好的。")],
               [t.spec(_TOOL)])

    assert probe.calls, "工具被拒的那一次，after_tool 没跑"
    assert probe.calls[0]["ok"] is False
    assert probe.calls[0]["out"] == deny_text
    assert probe.calls[0]["tool"] == _TOOL


# ═══════════════════════════════════════════════════════════
# 4. 只吞 Exception：取消必须冒出去
# ═══════════════════════════════════════════════════════════

def test_钩子里抛出的_CancelledError_必须冒出去():
    """🔴 `except Exception` **不是** `BaseException`。

    吞掉 `CancelledError` 会把暂停/关机排干变成**静默卡死** ——
    `_race_tool_call` 的取消路径正是靠它传播的（那边有一句逐字的注释）。
    """
    probe = _Probe(H.POINT_BEFORE_LLM, boom=asyncio.CancelledError())
    saved = H._HOOKS_BY_POINT
    try:
        H._HOOKS_BY_POINT = H._build_sorted((probe.spec(),))
        with pytest.raises(asyncio.CancelledError):
            H.run_hooks(H.POINT_BEFORE_LLM, {})
    finally:
        H._HOOKS_BY_POINT = saved


# ═══════════════════════════════════════════════════════════
# 5. import 时自检（⛔ 不截断、⛔ 不让它跑到运行时）
# ═══════════════════════════════════════════════════════════

def test_点不合法或_id_撞车或超上限都在建表时炸():
    """三条自检各一次。它们错了的症状是**静默**的（钩子不跑 / 顺序变了而没人知道）。"""
    def _spec(hid="h", point=H.POINT_BEFORE_LLM, fn=None, priority=100):
        return H.HookSpec(id=hid, point=point, fn=fn or (lambda _p: None), priority=priority)

    with pytest.raises(ValueError):
        H._build_sorted((_spec(point="before_everything"),))
    with pytest.raises(ValueError):
        H._build_sorted((_spec(hid="same"), _spec(hid="same")))
    with pytest.raises(TypeError):
        H._build_sorted((_spec(fn="不是函数"),))
    over = tuple(_spec(hid=f"h{i}") for i in range(H.MAX_HOOKS_PER_POINT + 1))
    with pytest.raises(ValueError):
        H._build_sorted(over)
    # ⚠️ 边界另一侧：**恰好**等于上限是合法的（否则这条自检会把合理的用法一起挡掉）
    at_limit = tuple(_spec(hid=f"h{i}") for i in range(H.MAX_HOOKS_PER_POINT))
    assert H._build_sorted(at_limit)[H.POINT_BEFORE_LLM] == at_limit


# ═══════════════════════════════════════════════════════════
# 变异清单（本仓铁律：**没红的用例是空用例**）
# ═══════════════════════════════════════════════════════════
#
#     .venv/bin/python scripts/mutate.py tests/test_agent_hooks.py
#
# 🔴 用 4 元组给每条**各自点名目标文件**（判据跨 `hooks.py` 与 `loop.py`）。
# ⚠️ 锚点必须在目标文件里**恰好出现一次**。
MUTATIONS = [
    # ① 钩子抛异常不再被隔离 ⇒ 坏钩子拖垮整轮
    ("A1 `run_hooks` 去掉逐条隔离", "src/octoever/agent/hooks.py",
     ('            verdict = h.fn(payload)\n'
      '        except Exception:   # 见 docstring：只吞 Exception，⛔ 不吞 BaseException（那会吞掉取消）\n'
      '            logger.warning(\n'
      '                f"[agent] 钩子 {h.id} 在 {point} 上抛异常，按放行处理（其后钩子照跑）",\n'
      '                exc_info=True)\n'
      '            continue'),
     ('            verdict = h.fn(payload)\n'
      '        except ZeroDivisionError:\n'
      '            continue')),

    # ② `before_tool` 的否决被丢掉（工具照跑）
    ("A2 `before_tool` 的返回值被忽略", "src/octoever/agent/loop.py",
     '        if deny is None:\n            deny = _run_pre_check(spec, args)',
     ('        deny = None\n'
      '        if deny is None:\n'
      '            deny = _run_pre_check(spec, args)')),

    # ③ 排序丢掉 priority（只剩声明序）
    ("A3 建表时不再按 priority 排序", "src/octoever/agent/hooks.py",
     '        out[point] = tuple(sorted(items, key=lambda h: h.priority))',
     '        out[point] = tuple(items)'),

    # ④ 失败轮的 after_llm 被删掉（"有事才跑"）
    # ⚠️ 必须整段替换（含收尾的 `})`）—— 只换开头会留下一个括号不配对的
    # `loop.py`，那时用例是**收集失败**（ERROR）而不是断言失败，等于"装置自己
    # 崩了"（假绿陷阱 #24），红得不明不白。
    ("A4 模型调用失败时不再跑 after_llm", "src/octoever/agent/loop.py",
     ('                    run_hooks(POINT_AFTER_LLM, {\n'
      '                        "v": CONTRACT_VERSION, "task_id": task_id, "tenant": ctx.tenant_id,\n'
      '                        "iter": i, "iters": iters, "messages": messages,\n'
      '                        "tool_names": tool_names, "ok": False, "error": str(e),\n'
      '                        "text": state.get("full") or "", "tool_calls": [],\n'
      '                        "elapsed_ms": int((time.perf_counter() - t_round) * 1000),\n'
      '                    })'),
     ('                    _ = (task_id, i, iters, messages, tool_names, str(e),\n'
      '                         state.get("full") or "",\n'
      '                         int((time.perf_counter() - t_round) * 1000))')),

    # ⑤ 吞掉取消（`except Exception` → `except BaseException`）
    ("A5 `run_hooks` 连 `CancelledError` 一起吞", "src/octoever/agent/hooks.py",
     '        except Exception:   # 见 docstring：只吞 Exception，⛔ 不吞 BaseException（那会吞掉取消）',
     '        except BaseException:   # 变异：连 CancelledError 一起吞'),

    # ⑥ `after_tool` 挪进成功分支 ⇒ 被拒那一路漏掉
    ("A6 `after_tool` 只在工具成功时跑", "src/octoever/agent/loop.py",
     ('    run_hooks(POINT_AFTER_TOOL, {\n'
      '        "v": CONTRACT_VERSION, "task_id": task_id, "tenant": ctx.tenant_id,\n'
      '        "iter": round_idx, "round": round_idx, "slot": slot,\n'
      '        "tool": name, "args": args, "ok": ok, "out": out, "elapsed_ms": elapsed_ms,\n'
      '    })'),
     ('    if ok:\n'
      '        run_hooks(POINT_AFTER_TOOL, {\n'
      '            "v": CONTRACT_VERSION, "task_id": task_id, "tenant": ctx.tenant_id,\n'
      '            "iter": round_idx, "round": round_idx, "slot": slot,\n'
      '            "tool": name, "args": args, "ok": ok, "out": out, "elapsed_ms": elapsed_ms,\n'
      '        })')),
]
