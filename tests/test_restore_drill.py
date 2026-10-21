"""`scripts/restore_drill.py` 的判据（P0-3，2026-10-21）。

钉三件事：
  ① 没有 `--force` 一律拒绝（与 `backup.py --restore` 同一条纪律）；
  ② 演练**真的**验出了东西 —— 表集合缺一张就红（不是"能打开就算过"）；
  ③ 临时库名护栏：演练库名等于生产库名时必须拒绝执行（那是唯一能把演练变成事故的入口）。
"""

from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="module")
def rd():
    path = Path(__file__).resolve().parent.parent / "scripts" / "restore_drill.py"
    spec = importlib.util.spec_from_file_location("_octoever_restore_drill", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _mk_sqlite(path: Path, tables=("users", "tasks")) -> None:
    con = sqlite3.connect(str(path))
    try:
        for t in tables:
            con.execute(f'CREATE TABLE "{t}" (id INTEGER PRIMARY KEY, v TEXT)')
            con.execute(f'INSERT INTO "{t}" (v) VALUES (?)', ("x",))
        con.commit()
    finally:
        con.close()


@pytest.fixture()
def env(rd, tmp_path, monkeypatch):
    """假 settings + 一个只放了 meta 产物的备份目录。"""
    fake = SimpleNamespace(project_root=tmp_path, meta_database_url="", database_url="")
    monkeypatch.setattr(rd, "settings", fake)
    bk = tmp_path / "bk"
    bk.mkdir()
    return fake, bk


def test_refuses_without_force(rd, env):
    """不给 --force ⇒ 退出码 1，且一个文件都不该被动过。"""
    fake, bk = env
    assert rd.drill(bk, None, False, False) == 1
    assert list(bk.iterdir()) == []


def test_sqlite_drill_passes_and_compares(rd, env):
    """源库与产物表集合一致 ⇒ 通过（这条同时证明"恢复"真的发生了）。"""
    fake, bk = env
    src = fake.project_root / "meta.db"
    _mk_sqlite(src)
    fake.meta_database_url = f"sqlite:///{src}"
    _mk_sqlite(bk / "meta_20260101_000000.sqlite")
    assert rd.drill(bk, None, True, False) == 0


def test_sqlite_drill_flags_missing_table(rd, env):
    """产物少一张源库有的表 ⇒ 必须红（"能打开"不等于"恢复得全"）。"""
    fake, bk = env
    src = fake.project_root / "meta.db"
    _mk_sqlite(src)
    fake.meta_database_url = f"sqlite:///{src}"
    _mk_sqlite(bk / "meta_20260101_000000.sqlite", tables=("users",))  # 少 tasks
    assert rd.drill(bk, None, True, False) == 1


def test_corrupt_tar_is_red(rd, env):
    """截断/非 gzip 的 data 产物 ⇒ 红（这是"备份是个半个文件"唯一能被发现的地方）。"""
    fake, bk = env
    (bk / "octoever-data_20260101_000000.tar.gz").write_bytes(b"not a gzip")
    assert rd.drill(bk, None, True, False) == 1


def test_drill_db_name_guard(rd):
    """🔴 演练库名等于生产库名 ⇒ 拒绝执行（不允许"删了生产库再演练"这种事故）。"""
    with pytest.raises(SystemExit):
        rd._assert_drill_name("octoever", "octoever")
    with pytest.raises(SystemExit):
        rd._assert_drill_name("some_other_name", "some_other_name")
    assert rd._assert_drill_name("octoever_drill_20260101", "octoever") == "octoever_drill_20260101"


def test_mysql_without_client_is_red(rd, env, monkeypatch):
    """MySQL 产物 + 本机没有 mysql 客户端 ⇒ 红（装不上客户端的部署就是恢复不了）。"""
    fake, bk = env
    fake.meta_database_url = "mysql+pymysql://u:p@127.0.0.1:3306/meta"
    (bk / "meta_20260101_000000.sql").write_text("-- dump\n")
    monkeypatch.setattr(rd.shutil, "which", lambda name: None)
    assert rd.drill(bk, None, True, False) == 1
