"""P0-3 · 审计日志**时间**保留（默认 30 天、默认开）。

两个必须守住的方向：

1. **`0` = 关**。这是删数据的功能，把「我明明关了」误读成「30 天」是本批最贵的错，
   所以 `purge_expired(0)` 与 `AUDIT_RETENTION_DAYS=0` 各有用例，且都断言**一行没删**。
2. **和计数上限并存**（`AUDIT_MAX_ENTRIES` 每租户 5000 条）：两把锁管两件事，
   用例只测时间这把，计数那条由 `audit_log.log()` 自己的路径保证。
"""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest

from octoever.utils import audit_log as AL
from octoever.utils.audit_log import get_audit_log


def _seed(rows: list[tuple[str, int]]) -> None:
    """直接写表：`(tenant_id, 天数前)`。走 ORM 而不是 `log()`，因为要造「30 天前」。"""
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import AuditLogEntry as AuditModel

    session = get_meta_session()
    try:
        for i, (tenant, days_ago) in enumerate(rows):
            session.add(AuditModel(
                id=f"seed{i:04d}", tenant_id=tenant,
                # 与 `purge_expired` 用同一个钟（naive），否则 TTL 边界会因时区口径不同而漂
                timestamp=AL._dt.now() - timedelta(days=days_ago),
                user="u", action="查询", detail="d", ip="", api_key_id="",
            ))
        session.commit()
    finally:
        session.close()


def _remaining() -> int:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import AuditLogEntry as AuditModel

    session = get_meta_session()
    try:
        return session.query(AuditModel).count()
    finally:
        session.close()


# ═══════════════════════════════════════════════════════════


def test_zero_days_means_disabled_and_deletes_nothing():
    """🔴 `days=0` 是「关」。变异：`int(days or 0)` 改回 `int(days or 30)` ⇒ 本用例红。"""
    _seed([("default", 400), ("default", 100)])

    assert get_audit_log().purge_expired(0) == 0
    assert _remaining() == 2, "关掉清理时一行都不许少"


def test_purges_only_older_than_ttl_across_all_tenants():
    _seed([("default", 31), ("default", 29), ("t_other", 90), ("t_other", 1)])
    assert _remaining() == 4, "对照组：四条都在"

    removed = get_audit_log().purge_expired(30)

    assert removed == 2, "31 天与 90 天那两条超期"
    assert _remaining() == 2, "29 天与 1 天那两条必须留下（≤ 边界别多删）"


@pytest.mark.asyncio
async def test_background_once_honours_zero_as_disabled(monkeypatch):
    """后台那一层也必须是「0 = 关」，⛔ 不要在这里兜底成默认值。"""
    from octoever import background as BG

    monkeypatch.setattr(BG.settings, "audit_retention_days", 0, raising=False)
    monkeypatch.setattr(BG, "_audit_purge_warned", False)
    _seed([("default", 400)])

    assert await BG._audit_retention_once() == 0
    assert _remaining() == 1


@pytest.mark.asyncio
async def test_first_real_deletion_logs_a_warning_once(monkeypatch, caplog):
    """护栏：**首次真的删**记 WARNING（运维当天就能在日志里看见它在删数据）。"""
    from octoever import background as BG

    monkeypatch.setattr(BG.settings, "audit_retention_days", 30, raising=False)
    monkeypatch.setattr(BG, "_audit_purge_warned", False)
    _seed([("default", 60), ("default", 60), ("default", 1)])

    with caplog.at_level(logging.WARNING, logger=BG.logger.name):
        assert await BG._audit_retention_once() == 2
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "首次真的" in warnings[0].getMessage()
    assert _remaining() == 1

    # 第二轮没有超期数据 ⇒ 不删、也不再报 WARNING
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=BG.logger.name):
        assert await BG._audit_retention_once() == 0
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]


@pytest.mark.asyncio
async def test_disabled_switch_skips_the_loop_entirely(monkeypatch):
    """`AUDIT_RETENTION_ENABLED=false` ⇒ 函数**直接返回**，连循环都不进（否则测试会挂住）。"""
    from octoever import background as BG

    monkeypatch.setattr(BG.settings, "audit_retention_enabled", False, raising=False)
    import asyncio
    await asyncio.wait_for(BG.run_audit_retention(asyncio.Event()), timeout=2)


def test_audit_singleton_is_the_only_writer():
    """对照组：保留逻辑挂在 `AuditLog` 上（而不是另起一套直连 SQL）—— 迁移守卫只有它有。"""
    assert hasattr(AL.AuditLog, "purge_expired")
    assert get_audit_log() is get_audit_log()


# ═══════════════════════════════════════════════════════════
#  变异（scripts/mutate.py tests/test_audit_retention.py）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("A1 purge 把 0 天当「不限制」删光",
     "src/octoever/utils/audit_log.py",
     "        days = int(days or 0)\n        if days <= 0:\n            return 0\n",
     "        days = int(days or 0)\n",
     "tests/test_audit_retention.py::test_zero_days_means_disabled_and_deletes_nothing"),

    ("A2 后台把 0 兜底成 30 天（关掉照样删）",
     "src/octoever/background.py",
     "    days = int(settings.audit_retention_days or 0)",
     "    days = int(settings.audit_retention_days or 30)",
     "tests/test_audit_retention.py::test_background_once_honours_zero_as_disabled"),
]
