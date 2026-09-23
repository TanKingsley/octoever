"""请求级「算谁的」上下文 —— 成本记账的归属来源。

**为什么需要它（v0.114）**：`CostTrackingLLM` 的归属原先只有构造函数一个来源
（`wrap_llm(..., username=..., tenant_id=...)`），而全仓只有 4 处调用点记得传
（`api/pipeline.py` 的主模型 + 两个轻量角色、`agent/loop.py`、`extraction/engine_extract.py`）。
其余 **13 个轻量角色**（`precheck` / `context` / `dbprofile` / `semantic` / `chat` /
`meta` / `explain` / `analyze` / `dag-summary` / `emptydiag` / `rag` / `scorer` /
`timeresolve`）经 `_get_light_llm(role)` 构造，`_tenant_id` 停在默认值 `"default"`、
`username` 停在 `""` ⇒ 账**落进 default 空间且无归属**，算不到任何租户/用户头上。

生产日志实证（`data/logs/`）：`[成本] dbprofile user= model=deepseek-v4-flash ... cost=0.005111 CNY`
—— 该行**只在写库成功后**才打印（`cost/store.py::_do_record`），所以它确实落库了，只是没有主人。

🔴 **为什么是 contextvar 而不是「把 13 个调用点挨个 `set_context`」**：理由与
`utils/audit_log.py::set_api_key_context` 逐字相同，那里已经论证过 —— 调用点几十处、
入口多条（HTTP / agent 工具 / 抽取调度 / 后台任务），**逐个改过去而漏改是静默的**
（少一列，不报错，聚合时才发现数字不对）。走 contextvar 则「能拿到 request 的那一处」
（`middleware/tenant.py`）写一次就全覆盖。

⚠️ **空间（tenant）不在这里**：它复用 `utils/audit_log.py::current_tenant()` ——
同一个概念只留一个真值，见该函数的 docstring。

⚠️ **中间件必须在 `finally` 里重置**：anyio 每请求一份上下文副本，跨请求不会串；
真实风险是**同任务派生的子任务**会继承这份上下文继续跑（`deliver_alert` 那种），
之后它记账就会记到与它无关的人头上。完整论证见 `audit_log.py`。
"""

from __future__ import annotations

import contextvars

# 当前请求的调用者用户名（由 TenantMiddleware 注入；后台任务为 None）
_current_cost_user: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "octoever_cost_user", default=None
)


def set_cost_user(username: str | None) -> None:
    """设置当前请求的调用者（请求处理完由中间件重置为 None）。"""
    _current_cost_user.set(username)


def current_cost_user() -> str:
    """当前请求的调用者用户名（无请求上下文时返回空串）。"""
    return _current_cost_user.get() or ""
