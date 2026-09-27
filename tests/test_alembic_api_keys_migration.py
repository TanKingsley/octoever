"""② 的 alembic 迁移 —— `api_keys` 建表 + 运行期建表守卫。

两个场景，对应两种真实部署顺序：

1. **全新库**：迁移从 `f5a6b7c8d9e0` 升到 **`b7c8d9e0f1a2`** ⇒ 表 + 三个索引齐全。
2. **「重启了新代码但没跑迁移」**（这是常态，不是异常）：`ensure_api_keys_table`
   已经在启动时建过表了，此时再跑迁移 ⇒ 必须**跳过**而不是撞 MySQL 1050。

第 2 条正是 `upgrade()` 里那段自省守卫存在的理由 —— 没有它，这个迁移在**已经
跑过新代码的库上必然失败**，而失败信息（「table already exists」）完全不指向真因。

🔴 **为什么是 `upgrade(_TARGET_REV)` 而不是 `upgrade("head")`**（2026-09-27 修）：
原来写的是 `head`，当时 head 恰好就是 `b7c8d9e0f1a2`，所以成立。但**链会继续长**：
下一笔 `c8d9e0f1a2b3` 要给 `audit_log` 加列，而本用例的最小库里**只有 api_keys**
（见 `_LEGACY_DDL`）⇒ `NoSuchTableError` / `no such table`，本文件 3 条红。
它**不是顺序相关的偶发**，是「测试写到当时的 head 上」的定时炸弹：**单独跑也红**。
⇒ 钉到被测的那一笔，并用 `_assert_target_is_on_path_to_head` 补回原意图
（「这一笔确实还挂在通向 head 的链上」），那条断言不碰数据库。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 本迁移的 `down_revision`（① 的迁移）。
_DOWN_REV = "f5a6b7c8d9e0"

#: 本迁移自己的 revision（`_DOWN_REV` 的**子**）。升级只跑到这里，⛔ 不跑 head ——
#: 见文件头那段「为什么」。链一旦继续长，跑 head 就会溢出到别的迁移、撞不存在的表。
_TARGET_REV = "b7c8d9e0f1a2"

_COLS = (
    "id", "tenant_id", "username", "key_hash", "key_prefix", "name", "scopes",
    "created_by", "created_at", "last_used_at", "expires_at", "revoked_at", "revoked_by",
)

_INDEXES = {"ix_api_keys_key_hash", "ix_api_keys_tenant_id", "ix_api_keys_username"}

#: 与迁移逐列镜像 —— 存量库场景用它预建表。
_LEGACY_DDL = (
    "CREATE TABLE api_keys ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, "
    "tenant_id VARCHAR(64) NOT NULL, "
    "username VARCHAR(64) NOT NULL, "
    "key_hash VARCHAR(128) NOT NULL, "
    "key_prefix VARCHAR(16) NOT NULL DEFAULT '', "
    "name VARCHAR(64) NOT NULL DEFAULT '', "
    "scopes JSON, "
    "created_by VARCHAR(64) NOT NULL DEFAULT '', "
    "created_at DATETIME, last_used_at DATETIME, expires_at DATETIME, "
    "revoked_at DATETIME, revoked_by VARCHAR(64))"
)


def _stamp_at(url: str, pre_create: bool = False) -> None:
    """预建 alembic_version 并 stamp 到 down_revision；可选预建 api_keys 表。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        if pre_create:
            conn.execute(text(_LEGACY_DDL))
        conn.execute(text(
            "CREATE TABLE alembic_version "
            "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        ))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": _DOWN_REV})
    eng.dispose()


def _assert_target_is_on_path_to_head(cfg: Config) -> None:
    """`_TARGET_REV` 必须仍在「base → head」这条链上（理由同 kb 那个文件）。"""
    from alembic.script import ScriptDirectory

    on_path = {r.revision for r in ScriptDirectory.from_config(cfg).walk_revisions("base", "heads")}
    assert _TARGET_REV in on_path, (
        f"{_TARGET_REV} 不在通向 head 的链上 —— 这一笔要么被摘掉了、要么链分叉了：{sorted(on_path)}")


def _run_upgrade(url: str) -> None:
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    _assert_target_is_on_path_to_head(cfg)
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, _TARGET_REV)
    finally:
        settings.meta_database_url = old


def test_upgrade_creates_api_keys_table_with_indexes():
    """全新库：表 + 三个索引齐全，且 `key_hash` 的索引是**唯一**的。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url, pre_create=False)
        _run_upgrade(url)

        insp = inspect(create_engine(url))
        assert "api_keys" in insp.get_table_names()

        cols = {c["name"] for c in insp.get_columns("api_keys")}
        assert set(_COLS) <= cols, f"缺列：{set(_COLS) - cols}"

        idx = {ix["name"]: ix for ix in insp.get_indexes("api_keys")}
        assert _INDEXES <= set(idx), f"缺索引：{_INDEXES - set(idx)}"
        # ⚠️ 不用 `is True`：SQLite 的 inspector 把 unique 报成整数 1，MySQL 报 bool。
        # 而且要验的是**行为**（下面真的插两行试试），不是 inspector 的一个标志位。
        assert idx["ix_api_keys_key_hash"].get("unique"), (
            "key_hash 的索引不是唯一的 —— 同一个 hash 能存两行，验签会随缘命中"
        )


def test_key_hash_uniqueness_is_enforced_by_the_database():
    """🔴 唯一性要**真的由库**保证，不能只信模型上的 `unique=True`。

    验签是「按 hash 取一行」—— 同一个 hash 若能有第二行，取到哪一行就随缘了
    （想象同一个用户的两把 key 哈希碰撞后再吊销其中一把：另一把会被误杀或误活）。
    这里直接插两行相同的 hash，必须被库拒。
    """
    from sqlalchemy.exc import IntegrityError

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url, pre_create=False)
        _run_upgrade(url)

        eng = create_engine(url)
        row = ("INSERT INTO api_keys (id, tenant_id, username, key_hash, key_prefix, name) "
               "VALUES (:i, 'default', 'u', :h, 'oct_xxxxxxx', 'x')")

        # 第一行单独提交 —— 否则下面的 IntegrityError 会把整个事务（含这一行）一起回滚，
        # 于是「库里剩几行」这件事就测不出任何东西了。
        with eng.begin() as conn:
            conn.execute(text(row), {"i": "dup000000001", "h": "a" * 64})

        try:
            with eng.begin() as conn:
                conn.execute(text(row), {"i": "dup000000002", "h": "a" * 64})
        except IntegrityError:
            pass  # 正是期望：库拒绝了重复 hash
        else:
            raise AssertionError("同一个 key_hash 被存进了两行 —— 唯一约束没生效")

        with eng.begin() as conn:
            n = conn.execute(text("SELECT COUNT(*) FROM api_keys")).scalar()
        assert n == 1, f"期望只留下先插的那 1 行，实得 {n}"
        eng.dispose()


def test_upgrade_skips_when_table_already_exists():
    """存量库（新代码先启动、建表守卫先跑过）：迁移必须**安静跳过**。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url, pre_create=True)
        _run_upgrade(url)  # 不应抛「table already exists」

        insp = inspect(create_engine(url))
        assert "api_keys" in insp.get_table_names()
        assert set(_COLS) <= {c["name"] for c in insp.get_columns("api_keys")}


def test_ensure_api_keys_table_is_idempotent():
    """运行期守卫连调两次：第二次返回 `False` 且不抛。

    `False` 是它的契约（「这次没建」）—— 迁移与 `init_meta_db` 都靠它区分
    「建了」和「本来就有」，改掉返回值不会有任何报错，只会让调用方的判断失准。
    """
    from octoever.models.utilities import ensure_api_keys_table

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        eng = create_engine(url)
        try:
            assert ensure_api_keys_table(eng) is not False, "首次应真的建表"
            assert ensure_api_keys_table(eng) is False, "二次调用应返回 False（已存在）"
        finally:
            eng.dispose()

        insp = inspect(create_engine(url))
        assert "api_keys" in insp.get_table_names()
        assert _INDEXES <= {ix["name"] for ix in insp.get_indexes("api_keys")}


def test_single_head_after_migration():
    """🔴 迁移写完之后**必须只有一个 head**（设计稿里的 `down_revision` 是错的，
    照抄会造出两个 head —— 那时 `alembic upgrade head` 会直接报错拒绝执行）。

    ⚠️ **断言的是「恰好一个」，不是某个具体哈希**：原先这里写死了当时的 head
    `b7c8d9e0f1a2`，于是**每加一个新迁移都会红**，而红的原因与本用例要防的东西无关
    （新迁移的 `down_revision` 明明是对的，head 只是正常前移）。那会让下一个人
    顺手把哈希改成新的 —— 而这个断言真正的价值（「有没有分叉」）就此被稀释。
    「新迁移接没接对位置」由下面 `test_new_migration_descends_from_api_keys` 单独守，
    各管一件事。
    """
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    heads = ScriptDirectory.from_config(cfg).get_heads()
    assert len(heads) == 1, f"head 不止一个（迁移链分叉了）：{heads}"


def test_new_migration_descends_from_api_keys():
    """② P1 的 audit_log 迁移必须挂在 ② 的 api_keys 之后（而不是旁支）。

    单 head 只能证明「没分叉」，证明不了**新迁移接对了位置**。
    """
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    script = ScriptDirectory.from_config(cfg)
    rev = script.get_revision("c8d9e0f1a2b3")
    assert rev.down_revision == "b7c8d9e0f1a2"
