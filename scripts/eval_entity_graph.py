#!/usr/bin/env python
"""E0：离线跑研判图谱机制题，输出报告与结果。

    python scripts/eval_entity_graph.py [--out DIR]

产物（默认 `data/eval/<时间戳>/`）：
- `report.md`：逐题结果 + 汇总（拒绝码/终止原因分布）
- `results.json`：机读明细（后续做跨版本对比用）

🔴 只跑**进程内假模型**（零 LLM 成本、确定性）。真库 + 真模型那条路等 E0 的
`--mode live`（未实现）——⛔ 别在这里偷偷接真模型，那会让"基线"随模型版本漂移。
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

from tests.eg_eval_harness import report_markdown, run_all, summarize  # noqa: E402
from tests.eval.entity_graph_cases import CASES  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="研判图谱机制题（E0）")
    ap.add_argument("--out", default="", help="输出目录（默认 data/eval/<时间戳>/）")
    args = ap.parse_args(argv)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = pathlib.Path(args.out) if args.out else ROOT / "data" / "eval" / stamp
    out.mkdir(parents=True, exist_ok=True)

    results = run_all(CASES)
    summary = summarize(results)

    (out / "results.json").write_text(
        json.dumps({
            "stamp": stamp,
            "summary": summary,
            "cases": [dataclasses.asdict(r) for r in results],
        }, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    (out / "report.md").write_text(
        report_markdown(results, summary, stamp=stamp), encoding="utf-8")

    print(f"通过 {summary['passed']}/{summary['cases']}"
          f"（{summary['pass_rate']}%）")
    print(f"拒绝码分布：{summary['denied_distribution'] or '{}'}")
    print(f"终止原因分布：{summary['termination_distribution'] or '{}'}")
    print(f"报告：{out / 'report.md'}")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
