"""外部工具（第三方 MCP server）的接入层。

⚠️ **不是 `src/octoever/mcp/`。** 那个包是 ③「把本平台的能力暴露出去」的 MCP **服务端**，
它的 import 红线（`tests/test_mcp_import_boundary.py`）要求它**不得** import 任何业务模块。
本包方向相反：它是**客户端**，必须读业务配置、必须 import `crawl/security.py` 的
SSRF 判定 ⇒ 只能放在 `mcp/` **之外**（设计稿 D15）。

模块分工：
- `config_store.py` —— 平台级配置的读写（凭据加解密 / 脱敏 / 空值保留）
- `guard.py` —— 🔴 SSRF **两个面**的闸门（要连的地址 + 工具参数里的 URL）
- `loader.py` —— 连接、发现、适配成 `ToolSpec`、发现缓存
- `errors.py` —— 远端错误 → **面向模型**的可读文本

设计稿：`docs/mcp-client-design.md`（本包对应 P0 + P0b）。
"""

#: 外部工具名前缀：`mcp__<server_id>__<tool>`。
#: 🔴 **两处**靠它判定，且必须同源：`agent/loop.py::_tool_timeout`（外部工具走独立超时旋钮）
#: 与 `_tool_catalog`（把外部工具列进本轮目录）。定义放在 `__init__.py` 是有意的 ——
#: 这个模块**不 import 任何子模块**，所以 `agent/loop.py` 引它不会拉起 `loader` 那条
#: 依赖链（httpx2 / crawl.security）。改这个串 = 同时改命名与判定，别只改一边。
PREFIX = "mcp__"
