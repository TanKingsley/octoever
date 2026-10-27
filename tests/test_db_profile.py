"""数据库表概览（db_profile）单元测试：指纹、缓存、LLM 降级。"""

from types import SimpleNamespace

import pytest

from octoever.db import db_profile
from octoever.db.connector import TableInfo


@pytest.fixture(autouse=True)
def _clean_memo():
    """每个测试前清空进程内 memo，避免跨测试串扰。"""
    db_profile._memo.clear()
    yield
    db_profile._memo.clear()


def _tables(version: int = 1) -> list[TableInfo]:
    """构造测试表；version=2 时给 case_info 加一列，模拟 schema 变化。"""
    case_info_cols = [
        {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True,
         "comment": "自增主键"},
        {"name": "case_no", "type": "VARCHAR(32)", "nullable": False, "primary_key": False,
         "comment": "案件编号"},
    ]
    if version >= 2:
        case_info_cols.append(
            {"name": "case_type", "type": "VARCHAR(16)", "nullable": True,
             "primary_key": False, "comment": "案件类型"})
    return [
        TableInfo(name="case_info", columns=case_info_cols,
                  foreign_keys=[], comment="案件基本信息表"),
        TableInfo(name="case_account", columns=[
            {"name": "id", "type": "INTEGER", "nullable": False, "primary_key": True,
             "comment": "账户自增主键"},
            {"name": "account_no", "type": "VARCHAR(32)", "nullable": False,
             "primary_key": False, "comment": "涉案银行卡号"},
        ], foreign_keys=[{"column": "case_no", "referred_table": "case_info",
                          "referred_column": "case_no"}], comment="涉案银行卡/支付账户表"),
    ]


class _FakeConnector:
    def __init__(self, tables):
        self._tables = tables

    def get_all_tables_info(self, use_cache: bool = True):
        return self._tables


def _make_fake_llm(text: str, *, fail: bool = False):
    class _FakeLLM:
        calls = 0

        async def ainvoke(self, messages):
            _FakeLLM.calls += 1
            if fail:
                raise RuntimeError("llm down")
            return SimpleNamespace(content=text)
    return _FakeLLM


def _patch(monkeypatch, tables, llm_cls):
    monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                        lambda tid="default", ds=None: _FakeConnector(tables))
    monkeypatch.setattr("octoever.interpreter._get_light_llm",
                        lambda role="dbprofile": llm_cls())


# ---- 指纹 ----

def test_fingerprint_changes_on_column_comment(monkeypatch):
    assert db_profile._schema_fingerprint(_tables(1)) != db_profile._schema_fingerprint(_tables(2))


def test_fingerprint_stable_for_same_schema(monkeypatch):
    assert db_profile._schema_fingerprint(_tables(1)) == db_profile._schema_fingerprint(_tables(1))


# ---- 生成 + 缓存 ----

async def test_first_generates_second_uses_cache(tmp_path, monkeypatch):
    llm = _make_fake_llm("## case_info 案件基本信息表\n用途：反诈案件主档。\n- id: 自增主键")
    _patch(monkeypatch, _tables(1), llm)

    first = await db_profile.get_db_profile("t1", persist_dir=str(tmp_path))
    assert "案件基本信息表" in first
    assert llm.calls == 1

    second = await db_profile.get_db_profile("t1", persist_dir=str(tmp_path))
    assert second == first
    assert llm.calls == 1, "指纹未变时不应重复调用 LLM"
    assert (tmp_path / "db_profile.json").exists()


async def test_schema_change_regenerates(tmp_path, monkeypatch):
    llm = _make_fake_llm("概览 v1")
    _patch(monkeypatch, _tables(1), llm)
    await db_profile.get_db_profile("t2", persist_dir=str(tmp_path))
    assert llm.calls == 1

    # schema 变化（加列）→ 指纹不同 → 重新生成
    _patch(monkeypatch, _tables(2), llm)
    await db_profile.get_db_profile("t2", persist_dir=str(tmp_path))
    assert llm.calls == 2


async def test_llm_failure_degrades_to_comments(tmp_path, monkeypatch):
    llm = _make_fake_llm("", fail=True)
    _patch(monkeypatch, _tables(1), llm)
    text = await db_profile.get_db_profile("t3", persist_dir=str(tmp_path))
    assert text, "LLM 失败应降级为注释拼接，不为空"
    assert "案件基本信息表" in text
    assert "- id: 自增主键" in text


# ---- 同步只读 ----

async def test_get_db_profile_sync_reads_cache(tmp_path, monkeypatch):
    llm = _make_fake_llm("同步缓存概览")
    _patch(monkeypatch, _tables(1), llm)
    await db_profile.get_db_profile("t4", persist_dir=str(tmp_path))
    assert db_profile.get_db_profile_sync("t4") == "同步缓存概览"
    assert db_profile.get_db_profile_sync("no_such_tenant") == ""
