"""
管理模块 —— 配置管理、租户管理等管理员功能。
"""

from .routes import router as admin_router
from .tenant_routes import router as tenant_router
from .datasource_routes import router as datasource_router
from .asset_routes import router as asset_router
from .api_key_routes import router as api_key_router
from .mcp_ext_routes import router as mcp_ext_router
from .agent_routes import router as agent_admin_router
from .agent_skill_routes import router as agent_skill_admin_router
from .nl2sql_eval_routes import router as nl2sql_eval_router
from .prompt_gray_routes import router as prompt_gray_router
from .platform_config_routes import router as platform_config_router

admin_router.include_router(tenant_router)
admin_router.include_router(datasource_router)
admin_router.include_router(asset_router)
admin_router.include_router(api_key_router)
admin_router.include_router(mcp_ext_router)
admin_router.include_router(agent_admin_router)
admin_router.include_router(agent_skill_admin_router)
admin_router.include_router(nl2sql_eval_router)
admin_router.include_router(prompt_gray_router)
admin_router.include_router(platform_config_router)

__all__ = ["admin_router"]
