#!/usr/bin/env python3
"""建「本体评估集（新表）」—— 覆盖 2026-11-14 新增 10 张案件域表的 70 道题。

为什么另立一套，而不是往老集合里塞：
- 老集合 21 条全是 case_info / case_account / case_fund_flow，**一条新表题都没有**；
  拿它测本体增强，只能测出「会不会把老题做坏」，测不出新能力有没有用。
- 两套分开跑，老集合继续当回归基线，新集合专门看本体。

三条出题纪律：
1. **标准 SQL 人写、机器验**：脚本先逐条执行，要求成功且**至少一行**；跑不通的题
   直接中止（⛔ 不许落进集合当"不可判定"，那会把分母悄悄缩小）。
2. **Top-N 必须无并列**：给 `group_sql` 的题会检查第 N 名与第 N+1 名的排序键不同，
   否则 `LIMIT N` 取到哪几行取决于同分时的顺序 ⇒ 标准答案不稳定。
3. **措辞用业务词，不用表名**：本体的输入是术语/指标命中的 `table_hints`；
   用 `case_freeze_record` 这种表名出题，向量检索本来就能命中，测的是别的东西。
   仅少量题目刻意用表名当对照。

用法：
    .venv/bin/python scripts/seed_ontology_eval_set.py            # 建集（已存在同名则只打印）
    .venv/bin/python scripts/seed_ontology_eval_set.py --dry-run  # 只校验题目，不落库
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sqlalchemy import create_engine, text

from octoever import nl2sql_eval as ev
from octoever.models.base import init_meta_db
from octoever.utils.datasource_store import compose_db_url, get_datasource_store

TENANT = "default"
DATASOURCE_ID = "ds_4708fa373345"
DB_NAME = "anti_fraud_case"
SET_NAME = "本体评估集（新表 v2）"

# (question, sql, group_sql|None, top_n|0)
# group_sql = 去掉 ORDER BY / LIMIT 的同源分组查询，用来验 Top-N 边界无并列。
CASES: list[tuple[str, str, str | None, int]] = [
    # ── 冻结（10）──────────────────────────────────────────────
    ("冻结明细台账里一共有多少笔记录？",
     "SELECT COUNT(*) AS 笔数 FROM case_freeze_record", None, 0),
    ("累计冻结金额一共是多少？",
     "SELECT ROUND(SUM(freeze_amount), 2) AS 累计冻结金额 FROM case_freeze_record", None, 0),
    ("目前还处于冻结中的资金合计是多少？",
     "SELECT ROUND(SUM(freeze_amount), 2) AS 在冻金额 FROM case_freeze_record WHERE freeze_status = 0",
     None, 0),
    ("各冻结状态分别有多少笔记录？",
     "SELECT freeze_status, COUNT(*) AS 笔数 FROM case_freeze_record GROUP BY freeze_status",
     None, 0),
    ("冻结失败的记录涉及多少金额？",
     "SELECT ROUND(SUM(freeze_amount), 2) AS 金额 FROM case_freeze_record WHERE freeze_status = 2",
     None, 0),
    ("冻结台账一共涉及多少个涉案账户？",
     "SELECT COUNT(DISTINCT account_id) AS 账户数 FROM case_freeze_record", None, 0),
    ("单笔冻结金额最大是多少？",
     "SELECT MAX(freeze_amount) AS 最大单笔 FROM case_freeze_record", None, 0),
    ("平均每笔冻结金额是多少（保留两位小数）？",
     "SELECT ROUND(AVG(freeze_amount), 2) AS 平均金额 FROM case_freeze_record", None, 0),
    ("冻结执行机关中，冻结笔数最多的前 5 家分别是多少笔？",
     "SELECT freeze_authority, COUNT(*) AS 笔数 FROM case_freeze_record "
     "GROUP BY freeze_authority ORDER BY 笔数 DESC, freeze_authority LIMIT 5",
     "SELECT freeze_authority, COUNT(*) AS 笔数 FROM case_freeze_record GROUP BY freeze_authority", 5),
    ("冻结金额合计最高的前 5 个案件分别是多少？",
     "SELECT case_id, ROUND(SUM(freeze_amount), 2) AS 金额 FROM case_freeze_record "
     "GROUP BY case_id ORDER BY 金额 DESC, case_id LIMIT 5",
     "SELECT case_id, ROUND(SUM(freeze_amount), 2) AS 金额 FROM case_freeze_record GROUP BY case_id", 5),

    # ── 报案（9）───────────────────────────────────────────────
    ("报案登记一共有多少条？",
     "SELECT COUNT(*) AS 报案数 FROM case_report", None, 0),
    ("各报案渠道分别有多少条报案？",
     "SELECT report_way, COUNT(*) AS 报案数 FROM case_report GROUP BY report_way", None, 0),
    ("各受理状态的报案分别有多少条？",
     "SELECT accept_status, COUNT(*) AS 报案数 FROM case_report GROUP BY accept_status", None, 0),
    ("处于已受理或已立案状态的报案一共有多少条？",
     "SELECT COUNT(*) AS 已受理 FROM case_report WHERE accept_status >= 1", None, 0),
    ("已立案的报案有多少条？",
     "SELECT COUNT(*) AS 已立案 FROM case_report WHERE accept_status = 2", None, 0),
    ("被退回的报案有多少条？",
     "SELECT COUNT(*) AS 已退回 FROM case_report WHERE accept_status = 3", None, 0),
    ("报案一共涉及多少名受害人？",
     "SELECT COUNT(DISTINCT victim_id) AS 受害人数 FROM case_report", None, 0),
    ("报案数最多的前 3 个受理单位分别是多少条？",
     "SELECT police_unit, COUNT(*) AS 报案数 FROM case_report "
     "GROUP BY police_unit ORDER BY 报案数 DESC, police_unit LIMIT 3",
     "SELECT police_unit, COUNT(*) AS 报案数 FROM case_report GROUP BY police_unit", 3),
    ("国家反诈APP渠道的报案有多少条？",
     "SELECT COUNT(*) AS 报案数 FROM case_report WHERE report_way = 3", None, 0),

    # ── 通话（8）───────────────────────────────────────────────
    ("话单明细一共有多少条通话记录？",
     "SELECT COUNT(*) AS 通话条数 FROM case_call_record", None, 0),
    ("所有通话的总时长是多少秒？",
     "SELECT SUM(duration_sec) AS 总时长秒 FROM case_call_record", None, 0),
    ("平均每通电话通话多少秒（保留两位小数）？",
     "SELECT ROUND(AVG(duration_sec), 2) AS 平均时长秒 FROM case_call_record", None, 0),
    ("各类通话方式分别有多少条记录？",
     "SELECT call_type, COUNT(*) AS 条数 FROM case_call_record GROUP BY call_type", None, 0),
    ("关键通话有多少条？",
     "SELECT COUNT(*) AS 关键通话数 FROM case_call_record WHERE is_key_call = 1", None, 0),
    ("通话时长最长的一通电话是多少秒？",
     "SELECT MAX(duration_sec) AS 最长秒数 FROM case_call_record", None, 0),
    ("有明确嫌疑人的通话记录有多少条？",
     "SELECT COUNT(*) AS 条数 FROM case_call_record WHERE suspect_id IS NOT NULL", None, 0),
    ("通话次数最多的前 2 个案件分别是多少次？",
     "SELECT case_id, COUNT(*) AS 通话次数 FROM case_call_record "
     "GROUP BY case_id ORDER BY 通话次数 DESC, case_id LIMIT 2",
     "SELECT case_id, COUNT(*) AS 通话次数 FROM case_call_record GROUP BY case_id", 2),

    # ── 银行卡（7）─────────────────────────────────────────────
    ("涉案银行卡一共有多少张？",
     "SELECT COUNT(*) AS 银行卡数 FROM case_bank_card", None, 0),
    ("一级涉案卡有多少张？",
     "SELECT COUNT(*) AS 一级卡数 FROM case_bank_card WHERE is_first_card = 1", None, 0),
    ("各卡状态分别有多少张银行卡？",
     "SELECT card_status, COUNT(*) AS 张数 FROM case_bank_card GROUP BY card_status", None, 0),
    ("发卡行中银行卡数量最多的前 5 家分别是多少张？",
     "SELECT bank_name, COUNT(*) AS 张数 FROM case_bank_card "
     "GROUP BY bank_name ORDER BY 张数 DESC, bank_name LIMIT 5",
     "SELECT bank_name, COUNT(*) AS 张数 FROM case_bank_card GROUP BY bank_name", 5),
    ("涉案银行卡一共关联了多少个账户？",
     "SELECT COUNT(DISTINCT account_id) AS 账户数 FROM case_bank_card", None, 0),
    ("处于止付状态的银行卡有多少张？",
     "SELECT COUNT(*) AS 止付卡数 FROM case_bank_card WHERE card_status = 1", None, 0),
    ("处于冻结状态的银行卡有多少张？",
     "SELECT COUNT(*) AS 冻结卡数 FROM case_bank_card WHERE card_status = 2", None, 0),

    # ── 资金链路（8）───────────────────────────────────────────
    ("资金转移链路一共记录了多少笔转账？",
     "SELECT COUNT(*) AS 转账笔数 FROM case_transfer_chain", None, 0),
    ("链路转账金额合计是多少？",
     "SELECT ROUND(SUM(transfer_money), 2) AS 转账金额 FROM case_transfer_chain", None, 0),
    ("各资金通道的转账金额合计分别是多少？",
     "SELECT channel, ROUND(SUM(transfer_money), 2) AS 金额 FROM case_transfer_chain GROUP BY channel",
     None, 0),
    ("USDT 通道的转账金额合计是多少？",
     "SELECT ROUND(SUM(transfer_money), 2) AS 金额 FROM case_transfer_chain WHERE channel = 'USDT'",
     None, 0),
    ("各级链路的转账笔数分别是多少？",
     "SELECT chain_level, COUNT(*) AS 笔数 FROM case_transfer_chain GROUP BY chain_level", None, 0),
    ("单笔链路转账金额最大是多少？",
     "SELECT MAX(transfer_money) AS 最大单笔 FROM case_transfer_chain", None, 0),
    ("平均每笔链路转账金额是多少（保留两位小数）？",
     "SELECT ROUND(AVG(transfer_money), 2) AS 平均金额 FROM case_transfer_chain", None, 0),
    ("一级卡转出的转账有多少笔？",
     "SELECT COUNT(*) AS 笔数 FROM case_transfer_chain WHERE chain_level = 1", None, 0),

    # ── 设备（5）───────────────────────────────────────────────
    ("涉案设备一共有多少台？",
     "SELECT COUNT(*) AS 设备数 FROM case_device", None, 0),
    ("各类涉案设备分别有多少台？",
     "SELECT device_type, COUNT(*) AS 台数 FROM case_device GROUP BY device_type", None, 0),
    ("作案设备有多少台？",
     "SELECT COUNT(*) AS 作案设备数 FROM case_device WHERE is_control = 1", None, 0),
    ("涉案设备一共关联了多少名嫌疑人？",
     "SELECT COUNT(DISTINCT suspect_id) AS 嫌疑人数 FROM case_device", None, 0),
    ("设备品牌型号中数量最多的前 5 个分别是多少台？",
     "SELECT brand_model, COUNT(*) AS 台数 FROM case_device "
     "GROUP BY brand_model ORDER BY 台数 DESC, brand_model LIMIT 5",
     "SELECT brand_model, COUNT(*) AS 台数 FROM case_device GROUP BY brand_model", 5),

    # ── 证据（5）───────────────────────────────────────────────
    ("证据材料一共有多少份？",
     "SELECT COUNT(*) AS 证据份数 FROM case_evidence", None, 0),
    ("各类证据分别有多少份？",
     "SELECT evidence_type, COUNT(*) AS 份数 FROM case_evidence GROUP BY evidence_type", None, 0),
    ("已核验的证据有多少份？",
     "SELECT COUNT(*) AS 已核验 FROM case_evidence WHERE verify_status = 1", None, 0),
    ("存疑的证据有多少份？",
     "SELECT COUNT(*) AS 存疑 FROM case_evidence WHERE verify_status = 2", None, 0),
    ("证据一共涉及多少个案件？",
     "SELECT COUNT(DISTINCT case_id) AS 案件数 FROM case_evidence", None, 0),

    # ── 嫌疑人关系（4）─────────────────────────────────────────
    ("嫌疑人关系一共记录了多少条？",
     "SELECT COUNT(*) AS 关系条数 FROM case_suspect_relation", None, 0),
    ("各关系类型分别有多少条？",
     "SELECT relation_type, COUNT(*) AS 条数 FROM case_suspect_relation GROUP BY relation_type",
     None, 0),
    ("关系数据里可信度不低于 0.8 的有多少条？",
     "SELECT COUNT(*) AS 条数 FROM case_suspect_relation WHERE confidence >= 0.8", None, 0),
    ("关系条数最多的前 6 个案件分别是多少条？",
     "SELECT case_id, COUNT(*) AS 条数 FROM case_suspect_relation "
     "GROUP BY case_id ORDER BY 条数 DESC, case_id LIMIT 6",
     "SELECT case_id, COUNT(*) AS 条数 FROM case_suspect_relation GROUP BY case_id", 6),

    # ── 办案民警（5）───────────────────────────────────────────
    ("实际办过案的民警一共有多少人？",
     "SELECT COUNT(DISTINCT handler_police_id) AS 民警数 FROM case_info "
     "WHERE handler_police_id IS NOT NULL", None, 0),
    ("各角色的民警分别有多少人？",
     "SELECT role, COUNT(*) AS 人数 FROM sys_user GROUP BY role", None, 0),
    ("在职民警有多少人？",
     "SELECT COUNT(*) AS 在职人数 FROM sys_user WHERE status = 1", None, 0),
    ("主办案件数最多的前 3 名民警各自主办了多少个案件？",
     "SELECT u.real_name, COUNT(*) AS 案件数 FROM case_info c "
     "JOIN sys_user u ON u.user_id = c.handler_police_id "
     "GROUP BY c.handler_police_id, u.real_name ORDER BY 案件数 DESC, u.real_name LIMIT 3",
     "SELECT u.real_name, COUNT(*) AS 案件数 FROM case_info c "
     "JOIN sys_user u ON u.user_id = c.handler_police_id "
     "GROUP BY c.handler_police_id, u.real_name", 3),
    ("民警表里各所属单位分别有多少名民警？",
     "SELECT police_unit, COUNT(*) AS 人数 FROM sys_user GROUP BY police_unit", None, 0),

    # ── 行政区划（3）───────────────────────────────────────────
    ("行政区划里一共覆盖多少个区县？",
     "SELECT COUNT(*) AS 区县数 FROM case_region WHERE region_level = 3", None, 0),
    ("行政区划一共覆盖多少个地市？",
     "SELECT COUNT(*) AS 地市数 FROM case_region WHERE region_level = 2", None, 0),
    ("浙江省下面覆盖了多少个地市？",
     "SELECT COUNT(*) AS 地市数 FROM case_region WHERE province = '浙江省' AND region_level = 2",
     None, 0),

    # ── 跨表组合（6）──────────────────────────────────────────
    ("有冻结记录的案件一共有多少个？",
     "SELECT COUNT(DISTINCT case_id) AS 案件数 FROM case_freeze_record", None, 0),
    ("有报案记录的案件一共有多少个？",
     "SELECT COUNT(DISTINCT case_id) AS 案件数 FROM case_report", None, 0),
    ("有通话记录的案件一共有多少个？",
     "SELECT COUNT(DISTINCT case_id) AS 案件数 FROM case_call_record", None, 0),
    ("每个案件的证据份数里，最多的前 5 个案件分别是多少份？",
     "SELECT case_id, COUNT(*) AS 份数 FROM case_evidence "
     "GROUP BY case_id ORDER BY 份数 DESC, case_id LIMIT 5",
     "SELECT case_id, COUNT(*) AS 份数 FROM case_evidence GROUP BY case_id", 5),
    ("每个案件的报案数最多的前 3 个案件分别是多少条？",
     "SELECT case_id, COUNT(*) AS 报案数 FROM case_report "
     "GROUP BY case_id ORDER BY 报案数 DESC, case_id LIMIT 3",
     "SELECT case_id, COUNT(*) AS 报案数 FROM case_report GROUP BY case_id", 3),
    ("每个民警主办案件的冻结金额合计，最高的前 5 名民警分别是多少？",
     "SELECT u.real_name, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_info c ON c.case_id = f.case_id "
     "JOIN sys_user u ON u.user_id = c.handler_police_id "
     "GROUP BY c.handler_police_id, u.real_name ORDER BY 金额 DESC, u.real_name LIMIT 5",
     "SELECT u.real_name, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_info c ON c.case_id = f.case_id JOIN sys_user u ON u.user_id = c.handler_police_id "
     "GROUP BY c.handler_police_id, u.real_name", 5),
]


def _engine():
    ds = get_datasource_store().get(TENANT, DATASOURCE_ID)
    if not ds:
        raise SystemExit(f"❌ 数据源不存在: {DATASOURCE_ID}")
    return create_engine(compose_db_url(ds))


def _boundary_ok(conn, group_sql: str, n: int) -> tuple[bool, str]:
    rows = conn.execute(text(group_sql)).all()
    # 第二个选出的列就是排序键（本文件里全部按它 DESC）
    keys = sorted((float(r[1]) for r in rows), reverse=True)
    if len(keys) <= n:
        return True, f"仅 {len(keys)} 组（≤{n}）"
    if keys[n - 1] == keys[n]:
        return False, f"第 {n}/{n + 1} 名并列（{keys[n - 1]}）"
    return True, f"第 {n} 名 {keys[n - 1]} > 第 {n + 1} 名 {keys[n]}"


def validate(engine) -> list[dict]:
    out, bad = [], []
    with engine.connect() as conn:
        for q, sql, group_sql, n in CASES:
            try:
                res = conn.execute(text(sql))
                rows = res.fetchall()
                cols = list(res.keys())
            except Exception as e:  # noqa: BLE001
                bad.append(f"[执行失败] {q} :: {e}")
                continue
            if not rows:
                bad.append(f"[零行] {q}")
                continue
            if n and group_sql:
                ok, why = _boundary_ok(conn, group_sql, n)
                if not ok:
                    bad.append(f"[Top-{n} 边界不稳定] {q} :: {why}")
                    continue
            out.append({"question": q, "expected_sql": sql,
                        "note": f"{len(rows)} 行 × {len(cols)} 列"})
    if bad:
        print("❌ 题目校验未通过（一条都不落库）：")
        for b in bad:
            print("   -", b)
        raise SystemExit(1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    init_meta_db()
    engine = _engine()
    cases = validate(engine)
    print(f"✅ {len(cases)} 道题全部校验通过（可执行、非空、Top-N 无并列）")

    existing = next((s for s in ev.list_sets(TENANT) if s["name"] == SET_NAME), None)
    if existing:
        print(f"⚠️ 已存在同名评估集 {existing['id']}（{len(ev.list_cases(existing['id'], TENANT))} 条），"
              f"本脚本不覆盖；要重建请先 `scripts/nl2sql_eval.py set-delete --set {existing['id']} --yes`")
        return 0
    if args.dry_run:
        print("（--dry-run：不落库）")
        return 0

    s = ev.create_set(
        SET_NAME, TENANT,
        note="本体增强 A/B 专用：70 道新表题（冻结/报案/通话/银行卡/链路/设备/证据/"
             "关系/民警/区划 + 跨表），措辞用业务词；标准 SQL 人写、脚本校验可执行且非空、"
             "Top-N 边界无并列。对照组请用老集合「人工标注集」当回归基线。",
        datasource_id=DATASOURCE_ID, db_name=DB_NAME, created_by="seed",
        cases=cases,
    )
    print(f"✅ 已建评估集 {s['id']} · {len(cases)} 条用例")
    print(f"   跑法：scripts/nl2sql_eval.py run --set {s['id']} --label 'off 基线'")
    print(f"         scripts/nl2sql_eval.py run --set {s['id']} --label 'on 臂' --use-ontology")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
