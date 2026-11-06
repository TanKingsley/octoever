"""离线地图包读取面（``utils/map_registry.py``）的形状与降级。

用临时目录造包：``data/maps/`` 是 gitignore 的，测试**不能**依赖真包存在
（CI 上没有杭州那 4MB）。这里钉三件事：
· 只认 manifest 登记过的城市代码（路径穿越进不来）；
· 缺文件 / 坏 JSON 按"这一份没有"降级，⛔ 不抛；
· 区县面 / 乡镇面 / 缺边界清单的形状，前端与导出都按它消费。
"""

from __future__ import annotations

import json

import pytest

from octoever.utils import map_registry as mr

GEOM = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.2, 30.0], [120.2, 30.2],
                     [120.0, 30.2], [120.0, 30.0]]],
}
GEOM2 = {
    "type": "Polygon",
    "coordinates": [[[120.2, 30.0], [120.4, 30.0], [120.4, 30.2],
                     [120.2, 30.2], [120.2, 30.0]]],
}


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def pack_dir(tmp_path, monkeypatch):
    root = tmp_path / "maps"
    city = root / "demo"
    _write(city / "manifest.json", {
        "schema": 1,
        "city": {"code": "9901", "name": "示例市"},
        "province": {"code": "990000", "name": "示例省"},
        "crs": "WGS84",
        "generated_at": "2026-11-05T00:00:00+00:00",
        "stats": {"official_towns": 3, "matched": 2, "missing": 1},
        "districts": [
            {"code": "990101", "name": "东区"},
            {"code": "990102", "name": "西区"},
        ],
    })
    _write(city / "990101.json", {
        "code": "990101", "name": "东区", "geometry": GEOM,
        "towns": [{"code": "990101001", "name": "东湖街道", "geometry": GEOM}],
        "missing": [{"code": "990101002", "name": "开发区"}],
        "osm_only": [],
    })
    _write(city / "990102.json", {
        "code": "990102", "name": "西区", "geometry": GEOM2,
        "towns": [],
        "missing": [],
        "osm_only": [{"osm_id": 1, "osm_name": "围垦区", "level": 8,
                      "geometry": GEOM2}],
    })
    monkeypatch.setattr(mr, "maps_dir", lambda: root)
    mr.clear_cache()
    yield root
    mr.clear_cache()


def test_installed_lists_manifest_summary(pack_dir):
    rows = mr.installed()
    assert len(rows) == 1
    assert rows[0]["key"] == "9901"
    assert rows[0]["city"] == "示例市"
    assert rows[0]["towns"] == 2


def test_get_pack_builds_both_layers_and_missing(pack_dir):
    pack = mr.get_pack("9901")
    assert pack is not None
    assert pack["city"] == "示例市"
    assert pack["attribution"] == "© OpenStreetMap contributors"
    assert len(pack["districts"]["features"]) == 2
    names = {f["properties"]["name"] for f in pack["towns"]["features"]}
    assert names == {"东湖街道", "围垦区"}          # 官方匹配 + OSM 额外单元
    assert pack["missing"] == [{"name": "开发区", "district": "东区"}]
    (x0, y0), (x1, y1) = pack["bounds"]
    assert x0 == pytest.approx(120.0) and x1 == pytest.approx(120.4)


def test_get_pack_rejects_non_manifest_keys(pack_dir):
    """🔴 路径穿越与"随便一个数字"都必须进不来 —— 只认 manifest 登记过的键。"""
    assert mr.get_pack("../demo") is None
    assert mr.get_pack("9902") is None
    assert mr.get_pack("") is None


def test_get_pack_skips_broken_district_file(pack_dir):
    """单个区县文件坏了 ⇒ 那一份没有，其余照旧（⛔ 不整包 500）。"""
    (pack_dir / "demo" / "990101.json").write_text("{坏 JSON", encoding="utf-8")
    mr.clear_cache()
    pack = mr.get_pack("9901")
    assert pack is not None
    assert [f["properties"]["name"] for f in pack["districts"]["features"]] == ["西区"]


def test_missing_dir_is_empty_not_error(tmp_path, monkeypatch):
    monkeypatch.setattr(mr, "maps_dir", lambda: tmp_path / "nope")
    mr.clear_cache()
    assert mr.installed() == []
    assert mr.get_pack("9901") is None
