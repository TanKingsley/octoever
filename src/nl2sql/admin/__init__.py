"""
管理模块 —— 配置管理、租户管理等管理员功能。
"""

from .routes import router as admin_router

__all__ = ["admin_router"]
