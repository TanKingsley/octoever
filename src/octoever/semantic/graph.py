"""术语图谱 —— 节点/边的**唯一构造点**（运营侧只读视图）。

`GET /semantic/graph` 与子图聚焦（`?focus=&depth=`）都从这里出，⛔ 不要在路由里
另写一份画边逻辑：两处各算一次，会出现「图上少一根线、计数说 3」这种静默不一致。

🔴 三条口径（与 lint 分工明确，不是同一套判据）：

1. **边只在两端都存在时下发** —— 悬挂父 / 悬挂或自反互斥由 `lint` 报 error，
   ⛔ 图上不画指向空气的线（ECharts 按名字连边，凭空一条线会被静默丢弃）。
2. **节点只给画图字段** —— ⛔ 不下发 `definition` / `sql_fragment` / `expr`：
   此读面没有列级权限扫描，口径文本进这里等于开一个绕过裁列的后门。
3. **计数 = 实际画出来的边数**，不是库里的行数。
"""
from __future__ import annotations

from typing import Any, Iterable

#: 节点下发的键集合。测试逐字钉着；加键前先想清楚这一屏没有列级权限扫描。
NODE_KEYS = ("id", "name", "aliases", "category", "pack_id", "parent_id")


def _payload(nodes: list[dict], edges: list[dict]) -> dict:
    return {
        "nodes": nodes,
        "edges": edges,
        "counts": {
            "terms": len(nodes),
            "parent_edges": sum(1 for e in edges if e.get("kind") == "parent"),
            "exclusion_edges": sum(1 for e in edges if e.get("kind") == "exclusion"),
        },
    }


def build_graph(terms: Iterable[Any], exclusions: Iterable[Any]) -> dict:
    """全量术语图：节点 = 术语，边 = 上级 / 互斥。

    悬挂父在节点上就归一成空串（它现在就是顶层），与「实际会被渲染的父子关系」逐字一致。
    """
    term_list = list(terms or [])
    known = {t.id for t in term_list}

    nodes = [{
        "id": t.id,
        "name": t.name,
        "aliases": t.aliases or "",
        "category": t.category or "",
        "pack_id": t.pack_id or "",
        "parent_id": (t.parent_id if t.parent_id in known else ""),
    } for t in term_list]

    edges: list[dict] = []
    for t in term_list:
        if t.parent_id and t.parent_id in known:
            edges.append({"source": t.parent_id, "target": t.id, "kind": "parent"})
    for x in exclusions or []:
        if x.a_term_id in known and x.b_term_id in known and x.a_term_id != x.b_term_id:
            edges.append({"source": x.a_term_id, "target": x.b_term_id,
                          "kind": "exclusion", "reason": x.reason or ""})
    return _payload(nodes, edges)


def drop_isolated(graph: dict) -> dict:
    """去掉一条边都没有的节点（「术语关系」的默认视图）。

    🔴 **只在「不带 focus 的全量图」上调用**：聚焦到一个孤立术语时，种子本身没有边，
    先过滤会把它一起删掉 ⇒ 界面表现是「搜了术语，图却是空的」。带 focus 的路径
    （`subgraph()`）本来就已经把子图收窄到种子附近，不需要这一步。
    计数随过滤后的 nodes/edges 重算（同一条「计数=画出来的」纪律）。
    """
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    linked: set[str] = set()
    for e in edges:
        linked.add(e["source"])
        linked.add(e["target"])
    kept = [n for n in nodes if n["id"] in linked]
    kept_ids = {n["id"] for n in kept}
    return _payload(kept, [e for e in edges
                           if e["source"] in kept_ids and e["target"] in kept_ids])


def subgraph(graph: dict, seeds: Iterable[str], depth: int = 1) -> dict:
    """从若干术语出发，取 `depth` 跳内的连通子图（边按无向 BFS 走，父/互斥都算）。

    - 只保留**两端都在子图里**的边（同一条「不画空气」的纪律）；
    - `seeds` 含不存在的 id ⇒ 忽略；全部无效 ⇒ 空图（⛔ 不要退回全量，那会让
      「聚焦某术语」看起来像没生效）。
    """
    nodes_all = graph.get("nodes") or []
    edges_all = graph.get("edges") or []
    ids = {n["id"] for n in nodes_all}
    keep = {s for s in (seeds or []) if s in ids}
    if not keep:
        return _payload([], [])

    adj: dict[str, set[str]] = {}
    for e in edges_all:
        adj.setdefault(e["source"], set()).add(e["target"])
        adj.setdefault(e["target"], set()).add(e["source"])

    frontier = set(keep)
    for _ in range(max(0, int(depth))):
        nxt: set[str] = set()
        for n in frontier:
            nxt |= adj.get(n, set())
        nxt -= keep
        if not nxt:
            break
        keep |= nxt
        frontier = nxt

    nodes = [n for n in nodes_all if n["id"] in keep]
    edges = [e for e in edges_all if e["source"] in keep and e["target"] in keep]
    return _payload(nodes, edges)
