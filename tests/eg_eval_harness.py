"""研判图谱评估装置（E0）：用例 → 运行 → 图性质断言 → 指标汇总。

## 它是什么，不是什么

🔴 **它不碰真实模型、不碰真实库**：`RunnerContext.llm` / `executor` 可注入，
   这里用 `tests/test_entity_graph_runner.py` 的 `FakeLLM` / `FakeExecutor` 跑**进程内**，
   零 LLM 成本、确定性、可进 CI。真库 + 真模型那条路是 `--mode live`（后续批次）。

**期望写「图的性质」**：节点 id 集合、边数、终止原因、拒绝码、溯源覆盖率 ——
⛔ 不写 SQL 文本（与设计稿「可核实、不求可复现」一致）。

## 为什么单独一个模块

断言、指标、报告只在**一个地方**定义；pytest 包装（逐题一测）与 CLI（一次出报告）
共用它，否则两边的判据迟早漂移 —— 而这类漂移**不报错**，只会让"评价体系"自己失真。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable
from unittest.mock import patch

from tests.test_entity_graph_runner import FakeExecutor

__all__ = [
    "Case",
    "CaseResult",
    "EvalExecutor",
    "check",
    "provenance_coverage",
    "report_markdown",
    "run_all",
    "summarize",
]


# ---------------------------------------------------------------- 执行器替身


class EvalExecutor(FakeExecutor):
    """执行器替身：`validate` **借真实 `SQLExecutor.validate`**。

    🔴 只在替身里放结果，**只读判定用真的** —— 否则「写 UPDATE 必被拒」测的是替身
    而不是闸门。`execute` 仍然不连库。
    """

    def __init__(self, results=(), dialect: str = "mysql"):
        super().__init__(results)
        self._dialect = dialect

    def validate(self, sql: str, allow_dml: bool = False):
        from octoever.db.executor import SQLExecutor

        # `validate` 只读 `self._dialect`（allow_dml=False 时），所以借给替身是安全的。
        return SQLExecutor.validate(self, sql, allow_dml=allow_dml)


# ---------------------------------------------------------------- 用例


@dataclass
class Case:
    id: str
    title: str
    #: 返回 `(ctx, events)`。⛔ 不要在 build 里做断言 —— 断言全在 `check`。
    build: Callable[[], tuple[Any, list[dict]]]
    #: 期望（见 `_check_expect` 的键）。键集合是**白名单**：写错键直接报错，
    #: 免得"以为断言了、其实没断"。
    expect: dict[str, Any] = field(default_factory=dict)


@dataclass
class CaseResult:
    id: str
    title: str
    ok: bool
    failures: list[str]
    metrics: dict[str, Any]


#: `expect` 允许的键。新增一种期望必须同时改 `_check_expect` 与这里。
_EXPECT_KEYS = frozenset({
    "termination", "denied_codes", "denied_absent", "steps_used",
    "min_steps", "max_steps", "node_ids", "node_count", "edge_count",
    "custom_edge_count", "exec_calls", "min_exec_calls", "max_exec_calls",
    "provenance_min", "step_states", "step_truncated", "graph_truncated",
    "node_provenance_min", "failure_primary", "cause_absent",
})


# ---------------------------------------------------------------- 指标


def provenance_coverage(graph: dict) -> float:
    """每个节点/边都能回到来源步与行 ⇒ 覆盖率。空图按 1.0（没有可溯源的东西）。

    🔴 这是产品承诺（可核实），不是"越高越好"的优化指标 —— 机制题里它应当是 100%。
    """
    items = list(graph.get("nodes") or []) + list(graph.get("edges") or []) \
        + list(graph.get("custom_edges") or [])
    if not items:
        return 1.0
    return sum(1 for it in items if it.get("provenance")) / len(items)


def _metrics(done: dict, ctx: Any) -> dict[str, Any]:
    graph = done.get("graph") or {}
    counts = graph.get("counts") or {}
    steps = done.get("steps") or []
    truncated = graph.get("truncated") or {}
    return {
        "termination": (done.get("termination") or {}).get("reason"),
        "steps_used": (done.get("stats") or {}).get("steps_used", 0),
        "nodes": counts.get("nodes", 0),
        "edges": counts.get("edges", 0),
        "custom_edges": counts.get("custom_edges", 0),
        "denied_codes": sorted({s.get("code") for s in steps if s.get("code")}),
        "provenance": round(provenance_coverage(graph) * 100, 1),
        "elapsed_ms": (done.get("stats") or {}).get("elapsed_ms", 0),
        "exec_calls": len(getattr(getattr(ctx, "executor", None), "calls", []) or []),
        "graph_truncated": bool(truncated.get("why")),
        "step_truncated": any(bool(s.get("truncated")) for s in steps),
        "node_provenance_max": max(
            (len(n.get("provenance") or []) for n in graph.get("nodes") or []),
            default=0),
        "prompt_version": done.get("prompt_version") or "",
        # 🔴 归因三态：`cause == ""` 且 `cause_total == 0` = 这轮**不需要**归因
        #    （成功 / 查无 / 截断），⛔ 不是「归不了因」；`unknown` 才是有失败但归不了。
        "cause": (done.get("failure_buckets") or {}).get("primary") or "",
        "cause_total": (done.get("failure_buckets") or {}).get("total", 0),
        "cause_counts": dict((done.get("failure_buckets") or {}).get("counts") or {}),
    }


# ---------------------------------------------------------------- 跑 + 断言


def _apply_rls(**kw):
    """与 `tests/test_entity_graph_runner.py` 的 fixture 同一份替身。"""

    class _R:
        blocked = None
        applied = False
        sql = kw["sql"]
        code = ""
        bypassed = False
        rule_ids: list = []
        rule_details: list = []

    return _R()


def _run_case(case: Case) -> tuple[Any, dict, list[dict], list[dict]]:
    """在 RLS / 列 ACL 的两个替身下跑完一题，返回 `(ctx, done, events, dones)`。"""
    with patch("octoever.utils.rls_policy.apply_rls", _apply_rls), \
            patch("octoever.utils.column_acl.hidden_columns_any_table",
                  lambda *a, **kw: set()):
        ctx, events = case.build()
    dones = [e for e in events if e.get("event") == "done"]
    return ctx, (dones[-1]["data"] if dones else {}), events, dones


def _check_expect(case: Case, done: dict, metrics: dict, graph: dict,
                  dones: list[dict]) -> list[str]:
    bad: list[str] = []
    unknown = set(case.expect) - _EXPECT_KEYS
    if unknown:
        return [f"用例写了未实现的期望键：{'、'.join(sorted(unknown))}"]

    # 🔴 一次流恰好一个 done —— 这是所有断言的前提，先查它。
    if len(dones) != 1:
        return [f"`done` 应当恰好一个，实际 {len(dones)}"]

    exp = case.expect
    steps = done.get("steps") or []

    def want(key, actual, msg):
        if key in exp and actual != exp[key]:
            bad.append(f"{msg}：期望 {exp[key]!r}，实际 {actual!r}")

    if "termination" in exp:
        want("termination", metrics["termination"], "终止原因")
    if "denied_codes" in exp:
        missing = [c for c in exp["denied_codes"] if c not in metrics["denied_codes"]]
        if missing:
            bad.append(f"缺少拒绝码 {'、'.join(missing)}；实际 {metrics['denied_codes']}")
    if "denied_absent" in exp:
        hit = [c for c in exp["denied_absent"] if c in metrics["denied_codes"]]
        if hit:
            bad.append(f"不应出现的拒绝码 {'、'.join(hit)}")
    if "steps_used" in exp and metrics["steps_used"] != exp["steps_used"]:
        bad.append(f"步数：期望 {exp['steps_used']}，实际 {metrics['steps_used']}")
    if "min_steps" in exp and metrics["steps_used"] < exp["min_steps"]:
        bad.append(f"步数应 ≥ {exp['min_steps']}，实际 {metrics['steps_used']}")
    if "max_steps" in exp and metrics["steps_used"] > exp["max_steps"]:
        bad.append(f"步数应 ≤ {exp['max_steps']}，实际 {metrics['steps_used']}")
    if "node_ids" in exp:
        actual = {n.get("id") for n in graph.get("nodes") or []}
        if actual != set(exp["node_ids"]):
            bad.append(f"节点集合：期望 {sorted(exp['node_ids'])}，实际 {sorted(actual)}")
    for key, mkey in (("node_count", "nodes"), ("edge_count", "edges"),
                      ("custom_edge_count", "custom_edges")):
        if key in exp and metrics[mkey] != exp[key]:
            bad.append(f"{mkey}：期望 {exp[key]}，实际 {metrics[mkey]}")
    if "exec_calls" in exp and metrics["exec_calls"] != exp["exec_calls"]:
        bad.append(f"执行次数：期望 {exp['exec_calls']}，实际 {metrics['exec_calls']}")
    if "min_exec_calls" in exp and metrics["exec_calls"] < exp["min_exec_calls"]:
        bad.append(f"执行次数应 ≥ {exp['min_exec_calls']}，实际 {metrics['exec_calls']}")
    if "max_exec_calls" in exp and metrics["exec_calls"] > exp["max_exec_calls"]:
        bad.append(f"执行次数应 ≤ {exp['max_exec_calls']}，实际 {metrics['exec_calls']}")
    if "provenance_min" in exp and metrics["provenance"] < exp["provenance_min"]:
        bad.append(f"溯源覆盖率应 ≥ {exp['provenance_min']}%，实际 {metrics['provenance']}%")
    if "node_provenance_min" in exp and metrics["node_provenance_max"] < exp["node_provenance_min"]:
        bad.append(f"单节点最大溯源条数应 ≥ {exp['node_provenance_min']}，"
                   f"实际 {metrics['node_provenance_max']}")
    if "step_states" in exp:
        states = [s.get("state") for s in steps]
        for st in exp["step_states"]:
            if st not in states:
                bad.append(f"步骤状态里没有 {st}；实际 {states}")
    if "step_truncated" in exp and metrics["step_truncated"] != exp["step_truncated"]:
        bad.append(f"步骤截断：期望 {exp['step_truncated']}，实际 {metrics['step_truncated']}")
    if "graph_truncated" in exp and metrics["graph_truncated"] != exp["graph_truncated"]:
        bad.append(f"图截断：期望 {exp['graph_truncated']}，实际 {metrics['graph_truncated']}")
    # 🔴 归因只判**条数最多那一档**（`attribution.summarize` 真值），⛔ 别在这里重算。
    if "failure_primary" in exp and metrics["cause"] != exp["failure_primary"]:
        bad.append(f"失败主因：期望 {exp['failure_primary']!r}，"
                   f"实际 {metrics['cause']!r}（{metrics['cause_counts']}）")
    if "cause_absent" in exp and metrics["cause_total"]:
        bad.append(f"这轮不该归因（成功/查无/截断），"
                   f"实际 {metrics['cause']!r}（{metrics['cause_total']} 条）")
    return bad


def check(case: Case) -> CaseResult:
    """跑一题并断言。任何异常都折成失败（装置自己不许把整批炸掉）。"""
    try:
        ctx, done, _events, dones = _run_case(case)
    except Exception as e:  # noqa: BLE001
        return CaseResult(case.id, case.title, False,
                          [f"运行异常：{type(e).__name__}: {e}"], {})
    graph = done.get("graph") or {}
    metrics = _metrics(done, ctx)
    failures = _check_expect(case, done, metrics, graph, dones)
    return CaseResult(case.id, case.title, not failures, failures, metrics)


def run_all(cases: list[Case]) -> list[CaseResult]:
    return [check(c) for c in cases]


# ---------------------------------------------------------------- 汇总与报告


def summarize(results: list[CaseResult]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for r in results if r.ok)
    metrics = [r.metrics for r in results if r.metrics]
    denials: dict[str, int] = {}
    terms: dict[str, int] = {}
    causes: dict[str, int] = {}
    runs_with_failure = 0
    for m in metrics:
        for c in m.get("denied_codes") or []:
            denials[c] = denials.get(c, 0) + 1
        t = m.get("termination") or "-"
        terms[t] = terms.get(t, 0) + 1
        # 🔴 三态：没有失败的 run（成功/查无/截断）**不进任何桶** ——
        #    ⛔ 别为了"分布好看"造一个「正常」档，那会让失败率凭空变小。
        if m.get("cause_total"):
            runs_with_failure += 1
            c = m.get("cause") or "unknown"
            causes[c] = causes.get(c, 0) + 1
    prov = [m["provenance"] for m in metrics] or [100.0]
    steps = [m["steps_used"] for m in metrics] or [0]
    return {
        "cases": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total * 100, 1) if total else 0.0,
        "avg_steps": round(sum(steps) / len(steps), 1),
        "provenance_min": min(prov),
        "denied_distribution": dict(sorted(denials.items())),
        "termination_distribution": dict(sorted(terms.items())),
        "cause_distribution": dict(sorted(causes.items())),
        "runs_with_failure": runs_with_failure,
        "runs_without_failure": len(metrics) - runs_with_failure,
    }


def determinism_diff(a: list[CaseResult], b: list[CaseResult]) -> list[str]:
    """同一批题跑第二遍：**除 `elapsed_ms` 外**逐题指标必须完全一致。

    🔴 有差异 = 不可解释的漂移（随机源 / 并行顺序 / 外部状态），这样的批次
    ⛔ 不能当基线发出去；要么修装置，要么把差异写进报告。
    """
    bmap = {r.id: r for r in b}
    diffs: list[str] = []
    for ra in a:
        rb = bmap.get(ra.id)
        if rb is None:
            diffs.append(f"`{ra.id}`：第二次跑缺这题")
            continue
        ka = {k: v for k, v in ra.metrics.items() if k != "elapsed_ms"}
        kb = {k: v for k, v in rb.metrics.items() if k != "elapsed_ms"}
        if ka != kb:
            delta = {k: [ka.get(k), kb.get(k)]
                     for k in sorted(set(ka) | set(kb)) if ka.get(k) != kb.get(k)}
            diffs.append(f"`{ra.id}`：{delta}")
    return diffs


def report_markdown(results: list[CaseResult], summary: dict[str, Any],
                    *, stamp: str = "",
                    determinism_diffs: list[str] | None = None) -> str:
    lines = [
        "# 研判图谱 · 机制题报告",
        "",
        f"- 生成时间：{stamp or '-'}",
        f"- 通过：**{summary['passed']}/{summary['cases']}**"
        f"（{summary['pass_rate']}%）",
        f"- 平均步数：{summary['avg_steps']} · 溯源覆盖率最低：{summary['provenance_min']}%",
        "",
        "> 口径：全部在进程内用假模型/假执行器跑，**零 LLM 成本、确定性**。",
        "> 期望是**图的性质**（节点集合/边数/终止原因/拒绝码/溯源），⛔ 不是 SQL 文本。",
        "> 归因：每轮**单主因**（条数最多那档，并列按固定顺序）；`—` = 这轮没有失败，"
        "⛔ 不是 `unknown`。",
        "",
        "## 逐题",
        "",
        "| 用例 | 标题 | 结果 | 终止 | 步数 | 节点 | 边 | 溯源 | 拒绝码 | 失败主因 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        m = r.metrics or {}
        lines.append(
            f"| `{r.id}` | {r.title} | {'✅' if r.ok else '❌'} | "
            f"{m.get('termination', '-')} | {m.get('steps_used', '-')} | "
            f"{m.get('nodes', '-')} | {m.get('edges', '-')} | "
            f"{m.get('provenance', '-')}% | "
            f"{'、'.join(m.get('denied_codes') or []) or '—'} | "
            f"{m.get('cause') or '—'} |")
    lines += ["", "## 汇总", ""]
    lines.append(f"- 拒绝码分布：{summary['denied_distribution'] or '{}'}")
    lines.append(f"- 终止原因分布：{summary['termination_distribution'] or '{}'}")
    lines.append(
        f"- 失败归因（只统计**有失败**的 run）：{summary['cause_distribution'] or '{}'}")
    lines.append(
        f"- 有失败 run：{summary['runs_with_failure']} · "
        f"不归因 run（成功/查无/截断）：{summary['runs_without_failure']}")
    lines.append(
        "  - 五档：`schema_mapping` 表/列映射错 · `exec_error` SQL 执行失败 · "
        "`produce_shape` produces 形状错 · `budget` 预算耗尽 · `drift` 模型偏航；"
        "`unknown` = 有失败但归不了因（政策拦截/降级/执行器未配置）。")
    if determinism_diffs is not None:
        lines += ["", "## 可复现性", ""]
        if determinism_diffs:
            lines.append("🔴 两次跑不一致（除耗时外）：")
            lines += [f"- {d}" for d in determinism_diffs]
        else:
            lines.append("两次跑逐题一致（除 `elapsed_ms` 外）。")
    bad = [r for r in results if not r.ok]
    lines += ["", "## 失败明细", ""]
    if not bad:
        lines.append("无。")
    else:
        for r in bad:
            lines.append(f"### `{r.id}` {r.title}")
            lines.append("")
            for f in r.failures:
                lines.append(f"- {f}")
            lines.append("")
    return "\n".join(lines) + "\n"
