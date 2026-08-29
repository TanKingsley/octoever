"""爬虫运行设置 —— env 默认值 + meta 库持久化覆盖 的「有效值」读取。

`crawl_extraction_link` 语义：未在 meta 库覆盖时用 env（CRAWL_EXTRACTION_LINK）；
超管通过 `PUT /crawl/config/extraction_link` 写入后为持久化覆盖（重启不丢、即时生效）。
"""

from __future__ import annotations

from ..config import settings
from ..utils.settings_store import get_override

_LINK_KEY = "crawl_extraction_link"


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
