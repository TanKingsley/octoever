"""`scripts/backup.py` 的**产出完整性**判据（P0-2，2026-10-21）。

为什么需要这份文件：备份链路的失效形态是「全线绿着」——
`background.run_backup` 只看子进程退出码，0 就去写 `data/.last_backup`，那一天不会再重试。
修复前 `_dump_db` 对「没配这个库」与「`mysqldump` 不在，导不出来」都返回 `None`，
`backup()` 于是**永远**返回 0 ⇒ 容器里（镜像没装 mysql-client）每天一份"成功"的备份，
里面只有 data/ tar、两个库一个字节都没有。恢复那天才发现。

⚠️ 这里钉的是**退出码**，不是文案：上层唯一读的就是它。
⚠️ `settings` 整份换成 `SimpleNamespace`：`project_root` 是 pydantic 的 **property**
（无 setter），逐键 `monkeypatch.setattr` 打不进去；整份换还顺带保证不会去打包**本仓**
真实的 data/。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="module")
def bk():
    """按文件路径加载脚本（它在 `scripts/` 下，不是包成员）。"""
    path = Path(__file__).resolve().parent.parent / "scripts" / "backup.py"
    spec = importlib.util.spec_from_file_location("_octoever_backup_script", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def iso(bk, tmp_path, monkeypatch):
    """把 settings 换成临时目录里的假对象（两个库 URL 见各用例）。"""
    fake = SimpleNamespace(project_root=tmp_path, backup_keep_days=14,
                           meta_database_url="", database_url="")
    monkeypatch.setattr(bk, "settings", fake)
    return fake


def test_mysql_without_mysqldump_exits_nonzero(bk, iso, monkeypatch):
    """MySQL 库 + 本机没有 mysqldump ⇒ **必须非 0**（修复前是 0，且日志里一行 ✅）。"""
    iso.meta_database_url = "mysql+pymysql://u:p@127.0.0.1:3306/meta"
    iso.database_url = "mysql+pymysql://u:p@127.0.0.1:3306/biz"
    monkeypatch.setattr(bk.shutil, "which", lambda name: None)  # 模拟精简镜像
    out = iso.project_root / "bk"
    rc = bk.backup(out)
    assert rc == 1, "没导出数据库却报成功 —— 上层会写 .last_backup，缺口留到恢复那天"
    assert not list(out.glob("meta_*.sql"))
    assert not list(out.glob("business_*.sql"))


def test_empty_url_is_not_a_failure(bk, iso, monkeypatch):
    """`meta_database_url` 为空 = 这个库**不存在**，不是"没备上" ⇒ 仍然算成功。

    🔴 这条与上一条是同一条判据的两面：把空 URL 也算失败的话，单库部署会天天报
    "备份不完整"，然后所有人学会无视那条告警。
    """
    db = iso.project_root / "biz.db"
    db.write_bytes(b"")
    iso.database_url = f"sqlite:///{db}"
    out = iso.project_root / "bk"
    rc = bk.backup(out, no_data=True)
    assert rc == 0
    assert list(out.glob("business_*.sqlite"))


def test_configured_but_missing_sqlite_is_a_failure(bk, iso):
    """配了 sqlite 路径、文件却不在 ⇒ 失败（不是"跳过"）。"""
    iso.database_url = f"sqlite:///{iso.project_root / 'nope.db'}"
    out = iso.project_root / "bk"
    rc = bk.backup(out, no_data=True)
    assert rc == 1


def test_readiness_flags_missing_dump_client(monkeypatch):
    """开着备份 + MySQL + 没有 mysqldump ⇒ 就绪度里必须有那一项（用户侧唯一入口）。"""
    from octoever.admin import readiness
    monkeypatch.setattr(readiness.settings, "backup_enabled", True)
    monkeypatch.setattr(readiness, "_uses_mysql", lambda: True)
    monkeypatch.setattr(readiness.shutil, "which", lambda name: None)
    item = readiness._check_backup()
    assert item is not None
    assert item["key"] == "backup_dump_client"


def test_readiness_quiet_when_dump_client_present(monkeypatch):
    """工具在 ⇒ 这一项不说话（⛔ 别把"装好了"也报成缺口，否则告警训练用户无视它）。

    ⚠️ 演练那条（`backup_drill`）是同一条路上的**另一项**，这里一并钉成"没到期"，
    否则拿到的是它 —— 那样这条用例就不再是在验 dump client 了。
    """
    from octoever.admin import readiness
    monkeypatch.setattr(readiness.settings, "backup_enabled", True)
    monkeypatch.setattr(readiness, "_uses_mysql", lambda: True)
    monkeypatch.setattr(readiness, "_drill_overdue", lambda: False)
    monkeypatch.setattr(readiness.shutil, "which", lambda name: "/usr/bin/mysqldump")
    assert readiness._check_backup() is None


def test_drill_overdue_reads_the_marker(monkeypatch, tmp_path):
    """就绪度那条"该演练了"靠 `.last_drill` 标记（`scripts/restore_drill.py` 只在**通过**时写）。

    没有标记 = 从未演练过 = 到期；刚写过 = 不到期。
    """
    from datetime import datetime
    from octoever.admin import readiness
    # `project_root` 是 pydantic 的 property（无 setter）⇒ 只能整份换掉 settings
    monkeypatch.setattr(readiness, "settings",
                        SimpleNamespace(backup_dir=str(tmp_path), project_root=tmp_path))
    assert readiness._drill_overdue() is True
    (tmp_path / ".last_drill").write_text(datetime.now().isoformat(timespec="seconds"))
    assert readiness._drill_overdue() is False


def test_lock_is_released_even_when_failing(bk, iso, monkeypatch):
    """失败路径也要解锁：`.backup.lock` 留着 = 之后每次备份都"已有备份在运行"，永不恢复。"""
    iso.meta_database_url = "mysql+pymysql://u:p@127.0.0.1:3306/meta"
    monkeypatch.setattr(bk.shutil, "which", lambda name: None)
    out = iso.project_root / "bk"
    assert bk.backup(out, no_data=True) == 1
    assert not (out / ".backup.lock").exists()
