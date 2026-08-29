"""监控统计 + 邮件调度 + 审计日志。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..config import settings
from .deps import get_stats_aggregator, get_tenant
from .schemas import DashboardOut

router = APIRouter()


def _require_admin(request: Request) -> None:
    """仅管理员（admin/super_admin）可访问邮件配置与审计日志。"""
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可访问")


# ══ Stats dashboard ══

@router.get("/stats/dashboard", response_model=DashboardOut)
async def dashboard(request: Request):
    agg = get_stats_aggregator(get_tenant(request))
    return DashboardOut(**agg.dashboard())


@router.get("/stats/overview")
async def stats_overview(request: Request):
    agg = get_stats_aggregator(get_tenant(request))
    return agg.overview()


@router.get("/stats/daily")
async def stats_daily(request: Request, days: int = 30):
    agg = get_stats_aggregator(get_tenant(request))
    return agg.daily_trend(days=min(days, settings.stats_max_trend_days))


@router.get("/stats/tables")
async def stats_top_tables(request: Request, limit: int = 10):
    agg = get_stats_aggregator(get_tenant(request))
    return agg.top_tables(limit=min(limit, settings.stats_top_tables_limit))


# ══ Email schedule ══

@router.get("/email-schedule")
async def get_email_schedule(request: Request):
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    return get_email_scheduler(get_tenant(request)).get_config()


@router.put("/email-schedule")
async def set_email_schedule(req: dict, request: Request):
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    from ..utils.audit_log import audit
    u = request.scope.get("username", "") if request else ""
    audit(u or "匿名", "邮件配置", "更新邮件推送配置", request.client.host if request.client else "")
    return get_email_scheduler(get_tenant(request)).set_config(**req)


@router.post("/email-schedule/test")
async def test_email(request: Request):
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    return {"result": get_email_scheduler(get_tenant(request)).send_test()}


# ══ Audit log ══

@router.get("/audit-log")
async def get_audit_log(request: Request, action: str = "", limit: int = 100, offset: int = 0):
    _require_admin(request)
    from ..utils.audit_log import get_audit_log
    return [e.to_dict() for e in get_audit_log().list(limit=limit, action=action, all_tenants=True)[offset:offset + limit]]


@router.get("/audit-log/actions")
async def get_audit_actions(request: Request):
    _require_admin(request)
    from ..utils.audit_log import get_action_types
    return get_action_types()
