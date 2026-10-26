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
from ..utils.permissions import require_permission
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
    SemanticRelationCreate, SemanticRelationUpdate,
    SQLResult, SchemaInfo,
    TrainBatchRequest, TrainExampleRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/semantic")
async def get_semantic(request: Request):
    """获取语义层完整配置。"""
    from ..semantic.store import get_semantic_store
    store = get_semantic_store(get_tenant(request))
    return {
        "terms": [t.to_dict() for t in store.terms],
        "metrics": [m.to_dict() for m in store.metrics],
        "relations": [r.to_dict() for r in store.relations],
        "term_folders": store.term_folders,
        "metric_folders": store.metric_folders,
    }

@router.get("/semantic/dictionary")
async def metric_dictionary(request: Request):
    """指标字典（业务侧浏览）：只返回已发布指标，按分类分组。

    与 GET /semantic 的区别：/semantic 是数据团队全量配置（含草稿指标），
    dictionary 是业务(viewer)前门，无 require_permission，仅已发布、仅字典字段。
    """
    from ..semantic.store import get_semantic_store
    store = get_semantic_store(get_tenant(request))
    role = request.scope.get("role", "viewer")
    # 指标级 ACL：published 且对当前角色可见（visible_roles 白名单 + 草稿拦截）
    metrics = [m for m in store.metrics if m.published and m.visible_to(role)]
    # 口径治理字段（P1a）：随字典一起下发；⛔ 不进提示词（that 是 resolver.to_prompt 的白名单）
    fields = ("id", "name", "aliases", "definition", "expr", "default_table",
              "default_filter", "format", "target", "category", "owner", "version",
              "time_column", "group_columns")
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
    wb = openpyxl.Workbook()
    # Terms sheet
    ws1 = wb.active; ws1.title = "术语"
    ws1.append(["名称", "别名", "定义", "SQL片段", "分组", "标签"])
    for t in store.terms: ws1.append([t.name, t.aliases, t.definition, t.sql_fragment, t.category, t.tags])
    # Metrics sheet（定义/发布 = 指标字典字段，可见角色 = 指标级 ACL；导入同列位回读）
    ws2 = wb.create_sheet("指标")
    ws2.append(["名称", "别名", "表达式", "默认表", "默认过滤", "格式", "目标值", "分组", "定义", "发布", "可见角色"])
    for m in store.metrics: ws2.append([m.name, m.aliases, m.expr, m.default_table, m.default_filter, m.format, m.target, m.category, m.definition, "是" if m.published else "否", ",".join(m.visible_roles) if m.visible_roles else ""])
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

    imported = {"terms": 0, "metrics": 0}
    for item in decisions:
        if item["kind"] == "terms":
            store.add_term(item["name"], aliases=item.get("aliases", ""),
                           definition=item.get("definition", ""),
                           sql_fragment=item.get("sql_fragment", ""),
                           category=item.get("category", ""), tags=item.get("tags", ""))
        else:
            store.add_metric(item["name"], aliases=item.get("aliases", ""),
                             expr=item.get("expr", ""), default_table=item.get("default_table", ""),
                             default_filter=item.get("default_filter", ""),
                             format=item.get("format", ""), target=item.get("target", ""),
                             category=item.get("category", ""), definition=item.get("definition", ""),
                             published=item.get("published", True),
                             visible_roles=item.get("visible_roles") or [])
        imported[item["kind"]] += 1
    action = (f"导入语义层: 新增 术语={imported['terms']} 指标={imported['metrics']}；"
              f"同名跳过 {sum(report['skip'].values())}；冲突 {len(report['conflicts'])}；"
              f"悬挂 {len(report['dangling'])}")
    audit_action(request, "语义层配置", action)
    logger.info(action)
    return {"status": "ok", "imported": imported, "skipped": report["skip"], **report}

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
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _reject_conflict(_store, req.name, req.aliases)
    t = _store.add_term(req.name, **req.model_dump(exclude={"name"}))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置", f"创建术语: {req.name}",
          request.client.host if request.client else "")
    return t.to_dict()

@router.put("/semantic/terms/{tid}")
async def update_term(tid: str, req: SemanticTermUpdate, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _payload = req.model_dump(exclude_none=True)
    if "name" in _payload or "aliases" in _payload:
        # 只改了一半也要拿两边的值拼出最终形状再判（PUT 里 name 缺省 = 沿用旧的）
        _old = next((t for t in _store.terms if t.id == tid), None)
        _reject_conflict(_store,
                         _payload.get("name", getattr(_old, "name", "") if _old else ""),
                         _payload.get("aliases", getattr(_old, "aliases", "") if _old else ""),
                         exclude_id=tid)
    t = _store.update_term(tid, **_payload)
    if t:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"更新术语: {t.name} (id={tid})",
              request.client.host if request.client else "")
        return t.to_dict()
    raise HTTPException(status_code=404, detail="术语不存在")

@router.delete("/semantic/terms/{tid}")
async def delete_term(tid: str, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    if get_semantic_store(get_tenant(request)).delete_term(tid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除术语: id={tid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="术语不存在")

@router.post("/semantic/metrics")
async def create_metric(req: SemanticMetricCreate, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _reject_conflict(_store, req.name, req.aliases)
    m = _store.add_metric(req.name, **req.model_dump(exclude={"name"}))
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置", f"创建指标: {req.name}",
          request.client.host if request.client else "")
    return m.to_dict()

@router.put("/semantic/metrics/{mid}")
async def update_metric(mid: str, req: SemanticMetricUpdate, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    _store = get_semantic_store(get_tenant(request))
    _payload = req.model_dump(exclude_none=True)
    if "name" in _payload or "aliases" in _payload:
        _old = next((m for m in _store.metrics if m.id == mid), None)
        _reject_conflict(_store,
                         _payload.get("name", getattr(_old, "name", "") if _old else ""),
                         _payload.get("aliases", getattr(_old, "aliases", "") if _old else ""),
                         exclude_id=mid)
    m = _store.update_metric(mid, **_payload)
    if m:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"更新指标: {m.name} (id={mid})",
              request.client.host if request.client else "")
        return m.to_dict()
    raise HTTPException(status_code=404, detail="指标不存在")

@router.delete("/semantic/metrics/{mid}")
async def delete_metric(mid: str, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    if get_semantic_store(get_tenant(request)).delete_metric(mid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除指标: id={mid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="指标不存在")

@router.post("/semantic/relations")
async def create_relation(req: SemanticRelationCreate, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    r = get_semantic_store(get_tenant(request)).add_relation(**req.model_dump())
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "语义层配置",
          f"创建关联: {r.from_col} \u2192 {r.to_col}",
          request.client.host if request.client else "")
    return r.to_dict()

@router.put("/semantic/relations/{rid}")
async def update_relation(rid: str, req: SemanticRelationUpdate, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    r = get_semantic_store(get_tenant(request)).update_relation(rid, **req.model_dump(exclude_none=True))
    if r:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"更新关联: id={rid}",
              request.client.host if request.client else "")
        return r.to_dict()
    raise HTTPException(status_code=404, detail="关联不存在")

@router.delete("/semantic/relations/{rid}")
async def delete_relation(rid: str, request: Request):
    require_permission(request, "semantic")
    from ..semantic.store import get_semantic_store
    if get_semantic_store(get_tenant(request)).delete_relation(rid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "语义层配置", f"删除关联: id={rid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="关联不存在")
