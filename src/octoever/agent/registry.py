"""智能调度（agent）的工具注册表。

🔴 **这个 `ToolSpec` 就是「外部接入」的唯一接缝。** 外部 MCP server 的工具只需
适配成同一个 `ToolSpec`，循环 / 三层超时 / 输出截断 / 成本记账 / 不可信块包装
全部复用，`loop.py` **一行都不用改**。✅ 这个契约已兑现 —— 外部工具的实现见
`octoever/mcp_ext/`（`loader.py` 造 `ToolSpec`，`guard.py` 提供 `pre_check`）。
预判的坑见 docs/agent-design.md §八，最终的形状见 docs/mcp-client-design.md §4.6。

🔴 **注册表是白名单，且不动态注册。** 模型只能调这里**已在列表里**的工具；
`build_tools` 是唯一的装配入口，模型给不出一个"凭名字要一个工具"的路径。
⚠️ **外部工具不进 `TOOL_REGISTRY`** —— 它是"随配置变化"的集合，只从
`build_tools` 的返回值合并（`tests/test_agent_tools.py` 断言该表恒等于三个内置项）。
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
        readonly: **内置工具**的装配闸门（§3.4）：非只读的内置工具在有人工确认闸门
            之前一律不装配（`build_tools` 那一行就是闸门）。🔴 **外部工具不走这道闸门**
            （D24）—— 它们的准入是「逐工具勾了启用 + 表态了数据出境口径」，
            这里的值只是**如实回显**给管理面做标签用（`mcp_ext/loader.py::_side_effect_of`）。
        handler: `async (args, ctx) -> str`；返回值是**给模型看的文本**
        pre_check: 入参前置闸门，**由适配器用闭包注入**（见 `mcp_ext/guard.py`）。
            🔴 **返回文本 = 拒绝**（那段文本按正常工具结果回喂给模型），返回 `None` = 放行。
            🔴 **绝不抛** —— `_run_one_tool` 的契约是"永不抛"（`loop.py:234`），
            拒绝与工具自身报错走**同一条**回喂路径，模型据此换个做法。
        post_process: 结果后处理（清洗 / 格式统一），在**截断之前**跑。
            🟡 分工线：**工具特有的**处理放这里，**通用的**（截断 + 不可信块包装）
            留在循环层统一做，不靠每个适配器自觉。
        side_effect: 🔴 **单纯的回显字段，谁都不许读它做判断**（D24）。取值是
            `"read"` / `"write"` / `"unknown"` 三态，外加 `""` = 非外部工具（内置三工具都不填）。
            它存在的唯一理由是**能力清单要如实标注**（`GET /api/v1/agent/tools` 里那个
            只读/可写 chip）：`readonly=False` 单看一个布尔会把「对方标了可写」与
            「对方什么都没说」压成同一句话，而那两件事的管理含义正好相反
            （前者是对方逆着自己利益说的唯一一句真话，后者零信息量）。
            ⇒ 判定**只有一个实现**：`mcp_ext/loader.py::_side_effect_of`（读远端对象）
            → `_side_effect`（读适配后的 dict）。**别在这里再算一次。**
        untrusted_output: 该工具的返回值要不要由**循环层**包成不可信块。
            🔴 默认 `False`。KB 工具**自己**逐片段包 `<untrusted_document source=…>`
            （比循环层能生成的更丰富，见 `tools.py::_kb_search`）⇒ 这里留 False 才不会双重包装；
            MCP 外部工具返回值来源不可控 ⇒ 置 `True`，交给循环层统一包。
    """

    name: str
    description: str
    input_schema: dict
    readonly: bool
    handler: Callable[[dict, ToolCtx], Awaitable[str]]
    pre_check: Callable[[dict], str | None] | None = None
    post_process: Callable[[str], str] | None = None
    side_effect: str = ""
    untrusted_output: bool = False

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
