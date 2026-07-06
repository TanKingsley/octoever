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


def verify_token(token: str) -> TokenPayload | None:
    """验证 JWT，返回 Payload 或 None。"""
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
        p = TokenPayload(
            username=payload["sub"],
            tenant_id=payload["tenant"],
            role=payload.get("role", "user"),
            token_version=payload.get("tv", 1),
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
