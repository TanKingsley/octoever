"""Prompt 模板管理。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..prompt.store import PromptTemplateStore
from ..utils.permissions import require_permission
from .deps import get_prompt_store, get_tenant
from .schemas import PromptTemplateCreate, PromptTemplateOut, PromptTemplateUpdate, PromptVariablesOut

router = APIRouter()


@router.get("/prompts/variables", response_model=PromptVariablesOut)
async def prompt_variables(request: Request):
    return PromptVariablesOut(variables=PromptTemplateStore.get_variables())


@router.get("/prompts", response_model=list[PromptTemplateOut])
async def list_prompts(request: Request):
    store = get_prompt_store(get_tenant(request))
    return [PromptTemplateOut(**t.to_dict()) for t in store.list_all()]


@router.post("/prompts", response_model=PromptTemplateOut)
async def create_prompt(req: PromptTemplateCreate, request: Request):
    require_permission(request, "template")
    store = get_prompt_store(get_tenant(request))
    tpl = store.create(
        name=req.name, system_prompt=req.system_prompt,
        user_prompt=req.user_prompt, description=req.description,
        is_default=req.is_default,
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"创建 Prompt 模板: {tpl.name}",
          request.client.host if request.client else "")
    return PromptTemplateOut(**tpl.to_dict())


@router.get("/prompts/{tpl_id}", response_model=PromptTemplateOut)
async def get_prompt(request: Request, tpl_id: str):
    store = get_prompt_store(get_tenant(request))
    tpl = store.get(tpl_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    return PromptTemplateOut(**tpl.to_dict())


@router.put("/prompts/{tpl_id}", response_model=PromptTemplateOut)
async def update_prompt(tpl_id: str, req: PromptTemplateUpdate, request: Request):
    require_permission(request, "template")
    store = get_prompt_store(get_tenant(request))
    kwargs = {k: v for k, v in req.model_dump().items() if v is not None}
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    tpl = store.update(tpl_id, **kwargs)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"更新 Prompt 模板: {tpl.name}",
          request.client.host if request.client else "")
    return PromptTemplateOut(**tpl.to_dict())


@router.delete("/prompts/{tpl_id}")
async def delete_prompt(tpl_id: str, request: Request):
    require_permission(request, "template")
    if tpl_id == "builtin_default":
        raise HTTPException(status_code=400, detail="Cannot delete builtin default template")
    store = get_prompt_store(get_tenant(request))
    if store.delete(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"删除 Prompt 模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "deleted", "id": tpl_id}
    raise HTTPException(status_code=404, detail="Prompt template not found")


@router.post("/prompts/{tpl_id}/default")
async def set_default_prompt(tpl_id: str, request: Request):
    require_permission(request, "template")
    store = get_prompt_store(get_tenant(request))
    if store.set_default(tpl_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "配置变更", f"设置默认 Prompt 模板: id={tpl_id}",
              request.client.host if request.client else "")
        return {"status": "ok", "id": tpl_id, "is_default": True}
    raise HTTPException(status_code=404, detail="Prompt template not found")
