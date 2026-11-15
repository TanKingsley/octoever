"""实体关系检索 P0-2：结果图合并 / 悬挂 / 上限（`entity_graph/graph.py`）。

本文件钉住的三条口径：

1. 🔴 **边只在两端节点都存在时才画**：先到的边进 `pending`，端点补齐后**自动补画**；
   一直缺端点的留在 `unresolved`，不出现在 `edges` 里、也不计数。
2. 🔴 **计数 = 实际画出的**（合并 / 丢弃 / 截断之后），⛔ 不是 `produces` 声明的数量。
3. 🔴 **`custom` 单独一本账**：按 `(label, 源, 目标)` 合并，不进 `edges` 的计数。
"""

from __future__ import annotations

from octoever.entity_graph.graph import ResultGraph, merge_step
from octoever.entity_graph.step import parse_step


def _seed_step(**over) -> dict:
    raw = {
        "purpose": "从种子号码找通话对象",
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
    return raw


# ---------------------------------------------------------------- 节点


def test_同id合并_溯源追加_label不覆盖():
    g = ResultGraph()
    assert g.add_node("suspect:1", node_type="suspect", label="王强", step_id=1) is True
    assert g.add_node("suspect:1", node_type="suspect", label="Wang Qiang", step_id=2) is True
    d = g.to_dict()
    assert d["counts"]["nodes"] == 1
    node = d["nodes"][0]
    assert node["label"] == "王强"
    assert [p["step_id"] for p in node["provenance"]] == [1, 2]
    assert d["label_conflicts"] == [
        {"id": "suspect:1", "kept": "王强", "seen": "Wang Qiang", "step_id": 2}]


def test_节点上限_丢弃计数并标截断():
    g = ResultGraph(max_nodes=2)
    for i in range(3):
        assert g.add_node(f"phone:{i}", node_type="phone", step_id=1) is (i < 2)
    d = g.to_dict()
    assert d["counts"]["nodes"] == 2
    assert d["dropped"]["nodes"] == 1
    assert d["truncated"] == {"nodes": True, "edges": False, "why": ["nodes"]}


# ---------------------------------------------------------------- 边


def test_悬挂边先挂起_端点补齐后自动补画():
    g = ResultGraph()
    g.add_node("phone:1", node_type="phone", step_id=1)
    assert g.add_edge("holds_phone", "suspect:9", "phone:1", step_id=1) == "pending"
    assert g.to_dict()["counts"]["edges"] == 0
    assert g.to_dict()["counts"]["unresolved"] == 1

    g.add_node("suspect:9", node_type="suspect", step_id=2)
    d = g.to_dict()
    assert d["counts"]["edges"] == 1
    assert d["counts"]["unresolved"] == 0


def test_一直缺端点的边不画且不计数():
    g = ResultGraph()
    g.add_node("phone:1", node_type="phone", step_id=1)
    g.add_edge("holds_phone", "suspect:9", "phone:1", step_id=1)
    g.add_edge("holds_phone", "suspect:8", "phone:1", step_id=2)
    d = g.to_dict()
    assert d["counts"]["edges"] == 0
    assert d["counts"]["unresolved"] == 2
    assert {u["source"] for u in d["unresolved"]} == {"suspect:9", "suspect:8"}


def test_无向边按排序合并_属性相加():
    g = ResultGraph()
    g.add_node("phone:a", node_type="phone", step_id=1)
    g.add_node("phone:b", node_type="phone", step_id=1)
    assert g.add_edge("calls", "phone:b", "phone:a",
                      attrs={"cnt": 2, "dur": 10}, step_id=1) == "added"
    assert g.add_edge("calls", "phone:a", "phone:b",
                      attrs={"cnt": 3, "dur": 5}, step_id=2) == "merged"
    d = g.to_dict()
    assert d["counts"]["edges"] == 1
    edge = d["edges"][0]
    assert (edge["source"], edge["target"]) == ("phone:a", "phone:b")
    assert edge["attrs"] == {"cnt": 5, "dur": 15}
    assert [p["step_id"] for p in edge["provenance"]] == [1, 2]


def test_有向边不排序_反向是另一条():
    g = ResultGraph()
    for n in ("suspect:1", "account:1"):
        g.add_node(n, node_type=n.split(":")[0], step_id=1)
    g.add_edge("owns_account", "suspect:1", "account:1", step_id=1)
    g.add_edge("owns_account", "account:1", "suspect:1", step_id=1)
    assert g.to_dict()["counts"]["edges"] == 2


def test_custom单独记账且按label区分():
    g = ResultGraph()
    g.add_node("suspect:a", node_type="suspect", step_id=1)
    g.add_node("suspect:b", node_type="suspect", step_id=1)
    g.add_edge("custom", "suspect:a", "suspect:b", label="同居", meaning="共住", step_id=1)
    g.add_edge("custom", "suspect:a", "suspect:b", label="同伙", meaning="一起作案", step_id=1)
    d = g.to_dict()
    assert d["counts"]["edges"] == 0
    assert d["counts"]["custom_edges"] == 2
    assert all(e["custom"] is True for e in d["custom_edges"])
    assert {e["label"] for e in d["custom_edges"]} == {"同居", "同伙"}


def test_custom上限单独判():
    g = ResultGraph(max_custom=1)
    for n in ("suspect:a", "suspect:b"):
        g.add_node(n, node_type="suspect", step_id=1)
    g.add_edge("custom", "suspect:a", "suspect:b", label="一", meaning="m", step_id=1)
    assert g.add_edge("custom", "suspect:a", "suspect:b",
                      label="二", meaning="m", step_id=1) == "dropped"
    d = g.to_dict()
    assert d["counts"]["custom_edges"] == 1
    assert d["dropped"]["custom"] == 1
    assert d["truncated"]["why"] == ["custom"]


# ---------------------------------------------------------------- 一步 → 图


def test_merge_step产出节点边并忽略空值行():
    g = ResultGraph()
    g.add_node("phone:13600010001", node_type="phone", step_id=1)
    step = parse_step(_seed_step(), known_node_ids={"phone:13600010001"})
    delta = merge_step(g, step, [
        {"peer": "13900000001", "cnt": 3},
        {"peer": None, "cnt": 1},
    ], step_id=2)
    assert delta["added_nodes"] == ["phone:13900000001"]
    assert delta["added_edges"] == ["calls|phone:13600010001|phone:13900000001"]
    d = g.to_dict()
    assert d["counts"] == {"nodes": 2, "edges": 1, "custom_edges": 0, "unresolved": 0}
    assert d["edges"][0]["provenance"][0]["step_id"] == 2


def test_merge_step_未声明的列不进图():
    g = ResultGraph()
    step = parse_step({
        "purpose": "统计",
        "sql": "SELECT COUNT(*) AS n FROM case_call_record",
        "params": {},
        "produces": {},
        "advances_depth": 0,
    })
    delta = merge_step(g, step, [{"n": 123, "secret": "x"}], step_id=1)
    assert delta["added_nodes"] == []
    assert g.to_dict()["counts"]["nodes"] == 0


def test_degree_只数画出来的边():
    g = ResultGraph()
    g.add_node("phone:a", node_type="phone", step_id=1)
    g.add_node("phone:b", node_type="phone", step_id=1)
    g.add_edge("calls", "phone:a", "phone:b", step_id=1)
    g.add_edge("calls", "phone:a", "phone:zzz", step_id=1)  # 悬挂，不画
    d = g.to_dict()
    deg = {n["id"]: n["degree"] for n in d["nodes"]}
    assert deg == {"phone:a": 1, "phone:b": 1}
