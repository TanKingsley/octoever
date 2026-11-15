"""P1：平台追加的关系词表（`entity_graph/custom_vocab.py` + `vocab` 的追加层）。

钉住四条口径：

1. 🔴 **标准 15 种不可改**：key 冲突 / 与 `custom` 冲突 ⇒ 整份配置不生效。
2. 🔴 **校验严格**：坏 token（含 hex）、坏聚合方式、多余键、未知节点类型都拒。
3. 🔴 **按请求装载**：`set_extra` / `reset_extra` 包住一次请求，退出即复原。
4. 🔴 **追加 kind 与标准 kind 同路**：进 `graph.edges`、按声明聚合、下发提示词与图例。
"""

from __future__ import annotations

import json

import pytest

from octoever.entity_graph import custom_vocab, vocab
from octoever.entity_graph.graph import ResultGraph, merge_step
from octoever.entity_graph.step import StepError, parse_step


def _spec(**over) -> dict:
    base = {
        "key": "co_offender", "label": "同案犯",
        "sources": ["suspect"], "targets": ["suspect"],
        "directed": False, "attrs": {"cnt": "sum"}, "token": "amber",
    }
    base.update(over)
    return base


def _edges(specs) -> tuple[vocab.EdgeKind, ...]:
    return tuple(vocab.custom_edge(
        key=s["key"], label=s["label"], sources=s["sources"], targets=s["targets"],
        attrs=s["attrs"], directed=s["directed"], token=s["token"]) for s in specs)


# ---------------------------------------------------------------- 校验


def test_合法配置归一_默认值补齐():
    kinds = custom_vocab.normalize([_spec(key="CO_OFFENDER", token="")])
    assert kinds[0]["key"] == "co_offender"
    assert kinds[0]["token"] == "slate"        # 不填颜色 ⇒ 中性色
    assert custom_vocab.normalize([_spec()]) == [_spec()]
    assert custom_vocab.normalize(None) == []
    assert custom_vocab.normalize({"kinds": []}) == []


@pytest.mark.parametrize("bad, needle", [
    (_spec(key="calls"), "标准关系重名"),
    (_spec(key="custom"), "标准关系重名"),
    (_spec(key="x"), "key 必须是"),
    (_spec(key="has space"), "key 必须是"),
    (_spec(label=""), "label 不能为空"),
    (_spec(label="超过十二个字的标签名字啊喂"), "超过 12 字"),
    (_spec(sources=["alien"]), "未知节点类型"),
    (_spec(sources=[]), "非空数组"),
    (_spec(token="#ff0000"), "不在可选色里"),
    (_spec(token="pink"), "不在可选色里"),
    (_spec(attrs={"cnt": "avg"}), "聚合方式"),
    (_spec(attrs={"Bad-Name": "sum"}), "属性名"),
    (_spec(extra_key=1), "多余键"),
])
def test_坏配置整份拒绝(bad, needle):
    with pytest.raises(ValueError, match=needle):
        custom_vocab.normalize([bad])


def test_重复key与条数上限():
    with pytest.raises(ValueError, match="重复"):
        custom_vocab.normalize([_spec(), _spec()])
    many = [_spec(key=f"kind_{i:02d}") for i in range(custom_vocab.MAX_KINDS + 1)]
    with pytest.raises(ValueError, match="最多"):
        custom_vocab.normalize(many)


# ---------------------------------------------------------------- 存取


def test_存取走platform_settings(monkeypatch):
    store: dict[str, str] = {}

    monkeypatch.setattr("octoever.utils.settings_store.get_override", store.get)
    monkeypatch.setattr("octoever.utils.settings_store.set_override",
                        lambda k, v: store.__setitem__(k, v))

    assert custom_vocab.load() == []
    saved = custom_vocab.save([_spec()])
    assert saved == [_spec()]
    assert json.loads(store[custom_vocab.KEY])["kinds"] == [_spec()]
    assert custom_vocab.load() == [_spec()]

    edges = custom_vocab.load_edges()
    assert len(edges) == 1 and edges[0].key == "co_offender"


def test_坏配置按没有追加跑且留warning(monkeypatch, caplog):
    monkeypatch.setattr("octoever.utils.settings_store.get_override",
                        lambda k: "{not json")
    with caplog.at_level("WARNING"):
        assert custom_vocab.load() == []
    assert "自定义关系配置无效" in caplog.text


# ---------------------------------------------------------------- 请求级装载


def test_set_extra_只影响当前上下文_复位后复原():
    standard = vocab.vocab_lines()
    token = vocab.set_extra(_edges([_spec()]))
    try:
        assert vocab.edge_kind("co_offender").label == "同案犯"
        assert "co_offender（同案犯）" in "\n".join(vocab.vocab_lines())
        legend = vocab.legend()["edges"]
        assert any(e["key"] == "co_offender" and e["custom"] is True for e in legend)
        assert vocab.edge_kind("calls") is not None
    finally:
        vocab.reset_extra(token)

    assert vocab.edge_kind("co_offender") is None
    assert vocab.vocab_lines() == standard


# ---------------------------------------------------------------- 与标准同路


def test_追加kind能解析_并按声明聚合(monkeypatch, caplog):
    token = vocab.set_extra(_edges([_spec()]))
    try:
        raw = {
            "purpose": "查同案关系",
            "sql": "SELECT 1",
            "params": {},
            "produces": {"nodes": [], "edges": [{
                "kind": "co_offender",
                "source": {"ref": "node", "id": "suspect:张三"},
                "target": {"ref": "node", "id": "suspect:李四"},
                "attrs": ["cnt"],
            }]},
            "advances_depth": 1,
        }
        step = parse_step(raw, known_node_ids={"suspect:张三", "suspect:李四"})
        graph = ResultGraph()
        merge_step(graph, step, [{"cnt": 2}, {"cnt": 3}], step_id=1)
        data = graph.to_dict()
        edge = next(e for e in data["edges"] if e["kind"] == "co_offender")
        assert edge["attrs"]["cnt"] == 5
        assert edge["directed"] is False
        assert data["counts"]["custom_edges"] == 0
    finally:
        vocab.reset_extra(token)


def test_追加kind的属性仍须声明过():
    token = vocab.set_extra(_edges([_spec()]))
    try:
        raw = {
            "purpose": "x", "sql": "SELECT 1", "params": {},
            "produces": {"nodes": [], "edges": [{
                "kind": "co_offender",
                "source": {"ref": "node", "id": "suspect:张三"},
                "target": {"ref": "node", "id": "suspect:李四"},
                "attrs": ["amt"],
            }]},
            "advances_depth": 1,
        }
        with pytest.raises(StepError, match="不支持属性"):
            parse_step(raw, known_node_ids={"suspect:张三", "suspect:李四"})
    finally:
        vocab.reset_extra(token)
