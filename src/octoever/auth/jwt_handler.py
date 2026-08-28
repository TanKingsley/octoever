"""
JWT 令牌签发与验证 —— 支持 token_version 做密码修改后全端登出。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import jwt

from ..config import settings

logger = logging.getLogger(__name__)

DEFAULT_EXPIRE_HOURS = 24
ALGORITHM = "HS256"


@dataclass
class TokenPayload:
    username: str
    tenant_id: str
    role: str          # admin | analyst | editor | viewer
    token_version: int = 1  # 与用户当前 tv 比较，不匹配则拒绝
    exp: int | None = None  # epoch 秒；滑动续期判断剩余有效期用


def create_token(username: str, tenant_id: str, role: str = "user",
                 expire_hours: int = DEFAULT_EXPIRE_HOURS,
                 token_version: int = 1) -> str:
    """签发 JWT 令牌。"""
    now = int(time.time())
    payload = {
        "sub": username,
        "tenant": tenant_id,
        "role": role,
        "tv": token_version,
        "iat": now,
        "exp": now + expire_hours * 3600,
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
    logger.info(f"🔐 JWT 签发: user={username}, tenant={tenant_id}, role={role}, "
                f"expire_hours={expire_hours}, tv={token_version}")
    return token


def maybe_reissue_token(payload: TokenPayload, threshold_hours: int | None = None) -> str | None:
    """滑动续期：token 剩余有效期低于阈值时，用相同 claims 签发新 token 返回。

    返回新 token；无需续期返回 None。阈值默认取 settings.jwt_refresh_hours（小时）。
    中间件在鉴权通过后调用，新 token 随响应头 ``X-Refresh-Token`` 带回，
    前端 fetch 拦截静默更新 localStorage —— 活跃会话永不因 exp 到点而被 401 踢出。"""
    if payload.exp is None:
        return None
    if threshold_hours is None:
        threshold_hours = int(getattr(settings, "jwt_refresh_hours", 6))
    remaining = payload.exp - time.time()
    if remaining < threshold_hours * 3600:
        return create_token(
            payload.username,
            payload.tenant_id,
            payload.role,
            token_version=payload.token_version,
        )
    return None


def verify_token(token: str) -> TokenPayload | None:
    """验证 JWT，返回 Payload 或 None。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
        p = TokenPayload(
            username=payload["sub"],
            tenant_id=payload["tenant"],
            role=payload.get("role", "user"),
            token_version=payload.get("tv", 1),
            exp=payload.get("exp"),
        )
        logger.debug(f"✅ JWT 验证成功: user={p.username}, tenant={p.tenant_id}, role={p.role}")
        return p
    except jwt.ExpiredSignatureError:
        logger.warning(f"⏰ JWT 已过期")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"❌ JWT 无效: {e}")
        return None
    except KeyError as e:
        logger.warning(f"❌ JWT Payload 缺少字段: {e}")
        return None
