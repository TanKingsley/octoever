"""实体归一（E7）：判等 / 否决闸 / 三态 / 不越权 / 不下发原值。

判据集中在六处**会静默错**的地方：
1. **空 vs 空**被判成相等 ⇒ 演示库里半张图连成一个人；
2. **证件号冲突**不否决 ⇒ 一家人共用号码被报成"同一人"；
3. **不适用**（受害人表没有出生日期）被当成"不相等" ⇒ 看起来像反证；
4. 闸门拒了却报成「0 个候选」⇒ 把「没判」读成「干净」；
5. 分批超限 / 非数字节点 id 被**静默**丢掉 ⇒ 大图永远归一不全；
6. 候选里回传证件号/号码原文 ⇒ 多一处泄露面。
"""

from __future__ import annotations

import types

import pytest

from octoever.entity_graph import domain_pack as DP
from octoever.entity_graph import resolve as R
from octoever.entity_graph import session as S
from octoever.entity_graph.runner import RunnerContext, _done

RULES = DP.DEFAULT_PACK.merge_rules
ID, PHONE, NB = RULES[0], RULES[1], RULES[2]


def _row(**over):
    base = {"id_card": "", "phone": "", "name": "", "birth": None}
    base.update(over)
    return base


def _outcome(state="ok", rows=None, message="", code=None):
    return types.SimpleNamespace(state=state, rows=list(rows or []),
                                 message=message, code=code)


class _Ctx:
    dialect = "mysql"

    def __init__(self, executor=True):
        self.executor = object() if executor else None


@pytest.fixture
def fake_run_step(monkeypatch):
    calls = []

    def _install(outcomes):
        seq = list(outcomes)

        def _run(step, ctx, *, step_id):
            calls.append({"sql": step.sql, "purpose": step.purpose,
                          "step_id": step_id})
            return seq.pop(0)

        monkeypatch.setattr("octoever.entity_graph.gates.run_step", _run)
        return calls

    return _install


# ---------------------------------------------------------------- 归一与判等


def test_证件号归一去空格并大写():
    assert R.same_field("id_card", "3301 02\n001", "330102001")
    assert R.same_field("id_card", "330102001x", "330102001X")


def test_号码归一_re68_前缀与多值交集():
    a, b = "13800000001, 13900000002", "+8613900000002"
    assert R.same_field("phone", a, b)
    assert R.same_field("phone", "008613900000002", b)
    assert not R.same_field("phone", a, "13900000003")


def test_空值永不相等():
    for field in ("id_card", "phone", "name", "birth"):
        assert not R.same_field(field, "", "")
        assert not R.same_field(field, None, "")
        assert not R.same_field(field, "  ", "")


def test_出生日期补零与时间截断():
    assert R.same_field("birth", "1990-1-1", "1990-01-01 00:00:00")


def test_健康输入三条规则都能命中():
    a = _row(id_card="330102199001010011", phone="13800000001",
             name="张三", birth="1990-1-1")
    b = _row(id_card="330102199001010011", phone="+8613800000001",
             name="张三", birth="1990-01-01")
    assert [R.match(r, a, b) for r in RULES] == ["match", "match", "match"]


def test_三条规则同时命中只报一个候选_强规则优先():
    a = _row(id_card="330102199001010011", phone="13800000001",
             name="张三", birth="1990-01-01")
    b = dict(a)
    out = R.match_rows(RULES, {"suspect": {"suspect:1": a, "suspect:2": b}},
                       fields_by_type={"suspect": {"name", "id_card", "phone", "birth"}})
    assert len(out["candidates"]) == 1
    assert out["candidates"][0]["rule"] == "id_card"


def test_演示真值可复现():
    """`scripts/demo_case_merge_truth.json` 里的期望必须能被当前比对逻辑跑出来。"""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scripts" / "demo_case_merge_truth.json"
    truth = json.loads(path.read_text(encoding="utf-8"))
    rows = {"suspect": {}}
    for p in truth["people"]:
        rows["suspect"][f"suspect:{p['suspect_id']}"] = {
            "name": p["name"], "id_card": p["id_card"],
            "phone": p["phone"], "birth": p["birth"]}
    out = R.match_rows(RULES, rows, fields_by_type={
        "suspect": {"name", "id_card", "phone", "birth"}})
    assert [{"node_ids": c["node_ids"], "rule": c["rule"]}
            for c in out["candidates"]] == truth["expected"]["candidates"]
    assert {g["key"]: g["count"] for g in out["guards"]} == truth["expected"]["guards"]


def test_证件号冲突否决号码与姓名生日():
    a = _row(id_card="330102199001010011", phone="13800000001",
             name="张三", birth="1990-01-01")
    b = _row(id_card="110102199001010011", phone="13800000001",
             name="张三", birth="1990-01-01")
    assert R.match(ID, a, b) == "no"
    assert R.match(PHONE, a, b) == "conflict"
    assert R.match(NB, a, b) == "conflict"


def test_字段不全是不适用而不是不相等():
    a = _row(id_card="330102199001010011", name="张三", birth="1990-01-01")
    b = dict(a)
    assert R.match(NB, a, b, fields=("name", "id_card", "phone")) == "na"


# ---------------------------------------------------------------- 取数与三态


def _nodes(*ids):
    return [{"id": f"suspect:{i}", "type": "suspect"} for i in ids]


def test_没有执行器_如实说没判(fake_run_step):
    fake_run_step([])
    out = R.evaluate(RULES, DP.DEFAULT_PACK.merge_sources, _nodes(1),
                     gate_ctx=_Ctx(executor=None))
    assert out["evaluated"] is False and out["candidates"] == []
    assert "执行器" in out["skipped"][0]["reason"]


def test_闸门拒了_不报成零候选(fake_run_step):
    fake_run_step([_outcome("blocked", message="列被列权限拦下", code="acl")])
    out = R.evaluate(RULES, DP.DEFAULT_PACK.merge_sources, _nodes(1, 2),
                     gate_ctx=_Ctx())
    assert out["evaluated"] is False
    assert out["candidates"] == []
    assert out["skipped"][0]["code"] == "acl"


def test_同证件号出一个候选_且不回传原值(fake_run_step):
    calls = fake_run_step([_outcome(rows=[
        {"node_id": 1, "id_card": "330102199001010011", "phone": "138",
         "name": "张三", "birth": "1990-01-01"},
        {"node_id": 2, "id_card": "330102199001010011", "phone": "139",
         "name": "李四", "birth": "1991-01-02"},
    ])])
    out = R.evaluate(RULES, DP.DEFAULT_PACK.merge_sources, _nodes(1, 2),
                     gate_ctx=_Ctx())
    assert out["evaluated"] is True
    assert len(out["candidates"]) == 1
    cand = dict(out["candidates"][0])
    assert cand["node_ids"] == ["suspect:1", "suspect:2"]
    assert cand["rule"] == "id_card"
    blob = repr(out)
    for secret in ("330102199001010011", "138", "李四"):
        assert secret not in blob
    assert calls[0]["step_id"] < -1          # ⛔ 不与标签的 -1-index 撞号
    assert "IN (1, 2)" in calls[0]["sql"]   # 只按节点主键取数，⛔ 不拿证件号当查询键


def test_号码命中被证件号否决_记进_guards(fake_run_step):
    fake_run_step([_outcome(rows=[
        {"node_id": 1, "id_card": "330102199001010011", "phone": "138",
         "name": "张三", "birth": "1990-01-01"},
        {"node_id": 2, "id_card": "110102199001010011", "phone": "138",
         "name": "张三", "birth": "1990-01-01"},
    ])])
    out = R.evaluate((PHONE,), DP.DEFAULT_PACK.merge_sources, _nodes(1, 2),
                     gate_ctx=_Ctx())
    assert out["candidates"] == []
    assert out["guards"][0]["key"] == "phone" and out["guards"][0]["count"] == 1


def test_非数字节点_id_跳过并上报(fake_run_step):
    calls = fake_run_step([])
    out = R.evaluate(RULES, DP.DEFAULT_PACK.merge_sources,
                     [{"id": "suspect:abc", "type": "suspect"}], gate_ctx=_Ctx())
    assert calls == []                       # 没有可查的 id 就不该发 SQL
    assert out["evaluated"] is False
    assert any("主键" in s["reason"] for s in out["skipped"])


def test_候选超上限_如实计数(fake_run_step, monkeypatch):
    monkeypatch.setattr(R, "MAX_CANDIDATES", 1)
    fake_run_step([_outcome(rows=[
        {"node_id": i, "id_card": "330102199001010011", "phone": "",
         "name": "", "birth": None} for i in (1, 2, 3)
    ])])
    out = R.evaluate((ID,), DP.DEFAULT_PACK.merge_sources, _nodes(1, 2, 3),
                     gate_ctx=_Ctx())
    assert len(out["candidates"]) == 1 and out["truncated"] == 2
    assert any("未报" in s["reason"] for s in out["skipped"])


def test_没有规则或没有数据源_各自说清楚():
    out = R.evaluate((), DP.DEFAULT_PACK.merge_sources, _nodes(1), gate_ctx=_Ctx())
    assert "归一规则" in out["skipped"][0]["reason"]
    out = R.evaluate(RULES, (), _nodes(1), gate_ctx=_Ctx())
    assert "数据源" in out["skipped"][0]["reason"]


# ---------------------------------------------------------------- 接线与配置


def test_默认包声明了三条规则与两个数据源():
    assert [r.key for r in RULES] == ["id_card", "phone", "name_birth"]
    assert {s.node_type for s in DP.DEFAULT_PACK.merge_sources} == {"suspect", "victim"}
    for s in DP.DEFAULT_PACK.merge_sources:
        assert "{ids}" in s.sql and "node_id" in s.sql


def test_finance_包没有归一规则_不借用公安口径():
    from octoever.entity_graph.finance_pack import FINANCE_PACK

    assert FINANCE_PACK.merge_rules == ()
    assert FINANCE_PACK.merge_sources == ()


def test_配置只决定开哪些_不改变优先级(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_merge_rules", "name_birth,id_card")
    assert [r.key for r in S.merge_rules_for(DP.DEFAULT_PACK)] == ["id_card", "name_birth"]


def test_空串才是关_缺键是开(monkeypatch):
    from octoever.config import settings

    monkeypatch.setattr(settings, "entity_graph_merge_rules", "")
    assert S.merge_keys() == () and S.merge_rules_for(DP.DEFAULT_PACK) == ()

    monkeypatch.setattr(settings, "entity_graph_merge_rules", None)
    assert set(S.merge_keys()) == {"id_card", "phone", "name_birth"}


def test_done_默认带_merges_三态块():
    ctx = RunnerContext(tenant_id="t", username="u", role="user",
                        datasource_id="d", db_name="db")
    ev = _done(reason="answer", message="", graph=__import__(
        "octoever.entity_graph.graph", fromlist=["ResultGraph"]).ResultGraph(),
        steps=[], step_id=0, elapsed=1, summary="", ctx=ctx)
    block = ev["data"]["merges"]
    assert block["evaluated"] is False and block["candidates"] == []
