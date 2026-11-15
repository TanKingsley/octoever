"""平台配置的只读面 + 受限写面（V1 / V2a）。

`GET    /admin/platform-settings`          —— 233 个字段按注册表板块下发
`PUT    /admin/platform-settings`          —— 批量修改 `writable=True` 的字段
`DELETE /admin/platform-settings/{name}`    —— 单个字段恢复默认值

## 六条口径

1. **写面只对 `writable=True` 的字段开放**（注册表里那张更小的白名单）。
   `hot` 只是候选：读点必须在**调用时**才算，否则就是"界面说已生效、实际没有"。
   ⛔ 写面不碰 `restart`/`bootstrap` 字段；`rebuild` **只有登记了写后钩子**才开放
   （目前只有 `chroma_*`，钩子丢共享客户端并把"不可达会降级成桩"回给界面）。
2. **凭据永不回明文**：`secret=True` 的字段只回 `has_value`，连"来源"都保留
   （`db`/`env`/`default` 不泄露值本身）。写面也不开放任何 `secret` 字段。
3. **来源是近似的**：pydantic-settings 不记录值来自 env 还是默认值。
   `db` 是精确的（查得到覆盖行）；`env` 判据是"当前值 ≠ 字段默认值"；
   两者相等时只能报 `default` —— 界面文案要写成「默认值（或环境变量同值）」。
   🔴 有覆盖行时**展示的也必须是覆盖值**（`settings` 单例已被 `apply_overrides` 改过），
   ⛔ 不能一边说 `db` 一边回 `.env` 里的值。
4. **板块与顺序由注册表下发**：前端不维护第二份映射（225 条必然漂移）。
5. **读库失败不 500**：覆盖值读不出来时按"无覆盖"渲染并记 warning ——
   配置页读不了不该连带整屏白掉（它与写路径的 fail-closed 不是一回事）。
6. **写是全有或全无**：一批里任何一条不合法 ⇒ 400 且内存与库都不动
   （见 `utils/settings_overrides.set_values`）。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from .. import settings_registry as registry
from ..utils.settings_overrides import (
    InvalidValue, clear_value, invalid_reasons, is_secret, load_rows,
    public_applied, run_hooks, serialize, set_values,
)
from .routes import _require_super_admin

logger = logging.getLogger(__name__)

router = APIRouter()

#: 单值展示上限。配置里可能有整段 JSON（`llm_models` / `mcp_ext_stdio_env`）；
#: 截断只影响展示，⛔ 不影响来源判定（判定用原值）。
_MAX_DISPLAY = 400


def _source(name: str, value, default, overridden: bool) -> str:
    if overridden:
        return "db"
    if default is not _NO_DEFAULT and value != default:
        return "env"
    return "default"


class _NoDefault:
    def __repr__(self) -> str:  # pragma: no cover - 只在调试时看
        return "<no default>"


_NO_DEFAULT = _NoDefault()


def _field_view(spec: registry.SettingSpec, value, default, overridden: bool,
                invalid: str = "") -> dict:
    shown, has_value = registry.mask_value(spec, value)
    truncated = len(shown) > _MAX_DISPLAY
    return {
        "name": spec.name,
        "subgroup": spec.subgroup,
        "value": shown[:_MAX_DISPLAY],
        "truncated": truncated,
        "has_value": has_value,
        "secret": spec.secret,
        "source": _source(spec.name, value, default, overridden),
        "apply": spec.apply,
        # 「这个旋钮干什么」与「改完怎么生效」是两件事，界面分两处展示。
        "desc": spec.desc,
        "reason": spec.reason,
        # 本页只读、但**别的屏**能改 ⇒ 给一条指路（`label` / `href`，空 = 没有别处可去）。
        # ⚠️ 它不改变 `writable`：本页依旧不许写。
        "edit_at": registry.edit_at_target(spec.name),
        # 界面据此决定这一行能不能编辑（前端⛔ 不自己判 apply == 'hot'）
        "writable": spec.writable,
        # 容器字段（dict/list，如 `mcp_ext_stdio_env`）必须给多行框：一行 150px 的输入框
        # 装不下一段 JSON，用户会以为"填不进去"。
        "multiline": isinstance(default, (dict, list)),
        # 启动期这一行的覆盖值没应用上（例如有人在库里填了坏值）⇒ 界面红字
        "invalid": invalid,
    }


@router.get("/platform-settings")
def get_platform_settings(request: Request):
    """当前配置的只读视图（仅超管）。"""
    _require_super_admin(request)

    from pydantic_core import PydanticUndefined

    from ..config import Settings, settings

    names = list(Settings.model_fields)
    specs = registry.build_registry(names)
    overrides = load_rows()
    invalid = invalid_reasons()

    # 按 `Settings` 定义顺序收集字段，再按注册表生成的板块顺序重排
    by_name: dict[str, dict] = {}
    for name in names:
        spec = specs.get(name)
        if spec is None:  # 闸门 1 会红；这里不兜底成某个板块
            continue
        default = Settings.model_fields[name].default
        if default is PydanticUndefined:
            default = _NO_DEFAULT
        # 🔴 有覆盖行时**展示覆盖值**：那才是 7 个消费方 `get_override` 真正读到的值。
        # 若回 `getattr(settings, …)`，界面会同时说「来源=平台库」和「值是 .env 里那个」——
        # 一句正确的来源配一个错的值，比整行不显示更坏。
        value = overrides[name] if name in overrides else getattr(settings, name, _NO_DEFAULT)
        by_name[name] = _field_view(spec, value, default, name in overrides,
                                    invalid.get(name, ""))

    buckets: dict[str, dict[str, list[dict]]] = {k: {} for k, _ in registry.GROUPS}
    for name in names:
        view = by_name.get(name)
        if view is None:
            continue
        spec = specs[name]
        buckets[spec.group].setdefault(spec.subgroup, []).append(view)

    groups = []
    for key, title in registry.GROUPS:
        subs = buckets.get(key) or {}
        if not subs:
            continue
        groups.append({
            "key": key,
            "title": title,
            "count": sum(len(v) for v in subs.values()),
            "subgroups": [{
                "title": sub_title,
                "count": len(items),
                "fields": items,
            } for sub_title, items in subs.items()],
        })
    return {
        "groups": groups,
        "unknown": registry.unknown_fields(names),
    }


def _audit(request: Request, username: str, detail: str) -> None:
    from ..utils.audit_log import audit

    audit(username, "配置变更", detail, request.client.host if request.client else "")


def _current(name: str):
    """写之前取一下旧值，只为审计里能写出「30 → 60」。"""
    from ..config import settings

    return getattr(settings, name, None)


@router.put("/platform-settings")
def put_platform_settings(request: Request, payload: dict):
    """批量修改可写字段。**全有或全无**：任一条不合法 ⇒ 400 且什么都没改。"""
    username, _ = _require_super_admin(request)
    changes = payload.get("changes") if isinstance(payload, dict) else None
    if not isinstance(changes, dict):
        raise HTTPException(status_code=400, detail="缺少 changes 对象")

    before = {name: _current(name) for name in changes}
    try:
        applied = set_values(changes)
    except InvalidValue as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    # 🔴 审计里**绝不出现凭据值**（审计表可查、可导出、会进备份）。
    # 普通字段仍记「旧 → 新」，凭据只记「已更新」。
    parts = [
        f"{name}: 已更新（值不回显）" if is_secret(name)
        else f"{name}: {before[name]!r} → {value!r}"
        for name, value in sorted(applied.items())
    ]
    _audit(request, username, "平台配置 修改 " + "；".join(parts))
    # 写后钩子（如 chroma 丢客户端）。🔴 提示必须回给界面 ——
    # 「已保存」和「保存后降级了」是两件事，只写日志等于瞒报。
    return {
        "applied": public_applied(applied),
        "notes": run_hooks(changes),
    }


@router.get("/entity-graph-vocab")
def get_entity_graph_vocab(request: Request):
    """研判图谱：平台追加的关系词表（仅读；只增改 custom，标准 14 种不可改）。"""
    _require_super_admin(request)
    from ..entity_graph import custom_vocab, vocab

    return {
        "kinds": custom_vocab.load(),
        "max_kinds": custom_vocab.MAX_KINDS,
        "tokens": sorted(vocab.TOKENS),
        "node_types": [{"key": nt.key, "label": nt.label} for nt in vocab.NODE_TYPES],
        "attr_modes": sorted(vocab.ATTR_MODES),
        "standard_keys": sorted(vocab.EDGE_KIND_KEYS),
    }


@router.put("/entity-graph-vocab")
def put_entity_graph_vocab(request: Request, payload: dict):
    """整份替换（全有或全无）：任何一条不合法 ⇒ 400，库与内存都不动。"""
    username, _ = _require_super_admin(request)
    from ..entity_graph import custom_vocab

    try:
        kinds = custom_vocab.save(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    _audit(request, username,
           "研判图谱 自定义关系 " + (f"{len(kinds)} 条：" + "、".join(k["key"] for k in kinds)
                                    if kinds else "清空"))
    return {"kinds": kinds}


@router.delete("/platform-settings/{name}")
def delete_platform_setting(name: str, request: Request):
    """恢复默认值（删掉覆盖行 + 内存回到覆盖前的快照）。"""
    username, _ = _require_super_admin(request)
    before = _current(name)
    try:
        value = clear_value(name)
    except InvalidValue as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    # 凭据的「恢复默认」同样不该把值写进审计/响应（旧值就是明文密钥）
    if is_secret(name):
        _audit(request, username, f"平台配置 恢复默认 {name}：已清除（值不回显）")
        public_value = "已清除"
    else:
        _audit(request, username, f"平台配置 恢复默认 {name}：{before!r} → {value!r}")
        public_value = serialize(value)
    # 恢复默认同样是"改了值" ⇒ 钩子照跑（否则 chroma 会一直用旧地址）
    return {"name": name, "value": public_value, "notes": run_hooks([name])}
