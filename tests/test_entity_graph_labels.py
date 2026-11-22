"""节点标签（E5）：规则渲染 / 阈值判定 / 三态 / 不越权。

判据集中在四处**会静默错**的地方：
1. 规则 SQL 拼 IN 列表时转义出错 ⇒ 注入或查错（渲染走 sqlglot，⛔ 字符串替换）；
2. 阈值边界（`>=` 不是 `>`）判错 ⇒ 演示中差一个数就不命中；
3. 闸门拒了却报成「0 命中」⇒ 把「没判」读成「干净」；
4. 图里节点超过一批上限被静默截断 ⇒ 大图里后半截永远不带标签。
"""

from __future__ import annotations

import types

import pytest

from octoever.entity_graph import labels as L
from octoever.entity_graph import domain_pack as DP
from octoever.entity_graph.graph import ResultGraph
from octoever.entity_graph.runner import RunnerContext, _done


def _rule(**over):
    base = dict(key="k", label="标签", node_type="account", threshold=3,
                unit="笔", sql="SELECT receive_account AS node_value, COUNT(*) "
                              "AS metric_value FROM t WHERE receive_account IN "
                              "({nodes}) GROUP BY receive_account", note="口径")
    base.update(over)
    return L.LabelRule(**base)


def _outcome(state="ok", rows=None, message="", code=None):
    return types.SimpleNamespace(state=state, rows=list(rows or []),
                                 message=message, code=code)


class _Ctx:
    """假的 GateContext：只要 executor 非空就认为「有执行器」。"""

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


# ---------------------------------------------------------------- 值 / 渲染


def test_node_value_按首个冒号切():
    assert L.node_value("account:6220") == "6220"
    assert L.node_value("6220") == "6220"


def test_render_sql_转义单引号():
    sql = L.render_sql(_rule(), ["a'b"], dialect="mysql")
    assert "'a''b'" in sql                 # sqlglot 双写单引号
    assert "HOUR" not in sql or "metric_value" in sql


def test_render_sql_夜间口径按方言():
    r = _rule(sql="SELECT 1 FROM t WHERE ({night})")
    assert "HOUR(" in L.render_sql(r, ["x"], dialect="mysql")
    assert "EXTRACT(HOUR" in L.render_sql(r, ["x"], dialect="postgres")
    assert "strftime" in L.render_sql(r, ["x"], dialect="sqlite")
    # 未知方言 ⇒ 回落 MySQL 写法（⛔ 抛异常，否则一条标签会拖垮整张图）
    assert "HOUR(" in L.render_sql(r, ["x"], dialect="oracle")


def test_render_sql_无占位时也原样():
    r = _rule(sql="SELECT 1")
    assert L.render_sql(r, ["a"]) == "SELECT 1"


# ---------------------------------------------------------------- 三态


def test_没规则即未判():
    out = L.evaluate((), [{"id": "account:1", "type": "account"}], gate_ctx=_Ctx())
    assert out["evaluated"] is False
    assert out["hits"] == []
    assert out["skipped"][0]["reason"]


def test_没执行器即未判():
    out = L.evaluate((_rule(),), [{"id": "account:1", "type": "account"}],
                     gate_ctx=_Ctx(executor=False))
    assert out["evaluated"] is False
    assert "执行器" in out["skipped"][0]["reason"]


def test_not_evaluated_形状与命中为空一致但语义相反():
    out = L.not_evaluated("标签未启用")
    assert out["evaluated"] is False and out["hits"] == []
    assert out["skipped"][0]["reason"] == "标签未启用"


def test_闸门拒了记skipped而不是零命中(fake_run_step):
    fake_run_step([_outcome(state="denied", message="表不在可查范围",
                            code="unknown_table")])
    out = L.evaluate((_rule(),), [{"id": "account:1", "type": "account"}],
                     gate_ctx=_Ctx())
    assert out["evaluated"] is False
    assert out["skipped"][0]["code"] == "unknown_table"
    assert "表不在可查范围" in out["skipped"][0]["reason"]


def test_一条拒不影响另一条(fake_run_step):
    fake_run_step([_outcome(rows=[{"node_value": "1", "metric_value": 9}]),
                   _outcome(state="denied", code="cost_blocked", message="太贵")])
    rules = (_rule(key="a", node_type="account"), _rule(key="b", node_type="account"))
    out = L.evaluate(rules, [{"id": "account:1", "type": "account"}], gate_ctx=_Ctx())
    assert out["evaluated"] is True
    assert [h["key"] for h in out["hits"]] == ["a"]
    assert out["skipped"][0]["key"] == "b"


# ---------------------------------------------------------------- 阈值 / 分批


def test_阈值是大于等于(fake_run_step):
    fake_run_step([_outcome(rows=[
        {"node_value": "eq", "metric_value": 3},
        {"node_value": "lo", "metric_value": 2.9},
    ])])
    out = L.evaluate((_rule(threshold=3),),
                     [{"id": "account:eq", "type": "account"},
                      {"id": "account:lo", "type": "account"}], gate_ctx=_Ctx())
    assert [h["node_id"] for h in out["hits"]] == ["account:eq"]


def test_非数值不参与判定(fake_run_step):
    fake_run_step([_outcome(rows=[{"node_value": "x", "metric_value": None},
                                  {"node_value": "y", "metric_value": "abc"}])])
    out = L.evaluate((_rule(),), [{"id": "account:x", "type": "account"}],
                     gate_ctx=_Ctx())
    assert out["hits"] == [] and out["evaluated"] is True


def test_按批切分且批内不超上限(fake_run_step):
    calls = fake_run_step([_outcome(), _outcome()])
    nodes = [{"id": f"account:{i}", "type": "account"} for i in range(L.CHUNK + 1)]
    L.evaluate((_rule(),), nodes, gate_ctx=_Ctx())
    assert len(calls) == 2
    assert calls[0]["sql"].count("', '") <= L.CHUNK


def test_超上限如实上报不静默截断(fake_run_step):
    fake_run_step([_outcome() for _ in range(L.MAX_CHUNKS)])
    n = L.CHUNK * L.MAX_CHUNKS + 1
    nodes = [{"id": f"account:{i}", "type": "account"} for i in range(n)]
    out = L.evaluate((_rule(),), nodes, gate_ctx=_Ctx())
    assert "只判了前" in out["skipped"][-1]["reason"]


def test_没有该类型节点就不发查询(fake_run_step):
    calls = fake_run_step([])
    L.evaluate((_rule(node_type="phone"),),
               [{"id": "account:1", "type": "account"}], gate_ctx=_Ctx())
    assert calls == []


def test_命中带阈值单位口径且不带SQL(fake_run_step):
    fake_run_step([_outcome(rows=[{"node_value": "1", "metric_value": 7}])])
    out = L.evaluate((_rule(key="night", label="夜间活跃", unit="笔", note="22-05"),
                      ), [{"id": "account:1", "type": "account"}], gate_ctx=_Ctx())
    hit = out["hits"][0]
    assert hit["value"] == 7 and hit["threshold"] == 3 and hit["unit"] == "笔"
    assert hit["label"] == "夜间活跃" and hit["rule"] == "22-05"
    assert "sql" not in hit
    # 定义块同样不下发 SQL（规则属于平台）
    assert all("sql" not in d for d in out["defs"])


# ---------------------------------------------------------------- 领域包


def test_默认包带四条出厂规则():
    keys = {r.key: r for r in DP.DEFAULT_PACK.label_rules}
    assert set(keys) == {"high_freq_call", "big_inflow", "night_active",
                         "fund_aggregation"}
    assert keys["high_freq_call"].node_type == "phone"
    assert keys["big_inflow"].threshold == 300000
    assert keys["fund_aggregation"].threshold == 3
    # 规则只查图里出现的节点（⛔ 全表扫描）
    assert all("{nodes}" in r.sql for r in DP.DEFAULT_PACK.label_rules)


def test_金融包有自己的四条规则且阈值不抄公安():
    from octoever.entity_graph.finance_pack import FINANCE_PACK

    pack = DP.DOMAIN_PACKS.get(FINANCE_PACK.pack_id)
    assert pack is not None, "金融包必须在 import 时登记"
    keys = {r.key: r for r in pack.label_rules}
    assert set(keys) == {"big_transfer", "night_heavy", "fund_aggregation",
                         "high_freq_out"}
    # 🔴 阈值按 demo_finance 的实测基线定：抄公安的 50 次 / 30 万 / 3 个会全中或全不中。
    assert keys["big_transfer"].threshold == 500000
    assert keys["night_heavy"].threshold == 20
    assert keys["fund_aggregation"].threshold == 16
    assert keys["high_freq_out"].threshold == 30
    assert all("{nodes}" in r.sql for r in pack.label_rules)
    # 金融流水的时间列是 `txn_at`（公安是 `transfer_time`）—— 写死一个列名会让
    # 另一领域的规则每次都被闸门拒，而且不报错。
    assert keys["night_heavy"].time_col == "txn_at"


def test_夜间口径按规则自己的时间列渲染():
    from octoever.entity_graph.finance_pack import FINANCE_PACK

    night = next(r for r in FINANCE_PACK.label_rules if r.key == "night_heavy")
    sql = L.render_sql(night, ["1"], dialect="mysql")
    assert "HOUR(txn_at)" in sql and "transfer_time" not in sql
    # 公安包那条不受影响（默认列名）
    police = next(r for r in DP.DEFAULT_PACK.label_rules if r.key == "night_active")
    assert "HOUR(transfer_time)" in L.render_sql(police, ["1"], dialect="mysql")


# ---------------------------------------------------------------- done 接线


def test_done给节点加标签键且不动label():
    g = ResultGraph()
    g.add_node("account:1", node_type="account", label="王某账户", step_id=1)
    g.add_node("account:2", node_type="account", label="李某账户", step_id=1)
    block = {"defs": [{"key": "night"}], "evaluated": True, "skipped": [],
             "hits": [{"node_id": "account:1", "key": "night", "label": "夜间活跃",
                       "value": 6, "threshold": 3, "unit": "笔", "rule": "22-05"}]}
    ev = _done(reason="complete", message="", graph=g, steps=[], step_id=1,
               elapsed=5, summary="", labels=block)
    data = ev["data"]
    nodes = {n["id"]: n for n in data["graph"]["nodes"]}
    assert nodes["account:1"]["labels"] == ["night"]
    assert nodes["account:1"]["label"] == "王某账户"      # 主称呼没被覆盖
    assert "labels" not in nodes["account:2"]
    assert data["labels"]["evaluated"] is True
    assert data["labels"]["hits"][0]["value"] == 6


def test_done没传标签时如实写未判():
    ev = _done(reason="complete", message="", graph=ResultGraph(), steps=[],
               step_id=1, elapsed=5, summary="")
    block = ev["data"]["labels"]
    assert block["evaluated"] is False and block["hits"] == []
    assert block["skipped"][0]["reason"]
