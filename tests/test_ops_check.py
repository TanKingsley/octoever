"""`scripts/ops_check.py` 的判据（运维体检）。

钉四件事：
  ① 证书剩余天数按**到期时间**算，不是按"能握手"算 —— 昨天的事故就是握得上但已过期；
  ② 备份新鲜度看的是**最新产物的 mtime**，空目录 / 目录不存在都必须判 ❌，⛔ 不是 ✅；
  ③ `.env` 键漂移**只吐键名** —— 值一个字符都不能进输出（.env 里有真实凭据）；
  ④ 退出码：有 ❌ 才 1，只有 ⚠️ / ⏭️ 一律 0（否则 cron 每天报警）。
"""

from __future__ import annotations

import importlib.util
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="module")
def ops():
    path = Path(__file__).resolve().parent.parent / "scripts" / "ops_check.py"
    spec = importlib.util.spec_from_file_location("_octoever_ops_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── ① 证书 ─────────────────────────────────────────────────────────
def test_days_left_is_computed_from_not_after(ops):
    """`Jan  1 00:00:00 2027 GMT` 距今多少天，由 now 决定 —— 与 TLS 握手无关。"""
    not_after = "Jan  1 00:00:00 2027 GMT"
    now = 1798761600 - 86400  # 2026-12-31 00:00:00 UTC ⇒ 正好 1 天
    assert ops.days_left(not_after, now) == pytest.approx(1.0, abs=1e-6)
    assert ops.days_left(not_after, now + 86400 * 2) < 0


def test_cert_handshake_failure_is_red_not_green(ops, monkeypatch):
    """连不上/证书拿不到 ⇒ ❌。⛔ 不能因为"没有证据"就放过 —— 那正是昨天那次事故的形状。"""

    def boom(*a, **kw):
        raise OSError("connection refused")

    monkeypatch.setattr(ops.socket, "create_connection", boom)
    r = ops.check_cert("example.com", 1.0, 15)
    assert r.status == ops.FAIL
    assert "connection refused" in r.detail


# ── ② 备份新鲜度 ───────────────────────────────────────────────────
def test_backup_missing_dir_is_red(ops, tmp_path):
    r = ops.check_backup(tmp_path / "nope", 36)
    assert r.status == ops.FAIL


def test_backup_empty_dir_is_red(ops, tmp_path):
    """目录在、但里面一件产物都没有 —— 这**不是**"新鲜"。"""
    (tmp_path / "platform-secrets.json").write_text("{}")
    r = ops.check_backup(tmp_path, 36)
    assert r.status == ops.FAIL
    assert "没有任何备份产物" in r.detail


def test_backup_fresh_and_stale(ops, tmp_path):
    art = tmp_path / "octoever-data_20261112_030000.tar.gz"
    art.write_bytes(b"x")
    assert ops.check_backup(tmp_path, 36).status == ops.OK

    old = time.time() - 3600 * 48
    os.utime(art, (old, old))
    r = ops.check_backup(tmp_path, 36)
    assert r.status == ops.FAIL
    assert "48.0 小时前" in r.detail


def test_backup_picks_the_newest_of_the_three_prefixes(ops, tmp_path):
    """`meta_` / `business_` / `octoever-data_` 三个前缀都算数（与 backup.py 的清理口径同一份）。"""
    old = tmp_path / "meta_20261110_030000.sql"
    old.write_bytes(b"x")
    os.utime(old, (time.time() - 3600 * 72,) * 2)
    new = tmp_path / "business_20261112_030000.sqlite"
    new.write_bytes(b"x")
    r = ops.check_backup(tmp_path, 36)
    assert r.status == ops.OK
    assert "business_" in r.detail


# ── ③ .env 键漂移 ─────────────────────────────────────────────────
def test_env_keys_ignores_comments_and_export(ops, tmp_path):
    p = tmp_path / ".env"
    p.write_text("# SECRET_OLD=1\n\nA=1\nexport B=2\n  # C=3\nD\n")
    assert ops._env_keys(p) == {"A", "B"}


def test_env_drift_reports_missing_keys(ops, tmp_path):
    (tmp_path / ".env.example").write_text("A=1\nB=2\nC=3\n")
    (tmp_path / ".env").write_text("A=1\n")
    r = ops.check_env_drift(tmp_path)
    assert r.status == ops.WARN
    assert "B" in r.detail and "C" in r.detail


def test_env_drift_never_leaks_values(ops, tmp_path):
    """`.env` 里的值是真实凭据 —— 输出里只能有键名。"""
    (tmp_path / ".env.example").write_text("OLD=1\n")
    (tmp_path / ".env").write_text("ENC_KEY=hunter2-super-secret\n")
    r = ops.check_env_drift(tmp_path)
    assert "hunter2" not in r.detail
    assert "ENC_KEY" in r.detail  # 多出来的键是「示例已不再提供」，名字可以报


def test_env_drift_skips_when_no_env_file(ops, tmp_path):
    (tmp_path / ".env.example").write_text("A=1\n")
    r = ops.check_env_drift(tmp_path)
    assert r.status == ops.SKIP


# ── 部署形态：宿主机裸 python3 / compose 两者都要能跑 ────────────────
def test_script_only_uses_the_standard_library(ops):
    """🔴 宿主机（compose 部署）往往没有 venv。一旦 import 本仓包，体检就只能在容器里跑 ——
    而容器里没有 `.env` 文件（compose 只把值注入环境变量）⇒ 键漂移那项静默跳过。"""
    src = Path(ops.__file__).read_text(encoding="utf-8")
    banned = [ln for ln in src.splitlines()
              if ln.startswith(("import octoever", "from octoever"))]
    assert not banned, f"脚本不能依赖本仓包：{banned}"


def test_backup_dir_falls_back_when_the_container_path_does_not_exist(ops, tmp_path, monkeypatch):
    """compose 把 `BACKUP_DIR` 钉成 `/app/backup`；在宿主机上它不存在 ⇒
    必须回落到 `<root>/backup`（那正是 `./backup:/app/backup` 卷的宿主机落点），
    ⛔ 不能直接判「备份目录不存在」。"""
    monkeypatch.setenv("BACKUP_DIR", "/app/backup")
    assert ops.resolve_backup_dir(None, tmp_path) == tmp_path / "backup"


def test_backup_dir_can_come_from_the_env_file(ops, tmp_path, monkeypatch):
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    (tmp_path / ".env").write_text('BACKUP_DIR="./bk"\n')
    (tmp_path / "bk").mkdir()
    assert ops.resolve_backup_dir(None, tmp_path) == tmp_path / "bk"


def test_explicit_backup_dir_wins_over_everything(ops, tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "bk"))
    (tmp_path / "bk").mkdir()
    assert ops.resolve_backup_dir(str(tmp_path / "x"), tmp_path) == tmp_path / "x"


def test_env_value_reads_export_and_quotes(ops, tmp_path):
    p = tmp_path / ".env"
    p.write_text("#OLD=1\nexport BACKUP_DIR='/app/backup'\n")
    assert ops.env_value(p, "BACKUP_DIR") == "/app/backup"
    assert ops.env_value(p, "MISSING") is None


# ── ④ 可达性 / 磁盘 / 退出码 ───────────────────────────────────────
def test_fetch_ignores_the_proxy_by_default(ops, monkeypatch):
    """🔴 macOS 系统代理会把 `127.0.0.1` 也代理出去并返 502 ⇒ 体检自己造假红。
    默认必须直连（`--use-proxy` 才走代理）。"""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/healthz"
    try:
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")  # 9 号端口没人听
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
        assert ops._fetch(url, 5)[0] == 200
        assert ops._fetch(url, 5, use_proxy=True)[0] == 0, "给了 --use-proxy 就该真走代理"
    finally:
        srv.shutdown()
        srv.server_close()


def test_https_unreachable_is_red(ops, monkeypatch):
    monkeypatch.setattr(ops, "_fetch", lambda url, t, *a: (0, "SSLError: bad"))
    r = ops.check_https("example.com", 1.0)
    assert r.status == ops.FAIL


def test_local_500_is_warn_not_green(ops, monkeypatch):
    """进程在但自报不健康 ⇒ ⚠️。⛔ 不能算 ✅（昨天那种"白屏但进程活着"就是这个形状）。"""
    monkeypatch.setattr(ops, "_fetch", lambda url, t, *a: (502, "HTTP 502"))
    assert ops.check_local("http://127.0.0.1:8000", 1.0).status == ops.WARN


def test_disk_threshold_has_a_warn_band(ops, monkeypatch):
    monkeypatch.setattr(ops.shutil, "disk_usage",
                        lambda p: SimpleNamespace(total=100, used=90, free=10))
    assert ops.check_disk(Path("/"), 85).status == ops.FAIL
    monkeypatch.setattr(ops.shutil, "disk_usage",
                        lambda p: SimpleNamespace(total=100, used=80, free=20))
    assert ops.check_disk(Path("/"), 85).status == ops.WARN
    monkeypatch.setattr(ops.shutil, "disk_usage",
                        lambda p: SimpleNamespace(total=100, used=10, free=90))
    assert ops.check_disk(Path("/"), 85).status == ops.OK


def _stub_checks(ops, monkeypatch, statuses: dict[str, str]) -> None:
    """把六项体检全部换成固定结果，专测汇总与退出码。"""
    monkeypatch.setattr(ops, "check_cert", lambda *a: ops.Result("证书", statuses["cert"], ""))
    monkeypatch.setattr(ops, "check_https", lambda *a: ops.Result("HTTPS", statuses["https"], ""))
    monkeypatch.setattr(ops, "check_local", lambda *a: ops.Result("本机", statuses["local"], ""))
    monkeypatch.setattr(ops, "check_disk", lambda *a: ops.Result("磁盘", statuses["disk"], ""))
    monkeypatch.setattr(ops, "check_backup", lambda *a: ops.Result("备份", statuses["backup"], ""))
    monkeypatch.setattr(ops, "check_env_drift", lambda *a: ops.Result(".env", statuses["env"], ""))


def _args(**kw):
    base = {"host": "h.example", "base_url": "http://127.0.0.1:8000", "backup_dir": None,
            "project_root": None, "cert_warn_days": 15, "disk_max_pct": 85,
            "backup_max_age_hours": 36, "timeout": 1.0, "json": True, "use_proxy": False}
    base.update(kw)
    return SimpleNamespace(**base)


def test_exit_code_is_one_only_when_something_is_red(ops, monkeypatch, tmp_path, capsys):
    _stub_checks(ops, monkeypatch, {
        "cert": ops.FAIL, "https": ops.OK, "local": ops.OK,
        "disk": ops.OK, "backup": ops.OK, "env": ops.OK})
    assert ops.run(_args()) == 1

    _stub_checks(ops, monkeypatch, {
        "cert": ops.WARN, "https": ops.OK, "local": ops.WARN,
        "disk": ops.WARN, "backup": ops.OK, "env": ops.SKIP})
    assert ops.run(_args()) == 0, "只有告警时退出码必须是 0，否则 cron 天天报警"


def test_without_host_the_cert_checks_are_skipped_not_passed(ops, monkeypatch, tmp_path, capsys):
    """不给 --host ⇒ ⏭️。⛔ 不能悄悄当成 ✅（那会让"没查"看起来像"查过了"）。"""
    _stub_checks(ops, monkeypatch, {
        "cert": ops.OK, "https": ops.OK, "local": ops.OK,
        "disk": ops.OK, "backup": ops.OK, "env": ops.OK})
    assert ops.run(_args(host="", json=False)) == 0
    out = capsys.readouterr().out
    assert "未指定 --host" in out
