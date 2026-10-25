"""资源目录对外读面（批 1-4 v1.2）—— `GET /api/v1/assets/*`。

📐 决定记录：`docs/pending-worklist.md` 批 1-4「仍延后两项」② —— 当时写的是
「要定『资产目录对机器凭据开哪条读路径』，独立决策」。2026-10-25 定：**开这条**。

**为什么需要它**（⛔ 别把它看成 `admin/catalog` 的重复实现）：

`/api/v1/admin/catalog/*` 走 `_require_admin`，而 API Key 的作用域**只收窄、不放宽**
（见 `utils/api_scopes.py` 抬头）⇒ 一个服务账号想读资源目录，唯一办法是被授予
admin 角色。对一个「统一数据服务」来说方向是反的：目录读权限本该由**签发那把 key
的人**通过 `assets:read` 作用域显式授予，而不是靠把账号提权。

🔴 因此本路径**只对机器凭据开放**（三种身份的处置各不相同，别合并）：

    人类 JWT                   → 403。人类走管理界面 `/api/v1/admin/catalog/*`
                                 （那里有归属、责任人、状态的人工维护面）
    API Key + 未收窄（NULL）    → 放行。「空 = 全权」是作用域的既有语义，
                                 历史 key 全这么签的，这里⛔ 不另立一条
    API Key + 收窄但缺 assets:read → 403（中间件已拦一次，这里再判一次是给
                                 端点级契约兜底 —— 中间件那张表可以被改）

⇒ 净效果：**零新增人类读面**，也没有放宽任何既有门。

⚠️ 实现共用 `admin/asset_catalog.py` 与 `admin/lineage.py`（⛔ 别复制查询逻辑）：
两处各写一份，那些「表消失只标 missing 不删行」「内省绝不覆盖人工字段」的护栏
就会静默分叉 —— 这正是本仓反复吃亏的形状。

⚠️ 计费/审计口径：**只读、不计费、不写审计**（与 `/api/v1/metrics` 的列表端点同款）。
写侧（同步、编辑）全部留在管理端点，那里有 `audit_action`。
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from ..admin.asset_catalog import get_asset, list_assets
from ..admin.lineage import lineage_graph
from ..utils.api_scopes import require_api_scope
from .deps import get_tenant

router = APIRouter(prefix="/assets", tags=["assets"])

#: 机器凭据的判定键 —— `TenantMiddleware` 解析 `X-API-Key` 成功后才写这个键
#: （`middleware/tenant.py` 里 JWT 分支与匿名分支都不写）。⛔ 别用 `username` 判：
#: 两条分支都有 username。
_API_KEY_ID = "api_key_id"


def require_machine_request(request: Request) -> None:
    """只放行 API Key。人类请求给一句**能照着做**的话，⛔ 别只说 403。

    判据取 `api_key_id` 而不是「有没有 Authorization 头」：门要判的是**凭据类型**，
    不是有没有带凭据（JWT 也带）。
    """
    if request.scope.get(_API_KEY_ID) is None:
        raise HTTPException(
            status_code=403,
            detail=("这条路径只对 API Key 开放。人类用户请用管理界面的资源目录"
                    "（/api/v1/admin/catalog/*）；机器调用方请用 X-API-Key 调用。"),
        )
    # 收窄过的 key 必须显式包含 assets:read；未收窄（NULL）= 全权，照放。
    require_api_scope(request, "assets:read")


@router.get("")
async def list_data_assets(request: Request, datasource_id: str = "",
                           q: str = "", owner: str = "", status: str = "",
                           limit: int = 200, offset: int = 0):
    """列出本空间的资产（资源目录的机器读契约 / SDK / 外部集成发现用）。

    `status` 可取 `active` / `deprecated` / `missing` —— 消失的表**仍然列出**
    （`status="missing"`），⛔ 别当成"读失败"或直接过滤掉：目录的价值一半在
    「它曾经存在、现在不见了」。
    """
    require_machine_request(request)
    tenant_id = get_tenant(request)
    return await asyncio.to_thread(
        list_assets, tenant_id,
        datasource_id=datasource_id or None,
        q=q, owner=owner, status=status, limit=limit, offset=offset,
    )


@router.get("/{asset_id}")
async def get_data_asset(asset_id: str, request: Request):
    """单条资产。不存在 = **404**（⛔ 不用 403 区分"无权限"与"不存在"——
    本路径的授权粒度是「这把 key 能不能读本空间目录」，没有逐行可见性）。"""
    require_machine_request(request)
    tenant_id = get_tenant(request)
    item = await asyncio.to_thread(get_asset, tenant_id, asset_id)
    if item is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    return item


@router.get("/{asset_id}/lineage")
async def get_asset_lineage(asset_id: str, request: Request,
                            direction: str = "up", depth: int = 3):
    """任务级血缘：`up` = 数据从哪来 · `down` = 流向哪。

    ⚠️ 粒度是**任务级**（作业自己声明的事实），不是列级。图太大时
    `truncated=true` —— 调用方必须如实说"可能不全"，⛔ 别当成完整链路。
    """
    require_machine_request(request)
    tenant_id = get_tenant(request)
    try:
        graph = await asyncio.to_thread(lineage_graph, tenant_id, asset_id,
                                        direction=direction, depth=depth)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if graph is None:
        raise HTTPException(status_code=404, detail="资产不存在")
    return graph
