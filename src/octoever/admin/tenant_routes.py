"""
空间（租户）管理 API —— 仅 super_admin 可操作。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..api.schemas import TenantCreateRequest, TenantUpdateRequest, TenantOut
from ..cost.store import MODULE_TYPES
from ..utils.agent_config_store import get_agent_config_store
from ..utils.tenant_features import features_of, invalidate_features
from ..utils.tenant_mcp_ext import (invalidate_mcp_ext, mcp_ext_on, skills_off,
                                    tools_off)
from ..utils.tenant_store import get_tenant_store

from .routes import _mask_url_password

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tenants", tags=["tenants"])


def _require_super_admin(request: Request) -> tuple[str, str]:
    """校验 super_admin 角色，返回 (username, tenant_id)。"""
    username = request.scope.get("username", "")
    role = request.scope.get("role", "")
    tenant_id = request.scope.get("tenant_id", "default")
    if not username:
        raise HTTPException(status_code=401, detail="未认证")
    if role != "super_admin":
        raise HTTPException(status_code=403, detail="仅超级管理员可管理空间")
    return username, tenant_id


#: 能力包键（`<服务id>/<能力包id>`）的长度上限。**宽松形状校验**，不是字符集白名单 ——
#: 严格的字符集在这里会变成**第二份**实现（真值在 `mcp_ext/config_store`），
#: 而两边漂移的症状是"平台配得出来、空间却停用不掉"，且不报错。
_SKILL_KEY_MAX = 128

#: 内置工具名的长度上限（裸名，如 `schema_preview`）。同样**宽松形状校验** ——
#: 真值在 `agent/registry.py` 的命名约束与 `agent/tools.py::TOOL_REGISTRY`。
_TOOL_NAME_MAX = 64


def _mcp_ext_out(raw) -> dict:
    """回显这一列。🔴 **必须同时带两个停用表** —— 少任何一个，前端保存一次就把它全丢掉。

    归一方向与读侧**同源**（`mcp_ext_on` / `skills_off` / `tools_off`，都是同一个模块）：
    库里是脏值时回显的是「关 + 空表」，而不是把脏值原样丢给前端去猜。
    ⚠️ 排序（`sorted`）只为**输出稳定**：`frozenset` 的迭代顺序跨进程不保证，
    不稳定的话同一份数据两次请求回显不同 ⇒ 前端 diff/测试都变成随机。
    🔴 **`disabled_tools` 恒在（哪怕空数组）**：缺了它前端画不出内置工具的停用态，
    而空数组在新语义下是「全开」⇒ 画错的方向是把本空间的工具全画成停用。
    """
    return {"enabled": mcp_ext_on(raw),
            "disabled_skills": sorted(skills_off(raw)),
            "disabled_tools": sorted(tools_off(raw))}


def _parse_disabled_skills(raw) -> list[str]:
    """校验空间侧提交的**能力包停用表**。**非法 ⇒ 400**（绝不静默丢弃、绝不宽容解读）。

    🔴 **必须是数组**（`list`），且**显式排除 `str`**：字符串是序列，
    `for x in "legal/q"` 会**逐字符迭代** ⇒ 提交一个光秃秃的字符串会被读成
    `{"l", "e", "g", ...}` 并**原样入库**（读侧全是匹配不上的垃圾键 ⇒ 等于没停用，
    表现为"我明明停用了它却还在"，而库里躺着一条畸形值）。HTTP 层不做这个区分，
    只能在这里挡。

    🔴 **元素形状沿用键形状校验**（`<服务id>/<能力包id>`）：与回显、读侧、装配侧
    **同一个形状** —— 一边拼 `/`、另一边拼别的分隔符的症状是"永远停用不掉、且不报错"。

    ⚠️ 这里**不校验"这个包存在"**：空间里允许保留指向**已删除**的能力包的键
    （读了不算数即可，见 `skills_off`）。多一条"存在性"校验就得同步两份配置，
    而那份配置随时可能变 —— 删包时按这里校验会把删除操作卡死。

    🔴 **"取消停用" = 从这个数组里删掉它**，没有别的写入面：`store.update` 是
    **顶层整块替换**（见下面 PUT 里的注释）⇒ 前端提交一份不含该键的数组，
    库里那一项就真的没了。别在这加"空数组 = 不改动"之类的特判 —— 那会让**唯一**的
    恢复手段失效。
    """
    if not isinstance(raw, list) or isinstance(raw, str):
        raise HTTPException(
            status_code=400,
            detail="disabled_skills 必须是一个数组：[<服务id>/<能力包id>, ...]")
    out: set[str] = set()
    for k in raw:
        if not isinstance(k, str):
            raise HTTPException(
                status_code=400,
                detail=f"停用项 {k!r} 必须是字符串（<服务id>/<能力包id>）")
        sid, sep, kid = k.partition("/")
        if not sep or not sid or not kid or "/" in kid or len(k) > _SKILL_KEY_MAX \
                or any(c.isspace() for c in k):
            raise HTTPException(
                status_code=400,
                detail=f"能力包键 {k!r} 形状不对（应为 <服务id>/<能力包id>，如 legal/law_search）")
        out.add(k)
    # 🔴 去重 + 排序：返回 `frozenset` 语义落到**稳定数组**（理由同 `_mcp_ext_out` 的排序）
    return sorted(out)


def _parse_disabled_tools(raw) -> list[str]:
    """校验空间侧提交的**内置工具停用表**。**非法 ⇒ 400**（与能力包那张表同一纪律）。

    与 `_parse_disabled_skills` 的差别**只有键形状**：内置工具是**裸名**
    （`registry.py:55` 的命名约束「内置工具用裸名」），能力包是 `<服务id>/<能力包id>`。

    🔴 **必须显式拒绝带 `/` 的名字**，这不是洁癖：两张表住在同一列里、读侧是两个函数，
    一个带 `/` 的键写进 `disabled_tools` 会**永远匹配不上任何内置工具**
    （表现为"我明明停用了它却还在"，而库里躺着一条看着很合理的值）。
    把它挡在写入侧 = 这个形状**根本没有存进去的路径**。

    ⚠️ **不校验"这个工具存在"** —— 与 `_parse_disabled_skills` 同理：平台删掉一个工具后，
    存量空间里指向它的键**不该让任何人出错**（读侧匹配不上即无效），
    在这里加存在性校验反而会让"平台删工具"这件事卡住。
    """
    if not isinstance(raw, list) or isinstance(raw, str):
        raise HTTPException(
            status_code=400,
            detail="disabled_tools 必须是一个数组：[<内置工具名>, ...]")
    out: set[str] = set()
    for k in raw:
        if not isinstance(k, str):
            raise HTTPException(
                status_code=400,
                detail=f"停用项 {k!r} 必须是字符串（内置工具名）")
        if not k or "/" in k or len(k) > _TOOL_NAME_MAX or any(c.isspace() for c in k):
            raise HTTPException(
                status_code=400,
                detail=f"内置工具名 {k!r} 形状不对（应为裸名，如 schema_preview；不含 /）")
        out.add(k)
    # 🔴 去重 + 排序：理由同 `_parse_disabled_skills`
    return sorted(out)


def _investigation_out(tenant_id: str) -> dict:
    """回显空间默认配色（研判壳）。🔴 恒带 `source`：`invalid` 要让超管看见"配错了"，
    ⛔ 只回一个生效值 —— 库里的 `neon` 与"没配过"在界面上长得一模一样。"""
    from ..utils.investigation_config import get_investigation_config_store

    store = get_investigation_config_store()
    palette, source = store.palette(tenant_id)
    return {
        "palette": palette,
        "source": source,
        "personnel_identifiers_default_raw": store.personnel_default_raw(tenant_id),
        "personnel_victim_identifiers_default_raw":
            store.personnel_victim_raw(tenant_id),
    }


def _parse_industry(raw: str | None) -> str | None:
    """校验行业 = 研判领域包 id，返回**归一后的显式值**（`""` = 清除覆盖）。

    `None` = 这一次不动它（与 `TenantUpdateRequest` 其它字段同一套语义）。
    🔴 未知 id **400**，⛔ 静默忽略：静默忽略的症状是「下拉保存成功，研判界面没变」，
    而管理员没有任何理由再去检查第二次。
    """
    if raw is None:
        return None
    import octoever.entity_graph  # noqa: F401  —— 触发 finance/port 领域包登记
    from ..entity_graph.domain_pack import pack_ids

    pid = str(raw).strip()
    if not pid:
        return ""
    ids = pack_ids()
    if pid not in ids:
        raise HTTPException(
            status_code=400,
            detail=f"未知行业包 '{pid}'；可选：{', '.join(ids)}")
    return pid


def _industry_out(tenant_id: str) -> dict:
    """回显行业（研判领域包）。🔴 同时给**显式值**与 `source`：
    「没选过行业」与「显式选了公安」在只给生效值时长得一模一样。"""
    import octoever.entity_graph  # noqa: F401  —— 触发 finance/port 领域包登记
    from ..entity_graph.domain_pack import (get_pack, resolve_pack_id,
                                            tenant_pack_override)

    raw = tenant_pack_override(tenant_id)
    effective = resolve_pack_id(tenant_id)
    pack = get_pack(effective)
    if raw and raw == pack.pack_id:
        source = "space"
    elif raw:
        source = "invalid"      # 库里存了已下线/不存在的 id，生效值已回落
    else:
        source = "default"
    return {"pack": raw, "effective": pack.pack_id, "label": pack.label,
            "source": source}


def _role_labels_out(tenant_id: str) -> dict[str, str]:
    from ..utils.role_labels import get_role_label_store
    return get_role_label_store().get(tenant_id)


@router.get("", response_model=list[TenantOut])
async def list_tenants(request: Request):
    """列出所有空间（super_admin 专属）。"""
    _require_super_admin(request)
    store = get_tenant_store()
    tenants = store.list_all()
    return [
        TenantOut(
            id=t.id,
            name=t.name,
            description=t.description,
            database_url=_mask_url_password(t.database_url),
            created_at=t.created_at,
            user_count=t.user_count,
            features=features_of(t.features),
            mcp_ext=_mcp_ext_out(t.mcp_ext),
            run_python_on=get_agent_config_store().run_python_on(t.id),
            subagents_parallel_on=get_agent_config_store().subagents_parallel_on(t.id),
            investigation=_investigation_out(t.id),
            industry=_industry_out(t.id),
            role_labels=_role_labels_out(t.id),
        )
        for t in tenants
    ]


@router.post("", response_model=TenantOut)
async def create_tenant(req: TenantCreateRequest, request: Request):
    """创建新空间（super_admin 专属）。"""
    username, _ = _require_super_admin(request)
    # 先校验行业再建空间：未知 id 就不该留下一个半建好的空间（没有删除入口可退）
    industry = _parse_industry(req.industry)
    store = get_tenant_store()
    t = store.create(req.id, req.name, req.description, database_url=req.database_url)
    if t is None:
        raise HTTPException(status_code=409, detail=f"空间 '{req.id}' 已存在")
    if industry:
        # 🔴 只写 `config.entity_graph.pack`（行业决定研判界面/图谱口径），
        # ⛔ 不碰 `database_url` 与 `config.datasources` —— 行业 ≠ 数据源。
        from ..entity_graph.domain_pack import set_tenant_pack

        set_tenant_pack(t.id, industry)
        from ..utils.audit_log import audit

        audit(username, "创建空间指定行业",
              f"空间={t.id} 研判行业={industry}（只决定研判界面与图谱领域包，未接数据源）",
              request.client.host if request.client else "")
    return TenantOut(
        id=t.id,
        name=t.name,
        description=t.description,
        database_url=_mask_url_password(t.database_url),
        created_at=t.created_at,
        user_count=t.user_count,
        # 新建空间 features 为空 ⇒ 归一化成「三个模块全开」（R7：缺键=开）
        features=features_of(t.features),
        # ⚠️ 方向相反：外部工具**新建空间一律未开通**（缺键=关），要超管显式勾。
        mcp_ext=_mcp_ext_out(t.mcp_ext),
        # 新空间没有 config ⇒ 代码执行同样默认关。
        run_python_on=False,
        # 🆕 批 6a：并行派发同样默认关（缺键 = 关）。
        subagents_parallel_on=False,
        investigation=_investigation_out(t.id),
        industry=_industry_out(t.id),
        role_labels=_role_labels_out(t.id),
    )


@router.get("/industries")
async def list_industries(request: Request):
    """行业下拉的可选项（super_admin 专属）。

    名单与中文名**全部来自后端领域包**（⛔ 门户不自己抄一份）：门户抄名单的
    症状是「下拉里有、保存 400」，或反过来「后端加了行业、下拉里没有」。
    `default` 是**没选行业**时的生效包，前端把它画成「跟随平台默认」。
    """
    _require_super_admin(request)
    import octoever.entity_graph  # noqa: F401  —— 触发 finance/port 领域包登记
    from ..entity_graph.domain_pack import DEFAULT_PACK, DOMAIN_PACKS, pack_ids

    return {
        "default": DEFAULT_PACK.pack_id,
        "items": [{"id": pid, "label": DOMAIN_PACKS[pid].label,
                   "version": DOMAIN_PACKS[pid].version}
                  for pid in pack_ids()],
    }


@router.put("/{tenant_id}", response_model=TenantOut)
async def update_tenant(tenant_id: str, req: TenantUpdateRequest, request: Request):
    """更新空间名称/描述/能力开关（super_admin 专属）。"""
    username = _require_super_admin(request)[0]
    store = get_tenant_store()

    # 🆕 行业（研判领域包）：未知 id 在**落库之前** 400；`None` = 这一次不动它。
    industry = _parse_industry(req.industry)

    # ── 能力开关校验：未知键**拒绝**，不静默忽略 ──
    # 静默忽略的后果是「管理员以为关掉了，其实没关」—— 这是安全开关，不能猜。
    # 🔴 取值域是 `MODULE_TYPES`（业务模块），**不是** `RECORD_TYPES`（计费口径）：
    # 后者含 `agent_memory` —— 它不是模块、没有任何消费点，收下它只会存进库里
    # 长出一个假开关。传 `agent_memory` 现在**如实报 400**，⛔ 别为了"兼容"放行。
    features = None
    if req.features is not None:
        unknown = sorted(set(req.features) - set(MODULE_TYPES))
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"未知的能力键: {', '.join(unknown)}（可用: {', '.join(MODULE_TYPES)}）",
            )
        features = {k: bool(v) for k, v in req.features.items()}

    # ── 外部工具开关（⑤）：同样未知键**拒绝** ──
    # 这里比 features 更要紧：本开关的语义是"允不允许把本租户数据发给平台外的第三方"，
    # 静默忽略一个拼错的键 ⇒ 管理员以为开通了（或以为关掉了），而实际相反。
    mcp_ext = None
    if req.mcp_ext is not None:
        # 🔴 未知键白名单**就是老门户页的 400 闸门**：本批之前的门户页发的是
        # `{"enabled": ..., "skills": {<键>: true}}`（旧的白名单形状），而 `skills`
        # 现在不在白名单里 ⇒ 老页面一提交就 400，**不是静默全开**。
        # ⚠️ 别为了"兼容老页面"把 `skills` 加回来 —— 读侧已经不认它了，
        # 收下它 = 老页面每次保存都静默清空/无效化用户看到的那份配置。
        unknown = sorted(set(req.mcp_ext) - {"enabled", "disabled_skills", "disabled_tools"})
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"未知的外部工具键: {', '.join(unknown)}"
                       "（可用: enabled, disabled_skills, disabled_tools）")
        mcp_ext = {"enabled": bool(req.mcp_ext.get("enabled"))}
        # 🔴 **只在客户端**带了这个键时**才下发它**（不写成 `.get("disabled_skills", [])`）：
        # `store.update` 的合并是**顶层按键**的，传了 `disabled_skills` 就会整块替换。
        # 不带这个键的调用方（例如只改名字的脚本）不该把用户的停用表抹掉。
        if "disabled_skills" in req.mcp_ext:
            # ⚠️ 整块替换**保留**，不做嵌套合并 —— 🔴 **理由与翻转前相反**：
            # 旧语义（白名单）留它是 fail-closed；新语义下"**从数组里删掉 = 取消停用**"
            # 是唯一的恢复手段，嵌套合并就永远重新启用不了（与旧版"嵌套合并就永远
            # 删不掉一个键"正好镜像）。
            # ⚠️ 风险也随之变化：调用方**省略**这个键 = 恢复启用（旧语义下那是保守方向）。
            # 已接受：① UI 每次都提交完整一份（`startEditSpace` 浅拷贝 + 逐个 toggle）；
            # ② 上限被 mcp_ext.enabled 与平台侧 enabled 夹住，这是**空间偏好**不是授权；
            # ③ 可审计 —— 审计行里"已停用 N 个"掉数就是踪迹。
            mcp_ext["disabled_skills"] = _parse_disabled_skills(
                req.mcp_ext.get("disabled_skills"))
        # 🔴 内置工具的停用表：**同一列、同样的"只在带了才下发"**，但**方向与语义完全独立**
        # —— 它跟"数据能不能出平台"没有任何关系（见 `utils/tenant_mcp_ext.py` 的模块 docstring）。
        # ⚠️ 别把它挂进 `if req.mcp_ext.get("enabled")` 之类的分支：没开通外部工具的空间
        # **照样要能停用自己的内置工具**，而这个分支会导致"开关一关，停用表跟着丢"。
        if "disabled_tools" in req.mcp_ext:
            mcp_ext["disabled_tools"] = _parse_disabled_tools(
                req.mcp_ext.get("disabled_tools"))

    # ── 空间默认配色（研判壳）：未知键 / 未知值**拒绝** ──
    # 🔴 与 features / mcp_ext 同一条纪律：这个值决定"所有人的开屏观感"，
    # 静默收下一个拼错的值 ⇒ 管理员以为配上了、壳那边回落 archive，**两处都不报错**。
    # ⚠️ 缺键（`investigation` 整个不传） = **这一次不动它**，⛔ 不是恢复档案台。
    investigation = None
    personnel_raw = None
    victim_raw = None
    if req.investigation is not None:
        from ..utils.investigation_config import PALETTES

        unknown = sorted(set(req.investigation) - {
            "palette", "personnel_identifiers_default_raw",
            "personnel_victim_identifiers_default_raw"})
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"未知的研判配置键: {', '.join(unknown)}"
                       "（可用: palette, personnel_identifiers_default_raw, "
                       "personnel_victim_identifiers_default_raw）")
        if "palette" in req.investigation:
            value = req.investigation["palette"]
            if value not in PALETTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"未知的运行配色: {value}（可用: {'/'.join(PALETTES)}）")
            investigation = value
        if "personnel_identifiers_default_raw" in req.investigation:
            value = req.investigation["personnel_identifiers_default_raw"]
            if not isinstance(value, bool):
                raise HTTPException(
                    status_code=400,
                    detail="personnel_identifiers_default_raw 必须是布尔值")
            personnel_raw = value
        if "personnel_victim_identifiers_default_raw" in req.investigation:
            value = req.investigation[
                "personnel_victim_identifiers_default_raw"]
            if not isinstance(value, bool):
                raise HTTPException(
                    status_code=400,
                    detail=("personnel_victim_identifiers_default_raw "
                            "必须是布尔值"))
            victim_raw = value

    # ── 角色显示名：只认固定权限码；未知码 400（⛔ 静默收下会让界面多一个假角色）──
    role_labels = None
    if req.role_labels is not None:
        from ..utils.permissions import ROLES

        unknown = sorted(set(req.role_labels) - set(ROLES))
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"未知的角色码: {', '.join(unknown)}"
                       f"（可用: {', '.join(ROLES)}）")
        bad = [code for code, label in req.role_labels.items()
               if not isinstance(label, str) or not label.strip()]
        if bad:
            raise HTTPException(
                status_code=400,
                detail=f"角色显示名不能为空: {', '.join(bad)}")
        role_labels = {k: v.strip()[:32] for k, v in req.role_labels.items()}

    # ── 内容 CAS：这一列在编辑期间被别人改过 ⇒ 409，不静默覆盖 ──
    # 🔴 只在**本次真会写 mcp_ext** 时才判定（`mcp_ext is not None`）：只改名字 /
    # 连接串的调用方不该因为一个陈旧的基线被拦住 —— 那种请求结构上碰不到这一列。
    # 🔴 放在形状校验**之后**：先告诉他"你发的键不合法"（400，他能自己改），
    # 再告诉他"你手里的版本旧了"（409，得去刷新）—— 两条都成立时 400 更可操作。
    # ⚠️ 比对两侧都过同一套归一函数（见 `stop_table_conflict`），拿原始值比会在
    # 一个未排序/手改过的数组上造假 409，而假 409 比静默覆盖更坏。
    if mcp_ext is not None:
        from ..utils.tenant_mcp_ext import stop_table_conflict

        reason = stop_table_conflict(tenant_id, req.mcp_ext_baseline)
        if reason:
            raise HTTPException(status_code=409, detail=reason)

    database_url = req.database_url
    # 回传的是脱敏值 → 保留原 database_url，避免把 *** 写进连接串
    if database_url is not None and "***" in database_url:
        existing = store.get(tenant_id)
        database_url = existing.database_url if existing else ""
    t = store.update(tenant_id, name=req.name, description=req.description,
                     database_url=database_url, features=features, mcp_ext=mcp_ext)
    if t is None:
        raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")

    # 🆕 代码执行 opt-in（`Tenant.config["agent_config"]["run_python_on"]`）。
    # 🔴 `None` = **这一次不动它**（本端点全体字段的既有语义），⛔ 别写成
    # `bool(req.run_python_on)` —— 那会把"没表态"变成"关掉"，而编辑名称的脚本
    # 会顺手把用户开着的执行面关掉。
    run_python_on = get_agent_config_store().run_python_on(tenant_id)
    if req.run_python_on is not None:
        stored = get_agent_config_store().set_run_python_on(tenant_id, req.run_python_on)
        if stored is not None:
            run_python_on = stored
        from ..utils.audit_log import audit

        # 🔴 审计写"开/关"而不是只记一个 bool：回看时一眼能读懂，且这是
        # "谁把一个能跑任意代码的开关拨开了"的唯一记录。
        audit(username, "修改租户代码执行",
              f"空间={tenant_id} {'已开通' if req.run_python_on else '已关闭'}"
              f"代码执行（run_python，每次调用仍需用户审批）",
              request.client.host if request.client else "")

    # 🆕 批 6a：并行派发 opt-in（`Tenant.config["agent_config"]["subagents_parallel_on"]`）。
    # 与上面 `run_python_on` 逐字同一套语义：`None` = **这一次不动它**。
    subagents_parallel_on = get_agent_config_store().subagents_parallel_on(tenant_id)
    if req.subagents_parallel_on is not None:
        stored = get_agent_config_store().set_subagents_parallel_on(
            tenant_id, req.subagents_parallel_on)
        if stored is not None:
            subagents_parallel_on = stored
        from ..utils.audit_log import audit

        # 审计写"开/关"：回看时要能回答"谁把这个空间改成一次能起 N 路子运行"。
        audit(username, "修改租户并行子智能体",
              f"空间={tenant_id} "
              f"{'已开通' if req.subagents_parallel_on else '已关闭'}"
              f"并行派发（run_subagents，仍受并发上限与日配额约束）",
              request.client.host if request.client else "")

    if features is not None:
        # 主动失效：本进程立即生效。
        # 🔴 只在单进程下成立 —— 扩副本时其他副本要等 TTL（utils/tenant_features._TTL）自然过期，
        #    不会报错、不会崩，只是**静默地**晚几十秒。与「扩 worker/副本前须先补跨进程终止」同类。
        invalidate_features(tenant_id)
        from ..utils.audit_log import audit
        audit(username, "修改租户能力",
              f"空间={tenant_id} 能力={t.features}",
              request.client.host if request.client else "")

    if mcp_ext is not None:
        # 与 features 同款：本进程立即生效，扩副本要等 TTL（utils/tenant_mcp_ext._TTL）。
        invalidate_mcp_ext(tenant_id)
        # 🔴 **这一笔审计比能力开关那笔重要**：它是"数据可以出平台"这件事的唯一记录。
        # 写清楚"开/关"和操作人，而不是只记一个 dict（回看时 dict 还得人脑解释）。
        from ..utils.audit_log import audit
        # ⑥ 起带上"停用了几个能力包"：只有"开通/关闭"的话，回看时看不出
        # 「开通了但把包全停用了」（正是让整空间完全没有外部工具的那种状态）。
        # 🔴 数的是**停用表长度**，不是"启用了几个" —— 翻转后没有"启用"这个写入面，
        # 数反了事后复盘完全误导（这是一个"数据可以出平台"的开关）。
        packs = ""
        if "disabled_skills" in mcp_ext:
            packs = f"、已停用 {len(mcp_ext['disabled_skills'])} 个能力包"
        # 🆕 内置工具的停用数**另记一节**，不并进上面那句话：两者是两件事
        # （一个是"数据出不出平台"，一个是"本空间想不想要平台自带的能力"），
        # 合成一句的话，回看审计的人会以为 `sql_query` 被停用等于外部工具出了问题。
        tools = ""
        if "disabled_tools" in mcp_ext:
            names = "、".join(mcp_ext["disabled_tools"][:10]) or "无"
            tools = f"、已停用 {len(mcp_ext['disabled_tools'])} 个内置工具（{names}）"
        audit(username, "修改租户外部工具开关",
              f"空间={tenant_id} {'已开通' if mcp_ext['enabled'] else '已关闭'}外部工具{packs}{tools}",
              request.client.host if request.client else "")

    if investigation is not None:
        from ..utils.audit_log import audit
        from ..utils.investigation_config import get_investigation_config_store

        get_investigation_config_store().set_palette(tenant_id, investigation)
        audit(username, "修改空间默认配色",
              f"空间={tenant_id} 浏览配色默认={investigation}（只影响没自己选过的用户）",
              request.client.host if request.client else "")

    if personnel_raw is not None:
        from ..utils.audit_log import audit
        from ..utils.investigation_config import get_investigation_config_store

        get_investigation_config_store().set_personnel_default_raw(
            tenant_id, personnel_raw)
        audit(username, "修改重点人员标识默认明文",
              f"空间={tenant_id} 默认明文={'开' if personnel_raw else '关'}"
              f"（详情按此默认展示，查看仍记审计）",
              request.client.host if request.client else "")

    if victim_raw is not None:
        from ..utils.audit_log import audit
        from ..utils.investigation_config import get_investigation_config_store

        get_investigation_config_store().set_personnel_victim_raw(
            tenant_id, victim_raw)
        audit(username, "修改受害人标识默认明文",
              f"空间={tenant_id} 受害人默认明文="
              f"{'开' if victim_raw else '关'}"
              f"（纯受害人的详情/导出明文按此开关）",
              request.client.host if request.client else "")

    if industry is not None:
        # 🔴 **只**改 `config.entity_graph.pack`（读-改-写）：行业决定研判界面与
        # 图谱/归一/标签的领域口径，⛔ 不碰数据源、不换语义包、不动在途任务。
        # 语义包要另走「语义」屏安装 —— 在这条请求里顺手装，失败就没地方报。
        from ..entity_graph.domain_pack import set_tenant_pack
        from ..utils.audit_log import audit

        set_tenant_pack(tenant_id, industry)
        audit(username, "修改空间行业",
              f"空间={tenant_id} 研判行业={industry or '跟随平台默认'}"
              f"（只改研判界面与图谱领域包；数据源与业务语义不动）",
              request.client.host if request.client else "")

    if role_labels is not None:
        from ..utils.audit_log import audit
        from ..utils.role_labels import get_role_label_store

        saved = get_role_label_store().save(tenant_id, role_labels)
        if saved is None:
            raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
        audit(username, "修改空间角色显示名",
              f"空间={tenant_id} 角色名={saved}（只改显示，不改权限码）",
              request.client.host if request.client else "")

    return TenantOut(
        id=t.id,
        name=t.name,
        description=t.description,
        database_url=_mask_url_password(t.database_url),
        created_at=t.created_at,
        user_count=t.user_count,
        features=features_of(t.features),
        mcp_ext=_mcp_ext_out(t.mcp_ext),
        run_python_on=run_python_on,
        subagents_parallel_on=subagents_parallel_on,
        investigation=_investigation_out(tenant_id),
        industry=_industry_out(tenant_id),
        role_labels=_role_labels_out(tenant_id),
    )


@router.delete("/{tenant_id}")
async def delete_tenant(tenant_id: str, request: Request):
    """删除空间（super_admin 专属，有用户存在的空间不可删除）。"""
    _require_super_admin(request)
    if tenant_id == "default":
        raise HTTPException(status_code=400, detail="不能删除默认空间")
    store = get_tenant_store()
    ok = store.delete(tenant_id)
    if not ok:
        # 检查是否因为存在用户
        t = store.get(tenant_id)
        if t and t.user_count > 0:
            raise HTTPException(
                status_code=409,
                detail=f"空间 '{tenant_id}' 还有 {t.user_count} 个用户，请先迁移或删除用户",
            )
        raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
    return {"status": "deleted", "id": tenant_id}
