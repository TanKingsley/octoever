"""Prompt 模板管理。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..prompt.store import PromptTemplateStore
from ..utils.permissions import require_permission
from .deps import get_prompt_store, get_tenant
from .schemas import (
    PromptTemplateCreate,
    PromptTemplateOut,
    PromptTemplateRollbackRequest,
    PromptTemplateUpdate,
    PromptTemplateUpdateOut,
    PromptVariablesOut,
)

router = APIRouter()

#: 历史里每版给前端看的摘要长度（全文可能有几 KB × 50 版 ⇒ 别整包下发）。
_PREVIEW_CHARS = 300


@router.get("/prompts/variables", response_model=PromptVariablesOut)
async def prompt_variables(request: Request):
    return PromptVariablesOut(variables=PromptTemplateStore.get_variables())


@router.get("/prompts", response_model=list[PromptTemplateOut])
async def list_prompts(request: Request):
    store = get_prompt_store(get_tenant(request))
    # 🔴 只列 **问数链** 的模板（`kind=nl2sql`）：报告文风模板（`report_narrative`）
    # 走 `/reports/prompts`，混进来会变成一个"选了也用不上"的下拉项，两边都不报错。
    return [PromptTemplateOut(**t.to_dict()) for t in store.list_all()
            if (t.kind or "nl2sql") == "nl2sql"]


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


@router.put("/prompts/{tpl_id}", response_model=PromptTemplateUpdateOut)
async def update_prompt(tpl_id: str, req: PromptTemplateUpdate, request: Request):
    """保存模板。**先给旧值留档、再写新值**（P1-1）。

    🔴 响应里的 `snapshot_saved=False` = 内容生效了、但**旧值没留成** ⇒ 不能回滚到它。
    前端必须如实提示（⛔ 别吞成"已保存"）：那正是「以为有回滚点、其实没有」。
    """
    require_permission(request, "template")
    store = get_prompt_store(get_tenant(request))
    kwargs = {k: v for k, v in req.model_dump().items() if v is not None}
    if not kwargs:
        raise HTTPException(status_code=400, detail="No fields to update")
    tpl = store.update(tpl_id, author=request.scope.get("username", ""), **kwargs)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更",
          f"更新 Prompt 模板: {tpl.name}（v{tpl.version}）",
          request.client.host if request.client else "")
    return PromptTemplateUpdateOut(**tpl.to_dict(),
                                   snapshot_saved=bool(store.last_snapshot_saved))


@router.get("/prompts/{tpl_id}/history")
async def prompt_history(request: Request, tpl_id: str):
    """模板的历史版本（新的在前）。

    ⚠️ **只回摘要**：50 版 × 几 KB 全文会把弹窗拖慢，而回滚不需要前端把文本传回来
    （`POST .../rollback` 只传 version，内容由服务端从历史行取）。
    读面 fail-open：历史表缺失/坏库 ⇒ `versions=[]`（⛔ 别让可选功能挡住编辑当前模板）。
    """
    store = get_prompt_store(get_tenant(request))
    if store.get(tpl_id) is None:
        raise HTTPException(status_code=404, detail="Prompt template not found")
    from ..prompt.history import MAX_VERSIONS

    rows = store.history_versions(tpl_id)
    return {
        "template_id": tpl_id,
        "current_version": store.current_version(tpl_id),
        "max_versions": MAX_VERSIONS,
        "versions": [{
            "version": r["version"],
            "name": r["name"],
            "description": r["description"],
            "preview": (r["system_prompt"] or "")[:_PREVIEW_CHARS],
            "system_len": len(r["system_prompt"] or ""),
            "user_len": len(r["user_prompt"] or ""),
            "author": r["author"],
            "created_at": r["created_at"],
        } for r in rows],
    }


@router.post("/prompts/{tpl_id}/rollback", response_model=PromptTemplateUpdateOut)
async def rollback_prompt(tpl_id: str, req: PromptTemplateRollbackRequest, request: Request):
    """回滚到某一版（`admin` 级权限同保存）。

    🔴 回滚结果是**新的版本号**（版本序列只增不减），且**回滚本身也留档** ⇒ 可再回滚。
    版本不存在 ⇒ 404（⛔ 别当成"已回滚"：老版本可能已被 `MAX_VERSIONS` 裁掉）。
    """
    require_permission(request, "template")
    store = get_prompt_store(get_tenant(request))
    tpl = store.rollback(tpl_id, req.version,
                         author=request.scope.get("username", ""))
    if tpl is None:
        raise HTTPException(
            status_code=404,
            detail="模板或该版本不存在（历史每模板只保留最近 50 版，更早的会被裁掉）",
        )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更",
          f"回滚 Prompt 模板: {tpl.name} → v{req.version}（现为 v{tpl.version}）",
          request.client.host if request.client else "")
    return PromptTemplateUpdateOut(**tpl.to_dict(),
                                   snapshot_saved=bool(store.last_snapshot_saved))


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
