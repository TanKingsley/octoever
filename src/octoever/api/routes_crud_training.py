"""标注管理 + Few-shot 示例管理。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..fewshot.store import FewShotExample
from ..utils.permissions import require_permission
from .deps import get_annotation_store, get_fewshot_store, get_fewshot_retriever, get_tenant
from .schemas import (
    AnnotationCreate, AnnotationListOut, AnnotationOut, AnnotationUpdate,
    TrainBatchRequest, TrainExampleRequest,
)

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

@router.get("/examples")
async def list_examples(request: Request, tag: str | None = None):
    store = get_fewshot_store(get_tenant(request))
    if tag:
        return [e.to_dict() for e in store.search_by_tag(tag)]
    return [e.to_dict() for e in store.list_all()]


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
    store = get_fewshot_store(get_tenant(request))
    if store.remove(example_id):
        store.save()
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "示例管理", f"删除示例: id={example_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": example_id}
    raise HTTPException(status_code=404, detail="Example not found")
