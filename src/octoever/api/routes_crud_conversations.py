"""多轮对话管理。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from .deps import get_conversation_store
from .schemas import (
    ConversationDetailOut, ConversationOut, ConversationTurnOut, ConversationUpdateRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations():
    store = get_conversation_store()
    convs = store.list_all()
    return [
        ConversationOut(
            id=c.id, title=c.title, created_at=c.created_at,
            updated_at=c.updated_at, turn_count=store.count_turns(c.id),
        )
        for c in convs
    ]


@router.post("/conversations", response_model=ConversationOut)
async def create_conversation():
    store = get_conversation_store()
    conv = store.create()
    return ConversationOut(
        id=conv.id, title=conv.title, created_at=conv.created_at,
        updated_at=conv.updated_at, turn_count=0,
    )


@router.get("/conversations/{conv_id}", response_model=ConversationDetailOut)
async def get_conversation(conv_id: str):
    store = get_conversation_store()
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
async def delete_conversation(conv_id: str):
    store = get_conversation_store()
    if store.delete(conv_id):
        return {"status": "deleted", "id": conv_id}
    raise HTTPException(status_code=404, detail="Conversation not found")


@router.delete("/conversations")
async def clear_all_conversations():
    store = get_conversation_store()
    convs = store.list_all()
    count = 0
    for c in convs:
        if store.delete(c.id):
            count += 1
    logger.info(f"已删除 {count} 个对话")
    return {"status": "ok", "deleted": count}


@router.put("/conversations/{conv_id}")
async def update_conversation_title(conv_id: str, req: ConversationUpdateRequest):
    store = get_conversation_store()
    conv = store.get(conv_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    store.update_title(conv_id, req.title)
    return {"status": "ok", "id": conv_id, "title": req.title}
