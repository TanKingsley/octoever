"""取证摘要：`done.brief` 的**确定性** Markdown。

🔴 不调模型、不缓存重放（本设计只承诺**可核实**，不承诺可复现）。
🔴 只写**已经发生的事**：步数/行数/状态/SQL 原文/模型自报的结论；模型没给结论就如实写
「模型没有给出结论」，⛔ 不让程序替它编一句。
"""

from __future__ import annotations

from typing import Any

_STATE = {
    "queued": "排队",
    "running": "执行中",
    "ok": "成功",
    "empty": "没有数据",
    "failed": "执行失败",
    "denied": "被拒绝",
    "truncated": "已截断",
}
_REASON = {
    "complete": "模型自报完成",
    "depth": "跳数预算用尽",
    "steps": "步数预算用尽",
    "nodes": "结果图节点数达到上限",
    "time": "时间预算用尽",
    "model_error": "模型调用失败",
    "cancelled": "已取消",
}


def _txt(value: Any) -> str:
    """单行化：标签/用途里可能有换行，会把 Markdown 列表撑断。"""
    return " ".join(str(value if value is not None else "").split()) or "—"


def brief_markdown(*, question: str, seeds: list[dict], reason: str, message: str,
                   summary: str, stats: dict, steps: list[dict], graph: dict,
                   scope: dict | None = None,
                   negatives: list[dict] | None = None) -> str:
    """生成取证摘要（Markdown）。纯函数，便于单测。"""
    lines: list[str] = ["# 研判图谱 · 取证摘要", ""]
    lines.append(f"- 问题：{_txt(question)}")
    seed_txt = "、".join(
        f"{_txt(s.get('type'))}:{_txt(s.get('id'))}" for s in (seeds or [])
    ) or "（无起始实体）"
    lines.append(f"- 起始实体：{seed_txt}")
    lines.append(
        f"- 终止原因：{_REASON.get(reason, reason)}"
        + (f"（{_txt(message)}）" if message else ""))
    lines.append(
        f"- 结果规模：{int(stats.get('nodes') or 0)} 点 · "
        f"{int(stats.get('edges') or 0)} 标准边 · "
        f"{int(stats.get('custom_edges') or 0)} 自定义边 · "
        f"{int(stats.get('unresolved') or 0)} 条边未画出")
    lines.append(
        f"- 执行步数：{int(stats.get('steps_used') or 0)} · "
        f"耗时 {int(stats.get('elapsed_ms') or 0)} ms")
    if scope:
        lines.append(
            f"- 数据范围：可见表 {int(scope.get('tables') or 0)} 张"
            + ("（schema 已降级）" if scope.get("degraded") else ""))

    lines += ["", "## 模型结论", "",
              _txt(summary) if summary else "（模型没有给出结论）", ""]

    lines += ["## 执行过程", ""]
    if not steps:
        lines.append("（没有执行任何步骤）")
    for i, step in enumerate(steps, 1):
        state = _STATE.get(step.get("state"), _txt(step.get("state")))
        meta: list[str] = []
        if step.get("row_count") is not None:
            meta.append(f"{step.get('row_count')} 行")
        if step.get("elapsed_ms") is not None:
            meta.append(f"{step.get('elapsed_ms')} ms")
        head = f"{i}. [{state}] {_txt(step.get('purpose'))}"
        if meta:
            head += " — " + " / ".join(meta)
        lines.append(head)
        gate_msg = step.get("message")
        if step.get("state") in ("failed", "denied") and gate_msg:
            lines.append(f"   原因：{_txt(gate_msg)}")
        sql = step.get("sql")
        if sql:
            lines.append("")
            lines.append("   ```sql")
            for ln in str(sql).splitlines():
                lines.append("   " + ln)
            lines.append("   ```")
    lines.append("")

    # 🔴 负证据：带 intent 且 0 行的步 = 「查过了、没有」。
    #    ⛔ 和数据缺失混为一谈 —— 这里只写模型自己声明过的意图与结果。
    if negatives:
        lines += ["## 已查无（负证据）", ""]
        for n in negatives:
            lines.append(
                f"- 第 {int(n.get('step_id') or 0)} 步：{_txt(n.get('intent'))}"
                f" —— 0 行")
        lines.append("")

    nodes = list((graph or {}).get("nodes") or [])
    nodes.sort(key=lambda n: int(n.get("degree") or 0), reverse=True)
    if nodes:
        lines += ["## 关键实体（按关系数）", ""]
        for node in nodes[:10]:
            lines.append(
                f"- {_txt(node.get('label') or node.get('id'))}"
                f"（{_txt(node.get('type'))}，关系数 {int(node.get('degree') or 0)}）")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
