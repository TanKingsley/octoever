"""E3：证据强度（边强度口径）+ 负证据（「已查无」）。

本文件钉住四条**静默失效**面：

1. **强度被画成 0**：属性缺失/非数值时若回落 0，界面会把「没有这个量」画成
   「量最小」——证据链上这是相反的意思。必须**不下发** `strength`。
2. **跨 kind 比大小**：金额/次数/分数不是一把尺子。后端只下发 `attr+unit+value`，
   是否可比由前端按 kind 分组决定（本文件只钉后端口径里「单位随 kind 走」）。
3. **意图没记下来**：带 `intent` 且 0 行的步若只进步骤表，摘要与出口都看不到
   「查过了、没有」；两者必须同时有。
4. **没有意图的 0 行被当成负证据**：那只能说明这条 SQL 没查到，说明不了
   「这件事查过了没有」——混进来就是摘要凭空多出结论。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from octoever.db.executor import ExecuteResult
from octoever.entity_graph import vocab
from octoever.entity_graph.gates import SchemaSnapshot
from octoever.entity_graph.graph import _Edge
from octoever.entity_graph.runner import RunnerContext, run_entity_graph
from octoever.entity_graph.step import StepError, parse_step
from octoever.validator.sql_validator import SQLValidator

# ---------------------------------------------------------------- 强度


def _edge(kind: str, **attrs) -> dict:
    return _Edge(id="e1", kind=kind, source="phone:1", target="phone:2",
                 attrs=dict(attrs), label="同住", meaning="同一地址").to_dict()


def test_强度只下发声明过的数值属性():
    d = _edge("calls", cnt=12)
    assert d["strength"] == {"attr": "cnt", "unit": "次", "value": 12}


def test_属性缺失是非数值时不下发强度_绝不回落0():
    """🔴 缺席 ≠ 0。回落 0 会被画成「量最小」，是相反的证据。"""
    assert "strength" not in _edge("calls")
    assert "strength" not in _edge("calls", cnt="12")
    assert "strength" not in _edge("calls", cnt=None)
    assert "strength" not in _edge("calls", cnt=True)


def test_没声明强度的kind不下发():
    """`shares_account` 没有 strength 声明 ⇒ 再多属性也不画强度。"""
    assert "strength" not in _edge("shares_account", cnt=99)
    # custom 也不画（模型自创属性没有统一口径）
    assert "strength" not in _edge("custom", cnt=99)


def test_单位随kind走():
    assert vocab.strength_of("calls") == ("cnt", "次")
    assert vocab.strength_of("transfers") == ("amt", "元")
    assert vocab.strength_of("shares_account") is None
    assert vocab.strength_of("custom") is None
    assert vocab.strength_of("no_such_kind") is None


def test_图例把强度口径一并下发():
    """前端画边宽要按 kind 分组 —— 分组依据只能是后端下发的口径。"""
    lg = {e["key"]: e for e in vocab.legend()["edges"]}
    assert lg["calls"]["strength"] == {"attr": "cnt", "unit": "次"}
    assert lg["transfers"]["strength"] == {"attr": "amt", "unit": "元"}
    assert lg["shares_account"]["strength"] is None
    assert lg[vocab.CUSTOM_KIND]["strength"] is None


# ---------------------------------------------------------------- intent 解析


def _raw(**over) -> dict:
    raw = {
        "purpose": "找通话对象",
        "sql": ("SELECT callee_phone AS peer, COUNT(*) AS cnt FROM case_call_record "
                "WHERE caller_phone = :seed GROUP BY callee_phone"),
        "params": {"seed": "13600010001"},
        "produces": {
            "nodes": [{"type": "phone", "id_col": "peer"}],
            "edges": [{"kind": "calls",
                       "source": {"ref": "node", "id": "phone:13600010001"},
                       "target": {"type": "phone", "id_col": "peer"},
                       "attrs": ["cnt"]}],
        },
        "advances_depth": 1,
    }
    raw.update(over)
    return raw


def test_intent可省():
    assert parse_step(_raw()).intent == ""
    assert parse_step(_raw(intent="")).intent == ""
    assert parse_step(_raw(intent=" 想排除同住 ")).intent == "想排除同住"


def test_intent过长或不是字符串被拒():
    with pytest.raises(StepError) as ei:
        parse_step(_raw(intent="长" * 121))
    assert ei.value.code == "bad_shape"
    with pytest.raises(StepError):
        parse_step(_raw(intent=123))


def test_可选键不等于放开多余键():
    with pytest.raises(StepError) as ei:
        parse_step(_raw(intents="拼错"))
    assert "intents" in str(ei.value)


# ---------------------------------------------------------------- 负证据


class _Msg:
    def __init__(self, text: str):
        self.content = text


class FakeLLM:
    def __init__(self, outputs=()):
        self.outputs = list(outputs)

    async def ainvoke(self, messages):
        if not self.outputs:
            return _Msg(json.dumps({"finished": True, "summary": "已够"}))
        item = self.outputs.pop(0)
        return _Msg(item if isinstance(item, str) else json.dumps(item))


class FakeExecutor:
    def __init__(self, results=()):
        self.results = list(results)

    def validate(self, sql, allow_dml=False):
        return True, None

    def execute(self, sql, allow_dml=False, max_rows=None, tenant_id=None,
                guard_sql=None):
        if self.results:
            return self.results.pop(0)
        return ExecuteResult(success=True, sql="", columns=[], rows=[], row_count=0)


def _ok(columns, rows):
    return ExecuteResult(success=True, sql="", columns=list(columns),
                         rows=[tuple(r) for r in rows], row_count=len(rows))


def _ctx(llm, executor) -> RunnerContext:
    return RunnerContext(
        tenant_id="t-eg-e3", username="tester", role="", dialect="mysql",
        schema=SchemaSnapshot(
            table_names={"case_call_record"},
            columns={"case_call_record": {"caller_phone", "callee_phone", "cnt"}}),
        validator=SQLValidator(dialect="mysql"), executor=executor,
        question="从种子号码找人", llm=llm,
        seeds=[{"id": "phone:13600010001", "type": "phone",
                "label": "13600010001"}],
        depth=3, steps=6, time_budget=30.0, audit_enabled=False,
        breaker_enabled=False,
    )


def _run(ctx) -> list[dict]:
    async def go():
        return [ev async for ev in run_entity_graph(ctx)]
    return asyncio.run(go())


def _done(events) -> dict:
    dones = [e for e in events if e["event"] == "done"]
    assert len(dones) == 1
    return dones[0]["data"]


@pytest.fixture(autouse=True)
def _no_rls(monkeypatch):
    def _apply(**kw):
        class R:
            blocked = None
            applied = False
            sql = kw["sql"]
            code = ""
            bypassed = False

            def __init__(self):
                self.rule_ids: list = []
                self.rule_details: list = []
        return R()
    monkeypatch.setattr("octoever.utils.rls_policy.apply_rls", _apply)
    monkeypatch.setattr("octoever.utils.column_acl.hidden_columns_any_table",
                        lambda *a, **kw: set())


def test_intent加零行记为负证据并进摘要():
    llm = FakeLLM([_raw(intent="想排除两人同住")])
    events = _run(_ctx(llm, FakeExecutor([_ok(["peer", "cnt"], [])])))
    done = _done(events)
    assert done["negatives"] == [{
        "step_id": 1, "intent": "想排除两人同住",
        "sql": _raw()["sql"], "row_count": 0,
    }]
    assert done["steps"][0]["intent"] == "想排除两人同住"
    assert "已查无（负证据）" in done["brief"]
    assert "想排除两人同住" in done["brief"]


def test_intent加有行不记负证据():
    llm = FakeLLM([_raw(intent="想排除两人同住")])
    done = _done(_run(_ctx(llm, FakeExecutor([_ok(["peer", "cnt"], [["139", 1]])]))))
    assert done["negatives"] == []
    assert done["steps"][0]["intent"] == "想排除两人同住"
    assert "已查无" not in done["brief"]


def test_没写intent的零行不是负证据():
    """只能说明这条 SQL 没查到，说明不了「这件事查过了没有」。"""
    llm = FakeLLM([_raw()])
    done = _done(_run(_ctx(llm, FakeExecutor([_ok(["peer", "cnt"], [])]))))
    assert done["negatives"] == []
    assert "intent" not in done["steps"][0]
    assert "已查无" not in done["brief"]
