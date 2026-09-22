"""路由 —— 技能包（④）装卸。

三个端点，**权限刻意不对称**：

| 方法 | 路径 | 权限 | 理由 |
|---|---|---|---|
| GET | `/api/v1/skill-packs` | **无 `require_permission`** | MCP `describe_capabilities` 用低权限 key 回环探这个端点；挂了权限位，探针拿到 403 会把「已装技能包」误报成「未开通」（③ 明令禁止的谎报）。先例：`GET /semantic/dictionary` |
| POST | `.../{pack_id}/install` | `require_permission(request, "semantic")` | = 60（analyst+），**不新增权限位**；与 `POST /semantic/presets/{name}` 同级 |
| DELETE | `.../{pack_id}` | 同上 | 写操作，且会真删行 |

🔴 **三者都不挂 `require_module(...)`**（D6/§9.1）：技能包是**内容**，不是「新进入系统的工作」，
与 ①-R10 对 `/semantic` 的判断一致 —— 关掉某个业务模块，不该连带把术语库锁上。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from .deps import get_tenant

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/skill-packs")
async def list_skill_packs(request: Request):
    """列出内置技能包 + 本租户装载状态。

    🔴 **本端点必须保持无权限位**（viewer 可达）—— 见模块 docstring 的表格。
    `counts` 是包**声明**的条目数；`installed_counts` 才是本租户实有行数（两者可能不等）。
    """
    from ..utils.tenant_packs import get_packs
    from ..skill_packs import list_packs
    from ..semantic.store import get_semantic_store

    tenant_id = get_tenant(request)
    packs = list_packs(tenant_id)
    # 实有行数只在**已装**的包上查，避免为未装的包白白加载语义层内存缓存。
    store = get_semantic_store(tenant_id)
    for p in packs:
        if p["installed"]:
            try:
                p["installed_counts"] = store.count_by_pack(p["pack_id"])
            except Exception as e:              # 探测失败不阻断列表
                logger.warning(f"⚠️ 统计技能包实有行数失败: pack={p['pack_id']}, err={e}")
                p["installed_counts"] = None
        else:
            p["installed_counts"] = None
    return {"packs": packs, "installed": get_packs(tenant_id)}


@router.post("/skill-packs/{pack_id}/install")
async def install_skill_pack(pack_id: str, request: Request):
    """安装或升级一个技能包（幂等；重复安装返回 `changed: 0`）。"""
    from ..utils.permissions import require_permission
    from ..skill_packs import install
    from ..utils.audit_log import audit

    require_permission(request, "semantic")
    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")

    result = install(tenant_id, pack_id, by=username)
    if result is None:
        raise HTTPException(status_code=404, detail=f"技能包不存在: {pack_id}")

    verb = "升级" if result["version_before"] else "安装"
    audit(username, "语义层配置",
          f"{verb}技能包: {pack_id} v{result['version']}"
          f"（新增 术语={result['added']['terms']} 指标={result['added']['metrics']}"
          f" 关联={result['added']['relations']}，"
          f"跳过同名 术语={result['skipped']['terms']} 指标={result['skipped']['metrics']}"
          f" 关联={result['skipped']['relations']}）",
          request.client.host if request.client else "")
    return result


@router.delete("/skill-packs/{pack_id}")
async def uninstall_skill_pack(pack_id: str, request: Request):
    """卸载一个技能包：删掉它带来的内容行 + 装载记录。

    **卸载未装过的包返回 200 且 removed 全 0**（幂等，不报 404）——
    「已经卸干净了，再点一次」不该弹错误。
    手工创建的行（`pack_id IS NULL`）永不被触碰。
    """
    from ..utils.permissions import require_permission
    from ..skill_packs import uninstall
    from ..utils.audit_log import audit

    require_permission(request, "semantic")
    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")

    result = uninstall(tenant_id, pack_id)
    audit(username, "语义层配置",
          f"卸载技能包: {pack_id}（删除 术语={result['removed']['terms']} "
          f"指标={result['removed']['metrics']} 关联={result['removed']['relations']}）",
          request.client.host if request.client else "")
    return result
