"""
Few-shot 示例管理 —— 持久化存储问答对，支持 JSON 文件导入导出。
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
    """Few-shot 示例的 JSON 文件持久化存储。

    不依赖向量库——纯文件管理。检索由 FewShotRetriever 负责。
    """

    def __init__(self, file_path: str | Path | None = None, tenant_id: str = "default"):
        from ..config import settings
        if file_path is None:
            file_path = settings.project_root / "data" / tenant_id / "fewshot.json"
        self.file_path = Path(file_path)
        self._examples: dict[str, FewShotExample] = {}
        self._lock = threading.Lock()
        logger.debug(f"📚 FewShotStore 初始化: tenant={tenant_id}, path={self.file_path}")

    # ---- 加载 / 保存 ----

    def load(self) -> list[FewShotExample]:
        """从 JSON 文件加载所有示例。"""
        if not self.file_path.exists():
            logger.debug(f"📚 Few-shot 文件不存在，跳过加载: {self.file_path}")
            return []
        with self._lock:
            try:
                with open(self.file_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                self._examples = {}
                for item in raw if isinstance(raw, list) else raw.values():
                    ex = FewShotExample.from_dict(item)
                    self._examples[ex.id] = ex
                logger.info(f"📚 Few-shot 示例加载完成: {len(self._examples)} 条, path={self.file_path}")
                return list(self._examples.values())
            except Exception as e:
                logger.error(f"❌ Few-shot 示例加载失败: {self.file_path}, error={e}")
                raise

    def save(self) -> None:
        """保存到 JSON 文件。"""
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            data = [ex.to_dict() for ex in self._examples.values()]
            from ..utils.atomic_write import atomic_write_json
            try:
                atomic_write_json(self.file_path, data)
                logger.info(f"💾 Few-shot 示例保存成功: {len(data)} 条, path={self.file_path}")
            except Exception as e:
                logger.error(f"❌ Few-shot 示例保存失败: {self.file_path}, error={e}")
                raise

    # ---- CRUD ----

    def add(self, example: FewShotExample) -> None:
        with self._lock:
            self._examples[example.id] = example
            logger.debug(f"📚 Few-shot 添加示例: id={example.id}, question={example.question[:50]}...")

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
                logger.debug(f"📚 Few-shot 删除示例: id={example_id}")
                return True
            logger.debug(f"📚 Few-shot 示例不存在，无法删除: id={example_id}")
            return False

    def list_all(self) -> list[FewShotExample]:
        with self._lock:
            return list(self._examples.values())

    def search_by_tag(self, tag: str) -> list[FewShotExample]:
        with self._lock:
            results = [ex for ex in self._examples.values() if tag in ex.tags]
            logger.debug(f"📚 Few-shot 标签搜索: tag={tag}, 命中={len(results)}")
            return results

    # ---- 知识库自动积累 ----
    _MAX_AUTO_EXAMPLES = 200

    def add_auto(self, example: FewShotExample) -> bool:
        """自动积累知识库。去重 + 仅覆盖同骨架 auto 条目 + 超限淘汰。"""
        with self._lock:
            # 1. 手动添加的条目不动
            for existing in self._examples.values():
                if "auto" not in existing.tags and existing.id == example.id:
                    return False  # 已存在相同 ID 的手动条目
            # 2. 去找相同骨架的 auto 条目
            skeleton = _sql_skeleton(example.sql)
            for eid, existing in list(self._examples.items()):
                if "auto" in existing.tags and _sql_skeleton(existing.sql) == skeleton:
                    # 覆盖旧的 auto 条目
                    del self._examples[eid]
                    break
            # 3. 添加
            example.tags = list(set(example.tags or []) | {"auto"})
            self._examples[example.id] = example
            # 4. auto 条目超限淘汰
            auto_entries = [(eid, ex) for eid, ex in self._examples.items() if "auto" in ex.tags]
            if len(auto_entries) > self._MAX_AUTO_EXAMPLES:
                excess = len(auto_entries) - self._MAX_AUTO_EXAMPLES
                for eid, _ in auto_entries[:excess]:
                    del self._examples[eid]
                logger.info(f"📚 知识库自动淘汰: {excess} 条")
            return True
