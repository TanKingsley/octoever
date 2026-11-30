"""Action 指纹 v0 的纯函数用例（⛔ 不调 LLM、不加载 BGE）。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "eval_action_fingerprint.py"
_spec = importlib.util.spec_from_file_location("_eval_action_fingerprint", SCRIPT)
fp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fp)

A = {"action_codes": ["download_app", "register", "pay_unfreeze",
                      "pay_deposit", "withdraw_fail"],
     "action_phrases": ["账户被冻结", "流水不足"]}
B = {"action_codes": ["download_app", "register", "pay_member",
                      "pay_unfreeze", "withdraw_fail"],
     "action_phrases": ["开通会员", "账户解冻"]}
C = {"action_codes": ["download_app", "register", "pay_flow",
                      "transfer", "block_contact"],
     "action_phrases": ["刷流水", "放款后返还"]}


def test_identical_actions_score_one() -> None:
    assert fp.action_score(A, dict(A)) == 1.0


def test_same_family_different_fee_is_not_a_match() -> None:
    score = fp.action_score(A, B)
    assert score is not None and score < 0.75, score


def test_different_action_sequence_scores_lower() -> None:
    ab = fp.action_score(A, B)
    ac = fp.action_score(A, C)
    assert ab is not None and ac is not None
    assert ac < ab, (ab, ac)


def test_missing_actions_is_absent_not_zero() -> None:
    assert fp.action_score({}, A) is None


def test_levenshtein_basic() -> None:
    assert fp._levenshtein([], []) == 0
    assert fp._levenshtein(["a"], []) == 1
    assert fp._levenshtein(["a", "b"], ["a", "b"]) == 0
    assert fp._levenshtein(["a", "b"], ["a", "c"]) == 1
