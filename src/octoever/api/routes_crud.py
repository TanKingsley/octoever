"""
路由 —— 数据管理
"""
from __future__ import annotations

import asyncio, json, logging, re, time, uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, Response
import openpyxl

from ..config import settings
from ..cache import CacheResult, SemanticCache
from ..db.connector import DatabaseConnector
from ..db.executor import SQLExecutor
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotExample, FewShotStore
from ..prompt.store import PromptTemplateStore
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..auth import create_token, UserStore
from .deps import (
    get_tenant, fix_llm_json, insight_to_text,
    get_connector, get_executor, get_validator, get_engine,
    get_schema_retriever, get_fewshot_store, get_fewshot_retriever,
    get_cache, get_history_store, get_annotation_store,
    get_conversation_store, get_prompt_store, get_stats_aggregator,
    shutdown_resources, reset_schema_index, ensure_schema_indexed,
    quote_identifier, audit_action,
)
from .schemas import (
    AnnotationCreate, AnnotationListOut, AnnotationOut, AnnotationUpdate,
    AuthLoginRequest, ChangePasswordRequest,
    ConversationDetailOut, ConversationOut, ConversationTurnOut, ConversationUpdateRequest,
    DashboardOut, ExportRequest, FormatSQLRequest,
    HealthResponse, HistoryEntryOut, HistoryListOut, HistoryStatsOut,
    InsightTemplateCreate, InsightTemplateUpdate,
    NLQueryRequest, ExecuteSQLRequest, PaginationParams,
    ProfileUpdateRequest, TOTPVerifyRequest, TOTPDisableRequest,
    PromptTemplateCreate, PromptTemplateOut, PromptTemplateUpdate, PromptVariablesOut,
    SemanticTermCreate, SemanticTermUpdate,
    SemanticMetricCreate, SemanticMetricUpdate,
    SemanticRelationCreate, SemanticRelationUpdate,
    SQLResult, SchemaInfo,
    TrainBatchRequest, TrainExampleRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/cache/stats")
async def cache_stats():
    """获取语义缓存统计信息。"""
    cache = get_cache()
    if cache is None:
        return {"enabled": False}
    return {"enabled": True, **cache.stats()}


@router.delete("/cache")
async def clear_cache(request: Request):
    """清空语义缓存。"""
    cache = get_cache()
    if cache is None:
        return {"status": "disabled", "cleared": 0}
    count = cache.clear()
    logger.info(f"语义缓存已清空，删除 {count} 条")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"清空语义缓存: {count} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "cleared": count}


@router.get("/history/hot")
async def hot_queries(limit: int = 10):
    """查询热榜：高频问题 Top N。"""
    store = get_history_store()
    store._ensure_loaded()
    from collections import Counter
    counter = Counter()
    for e in store._entries:
        q = e.question.strip()
        if len(q) > 3:
            counter[q] += 1
    top = counter.most_common(limit)
    return [{"question": q, "count": c, "sql": "", "id": ""} for q, c in top if c >= 2]


@router.get("/history", response_model=HistoryListOut)
async def list_history(
    limit: int = 50,
    offset: int = 0,
    search: str = "",
    favorite_only: bool = False,
):
    """列出查询历史记录（支持搜索和收藏过滤）。"""
    store = get_history_store()
    entries = store.list_all(limit=limit, offset=offset, search=search, favorite_only=favorite_only)
    total = store.count(favorite_only=favorite_only)
    fav_count = store.count(favorite_only=True)
    return HistoryListOut(
        entries=[HistoryEntryOut(**e.to_dict()) for e in entries],
        total=total,
        favorite_count=fav_count,
    )


@router.get("/history/stats", response_model=HistoryStatsOut)
async def history_stats():
    """获取查询历史统计信息。"""
    store = get_history_store()
    return HistoryStatsOut(
        total=store.count(),
        favorite_count=store.count(favorite_only=True),
    )


@router.delete("/history/{entry_id}")
async def delete_history(entry_id: str):
    """删除单条历史记录。"""
    store = get_history_store()
    if store.delete(entry_id):
        return {"status": "deleted", "id": entry_id}
    raise HTTPException(status_code=404, detail="History entry not found")


@router.delete("/history")
async def clear_history():
    """清空所有历史记录。"""
    store = get_history_store()
    count = store.clear()
    logger.info(f"查询历史已清空，删除 {count} 条")
    return {"status": "ok", "cleared": count}


@router.post("/history/{entry_id}/favorite")
async def toggle_favorite(entry_id: str, request: Request):
    """切换收藏状态。"""
    store = get_history_store()
    new_state = store.toggle_favorite(entry_id)
    if new_state is None:
        raise HTTPException(status_code=404, detail="History entry not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "收藏管理",
          f"切换收藏: entry_id={entry_id}, state={new_state}",
          request.client.host if request.client else "")
    return {"status": "ok", "id": entry_id, "favorite": new_state}


@router.get("/prompts/variables", response_model=PromptVariablesOut)
async def prompt_variables():
    """获取 Prompt 模板可用变量说明。"""
    return PromptVariablesOut(variables=PromptTemplateStore.get_variables())


@router.get("/prompts", response_model=list[PromptTemplateOut])
async def list_prompts():
    """列出所有 Prompt 模板。"""
    store = get_prompt_store()
    return [PromptTemplateOut(**t.to_dict()) for t in store.list_all()]


@router.post("/prompts", response_model=PromptTemplateOut)
async def create_prompt(req: PromptTemplateCreate, request: Request):
    """创建 Prompt 模板。"""
    store = get_prompt_store()
    tpl = store.create(
        name=req.name,
        system_prompt=req.system_prompt,
        user_prompt=req.user_prompt,
        description=req.description,
        is_default=req.is_default,
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"创建 Prompt 模板: {tpl.name}",
          request.client.host if request.client else "")
    return PromptTemplateOut(**tpl.to_dict())


@router.get("/prompts/{tpl_id}", response_model=PromptTemplateOut)
async def get_prompt(tpl_id: str):
    """获取 Prompt 模板详情。"""
    store = get_prompt_store()
    tpl = store.get(tpl_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    return PromptTemplateOut(**tpl.to_dict())


@router.put("/prompts/{tpl_id}", response_model=PromptTemplateOut)
async def update_prompt(tpl_id: str, req: PromptTemplateUpdate, request: Request):
    """更新 Prompt 模板。"""
    store = get_prompt_store()
    kwargs = {k: v for k, v in req.model_dump().items() if v is not None}
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    tpl = store.update(tpl_id, **kwargs)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"更新 Prompt 模板: {tpl.name}",
          request.client.host if request.client else "")
    return PromptTemplateOut(**tpl.to_dict())


@router.delete("/prompts/{tpl_id}")
async def delete_prompt(tpl_id: str, request: Request):
    """删除 Prompt 模板（内置默认不可删除）。"""
    if tpl_id == "builtin_default":
        raise HTTPException(status_code=400, detail="Cannot delete builtin default template")
    store = get_prompt_store()
    if store.delete(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"删除 Prompt 模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": tpl_id}
    raise HTTPException(status_code=404, detail="Prompt template not found")


@router.post("/prompts/{tpl_id}/default")
async def set_default_prompt(tpl_id: str, request: Request):
    """设为默认 Prompt 模板。"""
    store = get_prompt_store()
    if store.set_default(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"设置默认 Prompt 模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok", "id": tpl_id, "is_default": True}
    raise HTTPException(status_code=404, detail="Prompt template not found")


@router.get("/insight-templates")
async def list_insight_templates():
    """列出所有洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    return [t.to_dict() for t in store.list_all()]

@router.post("/insight-templates")
async def create_insight_template(req: InsightTemplateCreate, request: Request):
    """创建洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    tpl = store.create(
        name=req.name, description=req.description,
        insight_system_prompt=req.insight_system_prompt,
        followup_system_prompt=req.followup_system_prompt,
        json_format=req.json_format,
        json_template=req.json_template,
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"创建洞察模板: {tpl.name}",
          request.client.host if request.client else "")
    return tpl.to_dict()

@router.put("/insight-templates/{tpl_id}")
async def update_insight_template(tpl_id: str, req: InsightTemplateUpdate, request: Request):
    """更新洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    tpl = store.update(tpl_id, **req.model_dump(exclude_none=True))
    if tpl:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"更新洞察模板: {tpl.name}",
              request.client.host if request.client else "")
        return tpl.to_dict()
    raise HTTPException(status_code=404, detail="模板不存在或不可编辑")

@router.delete("/insight-templates/{tpl_id}")
async def delete_insight_template(tpl_id: str, request: Request):
    """删除洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    if store.delete(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"删除洞察模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="模板不存在或不可删除")

@router.post("/insight-templates/{tpl_id}/default")
async def set_default_insight_template(tpl_id: str, request: Request):
    """设为默认洞察模板。"""
    from ..interpreter.template_store import get_insight_template_store
    store = get_insight_template_store()
    if store.set_default(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"设置默认洞察模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok", "id": tpl_id, "is_default": True}
    raise HTTPException(status_code=404, detail="模板不存在")


@router.post("/insight-feedback")
async def submit_insight_feedback(req: dict, request: Request):
    """提交洞察质量反馈（👍/👎）。"""
    from ..utils.insight_feedback import get_insight_feedback_store
    store = get_insight_feedback_store()
    fb = store.add(
        question=req.get("question", ""),
        sql=req.get("sql", ""),
        insight_text=req.get("insight", ""),
        rating=req.get("rating", "up"),
        comment=req.get("comment", ""),
    )
    from ..utils.audit_log import audit
    q_text = req.get("question", "")[:50]
    audit(request.scope.get("username", ""), "洞察反馈", f"洞察反馈: rating={fb.rating}, question={q_text}...",
          request.client.host if request.client else "")
    return {"status": "ok", "id": fb.id}

@router.get("/insight-feedback/stats")
async def insight_feedback_stats():
    """获取洞察反馈统计。"""
    from ..utils.insight_feedback import get_insight_feedback_store
    return get_insight_feedback_store().stats()

@router.get("/insight-feedback/list")
async def insight_feedback_list():
    """列出所有洞察反馈（用于复盘优化）。"""
    from ..utils.insight_feedback import get_insight_feedback_store
    store = get_insight_feedback_store()
    store._ensure_loaded()
    return [f.to_dict() for f in store._items]


@router.post("/export-report")
async def export_report(req: dict, request: Request):
    """生成 HTML 数据报告（浏览器打印为 PDF）。"""
    from datetime import datetime as _dt
    import html as _html  # XSS 防护
    question = _html.escape(req.get("question", ""))
    sql = _html.escape(req.get("sql", ""))
    insight = _html.escape(req.get("insight", ""))
    from ..utils.audit_log import audit
    _rows = req.get("rows", [])
    audit(request.scope.get("username", ""), "报告导出", f"导出报告: {question or '数据报告'}, rows={len(_rows)}",
          request.client.host if request.client else "")
    columns = [_html.escape(str(c)) for c in req.get("columns", [])]
    rows = req.get("rows", [])
    chart_img = req.get("chart_img", "")
    # 仅允许 data:image 开头的 base64 图片
    if chart_img and not chart_img.startswith("data:image/"):
        chart_img = ""
    title = question or "数据报告"

    # 构建 HTML 报告（所有用户数据已 html.escape）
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


@router.post("/favorites/groups")
async def create_favorite_group(req: dict, request: Request):
    """创建分组（持久化）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    name = req.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="分组名不能为空")
    if store.add_group(name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"创建收藏分组: {name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": name}
    raise HTTPException(status_code=409, detail="分组已存在")

@router.put("/favorites/groups/{name}")
async def rename_favorite_group(name: str, req: dict, request: Request):
    """重命名分组。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    new_name = req.get("name", "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="新名称不能为空")
    if store.rename_group(name, new_name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"重命名收藏分组: {name} \u2192 {new_name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": new_name}
    raise HTTPException(status_code=404, detail="分组不存在或不可重命名")

@router.delete("/favorites/groups/{name}")
async def delete_favorite_group(name: str, request: Request):
    """删除分组（收藏移回默认）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    if store.delete_group(name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"删除收藏分组: {name}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分组不存在或不可删除")

@router.get("/favorites")
async def list_favorites(group: str = "", limit: int = 100, offset: int = 0):
    """列出收藏夹（支持按分组过滤和分页）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    items = [f.to_dict() for f in store.list_all(group=group if group != "__all__" else "")]
    return {"items": items[offset:offset + limit], "total": len(items),
            "groups": store.list_groups()}

@router.post("/favorites")
async def create_favorite(req: dict, request: Request):
    """添加收藏。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    fav = store.add(
        name=req.get("name", req.get("question", "")[:50]),
        question=req.get("question", ""),
        sql=req.get("sql", ""),
        group=req.get("group", "默认"),
        insight=req.get("insight", ""),
        followup_questions=req.get("followup_questions", []),
        analysis_type=req.get("analysis_type", ""),
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "收藏管理", f"添加收藏: {fav.name}",
          request.client.host if request.client else "")
    return fav.to_dict()

@router.put("/favorites/{fav_id}")
async def update_favorite(fav_id: str, req: dict, request: Request):
    """更新收藏（名称/分组）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    fav = store.update(fav_id, **req)
    if fav:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"更新收藏: {fav.name}",
              request.client.host if request.client else "")
        return fav.to_dict()
    raise HTTPException(status_code=404, detail="收藏不存在")

@router.delete("/favorites/{fav_id}")
async def delete_favorite(fav_id: str, request: Request):
    """删除收藏。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    if store.delete(fav_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"删除收藏: id={fav_id}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="收藏不存在")

@router.delete("/favorites/by-question")
async def delete_favorite_by_question(req: dict, request: Request):
    """按问题文本删除收藏（取消收藏用）。"""
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store()
    question = req.get("question", "")
    if store.delete_by_question(question):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理",
              f"取消收藏: {question[:50]}...",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="收藏不存在")


@router.post("/shares")
async def create_share(req: dict, request: Request):
    from ..utils.share_store import get_share_store
    s = get_share_store().create(
        question=req.get("question", ""), sql=req.get("sql", ""),
        insight=req.get("insight", ""), columns=req.get("columns", []),
        rows=req.get("rows", []), chart_img=req.get("chart_img", ""),
        expire_days=req.get("expire_days", 7))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "分享管理", f"创建分享: id={s.id}, expire={req.get('expire_days', 7)}天",
          request.client.host if request.client else "")
    return {"id": s.id, "url": f"/share/{s.id}"}

@router.get("/shares/list")
async def list_shares():
    from ..utils.share_store import get_share_store
    store = get_share_store()
    store._ensure_loaded()
    return [{"id": k, "question": v.question, "created_at": v.created_at, "expires_at": v.expires_at} for k, v in store._items.items()]

@router.get("/shares/{sid}")
async def get_share(sid: str):
    from ..utils.share_store import get_share_store
    s = get_share_store().get(sid)
    if s: return s.to_dict()
    raise HTTPException(status_code=404, detail="分享不存在或已过期")

@router.delete("/shares/{sid}")
async def delete_share_admin(sid: str, request: Request):
    from ..utils.share_store import get_share_store
    if get_share_store().delete(sid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "分享管理", f"删除分享: id={sid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分享不存在")


@router.get("/email-schedule")
async def get_email_schedule():
    from ..utils.email_scheduler import get_email_scheduler
    return get_email_scheduler().get_config()

@router.put("/email-schedule")
async def set_email_schedule(req: dict, request: Request):
    from ..utils.email_scheduler import get_email_scheduler
    from ..utils.audit_log import audit
    u = request.scope.get("username", "") if request else ""
    audit(u or "匿名", "邮件配置", "更新邮件推送配置", request.client.host if request.client else "")
    return get_email_scheduler().set_config(**req)

@router.post("/email-schedule/test")
async def test_email():
    from ..utils.email_scheduler import get_email_scheduler
    return {"result": get_email_scheduler().send_test()}


@router.get("/audit-log")
async def get_audit_log(action: str = "", limit: int = 100, offset: int = 0):
    from ..utils.audit_log import get_audit_log
    return [e.to_dict() for e in get_audit_log().list(limit=limit, action=action)[offset:offset + limit]]


@router.get("/audit-log/actions")
async def get_audit_actions():
    """返回已有的操作类型列表（含颜色和计数），供前端筛选按钮使用。"""
    from ..utils.audit_log import get_action_types
    return get_action_types()


@router.get("/boards")
async def list_boards(limit: int = 50, offset: int = 0):
    from ..utils.board_store import get_board_store
    boards = get_board_store().list_boards()
    return [b.to_dict() for b in boards[offset:offset + limit]]

@router.post("/boards")
async def create_board(req: dict, request: Request):
    from ..utils.board_store import get_board_store
    b = get_board_store().create_board(req.get("name", "新看板"))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "看板管理", f"创建看板: {b.name} (id={b.id})",
          request.client.host if request.client else "")
    return b.to_dict()

@router.delete("/boards/{bid}")
async def delete_board(bid: str, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().delete_board(bid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"删除看板: id={bid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")

@router.post("/boards/{bid}/cards")
async def add_board_card(bid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    card = get_board_store().add_card(bid,
        question=req.get("question", ""), sql=req.get("sql", ""),
        chart_type=req.get("chart_type", "bar"),
        x_col=req.get("x_col", 0), y_col=req.get("y_col", 1))
    if card:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理",
              f"添加卡片: bid={bid}, cid={card.id}, question={req.get('question', '')[:50]}",
              request.client.host if request.client else "")
        return card.to_dict()
    raise HTTPException(status_code=404, detail="看板不存在")

@router.put("/boards/{bid}")
async def update_board(bid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().update_board(bid, **req):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"更新看板: id={bid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")

@router.put("/boards/{bid}/cards/{cid}")
async def update_board_card(bid: str, cid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().update_card(bid, cid, **req):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"更新卡片: bid={bid}, cid={cid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="卡片不存在")

@router.delete("/boards/{bid}/cards/{cid}")
async def delete_board_card(bid: str, cid: str, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().delete_card(bid, cid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理", f"删除卡片: bid={bid}, cid={cid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="卡片不存在")

@router.put("/boards/{bid}/reorder")
async def reorder_cards(bid: str, req: dict, request: Request):
    from ..utils.board_store import get_board_store
    if get_board_store().reorder_cards(bid, req.get("card_ids", [])):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "看板管理",
              f"卡片排序: bid={bid}, count={len(req.get('card_ids', []))}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations():
    """列出所有对话会话（按更新时间倒序）。"""
    store = get_conversation_store()
    convs = store.list_all()
    return [
        ConversationOut(
            id=c.id, title=c.title, created_at=c.created_at,
            updated_at=c.updated_at, turn_count=store.count_turns(c.id),
        )
        for c in convs
    ]


@router.post("/conversations", response_model=ConversationOut)
async def create_conversation():
    """创建新对话。"""
    store = get_conversation_store()
    conv = store.create()
    return ConversationOut(
        id=conv.id, title=conv.title, created_at=conv.created_at,
        updated_at=conv.updated_at, turn_count=0,
    )


@router.get("/conversations/{conv_id}", response_model=ConversationDetailOut)
async def get_conversation(conv_id: str):
    """获取对话详情（含所有轮次）。"""
    store = get_conversation_store()
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    turns = store.get_all_turns(conv_id)
    return ConversationDetailOut(
        id=conv.id, title=conv.title, created_at=conv.created_at,
        updated_at=conv.updated_at,
        turns=[ConversationTurnOut(**t.to_dict()) for t in turns],
    )


@router.delete("/conversations/{conv_id}")
async def delete_conversation(conv_id: str):
    """删除对话及其所有轮次。"""
    store = get_conversation_store()
    if store.delete(conv_id):
        return {"status": "deleted", "id": conv_id}
    raise HTTPException(status_code=404, detail="Conversation not found")


@router.delete("/conversations")
async def clear_all_conversations():
    """批量删除所有对话。"""
    store = get_conversation_store()
    convs = store.list_all()
    count = 0
    for c in convs:
        if store.delete(c.id):
            count += 1
    logger.info(f"已删除 {count} 个对话")
    return {"status": "ok", "deleted": count}


@router.put("/conversations/{conv_id}")
async def update_conversation_title(conv_id: str, req: ConversationUpdateRequest):
    """更新对话标题。"""
    store = get_conversation_store()
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    store.update_title(conv_id, req.title)
    return {"status": "ok", "id": conv_id, "title": req.title}


@router.get("/annotations", response_model=AnnotationListOut)
async def list_annotations(
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    search: str = "",
    min_rating: int = 0,
):
    """列出标注记录（支持按状态、评分过滤）。"""
    store = get_annotation_store()
    entries = store.list_all(limit=limit, offset=offset, status=status, search=search, min_rating=min_rating)
    return AnnotationListOut(
        entries=[AnnotationOut(**e.to_dict()) for e in entries],
        total=store.count(status=status),
        stats=store.stats(),
    )


@router.post("/annotations", response_model=AnnotationOut)
async def create_annotation(req: AnnotationCreate, request: Request):
    """创建标注记录（从查询结果提交待审核）。"""
    store = get_annotation_store()
    entry = store.add(question=req.question, original_sql=req.original_sql, tags=req.tags)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "标注管理",
          f"创建标注: {entry.id}, question={req.question[:50]}...",
          request.client.host if request.client else "")
    return AnnotationOut(**entry.to_dict())


@router.put("/annotations/{entry_id}", response_model=AnnotationOut)
async def update_annotation(entry_id: str, req: AnnotationUpdate, request: Request):
    """更新标注（修正 SQL、评分、审核状态）。"""
    store = get_annotation_store()
    kwargs = {k: v for k, v in req.model_dump().items() if v is not None}
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    entry = store.update(entry_id, **kwargs)
    if entry is None:
        raise HTTPException(status_code=404, detail="Annotation not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "标注管理",
          f"更新标注: {entry_id}, status={entry.status}",
          request.client.host if request.client else "")
    return AnnotationOut(**entry.to_dict())


@router.delete("/annotations/{entry_id}")
async def delete_annotation(entry_id: str, request: Request):
    """删除标注记录。"""
    store = get_annotation_store()
    if store.delete(entry_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "标注管理", f"删除标注: id={entry_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": entry_id}
    raise HTTPException(status_code=404, detail="Annotation not found")


@router.get("/annotations/export")
async def export_annotations(status: str | None = None):
    """导出标注数据为 fine-tuning 格式 (JSONL compatible)。

    默认只导出 approved + corrected 状态的记录。
    """
    store = get_annotation_store()
    status_list = [s.strip() for s in status.split(",")] if status else None
    data = store.export_training_data(status_filter=status_list)
    return {"count": len(data), "data": data}


@router.get("/stats/dashboard", response_model=DashboardOut)
async def dashboard():
    """完整监控仪表盘数据。"""
    agg = get_stats_aggregator()
    return DashboardOut(**agg.dashboard())


@router.get("/stats/overview")
async def stats_overview():
    """核心指标总览。"""
    agg = get_stats_aggregator()
    return agg.overview()


@router.get("/stats/daily")
async def stats_daily(days: int = 30):
    """每日查询趋势。"""
    agg = get_stats_aggregator()
    return agg.daily_trend(days=min(days, settings.stats_max_trend_days))


@router.get("/stats/tables")
async def stats_top_tables(limit: int = 10):
    """最常查询的表。"""
    agg = get_stats_aggregator()
    return agg.top_tables(limit=min(limit, settings.stats_top_tables_limit))


@router.get("/examples")
async def list_examples(tag: str | None = None):
    """列出所有 few-shot 示例。"""
    store = get_fewshot_store()
    if tag:
        return [e.to_dict() for e in store.search_by_tag(tag)]
    return [e.to_dict() for e in store.list_all()]


@router.post("/examples")
async def add_example(req: TrainExampleRequest, request: Request):
    """添加单条 few-shot 示例。"""
    store = get_fewshot_store()
    retriever = get_fewshot_retriever()
    example = FewShotExample(
        question=req.question,
        sql=req.sql,
        description=req.description,
        tags=[req.tag] if req.tag else [],
    )
    store.add(example)
    store.save()
    await retriever.add_example(example)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理", f"添加示例: {example.id}, question={req.question[:50]}...",
          request.client.host if request.client else "")
    return {"status": "ok", "id": example.id}


@router.post("/examples/batch")
async def add_examples_batch(req: TrainBatchRequest, request: Request):
    """批量添加 few-shot 示例。"""
    store = get_fewshot_store()
    retriever = get_fewshot_retriever()
    examples = [
        FewShotExample(
            question=ex.question,
            sql=ex.sql,
            tags=[req.tag] if req.tag else [],
        )
        for ex in req.examples
    ]
    store.add_batch(examples)
    store.save()
    await retriever.build_index(examples)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理", f"批量添加示例: {len(examples)} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "count": len(examples)}


@router.delete("/examples/{example_id}")
async def delete_example(example_id: str, request: Request):
    """删除一条 few-shot 示例。"""
    store = get_fewshot_store()
    if store.remove(example_id):
        store.save()
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "示例管理", f"删除示例: id={example_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": example_id}
    raise HTTPException(status_code=404, detail="Example not found")
