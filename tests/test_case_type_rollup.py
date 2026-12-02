"""taxonomy roll-up：案件在每个祖先前缀各计一次；未映射⛔ 塞「其他」。"""
from __future__ import annotations

from octoever.utils.case_type_rollup import rollup_rows


def test_rollup_counts_each_ancestor_and_keeps_unmapped_separate() -> None:
    rows = [
        {"taxonomy_path": "刑事/诈骗/刷单返利/虚假兼职", "case_count": 10},
        {"taxonomy_path": "刑事/诈骗/刷单返利/其他", "case_count": 5},
        {"taxonomy_path": "刑事/盗窃/入户盗窃/撬门", "case_count": 3},
        {"taxonomy_path": "", "case_count": 2},
    ]
    out = rollup_rows(rows, total_cases=20)
    assert out["level_cases"] == {"1": 18, "2": 18, "3": 18, "4": 18}
    assert out["mapped_cases"] == 18
    assert out["unmapped_cases"] == 2
    top = out["buckets"][0]
    assert top == {"level": 1, "path": "刑事", "cases": 18, "share": 0.9}
    paths = {bucket["path"]: bucket["cases"] for bucket in out["buckets"]}
    assert paths["刑事/诈骗"] == 15
    assert paths["刑事/诈骗/刷单返利"] == 15
    assert paths["刑事/盗窃"] == 3


def test_rollup_empty_and_total_not_double_counted() -> None:
    assert rollup_rows([])["level_cases"] == {"1": 0, "2": 0, "3": 0, "4": 0}
    # total_cases 大于 mapped ⇒ 未映射差额如实出现，⛔ 负数。
    out = rollup_rows(
        [{"taxonomy_path": "行政/治安", "case_count": 5}], total_cases=3)
    assert out["mapped_cases"] == 5 and out["unmapped_cases"] == 0
