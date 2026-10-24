"""技能包（④）—— 内置内容包 + 租户装卸。

设计见 docs/archive/skill-pack-design.md。三句话版本：

1. **不是新机制。** 它是本仓已经存在三遍的「内置内容 + 租户覆盖」模式的第四个用户
   （`prompt/store.py` / `interpreter/template_store.py` / `crawl/template_store.py`）。
   唯一坏掉的一条是 `semantic/presets.py`：有内置集合、能导入，但三张表**没有来源列**
   ⇒ 装完答不出「哪些行是哪个包带来的」⇒ **卸载做不到**。本包补上它。
2. **包 = 纯数据**，只有 JSON 形状的 dict（术语/指标/关联三类条目）。**永不**执行代码、
   不做模板求值、不读 URL、不装依赖（设计稿 D1，功能边界不是待办）。
3. 卸载的**唯一**安全判据是 `semantic_*.pack_id = ?`。手工建的行 `pack_id IS NULL`，
   永远不被触碰（D5/R3）。

📌 **界面名是「语义包」不是「技能包」**（2026-09-22 改，只改显示字符串；列名 `skill_packs`、
路径 `/api/v1/skill-packs`、本包名一律没动）。改名理由是「技能包」本身就是个错名字 ——
本包装的是**内容**（术语/指标/关联，存在语义层三张表里），**不是技能**。
🔴 **这次改名独立成立，与下面那件事无关，别一起回滚。**

🔴 **曾经有一个叫 `octoever.skills` 的邻居包（界面名「技能」，装的是提示词片段），
已于 2026-09-22 整包撤下**（理由：与语义层职责重叠，且两个相邻概念抬高了管理员的
理解成本）。`tenants.skills` 列**刻意保留未删**（惰性孤儿列，避免在生产库跑破坏性
DDL 迁移），将来若要复活，代码在 git 历史 `65738c2`/`v0.108.0`。
⇒ 看到 `tenant_store.py` 里那个没人读的列、或 `SHOW COLUMNS` 里的 `skills`，
**那是撤下功能的遗迹，不是待办、也不是本包的一部分**。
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
