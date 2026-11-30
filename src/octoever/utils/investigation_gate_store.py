"""串并硬门（时间窗 / 空间模式）—— 存 `Tenant.config["investigation_gate"]`。

## 三个值

- `max_days`：默认 180；**0 = 不限**（⛔ 与「没有配置」混为一谈）；
- `space_mode`：`radius`（默认，有坐标按 km，缺坐标回落同区县）/
  `district`（只按区县，忽略坐标）/ `off`（不做空间门）；
- `space_km`：radius 模式的半径。

## 纪律

1. 🔴 读路径 `_read_config`（不占租户行）；写路径租户共享锁。
2. 🔴 缺键/畸形值 ⇒ **回落默认**（180 / radius / 3km），⛔ 让一条坏配置把串并打挂。
3. 🔴 0 是合法值；⛔ `value or default` 会把 0 吞回 180。
"""

from __future__ import annotations

import logging

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

GATE_KEY = "investigation_gate"
SPACE_MODES = ("radius", "district", "off")
MAX_DAYS_CAP = 3650
MAX_KM = 50.0
DEFAULTS = {"max_days": 180, "space_mode": "radius", "space_km": 3.0}


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize(raw: dict) -> dict:
    """归一成落库形状；非法值回默认（⛔ 400：一条坏配置不该让研判挂掉）。"""
    raw = raw if isinstance(raw, dict) else {}
    days = max(0, min(MAX_DAYS_CAP, _int(raw.get("max_days"), DEFAULTS["max_days"])))
    mode = str(raw.get("space_mode") or DEFAULTS["space_mode"]).strip()
    if mode not in SPACE_MODES:
        mode = DEFAULTS["space_mode"]
    km = _float(raw.get("space_km"), DEFAULTS["space_km"])
    km = max(0.1, min(MAX_KM, km))
    return {"max_days": days, "space_mode": mode, "space_km": km}


class InvestigationGateStore(TenantConfigStoreMixin):
    _config_key = GATE_KEY

    def get(self, tenant_id: str) -> dict:
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id) or {}
        finally:
            session.close()
        return normalize(cfg.get(GATE_KEY) or {})

    @_config_locked
    def save(self, tenant_id: str, raw: dict) -> dict | None:
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            gate = normalize(raw)
            cfg[GATE_KEY] = gate
            self._save_config(session, row, cfg)
            return gate
        finally:
            session.close()


def get_gate_store() -> InvestigationGateStore:
    return InvestigationGateStore()
