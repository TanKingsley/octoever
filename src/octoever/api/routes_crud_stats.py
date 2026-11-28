"""监控统计 + 邮件调度 + 审计日志。"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request

from ..config import settings
from .deps import get_stats_aggregator, get_tenant
from .schemas import DashboardOut

logger = logging.getLogger(__name__)

router = APIRouter()


def _require_admin(request: Request) -> tuple[str, str, bool]:
    """仅管理员（admin/super_admin）可访问邮件配置与审计日志。

    返回 `(username, tenant_id, is_super_admin)` —— 与 `admin/routes.py` 的同名助手**同签名**，
    供调用方区分「租户管理员」与「超级管理员」（跨租户读只给后者）。
    """
    role = request.scope.get("role", "")
    if role not in ("admin", "super_admin"):
        raise HTTPException(status_code=403, detail="仅管理员可访问")
    return (request.scope.get("username", ""),
            request.scope.get("tenant_id", "default"),
            role == "super_admin")


# ══ Stats dashboard ══

@router.get("/stats/dashboard", response_model=DashboardOut)
async def dashboard(request: Request):
    tenant_id = get_tenant(request)
    agg = get_stats_aggregator(tenant_id)
    data = agg.dashboard()
    # NL2SQL 质量块：口径在 `nl2sql_eval.quality_summary`。**失败一律降级成
    # `available: False`**，⛔ 不让评估表缺失把整个运维大盘带挂。
    try:
        from ..nl2sql_eval import quality_summary
        data["nl2sql_eval"] = quality_summary(tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"NL2SQL 质量块不可用: {e}")
        data["nl2sql_eval"] = {"available": False}
    # P1-4 慢查询 / 拒绝量：耗时原先只在 Prometheus Histogram 里，大盘读不到。
    # 同样 fail-soft —— 采样模块出问题不该让运维大盘整页 500。
    try:
        from ..utils import query_perf
        from ..utils import query_cost_guard_metrics as _qcg
        data["perf"] = {
            "execution": query_perf.snapshot(tenant_id),
            "cost_guard": _qcg.snapshot(tenant_id),
        }
    except Exception as e:  # noqa: BLE001
        logger.warning(f"慢查询/拒绝量块不可用: {e}")
        data["perf"] = {"available": False}
    return DashboardOut(**data)


@router.get("/stats/overview")
async def stats_overview(request: Request):
    agg = get_stats_aggregator(get_tenant(request))
    return agg.overview()


@router.get("/stats/daily")
async def stats_daily(request: Request, days: int = 30):
    agg = get_stats_aggregator(get_tenant(request))
    return agg.daily_trend(days=min(days, settings.stats_max_trend_days))


@router.get("/stats/tables")
async def stats_top_tables(request: Request, limit: int = 10):
    agg = get_stats_aggregator(get_tenant(request))
    return agg.top_tables(limit=min(limit, settings.stats_top_tables_limit))


# ═══════════════════════════════════════════════════════════
# 全局大屏（批 1）—— 一次请求扇出各模块已有的聚合口径
# ═══════════════════════════════════════════════════════════
#
# 🔴 **不新造任何口径**：每个块都调用该模块现有页面的同一个聚合函数（提取那一份
# 已抽成 `extraction_stats_overview`）。大屏与模块页对不上数，比没有大屏更糟。
#
# 🔴 **块级四态，⛔ 不能把「模块没开 / 取数失败 / 无权」渲染成 0**：
#   `ok` / `disabled` / `denied` / `error`。数字 0 只能由 `status=ok` 的块给出。
#   `denied` 与 `disabled` 的处置方向**不同**：前者是权限（找管理员），后者是没开通（找运维）。

#: 服务端短缓存寿命。🔴 **必须 ≥ 页面轮询间隔**（`bigscreen.html` 的 `REFRESH_SECONDS
#: = 30`）：15s 时每个自动刷新都**必然**打穿缓存 ⇒ 大屏页开着就等于每 30 秒把 12 个块
#: 全算一遍。60s 让两次轮询里至少一次吃到缓存（代价是数字最多迟 60s；「手动刷新」
#: 走 `fresh=true` 照样实时）。
_BIGSCREEN_TTL = 60.0
#: 取数块的**并发上界**。12 个块一次性全放出去，每个块各自开一条元库连接
#: （池子 5+10=15）—— 两个观众同时刷新就能把池子占满，把同页面的
#: `/layout`、`/geo` 乃至**别的页面**的请求挤在队列里。
#: 6 = 2 核机器上 `to_thread` 的默认工作线程数（min(32, CPU+4)），
#: 定得再高在那台机器上也是分波跑，只是多占连接。
_BLOCK_CONCURRENCY = 6
#: 单个块超过这个毫秒数就记一条 warning（与请求耗时同一条判据：1000ms 人已经能感觉到）。
_BLOCK_SLOW_MS = 1000.0
#: 非管理员**看不到**的三块：成本（花销）/ 操作审计（谁做了什么）/ 通知（规则与渠道）。
#: 其余 9 块是运营态势，空间内登录用户都可见 —— 大屏本来就是给投屏看的。
_BIGSCREEN_ADMIN_ONLY = frozenset({"cost", "alerts", "audit"})
_BIGSCREEN_BLOCK_LABELS = {"cost": "成本", "alerts": "通知", "audit": "操作审计"}
#: 页面 30s 轮询 × 多个观众 ⇒ 服务端短缓存。
#: 🔴 键必须带「是否管理员」：同一租户下两种角色拿到的块集合**不同**（三块 `denied`），
#: 只按租户做键会把管理员的成本数漏给普通用户。
_bigscreen_cache: dict[tuple[str, bool], tuple[float, dict]] = {}


def _bs_nl2sql(tenant_id: str) -> dict:
    agg = get_stats_aggregator(tenant_id)
    return {"overview": agg.overview(), "trend": agg.daily_trend(days=7)}


def _bs_crawl(tenant_id: str) -> dict:
    from ..crawl.usage import compute_usage

    usage = compute_usage(tenant_id, page=1, page_size=1)  # 只要 totals/daily，按源排行少取
    daily = list(usage.get("daily") or [])[-7:]
    return {
        "today": daily[-1] if daily else {},
        "totals": usage.get("totals") or {},
        "daily": daily,
    }


def _bs_extraction(tenant_id: str) -> dict:
    from .routes_extraction_task import extraction_stats_overview

    return extraction_stats_overview(tenant_id)


def _bs_agent(tenant_id: str) -> dict:
    """智能体（近 24h）：规模 + **未完成原因**。

    `unfinished_reasons` 的原文与分桶由 `agent/stats.py` 给出（它自己由
    `tests/test_agent_stats.py` 钉住完整性）—— 这里**原样转发、只截前 6 条**，
    ⛔ 不重新分类、不改文案：大屏上少一条原因比多一份分类表安全得多。

    只返回 `totals/coverage/tools/reasons`：`per_tenant` 是全平台下钻用的，
    本屏永远只看一个租户，转发它既没用又会让人以为这里是平台视角。
    """
    from ..agent import stats as agent_stats

    out = agent_stats.overview(tenant_id=tenant_id, days=1)
    # `count <= 0` 的行理论上不存在（统计侧只对非空原文计数），仍显式过滤：
    # 图上出现一根 0 长的条，看起来像「这个原因发生过但又没有」。
    reasons = [
        {"text": str(r.get("text") or ""), "count": int(r.get("count") or 0)}
        for r in (out.get("unfinished_reasons") or [])[:6]
        if int(r.get("count") or 0) > 0
    ]
    return {
        "totals": out.get("totals") or {},
        "coverage": out.get("coverage") or {},
        "tools": out.get("tools") or {},
        "reasons": reasons,
    }


def _bs_cost(tenant_id: str) -> dict:
    from ..cost.store import get_cost_store

    stats = get_cost_store(tenant_id).get_stats(days=7)
    return {k: stats.get(k) for k in
            ("total_cost", "total_calls", "today_calls", "per_module", "record_type_labels")}


def _bs_assets(tenant_id: str) -> dict:
    """资产台账（数据治理的入口数）。**只读台账，不触发内省**。

    ⚠️ 台账为空是合法的（`total=0` 表示这一屏真的还没同步过），
    与「读失败」在块级状态上已经分开，别在前端把两者合并。
    """
    from sqlalchemy import func

    from ..models.base import get_meta_session
    from ..models.catalog import DataAsset

    session = get_meta_session()
    try:
        by_type = {
            (t or "table"): int(c or 0)
            for t, c in session.query(DataAsset.asset_type, func.count(DataAsset.id))
            .filter(DataAsset.tenant_id == tenant_id)
            .group_by(DataAsset.asset_type).all()
        }
        total = sum(by_type.values())
        owned = int(session.query(func.count(DataAsset.id)).filter(
            DataAsset.tenant_id == tenant_id, DataAsset.owner != "").scalar() or 0)
        ds_count = int(session.query(func.count(func.distinct(DataAsset.datasource_id))).filter(
            DataAsset.tenant_id == tenant_id, DataAsset.datasource_id != "").scalar() or 0)
    finally:
        session.close()
    return {
        "total": total,
        "by_type": by_type,
        "owned": owned,
        "owner_rate": round(owned / total * 100, 1) if total else 0,
        "datasource_count": ds_count,
    }


def _bs_quality(tenant_id: str) -> dict:
    """问答质量（复用 `/dashboard` 的 `quality_summary` 口径）。

    `available=False` 不是 ok —— 评估表缺失/未建集时**没有任何正确率可言**，
    由调用方把这一块降级成 `disabled`（⛔ 绝不回 0%）。
    """
    from ..nl2sql_eval import quality_summary

    out = quality_summary(tenant_id)
    if not out.get("available"):
        return {"available": False, "reason": str(out.get("reason") or "评估数据不可用")[:160]}
    latest = out.get("latest") or {}
    s = latest.get("summary") or {}
    return {
        "available": True,
        "accuracy": s.get("accuracy"),
        "exec_rate": s.get("exec_rate"),
        "judged": s.get("judged"),
        "matched": s.get("matched"),
        "case_count": out.get("case_count"),
        "set_count": out.get("set_count"),
        "run_count": out.get("run_count"),
        "trend": out.get("trend") or [],
    }


def _bs_semantic(tenant_id: str) -> dict:
    """语义层规模 + 累计命中次数。

    🔴 **必须 `ensure_loaded()`**：`SemanticStore` 是懒加载的，构造完 `metrics` 还是空列表；
    `GET /semantic` 读的是同样的属性（它自己没调是因为读之前总有写路径先加载过）。
    漏了这一句 ⇒ 大屏永远显示「指标 0」，而**没有任何报错** —— 正是本屏最怕的假零。

    🔴 命中统计是 **累计计数器**（`semantic_stats.json` 形状 = `{id: 次数}`，**无时间戳**）
    ⇒ 卡片文案必须写「累计」，⛔ 不能标成「今日 / 近 7 天」。
    """
    import json

    from ..semantic.store import get_semantic_store

    store = get_semantic_store(tenant_id)
    store.ensure_loaded()
    metrics = list(getattr(store, "metrics", []) or [])
    terms = list(getattr(store, "terms", []) or [])
    relations = list(getattr(store, "relations", []) or [])

    hits: dict[str, int] = {}
    path = settings.project_root / "data" / tenant_id / "semantic_stats.json"
    try:
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                hits = {str(k): int(v or 0) for k, v in raw.items()
                        if isinstance(v, (int, float)) and not isinstance(v, bool)}
    except Exception as e:  # noqa: BLE001 —— 统计坏掉不该让语义块整块失败
        logger.warning("语义命中统计读取失败（按 0 处理）: %s", e)

    # Top 榜要名字：命中文件里只有 id，名字从同一份 store 里取（⛔ 不加时间维度，
    # 它是累计榜，不是「今日 Top」）。
    names = {getattr(x, "id", ""): getattr(x, "name", "") for x in metrics + terms}
    top = sorted(
        (
            {"name": names.get(k) or k, "count": v}
            for k, v in hits.items()
            if k
        ),
        key=lambda item: item["count"],
        reverse=True,
    )[:8]
    return {
        "metrics": len(metrics),
        "published": sum(1 for m in metrics if getattr(m, "published", False)),
        "terms": len(terms),
        "relations": len(relations),
        "hit_total": sum(hits.values()),
        "hit_items": len(hits),
        "top": top,
    }


def _bs_governance(tenant_id: str) -> dict:
    """资产台账的治理缺项（缺责任人 / 缺描述 / 已下线 / 已失联）。

    ⚠️ 缺项数用 `total - 已填数` 算，⛔ 不用 `== ""` 直接数：历史行里 `owner` / `description`
    可能是 NULL（`!= ""` 在 SQL 里对 NULL 为假）⇒ 与卡片上的 `owner_rate` 会长期对不上。
    """
    from sqlalchemy import func

    from ..models.base import get_meta_session
    from ..models.catalog import DataAsset

    session = get_meta_session()
    try:
        def _count(*conds) -> int:
            return int(
                session.query(func.count(DataAsset.id))
                .filter(DataAsset.tenant_id == tenant_id, *conds)
                .scalar() or 0
            )

        total = _count()
        owned = _count(DataAsset.owner != "")
        described = _count(DataAsset.description != "")
        deprecated = _count(DataAsset.status == "deprecated")
        missing = _count(DataAsset.status == "missing")
    finally:
        session.close()
    return {
        "total": total,
        "no_owner": total - owned,
        "no_description": total - described,
        "deprecated": deprecated,
        "missing": missing,
    }


# ══════════════ 数据资产大屏（`/bigscreen?view=assets`）══════════════
# 与全局大屏**同一套块级四态纪律**：`ok` 才带 `data`；`disabled` / `error` 带原因。
# 本屏今天**没有 `denied` 块**（治理计数与资产台账同属「空间内登录用户可见」的态势），
# 但缓存键仍写成 `(tenant_id, is_admin)` —— 与 `stats_bigscreen` 同形态，
# 以后加按角色裁的块时不会因为换了键把数漏给别人。
#
# 口径纪律：资产 / 治理缺项 / 数据源 / 语义四块**直接复用**全局大屏的同一批函数；
# 分级 / 标注 / 血缘 / 访问控制 / 增量五块是治理侧第一次做聚合，全部只数已有 store
# 或台账行，⛔ 不在这里发明任何新的业务口径。

_assetscreen_cache: dict[tuple[str, bool], tuple[float, dict]] = {}


def _as_levels(tenant_id: str) -> dict:
    """字段分级分布（**只数已分级的列**）。

    🔴 未分级 ≠ 公开：分级是「独立文件 + 显式标签」，没有标签的列**没有级别**。
    所以这里只报已分级计数，⛔ 不拿「总列数 − 已分级」凑一个「未分级」——
    那需要一份列清单（内省结果），两套口径混在一张图上迟早对不上。
    """
    from ..utils.data_levels import LEVELS, get_levels_store

    # ⚠️ `get_levels()` 的形状是 `{table: {column: level 字符串}}`（不是落盘文件里那份
    # `{level, updated_at, by}` 记录）—— 这是 store 给 `/masking/config` 的对齐形状。
    raw = get_levels_store(tenant_id).get_levels() or {}
    counts = {k: 0 for k in LEVELS}
    for cols in raw.values():
        for lv in (cols or {}).values():
            lv = str(lv or "")
            if lv in counts:
                counts[lv] += 1
    return {
        "labeled": sum(counts.values()),
        "tables": len([t for t, cols in raw.items() if cols]),
        # 名字随数据下发：前端图例直接用这份，⛔ 别再抄一份中文映射
        # （`LEVELS` 改文案时抄的那份不会报错）。
        "items": [{"key": k, "name": v, "count": counts[k]} for k, v in LEVELS.items()],
    }


def _as_annotations(tenant_id: str) -> dict:
    """字段标注覆盖 + 标注体检问题数（与「字段标注」页同一份 store）。"""
    from ..utils.column_annotations import get_annotations_store

    store = get_annotations_store(tenant_id)
    allv = store.get_all() or {}
    tables = fields = with_desc = with_enum = with_range = 0
    for cols in allv.values():
        cols = cols or {}
        if not cols:
            continue
        tables += 1
        fields += len(cols)
        for rec in cols.values():
            rec = rec or {}
            if str(rec.get("description") or "").strip():
                with_desc += 1
            if rec.get("enum_values"):
                with_enum += 1
            if rec.get("range"):
                with_range += 1
    return {
        "tables": tables,
        "fields": fields,
        "with_description": with_desc,
        "with_enum": with_enum,
        "with_range": with_range,
        "lint_issues": len(store.lint() or []),
    }


def _as_lineage(tenant_id: str) -> dict:
    """血缘边规模。`stale` = 上游已消失但**边保留**（历史链路本身是信息，⛔ 不删）。"""
    from sqlalchemy import func

    from ..models.base import get_meta_session
    from ..models.catalog import DataLineageEdge as LE

    session = get_meta_session()
    try:
        rows = (
            session.query(LE.edge_kind, LE.status, func.count(LE.id))
            .filter(LE.tenant_id == tenant_id)
            .group_by(LE.edge_kind, LE.status)
            .all()
        )
        downstream = int(
            session.query(func.count(func.distinct(LE.to_ref)))
            .filter(LE.tenant_id == tenant_id)
            .scalar() or 0
        )
    finally:
        session.close()
    by_kind: dict[str, int] = {}
    total = active = stale = 0
    for kind, status, count in rows:
        count = int(count or 0)
        key = kind or "unknown"
        by_kind[key] = by_kind.get(key, 0) + count
        total += count
        if (status or "active") == "stale":
            stale += count
        else:
            active += count
    return {
        "total": total,
        "active": active,
        "stale": stale,
        "by_kind": by_kind,
        "downstream_refs": downstream,
    }


def _as_access(tenant_id: str) -> dict:
    """访问控制覆盖面：列级权限 / 行级权限（**只读配置**，⛔ 不解析 SQL、不跑校验）。

    ⚠️ 列级策略损坏时 `load_policy` 直接抛 `ColumnAclError` ⇒ 整块 `error`。
    这是对的：损坏的配置**不等于「0 条规则」**，画成 0 会让治理方以为没配过。
    """
    from ..utils.column_acl import load_policy
    from ..utils.rls_policy import get_rls_store

    acl = load_policy(tenant_id)
    rules = list(getattr(acl, "rules", []) or [])
    rls = get_rls_store(tenant_id).load()
    rls_rules = list(getattr(rls, "active_rules", []) or [])
    return {
        "acl": {
            "enabled": bool(getattr(acl, "enabled", False)),
            "rules": len(rules),
            "tables": len({(r.datasource, r.db, r.table) for r in rules if r.table}),
            "broken": bool(getattr(acl, "is_broken", False)),
        },
        "rls": {
            "enabled": bool(getattr(rls, "enabled", False)),
            "rules": len(rls_rules),
            "tables": len({(r.datasource, r.table) for r in rls_rules if r.table}),
            "broken": bool(getattr(rls, "is_broken", False)),
        },
    }


def _as_growth(tenant_id: str, days: int = 14) -> dict:
    """资产增量（按 `first_seen_at` 逐日）。

    🔴 **零填充**：没同步的那天是 0，⛔ 不是「跳过」—— 稀疏序列画折线时会把
    空档连成斜线，看起来像「那天新增了中间值」。
    """
    from datetime import datetime, timedelta

    from sqlalchemy import func

    from ..models.base import get_meta_session
    from ..models.catalog import DataAsset

    start = (datetime.now() - timedelta(days=days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    session = get_meta_session()
    try:
        rows = (
            session.query(func.date(DataAsset.first_seen_at), func.count(DataAsset.id))
            .filter(DataAsset.tenant_id == tenant_id, DataAsset.first_seen_at >= start)
            .group_by(func.date(DataAsset.first_seen_at))
            .all()
        )
    finally:
        session.close()
    # `func.date` 在 SQLite 回字符串、在 MySQL/PG 回 date ⇒ 一律按前 10 位归一。
    seen = {str(k)[:10]: int(v or 0) for k, v in rows if k}
    daily = []
    for i in range(days):
        d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        daily.append({"date": d, "new": seen.get(d, 0)})
    return {
        "daily": daily,
        "today_new": daily[-1]["new"],
        "window_new": sum(x["new"] for x in daily),
    }


def _bs_audit(tenant_id: str) -> dict:
    """今日操作审计。板块归类**复用 `category_for_action`**（与用户中心同一份）。"""
    from sqlalchemy import func

    from ..models.base import get_meta_session
    from ..models.utilities import AuditLogEntry as AL
    from ..utils.audit_log import category_for_action

    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    session = get_meta_session()
    try:
        rows = (
            session.query(AL.action, AL.user)
            .filter(AL.tenant_id == tenant_id, AL.timestamp >= start)
            .all()
        )
        recent = (
            session.query(AL.action, AL.user, AL.timestamp)
            .filter(AL.tenant_id == tenant_id, AL.timestamp >= start)
            .order_by(AL.timestamp.desc())
            .limit(5)
            .all()
        )
    finally:
        session.close()

    by_category: dict[str, int] = {}
    users: set[str] = set()
    for action, user in rows:
        cat = category_for_action(action or "")
        by_category[cat] = by_category.get(cat, 0) + 1
        if user:
            users.add(user)
    return {
        "today_total": len(rows),
        "active_users": len(users),
        "by_category": by_category,
        "recent": [
            {
                "action": action or "",
                "user": user or "",
                "at": at.strftime("%H:%M") if at else "",
            }
            for action, user, at in recent
        ],
    }


def _bs_datasource(tenant_id: str) -> dict:
    """数据源心跳（P1-3）。`health` 缺失 = **还没探过**，⛔ 不能算「正常」。"""
    from ..utils.datasource_store import get_datasource_store

    items = get_datasource_store().list(tenant_id) or []
    ok = failed = unchecked = 0
    checked_at = ""
    for it in items:
        health = it.get("health") or {}
        stamp = health.get("checked_at") or ""
        if stamp:
            checked_at = max(checked_at, stamp)
        if not stamp:
            unchecked += 1
        elif health.get("ok"):
            ok += 1
        else:
            failed += 1
    return {
        "total": len(items),
        "ok": ok,
        "failed": failed,
        "unchecked": unchecked,
        "last_checked_at": checked_at,
    }


def _bs_alerts(tenant_id: str) -> dict:
    """今日通知 + 最近几条。

    ⚠️ `alert_history` 是**每渠道一条投递记录**，不是「每触发一次」——
    所以这里叫「通知」而不是「告警」，否则多渠道规则会把一条告警数成 N 条。
    """
    from sqlalchemy import func

    from ..models.alerts import AlertHistory as AH
    from ..models.base import get_meta_session

    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    session = get_meta_session()
    try:
        rows = (
            session.query(AH.status, func.count(AH.id))
            .filter(AH.tenant_id == tenant_id, AH.created_at >= start)
            .group_by(AH.status)
            .all()
        )
        recent = (
            session.query(AH.rule_name, AH.channel, AH.status, AH.created_at)
            .filter(AH.tenant_id == tenant_id)
            .order_by(AH.created_at.desc())
            .limit(6)
            .all()
        )
    finally:
        session.close()

    # `suppressed` 在 store 的状态注释里出现过（成功 / 失败 / 已抑制）⇒ 一并列出来，
    # 否则它会**静默**落进求和（`today_total` 比「成功+失败+跳过」多，却看不出多在哪）。
    by_status: dict[str, int] = {"success": 0, "failed": 0, "skipped": 0, "suppressed": 0}
    for status, count in rows:
        key = (status or "success").strip().lower()
        by_status[key] = by_status.get(key, 0) + int(count or 0)
    return {
        "today_total": sum(by_status.values()),
        "by_status": by_status,
        "recent": [
            {
                "rule_name": (name or "")[:60],
                "channel": channel or "",
                "status": status or "",
                "at": created.strftime("%H:%M:%S") if created else "",
            }
            for name, channel, status, created in recent
        ],
    }


@router.get("/stats/bigscreen")
async def stats_bigscreen(request: Request, fresh: bool = False):
    """全局大屏数据（**空间内登录用户**；只看调用者自己的空间）。

    🔴 成本 / 操作审计 / 通知三块只给 admin / super_admin；对其余角色返回
    `status=denied` + 原因，⛔ 不是 `ok` + 空数据（那会在页面上被画成 0）。
    页面壳匿名可达（只有壳、没有数），数据面由中间件统一要求登录（401）。

    `fresh=true` 跳过服务端缓存（页面上的「手动刷新」用；TTL 见 `_BIGSCREEN_TTL`）。
    """
    tenant_id = get_tenant(request)
    is_admin = request.scope.get("role", "") in ("admin", "super_admin")
    # 🔴 缓存键带角色：同一租户下管理员与普通用户拿到的块集合不同。
    cache_key = (tenant_id, is_admin)

    if not fresh:
        hit = _bigscreen_cache.get(cache_key)
        if hit and hit[0] > time.monotonic():
            return hit[1]

    from ..utils.module_gate import MODULE_LABELS
    from ..utils.tenant_features import is_enabled

    blocks: dict[str, dict] = {}
    pending: dict[str, object] = {}
    #: 块 → 实际耗时（ms，**不含**排队等信号量的时间）。成功/失败都记。
    timings: dict[str, float] = {}
    sem = asyncio.Semaphore(_BLOCK_CONCURRENCY)

    async def _run_block(key: str, fn) -> object:
        async with sem:
            t0 = time.perf_counter()
            try:
                return await asyncio.to_thread(fn, tenant_id)
            finally:
                timings[key] = (time.perf_counter() - t0) * 1000.0

    for key, module, fn in (
        ("nl2sql", "nl2sql", _bs_nl2sql),
        ("crawl", "crawl", _bs_crawl),
        ("extraction", "extraction", _bs_extraction),
        ("agent", "agent", _bs_agent),
        # 评估口径与语义层都属于问答模块：模块没开时一起 disabled（⛔ 不能单独绿着）。
        ("quality", "nl2sql", _bs_quality),
        ("semantic", "nl2sql", _bs_semantic),
    ):
        if not is_enabled(tenant_id, module):
            blocks[key] = {
                "status": "disabled",
                "detail": f"模块未开通：{MODULE_LABELS.get(module, module)}",
            }
        else:
            pending[key] = asyncio.create_task(_run_block(key, fn))

    # 成本/告警/资产/审计/数据源不是「模块开关」维度：
    # 成本=计费视角、告警=平台能力、资产与审计=治理面、数据源=连接健康。
    for key, fn in (
        ("cost", _bs_cost),
        ("alerts", _bs_alerts),
        ("assets", _bs_assets),
        ("governance", _bs_governance),
        ("audit", _bs_audit),
        ("datasource", _bs_datasource),
    ):
        if key in _BIGSCREEN_ADMIN_ONLY and not is_admin:
            # 🔴 **不取数、不给 data**：既省掉一次聚合，也保证权限裁剪与「有没有数」
            # 在结构上分开（⛔ 不能靠前端拿到空对象再自己藏起来）。
            blocks[key] = {
                "status": "denied",
                "detail": f"仅管理员可查看：{_BIGSCREEN_BLOCK_LABELS[key]}",
            }
        else:
            pending[key] = asyncio.create_task(_run_block(key, fn))

    results = await asyncio.gather(*pending.values(), return_exceptions=True)
    for key, result in zip(pending.keys(), results):
        if isinstance(result, BaseException):
            logger.warning("全局大屏：%s 取数失败：%s", key, result)
            blocks[key] = {"status": "error", "detail": str(result)[:160]}
        elif key == "quality" and isinstance(result, dict) and result.get("available") is False:
            # 评估表缺失 / 还没建评估集 ⇒ **不是 ok**（否则前端会把「没有正确率」画成 0%）。
            blocks[key] = {
                "status": "disabled",
                "detail": "问答质量不可用：" + str(result.get("reason") or "评估数据未建立")[:120],
            }
        else:
            blocks[key] = {"status": "ok", "data": result}

    # 每块的耗时挂进 payload：页面/浏览器里能直接看到「哪一块在拖」，
    # 不必再靠人拿计时器拆一遍。⛔ 只加在**真跑过**的块上 —— 没取数的块
    # （disabled / denied）**根本不在 `timings` 里**，所以不会出现「0ms = 很快」。
    for key, ms in timings.items():
        blocks[key]["ms"] = round(ms)
    if timings:
        slowest = sorted(timings.items(), key=lambda kv: kv[1], reverse=True)[:3]
        # ⚠️ `合计` 是**各块之和**不是墙钟：块是并发跑的，两者差得很远。
        logger.info(
            "全局大屏取数 tenant=%s 块=%d 块耗时合计=%.0fms 最慢=%s",
            tenant_id, len(timings), sum(timings.values()),
            "、".join(f"{k}:{v:.0f}ms" for k, v in slowest),
        )
        for key, ms in timings.items():
            if ms >= _BLOCK_SLOW_MS:
                logger.warning("大屏块慢 tenant=%s 块=%s %.0fms", tenant_id, key, ms)

    payload = {
        "as_of": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tenant_id": tenant_id,
        "window_days": 7,
        "blocks": blocks,
    }
    _bigscreen_cache[cache_key] = (time.monotonic() + _BIGSCREEN_TTL, payload)
    return payload


#: 地域分布缓存。🔴 键里**必须有身份**（用户名 + 角色）——
#: 行级规则按人裁行，同一租户下两个人看到的行不一样，⛔ 不能像 `_bigscreen_cache`
#: 那样只按 `(tenant_id, is_admin)` 做键（那会把 A 能看的行漏给 B）。
_geo_cache: dict[tuple, tuple[float, dict]] = {}


@router.get("/stats/bigscreen/geo")
async def stats_bigscreen_geo(request: Request, city: str = "3301",
                              days: int = 0, fresh: bool = False,
                              source: str = "victim"):
    """大屏「受害人地域分布」—— 杭州市按区县聚合（人数 / 涉案金额）。

    ## 口径

    - 数据：业务库 `case_victim.address`（**常住详细地址**，自由文本）；
    - 区县名单**从地图包取**（`utils/map_registry`）⇒ 换城市只换包、不改代码；
    - 地址匹配不上 / 空地址 ⇒ **单列 `unmatched`**，⛔ 不丢、⛔ 不并进某个区
      （并进去地图会显得"覆盖全市"，是假的）；
    - 旧区名按 `victim_geo.LEGACY_ALIASES` 归并（2021 年杭州区划调整过的名字）。

    ## 状态口径（与大屏其它块一致）

    `ok` 才带数据；`disabled` = 这套数据不可用（模块没开 / 地图包没装 /
    业务库没这张表）；`denied` = 行级或列级权限拒绝；`error` = 真出故障。
    🔴 四者**结构上分开**，⛔ 不许把不可用画成 0 —— 那正是大屏最容易骗人的地方。

    `fresh=true` 跳服务端缓存（页面的手动刷新）。

    ## `source`：两种口径，别互为替代

    - `victim`（默认，大屏用）：`case_victim.address` = **受害人常住地址**；
    - `case`（研判总览用）：`case_info.crime_address` = **案发地址**。

    两者是**不同的列、不同的问题**（"受害者住哪" vs "案子发生在哪"），
    ⛔ 不能拿一边的数字解释另一边。白名单在 `victim_geo.SOURCES`：
    未知值直接 400（表列名会被拼进 SQL，⛔ 不接受自由传参）。缓存键含 `source` ——
    漏了它就会把受害人那张图的数字端给案发地那张图，且**不报错**。
    """
    from ..utils import victim_geo

    spec = victim_geo.SOURCES.get(source)
    if spec is None:
        raise HTTPException(status_code=400,
                            detail=f"未知的 source：{source}（只认 {'/'.join(sorted(victim_geo.SOURCES))}）")

    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")
    role = request.scope.get("role", "")

    days = max(0, min(int(days or 0), 3650))
    cache_key = (tenant_id, username, role, city, days, source)  # 🔴 含 source，见 docstring
    if not fresh:
        hit = _geo_cache.get(cache_key)
        if hit and hit[0] > time.monotonic():
            return hit[1]

    def _done(payload: dict) -> dict:
        payload["as_of"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _geo_cache[cache_key] = (time.monotonic() + _BIGSCREEN_TTL, payload)
        return payload

    from ..utils.module_gate import MODULE_LABELS
    from ..utils.tenant_features import is_enabled

    # 地图只在智能调度/报告里出现 ⇒ 与 `/api/v1/maps` 同一道门。
    if not is_enabled(tenant_id, "agent"):
        return {"status": "disabled",
                "detail": f"模块未开通：{MODULE_LABELS.get('agent', 'agent')}"}

    from ..utils import curated_exec, map_registry

    pack = map_registry.get_pack(city)
    if pack is None:
        return {"status": "disabled", "detail": f"地图包 `{city}` 没有安装"}

    names = victim_geo.district_names(pack)
    if not names:
        return {"status": "disabled", "detail": f"地图包 `{city}` 里没有区县面"}

    # 🔴 身份必须是真的：`run_sql` 按它算行级规则，空串等于「谁都能看」。
    if not username:
        return {"status": "denied", "detail": "取不到调用者身份，拒绝取数"}

    # 列级权限：地址 / 金额被裁掉的角色，连聚合也不该看到。
    from ..utils.column_acl import hidden_columns_any_table

    hidden = hidden_columns_any_table(tenant_id, role=role, datasource_id="", db_name="")
    blocked_cols = [c for c in (spec["region"], spec["amount"]) if c.lower() in hidden]
    if blocked_cols:
        return {"status": "denied",
                "detail": "列级权限不允许：" + "、".join(blocked_cols)}

    sql = victim_geo.build_sql(names, days=days, table=spec["table"],
                              region_col=spec["region"], amount_col=spec["amount"],
                              delete_col=spec["delete"], time_col=spec["time"])
    res = await curated_exec.run_sql(
        tenant_id, username, role, sql,
        question=f"地域分布（{spec['label']}）", source_label=f"bigscreen:geo:{source}",
        purpose="大屏统计",
    )

    if not res.get("ok"):
        err = res.get("execution_error") or ""
        detail = res.get("detail") or ""
        if res.get("status") == 403:
            return {"status": "denied", "detail": detail or "行级权限拒绝"}
        if victim_geo.is_missing_object(err) or victim_geo.is_missing_object(detail):
            # 表/列不存在 = 这套数据还没有，⛔ 不是 0 人
            return {"status": "disabled",
                    "detail": f"业务库没有 {spec['table']}."
                              f"{spec['region']}（地域分布不可用）"}
        return {"status": "error", "detail": (err or detail or "取数失败")[:160]}

    data = victim_geo.summarize(res.get("rows") or [], names)
    return _done({
        "status": "ok",
        "city": {"key": pack.get("key") or city,
                 "city": pack.get("city") or "",
                 "province": pack.get("province") or ""},
        "window_days": days,
        "source": {"table": spec["table"], "region": spec["region"],
                   "label": spec["label"]},
        **data,
    })


@router.get("/stats/bigscreen/layout")
async def get_bigscreen_layout(request: Request):
    """大屏的可配置布局（**空间级**：同一空间所有投屏看到同一份）。

    - 读面对**空间内登录用户**开放（看到的是别人配好的布局，包括非管理员）；
    - 写面仅管理员（见下面的 PUT）—— 布局是全空间共用的，不能让任何人随手改掉
      别人屏上的东西；
    - 缺键 / 畸形 / 空表 / 库读失败 ⇒ **默认布局**（fail-open），⛔ 不让布局坏掉
      变成一屏空白。

    组件目录（`catalog`）由服务端下发 —— 前端 ⛔ 不另抄一份组件名单。
    """
    from ..utils.bigscreen_layout_store import SIZE_LABELS, SIZE_ORDER, load_layout, widget_catalog

    return {
        "widgets": load_layout(get_tenant(request)),
        "can_edit": request.scope.get("role", "") in ("admin", "super_admin"),
        "catalog": widget_catalog(),
        "sizes": [{"key": k, "label": SIZE_LABELS[k]} for k in SIZE_ORDER],
    }


@router.put("/stats/bigscreen/layout")
async def set_bigscreen_layout(req: dict, request: Request):
    """保存大屏布局（**仅管理员**）。校验不过一律 400，⛔ 不"尽量修好再存"。"""
    from ..utils.audit_log import audit
    from ..utils.bigscreen_layout_store import save_layout

    username, tenant_id, _ = _require_admin(request)
    try:
        widgets = save_layout(tenant_id, (req or {}).get("widgets"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if widgets is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    audit(username or "匿名", "全局大屏", "更新大屏布局：" + "、".join(w["key"] for w in widgets),
          request.client.host if request.client else "")
    return {"widgets": widgets}


@router.get("/stats/assetscreen")
async def stats_assetscreen(request: Request, fresh: bool = False):
    """数据资产大屏（**空间内登录用户**；只看调用者自己的空间）。

    形态：与 `stats_bigscreen` 同一个页面壳（`/bigscreen?view=assets`），
    所以**不需要**在 `main.py::_PAGES` / `middleware/tenant.py::_PUBLIC_EXACT`
    再登记一次 —— 那两个登记点属于页面壳，不随视图增加。

    🔴 块级四态与全局大屏同纪律：`disabled` / `error` **绝不画成 0**。
    `fresh=true` 跳过服务端缓存（页面「手动刷新」用；TTL 见 `_BIGSCREEN_TTL`）。
    """
    tenant_id = get_tenant(request)
    is_admin = request.scope.get("role", "") in ("admin", "super_admin")
    cache_key = (tenant_id, is_admin)

    if not fresh:
        hit = _assetscreen_cache.get(cache_key)
        if hit and hit[0] > time.monotonic():
            return hit[1]

    from ..utils.module_gate import MODULE_LABELS
    from ..utils.tenant_features import is_enabled

    blocks: dict[str, dict] = {}
    pending: dict[str, object] = {}

    # 语义层（指标 / 术语）属于问答模块：模块没开就一起 disabled，⛔ 不能单独绿着。
    if is_enabled(tenant_id, "nl2sql"):
        pending["semantic"] = asyncio.to_thread(_bs_semantic, tenant_id)
    else:
        blocks["semantic"] = {
            # 资产大屏专属的这段原因文案 —— 与全局大屏那处刻意不同（变异装置要求锚点唯一）。
            "status": "disabled",
            "detail": f"模块未开通：{MODULE_LABELS.get('nl2sql', 'nl2sql')}",
        }

    for key, fn in (
        ("assets", _bs_assets),
        ("governance", _bs_governance),
        ("datasource", _bs_datasource),
        ("levels", _as_levels),
        ("annotations", _as_annotations),
        ("lineage", _as_lineage),
        ("access", _as_access),
        ("growth", _as_growth),
    ):
        pending[key] = asyncio.to_thread(fn, tenant_id)

    results = await asyncio.gather(*pending.values(), return_exceptions=True)
    for key, result in zip(pending.keys(), results):
        if isinstance(result, BaseException):
            logger.warning("资产大屏：%s 取数失败：%s", key, result)
            blocks[key] = {"status": "error", "detail": str(result)[:160]}
        else:
            blocks[key] = {"status": "ok", "data": result}

    payload = {
        "as_of": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tenant_id": tenant_id,
        "window_days": 14,
        "blocks": blocks,
    }
    _assetscreen_cache[cache_key] = (time.monotonic() + _BIGSCREEN_TTL, payload)
    return payload


# ══ Email schedule ══

@router.get("/email-schedule")
async def get_email_schedule(request: Request):
    # 🔴 返回值**有意**丢弃（2026-09-26 逐处标注，见 docs/archive/agent-write-tools-design.md §16）：
    # 作用域由 `get_tenant(request)` 取（= 调用者自己的空间），不按超管分叉。
    # 对照本文件 :90 `get_audit_log` —— 它要跨空间读审计，就**必须**接住 `is_sa` 再过滤。
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    return get_email_scheduler(get_tenant(request)).get_config()


@router.put("/email-schedule")
async def set_email_schedule(req: dict, request: Request):
    # 🔴 返回值**有意**丢弃：作用域由 `get_tenant(request)` 取（= 调用者自己的空间），
    # 不按超管分叉。对照本文件 :90 `get_audit_log` —— 跨空间读就**必须**接住 `is_sa`。
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    from ..utils.audit_log import audit
    u = request.scope.get("username", "") if request else ""
    audit(u or "匿名", "邮件配置", "更新邮件推送配置", request.client.host if request.client else "")
    sched = get_email_scheduler(get_tenant(request))
    sched.set_config(**req)
    if u:
        # 🔴 日报的**执行身份**只认服务端从已认证请求取到的用户名：请求体里的 `saved_by`
        #    会被 `_ALLOWED_EMAIL_KEYS` 白名单丢掉（否则任何人都能把日报改成"以 admin 取数"）。
        #    后台日报没有请求作用域，身份是它的行级/列级/脱敏/成本闸的唯一来源。
        return sched.set_identity(u)
    return sched.get_config()


@router.post("/email-schedule/test")
async def test_email(request: Request):
    # 🔴 返回值**有意**丢弃：作用域由 `get_tenant(request)` 取（= 调用者自己的空间），
    # 不按超管分叉。对照本文件 :90 `get_audit_log` —— 跨空间读就**必须**接住 `is_sa`。
    _require_admin(request)
    from ..utils.email_scheduler import get_email_scheduler
    return {"result": get_email_scheduler(get_tenant(request)).send_test()}


# ══ Audit log ══

@router.get("/audit-log")
async def get_audit_log(request: Request, action: str = "", limit: int = 100, offset: int = 0):
    """SPA 的审计弹窗（返回**裸列表**，前端 `app.js` 直接当数组用 —— 别改成 `{entries}` 外壳）。

    🔴 **跨租户审计只给 super_admin**，租户 admin 只能看本空间 —— 与 `/admin/audit`
    （`admin/routes.py` 的 `query_audit`）同一个口径。原先这里只挡了角色、没有归属过滤，
    于是**任何租户的管理员都能读到其他空间的 user / action / detail / ip**。
    """
    _, tenant_id, is_sa = _require_admin(request)
    from ..utils.audit_log import list_audit_logs
    # ⚠️ 取全量再过滤，**不能**把 `limit` 交给 store —— 它在过滤**之前**截断
    #    （`list()` 是 `items[:limit]`），租户自己的条目可能整批落在窗口之外。
    entries = list_audit_logs(action=action, all_tenants=True)
    if not is_sa:
        entries = [e for e in entries if e.get("tenant_id", "default") == tenant_id]
    return entries[offset:offset + limit]


@router.get("/audit-log/actions")
async def get_audit_actions(request: Request):
    # 🔴 返回值**有意**丢弃：本端点只回**动作词表**（全局常量、不含任何租户条目），
    # 所以不需要 `is_sa` 去过滤 —— 与上面 `get_audit_log` 取全量再按租户裁那条**不同**。
    _require_admin(request)
    from ..utils.audit_log import get_action_types
    return get_action_types()
