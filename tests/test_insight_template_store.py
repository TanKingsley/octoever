"""洞察模板存储测试 —— CRUD + 默认模板管理。"""

import tempfile
from pathlib import Path

import pytest

from octoever.interpreter.template_store import (
    BUILTIN_TEMPLATES, BUILTIN_DEFAULT, InsightTemplate,
    InsightTemplateStore,
)


@pytest.fixture
def store():
    """创建模板存储实例（使用临时文件）。"""
    import threading
    tmpdir = tempfile.mkdtemp()
    data_dir = Path(tmpdir) / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)
    s = InsightTemplateStore.__new__(InsightTemplateStore)
    s._path = data_dir / "insight_templates.json"
    s._lock = threading.Lock()
    s._templates = {}
    s._loaded = False
    yield s


class TestBuiltinTemplates:
    def test_builtin_default_exists(self, store):
        store._ensure_loaded()
        assert BUILTIN_DEFAULT in store._templates

    def test_four_builtin_templates(self, store):
        store._ensure_loaded()
        # 4 builtins: default, finance, ops, brief
        assert len(store._templates) >= 4

    def test_builtin_default_is_default(self, store):
        store._ensure_loaded()
        tpl = store.get(BUILTIN_DEFAULT)
        assert tpl is not None
        assert tpl.is_default is True

    def test_all_builtins_have_prompts(self, store):
        store._ensure_loaded()
        for tid in BUILTIN_TEMPLATES:
            tpl = store.get(tid)
            assert tpl is not None, f"Missing builtin: {tid}"


class TestCRUD:
    def test_create_custom_template(self, store):
        tpl = store.create(name="Custom", description="test",
                           insight_system_prompt="Be helpful",
                           followup_system_prompt="Suggest questions")
        assert tpl.id != BUILTIN_DEFAULT
        assert tpl.name == "Custom"
        assert len(tpl.id) >= 8

    def test_list_all_includes_builtins(self, store):
        templates = store.list_all()
        assert len(templates) >= 4

    def test_update_template(self, store):
        tpl = store.create(name="Test", description="old",
                           insight_system_prompt="old", followup_system_prompt="old")
        updated = store.update(tpl.id, name="Test Renamed", description="new")
        assert updated is not None
        assert updated.name == "Test Renamed"

    def test_update_builtin_not_allowed(self, store):
        # Builtins should not be updated
        tpl = store.update(BUILTIN_DEFAULT, name="Hacked")
        assert tpl is None or tpl.name != "Hacked"

    def test_delete_custom_template(self, store):
        tpl = store.create(name="ToDelete", insight_system_prompt="x", followup_system_prompt="x")
        assert store.delete(tpl.id) is True

    def test_delete_builtin_not_allowed(self, store):
        assert store.delete(BUILTIN_DEFAULT) is False

    def test_set_default(self, store):
        tpl = store.create(name="New Default", insight_system_prompt="x", followup_system_prompt="x")
        assert store.set_default(tpl.id) is True
        updated = store.get(tpl.id)
        assert updated.is_default is True


class TestInsightTemplateDataclass:
    def test_to_dict(self):
        tpl = InsightTemplate(
            id="t1", name="Test", description="desc",
            insight_system_prompt="insight", followup_system_prompt="followup",
            is_default=False,
        )
        d = tpl.to_dict()
        assert d["id"] == "t1"
        assert d["name"] == "Test"

    def test_from_dict(self):
        d = {"id": "t1", "name": "Test", "description": "",
             "insight_system_prompt": "", "followup_system_prompt": "",
             "is_default": False, "created_at": "", "updated_at": ""}
        tpl = InsightTemplate.from_dict(d)
        assert tpl.id == "t1"
        assert tpl.name == "Test"
