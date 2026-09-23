"""智能调度的**平台级只读统计** —— 仅 `super_admin`。

设计见 `docs/agent-cockpit-plan.md`（阶段 1 §1.3）。用途只有一个：**给"要不要做
task 地基"这件事提供数字**，而不是让架构讨论来回答。

| 端点 | 用途 |
|---|---|
| `GET /api/v1/admin/agent/stats` | 窗口内的执行统计：做不完的比例、分桶原因、工具失败率、失败后是否换招 |

## 🔴 三条本文件必须守住的线

1. **只读，零副作用。** 这是"看别人业务数据"的面，任何写操作都会让审计边界变模糊。
   （本批**不提供**"看别人的会话内容"的端点 —— 那需要独立权限 + 新的作用域读路径，
   见计划 §1.0④ 与阶段 2 评审项 6。）
2. **超管判定复用 `routes._require_super_admin`**（照 `datasource_routes.py` 的做法）。
   ⚠️ 本仓那份判定有**两份副本**（`routes.py` / `tenant_routes.py`），
   **不重构共享依赖** —— 那动的是全仓管理面，得单独拍板。
3. **不在本端点算工具集大小** —— 它是装配期属性（唯一真值是 `GET /api/v1/agent/tools`，
   且要连第三方做发现）。理由写在 `agent/stats.py` 的模块抬头。

⚠️ **本路由是同步 `def`，不是 `async def`，这是有意的**：`overview()` 要扫窗口内的
轮次并在 Python 侧聚合 `trace` JSON（跨库都没法在 SQL 里聚合），数据一多就是几百毫秒到
数秒的**阻塞**工作。写成 `async def` 会把整个事件循环卡住（连健康检查都停）；
写成 `def` 则 FastAPI 自动丢进线程池。**别为了跟隔壁文件"风格一致"改成 async。**
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request

from ..agent import stats

from .routes import _require_super_admin

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent", tags=["agent-admin"])


@router.get("/stats")
def agent_stats(request: Request,
                days: int = stats.DEFAULT_WINDOW_DAYS,
                tenant_id: str = ""):
    """窗口内的执行统计（**全平台**，或按 `tenant_id` 下钻）。

    - `days`：回看窗口，默认 30，会被 `agent/stats.py` 夹到 `[1, 365]`。
    - `tenant_id`：留空 = 全平台。⚠️ **不取调用者自己的租户** —— 超管看的是
      "全平台到底有多严重"，取自己的租户会让这个数字静默变成"我一个人的用量"。

    响应形状（要点见 `agent/stats.py::overview` 的返回）：`coverage` 里有
    `turns_with_iter` —— **跨轮/分组口径只覆盖这个数**（`iter` 是阶段 1 才加进
    `trace` 的），另有 `truncated` 表示采样被行数上限截断。
    """
    _require_super_admin(request)
    return stats.overview(tenant_id=tenant_id or None, days=days)
