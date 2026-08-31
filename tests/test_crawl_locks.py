"""分布式锁 fail-closed 测试 —— D7：GET_LOCK 异常不再静默降级无锁放行。

核心：锁服务异常 = 无法保证单飞 → 按「未获锁」处理（返回 False），
调用方各自降级（调度器跳过本轮、配额锁不预留、run 锁拒绝启动）。
本地回退（非 MySQL）分支行为不变：进程内 threading.Lock 非阻塞获取。
"""

import pytest

from octoever.crawl import locks
from octoever.crawl.locks import distributed_lock


class _FakeEngine:
    """桩引擎：connect() 返回的「连接」execute 抛异常 → 触发 GET_LOCK 失败分支。"""

    class _Conn:
        def execute(self, *a, **k):
            raise RuntimeError("模拟 GET_LOCK 连接失败")

        def close(self):
            pass

    def connect(self):
        return self._Conn()


def _force_mysql(monkeypatch) -> None:
    """强制走 MySQL 分支：_is_mysql → True，_get_lock_engine → 抛异常的桩引擎。"""
    monkeypatch.setattr(locks, "_is_mysql", lambda: True)
    monkeypatch.setattr(locks, "_get_lock_engine", lambda: _FakeEngine())


@pytest.mark.asyncio
async def test_mysql_get_lock_error_fails_closed(monkeypatch):
    """D7：GET_LOCK 异常 → 返回 False（按未获锁），不再无锁放行。"""
    _force_mysql(monkeypatch)
    async with distributed_lock("crawl:scheduler:default", timeout=0) as acquired:
        assert acquired is False


@pytest.mark.asyncio
async def test_mysql_get_lock_success_still_acquires(monkeypatch):
    """对照：GET_LOCK 正常返回 1 → 仍获锁返回 True（行为不回退）。"""

    class _OkConn:
        def execute(self, *a, **k):
            return type("_R", (), {"scalar": lambda self: 1})()

        def close(self):
            pass

    class _OkEngine:
        def connect(self):
            return _OkConn()

    monkeypatch.setattr(locks, "_is_mysql", lambda: True)
    monkeypatch.setattr(locks, "_get_lock_engine", lambda: _OkEngine())
    async with distributed_lock("crawl:scheduler:default", timeout=0) as acquired:
        assert acquired is True


@pytest.mark.asyncio
async def test_local_fallback_uncontended(monkeypatch):
    """非 MySQL（SQLite 开发模式）：进程内锁无竞争 → 获取成功。"""
    monkeypatch.setattr(locks, "_is_mysql", lambda: False)
    async with distributed_lock("crawl:scheduler:default", timeout=0) as acquired:
        assert acquired is True


@pytest.mark.asyncio
async def test_local_fallback_contended(monkeypatch):
    """非 MySQL：同进程内先占再抢 → 第二次获取失败（互斥仍生效）。"""
    monkeypatch.setattr(locks, "_is_mysql", lambda: False)
    held = locks._local_lock("crawl:run:default:cs_a")
    assert held.acquire(blocking=False)  # 模拟竞争方已持锁
    try:
        async with distributed_lock("crawl:run:default:cs_a", timeout=0) as acquired:
            assert acquired is False
    finally:
        held.release()


@pytest.mark.asyncio
async def test_lock_key_folding():
    """超长锁名 SHA-1 折叠：长度 ≤64 且同前缀不同源不冲突。"""
    long_name = "crawl:run:" + "x" * 80  # 超 64 → 折叠
    folded = locks._lock_key(long_name)
    assert len(folded) <= 64
    assert folded.startswith("crawl:run:")

    other = locks._lock_key("crawl:run:" + "y" * 80)
    assert folded != other  # 不同源折叠后不碰撞
