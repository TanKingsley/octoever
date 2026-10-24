"""
Few-shot 检索器 —— 向量化问答对，按语义相似度检索最相关的示例。
"""

from __future__ import annotations

import logging
from typing import Any

from ..chroma import get_chroma_client
from ..config import settings
from ..embedding import EmbeddingProvider, create_embedding_provider
from ..embedding.marker import collection_model_mismatch, stamp_collection
from .store import FewShotExample, FewShotStore

logger = logging.getLogger(__name__)


def _first_chunk(results: dict, key: str) -> list:
    """取 Chroma 查询结果的第一个 batch。

    空集合可能回 `[[]]`、某些路径回 `[]`、键还可能整个缺失（`None`）⇒ 直接
    `results[key][0]` 会 IndexError。写法与 `utils/doc_store.py::_candidates` 同源。
    """
    chunk = results.get(key) or [[]]
    return chunk[0] or []


class FewShotRetriever:
    """管理 few-shot 示例的向量索引与检索。"""

    COLLECTION_NAME = "fewshot_examples"

    def __init__(
        self,
        store: FewShotStore | None = None,
        provider: EmbeddingProvider | None = None,
        persist_dir: str | None = None,
        tenant_id: str = "default",
    ):
        self.store = store or FewShotStore()
        self._provider = provider  # 允许延迟注入，不在此处创建
        # ChromaDB 延迟初始化。🔴 这两个**必须标 `Any`**：chromadb 的 Client/Collection 类型
        # 只在装了 chromadb 的环境里可用，而本模块要能在可选依赖缺失时 import —— 真正碰它的
        # 是 `_ensure_init()`。写成裸 `None` 会让 mypy 把类型推成 `None`，
        # 于是每一处 `self._collection.x` / `self._client.x` 都被判成 "None has no attribute"
        # （本文件 20 个类型错误里 12 个是这么来的，全是噪音）。
        self._client: Any = None
        self._persist_dir = persist_dir
        self._tenant_id = tenant_id
        self._collection: Any = None

    def _ensure_init(self):
        """延迟初始化 ChromaDB（避免阻塞事件循环）。"""
        if self._collection is None:
            if self._provider is None:
                self._provider = create_embedding_provider()
            if self._client is None:
                self._client = get_chroma_client(self._persist_dir)
            self._open_collection()

    def _open_collection(self) -> None:
        """打开 few-shot 集合并打 embed_model 标记（换模型时删旧重建自愈）。

        schema/cache 同款语义：已存标记与当前模型不一致 → 旧向量不可用，删库重建
        （下次 build_index 按新模型重新入库）；无标记的旧集合不主动删。
        """
        self._collection = self._client.get_or_create_collection(
            name=f"{self._tenant_id}_{self.COLLECTION_NAME}",
            metadata={"hnsw:space": "cosine"},
        )
        if collection_model_mismatch(self._collection, self._provider):
            logger.warning(
                "Few-shot 集合 embedding 模型已变更（现 %s / %d 维），删除重建待重新 build_index",
                self._provider.model_name, self._provider.dimension,
            )
            try:
                self._client.delete_collection(f"{self._tenant_id}_{self.COLLECTION_NAME}")
            except Exception:  # noqa: BLE001,S110  集合可能已被外部删除
                pass
            self._collection = self._client.get_or_create_collection(
                name=f"{self._tenant_id}_{self.COLLECTION_NAME}",
                metadata={"hnsw:space": "cosine"},
            )
        stamp_collection(self._collection, self._provider)

    @property
    def provider(self) -> EmbeddingProvider:
        return self._provider

    def _refresh_collection_if_stale(self, exc: Exception) -> bool:
        """孤儿句柄自愈：集合被外部删库重建后，旧句柄查询/写入抛 NotFound。

        重新获取同名集合并替换句柄，返回 True 表示已刷新（调用方应重试一次）。
        """
        if "does not exist" not in str(exc).lower():
            return False
        try:
            self._open_collection()
            return True
        except Exception:
            return False

    # ---- 建索引 ----

    async def build_index(self, examples: list[FewShotExample] | None = None) -> None:
        """将所有示例向量化存入 ChromaDB（批量编码）。"""
        self._ensure_init()
        if examples is None:
            examples = self.store.list_all()

        if not examples:
            return

        ids = [ex.id for ex in examples]
        docs = [ex.question for ex in examples]
        embeddings = await self._provider.embed(docs)

        metadatas = [
            {"sql": ex.sql, "tables": ",".join(ex.tables), "tags": ",".join(ex.tags)}
            for ex in examples
        ]

        try:
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=docs,
                metadatas=metadatas,
            )
        except Exception as e:
            if not self._refresh_collection_if_stale(e):
                raise
            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=docs,
                metadatas=metadatas,
            )

    async def add_example(self, example: FewShotExample) -> None:
        """增量添加单条示例到向量库。

        🔴 `_ensure_init()` 不可省：`build_index`(:91) 与 `retrieve`(:153) 都有，唯独这里原先没有
        —— 冷进程下 `self._provider` 与 `self._collection` 都还是 `None`，直接摸会 AttributeError。
        `POST /examples` 与「发布收藏入语料」都会踩这个坑，且它们不是查询路径 ⇒ 不能指望
        管线 step 2 先把 retriever 焐热。
        """
        self._ensure_init()
        emb = await self._provider.embed_single(example.question)
        meta = {
            "sql": example.sql,
            "tables": ",".join(example.tables),
            "tags": ",".join(example.tags),
        }
        try:
            self._collection.upsert(
                ids=[example.id],
                embeddings=[emb],
                documents=[example.question],
                metadatas=[meta],
            )
        except Exception as e:
            if not self._refresh_collection_if_stale(e):
                raise
            self._collection.upsert(
                ids=[example.id],
                embeddings=[emb],
                documents=[example.question],
                metadatas=[meta],
            )

    async def remove_example(self, example_id: str) -> bool:
        """按 id 从向量索引删除单条。删不到不抛（Chroma 对缺失 id 是 no-op）。

        🔴 索引是语料的**尾沿**（不变的 `indexed ⊆ stored`）：`DELETE /examples/{id}` 与
        「下架收藏 → 出库」都必须走这里。少了这一步就是：条目从 DB 里没了、向量却还在
        ⇒ **幽灵示例继续被检索**，而语料屏上既看不见也删不掉。
        """
        self._ensure_init()
        try:
            self._collection.delete(ids=[example_id])
            return True
        except Exception as e:  # noqa: BLE001
            if not self._refresh_collection_if_stale(e):
                logger.warning(f"Few-shot 向量删除失败: id={example_id}, {e}")
                return False
            try:
                self._collection.delete(ids=[example_id])
                return True
            except Exception as e2:  # noqa: BLE001
                logger.warning(f"Few-shot 向量删除重试失败: id={example_id}, {e2}")
                return False

    async def rebuild_index(self, examples: list[FewShotExample] | None = None) -> int:
        """硬重建索引：删集合 → 重开 → 全量 upsert。返回入库条数。

        🔴 **不能只再调一次 `build_index`** —— 它是纯 `upsert`，只新增/覆盖，
        **永远清不掉历史幽灵**（绕过索引删掉的条目、换 embedding 模型后残留的旧向量）。
        「删集合再建」才是「重建索引」这个动作唯一真正的价值。
        `_open_collection` 已是现成的「重开 + 重打 embed_model 标记」路径，直接复用。
        """
        self._ensure_init()
        exs = self.store.list_all() if examples is None else examples
        try:
            self._client.delete_collection(f"{self._tenant_id}_{self.COLLECTION_NAME}")
        except Exception:  # noqa: BLE001,S110  集合可能已被外部删除
            pass
        self._open_collection()
        if exs:
            await self.build_index(exs)
        logger.info(f"🔁 Few-shot 索引重建完成: {len(exs)} 条")
        return len(exs)

    # ---- 检索 ----

    # 过采倍数与下限。🔴 **为什么必须过采**：Chroma 的 `where` 对**逗号串**元数据做不了成员匹配
    # （`tags` 写进去是 `",".join(...)`），所以「只召人工示例」这道闸门只能在 Python 侧做
    # ⇒ 先多取候选再筛。倍数不能小：`FewShotStore._MAX_AUTO_EXAMPLES=200` 而人工条目通常个位数，
    # 取 4×（=20）时很可能前 20 条**全是 auto**、筛完为空 ⇒ **用户问答的 few-shot 直接消失**。
    _OVERFETCH_FACTOR = 10
    _OVERFETCH_MIN = 50

    async def retrieve(
        self,
        question: str,
        top_k: int = 5,
        *,
        human_only: bool = False,
        min_similarity: float = 0.0,
    ) -> list[FewShotExample]:
        """检索最相似的 few-shot 示例。

        🔴 **两个新参数的默认值必须是「关」** —— 这里是**管道层**。默认值一变，
        `tests/test_fewshot_retriever.py` 里那批真 Chroma 用例会成片变红
        （`MockEmbeddingProvider` 是 md5 铺出来的准随机向量，`sim >= 0.5` 的概率约 3e-5），
        而且红得没有诊断价值。**阈值与来源的「口径」属于 `retrieve_prompt()`（策略层）**。

        Args:
            human_only: 只留「人工」示例，丢掉 8b 自沉淀的（`auto` / `auto_agent`）。
                判据读的是 metadata 里**现成的** `tags` 逗号串 ⇒ 不新增索引元数据、
                不需要重建索引、也没有「旧条目缺键 ⇒ 召回归零」那个 fail-closed 悬崖。
            min_similarity: 相似度下限（`1 - 余弦距离`，换算先例 `utils/doc_store.py`）。
                `0` = 不过滤。低于它的示例不进 prompt。
        """
        if top_k <= 0:
            # `top_k_fewshot` 的约束是 `ge=0` ⇒ 0 是合法入参：直接短路，别白跑一次 Chroma。
            return []
        self._ensure_init()
        import logging, time
        logger = logging.getLogger(__name__)
        logger.info(f"FewShot: embedding question...")
        t0 = time.perf_counter()
        query_emb = await self._provider.embed_single(question)
        logger.info(f"FewShot: embed done in {time.perf_counter()-t0:.1f}s, querying ChromaDB...")

        n_results = max(top_k * self._OVERFETCH_FACTOR, self._OVERFETCH_MIN)
        try:
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=n_results,
                include=["metadatas", "documents", "distances"],
            )
        except Exception as e:
            # 孤儿句柄自愈：旧句柄指向已删除的集合 → 刷新后重试一次
            if not self._refresh_collection_if_stale(e):
                raise
            results = self._collection.query(
                query_embeddings=[query_emb],
                n_results=n_results,
                include=["metadatas", "documents", "distances"],
            )

        # 取值兜底见 `_first_chunk`：⛔ 别裸 `zip` 四个 list —— 空集合/缺键的形状会让 `[0]` IndexError。
        ids = _first_chunk(results, "ids")
        docs = _first_chunk(results, "documents")
        metas = _first_chunk(results, "metadatas")
        dists = _first_chunk(results, "distances")

        examples: list[FewShotExample] = []
        n_auto = 0
        n_below = 0
        for i, ex_id in enumerate(ids):
            meta = metas[i] if i < len(metas) else None
            if meta is None:
                continue
            tags = meta.get("tags", "").split(",") if meta.get("tags") else []
            if human_only and ("auto" in tags or "auto_agent" in tags):
                n_auto += 1
                continue
            if min_similarity > 0 and i < len(dists):
                dist = dists[i]
                if dist is not None and (1.0 - float(dist)) < min_similarity:
                    n_below += 1
                    continue
            examples.append(FewShotExample(
                id=ex_id,
                question=docs[i] if i < len(docs) else "",
                sql=meta.get("sql", ""),
                tables=meta.get("tables", "").split(",") if meta.get("tables") else [],
                tags=tags,
            ))

        if not examples and ids:
            # 🔴 「召回突然变空」在界面上是**静默**的（prompt 里少一段，没人会知道）
            # ⇒ 这里必须留下带数字的痕迹，否则只能靠翻 prompt 猜。
            logger.warning(
                "Few-shot 召回被闸门清空：候选 %d 条，其中 %d 条被来源闸门拦下（auto）、"
                "%d 条低于阈值 %.2f。若不符合预期，检查 config.fewshot_min_similarity。",
                len(ids), n_auto, n_below, min_similarity,
            )

        return examples[:top_k]

    async def retrieve_prompt(
        self,
        question: str,
        top_k: int = 5,
        *,
        human_only: bool = True,
        min_similarity: float | None = None,
        hidden_columns: set[str] | None = None,
    ) -> str:
        """检索并直接生成 prompt 文本。

        🔴 **口径在这一层，不在 `retrieve()`** —— `retrieve()` 是管道（默认全放行），
        这里是策略：

        - `min_similarity` 缺省读 `settings.fewshot_min_similarity`（默认 0.5，与知识库检索
          的 `doc_store._DEFAULT_MIN_SCORE` 同档；`0` = 不过滤）。**在这里读、不在 import
          时读** —— 测试才能 monkeypatch 钉住它。
        - `human_only` 缺省 `True`：用户问答只吃「非自动」示例（人工策展 / 手工添加 / 存量无
          标签条目）。智能调度自己拟的子查询由 `run_pipeline(fewshot_human_only=...)` 显式
          传 `False`，让 8b 自沉淀的样本只服务于它自己。
        """
        if min_similarity is None:
            min_similarity = settings.fewshot_min_similarity
        examples = await self.retrieve(
            question, top_k=top_k, human_only=human_only, min_similarity=min_similarity
        )
        # 🔴 列级权限（批 1-6）：示例 SQL 会逐字进提示词 —— 引用了当前角色看不见的列
        # 就直接丢掉（⛔ 不脱敏后仍展示：脱敏挡值，挡不住「这列存在」）。
        if hidden_columns and examples:
            from ..utils.column_acl import references_hidden
            examples = [ex for ex in examples
                        if not references_hidden(getattr(ex, "sql", "") or "", hidden_columns)]
        if not examples:
            return ""
        lines = ["-- 以下是一些参考示例："]
        for i, ex in enumerate(examples, 1):
            lines.append(f"-- 示例 {i}:")
            lines.append(f"-- Q: {ex.question}")
            lines.append(f"-- SQL: {ex.sql}")
        return "\n".join(lines)
