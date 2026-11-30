"""B1 语义类型组：只用 hint 主路径 + 无 hint embedding 兜底。

判据集中在**会静默错**的五处：

1. `eligible()` 与预分组用了不同的类型 key ⇒ 跨子类对子在硬门/分组前被丢掉；
2. 快照版本过期还继续用 ⇒ 刚改名/新批准的码被旧组静默合并；
3. 完全连接退化成连通分量 ⇒ A~B、B~C 把 A/C 链进来；
4. 未批准/无 label 的码被塞进语义组 ⇒ 没治理的码自动合并；
5. 簇里混了多个组却只写多数码的类型 ⇒ 界面冒充单一类型。

⚠️ 只跑本文件：`pytest tests/test_entity_graph_type_groups.py --no-cov`
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest


def test_case_type_key_and_eligible_share_group_key():
    from octoever.entity_graph.similarity import case_type_key, eligible

    a = {"case_id": 1, "case_type": 1, "district": "A",
         "happen_time": datetime(2026, 1, 1)}
    b = {"case_id": 2, "case_type": 2, "district": "A",
         "happen_time": datetime(2026, 1, 2)}
    assert not eligible(a, b), "没有 type_key 时不同原始码必须被硬门挡住"
    a["type_key"] = b["type_key"] = "hint:客服"
    assert case_type_key(a) == case_type_key(b)
    assert eligible(a, b), "同一语义组必须过类型门"
    b["type_key"] = "hint:投资"
    assert not eligible(a, b), "不同语义组不能被合并"


def test_pregroup_uses_type_key_so_cross_subtype_pairs_survive():
    from octoever.entity_graph.similarity_candidates import build_candidates

    t = datetime(2026, 1, 1, 10)
    cases = [
        {"case_id": 1, "case_type": 101, "type_key": "hint:客服",
         "type_group_label": "客服", "district": "A", "happen_time": t},
        {"case_id": 2, "case_type": 102, "type_key": "hint:客服",
         "type_group_label": "客服", "district": "A",
         "happen_time": t + timedelta(hours=1)},
    ]
    res = build_candidates(
        cases, weights={"time": 1.0}, eps=0.5, min_pts=1,
        max_space_km=None, dimensions=("time",), max_pairs_per_case=None)
    assert res["edge_count"] == 1, "不同原始码但同组，预分组把对子丢了"
    c = res["clusters"][0]
    assert c["case_type_group"] == "客服"
    assert c["case_types"] == [101, 102]


def test_complete_linkage_does_not_chain_a_b_c():
    from octoever.entity_graph.type_groups import _semantic_groups

    # A~B 高、B~C 高、A~C 低：连通分量会并三只，完全连接不能。
    vectors = {"A": [1.0, 0.0], "B": [0.906, 0.423], "C": [0.643, 0.766]}
    groups, _grey = _semantic_groups(["A", "B", "C"], vectors,
                                     high=0.85, low=0.5)
    assert groups == [["A", "B"], ["C"]]
    assert not any(set(g) == {"A", "B", "C"} for g in groups)


def test_grey_pair_can_be_merged_by_adjudication():
    from octoever.entity_graph.type_groups import _semantic_groups

    vectors = {"A": [1.0, 0.0], "B": [0.906, 0.423], "C": [0.643, 0.766]}
    groups, _ = _semantic_groups(["A", "B", "C"], vectors,
                                 high=0.85, low=0.5,
                                 decisions={("A", "C"): True})
    assert groups == [["A", "B", "C"]], "灰区裁决 same 没有放行"


def test_attach_type_keys_only_touches_mapped_codes():
    from octoever.entity_graph.type_groups import attach_type_keys

    snap = {
        "raw_to_group": {"1": "hint:客服"},
        "groups": [{"id": "hint:客服", "label": "客服"}],
    }
    cases = [{"case_id": 1, "case_type": 1}, {"case_id": 2, "case_type": 9}]
    assert attach_type_keys(cases, snap) == 1
    assert cases[0]["type_key"] == "hint:客服"
    assert cases[0]["type_group_label"] == "客服"
    assert "type_key" not in cases[1], "未批准/未映射的码⛔ 被塞进语义组"


@pytest.mark.asyncio
async def test_build_snapshot_hint_beats_embedding_and_maps_no_hint(monkeypatch):
    from octoever.entity_graph import type_groups as TG
    from octoever.utils import case_type_governance_store as gov

    monkeypatch.setattr(gov, "approved_rows", lambda _t, _d: [
        {"raw_code": "1", "canonical_label": "冒充客服", "group_hint": "客服"},
        {"raw_code": "2", "canonical_label": "冒充电商客服", "group_hint": ""},
        {"raw_code": "3", "canonical_label": "冒充抖音客服", "group_hint": ""},
        {"raw_code": "4", "canonical_label": "贷款诈骗", "group_hint": ""},
        {"raw_code": "5", "canonical_label": "其他", "group_hint": ""},
    ])
    monkeypatch.setattr(gov, "governance_version", lambda _t, _d: "v1")

    class _Provider:
        async def embed(self, texts):
            return {
                "冒充电商客服": [1.0, 0.0],
                "冒充抖音客服": [0.99, 0.01],
                "贷款诈骗": [0.0, 1.0],
            }[texts[0]] if len(texts) == 1 else [
                {"冒充电商客服": [1.0, 0.0],
                 "冒充抖音客服": [0.99, 0.01],
                 "贷款诈骗": [0.0, 1.0]}[t] for t in texts]

    monkeypatch.setattr("octoever.embedding.create_embedding_provider",
                        lambda: _Provider())
    saved = {}

    class _Store:
        def save(self, tenant, ds, snap):
            saved["snap"] = snap
            return snap

    monkeypatch.setattr("octoever.utils.case_type_group_store.get_store",
                        lambda: _Store())
    snap = await TG.build_snapshot("t", "ds", username="admin")
    assert snap is not None and saved.get("snap") is snap
    assert snap["raw_to_group"]["1"] == "hint:客服"
    assert snap["raw_to_group"]["2"] == snap["raw_to_group"]["3"]
    assert snap["raw_to_group"]["4"] != snap["raw_to_group"]["2"]
    assert "5" not in snap["raw_to_group"], "「其他」⛔ 被塞进语义组"
    assert snap["unresolved"] == ["5"]


def test_runtime_map_refuses_stale_snapshot(monkeypatch):
    from octoever.entity_graph import type_groups as TG

    monkeypatch.setattr(
        "octoever.utils.case_type_group_store.get_store",
        lambda: type("S", (), {"get": lambda self, _t, _d: {
            "governance_version": "old", "raw_to_group": {"1": "hint:x"},
            "groups": []}})())
    monkeypatch.setattr(
        "octoever.utils.case_type_governance_store.governance_version",
        lambda _t, _d: "new")
    assert TG.runtime_map("t", "ds") is None, "版本过期必须按精确匹配"


def test_runtime_map_requires_coverage_gate(monkeypatch):
    from octoever.entity_graph import type_groups as TG

    snap = {"governance_version": "v1", "raw_to_group": {"1": "hint:x"},
            "groups": []}
    monkeypatch.setattr(
        "octoever.utils.case_type_group_store.get_store",
        lambda: type("S", (), {"get": lambda self, _t, _d: snap})())
    monkeypatch.setattr(
        "octoever.utils.case_type_governance_store.governance_version",
        lambda _t, _d: "v1")
    monkeypatch.setattr(
        "octoever.utils.case_type_governance_store.coverage",
        lambda _t, _d: {"case_coverage": 0.79})
    assert TG.runtime_map("t", "ds") is None, (
        "覆盖率 <80% 仍启用了语义类型组（半套治理被当成整套）")

    monkeypatch.setattr(
        "octoever.utils.case_type_governance_store.coverage",
        lambda _t, _d: {"case_coverage": 0.80})
    assert TG.runtime_map("t", "ds") is not None


def test_trim_payload_keeps_type_fields():
    from octoever.utils.entity_graph_run_store import trim_similarity_payload

    sim = {
        "clusters": [{
            "id": "c1", "members": [{"case_id": 1, "brief": {}}],
            "case_type": 101, "case_types": [101, 102],
            "case_type_group": "客服",
        }],
        "type_groups": {"mode": "semantic", "used_cases": 2,
                        "groups": [{"id": "hint:客服", "label": "客服",
                                    "method": "hint", "members": ["冒充客服"]}]},
    }
    out = trim_similarity_payload(sim)
    assert out["clusters"][0]["case_type_group"] == "客服"
    assert out["clusters"][0]["case_types"] == [101, 102]
    assert out["type_groups"]["mode"] == "semantic"
