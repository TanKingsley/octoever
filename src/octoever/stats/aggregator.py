"""
统计聚合器 —— 从历史、缓存、标注等数据源汇总指标。
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)


class StatsAggregator:
    """无状态统计聚合器，接收各 store 引用进行实时计算。"""

    def __init__(self, history_store, cache=None, annotation_store=None, cache_factory=None):
        """`cache` = 现成的 SemanticCache（或 None）；`cache_factory` = 无参工厂。

        🔴 **为什么要有工厂**：唯一消费 `cache` 的是 `cache_stats()`（只有 `/stats/dashboard`
        会走到），而构造 `SemanticCache` 要 `get_cache()` → `get_schema_retriever()`
        → 开 chroma 集合，进程内**首次 ~600ms**。大屏 `/stats/bigscreen` 的 12 个块里
        `nl2sql` 块只调 `overview()` / `daily_trend()`，**一次都不碰缓存**，
        却要为它付这 600ms（且和另外 11 个块抢同一个线程池）。⇒ 装配时**不建**，
        真要看缓存统计时再建（见 `cache` 属性）。
        """
        self._history = history_store
        self._cache = cache
        self._cache_factory = cache_factory
        self._cache_resolved = cache is not None
        self._annotation = annotation_store

    @property
    def cache(self):
        """缓存实例；`cache_factory` 延迟到第一次真用到时才调用，且只调一次。"""
        if not self._cache_resolved:
            self._cache = self._cache_factory() if self._cache_factory is not None else None
            self._cache_resolved = True
        return self._cache

    # ---- Overview ----

    def overview(self) -> dict[str, Any]:
        """总览面板核心指标（采样最近 1000 条记录计算）。"""
        import time
        t0 = time.perf_counter()
        history = self._history
        total = history.count()
        entries = history.list_all(limit=1000)  # 采样而非全量加载

        today = datetime.now().strftime("%Y-%m-%d")
        today_count = sum(1 for e in entries if e.created_at.startswith(today))

        cache_hits = sum(1 for e in entries if e.from_cache)
        hit_rate = round(cache_hits / len(entries) * 100, 1) if entries else 0

        errors = sum(1 for e in entries if not e.sql)
        error_rate = round(errors / len(entries) * 100, 1) if entries else 0

        executed = sum(1 for e in entries if e.row_count > 0 or e.sql)
        total_rows = sum(e.row_count for e in entries)

        result = {
            "total_queries": total,
            "today_queries": today_count,
            "cache_hit_rate": hit_rate,
            "error_rate": error_rate,
            "executed_queries": executed,
            "total_rows_returned": total_rows,
        }
        logger.debug(f"📊 统计概览完成, 耗时 {time.perf_counter()-t0:.3f}s")
        return result

    # ---- Daily Trend ----

    def daily_trend(self, days: int = 30) -> list[dict[str, Any]]:
        """最近 N 天每日查询量趋势。"""
        entries = self._history.list_all(limit=2000)
        today = datetime.now().date()

        # 按日期聚合
        day_map: dict[str, dict] = {}
        for i in range(days):
            d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            day_map[d] = {"date": d, "total": 0, "cache_hits": 0, "errors": 0}

        for e in entries:
            day = e.created_at[:10]
            if day in day_map:
                day_map[day]["total"] += 1
                if e.from_cache:
                    day_map[day]["cache_hits"] += 1
                if not e.sql:
                    day_map[day]["errors"] += 1

        return sorted(day_map.values(), key=lambda x: x["date"])

    # ---- Top Tables ----

    def top_tables(self, limit: int = 10) -> list[dict[str, Any]]:
        """最常查询的表。"""
        entries = self._history.list_all(limit=1000)
        counter: Counter = Counter()

        for e in entries:
            if not e.sql:
                continue
            sql_upper = e.sql.upper()
            # 简单提取 FROM / JOIN 后的表名
            for keyword in ("FROM ", "JOIN "):
                idx = 0
                while True:
                    idx = sql_upper.find(keyword, idx)
                    if idx == -1:
                        break
                    idx += len(keyword)
                    # 跳过空格，提取表名
                    start = idx
                    while start < len(sql_upper) and sql_upper[start] == " ":
                        start += 1
                    end = start
                    while end < len(sql_upper) and (sql_upper[end].isalnum() or sql_upper[end] == "_"):
                        end += 1
                    table = sql_upper[start:end].lower().strip()
                    if table and table not in ("select", "where", "on", "as", "and", "or", "group", "order", "limit", "having"):
                        counter[table] += 1

        return [{"table": t, "count": c} for t, c in counter.most_common(limit)]

    # ---- Dialect Distribution ----

    def dialect_distribution(self) -> list[dict[str, Any]]:
        """SQL 方言使用分布。"""
        entries = self._history.list_all(limit=1000)
        counter: Counter = Counter()
        for e in entries:
            counter[e.dialect or "SQL"] += 1
        return [{"dialect": d, "count": c} for d, c in counter.most_common()]

    # ---- Cache Stats ----

    def cache_stats(self) -> dict[str, Any]:
        """缓存详细统计。**这里是 `cache_factory` 唯一的解析点。**"""
        cache = self.cache
        if cache is None:
            return {"enabled": False}
        base = cache.stats()
        return {"enabled": True, **base}

    # ---- Annotation Stats ----

    def annotation_stats(self) -> dict[str, Any]:
        """标注数据统计。"""
        if self._annotation is None:
            return {"total": 0}
        return self._annotation.stats()

    # ---- Full Dashboard ----

    def dashboard(self) -> dict[str, Any]:
        """完整仪表盘数据（一次调用返回所有指标）。"""
        import time
        t0 = time.perf_counter()
        result = {
            "overview": self.overview(),
            "daily_trend": self.daily_trend(days=30),
            "top_tables": self.top_tables(limit=10),
            "dialect_distribution": self.dialect_distribution(),
            "cache": self.cache_stats(),
            "annotations": self.annotation_stats(),
        }
        logger.debug(f"📊 仪表盘数据聚合完成, 耗时 {time.perf_counter()-t0:.3f}s")
        return result
