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
    session = get_meta_session()
    try:
        row = session.query(PlatformSetting).filter(PlatformSetting.setting_key == key).first()
        if row:
            row.value = value
            row.updated_at = datetime.now()
        else:
            session.add(PlatformSetting(setting_key=key, value=value, updated_at=datetime.now()))
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
