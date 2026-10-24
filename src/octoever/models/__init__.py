"""OctoEver ORM models — SQLAlchemy 2.0 declarative base.

Import this package to register all models with Base.metadata
(for Alembic autogenerate support).
"""

from .base import Base, get_meta_engine, get_meta_session, init_meta_db

# Import all model modules so they register with Base.metadata
from . import core        # noqa: F401
from . import nl2sql      # noqa: F401
from . import semantic    # noqa: F401
from . import extraction  # noqa: F401
from . import chain       # noqa: F401
from . import cost        # noqa: F401
from . import review      # noqa: F401
from . import alerts      # noqa: F401
from . import schedule    # noqa: F401
from . import utilities   # noqa: F401
from . import kb          # noqa: F401
from . import crawl       # noqa: F401
from . import agent       # noqa: F401
from . import agent_eval  # noqa: F401
from . import nl2sql_eval  # noqa: F401
from . import agent_memory  # noqa: F401
# 资产台账（批 1）。🔴 漏了这一行 ⇒ create_all 不建 `data_assets`，而症状会落在
# 第一次打开数据地图时（接口 500），跟建表时机**看起来毫无关系**。
from . import catalog  # noqa: F401
# 🔴 会话附件（A1a/A1b）。**漏了这一行不会在建表时报错，而是在很久以后**：
# 表注册进 `Base.metadata` 的时机变成"第一次有人 import 到它"（`agent.attachments`
# 是懒 import 进 `conversation_store` 的）—— 于是 `create_all` 那时早就跑完了，
# 库里**没有这张表**，而**下一个**用 `Base.metadata.sorted_tables` 清库的调用方
# （`tests/conftest.py::_clean_meta_db`）会对着它发 `DELETE` ⇒
# `no such table: agent_attachments`，且报错落在**别人的用例**上（实测过）。
from . import agent_attachment  # noqa: F401
from . import mcp_ext     # noqa: F401
from . import notifications  # noqa: F401
