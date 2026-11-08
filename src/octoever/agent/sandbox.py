"""代码沙箱**客户端**（设计稿 `agent-compute-sandbox-design.md` §4.4–§4.5）。

主服务与沙箱是**两个容器**：沙箱 `network_mode: none`、只读根，两者共享一个
unix socket（compose 命名卷）。这里只负责「排队 → 发一帧 → 收一帧 → 拆文件」。

🔴 **永不抛异常**：一律返回 dict。调用方（`run_python` 工具）把 `ok=False` 转成
工具结果文本，模型据此换路 —— 沙箱没起/忙/超时都**不是**让循环崩掉的理由。

## 并发 1 为什么在客户端排队

`asyncio.Semaphore` 是**进程内**的：多 worker 各有一把，等于没限。这里用
`fcntl.flock`（跨进程，且对所有从同一 `data/` 起的副本生效）+ 一个"排队牌"
目录来做**有界排队**：

- 拿不到锁 ⇒ 等，最多 `agent_sandbox_queue_wait` 秒；
- 同时排队的人超过 `agent_sandbox_max_waiters` ⇒ 立刻回「沙箱忙，稍后再试」。

⚠️ `flock` 不可用的平台（Windows）退回"不排队"，但 unix socket 本来也不可用 ⇒
返回 `not_ready`，不会假装执行过。
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import re
import socket
import struct
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import settings

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = 1

_MAX_CODE = 20000
_MAX_TIMEOUT_S = 10
_MAX_DATASETS = 10
_MAX_DATASET_ROWS = 200
_MAX_DATASET_COLS = 64
_MAX_CELL_CHARS = 4000
_MAX_REQUEST_BYTES = 8 * 1024 * 1024
_MAX_RESPONSE_BYTES = 160 * 1024 * 1024
_CONNECT_TIMEOUT = 5.0
_READ_GRACE = 15.0

_QID_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")

try:  # pragma: no cover - Windows
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]


def _err(kind: str, message: str, **extra: Any) -> dict:
    out = {"ok": False, "error_kind": kind, "error": message}
    out.update(extra)
    return out


# ── 入参校验 ──────────────────────────────────────────────────────────────────

def _normalize_datasets(datasets: dict | None) -> dict:
    if datasets is None:
        return {}
    if not isinstance(datasets, dict):
        raise ValueError("datasets 必须是对象：{qid: {columns, rows}}")
    if len(datasets) > _MAX_DATASETS:
        raise ValueError(f"最多注入 {_MAX_DATASETS} 份数据集（实际 {len(datasets)}）")
    out: dict[str, dict] = {}
    for qid, spec in datasets.items():
        qid = str(qid)
        if not _QID_RE.match(qid):
            raise ValueError(f"数据集编号不合法: {qid!r}（只允许字母/数字/下划线，≤16 字符）")
        if not isinstance(spec, dict):
            raise ValueError(f"数据集 {qid} 必须是 {{columns, rows}}")
        columns = spec.get("columns")
        rows = spec.get("rows")
        if not isinstance(columns, list) or not isinstance(rows, list):
            raise ValueError(f"数据集 {qid} 的 columns/rows 必须是数组")
        if len(columns) > _MAX_DATASET_COLS:
            raise ValueError(f"数据集 {qid} 列数超过 {_MAX_DATASET_COLS}")
        if len(rows) > _MAX_DATASET_ROWS:
            raise ValueError(f"数据集 {qid} 行数超过 {_MAX_DATASET_ROWS}")
        for row in rows:
            if not isinstance(row, list):
                raise ValueError(f"数据集 {qid} 的每一行必须是数组")
            if len(row) != len(columns):
                raise ValueError(f"数据集 {qid} 有一行列数（{len(row)}）与列名（{len(columns)}）不一致")
            for cell in row:
                if isinstance(cell, str) and len(cell) > _MAX_CELL_CHARS:
                    raise ValueError(f"数据集 {qid} 有单元格超过 {_MAX_CELL_CHARS} 字符")
        out[qid] = {
            "columns": ["" if c is None else str(c) for c in columns],
            "rows": [["" if v is None else v for v in row] for row in rows],
        }
    return out


def _build_request(code: str, datasets: dict | None, timeout_s: int | None) -> tuple[dict, int]:
    if not isinstance(code, str):
        raise ValueError("code 必须是字符串")
    if not code.strip():
        raise ValueError("code 是空的")
    if len(code) > _MAX_CODE:
        raise ValueError(f"代码过长（{len(code)} 字符，上限 {_MAX_CODE}）")
    if "\x00" in code:
        raise ValueError("代码里不能含 NUL 字节")
    try:
        timeout = int(timeout_s if timeout_s is not None else settings.agent_sandbox_default_timeout)
    except (TypeError, ValueError):
        raise ValueError("timeout_s 必须是整数") from None
    # 夹紧而不是拒绝（与 server 同口径；回执里会回吐真值）。
    timeout = max(1, min(timeout, _MAX_TIMEOUT_S))
    req = {
        "v": PROTOCOL_VERSION,
        "op": "run",
        "run_id": uuid.uuid4().hex[:16],
        "code": code,
        "datasets": _normalize_datasets(datasets),
        "timeout_s": timeout,
    }
    try:
        size = len(json.dumps(req, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as e:
        raise ValueError(f"注入数据无法序列化：{e}") from None
    if size > _MAX_REQUEST_BYTES:
        raise ValueError(f"请求过大（{size} 字节，上限 {_MAX_REQUEST_BYTES}）")
    return req, timeout


# ── 跨进程排队 ────────────────────────────────────────────────────────────────

def _default_lock_dir() -> Path:
    return Path(settings.project_root) / "data" / "sandbox"


def _try_lock(fh) -> bool:
    if fcntl is None:  # pragma: no cover - Windows
        return True
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _release(fh) -> None:
    if fcntl is not None:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:  # pragma: no cover - 解锁失败只影响下一次
            pass
    try:
        fh.close()
    except OSError:  # pragma: no cover
        pass


def _register_waiter(waiters: Path) -> Path | None:
    try:
        waiters.mkdir(parents=True, exist_ok=True)
        marker = waiters / f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        with open(marker, "x", encoding="utf-8"):
            pass
        return marker
    except OSError as e:  # 排队牌建不出来不该拦住执行
        logger.warning("[sandbox] 写排队牌失败: %s", e)
        return None


def _count_waiters(waiters: Path, own: Path | None) -> int:
    try:
        names = list(os.scandir(waiters))
    except OSError:
        return 0
    return sum(1 for e in names if own is None or e.path != str(own))


def _acquire(lock_dir: Path, wait_s: float, max_waiters: int):
    """返回 `(fh, reason)`；`fh` 为 None 时 `reason` 是 busy/wait/error。"""
    try:
        lock_dir.mkdir(parents=True, exist_ok=True)
        fh = open(lock_dir / "run.lock", "a+", encoding="utf-8")  # noqa: SIM115 - 生命周期跨函数
    except OSError as e:
        return None, f"error:{e}"

    waiters = lock_dir / "waiters"
    marker: Path | None = None
    acquired = False
    deadline = time.monotonic() + max(0.0, float(wait_s))
    try:
        while True:
            if _try_lock(fh):
                acquired = True
                return fh, None
            if marker is None:
                marker = _register_waiter(waiters)
                if max_waiters > 0 and _count_waiters(waiters, marker) >= max_waiters:
                    return None, "busy"
            if time.monotonic() >= deadline:
                return None, "wait"
            time.sleep(0.05)
    finally:
        if marker is not None:
            try:
                os.unlink(marker)
            except OSError:
                pass
        if not acquired:
            try:
                fh.close()
            except OSError:  # pragma: no cover
                pass


# ── 帧 ────────────────────────────────────────────────────────────────────────

def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("沙箱提前关闭了连接")
        buf.extend(chunk)
    return bytes(buf)


def _roundtrip(sock_path: str, req: dict, read_timeout: float) -> dict:
    if not hasattr(socket, "AF_UNIX"):  # pragma: no cover - Windows
        return _err("not_ready", "当前平台不支持 unix socket，沙箱不可用")
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    except OSError as e:  # pragma: no cover
        return _err("not_ready", f"建不了 unix socket：{e}")
    try:
        sock.settimeout(_CONNECT_TIMEOUT)
        try:
            sock.connect(sock_path)
        except OSError as e:
            return _err("not_ready", f"沙箱未就绪（{sock_path}）：{e.strerror or e}")
        sock.settimeout(read_timeout)
        try:
            raw = json.dumps(req, ensure_ascii=False).encode("utf-8")
            sock.sendall(struct.pack("!I", len(raw)) + raw)
            (size,) = struct.unpack("!I", _recv_exact(sock, 4))
            if size <= 0 or size > _MAX_RESPONSE_BYTES:
                return _err("protocol", f"沙箱回执长度不合法: {size}")
            reply = json.loads(_recv_exact(sock, size).decode("utf-8"))
        except socket.timeout:
            return _err("timeout", f"沙箱在 {read_timeout:.0f} 秒内没有回应")
        except (OSError, ConnectionError, ValueError) as e:
            return _err("server_error", f"沙箱通信失败：{e}")
    finally:
        try:
            sock.close()
        except OSError:  # pragma: no cover
            pass
    if not isinstance(reply, dict):
        return _err("protocol", "沙箱回执不是 JSON 对象")
    return reply


def _decode_files(reply: dict) -> dict:
    """把回执里的 base64 文件拆成 bytes。形状不对 ⇒ protocol 错误（⛔ 别静默丢文件）。"""
    files = reply.get("files")
    if files is None:
        reply["files"] = []
        return reply
    if not isinstance(files, list):
        return _err("protocol", "沙箱回执的 files 不是数组")
    decoded = []
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            return _err("protocol", "沙箱回执里有形状不对的文件项")
        try:
            blob = base64.b64decode(item.get("data") or "", validate=True)
        except (binascii.Error, ValueError):
            return _err("protocol", f"沙箱回执里的文件 {item.get('name')} 解不开")
        decoded.append({
            "name": item["name"],
            "size": len(blob),
            "data": blob,
        })
    reply["files"] = decoded
    return reply


# ── 对外 ──────────────────────────────────────────────────────────────────────

def ping_sync(*, socket_path: str | None = None) -> dict:
    path = socket_path or settings.agent_sandbox_socket
    return _roundtrip(path, {"v": PROTOCOL_VERSION, "op": "ping"}, _CONNECT_TIMEOUT + 5.0)


def run_code_sync(
    code: str,
    datasets: dict | None = None,
    timeout_s: int | None = None,
    *,
    socket_path: str | None = None,
    lock_dir: str | os.PathLike | None = None,
    wait_s: float | None = None,
    max_waiters: int | None = None,
) -> dict:
    """执行一段代码。返回 dict，`ok=True` 时带 stdout/stderr/files 等。"""
    try:
        req, timeout = _build_request(code, datasets, timeout_s)
    except ValueError as e:
        return _err("invalid", str(e))

    path = socket_path or settings.agent_sandbox_socket
    locks = Path(lock_dir) if lock_dir is not None else _default_lock_dir()
    wait = settings.agent_sandbox_queue_wait if wait_s is None else wait_s
    cap = settings.agent_sandbox_max_waiters if max_waiters is None else max_waiters

    fh, reason = _acquire(locks, wait, cap)
    if fh is None:
        if reason == "busy":
            return _err("busy", "沙箱忙（同时排队的人太多），稍后再试")
        if reason == "wait":
            return _err("busy", f"沙箱排队超过 {float(wait):g} 秒，稍后再试")
        return _err("not_ready", f"沙箱排队锁不可用：{reason}")
    try:
        reply = _roundtrip(path, req, timeout + _READ_GRACE)
    finally:
        _release(fh)

    if not reply.get("ok"):
        return reply
    reply.setdefault("files", [])
    decoded = _decode_files(reply)
    if not decoded.get("ok"):
        return decoded
    decoded["timeout_s"] = reply.get("timeout_s", timeout)
    return decoded


async def run_code(
    code: str,
    datasets: dict | None = None,
    timeout_s: int | None = None,
    *,
    socket_path: str | None = None,
    lock_dir: str | os.PathLike | None = None,
    wait_s: float | None = None,
    max_waiters: int | None = None,
) -> dict:
    """`run_code_sync` 的异步包装（阻塞等锁/等 socket 都挪进线程池）。"""
    return await asyncio.to_thread(
        run_code_sync, code, datasets, timeout_s,
        socket_path=socket_path, lock_dir=lock_dir,
        wait_s=wait_s, max_waiters=max_waiters,
    )


async def ping(*, socket_path: str | None = None) -> dict:
    return await asyncio.to_thread(ping_sync, socket_path=socket_path)
