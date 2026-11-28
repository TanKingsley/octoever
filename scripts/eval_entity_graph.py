#!/usr/bin/env python
"""E0：离线跑研判图谱机制题，输出报告与结果。

    python scripts/eval_entity_graph.py [--out DIR]

产物（默认 `data/eval/<时间戳>/`）：
- `report.md`：逐题结果 + 汇总（拒绝码/终止原因/**失败归因**分布）+ 可复现性
- `results.json`：机读明细（后续做跨版本对比用）

## 跑两遍是刻意的

E0 的验收里有一条「同一题两次跑差异可解释」。这里**每批跑两遍**，除 `elapsed_ms`
外逐题指标必须一致 —— 不一致就写进报告，⛔ 不许当基线发出去
（见 `tests/eg_eval_harness.py::determinism_diff`）。

🔴 只跑**进程内假模型**（零 LLM 成本、确定性）。真库 + 真模型那条路要**显式**
`--mode live`，而它**还没实现** —— 现在传了就报错退出。⛔ 别在这里偷偷接真模型，
那会让"基线"随模型版本漂移。
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import pathlib
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.eg_eval_harness import (  # noqa: E402
    determinism_diff,
    report_markdown,
    run_all,
    summarize,
)
from tests.eval import finance_cases  # noqa: E402
from tests.eval.entity_graph_cases import CASES as PUBLIC_CASES  # noqa: E402

#: 领域包 → 题集。加领域 = 在这里加一行（⛔ 否则新包永远不会被跑批）。
SUITES = [
    ("public-security", PUBLIC_CASES),
    ("finance", finance_cases.CASES),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="研判图谱机制题（E0）")
    ap.add_argument("--out", default="", help="输出目录（默认 data/eval/<时间戳>/）")
    ap.add_argument("--mode", choices=["offline", "live"], default="offline",
                    help="offline=进程内假模型（默认）；live=真库+真模型（未实现）")
    args = ap.parse_args(argv)

    if args.mode == "live":
        # 🔴 显式失败：静默退回 offline 会让人以为"基线来自真模型"。
        print("--mode live 尚未实现（真库 + 真模型会产生 LLM 成本与版本漂移）；"
              "当前只有 offline。", file=sys.stderr)
        return 2

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = pathlib.Path(args.out) if args.out else ROOT / "data" / "eval" / stamp
    out.mkdir(parents=True, exist_ok=True)

    cases = [c for _pack, cs in SUITES for c in cs]

    # 🔴 两遍：第二遍只为可复现性，⛔ 不参与通过判定（否则耗时抖动会把绿的判红）。
    results = run_all(cases)
    again = run_all(cases)
    diffs = determinism_diff(results, again)
    summary = summarize(results)

    (out / "results.json").write_text(
        json.dumps({
            "stamp": stamp,
            "mode": args.mode,
            "summary": summary,
            "suites": {pack: [c.id for c in cs] for pack, cs in SUITES},
            "determinism_diffs": diffs,
            "cases": [dataclasses.asdict(r) for r in results],
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    (out / "report.md").write_text(
        report_markdown(results, summary, stamp=stamp, determinism_diffs=diffs),
        encoding="utf-8")

    print(f"通过 {summary['passed']}/{summary['cases']}"
          f"（{summary['pass_rate']}%）")
    print(f"题集：{' · '.join(f'{p} {len(cs)}' for p, cs in SUITES)}")
    print(f"拒绝码分布：{summary['denied_distribution'] or '{}'}")
    print(f"终止原因分布：{summary['termination_distribution'] or '{}'}")
    print(f"失败归因：{summary['cause_distribution'] or '{}'}"
          f"（有失败 {summary['runs_with_failure']} / "
          f"不归因 {summary['runs_without_failure']}）")
    print(f"可复现性：{'一致' if not diffs else f'🔴 {len(diffs)} 题不一致'}")
    print(f"报告：{out / 'report.md'}")
    return 0 if summary["failed"] == 0 and not diffs else 1


if __name__ == "__main__":
    raise SystemExit(main())
