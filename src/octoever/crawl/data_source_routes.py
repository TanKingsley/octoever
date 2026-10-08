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
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..api.deps import get_tenant
from ..api.routes_extraction_utils import _log, _require_role
from ..config import settings
from ..utils.module_gate import require_module
from .col_type_store import get_col_type_store
from .data_source_store import (CAT_SEG_MAX, CAT_SEP, URL_TYPES,  # 分类解析口径单一事实源（后端只此一份）
                                cat_join, cat_parts, get_data_source_store)
from .export import (DS_EXPORT_COLS, ds_rows_csv, ds_rows_xlsx,  # 顶层 import 安全：export 模块顶只依赖 json/logging（versioning 在函数内懒 import）
                     sites_archive_zip, url_rows_csv, URL_PARSE_COL)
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


@router.post("/data-sources/batch-import")
async def batch_import_data_sources(req: dict, request: Request):
    """批量导入数据源，坏行不中断。两种输入：

    - **导出的 CSV 备份**（首行表头 = export.DS_EXPORT_COLS 全列，单元格带引号也认）→ **全字段还原**：
      extra_domains/tags 分号拆列表逐项校验、category 校验（一级枚举 + 可选 `一级-二级`）、enabled 是/否、access 传输键
      （rate_per_min/timeout/retry/render/render_scope/user_agent）随站还原（同 update_access 钳制口径）；
      记账列 created_by/created_at/updated_at/url_count/linked_source_count 不还原
      （落库记当前时间、url 空、关联计数由归属自然重算）。与 GET /data-sources/export 互为文件对。
    - **旧式纯文本**（每行「名称,域名[,分类]」，,与，兼容；空行/# 注释跳过）→ 兼容，仅取前三列。

    行级校验（主域名 SSRF/黑名单、分类、附加域）逐条做，落库由 store.create_batch 单次写
    （P2-A7：取代逐条 create 的 O(N²) 深拷贝）。重复主域名等批次级错误按行号回填。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    text = ((req or {}).get("text") or "").lstrip("\ufeff")  # 剥文件 BOM（csv.reader 对 BOM 开头不识别引号）
    store = _store()
    lines = text.splitlines()
    # 首条非空/非注释行判 CSV 表头模式（真引号解析 + 列映射），否则旧式三列文本
    first = next((ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")), "")
    head = _parse_csv_line(first)
    csv_mode = bool(head and head[0].lstrip("\ufeff").lower().strip() == "name")
    col = {c.lower().lstrip("\ufeff").strip(): i for i, c in enumerate(head)} if csv_mode else {}
    added, skipped, errors = 0, 0, []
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
async def export_data_sources(request: Request, format: str = "csv", ids: str = "", with_urls: int = 0):
    """站点台账批量导出为 CSV/XLSX（盘点 / 归档 / 交接用）。

    全字段（export.DS_EXPORT_COLS）：名称/主域名/附加授权域/分类/标签/描述/备注/启停 +
    access 传输键拉平（rate/timeout/retry/render/user_agent）+ 记账/时间/计数。

    入口链接：**默认不在本表里**（它是 1:N，塞进「一行一站」会把表撑坏），只给 url_count。
    要连入口链接一起拿 → `with_urls=1`，改出 **zip**：`sites.<fmt>`（就是上面这份，逐字节相同）
    + `entry_links.csv`（全部站点的入口链接，每链接一行 + 站点归属两列）+ README.txt。
    ⚠️ 不勾时输出**逐字节与历史一致** ⇒ 与批量导入的「文件对」契约不受影响。
    （单站入口链接仍可各站 GET .../urls/export 单导，本开关是「一次拿全」的便捷路径。）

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
