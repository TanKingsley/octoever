"""实体关系检索 P0-1：词汇表 + step 契约（`entity_graph/vocab.py` / `step.py`）。

本文件钉住的四条口径：

1. 🔴 **词表只约束「怎么画」**：15 条标准关系 + `custom`，每条端点类型合法、属性聚合方式已声明。
2. 🔴 **词表外 kind ⇒ 拒绝该步**，⛔ 不降级成 `custom`（降级会让图例与统计立刻失效）。
3. 🔴 **`ref:"node"` 只认图里已存在的节点**；同一步要产出的节点必须走 `{type, id_col}`。
4. 🔴 **参数走 sqlglot 字面量渲染**，⛔ 字符串替换：SQL 字符串里的 `':seed'` 不是占位符。
"""

from __future__ import annotations

import pytest

from octoever.entity_graph import vocab
from octoever.entity_graph.step import (
    StepError,
    bind_sql,
    parse_step,
    required_output_cols,
)

# ---------------------------------------------------------------- 词汇表


def test_词表规模与端点类型都在节点集里():
    assert len(vocab.NODE_TYPES) == 9
    assert len(vocab.EDGE_KINDS) == 15
    for ek in vocab.EDGE_KINDS:
        assert ek.sources <= vocab.NODE_KEYS, ek.key
        assert ek.targets <= vocab.NODE_KEYS, ek.key
        assert set(ek.attrs.values()) <= vocab.ATTR_MODES, ek.key


def test_提示词里是15条标准关系加custom():
    lines = vocab.vocab_lines()
    assert len(lines) == 16
    assert any(l.startswith("- calls（通话）") for l in lines)
    assert any("custom" in l for l in lines)
    # ⛔ 词表不下发表名（否则模型会误以为「词表 = 可查范围」，v0.2 的错觉）。
    # ⚠️ 不能按 `case_` 前缀判：`case_of_type` 是关系 kind，不是表名。
    assert not any("case_info" in l or "case_call_record" in l for l in lines)


def test_号码归一_去空格横线与国家码():
    assert vocab.make_node_id("phone", "+86 136-0001-0001") == "phone:13600010001"
    assert vocab.make_node_id("phone", "8613600010001") == "phone:13600010001"
    assert vocab.make_node_id("phone", "(136)0001 0001") == "phone:13600010001"


def test_文本归一与空值():
    assert vocab.make_node_id("account", " 6222 0212-3456 ") == "account:622202123456"
    assert vocab.make_node_id("phone", "   ") is None
    assert vocab.make_node_id("phone", None) is None
    assert vocab.make_node_id("未知类型", "1") is None


def test_split_node_id():
    assert vocab.split_node_id("phone:13600010001") == ("phone", "13600010001")
    assert vocab.split_node_id("13600010001") is None
    assert vocab.split_node_id("nope:1") is None


def test_无向边合并键要排序_有向边不排序():
    assert vocab.edge_merge_key("calls", "phone:b", "phone:a") == ("calls", "phone:a", "phone:b")
    assert vocab.edge_merge_key("holds_phone", "phone:b", "suspect:1") == (
        "holds_phone", "phone:b", "suspect:1")
    assert vocab.is_custom("CUSTOM") is True
    assert vocab.is_custom("calls") is False


def test_端点类型校验():
    assert vocab.check_edge("calls", "phone", "phone") is None
    assert "起点只能是" in vocab.check_edge("calls", "case", "case")
    assert "终点只能是" in vocab.check_edge("holds_phone", "suspect", "case")
    # custom 任意两端都放行
    assert vocab.check_edge("custom", "case", "case") is None
    assert "未知关系类型" in vocab.check_edge("spouse", "suspect", "suspect")


def test_属性合并():
    assert vocab.merge_attr("sum", 2, 3) == 5
    assert vocab.merge_attr("max", 2, 3) == 3
    assert vocab.merge_attr("min", 2, 3) == 2
    assert vocab.merge_attr("first", "a", "b") == "a"
    assert vocab.merge_attr("first", None, "b") == "b"
    # 布尔不当数字相加；类型不匹配保留旧值（冲突由调用方记）
    assert vocab.merge_attr("sum", True, 3) is True
    assert vocab.merge_attr("sum", "2", 3) == "2"


# ---------------------------------------------------------------- step 形状


def _happy(**over) -> dict:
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


def test_正常一步():
    step = parse_step(_happy(), known_node_ids={"phone:13600010001"})
    assert step.purpose.startswith("从种子")
    assert step.nodes[0].id_col == "peer"
    assert step.edges[0].kind == "calls"
    assert step.edges[0].attrs == ("cnt",)
    assert step.advances_depth == 1
    assert required_output_cols(step) == {"peer", "cnt"}


def test_produces_为空是合法的():
    step = parse_step(_happy(produces={}), known_node_ids=set())
    assert step.produces_anything is False


def test_顶层多余键被拒():
    with pytest.raises(StepError) as ei:
        parse_step(_happy(limit=10))
    assert ei.value.code == "bad_shape"
    assert "limit" in ei.value.message


def test_词表外kind被拒且回传可选清单():
    raw = _happy()
    raw["produces"]["edges"][0]["kind"] = "spouse"
    with pytest.raises(StepError) as ei:
        parse_step(raw, known_node_ids={"phone:13600010001"})
    assert ei.value.code == "bad_kind"
    assert any("calls（通话）" in h for h in ei.value.hints)


def test_端点类型不合法被拒():
    raw = _happy()
    raw["produces"]["nodes"] = [{"type": "case", "id_col": "peer"}]
    raw["produces"]["edges"][0]["target"] = {"type": "case", "id_col": "peer"}
    with pytest.raises(StepError) as ei:
        parse_step(raw, known_node_ids={"phone:13600010001"})
    assert ei.value.code == "bad_endpoint"
    assert "终点只能是" in ei.value.message


def test_标准边不能自创属性():
    raw = _happy()
    raw["produces"]["edges"][0]["attrs"] = ["cnt", "risk"]
    with pytest.raises(StepError) as ei:
        parse_step(raw, known_node_ids={"phone:13600010001"})
    assert ei.value.code == "bad_attrs"
    assert "risk" in ei.value.message


def test_custom边必须给label与meaning():
    ep = {"type": "suspect", "id_col": "a"}
    ok = _happy()
    ok["produces"] = {"edges": [{"kind": "custom", "label": "同居", "meaning": "共用住址",
                                 "source": ep, "target": {"type": "suspect", "id_col": "b"}}]}
    step = parse_step(ok, known_node_ids=set())
    assert step.edges[0].label == "同居"

    bad = _happy()
    bad["produces"] = {"edges": [{"kind": "custom",
                                  "source": ep, "target": {"type": "suspect", "id_col": "b"}}]}
    with pytest.raises(StepError) as ei:
        parse_step(bad, known_node_ids=set())
    assert "label" in ei.value.message


def test_标准边不许自定义label():
    raw = _happy()
    raw["produces"]["edges"][0]["label"] = "聊天"
    with pytest.raises(StepError) as ei:
        parse_step(raw, known_node_ids={"phone:13600010001"})
    assert "只有 custom" in ei.value.message


def test_ref指向不存在的节点被拒():
    with pytest.raises(StepError) as ei:
        parse_step(_happy(), known_node_ids={"phone:13900000000"})
    assert ei.value.code == "unknown_node"


def test_ref与type混写被拒():
    raw = _happy()
    raw["produces"]["edges"][0]["source"] = {
        "ref": "node", "id": "phone:13600010001", "type": "phone", "id_col": "x"}
    with pytest.raises(StepError) as ei:
        parse_step(raw, known_node_ids={"phone:13600010001"})
    assert "二选一" in ei.value.message


def test_advances_depth只收0或1():
    for bad in (True, 2, "1", None):
        raw = _happy()
        raw["advances_depth"] = bad
        with pytest.raises(StepError) as ei:
            parse_step(raw, known_node_ids={"phone:13600010001"})
        assert ei.value.code == "bad_shape"


def test_params只收标量():
    raw = _happy()
    raw["params"] = {"seed": ["13600010001"]}
    with pytest.raises(StepError) as ei:
        parse_step(raw, known_node_ids={"phone:13600010001"})
    assert ei.value.code == "bad_params"


# ---------------------------------------------------------------- 参数落地


def test_绑定把占位符换成字面量():
    sql = bind_sql("SELECT * FROM t WHERE p = :seed", {"seed": "13600010001"}, "mysql")
    assert ":seed" not in sql
    assert "'13600010001'" in sql


def test_绑定自动转义单引号():
    sql = bind_sql("SELECT * FROM t WHERE name = :n", {"n": "o'brien"}, "mysql")
    assert "'o''brien'" in sql


def test_数字不被加引号():
    assert "= 5" in bind_sql("SELECT * FROM t WHERE id = :n", {"n": 5}, "mysql")


def test_SQL字符串里的冒号不是占位符():
    sql = bind_sql("SELECT * FROM t WHERE note = ':seed' AND p = :seed",
                   {"seed": "x"}, "mysql")
    assert "':seed'" in sql
    assert "'x'" in sql


def test_参数缺失或多余都被拒():
    with pytest.raises(StepError) as ei:
        bind_sql("SELECT * FROM t WHERE p = :seed", {}, "mysql")
    assert ei.value.code == "bad_params"
    with pytest.raises(StepError) as ei2:
        bind_sql("SELECT 1", {"seed": "x"}, "mysql")
    assert ei2.value.code == "bad_params"


def test_解析失败是bad_sql():
    with pytest.raises(StepError) as ei:
        bind_sql("SELECT FROM WHERE (", {}, "mysql")
    assert ei.value.code == "bad_sql"


def test_图例由词表下发且custom单独一条():
    """🆕 P0-4：界面图例的唯一真值 = 后端词表。

    ⛔ 前端别再抄一份 kind 清单 —— 抄了之后加一条 kind，图例永远少一行且**不报错**。
    `token` 是令牌名而非 hex（hex 由前端按 `[data-theme]` 决定）。
    """
    lg = vocab.legend()
    assert len(lg["nodes"]) == len(vocab.NODE_TYPES) == 9
    assert {n["key"] for n in lg["nodes"]} == set(vocab.NODE_KEYS)
    assert len(lg["edges"]) == len(vocab.EDGE_KINDS) + 1 == 16
    custom = [e for e in lg["edges"] if e["custom"]]
    assert len(custom) == 1 and custom[0]["key"] == vocab.CUSTOM_KIND
    assert all(n["token"] for n in lg["nodes"])
    assert all(e["token"] and e["label"] for e in lg["edges"])


def test_attrs_形状不对时报错说清收到什么():
    """🔴 `attrs` 必须是字符串数组。

    事故现场（2026-11-15，界面显示 `bad_attrs`）：模型把属性写成映射
    `{"cnt": "sum"}`（词表里印着 `cnt(sum)`，被当成"要写聚合方式"）。只回一句
    "必须是字符串数组"，下一轮多半原样再写一遍 —— 所以报错要带上收到的类型与示例。
    """
    for bad in ({"cnt": "sum"}, ["cnt", None], [1]):
        raw = _happy()
        raw["produces"]["edges"][0]["attrs"] = bad
        with pytest.raises(StepError) as ei:
            parse_step(raw, known_node_ids={"phone:13600010001"})
        assert ei.value.code == "bad_attrs"
        assert "字符串数组" in ei.value.message
        assert '["cnt", "dur"]' in ei.value.message

def test_案件类型是独立节点_案件是类型与人的枢纽():
    """「近期案发率如何」曾被画成「类型—受害人」两两连线：类型名被塞进了 `case`。

    🔴 类型必须是独立节点；`case` 的 id 只能是案件号。类型不消耗跳数（它是案件属性）。
    """
    nt = vocab.node_type("case_type")
    assert nt is not None and nt.label == "案件类型" and nt.token in vocab.TOKENS
    ek = vocab.edge_kind("case_of_type")
    assert ek is not None
    assert ek.sources == frozenset({"case"}) and ek.targets == frozenset({"case_type"})
    assert ek.directed is True and ek.advances_depth is False
    assert vocab.check_edge("case_of_type", "case", "case_type") is None
    # 两种 id 前缀不同 ⇒ 同一个类型名不会被并进案件节点（⛔ 冒充 `case`）
    assert vocab.make_node_id("case", "刷单返利诈骗") == "case:刷单返利诈骗"
    assert vocab.make_node_id("case_type", "刷单返利诈骗") == "case_type:刷单返利诈骗"

