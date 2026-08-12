"""
Few-shot 示例管理 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import settings

logger = logging.getLogger(__name__)


@dataclass
class FewShotExample:
    """一条 few-shot 示例。"""

    question: str
    sql: str
    id: str = ""
    tables: list[str] = field(default_factory=list)
    description: str = ""
    tags: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.id:
            import hashlib
            self.id = hashlib.md5(f"{self.question}{self.sql}".encode()).hexdigest()[:10]

    def to_prompt_text(self) -> str:
        """适合放入 prompt 的格式化文本。"""
        return f"Q: {self.question}\nSQL: {self.sql}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "sql": self.sql,
            "tables": self.tables,
            "description": self.description,
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "FewShotExample":
        return cls(
            id=d.get("id", ""),
            question=d["question"],
            sql=d["sql"],
            tables=d.get("tables", []),
            description=d.get("description", ""),
            tags=d.get("tags", []),
        )


def _sql_skeleton(sql: str) -> str:
    """提取 SQL 骨架（去值、归空白），用于比较结构相似度。"""
    import re
    s = sql.upper().strip()
    s = re.sub(r"'[^']*'", "'?'", s)
    s = re.sub(r'\b\d+(?:\.\d+)?\b', '?', s)
    s = re.sub(r'\s+', ' ', s)
    return s



class FewShotStore:
    """Few-shot 示例的 MySQL 持久化存储。

    保持与 JSON 后端相同的 load/save 语义：
    - load() 从 DB 读取到内存
    - CRUD 只修改内存
    - save() 同步所有内存变更到 DB
    """

    def __init__(self, file_path: str | Path | None = None, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._examples: dict[str, FewShotExample] = {}
        self._lock = threading.Lock()

    def _ensure_loaded(self) -> None:
        """兼容 JSON 后端的公开方法（MySQL 无需预加载）。"""
        pass

    def load(self) -> list[FewShotExample]:
        from ..models.base import get_meta_session
        from ..models.nl2sql import FewShotExample as FSModel

        session = get_meta_session()
        try:
            rows = session.query(FSModel).filter(
                FSModel.tenant_id == self._tenant_id,
            ).all()
            self._examples = {}
            for r in rows:
                ex = FewShotExample(
                    id=r.id,
                    question=r.question or "",
                    sql=r.sql or "",
                    tables=r.tables if r.tables else [],
                    description=r.description or "",
                    tags=r.tags if r.tags else [],
                )
                self._examples[ex.id] = ex
            logger.info(f"📚 Few-shot 示例加载完成: {len(self._examples)} 条 (MySQL)")
            return list(self._examples.values())
        finally:
            session.close()

    def save(self) -> None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import FewShotExample as FSModel

        session = get_meta_session()
        try:
            with self._lock:
                # Delete all, re-insert
                session.query(FSModel).filter(
                    FSModel.tenant_id == self._tenant_id,
                ).delete()
                for ex in self._examples.values():
                    row = FSModel(
                        id=ex.id,
                        tenant_id=self._tenant_id,
                        question=ex.question,
                        sql=ex.sql,
                        tables=ex.tables,
                        description=ex.description,
                        tags=ex.tags,
                    )
                    session.add(row)
            session.commit()
            logger.info(f"💾 Few-shot 示例保存成功: {len(self._examples)} 条 (MySQL)")
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def add(self, example: FewShotExample) -> None:
        with self._lock:
            self._examples[example.id] = example

    def add_batch(self, examples: list[FewShotExample]) -> None:
        with self._lock:
            for ex in examples:
                self._examples[ex.id] = ex
            logger.info(f"📚 Few-shot 批量添加: {len(examples)} 条")

    def get(self, example_id: str) -> FewShotExample | None:
        with self._lock:
            return self._examples.get(example_id)

    def remove(self, example_id: str) -> bool:
        with self._lock:
            if example_id in self._examples:
                del self._examples[example_id]
                return True
            return False

    def list_all(self) -> list[FewShotExample]:
        with self._lock:
            return list(self._examples.values())

    def search_by_tag(self, tag: str) -> list[FewShotExample]:
        with self._lock:
            return [ex for ex in self._examples.values() if tag in ex.tags]

    _MAX_AUTO_EXAMPLES = 200

    def add_auto(self, example: FewShotExample) -> bool:
        with self._lock:
            for existing in self._examples.values():
                if "auto" not in existing.tags and existing.id == example.id:
                    return False
            skeleton = _sql_skeleton(example.sql)
            for eid, existing in list(self._examples.items()):
                if "auto" in existing.tags and _sql_skeleton(existing.sql) == skeleton:
                    del self._examples[eid]
                    break
            example.tags = list(set(example.tags or []) | {"auto"})
            self._examples[example.id] = example
            auto_entries = [(eid, ex) for eid, ex in self._examples.items() if "auto" in ex.tags]
            if len(auto_entries) > self._MAX_AUTO_EXAMPLES:
                excess = len(auto_entries) - self._MAX_AUTO_EXAMPLES
                for eid, _ in auto_entries[:excess]:
                    del self._examples[eid]
                logger.info(f"📚 知识库自动淘汰: {excess} 条")
            return True


