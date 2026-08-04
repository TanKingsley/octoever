"""数据管理 API 聚合入口 —— 合并 Cache / History / Prompts / Insight / UserData / Conversations / Training / Stats 子路由。"""

from __future__ import annotations

from fastapi import APIRouter

from .routes_crud_cache import router as cache_router
from .routes_crud_prompts import router as prompts_router
from .routes_crud_insight import router as insight_router
from .routes_crud_userdata import router as userdata_router
from .routes_crud_conversations import router as conversations_router
from .routes_crud_training import router as training_router
from .routes_crud_stats import router as stats_router

router = APIRouter()

router.include_router(cache_router)
router.include_router(prompts_router)
router.include_router(insight_router)
router.include_router(userdata_router)
router.include_router(conversations_router)
router.include_router(training_router)
router.include_router(stats_router)
