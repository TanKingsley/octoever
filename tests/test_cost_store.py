"""成本存储 ④-3a 定向冒烟：脏 JSON 按行跳过 + 优雅关闭刷盘。

不跑全量 pytest；本文件只测 ④-3a 改动的两个行为：
- _ensure_loaded / _Nl2sqlCostStore._load：单条脏数据只跳该行并告警，不整文件丢弃
- flush_all_cost_stores：关闭前把内存中未刷盘记录全部落盘
"""

from __future__ import annotations

import asyncio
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
    _mod._record_stores.clear()
    yield tmp_path
    _mod._stores.clear()
    _mod._nl2sql_stores.clear()
    _mod._record_stores.clear()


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
    """提取成本与 NL2SQL 成本同表不同 record_type，读侧各自隔离。

    ⚠️ v0.97 起 `get_all_records()` **刻意不再隔离**（它是预算巡检的唯一数据源，
    过滤掉任何一类那个模块就永远不计入预算）—— 隔离改由 `get_records()` 承担。
    """
    from octoever.cost.store import _get_nl2sql_store

    store = get_cost_store("default")
    nl = _get_nl2sql_store("default")
    store.add_record(CostRecord(id="ext1", model_id="m1", cost=1.0))
    nl.add(CostRecord(id="nl1", model_id="m2", cost=2.0))

    # 显式指定 record_type 即按模块隔离
    assert [r.id for r in store.get_records(days=365, record_type="extraction")] == ["ext1"]
    assert [r.id for r in store.get_records(days=365, record_type="nl2sql")] == ["nl1"]
    # 通用 store 天生只认自己那一类
    assert [r.id for r in nl.get_records(days=365)] == ["nl1"]
    # 不指定 = 全部模块（成本页明细表口径，也是 NL2SQL 不再漏报的原因）
    assert sorted(r.id for r in store.get_records(days=365)) == ["ext1", "nl1"]

    # 🔴 预算口径：get_all_records 必须两类都在（决策 2「一个模型一个预算池」的唯一防线）
    assert sorted(r.id for r in store.get_all_records()) == ["ext1", "nl1"]


# ═══ v0.97：record_type 升为一等维度 ═══

def test_third_record_type_is_isolated_and_generic(cost_env):
    """第三个类型（crawl）零成本接入：同表隔离、可读可写，且不必抄 store。"""
    from octoever.cost.store import RECORD_TYPE_CRAWL, _get_record_store

    ext = get_cost_store("default")
    crawl = _get_record_store(RECORD_TYPE_CRAWL, "default")
    ext.add_record(CostRecord(id="e1", model_id="m1", cost=1.0))
    crawl.add_record(CostRecord(id="c1", model_id="m1", cost=3.0))

    assert [r.id for r in crawl.get_records(days=365)] == ["c1"]          # 通用 store 自隔离
    assert [r.id for r in ext.get_records(days=365, record_type="crawl")] == ["c1"]  # 主 store 可按模块筛
    # 同一租户同一类型复用同一个实例（注册表记忆化）
    assert _get_record_store(RECORD_TYPE_CRAWL, "default") is crawl
    # 三个类型全在预算池里
    assert sorted(r.id for r in ext.get_all_records()) == ["c1", "e1"]


def test_get_stats_per_module_and_legacy_keys(cost_env):
    """per_module 按 record_type 分桶；且原有键一个都不能少。"""
    from octoever.cost.store import _get_record_store

    store = get_cost_store("default")
    store.add_record(CostRecord(id="e1", model_id="m1", model_name="M1", cost=1.0,
                                input_tokens=10, output_tokens=5))
    _get_record_store("nl2sql", "default").add_record(
        CostRecord(id="n1", model_id="m2", model_name="M2", cost=2.0,
                   input_tokens=20, output_tokens=7))

    st = store.get_stats(days=365)

    # 原有键保持不动（SettingsCost.vue 直读）
    for k in ("total_cost", "total_calls", "today_calls", "alert_count", "per_model"):
        assert k in st, f"原有键 {k} 丢了"
    # per_module 六类齐全（crawl / agent / agent_memory / investigation 未写入 → 零桶）。
    # 🔴 这里写**字面量**而不是 `set(RECORD_TYPES)`：per_module 本身就是从
    # RECORD_TYPES 派生的，用派生量断言等于同义反复。字面量的作用是
    # 「新增模块时必须有人来看一眼这个测试」—— 它就是模块登记的哨兵
    # （与 test_module_routes_coverage.py 的 n>=5 是同一族手法）。
    # 🆕 v0.161 加了 `agent_memory`（长期记忆抽取，独立 record_type —— 它不产生
    # 任何用户可见的产物，混进 `agent` 就再也分不开了，见 `cost/store.py`）。
    assert set(st["per_module"]) == {
        "extraction", "nl2sql", "crawl", "agent", "agent_memory",
        "investigation"}
    assert st["per_module"]["crawl"]["cost"] == 0.0
    assert st["per_module"]["agent"]["cost"] == 0.0
    assert st["per_module"]["extraction"]["cost"] == 1.0
    assert st["per_module"]["nl2sql"]["cost"] == 2.0
    assert st["per_module"]["nl2sql"]["calls"] == 1
    assert st["per_module"]["nl2sql"]["input_tokens"] == 20
    assert st["record_type_labels"]["nl2sql"] == "数据问答"


def test_get_stats_counts_nl2sql_in_totals(cost_env):
    """🔴 漏报修复：NL2SQL 的花销必须计入总量（v0.97 前被静默过滤掉）。"""
    from octoever.cost.store import _get_record_store

    store = get_cost_store("default")
    store.add_record(CostRecord(id="e1", model_id="m1", cost=1.0))
    _get_record_store("nl2sql", "default").add_record(CostRecord(id="n1", model_id="m2", cost=2.0))

    st = store.get_stats(days=365)
    assert st["total_calls"] == 2
    assert st["total_cost"] == pytest.approx(3.0)


def test_record_extraction_cost_with_generic_type_actually_writes(cost_env):
    """🔴 回归：`record_extraction_cost` 换类型后仍要真记账。

    它内部原本写的是 `store.list_models()` —— 换成通用 store（crawl 这类）后
    `_GenericRecordStore` **没有这个方法**，而函数体是裸 `except Exception: pass`，
    于是 AttributeError 被吞掉、表现为「成本静默不记账」。模型表是租户级的，
    必须从 `CostStore` 取。这条就是那个静默失败的哨兵。
    """
    from octoever.cost.store import _get_record_store, record_extraction_cost

    get_cost_store("default").create_model(
        CostModel(identifier="m-crawl", name="M", provider="internal",
                  pricing_mode="token", input_price=1.0, output_price=1.0))

    class _Resp:
        response_metadata = {"model_name": "m-crawl",
                             "token_usage": {"input_tokens": 1000, "output_tokens": 0}}

    asyncio.run(record_extraction_cost(_Resp(), label="t1", username="u1",
                                       record_type="crawl"))

    rows = _get_record_store("crawl", "default").get_records(days=365)
    assert [r.id for r in rows], "换 record_type 后成本没落库（AttributeError 被静默吞掉）"
    assert rows[0].cost == pytest.approx(0.001)


def test_generic_store_backfills_legacy_json(cost_env):
    """通用 store 仍按老文件名回填历史 JSON（nl2sql 文件名不许变）。"""
    from octoever.cost.store import _GenericRecordStore

    base = cost_env / "data" / "default"
    base.mkdir(parents=True)
    r = CostRecord(id="old1", model_id="m", cost=0.5, created_at="2026-08-01 00:00:00")
    base.joinpath("cost_records_nl2sql.json").write_text(
        json.dumps([r.__dict__], ensure_ascii=False), encoding="utf-8")

    store = _GenericRecordStore("default", "nl2sql")
    assert [x.id for x in store.get_records(days=365)] == ["old1"]
