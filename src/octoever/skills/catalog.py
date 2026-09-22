"""技能目录 —— 内置**种子**，写在代码里（零文件、零迁移）。

🔴 **目录是教学材料，不是内容资产。** 与 ④ 技能包不同：技能包的内容就是价值
（几百条行业术语），而技能的真正价值在**租户自己写的那一条** ——
本目录只提供 3 条「一看就知道怎么改成自己的」范例，覆盖三种典型形态：

1. `report-by-dept` —— **业务口径**（按什么维度组织、怎么排序）
2. `yoy-mom` —— **计算约定**（环比/同比怎么算、缺对比期怎么办）
3. `cn-table-output` —— **输出格式**（列名用中文别名而不是原始表达式）

「从内置添加」= 把某个种子**拷贝**成一条本租户的技能记录（此后两者再无关联，
租户怎么改都不影响目录，目录升级也不会覆盖租户改过的文本）。

🔴 **id 用 ASCII slug**（同 `skill_packs/catalog.py` 的理由）：它进 API 路径与审计文本。
"""

from __future__ import annotations

from .manifest import Skill, validate_skill

#: `skill_id` → 种子定义。形态照 `skill_packs/catalog.py::PACK_META`。
BUILTIN_SKILLS: dict[str, dict] = {
    "report-by-dept": {
        "name": "按部门汇总",
        "description": "按部门维度组织结果并按汇总值降序",
        "triggers": ["部门汇总", "分部门", "按部门", "各部门"],
        "match_mode": "any",
        "priority": 100,
        "instruction": (
            "结果按**部门**维度组织：每个部门一行，按汇总值从高到低排序。\n"
            "若问题同时给了时间范围，则按「部门 × 时间」两维交叉呈现"
            "（行 = 部门，列 = 各时间点），不要只给一个总数。"
        ),
    },
    "yoy-mom": {
        "name": "环比与同比",
        "description": "环比/同比的计算约定与缺数据处理",
        "triggers": ["环比", "同比", "环比同比"],
        "match_mode": "any",
        "priority": 90,
        "instruction": (
            "**环比** = 与上一个相邻周期比较；**同比** = 与去年同期比较。\n"
            "两者都要同时给出绝对值与百分比变化，百分比保留两位小数并带正负号。\n"
            "若缺少上一周期或去年同期数据，请明确写出「无对比期数据」，"
            "不要省略该列，也不要拿 0 当对比值。"
        ),
    },
    "cn-table-output": {
        "name": "中文列名",
        "description": "用中文别名取代原始 SQL 表达式作为列名",
        "triggers": ["表格展示", "中文表头", "列表展示", "表格形式"],
        "match_mode": "any",
        "priority": 50,
        "instruction": (
            "结果以中文列名呈现：SQL 里请用 `AS` 给每一列起一个简洁的中文别名，"
            "例如 `SUM(amount) AS 订单金额`、`COUNT(DISTINCT user_id) AS 下单用户数`。\n"
            "不要把 `SUM(amount)` 这类原始表达式留作列名。"
        ),
    },
}


def _check_catalog() -> None:
    """🔴 目录自检，**import 期就炸**（照 `skill_packs/catalog.py::_check_catalog`）。

    种子写错不会在运行时报错 —— 表现是「列表里看得见、装进去用不了」，
    而要等到某天有人问了一个刚好命中的问题才会暴露。所以在 import 时就把它拦下。
    """
    for skill_id, meta in BUILTIN_SKILLS.items():
        unknown = set(meta) - {"name", "description", "triggers", "match_mode",
                              "priority", "instruction"}
        if unknown:
            raise RuntimeError(
                f"内置技能 {skill_id}: 含未知键 {sorted(unknown)} —— "
                f"未知键一律报错，不静默忽略（否则「写了但没生效」永远查不出来）"
            )
        # 直接走生产校验路径，保证目录与 API 写入面**同一套规则**。
        validate_skill(Skill(
            skill_id=skill_id,
            name=meta.get("name") or "",
            instruction=meta.get("instruction") or "",
            triggers=meta.get("triggers") or (),
            match_mode=meta.get("match_mode") or "any",
            priority=meta.get("priority", 50),
        ))


_check_catalog()


def list_builtin() -> list[dict]:
    """列出全部内置种子（**不含**租户的安装状态 —— 状态由路由层叠上去）。"""
    out: list[dict] = []
    for skill_id, meta in BUILTIN_SKILLS.items():
        out.append({
            "skill_id": skill_id,
            "name": meta["name"],
            "description": meta.get("description") or "",
            "triggers": list(meta["triggers"]),
            "match_mode": meta["match_mode"],
            "priority": meta["priority"],
            "instruction": meta["instruction"],
        })
    return out


def get_builtin(skill_id: str) -> dict | None:
    """按 id 取种子；未知返回 None（调用方负责 404）。"""
    meta = BUILTIN_SKILLS.get(skill_id)
    if meta is None:
        return None
    return {
        "skill_id": skill_id,
        "name": meta["name"],
        "description": meta.get("description") or "",
        "triggers": list(meta["triggers"]),
        "match_mode": meta["match_mode"],
        "priority": meta["priority"],
        "instruction": meta["instruction"],
        "version": "1.0.0",
    }
