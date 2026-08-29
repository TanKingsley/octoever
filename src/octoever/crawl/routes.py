"""爬虫采集源 API —— 采集源 CRUD + 两级审批（自动合规检查 + 超管人工批准）。

权限：
- 查看 / 创建 / 编辑 / 删除 / 提交：空间内 editor 及以上（viewer 可看）
- 审批队列 / 批准 / 拒绝：super_admin 专属（设计拍板：超管人工审核）
- approved 采集源再编辑 / 删除 / 启用：需 super_admin（防绕过审批）

流程：POST /submit → 状态 draft/rejected → auto_check →（同步跑 run_auto_check）→
pending_approval（通过）或 rejected（未通过，带原因 + last_check 明细）→ 超管 approve/reject。
"""

from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, HTTPException, Request

from ..api.deps import get_tenant
from ..api.routes_extraction_utils import _log, _require_role
from .compliance import run_auto_check
from .source_store import (
    SOURCE_TYPES,
    STATUS_APPROVED,
    STATUS_AUTO_CHECK,
    STATUS_DRAFT,
    STATUS_PENDING_APPROVAL,
    STATUS_REJECTED,
    get_crawl_source_store,
)
from .versioning import (
    delete_version as _delete_version,
    get_version as _get_version,
    list_versions as _list_versions,
    restore_version as _restore_version,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/crawl", tags=["crawl"])


def _store():
    return get_crawl_source_store()


# 「立即抓取」运行状态（进程内）：source_id -> {running, started_at, finished_at, fetched, produced, error}
_run_state: dict[str, dict] = {}
_run_state_lock = asyncio.Lock()


async def _run_source_now(source: dict, tenant_id: str, fetch_limit: int) -> None:
    """后台执行单源抓取 + 漂移评估，结果写回 _run_state（不阻塞请求）。"""
    from .engine import run_crawl
    from .drift import record_run

    sid = source["id"]
    emit = lambda level, msg: logger.info("[立即抓取][%s] %s: %s", sid, level, msg)
    try:
        stats: dict = {}
        items = await run_crawl(
            source,
            emit_log=emit,
            tenant_id=tenant_id,
            fetch_limit=fetch_limit,
            stats=stats,
        )
        try:
            await record_run(source, stats, emit_log=emit, tenant_id=tenant_id)
        except Exception as e:
            logger.warning("[立即抓取][%s] 漂移评估失败: %s", sid, type(e).__name__)
        _run_state[sid].update({
            "running": False,
            "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "fetched": int(stats.get("fetched") or 0),
            "produced": len(items),
            "error": "",
        })
        logger.info("[立即抓取][%s] 完成: 产出 %d 条", sid, len(items))
    except Exception as e:
        _run_state[sid].update({
            "running": False,
            "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "error": f"{type(e).__name__}: {e}",
        })
        logger.error("[立即抓取][%s] 失败: %s", sid, type(e).__name__)


def _is_super_admin(request: Request) -> bool:
    return request.scope.get("role", "") == "super_admin"


def _require_super_admin(request: Request) -> None:
    if not _is_super_admin(request):
        raise HTTPException(status_code=403, detail="仅超级管理员可执行此操作")


def _validate_source(item: dict) -> None:
    """采集源表单校验（创建/更新共用）。"""
    if not (item.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="采集源名称不能为空")
    src_type = (item.get("type") or "").strip().lower()
    if src_type not in SOURCE_TYPES:
        raise HTTPException(status_code=400,
                            detail=f"不支持的采集源类型: {src_type or '(空)'}（可选: {', '.join(SOURCE_TYPES)}）")
    seeds = [s for s in (item.get("seeds") or []) if isinstance(s, str) and s.strip()]
    if not seeds:
        raise HTTPException(status_code=400, detail="至少提供一个种子 URL（seeds）")
    for s in seeds:
        if not s.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail=f"种子 URL 必须为 http(s): {s}")
    allowed = [d for d in (item.get("allowed_domains") or []) if isinstance(d, str) and d.strip()]
    if not allowed:
        raise HTTPException(status_code=400, detail="至少填写一个授权域名（allowed_domains）")


# ── 采集源 CRUD（editor 及以上） ──

@router.get("/sources")
async def list_sources(request: Request):
    """列出当前空间的采集源（含状态，供审批/进度展示；附 run_state 运行状态）。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    items = _store().list(tenant)
    for it in items:
        it["run_state"] = _run_state.get(it["id"], {})
    return items


@router.get("/sources/pending")
async def list_pending(request: Request):
    """超管审批队列：pending_approval 的采集源（带自动检查明细供审阅）。"""
    _require_super_admin(request)
    tenant = get_tenant(request)
    return _store().list_pending(tenant)


@router.get("/sources/{source_id}")
async def get_source(source_id: str, request: Request):
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    source = _store().get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    source["run_state"] = _run_state.get(source_id, {})
    return source


@router.post("/sources")
async def create_source(req: dict, request: Request):
    """新建采集源（draft 状态，可编辑；提交后才进入审批）。"""
    _require_role(request, "editor")
    _validate_source(req)
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    source = _store().create(tenant, req, username)
    if source is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    _log(request, "采集源创建", f"name={source['name']} id={source['id']}")
    return source


@router.put("/sources/{source_id}")
async def update_source(source_id: str, req: dict, request: Request):
    """更新采集源。

    - draft / rejected / pending_approval：editor 可改；
    - approved：需 super_admin（防绕过审批）；auto_check 进行中不可改。
    - enabled=True 仅 super_admin 或已批准后允许（未批准不提前启用）。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    store = _store()
    source = store.get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    status = source.get("status")
    if status == STATUS_AUTO_CHECK:
        raise HTTPException(status_code=400, detail="自动合规检查进行中，请稍后再编辑")
    if status == STATUS_APPROVED and not _is_super_admin(request):
        raise HTTPException(status_code=403, detail="已批准采集源需超级管理员修改（修改后将需重新审批）")
    if bool(req.get("enabled")) and status != STATUS_APPROVED and not _is_super_admin(request):
        raise HTTPException(status_code=400, detail="采集源批准后方可启用")
    # 运行开关（启停）：仅翻转 enabled 的调用，跳过全量表单校验，并允许显式停用
    toggle_only = set(req.keys()) == {"enabled"}
    if not toggle_only:
        # 已批准被修改 → 自动回到 draft，需重新走审批（合规不可绕过）；开关类调用除外
        if status == STATUS_APPROVED and _is_super_admin(request):
            req["enabled"] = True
        _validate_source(req)
    updated = store.update(tenant, source_id, req)
    if updated is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    _log(request, "采集源更新", f"id={source_id} status={status}")
    return updated


@router.post("/sources/{source_id}/run")
async def run_source_now(source_id: str, request: Request, fetch_limit: int = 200):
    """立即抓取：已批准且启用的采集源后台跑一次 run_crawl + 漂移评估（不阻塞请求）。

    同源并发守卫（_run_state.running → 409）；结果通过 GET /sources 的 run_state 查看。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    store = _store()
    source = store.get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    if source.get("status") != STATUS_APPROVED or not source.get("enabled"):
        raise HTTPException(status_code=400, detail="仅已批准且启用的采集源可立即抓取")
    async with _run_state_lock:
        cur = _run_state.get(source_id)
        if cur and cur.get("running"):
            raise HTTPException(status_code=409, detail="该采集源正在抓取中，请稍候")
        _run_state[source_id] = {
            "running": True,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": "",
            "fetched": 0,
            "produced": 0,
            "error": "",
        }
    limit = max(1, min(1000, int(fetch_limit or 200)))
    asyncio.create_task(_run_source_now(source, tenant, limit))
    _log(request, "采集源立即抓取", f"id={source_id} fetch_limit={limit}")
    return {"status": "started", "id": source_id, "fetch_limit": limit}


@router.delete("/sources/{source_id}")
async def delete_source(source_id: str, request: Request):
    """删除采集源。approved 需 super_admin；其余 editor 可删。"""
    _require_role(request, "editor")
    tenant = get_tenant(request)
    store = _store()
    source = store.get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    if source.get("status") == STATUS_APPROVED and not _is_super_admin(request):
        raise HTTPException(status_code=403, detail="已批准采集源需超级管理员删除")
    ok = store.delete(tenant, source_id)
    if not ok:
        raise HTTPException(status_code=404, detail="采集源不存在")
    _log(request, "采集源删除", f"id={source_id}")
    return {"status": "deleted", "id": source_id}


# ── 两级审批 ──

@router.post("/sources/{source_id}/submit")
async def submit_source(source_id: str, request: Request):
    """提交审核：draft/rejected → auto_check →（同步合规检查）→ pending_approval / rejected。

    返回结果含 last_check 明细与 reject_reason（未通过时）。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    store = _store()
    source = store.get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    if source.get("status") not in (STATUS_DRAFT, STATUS_REJECTED):
        raise HTTPException(status_code=400, detail=f"当前状态 {source.get('status')} 不可提交审核")
    submitted = store.submit(tenant, source_id)
    if submitted is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    try:
        result = await run_auto_check(submitted)
    except Exception as e:  # 检查器自身异常 → 按未通过处理，不让请求悬挂
        logger.exception(f"采集源合规检查异常: id={source_id}")
        result = {"ok": False, "items": [{"name": "检查器异常", "ok": False, "detail": type(e).__name__}],
                  "reject_reason": f"自动检查异常: {type(e).__name__}"}
    finished = store.finish_check(tenant, source_id, result)
    _log(request, "采集源提交审核",
         f"id={source_id} → {finished['status']}（{'通过自动检查' if result['ok'] else '自动检查未通过'}）")
    return {
        "id": source_id,
        "status": finished["status"],
        "last_check": finished.get("last_check"),
        "reject_reason": finished.get("reject_reason", ""),
    }


@router.post("/sources/{source_id}/approve")
async def approve_source(source_id: str, request: Request):
    """超管批准采集源：pending_approval → approved。"""
    _require_super_admin(request)
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    source = _store().get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    if source.get("status") != STATUS_PENDING_APPROVAL:
        raise HTTPException(status_code=400, detail=f"当前状态 {source.get('status')} 不可批准")
    _store().approve(tenant, source_id, username)
    _log(request, "采集源审批通过", f"id={source_id} by={username}")
    return {"status": STATUS_APPROVED, "id": source_id, "approved_by": username}


@router.post("/sources/{source_id}/reject")
async def reject_source(source_id: str, req: dict, request: Request):
    """超管拒绝采集源：pending_approval → rejected（带原因）。"""
    _require_super_admin(request)
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    source = _store().get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    if source.get("status") != STATUS_PENDING_APPROVAL:
        raise HTTPException(status_code=400, detail=f"当前状态 {source.get('status')} 不可拒绝")
    reason = (req or {}).get("reason") or ""
    rejected = _store().reject(tenant, source_id, username, reason)
    _log(request, "采集源审批拒绝", f"id={source_id} reason={reason[:60]}")
    return {"status": STATUS_REJECTED, "id": source_id, "reject_reason": rejected.get("reject_reason", "")}


# ── 版本快照（P2-①：历史回溯 + 超管恢复） ──

@router.get("/versions")
async def list_source_versions(request: Request, source_id: str = "", table: str = "", limit: int = 50):
    """版本列表（snapshot_at 倒序，不含 data）。按 source_id / target_table 过滤（空 = 全部）。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return _list_versions(tenant, source_id.strip() or None,
                          target_table=table.strip() or None, limit=limit)


@router.get("/versions/{version_id}")
async def get_source_version(version_id: int, request: Request):
    """版本详情（含 data 快照行，供查看「某时刻数据」）。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    ver = _get_version(tenant, version_id)
    if ver is None:
        raise HTTPException(status_code=404, detail="版本不存在")
    return ver


@router.post("/versions/{version_id}/restore")
async def restore_source_version(version_id: int, request: Request):
    """超管恢复：把历史快照 upsert 回落库表，之后问答即可针对「该时刻数据」提问。"""
    _require_super_admin(request)
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    try:
        result = _restore_version(tenant, version_id)
    except ValueError as e:
        if "不存在" in str(e):
            raise HTTPException(status_code=404, detail="版本不存在")
        raise HTTPException(status_code=400, detail=str(e))
    _log(request, "采集版本恢复", f"ver_id={version_id} table={result['target_table']} rows={result['rows']} by={username}")
    return result


@router.delete("/versions/{version_id}")
async def delete_source_version(version_id: int, request: Request):
    """超管删除版本记录（清理历史快照）。"""
    _require_super_admin(request)
    tenant = get_tenant(request)
    if not _delete_version(tenant, version_id):
        raise HTTPException(status_code=404, detail="版本不存在")
    _log(request, "采集版本删除", f"ver_id={version_id}")
    return {"status": "deleted", "version_id": version_id}
