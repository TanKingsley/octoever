"""路由 —— 「技能」（触发式提示词片段）的增删改查。

四个端点，**权限刻意不对称**：

| 方法 | 路径 | 权限 | 理由 |
|---|---|---|---|
| GET | `/api/v1/skills` | **无 `require_permission`** | 与 `GET /skill-packs` 同款：将来 MCP `describe_capabilities` 会用**低权限 key** 回环探它；挂了权限位，探针拿到 403 会把「有技能」**误报成「未开通」**（③ 明令禁止的谎报）。先例：`GET /semantic/dictionary` |
| POST | `/api/v1/skills` | `require_permission(request, "skill")` | = **100（admin+）**，比 ④ 技能包的 `semantic`(=60) 严一档 |
| PUT | `/api/v1/skills/{skill_id}` | 同上 | 改一条技能 |
| DELETE | `/api/v1/skills/{skill_id}` | 同上 | 删一条技能 |

🔴 **为什么是 admin+ 而 ④ 只是 analyst+。** 技能与其他所有配置都不同的一点：
它**改变每一次查询的输出**，而用户**看不见提示词** —— 只会在答案里感到「AI 今天怪怪的」。
影响面大、可观测性差，所以门槛收到 admin。
（`semantic` 那个权限位管的是术语/指标，错了会在答案里看到明显的错口径，且能查。）

🔴 **四者都不挂 `require_module(...)`**（D6/§9.1）：技能是**内容/配置面**，
与 `/api/v1/semantic` 同族 —— 关掉某个业务模块，不该连带把提示词库锁上。

⚠️ 审计分类**刻意复用** `"语义层配置"`：新增分类要同时改 4 处注册表
（`utils/audit_log.py` 的分类表 / 分组 / 配色 + `admin/routes.py` 的筛选器），
漏一处就静默降级。详情串已自带区分（`创建技能: …` / `更新技能: …`）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from .deps import get_tenant

logger = logging.getLogger(__name__)

router = APIRouter()


class SkillCreate(BaseModel):
    """新建技能。`builtin_id` 给了就从内置种子拷贝，否则用下面的字段。

    🔴 `extra="forbid"`：未知字段报 **422** 而不是被静默忽略 ——
    静默忽略会让「我明明传了 X 却没生效」永远查不出来（与 ④ 的包校验同一条纪律）。
    🔴 请求体里**没有 `skill_id`**：id 一律服务端生成（见 `skills/store.py::_new_skill_id`）。
    """
    model_config = ConfigDict(extra="forbid")

    builtin_id: str | None = None
    name: str | None = None
    instruction: str | None = None
    triggers: list[str] | None = None
    match_mode: str = "any"
    priority: int = 50
    enabled: bool = True


class SkillUpdate(BaseModel):
    """改技能。**未传的字段保持原值**（`None` = 不改）。

    🔴 没有 `builtin_id` / `version` / `created_at` —— 来源标记与创建时间是
    审计事实，不接受客户端改写（见 `skills/store.py::update_skill`）。
    """
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    instruction: str | None = None
    triggers: list[str] | None = None
    match_mode: str | None = None
    priority: int | None = None
    enabled: bool | None = None


def _skill_dict(s) -> dict:
    return {
        "skill_id": s.skill_id,
        "name": s.name,
        "instruction": s.instruction,
        "triggers": list(s.triggers),
        "match_mode": s.match_mode,
        "priority": s.priority,
        "enabled": s.enabled,
        "builtin": s.builtin,
        "builtin_id": s.builtin_id,
        "version": s.version,
        "created_at": s.created_at,
        "updated_by": s.updated_by,
        "instruction_chars": len(s.instruction),
    }


@router.get("/skills")
async def list_skills(request: Request):
    """列出本租户的全部技能（**含停用的**）+ 还没添加过的内置种子。

    🔴 **本端点必须保持无权限位**（viewer 可达）—— 见模块 docstring 的表格。
    """
    from ..skills import list_builtin, list_skills as _list

    tenant_id = get_tenant(request)
    skills = [_skill_dict(s) for s in _list(tenant_id)]
    added = {s["builtin_id"] for s in skills if s["builtin_id"]}
    available = [b for b in list_builtin() if b["skill_id"] not in added]
    return {"skills": skills, "builtin": available}


@router.post("/skills")
async def create_skill(req: SkillCreate, request: Request):
    """新建一条技能，或从内置种子拷贝一份（`builtin_id`）。"""
    from ..skills import SkillAlreadyAdded, SkillValidationError, add_builtin, create_skill
    from ..utils.audit_log import audit
    from ..utils.permissions import require_permission

    require_permission(request, "skill")
    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")

    try:
        if req.builtin_id:
            skill = add_builtin(tenant_id, req.builtin_id, by=username)
            if skill is None:
                raise HTTPException(status_code=404, detail=f"内置技能不存在: {req.builtin_id}")
            verb = "添加内置技能"
        else:
            skill = create_skill(
                tenant_id,
                name=req.name or "",
                instruction=req.instruction or "",
                triggers=req.triggers or (),
                match_mode=req.match_mode,
                priority=req.priority,
                enabled=req.enabled,
                by=username,
            )
            verb = "创建技能"
    except SkillAlreadyAdded as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    except SkillValidationError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None

    audit(username, "语义层配置",
          f"{verb}: {skill.name}（id={skill.skill_id}，触发词 {len(skill.triggers)} 个，"
          f"指令 {len(skill.instruction)} 字）",
          request.client.host if request.client else "")
    return _skill_dict(skill)


@router.put("/skills/{skill_id}")
async def update_skill(skill_id: str, req: SkillUpdate, request: Request):
    """改一条技能。未传的字段保持原值。技能不存在 → **404**。"""
    from ..skills import SkillValidationError, update_skill as _update
    from ..utils.audit_log import audit
    from ..utils.permissions import require_permission

    require_permission(request, "skill")
    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")

    try:
        skill = _update(
            tenant_id, skill_id,
            name=req.name, instruction=req.instruction, triggers=req.triggers,
            match_mode=req.match_mode, priority=req.priority, enabled=req.enabled,
            by=username,
        )
    except SkillValidationError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    if skill is None:
        raise HTTPException(status_code=404, detail=f"技能不存在: {skill_id}")

    changed = ", ".join(k for k in ("name", "instruction", "triggers", "match_mode",
                                    "priority", "enabled") if getattr(req, k) is not None)
    audit(username, "语义层配置",
          f"更新技能: {skill.name}（id={skill_id}，改动 {changed or '无'}，"
          f"启用={skill.enabled}）",
          request.client.host if request.client else "")
    return _skill_dict(skill)


@router.delete("/skills/{skill_id}")
async def delete_skill(skill_id: str, request: Request):
    """删一条技能。

    **删除不存在（或已删过）的技能返回 200**（幂等，不报 404）——
    「已经删掉了，再点一次」不该弹错误，与 ④ 卸载技能包的口径一致。
    """
    from ..skills import delete_skill as _delete
    from ..utils.audit_log import audit
    from ..utils.permissions import require_permission

    require_permission(request, "skill")
    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")

    removed = _delete(tenant_id, skill_id)
    audit(username, "语义层配置", f"删除技能: id={skill_id}（{'已删除' if removed else '本不存在'}）",
          request.client.host if request.client else "")
    return {"status": "ok", "skill_id": skill_id, "removed": removed}
