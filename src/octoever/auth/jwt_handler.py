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


#: 内部回环令牌的 TTL 上限（秒）。🔴 **代码里再夹一次，不信任调用方传的值**：
#: 这个原语的整个论证建立在"它几分钟内就失效"上（见 `create_task_token`），
#: 而"有效期"是唯一能约束一条**已经泄漏的**令牌的东西 —— 一个手滑传进来的
#: `ttl_seconds=86400` 会让 §6.4 那段风险论证当场作废，且不会有任何红灯。
_INTERNAL_TOKEN_TTL_MAX = 300


def create_task_token(username: str, tenant_id: str,
                      ttl_seconds: int = 60) -> str:
    """为**智能调度的后台任务**签发一枚**内部窄令牌**（回环调用自己的 REST 用）。

    ## 为什么必须存在

    阶段 2 让任务**脱离请求**存活（暂停 / 恢复 / 多副本）⇒「转发提问者入站的那个 Bearer」
    只在 `POST /agent/run` 的第一段可用，**恢复路径上没有任何入站令牌**。
    一个机制不能只在一条路径上成立，所以只能签。

    ## 它**不是**提权，但也不是"随便签"

    声明与**那个用户当时**完全相同：`{sub, tenant, role, tv, iat, exp}` ——
    它延续的是**用户自己的权限**，不产生任何新的可及范围。两条纪律：

    * 🔴 **身份只从服务端事实推导**：`username` / `tenant_id` 由调用方从**任务行**读、
      角色与 `tv` 由本函数**查库**拿。⛔ **绝不接受任何来自工具入参 / 模型输出的身份** ——
      与 `mcp/client.py::caller_token`「只读 headers、绝不读工具入参」是同一条红线。
    * 🔴 **只签发、不记录**：令牌不出现在任何日志或返回值以外的通道里，用完即弃（局部变量）。
      （`create_token` 会打一行 INFO；这个不会 —— 它在**每一次回环调用**上，且令牌本身
      绝不进日志。）

    ## ⚠️ 它为什么必须**不可区分**（本原语最大的代价）

    它由 `verify_token` 正常验过（走的是同一套声明），因此**从结构上无法**与一枚用户令牌区分。
    这就是 §6.4 那条"进程里从此有一个能签发身份的东西"的准确含义：缓解靠**单点**
    （只在本函数签发）+ 纪律，**不靠结构**。⇒ 谁要**再加**一个调用点，就是在扩这个面。

    `role` 与 `tv` 查库现取（不是从任务行读）：用户被降权 / 改密码后，**立刻**反映到
    后续的每一次回环调用上 —— 这是保守方向（拿到的是更小的权限），不是提权。

    取不到用户 ⇒ 抛异常（调用方按"这个工具本次不可用"处理），**绝不回落成默认角色**。
    """
    if not username or not tenant_id:
        raise ValueError("内部令牌必须带 username 与 tenant_id（绝不回落空串）")
    ttl = max(1, min(int(ttl_seconds), _INTERNAL_TOKEN_TTL_MAX))

    from .user_store import UserStore   # 惰性 import：避免 `auth` 包内形成 import 环

    user = UserStore().get(username)
    # ⚠️ 空间成员资格**必须核一遍**：任务行的 tenant_id 万一与实际不符（用户被移出该空间、
    # 或老数据写错），签出来的就是一枚**指向他并不属于的空间**的令牌。
    # 🔴 判据与 SSO 的门户一致：主空间**或** `tenant_ids` 里任一（SSO 用户可属于多个空间，
    # 只比 `user.tenant_id` 会把"用第二个空间提的问"全部签不出来，且症状是"工具全不可用"）。
    if user is None:
        raise ValueError(f"内部令牌：用户 {username!r} 不存在")
    spaces = [user.tenant_id, *(user.tenant_ids or [])]
    if tenant_id not in spaces:
        raise ValueError(
            f"内部令牌：用户 {username!r} 不属于空间 {tenant_id!r}（拒绝签发）")

    now = int(time.time())
    payload = {
        "sub": username,
        "tenant": tenant_id,
        "role": user.role,
        "tv": getattr(user, "token_version", 1),
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)
