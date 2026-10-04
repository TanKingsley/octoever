"""批 11 两条迁移的**隔离验证**：`agent_policy_hits` 建表 + 待决行补理由两列。

## 为什么单独一个文件、为什么不跑 `head`

`alembic/env.py` 会**无条件**把 URL 覆盖成 `settings.meta_database_url`，而整条链
重放在 SQLite 上跑不通（见 memory「隔离验证 alembic 迁移」）。⇒ 把临时库**造在
`f1b2c3d4e5a6` 上**，只跑这两条（它们是连着的：`f1b2c3d4e5a6 → b2c3d4e5f6a7 → c3d4e5f6a7b8`）。

⚠️ 目标写**本迁移的 revision 号**而不是 `head`：写 `head` 时后来新增的迁移会被一并
重放，于是每次都有人要给夹具补一张新表。本文件只想验这两条。

## 🔴 三条腿，逐条都要有判据

| 腿 | 落点 | 缺了会怎样 |
|---|---|---|
| 模型 | `models/agent.py` | 读写两侧都炸（映射列必定进 SELECT） |
| 迁移 | `alembic/versions/b2c3…` / `c3d4…` | 生产升级后缺表 / 缺列 |
| 兜底 | `models/utilities.py` | 「重启了新代码但没跑迁移」时缺表 / 缺列 |

本文件验后两条，并**比对两条腿同构**（`test_both_legs_agree_on_the_schema`）。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from alembic import command

ROOT = Path(__file__).resolve().parent.parent
ALEMBIC_DIR = ROOT / "alembic"

#: 临时库 stamp 在这里 —— 两条迁移共同的 `down_revision` 起点。
_BASE_REV = "f1b2c3d4e5a6"
_HITS_REV = "b2c3d4e5f6a7"
_REASON_REV = "c3d4e5f6a7b8"

_HITS = "agent_policy_hits"
_HITS_COLS = {"id", "tenant_id", "task_id", "code", "hits",
              "first_seen_at", "last_seen_at"}
#: 🔴 **逐字**取自模型的 `__table_args__`（两条腿必须同构，兜底腿走 `__table__.create`，
#: 自动建同名索引）。⚠️ 只有这一个索引：台账那种「本空间最近 N 条」今天没有读者。
_HITS_IDX = "ix_agent_policy_hits_task_code"

_DEC = "agent_task_decisions"
#: V3 **之前**这一张表的全部列（夹具照它预建存量库）。
_DEC_LEGACY_COLS = {"id", "tenant_id", "task_id", "grant_id", "tool", "args",
                    "status", "decided_by", "decided_at", "created_at"}
_REASON_NEW_COLS = {"reason_code", "reason"}

_LEGACY_DEC_DDL = (
    "CREATE TABLE agent_task_decisions ("
    "id VARCHAR(12) NOT NULL PRIMARY KEY, tenant_id VARCHAR(64) NOT NULL, "
    "task_id VARCHAR(12) NOT NULL, grant_id VARCHAR(12) NOT NULL DEFAULT '', "
    "tool VARCHAR(128) NOT NULL DEFAULT '', args TEXT, "
    "status VARCHAR(16) NOT NULL DEFAULT 'pending', "
    "decided_by VARCHAR(64) NOT NULL DEFAULT '', decided_at DATETIME, "
    "created_at DATETIME)"
)


def _stamp_at(url: str, *, with_decisions: bool = True) -> None:
    """预建存量 schema + `alembic_version`，stamp 到 `f1b2c3d4e5a6`。

    ⚠️ **只预建 `agent_task_decisions`** —— 它是 `c3d4…` 要 `ALTER` 的那张，一个真的
    停在这个 revision 的库必然有它（连着它的索引，那段在别的文件里验）。其余各表与
    这两条迁移无关，⛔ 补进来只会让人以为它们参与判定。

    `with_decisions=False` 造的是「这个 revision 上恰好没有这张表」的库 —— 那条腿
    有一条**静默跳过**的守卫，值得单独钉（见 `test_reason_migration_is_a_noop…`）。
    """
    eng = create_engine(url)
    with eng.begin() as conn:
        if with_decisions:
            conn.execute(text(_LEGACY_DEC_DDL))
            conn.execute(text(
                "CREATE INDEX ix_agent_task_decisions_task_id "
                "ON agent_task_decisions (task_id)"))
        conn.execute(text(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
        ))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                     {"v": _BASE_REV})
    eng.dispose()


def _seed_legacy_decision(url: str) -> None:
    """插一条 **V3 之前**的存量待决行 —— 补列默认值的判别力全在这里。"""
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text(
            "INSERT INTO agent_task_decisions (id, tenant_id, task_id, grant_id, tool, "
            "args, status, decided_by, created_at) VALUES "
            "('dec000000001', 'default', 't00000000001', 'g00000000001', 'danger', "
            "'{}', 'pending', '', '2026-10-01 00:00:00')"
        ))
    eng.dispose()


def _upgrade(url: str, target: str = _REASON_REV) -> None:
    """🔴 `env.py` 会**无条件**覆盖你传的 URL ⇒ 必须改 `settings` 本身。"""
    from octoever.config import settings

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    old = settings.meta_database_url
    settings.meta_database_url = url
    try:
        command.upgrade(cfg, target)
    finally:
        settings.meta_database_url = old


def _inspect(url: str):
    return inspect(create_engine(url))


# ── 腿 2：迁移 ────────────────────────────────────────────────────────

def test_upgrade_creates_the_hits_table():
    """全新库跑到 `b2c3d4e5f6a7`：表、七个列、那个唯一索引齐全。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url, _HITS_REV)

        insp = _inspect(url)
        assert _HITS in set(insp.get_table_names()), "没建出命中计数表"
        got = {c["name"] for c in insp.get_columns(_HITS)}
        assert _HITS_COLS <= got, f"{_HITS} 缺列：{_HITS_COLS - got}"
        names = {ix["name"] for ix in insp.get_indexes(_HITS)}
        assert _HITS_IDX in names, f"{_HITS} 缺索引：{_HITS_IDX}（两条腿会漂开）"


def test_the_hits_index_is_really_unique():
    """🔴 **唯一索引是正确性锚，光看 `get_indexes()` 报 `unique=True` 不够。**

    这个索引不是"为了查得快"，它承担一条**语义**：`(任务, 码)` 只能有一行
    ⇒ 每次拒绝都是**一次原子自增**，读到的次数就是真的次数。

    判据是**真插一次**：同 `(task_id, code)` 第二行必须被库拒掉。⚠️ 少了它，
    把 `unique=True` 从模型/迁移里去掉（那是"看起来只是少个优化"的改法）
    在别的用例下**全绿** —— 而后果是同一格长出 N 行、`bump_policy_hit`
    读到哪一行取决于查询顺序 ⇒ 计数随机。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url, _HITS_REV)

        eng = create_engine(url)
        ins = ("INSERT INTO agent_policy_hits (id, tenant_id, task_id, code, hits) "
               "VALUES (:i, 'default', 't00000000001', 'ssrf_internal', 1)")
        with eng.begin() as conn:
            conn.execute(text(ins), {"i": "p00000000001"})
        with pytest.raises(IntegrityError), eng.begin() as conn:
            conn.execute(text(ins), {"i": "p00000000002"})
        # 反面：**另一个码**是另一格，必须插得进去（索引不能宽到把整个任务锁成一格）
        with eng.begin() as conn:
            conn.execute(text(ins.replace("ssrf_internal", "deny_arg")),
                         {"i": "p00000000003"})
        eng.dispose()


def test_upgrade_adds_the_two_reason_columns():
    """存量库跑到 `c3d4e5f6a7b8`：两列补上、**原有列一个不动**。"""
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _upgrade(url)

        got = {c["name"] for c in _inspect(url).get_columns(_DEC)}
        assert _REASON_NEW_COLS <= got, f"{_DEC} 缺列：{_REASON_NEW_COLS - got}"
        assert _DEC_LEGACY_COLS <= got, f"补列动了原有列：{_DEC_LEGACY_COLS - got}"


def test_legacy_decision_rows_get_empty_reason_defaults():
    """🔴 存量行补列后必须是 **`''`**（= 这条行**没有**政策理由）。

    这是「`ADD COLUMN NOT NULL` 必须带 `DEFAULT`」那条的判别力所在：
    ① 政策升级这条路在批 11 **之前不存在**，所以历史行真的没有理由 —— `''` 是**如实**的；
    ② 若哪天有人把默认值改成 `'政策拦截'` 之类「看起来更完整」的串，本用例必须红：
       那会让界面把**每一条**历史待决行都标成政策拦截，而它们全是工具自带的闸门。

    ⚠️ 时间戳列是另一回事（`decided_by` 那种补空串是既有惯例），这里只判这两列。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url)
        _seed_legacy_decision(url)
        _upgrade(url)

        eng = create_engine(url)
        with eng.begin() as conn:
            row = conn.execute(text(
                "SELECT reason_code, reason, tool, status FROM agent_task_decisions "
                "WHERE id = 'dec000000001'")).one()
        eng.dispose()

        assert (row[0], row[1]) == ("", ""), (
            f"存量行的两列是 {(row[0], row[1])!r}，必须是空串 —— 编一个像事实的默认值"
            "会让历史待决行显示一个它们从没经历过的理由"
        )
        assert (row[2], row[3]) == ("danger", "pending"), "补列不该动存量数据"


def test_reason_migration_is_a_noop_without_the_table():
    """表不在 ⇒ 这条腿**安静返回**，⛔ 不炸（而是靠兜底腿去建/补）。

    形态与 `ensure_agent_task_tables` 那族守卫一致：迁移**不负责**把缺失的历史表
    补出来（那是另一种事故），只负责"表在就补列"。⚠️ 少了这条，把 `if not _has_table`
    那行删掉会在本文件其余用例下**全绿** —— 而线上形态是：一个还没建过任务表的库
    跑升级时 `ALTER TABLE` 直接对不存在的表执行 ⇒ 整个升级中断。
    """
    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        _stamp_at(url, with_decisions=False)
        _upgrade(url)  # 不抛 = 通过

        assert _DEC not in set(_inspect(url).get_table_names()), (
            "迁移把缺失的表建出来了 —— 这不是它该干的事（补表归兜底腿）"
        )


# ── 两条腿同构 ────────────────────────────────────────────────────────

def test_both_legs_agree_on_the_schema():
    """🔴 迁移腿与兜底腿必须产出**同构**的表与列。

    ⚠️ 忘了写兜底腿时**不会报错**：只有「重启了新代码但没跑迁移」那台机器才缺表 /
    缺列，而那时错误一样是静默的（命中计数返回 0、审批界面 1054）。
    本用例把两条腿并排量一次，是这份文件里**唯一**能发现"只写了一半"的地方。
    """
    from octoever.models.utilities import (
        ensure_agent_task_decision_columns,
        ensure_agent_task_tables,
    )

    with tempfile.TemporaryDirectory() as tmp:
        url = f"sqlite:///{Path(tmp) / 'meta.db'}"
        # 左：全新库走迁移两条
        mig = f"sqlite:///{Path(tmp) / 'mig.db'}"
        _stamp_at(mig)
        _upgrade(mig)
        mig_hits = {c["name"] for c in _inspect(mig).get_columns(_HITS)}
        mig_dec = {c["name"] for c in _inspect(mig).get_columns(_DEC)}

        # 右：空库只跑兜底腿
        eng = create_engine(url)
        ensure_agent_task_tables(eng)
        ensure_agent_task_decision_columns(eng)
        eng.dispose()
        fb_hits = {c["name"] for c in _inspect(url).get_columns(_HITS)}
        fb_dec = {c["name"] for c in _inspect(url).get_columns(_DEC)}

        assert mig_hits == fb_hits, (
            f"两条腿的 {_HITS} 列不一致：迁移多 {mig_hits - fb_hits}、"
            f"兜底多 {fb_hits - mig_hits}"
        )
        assert _REASON_NEW_COLS <= fb_dec, (
            f"兜底腿没补理由两列：缺 {_REASON_NEW_COLS - fb_dec} —— "
            "「重启了新代码但没跑迁移」那台机器上，审批界面会整个打不开"
        )
        assert mig_dec == fb_dec, (
            f"两条腿的 {_DEC} 列不一致：迁移多 {mig_dec - fb_dec}、"
            f"兜底多 {fb_dec - mig_dec}"
        )

        # 🔴 索引也要比，而且**比 `unique` 那个布尔** —— 兜底腿走 `__table__.create`，
        #    索引**逐字**来自模型的 `__table_args__`；把 `unique=True` 从模型上摘掉
        #    （"看起来只是少个优化"）时，只有这一行会红。
        # ⚠️ 只断言"索引名在不在"是假绿：库里留下一个**不唯一**的同名索引，名字照样在。
        def _idx(u):
            return {(ix["name"], bool(ix.get("unique")))
                    for ix in _inspect(u).get_indexes(_HITS)}

        assert _idx(url) == _idx(mig), (
            f"两条腿的 {_HITS} 索引（含 unique）不一致：{_idx(url) ^ _idx(mig)} —— "
            "少了 unique 就没有东西兜住「同一格只长一行」"
        )
        assert (_HITS_IDX, True) in _idx(url)


# ── 链位置 ────────────────────────────────────────────────────────────

def test_the_two_migrations_are_chained_in_order():
    """单 head 只能证明「没分叉」，证明不了**这两条接对了位置**。"""
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    sd = ScriptDirectory.from_config(cfg)
    assert sd.get_revision(_HITS_REV).down_revision == _BASE_REV
    assert sd.get_revision(_REASON_REV).down_revision == _HITS_REV


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
#
# 🔴 这六条各钉一个**删掉之后不会报错**的东西（迁移与 ORM 补列都属于"静默缺"那一类，
#    见本文件抬头）。⛔ 别因为「改的是迁移文件」就以为没事：迁移跑错一次就是不回头的。
MUTATIONS = [
    ('R1 唯一索引不唯一（计数在并发下随机读到哪一行）', 'alembic/versions/b2c3d4e5f6a7_add_agent_policy_hits.py', [
        ('    ("ix_agent_policy_hits_task_code", ["task_id", "code"], True),',
         '    ("ix_agent_policy_hits_task_code", ["task_id", "code"], False),'),
     ], 'tests/test_alembic_agent_policy_migration.py::test_the_hits_index_is_really_unique'),
    ('R2 补列迁移去掉缺表守卫（裸库上 upgrade 直接抛）', 'alembic/versions/c3d4e5f6a7b8_add_agent_task_decision_reason.py', [
        ('    if not _has_table(_DEC):\n        return\n    existing = _columns(_DEC)\n    for col, ddl in (_REASON_CODE_DDL, _REASON_DDL):',
         '    existing = _columns(_DEC)\n    for col, ddl in (_REASON_CODE_DDL, _REASON_DDL):'),
     ], 'tests/test_alembic_agent_policy_migration.py::test_reason_migration_is_a_noop_without_the_table'),
    ("R3 存量行默认值编成「政策拦截」（历史行凭空多出一个理由）",
     'alembic/versions/c3d4e5f6a7b8_add_agent_task_decision_reason.py', [
        ("_REASON_DDL = (\"reason\", \"VARCHAR(512) NOT NULL DEFAULT ''\")",
         "_REASON_DDL = (\"reason\", \"VARCHAR(512) NOT NULL DEFAULT '政策拦截'\")"),
     ], 'tests/test_alembic_agent_policy_migration.py::test_legacy_decision_rows_get_empty_reason_defaults'),
    ('R4 兜底腿漏建命中计数表（只写了迁移那一半）', 'src/octoever/models/utilities.py', [
        ('    for model in (AgentTask, AgentTaskCheckpoint, AgentTaskDecision, AgentPolicyHit):',
         '    for model in (AgentTask, AgentTaskCheckpoint, AgentTaskDecision):'),
     ], 'tests/test_alembic_agent_policy_migration.py::test_both_legs_agree_on_the_schema'),
    ('R5 模型上摘掉 `unique=True`（兜底腿建的索引不唯一）', 'src/octoever/models/agent.py', [
        ('        Index("ix_agent_policy_hits_task_code", "task_id", "code", unique=True),',
         '        Index("ix_agent_policy_hits_task_code", "task_id", "code"),'),
     ], 'tests/test_alembic_agent_policy_migration.py::test_both_legs_agree_on_the_schema'),
    ('R6 `down_revision` 接错位置（新迁移成了旁支）', 'alembic/versions/c3d4e5f6a7b8_add_agent_task_decision_reason.py', [
        ("down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'",
         "down_revision: Union[str, Sequence[str], None] = 'f1b2c3d4e5a6'"),
     ], 'tests/test_alembic_agent_policy_migration.py::test_the_two_migrations_are_chained_in_order'),
    # 🔴 R7 是这份文件**挣来**的一条：加索引时我只照 `__table_args__` 数了一个，
    #    漏掉模型上 `tenant_id` 的 `index=True` ⇒ 两条腿的索引集合漂开。
    #    当时正是"两条腿并排量"那条用例红的（不是任何一条迁移自己的用例）。
    ('R7 迁移漏建 `tenant_id` 索引（两条腿的索引集合漂开）',
     'alembic/versions/b2c3d4e5f6a7_add_agent_policy_hits.py', [
        ('    ("ix_agent_policy_hits_tenant_id", ["tenant_id"], False),',
         '    ("ix_agent_policy_hits_task_code", ["tenant_id"], False),'),
     ], 'tests/test_alembic_agent_policy_migration.py::test_both_legs_agree_on_the_schema'),
]
