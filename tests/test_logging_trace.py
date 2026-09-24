"""B6 trace_id 贯通日志测试 —— JSONFormatter + 文件 handler JSON 化 + 上下文恢复。

覆盖：
- JSONFormatter：无 trace 作用域 → 无 trace_id 键；`with trace_context(...)` 内 → 有；
  退出后恢复 → 无；exc_info 记录 → 附加 exc 字段。
- setup_logging 文件 handler：LOG_FORMAT=json 时 data/logs/octoever.log 单行 JSON 且带 trace_id；
  text 时回到纯文本（回归不破坏既有 text 文件路径）。
- 🆕 TextFormatter（2026-09-24）：有 trace ⇒ 整行加 `[trace_id] ` 前缀；**无 trace ⇒ 与旧格式逐字节相同**。

setup_logging 会清空根 logger 的 handler 并改根级别，故每个用例前后快照还原全局状态
（handlers/级别/httpx 抑制），避免污染其它测试。
"""

from __future__ import annotations

import json
import logging

from octoever.utils.log_setup import JSONFormatter, TextFormatter, setup_logging
from octoever.utils.tracing import get_trace_id, trace_context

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


# ───────────────────────── TextFormatter：文本模式也带链路 id ─────────────────────────

class TestTextFormatter:
    """🔴 这一组守的是一对**相反**的保证：有 trace 要加前缀，**无 trace 必须一个字都不变**。

    后一条才是承重的那条 —— `LOG_FORMAT` 默认是 `text`，
    改格式而不能证明"其余一切逐字节未动"，就是拿全仓的日志消费方去赌。
    """

    _FMT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    _DATEFMT = "%Y-%m-%d %H:%M:%S"

    def _rec(self, msg: str = "一行文本") -> logging.LogRecord:
        return logging.LogRecord(_MOD, logging.INFO, "", 0, msg, None, None)

    def _plain(self) -> logging.Formatter:
        """改造前的那个 formatter（对照组）。"""
        return logging.Formatter(self._FMT, datefmt=self._DATEFMT)

    def test_without_trace_is_byte_identical_to_the_old_format(self):
        """🔴 **本改造唯一的"不破坏"保证**：没有 trace 作用域 ⇒ 输出逐字节等于旧格式。

        变异：无条件加前缀（`return f"[{tid}] {line}"` 去掉那个三元）⇒ 本条红。
        ⚠️ 对照组用 `logging.Formatter` **现场构造**，不是硬编码一个时间戳字符串 ——
        后者会因为秒数而行不定，变成一条碰运气的用例。
        """
        # 前置：本用例确实处在"无 trace"状态（否则下面比的是两行等价的东西）
        assert get_trace_id() is None
        fmt = TextFormatter(self._FMT, datefmt=self._DATEFMT)
        assert fmt.format(self._rec()) == self._plain().format(self._rec())

    def test_within_trace_prefixes_the_whole_line(self):
        """有 trace ⇒ 整行最前加 `[trace_id] `，**且除此之外一字不改**。"""
        fmt = TextFormatter(self._FMT, datefmt=self._DATEFMT)
        with trace_context("agent-abc123"):
            out = fmt.format(self._rec())
            assert get_trace_id() == "agent-abc123"   # 防假绿：确实进作用域了
        prefix = "[agent-abc123] "
        assert out.startswith(prefix)
        # 🔴 摘掉前缀必须与对照组逐字节相同 ⇒ 这条同时证明"除了前缀什么都没动"
        #   （变异：把前缀插进消息体、或顺手改了 datefmt ⇒ 红）
        assert out[len(prefix):] == self._plain().format(self._rec())
        # 退出作用域后不能再带前缀
        assert fmt.format(self._rec()) == self._plain().format(self._rec())

    def test_text_file_handler_carries_the_id(self, tmp_path):
        """端到端走**生产路径**：`setup_logging("text")` 之后文件行也带前缀。

        变异：只改 console 那一处、漏改文件 handler ⇒ 本条红。
        （`mcp_ext` 的日志正落在文件 handler 上，这才是运维真正 grep 的那份。）
        """
        snap = _snapshot_root()
        try:
            setup_logging("text", str(tmp_path))
            with trace_context("agent-1a2b3c4d"):
                logging.getLogger(_MOD).info("带链路的一行")
            logging.getLogger(_MOD).info("不带链路的一行")
            lines = (tmp_path / "octoever.log").read_text(encoding="utf-8").strip().splitlines()
            assert lines[-2].startswith("[agent-1a2b3c4d] ")
            assert "带链路的一行" in lines[-2]
            # 作用域外那一行仍逐字节是旧格式
            assert not lines[-1].startswith("[")
            assert "不带链路的一行" in lines[-1]
        finally:
            _restore_root(snap)
