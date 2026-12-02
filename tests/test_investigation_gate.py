"""串并硬门：时间窗 0=不限 / 空间三模式 / 空间级配置。

判据集中在**会静默错**的五处：

1. `0` 被 `or 180` / `max(1, …)` 吞回默认 ⇒ 用户选了「不限」却只扫 1 天；
2. `max_days=0` 让 `eligible()` 的 `abs(dt) > 0` 把所有对子挡掉；
3. 预分组在 `off` 模式仍按区县收敛 ⇒ 跨区县对子进不了硬门；
4. `district` 模式还看坐标 ⇒ 同区县但 3km 外被误挡；
5. 配置写坏一个值就把整个研判打挂（应回落默认）。

⚠️ 只跑本文件：`pytest tests/test_investigation_gate.py --no-cov`
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest


def _case(cid, *, district="A", days=0, lat=None, lon=None, ctype=1):
    return {"case_id": cid, "case_type": ctype, "district": district,
            "happen_time": datetime(2026, 1, 1) + timedelta(days=days),
            "latitude": lat, "longitude": lon}


def test_zero_days_means_unlimited_not_zero_window():
    from octoever.entity_graph.similarity import eligible

    a = _case(1, days=0)
    b = _case(2, days=900)
    assert not eligible(a, b, max_days=180)
    assert eligible(a, b, max_days=0), "0 必须是「不限」，不是「0 天内」"


def test_space_modes_radius_district_off():
    from octoever.entity_graph.similarity import eligible

    # 同区县但相距很远（约 100km）。
    a = _case(1, lat=30.0, lon=120.0)
    b = _case(2, lat=31.0, lon=121.0)
    assert not eligible(a, b, max_space_km=3.0, space_mode="radius")
    assert eligible(a, b, max_space_km=3.0, space_mode="district"), (
        "district 模式只按区县，不应被坐标距离挡住")
    assert eligible(a, b, space_mode="off")
    # off 模式不同区县也能过；district 必须同区县。
    c = _case(3, district="B", lat=30.0, lon=120.0)
    assert eligible(a, c, space_mode="off")
    assert not eligible(a, c, space_mode="district")


def test_build_candidates_zero_days_does_not_break_early():
    from octoever.entity_graph.similarity_candidates import build_candidates

    cases = [_case(1, days=0), _case(2, days=900)]
    res = build_candidates(
        cases, weights={"time": 1.0}, eps=0.0, min_pts=1,
        max_days=0, max_space_km=3.0, space_mode="off",
        dimensions=("time",), max_pairs_per_case=None)
    assert res["edge_count"] == 1, "max_days=0 时提前 break 把对子全丢了"


def test_gate_store_preserves_zero_and_falls_back_on_garbage():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    from octoever.utils.investigation_gate_store import get_gate_store, normalize

    assert normalize({"max_days": 0})["max_days"] == 0
    assert normalize({"max_days": "bad"})["max_days"] == 180
    assert normalize({"space_mode": "nope"})["space_mode"] == "radius"
    assert normalize({"space_km": 999})["space_km"] == 50.0
    # 类型门：空串 = 按领域包；非法值回落空串（⛔ 猜一个模式偷偷放宽硬门）。
    assert normalize({})["type_gate_mode"] == ""
    assert normalize({"type_gate_mode": "same_leaf"})["type_gate_mode"] == "same_leaf"
    assert normalize({"type_gate_mode": "transition"})["type_gate_mode"] == "transition"
    assert normalize({"type_gate_mode": "bogus"})["type_gate_mode"] == ""
    # 有向转换表：去空/去重/去掉自环；坏形状 ⇒ 空表。
    assert normalize({"transitions": {"a": ["b", "b", "", "a"]}})[
        "transitions"] == {"a": ("b",)}
    assert normalize({"transitions": "bad"})["transitions"] == {}
    assert normalize({"transitions": {"": ["b"]}})["transitions"] == {}

    s = get_meta_session()
    try:
        if s.query(Tenant).filter(Tenant.tenant_id == "t_gate").first() is None:
            s.add(Tenant(tenant_id="t_gate", name="t", database_url=""))
            s.commit()
    finally:
        s.close()
    store = get_gate_store()
    saved = store.save("t_gate", {"max_days": 0, "space_mode": "off",
                                  "space_km": 7.5,
                                  "type_gate_mode": "transition",
                                  "transitions": {"bk_a": ["bk_b"]}})
    assert saved == {"max_days": 0, "space_mode": "off", "space_km": 7.5,
                     "type_gate_mode": "transition",
                     "transitions": {"bk_a": ("bk_b",)}}
    assert store.get("t_gate") == saved


def test_spec_default_space_mode_is_radius():
    from octoever.entity_graph.domain_pack import SimilaritySpec

    assert SimilaritySpec().space_mode == "radius"
