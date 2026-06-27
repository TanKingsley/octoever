"""
API 请求 / 响应 Pydantic 模型。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# ---- Request ----

class NLQueryRequest(BaseModel):
    question: str = Field(..., description="用户的自然语言问题", min_length=1, max_length=2000)
    dialect: str = Field(default="SQL", description="目标 SQL 方言，如 MySQL, PostgreSQL, SQLite")
    execute: bool = Field(default=False, description="是否直接执行生成的 SQL")
    include_explanation: bool = Field(default=False, description="是否返回 SQL 的解释")
    include_insight: bool = Field(default=True, description="是否生成数据洞察和推荐追问")
    top_k_schema: int = Field(default=8, ge=1, le=50, description="Schema 检索的 Top-K 表数")
    top_k_fewshot: int = Field(default=5, ge=0, le=20, description="Few-shot 检索的 Top-K 示例数")
    conversation_id: str | None = Field(default=None, description="多轮对话 ID，为空则单次查询")
    prompt_template_id: str | None = Field(default=None, description="Prompt 模板 ID，为空则使用默认模板")
    insight_template_id: str | None = Field(default=None, description="洞察模板 ID，为空则使用默认模板")
    enable_masking: bool = Field(default=False, description="是否启用数据脱敏")


class TrainExampleRequest(BaseModel):
    question: str = Field(..., min_length=1)
    sql: str = Field(..., min_length=1)
    tag: str | None = None
    description: str = ""


class TrainBatchRequest(BaseModel):
    examples: list[TrainExampleRequest] = Field(..., min_length=1, max_length=100)
    tag: str | None = None


class ExecuteSQLRequest(BaseModel):
    sql: str = Field(..., min_length=1, max_length=10000)
    limit: int | None = Field(default=None, ge=1, le=10000)


class ExportRequest(BaseModel):
    columns: list[str] = Field(..., min_length=1)
    rows: list[list[Any]] = Field(default_factory=list)
    format: str = Field(default="xlsx", description="xlsx | csv")


# ---- Response ----

class SQLResult(BaseModel):
    question: str = ""
    sql: str
    explanation: str = ""
    executed: bool = False
    columns: list[str] = []
    rows: list[list[Any]] = []
    row_count: int = 0
    truncated: bool = False
    execution_error: str | None = None
    validation_errors: list[str] = []
    retry_count: int = 0
    from_cache: bool = False
    conversation_id: str | None = None
    insight: str = ""
    followup_questions: list[str] = []
    analysis_type: str = ""
    total_elapsed_ms: int = 0


class SchemaInfo(BaseModel):
    tables: list[dict[str, Any]]
    ddl: str


class HealthResponse(BaseModel):
    status: str  # "ok" | "degraded" | "down"
    database_connected: bool
    database_dialect: str = ""
    table_count: int = 0
    engine: str = ""
    model: str = ""
    llm_configured: bool = False
    chroma_ok: bool = False
    embedding_ok: bool = False
    embedding_model: str = ""


# ---- History / Favorites ----

class HistoryEntryOut(BaseModel):
    id: str
    question: str
    sql: str
    created_at: str
    favorite: bool = False
    dialect: str = "SQL"
    row_count: int = 0
    from_cache: bool = False


class HistoryListOut(BaseModel):
    entries: list[HistoryEntryOut]
    total: int
    favorite_count: int


class HistoryStatsOut(BaseModel):
    total: int
    favorite_count: int


# ---- Annotation ----

class AnnotationCreate(BaseModel):
    question: str = Field(..., min_length=1)
    original_sql: str = Field(..., min_length=1)
    tags: list[str] = []


class AnnotationUpdate(BaseModel):
    corrected_sql: str | None = None
    rating: int = Field(default=0, ge=0, le=5)
    comment: str = ""
    reviewer: str = ""
    status: str = "pending"  # pending | approved | rejected | corrected


class AnnotationOut(BaseModel):
    id: str
    question: str
    original_sql: str
    corrected_sql: str | None = None
    rating: int = 0
    comment: str = ""
    reviewer: str = ""
    tags: list[str] = []
    status: str = "pending"
    created_at: str = ""
    reviewed_at: str | None = None


class AnnotationListOut(BaseModel):
    entries: list[AnnotationOut]
    total: int
    stats: dict[str, Any] = {}


# ---- Stats / Dashboard ----

class DashboardOut(BaseModel):
    overview: dict[str, Any]
    daily_trend: list[dict[str, Any]]
    top_tables: list[dict[str, Any]]
    dialect_distribution: list[dict[str, Any]]
    cache: dict[str, Any]
    annotations: dict[str, Any]


# ---- Conversation ----

class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: str = ""
    updated_at: str = ""
    turn_count: int = 0


class ConversationTurnOut(BaseModel):
    id: str
    conversation_id: str
    question: str
    sql: str
    created_at: str = ""


class ConversationDetailOut(BaseModel):
    id: str
    title: str
    created_at: str = ""
    updated_at: str = ""
    turns: list[ConversationTurnOut]


# ---- Prompt Templates ----

class PromptTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    system_prompt: str = Field(..., min_length=1)
    user_prompt: str = ""
    is_default: bool = False


class PromptTemplateUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    user_prompt: str | None = None
    is_default: bool | None = None


class PromptTemplateOut(BaseModel):
    id: str
    name: str
    description: str = ""
    system_prompt: str = ""
    user_prompt: str = ""
    is_default: bool = False
    created_at: str = ""
    updated_at: str = ""


class PromptVariablesOut(BaseModel):
    variables: dict[str, str]
