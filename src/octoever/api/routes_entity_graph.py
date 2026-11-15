"""研判图谱（实体关系检索 v0.3）的 HTTP 入口。

一个端点：`POST /api/v1/entity-graph/query`，SSE 流。

## 这一层只做三件事

1. **夹预算**：`depth` / `steps` 夹到 `[1, max_*]`，被夹过就在 `query_started` 里回
   `clamped`（⛔ 静默拒绝、⛔ 报错）；
2. **建 schema 白名单**：表结构在这里取一次，交给 `SchemaSnapshot`（**已裁列级权限**）；
3. **推流**：把 `runner.run_entity_graph` 的事件包成 SSE（沿用 `_shared.sse_response`）。

⛔ 本层不写 SQL、不过滤、不合并图 —— 那些都在 `entity_graph/` 里，且都有单测。

## 模块门

挂在「智能调度」（`require_module("agent")`）：研判图谱的用户动作发生在智能调度里，
关掉该模块时它必须一起消失（与 `/api/v1/reports`、`/api/v1/maps` 同一道门）。
⚠️ 这也意味着 `MODULE_ROUTES` / `MODULE_GATE_FLOOR` 要同步（`cost/store.py` 与
`tests/test_module_routes_coverage.py`）。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..config import settings
from ..entity_graph import custom_vocab, vocab
from ..entity_graph.gates import SchemaSnapshot
from ..entity_graph.runner import (
    PARALLEL_HARD_CAP,
    RunnerContext,
    run_entity_graph,
)
from ..utils.module_gate import require_module
from ._shared import sse_response
from .deps import get_connector, get_executor, get_tenant, get_validator

logger = logging.getLogger(__name__)

#: ⚠️ 聚合器已带 `/api/v1` 前缀（`routes.py`）⇒ 这里只写业务前缀。
router = APIRouter(prefix="/entity-graph", tags=["entity-graph"])

_GATE = [Depends(require_module("agent"))]


def _json_default(o: Any) -> Any:
    """SSE 帧的兜底编码器。

    🔴 取数结果里**本来就有** `Decimal`（MySQL `DECIMAL`）、`date/datetime`（日期列）、
    `timedelta`（`TIME` 列）与 `bytes` —— 它们会同时出现在 `step_result.rows` 和
    `done.graph` 的节点/边属性里。stdlib `json.dumps` 一个都编不了，**整条流会在这里断**
    （实测：`TypeError: Object of type Decimal is not JSON serializable`，前端只看到
    一个 `model_error`，像是模型挂了）。

    转换口径与 NL2SQL 结果出口（`api/pipeline.py:1584-1594`）**逐档一致**，别另立一套：
    `Decimal → float`、日期 → ISO、`bytes → utf-8`。`timedelta` 走 `str()`（"0:01:23"
    比总秒数更像人话；它只用于展示，不参与计算）。
    """
    if isinstance(o, (bytes, bytearray)):
        return o.decode("utf-8", errors="replace")
    if isinstance(o, (datetime, date, time)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, timedelta):
        return str(o)
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def _sse_frame(event: dict) -> str:
    """一条 SSE 帧。**所有**出口都走这里，⛔ 别再直接 `json.dumps`（漏一次就断流）。"""
    return f"data: {json.dumps(event, ensure_ascii=False, default=_json_default)}\n\n"


class SeedNode(BaseModel):
    """起始实体。`id` 是**原始值**（号码/账号/姓名），归一化在服务端做。"""

    type: str = Field(..., max_length=32)
    id: str = Field(..., max_length=200)
    label: str | None = Field(default=None, max_length=200)


class EntityGraphRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    seeds: list[SeedNode] = Field(default_factory=list, max_length=20)
    #: 不传 ⇒ 用平台配置的默认值；超上限 ⇒ 夹到上限并回 `clamped`
    depth: int | None = None
    steps: int | None = None
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None


def _clamp(value: Any, default: int, maximum: int, minimum: int = 1) -> tuple[int, bool]:
    """夹到 `[minimum, maximum]`；返回 `(值, 是否被夹过)`。"""
    clamped = False
    if value is None:
        value = default
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = default
        clamped = True
    if value > maximum:
        value, clamped = maximum, True
    if value < minimum:
        value, clamped = minimum, True
    return value, clamped


def _budgets(req: EntityGraphRequest) -> tuple[int, int, dict]:
    """两个预算的最终值 + 被夹的痕迹。`default > max` 时**以 max 为准**。"""
    max_depth = max(1, int(getattr(settings, "entity_graph_max_depth", 5)))
    max_steps = max(1, int(getattr(settings, "entity_graph_max_steps", 20)))
    default_depth = min(int(getattr(settings, "entity_graph_default_depth", 2)), max_depth)
    default_steps = min(int(getattr(settings, "entity_graph_default_steps", 8)), max_steps)
    depth, d_clamped = _clamp(req.depth, default_depth, max_depth)
    steps, s_clamped = _clamp(req.steps, default_steps, max_steps)
    return depth, steps, {"depth": d_clamped, "steps": s_clamped}


def _limits() -> tuple[int, int, int]:
    """P1 的三个成本旋钮：Top-K 只进提示词；custom 上限进结果图；并行步上有硬上限。"""
    top_k = max(1, int(getattr(settings, "entity_graph_top_k", 10)))
    max_custom = max(0, int(getattr(settings, "entity_graph_max_custom_edges", 20)))
    # 0 = 关；平台配置再高也夹到 `PARALLEL_HARD_CAP` —— 提示词与线程上界同一个数。
    max_parallel = min(PARALLEL_HARD_CAP, max(
        0, int(getattr(settings, "entity_graph_max_parallel_steps", 0))))
    return top_k, max_custom, max_parallel


def _relations(tenant_id: str) -> list[dict]:
    """语义层已知的表关联（只读）。

    🔴 这是「类型字典接线」：`case_info.case_type → case_type_dict.type_code` 这类
    码表 JOIN 从列名猜不出来，不提示模型就永远聚不出类型口径。
    ⚠️ 可见性不在本函数判：裁剪要跟着 `SchemaSnapshot`（ACL 后的表/列）走，
    交给 `prompt.relations_block` 过滤；这里只负责取数。
    ⚠️ 读不到（元库抖动 / 空间没装语义包）⇒ 空列表 + warning，⛔ 不拖垮研判。
    """
    try:
        from ..semantic.store import get_semantic_store

        store = get_semantic_store(tenant_id)
        store.ensure_loaded()
        return [{"from_col": r.from_col, "to_col": r.to_col,
                 "description": r.description} for r in store.relations]
    except Exception as e:  # noqa: BLE001 —— 语义层的可用性不该决定研判能不能跑
        logger.warning("研判图谱：读取语义层表关联失败，本次不注入 JOIN 提示: %s", e)
        return []


def _normalize_seeds(seeds: list[SeedNode]) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for seed in seeds:
        nt = vocab.node_type(seed.type)
        if nt is None:
            raise HTTPException(
                status_code=400,
                detail=f"未知实体类型「{seed.type}」（可用：{'/'.join(sorted(vocab.NODE_KEYS))}）")
        node_id = vocab.make_node_id(nt.key, seed.id)
        if node_id is None:
            raise HTTPException(status_code=400, detail=f"实体「{seed.id}」归一化后为空")
        if node_id in seen:
            continue
        seen.add(node_id)
        out.append({"id": node_id, "type": nt.key,
                    "label": (seed.label or seed.id).strip() or seed.id})
    return out


def _snapshot(connector: Any, *, tenant_id: str, role: str,
              datasource_id: str, db_name: str, db_names: list[str]) -> SchemaSnapshot:
    """取一次表结构建白名单。**整体失败 ⇒ 降级**（⛔ 拿空集当「所有表都不存在」）。"""
    try:
        tables = (connector.get_multi_db_tables_info(db_names) if db_names
                  else connector.get_all_tables_info())
        try:
            failures = connector.schema_failures(db_names or None)
        except Exception:  # noqa: BLE001 —— 失败清单取不到就按「没有未知表」走
            failures = []
        return SchemaSnapshot.from_tables(
            tables, tenant_id=tenant_id, role=role, datasource_id=datasource_id,
            db_name=db_name, unknown_tables=failures)
    except Exception as e:  # noqa: BLE001
        logger.warning("研判图谱：读取表结构失败，本次降级（不判表/列）: %s", e)
        return SchemaSnapshot(degraded={"reason": "schema_unavailable",
                                        "tables": [], "error": str(e)[:200]})


@router.post("/query", dependencies=_GATE)
async def entity_graph_query(req: EntityGraphRequest, request: Request):
    """跑一次研判，SSE 推送：`query_started / step_* / graph_delta / done`。"""
    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")
    role = request.scope.get("role", "")
    datasource_id = req.datasource_id or ""
    db_name = req.db_name or ""
    db_names = list(req.db_names or [])
    seeds = _normalize_seeds(req.seeds)
    depth, steps, clamped = _budgets(req)
    top_k, max_custom, max_parallel = _limits()
    request_id = uuid.uuid4().hex[:8]

    try:
        connector = get_connector(tenant_id, datasource_id, db_name, db_names or None)
        executor = get_executor(tenant_id, datasource_id, db_name, db_names or None)
        dialect = connector._get_dialect_name()
    except Exception as e:
        logger.exception("[%s] 研判图谱：数据源初始化失败", request_id)
        raise HTTPException(status_code=503, detail="数据源不可用，请检查连接配置") from e

    schema = _snapshot(connector, tenant_id=tenant_id, role=role,
                       datasource_id=datasource_id, db_name=db_name, db_names=db_names)
    relations = _relations(tenant_id)
    validator = get_validator(dialect=(dialect or None))
    client_ip = request.client.host if request.client else ""

    async def event_stream():
        disconnected = {"v": False}
        # 🔴 平台追加的关系词表**按请求**装载（ContextVar）：提示词、图例、合并规则
        #    三处都读同一份。⚠️ 必须在 `run_entity_graph` 之前 set，finally 复位。
        extra_token = vocab.set_extra(custom_vocab.load_edges())
        ctx = RunnerContext(
            tenant_id=tenant_id, username=username, role=role,
            datasource_id=datasource_id, db_name=db_name, db_names=db_names,
            dialect=dialect, schema=schema, validator=validator, executor=executor,
            question=req.question, seeds=seeds, depth=depth, steps=steps,
            top_k=top_k, max_custom_edges=max_custom,
            max_parallel_steps=max_parallel, relations=relations,
            audit_ip=client_ip, request_id=request_id,
            cancel=lambda: disconnected["v"],
        )
        agen = run_entity_graph(ctx)
        try:
            async for event in agen:
                if not disconnected["v"]:
                    try:
                        disconnected["v"] = await request.is_disconnected()
                    except Exception:  # noqa: BLE001 —— 拿不到就当没断
                        disconnected["v"] = False
                if not disconnected["v"]:
                    if event.get("event") == "query_started":
                        event["data"]["clamped"] = clamped
                    yield _sse_frame(event)
                # 断开后继续消费（不再推），让 runner 在下一轮感知 cancel 并收口
        except Exception:
            logger.exception("[%s] 研判图谱：流中断", request_id)
            payload = {"event": "done", "data": {
                "termination": {"reason": "model_error", "message": "服务端异常，请稍后重试"},
                "stats": {}, "graph": {}, "steps": []}}
            yield _sse_frame(payload)
        finally:
            await agen.aclose()
            vocab.reset_extra(extra_token)

    return sse_response(event_stream())
