"""行级权限（RLS）配置 API —— 设计稿 `docs/archive/rls-design.md` §10。

三条与本仓其它配置接口不同的地方：

1. **PUT 是整份覆盖写，且必填 `enabled` 与 `rules`**：缺键直接 400。
   （`⚪ 空数组` 与 `⚪ 键不存在` 必须分开 —— 少传一个键就把全空间规则清空，
   是本仓踩过的坑：`skills` 键误发 `[]` 静默删光全平台能力包。）
2. **配置损坏时 PUT 仍可用**：那正是唯一的恢复路径。校验不过则**不落盘**，
   内存里的旧策略继续生效。
3. **预览是纯只读 dry-run**：本模块**没有导入任何 executor**，结构上不可能执行 SQL。
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Request

from ..utils.permissions import require_permission
from ..utils.rls_policy import (
    RlsConfigError,
    RlsPolicy,
    apply_rls,
    get_rls_store,
)
from .deps import audit_action, get_tenant

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/rls", tags=["rls"])


def _summary(policy: RlsPolicy) -> dict:
    return {
        "rules": len(policy.rules),
        "enabled_rules": len(policy.active_rules),
        "users": len(policy.user_attrs),
    }


@router.get("/policies")
async def get_rls_policies(request: Request):
    """读整份策略 + 解析统计。🔴 损坏也要**返回 200 + 原因**，否则界面只能显示「加载失败」。"""
    require_permission(request, "masking_config")
    store = get_rls_store(get_tenant(request))
    policy = store.load()
    return {
        **policy.to_dict(),
        "exists": store.path.exists(),
        "broken": policy.is_broken,
        "broken_reason": policy.broken_reason,
        "stats": _summary(policy),
    }


@router.put("/policies")
async def put_rls_policies(request: Request):
    """整份覆盖写。先校验后落盘；写审计（规则增删 + 开关）。"""
    username = require_permission(request, "system_config")
    tenant_id = get_tenant(request)
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"请求体不是合法 JSON: {e}") from e
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    # 🔴 整份覆盖写：缺键 ≠ 空值。少传 `rules` 就把全空间规则清空——必须显式传 `[]`
    for key in ("enabled", "rules"):
        if key not in body:
            raise HTTPException(
                status_code=400,
                detail=f"缺少字段 {key}（本接口是整份覆盖写；清空请显式传 []）")

    store = get_rls_store(tenant_id)
    old = store.load()
    old_ids = {r.id for r in old.rules}
    try:
        new = RlsPolicy.from_dict({
            "version": body.get("version", 1),
            "enabled": body["enabled"],
            "admin_bypass_roles": body.get("admin_bypass_roles") or ["super_admin"],
            "user_attrs": body.get("user_attrs") or {},
            "rules": body["rules"],
        })
    except RlsConfigError as e:
        # ⛔ 校验不过**不落盘**：写出去一份坏策略 = 全空间查询全部 403
        raise HTTPException(status_code=400, detail=f"策略校验失败: {e}") from e

    store.save(new, by=username)

    new_ids = {r.id for r in new.rules}
    audit_action(request, "行级权限配置", json.dumps({
        "enabled": new.enabled,
        "rules": len(new.rules),
        "added": sorted(new_ids - old_ids),
        "removed": sorted(old_ids - new_ids),
    }, ensure_ascii=False))
    logger.info(f"行级权限策略已更新: tenant={tenant_id} by={username} "
                f"rules={len(new.rules)} enabled={new.enabled}")
    return {**new.to_dict(), "exists": store.path.exists(), "broken": False,
            "broken_reason": "", "stats": _summary(new)}


@router.post("/preview")
async def preview_rls(request: Request):
    """按指定身份 dry-run 一次：返回**注入后的 SQL**与命中规则，⛔ 不执行。

    Body: `{sql, username?, role?, datasource_id?, db_name?}`；缺省身份 = 调用者本人。
    """
    require_permission(request, "system_config")
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"请求体不是合法 JSON: {e}") from e
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    sql = str(body.get("sql") or "").strip()
    if not sql:
        raise HTTPException(status_code=400, detail="sql 不能为空")

    result = apply_rls(
        sql=sql,
        tenant_id=get_tenant(request),
        username=str(body.get("username") or request.scope.get("username", "")),
        role=str(body.get("role") or request.scope.get("role", "")),
        datasource_id=str(body.get("datasource_id") or ""),
        db_name=str(body.get("db_name") or ""),
        # 预览是 dry-run：写审计会把「管理员看了一眼」变成安全事件噪音
        audit_enabled=False,
    )
    return {
        "ok": result.ok,
        "blocked": result.blocked,
        "code": result.code,
        "sql": result.sql,
        "changed": result.sql.strip() != sql,
        "applied": result.applied,
        "bypassed": result.bypassed,
        "rule_ids": result.rule_ids,
        "would_rules": result.would_rules,
        "rule_details": result.rule_details,
    }
