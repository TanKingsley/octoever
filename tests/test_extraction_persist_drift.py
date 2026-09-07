"""extraction 落库 schema 漂移回归测试 —— 新字段自动补列，杜绝静默丢数据。

回归背景：目标表 schema 只在首个批次建表时定死；后续 run 抽取出新字段时缺列 →
整行 INSERT 抛异常被 except 吞掉（引擎 _save_results_to_db 曾静默丢行，且把全部
结果标 saved_to_db=True 谎报「已保存」）。修复后表已存在则幂等补 TEXT 列再写。

本测试直连临时 sqlite 文件库（file DB，避免 in-memory 跨连接不可见），
monkeypatch tenant_connector.get_connector 指向该引擎；不依赖 asyncio 插件
（同步函数 + asyncio.run），不碰 meta 库 / 真业务库。
"""

from __future__ import annotations

import asyncio
import types

import sqlalchemy as sa

from octoever.extraction.engine_persist import _field_column_map, _save_results_to_db


class _FakeStore:
    """最小 store 替身：仅 _save_results_to_db 用到的四个方法。"""

    def __init__(self, results_by_task: dict):
        self._results = results_by_task
        self.updates: list[tuple] = []  # (task_id, result_id, payload)

    def get_config(self, config_id):
        return None

    def get_results(self, task_id, status=None, limit=None):
        rs = list(self._results.get(task_id, []))
        if status:
            rs = [r for r in rs if r.get("status") == status]
        if limit:
            rs = rs[:limit]
        return rs

    def update_result(self, task_id, result_id, payload):
        self.updates.append((task_id, result_id, payload))


def _mk_result(rid: str, src_ref: str, extracted: dict) -> dict:
    return {
        "id": rid,
        "source_ref": src_ref,
        "source_content": f"content {src_ref}",
        "model_name": "m",
        "duration_ms": 120,
        "confidence": {"k": 0.9},
        "extracted": extracted,
        "status": "success",
        "created_at": "2026-09-07 00:00:00",
    }


def _mk_task(task_id: str, target_table: str) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        id=task_id,
        config_id=None,
        source={},
        exec_settings={"target_table": target_table, "conflict_strategy": "skip"},
    )


def _patch_connector(monkeypatch, engine):
    import octoever.db.tenant_connector as tc

    monkeypatch.setattr(
        tc, "get_connector",
        lambda tenant_id, datasource_id=None: types.SimpleNamespace(engine=engine),
    )


def _run_save(task, store, emits):
    return asyncio.run(_save_results_to_db(
        task, store, lambda lv, m: emits.append(f"{lv}:{m}"), tenant_id="default",
    ))


def _table_cols(engine, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(engine).get_columns(table)}


def _row_count(engine, table: str) -> int:
    with engine.connect() as conn:
        return conn.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar()


def test_drift_new_field_auto_adds_column_no_data_loss(monkeypatch, tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'drift.db'}")
    _patch_connector(monkeypatch, engine)

    store = _FakeStore({
        # 首批字段 {a, b}
        "t1": [
            _mk_result("r1", "db:orders:1", {"a": "1", "b": "x"}),
            _mk_result("r2", "db:orders:2", {"a": "2", "b": "y"}),
        ],
        # 第二批字段 {a, b, c} —— c 是漂移新字段
        "t2": [
            _mk_result("r3", "db:orders:3", {"a": "3", "b": "z", "c": "new1"}),
            _mk_result("r4", "db:orders:4", {"a": "4", "b": "w", "c": "new2"}),
        ],
    })
    emits: list[str] = []

    # 首建：t1 建表，2 行落库
    assert _run_save(_mk_task("t1", "drift_landing"), store, emits) == 2
    assert {"a", "b", "task_id", "source_ref"} <= _table_cols(engine, "drift_landing")
    assert _row_count(engine, "drift_landing") == 2

    # 漂移 run：t2 出现新字段 c，此前整批 INSERT 抛异常被吞 → 行丢且谎报已保存
    assert _run_save(_mk_task("t2", "drift_landing"), store, emits) == 2  # 不丢行
    assert "c" in _table_cols(engine, "drift_landing")
    assert _row_count(engine, "drift_landing") == 4
    # 补列有日志
    assert any("落库补列" in m and "drift_landing" in m and "+c" in m for m in emits)

    # saved_to_db：第二批两行都被真实写入 → 均标 True（此前全标 True 掩盖了丢行）
    t2_updates = [p for tid, _rid, p in store.updates if tid == "t2"]
    assert len(t2_updates) == 2
    assert all(u.get("saved_to_db") is True for u in t2_updates)

    # 落库内容可读回
    with engine.connect() as conn:
        tbl = sa.Table("drift_landing", sa.MetaData(), autoload_with=engine)
        rows = {r.source_ref: r for r in conn.execute(tbl.select())}
    assert rows["db:orders:3"].c == "new1"
    assert rows["db:orders:4"].c == "new2"


def test_field_collision_reserved_and_metadata_name_are_safe(monkeypatch, tmp_path):
    """保留字字段 / 多字段同列 / 字段名撞系统列，建表不炸、不污染系统列。"""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'weird.db'}")
    _patch_connector(monkeypatch, engine)

    extracted = {"A B": "x", "A-B": "y", "select": "z", "task_id": "EVIL"}
    store = _FakeStore({"t3": [_mk_result("r1", "db:orders:1", extracted)]})
    emits: list[str] = []

    assert _run_save(_mk_task("t3", "weird_landing"), store, emits) == 1

    cols = _table_cols(engine, "weird_landing")
    # A B / A-B 同 mangle → a_b / a_b_2；select 保留字成列；task_id 字段避开系统列
    assert {"a_b", "a_b_2", "select", "task_id_2"} <= cols

    with engine.connect() as conn:
        tbl = sa.Table("weird_landing", sa.MetaData(), autoload_with=engine)
        row = conn.execute(tbl.select()).first()
    # 抽取值各归其列
    assert row.a_b == "x"
    assert row.a_b_2 == "y"
    assert row.select == "z"
    assert row.task_id_2 == "EVIL"
    # 系统 task_id 仍是任务 id，未被抽取值污染
    assert row.task_id == "t3"


def test_db_field_writeback_uses_live_connection(monkeypatch, tmp_path):
    """关联回写此前误用主落库已关闭的 conn → 每次被吞成 WARN；修复后 extract_id 真正写回源表。"""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'wb.db'}")
    _patch_connector(monkeypatch, engine)
    with engine.begin() as c:
        c.execute(sa.text("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT)"))
        c.execute(sa.text("INSERT INTO people (id, name) VALUES (1, '张三')"))

    store = _FakeStore({
        "t9": [_mk_result("r1", "db:people:id:1", {"name": "张三"})],
    })
    emits: list[str] = []
    task = types.SimpleNamespace(
        id="t9",
        config_id=None,
        source={"type": "db_field", "table_name": "people", "pk_field": "id"},
        exec_settings={"target_table": "extract_people", "conflict_strategy": "append"},
    )
    assert _run_save(task, store, emits) == 1

    assert "extract_id" in _table_cols(engine, "people")
    with engine.connect() as conn:
        val = conn.execute(sa.text("SELECT extract_id FROM people WHERE id = 1")).scalar()
    assert val == "t9"
    assert any("关联回写完成" in m for m in emits)


def test_field_column_map_stable_and_reserved():
    """helper 行为：稳定、避系统列、同列去重、空名兜底。"""
    m = _field_column_map(["id", "task_id", "A B", "A-B", "", "name"])
    assert m["id"] == "id_2"
    assert m["task_id"] == "task_id_2"
    assert m["A B"] == "a_b"
    assert m["A-B"] == "a_b_2"
    assert m[""] == "col"
    assert m["name"] == "name"
    # 相同入参两次调用结果一致（确定性，后缀不随调用漂移）
    assert _field_column_map(["id", "task_id", "A B", "A-B", "", "name"]) == m
