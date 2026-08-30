"""成本存储 ④-3a 定向冒烟：脏 JSON 按行跳过 + 优雅关闭刷盘。

不跑全量 pytest；本文件只测 ④-3a 改动的两个行为：
- _ensure_loaded / _Nl2sqlCostStore._load：单条脏数据只跳该行并告警，不整文件丢弃
- flush_all_cost_stores：关闭前把内存中未刷盘记录全部落盘
"""

from __future__ import annotations

import json
import logging
import threading

import pytest

from octoever.cost.store import (
    CostModel,
    CostRecord,
    CostStore,
    _Nl2sqlCostStore,
    flush_all_cost_stores,
    get_cost_store,
)


@pytest.fixture
def cost_env(tmp_path, monkeypatch):
    """把 project_root 重定向到临时目录，并清空成本单例缓存。

    project_root 是只读 property（基于 __file__ 计算），用 property 对象整体
    替换类属性，避免测试写进真实的 data/default/cost_models.json。
    """
    import octoever.cost.store as _mod
    import octoever.config as _cfg

    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    # 清空模块级单例，避免跨测试污染
    _mod._stores.clear()
    _mod._nl2sql_stores.clear()
    yield tmp_path
    _mod._stores.clear()
    _mod._nl2sql_stores.clear()


def test_dirty_row_skipped_not_whole_file(cost_env, caplog):
    """记录文件里一条脏数据 → 只跳该行，其余正常载入。"""
    base = cost_env / "data" / "default"
    base.mkdir(parents=True)
    good = CostRecord(id="a", model_id="m1", model_name="M1", created_at="2026-08-01 00:00:00", cost=1.0)
    # 一条 schema 漂移脏行：旧版本写的字段当前 dataclass 不认 → cls(**e) 抛 TypeError
    dirty = {"id": "bad", "bogus_field": True}
    base.joinpath("cost_records.json").write_text(
        json.dumps([good.__dict__, dirty], ensure_ascii=False), encoding="utf-8")

    store = get_cost_store("default")
    with caplog.at_level(logging.WARNING, logger="octoever.cost.store"):
        records = store.get_records(days=365)

    # 好行在、坏行跳过、且告警明确提到行
    assert [r.id for r in records] == ["a"]
    assert any("脏行跳过" in r.message for r in caplog.records)


def test_corrupt_file_warns_whole_skip(cost_env, caplog):
    """整个文件不是合法 JSON → 整文件跳过并告警，不崩溃。"""
    base = cost_env / "data" / "default"
    base.mkdir(parents=True)
    base.joinpath("cost_models.json").write_text("{ 这不是 JSON !!!", encoding="utf-8")

    store = get_cost_store("default")
    with caplog.at_level(logging.WARNING, logger="octoever.cost.store"):
        assert store.list_models() == []
    assert any("JSON 解析失败" in r.message for r in caplog.records)


def test_models_dirty_row_skipped(cost_env, caplog):
    """模型文件单条缺 identifier → 只跳该行，好模型仍载入。"""
    base = cost_env / "data" / "default"
    base.mkdir(parents=True)
    good = CostModel(identifier="deepseek-chat", name="DeepSeek", provider="deepseek")
    dirty = {"identifier": "oops", "bogus_field": True}  # schema 漂移脏行
    base.joinpath("cost_models.json").write_text(
        json.dumps([good.__dict__, dirty], ensure_ascii=False), encoding="utf-8")

    store = get_cost_store("default")
    with caplog.at_level(logging.WARNING, logger="octoever.cost.store"):
        ids = [m.identifier for m in store.list_models()]

    assert ids == ["deepseek-chat"]
    assert any("脏行跳过" in r.message for r in caplog.records)


def test_nl2sql_dirty_row_skipped(cost_env, caplog):
    """NL2SQL 独立文件单条脏行 → 只跳该行。"""
    base = cost_env / "data" / "default"
    base.mkdir(parents=True)
    good = CostRecord(id="n1", model_id="m", created_at="2026-08-01 00:00:00")
    dirty = {"id": "n2", "bogus_field": True}  # schema 漂移脏行
    base.joinpath("cost_records_nl2sql.json").write_text(
        json.dumps([good.__dict__, dirty], ensure_ascii=False), encoding="utf-8")

    store = _Nl2sqlCostStore(tenant_id="default")
    with caplog.at_level(logging.WARNING, logger="octoever.cost.store"):
        recs = store.get_records(days=365)

    assert [r.id for r in recs] == ["n1"]
    assert any("脏行跳过" in r.message for r in caplog.records)


def test_flush_all_cost_stores_persists_pending(cost_env):
    """关闭前 flush_all_cost_stores：内存中未刷盘记录写入磁盘。"""
    base = cost_env / "data" / "default"
    store = get_cost_store("default")
    store.add_record(CostRecord(id="p1", model_id="m1", cost=2.0))
    # 尚未 flush，磁盘文件不存在
    assert not base.joinpath("cost_records.json").exists()

    flush_all_cost_stores()

    assert base.joinpath("cost_records.json").exists()
    loaded = json.loads(base.joinpath("cost_records.json").read_text())
    assert [r["id"] for r in loaded] == ["p1"]


def test_flush_all_cost_stores_nl2sql(cost_env):
    """flush_all_cost_stores 同时刷 NL2SQL 独立文件。"""
    from octoever.cost.store import _get_nl2sql_store

    base = cost_env / "data" / "default"
    nl = _get_nl2sql_store("default")
    nl.add(CostRecord(id="n1", model_id="m2", cost=0.5))
    assert not base.joinpath("cost_records_nl2sql.json").exists()

    flush_all_cost_stores()

    loaded = json.loads(base.joinpath("cost_records_nl2sql.json").read_text())
    assert [r["id"] for r in loaded] == ["n1"]


def test_flush_interval_config_default(cost_env):
    """cost_flush_interval_seconds 默认 5s（收窄窗口），且为正数。"""
    from octoever.config import settings
    assert settings.cost_flush_interval_seconds == 5
    assert settings.cost_flush_interval_seconds > 0
