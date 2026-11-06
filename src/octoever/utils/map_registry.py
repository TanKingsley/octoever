"""离线地图包（``data/maps/``）的**唯一读取入口**。

## 为什么要有这一层

地图边界是几十 MB 的 GeoJSON，**不入库**（``data/maps/`` 在 ``.gitignore`` 里），
运行时只读磁盘。读它的地方有三处：对话屏（走 HTTP 给浏览器）、导出件
（``chart_render`` 在 chromium 里 ``registerMap``）、报告向导。三处各自拼路径、
各自处理"包不在"的降级 ⇒ 迟早出现「对话里能看、导出的 PNG 里是空白」。

⇒ 包 → 规范化 payload 的转换**只在这里做一次**，其余地方一律 ``get_pack(key)``。

## 🔴 失败口径

- 目录不存在 / manifest 坏了 / 单个区县文件读坏了 ⇒ **跳过那一份/那一包**，
  返回 ``None`` 或空列表，⛔ 不抛。调用方按「没有地图」降级（图表保留源码或
  在图上写明缺失），这不是错误页。
- ``get_pack()`` 只认 ``manifest.json`` 里登记过的 ``city.code``，
  **绝不**把 URL 里的字符串直接拼进路径 —— 地图包是文件系统内容，
  路径穿越在这类"按 id 读文件"的接口上是老问题。

## payload 形状（``get_pack`` 的返回值）

    {
      "key": "3301", "city": "杭州市", "province": "浙江省", "crs": "WGS84",
      "generated_at": "...", "attribution": "© OpenStreetMap contributors",
      "bounds": [[x0, y0], [x1, y1]] | None,
      "districts": <FeatureCollection>,   # 区县面（可作图例/描边层）
      "towns":     <FeatureCollection>,   # 乡镇街道面（数据着色层）
      "missing": [{"name", "district"}],  # 官方表里有、OSM 没边界的单元
      "stats": {...},                     # manifest 里的原始统计
    }

``towns`` 的 feature 同时包含官方匹配上的单元（``kind="matched"``）与 OSM 里
额外存在的单元（``kind="osm_only"``）—— 后者不参与"官方缺边界"的判断，
但它有几何，用户的数据如果按那个名字来，仍然应该能着色。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path
from typing import Any

from ..config import settings

logger = logging.getLogger(__name__)

#: 地图包键 = 城市行政区代码（杭州 ``3301``）。只收数字，长度 4~6：
#: 既容得下"市"（4 位），也容得下将来直接按"区县"（6 位）出包。
_KEY_RE = re.compile(r"^\d{4,6}$")

#: 规范化层：包键 → payload。进程级缓存（地图包是只读数据，构建后不会热更新）。
_CACHE: dict[str, dict[str, Any]] = {}
#: 包键 → `(乡镇 JSON, 区县 JSON)`。给 `chart_render` 过 CDP 用，见 `get_pack_json`。
_JSON_CACHE: dict[str, tuple[str, str]] = {}
_LOCK = threading.Lock()

ATTRIBUTION = "© OpenStreetMap contributors"


def maps_dir() -> Path:
    """地图包的根目录。``settings.project_root`` 在 Docker 里就是 ``/app``。"""
    return Path(settings.project_root) / "data" / "maps"


def _read_json(path: Path) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return None
    except Exception as e:  # noqa: BLE001 —— 坏包按"没装"降级，不让整张图 500
        logger.warning("地图包文件读取失败（%s: %s）", path.name, type(e).__name__)
        return None


def _iter_pack_dirs():
    root = maps_dir()
    try:
        if not root.is_dir():
            return
        for d in sorted(root.iterdir()):
            # `_src` 是源 PBF 的目录；下划线开头一律不当包。
            if not d.is_dir() or d.name.startswith(("_", ".")):
                continue
            yield d
    except OSError as e:  # noqa: BLE001
        logger.warning("地图目录不可读（%s）", type(e).__name__)


def _bounds_of(geom: dict, xs: list[float], ys: list[float]) -> None:
    kind = geom.get("type")
    if kind == "Polygon":
        rings = geom.get("coordinates") or []
    elif kind == "MultiPolygon":
        rings = [r for poly in (geom.get("coordinates") or []) for r in poly]
    else:
        return
    for ring in rings:
        for point in ring:
            if isinstance(point, (list, tuple)) and len(point) >= 2:
                xs.append(point[0])
                ys.append(point[1])


def _feature(props: dict, geom: dict) -> dict:
    return {"type": "Feature", "properties": props, "geometry": geom}


def _build_pack(pack_dir: Path, manifest: dict) -> dict[str, Any] | None:
    city = manifest.get("city") or {}
    key = str(city.get("code") or "").strip()
    if not _KEY_RE.match(key):
        logger.warning("地图包 %s 的 city.code 不是合法键：%r", pack_dir.name, key)
        return None

    districts_fc: dict[str, Any] = {"type": "FeatureCollection", "features": []}
    towns_fc: dict[str, Any] = {"type": "FeatureCollection", "features": []}
    missing: list[dict] = []
    xs: list[float] = []
    ys: list[float] = []

    for meta in manifest.get("districts") or []:
        code = str(meta.get("code") or "").strip()
        if not code:
            continue
        payload = _read_json(pack_dir / f"{code}.json")
        if not isinstance(payload, dict):
            continue
        dname = str(payload.get("name") or meta.get("name") or "").strip()
        geom = payload.get("geometry")
        if isinstance(geom, dict):
            districts_fc["features"].append(
                _feature({"name": dname, "code": code}, geom))
            _bounds_of(geom, xs, ys)

        for t in payload.get("towns") or []:
            tname = str(t.get("name") or "").strip()
            tgeom = t.get("geometry")
            if not tname or not isinstance(tgeom, dict):
                continue
            towns_fc["features"].append(_feature(
                {"name": tname, "district": dname,
                 "code": str(t.get("code") or ""), "kind": "matched"}, tgeom))
            _bounds_of(tgeom, xs, ys)

        for t in payload.get("osm_only") or []:
            tname = str(t.get("osm_name") or t.get("name") or "").strip()
            tgeom = t.get("geometry")
            if not tname or not isinstance(tgeom, dict):
                continue
            towns_fc["features"].append(_feature(
                {"name": tname, "district": dname, "code": "", "kind": "osm_only"}, tgeom))
            _bounds_of(tgeom, xs, ys)

        for m in payload.get("missing") or []:
            mname = str((m or {}).get("name") or "").strip()
            if mname:
                missing.append({"name": mname, "district": dname})

    if not districts_fc["features"] and not towns_fc["features"]:
        logger.warning("地图包 %s 没有任何可用几何", pack_dir.name)
        return None

    return {
        "key": key,
        "city": str(city.get("name") or "").strip(),
        "province": str((manifest.get("province") or {}).get("name") or "").strip(),
        "crs": str(manifest.get("crs") or "").strip(),
        "generated_at": str(manifest.get("generated_at") or "").strip(),
        "attribution": ATTRIBUTION,
        "bounds": ([[min(xs), min(ys)], [max(xs), max(ys)]]
                   if xs and ys else None),
        "districts": districts_fc,
        "towns": towns_fc,
        "missing": missing,
        "stats": manifest.get("stats") or {},
    }


def installed() -> list[dict[str, Any]]:
    """已安装的地图包**摘要**（给前端选包 + 端点列表用），按城市名排序。"""
    out: list[dict[str, Any]] = []
    for pack_dir in _iter_pack_dirs():
        manifest = _read_json(pack_dir / "manifest.json")
        if not isinstance(manifest, dict):
            continue
        city = manifest.get("city") or {}
        key = str(city.get("code") or "").strip()
        if not _KEY_RE.match(key):
            continue
        stats = manifest.get("stats") or {}
        out.append({
            "key": key,
            "city": str(city.get("name") or "").strip(),
            "province": str((manifest.get("province") or {}).get("name") or "").strip(),
            "crs": str(manifest.get("crs") or "").strip(),
            "generated_at": str(manifest.get("generated_at") or "").strip(),
            "districts": int(stats.get("official_towns") or 0),
            "towns": int(stats.get("matched") or 0),
            "missing": int(stats.get("missing") or 0),
        })
    return sorted(out, key=lambda m: (m["city"], m["key"]))


def get_pack(key: str) -> dict[str, Any] | None:
    """按包键取规范化 payload；没装 / 坏了 ⇒ ``None``。"""
    k = str(key or "").strip()
    if not _KEY_RE.match(k):
        return None
    with _LOCK:
        if k in _CACHE:
            return _CACHE[k]
    for pack_dir in _iter_pack_dirs():
        manifest = _read_json(pack_dir / "manifest.json")
        if not isinstance(manifest, dict):
            continue
        if str((manifest.get("city") or {}).get("code") or "").strip() != k:
            continue
        pack = _build_pack(pack_dir, manifest)
        if pack is not None:
            with _LOCK:
                _CACHE[k] = pack
        return pack
    return None


def get_pack_json(key: str) -> tuple[str, str] | None:
    """按包键取**已序列化**的边界：``(乡镇 JSON, 区县 JSON)``；没装 ⇒ ``None``。

    🔴🔴 这一层存在的唯一理由（2026-11-05，用户：「为啥一直超时啊，五次就成功了一次」）：
    `chart_render` 要把边界交给 Chromium 里的 `echarts.registerMap`。**当对象传**时
    Playwright 走 CDP 逐层序列化几万个嵌套数组 —— 实测 `registerMap` 单这一步
    **2.7s + 1.5s**（M 系列 Mac），整张地图 4.5~5.4s，而单图预算是 6s ⇒ 服务器上
    几乎每张都降级成代码块。**当 JSON 字符串传**是 **0.23s + 0.09s**，整图 0.9s，
    画出来的 PNG 与改前**逐字节相同**（ECharts 内部自己 `JSON.parse`）。

    序列化本身也不便宜（两包共 4.6MB，M 系列 127ms，2 核服务器上更慢），
    而一次导出里可能有五六张地图片 ⇒ 结果在这里按包键缓存，⛔ 每张图重算一遍。

    ⚠️ 与 `get_pack` 共用 ``clear_cache()``：换数据目录 / 改包内容后两处一起失效，
    ⛔ 只清一半（否则新边界配旧 JSON，且**不报错**）。
    """
    pack = get_pack(key)
    if pack is None:
        return None
    k = str(key or "").strip()
    with _LOCK:
        hit = _JSON_CACHE.get(k)
    if hit is not None:
        return hit
    out = (json.dumps(pack.get("towns") or {"type": "FeatureCollection", "features": []},
                      ensure_ascii=False),
           json.dumps(pack.get("districts") or {"type": "FeatureCollection", "features": []},
                      ensure_ascii=False))
    with _LOCK:
        _JSON_CACHE[k] = out
    return out


def clear_cache() -> None:
    """测试用：清进程级缓存（换数据目录 / 改包内容后必须清）。"""
    with _LOCK:
        _CACHE.clear()
        _JSON_CACHE.clear()


__all__ = ["ATTRIBUTION", "clear_cache", "get_pack", "get_pack_json", "installed", "maps_dir"]
