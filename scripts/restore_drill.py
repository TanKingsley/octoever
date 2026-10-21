#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""恢复演练（P0-3）：把最近一份备份**真恢复一次**，验完就扔 —— ⛔ 绝不碰生产。

## 为什么要有它

备份"成功"只证明**写出去**了，不证明**收得回来**。本仓在 2026-10 之前从未做过一次恢复，
而当时那条备份链路的失效形态是"退出码 0、产物只有 data/"（见 `scripts/backup.py` 的
`_db_expected`）—— 没演练过的备份只是一个假设。

演练验三件事，缺一不可：
  1. **读得开**：产物不是半个文件（gzip/tar/sqlite 完整性）；
  2. **装得进**：真导入到一个**一次性的空库**里（SQLite 用临时文件、MySQL 建临时库）；
  3. **数得出**：恢复库里的**表集合**与原库一致、行数并排打出来（差多少是信息，不是判据 ——
     备份通常是昨天的，线上还在写）。

## 三条安全边界（改这个文件前先读）

- 🔴 **永不写入生产库/生产目录**：SQLite 一律恢复到临时目录；MySQL 一律建
  `octoever_drill_*` 临时库，**开始时断言它不等于生产库名**，结束时 `DROP DATABASE`（finally）。
- 🔴 **默认拒绝执行**，必须显式 `--force`：与 `backup.py --restore` 同一条纪律。
  演练最常见的翻车方式不是脚本写错，而是有人把 `--backup-dir` 指到了生产目录又顺手改了
  一个 `dst`。
- ⛔ **不读、不打印任何凭据**：MySQL 走 `MYSQL_PWD` 环境变量（与备份一致），日志里只出现
  库名与表数。

用法：
  python scripts/restore_drill.py --force                       # 取 BACKUP_DIR 里最新一套
  python scripts/restore_drill.py --force --backup-dir /data/bk
  python scripts/restore_drill.py --force --artifact backup/meta_20261021_030000.sqlite
  python scripts/restore_drill.py --force --keep               # 保留临时库/临时目录排查用

退出码：0 = 三件事都验过；1 = 任一项不通过（报告里逐条标 ❌）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from octoever.config import settings  # noqa: E402

#: 演练库名前缀。🔴 所有临时库都必须以它开头 —— `_assert_drill_name` 靠它拦"手滑传了生产名"。
DRILL_PREFIX = "octoever_drill_"


class Report:
    """一行一条结论；❌ 只要出现一条，退出码就是 1。"""

    def __init__(self) -> None:
        self.bad = 0

    def ok(self, msg: str) -> None:
        print(f"  ✅ {msg}")

    def info(self, msg: str) -> None:
        print(f"  •  {msg}")

    def fail(self, msg: str) -> None:
        self.bad += 1
        print(f"  ❌ {msg}")


# ── 取产物 ────────────────────────────────────────────────────────

def _latest(backup_dir: Path, prefix: str) -> Path | None:
    """同前缀按文件名倒序取最新（文件名带 `%Y%m%d_%H%M%S`，字典序即时间序）。"""
    cands = sorted(p for p in backup_dir.glob(prefix + "_*")
                   if p.is_file() and not p.name.startswith(".tmp_"))
    return cands[-1] if cands else None


def _pick(backup_dir: Path, artifact: str | None) -> dict[str, Path]:
    """确定要演练的三件产物。`--artifact` 只指定一件，其余仍取最新。"""
    out: dict[str, Path] = {}
    if artifact:
        p = Path(artifact)
        if not p.is_absolute():
            p = backup_dir / p
        if not p.exists():
            raise SystemExit(f"❌ 产物不存在: {p}")
        out[p.name.split("_", 1)[0]] = p
    for label, prefixes in (("meta", ("meta",)), ("business", ("business",)),
                            ("octoever-data", ("octoever-data",))):
        if label in out:
            continue
        p = _latest(backup_dir, label)
        if p is not None:
            out[label] = p
    return out


# ── ① 读得开 ──────────────────────────────────────────────────────

def _check_tar(path: Path, rep: Report) -> None:
    """data/ 整包：能完整读出所有成员（截断的 gz 会在中途抛）。"""
    try:
        with tarfile.open(path, "r:gz") as tf:
            members = tf.getmembers()
        tops = {m.name.split("/")[0] for m in members}
        if "data" not in tops:
            rep.fail(f"{path.name}: tar 里没有 data/ 顶层目录（{sorted(tops)[:5]}）")
            return
        rep.ok(f"{path.name}: tar 可读，{len(members)} 个条目")
    except Exception as e:  # noqa: BLE001
        rep.fail(f"{path.name}: tar 读不开（{e}）")


# ── ②③ 装得进 / 数得出 —— SQLite ─────────────────────────────────

def _sqlite_stats(db: Path) -> dict[str, int]:
    """表名 → 行数。sqlite_* 是内部表，不算。"""
    out: dict[str, int] = {}
    con = sqlite3.connect(str(db))
    try:
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        for n in names:
            if n.startswith("sqlite_"):
                continue
            out[n] = con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]
    finally:
        con.close()
    return out


def _drill_sqlite(path: Path, rep: Report, keep: bool) -> None:
    """恢复到临时目录里的副本 —— 生产那个文件一个字节都不碰。"""
    tmp = Path(tempfile.mkdtemp(prefix="octoever-drill-"))
    try:
        dst = tmp / path.name
        shutil.copy2(path, dst)          # 演练对象是**产物的副本**
        con = sqlite3.connect(str(dst))
        try:
            verdict = con.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            con.close()
        if verdict != "ok":
            rep.fail(f"{path.name}: integrity_check = {verdict}")
            return
        got = _sqlite_stats(dst)
        rep.ok(f"{path.name}: 副本完整性 ok，{len(got)} 张表")
        _compare_with_source(path, got, rep)
    except Exception as e:  # noqa: BLE001
        rep.fail(f"{path.name}: 恢复失败（{e}）")
    finally:
        if keep:
            rep.info(f"临时目录保留在 {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


def _compare_with_source(artifact: Path, got: dict[str, int], rep: Report) -> None:
    """与**源库**并排：表集合不一致 = ❌（少表就是恢复不出来），行数差异只打印。

    🔴 行数**不作判据**：备份通常早于现在，线上还在写。把"昨天的数 ≠ 今天的数"当失败，
    演练就会长期红着，然后没人看它 —— 这正是本仓最忌的那种告警。
    """
    url = settings.meta_database_url if artifact.name.startswith("meta_") else settings.database_url
    if not url or make_url(url).get_backend_name() != "sqlite":
        rep.info("源库不是 SQLite（或未配置）⇒ 跳过表集合比对")
        return
    src_path = Path(make_url(url).database or "")
    if not src_path.is_absolute():
        src_path = settings.project_root / src_path
    if not src_path.exists():
        rep.info(f"源库文件不在（{src_path.name}）⇒ 跳过比对")
        return
    try:
        want = _sqlite_stats(src_path)
    except Exception as e:  # noqa: BLE001
        rep.info(f"源库读不了（{e}）⇒ 跳过比对")
        return
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing or extra:
        rep.fail(f"{artifact.name}: 表集合不一致（缺 {missing[:5]} 多 {extra[:5]}）")
    else:
        rep.ok(f"{artifact.name}: 表集合与源库一致（{len(want)} 张）")
    drift = [(t, want[t], got[t]) for t in want if t in got and want[t] != got[t]]
    if drift:
        rep.info("行数有差异（备份早于现在，正常；仅提示）：" +
                 ", ".join(f"{t} 源 {a} → 备份 {b}" for t, a, b in drift[:5]))


# ── ②③ 装得进 / 数得出 —— MySQL ──────────────────────────────────

def _assert_drill_name(name: str, prod: str) -> str:
    """🔴 临时库名绝不能等于生产库名 —— 这是"演练变事故"的唯一入口。"""
    if not name.startswith(DRILL_PREFIX):
        raise SystemExit(f"❌ 演练库名必须以 {DRILL_PREFIX} 开头（拿到的是 {name!r}）")
    if name == prod:
        raise SystemExit(f"❌ 演练库名与生产库同名（{prod!r}）—— 拒绝执行")
    return name


def _mysql_client() -> str | None:
    """导入用的 CLI。镜像装的是 mariadb-client（Debian 的 `default-mysql-client`），
    它同时提供 `mysql` 与 `mariadb` 两个名字，优先用通用名。"""
    return shutil.which("mysql") or shutil.which("mariadb")


def _drill_mysql(path: Path, rep: Report, keep: bool) -> None:
    url = settings.meta_database_url if path.name.startswith("meta_") else settings.database_url
    if not url or not str(url).strip():
        rep.info(f"{path.name}: 这一侧库没配（URL 为空）⇒ 跳过")
        return
    u = make_url(url)
    prod_db = u.database or ""
    name = _assert_drill_name(DRILL_PREFIX + datetime.now().strftime("%Y%m%d_%H%M%S_%f"),
                              prod_db)
    cli = _mysql_client()
    if cli is None:
        rep.fail(f"{path.name}: 找不到 mysql/mariadb 客户端 —— 无法导入（容器用出厂镜像，"
                 "裸机装 mysql-client）。⚠️ 这一条本身就是「备份能不能恢复」的答案："
                 "装不上客户端的部署**恢复不了**")
        return
    env = os.environ.copy()
    env["MYSQL_PWD"] = unquote(u.password or "")
    base = [cli, "--protocol=tcp", "-h", u.host or "127.0.0.1",
            "-P", str(u.port or 3306), "-u", unquote(u.username or "") or "root"]

    def run(args: list[str], **kw) -> subprocess.CompletedProcess:
        return subprocess.run(base + args, env=env, capture_output=True, text=True, **kw)

    created = False
    try:
        r = run(["-e", f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4"])
        if r.returncode != 0:
            rep.fail(f"{path.name}: 建演练库失败（{r.stderr.strip()[:200]}）")
            return
        created = True
        with path.open("rb") as fh:      # 二进制喂 stdin：SQL 里的非 UTF-8 字节别过 Python
            imp = subprocess.run(base + ["--default-character-set=utf8mb4", name],
                                 env=env, stdin=fh, capture_output=True)
        if imp.returncode != 0:
            rep.fail(f"{path.name}: 导入失败（{imp.stderr.decode('utf-8', 'replace')[:200]}）")
            return
        got = _mysql_stats(url, name)
        rep.ok(f"{path.name}: 导入演练库成功，{len(got)} 张表")
        _mysql_compare(url, prod_db, got, rep, path.name)
    except Exception as e:  # noqa: BLE001
        rep.fail(f"{path.name}: 演练异常（{e}）")
    finally:
        if created and not keep:
            run(["-e", f"DROP DATABASE IF EXISTS `{name}`"])
        elif created:
            rep.info(f"演练库保留：{name}（用完自己 DROP）")


def _mysql_stats(url: str, db: str) -> dict[str, int]:
    u = make_url(url)
    eng = create_engine(u.set(database=db), pool_pre_ping=True)
    try:
        insp = inspect(eng)
        out: dict[str, int] = {}
        with eng.connect() as con:
            for t in insp.get_table_names():
                out[t] = con.execute(text(f"SELECT COUNT(*) FROM `{t}`")).scalar() or 0
            try:      # 视图也算"恢复出来没有"的一部分
                for v in insp.get_view_names():
                    out[f"view:{v}"] = 0
            except Exception:  # noqa: BLE001, S110 —— 某些版本/权限下取不到视图，不影响主判据
                pass
        return out
    finally:
        eng.dispose()


def _mysql_compare(url: str, prod_db: str, got: dict[str, int], rep: Report, label: str) -> None:
    try:
        want = _mysql_stats(url, prod_db)
    except Exception as e:  # noqa: BLE001
        rep.info(f"生产库读不了（{e}）⇒ 跳过表集合比对")
        return
    missing = sorted(set(want) - set(got))
    if missing:
        rep.fail(f"{label}: 恢复库缺 {len(missing)} 张表（{missing[:5]}）—— 这份备份**恢复不完整**")
    else:
        rep.ok(f"{label}: 表集合与生产库一致（{len(want)} 张）")


# ── 主流程 ────────────────────────────────────────────────────────

def drill(backup_dir: Path, artifact: str | None, force: bool, keep: bool) -> int:
    if not force:
        print("❌ 恢复演练会建临时库/临时目录，必须显式 --force（与 backup.py --restore 同一条纪律）")
        return 1
    backup_dir = Path(backup_dir)
    if not backup_dir.is_absolute():
        backup_dir = settings.project_root / backup_dir
    if not backup_dir.is_dir():
        print(f"❌ 备份目录不存在: {backup_dir}")
        return 1
    picked = _pick(backup_dir, artifact)
    if not picked:
        print(f"❌ {backup_dir} 里没有任何备份产物（meta_* / business_* / octoever-data_*）")
        return 1
    print(f"🔬 恢复演练：{backup_dir}（{len(picked)} 件产物）")
    rep = Report()
    for label, path in picked.items():
        print(f"\n[{label}] {path.name}")
        if path.suffix == ".gz":
            _check_tar(path, rep)          # data/ 只验"读得开"，不往任何地方解
        elif path.suffix == ".sqlite":
            _drill_sqlite(path, rep, keep)
        elif path.suffix == ".sql":
            _drill_mysql(path, rep, keep)
        else:
            rep.info(f"跳过（不认识的产物类型 {path.suffix}）")
    print()
    if rep.bad:
        print(f"❌ 演练未通过：{rep.bad} 项")
        return 1
    # 🔴 只有**通过**才落这枚标记：超管「生产就绪度」靠它判断"最近有没有演练过"。
    # 失败也写的话，那个横幅就变成了"跑过一次脚本"的计数器，与它要回答的问题无关。
    try:
        (backup_dir / ".last_drill").write_text(datetime.now().isoformat(timespec="seconds"))
    except Exception as e:  # noqa: BLE001 —— 写不下标记不改变"演练本身通过了"
        print(f"  ⚠️  演练通过，但没能写 .last_drill（{e}）—— 就绪度会一直提示到期")
    print("✅ 演练通过：所有产物都读得开、装得进、数得出")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OctoEver 恢复演练（P0-3）")
    ap.add_argument("--backup-dir", default=None, help="备份目录（默认 BACKUP_DIR / ./backup）")
    ap.add_argument("--artifact", default=None, help="只演练指定产物（其余取最新）")
    ap.add_argument("--force", action="store_true", help="必须显式给出（会建临时库/临时目录）")
    ap.add_argument("--keep", action="store_true", help="保留临时库/临时目录供排查")
    a = ap.parse_args(argv)
    bd = a.backup_dir or settings.backup_dir or "./backup"
    return drill(Path(bd), a.artifact, a.force, a.keep)


if __name__ == "__main__":
    raise SystemExit(main())
