"""批 5：SSE 事件**契约** —— stage 常量表 / 契约版本 / 载荷声明。

本文件守的是三件**静默**的事（三件都不会让任何界面报错）：

1. 🔴 **表与实发漂移**：有人在 `loop.py` 里加了一帧，而 `agent/events.py::STAGES`
   没跟上 —— 前端 `handleEvent` 是 if/else 链，多出来的帧被**静默忽略**。
   轮级事件（批 2/3）撞的正是这一条。
2. 🔴 **某一类帧没有版本字段**。最容易漏的是 `error`：它**不走 `emit`**，
   是 `routes_agent.py` 里直接 `queue.put` 的一帧。前端只会把没有 `v` 的帧
   当成旧服务端，**静默**走兼容分支。
3. 🔴 **载荷里多出声明外的键**：有人随手塞了字段而契约没更新。

⚠️ 「表」与「实发」必须**互证**：只测表 = 在测自己刚写的常量（恒绿）；
只测实发 = 不知道有没有漏。所以下面既有静态扫描，也有端到端逐帧比。

⚠️ 本文件**不**碰终止语义 —— 那是 `runner.TERMINAL_STAGES` 的单一真值，
这里只断言它**是 `STAGES` 的子集**（⛔ 不另立一份）。
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from octoever.agent.events import (CONTRACT_VERSION, PAYLOAD_KEYS, STAGES,
                                   STAGE_DONE, STAGE_ERROR, STAGE_LLM_DELTA,
                                   STAGE_PAUSED, STAGE_ROUND_END, STAGE_ROUND_START,
                                   STAGE_TASK, STAGE_THINK, STAGE_TOOL_CALL,
                                   STAGE_TOOL_RESULT)
from octoever.main import app

TENANT = "default"
ROOT = Path(__file__).resolve().parents[1]

#: **发帧的那三个模块**。只有它们该出现 stage 字面量 —— 测试里的假事件是**喂进去的
#: 载荷**，不是发帧点，⛔ 别把 `tests/` 也扫进来（那会把假事件误判成发射器）。
EMITTERS = (
    "src/octoever/agent/loop.py",
    "src/octoever/agent/runner.py",
    "src/octoever/api/routes_agent.py",
)


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-events-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("agent_user", "Agent@12345", TENANT, role="analyst")


def _client() -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token('agent_user', TENANT, 'analyst')}"})


def _sse_events(text: str) -> list[dict]:
    out = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _install_agent(monkeypatch, events: list[dict], result: dict | None = None):
    """把 `run_agent` 换成脚本化实现（⛔ 不打桩 HTTP / SSE 本身 —— 契约要测的正是
    那一段序列化）。

    ⚠️ 形参表必须与真实签名同步；漂了会当场 `TypeError`（那是好事，见
    `tests/test_agent_api.py::_fake_agent` 的同款注释）。
    """
    import octoever.agent.runner as _runner

    async def _fake(question, ctx, *, history=None, on_event=None, store=None,
                    task_id="", resume_from=None, await_outcome=None):
        for e in events:
            on_event(dict(e))
        return result or {
            "answer": "合成答案", "agent_trace": [], "tools_available": [],
            "note": "", "unfinished": "", "iters": 1, "elapsed_ms": 12,
        }

    monkeypatch.setattr(_runner, "run_agent", _fake)


# ═══════════════════════════════════════════════════════════
# 1. 表本身：完整、不重复、与终止集合相容
# ═══════════════════════════════════════════════════════════

def test_stage_table_is_complete_and_unique():
    """`STAGES` 与 `PAYLOAD_KEYS` **一一对应**，且没有重复项。

    🔴 两个集合必须同进同出：只加 `STAGES` 忘了 `PAYLOAD_KEYS` ⇒ 那类帧的载荷
    完全没人管（下面那条端到端断言会失去判据，而它**照样全绿**）。
    """
    assert len(STAGES) == len(set(STAGES)), "STAGES 里有重复项"
    assert set(STAGES) == set(PAYLOAD_KEYS), (
        "STAGES 与 PAYLOAD_KEYS 的键集不一致："
        f"只在 STAGES 里 {sorted(set(STAGES) - set(PAYLOAD_KEYS))}、"
        f"只在 PAYLOAD_KEYS 里 {sorted(set(PAYLOAD_KEYS) - set(STAGES))}")


def test_contract_keys_are_not_declared_as_payload():
    """`stage` 与 `v` 是**契约层**的键，⛔ 不许出现在任何载荷声明里。

    变异：往 `PAYLOAD_KEYS[STAGE_DONE]` 里加 `"v"` ⇒ 变红。它看着无害，实际是把
    "版本由契约统一盖"这件事降级成"某一帧自己带"—— 下一个 stage 就会漏。
    """
    for name, keys in PAYLOAD_KEYS.items():
        assert "stage" not in keys, f"{name} 的载荷声明里不该有 `stage`"
        assert "v" not in keys, f"{name} 的载荷声明里不该有 `v`"


def test_terminal_stages_are_a_subset_of_the_table():
    """终止集合**继续从单一真值派生**（`runner.TERMINAL_STAGES`），这里只断言它没跑出表。

    ⛔ 本文件不定义终止集合 —— 那就是第二份真值了（漏发终止帧 = 界面永远转圈）。
    """
    from octoever.agent.runner import TERMINAL_STAGES
    assert TERMINAL_STAGES == (STAGE_DONE, STAGE_PAUSED), (
        "终止集合变了 —— 变可以，但必须同时确认前端 `handleEvent` 里有对应分支"
        "（这条不是形式主义：漏一处就是「界面永远转圈」，而日志里一切正常）")
    assert set(TERMINAL_STAGES) <= set(STAGES), "终止集合里有不在 STAGES 里的 stage"


# ═══════════════════════════════════════════════════════════
# 2. 发帧点：⛔ 不再有裸字面量
# ═══════════════════════════════════════════════════════════

def _stage_sites(path: Path) -> list[tuple[int, object]]:
    """AST 找出所有 `"stage": <值>` 的**值节点**（连同行号）。

    ⚠️ 走 AST 而不是正则：`{"stage": STAGE_DONE}` 与 `{"stage": "done"}` 在正则眼里
    只差一对引号，而本文件要判的**正是这个区别**。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[int, object]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant) and k.value == "stage":
                found.append((node.lineno, v))
    return found


def test_emitters_use_stage_constants_not_literals():
    """三个发帧模块里**一处** stage 字符串字面量都不许有。

    这是"stage 收成常量表"这件事**唯一可机械验证**的形态 —— 没有它，"收成常量表"
    只是文档里的一句话，而下次加 stage 的人照旧会复制一行字面量。

    ⚠️ 本批之前真实踩到的形状：把 `{"stage": "llm_delta", …}` 改成 `{STAGE_LLM_DELTA, …}`
    —— **丢掉键名**。那是 `{a, "k": v}`，Python **语法错**（集合与字典不能混），
    整个模块 import 就炸。所以下面同时钉住"值是名字"与"键名还在"。

    变异：把 `runner.py` 的 `STAGE_TASK` 改回 `"task"` ⇒ 变红。
    """
    bad: list[str] = []
    for rel in EMITTERS:
        for lineno, value in _stage_sites(ROOT / rel):
            if isinstance(value, ast.Constant):
                bad.append(f"{rel}:{lineno} → \"stage\": {value.value!r}")
    assert not bad, (
        "发帧点仍有裸 stage 字面量（应改用 `agent/events.py` 的常量）：\n  "
        + "\n  ".join(bad))


def test_every_declared_stage_is_actually_wired_to_an_emit_site():
    """表里的每个 stage 都得**在发帧模块里以常量形式真的被用到**。

    判据是 AST 里那些 `"stage": <名字>` 的**名字解析后恰好等于 `STAGES` 的取值集合**
    —— 既挡住"表里躺着没人发"，也挡住"发了但没登记"。

    ⚠️ 比较的是**解析后的 stage 值**（`STAGE_DONE` → `"done"`），不是常量名本身：
    拿名字去比取值集合会**永远不等**（那是一眼能看出的错，但值得写下来 —— 它正是
    本文件第一版的样子）。

    ⚠️ 早先写法是"常量名是否是源码的子串"。那是**假绿**：每个模块顶部的
    `from .events import (STAGE_A, STAGE_B, …)` 那一行本身就是子串 ⇒ 断言其实只在
    测 import 语句，把常量从发帧点摘掉照样全绿。
    """
    from octoever.agent import events as _ev
    used: set[str] = set()
    for rel in EMITTERS:
        for _lineno, value in _stage_sites(ROOT / rel):
            if isinstance(value, ast.Name):
                # 解析不出来的名字**原样留着**：它会出现在下面那句报错里，
                # 比抛 KeyError 更有用（一眼看出是拼错了还是引错了模块）。
                used.add(getattr(_ev, value.id, value.id))
    assert used == set(STAGES), (
        f"表与发帧点对不上 —— 只声明没使用 {sorted(set(STAGES) - used)}、"
        f"使用了却没声明 {sorted(used - set(STAGES))}")


# ═══════════════════════════════════════════════════════════
# 3. 端到端：每一帧都有版本、且载荷不越界
# ═══════════════════════════════════════════════════════════

#: 脚本化的发帧序列 —— 覆盖除 `error` 外的**全部** stage（`error` 单独一条用例，
#: 因为它要的是"抛异常"这个前提，而不是"多发一帧"）。
_SCRIPTED = [
    {"stage": STAGE_LLM_DELTA, "phase": "agent", "step": "0", "cand": 0, "reasoning": "", "text": "答"},
    {"stage": STAGE_THINK, "text": "平台的话", "step": "0"},
    {"stage": STAGE_ROUND_START, "iter": 1, "iters": 3},
    {"stage": STAGE_ROUND_END, "iter": 1, "iters": 3, "elapsed_ms": 12, "ok": True},
    {"stage": STAGE_TOOL_CALL, "tool": "t", "args": "{}", "idx": "0.0"},
    {"stage": STAGE_TOOL_RESULT, "tool": "t", "ok": True, "summary": "s", "elapsed_ms": 5, "idx": "0.0"},
]


def test_every_frame_carries_version_and_declared_keys(_user, monkeypatch):
    """🔴 **每一帧**都带 `v`，且载荷键全部在 `PAYLOAD_KEYS[stage]` 里。

    `task` 那一帧由 `runner.start_task` 发（不是脚本发的）、`done` 由 `runner` 发
    ⇒ 这三类都在同一条断言里被扫到。

    变异：把 `routes_agent.py` 里那句 `_stamp_event(ev)` 换回裸 `ev` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _install_agent(monkeypatch, _SCRIPTED)

    r = _client().post("/api/v1/agent/run", json={"question": "本月案情"})
    assert r.status_code == 200
    events = _sse_events(r.text)
    assert events, "一帧都没有 —— SSE 那条链断了"

    for e in events:
        stage = e.get("stage")
        assert stage in STAGES, f"发了一个不在表里的 stage：{stage!r}"
        assert e.get("v") == CONTRACT_VERSION, (
            f"{stage} 这一帧没有契约版本（v={e.get('v')!r}）—— 前端会把它当成旧服务端"
            "**静默**走兼容分支，而没有任何界面会报错")
        extra = set(e) - {"stage", "v"} - set(PAYLOAD_KEYS[stage])
        assert not extra, (
            f"{stage} 的载荷里有多出声明外的键 {sorted(extra)} —— 要么从帧里去掉，"
            f"要么到 `agent/events.py::PAYLOAD_KEYS` 里登记它（登记了就是契约的一部分）")

    seen = [e["stage"] for e in events]
    assert seen[0] == STAGE_TASK and seen[-1] == STAGE_DONE, f"首尾帧不对：{seen}"
    for s in (STAGE_LLM_DELTA, STAGE_THINK, STAGE_ROUND_START, STAGE_ROUND_END,
              STAGE_TOOL_CALL, STAGE_TOOL_RESULT):
        assert s in seen, f"{s} 没被转发到流里（脚本发了，端点/执行体吞了）"


def test_error_frame_carries_version_too(_user, monkeypatch):
    """🔴 流内 `error` 那一帧**也要有版本** —— 它是唯一**不走 `emit`** 的帧
    （`routes_agent.py` 直接 `queue.put`），也正是"在每个 emit 点各盖一次版本"
    这种做法必然会漏掉的那一个。

    变异：把 `_stamp_event(ev)` 从序列化那行删掉 ⇒ 变红。
    """
    import octoever.agent.runner as _runner
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})

    async def _boom(question, ctx, *, history=None, on_event=None, store=None,
                    task_id="", resume_from=None, await_outcome=None):
        raise RuntimeError("上游炸了")

    monkeypatch.setattr(_runner, "run_agent", _boom)

    r = _client().post("/api/v1/agent/run", json={"question": "x"})
    assert r.status_code == 200, "流已经开始，状态码不该变"
    err = [e for e in _sse_events(r.text) if e.get("stage") == STAGE_ERROR]
    assert len(err) == 1, f"应当恰好一帧 error，实得 {len(err)}"
    assert err[0].get("v") == CONTRACT_VERSION, "error 帧没有契约版本"
    extra = set(err[0]) - {"stage", "v"} - set(PAYLOAD_KEYS[STAGE_ERROR])
    assert not extra, f"error 帧里有声明外的键：{sorted(extra)}"
