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
    """④-3b：add_record 即时写 DB（零丢失），flush_all_cost_stores 为兼容占位。"""
    from octoever.models.cost import CostRecord as CostRecordRow
    from octoever.models.base import get_meta_session

    store = get_cost_store("default")
    store.add_record(CostRecord(id="p1", model_id="m1", cost=2.0))

    # 记录立即落库（不再依赖刷盘窗口）
    session = get_meta_session()
    try:
        rows = session.query(CostRecordRow).filter(
            CostRecordRow.tenant_id == "default",
            CostRecordRow.record_type == "extraction",
        ).all()
        assert [r.id for r in rows] == ["p1"]
        assert rows[0].cost == 2.0
    finally:
        session.close()

    # 兼容占位调用不抛错
    flush_all_cost_stores()


def test_flush_all_cost_stores_nl2sql(cost_env):
    """④-3b：NL2SQL 记录即时写 DB（record_type='nl2sql'），与提取记录同表隔离。"""
    from octoever.cost.store import _get_nl2sql_store
    from octoever.models.cost import CostRecord as CostRecordRow
    from octoever.models.base import get_meta_session

    nl = _get_nl2sql_store("default")
    nl.add(CostRecord(id="n1", model_id="m2", cost=0.5))

    session = get_meta_session()
    try:
        rows = session.query(CostRecordRow).filter(
            CostRecordRow.tenant_id == "default",
            CostRecordRow.record_type == "nl2sql",
        ).all()
        assert [r.id for r in rows] == ["n1"]
    finally:
        session.close()

    flush_all_cost_stores()


def test_flush_interval_config_default(cost_env):
    """cost_flush_interval_seconds 默认 5s（收窄窗口），且为正数。"""
    from octoever.config import settings
    assert settings.cost_flush_interval_seconds == 5
    assert settings.cost_flush_interval_seconds > 0


# ═══ ④-3b：切 MySQL/DB 后端 ═══

def test_backfill_json_to_db_once(cost_env):
    """历史 JSON 一次性回填 DB；重复加载不重复回填（DB 有数据即跳过）。"""
    from octoever.models.cost import CostModel as CostModelRow
    from octoever.models.cost import CostRecord as CostRecordRow
    from octoever.models.base import get_meta_session

    base = cost_env / "data" / "default"
    base.mkdir(parents=True)
    m = CostModel(identifier="deepseek-chat", name="DeepSeek", provider="deepseek",
                  input_price=1.0, output_price=2.0)
    base.joinpath("cost_models.json").write_text(
        json.dumps([m.__dict__], ensure_ascii=False), encoding="utf-8")
    r = CostRecord(id="r1", model_id="deepseek-chat", model_name="DeepSeek", cost=0.5,
                   created_at="2026-08-01 00:00:00")
    base.joinpath("cost_records.json").write_text(
        json.dumps([r.__dict__], ensure_ascii=False), encoding="utf-8")

    store = get_cost_store("default")
    assert [x.identifier for x in store.list_models()] == ["deepseek-chat"]
    assert [x.id for x in store.get_all_records()] == ["r1"]

    # DB 中已有数据 → 再次加载不再回填（幂等）
    store2 = get_cost_store("default")
    assert [x.identifier for x in store2.list_models()] == ["deepseek-chat"]

    session = get_meta_session()
    try:
        assert session.query(CostModelRow).filter_by(tenant_id="default").count() == 1
        assert session.query(CostRecordRow).filter_by(tenant_id="default").count() == 1
    finally:
        session.close()


def test_model_crud_roundtrip(cost_env):
    """DB 后端 create → list/get → update → delete 全链路。"""
    store = get_cost_store("default")
    m = CostModel(identifier="glm-4", name="GLM-4", provider="internal",
                  pricing_mode="request", request_price=0.1, sort_order=1)
    store.create_model(m)

    assert store.identifier_exists("glm-4")
    got = store.get_model("glm-4")
    assert got is not None and got.name == "GLM-4" and got.request_price == 0.1

    upd = store.update_model("glm-4", {"name": "GLM-4 Plus", "request_price": 0.2})
    assert upd is not None and upd.name == "GLM-4 Plus" and upd.request_price == 0.2
    assert store.get_model("glm-4").request_price == 0.2

    # update_model 不覆盖运行期统计
    store.update_runtime_stats("glm-4", month_cost=12.5, budget_usage_pct=25.0)
    after = store.get_model("glm-4")
    assert after.month_cost == 12.5 and after.budget_usage_pct == 25.0
    store.update_model("glm-4", {"name": "GLM-4 X"})
    assert store.get_model("glm-4").month_cost == 12.5  # 保持

    assert store.delete_model("glm-4") is True
    assert not store.identifier_exists("glm-4")
    assert store.delete_model("glm-4") is False


def test_tenant_scoped_records(cost_env):
    """不同租户 cost_records 互不串扰（record_type + tenant_id 双隔离）。"""
    store_a = get_cost_store("tenant-a")
    store_b = get_cost_store("tenant-b")
    store_a.add_record(CostRecord(id="a1", model_id="m1", cost=1.0))
    store_b.add_record(CostRecord(id="b1", model_id="m1", cost=2.0))

    assert [r.id for r in store_a.get_all_records()] == ["a1"]
    assert [r.id for r in store_b.get_all_records()] == ["b1"]


def test_nl2sql_and_extraction_same_table_isolated(cost_env):
    """提取成本与 NL2SQL 成本同表不同 record_type，读侧各自隔离。"""
    from octoever.cost.store import _get_nl2sql_store

    store = get_cost_store("default")
    nl = _get_nl2sql_store("default")
    store.add_record(CostRecord(id="ext1", model_id="m1", cost=1.0))
    nl.add(CostRecord(id="nl1", model_id="m2", cost=2.0))

    assert [r.id for r in store.get_all_records()] == ["ext1"]
    assert [r.id for r in nl.get_records(days=365)] == ["nl1"]
