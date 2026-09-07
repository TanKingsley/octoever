"""存储生命周期平台清扫（B5-A②）——chroma 孤儿集合日扫。

数据源（ds_*）被删除时，其 table_schemas / sql_cache 等 chroma **缓存集合**不随删除路径清理
（delete 只 reset 进程内 _SCHEMA_INDEXED），长期残留磁盘。本模块每日扫一次，删除「确证孤儿」。

判定法（只删确证、误删无害）：
- 只处理集合名带 `_table_schemas` / `_sql_cache` 后缀的**缓存**集合（schema 索引/语义缓存都是
  可重建缓存——误删仅触发重建，不含用户数据）；
- 集合名内嵌 datasource 段 `ds_<12hex>`（ds id 全局唯一），若该 ds 已不在任何租户 datasource
  存活集 → 确证孤儿（数据源已删），删除；
- 带 `default` 占位 ds 的集合（= 空间默认库，永远存活）与 business_docs/fewshot 等
  tenant 业务/用户数据集合绝不处理。

不扫描 `get_tenant_registry().iter_active()`（只含本进程已激活租户）——存活集从 meta 库
tenants 表枚举，重启后未激活但仍有数据源的租户不被误判为孤儿。
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# 数据源 id 段：ds_ + 12 hex（uuid4 hex[:12]，见 utils/datasource_store.create）
_DS_ID_RE = re.compile(r"(ds_[0-9a-f]{12})")
_CACHE_SUFFIXES = ("_table_schemas", "_sql_cache")


def _live_datasource_ids() -> set[str]:
    """全部租户 datasource 存活 id 集（meta 库 tenants 表枚举，含重启未激活租户）。"""
    from .models.base import get_meta_session
    from .models.core import Tenant as TenantModel
    from .utils.datasource_store import get_datasource_store

    store = get_datasource_store()
    live: set[str] = set()
    session = get_meta_session()
    try:
        tenant_ids = [row[0] for row in session.query(TenantModel.tenant_id).all()]
    except Exception:  # noqa: BLE001 读租户表失败按空处理（保守：本轮扫不到不误删）
        tenant_ids = []
    finally:
        session.close()
    for tid in tenant_ids:
        try:
            for it in store.list(tid):
                if it.get("id"):
                    live.add(it["id"])
        except Exception as e:  # noqa: BLE001 单租户读失败不阻断整体
            logger.warning("B5-A② 读租户数据源失败（跳过该租户）: tenant=%s err=%s", tid, e)
    return live


def _collection_name(c) -> str:
    """chroma 0.6.x 返回 CollectionName(str)，1.5+ 返回 Collection 对象——版本容错取 name。"""
    if isinstance(c, str):
        return c
    return getattr(c, "name", None) or str(c)


def sweep_orphan_chroma_collections() -> tuple[int, list[str]]:
    """扫描并删除确证孤儿 chroma 缓存集合。返回 (dropped, dropped_names)。"""
    from .chroma import get_chroma_client

    client = get_chroma_client()
    if client is None or not hasattr(client, "list_collections") or not hasattr(client, "delete_collection"):
        logger.info("B5-A② chroma 清扫跳过：客户端不可用/桩（无 list_collections）")
        return (0, [])
    live = _live_datasource_ids()
    orphans: list[str] = []
    try:
        all_names = [_collection_name(c) for c in client.list_collections()]
    except Exception as e:  # noqa: BLE001
        logger.warning("B5-A② chroma list_collections 失败，跳过本轮: %s", e)
        return (0, [])
    for name in all_names:
        if not name or not name.endswith(_CACHE_SUFFIXES):
            continue
        m = _DS_ID_RE.search(name)
        if not m:
            continue  # 无 ds 段（default 占位缓存等）→ 不处理
        if m.group(1) in live:
            continue  # ds 仍存活 → 正常缓存
        orphans.append(name)
    dropped = 0
    for name in orphans:
        try:
            client.delete_collection(name)
            dropped += 1
            logger.info("B5-A② 删除孤儿 chroma 缓存集合: %s", name)
        except Exception as e:  # noqa: BLE001 单集合删除失败不阻断其余
            logger.warning("B5-A② 删除 chroma 集合失败: %s err=%s", name, e)
    if dropped:
        logger.info("B5-A② chroma 孤儿集合日扫完成: deleted=%s", dropped)
    return (dropped, orphans)
