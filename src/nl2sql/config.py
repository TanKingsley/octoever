"""
集中配置管理 —— 从 .env / 环境变量读取，通过 pydantic-settings 校验。
"""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- LLM ----
    llm_provider: Literal["openai", "anthropic"] = "openai"
    openai_api_key: str = "sk-61a3beff7041460f9bfd3eedb5382161"
    anthropic_api_key: str = ""
    openai_base_url: str | None = "https://api.deepseek.com/v1"
    sql_gen_model: str = "deepseek-chat"
    sql_gen_mode: Literal["direct", "agent"] = "direct"
    light_model: str = "deepseek-chat"

    # ---- 数据库 ----
    database_url: str = "mysql+pymysql://root:Cq19951128@localhost:3306/crawler"

    # ---- Embedding ----
    embedding_provider: Literal["local", "openai"] = "local"
    embedding_model: str = "all-MiniLM-L6-v2"

    # ---- 向量库 ----
    chroma_persist_dir: str = "./data/chroma"

    # ---- API ----
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # ---- 语义缓存 ----
    cache_enabled: bool = True
    cache_similarity_threshold: float = 0.08

    # ---- 安全 ----
    allow_execution: bool = True
    sql_timeout: int = 30
    max_result_rows: int = 1000

    # API 鉴权（为空则不启用）
    api_key: str = ""
    # 速率限制：每分钟每 IP 最大请求数（0=不限）
    rate_limit_per_minute: int = 0

    # ---- 多租户 ----
    jwt_secret: str = "e08ea32648310506587c1fcf495d8b23"
    # 租户配置: {"tenant_a": {"database_url": "postgresql://..."}}
    # 为空则所有用户共享默认数据库
    tenants: str = ""

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parent.parent.parent


# 全局单例
settings = Settings()
