"""数据脱敏配置 API。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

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
