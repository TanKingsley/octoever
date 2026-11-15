"""实体关系检索 P0-2：闸门编排（`entity_graph/gates.py`）。

本文件钉住的四条口径：

1. 🔴 **`guard_sql` 是 RLS 注入前的原文**，执行版是注入后的 ⇒ 两份**不相等**且缺一不可。
2. 🔴 **六档状态互斥**：`ok` / `empty` / `failed` / `denied` / `truncated` 各有触发条件。
3. 🔴 **被列级权限藏起来的列**在闸 2 回报「不存在」；只有出口裁列才用 `acl_column`，且**不回列名**。
4. 🔴 **RLS 拦下 ⇒ 不执行**（执行器零调用），⛔ 不是执行完再过滤。
"""

from __future__ import annotations

import pytest

from octoever.db.executor import ExecuteResult
from octoever.entity_graph.gates import GateContext, SchemaSnapshot, run_step
from octoever.entity_graph.step import parse_step
from octoever.validator.sql_validator import SQLValidator


class FakeExecutor:
    def __init__(self, *, columns=None, rows=None, success=True, error=None,
                 truncated=False, cost=None, valid=True, valid_err=None):
        self.result = ExecuteResult(
            success=success, sql="", columns=list(columns or []),
            rows=[tuple(r) for r in (rows or [])], row_count=len(rows or []),
            error=error, truncated=truncated, cost_guard=dict(cost or {}),
        )
        self.valid = valid
        self.valid_err = valid_err
        self.calls: list[dict] = []
        self.validate_calls: list[str] = []

    def validate(self, sql, allow_dml=False):
        self.validate_calls.append(sql)
        return self.valid, self.valid_err

    def execute(self, sql, allow_dml=False, max_rows=None, tenant_id=None, guard_sql=None):
        self.calls.append({"sql": sql, "max_rows": max_rows,
                           "tenant_id": tenant_id, "guard_sql": guard_sql})
        return self.result


class FakeRls:
    def __init__(self, *, blocked=None, applied=False, sql="", code="", bypassed=False):
        self.blocked = blocked
        self.applied = applied
        self.sql = sql
        self.code = code
        self.bypassed = bypassed
        self.rule_ids = ["r1"] if applied else []
        self.rule_details = []


def _schema(**over) -> SchemaSnapshot:
    snap = SchemaSnapshot(
        table_names={"case_call_record"},
        columns={"case_call_record": {"caller_phone", "callee_phone", "cnt", "dur"}},
    )
    for k, v in over.items():
        setattr(snap, k, v)
    return snap


def _ctx(executor, *, schema=None) -> GateContext:
    return GateContext(
        tenant_id="test-entity-graph", username="tester", role="",
        dialect="mysql", schema=schema or _schema(), validator=SQLValidator(dialect="mysql"),
        executor=executor, audit_enabled=False, breaker_enabled=False,
    )


def _step(**over):
    raw = {
        "purpose": "找通话对象",
        "sql": ("SELECT callee_phone AS peer, COUNT(*) AS cnt FROM case_call_record "
                "WHERE caller_phone = :seed GROUP BY callee_phone"),
        "params": {"seed": "13600010001"},
        "produces": {
            "nodes": [{"type": "phone", "id_col": "peer"}],
            "edges": [{
                "kind": "calls",
                "source": {"ref": "node", "id": "phone:13600010001"},
                "target": {"type": "phone", "id_col": "peer"},
                "attrs": ["cnt"],
            }],
        },
        "advances_depth": 1,
    }
    raw.update(over)
    return parse_step(raw, known_node_ids={"phone:13600010001"})


@pytest.fixture
def no_rls(monkeypatch):
    """默认 RLS 不启用（真实 `apply_rls` 要读空间策略，那是别的用例的事）。"""
    def _apply(**kw):
        return FakeRls(sql=kw["sql"])
    monkeypatch.setattr("octoever.utils.rls_policy.apply_rls", _apply)
    return monkeypatch


def _mock_rls(monkeypatch, **kw):
    def _apply(**kw2):
        sql = kw2["sql"]
        if kw.get("applied"):
            sql = sql + " AND tenant = 't1'"
        r = FakeRls(**{**kw, "sql": kw.get("sql") or sql})
        return r
    monkeypatch.setattr("octoever.utils.rls_policy.apply_rls", _apply)


# ---------------------------------------------------------------- 正常与四态


def test_正常一步_两份sql都记且guard是注入前(no_rls):
    ex = FakeExecutor(columns=["peer", "cnt"], rows=[["13900000001", 3]])
    out = run_step(_step(), _ctx(ex), step_id=1)
    assert out.state == "ok"
    assert out.row_count == 1
    assert out.rows == [{"peer": "13900000001", "cnt": 3}]
    call = ex.calls[0]
    assert ":seed" not in call["guard_sql"]
    assert call["guard_sql"] == out.sql_bound
    assert call["max_rows"] == 500


def test_rls注入后_执行版与guard版不同(monkeypatch):
    _mock_rls(monkeypatch, applied=True)
    ex = FakeExecutor(columns=["peer", "cnt"], rows=[["13900000001", 3]])
    out = run_step(_step(), _ctx(ex), step_id=1)
    call = ex.calls[0]
    assert call["sql"] != call["guard_sql"]
    assert "tenant" in call["sql"]
    assert "tenant" not in call["guard_sql"]
    assert out.rls["applied"] == 1


def test_rls拦下时不执行(monkeypatch):
    _mock_rls(monkeypatch, blocked="辖区外", code="RLS_COVERAGE")
    ex = FakeExecutor(columns=["peer"], rows=[["x"]])
    out = run_step(_step(), _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.gate == "rls"
    assert out.code == "RLS_COVERAGE"
    assert ex.calls == []


def test_空结果不是失败(no_rls):
    ex = FakeExecutor(columns=["peer", "cnt"], rows=[])
    out = run_step(_step(), _ctx(ex), step_id=1)
    assert out.state == "empty"
    assert out.code is None


def test_截断是独立态(no_rls):
    ex = FakeExecutor(columns=["peer", "cnt"], rows=[["139", 1]], truncated=True)
    out = run_step(_step(), _ctx(ex), step_id=1)
    assert out.state == "truncated"
    assert out.truncated is True


def test_执行报错是失败(no_rls):
    ex = FakeExecutor(success=False, error="Unknown column 'peer'")
    out = run_step(_step(), _ctx(ex), step_id=1)
    assert out.state == "failed"
    assert out.gate == "execute"
    assert "peer" in out.message


# ---------------------------------------------------------------- 安全闸


def test_成本闸拒绝不是执行失败(no_rls):
    ex = FakeExecutor(success=False,
                      cost={"code": "COST_BLOCKED", "table": "case_call_record",
                            "estimated_rows": 10**7, "threshold": 10**6})
    out = run_step(_step(), _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.gate == "cost"
    assert out.code == "COST_BLOCKED"


def test_多语句被拒(no_rls):
    ex = FakeExecutor(columns=["peer", "cnt"], rows=[])
    step = _step(sql="SELECT 1; SELECT 2", params={}, produces={})
    out = run_step(step, _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.code == "not_select"
    assert ex.calls == []


def test_非只读被拒(no_rls):
    ex = FakeExecutor(valid=False, valid_err="不允许的 SQL 语句类型: Delete")
    step = _step(sql="DELETE FROM case_call_record", params={}, produces={})
    out = run_step(step, _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert "只读" in out.message or "Delete" in out.message


def test_表不在白名单被拒(no_rls):
    ex = FakeExecutor(columns=["peer"], rows=[])
    step = _step(sql="SELECT phone AS peer FROM case_account", params={}, produces={})
    out = run_step(step, _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.code == "unknown_table"
    assert "case_account" in out.message


def test_列不在白名单被拒(no_rls):
    ex = FakeExecutor(columns=["peer"], rows=[])
    step = _step(sql="SELECT nope AS peer FROM case_call_record", params={}, produces={})
    out = run_step(step, _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.code == "unknown_column"


def test_参数不一致被拒(no_rls):
    ex = FakeExecutor(columns=["peer"], rows=[])
    step = _step(params={})
    out = run_step(step, _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.gate == "bind"
    assert ex.validate_calls == []


def test_schema降级时不判表列(no_rls):
    ex = FakeExecutor(columns=["peer"], rows=[["139"]])
    schema = SchemaSnapshot(degraded={"reason": "schema_unavailable", "tables": []})
    step = _step(sql="SELECT phone AS peer FROM 某个不存在的表", params={}, produces={})
    out = run_step(step, _ctx(ex, schema=schema), step_id=1)
    assert out.state == "ok"
    assert out.degraded == {"reason": "schema_unavailable", "tables": []}


# ---------------------------------------------------------------- 出口裁列


def test_出口裁掉隐藏列_且不回列名(no_rls):
    no_rls.setattr("octoever.utils.column_acl.hidden_columns_any_table",
                   lambda *a, **kw: {"id_card"})
    ex = FakeExecutor(columns=["peer", "cnt", "id_card"],
                      rows=[["139", 3, "1101011990"]])
    out = run_step(_step(), _ctx(ex), step_id=1)
    assert out.state == "ok"
    assert out.columns == ["peer", "cnt"]
    assert out.rows == [{"peer": "139", "cnt": 3}]
    assert out.trimmed_columns == ["id_card"]
    assert "id_card" not in out.to_dict()
    assert out.to_dict()["trimmed_count"] == 1


def test_映射列被藏_拒绝且不回列名(no_rls):
    no_rls.setattr("octoever.utils.column_acl.hidden_columns_any_table",
                   lambda *a, **kw: {"id_card"})
    ex = FakeExecutor(columns=["id_card", "caller_phone"],
                      rows=[["1101011990", "139"]])
    step = _step(
        sql="SELECT * FROM case_call_record", params={},
        produces={"nodes": [{"type": "phone", "id_col": "id_card"}]})
    out = run_step(step, _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.code == "acl_column"
    assert "id_card" not in out.message


def test_映射列不存在_报出列名(no_rls):
    ex = FakeExecutor(columns=["peer", "cnt"], rows=[["139", 1]])
    raw = _step().raw
    raw["produces"]["nodes"] = [{"type": "phone", "id_col": "peer2"}]
    raw["produces"]["edges"][0]["target"] = {"type": "phone", "id_col": "peer2"}
    step = parse_step(raw, known_node_ids={"phone:13600010001"})
    out = run_step(step, _ctx(ex), step_id=1)
    assert out.state == "denied"
    assert out.code == "missing_output_col"
    assert "peer2" in out.message


# ---------------------------------------------------------------- 熔断


def test_熔断打开时不执行(no_rls, monkeypatch):
    monkeypatch.setattr("octoever.api.nl2sql_breaker.allow", lambda *a, **kw: False)
    ex = FakeExecutor(columns=["peer", "cnt"], rows=[["139", 1]])
    ctx = _ctx(ex)
    ctx.breaker_enabled = True
    out = run_step(_step(), ctx, step_id=1)
    assert out.state == "denied"
    assert out.code == "breaker_open"
    assert ex.calls == []
