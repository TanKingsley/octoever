"""S2 四维相似度：边界、权重、硬门、包权重。纯函数，不连库。"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from octoever.entity_graph import domain_pack
from octoever.entity_graph.similarity import (
    V7_DIMENSIONS,
    case_type_key,
    eligible,
    implicit_similarity,
    method_score,
    min_coverage_for,
    normalize_weights,
    pair_score,
    space_score,
    text_score,
    time_score,
    weights_from_pack,
)
from octoever.entity_graph.similarity_features import (
    amount_bucket,
    district_of,
    extract_features,
    method_tokens,
    street_of,
    time_bucket,
)


def _case(**kw):
    base = {
        "case_id": 1, "case_type": 1, "district": "西湖区", "city": "杭州市",
        "street": "文一西路", "happen_time": datetime(2026, 3, 1, 22, 0),  # noqa: DTZ001
        "amount": 28000, "method_tokens": ("刷单", "垫付"),
        "text": "刷单垫付",
    }
    base.update(kw)
    return base


def test_weights_are_validated_and_normalized() -> None:
    w = normalize_weights({"time": 1, "space": 1, "method": 1, "text": 1})
    assert w == {"time": 0.25, "space": 0.25, "method": 0.25, "text": 0.25}
    with pytest.raises(ValueError):
        normalize_weights({"time": 1})
    with pytest.raises(ValueError):
        normalize_weights({"time": 1, "space": 1, "method": 1, "text": 1, "x": 1})
    with pytest.raises(ValueError):
        normalize_weights({"time": -1, "space": 1, "method": 1, "text": 1})
    with pytest.raises(ValueError):
        normalize_weights({"time": 0, "space": 0, "method": 0, "text": 0})


def test_time_score_hits_one_and_decays() -> None:
    a = _case()
    assert time_score(a, _case()) == 1.0
    near = _case(happen_time=a["happen_time"] + timedelta(days=2))
    far = _case(happen_time=a["happen_time"] + timedelta(days=30))
    assert 0 < time_score(a, far) < time_score(a, near) < 1
    assert time_score(a, _case(happen_time=None)) == 0.0


def test_space_score_district_city_empty() -> None:
    a = _case()
    assert space_score(a, _case()) == 1.0
    assert space_score(a, _case(district="上城区")) == 0.5
    assert space_score(a, _case(district="上城区", city="")) == 0.0
    assert space_score(a, _case(district="", city="")) == 0.0


def test_method_score_jaccard_and_empty_cases() -> None:
    assert method_score(_case(), _case()) == 1.0
    assert method_score(_case(), _case(method_tokens=("客服",))) == 0.0
    assert method_score(_case(method_tokens=()), _case(method_tokens=())) == 0.5
    assert method_score(_case(method_tokens=()), _case()) == 0.0


def test_method_score_blends_separate_implicit_features() -> None:
    """结构化 0.3 + 隐性 0.7；缺失 key 只跳过，⛔ 按 0 分。"""
    a = _case(implicit_features={"case_l3": "电信网络诈骗", "channel": "电话"})
    b = _case(case_id=2, implicit_features={"case_l3": "电信网络诈骗",
                                            "channel": "短信"})
    # structured=1.0；implicit=(1+0)/2=0.5 ⇒ .3*1 + .7*.5 = .65
    assert method_score(a, b) == pytest.approx(0.65)
    # 一侧缺 channel ⇒ 只比较共同且有值的 script，⛔ 不拿缺失当 0。
    c = _case(case_id=3, implicit_features={"case_l3": "电信网络诈骗"})
    assert implicit_similarity(a, c)[0] == pytest.approx(1.0)
    assert method_score(a, c) == pytest.approx(1.0)
    # 没有共同 key ⇒ 不上权，保持结构化分。
    d = _case(case_id=4, implicit_features={"tool": "屏幕共享"})
    assert method_score(a, d) == pytest.approx(1.0)
    # 两边结构化词都空 ⇒ 隐性分兜底。
    e = _case(method_tokens=(), implicit_features={"case_l3": "电信网络诈骗"})
    f = _case(case_id=5, method_tokens=(), implicit_features={
        "case_l3": "电信网络诈骗"})
    assert method_score(e, f) == pytest.approx(1.0)


def test_text_score_embedding_and_explicit_bigram_fallback() -> None:
    a = _case(text_vector=[1.0, 0.0])
    assert text_score(a, _case(text_vector=[1.0, 0.0])) == (1.0, "embedding")
    assert text_score(a, _case(text_vector=[0.0, 1.0])) == (0.0, "embedding")
    score, mode = text_score(_case(), _case())
    assert mode == "bigram"
    assert 0.0 <= score <= 1.0


def test_pair_score_is_bounded_and_contributions_sum() -> None:
    a = _case(text_vector=[1.0, 1.0])
    b = _case(case_id=2, text_vector=[1.0, 1.0],
              happen_time=a["happen_time"] + timedelta(days=1))
    out = pair_score(a, b)
    assert 0.0 <= out["score"] <= 1.0
    assert abs(sum(out["contribution"].values()) - out["score"]) < 1e-9
    assert set(out["dims"]) == {"time", "space", "method", "text"}
    assert out["same_street"] is True
    assert out["shared_terms"] == ["刷单", "垫付"]
    assert out["text_mode"] == "embedding"


def test_eligible_hard_gate() -> None:
    a = _case()
    assert eligible(a, _case(case_id=2)) is True
    assert eligible(a, _case(case_id=2, case_type=2)) is False
    assert eligible(a, _case(case_id=2, district="上城区")) is False
    assert eligible(a, _case(case_id=2,
                             happen_time=a["happen_time"] + timedelta(days=181))) is False
    assert eligible(a, _case(case_id=2, happen_time=None)) is False
    assert eligible(a, _case(case_id=1)) is False


def test_type_gate_defaults_to_raw_type_without_taxonomy() -> None:
    """缺分层字段 ⇒ `same_raw` 与原精确匹配逐字节一致；路径⛔ 不应生效。"""
    a = _case(case_id=1, taxonomy_path="刑事/诈骗/刷单返利/虚假兼职")
    b = _case(case_id=2, case_type=2,
              taxonomy_path="刑事/诈骗/刷单返利/虚假兼职")
    assert eligible(a, b) is False
    assert case_type_key(a, "same_raw") == ("exact", 1)
    # 非法/未知模式一律回退 same_raw（⛔ 静默放宽）
    assert case_type_key(a, "bogus") == case_type_key(a, "same_raw")


def test_type_gate_taxonomy_levels() -> None:
    a = _case(case_id=1, case_type=11,
              taxonomy_path="刑事/诈骗/刷单返利/虚假兼职",
              taxonomy_level=4, behavior_key="bk-fake-parttime",
              linkable=True)
    b = _case(case_id=2, case_type=12,
              taxonomy_path="刑事/诈骗/刷单返利/刷单返利",
              taxonomy_level=4, behavior_key="bk-fake-parttime",
              linkable=True)
    c = _case(case_id=3, case_type=13,
              taxonomy_path="刑事/诈骗/扒窃/公交扒窃",
              taxonomy_level=4, behavior_key="bk-pickpocket",
              linkable=True)
    # 同叶子行为键 ⇒ 跨原始类型可连；同子类下不同叶子 ⛔ 不可连。
    assert eligible(a, b, type_gate_mode="same_leaf") is True
    assert eligible(a, c, type_gate_mode="same_leaf") is False
    # 跨度：同子类(前 3 段) / 同大类(前 2 段) / 同域(前 1 段)
    d = _case(case_id=4, case_type=14,
              taxonomy_path="刑事/诈骗/刷单返利/其他",
              behavior_key="bk-other", linkable=True)
    assert eligible(a, d, type_gate_mode="same_subcategory") is True
    assert eligible(a, c, type_gate_mode="same_subcategory") is False
    assert eligible(a, c, type_gate_mode="same_category") is True
    assert eligible(a, c, type_gate_mode="same_domain") is True
    e = _case(case_id=5, case_type=15,
              taxonomy_path="行政/治安/扰乱秩序/其他")
    assert eligible(a, e, type_gate_mode="same_domain") is False
    assert eligible(a, e, type_gate_mode="any") is True


def test_type_gate_rejects_unlinkable_and_falls_back_exact() -> None:
    a = _case(case_id=1, case_type=21, behavior_key="bk-admin-other",
              taxonomy_path="行政/治安/其他/其他", linkable=False)
    b = _case(case_id=2, case_type=22, behavior_key="bk-admin-other",
              taxonomy_path="行政/治安/其他/其他", linkable=False)
    assert eligible(a, b, type_gate_mode="same_leaf") is False
    # 未映射案件 ⇒ 原始类型精确匹配；🔴 分层模式⛔ 回落 B1 `type_key`。
    u1 = _case(case_id=3, case_type=31, type_key="semantic-g1")
    u2 = _case(case_id=4, case_type=31, type_key="semantic-g1")
    u3 = _case(case_id=5, case_type=32, type_key="semantic-g1")
    assert eligible(u1, u2, type_gate_mode="same_raw") is True
    assert eligible(u1, u3, type_gate_mode="same_raw") is True, \
        "same_raw 仍按 B1 语义组合并（存量 v6 行为）"
    assert eligible(u1, u2, type_gate_mode="same_leaf") is True, \
        "同原始类型的未映射案件仍可精确匹配"
    assert eligible(u1, u3, type_gate_mode="same_leaf") is False, \
        "分层门把未映射的跨原始类型借 type_key 合并了"
    # 一有一无 ⇒ 键空间不同，⛔ 配对（⛔ 拿未映射案件硬蹭已映射叶子）。
    assert eligible(a, _case(case_id=6, case_type=21,
                             behavior_key="bk-admin-other",
                             taxonomy_path="行政/治安/其他/其他",
                             linkable=True),
                    type_gate_mode="same_leaf") is False


def test_transition_gate_is_directed_by_time() -> None:
    """有向转换：按**时间先后**取 from→to；反向未配置 ⇒ 拒绝；同叶不需配置。"""
    a = _case(case_id=1, behavior_key="bk_a", linkable=True)
    b = _case(case_id=2, behavior_key="bk_b", linkable=True,
              happen_time=datetime(2026, 3, 2, 22, 0))  # noqa: DTZ001
    ok = {"bk_a": ("bk_b",)}
    assert eligible(a, b, type_gate_mode="transition", transitions=ok) is True
    # 方向按时间，不按参数顺序：b 在后，仍是 bk_a → bk_b。
    assert eligible(b, a, type_gate_mode="transition", transitions=ok) is True
    reverse = {"bk_b": ("bk_a",)}
    assert eligible(a, b, type_gate_mode="transition",
                    transitions=reverse) is False
    same = _case(case_id=3, behavior_key="bk_a", linkable=True,
                 happen_time=datetime(2026, 3, 2, 22, 0))  # noqa: DTZ001
    assert eligible(a, same, type_gate_mode="transition") is True
    # 任一侧缺 behavior_key ⇒ 原始类型精确匹配。
    u1 = _case(case_id=4, case_type=77, linkable=True)
    u2 = _case(case_id=5, case_type=77, linkable=True,
               happen_time=datetime(2026, 3, 2, 22, 0))  # noqa: DTZ001
    u3 = _case(case_id=6, case_type=78, linkable=True,
               happen_time=datetime(2026, 3, 2, 22, 0))  # noqa: DTZ001
    assert eligible(u1, u2, type_gate_mode="transition") is True
    assert eligible(u1, u3, type_gate_mode="transition") is False
    assert eligible(u1, b, type_gate_mode="transition") is False


def test_transition_build_candidates_pools_unmapped_cases() -> None:
    """有向转换不是等价关系 ⇒ 预分组必须放同一池，否则配置的转换永远配不上。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, behavior_key="bk_a", linkable=True)
    b = _case(case_id=2, behavior_key="bk_b", linkable=True,
              happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    out = build_candidates([a, b], eps=0.3, type_gate_mode="transition",
                           transitions={"bk_a": ("bk_b",)})
    assert out["edge_count"] >= 1 and out["clusters"], \
        "transition 模式预分组把可转换对子丢掉了"
    blocked = build_candidates([a, b], eps=0.3, type_gate_mode="transition",
                               transitions={"bk_b": ("bk_a",)})
    assert blocked["edge_count"] == 0


def test_attach_taxonomy_only_approved_rows(monkeypatch) -> None:
    """只认 approved 治理行；未映射案件⛔ 贴空键（否则精确匹配会被悄悄放宽）。"""
    from octoever.entity_graph import similarity_run
    from octoever.utils import case_type_governance_store as gov

    rows = [{
        "raw_code": "101", "taxonomy_id": "ct_abc",
        "taxonomy_path": "刑事/诈骗/刷单返利/虚假兼职", "taxonomy_level": 4,
        "behavior_key": "bk-fake", "linkable": True,
    }]
    monkeypatch.setattr(gov, "approved_rows", lambda *_a, **_k: rows)
    monkeypatch.setattr(gov, "governance_version", lambda *_a, **_k: "v-test")
    monkeypatch.setattr(gov, "coverage", lambda *_a, **_k: {"case_coverage": 0.9})
    from octoever.utils import case_type_override_store as overrides
    monkeypatch.setattr(overrides, "for_cases", lambda *_a, **_k: {})
    cases = [{"case_id": 1, "case_type": 101},
             {"case_id": 2, "case_type": 999}]
    info = similarity_run._attach_taxonomy(cases, "t1", "d1", with_linkable=True)
    assert info["used"] == 1 and info["version"] == "v-test"
    assert info["coverage"] == 0.9
    assert cases[0]["taxonomy_id"] == "ct_abc"
    assert cases[0]["behavior_key"] == "bk-fake"
    assert cases[0]["linkable"] is True
    assert "behavior_key" not in cases[1] and "linkable" not in cases[1]
    # 未映射 + 已映射在分层门里是两把键，⛔ 硬蹭。
    mapped, unmapped = cases
    assert case_type_key(mapped, "same_leaf") != case_type_key(unmapped, "same_leaf")


def test_attach_taxonomy_prefers_case_override(monkeypatch) -> None:
    """单案覆盖优先于按 raw_code 的 approved 映射（一个码里混不同案件）。"""
    from octoever.entity_graph import similarity_run
    from octoever.utils import case_type_governance_store as gov
    from octoever.utils import case_type_override_store as overrides

    rows = [{"raw_code": "101", "taxonomy_id": "ct_code",
             "taxonomy_path": "刑事/诈骗/刷单返利/虚假兼职",
             "taxonomy_level": 4, "behavior_key": "bk-code",
             "linkable": True}]
    monkeypatch.setattr(gov, "approved_rows", lambda *_a, **_k: rows)
    monkeypatch.setattr(gov, "governance_version", lambda *_a, **_k: "v-test")
    monkeypatch.setattr(gov, "coverage", lambda *_a, **_k: {"case_coverage": 0.9})
    monkeypatch.setattr(overrides, "for_cases", lambda *_a, **_k: {
        "2": {"case_id": "2", "taxonomy_id": "ct_override",
              "taxonomy_path": "刑事/诈骗/冒充熟人/冒充亲友",
              "taxonomy_level": 4, "behavior_key": "bk-override",
              "linkable": False}})
    cases = [{"case_id": 1, "case_type": 101},
             {"case_id": 2, "case_type": 101}]
    info = similarity_run._attach_taxonomy(cases, "t1", "d1", with_linkable=True)
    assert cases[0]["taxonomy_id"] == "ct_code"
    assert cases[1]["taxonomy_id"] == "ct_override"
    assert cases[1]["behavior_key"] == "bk-override"
    assert cases[1]["linkable"] is False
    assert info["overrides"] == 1
    # same_raw 也必须把单案覆盖从原码候选池拆出去，否则纠正只影响显示。
    assert case_type_key(cases[1], "same_raw") == ("override", "ct_override")
    assert case_type_key(cases[0], "same_raw") == ("exact", 101)


def test_type_gate_coverage_threshold_falls_back_to_raw() -> None:
    """分层门覆盖率不足 ⇒ 回退 `same_raw` 并剥掉 taxonomy 字段（⛔ 半套口径）。"""
    from octoever.entity_graph.domain_pack import SimilaritySpec
    from octoever.entity_graph.similarity_run import _apply_type_gate_coverage

    spec = SimilaritySpec(type_gate_mode="same_leaf")
    cases = [{"case_id": 1, "case_type": 1, "behavior_key": "bk",
              "taxonomy_path": "刑事/诈骗/刷单返利/虚假兼职", "linkable": True}]
    out, why = _apply_type_gate_coverage(spec, cases, {"coverage": 0.5})
    assert why == "coverage"
    assert out.type_gate_mode == "same_raw"
    assert "behavior_key" not in cases[0] and "linkable" not in cases[0]
    spec2 = SimilaritySpec(type_gate_mode="same_leaf")
    out2, why2 = _apply_type_gate_coverage(
        spec2, [{"case_id": 1}], {"coverage": 0.9})
    assert why2 == "" and out2.type_gate_mode == "same_leaf"
    # 默认门与 any 不受覆盖率影响。
    raw = SimilaritySpec(type_gate_mode="same_raw")
    assert _apply_type_gate_coverage(raw, [], {"coverage": 0}) == (raw, "")


def test_build_candidates_pregroups_by_the_same_gate() -> None:
    """预分组与 `eligible()` 必须同一把键；不同则候选对在配对阶段被静默丢掉。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, case_type=41, behavior_key="bk-x",
              taxonomy_path="刑事/诈骗/刷单返利/虚假兼职", linkable=True)
    b = _case(case_id=2, case_type=42, behavior_key="bk-x",
              taxonomy_path="刑事/诈骗/刷单返利/刷单返利", linkable=True,
              happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    loose = build_candidates([a, b], eps=0.3, type_gate_mode="same_leaf")
    assert loose["edge_count"] >= 1 and loose["clusters"], \
        "同 behavior_key 在 same_leaf 下应能进同一候选池"
    strict = build_candidates([a, b], eps=0.3)
    assert strict["clusters"] == [] and strict["edge_count"] == 0


def test_scenario_matches_taxonomy_before_legacy_codes() -> None:
    """场景包按档位匹配：精确叶 → 行为键 → 层级 → 旧 scene/case 码。

    🔴 旧 `scene_type` 包不能抢在精确 taxonomy 包前面（否则权重静默用错）。
    """
    from octoever.entity_graph.domain_pack import ScenarioSpec, SimilaritySpec

    spec = SimilaritySpec(scenarios=(
        ScenarioSpec(id="legacy", label="旧码", scene_types=(9,),
                     action_weight=0.2),
        ScenarioSpec(id="tax", label="叶", taxonomy_ids=("ct_a",)),
        ScenarioSpec(id="behavior", label="行为", behavior_keys=("bk_a",)),
        ScenarioSpec(id="level", label="层级", levels=(3,)),
    ))
    assert spec.scenario_key({"taxonomy_id": "ct_a", "behavior_key": "bk_a",
                              "taxonomy_level": 3, "scene_type": 9}) == "tax"
    assert spec.scenario_key({"behavior_key": "bk_a", "taxonomy_level": 3,
                              "scene_type": 9}) == "behavior"
    assert spec.scenario_key({"taxonomy_level": 3, "scene_type": 9}) == "level"
    assert spec.scenario_key({"scene_type": 9}) == "legacy"
    assert spec.scenario_key({"case_type": 1}) == "default"


def test_scenario_extends_inherits_then_industry_default() -> None:
    """子场景只覆盖差异：权重/action 缺失向上继承，最终回落行业包默认。

    🔴 环引用必须截断，⛔ 递归爆栈；继承链上最近的非空值生效。
    """
    from octoever.entity_graph.domain_pack import ScenarioSpec, SimilaritySpec

    base_weights = {"time": 0.5, "space": 0.5}
    parent = ScenarioSpec(id="parent", label="父",
                          weights={"time": 0.9, "space": 0.1})
    child = ScenarioSpec(id="child", label="子", taxonomy_ids=("ct_c",),
                         extends="parent")
    spec = SimilaritySpec(weights=base_weights, scenarios=(parent, child))
    assert spec.weights_for({"taxonomy_id": "ct_c"}) == parent.weights
    # 子场景自己的整组权重优先。
    own = ScenarioSpec(id="own", label="自有", taxonomy_ids=("ct_o",),
                       extends="parent", weights={"time": 0.2, "space": 0.8})
    spec2 = SimilaritySpec(weights=base_weights, scenarios=(parent, own))
    assert spec2.weights_for({"taxonomy_id": "ct_o"}) == own.weights
    # 都不命中 ⇒ 行业包默认。
    assert spec2.weights_for({}) == base_weights
    # 环引用：a → b → a，取到第一个非空 action 即停，⛔ 挂死。
    a = ScenarioSpec(id="a", label="a", taxonomy_ids=("ct_a",), extends="b",
                     action_weight=0.4)
    b = ScenarioSpec(id="b", label="b", extends="a")
    spec3 = SimilaritySpec(weights={"time": 0.5, "space": 0.3, "action": 0.2},
                           scenarios=(a, b))
    weighted = spec3.weights_for({"taxonomy_id": "ct_a"})
    assert abs(weighted["action"] - 0.4) < 1e-9
    assert abs(sum(weighted.values()) - 1.0) < 1e-9


def test_escape_exempts_time_space_but_not_type_or_linkable() -> None:
    a = _case(case_id=1, identifiers={"phone": ("h1",)})
    b = _case(case_id=2, district="上城区", identifiers={"phone": ("h1",)},
              happen_time=datetime(2026, 9, 20, 22, 0))  # noqa: DTZ001
    assert eligible(a, b) is False
    assert eligible(a, b, escaped=True) is True
    # 类型门/ linkable 不在豁免范围内。
    assert eligible(a, _case(case_id=3, case_type=2, identifiers={
        "phone": ("h1",)}), escaped=True) is False
    assert eligible(a, _case(case_id=4, linkable=False,
                             identifiers={"phone": ("h1",)}),
                    escaped=True) is False


def test_escape_build_candidates_zeroes_mapped_slot() -> None:
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, identifiers={"phone": ("h1",)})
    b = _case(case_id=2, district="上城区", identifiers={"phone": ("h1",)},
              happen_time=datetime(2026, 9, 20, 22, 0))  # noqa: DTZ001
    strict = build_candidates([a, b], eps=0.3)
    assert strict["edge_count"] == 0
    out = build_candidates([a, b], eps=0.3, escape_enabled=True,
                           escape_identifiers={"phone": "space"})
    assert out["edge_count"] == 1
    edge = out["edges"][0]
    assert edge["escaped"] is True and edge["escape_kinds"] == ["phone"]
    # 当前维度不消费标识 ⇒ 不归零，避免无故删掉无关证据。
    assert edge["zeroed_dimensions"] == []
    assert out["escape"] == {"enabled": True, "escaped_edges": 1,
                             "kinds": {"phone": 1}}
    # 没声明映射 ⇒ 不豁免；⛔ 任意共享字段都放行。
    off = build_candidates([a, b], eps=0.3, escape_enabled=True,
                           escape_identifiers={})
    assert off["edge_count"] == 0


def test_pair_score_zero_dimension_renormalizes() -> None:
    a = _case(case_id=1)
    b = _case(case_id=2, district="上城区")
    base = pair_score(a, b, weights={"time": 1, "space": 1, "method": 1,
                                     "text": 1})
    # 同市不同区 ⇒ space 0.5（只有城市也缺才是 0）。
    assert base["dims"]["space"] == 0.5
    assert base["score"] == 0.875
    zeroed = pair_score(a, b, weights={"time": 1, "space": 1, "method": 1,
                                       "text": 1}, zero_dimensions=("space",))
    assert zeroed["contribution"]["space"] == 0.0
    assert zeroed["score"] == 1.0, "归零后应由剩余维重归一，⛔ 把 0 当缺失"


def test_v7_five_slots_aggregate_sub_signals() -> None:
    """五槽位：手法=词+动作，时空=时间+空间；文本/动作⛔ 再独立成维。"""
    w = {dim: 1.0 for dim in V7_DIMENSIONS}
    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 22, 0))  # noqa: DTZ001
    out = pair_score(a, b, weights=w, dimensions=V7_DIMENSIONS)
    assert set(out["dims"]) == set(V7_DIMENSIONS)
    # 无动作码 ⇒ 手法槽只剩手法词（不是把 action 当 0 分）。
    assert out["dims"]["method"] == method_score(a, b)
    assert out["dims"]["property"] == 1.0
    expected_st = (time_score(a, b) + space_score(a, b)) / 2
    assert abs(out["dims"]["spacetime"] - expected_st) < 1e-9
    # _case 没有受害人/角色特征 ⇒ 两个画像槽 absent。
    assert out["dims"]["target"] is None and out["dims"]["actor"] is None
    assert out["coverage"] == 0.6  # 3/5
    assert out["min_coverage"] == 0.6
    assert out["comparable"] is True
    # 🔴 五槽位⛔ 与旧维混用（会选错打分表）。
    with pytest.raises(ValueError, match="不能与旧维度混用"):
        pair_score(a, b, dimensions=("method", "spacetime", "text"),
                   weights={"method": 1, "spacetime": 1, "text": 1})


def test_v7_generic_method_term_cannot_alone_merge_cases() -> None:
    """「银行卡」这种泛词不能单独把不同案件拉成一簇（冒充熟人 vs 卖卡跑分）。"""
    from octoever.entity_graph.similarity import method_slot_score

    a = _case(case_id=1, method_tokens=("银行卡",))
    b = _case(case_id=2, method_tokens=("银行卡",))
    # 没有隐性/动作证据 ⇒ 手法槽直接 absent，⛔ 用泛词 1.0 顶上。
    assert method_slot_score(a, b) is None
    # 有任一非泛词共同命中 ⇒ 正常手法 Jaccard
    c = _case(case_id=3, method_tokens=("银行卡", "刷单"))
    d = _case(case_id=4, method_tokens=("银行卡", "刷单"))
    assert method_slot_score(c, d) == pytest.approx(1.0)


def test_cluster_member_gets_edge_to_cluster_without_center_edge() -> None:
    """成员经其他成员连入簇时，和簇心没边，但仍要给出簇内最强边。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    cases = [_case(case_id=i, case_type=1) for i in (1, 2, 3, 4)]
    edges = [
        {"from": 1, "to": 2, "score": 0.9, "dims": {"method": 0.9}},
        {"from": 2, "to": 3, "score": 0.8, "dims": {"method": 0.8}},
        {"from": 3, "to": 4, "score": 0.7, "dims": {"method": 0.7}},
    ]
    c = build_candidates(cases, edges_override=edges,
                         type_gate_mode="same_raw")["clusters"][0]
    by_id = {m["case_id"]: m for m in c["members"]}
    assert by_id[4]["edge_to_center"] == 0.0
    assert by_id[4]["edge_to_cluster"] == pytest.approx(0.7)


def test_same_raw_cluster_flags_type_purity_violation() -> None:
    """`same_raw` 下簇里出现多个 case_type = 门/预分组漏了，必须标 False。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, case_type=1)
    b = _case(case_id=2, case_type=2)
    edge = {"from": 1, "to": 2, "score": 0.9, "dims": {"method": 1.0}}
    bad = build_candidates([a, b], edges_override=[edge],
                           type_gate_mode="same_raw")["clusters"][0]
    assert bad["case_types"] == [1, 2]
    assert bad["type_purity"] is False

    c = _case(case_id=3, case_type=1)
    good = build_candidates([a, c], edges_override=[{**edge, "to": 3}],
                            type_gate_mode="same_raw")["clusters"][0]
    assert good["type_purity"] is True


def test_method_phrases_are_verb_object_not_single_nouns() -> None:
    from octoever.entity_graph.similarity_features import method_phrases

    hits = method_phrases("对方让其下载APP、开启屏幕共享并缴纳解冻费。")
    assert "下载APP" in hits
    assert "开启屏幕共享" in hits
    assert "缴纳解冻费" in hits


def test_v7_method_slot_prioritizes_phrases() -> None:
    from octoever.entity_graph.similarity import method_slot_score

    a = _case(case_id=1, method_tokens=(), method_phrases=("提供银行卡",))
    b = _case(case_id=2, method_tokens=(), method_phrases=("提供银行卡",))
    assert method_slot_score(a, b) == pytest.approx(1.0)
    c = _case(case_id=3, method_tokens=(), method_phrases=("冒充客服退款",))
    assert method_slot_score(a, c) == pytest.approx(0.0)


def test_v7_text_guard_vetoes_dissimilar_narratives() -> None:
    """v7 不算 text 权重，但正文明显不同时不能靠剩余维硬凑成边。"""
    w = {dim: 1.0 for dim in V7_DIMENSIONS}
    a = _case(case_id=1, text="冒充老同学亲戚借钱，对方称银行卡被冻结")
    b = _case(case_id=2, text="高价收购银行卡电话卡，提供账户跑分赚佣金")
    out = pair_score(a, b, weights=w, dimensions=V7_DIMENSIONS,
                     text_guard=True, text_guard_min=0.55)
    assert out["text_guard_ok"] is False
    assert out["comparable"] is False
    assert 0.0 <= out["text_guard_score"] < 0.55

    same = pair_score(a, _case(case_id=3, text=a["text"]), weights=w,
                      dimensions=V7_DIMENSIONS, text_guard=True,
                      text_guard_min=0.55)
    assert same["text_guard_ok"] is True
    # 一侧没有正文 ⇒ 不否决（缺数据 ≠ 不相似）
    blank = pair_score(a, _case(case_id=4, text=""), weights=w,
                       dimensions=V7_DIMENSIONS, text_guard=True,
                       text_guard_min=0.55)
    assert blank["text_guard_ok"] is None
    assert blank["comparable"] is True


def test_v7_text_guard_skips_edges_in_build_candidates() -> None:
    from octoever.entity_graph.similarity_candidates import build_candidates

    w = {dim: 1.0 for dim in V7_DIMENSIONS}
    a = _case(case_id=1, text="冒充老同学亲戚借钱，对方称银行卡被冻结")
    b = _case(case_id=2, text="高价收购银行卡电话卡，提供账户跑分赚佣金")
    out = build_candidates([a, b], weights=w, dimensions=V7_DIMENSIONS,
                           eps=0.1, text_guard=True, text_guard_min=0.55)
    assert out["clusters"] == []


def test_v7_pair_score_wires_actor_slot_to_individual_features() -> None:
    """v7 的 `actor` 槽必须走 `actor_slot_score`，⛔ 退回 v6 的角色集合。"""
    profile = {
        "birth": ("1988-01-01", "1992-06-01"),
        "gender": (1, 1),
        "prior_record": (0, 1),
        "native_place": ("福建省安溪县",),
        "occupation": ("无业", "务工"),
        "industry": ("电信网络",),
        "work_status": ("无业",),
        "family_status": ("已婚有子女",),
    }
    a = _case(case_id=1, suspect_count=4, suspect_profile=profile,
              suspect_roles=("引流",))
    b = _case(case_id=2, suspect_count=4, suspect_profile=profile,
              suspect_roles=("卡农",))
    out = pair_score(a, b, weights={d: 1.0 for d in V7_DIMENSIONS},
                     dimensions=V7_DIMENSIONS)
    assert out["dims"]["actor"] == 1.0


def test_v7_implicit_features_feed_target_and_property_slots() -> None:
    """文本抽取的目标偏好/金额节奏进 v7 槽位；任一侧缺 ⇒ 该子信号 absent。"""
    w = {dim: 1.0 for dim in V7_DIMENSIONS}
    a = _case(case_id=1, implicit_features={"target": "老年人",
                                           "rhythm": "小额试探"})
    b = _case(case_id=2, implicit_features={"target": "老年人",
                                           "rhythm": "一次大额"},
              happen_time=datetime(2026, 3, 2, 22, 0))  # noqa: DTZ001
    out = pair_score(a, b, weights=w, dimensions=V7_DIMENSIONS)
    # `_case` 无受害人画像 ⇒ profile absent；只剩枚举匹配。
    assert out["dims"]["target"] == 1.0
    # 金额都 28000 ⇒ amount 1.0；节奏不同 ⇒ 0.0 ⇒ 均值 0.5。
    assert out["dims"]["property"] == 0.5
    c = _case(case_id=3, happen_time=datetime(2026, 3, 2, 22, 0))  # noqa: DTZ001
    out2 = pair_score(a, c, weights=w, dimensions=V7_DIMENSIONS)
    assert out2["dims"]["target"] is None, "缺一侧枚举必须 absent，⛔ 当 0 分"
    assert out2["dims"]["property"] == 1.0  # 只剩金额子信号


def test_v7_min_coverage_blocks_thin_pairs() -> None:
    """参与维不足门槛 ⇒ 不可比；⛔ 靠剩余维重归一凑出一条边。"""
    w = {dim: 1.0 for dim in V7_DIMENSIONS}
    a = _case(case_id=1, happen_time=None, district="", city="",
              amount=None)
    b = _case(case_id=2, happen_time=None, district="", city="",
              amount=None)
    out = pair_score(a, b, weights=w, dimensions=V7_DIMENSIONS,
                     enforce_min_coverage=True)
    # 只剩手法槽（时空子信号全缺，画像/财物缺）。
    assert out["dims"]["spacetime"] is None
    assert out["coverage"] == 0.2
    assert out["comparable"] is False
    # 不开启时 v6 语义：仍可比。
    assert pair_score(a, b, weights=w, dimensions=V7_DIMENSIONS)[
        "comparable"] is True
    assert min_coverage_for(V7_DIMENSIONS) == 0.6
    assert min_coverage_for(("time", "space", "method", "text")) == 0.5


def test_v7_build_candidates_skips_incomparable_pairs() -> None:
    from octoever.entity_graph.similarity_candidates import build_candidates

    w = {dim: 1.0 for dim in V7_DIMENSIONS}
    a = _case(case_id=1, amount=None)
    b = _case(case_id=2, amount=None,
              happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    strict = build_candidates(
        [a, b], weights=w, eps=0.3, dimensions=V7_DIMENSIONS,
        enforce_min_coverage=True)
    assert strict["edge_count"] == 0 and strict["clusters"] == []
    loose = build_candidates(
        [a, b], weights=w, eps=0.3, dimensions=V7_DIMENSIONS,
        enforce_min_coverage=False)
    assert loose["edge_count"] >= 1 and loose["clusters"], \
        "关掉门槛时 v7 五槽位仍应能聚出簇"


def test_cluster_longest_chain_and_cohesion_flag() -> None:
    """输出侧只标记：5 节点链直径 4 > 3 ⇒ `cohesion_ok=False`，⛔ 静默拆簇。"""
    from octoever.entity_graph.similarity_candidates import (
        CLUSTER_MAX_CHAIN,
        build_candidates,
        longest_chain,
    )

    nodes = [1, 2, 3, 4, 5]
    path = [{"from": nodes[i], "to": nodes[i + 1]} for i in range(len(nodes) - 1)]
    assert longest_chain(nodes, path) == 4
    assert CLUSTER_MAX_CHAIN == 3
    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    cluster = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert cluster["longest_chain"] == 1
    assert cluster["cohesion_ok"] is True


def test_spec_fingerprint_locks_calibration_only() -> None:
    """同版本改权重/维度/eps ⇒ 指纹变；运行时门控（时间窗/类型门）不算口径。"""
    from octoever.entity_graph.domain_pack import SimilaritySpec

    base = SimilaritySpec(
        version="v6", dimensions=("time", "space", "method", "text"),
        weights={"time": 0.2, "space": 0.2, "method": 0.3, "text": 0.3})
    fp = base.fingerprint()
    assert fp == base.fingerprint() and len(fp) == 16
    assert base.__class__(**{**base.__dict__, "version": "v7"}).fingerprint() != fp
    assert base.__class__(**{**base.__dict__, "eps_bigram": 0.71}).fingerprint() != fp
    assert base.__class__(**{
        **base.__dict__,
        "weights": {"time": 0.25, "space": 0.25, "method": 0.25, "text": 0.25},
    }).fingerprint() != fp
    # 运行时门控不参与 fingerprint（否则改时间窗会被误报成口径漂移）。
    assert base.__class__(**{**base.__dict__, "max_days": 1}).fingerprint() == fp
    assert base.__class__(**{
        **base.__dict__, "type_gate_mode": "same_leaf"}).fingerprint() == fp


def test_spec_version_conflict_detection() -> None:
    from octoever.entity_graph.similarity_mine import spec_version_conflict

    prev = {"payload": {"params": {"spec_version": "v6",
                                   "spec_fingerprint": "aaaa"}}}
    cur = {"params": {"spec_version": "v6", "spec_fingerprint": "bbbb"}}
    assert spec_version_conflict(prev, cur) is True
    same = {"params": {"spec_version": "v6", "spec_fingerprint": "aaaa"}}
    assert spec_version_conflict(prev, same) is False
    newer = {"params": {"spec_version": "v7", "spec_fingerprint": "bbbb"}}
    assert spec_version_conflict(prev, newer) is False
    # 旧快照没有指纹 ⇒ 不下结论。
    legacy = {"payload": {"params": {"spec_version": "v6"}}}
    assert spec_version_conflict(legacy, cur) is False
    assert spec_version_conflict(None, cur) is False


def test_weights_come_from_domain_pack() -> None:
    pack = domain_pack.get_pack("public-security")
    spec = pack.similarity
    # 🔴 权重必须按 **spec 声明的维度**校验（v2 起五键）：默认四维会直接报「多」。
    assert weights_from_pack(pack) == normalize_weights(
        spec.weights, dimensions=spec.dimensions)
    custom = domain_pack.DomainPack(
        pack_id="custom", label="自定义", version="0",
        nodes=domain_pack.DEFAULT_PACK.nodes,
        edges=domain_pack.DEFAULT_PACK.edges,
        similarity=domain_pack.SimilaritySpec(
            weights={"time": 1, "space": 0, "method": 0, "text": 0}),
    )
    assert weights_from_pack(custom) == {"time": 1.0, "space": 0.0,
                                         "method": 0.0, "text": 0.0}


def test_feature_extraction_parses_address_time_amount_terms() -> None:
    row = {
        "case_id": "950100", "case_type": 1,
        "crime_address": "浙江省杭州市西湖区文一西路12号",
        "happen_time": "2026-03-02 22:10:00",
        "total_loss_money": 28000,
        "report_content": "刷单任务APP垫付后提现失败",
    }
    f = extract_features(row)
    assert f["case_id"] == 950100
    assert f["district"] == "西湖区"
    assert f["street"] == "文一西路"
    assert f["city"] == "杭州市"
    assert f["time_bucket"] == "深夜"
    assert f["amount_bucket"] == "1-5万"
    assert set(f["method_tokens"]) >= {"刷单", "任务APP", "垫付", "提现失败"}
    assert district_of("浙江省杭州市上城区延安路1号") == "上城区"
    assert street_of("浙江省杭州市西湖区文一西路12号", "西湖区") == "文一西路"
    assert amount_bucket(5000) == "1万以下"
    assert amount_bucket(250000) == "20万以上"
    assert time_bucket(None) == "未知"
    assert method_tokens("") == ()


def test_cluster_members_carry_a_brief_for_the_detail_panel() -> None:
    """串并屏右栏画「时间 / 地点 / 手法」⇒ 明细必须在聚类时就带出来：
    ⛔ 前端拿成员 id 去猜，也⛔ 为这几行字再扫一遍全库。
    """
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    out = build_candidates([a, b], eps=0.3)
    assert out["clusters"], "同区同街同手法、相隔一天应能聚出簇"
    members = {m["case_id"]: m for m in out["clusters"][0]["members"]}
    assert set(members) == {1, 2}
    brief = members[1]["brief"]
    assert brief["time"] == "2026-03-01 22:00"
    assert brief["place"] == "杭州市西湖区文一西路"
    assert brief["method"] == "刷单、垫付"
    # 表格「概要」列是**原文**，⛔ 手法词拼接（用户：「手法这一列改为概要更好」）
    assert brief["summary"] == "刷单垫付"


def test_cluster_carries_title_methods_districts_and_time_span() -> None:
    """卡片要「实质标题 + 概况」：共同手法词 / 辖区 / 案发时间跨度都由挖掘时算好，
    ⛔ 前端拿成员编号拼标题，也⛔ 为这几行字再读一次库。
    """
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["methods"] == ["刷单", "垫付"]
    assert c["title"] == "刷单垫付", "标题应从原文截（这里是原文整句）"
    assert c["districts"] == ["西湖区"]
    # 「重点」标签要的数据：街道集中度 + 时段规律（全簇成员统计，服务端算好）
    assert c["streets"] == [{"name": "文一西路", "count": 2}]
    assert c["street_count"] == 1
    assert c["time_buckets"] == [{"name": "深夜", "count": 2}]
    assert c["time_bucket_count"] == 1
    assert c["time_from"] == "2026-03-01 22:00"
    assert c["time_to"] == "2026-03-02 23:00"


def test_cluster_title_is_a_phrase_from_the_case_text() -> None:
    """标题 = 簇心案件**原文**里围绕共同手法词的一段短语，⛔ 词表拼接、⛔ 模型总结。

    用户口径：「比如手法相似，那么究竟是什么手法呢」「8～15 个字符才合理」。
    """
    from octoever.entity_graph.similarity_candidates import build_candidates

    narrative = "嫌疑人破坏U型锁入室盗窃，盗走现金5000元"
    a = _case(case_id=1, text=narrative,
              method_tokens=("破坏U型锁", "入室盗窃"))
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0),  # noqa: DTZ001
              text=narrative, method_tokens=("破坏U型锁", "入室盗窃"))
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["title"] == "破坏U型锁入室盗窃"
    assert 8 <= len(c["title"]) <= 15
    # 主语/套话不进标题
    assert "嫌疑人" not in c["title"]


def test_cluster_title_does_not_start_mid_word() -> None:
    """没有分词器 ⇒ 左边界只退到**可断点**；⛔ 硬扩 6 字（旧实现截出过「务并支付少量佣金」）。"""
    from octoever.entity_graph.similarity_candidates import _method_phrase

    text = "对方先让其做点赞、关注等简单任务并支付少量佣金，后对方将其拉黑。"
    title = _method_phrase(text, ["佣金", "关注", "垫付"])
    assert 8 <= len(title) <= 15
    assert "务并支付" not in title
    assert "佣金" in title or "关注" in title


def test_cluster_title_falls_back_to_a_measured_dimension_without_tokens() -> None:
    """一条共同手法词都没有时，标题说**量到的那一维**，⛔ 回落「手法相似」。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, method_tokens=(), text="描述相同的两起警情")
    b = _case(case_id=2, method_tokens=(), text="描述相同的两起警情",
              happen_time=datetime(2026, 3, 2, 23, 0))  # noqa: DTZ001
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["methods"] == []
    assert c["title"] in ("陈述高度相似·手法待核", "时空高度重合·手法待核")
    assert "手法相似" not in c["title"]


def test_v7_cluster_title_falls_back_to_property_slot() -> None:
    """v7 的 evidence key 是 `property`/`spacetime`；标题兜底表缺键会退成
    「相似依据待核」——那是用户看不出依据的失败态。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, method_tokens=(), text="")
    b = _case(case_id=2, method_tokens=(), text="")
    weights = {"method": 0.02, "spacetime": 0.02, "target": 0.02,
               "actor": 0.02, "property": 0.92}
    c = build_candidates([a, b], dimensions=V7_DIMENSIONS, weights=weights,
                         eps=0.3)["clusters"][0]
    assert c["methods"] == []
    assert c["title"] == "财物特征相近·手法待核"
    assert {e["key"] for e in c["evidence"]} == set(V7_DIMENSIONS)
    labels = {e["key"]: e["label"] for e in c["evidence"]}
    assert labels["actor"] == "人员特征", "v7 人员槽还在写「团伙结构」"
    assert labels["target"] == "对象", "v7 对象槽还在写「受害人画像」"


def test_cluster_title_uses_shared_phrases() -> None:
    """短语级共同手法优先做标题，⛔ 再从原文截句子。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, method_tokens=(), text="",
              method_phrases=("提供银行卡", "跑分收款"))
    b = _case(case_id=2, method_tokens=(), text="",
              method_phrases=("提供银行卡", "跑分收款"))
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert "提供银行卡" in c["title"] and "跑分收款" in c["title"]
    assert set(c["shared_phrases"]) == {"提供银行卡", "跑分收款"}


def test_cluster_title_ignores_generic_tokens_and_falls_back_to_group() -> None:
    """只共享「银行卡」这类泛词时，⛔ 拿它截句子；退到统一类型组名。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1, method_tokens=("银行卡",), text="对方称银行卡被冻结",
              type_group_label="网络赌博跑分洗钱")
    b = _case(case_id=2, method_tokens=("银行卡",), text="高价收购银行卡跑分",
              type_group_label="网络赌博跑分洗钱")
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["methods"] == []
    assert c["title"] == "网络赌博跑分洗钱"
    assert "银行卡" not in c["title"] and "待核" not in c["title"]


def test_cluster_title_never_invents_words_when_text_is_missing() -> None:
    """没有原文 ⇒ 标题留空由前端回落共同手法词，⛔ 编一句像样的话。"""
    from octoever.entity_graph.similarity_candidates import _method_phrase

    assert _method_phrase("", ["刷单"]) == ""
    assert _method_phrase("与手法无关的一句话", ["刷单"]) == ""


def test_cluster_methods_only_keep_terms_shared_by_two_cases() -> None:
    """只有一起案件提到的手法词**不是共同手法** ⇒ ⛔ 进标题（否则标题串味）。"""
    from octoever.entity_graph.similarity_candidates import build_candidates

    a = _case(case_id=1)
    b = _case(case_id=2, happen_time=datetime(2026, 3, 2, 23, 0),  # noqa: DTZ001
              method_tokens=("刷单", "垫付", "客服"))
    c = build_candidates([a, b], eps=0.3)["clusters"][0]
    assert c["methods"] == ["刷单", "垫付"]
    assert "客服" not in c["methods"]


def test_member_brief_is_empty_not_invented_when_fields_are_missing() -> None:
    from octoever.entity_graph.similarity_candidates import _member_brief

    brief = _member_brief({"case_id": 9})
    assert brief == {"time": "", "place": "", "method": "", "summary": ""}


def test_member_brief_prefers_model_summary_when_present() -> None:
    from octoever.entity_graph.similarity_candidates import _member_brief

    case = {"case_id": 1, "text": "原文很长" * 30, "text_source": "report",
            "summary_text": "模型生成的 60~120 字概要",
            "method_tokens": ("刷单",), "happen_time": None,
            "city": "杭州市", "district": "西湖区", "street": "文一西路"}
    assert _member_brief(case)["summary"] == "模型生成的 60~120 字概要"


def test_member_brief_does_not_use_type_template_as_case_summary() -> None:
    """来源是 `case_summary`（同类型一句模板）⇒ 概要留空，前端画「—」。"""
    from octoever.entity_graph.similarity_candidates import _member_brief

    brief = _member_brief({
        "case_id": 9,
        "text": "冒充电商客服；受害人多次转账后对方失联。",
        "text_source": "case_summary",
    })
    assert brief["summary"] == ""
    real = _member_brief({
        "case_id": 10,
        "text": "对方要求其下载APP并转账3万元。",
        "text_source": "report",
    })
    assert real["summary"] == "对方要求其下载APP并转账3万元。"


def test_case_summary_strips_the_time_clause_but_only_with_punctuation() -> None:
    """「概要」= 原文截句：剥掉开头的时间套话（时间列已有）。

    🔴 只有**跟着标点**才剥：没有逗号时整句都是内容，剥了就是丢事实。
    """
    from octoever.entity_graph.similarity_candidates import _case_summary

    assert _case_summary("3月5日22时许，被害人在刷单群接到任务。") == (
        "被害人在刷单群接到任务。")
    # 「报案人X称：」也不占概要（名字/时间列里都有，概要只留经过）
    assert _case_summary("报案人袁伟称：6月12日16时许，其通过闲鱼购买相机。") == (
        "其通过闲鱼购买相机。")
    assert _case_summary("3月5日22时许被害人在刷单群接到任务") == (
        "3月5日22时许被害人在刷单群接到任务")
    assert _case_summary("") == ""
    assert _case_summary(None) == ""
    # 长文按 120 字保留（60~120 是产品目标；⛔ 80/200 两个旧口径）。
    long = "嫌疑人以理赔为由要求被害人下载会议软件并共享屏幕。" * 3
    out = _case_summary(long)
    assert 0 < len(out) <= 120
    assert out.endswith("。")


def test_case_summary_combines_case_facts_with_method_sentence() -> None:
    """案件独有的金额/地点句必须进概要，并尽量带上手法句；⛔ 只留通用手法。"""
    from octoever.entity_graph.similarity_candidates import _case_summary

    method = ("对方以“退款需要验证银行卡额度”为由，诱导其将卡内资金"
              "转入所谓“安全账户”。")
    a = _case_summary(
        "案发地西湖区文一西路，涉案金额2.8万元。" + method + "其发现被骗后报警。")
    b = _case_summary(
        "案发地上城区延安路，涉案金额1.3万元。" + method + "其发现被骗后报警。")
    assert "2.8万元" in a and "安全账户" in a
    assert "1.3万元" in b and "安全账户" in b
    assert a != b, "金额/地点不同的案件概要仍相同 ⇒ 重复率不会下降"


def test_case_summary_long_text_keeps_first_and_factual_sentences() -> None:
    """长文不要只挑一句 18 字：首句保上下文，事实句必须进概要。"""
    from octoever.entity_graph.similarity_candidates import _case_summary

    lead = "案发地西湖区文一西路，涉案金额2.8万元。"
    fact = ("其先后通过中国工商银行银行卡向对方指定账户转账8笔，共计1.3万元，"
            "对方仍要求继续转账，其察觉被骗后到派出所报案，共计损失人民币"
            "一万三千元整。")
    method = "对方以“退款需要验证银行卡额度”为由，诱导其转入所谓“安全账户”。"
    filler = "其发现被骗后报警求助。" * 12
    out = _case_summary(lead + fact + method + filler)
    assert out.startswith("案发地"), "首句上下文丢了"
    assert "工商银行" in out and "8笔" in out, out
    assert len(out) >= 60, "长文概要只剩一句短句"


def test_case_summary_prefers_the_informative_sentence_not_the_first() -> None:
    """模板化报案的开头常是套话；概要要挑带金额/渠道/动作的那句，⛔ 固定首句。"""
    from octoever.entity_graph.similarity_candidates import _case_summary

    filler = ("其接到陌生电话，对方先寒暄并核对了一些无关信息，双方沟通了较长时间。"
              * 2)
    text = (filler + "对方要求其下载APP并转账3万元到指定账户，随后失联。"
            + "其发现被骗后到派出所报案。")
    out = _case_summary(text)
    assert "下载APP" in out and "转账" in out, out
