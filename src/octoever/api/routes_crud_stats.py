"""监控统计 + 邮件调度 + 审计日志。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..config import settings
from .deps import get_stats_aggregator, get_tenant
from .schemas import DashboardOut

logger = logging.getLogger(__name__)

router = APIRouter()


def _require_admin(request: Request) -> tuple[str, str, bool]:
    """仅管理员（admin/super_admin）可访问邮件配置与审计日志。

    返回 `(username, tenant_id, is_super_admin)` —— 与 `admin/routes.py` 的同名助手**同签名**，
    供调用方区分「租户管理员」与「超级管理员」（跨租户读只给后者）。
    """
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可访问")
    return (request.scope.get("username", ""),
            request.scope.get("tenant_id", "default"),
            role == "super_admin")


# ══ Stats dashboard ══

@router.get("/stats/dashboard", response_model=DashboardOut)
async def dashboard(request: Request):
    tenant_id = get_tenant(request)
    agg = get_stats_aggregator(tenant_id)
    data = agg.dashboard()
    # NL2SQL 质量块：口径在 `nl2sql_eval.quality_summary`。**失败一律降级成
    # `available: False`**，⛔ 不让评估表缺失把整个运维大盘带挂。
    try:
        from ..nl2sql_eval import quality_summary
        data["nl2sql_eval"] = quality_summary(tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"NL2SQL 质量块不可用: {e}")
        data["nl2sql_eval"] = {"available": False}
    # P1-4 慢查询 / 拒绝量：耗时原先只在 Prometheus Histogram 里，大盘读不到。
    # 同样 fail-soft —— 采样模块出问题不该让运维大盘整页 500。
    try:
        from ..utils import query_perf
        from ..utils import query_cost_guard_metrics as _qcg
        data["perf"] = {
            "execution": query_perf.snapshot(tenant_id),
            "cost_guard": _qcg.snapshot(tenant_id),
        }
    except Exception as e:  # noqa: BLE001
        logger.warning(f"慢查询/拒绝量块不可用: {e}")
        data["perf"] = {"available": False}
    return DashboardOut(**data)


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
    # 🔴 返回值**有意**丢弃（2026-09-26 逐处标注，见 docs/archive/agent-write-tools-design.md §16）：
    # 作用域由 `get_tenant(request)` 取（= 调用者自己的空间），不按超管分叉。
    # 对照本文件 :90 `get_audit_log` —— 它要跨空间读审计，就**必须**接住 `is_sa` 再过滤。
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    return get_email_scheduler(get_tenant(request)).get_config()


@router.put("/email-schedule")
async def set_email_schedule(req: dict, request: Request):
    # 🔴 返回值**有意**丢弃：作用域由 `get_tenant(request)` 取（= 调用者自己的空间），
    # 不按超管分叉。对照本文件 :90 `get_audit_log` —— 跨空间读就**必须**接住 `is_sa`。
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    from ..utils.audit_log import audit
    u = request.scope.get("username", "") if request else ""
    audit(u or "匿名", "邮件配置", "更新邮件推送配置", request.client.host if request.client else "")
    return get_email_scheduler(get_tenant(request)).set_config(**req)


@router.post("/email-schedule/test")
async def test_email(request: Request):
    # 🔴 返回值**有意**丢弃：作用域由 `get_tenant(request)` 取（= 调用者自己的空间），
    # 不按超管分叉。对照本文件 :90 `get_audit_log` —— 跨空间读就**必须**接住 `is_sa`。
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    return {"result": get_email_scheduler(get_tenant(request)).send_test()}


# ══ Audit log ══

@router.get("/audit-log")
async def get_audit_log(request: Request, action: str = "", limit: int = 100, offset: int = 0):
    """SPA 的审计弹窗（返回**裸列表**，前端 `app.js` 直接当数组用 —— 别改成 `{entries}` 外壳）。

    🔴 **跨租户审计只给 super_admin**，租户 admin 只能看本空间 —— 与 `/admin/audit`
    （`admin/routes.py` 的 `query_audit`）同一个口径。原先这里只挡了角色、没有归属过滤，
    于是**任何租户的管理员都能读到其他空间的 user / action / detail / ip**。
    """
    _, tenant_id, is_sa = _require_admin(request)
    from ..utils.audit_log import list_audit_logs
    # ⚠️ 取全量再过滤，**不能**把 `limit` 交给 store —— 它在过滤**之前**截断
    #    （`list()` 是 `items[:limit]`），租户自己的条目可能整批落在窗口之外。
    entries = list_audit_logs(action=action, all_tenants=True)
    if not is_sa:
        entries = [e for e in entries if e.get("tenant_id", "default") == tenant_id]
    return entries[offset:offset + limit]


@router.get("/audit-log/actions")
async def get_audit_actions(request: Request):
    # 🔴 返回值**有意**丢弃：本端点只回**动作词表**（全局常量、不含任何租户条目），
    # 所以不需要 `is_sa` 去过滤 —— 与上面 `get_audit_log` 取全量再按租户裁那条**不同**。
    _require_admin(request)
    from ..utils.audit_log import get_action_types
    return get_action_types()
