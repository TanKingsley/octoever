"""串并案（E6）：跨案共享实体的分组判据。

四个静默失效面：
1. **行为边当身份边**（`transfers` / `calls` 进连通性）⇒ 资金链把全图连成一个巨组；
2. **同案共享**也被报成串并案（1 起案件不是"串并"）；
3. 分组 id 不稳定 ⇒ 前端每次刷新着色都换一套；
4. `done` 里没下发 ⇒ 后端算了、界面看不见。
"""

from __future__ import annotations

from octoever.entity_graph import cluster as C
from octoever.entity_graph.graph import ResultGraph
from octoever.entity_graph import runner


def _g() -> ResultGraph:
    return ResultGraph()


def _node(g: ResultGraph, nid: str, ntype: str) -> None:
    g.add_node(nid, node_type=ntype, label=nid.split(":", 1)[-1], step_id=0)


def _edge(g: ResultGraph, kind: str, a: str, b: str) -> None:
    g.add_edge(kind, a, b, step_id=0)


def _two_cases_shared_phone() -> ResultGraph:
    g = _g()
    for nid, ntype in (
        ("case:900100", "case"), ("case:900101", "case"),
        ("suspect:1", "suspect"), ("suspect:2", "suspect"),
        ("phone:1700000001", "phone"),
    ):
        _node(g, nid, ntype)
    _edge(g, "involved_case", "suspect:1", "case:900100")
    _edge(g, "involved_case", "suspect:2", "case:900101")
    _edge(g, "holds_phone", "suspect:1", "phone:1700000001")
    _edge(g, "holds_phone", "suspect:2", "phone:1700000001")
    return g


def test_共用号码跨两案成一个组():
    out = C.find(_two_cases_shared_phone())
    assert len(out["clusters"]) == 1
    c = out["clusters"][0]
    assert c["cases"] == ["case:900100", "case:900101"]
    assert set(c["nodes"]) == {"suspect:1", "suspect:2", "phone:1700000001"}
    assert c["bridges"][0]["id"] == "phone:1700000001"
    assert c["label"].startswith("共用号码")


def test_同案共享不算串并案():
    g = _g()
    for nid, ntype in (("case:1", "case"), ("suspect:1", "suspect"),
                       ("suspect:2", "suspect"), ("phone:1", "phone")):
        _node(g, nid, ntype)
    _edge(g, "involved_case", "suspect:1", "case:1")
    _edge(g, "involved_case", "suspect:2", "case:1")
    _edge(g, "holds_phone", "suspect:1", "phone:1")
    _edge(g, "holds_phone", "suspect:2", "phone:1")
    assert C.find(g)["clusters"] == []


def test_转账边不参与分组():
    """两个账户互转、各连一起案件 —— 没有身份关系 ⇒ ⛔ 不能算同伙。"""
    g = _g()
    for nid, ntype in (("case:1", "case"), ("case:2", "case"),
                       ("account:1", "account"), ("account:2", "account")):
        _node(g, nid, ntype)
    _edge(g, "transfers", "account:1", "account:2")
    _edge(g, "involved_case", "account:1", "case:1")
    _edge(g, "involved_case", "account:2", "case:2")
    assert C.find(g)["clusters"] == []


def test_共用账户把多起案件并成一组():
    g = _g()
    for nid, ntype in (
        ("case:1", "case"), ("case:2", "case"), ("case:3", "case"),
        ("suspect:1", "suspect"), ("suspect:2", "suspect"), ("suspect:3", "suspect"),
        ("account:6222", "account"),
    ):
        _node(g, nid, ntype)
    for i, case in ((1, "case:1"), (2, "case:2"), (3, "case:3")):
        _edge(g, "involved_case", f"suspect:{i}", case)
        _edge(g, "owns_account", f"suspect:{i}", "account:6222")
    out = C.find(g)["clusters"]
    assert len(out) == 1
    assert out[0]["cases"] == ["case:1", "case:2", "case:3"]
    assert out[0]["size"] == 4


def test_两个桥共享成员时合并成一组():
    g = _g()
    for nid, ntype in (
        ("case:1", "case"), ("case:2", "case"),
        ("suspect:1", "suspect"), ("suspect:2", "suspect"),
        ("phone:1", "phone"), ("account:9", "account"),
    ):
        _node(g, nid, ntype)
    _edge(g, "involved_case", "suspect:1", "case:1")
    _edge(g, "involved_case", "suspect:2", "case:2")
    _edge(g, "holds_phone", "suspect:1", "phone:1")
    _edge(g, "holds_phone", "suspect:2", "phone:1")
    _edge(g, "owns_account", "suspect:1", "account:9")
    _edge(g, "owns_account", "suspect:2", "account:9")
    out = C.find(g)["clusters"]
    assert len(out) == 1
    assert out[0]["size"] == 4


def test_分组id确定():
    g = _two_cases_shared_phone()
    assert C.find(g)["clusters"][0]["id"] == C.find(g)["clusters"][0]["id"]


def test_done下发clusters():
    g = _two_cases_shared_phone()
    payload = runner._done(reason="complete", message="", graph=g, steps=[],
                           step_id=0, elapsed=0, summary="")
    assert payload["data"]["clusters"]["clusters"][0]["cases"] == [
        "case:900100", "case:900101"]
    # 空图 ⇒ 空列表（不是缺键：前端读键，缺了会当成"后端没这能力"）
    assert runner._done(reason="complete", message="", graph=_g(), steps=[],
                        step_id=0, elapsed=0, summary="")["data"]["clusters"] == {
        "clusters": [], "truncated": 0}
