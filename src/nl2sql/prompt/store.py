"""
Prompt 模板持久化存储 —— JSON 文件，管理可配置的 LLM Prompt。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path

from ..config import settings
from ..utils.atomic_write import atomic_write_json

logger = logging.getLogger(__name__)

DEFAULT_PROMPTS_FILE = "prompt_templates.json"

# 内置默认模板（硬编码兜底）
BUILTIN_SYSTEM_PROMPT = """You are an expert SQL query generator. Your task is to convert natural
language questions into valid, efficient SQL queries.

## Database Schema
{schema_prompt}

## Reference Examples
{fewshot_prompt}

## Rules
1. Always use the exact table and column names as shown in the schema.
2. Use appropriate JOINs when querying across multiple tables.
3. Add meaningful aliases for readability.
4. Include comments explaining complex logic.
5. Use LIMIT for queries that might return many rows.
6. Prefer standard SQL that works across databases unless a dialect is specified.
7. If the question is ambiguous, make reasonable assumptions and note them.
8. If the question cannot be answered with the given schema, explain why.
{conversation_history}

## Output Format
Return ONLY the SQL query, wrapped in a single markdown code block.
If you need to explain anything, put it in SQL comments (-- comment)."""

BUILTIN_USER_PROMPT = "Question: {question}\n\nGenerate {dialect} query:"

# 模板可用变量说明
TEMPLATE_VARIABLES = {
    "schema_prompt": "数据库 Schema 的文本描述（自动检索）",
    "fewshot_prompt": "Few-shot 参考示例（自动检索）",
    "question": "用户当前的自然语言问题",
    "dialect": "目标 SQL 方言（如 MySQL, PostgreSQL）",
    "conversation_history": "多轮对话历史上下文（自动拼接）",
}


@dataclass
class PromptTemplate:
    """一条 Prompt 模板。"""

    id: str
    name: str                        # 模板名称
    description: str = ""            # 用途说明
    system_prompt: str = ""          # System Prompt 模板
    user_prompt: str = ""            # User Prompt 模板
    is_default: bool = False         # 是否为默认模板
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "PromptTemplate":
        defaults = {"description": "", "is_default": False, "created_at": "", "updated_at": ""}
        for k, v in defaults.items():
            d.setdefault(k, v)
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})


class PromptTemplateStore:
    """线程安全的 Prompt 模板存储（JSON 文件持久化）。"""

    def __init__(self, file_path: str | None = None, tenant_id: str = "default"):
        if file_path:
            self._file_path = Path(file_path)
        else:
            self._file_path = settings.project_root / "data" / tenant_id / DEFAULT_PROMPTS_FILE
        self._lock = threading.Lock()
        self._templates: list[PromptTemplate] = []
        self._loaded = False

    # ---- Persistence ----

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._load()
            self._loaded = True

    def _load(self) -> None:
        if self._file_path.exists():
            try:
                raw = json.loads(self._file_path.read_text(encoding="utf-8"))
                self._templates = [PromptTemplate.from_dict(e) for e in raw]
            except Exception as e:
                logger.warning(f"加载 Prompt 模板失败: {e}")
                self._templates = []

        # 如果没有模板，创建内置默认
        if not self._templates:
            self._templates = [
                PromptTemplate(
                    id="builtin_default",
                    name="默认模板",
                    description="内置通用 SQL 生成模板，适用于大多数场景。",
                    system_prompt=BUILTIN_SYSTEM_PROMPT,
                    user_prompt=BUILTIN_USER_PROMPT,
                    is_default=True,
                    created_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                    updated_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                )
            ]
            self._save()

    def _save(self) -> None:
        try:
            data = [t.to_dict() for t in self._templates]
            atomic_write_json(self._file_path, data)
        except Exception as e:
            logger.error(f"保存 Prompt 模板失败: {e}")

    # ---- CRUD ----

    def list_all(self) -> list[PromptTemplate]:
        """列出所有模板。"""
        self._ensure_loaded()
        with self._lock:
            return list(self._templates)

    def get(self, template_id: str) -> PromptTemplate | None:
        """获取单个模板。"""
        self._ensure_loaded()
        with self._lock:
            for t in self._templates:
                if t.id == template_id:
                    return t
        return None

    def get_default(self) -> PromptTemplate:
        """获取默认模板（没有则返回内置模板）。"""
        self._ensure_loaded()
        with self._lock:
            for t in self._templates:
                if t.is_default:
                    return t
            # 回退：返回第一个模板
            if self._templates:
                return self._templates[0]
            # 极端情况：返回内置模板对象（不在列表中）
            return PromptTemplate(
                id="builtin_default", name="默认模板",
                system_prompt=BUILTIN_SYSTEM_PROMPT,
                user_prompt=BUILTIN_USER_PROMPT,
                is_default=True,
            )

    def create(self, name: str, system_prompt: str, user_prompt: str = "",
               description: str = "", is_default: bool = False) -> PromptTemplate:
        """创建新模板。"""
        self._ensure_loaded()
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        template = PromptTemplate(
            id=uuid.uuid4().hex[:12],
            name=name,
            description=description,
            system_prompt=system_prompt,
            user_prompt=user_prompt or BUILTIN_USER_PROMPT,
            is_default=is_default,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            if is_default:
                # 取消其他模板的默认标记
                for t in self._templates:
                    t.is_default = False
            self._templates.insert(0, template)
            self._save()
        return template

    def update(self, template_id: str, **kwargs) -> PromptTemplate | None:
        """更新模板字段。"""
        self._ensure_loaded()
        with self._lock:
            for t in self._templates:
                if t.id == template_id:
                    for k, v in kwargs.items():
                        if hasattr(t, k):
                            setattr(t, k, v)
                    t.updated_at = time.strftime("%Y-%m-%dT%H:%M:%S")
                    if kwargs.get("is_default"):
                        for other in self._templates:
                            if other.id != template_id:
                                other.is_default = False
                    self._save()
                    return t
        return None

    def delete(self, template_id: str) -> bool:
        """删除模板（不允许删除内置默认）。"""
        if template_id == "builtin_default":
            return False
        self._ensure_loaded()
        with self._lock:
            before = len(self._templates)
            self._templates = [t for t in self._templates if t.id != template_id]
            if len(self._templates) < before:
                self._save()
                return True
        return False

    def set_default(self, template_id: str) -> bool:
        """设为默认模板。"""
        return self.update(template_id, is_default=True) is not None

    def count(self) -> int:
        self._ensure_loaded()
        with self._lock:
            return len(self._templates)

    @staticmethod
    def get_variables() -> dict[str, str]:
        """返回可用变量名及其说明（供前端展示）。"""
        return dict(TEMPLATE_VARIABLES)
