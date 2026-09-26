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


async def read_json_object(request: Request, *, what: str = "请求体") -> dict:
    """读请求体并要求它是一个 JSON **对象**（`dict`）。三种输入一律 **400**。

    - **空体 / 非法 JSON** ⇒ `await request.json()` 抛 `JSONDecodeError`。
      不接住它**就是 500**（此前正是如此：`PUT` 不带 body = 500，日志里一条
      traceback，调用方看到的是"服务器坏了"而不是"你发的体不对"）。
    - **数组 / 字符串** ⇒ 是合法 JSON 但不是对象。🔴 光靠"未知键"那道检查
      **拦不住**：`set([1, 2])` = `{1, 2}`、`set("abc")` = `{'a','b','c'}`
      ⇒ 它们会被当成**键集**，报出「不支持更新这些字段：[1, 2]」——
      调用方照着这条改也改不对（那根本不是键）。HTTP 层不做这个区分
      （JSON 里顶层可以是任何值），只能在这里挡。

    ⚠️ 与 `admin/tenant_routes.py` 对未知键的纪律同源：**400 且说人话**，
    ⛔ 不静默丢弃（静默丢弃的症状是"看着成功、其实没生效"）。
    """
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError) as e:   # JSONDecodeError ⊂ ValueError
        raise HTTPException(status_code=400,
                            detail=f"{what}必须是一个 JSON 对象") from e
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail=f"{what}必须是一个 JSON 对象")
    return body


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

    task = store.get_task(task_id)
    if not task:
        yield f"data: {json.dumps({'stage': 'error', 'data': missing_msg})}\n\n"
        return

    if task.status in ("completed", "partial", "failed", "cancelled"):
        yield f"data: {json.dumps({'stage': 'done', 'data': {'status': task.status, 'total': task.total_count, 'success': task.success_count, 'failed': task.failed_count}})}\n\n"
        return

    # 🔴 本函数**纯只读**：任何非终态都只是轮询等待，绝不替调用方续跑。
    # 此前 `pending|paused` 会 `create_task(run_task(origin="resume"))` ⇒ 打开详情页 =
    # 静默改状态 —— 而 `paused` 只由显式暂停端点写入（无任何崩溃恢复把它当载体），
    # 于是「点开一个已暂停的任务」= 静默解除暂停。
    # 续跑改由 `POST /tasks/{id}/resume`（本身在闸门豁免集里）显式完成，前端在
    # `status === "pending"` 时先调它再来连这条流；`paused` 交还用户（UI 有「继续」按钮）。
    # ⚠️ 本函数被提取任务与任务链共用（routes_chains.py）⇒ 两边口径必须一致。
    # `engine` 参数因此不再使用，但保留在签名里：调用方（含任务链）无需改动。
    while True:
        t = store.get_task(task_id)
        if not t or t.status in ("completed", "partial", "failed", "cancelled"):
            yield f"data: {json.dumps({'stage': 'done', 'data': {'status': t.status if t else 'unknown', 'total': t.total_count if t else 0, 'success': t.success_count if t else 0, 'failed': t.failed_count if t else 0}})}\n\n"
            return
        yield f"data: {json.dumps({'stage': 'progress', 'data': {'completed': t.success_count + t.failed_count, 'total': t.total_count, 'success': t.success_count, 'failed': t.failed_count, 'pct': t.progress_pct}})}\n\n"
        await asyncio.sleep(1)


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
