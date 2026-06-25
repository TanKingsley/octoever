"""
JWT 令牌签发与验证。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import jwt

from ..config import settings

DEFAULT_EXPIRE_HOURS = 24
ALGORITHM = "HS256"


@dataclass
class TokenPayload:
    username: str
    tenant_id: str
    role: str  # "admin" | "user"


def create_token(username: str, tenant_id: str, role: str = "user",
                 expire_hours: int = DEFAULT_EXPIRE_HOURS) -> str:
    """签发 JWT 令牌。"""
    now = int(time.time())
    payload = {
        "sub": username,
        "tenant": tenant_id,
        "role": role,
        "iat": now,
        "exp": now + expire_hours * 3600,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def verify_token(token: str) -> TokenPayload | None:
    """验证 JWT，返回 Payload 或 None。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
        return TokenPayload(
            username=payload["sub"],
            tenant_id=payload["tenant"],
            role=payload.get("role", "user"),
        )
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError, KeyError):
        return None
