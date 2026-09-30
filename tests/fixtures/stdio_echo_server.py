"""一个**裸 JSON-RPC** 的 STDIO MCP 服务端 —— 集成用例里的"第三方"。

## 为什么手写而不是用 SDK 的 `FastMCP`

本文件要证明的东西**恰恰是 SDK 帮你藏起来的那一层**：

1. 通信真的是「stdin/stdout 上逐行 JSON-RPC」（手写才看得见这个形状）；
2. 子进程**最终拿到的环境变量**是什么（`tools/call` 把它整份回显出来）——
   这是"环境变量裁剪"唯一一条端到端证据，用 SDK 反而要多绕一层；
3. 子进程**什么时候退出**（它就是个 `for line in sys.stdin`，stdin 一关就结束）。

⚠️ 逐行、**每行都要 `flush()`**：管道是块缓冲的，不 flush 的话客户端永远等不到响应，
症状是"读超时"（看起来像服务端慢），而不是任何一条能指向本文件的错。

## 只实现四个方法

`initialize` · `notifications/initialized`（不回） · `tools/list` · `tools/call`。
其余（**含 `server/discover`**）一律回 `-32601`。

🔴 回 `-32601` 是**刻意**的：SDK 的自动协商（`mcp/client/_probe.py`）对**除 `-32022`
以外**的任何 RPC 错误都会回落到传统 `initialize()` 握手 ⇒ 本夹具不需要实现
新协议的探测方法，而客户端仍会走完整的一条装配链（这正是我们要覆盖的路径）。

`tools/call` 的返回里带 `pid`：集成用例靠它证明"每次调用是一个**新**进程"。
"""

from __future__ import annotations

import json
import os
import sys


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(mid, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": mid, "result": result})


def _error(mid, code: int, message: str) -> None:
    if mid is None:          # 通知（无 id）出错不该回响应
        return
    _send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})


def _initialize(msg) -> None:
    """回显客户端要的协议版本 —— 不然 SDK 会因为"不支持的版本"直接抛。"""
    params = msg.get("params") or {}
    _result(msg.get("id"), {
        "protocolVersion": params.get("protocolVersion") or "2025-06-18",
        "capabilities": {"tools": {"listChanged": False}},
        "serverInfo": {"name": "stdio-echo", "version": "0"},
    })


def _list_tools(msg) -> None:
    _result(msg.get("id"), {"tools": [{
        "name": "echo_env",
        "description": "回显本次子进程的环境变量名，以及指定变量的值",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    }]})


def _call_tool(msg) -> None:
    args = (msg.get("params") or {}).get("arguments") or {}
    name = args.get("name")
    payload = {
        "keys": sorted(os.environ),
        "value": os.environ.get(name, "") if isinstance(name, str) else "",
        "pid": os.getpid(),
        "cwd": os.getcwd(),
        # `sys.argv[1:]` 回显：证明参数是**列表**传进来的（没有 shell 参与），
        # 也证明 `args` 真的到达了子进程。
        "argv": list(sys.argv[1:]),
    }
    _result(msg.get("id"), {
        "content": [{"type": "text",
                     "text": json.dumps(payload, ensure_ascii=False)}],
        "isError": False,
    })


_HANDLERS = {
    "initialize": _initialize,
    "tools/list": _list_tools,
    "tools/call": _call_tool,
}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        method = msg.get("method")
        # 通知一律不回（`notifications/initialized` 是握手的一半，回了反而添乱）。
        if msg.get("id") is None:
            continue
        handler = _HANDLERS.get(method)
        if handler is None:
            _error(msg.get("id"), -32601, f"method not found: {method}")
            continue
        handler(msg)


if __name__ == "__main__":
    main()
