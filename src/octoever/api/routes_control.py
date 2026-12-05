"""重点人员布控规则/命中（批 3）。

🔴 只做站内研判提醒，⛔ 下发警综/卡口；命中必须人工签收/处置。
入口 = 研判壳「重点人员与布控」的「布控规则 / 命中预警」。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..utils.module_gate import require_module
from .deps import get_tenant

router = APIRouter(prefix="/investigation/control", tags=["investigation"])
_GATE = [Depends(require_module("investigation"))]


class ControlRuleCreate(BaseModel):
    datasource_id: str = Field("", max_length=64)
    template: str = Field(..., max_length=64)
    name: str = Field("", max_length=128)
    cooldown_hours: int = Field(24, ge=0, le=720)
    priority: int = Field(0, ge=0, le=9999)


class ControlRuleRollbackRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    revision_id: str = Field(..., max_length=32)


class ControlRuleUpdate(BaseModel):
    datasource_id: str = Field("", max_length=64)
    name: str | None = Field(None, max_length=128)
    enabled: bool | None = None
    cooldown_hours: int | None = Field(None, ge=0, le=720)
    note: str | None = Field(None, max_length=255)
    signals: list[str] | None = None
    risk_levels: list[str] | None = None
    watch_statuses: list[str] | None = None
    roles: list[str] | None = None
    min_case_count: int | None = Field(None, ge=0, le=9999)
    priority: int | None = Field(None, ge=0, le=9999)
    exclusive: bool | None = None


class ControlHitUpdate(BaseModel):
    datasource_id: str = Field("", max_length=64)
    status: str = Field(..., max_length=16)
    note: str = Field("", max_length=255)
    assigned_to: str | None = Field(None, max_length=64)


class ControlEvaluateRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)


class ControlPreviewRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    signals: list[str] | None = None
    risk_levels: list[str] | None = None
    watch_statuses: list[str] | None = None
    roles: list[str] | None = None
    min_case_count: int = Field(0, ge=0, le=9999)


class ControlHitBulkUpdate(BaseModel):
    datasource_id: str = Field("", max_length=64)
    ids: list[str] = Field(default_factory=list, max_length=500)
    status: str = Field(..., max_length=16)
    note: str = Field("", max_length=255)


def _role(request: Request):
    from .routes_extraction_utils import _require_role

    return _require_role(request, "analyst")


def _admin(request: Request):
    from .routes_crud_stats import _require_admin

    return _require_admin(request)


def _datasource(request: Request, datasource_id: str) -> tuple[str, str]:
    from .routes_investigation import _gov_ds

    return _gov_ds(request, datasource_id)


def _username(request: Request) -> str:
    return str(request.scope.get("username") or "")


@router.get("/rules", dependencies=_GATE)
def control_rules(request: Request, datasource_id: str = ""):
    from ..utils.control_store import list_rules

    _role(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    return {"ok": True, "datasource_id": ds_id,
            **list_rules(tenant_id, ds_id)}


@router.post("/rules", dependencies=_GATE)
def control_rule_create(request: Request, req: ControlRuleCreate):
    from ..utils.audit_log import audit
    from ..utils.control_store import create_rule

    _admin(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        item = create_rule(tenant_id, ds_id, template=req.template,
                           name=req.name, cooldown_hours=req.cooldown_hours,
                           priority=req.priority, username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "新建布控规则",
          f"空间={tenant_id} 数据源={ds_id} 规则={item.get('name')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "item": item}


@router.get("/rules/{rule_id}/history", dependencies=_GATE)
def control_rule_history(request: Request, rule_id: str,
                         datasource_id: str = "", limit: int = 50):
    from ..utils.control_store import list_rule_revisions

    _role(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    return {"ok": True, "datasource_id": ds_id,
            **list_rule_revisions(tenant_id, ds_id, rule_id, limit=limit)}


@router.post("/rules/{rule_id}/rollback", dependencies=_GATE)
def control_rule_rollback(request: Request, rule_id: str,
                          req: ControlRuleRollbackRequest):
    from ..utils.audit_log import audit
    from ..utils.control_store import rollback_rule

    _admin(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        item = rollback_rule(tenant_id, ds_id, rule_id, req.revision_id,
                             username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "回滚布控规则",
          f"空间={tenant_id} 数据源={ds_id} 规则={rule_id} "
          f"历史={req.revision_id}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "item": item}


@router.put("/rules/{rule_id}", dependencies=_GATE)
def control_rule_update(request: Request, rule_id: str,
                        req: ControlRuleUpdate):
    from ..utils.audit_log import audit
    from ..utils.control_store import update_rule

    _admin(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        item = update_rule(
            tenant_id, ds_id, rule_id, name=req.name, enabled=req.enabled,
            cooldown_hours=req.cooldown_hours, note=req.note,
            signals=req.signals, risk_levels=req.risk_levels,
            watch_statuses=req.watch_statuses, roles=req.roles,
            min_case_count=req.min_case_count, priority=req.priority,
            exclusive=req.exclusive, username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "修改布控规则",
          f"空间={tenant_id} 数据源={ds_id} 规则={rule_id}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "item": item}


@router.delete("/rules/{rule_id}", dependencies=_GATE)
def control_rule_delete(request: Request, rule_id: str,
                        datasource_id: str = ""):
    from ..utils.audit_log import audit
    from ..utils.control_store import delete_rule

    _admin(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    removed = delete_rule(tenant_id, ds_id, rule_id, username=username)
    if not removed:
        raise HTTPException(status_code=404, detail="布控规则不存在")
    audit(username, "删除布控规则",
          f"空间={tenant_id} 数据源={ds_id} 规则={rule_id}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "removed": True}


@router.post("/preview", dependencies=_GATE)
def control_preview(request: Request, req: ControlPreviewRequest):
    """保存规则前试跑：只读人员索引，返回预计命中，不写命中。"""
    from ..utils.control_store import preview_rule

    _role(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    return {"ok": True, "datasource_id": ds_id, **preview_rule(
        tenant_id, ds_id, signals=req.signals, risk_levels=req.risk_levels,
        watch_statuses=req.watch_statuses, roles=req.roles,
        min_case_count=req.min_case_count)}


@router.post("/evaluate", dependencies=_GATE)
def control_evaluate(request: Request,
                     req: ControlEvaluateRequest | None = None):
    from ..utils.audit_log import audit
    from ..utils.control_store import evaluate_rules

    _role(request)
    username = _username(request)
    ds = req.datasource_id if req else ""
    tenant_id, ds_id = _datasource(request, ds)
    try:
        result = evaluate_rules(tenant_id, ds_id, username=username)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"布控评估失败：{str(e)[:200]}") from e
    audit(username, "执行布控评估",
          f"空间={tenant_id} 数据源={ds_id} 新={result.get('new')} "
          f"更新={result.get('updated')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **result}


@router.get("/stats", dependencies=_GATE)
def control_stats(request: Request, datasource_id: str = "", days: int = 14):
    """布控概览：状态分布 / 近 N 天新增 / 规则命中排行；只读。"""
    from ..utils.control_store import control_stats as get_stats

    _role(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    return {"ok": True, "datasource_id": ds_id,
            **get_stats(tenant_id, ds_id, days=days)}


@router.get("/hits", dependencies=_GATE)
def control_hits(request: Request, datasource_id: str = "",
                 status: str = "", rule_id: str = "", query: str = "",
                 limit: int = 200):
    from ..utils.control_store import list_hits

    _role(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    return {"ok": True, "datasource_id": ds_id,
            **list_hits(tenant_id, ds_id, status=status, rule_id=rule_id,
                        query=query, limit=limit)}


@router.get("/hits/export", dependencies=_GATE)
def control_hits_export(request: Request, datasource_id: str = "",
                        status: str = "", rule_id: str = "",
                        query: str = ""):
    """处置台账 CSV（脱敏）；与列表同一套筛选，逐次审计。"""
    import csv
    import io

    from ..utils.audit_log import audit
    from ..utils.control_store import export_hits

    _role(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    try:
        out = export_hits(tenant_id, ds_id, status=status,
                          rule_id=rule_id, query=query)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"导出布控台账失败：{str(e)[:200]}") from e
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(out["headers"])
    writer.writerows(out["rows"])
    if out["truncated"]:
        writer.writerow([f"（共 {out['total']} 条，本文件仅前 "
                         f"{out['count']} 条）"])
    audit(username, "导出布控处置台账",
          f"空间={tenant_id} 数据源={ds_id} 行数={out['count']} "
          f"状态={status or '全部'}",
          request.client.host if request.client else "")
    body = "﻿" + buf.getvalue()
    return Response(
        content=body, media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="control-hits.csv"',
            "Cache-Control": "no-store",
        })


@router.put("/hits/bulk", dependencies=_GATE)
def control_hits_bulk(request: Request, req: ControlHitBulkUpdate):
    from ..utils.audit_log import audit
    from ..utils.control_store import update_hits_bulk

    _role(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = update_hits_bulk(tenant_id, ds_id, req.ids, status=req.status,
                               note=req.note, username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "批量处置布控命中",
          f"空间={tenant_id} 数据源={ds_id} 更新={out.get('updated')} "
          f"状态={req.status}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.put("/hits/{hit_id}", dependencies=_GATE)
def control_hit_update(request: Request, hit_id: str,
                       req: ControlHitUpdate):
    from ..utils.audit_log import audit
    from ..utils.control_store import update_hit

    _role(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        item = update_hit(tenant_id, ds_id, hit_id, status=req.status,
                          note=req.note, assigned_to=req.assigned_to,
                          username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "处置布控命中",
          f"空间={tenant_id} 数据源={ds_id} 命中={hit_id} 状态={req.status}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "item": item}
