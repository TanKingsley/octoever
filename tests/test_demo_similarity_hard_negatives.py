"""同家族 copycat 硬负例种子：长度 / 组结构 / 真值对。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent / "scripts"
          / "seed_demo_similarity_hard_negatives.py")
_spec = importlib.util.spec_from_file_location(
    "_seed_demo_similarity_hard_negatives", SCRIPT)
hard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hard)


def test_plan_shape_and_narratives() -> None:
    plan = hard.build_plan()
    assert len(plan["cases"]) == 20
    assert plan["case_ids"][0] == 970100
    assert plan["case_ids"][-1] == 970119
    assert len(plan["groups"]) == 5
    assert len(plan["negatives"]) == 4  # 贷款 3 组两两 + 客服 1 组
    for case in plan["cases"]:
        assert len(case["narrative"]) >= 100, (
            case["case_id"], len(case["narrative"]))


def test_loan_copycats_share_script_channel_tool_but_differ_in_action() -> None:
    by_id = {c["case_id"]: c["narrative"] for c in hard.build_plan()["cases"]}
    a, b, c = 970100, 970104, 970108
    for cid in (a, b, c):
        assert "短信" in by_id[cid]
        assert "贷款APP" in by_id[cid]
    assert "解冻费" in by_id[a]
    assert "会员费" in by_id[b]
    assert "刷流水" in by_id[c]


def test_refund_copycats_share_surface_words_but_differ_in_action() -> None:
    by_id = {c["case_id"]: c["narrative"] for c in hard.build_plan()["cases"]}
    d, e = 970112, 970116
    for cid in (d, e):
        assert "客服" in by_id[cid]
        assert "屏幕共享" in by_id[cid]
    assert "理赔" in by_id[d]
    assert "借款" in by_id[e] or "安全账户" in by_id[e]


def test_rows_carry_copycat_scene_type() -> None:
    rows = hard._rows(hard.build_plan())
    assert rows["case_info"]
    assert all(info["scene_type"] == hard.COPYCAT_SCENE_TYPE
               for info in rows["case_info"])


def test_truth_pairs_are_disjoint_and_complete() -> None:
    truth = hard.build_truth(hard.build_plan())
    positive = {tuple(pair) for pair in truth["positive_pairs"]}
    negative = {tuple(pair) for pair in truth["hard_negative_pairs"]}
    assert len(positive) == 30          # 5 组 × C(4,2)
    assert len(negative) == 64          # 贷款 3 对组 × 16 + 客服 1 对组 × 16
    assert not positive & negative
    assert all(set(pair) <= set(truth["case_ids"]) for pair in positive | negative)
