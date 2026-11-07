"""收藏夹 + 分享 + 业务看板。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request
from .deps import (
    get_fewshot_retriever, get_fewshot_store, get_schema_whitelist, get_tenant, get_validator,
)
from ..fewshot import curation
from ..utils.permissions import has_permission, require_permission

logger = logging.getLogger(__name__)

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


# 收藏的可更新字段白名单（照 `_BOARD_UPDATABLE` 的先例）。
# 🔴 `published` **必须留在外面**：它只能由 `PUT /favorites/{id}/published` 一个路由写
# —— 只有那条有 `library` 门 + 语料入/出库的副作用。放开它 = 出现第二个**无权限**的写面，
# 「发布 ⇒ 入语料」这条不变式就被绕过了（viewer 也能把任意收藏塞进语料）。
_FAV_UPDATABLE = ("name", "question", "sql", "group", "insight",
                  "followup_questions", "analysis_type")


async def _ingest_into_corpus(request: Request, tenant_id: str, fav) -> dict:
    """发布后的语料收录。权限不够 / 空 SQL / 语法错都**只跳过**，绝不改 `published`。

    问题库是业务面：不能因为收录失败（角色不足、schema 抖动、向量库不可用）就让发布本身失败。
    """
    if not has_permission(request, "template"):
        return {"action": "skipped", "reason": "insufficient_permission",
                "required_role": "analyst",
                "detail": "已发布到问题库；收录为 few-shot 示例需要分析师及以上"}
    table_names, schema_columns = get_schema_whitelist(tenant_id)
    return await curation.ingest_favorite(
        fav=fav,
        store=get_fewshot_store(tenant_id),
        retriever=get_fewshot_retriever(tenant_id),
        validator=get_validator(),
        table_names=table_names, schema_columns=schema_columns,
    )


async def _remove_from_corpus(tenant_id: str, fav_id: str) -> dict:
    """把某收藏派生的语料清干净。**刻意不带权限参数**（见 `curation` 的注释）。"""
    return await curation.remove_favorite_from_corpus(
        fav_id=fav_id,
        store=get_fewshot_store(tenant_id),
        retriever=get_fewshot_retriever(tenant_id),
    )


@router.get("/favorites")
async def list_favorites(request: Request, group: str = "", limit: int = 100, offset: int = 0):
    from ..utils.favorites_store import get_favorites_store
    tenant_id = get_tenant(request)
    store = get_favorites_store(tenant_id)
    # `corpus_ingested`：这条收藏是否已在 few-shot 语料里。收藏卡片上那枚「已收录/未收录」徽标读它
    # —— 40 级的人看不到语料内容，但必须看得到「我这次发布**没被收录**」，否则就是静默 no-op。
    # 语料侧出问题不该连带把整个收藏面板打挂 ⇒ 兜底成空集合（徽标退化为「未收录」）。
    try:
        ingested = curation.curated_fav_ids(get_fewshot_store(tenant_id))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"读取语料收录状态失败，收藏列表降级为「未收录」: {e}")
        ingested = set()
    items = []
    for f in store.list_all(group=group if group != "__all__" else ""):
        d = f.to_dict()
        d["corpus_ingested"] = f.id in ingested
        items.append(d)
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
    # 与「发布」同档（library=40）。原先这里是**无权限写面** —— viewer 也能改任意收藏的
    # 名称/分组/问答内容，包括**已经在问题库里被业务侧看着的**那条（发布是 editor+ 的事，
    # 但改内容没有门，等于绕过了发布这道门）。`_FAV_UPDATABLE` 只管字段白名单，不是权限。
    require_permission(request, "library")
    from ..utils.favorites_store import get_favorites_store
    store = get_favorites_store(get_tenant(request))
    updates = {k: v for k, v in req.items() if k in _FAV_UPDATABLE}
    fav = store.update(fav_id, **updates)
    if fav:
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"更新收藏: {fav.name}",
              request.client.host if request.client else "")
        return fav.to_dict()
    raise HTTPException(status_code=404, detail="收藏不存在")


@router.put("/favorites/{fav_id}/published")
async def set_favorite_published(fav_id: str, req: dict, request: Request):
    """收藏发布/下架开关（问题库策展）：editor+ 才可操作。

    **发布成功会顺带把这条问答对收进 NL2SQL 的 few-shot 语料**（`corpus` 字段回传结果），
    但「收录」这一档要 analyst+（`template`）—— 所以 40 级的人发布照常成功、只是不入语料，
    且结果**如实回传**（`corpus.reason == "insufficient_permission"`），前端据此提示，
    **不静默 no-op**。下架则**无条件**出库（理由见 `curation.remove_favorite_from_corpus`）。
    """
    require_permission(request, "library")
    from ..utils.favorites_store import get_favorites_store
    tenant_id = get_tenant(request)
    store = get_favorites_store(tenant_id)
    fav = store.get(fav_id)
    if not fav:
        raise HTTPException(status_code=404, detail="收藏不存在")

    if req.get("published", False):
        # 顺序：先入库、后落 published。入库失败绝不能挡住发布（问题库是业务面），
        # 反方向（published 先 True 而语料没进去）是**良性**的：重发一次或点「补收已发布收藏」即修复。
        corpus = await _ingest_into_corpus(request, tenant_id, fav)
        fav = store.update(fav_id, published=True) or fav
        verb = "发布"
    else:
        # 顺序：先出库、后落 published。反过来的话，出库中途失败会留下
        # 「已下架、但示例还在被检索」的幽灵 —— 正是本批要消灭的那类不一致。
        corpus = await _remove_from_corpus(tenant_id, fav_id)
        fav = store.update(fav_id, published=False) or fav
        verb = "下架"

    from ..utils.audit_log import audit
    audit(request.scope.get("username", ""), "收藏管理", f"{verb}问题库收藏: {fav.name}",
          request.client.host if request.client else "")
    return {**fav.to_dict(), "corpus": corpus}


@router.delete("/favorites/{fav_id}")
async def delete_favorite(fav_id: str, request: Request):
    from ..utils.favorites_store import get_favorites_store
    tenant_id = get_tenant(request)
    store = get_favorites_store(tenant_id)
    fav = store.get(fav_id)
    if fav and fav.published:
        # 已发布问题库收藏 = 策展内容，业务(viewer)无权删除，防止误删精选问题
        require_permission(request, "library")
    # 派生语料一并清掉：否则收藏没了、few-shot 示例还在被向量检索（幽灵）。
    # 与下架同理，这一步**不设 60 门槛** —— 它是删除动作的副作用，不是独立动作。
    await _remove_from_corpus(tenant_id, fav_id)
    if store.delete(fav_id):
        from ..utils.audit_log import audit
        audit(request.scope.get("username", ""), "收藏管理", f"删除收藏: id={fav_id}",
              request.client.host if request.client else "")
        return {"status": "ok"}
    raise HTTPException(status_code=404, detail="收藏不存在")


@router.delete("/favorites/by-question")
async def delete_favorite_by_question(req: dict, request: Request):
    """🔴 **这条路由目前是死的（一直被上面的 `/favorites/{fav_id}` 吃掉）。**

    路由注册顺序是「先 `{fav_id}`、后 `by-question`」⇒ FastAPI 按注册序匹配，
    `DELETE /favorites/by-question` 会命中路径参数路由、拿 `fav_id="by-question"` 去查库，
    查不到 → 404。也就是说本端点**从来没有生效过**（全仓也确实零调用方：前端的取消收藏
    走的是 `query-history.js` 自己遍历匹配再逐条 `DELETE /favorites/{id}`，是它的替代品）。

    本批**刻意不修这个顺序** —— 修了就是把一个从来没跑过的写面**新启用**（还带着零权限门），
    属于本批范围之外的净风险。若将来要让它生效：**先把它移到 `/favorites/{fav_id}` 之前**，
    并同时补上 `library` 门 + 出库（`_remove_from_corpus`），否则它会成为一个
    无权限的「按问题删收藏」入口，且留下幽灵语料。
    """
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
    """卡片 / 整板 + **文件分享**合并成一张列表（「分享管理」那一屏）。

    🔴 两类记录的「打开地址」不同（`/share/{sid}` vs `/fs/{sid}`）⇒ 每条都带 `url`，
    前端 ⛔ 别再按 id 自己拼（拼错的表现是"列表里有、点开是别的东西/404"）。
    """
    from ..utils.file_share_store import list_for_tenant
    from ..utils.share_store import get_share_store
    tenant = get_tenant(request)
    out = [{"id": s.id, "kind": s.kind, "question": s.question,
            "created_at": s.created_at, "expires_at": s.expires_at}
           for s in get_share_store(tenant).list_all()]
    out.extend({"id": s["id"], "kind": "file", "question": s["filename"],
                "created_at": s["created_at"], "expires_at": s["expires_at"],
                "url": f"/fs/{s['id']}"}
               for s in list_for_tenant(tenant))
    return out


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


# ══ 文件分享（公开只读）══
#
# 创建 / 查看 / 撤销都在 `/agent/attachments/{conv}/{id}/share`（要登录、要作用域）；
# 这里只有两条**匿名**读路径 —— sid 即凭证，与 `/shares/{sid}` 同一套口径。
# ⚠️ 租户中间件对它们单独放行（`middleware/tenant.py`），⛔ 不是把整个
# `/api/v1/file-shares` 前缀标成 public：那个前缀下还有需要登录的写面。

@router.get("/file-shares/{sid}")
async def get_file_share(sid: str):
    """分享链接的公开元数据（文件名 / 大小 / 何时失效 / 怎么预览）。

    🔴 **只回文件本身的信息**，⛔ 不带 tenant / owner / 会话 / 附件 id —— 打开链接的
    人没有账号，也没有任何理由知道这份文件原本属于谁。过期与不存在**同一个 404**。
    """
    from ..utils import file_share_store

    rec = file_share_store.get(sid)
    if not rec:
        raise HTTPException(status_code=404, detail="分享不存在或已过期")
    return file_share_store.public_dict(rec)


@router.get("/file-shares/{sid}/raw")
async def get_file_share_raw(sid: str, inline: int = 0, as_: str = Query("", alias="as")):
    """公开下载 / 内联读**这一份**文件的字节。

    🔴 **路径只由记录自己拼**（租户 + 会话 + 附件 id + 后缀），⛔ 不接受任何调用方
    传的路径成分；`..` / `/` 在 `shared_path` 里被挡，拼不出去。
    🔴 内联**只给 `INLINE_TYPES`**（pdf / 常见图片 / text/plain）—— `text/html`、
    `image/svg+xml` 不在里面：它们能在本站源里执行脚本。网页演示稿的预览走
    "取文本 + iframe srcdoc 沙箱"，⛔ 不是把响应当文档渲染。
    🔴 `Cache-Control: no-store`：**到期必须真的到期** —— 让浏览器或中间缓存
    留一份副本，等于把"1 小时后失效"变成"缓存说了算"。

    🆕 2026-11-07 `?as=` 两档（用户：「分享出去的文件都支持预览」）：
    - `as=text`：发**解析产物**（`{id}.parsed.txt`）而不是原字节 —— docx/xlsx/pptx/doc
      的原字节浏览器读不了，能给它看的只有上传时抠出来的全文（**版式不保留**）。
      没有产物 ⇒ 404（页面据此回落到"只能下载"，⛔ 不是把空文本当预览）。
    - `as=pdf`：docs/表格/幻灯片先转 PDF 再发（最保真）。转不出来 ⇒ 503 + 一句能读的
      原因，页面回落 `as=text`。⚠️ 这是**匿名**端点，转换有全局串行闸 + 按文件缓存
      （`office_render`），同一份文件只会真转一次。
    """
    from fastapi import Response

    from ..utils import file_share_store

    rec = file_share_store.get(sid)
    if not rec:
        raise HTTPException(status_code=404, detail="分享不存在或已过期")

    if as_ == "text":
        text, cut = file_share_store.parsed_text(rec)
        if not text:
            raise HTTPException(status_code=404, detail="这份文件没有可预览的文字")
        return Response(
            content=text,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff",
                     **({"X-Truncated": "1"} if cut else {})},
        )

    if as_ == "pdf":
        from ..utils import office_render
        from ..utils.office_render import RENDERABLE_EXTS

        if (rec.get("ext") or "").lower() not in RENDERABLE_EXTS:
            raise HTTPException(status_code=400, detail="这一类文件不支持转 PDF 预览")
        src = file_share_store.path_for(rec)
        out = file_share_store.render_path_for(rec)
        if src is None or not src.exists() or out is None:
            raise HTTPException(status_code=404, detail="文件已不在")
        try:
            # 🔴 转换是同步阻塞的子进程活，直接跑会堵死事件循环（同 `routes_agent`
            # 的 `_ensure_rendered` 那条）。
            import asyncio
            await asyncio.to_thread(office_render.ensure_pdf, src, out)
        except office_render.RenderError as e:
            raise HTTPException(status_code=503, detail=e.message) from e
        return Response(
            content=out.read_bytes(),
            media_type="application/pdf",
            headers={
                "Content-Disposition": file_share_store.content_disposition(
                    f"{rec['filename']}.pdf", f"{rec['id']}.pdf", "inline"),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    path = file_share_store.path_for(rec)
    if path is None or not path.exists():
        # 原文件被删（或磁盘上的孤儿被清掉）—— 链接随之失效，⛔ 不是 500
        raise HTTPException(status_code=404, detail="文件已不在")
    media = file_share_store.content_type(rec["filename"], rec["ext"])
    disposition = ("inline" if (inline and file_share_store.inline_ok(media))
                   else "attachment")
    return Response(
        content=path.read_bytes(),
        media_type=media,
        headers={
            "Content-Disposition": file_share_store.content_disposition(
                rec["filename"], f"{rec['id']}.{rec['ext']}", disposition),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/file-shares/{sid}/prepare")
async def prepare_file_share_pdf(sid: str):
    """🆕 把一份 `.pptx` 分享**先转好**，再让页面挂 `<iframe>`（JSON 说结论）。

    🔴 为什么要多这一条（照 `routes_agent.prepare_attachment_render` 的先例）：
    `<iframe>` 自己分不出"转失败"与"转得慢" —— 它只会显示阅读器自己的错误页。
    这一条先把话用 JSON 说清楚（`ok:false` 走 **200**，是这份文件的一种正常结论，
    ⛔ 不是接口故障），页面才分得清"先等一会儿 / 换成文本 / 只能下载"。

    ⚠️ 只服务 `render_pdf=true` 的分享；其余类型直接 `ok:false`，页面本来也不会问。
    """
    from ..utils import file_share_store, office_render

    rec = file_share_store.get(sid)
    if not rec:
        raise HTTPException(status_code=404, detail="分享不存在或已过期")
    if not file_share_store.can_render_pdf(rec):
        # 后缀不支持 / 机器上没装引擎 —— 两种都说成"这一类转不出来"，页面回落文本。
        return {"ok": False, "reason": "unsupported",
                "message": "这台服务器没有安装转换引擎，无法转成 PDF 预览。"}
    src = file_share_store.path_for(rec)
    out = file_share_store.render_path_for(rec)
    if src is None or not src.exists() or out is None:
        raise HTTPException(status_code=404, detail="文件已不在")
    try:
        import asyncio
        await asyncio.to_thread(office_render.ensure_pdf, src, out)
    except office_render.RenderError as e:
        return {"ok": False, "reason": e.code, "message": e.message}
    except Exception as e:  # noqa: BLE001 —— 转换层任何异常都不该 500 掉整条预览
        logger.warning("📄 分享页转 PDF 未预期失败（%s）: %s", sid, e)
        return {"ok": False, "reason": "failed", "message": "转换时出现未预期的错误。"}
    return {"ok": True}


@router.delete("/file-shares/{sid}")
async def delete_file_share_admin(sid: str, request: Request):
    """「分享管理」里删一条文件分享（**要登录**，只限本空间）。

    ⚠️ 与文件屏那条撤销（`DELETE /agent/attachments/{conv}/{id}/share`）**不是一回事**：
    那条只认建链接的人、按附件作用域；这条是管理列表，按租户删、**含已过期**的记录
    （过期的不给个删除出口就会永远躺在列表里）。
    """
    from ..utils import file_share_store
    from ..utils.audit_log import audit

    rec = file_share_store.delete_by_id(get_tenant(request), sid)
    if not rec:
        raise HTTPException(status_code=404, detail="分享不存在")
    audit(request.scope.get("username", ""), "分享管理",
          f"删除文件分享: id={sid}, {rec['filename'][:50]}",
          request.client.host if request.client else "")
    return {"status": "ok"}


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


# ══ 看板报告导出（BR-6） ══
#
# 🔴 为什么这一件事要服务端做：前端那两颗按钮原来是**假的**。
#    · 「PDF」= `window.open(一份 HTML); w.print()` ⇒ 弹的是打印对话框，**没有任何文件**；
#    · 「Word」= 把 HTML 存成 `.doc` ⇒ 后缀是 Word，内容是网页。
#    按钮写着「下载」，落盘却是零字节或一个 Word 打开会骂人的文件，而页面全绿。
#    ⇒ 出文件这一步走 `utils/doc_export.export()`（全仓唯一实现，中文/表格/字体都验过）。
#
# 🔴 为什么收**前端传来的正文**而不是服务端重算：看板报告是**草稿件**（BR-2），
#    用户可以在弹窗里改字。重算一遍等于把他改的那份丢掉；而正文里的数字仍然只来自
#    各卡**已缓存**的结果 —— 这条路的语义与看板本身一致，⛔ 不假装那是正式件。
_BOARD_EXPORT_FORMATS = ("docx", "pdf")
_BOARD_EXPORT_MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}
#: 形状闸。⛔ 不做"发多大转多大"：一张 2x 的 echarts PNG 就 200~400KB，
#: 一次请求里同一份字节要活四份（收到 → base64 解出的 bytes → docx 内部复制 → 响应体）。
_BOARD_EXPORT_MAX_IMAGES = 40
_BOARD_EXPORT_MAX_IMAGE_BYTES = 4 * 1024 * 1024
_BOARD_EXPORT_MAX_CHARS = 200_000
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _board_export_image(cid: str, raw) -> bytes:
    """一张卡片的图表 → PNG 字节。形状不对就 400 并**点名是哪张卡**。

    🔴 按**魔术字节**认图片，⛔ 不按 `data:` 前缀或后缀猜：前缀和内容对不上时，
    一路放进去只会得到一份"打开是空白/坏图"的文件，而导出当时全绿
    （同 `xlsx` 那条：`XLSX.read()` 对任意字节都"成功"）。
    """
    import base64
    import binascii

    if not isinstance(raw, str) or not raw.strip():
        raise HTTPException(status_code=400, detail=f"卡片 {cid} 的图表是空的")
    s = raw.strip()
    if s.startswith("data:"):
        comma = s.find(",")
        if comma < 0 or ";base64" not in s[:comma]:
            raise HTTPException(status_code=400,
                                detail=f"卡片 {cid} 的图表不是 base64 data URI")
        s = s[comma + 1:]
    try:
        blob = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail=f"卡片 {cid} 的图表不是合法 base64")
    if not blob.startswith(_PNG_MAGIC):
        raise HTTPException(status_code=400,
                            detail=f"卡片 {cid} 的图表不是 PNG（只收真图片）")
    if len(blob) > _BOARD_EXPORT_MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"卡片 {cid} 的图表太大（{len(blob) // 1024}KB，"
                   f"上限 {_BOARD_EXPORT_MAX_IMAGE_BYTES // (1024 * 1024)}MB）")
    return blob


@router.post("/boards/{bid}/report/export")
async def export_board_report(bid: str, req: dict, request: Request):
    """看板报告 → **真** docx/pdf 字节流（`Content-Disposition: attachment`）。

    ## 授权：与「读这个看板」同一条判据

    能在屏上看到这些数的人就能导出 —— 导出没有放大任何他本来就看得见的东西。
    🔴 **先判看板、再判载荷**：顺序反了的话，一个看不到这份看板的人用一份坏载荷
    就能拿到 400，而载荷正常时拿到 404 ⇒ 两个码之间的差就是一个存在性探针。

    ## 图表：前端画、服务端嵌

    `images` 是 `{卡片 id: "data:image/png;base64,…"}`。正文里的 `[图表:<卡片 id>]`
    占位符在这里换成**独占一行**的 `![](board:<卡片 id>)` —— `doc_export` 只认
    "整行就是一个图片"这种块（写在句子中间会原样吐出来，这在本仓是既有约定）。
    没带图片的占位符**原样留着**：读者会看到 `[图表:xxx]`，那是"这里本来有张图、
    这次没画出来"，⛔ 不能悄悄删掉让它看起来像本来就没有。
    """
    from ..utils.board_store import board_can_see, get_board_store

    # ① 授权先于一切（见 docstring「存在性探针」）
    store = get_board_store(get_tenant(request))
    username = request.scope.get("username", "")
    role = request.scope.get("role", "user")
    board = store.get_board(bid)
    if not board:
        raise HTTPException(status_code=404, detail="看板不存在")
    if not board_can_see(board, username, role):
        raise HTTPException(status_code=403, detail="无权查看该看板")

    # ② 载荷
    fmt = str(req.get("format") or "").strip().lower().lstrip(".")
    if fmt not in _BOARD_EXPORT_FORMATS:
        raise HTTPException(status_code=400,
                            detail=f"不支持的导出格式：{fmt or '（空）'}；"
                                   f"可用：{'/'.join(_BOARD_EXPORT_FORMATS)}")
    markdown = req.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        raise HTTPException(status_code=400, detail="报告正文是空的，没有可导出的东西")
    if len(markdown) > _BOARD_EXPORT_MAX_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"报告正文太长（{len(markdown)} 字，上限 {_BOARD_EXPORT_MAX_CHARS}）")
    title = str(req.get("title") or "").strip()[:120] or str(board.name or "")

    raw_images = req.get("images")
    raw_images = raw_images if isinstance(raw_images, dict) else {}
    if len(raw_images) > _BOARD_EXPORT_MAX_IMAGES:
        raise HTTPException(
            status_code=400,
            detail=f"图表太多（{len(raw_images)} 张，上限 {_BOARD_EXPORT_MAX_IMAGES}）")
    images: dict[str, bytes] = {}
    body = markdown
    for cid, raw in raw_images.items():
        key = f"board:{cid}"
        images[key] = _board_export_image(str(cid), raw)
        # 独立成行：`doc_export._IMG_RE` 认的是"整行一个图片"。
        body = body.replace(f"[图表:{cid}]", f"\n\n![]({key})\n\n")

    from ..utils.doc_export import ExportError, export_async, suggested_name

    try:
        data = await export_async(body, fmt, title=title, images=images)
    except ExportError as e:
        # `str(e)` 是给人看的中文（缺库 / 形状不合），⛔ 别裹成 500
        raise HTTPException(status_code=400, detail=str(e))

    filename = suggested_name(title or "看板报告", fmt)
    try:
        from ..utils.audit_log import audit

        audit(username, "看板导出",
              f"报告导出: bid={bid} fmt={fmt} 卡片={len(images)} 字节={len(data)}",
              request.client.host if request.client else "")
    except Exception as e:  # noqa: BLE001 —— 审计写不进去不能拦着用户拿文件
        logger.warning(f"[board] 导出审计写入失败: {e}")

    from urllib.parse import quote

    from fastapi.responses import Response

    return Response(
        content=data, media_type=_BOARD_EXPORT_MEDIA[fmt],
        headers={
            # 中文文件名走 RFC 5987；给不出 ASCII 兜底的那份也不能带中文
            "Content-Disposition":
                f"attachment; filename=\"board-report.{fmt}\"; "
                f"filename*=UTF-8''{quote(filename)}",
        })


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
