"""串并案 S2：手写、确定性的 DBSCAN（稀疏邻域版）。

## 为什么不是 sklearn / ST-DBSCAN

- v1 没有经纬度 ⇒ 没有真正的空间半径；「受约束 DBSCAN」的约束已经在
  `similarity.eligible()` 里做掉（同类型 / 同区县 / 时间窗），这里只负责
  **在候选图上找连通分量**。
- 候选图是稀疏的（每案最多 `max_pairs_per_case` 条边）⇒ 不需要 BallTree，
  也不需要 1 万 × 1 万的相似度矩阵。输入就是邻接表，O(V+E)。
- 无随机性：节点 / 邻居都排序，同一张图跑两遍逐字一致。

## `min_pts` 口径

**含自身**：`1 + len(邻居) >= min_pts` 才是核心点。默认 2 ⇒ 有一条边即可成核，
与 DBSCAN 常见口径一致。`min_pts=1` 时所有点都是核心点。

## 边界点

核心点扩簇时，邻域里的非核心点作为边界点并入**第一个**扩到它的簇；
后到的另一个核心点若已 visited，不会再起新簇。这是经典 DBSCAN 的确定性简化，
对「候选并案」足够，且不会把噪声悄悄连成巨簇。
"""

from __future__ import annotations

from collections import deque
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = ["DBSCANResult", "dbscan"]


@dataclass(frozen=True)
class DBSCANResult:
    clusters: tuple[tuple[Any, ...], ...]
    noise: tuple[Any, ...]
    core: tuple[Any, ...]


def _sort_key(value: Any):
    # 同类型（int/str）按自然序；混合类型用类型名隔开，避免 TypeError。
    return (type(value).__name__, value)


def _adjacency(neighbors: Mapping[Hashable, Iterable[Hashable]]) -> dict[Any, set[Any]]:
    adj: dict[Any, set[Any]] = {}
    for node, nbrs in neighbors.items():
        adj.setdefault(node, set())
        for other in nbrs:
            if other == node:
                continue
            adj[node].add(other)
            adj.setdefault(other, set()).add(node)
    return adj


def dbscan(neighbors: Mapping[Hashable, Iterable[Hashable]], *,
           min_pts: int = 2) -> DBSCANResult:
    """稀疏邻域 DBSCAN。

    `neighbors` 可以不对称；内部先对称化。节点必须是可排序的（int/str），
    返回值按节点自然序排好，确保两遍一致。
    """
    if min_pts < 1:
        raise ValueError("min_pts 必须 >= 1")
    adj = _adjacency(neighbors)
    nodes = sorted(adj, key=_sort_key)
    core = {n for n in nodes if 1 + len(adj[n]) >= min_pts}

    visited: set[Any] = set()
    clusters: list[tuple[Any, ...]] = []
    for start in nodes:
        if start in visited or start not in core:
            continue
        visited.add(start)
        queue: deque[Any] = deque([start])
        members: list[Any] = []
        while queue:
            node = queue.popleft()
            members.append(node)
            for other in sorted(adj[node], key=_sort_key):
                if other in visited:
                    continue
                visited.add(other)
                if other in core:
                    queue.append(other)
                else:
                    members.append(other)
        clusters.append(tuple(sorted(members, key=_sort_key)))

    clusters.sort(key=lambda c: _sort_key(c[0]))
    noise = tuple(n for n in nodes if n not in visited)
    return DBSCANResult(
        clusters=tuple(clusters),
        noise=noise,
        core=tuple(sorted(core, key=_sort_key)),
    )
