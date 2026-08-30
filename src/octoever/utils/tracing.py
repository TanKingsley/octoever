"""轻量 trace_id —— 用 ContextVar 贯穿一段异步任务的生命周期，日志可关联。

不引入 OpenTelemetry：当前只需要「一次采集运行 ↔ 日志行」的最小关联。用法：

    from ..utils.tracing import trace_context, get_trace_id

    async def _execute_run(...):
        with trace_context(f"run-{run_id}"):
            ...  # 该作用域内所有模块 logger 在 JSON 格式下自动带 trace_id 字段

注意：ContextVar 的修改会传播到 asyncio 子任务/回调（同一 task 树），但退出
contextmanager 必须恢复旧值，防任务间串扰（用 contextmanager 而非裸 set）。
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_trace_id: ContextVar[str | None] = ContextVar("octoever_trace_id", default=None)


def get_trace_id() -> str | None:
    """当前上下文的 trace_id（无则 None）。"""
    return _trace_id.get()


def set_trace_id(tid: str | None) -> None:
    """设置当前上下文的 trace_id（不自动恢复，慎用；优先用 trace_context）。"""
    _trace_id.set(tid)


@contextmanager
def trace_context(tid: str | None):
    """进入一段带 trace_id 的作用域，退出时恢复旧值（防串扰）。"""
    token = _trace_id.set(tid)
    try:
        yield
    finally:
        _trace_id.reset(token)
