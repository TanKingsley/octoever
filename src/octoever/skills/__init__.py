"""技能 —— 触发式提示词片段。

一条技能 = 一组**触发词** + 一段**指令正文**。用户提问命中触发词 ⇒ 这段指令被拼进
SQL 生成的提示词，AI 因此改变做法（输出格式 / 业务口径 / 列名风格）。
**不是** tool-calling / agent 模式（`sql_gen_mode` 仍是 `direct`）。

🔴 **本包与 `octoever.skill_packs` 前缀只差一个词，极易混淆 —— 两者毫无关系：**

| | `skill_packs/`（④） | **`skills/`（本包）** |
|---|---|---|
| 装的是什么 | **内容**：术语 / 指标 / 表关联 | **指令**：一段拼进提示词的文字 |
| 存在哪 | 语义层三张表 + `tenants.skill_packs` | `tenants.skills`（一行 JSON） |
| 来源 | 7 个内置**行业包**（`semantic/presets.py`） | 租户手写，或从内置种子拷贝 |
| 卸载 | 按 `pack_id` 删内容行（有残留风险） | 删一个 JSON 键（无残留） |
| 界面名字 | 「**语义包**」（本批改名，原名「技能包」） | 「**技能**」 |

⚠️ **界面上的「技能包」已改叫「语义包」**：④ 的内容本来就是行业语义内容，
而「技能」这个词留给本包 —— 用户说的 skill 是「给 AI 一个新行为」，不是「灌一批术语」。

三句话版本：

1. **可自建**：租户能自己写一条技能并立刻生效。内置目录
   （`catalog.BUILTIN_SKILLS`）只是**教学用的种子**，添加即拷贝、此后无关联。
2. **纯文本**：指令正文不求值、不 import、不读 URL、没有 hook（与 ④ 同一条 D1 边界）。
3. 🔴 **精度优先于召回**：只做规范化精确匹配，绝不复用语义层的模糊降级。
   术语漏匹配可恢复；技能误激活会静默污染**每一次**无关查询 —— 代价不对称。
   见 `matcher.py` 的模块 docstring。
"""

from .catalog import BUILTIN_SKILLS, get_builtin, list_builtin
from .manifest import (
    MAX_INSTRUCTION_CHARS,
    MATCH_MODES,
    Skill,
    SkillValidationError,
    normalize_triggers,
    skill_from_record,
    validate_skill,
)
from .matcher import (
    MAX_SKILLS,
    MAX_SKILL_CHARS,
    MatchResult,
    match_skills,
    render_block,
    select_skills,
)
from .store import (
    SkillAlreadyAdded,
    add_builtin,
    create_skill,
    delete_skill,
    get_skill,
    list_skills,
    update_skill,
)

__all__ = [
    "BUILTIN_SKILLS",
    "MATCH_MODES",
    "MAX_INSTRUCTION_CHARS",
    "MAX_SKILLS",
    "MAX_SKILL_CHARS",
    "MatchResult",
    "Skill",
    "SkillAlreadyAdded",
    "SkillValidationError",
    "add_builtin",
    "create_skill",
    "delete_skill",
    "get_builtin",
    "get_skill",
    "list_builtin",
    "list_skills",
    "match_skills",
    "normalize_triggers",
    "render_block",
    "select_skills",
    "skill_from_record",
    "update_skill",
    "validate_skill",
]
