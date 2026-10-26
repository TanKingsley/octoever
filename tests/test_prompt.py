"""
PromptTemplateStore 测试。
"""

import tempfile
from pathlib import Path

import pytest

from octoever.prompt.store import (
    PromptTemplateStore,
    BUILTIN_SYSTEM_PROMPT,
    BUILTIN_USER_PROMPT,
    TEMPLATE_VARIABLES,
)


class TestPromptTemplateStore:
    """测试 Prompt 模板存储的 CRUD 操作。"""

    @pytest.fixture
    def store(self):
        with tempfile.TemporaryDirectory() as tmp:
            yield PromptTemplateStore(file_path=str(Path(tmp) / "test_prompts.json"))

    def test_builtin_default_created(self, store):
        """空存储应自动创建内置默认模板。"""
        templates = store.list_all()
        assert len(templates) >= 4  # 4 builtins: default, conservative, expert, Chinese
        assert templates[0].id == "builtin_default"
        assert templates[0].is_default is True
        assert "expert SQL query generator" in templates[0].system_prompt

    def test_get_default(self, store):
        tpl = store.get_default()
        assert tpl.is_default is True
        assert tpl.system_prompt == BUILTIN_SYSTEM_PROMPT

    def test_create_template(self, store):
        tpl = store.create(
            name="简洁模板",
            system_prompt="You are SQL expert. Schema: {schema_prompt}",
            description="最简模板",
        )
        assert tpl.name == "简洁模板"
        assert tpl.description == "最简模板"
        # user_prompt 应使用默认值
        assert "{question}" in tpl.user_prompt or tpl.user_prompt == BUILTIN_USER_PROMPT

    def test_create_with_id(self, store):
        """固定 id 创建：可 get 到；重复创建幂等返回已有记录。"""
        tpl = store.create_with_id("custom_id1", name="固定ID模板", system_prompt="prompt A")
        assert tpl.id == "custom_id1"
        got = store.get("custom_id1")
        assert got is not None and got.system_prompt == "prompt A"

        again = store.create_with_id("custom_id1", name="重名", system_prompt="prompt B")
        assert again.id == "custom_id1"
        assert again.system_prompt == "prompt A"  # 幂等，不覆盖已有记录
        assert store.get("custom_id1").system_prompt == "prompt A"

    def test_create_delegates_to_create_with_id(self, store):
        """create 仍是 uuid id，行为不变（回归）。"""
        tpl = store.create(name="委托", system_prompt="p")
        assert tpl.id and tpl.id != "custom_id1"
        assert store.get(tpl.id) is not None

    def test_create_as_default(self, store):
        tpl = store.create(name="新默认", system_prompt="prompt", is_default=True)
        assert tpl.is_default is True

        # 其他模板的默认标记应被取消
        builtin = store.get("builtin_default")
        assert builtin.is_default is False

        assert store.get_default().id == tpl.id

    def test_update_template(self, store):
        tpl = store.create(name="v1", system_prompt="old prompt")
        updated = store.update(tpl.id, name="v2", system_prompt="new prompt")
        assert updated.name == "v2"
        assert updated.system_prompt == "new prompt"

    def test_update_set_default(self, store):
        tpl = store.create(name="new def", system_prompt="p")
        store.update(tpl.id, is_default=True)
        assert store.get("builtin_default").is_default is False
        assert store.get(tpl.id).is_default is True

    def test_update_not_found(self, store):
        assert store.update("nonexistent", name="x") is None

    def test_delete_template(self, store):
        tpl = store.create(name="可删除", system_prompt="p")
        assert store.delete(tpl.id) is True
        assert store.delete(tpl.id) is False
        assert store.get(tpl.id) is None

    def test_cannot_delete_builtin(self, store):
        assert store.delete("builtin_default") is False

    def test_set_default(self, store):
        tpl = store.create(name="设为默认", system_prompt="p")
        assert store.set_default(tpl.id) is True
        assert store.set_default("nonexistent") is False
        assert store.get(tpl.id).is_default is True
        assert store.get("builtin_default").is_default is False

    def test_get_variables(self):
        vars = PromptTemplateStore.get_variables()
        assert "schema_prompt" in vars
        assert "fewshot_prompt" in vars
        assert "question" in vars
        assert "dialect" in vars
        assert "conversation_history" in vars
        # `last_sql` 是渲染层真实提供的变量（`langchain_agent._generate_once`），
        # 此前漏登记 ⇒ 灰度保存校验会误拒 `{last_sql}`。
        assert "last_sql" in vars
        assert len(vars) == 6

    def test_count(self, store):
        builtin_ct = store.count()
        assert builtin_ct >= 4  # 4 builtins
        store.create(name="t2", system_prompt="p")
        assert store.count() == builtin_ct + 1

    def test_list_all(self, store):
        builtin_ct = len(store.list_all())
        store.create(name="A", system_prompt="a")
        store.create(name="B", system_prompt="b")
        templates = store.list_all()
        assert len(templates) == builtin_ct + 2  # builtins + A + B

    def test_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "persist.json")
            s1 = PromptTemplateStore(file_path=path)
            tpl = s1.create(name="持久化", system_prompt="test prompt", description="desc")
            s1.set_default(tpl.id)

            s2 = PromptTemplateStore(file_path=path)
            found = s2.get(tpl.id)
            assert found.name == "持久化"
            assert found.description == "desc"
            assert s2.get_default().id == tpl.id

    def test_template_variable_substitution(self):
        """验证模板变量替换逻辑。"""
        system_tpl = "Schema: {schema_prompt}\nExamples: {fewshot_prompt}\nHistory: {conversation_history}"
        user_tpl = "Q: {question}\nDialect: {dialect}"

        vars = {
            "schema_prompt": "[users, orders]",
            "fewshot_prompt": "Q: count → SELECT COUNT(*)",
            "question": "查询用户数",
            "dialect": "MySQL",
            "conversation_history": "Q1: 查询 → SELECT 1",
        }

        formatted_sys = system_tpl.format(**vars)
        formatted_usr = user_tpl.format(**vars)

        assert "[users, orders]" in formatted_sys
        assert "SELECT COUNT(*)" in formatted_sys
        assert "SELECT 1" in formatted_sys
        assert "查询用户数" in formatted_usr
        assert "MySQL" in formatted_usr

    def test_missing_variable_graceful(self):
        """模板中引用了不存在的变量应抛出 KeyError（由调用方处理）。"""
        tpl = "Hello {nonexistent}"
        with pytest.raises(KeyError):
            tpl.format(schema_prompt="test")


class TestSelectStarRulePromotion:
    """规则 10（禁裸 `SELECT *`）2026-10-26 经 O-14 灰度试点转正后的口径。

    这两条断言是**刻意的文案耦合**：改措辞就该变红，逼人重新确认两件事，
    而不是让规则被悄悄改写 ——
    ① `COUNT(*)` 例外不能丢（丢了最常用的计数查询会一起退化成显式列）；
    ② DDL/DML 那条**证据不足**，⛔ 不许顺手抄进稳定模板（它还留在灰度里）。
    """

    def test_rule10_present_with_count_exemption(self):
        assert "Never use `SELECT *`" in BUILTIN_SYSTEM_PROMPT
        assert "except inside aggregate functions such as `COUNT(*)`" in BUILTIN_SYSTEM_PROMPT

    def test_dml_rule_still_only_in_gray(self):
        assert "Never generate DDL" not in BUILTIN_SYSTEM_PROMPT


# ⚠️ 五元组：(名称, 被变异文件, 原文串, 变异后串, 必红节点)
MUTATIONS = [
    ("P1 去掉 COUNT(*) 例外（计数查询跟着退化）",
     "src/octoever/prompt/store.py",
     "except inside aggregate functions such as `COUNT(*)`",
     "except inside subqueries",
     "tests/test_prompt.py::TestSelectStarRulePromotion::test_rule10_present_with_count_exemption"),

    ("P2 把证据不足的 DDL/DML 规则顺手抄进稳定模板",
     "src/octoever/prompt/store.py",
     "break as soon as the schema changes.\n",
     "break as soon as the schema changes. Never generate DDL (CREATE/DROP/ALTER/TRUNCATE).\n",
     "tests/test_prompt.py::TestSelectStarRulePromotion::test_dml_rule_still_only_in_gray"),
]
