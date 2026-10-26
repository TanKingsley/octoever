"""字段标注 API（P0-4）—— 描述 / 枚举值 / 值域。

入口：**数据地图弹层**（`ds-catalog-modal`，每列一行可编辑）。
只读那一侧不需要新入口 —— `GET /admin/datasources/{id}/catalog` 的每列已经带上
`annotation` 字段（写 `None` = 读取失败，与分级的 `None` 同一口径）。

🔴 三条红线（照 `docs/pending-worklist.md` §P0-4）：
- 值域**只提示、不强校验**（不参与 SQL 校验，也不进脱敏/分级）；
- 枚举进**提示词**时单字段截到 50 个并提示总数，配置屏不截；
- 与分级（`data_levels.json`）、脱敏（`masking.json`）**分文件**。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request, Response

from ..utils.column_annotations import get_annotations_store, parse_import_csv
from ..utils.permissions import require_permission
from .deps import audit_action, get_tenant

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/column-annotations", tags=["column-annotations"])

#: 导入 CSV 的大小上限（2 MB ≈ 几万列标注；再大更可能是传错了文件）
MAX_IMPORT_BYTES = 2 * 1024 * 1024


@router.get("")
async def get_annotations(request: Request):
    """`{table: {column: {description, enum_values, range}}}`（只含有标注的列）。"""
    require_permission(request, "masking_config")
    return get_annotations_store(get_tenant(request)).get_all()


@router.post("")
async def set_annotation(request: Request):
    """设置/清除一列的标注。

    Body: `{table, column, description?, enum_values?, range?}`。
    - 三者都为空 ⇒ **删除**该列标注（回到「没有标注」，⛔ 不留一条空记录）。
    - `range` 只接受 `{min, max}` 两个**字符串**；⛔ 不做数值校验（值域是提示不是约束）。
    """
    require_permission(request, "masking_config")
    body = await request.json()
    table = str(body.get("table") or "").strip()
    column = str(body.get("column") or "").strip()
    if not table or not column:
        raise HTTPException(status_code=400, detail="table 和 column 不能为空")
    raw_enums = body.get("enum_values")
    if raw_enums is not None and not isinstance(raw_enums, (list, tuple)):
        raise HTTPException(status_code=400, detail="enum_values 必须是字符串数组")
    if len(raw_enums or []) > 500:
        raise HTTPException(status_code=400, detail="单个字段的枚举值最多 500 个")

    store = get_annotations_store(get_tenant(request))
    try:
        saved = store.set_column(table, column, {
            "description": body.get("description"),
            "enum_values": raw_enums,
            "range": body.get("range"),
            # O-9：列角色（measure / dimension / time / key）。空串/未知值 ⇒ 自动推断。
            "role": body.get("role"),
        }, by=getattr(request.state, "username", "") or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    action = "设置" if saved else "清除"
    audit_action(request, "修改字段标注", f"{action}: {table}.{column}")
    logger.info(f"字段标注{action}: {table}.{column}")
    return {"status": "ok", "annotation": saved}


@router.get("/lint")
async def lint_annotations(request: Request):
    """标注体检：只报告，**⛔ 不阻断保存**（与 `GET /semantic/lint` 同一纪律）。

    O-10#3 起多一类**悬挂引用**：标注指向的表/列在当前表结构里不存在。这类仍会
    照旧拼进提示词 —— 模型一直读到「一个不存在的字段的业务含义」。
    ⚠️ `scan.failures` 必须给：没扫到的数据源不能算「没问题」。
    """
    require_permission(request, "masking_config")
    import asyncio

    from ..semantic.dangling import check_annotations, collect_schema
    from ..utils.column_annotations import lint_annotations as _lint

    tenant = get_tenant(request)
    cfg = get_annotations_store(tenant).get_all()
    schema, failures = await asyncio.to_thread(collect_schema, tenant)
    items = _lint(cfg) + check_annotations(cfg, schema)
    return {"items": items, "total": len(items),
            "scan": {"tables": len(schema), "failures": failures}}


@router.get("/export")
async def export_annotations(request: Request):
    """导出 CSV（Excel 可直接编辑；导入同一份文件即往返）。

    🔴 文件名用纯 ASCII：中文名在部分浏览器/代理下会变成乱码或触发下载失败。
    """
    require_permission(request, "masking_config")
    text = get_annotations_store(get_tenant(request)).export_csv()
    return Response(
        content=text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="column_annotations.csv"'},
    )


@router.post("/import")
async def import_annotations(request: Request):
    """导入 CSV（`{csv: "..."}`）。返回各类计数 + **逐行错误**。

    - 空记录 = 清除该列；本来就没有的算 skipped（⛔ 不该报成「删了 N 列」）；
    - `errors` 带行号（从 2 起）：没有行号，用户没法在 Excel 里找到那一行。
    """
    require_permission(request, "masking_config")
    body = await request.json()
    text = body.get("csv")
    if not isinstance(text, str):
        raise HTTPException(status_code=400, detail="csv 必须是字符串")
    if len(text.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=400, detail="CSV 超过 2 MB，请拆分后再导入")
    rows, errors = parse_import_csv(text)
    if errors and not rows:
        raise HTTPException(status_code=400, detail=errors[0]["error"])
    store = get_annotations_store(get_tenant(request))
    result = store.import_rows(rows, by=getattr(request.state, "username", "") or "")
    action = (f"字段标注导入: 新增 {result['added']} · 更新 {result['updated']}"
              f" · 清除 {result['cleared']} · 跳过 {result['skipped']}")
    audit_action(request, "导入字段标注", action)
    logger.info(action)
    return {"status": "ok", **result, "parse_errors": errors}
