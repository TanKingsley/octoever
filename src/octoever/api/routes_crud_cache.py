"""缓存 + 查询历史管理。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from .deps import get_cache, get_history_store, get_tenant
from ..utils.permissions import require_permission
from .schemas import HistoryEntryOut, HistoryListOut, HistoryStatsOut

logger = logging.getLogger(__name__)
router = APIRouter()


# ══ Cache ══

@router.get("/cache/stats")
async def cache_stats(request: Request):
    cache = get_cache(get_tenant(request))
    if cache is None:
        return {"enabled": False}
    return {"enabled": True, **cache.stats()}


@router.delete("/cache")
async def clear_cache(request: Request):
    require_permission(request, "cache")
    cache = get_cache(get_tenant(request))
    if cache is None:
        return {"status": "disabled", "cleared": 0}
    count = cache.clear()
    logger.info(f"语义缓存已清空，删除 {count} 条")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "配置变更", f"清空语义缓存: {count} 条",
          request.client.host if request.client else "")
    return {"status": "ok", "cleared": count}


# ══ History ══

@router.get("/history/hot")
async def hot_queries(request: Request, limit: int = 10):
    store = get_history_store(get_tenant(request))
    from collections import Counter
    counter = Counter()
    for e in store.list_all():
        q = e.question.strip()
        if len(q) > 3:
            counter[q] += 1
    top = counter.most_common(limit)
    return [{"question": q, "count": c, "sql": "", "id": ""} for q, c in top if c >= 2]


@router.get("/history", response_model=HistoryListOut)
async def list_history(request: Request, 
    limit: int = 50, offset: int = 0, search: str = "", favorite_only: bool = False,
):
    store = get_history_store(get_tenant(request))
    entries = store.list_all(limit=limit, offset=offset, search=search, favorite_only=favorite_only)
    total = store.count(favorite_only=favorite_only)
    fav_count = store.count(favorite_only=True)
    return HistoryListOut(
        entries=[HistoryEntryOut(**e.to_dict()) for e in entries],
        total=total, favorite_count=fav_count,
    )


@router.get("/history/stats", response_model=HistoryStatsOut)
async def history_stats(request: Request):
    store = get_history_store(get_tenant(request))
    return HistoryStatsOut(total=store.count(), favorite_count=store.count(favorite_only=True))


@router.delete("/history/{entry_id}")
async def delete_history(request: Request, entry_id: str):
    require_permission(request, "cache")
    store = get_history_store(get_tenant(request))
    if store.delete(entry_id):
        return {"status": "deleted", "id": entry_id}
    raise HTTPException(status_code=404, detail="History entry not found")


@router.delete("/history")
async def clear_history(request: Request):
    require_permission(request, "cache")
    store = get_history_store(get_tenant(request))
    count = store.clear()
    logger.info(f"查询历史已清空，删除 {count} 条")
    return {"status": "ok", "cleared": count}


@router.post("/history/{entry_id}/favorite")
async def toggle_favorite(entry_id: str, request: Request):
    store = get_history_store(get_tenant(request))
    new_state = store.toggle_favorite(entry_id)
    if new_state is None:
        raise HTTPException(status_code=404, detail="History entry not found")
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "收藏管理",
          f"切换收藏: entry_id={entry_id}, state={new_state}",
          request.client.host if request.client else "")
    return {"status": "ok", "id": entry_id, "favorite": new_state}
