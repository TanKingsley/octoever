#!/usr/bin/env python3
"""建「本体评估集（跨表 v3）」—— **每一道题的答案都必须跨表**。

为什么另立一套（这是「换仪器」的配套）：

- v2 那 70 道题里只有 **2 道**题的期望 SQL 需要 JOIN ⇒ 端到端正确率对本体的机制
  基本是**盲的**（`scripts/nl2sql_join_audit.py` 实测：单表题两臂表召回都是 96%）。
- 本体的机制是「该用哪张表、该按哪条键连」——它只有在**必须连表**的题上才可观测。
- 本套题的目标不是"算得更准"，而是**让判别指标有分母**：25 道题里每道至少 1 个 JOIN。

四条出题纪律：
1. **标准 SQL 人写、机器验**：逐条执行，要求成功且至少一行；跑不通就整体中止。
2. **每道题必须含 JOIN**：脚本硬校验（`JOIN_RE`），⛔ 不靠人眼看。
3. **Top-N 无并列**：第 N 名与第 N+1 名排序键不同，否则标准答案随行序漂。
4. **措辞用业务词**（"通话次数""涉案设备""冻结金额"），这样本体才会命中对应的
   术语/指标 ⇒ 才有 `table_hints` / `join_paths` 可提示。表名只在一两题里出现。

⚠️ 落库前会打印**每题的本体提示命中情况**（提示表数 / 关联条数）。这个数字是
本套题"能不能测到本体"的自检：命中为 0 的题，on 臂与 off 臂的提示完全一样，
它对本体是中立题 —— 允许存在，但要知道有几道。

用法：
    .venv/bin/python scripts/seed_ontology_join_eval_set.py --dry-run   # 只校验
    .venv/bin/python scripts/seed_ontology_join_eval_set.py             # 建集
"""
from __future__ import annotations

import argparse
import re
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
SET_NAME = "本体评估集（跨表 v3）"

JOIN_RE = re.compile(r"\bJOIN\b", re.I)

# (question, sql, group_sql|None, top_n|0)
# group_sql = 去掉 ORDER BY / LIMIT 的同源分组查询，用来验 Top-N 边界无并列。
CASES: list[tuple[str, str, str | None, int]] = [
    # ── 通话 → 嫌疑人 / 案件（3）────────────────────────────────
    ("通话总时长最长的前 5 名嫌疑人分别通话多少秒？",
     "SELECT s.name, SUM(r.duration_sec) AS 总时长秒 FROM case_call_record r "
     "JOIN case_suspect s ON s.suspect_id = r.suspect_id "
     "GROUP BY r.suspect_id, s.name ORDER BY 总时长秒 DESC, s.name LIMIT 5",
     "SELECT s.name, SUM(r.duration_sec) AS 总时长秒 FROM case_call_record r "
     "JOIN case_suspect s ON s.suspect_id = r.suspect_id GROUP BY r.suspect_id, s.name", 5),
    ("各类案件的电话通话总时长分别是多少秒？",
     "SELECT c.case_type, SUM(r.duration_sec) AS 总时长秒 FROM case_call_record r "
     "JOIN case_info c ON c.case_id = r.case_id GROUP BY c.case_type", None, 0),
    ("关键通话里，各案件等级分别有多少通？",
     "SELECT c.case_level, COUNT(*) AS 关键通话数 FROM case_call_record r "
     "JOIN case_info c ON c.case_id = r.case_id WHERE r.is_key_call = 1 "
     "GROUP BY c.case_level", None, 0),

    # ── 设备 → 嫌疑人 / 案件（2）────────────────────────────────
    ("持有涉案设备最多的前 5 名嫌疑人分别有多少台设备？",
     "SELECT s.name, COUNT(*) AS 设备数 FROM case_device d "
     "JOIN case_suspect s ON s.suspect_id = d.suspect_id "
     "GROUP BY d.suspect_id, s.name ORDER BY 设备数 DESC, s.name LIMIT 5",
     "SELECT s.name, COUNT(*) AS 设备数 FROM case_device d "
     "JOIN case_suspect s ON s.suspect_id = d.suspect_id GROUP BY d.suspect_id, s.name", 5),
    ("各办案单位查获的涉案设备分别有多少台？",
     "SELECT c.police_unit, COUNT(*) AS 台数 FROM case_device d "
     "JOIN case_info c ON c.case_id = d.case_id GROUP BY c.police_unit", None, 0),

    # ── 证据 → 案件（3）─────────────────────────────────────────
    ("证据份数最多的前 5 个案件名称分别有多少份？",
     "SELECT c.case_name, COUNT(*) AS 份数 FROM case_evidence e "
     "JOIN case_info c ON c.case_id = e.case_id "
     "GROUP BY e.case_id, c.case_name ORDER BY 份数 DESC, c.case_name LIMIT 5",
     "SELECT c.case_name, COUNT(*) AS 份数 FROM case_evidence e "
     "JOIN case_info c ON c.case_id = e.case_id GROUP BY e.case_id, c.case_name", 5),
    ("各办案单位收集的证据材料分别有多少份？",
     "SELECT c.police_unit, COUNT(*) AS 份数 FROM case_evidence e "
     "JOIN case_info c ON c.case_id = e.case_id GROUP BY c.police_unit", None, 0),
    ("各案件等级的证据份数分别是多少？",
     "SELECT c.case_level, COUNT(*) AS 份数 FROM case_evidence e "
     "JOIN case_info c ON c.case_id = e.case_id GROUP BY c.case_level", None, 0),

    # ── 银行卡 → 账户 / 案件（3）────────────────────────────────
    ("名下涉案银行卡授信额度合计最高的前 5 个账户户名分别是多少？",
     "SELECT a.account_name, ROUND(SUM(b.credit_limit), 2) AS 额度 FROM case_bank_card b "
     "JOIN case_account a ON a.account_id = b.account_id "
     "GROUP BY b.account_id, a.account_name ORDER BY 额度 DESC, a.account_name LIMIT 5",
     "SELECT a.account_name, ROUND(SUM(b.credit_limit), 2) AS 额度 FROM case_bank_card b "
     "JOIN case_account a ON a.account_id = b.account_id GROUP BY b.account_id, a.account_name", 5),
    ("各案件类型的涉案银行卡数量分别是多少张？",
     "SELECT c.case_type, COUNT(*) AS 卡数 FROM case_bank_card b "
     "JOIN case_info c ON c.case_id = b.case_id GROUP BY c.case_type", None, 0),
    ("涉案银行卡数量最多的前 5 个案件名称分别有多少张？",
     "SELECT c.case_name, COUNT(*) AS 卡数 FROM case_bank_card b "
     "JOIN case_info c ON c.case_id = b.case_id "
     "GROUP BY b.case_id, c.case_name ORDER BY 卡数 DESC, c.case_name LIMIT 5",
     "SELECT c.case_name, COUNT(*) AS 卡数 FROM case_bank_card b "
     "JOIN case_info c ON c.case_id = b.case_id GROUP BY b.case_id, c.case_name", 5),

    # ── 冻结 → 案件 / 账户（4）─────────────────────────────────
    ("冻结金额合计最高的前 5 个办案单位分别是多少？",
     "SELECT c.police_unit, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_info c ON c.case_id = f.case_id "
     "GROUP BY c.police_unit ORDER BY 金额 DESC, c.police_unit LIMIT 5",
     "SELECT c.police_unit, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_info c ON c.case_id = f.case_id GROUP BY c.police_unit", 5),
    ("各案件等级的冻结金额合计分别是多少？",
     "SELECT c.case_level, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_info c ON c.case_id = f.case_id GROUP BY c.case_level", None, 0),
    ("冻结金额合计最高的前 5 个涉案账户户名分别是多少？",
     "SELECT a.account_name, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_account a ON a.account_id = f.account_id "
     "GROUP BY f.account_id, a.account_name ORDER BY 金额 DESC, a.account_name LIMIT 5",
     "SELECT a.account_name, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_account a ON a.account_id = f.account_id GROUP BY f.account_id, a.account_name", 5),
    ("各账户类型的冻结金额合计分别是多少？",
     "SELECT a.account_type, ROUND(SUM(f.freeze_amount), 2) AS 金额 FROM case_freeze_record f "
     "JOIN case_account a ON a.account_id = f.account_id GROUP BY a.account_type", None, 0),

    # ── 资金流水 → 嫌疑人 / 受害人（2）──────────────────────────
    ("资金流水涉及金额最高的前 5 名嫌疑人分别是多少？",
     "SELECT s.name, ROUND(SUM(f.transfer_money), 2) AS 金额 FROM case_fund_flow f "
     "JOIN case_suspect s ON s.suspect_id = f.suspect_id "
     "GROUP BY f.suspect_id, s.name ORDER BY 金额 DESC, s.name LIMIT 5",
     "SELECT s.name, ROUND(SUM(f.transfer_money), 2) AS 金额 FROM case_fund_flow f "
     "JOIN case_suspect s ON s.suspect_id = f.suspect_id GROUP BY f.suspect_id, s.name", 5),
    ("资金流水涉及金额最高的前 5 名受害人分别是多少？",
     "SELECT v.name, ROUND(SUM(f.transfer_money), 2) AS 金额 FROM case_fund_flow f "
     "JOIN case_victim v ON v.victim_id = f.victim_id "
     "GROUP BY f.victim_id, v.name ORDER BY 金额 DESC, v.name LIMIT 5",
     "SELECT v.name, ROUND(SUM(f.transfer_money), 2) AS 金额 FROM case_fund_flow f "
     "JOIN case_victim v ON v.victim_id = f.victim_id GROUP BY f.victim_id, v.name", 5),

    # ── 资金链路 → 账户 / 案件（3）──────────────────────────────
    ("各案件等级的资金链路转账总额分别是多少？",
     "SELECT c.case_level, ROUND(SUM(t.transfer_money), 2) AS 金额 FROM case_transfer_chain t "
     "JOIN case_info c ON c.case_id = t.case_id GROUP BY c.case_level", None, 0),
    ("资金链路里转出金额合计最高的前 5 个账户户名分别是多少？",
     "SELECT a.account_name, ROUND(SUM(t.transfer_money), 2) AS 金额 FROM case_transfer_chain t "
     "JOIN case_account a ON a.account_id = t.from_account_id "
     "GROUP BY t.from_account_id, a.account_name ORDER BY 金额 DESC, a.account_name LIMIT 5",
     "SELECT a.account_name, ROUND(SUM(t.transfer_money), 2) AS 金额 FROM case_transfer_chain t "
     "JOIN case_account a ON a.account_id = t.from_account_id "
     "GROUP BY t.from_account_id, a.account_name", 5),
    ("资金链路里收款金额合计最高的前 5 个账户户名分别是多少？",
     "SELECT a.account_name, ROUND(SUM(t.transfer_money), 2) AS 金额 FROM case_transfer_chain t "
     "JOIN case_account a ON a.account_id = t.to_account_id "
     "GROUP BY t.to_account_id, a.account_name ORDER BY 金额 DESC, a.account_name LIMIT 5",
     "SELECT a.account_name, ROUND(SUM(t.transfer_money), 2) AS 金额 FROM case_transfer_chain t "
     "JOIN case_account a ON a.account_id = t.to_account_id "
     "GROUP BY t.to_account_id, a.account_name", 5),

    # ── 报案 → 受害人 / 案件（3）────────────────────────────────
    ("各受害等级的报案数分别是多少？",
     "SELECT v.harm_level, COUNT(*) AS 报案数 FROM case_report r "
     "JOIN case_victim v ON v.victim_id = r.victim_id GROUP BY v.harm_level", None, 0),
    ("各案件等级的报案数分别是多少？",
     "SELECT c.case_level, COUNT(*) AS 报案数 FROM case_report r "
     "JOIN case_info c ON c.case_id = r.case_id GROUP BY c.case_level", None, 0),
    ("报案涉及的受害人损失金额合计最高的前 5 个案件名称分别是多少？",
     "SELECT c.case_name, ROUND(SUM(v.loss_money), 2) AS 金额 FROM case_report r "
     "JOIN case_victim v ON v.victim_id = r.victim_id "
     "JOIN case_info c ON c.case_id = r.case_id "
     "GROUP BY r.case_id, c.case_name ORDER BY 金额 DESC, c.case_name LIMIT 5",
     "SELECT c.case_name, ROUND(SUM(v.loss_money), 2) AS 金额 FROM case_report r "
     "JOIN case_victim v ON v.victim_id = r.victim_id JOIN case_info c ON c.case_id = r.case_id "
     "GROUP BY r.case_id, c.case_name", 5),

    # ── 嫌疑人关系 → 嫌疑人 / 案件（2）──────────────────────────
    ("关系条数最多的前 5 名嫌疑人（关系甲端）分别是多少条？",
     "SELECT s.name, COUNT(*) AS 条数 FROM case_suspect_relation r "
     "JOIN case_suspect s ON s.suspect_id = r.suspect_a_id "
     "GROUP BY r.suspect_a_id, s.name ORDER BY 条数 DESC, s.name LIMIT 5",
     "SELECT s.name, COUNT(*) AS 条数 FROM case_suspect_relation r "
     "JOIN case_suspect s ON s.suspect_id = r.suspect_a_id GROUP BY r.suspect_a_id, s.name", 5),
    ("嫌疑人关系可信度合计最高的前 5 个案件名称分别是多少？",
     "SELECT c.case_name, ROUND(SUM(r.confidence), 2) AS 可信度 FROM case_suspect_relation r "
     "JOIN case_info c ON c.case_id = r.case_id "
     "GROUP BY r.case_id, c.case_name ORDER BY 可信度 DESC, c.case_name LIMIT 5",
     "SELECT c.case_name, ROUND(SUM(r.confidence), 2) AS 可信度 FROM case_suspect_relation r "
     "JOIN case_info c ON c.case_id = r.case_id GROUP BY r.case_id, c.case_name", 5),

    # ── 案件 → 民警（3）────────────────────────────────────────
    ("各角色的民警主办的案件数分别是多少？",
     "SELECT u.role, COUNT(*) AS 案件数 FROM case_info c "
     "JOIN sys_user u ON u.user_id = c.handler_police_id GROUP BY u.role", None, 0),
    ("各所属单位里主办过案件的民警人数分别是多少？",
     "SELECT u.police_unit, COUNT(DISTINCT u.user_id) AS 民警人数 FROM case_info c "
     "JOIN sys_user u ON u.user_id = c.handler_police_id GROUP BY u.police_unit", None, 0),
    ("民警主办案件的冻结金额合计最高的前 5 名民警分别是多少？",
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
            if not JOIN_RE.search(sql):
                bad.append(f"[没有 JOIN] {q}")
                continue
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


def hint_report(questions: list[str]) -> None:
    """自检：这套题到底能不能测到本体（命中为 0 的题对 on/off 是中立题）。"""
    from octoever.semantic.resolver import SemanticResolver
    r = SemanticResolver(tenant_id=TENANT, role="admin", datasource_id=DATASOURCE_ID)
    zero_table = zero_join = 0
    print("\n每题的本体提示命中（表数 / 关联条数）：")
    for q in questions:
        ctx = r.resolve(q).context
        nt, nj = len(ctx.table_hints), len(ctx.join_paths)
        zero_table += nt == 0
        zero_join += nj == 0
        print(f"  {nt:>2} 表 / {nj:>2} 关联  {q}")
    n = len(questions)
    print(f"\n汇总：{n} 题中 提示表为 0 的 {zero_table} 道 · 关联为 0 的 {zero_join} 道")
    if zero_join:
        print("⚠️ 关联为 0 的题：本体在它们上面不会有 join_paths 提示（仍可测选表）。")
    if zero_table:
        print("⚠️ 提示表为 0 的题：on/off 提示完全相同，对本体是中立题。")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    init_meta_db()
    engine = _engine()
    cases = validate(engine)
    print(f"✅ {len(cases)} 道题全部校验通过（含 JOIN、可执行、非空、Top-N 无并列）")
    hint_report([c["question"] for c in cases])

    existing = next((s for s in ev.list_sets(TENANT) if s["name"] == SET_NAME), None)
    if existing:
        print(f"⚠️ 已存在同名评估集 {existing['id']}（{len(ev.list_cases(existing['id'], TENANT))} 条），"
              f"本脚本不覆盖；要重建请先 "
              f"`scripts/nl2sql_eval.py set-delete --set {existing['id']} --yes`")
        return 0
    if args.dry_run:
        print("（--dry-run：不落库）")
        return 0

    s = ev.create_set(
        SET_NAME, TENANT,
        note="本体增强机制测试专用：25 道题**每题必须跨表**（脚本硬校验含 JOIN）。"
             "用途是给「表召回 / 连接键召回」这类确定性指标提供分母 —— v2 的 70 道题里"
             "只有 2 道需要 JOIN，端到端口径对本体的机制基本是盲的。"
             "标准 SQL 人写、脚本校验可执行且非空、Top-N 边界无并列；措辞用业务词，"
             "以便本体命中术语/指标并给出表提示与连接提示。",
        datasource_id=DATASOURCE_ID, db_name=DB_NAME, created_by="seed",
        cases=cases,
    )
    print(f"✅ 已建评估集 {s['id']} · {len(cases)} 条用例")
    print(f"   跑法：scripts/nl2sql_eval.py run --set {s['id']} --label 'r1-off' --candidates 1")
    print(f"         scripts/nl2sql_eval.py run --set {s['id']} --label 'r1-on' --candidates 1 --use-ontology")
    print(f"   审计：scripts/nl2sql_join_audit.py --set {s['id']} --detail")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
