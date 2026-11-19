"""研判图谱机制题（E0）—— 一题一测，进 CI。

装置与断言在 `tests/eg_eval_harness.py`，题集在 `tests/eval/entity_graph_cases.py`。
本文件只做两件事：把每道题变成一条 pytest 用例、失败时把**具体哪条期望**打出来。
"""

from __future__ import annotations

import pytest

from tests.eg_eval_harness import check
from tests.eval.entity_graph_cases import CASES


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_研判机制题(case):
    result = check(case)
    assert result.ok, "\n".join(result.failures)
