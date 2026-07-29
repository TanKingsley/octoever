"""
结果解读与推荐追问 —— 将 SQL 执行结果转化为业务洞察。
"""

from __future__ import annotations

from .insight_analyzer import InsightAnalyzer, InsightResult
from .followup_generator import FollowupGenerator, FollowupResult

__all__ = ["InsightAnalyzer", "InsightResult", "FollowupGenerator", "FollowupResult"]

# 共享轻量 LLM 实例，按 role 分实例，避免每次查询重复创建
_light_llms: dict[str, any] = {}


def _get_light_llm(role: str = "insight"):
    """按 role 区分的懒加载 + 单例 LLM。

    role: insight | timeresolve | semcheck | followup | emptydiag | scorer
    """
    if role not in _light_llms:
        from ..config import settings
        from ..llm.langchain_agent import _build_llm
        temp = 0.5 if role == "followup" else 0.3
        _light_llms[role] = _build_llm(model=settings.light_model, temperature=temp, cost_label=role)
    return _light_llms[role]


def _get_light_llm_creative():
    """高温度版本，用于追问生成（兼容旧调用方）。"""
    return _get_light_llm("followup")


def reset_light_llm():
    """重置所有缓存的轻量 LLM 实例（配置热更新后调用）。"""
    global _light_llms
    _light_llms.clear()
