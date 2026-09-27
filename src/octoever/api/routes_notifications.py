"""站内通知中心 API —— **我的**收件箱（列行 / 未读数 / 标已读）。

## 🔴 它是平台面，不是 agent 模块的端点

收件箱今天只承载智能调度任务的事件，但归 agent 模块会把两件事一起做坏：
① 关掉智能调度会顺手 403 掉一条与它无关的读路径（已经收到的那条通知突然看不见了）；
② 它是**平台设施**层的东西 —— 分类口径是「端点是否**只**为某一个可售卖模块的
工作流服务」（`cost/store.py` 的 `NON_MODULE_ROUTES` 上方那段），而这一层以后会
加别的产出方。⇒ 登记在 `NON_MODULE_ROUTES`，与它的同胞 `/api/v1/alerts`（外发告警）
同层：**一个管发出去了、一个管收到了什么**。

⚠️ 代价如实登记：模块关掉后老行仍可读 ⇒ 前端在 `features.agent` 关掉时**隐藏铃铛**
做到事实收敛（前端那一半在 `static/js/app.js`）。

## 🔴 所有权才是真守卫，角色门只是底线

`_require_role(request, "viewer")` 是平台面无模块闸时的**最低限度**。真正保证
「看不到别人的行」的是作用域：订阅者恒为 `_current_user(request)`，
而**别人的行从来没被读进过进程**（`NotificationInbox` 的每个查询都带
`tenant_id + owner_user_id` 两个 WHERE）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Request

from ..alerts.inbox import NotificationInbox
from .routes_extraction_utils import _require_role, get_tenant

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/notifications", tags=["notifications"])

#: 单次批量标已读的 id 上限。照 `crawl/routes.py` 的 `ids[:500]`
#: （`POST /crawl/tasks/batch-delete`）——**静默截断**而不是 400（与 crawl 同口径：
#: 前端传多了说明它自己算错了，为此让整批失败反而更难查）。
_MAX_IDS = 500

#: `page_size` 上限。⚠️ **100 而不是 crawl 的 500**：本表有 200 条/（租户，用户）的
#: 保留上限（`alerts/inbox.py::_RETENTION`），写 500 只会让人以为这里有 500 行的分页需求。
_MAX_PAGE_SIZE = 100


def _current_user(request: Request) -> str:
    """当前登录用户名 —— 收件箱的 owner 作用域。

    🔴 取不到时**必须报错**，绝不能回落空串：空串 = 租户级，
    而收件箱**不存在**租户级行（`NotificationInbox` 会 `ValueError`）⇒
    静默落空串会让「我的通知」变成一条 500 路径，而真正的原因藏在 400 里。

    ⚠️ 本函数是**第三份**照抄（另外两份：`routes_alerts.py` / `routes_agent.py`）。
    本仓既定做法就是照抄（跨 router 导私有名会造出 router→router 耦合），
    代价靠一条闸门兜住：`tests/test_notifications_api.py` 用 AST 断言三份逐字相同。
    """
    username = (request.scope.get("username") or "").strip()
    if not username:
        raise HTTPException(status_code=400, detail="无法识别当前用户")
    return username


def _box(request: Request) -> NotificationInbox:
    """本请求的收件箱。**所有**端点都从这里取，作用域只有这一处定义。"""
    return NotificationInbox(get_tenant(request), _current_user(request))


@router.get("")
async def list_notifications(request: Request,
                             page: int = Query(1, ge=1),
                             page_size: int = Query(20, ge=1, le=_MAX_PAGE_SIZE),
                             unread: bool = Query(False)):
    """我的通知，按时间倒序分页。

    信封与 crawl 的列表同形：`{items, total, page, page_size}`。

    ⚠️ 单行载荷是**窄投影**：没有 `dedupe_key` / `tenant_id` / `owner_user_id`
    （作用域是隐含的，回吐它们等于给前端一个「可以按 owner 过滤」的错觉）。
    """
    _require_role(request, "viewer")
    return _box(request).list(page=page, page_size=page_size, unread_only=unread)


@router.get("/unread-count")
async def unread_count(request: Request):
    """未读数（铃铛角标）。

    🔴 **单独一个轻端点，⛔ 不许搭在列表响应里**：轮询的是**未读数**
    （每个开着的标签页每 30s 一次），而列表只在抽屉打开时取一次。
    搭在一起 = 每 30s 拉 20 行 JSON × 每个标签页。
    """
    _require_role(request, "viewer")
    return {"count": _box(request).unread_count()}


@router.post("/read")
async def mark_read(request: Request):
    """把这几条标为已读，返回改动行数。

    ⚠️ 传别人的 id **不会报错**，但也改不动任何行（`updated == 0`）——
    `_scoped` 已经把 `owner_user_id` 写进 WHERE。⛔ 别加「先查一遍 id 存不存在」，
    那会把「别人的 id」与「不存在的 id」区分开（可被枚举）。
    """
    _require_role(request, "viewer")
    body = await request.json()
    ids = body.get("ids")
    if not isinstance(ids, list):
        raise HTTPException(status_code=400, detail="ids 必须是数组")
    return {"updated": _box(request).mark_read(ids[:_MAX_IDS])}


@router.post("/read-all")
async def mark_all_read(request: Request):
    """把我的**全部未读**标为已读，返回改动行数。"""
    _require_role(request, "viewer")
    return {"updated": _box(request).mark_all_read()}
