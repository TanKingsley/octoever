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


def skills_on(raw: dict | None) -> frozenset[str]:
    """这个空间勾选了哪些**能力包**（⑥）。键形状 `<server_id>/<skill_id>`。

    🔴 **与 `mcp_ext_on` 同一条严格口径**：只认值**恰好是 `True`** 的条目。
    这里**绝不能用 `bool(v)`** —— 理由与模块 docstring 那条同源，而且这里更险：
    2026-09-22 撤下的旧「技能」功能曾在 `tenants.skills` 列里写过 **dict 值**，
    而宽容解读的方向是**静默开通一个第三方工具面**。`{"a/b": {}}` / `{"a/b": "true"}`
    / `{"a/b": 1}` 一律**不算**勾选。

    ⚠️ 与 `mcp_ext_on` 一样是**缺键 = 关**：升级到 ⑥ 之后，已开通外部工具的空间
    能力包数为 **0**，要逐个勾选。这是 fail-closed 的方向（不是 bug），
    且 `empty_toolset_reason` 有一支专门把这件事说成人话（否则表现为"什么都没有"）。
    """
    if not isinstance(raw, dict):
        return frozenset()
    table = raw.get("skills")
    if not isinstance(table, dict):
        return frozenset()
    return frozenset(k for k, v in table.items() if isinstance(k, str) and v is True)


# ── 进程内缓存 ─────────────────────────────────────────────────────────
#
# 🔴 这里**需要** TTL 缓存（与 `tenant_packs` 刻意不缓存的理由相反）：本函数在
# **每一次智能调度问答**的装配路径上（`build_tools` → `external_specs`），
# 不缓存 = 每轮多一次查库。缓存结构与 `tenant_features` 同形，失效同理：
# 显式失效只在单进程成立，TTL 是扩副本后唯一的兜底。

#: `tenant_id -> (到期时刻, 开关, 勾选的能力包)`。
#: ⚠️ ⑥ 把它从 2 元组扩成 3 元组（`tests/test_mcp_ext_tenant_switch.py` 有一行**直接构造**
#: 这个元组 —— 那是有意的耦合，跟着改那一行即可）。
#: 🔴 **不另开一个 skills 缓存**：两份失效逻辑的症状是"改了 skills 要等 45s、
#: 改了 enabled 立刻生效"，而没人会去查为什么。两者同源同失效。
_cache: dict[str, tuple[float, bool, frozenset[str]]] = {}
_TTL = 45.0
_lock = threading.Lock()


def _snapshot(tenant_id: str) -> tuple[bool, frozenset[str]]:
    """查一次库，两个值一起拿。**任何异常都回落成「关 + 空集」**（见 `_load`）。"""
    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        raw = getattr(t, "mcp_ext", None) if t else None
        return mcp_ext_on(raw), skills_on(raw)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"⚠️ 读取租户外部工具开关失败，按未开通处理: tenant={tenant_id}, err={e}")
        return False, frozenset()


def _cached(tenant_id: str) -> tuple[bool, frozenset[str]]:
    now = time.monotonic()
    hit = _cache.get(tenant_id)
    if hit and hit[0] > now:
        return hit[1], hit[2]
    enabled, skills = _snapshot(tenant_id)
    with _lock:
        _cache[tenant_id] = (now + _TTL, enabled, skills)
    return enabled, skills


def mcp_ext_enabled(tenant_id: str) -> bool:
    """某租户是否开通了外部工具。**缺键 = 关**（见模块 docstring）。

    🔴 **签名与语义一字不许改**：`tests/test_mcp_ext_adapter.py` 靠
    `monkeypatch.setattr(loader, "mcp_ext_enabled", ...)` 来关这道闸 ——
    换成"从别处读"会让那一整批用例变成**空用例**（永远绿，且测不到东西）。
    """
    return _cached(tenant_id)[0]


def mcp_ext_skills(tenant_id: str) -> frozenset[str]:
    """某租户勾选了哪些能力包（键 `<server_id>/<skill_id>`）。**缺键 = 关。**

    与 `mcp_ext_enabled` **共用同一次读**（同一条缓存、同一次失效）。
    """
    return _cached(tenant_id)[1]


def invalidate_mcp_ext(tenant_id: str) -> None:
    """写侧调用：admin PUT 改完立即清，免得等满 TTL。

    ⚠️ 一次清**整条**（开关 + 能力包）—— 它们本来就是同一次读出来的。
    """
    with _lock:
        _cache.pop(tenant_id, None)
