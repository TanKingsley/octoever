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
    """默认打桩：无租户、无渠道、alertmanager 路径指向不存在 → 只剩 backup 项可变。"""
    monkeypatch.setattr(readiness, "get_tenant_store", _no_tenant_store)
    monkeypatch.setattr(readiness, "get_alert_store",
                        lambda tenant_id: _Chans([]))
    monkeypatch.setattr(readiness, "_alertmanager_path",
                        lambda: Path("/nonexistent-deploy-dir/alertmanager.yml"))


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
