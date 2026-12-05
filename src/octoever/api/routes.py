"""
FastAPI 路由聚合入口 —— 各域路由已拆分到 routes_*.py。
"""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1", tags=["octoever"])

# 导入各域子路由
from .routes_auth import router as auth_router
from .routes_query import router as query_router
from .routes_metrics import router as metrics_router
from .routes_semantic import router as semantic_router
from .routes_skill_packs import router as skill_packs_router
from .routes_crud import router as crud_router
from .routes_annotations import router as annotations_router
from .routes_masking import router as masking_router
from .routes_rls import router as rls_router
from .routes_column_acl import router as column_acl_router
from .routes_approval import router as approval_router
from .routes_docs import router as docs_router
from .routes_kb import router as kb_router
from .routes_extraction import router as extraction_router
from ..crawl.routes import router as crawl_router
from ..crawl.data_source_routes import router as crawl_data_source_router
from .routes_chains import router as chain_router
from .routes_alerts import router as alerts_router
# 站内通知中心 —— 平台面（与 alerts 同层：一个管发出去了、一个管收到了什么）
from .routes_notifications import router as notifications_router
from .routes_cost import router as cost_router
from .routes_review import router as review_router
from .routes_schedule import router as schedule_router
from .routes_agent import router as agent_router
from .routes_entity_graph import router as entity_graph_router
from .routes_investigation import router as investigation_router
from .routes_personnel import router as personnel_router
from .routes_control import router as control_router
# 报告定义（B1d）：模板 / 运行记录 / 即时生成 / 定期计划。
# 🔴 独立前缀 `/api/v1/reports` 但挂在 **agent** 模块闸门下 —— 报告的家是智能调度，
#    端点面之所以不复用 `/agent/*`：门户 B1e 的结果卡也要打同一套接口。
from .routes_reports import router as reports_router
# 离线地图包（图表 `type:"map"` 的边界数据）。**只读**，随 agent 模块关。
from .routes_maps import router as maps_router
# 平台级语音输入（2026-10-25）：门户数据问答 / RAG 的麦克风。
# ⚠️ 与 `/api/v1/agent/asr` 是**两条**路径、同一份实现（`api/asr_proxy.py`）——
# 那条随「智能调度」模块开关，这条不随任何模块。见 `routes_asr` 抬头。
from .routes_asr import router as asr_router
# 资源目录对外读面（批 1-4 v1.2）：`/api/v1/assets/*`，**只对 API Key 开放**。
# ⚠️ 与 `/api/v1/admin/catalog/*` 共用 `admin/asset_catalog.py` + `admin/lineage.py`，
# 差别只在门（那条走管理员角色门）。见 `routes_assets` 抬头。
from .routes_assets import router as assets_router

router.include_router(auth_router)
router.include_router(alerts_router)
router.include_router(notifications_router)
router.include_router(cost_router)
router.include_router(review_router)
router.include_router(schedule_router)
router.include_router(chain_router)
router.include_router(query_router)
# 指标服务（平台能力批 1-4）—— 独立前缀，便于 API Key 按作用域收窄
router.include_router(metrics_router)
router.include_router(semantic_router)
router.include_router(skill_packs_router)
router.include_router(crud_router)
router.include_router(masking_router)
router.include_router(annotations_router)
router.include_router(rls_router)
router.include_router(column_acl_router)
router.include_router(approval_router)
router.include_router(docs_router)
router.include_router(kb_router)
router.include_router(extraction_router)
router.include_router(crawl_router)
router.include_router(crawl_data_source_router)
# 智能调度（第 4 个模块）—— 自己的 /api/v1/agent 前缀，闸门才挂得上
router.include_router(agent_router)
router.include_router(entity_graph_router)
router.include_router(investigation_router)
router.include_router(personnel_router)
router.include_router(control_router)
router.include_router(reports_router)
router.include_router(maps_router)
router.include_router(asr_router)
router.include_router(assets_router)

# 保留 shutdown_resources 导出
from .deps import shutdown_resources
