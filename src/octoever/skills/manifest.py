"""「技能」的字段形状与校验 —— 触发式提示词片段。

**什么是技能。** 一条技能 = 一组**触发词** + 一段**指令正文**。
用户提问命中触发词 ⇒ 这段指令被拼进 SQL 生成的提示词，AI 因此改变做法
（输出格式、业务口径、列名风格……）。**不是** tool-calling / agent 模式。

🔴 **与 `skill_packs/manifest.py` 的分工（两个包前缀相同，极易混淆）：**

| | `skill_packs.manifest` | **本模块** |
|---|---|---|
| 校验对象 | **内容包**：`contents` 三段（术语/指标/关联） | **提示词片段**：一条记录 |
| 形状 | 开放式 dict（键名黑名单 `FORBIDDEN_KEYS`） | **固定字段集**（白名单） |
| 装的是什么 | 数据（语义层行） | 指令（拼进提示词） |

🔴 本模块**不需要** `FORBIDDEN_KEYS` 那种键名黑名单 —— 技能记录的字段集是固定的，
「未知键一律报错」的白名单已经把它包含进去了（凭据类键名自然落在白名单之外）。
这不是漏做，是同一个 D1 边界（技能/包都是纯数据、永不含代码）的更强形式。

🔴 **技能是纯文本**：不求值、不 import、不读 URL、没有 hook 函数。
`instruction` 会被**原样**拼进提示词 —— 它是数据，不是代码。
（正文里的 `{` 无需转义：`str.format` 只解析模板串本身，不会递归解析替换进去的值；
但也因此 `{question}` 这类变量**不会**被替换，见 `skills/matcher.py` 的渲染函数。）
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 指令正文长度上限。超了直接拒 —— 技能会被拼进**每一次**命中的查询，
#: 它是常驻成本，不是一次性成本。（渲染侧另有 MAX_SKILLS / MAX_SKILL_CHARS 的总预算。）
MAX_INSTRUCTION_CHARS = 4000

#: 🔴 触发词最短 2 个字符。单字触发词（「周」「月」「查」）在中文里**没有判别力** ——
#: 「上周的订单」会命中「周」。技能误激活的代价被乘上了「每一次无关查询」，
#: 且用户看不见（技能只活在提示词里），所以这里宁可严一点。
MIN_TRIGGER_CHARS = 2
MAX_TRIGGER_CHARS = 64
MAX_TRIGGERS = 30

#: 匹配方式。`any` = 任一触发词命中即生效；`all` = 全部命中才生效。
#: 🔴 `all` 是给**宽泛触发词**准备的逃生门：若一条技能只能用「部门」「口径」这类词，
#: 就要求它同时声明第二个词并改用 `all`，用「必须同时出现」换回判别力。
MATCH_MODES = ("any", "all")

#: 用户可写字段（API 请求体与内置目录共用这一套）。
WRITABLE_FIELDS = ("name", "instruction", "triggers", "match_mode", "priority", "enabled")

#: 服务端附加字段（用户改不了）。
RECORD_META_FIELDS = ("skill_id", "builtin_id", "version", "created_at", "updated_by")

#: 落库记录的**全部**合法键 = 上面两组之和。超出即报错（不静默忽略）。
RECORD_FIELDS = frozenset(WRITABLE_FIELDS) | frozenset(RECORD_META_FIELDS)

#: 默认优先级。多技能同时命中时按 `(-priority, skill_id)` 排序（确定性）。
DEFAULT_PRIORITY = 50

_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class SkillValidationError(ValueError):
    """技能形状不合法。**写入前**抛出，不做部分接受 —— 半个技能存进去比不存更难查。"""


@dataclass(frozen=True)
class Skill:
    """一条技能。**不可变**：写入路径上每一步都产出新的 `Skill`，不就地改。"""

    skill_id: str
    name: str
    instruction: str
    #: 归一后的触发词（已 strip + lower + 去重、且保序）。
    triggers: tuple[str, ...]
    match_mode: str = "any"
    priority: int = DEFAULT_PRIORITY
    enabled: bool = True
    #: 🔴 来源种子 id（空串 = 租户自建）。**`builtin` 不单独存** ——
    #: 「是不是内置来的」由 `bool(builtin_id)` 派生，避免两者不一致。
    builtin_id: str = ""
    version: str = ""
    created_at: str = ""
    updated_by: str = ""

    @property
    def builtin(self) -> bool:
        return bool(self.builtin_id)

    def to_record(self) -> dict:
        """落库形状。🔴 `skill_id` 不入记录（它就是 `tenants.skills` 的键）。"""
        return {
            "name": self.name,
            "instruction": self.instruction,
            "triggers": list(self.triggers),
            "match_mode": self.match_mode,
            "priority": self.priority,
            "enabled": self.enabled,
            "builtin_id": self.builtin_id,
            "version": self.version,
            "created_at": self.created_at,
            "updated_by": self.updated_by,
        }


def normalize_triggers(raw) -> tuple[str, ...]:
    """触发词归一：strip → lower → 去重（保序）。

    非列表 / 元素非字符串一律当空处理 —— 读库里可能存在的脏 JSON 时不该炸。
    """
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return ()
    out: list[str] = []
    seen: set[str] = set()
    for t in raw:
        s = str(t or "").strip().lower()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return tuple(out)


def validate_skill(skill: Skill) -> Skill:
    """校验并**归一**，返回新 `Skill`。任何一条不满足即抛 `SkillValidationError`。

    🔴 **校验与归一在同一处**：分成两个函数迟早会分叉（校验过的是 A 形状、
    存进去的是 B 形状）。调用方拿到这个返回值直接落库即可。

    校验面只有**形状**，不校验语义（比如「这段指令写得对不对」没法自动判）。
    """
    if not skill.skill_id or not isinstance(skill.skill_id, str):
        raise SkillValidationError("技能 id 不能为空")
    # id 会进 API 路径与审计文本，限定 ASCII 可见字符（与 skill_packs 同款理由）。
    if not _SLUG_RE.match(skill.skill_id):
        raise SkillValidationError(
            f"技能 id 只允许字母/数字/连字符/下划线: {skill.skill_id!r}"
        )

    name = str(skill.name or "").strip()
    if not name:
        raise SkillValidationError("技能名称不能为空")

    instruction = str(skill.instruction or "").strip()
    if not instruction:
        raise SkillValidationError(f"技能 {skill.skill_id}: 指令正文不能为空")
    if len(instruction) > MAX_INSTRUCTION_CHARS:
        raise SkillValidationError(
            f"技能 {skill.skill_id}: 指令正文 {len(instruction)} 字，"
            f"超过上限 {MAX_INSTRUCTION_CHARS}"
        )

    triggers = normalize_triggers(skill.triggers)
    if not triggers:
        raise SkillValidationError(f"技能 {skill.skill_id}: 至少要有一个触发词")
    if len(triggers) > MAX_TRIGGERS:
        raise SkillValidationError(
            f"技能 {skill.skill_id}: 触发词 {len(triggers)} 个，超过上限 {MAX_TRIGGERS}"
        )
    for t in triggers:
        if len(t) < MIN_TRIGGER_CHARS:
            raise SkillValidationError(
                f"技能 {skill.skill_id}: 触发词 {t!r} 太短（至少 {MIN_TRIGGER_CHARS} 个字符）。"
                f"单字触发词在中文里没有判别力 ——「周」会在每一个含「周」的问题上误激活。"
            )
        if len(t) > MAX_TRIGGER_CHARS:
            raise SkillValidationError(
                f"技能 {skill.skill_id}: 触发词 {t[:20]!r}… 超过 {MAX_TRIGGER_CHARS} 字"
            )

    mode = str(skill.match_mode or "any").strip().lower()
    if mode not in MATCH_MODES:
        raise SkillValidationError(
            f"技能 {skill.skill_id}: match_mode 只能是 {list(MATCH_MODES)}，得到 {mode!r}"
        )

    try:
        priority = int(skill.priority)
    except (TypeError, ValueError):
        raise SkillValidationError(
            f"技能 {skill.skill_id}: priority 必须是整数，得到 {skill.priority!r}"
        ) from None

    return Skill(
        skill_id=skill.skill_id,
        name=name,
        instruction=instruction,
        triggers=triggers,
        match_mode=mode,
        priority=priority,
        enabled=bool(skill.enabled),
        builtin_id=str(skill.builtin_id or "").strip(),
        version=str(skill.version or "").strip(),
        created_at=skill.created_at,
        updated_by=skill.updated_by,
    )


def skill_from_record(skill_id: str, rec: dict) -> Skill | None:
    """把库里读到的一条记录还原成 `Skill`；形状不对时返回 **None**（不抛）。

    🔴 读路径**必须宽容**：库里可能有历史形状 / 手工改坏的记录。
    一条坏记录只该让**它自己**失效，不该让整个租户的技能列表 500
    （与 `packs_of` 的「读不懂当空」同一纪律）。
    """
    if not isinstance(rec, dict):
        return None
    try:
        return validate_skill(Skill(
            skill_id=skill_id,
            name=rec.get("name") or "",
            instruction=rec.get("instruction") or "",
            triggers=rec.get("triggers") or (),
            match_mode=rec.get("match_mode") or "any",
            priority=rec.get("priority", DEFAULT_PRIORITY),
            enabled=rec.get("enabled", True),
            builtin_id=rec.get("builtin_id") or "",
            version=rec.get("version") or "",
            created_at=str(rec.get("created_at") or ""),
            updated_by=str(rec.get("updated_by") or ""),
        ))
    except SkillValidationError:
        return None
