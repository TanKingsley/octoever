#!/usr/bin/env python3
"""给串并演示库追加一组「同家族 copycat」硬负例（970100+）。

## 为什么单独一批

现有 S1 真值的硬负例是**不同诈骗家族**（贷款 vs 信用卡、公检法 vs 礼品卡），
干净全文 embedding 的排序已经能分开（AUC≈1.0），只剩阈值问题。要用数据回答
「摘要指纹 / 指令动作指纹值不值得做」，需要一组**同 script / 同 channel / 同 tool、
只有指令动作不同**的 copycat：

- 贷款家族 A：短信 + 虚假APP + 「交解冻费 → 提现失败」
- 贷款家族 B：短信 + 虚假APP + 「交会员费 → 再交保证金」
- 贷款家族 C：短信 + 虚假APP + 「刷流水 → 放款后返还」
- 客服家族 D：电话 + 屏幕共享 + 「理赔 → 验证账户」
- 客服家族 E：电话 + 屏幕共享 + 「理赔 → 诱导借款 → 安全账户」

A/B/C 的 script/channel/tool（S3 七类）完全相同，只有动作序列/话术句不同；
D/E 同理。任何只靠 script/channel/tool 的指纹，都应在这组上暴露不足。

## 隔离

- 案件 id 970100+；`seed_meta.k = similarity_hard_v1`；只追加，不改存量。
- 受害人/嫌疑人 id 用 953000+/953500+，与 950/960 段隔离。
- 所有案件同类型/同辖区/同时间段/同金额区间；victim_age/gender、suspect_count、
  suspect_role 全部固定 ⇒ target/actor/time/space/amount 不参与区分，**只考验文本**。
- 叙述全部 ≥100 字（主种子 backfill 不会重写）。

用法：

    .venv/bin/python scripts/seed_demo_similarity_hard_negatives.py --dry-run
    .venv/bin/python scripts/seed_demo_similarity_hard_negatives.py --truth-only
    .venv/bin/python scripts/seed_demo_similarity_hard_negatives.py --restore-narratives
    .venv/bin/python scripts/seed_demo_similarity_hard_negatives.py
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
for _p in (ROOT, SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from seed_demo_case_db import DATASOURCE_ID, DDL, TENANT  # noqa: E402
from seed_demo_similarity_cases import build_rows  # noqa: E402
import seed_demo_similarity_cases as sim  # noqa: E402

KEY = "similarity_hard_v1"
CASE_BASE = 970100
VICTIM_BASE = 953000
SUSPECT_BASE = 953500
TRUTH_PATH = SCRIPTS / "demo_similarity_hard_truth.json"
NEUTRAL_TAIL = "接报后民警已调取相关转账记录与聊天记录，案件正在进一步侦办中。"
#: 子类型场景键（`case_info.scene_type`）—— 与公安包 `ScenarioSpec(copycat)` 对应。
COPYCAT_SCENE_TYPE = 9

# 同家族、同类型/辖区/时间/金额；只有 group 的指令动作/话术不同。
FAMILIES = (
    {
        "id": "loan", "case_type": 5, "district": "余杭区",
        "street": "文一西路", "happen": datetime(2026, 9, 1, 10, 0),  # noqa: DTZ001
        "amounts": (28000, 30000, 32000, 29000),
        "groups": (
            {
                "id": "hard_loan_unlock",
                "summary": "以低息贷款为名，收取解冻费、保证金。",
                # 🔴 组内必须**动作一致**：只出现解冻费→保证金；⛔ 会员费/刷流水。
                "narrative": "受害人在短信中看到低息贷款广告，点击链接下载“{app}”贷款APP并填写身份证、银行卡信息。对方以银行卡号填错、账户被冻结为由，要求先交3000元解冻费；交完后又称需要再交保证金才能放款，受害人先后转账共{amount}元，贷款始终未到账。",
            },
            {
                "id": "hard_loan_member",
                "summary": "以低息贷款为名，收取会员费后继续收费。",
                # 🔴 只出现会员费→解冻；⛔ 保证金/刷流水。
                "narrative": "受害人在短信中看到低息贷款广告，点击链接下载“{app}”贷款APP并提交资料。对方称开通会员才能放款，要求交1999元会员费；随后以账户解冻为由要求继续转账，受害人共转账{amount}元，仍未拿到贷款。",
            },
            {
                "id": "hard_loan_flow",
                "summary": "以低息贷款为名，要求先刷流水。",
                # 🔴 只出现刷流水→转账→失联；⛔ 解冻费/会员费/保证金。
                "narrative": "受害人在短信中看到低息贷款广告，点击链接下载“{app}”贷款APP。对方以“刷流水提高额度”为由，要求受害人先向指定账户转账做流水，承诺放款后返还；受害人转账{amount}元后对方失联。",
            },
        ),
    },
    {
        "id": "refund", "case_type": 2, "district": "上城区",
        "street": "延安路", "happen": datetime(2026, 9, 10, 10, 0),  # noqa: DTZ001
        "amounts": (19000, 21000, 23000, 20000),
        "groups": (
            {
                "id": "hard_refund_share",
                "summary": "冒充电商客服，以理赔为由诱导屏幕共享并转账。",
                # 🔴 只出现屏幕共享→验证账户→转账；⛔ 借款/安全账户。
                "narrative": "受害人接到自称电商客服的电话，称购买的商品质量有问题可双倍理赔。对方引导其下载“{app}”会议软件并开启屏幕共享，以验证账户额度为由要求转账，受害人共转出{amount}元后发现被骗。",
            },
            {
                "id": "hard_refund_loan",
                "summary": "冒充电商客服，以理赔为由诱导借款后转账。",
                # 🔴 只出现屏幕共享→借款→安全账户；⛔ 验证账户。
                "narrative": "受害人接到自称电商客服的电话，称商品质量有问题可理赔。对方要求开启屏幕共享，并称退款通道需要先开通借款额度，诱导受害人在借贷平台借款后转入所谓安全账户，受害人共损失{amount}元。",
            },
        ),
    },
)


def _ensure_len(text: str) -> str:
    """叙述必须 ≥100 字，⛔ 被主种子 backfill 重写。"""
    while len(text) < 100:
        text += NEUTRAL_TAIL
    return text


def build_plan() -> dict:
    cases: list[dict] = []
    groups: list[dict] = []
    negatives: list[dict] = []
    cid = CASE_BASE
    # 🔴 idx 从 100 起：`build_rows` 用 idx 生成 199/198 手机号与受害人/嫌疑人 id，
    #    从 0 起会和 S1 的 19900000001..58 撞号。100 起与 950/960 段隔离。
    idx = 100
    for family in FAMILIES:
        family_groups: list[dict] = []
        for group in family["groups"]:
            ids: list[int] = []
            for i in range(4):
                app = ("速贷", "易借", "闪融", "安心贷")[(idx + i) % 4]
                amount = family["amounts"][i % len(family["amounts"])]
                narrative = _ensure_len(
                    group["narrative"].format(app=app, amount=amount))
                cases.append({
                    "case_id": cid, "idx": idx,
                    "kind": "hard", "profile": group["id"],
                    "case_type": family["case_type"],
                    "district": family["district"],
                    "street": family["street"],
                    "happen": family["happen"] + timedelta(days=i * 2),
                    "amount": amount,
                    "summary": group["summary"],
                    "core_terms": (),
                    "narrative": narrative,
                    "bridge_base_suspect_id": None,
                })
                ids.append(cid)
                cid += 1
                idx += 1
            item = {"id": group["id"], "kind": "behavior",
                    "family": family["id"], "case_ids": ids,
                    "summary": group["summary"]}
            groups.append(item)
            family_groups.append(item)
        for left, right in combinations(family_groups, 2):
            negatives.append({"id": f"hard_neg:{left['id']}__{right['id']}",
                              "kind": "negative",
                              "family": family["id"],
                              "case_ids": left["case_ids"] + right["case_ids"],
                              "against": [left["id"], right["id"]]})
    return {"cases": cases, "groups": groups, "negatives": negatives,
            "case_ids": [c["case_id"] for c in cases]}


def build_truth(plan: dict) -> dict:
    positive: list[list[int]] = []
    for group in plan["groups"]:
        positive.extend(list(p) for p in combinations(group["case_ids"], 2))
    hard: list[list[int]] = []
    for neg in plan["negatives"]:
        left, right = neg["against"]
        left_ids = next(g for g in plan["groups"] if g["id"] == left)["case_ids"]
        right_ids = next(g for g in plan["groups"] if g["id"] == right)["case_ids"]
        for a in left_ids:
            for b in right_ids:
                hard.append(sorted([a, b]))
    buckets = [{"kind": g["kind"], "id": g["id"],
                "case_ids": g["case_ids"], "family": g["family"]}
               for g in plan["groups"]]
    return {
        "version": KEY,
        "description": "同家族 copycat 硬负例：script/channel/tool 相同，"
                       "只有指令动作/话术句不同；target/actor/time/space/amount 固定。",
        "case_id_range": [min(plan["case_ids"]), max(plan["case_ids"])],
        "case_ids": plan["case_ids"],
        "controlled": ["case_type", "district", "happen_month", "amount_range",
                       "victim_age", "victim_gender", "suspect_count",
                       "suspect_role"],
        "negative_policy": "同 family 内跨组对子全部是硬负例；跨 family 类型不同，"
                           "硬门直接挡掉。",
        "positive_pairs": positive,
        "hard_negative_pairs": hard,
        "buckets": buckets,
    }


def _rows(plan: dict) -> dict[str, list[dict]]:
    # 用不同 id 段，避免与 950/960 段受害人/嫌疑人主键相撞。
    old_victim, old_suspect = sim.VICTIM_BASE, sim.SUSPECT_BASE
    sim.VICTIM_BASE, sim.SUSPECT_BASE = VICTIM_BASE, SUSPECT_BASE
    try:
        rows = build_rows(plan)
    finally:
        sim.VICTIM_BASE, sim.SUSPECT_BASE = old_victim, old_suspect
    # 固定画像/人员，确保 target/actor 不参与区分（只考验文本）。
    for victim in rows["case_victim"]:
        victim["age"] = 35
        victim["gender"] = 1
    for info in rows["case_info"]:
        info["victim_count"] = 1
        info["suspect_count"] = 1
        # 🆕 v6：子类型场景键 —— 这 20 起走 `copycat` 权重（action .20）
        info["scene_type"] = COPYCAT_SCENE_TYPE
        info["total_loss_money"] = Decimal(info["total_loss_money"])
    for suspect in rows["case_suspect"]:
        suspect["suspect_role"] = 1
    return rows


def _print_plan(plan: dict) -> None:
    print(f"硬负例案件 {len(plan['cases'])} 起："
          f"{plan['case_ids'][0]}..{plan['case_ids'][-1]}")
    for group in plan["groups"]:
        print(f"  {group['id']:28s} {group['case_ids']}")
    print(f"  同家族跨组硬负例 {len(plan['negatives'])} 对组")


def _write_truth(plan: dict) -> None:
    truth = build_truth(plan)
    TRUTH_PATH.write_text(json.dumps(truth, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    print(f"真值表 → {TRUTH_PATH}（正 {len(truth['positive_pairs'])} 对 / "
          f"硬负 {len(truth['hard_negative_pairs'])} 对）")


def _restore_narratives() -> int:
    """把存量 970100~970119 的叙述从 `build_plan()` 写回（幂等）。"""
    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    texts = {c["case_id"]: c["narrative"] for c in build_plan()["cases"]}
    short = {cid: len(body) for cid, body in texts.items() if len(body) < 100}
    if short:
        print(f"❌ 仍有叙述 <100 字，拒绝写库：{short}")
        return 1
    init_meta_db()
    ds = get_datasource_store().get(TENANT, DATASOURCE_ID)
    if not ds:
        print(f"❌ 数据源不存在: {DATASOURCE_ID}")
        return 1
    engine = create_engine(compose_db_url(ds))
    counts = {"case_report": 0, "case_victim": 0, "case_info": 0}
    try:
        with engine.begin() as conn:
            conn.execute(text(DDL["scene_type_dict"]))
            conn.execute(text(
                "INSERT IGNORE INTO scene_type_dict "
                "(type_code, type_name, domain, description, create_at, "
                " update_at, delete_mark) VALUES (:c, :n, :d, :desc, :t, :t, 0)"),
                {"c": COPYCAT_SCENE_TYPE, "n": "同家族copycat", "d": "研判",
                 "desc": "同一 script/channel/tool、只有指令动作不同的复制型案件",
                 "t": datetime.now()})
            for cid, body in texts.items():
                row = conn.execute(text(
                    "UPDATE case_report SET report_content=:c "
                    "WHERE case_id=:cid AND delete_mark=0 AND report_content <> :c"),
                    {"c": body, "cid": int(cid)})
                counts["case_report"] += max(int(row.rowcount or 0), 0)
                row = conn.execute(text(
                    "UPDATE case_victim SET victim_desc=:c "
                    "WHERE case_id=:cid AND delete_mark=0 AND victim_desc <> :c"),
                    {"c": body, "cid": int(cid)})
                counts["case_victim"] += max(int(row.rowcount or 0), 0)
                row = conn.execute(text(
                    "UPDATE case_info SET scene_type=:s "
                    "WHERE case_id=:cid AND delete_mark=0"),
                    {"s": COPYCAT_SCENE_TYPE, "cid": int(cid)})
                counts["case_info"] += max(int(row.rowcount or 0), 0)
    finally:
        engine.dispose()
    print(f"✅ 已恢复 {len(texts)} 起硬负例叙述："
          f"case_report {counts['case_report']} 行 / "
          f"case_victim {counts['case_victim']} 行 / "
          f"case_info(场景) {counts['case_info']} 行")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--truth-only", action="store_true")
    ap.add_argument("--restore-narratives", action="store_true",
                    help="把存量 970100+ 叙述从 build_plan 写回（幂等）")
    args = ap.parse_args()

    if args.restore_narratives:
        return _restore_narratives()

    plan = build_plan()
    _print_plan(plan)
    if args.truth_only or args.dry_run:
        _write_truth(plan)
        if args.dry_run:
            lens = [len(c["narrative"]) for c in plan["cases"]]
            print(f"叙述长度 min={min(lens)} max={max(lens)}")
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
    with engine.begin() as conn:
        for table in ("seed_meta", "case_report", "scene_type_dict"):
            conn.execute(text(DDL[table]))
        for table in ("case_info", "case_victim", "case_suspect"):
            if not conn.execute(text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema=DATABASE() AND table_name=:t"),
                {"t": table}).scalar():
                print(f"❌ 缺表 {table} —— 先跑 seed_demo_case_db.py")
                return 1
        if conn.execute(text("SELECT 1 FROM seed_meta WHERE k=:k"),
                        {"k": KEY}).scalar():
            print(f"⏭  {KEY} 已存在，跳过（幂等）")
            _write_truth(plan)
            return 0
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM case_info WHERE case_id BETWEEN :a AND :b"),
            {"a": CASE_BASE, "b": CASE_BASE + len(plan["cases"]) - 1}).scalar()
        if exists:
            print("❌ 970100+ 已存在但没有 seed_meta 标记，先人工核对")
            return 1
        conn.execute(text(
            "INSERT IGNORE INTO scene_type_dict "
            "(type_code, type_name, domain, description, create_at, update_at, "
            " delete_mark) VALUES (:c, :n, :d, :desc, :t, :t, 0)"),
            {"c": COPYCAT_SCENE_TYPE, "n": "同家族copycat", "d": "研判",
             "desc": "同一 script/channel/tool、只有指令动作不同的复制型案件",
             "t": datetime.now()})
        rows = _rows(plan)
        for table in ("case_info", "case_victim", "case_suspect", "case_report"):
            batch = rows[table]
            cols = list(batch[0])
            stmt = text("INSERT INTO `%s` (%s) VALUES (%s)" % (
                table, ", ".join(f"`{c}`" for c in cols),
                ", ".join(f":{c}" for c in cols)))
            conn.execute(stmt, batch)
        conn.execute(text(
            "INSERT INTO seed_meta (k, v, update_at) VALUES (:k, :v, :t)"),
            {"k": KEY, "v": f"追加 {len(plan['cases'])} 起同家族 copycat 硬负例",
             "t": datetime.now()})
    engine.dispose()
    _write_truth(plan)
    print(f"✅ 完成：{len(plan['cases'])} 起硬负例案件（970100+）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
