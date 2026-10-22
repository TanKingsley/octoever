"""爬虫运行设置 —— env 默认值 + 持久化覆盖 的「有效值」读取。

`crawl_extraction_link` 语义：未在 meta 库覆盖时用 env（CRAWL_EXTRACTION_LINK）；
超管通过 `PUT /crawl/config/extraction_link` 写入后为持久化覆盖（重启不丢、即时生效）。
`crawl_auto_approve`（E4）同构：超管可运行时切换审批流开关。

⚠️ 两套覆盖的**作用域不同**，别混用：
- `crawl_extraction_link` / `crawl_auto_approve` = **平台级**（`platform_settings` 表，超管）；
- `crawl_handoff_window`（合批窗口）= **租户级**（`Tenant.config["crawl_handoff_window"]`，
  空间管理员可调自己的空间）。窗口直接影响本空间模型调用账单，不该由全平台一把定。
"""

from __future__ import annotations

from ..config import settings
from ..utils.settings_store import get_override

_LINK_KEY = "crawl_extraction_link"
_AUTO_APPROVE_KEY = "crawl_auto_approve"

# ═════════════════════════════════════════════════════════════════════
# 联动合批窗口（租户级）
# ═════════════════════════════════════════════════════════════════════

_HANDOFF_WINDOW_KEY = "crawl_handoff_window"

#: 单批上限与消费侧 `_pending(limit=500)` 对齐：配更大也拿不到
HANDOFF_BATCH_MAX = 500
#: 最长等待窗口（24h）——超过它"马上触发"与"永不触发"已经没区别，只会让用户以为坏了
HANDOFF_WAIT_MAX = 86400


def _int_or(value, default: int) -> int:
    """只把 None / 空串当"未提供"。

    🔴 不能用 `value or default`：`min_wait_seconds = 0`（立即触发）是合法配置，
       会被 `or` 静默吃掉，表现为"设了 0 却还在等 5 分钟"。
    """
    if value is None or value == "":
        return int(default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _clean_window(min_batch, min_wait_seconds) -> tuple[int, int]:
    """校验并钳制窗口参数；非法值抛 ValueError（路由转 400，附人话）。"""
    try:
        batch = int(min_batch)
    except (TypeError, ValueError):
        raise ValueError("min_batch 必须是整数")
    try:
        wait = int(min_wait_seconds)
    except (TypeError, ValueError):
        raise ValueError("min_wait_seconds 必须是整数")
    if batch < 1 or batch > HANDOFF_BATCH_MAX:
        raise ValueError(f"min_batch 须在 1~{HANDOFF_BATCH_MAX} 之间")
    if wait < 0 or wait > HANDOFF_WAIT_MAX:
        raise ValueError(f"min_wait_seconds 须在 0~{HANDOFF_WAIT_MAX} 之间")
    return batch, wait


def _default_handoff_window() -> dict:
    return {
        "min_batch": int(settings.crawl_handoff_min_batch),
        "min_wait_seconds": int(settings.crawl_handoff_min_wait_seconds),
    }


def _handoff_window_store():
    """懒构建租户级 store（避免模块加载期把 meta 库依赖拉进轻量设置模块）。"""
    from ..models.base import get_meta_session
    from ..models.core import Tenant as TenantModel
    from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked

    class _HandoffWindowStore(TenantConfigStoreMixin):
        _config_key = _HANDOFF_WINDOW_KEY

        def read(self, tenant_id: str) -> dict:
            # 读路径**不加行锁**：每 tick 都调，FOR UPDATE 只会白占锁
            session = get_meta_session()
            try:
                row = session.query(TenantModel).filter(
                    TenantModel.tenant_id == tenant_id).first()
                cfg = row.config if row is not None else None
                raw = cfg.get(self._config_key) if isinstance(cfg, dict) else None
                return raw if isinstance(raw, dict) else {}
            finally:
                session.close()

        @_config_locked
        def write(self, tenant_id: str, value: dict) -> None:
            session = get_meta_session()
            try:
                row = session.query(TenantModel).filter(
                    TenantModel.tenant_id == tenant_id).first()
                if row is None:
                    raise ValueError(f"空间不存在: {tenant_id}")
                cfg = self._get_config(session, tenant_id)   # 内含 FOR UPDATE，串行化读改写
                cfg[self._config_key] = dict(value)
                self._save_config(session, row, cfg)
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

    return _HandoffWindowStore()


def effective_handoff_window(tenant_id: str) -> dict:
    """联动合批窗口的有效值（租户覆盖优先，缺键回落 env）。

    返回 `{"min_batch": int, "min_wait_seconds": int}`。读失败**一律回落默认**：
    窗口只是节流参数，读不到配置不该让整条联动链停摆。
    """
    default = _default_handoff_window()
    try:
        raw = _handoff_window_store().read(tenant_id)
    except Exception:
        return default
    return {
        "min_batch": _int_or(raw.get("min_batch"), default["min_batch"]),
        "min_wait_seconds": _int_or(raw.get("min_wait_seconds"), default["min_wait_seconds"]),
    }


def set_handoff_window(tenant_id: str, *, min_batch=None, min_wait_seconds=None) -> dict:
    """写租户级窗口覆盖（只写传进来的键，其余保留），返回新有效值。

    非法值抛 ValueError。⚠️ 写入前先合并当前有效值：只传一个键时另一键不该被重置成 env 默认。
    """
    cur = effective_handoff_window(tenant_id)
    batch = cur["min_batch"] if min_batch is None else min_batch
    wait = cur["min_wait_seconds"] if min_wait_seconds is None else min_wait_seconds
    batch, wait = _clean_window(batch, wait)
    _handoff_window_store().write(tenant_id, {"min_batch": batch, "min_wait_seconds": wait})
    return {"min_batch": batch, "min_wait_seconds": wait}


def _as_bool(value: str) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def effective_extraction_link() -> bool:
    """爬虫→抽取引擎联动的有效开关值：持久化覆盖优先，否则回退 env 默认。"""
    override = get_override(_LINK_KEY)
    if override is None:
        return bool(settings.crawl_extraction_link)
    return _as_bool(override)


def set_extraction_link(enabled: bool) -> bool:
    """写入持久化覆盖，返回新有效值。"""
    from ..utils.settings_store import set_override
    set_override(_LINK_KEY, "true" if enabled else "false")
    return enabled


def effective_auto_approve() -> bool:
    """审批流开关的有效值：True=合规检查通过后自动批准（免人工）；False=走完整审批流。"""
    override = get_override(_AUTO_APPROVE_KEY)
    if override is None:
        return bool(settings.crawl_auto_approve)
    return _as_bool(override)


def set_auto_approve(enabled: bool) -> bool:
    """写入持久化覆盖，返回新有效值。"""
    from ..utils.settings_store import set_override
    set_override(_AUTO_APPROVE_KEY, "true" if enabled else "false")
    return enabled
