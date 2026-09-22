"""提取配置 CRUD。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from ..extraction.store import ExtractionConfig, get_extraction_store
from ..utils.module_gate import require_module
from .routes_extraction_utils import _require_role, get_tenant, _log

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"],
                   dependencies=[Depends(require_module("extraction"))])


@router.get("/configs")
async def list_configs(request: Request):
    store = get_extraction_store(get_tenant(request))
    return [{
        "id": c.id, "name": c.name, "mode": c.mode,
        "field_count": len(c.fields), "usage_count": c.usage_count,
        "enabled": c.enabled, "last_called_at": c.last_called_at,
        "rule_type": c.rule_type,
        "updated_at": c.updated_at, "created_at": c.created_at,
    } for c in store.list_configs()]


@router.get("/configs/{config_id}")
async def get_config(config_id: str, request: Request):
    c = get_extraction_store(get_tenant(request)).get_config(config_id)
    if not c:
        raise HTTPException(status_code=404, detail="配置不存在")
    return {
        "id": c.id, "name": c.name, "mode": c.mode,
        "fields": c.fields, "system_prompt": c.system_prompt,
        "user_prompt": c.user_prompt, "output_example": c.output_example,
        "rule_type": c.rule_type, "rule_mappings": c.rule_mappings,
        "usage_count": c.usage_count, "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


@router.post("/configs")
async def create_config(request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    cfg = ExtractionConfig(
        name=body.get("name", ""),
        mode=body.get("mode", "public"),
        fields=body.get("fields", []),
        system_prompt=body.get("system_prompt", ""),
        user_prompt=body.get("user_prompt", ""),
        output_example=body.get("output_example", ""),
        rule_type=body.get("rule_type", "direct"),
        rule_mappings=body.get("rule_mappings", []),
    )
    if not cfg.name:
        raise HTTPException(status_code=400, detail="配置名称不能为空")
    result = get_extraction_store(get_tenant(request)).create_config(cfg)
    logger.info(f"创建配置: name={cfg.name} id={result.id}")
    _log(request, "创建配置", cfg.name)
    return {"status": "ok", "id": result.id}


@router.put("/configs/{config_id}")
async def update_config(config_id: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    result = get_extraction_store(get_tenant(request)).update_config(config_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="配置不存在")
    logger.info(f"更新配置: id={config_id[:12]} fields={list(body.keys())}")
    return {"status": "ok"}


@router.delete("/configs/{config_id}")
async def delete_config(config_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store(get_tenant(request)).delete_config(config_id)
    if not ok:
        raise HTTPException(status_code=404, detail="配置不存在")
    logger.info(f"删除配置: id={config_id}")
    _log(request, "删除配置", config_id)
    return {"status": "deleted"}


@router.post("/configs/{config_id}/toggle")
async def toggle_config(config_id: str, request: Request):
    _require_role(request, "analyst")
    store = get_extraction_store(get_tenant(request))
    cfg = store.get_config(config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="配置不存在")
    store.update_config(config_id, {"enabled": not cfg.enabled})
    return {"status": "ok", "enabled": not cfg.enabled}
