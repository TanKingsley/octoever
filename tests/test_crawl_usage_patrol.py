"""配额/磁盘巡检测试 —— usage._data_bytes / _usage_patrol_once 阈值边界 + 按日去重 + 渠道。

依赖 conftest：meta 库重定向临时 SQLite（Base.create_all 建 platform_settings 表）；
- alert 单例缓存必须清（同 drift/quality/auto-pause 测试）；
- quota 用 settings monkeypatch（daily_pages 读 settings.crawl_quota_daily_pages）；
- 磁盘用 monkeypatch shutil.disk_usage 造假数据（真磁盘到不了 85% 预警线）。
"""

import asyncio
import pathlib
import shutil
import time as _time

import pytest

from octoever.config import settings
from octoever.crawl.runs_store import finish_run, start_run

TENANT = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
        session.commit()
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _reset_alert_store():
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture(autouse=True)
def _patrol_channels(monkeypatch):
    # 单渠道：send_alert_to_channels 每渠道记一条 history，1 渠道 = 1 次告警 1 条
    monkeypatch.setattr(settings, "crawl_patrol_channels", "webhook")


def _used(fetched: int) -> None:
    """造一条今日运行行，使 used_today = fetched。"""
    rid = start_run(TENANT, "cs_usage_test", "配额测试源", "manual")
    finish_run(rid, status="success", fetched=fetched, produced=fetched)


def _quota_hist():
    from octoever.alerts import get_alert_store
    return get_alert_store(TENANT).get_rule_history("crawl_quota_warn", days=3650, limit=10)


def _disk_hist():
    from octoever.alerts import get_alert_store
    return get_alert_store(TENANT).get_rule_history("crawl_disk_warn", days=3650, limit=10)


def _today_key(prefix: str, tenant: str = TENANT) -> str:
    """配额去重键：带租户。"""
    day = _time.strftime("%Y-%m-%d")
    return f"crawl_patrol:{prefix}:{tenant}:{day}"


def _disk_key() -> str:
    """磁盘去重键：平台级（不带租户，磁盘是共享资源）。"""
    return f"crawl_patrol:disk:{_time.strftime('%Y-%m-%d')}"


# ───────────────────────── usage._dir_bytes / _data_bytes ─────────────────────────
# project_root 是只读 property（pydantic 属性），无法 monkeypatch —— 直接测纯函数 _dir_bytes，
# _data_bytes 断言其等价于「project_root/data/{tenant} 的 _dir_bytes」（委托正确性）。

class TestDataBytes:
    def test_dir_bytes_missing_zero(self, tmp_path):
        from octoever.crawl.usage import _dir_bytes
        assert _dir_bytes(pathlib.Path(tmp_path) / "nope") == 0

    def test_dir_bytes_sums_nested(self, tmp_path):
        from octoever.crawl.usage import _dir_bytes
        d = pathlib.Path(tmp_path) / "data" / TENANT / "crawl_raw"
        d.mkdir(parents=True)
        (d / "a.html").write_bytes(b"hello")
        sub = d / "2026-08-30"
        sub.mkdir()
        (sub / "b.html").write_bytes(b"world" * 3)
        (pathlib.Path(tmp_path) / "data" / "other").mkdir(parents=True)
        (pathlib.Path(tmp_path) / "data" / "other" / "x").write_bytes(b"zzz")
        assert _dir_bytes(pathlib.Path(tmp_path) / "data" / TENANT) == 5 + 15

    def test_data_bytes_delegates_to_dir_bytes(self):
        from pathlib import Path
        from octoever.crawl.usage import _data_bytes, _dir_bytes
        assert _data_bytes(TENANT) == _dir_bytes(Path(settings.project_root) / "data" / TENANT)


# ───────────────────────── 配额巡检 ─────────────────────────

class TestQuotaPatrol:
    def test_below_threshold_no_alert(self, monkeypatch):
        from octoever.background import _usage_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(settings, "crawl_quota_daily_pages", 100)
        monkeypatch.setattr(settings, "crawl_quota_warn_pct", 80)
        _used(79)
        asyncio.run(_usage_patrol_once())
        assert _quota_hist() == []
        assert get_override(_today_key("quota")) is None

    def test_at_threshold_alerts(self, monkeypatch):
        from octoever.background import _usage_patrol_once
        monkeypatch.setattr(settings, "crawl_quota_daily_pages", 100)
        monkeypatch.setattr(settings, "crawl_quota_warn_pct", 80)
        _used(80)
        asyncio.run(_usage_patrol_once())
        hist = _quota_hist()
        assert len(hist) == 1
        assert hist[0].rule_id == "crawl_quota_warn"
        assert hist[0].rule_name == "抓取配额预警"

    def test_same_day_dedup_only_once(self, monkeypatch):
        """今日已发 → 第二轮不再发（去重键已写），历史只有 1 条。"""
        from octoever.background import _usage_patrol_once
        monkeypatch.setattr(settings, "crawl_quota_daily_pages", 100)
        monkeypatch.setattr(settings, "crawl_quota_warn_pct", 80)
        _used(80)
        asyncio.run(_usage_patrol_once())
        asyncio.run(_usage_patrol_once())
        assert len(_quota_hist()) == 1

    def test_quota_zero_unlimited_no_alert(self, monkeypatch):
        """配额 0=每日无限 → 已抓多页也不发配额告警。"""
        from octoever.background import _usage_patrol_once
        monkeypatch.setattr(settings, "crawl_quota_daily_pages", 0)
        _used(500)
        asyncio.run(_usage_patrol_once())
        assert _quota_hist() == []

    def test_no_channels_skip(self, monkeypatch):
        """渠道为空 → 不发告警也不写去重键（零噪音）。"""
        from octoever.background import _usage_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(settings, "crawl_patrol_channels", "")
        monkeypatch.setattr(settings, "crawl_quota_daily_pages", 100)
        monkeypatch.setattr(settings, "crawl_quota_warn_pct", 80)
        _used(80)
        asyncio.run(_usage_patrol_once())
        assert _quota_hist() == []
        assert get_override(_today_key("quota")) is None


# ───────────────────────── 磁盘巡检 ─────────────────────────

def _fake_disk_usage(used: int, total: int):
    from types import SimpleNamespace
    return SimpleNamespace(total=total, used=used, free=total - used)


class TestDiskPatrol:
    def test_below_threshold_no_alert(self, monkeypatch):
        from octoever.background import _usage_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(shutil, "disk_usage", lambda p: _fake_disk_usage(84, 100))
        monkeypatch.setattr(settings, "crawl_disk_warn_pct", 85)
        asyncio.run(_usage_patrol_once())
        assert _disk_hist() == []
        assert get_override(_disk_key()) is None

    def test_at_threshold_alerts_once(self, monkeypatch):
        """磁盘 85% 达预警线 → 告警；第二轮去重不发。"""
        from octoever.background import _usage_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(shutil, "disk_usage", lambda p: _fake_disk_usage(85, 100))
        monkeypatch.setattr(settings, "crawl_disk_warn_pct", 85)
        asyncio.run(_usage_patrol_once())
        asyncio.run(_usage_patrol_once())
        hist = _disk_hist()
        assert len(hist) == 1
        assert hist[0].rule_id == "crawl_disk_warn"
        assert hist[0].rule_name == "磁盘空间预警"
        assert get_override(_disk_key()) == "1"

    def test_bad_disk_dir_warns_not_alerts(self, monkeypatch):
        """crawl_disk_dir 配错（路径不存在）→ 不误报告警，仅 WARN 日志。"""
        from octoever.background import _usage_patrol_once
        monkeypatch.setattr(settings, "crawl_disk_dir", "/nonexistent_octoever_dir_xyz")
        monkeypatch.setattr(settings, "crawl_disk_warn_pct", 85)
        asyncio.run(_usage_patrol_once())  # 不抛异常
        assert _disk_hist() == []


# ───────────────────────── A2：发送异常不误抑制 + rule_id 列宽 ─────────────────────────
# 背景：alert_history.rule_id VARCHAR(12) 装不下 crawl_anticrawl_pause(22) 等爬虫 rule_id，
# MySQL 严格模式 DataError 被 _send_patrol_alert 的 except 吞掉 → 误写去重键 → 后续巡检轮
# 被静默抑制。SQLite 不强制 VARCHAR 长度测不出此 bug，故此处验证：异常返回 False 不写键、
# 模型/迁移列宽、长 rule_id 完整落库。

class TestSendExceptionNoSuppress:
    def test_send_patrol_alert_exception_returns_false(self, monkeypatch):
        """发送异常 → 返回 False（调用方不写去重键，修复 background.py 误抑制）。"""
        from octoever.alerts import senders as _senders
        from octoever.background import _send_patrol_alert

        async def _boom(*a, **k):
            raise RuntimeError("webhook down")

        monkeypatch.setattr(_senders, "send_alert_to_channels", _boom)
        assert asyncio.run(_send_patrol_alert("quota", TENANT, "x")) is False

    def test_exception_no_dedup_key_next_round_retries(self, monkeypatch):
        """发送异常 → 不写去重键 → 下一轮仍重试（不静默吞掉预警）。"""
        from octoever.alerts import senders as _senders
        from octoever.background import _usage_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(settings, "crawl_quota_daily_pages", 100)
        monkeypatch.setattr(settings, "crawl_quota_warn_pct", 80)
        monkeypatch.setattr(shutil, "disk_usage", lambda p: _fake_disk_usage(50, 100))  # 磁盘不越线
        _used(80)

        calls = {"n": 0}

        async def _boom(*a, **k):
            calls["n"] += 1
            raise RuntimeError("webhook down")

        monkeypatch.setattr(_senders, "send_alert_to_channels", _boom)
        asyncio.run(_usage_patrol_once())
        asyncio.run(_usage_patrol_once())
        assert calls["n"] == 2                       # 两轮都重试 → 未被去重键掐掉
        assert get_override(_today_key("quota")) is None
        assert _quota_hist() == []                   # 发送失败无历史记录


class TestRuleIdColumnWidth:
    def test_model_rule_id_is_varchar64(self):
        from octoever.models.alerts import AlertHistory
        assert AlertHistory.__table__.c.rule_id.type.length == 64

    def test_migration_widens_rule_id(self):
        """迁移 a7b8c9d0e1f2 加宽到 VARCHAR(64)，父级=SSO a6b7c8d9e0f1。"""
        path = (pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions"
                / "a7b8c9d0e1f2_widen_alert_history_rule_id.py")
        assert path.exists()
        text = path.read_text(encoding="utf-8")
        assert "'a6b7c8d9e0f1'" in text
        assert "existing_type=sa.String(length=12)" in text
        assert "type_=sa.String(length=64)" in text

    def test_long_rule_id_round_trips(self):
        """crawl_anticrawl_pause（22 字符）完整落库不截断。"""
        from octoever.alerts import get_alert_store
        from octoever.models.alerts import AlertHistory
        store = get_alert_store(TENANT)
        store.add_history(AlertHistory(
            channel="webhook", message="触发反爬暂停",
            rule_id="crawl_anticrawl_pause", rule_name="触发反爬暂停",
            task_id=TENANT, task_name="巡检", status="success",
        ))
        hist = store.get_rule_history("crawl_anticrawl_pause", days=3650, limit=10)
        assert len(hist) == 1
        assert hist[0].rule_id == "crawl_anticrawl_pause"
        assert hist[0].rule_name == "触发反爬暂停"
