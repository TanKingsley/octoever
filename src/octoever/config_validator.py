"""
启动配置校验 —— 在 lifespan startup 阶段检测配置问题并给出明确错误。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from .config import settings

logger = logging.getLogger(__name__)


@dataclass
class ValidationResult:
    """校验结果。"""

    ok: bool = True
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def validate_config() -> ValidationResult:
    """校验所有关键配置项，返回结果（不阻止启动，但记录错误/警告）。

    检测项：
    1. 数据库 URL 格式
    2. LLM API Key 配置
    3. Embedding 配置一致性
    4. ChromaDB 目录可写
    5. 安全配置合理性
    """
    result = ValidationResult()

    # ---- 1. Database ----
    db_url = settings.database_url
    if not db_url:
        result.errors.append("DATABASE_URL 未配置")
    elif not any(db_url.startswith(p) for p in (
        "sqlite://", "postgresql://", "postgresql+psycopg2://",
        "mysql://", "mysql+pymysql://", "mysql+mysqldb://",
        "oracle://", "oracle+oracledb://", "mssql://", "mssql+pyodbc://",
    )):
        result.warnings.append(f"数据库 URL 前缀不常见: {db_url[:60]}...")

    # SQLite 检查文件路径
    if db_url.startswith("sqlite:///"):
        db_path = db_url.replace("sqlite:///", "")
        if db_path and db_path != ":memory:":
            db_dir = Path(db_path).parent
            if not db_dir.exists():
                try:
                    db_dir.mkdir(parents=True, exist_ok=True)
                except Exception:
                    result.warnings.append(f"数据库目录无法自动创建: {db_dir}")

    # ---- 2. LLM ----
    if settings.llm_provider == "openai" and not settings.openai_api_key:
        result.errors.append("LLM provider=openai 但 OPENAI_API_KEY 未设置")
    elif settings.llm_provider == "anthropic" and not settings.anthropic_api_key:
        result.errors.append("LLM provider=anthropic 但 ANTHROPIC_API_KEY 未设置")

    # ---- 3. Embedding ----
    if settings.embedding_provider == "openai" and not settings.openai_api_key:
        result.errors.append("Embedding provider=openai 但 OPENAI_API_KEY 未设置（与 LLM 共用密钥）")
    elif settings.embedding_provider == "local":
        try:
            from sentence_transformers import SentenceTransformer
            # 不加载模型，只验证模块可用
        except ImportError:
            result.errors.append(
                "Embedding provider=local 需要 sentence-transformers 包，"
                "请 pip install sentence-transformers 或改用 embedding_provider=openai"
            )
    elif settings.embedding_provider == "http":
        if not str(getattr(settings, "embedding_service_url", "") or "").strip():
            result.errors.append(
                "Embedding provider=http 但 EMBEDDING_SERVICE_URL 未设置")

    # ---- 4. ChromaDB ----
    chroma_dir = Path(settings.chroma_persist_dir)
    try:
        chroma_dir.mkdir(parents=True, exist_ok=True)
        # 测试可写
        test_file = chroma_dir / ".write_test"
        test_file.touch()
        test_file.unlink()
    except (OSError, PermissionError) as e:
        result.errors.append(f"ChromaDB 持久化目录不可写: {chroma_dir} ({e})")

    # ---- 5. 安全 ----
    if settings.sql_timeout <= 0:
        result.warnings.append(f"sql_timeout={settings.sql_timeout}s 过小，可能影响正常查询")
    if settings.sql_timeout > 300:
        result.warnings.append(f"sql_timeout={settings.sql_timeout}s 较大，建议不超过 300s")
    if settings.max_result_rows > 10000:
        result.warnings.append(f"max_result_rows={settings.max_result_rows} 较大，可能导致内存问题")

    # Cache
    if settings.cache_enabled:
        if not (0 < settings.cache_similarity_threshold < 1):
            result.warnings.append(
                f"cache_similarity_threshold={settings.cache_similarity_threshold} "
                f"应在 0-1 之间，建议 0.05-0.15"
            )

    # Auth — JWT 密钥
    if settings.jwt_secret == "octoever-dev-secret-change-in-production":
        result.errors.append("JWT_SECRET 仍为默认开发密钥，请通过环境变量 JWT_SECRET 设置生产密钥（至少 32 字符随机字符串）")
    elif len(settings.jwt_secret) < 16:
        result.warnings.append(f"JWT_SECRET 长度 {len(settings.jwt_secret)} 字符，建议 >= 32 字符")

    # 邮件加密密钥：用了 SMTP 却未设独立加密密钥 → 提示（回退派生仍可用，但建议解耦）
    if settings.smtp_password or settings.smtp_username:
        if not settings.email_encryption_key:
            result.warnings.append(
                "EMAIL_ENCRYPTION_KEY 未设置：设置页 SMTP 密码回退用 JWT_SECRET 带盐派生加密，"
                "泄漏 JWT_SECRET 仍会连带泄出；建议设置独立随机密钥与 JWT 解耦"
            )

    # CORS
    cors_origins = settings.cors_origins.strip()
    if cors_origins == "*":
        result.warnings.append(
            "CORS_ORIGINS=* 允许任意域名跨域访问 API。"
            "生产环境请设置为具体域名，如 CORS_ORIGINS=https://your-domain.com"
        )

    # ---- Log results ----
    if result.errors:
        logger.error(f"配置校验发现 {len(result.errors)} 个错误:")
        for e in result.errors:
            logger.error(f"  ❌ {e}")
    if result.warnings:
        logger.warning(f"配置校验发现 {len(result.warnings)} 个警告:")
        for w in result.warnings:
            logger.warning(f"  ⚠️  {w}")
    if not result.errors and not result.warnings:
        logger.info("✅ 配置校验通过")

    result.ok = len(result.errors) == 0
    return result
