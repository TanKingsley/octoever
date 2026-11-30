"""按租户能力开关（商业分层）—— 读取、归一与缓存。

设计见 docs/archive/tenant-capability-design.md。三句话版本：

1. `tenants.features` 是 `{模块键: bool}`，模块键**直接复用**成本模块的
   `MODULE_TYPES`（`nl2sql` / `extraction` / `crawl` / `agent`），不另起一套 ——
   保证「计费口径 / 能力口径 / 前端 tab」对**业务模块**永远是同一组字符串。
   🔴 **2026-10-06（方向 B）从 `RECORD_TYPES` 收窄到 `MODULE_TYPES`**：原本派生自
   `RECORD_TYPES`，而后者是**计费口径**、含 `agent_memory` 这种辅助性归属 ⇒
   加一个计费口径就会**顺带长出一个能力开关**。那个开关当时没有任何消费点，
   却在 `describe_capabilities` 里对模型播报「长期记忆：未开通」——**是句假话**。
   两者不是一个集合，判据见 `cost/store.py::MODULE_TYPES` 上面那段。
2. 🔴 **缺键 = 开**。存量租户读出来是 `{}`（老行没有 features 值）。若按「缺键 = 关」判定，
   升级瞬间所有客户的三个模块会一起消失。这是全案唯一的致命失败模式（设计稿 §4.3 / R7）。
3. 本模块**不判「谁有权改」**，只管「这个租户开通了什么」；写侧入口在 admin/tenant_routes.py。
"""

from __future__ import annotations

import logging
import threading
import time

from ..cost.store import MODULE_TYPES

logger = logging.getLogger(__name__)

# 🔴 默认值 = 全开。DEFAULT_FEATURES 与 features_of() 是两层保险，缺一不可：
# 前者给「列刚加、值还是 NULL」的读，后者给「dict 里少某几个键」的读。
# ⚠️ 派生自 `MODULE_TYPES`（业务模块），**不是** `RECORD_TYPES`（计费口径）——
#    见文件头第 1 条：后者含 `agent_memory` 这类没有用户动作的辅助归属。
DEFAULT_FEATURES: dict[str, bool] = {k: True for k in MODULE_TYPES}


def features_of(raw: dict | None) -> dict:
    """把库里读到的原始 dict 归一成「所有键都出现」的完整形状。

    - **缺键 → True（开）**
    - 非布尔值 → 归一成 bool（历史手写 JSON 里可能是 0/1/"true"）
    - 未知键 → 原样保留（前向兼容：将来新增的模块键不该被旧代码丢掉）

    归一在服务端收口，前端只读不算（设计稿 §5.2）：前端若也做一份「缺键=开」的推断，
    就有两份默认值实现，迟早在某个版本分叉。
    """
    out = dict(DEFAULT_FEATURES)
    for k, v in (raw or {}).items():
        out[k] = bool(v)
    return out


# ── 进程内缓存 ─────────────────────────────────────────────────────────
#
# 🔴 TTL 是必须的，不是可选的。
# 显式失效（invalidate_features）只在**单进程**下成立：本仓目前就是单进程设计
# （已有明确记录：「任务终止是进程内语义，扩 worker/副本前须先补跨进程终止」）。
# **一旦扩副本，写侧的清缓存只会清到「处理那个 PUT 请求的副本」，其余副本上的开关
# 会永远保持旧值** —— 不报错、不崩，只是静默失效。TTL 是唯一的兜底。
#
# ⇒ 本方案给「扩副本」又加了一条前置条件（与既有的跨进程终止并列）。

_features_cache: dict[str, tuple[float, dict]] = {}
_TTL = 45.0
_lock = threading.Lock()


def get_features(tenant_id: str) -> dict:
    """取某租户的能力开关（全量、所有键都出现）。热路径，走进程内缓存。"""
    now = time.monotonic()
    hit = _features_cache.get(tenant_id)
    if hit and hit[0] > now:
        return hit[1]
    feats = _load_features(tenant_id)
    with _lock:
        _features_cache[tenant_id] = (now + _TTL, feats)
    return feats


def is_enabled(tenant_id: str, module: str) -> bool:
    """单模块判据。未知模块名回落「开」—— 判定不了就不该拦。"""
    return get_features(tenant_id).get(module, True)


def report_modules_ok(tenant_id: str, requires_modules=()) -> bool:
    """报告能不能跑：归属入口（agent 或 investigation）+ 模板依赖。

    🔴 研判模块**内置数据取数能力**：只开 investigation 时，把
    `requires_modules` 里的 `nl2sql` 视为已满足。否则「单卖研判」连一份
    出厂报告都出不来 —— 那不是模块拆分，而是把报告拆死了。
    """
    owner = is_enabled(tenant_id, "agent") or is_enabled(tenant_id, "investigation")
    if not owner:
        return False
    investigation = is_enabled(tenant_id, "investigation")
    for module in requires_modules or ():
        if module == "nl2sql" and investigation:
            continue
        if not is_enabled(tenant_id, module):
            return False
    return True


def invalidate_features(tenant_id: str) -> None:
    """写侧调用：admin PUT 改完立即清，免得等满 TTL。"""
    with _lock:
        _features_cache.pop(tenant_id, None)


def _load_features(tenant_id: str) -> dict:
    """查库读原始 features 并归一。

    任何异常（表缺列、连接失败、租户不存在）都**回落成「全开」**：
    「读不到」不等于「没开通」，宁可放行也不能把客户整个模块关掉。
    """
    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        return features_of(getattr(t, "features", None) if t else None)
    except Exception as e:
        logger.warning(f"⚠️ 读取租户能力失败，按全开处理: tenant={tenant_id}, err={e}")
        return dict(DEFAULT_FEATURES)
