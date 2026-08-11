"""提取模块共享工具函数 —— 权限检查 / 脱敏 / 审计日志。"""

from __future__ import annotations

from fastapi import HTTPException, Request

_SENSITIVE_KEYS = {"api_key", "access_key", "secret_key", "sign_key", "password", "token", "webhook_url", "authorization"}


def _require_role(request: Request, min_role: str = "analyst") -> None:
    role = request.scope.get("role", "")
    levels = {"super_admin": 200, "admin": 100, "analyst": 60, "editor": 40, "viewer": 20}
    required = levels.get(min_role, 60)
    current = levels.get(role, 0)
    if current < required:
        raise HTTPException(status_code=403, detail=f"需 {min_role} 及以上权限")


def _mask_sensitive(data: dict, request: Request) -> dict:
    """非管理员用户脱敏敏感字段。"""
    role = request.scope.get("role", "")
    if role in ("admin", "super_admin"):
        return data
    masked = {}
    for k, v in data.items():
        if k in _SENSITIVE_KEYS and v and isinstance(v, str) and len(v) > 4:
            masked[k] = v[:4] + "****" + v[-2:]
        elif k == "config" and isinstance(v, dict):
            masked[k] = _mask_sensitive(v, request)
        else:
            masked[k] = v
    return masked


def get_tenant(request: Request) -> str:
    """从请求上下文提取 tenant_id（由 TenantMiddleware 注入）。

    首次命中某租户时，延迟启动该租户的后台任务（调度器 + 引擎）。
    """
    tenant_id = request.scope.get("tenant_id", "default")
    from octoever.tenant import ensure_tenant_active
    ensure_tenant_active(tenant_id)
    return tenant_id


def _log(request: Request, action: str, detail: str = "") -> None:
    try:
        from ..utils.audit_log import audit as _audit
        user = request.scope.get("user", "unknown")
        ip = request.client.host if request.client else ""
        _audit(user, action, detail, ip)
    except Exception:
        pass
