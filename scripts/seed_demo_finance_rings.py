#!/usr/bin/env python3
"""给金融演示库补「可识别的异常结构」（E5b 标签的数据前提）。

## 为什么需要它

`seed_demo_finance_db.py` 的 6000 条流水是**均匀随机**的：转出笔数最多 24、夜间最多 17、
转入方最多 14、单笔上限约 20 万。按账户判定的标签若把阈值定在基线以内，**几乎每个账户
都会中**（图上全是徽标、失去指向）。⇒ 要先有一批**结构性异常**，标签才有演示价值。

本脚本追加三组（确定性随机，跑几次都一样）：

- **A 组 · 资金归集 + 大额转账**：1 个收款账户从 18 个不同账户收钱（其中 2 笔 60/70 万），
  再向下游 3 个账户各转 30 万（低于大额阈值 ⇒ 它们**不该**被误标）。
- **B 组 · 夜间高频交易**：1 个账户在 22:00–05:59 收 24 笔小额（≥20 笔）。
- **C 组 · 高频转出**：1 个账户白天向 32 个不同账户各转 3k~9k（≥30 笔）。

## 幂等与边界

- 只追加 `account_id ≥ 100000` 的新账户与 `txn_id ≥ 500000` 的新流水，**不删不改**既有数据；
- `seed_meta["fin_rings_v1"]` 存在 ⇒ 直接退出；
- 已存在 `account_id=100000` 但**没有**标记 ⇒ 中止（先人工核对，⛔ 不重复插入）；
- 带 `--dry-run` 只打印计划、`--verify` 只核对真值；
- 真值写到 `scripts/demo_finance_truth.json`（阈值校准与 E6 串并案共用）。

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
SCHEMA = "demo_finance"
KEY = "fin_rings_v1"
TRUTH_PATH = Path(__file__).resolve().parent / "demo_finance_truth.json"

RNG = random.Random(20261121)

ACCOUNT_BASE = 100000          # 既有账户 1~480
TXN_BASE = 500000              # 既有流水 1~6000
COLLECTOR = ACCOUNT_BASE + 0
PAY_NEW = [ACCOUNT_BASE + i for i in range(1, 9)]      # 8 个新付款账户
PAY_OLD = list(range(1, 11))                           # 10 个既有付款账户 ⇒ 共 18 个转入方
PAYOUT = [ACCOUNT_BASE + i for i in range(9, 12)]      # 3 个下游账户（各收 30 万）
NIGHT = ACCOUNT_BASE + 12
FREQ = ACCOUNT_BASE + 13
NIGHT_PAYERS = list(range(30, 38))                     # 8 个既有账户
FREQ_RECEIVERS = list(range(40, 72))                   # 32 个既有账户

NEW_ACCOUNTS = [COLLECTOR, *PAY_NEW, *PAYOUT, NIGHT, FREQ]

SEED_META_DDL = """
CREATE TABLE IF NOT EXISTS `seed_meta` (
  `k` varchar(64) NOT NULL,
  `v` varchar(255) NOT NULL DEFAULT '',
  `update_at` datetime DEFAULT NULL,
  PRIMARY KEY (`k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='演示数据种子标记'"""


def _d(v: float) -> Decimal:
    return Decimal(f"{v:.2f}")


def _day(day: int) -> datetime:
    """白天（09:00–20:59），base = 2026-01-01，避免与既有流水的时间分布重叠。"""
    return datetime(2026, 1, 1) + timedelta(  # noqa: DTZ001 —— MySQL DATETIME 无时区
        days=day, hours=RNG.randint(9, 20), minutes=RNG.randint(0, 59))


def _night(day: int) -> datetime:
    return datetime(2026, 1, 1) + timedelta(  # noqa: DTZ001
        days=day, hours=RNG.randint(0, 5), minutes=RNG.randint(0, 59))


def _txn(i: int, *, from_a: int, to_a: int, amount: float, at: datetime,
         channel: int = 2) -> dict:
    return {"txn_id": TXN_BASE + i, "from_account_id": from_a, "to_account_id": to_a,
            "merchant_id": 0, "amount": _d(amount), "channel_code": channel,
            "direction": 1 if from_a else 2, "txn_at": at}


def build() -> tuple[list[dict], list[dict], dict]:
    """返回 (新账户行, 新流水行, 真值)。

    🔴 真值里的 `positives` / `negatives` 是**按规则**写的：对每条标签写明
    「应命中的账户」与「对照账户（结构上像、但不该命中）」。没有对照组的标签验不出误标。
    """
    accounts: list[dict] = []
    for i, aid in enumerate(NEW_ACCOUNTS):
        accounts.append({
            "account_id": aid,
            "customer_id": RNG.randint(1, 240),
            "account_no": "62" + f"{aid:014d}",
            "bank_name": RNG.choice(["中国工商银行", "中国农业银行", "招商银行"]),
            "account_type": 1,
            "balance": _d(0),
            "open_at": datetime(2025, 3, 1) + timedelta(days=i),  # noqa: DTZ001
            "branch_id": RNG.randint(1, 30),
        })

    txns: list[dict] = []
    i = 0

    # ── A 组：18 个转入方 → 收款账户（其中两笔 ≥50 万）→ 3 个下游各 30 万 ──
    payers = PAY_NEW + PAY_OLD
    for j, payer in enumerate(payers):
        amount = 600000 if j == 0 else (700000 if j == 1 else RNG.uniform(20000, 80000))
        txns.append(_txn(i, from_a=payer, to_a=COLLECTOR, amount=amount,
                         at=_day(j % 10)))
        i += 1
    for j, out in enumerate(PAYOUT):
        txns.append(_txn(i, from_a=COLLECTOR, to_a=out, amount=300000,
                         at=_day(11 + j)))
        i += 1

    # ── B 组：夜间 24 笔（每笔 3k~5k，三个付款方各 8 笔）──
    for j in range(24):
        txns.append(_txn(i, from_a=NIGHT_PAYERS[j % len(NIGHT_PAYERS)], to_a=NIGHT,
                         amount=RNG.uniform(3000, 5000), at=_night(j % 12)))
        i += 1

    # ── C 组：白天向 32 个不同账户各转一笔（3k~9k）──
    for j, to in enumerate(FREQ_RECEIVERS):
        txns.append(_txn(i, from_a=FREQ, to_a=to, amount=RNG.uniform(3000, 9000),
                         at=_day(j % 14)))
        i += 1

    truth = {
        "generated": "2026-11-20",
        "schema": SCHEMA,
        "scenario": "三组结构性异常（归集+大额 / 夜间高频 / 高频转出）",
        "accounts": {
            "collector": COLLECTOR,
            "payers_new": PAY_NEW,
            "payers_old": PAY_OLD,
            "payouts": PAYOUT,
            "night": NIGHT,
            "freq": FREQ,
        },
        "expected": {
            "big_transfer": {
                "positives": [COLLECTOR, PAY_NEW[0], PAY_NEW[1]],
                "negatives": [*PAYOUT, NIGHT, FREQ],
            },
            "night_heavy": {
                "positives": [NIGHT],
                "negatives": [COLLECTOR, FREQ],
            },
            "fund_aggregation": {
                "positives": [COLLECTOR],
                "negatives": [NIGHT, FREQ],
            },
            "high_freq_out": {
                "positives": [FREQ],
                "negatives": [COLLECTOR, NIGHT],
            },
        },
    }
    return accounts, txns, truth


def _verify(engine, truth: dict) -> dict:
    """直接按**领域包里那份规则**（同一份 SQL）核对真值。

    🔴 规则从这里 import，⛔ 不在脚本里再抄一遍阈值：抄一份的失效形态是脚本报「全绿」、
    线上包里的阈值却是另一个数（两边都不报错）。
    """
    from sqlalchemy import text

    from octoever.entity_graph import labels as L
    from octoever.entity_graph.finance_pack import FINANCE_PACK

    rules = {r.key: r for r in FINANCE_PACK.label_rules}
    with engine.connect() as conn:
        all_ids = [str(r[0]) for r in conn.execute(text(
            "SELECT account_id FROM fin_account"))]

    out: dict = {"thresholds": {}, "positive_covered": {}, "negative_hits": {},
                 "baseline_hits": {}, "missed": {}}
    per_rule_keys: dict[str, set[str]] = {}
    for rule in rules.values():
        keys: set[str] = set()
        for ci in range(0, len(all_ids), L.CHUNK):
            sql = L.render_sql(rule, all_ids[ci:ci + L.CHUNK], dialect="mysql")
            with engine.connect() as conn:
                for row in conn.execute(text(sql)):
                    val = float(row[1])
                    if val >= float(rule.threshold):
                        keys.add(str(row[0]))
        per_rule_keys[rule.key] = keys

    all_truth = {str(a) for a in NEW_ACCOUNTS}
    print(f"  {'标签':<12} {'阈值':>9}  应中/总  对照误中  基线命中  漏")
    for key, exp in truth["expected"].items():
        rule = rules[key]
        keys = per_rule_keys[key]
        pos = {str(a) for a in exp["positives"]}
        neg = {str(a) for a in exp["negatives"]}
        covered = len(pos & keys)
        neg_hit = len(neg & keys)
        base = len(keys - all_truth)
        missed = sorted(pos - keys)
        out["thresholds"][key] = rule.threshold
        out["positive_covered"][key] = f"{covered}/{len(pos)}"
        out["negative_hits"][key] = neg_hit
        out["baseline_hits"][key] = base
        out["missed"][key] = missed[:5]
        print(f"  {rule.label:<12} {rule.threshold:>9}  {covered:>3}/{len(pos):<3}   "
              f"{neg_hit:>4}      {base:>4}    {len(missed)}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verify", action="store_true", help="只按包规则核对真值")
    args = ap.parse_args()

    accounts, txns, truth = build()
    if args.dry_run:
        print(f"[dry] demo_finance：新增账户 {len(accounts)} 行、流水 {len(txns)} 行")
        print(f"[dry] 真值 → {TRUTH_PATH}")
        for key, exp in truth["expected"].items():
            print(f"[dry] {key}: +{exp['positives']} / -{exp['negatives']}")
        print("[dry] 完成（没有写库）")
        return 0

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
            try:
                conn.execute(text("SELECT 1 FROM fin_account LIMIT 1"))
            except Exception:  # noqa: BLE001
                print(f"❌ 库里没有 fin_account —— 先跑 seed_demo_finance_db.py（库名 {SCHEMA}）")
                return 1
            conn.execute(text(SEED_META_DDL))
        with engine.connect() as conn:
            done = conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"),
                                {"k": KEY}).scalar()
        if done:
            print(f"  · seed_meta[{KEY}] 已存在，跳过插入")
            truth["rule_check"] = _verify(engine, truth)
            TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n")
            return 0
        with engine.connect() as conn:
            exists = conn.execute(text(
                "SELECT account_id FROM fin_account WHERE account_id=:a"),
                {"a": COLLECTOR}).scalar()
        if exists:
            print(f"❌ 已存在 account_id={COLLECTOR} 但没有 seed_meta 标记，"
                  "先人工核对（不重复插入）")
            return 1

        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO fin_account (account_id, customer_id, account_no, bank_name, "
                "account_type, balance, open_at, branch_id) VALUES "
                "(:account_id, :customer_id, :account_no, :bank_name, :account_type, "
                ":balance, :open_at, :branch_id)"), accounts)
            for i in range(0, len(txns), 1000):
                conn.execute(text(
                    "INSERT INTO fin_txn (txn_id, from_account_id, to_account_id, "
                    "merchant_id, amount, channel_code, direction, txn_at) VALUES "
                    "(:txn_id, :from_account_id, :to_account_id, :merchant_id, :amount, "
                    ":channel_code, :direction, :txn_at)"), txns[i:i + 1000])
            conn.execute(text(
                "INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
                {"k": KEY, "v": f"{len(accounts)} accounts / {len(txns)} txns",
                 "t": datetime.now()})  # noqa: DTZ005
        print(f"  + fin_account: {len(accounts)} 行")
        print(f"  + fin_txn: {len(txns)} 行")
        print(f"  · seed_meta[{KEY}] 已写入")
        truth["rule_check"] = _verify(engine, truth)
        TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n")
        print(f"✅ 真值已写 {TRUTH_PATH}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
