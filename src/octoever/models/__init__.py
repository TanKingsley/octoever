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
# 🔴 报告运行记录（B1a）。漏这一行的症状与 `agent_attachment` 那条同族：
# `create_all` 跑完之后才有人第一次 import 到它 ⇒ 库里没有 `report_runs`，
# 而证据链写入是**刻意降级**的（warning 不抛）⇒「报告能用、但每个数字都追溯不回来」，
# 零报错。⚠️ 它同时会被 `tests/conftest.py` 的清库逻辑按 `sorted_tables` 碰到，
# 漏了就是别人的用例报 `no such table`。
from . import report  # noqa: F401
# 🔴 报告计划（B1d）。缺表症状又换了一种：**「报告」页永远是空的**，用户以为自己
# 没配过计划；而调度器 `list()` 是 fail-soft 的（返回 `[]`）⇒ 一条 warning 都看不到。
# 定时报告整条能力静默消失。
from . import report_plan  # noqa: F401
# 🆕 S4：自定义报告模板（「另存」）。漏这一行的症状：`create_all` 建表时它不在
# `Base.metadata` 里 ⇒ 服务器上永远没有这张表，而启动兜底也读的是同一份 metadata
# ⇒ 两条腿一起断，只有"另存"这一个动作坏。
from . import report_template  # noqa: F401
# 🆕 重点人员主索引（批 1）。漏这一行 ⇒ `create_all` 不建人员表，而页面只在
# 第一次打开时 500；测试清库也会因为懒 import 的时机漂到别人的用例上。
from . import personnel  # noqa: F401
# 🆕 布控规则/命中（批 3）。漏这一行 ⇒ create_all 不建表，页面只在运行时 500。
from . import control  # noqa: F401
