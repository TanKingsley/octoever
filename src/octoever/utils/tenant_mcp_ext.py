"""按租户开通「外部工具」—— 读取、归一与缓存（外部 MCP 客户端 P0b）。

🔴 **本模块是 `utils/tenant_features.py` / `utils/tenant_packs.py` 之后的第三个成员，
默认值方向与 `tenant_features` 相反、与 `tenant_packs` 相同：缺键 = 关。**

| | `features_of` | `packs_of` | **`mcp_ext_on`** |
|---|---|---|---|
| 缺键含义 | 开（全模块可用） | 未安装（空集） | **未开通** |
| 读不到时回落 | 全开 | 空集 | **关** |

**为什么这里是「缺键 = 关」**，而 `features` 那边必须是「缺键 = 开」：
`features` 的键是「**系统给这个客户开了什么模块**」，缺键是升级前的历史行，
默认给全最多是"多给了"；而本键是「**允不允许把数据发给平台外的第三方**」——
默认给全 = **给所有存量空间静默开通一个第三方工具面**，没有任何人点过同意
（设计稿 R4：这是全案唯一「写错就变成安全事故」的地方）。

⇒ 🚨 **绝不能把它塞进 `features` 那个 dict、也绝不能写成 `feats.get("mcp_ext", True)`。
两者默认值方向相反，合并 = 必然有一边写错。**
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)


def mcp_ext_on(raw: dict | None) -> bool:
    """把库里读到的原始值归一成开关。**缺键 / 非 dict / 值畸形 ⇒ 关**（fail-closed）。

    只认显式的真值：`{"enabled": true}`。其余一切（NULL / `{}` / 脏 JSON / `{"enabled": "yes"}`）
    都当未开通 —— 这里没有"宽容解读"的余地，宽容的方向是**把数据发给第三方**。
    """
    if not isinstance(raw, dict):
        return False
    return raw.get("enabled") is True


# ── 进程内缓存 ─────────────────────────────────────────────────────────
#
# 🔴 这里**需要** TTL 缓存（与 `tenant_packs` 刻意不缓存的理由相反）：本函数在
# **每一次智能调度问答**的装配路径上（`build_tools` → `external_specs`），
# 不缓存 = 每轮多一次查库。缓存结构与 `tenant_features` 同形，失效同理：
# 显式失效只在单进程成立，TTL 是扩副本后唯一的兜底。

_cache: dict[str, tuple[float, bool]] = {}
_TTL = 45.0
_lock = threading.Lock()


def mcp_ext_enabled(tenant_id: str) -> bool:
    """某租户是否开通了外部工具。**缺键 = 关**（见模块 docstring）。"""
    now = time.monotonic()
    hit = _cache.get(tenant_id)
    if hit and hit[0] > now:
        return hit[1]
    value = _load(tenant_id)
    with _lock:
        _cache[tenant_id] = (now + _TTL, value)
    return value


def invalidate_mcp_ext(tenant_id: str) -> None:
    """写侧调用：admin PUT 改完立即清，免得等满 TTL。"""
    with _lock:
        _cache.pop(tenant_id, None)


def _load(tenant_id: str) -> bool:
    """查库读原始值。**任何异常都回落成「关」** —— 读不到 ≠ 已开通。

    ⚠️ 与 `tenant_features._load_features` 的回落方向**相反**且**必须相反**：
    那边读不到按"全开"（关掉客户模块比多给严重），这边读不到按"关"
    （多发数据给第三方比少发严重）。
    """
    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        return mcp_ext_on(getattr(t, "mcp_ext", None) if t else None)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"⚠️ 读取租户外部工具开关失败，按未开通处理: tenant={tenant_id}, err={e}")
        return False
