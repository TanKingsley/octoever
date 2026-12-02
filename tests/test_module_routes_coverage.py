"""端点归属覆盖率 —— 能力闸门（商业分层）真正的交付物。

没有这个测试，半年后有人加了新端点没人归类，就是一道**静默的漏门**；
有了它，漏门当场红。三条断言：

1. 每个 `/api/v1/*` 路径要么归某个模块、要么明确归平台层 —— 不允许「未知归属」；
2. 任意两个模块的路径集合**无交集**（`/api/v1/export` vs `/api/v1/export-report`
   那类撞车当场红 —— 这是唯一能自动发现「新增端点与既有模块前缀撞车」的机制）；
3. 声明与实际一致：`MODULE_ROUTES` 说该挂闸的端点，路由上**真的**挂了闸。
   🔴 只断言「归属表写得对」是不够的 —— 表里写了、装饰器上忘了加，一样是漏门。
   靠 `require_module` 在依赖函数上留的 `__module_gate__` 标记把两边对上。

⚠️ FastAPI ≥0.141 把 `include_router` 的结果包成 `_IncludedRouter`（惰性展开），
`app.routes` 里直接看不到 APIRoute —— 必须走 `effective_route_contexts()`。见 `_iter_ctx`。
"""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute

from octoever.cost.store import (
    GATE_EXEMPT_PATHS,
    MODULE_ROUTES,
    NON_MODULE_ROUTES,
    SHARED_MODULE_ROUTES,
    matches_module,
    modules_for,
)
from octoever.main import app

API_PREFIX = "/api/v1"


def _iter_ctx(routes):
    """把 app.routes 展平成可读 (path, methods, dependencies) 的路由上下文。

    三种形态都要处理：_IncludedRouter（惰性包裹）、APIRoute（顶层页面路由）、
    以及普通 APIRouter/Mount（`.routes` 递归）。
    """
    from fastapi.routing import _IncludedRouter

    for r in routes:
        if isinstance(r, _IncludedRouter):
            yield from r.effective_route_contexts()
        elif isinstance(r, APIRoute):
            yield r
        elif hasattr(r, "routes"):
            yield from _iter_ctx(r.routes)


def _api_ctxs() -> list:
    out = []
    for ctx in _iter_ctx(app.routes):
        path = getattr(ctx, "path", None)
        if not path or not path.startswith(API_PREFIX):
            continue
        out.append(ctx)
    return out


def _deps_of(ctx) -> list:
    deps = getattr(ctx, "dependencies", None)
    if deps is not None:
        return list(deps)
    orig = getattr(ctx, "original_route", None)
    return list(getattr(orig, "dependencies", []) or [])


def _gate_of(ctx) -> tuple[str, ...]:
    """这个端点上实际挂着的能力闸门（模块名元组）；没挂返回空元组。"""
    for d in _deps_of(ctx):
        mod = getattr(getattr(d, "dependency", None), "__module_gate__", None)
        if mod:
            return tuple(mod) if isinstance(mod, (tuple, list)) else (str(mod),)
    return ()


def _path_of(ctx) -> str:
    return getattr(ctx, "path", "") or getattr(getattr(ctx, "starlette_route", None), "path", "")


def _modules_of(path: str) -> set[str]:
    return modules_for(path)


ALL_CTXS = None  # 惰性：模块导入期就建 app 太早，首次用到再算


def _all():
    global ALL_CTXS
    if ALL_CTXS is None:
        ALL_CTXS = _api_ctxs()
    return ALL_CTXS


# ═══════════════════════════════════════════════════════════
# 1. 归属完备
# ═══════════════════════════════════════════════════════════

def test_every_api_route_is_classified():
    """每个 /api/v1 路径要么属于某模块，要么明确归平台层。"""
    unclassified = []
    for ctx in _all():
        path = _path_of(ctx)
        if _modules_of(path):
            continue
        if not matches_module(path, NON_MODULE_ROUTES):
            unclassified.append(path)
    assert not unclassified, (
        "以下端点既不属于任何模块、也没归入平台层 —— 新加端点请补 cost/store.py 的 "
        "MODULE_ROUTES 或 NON_MODULE_ROUTES：\n  " + "\n  ".join(sorted(set(unclassified)))
    )


def test_investigation_is_registered_as_module_and_record_type():
    """模块拆分必须同时进能力口径与计费口径；否则成本页看不到这张卡。"""
    from octoever.cost.store import (
        MODULE_TYPES, RECORD_TYPES, RECORD_TYPE_LABELS, RECORD_TYPE_INVESTIGATION,
    )

    assert RECORD_TYPE_INVESTIGATION == "investigation"
    assert RECORD_TYPE_INVESTIGATION in MODULE_TYPES
    assert RECORD_TYPE_INVESTIGATION in RECORD_TYPES
    assert RECORD_TYPE_LABELS[RECORD_TYPE_INVESTIGATION] == "智能研判"


def test_route_sample_is_non_empty():
    """防空转：枚举机制坏掉时（比如 FastAPI 换了包法）本文件其余断言会全部空过。"""
    paths = {_path_of(c) for c in _all()}
    assert len(paths) > 200, f"只枚举到 {len(paths)} 个 /api/v1 路径，枚举机制可能已失效"
    assert "/api/v1/health" in paths
    assert "/api/v1/query" in paths


# ═══════════════════════════════════════════════════════════
# 2. 两两无交集
# ═══════════════════════════════════════════════════════════

def test_exclusive_module_path_sets_are_pairwise_disjoint():
    """单模块前缀两两无交集；共享前缀单独在 SHARED_MODULE_ROUTES 里声明。"""
    shared_paths = {_path_of(c) for c in _all()
                    if len(_modules_of(_path_of(c))) > 1}
    by_module: dict[str, set[str]] = {}
    for ctx in _all():
        path = _path_of(ctx)
        mods = _modules_of(path)
        if len(mods) == 1 and path not in shared_paths:
            by_module.setdefault(next(iter(mods)), set()).add(path)

    names = sorted(by_module)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            overlap = by_module[a] & by_module[b]
            assert not overlap, (
                f"模块 {a} 与 {b} 的路径集合有交集：{sorted(overlap)}\n"
                "（多半是前缀匹配越界 —— 检查 cost/store.matches_module 的段边界语义）"
            )
    # 共享前缀必须真的出现在路由表里，否则“声明了但没端点”会静默空转。
    all_paths = {_path_of(c) for c in _all()}
    for prefix in SHARED_MODULE_ROUTES:
        assert any(matches_module(p, (prefix,)) for p in all_paths), (
            f"共享前缀 {prefix} 在路由表里一个端点都没有")


def test_export_family_does_not_collide():
    """🔴 已实测的撞车点：数据问答的 /api/v1/export ≠ 平台的 /api/v1/export-report。"""
    assert matches_module("/api/v1/export", MODULE_ROUTES["nl2sql"])
    assert not matches_module("/api/v1/export-report", MODULE_ROUTES["nl2sql"])
    # 若哪天有人把 nl2sql 的 "/api/v1/export" 改成裸 startswith，这条会红
    assert _modules_of("/api/v1/export-report") == set()


# ═══════════════════════════════════════════════════════════
# 3. 平台端点永不被模块命中
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("path", [
    "/api/v1/health",   # 🔴 挂了闸 ⇒ 403 ⇒ 容器被判 unhealthy ⇒ 反复重启 ⇒ 全站故障
    "/api/v1/system",   # 🔴 排障入口
    "/api/v1/admin/tenants",
    "/api/v1/auth/me",
    "/api/v1/cost/stats",
])
def test_platform_routes_never_matched_by_module(path):
    for name, prefixes in MODULE_ROUTES.items():
        assert not matches_module(path, prefixes), f"平台端点 {path} 被模块 {name} 命中"
    assert _modules_of(path) == set()


def test_platform_routes_never_gated():
    """上一条的**事实**版：这些端点上确实没挂任何模块闸门。"""
    seen = {_path_of(c): _gate_of(c) for c in _all()}
    for path in ("/api/v1/health", "/api/v1/system"):
        assert not seen.get(path), f"{path} 竟然挂了闸门 {seen.get(path)}"


# ═══════════════════════════════════════════════════════════
# 4. 声明 == 实际（本文件最要紧的一条）
# ═══════════════════════════════════════════════════════════

def test_declared_gates_match_applied_gates():
    """归属表说该挂闸的端点，路由上真的挂了；例外清单也真的被排除了。"""
    mismatched = []
    for ctx in _all():
        path = _path_of(ctx)
        applied = set(_gate_of(ctx))
        if path in GATE_EXEMPT_PATHS:
            want: set[str] = set()
        else:
            want = _modules_of(path)
        if applied != want:
            mismatched.append((path, sorted(getattr(ctx, "methods", None) or []),
                               sorted(want), sorted(applied)))
    assert not mismatched, (
        "「声明 vs 实际」不符（path, methods, 应有闸门, 实际闸门）：\n  "
        + "\n  ".join(map(str, mismatched))
    )


def test_shared_routes_use_any_module_gate():
    """共享前缀上的闸门必须同时接受 agent 与 investigation。"""
    for ctx in _all():
        path = _path_of(ctx)
        if not any(matches_module(path, (p,)) for p in SHARED_MODULE_ROUTES):
            continue
        assert set(_gate_of(ctx)) == {"agent", "investigation"}, (
            f"共享端点 {path} 的闸门是 {_gate_of(ctx)}，应同时接受 agent/investigation")


@pytest.mark.asyncio
async def test_require_any_module_accepts_either(monkeypatch):
    """共享端点的闸门：agent 或 investigation 任一开通即可；全关才 403。"""
    from fastapi import HTTPException

    from octoever.utils import module_gate as MG

    class _Req:
        scope = {"tenant_id": "t_any"}

    guard = MG.require_any_module("agent", "investigation")
    monkeypatch.setattr(MG, "is_enabled", lambda _t, m: m == "investigation")
    await guard(_Req())
    monkeypatch.setattr(MG, "is_enabled", lambda _t, m: m == "agent")
    await guard(_Req())
    monkeypatch.setattr(MG, "is_enabled", lambda _t, _m: False)
    with pytest.raises(HTTPException) as e:
        await guard(_Req())
    assert e.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled, investigation_ok, agent_ok, shared_ok", [
    ({"investigation"}, True, False, True),
    ({"agent"}, False, True, True),
    (set(), False, False, False),
    ({"agent", "investigation"}, True, True, True),
])
async def test_four_tenant_module_matrix(monkeypatch, enabled,
                                        investigation_ok, agent_ok, shared_ok):
    """investigation only / agent only / 全关 / 全开 四档闸门语义。

    🔴 只钉闸门矩阵，不代替 HTTP 端到端（端点内部还叠加 ACL/RLS/模块资源）。
    """
    from fastapi import HTTPException

    from octoever.utils import module_gate as MG

    class _Req:
        scope = {"tenant_id": "t_matrix"}

    monkeypatch.setattr(MG, "is_enabled", lambda _t, m: m in enabled)
    cases = [
        (MG.require_module("investigation"), investigation_ok),
        (MG.require_module("agent"), agent_ok),
        (MG.require_any_module("agent", "investigation"), shared_ok),
    ]
    for guard, ok in cases:
        if ok:
            await guard(_Req())
            continue
        with pytest.raises(HTTPException) as e:
            await guard(_Req())
        assert e.value.status_code == 403


def test_exempt_paths_all_exist():
    """例外清单里的路径必须真实存在 —— 写错一个字就等于「以为放行了，其实没这条」。"""
    paths = {_path_of(c) for c in _all()}
    for p in sorted(GATE_EXEMPT_PATHS):
        assert p in paths, f"GATE_EXEMPT_PATHS 里的 {p} 在路由表里不存在"


#: 每个模块**至少**该有的挂闸端点数。
#:
#: 🔴 这不是不变式，而是**按模块体量标定的「漏挂」哨兵**：数字对不上就停下来看一眼
#: （是漏挂了，还是这个模块的端点面真的变了）。
#: `agent` 的 11 是**按期体量**，不是凑的。逐个数得出（和阶段 1 一样，写在这里
#: 就是为了下一个人能一眼核）：`POST /run`、`GET /tools`，加上多轮上下文带来的
#: `GET /conversation`（刷新恢复）与 `POST /conversation`（新对话）= 4；
#: 🆕 阶段 2 的任务面 7 个 = `GET /tasks`、`GET /tasks/{id}`、
#: `POST /tasks/{id}/pause`、`/stop`、`/resume`、
#: `POST /tasks/{id}/decisions/{did}/approve`、`/reject`。
#: ⚠️ 阶段 2 的设计稿写的是「4 → 10」，**按实际数出来的是 11**（设计稿当时把
#: pause/stop 当成了一个端点）—— 数字以路由表为准，不是以稿子为准。
#: 原来这里写的是所有模块一律 `n >= 5` —— 那是前三个模块体量下的经验值，
#: 套到新模块上会变成「为了凑数加端点」，那是把测试当成目的。
#: 真正的不变式是下面那句「声明 == 实际」由
#: `test_declared_gates_match_applied_gates` 承担（每一个端点都必须与归属表一致）。
#: 🆕 工作台「提示词」分组再加三个（13 → 16）：`GET /prompt`（读当前 + 内置原文 +
#: 历史列表）、`PUT /prompt`（保存，先给旧值留档）、`POST /prompt/rollback`（回滚）。
#: ⚠️ 写面刻意**放在 `/agent` 而不是 `/admin`**（`docs/archive/agent-workbench-design.md` §8.4
#: 「别在两处各放一份写面」）⇒ 它们也算进本模块的端点面，别去 `MODULE_ROUTES` 里
#: 给 `admin` 记账。
#: 🆕 挂起唤醒批再加两个（16 → 18）：`POST /tasks/{id}/viewed`（在场心跳）、
#: `POST /tasks/{id}/skip-wait`（「跳过等待，继续」）。
#: ⚠️ 与 `pause`/`stop` 一样是**路径带 `{task_id}` 之外的子段**，不是新资源 ——
#: 但它们各自挂闸、各自出现在归属表里，所以照实记进端点面。
#: 🆕 会话附件那批再加四个（上传 / 列 / 下载 / 单删）⇒ **29**。
#: 🔴 **2026-10-06 核算**：这条链条此前只推到 18（下面那段注释写到 16，代码里是 19），
#: 而 `routes_agent.py` 里实际挂了闸的端点是 **29 个**（`dependencies=_GATE` 逐个数的）。
#: ⚠️ 这说明它作为**棘轮**此前是松的：19 比实际少 6 ⇒ 那 6 个端点**即使漏挂闸也不会
#: 让这条断言响**。⇒ 加端点时**两处都要动**（本表 + `routes_agent.py` 顶部那条链条）。
#: 🆕 报告定义（B1d）再加 **7** 个（29 → 36）：`GET /reports/templates`、
#: `GET /reports/runs`、`POST /reports/generate`、
#: `GET /reports/plans`、`POST /reports/plans`、
#: `PUT /reports/plans/{plan_id}`、`DELETE /reports/plans/{plan_id}`。
#: ⚠️ 它们挂在**独立前缀** `/api/v1/reports`（不数 `/agent` 前缀），而闸门仍是
#: `require_module("agent")` ⇒ 只数 `_gate_of()` 的计数会少 7 而不自知。
#: 🆕 报告批 2/3/4 之后**按实际重数**：`_gate_of()=='agent'` 共 **57** 个
#: （报告前缀下 19 个：templates / runs / runs/{id} / deliver / preview / generate /
#: mail-status / 计划四个 / 批 3 的文风提示词六个 / 批 4 的向导三个 / 批 5 的 confirm；
#: 🆕 研判图谱前缀 `/api/v1/entity-graph` 下 1 个）。
#: ⚠️ 这个数**只数挂了闸的端点**，加端点时照样要在 `routes_agent.py` 顶部那条链条里
#: 同时抬 —— 否则棘轮又松回去。
MODULE_GATE_FLOOR = {"nl2sql": 5, "extraction": 5, "crawl": 5, "agent": 57,
                     "investigation": 20}


def test_gate_covers_every_module_route():
    """每个模块真挂了闸（不是整张表空转），且端点面没有缩水。"""
    counts: dict[str, int] = {}
    for ctx in _all():
        for g in _gate_of(ctx):
            counts[g] = counts.get(g, 0) + 1
    assert set(counts) == set(MODULE_ROUTES), f"这些模块一个端点都没挂闸: {set(MODULE_ROUTES) - set(counts)}"
    # 新增模块必须在 MODULE_GATE_FLOOR 里显式登记下限（否则 KeyError = 逼你来登记）
    assert set(MODULE_GATE_FLOOR) == set(MODULE_ROUTES), (
        "MODULE_GATE_FLOOR 与 MODULE_ROUTES 不同步 —— 加模块时两处都要动"
    )
    for name, floor in MODULE_GATE_FLOOR.items():
        n = counts[name]
        assert n >= floor, f"模块 {name} 只挂了 {n} 个端点（下限 {floor}），疑似漏挂"
