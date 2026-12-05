"""串并研判报告：把一只候选簇落成报告库里的正式记录。

🔴 纯规则生成，⛔ 不调模型、⛔ 不改簇本身。报告只是把最近一次相似度快照
   与人工处置拼成公安业务口径的章节；串案结论仍以人工确认/法制审核为准。
"""

from __future__ import annotations

import logging
from datetime import datetime

logger = logging.getLogger(__name__)

REPORT_ID = "cluster_similarity"


def _pct(value) -> str:
    try:
        return f"{float(value) * 100:.0f}%"
    except (TypeError, ValueError):
        return "—"


def _decision_text(row: dict | None) -> str:
    if not row:
        return "尚未人工确认，当前仅为相似度线索。"
    decision = str(row.get("decision") or "")
    who = str(row.get("username") or "未知")
    when = str(row.get("created_at") or "")[:16].replace("T", " ")
    note = str(row.get("note") or "").strip()
    if decision == "confirmed":
        text = f"该簇已由 {who} 于 {when or '—'} 确认为串案线索。"
    elif decision == "excluded":
        text = f"该簇已由 {who} 于 {when or '—'} 排除重复。"
    else:
        text = f"该簇当前处置状态为「{decision or '未知'}」。"
    if note:
        text += f"处置备注：{note}"
    return text


def build_cluster_report(tenant_id: str, cluster_id: str,
                         username: str = "") -> dict:
    """生成一条串并报告运行记录，返回 `{run_id, title}`。"""
    from .entity_graph_cluster_store import for_clusters
    from .entity_graph_run_store import latest_similarity
    from ..report.store import record_run

    cid = str(cluster_id or "").strip()
    if not cid:
        raise ValueError("cluster_id 不能为空")
    latest = latest_similarity(tenant_id)
    payload = latest.get("payload") if latest.get("evaluated") is True else None
    cluster = None
    for item in (payload or {}).get("clusters") or []:
        if isinstance(item, dict) and str(item.get("id") or "") == cid:
            cluster = item
            break
    if cluster is None:
        raise ValueError("当前串并结果里没有这个簇（快照可能已更新）")

    decisions = {str(x.get("cluster_id") or ""): x
                 for x in for_clusters(tenant_id, [cid])}
    decision = decisions.get(cid)
    title = str(cluster.get("title") or cluster.get("label") or cid)
    members = [str(x) for x in (cluster.get("members") or [])]
    briefs = [x for x in (cluster.get("member_briefs") or [])
              if isinstance(x, dict)]
    types = [str(x) for x in (cluster.get("case_types") or [])]
    districts = [str(x) for x in (cluster.get("districts") or [])]
    methods = [str(x) for x in (cluster.get("methods") or [])]
    time_from = str(cluster.get("time_from") or "")
    time_to = str(cluster.get("time_to") or "")
    size = int(cluster.get("size") or len(members) or 0)
    review_required = bool(cluster.get("review_required"))
    type_purity = cluster.get("type_purity", True)

    evidence = [x for x in (cluster.get("evidence") or [])
                if isinstance(x, dict)]
    evidence_lines = []
    for e in evidence:
        label = str(e.get("label") or e.get("key") or "维度")
        weight = _pct(e.get("weight"))
        score = e.get("score")
        score_text = ("缺数据（未参与打分）" if score is None
                      else _pct(score))
        evidence_lines.append(
            f"{label}：权重 {weight}，得分 {score_text}。")
    if not evidence_lines:
        evidence_lines = ["本次快照没有可展示的维度证据，需回原文逐起核对。"]

    sections = [
        {
            "heading": "一、案件概况",
            "narrative": [
                f"本报告针对串并候选簇「{title}」（簇编号：{cid}）生成。",
                f"该簇包含 {size} 起警情，案件编号：{'、'.join(members) or '未记录'}。",
                ("涉及案件类型码：" + "、".join(types) if types
                 else "案件类型：未记录"),
                ("涉及辖区：" + "、".join(districts) if districts
                 else "辖区：未记录"),
                (f"时间跨度：{time_from or '—'} 至 {time_to or '—'}。"),
                ("共同手法词：" + "、".join(methods) if methods
                 else "共同手法词：未提取"),
                (f"簇内相似度：最低 {_pct(cluster.get('min_edge'))}，"
                 f"最高 {_pct(cluster.get('max_edge'))}，"
                 f"凝聚度 {_pct(cluster.get('cohesion'))}。"),
            ],
        },
        {
            "heading": "二、串并依据",
            "narrative": [
                "系统按下列维度计算案件两两相似度（权重 × 得分）；"
                "相似度只说明要素接近，不等同于同一作案人。",
                *evidence_lines,
            ],
        },
        {
            "heading": "三、涉案警情明细",
            "table": {
                "columns": ["案件编号", "时间", "地点", "手法", "概要", "簇内相似度"],
                "rows": [[
                    b.get("case_id") or "",
                    b.get("time") or "—",
                    b.get("place") or "—",
                    b.get("method") or "—",
                    b.get("summary") or "—",
                    _pct(b.get("score")),
                ] for b in briefs] or [["未记录成员明细", "", "", "", "", ""]],
            },
        },
        {
            "heading": "四、研判意见",
            "narrative": [
                _decision_text(decision),
                ("该簇触发内聚不足/长链提示，建议逐起核对原文后再决定是否串案。"
                 if review_required else
                 "该簇未触发内聚不足提示，但仍需结合原文与侦查措施核实。"),
                ("注意：同一簇出现多个案件类型，类型门或预分组可能漏项，"
                 "不得直接作为串案依据。" if type_purity is False else
                 "簇内案件类型一致。"),
            ],
        },
        {
            "heading": "五、说明事项",
            "narrative": [
                "1. 本报告由研判平台基于最近一次串并相似度快照自动生成，"
                "串案结论以人工确认和法制审核为准。",
                "2. 相似度是线索发现工具，不能单独作为并案决定；"
                "涉及并案的，按公安机关相关规定办理。",
                f"3. 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}；"
                f"生成人：{username or '系统'}。",
            ],
        },
    ]
    run_title = f"串并研判报告 · {title}"
    run_id = record_run(
        tenant_id=tenant_id,
        report_id=REPORT_ID,
        report_version="1.0",
        trigger="cluster",
        status="ok",
        title=run_title,
        username=username,
        sections=sections,
        gaps=[],
        warnings=[],
        spec_snapshot={"cluster_id": cid,
                       "params": (payload or {}).get("params") or {}},
    )
    if not run_id:
        raise RuntimeError("报告运行记录写入失败")
    return {"run_id": run_id, "title": run_title, "cluster_id": cid}
