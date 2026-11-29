#!/usr/bin/env python3
"""S8c 案例知识检索评估：recall@k / MRR。

## 两种模式

    # replay：题库 + 已有排名 ⇒ 指标（零模型、零数据库）
    .venv/bin/python scripts/eval_s8_knowledge.py \\
        --questions q.json --rankings r.json

    # live：真检索采集排名并当场评估（会调嵌入 ⇒ 有费用，必须显式授权）
    .venv/bin/python scripts/eval_s8_knowledge.py --mode live \\
        --tenant default --questions q.json --rankings r.json --authorized-cost

题库：`[{"id": "q1", "query": "冒充客服 屏幕共享", "relevant": ["<条目 id>", …]}, …]`
排名：`{"q1": ["<条目 id>", …], …}`（**顺序即名次**，重复 id 会被去重）

🔴 live 的两道闸：必须给 `--tenant`（scope 只能服务端固定）**且**显式
`--authorized-cost`；任缺一条退出 2 —— ⛔ 静默跑真检索会真的产生费用。
🔴 **没查成（开关关 / KB 未配 / 检索异常）的题不写排名**（视同没跑），⛔ 写 `[]`
冒充「0 召回」；全部题都没查成 ⇒ 退出 2，⛔ 写空基线。

⚠️ replay 的数字只证明**装置**（指标算法、去重、缺失态）；live 的数字才反映检索质量，
但**至今尚未跑过**（无授权运行记录）——⛔ 把 replay 当效果对外报。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _parse_ks(text: str) -> tuple[int, ...]:
    ks = tuple(sorted({int(x) for x in str(text or "").split(",") if x.strip()}))
    if not ks or min(ks) < 1:
        raise ValueError("--k 必须是逗号分隔的正整数，如 1,3,5")
    return ks


def _run_live(args) -> int:
    """真检索采集排名并当场评估。两道闸不过一律退出 2。"""
    if not args.tenant:
        print("--mode live 必须指定 --tenant：检索 scope 只能服务端固定。",
              file=sys.stderr)
        return 2
    if not args.authorized_cost:
        print("--mode live 会真的调用检索（嵌入调用有费用）。确认后加 "
              "--authorized-cost。", file=sys.stderr)
        return 2
    if not args.rankings:
        print("--mode live 需要 --rankings 作为排名输出路径。", file=sys.stderr)
        return 2
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from octoever.entity_graph import case_knowledge
    from octoever.entity_graph.knowledge_eval import (
        collect_rankings,
        evaluate,
        load_questions,
        render_table,
    )

    try:
        questions = load_questions(json.loads(args.questions.read_text("utf-8")))
        ks = _parse_ks(args.k)
    except (OSError, ValueError) as e:
        print(f"题库/k 读取失败：{e}", file=sys.stderr)
        return 2

    async def search_fn(*, query: str, top_k: int):
        return await case_knowledge.search(args.tenant, query=query, top_k=top_k)

    collected = asyncio.run(collect_rankings(questions, search_fn))
    report = collected["report"]
    for reason, count in sorted(report["reasons"].items()):
        print(f"未评估 {count} 题：{reason}", file=sys.stderr)
    if report["coverage"] == 0:
        print("所有题目都没查成（开关 / 知识库 / 检索异常）⇒ ⛔ 不写空基线。",
              file=sys.stderr)
        return 2
    args.rankings.parent.mkdir(parents=True, exist_ok=True)
    args.rankings.write_text(
        json.dumps(collected["rankings"], ensure_ascii=False, indent=2), encoding="utf-8")
    result = evaluate(questions, collected["rankings"], ks)
    print(f"排名已写入 {args.rankings}（覆盖 {report['ok']}/"
          f"{report['n_questions']} 题）")
    print(render_table(result))
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps({"mode": "live", "report": report, **result},
                       ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="S8c 案例知识检索评估")
    parser.add_argument("--questions", type=Path, required=True, help="题库 JSON")
    parser.add_argument("--rankings", type=Path, default=None,
                        help="排名 JSON（replay 输入 / live 输出路径）")
    parser.add_argument("--k", default="1,3,5", help="截断点，默认 1,3,5")
    parser.add_argument("--json-out", type=Path, default=None, help="另存结果 JSON")
    parser.add_argument("--mode", choices=("replay", "live"), default="replay")
    parser.add_argument("--tenant", default="", help="live 必填：要评估的空间 id")
    parser.add_argument("--authorized-cost", action="store_true",
                        help="live 必填：确认可花嵌入调用费用")
    args = parser.parse_args(argv)

    if args.mode == "live":
        return _run_live(args)
    if not args.rankings:
        print("replay 需要 --rankings（已有排名文件）。", file=sys.stderr)
        return 2
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from octoever.entity_graph.knowledge_eval import render_table, run_files

    try:
        result = run_files(args.questions, args.rankings, _parse_ks(args.k))
    except ValueError as e:
        print(f"评估失败：{e}", file=sys.stderr)
        return 2
    print(render_table(result))
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps({"mode": args.mode, **result}, ensure_ascii=False, indent=2),
            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
