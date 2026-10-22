"""消费已落库数据（`source.consume_mode = "landing"`）—— 读路径与创建校验。

背景：抓取侧能完美入库、提取侧也能完美回写，但两者之间**没有工序**——
提取的 `_read_crawl` 是**现场重新抓取**（`engine_sources.py::_read_crawl`），所以
「抓到了 → 抽一遍」这条路以前只能靠"再抓一次"，既重复消耗抓取配额，也拿不到
"刚刚那一趟落库的行"这个精确范围。

本文件钉的是读路径的三件容易做错的事：

1. 🔴 **缺键 = recrawl**（`_is_landing`）。新能力必须显式打开，存量任务行为逐字节不变。
   ⚠️ 这条默认值与「缺键必须=开」那一类开关**方向相反**，别照抄。
2. 🔴 **选择器分档**：`snapshot_id` > `run_id` > 整表。连续任务的落地行 `task_id` 是
   常驻父 run id（所有轮次共用），单靠 run_id 分不开轮次 ⇒ 必须能按快照取。
3. 🔴 **落地表名与 persist 写路径同一份回退**（`output.target_table` → 按源 ID 现算的
   `crawl_<源ID后6位>` → `crawl_landing`）。另写一份 = 读写两张表，且**两边都不报错**。

⚠️ 未覆盖：`content_crypt` 开启时的解密分支（`decrypt_rows_human`）—— 没有专门用例，
   改动那段时需要补。
"""

from __future__ import annotations

import asyncio
import types
import uuid

import pytest
import sqlalchemy as sa

from octoever.crawl.persist import write_rows_to_table
from octoever.crawl.source_store import get_crawl_source_store
from octoever.db.tenant_connector import get_connector
from octoever.extraction.engine_sources import (
    _count_landing,
    _is_landing,
    _read_landing,
    _read_source,
)

TENANT = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        if not session.query(Tenant).filter(Tenant.tenant_id == TENANT).first():
            session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
            session.commit()
    finally:
        session.close()


@pytest.fixture
def emit():
    logs: list[tuple[str, str]] = []
    return lambda level, msg: logs.append((level, msg))


@pytest.fixture
def landing_table():
    """每例一张独立落地表（租户业务库是同一个 sqlite，表名不独立就会互相污染）。"""
    name = f"lt_{uuid.uuid4().hex[:10]}"
    engine = get_connector(TENANT).engine
    yield name, engine
    try:
        sa.Table(name, sa.MetaData(), autoload_with=engine).drop(engine, checkfirst=True)
    except Exception:
        pass


def _mk_source(table: str, *, output_over: dict | None = None, **over) -> dict:
    """建一个「输出到数据库」的采集源，返回完整配置（含 id）。"""
    output = {"mode": "db", "target_table": table}
    output.update(output_over or {})
    src = {
        "name": f"落库读取测试源 {table}",
        "status": "approved",
        "enabled": True,
        "type": "list_page",
        "seeds": ["https://example.com/list"],
        "allowed_domains": ["example.com"],
        "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "li.item a", "content_selector": ".detail", "pagination": ""},
        "output": output,
    }
    src.update(over)
    created = get_crawl_source_store().create(TENANT, src, "tester")
    assert created and created.get("id"), "采集源创建失败"
    return created


def _write(engine, table: str, rows: list[dict]) -> None:
    """用**真实写路径**落行（建表/补列/写值全走 persist 那一份）。"""
    write_rows_to_table(engine, table, rows, "append")


def _landing_source(sid: str, **over) -> dict:
    src = {"type": "crawl", "crawl_source_id": sid, "consume_mode": "landing"}
    src.update(over)
    return src


# ═══════════════ 默认值：缺键 = recrawl ═══════════════

def test_is_landing_missing_key_defaults_to_recrawl():
    """🔴 存量任务没有 `consume_mode` 键 ⇒ 一律重新抓取（行为逐字节不变）。"""
    assert _is_landing({"type": "crawl", "crawl_source_id": "cs_x"}) is False


def test_is_landing_case_insensitive():
    assert _is_landing({"consume_mode": "LANDING"}) is True
    assert _is_landing({"consume_mode": " landing "}) is True
    assert _is_landing({"consume_mode": "recrawl"}) is False


# ═══════════════ 读路径 ═══════════════

def test_read_landing_reads_rows_from_landing_table(landing_table, emit):
    """整表档：不发起抓取，逐行映射成 `{ref, content}`。"""
    table, engine = landing_table
    src = _mk_source(table)
    _write(engine, table, [
        {"ref": "crawl:http://example.com/a", "source_ref": "crawl:http://example.com/a",
         "content": "正文甲", "url": "http://example.com/a", "title": "甲", "task_id": "run_1"},
        {"ref": "crawl:http://example.com/b", "source_ref": "crawl:http://example.com/b",
         "content": "正文乙", "url": "http://example.com/b", "title": "乙", "task_id": "run_1"},
    ])
    items = asyncio.run(_read_landing(_landing_source(src["id"]), emit, TENANT))

    assert [i["ref"] for i in items] == ["crawl:http://example.com/a", "crawl:http://example.com/b"]
    assert [i["content"] for i in items] == ["正文甲", "正文乙"]
    assert items[0]["_url"] == "http://example.com/a"


def test_read_landing_filters_by_run_id(landing_table, emit):
    """run 档：只拿这一趟写入的行（`skip` 策略下老行不被触碰，恰好等于"本趟新行"）。"""
    table, engine = landing_table
    src = _mk_source(table)
    _write(engine, table, [
        {"ref": "crawl:http://example.com/old", "source_ref": "crawl:http://example.com/old",
         "content": "上一趟", "task_id": "run_1"},
        {"ref": "crawl:http://example.com/new", "source_ref": "crawl:http://example.com/new",
         "content": "这一趟", "task_id": "run_2"},
    ])
    items = asyncio.run(_read_landing(_landing_source(src["id"], run_id="run_2"), emit, TENANT))

    assert [i["ref"] for i in items] == ["crawl:http://example.com/new"]


def test_read_landing_events_reads_each_event_scope(landing_table, emit):
    """联动批次档：每条回执只取**自己那一趟**的行，跨回执按 ref 去重（后到者覆盖）。"""
    table, engine = landing_table
    src = _mk_source(table)
    _write(engine, table, [
        {"ref": "crawl:http://example.com/a", "source_ref": "crawl:http://example.com/a",
         "content": "旧正文", "task_id": "run_1"},
        {"ref": "crawl:http://example.com/a", "source_ref": "crawl:http://example.com/a",
         "content": "新正文", "task_id": "run_2"},
        {"ref": "crawl:http://example.com/b", "source_ref": "crawl:http://example.com/b",
         "content": "只有第二轮", "task_id": "run_2"},
    ])
    source = _landing_source(src["id"], handoff_events=[
        {"source_id": src["id"], "run_id": "run_1", "snapshot_id": None, "rows_new": 1},
        {"source_id": src["id"], "run_id": "run_2", "snapshot_id": None, "rows_new": 2},
    ])
    items = asyncio.run(_read_landing(source, emit, TENANT))

    assert [i["ref"] for i in items] == ["crawl:http://example.com/a", "crawl:http://example.com/b"]
    assert items[0]["content"] == "新正文"       # 后到的回执覆盖


def test_read_landing_events_expired_snapshot_falls_back_to_table(landing_table):
    """快照过期 ⇒ 回落落地表按 run 取数并 WARN（不是失败，否则旧回执永远重试）。"""
    table, engine = landing_table
    src = _mk_source(table)
    _write(engine, table, [
        {"ref": "crawl:http://example.com/a", "source_ref": "crawl:http://example.com/a",
         "content": "仍在表里", "task_id": "run_9"},
    ])
    logs: list[tuple[str, str]] = []
    source = _landing_source(src["id"], handoff_events=[
        {"source_id": src["id"], "run_id": "run_9", "snapshot_id": 99999999, "rows_new": 1},
    ])
    items = asyncio.run(_read_landing(source, lambda lv, m: logs.append((lv, m)), TENANT))

    assert [i["content"] for i in items] == ["仍在表里"]
    assert any(lv == "WARN" and "已过期或不存在" in m for lv, m in logs)


def test_read_landing_skips_blank_content(landing_table, emit):
    """正文为空的行不进模型（否则白烧一次调用），并如实 WARN 条数。"""
    table, engine = landing_table
    src = _mk_source(table)
    _write(engine, table, [
        {"ref": "crawl:http://example.com/a", "source_ref": "crawl:http://example.com/a",
         "content": "有正文", "task_id": "run_1"},
        {"ref": "crawl:http://example.com/b", "source_ref": "crawl:http://example.com/b",
         "content": "   ", "task_id": "run_1"},
    ])
    logs: list[tuple[str, str]] = []
    items = asyncio.run(_read_landing(_landing_source(src["id"]), lambda lv, m: logs.append((lv, m)), TENANT))

    assert [i["ref"] for i in items] == ["crawl:http://example.com/a"]
    assert any(lv == "WARN" and "跳过 1 行" in m for lv, m in logs)


def test_read_landing_rejects_non_db_output(emit):
    """输出到文件/不落库的源 ⇒ 明确拒绝（⛔ 不能静默回落到"整表是空的"）。"""
    src = _mk_source(f"lt_{uuid.uuid4().hex[:8]}", output_over={"mode": "none"})
    with pytest.raises(ValueError) as ei:
        asyncio.run(_read_landing(_landing_source(src["id"]), emit, TENANT))
    assert "未落业务库" in str(ei.value)


def test_read_landing_requires_content_column(landing_table, emit):
    """落地表没有正文列 ⇒ 报清楚原因（该源输出没抓正文）。"""
    table, engine = landing_table
    src = _mk_source(table)
    # 直接建一张**没有 content** 的表，模拟"输出未包含正文"
    sa.Table(table, sa.MetaData(),
             sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("source_ref", sa.Text)).create(engine)
    with pytest.raises(ValueError) as ei:
        asyncio.run(_read_landing(_landing_source(src["id"]), emit, TENANT))
    assert "content" in str(ei.value)


def test_read_landing_missing_table_message(landing_table, emit):
    """还没落过库 ⇒ 说"还没有成功落库的数据"，而不是抛底层 no such table。"""
    table, _engine = landing_table
    src = _mk_source(table)
    with pytest.raises(ValueError) as ei:
        asyncio.run(_read_landing(_landing_source(src["id"]), emit, TENANT))
    assert "还没有成功落库的数据" in str(ei.value)


def test_read_landing_requires_run_id_with_snapshot(landing_table, emit):
    table, _engine = landing_table
    src = _mk_source(table)
    with pytest.raises(ValueError) as ei:
        asyncio.run(_read_landing(_landing_source(src["id"], snapshot_id="v_1"), emit, TENANT))
    assert "run_id" in str(ei.value)


# ═══════════════ 分派：landing 不走重新抓取 ═══════════════

def test_read_source_landing_does_not_recrawl(landing_table, emit, monkeypatch):
    """🔴 头条判据：`consume_mode=landing` 时 **`_read_crawl` 一次都不能被调用**。"""
    table, engine = landing_table
    src = _mk_source(table)
    _write(engine, table, [
        {"ref": "crawl:http://example.com/a", "source_ref": "crawl:http://example.com/a",
         "content": "正文", "task_id": "run_1"},
    ])

    def _boom(*a, **kw):
        raise AssertionError("landing 模式不应发起抓取")

    monkeypatch.setattr("octoever.extraction.engine_sources._read_crawl", _boom)
    items = asyncio.run(_read_source(_landing_source(src["id"]), None, None, emit, TENANT))
    assert [i["ref"] for i in items] == ["crawl:http://example.com/a"]


# ═══════════════ 预估条数 ═══════════════

def test_count_landing_counts_real_rows(landing_table, emit):
    table, engine = landing_table
    src = _mk_source(table)
    _write(engine, table, [
        {"ref": f"crawl:http://example.com/{i}", "source_ref": f"crawl:http://example.com/{i}",
         "content": f"正文{i}", "task_id": "run_1"}
        for i in range(3)
    ])
    assert _count_landing(_landing_source(src["id"]), [src["id"]], TENANT, emit) == 3
    assert _count_landing(_landing_source(src["id"], run_id="run_2"), [src["id"]], TENANT, emit) == 0


# ═══════════════ 创建校验（前端锁只是提示） ═══════════════

def _validate(source: dict, exec_settings: dict):
    from octoever.api import routes_extraction_task as r
    from octoever.extraction.store import ExtractionTask

    req = types.SimpleNamespace(scope={"tenant_id": TENANT})
    task = ExtractionTask(name="t", config_id="c", model_id="m",
                          source=source, exec_settings=exec_settings)
    # `get_tenant` 会启动租户后台任务，校验用例里只需要租户名
    orig = r.get_tenant
    r.get_tenant = lambda _req: TENANT
    try:
        r._validate_landing_source(req, task)
    finally:
        r.get_tenant = orig


def test_validate_rejects_landing_on_non_crawl_source():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        _validate({"type": "db_field", "consume_mode": "landing", "table_name": "t"}, {})
    assert ei.value.status_code == 400


def test_validate_rejects_landing_with_cron(landing_table):
    table, _engine = landing_table
    src = _mk_source(table)
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        _validate(_landing_source(src["id"]), {"schedule_type": "cron", "schedule_cron": "0 * * * *"})
    assert ei.value.status_code == 400
    assert "定时调度" in ei.value.detail


def test_validate_rejects_landing_on_non_db_output():
    src = _mk_source(f"lt_{uuid.uuid4().hex[:8]}", output_over={"mode": "file"})
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as ei:
        _validate(_landing_source(src["id"]), {})
    assert ei.value.status_code == 400


def test_validate_accepts_recrawl_and_valid_landing(landing_table):
    table, _engine = landing_table
    src = _mk_source(table)
    _validate({"type": "crawl", "crawl_source_id": src["id"]}, {})       # 缺键 = recrawl
    _validate(_landing_source(src["id"]), {"schedule_type": "once"})     # landing + once
