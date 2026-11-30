"""按租户能力门控的 FastAPI 依赖 —— 商业分层的 HTTP 层。

🔴 **这一层只是「给人看的错误信息」，不是安全边界。** 真正的边界在执行层
（crawl/runner.launch_run、extraction/engine.run_task、api/pipeline.run_pipeline）——
定时任务根本不经过 HTTP（crawl/runner.py 里就是 `asyncio.create_task`），
只在 HTTP 层拦 = 「入口关了但夜里照样在跑」。

🔴 **逐端点挂，不要挂整片 router**（crawl 那两个 router 除外，它们条条属于爬虫）：
提取的 `/extraction/tasks/{id}/retry` 与 `/resume` 是 D2 的续跑入口，
整片挂闸会把它们一起 403 ⇒ 正面违反「已进入系统的工作要走完」。
归属表见 cost/store.py 的 MODULE_ROUTES / GATE_EXEMPT_PATHS。

用法：
    from fastapi import Depends
    from ..utils.module_gate import require_module

    @router.post("/query", dependencies=[Depends(require_module("nl2sql"))])
"""

from __future__ import annotations

from fastapi import HTTPException, Request

from .tenant_features import is_enabled

# 模块键 → 给人看的名字。
# ⚠️ 与 cost/store.RECORD_TYPE_LABELS 内容相近但**不要合并**：那份是「这笔花销算哪个模块」
# （含爬虫那种零 token 的占位），这份是「这个模块还没开通」的用户话术，绑一起迟早文案打架。
MODULE_LABELS: dict[str, str] = {
    "nl2sql": "数据问答",
    "extraction": "智能提取",
    "crawl": "爬虫采集",
    "agent": "智能调度",
    "investigation": "智能研判",
}


def require_any_module(*modules: str):
    """依赖工厂：这些模块**任一**开通即可；全关 ⇒ 403。

    🔴 用于智能调度与研判壳共享的端点（图谱/报告/地图）。
    """
    names = tuple(m for m in modules if m)
    if not names:
        raise ValueError("require_any_module 至少要一个模块")

    async def _guard(request: Request) -> None:
        tenant_id = request.scope.get("tenant_id", "default")
        if any(is_enabled(tenant_id, m) for m in names):
            return
        labels = " / ".join(MODULE_LABELS.get(m, m) for m in names)
        raise HTTPException(status_code=403, detail=f"模块未开通：{labels}")

    # 给覆盖测试留的标记：MODULE_ROUTES 是**声明**，路由上真挂没挂闸是**事实**，
    # tests/test_module_routes_coverage.py 靠这个属性把两者对上（见该文件顶部说明）。
    # 🔴 统一存 tuple：单模块也存 ("agent",)，共享就是 ("agent","investigation")。
    _guard.__module_gate__ = names  # type: ignore[attr-defined]
    return _guard


def require_module(module: str):
    """单模块依赖工厂（内部转给 `require_any_module`，标记保持 tuple）。"""
    return require_any_module(module)
