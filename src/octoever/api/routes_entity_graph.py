"""研判图谱（实体关系检索 v0.3）的 HTTP 入口。

一个端点：`POST /api/v1/entity-graph/query`，SSE 流。

## 这一层只做三件事

1. **夹预算**：`depth` / `steps` 夹到 `[1, max_*]`，被夹过就在 `query_started` 里回
   `clamped`（⛔ 静默拒绝、⛔ 报错）；
2. **建 schema 白名单**：表结构在这里取一次，交给 `SchemaSnapshot`（**已裁列级权限**）；
3. **推流**：把 `runner.run_entity_graph` 的事件包成 SSE（沿用 `_shared.sse_response`）。

⛔ 本层不写 SQL、不过滤、不合并图 —— 那些都在 `entity_graph/` 里，且都有单测。

## 模块门

`/api/v1/entity-graph` 是**共享面**：智能调度与研判壳都用它。
闸门 = `require_any_module("agent", "investigation")`（与 `/reports`、`/maps` 同一道门）。
⚠️ 归属声明在 `cost/store.py::SHARED_MODULE_ROUTES`；改前缀要同步
`tests/test_module_routes_coverage.py`。
"""

from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..entity_graph import doctor, evidence, resolve, session, vocab
from ..entity_graph.runner import RunnerContext
from ..entity_graph.serde import json_default
from ..utils.module_gate import require_any_module
from ._shared import sse_response
from .deps import get_connector, get_executor, get_tenant, get_validator

logger = logging.getLogger(__name__)

#: ⚠️ 聚合器已带 `/api/v1` 前缀（`routes.py`）⇒ 这里只写业务前缀。
router = APIRouter(prefix="/entity-graph", tags=["entity-graph"])

_GATE = [Depends(require_any_module("agent", "investigation"))]


def _require_case_knowledge(request: Request) -> None:
    """S8 总开关（默认关）：关闭态不开新面 ⇒ 端点 404，前端据此不显示入口。"""
    from ..entity_graph import case_knowledge as CK

    if not CK.switch(get_tenant(request)):
        raise HTTPException(status_code=404, detail="案例知识未启用")


_KGATE = [*_GATE, Depends(_require_case_knowledge)]


def _sse_frame(event: dict) -> str:
    """一条 SSE 帧。**所有**出口都走这里，⛔ 别再直接 `json.dumps`（漏一次就断流）。"""
    return f"data: {json.dumps(event, ensure_ascii=False, default=json_default)}\n\n"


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
    #: 提问时选的时间范围（`YYYY-MM-DD`，空 = 不限）。⛔ 不是「画完再筛」：
    #: 它进提示词，约束模型写 SQL 的时间条件；结果图只按它**变暗**窗外边。
    time_from: str | None = Field(default=None, max_length=32)
    time_to: str | None = Field(default=None, max_length=32)
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None


@router.post("/query", dependencies=_GATE)
async def entity_graph_query(req: EntityGraphRequest, request: Request):
    """跑一次研判，SSE 推送：`query_started / step_* / graph_delta / done`。"""
    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")
    role = request.scope.get("role", "")
    datasource_id = req.datasource_id or ""
    db_name = req.db_name or ""
    db_names = list(req.db_names or [])
    # 领域包（节点/关系词表）一场请求只解析一次，种子校验与提示词共用同一份。
    pack = session.pack_for(tenant_id)
    try:
        seeds = session.normalize_seeds(
            [s.model_dump() if hasattr(s, "model_dump") else dict(s) for s in req.seeds],
            pack)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    depth, steps, clamped = session.budgets(req.depth, req.steps)
    # 时间范围写错 ⇒ 400（⛔ 静默忽略：界面会以为按时间段查过了）。
    try:
        time_from, time_to = session.time_range(req.time_from, req.time_to)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    top_k, max_custom, max_parallel = session.limits()
    request_id = uuid.uuid4().hex[:8]

    try:
        connector = get_connector(tenant_id, datasource_id, db_name, db_names or None)
        executor = get_executor(tenant_id, datasource_id, db_name, db_names or None)
        dialect = connector._get_dialect_name()
    except Exception as e:
        logger.exception("[%s] 研判图谱：数据源初始化失败", request_id)
        raise HTTPException(status_code=503, detail="数据源不可用，请检查连接配置") from e

    schema = session.snapshot(connector, tenant_id=tenant_id, role=role,
                              datasource_id=datasource_id, db_name=db_name,
                              db_names=db_names)
    relations = session.relations(tenant_id)
    validator = get_validator(dialect=(dialect or None))
    client_ip = request.client.host if request.client else ""

    async def event_stream():
        disconnected = {"v": False}
        # 关系词表的装载 / 复位在 `session.iter_events` 里（与 agent 工具共用一份）。
        ctx = RunnerContext(
            tenant_id=tenant_id, username=username, role=role,
            datasource_id=datasource_id, db_name=db_name, db_names=db_names,
            dialect=dialect, schema=schema, validator=validator, executor=executor,
            question=req.question, seeds=seeds, depth=depth, steps=steps,
            time_from=time_from, time_to=time_to,
            top_k=top_k, max_custom_edges=max_custom,
            max_parallel_steps=max_parallel, relations=relations,
            # 提示词版本每次请求读一次（热键）；未知值回落 v1。
            prompt_version=session.prompt_version(),
            audit_ip=client_ip, request_id=request_id,
            cancel=lambda: disconnected["v"],
        )
        agen = session.iter_events(ctx, pack)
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

    return sse_response(event_stream())


@router.get("/legend", dependencies=_GATE)
def entity_graph_legend(request: Request):
    """起始实体类型 / 关系 kind 的图例（**开屏就要有**）。

    🔴 图例的唯一真值仍是 `vocab.legend()`；这里只是让它**不必等一次运行** ——
    早先只有 `query_started` 带图例，于是「起始实体」的类型下拉在第一次跑完之前
    是空的（界面写着"可空"，实际是"没有可选项"），且 ⛔ 不报错。
    与 `query` 同一口径：先按**本空间生效的领域包**切词表，再取；⛔ 各取各的。
    """
    tenant_id = get_tenant(request)
    token = vocab.set_pack(session.pack_for(tenant_id))
    try:
        return vocab.legend()
    finally:
        vocab.reset_pack(token)


@router.get("/pack", dependencies=_GATE)
def entity_graph_pack(request: Request):
    """本空间**生效的领域包**（id / 名称 / 版本 / 节点数 / 关系数）+ 研判预算默认值。

    🔴 为什么单开一个端点：前端（`static/investigation-dist/packs/police/manifest.js`）
    按**写死**的行业标签渲染，后端按 `Tenant.config["entity_graph"]["pack"]` 解析领域包。
    两边对不上时，界面写着公安、图例/归一/标签按另一个包走，**两边都不报错**
    （`docs/police-wiring-map.md` §4 的验收项 3）。壳开屏读这条，把服务端真值显示出来；
    不一致就红条说明，⛔ 不静默按前端的标签继续。

    ⚠️ `requested_id` 与 `pack.pack_id` **可能不同**：租户配了一个不存在的包 id 时，
    `resolve_pack_id` 只 warning 然后回落默认包（这是对的，不该因元库抖动换口径）。
    但界面必须把"你配的那个没生效"说出来 —— 两边都显示默认包，人就以为配置生效了。

    ⚠️ 与 `/bindings` 分工：那条要连数据源读 schema（重、可 unknown）；这条只读包配置（轻），
    侧栏页脚每次开屏都能拿。
    """
    from ..entity_graph.domain_pack import resolve_pack_id, tenant_pack_override

    tenant_id = get_tenant(request)
    pack = session.pack_for(tenant_id)
    return {
        "pack": {"pack_id": pack.pack_id, "label": pack.label, "version": pack.version,
                 "nodes": len(pack.nodes), "edges": len(pack.edges)},
        "requested_id": resolve_pack_id(tenant_id),
        # 🆕 库里**显式**配的行业（没配 = `""`）。研判入口用它在「管理员选过行业」
        # 时**直接进壳**；只看 `requested_id` 分不出「没配」与「显式配成默认包」，
        # 猜错的方向是让从没选过行业的空间永远进不了选择页。
        "configured": tenant_pack_override(tenant_id),
        # 🆕 研判预算的默认值与上限（每次请求现读平台配置）。
        # 🔴 前端表单用它显示「默认 2 / 上限 5」，⛔ 不许在壳里写死 —— 否则
        #    改平台配置后，界面写的数字与真正执行的值静默分叉。
        "budgets": session.budget_limits(),
    }


@router.get("/bindings", dependencies=_GATE)
async def entity_graph_bindings(
    request: Request,
    datasource_id: str = "",
    db_name: str = "",
    db_names: str = "",  # 逗号分隔，与请求体的 `db_names` 同一个口径
):
    """数据绑定体检（B3）：本空间生效的领域包 + 它在当前数据源里缺什么。

    🔴 **只报缺、不阻断**（`status ∈ ok / partial / unknown`）：研判不依赖固定表。
    `unknown` 表示表结构整体读不到 —— 那是「判不了」，⛔ 不是「缺」。
    ⚠️ 数据源初始化失败也回 200 + `unknown`：这个端点本身就是用来**诊断**的，
    回 503 会让界面只剩一句「不可用」，看不到包版本与下一步动作。
    """
    tenant_id = get_tenant(request)
    role = request.scope.get("role", "")
    names = [x.strip() for x in str(db_names or "").split(",") if x.strip()]
    pack = session.pack_for(tenant_id)
    try:
        connector = get_connector(tenant_id, datasource_id, db_name, names or None)
    except Exception as e:  # noqa: BLE001 —— 诊断端点：把失败原因放进报告
        logger.warning("研判图谱体检：数据源初始化失败（tenant=%s）：%s", tenant_id, e)
        return {
            "pack": {"pack_id": pack.pack_id, "label": pack.label,
                     "version": pack.version, "nodes": len(pack.nodes),
                     "edges": len(pack.edges)},
            "status": "unknown",
            "missing": [],
            "checked": {"tables": 0, "columns": 0},
            "degraded": {"reason": "datasource_unavailable", "error": str(e)[:200]},
        }

    schema = session.snapshot(connector, tenant_id=tenant_id, role=role,
                              datasource_id=datasource_id, db_name=db_name,
                              db_names=names)
    return doctor.check(schema, pack)


class ExportRequest(BaseModel):
    """证据包请求体。

    🔴 **它不包一层 `payload`**：请求体就是绘判 `done` 事件里那个对象（原样回传），
    这样前端不需要「从 done 里摘出几个字段再拼一个形状」——拼错一处就是包里的
    stats 与屏上不一致，而且没有任何断言会发现。多出来的键（如 `scope`）原样收下，
    由 `evidence.build_zip` 决定放不放进 manifest。
    """
    model_config = {"extra": "allow"}


@router.post("/export", dependencies=_GATE)
async def export_evidence(request: Request, req: ExportRequest):
    """把一次研判的 `done` 载荷打成 zip（取证摘要 + 图 + 步骤 + manifest）。

    - **无状态**：不落库、不缓存；要再导一次就把同一份载荷再发一次。
    - **400**：载荷缺字段/不是对象/超 8 MB —— 都是**调用方**的问题，⛔ 别当 500。
    - **审计**：成功导出写一条 `entity_graph.export`（含文件名与字节数）。
    """
    payload = req.model_dump()
    try:
        evidence.validate_payload(payload)
        username = request.scope.get("username", "")
        tenant_id = get_tenant(request)
        filename, data = evidence.build_zip(
            payload, exported_by=username, tenant_id=tenant_id)
    except evidence.PayloadError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    try:
        from ..utils.audit_log import audit
        client_ip = request.client.host if request.client else ""
        audit(username or "anonymous", "entity_graph.export",
              f"{filename} · {len(data)} 字节", ip=client_ip)
    except Exception:
        logger.exception("研判图谱：证据包导出审计失败")
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------- 实体归一留痕（E7）
#
# 🔴 候选**不改图**：这三个端点只回答「人看过这个候选，说了什么」。
#    节点 id / 边 / 计数一个都不动 —— 归一错了比不做更糟（路线图 §6）。


class MergeDecisionRequest(BaseModel):
    """一次人工判断。`candidate_id` 由前端从 `done.merges` 原样回传。"""

    candidate_id: str = Field(..., max_length=64)
    rule: str = Field(..., max_length=32)
    node_ids: list[str] = Field(..., min_length=2, max_length=2)
    decision: str = Field(..., max_length=16)
    note: str = Field(default="", max_length=200)


def _checked_candidate(tenant_id: str, *, candidate_id: str, rule: str,
                       node_ids: list[str]) -> list[str]:
    """校验并归一候选（路由层的唯一入口）。非法 ⇒ 400，⛔ 不落库。

    - 规则必须**在本次生效的领域包里**（防止前端换一套规则名把库写脏）；
    - 节点 id 必须是 `类型前缀 + 整数主键`（与 `resolve.evaluate` 的取数口径一致）；
    - 🔴 `candidate_id` **由服务端重算**：不一致说明请求被拼过 —— 400。
    """
    pack = session.pack_for(tenant_id)
    keys = {r.key for r in (getattr(pack, "merge_rules", ()) or ())}
    if rule not in keys:
        raise HTTPException(status_code=400, detail=f"未知的归一规则：{rule}")
    pair = sorted(str(x) for x in node_ids)
    prefixes = tuple(n.id_prefix for n in pack.nodes)
    for nid in pair:
        tail = nid.split(":", 1)[1] if ":" in nid else ""
        if not nid.startswith(prefixes) or not tail.isdigit():
            raise HTTPException(status_code=400, detail=f"非法节点 id：{nid[:60]}")
    if pair[0] == pair[1]:
        raise HTTPException(status_code=400, detail="两个节点 id 不能相同")
    if resolve.candidate_id(pair, rule) != candidate_id:
        raise HTTPException(status_code=400, detail="候选 id 与节点对不匹配")
    return pair


@router.post("/merges", dependencies=_GATE)
def save_merge_decision(request: Request, req: MergeDecisionRequest):
    """确认 / 驳回一个归一候选（同一候选只留最新一次判断）。

    `decision` 只有 `confirmed` / `rejected`。撤消走 `DELETE`。
    """
    from ..utils.entity_graph_merge_store import decide

    tenant_id = get_tenant(request)
    pair = _checked_candidate(tenant_id, candidate_id=req.candidate_id,
                              rule=req.rule, node_ids=req.node_ids)
    try:
        row = decide(tenant_id, request.scope.get("username", ""),
                     candidate_id=req.candidate_id, rule=req.rule, node_ids=pair,
                     decision=req.decision, note=req.note)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "item": row}


@router.get("/merges", dependencies=_GATE)
def list_merge_decisions(request: Request, candidate_ids: str = "", limit: int = 200):
    """`?candidate_ids=a,b` ⇒ 这批候选各自的判断（缺席 = 还没判）。

    不带 `candidate_ids` ⇒ 本空间最近的判断清单（面板"已处理"用）。
    """
    from ..utils.entity_graph_merge_store import for_candidates, recent

    tenant_id = get_tenant(request)
    ids = [x.strip() for x in str(candidate_ids or "").split(",") if x.strip()]
    if ids:
        return {"evaluated": True, "items": for_candidates(tenant_id, ids)}
    return {"evaluated": True, "items": {},
            "recent": recent(tenant_id, limit=limit)}


@router.delete("/merges/{candidate_id}", dependencies=_GATE)
def undo_merge_decision(request: Request, candidate_id: str):
    """撤消判断（删行）⇒ 界面回到"还没判"。没有这条记录 ⇒ 404。"""
    from ..utils.entity_graph_merge_store import undo

    if not undo(get_tenant(request), candidate_id):
        raise HTTPException(status_code=404, detail="没有这条判断")
    return {"ok": True}


# ---------------------------------------------------------------- 运行台账（E8）
#
# 🔴 只读端点：台账在 `session.iter_events` 的 `done` 帧写入（两条入口共用）。
#    按租户过滤 —— 跨空间能看见别人的问题文本是不可接受的。


@router.get("/runs", dependencies=_GATE)
def list_runs(request: Request, limit: int = 50, offset: int = 0):
    """本空间最近的研判运行台账（统计 + 步骤摘要；结果图不落库）。

    🔴 `total` 是本空间**总条数**（分页用），不是本页条数。
    `steps` 里默认没有 SQL 原文（`entity_graph_run_keep_sql` 打开才有）。
    """
    from ..config import settings
    from ..utils.entity_graph_run_store import recent

    tenant_id = get_tenant(request)
    page = recent(tenant_id, limit=limit, offset=offset)
    return {
        "enabled": bool(getattr(settings, "entity_graph_runs_enabled", True)),
        "retention_days": int(getattr(
            settings, "entity_graph_run_retention_days", 30) or 0),
        "keep_sql": bool(getattr(settings, "entity_graph_run_keep_sql", False)),
        "total": page["total"],
        "items": page["items"],
    }


@router.get("/similarity/candidates", dependencies=_GATE)
def similarity_candidates(request: Request):
    """最近一次相似度聚出的**候选簇**（串并屏左栏「本次候选簇」）。

    🔴 三态：`evaluated` 为 `true` / `false` / `null`，⛔ 把 `null` 当 `false`。
    `payload` 是落库时的**瘦身版**（簇 id / 成员案件 id / 依据 / 参数），
    ⛔ 不含节点、边、行样本。前端拿 `clusters[].members` 当处置的 `members`。
    """
    from ..utils.entity_graph_run_store import latest_similarity

    return latest_similarity(get_tenant(request))


@router.post("/runs/{run_id}/summary", dependencies=_GATE)
async def summarize_run(run_id: str, request: Request):
    """把一次已落台账的研判运行写成一段 100~150 字的中文简要概括（调用模型）。

    🔴 前端只传 `run_id`，事实全部来自**本空间的台账行**（问题 / 规模 / 终止 /
    步骤目的）。⛔ 不接受前端传来的统计或文本 —— 否则任何登录用户都能把任意长
    文本塞进计费模型（prompt 注入 + 成本放大面）。见 `entity_graph/narrate.py`。

    🔴 台账没启用 / 行不存在 / 跨空间 ⇒ 404；模型失败 ⇒ 503（前端如实说明，
    ⛔ 静默成一段没有模型的「总结」）。结果**不落库**：结果图本身也不落库，
    刷新即丢，没必要为它加一列。
    """
    import asyncio

    from ..entity_graph import narrate
    from ..utils.entity_graph_run_store import get_by_id

    row = await asyncio.to_thread(get_by_id, get_tenant(request), run_id)
    if row is None:
        raise HTTPException(
            status_code=404, detail="没有这条运行记录（台账未启用或已清理）")
    try:
        text = await narrate.summarize(
            row, username=request.scope.get("username", ""),
            tenant_id=get_tenant(request))
    except Exception as e:
        logger.warning("研判图谱：简要概括生成失败: %s", e)
        raise HTTPException(status_code=503, detail="模型暂时不可用，稍后再试") from e
    if not text:
        raise HTTPException(status_code=502, detail="模型没有返回概括")
    return {"run_id": run_id, "summary": text, "chars": len(text)}


# ── S8a 案例知识条目（草稿 / 审核 / 失效）────────────────────────────────
# 🔴 开关默认关：`_KGATE` 关闭态 404（不开新面）。草稿由「确认并案」旁路生成，
#    ⛔ 本层不生成；这里只做**人在界面上**的编辑/审核/失效。
# 🔴 检索（S8b）不在这里，也⛔ 让前端传 `kb_id`：scope 只能服务端固定。


class CaseKnowledgeUpdate(BaseModel):
    """改草稿。缺省字段 = 不动；`tags` 传 `{}` = 清空。"""

    title: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=500)
    playbook: str | None = Field(default=None, max_length=1000)
    tags: dict[str, str] | None = None


@router.get("/knowledge/entries", dependencies=_KGATE)
def list_case_knowledge(request: Request, status: str = "", limit: int = 200):
    """本空间条目。`status` 缺省 = 全部；`doc_missing` 只对 `active` 有值。"""
    from ..entity_graph import case_knowledge as CK

    try:
        items = CK.list_entries(get_tenant(request), status=status, limit=limit)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"items": items}


class CaseKnowledgeSearchRequest(BaseModel):
    """🔴 **没有 `kb_id` 字段**：检索 scope 只能服务端固定（传了也被忽略）。"""

    query: str = Field(default="", max_length=200)
    tags: dict[str, str] | None = None
    top_k: int = Field(default=5, ge=1, le=20)


@router.post("/knowledge/search", dependencies=_KGATE)
async def search_case_knowledge(req: CaseKnowledgeSearchRequest, request: Request):
    """检索**已入库**案例（只回 `active`）。三态由 `ok` 表达：

    - `ok:true, items:[]` = 查了，0 条（合法结论）；
    - `ok:false, degraded:{reason,message}` = 没查成（KB 未配 / 检索异常）。

    🔴 检索结果**不参与**串并打分，也不改任何簇（R1）。
    """
    from ..entity_graph import case_knowledge as CK

    try:
        return await CK.search(
            get_tenant(request), query=req.query, tags=req.tags,
            top_k=req.top_k, username=request.scope.get("username", ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/knowledge/entries/{entry_id}", dependencies=_KGATE)
def get_case_knowledge(entry_id: str, request: Request):
    from ..entity_graph import case_knowledge as CK

    entry = CK.get_entry(get_tenant(request), entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="没有这条案例知识")
    return {"item": entry}


@router.put("/knowledge/entries/{entry_id}", dependencies=_KGATE)
def update_case_knowledge(entry_id: str, req: CaseKnowledgeUpdate,
                          request: Request):
    """只改草稿。`active` 条目请在 KB 里直接改（⛔ 两处正文）。"""
    from ..entity_graph import case_knowledge as CK

    try:
        entry = CK.update_entry(
            get_tenant(request), entry_id, title=req.title,
            summary=req.summary, playbook=req.playbook, tags=req.tags)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if entry is None:
        raise HTTPException(status_code=404, detail="没有这条案例知识")
    return {"item": entry}


@router.post("/knowledge/entries/{entry_id}/approve", dependencies=_KGATE)
async def approve_case_knowledge(entry_id: str, request: Request):
    """审核入库：写专用 KB 的 Markdown（真值）⇒ `active`。已入库 ⇒ 幂等。

    🔴 写文档失败**不吞**：草稿仍可再点一次；界面⛔ 显示「已入库」。
    """
    from ..entity_graph import case_knowledge as CK

    try:
        entry = await CK.approve_entry(
            get_tenant(request), entry_id,
            username=request.scope.get("username", ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.warning("案例知识：入库写 KB 失败: %s", e)
        raise HTTPException(status_code=503, detail="写知识库失败，稍后再试") from e
    if entry is None:
        raise HTTPException(status_code=404, detail="没有这条案例知识")
    return {"item": entry}


@router.post("/knowledge/entries/{entry_id}/retire", dependencies=_KGATE)
def retire_case_knowledge(entry_id: str, request: Request):
    """失效：`retired` + 删 KB 文档（连带向量）。幂等。"""
    from ..entity_graph import case_knowledge as CK

    entry = CK.retire_entry(get_tenant(request), entry_id,
                            username=request.scope.get("username", ""))
    if entry is None:
        raise HTTPException(status_code=404, detail="没有这条案例知识")
    return {"item": entry}


@router.delete("/knowledge/entries/{entry_id}", dependencies=_KGATE)
def discard_case_knowledge(entry_id: str, request: Request):
    """丢弃草稿（物理删行）。`active` 必须先失效。"""
    from ..entity_graph import case_knowledge as CK

    try:
        ok = CK.discard_entry(get_tenant(request), entry_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not ok:
        raise HTTPException(status_code=404, detail="没有这条案例知识")
    return {"ok": True}
