#!/usr/bin/env python3
"""B0-V0：类型治理离线 CSV + 语义类型组离线评估（不改产品库）。

## 三步

1. `export`：扫描业务库里的 distinct `case_type`，导出
   `raw_code / raw_name / case_count / canonical_label / group_hint / status /
   notes / sample_1..3` 到 CSV；
   - `canonical_label` / `group_hint` / `status` 留空，等人填；
   - 样例只放**掩码后的摘要**，⛔ 不写正文原文；
2. `import`：读人填好的 CSV，校验并落一份离线 JSON
   `data/type_governance_<ds>.json`（不是产品表）；
3. `group`：读离线 JSON，用 canonical_label 做 embedding，
   - 余弦 ≥ high ⇒ 同组；≤ low ⇒ 不同；中间灰区只打印，等人审；
   - 完全连接分组，避免 A~B、B~C 链式合并；
   - 可选 `--truth`：用真值正/硬负对子量「类型门放行率」。

## 不做

- ⛔ 不建产品表、不改 `case_type`、不改相似度引擎；
- ⛔ 不自动批准 LLM 提议（本版没有 LLM 提议）；
- ⛔ 不拿样例正文入库。

用法：

    # 1) 导出待治理清单
    .venv/bin/python scripts/type_governance_csv.py export \
      --out data/case_type_governance.csv

    # 2) 人工填 canonical_label / status=approved，然后导入
    .venv/bin/python scripts/type_governance_csv.py import \
      --csv data/case_type_governance.csv \
      --out data/type_governance.json

    # 3) 离线看语义分组 + 类型门放行率
    .venv/bin/python scripts/type_governance_csv.py group \
      --map data/type_governance.json \
      --truth scripts/demo_similarity_truth.json \
      --high 0.90 --low 0.75
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _p in (ROOT, SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from seed_demo_case_db import DATASOURCE_ID, TENANT  # noqa: E402
from octoever.entity_graph.implicit_features import mask_case_text  # noqa: E402

ALLOWED_STATUS = {"pending", "approved", "ignored", "merged", "unknown"}
CSV_COLS = [
    "raw_code", "raw_name", "case_count", "canonical_label", "group_hint",
    "status", "notes", "sample_1", "sample_2", "sample_3",
]


def _engine(tenant: str, datasource_id: str):
    from sqlalchemy import create_engine

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(tenant, datasource_id)
    if not ds:
        raise SystemExit(f"❌ 数据源不存在: {datasource_id}")
    return create_engine(compose_db_url(ds))


def _table_cols(engine, table: str) -> set[str]:
    from sqlalchemy import inspect
    from sqlalchemy.exc import SQLAlchemyError
    try:
        return {c["name"] for c in inspect(engine).get_columns(table)}
    except SQLAlchemyError:
        return set()


def _clean_sample(text: str) -> str:
    body = mask_case_text(str(text or ""))
    body = " ".join(body.split())
    return body[:160]


def cmd_export(args) -> int:
    from sqlalchemy import text

    args.samples = max(1, min(3, int(args.samples or 3)))
    engine = _engine(args.tenant, args.datasource_id)
    cols = _table_cols(engine, "case_info")
    if not cols or "case_type" not in cols:
        raise SystemExit("❌ case_info 缺 case_type 列")
    where = " WHERE c.delete_mark = 0" if "delete_mark" in cols else ""

    # 🆕 样例优先用报案正文/受害人描述，`case_summary` 常是类型级模板（多案完全相同），
    #    拿它做“类型判断”看不出子类差异。缺表/缺列才回 summary。
    text_parts: list[str] = []
    report_cols = _table_cols(engine, "case_report")
    if {"case_id", "report_content"} <= report_cols:
        report_del = (" AND r.delete_mark = 0"
                      if "delete_mark" in report_cols else "")
        text_parts.append(
            "(SELECT r.report_content FROM case_report r "
            f"WHERE r.case_id = c.case_id{report_del} "
            "ORDER BY r.report_id LIMIT 1)")
    victim_cols = _table_cols(engine, "case_victim")
    if {"case_id", "victim_desc"} <= victim_cols:
        victim_del = (" AND v.delete_mark = 0"
                      if "delete_mark" in victim_cols else "")
        text_parts.append(
            "(SELECT v.victim_desc FROM case_victim v "
            f"WHERE v.case_id = c.case_id{victim_del} "
            "ORDER BY v.victim_id LIMIT 1)")
    if "case_summary" in cols:
        text_parts.append("c.case_summary")
    summary_expr = ("COALESCE(" + ", ".join(text_parts) + ")"
                    if text_parts else "NULL")

    with engine.connect() as conn:
        counts = conn.execute(text(
            f"SELECT c.case_type, COUNT(*) AS n FROM case_info c{where} "
            "GROUP BY c.case_type ORDER BY n DESC, c.case_type ASC")).all()
        rows = conn.execute(text(
            f"SELECT c.case_id, c.case_type, {summary_expr} AS summary "
            f"FROM case_info c{where} ORDER BY c.case_id ASC")).all()
        names: dict[str, str] = {}
        dict_cols = _table_cols(engine, "case_type_dict")
        if {"type_code", "type_name"} <= dict_cols:
            for code, name in conn.execute(text(
                    "SELECT type_code, type_name FROM case_type_dict")).all():
                names[str(code)] = str(name or "")
    engine.dispose()

    samples: dict[str, list[str]] = defaultdict(list)
    for _cid, code, summary in rows:
        key = str(code)
        if len(samples[key]) >= args.samples or not summary:
            continue
        cleaned = _clean_sample(summary)
        if cleaned:
            samples[key].append(cleaned)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    total = sum(int(n) for _code, n in counts)
    with out.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLS)
        writer.writeheader()
        for code, n in counts:
            key = str(code)
            row = {
                "raw_code": key,
                "raw_name": names.get(key, ""),
                "case_count": int(n),
                "canonical_label": "",
                "group_hint": "",
                "status": "pending",
                "notes": "",
            }
            for i in range(args.samples):
                row[f"sample_{i + 1}"] = (
                    samples[key][i] if i < len(samples[key]) else "")
            writer.writerow(row)
    print(f"✅ 导出 {len(counts)} 个 distinct case_type / {total} 起案件 → {out}")
    print("   下一步：人工填 canonical_label；approved 行 status=approved；")
    print("   忽略/无法判断填 status=ignored/unknown。")
    return 0


def _read_csv(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def cmd_import(args) -> int:
    rows = _read_csv(Path(args.csv))
    if not rows:
        raise SystemExit("❌ CSV 为空")
    seen: set[str] = set()
    labels: dict[str, dict] = {}
    approved: dict[str, str] = {}
    errors: list[str] = []
    total = 0
    approved_cases = 0
    for idx, raw in enumerate(rows, 2):
        code = str(raw.get("raw_code") or "").strip()
        if not code:
            errors.append(f"第 {idx} 行缺 raw_code")
            continue
        if code in seen:
            errors.append(f"第 {idx} 行 raw_code 重复：{code}")
            continue
        seen.add(code)
        status = str(raw.get("status") or "pending").strip()
        if status == "pending" and str(raw.get("canonical_label") or "").strip():
            status = "approved"   # 填了规范名但没改状态 ⇒ 默认批准，省一次点击
        if status not in ALLOWED_STATUS:
            errors.append(f"第 {idx} 行 status 非法：{status}")
            continue
        label = str(raw.get("canonical_label") or "").strip()
        if status == "approved" and not label:
            errors.append(f"第 {idx} 行 approved 但 canonical_label 为空")
            continue
        try:
            count = int(float(str(raw.get("case_count") or 0)))
        except ValueError:
            count = 0
        total += count
        item = {
            "raw_name": str(raw.get("raw_name") or "").strip(),
            "canonical_label": label,
            "group_hint": str(raw.get("group_hint") or "").strip(),
            "status": status,
            "notes": str(raw.get("notes") or "").strip(),
            "case_count": count,
        }
        labels[code] = item
        if status == "approved":
            approved[code] = label
            approved_cases += count
    if errors:
        raise SystemExit("❌ 导入校验失败：\n  " + "\n  ".join(errors[:20]))
    coverage = (approved_cases / total) if total else 0.0
    payload = {
        "tenant_id": args.tenant,
        "datasource_id": args.datasource_id,
        "source_csv": str(args.csv),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "coverage": {
            "case_coverage": round(coverage, 4),
            "approved_cases": approved_cases,
            "total_cases": total,
            "approved_codes": len(approved),
            "total_codes": len(labels),
        },
        "labels": labels,
        "approved": approved,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(f"✅ 导入 {len(labels)} 个码 / approved {len(approved)} 个 → {out}")
    print(f"   案件覆盖率 {coverage:.1%}（{approved_cases}/{total}）")
    if coverage < args.min_coverage:
        print(f"⚠️ 低于建议门槛 {args.min_coverage:.0%}：语义类型组不应启用。")
    return 0


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return max(0.0, min(1.0, dot / (na * nb))) if na and nb else 0.0


def _group_labels(labels: list[str], vectors: dict[str, list[float]],
                  high: float, low: float) -> tuple[dict[str, list[str]],
                                                    list[dict]]:
    """完全连接分组；灰区**全量**记录（不参与合并，等人审）。"""
    ordered = sorted(labels)
    scores: dict[tuple[str, str], float] = {}
    grey: list[dict] = []
    for i, left in enumerate(ordered):
        for right in ordered[i + 1:]:
            score = _cosine(vectors[left], vectors[right])
            scores[(left, right)] = score
            if low < score < high:
                grey.append({"a": left, "b": right,
                             "cosine": round(score, 4)})
    groups: dict[str, list[str]] = {}
    for label in ordered:
        placed = False
        for members in groups.values():
            if all(scores.get(tuple(sorted((label, member))), 1.0) >= high
                   for member in members):
                members.append(label)
                placed = True
                break
        if not placed:
            groups[label] = [label]
    return groups, grey


def _truth_pairs(path: Path) -> tuple[set[tuple], set[tuple], list]:
    raw = json.loads(path.read_text("utf-8"))
    positive = {tuple(sorted(map(int, p))) for p in raw.get("positive_pairs", [])}
    hard = {tuple(sorted(map(int, p))) for p in raw.get("hard_negative_pairs", [])}
    return positive, hard, [int(c) for c in raw.get("case_ids", [])]


def cmd_group(args) -> int:
    payload = json.loads(Path(args.map).read_text("utf-8"))
    approved: dict[str, str] = payload.get("approved") or {}
    if not approved:
        raise SystemExit("❌ 没有 approved 的 canonical_label")
    labels = sorted(set(approved.values()))
    if not labels:
        raise SystemExit("❌ approved 规范名为空")

    # 🔴 B0 的 group_hint 优先：人工/自动提议已经说清“大类”，比短标签 embedding 可靠。
    #    embedding 只补**没有 group_hint**的码；这样 B0 治理直接决定召回，B1 只做兜底。
    hint_of: dict[str, str] = {}
    hint_groups: dict[str, list[str]] = defaultdict(list)
    for code in approved:
        item = (payload.get("labels") or {}).get(code) or {}
        hint = str(item.get("group_hint") or "").strip()
        if hint:
            hint_of[code] = hint
            hint_groups[hint].append(code)
    semantic_labels = sorted({
        label for code, label in approved.items() if code not in hint_of
    })

    groups: dict[str, list[str]] = {}
    grey: list[dict] = []
    if semantic_labels:
        from octoever.embedding import create_embedding_provider

        async def _embed():
            provider = create_embedding_provider()
            try:
                return await provider.embed(semantic_labels)
            finally:
                provider.close()

        vectors = dict(zip(semantic_labels, asyncio.run(_embed())))
        groups, grey = _group_labels(semantic_labels, vectors,
                                     args.high, args.low)
    label_group = {label: gid for gid, members in groups.items() for label in members}
    code_group: dict[str, str] = {}
    for code, label in approved.items():
        hint = hint_of.get(code)
        if hint:
            code_group[code] = f"hint:{hint}"
        else:
            code_group[code] = (label_group.get(label)
                                or f"exact:{code}")
    result = {
        "labels": labels,
        "semantic_labels": semantic_labels,
        # 兼容旧字段；真正的 code 分组看 hint_groups / code_group
        "groups": groups,
        "semantic_groups": groups,
        "hint_groups": {k: sorted(v) for k, v in hint_groups.items()},
        "code_group": dict(sorted(code_group.items())),
        "hint_codes": len(hint_of),
        "approved_codes": len(approved),
        "hint_coverage": round(len(hint_of) / len(approved), 4) if approved else 0.0,
        "grey_pairs": sorted(grey, key=lambda x: (-x["cosine"], x["a"], x["b"]))[:50],
        "grey_pair_count": len(grey),
        "high": args.high,
        "low": args.low,
        "map": str(args.map),
    }

    if args.truth:
        positive, hard, ids = _truth_pairs(Path(args.truth))
        if args.cases_json:
            # 合成 fixture：案件不落业务库，直接读 case_id → raw_code。
            raw = json.loads(Path(args.cases_json).read_text("utf-8"))
            items = raw.get("cases") if isinstance(raw, dict) else raw
            type_of = {
                int(item["case_id"]): str(item.get("raw_code") or "")
                for item in (items or [])
                if item.get("case_id") is not None
            }
        else:
            import eval_case_clusters as E

            rows = E._fetch_cases(ids, args.tenant, args.datasource_id)
            type_of = {cid: str(int(row["case_type"])) for cid, row in rows.items()
                       if row.get("case_type") is not None}

        def key(cid: int) -> str:
            code = type_of.get(cid)
            return code_group.get(code, f"exact:{code}") if code else "missing"

        pos_allowed = sum(1 for a, b in positive if key(a) == key(b))
        hard_passed = sum(1 for a, b in hard if key(a) == key(b))
        result["truth"] = {
            "path": str(args.truth),
            "positive_pairs": len(positive),
            "positive_gate_allowed": pos_allowed,
            "positive_gate_recall": (pos_allowed / len(positive)) if positive else None,
            "hard_negative_pairs": len(hard),
            "hard_negative_gate_passed": hard_passed,
            "hard_negative_gate_pass_rate": (hard_passed / len(hard)) if hard else None,
            "note": "只量类型门放行，不量相似度分数；硬负例同码同组是正常的，后面靠 eps。",
        }

    out = json.dumps(result, ensure_ascii=False, indent=2)
    print(out)
    if args.json_out:
        path = Path(args.json_out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(out + "\n", encoding="utf-8")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default=TENANT)
    ap.add_argument("--datasource-id", default=DATASOURCE_ID)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("export", help="导出待治理 CSV")
    ex.add_argument("--out", default="data/case_type_governance.csv")
    ex.add_argument("--samples", type=int, default=3)

    im = sub.add_parser("import", help="导入人填好的 CSV")
    im.add_argument("--csv", default="data/case_type_governance.csv")
    im.add_argument("--out", default="data/type_governance.json")
    im.add_argument("--min-coverage", type=float, default=0.80)

    gr = sub.add_parser("group", help="离线语义分组 + 类型门评估")
    gr.add_argument("--map", default="data/type_governance.json")
    gr.add_argument("--truth", default=None)
    gr.add_argument("--cases-json", default=None,
                    help="合成 fixture：{'cases':[{'case_id':1,'raw_code':'101'}]}；不给则查业务库")
    gr.add_argument("--high", type=float, default=0.90)
    gr.add_argument("--low", type=float, default=0.75)
    gr.add_argument("--json-out", default=None)

    args = ap.parse_args()
    return {"export": cmd_export, "import": cmd_import,
            "group": cmd_group}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
