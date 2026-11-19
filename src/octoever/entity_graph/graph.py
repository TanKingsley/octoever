"""结果图谱：把每一步的行**按模型声明的 `produces`** 变成节点与边，并合并去重。

## 三条硬口径

1. 🔴 **未声明映射的结果不进图**：`step.produces` 没点名的列一律忽略。
   程序只在模型给的映射上做事，⛔ 不猜「这一列看起来像手机号就是节点」——
   猜错一次，整张图的语义就歪了，而且看不出歪在哪。
2. 🔴 **边只在两端节点都存在时才画**：先到的边进 `pending`，后续步补上端点时**自动补画**；
   到最后仍然缺端点的留在 `unresolved`，**不画、不计数**（同语义图纪律）。
3. 🔴 **计数 = 实际画出的**：合并、丢弃悬挂、截断之后的数量。⛔ 别拿 `produces` 声明的数量当计数。

## 为什么 pending 而不是直接丢

「先查号码、再查谁持有它」是正常顺序：第一步的边指向 `suspect:<id>`，而嫌疑人节点
第二步才产出。直接丢会把一条真实的「持有」关系永久抹掉，且**不报错**。
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from . import vocab
from .step import EdgeEndpoint, Step

__all__ = [
    "MAX_CUSTOM",
    "MAX_EDGES",
    "MAX_NODES",
    "MAX_PENDING",
    "ResultGraph",
    "merge_step",
]

MAX_NODES = 200
MAX_EDGES = 500
#: `custom` 单独计数，另有更紧的上限（防「什么都叫 custom」把图撑爆）。
MAX_CUSTOM = 20
#: 悬挂边最多挂这么久；超了直接丢并计数（防模型每步都产出无端点的边）。
MAX_PENDING = 500


@dataclass
class _Edge:
    id: str
    kind: str
    source: str
    target: str
    directed: bool = True
    label: str | None = None
    meaning: str | None = None
    attrs: dict[str, Any] = field(default_factory=dict)
    provenance: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "kind": self.kind,
            "source": self.source,
            "target": self.target,
            "directed": self.directed,
            "attrs": dict(self.attrs),
            "provenance": list(self.provenance),
        }
        if self.kind == vocab.CUSTOM_KIND:
            d["label"] = self.label
            d["meaning"] = self.meaning
            d["custom"] = True
        else:
            strength = _strength_dict(self.kind, self.attrs)
            if strength is not None:
                d["strength"] = strength
        return d


def _strength_dict(kind: str, attrs: dict) -> dict | None:
    """边声明的强度属性 → `{"attr","unit","value"}`；缺值/非数值 ⇒ `None`。

    🔴 **不画成 0**：0 表示「量最小」，缺席表示「这条边没带这个量」——
    两者在证据链上是相反的意思。🔴 不同 kind 的 unit 不同，前端必须按 kind 分组比。
    """
    spec = vocab.strength_of(kind)
    if not spec:
        return None
    attr, unit = spec
    value = attrs.get(attr)
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return {"attr": attr, "unit": unit, "value": value}


class ResultGraph:
    """一张结果图。`nodes` / `edges` / `custom_edges` 三本账分开记。"""

    def __init__(self, *, max_nodes: int = MAX_NODES, max_edges: int = MAX_EDGES,
                 max_custom: int = MAX_CUSTOM, max_pending: int = MAX_PENDING):
        self.max_nodes = max(1, int(max_nodes))
        self.max_edges = max(1, int(max_edges))
        self.max_custom = max(0, int(max_custom))
        self.max_pending = max(1, int(max_pending))
        self.nodes: dict[str, dict] = {}
        self.edges: dict[str, _Edge] = {}
        self.custom_edges: dict[str, _Edge] = {}
        self.pending: dict[str, _Edge] = {}
        self.dropped_nodes = 0
        self.dropped_edges = 0
        self.dropped_custom = 0
        self.label_conflicts: list[dict] = []
        self.attr_conflicts: list[dict] = []

    # ------------------------------------------------------------ 读

    def node_ids(self) -> set[str]:
        return set(self.nodes)

    def has_node(self, node_id: str) -> bool:
        return node_id in self.nodes

    # ------------------------------------------------------------ 写

    def add_node(self, node_id: str, *, node_type: str, label: Any = None,
                 step_id: int, row_ref: Any = None) -> bool:
        """加/合并一个节点。返回 `True` = 已加入（新或合并），`False` = 超上限丢弃。"""
        existing = self.nodes.get(node_id)
        prov = {"step_id": int(step_id), "row_ref": row_ref}
        if existing is not None:
            existing["provenance"].append(prov)
            new_label = None if label is None else str(label).strip()
            if new_label and not existing["label"]:
                existing["label"] = new_label
            elif new_label and existing["label"] and new_label != existing["label"]:
                # ⛔ 不覆盖：先到的 label 就是这条数据的「主称呼」，后到的记冲突供审计
                self.label_conflicts.append({
                    "id": node_id, "kept": existing["label"], "seen": new_label,
                    "step_id": int(step_id)})
            # 🔴 合并**不会**解锁悬挂边（没有新节点）⇒ 不在这里重试，否则每行 O(pending)
            return True
        if len(self.nodes) >= self.max_nodes:
            self.dropped_nodes += 1
            return False
        text = "" if label is None else str(label).strip()
        self.nodes[node_id] = {
            "id": node_id,
            "type": (node_type or node_id.split(":", 1)[0]),
            "label": text or node_id.split(":", 1)[-1],
            "provenance": [prov],
        }
        self._retry_pending()
        return True

    def add_edge(self, kind: str, source: str, target: str, *,
                 attrs: dict[str, Any] | None = None, step_id: int,
                 row_ref: Any = None, label: str | None = None,
                 meaning: str | None = None, directed: bool | None = None) -> str:
        """加/合并一条边。

        Returns:
            `"added"` / `"merged"` / `"pending"`（端点未就绪）/ `"dropped"`（超上限）
        """
        ek = vocab.edge_kind(kind)
        k = str(kind or "").strip().lower()
        is_custom = ek is not None and ek.key == vocab.CUSTOM_KIND
        if is_custom:
            eid = f"{k}|{label or ''}|{source}|{target}"
            book = self.custom_edges
            cap = self.max_custom
        else:
            _, s, t = vocab.edge_merge_key(k, source, target)
            source, target = s, t
            eid = f"{k}|{source}|{target}"
            book = self.edges
            cap = self.max_edges

        prov = {"step_id": int(step_id), "row_ref": row_ref}
        existing = book.get(eid) or self.pending.get(eid)
        if existing is not None:
            existing.provenance.append(prov)
            self._merge_attrs(existing, attrs or {})
            if not existing.directed and directed is not None:
                existing.directed = False
            return "merged"

        if len(book) >= cap:
            if is_custom:
                self.dropped_custom += 1
            else:
                self.dropped_edges += 1
            return "dropped"

        edge = _Edge(
            id=eid, kind=k, source=str(source), target=str(target),
            directed=bool(ek.directed) if (ek is not None and not is_custom) else bool(directed if directed is not None else True),
            label=label, meaning=meaning,
            attrs=dict(attrs or {}), provenance=[prov],
        )
        if source not in self.nodes or target not in self.nodes:
            if len(self.pending) >= self.max_pending:
                if is_custom:
                    self.dropped_custom += 1
                else:
                    self.dropped_edges += 1
                return "dropped"
            self.pending[eid] = edge
            return "pending"
        book[eid] = edge
        return "added"

    def _merge_attrs(self, edge: _Edge, new_attrs: dict[str, Any]) -> None:
        ek = vocab.edge_kind(edge.kind)
        for key, value in new_attrs.items():
            mode = "first"
            if ek is not None and ek.key != vocab.CUSTOM_KIND:
                mode = ek.attrs.get(key, "first")
            elif ek is not None:
                # custom：两边都是数字才相加，其余保留首个（⛔ 不猜语义）
                mode = "sum" if isinstance(value, (int, float)) else "first"
            before = edge.attrs.get(key)
            merged = vocab.merge_attr(mode, before, value)
            if merged == before and before is not None and value != before:
                self.attr_conflicts.append({
                    "edge": edge.id, "attr": key, "kept": before, "seen": value})
            edge.attrs[key] = merged

    def _retry_pending(self) -> None:
        """每加一个节点就试一次：把已有两端的悬挂边转正（顺序无关）。"""
        if not self.pending:
            return
        for eid, edge in list(self.pending.items()):
            if edge.source in self.nodes and edge.target in self.nodes:
                book = self.custom_edges if edge.kind == vocab.CUSTOM_KIND else self.edges
                cap = self.max_custom if edge.kind == vocab.CUSTOM_KIND else self.max_edges
                if len(book) >= cap:
                    continue
                book[eid] = edge
                self.pending.pop(eid, None)

    # ------------------------------------------------------------ 出

    def to_dict(self) -> dict:
        degree: dict[str, int] = {nid: 0 for nid in self.nodes}
        for book in (self.edges, self.custom_edges):
            for edge in book.values():
                for nid in (edge.source, edge.target):
                    if nid in degree:
                        degree[nid] += 1
        why: list[str] = []
        if self.dropped_nodes:
            why.append("nodes")
        if self.dropped_edges:
            why.append("edges")
        if self.dropped_custom:
            why.append("custom")
        return {
            "nodes": [
                {**n, "degree": degree.get(n["id"], 0)}
                for n in self.nodes.values()
            ],
            "edges": [e.to_dict() for e in self.edges.values()],
            "custom_edges": [e.to_dict() for e in self.custom_edges.values()],
            "unresolved": [
                {"id": e.id, "kind": e.kind, "source": e.source, "target": e.target,
                 "provenance": list(e.provenance)}
                for e in self.pending.values()
            ],
            "truncated": {
                "nodes": bool(self.dropped_nodes),
                "edges": bool(self.dropped_edges or self.dropped_custom),
                "why": why,
            },
            "dropped": {
                "nodes": self.dropped_nodes,
                "edges": self.dropped_edges,
                "custom": self.dropped_custom,
            },
            "counts": {
                "nodes": len(self.nodes),
                "edges": len(self.edges),
                "custom_edges": len(self.custom_edges),
                "unresolved": len(self.pending),
            },
            "label_conflicts": list(self.label_conflicts),
            "attr_conflicts": list(self.attr_conflicts),
        }


# ---------------------------------------------------------------- 一步 → 图


def _row_get(row: dict, col: str | None) -> Any:
    if not col:
        return None
    if col in row:
        return row[col]
    low = col.lower()
    for k, v in row.items():
        if str(k).lower() == low:
            return v
    return None


def _row_ref(row: dict, idx: int, id_col: str | None = None) -> str:
    """行引用：优先用映射列的值（人能对上号），否则用行号。"""
    val = _row_get(row, id_col) if id_col else None
    if val not in (None, ""):
        return str(val)[:64]
    return f"#{idx}"


def _endpoint_node(ep: EdgeEndpoint, row: dict, idx: int) -> tuple[str, str, str] | None:
    """返回 `(node_id, type, label)`；值缺失 ⇒ `None`（该行这一端接不上）。"""
    if ep.is_node_ref:
        parsed = vocab.split_node_id(ep.node_id or "")
        if parsed is None:
            return None
        return ep.node_id, parsed[0], parsed[1]
    node_id = vocab.make_node_id(ep.type or "", _row_get(row, ep.id_col))
    if node_id is None:
        return None
    ntype = node_id.split(":", 1)[0]
    label = _row_get(row, ep.label_col) if ep.label_col else None
    if label in (None, ""):
        label = _row_get(row, ep.id_col)
    return node_id, ntype, "" if label is None else str(label)


def merge_step(graph: ResultGraph, step: Step, rows: Iterable[dict], *,
               step_id: int) -> dict:
    """把一步的结果按 `produces` 并进图，返回本步的增量（供 `graph_delta` 事件）。"""
    added_nodes: list[str] = []
    merged_nodes: list[str] = []
    added_edges: list[str] = []
    merged_edges: list[str] = []
    pending_edges: list[str] = []
    dropped_edges: list[str] = []

    for idx, row in enumerate(rows):
        ref = _row_ref(row, idx, step.nodes[0].id_col if step.nodes else None)

        # ① step.nodes 显式声明的节点
        for spec in step.nodes:
            value = _row_get(row, spec.id_col)
            node_id = vocab.make_node_id(spec.type, value)
            if node_id is None:
                continue
            label = _row_get(row, spec.label_col) if spec.label_col else value
            existed = graph.has_node(node_id)
            ok = graph.add_node(node_id, node_type=spec.type, label=label,
                                step_id=step_id, row_ref=ref)
            if not ok:
                continue
            (merged_nodes if existed else added_nodes).append(node_id)

        # ② 边：两端用列时，那些列**隐含**节点（不必在 nodes 里重复声明）
        for es in step.edges:
            src = _endpoint_node(es.source, row, idx)
            tgt = _endpoint_node(es.target, row, idx)
            if src is None or tgt is None:
                continue
            for node_id, ntype, label in (src, tgt):
                existed = graph.has_node(node_id)
                if not graph.add_node(node_id, node_type=ntype, label=label,
                                      step_id=step_id, row_ref=ref):
                    continue
                (merged_nodes if existed else added_nodes).append(node_id)
            attrs = {a: _row_get(row, a) for a in es.attrs}
            status = graph.add_edge(
                es.kind, src[0], tgt[0], attrs=attrs, step_id=step_id,
                row_ref=ref, label=es.label, meaning=es.meaning,
                directed=es.directed,
            )
            if status == "added":
                added_edges.append(_edge_id(es.kind, src[0], tgt[0], es.label))
            elif status == "merged":
                merged_edges.append(_edge_id(es.kind, src[0], tgt[0], es.label))
            elif status == "pending":
                pending_edges.append(_edge_id(es.kind, src[0], tgt[0], es.label))
            else:
                dropped_edges.append(_edge_id(es.kind, src[0], tgt[0], es.label))

    return {
        "step_id": int(step_id),
        "added_nodes": _uniq(added_nodes),
        "merged_nodes": _uniq(merged_nodes),
        "added_edges": _uniq(added_edges),
        "merged_edges": _uniq(merged_edges),
        "pending_edges": _uniq(pending_edges),
        "dropped_edges": _uniq(dropped_edges),
    }


def _edge_id(kind: str, source: str, target: str, label: str | None) -> str:
    k = str(kind or "").strip().lower()
    if k == vocab.CUSTOM_KIND:
        return f"{k}|{label or ''}|{source}|{target}"
    _, s, t = vocab.edge_merge_key(k, source, target)
    return f"{k}|{s}|{t}"


def _uniq(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        if it not in seen:
            seen.add(it)
            out.append(it)
    return out
