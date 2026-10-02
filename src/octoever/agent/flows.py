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
它突然按另一套规矩干活"）。详见 `scenarios.py` 第 3 条不变式。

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

from ..cost.store import RECORD_TYPES

logger = logging.getLogger(__name__)

#: 一条流程最多几步。
#:
#: 🔴 这是**提示词闸**：每一步的指令都追加进 `messages[0]` 且**永不回收** ⇒
#: 轮数与步数相乘就是"这次请求最终有多长"。与 `MAX_SCENARIO_IDS` 同一条纪律。
#:
#: ⚠️ **它与 `agent_max_iters`（默认 8）耦合**：步数**超过**轮数预算 ⇒ 流程永远走不完，
#: 而它表现为"任务做了一半就没了"，**没有任何红灯**。这里取的是一个**保守值**，
#: 保证在**任何**允许的 `max_iters` 下都走得完（`_validate_registry` 会再核一遍）。
MAX_FLOW_STEPS = 5

#: 单步 `instruction` 的字符上限。超了**直接报错**，⛔ 不截断 ——
#: 截断掉的一半可能是"必须先确认口径"这种前置条件，截断后剩下的仍通顺，
#: 而模型会**照残缺的那半执行**（同 `scenarios.MAX_INSTRUCTION_CHARS`）。
MAX_STEP_CHARS = 400

#: 全流程指令总量闸（各步 `instruction` 之和）。
MAX_FLOW_CHARS = 2000

#: 流程 id 的字符集。⛔ 刻意窄：它要进 `agent_config["flow_id"]`、要出现在
#: `blocked_by` 串里、将来还要进 URL（同 `scenarios._ID_RE` 的理由）。
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")

_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

#: 步骤 id 的形状（与流程 id 同形：窄字符集）。
_STEP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")


@dataclass(frozen=True)
class StepSpec:
    """一步。**冻结**：注册表是常量，运行期不改。

    ⚠️ 新字段一律追加在**最后**（照 `registry.ToolSpec` / `scenarios.ScenarioSpec`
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


@dataclass(frozen=True)
class FlowSpec:
    """一条流程的平台级声明。**冻结**。"""

    id: str
    name: str
    description: str
    steps: tuple[StepSpec, ...]
    version: str = "1.0.0"
    #: 这条流程依赖的**业务模块**（取值域 = `cost.store.RECORD_TYPES`）。
    #: 模块关着 ⇒ 整条不挂载（同 `scenarios.ScenarioSpec.requires_modules`）。
    requires_modules: tuple[str, ...] = ()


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
                    instruction=(
                        "【第 1 步 / 共 3 步：看结构】\n"
                        "这一步**只做一件事**：用 `schema_describe` 确认相关表的列名与含义。"
                        "⛔ 不要在这一步就写 SQL、也不要用 `sql_query`。"
                        "表结构确认清楚之后再进入下一步。"
                    ),
                ),
                StepSpec(
                    id="query",
                    summary="按已确认的列名取数",
                    tools=("sql_query",),
                    instruction=(
                        "【第 2 步 / 共 3 步：取数】\n"
                        "上一步已经确认过表结构。现在用 `sql_query` 取数：只写**单条 SELECT**。"
                        "列名一律用上一步**实际看到**的那些，⛔ 不要凭印象拼。"
                        "取不到就如实说取不到（表不存在 / 权限不足 / 结果为空）。"
                    ),
                ),
                StepSpec(
                    id="review",
                    summary="把口径写进结论、数字用表格给",
                    tools=(),
                    instruction=(
                        "【第 3 步 / 共 3 步：复核口径并作答】\n"
                        "**不要再调用任何工具**。把结论写出来，并且必须带上三件事：\n"
                        "1. 这个数字覆盖的**时间范围**与**过滤条件**；\n"
                        "2. **分母**是什么；\n"
                        "3. 数字用**表格**给，⛔ 不要只写一句话结论。\n"
                        "如果问题里没给时间范围，明确写出你用了哪个范围，并问用户要不要换。"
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
        for st in spec.steps:
            if not _STEP_ID_RE.match(st.id):
                raise ValueError(f"流程 {fid} 的步骤 id 不合形状：{st.id!r}")
            if st.id in seen:
                raise ValueError(f"流程 {fid} 的步骤 id 重复：{st.id!r}")
            seen.add(st.id)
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
    # ⚠️ `bool` 要显式拒：`True` 是 `int` 的子类（同 `scenarios.enabled_ids` 那句）。
    if isinstance(raw, bool) or not isinstance(raw, str):
        return None
    v = raw.strip()
    return v if v and v in FLOWS else None


def _resolve(flow_id: str | None, available_tools, modules_on):
    """把 id + 现场情况解析成 `(可挂载的 spec | None, 原因码列表)`。

    ⚠️ 私有：`step_block`（要文本）与 `catalog`（要结构）**共用这一份判据** ——
    各写一次的话，"界面说能装、装配说不能"就会出现，而**两边都没有红灯**
    （同 `scenarios._resolve` 头注释记的那条纪律）。
    """
    if flow_id is None:
        return None, []
    spec = FLOWS.get(flow_id)
    if spec is None:
        return None, [BLOCKED_UNKNOWN_ID]
    if [m for m in spec.requires_modules if m not in set(modules_on)]:
        return None, [BLOCKED_MODULE_OFF]
    return spec, []


def _step_lines(spec: FlowSpec, idx: int, available: set[str]) -> list[str]:
    """拼**某一步**的那一段（含本步缺工具的如实点名）。

    🔴 缺工具要**逐条点名**，而不是"少列一个"。少列的话，指令里那句"用 X"仍然在，
    而模型会去调一个**没有绑进本次请求**的名字 —— 它拿到的是一次工具报错，
    然后**换一条路把答案编出来**。先例：`_note_gone_tools`。
    """
    st = spec.steps[idx]
    lines = [st.instruction]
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


def mounted(block: dict | None, available_tools, modules_on) -> FlowSpec | None:
    """**这次真的挂上了哪一份流程**（没挂 / 挂不上 ⇒ `None`）。

    🔴 存在的唯一理由：`enabled_flow()`（**库里写了什么**）与 `mount_block()`（**这次实际
    渲染了没有**）在一条情形上**不一致** —— 流程的 `requires_modules` 里有模块没开通时，
    前者给出 id、后者返回空串。调用方若拿 `enabled_flow` 的结果去建运行态，就会出现
    「`injected=[0]` 说第 0 步注过了、system 里其实一个字都没有」，随后驱动点**直接从
    第 1 步开始追加** —— 整个流程少了第一步，而且**没有任何地方报错**。
    ⇒ **判据只此一处**：文本（`mount_block`）与运行态（本函数）必须共用它。
    """
    spec, _reasons = _resolve(enabled_flow(block), available_tools, modules_on)
    return spec


def mount_block(block: dict | None, available_tools, modules_on) -> str:
    """拼首步要追加进那条 System message 的段落；**没启用 / 挂不上时返回空串**。

    🔴 返回空串是**契约**：一个没启用流程的空间，拼出来的 system content 必须与
    加这个功能之前**逐字节一致**（同 `scenarios.mount_block` 那条，理由逐字相同）。
    """
    spec = mounted(block, available_tools, modules_on)
    if spec is None:
        return ""
    lines = ["", f"## 本空间启用的流程：{spec.name}（v{spec.version}）",
             "下面是一条**有序**流程。按步骤走，⛔ 不要跳步；"
             "平台会在你走完一步之后把下一步的指示给你。", ""]
    lines.extend(_step_lines(spec, 0, set(available_tools)))
    lines.append("")
    return "\n".join(lines)


def advance(spec: FlowSpec, step: int, attempted_tools) -> int:
    """**v1 的推进一步规则**：本步声明的工具**被尝试过** ⇒ 前进；否则原地等下一轮。

    🔴 **为什么用"尝试过"而不是"成功了"**：判断"成功"需要一套失败语义
    （重试 / 熔断 / 什么算失败），那是**批 10** 的事 —— 在这里先实现一遍
    = 批 10 落地时**两处重试语义打架**，而对同一个失败它们会给出不同结论。
    v1 的职责只有"把剧本按顺序报给模型"，模型做没做成由它自己在下文里说。

    ⚠️ **纯指令步**（`tools` 为空）**一轮即过** —— 它没有"等模型动手"这回事。
    ⚠️ `attempted_tools` 是**本次运行累积**的（不只这一轮）：模型可能跨轮才把
    某一步的工具调出来，而流程只在它真动过手之后才往下走。
    ⚠️ 返回值**可能等于 `step`**（原地）—— 调用方必须容忍，并且靠 `max_iters` 兜底。
    """
    if step < 0 or step >= len(spec.steps):
        return step
    st = spec.steps[step]
    if not st.tools:
        return step + 1
    if any(t in set(attempted_tools) for t in st.tools):
        return step + 1
    return step


def catalog(block: dict | None, available_tools, modules_on) -> dict:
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
        _ok, reasons = _resolve(fid, available_tools, modules_on)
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
                    "tools": [{"name": t,
                               "available": t in have,
                               "blocked_by": None if t in have else TOOL_NOT_MOUNTED}
                              for t in st.tools],
                }
                for st in spec.steps
            ],
        })
    _spec, own_reasons = _resolve(chosen, available_tools, modules_on)
    return {
        "flow_id": chosen,
        "unknown_id": unknown,
        "max_steps": MAX_FLOW_STEPS,
        "enabled_spec_blocked_by": own_reasons,
        "items": items,
    }
