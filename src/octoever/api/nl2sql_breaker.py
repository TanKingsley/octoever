"""NL2SQL 查询链路的**熔断**（账本 O-15）—— 连续失败就短暂短路，别再让用户白等。

形状照 `mcp_ext/breaker.py`（阈值 + 冷却 + 半开试探 + 指标 + 设置热读），
但有三处**必须不同**，照抄会写错：

1. **半开期间要限流，不是全放。** `mcp_ext` 的 `is_open()` 冷却到期后只把键挪进
   `_half_open` 就放行；调用方是「每轮装配一次」，天然并发很低。查询链路是**并发入口**，
   冷却一到全放等于 "5 个失败 → 冷却结束 → 50 个请求一起砸过去"。
   ⇒ 本模块用 `allow()` **发一张试探许可**（`_probe_at`），第二个调用者仍被拒；
   许可超过一个冷却周期还没回报 ⇒ 视为丢失，重新发一张。
2. **按「腿」分键，不按服务分键。** 链路里会坏的是两段不同的东西：
   `llm`（模型调用：生成 + LLM 修复）与 `execution`（数据库执行）。
   把两者塞进同一个计数器，会让「模型偶发超时」把好好的数据库也一并停掉。
   - `llm` 键 = `tenant_id`（模型接入按空间配置，一个空间的坏配置不该停全平台）；
   - `execution` 键 = `tenant_id|datasource_id`（坏的是那个库，⛔ 不是整个空间）。
3. **不计「SQL 质量差」。** `llm` 腿只记**调用异常**（超时/连不上/接口报错）；
   修复产出非法 SQL 是质量问题，由 `_bm_repair` 统计，⛔ 别塞进熔断。
   `execution` 腿同理：⛔ 不计成本防护拦截（那不是数据库出错）。

## 只看这三件事

- `allow(leg, key)`：能不能发这一次（**会改变状态**：冷却到期时发试探许可）。
- `mark_failure` / `mark_success`：把这一次的真实结果回报上来。
  🔴 半开试探失败 ⇒ **立刻回到跳闸**，不重新攒 N 次（同 `mcp_ext`）。
- `is_open(leg, key)`：只读，**不改状态**（给测试/管理面看）。

**纯内存、进程内、不落库**：重启清零符合「第三方暂时性故障」的语义 ——
丢的是"提前恢复"，不是"漏闸"。多副本各说各话（同 `mcp_ext/breaker.py` 的约束）。

⚠️ 这是「链路熔断」，不是「开关」：人按的开关在 `sql_fix_enabled`（O-12），
⛔ 两者别混为一谈。
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)

LEGS = ("llm", "execution")

#: `(leg, key) -> 连续失败次数`
_fails: dict[tuple[str, str], int] = {}
#: `(leg, key) -> 冷却截止时刻`（`time.monotonic()`，不受系统时钟调整影响）
_fail_until: dict[tuple[str, str], float] = {}
#: 冷却已过、正在等**一次试探**的键
_half_open: set[tuple[str, str]] = set()
#: 半开试探许可的发放时刻，用于「许可丢了也别永久卡死」
_probe_at: dict[tuple[str, str], float] = {}
_lock = threading.Lock()


def _k(leg: str, key: str | None) -> tuple[str, str]:
    return (str(leg), str(key or "-"))


def _cfg() -> tuple[bool, int, float]:
    """读旋钮。⚠️ 每次现读（不缓存）：测试要能 monkeypatch，且改完不该要重启。"""
    from ..config import settings

    try:
        enabled = bool(settings.nl2sql_breaker_enabled)
    except Exception:  # noqa: BLE001 —— 配置坏掉不该让查询链路炸
        enabled = True
    try:
        threshold = int(settings.nl2sql_breaker_failures or 5)
    except Exception:  # noqa: BLE001
        threshold = 5
    try:
        cooldown = float(settings.nl2sql_breaker_cooldown or 60.0)
    except Exception:  # noqa: BLE001
        cooldown = 60.0
    return enabled, max(1, threshold), max(0.0, cooldown)


def allow(leg: str, key: str | None) -> bool:
    """这一次能不能发。**会改变状态**（冷却到期时发一张试探许可）。

    - 跳闸中 ⇒ False；
    - 冷却到期 ⇒ 转半开，发**一张**许可；同键的其它调用者仍被拒（限流，⛔ 不是全放）；
    - 许可超过一个冷却周期未回报 ⇒ 视为丢失，重新发一张（避免线程死掉把链路永久焊死）。
    **绝不抛**：熔断自己出错一律按「放行」处理（宁可试，不可停）。
    """
    try:
        enabled, _threshold, cooldown = _cfg()
        if not enabled:
            return True
        k = _k(leg, key)
        now = time.monotonic()
        with _lock:
            until = _fail_until.get(k, 0.0)
            if until > now:
                return False
            if until:
                # 冷却已过 ⇒ 半开。🔴 不清 `_fails`：试探结果说了算。
                del _fail_until[k]
                _half_open.add(k)
            if k in _half_open:
                last = _probe_at.get(k, 0.0)
                lease = max(1.0, cooldown)
                if last and (now - last) < lease:
                    return False   # 🔴 已有试探在途 ⇒ 限流
                _probe_at[k] = now
            return True
    except Exception:  # noqa: BLE001
        return True


def mark_failure(leg: str, key: str | None) -> None:
    """记一次**链路级**失败。连续到阈值 ⇒ 跳闸；**半开试探失败 ⇒ 立刻跳闸**。

    ⚠️ 调用方负责判「什么才算失败」：`llm` 腿只收调用异常，`execution` 腿只收数据库
    执行失败（成本防护拦截、DML 待审批都**不算**）。**绝不抛**。
    """
    try:
        enabled, threshold, cooldown = _cfg()
        if not enabled:
            return
        k = _k(leg, key)
        tripped = False
        with _lock:
            if k in _half_open:
                # 🔴 试探失败 ⇒ 立刻回到跳闸，不重新攒计数（否则半开=再白等 N 次）。
                _half_open.discard(k)
                _probe_at.pop(k, None)
                _fail_until[k] = time.monotonic() + cooldown
                _fails[k] = 0
                tripped = True
            else:
                n = _fails.get(k, 0) + 1
                if n >= threshold:
                    _fail_until[k] = time.monotonic() + cooldown
                    _fails[k] = 0   # 计数清零：下次跳闸要重新攒够 N 次
                    tripped = True
                else:
                    _fails[k] = n
        if tripped:
            logger.warning("[nl2sql] leg=%s key=%s 连续失败达阈值，熔断 %.0fs", leg, k[1], cooldown)
            try:
                from .. import metrics_business as _m
                _m.breaker_open(leg)
            except Exception as e:  # noqa: BLE001 —— 记指标失败不许影响查询
                logger.warning("[nl2sql] 记熔断指标失败（忽略）: %s", e)
    except Exception as e:  # noqa: BLE001
        logger.warning("[nl2sql] 记熔断失败（忽略）: %s", e)


def mark_success(leg: str, key: str | None) -> None:
    """一次成功 ⇒ 连续计数、冷却、半开标记**一并清零**（半开试探成功即彻底恢复）。

    ⚠️ 语义是「这次**调用**通了」，⛔ 不是「这次查询结果令用户满意」。
    **绝不抛**。
    """
    try:
        k = _k(leg, key)
        with _lock:
            _fails.pop(k, None)
            _fail_until.pop(k, None)
            _half_open.discard(k)
            _probe_at.pop(k, None)
    except Exception as e:  # noqa: BLE001
        logger.warning("[nl2sql] 清熔断失败（忽略）: %s", e)


def is_open(leg: str, key: str | None) -> bool:
    """只读判定：该键现在是否处于跳闸。⛔ 不改变状态（冷却到期不会在这里转半开）。"""
    try:
        with _lock:
            return _fail_until.get(_k(leg, key), 0.0) > time.monotonic()
    except Exception:  # noqa: BLE001
        return False


def retry_after(leg: str, key: str | None) -> int:
    """还要等几秒（向上取整）。跳闸中 ≥1；未跳闸 = 0。**绝不抛**。"""
    try:
        with _lock:
            left = _fail_until.get(_k(leg, key), 0.0) - time.monotonic()
        return max(1, int(left + 0.999)) if left > 0 else 0
    except Exception:  # noqa: BLE001
        return 0


_MESSAGES = {
    "llm": "模型服务连续失败，查询链路已暂时熔断；本次未调用模型，约 {sec} 秒后自动恢复试探。",
    "execution": "数据库连续执行失败，已暂停对该数据源的查询；本次未执行 SQL，约 {sec} 秒后自动恢复试探。",
}


def open_message(leg: str, seconds: int = 0) -> str:
    """给用户看的**人话原因**（⛔ 不带堆栈、不带内部键）。"""
    sec = max(1, int(seconds or 0))
    return _MESSAGES.get(leg, "查询链路已暂时熔断，约 {sec} 秒后自动恢复试探。").format(sec=sec)


def snapshot() -> dict:
    """管理面/测试用的只读快照。⚠️ 进程内内存 ⇒ 多副本各说各话。**绝不抛**。"""
    try:
        now = time.monotonic()
        with _lock:
            return {
                #: 当前处于跳闸的键（`leg|key`）
                "open": sorted(f"{leg}|{key}" for (leg, key), until in _fail_until.items()
                               if until > now),
                #: `{leg|key: 连续失败次数}`（跳闸中的计数已清零，故通常不含它们）
                "fails": {f"{leg}|{key}": v for (leg, key), v in _fails.items() if v > 0},
            }
    except Exception:  # noqa: BLE001
        return {"open": [], "fails": {}}


def reset() -> None:
    """清空全部熔断态。**给测试用**（进程内单例，用例之间必须隔离）。"""
    with _lock:
        _fails.clear()
        _fail_until.clear()
        _half_open.clear()
        _probe_at.clear()
