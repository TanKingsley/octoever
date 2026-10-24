"""按租户的技能包装载记录（④ 技能包）—— 读取、归一与写入。

设计见 docs/archive/skill-pack-design.md。

🔴 **本模块与 `utils/tenant_features.py` 是「同形反义」的一对，改任何一个都要同时看另一个：**

| | `tenant_features.features_of` | `tenant_packs.packs_of` |
|---|---|---|
| 缺键含义 | **开**（全模块可用） | **未安装**（空集） |
| 读不到时回落 | 全开（`DEFAULT_FEATURES`） | 空集（`{}`） |
| 写侧 | 按键合并 | 按键合并 + 专用 `remove_skill_packs`（卸载要能删键） |

**为什么方向必须相反。** `features` 的键是「**系统能做什么**」：缺键意味着没人表过态，
默认给全（否则升级瞬间把客户三个模块全关掉，立刻被发现、后果可见）。
`skill_packs` 的键是「**已经往租户里灌了什么内容**」：缺键意味着没人装过，
默认给空（否则升级瞬间给所有租户灌入全部行业术语，静默污染语义层，
可能几周后才有人发现某个查询被错误的术语映射带偏）。两次后果**不对称**，
所以两处的默认值必须相反 —— 这正是设计稿 R1/R2 的落地。
🔴 因此**绝不能**把它们合并成同一个 dict，也**绝不能**把 `packs_of` 写成 `features_of` 的调用。
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)


def packs_of(raw: dict | None) -> dict:
    """把库里读到的原始 dict 归一成「已装记录」。

    🔴 **缺键 = 未安装**（空集）。与 `tenant_features.features_of` 的「缺键 = 开」**相反**，
    写反 = 升级即给所有租户灌入全部术语（R1）。本函数**故意只做浅拷贝、不做填充** ——
    没有「默认包」这种东西，空就是空。

    非 dict（NULL / 脏 JSON / 老行里的字符串）一律当空集处理：读不懂 ≠ 装了东西。
    未知键原样保留（前向兼容：将来多出来的记录字段不该被旧代码丢掉）。
    """
    return dict(raw) if isinstance(raw, dict) else {}


def is_installed(tenant_id: str, pack_id: str) -> bool:
    return pack_id in get_packs(tenant_id)


def installed_version(tenant_id: str, pack_id: str) -> str:
    """取已装的版本号；未装或记录形状不对时返回空串。"""
    rec = get_packs(tenant_id).get(pack_id)
    if isinstance(rec, dict):
        return str(rec.get("version") or "")
    # 老式/手写的裸值（`{"finance": "1.0.0"}`）：宽容地当版本串读，不当成未安装。
    return str(rec) if isinstance(rec, str) else ""


def get_packs(tenant_id: str) -> dict:
    """取某租户的装载记录（可能缺键，判定请用 `is_installed` / `installed_version`）。

    🔴 **刻意不建 TTL 缓存**（与 `get_features` 不同）。理由：这里不是热路径
    （只在技能包列表 / 装卸时读），而缓存会引入 ① 那套「扩副本后写侧清不到别的副本」的问题。
    少一个缓存 = 少一条扩副本前置条件。真需要时再加。
    """
    try:
        from .tenant_store import get_tenant_store

        t = get_tenant_store().get(tenant_id)
        return packs_of(getattr(t, "skill_packs", None) if t else None)
    except Exception as e:
        # 与 _load_features 的回落方向**相反**：读不到 = 没装，而不是「全装」。
        logger.warning(f"⚠️ 读取租户技能包失败，按未安装处理: tenant={tenant_id}, err={e}")
        return {}


def record_install(tenant_id: str, pack_id: str, version: str, by: str = "") -> dict:
    """登记/更新一次装载。**覆盖版本，保留 `installed_at`**。

    走 `TenantStore.update()` 的**按键合并**语义：装 B 包不会影响已登记的 A 包。

    ⚠️ **已知的并发丢更新**（设计稿已接受）：两个包同时安装时，两边的「读—改—写」
    可能互相覆盖，丢掉其中一个键。频率极低（装卸是人工操作），
    代价是「某个包显示未安装」（内容行仍在库里，重装即可修复），
    为此引入行锁不划算。**重装是幂等的**，所以这是个可自愈的失败。
    """
    from .tenant_store import get_tenant_store

    store = get_tenant_store()
    if store.get(tenant_id) is None:
        # 🔴 **租户行不存在时必须补一行，不能静默跳过写入。**
        # 内容行（semantic_*）没有外键约束，所以「租户行缺失」也照样写得进去；
        # 于是漏掉这一步的表现是：**包装上了、术语都在，但装载记录丢了** ——
        # 列表接口据此报「未安装」，用户再也点不到卸载按钮（内容却实实在在躺在库里）。
        # 这不是假想：用户先于租户行存在（`UserStore.create(..., tenant_id)` 不建租户行）
        # 是常态，`TenantStore.list_all()` 也早已用同一手法兜过默认空间。
        # 用 tenant_id 兼作名称，与 list_all 的兜底一致。
        store.create(tenant_id, tenant_id)

    existing = packs_of(getattr(store.get(tenant_id), "skill_packs", None))
    prev = existing.get(pack_id) if isinstance(existing.get(pack_id), dict) else {}
    rec = {
        "version": version,
        # 🔴 重装/升级**保留**首次安装时间：它是「什么时候开始用这个包」的审计事实，
        # 不是「最后一次写记录的时间」。每次覆盖会让「装了两年的包显示今天装的」。
        "installed_at": prev.get("installed_at") or time.strftime("%Y-%m-%d %H:%M:%S"),
        "installed_by": by or prev.get("installed_by") or "",
    }
    store.update(tenant_id, skill_packs={pack_id: rec})
    return rec
