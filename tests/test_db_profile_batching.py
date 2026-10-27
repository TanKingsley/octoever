"""表概览（db_profile）：分批并发 + 按数据源隔离（2026-10-27）。

两件事都是"接第三方库"时才暴露的：
1. 全库一次性塞给模型 ⇒ 大库超上下文/超时，且**一失败整库降级**；
2. 缓存只按租户、生成只连默认库 ⇒ 第二个数据源拿到**别的库**的表概览，
   而 schema 摘要是对的 —— 答案看着正常，描述的是另一张表。
"""

from __future__ import annotations

import asyncio
import json
import re

import pytest

from octoever.db import db_profile
from octoever.db.connector import TableInfo


@pytest.fixture(autouse=True)
def _clean_memo():
    """memo 是进程级缓存 ⇒ 不清就会「上一个测试的概览」让生成被跳过（静默假绿）。"""
    db_profile._memo.clear()
    yield
    db_profile._memo.clear()


def _tables(n: int) -> list[TableInfo]:
    return [TableInfo(f"t{i:02d}", [{"name": f"c{i}", "comment": f"字段{i}"}], [],
                      comment=f"表{i}说明") for i in range(n)]


class _FakeLLM:
    """把收到的 schema 原样回吐，并记下每次的提示词（判分批与顺序）。"""

    def __init__(self, fail_on=()):
        self.prompts: list[str] = []
        self.fail_on = set(fail_on)

    async def ainvoke(self, messages):
        prompt = messages[0].content
        self.prompts.append(prompt)
        idx = len(self.prompts) - 1
        if idx in self.fail_on:
            raise RuntimeError("boom")
        schema = prompt.split("数据库表结构：", 1)[-1]

        class _R:
            content = schema

        return _R()


def _wire(monkeypatch, llm):
    import octoever.interpreter as I
    monkeypatch.setattr(I, "_get_light_llm", lambda *a, **k: llm)


def _names(text: str) -> list[str]:
    return re.findall(r"^## (\S+)", text, re.M)


def test_small_db_is_a_single_call(monkeypatch):
    """≤ 一批的库仍然只发 1 次调用 —— 小库行为与分批之前一模一样。"""
    llm = _FakeLLM()
    _wire(monkeypatch, llm)
    out = asyncio.run(db_profile._generate_profile("t", _tables(3)))
    assert len(llm.prompts) == 1
    assert _names(out) == ["t00", "t01", "t02"]


def test_large_db_is_batched_and_keeps_table_order(monkeypatch):
    """12 张表 ⇒ 3 批（每批 ≤5），拼回来的**表序必须与原来一致**。

    🔴 顺序不是洁癖：这段文本会被整段注入 SQL 生成提示词，顺序一变
    连缓存前缀都换掉（见提示词前缀缓存那套）。
    """
    llm = _FakeLLM()
    _wire(monkeypatch, llm)
    tables = _tables(12)
    out = asyncio.run(db_profile._generate_profile("t", tables))

    assert len(llm.prompts) == 3
    for p in llm.prompts:
        assert len(_names(p.split("数据库表结构：", 1)[-1])) <= db_profile._PROFILE_BATCH_TABLES
    assert _names(out) == [t.name for t in tables]


def test_one_failed_batch_degrades_only_itself(monkeypatch):
    """某一批挂了 ⇒ **只降级那一批**（纯注释），其余照用模型结果，⛔ 不许整库降级。"""
    llm = _FakeLLM(fail_on={1})
    _wire(monkeypatch, llm)
    out = asyncio.run(db_profile._generate_profile("t", _tables(12)))
    assert _names(out) == [f"t{i:02d}" for i in range(12)]
    # 失败那批降级后仍带「未注明/字段」形状，且整段非空
    assert "字段5" in out


class _FakeConnector:
    def __init__(self, tables):
        self._tables = tables

    def get_all_tables_info(self):
        return self._tables


def test_profile_is_cached_per_datasource(monkeypatch, tmp_path):
    """🔴 本批主判据：第二个数据源**不许**拿到默认库的表概览。

    变异：`get_connector(tenant_id)` 不带 datasource ⇒ 两个数据源拿到同一份文本。
    """
    import octoever.db.tenant_connector as TC

    calls: list[tuple] = []

    def _conn(tenant_id="default", datasource_id=None, *a, **k):
        calls.append((tenant_id, datasource_id))
        return _FakeConnector(_tables(2) if not datasource_id else _tables(4))

    monkeypatch.setattr(TC, "get_connector", _conn)
    llm = _FakeLLM()
    _wire(monkeypatch, llm)

    asyncio.run(db_profile.get_db_profile("t", persist_dir=str(tmp_path)))
    asyncio.run(db_profile.get_db_profile("t", datasource_id="ds2",
                                          persist_dir=str(tmp_path)))

    assert ("t", "ds2") in calls, "生成时没连该数据源"
    assert _names(db_profile.get_db_profile_sync("t")) == ["t00", "t01"]
    assert _names(db_profile.get_db_profile_sync("t", datasource_id="ds2")) == \
        ["t00", "t01", "t02", "t03"]
    # 落盘也必须是两个文件
    assert (tmp_path / "db_profile.json").exists()
    assert (tmp_path / "db_profile@ds2.json").exists()


def test_profile_file_carries_the_fingerprint(monkeypatch, tmp_path):
    """指纹随文件走：schema 变了要能自动失效（⛔ 别只靠进程内 memo）。"""
    import octoever.db.tenant_connector as TC
    monkeypatch.setattr(TC, "get_connector", lambda *a, **k: _FakeConnector(_tables(2)))
    _wire(monkeypatch, _FakeLLM())
    asyncio.run(db_profile.get_db_profile("t", persist_dir=str(tmp_path)))
    data = json.loads((tmp_path / "db_profile.json").read_text(encoding="utf-8"))
    assert data["fingerprint"] == db_profile._schema_fingerprint(_tables(2))
    assert data["text"]


# ═══════════════════════════════════════════════════════════
# 变异装置（`python scripts/mutate.py tests/test_db_profile_batching.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 退回"全库一次性塞给模型"⇒ 大库超上下文，且一批失败就整库降级
    ("B1 不分批（全库一次生成）", "src/octoever/db/db_profile.py",
     "    chunks = [tables[i:i + _PROFILE_BATCH_TABLES]\n"
     "              for i in range(0, len(tables), _PROFILE_BATCH_TABLES)]\n",
     "    chunks = [tables]\n",
     "tests/test_db_profile_batching.py::test_large_db_is_batched_and_keeps_table_order"),

    # 拼回时不保序 ⇒ 注入提示词的文本顺序随批次调度变化（缓存前缀永远命中不了）
    # 锚必须带上前面那行注释：`return "\n".join(blocks)` 在 _build_comment_text 里
    # 是 8 空格缩进的同一串，只锚它会出现两次。
    ("B2 批结果拼回不保序", "src/octoever/db/db_profile.py",
     '    blocks = await asyncio.gather(*[_one(c) for c in chunks])\n'
     '    return "\\n".join(blocks)\n',
     '    blocks = await asyncio.gather(*[_one(c) for c in chunks])\n'
     '    return "\\n".join(reversed(blocks))\n',
     "tests/test_db_profile_batching.py::test_large_db_is_batched_and_keeps_table_order"),

    # 单批失败往外抛 ⇒ 整库降级（分批的意义没了）
    ("B3 单批失败拖垮整库", "src/octoever/db/db_profile.py",
     '                logger.warning(f"表概览第 {len(chunk)} 张表的一批生成失败，这批降级为注释拼接: {e}")\n'
     '                return _build_comment_text(chunk, header=False)\n',
     '                raise\n',
     "tests/test_db_profile_batching.py::test_one_failed_batch_degrades_only_itself"),

    # 生成时不带数据源 ⇒ 第二个数据源拿到默认库的概览（本批要修的那个 bug）
    ("B4 概览不按数据源生成", "src/octoever/db/db_profile.py",
     "    tables = get_connector(tenant_id, ds or None).get_all_tables_info()\n",
     "    tables = get_connector(tenant_id).get_all_tables_info()\n",
     "tests/test_db_profile_batching.py::test_profile_is_cached_per_datasource"),
]
