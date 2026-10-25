"""提示词灰度的平台侧开关（P1-2）。

入口：**用户管理页 → 平台配置 tab**（`static/user.html`，`tab==='config'`）的「提示词灰度」
卡片 —— 超管在这里选内置模板、编辑候选正文、勾试点空间。
⚠️ **不要放 `/spaces`**：那个独立页全仓**没有任何入口链接**，放到那里等于功能不存在。
⚠️ **也不要放回「空间管理」**：灰度对象是内置模板本身，试点空间只是候选正文的白名单；
那是平台级发布动作，不是某个空间的属性（2026-10-25 从空间管理移出）。

🔴 **灰度只对内置模板有意义**：正文存在 `platform_settings['prompt_gray']`，读时覆盖
`get/list_all/get_default`。空间自建模板是本空间自己的东西，选中即生效，**不需要灰度**。
本模块只做三件事：读、写、留痕。

⚠️ 发布口径：候选是**试验**，稳定版仍是代码里的 `BUILTIN_PRESETS`。试好之后要转正，
仍需下一版把正文抄进代码 —— 本接口不负责"把候选变成稳定版"。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..utils import prompt_gray
from .routes import _require_super_admin

router = APIRouter()


def _audit(request: Request, username: str, detail: str) -> None:
    from ..utils.audit_log import audit

    audit(username, "配置变更", detail, request.client.host if request.client else "")


def _known_tenants() -> set[str]:
    """meta 库里的空间 id 集合。🔴 写配置前校验：拼错一个空间 id 的后果是
    **配置看着已保存、那个空间却永远不会走候选**（静默无效），比 400 难查得多。"""
    from ..models.base import get_meta_session
    from ..models.core import Tenant

    session = get_meta_session()
    try:
        return {row[0] for row in session.query(Tenant.tenant_id).all()}
    finally:
        session.close()


@router.get("/prompt-gray")
async def get_prompt_gray(request: Request):
    """当前灰度配置 + 可灰度的内置模板（含稳定版正文，供界面编辑时载入）。"""
    _require_super_admin(request)
    from ..prompt.store import BUILTIN_PRESETS, TEMPLATE_VARIABLES

    cfg = prompt_gray.load()
    known = _known_tenants()
    # 🔴 已注销的空间不可能再走灰度，但配置里可能还留着它 —— 必须在这里滤掉：
    #    那个 id 在界面上**没有复选框**（列表来自现有空间），用户既看不见也取消不掉，
    #    一按保存就被写侧的「空间不存在」校验 400 拒掉，整个卡片从此存不了任何改动。
    tenant_ids = [t for t in cfg["tenant_ids"] if t in known]
    return {
        "template_id": cfg["template_id"],
        "tenant_ids": tenant_ids,
        "system_prompt": cfg["system_prompt"],
        "user_prompt": cfg["user_prompt"],
        "max_tenants": prompt_gray.MAX_TENANTS,
        "max_text": prompt_gray.MAX_TEXT,
        # 可用占位符由服务端下发（⛔ 前端别写死一份：写死的清单会和服务端校验漂移，
        # 界面提示"可以用"而保存时 400）。
        "variables": sorted(TEMPLATE_VARIABLES),
        "templates": [{
            "id": tid,
            "name": t.get("name") or tid,
            "system_prompt": t.get("system_prompt") or "",
            "user_prompt": t.get("user_prompt") or "",
        } for tid, t in BUILTIN_PRESETS.items()],
    }


@router.put("/prompt-gray")
async def put_prompt_gray(payload: dict, request: Request):
    """保存候选正文与白名单。`template_id` 置空 = 关闭灰度（正文与名单一并清空）。"""
    username, _ = _require_super_admin(request)
    tenant_ids = payload.get("tenant_ids") or []
    # 🔴 校验必须在落库**之前**：拼错的空间 id 若先存后报错，配置已经生效了一半，
    #    而调用方只看到 400 —— 这正是"不落库、不部分成功"要挡的形状。
    if isinstance(tenant_ids, list):
        unknown = sorted({str(x or "").strip() for x in tenant_ids} - _known_tenants())
        unknown = [x for x in unknown if x]
        if unknown:
            raise HTTPException(status_code=400, detail=f"空间不存在：{', '.join(unknown)}")
    try:
        cfg = prompt_gray.save(
            payload.get("template_id") or "",
            tenant_ids,
            payload.get("system_prompt") or "",
            payload.get("user_prompt") or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if cfg["template_id"]:
        detail = (f"提示词灰度开启：{cfg['template_id']} → {len(cfg['tenant_ids'])} 个空间"
                  f"（{len(cfg['system_prompt'])} 字）")
    else:
        detail = "提示词灰度关闭"
    _audit(request, username, detail)
    return cfg
