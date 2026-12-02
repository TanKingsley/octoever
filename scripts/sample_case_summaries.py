"""抽样看「警情原文 → 概要」并量化同类型叙述雷同度（只读）。

用法：
    .venv/bin/python scripts/sample_case_summaries.py --type 2 --limit 5
    .venv/bin/python scripts/sample_case_summaries.py --type 2 --limit 5 --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def load_rows(tenant: str, datasource_id: str, case_type: int) -> list[dict]:
    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        raise SystemExit(f"数据源不存在：{tenant}/{datasource_id}")
    engine = create_engine(compose_db_url(ds))
    sql = text("""
        SELECT c.case_id AS case_id, c.case_type AS case_type,
               c.crime_address AS crime_address, c.happen_time AS happen_time,
               (SELECT r.report_content FROM case_report r
                 WHERE r.case_id = c.case_id AND r.delete_mark = 0
                 ORDER BY r.report_id LIMIT 1) AS report_content,
               (SELECT v.victim_desc FROM case_victim v
                 WHERE v.case_id = c.case_id AND v.delete_mark = 0
                 ORDER BY v.victim_id LIMIT 1) AS victim_desc
          FROM case_info c
         WHERE c.delete_mark = 0 AND c.case_type = :ctype
         ORDER BY c.case_id
    """)
    with engine.connect() as conn:
        return [dict(row._mapping) for row in conn.execute(sql, {"ctype": case_type})]


def _text(row: dict) -> str:
    return str(row.get("report_content") or row.get("victim_desc") or "").strip()


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[。；！？!?])\s*", text)
            if part.strip()]


def analyze(rows: list[dict], sample_n: int = 5) -> dict:
    from octoever.entity_graph.similarity_candidates import _case_summary
    from octoever.entity_graph.similarity_features import bigram_jaccard

    texts = [_text(row) for row in rows]
    texts = [text for text in texts if text]
    samples = []
    for row, text in zip(rows, texts):
        samples.append({
            "case_id": row.get("case_id"),
            "happen_time": str(row.get("happen_time") or ""),
            "place": str(row.get("crime_address") or ""),
            "text_len": len(text),
            "summary": _case_summary(text),
        })
    pair_scores = []
    for i in range(min(12, len(texts))):
        for j in range(i + 1, min(12, len(texts))):
            pair_scores.append(bigram_jaccard(texts[i], texts[j]))
    sentences = [s for text in texts for s in _sentences(text)]
    counter = Counter(sentences)
    return {
        "case_type": rows[0].get("case_type") if rows else None,
        "total_cases": len(texts),
        "unique_texts": len(set(texts)),
        "sample": samples[:sample_n],
        "avg_bigram_jaccard": (round(sum(pair_scores) / len(pair_scores), 3)
                               if pair_scores else None),
        "sentences_total": len(sentences),
        "sentences_unique": len(counter),
        "sentence_dup_rate": (round(1 - len(counter) / len(sentences), 3)
                              if sentences else 0.0),
        "top_sentences": [[s[:80], n] for s, n in counter.most_common(5)],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--datasource-id", default="ds_4708fa373345")
    ap.add_argument("--type", type=int, default=2)
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    out = analyze(load_rows(args.tenant, args.datasource_id, args.type),
                  sample_n=args.limit)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    print(f"类型 {out['case_type']}：{out['total_cases']} 起，"
          f"原文唯一 {out['unique_texts']}，"
          f"平均 bigram Jaccard {out['avg_bigram_jaccard']}，"
          f"句子重复率 {out['sentence_dup_rate']:.1%}")
    print(f"抽样 {len(out['sample'])} 条：")
    for item in out["sample"]:
        print(f"\n#{item['case_id']} · {item['happen_time']} · {item['place']}")
        print(f"原文 {item['text_len']} 字 → 概要（{len(item['summary'])} 字）："
              f"{item['summary']}")
    print("\n最常重复句子：")
    for text, count in out["top_sentences"]:
        print(f"  ×{count} {text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
