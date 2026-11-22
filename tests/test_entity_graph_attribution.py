"""研判失败归因（E4）与提示词版本灰度。

判据集中在三处**会静默错**的地方：
1. 成功步（含 0 行）被归因 ⇒ 分布凭空变大；
2. schema 降级时仍判「表/列映射错」⇒ 指向修表名，而真实原因可能是表结构没读到；
3. 政策拦截（RLS / 成本 / 熔断 / 执行器未配）被算成模型写错 ⇒ 修提示词修不掉。

外加：`system_prompt()` 默认必须与 v1 **逐字节一致**，未知版本回落 v1，且
`_done` 如实报出**生效**的版本（⛔ 配置写 v9、报 v9）。
"""

from __future__ import annotations

import pytest

from octoever.entity_graph import attribution as A
from octoever.entity_graph import prompt as P
from octoever.entity_graph.gates import SchemaSnapshot
from octoever.entity_graph.graph import ResultGraph
from octoever.entity_graph.runner import RunnerContext, _done


def _step(state="failed", gate="", code="", message="", step_id=1, **over) -> dict:
    row = {"step_id": step_id, "state": state, "gate": gate, "code": code,
           "message": message}
    row.update(over)
    return row


@pytest.mark.parametrize("gate,code,expected", [
    ("schema", "unknown_table", A.CAUSE_SCHEMA),
    ("schema", "bad_aggregate", A.CAUSE_SCHEMA),
    ("bind", "", A.CAUSE_EXEC),
    ("readonly", "not_select", A.CAUSE_EXEC),
    ("executor", "exec_error", A.CAUSE_EXEC),
    ("depth", "depth_exhausted", A.CAUSE_BUDGET),
    ("budget", "too_many", A.CAUSE_BUDGET),
    # `StepError` 的 code 细分：produces 写错 vs 模型偏航必须分开
    ("shape", "bad_produces", A.CAUSE_SHAPE),
    ("shape", "bad_endpoint", A.CAUSE_SHAPE),
    ("shape", "bad_kind", A.CAUSE_SHAPE),
    ("shape", "bad_attrs", A.CAUSE_SHAPE),
    ("shape", "unknown_node", A.CAUSE_SHAPE),
    ("shape", "bad_sql", A.CAUSE_EXEC),
    ("shape", "bad_params", A.CAUSE_EXEC),
    ("shape", "bad_shape", A.CAUSE_DRIFT),
    ("shape", "bad_json", A.CAUSE_DRIFT),
    ("shape", "bad_finish", A.CAUSE_DRIFT),
    ("output", "missing_output_col", A.CAUSE_SHAPE),
    # 🔴 政策/权限/平台限制：都不是"模型写错了 SQL"
    ("output", "acl_column", A.CAUSE_UNKNOWN),
    ("rls", "rls_error", A.CAUSE_UNKNOWN),
    ("cost", "too_expensive", A.CAUSE_UNKNOWN),
    ("breaker", "breaker_open", A.CAUSE_UNKNOWN),
    ("executor", "no_executor", A.CAUSE_UNKNOWN),
])
def test_闸门与错误码映射到单一档(gate, code, expected):
    assert A.classify_step(_step(gate=gate, code=code))[0] == expected


@pytest.mark.parametrize("state", ["ok", "empty", "truncated", "queued", "running"])
def test_成功与空结果不归因(state):
    """🔴 空结果是「查了没有」，不是失败 —— 归任何档都会让分布凭空变大。"""
    assert A.classify_step(_step(state=state, gate="", code="")) == ("", "")


def test_schema降级时表列判定落unknown():
    """降级期「表不存在」不可核实（O-6 同一条纪律）⇒ 不能指向"去修表名"。"""
    cause, detail = A.classify_step(
        _step(gate="schema", code="unknown_table", message="表 x 不存在"),
        schema_degraded=True)
    assert cause == A.CAUSE_UNKNOWN
    assert "降级" in detail


def test_非降级时表列判定仍是schema_mapping():
    assert A.classify_step(_step(gate="schema", code="unknown_table"))[0] == A.CAUSE_SCHEMA


def test_归不出来时给兜底文案():
    cause, detail = A.classify_step(_step(gate="whatever", code="?"))
    assert cause == A.CAUSE_UNKNOWN
    assert detail  # ⛔ 空 detail 会让人无从查起


def test_attach不改入参且每步都有键():
    steps = [_step(state="ok"), _step(state="failed", gate="schema", code="unknown_table")]
    original = [dict(s) for s in steps]
    out = A.attach(steps)
    assert steps == original  # 入参逐字节未变
    assert [s["cause"] for s in out] == ["", A.CAUSE_SCHEMA]
    assert all("cause_detail" in s for s in out)


def test_summarize计数与并列取舍可复现():
    steps = [
        _step(step_id=1, gate="schema", code="unknown_table"),
        _step(step_id=2, gate="schema", code="unknown_column"),
        _step(step_id=3, gate="bind"),            # exec_error，与 shape 并列 1:1
        _step(step_id=4, state="ok"),
        _step(step_id=5, state="empty"),
    ]
    out = A.summarize(steps)
    assert out["total"] == 3
    assert out["counts"] == {A.CAUSE_SCHEMA: 2, A.CAUSE_EXEC: 1}
    assert out["primary"] == A.CAUSE_SCHEMA
    # 并列（exec 与 shape 各 1）按 CAUSES 顺序 ⇒ 结果确定，不随 dict 写法漂
    tie = A.summarize([_step(gate="bind"), _step(gate="shape", code="bad_produces")])
    assert tie["counts"] == {A.CAUSE_EXEC: 1, A.CAUSE_SHAPE: 1}
    assert tie["primary"] == A.CAUSE_EXEC
    # counts 的键按固定顺序输出
    assert list(out["counts"]) == [c for c in A.CAUSES if c in out["counts"]]


def test_summarize逐条item能定位到步():
    out = A.summarize([_step(step_id=7, gate="readonly", code="not_select",
                             message="只读")])
    assert out["items"] == [{"step_id": 7, "cause": A.CAUSE_EXEC, "detail": "只读"}]


@pytest.mark.parametrize("reason", ["depth", "steps", "time", "nodes"])
def test_没有失败步时预算终止算budget(reason):
    out = A.summarize([_step(state="ok"), _step(state="empty")], reason=reason)
    assert out["primary"] == A.CAUSE_BUDGET
    assert out["total"] == 1
    assert out["items"][0]["step_id"] is None  # run 级，不对应某一步


def test_模型失败算unknown而不是drift():
    assert A.summarize([], reason="model_error")["primary"] == A.CAUSE_UNKNOWN


def test_正常完成不归因():
    out = A.summarize([_step(state="ok")], reason="complete")
    assert out == {"primary": "", "counts": {}, "total": 0, "items": []}


def test_降级态整轮归因跟着落unknown():
    out = A.summarize([_step(gate="schema", code="unknown_table")],
                      schema_degraded=True)
    assert out["primary"] == A.CAUSE_UNKNOWN


# ---------------------------------------------------------------- 提示词版本


def _prompt(version=None) -> str:
    kw = dict(schema=SchemaSnapshot(), seeds=[], depth=2, steps=8)
    if version is not None:
        kw["version"] = version
    return P.system_prompt(**kw)


def test_默认版本与v1逐字节一致():
    assert _prompt() == P._system_prompt_v1(
        schema=SchemaSnapshot(), seeds=[], depth=2, steps=8)
    assert P.PROMPT_VERSION == "v1"


@pytest.mark.parametrize("value", ["", None, "v9", "V1 ", " v1", 3])
def test_未知版本回落v1(value):
    """🔴 配置写错不该让研判跑不起来；但回报的必须是**生效**版本。"""
    assert P.resolve_version(value) == "v1"
    assert _prompt(P.resolve_version(value)) == _prompt()


def test_注册表只有v1时版本列表如实():
    assert P.VERSIONS == ("v1",)


def test_done带出版本与失败分桶():
    ctx = RunnerContext(question="q", seeds=[], prompt_version="v9")
    steps = [_step(gate="schema", code="unknown_table", message="表 x 不存在")]
    ev = _done(reason="model_error", message="模型挂了", graph=ResultGraph(),
               steps=steps, step_id=1, elapsed=5, summary="", ctx=ctx)
    data = ev["data"]
    assert data["prompt_version"] == "v1"          # 回落后的真实版本
    assert data["failure_buckets"]["primary"] == A.CAUSE_SCHEMA
    assert data["steps"][0]["cause"] == A.CAUSE_SCHEMA
    assert data["steps"][0]["cause_detail"] == "表 x 不存在"


def test_done在降级态报unknown():
    ctx = RunnerContext(question="q", seeds=[],
                        schema=SchemaSnapshot(degraded={"reason": "连接失败"}))
    ev = _done(reason="complete", message="", graph=ResultGraph(),
               steps=[_step(gate="schema", code="unknown_table")],
               step_id=1, elapsed=5, summary="", ctx=ctx)
    assert ev["data"]["failure_buckets"]["primary"] == A.CAUSE_UNKNOWN
