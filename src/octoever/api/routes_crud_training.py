"""标注管理 + Few-shot 示例管理。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..fewshot import curation
from ..fewshot.curation import CURATED_TAG, UNVERIFIED_TAG
from ..fewshot.store import FewShotExample
from ..utils.permissions import require_permission
from .deps import (
    get_annotation_store, get_fewshot_retriever, get_fewshot_store,
    get_schema_whitelist, get_tenant, get_validator,
)
from .schemas import (
    AnnotationCreate, AnnotationListOut, AnnotationOut, AnnotationUpdate,
    ExampleUpdateRequest, TrainBatchRequest, TrainExampleRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# ══ Annotations ══

@router.get("/annotations", response_model=AnnotationListOut)
async def list_annotations(request: Request, 
    limit: int = 50, offset: int = 0, status: str | None = None,
    search: str = "", min_rating: int = 0,
):
    store = get_annotation_store(get_tenant(request))
    entries = store.list_all(limit=limit, offset=offset, status=status, search=search, min_rating=min_rating)
    return AnnotationListOut(
        entries=[AnnotationOut(**e.to_dict()) for e in entries],
        total=store.count(status=status), stats=store.stats(),
    )


@router.post("/annotations", response_model=AnnotationOut)
async def create_annotation(req: AnnotationCreate, request: Request):
    require_permission(request, "template")
    store = get_annotation_store(get_tenant(request))
    entry = store.add(question=req.question, original_sql=req.original_sql, tags=req.tags)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "标注管理",
          f"创建标注: {entry.id}, question={req.question[:50]}...",
          request.client.host if request.client else "")
    return AnnotationOut(**entry.to_dict())


@router.put("/annotations/{entry_id}", response_model=AnnotationOut)
async def update_annotation(entry_id: str, req: AnnotationUpdate, request: Request):
    require_permission(request, "template")
    store = get_annotation_store(get_tenant(request))
    kwargs = {k: v for k, v in req.model_dump().items() if v is not None}
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    entry = store.update(entry_id, **kwargs)
    if entry is None:
        raise HTTPException(status_code=404, detail="Annotation not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "标注管理",
          f"更新标注: {entry_id}, status={entry.status}",
          request.client.host if request.client else "")
    return AnnotationOut(**entry.to_dict())


@router.delete("/annotations/{entry_id}")
async def delete_annotation(entry_id: str, request: Request):
    require_permission(request, "template")
    store = get_annotation_store(get_tenant(request))
    if store.delete(entry_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "标注管理", f"删除标注: id={entry_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": entry_id}
    raise HTTPException(status_code=404, detail="Annotation not found")


@router.get("/annotations/export")
async def export_annotations(request: Request, status: str | None = None):
    store = get_annotation_store(get_tenant(request))
    status_list = [s.strip() for s in status.split(",")] if status else None
    data = store.export_training_data(status_filter=status_list)
    return {"count": len(data), "data": data}


# ══ Few-shot examples ══

def _source_of(example: FewShotExample, favs: dict | None) -> dict:
    """这条语料**是哪儿来的** —— 语料屏上光看 `md5[:10]` 的 id 什么也看不出来。

    ⚠️ 三档判据里 `fav:` 优先于 `auto`：`curation.ingest_favorite` 收进来的条目带
    `fav:` + `curated`，而被编辑过的 auto 条目带 `curated` 却**没有** `fav:` ⇒ 后者是
    「手工」，不是「策展」。前端徽标必须读这里、⛔ 别再用自己那套 `isCurated()` 猜。

    🔴 **`favs is None`（收藏侧读失败）与 `fav is None`（收藏真被删了）必须分开报**：
    两者都归成 `missing` 的话，一次 meta 库抖动就会让语料屏显示「来源收藏已删除」，
    用户据此去删掉一条其实好好的条目 —— 降级信息比没有信息更危险。
    这一档叫 `unknown`（「有来源，只是这次查不到」）。

    🔴 **没有「收录时间」这个字段**（`fewshot_examples` 表和 `FewShotExample` 都没有
    `created_at`）⇒ 时间只能给 `Favorite.created_at`，文案写**「收藏于」**不是「收录于」。
    真要收录时间 = 加列 + 迁移，本批不做。
    """
    fav_id = curation.favorite_id_of(example)
    if not fav_id:
        if "auto_agent" in (example.tags or []):
            return {"kind": "auto_agent"}
        if "auto" in (example.tags or []):
            return {"kind": "auto"}
        return {"kind": "manual"}
    if favs is None:
        return {"kind": "curated", "favorite_id": fav_id, "unknown": True}
    fav = favs.get(fav_id)
    if fav is None:
        # 收藏被删了（出库那条路径失效过一次），语料条目成了孤儿 —— 如实说，别装成正常。
        return {"kind": "curated", "favorite_id": fav_id, "missing": True}
    return {"kind": "curated", "favorite_id": fav_id, "name": fav.name,
            "group": fav.group, "published": bool(fav.published),
            "favorited_at": fav.created_at}


@router.get("/examples")
async def list_examples(request: Request, tag: str | None = None):
    # 原先**零权限门** ⇒ viewer 也能读走整个空间的语料（含全部业务问题的 SQL）。
    # 语料屏本身就要 `template`，读面与写面同档。
    require_permission(request, "template")
    tenant_id = get_tenant(request)
    store = get_fewshot_store(tenant_id)
    # 来源标注：一次 list_all() 收成 {id: fav}，内存比对（照 `curated_fav_ids` 的口径，
    # 认领靠 `fav:` 标签而不是 md5 id）。收藏不存在时不让整条路由 404 —— 孤儿条目照常列出。
    from ..utils.favorites_store import get_favorites_store
    favs: dict | None = None
    try:
        favs = {f.id: f for f in get_favorites_store(tenant_id).list_all()}
    except Exception as e:  # noqa: BLE001
        # 保持 `None`（而不是 `{}`）—— 见 `_source_of`：空字典会被误读成「收藏真被删了」。
        logger.warning(f"语料来源标注：读取收藏失败，本批来源标成 unknown: {e}")

    def _dump(e: FewShotExample) -> dict:
        d = e.to_dict()
        d["source"] = _source_of(e, favs)
        return d

    # 🔴 两个分支都要带 source —— 只改一个会让 `?tag=` 回来的条目形状不同（前端按形状读）。
    if tag:
        return [_dump(e) for e in store.search_by_tag(tag)]
    return [_dump(e) for e in store.list_all()]


@router.post("/examples")
async def add_example(req: TrainExampleRequest, request: Request):
    require_permission(request, "template")
    store = get_fewshot_store(get_tenant(request))
    retriever = get_fewshot_retriever(get_tenant(request))
    example = FewShotExample(
        question=req.question, sql=req.sql,
        description=req.description, tags=[req.tag] if req.tag else [],
    )
    store.add(example)
    store.save()
    await retriever.add_example(example)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理", f"添加示例: {example.id}, question={req.question[:50]}...",
          request.client.host if request.client else "")
    return {"status": "ok", "id": example.id}


@router.put("/examples/{example_id}")
async def update_example(example_id: str, req: ExampleUpdateRequest, request: Request):
    """编辑一条语料示例的问答内容（问题 / SQL）。

    为什么必须有它：语料每天在被检索，而内容写错了**今天唯一的修法是删掉重来**。可编辑
    是「语料真的用起来」的前提 —— 一份只能删不能改的语料，没人会去维护它。

    🔴 **沿用旧 id（`id=old.id`），这是本接口的中心决策。** 让 id 随内容重新 md5 会退化成
    「删旧向量 → 删旧行 → 插新行 → 写新向量」四步，任一步死掉都留下幽灵（索引有、DB 没有，
    语料屏上既看不见也删不掉）。沿用 id ⇒ 向量侧只是**一次 upsert 覆盖**，中间态窗口消失。

    ⚠️ 认下来的代价：id 从此不再等于内容的 md5。`FewShotStore.add_auto` 里那条
    `existing.id == example.id` 的守卫因此退化成「同 id」近似 —— 只影响 auto 桶（用户问答已
    不召回它，见 `retriever.retrieve_prompt`）。⛔ **别把它当内容哈希用**。
    """
    require_permission(request, "template")
    tenant_id = get_tenant(request)
    store = get_fewshot_store(tenant_id)
    old = store.get(example_id)
    if old is None:
        raise HTTPException(status_code=404, detail="Example not found")

    question = req.question.strip() if req.question is not None else None
    sql = req.sql.strip() if req.sql is not None else None
    if question is None and sql is None:
        raise HTTPException(status_code=400, detail="没有问题或 SQL 需要更新")
    # 🔴 显式传了空串 ≠ 没传：用户是想清空它。空 question 会让 Chroma 的 document 变空
    # ⇒ 这条示例**从此永远召不回**（静默失效），所以宁可 400。
    if question is not None and not question:
        raise HTTPException(status_code=400, detail="问题不能为空")
    if sql is not None and not sql:
        raise HTTPException(status_code=400, detail="SQL 不能为空")

    new_question = question if question is not None else old.question
    new_sql = sql if sql is not None else old.sql
    warnings: list[str] = []
    new_tags = list(old.tags or [])

    if sql is not None:
        # 与「发布收藏入语料」同口径：只有语法是库无关的、能机械硬拦；表/字段只警告。
        validator = get_validator()
        syn = validator.validate_syntax(new_sql)
        if not syn.is_valid:
            raise HTTPException(status_code=400,
                                detail="SQL 语法错误: " + "；".join(syn.errors[:3]))
        table_names, schema_columns = get_schema_whitelist(tenant_id)
        if table_names or schema_columns:
            res = validator.validate(new_sql, table_names, schema_columns)
            if res.is_valid:
                new_tags = [t for t in new_tags if t != UNVERIFIED_TAG]
            else:
                warnings = list(res.errors)
                if UNVERIFIED_TAG not in new_tags:
                    new_tags.append(UNVERIFIED_TAG)
        else:
            # 🔴 白名单为空 = 读 schema 失败（`deps.get_schema_whitelist` 有意不 fail-closed，
            #    失败时返回空集）⇒ **不许摘掉旧的 `unverified`**。否则一次连接抖动就把
            #    「当初没核过」的标记洗白，而且再也补不回来。
            logger.info("语料编辑：schema 白名单为空，保留原 unverified 标记。id=%s", example_id)

    # auto 条目一旦被人编辑 ⇒ 提升为人工。不改的话它仍落在自动桶里，而按新召回口径
    # 自动示例**不进用户问答池** ⇒ 这次编辑等于白做。
    if "auto" in new_tags or "auto_agent" in new_tags:
        new_tags = [t for t in new_tags if t not in ("auto", "auto_agent")]
        if CURATED_TAG not in new_tags:
            new_tags.append(CURATED_TAG)

    # ① 写回来源收藏（三档边界见下）。顺序 = 收藏 → 语料 DB → 向量，与入库不变式同向。
    from ..utils.favorites_store import get_favorites_store
    fstore = get_favorites_store(tenant_id)
    fav_id = curation.favorite_id_of(old)
    source_state = "none"
    if fav_id:
        fav = fstore.get(fav_id)
        if fav is None:
            source_state = "missing"        # 收藏被删了：只改语料
        elif not fav.published:
            # 🔴 下架是 editor（40 级）的显式决定 —— 不能让它成为「用 60 级的编辑去改一条
            #    刚下架的内容」的通道，否则下次补收/重新发布会把用户从没审过的新内容推给业务侧。
            source_state = "unpublished"
        else:
            source_state = "ok"
            # ⛔ 只写 question/sql：`name` 是用户自定义的收藏标题，`published` 更不能碰。
            fstore.update(fav_id, question=new_question, sql=new_sql)

    # ② 语料 DB 生效（整对象覆盖 ⇒ `tables`/`description` 必须带上，漏了就是静默丢字段）
    new_ex = FewShotExample(
        id=old.id,
        question=new_question,
        sql=new_sql,
        tables=list(old.tables or []),
        description=old.description or "",
        tags=new_tags,
    )
    store.add(new_ex)
    store.save()

    # ③ 向量后写。失败**不 500** —— DB 已是新内容，只丢索引（良性方向，重建索引可修复）。
    #    但必须如实回报：`retrieve()` 是从 Chroma 的 documents/metadatas 反解内容的、
    #    **不读 DB** ⇒ 这是一个「屏幕对、模型错」的可造状态，静默就是模型一直用旧 SQL。
    out: dict = {"status": "ok", "id": old.id, "warnings": warnings,
                 "source_state": source_state, "indexed": True}
    try:
        await get_fewshot_retriever(tenant_id).add_example(new_ex)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"语料编辑：向量写入失败(可重建索引修复): id={old.id}, {e}")
        out["indexed"] = False
        out["reason"] = "retriever_error"
        out["detail"] = f"已保存，但向量索引写入失败（{e}）；模型仍在用旧内容，请在语料屏点「重建索引」"

    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理",
          f"编辑示例: {example_id}, source={source_state}, indexed={out['indexed']}",
          request.client.host if request.client else "")
    return out


@router.post("/examples/batch")
async def add_examples_batch(req: TrainBatchRequest, request: Request):
    require_permission(request, "template")
    store = get_fewshot_store(get_tenant(request))
    retriever = get_fewshot_retriever(get_tenant(request))
    examples = [
        FewShotExample(question=ex.question, sql=ex.sql, tags=[req.tag] if req.tag else [])
        for ex in req.examples
    ]
    store.add_batch(examples)
    store.save()
    await retriever.build_index(examples)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理", f"批量添加示例: {len(examples)} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "count": len(examples)}


@router.delete("/examples/{example_id}")
async def delete_example(example_id: str, request: Request):
    require_permission(request, "template")
    tenant_id = get_tenant(request)
    store = get_fewshot_store(tenant_id)
    if store.remove(example_id):
        store.save()
        # 🔴 补上向量删除（原先**只删库不删索引** ⇒ 条目在语料屏上没了、却仍在被检索，
        #    即「幽灵示例」。这就是既有 bug）。顺序照尾沿不变式：向量先删、DB 后落。
        await get_fewshot_retriever(tenant_id).remove_example(example_id)
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "示例管理", f"删除示例: id={example_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": example_id}
    raise HTTPException(status_code=404, detail="Example not found")


@router.post("/examples/rebuild-index")
async def rebuild_examples_index(request: Request):
    """硬重建向量索引：删集合 → 全量重灌。返回入库条数。

    这是清掉**历史幽灵向量**（绕过索引删掉的条目、换 embedding 模型后的旧向量）的唯一手段
    —— `build_index` 是纯 upsert，重跑一次清不掉任何东西。
    """
    require_permission(request, "template")
    tenant_id = get_tenant(request)
    count = await get_fewshot_retriever(tenant_id).rebuild_index()
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理", f"重建语料索引: {count} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "count": count}


@router.post("/examples/sync")
async def sync_curated_examples(request: Request):
    """补收：把「已发布、但不在语料里」的收藏收进来。

    为什么必须有它：入语料只发生在**发布那一刻**，而发布只要 editor+。所以
    「editor 先发布（未收录）→ 事后升为 analyst」这条路径**没有别的修复手段**。
    幂等 —— `curation.ingest_favorite` 按 `fav:` 标签先清后插，重复点不会产生重复条目。
    """
    require_permission(request, "template")
    tenant_id = get_tenant(request)
    from ..utils.favorites_store import get_favorites_store
    fstore = get_favorites_store(tenant_id)
    store = get_fewshot_store(tenant_id)
    retriever = get_fewshot_retriever(tenant_id)
    validator = get_validator()
    table_names, schema_columns = get_schema_whitelist(tenant_id)

    have = curation.curated_fav_ids(store)
    ingested = skipped = 0
    details: list[dict] = []
    for fav in fstore.list_all(published=True):
        if fav.id in have:
            continue
        res = await curation.ingest_favorite(
            fav=fav, store=store, retriever=retriever, validator=validator,
            table_names=table_names, schema_columns=schema_columns,
        )
        if res.get("action") == "ingested":
            ingested += 1
        else:
            skipped += 1
        details.append({"fav_id": fav.id, "name": fav.name, **res})
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "示例管理",
          f"补收已发布收藏入语料: 收录 {ingested} 条、跳过 {skipped} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "ingested": ingested, "skipped": skipped, "details": details}
