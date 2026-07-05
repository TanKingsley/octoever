"""
监控与报表统计服务 —— 聚合查询历史 + 缓存 + 标注数据生成报表。
"""

from .aggregator import StatsAggregator

__all__ = ["StatsAggregator"]
