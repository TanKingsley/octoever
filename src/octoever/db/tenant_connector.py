"""
租户级业务库连接工厂 —— 按 tenant_id 隔离 DatabaseConnector / SQLExecutor。

URL 解析优先级：
  ① settings.tenants（env JSON 覆盖）
  ② Tenant.database_url 列（管理后台）
  ③ settings.database_url（回退，向后兼容）

独立低层模块（不 import deps.py），避免 schema/retriever、extraction 等
直接 import deps.py 造成循环依赖。
"""

from __future__ import annotations

import functools
import logging
import threading

from ..config import settings
from .connector import DatabaseConnector
from .executor import SQLExecutor

logger = logging.getLogger(__name__)


# ---- URL 解析 ----

@functools.lru_cache(maxsize=1)
def _parse_tenants_config() -> dict:
    """解析 settings.tenants JSON（形如 {"tenant_a": {"database_url": "..."}}）。"""
    raw = (settings.tenants or "").strip()
    if not raw:
        return {}
    try:
        import json
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning(f"settings.tenants 解析失败，忽略: {e}")
        return {}


def _from_settings_tenants(tenant_id: str) -> str:
    entry = _parse_tenants_config().get(tenant_id)
    if isinstance(entry, dict):
        url = (entry.get("database_url") or "").strip()
        if url:
            return url
    return ""


def _from_tenant_table(tenant_id: str) -> str:
    """从元数据库 tenants.database_url 列读取（懒 import 避免循环依赖）。"""
    try:
        from ..utils.tenant_store import get_tenant_store
        t = get_tenant_store().get(tenant_id)
        if t and getattr(t, "database_url", ""):
            return t.database_url.strip()
    except Exception as e:
        logger.debug(f"读取租户 {tenant_id} 的 database_url 失败（回退默认库）: {e}")
    return ""


def resolve_tenant_database_url(tenant_id: str) -> str:
    """解析某租户的业务库 URL，按 ①env ②元数据库列 ③默认 依次回退。"""
    url = _from_settings_tenants(tenant_id)
    if url:
        return url
    url = _from_tenant_table(tenant_id)
    if url:
        return url
    return settings.database_url


# ---- 租户级连接单例（镜像现有 store 的 dict+Lock 模式）----

_connectors: dict[str, DatabaseConnector] = {}
_connectors_lock = threading.Lock()

_executors: dict[str, SQLExecutor] = {}
_executors_lock = threading.Lock()


def get_connector(tenant_id: str = "default") -> DatabaseConnector:
    """获取某租户的业务库连接（按 tenant_id + 解析出的 URL 缓存）。"""
    url = resolve_tenant_database_url(tenant_id)
    key = f"{tenant_id}\0{url}"
    with _connectors_lock:
        conn = _connectors.get(key)
        if conn is None:
            conn = DatabaseConnector(database_url=url)
            _connectors[key] = conn
        return conn


def get_executor(tenant_id: str = "default") -> SQLExecutor:
    """获取某租户的业务库 SQL 执行器。"""
    with _executors_lock:
        ex = _executors.get(tenant_id)
        if ex is None:
            ex = SQLExecutor(get_connector(tenant_id).engine)
            _executors[tenant_id] = ex
        return ex


def dispose_all() -> None:
    """关闭所有租户的业务库连接池（供 shutdown 调用）。"""
    with _connectors_lock:
        for conn in _connectors.values():
            try:
                if conn._engine is not None:
                    conn._engine.dispose()
            except Exception:
                pass
        _connectors.clear()
    with _executors_lock:
        _executors.clear()
