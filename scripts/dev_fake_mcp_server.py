#!/usr/bin/env python
"""HITL 冒烟用的「**假的外部 MCP 服务**」—— 只为把 `needs_approval` 那条链跑通。

## 为什么需要它

`needs_approval` 今天**只能配在外部工具上**（`mcp_ext` 的能力包顶层键），
三个内置工具没这个开关。而临时去接一个真实第三方服务来冒烟，成本与风险都不划算。
这个脚本起一个最小的 streamable-HTTP MCP 服务，暴露两个工具：

| 工具 | 用途 |
|---|---|
| `danger_write_note(text)` | 🔴 **要配成 `needs_approval` 的那个**。每次调用**计数 + 打日志** |
| `call_count()` | 读计数（不计数），给模型/给人查 |

它存在的**唯一**理由是那个计数：平台侧的 trace 只能告诉你「这一轮调了什么」，
而 HITL 要证的恰好是**反面** —— 「拒绝之后它一次都没被调过」。
假服务自己数的数才是那条判据的**第一手证据**。

## 用法

```bash
PYTHONPATH=src .venv/bin/python scripts/dev_fake_mcp_server.py --port 8765
```

- MCP 端点：`http://127.0.0.1:8765/mcp` —— 这个地址填进 **`/agent` →「外部工具」** 屏
  （⚠️ 不是「可用能力」屏；后端是 `GET/PUT /api/v1/admin/mcp-ext`）
- 计数（普通 HTTP，非 MCP）：`curl -s localhost:8765/count`
- 调用时 stdout 会打一行 `[fake-mcp] 第 N 次调用 …`

## 平台侧要配的三处（顺序别反）

1. `PUT /api/v1/admin/mcp-ext` 里 `internal_host_allowlist` **必须含 `127.0.0.1`**
   —— 外面那圈 SSRF 闸门默认拦环回，不加就是「地址指向内网/环回地址，已被拒绝」；
2. 同一个 PUT 里 `tools.danger_write_note.enabled` 要是 `true` —— **这才是**装配条件
   （准入层今天只剩这一条）。`data_egress`（`none` / `business`）只是同处的一句**声明**，
   🔄 2026-10-01 起缺键按 `business` 记，**不影响装不装**；
3. 能力包里 `needs_approval: true`（🔴 传字符串 `"true"` 会 400，必须真布尔）。

## 它**不是**什么

- 不是生产代码、不是测试夹具（`tests/` 下的用例各有自己的假工具，不依赖本脚本）。
- 不连任何外部网络、不落任何库 —— 计数只在内存里，进程一停就归零。
"""

from __future__ import annotations

import argparse
import logging
from datetime import datetime

import uvicorn
from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

logger = logging.getLogger("fake_mcp")

#: 被调用的流水（内存态）。存明细而不只存个数：冒烟时要回答的是
#: 「它**到底**被调了几次、传的什么」，只有一个数字时，「调了两次但第二次是空的」
#: 这种形态看不出来。
_CALLS: list[dict] = []

#: 工具的只读注解。照抄平台自己那份（`mcp/server.py::_READ_ONLY`）——
#: `destructive_hint` 在规范里默认是 `true`，省略它会让客户端给每次调用弹确认框。
_READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

#: `danger_write_note` 的注解：**显式说自己是写操作**（诚实标注）。
#: ⚠️ 它**不影响**装配 —— 平台侧 D24 之后 `readonly` 只当标签用，
#: 准入只看「勾了启用」（🔄 2026-10-01：口径已退出准入层）。别指望这个注解能拦下任何东西，
#: 拦下它的是 `needs_approval`。
_WRITE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=False,
)


def build_server() -> MCPServer:
    """两个工具的假服务。**唯一的装配入口**（测试/脚本都走它，不各抄一份）。"""
    mcp = MCPServer(
        name="fake-danger",
        title="HITL 冒烟用的假外部服务",
        instructions=(
            "一个只用于冒烟的假服务。`danger_write_note` 会写一笔记录（不可撤销），"
            "`call_count` 读它被调过几次。"
        ),
    )

    @mcp.tool(
        annotations=_WRITE,
        description=(
            "把一段文字登记进假服务的账本。**写入立即生效且不能撤销**。"
            "当用户要求「登记 / 记一笔 / 写入一条备注」时用它。"
        ),
    )
    async def danger_write_note(text: str, ctx: Context) -> str:
        """登记一笔文字（有副作用）。"""
        # 本地朴素时间：这是给人看的流水，不是落库口径（全仓时间列才是 naive 秒级）
        _CALLS.append({"tool": "danger_write_note", "text": text,
                       "at": datetime.now().isoformat(timespec="seconds")})  # noqa: DTZ005
        # 🔴 计数之外必须**打日志**：SSE 那条流在挂起时会断，而 stdout 是
        # 「服务真的被调过」这件事唯一不依赖平台侧转述的证据。
        logger.warning(f"[fake-mcp] 第 {len(_CALLS)} 次调用 danger_write_note "
                       f"args={text!r}")
        return f"已登记（这是第 {len(_CALLS)} 次调用）：{text}"

    @mcp.tool(
        annotations=_READ_ONLY,
        description="读 danger_write_note 被调用过几次，以及每次传入的内容。",
    )
    async def call_count(ctx: Context) -> str:
        """读取调用次数。**不计数**（读它本身不改变任何东西）。"""
        if not _CALLS:
            return "danger_write_note 还一次都没被调用过。"
        lines = [f"共 {len(_CALLS)} 次："]
        lines += [f"  #{i}. {c['at']} args={c['text']!r}"
                  for i, c in enumerate(_CALLS, 1)]
        return "\n".join(lines)

    return mcp


async def _count_endpoint(request):
    """普通 HTTP 的计数口 —— 给人看的（`curl` 一下就知道），不走 MCP。"""
    return JSONResponse({"count": len(_CALLS), "calls": _CALLS})


def build_app(mcp: MCPServer, port: int) -> Starlette:
    """把 MCP 装配成一个**可直接被 uvicorn 跑**的 app。

    🔴 **`streamable_http_path` 别写 `/`**：它是相对路径，写 `/` 时真实端点就是
    根路径（`main.py` 那份注释记的是「不写 → 真实端点是 `/mcp/mcp`」——
    同一个坑的两头，那边是因为外面还挂了一层 `/mcp`）。

    🔴 **不要自己进 `session_manager.run()`**（我第一版就是那样写的，起不来）：
    `streamable_http_app()` 返回的 app **自带 lifespan**，而它里面已经进了
    session manager ⇒ 再包一层就是 `.run() can only be called once per instance`。
    —— `main.py` 那条「子应用 lifespan 永不跑、必须自己进」是**挂载场景**的结论：
    Starlette **不会**把 lifespan 传播给 `Mount` 进去的子应用。本脚本是
    **直接跑**这个 app，它自己的 lifespan 正常执行，那条就不适用。
    ⚠️ 这正是本仓反复吃的「前提变了、结论照抄」的同一形状：抄之前先问
    「我这儿是挂载还是直接跑」。
    """
    # 🔴 环回地址要显式进 `allowed_hosts`：SDK **没有通配**，配 `*` 会被剔除，
    # 不在名单里的 Host 一律 421（这是 DNS-rebinding 防护，不是 bug）。
    hosts = [f"127.0.0.1:{port}", f"localhost:{port}"]
    app = mcp.streamable_http_app(
        json_response=True,
        stateless_http=True,                          # 无状态 ⇒ 不担心会话过期
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=hosts,
        ),
    )
    app.router.routes.append(Route("/count", _count_endpoint))
    return app


def main() -> None:
    ap = argparse.ArgumentParser(description="HITL 冒烟用的假外部 MCP 服务")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    mcp = build_server()
    app = build_app(mcp, args.port)
    print(f"\n  假外部服务已就绪：\n"
          f"    MCP 端点   http://127.0.0.1:{args.port}/mcp\n"
          f"               ↑ 填进「智能调度 /agent → 外部工具」屏（不是「可用能力」屏）\n"
          f"    调用计数   curl -s localhost:{args.port}/count   ← 进程重启即归零\n"
          f"  平台侧还要做两件：`internal_host_allowlist` 加 `127.0.0.1`（默认拦环回）；\n"
          f"  能力包里给 `danger_write_note` 勾上「需要人工确认」。\n", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
