"""任务管理 —— CRUD + 控制 + 调度 + SSE 进度 + 日志 + 工具端点。"""

from __future__ import annotations

import asyncio
import json
import logging
import time as _time
from typing import AsyncGenerator

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from ..extraction.store import ExtractionTask, get_extraction_store, _now
from ..extraction.engine import get_extraction_engine
from .routes_extraction_utils import _require_role, _log

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"])


# ═══════════════════════════════════════════════════════════
# 任务 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/tasks")
async def list_tasks(
    request: Request,
    status: str = Query("", description="状态筛选"),
    type: str = Query("", description="类型筛选: once/hourly/daily/weekly/cron/chain"),
        exclude_type: str = Query("", description="排除类型: chain"),
    search: str = Query("", description="搜索任务名称"),
    source: str = Query("", description="数据源筛选: db_field/file_upload/server_dir"),
    config_id: str = Query("", description="按提取配置ID筛选"),
    days: int = Query(7, description="最近N天"),
    offset: int = Query(0), limit: int = Query(50),
):
    store = get_extraction_store()
    all_tasks = store.list_tasks(
        status=status, task_type=type, search=search, config_id=config_id,
        days=days, offset=0, limit=0,
    )
    if source:
        all_tasks = [t for t in all_tasks if t.source.get("type", "") == source]
    if type == "chain":
        all_tasks = [t for t in all_tasks if t.exec_settings.get("policy_id")]
    if exclude_type == "chain":
        all_tasks = [t for t in all_tasks if not t.exec_settings.get("policy_id")]
    total = len(all_tasks)
    tasks = all_tasks[offset:offset + limit] if limit > 0 else all_tasks
    from ..extraction.scheduler import get_extraction_scheduler
    sched = get_extraction_scheduler()
    return {"tasks": [{
        "id": t.id, "name": t.name, "config_id": t.config_id,
        "model_id": t.model_id, "source": t.source,
        "status": t.status, "total_count": t.total_count,
        "success_count": t.success_count, "failed_count": t.failed_count,
        "pending_count": t.pending_count, "progress_pct": t.progress_pct,
        "started_at": t.started_at, "finished_at": t.finished_at,
        "total_duration_ms": t.total_duration_ms,
        "avg_duration_ms": t.avg_duration_ms,
        "schedule_type": t.exec_settings.get("schedule_type", "once"),
        "schedule_next": t.exec_settings.get("schedule_next") or sched.calc_next_run(t),
        "error": t.error,
        "failure_items": t.failure_items[:10] if t.failure_items else [],
        "exec_settings": t.exec_settings,
        "saved_count": sum(1 for r in store.get_results(t.id, limit=99999) if r.get("saved_to_db")),
        "created_at": t.created_at, "created_by": t.created_by,
        "actual_concurrency": t.actual_concurrency,
    } for t in tasks], "total": total}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str):
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "id": t.id, "name": t.name, "config_id": t.config_id,
        "model_id": t.model_id, "source": t.source,
        "exec_settings": t.exec_settings,
        "status": t.status, "total_count": t.total_count,
        "success_count": t.success_count, "failed_count": t.failed_count,
        "pending_count": t.pending_count, "progress_pct": t.progress_pct,
        "started_at": t.started_at, "finished_at": t.finished_at,
        "total_duration_ms": t.total_duration_ms,
        "avg_duration_ms": t.avg_duration_ms, "model_avg_ms": t.model_avg_ms,
        "error": t.error,
        "cursor": t.cursor,
        "logs": t.logs,
        "failure_items": t.failure_items,
        "schedule_history": t.schedule_history,
        "created_at": t.created_at, "created_by": t.created_by,
        "actual_concurrency": t.actual_concurrency,
    }


@router.post("/tasks")
async def create_task(request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    task = ExtractionTask(
        name=body.get("name", ""),
        config_id=body.get("config_id", ""),
        model_id=body.get("model_id", ""),
        source=body.get("source", {}),
        exec_settings=body.get("exec_settings", {}),
        created_by=request.scope.get("username", ""),
    )
    if not task.name:
        raise HTTPException(status_code=400, detail="任务名称不能为空")

    t = get_extraction_store().create_task(task)

    # 快速估算数据源条目数（不加载全部数据）
    try:
        engine = get_extraction_engine()
        estimated = await engine._count_source(t)
        logger.info(f"任务创建: 预估条目数={estimated} source={t.source.get('type')}")
        if estimated > 0:
            t.total_count = estimated
            t.pending_count = estimated
            get_extraction_store().update_task(t.id, {"total_count": estimated, "pending_count": estimated})
    except Exception as e:
        logger.warning(f"预估条目数失败: {e}")

    # 定时任务不立即执行，待调度器触发
    schedule_type = task.exec_settings.get("schedule_type", "once")
    if schedule_type == "once" or not schedule_type:
        if task.exec_settings.get("call_mode", "async") == "sync":
            await engine.run_task(t.id)
        else:
            asyncio.create_task(engine.run_task(t.id))

    logger.info(f"创建任务: name={body.get('name','')} id={t.id}")
    _log(request, "创建任务", body.get("name", ""))
    return {"status": "ok", "id": t.id}


@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store().delete_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="任务不存在")
    _log(request, "删除任务", task_id)
    return {"status": "deleted"}


@router.put("/tasks/{task_id}")
async def update_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    result = get_extraction_store().update_task(task_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"status": "ok"}


# ═══════════════════════════════════════════════════════════
# 任务控制
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/pause")
async def pause_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine().pause_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法暂停（任务可能不在运行中）")
    logger.info(f"暂停任务: id={task_id}")
    _log(request, "暂停任务", task_id)
    return {"status": "paused"}


@router.post("/tasks/{task_id}/resume")
async def resume_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine().resume_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法继续（任务已完成或已取消则无法恢复）")
    logger.info(f"继续任务: id={task_id}")
    _log(request, "继续任务", task_id)
    return {"status": "resumed"}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine().cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法取消")
    logger.info(f"取消任务: id={task_id}")
    _log(request, "取消任务", task_id)
    return {"status": "cancelled"}


@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str, request: Request):
    """重试任务中的失败项。"""
    _require_role(request, "analyst")
    count = await get_extraction_engine().retry_failed(task_id)
    return {"status": "ok", "retried": count}


# ═══════════════════════════════════════════════════════════
# 定时调度管理
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/schedule/toggle")
async def toggle_schedule(task_id: str, request: Request):
    """启用/暂停定时调度。"""
    _require_role(request, "analyst")
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    exec_s = t.exec_settings or {}
    current = exec_s.get("schedule_enabled", True)
    exec_s["schedule_enabled"] = not current
    get_extraction_store().update_task(task_id, {"exec_settings": exec_s})
    return {"status": "ok", "schedule_enabled": not current}


@router.get("/tasks/{task_id}/schedule/next")
async def get_next_run(task_id: str):
    """获取定时任务的下次执行时间。"""
    from ..extraction.scheduler import get_extraction_scheduler
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    scheduler = get_extraction_scheduler()
    next_run = scheduler.calc_next_run(t)
    return {"task_id": task_id, "next_run": next_run}


# ═══════════════════════════════════════════════════════════
# 工具端点
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/_validate_dir")
async def validate_dir(request: Request):
    """校验服务器目录路径。"""
    body = await request.json()
    dir_path = body.get("dir_path", "").strip()
    pattern = body.get("file_pattern", "*")
    recursive = body.get("recursive", False)
    if not dir_path:
        return {"valid": False, "error": "路径为空"}
    from pathlib import Path
    p = Path(dir_path)
    if not p.exists():
        return {"valid": False, "error": "目录不存在"}
    if not p.is_dir():
        return {"valid": False, "error": "不是目录"}
    files = list(p.rglob(pattern)) if recursive else list(p.glob(pattern))
    files = [f for f in files if f.is_file()][:100]
    return {"valid": True, "file_count": len(files), "sample": [str(f.relative_to(p))[:80] for f in files[:10]]}


@router.get("/stats/overview")
async def extraction_stats(request: Request):
    """全局统计概览。"""
    store = get_extraction_store()
    tasks = store.list_tasks(limit=0)
    total = len(tasks)
    success = sum(1 for t in tasks if t.status == "completed")
    failed = sum(1 for t in tasks if t.status == "failed")
    running = sum(1 for t in tasks if t.status == "running")
    scheduled = sum(1 for t in tasks if t.exec_settings.get("schedule_type", "once") != "once")
    today = sum(1 for t in tasks if t.created_at >= _now()[:10])
    total_processed = sum(t.success_count + t.failed_count for t in tasks)
    today_processed = sum(t.success_count + t.failed_count for t in tasks if (t.started_at and t.started_at >= _now()[:10]) or t.created_at >= _now()[:10])
    return {
        "total": total, "success": success, "failed": failed,
        "running": running, "scheduled": scheduled, "today": today,
        "total_processed": total_processed,
        "today_processed": today_processed,
    }


@router.post("/tasks/_validate_cron")
async def validate_cron(request: Request):
    """验证 cron 表达式并返回下次执行时间。"""
    from ..extraction.scheduler import _next_cron
    body = await request.json()
    cron = body.get("cron", "").strip()
    if not cron:
        return {"valid": False, "error": "cron 表达式为空"}
    try:
        now_ts = _time.time()
        next_run = _next_cron(cron, now_ts)
        if not next_run:
            return {"valid": False, "error": "无法计算下次执行时间，请检查表达式"}
        return {"valid": True, "next_run": next_run}
    except Exception as e:
        return {"valid": False, "error": str(e)[:200]}


@router.get("/schedules")
async def list_scheduled_tasks():
    """列出所有定时任务及其状态。"""
    from ..extraction.scheduler import get_extraction_scheduler
    store = get_extraction_store()
    tasks = store.list_tasks(limit=9999)
    scheduler = get_extraction_scheduler()
    scheduled = []
    for t in tasks:
        exec_s = t.exec_settings or {}
        if exec_s.get("schedule_type", "once") != "once":
            scheduled.append({
                "id": t.id, "name": t.name,
                "schedule_type": exec_s.get("schedule_type"),
                "schedule_enabled": exec_s.get("schedule_enabled", True),
                "next_run": scheduler.calc_next_run(t),
                "status": t.status,
                "history": t.schedule_history[-10:] if t.schedule_history else [],
                "created_at": t.created_at,
            })
    return scheduled


# ═══════════════════════════════════════════════════════════
@router.get("/tasks/progress/chain")
async def chain_tasks_progress_stream(request: Request):
    """SSE 实时推送所有运行中链任务的进度。"""
    async def event_stream() -> AsyncGenerator[str, None]:
        store = get_extraction_store()
        while True:
            if await request.is_disconnected():
                break
            store._ensure_loaded()
            chain_tasks = [
                t for t in store._tasks.values()
                if t.exec_settings.get("policy_id")
            ]
            if not chain_tasks:
                await asyncio.sleep(5)
                continue
            payload = []
            for t in chain_tasks:
                payload.append({
                    "id": t.id,
                    "success": t.success_count,
                    "failed": t.failed_count,
                    "total": t.total_count,
                    "pct": t.progress_pct,
                    "pending": t.pending_count,
                    "avg_ms": t.avg_duration_ms,
                    "status": t.status,
                })
            done_ids = [t.id for t in chain_tasks if t.status != "running"]
            yield f"data: {json.dumps({'stage': 'progress', 'tasks': payload, 'done': done_ids})}\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# SSE 实时进度
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/progress")
async def task_progress_stream(task_id: str, request: Request):
    """SSE 实时推送任务执行进度。"""
    async def event_stream() -> AsyncGenerator[str, None]:
        queue: asyncio.Queue[dict] = asyncio.Queue()

        def _on_event(data: dict) -> None:
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                pass

        # 检查任务状态
        engine = get_extraction_engine()
        task = get_extraction_store().get_task(task_id)
        if not task:
            yield f"data: {json.dumps({'stage': 'error', 'data': '任务不存在'})}\n\n"
            return

        # 如果任务已完成 → 直接返回当前状态
        if task.status in ("completed", "partial", "failed", "cancelled"):
            yield f"data: {json.dumps({'stage': 'done', 'data': {'status': task.status, 'total': task.total_count, 'success': task.success_count, 'failed': task.failed_count}})}\n\n"
            return

        # 如果任务正在运行 → 只做轮询（引擎已在另一个协程中运行）
        if task.status == "running":
            while True:
                t = get_extraction_store().get_task(task_id)
                if not t or t.status in ("completed", "partial", "failed", "cancelled"):
                    yield f"data: {json.dumps({'stage': 'done', 'data': {'status': t.status if t else 'unknown', 'total': t.total_count if t else 0, 'success': t.success_count if t else 0, 'failed': t.failed_count if t else 0}})}\n\n"
                    return
                yield f"data: {json.dumps({'stage': 'progress', 'data': {'completed': t.success_count + t.failed_count, 'total': t.total_count, 'success': t.success_count, 'failed': t.failed_count, 'pct': t.progress_pct}})}\n\n"
                await asyncio.sleep(1)

        # 如果任务待执行 → 启动并推送进度
        if task.status in ("pending", "paused"):
            import asyncio as _aio
            _aio.create_task(engine.run_task(task_id, on_event=_on_event))

            while True:
                ev = await queue.get()
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                if ev.get("stage") in ("done", "error"):
                    break

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ═══════════════════════════════════════════════════════════
# 日志查询
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/logs")
async def get_task_logs(
    task_id: str,
    level: str = Query(""),
    search: str = Query(""),
    offset: int = Query(0), limit: int = Query(100),
):
    """查询任务执行日志（支持筛选和分页）。"""
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    logs = t.logs or []
    if level:
        logs = [entry for entry in logs if entry.get("level") == level]
    if search:
        q = search.lower()
        logs = [entry for entry in logs if q in entry.get("msg", "").lower()]
    total = len(logs)
    logs = logs[offset:offset + limit]
    return {"total": total, "logs": logs}
