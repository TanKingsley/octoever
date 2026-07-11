"""
OctoEver Python SDK — 轻量 HTTP 客户端。

用法:
    from octoever_sdk import Client

    client = Client("http://your-server:8000", token="your-jwt-token")
    result = client.ask("本月销售额")
"""

from .client import Client

__version__ = "0.1.0"
__all__ = ["Client"]
