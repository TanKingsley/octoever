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
import ipaddress
import json
import logging
import re
import zipfile
from datetime import date
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile

from ..api.deps import get_tenant
from ..api.routes_extraction_utils import _log, _require_role
from ..config import settings
from ..utils.module_gate import require_module
from .col_type_store import get_col_type_store
from .data_source_store import (CAT_SEG_MAX, CAT_SEP, URL_TYPES,  # 分类解析口径单一事实源（后端只此一份）
                                cat_join, cat_parts, get_data_source_store)
from .export import (DS_EXPORT_COLS, ds_rows_csv, ds_rows_xlsx,  # 顶层 import 安全：export 模块顶只依赖 json/logging（versioning 在函数内懒 import）
                     SITE_URL_LEAD_COLS, sites_archive_zip, url_rows_csv, URL_PARSE_COL)
from .security import bare_domain, find_blacklisted, find_internal_targets
from .selector_lint import lint_parse_selectors
from .source_store import as_bool  # CSV 布尔列归一（"False" 字符串不能当真）
from .template_store import get_crawl_template_store

logger = logging.getLogger(__name__)

# 🔴 能力闸门（商业分层）：本 router 全是爬虫站点台账，条条属于爬虫 ⇒ 整片挂闸。
# ⚠️ `POST /data-sources/{ds_id}/resume` 是「站点反爬暂停的恢复」，**不是** D2 的
#    「已进入系统的工作续跑」—— 它本身不拉起任何任务，照拦。
router = APIRouter(prefix="/crawl", tags=["crawl"],
                   dependencies=[Depends(require_module("crawl"))])


def _store():
    return get_data_source_store()


def _block_bad_parse(parse, where: str) -> None:
    """保存时拦下选择器**语法**错误（`parse_default` / `parse_override`）。

    **本次事故的入口**：入口链接里配了全角 `｜` 的 XPath，运行时被 `parser._select` 吞成 0 命中、
    引擎静默回退 `<title>`，用户只看到"抽不出来"而无任何报错。这里在写入前拦下并说明原因。
    只拦**阻断级**（非法表达式 / 引号外全角）；`ok=True` 的警告不拦。非 dict 直接放行。
    """
    if not isinstance(parse, dict):
        return
    issues = lint_parse_selectors(parse, where=where)
    if issues:
        raise HTTPException(status_code=400, detail=issues[0])


def _ingest_col_types(tenant_id: str, values) -> None:
    """URL 打标出现的新栏目类型值并入词表（v2 集中词表管理）。

    词表是建议/策展层，打标本身已成功落库——词表并入失败只告警，不阻断打标。
    """
    vals = [v for v in (values or []) if (v or "").strip()]
    if not vals:
        return
    try:
        get_col_type_store().ingest(tenant_id, vals)
    except Exception:
        logger.warning("栏目词表并入失败（不影响打标）: tenant=%s", tenant_id, exc_info=True)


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


# ───────────────── 授权域名形状白名单 ─────────────────
# 「授权域名」= 域名/IP 级授权边界，不是要被 fetch 的 URL：允许裸域名 / IP（可含 :端口），
# 或 http(s):// 完整 URL（保存时经 bare_domain 归一为 netloc）。主域名与附加授权域名共用。
# bare_domain 本身是宽容解析（剥 scheme/path 不报错），必须在它之前先做形状把关，
# 否则 ftp://…、`gov.cn/x`、空白乱串都会被静默收下存成 netloc。

_HOSTNAME_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?)*$"
)


def _split_host_port(netloc: str) -> tuple[str, str]:
    """netloc → (host, port)。支持括号 IPv6（`[::1]:8080` / `[::1]`）与 `host:port`；
    裸 IPv6（`::1` / `2001:db8::1`，多个冒号）整段视为主机、不带端口。返回小写。"""
    s = (netloc or "").strip().lower()
    if not s:
        return "", ""
    if s.startswith("["):
        end = s.find("]")
        if end < 0:
            return "", ""
        host, rest = s[1:end], s[end + 1:]
        return host, rest[1:] if rest.startswith(":") else ""
    if ":" in s and s.count(":") == 1:
        head, _, tail = s.partition(":")
        if tail.isdigit():
            return head, tail
    return s, ""


def _is_valid_host_shape(netloc: str) -> bool:
    """netloc（可带端口）形状合法：IPv4/IPv6 字面量 或 DNS 主机名；端口须为 0-65535。"""
    host, port = _split_host_port(netloc)
    if port and not port.isdigit():
        return False
    if port and int(port) > 65535:
        return False
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    return bool(_HOSTNAME_RE.match(host))


def _checked_domain(v: str, label: str) -> str:
    """授权域名形状把关 → bare_domain 归一（主域名 / 附加授权域名共用）。

    合法：裸域名 / IP（可含 :端口，如 127.0.0.1:8765）/ http(s):// 完整 URL（含带端口、IPv6）。
    非法（400，文案含原始输入便于回填纠正）：空、非 http(s) 的 scheme（ftp://…）、
    无 scheme 却夹带 URL 特征（`gov.cn/x`）、空白/乱串。
    返回 bare_domain 归一结果（netloc，去 www/尾点，可含端口）。
    """
    raw = (v or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail=f"{label}不能为空")
    if re.search(r"\s", raw):  # 合法形态均不含空白（防 https:// gov.cn 之类剥净后漏网）
        raise HTTPException(status_code=400, detail=f"{label}须为域名或 http(s) 地址：{raw}")
    low = raw.lower()
    if low.startswith(("http://", "https://")):
        d = bare_domain(raw)
    else:
        if "://" in raw:
            raise HTTPException(status_code=400, detail=f"{label}须为域名或 http(s) 地址：{raw}")
        if any(c in raw for c in "/?#@ \t\r\n"):
            raise HTTPException(status_code=400, detail=f"{label}须为域名或 http(s) 地址：{raw}")
        d = bare_domain(raw)
    if not d or not _is_valid_host_shape(d):
        raise HTTPException(status_code=400, detail=f"{label}须为域名或 http(s) 地址：{raw}")
    return d


def _validate_domain(v: str) -> str:
    """主域名校验：形状白名单 + bare_domain 归一 + SSRF 内网拦截 + 全局域名黑名单。"""
    d = _checked_domain(v, "主域名")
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
    """附加授权域名校验 + 归一化：逐条形状白名单 + bare_domain、SSRF 内网拦截、全局黑名单，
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
        d = _checked_domain(v, "附加授权域名")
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
    """业务分类归一 + 校验（v0.62 起 `一级-二级` 分层；站点档案的文件夹视图按它分组）。

    **这里不认枚举** —— 一级名与二级名都是自由文本，只做「长度 / 非空 / 不能带换行」的
    形状校验。那 12 项（新闻/媒体/政务/…）是**前端表单的建议词**（stores/dataSources.js
    的 CATEGORIES），不是规则：文件夹名要能自定义，用观感去卡数据模型是本末倒置。

    这是 create / update / **CSV 导入**三条路共用的唯一闸门，所以改名成自定义名字之后，
    导出的 CSV 再导入不会被自己拒掉。

    - 空 → `其他`（唯一还会自动填的值）
    - `\\n` / `\\r` → 400（会把 CSV 撑破、旧式纯文本导入按行切）
    - 含分隔符 → 两段都须「非空 且 ≤20 字」；写回时 `/` 归一成 `-`，免得
      「政务/公开」和「政务-公开」在建议词里各占一条、文件夹里又合成一个
    - 无分隔符 → 整串 ≤20 字
    """
    c = (v or "").strip()
    if not c:
        return "其他"
    if "\n" in c or "\r" in c:
        raise HTTPException(status_code=400, detail="业务分类不能包含换行")
    if CAT_SEP.search(c):
        top, sub = cat_parts(c)
        if top and sub and len(top) <= CAT_SEG_MAX and len(sub) <= CAT_SEG_MAX:
            return cat_join(top, sub)
        raise HTTPException(
            status_code=400,
            detail=f"业务分类格式不对: {c}（一级与二级都须非空、各 ≤{CAT_SEG_MAX} 字，"
                   f"如 政务-政务公开）")
    if len(c) > CAT_SEG_MAX:
        raise HTTPException(status_code=400,
                            detail=f"业务分类过长: {c}（≤{CAT_SEG_MAX} 字）")
    return c


# ── 数据源 CRUD ──

@router.get("/data-sources")
async def list_data_sources(request: Request):
    """数据源列表（含 url_count / linked_source_count 展示字段；access 代理脱敏）。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return [_redact_ds_for_api(it) for it in _store().list(tenant)]


# ── 顺序（文件夹之间 + 文件夹内站点；都是纯展示序，不动 data_sources 行） ──
# ⚠️ 这四条**必须**声明在任何 /data-sources/{ds_id} 路由之前，否则 {ds_id} 会把它吃掉。

@router.get("/data-sources/folder-order")
async def get_folder_order(request: Request):
    """读文件夹顺序（viewer）。缺键 → 空列表 = 前端全走默认拼音序，**不代表出错**。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return {"items": _store().folder_order(tenant)}


@router.put("/data-sources/folder-order")
async def save_folder_order(req: dict, request: Request):
    """整表替换文件夹顺序（admin，拖动落位时回写当前文件夹**全量**名单）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    items = _store().set_folder_order(tenant, (req or {}).get("items"))
    _log(request, "文件夹顺序保存", f"items={len(items)}")
    return {"items": items}


@router.get("/data-sources/site-order")
async def get_site_order(request: Request):
    """读文件夹内站点顺序（viewer）。返回 `{folders: {一级分类名: [数据源 id, ...]}}`。

    返回**整份**（不只当前文件夹）：前端一次读到位，之后进任何文件夹都不用再请求。
    缺键 → `{}`（= 全走默认序），不是错误态。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return {"folders": _store().site_order(tenant)}


@router.put("/data-sources/site-order")
async def save_site_order(req: dict, request: Request):
    """替换**某一个文件夹**内的站点顺序（admin）。body = `{folder, items:[id]}`。

    刻意不接整份 dict：站点顺序是按文件夹看的，整表替换要求前端每次拖动都持有全部文件夹
    的名单，少一个就把别处的顺序抹掉了。`items` 传空 = 该文件夹回到默认序。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    body = req or {}
    try:
        folders = _store().set_folder_site_order(tenant, body.get("folder"), body.get("items"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _log(request, "站点顺序保存", f"folder={body.get('folder')} n={len(body.get('items') or [])}")
    return {"folders": folders}


def _csv_int(v, default):
    """CSV 数值单元格归一：Excel 可能写成 30 / 30.0 / 空；非法回退 default。"""
    s = (v or "").strip()
    if not s:
        return default
    try:
        return int(float(s))
    except (TypeError, ValueError):
        return default


def _collect_site_candidates(text: str) -> tuple[bool, int, list[dict], list[dict]]:
    """站点表文本 → `(csv_mode, skipped, candidates, errors)`。

    两种输入形态（判据 = 首条非空/非注释行的首格是不是 `name`）：

    - **CSV 表头模式**（首行表头 = `export.DS_EXPORT_COLS`）→ 列映射 + 全字段还原；
    - **旧式纯文本**（每行「名称,域名[,分类]」，`,` 与 `，` 兼容）→ 只取前三列。

    只做**行级**校验与归一，不碰库 —— 落库（`create_batch` 单次写）与批次级错误回填留在调用方。
    🔴 抽成独立函数的理由：`POST /data-sources/import-archive` 也要认这同一张表，否则归档包里的
    站点表会漂成第二套口径（而它们必须是同一份「文件对」）。
    """
    lines = text.splitlines()
    # 首条非空/非注释行判 CSV 表头模式（真引号解析 + 列映射），否则旧式三列文本
    first = next((ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")), "")
    head = _parse_csv_line(first)
    csv_mode = bool(head and head[0].lstrip("\ufeff").lower().strip() == "name")
    col = {c.lower().lstrip("\ufeff").strip(): i for i, c in enumerate(head)} if csv_mode else {}
    skipped, errors = 0, []
    candidates: list[dict] = []  # [{line, name, domain, ...}] 通过行级校验的候选行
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
            if (row[0] or "").lstrip("\ufeff").lower().strip() == "name":
                skipped += 1  # 表头行本身
                continue

            def cell(k: str) -> str:
                j = col.get(k.lower().strip())
                return row[j].strip() if (j is not None and j < len(row) and row[j] is not None) else ""

            name = cell("name")
            domain_raw = cell("domain")
            category = cell("category")
            extra_domains = [x.strip() for x in cell("extra_domains").split(";") if x.strip()]
            tags = [x.strip() for x in cell("tags").split(";") if x.strip()]
            description = cell("description")
            site_remark = cell("site_remark")
            en = _coerce_enabled(cell("enabled"), True)
            # 不限制域名：默认关。旧 CSV 没这列 → cell() 返回 "" → as_bool 取 default → False ✓
            # 必须走 as_bool：导入传进来的是字符串，裸 bool("False") 恒真（见 :379-382 同款血泪注释）
            unrestricted = as_bool(cell("unrestricted_domains"), False)
            # 自动识别附件：默认关。旧 CSV 没这列 → cell() 返回 "" → as_bool 取 default → False ✓
            auto_attach = as_bool(cell("auto_attachment"), False)
            access: dict = {}
            for numk in ("rate_per_min", "timeout", "retry"):
                nv = _csv_int(cell(numk), None)
                if nv is not None:
                    access[numk] = nv
            # render_scope 是枚举字符串（all|list_only），走与 render 同一条「非空即取」路径；
            # 归一交给下游 _normalize_access（非法值落 all），此处不做白名单判定以免两处漂移
            for sk in ("render", "render_scope", "user_agent"):
                sv = cell(sk)
                if sv:
                    access[sk] = sv
            # 布尔列：必须过 as_bool —— CSV 传进来的是字符串，`if sv:` + 裸 bool() 会把 "False" 读成「开」
            lt = cell("legacy_tls")
            if lt:
                access["legacy_tls"] = as_bool(lt)
            if not name or not domain_raw:
                errors.append({"line": i, "reason": "缺少名称或主域名"})
                continue
            try:
                domain = _validate_domain(domain_raw)
                extra_domains = _validate_extra_domains(extra_domains, domain)
                category = _check_category(category)
            except (HTTPException, ValueError) as e:
                errors.append({"line": i, "reason": e.detail if isinstance(e, HTTPException) else str(e)})
                continue
            cand: dict = {"line": i, "name": name, "domain": domain, "category": category,
                          "extra_domains": extra_domains, "unrestricted_domains": unrestricted,
                          "auto_attachment": auto_attach,
                          "tags": tags, "enabled": en,
                          "description": description, "site_remark": site_remark}
            if access:
                cand["access"] = access
            candidates.append(cand)
        else:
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
    return csv_mode, skipped, candidates, errors


@router.post("/data-sources/batch-import")
async def batch_import_data_sources(req: dict, request: Request):
    """批量导入数据源，坏行不中断。两种输入：

    - **导出的 CSV 备份**（首行表头 = export.DS_EXPORT_COLS 全列，单元格带引号也认）→ **全字段还原**：
      extra_domains/tags 分号拆列表逐项校验、category 校验（一级枚举 + 可选 `一级-二级`）、enabled 是/否、access 传输键
      （rate_per_min/timeout/retry/render/render_scope/user_agent）随站还原（同 update_access 钳制口径）；
      记账列 created_by/created_at/updated_at/url_count/linked_source_count 不还原
      （落库记当前时间、url 空、关联计数由归属自然重算）。
    - **旧式纯文本**（每行「名称,域名[,分类]」，,与，兼容；空行/# 注释跳过）→ 兼容，仅取前三列。

    行级校验（主域名 SSRF/黑名单、分类、附加域）逐条做，落库由 store.create_batch 单次写
    （P2-A7：取代逐条 create 的 O(N²) 深拷贝）。重复主域名等批次级错误按行号回填。

    ⚠️ 本入口**只导站点行**。要把入口链接一起回导，走 `POST /data-sources/import-archive`
    （选「批量导出」出的那个 zip 原文件）；当然，把 zip 里的 `sites.<fmt>` 取出来单独贴这里
    也行 —— 与历史完全一样。解析口径与归档导入**共用** `_collect_site_candidates`。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    text = ((req or {}).get("text") or "").lstrip("\ufeff")  # 剥文件 BOM（csv.reader 对 BOM 开头不识别引号）
    store = _store()
    csv_mode, skipped, candidates, errors = _collect_site_candidates(text)
    try:
        added, dedup_errors = store.create_batch(tenant, candidates, username)
    except ValueError as e:
        raise HTTPException(status_code=400 if "不存在" not in str(e) else 404, detail=str(e))
    errors.extend({"line": candidates[de["index"]]["line"], "reason": de["reason"]} for de in dedup_errors)
    _log(request, "数据源批量导入", f"added={added} skipped={skipped} errors={len(errors)} mode={'csv' if csv_mode else 'text'}")
    return {"added": added, "skipped": skipped, "errors": errors}


@router.post("/data-sources/rename-category")
async def rename_data_source_category(req: dict, request: Request):
    """「文件夹」改名（admin）：站点档案的文件夹是对 category 的**派生分组**（按第一个 - 或 / 切
    一级/二级），所以改名 = 批量改写命中站点的 category。与 `col-types/rename` 同形（单次整包写、原子）。

    body `{old, new}`，两级都是自由文本（形状校验见 `_check_category`）。目标名已存在 = 两个
    文件夹合并，服务端不拦（前端已提示）。返回被改写的站点数。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    old = ((req or {}).get("old") or "").strip()
    if not old:
        raise HTTPException(status_code=400, detail="old（原文件夹名）不能为空")
    new = _check_category((req or {}).get("new"))
    try:
        renamed = _store().rename_category(tenant, old, new)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _log(request, "站点分类改名", f"{old}→{new} renamed={renamed}")
    return {"renamed": renamed}


@router.get("/data-sources/export")
async def export_data_sources(request: Request, format: str = "csv", ids: str = "", with_urls: int = 1):
    """站点台账批量导出为 CSV/XLSX（盘点 / 归档 / 交接用）。

    全字段（export.DS_EXPORT_COLS）：名称/主域名/附加授权域/分类/标签/描述/备注/启停 +
    access 传输键拉平（rate/timeout/retry/render/user_agent）+ 记账/时间/计数。

    入口链接：**默认一起导出**（2026-10-08 起）。它是 1:N，塞进「一行一站」的表会把表撑坏，
    故走 **zip**：`sites.<fmt>`（就是上面那份，逐字节与单文件导出相同）+ `entry_links.csv`
    （全部站点的入口链接，每链接一行 + `site_name`/`site_domain` 两列归属）+ `README.txt`。
    ⇒ 回导时**把整个 zip 交给「批量导入」**，站点与入口链接一次还原
    （`POST /data-sources/import-archive`）；把 `sites.<fmt>` 单独拿出来贴进「批量导入」也照旧可用。
    ⚠️ `with_urls=0` 仍可拿到那个**纯站点单文件**（给只想看表格的场景留的口子），
    它的字节与历史完全一致 ⇒ 与批量导入的「文件对」契约不受影响。

    凭据键 proxy/proxies 永不导（_redact_ds_for_api 兜底置空，防内嵌 user:pass@ 泄漏）；
    权限 admin+（与批量导入同面）。字面路径须先于 {ds_id} 声明（防路由遮蔽，见模块头注释）。

    ids：可选逗号分隔的主键子集（勾选导出）；空 = 整表（备份/交接镜像）。CSV 列与批量导入同构，
    子集照样可回导（导入按主域名去重，重复行 skip）。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    rows = [_redact_ds_for_api(it) for it in _store().list(tenant)]
    id_set = {int(x) for x in ids.split(",") if x.strip().isdigit()} if ids else set()
    if id_set:
        rows = [r for r in rows if r.get("id") in id_set]
    fmt = (format or "csv").strip().lower()
    if fmt == "xlsx":
        content = ds_rows_xlsx(rows)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:
        content = ds_rows_csv(rows)
        media = "text/csv; charset=utf-8"
        ext = "csv"
    if with_urls:
        # 入口链接已在 rows 里（list() 嵌套返回，_redact_ds_for_api 只动 access.proxy/proxies）
        content = sites_archive_zip(content, ext, [(r, r.get("urls") or []) for r in rows])
        media, ext = "application/zip", "zip"
    _log(request, "导出站点台账", f"rows={len(rows)} fmt={ext} with_urls={1 if with_urls else 0}")
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="sites_{date.today().isoformat()}.{ext}"'},
    )


#: 「站点档案归档包」（zip）**上传本体**上限。包内容 = 站点表 + 入口链接表 + 说明：
#: 一行一站 / 一行一链接 ⇒ 几百站的台账也就几百 KB，8MB 已有大量余量。
MAX_ARCHIVE_BYTES = 8 * 1024 * 1024
#: 单个成员**解压后**上限（防 zip 炸弹与"头部谎报"）。两张表各判一次。
MAX_ARCHIVE_MEMBER_BYTES = 16 * 1024 * 1024
#: 读文件的片大小（上传与解压共用；🔴 两边都**边读边判**）
_ARCHIVE_CHUNK = 256 * 1024


def _read_archive_member(zf: zipfile.ZipFile, name: str) -> bytes:
    """按名字读一个成员 —— 🔴 **边读边判**上限（读完了再判 ⇒ 判之前炸弹已经在内存里了）。"""
    total, chunks = 0, []
    with zf.open(name) as fh:
        while True:
            chunk = fh.read(_ARCHIVE_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_ARCHIVE_MEMBER_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"归档包里的 {name} 解压后过大（上限 {MAX_ARCHIVE_MEMBER_BYTES // 1024 // 1024}MB）")
            chunks.append(chunk)
    return b"".join(chunks)


def _pick_archive_member(names: list[str], wanted: str) -> str | None:
    """在成员名里找 `wanted`：先逐字同名，再退回「同名文件」（用户重打包常多套一层目录）。

    多个同名 ⇒ 400。zip 允许重名且 `read` 只会拿到其中一个 —— 随便挑一个等于**赌**，
    赌错就是把别的站点的链接导进来，而结果看起来完全正常。
    """
    if wanted in names:
        return wanted
    hits = [n for n in names if PurePosixPath(n).name == wanted]
    if len(hits) > 1:
        raise HTTPException(status_code=400, detail=f"归档包里有多个 {wanted}，无法判断用哪个")
    return hits[0] if hits else None


def _xlsx_to_csv_text(blob: bytes) -> str:
    """归档包里的 `sites.xlsx` → CSV 文本（只为喂给**同一套**按表头取列的解析器，⛔ 不另开一套）。"""
    try:
        from openpyxl import load_workbook
    except ImportError as e:
        raise HTTPException(status_code=400,
                            detail="归档包里的站点表是 xlsx，但服务端没装 openpyxl：请改用 csv 导出后重导") from e
    try:
        wb = load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    except Exception as e:  # 打开失败原因五花八门（坏文件/格式/裁切），一律回 400 人话
        raise HTTPException(status_code=400, detail=f"归档包里的 sites.xlsx 读不出来：{e}") from e
    try:
        buf = io.StringIO()
        w = csv.writer(buf)
        for row in wb.active.iter_rows(values_only=True):
            w.writerow(["" if v is None else str(v) for v in row])
        return buf.getvalue()
    finally:
        wb.close()


@router.post("/data-sources/import-archive")
async def import_data_sources_archive(request: Request, file: Annotated[UploadFile, File()]):
    """回导「站点档案归档包」（zip）：**站点 + 入口链接一次导入**。

    输入 = `GET /data-sources/export` 出的那个 zip（multipart 字段名 `file`，与形参同名）。
    包内容：`sites.csv`（或 `sites.xlsx`）+ `entry_links.csv`（`README.txt` 忽略）。

    🔴 **语义：只新增，不覆盖** —— 导入不是"恢复出厂"，不拿归档包里的旧值盖掉现在的台账：
      · 站点行按主域名去重：已存在的站**跳过该站点行**（计入 `skipped`），它现有字段一个都不动；
      · 入口链接按 `site_domain` 归站、逐条并入 —— **包括刚跳过的那种「已存在」的站**
        （"把包导进去就完事"要的正是这个：往已有台账上补链接；重复 URL 由 store 去重）；
      · 表里某站的 domain 在台账里找不到 ⇒ 该站的行**逐行报错**并指出是哪一站，⛔ 不静默丢。

    形状闸（一律按"调用方给错了东西"回 400，⛔ 不冒泡成 500）：上传本体 ≤8MB（**边读边判**）、
    不是 zip、解压后单表 ≤16MB、包里没有 `sites.csv|xlsx`（提示"请选「批量导出」出的那个 .zip 原文件"）、
    同名成员多个。响应在站点那对 `added/skipped/errors` 之外多给 `urls_added` / `urls_skipped`；
    每条 error 带 `file`（哪张表）+ `line`（原文件行号）。

    ⚠️ 为什么 `entry_links.csv` 单站入口链接页导不进去：它的表头以 `site_name` 开头
    （前置两列归属，`export.SITE_URL_LEAD_COLS`），而那一层判 CSV 模式的判据是首格 `url`
    ⇒ **结构上认不出来**。本端点自己去认这两张表：把归属两列剥掉再喂 `_collect_url_candidates`。
    ⚠️ `created_at` 不还原（落库记当前时间），与单站入口链接导入同口径。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    # 分片读并当场判上限（⛔ 不是 read() 之后再判 —— 判之前整个包已经在内存里了）
    chunks, size = [], 0
    while True:
        chunk = await file.read(_ARCHIVE_CHUNK)
        if not chunk:
            break
        size += len(chunk)
        if size > MAX_ARCHIVE_BYTES:
            raise HTTPException(status_code=400, detail=f"归档包过大（上限 {MAX_ARCHIVE_BYTES // 1024 // 1024}MB）")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        raise HTTPException(status_code=400, detail="没有收到文件")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as e:
        raise HTTPException(status_code=400, detail="这不是一个 zip 包（请选「批量导出」出的那个 .zip 原文件）") from e
    with zf:
        names = zf.namelist()
        sites_name = _pick_archive_member(names, "sites.csv") or _pick_archive_member(names, "sites.xlsx")
        if not sites_name:
            raise HTTPException(status_code=400,
                                detail="归档包里没有 sites.csv / sites.xlsx（请选「批量导出」出的那个 .zip 原文件）")
        links_name = _pick_archive_member(names, "entry_links.csv")
        sites_blob = _read_archive_member(zf, sites_name)
        links_text = (_read_archive_member(zf, links_name).decode("utf-8-sig", errors="replace")
                      if links_name else "")
    file_label = "sites.csv" if sites_name.endswith(".csv") else "sites.xlsx"
    sites_text = (sites_blob.decode("utf-8-sig", errors="replace") if file_label == "sites.csv"
                  else _xlsx_to_csv_text(sites_blob))

    store = _store()
    # 🔴 「已存在」名单必须在**导入之前**读：导完再读，刚进去的那批也会被当成"已存在"
    have = {bare_domain(r.get("domain") or "") for r in store.list(tenant)}
    _csv_mode, skipped, candidates, errors = _collect_site_candidates(sites_text)
    errors = [{**e, "file": file_label} for e in errors]
    fresh = []
    for c in candidates:
        if bare_domain(c["domain"]) in have:
            skipped += 1  # 已存在的站：站点行跳过（它的入口链接照常并入，见下）
            continue
        fresh.append(c)
    try:
        added, dedup_errors = store.create_batch(tenant, fresh, username)
    except ValueError as e:
        raise HTTPException(status_code=400 if "不存在" not in str(e) else 404, detail=str(e))
    errors.extend({"file": file_label, "line": fresh[de["index"]]["line"], "reason": de["reason"]}
                  for de in dedup_errors)

    urls_added, urls_skipped = 0, 0
    links_lines = links_text.splitlines()
    if any(ln.strip() for ln in links_lines):
        first = next((ln for ln in links_lines if ln.strip()), "")
        head = [c.lstrip("\ufeff").strip().lower() for c in (_parse_csv_line(first) or [])]
        if "url" not in head:
            errors.append({"file": "entry_links.csv", "line": 1,
                           "reason": "表头里没有 url 列（这不是站点档案归档包里的入口链接表？）"})
        else:
            groups: dict[str, list[tuple[int, list[str]]]] = {}
            for i, raw_line in enumerate(links_lines, start=1):
                if not raw_line.strip() or raw_line.lstrip().startswith("#"):
                    continue
                row = _parse_csv_line(raw_line)
                if not row or (row[0] or "").lstrip("\ufeff").lower().strip() == "site_name":
                    continue  # 表头行本身
                cells = {head[j]: (row[j] if j < len(row) else "") for j in range(len(head))}
                key = bare_domain(cells.get("site_domain") or "")
                if not key:
                    errors.append({"file": "entry_links.csv", "line": i,
                                   "reason": "缺 site_domain，无法判断这些链接属于哪个站点"})
                    continue
                groups.setdefault(key, []).append((i, row))
            by_domain = {bare_domain(r.get("domain") or ""): r for r in store.list(tenant)}
            for key, entries in groups.items():
                target = by_domain.get(key)
                if target is None:
                    for orig, _row in entries:
                        errors.append({"file": "entry_links.csv", "line": orig,
                                       "reason": f"台账里没有主域名为 {key} 的站点：请先把这个站点导进来"})
                    continue
                # 剥掉前置两列归属 → 组内小 CSV，喂**同一套**入口链接解析器（含 parse_override / 类型闸）
                # 🔴 表头和数据行必须用**同一组下标**：只删表头那两格而数据行照旧全写 ⇒ 整行列错位
                # （`url` 头对上 `site_name` 值），症状是"启用状态无法识别: https://…"，与真实原因毫无关系。
                keep = [j for j, c in enumerate(head) if c not in set(SITE_URL_LEAD_COLS)]
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow([head[j] for j in keep])
                line_map: dict[int, int] = {}
                for n, (orig, row) in enumerate(entries, start=2):  # 1 = 表头
                    w.writerow([row[j] if j < len(row) else "" for j in keep])
                    line_map[n] = orig
                cands, skipped_n, errs = _collect_url_candidates(tenant, buf.getvalue(), "list", True)
                urls_skipped += skipped_n
                for e in errs:
                    errors.append({"file": "entry_links.csv", "line": line_map.get(e["line"], e["line"]),
                                   "reason": e["reason"]})
                try:
                    n_added, dedup = store.add_url_batch(tenant, target["id"], cands)
                except ValueError as e:
                    for orig, _row in entries:
                        errors.append({"file": "entry_links.csv", "line": orig, "reason": str(e)})
                    continue
                urls_added += n_added
                for de in dedup:
                    c = cands[de["index"]]
                    errors.append({"file": "entry_links.csv", "line": line_map.get(c["line"], c["line"]),
                                   "reason": de["reason"]})
                _ingest_col_types(tenant, (c["col_type"] for c in cands))
    _log(request, "站点档案归档导入",
         f"sites_added={added} skipped={skipped} urls_added={urls_added} errors={len(errors)}")
    return {"added": added, "skipped": skipped, "errors": errors,
            "urls_added": urls_added, "urls_skipped": urls_skipped}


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
    _block_bad_parse(req.get("parse_default"), "站点解析默认")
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
    _block_bad_parse(req.get("parse_default"), "站点解析默认")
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

    列固定全字段 = `export.URL_EXPORT_COLS`（**表头即列名的单一事实源**，别在此处再抄一遍：
    曾经这里逐字列了 8 个列名、`parse_override` 加进来后就对不上了）。
    enabled 布尔转「是/否」、`parse_override`（dict）转 JSON 单元格。
    只读：viewer 即可导出（与 list_urls 同权限面）。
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


def _collect_url_candidates(tenant: str, text: str, default_type: str,
                            default_enabled: bool) -> tuple[list[dict], int, list[dict]]:
    """单站入口链接表文本 → `(candidates, skipped, errors)`。

    两种输入形态（判据 = 首条非空/非注释行的首格是不是 `url`）：

    - **CSV 表头模式**（首行表头 = `export.URL_EXPORT_COLS`，**按列名**取）→ 全字段还原；
    - **旧式纯文本**（每行「URL[,描述]」，容忍中文逗号）→ 类型/启用取 `default_type` / `default_enabled`。

    `default_*` 由调用方从请求上取（两条入口的默认值来源不同：单站入口链接接口的 body /
    归档导入的固定值）。只做行级校验，落库与批次级回填留在调用方。
    🔴 `tenant` 是**形参不是全局**：模板血缘存在性（`template_id`）校验要按租户查模板库，
    漏了它会当场 `NameError` —— 只有"表里真有 template_id 列且非空"的行才走到，静默面很窄。
    """
    lines = text.splitlines()
    # 首条非空/非注释行判 CSV 表头模式（真引号解析 + 列映射），否则旧式两列文本
    first = next((ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")), "")
    head = _parse_csv_line(first)
    csv_mode = bool(head and head[0].lstrip("\ufeff").lower().strip() == "url")
    col = {name.lower().lstrip("\ufeff").strip(): i for i, name in enumerate(head)} if csv_mode else {}
    skipped, errors = 0, []
    candidates: list[dict] = []  # [{line, url, url_desc, url_type, enabled, remark, template_id, col_type, parse_override}]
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
            col_type = (cell("col_type") or "").strip()[:50]  # 栏目类型原样还原（旧表头无此列 → 空）
            raw_po = (cell(URL_PARSE_COL) or "").strip()      # 单 URL 解析覆盖：导出侧发 JSON 单元格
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
            col_type = ""
            raw_po = ""
            en = default_enabled
        # parse_override：JSON 单元格 → dict（旧文件无此列 / 空格 ⇒ 不参与，与 store 的「空=不参与」同义）
        parse_override = None
        if raw_po:
            try:
                parse_override = json.loads(raw_po)
            except (TypeError, ValueError):
                errors.append({"line": i, "reason": f"{URL_PARSE_COL} 不是合法 JSON"})
                continue
            if not isinstance(parse_override, dict):
                errors.append({"line": i, "reason": f"{URL_PARSE_COL} 必须是 JSON 对象（形如 {{\"content_selector\": \"...\"}}）"})
                continue
            try:
                _block_bad_parse(parse_override, "入口链接独立解析")
            except HTTPException as e:
                # 行级拦：整批里一行选择器写错不该让其余行一起失败（与 _validate_url 同款）
                errors.append({"line": i, "reason": e.detail})
                continue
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
                           "enabled": en, "remark": remark, "template_id": template_id,
                           "col_type": col_type or "", "parse_override": parse_override})
    return candidates, skipped, errors


@router.post("/data-sources/{ds_id}/urls/batch")
async def batch_import_ds_urls(ds_id: str, req: dict, request: Request):
    """批量导入入口链接，坏行不中断。两种输入：

    - **导出的 CSV 备份**（首行表头 = `export.URL_EXPORT_COLS`，按**列名**取，单元格带引号也认）
      → **全字段还原**：enabled 是/否、url_type 白名单、模板血缘存在性逐行校验；
      `col_type` 栏目类型原样还原（≤50 截断）；`parse_override` 从 JSON 单元格还原并做选择器语法闸；
      `created_at` 不还原（落库记当前时间）。与 GET .../urls/export 互为文件对。
      ⚠️ 按列名取 ⇒ 表头里没有的列在旧文件上自然缺省；但**导出侧发了、这里不认**的列会
      **静默丢**（`parse_override` 就这么丢了很久，本仓把它当 bug 修，而不是当"可选"）。
    - **旧式纯文本**（每行「URL[,描述]」，容忍中文逗号）→ 兼容，类型/启用取请求默认。

    ⚠️ 本入口认的表**首格必须是 `url`** —— 这正是归档包里的 `entry_links.csv` 认不出来的原因
    （那表前面有两列站点归属，刻意如此，见 `export.SITE_URL_LEAD_COLS`）。跨站回导走
    `POST /data-sources/import-archive`；解析口径与它**共用** `_collect_url_candidates`。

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
    candidates, skipped, errors = _collect_url_candidates(tenant, text, default_type, default_enabled)
    try:
        added, dedup_errors = store.add_url_batch(tenant, ds_id, candidates)
    except ValueError as e:
        raise HTTPException(status_code=400 if "不存在" not in str(e) else 404, detail=str(e))
    errors.extend({"line": candidates[de["index"]]["line"], "reason": de["reason"]} for de in dedup_errors)
    _ingest_col_types(tenant, (c["col_type"] for c in candidates))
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
    _block_bad_parse(req.get("parse_override"), "入口链接独立解析")
    try:
        item = _store().add_url(tenant, ds_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if item is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    _ingest_col_types(tenant, [item.get("col_type")])
    _log(request, "入口链接添加", f"ds={ds_id} url={item['url']}")
    return item


@router.put("/data-sources/{ds_id}/urls/{url_id}")
async def update_ds_url(ds_id: str, url_id: str, req: dict, request: Request):
    """更新入口链接。URL 变更 → 级联改写引用源的对应种子（越域/撞车 → 400）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    store = _store()
    if store.get(tenant, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    if req.get("url"):
        req["url"] = _validate_url(req.get("url"))
    _check_url_template(tenant, req.get("template_id"))
    _block_bad_parse(req.get("parse_override"), "入口链接独立解析")
    try:
        item, cascaded = store.update_url(tenant, ds_id, url_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if item is None:
        raise HTTPException(status_code=404, detail="入口链接不存在")
    _ingest_col_types(tenant, [item.get("col_type")])
    _log(request, "入口链接更新", f"ds={ds_id} url_id={url_id}")
    # cascaded_sources：站点侧级联改写了哪些采集源的种子（前端行内说明用；空列表 = 无人引用）
    return {**item, "cascaded_sources": cascaded}


@router.delete("/data-sources/{ds_id}/urls/{url_id}")
async def remove_ds_url(ds_id: str, url_id: str, request: Request):
    """删除入口链接。被采集源引用 → 从引用源的 seeds 中摘除（会摘空某源 → 400）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    store = _store()
    if store.get(tenant, ds_id) is None:
        raise HTTPException(status_code=404, detail="数据源不存在")
    try:
        ok, cascaded = store.remove_url(tenant, ds_id, url_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="入口链接不存在")
    _log(request, "入口链接删除", f"ds={ds_id} url_id={url_id}")
    # cascaded_sources：站点侧级联从哪些采集源的种子里摘除了该 URL（前端行内说明用）
    return {"status": "deleted", "id": url_id, "cascaded_sources": cascaded}


# ── 栏目类型词表（col_type 建议词；集中词表管理） ──

@router.get("/col-types")
async def list_col_types(request: Request):
    """读词表（建议词，有序）。viewer 即可读——打标 datalist / 装配建议共用。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return {"items": get_col_type_store().list_suggestions(tenant)}


@router.put("/col-types")
async def replace_col_types(req: dict, request: Request):
    """整表替换词表（admin 保存：增 / 改名 / 删 / 排序归口；缺键首见铺默认种子）。

    注意：改名如需**同步改写已打标入口链接**，请用 /col-types/rename——整表替换只动词表建议。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    items = get_col_type_store().replace(tenant, (req or {}).get("items"))
    _log(request, "栏目词表保存", f"items={len(items)}")
    return {"items": items}


@router.post("/col-types/rename")
async def rename_col_type(req: dict, request: Request):
    """改名词条（admin）：词表替换/合并 + 已打该标入口链接全部同步改写（单次整包写、原子）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    old = ((req or {}).get("old") or "").strip()
    new = (req or {}).get("new") or ""
    if not old:
        raise HTTPException(status_code=400, detail="old（原栏目类型）不能为空")
    try:
        renamed = get_col_type_store().rename(tenant, old, new)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    items = get_col_type_store().list_suggestions(tenant)
    _log(request, "栏目词表改名", f"{old}→{new} renamed={renamed}")
    return {"renamed": renamed, "items": items}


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
