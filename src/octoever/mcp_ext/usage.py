"""外部工具的**调用记录 + 每日硬配额**（P1）。

口径与 `crawl/quota.py` 一致：每日调用量 = 当天（**本地自然日** 00:00 起）
`mcp_ext_calls` 的行数。`mcp_ext_quota_daily_calls=0` → 每日无限（默认，行为零变化）。

## 🔴 三处必须同时到位才等于「0 = 无限」

crawl 就是这样协作的（`quota.py:23` + `:35-36` + `config.py:185`），少一处就变成
「默认把外部工具全关掉」：

1. `daily_calls()` 把配置归一化到 `>= 0`；
2. `remaining()` 里 `cap <= 0 ⇒ None`（**None 才是"无限"**，不是 0）；
3. 配置项默认值是 `0`。

## 🔴 读失败一律 fail-open

`external_specs` 是**同步且绝不抛**的（`agent/tools.py:321` 的承重墙）。
所以本模块每个函数的异常都吞成「没超配额，照常装配」。

这是**有意**的方向：配额是**成本**控制，不是**安全**控制 —— 安全那道是 §5.1 的 SSRF
闸门（`guard.py` / `_handler`），离这条路径很远、不受影响。
反过来的方向（库一抖就把所有空间的外部工具静默关掉）正是设计稿 §7.5 要避免的
「什么都没发生，只能翻日志」。

## 计数点与口径

- **成功失败都记**：配额是「调用量」口径，不是「成功率」口径。
  ⚠️ 所以 `ok` 列**绝不参与任何配额判定**（见 `models/mcp_ext.py`）。
- **只有真的拨号出去的才记**：被 `guard` 拦下 / 被 `pre_check` 拒绝的没出网，
  记了就成「安全闸门在吃配额」。落点在 `loader._handler` 的 `finally`、且在 guard 之后。
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, time as dtime

from ..config import settings

logger = logging.getLogger(__name__)


def _new_id() -> str:
    """12 位 id，与 `agent_*` / `crawl_*` 表的 `String(12)` 主键同款。"""
    return secrets.token_hex(6)


def daily_calls() -> int:
    """每日调用配额（次）：>0 表示启用，0 = 每日无限。"""
    try:
        return max(0, int(settings.mcp_ext_quota_daily_calls or 0))
    except Exception:  # noqa: BLE001 —— 配置坏掉不该让装配层炸
        return 0


def per_server_calls() -> int:
    """单个外部服务的每日配额（次）：0 = 无限。"""
    try:
        return max(0, int(settings.mcp_ext_quota_per_server_calls or 0))
    except Exception:  # noqa: BLE001
        return 0


def _today_start() -> datetime:
    """今日 00:00（**本地**，与 `crawl/runs_store._sum_fetched_today` 同一口径）。"""
    return datetime.combine(datetime.now().date(), dtime.min)


def _count(tenant_id: str, server_id: str | None = None) -> int:
    """本租户今日已记的调用数（可选按 server 收窄）。🔴 异常 ⇒ 0（fail-open）。"""
    from sqlalchemy import func

    from ..models.base import get_meta_session
    from ..models.mcp_ext import McpExtCall

    session = get_meta_session()
    try:
        q = session.query(func.count(McpExtCall.id)).filter(
            McpExtCall.tenant_id == tenant_id,
            McpExtCall.started_at >= _today_start(),
        )
        if server_id is not None:
            q = q.filter(McpExtCall.server_id == server_id)
        return int(q.scalar() or 0)
    finally:
        session.close()


def used_today(tenant_id: str) -> int:
    """今天已调用次数。🔴 读失败 ⇒ 0（fail-open，见模块 docstring）。"""
    try:
        return _count(tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("[mcp_ext] 读当日调用量失败（按 0 处理）: %s", e)
        return 0


def used_today_by_server(tenant_id: str, server_id: str) -> int:
    """今天该 server 已被调用次数。🔴 读失败 ⇒ 0。"""
    try:
        return _count(tenant_id, server_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("[mcp_ext] 读当日服务调用量失败（按 0 处理）: %s", e)
        return 0


def used_today_all() -> int:
    """今天**全平台**的调用次数合计（跨租户）—— 管理面展示用。

    🔴 它**不是**配额判据（配额一律按租户，见 `within`）。管理面那一屏是平台级的，
    摆某个空间的配额是苹果比橘子，所以那里只报这个总量。
    读失败 ⇒ 0（纯展示，不值得打断管理面）。
    """
    from sqlalchemy import func

    from ..models.base import get_meta_session
    from ..models.mcp_ext import McpExtCall

    try:
        session = get_meta_session()
        try:
            return int(session.query(func.count(McpExtCall.id)).filter(
                McpExtCall.started_at >= _today_start()).scalar() or 0)
        finally:
            session.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("[mcp_ext] 读平台当日调用量失败（按 0 处理）: %s", e)
        return 0


def remaining(tenant_id: str) -> int | None:
    """当日剩余可调用次数；**None = 每日无限**（配额未启用）。

    🔴 `None` 与 `0` 是两件事：`0` = 额度用尽（**不装配**），`None` = 不启用配额（照常装配）。
    写成 `return cap - used` 会让"未启用"在 `<= 0` 判断下变成"全部停掉"。
    """
    cap = daily_calls()
    if cap <= 0:
        return None
    return max(0, cap - used_today(tenant_id))


def within(tenant_id: str) -> bool:
    """本租户今日**还有额度**吗？装配层的闸门。

    🔴 **失败 open** —— 注意这里**不**复用 `remaining()`：后者自己吞异常返回 0，
    而 `0 > 0` 是假 ⇒ 会把「读库失败」判成「额度用尽」，方向正好反了。
    所以这里直接调会抛的 `_count`，让异常走到 `except` 那条放行分支。
    """
    try:
        cap = daily_calls()
        if cap <= 0:
            return True                      # 未启用配额（0 = 无限）
        return _count(tenant_id) < cap
    except Exception as e:  # noqa: BLE001 —— 见模块 docstring：成本控制不 fail-closed
        logger.warning("[mcp_ext] 配额判定失败（按放行处理）: %s", e)
        return True


def server_within(tenant_id: str, server_id: str) -> bool:
    """该 server 今日还有额度吗？🔴 同样失败 open（理由同上，同样不复用吞异常的包装）。"""
    try:
        cap = per_server_calls()
        if cap <= 0:
            return True
        return _count(tenant_id, server_id) < cap
    except Exception as e:  # noqa: BLE001
        logger.warning("[mcp_ext] 服务配额判定失败（按放行处理）: %s", e)
        return True


def record(tenant_id: str, server_id: str, tool: str, ok: bool, elapsed_ms: int) -> None:
    """记一次**真的拨号出去**的调用。🔴 **绝不抛**（调用点在 `_handler` 的 `finally`）。

    成功失败都记 —— 配额是调用量口径（见模块 docstring）。
    """
    try:
        from ..models.base import get_meta_session
        from ..models.mcp_ext import McpExtCall

        session = get_meta_session()
        try:
            session.add(McpExtCall(
                id=_new_id(),
                tenant_id=tenant_id,
                server_id=(server_id or "")[:24],
                tool=(tool or "")[:128],
                ok=bool(ok),
                elapsed_ms=int(elapsed_ms),
                started_at=datetime.now(),
            ))
            session.commit()
        finally:
            session.close()
    except Exception as e:  # noqa: BLE001 —— 记账失败绝不能让调用结果丢失
        logger.warning("[mcp_ext] 记外部调用失败（忽略，可能少计一次配额）: %s", e)
