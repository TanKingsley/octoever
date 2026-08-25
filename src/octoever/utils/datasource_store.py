"""
数据源存储 —— 空间级多数据源管理。

每个空间的多个数据源列表存放在 meta 库 tenants.config["datasources"]（JSON），
避免新增表/写 Alembic migration。密码与现有 tenants.database_url 一致为明文存储。

数据源 item 结构：{id, name, db_type, host, port, user, pass, db_name}
  db_type: sqlite | mysql | postgresql | oracle | mssql
  sqlite 时 host/port/user/pass 为空，db_name 为文件路径。
"""

from __future__ import annotations

import logging
import threading
import uuid

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel

logger = logging.getLogger(__name__)

_CONFIG_KEY = "datasources"


def compose_db_url(parts: dict) -> str:
    """从独立字段拼接 DATABASE_URL（与 admin/routes.py `_compose_db_url` 同逻辑）。"""
    db_type = (parts.get("db_type") or "sqlite").strip().lower()
    if db_type == "sqlite":
        return f"sqlite:///{parts.get('db_name', 'data/dev.db')}"
    driver_map = {"mysql": "pymysql", "postgresql": "psycopg2", "oracle": "oracledb", "mssql": "pyodbc"}
    driver = driver_map.get(db_type, "")
    prefix = f"{db_type}+{driver}" if driver else db_type
    user = parts.get("user", "")
    pwd = parts.get("pass", "")
    host = parts.get("host", "localhost")
    port = parts.get("port", "")
    db = parts.get("db_name", "")
    auth = f"{user}:{pwd}@" if user else ""
    port_s = f":{port}" if port else ""
    return f"{prefix}://{auth}{host}{port_s}/{db}"


def to_public(item: dict) -> dict:
    """列表/详情接口用：去掉明文密码，带 has_password 标记。"""
    out = {k: v for k, v in item.items() if k != "pass"}
    out["has_password"] = bool(item.get("pass"))
    return out


class DatasourceStore:
    """按空间读写数据源列表（Tenant.config JSON）。线程安全。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    # ---- 私有 ----

    def _get_config(self, session, tenant_id: str) -> dict:
        row = session.query(TenantModel).filter(
            TenantModel.tenant_id == tenant_id,
        ).first()
        if row is None:
            return {}
        cfg = row.config or {}
        if not isinstance(cfg, dict):
            cfg = {}
        # 必须深拷贝：直接返回 row.config 或浅拷贝共享嵌套对象时，调用方
        # 原地变更会同步改掉 row.config 已加载的内容，_save_config 再赋回
        # 内容仍相等的对象，SQLAlchemy 视为无净变化，增删改会静默不落库。
        # 深拷贝让每次变更后的 cfg 与已加载值内容不同，commit 才会真正发出 UPDATE。
        import copy
        return copy.deepcopy(cfg)

    def _save_config(self, session, row, cfg: dict) -> None:
        from datetime import datetime
        # 复制一份再赋值：JSON 列不支持原地变更跟踪，
        # 直接赋回原对象 SQLAlchemy 不会标记 dirty，增删改会静默丢失。
        row.config = dict(cfg)
        row.updated_at = datetime.now()
        session.commit()

    def _items(self, cfg: dict) -> list[dict]:
        lst = cfg.get(_CONFIG_KEY) or []
        return [it for it in lst if isinstance(it, dict)] if isinstance(lst, list) else []

    # ---- CRUD ----

    def list(self, tenant_id: str) -> list[dict]:
        session = get_meta_session()
        try:
            return self._items(self._get_config(session, tenant_id))
        finally:
            session.close()

    def get(self, tenant_id: str, ds_id: str) -> dict | None:
        for it in self.list(tenant_id):
            if it.get("id") == ds_id:
                return dict(it)
        return None

    def create(self, tenant_id: str, item: dict) -> dict | None:
        """新增数据源，返回带 id 的完整 item；租户不存在时返回 None。"""
        ds_id = f"ds_{uuid.uuid4().hex[:12]}"
        new_item = {
            "id": ds_id,
            "name": (item.get("name") or "").strip()[:100],
            "db_type": (item.get("db_type") or "mysql").strip().lower(),
            "host": (item.get("host") or "").strip(),
            "port": (item.get("port") or "").strip(),
            "user": (item.get("user") or "").strip(),
            "pass": item.get("pass") or "",
            "db_name": (item.get("db_name") or "").strip(),
        }
        if not new_item["name"]:
            return None

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items(cfg)
            items.append(new_item)
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已创建: tenant={tenant_id}, id={ds_id}, name={new_item['name']}")
            return dict(new_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def update(self, tenant_id: str, ds_id: str, patch: dict) -> dict | None:
        """更新数据源。patch 中 pass 为空字符串/None 表示保留原密码。返回更新后的 item。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items(cfg)
            target = next((it for it in items if it.get("id") == ds_id), None)
            if target is None:
                return None
            if patch.get("name") is not None:
                target["name"] = (str(patch["name"]).strip())[:100]
            if patch.get("db_type") is not None:
                target["db_type"] = str(patch["db_type"]).strip().lower()
            for k in ("host", "port", "user", "db_name"):
                if patch.get(k) is not None:
                    target[k] = str(patch.get(k) or "").strip()
            if patch.get("pass"):  # 非空才覆盖密码
                target["pass"] = patch["pass"]
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已更新: tenant={tenant_id}, id={ds_id}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def delete(self, tenant_id: str, ds_id: str) -> bool:
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items(cfg)
            new_items = [it for it in items if it.get("id") != ds_id]
            if len(new_items) == len(items):
                return False
            cfg[_CONFIG_KEY] = new_items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已删除: tenant={tenant_id}, id={ds_id}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---- 业务表白名单（按 db 维度）----

    def set_table_scope(self, tenant_id: str, ds_id: str, db_name: str, tables: list[str]) -> dict | None:
        """设置某库的业务表白名单；tables 为空 = 全部表（清掉该库配置）。

        table_scope 存于 item["table_scope"]：{db_name: [表名...]}。
        返回更新后的 item；数据源不存在返回 None。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items(cfg)
            target = next((it for it in items if it.get("id") == ds_id), None)
            if target is None:
                return None
            scope = target.setdefault("table_scope", {})
            clean = [t.strip() for t in (tables or []) if isinstance(t, str) and t.strip()]
            if clean:
                scope[db_name or ""] = clean
            else:
                scope.pop(db_name or "", None)  # 空 = 全部表，不留空列表
            if not scope:
                target.pop("table_scope", None)
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源表范围已更新: tenant={tenant_id}, id={ds_id}, db={db_name!r}, tables={len(clean)}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_table_scope(self, tenant_id: str, ds_id: str, db_name: str | None = None) -> set[str] | None:
        """读取某库的业务表白名单；None = 全部表。

        命中 db_name 键返回其表名集合；未命中且数据源自身带库名（单库数据源）时
        兜底取 item.db_name 的配置；仍无则返回 None（不限制）。
        """
        item = self.get(tenant_id, ds_id)
        if item is None:
            return None
        scope = item.get("table_scope") or {}
        if not isinstance(scope, dict):
            return None
        names = scope.get(db_name or "")
        # 兜底：查询未指定库（None/空串）时，单库数据源用自己的 db_name 配置；
        # 指定了其他库名则不应套用自身库的范围（那是别的库）。
        if names is None and not (db_name or "").strip() and item.get("db_name"):
            names = scope.get(str(item["db_name"]))
        if not names:
            return None
        return {str(n) for n in names if isinstance(n, str) and str(n).strip()}

    # ---- 多库选择（实例级数据源持久化的参与问答库列表）----

    def set_db_selection(self, tenant_id: str, ds_id: str, db_names: list[str]) -> dict | None:
        """设置实例级数据源的多库选择；空列表 = 清掉（全部库不预选）。

        存于 item["db_selection"]（list[str]），与 table_scope 一样落 Tenant.config。
        返回更新后的 item；数据源不存在返回 None。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items(cfg)
            target = next((it for it in items if it.get("id") == ds_id), None)
            if target is None:
                return None
            clean: list[str] = []
            for n in (db_names or []):
                s = (n or "").strip()
                if s and s not in clean:
                    clean.append(s)
            clean.sort()
            if clean:
                target["db_selection"] = clean
            else:
                target.pop("db_selection", None)
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源多库选择已更新: tenant={tenant_id}, id={ds_id}, dbs={clean}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_db_selection(self, tenant_id: str, ds_id: str) -> list[str]:
        """读取数据源的多库选择；未配置返回 []。"""
        item = self.get(tenant_id, ds_id)
        if item is None:
            return []
        sel = item.get("db_selection") or []
        if not isinstance(sel, list):
            return []
        return [str(s) for s in sel if isinstance(s, str) and s.strip()]


_store: DatasourceStore | None = None
_store_lock = threading.Lock()


def get_datasource_store() -> DatasourceStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = DatasourceStore()
    return _store
