"""技能包（④）—— 内置内容包 + 租户装卸。

设计见 docs/skill-pack-design.md。三句话版本：

1. **不是新机制。** 它是本仓已经存在三遍的「内置内容 + 租户覆盖」模式的第四个用户
   （`prompt/store.py` / `interpreter/template_store.py` / `crawl/template_store.py`）。
   唯一坏掉的一条是 `semantic/presets.py`：有内置集合、能导入，但三张表**没有来源列**
   ⇒ 装完答不出「哪些行是哪个包带来的」⇒ **卸载做不到**。本包补上它。
2. **包 = 纯数据**，只有 JSON 形状的 dict（术语/指标/关联三类条目）。**永不**执行代码、
   不做模板求值、不读 URL、不装依赖（设计稿 D1，功能边界不是待办）。
3. 卸载的**唯一**安全判据是 `semantic_*.pack_id = ?`。手工建的行 `pack_id IS NULL`，
   永远不被触碰（D5/R3）。

🔴 **不要与 `octoever.skills` 混淆**（前缀只差一个词，两者毫无关系）：
本包装的是**内容**（术语/指标/关联，存在语义层三张表里，界面名已改为「**语义包**」）；
`octoever.skills` 装的是**指令**（一段拼进 SQL 生成提示词的文字，存在 `tenants.skills`，
界面名「技能」）。一张完整的对照表在 `octoever/skills/__init__.py` 的 docstring 里。
"""

from .catalog import (
    PACK_META,
    build_pack,
    get_pack,
    list_packs,
    pack_id_for,
    preset_name_for,
)
from .installer import install, uninstall
from .manifest import CONTENT_SECTIONS, SkillPack, validate_pack

__all__ = [
    "CONTENT_SECTIONS",
    "PACK_META",
    "SkillPack",
    "build_pack",
    "get_pack",
    "install",
    "list_packs",
    "pack_id_for",
    "preset_name_for",
    "uninstall",
    "validate_pack",
]
