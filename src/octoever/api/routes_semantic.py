"""
路由 —— 语义层配置
"""
from __future__ import annotations

import asyncio, json, logging, re, time, uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, AsyncGenerator

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse, Response
import openpyxl

from ..config import settings
from ..cache import CacheResult, SemanticCache
from ..db.executor import SQLExecutor
from ..fewshot.retriever import FewShotRetriever
from ..fewshot.store import FewShotExample, FewShotStore
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..auth import create_token, UserStore
from ..utils.permissions import get_role_level, require_permission
from .deps import (
    get_tenant, fix_llm_json, insight_to_text,
    get_connector, get_executor, get_validator, get_engine,
    get_schema_retriever, get_fewshot_store, get_fewshot_retriever,
    get_cache, get_history_store, get_annotation_store,
    get_conversation_store, get_prompt_store, get_stats_aggregator,
    shutdown_resources, reset_schema_index, ensure_schema_indexed,
    quote_identifier, audit_action,
)
from .schemas import (
    AnnotationCreate, AnnotationListOut, AnnotationOut, AnnotationUpdate,
    AuthLoginRequest, ChangePasswordRequest,
    ConversationDetailOut, ConversationOut, ConversationTurnOut, ConversationUpdateRequest,
    DashboardOut, ExportRequest, FormatSQLRequest,
    HealthResponse, HistoryEntryOut, HistoryListOut, HistoryStatsOut,
    InsightTemplateCreate, InsightTemplateUpdate,
    NLQueryRequest, ExecuteSQLRequest, PaginationParams,
    ProfileUpdateRequest, TOTPVerifyRequest, TOTPDisableRequest,
    PromptTemplateCreate, PromptTemplateOut, PromptTemplateUpdate, PromptVariablesOut,
    SemanticTermCreate, SemanticTermUpdate,
    SemanticMetricCreate, SemanticMetricUpdate,
    SemanticRelationCreate, SemanticRelationUpdate, SemanticRevisionReview,
    SemanticReviewConfig,
    SQLResult, SchemaInfo,
    TrainBatchRequest, TrainExampleRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/semantic")
async def get_semantic(request: Request):
    """获取语义层完整配置。

    `review_enabled` / `pending_count` 是审核面（O-7 后半）给前端的两个判据：
    前者决定保存按钮写「提交审核」还是「保存」；后者是工具条「待审核 N」的数字。
    ⚠️ 关掉审核后，**存量 pending 仍在**（提交时是开着的）⇒ 计数照报，别按开关清零。
    """
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store
    tenant = get_tenant(request)
    store = get_semantic_store(tenant)
    # 🔴 必须显式加载：`get_semantic_store` 只创建/取缓存实例，`terms` 是普通属性（不是 property），
    # 不调 `ensure_loaded()` 就原样返回空列表 ⇒ 界面「分组目录 blank、术语指标 0 条」，
    # 且**零报错**。症状是「有时候」：`loadPacks()` 里的 `count_by_pack()` 会顺带把同一实例加载好，
    # 于是第二次打开弹层就有数据了 —— 首开空、再开有，正是这一条。
    store.ensure_loaded()
    return {
        "terms": [t.to_dict() for t in store.terms],
        "metrics": [m.to_dict() for m in store.metrics],
        "relations": [r.to_dict() for r in store.relations],
        # 🆕 互斥约束（语义层 ②）：两端名字一并下发，前端**别拿 id 去 terms 里再查一遍**
        # （查不到就是空字符串，界面上会显示成「A × 」看起来像数据坏了）。
        "exclusions": store.exclusion_pairs(),
        "term_folders": store.term_folders,
        "metric_folders": store.metric_folders,
        "review_enabled": R.review_enabled(tenant),
        "pending_count": R.pending_count(tenant),
    }


@router.get("/semantic/graph")
async def semantic_graph(request: Request, focus: str = "", depth: int = 1,
                         include_isolated: bool = True):
    """术语关系图（语义层 ③）：节点 = 术语，边 = 上级 / 互斥。

    **只读、只画关系**：⛔ 不下发 `definition` / `sql_fragment` / `expr` —— 图谱只需要名字，
    把口径文本塞进来等于给这屏多开一个**没有列级权限扫描**的读面（`GET /semantic` 下发的
    那些字段已有各自的裁列口径）。要全文就去看术语列表。

    边只在**两端都存在**时才下发（悬挂/自反由 `lint` 报 error，不在图上画空气线）；
    计数 = 实际画出来的边数。画边与计数**只在 `semantic/graph.py` 算一份**。

    `focus`（术语 id）+ `depth`（0~3，默认 1）⇒ 只回该术语附近 `depth` 跳的子图，
    供大图聚焦；不带 `focus` ⇒ 全量图（与历史逐字节一致）。

    `include_isolated=0` ⇒ 全量图里去掉**一条边都没有**的术语（前端「术语关系」的默认视图：
    几十个孤立点铺满画布，看起来像图坏了）。⛔ 带 `focus` 时不应用这条 ——
    聚焦一个孤立术语时种子本身没有边，先过滤会把种子也删掉，表现为「搜了术语却是空图」。
    """
    require_permission(request, "semantic")
    from ..semantic.graph import build_graph, drop_isolated, subgraph
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(get_tenant(request))
    store.ensure_loaded()
    graph = build_graph(store.terms, store.exclusions)
    if focus:
        return subgraph(graph, [focus], depth=max(0, min(int(depth), 3)))
    if not include_isolated:
        return drop_isolated(graph)
    return graph


@router.get("/semantic/table-groups")
async def semantic_table_groups(request: Request):
    """表 → 业务分组（关系图谱的图例/着色），语义层驱动。

    来源优先级与「票多者胜」的判定**只在 `semantic/groups.py` 算一份**；这里只负责取 store。
    只下发 `{表名: 分类名}`，⛔ 不带 `sql_fragment` / `expr` / 定义文本。
    没配语义的库返回空表 ⇒ 前端按表名前缀回落（那是前端口径，不在这里补）。
    """
    require_permission(request, "semantic")
    from ..semantic.groups import table_categories
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(get_tenant(request))
    store.ensure_loaded()
    return {"table_categories": table_categories(store.terms, store.metrics)}


@router.post("/semantic/ai-draft")
async def semantic_ai_draft(request: Request, req: dict):
    """按**真实 schema** 生成指标/术语草稿（含 `expr` 或 `sql_text`），**不落库**。

    与 `/semantic/suggest` 的区别：那条只看分组名，产不出可执行口径；这条把当前数据源
    （已套业务表白名单 + 列级权限）的表/列/注释喂给模型，再用 `semantic/ai_draft.py`
    的四条确定性判据校验。不合格整份拒收（400），⛔ 不降级成"存下来再改"。

    返回 `{draft, warnings, basis}`；保存仍走 `POST /semantic/{terms,metrics}`（审核流），
    AI 生成不绕过审核。⚠️ `definition` 是模型写的，界面必须原样摆出来让人核对。
    """
    require_permission(request, "semantic")
    from langchain_core.messages import HumanMessage, SystemMessage

    from ..interpreter import _get_light_llm
    from ..semantic.ai_draft import (
        DraftError, build_prompts, parse_draft_json, schema_context,
        select_relevant_tables, validate_draft, validate_fragment,
    )

    kind = str(req.get("kind") or "metric").strip().lower()
    if kind not in ("metric", "term"):
        raise HTTPException(status_code=400, detail="kind 只能是 metric 或 term")
    name = str(req.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="先填写名称，AI 按名称生成口径")
    hint = str(req.get("hint") or "").strip()[:500]
    # 术语页签的「✨ 生成 SQL」：只产 sql_fragment，并**严格**校验表/列都在本次 schema 里
    target = str(req.get("target") or "").strip().lower()
    current = str(req.get("current") or "").strip()[:2000]
    category = str(req.get("category") or "").strip()
    datasource_id = str(req.get("datasource_id") or "").strip()
    db_name = str(req.get("db_name") or "").strip()
    tenant_id = get_tenant(request)
    role = request.scope.get("role", "")

    # schema：与 /schema 同口径（业务表白名单 → 列级权限），⛔ 不另开一条读面
    connector = get_connector(tenant_id, datasource_id or None, db_name or None)
    tables = await asyncio.to_thread(connector.get_all_tables_info)
    if datasource_id:
        from ..utils.datasource_store import get_datasource_store
        scope = get_datasource_store().get_table_scope(tenant_id, datasource_id, db_name or None)
        if scope is not None:
            tables = [t for t in tables if t.name in scope]
    from .routes_query import _acl_tables
    tables = _acl_tables(tables, tenant_id, role, datasource_id, db_name)
    if not tables:
        raise HTTPException(status_code=400, detail="当前数据源没有可见的表，无法生成口径")
    definition = str(req.get("definition") or "").strip()[:800]

    # schema 收窄：姓名/定义/现有片段 → 注释认表（复用 `db/table_hint`，确定性）→
    # 命中表 + 一跳外键邻居。认不出就整份照喂 ⇒ 省 token 但⛔ 不拿"最高分那张"赌。
    question = " ".join(x for x in (name, definition, hint) if x)
    prompt_tables, scope_info = select_relevant_tables(
        question, tables, extra_text=current)
    context, used, truncated = schema_context(prompt_tables)
    scope_note = ""
    if scope_info["narrowed"]:
        if scope_info["matched"]:
            scope_note = (
                f"已按库注释认出主表 {scope_info['matched']}，只提供了它和 "
                f"{scope_info['neighbor_count']} 张关联表")
        else:
            scope_note = (
                f"只提供了现有片段涉及的 {len(scope_info['seeds'])} 张表及其关联表")
    tables = prompt_tables  # 校验与提示词**同一份**：模型没看见的表不算它"会用"
    system, user = build_prompts(
        kind=kind, target=target, name=name, context=context, n_tables=len(used),
        definition=definition, hint=hint, category=category, current=current)
    llm = _get_light_llm("semantic")
    try:
        response = await llm.ainvoke([
            SystemMessage(content=system), HumanMessage(content=user)])
    except Exception as e:  # noqa: BLE001 —— 上游模型故障，如实回 502
        logging.exception("semantic ai-draft llm failed")
        raise HTTPException(status_code=502, detail=f"模型调用失败：{e}") from e
    content = response.content
    if isinstance(content, list):
        content = "".join(
            b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    try:
        draft = parse_draft_json(str(content or ""))
        if kind == "term" and target == "sql_fragment":
            fragment, warnings = validate_fragment(draft.get("sql_fragment"), tables)
            draft = {"sql_fragment": fragment}
            warnings.append("SQL 片段由模型生成，保存前请核对")
        else:
            draft, warnings = validate_draft(draft, tables, kind=kind)
    except DraftError as e:
        # 收窄是有代价的：认错表时模型"确实没看见"正确的表 ⇒ 拒收文案必须说清
        # 本次只喂了哪几张，否则用户只会看到一句"schema 之外"，无从判断该补什么。
        detail = str(e)
        if scope_note:
            detail += f"（本次{scope_note}：{'、'.join(used)}）"
        raise HTTPException(status_code=400, detail=detail) from e
    if scope_note:
        warnings.append(scope_note + "；若术语涉及别的表，请在定义里写清表名/业务说法")
    if truncated:
        warnings.append(
            f"schema 太大：只把前 {len(used)} 张表给了模型，未列出的表它可能编造，请重点核对")
    if kind == "metric":
        warnings.append("口径与定义由模型生成，保存前请人工核对")
    return {
        "draft": draft,
        "warnings": warnings,
        "basis": {
            "tables": used, "truncated": truncated,
            "narrowed": bool(scope_info["narrowed"]),
            "matched": scope_info["matched"],
        },
    }


@router.get("/semantic/dictionary")
async def metric_dictionary(request: Request):
    """指标字典（业务侧浏览）：只返回已发布指标，按分类分组。

    与 GET /semantic 的区别：/semantic 是数据团队全量配置（含草稿指标），
    dictionary 是业务(viewer)前门，无 require_permission，仅已发布、仅字典字段。
    """
    from ..semantic.store import get_semantic_store
    store = get_semantic_store(get_tenant(request))
    store.ensure_loaded()   # 同上：懒加载的实例不会自己从库里拿数据（漏了 = 字典恒空）
    role = request.scope.get("role", "viewer")
    # 指标级 ACL：published 且对当前角色可见（visible_roles 白名单 + 草稿拦截）
    metrics = [m for m in store.metrics if m.published and m.visible_to(role)]
    # 口径治理字段（P1a）：随字典一起下发；⛔ 不进提示词（that 是 resolver.to_prompt 的白名单）
    # 🆕 2026-11-05：`source_kind` 只给"这条指标能不能加分组"这一个判据用
    # （SQL 型指标的分组写在 SQL 里，请求带维度会 400）。⛔ 仍不下发 `sql_text`。
    fields = ("id", "name", "aliases", "definition", "expr", "default_table",
              "default_filter", "format", "target", "category", "owner", "version",
              "time_column", "group_columns", "source_kind")
    items = [{k: getattr(m, k) for k in fields} for m in metrics]
    # 分类列表：非空分类按首次出现排序，空分类归「未分组」放最后
    categories = []
    for m in metrics:
        cat = (m.category or "").strip()
        if cat and cat not in categories:
            categories.append(cat)
    return {
        "categories": categories,
        "metrics": items,
        "total": len(items),
        "published_only": True,
    }

@router.get("/semantic/lint")
async def metric_lint(request: Request):
    """指标体检（P1a）：只读、只报告，**⛔ 不阻断发布**。

    缺治理字段是提示不是闸门 —— 否则历史已发布指标一夜「不合规」，用户第一反应是关掉 lint。
    编码见 `docs/archive/data-governance-product-design.md` §6.5。
    """
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    from ..utils.datasource_store import get_datasource_store

    tenant = get_tenant(request)
    store = get_semantic_store(tenant)
    store.ensure_loaded()

    # 表范围：多个数据源的白名单取并集；**并集为空 = 不限制**（⛔ 不是「全部越界」）
    scope_union: set[str] = set()
    for ds in get_datasource_store().list(tenant):
        for names in (ds.get("table_scope") or {}).values():
            for n in names or []:
                if isinstance(n, str) and n.strip():
                    scope_union.add(n.strip().lower())

    def _table_of(default_table: str) -> str:
        token = (default_table or "").strip().split()[0] if (default_table or "").strip() else ""
        token = token.replace("`", "").replace('"', "").replace("[", "").replace("]", "")
        return token.rsplit(".", 1)[-1].lower()

    try:
        import sqlglot
        from sqlglot import exp
    except Exception:  # noqa: BLE001 缺 sqlglot 时降级：跳过依赖解析的两条规则
        sqlglot = None
        exp = None

    items: list[dict] = []
    for m in store.metrics:
        def add(code: str, level: str, message: str) -> None:
            items.append({"id": m.id, "name": m.name, "code": code,
                          "level": level, "message": message})

        if not m.published:
            continue
        expr = (m.expr or "").strip()
        if not expr:
            add("no_expr", "error", "已发布指标表达式为空")

        parsed = None
        if expr and sqlglot is not None:
            try:
                parsed = sqlglot.parse_one(f"SELECT {expr}")
                if parsed is None or len(parsed.expressions) != 1:
                    raise ValueError("不是单个 select 项")
            except Exception:  # noqa: BLE001
                parsed = None
                add("bad_expr", "error", f"表达式无法解析为单个 select 项：{expr[:60]}")

        if parsed is not None and not (m.default_table or "").strip():
            if any(isinstance(node, exp.Column) for node in parsed.find_all(exp.Column)):
                add("no_table", "error", "表达式引用了列，但没有填默认表")

        table = _table_of(m.default_table)
        if table and scope_union and table not in scope_union:
            add("table_out_of_scope", "warn",
                f"默认表 {table} 不在当前空间的表范围白名单内")

        # dup_code 由全局扫描统一下发（见函数末尾），⛔ 别在每条指标里各算一遍

        if not (m.owner or "").strip():
            add("no_owner", "warn", "已发布指标没有责任人")
        if not (m.definition or "").strip():
            add("no_definition", "warn", "已发布指标没有人工定义")

    # ---- 全局冲突（O-10#2）：保存时会拦**新**冲突，这里负责**存量** ----
    # ⚠️ 这些条目**不属于某条指标**（是两条之间的关系），所以 `id` 留空、只给名字。
    from ..semantic.conflicts import KIND_LABELS, find_all_conflicts, find_dup_codes

    for group in find_all_conflicts(store):
        who = " 与 ".join(f"{KIND_LABELS.get(e['kind'], e['kind'])}「{e['name']}」"
                          for e in group["entries"])
        items.append({"id": "", "name": who, "code": "dup_surface", "level": "warn",
                      "message": f"{who} 共用了「{group['form']}」—— 同一个词只能指向一个口径"})
    for group in find_dup_codes(store):
        who = " / ".join(f"{KIND_LABELS.get(e['kind'], e['kind'])}「{e['name']}」"
                         for e in group["entries"])
        items.append({"id": "", "name": who, "code": "dup_code", "level": "warn",
                      "message": f"编号 {group['code']} 被多条占用：{who}"})

    # ---- 互斥约束（语义层 ②）：悬挂对 / 自反对 ----
    # ⚠️ 这两类都是**库里有脏数据**才出现（正常写入路径归一 + 级联已挡住），
    # 但存量库可能被手工改过 —— 报 error 不报 warn：悬挂对会拿空名字进提示词。
    _known = {t.id for t in store.terms}
    for x in store.exclusions:
        if x.a_term_id == x.b_term_id:
            items.append({"id": x.id, "name": x.a_term_id, "code": "exclusion_self",
                          "level": "error", "message": "互斥两端是同一条术语（自反），应删除"})
            continue
        _gone = [i for i in (x.a_term_id, x.b_term_id) if i not in _known]
        if _gone:
            items.append({"id": x.id, "name": " × ".join(_gone), "code": "exclusion_dangling",
                          "level": "error",
                          "message": f"互斥引用的术语已不存在：{_gone}；这条约束不会生效"})

    # ---- 术语层级（语义层 ③）：悬挂上级 / 环 ----
    # ⚠️ 正常写入路径两头都拦了，这两类只可能来自手工改库；仍报 error：
    # 悬挂上级会让父链断在半路（模型只看到子、看不到「属于哪一类」），环则永远走不完。
    for t in store.terms:
        if not t.parent_id:
            continue
        if t.parent_id not in _known:
            items.append({"id": t.id, "name": t.name, "code": "term_parent_dangling",
                          "level": "error",
                          "message": f"上级术语已不存在（{t.parent_id}）；应把它改回顶层或重设上级"})
        elif store.would_create_cycle(t.id, t.parent_id):
            items.append({"id": t.id, "name": t.name, "code": "term_parent_cycle",
                          "level": "error",
                          "message": "术语层级成环（沿上级走会回到自己）；父链无法确定"})

    # ---- 悬挂引用（O-10#3）：配置指向已删表 / 已删列 ----
    # ⚠️ 必须把「扫了什么、哪些没扫到」一起回：0 张表和「扫过了没问题」在界面上长得一样。
    import asyncio

    from ..semantic.dangling import check_semantic, collect_schema

    schema, failures = await asyncio.to_thread(collect_schema, tenant)
    items.extend(check_semantic(store, schema))

    return {
        "items": items,
        "total": len(items),
        "errors": sum(1 for i in items if i["level"] == "error"),
        "warnings": sum(1 for i in items if i["level"] == "warn"),
        "scan": {"tables": len(schema), "failures": failures},
    }


@router.get("/semantic/owners")
async def owner_options(request: Request):
    """指标责任人候选：本空间的用户列表（昵称优先，回落用户名）。

    只给「可选」，**⛔ 不做白名单** —— 责任人本来就允许是部门 / 小组，手填照旧有效。
    权限门与 lint 一致（semantic ⇒ analyst 60）；⛔ 不复用 `/admin/users`（超管门）。
    用户库读失败 ⇒ 降级成空候选，**不挡表单**。
    """
    require_permission(request, "semantic")
    tenant = get_tenant(request)
    try:
        users = UserStore().list_by_tenant(tenant)
    except Exception:  # noqa: BLE001
        logger.warning("语义层责任人候选读取失败 tenant=%s", tenant, exc_info=True)
        return {"items": []}

    items: list[str] = []
    for u in users:
        name = (u.nickname or "").strip() or (u.username or "").strip()
        if name and name not in items:
            items.append(name)
    return {"items": items}


@router.post("/semantic/suggest/{ftype}")
async def suggest_semantic(request: Request, ftype: str, req: dict):
    """AI 智能生成术语/指标建议（基于分组和已有数据）。"""
    from ..interpreter import _get_light_llm
    from langchain_core.messages import SystemMessage, HumanMessage
    category = req.get("category", "")
    existing = req.get("existing", [])
    existing_text = "\n".join(f"- {e}" for e in existing[:20]) if existing else "无"
    cat_text = f"在「{category}」分组下" if category else ""
    prompt_type = "术语" if ftype == "term" else "业务指标"
    example = "名称,别名,一句话定义" if ftype == "term" else "名称,别名,SQL表达式"
    llm = _get_light_llm("semantic")
    messages = [
        SystemMessage(content=f"你是{prompt_type}专家。基于已有{prompt_type}，{cat_text}生成5条可能的{prompt_type}建议。只返回JSON数组：[\"{example}\"]，不要其他文字。"),
        HumanMessage(content=f"已有{prompt_type}：\n{existing_text}\n\n请生成5条新{prompt_type}建议："),
    ]
    response = await llm.ainvoke(messages)
    text = (response.content or "").strip()
    import json as _json, re as _re
    try: suggestions = _json.loads(text) if text.startswith("[") else _json.loads(_re.search(r'\[.*\]', text, _re.DOTALL).group(0))
    except: suggestions = [s.strip() for s in text.split("\n") if s.strip() and len(s) > 3][:5]
    return {"suggestions": suggestions[:5]}


@router.post("/semantic/test")
async def test_semantic(request: Request, req: dict):
    """测试语义匹配：输入问题，返回匹配到的术语/指标。"""
    from ..semantic.resolver import SemanticResolver
    question = req.get("question", "")
    if not question:
        return {"terms": [], "metrics": []}
    resolver = SemanticResolver(tenant_id=get_tenant(request))
    result = resolver.resolve(question)
    return {
        "terms": [{"name": t.name, "id": t.id, "category": t.category} for t in result.matched_terms],
        "metrics": [{"name": m.name, "id": m.id, "category": m.category} for m in result.matched_metrics],
        "prompt": result.prompt_snippet[:500] if result.prompt_snippet else "",
    }

@router.get("/semantic/stats")
async def semantic_stats(request: Request):
    """获取语义命中统计（按租户）。"""
    from ..config import settings
    import json as _json
    path = settings.project_root / "data" / get_tenant(request) / "semantic_stats.json"
    if path.exists():
        return _json.loads(path.read_text())
    return {}


@router.get("/semantic/presets")
async def list_presets(request: Request):
    """列出可用的行业预设（旧口径，**向后兼容**）。

    ④ 技能包起，`installed` / `installed_version` / `pack_id` 三个键**追加**在原有键之后，
    原有的 `name` / `terms` / `metrics` 一字不改 —— 老前端（以及任何按老响应解析的调用方）
    不受影响。新前端请改用 `GET /api/v1/skill-packs`（那里还带 `updatable` / `description`）。
    """
    from ..semantic.presets import INDUSTRY_PRESETS
    from ..skill_packs import pack_id_for
    from ..utils.tenant_packs import installed_version

    tid = get_tenant(request)
    out = []
    for k, v in INDUSTRY_PRESETS.items():
        pid = pack_id_for(k) or ""
        ver = installed_version(tid, pid) if pid else ""
        out.append({
            "name": k,
            "terms": len(v["terms"]),
            "metrics": len(v["metrics"]),
            "pack_id": pid,
            "installed": bool(ver),
            "installed_version": ver,
        })
    return out

@router.get("/semantic/export")
async def export_semantic(request: Request):
    """导出语义层为 Excel（xlsx）。"""
    from ..semantic.store import get_semantic_store
    import io as _io
    store = get_semantic_store(get_tenant(request))
    store.ensure_loaded()   # 漏了 ⇒ 导出一份「只有表头」的空工作簿，且照样 200
    wb = openpyxl.Workbook()
    # Terms sheet
    ws1 = wb.active; ws1.title = "术语"
    ws1.append(["名称", "别名", "定义", "SQL片段", "分组", "标签"])
    for t in store.terms: ws1.append([t.name, t.aliases, t.definition, t.sql_fragment, t.category, t.tags])
    # Metrics sheet（定义/发布 = 指标字典字段，可见角色 = 指标级 ACL；导入同列位回读）
    ws2 = wb.create_sheet("指标")
    ws2.append(["名称", "别名", "表达式", "默认表", "默认过滤", "格式", "目标值", "分组", "定义", "发布", "可见角色",
                "口径类型", "SQL"])
    for m in store.metrics: ws2.append([m.name, m.aliases, m.expr, m.default_table, m.default_filter, m.format, m.target, m.category, m.definition, "是" if m.published else "否", ",".join(m.visible_roles) if m.visible_roles else "",
                                        getattr(m, "source_kind", "") or "table", getattr(m, "sql_text", "") or ""])
    output = _io.BytesIO(); wb.save(output); output.seek(0)
    return Response(content=output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=semantic_export.xlsx"})

@router.post("/semantic/import")
async def import_semantic(request: Request, file: UploadFile = File(...), preview: int = 0):
    """从 Excel 导入语义层（O-7 前两段：`?preview=1` 只试跑，⛔ 不写库）。

    🔴 **预览与真导入共用 `plan_import`**（`semantic/import_plan.py`）。分两套实现必然分叉：
    预览说「新增 30 条」，落地时被静默跳过 7 条 —— 用户看到的结果和预告不一致。

    口径（逐条见 `import_plan` 模块 docstring）：
    - 新增 = 名字本空间还没有；**同名跳过、⛔ 不覆盖**（覆盖会静默改掉人工调好的口径）；
    - 冲突 = 别名撞了别的条目（**含同一份文件里前面的行**）⇒ 该行不落库，逐行报；
    - 悬挂 = 引用了当前表结构里不存在的表/列 ⇒ **只报警不拦**（表可能在别的数据源，
      也可能连接暂时不通，拦下来会把正常导入整批卡住）。
    - `scan.failures` 必须给：没扫到表结构时「一条悬挂都没有」是假话。
    """
    require_permission(request, "semantic")
    import io as _io

    from ..semantic.dangling import collect_schema
    from ..semantic.import_plan import parse_workbook, plan_import
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(get_tenant(request))
    data = await file.read()
    try:
        wb = openpyxl.load_workbook(_io.BytesIO(data))
    except Exception as e:  # noqa: BLE001 选错文件要给一句人话，⛔ 500
        raise HTTPException(status_code=400, detail=f"不是有效的 Excel 文件：{str(e)[:120]}") from e

    # ⚠️ 必须先 ensure_loaded：懒加载的 store 首次 add 之前列表是空的，
    # 拿它判「同名已存在」会把每一项都算成新增。
    store.ensure_loaded()
    parsed = parse_workbook(wb)
    schema, failures = await asyncio.to_thread(collect_schema, get_tenant(request))
    report, decisions = plan_import(store, parsed, schema, failures)

    if preview:
        return {"status": "preview", **report}

    from ..semantic import revisions as R

    # 整批共用一个 batch_id（判据⑨）：审核列表可以按批展示/整批处理。
    # 🔴 冲突行**不在这里**（`plan_import` 已把它们排除出 decisions）⇒ 它们连
    # revision 都不生成：审核列表里混进「注定通不过的草稿」等于让人白审。
    batch_id = R.new_batch_id()
    actor = request.scope.get("username", "")
    level = _actor_level(request)
    imported = {"terms": 0, "metrics": 0}
    pending = 0
    for item in decisions:
        kind = "term" if item["kind"] == "terms" else "metric"
        rev = R.submit_change(
            store, kind=kind, entity_id=R.new_entity_id(), action="create",
            payload=R.full_payload(kind, item), actor=actor, actor_level=level,
            source="import", note="导入", batch_id=batch_id,
        )
        if rev["status"] == R.PENDING:
            pending += 1
        imported[item["kind"]] += 1
    action = (f"导入语义层: 新增 术语={imported['terms']} 指标={imported['metrics']}；"
              f"待审核 {pending}；同名跳过 {sum(report['skip'].values())}；"
              f"冲突 {len(report['conflicts'])}；悬挂 {len(report['dangling'])}")
    audit_action(request, "语义层配置", action)
    logger.info(action)
    return {"status": "ok", "imported": imported, "pending": pending,
            "batch_id": batch_id, "skipped": report["skip"], **report}

# ---- 变更记录（O-7 草稿/审核 + O-8 快照/回滚） ----
#
# ⚠️ 端点前缀留在 `/semantic/` 下（⛔ 不新开一级），否则模块开关关掉时它还在。
# 响应里的 `payload` / `before` **原样**回给前端做改前改后对比；⛔ 后端不拼人话 diff。

@router.get("/semantic/revisions")
async def list_semantic_revisions(request: Request, kind: str = "", entity_id: str = ""):
    """某条目的版本列表（含 pending / rejected），按 id 倒序。"""
    require_permission(request, "semantic")
    from ..semantic import revisions as R

    if not kind or not entity_id:
        raise HTTPException(status_code=400, detail="需要 kind 与 entity_id")
    if kind not in R.KINDS:
        raise HTTPException(status_code=400, detail="kind 只能是 term / metric / relation")
    tenant = get_tenant(request)
    rows = R.list_revisions(tenant, kind, entity_id)
    for r in rows:
        r["version"] = R.version_of(tenant, kind, entity_id, r["id"])
    return {"items": rows, "total": len(rows)}


@router.get("/semantic/revisions/pending")
async def pending_semantic_revisions(request: Request):
    """待审列表。附 `current`（正式表当前值）—— 前端据此画「改前 → 改后」。"""
    require_permission(request, "semantic_review")
    from ..semantic import revisions as R

    tenant = get_tenant(request)
    rows = R.pending_revisions(tenant)
    for r in rows:
        r["current"] = R.current_snapshot(r["entity_kind"], r["entity_id"], tenant)
    return {"items": rows, "total": len(rows)}


@router.post("/semantic/revisions/{rev_id}/approve")
async def approve_semantic_revision(rev_id: int, request: Request):
    require_permission(request, "semantic_review")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(get_tenant(request))
    try:
        out = R.approve(store, rev_id, reviewer=request.scope.get("username", ""))
    except R.RevisionError as e:
        _rev_http(e)
    audit_action(request, "语义层配置",
                 f"审核通过: {out['entity_kind']} {out['entity_id']} {out['action']}；"
                 f"{R.diff_summary(out['entity_kind'], out.get('before'), out.get('payload'))}")
    return {"status": "ok", "revision": out}


@router.post("/semantic/revisions/{rev_id}/reject")
async def reject_semantic_revision(rev_id: int, req: SemanticRevisionReview, request: Request):
    require_permission(request, "semantic_review")
    from ..semantic import revisions as R

    try:
        out = R.reject(rev_id, reviewer=request.scope.get("username", ""),
                       note=req.note, tenant_id=get_tenant(request))
    except R.RevisionError as e:
        _rev_http(e)
    audit_action(request, "语义层配置",
                 f"审核驳回: {out['entity_kind']} {out['entity_id']}；理由: {req.note}")
    return {"status": "ok", "revision": out}


@router.post("/semantic/revisions/{rev_id}/rollback")
async def rollback_semantic_revision(rev_id: int, req: SemanticRevisionReview, request: Request):
    """回滚 = **追加**一条新 revision（review 开则同样进待审）。"""
    require_permission(request, "semantic")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(get_tenant(request))
    try:
        out = R.rollback_to(store, rev_id, actor=request.scope.get("username", ""),
                            actor_level=_actor_level(request), note=req.note)
    except R.RevisionError as e:
        _rev_http(e)
    audit_action(request, "语义层配置",
                 f"回滚: {out['entity_kind']} {out['entity_id']} → "
                 f"{out.get('note', '')}（{out['status']}）")
    return {"status": "ok", "pending": out["status"] == "pending", "revision": out}


@router.post("/semantic/review")
async def set_semantic_review(req: SemanticReviewConfig, request: Request):
    """开/关本空间的语义层审核。

    界面入口：语义层配置弹层里那颗开关（门同权限：`semantic_review`）。
    ⚠️ 关掉**不清 pending**：那些提交是在开着的当时进的，清掉就再也没人找得到
    （与 `GET /semantic` 里「关掉审核后 `pending_count` 照报」同一条口径）。
    """
    require_permission(request, "semantic_review")
    from ..semantic import revisions as R

    tenant = get_tenant(request)
    enabled = R.set_review_enabled(tenant, req.enabled)
    audit_action(request, "语义层配置", f"审核开关 → {'开' if enabled else '关'}")
    return {"review_enabled": enabled, "pending_count": R.pending_count(tenant)}


@router.post("/semantic/presets/{name}")
async def import_preset(name: str, request: Request):
    """导入行业预设包（④ 起改走技能包装配器，响应体**向后兼容**）。

    🔴 **计数口径有一处诚实的修正**：旧实现循环里无条件 `imported["terms"] += 1`，
    那个数字是**循环次数**不是真实新增数 —— 重复导入时明明一行没进库，它照样报
    「导入 30 个术语」，用户看到「导入成功但列表没变（因为本来就有）」。
    现在 `imported` 报**真实新增**，并额外给出 `skipped`（因同名被跳过的）与 `changed`。
    保留 `imported` 这个键名与三元组形状，老调用方不会解析失败。
    """
    require_permission(request, "semantic")
    from ..skill_packs import install
    from ..skill_packs.catalog import pack_id_for

    pack_id = pack_id_for(name)
    if pack_id is None:
        raise HTTPException(status_code=404, detail="预设包不存在")

    result = install(get_tenant(request), pack_id, by=request.scope.get("username", ""))
    if result is None:                                  # 目录与预设不同步，理论上不可达
        raise HTTPException(status_code=404, detail="预设包不存在")

    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置",
          f"导入预设包: {name}, 新增 术语={result['added']['terms']}, "
          f"指标={result['added']['metrics']}, 关联={result['added']['relations']}",
          request.client.host if request.client else "")
    return {
        "status": "ok",
        "name": name,
        "pack_id": pack_id,
        "imported": dict(result["added"]),      # 向后兼容：键名与形状同旧版，值改成真实新增数
        "skipped": result["skipped"],
        "changed": result["changed"],
        "version": result["version"],
    }

@router.post("/semantic/folders/{ftype}")
async def add_folder(ftype: str, req: dict, request: Request):
    """添加术语/指标分组文件夹。ftype: 'terms' | 'metrics'"""
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    name = req.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="名称不能为空")
    folder_type = 'term' if ftype == 'terms' else 'metric'
    if get_semantic_store(get_tenant(request)).add_folder(folder_type, name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"添加文件夹: {ftype}/{name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": name}
    raise HTTPException(status_code=409, detail="分组已存在")

@router.delete("/semantic/folders/{ftype}/{name}")
async def delete_folder(ftype: str, name: str, request: Request):
    """删除分组文件夹。"""
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    folder_type = 'term' if ftype == 'terms' else 'metric'
    if get_semantic_store(get_tenant(request)).delete_folder(folder_type, name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除文件夹: {ftype}/{name}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分组不存在")

@router.post("/semantic/auto-discover")
async def auto_discover_relations(request: Request):
    """从数据库自动发现外键关联。"""
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    connector = get_connector(get_tenant(request))
    tables = connector.get_table_names()
    store = get_semantic_store(get_tenant(request))
    # 🔴 不先加载 ⇒ `store.relations` 是空的 ⇒ 每条外键都被判成「还没有」⇒ 重复插入同一批关联
    store.ensure_loaded()
    discovered = 0
    for table_name in tables:
        try:
            info = connector.get_table_info(table_name)
            for fk in info.foreign_keys:
                from_col = f"{table_name}.{fk['column']}"
                to_col = fk['referred_table'] + "." + (fk.get('referred_column', 'id'))
                # 检查是否已存在
                existing = [r for r in store.relations if r.from_col == from_col and r.to_col == to_col]
                if not existing:
                    store.add_relation(from_col=from_col, to_col=to_col,
                                       join_type="LEFT JOIN",
                                       description=f"自动发现: {table_name} → {fk['referred_table']}")
                    discovered += 1
        except Exception as e:
            logger.warning(f"FK 自动发现失败 (table={table_name}): {e}")
    if discovered > 0:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置",
              f"自动发现关联: {discovered} 条, 共扫描 {len(tables)} 张表",
              request.client.host if request.client else "")
    return {"status": "ok", "discovered": discovered, "note": f"已从 {len(tables)} 张表中发现 {discovered} 条新关联"}

def _actor_level(request: Request) -> int:
    """当前用户角色级别（`>=100` ⇒ 自己提交的改动直接 approved，但仍记 revision）。"""
    return get_role_level(request.scope.get("role", "") or "")


def _submit_change(request: Request, store, *, kind: str, entity_id: str, action: str,
                   payload: dict, note: str = "") -> dict:
    """**三条写路径的唯一入口**（编辑 / 导入 / 回滚之外的两个走这里）。

    review 关 ⇒ 与今天完全一样地写正式表（外加一条历史）；review 开 ⇒ 只进待审。
    异常在这里翻成 HTTP（业务层不 import fastapi，测试可直接断言异常类型）。
    """
    from ..semantic import revisions as R

    try:
        return R.submit_change(
            store, kind=kind, entity_id=entity_id, action=action, payload=payload,
            actor=request.scope.get("username", ""), actor_level=_actor_level(request),
            source="ui", note=note,
        )
    except R.RevisionStale as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    except R.RevisionNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


def _respond_item(existing: dict | None, kind: str, entity_id: str, payload: dict,
                  rev: dict) -> dict:
    """写接口的响应：**形状与旧版一致**（对象本身），另加 `revision` / `pending`。

    ⚠️ review 开时返回的是**正式表当前值**（= `rev.before`），不是刚提交的新值 ——
    否则界面会把一条还没批的改动显示成已生效（判据①在响应层的对应面）。
    """
    from ..semantic import revisions as R

    d = dict(existing or {
        "id": entity_id,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "pack_id": "", "pack_version": "",
    })
    effective = payload if rev.get("status") == R.APPROVED else (rev.get("before") or payload)
    for k in R._FIELDS[kind]:
        if k in effective:
            d[k] = effective[k]
    # 响应形状与旧版逐字一致：`owner` / `version` 在库里是 NULL，但**接口一直回空串**
    # （`Metric.owner: str = ""`）。改成 null 会让老前端把「清除」渲染成 "None"。
    for k in R._EMPTY_AS_NULL:
        if d.get(k) is None:
            d[k] = ""
    d["revision"] = rev
    d["pending"] = rev.get("status") == R.PENDING
    return d


def _rev_http(e: Exception) -> None:
    """业务异常 → HTTP。**抛出**（调用点写法是 `except ...: _rev_http(e)`）。"""
    from ..semantic import revisions as R

    if isinstance(e, R.RevisionNoteRequired):
        raise HTTPException(status_code=400, detail=str(e)) from e
    if isinstance(e, R.RevisionNotFound):
        raise HTTPException(status_code=404, detail=str(e)) from e
    if isinstance(e, R.RevisionStale):
        raise HTTPException(status_code=409, detail=str(e)) from e
    raise HTTPException(status_code=409, detail=str(e)) from e


def _reject_conflict(store, name, aliases, exclude_id: str | None = None) -> None:
    """名字 / 别名撞了别的条目 ⇒ 409（O-10#2）。

    ⚠️ 只在**改到表面形式**时调用：批量移动分类走的是同一个 PUT，它不该被历史冲突卡住。
    """
    from ..semantic.conflicts import conflict_message, find_conflicts

    store.ensure_loaded()
    conflicts = find_conflicts(store, name, aliases, exclude_id=exclude_id)
    if conflicts:
        raise HTTPException(status_code=409, detail=conflict_message(conflicts))


@router.post("/semantic/terms")
async def create_term(req: SemanticTermCreate, request: Request):
    require_permission(request, "semantic")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _reject_conflict(_store, req.name, req.aliases)
    if req.parent_id and _store.term_by_id(req.parent_id) is None:
        raise HTTPException(status_code=404, detail="上级术语不存在")
    # 🔴 id 在**提交时**就固定（判据⑩）：待审通过后正式行必须用同一个 id，
    # 否则「这条待审」与「那条正式行」对不上，版本列表也断。
    eid = R.new_entity_id()
    payload = R.full_payload("term", req.model_dump())
    rev = _submit_change(request, _store, kind="term", entity_id=eid,
                         action="create", payload=payload, note=req.name)
    audit_action(request, "语义层配置", f"创建术语: {req.name}（{rev['status']}，id={eid}）")
    return _respond_item(None, "term", eid, payload, rev)

@router.put("/semantic/terms/{tid}")
async def update_term(tid: str, req: SemanticTermUpdate, request: Request):
    require_permission(request, "semantic")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _payload = req.model_dump(exclude_none=True)
    _old = next((t for t in _store.terms if t.id == tid), None)
    _current = R.current_snapshot("term", tid, get_tenant(request))
    if _current is None:
        raise HTTPException(status_code=404, detail="术语不存在")
    if "parent_id" in _payload:
        # 层级改动两条闸：上级必须存在（404）、不能挂到自己或自己的下级下（409 成环）。
        # 🔴 放在提交时而不是「审核通过时」：待审的人必须当场知道挂错了，而不是批准时才发现。
        _pid = _payload.get("parent_id") or ""
        if _pid:
            if _store.term_by_id(_pid) is None:
                raise HTTPException(status_code=404, detail="上级术语不存在")
            if _store.would_create_cycle(tid, _pid):
                raise HTTPException(status_code=409, detail="不能把术语挂到它自己或它的下级下面（会成环）")
    if "name" in _payload or "aliases" in _payload:
        # 只改了一半也要拿两边的值拼出最终形状再判（PUT 里 name 缺省 = 沿用旧的）
        _reject_conflict(_store,
                         _payload.get("name", getattr(_old, "name", "") if _old else ""),
                         _payload.get("aliases", getattr(_old, "aliases", "") if _old else ""),
                         exclude_id=tid)
    # PUT 语义 = 没传的字段不改 ⇒ 目标全量 = 当前值 + 本次改动
    payload = R.full_payload("term", {**_current, **_payload})
    rev = _submit_change(request, _store, kind="term", entity_id=tid,
                         action="update", payload=payload)
    audit_action(request, "语义层配置",
                 f"更新术语: {payload['name']} (id={tid}, {rev['status']})；"
                 f"{R.diff_summary('term', rev.get('before'), payload)}")
    return _respond_item(_old.to_dict() if _old else None, "term", tid, payload, rev)

@router.delete("/semantic/terms/{tid}")
async def delete_term(tid: str, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    rev = _submit_change(request, _store, kind="term", entity_id=tid,
                         action="delete", payload={})
    audit_action(request, "语义层配置", f"删除术语: id={tid}（{rev['status']}）")
    return {"status": "ok", "pending": rev["status"] == "pending", "revision": rev}


# ── 术语互斥（语义层 ②）────────────────────────────────────────────────────

@router.post("/semantic/exclusions")
async def create_exclusion(req: dict, request: Request):
    """手工加一对互斥。**不进审核流**：它不改任何取数口径，只是给提示词加一句约束，
    让两条「待审」拖住它没有意义（审核面管的是口径变更，见 `semantic/revisions.py`）。

    顺序无关：`store.add_exclusion` 内部归一成 `(小 id, 大 id)`，所以 (A,B) 与 (B,A)
    是同一行，不会出现「说两遍、删一条还剩一条」。
    """
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(get_tenant(request))
    store.ensure_loaded()
    a = str(req.get("a_term_id") or "").strip()
    b = str(req.get("b_term_id") or "").strip()
    if not a or not b:
        raise HTTPException(status_code=400, detail="a_term_id 与 b_term_id 都不能为空")
    if a == b:
        raise HTTPException(status_code=400, detail="同一条术语不能与自己互斥")
    known = {t.id for t in store.terms}
    missing = [x for x in (a, b) if x not in known]
    if missing:
        raise HTTPException(status_code=404, detail=f"术语不存在：{missing}")
    dup = store.find_exclusion(a, b)
    if dup is not None:
        # 🔴 报 409 而不是静默返回已有那条：界面上「保存了但列表没多一条」看起来像丢数据。
        raise HTTPException(status_code=409, detail="这两条术语已经互斥")
    item = store.add_exclusion(a, b, reason=str(req.get("reason") or ""))
    if item is None:
        raise HTTPException(status_code=400, detail="互斥关系不成立")
    names = {t.id: t.name for t in store.terms}
    audit_action(request, "语义层配置",
                 f"新增互斥: {names.get(a, a)} × {names.get(b, b)}")
    return {"status": "ok", "item": {
        "id": item.id, "a_term_id": item.a_term_id, "b_term_id": item.b_term_id,
        "a_name": names.get(item.a_term_id, ""), "b_name": names.get(item.b_term_id, ""),
        "reason": item.reason, "pack_id": item.pack_id, "pack_version": item.pack_version,
        "created_at": item.created_at,
    }}


@router.delete("/semantic/exclusions/{xid}")
async def delete_exclusion(xid: str, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store

    store = get_semantic_store(get_tenant(request))
    if not store.delete_exclusion(xid):
        raise HTTPException(status_code=404, detail="互斥关系不存在")
    audit_action(request, "语义层配置", f"删除互斥: id={xid}")
    return {"status": "ok"}


def _check_metric_source(payload: dict) -> None:
    """SQL 型指标在**保存时**做结构校验（形状，不判表是否存在 —— 指标不绑数据源）。

    🔴 保存端点本身从来不做 `expr` 校验（唯一的结构体检是 `GET /semantic/lint` 的
    非阻断提示），所以这里必须自己拦：一条 `DELETE` 或带注释的 SQL 存进去，
    要等到某天定时报告跑起来才会炸，而那时没人看见。
    表是否存在这条要等执行时再判（`build_metric_sql` 有目录可用）。

    ⚠️ **顺手把注释与结尾分号剥掉并写回 payload**（`normalize` 里那份词法级扫描）：
    用户抱怨的是"每条 SQL 都带注释、每条都要手删"。剥完再去校验，存进去的那份
    == 执行的那份 == ⇪ 弹窗里显示的那份，三处对得上。
    """
    kind = str(payload.get("source_kind") or "").strip().lower() or "table"
    if kind != "sql":
        return
    from ..semantic import sql_metric as SM
    try:
        payload["sql_text"] = SM.validate(payload.get("sql_text") or "", None)
    except SM.SqlMetricError as e:
        raise HTTPException(status_code=400, detail=f"SQL 不合规：{e}") from e


@router.post("/semantic/metrics")
async def create_metric(req: SemanticMetricCreate, request: Request):
    require_permission(request, "semantic")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _reject_conflict(_store, req.name, req.aliases)
    eid = R.new_entity_id()
    payload = R.full_payload("metric", req.model_dump())
    _check_metric_source(payload)
    rev = _submit_change(request, _store, kind="metric", entity_id=eid,
                         action="create", payload=payload, note=req.name)
    audit_action(request, "语义层配置", f"创建指标: {req.name}（{rev['status']}，id={eid}）")
    return _respond_item(None, "metric", eid, payload, rev)

@router.put("/semantic/metrics/{mid}")
async def update_metric(mid: str, req: SemanticMetricUpdate, request: Request):
    require_permission(request, "semantic")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _payload = req.model_dump(exclude_none=True)
    _old = next((m for m in _store.metrics if m.id == mid), None)
    _current = R.current_snapshot("metric", mid, get_tenant(request))
    if _current is None:
        raise HTTPException(status_code=404, detail="指标不存在")
    if "name" in _payload or "aliases" in _payload:
        _reject_conflict(_store,
                         _payload.get("name", getattr(_old, "name", "") if _old else ""),
                         _payload.get("aliases", getattr(_old, "aliases", "") if _old else ""),
                         exclude_id=mid)
    payload = R.full_payload("metric", {**_current, **_payload})
    _check_metric_source(payload)
    rev = _submit_change(request, _store, kind="metric", entity_id=mid,
                         action="update", payload=payload)
    audit_action(request, "语义层配置",
                 f"更新指标: {payload['name']} (id={mid}, {rev['status']})；"
                 f"{R.diff_summary('metric', rev.get('before'), payload)}")
    return _respond_item(_old.to_dict() if _old else None, "metric", mid, payload, rev)

@router.delete("/semantic/metrics/{mid}")
async def delete_metric(mid: str, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    rev = _submit_change(request, _store, kind="metric", entity_id=mid,
                         action="delete", payload={})
    audit_action(request, "语义层配置", f"删除指标: id={mid}（{rev['status']}）")
    return {"status": "ok", "pending": rev["status"] == "pending", "revision": rev}

@router.post("/semantic/relations")
async def create_relation(req: SemanticRelationCreate, request: Request):
    require_permission(request, "semantic")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _store.ensure_loaded()
    # 与 `add_relation` 同款去重：同一条 (from, to) 只留一行（重复导入预设包时关联成倍增长的旧坑）。
    dup = next((r for r in _store.relations
                if r.from_col == req.from_col and r.to_col == req.to_col), None)
    if dup is not None:
        return dup.to_dict()
    eid = R.new_entity_id()
    payload = R.full_payload("relation", req.model_dump())
    rev = _submit_change(request, _store, kind="relation", entity_id=eid,
                         action="create", payload=payload)
    audit_action(request, "语义层配置",
                 f"创建关联: {req.from_col} → {req.to_col}（{rev['status']}，id={eid}）")
    return _respond_item(None, "relation", eid, payload, rev)

@router.put("/semantic/relations/{rid}")
async def update_relation(rid: str, req: SemanticRelationUpdate, request: Request):
    require_permission(request, "semantic")
    from ..semantic import revisions as R
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _old = next((r for r in _store.relations if r.id == rid), None)
    _current = R.current_snapshot("relation", rid, get_tenant(request))
    if _current is None:
        raise HTTPException(status_code=404, detail="关联不存在")
    payload = R.full_payload("relation", {**_current, **req.model_dump(exclude_none=True)})
    rev = _submit_change(request, _store, kind="relation", entity_id=rid,
                         action="update", payload=payload)
    audit_action(request, "语义层配置",
                 f"更新关联: id={rid}（{rev['status']}）；"
                 f"{R.diff_summary('relation', rev.get('before'), payload)}")
    return _respond_item(_old.to_dict() if _old else None, "relation", rid, payload, rev)

@router.delete("/semantic/relations/{rid}")
async def delete_relation(rid: str, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    rev = _submit_change(request, _store, kind="relation", entity_id=rid,
                         action="delete", payload={})
    audit_action(request, "语义层配置", f"删除关联: id={rid}（{rev['status']}）")
    return {"status": "ok", "pending": rev["status"] == "pending", "revision": rev}
