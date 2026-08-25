"""
多库真库冒烟测试 —— 本机 MySQL 可达时验证跨库内省 + 跨库 SQL。

CI / 无 MySQL 环境自动跳过（skipif 连接探测）。本机验证见项目 memory：
MySQL 组合 host 127.0.0.1 / user root / pass Cq19960128。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

MYSQL_URL = "mysql+pymysql://root:Cq19960128@127.0.0.1:3306/"
# 两个已知业务库（OctoEver demo 环境）
DB_A, DB_B = "anti_fraud_case", "crawler"


def _mysql_reachable() -> bool:
    try:
        eng = create_engine(MYSQL_URL, connect_args={"connect_timeout": 3})
        with eng.connect() as c:
            c.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _mysql_reachable(), reason="本机 MySQL 不可达，跳过真库多库冒烟")


def _connector():
    from octoever.db.connector import DatabaseConnector
    return DatabaseConnector(database_url=MYSQL_URL)


def test_multi_db_tables_info_qualified():
    """跨库内省：每个 TableInfo 带 db_name，qualified_name 为 `db.table`。"""
    conn = _connector()
    tables = conn.get_multi_db_tables_info([DB_A, DB_B])
    assert tables, "本机 MySQL 应能内省到两库的表"
    names = {t.qualified_name for t in tables}
    assert any(n.startswith(f"{DB_A}.") for n in names), f"应含 {DB_A} 库的表: {sorted(names)[:5]}"
    assert any(n.startswith(f"{DB_B}.") for n in names), f"应含 {DB_B} 库的表: {sorted(names)[:5]}"
    # 限定 DDL
    ddl = tables[0].to_ddl()
    assert ddl.startswith("CREATE TABLE "), ddl[:40]
    assert "." in ddl.split("\n")[0], "多库 DDL 应带限定名"
    # db_name 分组键
    by_name = {t.qualified_name: t for t in tables}
    sample = next(n for n in names if n.startswith(f"{DB_A}."))
    assert by_name[sample].db_name == DB_A


def test_cross_db_select_executes():
    """跨库 SELECT（引用两个库的表）可执行。"""
    conn = _connector()
    tables = conn.get_multi_db_tables_info([DB_A, DB_B])
    t_a = next(t for t in tables if t.db_name == DB_A)
    t_b = next(t for t in tables if t.db_name == DB_B)
    with conn.engine.connect() as c:
        r = c.execute(
            text(f"SELECT COUNT(*) FROM {conn._quote_qualified(DB_A, t_a.name)} "
                 f"CROSS JOIN {conn._quote_qualified(DB_B, t_b.name)}")
        ).scalar()
        assert isinstance(r, int) and r >= 0
