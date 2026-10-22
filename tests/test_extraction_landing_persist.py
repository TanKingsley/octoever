"""联动（landing）结果表回写口径（D3-a）：稳定表名 / 默认覆盖 / 不存正文 / 唯一索引 / longtext。

这一批钉的都是**看起来都对、但会悄悄长胖或悄悄丢数据**的口径：

1. 🔴 结果表名必须**稳定**（`{落地表}_ext`）。按天/按 task id 建表 = Schema 索引无限增长。
2. 🔴 `landing` 默认 `overwrite`（按 `source_ref`）：同一份已落库数据反复提取，结果表只留最新。
3. 🔴 `landing` 默认**不写** `source_content`：正文在落地表已有一份真值，别造第三份副本。
4. 🔴 新表建 `source_ref` 唯一索引；已有表有重复时**不建**（删哪条是用户的决定）。
5. 🔴 `longtext` 必须同时出现在文法（`parse_coltype`）、SA 类型、裸 DDL 三处 ——
   少一处就表现为"声明了 longtext 但仍然落 TEXT，超 64KB 静默丢行"。
"""

from __future__ import annotations

import asyncio
import types

import sqlalchemy as sa

from octoever.extraction.engine_persist import (
    _result_table_name,
    _save_results_to_db,
    ensure_source_ref_unique_index,
)

TENANT = "default"


class _FakeStore:
    def __init__(self, results):
        self._results = results
        self.updates: list[tuple] = []

    def get_results(self, task_id, status=None, limit=None):
        return list(self._results.get(task_id, []))

    def update_result(self, task_id, result_id, payload):
        self.updates.append((task_id, result_id, payload))


def _mk_result(rid: str, ref: str, summary: str = "要点") -> dict:
    return {
        "id": rid, "source_ref": ref, "source_content": f"正文 {ref}",
        "model_name": "m", "duration_ms": 10, "confidence": {"k": 0.9},
        "extracted": {"summary": summary}, "status": "success",
        "created_at": "2026-10-22 00:00:00",
    }


def _landing_task(table_hint: str = "land_demo") -> types.SimpleNamespace:
    return types.SimpleNamespace(
        id="task_land", config_id=None,
        source={"type": "crawl", "consume_mode": "landing", "crawl_source_ids": ["cs1"]},
        exec_settings={},          # 刻意不配 target_table / conflict_strategy
        name="联动落库", created_by="tester",
    )


def _patch_landing(monkeypatch, engine, landing_table: str):
    """把采集源 store / 写引擎 / 快照记录都换成本地假件（不碰元库）。"""
    monkeypatch.setattr(
        "octoever.crawl.source_store.get_crawl_source_store",
        lambda: types.SimpleNamespace(get=lambda tenant, sid: {
            "id": sid, "name": "源", "output": {"mode": "db", "target_table": landing_table}}),
    )
    monkeypatch.setattr("octoever.crawl.persist._resolve_write_engine",
                        lambda tenant, output, ds_id: (engine, False))
    monkeypatch.setattr("octoever.crawl.versioning.record_snapshot", lambda *a, **k: 1)
    monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                        lambda tenant_id, datasource_id=None: types.SimpleNamespace(engine=engine))


def _save(task, store, engine, monkeypatch):
    _patch_landing(monkeypatch, engine, "land_demo")
    emits: list[str] = []
    n = asyncio.run(_save_results_to_db(
        task, store, lambda lv, m: emits.append(f"{lv}:{m}"), tenant_id=TENANT))
    return n, emits


# ═══════════════ 表名 ═══════════════

def test_explicit_target_table_wins(monkeypatch):
    monkeypatch.setattr("octoever.crawl.persist._resolve_write_engine",
                        lambda *a, **k: (types.SimpleNamespace(), False))
    src = {"type": "crawl", "consume_mode": "landing", "crawl_source_ids": ["cs1"]}
    assert _result_table_name({"target_table": "my_result"}, src, TENANT) == "my_result"


def test_landing_uses_stable_table_name(monkeypatch):
    fake_engine = types.SimpleNamespace()
    monkeypatch.setattr(
        "octoever.crawl.source_store.get_crawl_source_store",
        lambda: types.SimpleNamespace(get=lambda tenant, sid: {
            "id": sid, "output": {"mode": "db", "target_table": "gov_list"}}))
    monkeypatch.setattr("octoever.crawl.persist._resolve_write_engine",
                        lambda *a, **k: (fake_engine, False))
    src = {"type": "crawl", "consume_mode": "landing", "crawl_source_ids": ["cs1"]}
    assert _result_table_name({}, src, TENANT) == "gov_list_ext"


def test_non_landing_keeps_daily_table(monkeypatch):
    """🔴 刻意偏离方案 §4.1：第三档保持日期表名。

    方案原文写 `extract_{task_id}`，但定时/联动子任务**每次运行都是新 task id** ⇒
    那会变成"每跑一次建一张表"，比按天更糟。没有稳定锚点时不动既有行为。
    """
    from datetime import datetime
    src = {"type": "crawl", "consume_mode": "recrawl", "crawl_source_id": "cs1"}
    name = _result_table_name({}, src, TENANT)
    assert name == f"extract_result_{datetime.now().strftime('%Y%m%d')}"


# ═══════════════ 落库口径（真写一遍） ═══════════════

def test_landing_defaults_to_overwrite_and_empty_source_content(tmp_path, monkeypatch):
    engine = sa.create_engine(f"sqlite:///{tmp_path}/land.db")
    task = _landing_task()
    _save(task, _FakeStore({task.id: [_mk_result("r1", "crawl:https://a.gov.cn/1", "第一版")]}),
          engine, monkeypatch)
    _save(task, _FakeStore({task.id: [_mk_result("r2", "crawl:https://a.gov.cn/1", "第二版")]}),
          engine, monkeypatch)                    # 同一条再提取一遍（内容变了）

    with engine.connect() as conn:
        rows = conn.execute(
            sa.text('SELECT source_ref, source_content, summary FROM "land_demo_ext"')).all()
    assert len(rows) == 1                         # overwrite：不是两行
    assert rows[0][2] == "第二版"                  # 🔴 覆盖语义：新结果赢（skip 会留"第一版"）
    assert rows[0][1] == ""                       # landing 默认不存正文

    idx = [i for i in sa.inspect(engine).get_indexes("land_demo_ext") if i.get("unique")]
    assert idx and idx[0]["column_names"] == ["source_ref"]


def test_store_source_content_can_be_opted_in(tmp_path, monkeypatch):
    engine = sa.create_engine(f"sqlite:///{tmp_path}/land2.db")
    task = _landing_task()
    task.exec_settings = {"store_source_content": True}
    store = _FakeStore({task.id: [_mk_result("r1", "crawl:https://a.gov.cn/1")]})
    _save(task, store, engine, monkeypatch)
    with engine.connect() as conn:
        assert conn.execute(sa.text('SELECT source_content FROM "land_demo_ext"')).scalar() == "正文 crawl:https://a.gov.cn/1"


# ═══════════════ 唯一索引 ═══════════════

def test_unique_index_detects_duplicates_without_deleting(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path}/dup.db")
    with engine.begin() as conn:
        conn.execute(sa.text('CREATE TABLE "t_dup" (id INTEGER PRIMARY KEY, source_ref TEXT)'))
        conn.execute(sa.text('INSERT INTO "t_dup" (source_ref) VALUES (\'a\'),(\'a\'),(\'b\')'))

    res = ensure_source_ref_unique_index(engine, "t_dup")
    assert res["status"] == "duplicates" and res["duplicates"][0]["source_ref"] == "a"
    # ⛔ 不自动删数据：三行都还在
    with engine.connect() as conn:
        assert conn.execute(sa.text('SELECT COUNT(*) FROM "t_dup"')).scalar() == 3
    assert not [i for i in sa.inspect(engine).get_indexes("t_dup") if i.get("unique")]


def test_unique_index_created_then_idempotent(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path}/idx.db")
    with engine.begin() as conn:
        conn.execute(sa.text('CREATE TABLE "t_ok" (id INTEGER PRIMARY KEY, source_ref TEXT)'))
    assert ensure_source_ref_unique_index(engine, "t_ok")["status"] == "created"
    assert ensure_source_ref_unique_index(engine, "t_ok")["status"] == "exists"
    assert ensure_source_ref_unique_index(engine, "nope")["status"] == "no_table"


# ═══════════════ longtext 三处同源 ═══════════════

def test_longtext_in_grammar_types_and_ddl():
    from octoever.crawl.source_store import canon_coltype, parse_coltype
    from octoever.crawl.versioning import _coltype_ddl, _sa_coltype

    assert parse_coltype("longtext") == {"kind": "longtext"}
    assert parse_coltype("longtext(100)") is None       # 无参类型带括号 = 非法
    assert canon_coltype(parse_coltype("longtext")) == "longtext"
    assert _coltype_ddl("longtext") == "LONGTEXT"
    from sqlalchemy.dialects import mysql

    compiled = _sa_coltype("longtext").compile(dialect=mysql.dialect())
    assert str(compiled) == "LONGTEXT"                  # MySQL 真 LONGTEXT（不是 TEXT）


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────

MUTATIONS = [
    # landing 也回落日期表 ⇒ 每天新建一张表（Schema 索引无限增长，PRD D7 原症状）。
    ("L1 稳定表名回落日期表", "src/octoever/extraction/engine_persist.py",
     ("                if base:\n"
      '                    return f"{base}_ext"'),
     ("                if base:\n"
      '                    return f"extract_result_{_time.strftime(\'%Y%m%d\')}"'),
     "tests/test_extraction_landing_persist.py::test_landing_uses_stable_table_name"),
    # landing 默认退回 skip ⇒ 同一份数据再提取时结果表换不掉（旧行永远赢）。
    ("L2 landing 默认不覆盖", "src/octoever/extraction/engine_persist.py",
     '    conflict_strategy = exec_s.get("conflict_strategy") or ("overwrite" if landing else "skip")',
     '    conflict_strategy = exec_s.get("conflict_strategy") or "skip"',
     "tests/test_extraction_landing_persist.py::test_landing_defaults_to_overwrite_and_empty_source_content"),
    # landing 也写 source_content ⇒ 结果表成了正文的第三份副本。
    ("L3 landing 也存正文", "src/octoever/extraction/engine_persist.py",
     '                "source_content": r.get("source_content", "") if store_src else "",',
     '                "source_content": r.get("source_content", ""),',
     "tests/test_extraction_landing_persist.py::test_landing_defaults_to_overwrite_and_empty_source_content"),
    # 跳过重复检测 ⇒ 有重复时建索引失败，但仍以为建成（或把已有重复当没事）。
    ("L4 不查重复就建唯一索引", "src/octoever/extraction/engine_persist.py",
     "    if dups:\n        return {\"status\": \"duplicates\", \"duplicates\": dups}",
     "    if False:\n        return {\"status\": \"duplicates\", \"duplicates\": dups}",
     "tests/test_extraction_landing_persist.py::test_unique_index_detects_duplicates_without_deleting"),
    # 文法里没有 longtext ⇒ 用户声明了也被判非法回落 text（超 64KB 静默丢行）。
    ("L5 文法漏掉 longtext", "src/octoever/crawl/source_store.py",
     '    "text", "longtext", "varchar",',
     '    "text", "varchar",',
     "tests/test_extraction_landing_persist.py::test_longtext_in_grammar_types_and_ddl"),
    # SA 类型不映射 LONGTEXT ⇒ 建表仍是 TEXT（另两处写了也白写）。
    ("L6 longtext 落成 TEXT", "src/octoever/crawl/versioning.py",
     '        return sa.Text().with_variant(_mysql.LONGTEXT(), "mysql")',
     "        return sa.Text()",
     "tests/test_extraction_landing_persist.py::test_longtext_in_grammar_types_and_ddl"),
]
