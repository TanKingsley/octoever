#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OctoEver 全量备份 / 恢复（P0 生产加固）—— 跨部署（compose / 裸机 / dev 均可用）。

备份内容（三件产物 + 原子落盘 + 保留期清理）：
  1. 元数据库（META_DATABASE_URL）—— MySQL 用 mysqldump / SQLite 用 sqlite3 .backup API；
  2. 业务库（DATABASE_URL，含租户库默认）—— 同上；
  3. data/ 目录全量打包，排除可再生成目录（models/chroma*/logs/mysql/hugging*）。

安全：
  - 凭据走 MYSQL_PWD 环境变量（绝不进 argv，防 ps 泄露）；SQLite 凭据本就在文件路径；
  - 每个产物先写 *.tmp 再 os.replace 原子改名（半途崩溃不留半个备份文件）；
  - backup_dir/.backup.lock 持锁防并发备份；--restore 拒绝在锁存在时执行（防恢复撞上备份）；
  - --restore 必须显式 --force（文档写死「先停服务」，在线恢复拒绝）。

用法：
  python scripts/backup.py                          # 全量备份到 ./backup（或 BACKUP_DIR / --backup-dir）
  python scripts/backup.py --no-data                # 只备份 DB，不打包 data/
  python scripts/backup.py --backup-dir /p/bk       # 指定备份目录
  python scripts/backup.py --restore FILE --force   # 恢复（详见 docs/backup-recovery.md，先停服务）

环境变量：BACKUP_DIR / BACKUP_KEEP_DAYS 可覆盖默认（同 config 的 BACKUP_* 键）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

# ── 让脚本独立于 PYTHONPATH 运行（与 scripts/ 下其它脚本同模式） ──
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sqlalchemy.engine import make_url  # noqa: E402

from octoever.config import settings  # noqa: E402

# 可再生成目录：备份时排除（模型权重/向量库/日志/MySQL 数据文件/HF 缓存均可重建）
REGENERABLE = ("models", "chroma", "chroma_flat", "logs", "mysql", "huggingface",
               "huggingface-hub", "huggingface_cache")


def _unquote(v: str | None) -> str:
    return unquote(v) if v else ""


def _resolve_db_path(db: str, project_root: Path) -> Path:
    """sqlite URL 的 database 段 → 绝对路径（相对路径以项目根为基准）。"""
    p = Path(db)
    return p if p.is_absolute() else project_root / p


def _mysqldump(url, tmp_path: Path) -> bool:
    """mysqldump 导出单库到 tmp 文件。凭据走 MYSQL_PWD。返回是否成功。"""
    exe = shutil.which("mysqldump")
    if not exe:
        print("  ⚠️  未找到 mysqldump，跳过 MySQL 库导出")
        return False
    u = make_url(url)
    env = os.environ.copy()
    env["MYSQL_PWD"] = _unquote(u.password)
    cmd = [
        exe,
        "--single-transaction", "--quick", "--routines", "--triggers",
        "--default-character-set=utf8mb4", "--protocol=tcp",
        "-h", u.host or "127.0.0.1",
        "-P", str(u.port or 3306),
        "-u", _unquote(u.username) or "root",
        u.database or "",
    ]
    with tmp_path.open("wb") as fh:
        proc = subprocess.run(cmd, env=env, stdout=fh, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()[:400]
        print(f"  ❌ mysqldump 失败: {err}")
        tmp_path.unlink(missing_ok=True)
        return False
    return True


def _sqlite_backup(src_path: Path, tmp_path: Path) -> bool:
    """sqlite3 .backup API 在线备份（WAL 安全）。"""
    import sqlite3
    try:
        dst = sqlite3.connect(str(tmp_path))
        try:
            src = sqlite3.connect(str(src_path))
            try:
                src.backup(dst)
            finally:
                src.close()
        finally:
            dst.close()
        return True
    except Exception as e:
        print(f"  ❌ sqlite 备份失败: {e}")
        tmp_path.unlink(missing_ok=True)
        return False


def _db_expected(url: str) -> bool:
    """这个库**应该**产出 dump 吗（空 URL / 不认识的方言 = 不算）。

    🔴 它是"跳过"与"失败"的分界线（P0-2）。改之前 `_dump_db` 一律返回 `None`，
    调用点于是把「没配这个库」与「`mysqldump` 不在，导出不了」当成同一件事
    ⇒ 容器里每天那份备份**只有 data/ tar**，`backup()` 仍返回 0，`background.run_backup`
    照常写 `data/.last_backup`、照常打"每日备份完成"。恢复那天才发现两个库都不在里面。
    """
    if not url or not str(url).strip():
        return False
    try:
        return make_url(url).get_backend_name() in ("mysql", "sqlite")
    except Exception:  # noqa: BLE001 —— 解析不了就得当"期望产出"：失败要报出来
        return True


def _dump_db(url: str, label: str, backup_dir: Path, ts: str) -> Path | None:
    """导出单个 DB → 原子落盘 {label}_{ts}.sql / .sqlite。返回产物路径（失败 None）。"""
    if not url or not str(url).strip():
        return None
    u = make_url(url)
    backend = u.get_backend_name()
    ext = ".sql" if backend == "mysql" else ".sqlite"
    final = backup_dir / f"{label}_{ts}{ext}"
    tmp_path = backup_dir / f".tmp_{label}_{ts}{ext}"
    ok = False
    if backend == "mysql":
        ok = _mysqldump(url, tmp_path)
    elif backend == "sqlite":
        src = _resolve_db_path(u.database or "", settings.project_root)
        if not src.exists():
            print(f"  ⚠️  sqlite 库不存在，跳过: {src}")
            return None
        ok = _sqlite_backup(src, tmp_path)
    else:
        print(f"  ⚠️  不支持的数据库方言（{backend}），跳过 {label} 导出")
        return None
    if not ok:
        return None
    os.replace(tmp_path, final)  # 原子改名：只有完整产物才会出现在备份目录
    print(f"  ✅ {label} 已导出 → {final.name}")
    return final


def _tar_data(backup_dir: Path, ts: str) -> Path | None:
    """打包 data/，排除可再生成目录。返回产物路径（无 data/ 时 None）。"""
    data_dir = settings.project_root / "data"
    if not data_dir.is_dir():
        print("  ⚠️  未找到 data/ 目录，跳过数据目录打包")
        return None
    final = backup_dir / f"octoever-data_{ts}.tar.gz"
    tmp_path = backup_dir / f".tmp_octoever-data_{ts}.tar.gz"

    def _filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
        name = ti.name.split("/", 2)
        top = name[1] if len(name) > 1 else ""  # 形如 data/xxx
        if top and top.rstrip("/") in REGENERABLE:
            return None
        return ti

    with tarfile.open(tmp_path, "w:gz", format=tarfile.PAX_FORMAT) as tf:
        tf.add(data_dir, arcname="data", filter=_filter)
    os.replace(tmp_path, final)
    print(f"  ✅ data/ 已打包 → {final.name}")
    return final


def _cleanup(backup_dir: Path, keep_days: int) -> None:
    """删除 backup_dir 下超过保留期的备份产物（meta_*/business_*/octoever-data_*）。"""
    cutoff = datetime.now().timestamp() - keep_days * 86400
    removed = 0
    for fp in backup_dir.iterdir():
        if not fp.is_file():
            continue
        name = fp.name
        if not (name.startswith("meta_") or name.startswith("business_")
                or name.startswith("octoever-data_")):
            continue
        if fp.stat().st_mtime < cutoff:
            fp.unlink(missing_ok=True)
            removed += 1
    if removed:
        print(f"  🧹 清理 {removed} 个过期备份（> {keep_days} 天）")


def backup(backup_dir: Path, no_data: bool = False, keep_days: int | None = None) -> int:
    """执行全量备份。返回 0=成功 / 1=部分失败（产物不完整）。"""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    keep_days = int(keep_days if keep_days is not None else (settings.backup_keep_days or 14))

    lock = backup_dir / ".backup.lock"
    if lock.exists():
        print(f"❌ 已有备份在运行（{lock} 存在），本次跳过（防并发备份）")
        return 1
    lock.write_text(f"pid={os.getpid()} started={datetime.now().isoformat()}\n")
    print(f"🔄 备份开始: {ts} → {backup_dir}")
    try:
        artifacts: list[Path] = []
        #: 期望产出却没产出的东西。非空 ⇒ 退出码 1（"部分失败"），⛔ 不能算成功：
        #: 上层拿 0 就去写 `data/.last_backup`，那一天不会再重试，缺口一路留到恢复时。
        failed: list[str] = []
        for label, url in (("meta", settings.meta_database_url),
                           ("business", settings.database_url)):
            art = _dump_db(url, label, backup_dir, ts)
            if art:
                artifacts.append(art)
            elif _db_expected(url):
                failed.append(label)
        if not no_data:
            data = _tar_data(backup_dir, ts)
            if data:
                artifacts.append(data)
            elif (settings.project_root / "data").is_dir():  # 目录在、却打不出包 ⇒ 失败
                failed.append("data")
        _cleanup(backup_dir, keep_days)
        if failed:
            print(f"❌ 备份不完整: {ts}（缺 {'/'.join(failed)}；已产出 {len(artifacts)} 个）"
                  " —— 恢复时会缺这一块，按失败处理")
            return 1
        print(f"✅ 备份完成: {ts}（产物 {len(artifacts)} 个）")
        return 0
    except Exception as e:
        print(f"❌ 备份异常: {e}")
        return 1
    finally:
        lock.unlink(missing_ok=True)


# ── 恢复 ─────────────────────────────────────────────────────────────

def _restore_sqlite(artifact: Path, db_path: Path) -> bool:
    import sqlite3
    try:
        dst = sqlite3.connect(str(db_path))
        try:
            src = sqlite3.connect(str(artifact))
            try:
                src.backup(dst)  # 反方向备份：文件 → 目标库
            finally:
                src.close()
        finally:
            dst.close()
        print(f"  ✅ sqlite 已恢复 → {db_path}")
        return True
    except Exception as e:
        print(f"  ❌ sqlite 恢复失败: {e}")
        return False


def _restore(artifact: Path, backup_dir: Path, db: str | None, force: bool) -> int:
    artifact = Path(artifact)
    if not artifact.exists():
        print(f"❌ 备份产物不存在: {artifact}")
        return 1
    lock = backup_dir / ".backup.lock"
    if lock.exists():
        print("❌ 备份目录存在 .backup.lock（有备份正在运行），拒绝恢复")
        return 1
    if not force:
        print("❌ 恢复是危险操作：请先停止 OctoEver 服务（docs/backup-recovery.md），"
              "并用 --force 确认")
        return 1

    name = artifact.name
    if name.startswith("octoever-data_"):
        data_dir = settings.project_root / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        with tarfile.open(artifact, "r:gz") as tf:
            tf.extractall(settings.project_root, filter="data")
        print(f"  ✅ data/ 已恢复 → {data_dir}")
        return 0

    # DB 恢复：把备份文件拷回目标库文件路径（SQLite），或打印 MySQL 手工命令
    if name.startswith("meta_") or name.startswith("business_"):
        if artifact.name.endswith(".sqlite"):
            db_path = _resolve_db_path(make_url(settings.meta_database_url).database if name.startswith("meta_")
                                       else make_url(settings.database_url).database, settings.project_root)
            return 0 if _restore_sqlite(artifact, db_path) else 1
        # MySQL：拒绝自动化（库连接/建库前提太多），给出手工命令指引
        print("""
  MySQL 备份恢复：请按 docs/backup-recovery.md 手工执行：
    export MYSQL_PWD='<密码>'
    mysql -h <host> -P <port> -u <user> <database> < {artifact}
""".format(artifact=artifact))
        return 0
    print(f"❌ 无法识别的备份产物: {name}")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OctoEver 全量备份 / 恢复")
    parser.add_argument("--backup-dir", default=os.environ.get("BACKUP_DIR") or settings.backup_dir,
                        help="备份目录（默认 ./backup，相对项目根）")
    parser.add_argument("--no-data", action="store_true", help="只备份数据库，不打包 data/")
    parser.add_argument("--keep-days", type=int, default=None, help="保留天数（默认 BACKUP_KEEP_DAYS）")
    parser.add_argument("--restore", metavar="FILE", help="从备份产物恢复（危险，需 --force）")
    parser.add_argument("--db", default=None, help="恢复目标库名（MySQL 用）")
    parser.add_argument("--force", action="store_true", help="确认执行危险恢复操作")
    args = parser.parse_args(argv)

    backup_dir = Path(args.backup_dir)
    if not backup_dir.is_absolute():
        backup_dir = settings.project_root / backup_dir

    if args.restore:
        return _restore(Path(args.restore), backup_dir, args.db, args.force)
    return backup(backup_dir, no_data=args.no_data, keep_days=args.keep_days)


if __name__ == "__main__":
    raise SystemExit(main())
