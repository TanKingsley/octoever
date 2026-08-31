"""数据库连接串解析 / 拼接 —— admin 配置表单与数据源台账共用的单点事实源。

D5：原先 admin/routes.py `_parse_db_url` / `_compose_db_url` 与
datasource_store.py `compose_db_url` 三份近同实现（admin 用 db_user/db_host 键，
台账用 user/host 键），extraction/engine_persist 反向 import admin.routes 取解析器。
收敛到此叶子模块：admin 侧 `_parse_db_url` 键名保持不变（db_ 前缀），
compose 兼容两套键名，URL 输出与各自测试断言逐字一致。

本模块不依赖 admin / extraction 等任何上层包，import 无环。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def parse_db_url(url: str) -> dict:
    """解析 DATABASE_URL 为独立字段（键：db_type/db_host/db_port/db_user/db_pass/db_name）。"""
    result = {"db_type": "sqlite", "db_host": "", "db_port": "", "db_user": "", "db_pass": "", "db_name": ""}
    if not url:
        return result
    try:
        # sqlite:///path
        if url.startswith("sqlite:///"):
            result["db_type"] = "sqlite"
            result["db_name"] = url.replace("sqlite:///", "")
            return result
        # dialect+driver://user:pass@host:port/db
        proto, rest = url.split("://", 1)
        if "+" in proto:
            result["db_type"] = proto.split("+")[0]
        else:
            result["db_type"] = proto
        if "@" in rest:
            auth, hostpart = rest.split("@", 1)
            if ":" in auth:
                result["db_user"], result["db_pass"] = auth.split(":", 1)
            else:
                result["db_user"] = auth
            if "/" in hostpart:
                host_port, dbname = hostpart.split("/", 1)
                if ":" in host_port:
                    result["db_host"], result["db_port"] = host_port.split(":", 1)
                else:
                    result["db_host"] = host_port
                result["db_name"] = dbname.split("?")[0]
            else:
                result["db_host"] = hostpart
    except Exception as e:
        logger.warning(f"数据库连接串解析失败: {e}")
    return result


def compose_db_url(parts: dict) -> str:
    """从独立字段拼接 DATABASE_URL。

    兼容两套字段命名：admin 表单用 db_user/db_pass/db_host/db_port，
    数据源台账用 user/pass/host/port —— 优先取 db_ 前缀键。
    """
    db_type = (parts.get("db_type") or "sqlite").strip().lower()
    if db_type == "sqlite":
        return f"sqlite:///{parts.get('db_name', 'data/dev.db')}"
    driver_map = {"mysql": "pymysql", "postgresql": "psycopg2", "oracle": "oracledb", "mssql": "pyodbc"}
    driver = driver_map.get(db_type, "")
    prefix = f"{db_type}+{driver}" if driver else db_type
    user = parts.get("db_user") or parts.get("user") or ""
    pwd = parts.get("db_pass") or parts.get("pass") or ""
    host = parts.get("db_host") or parts.get("host") or "localhost"
    port = parts.get("db_port") or parts.get("port") or ""
    db = parts.get("db_name", "")
    auth = f"{user}:{pwd}@" if user else ""
    port_s = f":{port}" if port else ""
    return f"{prefix}://{auth}{host}{port_s}/{db}"
