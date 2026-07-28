"""测试 fewshot store 数据和纯函数。"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from octoever.fewshot.store import (
    FewShotExample,
    FewShotStore,
    _sql_skeleton,
)


# ---------------------------------------------------------------------------
# FewShotExample
# ---------------------------------------------------------------------------

def test_example_auto_id():
    ex = FewShotExample(question="Q1", sql="SELECT 1")
    assert len(ex.id) == 10
    # 相同数据生成相同 ID
    ex2 = FewShotExample(question="Q1", sql="SELECT 1")
    assert ex.id == ex2.id


def test_example_to_prompt_text():
    ex = FewShotExample(question="统计用户数", sql="SELECT COUNT(*) FROM users")
    text = ex.to_prompt_text()
    assert "Q:" in text
    assert "SQL:" in text


def test_example_to_from_dict():
    ex = FewShotExample(
        question="Q", sql="S", tables=["users"], description="desc", tags=["tag1"]
    )
    d = ex.to_dict()
    restored = FewShotExample.from_dict(d)
    assert restored.question == "Q"
    assert restored.sql == "S"
    assert restored.tables == ["users"]
    assert restored.tags == ["tag1"]


# ---------------------------------------------------------------------------
# _sql_skeleton
# ---------------------------------------------------------------------------

def test_sql_skeleton_strips_values():
    assert _sql_skeleton("SELECT * FROM users WHERE id = 123") == \
        "SELECT * FROM USERS WHERE ID = ?"
    assert _sql_skeleton("select name from t where name='Alice'") == \
        "SELECT NAME FROM T WHERE NAME='?'"


def test_sql_skeleton_normalizes_whitespace():
    assert _sql_skeleton("SELECT   a,\n  b\nFROM   t") == "SELECT A, B FROM T"


# ---------------------------------------------------------------------------
# FewShotStore — 内存操作（不碰文件）
# ---------------------------------------------------------------------------

@pytest.fixture
def store():
    """创建一个使用临时文件的 store，但不实际写盘。"""
    with tempfile.TemporaryDirectory() as tmp:
        yield FewShotStore(file_path=Path(tmp) / "fewshot.json")


def test_add_and_get(store):
    ex = FewShotExample(question="Q1", sql="SELECT 1")
    store.add(ex)
    assert store.get(ex.id) is not None
    assert store.get(ex.id).question == "Q1"


def test_add_batch(store):
    ex1 = FewShotExample(question="Q1", sql="S1")
    ex2 = FewShotExample(question="Q2", sql="S2")
    store.add_batch([ex1, ex2])
    assert len(store.list_all()) == 2


def test_remove(store):
    ex = FewShotExample(question="Q", sql="S")
    store.add(ex)
    assert store.remove(ex.id) is True
    assert store.get(ex.id) is None
    assert store.remove("nonexistent") is False


def test_list_all(store):
    store.add(FewShotExample(question="Q1", sql="S1"))
    store.add(FewShotExample(question="Q2", sql="S2"))
    all_ex = store.list_all()
    assert len(all_ex) == 2


def test_search_by_tag(store):
    ex1 = FewShotExample(question="Q1", sql="S1", tags=["finance"])
    ex2 = FewShotExample(question="Q2", sql="S2", tags=["hr"])
    store.add(ex1)
    store.add(ex2)
    assert len(store.search_by_tag("finance")) == 1
    assert len(store.search_by_tag("hr")) == 1
    assert len(store.search_by_tag("nonexist")) == 0


def test_save_and_load(store):
    ex1 = FewShotExample(question="Q1", sql="S1")
    ex2 = FewShotExample(question="Q2", sql="S2")
    store.add(ex1)
    store.add(ex2)
    store.save()

    # 重新创建 store 加载同一文件
    store2 = FewShotStore(file_path=store.file_path)
    loaded = store2.load()
    assert len(loaded) == 2


def test_add_auto_dedup():
    store = FewShotStore(
        file_path=Path(tempfile.mkdtemp()) / "fewshot.json"
    )
    ex1 = FewShotExample(question="Q1", sql="SELECT a FROM t", tags=["auto"])
    store.add(ex1)
    # 添加相同骨架的 auto 条目 → 覆盖
    ex2 = FewShotExample(question="Q2", sql="SELECT b FROM t", tags=["auto"])
    store.add_auto(ex2)
    assert store.add_auto(ex2) is True  # 覆盖旧的
    assert len(store.list_all()) == 2  # 两个不同骨架

    # 手动条目不会被覆盖
    ex3 = FewShotExample(question="手动", sql="SELECT x FROM y", tags=["manual"])
    store.add(ex3)
    store.add_auto(ex3)  # 手动条目不受影响
    assert store.get(ex3.id) is not None


def test_load_nonexistent_file():
    store = FewShotStore(file_path=Path(tempfile.mkdtemp()) / "nonexistent.json")
    assert store.load() == []
