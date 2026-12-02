"""警情文本分类质量评估（规则 / 可选 LLM 兜底）。

标注文件格式（JSON 数组）：
    [{"text": "……", "expected_path": "刑事/诈骗/刷单返利/虚假兼职"}, ...]

也可以直接从演示库生成评测集：用**已批准的类型映射**当 expected。
    .venv/bin/python scripts/eval_case_type_classifier.py --from-db --limit 100
    .venv/bin/python scripts/eval_case_type_classifier.py --from-db --limit 20 --llm
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

__all__ = ["score"]


def score(results: list[dict]) -> dict:
    """`results` 每项 `{expected, predicted}`；parent 计入部分正确，⛔ 算 exact。"""
    exact = partial = wrong = no_match = 0
    for item in results:
        expected = str(item.get("expected") or "").strip("/")
        predicted = str(item.get("predicted") or "").strip("/")
        if not predicted:
            no_match += 1
        elif predicted == expected:
            exact += 1
        elif expected.startswith(predicted + "/") or predicted.startswith(expected + "/"):
            partial += 1
        else:
            wrong += 1
    total = len(results)
    return {
        "total": total,
        "exact": exact,
        "parent_or_child": partial,
        "wrong": wrong,
        "no_match": no_match,
        "exact_rate": round(exact / total, 4) if total else 0.0,
        "partial_rate": round((exact + partial) / total, 4) if total else 0.0,
    }


def labels_from_db(tenant: str, datasource_id: str, limit: int,
                   case_type: int | None = None) -> tuple[list[dict], dict]:
    """用已批准映射当标签：`case_type` → `taxonomy_path`。"""
    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.case_type_governance_store import approved_rows
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        raise SystemExit(f"数据源不存在：{tenant}/{datasource_id}")
    approved = approved_rows(tenant, datasource_id)
    mapping = {str(row.get("raw_code")): str(row.get("taxonomy_path") or "")
               for row in approved
               if str(row.get("raw_code") or "").strip()
               and str(row.get("taxonomy_path") or "").strip()}
    engine = create_engine(compose_db_url(ds))
    where = "c.delete_mark = 0"
    params: dict = {"limit": max(1, int(limit))}
    if case_type is not None:
        where += " AND c.case_type = :ctype"
        params["ctype"] = case_type
    sql = text(f"""
        SELECT c.case_id AS case_id, c.case_type AS case_type,
               (SELECT r.report_content FROM case_report r
                 WHERE r.case_id = c.case_id AND r.delete_mark = 0
                 ORDER BY r.report_id LIMIT 1) AS report_content,
               (SELECT v.victim_desc FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0
                 ORDER BY v.victim_id LIMIT 1) AS victim_desc
          FROM case_info c
         WHERE {where}
         ORDER BY c.case_id
         LIMIT :limit
    """)
    with engine.connect() as conn:
        rows = [dict(row._mapping) for row in conn.execute(sql, params)]
    labels = []
    stats = {"rows": len(rows), "approved": len(approved),
             "mapping": len(mapping),
             "with_text": 0, "mapped": 0,
             "skipped_empty": 0, "skipped_unmapped": 0,
             "sample_case_types": [str(r.get("case_type")) for r in rows[:5]],
             "sample_raw_codes": list(mapping)[:5]}
    for row in rows:
        text = str(row.get("report_content") or row.get("victim_desc") or "").strip()
        expected = mapping.get(str(row.get("case_type")))
        if not text:
            stats["skipped_empty"] += 1
            continue
        stats["with_text"] += 1
        if not expected:
            stats["skipped_unmapped"] += 1
            continue
        stats["mapped"] += 1
        labels.append({"text": text, "expected_path": expected,
                       "case_id": row.get("case_id")})
    return labels, stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="", help="人工/外部标注 JSON")
    ap.add_argument("--from-db", action="store_true",
                    help="用已批准映射当标签，从业务库自动生成评测集")
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--datasource-id", default="ds_4708fa373345")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--case-type", type=int, default=None)
    ap.add_argument("--llm", action="store_true",
                    help="规则不达标时走 LLM 兜底（需要模型配置）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    stats: dict = {}
    if args.from_db:
        labels, stats = labels_from_db(
            args.tenant, args.datasource_id, args.limit, args.case_type)
    elif args.labels:
        labels = json.loads(Path(args.labels).read_text(encoding="utf-8"))
    else:
        raise SystemExit("给 --labels 或 --from-db 其中一个")
    if not isinstance(labels, list):
        raise SystemExit("标注文件必须是 JSON 数组")
    from octoever.utils.case_type_classifier import (
        classify_text, classify_text_llm,
    )

    results = []
    details = []
    for item in labels:
        text = str(item.get("text") or "")
        expected = str(item.get("expected_path") or "")
        out = (asyncio.run(classify_text_llm(text)) if args.llm
               else classify_text(text))
        best = out.get("best") or {}
        predicted = str(best.get("path") or "")
        results.append({"expected": expected, "predicted": predicted})
        details.append({"expected": expected, "predicted": predicted,
                        "method": out.get("method"), "confidence":
                        best.get("confidence")})
    summary = {**score(results), "source_stats": stats, "details": details}
    print(json.dumps(summary, ensure_ascii=False, indent=2)
          if args.json else
          f"共 {summary['total']} 条：完全正确 {summary['exact']}，"
          f"父/子级命中 {summary['parent_or_child']}，错误 {summary['wrong']}，"
          f"未命中 {summary['no_match']}；完全正确率 {summary['exact_rate']:.1%}，"
          f"含父级 {summary['partial_rate']:.1%}"
          + (f"\n来源：取案 {stats.get('rows')}，approved 行 {stats.get('approved')}，"
             f"有 taxonomy 路径 {stats.get('mapping')}，"
             f"有文本 {stats.get('with_text')}，可映射 {stats.get('mapped')}，"
             f"空文本 {stats.get('skipped_empty')}，未映射 {stats.get('skipped_unmapped')}"
             f"\n样例 case_type={stats.get('sample_case_types')}，"
             f"治理 raw_code={stats.get('sample_raw_codes')}"
             if stats else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
