"""按租户开通「外部工具」—— 读取、归一与缓存（外部 MCP 客户端 P0b）。

🔴 **本模块是 `utils/tenant_features.py` / `utils/tenant_packs.py` 之后的第三个成员。
它上面挂着两个键，默认值方向**正好相反** —— 这不是笔误，是两件不同的事。**

| 键 | 归一函数 | 缺键含义 | 读不到时回落 | 管的是 |
|---|---|---|---|---|
| `mcp_ext.enabled` | `mcp_ext_on` | **关** | 关 | **授权**：允不允许把本空间数据发给平台外的第三方 |
| `mcp_ext.disabled_skills` | `skills_off` | **全开** | 空集 | **运营裁剪**：平台已决定要用的那批包，本空间不想要哪个 |

**为什么同一个 dict 里两个键方向可以相反**：`enabled` 的键是「**允不允许把数据发给平台外的
第三方**」—— 默认给全 = **给所有存量空间静默开通一个第三方工具面**，没有任何人点过同意
（设计稿 R4：这是全案唯一「写错就变成安全事故」的地方）⇒ 必须**缺键 = 关**。
而 `disabled_skills` 的前提（授权）**已经由 `enabled` 给过**，它只是在这个前提下做裁剪 ⇒
缺键 = 全开，空间自动跟随平台新增的包。

⇒ 🚨 **绝不能把 `enabled` 塞进 `features` 那个 dict、也绝不能写成 `feats.get("mcp_ext", True)`。
`features` 与本键默认值方向相反，合并 = 必然有一边写错。**

🔴 **命名纪律：本模块的函数名一律带 `off` / `disabled`。**
`disabled_skills` 是**停用表**（列出来的才算停用），所以归一函数叫 `skills_off`、
对外读取叫 `mcp_ext_disabled_skills`。**本模块不允许再出现 `skills_on` 这个反义名** ——
留着它的话，读 `loader.py` 里 `in space_disabled` 那一行的人会照名字理解，
把它「修」成 `not in`（静默全关）、写侧同理（静默全开），而两次都不会有任何用例变红。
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


def skills_off(raw: dict | None) -> frozenset[str]:
    """这个空间**停用了**哪些能力包（⑥）。键形状 `<server_id>/<skill_id>`。

    🔴 **这是停用表，不是白名单**：列出来的算停用，**没列出来的一律可用**。
    缺键 / 空数组 / 非数组 / 脏元素 ⇒ 空集 ⇒ **全开**（空间自动跟随平台新增的包）。

    与 `mcp_ext_on` 的严格口径一致：只认字符串元素。但**方向相反** ——
    这里的宽容解读是**多挂一个包**（fail-open），而 `mcp_ext_on` 那边是**静默开通第三方面**。
    方向相反的理由见模块 docstring（授权 vs 运营裁剪）。

    ⚠️ **`isinstance(raw, str)` 必须显式排除**：字符串是序列，`for x in "a/b"` 会**逐字符迭代**
    ⇒ 一个手写的 `"legal/q"` 会被读成 `{"l", "e", "g", ...}`，全是垃圾键。垃圾键在这里是**无害的**
    （匹配不上任何真实包 ⇒ 等于没停用），但那是**碰巧**无害，不是设计意图，所以直接拒掉。

    ⚠️ 只认**字符串元素**（不是"只认恰好 `True`"）：`["a/b", 1, null]` 里非字符串的元素被忽略，
    其余照常生效 —— 不因为一个脏元素就把整张表扔掉（那会让**一次误写静默恢复全部**）。
    """
    if not isinstance(raw, dict):
        return frozenset()
    table = raw.get("disabled_skills")
    if not isinstance(table, list):
        return frozenset()
    return frozenset(k for k in table if isinstance(k, str))


# ── 进程内缓存 ─────────────────────────────────────────────────────────
#
# 🔴 这里**需要** TTL 缓存（与 `tenant_packs` 刻意不缓存的理由相反）：本函数在
# **每一次智能调度问答**的装配路径上（`build_tools` → `external_specs`），
# 不缓存 = 每轮多一次查库。缓存结构与 `tenant_features` 同形，失效同理：
# 显式失效只在单进程成立，TTL 是扩副本后唯一的兜底。
#
# 🔴 **扩副本后 TTL 漂移的方向是 fail-open**：② 是停用表，陈旧副本意味着
# 一个**刚被停用的包在最长 `_TTL` 秒内仍然挂着**（翻转前是反过来：白名单陈旧 =
# 少挂，反而是保守的）。这是本次翻转唯一把「陈旧副本」从保守变成宽松的地方，
# 已知且接受（`docs/agent-cockpit-stage2-risks.md` 那张进程内状态表已同步）。
# 真要收窄只能靠多副本共享失效（⑤ P1 的配额计数落 DB 是同一条路）。

#: `tenant_id -> (到期时刻, 开关, 停用的能力包)`。
#: ⚠️ ⑥ 把它从 2 元组扩成 3 元组（`tests/test_mcp_ext_tenant_switch.py` 有一行**直接构造**
#: 这个元组 —— 那是有意的耦合，跟着改那一行即可）。
#: 🔴 **不另开一个停用表缓存**：两份失效逻辑的症状是"改了停用表要等 45s、
#: 改了 enabled 立刻生效"，而没人会去查为什么。两者同源同失效。
_cache: dict[str, tuple[float, bool, frozenset[str]]] = {}
_TTL = 45.0
_lock = threading.Lock()

#: 读库失败时的回落值。🔴 **两个值必须成对，绝不允许只改一半**：
#: `False`（不开通）配上「空停用集」单独看是**最宽松**的组合（不开通 ⇒ 无所谓，
#: 但万一哪天 `enabled` 那一半被改成 True，空集就意味着**全开**）。
#: 本模块的 fail-closed **完全依赖这两个值同源同败**（同一个 `try`、同一个 `raw`）,
#: `tests/test_mcp_ext_tenant_switch.py` 有一条端到端用例专门钉这件事。
_FAIL_CLOSED: tuple[bool, frozenset[str]] = (False, frozenset())


def _snapshot(tenant_id: str) -> tuple[bool, frozenset[str]]:
    """查一次库，两个值一起拿。**任何异常都回落成 `_FAIL_CLOSED`**（见那个常量）。"""
    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        raw = getattr(t, "mcp_ext", None) if t else None
        return mcp_ext_on(raw), skills_off(raw)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"⚠️ 读取租户外部工具开关失败，按未开通处理: tenant={tenant_id}, err={e}")
        return _FAIL_CLOSED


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


def mcp_ext_disabled_skills(tenant_id: str) -> frozenset[str]:
    """某租户**停用了**哪些能力包（键 `<server_id>/<skill_id>`）。**缺键 = 全开。**

    与 `mcp_ext_enabled` **共用同一次读**（同一条缓存、同一次失效）。

    🔴 **名字里的 `disabled` 是承重的**（见模块 docstring 的命名纪律）：
    调用方全部按「列在这里面的 ⇒ 不挂」来用。
    """
    return _cached(tenant_id)[1]


def invalidate_mcp_ext(tenant_id: str) -> None:
    """写侧调用：admin PUT 改完立即清，免得等满 TTL。

    ⚠️ 一次清**整条**（开关 + 停用表）—— 它们本来就是同一次读出来的。
    """
    with _lock:
        _cache.pop(tenant_id, None)
