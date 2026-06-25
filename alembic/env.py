"""
Alembic 迁移环境配置 —— 读取 NL2SQL 项目设置中的数据库 URL。
"""

from logging.config import fileConfig

from sqlalchemy import create_engine, pool
from sqlalchemy.engine import Connection

from alembic import context

# Alembic Config 对象
config = context.config

# 配置日志
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# ---- 从项目配置读取数据库 URL ----
import sys
from pathlib import Path

# 确保项目根目录在 sys.path 中
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root / "src"))

from nl2sql.config import settings

# 使用项目配置的数据库 URL（而不是 alembic.ini 中的 sqlalchemy.url）
DATABASE_URL = settings.database_url

# 将 URL 设置回 config，以便离线模式可用
config.set_main_option("sqlalchemy.url", DATABASE_URL)

# ---- 元数据（用于 autogenerate） ----
# 如果项目使用了 SQLAlchemy ORM 模型，在这里导入 Base.metadata
# from nl2sql.models import Base
# target_metadata = Base.metadata
target_metadata = None


def run_migrations_offline() -> None:
    """离线模式：生成 SQL 脚本而不连接数据库。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：连接数据库执行迁移。"""
    connectable = create_engine(DATABASE_URL, poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
        )
        with connection.begin():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
