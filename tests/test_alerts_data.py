"""测试 alerts/trigger 和数据脱敏的纯函数。"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch


# ============================================================================
# alerts/trigger — 纯函数
# ============================================================================

def _fake_task(**kw):
    task = MagicMock()
    task.id = kw.get("id", "task-001")
    task.name = kw.get("name", "测试任务")
    task.status = kw.get("status", "completed")
    task.success_count = kw.get("success_count", 10)
    task.failed_count = kw.get("failed_count", 0)
    task.total_count = kw.get("total_count", 10)
    task.config_id = kw.get("config_id", "cfg-001")
    task.progress_pct = kw.get("progress_pct", 100)
    task.total_duration_ms = kw.get("total_duration_ms", 5000)
    task.avg_duration_ms = kw.get("avg_duration_ms", 500)
    return task


def _fake_rule(**kw):
    rule = MagicMock()
    rule.id = kw.get("id", "rule-001")
    rule.name = kw.get("name", "测试规则")
    rule.enabled = kw.get("enabled", True)
    rule.scope_type = kw.get("scope_type", "all")
    rule.scope_config = kw.get("scope_config", {})
    rule.trigger_type = kw.get("trigger_type", "task_status")
    rule.trigger_config = kw.get("trigger_config", {"status": "failed"})
    rule.conditions = kw.get("conditions", [])
    rule.condition_groups = kw.get("condition_groups", [])
    rule.channels = kw.get("channels", [])
    rule.notification_template = kw.get("notification_template", "")
    rule.suppress_interval = kw.get("suppress_interval", 0)
    rule.max_notifications = kw.get("max_notifications", 3)
    rule.escalate_threshold = kw.get("escalate_threshold", 0)
    return rule


# ---------------------------------------------------------------------------
# _compare
# ---------------------------------------------------------------------------

def test_compare():
    from octoever.alerts.trigger import _compare
    assert _compare(10, ">", 5) is True
    assert _compare(5, ">", 10) is False
    assert _compare(10, ">=", 10) is True
    assert _compare(5, "<", 10) is True
    assert _compare(10, "<=", 10) is True
    assert _compare(10, "!=", 5) is False  # unknown op


# ---------------------------------------------------------------------------
# _fmt_duration
# ---------------------------------------------------------------------------

def test_fmt_duration():
    from octoever.alerts.trigger import _fmt_duration
    assert "min" in _fmt_duration(120000)
    assert "s" in _fmt_duration(5000)
    assert "ms" in _fmt_duration(500)


# ---------------------------------------------------------------------------
# _match_scope
# ---------------------------------------------------------------------------

def test_match_scope_all():
    from octoever.alerts.trigger import _match_scope
    rule = _fake_rule(scope_type="all")
    assert _match_scope(rule, _fake_task()) is True


def test_match_scope_config_match():
    from octoever.alerts.trigger import _match_scope
    rule = _fake_rule(
        scope_type="config",
        scope_config={"config_ids": ["cfg-001", "cfg-002"]},
    )
    assert _match_scope(rule, _fake_task(config_id="cfg-001")) is True
    assert _match_scope(rule, _fake_task(config_id="cfg-999")) is False


def test_match_scope_tag():
    from octoever.alerts.trigger import _match_scope
    rule = _fake_rule(scope_type="tag")
    assert _match_scope(rule, _fake_task()) is True  # always for now


# ---------------------------------------------------------------------------
# _match_single_cond
# ---------------------------------------------------------------------------

def test_match_task_status_exact():
    from octoever.alerts.trigger import _match_single_cond
    cond = {"type": "task_status", "status": "failed"}
    task = _fake_task(status="failed")
    assert _match_single_cond(cond, task) is True
    assert _match_single_cond(cond, _fake_task(status="completed")) is False


def test_match_task_status_with_threshold():
    from octoever.alerts.trigger import _match_single_cond
    cond = {"type": "task_status", "status": "failed", "operator": ">", "threshold": "50"}
    # 虽然 status 是 completed，但阈值检查只看比例
    task = _fake_task(status="completed", failed_count=6, total_count=10)
    assert _match_single_cond(cond, task) is True  # 60% > 50
    task2 = _fake_task(status="completed", failed_count=3, total_count=10)
    assert _match_single_cond(cond, task2) is False


def test_match_metric():
    from octoever.alerts.trigger import _match_single_cond
    # _get_metric_value 默认返回秒，2000ms → 2s
    cond = {"type": "metric", "metric": "response_time", "operator": ">", "threshold": "1", "unit": "s"}
    task = _fake_task(avg_duration_ms=2000)
    assert _match_single_cond(cond, task) is True  # 2s > 1s
    task2 = _fake_task(avg_duration_ms=500)
    assert _match_single_cond(cond, task2) is False  # 0.5s ≯ 1s


def test_match_quality():
    from octoever.alerts.trigger import _match_single_cond
    with patch("octoever.alerts.trigger._get_quality_value", return_value=50.0):
        cond = {"type": "quality", "operator": "<", "threshold": "80"}
        assert _match_single_cond(cond, _fake_task()) is True


def test_match_resource():
    from octoever.alerts.trigger import _match_single_cond
    with patch("octoever.alerts.trigger._get_resource_value", return_value=2000000):
        cond = {"type": "resource", "operator": ">", "threshold": "1000000"}
        assert _match_single_cond(cond, _fake_task()) is True


# ---------------------------------------------------------------------------
# _match_condition
# ---------------------------------------------------------------------------

def test_match_condition_groups_and_or():
    from octoever.alerts.trigger import _match_condition
    # 组内 AND：两组条件都满足 → OR 为 True
    rule = _fake_rule(condition_groups=[
        [{"type": "task_status", "status": "completed"},
         {"type": "metric", "metric": "response_time", "operator": "<", "threshold": "2000"}],
        [{"type": "task_status", "status": "failed"}],
    ])
    # 第一组满足（completed + avg < 2000）
    task = _fake_task(status="completed", avg_duration_ms=500)
    assert _match_condition(rule, task) is True

    # 两组都不满足
    task2 = _fake_task(status="running", avg_duration_ms=99999)
    assert _match_condition(rule, task2) is False


def test_match_condition_legacy_linear():
    from octoever.alerts.trigger import _match_condition
    rule = _fake_rule(conditions=[
        {"type": "task_status", "status": "completed", "logic": "or"},
        {"type": "task_status", "status": "failed", "logic": "or"},
    ])
    task = _fake_task(status="completed")
    assert _match_condition(rule, task) is True
    task2 = _fake_task(status="running")
    assert _match_condition(rule, task2) is False


# ---------------------------------------------------------------------------
# _build_message
# ---------------------------------------------------------------------------

def test_build_message_default():
    from octoever.alerts.trigger import _build_message
    task = _fake_task(name="数据提取", status="completed")
    rule = _fake_rule(notification_template="")
    msg = _build_message(rule, task)
    assert "数据提取" in msg
    assert "已完成" in msg


def test_build_message_template():
    from octoever.alerts.trigger import _build_message
    task = _fake_task(name="提取任务", status="failed",
                      success_count=5, failed_count=3, total_count=8)
    rule = _fake_rule(
        notification_template="任务{{taskName}}: 成功{{successCount}} 失败{{failedCount}}"
    )
    msg = _build_message(rule, task)
    assert "提取任务" in msg
    assert "成功5" in msg
    assert "失败3" in msg


# ============================================================================
# data_masking — 纯函数
# ============================================================================

def test_mask_phone():
    from octoever.utils.data_masking import MASK_RULES
    phone_rule = [r for r in MASK_RULES if r[0] == "手机号"][0]
    fn = phone_rule[3]
    assert fn("13812345678") == "138****5678"


def test_mask_idcard():
    from octoever.utils.data_masking import MASK_RULES
    rule = [r for r in MASK_RULES if r[0] == "身份证"][0]
    fn = rule[3]
    assert fn("110101199001011234") == "110101********1234"


def test_mask_email():
    from octoever.utils.data_masking import MASK_RULES
    rule = [r for r in MASK_RULES if r[0] == "邮箱"][0]
    fn = rule[3]
    assert fn("test@example.com") == "t****@example.com"


def test_mask_bankcard():
    from octoever.utils.data_masking import MASK_RULES
    rule = [r for r in MASK_RULES if r[0] == "银行卡"][0]
    fn = rule[3]
    assert fn("6222021234567890") == "6222********7890"


def test_mask_name():
    from octoever.utils.data_masking import MASK_RULES
    rule = [r for r in MASK_RULES if r[0] == "姓名"][0]
    fn = rule[3]
    assert fn("张三") == "张*"
    assert fn("张三丰") == "张*丰"


def test_mask_address():
    from octoever.utils.data_masking import MASK_RULES
    rule = [r for r in MASK_RULES if r[0] == "地址"][0]
    fn = rule[3]
    assert fn("北京市朝阳区") == "北京市****"


def test_auto_detect_by_column_name():
    from octoever.utils.data_masking import DataMasker
    masker = DataMasker()
    detected = masker.auto_detect(
        ["id", "手机号码", "email_addr", "姓名"],
        [
            [1, "13800000000", "test@x.com", "张三"],
            [2, "13900000000", "b@x.com", "李四"],
        ],
    )
    assert "手机号码" in detected and detected["手机号码"] == "手机号"
    assert "email_addr" in detected and detected["email_addr"] == "邮箱"
    assert "姓名" in detected and detected["姓名"] == "姓名"


def test_auto_detect_by_value():
    from octoever.utils.data_masking import DataMasker
    masker = DataMasker()
    # 需要 >=3 行才能触发值检测（防止小样本误判）
    detected = masker.auto_detect(
        ["col_a", "col_b"],
        [
            ["测试", "13812345678"],
            ["数据", "13987654321"],
            ["样本", "13700001111"],
        ],
    )
    assert detected.get("col_b") == "手机号"


def test_apply_mask():
    from octoever.utils.data_masking import DataMasker
    masker = DataMasker()
    columns = ["姓名", "手机"]
    rows = [["张三", "13812345678"], ["李四", "13987654321"]]
    masked = masker.apply(columns, rows)
    assert masked[0][0] == "张*"
    assert masked[0][1] == "138****5678"
