"""港口领域包（第二个行业包）。

钉住三件事：

1. 包真的进了注册表，且切换后**校验 / 图例 / 提示词**一起换（不是只有图例换）；
2. 四条标签规则的 SQL 契约（`{nodes}` 占位符 + `node_value`/`metric_value` 两列）——
   少一样都会**静默零命中**：图上没有任何徽标，而不是报错；
3. 体检按 `port_*` 主表判缺，降级仍然记 `unknown`。

⚠️ 本文件不验前端：`packs/port/manifest.js` 此刻还是原型（没有 `pack: {id,version}`、
页脚是写死的假数据），接线批次才补 —— ⛔ 别在这里提前钉一条还不存在的身份。
"""

from __future__ import annotations

import pytest

from octoever.entity_graph import doctor, domain_pack, port_pack, prompt, vocab
from octoever.entity_graph.gates import SchemaSnapshot

PACK = port_pack.PORT_PACK


# ---------------------------------------------------------------- 注册 / 切换


def test_港口包已登记且默认包不受影响():
    assert domain_pack.get_pack("port") is PACK
    assert {"public-security", "finance", "port"} <= set(domain_pack.pack_ids())
    assert domain_pack.get_pack(None) is domain_pack.DEFAULT_PACK
    assert domain_pack.DEFAULT_PACK.pack_id == "public-security"


def test_切换港口包后校验图例一起换():
    token = vocab.set_pack(PACK)
    try:
        assert vocab.node_type("declaration") is not None
        assert vocab.node_type("suspect") is None, "公安词表不能留在港口包下面"
        assert vocab.node_type("account") is None, "金融词表不能留在港口包下面"
        assert vocab.check_edge("declares", "company", "declaration") is None
        assert vocab.check_edge("declares", "declaration", "company") is not None, (
            "方向反了必须拒 —— 申报是有向的（企业 → 报关单）")
        assert vocab.check_edge("includes", "declaration", "goods") is None
        assert vocab.check_edge("includes", "goods", "declaration") is not None
        assert [n["key"] for n in vocab.legend()["nodes"]] == [n.key for n in PACK.nodes]
    finally:
        vocab.reset_pack(token)
    assert vocab.node_type("suspect") is not None


def test_提示词里是港口实体与关系():
    token = vocab.set_pack(PACK)
    try:
        text = prompt.system_prompt(
            schema=SchemaSnapshot(table_names={"port_declaration"},
                                  columns={"port_declaration": {"decl_no"}}),
            seeds=[{"id": "declaration:P26112800001", "type": "declaration"}],
            depth=2, steps=4)
        for word in ("报关单", "申报企业", "布控规则", "declares（申报）",
                     "hits_rule（命中布控）", "declaration:"):
            assert word in text, f"港口提示词里缺 {word}"
        assert "phone:" not in text, "公安的 id 前缀漏进了港口提示词"
        assert "fin_txn" not in text, "金融的主表漏进了港口提示词"
    finally:
        vocab.reset_pack(token)


# ---------------------------------------------------------------- 标签规则契约


def test_标签规则占位符与结果列齐全():
    """🔴 两条静默失效都在这一个契约里：没有 `{nodes}` ⇒ IN 列表不渲染（SQL 语法错，
    但错误被 `/execute` 的 200 吞掉）；列名不是 `node_value`/`metric_value`
    ⇒ 解析出 0 行 ⇒ **图上一个徽标都没有**，而整条链路零报错。"""
    assert [r.key for r in PACK.label_rules] == [
        "low_report", "high_value", "multi_hit", "transit"]
    node_keys = {n.key for n in PACK.nodes}
    for rule in PACK.label_rules:
        assert "{nodes}" in rule.sql, f"{rule.key} 缺 {{nodes}} 占位符"
        assert "node_value" in rule.sql, f"{rule.key} 缺 node_value 列"
        assert "metric_value" in rule.sql, f"{rule.key} 缺 metric_value 列"
        assert rule.node_type in node_keys, f"{rule.key} 指向了不存在的节点类型"
        assert rule.threshold > 0 and rule.unit, f"{rule.key} 缺阈值/单位"
        assert rule.note, f"{rule.key} 没有口径说明（界面上会出现没人说得清的数字）"


# ---------------------------------------------------------------- 体检


def _port_schema(tables=None, columns=None, **kw) -> SchemaSnapshot:
    base = {
        "port_declaration": {"decl_no", "company_id", "goods_id", "total_value"},
        "port_company": {"company_id", "credit_code"},
        "port_goods": {"goods_id", "hs_code", "base_price"},
        "port_vessel": {"vessel_id", "vessel_name"},
        "port_route": {"route_id", "route_name"},
        "port_control_rule": {"rule_id", "rule_name"},
        "port_blow_hit": {"hit_id", "rule_id", "decl_no"},
    }
    tbls = set(base) if tables is None else set(tables)
    cols = {k: set(v) for k, v in base.items() if k in tbls}
    if columns is not None:
        cols = {k.lower(): set(v) for k, v in columns.items()}
    return SchemaSnapshot(table_names=tbls, columns=cols, **kw)


def test_体检港口演示库全齐():
    report = doctor.check(_port_schema(), PACK)
    assert report["status"] == "ok", report
    assert report["missing"] == []
    assert report["checked"]["tables"] == len(PACK.primary_tables)
    assert report["pack"]["pack_id"] == "port"


def test_体检港口缺表给下一步动作():
    report = doctor.check(_port_schema(tables=set(PACK.primary_tables) - {"port_blow_hit"}), PACK)
    assert report["status"] == "partial"
    assert [m["table"] for m in report["missing"]] == ["port_blow_hit"]
    assert report["missing"][0]["action"], "缺表必须给下一步动作（⛔ 只报缺不说怎么办）"


def test_体检港口降级记未知():
    report = doctor.check(
        SchemaSnapshot(degraded={"reason": "schema_unavailable", "tables": []}), PACK)
    assert report["status"] == "unknown"
    assert report["missing"] == []


MUTATIONS = [
    ("PT1 登记行被删（包在注册表里查不到 ⇒ 空间配了 port 也回落公安包）",
     "src/octoever/entity_graph/__init__.py",
     "_domain_pack.register_pack(_port_pack.PORT_PACK)",
     "",
     "tests/test_entity_graph_port_pack.py::test_港口包已登记且默认包不受影响"),

    ("PT2 申报边端点写反（企业 → 报关单 变成 报关单 → 企业）",
     "src/octoever/entity_graph/port_pack.py",
     'EdgeKind("declares", "申报", frozenset({"company"}),\n'
     '                 frozenset({"declaration"}), True,',
     'EdgeKind("declares", "申报", frozenset({"declaration"}),\n'
     '                 frozenset({"company"}), True,',
     "tests/test_entity_graph_port_pack.py::test_切换港口包后校验图例一起换"),

    ("PT3 标签规则结果列改名（解析 0 行 ⇒ 图上没有徽标、零报错）",
     "src/octoever/entity_graph/port_pack.py",
     'SELECT decl_no AS node_value, SUM(is_transit) AS metric_value',
     'SELECT decl_no AS node, SUM(is_transit) AS metric_value',
     "tests/test_entity_graph_port_pack.py::test_标签规则占位符与结果列齐全"),
]
