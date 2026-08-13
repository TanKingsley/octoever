"""洞察模板 + 反馈 + 报告导出。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from .deps import get_tenant
from ..utils.permissions import require_permission

from .schemas import InsightTemplateCreate, InsightTemplateUpdate

router = APIRouter()


# ══ Insight templates ══

@router.get("/insight-templates")
async def list_insight_templates(request: Request):
    from ..interpreter.template_store import get_insight_template_store
    return [t.to_dict() for t in get_insight_template_store(get_tenant(request)).list_all()]


@router.post("/insight-templates")
async def create_insight_template(req: InsightTemplateCreate, request: Request):
    require_permission(request, "template")
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store(get_tenant(request))
    tpl = store.create(
        name=req.name, description=req.description,
        insight_system_prompt=req.insight_system_prompt,
        followup_system_prompt=req.followup_system_prompt,
        json_format=req.json_format, json_template=req.json_template,
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"创建洞察模板: {tpl.name}",
          request.client.host if request.client else "")
    return tpl.to_dict()


@router.put("/insight-templates/{tpl_id}")
async def update_insight_template(tpl_id: str, req: InsightTemplateUpdate, request: Request):
    require_permission(request, "template")
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store(get_tenant(request))
    tpl = store.update(tpl_id, **req.model_dump(exclude_none=True))
    if tpl:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"更新洞察模板: {tpl.name}",
              request.client.host if request.client else "")
        return tpl.to_dict()
    raise HTTPException(status_code=404, detail="模板不存在或不可编辑")


@router.delete("/insight-templates/{tpl_id}")
async def delete_insight_template(tpl_id: str, request: Request):
    require_permission(request, "template")
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store(get_tenant(request))
    if store.delete(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"删除洞察模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="模板不存在或不可删除")


@router.post("/insight-templates/{tpl_id}/default")
async def set_default_insight_template(tpl_id: str, request: Request):
    require_permission(request, "template")
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store(get_tenant(request))
    if store.set_default(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"设置默认洞察模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok", "id": tpl_id, "is_default": True}
    raise HTTPException(status_code=404, detail="模板不存在")


# ══ Insight feedback ══

@router.post("/insight-feedback")
async def submit_insight_feedback(req: dict, request: Request):
    from ..utils.insight_feedback import get_insight_feedback_store
    store = get_insight_feedback_store(get_tenant(request))
    fb = store.add(
        question=req.get("question", ""), sql=req.get("sql", ""),
        insight_text=req.get("insight", ""), rating=req.get("rating", "up"),
        comment=req.get("comment", ""),
    )
    from ..utils.audit_log import audit
    q_text = req.get("question", "")[:50]
    audit(request.scope.get("username", ""), "洞察反馈", f"洞察反馈: rating={fb.rating}, question={q_text}...",
          request.client.host if request.client else "")
    return {"status": "ok", "id": fb.id}


@router.get("/insight-feedback/stats")
async def insight_feedback_stats(request: Request):
    from ..utils.insight_feedback import get_insight_feedback_store
    return get_insight_feedback_store(get_tenant(request)).stats()


@router.get("/insight-feedback/list")
async def insight_feedback_list(request: Request):
    from ..utils.insight_feedback import get_insight_feedback_store
    store = get_insight_feedback_store(get_tenant(request))
    return [f.to_dict() for f in store.list_all()]


# ══ Export report ══

@router.post("/export-report")
async def export_report(req: dict, request: Request):
    from datetime import datetime as _dt
    import html as _html
    question = _html.escape(req.get("question", ""))
    sql = _html.escape(req.get("sql", ""))
    insight = _html.escape(req.get("insight", ""))
    from ..utils.audit_log import audit
    rows_data = req.get("rows", [])
    audit(request.scope.get("username", ""), "报告导出", f"导出报告: {question or '数据报告'}, rows={len(rows_data)}",
          request.client.host if request.client else "")
    columns = [_html.escape(str(c)) for c in req.get("columns", [])]
    rows = req.get("rows", [])
    chart_img = req.get("chart_img", "")
    if chart_img and not chart_img.startswith("data:image/"):
        chart_img = ""
    title = question or "数据报告"

    row_html = ""
    if columns and rows:
        row_html = '<table><thead><tr>' + ''.join(f'<th>{c}</th>' for c in columns) + '</tr></thead><tbody>'
        for row in rows[:200]:
            row_html += '<tr>' + ''.join(f'<td>{_html.escape(str(v)) if v is not None else ""}</td>' for v in row) + '</tr>'
        row_html += '</tbody></table>'

    insight_html = f'<div class="insight">{insight}</div>' if insight else ''
    chart_html = f'<div style="text-align:center;margin:16px 0"><img src="{chart_img}" style="max-width:100%;border:1px solid #e2e8f0;border-radius:8px" alt="图表"></div>' if chart_img else ''

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>{title}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;max-width:900px;margin:30px auto;padding:0 20px;color:#1a202c;line-height:1.6}}
h1{{font-size:20px;border-bottom:2px solid #4f46e5;padding-bottom:8px}}
.meta{{color:#718096;font-size:11px;margin-bottom:16px}}
.insight{{background:#eef2ff;padding:12px 16px;border-radius:8px;margin:16px 0;font-size:13px;white-space:pre-wrap}}
.insight strong{{color:#4f46e5}}
.sql{{background:#1e293b;color:#e2e8f0;padding:10px 14px;border-radius:6px;font-family:monospace;font-size:11px;overflow-x:auto;margin:10px 0}}
table{{width:100%;border-collapse:collapse;margin:16px 0;font-size:11px}}
th{{background:#f5f7fa;padding:8px 10px;text-align:left;border-bottom:2px solid #e2e8f0}}
td{{padding:6px 10px;border-bottom:1px solid #e2e8f0}}
tr:hover td{{background:#f8fafc}}
.footer{{text-align:center;color:#a0aec0;font-size:10px;margin-top:30px;border-top:1px solid #e2e8f0;padding-top:10px}}
@media print{{body{{margin:0}}}}
</style></head><body>
<h1>{title}</h1>
<div class="meta">生成时间: {_dt.now().strftime("%Y-%m-%d %H:%M")} | 共 {len(rows)} 条记录</div>
{insight_html}
{chart_html}
<div class="sql">{sql}</div>
{row_html}
<div class="footer">NL2SQL 数据报告 · 由 AI 自动生成</div>
</body></html>"""

    return Response(content=html, media_type="text/html; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=report_{_dt.now().strftime('%Y%m%d_%H%M')}.html"})
