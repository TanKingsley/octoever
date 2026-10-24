"""问题库收藏 ⇄ few-shot 语料 的入库/出库 —— 收藏派生语料的**唯一写面**。

设计要点（详见 `docs/archive/fewshot-corpus-design.md`）：

① **认领靠 `fav:<fav_id>` 标签，不靠 md5 id。** `FewShotExample.__post_init__` 的 id 是
   `md5(question+sql)[:10]` —— 收藏的 question/sql 一被编辑，id 就变了；按 id 找会漏掉旧条目
   ⇒ 旧内容永久留在向量库里**继续被检索**。标签挂在条目上、不随内容变，所以：
   重复发布幂等、改过内容再发布仍只 1 条、下架不受编辑影响。

② **顺序不变式：索引是尾沿，`indexed ⊆ stored`。**
   - 入库：向量删旧 → store 删旧 → `store.save()`（DB 先生效）→ `retriever.add_example`（向量后写）
   - 出库：`retriever.remove_example`（向量先删）→ `store.remove` + `save`
   两个方向顺序**不同是有意的**：任一步中途死掉，结果都是「DB 有、索引没有」（良性：少一条示例，
   语料屏点「重建索引」即修复），**绝不会**是「索引有、DB 没有」（恶性：幽灵被检索，而语料屏上
   既看不见也删不掉）。

③ **校验：语法硬拦、表/字段只警告。** 管线 8b 那道闸门防的是「**模型自己**拍板」，所以必须机械拦；
   而这里已经有人工策展（analyst 点发布），人工审阅本身就是闸门。且收藏**没有「来自哪个数据源/库」
   字段**，按默认库白名单硬拦会把跨库收藏**永久误杀**（无处记录它来自哪，无法补救）。语法是库无关的，
   不会假阴性 —— 所以只有语法错硬拦，表/字段不在白名单只加 `unverified` 标签并回传 warnings。
"""

from __future__ import annotations

import logging
from typing import Any

from .retriever import FewShotRetriever
from .store import FewShotExample, FewShotStore

logger = logging.getLogger(__name__)

CURATED_TAG = "curated"        # 展示桶：这条是人审发布的
UNVERIFIED_TAG = "unverified"  # 表/字段未通过当前空间白名单（只警告，仍收录）
FAV_TAG_PREFIX = "fav:"        # join 键：这条由哪个收藏派生


def fav_tag(fav_id: str) -> str:
    return f"{FAV_TAG_PREFIX}{fav_id}"


def favorite_id_of(example: FewShotExample) -> str:
    """反解：这条语料派生自哪个收藏（无标签 ⇒ 空串）。

    与 `curated_fav_ids()` 同一套判据（`fav:` 前缀），只是方向相反。`PUT /examples/{id}`
    靠它决定「要不要把新内容写回来源收藏」—— ⛔ **不能拿 id 反推**，见模块 docstring ①。
    """
    for t in (example.tags or []):
        if isinstance(t, str) and t.startswith(FAV_TAG_PREFIX):
            return t[len(FAV_TAG_PREFIX):]
    return ""


def find_curated_for(store: FewShotStore, fav_id: str) -> list[FewShotExample]:
    """找出某个收藏派生的语料条目（**按标签，不按 md5 id** —— 见模块 docstring ①）。"""
    tag = fav_tag(fav_id)
    return [ex for ex in store.list_all() if tag in (ex.tags or [])]


def curated_fav_ids(store: FewShotStore) -> set[str]:
    """当前语料里所有「已收录的收藏 id」集合 —— 给 `GET /favorites` 标注 `corpus_ingested` 用。"""
    out: set[str] = set()
    for ex in store.list_all():
        for t in (ex.tags or []):
            if isinstance(t, str) and t.startswith(FAV_TAG_PREFIX):
                out.add(t[len(FAV_TAG_PREFIX):])
    return out


async def _safe_index_remove(retriever: FewShotRetriever, example_id: str) -> None:
    """向量删除失败不致命、但**不静默**（对照 `pipeline.py` 8b 那处裸 `except: pass`）。

    语料屏的「重建索引」就是这条失败路径的修复手段，所以只记日志、让流程继续。
    """
    try:
        await retriever.remove_example(example_id)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"语料出库：向量删除失败(可重建索引修复): id={example_id}, {e}")


async def ingest_favorite(
    *,
    fav: Any,
    store: FewShotStore,
    retriever: FewShotRetriever,
    validator: Any,
    table_names: set[str] | None = None,
    schema_columns: dict[str, set[str]] | None = None,
) -> dict:
    """把一条已发布收藏收进语料。返回 `corpus` 状态字典（路由原样透给前端）。

    幂等：先按标签清掉本收藏派生的旧条目，再插入新的 ⇒ 重复发布/改内容后重发都只留 1 条。
    """
    sql = (fav.sql or "").strip()
    if not sql:
        # 知识库问答（RAG）收藏的 sql 合法地是空串 —— 它没有 SQL 可供 few-shot 参考。
        return {"action": "skipped", "reason": "empty_sql",
                "detail": "该收藏是知识库问答（无 SQL），不作为示例收录"}

    warnings: list[str] = []
    res = validator.validate(sql, table_names or set(), schema_columns or {})
    if not res.is_valid:
        syn = validator.validate_syntax(sql)  # 只在失败分支补判一次：决定硬拦还是软警告
        if not syn.is_valid:
            return {"action": "skipped", "reason": "syntax_error",
                    "errors": list(syn.errors[:3]),
                    "detail": "；".join(syn.errors[:3])}
        # 语法过了 ⇒ 剩下的都是「表/字段不在当前空间白名单」，只警告（拍板 #5）。
        warnings = list(res.errors)

    # ① 清旧（按标签，与内容是否改过无关）—— 向量先删、store 后删（尾沿不变式）
    for stale in find_curated_for(store, fav.id):
        await _safe_index_remove(retriever, stale.id)
        store.remove(stale.id)

    tags = {CURATED_TAG, fav_tag(fav.id)}
    if warnings:
        tags.add(UNVERIFIED_TAG)
    example = FewShotExample(
        question=(fav.question or fav.name or "").strip(),
        sql=sql,
        tags=sorted(tags),
    )

    # ② 入库：DB 先生效，向量后写
    store.add(example)
    store.save()

    out: dict[str, Any] = {"action": "ingested", "example_id": example.id,
                           "indexed": True, "warnings": warnings}
    try:
        await retriever.add_example(example)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"语料入库：向量写入失败(可重建索引修复): id={example.id}, {e}")
        out["indexed"] = False
        out["reason"] = "retriever_error"
        out["detail"] = f"已入库，向量索引写入失败（{e}）；请在语料屏点「重建索引」修复"
    logger.info(f"📚 收藏入语料: fav={fav.id} → example={example.id} "
                f"(warnings={len(warnings)}, indexed={out['indexed']})")
    return out


async def remove_favorite_from_corpus(
    *,
    fav_id: str,
    store: FewShotStore,
    retriever: FewShotRetriever,
) -> dict:
    """下架/删除收藏时把它的派生语料清干净。

    🔴 **刻意不接权限参数**：出库是「下架收藏」这个 40 级动作的**必然副作用**，不是独立的
    60 级动作。若给它加 60 门槛，analyst 收录的条目在 editor 下架时就清不掉 ⇒ 语料里留下
    一条**已下架收藏**的示例继续被检索 —— 正是本批要消灭的那类幽灵。
    这**不是提权**：语料条目没有独立生命周期，它是收藏的派生物，清自己的派生物是动作契约的一部分。
    """
    hits = find_curated_for(store, fav_id)
    if not hits:
        return {"action": "none"}
    for ex in hits:
        await _safe_index_remove(retriever, ex.id)  # 向量先删
        store.remove(ex.id)
    store.save()                                    # DB 后删
    logger.info(f"📚 收藏出语料: fav={fav_id}, 移除 {len(hits)} 条")
    return {"action": "removed", "count": len(hits)}
