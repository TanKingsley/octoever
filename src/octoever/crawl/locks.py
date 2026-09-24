"""分布式锁 —— 跨进程互斥（P0 生产加固：多实例调度器单 tick + per-source 单飞）。

原理：MySQL advisory lock（`SELECT GET_LOCK`），锁**随连接**存在 —— 必须用独立连接
持有整个临界区，`RELEASE_LOCK`（或连接关闭兜底）后归还。因此：
- **不能复用 `models.base.get_meta_engine`**——它 `pool_recycle=1800` / `pool_pre_ping=True`
  会在持锁期间静默回收/重连连接，锁被丢；
- 这里用独立 `NullPool` 引擎，每次 acquire 新建连接，临界区结束关闭（连接关闭 = 锁释放兜底）。

SQLite 开发模式（meta_database_url 为空 或 sqlite 方言）：无 advisory lock，回退进程内
threading.Lock（单进程场景本就靠 runner._run_state 单飞，这里只做兜底）。

用法：`async with distributed_lock("crawl:scheduler:default", timeout=0) as acquired:` ——
MySQL 分支 timeout=0 非阻塞（拿不到即 False）；SQLite 回退非阻塞 acquire(False)。
D7：GET_LOCK 异常按「未获锁」处理（fail-closed）——锁服务异常态宁可本次不执行，
也不静默降级无锁放行造成多实例单飞失效；调用方拿 False 各自按「有人在做」降级。
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import AsyncIterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool

from ..config import settings

logger = logging.getLogger(__name__)

# GET_LOCK 名字上限 64 字符；超长（tenant_id 64 + source_id 等）先 SHA-1 折叠。
_MAX_LOCK_NAME = 64

# 进程内回退锁（SQLite/非 MySQL 方言）：name -> threading.Lock，单进程内互斥。
_local_locks: dict[str, threading.Lock] = {}
_local_locks_guard = threading.Lock()


def _lock_key(name: str) -> str:
    """GET_LOCK 名字 ≤64 字符；超长 SHA-1 折叠（前缀保可读，哈希保唯一）。

    D7 附带修复：折叠结果为 47 + 1(冒号) + 16 = 64 字符——此前 `name[:48]` 拼出
    65 字符，MySQL 对 GET_LOCK 名字限 64，超长会被截断导致不同锁名碰撞。
    """
    if len(name) <= _MAX_LOCK_NAME:
        return name
    return f"{name[:47]}:{hashlib.sha1(name.encode('utf-8')).hexdigest()[:16]}"


_lock_engine: Engine | None = None
_lock_engine_guard = threading.Lock()


def _get_lock_engine() -> Engine | None:
    """独立 NullPool 引擎（禁池化，避免持锁期间连接被回收）。URL 空 → None（走本地回退）。"""
    global _lock_engine
    url = (settings.meta_database_url or "").strip()
    if not url:
        return None
    if _lock_engine is None:
        with _lock_engine_guard:
            if _lock_engine is None:
                try:
                    _lock_engine = create_engine(url, echo=False, poolclass=NullPool)
                except Exception as e:
                    logger.warning("⚠️ 分布式锁引擎创建失败，回退进程内锁: %s", e)
                    _lock_engine = None
    return _lock_engine


def _is_mysql() -> bool:
    eng = _get_lock_engine()
    return bool(eng and eng.dialect.name == "mysql")


def _local_lock(name: str) -> threading.Lock:
    with _local_locks_guard:
        return _local_locks.setdefault(name, threading.Lock())


def lock_is_held(name: str) -> bool:
    """**只读探针**：这个 advisory lock 名字此刻是否被（**任意连接**）持有。

    🆕 智能体驾驶舱阶段 2 加的：`agent/runner.py::reconcile_on_startup` 要靠它判断
    「那条 `running` 行还有没有活着的执行体」，据此决定能不能把它收敛掉。
    （爬虫侧一个字都没用到它 —— 这里只是把锁名折叠 `_lock_key` **共用**出来。）

    🔴 **折叠必须共用**：`GET_LOCK` / `IS_USED_LOCK` 认的是**折叠后**的名字。
    探针若自己折一份、而折法漂移，它会去问一个**没人持的**名字 ⇒ 恒「未持有」
    ⇒ 对账把**另一个副本正在跑**的任务判死（任务被跑两遍）。
    这是一个真实的正确性要求，不是为了少写几行。

    ⚠️ **探针失败一律返回 `True`（当作「有人持着」）**：调用方拿它当「能不能杀掉」
    的判据，而「锁服务抖了」与「真的没人持」的代价方向完全不同
    —— 前者若返回 False，一次 DB 抖动会**集体误杀**在跑的任务。
    与 `distributed_lock` 里 D7 的 fail-closed（宁可本次不执行）相反，
    是因为两处问的问题不同：那里问「我能不能进临界区」，这里问「别人是不是在跑」。
    """
    if not _is_mysql():
        return _local_lock(_lock_key(name)).locked()
    try:
        eng = _get_lock_engine()
        if eng is None:     # 理论上到不了（上面 `_is_mysql()` 已经为真），显式挡一下更稳
            return True
        with eng.connect() as conn:
            return conn.execute(
                text("SELECT IS_USED_LOCK(:name)"), {"name": _lock_key(name)}
            ).scalar() is not None
    except Exception as e:  # noqa: BLE001 —— 见 docstring：fail-closed 且已记 warning
        logger.warning("⚠️ 分布式锁探针失败（按「有人持着」处理，不误杀）: %s", e)
        return True


class distributed_lock:
    """异步上下文管理器：`async with distributed_lock(name, timeout) as acquired:`。

    - MySQL：GET_LOCK(name, timeout) → 1 获锁（非阻塞语义由 timeout 控制），finally 释放。
    - 非 MySQL：进程内 threading.Lock 非阻塞获取（单进程场景足够）。
    无论哪条分支都不抛异常（获取失败 = 竞争方持锁，业务侧按「有人在做」处理）。
    """

    def __init__(self, name: str, timeout: float = 0.0):
        self._name = _lock_key(name)
        self._timeout = timeout
        self._conn = None
        self._local = None
        self._held_local = False

    async def __aenter__(self) -> bool:
        if _is_mysql():
            try:
                eng = _get_lock_engine()
                self._conn = eng.connect()
                # 用 text() 绑定参数（exec_driver_sql 会把 :name 原样发给 pymysql 导致语法错误）
                res = self._conn.execute(
                    text("SELECT GET_LOCK(:name, :t)"), {"name": self._name, "t": self._timeout}
                ).scalar()
                if res == 1:
                    return True
                # 未获锁：连接归还（本次没用它持锁，可以安全关闭）
                self._conn.close()
                self._conn = None
                return False
            except Exception as e:
                # D7：锁服务异常 → 按「未获锁」处理（fail-closed）。此前降级无锁放行 =
                # 单飞静默失效：多实例调度器/单源并发在同一瞬间都判「获锁」，双双进入
                # 临界区。锁不可用是异常态，宁可本次不执行（调度器 60s 后重 tick、
                # 配额锁回退不预留、run 锁拒绝启动），也不并发重复抓取。
                logger.warning("⚠️ 分布式锁 GET_LOCK 失败（按未获锁处理，本次不执行）: %s", e)
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                return False
        # 非 MySQL：进程内非阻塞锁
        self._local = _local_lock(self._name)
        self._held_local = self._local.acquire(blocking=False)
        return self._held_local

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._conn is not None:
            try:
                self._conn.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": self._name}).scalar()
            except Exception as e:
                logger.warning("⚠️ 分布式锁 RELEASE_LOCK 失败（连接关闭兜底释放）: %s", e)
            finally:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
        if self._local is not None and self._held_local:
            try:
                self._local.release()
            except Exception:
                pass
            self._local = None
