"""列级权限（列 ACL）管理面 API —— 设计稿 `docs/archive/column-acl-design.md` §6。

与 RLS 配置接口同形（`routes_rls.py`），三条必须保持的行为：

1. **GET 损坏也回 200 + 原因**：界面的唯一任务是告诉管理员「为什么坏、怎么修」，
   ⛔ 不能只显示一个「加载失败」。读取失败时 `broken_reason` 就是修复线索。
2. **PUT 是整份覆盖写，且必填 `enabled` / `rules`**：缺键直接 400。
   `[]` 与「键不存在」必须分开 —— 少传一个键就把全空间规则清空，是本仓踩过的坑
   （`skills` 键误发 `[]` 静默删光全平台能力包）。
3. **配置损坏时 PUT 仍可用**：那是唯一的恢复路径。校验不过则**不落盘**，
   磁盘上的旧文件保持原样（内存里的旧策略继续生效）。

⚠️ 与只读侧的语义差异（刻意，不是疏漏）：
- 读写侧的 `allow_roles=[]` 仍然 = **谁都不给**（手工改文件是合法配置，见批 A C11）；
- 但本接口**拒绝空数组**：管理面收到的空数组几乎都是前端漏传/勾选器 bug，
  让它落盘等于把整列对所有人关掉，且界面看起来是「保存成功」。
  真要关死请显式写文件，或把规则改成只留一个谁都没有的角色（非法角色会被拒）。
"""

from __future__ import annotations

import json
import logging
from collections import Counter

from fastapi import APIRouter, HTTPException, Request

from ..db.tenant_connector import get_connector
from ..utils.column_acl import AclPolicy, default_bypass_roles, get_acl_store
from ..utils.permissions import ROLES, get_role_level, require_permission
from .deps import audit_action, get_tenant

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/column-acl", tags=["column-acl"])

#: 整份覆盖写的必填键。⛔ 缺键 ≠ 空值（见模块 docstring 第 2 条）
_REQUIRED_KEYS = ("enabled", "rules")


def _available_roles() -> list[dict]:
    """给前端的角色清单（按级别升序，与权限等级表的观感一致）。"""
    return [
        {"id": rid, "name": meta.get("name", rid), "level": meta.get("level", 0)}
        for rid, meta in sorted(ROLES.items(), key=lambda kv: kv[1].get("level", 0))
    ]


def _validate_roles(policy: AclPolicy) -> None:
    """🔴 `get_role_level` 不认识的写法一律拒 —— 拼错角色名会变成「谁都不给」，
    而界面上看不出任何异常（最危险的那种静默失效）。"""
    for rule in policy.rules:
        if not rule.allow_roles:
            raise HTTPException(
                status_code=400,
                detail=f"规则 {rule.id} 的 allow_roles 不能为空"
                       "（空数组在读写侧语义是「谁都不给」，管理接口拒绝这种误传）")
        unknown = [r for r in rule.allow_roles if get_role_level(r) <= 0]
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"规则 {rule.id} 含未知角色: {', '.join(unknown)}"
                       f"（已知角色: {', '.join(sorted(ROLES))}）")


def _schema_warnings(tenant_id: str, rules) -> list[str]:
    """表/列是否在内省结果里 —— **只提示、不拒绝**。

    多库、未选库、数据源暂时连不上时内省可能拿不到；硬拒会让规则根本存不进去
    （正是「配置保存失败但没人知道为什么」的形状）。每条规则只报一句，去重保序。
    """
    groups: dict[tuple[str, str], list] = {}
    for rule in rules:
        if not rule.datasource:
            # 平台级规则不带数据源：没有 schema 可对，静默跳过
            continue
        groups.setdefault((rule.datasource, rule.db), []).append(rule)

    warnings: list[str] = []
    seen: set[str] = set()

    def add(msg: str) -> None:
        if msg not in seen:
            seen.add(msg)
            warnings.append(msg)

    for (datasource, db), group in groups.items():
        try:
            tables = get_connector(tenant_id, datasource, db or None).get_all_tables_info()
        except Exception as e:  # noqa: BLE001 —— 内省失败只影响提示，不影响保存
            add(f"数据源 {datasource} 无法内省（{type(e).__name__}），表/列存在性未校验")
            continue
        by_name: dict[str, object] = {}
        for t in tables or []:
            name = (getattr(t, "name", "") or "").strip().lower()
            if name:
                by_name[name] = t
            qualified = (getattr(t, "qualified_name", "") or "").strip().lower()
            if qualified:
                by_name[qualified] = t
        for rule in group:
            table = by_name.get(rule.table.strip().lower())
            if table is None:
                add(f"{datasource}: 表 {rule.table} 不在内省结果里（未拒绝，可能尚未内省）")
                continue
            columns = {
                str((c.get("name") if isinstance(c, dict) else c) or "").strip().lower()
                for c in (getattr(table, "columns", None) or [])
            }
            if rule.column.strip().lower() not in columns:
                add(f"{datasource}: 列 {rule.table}.{rule.column} 不在内省结果里（未拒绝）")
    return warnings


def _rule_keys(rules) -> Counter:
    """审计用的规则身份。⛔ 不用 `id`：它缺省时由位置生成（`r1`、`r2`），
    改一下顺序就会让「没变的规则」在审计里同时算 added + removed。"""
    return Counter(
        f"{r.datasource}|{r.db}|{r.table}.{r.column}" for r in rules)


def _payload(store, policy: AclPolicy, *, warnings: list[str] | None = None) -> dict:
    return {
        **policy.to_dict(),
        "exists": store.path.exists(),
        "broken": policy.is_broken,
        "broken_reason": policy.broken_reason,
        "available_roles": _available_roles(),
        # 出厂旁路名单（「管理员也受约束」开关关掉时要恢复它）。⛔ 前端别硬编码
        "default_bypass_roles": default_bypass_roles(),
        "warnings": list(warnings or []),
    }


@router.get("")
async def get_column_acl(request: Request):
    """读整份策略。🔴 损坏也返回 200 + `broken_reason`（界面靠它给出修复指引）。"""
    require_permission(request, "masking_config")
    store = get_acl_store(get_tenant(request))
    return _payload(store, store.load())


@router.put("")
async def put_column_acl(request: Request):
    """整份覆盖写。先校验后落盘；写审计（开关 + 规则增删）。"""
    username = require_permission(request, "system_config")
    tenant_id = get_tenant(request)
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"请求体不是合法 JSON: {e}") from e
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="请求体必须是 JSON 对象")
    # 🔴 整份覆盖写：缺键 ≠ 空值。少传 `rules` 就把全空间规则清空——必须显式传 `[]`
    for key in _REQUIRED_KEYS:
        if key not in body:
            raise HTTPException(
                status_code=400,
                detail=f"缺少字段 {key}（本接口是整份覆盖写；清空请显式传 []）")

    # 只取受支持的键：⛔ 不透传 `updated_at` / `updated_by`（那两列由 store.save 写）
    incoming = {"enabled": body["enabled"], "rules": body["rules"]}
    if "admin_bypass_roles" in body:
        incoming["admin_bypass_roles"] = body["admin_bypass_roles"]
    try:
        new = AclPolicy.from_dict(incoming)
    except ValueError as e:
        # ⛔ 校验不过不落盘：坏策略会让所有读面 503（fail-closed）
        raise HTTPException(status_code=400, detail=f"列级权限策略校验失败: {e}") from e
    _validate_roles(new)

    warnings = _schema_warnings(tenant_id, new.rules)

    store = get_acl_store(tenant_id)
    old = store.load()
    store.save(new, by=username)

    added = sorted((_rule_keys(new.rules) - _rule_keys(old.rules)).elements())
    removed = sorted((_rule_keys(old.rules) - _rule_keys(new.rules)).elements())
    audit_action(request, "列级权限配置", json.dumps({
        "enabled": new.enabled,
        "rules": len(new.rules),
        "added": added,
        "removed": removed,
    }, ensure_ascii=False))
    logger.info("列级权限策略已更新: tenant=%s by=%s rules=%d enabled=%s",
                tenant_id, username, len(new.rules), new.enabled)
    return _payload(store, new, warnings=warnings)
