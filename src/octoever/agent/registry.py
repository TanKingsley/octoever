"""智能调度（agent）的工具注册表。

🔴 **这个 `ToolSpec` 就是「外部接入」的唯一接缝。** 外部 MCP server 的工具将来只需
适配成同一个 `ToolSpec`，循环 / 三层超时 / 输出截断 / 成本记账 / 不可信块包装
全部复用，`loop.py` **一行都不用改**。本批（P0）不实施外部接入，但形状先定死 ——
否则将来必然返工。预判的坑见 docs/agent-design.md §八。

🔴 **注册表是白名单，且不动态注册。** 模型只能调这里**已在列表里**的工具；
`build_tools` 是唯一的装配入口，模型给不出一个"凭名字要一个工具"的路径。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ToolCtx:
    """工具运行的服务端上下文（**不是**模型能碰的东西）。

    🔴 **这里每一个字段都绝不进 `input_schema`。** 模型的入参只暴露 `question` /
    检索关键词这类业务输入；`tenant_id` / `username` / `enable_masking` / `max_rows` /
    `datasource_id` 一律由**外层 HTTP 请求**派生。

    理由不是洁癖：这几个键只要模型能填，它就能自己决定**以谁的身份、在哪个空间、
    按不按脱敏、最多取多少行**去查 —— 而 agent 恰恰是提示词注入的兑现目标
    （KB 文档 analyst 就能上传，内容会进模型上下文）。同
    `mcp/client.py` 的「token 永不从工具参数取」，是同一族红线。
    """

    tenant_id: str
    username: str = ""
    role: str = "viewer"
    # 数据源范围：run_pipeline 走**关键字参数**（它不从 req 读这三个）
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None
    # 以下走 NLQueryRequest 的既有字段（run_pipeline 从 req 读它们）
    kb_id: str | None = None
    folder_id: str | None = None
    enable_masking: bool = False
    max_rows: int | None = None
    as_of: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    """一个可被模型调用的工具。

    Attributes:
        name: 内置工具用裸名。🔴 **外部工具必须带命名空间前缀**
            （如 `mcp__<server>__<tool>`）—— 否则与内置撞名时白名单会失效。
        description: **发现面** —— 模型完全据此决定用不用、用哪个。要写清
            "什么时候该用我"，不是写实现。
        input_schema: JSON Schema（只含业务入参，见 `ToolCtx` 的红线）
        readonly: 非只读工具在有人工确认闸门之前**一律不装配**（§3.4）。
        handler: `async (args, ctx) -> str`；返回值是**给模型看的文本**
    """

    name: str
    description: str
    input_schema: dict
    readonly: bool
    handler: Callable[[dict, ToolCtx], Awaitable[str]]

    def to_llm_tool(self) -> dict:
        """转成 LangChain `bind_tools(...)` 认的 OpenAI function 形态。

        `ChatOpenAI` / `ChatAnthropic` 都接受这种 dict；不引入 pydantic 模型，
        是为了让**外部工具**也能用同一套（它们的 schema 本来就是 JSON Schema 字符串）。
        """
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_schema,
            },
        }
