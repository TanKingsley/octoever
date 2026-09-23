"""外部服务的**熔断**（P1）—— 一个坏 server 不要每次都让用户白等 30 秒。

设计稿 §7.6。**纯内存、进程内、per-server**：

- 键 = `server_id`，**不带租户** —— server 是**平台级共享**的（`platform_settings['mcp_ext']`
  全平台一份），一个坏 server 不该被每个空间的用户各捶一遍。
- **不落库**：重启清零符合「第三方暂时性故障」的语义 —— 丢的是"提前恢复"，
  不是"漏闸"（漏闸才是危险的）。
- 惰性半开：cooldown 到期**自动**重新进候选，**没有定时器**（同 `llm/model_pool.py` 的形状）。

## 🔴 与 `model_pool` 的两处关键差别（照抄会写错）

1. **`ModelPool` 没有失败计数器** —— 它的 `mark_failure` 是「**一次失败即冷却**」
   （直接 `fail_until = max(fail_until, now + cooldown)`）。§7.6 要的是
   「**连续 N 次**连接失败 ⇒ 跳闸」⇒ 计数要自己加（`_fails`）。
   不这样的话，第三方偶发一次 5xx 就会把整个服务停 60 秒。
2. **只把暂时性故障计进连续计数** —— 判据在 `errors.is_transient`（那边有完整表格）。
   把确定性失败（401/403、响应过大、业务错误）计进来，会让一个凭据过期**伪装成服务挂了**，
   把管理员引向第三方的日志。

## 冻结期与恢复

跳闸后 `is_open()` 为真 ⇒ 装配层**不挂**该 server 的工具（`loader.external_specs`）。
cooldown 一到 `is_open()` 自己变假（惰性，无定时器），此时该 server 进入**半开**：
放行**一次**试探。试探结果**二选一**，都由 `mark_*` 收口：

- 成功 ⇒ `mark_success` 把计数、冷却、半开标记**一并清零** ⇒ 彻底恢复；
- 失败 ⇒ `mark_failure` **立刻回到跳闸**（`_half_open` 标记的作用），
  🔴 而不是重新攒满 N 次 —— 否则「半开」等于每次都要用户再白等 N × 30 秒。

⚠️ 线程安全用 `threading.Lock`（同 `model_pool.py:261`）：`agent` 的工具有可能在
线程池里跑，而读路径 `is_open` 在**每轮问答的装配路径**上 ⇒ 锁粒度保持最小。
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)

#: `server_id -> 连续暂时性失败次数`
_fails: dict[str, int] = {}
#: `server_id -> 冷却截止时刻`（`time.monotonic()`，不受系统时钟调整影响）
_fail_until: dict[str, float] = {}
#: 冷却已过、正在等**一次试探**的 server。🔴 试探失败 ⇒ **立刻回到跳闸**，
#: 而不是又攒满 N 次 —— 否则「半开」等于每次都要用户再白等 N×30 秒。
_half_open: set[str] = set()
_lock = threading.Lock()


def _cfg() -> tuple[int, float]:
    """读旋钮。⚠️ 每次现读（不缓存）：测试要能 monkeypatch，且这两个值改完不该要重启。"""
    from ..config import settings

    try:
        threshold = int(settings.mcp_ext_breaker_failures or 5)
    except Exception:  # noqa: BLE001 —— 配置坏掉不该让装配层炸
        threshold = 5
    try:
        cooldown = float(settings.mcp_ext_breaker_cooldown or 60.0)
    except Exception:  # noqa: BLE001
        cooldown = 60.0
    return max(1, threshold), max(0.0, cooldown)


def is_open(server_id: str) -> bool:
    """该 server 现在是否处于跳闸（暂停）状态。

    🔴 **惰性判定，没有定时器**：冷却到期自然返回 False（半开），
    所以「到期那一刻」不需要任何人来清理 `_fail_until`。
    ⚠️ 读路径在每轮装配上 ⇒ 只取锁、不回调、不做任何 I/O。**绝不抛**。
    """
    try:
        with _lock:
            until = _fail_until.get(server_id, 0.0)
            if until <= 0.0:
                return False
            if time.monotonic() >= until:
                # 冷却已过 ⇒ 转入**半开**：这一次调用是试探，放行。
                # 🔴 不在这里清 `_fails` —— 试探的结果说了算（见 `mark_failure` / `mark_success`）。
                del _fail_until[server_id]
                _half_open.add(server_id)
                return False
            return True
    except Exception:  # noqa: BLE001 —— 熔断自己出错 ⇒ 按"没跳闸"处理（宁可试，不可停）
        return False


def mark_failure(server_id: str) -> None:
    """记一次**暂时性**失败。连续到阈值 ⇒ 跳闸；**半开试探失败 ⇒ 立刻跳闸**。

    🔴 **调用方必须先过 `errors.is_transient`** —— 本函数不做判定。
    把确定性失败传进来 = 一个凭据过期的配置错误把整个服务停掉。
    **绝不抛**。
    """
    try:
        threshold, cooldown = _cfg()
        tripped = False
        with _lock:
            if server_id in _half_open:
                # 🔴 试探失败 ⇒ 立刻回到跳闸，不重新攒计数。
                _half_open.discard(server_id)
                _fail_until[server_id] = time.monotonic() + cooldown
                _fails[server_id] = 0
                tripped = True
            else:
                n = _fails.get(server_id, 0) + 1
                if n >= threshold:
                    _fail_until[server_id] = time.monotonic() + cooldown
                    _fails[server_id] = 0   # 计数清零：下次跳闸要重新攒够 N 次
                    tripped = True
                else:
                    _fails[server_id] = n
        if tripped:
            logger.warning("[mcp_ext] server=%s 暂时性失败达阈值，熔断 %.0fs",
                           server_id, cooldown)
            from . import metrics

            metrics.record_breaker_open(server_id)
    except Exception as e:  # noqa: BLE001 —— 记失败本身失败，绝不能让整轮问答挂掉
        logger.warning("[mcp_ext] 记熔断失败（忽略）: %s", e)


def mark_success(server_id: str) -> None:
    """一次成功 ⇒ 连续计数与冷却**一并清零**（这就是"半开试探成功"的落点）。

    ⚠️ 业务错误（`is_error: true`）**也算成功** —— 传输是通的，对方正常应答了。
    调用点必须在 `_format_result` 之前（或两个分支都）调它，别只在"没报错"那条上调。
    **绝不抛**。
    """
    try:
        with _lock:
            _fails.pop(server_id, None)
            _fail_until.pop(server_id, None)
            _half_open.discard(server_id)   # 🔴 试探成功 ⇒ 彻底恢复
    except Exception as e:  # noqa: BLE001
        logger.warning("[mcp_ext] 清熔断失败（忽略）: %s", e)


def snapshot() -> dict:
    """给 `loader.status()` / 管理面用的只读快照（会顺手做过期判定）。

    ⚠️ 熔断态是**进程内内存** ⇒ 多副本部署时各进程各说各话（本批不处理，
    同「任务终止是进程内语义」那条约束）。**绝不抛**。
    """
    try:
        now = time.monotonic()
        with _lock:
            open_now = sorted(sid for sid, until in _fail_until.items() if until > now)
            return {
                #: 当前处于跳闸的 server_id 列表
                "breaker_open_servers": open_now,
                #: `{server_id: 连续失败次数}`（跳闸中的计数已清零，故通常不含它们）
                "breaker_fails": {k: v for k, v in _fails.items() if v > 0},
            }
    except Exception:  # noqa: BLE001
        return {"breaker_open_servers": [], "breaker_fails": {}}


def reset() -> None:
    """清空全部熔断态。**给测试用**（进程内单例，用例之间必须隔离）。"""
    with _lock:
        _fails.clear()
        _fail_until.clear()
        _half_open.clear()
