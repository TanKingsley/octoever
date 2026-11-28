"""研判图谱机制题（E0）—— 一题一测，进 CI。

装置与断言在 `tests/eg_eval_harness.py`，题集在 `tests/eval/entity_graph_cases.py`。
本文件只做两件事：把每道题变成一条 pytest 用例、失败时把**具体哪条期望**打出来。
"""

from __future__ import annotations

import pytest

from tests.eg_eval_harness import check, determinism_diff, run_all, summarize
from tests.eval.entity_graph_cases import CASES


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_研判机制题(case):
    result = check(case)
    assert result.ok, "\n".join(result.failures)


def test_同一批题两次跑逐题一致():
    """E0 验收：同一题两次跑差异必须可解释（这里要求为零，除耗时外）。"""
    diffs = determinism_diff(run_all(CASES), run_all(CASES))
    assert not diffs, "\n".join(diffs)


def test_汇总的失败归因只统计有失败的run():
    """🔴 三态：成功/查无/截断的 run 不进任何桶（⛔ 别造「正常」档）。"""
    summary = summarize(run_all(CASES))
    assert sum(summary["cause_distribution"].values()) == summary["runs_with_failure"]
    assert summary["runs_with_failure"] + summary["runs_without_failure"] == len(CASES)
    # 本批至少这几题是"没有失败"的（直接结束 / 空结果 / 截断）⇒ 必须落在不归因一侧。
    assert summary["runs_without_failure"] >= 3
    assert "unknown" not in summary["cause_distribution"]
