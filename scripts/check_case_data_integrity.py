#!/usr/bin/env python3
"""只读体检：case_info ↔ case_report ↔ case_victim / case_suspect 是否自洽。

背景：曾只覆盖 `case_report` 而没有同步 `case_info.case_type`，导致
「类型说跑分、正文说冒充熟人」这类错位；相似度只认 case_type，会把
不相干的案件硬并。恢复报告表后，先用这个脚本确认四张表重新对齐。

用法（仓库根目录）：

    .venv/bin/python scripts/check_case_data_integrity.py
    .venv/bin/python scripts/check_case_data_integrity.py --tenant default \
        --datasource-id ds_4708fa373345

🔴 只执行 SELECT，不写库、不调模型。
退出码：有 FAIL 项 ⇒ 1；只有 WARN/INFO ⇒ 0。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--datasource-id", default="ds_4708fa373345")
    ap.add_argument("--gap-days", type=int, default=30,
                    help="报案时间与案发时间允许的最大天数差（默认 30）")
    ap.add_argument("--min-report-chars", type=int, default=100,
                    help="正文低于该长度视为偏短（默认 100）")
    args = ap.parse_args()

    from sqlalchemy import create_engine, text

    from octoever.models.base import init_meta_db
    from octoever.utils.datasource_store import compose_db_url, get_datasource_store

    init_meta_db()
    ds = get_datasource_store().get(args.tenant, args.datasource_id)
    if not ds:
        raise SystemExit(f"数据源不存在：{args.tenant}/{args.datasource_id}")
    engine = create_engine(compose_db_url(ds))

    rows: list[tuple[str, str, str]] = []  # (level, check, detail)

    def scalar(conn, sql: str, **params):
        return conn.execute(text(sql), params).scalar()

    def add(level: str, check: str, detail: str) -> None:
        rows.append((level, check, detail))

    with engine.connect() as conn:
        # ---- 基本规模 ----
        n_case = int(scalar(conn, "SELECT COUNT(*) FROM case_info WHERE delete_mark=0") or 0)
        n_report = int(scalar(conn, "SELECT COUNT(*) FROM case_report WHERE delete_mark=0") or 0)
        n_victim = int(scalar(conn, "SELECT COUNT(*) FROM case_victim WHERE delete_mark=0") or 0)
        n_suspect = int(scalar(conn, "SELECT COUNT(*) FROM case_suspect WHERE delete_mark=0") or 0)
        add("INFO", "规模",
            f"case_info={n_case} · case_report={n_report} · "
            f"case_victim={n_victim} · case_suspect={n_suspect}")

        # ---- 报告正文长度：判断是不是恢复成了旧的短模板 ----
        stats = conn.execute(text("""
            SELECT COUNT(*), AVG(CHAR_LENGTH(report_content)),
                   MIN(CHAR_LENGTH(report_content)),
                   MAX(CHAR_LENGTH(report_content)),
                   SUM(CASE WHEN CHAR_LENGTH(report_content) < :minc THEN 1 ELSE 0 END)
            FROM case_report WHERE delete_mark=0
        """), {"minc": args.min_report_chars}).all()[0]
        total, avg, min_len, max_len, short = stats
        if total:
            avg_f = float(avg or 0)
            detail = (f"avg={avg_f:.1f} · min={int(min_len or 0)} · "
                      f"max={int(max_len or 0)} · 低于 {args.min_report_chars} 字={int(short or 0)}")
            if avg_f < 50:
                add("FAIL", "正文长度", "平均不足 50 字，像是恢复成了旧的短模板；" + detail)
            elif int(short or 0):
                add("WARN", "正文长度", detail)
            else:
                add("PASS", "正文长度", detail)
        else:
            add("FAIL", "正文长度", "case_report 没有有效行")

        # ---- 正文多样性：同类型模板是否又回归成一篇通稿 ----
        div = conn.execute(text("""
            SELECT COUNT(*), COUNT(DISTINCT report_content),
                   COUNT(DISTINCT LEFT(report_content, 30))
            FROM case_report WHERE delete_mark=0
        """)).all()[0]
        d_total, d_exact, d_prefix = (int(x or 0) for x in div)
        if d_total:
            dupes = d_total - d_exact
            ratio = d_prefix / d_total
            detail = (f"{d_total} 条 · 完全相同 {dupes} 条 · "
                      f"前 30 字唯一 {d_prefix}/{d_total}（{ratio:.1%}）")
            if d_total >= 20 and ratio < 0.30:
                add("WARN", "正文多样性", "开头 30 字重复度过高；" + detail)
            else:
                add("PASS", "正文多样性", detail)

        # ---- 关联完整性 ----
        orphan_reports = int(scalar(conn, """
            SELECT COUNT(*) FROM case_report r
            LEFT JOIN case_info c ON c.case_id = r.case_id AND c.delete_mark = 0
            WHERE r.delete_mark = 0 AND c.case_id IS NULL
        """) or 0)
        add("FAIL" if orphan_reports else "PASS", "孤儿报告",
            f"{orphan_reports} 条 case_report.case_id 在 case_info 里不存在")

        missing_reports = int(scalar(conn, """
            SELECT COUNT(*) FROM case_info c
            LEFT JOIN case_report r ON r.case_id = c.case_id AND r.delete_mark = 0
            WHERE c.delete_mark = 0 AND r.report_id IS NULL
        """) or 0)
        add("WARN" if missing_reports else "PASS", "无报告案件",
            f"{missing_reports} 起案件没有任何有效报告（文本会回退 victim_desc / case_summary）")

        dup_reports = int(scalar(conn, """
            SELECT COUNT(*) FROM (
              SELECT case_id FROM case_report WHERE delete_mark = 0
              GROUP BY case_id HAVING COUNT(*) > 1
            ) t
        """) or 0)
        add("WARN" if dup_reports else "PASS", "一案多报告",
            f"{dup_reports} 起案件有多条报告；取文本时只拿 report_id 最小的一条")

        victim_mismatch = int(scalar(conn, """
            SELECT COUNT(*) FROM case_report r
            JOIN case_victim v ON v.victim_id = r.victim_id
            WHERE r.delete_mark = 0 AND v.delete_mark = 0
              AND v.case_id <> r.case_id
        """) or 0)
        add("FAIL" if victim_mismatch else "PASS", "受害人错挂",
            f"{victim_mismatch} 条报告的 victim_id 属于另一个案件")

        # ---- 时间 / 类型 ----
        time_gap = int(scalar(conn, """
            SELECT COUNT(*) FROM case_report r
            JOIN case_info c ON c.case_id = r.case_id
            WHERE r.delete_mark = 0 AND c.delete_mark = 0
              AND r.report_time IS NOT NULL AND c.happen_time IS NOT NULL
              AND ABS(TIMESTAMPDIFF(DAY, r.report_time, c.happen_time)) > :gap
        """, gap=args.gap_days) or 0)
        add("WARN" if time_gap else "PASS", "时间错位",
            f"{time_gap} 条报告的报案时间与案发时间相差超过 {args.gap_days} 天")

        unknown_types = int(scalar(conn, """
            SELECT COUNT(DISTINCT c.case_type) FROM case_info c
            LEFT JOIN case_type_dict d ON d.type_code = c.case_type
            WHERE c.delete_mark = 0 AND d.type_code IS NULL
        """) or 0)
        add("FAIL" if unknown_types else "PASS", "类型码字典",
            f"{unknown_types} 个 case_type 在 case_type_dict 里没有登记")

        name_mismatch = int(scalar(conn, """
            SELECT COUNT(*) FROM case_info c
            JOIN case_type_dict d ON d.type_code = c.case_type
            WHERE c.delete_mark = 0
              AND c.case_name NOT LIKE CONCAT('%', d.type_name, '%')
        """) or 0)
        add("WARN" if name_mismatch else "PASS", "案名/类型",
            f"{name_mismatch} 起案件的 case_name 不包含字典里的类型名")

        # ---- 人数与子表 ----
        victim_count_mismatch = int(scalar(conn, """
            SELECT COUNT(*) FROM (
              SELECT c.case_id, c.victim_count, COUNT(v.victim_id) AS actual
              FROM case_info c
              LEFT JOIN case_victim v ON v.case_id = c.case_id AND v.delete_mark = 0
              WHERE c.delete_mark = 0
              GROUP BY c.case_id, c.victim_count
            ) t
            WHERE t.victim_count IS NOT NULL AND t.victim_count <> t.actual
        """) or 0)
        add("WARN" if victim_count_mismatch else "PASS", "受害人数",
            f"{victim_count_mismatch} 起案件的 victim_count 与实际受害人行数不一致")

        suspect_count_mismatch = int(scalar(conn, """
            SELECT COUNT(*) FROM (
              SELECT c.case_id, c.suspect_count, COUNT(s.suspect_id) AS actual
              FROM case_info c
              LEFT JOIN case_suspect s ON s.case_id = c.case_id AND s.delete_mark = 0
              WHERE c.delete_mark = 0
              GROUP BY c.case_id, c.suspect_count
            ) t
            WHERE t.suspect_count IS NOT NULL AND t.suspect_count <> t.actual
        """) or 0)
        add("WARN" if suspect_count_mismatch else "PASS", "嫌疑人数",
            f"{suspect_count_mismatch} 起案件的 suspect_count 与实际嫌疑行数不一致")

        # ---- 类型分布 + 抽样 ----
        dist = conn.execute(text("""
            SELECT c.case_type, COALESCE(d.type_name, '（字典未登记）') AS name,
                   COUNT(*) AS n
            FROM case_info c
            LEFT JOIN case_type_dict d ON d.type_code = c.case_type
            WHERE c.delete_mark = 0
            GROUP BY c.case_type, d.type_name
            ORDER BY c.case_type
        """)).all()
        add("INFO", "类型分布",
            " · ".join(f"{int(t)}({name})={int(n)}" for t, name, n in dist) or "无")

    # ---- 输出 ----
    width = max(len(c) for _, c, _ in rows) if rows else 4
    for level, check, detail in rows:
        print(f"[{level:<4}] {check:<{width}}  {detail}")
    fails = sum(1 for level, _, _ in rows if level == "FAIL")
    warns = sum(1 for level, _, _ in rows if level == "WARN")
    print(f"\n合计：FAIL {fails} · WARN {warns} · "
          f"{'数据基本对齐' if not fails else '先处理 FAIL 项再重跑相似度'}")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
