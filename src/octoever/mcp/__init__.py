"""MCP 服务端（③）—— 把 OctoEver 的能力暴露给外部 agent（11 只读 + 2 写）。

🔴 **红线：本包不 import 任何业务内部实现。** 每个工具都走 `client.loopback`
打真 TCP 回环到本进程的 HTTP 端口，于是 ② 的密钥校验、① 的模块闸门、
`require_permission` 与审计**各自真的跑了一遍**。绕过去（直接 import
`crawl.runner` 之类）不会报错，只会让这些全部静默失效 —— 见
`tests/test_mcp_import_boundary.py`。

分层：

* `client.py` —— 唯一的出站通道 + 调用方密钥提取
* `errors.py` —— 状态码 → 给模型看的中文解释（含「重试无用」的引导）
* `server.py` —— 11 个只读工具 + 2 个写工具，与能力发现
  （写工具为何只有两个、`octoever_extraction_run` 为何缺席：见 `server.py` 顶部）
"""

from .server import build_mcp_server

__all__ = ["build_mcp_server"]
