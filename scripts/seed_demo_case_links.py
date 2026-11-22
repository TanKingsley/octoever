#!/usr/bin/env python3
"""给公安演示库补「跨案共享实体」（E6 串并案的数据前提与真值）。

## 为什么需要它

`seed_demo_case_rings.py` 的 8 个团伙是**互相独立**的：号码不同、账户各管各的，
⇒ 「同一个实体连着多起案件」在演示库里**一次也不会出现**，串并案功能画得出来、
但**没有东西可串**，更谈不上召回/误报的度量。

本脚本追加**已知**的跨案共享（确定性，跑几次都一样）：

- **共用号码** `1709000001`：团伙 0 与团伙 1 的成员都与它通话（桥 = 号码，跨 2 起案件）；
- **共用账户** `6222000000000001`：团伙 0/1/2 的收款账户都向它归集（桥 = 账户，跨 3 起案件）。

两者**共享同一批嫌疑人**（号码挂在 0/1 的成员上、账户也挂 0/1/2 的成员上）⇒ 按
`cluster.find` 的合并规则，应得到 **1 个组、3 起案件**（不是 2 个组）。

## 幂等与边界

- 只追加 `call_id ≥ 910000` / `flow_id ≥ 920000` / `account_id ≥ 930000` 的行；
- `seed_meta["links_v1"]` 存在 ⇒ 直接退出；已存在 910000 但无标记 ⇒ 中止；
- `--dry-run` 只打印计划、`--verify` 只按真值重建迷你图并跑 `cluster.find`。
- 真值写到 `scripts/demo_case_link_truth.json`。

🔴 只连「空间默认数据源」，不读也不写 `.env` 明文。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"
SCHEMA = "anti_fraud_case"
KEY = "links_v1"
TRUTH_PATH = Path(__file__).resolve().parent / "demo_case_link_truth.json"

CASE_IDS = [900100, 900101, 900102]
SHARED_PHONE = "1709000001"
SHARED_ACCOUNT = "6222000000000001"
CALL_BASE = 910000
FLOW_BASE = 920000
ACCOUNT_BASE = 930000


def _plan(conn) -> tuple[list[dict], list[dict], list[dict], dict]:
    """从库里读出三个团伙的成员，生成要追加的行 + 真值。"""
    from sqlalchemy import text

    calls: list[dict] = []
    accounts: list[dict] = []
    flows: list[dict] = []
    members: dict[int, list[dict]] = {}
    for case_id in CASE_IDS:
        members[case_id] = [dict(r._mapping) for r in conn.execute(text(
            "SELECT suspect_id, phone FROM case_suspect WHERE case_id=:c "
            "ORDER BY suspect_id LIMIT 2"), {"c": case_id})]
        if not members[case_id]:
            raise SystemExit(f"❌ 案件 {case_id} 没有嫌疑人 —— 先跑 seed_demo_case_rings.py")

    for i, case_id in enumerate(CASE_IDS[:2]):
        first, second = members[case_id][0], members[case_id][1]
        for j, (a, b) in enumerate((
                (first["phone"], SHARED_PHONE),
                (SHARED_PHONE, second["phone"]))):
            calls.append({
                "call_id": CALL_BASE + i * 2 + j, "case_id": case_id,
                "suspect_id": first["suspect_id"], "caller_phone": a, "callee_phone": b,
                "call_time": datetime(2026, 2, 1 + i, 10 + j, 15),  # noqa: DTZ001
                "duration_sec": 120 + 30 * j, "call_type": 1, "tower_location": "",
                "is_key_call": 1,
            })

    for i, case_id in enumerate(CASE_IDS):
        accounts.append({
            "account_id": ACCOUNT_BASE + i, "case_id": case_id,
            "suspect_id": members[case_id][0]["suspect_id"], "account_type": 1,
            "account_no": SHARED_ACCOUNT, "account_name": "共用收款账户",
            "bank_name": "中国工商银行", "register_phone": SHARED_PHONE,
        })
        collector = conn.execute(text(
            "SELECT account_no FROM case_account WHERE case_id=:c "
            "ORDER BY account_id DESC LIMIT 1"), {"c": case_id}).scalar()
        flows.append({
            "flow_id": FLOW_BASE + i, "case_id": case_id, "victim_id": None,
            "suspect_id": members[case_id][0]["suspect_id"],
            "transfer_time": datetime(2026, 3, 1 + i, 14, 0),  # noqa: DTZ001
            "transfer_money": 88000 + i * 11000, "pay_account": collector or "",
            "receive_account": SHARED_ACCOUNT, "pay_bank": "", "receive_bank": "",
            "transfer_type": 1, "flow_no": f"LINK{i}", "fund_tag": 1,
            "create_at": datetime(2026, 3, 1, 14, 0),  # noqa: DTZ001
            "update_at": datetime(2026, 3, 1, 14, 0),  # noqa: DTZ001
            "delete_mark": 0,
        })

    truth = {
        "generated": "2026-11-20",
        "schema": SCHEMA,
        "shared_phone": {"value": SHARED_PHONE, "cases": CASE_IDS[:2]},
        "shared_account": {"value": SHARED_ACCOUNT, "cases": CASE_IDS},
        "members": {str(c): [m["suspect_id"] for m in members[c]] for c in CASE_IDS},
        # 两个桥共享嫌疑人 ⇒ 合并后应是 1 组 / 3 起案件（⛔ 2 组）。
        "expected": {"clusters": 1, "cases": [f"case:{c}" for c in CASE_IDS]},
    }
    return calls, accounts, flows, truth


def _verify(truth: dict) -> dict:
    """按真值重建迷你结果图并跑 `cluster.find`（不经过模型）。"""
    from octoever.entity_graph.cluster import find
    from octoever.entity_graph.graph import ResultGraph

    g = ResultGraph()
    for case_id in CASE_IDS:
        g.add_node(f"case:{case_id}", node_type="case", label=str(case_id), step_id=0)
        for sid in truth["members"][str(case_id)]:
            g.add_node(f"suspect:{sid}", node_type="suspect", label=str(sid), step_id=0)
            g.add_edge("involved_case", f"suspect:{sid}", f"case:{case_id}", step_id=0)
    g.add_node(f"phone:{SHARED_PHONE}", node_type="phone", label=SHARED_PHONE, step_id=0)
    g.add_node(f"account:{SHARED_ACCOUNT}", node_type="account",
               label=SHARED_ACCOUNT, step_id=0)
    for case_id in CASE_IDS[:2]:
        for sid in truth["members"][str(case_id)]:
            g.add_edge("holds_phone", f"suspect:{sid}", f"phone:{SHARED_PHONE}", step_id=0)
    for case_id in CASE_IDS:
        for sid in truth["members"][str(case_id)]:
            g.add_edge("owns_account", f"suspect:{sid}",
                       f"account:{SHARED_ACCOUNT}", step_id=0)
    out = find(g)
    got = out["clusters"]
    print(f"  期望：1 组 / {len(CASE_IDS)} 起案件；实得：{len(got)} 组")
    for c in got:
        print(f"    · {c['label']}  nodes={c['size']}  cases={len(c['cases'])}")
    return {"clusters": len(got),
            "cases": got[0]["cases"] if got else [],
            "ok": len(got) == truth["expected"]["clusters"]
            and bool(got) and got[0]["cases"] == truth["expected"]["cases"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true", help="只按真值重建迷你图核对")
    args = ap.parse_args()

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
            calls, accounts, flows, truth = _plan(conn)
        if args.dry_run:
            print(f"[dry] 共用号码 {SHARED_PHONE}：+{len(calls)} 条通话")
            print(f"[dry] 共用账户 {SHARED_ACCOUNT}：+{len(accounts)} 条 case_account、"
                  f"+{len(flows)} 条流水")
            print(f"[dry] 真值 → {TRUTH_PATH}")
            return 0

        if args.verify:
            truth["rule_check"] = _verify(truth)
            TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n")
            return 0 if truth["rule_check"]["ok"] else 1

        with engine.connect() as conn:
            done = conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"),
                                {"k": KEY}).scalar()
            exists = conn.execute(text(
                "SELECT 1 FROM case_call_record WHERE call_id=:i"),
                {"i": CALL_BASE}).scalar()
        if done:
            print(f"  · seed_meta[{KEY}] 已存在，跳过插入")
        elif exists:
            print("❌ 已存在 call_id=910000 但没有 seed_meta 标记，先人工核对")
            return 1
        else:
            with engine.begin() as conn:
                conn.execute(text(
                    "INSERT INTO case_call_record (call_id, case_id, suspect_id, "
                    "caller_phone, callee_phone, call_time, duration_sec, call_type, "
                    "tower_location, is_key_call) VALUES (:call_id, :case_id, "
                    ":suspect_id, :caller_phone, :callee_phone, :call_time, "
                    ":duration_sec, :call_type, :tower_location, :is_key_call)"), calls)
                conn.execute(text(
                    "INSERT INTO case_account (account_id, case_id, suspect_id, "
                    "account_type, account_no, account_name, bank_name, register_phone) "
                    "VALUES (:account_id, :case_id, :suspect_id, :account_type, "
                    ":account_no, :account_name, :bank_name, :register_phone)"), accounts)
                conn.execute(text(
                    "INSERT INTO case_fund_flow (flow_id, case_id, victim_id, suspect_id, "
                    "transfer_time, transfer_money, pay_account, receive_account, "
                    "pay_bank, receive_bank, transfer_type, flow_no, fund_tag, "
                    "create_at, update_at, delete_mark) VALUES (:flow_id, :case_id, "
                    ":victim_id, :suspect_id, :transfer_time, :transfer_money, "
                    ":pay_account, :receive_account, :pay_bank, :receive_bank, "
                    ":transfer_type, :flow_no, :fund_tag, :create_at, :update_at, "
                    ":delete_mark)"), flows)
                conn.execute(text(
                    "INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                    {"k": KEY, "v": f"{len(calls)} calls / {len(accounts)} accounts / "
                                     f"{len(flows)} flows",
                     "t": datetime.now()})  # noqa: DTZ005
            print(f"  + case_call_record: {len(calls)} 行")
            print(f"  + case_account: {len(accounts)} 行")
            print(f"  + case_fund_flow: {len(flows)} 行")
            print(f"  · seed_meta[{KEY}] 已写入")
        truth["rule_check"] = _verify(truth)
        TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n")
        print(f"✅ 真值已写 {TRUTH_PATH}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
