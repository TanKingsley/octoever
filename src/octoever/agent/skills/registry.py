"""技能层的**合并注册表** —— 「方案」与「流程」在这里第一次是**一张表**。

## 🔴 为什么是 `ScenarioSpec | FlowSpec` 而不是一个新 dataclass

两种模式的字段**顺序不同**（`instruction` 与 `steps` 的位置不一样），
合成一个 dataclass 必然要动某一方的字段位置 —— 而本仓对这件事的纪律逐字写在
两处 docstring 里：「位置传参并非不可能，插在中间会让某个调用方静默错位」
（`registry.ToolSpec` / `scenarios.ScenarioSpec`，而 `Predicate` 就是全仓**唯一**
按位置构造的类型）。

⇒ **合并的是「表」，不是「类」**：对外只有 `all_skills()`、一个 `get_skill(id)`、
一个 `drive_mode_of()`；两个具体 dataclass 各自留在自己的模块里，
各自的 `catalog()` / `_resolve` / `mount_block` **一行不改**
（它们守着两条**刻意不同**的注入路径）。

## ⚠️ 本模块**只**回答"这个 id 是哪条技能"

⛔ **不给"统一的挂载/渲染"** —— 注入路径刻意保持两条：
`prompt` 装配期一次性拼进 `messages[0]`，`staged` 逐轮追加且带 `injected` 去重。
合并它们会让"平台持有进度"这个保证消失
（`docs/archive/agent-skill-unification-design.md` §7 那张表）。
"""

from __future__ import annotations

from .prompt import SCENARIOS, ScenarioSpec
from .staged import FLOWS, FlowSpec

#: 三种技能形态的**联合类型**：两个内置（按 `drive_mode` 分）+ 上传的
#: （`uploaded.UploadedSkill`，恒 `drive_mode="prompt"`，但**挂载路径与内置的
#: prompt 不同** —— 它只挂名片）。⚠️ 它不是运行期的类（`X | Y` 不是 `isinstance`
#: 的合法第二参）⇒ 判类型一律走 `drive_mode_of()`，⛔ 别写 `isinstance(s, SkillSpec)`。
SkillSpec = ScenarioSpec | FlowSpec


def _uploaded_roster() -> dict:
    """把**磁盘上**那批（`source=uploaded`）读进来。

    ⚠️ 惰性 import：`uploaded.py` 在装/卸时会反过来 import 本模块
    （`install()` 要挡"与内置撞 id"）⇒ 模块级 import 会成环。
    本函数每次**现读**（`uploaded.scan()` 自带指纹缓存 ⇒ 不是每次真扫盘）。

    🔴 **"与内置撞名"的裁决在这里之外**（`uploaded._scan_uncached` 就把它挡掉了：
    内置赢、那条记进 `problems`）。所以这里拿到的名册**天然与内置不相交** ——
    `{**SCENARIOS, **FLOWS, **ups}` 里那个"后来者赢"的洞因此不存在。
    ⛔ 别把裁决挪到这里：管理面那份列表读的是同一个 `scan()`，
    两处各判一次的话，"列表里看得见、名册里没有"就会出现且无红灯。
    """
    from .uploaded import scan
    return scan().skills


def _assert_disjoint() -> None:
    """**import 时跑**：两张表的 id 必须**互不相交**。

    🔴 少了这一道，下面那句 `{**SCENARIOS, **FLOWS}` 会让**后写的那张表静默赢** ——
    给一条流程起一个已经存在的方案 id，结果是**那条方案从平台上消失**
    （挂载路径按 id 查 `SCENARIOS` 还在、但目录里它已经被流程顶掉），
    而发版、起服务、收用例**全都不报错**。

    与 `prompt._validate_registry` / `staged._validate_registry` 同一条纪律：
    这类错**全是静态的**，必须在 import 时当场炸，⛔ 不留给运行期一行 warning。
    """
    clash = sorted(set(SCENARIOS) & set(FLOWS))
    if clash:
        raise ValueError(
            f"技能 id 撞车：{clash} 同时出现在「方案」与「流程」两张表里 —— "
            "合并后的注册表会让**后一张表静默赢**（另一条从此不再生效）。"
            "改掉其中一个 id，⛔ 别指望靠顺序决定谁赢。")


_assert_disjoint()


def all_skills() -> dict[str, SkillSpec]:
    """合并名册。⚠️ 顺序有意义：方案的在前、流程的在后 —— 目录列表按它渲染，
    界面上"常驻那批"排在"逐步那批"前面，与左栏分组的阅读顺序一致。

    🔴 **每次调用现并，⛔ 不是 import 时冻结的那份快照**。冻结的写法
    （`SKILLS = {**SCENARIOS, **FLOWS}` 放在模块顶层）在本仓是一条**已知的坑**：
    它会让**运行期新增的技能**对合并名册**永远不可见** —— 而本层的下一步
    （S5′ 上传技能）恰恰要往表里加东西，症状会是"装上了、目录里没有、
    且没有任何红灯"（两次读之间不一致，正是 `routes_agent.py` 那条
    "一个数据两个键"警告的同一族失效）。

    ⚠️ 每次现并顺带重跑 `_assert_disjoint()`：撞车这件事只守住 import 那一刻
    是不够的（上面的理由逐字相同）。

    🆕 **S5′b：上传的那批也在这里**（`source=uploaded`）—— 排在最后，于是目录里
    的阅读顺序是「常驻那批 → 逐步那批 → 上传那批」，与左栏分组一致。
    ⚠️ 上传那批 `drive_mode` 恒为 `prompt`（`uploaded._parse_skill_md` 挡着 `staged`），
    但**它不等于内置的 prompt 模式**：内置的正文整段注入，上传的**只挂名片**
    （见 `card.py`）。⛔ 别按 `drive_mode` 合并这两者的挂载路径。
    """
    _assert_disjoint()
    return {**SCENARIOS, **FLOWS, **_uploaded_roster()}


def get_skill(sid: str) -> SkillSpec | None:
    """按 id 取任意一条技能（两种模式通吃）。**找不到回 `None`，⛔ 不抛**。

    ⚠️ 回 `None` 而不是抛异常是为了给调用方**选**失效形态的机会：
    读面（挂载 / 目录）把它当成"平台上没有这条"，写面把它当成 400
    （同 `prompt` 那对"读侧静默丢掉、写侧 400"的分工）。

    🔴 **查的是那两张真表**（同 `all_skills()` 的理由），⛔ 不是冻结快照 ——
    冻结的那份会让"存进去但名册里没有"变成**静默**的。
    ⚠️ 唯一的抛异常是 **id 同时出现在两张表里**：那不是"找不到"，是"找到了两条"，
    此时按哪一条都是错的，当场炸比静默选一条好（同 `_assert_disjoint`）。
    """
    if not isinstance(sid, str):
        return None
    spec = SCENARIOS.get(sid)
    if spec is not None and sid in FLOWS:
        raise ValueError(
            f"技能 id 撞车：'{sid}' 同时出现在「方案」与「流程」两张表里 —— "
            "按哪一张都是错的。改掉其中一个 id。")
    if spec is not None:
        return spec
    if sid in FLOWS:
        return FLOWS[sid]
    # 🆕 S5′b：落到磁盘那批。⚠️ **顺序是有意的**：内置先查 ⇒ 万一撞名，
    # 内置那份赢（`uploaded` 那边已经不会给出撞名的条目，这里是第二层保险，
    # 见 `_uploaded_roster` 的 docstring）。
    return _uploaded_roster().get(sid)
