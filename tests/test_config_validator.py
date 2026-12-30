"""配置校验器测试 —— 数据库/LLM/Embedding/ChromaDB/安全 校验。"""

import pytest

from octoever.config_validator import ValidationResult, validate_config


@pytest.fixture
def mock_settings(monkeypatch):
    """恢复默认设置。"""
    from octoever.config import settings as s
    yield s
    # teardown handled by monkeypatch


class TestDatabaseValidation:
    def test_empty_url(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "database_url", "")
        result = validate_config()
        assert any("DATABASE_URL" in e for e in result.errors)

    def test_sqlite_url(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "database_url", "sqlite:///:memory:")
        result = validate_config()
        assert not any("DATABASE_URL" in e for e in result.errors)

    def test_mysql_url(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "database_url", "mysql+pymysql://localhost/test")
        result = validate_config()
        assert not any("DATABASE_URL" in e for e in result.errors)

    def test_unknown_prefix(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "database_url", "redis://localhost:6379/0")
        result = validate_config()
        assert any("前缀" in w for w in result.warnings)


class TestLLMValidation:
    def test_openai_no_key(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "llm_provider", "openai")
        monkeypatch.setattr(mock_settings, "openai_api_key", "")
        result = validate_config()
        assert any("OPENAI_API_KEY" in e for e in result.errors)

    def test_openai_with_key(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "llm_provider", "openai")
        monkeypatch.setattr(mock_settings, "openai_api_key", "sk-test123")
        result = validate_config()
        assert not any("OPENAI_API_KEY" in e for e in result.errors)


class TestEmbeddingValidation:
    def test_openai_embedding_no_key(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "embedding_provider", "openai")
        monkeypatch.setattr(mock_settings, "openai_api_key", "")
        result = validate_config()
        assert any("OPENAI_API_KEY" in e for e in result.errors)

    def test_http_embedding_requires_url(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "embedding_provider", "http")
        monkeypatch.setattr(mock_settings, "embedding_service_url", "")
        result = validate_config()
        assert any("EMBEDDING_SERVICE_URL" in e for e in result.errors)


class TestSecurityValidation:
    def test_sql_timeout_too_small(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "sql_timeout", 0)
        result = validate_config()
        assert any("过小" in w for w in result.warnings)

    def test_sql_timeout_too_large(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "sql_timeout", 600)
        result = validate_config()
        assert any("较大" in w for w in result.warnings)

    def test_max_rows_too_large(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "max_result_rows", 50000)
        result = validate_config()
        assert any("内存" in w for w in result.warnings)

    def test_cache_threshold_out_of_range(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "cache_enabled", True)
        monkeypatch.setattr(mock_settings, "cache_similarity_threshold", 2.0)
        result = validate_config()
        assert any("0-1" in w for w in result.warnings)

    # 原 `test_api_key_too_short` 已删（2026-09-22，② API Key 落地）：
    # 它断言的是 `settings.api_key`（单一静态 key）的长度校验，而那个字段连同
    # `APIKeyMiddleware` 一起作为死代码删掉了。`monkeypatch.setattr` 对**不存在的
    # 属性**会抛 AttributeError ⇒ 这个用例留着会**直接弄红本文件**。
    # 新的密钥管理走「签发/吊销 + 逐 key 的 sha256」，没有「全局 key 长度」这个概念了。


class TestValidationResult:
    def test_default_ok(self):
        r = ValidationResult()
        assert r.ok is True
        assert r.errors == []
        assert r.warnings == []

    def test_with_errors(self):
        r = ValidationResult(errors=["bad"], ok=False)
        assert r.ok is False
        assert len(r.errors) == 1

    def test_ok_with_warnings(self):
        r = ValidationResult(warnings=["caution"])
        assert r.ok is True  # warnings don't make it fail
