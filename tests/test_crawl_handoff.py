"""爬虫 → 提取联动事件（`crawl_handoffs`）—— 投递条件 / 幂等 / 与落库的先后关系。

头条判据是**触发条件只认真·新增**：`saved` 把 UPDATE 也算进去，拿它判会让
**overwrite 的高频全量源每趟都触发提取**（模型成本随抓取频率线性上涨）。
本文件用「第二趟 overwrite：saved > 0 但事件数不变」把这条钉死。

⚠️ 本文件不测消费侧（认领/合批/回写）—— 那是 D2-b 的活。
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
import sqlalchemy as sa

from octoever.crawl.handoff import (
    cleanup_expired_handoffs,
    crawl_candidate_tasks,
    enqueue_handoffs,
    landing_consumers,
)
from octoever.crawl.persist import persist_crawl_results
from octoever.db.tenant_connector import get_connector
from octoever.extraction.store import ExtractionTask, get_extraction_store
from octoever.models.base import Base, get_meta_session
from octoever.models.crawl import CrawlHandoff

TENANT = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        if not session.query(Tenant).filter(Tenant.tenant_id == TENANT).first():
            session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
            session.commit()
    finally:
        session.close()


@pytest.fixture
def landing_table():
    name = f"ho_{uuid.uuid4().hex[:10]}"
    engine = get_connector(TENANT).engine
    yield name, engine
    try:
        sa.Table(name, sa.MetaData(), autoload_with=engine).drop(engine, checkfirst=True)
    except Exception:
        pass


def _source(table: str, *, strategy: str = "skip") -> dict:
    return {
        "id": f"cs_{uuid.uuid4().hex[:8]}",
        "name": "联动测试源",
        "type": "list_page",
        "output": {"mode": "db", "target_table": table, "conflict_strategy": strategy},
    }


def _items(n: int = 2) -> list[dict]:
    return [
        {"ref": f"crawl:https://example.com/{i}", "content": f"正文{i}",
         "_url": f"https://example.com/{i}", "_title": f"标{i}",
         "_crawled_at": "2026-10-22 10:00:00"}
        for i in range(n)
    ]


def _task(sid: str, *, mode: str = "landing", name: str | None = None,
          exec_settings: dict | None = None) -> dict:
    src = {"type": "crawl", "crawl_source_ids": [sid], "consume_mode": mode}
    t = ExtractionTask(name=name or f"联动任务 {uuid.uuid4().hex[:6]}",
                       config_id="cfg1", model_id="mdl1", source=src,
                       exec_settings={"save_to_db": True, **(exec_settings or {})},
                       created_by="tester")
    return get_extraction_store(TENANT).create_task(t)


def _handoffs(tenant: str = TENANT) -> list[CrawlHandoff]:
    session = get_meta_session()
    try:
        return session.query(CrawlHandoff).filter(
            CrawlHandoff.tenant_id == tenant).order_by(CrawlHandoff.id).all()
    finally:
        session.close()


# ═══════════════ 结构护栏 ═══════════════

def test_table_registered_in_metadata():
    """🔴 必须注册进 `Base.metadata`：create_all 模式（用户服务器）靠它建表，
    漏了就是"联动静默不工作"，且**报错一个字都不会提到缺表**。"""
    assert "crawl_handoffs" in Base.metadata.tables


# ═══════════════ 消费方筛选 ═══════════════

def test_landing_consumers_filters_by_mode_and_source(landing_table):
    table, _engine = landing_table
    src = _source(table)
    other = _source(table)
    hit = _task(src["id"])
    _task(src["id"], mode="recrawl")      # 默认消费方式 ⇒ 不是消费方
    _task(other["id"])                    # 绑的是别的源

    ids = [c["id"] for c in landing_consumers(TENANT, src["id"])]
    assert ids == [hit.id]


def test_batch_child_is_not_a_consumer(landing_table):
    """🔴 批次子任务**继承模板的源列表、也是 landing**，但它是消费的**结果**。

    把它算成消费方 ⇒ 下一趟采集给它再投一条回执 ⇒ 它又被当模板克隆子任务
    ⇒ 子任务数按趟翻倍（1 → 2 → 4 …），每趟成倍烧模型。
    """
    table, _engine = landing_table
    src = _source(table)
    tpl = _task(src["id"])
    child = _task(src["id"], name=f"{tpl.name} (联动 1 条)",
                  exec_settings={"handoff_template_id": tpl.id})

    assert [c["id"] for c in landing_consumers(TENANT, src["id"])] == [tpl.id]

    cand = {c["id"]: c for c in crawl_candidate_tasks(TENANT, src["id"])}
    assert cand[tpl.id]["bound"] is True
    assert child.id not in cand


# ═══════════════ 投递条件 ═══════════════

def test_no_event_when_no_consumers(landing_table):
    table, _engine = landing_table
    src = _source(table)
    res = asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="1"))
    assert res["write_stats"]["inserted"] == 2
    assert _handoffs() == []


def test_batch_child_does_not_multiply_handoffs(landing_table):
    """模板 + 它的历史子任务都挂在同一个源上 ⇒ 一趟采集只投**一条**回执（给模板）。"""
    table, _engine = landing_table
    src = _source(table)
    tpl = _task(src["id"])
    _task(src["id"], exec_settings={"handoff_template_id": tpl.id})

    asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="1"))
    rows = [h for h in _handoffs() if h.source_id == src["id"]]
    assert [h.extraction_task_id for h in rows] == [tpl.id]


def test_event_written_after_persist_with_snapshot_pointer(landing_table):
    """顺序不变式：事件里的 snapshot_id 必须指向**已经存在**的快照（数据先可读）。"""
    table, _engine = landing_table
    src = _source(table)
    _task(src["id"])
    res = asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="42"))

    rows = _handoffs()
    assert len(rows) == 1
    h = rows[0]
    assert h.status == "pending" and h.run_id == "42"
    assert h.rows_new == 2 and h.target_table == table
    assert h.snapshot_id == res["snapshot_id"] and h.snapshot_id
    from octoever.models.crawl import CrawlVersion
    session = get_meta_session()
    try:
        assert session.query(CrawlVersion).filter(CrawlVersion.id == h.snapshot_id).first() is not None
    finally:
        session.close()


def test_skip_strategy_second_run_does_not_trigger(landing_table):
    """`skip`：第二趟一行没写 ⇒ 不投递（空增量不留噪声）。"""
    table, _engine = landing_table
    src = _source(table, strategy="skip")
    _task(src["id"])
    asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="1"))
    res2 = asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="2"))
    assert res2["write_stats"] == {"inserted": 0, "updated": 0, "skipped": 2}
    assert len(_handoffs()) == 1


def test_overwrite_strategy_second_run_does_not_trigger(landing_table):
    """🔴 头条判据：overwrite 第二趟 `saved == 2` 但 `inserted == 0` ⇒ **事件数不变**。

    拿 `saved` 判触发时，这条会红 —— 那正是"高频全量源每趟都烧一次提取"的来源。
    """
    table, _engine = landing_table
    src = _source(table, strategy="overwrite")
    _task(src["id"])
    asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="1"))
    res2 = asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="2"))
    assert res2["saved"] == 2                       # 返回值说"写了 2 行"
    assert res2["write_stats"]["inserted"] == 0     # 实际没有新数据
    assert len(_handoffs()) == 1                    # 也就没有第二个事件


def test_one_event_per_consumer(landing_table):
    table, _engine = landing_table
    src = _source(table)
    a, b = _task(src["id"]), _task(src["id"])
    asyncio.run(persist_crawl_results(TENANT, src, _items(), task_id="7"))
    rows = _handoffs()
    assert sorted(r.extraction_task_id for r in rows) == sorted([a.id, b.id])


def test_enqueue_is_idempotent_on_same_unit(landing_table):
    """同一 (run, snapshot, 提取任务) 重复投递 ⇒ 不新增（唯一键 + 先查后插双保险）。"""
    table, _engine = landing_table
    src = _source(table)
    _task(src["id"])
    kwargs = dict(tenant_id=TENANT, source=src, run_id="9", snapshot_id=123,
                  target_table=table, datasource_id="",
                  write_stats={"inserted": 3, "updated": 0, "skipped": 0})
    assert enqueue_handoffs(**kwargs) == 1
    assert enqueue_handoffs(**kwargs) == 0
    assert len(_handoffs()) == 1


def test_no_event_without_snapshot(landing_table):
    """没有快照 = 没有"这一趟"的精确指针（连续任务靠它分轮）⇒ 宁可不投递。"""
    table, _engine = landing_table
    src = _source(table)
    _task(src["id"])
    n = enqueue_handoffs(tenant_id=TENANT, source=src, run_id="1", snapshot_id=None,
                         target_table=table, datasource_id="",
                         write_stats={"inserted": 5, "updated": 0, "skipped": 0})
    assert n == 0 and _handoffs() == []


# ═══════════════ 事件 TTL 清理 ═══════════════

def _add_handoff(*, status: str, days_ago: float, tenant: str = TENANT) -> int:
    from datetime import datetime, timedelta
    ts = datetime.now() - timedelta(days=days_ago)
    uniq = uuid.uuid4().hex[:8]   # 唯一键覆盖 (源, run, 快照, 提取任务) ⇒ 每行都得不同
    session = get_meta_session()
    try:
        h = CrawlHandoff(tenant_id=tenant, source_id="cs_x", source_name="x", run_id=uniq,
                         snapshot_id=1, target_table="t", datasource_id="",
                         rows_new=1, rows_updated=0, rows_skipped=0, status=status,
                         extraction_task_id=f"et_{uniq}", created_at=ts, updated_at=ts)
        session.add(h)
        session.commit()
        return h.id
    finally:
        session.close()


def test_cleanup_deletes_terminal_but_keeps_recent_pending():
    """🔴 挂起行不按 `days` 删：消费侧还没上线期间，事件必须留着可见（否则"有回执没人认领"看不见）。"""
    old_done = _add_handoff(status="done", days_ago=5)
    old_pending = _add_handoff(status="pending", days_ago=5)   # > TTL 但 < 2×TTL
    new_done = _add_handoff(status="done", days_ago=0.1)

    assert cleanup_expired_handoffs(TENANT, 3) == (1, 0)
    alive = {h.id for h in _handoffs()}
    assert alive == {old_pending, new_done}
    assert old_done not in alive


def test_cleanup_reaps_orphan_pending_after_double_ttl():
    """消费方被删/长期不跑 ⇒ 挂起行按 2×TTL 当孤儿收走（否则永久堆积）。"""
    orphan = _add_handoff(status="claimed", days_ago=7)
    _add_handoff(status="pending", days_ago=1)
    assert cleanup_expired_handoffs(TENANT, 3) == (0, 1)
    assert orphan not in {h.id for h in _handoffs()}


def test_cleanup_disabled_when_zero():
    _add_handoff(status="done", days_ago=99)
    assert cleanup_expired_handoffs(TENANT, 0) == (0, 0)
    assert len(_handoffs()) == 1


def test_cleanup_scoped_to_tenant():
    """跨租户不误删（调度器按租户每日跑）。"""
    other = _add_handoff(status="done", days_ago=99, tenant="other")
    assert cleanup_expired_handoffs(TENANT, 3) == (0, 0)
    assert other in {h.id for h in _handoffs("other")}


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────

MUTATIONS = [
    # 触发闸门改成 `< 0` ⇒ 0 新增也投递：skip/overwrite 的第二趟会多出事件（成本陷阱）。
    ("H1 新增数闸门放行 0 行", "src/octoever/crawl/handoff.py",
     "    if rows_new <= 0:", "    if rows_new < 0:",
     ("tests/test_crawl_handoff.py::test_skip_strategy_second_run_does_not_trigger",
      "tests/test_crawl_handoff.py::test_overwrite_strategy_second_run_does_not_trigger")),
    # 孤儿窗口缩成 1×TTL ⇒ 挂起行按 TTL 就被删（"有回执没人认领"看不见了）。
    ("H2 孤儿窗口按 1×TTL 收", "src/octoever/crawl/handoff.py",
     "    orphan_before = now - timedelta(days=int(days) * 2)",
     "    orphan_before = now - timedelta(days=int(days))",
     "tests/test_crawl_handoff.py::test_cleanup_deletes_terminal_but_keeps_recent_pending"),
    # 消费方判据反过来 ⇒ 默认 recrawl 的任务被当消费方、landing 的反而不是。
    ("H3 消费方式判据写反", "src/octoever/crawl/handoff.py",
     '        if str(src.get("consume_mode") or "").strip().lower() != "landing":',
     '        if str(src.get("consume_mode") or "").strip().lower() != "recrawl":',
     "tests/test_crawl_handoff.py::test_landing_consumers_filters_by_mode_and_source"),
]
