"""occurrences 分页下推（`list_occurrences`）—— 与旧「全量 .all() + Python 排序切片」逐行等价。

回归背景（2026-09-10）：`view=runs` 是前端 2s 轮询面（采集源卡片火花线 / 任务历史热力图），
旧实现每次把全租户历史（`crawl_runs` 非 continuous 行 ∪ `crawl_run_rounds` 全表）拉回来、
在 Python 里排序再切片 —— 开销随历史总量增长，与页大小无关。改为两表各按
`(started_at DESC, id DESC)` 取 top-N（N = 页尾下标）后内存合并切页，`total` 改两侧 COUNT 相加。

本文件是**对拍测试**：`_reference` 直接复刻旧全量口径（`.all()` + 同 key 稳定排序 + 切片），
逐页逐行比对，保证语义零漂移；另有「水合计数」断言证明下推真的发生（不再加载全表）。
"""

from datetime import datetime, timedelta

import pytest

from octoever.crawl import runs_store
from octoever.crawl.runs_store import _round_to_dict, _row_to_dict, list_occurrences
from octoever.models.base import get_meta_session
from octoever.models.core import Tenant
from octoever.models.crawl import CrawlRound, CrawlRun

T = "default"

# 造数与断言的时间基准：1h/24h/7d 时间过滤在实现里用 datetime.now()，故整链路冻结到 NOW，
# 否则参考实现（NOW 相对）与实现（真实 now 相对）会因真实时钟偏移在同一批数据上选出不同行。
NOW = datetime(2026, 9, 10, 12, 0, 0)


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    session = get_meta_session()
    session.add(Tenant(tenant_id=T, name=T, database_url=""))
    session.commit()
    session.close()


@pytest.fixture(autouse=True)
def _freeze_clock(monkeypatch):
    monkeypatch.setattr(runs_store, "datetime", _FrozenDatetime)


# ───────────────────────────── 造数 ─────────────────────────────

def _run(row_id=None, source_id="cs_a", status="success", started_at=None, continuous=0):
    return CrawlRun(id=row_id, tenant_id=T, source_id=source_id, source_name=source_id,
                    status=status, trigger="manual", started_at=started_at,
                    fetched=1, produced=1, continuous=continuous)


def _round(row_id=None, source_id="cs_a", status="success", started_at=None, run_id=1):
    return CrawlRound(id=row_id, tenant_id=T, run_id=run_id, source_id=source_id,
                      source_name=source_id, round_no=1, trigger="schedule",
                      status=status, started_at=started_at, fetched=1, produced=1)


def _seed(rows):
    session = get_meta_session()
    try:
        session.add_all(rows)
        session.commit()
    finally:
        session.close()


def _mixed_dataset():
    """31 非持续 run 行（含 1 条 started_at=NULL）+ 26 账本轮（含 1 条 NULL）
    + 1 条持续父行（continuous=1，非 occurrence）→ occurrences 共 57 条。"""
    rows = []
    # run 行：跨度覆盖 1h/24h/7d/更早；源交替 A/B；状态交替
    for i in range(30):
        rows.append(_run(
            source_id="cs_a" if i % 2 == 0 else "cs_b",
            status="success" if i % 3 else "error",
            started_at=NOW - timedelta(minutes=7 * i),
        ))
    # 账本轮：时间轴故意与 run 行交错（含与 run 完全同刻的，考合并顺序）
    for i in range(25):
        rows.append(_round(
            source_id="cs_a" if i % 3 else "cs_c",
            status="error" if i % 4 == 0 else "success",
            started_at=NOW - timedelta(minutes=11 * i),
            run_id=777,
        ))
    # 持续父行：continuous=1 ≠ occurrence，任何页都不得出现
    rows.append(_run(row_id=777, source_id="cs_a", status="success",
                     started_at=NOW, continuous=1))
    # started_at 可空：SQL 的 DESC 把 NULL 排最后，_row_to_dict 落 ""（也最小）→ 口径一致
    rows.append(_run(source_id="cs_a", status="success", started_at=None))
    rows.append(_round(source_id="cs_b", status="success", started_at=None, run_id=777))
    return rows


# ───────────────────────── 参考实现（旧口径） ─────────────────────────

def _reference(source_id=None, status="", time_range=""):
    """逐行复刻改造前的实现，用作对拍基准。"""
    from sqlalchemy import or_

    def _decorate(q, model):
        if source_id:
            q = q.filter(model.source_id == source_id)
        if status:
            q = q.filter(model.status == status)
        if time_range:
            hours = {"1h": 1, "24h": 24, "7d": 7 * 24}.get(time_range)
            if hours:
                q = q.filter(model.started_at >= NOW - timedelta(hours=hours))
            elif len(time_range) == 10 and time_range[4:5] == "-" and time_range[7:8] == "-":
                try:
                    day = datetime.strptime(time_range, "%Y-%m-%d")
                except ValueError:
                    day = None
                if day:
                    q = q.filter(model.started_at >= day,
                                 model.started_at < day + timedelta(days=1))
        return q

    session = get_meta_session()
    try:
        items: list[dict] = []
        q = session.query(CrawlRun).filter(
            CrawlRun.tenant_id == T,
            or_(CrawlRun.continuous.is_(None), CrawlRun.continuous != 1))
        items += [_row_to_dict(r) for r in _decorate(q, CrawlRun).all()]
        q2 = session.query(CrawlRound).filter(CrawlRound.tenant_id == T)
        items += [_round_to_dict(r) for r in _decorate(q2, CrawlRound).all()]
        items.sort(key=lambda x: (x["started_at"], x["id"]), reverse=True)
        return items
    finally:
        session.close()


class TestOccurrencesPaginationEquivalence:
    """逐页对拍：分页下推后的每一页 == 旧全量排序后的对应切片。"""

    @pytest.mark.parametrize("page_size", [1, 7, 20, 500])
    def test_every_page_matches_bruteforce(self, page_size):
        _seed(_mixed_dataset())
        ref = _reference()
        assert len(ref) == 57, "31 非持续 run + 26 账本轮；持续父行不是 occurrence"

        total_pages = (len(ref) + page_size - 1) // page_size
        for page in range(1, total_pages + 1):
            got, total = list_occurrences(T, page=page, page_size=page_size)
            expect = ref[(page - 1) * page_size: page * page_size]
            assert total == len(ref), f"page={page} total 漂移"
            assert got == expect, f"page={page} size={page_size} 页内容漂移"

        # 越界页：空列表但 total 不变（与旧实现一致）
        beyond, total = list_occurrences(T, page=total_pages + 3, page_size=page_size)
        assert beyond == [] and total == len(ref)

    def test_filters_match_bruteforce(self):
        _seed(_mixed_dataset())
        cases = [
            {"source_id": "cs_a"},
            {"source_id": "cs_c"},
            {"source_id": "cs_none"},
            {"status": "error"},
            {"status": "success"},
            {"time_range": "1h"},
            {"time_range": "24h"},
            {"time_range": "7d"},
            {"time_range": "2026-09-10"},
            {"time_range": "2026-09-09"},
            {"time_range": "not-a-range"},
            {"source_id": "cs_a", "status": "error", "time_range": "24h"},
        ]
        for kw in cases:
            ref = _reference(**kw)
            for page in (1, 2, 3):
                got, total = list_occurrences(T, page=page, page_size=9, **kw)
                assert total == len(ref), f"{kw} total 漂移"
                assert got == ref[(page - 1) * 9: page * 9], f"{kw} page={page} 漂移"

    def test_same_key_across_tables_keeps_runs_first(self):
        """run 行与账本轮同 (started_at, id) 时：旧实现靠「runs 先拼接 + 稳定排序」定序，须保持一致。"""
        ts = NOW - timedelta(minutes=5)
        _seed([_run(row_id=900, started_at=ts), _round(row_id=900, started_at=ts, run_id=777),
               _run(row_id=901, started_at=ts - timedelta(minutes=1))])
        got, total = list_occurrences(T, page_size=10)
        assert total == 3
        assert [x["id"] for x in got] == [900, 900, 901]
        assert "round_of" not in got[0]        # 同刻同 id：run 行在先
        assert got[1]["round_of"] == 777       # 账本轮次之
        assert got == _reference(), "同刻并列时也必须与旧口径逐行一致"

    def test_null_started_at_ranks_last(self):
        _seed([_run(row_id=1, started_at=NOW), _round(row_id=2, started_at=None, run_id=777),
               _run(row_id=3, started_at=NOW - timedelta(hours=1))])
        got, total = list_occurrences(T, page_size=10)
        assert total == 3
        assert [x["started_at"] for x in got][-1] == "", "NULL started_at 落在末位（与 SQL DESC 一致）"
        assert got == _reference()

    def test_empty_tenant(self):
        got, total = list_occurrences(T)
        assert got == [] and total == 0


class TestOccurrencesPaginationPushdown:
    """证明下推真的发生：水合行数被页尾下标封顶，不再随历史总量增长。"""

    def test_hydration_bounded_by_page_window(self, monkeypatch):
        _seed(_mixed_dataset())          # 全量 55 条
        calls = {"n": 0}
        real_run, real_round = runs_store._row_to_dict, runs_store._round_to_dict
        monkeypatch.setattr(runs_store, "_row_to_dict",
                            lambda r: (calls.__setitem__("n", calls["n"] + 1), real_run(r))[1])
        monkeypatch.setattr(runs_store, "_round_to_dict",
                            lambda r: (calls.__setitem__("n", calls["n"] + 1), real_round(r))[1])
        items, total = list_occurrences(T, page=2, page_size=10)   # 页尾下标 = 20

        assert total == 57, "total 走 COUNT，不受水合上限影响"
        assert len(items) == 10
        assert calls["n"] <= 2 * 20, f"每侧最多取 need=20 条，实际水合 {calls['n']} 条"
        assert calls["n"] < 57, "不得再全量水合"

    def test_hydration_bounded_on_shallow_page(self, monkeypatch):
        _seed(_mixed_dataset())
        calls = {"n": 0}
        real_run, real_round = runs_store._row_to_dict, runs_store._round_to_dict
        monkeypatch.setattr(runs_store, "_row_to_dict",
                            lambda r: (calls.__setitem__("n", calls["n"] + 1), real_run(r))[1])
        monkeypatch.setattr(runs_store, "_round_to_dict",
                            lambda r: (calls.__setitem__("n", calls["n"] + 1), real_round(r))[1])
        list_occurrences(T, page=1, page_size=12)                  # 页尾下标 = 12
        assert calls["n"] <= 2 * 12

    def test_page_size_clamped_to_500(self):
        _seed(_mixed_dataset())
        items, total = list_occurrences(T, page=1, page_size=99999)
        assert total == 57 and len(items) == 57, "超过 500 仍钳到 500（此处总量不足）"

    def test_page_below_one_clamped(self):
        _seed(_mixed_dataset())
        items, total = list_occurrences(T, page=0, page_size=5)
        assert total == 57 and len(items) == 5
        assert items == _reference()[:5]
