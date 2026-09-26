"""提取配置 CRUD。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import Boolean

from ..extraction.store import ExtractionConfig, get_extraction_store
from ..models.extraction import ExtractionConfig as _ConfigRow
from ..utils.module_gate import require_module
from ._shared import read_json_object
from .routes_extraction_utils import _require_role, get_tenant, _log

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"],
                   dependencies=[Depends(require_module("extraction"))])

#: `extraction_configs` 表里的布尔列名 —— **从 ORM 表推导，⛔ 别手写清单**。
#: 这道闸门挡的正是「值被绑定到 `Boolean` 列时抛 StatementError」⇒ 判据必须和 SQLAlchemy
#: 用的同一个（**列类型**），这样将来加一个布尔列会自动被覆盖，也不会和写面的白名单漂移。
_BOOL_COLUMNS = frozenset(c.name for c in _ConfigRow.__table__.columns
                          if isinstance(c.type, Boolean))


def _require_bool_columns(body: dict) -> None:
    """体里出现的布尔列必须**是真布尔**（`True`/`False`）⇒ 否则 400，而不是 500。

    🔴 此前是裸 `setattr`：`PUT {"block_on_required": "yes"}` 在 `session.commit()` 绑定参数时
    抛 `StatementError: Not a boolean value: 'yes'`（SQLite 实测）⇒ 无人接住 ⇒ **500**，
    调用方看到的是"服务器坏了"而不是"你的值类型不对"。同一个洞**两个写面都有** ——
    POST 走 `ExtractionConfig(...)`，插入时同样死在绑定阶段。

    ⚠️ **`1`/`0`/`None` 一律不收**，三种都实测过：`1`/`0` 在库里能落成 0/1，但「拿数字当布尔」
    是调用方的 bug，静默收下等于把它的 bug 存进库；`None` 更不行 —— 这两列是 `Mapped[bool]`
    （非 Optional）⇒ `nullable=False`，塞进去是 `IntegrityError`（照样 500）。
    ⇒ 判据统一成 `isinstance(v, bool)`，只放真布尔。

    ⚠️ 与 `_shared.read_json_object` 的分工：那道管**形状**（是不是 JSON 对象），这道管**列类型**；
    两者都是「400 且说人话」，⛔ 都不静默丢弃（静默丢弃的症状是"看着成功、其实没生效"）。
    ⚠️ 判据是**列名集合**而不是「这个端点的白名单」：`enabled` 在 POST 的白名单里没有（那个键
    今天是被静默忽略的，属另一类洞），但既然它跟着布尔列名进来了，**类型错的值**就不该再走 200。
    """
    bad = sorted(k for k, v in body.items()
                 if k in _BOOL_COLUMNS and not isinstance(v, bool))
    if bad:
        raise HTTPException(status_code=400,
                            detail=f"{'、'.join(bad)} 必须是布尔值（true / false）")


@router.get("/configs")
async def list_configs(request: Request):
    store = get_extraction_store(get_tenant(request))
    return [{
        "id": c.id, "name": c.name, "mode": c.mode,
        "field_count": len(c.fields), "usage_count": c.usage_count,
        "enabled": c.enabled, "last_called_at": c.last_called_at,
        "rule_type": c.rule_type,
        "updated_at": c.updated_at, "created_at": c.created_at,
    } for c in store.list_configs()]


@router.get("/configs/{config_id}")
async def get_config(config_id: str, request: Request):
    c = get_extraction_store(get_tenant(request)).get_config(config_id)
    if not c:
        raise HTTPException(status_code=404, detail="配置不存在")
    return {
        "id": c.id, "name": c.name, "mode": c.mode,
        "fields": c.fields, "system_prompt": c.system_prompt,
        "user_prompt": c.user_prompt, "output_example": c.output_example,
        "rule_type": c.rule_type, "rule_mappings": c.rule_mappings,
        # 🔴 前端 `stores/configs.js::openEdit` 拿这份载荷**直接当编辑表单的初值**
        #    （`editing.value = await r.json()`）⇒ 少一个键 = 那个控件显示的是错的，
        #    而不是「空着」。`block_on_required` 漏掉的后果尤其重：`<input type="checkbox">`
        #    的 v-model 拿到 `undefined` 时渲染成**未勾选** ⇒ 值本来是 True 的配置看起来是关的，
        #    **用户想关只能先点开再点关**（点一下反而把它弄成 True 了）。
        #    路由还少返回值，就会同时污染「复制配置」（GET→POST）与「导出/导入」（GET→文件→POST）。
        #    ⚠️ 对照 `frontend-extraction/src/views/ConfigsView.vue` 里 `store.editing.*` 的绑定集，
        #    而不是凭印象 —— `tests/test_extraction_config_block_on_required.py` 有一条反漂移用例
        #    就在扫这个集合。
        "block_on_required": c.block_on_required,
        "usage_count": c.usage_count, "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


@router.post("/configs")
async def create_config(request: Request):
    _require_role(request, "analyst")
    body = await read_json_object(request)
    _require_bool_columns(body)          # 形状 → 列类型，两道闸门都在建行之前
    # 🔴 这份 `ExtractionConfig(...)` 是**逐字段白名单** ⇒ 漏一个键的症状是「前端发了、端点不要、
    #    静默存默认值」（2026-09-26 补的 `block_on_required` 就是漏掉的那个：创建时勾了
    #    「必填缺失直接标记失败」等于没勾，而 `update_config` 的 `allowed` 里**有**它 ⇒
    #    两个写面口径不一致，且只能在编辑已有配置时才是真的）。
    #    ⚠️ 加键时对着 `ExtractionConfig` 的字段表逐个核一遍，别只看前端这一次发了什么。
    cfg = ExtractionConfig(
        name=body.get("name", ""),
        mode=body.get("mode", "public"),
        fields=body.get("fields", []),
        system_prompt=body.get("system_prompt", ""),
        user_prompt=body.get("user_prompt", ""),
        output_example=body.get("output_example", ""),
        rule_type=body.get("rule_type", "direct"),
        rule_mappings=body.get("rule_mappings", []),
        block_on_required=body.get("block_on_required", False),
    )
    if not cfg.name:
        raise HTTPException(status_code=400, detail="配置名称不能为空")
    result = get_extraction_store(get_tenant(request)).create_config(cfg)
    logger.info(f"创建配置: name={cfg.name} id={result.id}")
    _log(request, "创建配置", cfg.name)
    return {"status": "ok", "id": result.id}


@router.put("/configs/{config_id}")
async def update_config(config_id: str, request: Request):
    _require_role(request, "analyst")
    # ⚠️ 与 create 同一道形状闸门（空体/数组/字符串一律 400，见 `_shared.read_json_object`）——
    #    C 批给 tasks/results 收了这道口子，config 这两条端点当时被漏在外面（裸 `request.json()`
    #    ⇒ 空体 500；数组体在 `data.items()` 上炸）。两个写面两种口径 = 迟早漂移，本批一并收口。
    body = await read_json_object(request)
    _require_bool_columns(body)          # 形状 → 列类型；两个写面同一道，⛔ 别只补一边
    result = get_extraction_store(get_tenant(request)).update_config(config_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="配置不存在")
    logger.info(f"更新配置: id={config_id[:12]} fields={list(body.keys())}")
    return {"status": "ok"}


@router.delete("/configs/{config_id}")
async def delete_config(config_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store(get_tenant(request)).delete_config(config_id)
    if not ok:
        raise HTTPException(status_code=404, detail="配置不存在")
    logger.info(f"删除配置: id={config_id}")
    _log(request, "删除配置", config_id)
    return {"status": "deleted"}


@router.post("/configs/{config_id}/toggle")
async def toggle_config(config_id: str, request: Request):
    _require_role(request, "analyst")
    store = get_extraction_store(get_tenant(request))
    cfg = store.get_config(config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="配置不存在")
    store.update_config(config_id, {"enabled": not cfg.enabled})
    return {"status": "ok", "enabled": not cfg.enabled}
