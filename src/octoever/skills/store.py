"""技能的增删改查（领域层）—— 校验、id 生成、内置播种。

本模块**不碰 SQL、不碰 session**：持久化一律走
`utils/tenant_skills.save_skill_record` / `remove_skill_record`
（那里负责补租户行、按键合并、失效缓存）。这样「记录怎么存」与
「一条技能长什么样」是两件可以分别改的事。

🔴 **与 ④ 技能包最大的不同：技能记录是自足的。**
`skill_packs/installer.py` 要把包内容逐条插进语义层的三张表；
这里一条技能就是**一行 JSON**（名字 + 正文 + 触发词全在记录里），
内置目录只在「添加」时被**拷贝**一次，此后与目录再无关联 ——
所以没有「升级」「卸载残留」「孤儿行」这些问题，整层简单得多。
"""

from __future__ import annotations

import logging
import time
import uuid

from ..utils.tenant_skills import (
    get_skills,
    remove_skill_record,
    save_skill_record,
)
from .catalog import get_builtin
from .manifest import Skill, SkillValidationError, skill_from_record, validate_skill

logger = logging.getLogger(__name__)

#: 技能 id 前缀。带前缀是为了让人一眼看出这是技能 id 而不是别的实体的 id
#: （它会出现在 API 路径与审计文本里）。
_ID_PREFIX = "sk_"


class SkillAlreadyAdded(ValueError):
    """该内置种子已经添加过了。路由层映射成 **409**。"""


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _new_skill_id(existing: dict) -> str:
    """生成一个在本租户内唯一的技能 id。

    🔴 **id 一律服务端生成，不接受客户端指定**：它既是 `tenants.skills` 的键，
    又进 API 路径（`/api/v1/skills/{skill_id}`）与审计文本。让客户端决定这个值，
    等于让它影响「覆盖哪条已有记录」（拿别人的 id 提交就能改掉别人的技能）。
    碰撞概率本就极低（8 hex），这里仍然循环到唯一为止 —— 代价是一次 dict 查找。
    """
    while True:
        sid = _ID_PREFIX + uuid.uuid4().hex[:8]
        if sid not in existing:
            return sid


def list_skills(tenant_id: str) -> list[Skill]:
    """本租户的全部技能（**含 `enabled=false` 的**），按 `(-priority, skill_id)` 排序。

    🔴 含停用的：设置界面必须能看见并重新启用它们。
    只给「生效中」的列表是 `matcher.select_skills` 的事。
    形状坏掉的记录（`skill_from_record` 返回 None）**静默跳过** ——
    一条脏记录不该让整个列表 500。
    """
    recs = get_skills(tenant_id)
    out = [sk for sk in (skill_from_record(k, v) for k, v in recs.items()) if sk is not None]
    return sorted(out, key=lambda s: (-s.priority, s.skill_id))


def get_skill(tenant_id: str, skill_id: str) -> Skill | None:
    return skill_from_record(skill_id, get_skills(tenant_id).get(skill_id) or {})


def create_skill(tenant_id: str, *, name: str, instruction: str, triggers,
                 match_mode: str = "any", priority: int = 50, enabled: bool = True,
                 builtin_id: str = "", version: str = "", by: str = "") -> Skill:
    """新建一条技能（服务端生成 id）。形状不合法抛 `SkillValidationError`。"""
    existing = get_skills(tenant_id)
    sid = _new_skill_id(existing)
    skill = validate_skill(Skill(
        skill_id=sid,
        name=name,
        instruction=instruction,
        triggers=triggers,
        match_mode=match_mode,
        priority=priority,
        enabled=enabled,
        builtin_id=builtin_id,
        version=version,
        created_at=_now(),
        updated_by=by,
    ))
    save_skill_record(tenant_id, sid, skill.to_record())
    return skill


def add_builtin(tenant_id: str, builtin_id: str, by: str = "") -> Skill | None:
    """把一个内置**种子**拷贝成本租户的一条技能。未知 id 返回 None。

    同一颗种子**只能添加一次**（重复添加抛 `SkillAlreadyAdded`）——
    否则列表里会出现两条同名同触发词、内容也相同的技能，
    用户分不清该改哪一条，而匹配侧会两条都注入（同样的规矩说两遍）。
    """
    meta = get_builtin(builtin_id)
    if meta is None:
        return None
    for s in list_skills(tenant_id):
        if s.builtin_id == builtin_id:
            raise SkillAlreadyAdded(f"内置技能已添加: {builtin_id}")
    return create_skill(
        tenant_id,
        name=meta["name"],
        instruction=meta["instruction"],
        triggers=meta["triggers"],
        match_mode=meta["match_mode"],
        priority=meta["priority"],
        enabled=True,
        builtin_id=builtin_id,
        version=meta.get("version") or "",
        by=by,
    )


def update_skill(tenant_id: str, skill_id: str, *, name=None, instruction=None,
                 triggers=None, match_mode=None, priority=None, enabled=None,
                 by: str = "") -> Skill | None:
    """改一条技能。未传的字段（`None`）保持原值。技能不存在返回 None。

    🔴 **`builtin_id` / `version` / `created_at` 不可改**，也不在参数表里：
    - `builtin_id` 是「这颗种子来自哪」的来源标记，改了它就能绕过
      `add_builtin` 的重复检查，或者把自建技能伪装成内置的；
    - `created_at` 是「什么时候建的」这个审计事实（同 ④ 的 `installed_at` 纪律）。
    """
    current = get_skill(tenant_id, skill_id)
    if current is None:
        return None
    merged = validate_skill(Skill(
        skill_id=skill_id,
        name=current.name if name is None else name,
        instruction=current.instruction if instruction is None else instruction,
        triggers=current.triggers if triggers is None else triggers,
        match_mode=current.match_mode if match_mode is None else match_mode,
        priority=current.priority if priority is None else priority,
        enabled=current.enabled if enabled is None else enabled,
        builtin_id=current.builtin_id,
        version=current.version,
        created_at=current.created_at or _now(),
        updated_by=by or current.updated_by,
    ))
    save_skill_record(tenant_id, skill_id, merged.to_record())
    return merged


def delete_skill(tenant_id: str, skill_id: str) -> bool:
    """删一条技能。记录本来不存在返回 False（幂等，不报错）。

    走 `remove_skill_record`（只做 `pop` 的专用路径）——
    `TenantStore.update()` 是按键合并语义，**删不掉键**，见那边的注释。
    """
    return remove_skill_record(tenant_id, skill_id)


__all__ = [
    "SkillAlreadyAdded",
    "SkillValidationError",
    "add_builtin",
    "create_skill",
    "delete_skill",
    "get_skill",
    "list_skills",
    "update_skill",
]
