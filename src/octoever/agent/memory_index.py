"""长期记忆的**向量索引** —— `agent_memories` 之外的第二张（设计稿 §4.1 / §4.2 / §13c）。

## 🔴 铁律：**表是真值，索引可丢可重建**

`agent_memories`（`memory_store.AgentMemoryStore`）是唯一真值、豁免 30 天 TTL；
本模块管的 ChromaDB 集合只是**可丢弃、可重建的索引**。由此三条**必须**成立：

1. **索引坏了 ⇒ 退化成时间序，⛔ 绝不是"没有记忆"**。`recall()` 吞掉一切异常并返回
   `None`，调用方（`loop._memory_block`）据此**保留 `list_for_user()` 的原始顺序** ——
   那正是 §13c 之前的行为，逐字节一致。降级的代价是"相关性没了"，不是"记忆没了"。
   （形状与 `fewshot` 那条「向量失败 ⇒ 200 + `indexed:false`」同源：索引层永不外抛。）
2. **⛔ 绝不因为索引而拦住写入** —— 表写成功就是成功。`memory_store` **一个字都没改**，
   它甚至不 import 本模块。
3. **换 embedding 模型 ⇒ 只重建索引**。`marker.collection_model_mismatch` 命中就删集合重建，
   表一个字都不动（照 `fewshot/retriever._open_collection` 抄）。

## 🔴 为什么**没有写侧**钩子 —— 「懒回填」即全部（用户 2026-10-06 拍板）

本模块只在**召回时**工作：一次召回里先 `_sync()`（把集合补齐到与表一致），再检索。
于是三种情形**共用同一条代码路径**：

- **新写的记忆**：下一次召回时被 `_sync()` 补进去 —— 而"下一次召回"本来就是它第一次
  有机会被用上的时刻 ⇒ **没有任何行为差异**；
- **存量记忆**（本批之前写的）：同上，第一次召回时回填；
- **已删的记忆**（清空 / 删对话连带）：`_sync()` 会把集合里**多出来的** id 一并删掉。

⇒ ⛔ 别去 `memory_extract` / `detach_sources` 里加"顺手更新索引"的钩子。那会变成两条路径，
而**写侧那条坏掉时没有任何用户可见的表现**（少了索引 = 召回质量悄悄退化）。

## 隔离方式（用户 2026-10-06 拍板，设计稿 §12 #1）

**一租户一个集合** `{tenant_id}_agent_memory` + 检索时 `where={"username": ...}`。
🔴 **`where` 不是安全边界**（§4.3，理由逐字同 `doc_store.py:1345`：越权与不存在返回值一样）
⇒ 取回的 id **必须**再与"表里这个人的行"取一次交集 —— 见 `recall()` 里那道 `known`。
⛔ 别把那道交集"优化"掉：它是本模块唯一的越权防线，且删掉之后**不会有任何红灯**
（`where` 在正常数据下足够好，测试全绿）。
"""

from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

#: 集合名后缀。完整名 = `f"{tenant_id}_{COLLECTION_NAME}"`（本仓惯例，同 `fewshot`）。
COLLECTION_NAME = "agent_memory"

#: 向量 metadata 里放谁 —— 检索的 `where` 就用它。
_USER_KEY = "username"


class _Unavailable(RuntimeError):
    """向量层此刻不可用（Chroma 降级成桩 / 集合打不开）。**内部信号，不外抛。**"""


# ── 进程级共享的 embedding 提供者 ────────────────────────────────
#
# 🔴 **必须共享**：`SentenceTransformerProvider` 的模型是**首次 `embed()` 时懒加载**的
# （`embedding/local.py:37`，实测日志里那行「模型加载完成，耗时 N s」）。而记忆召回
# **每次 agent run 都要跑一次** ⇒ 每次 new 一个 provider = 每次跑都重新加载一遍模型。
# 其它调用点（`schema/retriever`、`fewshot/retriever`）能容忍"每个实例一份"，
# 是因为**那些实例本身就是长命的**；本模块是即用即建的短命对象，没这个前提。
_provider: Any = None
_provider_lock = threading.Lock()


def _shared_provider():
    """进程级单例。⚠️ 测试里 monkeypatch **这个函数**，别 patch `create_embedding_provider`
    （那会影响别的模块，且单例已缓存时根本不会再调它）。"""
    global _provider
    if _provider is None:
        with _provider_lock:
            if _provider is None:
                from ..embedding import create_embedding_provider

                _provider = create_embedding_provider()
    return _provider


class MemoryIndex:
    """一个 `(租户, 用户)` 桶的向量索引。**短命对象** —— 每次召回 new 一个。"""

    def __init__(self, tenant_id: str, username: str):
        self._tenant_id = tenant_id
        self._username = username
        self._client: Any = None
        self._collection: Any = None

    @property
    def scoped(self) -> bool:
        """与 `memory_store.AgentMemoryStore._scoped` **同一条口径**（空 username = 共享桶）。"""
        return bool(self._tenant_id and self._username)

    # ── 唯一入口 ──────────────────────────────────────────────

    async def recall(
        self, question: str, rows: list[dict], limit: int,
    ) -> list[str] | None:
        """按**相关性**返回这些记忆的 id 顺序；**任何失败一律返回 `None`**。

        `None` 的语义 = **"按你原来那个顺序用"**（调用方保留 `list_for_user()` 的返回），
        ⛔ 不是"没有记忆"。这个区别是本模块最重要的一条 —— 见模块 docstring 第 1 条。

        Args:
            question: 本轮用户问句（检索的 query）。
            rows: **这个人的在册记忆**（`memory_store.list_for_user()` 的产物，最新在前）。
            limit: 最多返回几条。`<= 0` ⇒ 直接 `None`（调用方自己短路过更好，这里兜一道）。

        🔴 返回的 id **必定**是 `rows` 的子集（交集那道校验），且**长度与 `limit` 取小后
        与 `rows` 一致** —— 向量命中不足时用时间序补齐（见末尾那段）。
        """
        if not self.scoped or limit <= 0 or not (question or "").strip():
            return None
        try:
            self._ensure_init()
            # 🔴🔴 **空桶也必须 `_sync`** —— 这一条是踩出来的（`test_deleted_memories_
            # are_dropped_from_the_index` 打红的）：清空记忆 / 删对话连带删光之后
            # **桶就是空的**，而"把集合里的幽灵删掉"恰恰只靠这次 `_sync` 的 `stale` 那一支。
            # ⛔ 把 `not rows` 提前到 `_sync` 之前（最自然的那种写法）⇒ 幽灵**永远留着**：
            # 表里一条不剩、集合里还挂着一堆"真值已不存在"的向量，**没有任何红灯**。
            # ⚠️ 代价可接受：空桶这一次 `missing` 为空 ⇒ **不会算任何向量**
            # （`embed()` 压根不调），只多一次 `get()` 往返 + 懒建集合。
            await self._sync(rows)
            if not rows:
                return None                 # 真没记忆可注入（清理已经做完了）
            hits = await self._search(question, limit)
        except Exception as e:  # noqa: BLE001 —— 见模块 docstring 第 1 条
            logger.warning("🧠 记忆向量召回不可用（本轮按时间序注入）: %s", e)
            return None

        # 🔴 **唯一的越权防线**：`where` 不是安全边界 ⇒ 拿回来的 id 必须真的在这个人的
        # 表里。⛔ 别删这一步（删了在正常数据下不会有任何红灯，见模块 docstring）。
        known = {r["id"] for r in rows}
        ordered = [i for i in hits if i in known]

        # 向量命中不足（集合刚重建 / 部分行 embedding 失败 / `limit` 大于集合里的条数）
        # ⇒ 用时间序**补齐**，保证"注入条数不低于今天"。`rows` 本身已是最新在前。
        if len(ordered) < limit:
            picked = set(ordered)
            for r in rows:
                if len(ordered) >= limit:
                    break
                if r["id"] not in picked:
                    ordered.append(r["id"])
                    picked.add(r["id"])
        return ordered

    # ── 内部 ──────────────────────────────────────────────────
    def _ensure_init(self) -> None:
        from ..chroma import get_chroma_client, is_stub_client

        if self._client is None:
            self._client = get_chroma_client()
        # 🔴 桩客户端必须**在 embedding 之前**挡住：桩的 `upsert` 是 no-op，但它上游那次
        # `embed()` 是**真花钱真耗时**的 ⇒ 不挡的话，Chroma 一挂，每次召回都白算一遍全量。
        if is_stub_client(self._client):
            raise _Unavailable("Chroma 已降级为桩（不可达）")
        if self._collection is None:
            self._open_collection()

    def _open_collection(self) -> None:
        """打开集合并打 `embed_model` 标记；模型变了就**删集合重建**（表一个字都不动）。"""
        from ..embedding.marker import collection_model_mismatch, stamp_collection

        name = f"{self._tenant_id}_{COLLECTION_NAME}"
        self._collection = self._client.get_or_create_collection(
            name=name, metadata={"hnsw:space": "cosine"},
        )
        provider = _shared_provider()
        if collection_model_mismatch(self._collection, provider):
            logger.warning(
                "🧠 记忆索引的 embedding 模型已变更（现 %s / %d 维）⇒ 删集合重建；"
                "**表里的记忆一条都没动**，下次召回按新模型重新回填",
                provider.model_name, provider.dimension,
            )
            try:
                self._client.delete_collection(name)
            except Exception:  # noqa: BLE001,S110  集合可能已被外部删掉
                pass
            self._collection = self._client.get_or_create_collection(
                name=name, metadata={"hnsw:space": "cosine"},
            )
        stamp_collection(self._collection, provider)

    async def _sync(self, rows: list[dict]) -> None:
        """把集合补齐到与**表**一致：缺的补上、多出来的（已删记忆）删掉。

        🔴 这就是"懒回填 + 写侧更新 + 删除清理"三件事的**同一条实现**（见模块 docstring）。
        ⚠️ `get(where=...)` 只取 id/metadata，不取向量 ⇒ 每次召回多一次很轻的往返。
        """
        want = {r["id"]: (r.get("content") or "") for r in rows}
        got = set(self._collection.get(where={_USER_KEY: self._username}).get("ids") or [])

        stale = got - set(want)
        if stale:
            # 清空记忆 / 删对话连带删掉的行会走到这里。
            self._collection.delete(ids=sorted(stale))

        missing = [i for i in want if i not in got]
        if not missing:
            return
        docs = [want[i] for i in missing]
        embs = await _shared_provider().embed(docs)
        self._collection.upsert(
            ids=missing,
            embeddings=embs,
            documents=docs,
            # ⚠️ 每条都带 `username` —— 检索的 `where` 与"一租户一集合"的隔离全靠它。
            metadatas=[{_USER_KEY: self._username}] * len(missing),
        )
        logger.debug("🧠 记忆索引回填：%d 条", len(missing))

    async def _search(self, question: str, limit: int) -> list[str]:
        emb = await _shared_provider().embed_single(question)
        res = self._collection.query(
            query_embeddings=[emb],
            n_results=int(limit),
            where={_USER_KEY: self._username},
        ) or {}
        ids = res.get("ids") or [[]]
        return list(ids[0] or [])


# ── 空间注销的级联（设计稿 §13d）────────────────────────────────

def purge_tenant(tenant_id: str) -> bool:
    """删掉这个空间的**向量集合** —— 表那一份由 `memory_store.purge_tenant()` 负责。

    🔴 **两处都要删，且顺序固定：先表、后集合**（调用方 `TenantStore.delete()` 里就是这个
    次序）。理由是失败后果**不对称**，与本模块开头的铁律同源：

    - 表删了、集合没删 ⇒ 残留的是"指向已不存在行的幽灵向量"，且它们**再也召不回**
      （`recall()` 那道交集只认表里还活着的 id）⇒ 危害降级成"占一点磁盘"；
    - 反过来先删集合、表删失败 ⇒ 留下的是**能召回的真记忆** ⇒ 那才是串数据。

    ⚠️ 任何失败**只记 warning、不抛**：调用方是空间注销，而它**已经成功删掉了
    `tenants` 那一行** ⇒ 为一次集合删除失败回滚或报 500，等于"空间删了但界面说失败"。
    """
    if not tenant_id:
        return False

    from ..chroma import get_chroma_client

    name = f"{tenant_id}_{COLLECTION_NAME}"
    try:
        client = get_chroma_client()
        # ⚠️ 先 `list_collections()` 探一下，⛔ 别直接 `delete_collection`：真 chroma
        # 在集合**不存在**时会抛（`ValueError` / `NotFoundError`，随版本而异），
        # 而"这个空间从没用过记忆"是最常见的情形 ⇒ 直接删会把正常情况记成 warning，
        # 刷屏把真异常淹掉。同理 ⛔ 别用 `is_stub_client()` 当"不可用"判据 ——
        # 桩**有** `delete_collection`（no-op），拿它判会**静默返回成功**。
        if not hasattr(client, "list_collections"):
            logger.warning(
                "🧠 空间注销：Chroma 不可达（无 list_collections）⇒ 记忆向量集合 %s "
                "**未删掉**；表那份已删，残留向量不会被召回（§13d）", name)
            return False
        if name not in [_collection_name(c) for c in client.list_collections()]:
            return True                     # 本来就没有 ⇒ 目标已达成
        client.delete_collection(name)
    except Exception as e:  # noqa: BLE001 —— 见上面那段
        logger.warning("🧠 空间注销：记忆向量集合未删掉（表那份已删）: %s err=%s", name, e)
        return False
    logger.info("🧠 空间注销：已删记忆向量集合 %s", name)
    return True


def _collection_name(c) -> str:
    """chroma 0.6.x 返回 `CollectionName(str)`、1.5+ 返回 Collection 对象 —— 版本容错取 name。
    （同 `retention._collection_name`，本仓已有两处这个转写。）"""
    if isinstance(c, str):
        return c
    return getattr(c, "name", None) or str(c)
