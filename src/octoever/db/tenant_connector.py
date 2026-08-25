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


def resolve_datasource_url(tenant_id: str, datasource_id: str | None = None, db_name: str | None = None) -> str:
    """解析「空间 + 数据源 + 库名」的业务库 URL。

    datasource_id 为空 → 空间默认库（resolve_tenant_database_url，忽略 db_name）。
    datasource_id 非空 → 从该空间数据源列表找对应 URL；db_name 非空则覆盖该数据源的库名
    （实例级数据源 + 库选择器用）；找不到则回退空间默认库。
    """
    if datasource_id:
        try:
            from ..utils.datasource_store import compose_db_url, get_datasource_store
            item = get_datasource_store().get(tenant_id, datasource_id)
            if item:
                if db_name:
                    item = {**item, "db_name": db_name}
                url = compose_db_url(item)
                if url:
                    return url
        except Exception as e:
            logger.warning(f"解析数据源失败（回退默认库）: tenant={tenant_id}, ds={datasource_id}: {e}")
    return resolve_tenant_database_url(tenant_id)


# ---- 多库选择（实例级数据源跨库）----


def _multi_db_key(db_names: list[str]) -> str:
    """多库选择集合 → 稳定缓存键（排序 + md5 前 10 位，前缀 m 防误撞）。"""
    import hashlib
    return "m" + hashlib.md5("\x00".join(sorted(db_names)).encode()).hexdigest()[:10]


def resolve_db_scope(db_name: str | None, db_names: list[str] | None) -> tuple[str | None, list[str] | None]:
    """规整多库参数：0 个 → 单库原样；1 个 → 并入单库；≥2 个 → 多库。

    返回 (db_name, db_names|None)，db_names 为去重去空后 ≥2 时才非 None。
    这是全链路「多库路径」的唯一触发开关。
    """
    clean: list[str] = []
    for n in (db_names or []):
        s = (n or "").strip()
        if s and s not in clean:
            clean.append(s)
    if len(clean) >= 2:
        return None, clean
    if len(clean) == 1:
        return clean[0], None
    return db_name, None


# ---- 租户级连接单例（镜像现有 store 的 dict+Lock 模式）----

_connectors: dict[str, DatabaseConnector] = {}
_connectors_lock = threading.Lock()

_executors: dict[str, SQLExecutor] = {}
_executors_lock = threading.Lock()


def get_connector(tenant_id: str = "default", datasource_id: str | None = None,
                  db_name: str | None = None, db_names: list[str] | None = None) -> DatabaseConnector:
    """获取某空间/数据源/库名的业务库连接（按 tenant + datasource + db + URL 缓存）。

    db_names ≥2 时进入多库模式：连接服务器级 URL（无默认库），键含多库集合哈希。
    """
    db_name, db_names = resolve_db_scope(db_name, db_names)
    if db_names:
        url = resolve_datasource_url(tenant_id, datasource_id, "")  # 空库名 = 服务器级
        key = f"{tenant_id}\0{datasource_id or ''}\0{_multi_db_key(db_names)}\0{url}"
    else:
        url = resolve_datasource_url(tenant_id, datasource_id, db_name)
        key = f"{tenant_id}\0{datasource_id or ''}\0{db_name or ''}\0{url}"
    with _connectors_lock:
        conn = _connectors.get(key)
        if conn is None:
            conn = DatabaseConnector(database_url=url)
            _connectors[key] = conn
        return conn


def get_executor(tenant_id: str = "default", datasource_id: str | None = None,
                 db_name: str | None = None, db_names: list[str] | None = None) -> SQLExecutor:
    """获取某空间/数据源/库名的业务库 SQL 执行器（多库时挂服务器级连接）。"""
    db_name, db_names = resolve_db_scope(db_name, db_names)
    if db_names:
        key = f"{tenant_id}\0{datasource_id or ''}\0{_multi_db_key(db_names)}"
    else:
        key = f"{tenant_id}\0{datasource_id or ''}\0{db_name or ''}"
    with _executors_lock:
        ex = _executors.get(key)
        if ex is None:
            ex = SQLExecutor(get_connector(tenant_id, datasource_id, db_name, db_names).engine)
            _executors[key] = ex
        return ex


def list_datasource_databases(tenant_id: str, datasource_id: str) -> list:
    """列出某数据源（实例级）服务器上的全部业务库名。

    mysql → SHOW DATABASES（过滤系统库）；postgresql → pg_database；
    sqlite 及其他 → 数据源自带库名返回 `[db_name]`，实例级返回 `[]`。
    任何异常整体兜底返回 `[]`。
    """
    try:
        from ..utils.datasource_store import compose_db_url, get_datasource_store
        item = get_datasource_store().get(tenant_id, datasource_id)
        if not item:
            return []
        db_type = item.get("db_type") or ""
        db_name = (item.get("db_name") or "").strip()
        if db_type in ("mysql", "postgresql"):
            return _list_server_databases(item, db_type, db_name)
        return [db_name] if db_name else []
    except Exception as e:
        logger.warning(f"列出数据源库失败: tenant={tenant_id}, ds={datasource_id}: {e}")
        return []


def _list_server_databases(item: dict, db_type: str, db_name: str) -> list:
    """连接服务器（空库名 = 服务器级 URL）列出库，过滤系统库。"""
    from ..utils.datasource_store import compose_db_url
    from sqlalchemy import create_engine, text

    system_dbs = {
        "mysql": {"information_schema", "performance_schema", "mysql", "sys"},
        "postgresql": {"postgres", "template0", "template1"},
    }
    result: list[str] = []
    # 优先连服务器级 URL；mysql 空库名可用，pg 需指定一个库（回退 item.db_name 或 postgres）
    connect_item = dict(item)
    if db_type == "postgresql" and not db_name:
        connect_item["db_name"] = "postgres"
    url = compose_db_url(connect_item)
    if not url:
        return []
    try:
        engine = create_engine(url, pool_pre_ping=True)
        try:
            with engine.connect() as conn:
                if db_type == "mysql":
                    rows = conn.execute(text("SHOW DATABASES")).fetchall()
                    result = [r[0] for r in rows if r[0]]
                else:  # postgresql
                    rows = conn.execute(text("SELECT datname FROM pg_database")).fetchall()
                    result = [r[0] for r in rows if r[0]]
        finally:
            engine.dispose()
    except Exception as e:
        logger.warning(f"连接 {db_type} 服务器列库失败: {e}")
        return []
    return sorted([d for d in result if d not in system_dbs.get(db_type, set())])


def dispose_tenant_connections(tenant_id: str) -> None:
    """定向清理某空间的全部连接与执行器（数据源增删改后调用，避免 dispose_all 全局中断）。"""
    with _connectors_lock:
        for k in [k for k in _connectors if k.startswith(f"{tenant_id}\0")]:
            conn = _connectors.pop(k, None)
            try:
                if conn is not None and conn._engine is not None:
                    conn._engine.dispose()
            except Exception:
                pass
    with _executors_lock:
        for k in [k for k in _executors if k.startswith(f"{tenant_id}\0")]:
            _executors.pop(k, None)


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
