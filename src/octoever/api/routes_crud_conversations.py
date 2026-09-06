"""多轮对话管理。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from .deps import get_conversation_store, get_tenant
from ..utils.permissions import require_permission
from .schemas import (
    ConversationDetailOut, ConversationOut, ConversationTurnOut, ConversationUpdateRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(request: Request):
    store = get_conversation_store(get_tenant(request))
    return [
        ConversationOut(
            id=c.id, title=c.title, created_at=c.created_at,
            updated_at=c.updated_at, turn_count=n,
        )
        for c, n in store.list_with_counts()   # 单条 GROUP BY，替代逐条 count_turns 的 N+1
    ]


@router.post("/conversations", response_model=ConversationOut)
async def create_conversation(request: Request):
    store = get_conversation_store(get_tenant(request))
    conv = store.create()
    return ConversationOut(
        id=conv.id, title=conv.title, created_at=conv.created_at,
        updated_at=conv.updated_at, turn_count=0,
    )


@router.get("/conversations/{conv_id}", response_model=ConversationDetailOut)
async def get_conversation(request: Request, conv_id: str):
    store = get_conversation_store(get_tenant(request))
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    turns = store.get_all_turns(conv_id)
    return ConversationDetailOut(
        id=conv.id, title=conv.title, created_at=conv.created_at,
        updated_at=conv.updated_at,
        turns=[ConversationTurnOut(**t.to_dict()) for t in turns],
    )


@router.delete("/conversations/{conv_id}")
async def delete_conversation(request: Request, conv_id: str):
    store = get_conversation_store(get_tenant(request))
    if store.delete(conv_id):
        return {"status": "deleted", "id": conv_id}
    raise HTTPException(status_code=404, detail="Conversation not found")


@router.delete("/conversations")
async def clear_all_conversations(request: Request):
    require_permission(request, "cache")
    store = get_conversation_store(get_tenant(request))
    convs = store.list_all()
    count = 0
    for c in convs:
        if store.delete(c.id):
            count += 1
    logger.info(f"已删除 {count} 个对话")
    return {"status": "ok", "deleted": count}


@router.put("/conversations/{conv_id}")
async def update_conversation_title(request: Request, conv_id: str, req: ConversationUpdateRequest):
    store = get_conversation_store(get_tenant(request))
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    store.update_title(conv_id, req.title)
    return {"status": "ok", "id": conv_id, "title": req.title}
