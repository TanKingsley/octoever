#!/usr/bin/env python3
"""给公安演示库补「可识别的团伙结构」（E5 标签的数据前提）。

## 为什么需要它

实测：`case_fund_flow` 50000 行里有 **50000 个不同的收/付款账号**，能对上
`case_account.account_no` 的只有 74 行；每个账户的"累计/频次/夜间"全是 1。
⇒ 按账户判定的标签（大额流入 / 夜间活跃 / 资金归集）在现有数据上**恒不命中**，
做出来的 E5 演示不出来。

本脚本追加 8 个**结构完整**的团伙（确定性随机，跑几次都一样）：

- 每个团伙 4 名成员，互打高频电话（每人 ~60~80 次 ⇒ 「高频通话」可命中）；
- 6 名受害人向 3 张"过渡卡"转账，过渡卡再归集到 1 张"收款卡"
  （⇒ 「资金归集」≥3 个付款方、「大额资金流入」累计 ≥30 万）；
- 每笔都有时间，夜间（22:00~05:59）占比 ~40%（⇒ 「夜间活跃」）；
- 账户号**同时写进** `case_account` 与流水，不再像随机数据那样对不上。

## 幂等与边界

- 只追加 `case_id` 从 900100 起、ID 段 900xxx 的行；**不删不改**既有数据；
- `seed_meta["rings_v1"]` 存在 ⇒ 直接退出；
- 带 `--dry-run` 只打印计划；
- 真值表写到 `scripts/demo_ring_truth.json`（E5 阈值校准与 E6 串并案共用）。

🔴 只连「空间默认数据源」，不读也不写 `.env` 明文。
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"
SCHEMA = "anti_fraud_case"
KEY = "rings_v1"
TRUTH_PATH = Path(__file__).resolve().parent / "demo_ring_truth.json"

RINGS = 8
MEMBERS = 4
VICTIMS = 6
MULES = 3                      # 每个团伙 3 张过渡卡 + 1 张收款卡
CASE_BASE = 900100
SUSPECT_BASE = 901000
VICTIM_BASE = 902000
ACCOUNT_BASE = 903000
CARD_BASE = 904000
CALL_BASE = 905000
FLOW_BASE = 906000
REL_BASE = 907000
CHAIN_BASE = 908000

RNG = random.Random(20261119)
BANKS = ("工商银行", "农业银行", "建设银行", "中国银行", "邮储银行", "招商银行")
CITIES = ("杭州市西湖区", "杭州市余杭区", "宁波市海曙区", "温州市鹿城区",
          "金华市婺城区", "绍兴市越城区")
SURNAMES = ("陈", "林", "黄", "吴", "郑", "王", "李", "张", "刘", "蔡")


def _phone(prefix: str, ring: int, slot: int) -> str:
    return f"{prefix}{ring:03d}{slot:04d}"


def _acct(ring: int, slot: int) -> str:
    return f"62{2026}{ring:04d}{slot:03d}{RNG.randint(100000, 999999)}"


def _id_card(ring: int, slot: int) -> str:
    return f"3301{ring:02d}{slot:04d}{RNG.randint(10, 99)}0{RNG.randint(1000, 9999)}"


def _when(day: int, *, night: bool) -> datetime:
    base = datetime(2026, 9, 1) + timedelta(days=day)
    hour = RNG.choice((22, 23, 0, 1, 2, 3, 4, 5)) if night else RNG.choice((9, 10, 13, 14, 15, 16, 19, 20))
    return base.replace(hour=hour, minute=RNG.randint(0, 59), second=RNG.randint(0, 59))


def build() -> tuple[dict[str, list[dict]], dict]:
    rows: dict[str, list[dict]] = {
        "case_info": [], "case_suspect": [], "case_victim": [],
        "case_account": [], "case_bank_card": [], "case_call_record": [],
        "case_fund_flow": [], "case_suspect_relation": [], "case_transfer_chain": [],
    }
    truth: dict = {"note": "由 scripts/seed_demo_case_rings.py 生成；确定性，重跑同值。",
                   "rings": []}
    now = datetime(2026, 11, 19, 3, 0, 0)
    call_id, flow_id, rel_id, chain_id = CALL_BASE, FLOW_BASE, REL_BASE, CHAIN_BASE

    for i in range(RINGS):
        ring = i + 1
        case_id = CASE_BASE + i
        members = [f"成员{ring}{j + 1}" for j in range(MEMBERS)]
        member_phones = [_phone("1700", i, j) for j in range(MEMBERS)]
        victim_phones = [_phone("1710", i, k) for k in range(VICTIMS)]
        mule_accts = [_acct(i, m) for m in range(MULES)]
        idle_acct = _acct(i, 4)          # 第 4 名成员名下的"哑账户"（无流水，作对照）
        collect_acct = _acct(i, 9)
        victim_accts = [_acct(i, 20 + k) for k in range(VICTIMS)]
        suspect_ids = [SUSPECT_BASE + i * 10 + j for j in range(MEMBERS)]

        loss = Decimal("0")
        rows["case_info"].append({
            "case_id": case_id, "case_code": f"RING-2026-{ring:03d}",
            "case_name": f"“{SURNAMES[i]}氏团伙”电信网络诈骗案（演示团伙 {ring}）",
            "case_type": 6, "case_level": 2,
            "crime_address": CITIES[i % len(CITIES)],
            "happen_time": _when(i, night=False), "file_time": _when(i + 20, night=False),
            "close_time": None, "case_status": 2,
            "police_unit": "杭州市公安局刑侦支队", "handler_police": "演示民警",
            "handler_police_id": 1, "total_loss_money": loss,
            "suspect_count": MEMBERS, "victim_count": VICTIMS,
            "case_summary": ("演示用团伙：成员互打高频电话，受害人资金经 3 张过渡卡"
                             "归集到 1 张收款卡，部分交易发生在夜间。"),
            "create_at": now, "update_at": now, "delete_mark": 0,
        })

        for j, sid in enumerate(suspect_ids):
            rows["case_suspect"].append({
                "suspect_id": sid, "case_id": case_id,
                "name": f"{SURNAMES[i]}{chr(0x4E00 + i * 7 + j)}某",
                "alias": f"团伙{ring}号{j + 1}", "id_card": _id_card(i, j),
                "phone": member_phones[j], "gender": 1 if j % 2 == 0 else 2,
                "birth": datetime(1985 + j, 1 + (i + j) % 12, 1 + (i * 3 + j) % 27).date(),
                "native_place": CITIES[(i + j) % len(CITIES)],
                "current_address": CITIES[(i + j) % len(CITIES)],
                "suspect_role": 1 if j == 0 else 2, "arrest_status": 1 if j < 2 else 2,
                "involve_money": Decimal(RNG.randint(20000, 200000)),
                "create_at": now, "update_at": now, "delete_mark": 0,
            })
            rows["case_account"].append({
                "account_id": ACCOUNT_BASE + i * 100 + j, "case_id": case_id,
                "suspect_id": sid, "account_type": 1,
                "account_no": mule_accts[j] if j < MULES else idle_acct,
                "account_name": f"{SURNAMES[i]}某", "bank_name": BANKS[(i + j) % len(BANKS)],
                "register_phone": member_phones[j], "freeze_status": 1 if j == 0 else 0,
                "freeze_time": now if j == 0 else None,
                "total_in_flow": Decimal("0"), "total_out_flow": Decimal("0"),
                "risk_level": 3, "create_at": now, "update_at": now, "delete_mark": 0,
            })
            rows["case_bank_card"].append({
                "card_id": CARD_BASE + i * 10 + j, "account_id": ACCOUNT_BASE + i * 100 + j,
                "case_id": case_id, "suspect_id": sid,
                "card_no": f"6228{2026}{i:04d}{j:03d}{RNG.randint(10000, 99999)}",
                "bank_name": BANKS[(i + j) % len(BANKS)],
                "open_branch": f"{CITIES[(i + j) % len(CITIES)]}支行",
                "open_time": datetime(2025, 1 + (i + j) % 12, 1 + j), "card_status": 1,
                "credit_limit": Decimal(RNG.choice((5000, 20000, 50000))),
                "is_first_card": 1 if j == 0 else 0,
                "create_at": now, "update_at": now, "delete_mark": 0,
            })

        # 收款卡（团伙头目名下）
        rows["case_account"].append({
            "account_id": ACCOUNT_BASE + i * 100 + 9, "case_id": case_id,
            "suspect_id": suspect_ids[0], "account_type": 1, "account_no": collect_acct,
            "account_name": f"{SURNAMES[i]}某", "bank_name": BANKS[i % len(BANKS)],
            "register_phone": member_phones[0], "freeze_status": 0, "freeze_time": None,
            "total_in_flow": Decimal("0"), "total_out_flow": Decimal("0"),
            "risk_level": 4, "create_at": now, "update_at": now, "delete_mark": 0,
        })

        # 受害人与其付款账户
        for k, vid_off in enumerate(range(VICTIMS)):
            vid = VICTIM_BASE + i * 10 + vid_off
            amount = Decimal(RNG.randint(8000, 50000))
            loss += amount
            rows["case_victim"].append({
                "victim_id": vid, "case_id": case_id,
                "name": f"{SURNAMES[(i + k) % len(SURNAMES)]}某{k + 1}",
                "id_card": _id_card(i, 20 + k), "phone": victim_phones[k],
                "age": RNG.randint(24, 68), "gender": 1 if k % 2 == 0 else 2,
                "address": CITIES[(i + k) % len(CITIES)], "loss_money": amount,
                "report_time": _when(i + 25 + k, night=False), "report_way": 2,
                "harm_level": 2,
                "victim_desc": "接到冒充客服/投资导师电话后转账（演示数据）。",
                "create_at": now, "update_at": now, "delete_mark": 0,
            })
            rows["case_account"].append({
                "account_id": ACCOUNT_BASE + i * 100 + 20 + k, "case_id": case_id,
                # 库结构：case_account.suspect_id 是 NOT NULL + 外键。受害人账户
                # 挂到本团伙头目名下（既有 5 万行数据也是这么挂的），account_type=2 区分。
                "suspect_id": suspect_ids[0], "account_type": 2,
                "account_no": victim_accts[k],
                "account_name": f"{SURNAMES[(i + k) % len(SURNAMES)]}某{k + 1}",
                "bank_name": BANKS[(i + k) % len(BANKS)],
                "register_phone": victim_phones[k], "freeze_status": 0, "freeze_time": None,
                "total_in_flow": Decimal("0"), "total_out_flow": Decimal("0"),
                "risk_level": 0, "create_at": now, "update_at": now, "delete_mark": 0,
            })

        # ---- 高频互打：每对成员 10~15 次，双向 ----
        for a in range(MEMBERS):
            for b in range(MEMBERS):
                if a == b:
                    continue
                for _ in range(10 + (i + a + b) % 6):
                    rows["case_call_record"].append({
                        "call_id": call_id, "case_id": case_id,
                        "suspect_id": suspect_ids[a],
                        "caller_phone": member_phones[a], "callee_phone": member_phones[b],
                        "call_time": _when(RNG.randint(0, 70), night=RNG.random() < 0.35),
                        "duration_sec": RNG.randint(30, 900), "call_type": 1,
                        "tower_location": CITIES[i % len(CITIES)], "is_key_call": 1,
                        "create_at": now, "update_at": now, "delete_mark": 0,
                    })
                    call_id += 1

        # 受害人 ↔ 成员电话（诈骗电话，双向各 3~6 次）
        for k in range(VICTIMS):
            m = k % MULES
            for _ in range(4):
                rows["case_call_record"].append({
                    "call_id": call_id, "case_id": case_id, "suspect_id": suspect_ids[m],
                    "caller_phone": member_phones[m], "callee_phone": victim_phones[k],
                    "call_time": _when(10 + k, night=RNG.random() < 0.3),
                    "duration_sec": RNG.randint(60, 1200), "call_type": 1,
                    "tower_location": CITIES[i % len(CITIES)], "is_key_call": 1,
                    "create_at": now, "update_at": now, "delete_mark": 0,
                })
                call_id += 1

        # ---- 资金：受害人 → 过渡卡（各 2 笔）→ 收款卡 ----
        for k in range(VICTIMS):
            m = k % MULES
            vid = VICTIM_BASE + i * 10 + k
            for t in range(2):
                amount = Decimal(RNG.randint(5000, 40000))
                rows["case_fund_flow"].append({
                    "flow_id": flow_id, "case_id": case_id, "victim_id": vid,
                    "suspect_id": None, "transfer_time": _when(30 + t, night=RNG.random() < 0.4),
                    "transfer_money": amount,
                    "pay_account": victim_accts[k], "receive_account": mule_accts[m],
                    "pay_bank": BANKS[(i + k) % len(BANKS)],
                    "receive_bank": BANKS[(i + m) % len(BANKS)],
                    "transfer_type": 2, "flow_no": f"RING{i:02d}{k:02d}{t:02d}",
                    "fund_tag": 1, "create_at": now, "update_at": now, "delete_mark": 0,
                })
                flow_id += 1

        for m in range(MULES):
            for t in range(3):
                amount = Decimal(RNG.randint(20000, 120000))
                rows["case_fund_flow"].append({
                    "flow_id": flow_id, "case_id": case_id, "victim_id": None,
                    "suspect_id": suspect_ids[0],
                    # 收款卡的夜间入账**确定性**占 2/3，让「夜间活跃」不靠运气
                    "transfer_time": _when(35 + t, night=(m + t) % 3 != 0),
                    "transfer_money": amount,
                    "pay_account": mule_accts[m], "receive_account": collect_acct,
                    "pay_bank": BANKS[(i + m) % len(BANKS)],
                    "receive_bank": BANKS[i % len(BANKS)],
                    "transfer_type": 1, "flow_no": f"RINGC{i:02d}{m:02d}{t:02d}",
                    "fund_tag": 2, "create_at": now, "update_at": now, "delete_mark": 0,
                })
                flow_id += 1
                rows["case_transfer_chain"].append({
                    "chain_id": chain_id, "case_id": case_id,
                    "from_account": mule_accts[m], "to_account": collect_acct,
                    "from_account_id": ACCOUNT_BASE + i * 100 + m,
                    "to_account_id": ACCOUNT_BASE + i * 100 + 9,
                    "transfer_money": amount, "transfer_time": _when(35 + t, night=False),
                    "chain_level": 2, "channel": "手机银行",
                    "create_at": now, "update_at": now, "delete_mark": 0,
                })
                chain_id += 1

        # 同伙关系（全连接）
        for a in range(MEMBERS):
            for b in range(a + 1, MEMBERS):
                rows["case_suspect_relation"].append({
                    "relation_id": rel_id, "case_id": case_id,
                    "suspect_a_id": suspect_ids[a], "suspect_b_id": suspect_ids[b],
                    "relation_type": 1, "confidence": Decimal("95.00"),
                    "source": "通话+资金流向（演示真值）",
                    "create_at": now, "update_at": now, "delete_mark": 0,
                })
                rel_id += 1

        rows["case_info"][-1]["total_loss_money"] = loss
        truth["rings"].append({
            "ring": ring, "case_id": case_id,
            "member_phones": member_phones, "victim_phones": victim_phones,
            "mule_accounts": mule_accts, "collector_account": collect_acct,
            "victim_accounts": victim_accts,
            "expected_labels": {
                "phone": {p: ["高频通话"] for p in member_phones},
                "account": {collect_acct: ["大额资金流入", "夜间活跃", "资金归集"]},
            },
        })
    return rows, truth


def _verify(engine, truth: dict) -> dict:
    """按四条候选标签规则查一遍库：团伙节点命中 / 基线命中各多少。

    这里的三档阈值就是 E5 `labels.py` 的出厂口径（改这里 ⇒ 同步改包规则）。
    """
    from sqlalchemy import text

    S = SCHEMA
    # (标签, 阈值, SQL, 应命中的真值集合, 不应命中的对照集合)
    rules = (
        ("高频通话", 50, f"""
            SELECT phone, SUM(n) v FROM (
                SELECT caller_phone phone, COUNT(*) n FROM {S}.case_call_record GROUP BY caller_phone
                UNION ALL
                SELECT callee_phone, COUNT(*) FROM {S}.case_call_record GROUP BY callee_phone
            ) t GROUP BY phone HAVING SUM(n) >= 50""", "phones", "victim_phones"),
        ("大额资金流入", 300000, f"""
            SELECT receive_account, SUM(transfer_money) v FROM {S}.case_fund_flow
            GROUP BY receive_account HAVING SUM(transfer_money) >= 300000""",
         "collectors", "mules"),
        ("夜间活跃", 3, f"""
            SELECT receive_account, COUNT(*) v FROM {S}.case_fund_flow
            WHERE HOUR(transfer_time) >= 22 OR HOUR(transfer_time) < 6
            GROUP BY receive_account HAVING COUNT(*) >= 3""", "collectors", None),
        ("资金归集", 3, f"""
            SELECT receive_account, COUNT(DISTINCT pay_account) v FROM {S}.case_fund_flow
            GROUP BY receive_account HAVING COUNT(DISTINCT pay_account) >= 3""",
         "collectors", "mules"),
    )
    groups = {
        "phones": {p for r in truth["rings"] for p in r["member_phones"]},
        "victim_phones": {p for r in truth["rings"] for p in r["victim_phones"]},
        "collectors": {r["collector_account"] for r in truth["rings"]},
        "mules": {a for r in truth["rings"] for a in r["mule_accounts"]},
    }
    ring_keys = groups["phones"] | groups["collectors"] | groups["mules"]

    out: dict = {"thresholds": {}, "positive_covered": {}, "negative_hits": {},
                 "baseline_hits": {}, "missed": {}}
    print(f"  {'标签':<8} {'阈值':>8}  应中/总  对照误中  基线命中  漏")
    with engine.connect() as conn:
        for name, threshold, sql, pos, neg in rules:
            keys = {str(k) for k, _v in conn.execute(text(sql))}
            covered = len(groups[pos] & keys)
            neg_hit = len(groups[neg] & keys) if neg else 0
            base = len(keys - ring_keys)
            missed = sorted(groups[pos] - keys)
            out["thresholds"][name] = threshold
            out["positive_covered"][name] = f"{covered}/{len(groups[pos])}"
            out["negative_hits"][name] = neg_hit
            out["baseline_hits"][name] = base
            out["missed"][name] = missed[:5]
            print(f"  {name:<8} {threshold:>8}  {covered:>3}/{len(groups[pos]):<3}   "
                  f"{neg_hit:>4}      {base:>4}    {len(missed)}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true", help="只跑四条标签规则核对真值")
    args = ap.parse_args()

    rows, truth = build()
    counts = {k: len(v) for k, v in rows.items()}
    print("计划追加：", counts, "合计", sum(counts.values()), "行")

    if args.dry_run:
        print("[dry] 真值表 →", TRUTH_PATH)
        return 0

    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(TENANT, DATASOURCE_ID)
    if not ds:
        print(f"❌ 数据源不存在: {DATASOURCE_ID}")
        return 1
    engine = create_engine(compose_db_url(ds))

    def _insert(conn, table: str, batch: list[dict]) -> int:
        if not batch:
            return 0
        cols = list(batch[0])
        col_sql = ", ".join(f"`{c}`" for c in cols)
        val_sql = ", ".join(f":{c}" for c in cols)
        stmt = text(f"INSERT INTO `{table}` ({col_sql}) VALUES ({val_sql})")
        for i in range(0, len(batch), 1000):
            conn.execute(stmt, batch[i:i + 1000])
        return len(batch)

    if args.verify:
        print("四条候选标签规则核对：")
        truth["rule_check"] = _verify(engine, truth)
        TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0

    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"), {"k": KEY}).scalar():
            print(f"⏭  {KEY} 已存在，跳过（幂等）")
            print("四条候选标签规则核对：")
            truth["rule_check"] = _verify(engine, truth)
            TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
            return 0
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM case_info WHERE case_id BETWEEN :a AND :b"),
            {"a": CASE_BASE, "b": CASE_BASE + RINGS - 1}).scalar()
        if exists:
            print("❌ 已存在 9001xx 行但没有 seed_meta 标记，先人工核对（不重复插入）")
            return 1

        for table in ("case_info", "case_suspect", "case_victim", "case_account",
                      "case_bank_card", "case_call_record", "case_fund_flow",
                      "case_suspect_relation", "case_transfer_chain"):
            _insert(conn, table, rows[table])

        # 账户累计口径与流水对齐（标签直接查流水；这里只修整账户页展示）
        conn.execute(text("""
            UPDATE case_account a
            JOIN (SELECT receive_account e, SUM(transfer_money) s
                  FROM case_fund_flow WHERE case_id BETWEEN :a AND :b
                  GROUP BY receive_account) t ON t.e = a.account_no
            SET a.total_in_flow = t.s
            WHERE a.case_id BETWEEN :a AND :b
        """), {"a": CASE_BASE, "b": CASE_BASE + RINGS - 1})
        conn.execute(text("""
            UPDATE case_account a
            JOIN (SELECT pay_account e, SUM(transfer_money) s
                  FROM case_fund_flow WHERE case_id BETWEEN :a AND :b
                  GROUP BY pay_account) t ON t.e = a.account_no
            SET a.total_out_flow = t.s
            WHERE a.case_id BETWEEN :a AND :b
        """), {"a": CASE_BASE, "b": CASE_BASE + RINGS - 1})

        conn.execute(text(
            "INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
            {"k": KEY, "v": f"追加 {RINGS} 个演示团伙，共 {sum(counts.values())} 行",
             "t": datetime.now()})

    print("四条候选标签规则核对：")
    truth["rule_check"] = _verify(engine, truth)
    TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"✅ 完成：{sum(counts.values())} 行；真值表 → {TRUTH_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
