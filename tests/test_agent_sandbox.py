"""代码沙箱 sidecar 的判据（设计稿 `docs/agent-compute-sandbox-design.md` §4.8）。

- **单元/协议测**（默认跑）：起一个**真** server 子进程（临时 unix socket + 临时 work），
  再用客户端跑真代码。⛔ 不用假客户端 —— 帧、超时、杀进程组这些正是要验的东西。
- **容器边界测**（`SANDBOX_INTEGRATION=1` 才跑）：断网、只读根。它们**在本机必红**
  （本机有网络、根可写），所以默认跳过；CI 也不带 Docker。

⚠️ 沙箱代码的证据：server 是**子进程**、每次从磁盘读 `sandbox_server.py`，
所以 `scripts/mutate.py` 改文件后子进程一定读得到改后的版本。
"""

from __future__ import annotations

import json
import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

from octoever.agent import sandbox

_SERVER = Path(sandbox.__file__).with_name("sandbox_server.py")


# ── 装置 ──────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def server():
    # ⚠️ 路径要短：`AF_UNIX` 的 sun_path 上限是 104 字节（macOS/BSD 更严），
    #    pytest 的 tmp_path 常常超过它 ⇒ 服务端 bind 直接 "AF_UNIX path too long"。
    import shutil
    import tempfile

    base = Path(tempfile.mkdtemp(prefix="sbx-", dir="/tmp"))
    sock_path = str(base / "s.sock")
    work = base / "work"
    work.mkdir()
    proc = subprocess.Popen(
        [sys.executable, str(_SERVER), "--socket", sock_path, "--work", str(work)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    deadline = time.time() + 15
    while time.time() < deadline:
        if Path(sock_path).exists():
            break
        if proc.poll() is not None:
            _out, err = proc.communicate()
            raise RuntimeError(f"sandbox_server 起不来：{err.decode('utf-8', 'replace')}")
        time.sleep(0.05)
    else:
        proc.kill()
        raise RuntimeError("sandbox_server 15 秒内没建出 socket")
    yield sock_path, work
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:  # pragma: no cover
        proc.kill()
    shutil.rmtree(base, ignore_errors=True)


@pytest.fixture(scope="module")
def locks(tmp_path_factory):
    return str(tmp_path_factory.mktemp("sandbox-locks"))


def _call(server, locks, code, datasets=None, timeout_s=None, **kw):
    sock_path, _work = server
    return sandbox.run_code_sync(
        code, datasets, timeout_s,
        socket_path=sock_path, lock_dir=locks, **kw,
    )


def _raw(sock_path: str, req: dict, timeout: float = 30.0) -> dict:
    """绕过客户端校验，直接说协议 —— 验的是**服务端**那道边界。"""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(sock_path)
        raw = json.dumps(req, ensure_ascii=False).encode("utf-8")
        sock.sendall(struct.pack("!I", len(raw)) + raw)
        head = b""
        while len(head) < 4:
            chunk = sock.recv(4 - len(head))
            if not chunk:
                raise AssertionError("server 没回帧头")
            head += chunk
        (size,) = struct.unpack("!I", head)
        buf = b""
        while len(buf) < size:
            chunk = sock.recv(size - len(buf))
            if not chunk:
                raise AssertionError("server 回帧不完整")
            buf += chunk
        return json.loads(buf.decode("utf-8"))
    finally:
        sock.close()


# ── 正常路 ────────────────────────────────────────────────────────────────────

def test_ping_roundtrip(server):
    sock_path, _work = server
    reply = sandbox.ping_sync(socket_path=sock_path)
    assert reply["ok"] is True and reply["pong"] is True


def test_run_returns_stdout_stderr_and_exit_code(server, locks):
    r = _call(server, locks, (
        "import sys\n"
        "print('out-here')\n"
        "print('err-here', file=sys.stderr)\n"
        "sys.exit(3)\n"
    ))
    assert r["ok"] is True
    assert r["exit_code"] == 3
    assert r["timed_out"] is False
    assert "out-here" in r["stdout"]
    assert "err-here" in r["stderr"]


def test_datasets_become_csv_files(server, locks):
    r = _call(
        server, locks,
        "import csv, os\n"
        "with open('data/q1.csv', encoding='utf-8', newline='') as fh:\n"
        "    print(list(csv.reader(fh)))\n"
        "print(sorted(os.listdir('data')))\n",
        datasets={"q1": {"columns": ["区域", "金额"], "rows": [["华东", 10], ["华南", 20.5]]}},
    )
    assert r["ok"] is True
    assert "华东" in r["stdout"]
    assert "20.5" in r["stdout"]
    # ⛔ 只注入被点名的数据集：代码不能从 data/ 里翻出别的东西
    assert "['q1.csv']" in r["stdout"]


def test_out_files_are_returned(server, locks):
    r = _call(server, locks, (
        "with open('out/result.csv', 'w', encoding='utf-8') as fh:\n"
        "    fh.write('a,b\\n1,2\\n')\n"
    ))
    assert r["ok"] is True
    assert [f["name"] for f in r["files"]] == ["result.csv"]
    assert r["files"][0]["data"] == b"a,b\n1,2\n"


def test_files_outside_out_are_not_returned(server, locks):
    r = _call(server, locks, "open('secret.txt', 'w').write('nope')\n")
    assert r["ok"] is True
    assert r["files"] == []


# ── 边界 ──────────────────────────────────────────────────────────────────────

def test_timeout_kills_whole_process_group(server, locks):
    """父进程被超时杀掉时，它起的孙进程不能活下来（`killpg` 的那条判据）。"""
    r = _call(server, locks, (
        "import subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print('child', p.pid, file=sys.stderr, flush=True)\n"
        "time.sleep(60)\n"
    ), timeout_s=1)
    assert r["ok"] is True
    assert r["timed_out"] is True
    assert r["duration_ms"] < 15000, "超时后没有立刻杀回来"
    child_pid = int(r["stderr"].split()[1])
    deadline = time.time() + 3
    while time.time() < deadline:
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        pytest.fail("孙进程还活着 —— 只杀了父进程，没杀进程组")


def test_stdout_truncated_at_8000(server, locks):
    r = _call(server, locks, "print('a' * 10000)\n")
    assert r["ok"] is True
    assert len(r["stdout"]) == 8000
    assert r["stdout_truncated"] is True


def test_symlinks_in_out_are_skipped(server, locks):
    """🔴 软链**一律不收**，哪怕它指向 out 内部（否则可以把任意宿主文件挂成"产物"）。

    ⚠️ 软链目标要在 out 内部：指向 out 外时，下面的 realpath 检查也会拦住它，
    那样即便去掉 `S_ISREG` 判据本用例仍然绿 ⇒ 变异测不出来（SB-3 就是这么暴露的）。
    """
    r = _call(server, locks, (
        "import os\n"
        "with open('out/target.txt', 'w') as fh:\n"
        "    fh.write('ok')\n"
        "os.symlink('target.txt', 'out/leak')\n"
    ))
    assert r["ok"] is True
    assert [f["name"] for f in r["files"]] == ["target.txt"]
    assert any(s["name"] == "leak" and "符号链接" in s["reason"] for s in r["skipped"])


def test_oversized_out_file_is_skipped_not_returned(server, locks):
    r = _call(server, locks, (
        "fh = open('out/huge.bin', 'wb')\n"
        "fh.truncate(21 * 1024 * 1024)\n"
        "fh.close()\n"
    ))
    assert r["ok"] is True
    assert r["files"] == []
    assert any("20MB" in s["reason"] for s in r["skipped"])


# ── 服务端校验（绕过客户端，直接说协议） ─────────────────────────────────────

def test_server_rejects_path_traversal_qid(server):
    sock_path, _work = server
    reply = _raw(sock_path, {
        "v": 1, "op": "run", "run_id": "r1", "code": "print(1)",
        "datasets": {"../escape": {"columns": ["a"], "rows": []}},
        "timeout_s": 3,
    })
    assert reply["ok"] is False
    assert reply["error_kind"] == "invalid"


def test_server_rejects_unknown_protocol_version(server):
    sock_path, _work = server
    reply = _raw(sock_path, {"v": 99, "op": "ping"})
    assert reply["ok"] is False and reply["error_kind"] == "invalid"


def test_server_clamps_timeout_to_hard_cap(server):
    sock_path, _work = server
    reply = _raw(sock_path, {
        "v": 1, "op": "run", "run_id": "r2", "code": "print(1)",
        "datasets": {}, "timeout_s": 999,
    })
    assert reply["ok"] is True
    assert reply["timeout_s"] == 10


# ── 客户端校验与降级 ─────────────────────────────────────────────────────────

def test_client_rejects_ragged_dataset(server, locks):
    r = _call(server, locks, "print(1)", datasets={
        "q1": {"columns": ["a", "b", "c"], "rows": [[1, 2]]},
    })
    assert r["ok"] is False and r["error_kind"] == "invalid"
    assert "列数" in r["error"]


def test_client_rejects_too_many_rows(server, locks):
    r = _call(server, locks, "print(1)", datasets={
        "q1": {"columns": ["a"], "rows": [["x"]] * 201},
    })
    assert r["ok"] is False and r["error_kind"] == "invalid"
    assert "超过 200" in r["error"]


def test_client_rejects_empty_code(server, locks):
    r = _call(server, locks, "   ")
    assert r["ok"] is False and r["error_kind"] == "invalid"


def test_not_ready_is_a_result_not_an_exception(tmp_path):
    r = sandbox.run_code_sync(
        "print(1)",
        socket_path=str(tmp_path / "missing.sock"),
        lock_dir=str(tmp_path / "locks"),
    )
    assert r["ok"] is False
    assert r["error_kind"] == "not_ready"


def test_busy_when_someone_holds_the_lock(server, locks, tmp_path):
    """跨进程锁被占 ⇒ 有界等待后回 busy，⛔ 不是无限等、也不是抛异常。"""
    fcntl = pytest.importorskip("fcntl")
    lock_dir = tmp_path / "held-locks"
    lock_dir.mkdir()
    fh = open(lock_dir / "run.lock", "a+", encoding="utf-8")
    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        r = _call(server, lock_dir, "print(1)", wait_s=0.05, max_waiters=1)
    finally:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()
    assert r["ok"] is False
    assert r["error_kind"] == "busy"


# ── 容器边界（本机必红 ⇒ 默认跳过） ─────────────────────────────────────────

@pytest.mark.skipif(os.getenv("SANDBOX_INTEGRATION") != "1",
                    reason="需要真容器：SANDBOX_INTEGRATION=1 docker compose run …")
def test_container_has_no_network_and_read_only_root(server, locks):
    net = _call(server, locks, (
        "import socket\n"
        "socket.create_connection(('1.1.1.1', 80), timeout=2)\n"
    ), timeout_s=5)
    assert net["ok"] is True and net["exit_code"] != 0, "沙箱里居然连得出去"

    root = _call(server, locks, "open('/.probe', 'w').write('x')\n")
    assert root["ok"] is True and root["exit_code"] != 0, "沙箱根目录居然可写"


def test_work_subdirs_chmod_before_chown(tmp_path, monkeypatch):
    """🔴 顺序是契约：**先 chmod 再 chown**。

    容器里 `cap_drop: ALL`、只留 SETUID/SETGID/CHOWN/DAC_OVERRIDE（**没有 CAP_FOWNER**），
    而 server 是 root —— `/work/out` 一旦 chown 给 10001，root 再 chmod 就是
    `[Errno 1] Operation not permitted: '/work/out'`。这一步在**执行体启动之前**，
    所以症状是每次 run_python 都报「沙箱内部错误」，`print("123")` 都跑不到。

    本机不是 root，真实 chmod/chown 都不会 EPERM（`_chown` 甚至直接 return），
    所以这里判的是**调用顺序**，不是权限结果。
    """
    from octoever.agent import sandbox_server as srv

    work = str(tmp_path / "w")
    work_abs = os.path.abspath(work)
    events = []
    real_chmod = os.chmod

    def chmod(path, mode, *a, **kw):
        if os.path.abspath(path).startswith(work_abs):
            events.append(("chmod", os.path.abspath(path)))
        return real_chmod(path, mode, *a, **kw)

    monkeypatch.setattr(srv.os, "chmod", chmod)
    monkeypatch.setattr(srv, "_chown",
                        lambda path, uid: events.append(("chown", os.path.abspath(path))))

    r = srv._execute({"code": "print(1)", "run_id": "r1"}, work, 10001, 0, False)
    assert r["ok"] is True and r["exit_code"] == 0

    out_abs = os.path.abspath(os.path.join(work, "out"))
    seq = [kind for kind, path in events if path == out_abs]
    assert seq[:2] == ["chmod", "chown"], (
        "chown 不能排在 chmod 前面：先改属主再 chmod，root 在没有 CAP_FOWNER 时就是 EPERM"
    )


# ── 变异清单（跑法：python scripts/mutate.py tests/test_agent_sandbox.py） ──

MUTATIONS = [
    ("SB-1 超时只杀父进程（去掉 killpg）", "src/octoever/agent/sandbox_server.py",
     "                timed_out = True\n                _kill_group(proc)\n",
     "                timed_out = True\n",
     "tests/test_agent_sandbox.py::test_timeout_kills_whole_process_group"),

    ("SB-2 取消 stdout 截断", "src/octoever/agent/sandbox_server.py",
     "    if len(head) > _TRUNCATE:\n",
     "    if False:\n",
     "tests/test_agent_sandbox.py::test_stdout_truncated_at_8000"),

    ("SB-3 out 里不再只收普通文件（符号链接会被带回）", "src/octoever/agent/sandbox_server.py",
     "        if not stat.S_ISREG(st.st_mode):\n",
     "        if False:\n",
     "tests/test_agent_sandbox.py::test_symlinks_in_out_are_skipped"),

    ("SB-4 数据集编号不再做白名单（可穿越）", "src/octoever/agent/sandbox_server.py",
     '_QID_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")\n',
     '_QID_RE = re.compile(r"^.*$")\n',
     "tests/test_agent_sandbox.py::test_server_rejects_path_traversal_qid"),

    ("SB-5 服务端不再夹紧超时上限", "src/octoever/agent/sandbox_server.py",
     "    timeout_s = max(1, min(timeout_s, _MAX_TIMEOUT_S))\n",
     "    timeout_s = max(1, timeout_s)\n",
     "tests/test_agent_sandbox.py::test_server_clamps_timeout_to_hard_cap"),

    # 🔴 这条是 2026-11-08 服务器上真实炸过的形状：容器 cap_drop=ALL 没有 CAP_FOWNER，
    #    `/work/out` chown 给 10001 之后 root 再 chmod ⇒ EPERM，每次 run_python 都失败。
    ("SB-6 先 chown 再 chmod（cap_drop 容器里 root 已非属主 ⇒ EPERM）",
     "src/octoever/agent/sandbox_server.py",
     "        os.chmod(path, mode)          # 降权后的执行体要能往 out 里写\n"
     "        _chown(path, uid)\n",
     "        _chown(path, uid)\n"
     "        os.chmod(path, mode)\n",
     "tests/test_agent_sandbox.py::test_work_subdirs_chmod_before_chown"),
]
