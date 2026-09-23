"""
结果解读与推荐追问 —— 将 SQL 执行结果转化为业务洞察。
"""

from __future__ import annotations

import logging

from .insight_analyzer import InsightAnalyzer, InsightResult
from .followup_generator import FollowupGenerator, FollowupResult

__all__ = ["InsightAnalyzer", "InsightResult", "FollowupGenerator", "FollowupResult"]

logger = logging.getLogger(__name__)

# 共享轻量 LLM 实例，按 role 分实例，避免每次查询重复创建
_light_llms: dict[str, any] = {}

# 轻量模型池：池内带 LIGHT_USE_TAG 的条目才服务轻量任务；按温度分池缓存
# （0.3 默认 / 0.5 创意场景 followup·semantic），快照 = settings.llm_models 值，变化自动重建。
LIGHT_USE_TAG = "light"
_light_pool_cache: dict[float, tuple[str, any]] = {}  # temp -> (llm_models 快照, ModelPool | None)


def _get_light_pool(temp: float = 0.3):
    """懒构建轻量模型池（按温度缓存），复用 _get_rag_pool 的缓存失效模式。

    仅选用带 ``tags=["light"]`` 的池条目；池空/未配置/无 light tag 条目 → None。
    """
    from ..config import settings
    from ..llm.model_pool import ModelPool

    src = settings.llm_models
    cached = _light_pool_cache.get(temp)
    if cached is not None and cached[0] == src:
        return cached[1]
    pool = None
    if (src or "").strip():
        try:
            pool = ModelPool(src, cost_label="light", temperature=temp,
                             required_tag=LIGHT_USE_TAG, stream_usage=True)
        except Exception as e:
            logger.warning(f"[model_pool] 轻量模型池初始化失败，回退单模型: {e}")
    _light_pool_cache[temp] = (src, pool)
    return pool


def _get_light_candidates(temp: float = 0.3) -> list:
    """返回 [(llm, 显示名, entry, pool)]：池内健康且带 light tag 的条目；池空 → []。"""
    pool = _get_light_pool(temp)
    if pool is None:
        return []
    return [(e.llm, e.name or e.model, e, pool) for e in pool.healthy_llms()]


def _light_pool_has_tagged(temp: float = 0.3) -> bool:
    """池内是否配置了 light tag 条目（决定 _get_light_llm 返回包装器还是单模型）。"""
    pool = _get_light_pool(temp)
    return pool is not None and pool.has_entries_with_tag(LIGHT_USE_TAG)


def _build_light_failover(role: str, temp: float):
    """构造 FailoverLLM：候选 = 轻量池健康条目，回退 = 角色专属单模型。"""
    from ..llm.model_pool import FailoverLLM
    from ..config import settings

    def _candidates():
        return _get_light_candidates(temp)

    def _fallback():
        from ..llm.langchain_agent import _build_llm
        # `stream_usage=True` 是必需的，别删：回退模型是经 `FailoverLLM.astream` 被调用的
        # ⇒ 走 `astream_completion._run_generic`，**拿不到硬编码的 stream_options**
        # （那条只在 `_run_openai` 里）。少了它，池全挂回退时这笔调用的账记不上。
        return _build_llm(model=settings.light_model, temperature=temp,
                          cost_label=role, stream_usage=True)

    return FailoverLLM(candidates_fn=_candidates, fallback_builder=_fallback,
                       temperature=temp, model_name=settings.light_model)


def _get_light_llm(role: str = "insight"):
    """按 role 区分的懒加载 + 单例 LLM。

    role: insight | timeresolve | semcheck | followup | emptydiag | scorer | rag | ...
    池内存在 light tag 条目时返回 FailoverLLM 包装（故障切换 + 池空回退单模型）；
    否则返回单模型 _build_llm（与改造前行为完全一致）。
    """
    if role not in _light_llms:
        from ..config import settings
        from ..llm.langchain_agent import _build_llm
        temp = 0.5 if role in ("followup", "semantic") else 0.3
        if _light_pool_has_tagged(temp):
            _light_llms[role] = _build_light_failover(role, temp)
        else:
            _light_llms[role] = _build_llm(model=settings.light_model, temperature=temp, cost_label=role)
    return _light_llms[role]


def _get_light_llm_creative():
    """高温度版本，用于追问生成（兼容旧调用方）。"""
    return _get_light_llm("followup")


def reset_light_llm():
    """重置所有缓存的轻量 LLM 实例 + 轻量池（配置热更新后调用）。"""
    global _light_llms, _light_pool_cache
    _light_llms.clear()
    for _snapshot, pool in _light_pool_cache.values():
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass
    _light_pool_cache.clear()
