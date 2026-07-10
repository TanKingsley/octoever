"""DML 审批 API —— 提交/列表/通过/拒绝 + SSE 通知推送。"""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..db.executor import SQLExecutor
from ..utils.approval_store import get_approval_store, subscribe, unsubscribe
from .deps import get_executor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/dml", tags=["approval"])


# ── SSE 通知流 ──

@router.get("/notifications/stream")
async def notification_stream(request: Request):
    """admin 订阅审批通知（SSE）。"""
    queue = subscribe()
    async def event_gen():
        try:
            yield ":ok\n\n"
            while True:
                evt = await queue.get()
                if evt.get("type") == "ping":
                    continue
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            unsubscribe(queue)
    return StreamingResponse(event_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "Connection": "keep-alive"})


# ── 审批接口 ──

@router.post("/submit")
async def submit_dml(request: Request):
    """提交 DML 操作审批。Body: {question, sql}"""
    body = await request.json()
    question = body.get("question", "").strip()
    sql = body.get("sql", "").strip()
    username = request.scope.get("username", "")

    if not sql:
        raise HTTPException(status_code=400, detail="SQL 不能为空")
    if not SQLExecutor.is_dml(sql):
        raise HTTPException(status_code=400, detail="仅支持提交 INSERT/UPDATE/DELETE 操作")

    entry = get_approval_store().submit(question, sql, username)
    from ..utils.audit_log import audit
    audit(username, "审批提交", f"DML 审批: {sql[:60]}", request.client.host if request.client else "")
    return {"status": "submitted", "id": entry.id}


@router.get("/pending")
async def list_pending(request: Request):
    """admin 查看待审批列表。"""
    entries = get_approval_store().list_pending()
    return [{
        "id": e.id, "question": e.question, "sql": e.sql,
        "submitter": e.submitter, "created_at": e.created_at,
    } for e in entries]


@router.get("/history")
async def list_history(request: Request):
    """查看审批历史（admin 看全部，普通用户看自己）。"""
    role = request.scope.get("role", "")
    username = request.scope.get("username", "")
    entries = get_approval_store().history(username="" if role == "admin" else username)
    return [{
        "id": e.id, "question": e.question, "sql": e.sql,
        "submitter": e.submitter, "status": e.status,
        "reviewer": e.reviewer, "created_at": e.created_at, "reviewed_at": e.reviewed_at,
        "error": e.error,
    } for e in entries]


@router.post("/{entry_id}/approve")
async def approve_dml(entry_id: str, request: Request):
    """admin 通过审批并执行 DML。"""
    role = request.scope.get("role", "")
    if role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可审批")

    entry = get_approval_store().get(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="审批记录不存在")
    if entry.status != "pending":
        raise HTTPException(status_code=400, detail=f"审批状态为 {entry.status}，不可操作")

    # 执行 DML（admin 审批通过，允许增删改）
    username = request.scope.get("username", "")
    executor = get_executor()
    valid, err = executor.validate(entry.sql, allow_dml=True)
    if not valid:
        return {"status": "validation_failed", "error": err}
    result = executor.execute(entry.sql)

    if result.success:
        get_approval_store().approve(entry_id, username)
        from ..utils.audit_log import audit
        audit(username, "审批通过", f"DML 执行成功: {entry.sql[:60]}", request.client.host if request.client else "")
        return {"status": "approved", "row_count": result.row_count}
    else:
        # 执行失败，记录错误但不改变审批状态（admin 可以重试）
        from ..utils.audit_log import audit
        audit(username, "审批执行失败", f"DML 失败: {result.error[:80]}", request.client.host if request.client else "")
        return {"status": "execution_failed", "error": result.error}


@router.post("/{entry_id}/reject")
async def reject_dml(entry_id: str, request: Request):
    """admin 拒绝审批。"""
    role = request.scope.get("role", "")
    if role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可审批")

    entry = get_approval_store().get(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="审批记录不存在")

    username = request.scope.get("username", "")
    get_approval_store().reject(entry_id, username)
    from ..utils.audit_log import audit
    audit(username, "审批拒绝", f"DML 已拒绝: {entry.sql[:60]}", request.client.host if request.client else "")
    return {"status": "rejected"}
