"""B2/B3/B4：领域包、体检、零硬编码闸门。

🔴 第一条断言是**逐字段快照**：默认包必须与搬迁前 `vocab.py` 里的字面量逐字节等价。
顺序 / token / 属性合并方式 / `advances_depth` 任何一处变了，历史图例与合并规则都会
漂移，而**不会报错** —— 所以这里把「今天的样子」钉死，改它必须是有意识的决定。
"""

from __future__ import annotations

import importlib.util
import pathlib

import pytest

from octoever.entity_graph import doctor, domain_pack, vocab
from octoever.entity_graph.gates import SchemaSnapshot

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 逐字节等价


def test_默认包节点逐字段快照():
    assert [(n.key, n.label, n.token, n.id_prefix, n.normalizer)
            for n in vocab.NODE_TYPES] == [
        ("suspect", "嫌疑人", "rose", "suspect:", "raw"),
        ("victim", "受害人", "amber", "victim:", "raw"),
        ("phone", "手机号", "blue", "phone:", "phone"),
        ("account", "账户", "violet", "account:", "text"),
        ("card", "银行卡", "cyan", "card:", "text"),
        ("case", "案件", "green", "case:", "raw"),
        ("case_type", "案件类型", "indigo", "case_type:", "text"),
        ("device", "设备", "slate", "device:", "text"),
        ("police", "民警", "teal", "police:", "raw"),
    ]


def test_默认包关系逐字段快照():
    assert [(e.key, e.label, tuple(sorted(e.sources)), tuple(sorted(e.targets)),
             e.directed, tuple(e.attrs.items()), e.advances_depth, e.token)
            for e in vocab.EDGE_KINDS] == [
        ("holds_phone", "持有号码", ("suspect", "victim"), ("phone",), True,
         (), True, "blue"),
        ("calls", "通话", ("phone",), ("phone",), False,
         (("cnt", "sum"), ("dur", "sum"), ("first_t", "min"), ("last_t", "max")),
         True, "blue"),
        ("owns_account", "持有账户", ("suspect",), ("account",), True,
         (("in_amt", "sum"), ("out_amt", "sum")), True, "violet"),
        ("binds_phone", "账户绑定手机", ("account",), ("phone",), True,
         (), False, "cyan"),
        ("account_card", "账户的银行卡", ("account",), ("card",), True,
         (), True, "cyan"),
        ("transfers", "转账", ("account",), ("account",), True,
         (("amt", "sum"), ("cnt", "sum"), ("first_t", "min"), ("last_t", "max")),
         True, "rose"),
        ("involved_case", "涉案", ("account", "device", "suspect", "victim"),
         ("case",), True, (), True, "green"),
        ("case_of_type", "案件类型", ("case",), ("case_type",), True,
         (), False, "indigo"),
        ("same_case", "同案关系", ("suspect",), ("suspect",), False,
         (("confidence", "max"),), True, "amber"),
        ("reports", "报案", ("victim",), ("case",), True, (), True, "amber"),
        ("frozen", "冻结", ("account", "card"), ("case",), True,
         (("amt", "sum"), ("last_t", "max")), True, "rose"),
        ("uses_device", "使用设备", ("suspect",), ("device",), True, (), True,
         "slate"),
        ("shares_account", "共用账户", ("account", "suspect"),
         ("account", "suspect"), False, (("cnt", "sum"), ("cases", "sum")),
         True, "violet"),
        ("shares_phone", "共用号码", ("suspect", "victim"),
         ("suspect", "victim"), False, (("cnt", "sum"),), True, "blue"),
        ("shares_device", "共用设备", ("suspect",), ("suspect",), False,
         (("cnt", "sum"),), True, "slate"),
    ]


def test_图例与提示词走默认包():
    """没有切换包时，图例 / 提示词 / 校验与搬迁前一致。"""
    legend = vocab.legend()
    assert [n["key"] for n in legend["nodes"]] == [n.key for n in vocab.NODE_TYPES]
    assert [e["key"] for e in legend["edges"]][-1] == vocab.CUSTOM_KIND
    assert len(vocab.vocab_lines()) == len(vocab.EDGE_KINDS) + 1


# ---------------------------------------------------------------- 注册 / 取用


def _mini_pack(pid: str):
    return domain_pack.DomainPack(
        pack_id=pid, label="测试", version="0.0.1",
        nodes=(domain_pack.NodeType("customer", "客户", "teal", "customer:", "text"),),
        edges=(domain_pack.EdgeKind(
            "owns", "持有", frozenset({"customer"}), frozenset({"customer"}),
            True, {}, True, "teal"),),
    )


def test_未知包回落默认并告警(caplog):
    assert domain_pack.get_pack("no-such-pack") is domain_pack.DEFAULT_PACK
    assert domain_pack.get_pack("") is domain_pack.DEFAULT_PACK
    assert any("未知领域包" in r.message for r in caplog.records)


def test_注册重复id报错():
    pack = _mini_pack("dup-test")
    domain_pack.register_pack(pack)
    try:
        with pytest.raises(ValueError, match="重复"):
            domain_pack.register_pack(_mini_pack("dup-test"))
    finally:
        domain_pack.DOMAIN_PACKS.pop("dup-test", None)


def test_空包不合法():
    with pytest.raises(ValueError):
        domain_pack.register_pack(domain_pack.DomainPack(
            pack_id="empty-test", label="空", version="0", nodes=(), edges=()))


def test_merge按key覆盖且不改原包():
    new_edge = domain_pack.EdgeKind(
        "calls", "通话（改）", frozenset({"phone"}), frozenset({"phone"}), True,
        {"cnt": "sum"}, True, "slate")
    extra = domain_pack.EdgeKind(
        "knows", "认识", frozenset({"suspect"}), frozenset({"suspect"}), True,
        {}, True, "teal")
    merged = domain_pack.merge_pack(domain_pack.DEFAULT_PACK,
                                    edges=[new_edge, extra], version="9.9.9")
    assert len(merged.edges) == len(domain_pack.DEFAULT_PACK.edges) + 1
    assert merged.edges[1].label == "通话（改）"
    assert merged.version == "9.9.9"
    # 原包一个字节都不许动
    assert domain_pack.DEFAULT_PACK.edges[1].label == "通话"
    assert domain_pack.DEFAULT_PACK.version == "1.0.0"


def test_切换包影响校验与图例():
    pack = domain_pack.DomainPack(
        pack_id="switch-test", label="测试", version="0.0.1",
        nodes=(
            domain_pack.NodeType("customer", "客户", "teal", "customer:", "text"),
            domain_pack.NodeType("account", "账户", "violet", "account:", "text"),
        ),
        edges=(domain_pack.EdgeKind(
            "owns", "持有", frozenset({"customer"}), frozenset({"account"}),
            True, {"amt": "sum"}, True, "violet"),),
    )
    token = vocab.set_pack(pack)
    try:
        assert vocab.node_type("customer") is not None
        assert vocab.node_type("suspect") is None          # 默认包的词不生效
        assert vocab.check_edge("owns", "customer", "account") is None
        assert vocab.check_edge("calls", "phone", "phone") is not None
        assert [n["key"] for n in vocab.legend()["nodes"]] == ["customer", "account"]
        assert "owns（持有）" in "".join(vocab.vocab_lines())
        # 平台追加的 custom 仍叠加在当前包之上
        tok = vocab.set_extra([vocab.custom_edge(
            key="knows", label="认识", sources={"customer"}, targets={"customer"},
            attrs={})])
        try:
            assert vocab.edge_kind("knows") is not None
        finally:
            vocab.reset_extra(tok)
    finally:
        vocab.reset_pack(token)
    assert vocab.node_type("suspect") is not None


# ---------------------------------------------------------------- 体检


def _snap(tables, columns=None, *, degraded=None, unknown=None):
    return SchemaSnapshot(
        table_names=set(tables),
        columns={k.lower(): set(v) for k, v in (columns or {}).items()},
        unknown_tables=list(unknown or []),
        degraded=degraded)


def test_体检全齐():
    pack = domain_pack.get_pack(None)
    schema = _snap(["case_info", "case_type_dict"],
                   {"case_info": ["case_type"], "case_type_dict": ["type_code"]})
    # 只声明这两张表的包 ⇒ 全齐
    mini = domain_pack.DomainPack(
        pack_id="doctor-ok", label="x", version="1", nodes=pack.nodes,
        edges=pack.edges, primary_tables=("case_info", "case_type_dict"),
        dict_bindings=(("case_info", "case_type", "case_type_dict", "type_code"),))
    report = doctor.check(schema, mini)
    assert report["status"] == "ok"
    assert report["missing"] == []
    assert report["checked"] == {"tables": 2, "columns": 1}


def test_体检缺表给出下一步动作():
    pack = domain_pack.DomainPack(
        pack_id="doctor-missing", label="x", version="1",
        nodes=domain_pack.DEFAULT_PACK.nodes, edges=domain_pack.DEFAULT_PACK.edges,
        primary_tables=("case_info", "case_missing_table"))
    report = doctor.check(_snap(["case_info"]), pack)
    assert report["status"] == "partial"
    assert [m["table"] for m in report["missing"]] == ["case_missing_table"]
    assert report["missing"][0]["action"]      # 只报「缺」不够，必须给动作


def test_体检降级记未知而不是缺失():
    pack = domain_pack.get_pack(None)
    report = doctor.check(
        _snap([], degraded={"reason": "schema_unavailable", "tables": []}), pack)
    assert report["status"] == "unknown"
    assert report["missing"] == []             # 未知 ≠ 缺失
    assert report["degraded"]["reason"] == "schema_unavailable"


def test_体检单表未知不算缺失():
    pack = domain_pack.DomainPack(
        pack_id="doctor-unknown", label="x", version="1", nodes=(), edges=(),
        primary_tables=("case_info",))
    # 包要求非空节点/边只对 register_pack；直接构造不校验
    report = doctor.check(_snap([], unknown=["case_info"]), pack)
    assert report["status"] == "ok"


def test_体检码表列被权限裁剪时明说():
    pack = domain_pack.DomainPack(
        pack_id="doctor-acl", label="x", version="1", nodes=(), edges=(),
        primary_tables=("case_info", "case_type_dict"),
        dict_bindings=(("case_info", "case_type", "case_type_dict", "type_code"),))
    report = doctor.check(_snap(
        ["case_info", "case_type_dict"],
        {"case_info": [], "case_type_dict": ["type_code"]}), pack)
    assert report["status"] == "partial"
    assert report["missing"][0]["column"] == "case_type"
    assert "列级权限" in report["missing"][0]["action"]


def test_表名带库前缀也能对上():
    pack = domain_pack.DomainPack(
        pack_id="doctor-qualified", label="x", version="1", nodes=(), edges=(),
        primary_tables=("case_info",))
    report = doctor.check(_snap(["octoever_demo.case_info"]), pack)
    assert report["status"] == "ok"


# ---------------------------------------------------------------- 零硬编码闸门


def _load_gate():
    spec = importlib.util.spec_from_file_location(
        "check_no_hardcoded_tables", ROOT / "scripts" / "check_no_hardcoded_tables.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_闸门抓代码字符串里的表名(tmp_path):
    gate = _load_gate()
    f = tmp_path / "x.py"
    f.write_text('A = "case_info"\nB = f"SELECT * FROM {t} WHERE id IN "\n',
                 encoding="utf-8")
    hits = gate.scan_file(f)
    assert [h[1] for h in hits] == ["case_info"]


def test_闸门跳过docstring(tmp_path):
    gate = _load_gate()
    f = tmp_path / "y.py"
    f.write_text('"""说明：主表 case_info。"""\n\n\ndef f():\n'
                 '    """case_call_record"""\n    return 1\n', encoding="utf-8")
    assert gate.scan_file(f) == []


def test_闸门不误伤相似名(tmp_path):
    gate = _load_gate()
    f = tmp_path / "z.py"
    f.write_text('A = "my_case_info"\nB = "case_info_x"\n', encoding="utf-8")
    assert gate.scan_file(f) == []


def test_闸门对真实代码零命中():
    gate = _load_gate()
    assert gate.main(["--root", str(ROOT)]) == 0
