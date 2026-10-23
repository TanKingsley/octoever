"""DML 审批 API —— 提交/列表/通过/拒绝 + SSE 通知推送。"""

from __future__ import annotations

import asyncio
import json
import logging
import re

import sqlglot
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlglot import exp

from ..db.executor import SQLExecutor, _SQLGLOT_DIALECT
from ..utils.approval_store import get_approval_store, subscribe, unsubscribe
from .deps import get_tenant,  get_executor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dml", tags=["approval"])


# ── Admin 直接执行（不记录审批） ──

@router.post("/execute")
async def execute_dml_directly(request: Request):
    """admin 确认后直接执行 DML，不产生审批记录。Body: {question, sql}"""
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可直接执行 DML")

    body = await request.json()
    sql = body.get("sql", "").strip()
    question = body.get("question", "").strip()
    username = request.scope.get("username", "")

    if not sql:
        raise HTTPException(status_code=400, detail="SQL 不能为空")

    executor = get_executor(get_tenant(request))
    valid, err = executor.validate(sql, allow_dml=True)
    if not valid:
        return {"status": "validation_failed", "error": err}

    result = executor.execute(sql, allow_dml=True)
    from ..utils.audit_log import audit
    if result.success:
        audit(username, "DML执行", f"DML 直接执行: {sql[:60]}", request.client.host if request.client else "")
        logger.info(f"DML 直接执行: user={username} sql={sql[:80]}")
        return {"status": "executed", "row_count": result.row_count, "columns": result.columns, "rows": result.rows}
    else:
        audit(username, "DML失败", f"DML 失败: {result.error[:80]}", request.client.host if request.client else "")
        logger.warning(f"DML 执行失败: user={username} error={result.error[:100]}")
        return {"status": "failed", "error": result.error}


# ── SSE 通知流 ──

@router.get("/notifications/stream")
async def notification_stream(request: Request):
    """admin 订阅审批通知（SSE）。"""
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可订阅审批通知")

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
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin", "analyst"):
        raise HTTPException(status_code=403, detail="仅分析师及以上角色可提交 DML 审批")

    body = await request.json()
    question = body.get("question", "").strip()
    sql = body.get("sql", "").strip()
    username = request.scope.get("username", "")

    if not sql:
        raise HTTPException(status_code=400, detail="SQL 不能为空")
    if not SQLExecutor.is_dml(sql):
        raise HTTPException(status_code=400, detail="仅支持提交 INSERT/UPDATE 操作")
    # 🔴 用**执行时那一套判据**（`validate(allow_dml=True)` ⇒ `_WRITE_OK`）在入口就把关。
    #    少了这一步，`DELETE` / `ALTER` / `CREATE` 能提交进队列，而审批通过时
    #    **永远执行失败**（执行走的是同一个 `validate`）⇒ 队列里攒下一批僵尸条目。
    #    ⚠️ `is_dml` 是**检测**集合（宽，故意含 Delete/Alter/Create），**不能**当准入判据用。
    _ok, _err = get_executor(get_tenant(request)).validate(sql, allow_dml=True)
    if not _ok:
        raise HTTPException(status_code=400, detail=f"仅支持提交 INSERT/UPDATE 操作（{_err}）")

    entry = get_approval_store(get_tenant(request)).submit(question, sql, username)
    from ..utils.audit_log import audit
    audit(username, "审批提交", f"DML 审批: {sql[:60]}", request.client.host if request.client else "")
    logger.info(f"DML 审批提交: user={username} id={entry.id} sql={sql[:80]}")
    return {"status": "submitted", "id": entry.id}


def _build_dml_preview(sql: str, read_dialect: str | None) -> tuple[str | None, str | None]:
    """将单条 UPDATE/DELETE 用 sqlglot AST 重写为 SELECT COUNT(*)（不拼接原始 SQL）。

    返回 (dml_type, preview_sql)；非 UPDATE/DELETE、多语句或解析失败时返回 (None, None)。

    ⚠️ **DELETE 那一支已不可达**（本批收紧后 `_WRITE_OK` 只放增改 ⇒ 提交入口就拒了 DELETE）。
    保留实现而不删，是为了让「删不行」这条口径**将来若要翻案**时，预览能力还在原处；
    读的时候别误以为它今天还能被触发。
    """
    try:
        stmts = sqlglot.parse(sql, read=read_dialect)
    except Exception:
        return None, None
    # ⚠️ 尾分号 + 行尾 `--` 注释会让 sqlglot 多解析出一个 `Semicolon` 节点
    # （与 `db/executor.py::validate` 同一个坑）。不滤掉它会变成"两条语句"⇒
    # 预览静默返回 (None, None)，审批页就少一栏。滤掉**不放宽**多语句守卫：
    # `UPDATE t SET a=1; DROP TABLE t` 里 `Drop` 仍是独立节点。
    stmts = [s for s in stmts if s is not None and not isinstance(s, exp.Semicolon)]
    if not stmts or len(stmts) != 1:
        return None, None
    stmt = stmts[0]
    if isinstance(stmt, exp.Update):
        dml_type = "UPDATE"
    elif isinstance(stmt, exp.Delete):
        dml_type = "DELETE"
    else:
        return None, None

    table = stmt.args.get("this")
    if table is None:
        return None, None
    select = exp.select("COUNT(*) AS affected_rows").from_(table)
    where = stmt.args.get("where")
    if where is not None:
        # where 是 exp.Where 包装节点，条件在其 .this；取条件避免重放成 "WHERE  WHERE"
        select = select.where(where.this)
    return dml_type, select.sql(dialect=read_dialect)


@router.post("/preview")
async def preview_dml(request: Request):
    """预估 DML 影响行数（不执行）。将 UPDATE/DELETE 转为 SELECT COUNT(*)。"""
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin", "analyst"):
        raise HTTPException(status_code=403, detail="仅分析师及以上角色可预估 DML")

    body = await request.json()
    sql = body.get("sql", "").strip()
    if not sql:
        raise HTTPException(status_code=400, detail="SQL 不能为空")

    executor = get_executor(get_tenant(request))
    read_dialect = _SQLGLOT_DIALECT.get(executor._dialect, executor._dialect)
    if read_dialect == "unknown":
        read_dialect = None

    sql_upper = sql.upper().strip()
    preview_sql = None
    dml_type = "UNKNOWN"

    # UPDATE/DELETE → AST 重写为 SELECT COUNT(*)（不拼接原始 SQL 片段，杜绝注入）
    dml_type, preview_sql = _build_dml_preview(sql, read_dialect)

    if dml_type is None:
        dml_type = "UNKNOWN"
        if sql_upper.startswith("INSERT"):
            dml_type = "INSERT"
            preview_sql = None  # INSERT 固定影响 1 行（或多行批量）
        elif sql_upper.startswith("ALTER"):
            dml_type = "ALTER"
            m = re.match(r"ALTER\s+TABLE\s+(\S+)\s+(.+)", sql, re.I)
            if m:
                return {"type": "ALTER", "table": m.group(1), "description": m.group(2).strip()[:100],
                        "note": f"将修改 {m.group(1)} 表结构，不影响已有数据行"}
        elif sql_upper.startswith("CREATE"):
            dml_type = "CREATE"
            m = re.match(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\S+)", sql, re.I)
            if m:
                return {"type": "CREATE", "table": m.group(1),
                        "note": f"将创建新表 {m.group(1)}"}

    if preview_sql:
        try:
            result = executor.execute(preview_sql)
            if result.success and result.rows:
                affected = result.rows[0][0] if result.rows[0] else 0
                return {"type": dml_type, "estimated_rows": affected, "preview_sql": preview_sql}
        except Exception as e:
            logger.warning(f"DML 预估执行失败: {e}")

    if dml_type == "INSERT":
        return {"type": "INSERT", "estimated_rows": 1, "note": "新增操作，固定影响 1 行"}
    elif not preview_sql:
        return {"type": dml_type, "note": "无法预估影响行数"}

    return {"type": dml_type, "estimated_rows": 0}


@router.get("/pending")
async def list_pending(request: Request):
    """admin 查看待审批列表。"""
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可查看待审批列表")

    entries = get_approval_store(get_tenant(request)).list_pending()
    return [{
        "id": e.id, "question": e.question, "sql": e.sql,
        "submitter": e.submitter, "created_at": e.created_at,
    } for e in entries]


@router.get("/history")
async def list_history(request: Request):
    """查看审批历史（admin 看全部，普通用户看自己）。"""
    role = request.scope.get("role", "")
    username = request.scope.get("username", "")
    entries = get_approval_store(get_tenant(request)).history(username="" if role in ("admin", "super_admin") else username)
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
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可审批")

    entry = get_approval_store(get_tenant(request)).get(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="审批记录不存在")
    if entry.status != "pending":
        raise HTTPException(status_code=400, detail=f"审批状态为 {entry.status}，不可操作")

    # 执行 DML（admin 审批通过 ⇒ 只放行「增改」，Delete/Alter/Create 连这里也拒）
    username = request.scope.get("username", "")
    executor = get_executor(get_tenant(request))
    valid, err = executor.validate(entry.sql, allow_dml=True)
    if not valid:
        return {"status": "validation_failed", "error": err}
    result = executor.execute(entry.sql, allow_dml=True)

    if result.success:
        get_approval_store(get_tenant(request)).approve(entry_id, username)
        from ..utils.audit_log import audit
        audit(username, "审批通过", f"DML 执行成功: {entry.sql[:60]}", request.client.host if request.client else "")
        logger.info(f"DML 审批通过: reviewer={username} entry={entry_id} rows={result.row_count}")
        return {"status": "approved", "row_count": result.row_count}
    else:
        # 执行失败，记录错误但不改变审批状态（admin 可以重试）
        from ..utils.audit_log import audit
        audit(username, "审批执行失败", f"DML 失败: {result.error[:80]}", request.client.host if request.client else "")
        logger.warning(f"DML 审批执行失败: reviewer={username} entry={entry_id} error={result.error[:100]}")
        return {"status": "execution_failed", "error": result.error}


@router.post("/{entry_id}/reject")
async def reject_dml(entry_id: str, request: Request):
    """admin 拒绝审批。"""
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可审批")

    entry = get_approval_store(get_tenant(request)).get(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="审批记录不存在")

    username = request.scope.get("username", "")
    get_approval_store(get_tenant(request)).reject(entry_id, username)
    from ..utils.audit_log import audit
    audit(username, "审批拒绝", f"DML 已拒绝: {entry.sql[:60]}", request.client.host if request.client else "")
    logger.info(f"DML 审批拒绝: reviewer={username} entry={entry_id}")
    return {"status": "rejected"}
