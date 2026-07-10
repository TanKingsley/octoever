"""意图分类测试。"""
import pytest
from octoever.api.pipeline import _classify_intent


class TestIntentClassification:
    async def test_meta_table_list(self):
        assert await _classify_intent("有哪些表") == "meta"
        assert await _classify_intent("显示所有表") == "meta"
        assert await _classify_intent("数据库有哪些表") == "meta"

    async def test_meta_table_info(self):
        assert await _classify_intent("users表结构") == "meta"
        assert await _classify_intent("orders表有哪些字段") == "meta"
        assert await _classify_intent("表都有哪些信息") == "meta"

    async def test_meta_table_purpose(self):
        assert await _classify_intent("orders表是干嘛的") == "meta"
        assert await _classify_intent("目前一共有几张表") == "meta"

    async def test_edit_instructions(self):
        assert await _classify_intent("只看上个月的") == "edit"
        assert await _classify_intent("按金额排序") == "edit"
        assert await _classify_intent("加上status条件") == "edit"
        assert await _classify_intent("不要新疆的") == "edit"

    async def test_chat(self):
        assert await _classify_intent("你好") == "chat"

    async def test_query_default(self):
        assert await _classify_intent("查询本月销售额") == "query"
