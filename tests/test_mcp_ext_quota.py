"""外部工具的每日硬配额（P1）—— 计数口径 / 「0 = 无限」/ 装配闸门 / 文案。

## 🔴 三条口径，每条都有独立的错法

**A. 「0 = 无限」要三处同时到位**（`daily_calls` 归一化 + `within` 里 `cap <= 0 ⇒ True`
+ 配置默认 0）。少一处就变成「默认把外部工具全关掉」——
而默认值错了在**没有配过外部工具的部署**上是不可见的（那里本来就没工具可关），
只会在有人配了之后突然"配了没反应"。所以 `test_disabled_by_default` 单独钉。

**B. 配额是「调用量」口径，不是「成功率」口径。** `ok=False` 的调用照样计入。
拿 `ok` 过滤 = "失败的调用不花钱"的错觉。

**C. 读库失败 ⇒ fail-open（放行）。** 配额是成本控制，不是安全控制。
反方向（库一抖就把所有空间的外部工具静默关掉）正是设计稿 §7.5 要避免的
「什么都没发生，只能翻日志」。
"""

from __future__ import annotations

import pytest

from octoever.config import settings
from octoever.mcp_ext import breaker, usage


@pytest.fixture(autouse=True)
def _clean_breaker():
    breaker.reset()
    yield
    breaker.reset()


@pytest.fixture
def _tmp_meta_db(tmp_path, monkeypatch):
    """把 meta 库指到一个临时 SQLite，并建好 `mcp_ext_calls`。

    ⚠️ 必须**替换**而不是复用真实库：本文件会 INSERT 调用行，写进真库会污染
    开发环境当天的配额（而且第二天才自愈，极难察觉）。
    """
    from sqlalchemy import create_engine

    from octoever.models.base import Base
    import octoever.models  # noqa: F401 —— 注册全部模型

    url = f"sqlite:///{tmp_path / 'meta.db'}"
    eng = create_engine(url)
    Base.metadata.create_all(eng)
    eng.dispose()

    from octoever.models import base as base_mod

    # 🔴 模块级全局叫 `_MetaSessionFactory`（大写 M）—— 写成小写不会报错
    # （`raising=False` 会默默新建一个没人读的属性），于是 session 仍绑在**真实库**上，
    # 本文件所有 INSERT 都会打进开发库并污染今天的外部工具配额。
    monkeypatch.setattr(base_mod.settings, "meta_database_url", url, raising=False)
    monkeypatch.setattr(base_mod, "_meta_engine", None, raising=False)
    monkeypatch.setattr(base_mod, "_MetaSessionFactory", None, raising=False)
    yield url
    monkeypatch.setattr(base_mod, "_meta_engine", None, raising=False)
    monkeypatch.setattr(base_mod, "_MetaSessionFactory", None, raising=False)


# ══ A. 默认值：0 = 无限（零变化） ═══════════════════════════════════

def test_disabled_by_default(_tmp_meta_db):
    """🔴 **默认必须是无配额**（行为与加配额前逐字节一致）。

    变异：把 `config.py` 的 `mcp_ext_quota_daily_calls` 默认值改成非 0 ⇒ 变红。
    真实代价：升级后所有空间的外部工具**静默消失**（在没有配过外部工具的部署上
    还看不见，因为那里本来就没工具）。
    """
    assert settings.mcp_ext_quota_daily_calls == 0
    assert usage.daily_calls() == 0
    assert usage.remaining("t1") is None, "0 必须表示「无限」（None），不是「没有额度」（0）"
    assert usage.within("t1") is True


def test_negative_config_is_normalised_to_unlimited(_tmp_meta_db, monkeypatch):
    """负数是坏配置 ⇒ 归一化成 0（无限），不是"倒欠额度"。"""
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", -5)
    assert usage.daily_calls() == 0
    assert usage.remaining("t1") is None


# ══ B. 计数口径 ═══════════════════════════════════════════════════

def test_used_today_counts_calls(_tmp_meta_db):
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    usage.record("t1", "s1", "tool_b", ok=True, elapsed_ms=10)
    assert usage.used_today("t1") == 2


def test_failed_calls_still_count(_tmp_meta_db):
    """🔴 口径 B：**失败也计入**。变异：在 `_count` 里加 `ok == True` 过滤 ⇒ 变红。"""
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    usage.record("t1", "s1", "tool_a", ok=False, elapsed_ms=10)
    assert usage.used_today("t1") == 2, "失败的调用没有被计入配额"


def test_tenants_are_counted_separately(_tmp_meta_db):
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    usage.record("t2", "s1", "tool_a", ok=True, elapsed_ms=10)
    usage.record("t2", "s1", "tool_a", ok=True, elapsed_ms=10)
    assert usage.used_today("t1") == 1
    assert usage.used_today("t2") == 2


def test_used_today_by_server(_tmp_meta_db):
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    usage.record("t1", "s2", "tool_a", ok=True, elapsed_ms=10)
    assert usage.used_today_by_server("t1", "s1") == 1
    assert usage.used_today_by_server("t1", "s2") == 1


def test_used_today_all_spans_tenants(_tmp_meta_db):
    """平台级总量（管理面展示用）—— 跨租户合计。"""
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    usage.record("t2", "s1", "tool_a", ok=True, elapsed_ms=10)
    assert usage.used_today_all() == 2


def test_yesterday_does_not_count(_tmp_meta_db):
    """🔴 「今日」的边界：昨天的不算（否则配额永远超限，第二天就再也用不了）。"""
    from datetime import datetime, timedelta

    from octoever.models.base import get_meta_session
    from octoever.models.mcp_ext import McpExtCall

    s = get_meta_session()
    try:
        s.add(McpExtCall(id="aabbccddee01", tenant_id="t1", server_id="s1", tool="x",
                         ok=True, elapsed_ms=1,
                         started_at=datetime.now() - timedelta(days=1)))
        s.commit()
    finally:
        s.close()

    assert usage.used_today("t1") == 0


# ══ C. 闸门：超限 ⇒ 不放行 ═════════════════════════════════════════

def test_within_is_false_when_exhausted(_tmp_meta_db, monkeypatch):
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 2)
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    assert usage.within("t1") is True
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    assert usage.within("t1") is False, "达到上限后仍然放行"


def test_server_quota_only_stops_that_server(_tmp_meta_db, monkeypatch):
    """🔴 per-server 上限**只停那一个** —— 一个坏 server 不该吃掉整个空间的额度。

    变异：把 `server_within` 的失败分支写成 `return False` 之外的东西
    （或让装配层在命中时 `return []` 而不是 `continue`）⇒ 变红。
    """
    monkeypatch.setattr(settings, "mcp_ext_quota_per_server_calls", 1)
    usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=10)
    assert usage.server_within("t1", "s1") is False
    assert usage.server_within("t1", "s2") is True, "s1 超限把 s2 也停了"


def test_server_quota_disabled_by_default(_tmp_meta_db):
    assert settings.mcp_ext_quota_per_server_calls == 0
    assert usage.server_within("t1", "s1") is True


# ══ D. fail-open（🔴 有意为之，不是遗漏） ═══════════════════════════

def test_read_failure_is_fail_open(monkeypatch):
    """🔴 读库失败 ⇒ **放行**。

    变异：把 `within` / `server_within` 的 `except` 分支改成 `return False` ⇒ 变红。
    真实代价：一次库抖动 = 所有空间的外部工具静默消失，
    而表现恰好是"什么都没发生"（设计稿 §7.5 明确要避免的那种故障）。

    ⚠️ 这里**不建表**（`_tmp_meta_db` 不参与）⇒ 查询必然抛。
    """
    monkeypatch.setattr(settings, "mcp_ext_quota_daily_calls", 5)
    monkeypatch.setattr(settings, "mcp_ext_quota_per_server_calls", 5)

    from octoever.models import base as base_mod

    monkeypatch.setattr(base_mod.settings, "meta_database_url",
                        "sqlite:////nonexistent-dir/nope.db", raising=False)
    monkeypatch.setattr(base_mod, "_meta_engine", None, raising=False)
    monkeypatch.setattr(base_mod, "_MetaSessionFactory", None, raising=False)
    try:
        assert usage.within("t1") is True, "读失败被判成了「超配额」"
        assert usage.server_within("t1", "s1") is True
        # `used_today` 是纯展示口径，读失败 ⇒ 0（不是抛）
        assert usage.used_today("t1") == 0
        assert usage.used_today_all() == 0
    finally:
        monkeypatch.setattr(base_mod, "_meta_engine", None, raising=False)
        monkeypatch.setattr(base_mod, "_MetaSessionFactory", None, raising=False)


def test_record_never_raises(monkeypatch):
    """承重墙：记账失败绝不能让调用结果丢失（落点在 `_handler` 的 `finally`）。"""
    from octoever.models import base as base_mod

    monkeypatch.setattr(base_mod.settings, "meta_database_url",
                        "sqlite:////nonexistent-dir/nope.db", raising=False)
    monkeypatch.setattr(base_mod, "_meta_engine", None, raising=False)
    monkeypatch.setattr(base_mod, "_MetaSessionFactory", None, raising=False)
    try:
        usage.record("t1", "s1", "tool_a", ok=True, elapsed_ms=1)   # 不许抛
    finally:
        monkeypatch.setattr(base_mod, "_meta_engine", None, raising=False)
        monkeypatch.setattr(base_mod, "_MetaSessionFactory", None, raising=False)


# ══ E. 文案：三个出口必须分得开 ═══════════════════════════════════

def test_reason_distinguishes_quota_from_not_configured(monkeypatch):
    """🔴 超配额 / 跳闸 / 没配置 三者在装配层**同形**（都是空列表）⇒
    文案必须分开，否则管理员看到的永远是"都不可用"，而动作完全相反。

    变异：把 `empty_toolset_reason` 里超配额那一支挪到 `servers_ready` 判断**之后**
    ⇒ 变红（新文案成死代码）。
    """
    from octoever.agent import tools as agent_tools
    from octoever.mcp_ext import loader

    base = {
        "platform_enabled": True, "servers_configured": 1, "servers_ready": 0,
        "discovered": 0, "last_error": "", "breaker_open_servers": [],
        "breaker_fails": {}, "calls_today": 0, "quota_limit": 0, "quota_used": 0,
    }
    monkeypatch.setattr(loader, "status", lambda tid=None: dict(base))
    assert "都不可用" in agent_tools.empty_toolset_reason("t1")

    monkeypatch.setattr(loader, "status",
                        lambda tid=None: dict(base, quota_limit=10, quota_used=10))
    got = agent_tools.empty_toolset_reason("t1")
    assert "已达上限" in got and "都不可用" not in got, f"超配额没有自己的文案：{got}"

    monkeypatch.setattr(loader, "status",
                        lambda tid=None: dict(base, breaker_open_servers=["legal"]))
    got = agent_tools.empty_toolset_reason("t1")
    assert "legal" in got and "都不可用" not in got, f"跳闸没有自己的文案：{got}"


def test_quota_reason_wins_over_breaker(monkeypatch):
    """两者同时命中时，报**配额**（更可行动：要管理员改配置；跳闸 60 秒自愈）。"""
    from octoever.agent import tools as agent_tools
    from octoever.mcp_ext import loader

    st = {
        "platform_enabled": True, "servers_configured": 1, "servers_ready": 0,
        "discovered": 0, "last_error": "",
        "breaker_open_servers": ["legal"], "breaker_fails": {}, "calls_today": 0,
        "quota_limit": 10, "quota_used": 10,
    }
    monkeypatch.setattr(loader, "status", lambda tid=None: dict(st))
    assert "已达上限" in agent_tools.empty_toolset_reason("t1")
