"""分类质量评估的计分：父/子级命中算部分正确，⛔ 混进 exact。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent / "scripts"
          / "eval_case_type_classifier.py")
_spec = importlib.util.spec_from_file_location("_eval_cls", SCRIPT)
eval_cls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_cls)


def test_score_separates_exact_parent_wrong_and_none() -> None:
    out = eval_cls.score([
        {"expected": "刑事/诈骗/刷单返利/虚假兼职",
         "predicted": "刑事/诈骗/刷单返利/虚假兼职"},
        {"expected": "刑事/诈骗/刷单返利/虚假兼职",
         "predicted": "刑事/诈骗/刷单返利"},
        {"expected": "刑事/诈骗/刷单返利/虚假兼职",
         "predicted": "刑事/盗窃/入户盗窃"},
        {"expected": "刑事/诈骗/刷单返利/虚假兼职", "predicted": ""},
    ])
    assert out["total"] == 4
    assert out["exact"] == 1 and out["parent_or_child"] == 1
    assert out["wrong"] == 1 and out["no_match"] == 1
    assert out["exact_rate"] == 0.25 and out["partial_rate"] == 0.5


def test_empty_labels_do_not_divide_by_zero() -> None:
    out = eval_cls.score([])
    assert out["total"] == 0 and out["exact_rate"] == 0.0
