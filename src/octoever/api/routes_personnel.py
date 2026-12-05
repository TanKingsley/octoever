"""重点人员主索引（批 0/1）。

只读客户库并写元库派生表；⛔ 回写业务库。入口 = 研判壳「重点人员与布控」。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..utils.module_gate import require_module
from .deps import get_tenant

router = APIRouter(prefix="/investigation/personnel", tags=["investigation"])
_GATE = [Depends(require_module("investigation"))]


class PersonnelRebuildRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)


class PersonnelWatchRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    status: str = Field(..., max_length=16)
    note: str = Field("", max_length=255)
    #: 列管期限（天）；0/缺省由 store 回落 90，续控也走同一个字段。
    days: int = Field(90, ge=0, le=3650)


class PersonnelVictimWatchRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    status: str = Field(..., max_length=16)
    note: str = Field("", max_length=255)


class PersonnelRejudgeRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)


class PersonnelRefreshRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    force: bool = False


class PersonnelCandidateDismissRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    person_id: str = Field(..., max_length=32)
    candidate_person_id: str = Field(..., max_length=32)


class PersonnelMergeRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    target_person_id: str = Field(..., max_length=32)
    note: str = Field("", max_length=255)


class PersonnelSplitRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    source_table: str = Field(..., max_length=32)
    source_id: str = Field(..., max_length=64)
    note: str = Field("", max_length=255)


def _admin(request: Request):
    from .routes_crud_stats import _require_admin

    return _require_admin(request)


def _analyst(request: Request):
    from .routes_extraction_utils import _require_role

    return _require_role(request, "analyst")


def _viewer(request: Request):
    from .routes_extraction_utils import _require_role

    return _require_role(request, "viewer")


def _username(request: Request) -> str:
    return str(request.scope.get("username") or "")


def _datasource(request: Request, datasource_id: str) -> tuple[str, str]:
    # 复用研判族的解析（空值且只有一个数据源时自动选中；多个必须显式给）。
    from .routes_investigation import _gov_ds

    return _gov_ds(request, datasource_id)


@router.get("/data-profile", dependencies=_GATE)
def personnel_data_profile(request: Request, datasource_id: str = ""):
    """批 0：只读体检；回答“人员字段有没有、空值多少、跨案身份证多少”。"""
    from ..utils.personnel_store import profile_data

    _analyst(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    try:
        return profile_data(tenant_id, ds_id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"人员数据体检失败：{str(e)[:200]}") from e


@router.post("/rebuild", dependencies=_GATE)
def personnel_rebuild(request: Request, req: PersonnelRebuildRequest):
    """全量重建派生人员索引。写面管理员；客户库只读。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import rebuild_person_index

    username, _tenant, _super = _admin(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        result = rebuild_person_index(tenant_id, ds_id, username=username)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"重建人员索引失败：{str(e)[:200]}") from e
    # 重建后自动跑一次布控评估；评估失败不回滚人员索引，只如实带 error。
    control = None
    control_error = ""
    try:
        from ..utils.control_store import evaluate_rules

        control = evaluate_rules(tenant_id, ds_id, username=username)
    except Exception as e:  # noqa: BLE001
        control_error = str(e)[:200]
    audit(username, "重建重点人员索引",
          f"空间={tenant_id} 数据源={ds_id} 人员={result.get('persons')} "
          f"关联={result.get('links')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **result,
            "control": control, "control_error": control_error}


@router.get("", dependencies=_GATE)
def personnel_list(request: Request, datasource_id: str = "",
                   query: str = "", role: str = "", watch: str = "",
                   listing: str = "", risk: str = "", state: str = "",
                   q1: str = "", q2: str = "", recent_days: int = 0,
                   hit: str = "", limit: int = 100, offset: int = 0):
    """人员列表；只回脱敏字段。`role=suspect|victim`，`listing=listed|conditional|none`。"""
    from ..utils.personnel_store import list_persons

    _analyst(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    try:
        out = list_persons(tenant_id, ds_id, query=query, role=role,
                           watch=watch, listing=listing, risk=risk,
                           state=state, q1=q1, q2=q2,
                           recent_days=recent_days,
                           hit=hit, limit=limit, offset=offset)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"读取人员索引失败：{str(e)[:200]}") from e
    return {"ok": True, "datasource_id": ds_id, **out}


@router.get("/export", dependencies=_GATE)
def personnel_export(request: Request, datasource_id: str = "",
                     mode: str = "masked"):
    """导出人员 CSV。masked=analyst；raw=管理员，且逐次审计。"""
    import csv
    import io

    from ..utils.audit_log import audit
    from ..utils.personnel_store import export_personnel_rows

    raw = str(mode or "").lower() == "raw"
    victim_raw = True
    if raw:
        username, _tenant, _super = _admin(request)
    else:
        _analyst(request)
        username = _username(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    if raw:
        from ..utils.investigation_config import get_investigation_config_store

        victim_raw = get_investigation_config_store().personnel_victim_raw(
            tenant_id)
    try:
        out = export_personnel_rows(tenant_id, ds_id, raw=raw,
                                    victim_raw=victim_raw)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"导出人员失败：{str(e)[:200]}") from e
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(out["headers"])
    writer.writerows(out["rows"])
    body = "﻿" + buf.getvalue()
    audit(username, "导出重点人员",
          f"空间={tenant_id} 数据源={ds_id} 行数={out['count']} "
          f"模式={'明文' if raw else '脱敏'} "
          f"受害人明文={'开' if victim_raw else '关'}",
          request.client.host if request.client else "")
    headers = {
        "Content-Disposition": 'attachment; filename="personnel-'
                               + ("raw" if raw else "masked") + '.csv"',
    }
    if raw:
        headers["Cache-Control"] = "no-store"
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers=headers)


@router.get("/sync-state", dependencies=_GATE)
def personnel_sync_state(request: Request, datasource_id: str = ""):
    from ..utils.personnel_store import get_sync_state

    _analyst(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    return {"ok": True, "datasource_id": ds_id,
            **get_sync_state(tenant_id, ds_id)}


@router.post("/refresh", dependencies=_GATE)
def personnel_refresh(request: Request, req: PersonnelRefreshRequest):
    """客户库有变化才重建人员索引；变了顺带跑一次布控评估。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import refresh_person_index

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = refresh_person_index(tenant_id, ds_id, username=username,
                                   force=req.force)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"刷新人员索引失败：{str(e)[:200]}") from e
    if out.get("changed"):
        try:
            from ..utils.control_store import evaluate_rules

            out["control"] = evaluate_rules(tenant_id, ds_id,
                                            username=username)
        except Exception as e:  # noqa: BLE001
            out["control_error"] = str(e)[:200]
        audit(username, "增量刷新重点人员索引",
              f"空间={tenant_id} 数据源={ds_id} 已重建",
              request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.get("/overrides", dependencies=_GATE)
def personnel_overrides(request: Request, datasource_id: str = ""):
    from ..utils.personnel_store import list_overrides

    _analyst(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    return {"ok": True, "datasource_id": ds_id,
            **list_overrides(tenant_id, ds_id)}


@router.delete("/overrides/{override_id}", dependencies=_GATE)
def personnel_override_delete(request: Request, override_id: str,
                              datasource_id: str = ""):
    """撤销人工 merge/split 并重建；误并/误拆的恢复入口。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import delete_override

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    try:
        out = delete_override(tenant_id, ds_id, override_id, username=username)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"撤销人工覆盖失败：{str(e)[:200]}") from e
    audit(username, "撤销重点人员人工覆盖",
          f"空间={tenant_id} 数据源={ds_id} 覆盖={override_id} "
          f"类型={out.get('kind')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.get("/candidates", dependencies=_GATE)
def personnel_candidates(request: Request, datasource_id: str = ""):
    """身份待核队列 + 可能的同一人建议；只读。"""
    from ..utils.personnel_store import list_candidates

    _analyst(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    return {"ok": True, "datasource_id": ds_id,
            **list_candidates(tenant_id, ds_id)}


@router.post("/candidates/dismiss", dependencies=_GATE)
def personnel_candidate_dismiss(request: Request,
                                req: PersonnelCandidateDismissRequest):
    """人工判定「不是同一人」，以后不再推荐这对组合。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import dismiss_candidate

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = dismiss_candidate(tenant_id, ds_id, req.person_id,
                                req.candidate_person_id, username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "标记重点人员候选不是同一人",
          f"空间={tenant_id} 数据源={ds_id} "
          f"{req.person_id} != {req.candidate_person_id}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.post("/{person_id}/merge", dependencies=_GATE)
def personnel_merge(request: Request, person_id: str,
                    req: PersonnelMergeRequest):
    """人工合并人员；写覆盖后立即重建。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import merge_persons

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = merge_persons(tenant_id, ds_id, person_id,
                            req.target_person_id, note=req.note,
                            username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"合并人员失败：{str(e)[:200]}") from e
    audit(username, "合并重点人员",
          f"空间={tenant_id} 数据源={ds_id} 来源={person_id} "
          f"目标={req.target_person_id}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.post("/{person_id}/split", dependencies=_GATE)
def personnel_split(request: Request, person_id: str,
                    req: PersonnelSplitRequest):
    """人工拆分来源行；写覆盖后立即重建。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import split_person_row

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = split_person_row(tenant_id, ds_id, person_id,
                               req.source_table, req.source_id,
                               note=req.note, username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"拆分人员失败：{str(e)[:200]}") from e
    audit(username, "拆分重点人员",
          f"空间={tenant_id} 数据源={ds_id} 原人员={person_id} "
          f"来源={req.source_table}:{req.source_id}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.put("/{person_id}/watch", dependencies=_GATE)
def personnel_watch(request: Request, person_id: str,
                    req: PersonnelWatchRequest):
    """人工确认/排除重点人员；`clear` 回到规则候选。只记录判断，不布控。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import set_watch

    _analyst(request)
    username = str(request.scope.get("username") or "")
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = set_watch(tenant_id, ds_id, person_id, status=req.status,
                        note=req.note, username=username, days=req.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"更新重点人员状态失败：{str(e)[:200]}") from e
    audit(username, "更新重点人员状态",
          f"空间={tenant_id} 数据源={ds_id} 人员={person_id} "
          f"状态={out.get('watch_status')} "
          f"期限={out.get('watch_valid_until') or '—'}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.put("/{person_id}/victim-watch", dependencies=_GATE)
def personnel_victim_watch(request: Request, person_id: str,
                           req: PersonnelVictimWatchRequest):
    """受害人保护态：待保护 / 已回访 / 已宣防 / 已排除 / 恢复自动建议。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import set_victim_watch

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = set_victim_watch(tenant_id, ds_id, person_id, status=req.status,
                               note=req.note, username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "更新受害人保护态",
          f"空间={tenant_id} 数据源={ds_id} 人员={person_id} "
          f"状态={out.get('victim_protection_status')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.post("/{person_id}/rejudge", dependencies=_GATE)
def personnel_rejudge(request: Request, person_id: str,
                      req: PersonnelRejudgeRequest):
    """单人重算四问列管：只动这一人的 `risk_tags_json`，⛔ 不重建索引。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import rejudge_person

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = rejudge_person(tenant_id, ds_id, person_id, username=username)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    audit(username, "单人重新判定",
          f"空间={tenant_id} 数据源={ds_id} 人员={person_id} "
          f"结论={out.get('listing_status') or '—'}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.get("/{person_id}/identifiers/reveal", dependencies=_GATE)
def personnel_reveal(request: Request, person_id: str,
                     response: Response, datasource_id: str = ""):
    """详情页显式「查看明文」：现取客户库原值，⛔ 不落元库、每次审计。"""
    from ..utils.audit_log import audit
    from ..utils.investigation_config import get_investigation_config_store
    from ..utils.personnel_store import person_role_flags, reveal_identifiers

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    roles = set(person_role_flags(tenant_id, ds_id, person_id))
    if ("victim" in roles and "suspect" not in roles
            and not get_investigation_config_store().personnel_victim_raw(
                tenant_id)):
        audit(username, "拒绝查看受害人明文",
              f"空间={tenant_id} 数据源={ds_id} 人员={person_id} "
              f"（空间已关闭受害人明文）",
              request.client.host if request.client else "")
        raise HTTPException(status_code=403,
                            detail="该空间已关闭受害人明文查看")
    try:
        out = reveal_identifiers(tenant_id, ds_id, person_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"读取明文标识失败：{str(e)[:200]}") from e
    audit(username, "查看重点人员明文标识",
          f"空间={tenant_id} 数据源={ds_id} 人员={person_id} "
          f"条数={len(out.get('items') or [])}",
          request.client.host if request.client else "")
    response.headers["Cache-Control"] = "no-store"
    return {"ok": True, "datasource_id": ds_id, **out}


@router.get("/victim-analysis", dependencies=_GATE)
def personnel_victim_analysis(request: Request, datasource_id: str = "",
                              days: int = 90, scope: str = "all"):
    """受害人手法 × 人群分析（只读派生索引）。"""
    from ..utils.personnel_store import victim_analysis

    _viewer(request)
    role = str(request.scope.get("role") or "")
    can_detail = role in ("analyst", "admin", "super_admin")
    tenant_id, ds_id = _datasource(request, datasource_id)
    try:
        out = victim_analysis(tenant_id, ds_id, days=days, scope=scope,
                              can_detail=can_detail)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"读取受害人群分析失败：{str(e)[:200]}") from e
    return {"ok": True, "datasource_id": ds_id, **out}


@router.get("/victim-analysis/export", dependencies=_GATE)
def personnel_victim_analysis_export(request: Request,
                                     datasource_id: str = "",
                                     days: int = 90,
                                     scope: str = "all"):
    """受害人群分析 CSV（聚合；只带脱敏证件）。"""
    import csv
    import io

    from ..utils.audit_log import audit
    from ..utils.personnel_store import export_victim_analysis_rows

    _viewer(request)
    username = _username(request)
    role = str(request.scope.get("role") or "")
    can_detail = role in ("analyst", "admin", "super_admin")
    tenant_id, ds_id = _datasource(request, datasource_id)
    try:
        out = export_victim_analysis_rows(
            tenant_id, ds_id, days=days, scope=scope,
            can_detail=can_detail)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"导出分析失败：{str(e)[:200]}") from e
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(out["rows"])
    body = "﻿" + buf.getvalue()
    audit(username, "导出受害人群分析",
          f"空间={tenant_id} 数据源={ds_id} 范围={out.get('scope')} "
          f"窗口={out.get('window_days')}",
          request.client.host if request.client else "")
    headers = {
        "Content-Disposition": 'attachment; filename="victim-analysis-'
                               + str(out.get("scope") or scope) + '.csv"',
    }
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers=headers)


@router.post("/rejudge-batch", dependencies=_GATE)
def personnel_rejudge_batch(request: Request,
                            req: PersonnelRejudgeRequest):
    """新串并快照后重判「暂不具备条件」名单；⛔ 不动人工已列管/已排除。"""
    from ..utils.audit_log import audit
    from ..utils.personnel_store import rejudge_conditional

    _analyst(request)
    username = _username(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = rejudge_conditional(tenant_id, ds_id, username=username)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"批量重判失败：{str(e)[:200]}") from e
    audit(username, "批量重判挂起名单",
          f"空间={tenant_id} 数据源={ds_id} 扫描={out.get('scanned')} "
          f"重判={out.get('rejudged')} 转列管={out.get('listed')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out}


@router.post("/snapshot-centers", dependencies=_GATE)
def personnel_snapshot_centers(request: Request,
                               req: PersonnelRejudgeRequest):
    """回填老串并快照的簇心，并只重判涉及案件上的人。"""
    from ..utils.audit_log import audit
    from ..utils.entity_graph_run_store import backfill_similarity_centers
    from ..utils.personnel_store import rejudge_for_cases

    username, _tenant, _super = _admin(request)
    tenant_id, ds_id = _datasource(request, req.datasource_id)
    try:
        out = backfill_similarity_centers(tenant_id)
        rejudged = rejudge_for_cases(
            tenant_id, ds_id, out.get("cases") or [], username=username)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"快照回填失败：{str(e)[:200]}") from e
    audit(username, "回填串并快照簇心",
          f"空间={tenant_id} 数据源={ds_id} 快照={out.get('snapshots')} "
          f"台账={out.get('runs')} 簇={out.get('clusters')} "
          f"重判人员={rejudged.get('rejudged')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **out,
            "rejudge": rejudged}


@router.get("/{person_id}", dependencies=_GATE)
def personnel_detail(request: Request, person_id: str, datasource_id: str = ""):
    """一人一档：脱敏基本信息 + 案件历史 + 标识 + 关系。"""
    from ..utils.personnel_store import get_person

    _analyst(request)
    tenant_id, ds_id = _datasource(request, datasource_id)
    try:
        out = get_person(tenant_id, ds_id, person_id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"读取人员档案失败：{str(e)[:200]}") from e
    if out is None:
        raise HTTPException(status_code=404, detail="人员不存在")
    return {"ok": True, "datasource_id": ds_id, **out}
