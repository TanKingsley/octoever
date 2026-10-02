"""「流程」（`flow`）—— 平台级声明的**有序步骤** + 步骤之间允许的分支与失败策略。

📐 设计稿 ⇒ `docs/agent-flows-design.md`（批 8）。

## 这是什么，不是什么

一条**流程** = 一串有序的**步骤**，运行时由 `loop.py` 里一个**轮间驱动点**逐步推着走。
它只做一件事：**在轮与轮之间，把「当前这一步该干什么」追加进 system 提示词**。

- ⛔ **不是工作流引擎**：没有 DAG、没有并行、没有变量与表达式求值。步骤是**线性**的。
- ⛔ **不是钩子**：它**不拦截、不改写**任何调用 —— 它只**追加一句话**。
- ⛔ **不是「方案」的替代**：方案（`scenario`）是**叠加的提示层**，流程是**互斥的步骤序列**。

## 🔴 为什么**不**建在运行期钩子上（批 7 那层已因此撤下）

批 8 的原始表述是「必须先有钩子，否则表达不了『若 A 则 B』」。**对着代码核完，这句不成立**：
v1 钩子四点里**只有 `before_tool` 有能动性**（返回 `str` = 拒绝），
`before_llm` / `after_llm` / `after_tool` 的返回值**一律被忽略** ⇒ 表达不了「若 A 则 B」。

而给钩子加**改写**能力会同时打穿**三处静默失效面**：

| 改写什么 | 打穿什么 | 为什么会**静默** |
|---|---|---|
| `args` | **HITL 的 TOCTOU** —— 弹窗给人看的那份 args 已写进 `row` | 用户批准的是 A，执行的是 B |
| `messages` | 上下文裁剪 + 快照对齐 | 快照里的与恢复后模型看见的不是同一份 |
| 结果文本 | **不可信块标记** | 外部内容被改写后，`_wrap_untrusted` 的标记**在说谎** |

🔴 **关键发现**：循环里**早有**轮间注入 system 的先例 —— `_note_gone_tools`
（`loop.py:1086`）与 `:1210` 都在跑动中 `messages[0] = SystemMessage(content=... + 追加)`。
⇒ 本层与它**逐字同构**，三处静默面**一个都不碰**。

## 🔴 与「方案」的三处**刻意不同**

| 维度 | 方案 `scenario` | 流程 `flow` |
|---|---|---|
| 基数 | **可叠加**（最多 `MAX_SCENARIO_IDS = 3`） | 🔴 **互斥，单选** |
| 存储 | `agent_config["scenario_ids"]`（列表） | `agent_config["flow_id"]`（**单个字符串**） |
| 缺键 | = **未启用** | = **未启用**（✅ 这一条**相同**） |

⚠️ **为什么互斥**：两条流程会**抢同一轮** —— "下一步做 A"与"下一步做 B"同时进 system，
模型只能听一条（system 里越靠后越像"最新的要求"），而**没有任何红灯**。
⇒ ⛔ 别为了将来"支持多条"就把它存成列表：那等于把互斥性**藏进代码里**。

⚠️ **缺键=未启用**这一条与方案相同、与「按租户能力门控三大模块」**相反**，不是笔误：
注入的是**指令文本**，自动发版注入 = **静默改变模型行为**（用户会看到"我什么都没改，
它突然按另一套规矩干活"）。详见 `prompt.py` 第 3 条不变式。

## 🔴 三条不变式（改这个文件之前先读）

1. **工具只引用已存在的名字**（内置裸名 / `mcp__<服务id>__<包id>`），⛔ **绝不新声明工具**。
2. **工具集不收窄**。挂上一条流程**不会**让别的工具消失。
3. **声明在代码里**（下面那个 `FLOWS` 常量）：⛔ 不从库读、不从远端拉、**不执行任何字符串**。
   这段文本要进**系统提示词**，一旦能被求值，它就从"一段指令"变成了"一个可执行体"。
   ⇒ 加一条流程 = 一次发版。这是**故意**的摩擦。

## 🔴 恢复路径不经过首步注入点

首步在 `run_agent` 的**非恢复**分支拼一次（那行 `messages = [SystemMessage(...)]`）。
恢复的任务 `messages` **整份来自快照** ⇒ **改开关不影响在途任务**
（副作用：关掉一条流程后，在途任务恢复出来的那几轮里它**还在**；如实记着，⛔ 别当 bug 修）。

⚠️ **但驱动点不经快照绕过** —— 它每轮都跑。⇒ 因此流程状态里必须记
`injected`（已经注入过哪几步），否则**恢复后会把同一步的指令再追加一遍**（重复）。
那是本层唯一一处"看起来能跑、实际是在重复"的坑。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from ...cost.store import RECORD_TYPES
from .spec import _ID_RE, _VERSION_RE, DRIVE_STAGED, SOURCE_PLATFORM

logger = logging.getLogger(__name__)

#: 一条流程最多几步。
#:
#: 🔴 这是**提示词闸**：每一步的指令都追加进 `messages[0]` 且**永不回收** ⇒
#: 轮数与步数相乘就是"这次请求最终有多长"。与 `MAX_SCENARIO_IDS` 同一条纪律。
#:
#: ⚠️ **它与租户的 `agent_max_iters` 耦合**：步数**超过**轮数预算 ⇒ 流程走不到最后一步，
#: 表现为"任务做了一半就没了"。
#: 🔴 这里取 5 是**相对默认预算（15）**留的余量 —— ⛔ **不是**"任何允许的 `max_iters`
#: 下都走得完"：下限 `MIN_AGENT_ITERS = 1`，租户完全可以把预算调到比步数还小。
#: **别把这句话当成对租户配置的保证。** 保证它的**不是这个数**，是下面那道闸。
#:
#: ✅ **装配期闸门已落地**（2026-10-02）：`_resolve` 拿**租户本次真正的** `max_iters`
#: 与 `len(spec.steps)` 比一次，不够就**整条不挂载** + 给管理员一个
#: `budget_too_small`（照 `requires_modules` 那条的做法）。详见 `_resolve`。
#: ⛔ 别因为"反正有闸门了"就把这个数调大 —— 它管的是**提示词长度**（每步一段指令
#: 进 `messages[0]` 且不回收），与轮数预算是**两件事**。
MAX_FLOW_STEPS = 5

#: 单步 `instruction` 的字符上限。超了**直接报错**，⛔ 不截断 ——
#: 截断掉的一半可能是"必须先确认口径"这种前置条件，截断后剩下的仍通顺，
#: 而模型会**照残缺的那半执行**（同 `prompt.MAX_INSTRUCTION_CHARS`）。
MAX_STEP_CHARS = 400

#: 全流程指令总量闸（各步 `instruction` 之和）。
MAX_FLOW_CHARS = 2000

# 🔴 `_ID_RE` / `_VERSION_RE` 已搬到 `skills/spec.py`（两种驱动模式**共用一份**，
#    从上面 `from .spec import ...` 进来）。⛔ 别在这里再写一遍 —— 写两遍的
#    失效形态是"改了一处、另一处**静默**不生效"，而两处看起来一模一样。
#    ⚠️ 下面这个 `_STEP_ID_RE` **是本模块特有的**（步骤 id，另一种实体）：
#    它与 `_ID_RE` 今天同形，但它们是**两条不同的规则**，别顺手合并。

#: 步骤 id 的形状（与流程 id 同形：窄字符集）。
_STEP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")

#: `on_fail` 的取值域 —— v1 只有两档（`docs/agent-flows-design.md` §6.2）。
#:
#: 🔴 **⛔ 没有 `retry`**：重试的**全部难点**在"什么时候该放弃"（熔断），
#: 那是批 10（工具级重试 + 循环级熔断）的事。在这里先实现一遍 = 批 10 落地时
#: **两处重试语义打架**，而它们对同一个失败会给出不同的结论。
ON_FAIL_STOP = "stop"   # 停在这一步，如实告诉用户"这一步没做成"，就此不再往下推
ON_FAIL_SKIP = "skip"   # 跳过这一步，直接进下一步
ON_FAIL_VALUES = (ON_FAIL_STOP, ON_FAIL_SKIP)

#: 谓词的取值域 —— **窄到可判定**（设计稿 §6.1）。
#:
#: 🔴 **⛔ 不许自然语言条件**（"如果结果看起来不对"）：那是**不可判定**的，
#: 而它的失效形态是**静默**的 —— 模型自己判断"算不算不对"，于是同一条流程
#: 在不同任务里走**不同的路**，复盘时看不出是流程设计的问题还是模型的问题。
PRED_TOOL_OK = "tool_ok"           # 该工具**最近一次**调用成功
PRED_TOOL_FAILED = "tool_failed"   # 该工具**尝试过**，且最近一次没成功
PRED_TOOL_CALLED = "tool_called"   # 该工具**尝试过**（不论成败）
PRED_ALWAYS = "always"             # 恒真（= 无条件跳转）
PRED_KINDS = (PRED_TOOL_OK, PRED_TOOL_FAILED, PRED_TOOL_CALLED, PRED_ALWAYS)


@dataclass(frozen=True)
class Predicate:
    """一条分支条件：**命中就跳到 `to` 那一步**。冻结。

    ⚠️ `to` 是**步 id**（不是下标）—— 声明里写下标的话，中间插一步就会
    把**所有**分支静默指错地方，而那是"流程按另一条路走"，**没有红灯**。

    ⚠️ `kind == always` 时 `tool` 必须为空（声明期校验），表示"跳步"这件事本身。
    """
    kind: str
    to: str
    tool: str = ""


@dataclass(frozen=True)
class StepSpec:
    """一步。**冻结**：注册表是常量，运行期不改。

    ⚠️ 新字段一律追加在**最后**（照 `registry.ToolSpec` / `prompt.ScenarioSpec`
    同一条纪律：位置传参并非不可能，插在中间会让某个调用方静默错位）。
    """

    id: str
    #: 给**模型**看的那句话（会逐字进 system）。
    instruction: str
    #: 这一步引用到的**已有**工具名。**空元组 = 纯指令步**（合法形态，不是残缺）——
    #: "先跟用户确认口径再取数"这种步骤本来就没有工具，它一轮即过。
    tools: tuple[str, ...] = ()
    #: 给**管理员**看的一句话（界面用）。⛔ 不进 system。
    summary: str = ""
    #: 🆕 8b：本步**做成了**之后去哪儿。有序，**第一条命中者胜**；
    #: 都不中 ⇒ 顺序下一步（= `step + 1`，也就是 8a 的行为）。
    next_if: tuple[Predicate, ...] = ()
    #: 🆕 8b：本步**没做成**之后怎么办（`ON_FAIL_*` 两档）。
    #: ⚠️ 默认 `stop`（**不是** skip）：失败后"接着往下走"等于把缺了数据的一步
    #: 当成功继续，而下游步骤会拿着不存在的输入硬做 —— 静默。
    on_fail: str = ON_FAIL_STOP


@dataclass(frozen=True)
class FlowSpec:
    """一条流程的平台级声明。**冻结**。"""

    id: str
    name: str
    description: str
    steps: tuple[StepSpec, ...]
    version: str = "1.0.0"
    #: 这条流程依赖的**业务模块**（取值域 = `cost.store.RECORD_TYPES`）。
    #: 模块关着 ⇒ 整条不挂载（同 `prompt.ScenarioSpec.requires_modules`）。
    requires_modules: tuple[str, ...] = ()

    # ── 技能层公共面（`skills/spec.py`，S2 引入） ──────────────
    #: 🔴 **无注解 ⇒ 不是 dataclass 字段**：不进构造器、不动上面那张字段表。
    #: 读取口只有 `spec.drive_mode_of()`，⛔ 别直接摸这个属性。
    drive_mode = DRIVE_STAGED
    #: 谁写的这条技能。本模块 = 代码里声明的内置来源。
    source = SOURCE_PLATFORM


# ═══════════════════════════════════════════════════════════
#  注册表（平台级声明 —— 加一条流程 = 一次发版）
# ═══════════════════════════════════════════════════════════
#
# ⚠️ 加一条之前先读本模块开头的「三条不变式」。
# ⚠️ 下面的 `instruction` 会**逐字**进模型看到的系统提示词 ——
#    它是给**模型**看的操作规矩，不是给**人**看的界面文案（界面文案在 `summary`）。

FLOWS: dict[str, FlowSpec] = {
    f.id: f
    for f in (
        FlowSpec(
            id="data_qa_steps",
            name="数据问答三步走",
            description="把「先看结构 → 再取数 → 再复核口径」定成有序步骤，逐步推着走。",
            requires_modules=("nl2sql",),
            steps=(
                StepSpec(
                    id="inspect",
                    summary="先确认表结构，⛔ 不凭列名猜业务含义",
                    tools=("schema_describe",),
                    # 🔴 这是出厂注册表里**唯一**在走的 `next_if`：拿不到表结构就**别去取数**
                    # （第 2 步写的 SQL 必然是按列名猜的），直接跳到末步如实作答。
                    # ⚠️ 目标**只能是已存在的步 id**（没有"结束流程"哨兵）⇒ 跳到末步就等价于收尾。
                    # ⛔ 别删它留个"只有用例走得到"的分支 —— 那等于发了一版没人走的路。
                    next_if=(Predicate(PRED_TOOL_FAILED, to="review", tool="schema_describe"),),
                    instruction=(
                        "看结构：这一步**只做一件事**，用 `schema_describe` 确认相关表的列名与含义。"
                        "⛔ 不要在这一步就写 SQL、也不要用 `sql_query`。"
                        "表结构确认清楚之后，平台会给你下一步的指示。"
                    ),
                ),
                StepSpec(
                    id="query",
                    summary="按已确认的列名取数",
                    tools=("sql_query",),
                    instruction=(
                        "取数：上一步已经确认过表结构。现在用 `sql_query` 取数：只写**单条 SELECT**。"
                        "列名一律用上一步**实际看到**的那些，⛔ 不要凭印象拼。"
                        "取不到就如实说取不到（表不存在 / 权限不足 / 结果为空）。"
                    ),
                ),
                StepSpec(
                    id="review",
                    summary="把口径写进结论、数字用表格给",
                    tools=(),
                    instruction=(
                        "复核口径并作答：**不要再调用任何工具**。把结论写出来，"
                        "并且必须带上三件事：\n"
                        "1. 这个数字覆盖的**时间范围**与**过滤条件**；\n"
                        "2. **分母**是什么；\n"
                        "3. 数字用**表格**给，⛔ 不要只写一句话结论。\n"
                        "如果问题里没给时间范围，明确写出你用了哪个范围，并问用户要不要换。\n"
                        "⚠️ 如果你是被**直接送到这一步**的（上一步没做成，取数没跑），"
                        "那就如实说明是哪一步没做成、因此这次给不出可信的取数结果，"
                        "并说明可以怎么排查（例如换一个数据源，或补上库名/表名）。"
                        "⛔ 不要凭列名猜业务含义硬写 SQL，也**不要编一个看起来合理的数字**。"
                    ),
                ),
            ),
        ),
    )
}


def _validate_registry() -> None:
    """声明期自检，**在 import 时跑**。

    🔴 放进 import 而不是每次挂载：这些错**全是静态的**（写错的模块名、超长的指令、
    重复的 id、越界的步数），每次挂载查一遍等于把"发版前就能发现"推迟到
    "用户提问时才在日志里出现一行 warning"。放在这里 ⇒ **起服务 / 收用例时当场炸**。

    ⛔ 别把任何一条改成 `logger.warning`：上面每一条的失效形态都是**静默的**。
    """
    for fid, spec in FLOWS.items():
        if not _ID_RE.match(fid):
            raise ValueError(f"流程 id 不合形状（要 ^[a-z][a-z0-9_]*$，<=48 字符）：{fid!r}")
        if not _VERSION_RE.match(spec.version):
            raise ValueError(f"流程 {fid} 的 version 不合形状（要 1.0.0 这样）：{spec.version!r}")
        if not spec.steps:
            raise ValueError(f"流程 {fid} 一步都没有 —— 空流程是**不可挂载**的形态")
        if len(spec.steps) > MAX_FLOW_STEPS:
            raise ValueError(
                f"流程 {fid} 有 {len(spec.steps)} 步，超过上限 {MAX_FLOW_STEPS}"
                "（步数超过轮数预算 ⇒ 流程永远走不完，而它表现为「任务做了一半就没了」，"
                "⛔ 没有任何红灯。别调这个上限来让它过，改短流程）")
        seen: set[str] = set()
        step_ids = [s.id for s in spec.steps]
        for i, st in enumerate(spec.steps):
            if not _STEP_ID_RE.match(st.id):
                raise ValueError(f"流程 {fid} 的步骤 id 不合形状：{st.id!r}")
            if st.id in seen:
                raise ValueError(f"流程 {fid} 的步骤 id 重复：{st.id!r}")
            seen.add(st.id)
            # 🆕 8b：失败策略与分支谓词 —— 全是**静态**错，⛔ 别留给运行期
            # （越界的 `to` 在运行期的表现是"流程卡住不动"，没有任何红灯）。
            if st.on_fail not in ON_FAIL_VALUES:
                raise ValueError(
                    f"流程 {fid} 的步骤 {st.id} 的 on_fail={st.on_fail!r} 不认识，"
                    f"合法取值只有 {list(ON_FAIL_VALUES)}")
            for p in st.next_if:
                if p.kind not in PRED_KINDS:
                    raise ValueError(
                        f"流程 {fid} 的步骤 {st.id} 的谓词 kind={p.kind!r} 不认识，"
                        f"合法取值只有 {list(PRED_KINDS)}（⛔ 自然语言条件不可判定）")
                if p.kind == PRED_ALWAYS:
                    if p.tool:
                        raise ValueError(
                            f"流程 {fid} 的步骤 {st.id} 的 always 谓词带了工具名 "
                            f"{p.tool!r}（always 表示无条件跳转，不该引用任何工具）")
                elif not p.tool.strip():
                    raise ValueError(
                        f"流程 {fid} 的步骤 {st.id} 的 {p.kind} 谓词没有工具名")
                if p.to not in step_ids:
                    raise ValueError(
                        f"流程 {fid} 的步骤 {st.id} 的分支指向不存在的步骤 {p.to!r}；"
                        f"本流程只有 {step_ids}")
                if step_ids.index(p.to) <= i:
                    # 🔴 **只能向前**：回跳 = 同一段指令反复注入，而 system **不回滚**
                    # ⇒ 提示词无界增长 + 流程绕圈，而表现只是"这次答得慢"。
                    raise ValueError(
                        f"流程 {fid} 的步骤 {st.id} 的分支回跳到 {p.to!r}；"
                        "⛔ 只允许向前跳（回跳 = 指令反复注入且 system 不回滚）")
            if not st.instruction.strip():
                raise ValueError(f"流程 {fid} 的步骤 {st.id} 没有 instruction（空步骤是噪音）")
            if len(st.instruction) > MAX_STEP_CHARS:
                raise ValueError(
                    f"流程 {fid} 的步骤 {st.id} 的 instruction 有 {len(st.instruction)} 字符，"
                    f"超过上限 {MAX_STEP_CHARS}（⛔ 别调上限，改短 —— 每轮模型调用都带它）")
            bad = [t for t in st.tools if not isinstance(t, str) or not t.strip()]
            if bad:
                raise ValueError(f"流程 {fid} 的步骤 {st.id} 的工具名里有空白项：{bad!r}")
        total = sum(len(st.instruction) for st in spec.steps)
        if total > MAX_FLOW_CHARS:
            raise ValueError(
                f"流程 {fid} 的全部指令合计 {total} 字符，超过上限 {MAX_FLOW_CHARS}")
        unknown = [m for m in spec.requires_modules if m not in RECORD_TYPES]
        if unknown:
            raise ValueError(
                f"流程 {fid} 的 requires_modules 含未知模块 {unknown}；"
                f"合法取值只有 {list(RECORD_TYPES)}（打错一个字母 ⇒ 这道门永远不生效）")


_validate_registry()


# ═══════════════════════════════════════════════════════════
#  纯函数（不查库、不读配置、不改状态）
# ═══════════════════════════════════════════════════════════
#
# 🔴 **"纯"是这里最重要的性质**：库读取在 `utils/agent_config_store`（启用态）
#    与 `utils/tenant_features`（模块开关），本模块只接收**已经取好的值**。
#    这样"每轮往 system 里追加什么"可以在用例里**直接构造输入**来验证，
#    而不需要起一个库、造一个租户。

BLOCKED_MODULE_OFF = "module_off"   # `requires_modules` 里有模块没开通
BLOCKED_UNKNOWN_ID = "unknown_id"   # 库里存着一个注册表里没有的 id（流程被删了）
TOOL_NOT_MOUNTED = "tool_not_mounted"  # 单条工具本次没装配（流程照挂，那条不渲染）
#: 🆕 2026-10-02：本空间**轮次预算**比这条流程的步数还少 ⇒ 整条不挂载。
#: 🔴 为什么不是"照挂、走到哪算哪"：步数 > 预算时**流程在结构上就走不完**，
#: 而它的表现是「任务做了一半就没了」—— 用户以为模型偷懒，管理员以为流程没生效，
#: **两边都没有红灯**。挂上一段注定走不完的指令 = 用一个看不见的失败换一次看着正常的问答。
BLOCKED_BUDGET_TOO_SMALL = "budget_too_small"


def enabled_flow(block: dict | None) -> str | None:
    """从一个空间的 `agent_config` 内层块里取出它启用的**那一条**流程 id。

    🔴 **白名单 + 单选**：注册表（`FLOWS`）里没有的 id 一律丢掉，且**不报错**
    （调用点在用户提问的必经之路上，抛异常 = 把"平台删了一条流程"变成"用户问不了问题"）。
    对管理员可见的那一半在 `catalog()` 的 `BLOCKED_UNKNOWN_ID` —— **两边分工**。

    ⚠️ 缺键 / 空值 / 形状不对（不是 str）⇒ `None`，**与今天逐字节一致**。
    ⚠️ **⛔ 不接受 list**：存成列表就是悄悄支持了"多条流程"，而那会让两条流程抢同一轮
    且**没有任何红灯**（见模块 docstring）。见到列表一律按**未启用**处理 ——
    fail-closed 在这里是对的：猜"用第一条"就是替用户选了一个他没选的规矩。
    """
    raw = (block or {}).get("flow_id")
    # ⚠️ `bool` 要显式拒：`True` 是 `int` 的子类（同 `prompt.enabled_ids` 那句）。
    if isinstance(raw, bool) or not isinstance(raw, str):
        return None
    v = raw.strip()
    return v if v and v in FLOWS else None


def _resolve(flow_id: str | None, available_tools, modules_on, max_iters):
    """把 id + 现场情况解析成 `(可挂载的 spec | None, 原因码列表)`。

    ⚠️ 私有：`step_block`（要文本）与 `catalog`（要结构）**共用这一份判据** ——
    各写一次的话，"界面说能装、装配说不能"就会出现，而**两边都没有红灯**
    （同 `prompt._resolve` 头注释记的那条纪律）。

    🔴 `max_iters` = **本租户本次真正会用的轮次上限**（`loop._effective_budget` 的
    第一个返回值 —— 与 `for i in range(start_iter, max_iters)` 用的是**同一个数**）。
    ⛔ 别在这里自己去读配置：那会造出第二份判据，而"界面按 A 判、循环按 B 跑"的
    失效形态是**流程少挂/多挂一条而两边都不报错**。

    🔴 **判据是"步数 > 轮数预算 ⇒ 整条不挂载"**，不是"走到哪算哪"：
    挂上一段在结构上走不完的指令，等于把「这次做不完」藏进一次**看起来正常**的问答里
    （用户以为模型偷懒，管理员以为流程没生效）。与 `requires_modules` 同一档 ——
    挡在**挂载**这一层，理由是那句"用它也没用"。

    ⚠️ `max_iters=None`（**未知**）⇒ **不挡**（fail-open，照今天的样子挂）。
    方向与下面模块那条**刻意相反**，理由与 `mount_block` / `_scenario_mount` 完全一致：
    挡掉 = **不给模型**那段指令，猜错方向就是让一个配了流程的空间**悄悄退回没有流程**。
    宁可挂上去走不完（用户看得见"做到一半"），也不要静默地少一套规矩。
    ⚠️ 实践中 `None` 几乎到不了：`_effective_budget` 读不到租户配置时回落平台默认，
    它自己就 fail-open（见那个函数的 docstring）⇒ 调用方拿到的一律是 int。
    """
    if flow_id is None:
        return None, []
    spec = FLOWS.get(flow_id)
    if spec is None:
        return None, [BLOCKED_UNKNOWN_ID]
    if [m for m in spec.requires_modules if m not in set(modules_on)]:
        return None, [BLOCKED_MODULE_OFF]
    # 🔴 顺序在模块那条**之后**：两条同时命中时，"模块没开通"更根本、也更可操作
    # （开通模块 ⇒ 它就自动可用了；预算那条还得管理员自己权衡流程长短）。
    if max_iters is not None and len(spec.steps) > max_iters:
        return None, [BLOCKED_BUDGET_TOO_SMALL]
    return spec, []


def _step_lines(spec: FlowSpec, idx: int, available: set[str]) -> list[str]:
    """拼**某一步**的那一段（含本步缺工具的如实点名）。

    🔴 缺工具要**逐条点名**，而不是"少列一个"。少列的话，指令里那句"用 X"仍然在，
    而模型会去调一个**没有绑进本次请求**的名字 —— 它拿到的是一次工具报错，
    然后**换一条路把答案编出来**。先例：`_note_gone_tools`。

    🔴 **步骤编号只由这里给出**，⛔ 别写回 `instruction` 里（那里曾经写着
    "【第 1 步 / 共 3 步：…】"）：编号一进正文就得**手抄**，加一步 / 改顺序 / 插分支
    忘了同步，模型看到的就是**自相矛盾的编号**，而**没有任何红灯**。
    """
    st = spec.steps[idx]
    lines = [f"【第 {idx + 1} 步 / 共 {len(spec.steps)} 步】", st.instruction]
    if st.tools:
        here = [t for t in st.tools if t in available]
        gone = [t for t in st.tools if t not in available]
        if here:
            lines.append(f"（这一步主要用到：{'、'.join(here)}）")
        if gone:
            lines.append(
                f"⚠️ 这一步引用的 {'、'.join(gone)} 本次**不可用**，⛔ 不要尝试调用它；"
                "这一步做不了就**如实告知用户**，⛔ 不要用别的方式拼凑一个看起来合理的结果。")
    return lines


def step_block(spec: FlowSpec, idx: int, available_tools) -> str:
    """拼**第 idx 步**要追加进 `messages[0]` 的那段文本（带换行前缀）。

    ⚠️ `idx` 越界 ⇒ 空串（调用方算错了不应让整轮崩掉；末步走完之后本来就没有下一步）。
    ⚠️ `available_tools` 由调用方传**本次真实的值**（`tool_names`），本函数不自己去取。
    """
    if not 0 <= idx < len(spec.steps):
        return ""
    return "\n" + "\n".join(_step_lines(spec, idx, set(available_tools))) + "\n"


def mounted(block: dict | None, available_tools, modules_on,
            max_iters) -> FlowSpec | None:
    """**这次真的挂上了哪一份流程**（没挂 / 挂不上 ⇒ `None`）。

    🔴 存在的唯一理由：`enabled_flow()`（**库里写了什么**）与 `mount_block()`（**这次实际
    渲染了没有**）在一条情形上**不一致** —— 流程的 `requires_modules` 里有模块没开通时，
    前者给出 id、后者返回空串。调用方若拿 `enabled_flow` 的结果去建运行态，就会出现
    「`injected=[0]` 说第 0 步注过了、system 里其实一个字都没有」，随后驱动点**直接从
    第 1 步开始追加** —— 整个流程少了第一步，而且**没有任何地方报错**。
    ⇒ **判据只此一处**：文本（`mount_block`）与运行态（本函数）必须共用它。

    ⚠️ `max_iters` 是 `_resolve` 的第 4 个入参（租户本次的轮次上限），
    形状与坑写在那个函数的 docstring 里；本函数只**透传**，⛔ 不在此处另判一次。
    """
    spec, _reasons = _resolve(enabled_flow(block), available_tools, modules_on, max_iters)
    return spec


def mount_block(block: dict | None, available_tools, modules_on, max_iters) -> str:
    """拼首步要追加进那条 System message 的段落；**没启用 / 挂不上时返回空串**。

    🔴 返回空串是**契约**：一个没启用流程的空间，拼出来的 system content 必须与
    加这个功能之前**逐字节一致**（同 `prompt.mount_block` 那条，理由逐字相同）。
    """
    spec = mounted(block, available_tools, modules_on, max_iters)
    if spec is None:
        return ""
    # 🔴 "不一定是紧邻的下一号"这句是**必须的**（8b 起）：流程有分支，
    # 平台可能在第 1 步之后直接给你第 3 步。⛔ 别写回"⛔ 不要跳步" ——
    # 那句话和分支**直接矛盾**，模型会以为第 2 步的指示丢了而**自己去补做它**。
    lines = [
        "",
        f"## 本空间启用的流程：{spec.name}（v{spec.version}）",
        (
            "下面是一条**有序**流程。平台会在你走完一步之后把下一步的指示给你；"
            "因为流程里可能有分支，**给你的下一步不一定是紧邻的下一号**，"
            "以平台给出那一步的编号为准。"
        ),
        "",
    ]
    lines.extend(_step_lines(spec, 0, set(available_tools)))
    lines.append("")
    return "\n".join(lines)


def verdict(spec: FlowSpec, step: int, outcomes: dict) -> str:
    """本步**现在**算什么：`"ok"` / `"failed"` / `"pending"`（还轮不到下结论）。

    🔴 **"失败"的判据是"声明的工具全都试过了、一个都没成"** —— ⛔ 不是"试过一次失败"。
    后者会在模型**正要改一次 SQL 再试**的时候抢先放弃（同一轮里它只试了第一次），
    而现象是"流程有时走到第三步、有时走到第二步"，看不出原因。

    ⚠️ `outcomes` 的键是工具名、值是**最近一次**是否成功（由调用方从 `steps` 里
    按 `state == done` 过滤后归一 —— 本模块不认 `steps` 的行形状，保持纯函数）。
    ⚠️ **纯指令步**（`tools` 为空）恒 `"ok"` —— 它没有"等模型动手"这回事。
    """
    if step < 0 or step >= len(spec.steps):
        return "pending"
    st = spec.steps[step]
    if not st.tools:
        return "ok"
    if any(outcomes.get(t) for t in st.tools):
        return "ok"
    if all(t in outcomes for t in st.tools):
        return "failed"
    return "pending"


def _pred_hit(p: Predicate, outcomes: dict) -> bool:
    """这条谓词命中了吗。取值域**窄到可判定**（见 `PRED_*` 那组常量）。"""
    if p.kind == PRED_ALWAYS:
        return True
    if p.kind == PRED_TOOL_CALLED:
        return p.tool in outcomes
    if p.kind == PRED_TOOL_OK:
        return outcomes.get(p.tool) is True
    if p.kind == PRED_TOOL_FAILED:
        return p.tool in outcomes and not outcomes[p.tool]
    return False   # 不认识的 kind 在声明期就该炸（`_validate_registry`）


def advance(spec: FlowSpec, step: int, outcomes: dict) -> tuple[int, str]:
    """推进一步，返回 `(下一个步骤下标, 终止原因)`。终止原因 ∈ `""` / `"stopped"` / `"skipped"`。

    🔴 **顺序是「先谓词、后成败」**：`next_if` 里**第一条命中**的 `to` 直接胜出，
    一条都不中才看 `verdict`。⛔ 别倒过来（先判 `verdict`）——那样对"声明了本步工具"
    的步骤，失败分支（`tool_failed`）**永远不可达**：失败会先被 `on_fail` 吃掉，
    而声明者看到的现象是"我明明写了失败分支却按 on_fail 停了"，会以为自己写错了目标 id。

    | 本步状态 | 去哪儿 |
    |---|---|
    | `next_if` 有命中 | 那条谓词的 `to`（**⛔ 不看成败**，作者写了就生效） |
    | `pending` | **原地**（`step` 不变）—— 调用方必须容忍，靠 `max_iters` 兜底 |
    | `ok` | 顺序下一步 |
    | `failed` | `on_fail`：`stop` ⇒ **`len(spec.steps)`（流程就此结束）**；`skip` ⇒ 下一步 |

    🔴 **返回值里那个"原因"不是装饰**：`stop` 与"正常走完"落到同一个下标（都表示
    不再往下推），但前者**必须给模型一句话**（"这一步没做成，如实告诉用户"），
    否则模型不知道自己被放弃了 —— 它会一直重试到 `max_iters`，而用户拿到的
    是半截答案且**没有任何解释**。⇒ 调用方按它决定要不要注入 `notice_block`。

    ⚠️ 这里**不看"成功了"以外的成败细节**（错误码 / 错误类型）：那需要失败语义，
    是批 10 的事（同 `ON_FAIL_*` 里没有 `retry` 的理由）。
    """
    if step < 0 or step >= len(spec.steps):
        return step, ""
    st = spec.steps[step]
    for p in st.next_if:
        if not _pred_hit(p, outcomes):
            continue
        # ⚠️ 目标不存在 / 越界在声明期就炸过；这里仍按"找不到就顺序下一步"兜底，
        # ⛔ 不抛 —— 驱动点在每轮必经之路上，抛异常 = 整轮任务 500。
        for i, s in enumerate(spec.steps):
            if s.id == p.to:
                return i, ""
        break   # 谓词命中了但目标不在注册表里 ⇒ 落到下面的顺序逻辑，不静默停在原地
    v = verdict(spec, step, outcomes)
    if v == "pending":
        return step, ""
    if v == "failed":
        if st.on_fail == ON_FAIL_STOP:
            return len(spec.steps), "stopped"
        return step + 1, "skipped"
    return step + 1, ""


def notice_block(spec: FlowSpec, step: int, reason: str) -> str:
    """`stopped` / `skipped` 时要追加的那一句话（带换行；其它情况回空串）。

    🔴 与 `step_block` 是**同一族**（都只追加进 `messages[0]`），所以这里的措辞
    只对**模型**负责：它要能据此**停止硬做**并在答案里如实说明缺了什么。
    """
    if reason not in ("stopped", "skipped") or not 0 <= step < len(spec.steps):
        return ""
    st = spec.steps[step]
    what = f"「{st.summary}」" if st.summary else f"第 {step + 1} 步"
    if reason == "stopped":
        return (
            f"\n⚠️ 流程到此为止：{what}这一步**没有做成**（它用到的工具都试过了，都没成功）。"
            "⛔ 不要再用别的方式拼凑这一步的结果；请**如实告诉用户**哪一步没做成、"
            "以及现在能给出的是哪一部分。\n")
    return (
        f"\n⚠️ {what}这一步**没有做成**，按流程设定**跳过**它继续。"
        "⛔ 不要在答案里把它说成已完成 —— 后续结论要说明缺了这一步的数据。\n")


def catalog(block: dict | None, available_tools, modules_on, max_iters) -> dict:
    """给**管理员**看的目录。返回 `{"flow_id", "unknown_id", "items"}`。

    与 `mount_block` 的**唯一**差别是"给谁看"：同一个 `_resolve`，
    这里把挡住的理由**说出来**（`blocked_by`），那里只是不挂载。
    """
    have = set(available_tools)
    chosen = enabled_flow(block)
    raw = (block or {}).get("flow_id")
    unknown = raw.strip() if isinstance(raw, str) and not isinstance(raw, bool) \
        and raw.strip() and raw.strip() not in FLOWS else None

    items: list[dict] = []
    for fid, spec in FLOWS.items():
        _ok, reasons = _resolve(fid, available_tools, modules_on, max_iters)
        items.append({
            "id": fid,
            "name": spec.name,
            "description": spec.description,
            "version": spec.version,
            "enabled": fid == chosen,
            "usable": not reasons,
            "blocked_by": reasons,
            "requires_modules": list(spec.requires_modules),
            "steps": [
                {
                    "id": st.id,
                    "summary": st.summary,
                    # 🆕 8b：分支与失败策略（界面要能把"不是一步接一步"这件事画出来）。
                    # ⚠️ 给的是**步 id**（`to`）而不是下标 —— 与声明一致，
                    # 前端拿它去 `steps[].id` 上找，中间插一步也不会指错。
                    "on_fail": st.on_fail,
                    "next_if": [{"kind": p.kind, "tool": p.tool, "to": p.to}
                                for p in st.next_if],
                    "tools": [{"name": t,
                               "available": t in have,
                               "blocked_by": None if t in have else TOOL_NOT_MOUNTED}
                              for t in st.tools],
                }
                for st in spec.steps
            ],
        })
    _spec, own_reasons = _resolve(chosen, available_tools, modules_on, max_iters)
    return {
        "flow_id": chosen,
        "unknown_id": unknown,
        "max_steps": MAX_FLOW_STEPS,
        # ⛔ **不回吐 `max_iters`**（先前想过，撤了）：界面要显示的那个数**它已经有了**
        # —— 顶层 `/agent/config` 就带 `max_iters`，store 里是 `agentCfg.maxIters`。
        # 在这里再回一个同名数 = 同一个量两个来源，而失效形态是"两个数不一样、
        # 用户不知道该信哪个"（同 `stores/app.js` 里 `max_steps` 那条注释：
        # 没人读的键映进去就是"没人读的状态"）。
        # ⚠️ 但**判据本身要收在这儿**：界面**不**用 `maxIters` 去重判
        # 「步数 > 预算」—— 那是 `_resolve` 的活，界面只显示后端给的 `blocked_by`。
        "enabled_spec_blocked_by": own_reasons,
        "items": items,
    }
