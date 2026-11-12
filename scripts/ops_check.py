#!/usr/bin/env python3
"""OctoEver 运维体检 —— 一条命令回答「今天的线上还活着吗」。

体检六项（每项独立判定，互不阻断）：

  1. TLS 证书剩余天数      —— 到期前 `--cert-warn-days`（默认 15）天就告警
  2. HTTPS 可达性          —— 走真证书校验访问 `https://<host>/healthz`
  3. 本机服务存活          —— `--base-url`（默认 http://127.0.0.1:8000）/healthz
  4. 磁盘余量              —— 项目根所在分区使用率
  5. 备份新鲜度            —— backup_dir 里最新一套产物距今多久
  6. `.env` 键漂移         —— `.env.example` 里有、`.env` 里没有的键

⚠️ 第 3 项探的是**存活**（`/healthz`），不是深度健康（`/api/v1/health`）：
   存活检查挂了 = 进程真的没了；深度检查含 DB / chroma 等依赖，抖动多，不适合当闹钟。

⚠️ 第 6 项**只比对键名，一个字符的值都不读**（.env 里有真实凭据）。
   「缺键」在升级时是**唯一不报错的一步**（见 docs/server-upgrade-runbook.md）。

用法（**纯标准库，不需要 venv**）：
  python3 scripts/ops_check.py                                 # 只查本机（无域名相关项）
  python3 scripts/ops_check.py --host huggingbe.cn             # 加上证书 + HTTPS 两项
  python3 scripts/ops_check.py --host huggingbe.cn --json      # 机器可读（给告警系统）
  python3 scripts/ops_check.py --backup-max-age-hours 26       # 收紧备份阈值

部署形态：
  - **宿主机（compose 部署，推荐）**：`cd /opt/octoever && python3 scripts/ops_check.py --host <域名>`。
    `.env` 键漂移、备份新鲜度、磁盘都是**宿主机视角**——那是唯一能同时看到源码、`.env` 和
    `./backup` 卷的地方。
  - **容器里**：`docker compose exec octoever python scripts/ops_check.py`。
    ⚠️ 容器内**没有 `.env` 文件**（compose 用 `env_file` 注入环境变量）⇒ 键漂移那项会 ⏭️；
    磁盘看到的是容器根文件系统而不是宿主机分区。
  - `BACKUP_DIR` 的解析顺序见 `resolve_backup_dir`：容器路径在宿主机上不存在时**自动回落**
    到 `<仓库根>/backup`（`./backup:/app/backup` 这个卷的宿主机落点）。

退出码：0 = 全绿或有告警；1 = 有 ❌（适合直接接 cron 的 `||` 或 systemd）。
cron 例（每天 8:00，只在失败时发信）：
  0 8 * * * cd /opt/octoever && .venv/bin/python scripts/ops_check.py --host huggingbe.cn >/tmp/ops_check.log 2>&1 || mail -s "OctoEver 体检失败" ops@example.com </tmp/ops_check.log
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import ssl
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

# 🔴 **只用标准库，⛔ 不 import octoever**。这条是本脚本的部署前提：
#    服务器上是 compose 部署，宿主机往往**没有 venv**；一旦依赖 `octoever.config`，
#    体检就得先进容器跑 —— 而容器里 `.env` 根本不在（compose 只把值注入环境变量），
#    键漂移这项会静默跳过。⇒ 宿主机 `python3 scripts/ops_check.py` 必须能直接跑。

OK, WARN, FAIL, SKIP = "ok", "warn", "fail", "skip"
ICON = {OK: "✅", WARN: "⚠️", FAIL: "❌", SKIP: "⏭️"}

#: 备份产物前缀 —— 与 scripts/backup.py 的 `_purge` 判定保持同一份口径。
BACKUP_PREFIXES = ("meta_", "business_", "octoever-data_")


def default_root() -> Path:
    """仓库根 = 脚本的上一级目录的上一级。宿主机与容器内两种部署都成立。"""
    return Path(__file__).resolve().parent.parent


def env_value(env_path: Path, key: str) -> str | None:
    """从 `.env` 里取**单个键的值**。只给路径类键用（BACKUP_DIR），⛔ 不打印、不外传。"""
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        if k.strip().removeprefix("export ").strip() == key:
            return v.strip().strip('"').strip("'")
    return None


def resolve_backup_dir(raw: str | None, root: Path) -> Path:
    """备份目录的解析顺序：`--backup-dir` → 环境变量 `BACKUP_DIR` → `.env` 的 `BACKUP_DIR` → `<root>/backup`。

    🔴 **只认"真的存在"的那个**：compose 把 `BACKUP_DIR` 钉成容器内路径 `/app/backup`，
    在**宿主机**上那个目录不存在 ⇒ 必须回落到 `<root>/backup`（它正是 `./backup:/app/backup`
    这个卷在宿主机的落点）。⛔ 不能拿容器路径直接判"备份目录不存在"。
    """
    if raw:
        p = Path(raw)
        return p if p.is_absolute() else root / p
    for candidate in (os.environ.get("BACKUP_DIR"), env_value(root / ".env", "BACKUP_DIR")):
        if not candidate:
            continue
        p = Path(candidate)
        if not p.is_absolute():
            p = root / p
        if p.is_dir():
            return p
    return root / "backup"


class Result:
    def __init__(self, name: str, status: str, detail: str):
        self.name, self.status, self.detail = name, status, detail

    def as_dict(self) -> dict:
        return {"check": self.name, "status": self.status, "detail": self.detail}


# 🔴🔴 **默认绕开代理**。urllib 会读 macOS 的**系统代理**（curl 不读），把
# `127.0.0.1:8000` 也送进代理 ⇒ 代理对回环地址返 **502** ⇒ 体检报「进程在但不健康」，
# 而 `curl` 同一时刻是 200。那是**体检自己造假红**，比不查更坏。
# 真在必须走代理的网络里，显式给 `--use-proxy`。
_OPENER_DIRECT = build_opener(ProxyHandler({}))


def _fetch(url: str, timeout: float, use_proxy: bool = False) -> tuple[int, str]:
    """返回 (状态码, 说明)。HTTP 状态码本身也算"服务活着"的证据。"""
    # 代理那支**每次现建**：系统代理/env 可能中途变化，导入时定死会一直用旧值。
    opener = build_opener() if use_proxy else _OPENER_DIRECT
    try:
        with opener.open(url, timeout=timeout) as resp:
            return resp.status, f"HTTP {resp.status}"
    except HTTPError as e:  # 4xx/5xx 也是"连上了"，只是服务自己说不对
        return e.code, f"HTTP {e.code}"
    except (URLError, TimeoutError, ssl.SSLError, OSError) as e:
        return 0, f"{type(e).__name__}: {e}"


# ── 1. 证书 ────────────────────────────────────────────────────────
def days_left(not_after: str, now: float | None = None) -> float:
    """证书 `notAfter` 字符串 → 剩余天数。纯函数，用例直接喂字符串。"""
    return (ssl.cert_time_to_seconds(not_after) - (time.time() if now is None else now)) / 86400


def check_cert(host: str, timeout: float, warn_days: int) -> Result:
    name = f"证书 {host}"
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=timeout) as raw, \
                ctx.wrap_socket(raw, server_hostname=host) as tls:
            cert = tls.getpeercert()
    except Exception as e:  # noqa: BLE001 —— 证书/网络任何异常都归这一项
        return Result(name, FAIL, f"取不到证书：{type(e).__name__}: {e}")

    not_after = cert.get("notAfter", "")
    try:
        days = days_left(not_after)
        expire_ts = ssl.cert_time_to_seconds(not_after)
    except ValueError:
        return Result(name, WARN, f"到期时间解析不了：{not_after!r}")

    expire_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(expire_ts))
    if days <= 0:
        return Result(name, FAIL, f"**已过期** {abs(days):.1f} 天（{expire_str}）")
    if days <= warn_days:
        return Result(name, WARN, f"只剩 {days:.1f} 天（{expire_str} 到期），该续了")
    return Result(name, OK, f"剩余 {days:.0f} 天（{expire_str} 到期）")


# ── 2. HTTPS 可达性 ────────────────────────────────────────────────
def check_https(host: str, timeout: float, use_proxy: bool = False) -> Result:
    name = f"HTTPS {host}"
    code, detail = _fetch(f"https://{host}/healthz", timeout, use_proxy)
    if code == 0:
        return Result(name, FAIL, detail)
    if 200 <= code < 400:
        return Result(name, OK, detail)
    return Result(name, WARN, f"{detail}（连得上但服务自报异常）")


# ── 3. 本机存活 ────────────────────────────────────────────────────
def check_local(base_url: str, timeout: float, use_proxy: bool = False) -> Result:
    name = f"本机 {base_url}"
    code, detail = _fetch(base_url.rstrip("/") + "/healthz", timeout, use_proxy)
    if code == 0:
        return Result(name, FAIL, f"连不上：{detail}")
    if 200 <= code < 400:
        return Result(name, OK, detail)
    return Result(name, WARN, f"{detail}（进程在，但 /healthz 不健康）")


# ── 4. 磁盘 ────────────────────────────────────────────────────────
def check_disk(path: Path, max_pct: int) -> Result:
    name = f"磁盘 {path}"
    try:
        usage = shutil.disk_usage(str(path))
    except OSError as e:
        return Result(name, WARN, f"读不到用量：{e}")
    pct = usage.used / usage.total * 100 if usage.total else 0.0
    free_gb = usage.free / 1024**3
    detail = f"已用 {pct:.0f}%（剩 {free_gb:.1f} GB）"
    if pct >= max_pct:
        return Result(name, FAIL, detail + f" ≥ 阈值 {max_pct}%")
    if pct >= max_pct - 10:
        return Result(name, WARN, detail + f"（阈值 {max_pct}%）")
    return Result(name, OK, detail)


# ── 5. 备份新鲜度 ──────────────────────────────────────────────────
def check_backup(backup_dir: Path, max_age_hours: float) -> Result:
    name = f"备份 {backup_dir}"
    if not backup_dir.is_dir():
        return Result(name, FAIL, "备份目录不存在（从没备份过？）")
    newest = None
    for p in backup_dir.iterdir():
        if not p.is_file() or not p.name.startswith(BACKUP_PREFIXES):
            continue
        if p.name.startswith("."):
            continue
        if newest is None or p.stat().st_mtime > newest.stat().st_mtime:
            newest = p
    if newest is None:
        return Result(name, FAIL, "目录里没有任何备份产物")
    age_h = (time.time() - newest.stat().st_mtime) / 3600
    detail = f"最新 {newest.name}（{age_h:.1f} 小时前）"
    if age_h > max_age_hours:
        return Result(name, FAIL, detail + f" > 阈值 {max_age_hours:g}h")
    return Result(name, OK, detail)


# ── 6. .env 键漂移 ─────────────────────────────────────────────────
def _env_keys(path: Path) -> set[str]:
    """只看键名。值一个字符都不读、不缓存、不打印。"""
    keys: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key = s.split("=", 1)[0].strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        if key:
            keys.add(key)
    return keys


def check_env_drift(root: Path) -> Result:
    name = ".env 键漂移"
    example, actual = root / ".env.example", root / ".env"
    if not actual.is_file():
        return Result(name, SKIP, "没有 .env（可能是纯 compose 部署，跳过）")
    if not example.is_file():
        return Result(name, SKIP, "没有 .env.example，无从比对")
    want, have = _env_keys(example), _env_keys(actual)
    missing = sorted(want - have)
    extra = sorted(have - want)

    def names(keys: list[str], limit: int) -> str:
        return "、".join(keys[:limit]) + ("…" if len(keys) > limit else "")

    tail = f"；另有 {len(extra)} 个示例里已不再提供：{names(extra, 8)}" if extra else ""
    if missing:
        return Result(name, WARN, f"缺 {len(missing)} 个键：{names(missing, 12)}{tail}")
    if extra:
        return Result(name, OK, f"无缺失（{len(extra)} 个示例里已不再提供：{names(extra, 8)}）")
    return Result(name, OK, "与 .env.example 一致")


# ── 汇总 ──────────────────────────────────────────────────────────
def run(args: argparse.Namespace) -> int:
    root = Path(args.project_root).resolve() if args.project_root else default_root()
    backup_dir = resolve_backup_dir(args.backup_dir, root)

    results: list[Result] = []
    if args.host:
        results.append(check_cert(args.host, args.timeout, args.cert_warn_days))
        results.append(check_https(args.host, args.timeout, args.use_proxy))
    else:
        results.append(Result("证书", SKIP, "未指定 --host，跳过"))
        results.append(Result("HTTPS", SKIP, "未指定 --host，跳过"))
    results.append(check_local(args.base_url, args.timeout, args.use_proxy))
    results.append(check_disk(root, args.disk_max_pct))
    results.append(check_backup(backup_dir, args.backup_max_age_hours))
    results.append(check_env_drift(root))

    counts = {s: sum(1 for r in results if r.status == s) for s in (OK, WARN, FAIL, SKIP)}

    if args.json:
        print(json.dumps(
            {"checked_at": datetime.now().isoformat(timespec="seconds"),  # noqa: DTZ005
             "counts": counts,
             "results": [r.as_dict() for r in results]},
            ensure_ascii=False, indent=2))
    else:
        print(f"🔍 OctoEver 运维体检 · {time.strftime('%Y-%m-%d %H:%M:%S')}")
        for r in results:
            print(f"  {ICON[r.status]} {r.name} · {r.detail}")
        tail = " · ".join(f"{counts[s]} {ICON[s]}" for s in (OK, WARN, FAIL, SKIP) if counts[s])
        print(f"\n汇总：{tail}")

    return 1 if counts[FAIL] else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OctoEver 运维体检（证书/可达/磁盘/备份/.env）")
    ap.add_argument("--host", default="", help="对外的域名，给了才查证书与 HTTPS（例：huggingbe.cn）")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000", help="本机服务地址")
    ap.add_argument("--project-root", default=None,
                    help="仓库根（默认脚本所在仓库；决定磁盘、.env、备份目录的基准）")
    ap.add_argument("--backup-dir", default=None,
                    help="备份目录（默认 BACKUP_DIR / .env 的 BACKUP_DIR / <root>/backup）")
    ap.add_argument("--cert-warn-days", type=int, default=15, help="证书剩余天数低于它告警（默认 15）")
    ap.add_argument("--disk-max-pct", type=int, default=85, help="磁盘使用率阈值（默认 85）")
    ap.add_argument("--backup-max-age-hours", type=float, default=36.0, help="备份最旧可接受小时数（默认 36）")
    ap.add_argument("--timeout", type=float, default=8.0, help="单项网络超时秒数（默认 8）")
    ap.add_argument("--use-proxy", action="store_true",
                    help="走系统/env 代理（默认直连；macOS 系统代理会把回环地址也代理掉、返 502）")
    ap.add_argument("--json", action="store_true", help="输出 JSON（给告警系统用）")
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
