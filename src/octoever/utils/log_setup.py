"""
结构化日志格式化器 —— 支持 JSON 格式输出，便于日志聚合/告警。
"""

from __future__ import annotations

import json
import logging
import time

from .tracing import get_trace_id


class JSONFormatter(logging.Formatter):
    """将日志记录格式化为单行 JSON。当前上下文存在 trace_id 时附加该字段。"""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(record.created)),
            "lvl": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        tid = get_trace_id()
        if tid:
            payload["trace_id"] = tid
        if record.exc_info and record.exc_info[0]:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    """文本格式：当前上下文有 `trace_id` 时给整行加 `[trace_id] ` 前缀。

    🔴 **没有 trace 作用域时，输出与改造前逐字节相同。** 这是契约不是巧合：
    全仓的日志消费方（grep、人工排查）默认看的就是这个格式，加前缀只该让
    **已经带 id 的那条链路**更可读，不该动其余的一切。
    `tests/test_logging_trace.py::test_text_format_without_trace_is_byte_identical`
    把这条钉住 —— 它是本改造唯一的"不破坏"保证。

    为什么改在这里，而不是去 `mcp_ext` 里一行行手抄前缀：本仓有**两套**链路标识
    （`docs/archive/mcp-client-design.md` §8.2），而第二套（`utils/tracing.py` 的 contextvar）
    的设计意图就是**自动传播** —— `create_task(_drive())` 开在
    `with trace_context(f"agent-{request_id}")` 之内（`api/routes_agent.py:286-287`），
    所以外部工具调用的日志**天然继承**它（`trace_id` 形如 `agent-1a2b3c4d`，
    本身就把 `request_id` 带在里面）。缺的从来不是"把 id 传下去"，是
    "**文本模式下根本不渲染**" —— 而 `LOG_FORMAT` 默认就是 `text`。
    ⇒ 补完既有机制，一处改动全仓受益（crawl / extraction / agent 同源），
    `mcp_ext` 零改动。

    ⚠️ 前缀加在**整行最前**（时间戳之前），不是插进消息体：行的形状仍可被
    既有的按列解析逻辑识别，且与 `[{request_id}]` 那种"消息体内的前缀"不冲突
    —— 两者会同时出现，前者定位链路、后者定位那一次提问。
    """

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        tid = get_trace_id()
        return f"[{tid}] {line}" if tid else line


def setup_logging(log_format: str = "text", log_dir: str = "") -> None:
    """根据配置设置根日志格式。

    Args:
        log_format: "text" 或 "json"
        log_dir: 日志文件目录，为空则仅输出控制台
    """
    root = logging.getLogger()
    # 移除已有 handler，避免重复
    for h in root.handlers[:]:
        root.removeHandler(h)

    # 控制台 handler
    console = logging.StreamHandler()
    if log_format == "json":
        console.setFormatter(JSONFormatter())
    else:
        console.setFormatter(TextFormatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))
    root.addHandler(console)

    # 文件 handler（按天轮转）
    if log_dir:
        from logging.handlers import TimedRotatingFileHandler
        from pathlib import Path
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        file_handler = TimedRotatingFileHandler(
            str(Path(log_dir) / "octoever.log"),
            when="midnight", interval=1, backupCount=30, encoding="utf-8",
        )
        # B6：文件 handler 与 console 同受 LOG_FORMAT 控制 —— json 时单行 JSON（含 trace_id/exc），
        # 便于 Loki/ELK 等采集端逐行解析；text 时行为不变。
        if log_format == "json":
            file_handler.setFormatter(JSONFormatter())
        else:
            file_handler.setFormatter(TextFormatter(
                "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            ))
        root.addHandler(file_handler)

    root.setLevel(logging.INFO)
    # 抑制 httpx 的 HTTP 请求日志（太吵）
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
