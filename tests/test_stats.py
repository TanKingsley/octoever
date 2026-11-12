"""
StatsAggregator 测试。
"""

import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from octoever.stats.aggregator import StatsAggregator
from octoever.history.store import QueryHistoryStore


class TestStatsAggregator:
    """测试统计聚合器。"""

    @pytest.fixture
    def aggregator(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = QueryHistoryStore(file_path=str(Path(tmp) / "test_hist.json"))
            agg = StatsAggregator(history_store=hist)
            yield agg

    def test_overview_empty(self, aggregator):
        ov = aggregator.overview()
        assert ov["total_queries"] == 0
        assert ov["cache_hit_rate"] == 0
        assert ov["error_rate"] == 0

    def test_overview_with_data(self, aggregator):
        aggregator._history.add("q1", "SELECT 1", from_cache=True, row_count=10)
        aggregator._history.add("q2", "SELECT 2", from_cache=False, row_count=5)
        aggregator._history.add("q3", "", from_cache=False, row_count=0)  # error

        ov = aggregator.overview()
        assert ov["total_queries"] == 3
        assert ov["cache_hit_rate"] == round(1/3*100, 1)
        assert ov["total_rows_returned"] == 15

    def test_daily_trend(self, aggregator):
        aggregator._history.add("q1", "SELECT 1", from_cache=True)
        aggregator._history.add("q2", "SELECT 2", from_cache=False)

        trend = aggregator.daily_trend(days=7)
        assert len(trend) == 7
        # Today's entry should have the counts
        today_entry = trend[-1]
        assert today_entry["total"] >= 1  # at least one of the entries maps to today

    def test_top_tables(self, aggregator):
        aggregator._history.add("q1", "SELECT * FROM users WHERE id=1")
        aggregator._history.add("q2", "SELECT * FROM users JOIN orders ON users.id=orders.user_id")
        aggregator._history.add("q3", "SELECT * FROM orders")

        tables = aggregator.top_tables(limit=5)
        table_names = [t["table"] for t in tables]
        assert "users" in table_names
        assert "orders" in table_names

    def test_dialect_distribution(self, aggregator):
        aggregator._history.add("q1", "SELECT 1", dialect="MySQL")
        aggregator._history.add("q2", "SELECT 2", dialect="PostgreSQL")
        aggregator._history.add("q3", "SELECT 3", dialect="MySQL")

        dist = aggregator.dialect_distribution()
        dialects = {d["dialect"]: d["count"] for d in dist}
        assert dialects.get("MySQL") == 2
        assert dialects.get("PostgreSQL") == 1

    def test_dashboard(self, aggregator):
        aggregator._history.add("q1", "SELECT * FROM users", from_cache=True, dialect="SQLite", row_count=3)

        d = aggregator.dashboard()
        assert "overview" in d
        assert "daily_trend" in d
        assert "top_tables" in d
        assert "dialect_distribution" in d
        assert "cache" in d
        assert "annotations" in d
        assert d["overview"]["total_queries"] == 1

    # ---- 全量口径（⛔ 不是采样） ----

    def test_overview_分母是全表_不是最近1000条(self, aggregator):
        """🔴 命中率的分母必须是**全表**，而 `total_queries` 一直是全表 COUNT。

        造 1200 条：命中全在最老的 300 条（会被 `limit=1000` 采样挤出窗口）。
        采样口径下命中率会变成 0%~10%，与 25% 都不同 ⇒ 本用例把「两个分母对不上」钉死。

        变异：`overview` 改回 `list_all(limit=1000)` 采样（M27）⇒ 红。
        """
        _seed("default", [(10, True, "SELECT 1")] * 300 + [(0, False, "SELECT 2")] * 900)
        assert aggregator._history.count() == 1200, "前置条件：本用例要造出超过 1000 条的历史"

        ov = aggregator.overview()
        assert ov["total_queries"] == 1200
        assert ov["cache_hit_rate"] == 25.0, f"命中率按采样算了：{ov['cache_hit_rate']}"
        assert ov["error_rate"] == 0.0
        assert ov["executed_queries"] == 1200
        assert ov["total_rows_returned"] == 1200

    def test_日趋势是全量_记录多的那天不会被挤出窗口(self, aggregator):
        """🔴 日趋势按**全量** GROUP BY；采样会让记录多的那天消失、被补成 0。

        造 2500 条跨 7 天：6 天前 500 条，中间 5 天各 400 条，今天 0 条。
        `limit=2000` 采样时最新 2000 条正好不含 6 天前那 500 条 ⇒ 那天变成 0
        —— 大屏上就是「那天没人用」的假 0。今天 0 条是真 0，两者必须分得开。

        变异：`daily_trend` 改回按 `list_all(limit=2000)` 聚合（M28）⇒ 红。
        """
        specs = [(6, False, "SELECT 1")] * 500
        for d in (5, 4, 3, 2, 1):
            specs += [(d, False, "SELECT 1")] * 400
        _seed("default", specs)
        assert aggregator._history.count() == 2500, "前置条件：本用例要造出超过 2000 条的历史"

        trend = aggregator.daily_trend(days=7)
        by_date = {r["date"]: r["total"] for r in trend}
        today = datetime.now().date()
        assert by_date[(today - timedelta(days=6)).strftime("%Y-%m-%d")] == 500, \
            "6 天前那 500 条被采样挤出了窗口（假 0）"
        for d in (5, 4, 3, 2, 1):
            assert by_date[(today - timedelta(days=d)).strftime("%Y-%m-%d")] == 400
        assert by_date[today.strftime("%Y-%m-%d")] == 0, "今天确实没有记录 ⇒ 真 0"


def _seed(tenant_id: str, specs: list[tuple[int, bool, str]]) -> None:
    """直接批量写 `query_history`。

    ⚠️ 绕开 `QueryHistoryStore.add()` 的 `history_max_entries`（默认 500）上限：
    本组用例正是要造出「超过采样窗口」的历史，走 add() 会被当场裁掉。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.nl2sql import HistoryEntry as HistoryModel

    base = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    session = get_meta_session()
    try:
        for i, (days_ago, from_cache, sql) in enumerate(specs):
            session.add(HistoryModel(
                id=f"h{i:06d}", tenant_id=tenant_id, question=f"q{i}", sql=sql,
                created_at=base - timedelta(days=days_ago),
                from_cache=from_cache, row_count=1, dialect="SQL",
            ))
        session.commit()
    finally:
        session.close()


MUTATIONS = [
    ("M27 概览改回最近 1000 条采样（命中率的分母与总问答数对不上）",
     "src/octoever/stats/aggregator.py",
     "        c = self._history.aggregate_overview()",
     '        _e = self._history.list_all(limit=1000); _t = datetime.now().strftime("%Y-%m-%d"); '
     'c = {"total": len(_e), "today": sum(1 for x in _e if x.created_at.startswith(_t)), '
     '"cache_hits": sum(1 for x in _e if x.from_cache), '
     '"errors": sum(1 for x in _e if not x.sql), '
     '"executed": sum(1 for x in _e if x.row_count > 0 or x.sql), '
     '"total_rows": sum(x.row_count for x in _e)}',
     "tests/test_stats.py::TestStatsAggregator::test_overview_分母是全表_不是最近1000条"),

    ("M28 日趋势改回最近 2000 条采样（记录多的那天被挤出窗口 ⇒ 假 0）",
     "src/octoever/stats/aggregator.py",
     "        for row in self._history.aggregate_daily(days):",
     '        for row in [{"date": e.created_at[:10], "total": 1, '
     '"cache_hits": int(e.from_cache), "errors": int(not e.sql)} '
     "for e in self._history.list_all(limit=2000)]:",
     "tests/test_stats.py::TestStatsAggregator::test_日趋势是全量_记录多的那天不会被挤出窗口"),
]
