"""提取结果管理 —— 查询 + 编辑 + 落库 + 导出。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..extraction.store import RESULT_EDITABLE_FIELDS, get_extraction_store
from ..utils.module_gate import require_module
from ._shared import export_results, read_json_object, save_results_to_db
from .routes_extraction_utils import _require_role, get_tenant, _log

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"],
                   dependencies=[Depends(require_module("extraction"))])


# ═══════════════════════════════════════════════════════════
# 结果查询
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/results")
async def list_results(
    request: Request,
    task_id: str,
    status: str = Query(""),
    offset: int = Query(0), limit: int = Query(50)):
    store = get_extraction_store(get_tenant(request))
    results = store.get_results(
        task_id, status=status, offset=offset, limit=limit,
    )
    all_results = store.get_results(task_id, status=status, limit=999999)
    total = len(all_results)
    return {"results": results, "total": total}


@router.get("/tasks/{task_id}/results/{result_id}")
async def get_result(task_id: str, result_id: str, request: Request):
    r = get_extraction_store(get_tenant(request)).get_result(task_id, result_id)
    if not r:
        raise HTTPException(status_code=404, detail="结果不存在")
    return r


@router.post("/tasks/{task_id}/results/{result_id}")
async def update_result(task_id: str, result_id: str, request: Request):
    """手动修正单条结果。**只认白名单里的键**（`RESULT_EDITABLE_FIELDS`）。

    🔴 未知键 ⇒ 400 且点名（理由同 `PUT /tasks/{id}`）：此前 body 里每个键都直接
    `setattr` 到 ORM 行 ⇒ `id` / `task_id` / `tenant_id` 可被改写（最后一个是**迁租户**）。
    """
    _require_role(request, "analyst")
    # ⚠️ 同一道形状闸门（空体 / 数组 / 字符串一律 400）—— 与 `PUT /tasks/{id}` 同源
    body = await read_json_object(request)
    unknown = sorted(set(body) - RESULT_EDITABLE_FIELDS)
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"不支持更新这些字段：{unknown}"
                   f"（本端点只接受 {sorted(RESULT_EDITABLE_FIELDS)}）")
    ok = get_extraction_store(get_tenant(request)).update_result(
        task_id, result_id, body, allowed_fields=RESULT_EDITABLE_FIELDS)
    if not ok:
        raise HTTPException(status_code=404, detail="结果不存在")
    _log(request, "编辑结果", f"任务{task_id} 结果#{result_id}")
    return {"status": "ok"}


@router.get("/tasks/{task_id}/stats")
async def result_stats(task_id: str, request: Request):
    return get_extraction_store(get_tenant(request)).get_result_stats(task_id)


# ═══════════════════════════════════════════════════════════
# 数据落库
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/save")
async def save_results_to_db_endpoint(task_id: str, request: Request):
    """将指定结果写入数据库（批量）。"""
    _require_role(request, "analyst")
    body = await request.json()
    result_ids = body.get("result_ids", [])
    result = await save_results_to_db(
        get_extraction_store(get_tenant(request)), task_id, result_ids, request,
        missing_msg="任务不存在",
        not_found_msg="未找到选中结果，可能已被删除",
        log_prefix="落库",
    )
    # 附加目标表信息
    t = get_extraction_store(get_tenant(request)).get_task(task_id)
    if t:
        # 🔴 名字必须和真正落库时**同一份实现**算出来：这里曾自己拼 `extract_result_{今天}`，
        #    带本任务标记后会把「实际写入的表」报成另一张（用户照着提示去查会查不到）。
        from ..extraction.engine_persist import _result_table_name
        table = _result_table_name(t.exec_settings or {}, t.source or {},
                                   get_tenant(request))
        result["table"] = table
    return result


# ═══════════════════════════════════════════════════════════
# 结果导出
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/export")
async def export_results_endpoint(task_id: str, request: Request):
    """导出结果（Excel/CSV/JSON/JSONLines）。"""
    body = await request.json()
    fmt = body.get("format", "json")
    return export_results(get_extraction_store(get_tenant(request)), task_id, fmt, xlsx_sheet_title="提取结果")
