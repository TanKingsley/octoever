"""admin readiness（B2 出厂配置引导）——检查项回归。

就绪度检查是纯函数式（不碰真 DB）：渠道库/租户列表用假替身打桩，alertmanager 探针指向
临时路径。覆盖三缺口各自命中与消解分支。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from octoever.admin import readiness
from octoever.config import settings


def _channel(type_: str, enabled: bool, config: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(type=type_, enabled=enabled, config=config or {})


class _Chans:
    def __init__(self, channels):
        self._c = channels

    def list_channels(self):
        return list(self._c)


def _no_tenant_store():
    return SimpleNamespace(list_all=list)


@pytest.fixture
def _stub(monkeypatch):
    """默认打桩：无租户、无渠道、无 stdio 服务、alertmanager 不存在 → 只剩 backup 项可变。

    🔴 stdio 那一项也必须打桩：它读的是平台设置库（`config_store.load_config`），
    不打桩的话这些"纯函数式"用例会去连真库 —— 库里有 stdio 服务时当场多出一项，
    用例红了却与本意无关。
    """
    monkeypatch.setattr(readiness, "get_tenant_store", _no_tenant_store)
    monkeypatch.setattr(readiness, "get_alert_store",
                        lambda tenant_id: _Chans([]))
    monkeypatch.setattr(readiness, "_alertmanager_path",
                        lambda: Path("/nonexistent-deploy-dir/alertmanager.yml"))
    monkeypatch.setattr(readiness, "_enabled_stdio_servers", list)
    # 🔴 `backup_drill`（P0-3 那一批加的）读的是 `backup/.last_drill` 这个**工作区状态**
    # ⇒ 不打桩的话「全绿」用例在任何没跑过恢复演练的机器 / CI 上都红，而红的原因与本意无关。
    monkeypatch.setattr(readiness, "_drill_overdue", lambda days=35: False)


def _run_items(_stub):
    return readiness.readiness_items()


def _keys(items):
    return {i["key"] for i in items}


# ── backup ──

def test_backup_disabled_is_gap(_stub, monkeypatch):
    monkeypatch.setattr(settings, "backup_enabled", False)
    assert "backup" in _keys(_run_items(_stub))


def test_backup_enabled_no_gap(_stub, monkeypatch):
    monkeypatch.setattr(settings, "backup_enabled", True)
    assert "backup" not in _keys(_run_items(_stub))


# ── alert_channels ──

def test_all_channels_empty_is_gap(_stub):
    assert "alert_channels" in _keys(_run_items(_stub))


def test_single_tenant_usable_wecom_clears_gap(_stub, monkeypatch):
    t = SimpleNamespace(id="default")
    monkeypatch.setattr(readiness, "get_tenant_store",
                        lambda: SimpleNamespace(list_all=lambda: [t]))
    monkeypatch.setattr(readiness, "get_alert_store",
                        lambda tenant_id: _Chans([_channel("wecom", True, {"webhook_url": "https://qy"})]))
    assert "alert_channels" not in _keys(_run_items(_stub))


def test_smtp_env_synced_email_clears_gap(_stub, monkeypatch):
    t = SimpleNamespace(id="default")
    monkeypatch.setattr(readiness, "get_tenant_store",
                        lambda: SimpleNamespace(list_all=lambda: [t]))
    # email 渠道由 SMTP env 自动同步 smtp_host（即便 enabled 由用户开）
    monkeypatch.setattr(readiness, "get_alert_store",
                        lambda tenant_id: _Chans([_channel("email", True, {"smtp_host": "smtp.ex.com"})]))
    assert "alert_channels" not in _keys(_run_items(_stub))


def test_enabled_but_unconfigured_channel_still_gap(_stub, monkeypatch):
    t = SimpleNamespace(id="default")
    monkeypatch.setattr(readiness, "get_tenant_store",
                        lambda: SimpleNamespace(list_all=lambda: [t]))
    # enabled=True 但没填 webhook_url → senders 发不出，仍算缺口
    monkeypatch.setattr(readiness, "get_alert_store",
                        lambda tenant_id: _Chans([_channel("wecom", True)]))
    assert "alert_channels" in _keys(_run_items(_stub))


def test_tenant_store_failure_falls_back_default_and_no_crash(_stub, monkeypatch):
    def boom():
        raise RuntimeError("tenant store down")
    monkeypatch.setattr(readiness, "get_tenant_store", boom)
    # 不应抛异常；alert_store 打桩仍空 → 报渠道缺口
    assert "alert_channels" in _keys(_run_items(_stub))


# ── alertmanager 占位 ──

def test_alertmanager_placeholder_is_gap(_stub, monkeypatch, tmp_path):
    p = tmp_path / "alertmanager.yml"
    p.write_text("receiver: webhook\n  url: \"<团队企微/飞书聚合 webhook 地址>\"\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "_alertmanager_path", lambda: p)
    assert "alertmanager_receiver" in _keys(_run_items(_stub))


def test_alertmanager_clean_no_gap(_stub, monkeypatch, tmp_path):
    p = tmp_path / "alertmanager.yml"
    p.write_text("receiver: webhook\n  url: \"https://qyapi.weixin.qq.com/real\"\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "_alertmanager_path", lambda: p)
    assert "alertmanager_receiver" not in _keys(_run_items(_stub))


def test_alertmanager_file_missing_no_gap(_stub):
    assert "alertmanager_receiver" not in _keys(_run_items(_stub))


# ── stdio 出站缺口（P1-11）──
#
# 判据只有一条："存在已启用的 stdio 服务" ⇒ 报。⛔ 不要改成"总闸开就报"：
# 出厂默认就是开的，无条件报 = 横幅永远亮着 = 装饰。

def test_stdio_egress_reported_when_enabled_stdio_server_exists(_stub, monkeypatch):
    monkeypatch.setattr(settings, "mcp_ext_stdio_enabled", True)
    monkeypatch.setattr(readiness, "_enabled_stdio_servers", lambda: ["legal_fetch"])
    item = readiness._check_stdio_egress()
    assert item is not None
    assert item["key"] == "stdio_egress_gap"
    assert item["level"] == "warn"
    assert "legal_fetch" in item["detail"]


def test_stdio_egress_not_reported_without_stdio_servers(_stub, monkeypatch):
    """只有 http 服务 / 一个都没配 ⇒ 不报（总闸开着不等于有风险对象）。"""
    monkeypatch.setattr(settings, "mcp_ext_stdio_enabled", True)
    assert readiness._check_stdio_egress() is None


def test_stdio_egress_off_when_total_gate_off(_stub, monkeypatch):
    """总闸关 ⇒ 即使库里有条目也不报（`_norm_server` 那时也已把它们丢掉了）。"""
    monkeypatch.setattr(settings, "mcp_ext_stdio_enabled", False)
    monkeypatch.setattr(readiness, "_enabled_stdio_servers", lambda: ["legal_fetch"])
    assert readiness._check_stdio_egress() is None


def test_stdio_egress_read_failure_is_not_a_gap(_stub, monkeypatch):
    """配置读不出来 ⇒ 不误报（与其余检查同一条纪律，也别让就绪度 500）。"""
    def boom():
        raise RuntimeError("meta db down")
    monkeypatch.setattr(settings, "mcp_ext_stdio_enabled", True)
    monkeypatch.setattr(readiness, "_enabled_stdio_servers", boom)
    assert readiness._check_stdio_egress() is None


def test_readiness_items_includes_stdio_gap(_stub, monkeypatch):
    """🔴 接线判据：光有 `_check_stdio_egress` 不够 —— 没进 `readiness_items`
    的检查**永远不会出现在横幅上**（这正是"列加了 ≠ 接线了"）。"""
    monkeypatch.setattr(settings, "mcp_ext_stdio_enabled", True)
    monkeypatch.setattr(readiness, "_enabled_stdio_servers", lambda: ["legal_fetch"])
    assert "stdio_egress_gap" in _keys(_run_items(_stub))


# ── 全绿 ──

def test_all_ready_returns_empty(_stub, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "backup_enabled", True)
    t = SimpleNamespace(id="default")
    monkeypatch.setattr(readiness, "get_tenant_store",
                        lambda: SimpleNamespace(list_all=lambda: [t]))
    monkeypatch.setattr(readiness, "get_alert_store",
                        lambda tenant_id: _Chans([_channel("webhook", True, {"url": "https://h"})]))
    p = tmp_path / "alertmanager.yml"
    p.write_text("url: \"https://real.webhook\"\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "_alertmanager_path", lambda: p)
    assert _run_items(_stub) == []
