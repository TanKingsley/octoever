"""联动消费侧（D2-b）：合批窗口 / CAS 认领 / 上游终局闸门 / 收尾。

头条判据：**run 还在跑时不能认领，也不能撤回**。`persist_crawl_results` 早于
`finish_run`，投递那一刻 run 往往是 `running`；把"还没定终局"当失败撤回，
会让每一趟正常采集的回执都被自己撤掉（链路永远空转）。

⚠️ 本文件不真调模型：`get_extraction_engine` 被换成假引擎，只负责把子任务标成终态。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest

from octoever.crawl.handoff import enqueue_handoffs
from octoever.crawl.runs_store import finish_run, start_run
from octoever.extraction.handoff_consumer import consume_due
from octoever.extraction.store import ExtractionTask, get_extraction_store
from octoever.models.base import get_meta_session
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


class _FakeEngine:
    """假引擎：把子任务标成终态，并按需写一条结果行。

    `pending_review` 必须**真写一条结果行** —— 收尾判据看的是结果状态，
    不是 `failed_count`（后者把待复核也算进去，正是重复建子任务的根因）。
    """

    def __init__(self, failed: int = 0, pending_review: int = 0):
        self.failed = failed
        self.pending_review = pending_review
        self.runs: list[str] = []

    async def run_task(self, task_id, on_event=None, *, origin="manual"):
        self.runs.append(task_id)
        store = get_extraction_store(TENANT)
        rows: list[dict] = []
        if self.failed:
            rows.append({"index": 0, "source_ref": "r-failed",
                         "status": "failed", "error": "模型失败"})
        if self.pending_review:
            rows.append({"index": len(rows), "source_ref": "r-review",
                         "status": "pending_review", "error": "枚举越界"})
        if rows:
            store.save_results(task_id=task_id, results=rows)
        bad = self.failed + self.pending_review
        store.update_task(task_id, {
            "status": "completed" if not bad else "partial",
            "failed_count": bad,
            "total_count": bad,
        })


def _patch_engine(monkeypatch, failed: int = 0,
                  pending_review: int = 0) -> _FakeEngine:
    fake = _FakeEngine(failed=failed, pending_review=pending_review)
    monkeypatch.setattr("octoever.extraction.engine.get_extraction_engine",
                        lambda tenant_id="default": fake)
    return fake


def _landing_task(*, name: str | None = None, **settings) -> ExtractionTask:
    src = {"type": "crawl", "crawl_source_ids": ["cs_x"], "consume_mode": "landing"}
    exec_s = {"save_to_db": True, **settings}
    return get_extraction_store(TENANT).create_task(ExtractionTask(
        name=name or f"联动消费 {uuid.uuid4().hex[:6]}",
        config_id="cfg1", model_id="mdl1", source=src,
        exec_settings=exec_s, created_by="tester"))


def _handoff(task_id: str, *, run_id: str, age_seconds: float = 0,
             status: str = "pending", attempts: int = 0,
             rows_new: int = 2) -> int:
    ts = datetime.now() - timedelta(seconds=age_seconds)
    session = get_meta_session()
    try:
        h = CrawlHandoff(
            tenant_id=TENANT, source_id="cs_x", source_name="x",
            run_id=run_id, snapshot_id=1, target_table="t", datasource_id="",
            rows_new=rows_new, rows_updated=0, rows_skipped=0, status=status,
            extraction_task_id=task_id, attempts=attempts,
            claimed_at=ts if status == "claimed" else None,
            created_at=ts, updated_at=ts)
        session.add(h)
        session.commit()
        return h.id
    finally:
        session.close()


def _get(hid: int) -> CrawlHandoff:
    session = get_meta_session()
    try:
        return session.query(CrawlHandoff).filter(CrawlHandoff.id == hid).first()
    finally:
        session.close()


def _ok_run(trigger: str = "schedule") -> str:
    """默认用定时触发：手动运行现在**不排队**，不能拿来测窗口。"""
    rid = start_run(TENANT, "cs_x", "源", trigger)
    finish_run(rid, status="success", fetched=1, produced=2)
    return str(rid)


async def _tick() -> int:
    n = await consume_due(TENANT)
    await asyncio.sleep(0.05)       # 让 `_run_and_settle` 的 create_task 收尾
    return n


# ═══════════════ 合批窗口 ═══════════════

def test_small_young_batch_waits(monkeypatch):
    """定时采集的小批量、且没等够时间 ⇒ 继续攒（窗口只约束定时/重试）。"""
    _patch_engine(monkeypatch)
    t = _landing_task()
    hid = _handoff(t.id, run_id=_ok_run(), rows_new=2)
    assert asyncio.run(_tick()) == 0
    assert _get(hid).status == "pending"


def test_small_old_batch_fires(monkeypatch):
    _patch_engine(monkeypatch)
    t = _landing_task()
    hid = _handoff(t.id, run_id=_ok_run(), age_seconds=600)   # > 默认 300s 窗口
    assert asyncio.run(_tick()) == 1
    assert _get(hid).status == "done"


def test_manual_run_fires_immediately(monkeypatch):
    """🔴 手动「立即运行」不看窗口：落库完成就触发，哪怕只新增 1 行。"""
    fake = _patch_engine(monkeypatch)
    t = _landing_task(handoff_min_batch=3)
    hid = _handoff(t.id, run_id=_ok_run("manual"), rows_new=1)
    assert asyncio.run(_tick()) == 1
    assert _get(hid).status == "done"
    assert len(fake.runs) == 1


def test_single_run_enough_rows_fires(monkeypatch):
    """🔴 窗口按**新增行数**累计：一趟采集新增 3 行就够 min_batch=3。

    回执条数永远是 1；按条数判会让单趟采集永远凑不够、只能干等满窗口。
    """
    fake = _patch_engine(monkeypatch)
    t = _landing_task(handoff_min_batch=3)
    hid = _handoff(t.id, run_id=_ok_run(), rows_new=3)
    assert asyncio.run(_tick()) == 1
    assert _get(hid).status == "done"
    assert len(fake.runs) == 1


def test_batch_rows_accumulate_across_runs(monkeypatch):
    """多趟定时采集：新增行数累加够 `min_batch` 就触发，不用等时间窗。"""
    fake = _patch_engine(monkeypatch)
    t = _landing_task(handoff_min_batch=3)
    ids = [_handoff(t.id, run_id=_ok_run(), rows_new=2) for _ in range(3)]
    assert asyncio.run(_tick()) == 1
    assert all(_get(i).status == "done" for i in ids)
    assert len(fake.runs) == 1


# ═══════════════ 上游终局闸门 ═══════════════

def test_run_still_running_waits(monkeypatch):
    """🔴 persist 早于 finish_run：此时撤回 = 每趟正常采集的回执都被自己撤掉。"""
    _patch_engine(monkeypatch)
    t = _landing_task()
    rid = str(start_run(TENANT, "cs_x", "源", "manual"))       # 不 finish ⇒ running
    hid = _handoff(t.id, run_id=rid, age_seconds=600)
    assert asyncio.run(_tick()) == 0
    assert _get(hid).status == "pending"


def test_failed_run_is_cancelled(monkeypatch):
    _patch_engine(monkeypatch)
    t = _landing_task()
    rid = start_run(TENANT, "cs_x", "源", "manual")
    finish_run(rid, status="error", fetched=0, produced=0, error="炸了")
    hid = _handoff(t.id, run_id=str(rid), age_seconds=600)
    assert asyncio.run(_tick()) == 0
    row = _get(hid)
    assert row.status == "cancelled" and "未成功" in row.reason


# ═══════════════ 认领与收尾 ═══════════════

def test_claim_lease_is_reclaimed(monkeypatch):
    """崩溃残留（claimed 且租约过期）⇒ 收回 pending，attempts 保留。"""
    _patch_engine(monkeypatch)
    t = _landing_task()
    hid = _handoff(t.id, run_id=_ok_run(), status="claimed", attempts=1,
                   age_seconds=60 * 120)                    # 2 小时前认领
    assert asyncio.run(_tick()) == 1
    row = _get(hid)
    assert row.status == "done" and row.attempts == 2


def test_partial_failure_goes_back_to_pending(monkeypatch):
    """有一行落库失败 ⇒ 整批不是 done（否则链路显示绿而数据缺行）。"""
    _patch_engine(monkeypatch, failed=1)
    t = _landing_task()
    hid = _handoff(t.id, run_id=_ok_run(), age_seconds=600)
    assert asyncio.run(_tick()) == 1
    row = _get(hid)
    assert row.status == "pending" and row.attempts == 1


def test_pending_review_settles_done(monkeypatch):
    """🔴 待人工复核不是运行失败：整批以 `partial` 收尾也应回执 done。

    否则 `failed_count > 0` ⇒ 回 pending ⇒ 每 tick 重跑同一批，
    枚举越界这类问题重跑解决不了，只是把模型成本乘上重试次数。
    """
    fake = _patch_engine(monkeypatch, pending_review=1)
    t = _landing_task()
    hid = _handoff(t.id, run_id=_ok_run(), age_seconds=600)
    assert asyncio.run(_tick()) == 1
    row = _get(hid)
    assert row.status == "done" and row.attempts == 1
    assert len(fake.runs) == 1


def test_attempts_exhausted_drops(monkeypatch):
    _patch_engine(monkeypatch, failed=1)
    t = _landing_task()
    hid = _handoff(t.id, run_id=_ok_run(), age_seconds=600, attempts=2)  # 认领后 = 3
    assert asyncio.run(_tick()) == 1
    row = _get(hid)
    assert row.status == "dropped" and row.attempts == 3


def test_busy_template_does_not_start_second_batch(monkeypatch):
    """同一模板上一批还在跑 ⇒ 不再攒批（两批同写一张结果表）。"""
    _patch_engine(monkeypatch)
    t = _landing_task()
    get_extraction_store(TENANT).create_task(ExtractionTask(
        name="上一批", config_id="cfg1", model_id="mdl1",
        source={"type": "crawl", "consume_mode": "landing"},
        exec_settings={"handoff_template_id": t.id}, status="running",
        created_by="tester"))
    hid = _handoff(t.id, run_id=_ok_run(), age_seconds=600)
    assert asyncio.run(_tick()) == 0
    assert _get(hid).status == "pending"


def test_batch_child_is_not_treated_as_template(monkeypatch):
    """🔴 批次子任务也是 landing（继承模板 source），但**只跑一次**。

    把它当模板 ⇒ 给它投的回执会再克隆一个子任务 ⇒ 子任务数按趟翻倍。
    """
    _patch_engine(monkeypatch)
    tpl = _landing_task()
    child = get_extraction_store(TENANT).create_task(ExtractionTask(
        name=f"{tpl.name} (联动 1 条)", config_id="cfg1", model_id="mdl1",
        source={"type": "crawl", "crawl_source_ids": ["cs_x"], "consume_mode": "landing"},
        exec_settings={"handoff_template_id": tpl.id, "handoff_ids": []},
        status="completed", created_by="tester"))
    hid = _handoff(child.id, run_id=_ok_run(), age_seconds=600)

    assert asyncio.run(_tick()) == 0
    assert _get(hid).status == "pending"          # 没人认领，也不会被谁克隆
    kids = [x for x in get_extraction_store(TENANT).list_tasks(limit=9999)
            if (x.exec_settings or {}).get("handoff_template_id") == child.id]
    assert kids == []


def test_cancelled_and_dropped_are_terminal():
    """终局集合包含 dropped —— TTL 清理与链路视图都按它判。"""
    from octoever.crawl.handoff import TERMINAL_STATUSES
    assert set(TERMINAL_STATUSES) == {"done", "failed", "dropped", "cancelled"}


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────

MUTATIONS = [
    # 撤掉"还没定终局"那一档 ⇒ running 的 run 被当失败撤回：每趟正常采集的回执都被自己撤掉。
    ("C1 未知终局当失败撤回", "src/octoever/extraction/handoff_consumer.py",
     "        elif st in _WAIT_RUN_STATUSES or not st:",
     "        elif False:",
     "tests/test_extraction_handoff_consumer.py::test_run_still_running_waits"),
    # 撤销手动运行豁免 ⇒ 用户点「立即运行」也要干等满窗口。
    ("C2 手动运行也排队等窗口", "src/octoever/extraction/handoff_consumer.py",
     "        if not manual_ids and new_rows < min_batch and waited < min_wait:",
     "        if new_rows < min_batch and waited < min_wait:",
     "tests/test_extraction_handoff_consumer.py::test_manual_run_fires_immediately"),
    # 收尾不查真实失败行 ⇒ 待复核被当失败重跑（重复建子任务、模型成本成倍）。
    ("C3 待复核也当失败重试", "src/octoever/extraction/handoff_consumer.py",
     '        ok = bool(task) and task.status in ("completed", "partial")',
     '        ok = bool(task) and task.status == "completed"',
     "tests/test_extraction_handoff_consumer.py::test_pending_review_settles_done"),
    # 有真 failed 也标 done ⇒ 链路显示绿而数据缺行。
    ("C5 部分失败也标 done", "src/octoever/extraction/handoff_consumer.py",
     '            ok = not store.get_results(task_id, status="failed", limit=1)',
     '            ok = True',
     "tests/test_extraction_handoff_consumer.py::test_partial_failure_goes_back_to_pending"),
    # 窗口回到按回执条数算 ⇒ 单趟采集永远凑不够批量、只能干等满时间窗。
    ("C6 窗口又按回执条数算", "src/octoever/extraction/handoff_consumer.py",
     "        new_rows = sum(int(r.rows_new or 0) for r in ready)",
     "        new_rows = len(ready)",
     "tests/test_extraction_handoff_consumer.py::test_single_run_enough_rows_fires"),
    # 租约比较反向 ⇒ 崩溃残留永远收不回来（claimed 永久占着）。
    ("C4 认领租约收不回来", "src/octoever/extraction/handoff_consumer.py",
     "                CrawlHandoff.claimed_at < before,",
     "                CrawlHandoff.claimed_at > before,",
     "tests/test_extraction_handoff_consumer.py::test_claim_lease_is_reclaimed"),
]
