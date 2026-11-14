"""本体增强的**确定性**审计：不调模型，只看已存批次里的 SQL 用了哪些表、怎么连的。

为什么另开一台仪器（`nl2sql_eval.py` 的正确率不够用）：

1. **正确率有 13~14/70 题的抖动**（同一配置重跑就翻，`sql_gen_candidates=1` 也压不住，
   抖动来自模型本身）。要测 2~3pp 的效应，得几百次观测。
2. **本体要影响的是"选表 / 选连接键"，不是"算得对不对"**。这两个量可以直接从 SQL 里
   数出来 —— 确定性、零噪声（实测：漏表数三轮结论一致，off 70/70、on 68/70）。
3. 🔴 **单表题对本体的机制是盲的**：68/70 道题一张表就能答，表召回两侧都在 96%。
   所以正确率口径天然测不到本体 —— 这是**题的问题**，换口径也救不回来。
   ⇒ 想用它测本体，评估集里必须有足够多的**必须跨表**的题。

判据口径（每个条目）：

- `t_rec`     期望表里被生成 SQL 用到的比例（选表对不对）
- `t_miss`    漏掉的期望表张数（宁可漏 0）
- `t_extra`   生成 SQL 多用的表张数（污染，⛔ 越小越好；本体"补表"若伤提示词，这里会涨）
- `j_rec`     期望的**跨表等值列对**在生成 SQL 里出现的比例（⚠️ 只认两边都是列、
              且分属不同表的等值；`ON x = y AND x.delete_mark = 0` 里的字面量比较
              不算连接键 —— 第一版把 ON 里所有列塞进集合，两侧都误报 42%）
- `hint_*`    本体提示的三率：提示命中（提示的表里有多少真该用）、提示召回（该用的表
              有多少被提示）、提示被用（提示的表有多少进了最终 SQL）

⚠️ 别名会先按 `表别名 -> 真表名` 还原，否则 `u.user_id` 与 `sys_user.user_id` 对不上。
⚠️ 解析失败（非 SELECT / 方言怪）的条目计入 `parse_fail`，⛔ 不当作 0 混进均值。
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict

import sqlglot
from sqlglot import exp

from octoever import nl2sql_eval as ev
from octoever.semantic.resolver import SemanticResolver


def _parse(sql: str):
    try:
        return sqlglot.parse_one(sql, read="mysql")
    except Exception:  # noqa: BLE001 —— 解析失败由调用方计入 parse_fail
        return None


def _tables(tree) -> set[str]:
    if tree is None:
        return set()
    return {t.name.lower() for t in tree.find_all(exp.Table) if t.name}


def _alias_map(tree) -> dict[str, str]:
    return {t.alias_or_name.lower(): t.name.lower()
            for t in tree.find_all(exp.Table) if t.name}


def _norm_col(col: exp.Column, amap: dict[str, str]) -> str:
    tbl = (col.table or "").lower()
    name = col.name.lower()
    if not tbl:
        return name
    return f"{amap.get(tbl, tbl)}.{name}"


def _join_keys(tree) -> set[tuple[str, ...]]:
    """连接键 = **跨表等值对**（去别名后排序成二元组）。

    🔴 不能把 ON 里的所有列塞进一个集合：真实 SQL 常写
    `ON ci.case_id = cr.case_id AND ci.delete_mark = 0` —— 把 `delete_mark`
    算进去就永远对不上标准 SQL（本仪器第一版就是栽在这里，两侧 JOIN 召回都报 42%）。
    只认两边都是列、且**分属不同表**的等值条件；`= 0` 这类字面量比较自动排除。

    隐式连接（`FROM a, b WHERE a.id = b.id`）用同一条规则覆盖 —— `find_all(EQ)`
    不区分它出现在 ON 还是 WHERE 里。

    ⚠️ `USING(col)` 无法可靠还原是哪两张表，退化成 `("using", col)`：
    两侧都写 USING 才可能相等；模型几乎都写 ON，这条只是兜底。
    """
    if tree is None:
        return set()
    amap = _alias_map(tree)
    out: set[tuple[str, ...]] = set()

    def add_pair(left: exp.Expression, right: exp.Expression) -> None:
        if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
            return
        lc, rc = _norm_col(left, amap), _norm_col(right, amap)
        lt, _, _ = lc.partition(".")
        rt, _, _ = rc.partition(".")
        if lt and rt and lt != rt:
            out.add(tuple(sorted((lc, rc))))

    for eq in tree.find_all(exp.EQ):
        add_pair(eq.this, eq.expression)
    for join in tree.find_all(exp.Join):
        for c in join.args.get("using") or []:
            out.add(("using", (c.name or "").lower()))
    return out


def _audit_run(run_id: str, tenant: str, cases: dict, hints: dict) -> list[dict]:
    rep = ev.report(run_id, tenant)
    if rep is None:
        raise SystemExit(f"批次不存在: {run_id}")
    rows = []
    for item in rep["items"]:
        case = cases.get(item["case_id"])
        if case is None:
            continue
        exp_tree = _parse(case["expected_sql"])
        got_tree = _parse(item["sql"] or "")
        exp_t = _tables(exp_tree)
        got_t = _tables(got_tree)
        exp_j = _join_keys(exp_tree)
        got_j = _join_keys(got_tree)
        hint_t, hint_j = hints.get(item["case_id"], (set(), 0))
        rows.append({
            "seq": item["seq"], "question": item["question"], "case_id": item["case_id"],
            "strict": bool(item.get("result_match")),
            "relaxed": bool(item.get("relaxed_match")),
            "parse_fail": got_tree is None,
            "t_rec": (len(exp_t & got_t) / len(exp_t)) if exp_t else None,
            "t_miss": len(exp_t - got_t), "t_extra": len(got_t - exp_t),
            "exp_tables": sorted(exp_t), "got_tables": sorted(got_t),
            "j_rec": (len(exp_j & got_j) / len(exp_j)) if exp_j else None,
            "n_join": len(exp_j),
            "hint_hit": (len(hint_t & exp_t) / len(hint_t)) if hint_t else None,
            "hint_rec": (len(hint_t & exp_t) / len(exp_t)) if (hint_t and exp_t) else None,
            "hint_used": (len(hint_t & got_t) / len(hint_t)) if hint_t else None,
            "hint_join_paths": hint_j,
        })
    return rows


def _avg(rows: list[dict], key: str) -> float | None:
    vals = [r[key] for r in rows if r[key] is not None]
    return sum(vals) / len(vals) if vals else None


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _rate(rows: list[dict], key: str) -> float | None:
    """判据命中率（分母只算**判过**的条目；`None` 未判不混进来）。"""
    vals = [r[key] for r in rows if r[key] is not None]
    return sum(1 for v in vals if v) / len(vals) if vals else None


def _arm(label: str) -> str:
    """从批次名里认实验臂（`r1-off-c1` / `run3-on`）；认不出就归 `?`。

    🔴 稳定性**必须按臂算**：把 on/off 混在一起数"不一致"，数出来的是两臂的差别，
    不是噪声 —— 那会把一台低噪仪器算成高噪。
    """
    m = re.search(r"[-_](onnarrow|on|off)(?:$|[-_])", label.lower())
    return "on窄" if m and m.group(1) == "onnarrow" else (m.group(1) if m else "?")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="本体增强的表/连接键审计（不调模型）")
    ap.add_argument("--set", required=True, help="评估集 id")
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--runs", default="", help="逗号分隔的批次 id；为空 = 该集合全部已完成批次")
    ap.add_argument("--detail", action="store_true", help="逐题打印漏表 / 没用上连接键的题")
    ap.add_argument("--only-multi", action="store_true", help="只看期望 SQL 跨表的题")
    args = ap.parse_args(argv)

    st = ev.get_set(args.set, args.tenant)
    if st is None:
        raise SystemExit(f"评估集不存在: {args.set}")
    ds = st.get("datasource_id") or ""
    cases = {c["id"]: c for c in ev.list_cases(args.set, args.tenant)}

    # 提示是**确定性**的（同一问题同一语义库 ⇒ 同一提示），每题只解析一次。
    resolver = SemanticResolver(tenant_id=args.tenant, role="admin", datasource_id=ds)
    hints = {}
    for cid, c in cases.items():
        ctx = resolver.resolve(c["question"]).context
        hints[cid] = (set(ctx.table_hints), len(ctx.join_paths))

    if args.runs.strip():
        run_ids = [r.strip() for r in args.runs.split(",") if r.strip()]
    else:
        run_ids = [r["id"] for r in ev.list_runs(args.set, args.tenant, limit=200)
                   if r.get("status") == ev.STATUS_DONE]

    rows_by_run: dict[str, list[dict]] = {}
    labels: dict[str, str] = {}
    for rid in run_ids:
        row = ev.get_run(rid, args.tenant) or {}
        labels[rid] = (row.get("label") or rid[:8])[:22]
        rows_by_run[rid] = _audit_run(rid, args.tenant, cases, hints)

    print(f"评估集 「{st['name']}」 · {len(cases)} 题 · {len(run_ids)} 批\n")
    head = (f"{'批次':<24}{'n':>4}{'严格':>8}{'值对':>8}{'表召回':>8}{'多表题':>8}{'漏表':>7}"
            f"{'多余表':>7}{'JOIN召回':>9}{'提示命中':>9}{'提示被用':>9}")
    print(head)
    print("-" * len(head))
    for rid in run_ids:
        rows = rows_by_run[rid]
        multi = [r for r in rows if r["n_join"] or len(r["exp_tables"]) > 1]
        if args.only_multi:
            rows = multi
        print(f"{labels[rid]:<24}{len(rows):>4}{_pct(_rate(rows, 'strict')):>8}"
              f"{_pct(_rate(rows, 'relaxed')):>8}{_pct(_avg(rows, 't_rec')):>8}"
              f"{_pct(_avg(multi, 't_rec')):>8}"
              f"{(_avg(rows, 't_miss') or 0):>7.2f}{(_avg(rows, 't_extra') or 0):>7.2f}"
              f"{_pct(_avg([r for r in rows if r['n_join']], 'j_rec')):>9}"
              f"{_pct(_avg(rows, 'hint_hit')):>9}{_pct(_avg(rows, 'hint_used')):>9}")

    fails = sum(r["parse_fail"] for rid in run_ids for r in rows_by_run[rid])
    arms = defaultdict(list)
    for rid in run_ids:
        arms[_arm(labels[rid])].append(rid)

    print("\n按臂汇总（稳定性只在臂内算）：")
    for arm, rids in sorted(arms.items()):
        rows = [r for rid in rids for r in rows_by_run[rid]]
        multi = [r for r in rows if r["n_join"] or len(r["exp_tables"]) > 1]
        join_rows = [r for r in rows if r["n_join"]]
        per_case = defaultdict(dict)
        for rid in rids:
            for r in rows_by_run[rid]:
                per_case[r["case_id"]][rid] = r["t_miss"]
        # 只有 ≥2 轮才谈得上稳定性；单轮记为 —
        if len(rids) >= 2:
            unstable = sum(1 for d in per_case.values() if len(set(d.values())) > 1)
            stab = f"{unstable}/{len(per_case)}"
        else:
            stab = "—"
        print(f"  {arm:<4} {len(rids)} 批 · 严格 {_pct(_rate(rows, 'strict'))}"
              f" · 值对 {_pct(_rate(rows, 'relaxed'))} · 表召回 {_pct(_avg(rows, 't_rec'))}"
              f" · 多表题 {_pct(_avg(multi, 't_rec'))}"
              f" · 漏表 {_avg(rows, 't_miss') or 0:.2f}"
              f" · 多余表 {_avg(rows, 't_extra') or 0:.2f}"
              f" · JOIN 召回 {_pct(_avg(join_rows, 'j_rec'))}（n={len(join_rows) // max(1, len(rids))} 题）"
              f" · 提示被用 {_pct(_avg(rows, 'hint_used'))}"
              f" · 臂内逐题漏表不一致 {stab}")

    if fails:
        print(f"\n⚠️ 解析失败 {fails} 条（已从均值里剔除，未当作 0）")

    if args.detail:
        print("\n逐题（只列有问题或有跨表的）：")
        for rid in run_ids:
            for r in rows_by_run[rid]:
                if r["t_miss"] or r["t_extra"] or r["n_join"]:
                    print(f"  [{labels[rid]}] #{r['seq'] + 1} {r['question'][:38]}")
                    print(f"      期望表 {r['exp_tables']} → 实际 {r['got_tables']}"
                          f" · 漏 {r['t_miss']} 多 {r['t_extra']}"
                          f" · JOIN {_pct(r['j_rec'])}（提示连接 {r['hint_join_paths']} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
