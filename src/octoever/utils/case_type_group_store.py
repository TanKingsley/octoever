"""B1 语义类型组快照 —— 存 `Tenant.config["investigation_case_type_groups"]`。

## 为什么不用新表

类型组是**低频写、低频读、按数据源隔离**的一小块 JSON（几十~几百个 label），
与研判计划/全库挖掘同属「本空间配置」；用 `TenantConfigStoreMixin` 的租户共享锁
串行化写入，⛔ 不新开表/迁移。

## 三条纪律

1. 🔴 读路径 `_read_config`（⛔ `_get_config`，看一眼不占租户行）。
2. 🔴 写路径 `@_config_locked` 且**只改** `investigation_case_type_groups`。
3. 🔴 快照带 `governance_version`；运行时版本不一致 ⇒ **当没有快照**（精确匹配），
   ⛔ 拿旧组继续跑 —— 那会把刚改名/新批准的码继续按旧口径合并。
"""

from __future__ import annotations

import copy
import logging

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

#: Tenant.config 顶层键。**只此一处**。
GROUPS_KEY = "investigation_case_type_groups"


class CaseTypeGroupStore(TenantConfigStoreMixin):
    _config_key = GROUPS_KEY

    def get(self, tenant_id: str, datasource_id: str) -> dict | None:
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id) or {}
        finally:
            session.close()
        snap = (cfg.get(GROUPS_KEY) or {}).get(datasource_id or "")
        return copy.deepcopy(snap) if isinstance(snap, dict) else None

    @_config_locked
    def save(self, tenant_id: str, datasource_id: str,
             snapshot: dict) -> dict | None:
        """整份覆盖该数据源的快照；租户不存在 ⇒ `None`（路由 404）。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            bucket = cfg.get(GROUPS_KEY)
            if not isinstance(bucket, dict):
                bucket = {}
            bucket[datasource_id or ""] = copy.deepcopy(snapshot)
            # 🔴 JSON 列不支持原地变更跟踪 ⇒ 必须深拷贝赋回。
            cfg[GROUPS_KEY] = bucket
            self._save_config(session, row, cfg)
            return copy.deepcopy(snapshot)
        finally:
            session.close()

    @_config_locked
    def clear(self, tenant_id: str, datasource_id: str) -> bool:
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            bucket = cfg.get(GROUPS_KEY)
            key = datasource_id or ""
            if not isinstance(bucket, dict) or key not in bucket:
                return False
            bucket.pop(key, None)
            cfg[GROUPS_KEY] = bucket
            self._save_config(session, row, cfg)
            return True
        finally:
            session.close()


def get_store() -> CaseTypeGroupStore:
    return CaseTypeGroupStore()
