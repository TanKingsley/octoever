"""批量刷新语义层的「描述 + SQL 口径」（AI 生成，逐条校验）。

用法（在仓库根目录）：

    .venv/bin/python scripts/refresh_semantic_ai.py --dry-run --limit 3
    .venv/bin/python scripts/refresh_semantic_ai.py --write

行为：
- 术语：生成 `definition` + `sql_fragment`（片段按当前数据源 schema **严格**校验）；
- 指标：生成 `definition` + 口径（表型 `default_table`/`expr`，SQL 型 `sql_text`），
  **保持原有口径类型**，模型给的类型与现有不一致 ⇒ 跳过并记下来；
- 写路径复用 `semantic/revisions.py::submit_change`（管理员级别 ⇒ 直接落地，仍留 revision）；
- 写之前先把全部行备份到 `data/exports/semantic-backup-*.json`；
- 单条失败不影响其余条目，最后打印汇总。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

from octoever.db.tenant_connector import get_connector  # noqa: E402
from octoever.interpreter import _get_light_llm  # noqa: E402
from octoever.models.base import get_meta_session  # noqa: E402
from octoever.models.semantic import SemanticMetric, SemanticTerm  # noqa: E402
from octoever.semantic import revisions as R  # noqa: E402
from octoever.semantic.ai_draft import (  # noqa: E402
    DraftError, build_prompts, parse_draft_json, schema_context,
    select_relevant_tables, validate_draft,
)
from octoever.semantic.store import get_semantic_store  # noqa: E402
from octoever.utils.audit_log import set_tenant_context  # noqa: E402
from octoever.utils.cost_context import set_cost_user  # noqa: E402


def _text(content) -> str:
    if isinstance(content, list):
        return "".join(
            b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content or "")


async def _ask(llm, system: str, user: str) -> dict:
    last: Exception | None = None
    for attempt in range(2):
        try:
            resp = await llm.ainvoke([
                SystemMessage(content=system), HumanMessage(content=user)])
            return parse_draft_json(_text(resp.content))
        except Exception as e:  # noqa: BLE001 —— 模型抖动，重试一次再记失败
            last = e
            await asyncio.sleep(1.5 + attempt)
    raise RuntimeError(f"模型调用/解析失败：{last}")


def _backup(tenant: str) -> str:
    s = get_meta_session()
    try:
        terms = s.query(SemanticTerm).filter(SemanticTerm.tenant_id == tenant).all()
        metrics = s.query(SemanticMetric).filter(SemanticMetric.tenant_id == tenant).all()

        def row(o, keys):
            return {k: getattr(o, k, None) for k in keys}

        data = {
            "tenant": tenant,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "terms": [row(t, ("id", "name", "aliases", "definition", "sql_fragment",
                              "tags", "category", "parent_id", "pack_id", "pack_version"))
                      for t in terms],
            "metrics": [row(m, ("id", "name", "aliases", "definition", "expr",
                                "default_table", "default_filter", "time_column",
                                "format", "source_kind", "sql_text", "category",
                                "published", "pack_id", "pack_version"))
                        for m in metrics],
        }
    finally:
        s.close()
    os.makedirs("data/exports", exist_ok=True)
    path = os.path.join(
        "data/exports",
        f"semantic-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path


def _term_prompt(term, tables):
    question = " ".join(x for x in (term.name, term.definition or "") if x)
    picked, info = select_relevant_tables(
        question, tables, extra_text=term.sql_fragment or "")
    ctx, used, _ = schema_context(picked)
    system, user = build_prompts(
        kind="term", target="", name=term.name, context=ctx, n_tables=len(used),
        definition=term.definition or "", category=term.category or "",
        current=term.sql_fragment or "")
    return picked, system, user, info


def _metric_prompt(metric, tables):
    kind = "sql" if (metric.source_kind or "table") == "sql" else "table"
    current = ((metric.sql_text or "") if kind == "sql"
               else f"{metric.default_table or ''} {metric.expr or ''}".strip())
    question = " ".join(x for x in (metric.name, metric.definition or "") if x)
    picked, info = select_relevant_tables(question, tables, extra_text=current)
    ctx, used, _ = schema_context(picked)
    hint = f"本指标现有口径类型是 {kind}，必须继续用同类口径"
    if kind == "sql":
        hint += "；整条 SELECT，时间窗口用 {{start}} / {{end}} 占位符"
    system, user = build_prompts(
        kind="metric", target="", name=metric.name, context=ctx, n_tables=len(used),
        definition=metric.definition or "", category=metric.category or "",
        current=current, hint=hint)
    return picked, system, user, info, kind


async def main_async(args) -> int:
    tenant = args.tenant
    set_tenant_context(tenant)      # 成本/审计归属（否则账落到 default 且无主人）
    set_cost_user("ai-bulk")
    store = get_semantic_store(tenant)
    store.ensure_loaded()
    terms = sorted(store.terms, key=lambda x: x.name)
    metrics = sorted(store.metrics, key=lambda x: x.name)
    if args.kinds == "terms":
        metrics = []
    elif args.kinds == "metrics":
        terms = []
    if args.limit:
        terms, metrics = terms[:args.limit], metrics[:args.limit]

    connector = get_connector(tenant)
    tables = await asyncio.to_thread(connector.get_all_tables_info)
    if not tables:
        print("✗ 当前数据源没有表（检查默认数据源配置）", flush=True)
        return 2
    print(f"租户 {tenant}：术语 {len(terms)} · 指标 {len(metrics)} · 可见表 {len(tables)}"
          f" · review={'开' if R.review_enabled(tenant) else '关'}"
          f" · 模式={'写入' if args.write else '试跑'}", flush=True)

    backup = ""
    if args.write:
        backup = _backup(tenant)
        print(f"已备份：{backup}", flush=True)

    llm = _get_light_llm("semantic")
    stats = {"term_ok": 0, "term_skip": 0, "metric_ok": 0, "metric_skip": 0,
             "failed": 0}
    failures: list[tuple[str, str, str]] = []

    total = len(terms) + len(metrics)
    idx = 0

    async def write_item(kind: str, item, payload: dict) -> None:
        if not args.write:
            return
        R.submit_change(
            store, kind=kind, entity_id=item.id, action="update", payload=payload,
            actor="ai-bulk", actor_level=100, source="ai-bulk",
            note="AI 批量刷新描述与口径（逐条校验）")

    for term in terms:
        idx += 1
        label = f"[{idx}/{total}] 术语「{term.name}」"
        try:
            picked, system, user, info = _term_prompt(term, tables)
            draft, _warn = validate_draft(
                await _ask(llm, system, user), picked, kind="term")
            payload = {k: draft[k] for k in ("definition", "sql_fragment")
                       if str(draft.get(k) or "").strip()}
            if not payload:
                stats["term_skip"] += 1
                print(f"{label} → 跳过（模型没给出可用内容）", flush=True)
                continue
            same = all(str(getattr(term, k) or "") == str(v) for k, v in payload.items())
            await write_item("term", term, payload)
            stats["term_ok"] += 1
            note = "片段 " + payload.get("sql_fragment", "（空）")[:40]
            print(f"{label} → {'未变' if same else '已更新'}：{note}"
                  f"{'｜依据 ' + info['matched'] if info.get('matched') else ''}",
                  flush=True)
        except (DraftError, RuntimeError) as e:
            stats["failed"] += 1
            failures.append(("term", term.name, str(e)))
            print(f"{label} → ✗ {e}", flush=True)

    for metric in metrics:
        idx += 1
        label = f"[{idx}/{total}] 指标「{metric.name}」"
        try:
            picked, system, user, info, want = _metric_prompt(metric, tables)
            draft, _warn = validate_draft(
                await _ask(llm, system, user), picked, kind="metric")
            got = "sql" if draft.get("source_kind") == "sql" else "table"
            if got != want:
                stats["metric_skip"] += 1
                failures.append(("metric", metric.name,
                                 f"口径类型漂移：现有 {want}，模型给 {got}，已跳过"))
                print(f"{label} → 跳过（类型漂移 {want}→{got}）", flush=True)
                continue
            payload = {"definition": draft.get("definition") or "",
                       "source_kind": got}
            if got == "sql":
                payload["sql_text"] = draft.get("sql_text") or ""
            else:
                payload["default_table"] = draft.get("default_table") or ""
                payload["expr"] = draft.get("expr") or ""
            if not payload["definition"] and not (
                    payload.get("sql_text") or payload.get("expr")):
                stats["metric_skip"] += 1
                print(f"{label} → 跳过（模型没给出可用内容）", flush=True)
                continue
            same = all(str(getattr(metric, k) or "") == str(v) for k, v in payload.items())
            await write_item("metric", metric, payload)
            stats["metric_ok"] += 1
            note = payload.get("sql_text", payload.get("expr", ""))[:40]
            print(f"{label} → {'未变' if same else '已更新'}（{got}）：{note}",
                  flush=True)
        except (DraftError, RuntimeError) as e:
            stats["failed"] += 1
            failures.append(("metric", metric.name, str(e)))
            print(f"{label} → ✗ {e}", flush=True)

    print("\n===== 汇总 =====", flush=True)
    print(json.dumps(stats, ensure_ascii=False), flush=True)
    if backup:
        print(f"备份文件：{backup}", flush=True)
    if failures:
        print(f"未写入 {len(failures)} 条：", flush=True)
        for kind, name, why in failures:
            print(f"  - [{kind}] {name}：{why}", flush=True)
    return 0 if not failures else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="default")
    ap.add_argument("--kinds", choices=("all", "terms", "metrics"), default="all")
    ap.add_argument("--limit", type=int, default=0, help="每类最多处理几条（0=全部）")
    ap.add_argument("--write", action="store_true", help="真正写库（默认只试跑）")
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
