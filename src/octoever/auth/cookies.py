"""会话 httpOnly cookie（B3）——凭据收敛进 cookie 的唯一落地点。

浏览器主通道：登录/换租户/改密/续期响应统一 ``set_session_cookie`` 落 httpOnly cookie，
EventSource 同源自动携带，SSE 不再需要 ``?token=`` URL 传参（middleware 已移除 query 兜底）。
``Authorization: Bearer`` header 通道保留：自动化/测试/外部脚本不受影响（读取顺序 header 优先）。

CSRF 档位：SameSite=Lax + httpOnly + Secure(可配)。单主机自托管下跨站 fetch/XHR 不携带
Lax cookie，而状态变更请求全是 POST/DELETE → 无额外双提交 token。httpsOnly cookie 前端
无法自清，登出必须走服务端 ``clear_session_cookie``。
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response

from ..config import settings


def _cookie_kwargs() -> dict:
    """httpOnly cookie 公共参数（max_age 与 token 24h 同拍，续期时滚动）。"""
    return {
        "key": settings.auth_cookie_name,
        "httponly": True,
        "samesite": (settings.auth_cookie_samesite or "lax"),
        "secure": settings.auth_cookie_secure,
        "max_age": settings.auth_cookie_max_age_hours * 3600,
        "path": "/",
    }


def set_session_cookie(response: Response, token: str) -> None:
    """把会话 token 写进 httpOnly cookie。cookie 模式关闭时 no-op（保持 header-only 旧部署）。"""
    if not getattr(settings, "auth_cookie_enabled", False):
        return
    response.set_cookie(value=token, **_cookie_kwargs())


def clear_session_cookie(response: Response) -> None:
    """登出/全端注销时清 cookie（httpOnly 前端无法自清，须服务端下发过期）。"""
    if not getattr(settings, "auth_cookie_enabled", False):
        return
    kwargs = _cookie_kwargs()
    kwargs["max_age"] = 0  # _cookie_kwargs 已含 max_age，覆盖为 0 不能重复传参
    response.set_cookie(value="", **kwargs)


def token_from_cookie(request: Request) -> str | None:
    """从 httpOnly cookie 取会话 token；cookie 模式关闭或无 cookie → None。"""
    if not getattr(settings, "auth_cookie_enabled", False):
        return None
    return request.cookies.get(settings.auth_cookie_name)


def extract_token(request: Request) -> str:
    """统一取 token：Authorization: Bearer → httpOnly cookie → ''（header 优先 = 兼容不破坏）。

    TenantMiddleware 与少数自解 token 的端点（auth/sessions、auth/refresh）共用。
    """
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[len("Bearer "):]
    return token_from_cookie(request) or ""
