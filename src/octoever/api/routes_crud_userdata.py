"""收藏夹 + 分享 + 业务看板。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from .deps import get_tenant
from ..utils.permissions import require_permission

router = APIRouter()


# ══ Favorites ══

@router.post("/favorites/groups")
async def create_favorite_group(req: dict, request: Request):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    name = req.get("name", "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="分组名不能为空")
    if store.add_group(name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"创建收藏分组: {name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": name}
    raise HTTPException(status_code=409, detail="分组已存在")


@router.put("/favorites/groups/{name}")
async def rename_favorite_group(name: str, req: dict, request: Request):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    new_name = req.get("name", "").strip()
    if not new_name:
        raise HTTPException(status_code=400, detail="新名称不能为空")
    if store.rename_group(name, new_name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"重命名收藏分组: {name} → {new_name}",
              request.client.host if request.client else "")
        return {"status": "ok", "name": new_name}
    raise HTTPException(status_code=404, detail="分组不存在或不可重命名")


@router.delete("/favorites/groups/{name}")
async def delete_favorite_group(name: str, request: Request):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    if store.delete_group(name):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"删除收藏分组: {name}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分组不存在或不可删除")


@router.get("/favorites")
async def list_favorites(request: Request, group: str = "", limit: int = 100, offset: int = 0):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    items = [f.to_dict() for f in store.list_all(group=group if group != "__all__" else "")]
    return {"items": items[offset:offset + limit], "total": len(items), "groups": store.list_groups()}


@router.get("/favorites/library")
async def list_favorite_library(request: Request):
    """问题库（业务侧浏览）：只返回已发布收藏，按分组归类。

    与指标字典同构：数据团队(editor+)在收藏面板打发布，业务(viewer)在这里浏览
    精选问题并点击跳工作台执行。无 require_permission（viewer 可读，同 GET /semantic/dictionary）。
    """
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    favs = [f for f in store.list_all(published=True)]
    count_by_group: dict[str, int] = {}
    for f in favs:
        g = (f.group or "默认").strip() or "默认"
        count_by_group[g] = count_by_group.get(g, 0) + 1
    groups = [{"name": g, "count": c} for g, c in count_by_group.items()]
    return {"items": [f.to_dict() for f in favs], "total": len(favs), "groups": groups,
            "published_only": True}


@router.post("/favorites")
async def create_favorite(req: dict, request: Request):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    fav = store.add(
        name=req.get("name", req.get("question", "")[:50]),
        question=req.get("question", ""), sql=req.get("sql", ""),
        group=req.get("group", "默认"), insight=req.get("insight", ""),
        followup_questions=req.get("followup_questions", []),
        analysis_type=req.get("analysis_type", ""),
    )
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "收藏管理", f"添加收藏: {fav.name}",
          request.client.host if request.client else "")
    return fav.to_dict()


@router.put("/favorites/{fav_id}")
async def update_favorite(fav_id: str, req: dict, request: Request):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    fav = store.update(fav_id, **req)
    if fav:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"更新收藏: {fav.name}",
              request.client.host if request.client else "")
        return fav.to_dict()
    raise HTTPException(status_code=404, detail="收藏不存在")


@router.put("/favorites/{fav_id}/published")
async def set_favorite_published(fav_id: str, req: dict, request: Request):
    """收藏发布/下架开关（问题库策展）：editor+ 才可操作。"""
    require_permission(request, "library")
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    fav = store.update(fav_id, published=bool(req.get("published", False)))
    if fav:
        from ..utils.audit_log import audit
        verb = "发布" if fav.published else "下架"
        audit(request.scope.get("username", ""), "收藏管理", f"{verb}问题库收藏: {fav.name}",
              request.client.host if request.client else "")
        return fav.to_dict()
    raise HTTPException(status_code=404, detail="收藏不存在")


@router.delete("/favorites/{fav_id}")
async def delete_favorite(fav_id: str, request: Request):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    fav = store.get(fav_id)
    if fav and fav.published:
        # 已发布问题库收藏 = 策展内容，业务(viewer)无权删除，防止误删精选问题
        require_permission(request, "library")
    if store.delete(fav_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"删除收藏: id={fav_id}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="收藏不存在")


@router.delete("/favorites/by-question")
async def delete_favorite_by_question(req: dict, request: Request):
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    question = req.get("question", "")
    if store.delete_by_question(question):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"取消收藏: {question[:50]}...",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="收藏不存在")


# ══ Shares ══

@router.post("/shares")
async def create_share(req: dict, request: Request):
    from ..utils.share_store import get_share_store
    kind = req.get("kind", "card")
    cards = req.get("cards") if isinstance(req.get("cards"), list) else None
    if kind == "board" and cards is not None:
        # 整板合集：封顶 20 张卡片、每张最多 100 行，防单条分享体积失控
        cards = cards[:20]
        for c in cards:
            if isinstance(c, dict):
                if not isinstance(c.get("rows"), list):
                    c["rows"] = []
                c["rows"] = c["rows"][:100]
                if not isinstance(c.get("columns"), list):
                    c["columns"] = []
    s = get_share_store(get_tenant(request)).create(
        question=req.get("question", ""), sql=req.get("sql", ""),
        insight=req.get("insight", ""), columns=req.get("columns", []),
        rows=req.get("rows", []), chart_img=req.get("chart_img", ""),
        expire_days=req.get("expire_days", 7), kind=kind, cards=cards)
    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "分享管理",
          f"创建分享: id={s.id}, kind={kind}, expire={req.get('expire_days', 7)}天",
          request.client.host if request.client else "")
    return {"id": s.id, "url": f"/share/{s.id}"}


@router.get("/shares/list")
async def list_shares(request: Request):
    from ..utils.share_store import get_share_store
    store = get_share_store(get_tenant(request))
    return [{"id": s.id, "kind": s.kind, "question": s.question, "created_at": s.created_at, "expires_at": s.expires_at}
            for s in store.list_all()]


@router.get("/shares/{sid}")
async def get_share(request: Request, sid: str):
    from ..utils.share_store import get_share_store
    s = get_share_store(get_tenant(request)).get(sid)
    if s:
        return s.to_dict()
    raise HTTPException(status_code=404, detail="分享不存在或已过期")


@router.delete("/shares/{sid}")
async def delete_share_admin(sid: str, request: Request):
    from ..utils.share_store import get_share_store
    if get_share_store(get_tenant(request)).delete(sid):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "分享管理", f"删除分享: id={sid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="分享不存在")


# ══ Boards ══

# PUT /boards/{bid} 允许更新的字段白名单（禁止 owner / tenant 转移）
_BOARD_UPDATABLE = ("name", "visibility", "visible_roles", "status", "description", "sort_order")


def _editable_board_or_raise(store, bid: str, username: str, role: str):
    """取看板并校验当前用户可编辑；不存在 404，无权 403。"""
    from ..utils.board_store import board_can_edit
    board = store.get_board(bid)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    if not board_can_edit(board, username, role):
        raise HTTPException(status_code=403, detail="无权编辑该看板")
    return board


@router.get("/boards")
async def list_boards(request: Request, limit: int = 50, offset: int = 0):
    """列出当前用户可见的看板（业务前门按可见性过滤）。"""
    from ..utils.board_store import get_board_store
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    boards = get_board_store(get_tenant(request)).list_boards(username, role)
    return [b.to_dict() for b in boards[offset:offset + limit]]


@router.post("/boards")
async def create_board(req: dict, request: Request):
    require_permission(request, "board_create")
    from ..utils.board_store import get_board_store
    username = request.scope.get("username", "")
    b = get_board_store(get_tenant(request)).create_board(
        req.get("name", "新看板"), owner=username,
        visibility=req.get("visibility", "team"),
        visible_roles=req.get("visible_roles") or [],
        status=req.get("status", "published"),
        description=req.get("description", ""),
        sort_order=req.get("sort_order"))  # 未传时 store 自动 max+1
    from ..utils.audit_log import audit
    audit(username, "看板管理", f"创建看板: {b.name} (id={b.id})",
          request.client.host if request.client else "")
    return b.to_dict()


@router.delete("/boards/{bid}")
async def delete_board(bid: str, request: Request):
    from ..utils.board_store import get_board_store, board_can_edit
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    board = store.get_board(bid)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    if not board_can_edit(board, username, role):
        raise HTTPException(status_code=403, detail="无权删除该看板")
    store.delete_board(bid)
    from ..utils.audit_log import audit
    audit(username, "看板管理", f"删除看板: id={bid}",
          request.client.host if request.client else "")
    return {"status": "ok"}


@router.post("/boards/{bid}/cards")
async def add_board_card(bid: str, req: dict, request: Request):
    require_permission(request, "board_create")
    from ..utils.board_store import get_board_store
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    _editable_board_or_raise(store, bid, username, role)
    card = store.add_card(bid,
        question=req.get("question", ""), sql=req.get("sql", ""),
        chart_type=req.get("chart_type", "bar"),
        x_col=req.get("x_col", 0), y_col=req.get("y_col", 1))
    if card:
        from ..utils.audit_log import audit
        audit(username, "看板管理",
              f"添加卡片: bid={bid}, cid={card.id}, question={req.get('question', '')[:50]}",
              request.client.host if request.client else "")
        return card.to_dict()
    raise HTTPException(status_code=404, detail="看板不存在")


@router.put("/boards/{bid}")
async def update_board(bid: str, req: dict, request: Request):
    require_permission(request, "board_create")
    from ..utils.board_store import get_board_store
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    _editable_board_or_raise(store, bid, username, role)
    updates = {k: v for k, v in req.items() if k in _BOARD_UPDATABLE}
    if updates and store.update_board(bid, **updates):
        from ..utils.audit_log import audit
        audit(username, "看板管理", f"更新看板: id={bid}, fields={list(updates.keys())}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")


@router.put("/boards/{bid}/cards/{cid}")
async def update_board_card(bid: str, cid: str, req: dict, request: Request):
    require_permission(request, "board_create")
    from ..utils.board_store import get_board_store
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    _editable_board_or_raise(store, bid, username, role)
    if store.update_card(bid, cid, **req):
        from ..utils.audit_log import audit
        audit(username, "看板管理", f"更新卡片: bid={bid}, cid={cid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="卡片不存在")


@router.delete("/boards/{bid}/cards/{cid}")
async def delete_board_card(bid: str, cid: str, request: Request):
    require_permission(request, "board_create")
    from ..utils.board_store import get_board_store
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    _editable_board_or_raise(store, bid, username, role)
    if store.delete_card(bid, cid):
        from ..utils.audit_log import audit
        audit(username, "看板管理", f"删除卡片: bid={bid}, cid={cid}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="卡片不存在")


@router.put("/boards/{bid}/reorder")
async def reorder_cards(bid: str, req: dict, request: Request):
    require_permission(request, "board_create")
    from ..utils.board_store import get_board_store
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    _editable_board_or_raise(store, bid, username, role)
    if store.reorder_cards(bid, req.get("card_ids", [])):
        from ..utils.audit_log import audit
        audit(username, "看板管理",
              f"卡片排序: bid={bid}, count={len(req.get('card_ids', []))}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="看板不存在")


@router.get("/boards/{bid}/results")
async def get_board_card_results(bid: str, request: Request, card_ids: str = ""):
    """批量读取看板卡片的结果缓存（一次请求，避免每卡一次并发查询）。"""
    from ..utils.board_store import get_board_store, board_can_see
    cids = [c for c in card_ids.split(",") if c]
    if not cids:
        return {}
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    board = store.get_board(bid)
    if not board:  # 看板必须属于当前租户
        raise HTTPException(status_code=404, detail="看板不存在")
    if not board_can_see(board, username, role):
        raise HTTPException(status_code=403, detail="无权查看该看板")
    return store.get_results_for_cards(cids)


@router.put("/boards/{bid}/cards/{cid}/result")
async def save_board_card_result(bid: str, cid: str, req: dict, request: Request):
    """保存卡片结果缓存（columns + rows，最多 500 行）。"""
    require_permission(request, "board_create")
    from ..utils.board_store import get_board_store
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    _editable_board_or_raise(store, bid, username, role)
    board = store.get_board(bid)
    if not board or not any(c.id == cid for c in board.cards):
        raise HTTPException(status_code=404, detail="卡片不存在")
    store.save_result(cid, req.get("columns", []), req.get("rows", []))
    return {"status": "ok"}
