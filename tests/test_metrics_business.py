"""
业务观测指标冒烟 —— metrics_business.py 计数器 + 派生比率 Collector。

覆盖：四组计数器按来源/结果分桶自增；Collector 按滑窗从计数器累计值算
缓存命中率 / 修复率 / 假阳率；REGISTRY 端到端可收集。依赖 prometheus_client，
缺失时整模块降级 no-op（本测试直接断言模块内对象为 None 即跳过）。
"""

import pytest

import octoever.metrics_business as mb

pytestmark = pytest.mark.skipif(
    mb._CACHE_LOOKUPS is None, reason="prometheus_client 未安装，业务指标降级 no-op"
)


def _sample(metrics, name: str, tenant: str):
    """从 collect() 结果中取指定租户的样本。"""
    for m in metrics:
        if m.name != name:
            continue
        for s in m.samples:
            if (getattr(s, "labels", None) or {}).get("tenant_id") == tenant:
                return s
    return None


def test_counters_inc_by_source():
    t = "bm_count"
    mb.cache_lookup(t, "hit_direct")
    mb.cache_lookup(t, "hit_direct")
    mb.cache_lookup(t, "miss")
    mb.validation(t, "pass")
    mb.validation(t, "fail")
    mb.repair(t, "rule")
    mb.repair(t, "llm")
    mb.execution(t, "ok")
    mb.execution(t, "error")

    assert mb._CACHE_LOOKUPS.labels(t, "hit_direct")._value.get() == 2
    assert mb._CACHE_LOOKUPS.labels(t, "miss")._value.get() == 1
    assert mb._VALIDATIONS.labels(t, "pass")._value.get() == 1
    assert mb._VALIDATIONS.labels(t, "fail")._value.get() == 1
    assert mb._REPAIRS.labels(t, "rule")._value.get() == 1
    assert mb._REPAIRS.labels(t, "llm")._value.get() == 1
    assert mb._EXECUTIONS.labels(t, "ok")._value.get() == 1
    assert mb._EXECUTIONS.labels(t, "error")._value.get() == 1


def test_rate_collector_sliding_window(monkeypatch):
    """滑窗比率：帧间增量 / 帧间窗口内增量，且旧帧滑出窗口后比率按新窗口重算。"""
    t = "bm_rate"
    fake_time = [1000.0]
    monkeypatch.setattr(mb.time, "time", lambda: fake_time[0])
    col = mb._BusinessRateCollector(window_seconds=1000)

    # 帧 0（t=1000）：全零 → 只有一帧，无比率
    assert list(col.collect()) == []

    # 帧 1（t=1100）：2 hit + 1 miss → cache_total=3 hit=2；1 pass 1 rule+1 llm → 修复=2
    # ok=1 error=1 → exec_total=2 err=1
    mb.cache_lookup(t, "hit_direct")
    mb.cache_lookup(t, "hit_substituted")
    mb.cache_lookup(t, "miss")
    mb.validation(t, "pass")
    mb.repair(t, "rule")
    mb.repair(t, "llm")
    mb.execution(t, "ok")
    mb.execution(t, "error")
    fake_time[0] = 1100.0
    m1 = list(col.collect())
    assert _sample(m1, "nl2sql_cache_hit_rate", t).value == pytest.approx(2 / 3)
    assert _sample(m1, "nl2sql_repair_rate", t).value == pytest.approx(2.0)
    assert _sample(m1, "nl2sql_false_positive_rate", t).value == pytest.approx(0.5)

    # 帧 2（t=1200）：再 +1 miss → cache_total=4 hit=2；窗口内旧帧仍为 1000，增量跨 200s
    mb.cache_lookup(t, "miss")
    fake_time[0] = 1200.0
    m2 = list(col.collect())
    assert _sample(m2, "nl2sql_cache_hit_rate", t).value == pytest.approx(0.5)
    assert _sample(m2, "nl2sql_false_positive_rate", t).value == pytest.approx(0.5)

    # 帧 3（t=2200，>1000s 后）：旧帧全部滑出窗口 → 单帧无比率；再 +1 error 后
    # 帧 4（t=2300）仅反映 2200~2300 的增量（error 1 → fp=1.0）
    fake_time[0] = 2200.0
    assert list(col.collect()) == []  # 窗口清空后单帧，无比率
    mb.execution(t, "error")
    fake_time[0] = 2300.0
    m4 = list(col.collect())
    assert _sample(m4, "nl2sql_cache_hit_rate", t) is None  # 窗口内无缓存查询
    assert _sample(m4, "nl2sql_false_positive_rate", t).value == pytest.approx(1.0)


def test_registry_exposes_metrics():
    """REGISTRY 端到端可收集：计数器 family 出现且带租户标签样本。"""
    t = "bm_reg"
    mb.validation(t, "fail")
    # 计数器 family 暴露基础名（不带 _total 后缀）；派生比率 Gauge 用原名
    names = {m.name for m in mb.REGISTRY.collect()}
    assert "nl2sql_cache_lookups" in names
    assert "nl2sql_validation" in names
    assert "nl2sql_sql_repairs" in names
    assert "nl2sql_executions" in names
    assert "nl2sql_cache_hit_rate" in names
