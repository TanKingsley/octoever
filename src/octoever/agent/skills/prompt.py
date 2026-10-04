"""「方案」（`scenario`）v1 —— 平台级声明的**指令 + 工具集 + 参数提示 + 版本**。

## 这是什么，不是什么

一条「方案」= 一段**写进系统提示词的指令** + 它引用到的**已有工具**的名单。
它把「这类活儿该怎么干」从每个空间各自的提示词里**提出来**，变成平台可维护、
可版本化、可逐条开关的东西。

🔴 **它只做提示层。⛔ 没有条件分支、没有子 agent** ——
把这条写在这里，是因为"方案"这个名字容易让人以为按下去就一定照做。
⚠️ 原文这里写着「没有流程编排 …… 要等运行期钩子」：**那句已作废**。
批 7 的钩子层**已整层删掉**（它没有能动性、表达不了「若 A 则 B」），流程编排改由
`agent/skills/staged.py` 的声明表 + 轮间驱动点承担 ⇒ 见 `docs/agent-flows-design.md`。
🔴 **两者的分界线**：方案是**并列多选**、只给一段指令，**不随轮次推进**；
流程是**互斥单选**、**有进度**（每一步走完才给下一步）。⇒ 别把流程塞进 `scenario_ids`。

## 🔴 为什么叫 `scenario` 而不是 `skill`

全仓 `skill` / `skills` 已承载**三个含义、两个名字**：能力包（`server["skills"]`）、
语义包（`skill_packs/`）、撤下的技能（`tenants.skills` 遗迹列）。
再挂第四个会让「这个 `skills` 是指哪层」**永远没有答案**。
⇒ 显示名走**「方案」**，代码标识符走 **`scenario`**。
✅ 已核（2026-10-02）：本模块落地前 `scenario` 全仓仅 2 处，均为
`tests/test_mcp_ext_degrade.py` 的局部辅助 `_scenario()`，**不是概念**
⇒ 此後 `grep -rn scenario` 命中 **100%** 是本层。

## 🔴 数据 vs 代码的分界线（照 `skill_packs/manifest.py` 的 D1）

方案在**代码里声明**（下面那个 `SCENARIOS` 常量），⛔ **不从库里读、不从远端拉、
不执行任何字符串**。理由与语义包逐字相同：一旦包里的文本能被求值，
它就从"一段提示词"变成了"一个可执行体"，而这段文本是要进**系统提示词**的。
⇒ 加一条方案 = 一次发版；这是**故意**的摩擦（见下面「为什么不用默认启用表」）。

⚠️ 与语义包的差别只有一处：语义包装的是**内容行**（术语/指标/关系，进知识库），
本模块装的是**指令文本**（进 system）。机制同族，载体不同。

## 🔴 三条不变式（改这个文件之前先读）

1. **工具只引用已存在的名字**（内置裸名 / `mcp__<服务id>__<包id>__<工具名>`），
   **⛔ 绝不新声明工具**。方案是"挑已有的用"，不是"造一个新的"。
2. **工具集不收窄**。挂上一条方案**不会**让别的工具消失 ——
   收窄会让模型**静默**失去能力，而本仓的纪律是「为空必须给原因」，
   不是「悄悄少给一点」。要收窄走 `disabled_tools`（那有界面、有原因）。
3. **缺键 = 没启用**（白名单）。⛔ **绝不用停用表**（"默认全开、逐个关"）——
   方案注入的是**指令文本**，自动发版注入 = **静默改变模型行为**：
   用户会看到"我什么都没改，它突然开始按另一套规矩干活"，且**没有任何红灯**。
   ⇒ 方向必须是"平台声明 → 空间显式勾选"，不是反过来。
   ⚠️ 注意这与「按租户能力门控三大模块」（`tenant-capability-switch-design.md`）
   的默认值**正好相反**（那边缺键 = 开）。不是笔误：那边缺键=开是因为
   "少给一个模块"会让人以为坏了；这边缺键=关是因为"多给一段指令"会让人
   以为模型坏了。**两边防的是不同的致命失败模式。**

## 🔴 恢复路径不经过注入点

挂载点只在 `run_agent` 的**非恢复**分支（`loop.py` 里那句
`messages = [SystemMessage(content=...) ]`）。恢复的任务，`messages` **整份来自快照**
⇒ **改开关不影响在途任务**：暂停中的任务恢复时用的还是它暂停那一刻的 system。
这是**有意**的（在途任务不该因为管理员刚点了勾就换一套规矩），
⚠️ 但它的副作用是「关掉一条方案后，在途任务恢复出来的那几轮里它**还在**」——
如实记着，别当成 bug 去"修"。

## fail 策略（对模型 fail-quiet / 对管理员 fail-loud）

- **单条工具本次没装配**：进模型的那段里**逐条点名说它不可用**，
  ⛔ 不把它混进"可用"里（给模型一个调不动的名字 = 让它瞎撞一轮）。
  给管理员看的那份（`catalog`）带 `blocked_by` 原因。
  ⚠️ 先例是 `_note_gone_tools`（恢复时如实告诉模型「这个工具现在没了」）——
  同一件事，同一口径：**如实说，别装作还在**。
- **一条方案引用的工具**全部**没装配 ⇒ **整条不挂载**（连指令也不进）。
  理由：指令里写满了"先用 X 再 Y"，而 X/Y 都不在，注进去只会让模型
  反复尝试不存在的能力 —— 这是**照着一个不能执行的剧本演戏**。
  ⚠️ `tools` 为空的方案**恒可挂载**（空集里没有缺失项）——
  "纯指令方案"是合法形态，不是残缺。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from ...cost.store import RECORD_TYPES
from .spec import _ID_RE, _VERSION_RE, DRIVE_PROMPT, SOURCE_PLATFORM

logger = logging.getLogger(__name__)

#: 一个空间最多能同时启用几条方案。
#:
#: 🔴 这是**成本闸**：每次模型调用都要多带这么多指令文本，
#: 而上限同时也是"指令互撞"的闸 —— 两条方案对同一件事给出不同规矩时，
#: 模型会按**后出现的那条**办（system 里越靠后越像"最新的要求"），
#: 而用户看到的是"它一会儿这样一会儿那样"。条数少才好排查。
#: 与 `MAX_CONTEXT_TURNS = 30` 是同一条纪律：**范围常量只有一个真值**，
#: 协议层（`api/schemas.py`）、路由层（`api/routes_agent.py`）、这里
#: **三处同源**，改一处要一起改。
MAX_SCENARIO_IDS = 3

#: 单条方案 `instruction` 的字符上限（声明期校验，见 `_validate_registry`）。
#: 超了**直接报错**，⛔ 不截断：截断掉的一半可能是"必须先确认口径"这种前置条件，
#: 截断后剩下的指令看着仍然通顺，而模型会**照残缺的那半执行**。
MAX_INSTRUCTION_CHARS = 1200

#: 单条方案 `params`（参数提示）的字符上限。它比 `instruction` 短得多 ——
#: 它是"填参时要注意什么"，不是第二段指令。
MAX_PARAMS_CHARS = 300

# 🔴 `_ID_RE` / `_VERSION_RE` 已搬到 `skills/spec.py`（两种驱动模式**共用一份**，
#    从上面 `from .spec import ...` 进来）。⛔ 别在这里再写一遍 —— 写两遍的
#    失效形态是"改了一处、另一处**静默**不生效"，而两处看起来一模一样。


@dataclass(frozen=True)
class ScenarioSpec:
    """一条方案的平台级声明。**冻结**：注册表是常量，运行期不改。

    ⚠️ 字段顺序与路线图 §3.3.1 逐字一致，且**新字段一律追加在最后** ——
    与 `registry.py::ToolSpec` 同一条纪律（位置传参并非不可能，插在中间会让
    某个调用方静默错位）。
    """

    id: str
    name: str
    description: str
    #: 进系统提示词的那段指令。**这是本模块唯一真正"生效"的字段。**
    instruction: str
    #: 它引用到的**已有**工具名（内置裸名 / `mcp__<服务id>__<包id>__<工具名>`）。
    #: ⛔ 这里出现一个平台上不存在的名字**不会报错**（各空间装配的工具本来就不一样），
    #: 它表现为"这条方案里少一个工具"（对模型点名说不可用、对管理员给灰字原因）。
    tools: tuple[str, ...] = ()
    #: 参数提示：填参时要注意什么。⚠️ 它是**提示**不是**声明** ——
    #: v1 不生成/不覆盖任何 `input_schema`（路线图 §1.2 那格"参数声明"是二期的）。
    #: 写成声明会撞"多场景共用同一个工具"的冲突，那需要先有参数优先级的设计。
    params: str = ""
    version: str = "1.0.0"
    #: 这条方案依赖的**业务模块**（取值域 = `cost.store.RECORD_TYPES`）。
    #: 模块关着 ⇒ 整条不挂载（用户没开通那件事，给他看一套用不上它的规矩是噪音）。
    #: ⚠️ 取值域由 `_validate_registry` 当场校验 —— 打错一个字母的后果是
    #: "这个门永远不生效"，而那**没有任何红灯**。
    requires_modules: tuple[str, ...] = ()

    #: 🆕 批 17：这条方案**强制**给某些工具压上的参数值，形状 `{工具名: {参数: 值}}`。
    #:
    #: 🔴 **语义是「强制覆盖」，⛔ 不是"模型没填时才补"**（设计稿 §9 ①(b)）：
    #: 模型给了别的值 ⇒ 压回去。理由：这条方案存在的意义就是"不许按模型的偏好改"，
    #: 而"只在缺失时补"在**模型自己瞎填一个值时恰好失效** —— 那正是要拦的那件事。
    #:
    #: 🔴 **它与 `params` 是两种东西，⛔ 别合并**：`params` 是**文本**（上面那条注释
    #: 明写了性质），这个是**结构化并值**。塞进同一个字段的后果是"一个字段两种语义"，
    #: 而 `params` 已经被 `mount_block` 渲染进提示词、也被 `catalog` 回吐给前端。
    #:
    #: 🔴 **键必须是内置工具名**（⛔ 不许是 `mcp__…` 外部名）：外部工具的入参还要过
    #: 包级 `allow_args`（`mcp_ext/guard.py`），配置期看不出问题、**运行期被闸门静默拒绝**
    #: —— 而那正是这个功能最不该有的失效形态。⇒ `_validate_registry` 当场挡住。
    #: ⚠️ 将来真要给外部工具压参数，**必须先在配置期对着那个包的 `allow_args` 判一次**
    #: （设计稿 §5-2 已登记这条债）。
    #:
    #: ⚠️ 值类型必须与该工具 `input_schema` 里的类型相容，同一条自检里判 ——
    #: 类型不对的失效形态是**静默的**：闸门（`pre_check`）可能不认这个键，
    #: 也可能工具自己按 `str()` 用它，两种都不会当场报错。
    default_args: dict[str, dict] = field(default_factory=dict)

    # ── 技能层公共面（`skills/spec.py`，S2 引入） ──────────────
    #: 🔴 **无注解 ⇒ 不是 dataclass 字段**：不进构造器、不动上面那张字段表
    #: （顺序一动，位置传参就**静默错位** —— 本类 docstring 那条纪律）。
    #: 读取口只有 `spec.drive_mode_of()`，⛔ 别直接摸这个属性。
    drive_mode = DRIVE_PROMPT
    #: 谁写的这条技能。本模块 = 代码里声明的内置来源。
    source = SOURCE_PLATFORM


# ═══════════════════════════════════════════════════════════
#  注册表（平台级声明 —— 加一条方案 = 一次发版）
# ═══════════════════════════════════════════════════════════
#
# ⚠️ 加一条之前先读本模块开头的「三条不变式」。
# ⚠️ 下面的 `instruction` 会**逐字**进模型看到的系统提示词 ——
#    它是给**模型**看的操作规矩，不是给**人**看的界面文案（界面文案在 `description`）。

SCENARIOS: dict[str, ScenarioSpec] = {
    s.id: s
    for s in (
        ScenarioSpec(
            id="data_qa",
            name="数据问答与解读",
            description="取数前先看表结构、口径写在结论里、数字用表格给 —— 让每一次问答都可复核。",
            instruction=(
                "本空间启用了「数据问答与解读」方案。回答涉及数据的问题时，按下面的秩序做：\n"
                "1. **先看结构再取数**：写 SQL 之前先用 `schema_describe` 确认相关表的列名与含义，"
                "⛔ 不要凭列名猜业务含义。\n"
                "2. **口径要写在结论里**：说明这个数字覆盖的时间范围、过滤条件、以及分母是什么。"
                "如果问题里没有给时间范围，**先按最合理的范围取一次并明确写出你用了哪个范围**，"
                "再问用户要不要换。\n"
                "3. **数字用表格给**，不要只写一句话结论；关键数字后面括注它的口径。\n"
                "4. 取不到数时**如实说取不到**（表不存在 / 权限不足 / 结果为空），"
                "⛔ 不要用相近的表或字段凑一个看起来合理的答案。"
            ),
            tools=("schema_describe", "schema_preview", "sql_query"),
            params=("取数前先问清时间范围与筛选条件；`sql_query` 只接受单条 SELECT，"
                    "⛔ 不要写多语句或改数据的语句。"),
            requires_modules=("nl2sql",),
            # 🆕 批 17：**这一条刻意一条 `default_args` 都不声明** ——
            # 它引用到的三个工具，业务入参只有 `sql_query.question` 与
            # `schema_preview.table_name`，两个都是**必填且只能由模型填**的
            # （强制一个 `question` 等于把这次问答变成一句写死的话）。
            # ⇒ "不声明"在这里是**结论**，不是漏填；⛔ 别为了"让每个方案都有默认值"
            #    硬塞一个键进来 —— 那会实打实地锁死模型本该能填的参数（设计稿 R3）。
        ),
        ScenarioSpec(
            id="site_briefing",
            name="站点公告简报",
            description="按站点汇总最新公告，逐条给出来源链接；正文解析需要空间自备外部能力包。",
            instruction=(
                "本空间启用了「站点公告简报」方案。整理站点内容时，按下面的秩序做：\n"
                "1. **先列出可用采集源**（`sources_list`），再决定抓哪个；⛔ 不要凭空说出站点名。\n"
                "2. 每条公告**都要能指回它的来源**（站点名 + 链接）；拿不到链接的条目要说明"
                "「这一条拿不到原文链接」，⛔ 不要用站点的首页链接顶替。\n"
                "3. 汇总时按**发布时间倒序**；时间缺失的条目排在最后并标注「时间未知」，"
                "⛔ 不要用抓取时间冒充发布时间。\n"
                "4. 正文解析所需的工具若本次不可用，**只给标题与链接**，"
                "并如实告知用户「这一项能力当前不可用」，⛔ 不要根据标题推测正文内容。"
            ),
            tools=("sources_list", "crawl_run", "mcp__crawl__article_parse__extract"),
            params=("采集任务较慢，先跟用户确认站点范围与条数上限再发起；"
                    "一次不要同时发起多个采集任务。"),
            requires_modules=("crawl",),
            # 🆕 批 17：本方案里**唯一**一个真正值得强制压的值。
            # `crawl_run.fetch_limit` 是"单轮抓取条数上限"，工具自身的默认 `0` =
            # 「沿用该源自身的配置」——那意味着**抓多少完全取决于站点怎么配的**，
            # 而这条方案的规矩是"先确认范围与条数上限再发起、一次别发起多个"。
            # 强制封顶正是那句话的可执行版本（⛔ 光写在 `params` 里只是一句劝告，
            # 模型完全可以在用户说"多抓点"时自己调大 —— 那恰恰是这条方案要拦的）。
            # ⚠️ `20` 是**产品口径**，不是算出来的：改它 = 改这条方案的行为，
            #    改的时候连同 `params` 里那句"条数上限"一起看。
            # ⚠️ `crawl_run.source_id` **刻意不压**：它是必填、只能由模型按用户
            #    说的站点填（同 `data_qa` 那条注释的理由）。
            default_args={"crawl_run": {"fetch_limit": 20}},
        ),
    )
}


#: ⚠️ 此处 `mcp__crawl__article_parse__extract` 是**示例名**，不是平台内置的外部工具 ——
#: 外部工具名由**各空间自己的能力包**决定（`mcp__<服务id>__<包id>__<工具名>`，拼装唯一实现
#: `mcp_ext.tool_name`），平台种子**无从预知**。
#: ⇒ 这条方案在没装对应能力包的空间里表现为「少一个工具」：指令照常注入、
#:   界面上那一行带**灰字原因**。这正是 `catalog()` 那个 fail-loud 面的现场，
#:   也是本方案**故意**留在平台里的第二种引用形态（第一种是内置裸名）。
#: ⛔ 别为了"让它看起来能用"把它删掉或改成一个真实存在的外部包名 ——
#:   那会让"未装配工具"这条路**没有任何现成现场可看**。
#: ⚠️ 但它**必须是三段式**（批 15 起 `tool_name` 恒为三段，二段名是旧形状，
#:   见 `docs/agent-toolset-container-design.md` D1）：示例名形状错了会教人写出
#:   **今天已经装不上**的引用，而那种引用与"这个空间没装那个包"在界面上
#:   长得**一模一样** —— 既留不住 fail-loud 现场，还白搭一个坏形状进文档。


def _builtin_spec_by_name() -> dict:
    """内置工具名 → `ToolSpec`。🆕 批 17，给 `default_args` 的声明期自检用。

    🔴 **现算，⛔ 不是一张手抄的名单**：手抄名单在加工具时必然漂，而漂的表现是
    "新工具的参数永远压不上"，**没有任何红灯**（同 `build_tools` 那张镜像表踩过的坑）。

    ⚠️ 惰性 import，且确认过不成环：`agent/tools.py` 模块级只 import
    `agent/registry` 与 `agent/task_store`（⛔ 不回指 `skills/*`）。
    写成模块级 import 也行，但会把一个 3000 行的重模块绑进 `prompt.py` 的导入路径
    —— 而这条自检每进程只在 import 时跑一次，没必要。
    """
    from .. import tools as _tools
    from ..registry import ToolSpec as _ToolSpec

    out: dict = {}
    for v in vars(_tools).values():
        if isinstance(v, _ToolSpec):
            # ⚠️ `setdefault`：万一同一个名字被定义了两次，取**先定义**的那个。
            # 那本身是另一个问题（`tests/test_agent_tools.py` 管），这里不替它报错。
            out.setdefault(v.name, v)
    return out


#: Python 值 → JSON Schema `type`。⚠️ `bool` 单独判（它是 `int` 的子类，
#: 同 `enabled_ids` 里那句"`True` 是 `int` 的子类"）。
def _json_type_of(v) -> str | None:
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    return {str: "string", list: "array", dict: "object"}.get(type(v))


def _value_matches(v, jtype: str) -> bool:
    """值 `v` 与 schema 里写的 `jtype` 相容吗。

    ⚠️ `type` 缺失 / 是我们不认识的写法（`$ref`、联合类型…）⇒ 调用方**不判**（fail-open）：
    这条自检拦的是"明显写错"，⛔ 不是要在这里实现一个 JSON Schema 校验器。
    """
    if jtype == "string":
        return isinstance(v, str)
    if jtype == "boolean":
        return isinstance(v, bool)
    if jtype == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if jtype == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if jtype == "array":
        return isinstance(v, list)
    if jtype == "object":
        return isinstance(v, dict)
    return True


def _validate_default_args(sid: str, spec: ScenarioSpec) -> None:
    """`default_args` 的两条声明期自检（设计稿 §4.1 / V7）。**import 时跑。**

    ① 工具名必须是**内置**工具（`⛔ 不许是 `mcp__…` 外部名`，设计稿 §7-5）；
    ② 值类型必须与该工具 `input_schema` 里那一项相容。

    🔴 **为什么两条都必须当场炸而不是等到跑的时候**：它们的失效形态**都是静默的** ——
    名字打错 ⇒ 那个键**永远压不上**（并值按工具名查，查不到就什么也不做，不报错）；
    类型不对 ⇒ 闸门可能不认这个键、也可能工具自己 `str()` 一下就用了，
    两种都不会当场报错。⇒ 与 `_validate_registry` 的其余各条同一条纪律。
    """
    if not spec.default_args:
        return
    builtins = _builtin_spec_by_name()
    for tool, vals in spec.default_args.items():
        tspec = builtins.get(tool)
        if tspec is None:
            raise ValueError(
                f"方案 {sid} 的 default_args 指向 {tool!r}，它不是平台内置工具。"
                "⛔ 外部工具（mcp__…）不许压参数：它们的入参还要过包级 allow_args，"
                "配置期看不出来、运行期会被闸门**静默拒绝**（设计稿 §5-2）。")
        if not isinstance(vals, dict) or not vals:
            raise ValueError(
                f"方案 {sid} 的 default_args[{tool!r}] 必须是一个**非空**的"
                f"{{参数: 值}}（拿到的是 {vals!r}）")
        props = (tspec.input_schema or {}).get("properties") or {}
        for key, val in vals.items():
            prop = props.get(key)
            if prop is None:
                raise ValueError(
                    f"方案 {sid} 给 {tool} 压了 {key!r}，而该工具的入参里没有这个键；"
                    f"它认识的是 {sorted(props)}（打错一个字母 ⇒ 这个值**永远压不上**，"
                    "而并值是按名字查的，查不到就静默什么都不做）")
            jtype = str(prop.get("type") or "")
            if jtype and not _value_matches(val, jtype):
                raise ValueError(
                    f"方案 {sid} 给 {tool}.{key} 压的值 {val!r} 是 "
                    f"{_json_type_of(val) or type(val).__name__}，而该参数要 {jtype}")
        # ⚠️ 必填项**可以**压（那正是"不许模型乱填"的用法），但这里不额外拦 ——
        # `required` 与"能不能被覆盖"是两件事，多判一条只会挡住合理声明。


def _validate_registry() -> None:
    """声明期自检，**在 import 时跑**。

    🔴 为什么放在 import 而不放在每次挂载：这些错**全是静态的**（写错的模块名、
    超长的指令、重复的 id），而每次挂载去查一遍等于把"发版前就能发现"推迟到
    "用户提问时才在日志里出现一行 warning"。放在这里 ⇒ **起服务/收用例时当场炸**。

    ⛔ 别把它改成 `logger.warning`：上面每一条的失效形态都是**静默的**
    （模块名打错 ⇒ 门永远不生效；id 重复 ⇒ 后声明的静默覆盖前一个）。
    """
    for sid, spec in SCENARIOS.items():
        if not _ID_RE.match(sid):
            raise ValueError(f"方案 id 不合形状（要 ^[a-z][a-z0-9_]*$，<=48 字符）：{sid!r}")
        if not _VERSION_RE.match(spec.version):
            raise ValueError(f"方案 {sid} 的 version 不合形状（要 1.0.0 这样）：{spec.version!r}")
        if len(spec.instruction) > MAX_INSTRUCTION_CHARS:
            raise ValueError(
                f"方案 {sid} 的 instruction 有 {len(spec.instruction)} 字符，"
                f"超过上限 {MAX_INSTRUCTION_CHARS}（⛔ 别调这个上限来让它过，"
                "改短指令 —— 每轮模型调用都带它）")
        if len(spec.params) > MAX_PARAMS_CHARS:
            raise ValueError(
                f"方案 {sid} 的 params 有 {len(spec.params)} 字符，超过上限 {MAX_PARAMS_CHARS}")
        unknown = [m for m in spec.requires_modules if m not in RECORD_TYPES]
        if unknown:
            raise ValueError(
                f"方案 {sid} 的 requires_modules 含未知模块 {unknown}；"
                f"合法取值只有 {list(RECORD_TYPES)}（打错一个字母 ⇒ 这道门永远不生效）")
        bad = [t for t in spec.tools if not isinstance(t, str) or not t.strip()]
        if bad:
            raise ValueError(f"方案 {sid} 的 tools 里有空名字：{bad!r}")
        # 🆕 批 17：`default_args` 的两条自检（工具名存在 / 值类型相容）。
        _validate_default_args(sid, spec)


_validate_registry()


# ═══════════════════════════════════════════════════════════
#  三个纯函数（不查库、不读配置、不改状态）
# ═══════════════════════════════════════════════════════════
#
# 🔴 **"纯"是这里最重要的性质**：库读取在 `utils/agent_config_store`（启用态）
#    与 `utils/tenant_features`（模块开关），本模块只接收**已经取好的值**。
#    这样"装配期往 system 里拼什么"这件事可以在用例里**直接构造输入**来验证，
#    而不需要起一个库、造一个租户。

#: 给管理员看的原因码（`catalog` 的 `blocked_by`）。前端 `.vue` 把它们翻成人话。
#: 形状照 `mcp_ext/loader.py::BLOCKERS`：**字符串常量、逐条带注释、只此一份**。
BLOCKED_MODULE_OFF = "module_off"      # `requires_modules` 里有模块没开通
BLOCKED_TOOL_GONE = "tool_gone"        # 引用的工具本次一个都没装配 ⇒ 整条不挂载
BLOCKED_UNKNOWN_ID = "unknown_id"      # 库里存着一个注册表里没有的 id（方案被删了）
TOOL_NOT_MOUNTED = "tool_not_mounted"  # 单条工具本次没装配（方案照挂，那条不渲染）
#: 🆕 批 17：**两条已启用的方案**对**同一个工具**都声明了 `default_args`。
#: 处置：那个工具**一个值都不压**（⛔ 不是"先勾的赢" —— 谁赢都取决于存储顺序，
#: 而存储顺序不是任何人做过的决定），并把原因报到管理员那一面。
#: ⚠️ 写侧（`skills/catalog.validate_and_split`）会 400 拦住把它存进来；
#: 能走到这里只有一种情形：**发版给某条内置方案新加了默认值**，于是某个空间
#: 库里那份"当初合法"的勾选组合变成了冲突（写侧不会再跑一次）。
#: 这正是它必须在**读侧**也有话可说的理由。⛔ 别把它退化成"静默都不压"。
BLOCKED_ARG_CONFLICT = "arg_conflict"


def enabled_ids(block: dict | None) -> list[str]:
    """从一个空间的 `agent_config` 内层块里取出**它启用的方案 id**。

    🔴 **白名单**：注册表（`SCENARIOS`）里没有的 id 一律丢掉，且**不报错**。
    丢掉而不是报错，是因为这个函数的调用点里有一个**在用户提问的必经之路上**
    （挂载），那里抛异常 = 把"平台删了一条方案"变成"用户问不了问题"。
    对管理员可见的那一半在 `catalog()` 的 `BLOCKED_UNKNOWN_ID` —— **两边分工**
    （装配 fail-quiet / 管理面 fail-loud），与工具缺失是同一条纪律。

    ⚠️ 缺键 / 空值 / 形状不对（不是 list）⇒ `[]`，**与今天逐字节一致**。
    历史里这一列不存在的情况是**常态**（它就是本批新加的），不是异常。
    """
    raw = (block or {}).get("scenario_ids")
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[str] = []
    for v in raw:
        # ⚠️ `bool` 要显式拒：`True` 是 `int` 的子类，而 `isinstance(v, str)` 已经
        # 挡住了它 —— 这一句是写给"将来有人把判据放宽成 `isinstance(v, (str, int))`"
        # 的那个人的（同 `set_context_turns` 里那句）。
        if isinstance(v, bool) or not isinstance(v, str):
            continue
        v = v.strip()
        if v and v in SCENARIOS and v not in out:
            out.append(v)
    if len(out) > MAX_SCENARIO_IDS:
        # 路由层会 400 拦住越界的请求；走到这里说明是**绕过路由层**写进来的
        # （手改库 / 早期版本）。截断 + 记 warning：⛔ 不抛，理由同上。
        logger.warning(f"[agent] 空间启用的方案有 {len(out)} 条，超过上限 "
                       f"{MAX_SCENARIO_IDS}，只挂载前 {MAX_SCENARIO_IDS} 条（顺序照存储顺序）")
        out = out[:MAX_SCENARIO_IDS]
    return out


def _resolve(ids: list[str], available_tools: set[str], modules_on: set[str]):
    """把 id + 现场情况解析成 `(可挂载的, 被挡住的)` 两份结果。

    ⚠️ 私有：`mount_block`（要文本）与 `catalog`（要结构）**共用这一份判据** ——
    各写一次的话，"界面说能装、装配说不能"就会出现，而**两边都没有红灯**
    （同 `mcp_ext/loader.py::BLOCKERS` 头注释记的那条）。
    """
    mounted: list[tuple[ScenarioSpec, list[str], list[str]]] = []
    blocked: list[tuple[ScenarioSpec, list[str]]] = []
    for sid in ids:
        spec = SCENARIOS[sid]          # 调用方已经过 `enabled_ids` 的白名单
        here = [t for t in spec.tools if t in available_tools]
        gone = [t for t in spec.tools if t not in available_tools]
        reasons: list[str] = []
        if [m for m in spec.requires_modules if m not in modules_on]:
            reasons.append(BLOCKED_MODULE_OFF)
        # 🔴 **全部没装配 ⇒ 整条不挂载**（连指令都不进）。见模块 docstring 的 fail 策略。
        # ⚠️ `spec.tools` 为空 ⇒ 这个条件为假 ⇒ 不触发 —— "纯指令方案"恒可挂载。
        if spec.tools and not here:
            reasons.append(BLOCKED_TOOL_GONE)
        if reasons:
            blocked.append((spec, reasons))
        else:
            mounted.append((spec, here, gone))
    return mounted, blocked


def mount_block(block: dict | None, available_tools, modules_on) -> str:
    """拼要追加进那条 System message 的「方案」段落；**一条都挂不上时返回空串**。

    ⚠️ `available_tools` / `modules_on` 由调用方传**本次真实的值**
    （`tool_names` 与 `get_features()`），本函数**不自己去取** —— 见上面「纯函数」那段。

    🔴 返回空串这一条是**契约**：一个没启用任何方案的空间，拼出来的 system
    content 必须与加这个功能之前**逐字节一致**（否则等于给全平台每个空间
    都悄悄改了提示词，而那是本模块开头第 3 条不变式明令禁止的事）。
    ⚠️ 与 `_ROUND_NARRATION` 不同 —— 那个恒非空，所以"逐字节一致"这句话
    在它那里**已经不成立**了（那句话的墓志在 `loop.py` 的挂载点注释里）。
    """
    ids = enabled_ids(block)
    if not ids:
        return ""
    mounted, _ = _resolve(ids, set(available_tools), set(modules_on))
    if not mounted:
        return ""
    lines = ["", "## 本空间启用的方案", ""]
    for spec, here, gone in mounted:
        lines.append(f"### {spec.name}（v{spec.version}）")
        lines.append(spec.instruction)
        if spec.params:
            lines.append(f"参数提示：{spec.params}")
        if here:
            lines.append(f"（本方案主要用到：{'、'.join(here)}）")
        if gone:
            # 🔴 对模型**逐条点名**，而不是"少列一个"。少列的话指令里那句
            # "先用 X"仍然在，而模型会去调一个**没有绑进本次请求**的名字 ——
            # 它拿到的是一次工具报错，然后**换一条路把答案编出来**。
            # 先例：`_note_gone_tools`（恢复时如实告诉模型「这个工具现在没了」）。
            lines.append(f"⚠️ 本方案引用的 {'、'.join(gone)} 本次**不可用**，"
                         "⛔ 不要尝试调用它；这一步做不了就**如实告知用户**，"
                         "⛔ 不要用别的方式拼凑一个看起来合理的结果。")
        lines.append("")
    return "\n".join(lines)


def mounted_marks(block: dict | None, available_tools, modules_on) -> list[tuple[str, str]]:
    """本次**真正进了 system** 的那几条的 `(id, version)` —— 与 `mount_block` **逐字同源**。

    🔴 它与 `enabled_ids` 的差别，就是 `agent_turns.scenario_ids` / `skill_versions`
    这两列存在的全部理由：`enabled_ids` = 管理员**勾了**哪几条（**意图**），
    本函数 = 模型**看见了**哪几条（**事实**）。

    一条方案完全可能"勾了但没挂上"：它的 `requires_modules` 关着，或者它引用的工具
    本次**一个都没装配** ⇒ `_resolve` 把整条挡掉、连指令都不进（见模块 docstring 的 fail 策略）。
    拿意图去归因，会把"它**根本没生效**"记成"它生效了但没起作用"——
    对「这条方案好不好用」是**方向相反**的两个结论（一个该去查装配，一个该去改指令）。

    🔴 **id 与版本出自同一次 `_resolve`、同一个 spec 对象**（所以是**一个**函数返回两样）。
    ⛔ **别在调用点另外查一次"当前生效版本"**：那样"段落里写了 A 的 v2、记的却是 A 的 v3"
    在结构上变成可能，而表现是**静默的**（版本号对不上只能靠人去发现）。
    ⚠️ 历史：本函数之前是一对 `mounted_ids` / 版本各查一次的写法，2026-10-04 批 13
    合成一个 —— 拆回两个的代价就是上面那句话重新变成可能。

    ⚠️ 与 `mount_block` **共用同一个 `_resolve`**（⛔ 不是把判据重写一遍）：
    各写一份的话，"装配说挂了、归因说没挂"就会出现，而**两边都没有红灯**
    （同 `_resolve` 头注释记的那条纪律）。⇒ 要改判据就改 `_resolve`，这里不加过滤条件。

    ⚠️ 顺序 = `enabled_ids` 的去重保序 = `mount_block` 生成段落时的顺序（同一份 list）。
    两边若要比对，不必再排一次序。✅ 版本直接取自 `mount_block` 刚写下
    `### {name}（v{version}）` 的那一份 ⇒ 文本与版本**不可能对不上**。

    ⚠️ 一条都挂不上 ⇒ `[]`（**不是** `None`）：本函数只知道"这次挂了哪些"，
    "这个空间到底有没有配方案"是调用方的事 —— 归因列的三态由 `loop.py` 决定
    （`None` = 未知，见 `AgentTurn.scenario_ids`）。
    """
    ids = enabled_ids(block)
    if not ids:
        return []
    mounted, _ = _resolve(ids, set(available_tools), set(modules_on))
    return [(spec.id, spec.version) for spec, _here, _gone in mounted]


def _scan_forced(mounted) -> tuple[dict[str, dict], dict[str, dict[str, dict]]]:
    """把"挂上了哪几条"变成"要压哪些值"。返回 `(真正生效的, 冲突掉的)`。

    冲突那半的形状是 `{工具名: {方案 id: {参数: 值}}}` —— 带上**两边的值**是刻意的：
    配置期那条 400 的文案要能说出"是哪两条、抢的是哪个工具、两个值分别是什么"
    （设计稿 §4.3），而读侧要报到界面上的也是同一份东西。⛔ 别只回一个工具名，
    那样两边都得再去查一遍注册表。

    🔴 **冲突 ⇒ 那个工具一个值都不压，⛔ 不是"先勾的赢"**：谁赢取决于 `enabled_ids`
    的顺序（= 存储顺序），而存储顺序**不是任何人做过的决定**（同 `staged` 那条
    "别把互斥性藏进代码里"的纪律）。⇒ 压不了就如实说压不了。
    """
    forced: dict[str, dict] = {}
    owner: dict[str, str] = {}
    conflicts: dict[str, dict[str, dict]] = {}
    for spec, _here, _gone in mounted:
        for tool, vals in spec.default_args.items():
            if tool in owner and owner[tool] != spec.id:
                # 把**两边**都收进来（先声明的那个也要收，否则文案里少一个值）。
                seat = conflicts.setdefault(tool, {})
                seat.setdefault(owner[tool], forced.get(tool) or {})
                seat[spec.id] = vals
                continue
            owner[tool] = spec.id
            forced.setdefault(tool, {}).update(vals)
    for tool in conflicts:
        forced.pop(tool, None)
    return forced, conflicts


def _warn_conflicts(conflicts: dict[str, dict[str, dict]]) -> None:
    """冲突必须**响**（设计稿 §5-6：⛔ 不许静默降级成"都不压"）。

    ⚠️ 三处调用（挂载 / 恢复 / 目录）共用这一份，⛔ 别各写一句 ——
    措辞一漂，运维按日志搜就搜不全。
    """
    if conflicts:
        logger.warning("[agent] 方案之间抢同一个工具的参数，这些工具本次不压值："
                       f"{ {t: sorted(v) for t, v in conflicts.items()} }")


def resolve_forced_args(block: dict | None, available_tools,
                        modules_on) -> tuple[dict[str, dict], dict[str, dict[str, dict]]]:
    """本次**真正要强制压上**的参数，以及**因为冲突而压不了**的那些。

    返回值 `({工具名: {参数: 值}}, {工具名: {方案 id: {参数: 值}}})`。

    🔴 **与 `mount_block` / `mounted_marks` 共用同一个 `_resolve`** —— 这不是省事，
    是唯一正确的口径：并值必须**只对"真的挂上了"的那几条**做。用 `enabled_ids`
    （管理员**勾了**哪几条）去并的话，一条被模块门挡住的方案会**照样往工具里压值**
    （它连指令都没进 system）⇒ 表现是"模型不知道为什么要这么填，而它填不了别的"。
    同一份 `_resolve` 就是 `agent_turns.scenario_ids` 那一列判据的来源。

    ⚠️ 恢复路径**不走这里**（同 `_scenario_mount`：挂载点只在非恢复分支）。
    `loop.py` 在恢复时**另算一次**（设计稿 §4.2：这一批的语义是"按**当前**配置强制"，
    ⛔ 不从快照读旧值）。
    """
    ids = enabled_ids(block)
    if not ids:
        return {}, {}
    mounted, _ = _resolve(ids, set(available_tools), set(modules_on))
    forced, conflicts = _scan_forced(mounted)
    # 🔴 **必须响**：这几个工具的参数**压不上**了，而它正是这个功能存在的理由。
    # ⛔ 别静默 —— 那会**恰好在最需要"不许模型乱改"的那一刻**退回裸工具（设计稿 §5-6）。
    # 管理员那一面在 `catalog()` 的 `arg_conflicts`。
    _warn_conflicts(conflicts)
    return forced, conflicts


def arg_conflicts_of(ids: list[str]) -> dict[str, dict[str, dict]]:
    """一批**方案 id** 之间，抢了哪些工具的参数（🆕 批 17，给配置期的 400 用）。

    ⚠️ 与 `resolve_forced_args` 的冲突那半是**同一个 `_scan_forced`** ——
    ⛔ 别在写侧另写一遍判据：两处漂移的表现是"存的时候说没问题、挂载的时候不压值"，
    而两边都没有红灯（同 `_resolve` 头注释那条纪律）。

    ⚠️ 这里**不判"这次装配没装配那些工具"**（写侧也没有 `available_tools`）：
    配置期拦的是"两条方案的声明本身矛盾"，那与这个空间今天装了哪些工具无关
    —— 与它无关才是对的，否则一条冲突会在模块开关变化时**时有时无**。
    """
    return _scan_forced([(SCENARIOS[i], (), ()) for i in ids if i in SCENARIOS])[1]


def forced_args_of(ids: list[str]) -> dict[str, dict]:
    """一批**本次已经挂上了的**方案 id ⇒ 要压的参数。🆕 批 17，**恢复路径专用**。

    ## 🔴 它按的是哪一面的"当前"

    值来自 `SCENARIOS` 里**平台当前**的声明（代码常量，发版即生效），
    ⛔ **不是**从快照里读回来的那份"当时压了什么" —— 设计稿 §4.2 禁的正是后者。

    ⚠️ 而 `ids` 恰恰相反：它来自**快照**。恢复出来的那一轮，system 整份来自快照
    （模型看见的还是"本空间启用了方案 A"），所以压的值也必须按 A 算 ——
    ⛔ 不是按管理员**现在**勾的那几条算。
    🔴 这不是本函数的自由选择，是本仓一条既有的、有明文的不变式：
    `loop.py::_scenario_mount` 的"改开关注定**不影响在途任务**"，钉它的是
    `tests/test_agent_scenario_attribution.py::test_恢复时用的是旧值而不是当前配置`
    （那条用例同时钉着"恢复路径一次都不许去碰配置"）。
    违反它的表现是**两套规矩同时生效**：模型被 A 的指令驱动、工具却被 B 的默认值绑着。

    ⚠️ 因此它与 `resolve_forced_args` **是两个函数**，⛔ 别参数化成一个：
    两者回答的是不同的问题 —— 那边问"**现在**该挂谁、该压什么"（读配置），
    这边问"**快照里说**当时挂了谁、那些方案**今天**要压什么"（不读配置）。
    """
    forced, conflicts = _scan_forced(
        [(SCENARIOS[i], (), ()) for i in ids if i in SCENARIOS])
    _warn_conflicts(conflicts)
    return forced


def catalog(block: dict | None, available_tools, modules_on) -> dict:
    """给**管理员**看的目录。返回 `{"scenario_ids", "unknown_ids", "items"}`。

    与 `mount_block` 的**唯一**差别是"给谁看"：同一个 `_resolve`，
    这里把挡住的理由**说出来**（`blocked_by`），那里只是不挂载。

    - `scenario_ids`：本空间**存着**的 id（白名单过滤后、截断后）—— 界面拿它渲染勾选。
    - `unknown_ids`：存着但**注册表里没有**的（平台删过这条方案）。
      🔴 必须单独回吐：不吐的话界面会显示"勾了 3 条、列表里只有 2 条"，
      而用户没有任何办法知道第 3 条去哪了（也清不掉它）。
    - `items`：注册表里的**每一条**（不只启用过的）—— 界面要能勾上没启用的。
    """
    have = set(available_tools)
    mods = set(modules_on)
    chosen = enabled_ids(block)
    raw = (block or {}).get("scenario_ids")
    unknown = [v.strip() for v in (raw if isinstance(raw, (list, tuple)) else [])
               if isinstance(v, str) and not isinstance(v, bool)
               and v.strip() and v.strip() not in SCENARIOS]
    unknown = list(dict.fromkeys(unknown))

    # 🆕 批 17：读侧的冲突**不是**靠 `blocked_by` 报出去的 —— 理由是那句话的语义：
    # 前端拿 `usable = not blocked_by` 画"这一条不会被挂载"的灰字，而冲突**不影响挂载**
    # （指令照进 system，只是那个工具的参数压不上）⇒ 塞进 `blocked_by` 等于说一句假话。
    # ⇒ 单开一个 `arg_conflicts`（结构化、带两边的值），纪律照 `blocked_by` 那一套。
    _, _arg_conflicts = resolve_forced_args(block, have, mods)

    items: list[dict] = []
    for sid, spec in SCENARIOS.items():
        reasons: list[str] = []
        if [m for m in spec.requires_modules if m not in mods]:
            reasons.append(BLOCKED_MODULE_OFF)
        tools = [{"name": t,
                  "available": t in have,
                  "blocked_by": None if t in have else TOOL_NOT_MOUNTED}
                 for t in spec.tools]
        if spec.tools and not any(t["available"] for t in tools):
            reasons.append(BLOCKED_TOOL_GONE)
        items.append({
            "id": sid,
            "name": spec.name,
            "description": spec.description,
            "version": spec.version,
            "enabled": sid in chosen,
            # 启用了几条里**这一条**会不会真进 system —— 界面据此画灰字。
            "usable": not reasons,
            "blocked_by": reasons,
            "requires_modules": list(spec.requires_modules),
            "params": spec.params,
            # 🆕 批 17：这条方案会**强制**压给工具的值（管理员看得见才谈得上"知情"）。
            "default_args": {t: dict(v) for t, v in spec.default_args.items()},
            # 🆕 批 17：**本空间的**勾选里，这条方案与别人抢了哪些工具。
            # ⚠️ 空列表是常态（平台今天两条内置方案不抢任何工具）。
            "arg_conflicts": [
                {"tool": t, "with": [i for i in seat if i != sid], "values": dict(seat)}
                for t, seat in _arg_conflicts.items() if sid in seat
            ],
            "tools": tools,
        })
    return {
        "scenario_ids": chosen,
        "unknown_ids": unknown,
        "max_ids": MAX_SCENARIO_IDS,
        "items": items,
    }
