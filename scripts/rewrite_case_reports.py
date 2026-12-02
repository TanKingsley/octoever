#!/usr/bin/env python3
"""重新生成 `case_report.report_content`，把雷同的警情叙述换成语料更多样的版本。

不碰 `case_info` / `case_victim` 的类型与画像字段，只改正文；默认 dry-run。

用法（仓库根目录）：

    # 先看样例与多样性指标，不写库
    .venv/bin/python scripts/rewrite_case_reports.py

    # 确认后写入（会先把旧正文备份到 data/backups/）
    .venv/bin/python scripts/rewrite_case_reports.py --apply

    # 同时重写 case_victim.victim_desc
    .venv/bin/python scripts/rewrite_case_reports.py --apply --with-victim-desc

🔴 跳过 `SIMILARITY_SEED_RANGE`（950100~950157）：那批正文承载正/硬负例场景，
   不能按通用模板重写。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

SEED_PATH = Path(__file__).resolve().parent / "seed_demo_case_db.py"


def _load_seed():
    spec = importlib.util.spec_from_file_location("_seed_demo_case_db", SEED_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stats(texts: list[str]) -> dict:
    texts = [str(t or "") for t in texts]
    lengths = [len(t) for t in texts if t]
    return {
        "count": len(texts),
        "avg_len": round(sum(lengths) / len(lengths), 1) if lengths else 0,
        "min_len": min(lengths) if lengths else 0,
        "max_len": max(lengths) if lengths else 0,
        "exact_dupes": len(texts) - len(set(texts)),
        "unique_prefix30": len({t[:30] for t in texts}),
        "unique_prefix60": len({t[:60] for t in texts}),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--datasource-id", default="ds_4708fa373345")
    ap.add_argument("--apply", action="store_true", help="真正写库；默认只预览")
    ap.add_argument("--with-victim-desc", action="store_true",
                    help="同时重写 case_victim.victim_desc")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条（调试）")
    ap.add_argument("--restore", default="",
                    help="从 --apply 生成的备份 JSON 回滚 case_report 正文")
    args = ap.parse_args()

    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    seed = _load_seed()
    init_meta_db()
    ds = get_datasource_store().get(args.tenant, args.datasource_id)
    if not ds:
        raise SystemExit(f"数据源不存在：{args.tenant}/{args.datasource_id}")
    engine = create_engine(compose_db_url(ds))

    if args.restore:
        backup = json.loads(Path(args.restore).read_text(encoding="utf-8"))
        with engine.begin() as conn:
            for rid, old in backup.items():
                conn.execute(text(
                    "UPDATE case_report SET report_content=:c WHERE report_id=:i"),
                    {"c": str(old or ""), "i": int(rid)})
        print(f"已从 {args.restore} 回滚 case_report {len(backup)} 行")
        return 0

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT r.report_id, r.case_id, r.report_content,
                   c.case_type, c.happen_time, c.total_loss_money, c.police_unit,
                   c.crime_address,
                   v.name, v.age, v.gender, v.occupation, v.is_alone
            FROM case_report r
            JOIN case_info c ON c.case_id = r.case_id AND c.delete_mark = 0
            LEFT JOIN case_victim v ON v.victim_id = r.victim_id
            WHERE r.delete_mark = 0
            ORDER BY r.report_id
        """)).all()
        if args.limit:
            rows = rows[:args.limit]

        old_texts: list[str] = []
        new_items: list[tuple[int, str]] = []
        sample_pairs: list[tuple[int, str, str]] = []
        for (rid, cid, old, ctype, happen, loss, unit, address,
             name, age, gender, occupation, alone) in rows:
            if seed._is_similarity_seed_case(cid):
                continue
            addr = str(address or "")
            case = {
                "case_type": int(ctype or 1), "happen_time": happen,
                "total_loss_money": loss, "police_unit": str(unit or ""),
                "crime_address": addr,
                "district": seed.district_of(addr), "street": seed.street_of(addr),
                "victim_age": age, "victim_gender": gender,
                "victim_occupation": occupation, "is_alone": alone,
            }
            new_text = seed.case_narrative(
                case, case_id=int(cid), victim=str(name or ""),
                salt=f"report:{int(rid)}")
            old_texts.append(str(old or ""))
            new_items.append((int(rid), new_text))
            if len(sample_pairs) < 3:
                sample_pairs.append((int(rid), str(old or ""), new_text))

        new_texts = [t for _, t in new_items]
        print("旧正文：", _stats(old_texts))
        print("新正文：", _stats(new_texts))
        print("\n样例：")
        for _, txt in new_items[:5]:
            print("-", txt)
        print("\n对照样例（旧 → 新）：")
        for rid, old, new in sample_pairs:
            print(f"\n#{rid} 旧：{old}\n#{rid} 新：{new}")

        victim_items: list[tuple[int, str]] = []
        if args.with_victim_desc:
            victims = conn.execute(text("""
                SELECT v.victim_id, v.case_id, v.name, v.age, v.gender,
                       v.occupation, v.is_alone,
                       c.case_type, c.happen_time, c.total_loss_money,
                       c.police_unit, c.crime_address
                FROM case_victim v
                JOIN case_info c ON c.case_id = v.case_id AND c.delete_mark = 0
                WHERE v.delete_mark = 0
                ORDER BY v.victim_id
            """)).all()
            for (vid, cid, name, age, gender, occupation, alone,
                 ctype, happen, loss, unit, address) in victims:
                if seed._is_similarity_seed_case(cid):
                    continue
                addr = str(address or "")
                case = {
                    "case_type": int(ctype or 1), "happen_time": happen,
                    "total_loss_money": loss, "police_unit": str(unit or ""),
                    "crime_address": addr,
                    "district": seed.district_of(addr),
                    "street": seed.street_of(addr),
                    "victim_age": age, "victim_gender": gender,
                    "victim_occupation": occupation, "is_alone": alone,
                }
                victim_items.append((
                    int(vid),
                    seed.case_narrative(case, case_id=int(cid),
                                        victim=str(name or ""),
                                        salt=f"victim:{int(vid)}")))

    if not args.apply:
        print(f"\n[dry-run] 将改写 case_report {len(new_items)} 行"
              + (f" · case_victim {len(victim_items)} 行" if victim_items else "")
              + "；加 --apply 才写库。")
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = Path(__file__).resolve().parent.parent / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / f"case_report_content_{stamp}.json"
    backup_path.write_text(json.dumps(
        {str(rid): old for (rid, _), old in zip(new_items, old_texts)},
        ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"旧正文已备份：{backup_path}")

    with engine.begin() as conn:
        for rid, new_text in new_items:
            conn.execute(text(
                "UPDATE case_report SET report_content=:c WHERE report_id=:i"),
                {"c": new_text, "i": rid})
        for vid, new_text in victim_items:
            conn.execute(text(
                "UPDATE case_victim SET victim_desc=:c WHERE victim_id=:i"),
                {"c": new_text, "i": vid})
    print(f"已更新 case_report {len(new_items)} 行"
          + (f" · case_victim {len(victim_items)} 行" if victim_items else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
