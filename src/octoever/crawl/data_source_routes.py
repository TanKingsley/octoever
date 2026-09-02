"""数据源（站点资产台账）API —— 列表/批量导入/CRUD + 入口链接 + 关联采集源。

与采集源路由并列，前缀 /crawl/data-sources（避开既有 NL2SQL 落库数据源 /admin/datasources）。
权限：读 = viewer；写 = admin（数据源是业务台账，非采集执行配置）。

注意：
- 字面路径（batch-import / urls/batch）必须声明在 {ds_id} 参数路由之前，防路由遮蔽；
- 本模块不 import crawl.routes（避免与 source_store/routes 成环），store 从同一 cfg 读关联。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from ..api.deps import get_tenant
from ..api.routes_extraction_utils import _log, _require_role
from ..config import settings
from .data_source_store import DS_CATEGORIES, get_data_source_store
from .security import bare_domain, find_blacklisted, find_internal_targets
from .template_store import get_crawl_template_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/crawl", tags=["crawl"])


def _store():
    return get_data_source_store()


def _validate_domain(v: str) -> str:
    """主域名校验：bare_domain 归一化 + SSRF 内网拦截 + 全局域名黑名单。"""
    d = bare_domain(v)
    if not d:
        raise HTTPException(status_code=400, detail="主域名不能为空")
    if not settings.crawl_allow_internal_targets:
        bad = find_internal_targets([d])
        if bad:
            raise HTTPException(status_code=400,
                                detail="数据源主域名指向内网/私有网段（SSRF 防护已启用）：" + "、".join(bad[:3]))
    bad = find_blacklisted([d])
    if bad:
        raise HTTPException(status_code=400, detail="数据源主域名命中全局域名黑名单：" + "、".join(bad[:3]))
    return d


def _validate_url(v: str) -> str:
    """入口链接校验：必须 http(s) + SSRF 内网拦截 + 全局域名黑名单。"""
    u = (v or "").strip()
    if not u.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail=f"入口链接必须为 http(s): {u or '(空)'}")
    if not settings.crawl_allow_internal_targets:
        bad = find_internal_targets([u])
        if bad:
            raise HTTPException(status_code=400,
                                detail="入口链接指向内网/私有网段（SSRF 防护已启用）：" + "、".join(bad[:3]))
    bad = find_blacklisted([u])
    if bad:
        raise HTTPException(status_code=400, detail="入口链接命中全局域名黑名单：" + "、".join(bad[:3]))
    return u


def _check_url_template(tenant: str, template_id) -> None:
    """入口链接模板血缘校验：template_id 非空时必须命中内置或本租户用户模板（否则 400）。"""
    tid = (template_id or "").strip()
    if not tid:
        return
    if get_crawl_template_store().resolve(tenant, tid) is None:
        raise HTTPException(status_code=400, detail=f"模板不存在: {tid}")


def _check_category(v) -> str:
    c = (v or "").strip()
    if not c:
        return "其他"
    if c not in DS_CATEGORIES:
        raise HTTPException(status_code=400,
                            detail=f"不支持的业务分类: {c}（可选: {'、'.join(DS_CATEGORIES)}）")
    return c


# ── 数据源 CRUD ──

@router.get("/data-sources")
async def list_data_sources(request: Request):
    """数据源列表（含 url_count / linked_source_count 展示字段）。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return _store().list(tenant)


@router.post("/data-sources/batch-import")
async def batch_import_data_sources(req: dict, request: Request):
    """批量导入数据源：每行「名称,域名[,分类]」（,与，兼容；空行/# 注释跳过；坏行不中断）。

    行级校验（SSRF/黑名单/分类）在路由层逐条做，落库由 store.create_batch 单次写（P2-A7：
    取代逐条 create 的 O(N²) 深拷贝）。重复域名等批次级错误按行号回填。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    text = (req or {}).get("text") or ""
    store = _store()
    added, skipped, errors = 0, 0, []
    candidates: list[dict] = []  # [{line, name, domain, category}] 通过行级校验的候选行
    for i, raw in enumerate(text.replace("，", ",").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            skipped += 1
            continue
        parts = [p.strip() for p in line.split(",")]
        name = parts[0] if len(parts) > 0 else ""
        domain = parts[1] if len(parts) > 1 else ""
        category = parts[2] if len(parts) > 2 else ""
        if not name or not domain:
            errors.append({"line": i, "reason": "缺少名称或主域名"})
            continue
        try:
            domain = _validate_domain(domain)
        except (HTTPException, ValueError) as e:
            errors.append({"line": i, "reason": e.detail if isinstance(e, HTTPException) else str(e)})
            continue
        candidates.append({"line": i, "name": name, "domain": domain, "category": category})
    try:
        added, dedup_errors = store.create_batch(tenant, candidates, username)
    except ValueError as e:
        raise HTTPException(status_code=400 if "不存在" not in str(e) else 404, detail=str(e))
    errors.extend({"line": candidates[de["index"]]["line"], "reason": de["reason"]} for de in dedup_errors)
    _log(request, "数据源批量导入", f"added={added} skipped={skipped} errors={len(errors)}")
    return {"added": added, "skipped": skipped, "errors": errors}


@router.post("/data-sources")
async def create_data_source(req: dict, request: Request):
    """新建数据源（站点台账，enabled 默认启用）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    domain = _validate_domain(req.get("domain") or "")
    req["domain"] = domain
    req["category"] = _check_category(req.get("category"))
    try:
        ds = _store().create(tenant, req, username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if ds is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    _log(request, "数据源创建", f"name={ds['name']} id={ds['id']}")
    return ds


@router.get("/data-sources/{ds_id}")
async def get_data_source(ds_id: str, request: Request):
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    ds = _store().get(tenant, ds_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return ds


@router.put("/data-sources/{ds_id}")
async def update_data_source(ds_id: str, req: dict, request: Request):
    """更新数据源。主域名变更 + 有关联采集源 → 400（删除/改名保护）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    if "name" in req and not str(req.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="数据源名称不能为空")
    if "domain" in req and req.get("domain") is not None:
        req["domain"] = _validate_domain(req.get("domain") or "")
    if "category" in req and req.get("category") is not None:
        req["category"] = _check_category(req.get("category"))
    try:
        updated = _store().update(tenant, ds_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if updated is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    _log(request, "数据源更新", f"id={ds_id}")
    return updated


@router.delete("/data-sources/{ds_id}")
async def delete_data_source(ds_id: str, request: Request):
    """删除数据源。有关联采集源 → 400（删除保护）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    try:
        ok = _store().delete(tenant, ds_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="数据源不存在")
    _log(request, "数据源删除", f"id={ds_id}")
    return {"status": "deleted", "id": ds_id}


# ── 入口链接（嵌套在数据源内） ──

@router.get("/data-sources/{ds_id}/urls")
async def list_ds_urls(ds_id: str, request: Request):
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    urls = _store().list_urls(tenant, ds_id)
    if urls is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return urls


@router.post("/data-sources/{ds_id}/urls/batch")
async def batch_import_ds_urls(ds_id: str, req: dict, request: Request):
    """批量导入入口链接：每行「URL[,描述]」。DS 内精确去重，坏行不中断。

    行级校验（http(s)/SSRF/黑名单）在路由层逐条做，落库由 store.add_url_batch 单次写
    （P2-A7：取代逐条 add_url 的 O(N²) 深拷贝）。重复 URL 等批次级错误按行号回填。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    store = _store()
    text = (req or {}).get("text") or ""
    url_type = (req or {}).get("url_type") or "list"
    enabled = bool((req or {}).get("enabled", True))
    added, skipped, errors = 0, 0, []
    candidates: list[dict] = []  # [{line, url, url_desc, ...}] 通过行级校验的候选行
    for i, raw in enumerate(text.replace("，", ",").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            skipped += 1
            continue
        parts = [p.strip() for p in line.split(",")]
        url = parts[0] if len(parts) > 0 else ""
        url_desc = parts[1] if len(parts) > 1 else ""
        if not url:
            errors.append({"line": i, "reason": "缺少 URL"})
            continue
        try:
            url = _validate_url(url)
        except (HTTPException, ValueError) as e:
            errors.append({"line": i, "reason": e.detail if isinstance(e, HTTPException) else str(e)})
            continue
        candidates.append({"line": i, "url": url, "url_desc": url_desc,
                           "url_type": url_type, "enabled": enabled})
    try:
        added, dedup_errors = store.add_url_batch(tenant, ds_id, candidates)
    except ValueError as e:
        raise HTTPException(status_code=400 if "不存在" not in str(e) else 404, detail=str(e))
    errors.extend({"line": candidates[de["index"]]["line"], "reason": de["reason"]} for de in dedup_errors)
    _log(request, "入口链接批量导入", f"ds={ds_id} added={added} skipped={skipped} errors={len(errors)}")
    return {"added": added, "skipped": skipped, "errors": errors}


@router.post("/data-sources/{ds_id}/urls")
async def add_ds_url(ds_id: str, req: dict, request: Request):
    """新增单个入口链接。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    if req.get("url"):
        req["url"] = _validate_url(req.get("url"))
    _check_url_template(tenant, req.get("template_id"))
    try:
        item = _store().add_url(tenant, ds_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if item is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    _log(request, "入口链接添加", f"ds={ds_id} url={item['url']}")
    return item


@router.put("/data-sources/{ds_id}/urls/{url_id}")
async def update_ds_url(ds_id: str, url_id: str, req: dict, request: Request):
    """更新入口链接。URL 变更且被采集源引用 → 400。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    store = _store()
    if store.get(tenant, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    if req.get("url"):
        req["url"] = _validate_url(req.get("url"))
    _check_url_template(tenant, req.get("template_id"))
    try:
        item = store.update_url(tenant, ds_id, url_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if item is None:
        raise HTTPException(status_code=404, detail="入口链接不存在")
    _log(request, "入口链接更新", f"ds={ds_id} url_id={url_id}")
    return item


@router.delete("/data-sources/{ds_id}/urls/{url_id}")
async def remove_ds_url(ds_id: str, url_id: str, request: Request):
    """删除入口链接。URL 被采集源引用 → 400。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    store = _store()
    if store.get(tenant, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    try:
        ok = store.remove_url(tenant, ds_id, url_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="入口链接不存在")
    _log(request, "入口链接删除", f"ds={ds_id} url_id={url_id}")
    return {"status": "deleted", "id": url_id}


# ── 关联采集源 ──

@router.get("/data-sources/{ds_id}/sources")
async def list_ds_linked_sources(ds_id: str, request: Request):
    """归属该数据源的采集源列表。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    items = _store().linked_sources(tenant, ds_id)
    if items is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return items
