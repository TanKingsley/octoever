"""平台级键值设置存储（meta 库 platform_settings 表）。

语义：`get_override(key)` 返回 None 表示未覆盖 → 调用方回退 env 默认值；
`set_override(key, value)` 写入持久化覆盖（重启不丢），供运行时 API 开关使用。
"""

from __future__ import annotations

import logging
from datetime import datetime

from ..models.base import get_meta_session
from ..models.core import PlatformSetting

logger = logging.getLogger(__name__)


def get_override(key: str) -> str | None:
    """读取持久化覆盖值；不存在返回 None（未覆盖）。异常降级返回 None，不冒泡。"""
    try:
        session = get_meta_session()
        try:
            row = session.query(PlatformSetting).filter(PlatformSetting.setting_key == key).first()
            return row.value if row else None
        finally:
            session.close()
    except Exception:
        logger.warning("settings_store.get_override(%s) 失败（回退默认）", key)
        return None


def set_override(key: str, value: str) -> None:
    """写入/更新持久化覆盖值（upsert）。"""
    set_overrides({key: value})


def set_overrides(values: dict[str, str]) -> None:
    """批量 upsert，**一次 commit**。平台配置页一批多条时用它：
    逐条 commit 会在中途失败时留下"只改了一半"的库（比 400 更难查）。"""
    if not values:
        return
    session = get_meta_session()
    try:
        for key, value in values.items():
            row = session.query(PlatformSetting).filter(
                PlatformSetting.setting_key == key).first()
            if row:
                row.value = value
                row.updated_at = datetime.now()
            else:
                session.add(PlatformSetting(setting_key=key, value=value,
                                            updated_at=datetime.now()))
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def delete_override(key: str) -> None:
    """删除覆盖行（「恢复默认值」的唯一路径；不存在也算成功）。"""
    session = get_meta_session()
    try:
        session.query(PlatformSetting).filter(PlatformSetting.setting_key == key).delete()
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ═════════════════════════════════════════════════════════════════════
# 巡检去重账本（D10：与「配置覆盖」语义分离 + 强制前缀治理）
#
# platform_settings 一张表服务两类语义：
#   1) 配置覆盖 —— get_override/set_override：键是持久化开关（None=未覆盖→回退 env）；
#   2) 巡检去重账本 —— 本组函数：键是「当日已告警」临时标记，前缀固定 `crawl_patrol:`。
# 账本键一律经 ledger_key() 拼装、is_marked()/mark() 读写，读写侧都校验前缀，
# 杜绝把配置覆盖键当账本键误读（语义错位）、或任意拼裸键污染命名空间。
# ═════════════════════════════════════════════════════════════════════

_LEDGER_PREFIX = "crawl_patrol:"


def ledger_key(scope: str, tenant_id: str | None, day: str) -> str:
    """账本键统一拼装：`crawl_patrol:{scope}[:{tenant}]:{day}`（磁盘=平台级不带租户）。

    scope/day 必须非空——缺日的账本键永不过期、空 scope 拼出畸形前缀，都不放行。
    """
    if not scope or not day:
        raise ValueError("ledger_key 的 scope 与 day 均不可为空")
    mid = f"{scope}:{tenant_id}" if tenant_id else scope
    return f"{_LEDGER_PREFIX}{mid}:{day}"


def is_marked(key: str) -> bool:
    """账本键已置位（当日已告警）？只接受 `crawl_patrol:` 前缀，防把配置键当账本读。"""
    _check_ledger_key(key)
    return get_override(key) is not None


def mark(key: str) -> None:
    """写账本标记（当日已告警）。只接受 `crawl_patrol:` 前缀。"""
    _check_ledger_key(key)
    set_override(key, "1")


def _check_ledger_key(key: str) -> None:
    if not key.startswith(_LEDGER_PREFIX):
        raise ValueError(f"账本键须以 {_LEDGER_PREFIX!r} 开头（防与配置覆盖键混用）: {key}")
