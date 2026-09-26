"""任务链 API —— 链任务 CRUD + DAG 策略 + 进度 + 结果（独立于 extraction 路由）。"""

from __future__ import annotations

import asyncio
import logging
import time as _time

from fastapi import APIRouter, HTTPException, Query, Request

from ..chain.store import (
    CHAIN_RESULT_EDITABLE_FIELDS,
    CHAIN_TASK_EDITABLE_FIELDS,
    ChainTask,
    DAGPolicy,
    get_chain_store,
    _now,
)
from ..extraction.engine import get_extraction_engine
from ._shared import (
    build_sse_event_stream,
    export_results,
    read_json_object,
    save_results_to_db,
    sse_response,
)
from .routes_extraction_utils import _require_role, _log, get_tenant

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chains", tags=["chains"])


# ═══════════════════════════════════════════════════════════
# 链任务 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("")
async def list_chain_tasks(
    request: Request,
    status: str = Query(""),
    search: str = Query(""),
    policy_id: str = Query(""),
    days: int = Query(90),
    offset: int = Query(0),
    limit: int = Query(50),
):
    store = get_chain_store(get_tenant(request))
    tasks = store.list_tasks(
        status=status, search=search, policy_id=policy_id,
        days=days, offset=offset, limit=limit,
    )
    total_all = store.list_tasks(
        status=status, search=search, policy_id=policy_id,
        days=days, offset=0, limit=0,
    )
    total = len(total_all)
    return {
        "tasks": [_serialize_task(t, store) for t in tasks],
        "total": total,
    }


# ═══════════════════════════════════════════════════════════
# DAG 策略 CRUD（必须在 /{task_id} 之前，避免 /flows 被 /{task_id} 捕获）
# ═══════════════════════════════════════════════════════════

@router.get("/flows")
async def list_dag_policies(request: Request, type: str = Query("")):
    """列出所有 DAG 编排策略。"""
    return {"policies": [_serialize_policy(p) for p in get_chain_store(get_tenant(request)).list_policies()]}


@router.post("/flows")
async def create_dag_policy(request: Request):
    """创建 DAG 编排策略。"""
    _require_role(request, "analyst")
    body = await request.json()
    p = DAGPolicy(
        name=body.get("name", ""),
        config=body.get("config", {}),
        scope_type=body.get("scope_type", "all"),
        scope_ids=body.get("scope_ids", []),
        sort_order=body.get("sort_order", 0),
    )
    if not p.name:
        raise HTTPException(status_code=400, detail="策略名称不能为空")
    p = get_chain_store(get_tenant(request)).create_policy(p)
    logger.info(f"创建DAG策略: name={p.name} id={p.id[:12]}")
    _log(request, "创建DAG策略", p.name)
    return _serialize_policy(p)


@router.put("/flows/{policy_id}")
async def update_dag_policy(policy_id: str, request: Request):
    """更新 DAG 编排策略。"""
    _require_role(request, "analyst")
    body = await request.json()
    result = get_chain_store(get_tenant(request)).update_policy(policy_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="策略不存在")
    logger.info(f"更新DAG策略: id={policy_id[:12]} fields={list(body.keys())}")
    return _serialize_policy(result)


@router.delete("/flows/{policy_id}")
async def delete_dag_policy(policy_id: str, request: Request):
    """删除 DAG 编排策略。"""
    _require_role(request, "admin")
    ok = get_chain_store(get_tenant(request)).delete_policy(policy_id)
    if not ok:
        raise HTTPException(status_code=404, detail="策略不存在")
    logger.info(f"删除DAG策略: id={policy_id[:12]}")
    _log(request, "删除DAG策略", policy_id)
    return {"status": "deleted"}


# ═══════════════════════════════════════════════════════════
# DAG AI 分析（必须在 /{task_id} 之前）
# ═══════════════════════════════════════════════════════════

_NODE_LABELS = {
    "start": "数据起始（唯一入口，读取数据源）",
    "task": "LLM提取（调用模型做结构化提取）",
    "retry": "失败重试（仅重跑上游失败的项）",
    "condition": "条件分流（按置信度/状态路由True/False分支）",
    "vote": "模型投票（多路并行结果择优）",
    "merge": "分支合并（多分支数据汇聚去重）",
    "end": "数据落库（最终结果持久化）",
    "split": "数据分流（复制数据到所有下游）",
    "http": "HTTP调用（外部API请求）",
    "transform": "模板转换（字段映射/格式转换）",
}


@router.post("/dag/summarize")
async def dag_summarize(request: Request):
    """AI 分析 DAG 链路，生成自然语言描述。"""
    _require_role(request, "analyst")
    body = await request.json()
    nodes = body.get("nodes", [])
    edges = body.get("edges", [])
    if not nodes:
        return {"status": "failed", "error": "无节点数据"}

    node_lines = []
    for n in nodes:
        t = n.get("type", "?")
        label = _NODE_LABELS.get(t, t)
        extras = []
        if t in ("task", "retry"):
            if n.get("config_id"):
                extras.append(f"提取配置={n['config_id'][:12]}")
            else:
                extras.append("使用任务默认配置")
            if n.get("model_id"):
                extras.append(f"指定模型={n['model_id'][:12]}")
        if t == "condition":
            extras.append(f"字段={n.get('cond_field','confidence')} {n.get('cond_op','<')} {n.get('cond_value','80')}")
        if t == "vote":
            extras.append(f"策略={n.get('vote_strategy','highest_confidence')}")
        if t == "merge":
            extras.append(f"策略={n.get('merge_strategy','union')}")
        extra = " · ".join(extras) if extras else ""
        node_lines.append(f"- {t}: {label} {('['+extra+']') if extra else ''}")

    edge_lines = []
    for e in (edges or []):
        port = e.get("port", "")
        label = ""
        if port == "true":
            label = " (True分支)"
        elif port == "false":
            label = " (False分支)"
        edge_lines.append(f"  {e.get('from','')[:8]} → {e.get('to','')[:8]}{label}")

    prompt = f"""你是 DAG 流水线分析专家。以下是十种节点定义：
- 数据起始(start)：唯一入口，读取任务数据源
- LLM提取(task)：调用模型提取结构化字段
- 失败重试(retry)：仅重跑上游失败项
- 条件分流(condition)：按规则分流 True/False 两路
- 模型投票(vote)：多路并行结果择优
- 分支合并(merge)：多分支汇聚去重
- 数据落库(end)：结果持久化
- 数据分流(split)：复制数据到所有下游
- HTTP调用(http)：外部API请求
- 模板转换(transform)：字段映射/格式转换

用户 DAG（{len(nodes)}节点 {len(edges)}连线）：
{chr(10).join(node_lines)}

连线：
{chr(10).join(edge_lines) if edge_lines else '  无连线'}

请分析并输出（简洁，禁止客套话，直接说事）：

1. 流程概述：一句话说清链路从哪开始、经哪些节点、到哪结束
2. 关键配置：有自定义配置的节点标注出来，说明自定义了什么
3. 问题诊断（无问题则跳过）：
   - 未连接端口的节点
   - Condition 未同时连 True/False
   - 无 End 节点
   - 孤立节点
   - 任务节点未指定提取配置
4. 优化建议（无则跳过）：如冗余步骤、可合并节点、建议加 vote/merge 等

直接输出，禁止「好的」、「以下是分析」等开头语："""

    try:
        from ..interpreter import _get_light_llm
        from langchain_core.messages import HumanMessage

        from ..config import settings
        logger.info(f"DAG总结请求: nodes={len(nodes)} edges={len(edges)} prompt_len={len(prompt)} model={settings.light_model}")
        llm = _get_light_llm("dag-summary")
        t0 = _time.perf_counter()
        response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content=prompt)]), timeout=90)
        elapsed = round((_time.perf_counter() - t0) * 1000, 1)
        content = response.content if hasattr(response, "content") else str(response)
        logger.info(f"DAG总结成功: {elapsed}ms preview={content[:80]}")
        return {"status": "success", "summary": content.strip(), "duration_ms": elapsed}
    except Exception as e:
        logger.warning(f"DAG总结失败: {type(e).__name__}: {e}", exc_info=True)
        return {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}"}


@router.get("/{task_id}")
async def get_chain_task(task_id: str, request: Request):
    t = get_chain_store(get_tenant(request)).get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务链不存在")
    return _serialize_task_detail(t)


@router.post("")
async def create_chain_task(request: Request):
    _require_role(request, "analyst")
    body = await request.json()

    task = ChainTask(
        name=body.get("name", ""),
        config_id=body.get("config_id", ""),
        model_id=body.get("model_id", ""),
        source=body.get("source", {}),
        exec_settings=body.get("exec_settings", {}),
        policy_id=body.get("exec_settings", {}).get("policy_id", ""),
        created_by=request.scope.get("username", ""),
    )
    if not task.name:
        raise HTTPException(status_code=400, detail="任务名称不能为空")
    if not task.policy_id:
        raise HTTPException(status_code=400, detail="任务链必须绑定 DAG 策略 (policy_id)")

    t = get_chain_store(get_tenant(request)).create_task(task)

    # 快速估算数据源条目数
    try:
        engine = get_extraction_engine(get_tenant(request))
        estimated = await engine._count_source(t)
        logger.info(f"链任务创建: 预估条目数={estimated} source={t.source.get('type')}")
        if estimated > 0:
            t.total_count = estimated
            t.pending_count = estimated
            get_chain_store(get_tenant(request)).update_task(t.id, {"total_count": estimated, "pending_count": estimated})
    except Exception as e:
        logger.warning(f"链任务预估条目数失败: {e}")

    # 立即异步执行
    schedule_type = task.exec_settings.get("schedule_type", "once")
    if schedule_type == "once" or not schedule_type:
        engine = get_extraction_engine(get_tenant(request))
        asyncio.create_task(engine.run_task(t.id))

    logger.info(f"创建链任务: name={task.name} id={t.id}")
    _log(request, "创建任务链", task.name)
    return {"status": "ok", "id": t.id}


@router.put("/{task_id}")
async def update_chain_task(task_id: str, request: Request):
    """改名 / 改执行设置。**只认白名单里的键**（`CHAIN_TASK_EDITABLE_FIELDS`）。

    🔴 此前这里是 `body = await request.json()` 原样转给 store ⇒ `status` / `tenant_id` /
    `cursor` 都能写（改 `status` 能重跑已终结的链、改 `tenant_id` 能把链迁租户）。
    与 `PUT /api/v1/extraction/tasks/{id}`（`routes_extraction_task.py`）逐字同构。
    """
    _require_role(request, "analyst")
    # ⚠️ 空体 / 数组 / 字符串一律 400（见 `_shared.read_json_object`）——
    # 裸 `await request.json()` 在这些形状下会抛 500 / 把键集算错。
    body = await read_json_object(request)
    unknown = sorted(set(body) - CHAIN_TASK_EDITABLE_FIELDS)
    if unknown:
        raise HTTPException(status_code=400,
                            detail=f"不支持更新这些字段：{unknown}"
                                   f"（本端点只接受 {sorted(CHAIN_TASK_EDITABLE_FIELDS)}）")
    # ⚠️ 白名单检查必须排在 404 之前：先探存在性会把"这个键能不能改"这个问题
    # 变成一个 404，调用方无法区分"任务不存在"和"字段不允许"。
    result = get_chain_store(get_tenant(request)).update_task(
        task_id, body, allowed_fields=CHAIN_TASK_EDITABLE_FIELDS)
    if not result:
        raise HTTPException(status_code=404, detail="任务链不存在")
    logger.info(f"更新链任务: id={task_id[:12]} fields={list(body.keys())}")
    return {"status": "ok"}


@router.delete("/{task_id}")
async def delete_chain_task(task_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_chain_store(get_tenant(request)).delete_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="任务链不存在")
    logger.info(f"删除链任务: id={task_id[:12]}")
    _log(request, "删除任务链", task_id)
    return {"status": "deleted"}


# ═══════════════════════════════════════════════════════════
# 链任务控制（复用提取引擎）
# ═══════════════════════════════════════════════════════════

@router.post("/{task_id}/pause")
async def pause_chain_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine(get_tenant(request)).pause_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法暂停（任务可能不在运行中）")
    _log(request, "暂停任务链", task_id)
    return {"status": "paused"}


@router.post("/{task_id}/resume")
async def resume_chain_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine(get_tenant(request)).resume_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法继续")
    _log(request, "继续任务链", task_id)
    return {"status": "resumed"}


@router.post("/{task_id}/cancel")
async def cancel_chain_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine(get_tenant(request)).cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法取消")
    _log(request, "取消任务链", task_id)
    return {"status": "cancelled"}


@router.post("/{task_id}/retry")
async def retry_chain_task(task_id: str, request: Request):
    """重试任务链中的失败项。"""
    _require_role(request, "analyst")
    count = await get_extraction_engine(get_tenant(request)).retry_failed(task_id)
    logger.info(f"重试链任务失败项: id={task_id[:12]} retried={count}")
    t = get_chain_store(get_tenant(request)).get_task(task_id)
    _log(request, "任务链运行", f"重跑任务链: {t.name}" if t else f"重跑任务链: id={task_id}")
    return {"status": "ok", "retried": count}


# ═══════════════════════════════════════════════════════════
# SSE 实时进度
# ═══════════════════════════════════════════════════════════

@router.get("/{task_id}/progress")
async def chain_task_progress_stream(task_id: str, request: Request):
    """SSE 实时推送任务链执行进度。"""
    store = get_chain_store(get_tenant(request))
    engine = get_extraction_engine(get_tenant(request))
    return sse_response(
        build_sse_event_stream(store, task_id, engine, missing_msg="任务链不存在")
    )


# ═══════════════════════════════════════════════════════════
# 日志
# ═══════════════════════════════════════════════════════════

@router.get("/{task_id}/logs")
async def get_chain_task_logs(
    task_id: str,
    request: Request,
    level: str = Query(""),
    search: str = Query(""),
    offset: int = Query(0),
    limit: int = Query(100),
):
    t = get_chain_store(get_tenant(request)).get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务链不存在")
    logs = t.logs or []
    if level:
        logs = [entry for entry in logs if entry.get("level") == level]
    if search:
        q = search.lower()
        logs = [entry for entry in logs if q in entry.get("msg", "").lower()]
    total = len(logs)
    logs = logs[offset:offset + limit]
    return {"total": total, "logs": logs}


# ═══════════════════════════════════════════════════════════
# 结果管理
# ═══════════════════════════════════════════════════════════

@router.get("/{task_id}/results")
async def list_chain_results(
    task_id: str,
    request: Request,
    status: str = Query(""),
    offset: int = Query(0),
    limit: int = Query(50),
):
    store = get_chain_store(get_tenant(request))
    results = store.get_results(task_id, status=status, offset=offset, limit=limit)
    all_results = store.get_results(task_id, status=status, limit=999999)
    total = len(all_results)
    return {"results": results, "total": total}


@router.get("/{task_id}/results/{result_id}")
async def get_chain_result(task_id: str, result_id: str, request: Request):
    r = get_chain_store(get_tenant(request)).get_result(task_id, result_id)
    if not r:
        raise HTTPException(status_code=404, detail="结果不存在")
    return r


@router.post("/{task_id}/results/{result_id}")
async def update_chain_result(task_id: str, result_id: str, request: Request):
    """手动修正单条结果。**只认白名单里的键**（`CHAIN_RESULT_EDITABLE_FIELDS`）。

    与 `POST /api/v1/extraction/tasks/{id}/results/{rid}` 逐字同构；`status` 在结果侧
    **是正当要写的**（修正完要把该条标成 success），名单外的 `id` / `task_id` /
    `tenant_id` 能改写主键与归属。
    """
    _require_role(request, "analyst")
    body = await read_json_object(request)
    unknown = sorted(set(body) - CHAIN_RESULT_EDITABLE_FIELDS)
    if unknown:
        raise HTTPException(status_code=400,
                            detail=f"不支持更新这些字段：{unknown}"
                                   f"（本端点只接受 {sorted(CHAIN_RESULT_EDITABLE_FIELDS)}）")
    ok = get_chain_store(get_tenant(request)).update_result(
        task_id, result_id, body, allowed_fields=CHAIN_RESULT_EDITABLE_FIELDS)
    if not ok:
        raise HTTPException(status_code=404, detail="结果不存在")
    _log(request, "编辑链结果", f"task={task_id} result={result_id}")
    return {"status": "ok"}


@router.get("/{task_id}/stats")
async def chain_result_stats(task_id: str, request: Request):
    return get_chain_store(get_tenant(request)).get_result_stats(task_id)


# ═══════════════════════════════════════════════════════════
# 落库
# ═══════════════════════════════════════════════════════════

@router.post("/{task_id}/save")
async def save_chain_results_to_db(task_id: str, request: Request):
    """将链任务结果写入数据库（批量）。"""
    _require_role(request, "analyst")
    body = await request.json()
    result_ids = body.get("result_ids", [])
    return await save_results_to_db(
        get_chain_store(get_tenant(request)), task_id, result_ids, request,
        missing_msg="任务链不存在",
        not_found_msg="未找到选中结果",
        log_prefix="落库(链)",
    )


# ═══════════════════════════════════════════════════════════
# 结果导出
# ═══════════════════════════════════════════════════════════

@router.post("/{task_id}/export")
async def export_chain_results(task_id: str, request: Request):
    """导出链任务结果。"""
    body = await request.json()
    fmt = body.get("format", "json")
    return export_results(get_chain_store(get_tenant(request)), task_id, fmt, xlsx_sheet_title="链任务结果")


# ═══════════════════════════════════════════════════════════
# 序列化辅助
# ═══════════════════════════════════════════════════════════

def _serialize_task(t, store=None) -> dict:
    """链任务 → API 摘要 dict。"""
    result = {
        "id": t.id, "name": t.name, "config_id": t.config_id,
        "model_id": t.model_id, "source": t.source,
        "status": t.status, "total_count": t.total_count,
        "success_count": t.success_count, "failed_count": t.failed_count,
        "pending_count": t.pending_count, "progress_pct": t.progress_pct,
        "started_at": t.started_at, "finished_at": t.finished_at,
        "total_duration_ms": t.total_duration_ms,
        "avg_duration_ms": t.avg_duration_ms,
        "schedule_type": t.exec_settings.get("schedule_type", "once") if t.exec_settings else "once",
        "error": t.error,
        "failure_items": (t.failure_items or [])[:10],
        "exec_settings": t.exec_settings,
        "saved_count": sum(1 for r in store.get_results(t.id, limit=99999) if r.get("saved_to_db")),
        "created_at": t.created_at, "created_by": t.created_by,
        "actual_concurrency": t.actual_concurrency,
    }
    return result


def _serialize_task_detail(t) -> dict:
    """链任务 → API 详情 dict。"""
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


def _serialize_policy(p) -> dict:
    return {
        "id": p.id, "name": p.name, "enabled": p.enabled,
        "policy_type": p.policy_type, "scope_type": p.scope_type,
        "scope_ids": p.scope_ids, "config": p.config,
        "sort_order": p.sort_order, "version": p.version,
        "created_at": p.created_at, "updated_at": p.updated_at,
    }
