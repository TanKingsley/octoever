"""S7 空间硬门：球面距离、坐标解析、有坐标走半径/缺坐标降级回区县。纯函数。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from octoever.entity_graph.geo import haversine_km, parse_coord
from octoever.entity_graph.similarity import distance_km, eligible, pair_score
from octoever.entity_graph.similarity_candidates import candidate_edges
from octoever.entity_graph.similarity_features import extract_features


def _case(cid: int, district: str, lat=None, lon=None, **extra) -> dict:
    case = {
        "case_id": cid, "case_type": 1, "district": district, "city": "杭州市",
        "happen_time": datetime(2026, 5, 1, 10, 0),  # noqa: DTZ001
        "text": "刷单返利 垫付资金",
        "method_tokens": ["刷单", "返利", "垫付"],
    }
    case.update(extra)
    if lat is not None:
        case["latitude"] = lat
    if lon is not None:
        case["longitude"] = lon
    return case


# ---- 球面距离 / 坐标解析 ----


def test_haversine_known_latitude_degree():
    assert haversine_km(30.0, 120.0, 30.0, 120.0) == pytest.approx(0.0)
    # 同经度、纬度差 1° ≈ 111.19 km
    assert haversine_km(30.0, 120.0, 31.0, 120.0) == pytest.approx(111.19, rel=0.01)
    # 对称
    assert haversine_km(30.0, 120.0, 31.0, 120.0) == pytest.approx(
        haversine_km(31.0, 120.0, 30.0, 120.0))


@pytest.mark.parametrize("value,limit,expected", [
    ("120.15", 180.0, 120.15),
    (Decimal("30.25"), 90.0, 30.25),
    (30, 90.0, 30.0),
    (None, 90.0, None),
    ("", 90.0, None),
    ("abc", 90.0, None),
    (float("nan"), 90.0, None),
    (float("inf"), 90.0, None),
    (90.5, 90.0, None),
    (180.5, 180.0, None),
])
def test_parse_coord_bounds(value, limit, expected):
    assert parse_coord(value, limit=limit) == expected


# ---- 距离 / 硬门 ----


def test_distance_km_needs_all_four_values():
    a = _case(1, "西湖区", 30.259, 120.13)
    b = _case(2, "西湖区", 30.26, 120.13)
    assert distance_km(a, b) == pytest.approx(0.111, abs=0.01)
    assert distance_km(a, _case(3, "西湖区")) is None  # 缺坐标


def test_geo_gate_overrides_district_when_coordinates_present():
    # 不同区县，但两点相距约 0.55 km ⇒ 有坐标时按半径进；缺半径则降级回区县被挡。
    a = _case(1, "西湖区", 30.2590, 120.1300)
    b = _case(2, "上城区", 30.2600, 120.1350)
    assert eligible(a, b, max_space_km=3.0) is True
    assert eligible(a, b, max_space_km=None) is False


def test_geo_gate_rejects_same_district_far_apart():
    # 同区县但相距 ≈ 48 km ⇒ 有坐标时拒绝（坐标是真值，不被区县名掩盖）。
    a = _case(1, "西湖区", 30.2590, 120.1300)
    b = _case(2, "西湖区", 30.2590, 120.6300)
    assert eligible(a, b, max_space_km=3.0) is False


def test_missing_coordinates_fall_back_to_district():
    a = _case(1, "西湖区")
    b_same = _case(2, "西湖区")
    b_other = _case(3, "上城区")
    assert eligible(a, b_same, max_space_km=3.0) is True
    assert eligible(a, b_other, max_space_km=3.0) is False


def test_geo_cannot_bypass_type_or_time_gate():
    a = _case(1, "西湖区", 30.259, 120.13)
    b = _case(2, "上城区", 30.2591, 120.1301, case_type=2)
    assert eligible(a, b, max_space_km=3.0) is False
    c = _case(3, "上城区", 30.2591, 120.1301,
              happen_time=datetime(2027, 5, 1, 10, 0))  # noqa: DTZ001
    assert eligible(a, c, max_space_km=3.0) is False


# ---- 特征 / 打分 / 候选 ----


def test_extract_features_reads_coordinate_columns():
    row = {
        "case_id": 1, "case_type": 1,
        "crime_address": "浙江省杭州市西湖区文一西路 1 号",
        "latitude": Decimal("30.25"), "longitude": "120.15",
    }
    f = extract_features(row)
    assert f["latitude"] == pytest.approx(30.25)
    assert f["longitude"] == pytest.approx(120.15)


def test_extract_features_bad_coordinates_become_none():
    row = {
        "case_id": 1, "case_type": 1,
        "crime_address": "浙江省杭州市西湖区文一西路 1 号",
        "latitude": "坏值", "longitude": 999.0,
    }
    f = extract_features(row)
    assert f["latitude"] is None
    assert f["longitude"] is None


def test_pair_score_reports_distance_and_mode():
    a = _case(1, "西湖区", 30.259, 120.13)
    b = _case(2, "上城区", 30.259, 120.14)
    geo = pair_score(a, b)
    assert geo["spatial_mode"] == "geo"
    assert geo["distance_km"] == pytest.approx(0.963, abs=0.01)
    plain = pair_score(a, _case(3, "西湖区"))
    assert plain["spatial_mode"] == "district"
    assert plain["distance_km"] is None


def test_candidate_edges_uses_geo_radius():
    a = _case(1, "西湖区", 30.2590, 120.1300)
    b = _case(2, "上城区", 30.2600, 120.1350)  # 不同区县，相距约 0.55 km
    out = candidate_edges([a, b], top_n=1, max_space_km=3.0)
    assert out["edge_count"] == 1
    assert out["edges"][0]["spatial_mode"] == "geo"
    assert out["params"]["max_space_km"] == 3.0
    # 不给半径 ⇒ 降级回区县，跨区县对被挡掉
    assert candidate_edges([a, b], top_n=1, max_space_km=None)["edge_count"] == 0
