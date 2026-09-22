"""路由共享逻辑 —— SSE进度推送、结果导出、批量落库的公共实现。

所有函数通过参数化 store / 文案差异，消除 routes_chains 与 routes_extraction
之间约 200 行重复代码。
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
from typing import AsyncGenerator

from fastapi import HTTPException, Request
from fastapi.responses import PlainTextResponse, Response, StreamingResponse

from .routes_extraction_utils import _log


# ═══════════════════════════════════════════════════════════
# SSE 实时进度
# ═══════════════════════════════════════════════════════════

async def build_sse_event_stream(
    store,
    task_id: str,
    engine,
    *,
    missing_msg: str = "任务不存在",
) -> AsyncGenerator[str, None]:
    """生成 SSE 事件流 — 用于所有任务类型（提取/任务链）的实时进度推送。"""

    queue: asyncio.Queue[dict] = asyncio.Queue()

    def _on_event(data: dict) -> None:
        try:
            queue.put_nowait(data)
        except asyncio.QueueFull:
            pass

    task = store.get_task(task_id)
    if not task:
        yield f"data: {json.dumps({'stage': 'error', 'data': missing_msg})}\n\n"
        return

    if task.status in ("completed", "partial", "failed", "cancelled"):
        yield f"data: {json.dumps({'stage': 'done', 'data': {'status': task.status, 'total': task.total_count, 'success': task.success_count, 'failed': task.failed_count}})}\n\n"
        return

    if task.status == "running":
        while True:
            t = store.get_task(task_id)
            if not t or t.status in ("completed", "partial", "failed", "cancelled"):
                yield f"data: {json.dumps({'stage': 'done', 'data': {'status': t.status if t else 'unknown', 'total': t.total_count if t else 0, 'success': t.success_count if t else 0, 'failed': t.failed_count if t else 0}})}\n\n"
                return
            yield f"data: {json.dumps({'stage': 'progress', 'data': {'completed': t.success_count + t.failed_count, 'total': t.total_count, 'success': t.success_count, 'failed': t.failed_count, 'pct': t.progress_pct}})}\n\n"
            await asyncio.sleep(1)

    if task.status in ("pending", "paused"):
        # origin="resume"：SSE 打开的是**已存在**的 pending/paused 行，属 D2 放行范围（不是新工作）
        asyncio.create_task(engine.run_task(task_id, on_event=_on_event, origin="resume"))

        while True:
            ev = await queue.get()
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            if ev.get("stage") in ("done", "error"):
                break


def sse_response(event_stream: AsyncGenerator[str, None]) -> StreamingResponse:
    """包装 SSE 事件流为标准 StreamingResponse。"""
    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ═══════════════════════════════════════════════════════════
# 结果导出
# ═══════════════════════════════════════════════════════════

def _csv_cell_safe(value) -> str:
    """Excel 公式注入防护：单元格以 =+-@ 或制表/回车开头时加单引号前缀。

    恶意数据源字段可能以 "=cmd()" 等开头，直接导出 CSV 后 Excel 打开会执行公式。
    """
    s = "" if value is None else str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def export_results(
    store,
    task_id: str,
    fmt: str = "json",
    *,
    xlsx_sheet_title: str = "提取结果",
):
    """导出结果 — 支持 JSON / JSONL / CSV / XLSX。

    Args:
        store: 有 get_results(task_id, limit) 和 get_task(task_id) 方法的 store。
        task_id: 任务 ID。
        fmt: 导出格式（json | jsonl | csv | xlsx）。
        xlsx_sheet_title: xlsx 工作表名（链任务用 "链任务结果"）。
    """
    results = store.get_results(task_id, limit=99999)
    task = store.get_task(task_id)

    if fmt == "json":
        return {"task_name": task.name if task else "", "count": len(results), "results": results}

    elif fmt == "jsonl":
        lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in results)
        return PlainTextResponse(
            lines, media_type="application/x-ndjson",
            headers={"Content-Disposition": f"attachment; filename={task_id}.jsonl"},
        )

    elif fmt == "csv":
        if not results:
            return {"error": "无数据可导出"}
        all_keys: set[str] = set()
        for r in results:
            extracted = r.get("extracted", {})
            all_keys.update(extracted.keys())
        keys = sorted(all_keys)

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["index", "source_ref"] + keys + ["status", "error"])
        for r in results:
            extracted = r.get("extracted", {})
            row = [_csv_cell_safe(r.get("index", "")), _csv_cell_safe(r.get("source_ref", ""))]
            row += [_csv_cell_safe(extracted.get(k, "")) for k in keys]
            row += [_csv_cell_safe(r.get("status", "")), _csv_cell_safe(r.get("error", ""))]
            writer.writerow(row)

        return PlainTextResponse(
            output.getvalue(), media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={task_id}.csv"},
        )

    elif fmt == "xlsx":
        if not results:
            return {"error": "无数据可导出"}
        try:
            import openpyxl
            from io import BytesIO
        except ImportError:
            raise HTTPException(status_code=500, detail="需安装 openpyxl: pip install openpyxl")

        all_keys = set()
        for r in results:
            extracted = r.get("extracted", {})
            all_keys.update(extracted.keys())
        keys = sorted(all_keys)

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = xlsx_sheet_title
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
        return Response(
            buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={task_id}.xlsx"},
        )

    raise HTTPException(status_code=400, detail=f"不支持的导出格式: {fmt}")


# ═══════════════════════════════════════════════════════════
# 批量落库
# ═══════════════════════════════════════════════════════════

async def save_results_to_db(
    store,
    task_id: str,
    result_ids: list[str],
    request: Request,
    *,
    missing_msg: str = "任务不存在",
    not_found_msg: str = "未找到选中结果",
    log_prefix: str = "落库",
) -> dict:
    """将选中结果批量写入数据库 — 公共实现。

    Args:
        store: 有 get_task 和 get_results 方法的 store。
        task_id: 任务 ID。
        result_ids: 要落库的结果 ID 列表。
        request: FastAPI Request（用于审计日志）。
        missing_msg: 任务不存在时的错误文案。
        not_found_msg: 结果不存在时的错误文案。
        log_prefix: 审计日志前缀（如 "落库(链)"）。

    Returns:
        {"status": "ok", "saved": int, "failed": int}。
        调用方可附加额外字段（如 table）。
    """
    t = store.get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail=missing_msg)
    if not result_ids:
        raise HTTPException(status_code=400, detail="请选择要落库的结果")

    all_results = store.get_results(task_id, limit=99999)
    selected = [r for r in all_results if r.get("id") in result_ids]
    if not selected:
        raise HTTPException(status_code=400, detail=not_found_msg)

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
        return {
            "status": "ok", "saved": 0, "failed": len(selected),
            "detail": "、".join(reasons) if reasons else "无可落库条目",
        }

    from ..extraction.engine import get_extraction_engine

    engine = get_extraction_engine(request.scope.get("tenant_id", "default"))
    try:
        saved = await engine._save_results_to_db(t, [r.get("id") for r in unsaved])
        failed = len(unsaved) - saved
        _log(request, log_prefix, f"task={task_id}: saved={saved} failed={failed}")
        return {"status": "ok", "saved": saved, "failed": failed}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)[:300])
