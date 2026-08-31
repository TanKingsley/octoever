"""爬虫运行设置 —— env 默认值 + meta 库持久化覆盖 的「有效值」读取。

`crawl_extraction_link` 语义：未在 meta 库覆盖时用 env（CRAWL_EXTRACTION_LINK）；
超管通过 `PUT /crawl/config/extraction_link` 写入后为持久化覆盖（重启不丢、即时生效）。
`crawl_auto_approve`（E4）同构：超管可运行时切换审批流开关。
"""

from __future__ import annotations

from ..config import settings
from ..utils.settings_store import get_override

_LINK_KEY = "crawl_extraction_link"
_AUTO_APPROVE_KEY = "crawl_auto_approve"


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
