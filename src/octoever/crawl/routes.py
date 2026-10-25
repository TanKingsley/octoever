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
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from ..api._shared import read_json_object
from ..api.deps import get_tenant
from ..api.routes_extraction_utils import _log, _require_role
from ..config import settings
from ..utils.generated_data import GENERATED_SENTINEL
from ..utils.module_gate import require_module
from .access import effective_source, site_health_paused  # B 轮：运行源合并 / 站点暂停注解
from .access import site_transport_display  # 已归属源限速回显（源级无该键，读站点档）
from .access import runtime_parse_display  # 详情页解析卡回显（实际生效值 + 逐键出处，只读页口径）
from .compliance import run_auto_check
from .data_source_store import get_data_source_store
from .detect import analyze as detect_analyze
from .detect import recommend_template as detect_recommend
from .engine import (_INCREMENTAL_TYPES, _resolve_fetch_for, _rules_of,
                     extract_embedded_media, run_crawl)
from .fetcher import CrawlFetcher, http_status_hint, legacy_tls_hint
from .handoff import (
    TRIGGER_RUN_STATUSES,
    bind_consumer,
    crawl_candidate_tasks,
    landing_consumer_source_ids,
    landing_consumers,
    list_run_handoffs,
    recent_by_task,
    replay_handoff,
    unbind_consumer,
)
from .link_url_lint import explain_link_url
from .pagination_lint import explain_pagination
from .parser import count_matches
from .quota import QuotaExceeded, daily_pages, used_today
from .redact import redact_source_for_api
from .runner import get_run_progress, get_run_state, launch_run, request_signal
from .runs_store import delete_runs as _delete_runs
from .runs_store import get_run as _get_run
from .runs_store import list_occurrences as _list_occurrences
from .runs_store import list_runs as _list_runs
from .runs_store import sum_runs as _sum_runs
from .security import (
    BlacklistBlocked,
    extract_host,
    find_blacklisted,
    find_internal_targets,
    load_domain_blacklist,
    scope_allows,
    site_fetch_scope,
)
from .selector_lint import lint_parse_selectors, lint_selectors
from .settings import (
    HANDOFF_BATCH_MAX,
    HANDOFF_WAIT_MAX,
    effective_auto_approve,
    effective_extraction_link,
    effective_handoff_window,
    set_auto_approve,
    set_extraction_link,
    set_handoff_window,
)
from .source_store import (
    SOURCE_TYPES,
    STATUS_APPROVED,
    STATUS_AUTO_CHECK,
    STATUS_DRAFT,
    STATUS_PENDING_APPROVAL,
    STATUS_REJECTED,
    _EDITABLE_KEYS,
    _FIELD_RESERVED_NAMES,
    _OUTPUT_CONN_TYPES,
    _normalize_output_conn,
    get_crawl_source_store,
)
from .template_store import get_crawl_template_store
from .templates import TEMPLATES, get_template
from .usage import compute_usage
# P3 试抓预览护栏：每用户限流 / Redis 快照缓存（C2 消费）/ 0 命中归因。
# routes 直接绑定这些符号 → 测试 monkeypatch octoever.crawl.routes.preview_cache_* 即可隔离缓存。
from .preview_cache import cache_key as preview_cache_key
from .preview_cache import preview_cache_get, preview_cache_set
from .preview_cache import verify_cache_get, verify_cache_key, verify_cache_set
from .preview_diagnosis import diagnose_zero_hits
from .preview_limits import RateLimitedError, allow_preview
from .versioning import (
    delete_version as _delete_version,
)
from .versioning import (
    get_version as _get_version,
)
from .versioning import (
    list_versions as _list_versions,
)
from .versioning import (
    restore_version as _restore_version,
)

logger = logging.getLogger(__name__)

# 试抓预览「静态模式」单请求硬预算（PRD P3-④ 10s 超时；引擎逐抓超时另行配置，不在此改）。
# 「渲染模式」走 settings.crawl_preview_render_timeout_seconds（默认 60s，v0.37.2）——JS 动态页坏网络
# 下单页 goto+等数据落地可能数十秒，10s 墙会把「还在等数据」误报成「目标页响应过慢/渲染过重」。
_PREVIEW_TIMEOUT_SECONDS = 10.0

# 试抓预览「浏览器渲染」单页首次加载地板超时（秒，v0.37.2 定 45 → 2026-09-03 用户改 60）：引擎逐页超时 =
# fetch.timeout（源/站点档缺省 15s，engine.py:225），playwright goto(domcontentloaded) 也用它——慢网/head 第三方
# 阻塞脚本让首屏 15s 到不了 DOMContentLoaded 即抛 TimeoutError 整页跳过、产出 0。60s 渲染墙只管整轮
# 不管单页，render_wait 等 networkidle 根本轮不到。此处仅把「本次预览运行」的单页超时垫到地板，
# 不落库、不碰站点/源配置（effective_source 已 deepcopy，改动只作用于本次 run_source）。
_PREVIEW_RENDER_PAGE_TIMEOUT_SECONDS = 60.0

# 🔴 能力闸门（商业分层）：本 router 下**条条属于爬虫**（站点台账是另一个 router，
# 同样纯爬虫），所以整片挂闸是安全的 —— 少数几个能整片挂的地方。
# 对照：routes_query.py 含 /health、routes_extraction_task.py 含 D2 续跑端点，
# 那两处**必须**逐端点挂。
router = APIRouter(prefix="/crawl", tags=["crawl"],
                   dependencies=[Depends(require_module("crawl"))])


def _preview_seed(source: dict) -> str:
    """预览服务端日志用目标 URL（首个种子，截断防单行过长）。"""
    s = ((source.get("seeds") or [None])[0] or "")
    return (s[:80] + "…") if len(s) > 80 else (s or "(无种子)")


def _store():
    return get_crawl_source_store()


# 运行状态（进程内，供 GET /sources 展示）与运行启动器见 crawl/runner.py：
# launch_run 一次运行 = crawl_runs 任务行 + run_crawl + 漂移评估 + 落库/版本快照 + 完成回写。


def _is_super_admin(request: Request) -> bool:
    return request.scope.get("role", "") == "super_admin"


def _require_super_admin(request: Request) -> None:
    if not _is_super_admin(request):
        raise HTTPException(status_code=403, detail="仅超级管理员可执行此操作")


def _validate_source(item: dict, *, lint_selectors: bool = True,
                     validate_output: bool = True) -> None:
    """采集源表单校验（创建/更新共用）。

    `lint_selectors=False` 供**试抓预览**使用：预览是排查通道，选择器写错时更要能跑起来看归因
    （语法错误本身也在预览里如实回传）。若在这里一并 400，草稿一错就连试抓都打不开 —— 把排查回路自己堵死。
    `validate_output=False` 同理：预览/试抓不落库，表名写错不该堵住排查回路（保存时照拦）。
    """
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
    if validate_output:
        # 表名会**裸拼**进 `ALTER TABLE {name}`（见 versioning._TABLE_IDENT_RE）。
        # 保存时就拦：运行时 `safe_table_name` 只会静默回退成源 id，用户在界面上看到的
        # 表名和库里实际写的表对不上，而且要到跑完才在日志里发现。
        out = item.get("output") if isinstance(item.get("output"), dict) else {}
        tt = str(out.get("target_table") or "").strip()
        from .versioning import is_valid_table_name
        if tt and not is_valid_table_name(tt):
            raise HTTPException(
                status_code=400,
                detail=(f"落库表名只能用字母、数字、下划线（当前: {tt!r}）；"
                        "例 crawl_0c1685。留空则由系统按"
                        "「crawl_源ID后6位」自动命名"))
    if lint_selectors:
        # 选择器语法拦截放在保存时（运行时 `_select` 会把异常吞成 0 命中 → 用户只看到"抽不出来"）。
        # 只拦**阻断级**问题（非法表达式 / 引号外全角）；`ok=True` 的警告不拦。详见 selector_lint。
        issues = lint_parse_selectors(item.get("parse"))
        for rule in (item.get("parse_rules") or []):
            if isinstance(rule, dict):
                issues += lint_parse_selectors(rule.get("parse"), where="解析规则")
        if issues:
            raise HTTPException(status_code=400, detail=issues[0])
    # 授权域名可留空 = 不限制域名（引擎 _allowed 空数组全放行）；非空时引擎逐 URL 校验


def _check_template_ref(tenant: str, req: dict) -> None:
    """建源血缘校验：template_id 非空时必须命中内置或本租户用户模板（不存在 → 400）。

    纯血缘引用，只校验存在性，不改变任何运行时行为（不触发重审批）。
    """
    if "template_id" not in req:
        return
    tid = (req.get("template_id") or "").strip()
    if not tid:
        return
    if get_crawl_template_store().resolve(tenant, tid) is None:
        raise HTTPException(status_code=400, detail=f"模板不存在: {tid}")


def _resolve_data_source_link(tenant: str, req: dict, existing: dict | None) -> None:
    """归属数据源联动：采集源归属某数据源时，服务端强制授权域名 = 该站点域名范围
    （主域名 + 站点附加授权域名 extra_domains，JS/API 真实请求扩展域）、校验种子落在此范围内。

    - 未归属（req 无 data_source_id 或为空串）→ 原样返回，允许自由填域名；
    - 归属已停用数据源 → 新建拒绝 / 改同源（现停用）放行（PRD：已有采集源可继续执行）；
    - 必须跑在 _sensitive_changed 之前：强制后的 allowed_domains / 归一化的 data_source_id
      才能被敏感字段比较；老源缺 data_source_id 字段与 "" 等值，不误触发重新审批。
    """
    if "data_source_id" in req:
        ds_id = (req.get("data_source_id") or "").strip()
        req["data_source_id"] = ds_id
    else:
        ds_id = (existing or {}).get("data_source_id") or ""
    if not ds_id:
        return
    ds = get_data_source_store().get(tenant, ds_id)
    if ds is None:
        raise HTTPException(status_code=400, detail="归属数据源不存在")
    if not ds.get("enabled") and (existing is None or (existing.get("data_source_id") or "") != ds_id):
        raise HTTPException(status_code=400, detail="该数据源已停用，不能归属新建采集源")
    # 站点抓取授权范围（服务端强制只读，前端只读提示，此处兜底）。站点开「不限制域名」→
    # site_fetch_scope 返回空列表 = 不限：强置给源后引擎 _allowed 全放行，下面的种子校验也一并放行。
    scope = site_fetch_scope(ds)
    req["allowed_domains"] = scope
    for s in (req.get("seeds") or []):  # 与 compliance._structural_check 同语义
        if not scope_allows(extract_host(s), scope):
            joined = "、".join(scope) or ds.get("domain") or ""
            raise HTTPException(status_code=400,
                                detail=f"种子 URL 不在归属数据源授权域名内（{joined}）：{s}")


# 敏感字段：修改后须重新审批（种子 URL / 授权域名 / 输出目标 / 类型 / 归属数据源 —— 直接决定「爬什么、写哪」）
# respect_robots 自 2026-09-18 起也是**合规闸的开关**（关掉 = 提交时跳过 robots 检查，见 compliance
# 第 3 步），故一并入列：否则一个已批准的源可以把闸静默关掉、而审批痕迹不重走 —— 那正是这个开关
# 从「运行时行为」升级成「审批语义」之后最不能留的口子。
_SENSITIVE_FIELDS = ("seeds", "allowed_domains", "output", "type", "data_source_id", "parse",
                     "respect_robots")
# parse 里**只有**这两个键敏感（v0.67 直连 POST 列表接口）：请求形态决定「这批数据从哪个接口、
# 带什么去取」——改 body 等于换了一个数据来源，且 body 可能带 token，故与 seeds 同口径须重审批。
# **不能**把 parse 整个当敏感块：选择器/翻页/字段天天在调，那样改一个字就触发重审批（同 output
# 只挑 mode/conn 那几个键、不比整块的先例）。
_PARSE_SENSITIVE_KEYS = ("request_method", "request_body")


def _parse_sensitive_key(o) -> dict:
    """parse 的敏感切片（body 原样比 —— 请求体里的空白/换行是用户有意的）。

    method **只区分「是不是 POST」**：存储侧归一后恒为字面 `"GET"`/`"POST"`，而前端 payload 在
    没配过时**根本不带这个键**（`""`）—— 两边都按「非 POST 即空」折叠，否则每次改名保存都会被
    判成敏感字段变化、无端打回 pending_approval（与 output 归一化要挡的是同一类误判）。
    """
    p = o if isinstance(o, dict) else {}
    return {
        "request_method": "POST" if str(p.get("request_method") or "").strip().upper() == "POST" else "",
        "request_body": p.get("request_body") if isinstance(p.get("request_body"), str) else "",
    }
# 产出去向 mode / file_format 也是敏感键：改「落库 or 不落库 or 写文件」直接决定结果去向，
# 已批准源改动需重新审批（与 target_table 等同口径）。
_OUTPUT_SENSITIVE_KEYS = ("target_table", "datasource_id", "conflict_strategy", "mode", "file_format")


def _conn_key(o: dict) -> str:
    """output.conn 的敏感规范键（不含 pass）：db_type 不在白名单/空 → ""；否则 5 键 join。

    与 SourceFormModal.sensitiveChanged 的 _connKey 同口径；比较只判「写哪」，口令轮换不计敏感。
    """
    c = o.get("conn") if isinstance(o, dict) else None
    if not isinstance(c, dict):
        return ""
    t = str(c.get("db_type") or "").strip().lower()
    if t not in _OUTPUT_CONN_TYPES:
        return ""
    return "|".join([
        t,
        str(c.get("host") or "").strip(),
        str(c.get("port") or "").strip(),
        str(c.get("user") or "").strip(),
        str(c.get("db_name") or "").strip(),
    ])


def _sensitive_changed(old: dict, req: dict) -> bool:
    """旧源 vs 新 payload 的敏感字段是否发生变化（列表按集合语义比较，顺序无关）。"""
    for k in _SENSITIVE_FIELDS:
        if k not in req:
            continue
        if k == "output":
            # 旧版源可能无 output 键 → 按默认值归一化再比（前端表单恒发默认 output 块，
            # 否则改个限速也会被误判为敏感字段变化而触发重新审批）；
            # mode 缺省归一化 db、file_format 缺省空串，与 store 侧兜底口径一致。
            def _norm(o: dict) -> dict:
                return {
                    "target_table": (o.get("target_table") or "").strip(),
                    "datasource_id": (o.get("datasource_id") or "").strip(),
                    "conflict_strategy": (o.get("conflict_strategy") or "skip").strip(),
                    "mode": (o.get("mode") or "db").strip().lower(),
                    "file_format": (o.get("file_format") or "").strip().lower(),
                    # 自定义连接目标（去 pass）：改 db_type/host/port/user/db_name 或平台↔自定义
                    # 切换 → 敏感重审批；仅改口令不触发（口令轮换不是「写哪」语义，且 API 恒回显空）。
                    "conn": _conn_key(o),
                }
            a, b = _norm(old.get("output") or {}), _norm(req.get("output") or {})
            # 空表名 = 自动命名：两侧都折算成 `crawl_<源ID后6位>` 再比。
            # ⛔ 别再沿用「空 = 保留旧值」—— 写侧现在会真落空（`_merge_output`），
            # 不折算就会出现「实际换表了却不重审批」的静默口子。
            from .versioning import suggest_table_name
            auto = suggest_table_name(source_id=str(old.get("id") or ""))
            if not a["target_table"]:
                a["target_table"] = auto
            if not b["target_table"]:
                b["target_table"] = auto
            if a != b:
                return True
        elif k == "parse":
            # 只比请求形态那两个键（见 _PARSE_SENSITIVE_KEYS 上方注释）；其余解析键改动不触发。
            if _parse_sensitive_key(old.get("parse")) != _parse_sensitive_key(req.get("parse")):
                return True
        elif k == "respect_robots":
            # 布尔，缺省 True（与 store 落库口径同源：source_store 里 `bool(item.get(..., True))`）。
            # ⚠️ 必须有这个分支 —— 落进最下方那个 `else: # seeds / allowed_domains` 会执行
            # `for x in True` 直接 TypeError（bool 不可迭代），整条保存链路 500。
            if bool(old.get(k, True)) != bool(req.get(k, True)):
                return True
        elif k in ("type", "data_source_id"):
            # 字符串等值比较——不能落进下方列表分支，否则字符串会被逐字符拆
            if (old.get(k) or "") != (req.get(k) or ""):
                return True
        else:  # seeds / allowed_domains
            if sorted(str(x).lower() for x in (old.get(k) or [])) != sorted(str(x).lower() for x in (req.get(k) or [])):
                return True
    return False


def _internal_target_block(req: dict, existing: dict | None) -> None:
    """SSRF 防护：新建 / 修改采集目标指向内网、环回、保留网段 → 400。

    existing 为 None=新建（seeds 与 allowed_domains 全量校验）；为 dict=修改，
    仅校验「确实改动的字段」，让已存在的内网测试源改限速/超时等普通字段不受影响。
    CRAWL_ALLOW_INTERNAL_TARGETS=True 时跳过（自托管合法内网采集）。
    """
    if settings.crawl_allow_internal_targets:
        return
    if existing is None:
        targets = find_internal_targets(req.get("seeds")) + find_internal_targets(req.get("allowed_domains"))
        if targets:
            raise HTTPException(status_code=400,
                                detail="采集目标指向内网/私有网段（SSRF 防护已启用）：" + "、".join(targets[:3]))
        return
    for field in ("seeds", "allowed_domains"):
        if field not in req:
            continue
        old = sorted(str(x).lower() for x in (existing.get(field) or []))
        new = sorted(str(x).lower() for x in (req.get(field) or []))
        if old == new:
            continue
        bad = find_internal_targets(req.get(field))
        if bad:
            raise HTTPException(status_code=400,
                                detail=f"采集目标指向内网/私有网段（SSRF 防护已启用）：{field} "
                                       + "、".join(bad[:3]))


def _blacklist_block(req: dict, existing: dict | None) -> None:
    """全局域名黑名单：新建 / 修改采集目标命中黑名单域 → 400。

    与 SSRF 校验同构：existing 为 None=新建（seeds 与 allowed_domains 全量校验）；
    为 dict=修改，仅校验「确实改动的字段」。黑名单为空 → 直接放行。
    """
    bl = load_domain_blacklist()
    if not bl:
        return
    if existing is None:
        bad = find_blacklisted(req.get("seeds")) + find_blacklisted(req.get("allowed_domains"))
        if bad:
            raise HTTPException(status_code=400,
                                detail="采集目标命中全局域名黑名单：" + "、".join(bad[:3]))
        return
    for field in ("seeds", "allowed_domains"):
        if field not in req:
            continue
        old = sorted(str(x).lower() for x in (existing.get(field) or []))
        new = sorted(str(x).lower() for x in (req.get(field) or []))
        if old == new:
            continue
        bad = find_blacklisted(req.get(field))
        if bad:
            raise HTTPException(status_code=400,
                                detail=f"采集目标命中全局域名黑名单：{field} " + "、".join(bad[:3]))


# ── 爬虫配置（viewer 可读） ──

@router.get("/config")
async def get_crawl_config(request: Request):
    """爬虫运行配置（供前端提示）：快照 TTL、SSRF 开关、全局域名黑名单、闭环联动/审批流有效值等。"""
    _require_role(request, "viewer")
    return {
        "snapshot_ttl_days": settings.crawl_snapshot_ttl_days,
        "allow_internal_targets": settings.crawl_allow_internal_targets,
        "domain_blacklist": load_domain_blacklist(),
        "extraction_link": effective_extraction_link(),
        "auto_approve": effective_auto_approve(),
        # list_page/sitemap 表单「单轮抓取条数」默认与上限（前端 input 回显/钳制用）
        "fetch_limit_default": settings.crawl_fetch_limit_default,
        "fetch_limit_ceiling": settings.crawl_fetch_limit_ceiling,
        # list_page 表单「最大抓取列表页」默认与上限（前端 input 回显/钳制用）
        "list_pages_default": settings.crawl_list_pages_default,
        "list_pages_ceiling": settings.crawl_list_pages_ceiling,
        # 限速默认（前端表单空值/回显用；0=不限速）+ 源内并发档位（运维观测）
        "rate_per_min_default": settings.crawl_rate_per_min_default,
        "crawl_concurrency": settings.crawl_concurrency,
        # 自定义字段禁用名（落库语义列 / 内部键撞名会覆盖，_normalize_fields 保存时**静默丢弃**）：
        # 下发前端供字段表行内红字 + 保存前拦截。**单一事实源在此**，前端不另维护镜像 ——
        # 此前这类名字（如后加的 site_name/site_domain）加进去，前端提示会漏而用户无从察觉。
        "reserved_field_names": sorted(_FIELD_RESERVED_NAMES),
    }


@router.put("/config/extraction_link")
async def set_crawl_extraction_link(req: dict, request: Request):
    """超管运行时切换闭环联动（持久化到 meta 库，重启不丢、即时生效）。"""
    _require_role(request, "viewer")       # 403 兜底（JWT 必需）
    _require_super_admin(request)          # 仅超管可切换
    enabled = bool(req.get("enabled"))
    _log(request, "切换闭环联动开关", f"enabled={enabled}")
    logger.info("[crawl] 超管切换闭环联动 enabled=%s by=%s", enabled,
                request.scope.get("username", ""))
    return {"extraction_link": set_extraction_link(enabled)}


@router.put("/config/auto_approve")
async def set_crawl_auto_approve(req: dict, request: Request):
    """超管运行时切换审批流开关（E4，持久化到 meta 库，重启不丢、即时生效）。"""
    _require_role(request, "viewer")       # 403 兜底（JWT 必需）
    _require_super_admin(request)          # 仅超管可切换
    enabled = bool(req.get("enabled"))
    _log(request, "切换自动审批开关", f"enabled={enabled}")
    logger.info("[crawl] 超管切换自动审批 enabled=%s by=%s", enabled,
                request.scope.get("username", ""))
    return {"auto_approve": set_auto_approve(enabled)}


# ── 下游联动（爬虫 → 提取）────────────────────────────────────────────
# 链路视图只**渲染**后端给的状态与原因，⛔ 前端不另造文案（两处维护必然漂移）。

@router.get("/runs/{run_id}/handoffs")
async def get_run_handoffs(run_id: str, request: Request):
    """某一趟 run 的全部下游回执（链路视图）。

    ⚠️ `run_id` 是**字符串**：连续任务的回执共用常驻父行 id，分不开轮次；
       轮次的精确指针是每条回执的 `snapshot_id`。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    rows = list_run_handoffs(tenant, run_id)
    # 没有任何回执且这趟 run 也不存在 ⇒ 404（只有回执没有 run：run 已被历史清理，
    # 链路仍应可读，返回 200 空壳才是"数据没了还以为没联动过"）
    if not rows and run_id.isdigit() and _get_run(tenant, int(run_id)) is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    return {"run_id": run_id, "handoffs": rows}


@router.get("/sources/{source_id}/consumers")
async def get_source_consumers(source_id: str, request: Request):
    """采集源的「下游联动」块：消费方（landing 任务）+ 每个消费方最近 5 条回执。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    if _store().get(tenant, source_id) is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    consumers = landing_consumers(tenant, source_id)
    recent = recent_by_task(tenant, source_id)
    for c in consumers:
        c["recent"] = recent.get(c["id"], [])
    return {
        "source_id": source_id,
        "consumers": consumers,
        # 「可接入的提取任务」：让用户**在本侧直接选**，⛔ 不必跳到提取模块（2026-10-22）
        "candidates": crawl_candidate_tasks(tenant, source_id),
        # 触发条件是消费端的**规则**，不是本源的配置 ⇒ 如实下发，别让前端猜
        "trigger": {"requires_new_rows": True, "run_statuses": list(TRIGGER_RUN_STATUSES)},
        "window": effective_handoff_window(tenant),
    }


@router.get("/handoff/candidates")
async def get_handoff_candidates(request: Request):
    """可接入的提取任务（**不限采集源**）—— 新建采集源时还没有 id，选择器先用这份。

    与 `GET /sources/{id}/consumers` 里的 `candidates` 同源同形状（`bound` 恒 false）。
    """
    _require_role(request, "viewer")
    return {"candidates": crawl_candidate_tasks(get_tenant(request))}


@router.post("/sources/{source_id}/consumers")
async def add_source_consumer(source_id: str, request: Request):
    """把已有提取任务接为消费方（**跨模块写**：改的是提取任务的 source + 定时）。

    🔴 管理级动作：它会把一个可能正在按日历跑的任务改成事件驱动、并清掉定时设置。
    ⚠️ **不要求源已审批**：新建源是 draft，而用户要求「建源时就先把联动选好」。
       draft/停用的源跑不起来 ⇒ 在审批通过并启用之前，联动**不会触发**（不是错配，
       是"还没到能跑的时候"）；界面据此显示「待审批」。若源被拒，消费方会一直等 ——
       所以详情页对「未审批/未启用 + 有消费方」要出提示，⛔ 不能静默。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    source = _store().get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    body = await read_json_object(request)
    task_id = str(body.get("extraction_task_id") or "").strip()
    if not task_id:
        raise HTTPException(status_code=400, detail="缺少 extraction_task_id")
    try:
        res = bind_consumer(tenant, source_id, task_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _log(request, "接入下游提取任务", f"source={source_id} task={task_id}")
    logger.info("[crawl] 接入消费方 source=%s task=%s by=%s", source_id, task_id,
                request.scope.get("username", ""))
    # 如实回吐源的审批/启用态：未满足时联动**不会触发**，界面要能把这句话说出口
    return {"status": "ok", **res,
            "source_status": source.get("status", ""),
            "source_enabled": bool(source.get("enabled"))}


@router.delete("/sources/{source_id}/consumers/{task_id}")
async def remove_source_consumer(source_id: str, task_id: str, request: Request):
    """解除消费方绑定（只摘掉本源；任务还有别的源就继续消费它们）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    if _store().get(tenant, source_id) is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    try:
        res = unbind_consumer(tenant, source_id, task_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _log(request, "解除下游提取任务", f"source={source_id} task={task_id}")
    return {"status": "ok", **res}


@router.post("/handoffs/{handoff_id}/replay")
async def replay_crawl_handoff(handoff_id: int, request: Request, req: dict | None = None):
    """重放一条联动回执（置回 pending，等下一 tick 重新认领）。

    权限对齐「创建提取任务」= analyst：重放会真的再跑一遍模型、产生成本。
    """
    _require_role(request, "analyst")
    tenant = get_tenant(request)
    res = replay_handoff(tenant, handoff_id, confirm_done=bool((req or {}).get("confirm")))
    if not res.get("ok"):
        err = res.get("error")
        if err == "not_found":
            raise HTTPException(status_code=404, detail="联动回执不存在")
        if err == "in_flight":
            raise HTTPException(status_code=409, detail="该回执正在处理中，不能重放")
        if err == "confirm_required":
            raise HTTPException(
                status_code=400,
                detail="该回执已成功落库，重放会覆盖结果表同 source_ref 的行；请带 confirm 明确确认")
        raise HTTPException(status_code=400,
                            detail=f"当前状态不可重放: {res.get('status') or '未知'}")
    _log(request, "重放联动回执", f"handoff_id={handoff_id} attempts={res.get('attempts')}")
    logger.info("[crawl] 重放联动回执 id=%s by=%s", handoff_id,
                request.scope.get("username", ""))
    return res


@router.get("/config/handoff")
async def get_handoff_config(request: Request):
    """联动合批窗口（租户级有效值 + 取值范围供前端钳制）。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return {
        **effective_handoff_window(tenant),
        "limits": {"min_batch": [1, HANDOFF_BATCH_MAX],
                   "min_wait_seconds": [0, HANDOFF_WAIT_MAX]},
    }


@router.put("/config/handoff")
async def set_handoff_config(req: dict, request: Request):
    """调本空间的合批窗口。

    权限 = 空间管理员（admin）：窗口只影响**本空间**的模型调用节奏与账单，
    与平台级开关（`/config/extraction_link`，超管）不是一回事。
    """
    _require_role(request, "admin")
    tenant = get_tenant(request)
    try:
        win = set_handoff_window(
            tenant,
            min_batch=req.get("min_batch") if "min_batch" in req else None,
            min_wait_seconds=(req.get("min_wait_seconds")
                              if "min_wait_seconds" in req else None),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _log(request, "调整联动合批窗口",
         f"min_batch={win['min_batch']} min_wait_seconds={win['min_wait_seconds']}")
    logger.info("[crawl] 调整联动合批窗口 tenant=%s window=%s by=%s", tenant, win,
                request.scope.get("username", ""))
    return win


@router.get("/quota")
async def get_crawl_quota(request: Request):
    """租户级每日抓取配额用量：{daily_pages, used_today, remaining}。remaining=None=每日无限。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    cap = daily_pages()
    used = used_today(tenant)
    return {
        "daily_pages": cap,
        "used_today": used,
        "remaining": None if cap <= 0 else max(0, cap - used),
        "enabled": cap > 0,
    }


@router.get("/usage")
async def get_crawl_usage(request: Request, page: int = 1, page_size: int = 50):
    """爬虫资源大盘（只读聚合）：近 14 天每日抓取/产出 + 按源排行（分页）+ 快照/原始 HTML 存储占用。"""
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    return compute_usage(tenant, page=page, page_size=page_size)


@router.get("/templates")
async def list_crawl_templates(request: Request):
    """模板市场：内置 preset + 本租户用户模板 合并目录（viewer 可读，用户模板带 builtin:false）。"""
    _require_role(request, "viewer")
    return get_crawl_template_store().catalog(get_tenant(request))


@router.get("/templates/{template_id}")
async def get_crawl_template(template_id: str, request: Request):
    """单个模板详情（内置或用户模板，附 builtin 标志）。"""
    _require_role(request, "viewer")
    t = get_crawl_template_store().resolve(get_tenant(request), template_id)
    if t is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    return t


# ── 解析模板管理（admin 维护，租户级，见 crawl/template_store.py） ──


def _template_not_found_or_builtin(template_id: str) -> HTTPException:
    """删除/编辑用户模板的 404 与「内置只读」区分。"""
    if get_template(template_id) is not None:
        return HTTPException(status_code=400, detail="内置模板为系统只读，不可编辑/删除")
    return HTTPException(status_code=404, detail="模板不存在")


@router.post("/templates")
async def create_crawl_template(req: dict, request: Request):
    """新建用户解析模板（admin）。模板不含种子/域名/落库去向，安全归一化后落 Tenant.config。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    try:
        item = get_crawl_template_store().create(tenant, req, username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if item is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    item["builtin"] = False
    _log(request, "解析模板创建", f"name={item['name']} id={item['id']}")
    return item


@router.put("/templates/{template_id}")
async def update_crawl_template(template_id: str, req: dict, request: Request):
    """更新解析模板。内置 preset id → 仅平台超管做全局覆盖（跨租户生效）；
    否则为用户模板（admin）。白名单顶层键 + source 归一化全量替换。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    if get_template(template_id) is not None:
        if not _is_super_admin(request):   # admin 打内置仍拿「系统只读」（400，保存量口径）
            raise _template_not_found_or_builtin(template_id)
        try:
            item = get_crawl_template_store().update_builtin(template_id, req, username)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if item is None:
            raise HTTPException(status_code=404, detail="模板不存在")
        _log(request, "内置模板全局更新", f"id={template_id}")
        return item
    try:
        item = get_crawl_template_store().update(tenant, template_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if item is None:
        raise _template_not_found_or_builtin(template_id)
    item["builtin"] = False
    _log(request, "解析模板更新", f"id={template_id}")
    return item


@router.delete("/templates/{template_id}")
async def delete_crawl_template(template_id: str, request: Request):
    """删除解析模板。内置 preset id → 仅平台超管全局隐藏（全租户市场消失，全租户被引用 → 409）；
    否则删除用户模板（admin，孤儿守卫只扫本租户）。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    if get_template(template_id) is not None:
        if not _is_super_admin(request):   # admin 打内置仍拿「系统只读」（400，保存量口径）
            raise _template_not_found_or_builtin(template_id)
        try:
            ok = get_crawl_template_store().delete_builtin(template_id)
        except ValueError as e:
            logger.warning("[crawl] 内置模板删除被拒(被引用 409): id=%s by=%s: %s",
                           template_id, request.scope.get("username", ""), e)
            _log(request, "内置模板删除被拒(被引用)", f"id={template_id}")
            raise HTTPException(status_code=409, detail=str(e))
        if not ok:
            raise HTTPException(status_code=404, detail="模板不存在")
        _log(request, "内置模板全局隐藏", f"id={template_id}")
        return {"status": "hidden", "id": template_id}
    try:
        ok = get_crawl_template_store().delete(tenant, template_id)
    except ValueError as e:
        logger.warning("[crawl] 解析模板删除被拒(被引用 409): id=%s tenant=%s by=%s: %s",
                       template_id, tenant, request.scope.get("username", ""), e)
        _log(request, "解析模板删除被拒(被引用)", f"id={template_id} tenant={tenant}")
        raise HTTPException(status_code=409, detail=str(e))
    if not ok:
        raise _template_not_found_or_builtin(template_id)
    _log(request, "解析模板删除", f"id={template_id}")
    return {"status": "deleted", "id": template_id}


@router.post("/templates/{template_id}/duplicate")
async def duplicate_crawl_template(template_id: str, request: Request):
    """复制模板（admin）：源可为内置或本租户用户模板，name 加「（副本）」生成新用户模板。"""
    _require_role(request, "admin")
    tenant = get_tenant(request)
    username = request.scope.get("username", "")
    item = get_crawl_template_store().duplicate(tenant, template_id, username)
    if item is None:
        raise HTTPException(status_code=404, detail="模板不存在")
    item["builtin"] = False
    _log(request, "解析模板复制", f"src={template_id} -> {item['id']}")
    return item


@router.get("/cron/describe")
async def describe_cron_expr(request: Request, expr: str = ""):
    """cron 表达式可视化：人话描述 + 未来 3 次执行时间（与调度器同语义）。"""
    from .cronviz import preview_cron

    _require_role(request, "viewer")
    return preview_cron(expr)


# ── 采集源 CRUD（editor 及以上） ──

@router.get("/sources")
async def list_sources(request: Request):
    """列出当前空间的采集源（含状态，供审批/进度展示；附 run_state 运行状态）。

    viewer 也可读 → 返回前逐源脱敏（fetch 凭据不回显，见 crawl/redact.py）。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    items = _store().list(tenant)
    ds_rows = get_data_source_store().list(tenant)
    ds_map = {d["id"]: d["name"] for d in ds_rows}
    ds_scope = {d["id"]: site_fetch_scope(d) for d in ds_rows}  # 站点实时抓取范围（含附加域；不限制域名 → []=不限）
    ds_by_id = {d["id"]: d for d in ds_rows}
    ds_meta = {}
    for _d in ds_rows:
        _ac = _d.get("access")
        _h = _ac.get("health") if isinstance(_ac, dict) else None
        ds_meta[_d["id"]] = {"health": _h if isinstance(_h, dict) else None}
    consumed_sids = landing_consumer_source_ids(tenant)   # 列表「下游」徽标，一次算全集（防 N+1）
    result = []
    for it in items:
        redacted = redact_source_for_api(it)
        redacted["run_state"] = get_run_state(it["id"])
        redacted["has_consumers"] = it["id"] in consumed_sids
        dsi = (it.get("data_source_id") or "").strip()
        redacted["data_source_name"] = ds_map.get(dsi, "")
        if dsi:
            # 已归属源授权域名随站点实时范围；存储快照仅为历史值，站点改附加域后此处直接反映
            # 当前生效范围，前端锁定展示与实际放行一致。
            # **按站点行存在与否判断，不能用 `or` 回落**：不限制域名时 site_fetch_scope 返回 []，
            # 而 [] 是假值，`or` 会把它当成「没拿到」而回落到开关之前的收紧快照 → 详情页显示
            # 「只授权 example.com」而实际全放行，展示与实际当场打架。
            if dsi in ds_scope:
                redacted["allowed_domains"] = ds_scope[dsi]
            # 已归属源限速等传输值读站点档回显：`_strip_transport` 写入时已把 rate_per_min 等键
            # 从源级 fetch 剥离 → 不回显则前端 `fetch.rate_per_min || 0` 会显示「0 次/分」，
            # 而 0 是合法的「不限速」值，把「站点档接管」误读成「没限速」。站点缺失（悬链）不带。
            if dsi in ds_by_id:
                redacted["site_access"] = site_transport_display(ds_by_id[dsi])
        # B 轮注解：所属站点级反爬暂停（站点健康只读展示，勿把 health 整个回显）
        health = (ds_meta.get(dsi) or {}).get("health")
        paused = bool(health and site_health_paused(health))
        redacted["site_paused"] = paused
        redacted["site_paused_until"] = (health or {}).get("paused_until", "") if paused else ""
        result.append(redacted)
    return result


@router.get("/sources/pending")
async def list_pending(request: Request):
    """超管审批队列：pending_approval 的采集源（带自动检查明细供审阅）。"""
    _require_super_admin(request)
    tenant = get_tenant(request)
    return [redact_source_for_api(it) for it in _store().list_pending(tenant)]


@router.get("/sources/{source_id}")
async def get_source(source_id: str, request: Request):
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    source = _store().get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    redacted = redact_source_for_api(source)
    redacted["run_state"] = get_run_state(source_id)
    ds_rows = get_data_source_store().list(tenant)
    ds_map = {d["id"]: d["name"] for d in ds_rows}
    dsi = (source.get("data_source_id") or "").strip()
    redacted["data_source_name"] = ds_map.get(dsi, "")
    if dsi:
        # 同 list_sources：已归属源授权域名回显站点实时范围（含附加授权域名）。
        # 守卫按站点行存在与否，**不是** `if scope:`—— 不限制域名时 scope 为 []，会被当成
        # 「没拿到」而把开关之前的收紧快照回显出去（同 list_sources 的 `or` 回落，同一个坑）
        _d = next((x for x in ds_rows if x["id"] == dsi), None)
        if _d is not None:
            redacted["allowed_domains"] = site_fetch_scope(_d)
            # 同 list_sources：传输值（限速/超时/重试/渲染）读站点档回显，源级已被 _strip_transport 剥离
            redacted["site_access"] = site_transport_display(_d)
    # B 轮注解：所属站点级反爬暂停（只读展示）
    _d = next((x for x in ds_rows if x["id"] == dsi), None) if dsi else None
    _ac = _d.get("access") if _d else None
    _h = _ac.get("health") if isinstance(_ac, dict) else None
    paused = bool(isinstance(_h, dict) and site_health_paused(_h))
    redacted["site_paused"] = paused
    redacted["site_paused_until"] = (_h or {}).get("paused_until", "") if paused else ""
    if source.get("incremental") and source.get("type") in _INCREMENTAL_TYPES:
        # 持续增量：基线规模供详情页展示「已见 N 条 · 重置基线」（读失败置 0，不挡详情）
        try:
            from .seen_store import count_seen_urls
            redacted["seen_count"] = count_seen_urls(tenant, source_id)
        except Exception:
            redacted["seen_count"] = 0
    # 解析卡只读回显：源级 parse 是快照，实际生效值对归属源来自站点台账、对装配源来自 parse_rules
    # —— 不回显就会「显示的选择器不是真正跑的」（与 site_access 同一处「骗人」）。台账读失败不挡详情。
    # 只挂 get_source 不挂 list_sources：effective_source 每源都要读一次台账，列表路径会退化成 O(N²)。
    try:
        redacted["runtime_parse"] = runtime_parse_display(source, tenant)
    except Exception as exc:
        logger.warning("[crawl] 解析回显计算失败，详情页退回源级展示: tenant=%s source=%s err=%s",
                       tenant, source_id, exc)
    return redacted


def _conn_summary(conn: dict) -> str:
    """连通性测试回显标签（不回明文口令/URL）。sqlite 显示文件路径，其余 host[:port]/db。"""
    t = (conn.get("db_type") or "").strip().lower()
    db = (conn.get("db_name") or "").strip()
    if t == "sqlite":
        return f"SQLite · {db}"
    host = (conn.get("host") or "").strip() or "localhost"
    port = (conn.get("port") or "").strip()
    return f"{t.upper()} · {host}{':' + port if port else ''}/{db}"


def _probe_output_conn(conn: dict) -> tuple:
    """一次性连通探针：建引擎 → SELECT 1。只做预检，不建库/不写数据。

    返回 (ok: bool, ms: int|None, error: str, hint: str)。sqlite 目标文件原本不存在时，
    connect 会落 0 字节空文件 —— 探完删除，不留副作用；目录不存在则正常报「无法打开数据库文件」。
    """
    import os
    import time

    from sqlalchemy import text as _text

    from ..db.connector import DatabaseConnector
    from .persist import _inline_db_url  # conn → 连接串（单点，与写引擎同一 URL 构造）
    created = None
    if (conn.get("db_type") or "").strip().lower() == "sqlite":
        path = (conn.get("db_name") or "").strip()
        created = path if not os.path.exists(path) else None
    engine = None
    try:
        engine = DatabaseConnector(database_url=_inline_db_url(conn)).engine
        t0 = time.monotonic()
        with engine.connect() as c:
            c.execute(_text("SELECT 1"))
        return True, int((time.monotonic() - t0) * 1000), "", ""
    except Exception as e:  # noqa: BLE001 —— 连通性探针：任何失败都转可读错误（截断，不回显明文口令）
        return False, None, str(e)[:200], "检查主机/端口/账号密码/库名，确认目标库在运行且该账号可连"
    finally:
        if engine is not None:
            try:
                engine.dispose()
            except Exception:  # noqa: BLE001
                pass
        if created is not None:
            try:
                os.remove(created)
            except OSError:
                pass


@router.post("/sources/test-connection")
async def test_source_output_connection(req: dict, request: Request):
    """测试采集源「自定义连接」（output.conn，只写不查外部交付库）连通性。

    - 仅预检（SELECT 1），不建库/不写数据/不落库；
    - 权限 editor+：与保存/改 conn 同写面 —— editor 本就能配该 conn 并让引擎真实直写，
      预检只提前暴露连不上，不新增越权面（SSRF 防护不适用 DB 写连接，同 admin test_db_connection 于任意 host 的超管限制不同源）；
    - pass 空 = API 脱敏回传「未改动」：给了 source_id 且存量 conn 同 db_type → 用存量口令预检（不改存储）；
    - 失败 HTTP 200 + ok=False（与 admin test_db_connection 同口径）；错误截断、不回显明文 URL/口令。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    body = req.get("conn") if isinstance(req.get("conn"), dict) else {}
    conn = _normalize_output_conn(body)
    if not conn.get("db_type"):
        raise HTTPException(status_code=400, detail="请先选择数据库类型（仅支持 mysql / postgresql / sqlite）")
    if not (conn.get("db_name") or "").strip():
        raise HTTPException(status_code=400, detail=("请填写数据库文件路径" if conn["db_type"] == "sqlite" else "请填写数据库名"))
    sid = str(req.get("source_id") or "").strip()
    if sid and not (conn.get("pass") or "").strip():
        # 存量口令兜底：编辑态 API 回显 pass 恒空；同目标（db_type 一致）时用已存口令真连
        try:
            src = _store().get(tenant, sid)
        except Exception:  # noqa: BLE001
            src = None
        if isinstance(src, dict):
            s_out = src.get("output") if isinstance(src.get("output"), dict) else {}
            stored = s_out.get("conn") if isinstance(s_out.get("conn"), dict) else {}
            if (stored.get("db_type") or "").strip().lower() == conn["db_type"]:
                conn["pass"] = str(stored.get("pass") or "")
    ok, ms, err, hint = _probe_output_conn(conn)
    if ok:
        return {"ok": True, "ms": ms, "message": f"连接成功（{ms}ms）· {_conn_summary(conn)}"}
    return {"ok": False, "ms": ms, "error": err, "hint": hint}


@router.post("/sources")
async def create_source(req: dict, request: Request):
    """新建采集源（draft 状态，可编辑；提交后才进入审批）。"""
    _require_role(request, "editor")
    tenant = get_tenant(request)
    _validate_source(req)
    _check_template_ref(tenant, req)
    _resolve_data_source_link(tenant, req, None)
    _internal_target_block(req, None)
    _blacklist_block(req, None)
    username = request.scope.get("username", "")
    source = _store().create(tenant, req, username)
    if source is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    _log(request, "采集源创建", f"name={source['name']} id={source['id']}")
    return redact_source_for_api(source)


@router.post("/sources/{source_id}/duplicate")
async def duplicate_source(source_id: str, request: Request, payload: dict | None = None):
    """复制采集源为一条新 draft 源（editor+，与建源同权限面）。

    全量拷贝业务配置 —— **含凭据**。关键在 `_store().get()` 读的是**未脱敏**原源：API 回显经
    `redact.py` 把 cookies/login/proxy/proxies/敏感 headers/output.conn.pass 全抹成空，而写入侧的
    「空值保留」是按 **source_id 回填存量**实现的 —— 新源没有存量可回填，拿脱敏体建源会把凭据
    **永久丢光**。响应仍经 redact_source_for_api，凭据不回流前端。
    body 可选 {name} 覆盖默认「原名（副本）」。

    复制体 = 一次新建，故走与 `create_source` **相同的守卫链**（`create()` 内部同一套 `_normalize_*`
    归一，不另开会漂移的字段清单）。唯一**刻意跳过的是 `_check_template_ref`**：它只校验 template_id
    存在性以防伪造，而复制体的血缘键来自我们自己的 store；原源可能本就带一条失效血缘（模板建源后
    被删），复制不该因此 400 —— 照抄才叫"全部复制过来"。

    `_resolve_data_source_link` 按**站点当前**授权范围重刷 allowed_domains 并校验每个种子；若站点
    范围已收窄到不含原种子则 400（与建源同口径：该源确实已越界）。它改的是本地 req，故必须先过
    守卫再交给 create（不能反过来让 store 重读原源 —— 那样守卫的改写会被丢掉）。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    base = _store().get(tenant, source_id)
    if base is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    # 只搬 _EDITABLE_KEYS（去掉 enabled）—— 该集合恰好等于 _new_source 实际读取的入参集合。
    # 不继承审批态/运行时态：create 会造全新 cs_ id + draft + enabled=False + 重置的运行时字段，
    # 继承 approved 等于绕过审批。
    req = {k: base.get(k) for k in _EDITABLE_KEYS if k != "enabled"}
    req["name"] = ((payload or {}).get("name") or "").strip() or (str(base.get("name") or "") + "（副本）")
    _validate_source(req)
    _resolve_data_source_link(tenant, req, None)
    _internal_target_block(req, None)
    _blacklist_block(req, None)
    source = _store().create(tenant, req, request.scope.get("username", ""))
    if source is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    _log(request, "采集源复制", f"from={source_id} to={source['id']} name={source['name']}")
    return redact_source_for_api(source)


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
    sensitive_edit = False
    if not toggle_only:
        # 归属联动先行：强制授权域名 = 归属数据源主域名，再参与敏感比较/SSRF/黑名单
        _resolve_data_source_link(tenant, req, source)
        # 已批准源被超管编辑：普通字段直接生效（保持 approved+enabled）；
        # 敏感字段（seeds/allowed_domains/output/type/data_source_id）→ 重新走审批，合规不可绕过
        if status == STATUS_APPROVED and _is_super_admin(request):
            sensitive_edit = _sensitive_changed(source, req)
            if not sensitive_edit:
                req["enabled"] = True
        _validate_source(req)
        _check_template_ref(tenant, req)
        _internal_target_block(req, source)
        _blacklist_block(req, source)
    updated = store.update(tenant, source_id, req)
    if updated is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    if sensitive_edit:
        # 保存成功 → 回到 auto_check 重新审批（禁用并清空审批痕迹）→ 同步自动合规检查
        store.submit_reapproval(tenant, source_id)
        fresh = store.get(tenant, source_id)
        try:
            # 整体超时兜底：站点慢/挂起时不让提交请求无限悬挂，超时按未通过拒审
            # B 轮：已归属源探测同走 effective（探测通道 = 运行通道，防「探测 A 代理、运行 B 代理」）
            result = await asyncio.wait_for(
                run_auto_check(effective_source(fresh, tenant)),
                timeout=settings.crawl_auto_check_timeout_seconds,
            )
        except Exception as e:  # 检查器自身异常 / 超时 → 按未通过处理，不让请求悬挂
            logger.exception(f"采集源重新合规检查异常: id={source_id}")
            result = {"ok": False, "items": [{"name": "检查器异常", "ok": False, "detail": type(e).__name__}],
                      "reject_reason": f"自动检查异常: {type(e).__name__}"}
        updated = store.finish_check(tenant, source_id, result)
        # E4 审批流可关：开关开启且自动检查通过 → 直接置 approved（免人工审批）
        if result["ok"] and effective_auto_approve():
            username = request.scope.get("username", "") or "auto"
            updated = store.approve(tenant, source_id, username)
            _log(request, "采集源敏感编辑→自动审批通过（审批流已关）",
                 f"id={source_id} by={username}")
        _log(request, "采集源敏感字段编辑→重新审批",
             f"id={source_id} → {updated['status']}（{'通过自动检查' if result['ok'] else '自动检查未通过'}）")
        return redact_source_for_api(updated)
    # 运行开关（启停 toggle）与全量表单保存分开审计：toggle 只翻转 enabled，
    # 语义=暂停/恢复调度（v0.40 措辞）。此前两者共用一条 generic「采集源更新」，
    # 「谁在何时停了调度」不可查。
    if toggle_only:
        action = "采集源恢复调度" if req.get("enabled") else "采集源暂停调度"
        _log(request, action, f"id={source_id} enabled {bool(source.get('enabled'))}→{bool(req.get('enabled'))}")
        logger.info("[crawl] %s: id=%s enabled %s→%s by=%s", action, source_id,
                    bool(source.get("enabled")), bool(req.get("enabled")),
                    request.scope.get("username", ""))
    else:
        _log(request, "采集源更新", f"id={source_id} status={status}")
    return redact_source_for_api(updated)


@router.post("/sources/{source_id}/run")
async def run_source_now(source_id: str, request: Request, fetch_limit: int | None = None):
    """立即抓取：已批准且启用的采集源后台跑一次 run_crawl + 漂移评估 + 落库/版本快照（不阻塞请求）。

    同源并发守卫（running → 409）；任务行持久化到 crawl_runs（GET /crawl/tasks 可查），
    结果同时通过 GET /sources 的 run_state 查看。
    fetch_limit 缺省 → 用源级配置/全局默认（列表/站点地图前端表单逐源可设「单轮抓取条数」）。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    store = _store()
    source = store.get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    if source.get("status") != STATUS_APPROVED or not source.get("enabled"):
        raise HTTPException(status_code=400, detail="仅已批准且启用的采集源可立即抓取")
    try:
        result = await launch_run(source, tenant, trigger="manual", fetch_limit=fetch_limit)
    except QuotaExceeded as e:
        logger.warning("[crawl] 立即抓取配额耗尽被拒(429): source=%s tenant=%s by=%s: %s",
                       source_id, tenant, request.scope.get("username", ""), e)
        raise HTTPException(status_code=429, detail=str(e))
    except RuntimeError as e:
        logger.warning("[crawl] 立即抓取被拒(409): source=%s tenant=%s by=%s: %s",
                       source_id, tenant, request.scope.get("username", ""), e)
        raise HTTPException(status_code=409, detail=str(e))
    _log(request, "采集源立即抓取", f"id={source_id} fetch_limit={result['fetch_limit']} run_id={result['run_id']}")
    return {"status": "started", "id": source_id, "fetch_limit": result["fetch_limit"], "run_id": result["run_id"]}


@router.post("/sources/{source_id}/resume")
async def resume_source_now(source_id: str, request: Request):
    """手动恢复被反爬自动暂停的采集源（超管专属）：清 anti_crawl 暂停态，冷却期立即解除。

    设计拍板：暂停 = 定时+手动全拦（409）+ 冷却自动恢复 + 超管可手动提前恢复。
    """
    _require_super_admin(request)
    tenant = get_tenant(request)
    store = _store()
    from .anticrawl import resume_source
    updated = resume_source(store, tenant, source_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    _log(request, "恢复反爬暂停源", f"id={source_id}")
    return {"status": "resumed", "id": source_id}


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
    # 连带清该源「已见 URL」基线（crawl_seen 是内部 scratch，删源不留孤儿）
    try:
        from .seen_store import clear_seen_urls
        clear_seen_urls(tenant, source_id)
    except Exception as e:
        logger.warning(f"删除采集源 {source_id} 时清 seen 基线失败: {type(e).__name__}")
    # B5-A③ 删源联动 DROP 落库表（crawl_drop_table_on_source_delete 全局开关，默认关）：
    # 仅 mode==db 源且目标表存在才动作；mode_not_db/table_not_exists 属常态跳过（不告警），
    # 其余原因降级 WARNING 记录，不阻断删源（删源主责已完成，drop 失败可手工处理）。
    if settings.crawl_drop_table_on_source_delete:
        from .persist import drop_source_target_table
        dropped = drop_source_target_table(tenant, source)
        if dropped.get("dropped"):
            logger.info("采集源删除联动 DROP 落库表: source=%s table=%s", source_id, dropped["table"])
        elif dropped.get("reason") not in ("mode_not_db", "table_not_exists"):
            logger.warning("采集源删除跳过联动 DROP: source=%s reason=%s", source_id, dropped.get("reason"))
    _log(request, "采集源删除", f"id={source_id}")
    return {"status": "deleted", "id": source_id}


@router.delete("/sources/{source_id}/seen")
async def reset_source_seen(source_id: str, request: Request):
    """重置增量基线：删除该源全部「已见 URL」→ 下一次运行恢复全量重抓（editor 及以上）。

    增量模式维护动作：站点结构调整/想补抓旧页时一键清基线。不改源配置，不触发重新审批。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    store = _store()
    source = store.get(tenant, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="采集源不存在")
    from .seen_store import clear_seen_urls
    deleted = clear_seen_urls(tenant, source_id)
    _log(request, "重置增量基线", f"id={source_id} cleared={deleted}")
    return {"status": "reset", "id": source_id, "deleted": deleted}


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
        # 整体超时兜底：站点慢/挂起时不让提交请求无限悬挂，超时按未通过拒审
        # B 轮：已归属源探测同走 effective（探测通道 = 运行通道口径）
        result = await asyncio.wait_for(
            run_auto_check(effective_source(submitted, tenant)),
            timeout=settings.crawl_auto_check_timeout_seconds,
        )
    except Exception as e:  # 检查器自身异常 / 超时 → 按未通过处理，不让请求悬挂
        logger.exception(f"采集源合规检查异常: id={source_id}")
        result = {"ok": False, "items": [{"name": "检查器异常", "ok": False, "detail": type(e).__name__}],
                  "reject_reason": f"自动检查异常: {type(e).__name__}"}
    finished = store.finish_check(tenant, source_id, result)
    # E4 审批流可关：开关开启且自动检查通过 → 直接置 approved（免人工审批）
    if result["ok"] and effective_auto_approve():
        username = request.scope.get("username", "") or "auto"
        finished = store.approve(tenant, source_id, username)
        _log(request, "采集源自动审批通过（审批流已关）",
             f"id={source_id} by={username}")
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


@router.post("/validate-selectors")
async def validate_selectors(req: dict, request: Request):
    """选择器**语法**体检（离线，零 IO、不碰目标站）：给编辑器做输入即时的行内提示。

    - 只判**语法**：非法表达式 / 引号外全角字符。语法合法但**匹配不上**的（如 `@class="content"`
      撞真实 class `content mt20`）判不出来，那要走试抓预览的 `selector_hits`；
    - 与运行时同口径（`parser._select` 同分派同异常面），故判定 == 真实运行结果；
    - **不接预览限流**：本端点零网络/DB/Redis IO、不打目标站，而 `preview_limits` 保护的是目标站与预览额度。
      复用预览桶会让用户"打几个字就烧掉 10/min 的探测预算"；真正的护栏是下面的尺寸上限。
    - 响应恒 200 + 逐键结果（不做 `ok` 聚合判失败）：前端按 `results[key].message` 非空即渲染，
      样式由 `ok` 决定（`ok=true` + 有 message = 不阻断的警告）。
    """
    _require_role(request, "editor")
    raw = (req or {}).get("selectors")
    if not isinstance(raw, dict):
        raise HTTPException(status_code=400, detail="selectors 必须为对象（键→选择器文本）")
    if len(raw) > 64:
        raise HTTPException(status_code=400, detail="一次最多校验 64 个选择器")
    # 键值都钳制：本端点无 IO，但入参来自前端逐次输入，不能让它变成内存放大器
    items = {str(k)[:120]: str(v)[:2000] for k, v in raw.items()}
    results = lint_selectors(items)
    return {"ok": all(r["ok"] for r in results.values()), "results": results}


@router.post("/preview-pagination")
async def preview_pagination(req: dict, request: Request):
    """分页模板**配置期预览**：把「这条模板会展开出哪些列表页」提前给用户看（离线，零 IO、不碰目标站）。

    解决两件事：(1) `{n-K}` 的偏移 K 该怎么定 —— 填完即见展开结果，不用自己数站点第 2 页的编号；
    (2) 「模板只有 `{n}` 没有落点」会**静默不翻页**（引擎当 paramJson 解析失败），这里给出诊断。

    - 与运行时同口径：展开直接走 `engine._expand_page_url` / `resolve_list_pages`（**唯一实现**），
      故「预览看到的页」== 引擎在页数预算内会入队的页；但它是**上界**，真实轮次会在空页/404 提前停；
    - **不接预览限流**：本端点零网络/DB/Redis IO、不打目标站，而 `preview_limits` 保护的是目标站与探测额度。
      这里接预览桶会让用户「打几个字就烧掉 10/min」；真正的护栏是下面的尺寸上限；
    - 响应恒 200 + 结构化结果（除角色闸）：前端按 `kind`/`message` 渲染，不靠状态码判成败。
    """
    _require_role(request, "editor")
    seed = str((req or {}).get("seed") or "")[:2000]
    template = str((req or {}).get("template") or "")[:2000]
    return explain_pagination(seed, template, (req or {}).get("max_pages"))


@router.post("/preview-link-url")
async def preview_link_url(req: dict, request: Request):
    """链接正则 + URL 模板**配置期预览**（离线，零 IO、不碰目标站）：填完即见能不能用。

    形制逐字对齐 `/preview-pagination`：判定与运行时共用同一份实现（`parser.link_url_verdict`
    是唯一判据），故「这里说能用」== 「引擎真会启用正则」。

    - `samples` 可选：调用方把页面上真实的锚点属性值贴进来（试抓预览回传的就是这批），
      本端点会**顺带试跑一遍**并回显拼出的 URL —— 一条都不中即判不通过（kind=`no_match`），
      因为那正是最危险的形态：配置看着通过、实跑静默产出 0 条。
    - **不接预览限流**：零网络/DB/Redis IO、不打目标站（同 `/validate-selectors`、`/preview-pagination`），
      真正的护栏是下面的尺寸上限（正则/模板各 2000 字符、样本最多 20 条）。
    """
    _require_role(request, "editor")
    # 只认字符串（同 `source_store._link_url_pair` 的口径）：前端送来的一律是文本域里的字符串，
    # 到这儿还不是字符串说明是接口直调 —— `str()` 会把数字/对象变成另一种东西去判定，给出
    # 与保存后**不一样**的结论，那比不判更坏。非字符串一律当「没填」。
    regex = (req or {}).get("link_url_regex")
    template = (req or {}).get("link_url_template")
    regex = regex[:2000] if isinstance(regex, str) else ""
    template = template[:2000] if isinstance(template, str) else ""
    raw_samples = (req or {}).get("samples")
    samples = []
    if isinstance(raw_samples, list):
        samples = [str(s)[:4000] for s in raw_samples[:20] if isinstance(s, str)]
    return explain_link_url(regex, template, samples or None)


# 逐选择器命中徽标的三项：(选择器键, 中文名, 该选择器作用在哪种样本页)
_PREVIEW_SEL_KEYS = (
    ("selector", "条目选择器", "list"),
    ("title_selector", "标题选择器", "detail"),
    ("content_selector", "正文选择器", "detail"),
    # 附件选择器（v0.63）作用在**详情页**上（与正文同页）—— 数的是它命中几个链接。
    # 命中数不等于「能抽出正文」：候选还要过文档类型筛（网页链接会被跳过），那一步在引擎侧。
    ("attachment_selector", "附件选择器", "detail"),
)


# 「默认抓取字段」开关 → 对应选择器本次**根本没执行**（预览徽标与「验一下」共用一份口径）。
_PV_FLAGS = (
    ("include_title", "title_selector", "标题"),
    ("include_content", "content_selector", "正文"),
)


def _preview_off_keys(run_source: dict) -> set[str]:
    """本次被「默认抓取字段」关掉、因而不会执行的选择器键。

    api 源没有标题选择器（表单也不显示该勾选）⇒ include_title 对它不适用。
    """
    p = run_source.get("parse") if isinstance(run_source.get("parse"), dict) else {}
    off: set[str] = set()
    for fk, sk, _label in _PV_FLAGS:
        if fk == "include_title" and run_source.get("type") == "api":
            continue
        if p.get(fk, True) is False:
            off.add(sk)
    return off


def _preview_run_source(req: dict, tenant: str) -> dict:
    """把**表单草稿**变成预览/验一下共用的可运行源（含站点档合并与 force_render 覆盖）。

    🔴 `/preview` 与 `/verify-selectors` **必须**走这一份：渲染方式、站点档合并、渲染页超时地板
    任何一处两边不一致，都会让「验一下」的样本页与试抓预览不是同一份（一个 0 命中、一个命中）。
    """
    # 归属数据源联动先于其余校验：归一 data_source_id → 禁用源 400 → 强置 allowed_domains=[ds.domain]
    # → 校验种子在其域内。与正式运行授权口径一致，后续 SSRF/黑名单/种子校验看到的都是强制后的域名。
    _resolve_data_source_link(tenant, req, None)
    # 预览**不做**选择器语法拦截：草稿写错时更要能跑起来看归因（错误本身回传在 selector_hits 里）
    _validate_source(req, lint_selectors=False, validate_output=False)
    _internal_target_block(req, None)
    _blacklist_block(req, None)
    source = {"id": "preview", "status": "approved", "enabled": True, **req}
    # B 轮：预览若已归属站点 → 传输字段按**已存站点档**运行（探测通道 = 运行通道口径），
    # 会话凭据仍取表单刚填的（ephemeral 源）；preview 直接 rate_per_min=0 不限速小样本。
    run_source = effective_source(source, tenant)
    force_render = str((req.get("force_render") or "")).strip()
    run_source = dict(run_source)
    run_source["fetch"] = dict(run_source.get("fetch") or {})
    if force_render in ("playwright",):
        # 调试期强制覆盖：_TRANSPORT_KEYS 含 render，归属源会被站点档冲成默认空；
        # 此处合并后再置位（浅拷贝，不动站点 access 配置）。
        run_source["fetch"]["render"] = force_render
    else:
        # v0.88 入口链接级渲染覆盖：站点档可能被某条链接声明改掉（关 → 开，或开 → 关）。
        # 预览只抓本次种子这一页，把**该种子的生效 render** 提回 fetch 上，让限流桶、
        # 缓存 key、超时墙与 0 命中归因都按真实方式算 —— 否则「链接开了渲染」的预览会
        # 按静态桶限流、按静态墙 10s 超时（渲染页 10s 常打不完），面板还会说「没请求渲染」。
        _seed = _preview_seed(run_source)
        _eff_render, _ = _resolve_fetch_for(_seed, run_source["fetch"], _rules_of(run_source))
        if _eff_render != str(run_source["fetch"].get("render") or "").strip():
            run_source["fetch"]["render"] = _eff_render
    # v0.37.2+：browser 预览单页超时地板（当前 60s）。引擎逐页超时 = fetch.timeout（缺省 15s），
    # 慢网/阻塞脚本会让 playwright goto 15s 内到不了 DOMContentLoaded → TimeoutError 整页跳过产出 0。
    # 仅本次探测运行垫高（effective_source 已 deepcopy，不影响站点/源配置）。
    if ((run_source.get("fetch") or {}).get("render") or "").strip() == "playwright":
        _fetch_cfg = run_source.get("fetch")
        if not isinstance(_fetch_cfg, dict):
            _fetch_cfg = {}
            run_source["fetch"] = _fetch_cfg
        try:
            _cur_timeout = float(_fetch_cfg.get("timeout"))
        except (TypeError, ValueError):
            _cur_timeout = 0.0
        if not _cur_timeout or _cur_timeout < _PREVIEW_RENDER_PAGE_TIMEOUT_SECONDS:
            _fetch_cfg["timeout"] = _PREVIEW_RENDER_PAGE_TIMEOUT_SECONDS
    return run_source


def _count_selector_on_page(body: str, page_url: str, key: str,
                            selector: str) -> tuple[int | None, str]:
    """在**给定样本页**上数一个选择器的命中数 —— 预览徽标与「验一下」的唯一计数实现。

    计数走 `count_matches`（与运行时 `_select` 同分派同异常面）；**无效选择器返回 `None` 而非 0**
    —— "配置写错"与"页面里没有"给用户的下一步动作完全相反，不能合并成同一个 0。
    """
    n, err = count_matches(body, selector)
    if err:
        return n, f"选择器无效：{err}"
    if n == 0:
        # v0.72：附件选择器 0 命中 **不等于**「附件收不到」—— 地址可能只写在页面 JS 的媒体
        # 数组里（TRS/汇岚模板，DOM 由 `document.write` 现拼），那条路与选择器**并列**。
        # 不给这条提示的话，用户会照着一个其实跑得通的 0 去改选择器（湖北事故的同族假信号）。
        embedded = extract_embedded_media(body, page_url) if key == "attachment_selector" else []
        return 0, (f"样本页上 0 命中（但页面 JS 内嵌数组里有 {len(embedded)} 个文档链接，"
                   f"引擎会照收 —— 选择器只用来启动附件链路）" if embedded
                   else "样本页上 0 命中")
    return n, ""


def _preview_selector_hits(req_parse: dict, stats: dict, off_keys: set) -> list[dict]:
    """试抓预览：逐选择器在**服务端真实样本页**上数命中（调试面板徽标的数据源）。

    为什么必须服务端算：面板此前拿 iframe 本地 DOM 数（浏览器 querySelector/evaluate），与运行时的
    lxml 是**两套引擎**，判据可能不一致；且 iframe 里只有列表页 —— `title_selector`/`content_selector`
    作用在**详情页**上，那页 body 根本不在 iframe 里。2026-09-11 湖北事故正是「本地看着没问题、
    服务端 0 命中」，故徽标必须换成服务端口径。

    样本页严格分开：`selector` 数列表页 `first_html`，标题/正文数详情页 `detail_html`（混用恒 0）。
    计数走 `parser.count_matches`（与 `_select` 同分派同异常面）；**无效选择器返回 `None` 而非 0** ——
    "配置写错"与"页面里没有"给用户的下一步动作完全相反，不能显示成同一个 0。

    `off_keys` = 本次被「默认抓取字段」开关关掉的键 → 该字段根本没跑，如实说明，免得读成选择器坏了。
    """
    # 列表页样本：Jpage 派生成功时引擎另存了「条目抽取**实际用的**那份 body」（派生虚拟列表文档）。
    # 必须优先用它数条目选择器 —— 数在原始 first_html 上会显示「条目选择器 0 命中」，而引擎其实
    # 从派生文档里抽到了 N 条（湖北事故的镜像形态）。未派生时回落一份原始字节，行为逐字节不变。
    list_html = str(stats.get("list_parse_html") or stats.get("first_html") or "")
    list_url = str(stats.get("list_parse_url") or stats.get("first_url") or "")
    det_html, det_url = str(stats.get("detail_html") or ""), str(stats.get("detail_url") or "")
    # parse_used 每个 stage 只取首行（同一次预览里同 stage 的生效选择器恒定，多行是逐 URL 重复）
    row_of: dict[str, dict] = {}
    for row in (stats.get("parse_used") or []):
        if isinstance(row, dict) and row.get("stage") and row["stage"] not in row_of:
            row_of[row["stage"]] = row
    req_parse = req_parse if isinstance(req_parse, dict) else {}

    out: list[dict] = []
    for key, label, stage in _PREVIEW_SEL_KEYS:
        draft = str(req_parse.get(key) or "").strip()
        eff = str((row_of.get(stage) or {}).get(key) or "").strip() or draft
        body, page_url = (det_html, det_url) if stage == "detail" else (list_html, list_url)
        item = {"key": key, "label": label, "page": stage, "url": page_url,
                "selector": eff, "source": str((row_of.get(stage) or {}).get("source") or ""),
                "count": None, "error": "",
                # 草稿≠生效（站点台账/入口链接覆盖了源级）：另数一份草稿的，免得用户拿自己填的那个
                # 去解释服务端的 0 —— 这正是本次事故的形状（本地草稿看着没问题、服务端按台账抽 0）
                "draft": draft, "used": False, "draft_count": None, "draft_error": ""}
        if key in off_keys:
            item["error"] = "该字段本次未抓取（「默认抓取字段」未勾选）—— 选择器未执行"
        elif not body:
            item["error"] = "本次未抓到样本页（重试，或把抓取条数调大）"
        elif not eff:
            item["error"] = "未配置选择器（走回退链）"
        else:
            item["used"] = eff != draft
            # 判据只在服务端算（前端不镜像判定），这里只把计数与文案回传。
            item["count"], item["error"] = _count_selector_on_page(body, page_url, key, eff)
            if item["used"] and draft:
                dn, derr = count_matches(body, draft)
                item["draft_count"] = dn
                item["draft_error"] = f"选择器无效：{derr}" if derr else ""
        out.append(item)
    return out


def _preview_jpage(stats: dict) -> dict | None:
    """Jpage 内嵌列表派生结果（仅识别成功时非 None）——面板据此改渲染派生 DOM 并出提示条。

    为什么必须回传派生文档而不是只回一个布尔：面板 iframe 渲染的是**原始 HTML**，而管线在渲染前
    会剥掉所有 `<script>`（见 PreviewDebugPanel.sanitizeHtml）——Jpage 页在面板里必然是一片空白列表区，
    选择器高亮永远出不来。把派生文档交给面板渲染，高亮与命中口径才对得上。
    `html` 上限沿用 `_RAW_MAX_BYTES`（引擎侧已截断）。**不覆盖 payload 的 `html`**（那是原始页基准）。
    """
    html = str(stats.get("list_parse_html") or "")
    if not html:
        return None
    return {"records": int(stats.get("list_parse_records") or 0),
            "url": str(stats.get("list_parse_url") or ""),
            "html": html}


def _preview_link_url(stats: dict) -> dict | None:
    """链接正则的**落地情况**（仅用户配了正则时非 None）——面板据此显示「正则抽到 N 条 / 另有 M 条走 href」。

    ⚠️ 这是**已抓页面上的实测**（引擎写 `stats["link_url_stats"]`），**不是配置判据**：配置语法对不对
    由 `/preview-link-url` 判（零 IO）。两者刻意分开 —— 一个答「配得对不对」，一个答「在这页上真中了几条」，
    合起来才是 `matched==0` 那条阻断结论的全貌。
    """
    s = stats.get("link_url_stats")
    if not isinstance(s, dict) or not s.get("configured"):
        return None
    return {"matched": int(s.get("matched") or 0),
            "by_regex": int(s.get("by_regex") or 0),
            "by_fallback": int(s.get("by_fallback") or 0)}


@router.post("/preview")
async def preview_crawl(req: dict, request: Request, fetch_limit: int = 5):
    """试抓预览：按当前表单配置小样本抓取，返回样例条目 + 过程日志，供校验选择器。

    - 不落库、不写快照、不写原始 HTML 到盘/库、不触发漂移、不限速（小样本显式操作）；
      首页原始 HTML **仅内存回传**（`html`/`html_url`，编辑器可见，供调试面板 iframe 渲染 + 选择器高亮），
      且与引擎解析同一份字节 → 高亮与命中严格对应；
    - 抓取/解析逻辑与正式采集完全一致（run_crawl preview=True）；
    - SSRF 防护同新建：目标指向内网/私有网段直接 400；全局域名黑名单同拦截；
    - 可选 `force_render`（白名单 "playwright"）：**调试期临时覆盖**本次渲染方式——在 effective_source
      站点档合并之后强制写入 fetch.render（仅本次 preview，不改站点 access 配置）；属编辑器手动探针语义。
    - P3 护栏（本端点内全部落地）：每用户限流（静态 10/min · 渲染 3/min，超限 HTTP 429 + Retry-After）
      → Redis 5min 快照缓存（同「租户+用户+URL+规则+渲染」命中直接复用上次 ok 结果，响应带 `cached:true`；
      命中同样消耗一次预览额度，防高频打缓存穿透真抓；body `no_cache:true`=手动强抓：忽略快照读取、真打
      目标页，仍写快照，`no_cache` 不进缓存 key）→ 超时硬墙（静态 10s；渲染 60s 默认，env
      `crawl_preview_render_timeout_seconds` 可调）→ 0 命中 `diagnosis` 归因
      （blocked / no_content / render_degraded / other + `suggests_render`）。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    username = request.scope.get("username") or ""
    fetch_limit = max(1, min(int(fetch_limit), 10))  # 与 run 一致钳制，缓存 key 同口径
    run_source = _preview_run_source(req, tenant)
    # 实际生效渲染方式（effective 合并 + force_render 之后）——限流 / 缓存 key / 诊断同口径
    render_mode = ((run_source.get("fetch") or {}).get("render") or "").strip()
    uses_render = render_mode == "playwright"
    logs: list[str] = []

    def emit(level: str, msg: str) -> None:
        logs.append(f"{level} {msg}")

    # P3-② 每用户限流：静态 10/min；渲染请求同时占渲染桶（3/min）。429 在 run try 之外抛出——
    # 不被下方通用 except 吞成 ok:False，也不进缓存。
    try:
        allow_preview(tenant, username, uses_render=uses_render)
    except RateLimitedError as e:
        raise HTTPException(status_code=429, detail=e.message,
                            headers={"Retry-After": str(int(e.retry_after))})
    # P3-③ Redis 5min 快照缓存：命中直接复用上次 ok 结果，不再真抓目标页。
    # 手动「重新抓取」（面板 no_cache=true）= 强制真抓：跳过快照读取、真打目标页，仍写快照。
    # no_cache 不参与缓存 key（_stable_config 只抽固定字段子集）→ 与自动请求同 key，绕读不污染缓存。
    preview_key = preview_cache_key(tenant, username, req, fetch_limit, render_mode)
    no_cache = bool(req.get("no_cache") or False)
    cache_hit = None if no_cache else preview_cache_get(preview_key)
    if isinstance(cache_hit, dict) and cache_hit.get("ok"):
        cache_hit["cached"] = True
        logger.info("试抓预览[缓存命中] user=%s mode=%s url=%s —— 5min 快照直接复用，未真抓",
                    username, render_mode, _preview_seed(run_source))
        return cache_hit
    if no_cache and preview_cache_get(preview_key):
        # 有快照但被手动强抓越过：单独落一行，避免排障时误以为又复用了旧结果
        logger.info("试抓预览[强制真抓] user=%s mode=%s url=%s —— 手动重抓：忽略 5min 快照，真打目标页",
                    username, render_mode, _preview_seed(run_source))

    # 配置自查提示：源配置把「标题 / 正文」关掉（默认抓取字段未勾选）时，产出里对应字段恒为空，
    # 表现与「选择器写错」**完全一致**（实测踩过：用户以为"不勾选"= 改用自定义选择器，结果选择器
    # 整段不执行）。预览本就是校验选择器的地方，最该在此说清。正式运行**不打**——只抓 URL 是合法
    # 配置，逐轮告警会刷屏。判定式与引擎读开关的口径逐字一致（parse_cfg.get(k, True) is not False）。
    # 标题仅非 api 源可配（表单对 api 隐藏该勾选）→ 提示同步只提可操作的那项。
    # 用户**草稿**值（req 原文）与 run_source 的 effective 值可能不同（站点台账/入口链接覆盖）——
    # 命中徽标要两个都给：服务端按生效值数、并对草稿值另数一份（draft_*）。
    _pv_req_parse = req.get("parse") if isinstance(req.get("parse"), dict) else {}
    _pv_off_keys = _preview_off_keys(run_source)
    # v0.70 起附件与正文**解绑**：正文关不再等于附件不下载（见 engine 的 `_attachment_text_for`），
    # 故这里**不能**再把 attachment_selector 一并归入 off —— 那会把一个真的跑过、真的 0 命中的
    # 附件选择器标成「未执行」，用户照着假信号去改引擎里其实生效的配置。
    _pv_off = [label for _fk, sk, label in _PV_FLAGS if sk in _pv_off_keys]
    if _pv_off:
        emit("WARN", f"本源已关闭「{'」「'.join(_pv_off)}」抓取（默认抓取字段未勾选）——"
                     "对应字段将恒为空、其选择器不会执行；如需请在「默认抓取字段」勾选后重试")

    stats: dict = {"fetched": 0}
    # P3-④ 超时硬墙按模式取：静态 10s（httpx 快，命中即知）；渲染走 settings
    # crawl_preview_render_timeout_seconds（默认 60s，v0.37.2）——JS 动态页坏网络/重页面本就该给足时间，
    # 10s 墙会把「还在等数据落地」误报成超时。渲染墙仍被每用户渲染限流(3/min)与并发(≤5)约束，非无上限。
    wall = float(getattr(settings, "crawl_preview_render_timeout_seconds",
                         _PREVIEW_TIMEOUT_SECONDS)) if uses_render else _PREVIEW_TIMEOUT_SECONDS
    _t0 = time.monotonic()
    # 服务端日志：每次预览开始落一行（模式/渲染等待/墙/URL）——排障时一眼看到「这次到底有没有真发请求」
    logger.info("试抓预览[开始] user=%s mode=%s render_wait=%s wall=%.0fs limit=%d url=%s",
                username, render_mode, (run_source.get("fetch") or {}).get("render_wait", ""),
                wall, fetch_limit, _preview_seed(run_source))
    try:
        # 超时按「超时失败」回（wait_for 取消 run_crawl，其 finally 兜底关 fetcher；
        # 中途已 emit 的日志保留在 logs 里，随响应返回供排查）
        items = await asyncio.wait_for(
            run_crawl(run_source, emit_log=emit, tenant_id=tenant, fetch_limit=fetch_limit,
                      rate_per_min=0, stats=stats, preview=True),
            timeout=wall)
    except asyncio.TimeoutError:
        logger.warning("试抓预览超时（>%.0fs 耗时%.1fs）: tenant=%s user=%s render=%s url=%s",
                       wall, time.monotonic() - _t0, tenant, username, render_mode,
                       _preview_seed(run_source))
        hint = ("渲染页在预算内仍未等到稳定 DOM——目标站过重/坏网络，可把面板「渲染等待」调大后重试；"
                "或该页永不空闲（长轮询/直播），属渲染方案覆盖不到的形态") if uses_render else "目标页响应过慢或渲染过重"
        return {"ok": False,
                "message": f"试抓预览超时（超过 {wall:.0f}s）：{hint}；已返回中途日志供排查",
                "fetched": stats.get("fetched", 0), "count": 0, "items": [],
                "html": stats.get("first_html", ""), "html_url": stats.get("first_url", ""),
                "logs": logs[-50:], "parse_used": stats.get("parse_used") or [],
                # 超时也可能已抓到列表页(甚至详情页) → 照样给出命中数，别让面板白屏
                "selector_hits": _preview_selector_hits(_pv_req_parse, stats, _pv_off_keys),
                "jpage": _preview_jpage(stats),
                "link_url": _preview_link_url(stats),
                "render_used": bool(stats.get("render_used")),
                "render_degraded": bool(stats.get("render_degraded"))}
    except Exception as e:  # noqa: BLE001 —— 预览边界：引擎异常统一兜底为可展示的 {ok:False}
        logger.warning(f"试抓预览异常: {type(e).__name__}: {e}")
        return {"ok": False, "message": str(e), "fetched": stats.get("fetched", 0),
                "count": 0, "items": [], "html": "", "html_url": "",
                "logs": logs[-50:], "parse_used": stats.get("parse_used") or [],
                "selector_hits": [],
                "jpage": None,  # 异常时连 stats 都未必完整，不硬凑（面板按空数组不渲染徽标）
                "link_url": _preview_link_url(stats),
                "render_used": bool(stats.get("render_used")),
                "render_degraded": bool(stats.get("render_degraded"))}
    payload = {
        "ok": True,
        "fetched": stats.get("fetched", 0),
        "count": len(items),
        # 自定义字段（parse.fields）平铺在 item 里 → 剥核心键后按 {字段名: 值} 透出给面板
        "items": [{"url": it.get("_url", ""), "title": it.get("_title", ""),
                   "content": (it.get("content") or "")[:300],
                   "fields": {k: str(v)[:200] for k, v in it.items()
                              if k not in ("ref", "content", "_url", "_title", "_crawled_at") and v}}
                  for it in items],
        "html": stats.get("first_html", ""),
        "html_url": stats.get("first_url", ""),
        "logs": logs[-50:],
        # 本次实际生效的解析 + 出处（engine._note_parse_used，仅 preview 记）——面板要与用户草稿
        # 并排比对「为什么抽不出正文」：这一项是服务端真正用的选择器及其来自站点规则还是源级；
        # 与它配套的命中数在下面的 `selector_hits`（v0.52 起徽标改吃服务端计数，不再用 iframe 本地 DOM）。
        # 注意：preview_cache_key 抽的是 req 的固定字段子集，不含站点台账 parse_default —— 缓存命中
        # 时本项与同批 items/html **同源同版本**（不自相矛盾）；站点改了规则想立刻看新值 → 面板
        # 「重新抓取」(no_cache=true) 绕过即可。不把台账并进缓存 key：会打掉既有快照命中率。
        "parse_used": stats.get("parse_used") or [],
        # 逐选择器**服务端真实命中数**（面板徽标的数据源，v0.52）：按样本页（列表/详情）分开数，
        # 走 count_matches（== 运行时判据）。⚠️ `detail_html` 只在本函数内消费，**绝不进 payload**——
        # 它上限 2MB 且与 `html` 高度重复，塞进去会让 Redis 快照值翻倍。
        "selector_hits": _preview_selector_hits(_pv_req_parse, stats, _pv_off_keys),
        # Jpage 内嵌列表派生结果（None = 未识别）。面板据此渲染派生 DOM 并出提示条。
        "jpage": _preview_jpage(stats),
        # 链接正则落地情况（None = 没配正则）。**实测值**：命名以 matched 为准（去重前的命中数），
        # 面板说「正则抽到 N 条」就念它，别拿 by_regex 去说 —— 后者会被同 URL 去重吃掉。
        "link_url": _preview_link_url(stats),
        # v0.88 本次**实际**渲染态（引擎按逐 URL 生效值置位）：面板显示「已渲染 / 静态 /
        # 渲染已降级」。降级 = 请求了浏览器但环境没装 playwright，此时空壳源码的 0 命中
        # 不该归因到选择器。缓存会带同一份值（缓存 key 含生效 render_mode）。
        "render_used": bool(stats.get("render_used")),
        "render_degraded": bool(stats.get("render_degraded")),
    }
    # P3-⑤ 0 命中归因（仅 ok 且 count==0）：面板空态直接展示 diagnosis.message
    if len(items) == 0:
        payload["diagnosis"] = diagnose_zero_hits(stats=stats, logs=logs, render_requested=uses_render)
    # 仅 ok 结果落缓存（超时/异常不缓存——失败快照不该被 5min 内的重试复用）
    preview_cache_set(preview_key, payload)
    logger.info("试抓预览[完成] user=%s mode=%s fetched=%s items=%s 耗时=%.1fs url=%s",
                username, render_mode, stats.get("fetched", 0), len(items),
                time.monotonic() - _t0, _preview_seed(run_source))
    return payload


_VERIFY_FETCH_LIMIT = 3  # 「验一下」单次样本预算：列表页 + 少量详情页，不必跑满预览的 5


def _verify_selector_results(req_parse: dict, samples: dict, off_keys: set,
                             src_type: str = "") -> dict:
    """「验一下」的逐键计数：**只数草稿值**（用户问的是"我填的这个行不行"）。

    与试抓预览的 `selector_hits` 不同，这里不返回 draft/used 双计 —— 草稿≠生效的归因留在
    试抓预览（那里才有站点台账合并后的 effective 值）。
    """
    req_parse = req_parse if isinstance(req_parse, dict) else {}
    list_html = str(samples.get("list_html") or "")
    list_url = str(samples.get("list_url") or "")
    det_html = str(samples.get("detail_html") or "")
    det_url = str(samples.get("detail_url") or "")

    def _row(key: str, stage: str, selector: str) -> dict:
        body, page_url = (det_html, det_url) if stage == "detail" else (list_html, list_url)
        item = {"count": None, "error": ""}
        if key in off_keys:
            item["error"] = "该字段本次未抓取（「默认抓取字段」未勾选）—— 选择器未执行"
        elif not body:
            # 单页/api 源根本没有「列表阶段」⇒ 条目选择器不适用，别写成"重试"（那是让用户做无用功）
            item["error"] = ("本类型源不抓列表页 —— 该选择器不适用"
                             if stage == "list" and src_type in ("single_page", "api")
                             else "本次未抓到样本页（重试，或把抓取条数调大）")
        elif not selector:
            item["error"] = "未配置选择器（走回退链）"
        else:
            item["count"], item["error"] = _count_selector_on_page(body, page_url, key, selector)
        return item

    out: dict[str, dict] = {}
    for key, _label, stage in _PREVIEW_SEL_KEYS:
        out[key] = _row(key, stage, str(req_parse.get(key) or "").strip())
    # 自定义字段：`fields.<i>` 与语法体检同键面（后端只当不透明键）。空选择器不出现 ——
    # 输入框旁本来就不该有可点的「验一下」（没有东西可验）。
    for i, f in enumerate(req_parse.get("fields") or []):
        if not isinstance(f, dict):
            continue
        selector = str(f.get("selector") or "").strip()
        if selector:
            out[f"fields.{i}"] = _row("fields", "detail", selector)
    return out


@router.post("/verify-selectors")
async def verify_selectors(req: dict, request: Request):
    """选择器**匹配级**校验（「验一下」按钮）：拿真实样本页数命中，就地回三态。

    与 `POST /crawl/validate-selectors` 的分工：那个判**语法**（零 IO、逐键防抖）；本端点判
    「语法合法但在真实页面上中不中」—— 广西事故那种 `//div[class="x"]`（`class` 被当成子元素名）
    语法永远判不出来。⛔ **不接保存闸门**：把"能不能保存"绑架在目标站可用性上，站点一挂用户
    连配置都改不了。0 命中只是**提示**，不是判决（JS 渲染源在静态探测下天然 0 命中）。

    P3 护栏与 `/preview` 同源：同一份 `_preview_run_source`（站点档合并 + force_render + 渲染页
    超时地板）、同一个限流桶。**一个刻意偏离**：先查缓存、只有真要打站才记限流 —— 本功能的
    全部意义就是"改一个字点一次"，缓存命中零请求却扣额度会让 10/min 几下烧光、特性等于不可用。
    ⚠️ 后人别照 `/preview` 的"先记限流再查缓存"顺手对齐。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    username = request.scope.get("username") or ""
    run_source = _preview_run_source(req, tenant)
    render_mode = ((run_source.get("fetch") or {}).get("render") or "").strip()
    uses_render = render_mode == "playwright"
    req_parse = req.get("parse") if isinstance(req.get("parse"), dict) else {}
    off_keys = _preview_off_keys(run_source)

    # 🔴 缓存 key **剥掉选择器键**（`verify_cache_key`）：改一个字点一次必须复用样本页。
    verify_key = verify_cache_key(tenant, username, req, _VERIFY_FETCH_LIMIT, render_mode)
    samples = verify_cache_get(verify_key)
    cached = isinstance(samples, dict) and bool(samples.get("ok"))
    if not cached:
        # 先查缓存、命中则完全不打站（因此也**不**消耗限流额度，见 docstring 的刻意偏离）。
        try:
            allow_preview(tenant, username, uses_render=uses_render)
        except RateLimitedError as e:
            raise HTTPException(status_code=429, detail=e.message,
                                headers={"Retry-After": str(int(e.retry_after))})
        stats: dict = {"fetched": 0}
        wall = float(getattr(settings, "crawl_preview_render_timeout_seconds",
                             _PREVIEW_TIMEOUT_SECONDS)) if uses_render else _PREVIEW_TIMEOUT_SECONDS
        _t0 = time.monotonic()
        logger.info("选择器校验[开始] user=%s mode=%s wall=%.0fs limit=%d url=%s",
                    username, render_mode, wall, _VERIFY_FETCH_LIMIT, _preview_seed(run_source))
        try:
            await asyncio.wait_for(
                run_crawl(run_source, emit_log=lambda _lvl, _msg: None, tenant_id=tenant,
                          fetch_limit=_VERIFY_FETCH_LIMIT, rate_per_min=0, stats=stats,
                          preview=True),
                timeout=wall)
        except asyncio.TimeoutError:
            logger.warning("选择器校验超时（>%.0fs）: tenant=%s user=%s mode=%s url=%s",
                           wall, tenant, username, render_mode, _preview_seed(run_source))
            return {"ok": False, "cached": False, "fetched": stats.get("fetched", 0),
                    "message": f"选择器校验超时（超过 {wall:.0f}s）—— 目标站过慢或渲染过重，请稍后重试"}
        except Exception as e:  # noqa: BLE001 —— 探测边界：异常统一转可展示的 {ok:False}
            logger.warning(f"选择器校验异常: {type(e).__name__}: {e}")
            return {"ok": False, "cached": False, "fetched": stats.get("fetched", 0),
                    "message": str(e)}
        # 只缓存**瘦样本**（不含 html 全量/items/logs）：这是与 preview_cache 分开命名空间的原因，
        # 否则每次命中都要反序列化 ≤2MB 的 payload。
        samples = {
            "ok": True,
            "fetched": stats.get("fetched", 0),
            "list_html": str(stats.get("list_parse_html") or stats.get("first_html") or ""),
            "list_url": str(stats.get("list_parse_url") or stats.get("first_url") or ""),
            "detail_html": str(stats.get("detail_html") or ""),
            "detail_url": str(stats.get("detail_url") or ""),
        }
        verify_cache_set(verify_key, samples)
        logger.info("选择器校验[完成] user=%s mode=%s fetched=%s 耗时=%.1fs url=%s",
                    username, render_mode, samples["fetched"],
                    time.monotonic() - _t0, _preview_seed(run_source))
    return {"ok": True, "cached": cached, "fetched": samples.get("fetched", 0),
            "results": _verify_selector_results(req_parse, samples, off_keys,
                                                str(run_source.get("type") or ""))}


@router.post("/detect")
async def detect_crawl(req: dict, request: Request):
    """URL 自动识别（简单模式，E3）：抓一次目标页，返回类型 / 标题 / 推荐模板。

    - 不落库、不写原始 HTML、不限速、不消费配额；抓取/解析判定是轻量只读探测；
    - SSRF / 全局域名黑名单与新建同口径（400）；重定向链黑名单由 CrawlFetcher 兜底；
    - 抓取失败 / HTTP 4xx/5xx 返回 `{ok: False, message}`（HTTP 200，前端就地展示）。
    """
    _require_role(request, "editor")
    url = str((req or {}).get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="url 不可为空")
    if not re.match(r"^https?://", url):
        raise HTTPException(status_code=400, detail="仅支持 http/https URL")
    _internal_target_block({"seeds": [url], "allowed_domains": []}, None)
    _blacklist_block({"seeds": [url], "allowed_domains": []}, None)
    try:
        fetcher = CrawlFetcher(timeout=8.0, retries=1, blacklist=load_domain_blacklist())
        try:
            status, body = await fetcher.fetch(url)
        finally:
            await fetcher.close()
    except BlacklistBlocked as e:
        logger.warning(f"自动识别命中黑名单 {url}（→ {e.host}）")
        return {"ok": False, "message": f"目标域名命中全局域名黑名单（{e.host}）"}
    except Exception as e:  # noqa: BLE001 —— 探测端点边界：抓取失败统一兜底为可展示的 {ok:False}，不向上抛
        logger.warning(f"自动识别抓取失败 {url}: {type(e).__name__}: {e}")
        # 老式 TLS 服务端：原始 SSL 串对用户完全不可读，换成「该开哪个开关」的人话
        hint = legacy_tls_hint(str(e))
        if hint:
            return {"ok": False, "message": hint, "legacy_tls": True}
        return {"ok": False, "message": f"抓取失败：{str(e)[:200]}"}
    if status >= 400:
        # 单发出口：一次只回一条，放完整人话（含排查建议）；表里没有的码回落裸码
        return {"ok": False, "status": status,
                "message": f"目标页返回 {http_status_hint(status) or f'HTTP {status}'}"}
    info = detect_analyze(url, status, body)
    template_id = detect_recommend(info["domain"], info["type"], info["title"])
    tpl = get_template(template_id) if template_id else None
    return {
        "ok": True,
        "url": url,
        "status": status,
        "domain": info["domain"],
        "title": info["title"],
        "type": info["type"],
        "stats": info["stats"],
        "template_id": template_id,
        "template_name": (tpl or {}).get("name"),
    }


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
    # content_crypt（v0.41）：data 快照行正文为压密信封，此处是「人类读出口」→ 统一解密还原
    # （legacy 明文行 / 非密文格直通）。restore/deliver/as-of 走 _get_version 之外原样拷贝，不解。
    if ver.get("data"):
        from .content_crypt import decrypt_rows_human  # lazy：仅带 data 的详情返回才引

        ver["data"] = decrypt_rows_human(ver["data"])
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


# ── 任务历史（crawl_runs 持久化） ──

def _live_overlay(it: dict) -> None:
    """running 任务的实时进度覆盖。

    DB fetched/produced 只在收尾回写，running 期间用引擎进程内实况（runner._run_state）覆盖。
    - 普通行 / occurrences 账本轮：直接覆盖 fetched/produced（账本轮是"一次执行"，进度属本轮）；
    - 持续任务父行（continuous、非账本轮）：**累计值不覆盖**（那才是用户看的总量），本轮实况放
      round_live；账本轮进度记在父 run_id 下 → 按 round_of 找父 run_id 取实况。
    """
    if not it or it.get("status") != "running":
        return
    pid = int(it.get("round_of") or it.get("id") or 0)
    p = get_run_progress(pid)
    if not p:
        return
    it["live"] = True  # 前端识别「实时值」，进度数字带脉动等动效
    if it.get("continuous") and not it.get("round_of"):
        it["round_live"] = {"fetched": int(p.get("fetched") or 0),
                            "produced": int(p.get("produced") or 0)}
    else:
        it["fetched"] = int(p.get("fetched") or 0)
        it["produced"] = int(p.get("produced") or 0)


@router.get("/tasks")
async def list_crawl_tasks(request: Request, page: int = 1, page_size: int = 20,
                           source_id: str = "", status: str = "", time: str = "",
                           view: str = ""):
    """任务历史列表（started_at 倒序），服务端分页 + 过滤。

    - page / page_size：分页（page_size 上限 500），返回 {items, total} 信封
    - source_id：按采集源过滤（空 = 全部）
    - status：running / success / partial / empty / error / cancelled / paused（空 = 全部）
    - time：1h / 24h / 7d（按 started_at 最近 N 小时）或 YYYY-MM-DD（该自然日，空 = 全部）
    - view：默认 lines = 持续任务父行单行视图（continuous 行带 rounds 累计/最近一轮终局）；
      view=runs = **occurrences**（非 continuous 行 ∪ 账本轮，每条=一次执行）——近期事件线 /
      热力图 / 按源明细读 occurrences，避免把父行累计当单次执行。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    view = (view or "").strip().lower()
    sums = None
    if view == "runs":
        items, total = _list_occurrences(tenant, source_id.strip() or None, page=page,
                                         page_size=page_size, status=status.strip(),
                                         time_range=time.strip())
    else:
        items, total = _list_runs(tenant, source_id.strip() or None, page=page, page_size=page_size,
                                  status=status.strip(), time_range=time.strip())
        # 工具栏汇总：整段筛序的抓取页/产出条总和（与列表 parent-row 视图同口径，不随分页截断）
        fetched, produced = _sum_runs(tenant, source_id.strip() or None,
                                      status=status.strip(), time_range=time.strip())
        sums = {"fetched": fetched, "produced": produced}
    # 运行中任务行实时进度覆盖（_live_overlay：父行累计不动、本轮进 round_live；账本轮直接覆盖）
    for it in items:
        _live_overlay(it)
    return {"items": items, "total": total, "page": max(1, int(page)),
            "page_size": max(1, min(int(page_size), 500)), "sums": sums}


@router.get("/tasks/{run_id}")
async def get_crawl_task(run_id: int, request: Request):
    """任务详情（含 failed_urls 失败 URL 样本）。

    持续任务父行（continuous=1）：status/时间/fetched/produced=最近一轮终局，另带 rounds 累计数
    与 live/round_live（运行中）。账本轮（occurrence）无独立详情，其归属父行由此端点按 run_id 查。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    run = _get_run(tenant, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    _live_overlay(run)
    return run


@router.post("/tasks/batch-delete")
async def batch_delete_crawl_tasks(payload: dict, request: Request):
    """批量删除任务历史记录（editor+，与手动终止同级权限；字面路径先于 {run_id} 单段路由）。

    删 crawl_runs 台账行 + **级联删该任务的留存快照（crawl_versions）与导出产物文件**
    （见 runs_store.delete_runs）；**落库的业务表数据不动**，抓取原始 HTML 因无法按 run 归属
    也不动（只受 raw_retention_days TTL 与删源联动）。
    body: {ids: [int, ...]}（上限 500）。运行中的任务跳过不删（返回 skipped_running，前端提示），
    **在用的持续任务父行**（源仍 approved+enabled）跳过不删（返回 skipped_continuous，前端提示
    先停用/删源再清理）；终局行（success / partial / empty / error / cancelled / paused）删除。
    不存在/非本租户 id 幂等忽略。
    返回 {deleted, skipped_running, skipped_continuous, snapshots, artifacts}。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    try:
        ids = [int(i) for i in ((payload or {}).get("ids") or [])]
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="ids 必须是整数数组")
    if not ids:
        raise HTTPException(status_code=400, detail="请选择要删除的任务")
    res = _delete_runs(tenant, ids[:500])
    _log(request, "批量删除任务记录",
         f"count={res['deleted']} snapshots={res['snapshots']} artifacts={res['artifacts']} "
         f"skipped_running={len(res['skipped_running'])} "
         f"skipped_continuous={len(res['skipped_continuous'])}")
    return res


@router.get("/tasks/{run_id}/export")
async def export_crawl_task(run_id: int, request: Request, max_rows: int = 10000, format: str = "csv"):
    """任务结果导出：落库表（target_table）或留存快照 → CSV/XLSX 下载。

    - target_table 非空：读业务表。持续任务父行落库 = 逐轮累积的整份 → 整表导出即整份累积；
    - target_table 空（output.mode=none/file）：单次任务从最近留存快照生成；**持续任务父行**
      每轮留存快照只含本轮行 → 全量快照按 source_ref 合成整份累积后渲染（本轮就是"把增量并进去再导出"）；
    - 无留存/空 → 400（保 test_export_guards）；
    - format: csv|xlsx（默认 csv）；CSV 带 BOM + Excel 公式注入防护；
    - **有单元格超 32767 字（Excel 单元格硬上限）或该轮含附件原件 → 自动改出 zip**
      （表格 + content/*.txt 完整正文 + attachments/* 原件），否则单文件；两条来源合进同一个
      zip，不会套娃。附件原件已过 TTL 被清理时该格标注、表格照常导出。扩展名以服务端
      Content-Disposition 为准，前端勿写死。

    不再「file artifact 命中先取现成文件」：产物是跑时按旧口径生成的，直接回吐会把超长挤串行、
    被 openpyxl 静默截断的文件原样发给用户。改为一律从行重建（成本可忽略，且顺带修掉陈旧产物）。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    run = _get_run(tenant, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if run.get("status") == "running":
        raise HTTPException(status_code=409, detail="任务仍在运行中，结束后再导出")
    fmt = (format or "csv").strip().lower()
    if fmt not in ("csv", "xlsx"):
        fmt = "csv"
    from .export import build_rows_export, table_rows

    if run.get("target_table"):
        from ..db.tenant_connector import get_connector

        engine = get_connector(tenant, run.get("datasource_id") or None).engine
        rows = table_rows(engine, run["target_table"], max_rows=max_rows)
        if rows is None:
            raise HTTPException(status_code=404, detail=f"落库表 {run['target_table']} 不存在")
        base = f"task_{run_id}_{run['target_table']}"
    elif run.get("continuous"):
        # 持续任务父行未落库：留存快照每轮一份、只含本轮行 → 全量按 source_ref 合成整份累积
        from .versioning import all_snapshots_for_task, merge_rows_by_ref

        row_buffer: list[dict] = []
        for _snap in all_snapshots_for_task(tenant, str(run_id)):
            row_buffer.extend(_snap.get("data") or [])
        rows = merge_rows_by_ref(row_buffer)
        if not rows:
            raise HTTPException(status_code=400, detail="该持续任务未落库且无留存数据，无可导出的数据")
        base = f"task_{run_id}"
    else:
        # 单次未落库任务：从留存快照导出
        from .versioning import latest_snapshot_for_task

        snap = latest_snapshot_for_task(tenant, str(run_id))
        if snap is None:
            raise HTTPException(status_code=400, detail="该任务未落库且无留存数据，无可导出的数据")
        rows = snap.get("data") or []
        if not rows:
            raise HTTPException(status_code=400, detail="该任务留存快照为空，无可导出的数据")
        base = f"task_{run_id}"

    # 附件原件随行交付：注入按租户定位的解析器（export.py 自己不碰磁盘）。三条取数路径都靠
    # 「附件文件」列里的定位符定位原件 —— 合并快照会剥掉 `_attach` 内部键、落库表也没有它，
    # 故那列是唯一可用的线索。原件已被 TTL 清理时解析器返回 None，导出降级标注、不 500。
    from .artifacts import attachment_resolver

    content, ext = build_rows_export(rows, fmt, attach_resolver=attachment_resolver(tenant))
    media = {
        "csv": "text/csv; charset=utf-8",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "zip": "application/zip",
    }[ext]
    fname = f"{base}.{ext}"
    _log(request, "导出任务结果", f"run_id={run_id} fmt={fmt} ext={ext} "
                                    f"table={run.get('target_table') or '(留存)'} bytes={len(content)}")
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@router.get("/tasks/{run_id}/delivery")
async def get_run_delivery(run_id: int, request: Request):
    """跑后投放元数据：run 是否已落库 + 留存快照 + 源产出去向 mode/文件产物状态。

    viewer 可读（供任务面的「推送落库/导出」按钮状态判断）；mode 从留存快照的脱敏源配置读，
    旧源快照无 mode → ""（前端按「已落库与否」呈现）。持续任务父行未落库时每轮留存快照只含
    本轮行 → 按累积合并行数报 retained（导出/推送的那份才是用户可消费的整份），file artifact
    只含最近一轮，父行视图下不再单列。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    run = _get_run(tenant, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    from .versioning import all_snapshots_for_task, latest_snapshot_for_task, merge_rows_by_ref

    cumulative = bool(run.get("continuous")) and not bool(run.get("target_table"))
    retained = None
    mode = ""
    default_format = "csv"
    if cumulative:
        # 持续父行未落库：合并累计行数 = 留存快照并集（跨轮按 source_ref 去重后的整份）
        buffer: list[dict] = []
        snaps = all_snapshots_for_task(tenant, str(run_id))
        for _snap in snaps:
            buffer.extend(_snap.get("data") or [])
        if snaps:
            merged = merge_rows_by_ref(buffer)
            last = snaps[-1]
            retained = {"id": last["id"], "row_count": len(merged),
                        "snapshot_at": last["snapshot_at"]}
            out = (last.get("config") or {}).get("output") or {}
            mode = (out.get("mode") or "").strip().lower()
            default_format = (out.get("file_format") or "csv").strip().lower()
            if default_format not in ("csv", "xlsx"):
                default_format = "csv"
    else:
        snap = latest_snapshot_for_task(tenant, str(run_id))
        if snap:
            retained = {"id": snap["id"], "row_count": snap["row_count"],
                        "snapshot_at": snap["snapshot_at"]}
            out = (snap.get("config") or {}).get("output") or {}
            mode = (out.get("mode") or "").strip().lower()
            default_format = (out.get("file_format") or "csv").strip().lower()
            if default_format not in ("csv", "xlsx"):
                default_format = "csv"
    artifact = None
    if mode == "file" and retained and not cumulative:
        from .artifacts import resolve_run_artifact

        # 超长正文的产物是 zip（见 export.build_rows_export）→ 配置格式没命中时按 zip 再找一次
        f = (resolve_run_artifact(tenant, run_id, default_format)
             or resolve_run_artifact(tenant, run_id, "zip"))
        artifact = {
            "format": (f.suffix.lstrip(".") if f else default_format),
            "exists": f is not None and f.exists(),
            "name": f.name if f else "",
            "size": (f.stat().st_size if f and f.exists() else 0),
        }
    return {
        "run_id": run_id,
        "status": run.get("status") or "",
        "produced": run.get("produced") or 0,
        "rounds": run.get("rounds") or 0,
        "landed": bool(run.get("target_table")),
        "target_table": run.get("target_table") or "",
        "datasource_id": run.get("datasource_id") or "",
        "retained": retained,
        # 无留存快照的**原因**（empty = 正常有快照 / 还没跑完）。UI 原先只会猜「可能产出为空」，
        # 而 produced>0 却无快照时那句猜测正好是错的（运行 210：上海源产出 144 行，快照因负载
        # 148MB 超 MySQL max_allowed_packet 写失败，界面只说「可能产出为空」）。
        # 判据全是本端点自己拿得到的事实，不新增存储、不做推测。
        "retained_missing": "" if retained else _no_retained_reason(run),
        "mode": mode,
        "default_format": default_format,
        "artifact": artifact,
    }


def _no_retained_reason(run: dict) -> str:
    """没有留存快照时的一句话。**两个消费方共用同一份实现**：

    - `get_run_delivery` 的 `retained_missing`（给投放弹窗看）；
    - 快照端点的 `reason`（给 `agent/tools.py::_crawl_run_snapshot` **原话转述**给模型）。

    三档，按「本端点知道的事实」分，不猜：
    - 还在跑 → 快照在收尾时才写；
    - 产出 0 → 确实没有可留存的行（回填 `target_table` 但空产出的 db 模式也走这一档）；
    - 有产出却查不到快照 → 写快照那一步**没写进去**，**或者**快照已过保留期被清理。

    ## 🔴 第三档为什么列两个候选、而不是判出「到底是哪一种」

    本端点**没有**「这一轮曾经存在过快照」这个事实（要它就得新增存储），而拿
    `finished_at` 反推也不成立：8 天前跑的那轮**同样可能当天就写失败** ⇒ 反推出的仍是猜。
    所以两个候选**并列**给出，并把各自的证据分开写：

    | 候选 | 证据在哪 |
    |---|---|
    | 写快照时失败 | `record_snapshot` 按设计把异常降级成一条 **WARNING** 不冒泡（不阻断抓取），run 行看着是成功的 ⇒ 那条 WARNING 是唯一出口 |
    | 已过保留期被清理 | 快照 TTL `crawl_snapshot_ttl_days`（默认 2 天，`cleanup_expired_versions` 每日删）⇒ **删得无痕**，只在 INFO 留一行，**没有 WARNING** |

    🔴 ⛔ 别把「服务端日志有对应 WARNING」写成**无条件**成立 —— 过期那条路上没有 WARNING，
    原样写出来等于**把人指向一个不存在的日志行**（本档改动前的写法就是这个毛病）。

    ## 🔴 建议那句按 `target_table` 分叉

    **没落库**才提「重跑」（那是拿到数据的唯一路子）；**已落库**时重跑只是再花一次
    **不可撤销的配额**，而内容本来就能查（`sql_query` 直接读表）⇒ 那一支指向查表。

    ⚠️ 这两支由本函数产出、经 `_crawl_run_snapshot` 原话转述 ⇒ ⛔ **别在工具侧再纠正一遍**
    （两份文案会漂；本档改动前工具侧那句「上面那句『可重跑本任务』本次不适用」就是因此删掉的）。
    """
    if (run.get("status") or "") == "running":
        return "任务仍在运行中，快照在收尾时写入。"
    if not (run.get("produced") or 0):
        return "本轮产出 0 行，没有可留存的数据。"
    head = (f"本轮产出 {run['produced']} 行，但留存快照查不到："
            "可能写快照时失败了（服务端日志有对应 WARNING，常见原因是正文过大超出 MySQL "
            "max_allowed_packet），也可能已过保留期被清理（默认保留 7 天，删得无痕、不留 WARNING）。")
    if run.get("target_table"):
        return (f"{head}本轮数据**已落库**到 {run['target_table']} ⇒ 要读它请直接查表"
                "（`sql_query`），⛔ 不要为此重跑本任务。")
    return f"{head}需要这份数据的话，可以重跑本任务。"


#: 本端点是「**给模型读的输出面**」（唯一消费方 = agent 的只读工具 `crawl_run_snapshot`）。
#: 🔴 单格上限刻意**远小于** `export.CELL_LIMIT`(32767)：快照单格实测最大 ~382KB
#: （见 `versioning.list_versions` 的注释），而这里要过**回环**再进**模型上下文** ⇒
#: 必须在源头切掉，否则几十 MB 会先在 Python 侧撑爆内存与带宽、把回环内层 30s 顶穿，
#: 而症状只是「偶发超时」（本仓记过档的那类无指向故障）。
#: 被截断的格**就地标注**（照 `export._clamp_cell` 的同一写法）+ 另回一个计数 ⇒ ⛔ 绝不静默截断。
_SNAPSHOT_CELL_MAX = 2000
#: 单页行数上限（默认 20）。分页是本端点存在的一半理由：快照可以有几千行。
_SNAPSHOT_PAGE_MAX = 50


def _snapshot_columns_of(rows: list) -> list[str]:
    """列集 = `versioning.snapshot_columns`（唯一实现，落库建列/导出/恢复共用）。

    ⛔ **别在这里写第二份**：这里的列与落库建出来的列、导出文件里的列必须是同一套，
    否则「模型看到的列」与「表里的列」会静默漂开（本仓有前例）。
    """
    from .versioning import snapshot_columns

    return snapshot_columns([r for r in rows if isinstance(r, dict)])


def _clamp_snapshot_cell(s: str) -> str:
    """超 `_SNAPSHOT_CELL_MAX` ⇒ 截断并标注原始长度（同 `export._clamp_cell` 的写法）。"""
    if len(s) <= _SNAPSHOT_CELL_MAX:
        return s
    tail = f"…[已截断，原始 {len(s)} 字]"
    return s[: _SNAPSHOT_CELL_MAX - len(tail)] + tail


def _snapshot_page(rows: list, offset: int, limit: int) -> tuple[list, int]:
    """取一页并逐格截断；返回 `(页, 被截断的格数)`。

    顺带剥掉 `_` 前缀内部键（`_crawled_at` 等）与 `id` —— 与 `merge_rows_by_ref` 逐字**同口径**
    （⛔ 不自己写一套：两个路径产出的行必须长得一样，否则"用 offset 翻到第 2 页"会换一套列），
    快照时间由响应的 `snapshot_at` 承载。
    """
    page: list = []
    clamped = 0
    for row in rows[offset:offset + limit]:
        if not isinstance(row, dict):
            continue
        out: dict = {}
        for k, v in row.items():
            if str(k).startswith("_") or k == "id":
                continue
            if isinstance(v, str) and len(v) > _SNAPSHOT_CELL_MAX:
                out[k] = _clamp_snapshot_cell(v)
                clamped += 1
            else:
                out[k] = v
        page.append(out)
    return page, clamped


@router.get("/tasks/{run_id}/snapshot")
async def get_run_snapshot(run_id: int, request: Request, offset: int = 0, limit: int = 20):
    """某轮 run 快照的**行**（分页 + 逐格截断，只读）。供 agent 的只读工具读。

    与 `GET /tasks/{run_id}/delivery` 的既有语义**逐条对齐**（⛔ 不造第二份口径）：
    - 「一条 run 可能有两行快照（收尾留存 + 跑后推送落库）」→ `latest_snapshot_for_task`；
    - 「持续任务父行未落库 ⇒ 各轮快照合并整份」→ `all_snapshots_for_task` + `merge_rows_by_ref`；
    - 「没有快照的**原因**」→ `_no_retained_reason` 原样复用（三档，按事实分）。

    与 `delivery` 的三处**刻意不同**：
    1. 没有快照时回 **200 + `available=false` + `reason`**（不是 404）：原因按事实下发，
       调用方才有话可转述；404 只留给「run 不存在 / 不是本空间」。
    2. 返回的是**带 data 的行**，因此必须分页 + 逐格截断（见 `_SNAPSHOT_CELL_MAX`）。
       ⛔ 别把 agent 的读面接到 `GET /versions/{id}` 上：那条返回**未截断**的整份，
       单格可到几百 KB，过回环必被顶穿。
    3. `available` 的判据是「**有没有那条快照行**」而不是「有没有行」。
       ⚠️ 现查：这两件事在既定写面下**恰好同义** —— `versioning.record_snapshot` 对
       `rows=[]` 是**直接返回 None**（`if not source_id or not rows: return None`），
       全仓也**只有那一处**会造 `CrawlVersion` 行 ⇒ 「有快照行」必然意味着「那一轮有产出」，
       `available=true 且 total=0` **不可达**。保留这一档只是**防御**（别让一行脏数据变成
       500），⛔ 别把它当"另一种正常态"去写文案。

    正文解密：与 `GET /versions/{id}` 同为「读出口」⇒ 同一个 `decrypt_rows_human`。
    content_crypt 是**静态存储**加密、不是出境口径（已核：提取链路走
    `extraction/engine_sources.py` 的 `run_crawl` 拿的是内存明文 items 再喂 LLM）⇒
    不解密的话，开了 content_crypt 的源只会拿到密文信封，这个工具就是坏的。
    """
    _require_role(request, "viewer")
    tenant = get_tenant(request)
    run = _get_run(tenant, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    from .versioning import (all_snapshots_for_task, latest_snapshot_for_task,
                             merge_rows_by_ref)

    limit = max(1, min(int(limit or 0), _SNAPSHOT_PAGE_MAX))
    offset = max(0, int(offset or 0))

    cumulative = bool(run.get("continuous")) and not bool(run.get("target_table"))
    rows: list = []
    version_id, snapshot_at, source_name = 0, "", run.get("source_name") or ""
    rounds, merged = 0, False
    if cumulative:
        snaps = all_snapshots_for_task(tenant, str(run_id))
        if snaps:
            buffer: list = []
            for _snap in snaps:
                buffer.extend(_snap.get("data") or [])
            rows = merge_rows_by_ref(buffer)
            last = snaps[-1]
            version_id, snapshot_at = last["id"], last["snapshot_at"]
            source_name = last.get("source_name") or source_name
            rounds, merged = len(snaps), True
    else:
        snap = latest_snapshot_for_task(tenant, str(run_id))
        if snap:
            rows = snap.get("data") or []
            version_id, snapshot_at = snap["id"], snap["snapshot_at"]
            source_name = snap.get("source_name") or source_name
            rounds = 1

    if rows:
        from .content_crypt import decrypt_rows_human  # lazy：仅带行的返回才引（同 versions/{id}）

        rows = decrypt_rows_human(rows)

    total = len(rows)
    page, clamped = _snapshot_page(rows, offset, limit)
    # 解不开的格（换钥/损坏）在 `decrypt_text` 里是「WARN + 原密文返回」⇒ 这里如实数出来。
    # ⛔ 不数的话模型会把 base64 信封当正文读并照着它下结论（最坏是引用一串乱码当引文）。
    cipher_cells = 0
    if page:
        from .content_crypt import PREFIX as _CRYPT_PREFIX

        cipher_cells = sum(
            1 for r in page for v in r.values()
            if isinstance(v, str) and v.startswith(_CRYPT_PREFIX)
        )
    return {
        "run_id": run_id,
        "status": run.get("status") or "",
        "source_name": source_name,
        "target_table": run.get("target_table") or "",
        "landed": bool(run.get("target_table")),
        # 「持续任务 + 已落库」时上面走的是**非累计**分支 ⇒ 这里只有**最近一轮**快照
        # （累计整份在业务表里）。调用方据此才说得清"这不是全量"，⛔ 别让模型自己猜。
        "continuous": bool(run.get("continuous")),
        "produced": run.get("produced") or 0,
        "version_id": version_id,
        "snapshot_at": snapshot_at,
        "rounds": rounds,
        "merged": merged,
        "available": bool(version_id),
        "reason": "" if version_id else _no_retained_reason(run),
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(page),
        "truncated": offset + len(page) < total,
        # 列集复用 `versioning.snapshot_columns`（跳过 `_` 前缀内部键与 id）—— 与落库建列、
        # 导出**同一份实现**。按**整份**算而不是按当前页：翻页时列名必须稳定。
        "columns": _snapshot_columns_of(rows),
        "cell_max": _SNAPSHOT_CELL_MAX,
        "cells_truncated": clamped,
        "cells_ciphertext": cipher_cells,
        "rows": page,
    }


@router.post("/tasks/{run_id}/deliver/db")
async def deliver_run_to_db(run_id: int, req: dict, request: Request):
    """跑后推送落库：把未落库 run 留存的行写到指定数据源库表，回填 run 行并记具体投放快照。

    body: {datasource_id?, target_table?, conflict_strategy?}
    - datasource_id 空 = 空间默认库；非空须存在于 ds_* 台账（防拼错静默落默认库）；
    - target_table 空 = 自动命名 `crawl_<源ID后6位>`（与落库/读路径同一口径）；
    - 持续任务父行（continuous=1）未落库：各轮留存快照只含本轮行 → 按 source_ref 合成整份累积
      后整份推送（一次性物化快照；之后 output=none/file 的新轮仍走留存，如需再次推送须先删表归零）；
    - 守卫：404 → running 409 → 已落库 400 → 无留存 400 → ds 不存在 400；
    - 推送成功：restore/as-of/版本列表可用，run 落库表列/NL2SQL 深链随之出现。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    from ..db.tenant_connector import get_connector
    from ..utils.datasource_store import get_datasource_store
    from .persist import _field_types_from, write_rows_to_table
    from .runs_store import update_run_delivery
    from .versioning import (latest_snapshot_for_task, record_snapshot, safe_table_name,
                             suggest_table_name)

    run = _get_run(tenant, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if run.get("status") == "running":
        raise HTTPException(status_code=409, detail="任务仍在运行中，结束后再推送落库")
    if run.get("target_table"):
        raise HTTPException(status_code=400, detail=f"该任务已落库（{run['target_table']}），无需重复推送")

    # 持续任务父行未落库：留存快照每轮一份、只含本轮行 → 全量按 source_ref 合成整份累积后推送；
    # 单次任务：最近留存快照即整份。push_config 供投放快照记录（脱敏源配置）。
    if run.get("continuous"):
        from .versioning import all_snapshots_for_task, merge_rows_by_ref

        snaps = all_snapshots_for_task(tenant, str(run_id))
        buffer: list[dict] = []
        for _s in snaps:
            buffer.extend(_s.get("data") or [])
        rows = merge_rows_by_ref(buffer)
        if not rows:
            raise HTTPException(status_code=400, detail="该持续任务无留存数据，无法推送落库")
        push_config = snaps[-1].get("config") if snaps else None
    else:
        snap = latest_snapshot_for_task(tenant, str(run_id))
        if snap is None:
            raise HTTPException(status_code=400, detail="该任务无留存快照，无法推送落库")
        rows = snap.get("data") or []
        if not rows:
            raise HTTPException(status_code=400, detail="该任务留存快照为空，无法推送落库")
        push_config = snap.get("config")

    body = req or {}
    datasource_id = (body.get("datasource_id") or "").strip()
    if datasource_id == GENERATED_SENTINEL:
        # 手动推送也支持「生成数据专用库」：写路径 ⇒ 允许首次建库（与落库路径同一条规则）
        from .persist import resolve_output_datasource_id

        try:
            datasource_id = resolve_output_datasource_id(
                tenant, {"datasource_id": datasource_id}, create=True) or ""
        except Exception as e:  # noqa: BLE001 建库失败/库已删：原样报给调用点
            raise HTTPException(status_code=400, detail=str(e)) from e
    elif datasource_id and get_datasource_store().get(tenant, datasource_id) is None:
        raise HTTPException(status_code=400,
                            detail="数据源不存在，请检查 datasource_id（留空 = 空间默认库）")
    target_table = (body.get("target_table") or "").strip()
    if not target_table:
        # 与落库写路径同一口径：空表名 = 自动命名（⛔ 不是源 id）
        target_table = suggest_table_name(source_id=str(run.get("source_id") or ""))
    strategy = (body.get("conflict_strategy") or "skip").strip().lower()
    if strategy not in ("skip", "overwrite", "append"):
        strategy = "skip"
    emit = lambda level, msg: logger.info("[crawl][deliver][run:%s] %s", run_id, msg)
    target_table = safe_table_name(target_table, fallback=run.get("source_id") or "crawl_landing", emit=emit)

    try:
        engine = get_connector(tenant, datasource_id or None).engine
        # 快照 config 自带新源 parse.fields 类型声明；旧快照（config 无 type）→ 空 dict 全 text 兜底
        saved = write_rows_to_table(engine, target_table, rows, strategy, emit=emit,
                                    coltypes=_field_types_from(push_config))
    except Exception as e:
        logger.warning("[crawl][deliver][run:%s] 推送落库失败: %s", run_id, type(e).__name__)
        raise HTTPException(status_code=500, detail=f"推送落库失败: {type(e).__name__}: {e}")

    # 闭环联动可查性接线（与 persist 落库路径同口径）
    if effective_extraction_link():
        from ..extraction.engine_persist import _ensure_crawl_landing_queryable
        try:
            await _ensure_crawl_landing_queryable(tenant, datasource_id or None, target_table, emit)
        except Exception as e:
            logger.warning("[crawl][deliver][run:%s] 闭环接线失败（推送已成功）: %s", run_id, type(e).__name__)

    # 记「具体投放」快照（target_table 有值），供 restore/as-of/落库表列/版本列表
    snapshot_id = record_snapshot(
        tenant,
        run.get("source_id") or "",
        run.get("source_name") or "",
        target_table, datasource_id, str(run_id), rows,
        config=push_config,
    )
    update_run_delivery(run_id, target_table=target_table, datasource_id=datasource_id)
    _log(request, "任务推送落库", f"run_id={run_id} table={target_table} ds={datasource_id} "
                                  f"saved={saved} rows={len(rows)}")
    return {"saved": saved, "rows": len(rows), "target_table": target_table,
            "datasource_id": datasource_id, "snapshot_id": snapshot_id}


async def _request_signal_or_409(run: dict, run_id: int, kind: str) -> None:
    """向运行中的任务发出收手信号；本进程无信号时按行状态给出 409 文案。

    `_cancel_by_run_id` 是进程内字典，故收手只在**执行该任务的进程**内生效 —— 单进程部署
    （当前 run.sh / docker-compose 均为单进程）下 running 行 ⟺ 本进程有信号；
    多 worker/多副本下的跨进程缺口见 docs/deploy.md「已知限制 · 任务终止」。
    """
    if await request_signal(run_id, kind):
        return
    verb = "暂停" if kind == "pause" else "终止"
    if (run.get("status") or "") == "running":
        # 行是 running 但本进程无信号 → 任务由**其它进程**执行（多 worker/多副本），
        # 或为崩溃残留行（前者需扩跨进程终止；后者由下个 due tick 的接管逻辑处置）。
        raise HTTPException(
            status_code=409,
            detail=f"该任务正由其它服务实例执行，当前实例无法{verb}（多副本部署暂不支持跨进程收手）；"
                   "请到任务所在实例操作，或等本轮跑完")
    raise HTTPException(status_code=409, detail="任务未在运行中")


@router.post("/tasks/{run_id}/stop")
async def stop_crawl_task(run_id: int, request: Request):
    """手动终止运行中的任务：置位收手信号 → run_crawl 边界抛 CrawlCancelled →
    runner 按 status=cancelled 回写（已抓取部分保留，不再继续）。

    **先按租户校验归属**（run_id 全局自增，不校验则可用本空间 editor 权限按 id 终止
    其它空间正在跑的任务），再取本进程信号。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    run = _get_run(tenant, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    await _request_signal_or_409(run, run_id, "stop")
    _log(request, "手动终止抓取任务", f"run_id={run_id}")
    return {"status": "stopping", "run_id": run_id}


@router.post("/tasks/{run_id}/pause")
async def pause_crawl_task(run_id: int, request: Request):
    """任务暂停：与「终止」共用同一套协作式收手机制（页边界检查 → CrawlCancelled →
    已抓部分 _persist_partial 落库），只差终局状态 = status=paused，可在任务历史点「继续」。

    「继续」= 对该源重新发起一次采集（POST /sources/{id}/run）：对开了「增量」的
    列表/站点地图源是真断点续跑（crawl_seen 跳过已抓 URL），其余源只能从头重抓 —— 前端按钮如实标注。

    返回 "pausing" 而非 "paused"：与 stop 的 "stopping" 一致，如实表达「已受理、引擎在页边界收手」
    （信号落在引擎最后一个边界检查之后时本轮仍会正常跑完，由前端轮询收敛）。

    **持续任务不支持**：父行会被下一 tick 的 start_continuous_round 无条件刷回 running，
    暂停只会被静默复活；持续任务请用「终止」结束本轮（下一轮照常开始），或关掉源的「启用」开关。
    """
    _require_role(request, "editor")
    tenant = get_tenant(request)
    run = _get_run(tenant, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if run.get("continuous"):
        raise HTTPException(
            status_code=409,
            detail="持续任务不支持暂停（下一轮定时会照常开始）：请用「终止」结束本轮，"
                   "或关闭该采集源的「启用」开关")
    await _request_signal_or_409(run, run_id, "pause")
    _log(request, "暂停抓取任务", f"run_id={run_id}")
    return {"status": "pausing", "run_id": run_id}
