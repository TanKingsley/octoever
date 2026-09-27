"""外部工具用量的后台巡检（P1）—— 阈值 / 按日去重 / 发送失败不抑制。

照 `test_crawl_usage_patrol.py` 的形状：直调 `_usage_patrol_once()`，
断言落在 `alert_store` 的历史条目上。

## 🔴 本文件钉的两件事

**A. 渠道来自**本租户那条巡检规则行**（`AlertStore.ensure_patrol_rule`，惰性补种）。**
🔴 2026-09-27 改造前这里写的是「渠道复用 `crawl_patrol_channels` 是事实，不是遗漏」——
**那是过期口径**：现在 `crawl_patrol_channels` 只管**磁盘**巡检（平台级，整机一块盘）
与新租户规则行的**播种初值**；配额与外部工具用量都是 per-tenant 的，渠道逐租户取。
（本文件用平台串 `"webhook"` 作 fixture，恰好也是播种初值 ⇒ 下面那些断言依旧成立；
逐租户那一半的用例在 `test_patrol_rule_seeded.py`。）

「渠道为空 ⇒ 不告警也**不写去重键**」这条仍然必须成立 ——
否则管理员补上渠道之后，当天剩下的时间全被那枚空转的去重键抑制住。

**B. `rule_id` 必须是 `mcp_ext_quota_warn`，不是 `crawl_disk_warn`。**
`_send_patrol_alert` 早先是个**二元**表达式（`quota` 否则磁盘），P1 加第三支时
如果偷懒不改成显式映射，新 kind 会**静默**归到磁盘那一支 —— 告警照发、历史分类错，
是那种「看起来在工作」的错。

## 租户隔离

`iter_active()` 在测试里恒为空 ⇒ 巡检回落 `["default"]`。多个用例同用 `default`
会让 `used_today` 跨用例累加，「未达阈值」这种非单调断言就会随机红。
所以这里 autouse 地把 `_active` 换成一个**每个用例独有**的租户，真行也只记给它
⇒ 读回的调用量恰好是本用例造的那个数（同时也覆盖了「巡检确实读 `used_today`」这条接线，
而不是把 `used_today` 换成 monkeypatch 自欺）。
"""

from __future__ import annotations

import asyncio
import time as _time

import pytest

from octoever.config import settings

TENANT = "t_mcp_patrol"


@pytest.fixture(autouse=True)
def _solo_tenant(monkeypatch):
    """把巡检的租户集合收成只有本用例的租户（详见模块 docstring「租户隔离」）。"""
    from octoever.tenant import get_tenant_registry

    reg = get_tenant_registry()
    monkeypatch.setattr(reg, "_active", {TENANT: True})


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """告警单例缓存必须清（同 drift/quality/auto-pause 那批测试）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture(autouse=True)
def _patrol_channels(monkeypatch):
    """单渠道：每次告警 1 条历史（渠道数 × 1）。"""
    monkeypatch.setattr(settings, "crawl_patrol_channels", "webhook")


@pytest.fixture(autouse=True)
def _enabled_platform(monkeypatch):
    """平台级开关必须打开，否则整段被短路（那是另一条用例专门测的）。"""
    from octoever.mcp_ext import config_store

    monkeypatch.setattr(config_store, "load_config",
                        lambda **kw: {"enabled": True, "servers": []})


def _used(n: int) -> None:
    """造 n 次今日调用（真行，走 `mcp_ext_calls`）。"""
    from octoever.mcp_ext import usage

    for _ in range(n):
        usage.record(TENANT, "s1", "tool_a", ok=True, elapsed_ms=5)


def _hist():
    from octoever.alerts import get_alert_store
    return get_alert_store(TENANT).get_rule_history("mcp_ext_quota_warn", days=3650, limit=10)


def _key() -> str:
    return f"crawl_patrol:mcp_quota:{TENANT}:{_time.strftime('%Y-%m-%d')}"


def _run() -> None:
    from octoever.background import _usage_patrol_once
    asyncio.run(_usage_patrol_once())


# ══ 阈值 ═══════════════════════════════════════════════════════════

def test_below_threshold_no_alert(monkeypatch):
    from octoever.utils.settings_store import get_override

    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)
    _used(79)
    _run()
    assert _hist() == []
    assert get_override(_key()) is None


def test_at_threshold_alerts(monkeypatch):
    """🔴 钉住 rule_id：写成 `crawl_disk_warn`（二元表达式的默认支）就变红。"""
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)
    _used(80)
    _run()
    hist = _hist()
    assert len(hist) == 1
    assert hist[0].rule_id == "mcp_ext_quota_warn"
    assert hist[0].rule_name == "外部工具用量预警"


def test_message_says_our_calls_not_their_quota(monkeypatch):
    """🔴 文案不许说成"第三方配额"（设计稿 §8.3 / R21）。

    第三方账户的额度**我们看不见**。说成对方的额度，管理员会去第三方后台找
    一个根本不存在的计数器 —— 而真相是他自己的平台今天调得太多了。
    """
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)
    _used(80)
    _run()
    msg = _hist()[0].message or ""
    assert "本平台发起的调用量" in msg
    assert "不是第三方账户的剩余额度" in msg


def test_quota_zero_unlimited_no_alert(monkeypatch):
    """配额 0 = 无限 ⇒ 不告警（**默认部署**走的就是这条）。"""
    from octoever.utils.settings_store import get_override

    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 0)
    _used(500)
    _run()
    assert _hist() == []
    assert get_override(_key()) is None


# ══ 去重 ═══════════════════════════════════════════════════════════

def test_same_day_dedup_only_once(monkeypatch):
    from octoever.utils.settings_store import get_override

    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)
    _used(80)
    _run()
    _run()                      # 第二轮：去重键已置位
    assert len(_hist()) == 1
    assert get_override(_key()) == "1"


# ══ 🔴 发送失败不写去重键（否则告警被静默吞一整天） ═══════════════════════

def test_send_failure_does_not_mark(monkeypatch):
    """发送抛异常 ⇒ 本轮不发、**不写键** ⇒ 下一轮还会重试。

    变异：把 `mark(key)` 挪到 `if await _send_patrol_alert(...)` **之外** ⇒ 变红。
    真实代价：`_send_patrol_alert` 内部是整体 try/except（不冒泡）⇒ 一次网络抖动
    就把当天的外部工具用量预警**永久抑制**，而巡检日志里只有一条 WARNING。
    """
    from octoever.alerts import senders
    from octoever.utils.settings_store import get_override

    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)

    async def _boom(*a, **kw):
        raise RuntimeError("渠道挂了")

    monkeypatch.setattr(senders, "deliver_alert", _boom)
    _used(80)
    _run()
    assert _hist() == []
    assert get_override(_key()) is None, "发送失败却写了去重键（当天不会再重试）"


def test_no_channels_skip(monkeypatch):
    """渠道为空 ⇒ 不告警也不写键（`_send_patrol_alert` 直接返回 False）。"""
    from octoever.utils.settings_store import get_override

    monkeypatch.setattr(settings, "crawl_patrol_channels", "")
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)
    _used(80)
    _run()
    assert _hist() == []
    assert get_override(_key()) is None


# ══ 🔴 平台级没启用 ⇒ 整段短路 ═════════════════════════════════════════

def test_platform_disabled_skips_entirely(monkeypatch):
    """平台没配任何外部服务 ⇒ 连查询都不该发生（绝大多数部署的状态）。

    变异：把 `if mcp_cfg_store.load_config(...)["enabled"]` 那层守卫摘掉 ⇒ 变红。
    """
    from octoever.mcp_ext import config_store, usage

    monkeypatch.setattr(config_store, "load_config",
                        lambda **kw: {"enabled": False, "servers": []})
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)

    touched: list[str] = []
    monkeypatch.setattr(usage, "used_today",
                        lambda tid: touched.append(tid) or 999)
    _run()
    assert touched == [], "平台未启用，却仍然逐租户查了用量"
    assert _hist() == []


def test_mcp_segment_failure_does_not_stop_the_disk_segment(monkeypatch):
    """🔴 新加的第三段**不能**把后面的磁盘段带下水。

    变异：摘掉 `_usage_patrol_once` 里包着外部工具段的那层 `try/except` ⇒ 变红。
    真实代价：一次 `mcp_ext_calls` 缺表（**正是"重启了新代码但没跑迁移"的状态**）
    会让磁盘预警从此再也不发 —— 而那条预警管的是**整台机器写满**，
    一个可选功能的表缺失把它的守卫关掉，是典型的主次颠倒。

    ⚠️ 抓取配额段（第一段）**本来就没有** try —— 它进巡检早于本批，不在本次射程；
    本用例只钉本批新增的边界。
    """
    import shutil

    from octoever.mcp_ext import usage

    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)
    monkeypatch.setattr(settings, "mcp_ext_quota_warn_pct", 80)
    monkeypatch.setattr(usage, "daily_calls",
                        lambda: (_ for _ in ()).throw(RuntimeError("表不存在")))

    def _full(used, total):
        from types import SimpleNamespace
        return SimpleNamespace(total=total, used=used, free=total - used)

    monkeypatch.setattr(shutil, "disk_usage", lambda p: _full(99, 100))
    monkeypatch.setattr(settings, "crawl_disk_warn_pct", 85)

    _run()                      # 不抛

    # ⚠️ 磁盘那条**记在 `default` 上**（`_send_patrol_alert("disk", "default", …)`）——
    # 磁盘是平台级共享资源，本来就不该挂到某个租户名下。别照抄上面用例的 `TENANT`。
    from octoever.alerts import get_alert_store
    disk = get_alert_store("default").get_rule_history("crawl_disk_warn", days=3650, limit=10)
    assert len(disk) == 1, "外部工具段炸掉之后，磁盘预警没有发出来"
