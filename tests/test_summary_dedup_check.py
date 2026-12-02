"""3.14 回归装置：概要重复率只统计真实原文，⛔ 把类型模板当案件概要。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parent.parent / "scripts"
          / "check_case_summary_dedup.py")
_spec = importlib.util.spec_from_file_location("_check_summary_dedup", SCRIPT)
dedup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dedup)


def test_measure_rows_counts_duplicates_and_skips_type_templates() -> None:
    out = dedup.measure_rows([
        {"case_type": 1, "report_content": "刷单返利被骗两万八千元。"},
        {"case_type": 1, "report_content": "刷单返利被骗两万八千元。"},
        {"case_type": 1, "victim_desc": "客服理赔引导转账一万二千元。"},
        {"case_type": 1, "report_content": "", "victim_desc": ""},
        {"case_type": 2, "report_content": "冒充公检法要求转入安全账户。"},
    ])
    assert out["total"] == 4
    assert out["unique"] == 3
    assert out["dup_rate"] == 0.25
    assert out["template_skipped"] == 1
    assert out["by_type"]["1"]["total"] == 3
    assert out["by_type"]["1"]["top"][0][1] == 2
    assert out["by_type"]["2"]["total"] == 1


def test_measure_rows_empty_is_zero_not_division_error() -> None:
    out = dedup.measure_rows([])
    assert out["total"] == 0 and out["dup_rate"] == 0.0
    assert out["by_type"] == {}
