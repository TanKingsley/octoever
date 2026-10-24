"""上传技能的 **L1 名片** —— 渐进披露的第 1 级（S5′b）。

设计稿 ⇒ `docs/archive/agent-skill-unification-design.md` §3.4 / §8.1 拍板 7。

## 🔴 名片与「内置方案的整段注入」差在哪（这是本模块存在的全部理由）

内置那两条路（`prompt.mount_block` / `staged`）**把正文整段拼进 system**，
所以模型天然看得见全文、不需要"按需展开"。上传的那批**不行**，两个理由：

1. **正文是任意的**（≤20000 字），而它是**常驻**的 —— 挂 N 条就是 N 份正文
   每轮都在上下文里。内置那批有 `MAX_INSTRUCTION_CHARS=1200` 挡着；
   上传的没有这条上限（它是"按需展开"的设计）。
2. **上传没有发版这道摩擦**（`uploaded.py` 抬头那段）—— "装上去就整段注入"
   等于把"谁能让模型每轮都读一大段任意文本"变成一个**上传**动作。

⇒ 常驻的只有**名片**：`name` + `description` + **id**。
模型要正文时调 `load_skill(id)`（`agent/tools.py`）。

⚠️ **名片里必须写出 id**（⛔ 不是只给显示名）：内置那两条路的 `### {name}`
是不带 id 的，因为**没有任何工具需要按 id 去取它们**。这里不同 —— 不给 id，
`load_skill` 就是一个**模型没法调的**工具（它只能编一个名字出来）。

## 🔴 三条契约与 `prompt.mount_block` **逐字同款**（⛔ 别在这里创新）

| 契约 | 丢了会怎样 |
|---|---|
| 一条都没挂上 ⇒ **空串** | 没勾任何上传技能的空间，system 与加这个功能之前**不再逐字节一致** |
| `mount_block` 与 `mounted_ids` **共用同一个 `_resolve`** | "段落里写了 A 却没记 A"在结构上变成可能 |
| 对模型 **fail-quiet** · 对管理员 **fail-loud**（`blocked_by`） | 模型看见一段自己用不了的东西；管理员看不见原因 |

## ⚠️ 本模块是**纯函数**（不查库、不读盘、不改状态）

与 `prompt.py` / `staged.py` 同一条纪律：库读取在 `utils/agent_config_store`、
盘读取在 `uploaded.py`，本模块只接收**已经取好的值**。
⇒ "装配期往 system 里拼什么"可以在用例里**直接构造输入**验证，不用起库、不用建盘。
"""

from __future__ import annotations

import logging

from .prompt import BLOCKED_MODULE_OFF
from .spec import version_label
from .uploaded import UploadedSkill, attributed_version

logger = logging.getLogger(__name__)

#: 一个空间最多能勾几条上传技能进名片。
#:
#: 🔴 **它是本模块自己的配额，与 `prompt.MAX_SCENARIO_IDS` 是两个数**
#: （两处**刻意不合并**：合并之后"这条算不算数、由谁截断"就要两个模块共同回答，
#: 而两边都是在各自的白名单过滤**之后**截断的 ⇒ 谁也数不到对方那批，
#: 结果是**两份配额默默相加**且没有任何一处报错。完整推导写在
#: `utils/agent_config_store.py` 的 `_UPLOADED_SKILL_IDS_SUBKEY` 注释里）。
#: ⚠️ 常驻成本量级不同也支持这个选择：方案一条的正文可到 1200 字，
#: 名片一条是 name + description（≤600）≈ 一两行。
#:
#: 🔄 2026-10-05 用户点名 3 → **5**（原话：「最多能不能支持五个技能」）。
#: 抬它的依据正是上面那条**成本量级**：名片一条常驻 ≈ 一两行 ⇒ 五条仍是"几行"的量级，
#: 而同样的条数如果发生在**方案**那边就是 5×1200 字进每一次调用的 system。
#: ⚠️ 另一边（`MAX_SCENARIO_IDS`）**没有跟着动**，也别去动：出厂注册表是空的
#: （`prompt.SCENARIOS = {}`，见 `8b22c6b9`「出厂零技能」）⇒ 那个配额现在是空转的，
#: 抬它不会让任何一条真能被勾上，只会让"上限"这个数在两个模块间又多一处无主的漂移。
MAX_UPLOADED_IDS = 5


def enabled_uploaded_ids(block: dict | None, names) -> list[str]:
    """从一个空间的 `agent_config` 内层块里取出**它勾选的上传技能 id**。

    🔴 **白名单**（同 `prompt.enabled_ids`）：`names`（= 盘上现在真有的那批）之外
    的 id 一律丢掉、**不报错**。调用点在用户提问的必经之路上（挂载），
    那里抛异常 = 把"管理员卸了一条技能"变成"用户问不了问题"。
    对管理员可见的那一半在 `catalog`（`BLOCKED_UNKNOWN_ID`）—— 两边分工。

    ⚠️ 缺键 / 空值 / 形状不对 ⇒ `[]`。这一列在历史里不存在是**常态**（本批新加）。
    """
    raw = (block or {}).get("uploaded_skill_ids")
    if not isinstance(raw, (list, tuple)):
        return []
    known = set(names)
    out: list[str] = []
    for v in raw:
        # ⚠️ `bool` 要显式拒：`True` 是 `int` 的子类（同 `prompt.enabled_ids` 那句）。
        if isinstance(v, bool) or not isinstance(v, str):
            continue
        v = v.strip()
        if v and v in known and v not in out:
            out.append(v)
    if len(out) > MAX_UPLOADED_IDS:
        # 路由层会 400 拦住越界的请求；走到这里说明是**绕过路由层**写进来的
        # （手改库 / 早期版本）。截断 + 记 warning：⛔ 不抛，理由同上。
        logger.warning("空间勾选的上传技能有 %d 条，超过上限 %d，只挂前 %d 条",
                       len(out), MAX_UPLOADED_IDS, MAX_UPLOADED_IDS)
        out = out[:MAX_UPLOADED_IDS]
    return out


def _resolve(ids: list[str], skills: dict[str, UploadedSkill], modules_on) -> tuple[list, list]:
    """id + 现场情况 → `(可挂载的, 被挡住的)`（与 `prompt._resolve` 同形）。

    ⚠️ 私有：`mount_block`（要文本）与 `mounted_ids`（要 id）**共用这一份判据** ——
    各写一次的话，"界面说能装、装配说不能"就会出现，而**两边都没有红灯**。

    ⚠️ 今天**只有模块门一条**：上传技能 v1 没有 `tools` 字段
    （`uploaded.ALLOWED_KEYS` 里没有它）⇒ 不存在"引用的工具没装配"那一档。
    将来若给上传包加工具声明，**判据加在这里，⛔ 别在 `mount_block` 里另加**。
    """
    mods = set(modules_on)
    mounted: list[UploadedSkill] = []
    blocked: list[tuple[UploadedSkill, list[str]]] = []
    for sid in ids:
        spec = skills[sid]              # 调用方已经过 `enabled_uploaded_ids` 的白名单
        reasons: list[str] = []
        if [m for m in spec.requires_modules if m not in mods]:
            reasons.append(BLOCKED_MODULE_OFF)
        if reasons:
            blocked.append((spec, reasons))
        else:
            mounted.append(spec)
    return mounted, blocked


def mount_block(block: dict | None, skills: dict[str, UploadedSkill], modules_on) -> str:
    """拼要追加进那条 System message 的「技能」名片段落；**一条都挂不上时返回空串**。

    🔴 返回空串是**契约**（与 `prompt.mount_block` 逐字同款）：没勾任何上传技能的
    空间，拼出来的 system content 必须与加这个功能之前**逐字节一致**。

    ⚠️ **恢复路径不经过这里** —— 挂载点只在 `run_agent` 的非恢复分支里，
    恢复时 `messages` 整份来自快照（见 `loop.py` 挂载点那段注释）。
    副作用与内置那两条相同且**有意**：卸载一条技能之后，在途任务恢复出来的
    那几轮里它**还在**（在途任务不该因为管理员刚点了勾就换一套规矩）。

    ⚠️ `skills` / `modules_on` 由调用方传**本次真实的值**，本函数**不自己去取**
    （见模块抬头「纯函数」那段）。
    """
    ids = enabled_uploaded_ids(block, skills)
    if not ids:
        return ""
    mounted, _ = _resolve(ids, skills, modules_on)
    if not mounted:
        return ""
    lines = ["", "## 本空间启用的技能", ""]
    for spec in mounted:
        lines.append(f"### {spec.name}（{version_label(spec.version)}）")
        lines.append(spec.description)
        # 🔴 这句话是**带 id 的**（⛔ 不是"用上面那个技能"）：模型的下一步是一个
        # **函数调用**，参数必须逐字可得。写成自然语言指代的话，它得自己把显示名
        # 映射成 id —— 而那个映射只存在于这张名片里，猜错就是一次工具报错。
        lines.append(f"需要正文时调用 load_skill(\"{spec.id}\")。")
        lines.append("")
    return "\n".join(lines)


def mounted_ids(block: dict | None, skills: dict[str, UploadedSkill], modules_on) -> list[str]:
    """本次**真正进了 system 的那几条**上传技能 id —— 与 `mount_block` **逐字同源**。

    🔴 它与 `enabled_uploaded_ids` 的差别，就是内置那条归因列存在的同一个理由：
    前者 = 管理员**勾了**哪几条（意图），本函数 = 模型**看见了**哪几条（事实）。
    勾了但 `requires_modules` 关着 ⇒ 整条挡住（连名片都不进）。

    ⚠️ **`load_skill` 用它当准入判据**（`agent/tools.py`）：只有这次真挂上了的
    才展开得了 —— 于是"模型能展开一条它从没见过的技能"在结构上不可能。
    两处各写一份的话，那个洞就会重新出现且**无红灯**。

    ⚠️ 一条都挂不上 ⇒ `[]`（**不是** `None`）："这个空间到底有没有勾"是调用方的事。
    """
    ids = enabled_uploaded_ids(block, skills)
    if not ids:
        return []
    mounted, _ = _resolve(ids, skills, modules_on)
    return [s.id for s in mounted]


def mounted_marks(block: dict | None, skills: dict[str, UploadedSkill], modules_on) -> list[tuple[str, str]]:
    """本次真正进了 system 的那几条的 `(id, version)` —— 顺序与 `mounted_ids` **逐字相同**。

    🔴 形状与纪律与 `prompt.mounted_marks` **逐字同款**（同一个 `_resolve`、同一份入参，
    ⛔ 不许在调用点另外查一次版本）。两条路各自一份而**不合成一个按 `source` 分支的函数**，
    理由与 `_resolve` 头注释、以及 `loop.py::_skill_card_mount` 那句"两条路注册表根本不同"
    是同一条。

    ⚠️ 上传技能的版本来自 `SKILL.md` 的 frontmatter，**由上传者手写** ⇒
    "改了正文忘了升版本"是这一条独有的失效形态（平台的写在代码里，有发版那道摩擦）。
    挡它的闸门在**装卸那一侧**（同 `(id, version)` 内容必须一致），⛔ 不在这里 ——
    这里只如实记录**跑的是哪一版**。

    🆕 **批 14：这里记的第二分量不是裸版本号，而是 `版本号+内容摘要前 8 位`**
    （`uploaded.attributed_version`）。理由：装卸那道闸门**只在装的那一刻**有效 ——
    手工改盘、`restore` 换盘、或直接改文件都能绕开它；而轮记录要回答的是
    "**这一次跑的是哪份正文**" ⇒ 归因键必须自己带得动这个答案。⛔ 别把后缀搬到
    `UploadedSkill.version` 上（那边还喂着比较与展示，见该函数的第 1 条纪律）。
    🔴 **只在这一条路上加**：内置那条（`prompt.mounted_marks`）的正文住在**代码**里，
    改它要走发版 ⇒ git 历史就是它的留痕，不需要第二个指纹。
    """
    ids = enabled_uploaded_ids(block, skills)
    if not ids:
        return []
    mounted, _ = _resolve(ids, skills, modules_on)
    return [(s.id, attributed_version(s)) for s in mounted]


def unknown_ids(block: dict | None, names) -> list[str]:
    """库里勾着、而**盘上已经没有**（或读不出来）的 id —— 给管理面用。

    🔴 必须单独回吐（同 `prompt.catalog` 的 `unknown_ids`）：不回的话界面会显示
    "勾了 3 条、列表里只有 2 条"，而用户没有任何办法知道第 3 条去哪了
    （**也清不掉它** —— 界面上它没有对应的那一行）。
    典型来源就是卸载：`uploaded.uninstall()` **刻意不检查引用面**。
    """
    raw = (block or {}).get("uploaded_skill_ids")
    if not isinstance(raw, (list, tuple)):
        return []
    known = set(names)
    out: list[str] = []
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, str):
            continue
        v = v.strip()
        if v and v not in known and v not in out:
            out.append(v)
    return out


def catalog_items(block: dict | None, skills: dict[str, UploadedSkill], modules_on) -> list[dict]:
    """上传技能那批的目录 item（形状与内置那两条**对齐**，见 `catalog.py`）。

    八个公共字段逐字同款（`id`/`name`/`description`/`version`/`enabled`/`usable`/
    `blocked_by`/`requires_modules`），另带 `drive_mode` 与 `source` 由合并层打。
    ⚠️ `params` / `tools` 也给（空值）：prompt 模式的 item 带它们，
    界面按 `drive_mode` 分支渲染，缺键会让那半边读到 `undefined`。
    """
    chosen = enabled_uploaded_ids(block, skills)
    mounted, blocked = _resolve(chosen, skills, modules_on)
    reasons = {s.id: r for s, r in blocked}
    blocked_set = set(reasons)
    items: list[dict] = []
    for sid in sorted(skills):
        spec = skills[sid]
        items.append({
            "id": sid,
            "name": spec.name,
            "description": spec.description,
            "version": spec.version,
            "enabled": sid in chosen,
            "usable": sid not in blocked_set,
            "blocked_by": reasons.get(sid, []),
            "requires_modules": list(spec.requires_modules),
            "params": "",
            "tools": [],
        })
    logger.debug("上传技能目录：勾了 %d 条、挂了 %d 条、挡住 %d 条",
                 len(chosen), len(mounted), len(blocked))
    return items
