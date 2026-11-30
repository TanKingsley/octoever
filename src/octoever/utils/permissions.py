"""
角色权限定义与校验。
"""

from __future__ import annotations

from fastapi import HTTPException, Request

ROLES = {
    "super_admin": {"level": 200, "name": "超级管理员"},
    "admin":    {"level": 100, "name": "管理员"},
    "analyst":  {"level": 60,  "name": "分析师"},
    "editor":   {"level": 40,  "name": "编辑者"},
    "viewer":   {"level": 20,  "name": "查看者"},
}

# 能力所需最低角色级别
PERMISSIONS = {
    "query":        20,  # viewer+
    "favorite":     20,  # viewer+
    "export":       20,  # viewer+
    "share":        20,  # viewer+
    "board_view":   20,  # viewer+
    "board_create": 40,  # editor+
    "board_delete": 60,  # analyst+
    "library":      40,  # 问题库策展：收藏发布/下架
    "semantic":     60,  # analyst+
    # 语义层**审核**（O-7 后半）：通过/驳回别人提交的口径改动。
    # ⚠️ 与上面的 `review`（60 = 抽取审校记录）**不是**同一个面，⛔ 别合并 ——
    # 复用会把「谁能审口径」绑到另一个模块的角色策略上，顺手放宽。
    "semantic_review": 100,  # admin+
    "masking_config": 60, # analyst+
    "template":     60,  # 模板/训练样例/标注
    "cache":        60,  # 缓存与查询历史清理
    "review":       60,  # 审校记录管理
    "chain":        60,  # 任务链管理
    "extraction":   60,  # 数据抽取配置/任务
    "alert":        60,  # 告警配置/重发（**租户级**规则、渠道、全量历史）
    # 个人告警规则（v0.99）：只有本人可见、只投给本人自己的个人渠道。
    # 比 `alert` 低一档 —— 它是**个人自服务**，与个人渠道/订阅同一性质；
    # 而「配个通知渠道」比「定义一条什么时候算异常的判据」轻，故后者留在 editor+。
    "alert_personal": 40,  # editor+
    "cost":         60,  # 成本统计查看
    "system_config": 100, # admin only
    "user_manage":   100, # admin only
}


def _get_auth_from_req(request: Request) -> tuple[str, str, str]:
    """从请求中提取 (username, tenant_id, role)。"""
    # 复用 admin 模块的 _get_auth
    from ..admin.routes import _get_auth
    return _get_auth(request)


def get_role_level(role: str) -> int:
    return ROLES.get(role, {}).get("level", 0)


def require_permission(request: Request, permission: str) -> str:
    """检查当前用户是否有指定权限。返回 username。"""
    try:
        username, tenant_id, role = _get_auth_from_req(request)
    except Exception:
        raise HTTPException(status_code=401, detail="请先登录")

    required = PERMISSIONS.get(permission, 100)
    if get_role_level(role) < required:
        min_name = next(
            (r["name"] for _, r in sorted(ROLES.items(), key=lambda kv: kv[1]["level"])
             if r["level"] >= required),
            "管理员",
        )
        raise HTTPException(status_code=403, detail=f"权限不足（需要 {min_name} 或以上）")

    return username


def has_permission(request: Request, permission: str) -> bool:
    """非抛异常版的权限判读：够权限返回 True。

    给「**同一个动作分两档**」的场景用 —— 收藏发布就是：`library`(40) 才能发布/下架，
    但「顺带把它收进 few-shot 语料」这一档要 `template`(60)。用 `require_permission`
    会把 40 级的人整个挡在发布之外（那是本仓既有、且被前端 `App.can('library')` 依赖的语义），
    所以这里只**问一句**，由调用方决定怎么降级。

    阈值取自 `PERMISSIONS` 而不是硬编码 60，避免与上表漂移；取不到身份一律 False。
    """
    try:
        _, _, role = _get_auth_from_req(request)
    except Exception:  # noqa: BLE001  与同文件 require_permission 同款：取不到身份 = 没权限
        return False
    return get_role_level(role) >= PERMISSIONS.get(permission, 100)


def get_user_info(request: Request) -> dict:
    """获取当前用户信息（用于前端）。"""
    try:
        username, tenant_id, role = _get_auth_from_req(request)
        # 查询用户获取完整的 tenant_ids 列表
        from ..api.deps import get_user_store
        store = get_user_store()
        user = store.get(username)
        tenant_ids = user.tenant_ids if user else [tenant_id]
        from ..utils.role_labels import get_role_label_store
        from ..utils.tenant_features import get_features
        from ..utils.tenant_store import tenant_ids_with_names
        member = store.membership(username, tenant_id) or {}
        role_label = get_role_label_store().label(tenant_id, role)
        tenant_info = tenant_ids_with_names(tenant_ids)
        tenant_name = next(
            (x["name"] for x in tenant_info if x["id"] == tenant_id),
            "默认空间" if tenant_id == "default" else tenant_id)
        # `permissions` 一并下发：前端要判「这个人能不能进某页」时，阈值直接取这里的能力表，
        # 不必在前端另抄一份 角色→级别 的镜像（前端只比大小，判据仍以服务端为准）。
        # 静态表、非机密；后端 403 永远是权威闸门，前端只是别把没权限的人放进页面。
        #
        # `features` 是**当前空间**（JWT 里的 tenant_id）开通了哪些模块，全量下发、所有键都出现
        # —— 归一在服务端收口，前端不做「缺键=开」的二次推断（那样就有两份默认值实现）。
        # 前端判据只需 `features[name] !== false`：只有**显式 false** 才隐藏入口（fail-open）。
        return {"username": username, "tenant_id": tenant_id,
                "tenant_name": tenant_name, "tenant_ids": tenant_ids,
                "nickname": (user.nickname or username) if user else username,
                "avatar": (user.avatar or "") if user else "",
                "role": role, "level": get_role_level(role),
                "role_label": role_label,
                "role_labels": get_role_label_store().get(tenant_id),
                "department": str(member.get("department") or ""),
                "memberships": store.memberships(username),
                "permissions": PERMISSIONS,
                "features": get_features(tenant_id),
                "tenant_info": tenant_info,
                "can_configure_external_tools": role == "super_admin"}
    except Exception:
        # 取不到就**全开**：读不到 ≠ 没开通，宁可放行也不能把客户整个模块关掉。
        from ..utils.tenant_features import DEFAULT_FEATURES
        return {"username": "", "tenant_id": "default",
                "tenant_name": "默认空间", "tenant_ids": ["default"],
                "nickname": "", "avatar": "",
                "role": "viewer", "level": 0,
                "role_label": ROLES["viewer"]["name"],
                "role_labels": {}, "department": "", "memberships": [],
                "features": dict(DEFAULT_FEATURES),
                # 🔴 这一条**不跟着 fail-open**：模块开不开是"读不到 ≠ 没开通"，
                # 而这个键决定的是**平台级配置屏要不要渲染**。取不到身份就没有超管可言，
                # 宁可少渲染一个入口（真超管刷新一次就回来了），
                # 也不能给一个身份未确认的会话摆出配置面。缺键与 False 同义，仍显式写出来
                # —— 与上面 `features` 同一条「归一在服务端收口」。
                "can_configure_external_tools": False}
