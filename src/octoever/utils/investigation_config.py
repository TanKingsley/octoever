"""研判壳的**空间级外观配置**：`Tenant.config["investigation"]["palette"]`。

## 为什么是"空间默认"而不是"用户偏好"

配色有两个层次（用户 2026-11-28 拍板）：

1. **用户侧**：`localStorage["investigation-palette"]`，只影响这台浏览器的这个人
   （顶栏切换器，前端自己写；服务端不参与）。
2. **空间默认**：本模块，影响**没自己选过**的人（开屏的兜底）。
   一个演示空间默认「指挥中心」，来的人一开就是那套观感。

开屏取值顺序（前端，见 `investigation-dist/index.html` 与 `framework.js`）：
**URL `?palette=` > 用户 localStorage > 空间默认 > `archive`**。

## 三条纪律

1. **缺键 / 畸形 = `archive`**，⛔ 不是"没有配色"（前端的 `:root` 就是档案台）；
   存了个**不在白名单里的值**也按 `archive` 渲染，但**如实回 `source="invalid"`**
   —— 界面要能说"空间配的那个值无效"，⛔ 静默当成没配过（同 `/entity-graph/pack`
   对"租户配了不存在的包"的口径：回落是对的，但必须说出来）。
2. 写路径走 `TenantConfigStoreMixin` 的跨 store 租户锁 + `FOR UPDATE`
   （与 `agent_config_store` 同一条串行化路径，防整包覆盖丢别的键）。
3. **内层块读-改-写**（`{**block, **patch}`），⛔ 别 `cfg["investigation"] = {...}` ——
   整块替换会顺手抹掉这条块里将来别的写面留下的键（`_merge_block` 那个坑）。
"""

from __future__ import annotations

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

_BLOCK = "investigation"
PALETTE_SUBKEY = "palette"
PERSONNEL_RAW_SUBKEY = "personnel_identifiers_default_raw"
DEFAULT_PERSONNEL_RAW = True
#: 受害人明文独立开关；缺键 = True（与全局开关同口径，保证存量行为不变）。
PERSONNEL_VICTIM_RAW_SUBKEY = "personnel_victim_identifiers_default_raw"
DEFAULT_PERSONNEL_VICTIM_RAW = True

#: 白名单 = 壳里真正有 CSS 的那几套（`framework.css` 的 `[data-palette=…]`）。
#: 🔴 四处必须逐字一致：这里 / `FW.palettes` / `index.html` 引导脚本的 `P` / CSS 块。
#: 判据见 `tests/test_investigation_ui_palette.py`（跨语言比对，漂移即红）。
PALETTES: tuple[str, ...] = ("archive", "command", "gov", "plain")
DEFAULT_PALETTE = "archive"


def palette_of_cfg(cfg: dict) -> tuple[str, str]:
    """`(生效值, 来源)` —— 来源 ∈ `space` / `invalid` / `default`。

    ⚠️ `invalid` 时的生效值仍是 `DEFAULT_PALETTE`：界面照常能画，
    但文案必须能说"空间配的 `<raw>` 不在白名单里"（⛔ 装作没配过）。
    """
    block = cfg.get(_BLOCK) if isinstance(cfg, dict) else None
    if not isinstance(block, dict):
        return DEFAULT_PALETTE, "default"
    raw = block.get(PALETTE_SUBKEY)
    if raw is None:
        return DEFAULT_PALETTE, "default"
    if raw in PALETTES:
        return raw, "space"
    return DEFAULT_PALETTE, "invalid"


def personnel_raw_of_cfg(cfg: dict) -> bool:
    """重点人员标识默认是否明文；缺键/畸形 ⇒ **True**（用户 2026-12-05 拍板）。"""
    block = cfg.get(_BLOCK) if isinstance(cfg, dict) else None
    if not isinstance(block, dict):
        return DEFAULT_PERSONNEL_RAW
    raw = block.get(PERSONNEL_RAW_SUBKEY)
    return DEFAULT_PERSONNEL_RAW if not isinstance(raw, bool) else raw


def personnel_victim_raw_of_cfg(cfg: dict) -> bool:
    """受害人明文独立开关；缺键/畸形 ⇒ True（存量行为不变）。"""
    block = cfg.get(_BLOCK) if isinstance(cfg, dict) else None
    if not isinstance(block, dict):
        return DEFAULT_PERSONNEL_VICTIM_RAW
    raw = block.get(PERSONNEL_VICTIM_RAW_SUBKEY)
    return (DEFAULT_PERSONNEL_VICTIM_RAW
            if not isinstance(raw, bool) else raw)


class InvestigationConfigStore(TenantConfigStoreMixin):
    """按空间读写 `Tenant.config["investigation"]`。"""

    _config_key = _BLOCK

    def personnel_default_raw(self, tenant_id: str) -> bool:
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id)
        finally:
            session.close()
        return personnel_raw_of_cfg(cfg)

    @_config_locked
    def set_personnel_default_raw(self, tenant_id: str, value: bool) -> bool | None:
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            block = cfg.get(_BLOCK)
            if not isinstance(block, dict):
                block = {}
            cfg[_BLOCK] = {**block, PERSONNEL_RAW_SUBKEY: bool(value)}
            self._save_config(session, row, cfg)
            return bool(value)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def personnel_victim_raw(self, tenant_id: str) -> bool:
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id)
        finally:
            session.close()
        return personnel_victim_raw_of_cfg(cfg)

    @_config_locked
    def set_personnel_victim_raw(self, tenant_id: str,
                                 value: bool) -> bool | None:
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            block = cfg.get(_BLOCK)
            if not isinstance(block, dict):
                block = {}
            cfg[_BLOCK] = {**block,
                           PERSONNEL_VICTIM_RAW_SUBKEY: bool(value)}
            self._save_config(session, row, cfg)
            return bool(value)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def palette(self, tenant_id: str) -> tuple[str, str]:
        """纯读（⛔ 不加行锁，见 `TenantConfigStoreMixin._read_config` 的抬头）。"""
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id)
        finally:
            session.close()
        return palette_of_cfg(cfg)

    @_config_locked
    def set_palette(self, tenant_id: str, value: str) -> str | None:
        """写空间默认配色；租户不存在 ⇒ `None`。**值必须已过白名单**（调用方 400）。"""
        if value not in PALETTES:
            raise ValueError(f"未知的 palette：{value}（可用：{'/'.join(PALETTES)}）")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            block = cfg.get(_BLOCK)
            if not isinstance(block, dict):
                block = {}
            cfg[_BLOCK] = {**block, PALETTE_SUBKEY: value}
            self._save_config(session, row, cfg)
            return value
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_store: InvestigationConfigStore | None = None


def get_investigation_config_store() -> InvestigationConfigStore:
    global _store
    if _store is None:
        _store = InvestigationConfigStore()
    return _store
