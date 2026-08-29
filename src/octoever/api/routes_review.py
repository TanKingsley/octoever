"""审核管理 API —— 规则 + 审核员 + 审核记录 + 操作日志。"""

from __future__ import annotations

import logging
import time as _time

from fastapi import APIRouter, HTTPException, Query, Request

from ..review.store import get_review_store, ReviewRule, ReviewAuditor
from ..api.routes_extraction_utils import get_tenant, _require_role

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/review", tags=["review"])


def _now() -> str:
    return _time.strftime("%Y-%m-%d %H:%M:%S")




# ═══════════════════════════════════════════════════════════
# 审核规则 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/rules")
async def list_rules(request: Request):
    _require_role(request, "analyst")
    return {"rules": [
        {"id": r.id, "name": r.name, "enabled": r.enabled,
         "config_ids": r.config_ids, "audit_mode": r.audit_mode,
         "trigger_mode": r.trigger_mode, "conditions": r.conditions,
         "primary_auditor": r.primary_auditor, "backup_auditors": r.backup_auditors,
         "audit_timeout": r.audit_timeout, "timeout_action": r.timeout_action,
         "joint_timeout": r.joint_timeout, "batch_limit": r.batch_limit,
         "allow_transfer": r.allow_transfer, "transfer_targets": r.transfer_targets,
         "sort_order": r.sort_order, "created_at": r.created_at, "updated_at": r.updated_at}
        for r in get_review_store(get_tenant(request)).list_rules()
    ]}


@router.post("/rules")
async def create_rule(request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    name = (body.get("name", "") or "").strip()
    if not name or len(name) > 64:
        raise HTTPException(status_code=400, detail="规则名称 1-64 字")
    r = ReviewRule(
        name=name, enabled=body.get("enabled", True),
        config_ids=body.get("config_ids", []),
        audit_mode=body.get("audit_mode", "single"),
        trigger_mode=body.get("trigger_mode", "any"),
        conditions=body.get("conditions", []),
        primary_auditor=body.get("primary_auditor", ""),
        backup_auditors=body.get("backup_auditors", []),
        audit_timeout=int(body.get("audit_timeout", 24)),
        timeout_action=body.get("timeout_action", "auto_pass"),
        joint_timeout=int(body.get("joint_timeout", 48)),
        batch_limit=int(body.get("batch_limit", 50)),
        allow_transfer=body.get("allow_transfer", True),
        transfer_targets=body.get("transfer_targets", []),
    )
    result = get_review_store(get_tenant(request)).create_rule(r)
    get_review_store(get_tenant(request)).add_log(
        request.scope.get("username", "unknown"), "create_rule", name, f"新增审核规则，审核人 {r.primary_auditor}")
    logger.info(f"创建审核规则: rule_id={result.id} name={name} auditor={r.primary_auditor}")
    return {"status": "ok", "id": result.id}


@router.put("/rules/{rule_id}")
async def update_rule(rule_id: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    result = get_review_store(get_tenant(request)).update_rule(rule_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="规则不存在")
    get_review_store(get_tenant(request)).add_log(request.scope.get("username", "unknown"), "edit_rule", result.name, str(body.get(list(body.keys())[0], "")) if body else "")
    logger.info(f"更新审核规则: rule_id={rule_id} name={result.name}")
    return {"status": "ok"}


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, request: Request):
    _require_role(request, "admin")
    r = get_review_store(get_tenant(request)).get_rule(rule_id)
    if not r:
        raise HTTPException(status_code=404, detail="规则不存在")
    get_review_store(get_tenant(request)).delete_rule(rule_id)
    get_review_store(get_tenant(request)).add_log(request.scope.get("username", "unknown"), "delete_rule", r.name)
    logger.info(f"删除审核规则: rule_id={rule_id} name={r.name}")
    return {"status": "deleted"}


# ═══════════════════════════════════════════════════════════
# 审核员 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/auditors")
async def list_auditors(request: Request):
    _require_role(request, "analyst")
    return {"auditors": [
        {"id": a.id, "username": a.username, "config_types": a.config_types,
         "daily_limit": a.daily_limit, "priority": a.priority, "status": a.status,
         "current_pending": a.current_pending, "today_reviewed": a.today_reviewed,
         "avg_duration_sec": a.avg_duration_sec, "created_at": a.created_at, "updated_at": a.updated_at}
        for a in get_review_store(get_tenant(request)).list_auditors()
    ]}


@router.post("/auditors")
async def create_auditor(request: Request):
    _require_role(request, "admin")
    body = await request.json()
    a = ReviewAuditor(
        username=body.get("username", ""),
        config_types=body.get("config_types", []),
        daily_limit=int(body.get("daily_limit", 200)),
        priority=body.get("priority", "high"),
        status=body.get("status", "online"),
    )
    result = get_review_store(get_tenant(request)).create_auditor(a)
    get_review_store(get_tenant(request)).add_log(request.scope.get("username", "unknown"), "add_auditor", a.username)
    logger.info(f"创建审核员: auditor_id={result.id} username={a.username}")
    return {"status": "ok", "id": result.id}


@router.put("/auditors/{auditor_id}")
async def update_auditor(auditor_id: str, request: Request):
    _require_role(request, "admin")
    body = await request.json()
    result = get_review_store(get_tenant(request)).update_auditor(auditor_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="审核员不存在")
    logger.info(f"更新审核员: auditor_id={auditor_id}")
    return {"status": "ok"}


@router.delete("/auditors/{auditor_id}")
async def delete_auditor(auditor_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_review_store(get_tenant(request)).delete_auditor(auditor_id)
    if not ok:
        raise HTTPException(status_code=404, detail="审核员不存在")
    logger.info(f"删除审核员: auditor_id={auditor_id}")
    return {"status": "deleted"}


# ═══════════════════════════════════════════════════════════
# 审核记录 + 操作日志
# ═══════════════════════════════════════════════════════════

@router.delete("/records/{record_id}")
async def delete_record(record_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_review_store(get_tenant(request)).delete_record(record_id)
    if not ok:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    logger.info(f"删除审核记录: record_id={record_id}")
    return {"status": "ok"}


@router.get("/records")
async def list_records(request: Request, status: str = Query(""), days: int = Query(30), offset: int = Query(0), limit: int = Query(50)):
    records = get_review_store(get_tenant(request)).list_records(status=status, days=days, offset=offset, limit=limit)
    # 补充 source_ref（从提取结果中查找文件名，一次加载所有结果）
    from ..extraction.store import get_extraction_store
    ext_store = get_extraction_store(get_tenant(request))
    _source_ref_cache = {}
    for r in records:
        tid = r.task_id
        if tid not in _source_ref_cache:
            try:
                results = ext_store.get_results(tid, limit=99999)
                _source_ref_cache[tid] = {x.get("id", ""): x.get("source_ref", "") for x in results}
            except Exception:
                _source_ref_cache[tid] = {}
    def _lookup_source_ref(task_id, result_id):
        return _source_ref_cache.get(task_id, {}).get(result_id, "")
    return {"records": [
        {"id": r.id, "task_id": r.task_id, "result_id": r.result_id,
         "source_ref": _lookup_source_ref(r.task_id, r.result_id),
         "rule_id": r.rule_id, "auditor_username": r.auditor_username,
         "original_auditor": r.original_auditor, "status": r.status,
         "action": r.action, "reject_reason": r.reject_reason,
         "corrections": r.corrections, "audit_duration_sec": r.audit_duration_sec,
         "locked_by": r.locked_by, "locked_at": r.locked_at,
         "created_at": r.created_at, "completed_at": r.completed_at}
        for r in records
    ]}


@router.get("/stats")
async def get_stats(request: Request):
    return get_review_store(get_tenant(request)).get_stats()


@router.post("/records/{record_id}/lock")
async def lock_record(record_id: str, request: Request):
    """锁定审核记录（防止多人同时审校）。"""
    _require_role(request, "analyst")
    username = request.scope.get("username", "unknown")
    store = get_review_store(get_tenant(request))
    records = store.list_records(limit=99999)
    record = next((r for r in records if r.id == record_id), None)
    if not record:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    if record.locked_by and record.locked_by != username:
        # 检查锁是否过期（30分钟）
        try:
            locked_ts = _time.mktime(_time.strptime(record.locked_at, "%Y-%m-%d %H:%M:%S"))
            if _time.time() - locked_ts < 1800:
                raise HTTPException(status_code=409, detail=f"已被 {record.locked_by} 占用")
        except HTTPException:
            raise
        except Exception:
            pass
    record.locked_by = username
    record.locked_at = _now()
    logger.info(f"锁定审核记录: record_id={record_id} locked_by={username}")
    return {"status": "locked", "locked_by": username}


@router.post("/records/{record_id}/unlock")
async def unlock_record(record_id: str, request: Request):
    """解锁审核记录。"""
    _require_role(request, "analyst")
    username = request.scope.get("username", "unknown")
    store = get_review_store(get_tenant(request))
    records = store.list_records(limit=99999)
    record = next((r for r in records if r.id == record_id), None)
    if not record:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    if record.locked_by and record.locked_by != username:
        raise HTTPException(status_code=403, detail="无权解锁他人的记录")
    record.locked_by = ""
    record.locked_at = ""
    logger.info(f"解锁审核记录: record_id={record_id} unlocked_by={username}")
    return {"status": "unlocked"}


@router.put("/records/{record_id}")
async def update_record(record_id: str, request: Request):
    """审核操作：通过/驳回/转派。"""
    _require_role(request, "analyst")
    username = request.scope.get("username", "unknown")
    body = await request.json()
    store = get_review_store(get_tenant(request))
    # 找到审核记录
    records = store.list_records(limit=99999)
    record = next((r for r in records if r.id == record_id), None)
    if not record:
        raise HTTPException(status_code=404, detail="审核记录不存在")
    # 锁校验：被他人锁定则拒绝
    if record.locked_by and record.locked_by != username:
        try:
            locked_ts = _time.mktime(_time.strptime(record.locked_at, "%Y-%m-%d %H:%M:%S"))
            if _time.time() - locked_ts < 1800:
                raise HTTPException(status_code=409, detail=f"已被 {record.locked_by} 占用，请刷新")
        except HTTPException:
            raise
        except Exception:
            pass
    action = body.get("action", "")
    if action == "undo":
        record.status = "pending"
        record.action = ""
        record.reject_reason = ""
        record.completed_at = ""
        record.locked_by = ""; record.locked_at = ""
        get_review_store(get_tenant(request)).add_log(
            request.scope.get("username", "unknown"), "undo",
            f"任务{record.task_id}", "撤回审核结果，恢复为待审核")
        logger.info(f"撤回审核记录: record_id={record_id} task_id={record.task_id} operator={username}")
        return {"status": "ok", "record_status": "pending"}
    if action == "approve":
        record.status = "approved"
        record.action = "approve"
    elif action == "correct":
        record.status = "corrected"
        record.action = "approve_correct"
        record.corrections = body.get("corrections", {})
        # 将修正同步到提取结果
        result_id = record.result_id
        task_id = record.task_id
        from ..extraction.store import get_extraction_store
        ext_store = get_extraction_store(get_tenant(request))
        if body.get("corrections"):
            ext_store.update_result(task_id, result_id, {"extracted": body["corrections"]})
    elif action == "reject":
        record.status = "rejected"
        record.action = "reject"
        record.reject_reason = body.get("reject_reason", "")
    elif action == "transfer":
        new_auditor = body.get("to_auditor", "")
        if not new_auditor:
            raise HTTPException(status_code=400, detail="转派必须指定审核员 to_auditor")
        record.original_auditor = record.auditor_username
        record.auditor_username = new_auditor
        record.status = "pending"
        get_review_store(get_tenant(request)).add_log(
            request.scope.get("username", "unknown"), "transfer",
            f"任务{record.task_id}", f"转派给 {new_auditor}")
        logger.info(f"转派审核记录: record_id={record_id} task_id={record.task_id} to={new_auditor} operator={username}")
        return {"status": "ok"}
    else:
        raise HTTPException(status_code=400, detail="无效操作: " + (action or "空"))
    record.locked_by = ""; record.locked_at = ""  # 操作完成自动解锁
    record.completed_at = _now()
    # PIPL 敏感字段/抽样人工确认放行：通过/修正后，把被拦截的 pending_review 结果翻回 success，
    # 使其可正常落库（save_results_to_db 只放行 success）。
    saved = False
    if action in ("approve", "correct"):
        try:
            from ..extraction.store import get_extraction_store
            ext_store = get_extraction_store(get_tenant(request))
            results = ext_store.get_results(record.task_id, limit=99999)
            res = next((r for r in results if r.get("id") == record.result_id), None)
            if res and res.get("status") == "pending_review":
                ext_store.update_result(record.task_id, record.result_id,
                                        {"status": "success", "review_reason": ""})
                logger.info(f"审核通过联动放行结果: task={record.task_id} result={record.result_id}")
            # 审批通过重存目标库：引擎只在任务完成时落 success，审批放行后补一次落库
            # （动态 import 便于测试 monkeypatch 模块属性）。失败只 WARN，不影响审核结果。
            from ..extraction.engine_persist import _save_results_to_db
            task = ext_store.get_task(record.task_id)
            if task and (task.exec_settings or {}).get("save_to_db"):
                if res and res.get("saved_to_db"):
                    saved = True  # 结果已落过库 → 幂等短路（防 append 重试插两行）
                else:
                    n = await _save_results_to_db(
                        task, ext_store, lambda *a, **k: None,
                        result_ids=[record.result_id], tenant_id=get_tenant(request))
                    saved = n > 0
                logger.info(f"审核通过重存目标库: task={record.task_id} result={record.result_id} saved={saved}")
        except Exception as e:
            logger.warning(f"审核通过联动结果失败: {e}")
            saved = False
    if "audit_duration_sec" not in body:
        try:
            created = _time.mktime(_time.strptime(record.created_at, "%Y-%m-%d %H:%M:%S"))
            record.audit_duration_sec = round(_time.time() - created, 1)
        except Exception:
            pass
    get_review_store(get_tenant(request)).add_log(
        request.scope.get("username", "unknown"), action,
        f"任务{record.task_id}", f"审核结果: {record.status}")
    logger.info(f"审核记录操作: record_id={record_id} task_id={record.task_id} action={action} status={record.status} operator={username}")
    return {"status": "ok", "record_status": record.status, "saved": saved}


@router.get("/logs")
async def list_logs(request: Request, days: int = Query(30), limit: int = Query(200)):
    logs = get_review_store(get_tenant(request)).list_logs(days=days, limit=limit)
    return {"logs": [
        {"id": l.id, "username": l.username, "action": l.action,
         "target": l.target, "detail": l.detail, "created_at": l.created_at}
        for l in logs
    ]}


@router.post("/logs")
async def add_log(request: Request):
    """手动写入操作日志（前端审校修正时调用）。"""
    _require_role(request, "analyst")
    body = await request.json()
    username = request.scope.get("username", "unknown")
    action = body.get("action", "correct")
    target = body.get("target", "")
    detail = body.get("detail", "")
    entry = get_review_store(get_tenant(request)).add_log(username, action, target, detail)
    logger.info(f"写入操作日志: log_id={entry.id} action={action} target={target} operator={username}")
    return {"status": "ok", "id": entry.id}
