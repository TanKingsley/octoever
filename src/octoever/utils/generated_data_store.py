"""「生成数据专用库」绑定记录 —— **每空间一个**（2026-10-22 拍板）。

爬虫落地表 / 提取结果表 / 总表视图统一落在这个库里，业务库只读不写。

存于 meta 库 `Tenant.config["generated_data"]`（不新建表、不写迁移）：

    {"datasource_id": "ds_…", "db_name": "octoever_generated_default", "created_at": "…"}

为什么不把标记塞进 datasource item：`DatasourceStore.create/update` 只白名单
`name/db_type/host/port/user/pass/db_name` 这几个键，多写的会被**静默丢掉**；
而且删除数据源时要连带清掉绑定，独立 key 的 `clear()` 更直白。

⚠️ 绑定只记 `datasource_id`，不缓存 host/user/pass —— 凭据的唯一真值仍是数据源台账。
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

_KEY = "generated_data"


class GeneratedDataStore(TenantConfigStoreMixin):
    _config_key = _KEY

    def get(self, tenant_id: str) -> dict:
        """读取绑定；未配置 / 空间不存在 → `{}`。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return {}
            cfg = self._get_config(session, tenant_id)
            rec = cfg.get(_KEY) or {}
            return copy.deepcopy(rec) if isinstance(rec, dict) else {}
        finally:
            session.close()

    @_config_locked
    def set(self, tenant_id: str, *, datasource_id: str, db_name: str) -> bool:
        """写入绑定；空间行不存在返回 False。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            cfg[_KEY] = {
                "datasource_id": datasource_id,
                "db_name": db_name,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            self._save_config(session, row, cfg)
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def clear(self, tenant_id: str) -> bool:
        """删除数据源时调用：清掉绑定，下次重新创建。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            if _KEY not in cfg:
                return False
            cfg.pop(_KEY, None)
            self._save_config(session, row, cfg)
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_store: GeneratedDataStore | None = None


def get_generated_data_store() -> GeneratedDataStore:
    global _store
    if _store is None:
        _store = GeneratedDataStore()
    return _store
