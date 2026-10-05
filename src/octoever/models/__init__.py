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
from . import agent_memory  # noqa: F401
from . import mcp_ext     # noqa: F401
from . import notifications  # noqa: F401
