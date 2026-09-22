"""按租户的「技能」记录（触发式提示词片段）—— 读取、归一、缓存与写入。

🔴 **本模块与另外两个是「同形」的一族，改任何一个都要同时看另外两个：**

| | `tenant_features.features_of` | `tenant_packs.packs_of` | **本模块 `skills_of`** |
|---|---|---|---|
| 键是什么 | 系统**能**做什么 | 已经灌入了什么**内容** | 启用了哪些**提示词片段** |
| **缺键含义** | **开** | **未安装** | **未启用** |
| 读不到时回落 | 全开 | 空集 | **空集** |
| 写侧 | 按键合并 | 按键合并 + `remove_skill_packs` | 按键合并 + `remove_skills` |

🔴 **`skills` 与 `skill_packs` 方向相同，与 `features` 相反。**
`features` 缺键 = 开是因为「漏关一个模块」会立刻被发现；而这里的「多注入一段指令」
是**静默**的 —— 用户不会看到提示词，只会觉得 AI 答得怪。所以空输入必须给空。
⇒ **绝不能**把 `skills_of` 写成 `features_of` 的调用，也**绝不能**共用缓存。

🔴 **为什么本模块有 TTL 缓存而 `tenant_packs` 刻意没有。**
`get_skills` 跑在**每次 NL2SQL 查询的主路径**上（`api/pipeline.py` 拼提示词时），
而 `get_packs` 只在装卸页面读一次。热路径不能每请求查一次库 ——
尤其 `SemanticResolver.resolve()` 本身已是**同步**调用（无 `await`、无线程池），
再叠一次同步 DB 往返就是往既有的病灶上加刀。故照抄 `tenant_features` 的缓存位形。
"""

from __future__ import annotations

import logging
import threading
import time

logger = logging.getLogger(__name__)


def skills_of(raw: dict | None) -> dict:
    """把库里读到的原始 dict 归一成「技能记录集」。

    🔴 **缺键 = 无技能生效**（空集）。与 `tenant_features.features_of` 的「缺键 = 开」
    **相反**，与 `tenant_packs.packs_of` **相同**。
    本函数**故意只做浅拷贝、不做填充** —— 没有「默认技能」这种东西，空就是空。

    非 dict（NULL / 脏 JSON / 老行里的字符串）一律当空集：读不懂 ≠ 启用了东西。
    未知键原样保留（前向兼容：将来多出来的记录字段不该被旧代码丢掉）。
    """
    return dict(raw) if isinstance(raw, dict) else {}


# ── 进程内缓存 ─────────────────────────────────────────────────────────
#
# 🔴 TTL 是必须的，不是可选的（同 `tenant_features` 的论证）：
# 显式失效（`invalidate_skills`）只在**单进程**下成立。本仓目前就是单进程设计
# （已有明确记录：「任务终止是进程内语义，扩 worker/副本前须先补跨进程终止」）。
# **一旦扩副本，写侧的清缓存只会清到「处理那个请求的副本」**，其余副本上的技能
# 会永远保持旧值 —— 不报错、不崩，只是静默失效。TTL 是唯一的兜底。
#
# ⇒ 本方案给「扩副本」又加了一条前置条件（与 `tenant_features.py` 里那份清单并列）。

_skills_cache: dict[str, tuple[float, dict]] = {}
_TTL = 45.0
_lock = threading.Lock()


def get_skills(tenant_id: str) -> dict:
    """取某租户的技能记录（原始形状，判定请用 `skills.manifest.skill_from_record`）。

    热路径，走进程内缓存。返回**浅拷贝** —— 调用方拿到的是自己的 dict，
    就地改它不会污染缓存（缓存里存的是「库里长什么样」，不是「调用方想让它长什么样」）。
    """
    now = time.monotonic()
    hit = _skills_cache.get(tenant_id)
    if hit and hit[0] > now:
        return dict(hit[1])
    skills = _load_skills(tenant_id)
    with _lock:
        _skills_cache[tenant_id] = (now + _TTL, skills)
    return dict(skills)


def invalidate_skills(tenant_id: str) -> None:
    """写侧调用：改完立即清，免得等满 TTL（`invalidate_features` 同款）。

    🔴 **写路径必须调它。** 只靠 TTL 的话，用户点完保存要等最多 45 秒才生效 ——
    在有缓存之前这是「立即生效」，加了缓存反而变成「有时候没反应」。
    """
    with _lock:
        _skills_cache.pop(tenant_id, None)


def _load_skills(tenant_id: str) -> dict:
    """查库读原始 skills 并归一。

    任何异常（表缺列、连接失败、租户不存在）都回落成**空集**：
    「读不到」不等于「启用了」，宁可少注入一段指令也不能让查询本身失败。
    """
    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        return skills_of(getattr(t, "skills", None) if t else None)
    except Exception as e:
        logger.warning(f"⚠️ 读取租户技能失败，按无技能处理: tenant={tenant_id}, err={e}")
        return {}


def save_skill_record(tenant_id: str, skill_id: str, record: dict) -> dict:
    """写入/覆盖一条技能记录，并**立即失效缓存**。

    走 `TenantStore.update()` 的**按键合并**语义：写 B 技能不会影响已存的 A 技能。

    ⚠️ **已知的并发丢更新**（与 ④ 技能包同款，已接受）：两个管理员同时保存时，
    两边的「读—改—写」可能互相覆盖，丢掉其中一个键。频率极低（人工操作），
    代价是「某条技能显示没保存」，重存即可。为此引入行锁不划算。
    """
    from .tenant_store import get_tenant_store

    store = get_tenant_store()
    if store.get(tenant_id) is None:
        # 🔴 **租户行不存在时必须补一行，不能静默跳过写入。**
        # `TenantStore.update()` 在租户行缺失时返回 None（**静默不写**）——
        # 表现是「点了保存、接口 200、刷新后技能不见了」，用户会反复重试。
        # 这不是假想：用户先于租户行存在（`UserStore.create(..., tenant_id)`
        # 不建租户行）是常态，`TenantStore.list_all()` 早已用同一手法兜过默认空间。
        store.create(tenant_id, tenant_id)

    store.update(tenant_id, skills={skill_id: record})
    invalidate_skills(tenant_id)
    return record


def remove_skill_record(tenant_id: str, skill_id: str) -> bool:
    """删掉一条技能记录，并立即失效缓存。记录本来不存在时返回 False。

    🔴 必须走 `TenantStore.remove_skills()`（只做 `pop` 的专用方法）：
    `update()` 的语义是按键合并，**删不掉键** —— 塞一个 `None` 值只会留下一个
    值为 None 的键，下游仍判定「存在」，表现是**删完刷新又回来了**。
    """
    from .tenant_store import get_tenant_store

    store = get_tenant_store()
    tenant = store.get(tenant_id)
    existed = skill_id in skills_of(getattr(tenant, "skills", None) if tenant else None)
    result = store.remove_skills(tenant_id, [skill_id])
    if result is not None:
        invalidate_skills(tenant_id)
    return existed
