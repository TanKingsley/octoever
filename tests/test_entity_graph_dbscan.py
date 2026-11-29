"""S2 DBSCAN：噪声 / 最小点数 / 对称化 / 顺序无关。纯函数，不连库。"""
from __future__ import annotations

import pytest

from octoever.entity_graph.dbscan import dbscan


def test_two_node_cluster_and_noise() -> None:
    out = dbscan({1: [2], 2: [1], 3: []}, min_pts=2)
    assert out.clusters == ((1, 2),)
    assert out.noise == (3,)
    assert out.core == (1, 2)


def test_min_pts_changes_core_and_noise() -> None:
    # 中心 1 度 2；min_pts=3 时 1 是核心点，2/3 是边界点 ⇒ 一个簇。
    graph = {1: [2, 3], 2: [1], 3: [1]}
    assert dbscan(graph, min_pts=3).clusters == ((1, 2, 3),)
    # min_pts=4 时无人成核 ⇒ 全是噪声。
    out = dbscan(graph, min_pts=4)
    assert out.clusters == ()
    assert out.noise == (1, 2, 3)
    assert out.core == ()


def test_min_pts_one_makes_every_component_a_cluster() -> None:
    out = dbscan({1: [2], 2: [1], 3: []}, min_pts=1)
    assert out.clusters == ((1, 2), (3,))
    assert out.noise == ()


def test_asymmetric_input_is_symmetrized() -> None:
    out = dbscan({1: [2]}, min_pts=2)
    assert out.clusters == ((1, 2),)
    assert out.noise == ()


def test_self_loop_is_ignored() -> None:
    out = dbscan({1: [1], 2: []}, min_pts=2)
    assert out.clusters == ()
    assert out.noise == (1, 2)


def test_order_and_edge_direction_do_not_matter() -> None:
    a = dbscan({1: [2, 3], 2: [1], 3: [1, 4], 4: [3]}, min_pts=2)
    b = dbscan({4: [3], 3: [1, 4], 2: [1], 1: [3, 2]}, min_pts=2)
    assert a == b
    assert a.clusters == ((1, 2, 3, 4),)


def test_border_attaches_once() -> None:
    # 1-2 与 3-2：2 是核心点，1/3 是边界点，全部一个簇。
    out = dbscan({1: [2], 2: [1, 3], 3: [2]}, min_pts=2)
    assert out.clusters == ((1, 2, 3),)
    assert out.noise == ()


def test_invalid_min_pts() -> None:
    with pytest.raises(ValueError):
        dbscan({}, min_pts=0)
