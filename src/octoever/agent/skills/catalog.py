"""技能层的**统一目录与统一选择面** —— 管理员看到的"一块"。

## 这一层做什么、不做什么

| 做 | 不做 |
|---|---|
| 把两个 `catalog()` 合并成**一个形状** | ⛔ **不动**那两个 `catalog()`（它们守着两条不同的注入路径） |
| 把线上那**一个列表**拆回两个存储键 | ⛔ **不合并存储键**（见下） |
| 一处回答"这个 id 是哪条技能" | ⛔ **不做挂载**（挂载路径一行不改，仍是 `loop.py` 那两条） |

## 🔴 为什么**存储仍是两个键**（`scenario_ids` 列表 / `flow_id` 单值）

`staged.py` 开头写着：「⛔ 别为了将来"支持多条"就把它存成列表：那等于把互斥性
**藏进代码里**」。单值键让"两条 staged 抢同一轮"**结构上不可能**（不是靠校验拦住），
而那种失效形态是**没有红灯**的：两条流程在同一轮里各说各的，模型只能听一条。

⇒ 合并的是**实体 / 目录 / 线 / UI**，⛔ 不是**存储**。
线上收一个列表是给界面用的（一块列表才好渲染），落到库里仍按 `drive_mode` 拆开。

## 🔴 `unknown_ids` 是**列表**（原来是 `unknown_id` 单值）

「流程」那边今天存的是单个串，所以它的"不认识的 id"最多一个；
线上一合并，用户勾的一批里可能有好几个都不认识 ⇒ 单值装不下，
而表现是**静默少列一条**（界面上那条 row 干脆不出现，用户也清不掉它）。
"""

from __future__ import annotations

from .card import MAX_UPLOADED_IDS
from .card import catalog_items as _uploaded_items
from .card import enabled_uploaded_ids as _enabled_uploaded
from .card import unknown_ids as _uploaded_unknown
from .prompt import MAX_SCENARIO_IDS, SCENARIOS
from .prompt import arg_conflicts_of as _arg_conflicts_of
from .prompt import catalog as _prompt_catalog
from .registry import get_skill
from .spec import DRIVE_STAGED, SOURCE_UPLOADED, drive_mode_of
from .staged import MAX_FLOW_STEPS
from .staged import catalog as _staged_catalog
from .uploaded import scan as _scan_uploaded

#: 🔴 「流程」是互斥单选，⛔ 不是"上限 1"这么简单 —— 措辞里必须写出**互斥**这件事，
#: 否则用户会以为"改成 2 就行了"，而两条流程抢同一轮是没有红灯的。
MAX_STAGED = 1


def validate_and_split(ids: list[str]) -> tuple[list[str], str, list[str]]:
    """把线上那**一个列表**拆回三个存储键。**校验与拆分在同一处**。

    回 `(scenario_ids, flow_id, uploaded_skill_ids)`；`flow_id` 没选时回 `""`
    （= 明确关掉，与 `set_flow_id` 那条三态规则一致）。

    🆕 **S5′b：为什么是三个键而不是两个**：`uploaded` 的 `drive_mode` 也是
    `prompt`，所以"按 drive_mode 拆"天然会把它和内置方案拆进同一格。但两者的
    **白名单来源**（代码注册表 vs 磁盘）与**常驻配额**都是各自的 ⇒ 并成一格之后
    配额要靠两个模块共同回答，而两边都在**自己的白名单过滤之后**截断 ——
    谁也数不到对方那批，**两个 3 相加等于 6**，且没有一处报错。
    完整推导见 `utils/agent_config_store.py` 的 `_UPLOADED_SKILL_IDS_SUBKEY`。
    ⚠️ 判据用 `spec.source`（**来源**），⛔ 不是 `drive_mode`：drive_mode 只说
    "怎么驱动"，说不了"正文是谁写的"。

    🔴 校验为什么**不留在路由里**：拆分的依据（`drive_mode`）与校验的依据是**同一个**。
    两处各写一遍的失效形态是"路由按旧规则放行、这里按新规则拆"——
    比如将来加第三种模式，路由那边没跟上就会**静默按 prompt 落库**。

    ⚠️ 抛 `ValueError`，由调用方翻成 400。**写侧的失效形态必须是响的**
    （读侧才允许静默丢掉）：悄悄丢掉一个 ⇒ 用户以为勾上了，
    而界面上那个勾**不会**出现（因为它不在目录里）⇒ "保存了但没生效，也不报错"。
    """
    prompt_ids: list[str] = []
    staged_ids: list[str] = []
    uploaded_ids: list[str] = []
    unknown: list[str] = []
    for v in ids:
        spec = get_skill(v)
        if spec is None:
            unknown.append(v)
        elif getattr(spec, "source", None) == SOURCE_UPLOADED:
            uploaded_ids.append(v)
        elif drive_mode_of(spec) == DRIVE_STAGED:
            staged_ids.append(v)
        else:
            prompt_ids.append(v)

    if unknown:
        raise ValueError(f"平台没有这些「技能」：{'、'.join(unknown)}")
    if len(prompt_ids) > MAX_SCENARIO_IDS:
        raise ValueError(f"最多只能启用 {MAX_SCENARIO_IDS} 条「方案」")
    # 🆕 批 17：**两条方案抢同一个工具的参数** ⇒ 当场拒绝。
    # 🔴 为什么必须在**写**的时候拒（而不是让挂载期自己挑一条）：两条方案各给了
    # 一个值，而"谁生效"只能由存储顺序决定 —— 存储顺序**不是任何人做过的决定**，
    # 于是用户勾完看到的结果与他的预期无关，且不报错。
    # ⚠️ 文案必须说出**哪两条、哪个工具、两个值分别是什么**：只回"有冲突"的话，
    # 用户面对一份几十条工具的清单无从下手（同 `prompt` 那套"阻断码 + 原因"纪律）。
    clash = _arg_conflicts_of(prompt_ids)
    if clash:
        detail = "；".join(
            f"{tool}（" + " / ".join(
                f"「{SCENARIOS[sid].name}」要给 {vals!r}"
                for sid, vals in seat.items()) + "）"
            for tool, seat in clash.items())
        raise ValueError(
            "这几条「方案」会给同一个工具压上不同的参数，不能同时启用："
            + detail
            + "。去掉其中一条即可（⛔ 别指望「先勾的赢」：「谁生效」取决于存储顺序，"
              "而那不是任何人的选择）")
    if len(uploaded_ids) > MAX_UPLOADED_IDS:
        raise ValueError(
            f"最多只能启用 {MAX_UPLOADED_IDS} 条上传技能"
            f"（它们与「方案」是**两份配额**，各自算各自的）")
    if len(staged_ids) > MAX_STAGED:
        raise ValueError(
            f"「流程」是互斥单选，一次只能启用一条，收到 {len(staged_ids)} 条"
            f"（{'、'.join(staged_ids)}）")
    return prompt_ids, (staged_ids[0] if staged_ids else ""), uploaded_ids


def catalog(scen_block: dict | None, flow_block: dict | None,
            uploaded_block: dict | None, available_tools, modules_on,
            max_iters) -> dict:
    """给**管理员**看的**统一**目录。返回：

    ```
    {"skill_ids": [...], "unknown_ids": [...],
     "max_ids": 3, "max_uploaded_ids": 5, "max_steps": 5, "items": [...]}
    ```

    🔴 **三个 block 入参**（不是"并过的那个"）：存储是三个键这件事**只到这里为止**，
    本函数内部各传各的；⛔ 别为了少一个形参在这里先把它们并起来 ——
    那等于把"哪个键管哪种技能"的判断挪进调用方，而调用方（路由）恰恰是
    **不该知道**这件事的那一层。
    ⚠️ `max_ids` 与 `max_uploaded_ids` 是**两个数**（现在是 3 与 **5**，2026-10-05 抬过上传那份），
    ⛔ 别合成一个（两份配额各自算，合并了就会出现"两份配额默默相加"且无红灯，见
    `validate_and_split`）。

    - `skill_ids`：本空间**勾上的**（白名单过滤后）—— 界面拿它渲染勾选。
    - `unknown_ids`：存着但**两张表里都没有**的。🔴 **必须单独回吐**：
      不回的话界面会显示"勾了 3 条、列表里只有 2 条"，而用户没有任何办法
      知道第 3 条去哪了（也清不掉它）。
    - `items`：注册表里的**每一条**（不只启用过的）—— 界面要能勾上没启用的。

    每条 item = 原来那个形状 + `drive_mode` + `source`。两个模式的 item
    有**八个字段逐字相同**（`id`/`name`/`description`/`version`/`enabled`/`usable`/
    `blocked_by`/`requires_modules`），各自再带自己的：
    `prompt` 带 `params` + `tools`，`staged` 带 `steps`。

    🔴 **不再回吐 `enabled_spec_blocked_by`**：它与"选中那条 item 的 `blocked_by`"
    是**同一个函数的同一个结果**（`staged.catalog` 里两处都调 `_resolve`）——
    一个数据两个键，就会有人只更新一个。前端改读 `items` 里那一条。

    🔴 `max_iters` = **本租户本次的轮次上限**，只喂给 `staged` 那一支（
    `staged._resolve` 的「步数 > 轮数预算 ⇒ 整条不挂载」）。
    ⚠️ 调用方给 `None` = 未知 ⇒ 那条闸**不挡**（fail-open，同 `staged._resolve` 的 docstring）。
    ⛔ 别在这一层自己读配置算一遍 —— 这里只透传，判据只有 `staged._resolve` 一处
    （同下面那句"不重新判定能不能用"）。

    ⚠️ 两个子 `catalog()` 各扫一遍自己的表，**它们的结果一字不改地用**：
    这一层只负责**加标签与并表**，⛔ 不重新判定"能不能用"（那会造出第二份判据，
    而它的失效形态是"界面说有、这一轮没挂"，两边都没红灯）。
    """
    scen = _prompt_catalog(scen_block, available_tools, modules_on)
    flow = _staged_catalog(flow_block, available_tools, modules_on, max_iters)
    ups = _scan_uploaded().skills

    items: list[dict] = []
    for it in scen["items"] + flow["items"] + _uploaded_items(uploaded_block, ups, modules_on):
        # ⚠️ 两个子 catalog 已经保证 item 的 id 在注册表里（它们就是按注册表扫的），
        # 所以这里**必须**查得到 —— 查不到就是本层自己的内部不一致，
        # 静默跳过会让目录**少一条**（界面看着像"平台没有这条"，而它其实在）。
        # 同 `staged._validate_registry` 那条纪律：这类错必须当场炸。
        spec = get_skill(it["id"])
        if spec is None:
            raise RuntimeError(
                f"目录里扫出了 '{it['id']}'，合并名册里却查不到 —— "
                "两张表与名册不一致（⛔ 别静默跳过：那会让目录少一条且无红灯）")
        items.append({**it, "drive_mode": drive_mode_of(spec), "source": spec.source})

    unknown = list(dict.fromkeys(
        list(scen["unknown_ids"])
        + ([flow["unknown_id"]] if flow["unknown_id"] else [])
        + _uploaded_unknown(uploaded_block, ups)))

    out = list(scen["scenario_ids"])
    if flow["flow_id"] and flow["flow_id"] not in out:
        out.append(flow["flow_id"])
    # 🆕 上传那批接在最后 —— 与 `registry.all_skills()` 的顺序、以及与
    # `routes_agent` 写完之后回吐的那一串**同序**（三处不同序的话，
    # 界面刚勾完的那一刻与刷新之后会不一样）。
    # ⚠️ 取的是 `enabled_uploaded_ids`（**勾了哪几条**），与上面 `scen["scenario_ids"]`
    # / `flow["flow_id"]` 是同一档口径（意图，⛔ 不是"这次挂上了哪几条"）。
    # 界面拿 `skill_ids` 渲染勾选 —— 用"挂上了哪几条"的话，一条被模块门挡住的
    # 技能会**从勾选里消失**，用户以为自己的勾丢了。
    for sid in _enabled_uploaded(uploaded_block, ups):
        if sid not in out:
            out.append(sid)
    return {
        "skill_ids": out,
        "unknown_ids": unknown,
        "max_ids": MAX_SCENARIO_IDS,
        "max_uploaded_ids": MAX_UPLOADED_IDS,
        "max_steps": MAX_FLOW_STEPS,
        "items": items,
    }
