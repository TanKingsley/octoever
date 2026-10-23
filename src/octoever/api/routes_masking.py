"""数据脱敏配置 API。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..utils.data_levels import LEVELS, get_levels_store
from ..utils.data_masking import get_masker
from ..utils.permissions import require_permission
from .deps import audit_action, get_tenant

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/masking", tags=["masking"])


@router.get("/config")
async def get_masking_config(request: Request):
    """获取手动脱敏配置 {table: {column: rule_name}}。"""
    require_permission(request, "masking_config")
    masker = get_masker(get_tenant(request))
    return masker.get_config()


@router.post("/config")
async def set_masking_rule(request: Request):
    """设置/取消脱敏规则。
    Body: {"table": "...", "column": "...", "rule": "手机号" | ""}
    rule 为空字符串则取消该列的脱敏。
    """
    require_permission(request, "masking_config")
    body = await request.json()
    table = body.get("table", "").strip()
    column = body.get("column", "").strip()
    rule = body.get("rule", "")

    if not table or not column:
        raise HTTPException(status_code=400, detail="table 和 column 不能为空")

    masker = get_masker(get_tenant(request))
    masker.set_config(table, column, rule)
    audit_action(request, "config", f"脱敏规则: {table}.{column} -> {rule or '取消'}")
    logger.info(f"脱敏规则: {table}.{column} rule={rule or '取消'}")
    return {"status": "ok"}


@router.get("/levels")
async def get_data_levels(request: Request):
    """获取列级分级标签 {table: {column: level}}。

    ⚠️ 未分级的列**不出现**（不是 `public`）—— 前端据此把缺失显示成「未分级」。
    """
    require_permission(request, "masking_config")
    return get_levels_store(get_tenant(request)).get_levels()


@router.post("/levels")
async def set_data_level(request: Request):
    """设置/清除列级分级。
    Body: {"table": "...", "column": "...", "level": "public|internal|sensitive|core|"}
    level 为空字符串则回到「未分级」（⛔ 不是 public）。
    """
    require_permission(request, "masking_config")
    body = await request.json()
    table = (body.get("table") or "").strip()
    column = (body.get("column") or "").strip()
    level = (body.get("level") or "").strip()
    if not table or not column:
        raise HTTPException(status_code=400, detail="table 和 column 不能为空")

    store = get_levels_store(get_tenant(request))
    try:
        store.set_level(table, column, level, by=request.scope.get("username", ""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit_action(request, "config",
                 f"数据分级: {table}.{column} -> {LEVELS.get(level, '未分级')}")
    return {"status": "ok", "table": table, "column": column, "level": level}
