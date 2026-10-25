"""资产台账 API（批 1）—— `/api/v1/admin/catalog/assets`。

📐 设计稿：`docs/archive/platform-capability-batch1-design.md` §1.4。

入口（🔴 加端点必须能回答"用户从哪点进去"）：
`/` 主工作台 → 数据源管理 → 某数据源「目录」→ 数据地图弹层里的「登记」按钮。
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..utils.datasource_store import get_datasource_store
from .asset_catalog import (
    asset_db_key, get_asset, list_assets, update_asset, upsert_assets,
)
from .lineage import lineage_graph, lineage_impact, mark_stale_for_missing_assets
from .routes import _require_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/catalog", tags=["catalog"])

#: 台账写失败计数。fail-soft 不等于静默 —— 没有任何计数时，"台账到底写没写"只能猜。
try:  # pragma: no cover —— 依赖缺失降级 no-op（与 crawl/metrics.py 同款）
    from prometheus_client import Counter

    _WRITE_FAIL = Counter(
        "asset_catalog_write_fail_total",
        "资产台账写入失败次数（fail-soft：失败不阻断目录页）",
        ["stage"],
    )
except Exception:  # pragma: no cover
    _WRITE_FAIL = None


def _count_fail(stage: str) -> None:
    if _WRITE_FAIL is not None:
        try:
            _WRITE_FAIL.labels(stage=stage).inc()
        except Exception:  # pragma: no cover
            pass


def _tenant(request: Request) -> str:
    _, tenant_id, _ = _require_admin(request)
    return tenant_id


class AssetPatch(BaseModel):
    display_name: str | None = None
    description: str | None = None
    owner: str | None = None
    tags: str | None = None
    status: str | None = None


class SyncRequest(BaseModel):
    datasource_id: str = Field(default="", description="空 = 该空间全部数据源")


@router.get("/assets")
async def list_data_assets(request: Request, datasource_id: str = "",
                           q: str = "", owner: str = "", status: str = "",
                           limit: int = 200, offset: int = 0):
    """资产列表。台账为空时返回空列表（目录页会回落到实时内省）。"""
    tenant_id = _tenant(request)
    return await asyncio.to_thread(
        list_assets, tenant_id,
        datasource_id=datasource_id or None,
        q=q, owner=owner, status=status, limit=limit, offset=offset,
    )


@router.get("/assets/{asset_id}")
async def get_data_asset(asset_id: str, request: Request):
    tenant_id = _tenant(request)
    item = await asyncio.to_thread(get_asset, tenant_id, asset_id)
    if item is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    return item


@router.get("/assets/{asset_id}/lineage")
async def get_asset_lineage(asset_id: str, request: Request,
                            direction: str = "up", depth: int = 3):
    """任务级血缘（批 1-2）：`up` = 数据从哪来 · `down` = 流向哪。

    应用层 BFS（深度 ≤ 5）；图太大时 `truncated=true` —— 界面必须如实说"可能不全"。
    """
    tenant_id = _tenant(request)
    try:
        graph = await asyncio.to_thread(lineage_graph, tenant_id, asset_id,
                                        direction=direction, depth=depth)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if graph is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    return graph


@router.get("/impact")
async def get_lineage_impact(request: Request):
    """血缘影响面（按数据源聚合）—— 删除数据源 / 停用表**之前**看的那个数。

    入口：数据源管理 → 删除按钮武装态；资产详情 → 状态改「停用」。
    🔴 空结果 = 本空间没有任何血缘边，**不等于**"删了安全"（图是作业自己声明的，
       没登记的链路它不知道）—— 界面必须如实这么写，⛔ 别渲染成"无影响"。
    """
    tenant_id = _tenant(request)
    return await asyncio.to_thread(lineage_impact, tenant_id)


@router.put("/assets/{asset_id}")
async def update_data_asset(asset_id: str, body: AssetPatch, request: Request):
    """人工编辑：描述 / 责任人 / 标签 / 状态 / 显示名。

    🔴 内省侧字段（last_seen_at 等）**不在这里改**；未知字段由 store 直接拒。
    """
    tenant_id = _tenant(request)
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if not patch:
        raise HTTPException(status_code=400, detail="没有要修改的字段")
    try:
        item = await asyncio.to_thread(update_asset, tenant_id, asset_id, patch)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if item is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    # 🔴 台账是人工维护的治理数据（责任人 / 标签 / 状态）—— 必须能回答「谁改的」。
    # detail 只放字段名，⛔ 不放值（标签可能带内部信息）。
    from ..api.deps import audit_action
    audit_action(request, "更新数据资产",
                 f"id={asset_id} fields={','.join(sorted(patch))}")
    return item


@router.post("/sync")
async def sync_data_assets(request: Request, body: SyncRequest | None = None):
    """把数据源的内省结果并进台账（人工触发的全量同步）。

    🔴 单源失败**不影响其他源**，也不让接口整体 500：逐源收集错误，返回明细。
    🔴 `mark_missing=True` 只在这里用 —— 目录页传的是过滤+截断后的列表，不能标 missing。
    """
    tenant_id = _tenant(request)
    ds_filter = (body.datasource_id if body else "") or ""

    store = get_datasource_store()
    items = [d for d in store.list(tenant_id)
             if d.get("id") != "__generated__"]  # 伪数据源，没有真实连接
    if ds_filter:
        items = [d for d in items if d.get("id") == ds_filter]
        if not items:
            raise HTTPException(status_code=404, detail="数据源不存在")

    # 实例级数据源（db_name 为空）需要先选库，同步端点不替人做这个决定
    targets = []
    skipped = []
    for d in items:
        db = (d.get("db_name") or "").strip()
        if not db:
            skipped.append({"datasource_id": d.get("id", ""), "name": d.get("name", ""),
                            "reason": "实例级数据源需先选择库"})
            continue
        targets.append((d.get("id", ""), db, (d.get("db_type") or "").strip().lower()))

    from .datasource_routes import _introspect_tables  # 延迟导入，避免循环

    results = []
    for ds_id, db, db_type in targets:
        # 🔴 与目录页共用同一口径：单库类型的台账 `db_name` 恒为空串，
        # 否则同一张表会落成两行（唯一键拦不住）。
        key_db = asset_db_key(db_type, db)
        try:
            tables, _ = await asyncio.to_thread(_introspect_tables, tenant_id, ds_id, db, True)
            stat = await asyncio.to_thread(upsert_assets, tenant_id, ds_id, key_db, tables,
                                           mark_missing=True)
            # 表消失 ⇒ 相关血缘边标 stale（🔴 只改状态，⛔ 不删边：历史链路本身要保留）
            try:
                stat["stale_edges"] = await asyncio.to_thread(
                    mark_stale_for_missing_assets, tenant_id, ds_id)
            except Exception as e:  # noqa: BLE001 标 stale 失败不影响同步结果
                from .lineage import count_fail as _lineage_fail

                _lineage_fail("mark_stale")
                logger.warning(f"血缘标 stale 失败 ds={ds_id}: {e}")
                stat["stale_edges"] = None      # null = 失败（⛔ 不是 0）
            results.append({"datasource_id": ds_id, "db_name": db, "ok": True, **stat})
        except Exception as e:  # noqa: BLE001 单源失败如实上报，⛔ 不吞成空结果
            _count_fail("sync")
            logger.warning(f"资产同步失败 ds={ds_id} db={db}: {e}")
            results.append({"datasource_id": ds_id, "db_name": db, "ok": False,
                            "error": str(e)[:200]})

    # 🔴 同步会新增/刷新整批台账行，也会把消失表的相关血缘边标 stale ——
    # 只记汇总（⛔ 不逐表记：一次同步可能有几百张表，会淹掉审计表）。
    from ..api.deps import audit_action
    ok = sum(1 for r in results if r.get("ok"))
    audit_action(
        request, "同步数据资产",
        f"数据源 {ok}/{len(results)} 成功 · 跳过 {len(skipped)} · "
        f"新增 {sum(int(r.get('created') or 0) for r in results)} · "
        f"刷新 {sum(int(r.get('refreshed') or 0) for r in results)} · "
        f"消失 {sum(int(r.get('missing') or 0) for r in results)}",
    )
    return {"results": results, "skipped": skipped}
