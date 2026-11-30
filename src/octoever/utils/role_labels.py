"""空间级角色**显示名**（`Tenant.config["role_labels"]`）。

🔴 只改显示，不改权限：`role` 码仍是 `super_admin/admin/analyst/editor/viewer`，
权限判断一行不动。缺键 / 空值 / 畸形 ⇒ 回落默认五名。
"""

from __future__ import annotations

import copy
import logging

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .permissions import ROLES
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

KEY = "role_labels"
DEFAULT_LABELS: dict[str, str] = {
    code: str(meta.get("name") or code) for code, meta in ROLES.items()
}
MAX_LABEL = 32


def normalize(raw) -> dict[str, str]:
    """五键恒在；空/非字符串/超长回落默认。未知键忽略（路由负责 400）。"""
    raw = raw if isinstance(raw, dict) else {}
    out: dict[str, str] = {}
    for code, default in DEFAULT_LABELS.items():
        value = raw.get(code)
        text = str(value).strip()[:MAX_LABEL] if isinstance(value, str) else ""
        out[code] = text or default
    return out


class RoleLabelStore(TenantConfigStoreMixin):
    _config_key = KEY

    def get(self, tenant_id: str) -> dict[str, str]:
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id) or {}
        finally:
            session.close()
        return normalize(cfg.get(KEY) or {})

    def label(self, tenant_id: str, role: str) -> str:
        return self.get(tenant_id).get(role) or DEFAULT_LABELS.get(role, role)

    @_config_locked
    def save(self, tenant_id: str, raw: dict) -> dict[str, str] | None:
        """整份写五键；租户不存在 ⇒ `None`（路由 404）。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            labels = normalize(raw)
            cfg[KEY] = copy.deepcopy(labels)
            self._save_config(session, row, cfg)
            return labels
        finally:
            session.close()


_store: RoleLabelStore | None = None


def get_role_label_store() -> RoleLabelStore:
    global _store
    if _store is None:
        _store = RoleLabelStore()
    return _store
