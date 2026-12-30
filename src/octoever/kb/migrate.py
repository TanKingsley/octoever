"""
知识库数据迁移：业务文档平铺 → 分组文件夹 + 知识库二级层级（幂等，每次启动检查）。

1. 建表 doc_folders / knowledge_bases（Base.metadata.create_all 指定表，内部 IF NOT EXISTS）
2. ALTER TABLE docs 加 kb_id / override 列（先查 information_schema，MySQL 无 ADD COLUMN IF NOT EXISTS）
3. 每个租户建默认知识库「默认知识库」（id 由 tenant 确定性哈希，folder_id=None）
4. 旧 doc_config 全局配置复制为默认知识库配置（仅默认知识库新创建时）
5. 回填 docs.kb_id = 默认知识库（仅 kb_id 为空的行）
6. Chroma 存量 chunk 补 kb_id metadata（取现有 embeddings 同 id 重 upsert，不重 embed，秒级）

用法:
    from octoever.kb.migrate import migrate_kb_all
    result = migrate_kb_all()
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from pathlib import Path
from sqlalchemy import text

from ..config import settings
from ..models.base import Base, get_meta_engine, get_meta_session
from ..models.kb import DocFolder, KnowledgeBase  # noqa: F401 (注册 metadata)
from ..models.utilities import DocConfig, DocEntry

logger = logging.getLogger(__name__)

DEFAULT_KB_NAME = "默认知识库"

# 与 doc_store 默认值保持一致
_DEFAULT_CHUNK_SIZE = 500
_DEFAULT_CHUNK_OVERLAP = 50
_DEFAULT_TOP_K = 50        # 检索召回 Top-K
_DEFAULT_RERANK_MIN = 10   # 精排返回 Top-K
_DEFAULT_RERANK_THRESHOLD = 0.7
_DEFAULT_MIN_SCORE = 0.5  # 检索相似度阈值默认


def default_kb_id(tenant_id: str) -> str:
    """每个租户的默认知识库 id —— 确定性哈希，避免多租户主键冲突。"""
    return hashlib.md5(f"default_kb:{tenant_id}".encode()).hexdigest()[:12]


# ── schema 幂等迁移 ──────────────────────────────────────────────────

def _ensure_schema(engine) -> dict:
    """建新表 + docs 加列（幂等）。"""
    created = {"tables": [], "cols": []}
    # 新表：create_all 只建缺失的（内部 IF NOT EXISTS），不影响已有表
    Base.metadata.create_all(bind=engine, tables=[DocFolder.__table__, KnowledgeBase.__table__])
    created["tables"] = ["doc_folders", "knowledge_bases"]

    # docs 加列：MySQL 不支持 ADD COLUMN IF NOT EXISTS，先查 information_schema
    with engine.connect() as conn:
        existing = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='docs'"
                )
            )
        }
        if "kb_id" not in existing:
            conn.execute(text("ALTER TABLE docs ADD COLUMN kb_id VARCHAR(12) NULL"))
            conn.execute(text("ALTER TABLE docs ADD INDEX ix_docs_kb_id (kb_id)"))
            created["cols"].append("docs.kb_id")
        if "override" not in existing:
            conn.execute(text("ALTER TABLE docs ADD COLUMN override JSON NULL"))
            created["cols"].append("docs.override")
        if "text_chars" not in existing:
            conn.execute(text("ALTER TABLE docs ADD COLUMN text_chars INT NULL"))
            created["cols"].append("docs.text_chars")

        # knowledge_bases 加列（新库由 create_all 自建，此处只补存量库）
        kb_cols = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='knowledge_bases'"
                )
            )
        }
        if "parse_method" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN parse_method "
                "VARCHAR(32) NOT NULL DEFAULT 'auto'"
            ))
            created["cols"].append("knowledge_bases.parse_method")
        if "parse_model" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN parse_model "
                "VARCHAR(32) NOT NULL DEFAULT ''"
            ))
            created["cols"].append("knowledge_bases.parse_model")
        if "rerank_enabled" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN rerank_enabled "
                "TINYINT(1) NOT NULL DEFAULT 0"
            ))
            created["cols"].append("knowledge_bases.rerank_enabled")
        if "rerank_model" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN rerank_model "
                "VARCHAR(64) NOT NULL DEFAULT ''"
            ))
            created["cols"].append("knowledge_bases.rerank_model")
        if "rerank_threshold" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN rerank_threshold "
                f"FLOAT NOT NULL DEFAULT {_DEFAULT_RERANK_THRESHOLD}"
            ))
            created["cols"].append("knowledge_bases.rerank_threshold")
        if "rerank_min" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN rerank_min "
                "INT NOT NULL DEFAULT 10"
            ))
            created["cols"].append("knowledge_bases.rerank_min")
        if "min_score" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN min_score "
                f"FLOAT NOT NULL DEFAULT {_DEFAULT_MIN_SCORE}"
            ))
            # 一次性回填：仅加列这次，把新列默认值落到存量行（此后显式设为 0 不会被覆盖）
            conn.execute(text(f"UPDATE knowledge_bases SET min_score={_DEFAULT_MIN_SCORE} WHERE min_score=0"))
            created["cols"].append("knowledge_bases.min_score")
        if "hybrid_weight" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN hybrid_weight "
                "FLOAT NOT NULL DEFAULT 0.5"
            ))
            created["cols"].append("knowledge_bases.hybrid_weight")
        if "embed_model" not in kb_cols:
            conn.execute(text(
                "ALTER TABLE knowledge_bases ADD COLUMN embed_model "
                "VARCHAR(64) NOT NULL DEFAULT ''"
            ))
            created["cols"].append("knowledge_bases.embed_model")
        conn.commit()
    return created


# ── 默认知识库 ───────────────────────────────────────────────────────

def _ensure_default_kb(engine, tenant_id: str) -> tuple[str, bool]:
    """确保租户存在默认知识库，返回 (kb_id, 是否新建)。"""
    kb_id = default_kb_id(tenant_id)
    session = get_meta_session()
    try:
        kb = session.query(KnowledgeBase).filter(
            KnowledgeBase.id == kb_id, KnowledgeBase.tenant_id == tenant_id,
        ).first()
        if kb is not None:
            return kb.id, False
        session.add(KnowledgeBase(
            id=kb_id, tenant_id=tenant_id, name=DEFAULT_KB_NAME,
            description="系统初始知识库：存量文档已自动迁入，可手动新建业务分组/知识库迁移文档",
            folder_id=None, strategy="auto", search_method="vector",
            chunk_size=_DEFAULT_CHUNK_SIZE, chunk_overlap=_DEFAULT_CHUNK_OVERLAP,
            top_k=_DEFAULT_TOP_K, delimiter="", parse_method="auto", parse_model="",
        ))
        session.commit()
        return kb_id, True
    finally:
        session.close()


def _copy_global_config(tenant_id: str, kb_id: str) -> bool:
    """把旧全局 doc_config 复制为默认知识库配置（仅新建时调用一次）。"""
    session = get_meta_session()
    try:
        cfg = session.get(DocConfig, tenant_id)  # PK = tenant_id
        if cfg is None:
            return False
        kb = session.query(KnowledgeBase).filter(KnowledgeBase.id == kb_id).first()
        if kb is None:
            return False
        kb.strategy = cfg.strategy or "auto"
        kb.search_method = cfg.search_method or "vector"
        kb.chunk_size = cfg.chunk_size or _DEFAULT_CHUNK_SIZE
        kb.chunk_overlap = cfg.chunk_overlap or _DEFAULT_CHUNK_OVERLAP
        kb.top_k = cfg.top_k or _DEFAULT_TOP_K
        kb.delimiter = cfg.delimiter or ""
        kb.parse_method = "auto"  # 旧全局配置无此列，统一默认自动解析
        kb.parse_model = ""       # 旧全局配置无此列，默认空（auto 无模型）
        session.commit()
        return True
    finally:
        session.close()


def _backfill_kb(engine, tenant_id: str, kb_id: str) -> int:
    """回填 docs.kb_id（仅空行）。"""
    with engine.connect() as conn:
        result = conn.execute(
            text("UPDATE docs SET kb_id=:kb WHERE tenant_id=:t AND (kb_id IS NULL OR kb_id='')"),
            {"kb": kb_id, "t": tenant_id},
        )
        conn.commit()
        return result.rowcount or 0


# ── Chroma 存量补 metadata ───────────────────────────────────────────

def _backfill_chroma(tenant_id: str, default_kb: str) -> int:
    """给存量 chunk 补 kb_id / doc_id metadata（取 embeddings 重 upsert，不重 embed）。

    - kb_id：文档 → 默认知识库映射
    - doc_id：由 chunk id `{doc_id}_{i}` 直接解析（无需查表）
    已有字段保留（不覆盖），只有缺字段的 chunk 才重写 → 幂等。
    """
    try:
        from ..chroma import get_chroma_client
        from ..utils.doc_store import DocStore

        client = get_chroma_client()
        collection = client.get_or_create_collection(
            name=f"{tenant_id}_{DocStore.COLLECTION_NAME}",
            metadata={"hnsw:space": "cosine", "embed_model": settings.embedding_model},
        )
        if collection.count() == 0:
            return 0
        got = collection.get(include=["embeddings", "documents", "metadatas"])
        ids = got.get("ids") or []
        if not ids:
            return 0
        metas = got.get("metadatas") or []
        # 缺 kb_id 或缺 doc_id 的 chunk 才需要补
        need = [i for i, m in enumerate(metas) if not (m or {}).get("kb_id") or not (m or {}).get("doc_id")]
        if not need:
            return 0

        # 文档 → 知识库 映射（只回填缺 kb_id 的 chunk 用）
        session = get_meta_session()
        try:
            rows = session.query(DocEntry.id, DocEntry.kb_id).filter(
                DocEntry.tenant_id == tenant_id,
            ).all()
            kb_map = {doc_id: (kb or default_kb) for doc_id, kb in rows}
        finally:
            session.close()

        re_ids, re_embs, re_docs, re_metas = [], [], [], []
        for i in need:
            cid = str(ids[i])
            doc_id = cid.rsplit("_", 1)[0]
            old = metas[i] or {}
            re_ids.append(ids[i])
            re_embs.append(got["embeddings"][i])
            re_docs.append(got["documents"][i])
            re_metas.append({
                "kb_id": old.get("kb_id") or kb_map.get(doc_id, default_kb),
                "doc_id": old.get("doc_id") or doc_id,
            })
        if re_ids:
            collection.upsert(ids=re_ids, embeddings=re_embs, documents=re_docs, metadatas=re_metas)
        return len(re_ids)
    except Exception as e:
        logger.warning(f"Chroma 存量 metadata 回填失败（tenant={tenant_id}）: {e}")
        return 0


def _migrate_embedding_model(tenant_id: str) -> int:
    """Embedding 模型切换迁移（幂等）：向量库 collection 元数据存 embed_model 标记，
    与当前 settings.embedding_model 不一致 → 删旧 collection 重建空库（旧模型维度可能
    与新模型不同，无法复用向量），返回需重新处理的已完成文档数。已完成的文档保持
    completed 状态，由用户点「全部重处理」用新模型重建向量。
    """
    try:
        from ..chroma import get_chroma_client
        from ..config import settings
        from ..utils.doc_store import DocStore

        client = get_chroma_client()
        if client is None or not hasattr(client, "delete_collection"):
            return 0
        name = f"{tenant_id}_{DocStore.COLLECTION_NAME}"
        current = settings.embedding_model
        try:
            col = client.get_collection(name)
            old = (col.metadata or {}).get("embed_model")
        except Exception:
            # 集合尚不存在：无需迁移，确保按当前模型建好带标记的空集合即可
            try:
                client.get_or_create_collection(
                    name, metadata={"hnsw:space": "cosine", "embed_model": current},
                )
            except Exception:
                pass
            return 0
        if old == current:
            return 0  # 模型未变，无需迁移
        if not old:
            # 🔴 老 collection 没有 embed_model 标记 ≠ 模型变了。⛔ 不许删库：
            # 旧版本建的集合可能本来就用当前模型，只是没写标记。只补标记。
            try:
                col.modify(metadata={**(col.metadata or {}),
                                     "embed_model": current})
            except Exception as e:
                logger.warning(
                    f"给存量 collection 补 embed_model 标记失败"
                    f"（tenant={tenant_id}）: {e}")
            return 0
        # 删除旧 collection（旧模型向量与新模型维度/空间不一致，无法复用）
        try:
            client.delete_collection(name)
        except Exception as e:
            logger.warning(f"删除旧 collection 失败（tenant={tenant_id}）: {e}")
        # 以新模型标记重建空 collection（维度在首次 upsert 时确定）
        try:
            client.get_or_create_collection(
                name, metadata={"hnsw:space": "cosine", "embed_model": current},
            )
        except Exception as e:
            logger.warning(f"重建 collection 失败（tenant={tenant_id}）: {e}")
        session = get_meta_session()
        try:
            n = session.query(DocEntry).filter(
                DocEntry.tenant_id == tenant_id,
                DocEntry.status == "completed",
            ).count()
        finally:
            session.close()
        logger.warning(
            f"🔄 Embedding 模型 {old or '?'} → {current}：已重置 {name} 向量库，"
            f"{n} 个已完成文档需在「全部重处理」中重建向量"
        )
        return n
    except Exception as e:
        logger.warning(f"Embedding 模型迁移失败（tenant={tenant_id}）: {e}")
        return 0


def _backfill_retrieval_defaults(engine) -> int:
    """存量知识库默认值升级（幂等）：检索 Top-K 3→50、精排 Top-K 0→10、重排阈值 0.5→0.7。

    只升级仍停留在旧默认值的行（top_k<=3 / rerank_min=0 / rerank_threshold=0.5），已改过的行不动。
    """
    with engine.connect() as conn:
        r1 = conn.execute(text("UPDATE knowledge_bases SET top_k=50 WHERE top_k<=3"))
        r2 = conn.execute(text("UPDATE knowledge_bases SET rerank_min=10 WHERE rerank_min=0"))
        r3 = conn.execute(text("UPDATE knowledge_bases SET rerank_threshold=0.7 WHERE rerank_threshold=0.5"))
        conn.commit()
        return (r1.rowcount or 0) + (r2.rowcount or 0) + (r3.rowcount or 0)


def _backfill_created_at(tenant_id: str) -> int:
    """回填 docs.created_at（Phase 1 JSON→MySQL 迁移遗留的 NULL 行）。

    用磁盘原始文件 mtime 近似上传时间；无对应文件的行保持 NULL 不动。
    幂等：只处理 created_at IS NULL 的行。
    """
    session = get_meta_session()
    try:
        rows = session.query(DocEntry.id, DocEntry.filename).filter(
            DocEntry.tenant_id == tenant_id,
            DocEntry.created_at.is_(None),
        ).all()
        if not rows:
            return 0
        docs_dir = Path(settings.project_root) / "data" / tenant_id / "docs"
        updated = 0
        for doc_id, filename in rows:
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
            fp = docs_dir / f"{doc_id}.{ext}"
            if not fp.exists():
                continue
            entry = session.query(DocEntry).filter(DocEntry.id == doc_id).first()
            if entry and entry.created_at is None:
                entry.created_at = datetime.fromtimestamp(fp.stat().st_mtime)
                updated += 1
        session.commit()
        return updated
    finally:
        session.close()


# ── 入口 ─────────────────────────────────────────────────────────────

def migrate_kb_all() -> dict:
    """幂等迁移所有租户，返回结构化结果。"""
    engine = get_meta_engine()

    # 1. schema
    schema = _ensure_schema(engine)

    # 1.5 存量知识库默认值升级（检索 Top-K 50 / 精排 Top-K 10）
    default_bumped = _backfill_retrieval_defaults(engine)

    # 2. 枚举租户（docs 表 distinct + 兜底 default）
    session = get_meta_session()
    try:
        tenants = [r[0] for r in session.query(DocEntry.tenant_id).distinct().all()]
    finally:
        session.close()
    tenants = sorted({t for t in tenants if t})
    if "default" not in tenants:
        tenants.insert(0, "default")

    # 3-6. 每租户：默认知识库 → 复制配置 → 回填 → chroma
    result = {
        "schema": schema,
        "default_kbs": [],
        "config_copied": [],
        "kb_backfilled": 0,
        "defaults_bumped": default_bumped,
        "chroma_backfilled": 0,
        "created_at_backfilled": 0,
        "embedding_reset": 0,
        "skipped": False,
    }
    for tenant_id in tenants:
        kb_id, created = _ensure_default_kb(engine, tenant_id)
        if created:
            result["default_kbs"].append(tenant_id)
            if _copy_global_config(tenant_id, kb_id):
                result["config_copied"].append(tenant_id)
        result["kb_backfilled"] += _backfill_kb(engine, tenant_id, kb_id)
        result["chroma_backfilled"] += _backfill_chroma(tenant_id, kb_id)
        result["created_at_backfilled"] += _backfill_created_at(tenant_id)
        result["embedding_reset"] += _migrate_embedding_model(tenant_id)

    if (result["default_kbs"] or result["kb_backfilled"] or result["chroma_backfilled"]
            or result["created_at_backfilled"] or result["schema"]["cols"]
            or result["defaults_bumped"] or result["embedding_reset"]):
        logger.info(
            f"✅ 知识库迁移完成: 建表{schema['tables']} 加列{schema['cols']} "
            f"默认库{result['default_kbs']} 复制配置{result['config_copied']} "
            f"回填kb_id={result['kb_backfilled']} chroma补metadata={result['chroma_backfilled']} "
            f"created_at回填={result['created_at_backfilled']} "
            f"默认值升级={result['defaults_bumped']} "
            f"embedding模型重置(需重处理)={result['embedding_reset']}"
        )
    else:
        logger.info("✅ 知识库迁移完成（无变更，幂等跳过）")
    return result
