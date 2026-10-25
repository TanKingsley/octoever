"""任务管理 —— CRUD + 控制 + 调度 + SSE 进度 + 日志 + 工具端点。"""

from __future__ import annotations

import asyncio
import logging
import time as _time

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..extraction.store import (
    PUT_EDITABLE_FIELDS,
    ExtractionTask,
    dedupe_key_for,
    get_extraction_store,
    _now,
)
from ..extraction.engine import get_extraction_engine
from ..utils.module_gate import require_module
from ._shared import build_sse_event_stream, read_json_object, sse_response
from .routes_extraction_utils import _require_role, _log, get_tenant

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"])

# 🔴 能力闸门（商业分层）：本 router **逐端点挂**，不能整片挂 ——
# 其中三个端点是 D2「已进入系统的工作要走完」的续跑入口，整片挂会把它们一起 403：
#   POST /tasks/{id}/resume   显式续跑（**唯一的续跑入口**）
#   POST /tasks/{id}/retry    失败重跑
#   GET  /tasks/{id}/progress SSE —— 纯只读轮询；续跑由前端先调 /resume 完成，
#        而 /resume 之后任务处于 running ⇒ 闸门若拦掉这条 GET，用户看不见自己
#        刚放行的任务（D2 要避免的正是这个）。
# 三者都**不挂**，其余全挂。归属声明见 cost/store.py 的 MODULE_ROUTES / GATE_EXEMPT_PATHS。
_GATE = [Depends(require_module("extraction"))]


# ═══════════════════════════════════════════════════════════
# 任务 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/tasks", dependencies=_GATE)
async def list_tasks(
    request: Request,
    status: str = Query("", description="状态筛选"),
    type: str = Query("", description="类型筛选: once/hourly/daily/weekly/cron"),
    search: str = Query("", description="搜索任务名称"),
    source: str = Query("", description="数据源筛选: db_field/file_upload/server_dir"),
    config_id: str = Query("", description="按提取配置ID筛选"),
    days: int = Query(7, description="最近N天"),
    offset: int = Query(0), limit: int = Query(50),
):
    store = get_extraction_store(get_tenant(request))
    all_tasks = store.list_tasks(
        status=status, task_type=type, search=search, config_id=config_id,
        days=days, offset=0, limit=0,
    )
    if source:
        all_tasks = [t for t in all_tasks if t.source.get("type", "") == source]
    total = len(all_tasks)
    tasks = all_tasks[offset:offset + limit] if limit > 0 else all_tasks
    from ..extraction.scheduler import get_extraction_scheduler
    sched = get_extraction_scheduler(get_tenant(request))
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


@router.get("/tasks/{task_id}", dependencies=_GATE)
async def get_task(task_id: str, request: Request):
    t = get_extraction_store(get_tenant(request)).get_task(task_id)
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


def _landing_source_ids(source: dict) -> list[str]:
    from ..extraction.engine_sources import _crawl_source_ids
    return _crawl_source_ids(source)


def _validate_landing_source(request: Request, task: ExtractionTask) -> None:
    """「消费已落库数据」（`source.consume_mode = "landing"`）的硬校验。

    🔴 前端锁只是提示 —— 绕过界面的直接 POST 也必须被挡住，否则下面两件事会**静默**发生：
       - landing + 非 crawl 源 ⇒ 按 recrawl 的路径跑，用户以为自己没重抓；
       - landing + 定时调度 ⇒ 事件触发与 cron 双管齐下，**成倍烧模型 token**。
    ⚠️ 这里只校验**去向与形状**，⛔ 不校验落地表是否存在：建任务可以早于第一趟落库。
       真正读不到数据时由 `_read_landing` 报明确原因。
    """
    source = task.source if isinstance(task.source, dict) else {}
    if str(source.get("consume_mode") or "recrawl").strip().lower() != "landing":
        return
    if str(source.get("type") or "") != "crawl":
        raise HTTPException(status_code=400, detail="消费已落库数据仅适用于采集源（type=crawl）")
    exec_settings = task.exec_settings if isinstance(task.exec_settings, dict) else {}
    sched_type = str(exec_settings.get("schedule_type") or "once").strip().lower()
    if sched_type not in ("", "once") or str(exec_settings.get("schedule_cron") or "").strip():
        raise HTTPException(
            status_code=400,
            detail="消费已落库数据的任务由采集源触发，不能同时配置定时调度（会双触发、成倍消耗模型成本）",
        )
    ids = _landing_source_ids(source)
    if not ids:
        raise HTTPException(status_code=400, detail="消费已落库数据需指定 crawl_source_id 或 crawl_source_ids")
    from ..crawl.persist import _output_mode
    from ..crawl.source_store import get_crawl_source_store
    store = get_crawl_source_store()
    tenant = get_tenant(request)
    for sid in ids:
        cfg = store.get(tenant, sid)
        if cfg is None:
            raise HTTPException(status_code=400, detail=f"采集源不存在: {sid}")
        mode, _fmt = _output_mode(cfg)
        if mode != "db":
            raise HTTPException(
                status_code=400,
                detail=f"采集源 {sid} 的输出未落业务库（{mode}），无法消费已落库数据",
            )


def _assert_datasource_exists(request: Request, raw: str, *, where: str) -> None:
    """数据源 id 必须是**本空间真实存在**的那一个（⛔ 别人的 id 在这里查不到）。

    🔴 为什么要挡：这两个 id 都被 `get_connector(tenant, id)` 直接消费 —— 不存在的 id
       只在**任务跑起来之后**才炸（读源时读不出数据、落库时一条没落），用户看到的症状
       是「任务跑完了但什么都没发生」。写入口 400 更省事，也顺手挡住跨租户的 id。
    """
    from ..utils.datasource_store import get_datasource_store

    if get_datasource_store().get(get_tenant(request), raw) is None:
        raise HTTPException(
            status_code=400,
            detail=f"数据源 {raw} 不存在（或不属于本空间），不能作为{where}")


def _validate_target_datasource(request: Request, exec_settings) -> None:
    """落库目标数据源校验（`exec_settings.datasource_id`）。

    ⚠️ 哨兵 `__generated__` 与空串都放行：前者由落库时**首次使用才建库**，后者=自动。
    """
    if not isinstance(exec_settings, dict):
        return
    from ..utils.generated_data import GENERATED_SENTINEL

    raw = str(exec_settings.get("datasource_id") or "").strip()
    if not raw or raw == GENERATED_SENTINEL:
        return
    _assert_datasource_exists(request, raw, where="落库目标")


def _validate_source_datasource(request: Request, source) -> None:
    """读取源数据源校验（`source.datasource_id`，只对 `db_field` 有意义）。

    ⚠️ 与落库目标**不同**：这里**不放行哨兵** `__generated__` —— 哨兵是「落库时才建库」
       的伪数据源，拿它当**读取源**没有任何东西可读（真实生成库是另一条已存在的 id）。
       空串 = 空间默认库，与改动前逐字节一致。
    """
    if not isinstance(source, dict):
        return
    from ..utils.generated_data import GENERATED_SENTINEL

    raw = str(source.get("datasource_id") or "").strip()
    if not raw:
        return
    if raw == GENERATED_SENTINEL:
        raise HTTPException(
            status_code=400,
            detail=f"读取源不能是 {raw} 哨兵 —— 请在列表里选那个已存在的生成库")
    _assert_datasource_exists(request, raw, where="提取读取源")


@router.get("/datasources", dependencies=_GATE)
async def list_target_datasources(request: Request):
    """落库目标数据源下拉 —— 本空间全部数据源 + 「生成数据专用库」标记。

    🔴 为什么不直接复用 `/api/v1/admin/datasources`：那个是真·管理员面（增删改凭据都在
       同一前缀下），而**建提取任务只需要 analyst**。这里只回 id / 名字 / 库类型 / 库名，
       ⛔ 不回主机、账号、驱动参数。
    ⚠️ `generated_id` 是**只读绑定**（`create=False`）：没开通过就是 null，⛔ 不许读一下就
       凭空建库（与本仓 `generated_data.py` 的读路径纪律一致）。
    """
    _require_role(request, "analyst")
    tenant_id = get_tenant(request)
    from ..utils.datasource_store import get_datasource_store
    from ..utils.generated_data import GENERATED_SENTINEL, generated_datasource_id

    gen_id = generated_datasource_id(tenant_id)
    items = []
    for d in get_datasource_store().list(tenant_id):
        did = str(d.get("id") or "")
        if not did or did == GENERATED_SENTINEL:   # 伪数据源不是真实连接
            continue
        items.append({
            "id": did,
            "name": d.get("name") or "",
            "db_type": d.get("db_type") or "",
            "db_name": d.get("db_name") or "",
            "is_generated": bool(gen_id) and did == gen_id,
        })
    return {"items": items, "generated_sentinel": GENERATED_SENTINEL,
            "generated_id": gen_id}


def _needs_auto_result_table(task) -> bool:
    """是否该给它派生「本任务专属」的自动落库表名标记。

    ✅ 写库开着 + 没填 `target_table` + 不是联动（landing 有自己的 `{落地表}_ext` 口径）。
    """
    exec_s = task.exec_settings if isinstance(task.exec_settings, dict) else {}
    if not exec_s.get("save_to_db"):
        return False
    if str(exec_s.get("target_table") or "").strip():
        return False
    src = task.source if isinstance(task.source, dict) else {}
    return not (str(src.get("type") or "") == "crawl"
                and str(src.get("consume_mode") or "").strip().lower() == "landing")


@router.post("/tasks", dependencies=_GATE)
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
    _validate_landing_source(request, task)
    _validate_target_datasource(request, task.exec_settings)
    _validate_source_datasource(request, task.source)

    # 幂等键 = 请求身份指纹 ⇒ 同一次提交重发会算出同一个 id ⇒ 建行时被识别为重放（R5）。
    # 🔴 必须先于下面所有**写**动作求出来并使用：估算是 `update_task(total_count/pending_count)`，
    #    而重放撞上的很可能是一条**正在跑**的行 ⇒ 写它就是把在跑的进度抹了。
    _dedupe_key = dedupe_key_for(
        tenant_id=get_tenant(request), created_by=task.created_by,
        name=task.name, config_id=task.config_id, model_id=task.model_id,
        source=task.source, exec_settings=task.exec_settings,
    )
    # 🔴 自动落库表名要「每个任务一个」：把由**请求指纹**派生的短标记写进 exec_settings，
    #    由 `engine_persist._result_table_name` 拼成 `extract_result_{YYYYMMDD}_{token}`。
    #    - 用指纹（⛔ 不用 random）：同一次提交重发 ⇒ 同一个名字；
    #    - 必须在 `dedupe_key_for` **之后**算、且**不参与**指纹本身 —— 掺进指纹就等于
    #      每次重发的键都不同，幂等当场失效（症状：同一次提交建两个任务、跑两遍、双倍 token）；
    #    - 定时/联动子任务整块复制父任务的 exec_settings ⇒ 名字跨运行稳定。
    if _needs_auto_result_table(task):
        import hashlib
        task.exec_settings["result_table_token"] = hashlib.md5(
            _dedupe_key.encode()).hexdigest()[:6]
    t = get_extraction_store(get_tenant(request)).create_task(task, dedupe_key=_dedupe_key)

    _src = task.source if isinstance(task.source, dict) else {}
    is_landing = (str(_src.get("type") or "") == "crawl"
                  and str(_src.get("consume_mode") or "").strip().lower() == "landing")

    if t.reused:
        # 🔴 重放 ⇒ **立刻返回**：不估算、⛔ 绝不起第二次 run（那正是 N 倍 token 的来源）。
        logger.info(f"重复提交已合并: name={task.name} id={t.id} by={task.created_by}")
        # `waiting_trigger` 让界面如实说「已创建，等采集源产生新行」而不是假装已经跑起来了
        return {"status": "ok", "id": t.id, "reused": True,
                **({"waiting_trigger": True} if is_landing else {})}

    # 🔴 engine 提到 try 外面：估算抛异常时下面还要用它起跑，放里面会 NameError（存量隐患）
    engine = get_extraction_engine(get_tenant(request))

    # 快速估算数据源条目数（不加载全部数据）
    # ⛔ landing 不估算：它数的是**整张落地表**，而模板任务的真实进度由每次事件运行时回填
    #    ⇒ 估出来的数字会让任务列表看起来"有一大批待处理"，实际它在等事件。
    try:
        estimated = await engine._count_source(t) if not is_landing else 0
        logger.info(f"任务创建: 预估条目数={estimated} source={t.source.get('type')}")
        if estimated > 0:
            t.total_count = estimated
            t.pending_count = estimated
            get_extraction_store(get_tenant(request)).update_task(t.id, {"total_count": estimated, "pending_count": estimated})
    except Exception as e:
        logger.warning(f"预估条目数失败: {e}")

    # 定时任务不立即执行，待调度器触发
    # 🔴 landing 任务**创建时不自动跑一次**：它是事件驱动的模板，缺 `handoff_events` /
    #    `snapshot_id` / `run_id` 时 `_read_landing` 会走第 3 档「读整张落地表」⇒
    #    点一次「创建并执行」就把历史全量提取一遍（又慢又烧模型）。需要一次性回填历史的
    #    场景，由用户在任务列表里显式「运行」（那一档语义仍保留）。
    schedule_type = task.exec_settings.get("schedule_type", "once")
    if not is_landing and (schedule_type == "once" or not schedule_type):
        if task.exec_settings.get("call_mode", "async") == "sync":
            await engine.run_task(t.id)
        else:
            asyncio.create_task(engine.run_task(t.id))

    logger.info(f"创建任务: name={body.get('name','')} id={t.id}")
    _log(request, "创建任务", body.get("name", ""))
    # `waiting_trigger` 让界面如实说「已创建，等采集源产生新行」而不是假装已经跑起来了
    return {"status": "ok", "id": t.id, "reused": False,
            **({"waiting_trigger": True} if is_landing else {})}


@router.delete("/tasks/{task_id}", dependencies=_GATE)
async def delete_task(task_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store(get_tenant(request)).delete_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="任务不存在")
    _log(request, "删除任务", task_id)
    return {"status": "deleted"}


@router.put("/tasks/{task_id}", dependencies=_GATE)
async def update_task(task_id: str, request: Request):
    """改名 / 改执行设置。**只认白名单里的键**（`PUT_EDITABLE_FIELDS`）。

    🔴 **未知键 ⇒ 400，且点名**（⛔ 不静默丢弃）：这个端点此前把 body 里**每个**键
    无条件 `setattr` 到 ORM 行 —— 含 `status` 与 `tenant_id`。前者把一条已终结的任务
    改回 `pending` 就能**重跑**（`claim_task` 的乐观锁前提正是 `WHERE status IN (...)`），
    后者等于**把任务迁到别的租户**。静默丢弃会让这类调用**看着成功、其实没生效**，
    与"把闸门交给不可信输入"是同一类问题；400 让它当场暴露。
    ⚠️ 白名单键集在 `extraction/store.py` —— 加字段只改那一处 + 补一条用例。
    """
    _require_role(request, "analyst")
    # ⚠️ 空体 / 数组 / 字符串一律 400（见 `_shared.read_json_object`）——
    # 此前是裸 `await request.json()`：**没带 body 的 PUT = 500**。
    body = await read_json_object(request)
    unknown = sorted(set(body) - PUT_EDITABLE_FIELDS)
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"不支持更新这些字段：{unknown}"
                   f"（本端点只接受 {sorted(PUT_EDITABLE_FIELDS)}）")
    _validate_target_datasource(request, body.get("exec_settings") or {})
    result = get_extraction_store(get_tenant(request)).update_task(
        task_id, body, allowed_fields=PUT_EDITABLE_FIELDS)
    if not result:
        raise HTTPException(status_code=404, detail="任务不存在")
    logger.info(f"更新任务: id={task_id[:12]} fields={list(body.keys())}")
    return {"status": "ok"}


# ═══════════════════════════════════════════════════════════
# 任务控制
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/pause", dependencies=_GATE)
async def pause_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine(get_tenant(request)).pause_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法暂停（任务可能不在运行中）")
    logger.info(f"暂停任务: id={task_id}")
    _log(request, "暂停任务", task_id)
    return {"status": "paused"}


# 🔴 不挂闸（D2 续跑入口）：恢复的是**已经存在**的任务行，不是新进入系统的工作。
# 执行层同样放行 —— 见 extraction/engine.py 的 _GATE_EXEMPT_ORIGINS。
@router.post("/tasks/{task_id}/resume")
async def resume_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine(get_tenant(request)).resume_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法继续（任务已完成或已取消则无法恢复）")
    logger.info(f"继续任务: id={task_id}")
    _log(request, "继续任务", task_id)
    return {"status": "resumed"}


@router.post("/tasks/{task_id}/cancel", dependencies=_GATE)
async def cancel_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine(get_tenant(request)).cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法取消")
    logger.info(f"取消任务: id={task_id}")
    _log(request, "取消任务", task_id)
    return {"status": "cancelled"}


# 🔴 不挂闸（D2）：失败重跑走 engine.retry_failed → _extract_one，从不调用 run_task，
# 本就在执行层闸门覆盖面外 —— 这正是 D2 想要的，HTTP 层别把它拉回来。
@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str, request: Request):
    """重试任务中的失败项。"""
    _require_role(request, "analyst")
    count = await get_extraction_engine(get_tenant(request)).retry_failed(task_id)
    logger.info(f"重试任务失败项: id={task_id[:12]} retried={count}")
    t = get_extraction_store(get_tenant(request)).get_task(task_id)
    _log(request, "任务运行", f"重跑任务: {t.name}" if t else f"重跑任务: id={task_id}")
    return {"status": "ok", "retried": count}


# ═══════════════════════════════════════════════════════════
# 定时调度管理
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/schedule/toggle", dependencies=_GATE)
async def toggle_schedule(task_id: str, request: Request):
    """启用/暂停定时调度。"""
    _require_role(request, "analyst")
    t = get_extraction_store(get_tenant(request)).get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    exec_s = t.exec_settings or {}
    current = exec_s.get("schedule_enabled", True)
    exec_s["schedule_enabled"] = not current
    get_extraction_store(get_tenant(request)).update_task(task_id, {"exec_settings": exec_s})
    logger.info(f"定时调度切换: id={task_id[:12]} enabled={not current}")
    return {"status": "ok", "schedule_enabled": not current}


@router.get("/tasks/{task_id}/schedule/next", dependencies=_GATE)
async def get_next_run(task_id: str, request: Request):
    """获取定时任务的下次执行时间。"""
    from ..extraction.scheduler import get_extraction_scheduler
    t = get_extraction_store(get_tenant(request)).get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    scheduler = get_extraction_scheduler(get_tenant(request))
    next_run = scheduler.calc_next_run(t)
    return {"task_id": task_id, "next_run": next_run}


# ═══════════════════════════════════════════════════════════
# 工具端点
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/_validate_dir", dependencies=_GATE)
async def validate_dir(request: Request):
    """校验服务器目录路径。"""
    _require_role(request, "analyst")
    body = await request.json()
    dir_path = body.get("dir_path", "").strip()
    pattern = body.get("file_pattern", "*")
    recursive = body.get("recursive", False)
    if not dir_path:
        return {"valid": False, "error": "路径为空"}
    from ..extraction.engine_sources import _resolve_server_dir
    try:
        p = _resolve_server_dir(dir_path)
    except ValueError as e:
        return {"valid": False, "error": str(e)}
    if not p.exists():
        return {"valid": False, "error": "目录不存在"}
    if not p.is_dir():
        return {"valid": False, "error": "不是目录"}
    files = list(p.rglob(pattern)) if recursive else list(p.glob(pattern))
    files = [f for f in files if f.is_file()][:100]
    return {"valid": True, "file_count": len(files), "sample": [str(f.relative_to(p))[:80] for f in files[:10]]}


def extraction_stats_overview(tenant_id: str) -> dict:
    """全局统计概览（`/stats/overview` 与全局大屏 BFF **共用这一份口径**）。

    ⛔ 别在 BFF 里另写一份统计：大屏与提取页上的「今日」必须是同一个数，
    两份实现迟早在空任务 / 跨天边界上分叉，而且不会有任何闸门发现。
    """
    store = get_extraction_store(tenant_id)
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


@router.get("/stats/overview", dependencies=_GATE)
async def extraction_stats(request: Request):
    """全局统计概览。同步存储读取走线程，别占事件循环（大屏会并发扇出）。"""
    return await asyncio.to_thread(extraction_stats_overview, get_tenant(request))


@router.post("/tasks/_validate_cron", dependencies=_GATE)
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


@router.get("/schedules", dependencies=_GATE)
async def list_scheduled_tasks(request: Request):
    """列出所有定时任务及其状态。"""
    from ..extraction.scheduler import get_extraction_scheduler
    store = get_extraction_store(get_tenant(request))
    tasks = store.list_tasks(limit=9999)
    scheduler = get_extraction_scheduler(get_tenant(request))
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


# SSE 实时进度
# ═══════════════════════════════════════════════════════════

# 🔴 不挂闸（D2）：本端点**只读**（build_sse_event_stream 不做任何写入），
# 但它是「已进入系统的工作」的唯一观察窗：用户先 `POST /tasks/{id}/resume`
# 放行一个排队的任务，任务随即进入 running；此刻闸门若拦掉这条 GET，
# 用户就看不见自己刚放行的任务 —— 正是 D2 要避免的。
# 设计稿 §6.4 的例外清单只写了 retry/resume 两个，**漏了这条**。
@router.get("/tasks/{task_id}/progress")
async def task_progress_stream(task_id: str, request: Request):
    """SSE 实时推送任务执行进度。"""
    store = get_extraction_store(get_tenant(request))
    engine = get_extraction_engine(get_tenant(request))
    return sse_response(
        build_sse_event_stream(store, task_id, engine, missing_msg="任务不存在")
    )


# ═══════════════════════════════════════════════════════════
# 日志查询
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/logs", dependencies=_GATE)
async def get_task_logs(
    request: Request,
    task_id: str,
    level: str = Query(""),
    search: str = Query(""),
    offset: int = Query(0), limit: int = Query(100),
):
    """查询任务执行日志（支持筛选和分页）。"""
    t = get_extraction_store(get_tenant(request)).get_task(task_id)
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
