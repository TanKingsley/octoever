"""
结果解读与推荐追问 —— 将 SQL 执行结果转化为业务洞察。
"""

from __future__ import annotations

from .insight_analyzer import InsightAnalyzer, InsightResult
from .followup_generator import FollowupGenerator, FollowupResult

__all__ = ["InsightAnalyzer", "InsightResult", "FollowupGenerator", "FollowupResult"]

# 共享轻量 LLM 实例，避免每次查询重复创建 httpx Client + ChatOpenAI
_light_llm = None


def _get_light_llm():
    """懒加载 + 单例：复用轻量 LLM 实例。"""
    global _light_llm
    if _light_llm is None:
        from ..config import settings
        from ..llm.langchain_agent import _build_llm
        _light_llm = _build_llm(model=settings.light_model, temperature=0.3, cost_label="insight")
    return _light_llm


def _get_light_llm_creative():
    """高温度版本，用于追问生成。"""
    from ..config import settings
    from ..llm.langchain_agent import _build_llm
    return _build_llm(model=settings.light_model, temperature=0.5, cost_label="followup")


def reset_light_llm():
    """重置缓存的轻量 LLM 实例（配置热更新后调用）。"""
    global _light_llm
    _light_llm = None
