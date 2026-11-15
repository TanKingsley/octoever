"""节点 / 关系词汇表（P0）。

## 它约束什么，不约束什么

🔴🔴 这份表**只约束「结果怎么画」**：节点 id 怎么拼、边叫什么、两端允许什么类型、
多条边合并时属性怎么聚合。它**不约束模型写什么 SQL**——SQL 完全由模型自由生成。

这是与已废弃的 v0.2「边目录 + 预写 SQL 模板」的**本质区别**：那份表限制能查什么，
这份表限制画成什么。⛔ 任何「按 kind 生成 SQL」的写法都是 v0.2 回潮。

## 为什么必须有一份词表

模型可以随手写 `spouse`、`关联`、`related_to`——不拦的话，颜色、图例、筛选、
合并去重、计数**全部没有统一口径**，同一个「通话」在不同请求里会变成三种边。
⇒ `kind` 必须在词表内；覆盖不到时用 `custom`（虚线 + 角标 + 单独计数）。

## 颜色用 token 不用 hex

`token` 是**语义色名**（`blue` / `violet` …），前端映射到本仓的 CSS 变量。
直接给 hex 会在深色模式下变成「混白」（见 `dark-mode-adaptation-gaps`）。
"""

from __future__ import annotations

import re
from contextvars import ContextVar, Token
from dataclasses import dataclass

__all__ = [
    "ATTR_MODES",
    "CUSTOM",
    "CUSTOM_KIND",
    "EDGE_KINDS",
    "EDGE_KIND_KEYS",
    "NODE_KEYS",
    "NODE_TYPES",
    "TOKENS",
    "all_edge_kinds",
    "check_edge",
    "custom_edge",
    "edge_kind",
    "edge_merge_key",
    "extra_kinds",
    "is_custom",
    "legend",
    "make_node_id",
    "merge_attr",
    "node_type",
    "normalize_id",
    "reset_extra",
    "set_extra",
    "split_node_id",
    "standard_edge_kinds",
    "vocab_lines",
]


# ---------------------------------------------------------------- 节点


@dataclass(frozen=True)
class NodeType:
    key: str
    label: str
    token: str
    id_prefix: str
    #: `phone` 走号码归一；`text` 去分隔符；`raw` 只 strip
    normalizer: str


NODE_TYPES: tuple[NodeType, ...] = (
    NodeType("suspect", "嫌疑人", "rose", "suspect:", "raw"),
    NodeType("victim", "受害人", "amber", "victim:", "raw"),
    NodeType("phone", "手机号", "blue", "phone:", "phone"),
    NodeType("account", "账户", "violet", "account:", "text"),
    NodeType("card", "银行卡", "cyan", "card:", "text"),
    NodeType("case", "案件", "green", "case:", "raw"),
    NodeType("case_type", "案件类型", "indigo", "case_type:", "text"),
    NodeType("device", "设备", "slate", "device:", "text"),
    NodeType("police", "民警", "teal", "police:", "raw"),
)

_NODE_INDEX: dict[str, NodeType] = {t.key: t for t in NODE_TYPES}
NODE_KEYS: frozenset[str] = frozenset(_NODE_INDEX)


# ---------------------------------------------------------------- 边

#: 属性合并方式。⛔ 未声明的属性不聚合（取首个非空，冲突记 `attr_conflicts`）。
ATTR_MODES = frozenset({"sum", "max", "min", "first"})


@dataclass(frozen=True)
class EdgeKind:
    key: str
    label: str
    sources: frozenset[str]
    targets: frozenset[str]
    directed: bool
    #: 属性名 → 合并方式。顺序即展示顺序。
    attrs: dict[str, str]
    #: 该关系是否代表「实体向前走一跳」。仅作提示词与界面的口径说明；
    #: **真正的深度预算由 step.advances_depth 决定**（见 step.py）。
    advances_depth: bool
    token: str

    def describe(self) -> str:
        """提示词里的一行（精简版，⛔ 不下发颜色/线型）。"""
        src = "/".join(sorted(self.sources))
        tgt = "/".join(sorted(self.targets))
        arrow = "↔" if not self.directed else "→"
        attr = ""
        if self.attrs:
            attr = "；属性 " + "、".join(f"{k}({v})" for k, v in self.attrs.items())
        return f"{self.key}（{self.label}）：{src} {arrow} {tgt}{attr}"


EDGE_KINDS: tuple[EdgeKind, ...] = (
    EdgeKind("holds_phone", "持有号码", frozenset({"suspect", "victim"}),
             frozenset({"phone"}), True, {}, True, "blue"),
    EdgeKind("calls", "通话", frozenset({"phone"}), frozenset({"phone"}), False,
             {"cnt": "sum", "dur": "sum", "first_t": "min", "last_t": "max"}, True, "blue"),
    EdgeKind("owns_account", "持有账户", frozenset({"suspect"}),
             frozenset({"account"}), True, {"in_amt": "sum", "out_amt": "sum"}, True, "violet"),
    EdgeKind("binds_phone", "账户绑定手机", frozenset({"account"}),
             frozenset({"phone"}), True, {}, False, "cyan"),
    EdgeKind("account_card", "账户的银行卡", frozenset({"account"}),
             frozenset({"card"}), True, {}, True, "cyan"),
    EdgeKind("transfers", "转账", frozenset({"account"}), frozenset({"account"}), True,
             {"amt": "sum", "cnt": "sum", "first_t": "min", "last_t": "max"}, True, "rose"),
    EdgeKind("involved_case", "涉案",
             frozenset({"suspect", "victim", "account", "device"}),
             frozenset({"case"}), True, {}, True, "green"),
    # 类型是**案件的属性**，不是一层新的实体：`advances_depth=False`，⛔ 不消耗跳数。
    EdgeKind("case_of_type", "案件类型", frozenset({"case"}),
             frozenset({"case_type"}), True, {}, False, "indigo"),
    EdgeKind("same_case", "同案关系", frozenset({"suspect"}),
             frozenset({"suspect"}), False, {"confidence": "max"}, True, "amber"),
    EdgeKind("reports", "报案", frozenset({"victim"}), frozenset({"case"}),
             True, {}, True, "amber"),
    EdgeKind("frozen", "冻结", frozenset({"account", "card"}), frozenset({"case"}),
             True, {"amt": "sum", "last_t": "max"}, True, "rose"),
    EdgeKind("uses_device", "使用设备", frozenset({"suspect"}),
             frozenset({"device"}), True, {}, True, "slate"),
    EdgeKind("shares_account", "共用账户", frozenset({"suspect", "account"}),
             frozenset({"suspect", "account"}), False, {"cnt": "sum", "cases": "sum"},
             True, "violet"),
    EdgeKind("shares_phone", "共用号码", frozenset({"suspect", "victim"}),
             frozenset({"suspect", "victim"}), False, {"cnt": "sum"}, True, "blue"),
    EdgeKind("shares_device", "共用设备", frozenset({"suspect"}),
             frozenset({"suspect"}), False, {"cnt": "sum"}, True, "slate"),
)

_EDGE_INDEX: dict[str, EdgeKind] = {e.key: e for e in EDGE_KINDS}
EDGE_KIND_KEYS: frozenset[str] = frozenset(_EDGE_INDEX)

#: 允许的语义色名（UI 映射到各主题的色值）。⛔ 不收 hex：深色模式会「混白」。
TOKENS = frozenset({"rose", "amber", "blue", "violet", "cyan", "green", "slate",
                    "teal", "indigo"})

CUSTOM_KIND = "custom"

#: 覆盖不到时用。两端可以是任意已存在的节点类型；属性由模型声明（仅数值可聚合）。
CUSTOM = EdgeKind(CUSTOM_KIND, "自定义关系", NODE_KEYS, NODE_KEYS, True, {}, True, "slate")


# ---------------------------------------------------------------- 平台追加词表
#
# 词表本身是平台级的（跨空间共享一套画图约定），但**按请求装载**：
# `api/routes_entity_graph.py` 在读库后 `set_extra(...)`，同一个进程里的并发请求
# 各拿各的副本（ContextVar 是任务局部的）。⛔ 不要做成模块级可变全局 —— 那样
# 两个空间同时在跑时，后一个会把前一个的图例换掉，而两边的图都「画成功了」。

_EXTRA: ContextVar[tuple[EdgeKind, ...]] = ContextVar(
    "entity_graph_extra_kinds", default=())


def extra_kinds() -> tuple[EdgeKind, ...]:
    """当前请求追加的（平台配置的）关系类型。"""
    return _EXTRA.get()


def set_extra(kinds) -> Token:
    return _EXTRA.set(tuple(kinds or ()))


def reset_extra(token: Token) -> None:
    _EXTRA.reset(token)


def custom_edge(*, key: str, label: str, sources, targets, attrs,
                directed: bool = True, token: str = "slate") -> EdgeKind:
    """平台配置里的一条自定义关系 → `EdgeKind`（**假定已校验/归一**）。"""
    return EdgeKind(
        key=str(key), label=str(label),
        sources=frozenset(str(s).lower() for s in sources),
        targets=frozenset(str(t).lower() for t in targets),
        directed=bool(directed),
        attrs={str(k): str(v) for k, v in dict(attrs or {}).items()},
        # 是否「向前走一跳」仍由每步的 `advances_depth` 决定，这里只给提示词口径。
        advances_depth=True,
        token=str(token),
    )


def all_edge_kinds() -> tuple[EdgeKind, ...]:
    """标准 + 本次平台追加（顺序：标准在前，追加保持配置顺序）。"""
    return EDGE_KINDS + _EXTRA.get()


# ---------------------------------------------------------------- 查询


def node_type(key: str) -> NodeType | None:
    """未知类型 ⇒ `None`（⛔ 抛异常：由调用方决定是拒绝该步还是整体报错）。"""
    return _NODE_INDEX.get(str(key or "").strip().lower())


def edge_kind(key: str) -> EdgeKind | None:
    """词表内的标准 kind / 平台追加 kind / `custom`；其余 ⇒ `None`。"""
    k = str(key or "").strip().lower()
    if k == CUSTOM_KIND:
        return CUSTOM
    ek = _EDGE_INDEX.get(k)
    if ek is not None:
        return ek
    for extra in _EXTRA.get():
        if extra.key == k:
            return extra
    return None


def is_custom(key: str) -> bool:
    return str(key or "").strip().lower() == CUSTOM_KIND


def standard_edge_kinds() -> tuple[EdgeKind, ...]:
    return EDGE_KINDS


def check_edge(kind: str, source_type: str, target_type: str) -> str | None:
    """端点类型校验：通过 ⇒ `None`，否则 ⇒ 给人看的一句话。

    `custom` 恒通过（两端类型本身仍必须是词表内的节点类型——这一点由 step.py 保证）。
    """
    ek = edge_kind(kind)
    if ek is None:
        return f"未知关系类型 '{kind}'"
    if ek.key == CUSTOM_KIND:
        return None
    st = str(source_type or "").strip().lower()
    tt = str(target_type or "").strip().lower()
    if st not in ek.sources:
        return (f"关系 '{ek.key}' 的起点只能是 "
                f"{'/'.join(sorted(ek.sources))}，收到 '{st}'")
    if tt not in ek.targets:
        return (f"关系 '{ek.key}' 的终点只能是 "
                f"{'/'.join(sorted(ek.targets))}，收到 '{tt}'")
    return None


# ---------------------------------------------------------------- id 归一

_PHONE_STRIP = re.compile(r"[\s\-()（）]")
_TEXT_STRIP = re.compile(r"[\s\-]")
_PHONE_CN_PREFIX = ("+86", "0086")


def normalize_id(node_key: str, raw) -> str | None:
    """把库里的原始值归一成节点 id 的**主干**（不含类型前缀）。

    🔴 只做字符级归一，⛔ 不做模糊匹配：`13600010001` 与 `+86 136-0001-0001`
    归一后必须逐字相等；差一位就是两个节点（那才是真实的两个号码）。
    """
    nt = node_type(node_key)
    if nt is None or raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if nt.normalizer == "phone":
        s = _PHONE_STRIP.sub("", s)
        for p in _PHONE_CN_PREFIX:
            if s.startswith(p):
                s = s[len(p):]
                break
        else:
            # 13 位且以 86 开头 ⇒ 视作国家码（11 位手机号不会命中）
            if len(s) == 13 and s.startswith("86") and s[2:].isdigit():
                s = s[2:]
    elif nt.normalizer == "text":
        s = _TEXT_STRIP.sub("", s)
    return s or None


def make_node_id(node_key: str, raw) -> str | None:
    """完整节点 id：`phone:13600010001`。归一失败 ⇒ `None`（⛔ 造空节点）。"""
    nt = node_type(node_key)
    if nt is None:
        return None
    body = normalize_id(node_key, raw)
    if body is None:
        return None
    return f"{nt.id_prefix}{body}"


def split_node_id(node_id: str) -> tuple[str, str] | None:
    """`phone:136…` ⇒ `("phone", "136…")`；前缀不在词表 ⇒ `None`。"""
    s = str(node_id or "")
    if ":" not in s:
        return None
    prefix, body = s.split(":", 1)
    nt = _NODE_INDEX.get(prefix.strip().lower())
    if nt is None or not body:
        return None
    return nt.key, body


# ---------------------------------------------------------------- 合并


def edge_merge_key(kind: str, source_id: str, target_id: str) -> tuple[str, str, str]:
    """边合并键。无向边（`calls`/`same_case`/`shares_*`）两端**排序**后入键。

    🔴 必须在**写入侧**用同一口径归一，⛔ 不要留给前端去重——前端一改口径，
    后端计数与界面边数就会对不上（且不报错）。
    """
    ek = edge_kind(kind)
    s, t = str(source_id), str(target_id)
    if ek is not None and not ek.directed and t < s:
        s, t = t, s
    return (str(kind or "").strip().lower(), s, t)


def merge_attr(mode: str, old, new):
    """按词表声明的方式合并一个属性值。

    - `sum`：数值相加；任一非数值 ⇒ 放弃（返回 `old`，由调用方记冲突）
    - `max` / `min`：可比较则取极值，否则保留 `old`
    - `first` / 未声明：保留首个非空
    """
    if old is None:
        return new
    if new is None:
        return old
    m = str(mode or "first").lower()
    if m == "sum":
        if isinstance(old, bool) or isinstance(new, bool):
            return old
        if isinstance(old, (int, float)) and isinstance(new, (int, float)):
            return old + new
        return old
    if m in ("max", "min"):
        try:
            return max(old, new) if m == "max" else min(old, new)
        except TypeError:
            return old
    return old


# ---------------------------------------------------------------- 提示词


def vocab_lines() -> list[str]:
    """下发给模型的精简词表（边 + 端点类型 + 属性聚合口径）。

    ⛔ 不在这里写 SQL、不写表名——表结构由 schema 块负责，混进来会让模型
    以为「词表 = 可查范围」（v0.2 的错觉）。
    """
    lines = [f"- {ek.describe()}" for ek in all_edge_kinds()]
    lines.append(
        f"- {CUSTOM_KIND}（自定义关系）：任意两端已存在的实体；"
        "必须给 label（中文，≤12 字）与 meaning（一句话），属性只收数值"
    )
    return lines


def legend() -> dict:
    """界面图例：**词表的唯一真值**从这里下发，⛔ 前端别再抄一份 kind 清单。

    `token` 是设计令牌名（`rose` / `blue` …），**不是 hex** —— hex 由前端按
    `[data-theme]` 决定（深色模式要另一档亮度）。前端只做「令牌名 → 当前主题的色值」
    这一层映射；若后端加了 kind 而前端没跟，最多是新 kind 用中性色画，**不会漏画**。
    """
    return {
        "nodes": [
            {"key": nt.key, "label": nt.label, "token": nt.token}
            for nt in NODE_TYPES
        ],
        "edges": [
            {"key": ek.key, "label": ek.label, "token": ek.token,
             "directed": ek.directed, "custom": False}
            for ek in EDGE_KINDS
        ] + [
            # 平台追加的关系：有声明好的端点与聚合方式，但仍是「自定义进去的」
            {"key": ek.key, "label": ek.label, "token": ek.token,
             "directed": ek.directed, "custom": True}
            for ek in _EXTRA.get()
        ] + [{"key": CUSTOM_KIND, "label": CUSTOM.label, "token": CUSTOM.token,
              "directed": CUSTOM.directed, "custom": True}],
    }
