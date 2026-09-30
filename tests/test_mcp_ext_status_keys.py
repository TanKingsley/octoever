"""`loader.status()` 的**键契约** —— 前端与 `empty_toolset_reason` 的共用数据源。

## 🔴 为什么单独一个文件钉键

`status()` 有两个**无条件**读取方，且都**没有**兜底：

1. `ExtView.vue`（管理面那一屏）直接把键渲进模板 ⇒ 缺键 = 屏幕上出现 `undefined`，
   而 `frontend-agent` **没有** eslint/vitest（CI 注释 :94-96）⇒ 前端这一侧
   **没有任何自动用例**能发现它，只有人眼。
2. `empty_toolset_reason` 用 `st["platform_enabled"]` / `st["servers_configured"]`
   **方括号**取（KeyError 会被外层 `except` 兜成「当前空间没有可用的工具」）——
   即"键没了"退化成**归因错误**，而不是报错。

所以键只增不减；本文件的集合断言是那条契约的**唯一**自动闸门。

⚠️ 加键时**必须**同步下面的 `_KEYS`（这是有意的摩擦 —— 顺带强迫人想一次
"前端要不要显示它"）。
"""

from __future__ import annotations

import pytest

from octoever.config import settings
from octoever.mcp_ext import breaker, loader

#: `status()` 的全部键。🔴 加键要同步这里；**删或改名 = 前端 undefined**。
_KEYS = {
    # ---- P0 就有的五个（键名一律不许动）----
    "platform_enabled",
    "servers_configured",
    "servers_ready",
    "discovered",
    "last_error",
    # ---- P1 新增：熔断 ----
    "breaker_open_servers",
    "breaker_fails",
    # ---- P1 新增：用量 / 配额 ----
    "calls_today",
    "quota_limit",
    "quota_used",
    # ---- 🆕 STDIO 能力总闸现状（2026-09-30）----
    # 为什么值得一个键：总闸关掉时 stdio 条目会被 `_norm_server` **整条丢掉**
    # ⇒ 界面上"我配的服务不见了"，而 `servers_configured` 只会小一个数，
    # 没有任何东西能解释它为什么小。这一位就是那句解释。
    "stdio_enabled",
}


@pytest.fixture(autouse=True)
def _clean_breaker():
    breaker.reset()
    yield
    breaker.reset()


@pytest.fixture(autouse=True)
def _no_servers(monkeypatch):
    """默认给一个"从没配过外部服务"的平台（绝大多数部署的真实状态）。"""
    from octoever.mcp_ext import config_store

    monkeypatch.setattr(config_store, "load_config",
                        lambda **kw: {"enabled": False, "servers": []})


# ══ 键集合 ═══════════════════════════════════════════════════════════

def test_key_set_is_exact():
    assert set(loader.status()) == _KEYS
    assert set(loader.status("t1")) == _KEYS


def test_keys_survive_a_broken_tenant_query(monkeypatch):
    """🔴 传了租户、查库炸了 ⇒ **键仍在**，只是值为 0。

    变异：把 `status()` 里读配额那段的 `try/except` 摘掉 ⇒ 变红（`status()` 会抛，
    而归因函数与管理面端点**都没有**兜底 ⇒ 管理面整屏 502）。
    """
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 100)

    from octoever.mcp_ext import usage

    def _boom(*a, **kw):
        raise RuntimeError("表不存在")

    monkeypatch.setattr(usage, "used_today", _boom)
    st = loader.status("t1")
    assert set(st) == _KEYS
    assert st["quota_limit"] == 100
    assert st["quota_used"] == 0


def test_keys_survive_broken_counter_and_breaker(monkeypatch):
    """平台级计数与熔断快照**各自**炸了也各自兜底（两条独立的 try）。"""
    from octoever.mcp_ext import usage

    def _boom(*a, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(usage, "used_today_all", _boom)
    monkeypatch.setattr("octoever.mcp_ext.breaker.snapshot", _boom)

    st = loader.status()
    assert set(st) == _KEYS
    assert st["calls_today"] == 0
    assert st["breaker_open_servers"] == []
    assert st["breaker_fails"] == {}


# ══ 两种调用形状报的不是同一件事 ═══════════════════════════════════════

def test_tenant_shape_reports_that_tenants_quota(monkeypatch):
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 50)
    from octoever.mcp_ext import usage

    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=1)
    st = loader.status("t1")
    assert st["quota_limit"] == 50
    assert st["quota_used"] == 1
    # 另一个空间不受影响
    assert loader.status("t2")["quota_used"] == 0


def test_platform_shape_reports_zero_used(monkeypatch):
    """🔴 不传租户 ⇒ `quota_used` 恒 0（管理面是平台级，摆某个空间的**用量**是苹果比橘子）。

    变异：把 `if tenant_id` 那层判断摘掉、无条件用 `"default"` 去查 ⇒ 变红
    （管理面开始报"默认空间今天用了 1 次"，而那一屏上根本没有"空间"这个概念 ——
    有其它空间在用时那个数字会**看起来**是对的，所以这条错得很安静）。

    ⚠️ `quota_limit` **不是**这一条管的东西：它是配置事实（每空间上限），
    两种形状都该报 —— 平台那一屏要靠它给 `calls_today` 一个参照系。
    """
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 50)
    from octoever.mcp_ext import usage

    usage.record("default", "s1", "tool_a", ok=True, elapsed_ms=1)
    st = loader.status()
    assert st["quota_used"] == 0
    assert st["quota_limit"] == 50, "平台形状也要报配置上限（前端拿它当参照系）"
    # 平台级总量要报出来（那是这一屏该说的那件事）
    assert st["calls_today"] == 1


def test_unlimited_quota_does_not_query(monkeypatch):
    """配额 0（无限）⇒ 连查都不查（省掉绝大多数租户的一次纯浪费查询）。"""
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 0)
    from octoever.mcp_ext import usage

    monkeypatch.setattr(usage, "used_today",
                        lambda tid: pytest.fail("配额未启用却查了用量"))
    st = loader.status("t1")
    assert st["quota_limit"] == 0 and st["quota_used"] == 0


def test_breaker_state_reaches_status(monkeypatch):
    """熔断态要真的流到这一层（前端那行「⚠️ legal 已暂停」的数据源）。"""
    monkeypatch.setattr(settings, "mcp_ext_breaker_failures", 1)
    monkeypatch.setattr(settings, "mcp_ext_breaker_cooldown", 60.0)
    breaker.mark_failure("legal")
    st = loader.status("t1")
    assert st["breaker_open_servers"] == ["legal"]
    assert st["breaker_fails"].get("legal", 0) == 0   # 跳闸时计数已清零
