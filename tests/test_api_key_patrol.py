"""② P1 API Key 空置巡检测试 —— `_api_key_patrol_once` 阈值边界 + 按日去重 + 渠道。

依赖 conftest：meta 库重定向临时 SQLite（`Base.create_all` 建 platform_settings / api_keys /
alert_history 表）。

照 `test_crawl_usage_patrol.py` 的形状：**只测单轮逻辑 `_api_key_patrol_once()`**，
不跑 `while not stop.is_set()` 那个循环（循环体只做分布式锁收敛 + 分段 sleep，
没有可断言的行为，测它只会测到 asyncio）。

🔴 **判据基准是本文件的核心**：`last_used_at or created_at`。
「刚签发、还没接入」的 key 会落在 `last_used_at is None` 分支上 ——
只看 `last_used_at` 的实现会把它当成「从未使用」**每轮误报**，
而那是再正常不过的新 key（`test_never_used_fresh_key_not_reported` 钉死这条）。
"""

import asyncio
import time as _time
from datetime import datetime, timedelta

import pytest

from octoever.config import settings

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
    # 单渠道：每渠道记一条 history ⇒ 1 渠道 = 1 次告警 1 条（与 usage patrol 测试同款）
    monkeypatch.setattr(settings, "api_key_patrol_channels", "webhook")


def _make_key(name: str, *, created_days_ago: int, used_days_ago: int | None) -> str:
    """造一把 key 并把两个时间戳**直接改库**到指定天数前。

    走真 store 的 `generate()` 而不是手搓 ORM 行：这样 `key_hash` / `key_prefix`
    的形状与生产一致（本巡检会读 `key_prefix` 拼消息，手搓容易造出生产不会有的值）。

    `used_days_ago=None` = 从未使用（`last_used_at` 保持 NULL）—— 这正是
    「基准取 `last_used_at or created_at`」要覆盖的那条分支。
    """
    from octoever.auth.api_key_store import get_api_key_store
    from octoever.models.base import get_meta_session
    from octoever.models.core import ApiKey

    row, _plain = get_api_key_store().generate(
        username="viewer1", tenant_id=TENANT, name=name, created_by="tester")
    now = datetime.now()
    session = get_meta_session()
    try:
        session.query(ApiKey).filter(ApiKey.id == row["id"]).update({
            ApiKey.created_at: now - timedelta(days=created_days_ago),
            ApiKey.last_used_at: (None if used_days_ago is None
                                  else now - timedelta(days=used_days_ago)),
        })
        session.commit()
    finally:
        session.close()
    return row["id"]


def _idle_hist():
    from octoever.alerts import get_alert_store
    return get_alert_store(TENANT).get_rule_history("api_key_idle", days=3650, limit=10)


def _today_key(tenant: str = TENANT) -> str:
    """去重键 = `ledger_key("api_key_idle", tenant, day)` 拼出来的形状。

    ⚠️ 前缀是 `crawl_patrol:` **而不是** `api_key_patrol:` —— `settings_store` 的
    `_LEDGER_PREFIX` 是硬编码的，`_check_ledger_key` 对其他前缀直接抛 `ValueError`。
    那前缀是**命名空间守卫**（防与配置覆盖键混用），不是「只许爬虫用」的语义断言，
    所以这里复用它、**不改那个 util**。
    """
    return f"crawl_patrol:api_key_idle:{tenant}:{_time.strftime('%Y-%m-%d')}"


class TestIdleDetection:
    def test_idle_by_last_used_at(self, monkeypatch):
        """有使用记录：超 `api_key_idle_days` 未用 ⇒ 告警。"""
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("陈年集成", created_days_ago=400, used_days_ago=200)
        asyncio.run(_api_key_patrol_once())
        hist = _idle_hist()
        assert len(hist) == 1
        assert hist[0].rule_id == "api_key_idle"
        assert hist[0].rule_name == "API Key 空置预警"
        assert "陈年集成" in hist[0].message

    def test_idle_by_created_at_when_never_used(self, monkeypatch):
        """🔴 从未使用过 ⇒ 基准是**创建时间**。

        不这么写的话，`last_used_at is None` 会让这把 key 永远被判为空置 ——
        包括它刚签发的那一刻（下面 `test_never_used_fresh_key_not_reported` 是同一
        实现细节的另一面）。
        """
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("签了就没管", created_days_ago=200, used_days_ago=None)
        asyncio.run(_api_key_patrol_once())
        assert len(_idle_hist()) == 1

    def test_never_used_fresh_key_not_reported(self, monkeypatch):
        """🔴 **新签发但尚未接入的 key 不许报**（最常见的误报形态）。

        ⚠️ **这条本身不是判别性用例**（实测确认过）：把基准改成只看 `last_used_at`
        时它**仍然绿**，因为 `basis is None → continue` 那条守卫也在挡。
        真正会因此变红的是 `test_idle_by_created_at_when_never_used`。

        留着它是因为它钉的是**契约的另一半**：那两条守卫（`or created_at` 与
        `is None → continue`）是**一对**，谁被单独删掉，这一对里必有一条变红 ——
        两条都删才会两边失守（那种实现会把所有从未使用过的 key 每轮全报一遍）。
        """
        from octoever.background import _api_key_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("昨天刚签", created_days_ago=1, used_days_ago=None)
        asyncio.run(_api_key_patrol_once())
        assert _idle_hist() == []
        assert get_override(_today_key()) is None

    def test_recently_used_not_reported(self, monkeypatch):
        """刚用过 ⇒ 不报（阈值边界下方）。"""
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("天天在用", created_days_ago=400, used_days_ago=1)
        asyncio.run(_api_key_patrol_once())
        assert _idle_hist() == []

    def test_at_threshold_boundary_reported(self, monkeypatch):
        """恰好在阈值上（`<=` 而不是 `<`）⇒ 报。避免「刚好第 90 天」漏一轮。"""
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("卡线", created_days_ago=400, used_days_ago=90)
        asyncio.run(_api_key_patrol_once())
        assert len(_idle_hist()) == 1

    def test_revoked_key_not_reported(self, monkeypatch):
        """🔴 **已吊销的 key 不算空置**。

        它们已经失去能力，再报一次是纯噪音，还会挤掉真正需要处理的条目。
        """
        from octoever.auth.api_key_store import get_api_key_store
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        kid = _make_key("已吊销的", created_days_ago=400, used_days_ago=200)
        get_api_key_store().revoke(kid, revoked_by="tester")
        asyncio.run(_api_key_patrol_once())
        assert _idle_hist() == []

    def test_mixed_only_idle_reported(self, monkeypatch):
        """一租户内混有在用/已吊销/空置 ⇒ 只有空置的被算进去。"""
        from octoever.auth.api_key_store import get_api_key_store
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("在用", created_days_ago=400, used_days_ago=2)
        _make_key("新签", created_days_ago=3, used_days_ago=None)
        dead = _make_key("吊销了", created_days_ago=400, used_days_ago=300)
        get_api_key_store().revoke(dead, revoked_by="tester")
        _make_key("真空置A", created_days_ago=400, used_days_ago=200)
        _make_key("真空置B", created_days_ago=400, used_days_ago=150)
        asyncio.run(_api_key_patrol_once())
        hist = _idle_hist()
        assert len(hist) == 1
        # 🔴 按租户聚合：2 把空置 → **1 条**告警（逐把发会把渠道刷爆）
        assert "2 把" in hist[0].message
        assert "真空置A" in hist[0].message and "真空置B" in hist[0].message
        assert "在用" not in hist[0].message and "吊销了" not in hist[0].message


class TestDedupAndChannels:
    def test_same_day_dedup(self, monkeypatch):
        """同租户同日只发一次（连调两轮，历史仍只有 1 条）。"""
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("陈年", created_days_ago=400, used_days_ago=200)
        asyncio.run(_api_key_patrol_once())
        asyncio.run(_api_key_patrol_once())
        assert len(_idle_hist()) == 1

    def test_no_channels_skip(self, monkeypatch):
        """渠道为空 ⇒ **不发也不置账本键**（零噪音，且管理员事后补渠道仍能收到）。

        这是 D2「默认开」不打扰的前提：默认开的配置项必须有这条静默路径，
        否则一上线就会对没配渠道的部署报错或堆积无意义历史。
        """
        from octoever.background import _api_key_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(settings, "api_key_patrol_channels", "")
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("陈年", created_days_ago=400, used_days_ago=200)
        asyncio.run(_api_key_patrol_once())
        assert _idle_hist() == []
        assert get_override(_today_key()) is None

    def test_send_failure_does_not_mark(self, monkeypatch):
        """🔴 发送失败 ⇒ **不**写去重键，下一轮重试。

        写了的后果是告警被**静默吞掉**：当天再也不会尝试，而管理员完全不知道
        有过一把空置了 200 天的 key。返回 False 的语义就是「本次未完成」。
        """
        from octoever.alerts import senders as _senders
        from octoever.background import _api_key_patrol_once
        from octoever.utils.settings_store import get_override

        async def _boom(*a, **kw):
            raise RuntimeError("渠道炸了")

        monkeypatch.setattr(_senders, "deliver_alert", _boom)
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("陈年", created_days_ago=400, used_days_ago=200)
        asyncio.run(_api_key_patrol_once())   # 不冒泡（巡检整体不因告警失败而中断）
        assert _idle_hist() == []
        assert get_override(_today_key()) is None, "发送失败却写了去重键 ⇒ 告警被静默吞掉"

    def test_no_idle_no_mark(self, monkeypatch):
        """没有任何空置 key ⇒ 不告警也不置键（否则次日真有空置时反被去重挡掉）。"""
        from octoever.background import _api_key_patrol_once
        from octoever.utils.settings_store import get_override
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        _make_key("在用", created_days_ago=400, used_days_ago=1)
        asyncio.run(_api_key_patrol_once())
        assert get_override(_today_key()) is None

    def test_no_keys_at_all(self, monkeypatch):
        """租户下一把 key 都没有 ⇒ 不炸也不发（冷启动路径）。"""
        from octoever.background import _api_key_patrol_once
        monkeypatch.setattr(settings, "api_key_idle_days", 90)
        asyncio.run(_api_key_patrol_once())
        assert _idle_hist() == []
