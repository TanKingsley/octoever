"""智能提取 API 聚合入口 —— 合并 Config / Model / Task / Result / DAG 子路由。

所有端点继承 prefix="/extraction"，由主路由 api/routes.py include_router。
"""

from __future__ import annotations

from fastapi import APIRouter

from .routes_extraction_config import router as config_router
from .routes_extraction_model import router as model_router
from .routes_extraction_task import router as task_router
from .routes_extraction_result import router as result_router
from .routes_extraction_dag import router as dag_router

router = APIRouter(prefix="/extraction", tags=["extraction"])

router.include_router(config_router)
router.include_router(model_router)
router.include_router(task_router)
router.include_router(result_router)
router.include_router(dag_router)
