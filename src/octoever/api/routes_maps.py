"""离线地图包读面 —— `GET /api/v1/maps`（列表）与 `GET /api/v1/maps/{key}`（边界）。

前端 `lib/chart.js` 在 `setOption` **之前**把这两份 FeatureCollection
`echarts.registerMap()` 注册进去；导出那条路（`utils/chart_render.py`）直接从磁盘读。

## 🔴 三条口径

1. **只读、只列已装包**：包由离线构建脚本产出（`data/maps/<城市>/`），
   端点不提供上传/删除 —— 管理入口不在这个模块里。
2. **缺失是正常态**：没装任何地图包 ⇒ 列表为空，单包 404。⛔ 不报 500，
   也⛔ 不返回一个"全国地图"来凑数（那会让读者以为数据覆盖了全国）。
3. **共享面**：图表在智能调度与研判壳的报告里都出现 ⇒
   `require_any_module("agent", "investigation")`，任一个开通即可用。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from ..utils.map_registry import get_pack, installed
from ..utils.module_gate import require_any_module

router = APIRouter(prefix="/maps", tags=["maps"])

_GATE = [Depends(require_any_module("agent", "investigation"))]

#: 地图包是只读数据；让浏览器缓存一小时，避免每张图都重拉几 MB 的 GeoJSON。
_CACHE = "private, max-age=3600"


@router.get("", dependencies=_GATE)
def list_maps():
    """已安装的地图包摘要。`key` 就是 `chart.map` 要填的值。"""
    return JSONResponse({"maps": installed()}, headers={"Cache-Control": _CACHE})


@router.get("/{key}", dependencies=_GATE)
def get_map(key: str):
    """一个地图包的完整边界（区县面 + 乡镇面 + 缺边界清单）。"""
    pack = get_pack(key)
    if pack is None:
        raise HTTPException(status_code=404,
                            detail=f"地图包 `{key}` 没有安装")
    return JSONResponse(pack, headers={"Cache-Control": _CACHE})


__all__ = ["router"]
