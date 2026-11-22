#!/usr/bin/env python3
"""给公安演示库补「实体归一真值」（E7 实体归一的数据前提与真值）。

## 为什么需要它

演示库的嫌疑人是**随机生成**的：姓名、证件号、号码各自独立随机，
⇒ 「两个节点其实是同一个人」在演示库里**一次也不会出现**，归一功能画得出来、
但没有东西归一，更谈不上召回/误报的度量。

本脚本追加**已知**的四组人（确定性，跑几次都一样）：

| 组 | 关系 | 期望 |
|---|---|---|
| `940001` / `940002`（不同案件） | 同证件号（姓名/生日也同） | ✅ 1 个候选，规则 `id_card` |
| `940005` / `940006`（不同案件） | 证件号都空，姓名 + 生日同 | ✅ 1 个候选，规则 `name_birth` |
| `940003` / `940004` | 号码相同，证件号都存在且不同 | 🚫 **不出候选**，记一条 `guards`（降级为关联） |
| `940009` / `940010` | 姓名同、证件号都空、**生日不同** | 🚫 不出候选（"不相等"≠"不适用"） |

## 幂等与边界

- 只追加 `suspect_id ≥ 940000` 的行；
- `seed_meta["merges_v1"]` 存在 ⇒ 直接退出；已存在 940000 但无标记 ⇒ 中止；
- `--dry-run` 只打印计划、`--verify` 只按真值跑 `resolve.match_rows`（**与生产同一份**比对逻辑）。
- 真值写到 `scripts/demo_case_merge_truth.json`。

🔴 只连「空间默认数据源」，不读也不写 `.env` 明文。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"
SCHEMA = "anti_fraud_case"
KEY = "merges_v1"
TRUTH_PATH = Path(__file__).resolve().parent / "demo_case_merge_truth.json"
BASE = 940000

#: 同一模板重复的字段（写库与真值共用一份，⛔ 两处各写一套会悄悄漂移）。
_COMMON = {
    "alias": "", "gender": 1, "native_place": "福建省安溪县",
    "current_address": "浙江省杭州市西湖区出租房1号",
    # 🔴 `suspect_role` 是**码值**（1~6），不是可读名 —— 写名字会在 INSERT 时 1366 报错。
    "suspect_role": 2, "arrest_status": 0, "arrest_time": None,
    "involve_money": 100000, "remark": "实体归一演示行。",
    "delete_mark": 0,
}


def _person(suspect_id: int, case_id: int, name: str, id_card: str,
            phone: str, birth: str) -> dict:
    row = dict(_COMMON)
    row.update({
        "suspect_id": suspect_id, "case_id": case_id, "name": name,
        "id_card": id_card, "phone": phone,
        "birth": date.fromisoformat(birth),
        "create_at": datetime(2026, 4, 1, 9, 0),   # noqa: DTZ001
        "update_at": datetime(2026, 4, 1, 9, 0),   # noqa: DTZ001
    })
    return row


#: 8 行 / 4 组。🔴 证件号刻意不用真实格式（演示库），但长度与位数足够触发归一。
PEOPLE = [
    # ✅ 同证件号（跨案件 900100 / 900101）
    _person(940001, 900100, "王归一", "330102199001019999", "1708000001", "1990-01-01"),
    _person(940002, 900101, "王归一", "330102199001019999", "1708000002", "1990-01-01"),
    # 🚫 号码相同但证件号不同：应被否决并记 guards
    _person(940003, 900102, "陈冲突", "330102198801018888", "1708000003", "1988-01-01"),
    _person(940004, 900100, "陈冲突二", "110102198801018888", "1708000003", "1988-01-01"),
    # ✅ 证件号都空，姓名 + 生日同（跨案件 900100 / 900101）
    _person(940005, 900100, "李同名", "", "1708000005", "1988-08-08"),
    _person(940006, 900101, "李同名", "", "1708000006", "1988-08-08"),
    # 🚫 姓名同、证件号都空、生日不同：不是同一个人
    _person(940009, 900102, "赵空卡", "", "1708000009", "1985-05-05"),
    _person(940010, 900100, "赵空卡", "", "1708000010", "1986-06-06"),
]

EXPECTED_CANDIDATES = [
    {"node_ids": ["suspect:940001", "suspect:940002"], "rule": "id_card"},
    {"node_ids": ["suspect:940005", "suspect:940006"], "rule": "name_birth"},
]
EXPECTED_GUARDS = {"phone": 1}


def _truth() -> dict:
    return {
        "generated": "2026-11-20",
        "schema": SCHEMA,
        "seed_base": BASE,
        "people": [{"suspect_id": p["suspect_id"], "case_id": p["case_id"],
                    "name": p["name"], "id_card": p["id_card"],
                    "phone": p["phone"], "birth": p["birth"].isoformat()}
                   for p in PEOPLE],
        "expected": {"candidates": EXPECTED_CANDIDATES,
                     "guards": EXPECTED_GUARDS},
        "notes": "940003/940004 号码同但证件号冲突 ⇒ 只记 guards；"
                 "940009/940010 姓名同生日不同 ⇒ 不出候选。",
    }


def _rows() -> dict[str, dict[str, dict]]:
    """真值 → `match_rows` 需要的形状（与库里插入的是同一份常量）。"""
    return {"suspect": {f"suspect:{p['suspect_id']}": {
        "name": p["name"], "id_card": p["id_card"], "phone": p["phone"],
        "birth": p["birth"].isoformat()} for p in PEOPLE}}


def _verify() -> dict:
    from octoever.entity_graph import resolve
    from octoever.entity_graph.domain_pack import DEFAULT_PACK

    out = resolve.match_rows(DEFAULT_PACK.merge_rules, _rows(),
                            fields_by_type={"suspect": {"name", "id_card",
                                                        "phone", "birth"}})
    got_pairs = [{"node_ids": c["node_ids"], "rule": c["rule"]}
                 for c in out["candidates"]]
    got_guards = {g["key"]: g["count"] for g in out["guards"]}
    print(f"  期望候选 {EXPECTED_CANDIDATES}")
    print(f"  实得候选 {got_pairs}")
    print(f"  期望 guards {EXPECTED_GUARDS}；实得 {got_guards}")
    ok = (got_pairs == EXPECTED_CANDIDATES
          and all(got_guards.get(k) == v for k, v in EXPECTED_GUARDS.items()))
    return {"candidates": got_pairs, "guards": got_guards, "ok": ok}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true", help="只按真值跑比对逻辑核对")
    args = ap.parse_args()

    truth = _truth()
    if args.verify:
        truth["rule_check"] = _verify()
        TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n")
        return 0 if truth["rule_check"]["ok"] else 1

    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(TENANT, DATASOURCE_ID)
    if not ds:
        print(f"❌ 数据源不存在: {DATASOURCE_ID}（租户 {TENANT}）")
        return 1
    parts = dict(ds)
    if parts.get("db_type") == "sqlite":
        print("❌ 本脚本面向 MySQL 演示库。")
        return 1
    parts["db_name"] = SCHEMA
    engine = create_engine(compose_db_url(parts))
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS `seed_meta` ("
                "`k` varchar(64) NOT NULL, `v` varchar(255) NOT NULL DEFAULT '', "
                "`update_at` datetime DEFAULT NULL, PRIMARY KEY (`k`)) "
                "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"))
        with engine.connect() as conn:
            cases = {r[0] for r in conn.execute(text(
                "SELECT case_id FROM case_info WHERE case_id IN (900100, 900101, 900102)"))}
            cols = {r[0] for r in conn.execute(text(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA=:s AND TABLE_NAME='case_suspect'"), {"s": SCHEMA})}
            done = conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"),
                                {"k": KEY}).scalar()
            exists = conn.execute(text(
                "SELECT 1 FROM case_suspect WHERE suspect_id=:i"),
                {"i": BASE + 1}).scalar()
        missing_cases = {p["case_id"] for p in PEOPLE} - cases
        if missing_cases:
            print(f"❌ 演示库缺少案件 {sorted(missing_cases)} —— 先跑 seed_demo_case_db.py")
            return 1
        need = set(PEOPLE[0])
        missing_cols = need - cols
        if missing_cols:
            print(f"❌ case_suspect 缺少列 {sorted(missing_cols)}，本脚本会悄悄丢字段，中止")
            return 1
        if args.dry_run:
            print(f"[dry] 追加 {len(PEOPLE)} 行 case_suspect（suspect_id "
                  f"{BASE + 1} 起，案件 {sorted(cases)}）")
            print(f"[dry] 期望候选 {EXPECTED_CANDIDATES}；guards {EXPECTED_GUARDS}")
            return 0
        if done:
            print(f"  · seed_meta[{KEY}] 已存在，跳过插入")
            TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n")
            return 0
        if exists:
            print(f"❌ 已存在 suspect_id={BASE + 1} 但没有 seed_meta 标记，先人工核对")
            return 1
        cols = [c for c in PEOPLE[0] if c in cols]
        col_sql = ", ".join(f"`{c}`" for c in cols)
        val_sql = ", ".join(f":{c}" for c in cols)
        with engine.begin() as conn:
            conn.execute(text(
                f"INSERT INTO case_suspect ({col_sql}) VALUES ({val_sql})"),
                [{c: p[c] for c in cols} for p in PEOPLE])
            conn.execute(text(
                "INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                {"k": KEY, "v": f"{len(PEOPLE)} rows", "t": datetime.now()})  # noqa: DTZ005
        print(f"  + case_suspect: {len(PEOPLE)} 行（suspect_id "
              f"{min(p['suspect_id'] for p in PEOPLE)}~"
              f"{max(p['suspect_id'] for p in PEOPLE)}）")
        print(f"  · seed_meta[{KEY}] 已写入")
        TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n")
        print(f"  · 真值 → {TRUTH_PATH}")
        print("  ⚠️ 生效要重启 :8000")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
