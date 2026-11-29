"""串并案（E6）：在**结果图**上找「同一个实体连着多起案件」的组。

## 判据（v1，刻意保守）

- **桥** = 身份类节点（号码 / 账户 / 设备 / 银行卡）；
- 桥的**挂靠成员** = 通过身份关系边连到桥上的嫌疑/受害人/账户/设备
  （`holds_phone` / `owns_account` / `binds_phone` / `uses_device` /
  `account_card` / `shares_*`）；
- 🔴🔴 **⛔ 不走 `transfers` / `calls`**：转账与通话是**行为**关系，不是身份关系 ——
  只要把它们算进连通性，资金链很快把所有账户连成一个巨组（几乎"人人都是同伙"），
  误报比不做更糟（路线图 §6：「串并案错了比不做更糟」）。
- 桥的**案件集合** = 桥自身直连的 case 节点 ∪ 挂靠成员直连的 case 节点；
  **≥2 起**才算跨案（1 起只是同案内部共享，不是串并案）；
- 共享同一成员的桥**合并**成一个组（号码 + 账户同时共用 ⇒ 同一个团伙）。

## 不做的事

- 不查库、不调模型：只读结果图（确定性）。
- 不判断"是不是真同伙"：输出的是**候选分组**，路线图明确要求人工确认。
- 不改节点载荷：分组只进 `done.clusters`，由前端决定怎么画
  （节点可以同时属于多个组，⛔ 在后端替它挑一个）。
"""

from __future__ import annotations

import hashlib
from typing import Any

from .graph import ResultGraph

__all__ = ["ATTACH_KINDS", "IDENTITY_TYPES", "MAX_CLUSTERS", "cluster_id", "find"]


#: 桥节点的类型（身份实体）。
IDENTITY_TYPES = frozenset({"phone", "account", "device", "card"})

#: 身份关系边（挂靠/共用）。🔴 行为边（transfers / calls / pays）刻意不在其中。
ATTACH_KINDS = frozenset({
    "holds_phone", "owns_account", "binds_phone", "uses_device",
    "account_card", "shares_account", "shares_phone", "shares_device",
})

#: 一次最多报多少个组（渲染与阅读上限；超出的如实计数，⛔ 静默截断）。
MAX_CLUSTERS = 20

_TYPE_LABEL = {"phone": "号码", "account": "账户", "device": "设备", "card": "银行卡"}


def _adj(graph: ResultGraph) -> dict[str, list[tuple[str, str]]]:
    """无向邻接表：`node → [(邻居 id, 边 kind)]`。只看标准边（⛔ custom）。"""
    adj: dict[str, list[tuple[str, str]]] = {}
    for e in graph.edges.values():
        adj.setdefault(e.source, []).append((e.target, e.kind))
        adj.setdefault(e.target, []).append((e.source, e.kind))
    return adj


def _cases_of(node_id: str, nodes: dict[str, dict],
              adj: dict[str, list[tuple[str, str]]]) -> set[str]:
    """节点**直连**的案件节点（任意 kind，只要对端是 `case` 类型）。"""
    out: set[str] = set()
    for other, _kind in adj.get(node_id, ()):
        if (nodes.get(other) or {}).get("type") == "case":
            out.add(other)
    return out


def cluster_id(node_ids: set[str] | list[str] | tuple[str, ...]) -> str:
    """稳定簇 id：`sha1(排序后的成员 id)[:8]`。

    成员增减 ⇒ 另一个簇。现有决策表只认这个形状，S2 的 `feature_similar` 簇
    必须逐字复用（⛔ 另起一套 id 规则）。
    """
    digest = hashlib.sha1("|".join(sorted(node_ids)).encode()).hexdigest()[:8]
    return f"cluster:{digest}"


_cluster_id = cluster_id


class _UF:
    def __init__(self) -> None:
        self.parent: dict[int, int] = {}

    def find(self, i: int) -> int:
        self.parent.setdefault(i, i)
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def find(graph: ResultGraph) -> dict[str, Any]:
    """返回 `{"clusters": [...], "truncated": n}`；无跨案共享时 `clusters` 为空。

    每组：`{id, label, type, nodes, cases, bridges, size}`。
    🔴 `nodes` 里含桥本身与挂靠成员；`cases` 至少 2 个（1 起的组**不报**）。
    """
    nodes = graph.nodes
    adj = _adj(graph)

    bridges: list[dict] = []
    for nid, node in nodes.items():
        if node.get("type") not in IDENTITY_TYPES:
            continue
        members: set[str] = set()
        for other, kind in adj.get(nid, ()):
            if kind in ATTACH_KINDS and other in nodes:
                members.add(other)
        if not members:
            continue
        cases = _cases_of(nid, nodes, adj)
        for m in members:
            cases |= _cases_of(m, nodes, adj)
        if len(cases) >= 2:
            bridges.append({"id": nid, "type": node.get("type"), "members": members,
                            "cases": cases})

    uf = _UF()
    for i in range(len(bridges)):
        uf.find(i)
    for i in range(len(bridges)):
        for j in range(i + 1, len(bridges)):
            a, b = bridges[i], bridges[j]
            if (a["members"] & b["members"]
                    or a["id"] in b["members"] or b["id"] in a["members"]):
                uf.union(i, j)

    grouped: dict[int, list[dict]] = {}
    for i, b in enumerate(bridges):
        grouped.setdefault(uf.find(i), []).append(b)

    out: list[dict] = []
    for group in grouped.values():
        node_ids: set[str] = set()
        cases: set[str] = set()
        for b in group:
            node_ids.add(b["id"])
            node_ids |= b["members"]
            cases |= b["cases"]
        if len(cases) < 2:          # 防空：合并后仍至少 2 起
            continue
        kinds = {b["type"] for b in group}
        kind = group[0]["type"]
        # 🔴 多个不同类型的桥合并时（号码 + 账户同时共用）不能只报第一种 ——
        # 那会让 3 起案件被读成"只靠号码串起来的"。
        what = (_TYPE_LABEL.get(kind, "实体") if len(kinds) == 1 else "实体")
        label = f"共用{what} · {len(cases)} 起案件"
        out.append({
            "id": _cluster_id(node_ids),
            "label": label,
            "type": kind,
            "nodes": sorted(node_ids),
            "cases": sorted(cases),
            "bridges": [{"id": b["id"], "type": b["type"],
                         "cases": sorted(b["cases"])} for b in group],
            "size": len(node_ids),
        })

    out.sort(key=lambda c: (-len(c["cases"]), -c["size"], c["id"]))
    truncated = max(0, len(out) - MAX_CLUSTERS)
    return {"clusters": out[:MAX_CLUSTERS], "truncated": truncated}
