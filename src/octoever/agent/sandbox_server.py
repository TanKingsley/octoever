"""代码沙箱 sidecar（设计稿 `agent-compute-sandbox-design.md` §4.3–§4.5）。

🔴 **只允许标准库**，也不要 import 本仓任何包 —— 这个文件会被**单独挂进沙箱镜像**
（`docker-compose.yml` 的 `sandbox` 服务只读挂载它），镜像里没有 `octoever` 的依赖。
用户代码需要的 pandas/numpy 装在那个镜像里，装不到这里。

## 协议

4 字节大端无符号长度（不含自身）+ UTF-8 JSON，一问一答：

    → {"v": 1, "op": "ping"}
    ← {"ok": true, "pong": true, "pid": 12}

    → {"v": 1, "op": "run", "run_id": "r1", "code": "print(1)",
       "datasets": {"q1": {"columns": ["a"], "rows": [[1]]}},
       "timeout_s": 10}
    ← {"ok": true, "exit_code": 0, "timed_out": false, "duration_ms": 123,
       "stdout": "1\\n", "stderr": "", "stdout_truncated": false,
       "files": [{"name": "a.csv", "size": 10, "data": "<base64>"}],
       "skipped": [{"name": "big.bin", "reason": "超过单个文件上限 20MB"}]}

## 边界（每一条都对应设计稿里的一条风险）

- **并发 1**：这里的 accept 循环是单线程的 —— 但它只是**最后一道**；排队（含"队列太长就
  拒绝"）在客户端 `sandbox.py` 里用跨进程 `flock` 做，否则多 worker 各排各的。
- **超时杀进程组**：`start_new_session=True` ⇒ 子进程自成一个进程组，超时 `killpg`，
  防「父进程死了、它起的孙进程还在跑」。
- **只读根**：容器 `read_only: true`；能写的只有 `/work` 与 `/tmp` 两个 tmpfs，
  而 `/work` 每次执行前清空、`/tmp` 也清 ⇒ 跨任务残留面小（不是零，见设计稿 §4.7）。
- **降权**：容器里 server 以 root 起（要给命名卷里的 socket 目录 chmod），**每个执行体**
  用 `preexec_fn` 降到 `--uid`（默认 10001）。本地非 root 跑时自动跳过这一步。
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import logging
import os
import re
import resource
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

logger = logging.getLogger("octoever.sandbox_server")

PROTOCOL_VERSION = 1

# 请求/响应上限：请求只有代码 + 10×200 行数据，正常远小于这个数。
_MAX_FRAME = 64 * 1024 * 1024
_MAX_CODE = 20000
_MAX_TIMEOUT_S = 10
_MAX_DATASETS = 10
_MAX_DATASET_ROWS = 200
_TRUNCATE = 8000
_MAX_FILE_BYTES = 20 * 1024 * 1024
_MAX_TOTAL_BYTES = 96 * 1024 * 1024
_MAX_FILES = 10

_QID_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")


# ── 帧 ────────────────────────────────────────────────────────────────────────

def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("对端提前关闭")
        buf.extend(chunk)
    return bytes(buf)


def recv_msg(conn: socket.socket) -> dict:
    head = _recv_exact(conn, 4)
    (size,) = struct.unpack("!I", head)
    if size <= 0 or size > _MAX_FRAME:
        raise ConnectionError(f"帧长度不合法: {size}")
    raw = _recv_exact(conn, size)
    msg = json.loads(raw.decode("utf-8"))
    if not isinstance(msg, dict):
        raise ConnectionError("帧不是 JSON 对象")
    return msg


def send_msg(conn: socket.socket, msg: dict) -> None:
    raw = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    conn.sendall(struct.pack("!I", len(raw)) + raw)


# ── 工作目录 ──────────────────────────────────────────────────────────────────

def _reset_children(path: str) -> None:
    """清空目录内容，但**不删目录本身**（`/work` 可能是 tmpfs 挂载点）。"""
    try:
        entries = list(os.scandir(path))
    except FileNotFoundError:
        os.makedirs(path, exist_ok=True)
        return
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path, ignore_errors=True)
            else:
                os.unlink(entry.path)
        except OSError as e:  # 清不掉就留着；下一次执行前还会再清
            logger.warning("[sandbox] 清理 %s 失败: %s", entry.path, e)


def _clear_tmp() -> None:
    """每次执行前清 `/tmp`（设计稿 §4.5）。非 root 时删不掉的条目直接跳过。"""
    try:
        entries = list(os.scandir("/tmp"))
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path, ignore_errors=True)
            else:
                os.unlink(entry.path)
        except OSError:
            continue


def _chown(path: str, uid: int) -> None:
    # 只有 root 才 chown 得动；本机非 root 跑（测试）时跳过，⛔ 别让 EPERM 变成
    # "每个执行体都起不来"。
    if uid <= 0 or os.geteuid() != 0:
        return
    try:
        os.chown(path, uid, uid)
    except OSError as e:  # 降权执行体读不到就报错退出，不会静默
        logger.warning("[sandbox] chown %s -> %s 失败: %s", path, uid, e)


# ── 执行体 ────────────────────────────────────────────────────────────────────

def _preexec(uid: int, timeout_s: int, max_addr: int):
    def _fn() -> None:  # pragma: no cover - 子进程里跑，父进程测不到
        # RLIMIT_AS 只压**软**上限，硬上限保持原样（Linux 容器里硬上限是 infinity
        # ⇒ 等于把软上限钉死在 max_addr；macOS 不允许抬硬上限，写死 (x, x) 会
        # ValueError ⇒ 整个 preexec 失败、执行体起不来）。尽力而为，压不下去就算了：
        # 容器 cgroup 的 512M 才是物理上限。
        try:
            _soft, _hard = resource.getrlimit(resource.RLIMIT_AS)
            if _soft == resource.RLIM_INFINITY or _soft > max_addr:
                resource.setrlimit(resource.RLIMIT_AS, (max_addr, _hard))
        except (ValueError, OSError):
            pass
        cpu = max(1, timeout_s + 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        # 单个输出文件超过 25MB 直接 SIGXFSZ：比"写满 tmpfs 再被 OOM"更容易归因。
        resource.setrlimit(resource.RLIMIT_FSIZE, (25 * 1024 * 1024, 25 * 1024 * 1024))
        os.umask(0o022)
        if uid > 0 and os.geteuid() == 0:
            os.setgroups([])
            os.setgid(uid)
            os.setuid(uid)

    return _fn


def _kill_group(proc: subprocess.Popen) -> None:
    """杀**整个进程组**（`start_new_session=True` ⇒ pgid == pid）。"""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
        return
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.kill()
    except OSError:  # pragma: no cover - 已经退出
        pass


def _write_datasets(work: str, datasets: dict, uid: int) -> None:
    data_dir = os.path.join(work, "data")
    for qid, spec in datasets.items():
        if not _QID_RE.match(str(qid)):
            raise ValueError(f"数据集编号不合法: {qid!r}（只允许字母/数字/下划线，≤16 字符）")
        columns = spec.get("columns")
        rows = spec.get("rows")
        if not isinstance(columns, list) or not isinstance(rows, list):
            raise ValueError(f"数据集 {qid} 的形状必须是 columns/rows 两个数组")
        path = os.path.join(data_dir, f"{qid}.csv")
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["" if c is None else str(c) for c in columns])
            for row in rows:
                writer.writerow(["" if v is None else str(v) for v in row])
        os.chmod(path, 0o644)
        _chown(path, uid)


def _collect_files(out_dir: str) -> tuple[list[dict], list[dict]]:
    """收集 `/work/out` 里的**普通文件**，返回 (files, skipped)。

    🔴 只认 `lstat` 是普通文件的东西：符号链接一律跳过（防止把 `/etc/shadow` 之类
    通过 `out/x -> /…` 带出去），也不跟随目录软链。
    """
    files: list[dict] = []
    skipped: list[dict] = []
    total = 0
    out_real = os.path.realpath(out_dir)
    if not os.path.isdir(out_real):
        return files, skipped
    candidates: list[str] = []
    for dirpath, _dirnames, filenames in os.walk(out_real, followlinks=False):
        for name in filenames:
            candidates.append(os.path.join(dirpath, name))
    candidates.sort()
    for path in candidates:
        rel = os.path.relpath(path, out_real)
        try:
            st = os.lstat(path)
        except OSError as e:
            skipped.append({"name": rel, "reason": f"读不到: {e}"})
            continue
        if not stat.S_ISREG(st.st_mode):
            skipped.append({"name": rel, "reason": "不是普通文件（符号链接/设备等一律不收）"})
            continue
        if os.path.commonpath([out_real, os.path.realpath(path)]) != out_real:
            skipped.append({"name": rel, "reason": "路径逃出了 out 目录"})
            continue
        if st.st_size > _MAX_FILE_BYTES:
            skipped.append({"name": rel, "reason": "超过单个文件上限 20MB"})
            continue
        if len(files) >= _MAX_FILES:
            skipped.append({"name": rel, "reason": f"超过文件个数上限 {_MAX_FILES}"})
            continue
        if total + st.st_size > _MAX_TOTAL_BYTES:
            skipped.append({"name": rel, "reason": "超过全部输出总上限 96MB"})
            continue
        try:
            with open(path, "rb") as fh:
                blob = fh.read()
        except OSError as e:
            skipped.append({"name": rel, "reason": f"读不到: {e}"})
            continue
        total += len(blob)
        files.append({
            "name": rel,
            "size": len(blob),
            "data": base64.b64encode(blob).decode("ascii"),
        })
    return files, skipped


def _read_log(path: str) -> tuple[str, bool]:
    """只读回前 `_TRUNCATE` 个字符；**不把整个文件读进内存**。

    执行体的输出先落文件（`/tmp` 是 tmpfs），而不是 `PIPE` —— 否则一段
    `while True: print(...)` 会先把 **sidecar 自己**撑爆，超时杀进程都轮不到。
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return "", False
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(_TRUNCATE + 1)
    except OSError:
        return "", False
    if len(head) > _TRUNCATE:
        return head[:_TRUNCATE], True
    return head, size > len(head.encode("utf-8", errors="replace"))


def _execute(req: dict, work: str, uid: int, max_addr: int, clear_tmp: bool) -> dict:
    code = req.get("code")
    if not isinstance(code, str):
        return {"ok": False, "error_kind": "invalid", "error": "code 必须是字符串"}
    if len(code) > _MAX_CODE:
        return {"ok": False, "error_kind": "invalid",
                "error": f"代码过长（{len(code)} 字符，上限 {_MAX_CODE}）"}
    if "\x00" in code:
        return {"ok": False, "error_kind": "invalid", "error": "代码里不能含 NUL 字节"}

    run_id = str(req.get("run_id") or "")
    if not _RUN_ID_RE.match(run_id):
        return {"ok": False, "error_kind": "invalid", "error": "run_id 不合法"}

    datasets = req.get("datasets") or {}
    if not isinstance(datasets, dict) or len(datasets) > _MAX_DATASETS:
        return {"ok": False, "error_kind": "invalid",
                "error": f"datasets 必须是对象且不超过 {_MAX_DATASETS} 份"}
    for qid, spec in datasets.items():
        if not _QID_RE.match(str(qid)):
            return {"ok": False, "error_kind": "invalid", "error": f"数据集编号不合法: {qid!r}"}
        if not isinstance(spec, dict):
            return {"ok": False, "error_kind": "invalid", "error": f"数据集 {qid} 的形状不对"}
        rows = spec.get("rows")
        if not isinstance(rows, list) or len(rows) > _MAX_DATASET_ROWS:
            return {"ok": False, "error_kind": "invalid",
                    "error": f"数据集 {qid} 行数不合法（上限 {_MAX_DATASET_ROWS}）"}

    try:
        timeout_s = int(req.get("timeout_s") or _MAX_TIMEOUT_S)
    except (TypeError, ValueError):
        return {"ok": False, "error_kind": "invalid", "error": "timeout_s 必须是整数"}
    # 夹紧而不是拒绝：模型偶尔写 15/30，夹到 10 比整次失败更有用；回执里回吐真值。
    timeout_s = max(1, min(timeout_s, _MAX_TIMEOUT_S))

    if clear_tmp:
        _clear_tmp()
    os.makedirs(work, exist_ok=True)
    _reset_children(work)
    if uid > 0 and os.geteuid() == 0:
        os.chmod(work, 0o777)  # HOME=work：降权后的执行体要在自己家目录里能写临时文件
    # 🔴 顺序是契约：**先 chmod 再 chown**，⛔ 别把权限位补在后面。
    #    compose 把能力裁到只剩 SETUID/SETGID/CHOWN/DAC_OVERRIDE（**没有 CAP_FOWNER**），
    #    server 是 root，可目录一旦 chown 给 10001 就不再归它所有 —— 此时再 chmod 会
    #    直接 EPERM：`[Errno 1] Operation not permitted: '/work/out'`。
    #    而且这一步在**执行体启动之前**，所以症状是每一次 run_python 都报
    #    「沙箱内部错误」，连 `print("123")` 都跑不到第一行。
    for sub, mode in (("data", 0o755), ("out", 0o777)):
        path = os.path.join(work, sub)
        os.makedirs(path, exist_ok=True)
        os.chmod(path, mode)          # 降权后的执行体要能往 out 里写
        _chown(path, uid)
    out_dir = os.path.join(work, "out")

    try:
        _write_datasets(work, datasets, uid)
    except (ValueError, OSError) as e:
        return {"ok": False, "error_kind": "invalid", "error": f"写数据集失败: {e}"}

    main_path = os.path.join(work, "main.py")
    with open(main_path, "w", encoding="utf-8") as fh:
        fh.write(code)
    os.chmod(main_path, 0o644)
    _chown(main_path, uid)

    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": work,
        "TMPDIR": "/tmp",
        "LANG": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        # 单核：把 OpenBLAS/OpenMP 的线程池钉成 1，既省内存也让计时可复现。
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
    }
    log_dir = os.path.join(work, ".sandbox_log")
    os.makedirs(log_dir, exist_ok=True)
    out_path = os.path.join(log_dir, "stdout.txt")
    err_path = os.path.join(log_dir, "stderr.txt")
    t0 = time.monotonic()
    timed_out = False
    try:
        with open(out_path, "wb") as out_fh, open(err_path, "wb") as err_fh:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-B", main_path],
                cwd=work,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out_fh,
                stderr=err_fh,
                start_new_session=True,
                preexec_fn=_preexec(uid, timeout_s, max_addr),
            )
            try:
                proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_group(proc)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:  # 理论上 killpg -9 后不会走到；兜底
                    pass
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "error_kind": "server_error", "error": f"起不了执行体: {e}"}
    duration_ms = int((time.monotonic() - t0) * 1000)

    stdout, stdout_truncated = _read_log(out_path)
    stderr, stderr_truncated = _read_log(err_path)
    files, skipped = _collect_files(out_dir)
    return {
        "ok": True,
        "run_id": run_id,
        "exit_code": proc.returncode,
        "timed_out": timed_out,
        "timeout_s": timeout_s,
        "duration_ms": duration_ms,
        "stdout": stdout,
        "stderr": stderr,
        "stdout_truncated": stdout_truncated,
        "stderr_truncated": stderr_truncated,
        "files": files,
        "skipped": skipped,
    }


# ── 服务 ──────────────────────────────────────────────────────────────────────

def dispatch(req: dict, work: str, uid: int, max_addr: int, clear_tmp: bool) -> dict:
    if req.get("v") not in (None, PROTOCOL_VERSION):
        return {"ok": False, "error_kind": "invalid",
                "error": f"不认识的协议版本: {req.get('v')!r}"}
    op = req.get("op")
    if op == "ping":
        return {"ok": True, "pong": True, "v": PROTOCOL_VERSION, "pid": os.getpid()}
    if op == "run":
        try:
            return _execute(req, work, uid, max_addr, clear_tmp)
        except Exception as e:  # 🔴 一次执行失败不能把 server 带走
            logger.exception("[sandbox] 执行失败")
            return {"ok": False, "error_kind": "server_error", "error": f"沙箱内部错误: {e}"}
    return {"ok": False, "error_kind": "invalid", "error": f"不认识的 op: {op!r}"}


def serve(sock_path: str, work: str, uid: int, max_addr: int, clear_tmp: bool) -> None:
    sock_dir = os.path.dirname(sock_path) or "."
    os.makedirs(sock_dir, exist_ok=True)
    try:
        os.unlink(sock_path)
    except FileNotFoundError:
        pass

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(sock_path)
    # 主服务容器以非 root 的 `octoever` 用户跑 ⇒ socket 必须 0666 才连得上。
    # ⚠️ 沙箱里的执行体（uid 10001）同样能连到这个 socket；它连上来也只能再排队跑
    #    自己的代码 —— 它**已经**在执行自己的代码，所以这不是提权面（残余风险见设计稿 §4.7）。
    os.chmod(sock_path, 0o666)
    server.listen(8)
    logger.info("[sandbox] listening on %s (work=%s uid=%s)", sock_path, work, uid)

    def _stop(_signum, _frame):
        try:
            server.close()
        finally:
            raise SystemExit(0)

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _stop)
        except (ValueError, OSError):  # pragma: no cover - 非主线程
            pass

    while True:
        try:
            conn, _ = server.accept()
        except OSError:
            break
        with conn:
            try:
                req = recv_msg(conn)
                send_msg(conn, dispatch(req, work, uid, max_addr, clear_tmp))
            except (ConnectionError, OSError, ValueError) as e:
                logger.warning("[sandbox] 连接异常: %s", e)
            except Exception:  # pragma: no cover - 兜底：永不因单个连接退出
                logger.exception("[sandbox] 处理连接失败")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OctoEver 代码沙箱 sidecar")
    parser.add_argument("--socket", default="/run/sandbox/sandbox.sock")
    parser.add_argument("--work", default="/work")
    parser.add_argument("--uid", type=int, default=10001,
                        help="执行体降到的 uid（非 root 运行时自动忽略）")
    parser.add_argument("--max-addr", type=int, default=1024 * 1024 * 1024,
                        help="RLIMIT_AS 字节数（默认 1GiB；物理上限由容器 cgroup 兜）")
    parser.add_argument("--clear-tmp", action="store_true",
                        help="每次执行前清空 /tmp（只在容器里用；本机跑会误删自己人的临时文件）")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    serve(args.socket, args.work, args.uid, args.max_addr, args.clear_tmp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
