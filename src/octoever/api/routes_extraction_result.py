"""提取结果管理 —— 查询 + 编辑 + 落库 + 导出。"""

from __future__ import annotations

import csv
import io
import json
import logging

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response

from ..extraction.store import get_extraction_store
from .routes_extraction_utils import _require_role, _log

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"])


# ═══════════════════════════════════════════════════════════
# 结果查询
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/results")
async def list_results(
    task_id: str,
    status: str = Query(""),
    offset: int = Query(0), limit: int = Query(50),
):
    store = get_extraction_store()
    results = store.get_results(
        task_id, status=status, offset=offset, limit=limit,
    )
    all_results = store.get_results(task_id, status=status, limit=999999)
    total = len(all_results)
    return {"results": results, "total": total}


@router.get("/tasks/{task_id}/results/{result_id}")
async def get_result(task_id: str, result_id: str):
    r = get_extraction_store().get_result(task_id, result_id)
    if not r:
        raise HTTPException(status_code=404, detail="结果不存在")
    return r


@router.post("/tasks/{task_id}/results/{result_id}")
async def update_result(task_id: str, result_id: str, request: Request):
    """手动修正单条结果。"""
    _require_role(request, "analyst")
    body = await request.json()
    ok = get_extraction_store().update_result(task_id, result_id, body)
    if not ok:
        raise HTTPException(status_code=404, detail="结果不存在")
    _log(request, "编辑结果", f"任务{task_id} 结果#{result_id}")
    return {"status": "ok"}


@router.get("/tasks/{task_id}/stats")
async def result_stats(task_id: str):
    return get_extraction_store().get_result_stats(task_id)


# ═══════════════════════════════════════════════════════════
# 数据落库
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/save")
async def save_results_to_db(task_id: str, request: Request):
    """将指定结果写入数据库（批量）。"""
    _require_role(request, "analyst")
    body = await request.json()
    result_ids = body.get("result_ids", [])
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not result_ids:
        raise HTTPException(status_code=400, detail="请选择要落库的结果")
    # 检查选中的结果状态
    store = get_extraction_store()
    all_results = store.get_results(task_id, limit=99999)
    selected = [r for r in all_results if r.get("id") in result_ids]
    if not selected:
        raise HTTPException(status_code=400, detail="未找到选中结果，可能已被删除")
    already = [r for r in selected if r.get("saved_to_db")]
    failed_items = [r for r in selected if r.get("status") == "failed"]
    pending = [r for r in selected if r.get("status") == "pending_review"]
    unsaved = [r for r in selected if not r.get("saved_to_db") and r.get("status") == "success"]
    if not unsaved:
        reasons = []
        if already:
            reasons.append(f"{len(already)} 条已落库")
        if failed_items:
            reasons.append(f"{len(failed_items)} 条提取失败")
        if pending:
            reasons.append(f"{len(pending)} 条待确认")
        return {"status": "ok", "saved": 0, "failed": len(selected), "detail": "、".join(reasons) if reasons else "无可落库条目"}
    # 仅落库未保存的成功条目
    from ..extraction.engine import get_extraction_engine
    engine = get_extraction_engine()
    try:
        saved = await engine._save_results_to_db(t, [r.get("id") for r in unsaved])
        failed = len(unsaved) - saved
        exec_s = t.exec_settings or {}
        table = exec_s.get("target_table", "") or f"extract_result_{__import__('time').strftime('%Y%m%d')}"
        _log(request, "落库", f"任务{task_id}: 成功{saved}条 失败{failed}条")
        return {"status": "ok", "saved": saved, "failed": failed, "table": table}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)[:300])


# ═══════════════════════════════════════════════════════════
# 结果导出
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/export")
async def export_results(task_id: str, request: Request):
    """导出结果（Excel/CSV/JSON/JSONLines）。"""
    body = await request.json()
    fmt = body.get("format", "json")

    results = get_extraction_store().get_results(task_id, limit=99999)
    task = get_extraction_store().get_task(task_id)

    if fmt == "json":
        return {"task_name": task.name if task else "", "count": len(results), "results": results}

    elif fmt == "jsonl":
        lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in results)
        return PlainTextResponse(lines, media_type="application/x-ndjson",
                                 headers={"Content-Disposition": f"attachment; filename={task_id}.jsonl"})

    elif fmt == "csv":
        if not results:
            return {"error": "无数据可导出"}
        # 收集所有字段名
        all_keys = set()
        for r in results:
            extracted = r.get("extracted", {})
            all_keys.update(extracted.keys())
        keys = sorted(all_keys)

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["index", "source_ref"] + keys + ["status", "error"])
        for r in results:
            extracted = r.get("extracted", {})
            row = [r.get("index", ""), r.get("source_ref", "")]
            row += [extracted.get(k, "") for k in keys]
            row += [r.get("status", ""), r.get("error", "")]
            writer.writerow(row)

        return PlainTextResponse(output.getvalue(), media_type="text/csv",
                                 headers={"Content-Disposition": f"attachment; filename={task_id}.csv"})

    elif fmt == "xlsx":
        if not results:
            return {"error": "无数据可导出"}
        try:
            import openpyxl
            from io import BytesIO
        except ImportError:
            raise HTTPException(status_code=500, detail="需安装 openpyxl: pip install openpyxl")

        # 收集所有字段名
        all_keys = set()
        for r in results:
            extracted = r.get("extracted", {})
            all_keys.update(extracted.keys())
        keys = sorted(all_keys)

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "提取结果"
        ws.append(["序号", "数据源"] + keys + ["状态", "错误信息"])

        for r in results:
            extracted = r.get("extracted", {})
            row = [r.get("index", ""), r.get("source_ref", "")]
            row += [extracted.get(k, "") for k in keys]
            row += [r.get("status", ""), r.get("error", "")]
            ws.append(row)

        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        return Response(buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={task_id}.xlsx"})

    raise HTTPException(status_code=400, detail=f"不支持的导出格式: {fmt}")
