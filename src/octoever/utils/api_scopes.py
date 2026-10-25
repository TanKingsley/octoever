"""API Key 作用域（scopes）—— 平台能力批 1-4。

📐 设计稿：`docs/archive/platform-capability-batch1-design.md` §4.4。

**语义只有一条，其余都是它的推论**：

> 🔴 **空（`NULL` / `[]`）= 不限制，任何端点都能调；非空 = 只能调映射到的端点。**

方向这么定，是因为**历史 key 全是 NULL**：若把「空」读成「什么都不能调」，
升级那一刻所有既有集成都断。反过来「非空才收窄」是纯增量语义，不需要迁移。

两级用法：

1. `check_request_scope(request)` —— **中间件级**，在 API Key 鉴权里对每个请求判一次。
   ⛔ 未映射到任何 scope 的路径**一律拒**（fail-closed）：收窄过的 key 只能进
   「明确登记过的机器接口」，不能顺手把管理面也带走。
2. `require_api_scope(request, "...")` —— **端点级**，给「同一前缀下不同动作要不同
   scope」的情况兜底。JWT 调用方不受影响（`api_key_scopes` 不存在）。

⚠️ 别把这里做成权限系统：它**只收窄**，不放宽。角色/权限门（`require_permission`）
仍然先跑，scope 只是「这把机器凭据被授权做哪类事」。
"""

from __future__ import annotations

from fastapi import HTTPException, Request

#: 可签发的作用域。新增一条 = 同时补 `_PATH_RULES` 里的一行，否则签出来永远用不上。
ALLOWED_SCOPES = ("metrics:read", "assets:read", "query")

#: 路径前缀 → 所需 scope。**顺序敏感**：更具体的前缀放前面。
_PATH_RULES: tuple[tuple[str, str], ...] = (
    # ⚠️ 不带尾部斜杠：`startswith` 同时覆盖 `/api/v1/metrics`（列表）与
    # `/api/v1/metrics/query`。写成带斜杠会让**列表端点**对收窄过的 key 变成
    # 「未映射路径」⇒ 一把只授了 `metrics:read` 的 key 读不了自己有权读的清单。
    ("/api/v1/metrics", "metrics:read"),
    ("/api/v1/admin/catalog/", "assets:read"),
    # 🆕 资源目录对外读面（2026-10-25）：`/api/v1/assets/*` 是**给机器凭据**的那条
    # 读路径（管理端点走 `_require_admin`，服务账号拿不到）。同一条 scope 覆盖两处，
    # 是因为授权语义相同：「这把机器凭据被允许读本空间的资源目录」。
    ("/api/v1/assets", "assets:read"),
    ("/api/v1/query", "query"),
    ("/api/v1/execute", "query"),
    ("/api/v1/schema", "query"),
)

_SCOPE_HINTS = {
    "metrics:read": "按指标取数（/api/v1/metrics/*）",
    "assets:read": "读取数据资产目录（/api/v1/admin/catalog/*）",
    "query": "自然语言问数 / SQL 执行（/api/v1/query、/api/v1/execute、/api/v1/schema）",
}

#: 界面上显示的中文名。🔴 **只用于显示**：落库、审计、鉴权全部仍走 `id`。
#: 和 `_SCOPE_HINTS` 一样由服务端下发 —— 前端 ⛔ 别自己拼一份中文对照表。
_SCOPE_LABELS = {
    "metrics:read": "指标取数",
    "assets:read": "资产目录",
    "query": "问数执行",
}


def normalize_scopes(raw) -> list[str] | None:
    """校验并去重。`None` / 空 ⇒ `None`（= 不限制，落库为 NULL）。"""
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)):
        raise ValueError("scopes 必须是字符串数组")
    out: list[str] = []
    for s in raw:
        name = (s or "").strip() if isinstance(s, str) else ""
        if name not in ALLOWED_SCOPES:
            raise ValueError(
                f"未知作用域: {s!r}；可用: {', '.join(ALLOWED_SCOPES)}")
        if name not in out:
            out.append(name)
    return out or None


def scope_catalog() -> list[dict]:
    """给管理界面用的作用域清单。🔴 前端 ⛔ 别硬编码 —— 新增一条时只改这里。

    `id` 是对外契约（存库/鉴权/审计），`label` 只给界面显示。两者一起下发，
    是为了让界面能写中文而又不必自己维护一份对照表（那份表迟早漏一条）。
    """
    return [{"id": s, "label": _SCOPE_LABELS.get(s, s),
             "hint": _SCOPE_HINTS.get(s, "")} for s in ALLOWED_SCOPES]


def scope_for_path(path: str) -> str | None:
    for prefix, scope in _PATH_RULES:
        if path.startswith(prefix):
            return scope
    return None


def _key_scopes(request: Request) -> list[str] | None:
    """当前请求是不是「收窄过的 API Key」。JWT 请求 ⇒ `None`（不受限）。"""
    if request.scope.get("api_key_id") is None:
        return None
    return request.scope.get("api_key_scopes") or None


def check_request_scope(request: Request) -> str:
    """中间件级判定。返回空串 = 放行；否则是 403 的 detail。"""
    scopes = _key_scopes(request)
    if scopes is None:
        return ""
    need = scope_for_path(request.url.path)
    if need is None:
        return (f"这把 API Key 限定了作用域（{', '.join(scopes)}），"
                f"不能访问 {request.url.path}")
    if need not in scopes:
        return (f"这把 API Key 缺少作用域 {need}（{_SCOPE_HINTS.get(need, '')}）；"
                f"已授权: {', '.join(scopes)}")
    return ""


def require_api_scope(request: Request, scope: str) -> None:
    """端点级判定：收窄过的 key 必须显式包含该 scope。"""
    scopes = _key_scopes(request)
    if scopes is not None and scope not in scopes:
        raise HTTPException(
            status_code=403,
            detail=f"缺少作用域 {scope}（{_SCOPE_HINTS.get(scope, '')}）")
