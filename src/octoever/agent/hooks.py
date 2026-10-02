"""运行期钩子（Runtime Hooks）—— 循环上的**四个横切扩展点**。

设计稿 ⇒ `docs/agent-runtime-hooks-design.md`（批 7）。本文件是它的落地件。

## 判据不是"有没有接缝"，而是「加一条策略要改几个文件」

今天要加一条"某类工具一律拒绝并说明原因"，得改 `loop.py`（两千多行的**唯一**循环）。
有了这张表，加一条 = **往 `HOOK_REGISTRY` 加一行**，⛔ 不碰循环。这就是这一层存在的
全部理由 —— 它**现在什么也不新增**，价值全在边际成本上（§0.3）。

## 🔴 红线（改这个文件之前逐条读）

1. **同步纯函数**。钩子里 ⛔ **不许 `await`**：循环里每一次 `await` 都可能是**取消点**
   （K0/K1/K1′/K2/K3/K3′，`loop.py` 逐处有注释），async 钩子 = 往循环里**插一个新 K 点**，
   而 K 表是这条循环唯一被逐字钉死的时序契约。同理 ⛔ **不做 IO、不带超时**。
2. **只读**。钩子 ⛔ 不得改 `messages` / `args` / 结果文本 / 循环状态 / 任何 store。
   载荷里的 `messages` 是**引用**（不做深拷贝：它跑在每一轮上，代价与收益不成比例）——
   这条靠 code review 守。为什么是硬红线：改写 `args` 会打穿 **HITL 的 TOCTOU**
   （弹给用户看的那份 args 早已写进 `row`），改写 `messages` 会打穿上下文裁剪与快照对齐，
   改写结果文本会让**不可信块标记说谎**。三处都是**静默**失效。
3. **空表 = 逐字节等价**。`HOOK_REGISTRY` 为空时，循环的行为与没有这一层时**完全相同**。
   这是本层唯一能把风险压到零的性质。
4. **可重入**。同一次调用可能被跑两次（暂停 → 恢复，`_prepare_resume` 会重放未完成的调用）
   ⇒ 钩子 ⛔ 不许记"这次调用我见过了"（进程内记忆会与**三把 CAS + 租约**的跨进程语义打架）。

## 与相邻两层的关系（⛔ 别合并）

- `ToolSpec.pre_check / post_process`（装配期、**每个工具两个固定字段**）—— 那是**配置面**，
  本层是**每轮/每次调用可挂 N 条的平台级常量表**。形态不同。
- 「方案」`scenarios.py` —— 那是往 system 里拼**给模型看的指令**；本层是**给平台用的行为**。
  两者唯一的交点是"都在改循环的输入"，改 system 拼装时两处一起看。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from .events import CONTRACT_VERSION  # noqa: F401 —— 载荷里的 `v` 用的就是它（同一套契约版本）

logger = logging.getLogger(__name__)

# ── 四个点名 ────────────────────────────────────────────────────────────────
#: 每轮**模型调用之前**（K0 之后、`round_start` 之前）。返回值**被忽略**。
POINT_BEFORE_LLM = "before_llm"
#: 每轮**模型调用之后** —— 🔴 **成功与失败两处都跑**（与 `round_end` 同生共死）。
#: 返回值**被忽略**。少跑失败那一次，症状是"崩掉的那一轮没有观测"，
#: 而那恰恰是最需要观测的一轮。
POINT_AFTER_LLM = "after_llm"
#: **每一次工具调用之前** —— 🔴 必须排在 `pre_check` **之前**（顺序是契约：
#: `pre_check` 是面 2 的 SSRF 闸门，判别力来自位置；v2 有了改写能力后，写在闸门
#: 之后就等于**绕过闸门**）。**这是 v1 唯一有能动性的点**：返回 `str` = 拒绝。
POINT_BEFORE_TOOL = "before_tool"
#: 每一次工具调用之后 —— `out` 已经**最终成形**（截断 + 不可信块包裹都做完）。
#: 四条结局（正常 / 被拒 / 超时 / 抛异常）在 `_run_one_tool` 里汇流到同一个 `out`
#: ⇒ 钩子写在汇流之后**天然四条全覆盖**。返回值**被忽略**。
POINT_AFTER_TOOL = "after_tool"

#: 全部点。⚠️ 是**常量**不是散在循环里的字面量（照 `events.py` 的范式）。
ALL_POINTS: tuple[str, ...] = (POINT_BEFORE_LLM, POINT_AFTER_LLM, POINT_BEFORE_TOOL, POINT_AFTER_TOOL)

#: 每个点的钩子上限，**import 时炸**（⛔ 不截断 —— 截断是静默的）。理由：钩子跑在
#: **每一轮 / 每一次调用**上 ⇒ 条数 × 轮数是放大系数，而这条循环的上限是 30 轮
#: （`agent_config`），一次问答最多能打出 `30 × (2 + 2N)` 次。
MAX_HOOKS_PER_POINT = 8


@dataclass(frozen=True)
class HookSpec:
    """一条运行期钩子。**平台级声明，写在代码里**（⛔ 不是租户配置、不是插件包）。

    Attributes:
        id: 唯一标识。用例按它点名；WARNING 里也带它（坏钩子的症状是"每轮一行 WARNING"，
            没有 id 就没法一眼指出是谁坏了）。
        point: `ALL_POINTS` 之一，import 时校验。
        fn: 🔴 **同步**纯函数。收一个只读载荷 `dict`，返回 `str | None`。
            ⛔ **只有 `before_tool` 的返回值有意义**（`str` = 拒绝，按正常工具结果回喂）；
            另外三个点的返回值一律被忽略（v1 纯观察）。逐点语义 ⛔ 别推广。
        priority: 越小越先跑；**同值按声明序**（保证确定性 —— 顺序是契约的一部分）。
        desc: 一句话说明，给人读。
    """

    id: str
    point: str
    fn: Callable[[dict], str | None]
    priority: int = 100
    desc: str = ""


#: 平台级声明。🔴 **空元组是合法且默认**的状态 —— 行为与没有这一层时**逐字节相同**。
#: 加一条 = 改这一行（一次 code review），⛔ 不改 `loop.py`。
HOOK_REGISTRY: tuple[HookSpec, ...] = ()


def _build_sorted(registry: tuple[HookSpec, ...]) -> dict[str, tuple[HookSpec, ...]]:
    """把声明表按点分好、排好序。**import 时跑一次**（热路径上 ⛔ 不 sort）。

    🔴 三条自检在这里做（照 `scenarios.py` 的"import 时炸、不截断"范式）：
    点不合法 / `id` 撞车 / 超过 `MAX_HOOKS_PER_POINT` ⇒ 直接抛，**不让它跑到运行时**。
    理由是一样的：这一层错了的症状是**静默的**（钩子不跑、或者顺序变了而没人知道）。

    排序键 = `(priority, 声明序)`。`sorted` 是**稳定**的 ⇒ 同 priority 天然保持声明序，
    ⛔ 不要在这里再叠一层 index（那是把稳定性重写一遍，还会掩盖声明序）。
    """
    seen: set[str] = set()
    for h in registry:
        if h.point not in ALL_POINTS:
            raise ValueError(f"钩子 {h.id!r} 的点 {h.point!r} 不在 {ALL_POINTS} 里")
        if h.id in seen:
            raise ValueError(f"钩子 id 撞车：{h.id!r}（用例按 id 点名，重名会让点名有歧义）")
        seen.add(h.id)
        if not callable(h.fn):
            raise TypeError(f"钩子 {h.id!r} 的 fn 不可调用")
    out: dict[str, tuple[HookSpec, ...]] = {}
    for point in ALL_POINTS:
        items = [h for h in registry if h.point == point]
        if len(items) > MAX_HOOKS_PER_POINT:
            raise ValueError(
                f"{point} 上挂了 {len(items)} 条钩子，超过 MAX_HOOKS_PER_POINT="
                f"{MAX_HOOKS_PER_POINT}（条数 × 轮数是放大系数，见常量注释）")
        out[point] = tuple(sorted(items, key=lambda h: h.priority))
    return out


#: 🔴 **这一行就是自检**：表有问题在 import 时就炸，而不是等到某次问答的第 7 轮。
_HOOKS_BY_POINT: dict[str, tuple[HookSpec, ...]] = _build_sorted(HOOK_REGISTRY)


def hooks_at(point: str) -> tuple[HookSpec, ...]:
    """该点上的钩子（已排序）。给用例与将来的管理员面读，⛔ 循环不直接用。"""
    return _HOOKS_BY_POINT.get(point, ())


def run_hooks(point: str, payload: dict) -> str | None:
    """跑一个点上的全部钩子。返回**第一条**非空字符串（= 拒绝），或 `None`。

    🔴 **短路**：第一条返回 `str` 就停，后面的**不再跑**（与 `_run_pre_check` 的单点语义
    一致）。⚠️ 这意味着**顺序有意义** ⇒ 排序必须确定（见 `_build_sorted`）。

    🔴 **单条钩子抛异常 ⇒ WARNING + 继续跑下一条**（该次调用按**放行**处理）——
    逐字照 `_run_pre_check`（`loop.py`）的取舍：**校验器的故障 ≠ 这个入参危险**。
    ⚠️ 这条只在"闸门不止一处"时成立 ⇒ 某条安全策略**只**挂在钩子上时，fail-open 就
    从"可接受"变成"致命"（设计稿红线 5）。

    🔴 `except Exception`（**不是** `BaseException`）：`_race_tool_call` 的取消路径靠
    `CancelledError` 传播，吞掉它会把**暂停/关机排干**变成静默卡死。

    空表 ⇒ 立刻返回 `None`（热路径上除了调用方构造载荷之外零开销）。
    """
    hooks = _HOOKS_BY_POINT.get(point, ())
    if not hooks:
        return None
    for h in hooks:
        try:
            verdict = h.fn(payload)
        except Exception:   # 见 docstring：只吞 Exception，⛔ 不吞 BaseException（那会吞掉取消）
            logger.warning(
                f"[agent] 钩子 {h.id} 在 {point} 上抛异常，按放行处理（其后钩子照跑）",
                exc_info=True)
            continue
        if isinstance(verdict, str) and verdict:
            return verdict
    return None
