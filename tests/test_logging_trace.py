"""B6 trace_id 贯通日志测试 —— JSONFormatter + 文件 handler JSON 化 + 上下文恢复。

覆盖：
- JSONFormatter：无 trace 作用域 → 无 trace_id 键；`with trace_context(...)` 内 → 有；
  退出后恢复 → 无；exc_info 记录 → 附加 exc 字段。
- setup_logging 文件 handler：LOG_FORMAT=json 时 data/logs/octoever.log 单行 JSON 且带 trace_id；
  text 时回到纯文本（回归不破坏既有 text 文件路径）。

setup_logging 会清空根 logger 的 handler 并改根级别，故每个用例前后快照还原全局状态
（handlers/级别/httpx 抑制），避免污染其它测试。
"""

from __future__ import annotations

import json
import logging

from octoever.utils.log_setup import JSONFormatter, setup_logging
from octoever.utils.tracing import trace_context

_MOD = "octoever.test_b6logging"

_LOUDERS = ("httpx", "httpcore")


def _snapshot_root():
    root = logging.getLogger()
    return (
        root.handlers[:],
        root.level,
        {n: logging.getLogger(n).level for n in _LOUDERS},
    )


def _restore_root(snap):
    root = logging.getLogger()
    for h in root.handlers[:]:
        root.removeHandler(h)
    for h in snap[0]:
        root.addHandler(h)
    root.setLevel(snap[1])
    for n in _LOUDERS:
        logging.getLogger(n).setLevel(snap[2][n])


# ───────────────────────── JSONFormatter 字段 ─────────────────────────

class TestJSONFormatter:
    def test_no_trace_no_trace_id(self):
        fmt = JSONFormatter()
        rec = logging.LogRecord(_MOD, logging.INFO, "", 0, "无 trace 作用域", None, None)
        out = json.loads(fmt.format(rec))
        assert out["msg"] == "无 trace 作用域"
        assert out["lvl"] == "INFO"
        assert "trace_id" not in out

    def test_within_trace_has_trace_id(self):
        fmt = JSONFormatter()
        rec = logging.LogRecord(_MOD, logging.INFO, "", 0, "trace 内", None, None)
        with trace_context("q-abc123"):
            out = json.loads(fmt.format(rec))
        assert out["trace_id"] == "q-abc123"

    def test_trace_restored_after_exit(self):
        """退出 trace_context 后 get_trace_id 恢复旧值（防任务间串扰）。"""
        from octoever.utils.tracing import get_trace_id

        fmt = JSONFormatter()
        rec = logging.LogRecord(_MOD, logging.INFO, "", 0, "恢复后", None, None)
        assert get_trace_id() is None
        with trace_context("task-77"):
            assert get_trace_id() == "task-77"
            json.loads(fmt.format(rec))  # 作用域内确实带
        assert get_trace_id() is None
        out = json.loads(fmt.format(rec))
        assert "trace_id" not in out

    def test_exc_info_adds_exc_field(self):
        fmt = JSONFormatter()
        try:
            raise ValueError("boom")
        except ValueError:
            rec = logging.LogRecord(_MOD, logging.ERROR, "", 0, "带异常", None, None)
            rec.exc_info = __import__("sys").exc_info()
        out = json.loads(fmt.format(rec))
        assert "boom" in out["exc"]
        assert "ValueError" in out["exc"]


# ───────────────────────── 文件 handler JSON 化 ─────────────────────────

class TestFileHandlerJSON:
    def test_json_format_file_roundtrip(self, tmp_path):
        snap = _snapshot_root()
        try:
            setup_logging("json", str(tmp_path))
            logger = logging.getLogger(_MOD)
            with trace_context("q-file1"):
                logger.info("文件 JSON 行")
            # StreamHandler/FileHandler 每次 emit 已 flush，直接读
            line = (tmp_path / "octoever.log").read_text(encoding="utf-8").strip().splitlines()[0]
            payload = json.loads(line)
            assert payload["msg"] == "文件 JSON 行"
            assert payload["logger"] == _MOD
            assert payload["trace_id"] == "q-file1"
            assert {"ts", "lvl", "logger", "msg", "trace_id"} <= set(payload)
        finally:
            _restore_root(snap)

    def test_text_format_file_stays_text(self, tmp_path):
        snap = _snapshot_root()
        try:
            setup_logging("text", str(tmp_path))
            logging.getLogger(_MOD).info("文本行保留")
            lines = (tmp_path / "octoever.log").read_text(encoding="utf-8").strip().splitlines()
            last = lines[-1]
            assert not last.lstrip().startswith("{")  # 非 JSON
            assert "文本行保留" in last
        finally:
            _restore_root(snap)
