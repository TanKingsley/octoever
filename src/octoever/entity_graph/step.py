"""取数循环的**一步**：形状解析 + 契约校验 + 参数落地。

模型每轮输出一个 `step`，本模块只做两件事：

1. **形状**：键集合、类型、`kind` 是否在词表、端点类型是否合法、
   `source.ref=="node"` 指向的节点是否**已经存在**；
2. **参数落地**：把 `:name` 模板渲染成一份带字面量的 `sql_bound`。

## 🔴 为什么不直接用驱动层参数绑定

`SQLExecutor.execute` 没有 `params` 形参（`db/executor.py:340`），成本闸的 EXPLAIN
也拿同一份 SQL 去跑 ⇒ P0 用 **sqlglot 字面量渲染**（`exp.convert`，自动处理引号转义
与数字/布尔类型），⛔ 不做字符串拼接式替换。

两份 SQL 的去向：
- `sql`（模板）进展示与审计，回答「模型想查什么」；
- `sql_bound` 进所有闸门与执行，回答「实际跑了什么」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import vocab

__all__ = [
    "EdgeEndpoint",
    "EdgeSpec",
    "NodeSpec",
    "Step",
    "StepError",
    "bind_sql",
    "parse_step",
    "required_output_cols",
]

#: step 顶层**只允许**这五个键。多余键 ⇒ 拒绝（防模型塞 `limit`/`explain`/`timeout`）。
_STEP_KEYS = frozenset({"purpose", "sql", "params", "produces", "advances_depth"})
#: 可选键（写了也不进「多余键」拒绝）。`intent` = 本步想证明/排除什么；
#: 带它且查出 0 行 ⇒ 记一条**负证据**（「已查无」），见 runner.py。
_OPTIONAL_STEP_KEYS = frozenset({"intent"})
_PRODUCES_KEYS = frozenset({"nodes", "edges"})
_NODE_KEYS = frozenset({"type", "id_col", "label_col"})

#: 只收标量。列表/嵌套结构会逼出「拼接式」绑定，直接拒。
_SCALARS = (str, int, float, bool)

_MAX_PURPOSE = 200
_MAX_INTENT = 120
_MAX_SQL = 20000
_MAX_CUSTOM_LABEL = 12
_MAX_CUSTOM_MEANING = 120


class StepError(Exception):
    """一步被拒。`code` 进事件与审计，`hints` 回给模型让它重写。"""

    def __init__(self, code: str, message: str, hints: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hints = list(hints or [])

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "hints": self.hints}


# ---------------------------------------------------------------- 结构


@dataclass(frozen=True)
class NodeSpec:
    type: str
    id_col: str
    label_col: str | None = None


@dataclass(frozen=True)
class EdgeEndpoint:
    """边的端点：要么指向**已存在的节点**，要么指向**本步结果里的一列**。"""

    ref: str | None = None          # "node"
    node_id: str | None = None      # 已存在的完整节点 id
    type: str | None = None         # 结果列产出的节点类型
    id_col: str | None = None
    label_col: str | None = None

    @property
    def is_node_ref(self) -> bool:
        return self.ref == "node"


@dataclass(frozen=True)
class EdgeSpec:
    kind: str
    source: EdgeEndpoint
    target: EdgeEndpoint
    attrs: tuple[str, ...] = ()
    label: str | None = None        # custom 必填
    meaning: str | None = None      # custom 必填
    directed: bool | None = None    # custom 可声明


@dataclass(frozen=True)
class Step:
    purpose: str
    sql: str
    params: dict[str, Any]
    nodes: tuple[NodeSpec, ...] = ()
    edges: tuple[EdgeSpec, ...] = ()
    advances_depth: int = 0
    #: 本步想证明/排除什么（可省）。带它且 0 行 ⇒ 负证据「已查无」。
    intent: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def produces_anything(self) -> bool:
        """`produces` 为空**合法**（纯计数步只进执行图）。"""
        return bool(self.nodes or self.edges)


# ---------------------------------------------------------------- 解析


def _err(code: str, message: str, hints: list[str] | None = None) -> StepError:
    return StepError(code, message, hints)


def _require_str(value: Any, name: str, *, max_len: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _err("bad_shape", f"`{name}` 必须是非空字符串")
    s = value.strip()
    if max_len is not None and len(s) > max_len:
        raise _err("bad_shape", f"`{name}` 超过 {max_len} 字")
    return s


def _parse_endpoint(raw: Any, where: str, known_node_ids: set[str] | None) -> EdgeEndpoint:
    if not isinstance(raw, dict):
        raise _err("bad_endpoint", f"`{where}` 必须是对象")
    extra = set(raw) - {"ref", "id", "type", "id_col", "label_col"}
    if extra:
        raise _err("bad_endpoint", f"`{where}` 有多余键：{'、'.join(sorted(extra))}")

    ref = raw.get("ref")
    if ref is not None:
        if str(ref).strip().lower() != "node":
            raise _err("bad_endpoint", f"`{where}.ref` 只能是 'node'（收到 '{ref}'）")
        if raw.get("type") is not None or raw.get("id_col") is not None:
            raise _err("bad_endpoint",
                       f"`{where}` 不能同时写 ref 与 type/id_col（二选一）")
        node_id = _require_str(raw.get("id"), f"{where}.id")
        parsed = vocab.split_node_id(node_id)
        if parsed is None:
            raise _err("bad_endpoint",
                       f"`{where}.id` 不是合法节点 id：'{node_id}'",
                       [f"节点 id 形如 '{nt.id_prefix}<值>'，类型限 "
                        f"{'/'.join(sorted(vocab.node_keys()))}" for nt in vocab.node_types()])
        if known_node_ids is not None and node_id not in known_node_ids:
            raise _err("unknown_node",
                       f"`{where}.id` 指向的节点还不存在：'{node_id}'",
                       ["先查出这个实体并把节点写进 produces.nodes，再连边"])
        return EdgeEndpoint(ref="node", node_id=node_id)

    ntype = raw.get("type")
    id_col = raw.get("id_col")
    if ntype is None or id_col is None:
        raise _err("bad_endpoint",
                   f"`{where}` 必须二选一：{{ref:'node',id}} 或 {{type,id_col}}")
    nt = vocab.node_type(str(ntype))
    if nt is None:
        raise _err("bad_endpoint", f"`{where}.type` 未知节点类型 '{ntype}'",
                   [f"可用类型：{'/'.join(sorted(vocab.node_keys()))}"])
    label_col = raw.get("label_col")
    return EdgeEndpoint(
        type=nt.key,
        id_col=_require_str(id_col, f"{where}.id_col"),
        label_col=_require_str(label_col, f"{where}.label_col") if label_col else None,
    )


def _parse_node(raw: Any, idx: int) -> NodeSpec:
    if not isinstance(raw, dict):
        raise _err("bad_produces", f"produces.nodes[{idx}] 必须是对象")
    extra = set(raw) - _NODE_KEYS
    if extra:
        raise _err("bad_produces",
                   f"produces.nodes[{idx}] 有多余键：{'、'.join(sorted(extra))}")
    nt = vocab.node_type(str(raw.get("type") or ""))
    if nt is None:
        raise _err("bad_produces", f"produces.nodes[{idx}].type 未知 '{raw.get('type')}'",
                   [f"可用类型：{'/'.join(sorted(vocab.node_keys()))}"])
    label_col = raw.get("label_col")
    return NodeSpec(
        type=nt.key,
        id_col=_require_str(raw.get("id_col"), f"produces.nodes[{idx}].id_col"),
        label_col=_require_str(label_col, f"produces.nodes[{idx}].label_col") if label_col else None,
    )


def _parse_edge(raw: Any, idx: int, known_node_ids: set[str] | None) -> EdgeSpec:
    if not isinstance(raw, dict):
        raise _err("bad_produces", f"produces.edges[{idx}] 必须是对象")
    extra = set(raw) - {"kind", "source", "target", "attrs", "label", "meaning", "directed"}
    if extra:
        raise _err("bad_produces",
                   f"produces.edges[{idx}] 有多余键：{'、'.join(sorted(extra))}")

    kind = str(raw.get("kind") or "").strip().lower()
    ek = vocab.edge_kind(kind)
    if ek is None:
        raise _err("bad_kind", f"关系类型 '{kind}' 不在词汇表里",
                   vocab.vocab_lines())

    source = _parse_endpoint(raw.get("source"), f"produces.edges[{idx}].source", known_node_ids)
    target = _parse_endpoint(raw.get("target"), f"produces.edges[{idx}].target", known_node_ids)

    # 有固定节点的一端才能**现在**校验类型；结果列那一端要等执行完（gates.py 再判）。
    src_type = vocab.split_node_id(source.node_id)[0] if source.is_node_ref and source.node_id else source.type
    tgt_type = vocab.split_node_id(target.node_id)[0] if target.is_node_ref and target.node_id else target.type
    if src_type and tgt_type:
        problem = vocab.check_edge(kind, src_type, tgt_type)
        if problem:
            raise _err("bad_endpoint", f"produces.edges[{idx}]：{problem}",
                       [f"{k}：{e.label}" for k, e in sorted(_endpoint_pairs().items())])

    attrs_raw = raw.get("attrs") or []
    if isinstance(attrs_raw, str):
        attrs_raw = [attrs_raw]
    if not isinstance(attrs_raw, list):
        # 🔴 报错必须**说出收到的是什么形状**：只说"必须是字符串数组"，模型下一轮
        #    多半照原样再写一遍（实测：把它写成 {"cnt": "sum"} 的映射）。
        raise _err("bad_attrs",
                   f"produces.edges[{idx}].attrs 必须是字符串数组（收到的是"
                   f"{type(attrs_raw).__name__}）；示例：[\"cnt\", \"dur\"]")
    bad_idx = next((i for i, a in enumerate(attrs_raw)
                    if not isinstance(a, str) or not a.strip()), -1)
    if bad_idx >= 0:
        raise _err("bad_attrs",
                   f"produces.edges[{idx}].attrs 必须是字符串数组（数组里有非字符串项："
                   f"{attrs_raw[bad_idx]!r}）；示例：[\"cnt\", \"dur\"]")
    attrs = tuple(a.strip() for a in attrs_raw)

    if ek.key == vocab.CUSTOM_KIND:
        label = _require_str(raw.get("label"), f"produces.edges[{idx}].label",
                             max_len=_MAX_CUSTOM_LABEL)
        meaning = _require_str(raw.get("meaning"), f"produces.edges[{idx}].meaning",
                               max_len=_MAX_CUSTOM_MEANING)
        directed = raw.get("directed")
        if directed is not None and not isinstance(directed, bool):
            raise _err("bad_shape", f"produces.edges[{idx}].directed 必须是布尔")
        return EdgeSpec(kind=ek.key, source=source, target=target, attrs=attrs,
                        label=label, meaning=meaning, directed=directed)

    # 标准边：属性必须是该 kind 声明过的子集，⛔ 不许自创（否则合并口径就没了）。
    unknown = [a for a in attrs if a not in ek.attrs]
    if unknown:
        raise _err("bad_attrs",
                   f"关系 '{ek.key}' 不支持属性：{'、'.join(unknown)}",
                   [f"可用属性：{'、'.join(f'{k}({v})' for k, v in ek.attrs.items()) or '无'}"])
    if raw.get("label") is not None or raw.get("meaning") is not None:
        raise _err("bad_produces",
                   f"标准关系 '{ek.key}' 不能自定义 label/meaning（只有 custom 可以）")
    return EdgeSpec(kind=ek.key, source=source, target=target, attrs=attrs)


def _endpoint_pairs() -> dict[str, vocab.EdgeKind]:
    # 标准 + 平台追加：报错提示里也要能看到管理员新加的关系（否则模型会以为它不存在）。
    return {ek.key: ek for ek in vocab.all_edge_kinds()}


def parse_step(raw: Any, *, known_node_ids: set[str] | None = None) -> Step:
    """把模型给的一步解析成 `Step`；不合契约 ⇒ `StepError`。

    Args:
        raw: 模型输出的对象
        known_node_ids: 已在结果图里的节点 id 集合（含本步之前的所有步骤）。
            `None` ⇒ 跳过「端点必须已存在」的检查（仅供单测）。
    """
    if not isinstance(raw, dict):
        raise _err("bad_shape", "step 必须是对象")
    extra = set(raw) - _STEP_KEYS - _OPTIONAL_STEP_KEYS
    if extra:
        raise _err("bad_shape", f"step 有多余键：{'、'.join(sorted(extra))}",
                   [f"只允许：{'、'.join(sorted(_STEP_KEYS | _OPTIONAL_STEP_KEYS))}"])
    missing = _STEP_KEYS - set(raw)
    if missing:
        raise _err("bad_shape", f"step 缺少键：{'、'.join(sorted(missing))}")

    purpose = _require_str(raw.get("purpose"), "purpose", max_len=_MAX_PURPOSE)
    sql = _require_str(raw.get("sql"), "sql", max_len=_MAX_SQL)

    # 🔴 可省。写空串 = 没写（⛔ 不因此拒步：模型常把可选字段留空）。
    intent_raw = raw.get("intent")
    intent = ""
    if intent_raw is not None:
        if not isinstance(intent_raw, str):
            raise _err("bad_shape", "`intent` 必须是字符串")
        intent = intent_raw.strip()
        if len(intent) > _MAX_INTENT:
            raise _err("bad_shape", f"`intent` 超过 {_MAX_INTENT} 字")

    params_raw = raw.get("params")
    if not isinstance(params_raw, dict):
        raise _err("bad_params", "params 必须是对象（没有参数就给 {}）")
    params: dict[str, Any] = {}
    for k, v in params_raw.items():
        if not isinstance(k, str) or not k.strip():
            raise _err("bad_params", "params 的键必须是非空字符串")
        if v is None or not isinstance(v, _SCALARS):
            raise _err("bad_params",
                       f"参数 '{k}' 只能是字符串/数字/布尔（收到 {type(v).__name__}）")
        params[k.strip()] = v

    advances = raw.get("advances_depth")
    if isinstance(advances, bool) or not isinstance(advances, int) or advances not in (0, 1):
        raise _err("bad_shape", "advances_depth 只能是 0 或 1")

    produces = raw.get("produces")
    if produces is None:
        produces = {}
    if not isinstance(produces, dict):
        raise _err("bad_produces", "produces 必须是对象")
    p_extra = set(produces) - _PRODUCES_KEYS
    if p_extra:
        raise _err("bad_produces", f"produces 有多余键：{'、'.join(sorted(p_extra))}")

    nodes_raw = produces.get("nodes") or []
    edges_raw = produces.get("edges") or []
    if not isinstance(nodes_raw, list) or not isinstance(edges_raw, list):
        raise _err("bad_produces", "produces.nodes / produces.edges 必须是数组")
    if len(nodes_raw) > 200 or len(edges_raw) > 500:
        raise _err("bad_produces", "单步声明超过上限（节点 200 / 边 500）")

    nodes = tuple(_parse_node(n, i) for i, n in enumerate(nodes_raw))

    # 🔴 `ref:"node"` 只认**图里已经算出来的**节点（历史步 + 种子）。
    # 同一步自己要产出的节点必须走 `{type, id_col}`——写成 `ref` 等于让程序
    # 去猜「这一列会产出哪个 id」，而那正是本设计拒绝的「程序替模型编关系」。
    edges = tuple(_parse_edge(e, i, known_node_ids) for i, e in enumerate(edges_raw))
    return Step(purpose=purpose, sql=sql, params=params, nodes=nodes, edges=edges,
                advances_depth=advances, intent=intent, raw=dict(raw))


def required_output_cols(step: Step) -> set[str]:
    """结果里必须出现的列：`id_col` / `label_col` / `attrs`。

    用途在 gates.py：执行后检查「声明的映射列到底有没有」——缺列说明模型写错了
    `AS` 别名，此时**不能**凭空补节点（⛔ 不猜）。
    """
    cols: set[str] = set()
    for n in step.nodes:
        cols.add(n.id_col.lower())
        if n.label_col:
            cols.add(n.label_col.lower())
    for e in step.edges:
        for ep in (e.source, e.target):
            if not ep.is_node_ref:
                if ep.id_col:
                    cols.add(ep.id_col.lower())
                if ep.label_col:
                    cols.add(ep.label_col.lower())
        cols.update(a.lower() for a in e.attrs)
    return cols


# ---------------------------------------------------------------- 参数落地


def bind_sql(sql: str, params: dict[str, Any], dialect: str | None = None) -> str:
    """把 `:name` 占位符换成字面量，返回**可执行**的那份 SQL。

    🔴 用 sqlglot 的 `exp.convert`（引号转义、数字/布尔类型都由它负责），
    ⛔ 不做字符串替换：`WHERE note = ':seed'` 里的冒号不是占位符。

    Raises:
        StepError(`bad_sql` / `bad_params`)：解析失败，或占位符与 `params` 键集合不等。
    """
    import sqlglot
    from sqlglot import exp

    try:
        parsed = sqlglot.parse(sql, read=dialect or None,
                               error_level=sqlglot.ErrorLevel.RAISE)
    except Exception as e:
        raise _err("bad_sql", f"SQL 解析失败：{str(e)[:200]}") from e
    # 🔴 必须 `parse` 全量再数语句，**不能** `parse_one`：后者会静默丢掉第二条
    #    （`SELECT 1; DELETE ...` 绑完只剩 `SELECT 1`，闸门看到的已经不是原文）。
    statements = [s for s in parsed if s is not None and not isinstance(s, exp.Semicolon)]
    if len(statements) != 1:
        raise _err("not_select", f"一次只允许一条语句（收到 {len(statements)} 条）")
    tree = statements[0]

    placeholders = [p.name for p in tree.find_all(exp.Placeholder)]
    want = set(placeholders)
    got = set(params)
    missing = want - got
    extra = got - want
    if missing:
        raise _err("bad_params", f"SQL 用到但 params 没给：{'、'.join(sorted(missing))}")
    if extra:
        raise _err("bad_params", f"params 里有 SQL 用不到的键：{'、'.join(sorted(extra))}")

    def _sub(node):
        if isinstance(node, exp.Placeholder):
            return exp.convert(params[node.name])
        return node

    return tree.transform(_sub).sql(dialect=dialect or None)
