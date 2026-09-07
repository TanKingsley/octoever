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
        console.setFormatter(logging.Formatter(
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
            file_handler.setFormatter(logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            ))
        root.addHandler(file_handler)

    root.setLevel(logging.INFO)
    # 抑制 httpx 的 HTTP 请求日志（太吵）
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
