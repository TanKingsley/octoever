"""
Few-shot 示例管理 —— 持久化存储问答对，支持 JSON 文件导入导出。
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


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

    # ---- 加载 / 保存 ----

    def load(self) -> list[FewShotExample]:
        """从 JSON 文件加载所有示例。"""
        if not self.file_path.exists():
            return []
        with self._lock:
            with open(self.file_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            self._examples = {}
            for item in raw if isinstance(raw, list) else raw.values():
                ex = FewShotExample.from_dict(item)
                self._examples[ex.id] = ex
            return list(self._examples.values())

    def save(self) -> None:
        """保存到 JSON 文件。"""
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            data = [ex.to_dict() for ex in self._examples.values()]
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

    # ---- CRUD ----

    def add(self, example: FewShotExample) -> None:
        with self._lock:
            self._examples[example.id] = example

    def add_batch(self, examples: list[FewShotExample]) -> None:
        with self._lock:
            for ex in examples:
                self._examples[ex.id] = ex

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
