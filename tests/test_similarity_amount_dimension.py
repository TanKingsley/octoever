"""B1a：`spec v2` 第五维「涉案金额」—— 对数差衰减 + 缺数据**缺席**（⛔ 0 分）。

🔴 为什么值得测：金额是最便宜、最有判别力的一维，但两种做法都会静默做坏：
① 缺失当 0 分 —— 金额没录的案件被凭空扣掉一维，永远过不了阈值；
② 当硬门 —— 「一次大额」与「多次小额」的真串并被挡在门外。
这条用例钉的是：分数用**对数差**（10 倍差明显低、2 倍差明显高）、
缺数据时该维 `absent` 且权重在**剩余维**上重新归一、台账把 `None` 存成 `None`。
"""
from __future__ import annotations

import math
from datetime import datetime

import pytest

from octoever.entity_graph import domain_pack
from octoever.entity_graph.similarity import (
    DIMENSIONS,
    amount_score,
    pair_score,
    weights_from_pack,
)
from octoever.entity_graph.similarity_candidates import build_candidates
from octoever.utils.entity_graph_run_store import trim_similarity_payload

V2_DIMS = ("time", "space", "method", "text", "amount")
#: 与公安包 v2 声明一致：四维等比缩放 0.9 + 金额 0.10。
V2_WEIGHTS = {"time": 0.225, "space": 0.135, "method": 0.225,
              "text": 0.315, "amount": 0.10}


def _case(cid: int, *, amount: float | None = 28000, day: int = 1) -> dict:
    return {
        "case_id": cid, "case_type": 1, "district": "西湖区", "city": "杭州市",
        "street": "文一西路",
        "happen_time": datetime(2026, 3, day, 22, 0),  # noqa: DTZ001
        "amount": amount,
        "method_tokens": ("刷单", "垫付"),
        "text": "刷单垫付，对方失联",
    }


def test_amount_score_is_log_decay_not_linear() -> None:
    """同额 = 1；2 倍差 ≈ 0.74；10 倍差 ≈ 0.37 且**对称**。

    🔴 10 倍差必须显著低于 2 倍差：线性衰减在这里给 0.90 与 0.50，
    把「差一个数量级」和「差一倍」说成差不多 —— 金额是长尾分布，这不是同一个量级。
    """
    assert amount_score({"amount": 5000}, {"amount": 5000}) == pytest.approx(1.0)
    assert amount_score({"amount": 5000}, {"amount": 10000}) == pytest.approx(
        math.exp(-math.log10(2)))
    assert amount_score({"amount": 5000}, {"amount": 50000}) == pytest.approx(
        math.exp(-1.0))
    assert amount_score({"amount": 50000}, {"amount": 5000}) == pytest.approx(
        math.exp(-1.0))
    # 线性衰减的两个判据：2 倍差会掉到 0.5，10 倍差会虚高到 0.9。
    assert amount_score({"amount": 5000}, {"amount": 10000}) > 0.7
    assert amount_score({"amount": 1000}, {"amount": 10000}) < 0.45


@pytest.mark.parametrize(("left", "right"), [
    (None, 5000), (5000, None), (0, 5000), (5000, 0), (5000, -1), ("", 5000),
])
def test_amount_missing_or_non_positive_is_absent_not_zero(left, right) -> None:
    """缺 / 0 / 负数 / 非数值 ⇒ `None`（absent）。未知金额 ⛔ 当成「金额不相似」。"""
    assert amount_score({"amount": left}, {"amount": right}) is None


def test_absent_amount_is_renormalised_not_scored_zero() -> None:
    """金额缺失时，分数只在剩余四维上归一 ⇒ 四维全同的一对仍是满分。

    这是「缺失当 0」的杀招：四维全同、同一天同辖区，唯一区别是一侧没录金额。
    归一后 = 1.00；不归一（≈0.90）或把缺失当 0 分，都会被这条判据抓住。
    """
    out = pair_score(_case(1), _case(2, amount=None),
                     weights=V2_WEIGHTS, dimensions=V2_DIMS)
    assert out["dims"]["amount"] is None
    assert out["absent"] == ["amount"]
    assert out["weight_used"] == pytest.approx(0.9)
    assert out["score"] == pytest.approx(1.0)


def test_amount_dimension_contributes_like_a_soft_evidence() -> None:
    """两侧都有金额 ⇒ 该维有分并按权重进总分（软证据，不是硬门）。"""
    out = pair_score(_case(1), _case(2, amount=280000),
                     weights=V2_WEIGHTS, dimensions=V2_DIMS)
    assert out["absent"] == []
    assert out["weight_used"] == pytest.approx(1.0)
    assert out["dims"]["amount"] == pytest.approx(math.exp(-1.0))
    assert out["contribution"]["amount"] == pytest.approx(0.10 * math.exp(-1.0))
    assert out["score"] == pytest.approx(
        out["dims"]["time"] * 0.225 + out["dims"]["space"] * 0.135
        + out["dims"]["method"] * 0.225 + out["dims"]["text"] * 0.315
        + math.exp(-1.0) * 0.10)


def test_cluster_evidence_marks_missing_amount_as_absent() -> None:
    """全簇都没金额 ⇒ 依据里 `score: null` + `absent: true` + 覆盖率 0、整维不进 params 覆盖率。"""
    out = build_candidates([_case(1, amount=None), _case(2, amount=None)],
                           weights=V2_WEIGHTS, dimensions=V2_DIMS,
                           eps=0.55, min_pts=2)
    assert out["params"]["absent_dims"] == ["amount"]
    ev = {e["key"]: e for e in out["clusters"][0]["evidence"]}
    assert ev["amount"]["score"] is None
    assert ev["amount"]["contribution"] is None
    assert ev["amount"]["absent"] is True
    assert ev["amount"]["coverage"] == 0.0
    assert ev["text"]["score"] is not None      # 其他维照常


def test_cluster_evidence_reports_full_coverage_when_amount_present() -> None:
    out = build_candidates([_case(1), _case(2, amount=30000)],
                           weights=V2_WEIGHTS, dimensions=V2_DIMS,
                           eps=0.55, min_pts=2)
    assert out["params"]["absent_dims"] == []
    ev = {e["key"]: e for e in out["clusters"][0]["evidence"]}
    assert ev["amount"]["absent"] is False
    assert ev["amount"]["coverage"] == 1.0
    assert 0.0 <= ev["amount"]["score"] <= 1.0


def test_ledger_payload_keeps_absent_amount_as_null() -> None:
    """台账瘦身⛔ 把 `None` 洗成 0.0（`_num(None)` 正是那条静默失真路径）。"""
    sim = {"case_count": 2, "params": {}, "clusters": [{
        "id": "c1", "label": "x", "members": [],
        "evidence": [
            {"key": "time", "label": "案发时间", "weight": 0.225, "score": 0.8},
            {"key": "amount", "label": "涉案金额", "weight": 0.10, "score": None},
        ],
    }]}
    ev = {e["key"]: e for e in trim_similarity_payload(sim)["clusters"][0]["evidence"]}
    assert ev["amount"]["score"] is None
    assert ev["time"]["score"] == pytest.approx(0.8)


def test_police_pack_keeps_amount_and_adds_profile_dims() -> None:
    """v2 金额；v3 画像；v4 模式 eps；v5 action；v6 子类型 action 权重。"""
    spec = domain_pack.DEFAULT_PACK.similarity
    assert spec.version == "v6"
    assert spec.dimensions == ("time", "space", "method", "text", "amount",
                               "target", "actor", "action")
    assert "amount" in spec.weights
    assert set(spec.weights) == set(spec.dimensions)
    assert sum(spec.weights.values()) == pytest.approx(1.0)
    assert spec.weights["action"] == pytest.approx(0.18)
    assert spec.scenarios and spec.scenarios[0].id == "copycat"
    assert spec.scenarios[0].action_weight == pytest.approx(0.20)
    # 🔴 画像两维合计必须 < eps：画像不能单独撑过阈值（设计稿 §B1b 硬护栏）。
    assert spec.weights["target"] + spec.weights["actor"] < spec.eps
    assert spec.weights["target"] + spec.weights["actor"] < spec.eps_for("embedding")
    # v4：阈值跟文本模式走，⛔ 一个值通吃。
    assert spec.eps_for("bigram") == pytest.approx(0.70)
    assert spec.eps_for("embedding") == pytest.approx(0.80)
    assert spec.eps_for("unknown") == pytest.approx(0.70)
    w = weights_from_pack(domain_pack.DEFAULT_PACK)
    assert set(w) == set(spec.dimensions)
    assert sum(w.values()) == pytest.approx(1.0)


def test_plain_spec_stays_v1_four_dims() -> None:
    """缺省 spec 仍是 v1 四维 ⇒ 没有声明相似度的领域包/离线评估口径不变。"""
    spec = domain_pack.SimilaritySpec()
    assert spec.version == "v1"
    assert spec.dimensions == DIMENSIONS
    assert "amount" not in spec.weights


MUTATIONS = [
    ("Y1 缺数据的维不归一（等价于把它当 0 分参与加权）",
     "src/octoever/entity_graph/similarity.py",
     "        score = (raw / weight_used) if weight_used > 0 else 0.0",
     "        score = raw",
     ("tests/test_similarity_amount_dimension.py::"
      "test_absent_amount_is_renormalised_not_scored_zero")),

    ("Y2 金额衰减改成线性（差一倍 0.50、差十倍 0.90，量级被抹平）",
     "src/octoever/entity_graph/similarity.py",
     "    return math.exp(-abs(math.log10(fa / fb)) / AMOUNT_SCALE)",
     "    return min(fa, fb) / max(fa, fb)",
     ("tests/test_similarity_amount_dimension.py::"
      "test_amount_score_is_log_decay_not_linear")),

    ("Y3 金额维塞进手法维（打分换成 method Jaccard，永不缺席）",
     "src/octoever/entity_graph/similarity.py",
     '    "amount": amount_score,',
     '    "amount": method_score,',
     ("tests/test_similarity_amount_dimension.py::"
      "test_absent_amount_is_renormalised_not_scored_zero")),

    ("Y4 聚簇时把缺席维按 0 求均值（全缺变成「0 分 + 覆盖率 100%」）",
     "src/octoever/entity_graph/similarity_candidates.py",
     "    present = [float(v) for v in values if v is not None]",
     "    present = [float(v or 0.0) for v in values]",
     ("tests/test_similarity_amount_dimension.py::"
      "test_cluster_evidence_marks_missing_amount_as_absent")),

    ("Y5 台账把缺席洗成 0.0（未知 = 不相似）",
     "src/octoever/utils/entity_graph_run_store.py",
     '            "score": None if e.get("score") is None else _num(e.get("score")),',
     '            "score": _num(e.get("score")),',
     ("tests/test_similarity_amount_dimension.py::"
      "test_ledger_payload_keeps_absent_amount_as_null")),
]
