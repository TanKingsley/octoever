#!/usr/bin/env python3
"""NL2SQL 效果评估 CLI —— 建评估集 / 跑回放 / 看指标变化 / 人工抽验。

用法（在仓库根目录）：

    # 0) 冷启动：把「人工策展」的 few-shot 示例导成一个评估集
    python scripts/nl2sql_eval.py seed --tenant default

    # 1) 看一眼有哪些评估集 / 用例
    python scripts/nl2sql_eval.py sets
    python scripts/nl2sql_eval.py cases --set <set_id>

    # 2) 跑一批（label 是你自己写的批次说明，对比表按它读）
    python scripts/nl2sql_eval.py run --set <set_id> --label "改值索引前"

    # 3) 改完东西再跑一批，然后看变化
    python scripts/nl2sql_eval.py run --set <set_id> --label "改值索引后"
    python scripts/nl2sql_eval.py compare --set <set_id>

    # 4) 看某批逐条明细（含生成的 SQL 与标准答案）
    python scripts/nl2sql_eval.py report --run <run_id>

    # 5) 人工抽验（good / fair / bad；传空串清除）
    python scripts/nl2sql_eval.py rate --item <item_id> --rating good --by 张三

    # 6) 标注队列：历史对话 → 候选 → 人确认 → 标准答案
    #    默认只列「跑出过结果」的问题并按问题去重；模型答错的就在这里 --sql 改好再采纳。
    python scripts/nl2sql_eval.py candidates            # --bucket failed|unrecorded|all，--all 连脏数据
    python scripts/nl2sql_eval.py adopt --id <source_id> [--sql '改写后的 SQL'] \
        [--ds <数据源id> --db <库名>] --by 张三          # 首次建集时钉住数据源
    python scripts/nl2sql_eval.py reject --id <source_id> --note "问题没有业务含义"

    # 7) 改已采纳的标准答案：--overwrite 重采（原地改那条用例），或直接改用例
    python scripts/nl2sql_eval.py adopt --id <source_id> --sql '...' --overwrite
    python scripts/nl2sql_eval.py case-edit --set <set_id> --case <case_id> --sql '...'
    python scripts/nl2sql_eval.py case-delete --set <set_id> --case <case_id>

    # 8) 删掉建错的整套（默认只打印会删什么，--yes 才真删）
    python scripts/nl2sql_eval.py set-delete --set <set_id> --yes

🔴 需要 .env 里的业务库配置能连上（与线上同一条解析路径）。回放**不写**查询历史 /
对话 / 审计，**不读不写**语义缓存，**不做** few-shot 自动入库（见 `nl2sql_eval.py` 抬头）。

⚠️ `seed` 只收**非自动**示例：`auto`/`auto_agent` 是模型自己攒的，拿它当标准答案
等于用被测物定义正确答案。没有人工示例时会建一个空评估集（不报错）。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever import nl2sql_eval as ev
from octoever.models.base import init_meta_db


def _pct(v) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _short(s: str, n: int) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def cmd_seed(args) -> int:
    s = ev.seed_from_fewshot(args.tenant, set_name=args.name, created_by=args.by)
    print(f"评估集已创建: {s['id']}  「{s['name']}」  用例 {s.get('case_count', 0)} 条")
    if not s.get("case_count"):
        print("⚠️ 没有导入到用例：该空间还没有人工策展/手工添加的 few-shot 示例。")
        print("   → 先在工作台里把确认过的问题收藏并发布（会打上 curated 标签），再重跑本命令。")
    return 0


def cmd_sets(args) -> int:
    rows = ev.list_sets(args.tenant)
    if not rows:
        print("还没有评估集。先跑: python scripts/nl2sql_eval.py seed")
        return 0
    print(f"{'id':<34} {'用例':>4}  {'创建时间':<19}  名称")
    for r in rows:
        n = ev.get_set(r["id"], args.tenant)
        print(f"{r['id']:<34} {(n or {}).get('case_count', 0):>4}  "
              f"{r['created_at'][:19]:<19}  {r['name']}")
    return 0


def cmd_cases(args) -> int:
    rows = ev.list_cases(args.set, args.tenant)
    if not rows:
        print("该评估集没有用例。")
        return 0
    for r in rows:
        print(f"[{r['seq']:>3}] {r['question']}")
        print(f"      id : {r['id']}")
        print(f"      SQL: {_short(r['expected_sql'], 160)}")
    print(f"\n共 {len(rows)} 条")
    return 0


def cmd_case_edit(args) -> int:
    try:
        r = ev.update_case(args.set, args.case, args.tenant,
                           question=args.question, expected_sql=args.sql,
                           note=args.note)
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    print(f"已更新用例 [{r['seq']}] {r['question']}")
    print(f"      SQL: {_short(r['expected_sql'], 160)}")
    print("⚠️ 已跑过的批次里存的是**当时**的标准 SQL，不会跟着变（那是事实记录）。")
    return 0


def cmd_case_delete(args) -> int:
    ok = ev.delete_case(args.set, args.case, args.tenant)
    if not ok:
        print("❌ 用例不存在")
        return 1
    print("已删除该用例；对应的候选已打回标注队列（可以重新采纳）。")
    return 0


def cmd_set_delete(args) -> int:
    """删整集。默认只打印会删什么，`--yes` 才真删。"""
    s = ev.get_set(args.set, args.tenant)
    if s is None:
        print("❌ 评估集不存在")
        return 1
    runs = ev.list_runs(args.set, args.tenant, limit=10000)
    print(f"评估集「{s['name']}」· 用例 {s['case_count']} 条 · 历史批次 {len(runs)} 个")
    print("删除会一并清掉：用例、历史批次与逐条明细、指向这些用例的标注决定"
          "（那批候选会回到标注队列）。")
    if not args.yes:
        print("没加 --yes，什么都没删。确认后重跑并加 --yes。")
        return 0
    if ev.active_run(args.set, args.tenant) is not None:
        print("❌ 这套评估集有一批正在跑，等它结束再删")
        return 1
    if not ev.delete_set(args.set, args.tenant):
        print("❌ 删除失败（评估集不存在？）")
        return 1
    print("已删除。")
    return 0


def cmd_run(args) -> int:
    try:
        run = asyncio.run(ev.run_eval(
            args.set, args.tenant, username=args.by, label=args.label, limit=args.limit,
            use_ontology=args.use_ontology,
            candidates=args.candidates,
        ))
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    s = run.get("summary") or {}
    print(f"批次: {run['id']}  「{run.get('label') or '未命名'}」")
    print(f"用例 {s.get('total')} 条 · 可判定 {s.get('judged')} 条 · "
          f"正确 {s.get('matched')} 条 ⇒ 正确率 {_pct(s.get('accuracy'))}")
    # 宽松口径与严格口径**并列**：差出来的那些条就是「值答对了、只是多给了展示列」。
    if s.get("relaxed_known"):
        print(f"宽松正确率 {_pct(s.get('relaxed_accuracy'))}（{s.get('relaxed_matched')}/"
              f"{s.get('relaxed_known')}，多出展示列算对）· 其中值对形状不同 "
              f"{s.get('shape_only', 0)} 条")
    print(f"执行成功率 {_pct(s.get('exec_rate'))} · 列名一致率 {_pct(s.get('cols_rate'))} · "
          f"平均置信度 {s.get('avg_confidence')}")
    if s.get("expected_bad"):
        print(f"⚠️ {s['expected_bad']} 条标准 SQL 跑不通/不可判定（不进正确率分母）")
    if s.get("truncated"):
        print(f"⚠️ {s['truncated']} 条结果被截断（判为无法比较）")
    return 0


def cmd_runs(args) -> int:
    rows = ev.list_runs(args.set or "", args.tenant, limit=args.limit)
    if not rows:
        print("还没有回放批次。")
        return 0
    print(f"{'run_id':<34} {'状态':<8} {'正确率':>7} {'放宽':>7} {'执行率':>7} {'可判':>5}  {'时间':<19} label")
    for r in rows:
        s = r.get("summary") or {}
        print(f"{r['id']:<34} {r['status']:<8} {_pct(s.get('accuracy')):>7} "
              f"{_pct(s.get('relaxed_accuracy')):>7} "
              f"{_pct(s.get('exec_rate')):>7} {s.get('judged', 0):>5}  "
              f"{r['created_at'][:19]:<19} {r.get('label') or ''}")
    return 0


def cmd_compare(args) -> int:
    rows = list(reversed(ev.list_runs(args.set, args.tenant, limit=args.limit)))
    done = [r for r in rows if r.get("status") == ev.STATUS_DONE]
    if not done:
        print("还没有已完成的回放批次。")
        return 0
    print(f"评估集 {args.set} · 最近 {len(done)} 批\n")
    print(f"{'批次':<28} {'正确率':>8} {'放宽':>8} {'执行率':>8} {'列名':>8} {'可判':>5} {'置信':>6}")
    prev = None
    for r in done:
        s = r.get("summary") or {}
        acc = s.get("accuracy")
        delta = ""
        if prev is not None and acc is not None and prev is not None:
            d = (acc - prev) * 100
            delta = f"  ({d:+.1f}pp)"
        label = _short(r.get("label") or r["id"][:8], 24)
        print(f"{label:<28} {_pct(acc):>8} {_pct(s.get('relaxed_accuracy')):>8} "
              f"{_pct(s.get('exec_rate')):>8} "
              f"{_pct(s.get('cols_rate')):>8} {s.get('judged', 0):>5} "
              f"{s.get('avg_confidence') if s.get('avg_confidence') is not None else '—'!s:>6}{delta}")
        if acc is not None:
            prev = acc
    print("\n⚠️ 样本量小的时候别读单个百分点的变化：先看逐条明细（report），")
    print("   确认变的是「原来就答错的」还是「原来答对的」。")
    return 0


def cmd_report(args) -> int:
    rep = ev.report(args.run, args.tenant)
    if rep is None:
        print("批次不存在。")
        return 1
    s = rep["summary"]
    print(f"批次 {rep['id']} · {rep.get('label') or '未命名'} · {rep['created_at'][:19]}")
    print(f"正确率 {_pct(s['accuracy'])}（{s['matched']}/{s['judged']}） · "
          f"执行率 {_pct(s['exec_rate'])} · 列名一致率 {_pct(s['cols_rate'])}")
    if s.get("relaxed_known"):
        print(f"宽松正确率 {_pct(s['relaxed_accuracy'])}（{s['relaxed_matched']}/"
              f"{s['relaxed_known']}，多出展示列算对）· 其中值对形状不同 "
              f"{s.get('shape_only', 0)} 条")
    print("-" * 100)
    for i in rep["items"]:
        mark = {"match": "✅", "mismatch": "❌", "unknown": "❔"}[i["outcome"]]
        # 严格判错但宽松判对 ⇒ 值答对了、只是多给展示列（最容易被人误读成"错"的一类）
        shape = " 🟡值对·多列" if (i.get("result_match") is False
                                  and i.get("relaxed_match") is True) else ""
        print(f"{mark} [{i['seq']:>3}] {_short(i['question'], 70)}{shape}")
        print(f"      {i['match_detail'] or i['error'] or '—'}")
        if i["outcome"] == "mismatch" or args.all:
            print(f"      生成: {_short(i['sql'], 150)}")
            print(f"      标准: {_short(i['expected_sql'], 150)}")
        if i.get("rating"):
            print(f"      人工: {i['rating']}（{i.get('rated_by') or '-'}）")
    return 0


def cmd_rate(args) -> int:
    try:
        ok = ev.set_item_rating(args.item, args.rating, args.by, tenant_id=args.tenant)
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    print("已记录" if ok else "条目不存在")
    return 0


_STATUS_MARK = {"ok": "✅", "failed": "❌", "unrecorded": "◌"}


def cmd_candidates(args) -> int:
    got = ev.list_candidates(args.tenant, limit=args.limit, offset=args.offset,
                             bucket=args.bucket, include_junk=args.all)
    if not got["items"]:
        print("没有待标注候选（历史对话里的问题都已决定或已进评估集）。")
        return 0
    print(f"[{args.bucket}] 待标注 {got['total']} 个问题"
          f"（本次显示 {len(got['items'])} 个"
          + ("，⚠️ 已到扫描上限，总数可能偏小" if got.get("truncated") else "") + "）")
    for c in got["items"]:
        mark = _STATUS_MARK.get(c["status"], "?")
        sib = f"  ×{c['siblings']}" if c.get("siblings", 1) > 1 else ""
        print(f"{mark} {c['source_id']}  {_short(c['question'], 64)}{sib}")
        print(f"      SQL: {_short(c['sql'], 120)}")
        if c["execution_error"]:
            print(f"      错误: {_short(c['execution_error'], 100)}")
    print("\n采纳: python scripts/nl2sql_eval.py adopt --id <source_id> [--sql '改写后的 SQL']")
    return 0


def cmd_adopt(args) -> int:
    try:
        r = ev.adopt_candidate(args.tenant, source_id=args.id,
                               expected_sql=args.sql or "", username=args.by,
                               set_id=args.set_id, overwrite=args.overwrite,
                               datasource_id=args.ds, db_name=args.db,
                               db_names=args.dbs or None)
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    if r["already"]:
        print(f"该候选已标注过（{r['decision']}，case={r['case_id'] or '—'}）")
        print("   → 要改标准答案请加 --overwrite（或直接改用例：case-edit）。")
    elif r.get("overwritten"):
        print(f"已覆盖 → 用例 {r['case_id']}（评估集 {r['set_id']}，第 {r['seq']} 条）")
    else:
        print(f"已采纳 → 用例 {r['case_id']}（评估集 {r['set_id']}，第 {r['seq']} 条）")
    return 0


def cmd_reject(args) -> int:
    try:
        r = ev.reject_candidate(args.tenant, source_id=args.id,
                                username=args.by, note=args.note)
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    print("已标注过" if r["already"] else "已放弃该候选")
    return 0


def _mk(sub, name, **kw):
    """子命令解析器 ＋ 自己的 `--tenant`。

    ⚠️ argparse 的**顶层**选项必须写在子命令**之前**；本文件文档里的用法是
    `seed --tenant default`（更像人话）⇒ 每个子命令必须自己再声明一次。
    `SUPPRESS` 保证没写时不会把顶层那个值覆盖成 None。
    """
    sp = sub.add_parser(name, **kw)
    sp.add_argument("--tenant", default=argparse.SUPPRESS)
    return sp


def main() -> int:
    p = argparse.ArgumentParser(description="NL2SQL 效果评估")
    p.add_argument("--tenant", default="default", help="空间 id（默认 default）")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = _mk(sub, "seed", help="从人工策展的 few-shot 示例建评估集")
    sp.add_argument("--name", default="冷启动评估集")
    sp.add_argument("--by", default="")
    sp.set_defaults(func=cmd_seed)

    sp = _mk(sub, "sets", help="列出评估集")
    sp.set_defaults(func=cmd_sets)

    sp = _mk(sub, "cases", help="列出评估集里的用例")
    sp.add_argument("--set", required=True)
    sp.set_defaults(func=cmd_cases)

    sp = _mk(sub, "case-edit", help="改用例的问题 / 标准 SQL / 备注")
    sp.add_argument("--set", required=True)
    sp.add_argument("--case", required=True, help="用例 id（cases 输出里的 id 那行）")
    sp.add_argument("--question", default=None)
    sp.add_argument("--sql", default=None, help="新的标准 SQL（必须是一条 SELECT）")
    sp.add_argument("--note", default=None)
    sp.set_defaults(func=cmd_case_edit)

    sp = _mk(sub, "case-delete", help="删用例（那条候选打回标注队列）")
    sp.add_argument("--set", required=True)
    sp.add_argument("--case", required=True)
    sp.set_defaults(func=cmd_case_delete)

    sp = _mk(sub, "set-delete", help="删整套评估集（用例 / 历史批次 / 标注决定一起删）")
    sp.add_argument("--set", required=True)
    sp.add_argument("--yes", action="store_true", help="确认删除（不加只打印会删什么）")
    sp.set_defaults(func=cmd_set_delete)

    sp = _mk(sub, "run", help="跑一批回放")
    sp.add_argument("--set", required=True)
    sp.add_argument("--label", default="")
    sp.add_argument("--limit", type=int, default=None, help="只跑前 N 条（调试用）")
    sp.add_argument("--use-ontology", action="store_true",
                    help="本体增强臂（默认关 = 与历史批次逐字节一致）；会记进批次快照")
    sp.add_argument("--candidates", type=int, default=None,
                    help="本批 SQL 候选数（评测建议 1：多候选是随机源，会淹没 3~5pp 的差异）；"
                         "为空用全局 sql_gen_candidates")
    sp.add_argument("--by", default="")
    sp.set_defaults(func=cmd_run)

    sp = _mk(sub, "runs", help="列出回放批次")
    sp.add_argument("--set", default="")
    sp.add_argument("--limit", type=int, default=50)
    sp.set_defaults(func=cmd_runs)

    sp = _mk(sub, "compare", help="看各批次指标变化")
    sp.add_argument("--set", required=True)
    sp.add_argument("--limit", type=int, default=12)
    sp.set_defaults(func=cmd_compare)

    sp = _mk(sub, "report", help="看某批逐条明细")
    sp.add_argument("--run", required=True)
    sp.add_argument("--all", action="store_true", help="连答对的也打印 SQL")
    sp.set_defaults(func=cmd_report)

    sp = _mk(sub, "rate", help="人工抽验")
    sp.add_argument("--item", required=True)
    sp.add_argument("--rating", required=True, choices=sorted(ev.RATING_VALUES))
    sp.add_argument("--by", default="")
    sp.set_defaults(func=cmd_rate)

    sp = _mk(sub, "candidates", help="列待标注候选（来自历史对话，按问题去重）")
    sp.add_argument("--limit", type=int, default=20)
    sp.add_argument("--offset", type=int, default=0)
    sp.add_argument("--bucket", default="executed",
                    choices=["executed", "failed", "unrecorded", "all"],
                    help="executed=跑出过结果的（默认）；failed=有错误原文的；"
                         "unrecorded=没记下结果的；all=全部")
    sp.add_argument("--all", action="store_true",
                    help="连压测序号 / 自动生成的问题一起列（默认隐藏）")
    sp.set_defaults(func=cmd_candidates)

    sp = _mk(sub, "adopt", help="采纳候选为标准答案")
    sp.add_argument("--id", required=True, help="候选 id（candidates 里的 source_id）")
    sp.add_argument("--sql", default="", help="改写后的标准 SQL（省略则用候选自己的）")
    sp.add_argument("--set", dest="set_id", default=None, help="目标评估集（默认「人工标注集」）")
    sp.add_argument("--overwrite", action="store_true",
                    help="覆盖已有决定（改错的标准答案走这里）")
    sp.add_argument("--ds", default=None, help="数据源 id（首次建集时钉进评估集）")
    sp.add_argument("--db", default=None, help="默认库名")
    sp.add_argument("--dbs", nargs="*", default=None, help="参与库列表")
    sp.add_argument("--by", default="")
    sp.set_defaults(func=cmd_adopt)

    sp = _mk(sub, "reject", help="放弃候选")
    sp.add_argument("--id", required=True)
    sp.add_argument("--note", default="")
    sp.add_argument("--by", default="")
    sp.set_defaults(func=cmd_reject)

    args = p.parse_args()
    init_meta_db()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
