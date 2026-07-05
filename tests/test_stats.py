"""
StatsAggregator 测试。
"""

import tempfile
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
