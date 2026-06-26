"""
结果解读与推荐追问 —— 将 SQL 执行结果转化为业务洞察。
"""

from .insight_analyzer import InsightAnalyzer, InsightResult
from .followup_generator import FollowupGenerator, FollowupResult

__all__ = ["InsightAnalyzer", "InsightResult", "FollowupGenerator", "FollowupResult"]
