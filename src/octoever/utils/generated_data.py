"""「生成数据专用库」—— 爬虫/提取生成的表不再写进业务库（每空间一个）。

## 为什么需要它

爬虫落库、提取结果在未指定数据源时走 `resolve_tenant_database_url(tenant_id)`，
也就是**业务库**（用户 `.env` 里的 `DATABASE_URL`）。结果是 `crawl_list_page_*`、
`*_ext` 这些平台生成表直接躺在业务库的 14 张业务表中间，`SHOW TABLES` 里混成一锅。

拍板（2026-10-22）：**每空间一个专用库**，落地表 + 结果表 + 总表视图都放里面。
⛔ 不用"每源一个库"：库是命名空间不是隔离单元，数量会跟源数线性膨胀。

## 怎么被选中

爬虫 `output.datasource_id == GENERATED_SENTINEL`（前端下拉里那项「生成数据专用库」）。
**只在用户显式选中时创建**，绝不改存量源的默认行为：
- 首次使用 → 按空间默认库的连接参数，在同服务器上建库 + 注册为平台数据源 + 记绑定；
- 之后 → 直接复用绑定（`generated_data`），数据源被删则视为未创建（⛔ 不从读路径重建）。

⚠️ MySQL 同实例跨库 JOIN 合法（`db1.t JOIN db2.t`，视图也能跨库引用）；**PostgreSQL
不能跨 database JOIN**。所以落地表与结果表必须落在**同一个**生成库 —— 提取结果默认
继承落地表的库（见 `extraction/engine_persist._resolve_task_datasource`）。
"""

from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger(__name__)

# 前端下拉/采集源 output.datasource_id 的哨兵值（不是真实数据源 id）
GENERATED_SENTINEL = "__generated__"
# 注册出来的数据源名（用户在数据源列表里看到的名字）
GENERATED_DS_NAME = "生成数据（自动创建）"

_DB_NAME_MAX = 64  # MySQL 标识符上限


def _slug(tenant_id: str) -> str:
    """空间 id → 安全的库名片段（只留字母数字下划线）。"""
    s = re.sub(r"[^0-9A-Za-z_]+", "_", str(tenant_id or "default")).strip("_")
    return (s or "default")[:40]


def generated_db_name(tenant_id: str) -> str:
    """每空间一个的库名（MySQL/PG）；SQLite 另行返回文件路径。"""
    return f"octoever_generated_{_slug(tenant_id)}"[:_DB_NAME_MAX]


def _sqlite_path(tenant_id: str) -> str:
    return os.path.join("data", "generated", f"{_slug(tenant_id)}.db")


def generated_datasource_id(tenant_id: str, *, create: bool = False) -> str | None:
    """当前空间绑定生成库的数据源 id；未创建（或数据源已删）→ None。

    `create=True` 时才真正建库/注册（写路径用）；读路径必须保持 `False`，
    否则一个被删掉的生成库会在"读落地表"时被**空库重建**，读出来 0 行还不报错。
    """
    from .datasource_store import get_datasource_store
    from .generated_data_store import get_generated_data_store

    rec = get_generated_data_store().get(tenant_id)
    ds_id = str(rec.get("datasource_id") or "").strip()
    if ds_id and get_datasource_store().get(tenant_id, ds_id) is not None:
        return ds_id
    if not create:
        return None
    item = ensure_generated_datasource(tenant_id)
    return item["id"] if item else None


def ensure_generated_datasource(tenant_id: str, *, emit=None) -> dict | None:
    """确保当前空间有「生成数据专用库」，返回其数据源 item；空间不存在 → None。

    幂等：已绑定/同名数据源已存在 → 直接复用，不重复建库建源。
    失败**抛异常**（建库无权限等）——调用方必须中止落库，⛔ 绝不能回落空间默认库：
    那正是这个功能要隔离掉的那个库。
    """
    from ..db.tenant_connector import resolve_tenant_database_url
    from .datasource_store import get_datasource_store
    from .db_url import parse_db_url
    from .generated_data_store import get_generated_data_store

    store = get_datasource_store()
    gstore = get_generated_data_store()
    parts = parse_db_url(resolve_tenant_database_url(tenant_id))
    db_type = (parts.get("db_type") or "").strip().lower()
    # SQLite 的"库"是文件路径；MySQL/PG 是库名
    db_name = _sqlite_path(tenant_id) if db_type == "sqlite" else generated_db_name(tenant_id)

    # 同空间并发落库（两趟采集同时首次写）时串行化：进程内共享租户锁，幂等键=库名。
    with store.tenant_write_lock(tenant_id):
        rec = gstore.get(tenant_id)
        ds_id = str(rec.get("datasource_id") or "").strip()
        if ds_id:
            item = store.get(tenant_id, ds_id)
            if item is not None:
                return item

        # 绑定丢了 / 建到一半：按 (名字, 库名) 认领已有数据源
        for it in store.list(tenant_id):
            if it.get("name") == GENERATED_DS_NAME and it.get("db_name") == db_name:
                gstore.set(tenant_id, datasource_id=it["id"], db_name=db_name)
                return it

        _create_database(parts, db_name)

        item = store.create(tenant_id, {
            "name": GENERATED_DS_NAME,
            "db_type": db_type,
            "host": parts.get("db_host") or "",
            "port": parts.get("db_port") or "",
            "user": parts.get("db_user") or "",
            "pass": parts.get("db_pass") or "",
            "db_name": db_name,
        })
        if item is None:
            return None
        gstore.set(tenant_id, datasource_id=item["id"], db_name=db_name)
        if emit is not None:
            emit("INFO", f"生成数据专用库已创建并注册为数据源: {db_name}")
        logger.info("生成数据专用库已创建: tenant=%s db=%s ds=%s",
                    tenant_id, db_name, item["id"])
        return item


def _create_database(parts: dict, db_name: str) -> None:
    """在默认库所在服务器上建库（幂等）。不支持的方言直接报错，⛔ 不静默跳过。"""
    db_type = (parts.get("db_type") or "").strip().lower()
    if db_type == "sqlite":
        parent = os.path.dirname(db_name)
        if parent:
            os.makedirs(parent, exist_ok=True)  # 文件由第一次连接时 SQLite 自动创建
        return
    if db_type not in ("mysql", "mariadb", "postgresql"):
        raise RuntimeError(
            f"数据库类型 {db_type or '(未知)'} 不支持自动创建生成库，"
            "请手动建库并在数据源里登记后，把采集源改为选择该数据源"
        )

    import sqlalchemy as sa

    from .db_url import compose_db_url

    if db_type == "postgresql":
        # 必须连一个已存在的库；且 CREATE DATABASE 不能在事务里跑（AUTOCOMMIT）
        server_parts = {**parts, "db_name": "postgres"}
        ident = '"' + db_name.replace('"', '""') + '"'
        sql = f"CREATE DATABASE {ident}"
    else:
        # MySQL：不带库名连接（不能连 mysql 系统库，账号未必有权限）
        server_parts = {**parts, "db_name": ""}
        ident = "`" + db_name.replace("`", "``") + "`"
        sql = f"CREATE DATABASE IF NOT EXISTS {ident} DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"

    engine = sa.create_engine(compose_db_url(server_parts), isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(sa.text(sql))
    except Exception as e:
        if db_type == "postgresql" and type(e).__name__ == "DuplicateDatabase":
            return  # 并发建库：另一个请求已经建好
        raise RuntimeError(
            f"创建生成库 {db_name} 失败（默认库账号可能没有建库权限）: "
            f"{type(e).__name__}: {str(e)[:200]}"
        ) from e
    finally:
        engine.dispose()
