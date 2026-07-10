"""路由注册完整性测试。"""
import pytest


class TestRouteRegistration:
    def test_routes_import(self):
        """确保所有子路由模块可正常导入。"""
        from octoever.api.routes import router
        assert router is not None

    def test_approval_routes_import(self):
        from octoever.api.routes_approval import router
        assert router is not None

    def test_masking_routes_import(self):
        from octoever.api.routes_masking import router
        assert router is not None


class TestConfig:
    def test_ollama_config(self):
        from octoever.config import settings
        assert hasattr(settings, 'ollama_base_url')
        assert settings.ollama_base_url == "http://localhost:11434"

    def test_chroma_config(self):
        from octoever.config import settings
        assert hasattr(settings, 'chroma_server_host')
        assert hasattr(settings, 'chroma_server_port')


class TestEmptyDiagnoser:
    async def test_diagnose_retry_suggestions(self):
        from octoever.confidence.empty_diagnoser import _generate_retry_suggestions
        card = await _generate_retry_suggestions(
            "查询金额大于5000的订单",
            "SELECT * FROM orders WHERE amount > 5000",
            "[orders]: id PK, amount DECIMAL, status VARCHAR",
        )
        assert "title" in card
        assert "body" in card
        assert len(card["body"]) > 20
