"""数据源（站点资产台账）API —— 列表/批量导入/CRUD + 入口链接 + 关联采集源。

与采集源路由并列，前缀 /crawl/data-sources（避开既有 NL2SQL 落库数据源 /admin/datasources）。
权限：读 = viewer；写 = admin（数据源是业务台账，非采集执行配置）。

注意：
- 字面路径（batch-import / urls/batch / export）必须声明在 {ds_id} 参数路由之前，防路由遮蔽；
- 本模块不 import crawl.routes（避免与 source_store/routes 成环），store 从同一 cfg 读关联。
"""

from __future__ import annotations

import copy
import csv
import io
import logging
from datetime import date

from fastapi import APIRouter, HTTPException, Request, Response

from ..api.deps import get_tenant
from ..api.routes_extraction_utils import _log, _require_role
from ..config import settings
from .data_source_store import DS_CATEGORIES, URL_TYPES, get_data_source_store
from .export import ds_rows_csv, ds_rows_xlsx, url_rows_csv  # 顶层 import 安全：export 模块顶只依赖 json/logging（versioning 在函数内懒 import）
from .security import bare_domain, find_blacklisted, find_internal_targets
from .template_store import get_crawl_template_store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/crawl", tags=["crawl"])


def _store():
    return get_data_source_store()


def _require_super_admin(request: Request) -> None:
    """超管专属（读 request.scope 角色，本地实现，不 import crawl.routes 防环）。"""
    if request.scope.get("role", "") != "super_admin":
        raise HTTPException(status_code=403, detail="仅超级管理员可执行此操作")


def _redact_ds_for_api(ds: dict) -> dict:
    """数据源 API 脱敏（B 轮，镜像 source 脱敏语义）：access.proxy/proxies 置空。

    代理地址可内嵌 `user:pass@`，绝不能回显；置空 + 写侧「空值保留」
    （update_access._merge_access 的 _ACCESS_EMPTY_KEEP）才安全。health 暂停态 / 数值 /
    UA 原样可见（站点详情维护面需要读取展示）。返回新对象不改入参。
    """
    if ds is None:
        return None
    out = copy.deepcopy(ds)
    ac = out.get("access")
    if isinstance(ac, dict):
        ac["proxy"] = ""
        ac["proxies"] = []
    return out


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


def _validate_extra_domains(values, main: str) -> list[str]:
    """附加授权域名校验 + 归一化：逐条 bare_domain、SSRF 内网拦截、全局黑名单，
    剔空 / 剔与主域名相同项 / 去重。main 应为已归一化主域名（可能为空）。

    附加授权域名 = 该站点 JS/API 真实请求可能落在的扩展域（与主域名不一致的真实接口地址）；
    它随主域名一起构成归属采集源的授权范围（见 security.site_authorized_domains），
    因此与主域名同级的 SSRF / 黑名单防线必须在此同拦。
    """
    out: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        v = (raw or "").strip()
        if not v:
            continue
        d = bare_domain(v)
        if not d:
            raise HTTPException(status_code=400, detail=f"附加授权域名不合法: {v}")
        if not settings.crawl_allow_internal_targets:
            bad = find_internal_targets([d])
            if bad:
                raise HTTPException(status_code=400,
                                    detail="附加授权域名指向内网/私有网段（SSRF 防护已启用）：" + "、".join(bad[:3]))
        bad = find_blacklisted([d])
        if bad:
            raise HTTPException(status_code=400,
                                detail="附加授权域名命中全局域名黑名单：" + "、".join(bad[:3]))
        if not d or d == main or d in seen:
            continue
        seen.add(d)
        out.append(d)
    return out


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


def _parse_csv_line(line: str) -> list[str]:
    """单行真 CSV 解析（引号 / 内嵌逗号），返回剥空白单元格；坏行返回 []。"""
    try:
        return [c.strip() for c in next(csv.reader(io.StringIO(line)))]
    except Exception:
        return []


def _coerce_enabled(v, default: bool):
    """enabled 单元格归一：是/否、true/false、1/0 等；空取默认；无法识别 → None。"""
    s = (v or "").strip().lower()
    if not s:
        return default
    if s in ("是", "启用", "true", "1", "yes", "y", "t"):
        return True
    if s in ("否", "停用", "false", "0", "no", "n", "f"):
        return False
    return None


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
    """数据源列表（含 url_count / linked_source_count 展示字段；access 代理脱敏）。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return [_redact_ds_for_api(it) for it in _store().list(tenant)]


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


@router.get("/data-sources/export")
async def export_data_sources(request: Request, format: str = "csv"):
    """站点台账批量导出为 CSV/XLSX（盘点 / 归档 / 交接用）。

    全字段（export.DS_EXPORT_COLS）：名称/主域名/附加授权域/分类/标签/描述/备注/启停 +
    access 传输键拉平（rate/timeout/retry/render/user_agent）+ 记账/时间/计数。
    与入口链接导出的边界：**入口链接内容不在此**（各站 GET .../urls/export 单导，本导出只给 url_count）。

    凭据键 proxy/proxies 永不导（_redact_ds_for_api 兜底置空，防内嵌 user:pass@ 泄漏）；
    权限 admin+（与批量导入同面）。字面路径须先于 {ds_id} 声明（防路由遮蔽，见模块头注释）。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    rows = [_redact_ds_for_api(it) for it in _store().list(tenant)]
    fmt = (format or "csv").strip().lower()
    if fmt == "xlsx":
        content = ds_rows_xlsx(rows)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:
        content = ds_rows_csv(rows)
        media = "text/csv; charset=utf-8"
        ext = "csv"
    _log(request, "导出站点台账", f"rows={len(rows)} fmt={ext}")
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="sites_{date.today().isoformat()}.{ext}"'},
    )


@router.post("/data-sources")
async def create_data_source(req: dict, request: Request):
    """新建数据源（站点台账，enabled 默认启用）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    domain = _validate_domain(req.get("domain") or "")
    req["domain"] = domain
    req["category"] = _check_category(req.get("category"))
    if "extra_domains" in req and req.get("extra_domains") is not None:
        req["extra_domains"] = _validate_extra_domains(req.get("extra_domains"), domain)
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
    return _redact_ds_for_api(ds)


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
    if "extra_domains" in req and req.get("extra_domains") is not None:
        # 附加域相对最终主域名剔重（同请求改主域也以新域为准）；未带 domain 时读存量主域
        if "domain" in req and req["domain"]:
            main = req["domain"]
        else:
            existing = _store().get(tenant, ds_id)
            main = (existing or {}).get("domain", "") or ""
        req["extra_domains"] = _validate_extra_domains(req.get("extra_domains"), main)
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


# ── 站点访问风控（B 轮：access 块 = 已归属采集源的全站访问风控唯一权威） ──

@router.put("/data-sources/{ds_id}/access")
async def update_site_access(ds_id: str, req: dict, request: Request):
    """更新站点访问风控传输字段（admin 维护站点档）。

    - proxy/proxies 置空 = 保留存量（同源级凭据脱敏语义，改别的字段不会抹掉已配代理）；
    - 改站点 access 同「改 fetch」现状：不触发已归属采集源重新审批。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    try:
        updated = _store().update_access(tenant, ds_id, req or {}, by=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if updated is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    _log(request, "站点访问风控更新", f"ds={ds_id}")
    return _redact_ds_for_api(updated)


@router.post("/data-sources/{ds_id}/resume")
async def resume_site_now(ds_id: str, request: Request):
    """手动恢复被站点级反爬暂停的数据源（超管专属）：清 access.health 暂停态，整站立即解封。"""
    _require_super_admin(request)
    tenant = get_tenant(request)
    from .access import resume_site  # 函数内 import（.access 不构成环，但保持端点体延迟加载惯例）
    updated = resume_site(tenant, ds_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    _log(request, "恢复站点级反爬暂停", f"ds={ds_id}")
    return {"status": "resumed", "id": ds_id}


# ── 入口链接（嵌套在数据源内） ──

@router.get("/data-sources/{ds_id}/urls")
async def list_ds_urls(ds_id: str, request: Request):
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    urls = _store().list_urls(tenant, ds_id)
    if urls is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    return urls


@router.get("/data-sources/{ds_id}/urls/export")
async def export_ds_urls(ds_id: str, request: Request):
    """导出入口链接为 CSV 清单（UTF-8 BOM + Excel 公式注入防护）——归档/盘点/交接用。

    列固定全字段（url/url_desc/url_type/enabled/remark/template_id/created_at），
    enabled 布尔转「是/否」。只读：viewer 即可导出（与 list_urls 同权限面）。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    ds = _store().get(tenant, ds_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    urls = ds.get("urls") or []
    content = url_rows_csv(urls)
    _log(request, "导出入口链接", f"ds={ds_id} rows={len(urls)}")
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=data-source_{ds_id}_urls.csv"},
    )


@router.post("/data-sources/{ds_id}/urls/batch")
async def batch_import_ds_urls(ds_id: str, req: dict, request: Request):
    """批量导入入口链接，坏行不中断。两种输入：

    - **导出的 CSV 备份**（首行表头 `url,url_desc,url_type,enabled,remark,template_id[,created_at]`，
      单元格带引号也认）→ **全字段还原**：enabled 是/否、url_type 白名单、模板血缘存在性逐行校验；
      `created_at` 不还原（落库记当前时间）。与 GET .../urls/export 互为文件对。
    - **旧式纯文本**（每行「URL[,描述]」，容忍中文逗号）→ 兼容，类型/启用取请求默认。

    行级校验（http(s)/SSRF/黑名单/模板）逐条做，落库由 store.add_url_batch 单次写
    （P2-A7：取代逐条 add_url 的 O(N²) 深拷贝）。重复 URL 等批次级错误按行号回填。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    store = _store()
    text = (req or {}).get("text") or ""
    text = text.lstrip("\ufeff")  # 剥文件 BOM：csv.reader 对 BOM 开头的行不识别引号（首格整段当字段），须先在文本层剥
    default_type = (req or {}).get("url_type") or "list"
    default_enabled = bool((req or {}).get("enabled", True))
    lines = text.splitlines()
    # 首条非空/非注释行判 CSV 表头模式（真引号解析 + 列映射），否则旧式两列文本
    first = next((ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")), "")
    head = _parse_csv_line(first)
    csv_mode = bool(head and head[0].lstrip("\ufeff").lower().strip() == "url")
    col = {name.lower().lstrip("\ufeff").strip(): i for i, name in enumerate(head)} if csv_mode else {}
    added, skipped, errors = 0, 0, []
    candidates: list[dict] = []  # [{line, url, url_desc, url_type, enabled, remark, template_id}]
    for i, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            skipped += 1
            continue
        if csv_mode:
            row = _parse_csv_line(line)
            if not row:
                errors.append({"line": i, "reason": "无法解析该行（引号未闭合等）"})
                continue
            if row[0].lstrip("\ufeff").lower().strip() == "url":
                skipped += 1  # 表头行本身
                continue
            def cell(k: str) -> str:
                j = col.get(k)
                return row[j] if j is not None and j < len(row) else ""
            url = cell("url")
            url_desc = cell("url_desc")
            url_type = (cell("url_type") or "").strip() or default_type
            remark = cell("remark")
            template_id = (cell("template_id") or "").strip()
            en = _coerce_enabled(cell("enabled"), default_enabled)
            if en is None:
                errors.append({"line": i, "reason": f"无法识别启用状态: {cell('enabled')}（应为是/否）"})
                continue
        else:
            parts = [p.strip() for p in line.replace("，", ",").split(",")]
            url = parts[0] if len(parts) > 0 else ""
            url_desc = parts[1] if len(parts) > 1 else ""
            url_type = default_type
            remark = ""
            template_id = ""
            en = default_enabled
        if not url:
            errors.append({"line": i, "reason": "缺少 URL"})
            continue
        if url_type not in URL_TYPES:
            errors.append({"line": i, "reason": f"不支持的链接类型: {url_type}（可选: {'/'.join(URL_TYPES)}）"})
            continue
        if template_id and get_crawl_template_store().resolve(tenant, template_id) is None:
            errors.append({"line": i, "reason": f"模板不存在: {template_id}"})
            continue
        try:
            url = _validate_url(url)
        except (HTTPException, ValueError) as e:
            errors.append({"line": i, "reason": e.detail if isinstance(e, HTTPException) else str(e)})
            continue
        candidates.append({"line": i, "url": url, "url_desc": url_desc, "url_type": url_type,
                           "enabled": en, "remark": remark, "template_id": template_id})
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
