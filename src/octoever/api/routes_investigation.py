"""研判产品壳（investigation）的端点族 —— 一条**为将来单卖留的缝**。

## 2026-11-30 已独立成模块

`investigation` 已进 `MODULE_TYPES`；本文件闸门 = `require_module("investigation")`。
与智能调度共享的 `/api/v1/entity-graph`、`/api/v1/reports`、`/api/v1/maps`
用 `require_any_module("agent", "investigation")`，两个入口都能用。

「产品壳」自己的端点**只放这里**，前缀 `/api/v1/investigation`。
- ⛔ 别把这个端点的实现写进 `routes_agent.py`：那会把这条缝焊死 —— 将来要从
  1900 行循环旁边一条条摘端点，还会漏门。

⚠️ 前端同理：新屏只放 `src/views/investigation/`，⛔ 不 import `ChatView` 或
对话 store 的私有逻辑。判据是「删掉对话屏，这屏还能 build」。

## 成本口径（缝 3）

本文件唯一的模型调用是 B0 类型治理提议（`/type-governance/propose`），必须显式给
`cost_label="investigation"`（`_build_llm` / `wrap_llm` 的 `label`），
⛔ 复用 `"agent"` 或留空 —— 留空会**静默落进 `nl2sql`**（`CostTrackingLLM`
的默认 record_type），单卖时就算不出这个产品花了多少钱。
其余端点今天不发模型调用。
"""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime, time, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..utils.module_gate import require_module
from .deps import get_tenant

#: ⚠️ 聚合器已带 `/api/v1` 前缀（`api/routes.py`）⇒ 这里只写业务前缀。
router = APIRouter(prefix="/investigation", tags=["investigation"])
logger = logging.getLogger(__name__)

#: 今天的闸门 = agent（研判跑在它的运行时上）。单卖那天只改这一行 + 归属表。
_GATE = [Depends(require_module("investigation"))]


def _stats(rows: list[dict]) -> dict:
    """把台账行聚合成总览卡片的数字。

    🔴 三态：`sample = 0` 是合法的（本空间还没跑过），⛔ 别把它画成「失败 0 次」；
    平均耗时只在**有耗时样本**时给数，否则 `None`（未知 ≠ 0）。
    """
    elapsed = [int(r.get("elapsed_ms") or 0) for r in rows
               if int(r.get("elapsed_ms") or 0) > 0]
    return {
        "sample": len(rows),
        # E4 契约：`primary_cause` 为空 = 这轮不算失败（成功 / 0 行 / 策略拦截另算）
        "failed_runs": sum(1 for r in rows if (r.get("primary_cause") or "")),
        "empty_steps": sum(int(r.get("empty_steps") or 0) for r in rows),
        "denied_steps": sum(int(r.get("denied_steps") or 0) for r in rows),
        "avg_elapsed_ms": (round(sum(elapsed) / len(elapsed)) if elapsed else None),
        "elapsed_sample": len(elapsed),
    }


@router.get("/overview", dependencies=_GATE)
def overview(request: Request, limit: int = 50):
    """本空间的研判总览：生效领域包 + 运行台账聚合 + 最近几行。

    - `total` 是**本空间总条数**（不是本页条数）；`stats` 只算本次读到的 `limit` 行，
      所以前端必须把「最近 N 次」这句话说出来，⛔ 别当全量。
    - `enabled=false` 表示平台关了台账（写入停了），不代表「没跑过」——
      历史行仍照常返回。
    """
    from ..config import settings
    from ..entity_graph import session
    from ..utils.entity_graph_run_store import recent

    tenant_id = get_tenant(request)
    limit = max(1, min(int(limit or 50), 200))
    page = recent(tenant_id, limit=limit)
    pack = session.pack_for(tenant_id)
    rows = page["items"]
    return {
        "enabled": bool(getattr(settings, "entity_graph_runs_enabled", True)),
        "retention_days": int(getattr(
            settings, "entity_graph_run_retention_days", 30) or 0),
        "pack": {
            # 🔴 DomainPack 的字段是 `pack_id`（⛔ 不是 `id`）。写错会静默空串 ——
            #    台账按领域包分组时永远分不出来，且零报错。
            "pack_id": str(getattr(pack, "pack_id", "") or ""),
            "label": str(getattr(pack, "label", "") or ""),
            "version": str(getattr(pack, "version", "") or ""),
        },
        "total": page["total"],
        "stats": _stats(rows),
        "items": rows[:10],
    }


@router.get("/overview/layout", dependencies=_GATE)
def overview_layout(request: Request):
    """本空间的**总览布局**（块集合 + 顺序 + 窗口天数）。

    🔴 三条：① 目录由服务端下发（前端 ⛔ 抄名单）；② 读面 fail-open（缺键 /
    畸形 / 库读失败 ⇒ 默认布局，⛔ 空屏）；③ 写面仅管理员（见下面的 PUT）。
    `can_edit` 只用于前端显示入口，服务端仍会再判一次角色。
    """
    from ..utils.investigation_layout_store import (
        load_layout, widget_catalog, window_days_options)

    lay = load_layout(get_tenant(request))
    return {
        "widgets": lay["widgets"],
        "window_days": lay["window_days"],
        "can_edit": request.scope.get("role", "") in ("admin", "super_admin"),
        "catalog": widget_catalog(),
        "window_days_options": window_days_options(),
    }


@router.put("/overview/layout", dependencies=_GATE)
def set_overview_layout(req: dict, request: Request):
    """保存总览布局（**仅管理员**）。任何不合规 ⇒ 400，⛔「尽量修好再存」。"""
    from ..utils.audit_log import audit
    from ..utils.investigation_layout_store import save_layout
    from .routes_extraction_utils import _require_role

    _require_role(request, "admin")
    tenant_id = get_tenant(request)
    try:
        lay = save_layout(tenant_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if lay is None:
        raise HTTPException(status_code=404, detail="空间不存在")
    audit(request.scope.get("username", "") or "匿名", "研判总览",
          "更新总览布局：" + "、".join(lay["widgets"]) +
          f"（窗口 {lay['window_days']} 天）",
          request.client.host if request.client else "")
    return lay


@router.get("/datasources", dependencies=_GATE)
def datasource_health(request: Request):
    """本空间数据源的**心跳状态**（P1-3 的 `DatasourceStore.item["health"]`）。

    🔴 四个三态，少一个就会把「不知道」画成「坏」或「好」：
    - 从没探测过 ⇒ `health = null`（⛔ `ok=false`：「没测过」≠「连不上」）；
    - 心跳开关关着 ⇒ `enabled=false`，已有 `health` 可能是旧值（`checked_at` 自己会说）；
    - 只回名字/类型/心跳 —— ⛔ 主机、账号、库名（那是超管面的凭据信息）；
    - `interval_s` 与后台循环同样取 `max(300, …)`，⛔ 屏上写「每 15 分钟」而实际跑别的间隔。
    """
    from ..config import settings
    from ..utils.datasource_store import get_datasource_store
    from ..utils.generated_data import GENERATED_SENTINEL
    from ..utils.inv_probe_store import summaries
    from .routes_extraction_utils import _require_role

    # 角色门与「落库目标数据源」同档（只读名字/类型/心跳，不含凭据）
    _require_role(request, "analyst")
    tenant_id = get_tenant(request)
    # 24h 探测史（聚合）；没有史的数据源**不带 `probe` 这个键的值 ⇒ null**
    # （⛔ 写 0/0 或 100%：那会把「刚接上还没测」画成「一直很稳」）。
    probes = summaries(tenant_id)
    items = []
    for it in get_datasource_store().list(tenant_id):
        ds_id = str(it.get("id") or "")
        if not ds_id or ds_id == GENERATED_SENTINEL:
            continue
        h = it.get("health")
        items.append({
            "id": ds_id,
            "name": it.get("name") or "",
            "db_type": it.get("db_type") or "",
            "health": (None if not isinstance(h, dict) else {
                "ok": bool(h.get("ok")),
                "checked_at": str(h.get("checked_at") or ""),
                "latency_ms": int(h.get("latency_ms") or 0),
                "error": str(h.get("error") or "")[:200],
            }),
            # 没有史 ⇒ None（界面画 `—`）；窗口内有史但 0 条 ⇒ 各数字为 null。
            "probe": probes.get(ds_id),
        })
    return {
        "enabled": bool(getattr(settings, "datasource_heartbeat_enabled", True)),
        "interval_s": max(300, int(getattr(
            settings, "datasource_heartbeat_interval_seconds", 900) or 900)),
        "items": items,
    }


@router.get("/datasources/{ds_id}/tables", dependencies=_GATE)
async def datasource_tables(request: Request, ds_id: str):
    """**惰性**表清单（卡片里点开才请求；⛔ 开屏拉：每个库都要连一次）。

    - 闸门：`agent`（`_GATE`）+ analyst + **问答模块开启**（表清单原本只在问答
      模块暴露，同一口径）。模块关 ⇒ `{status:"unavailable"}`，⛔ 403：这张卡
      的其余部分（心跳/可用率）与问答无关，不该被一起打掉。
    - 逻辑：`get_connector(tenant, ds_id)`（连接器自带 30s 内省缓存）
      + `get_table_scope`。只回 `{name, columns, is_view, in_scope}`，
      ⛔ 列名/类型之外任何库内数据。
    - 慢/失败：单库 5s 超时 ⇒ `{status:"error", reason}`；结果**不落库**。
    """
    import asyncio

    from ..db.tenant_connector import get_connector
    from ..utils.datasource_store import get_datasource_store
    from ..utils.generated_data import GENERATED_SENTINEL
    from ..utils.tenant_features import is_enabled
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id = get_tenant(request)
    if not is_enabled(tenant_id, "nl2sql"):
        return {"status": "unavailable",
                "reason": "问答模块未开通：表清单不可用"}
    store = get_datasource_store()
    item = store.get(tenant_id, ds_id)
    if item is None or str(item.get("id") or "") != ds_id \
            or ds_id == GENERATED_SENTINEL:
        raise HTTPException(status_code=404, detail="数据源不存在")
    scope = store.get_table_scope(tenant_id, ds_id,
                                  str(item.get("db_name") or "") or None)

    def _load() -> list[dict]:
        # 同步阻塞（驱动是同步的）⇒ 放进线程，5s 上限兜住慢库。
        tables = get_connector(tenant_id, ds_id).get_all_tables_info()
        return [{
            "name": t.name,
            "columns": len(t.columns),
            "is_view": bool(t.is_view),
            "in_scope": (scope is None or t.name in scope),
        } for t in tables]

    try:
        rows = await asyncio.wait_for(asyncio.to_thread(_load), timeout=5)
    except asyncio.TimeoutError:
        return {"status": "error",
                "reason": "连库超过 5 秒（表清单现取，⛔ 不缓存结果）"}
    except Exception as e:  # noqa: BLE001 —— 单库失败只影响这一张清单
        return {"status": "error", "reason": f"{type(e).__name__}: {e}"[:200]}
    outside = sum(1 for r in rows if not r["in_scope"])
    return {
        "status": "ok",
        "db_name": str(item.get("db_name") or ""),
        "total": len(rows),
        "in_scope": len(rows) - outside,
        "outside": outside,
        "columns": sum(int(r["columns"] or 0) for r in rows),
        "tables": rows[:200],
        "truncated": max(0, len(rows) - 200),
    }


# ── 实时预警流（业务预警，⛔ 不是平台告警）───────────────────────────────
# 🔴 这里的「0 条」有两种意思，读面必须替界面分开：
#    ① 判过了、确实没命中（`labels_evaluated=true`）⇒ 平安；
#    ② 最近一次**没判**标签（执行器缺 / 闸门拒 / 未启用）⇒ 未知，⛔ 平安。
#    `unknown_reason` 非空 = 后者；前端据此把空流画成「未判定」而不是「无预警」。


@router.get("/alerts", dependencies=_GATE)
def list_alerts(request: Request, limit: int = 20, status: str = "open",
                source: str = "", since: str = ""):
    """本空间的预警流（按最后命中时间倒序）。

    - `status` 缺省 `open`（已确认的不进默认流）；`all` 才全部；
    - `since`（ISO 时间）用于前端增量轮询：只回**最后命中晚于它**的行；
    - `unknown_reason` 非空 ⇒ 标签类预警**可能缺失**，⛔ 当 0 条。
    """
    from ..config import settings
    from ..utils.inv_alert_store import last_run, recent
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id = get_tenant(request)
    since_dt = None
    if str(since or "").strip():
        try:
            since_dt = datetime.fromisoformat(str(since).strip())
        except ValueError as e:
            raise HTTPException(status_code=400,
                                detail="since 必须是 ISO 时间") from e
    page = recent(tenant_id, limit=limit, status=status, source=source,
                  since=since_dt)
    run = last_run(tenant_id)
    unknown_reason = ""
    if run is not None:
        evaluated = run.get("labels_evaluated")
        if evaluated is False:
            reason = str(run.get("labels_reason") or "").strip()
            unknown_reason = ("最近一次运行未判定标签：%s；标签类预警可能缺失"
                              % (reason or "原因未记录"))
        elif evaluated is None:
            unknown_reason = ("最近一次运行早于标签判定落库，无法确认已判；"
                              "标签类预警可能缺失")
    return {
        "items": page["items"],
        "total": page["total"],
        "as_of": page["as_of"],
        "last_run": run,
        "unknown_reason": unknown_reason,
        "retention_days": int(getattr(
            settings, "entity_graph_alert_retention_days", 90) or 0),
    }


@router.post("/alerts/{alert_id}/ack", dependencies=_GATE)
def ack_alert(request: Request, alert_id: str):
    """确认一条预警（从默认流里消失，但**不删行**，`status=all` 仍可见）。

    ⚠️ 确认只是「人看过了」，⛔ 不代表风险解除：没有自动关闭路径。
    """
    from ..utils.inv_alert_store import ack
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    row = ack(get_tenant(request), alert_id,
              str(request.scope.get("username", "") or ""))
    if row is None:
        raise HTTPException(status_code=404, detail="预警不存在")
    return {"ok": True, "item": row}


def _pct(values: list[int], p: float) -> int | None:
    """最近秩百分位（⛔ 不插值：毫秒是整数，插出来的小数没有意义）。

    🔴 调用方**必须**先剔除 0 耗时的行（未计时的老行不是「耗时 0 ms」）；
    空样本 ⇒ `None`（未知 ≠ 0）。
    """
    if not values:
        return None
    ordered = sorted(values)
    k = max(1, min(len(ordered), math.ceil(p * len(ordered))))
    return int(ordered[k - 1])


def _cockpit(rows: list[dict], *, days: int) -> dict:
    """窗口内台账 ⇒ 驾驶舱四块（纯函数，用例直接钉口径，⛔ 不碰库）。

    🔴 三个分母必须分清，别混成一个「失败」：
    - `summary.failed_runs` 按 **run**（E4 单主因，`primary_cause` 非空）；
    - `causes.by_run` 的分布分母也是**失败 run**（⛔ 把空串算一档）；
    - `causes.by_step` 是**步**口径（`failure_counts` 求和，同一轮可贡献多步）。
    """
    from collections import Counter

    elapsed = [int(r.get("elapsed_ms") or 0) for r in rows
               if int(r.get("elapsed_ms") or 0) > 0]
    failed = [r for r in rows if (r.get("primary_cause") or "")]
    by_run = Counter(str(r.get("primary_cause") or "") for r in failed)
    by_step: Counter[str] = Counter()
    for r in rows:
        for k, v in (r.get("failure_counts") or {}).items():
            by_step[str(k)] += int(v or 0)

    # 趋势：窗口内**每一天都画**（那天没跑 = 真的 0 次，不是「未知」）。
    day_runs: Counter[str] = Counter()
    day_failed: Counter[str] = Counter()
    for r in rows:
        d = str(r.get("created_at") or "")[:10]
        if not d:
            continue
        day_runs[d] += 1
        if (r.get("primary_cause") or ""):
            day_failed[d] += 1
    today = datetime.now().date()  # noqa: DTZ005 —— 元库本地时间口径
    start = today - timedelta(days=max(1, days) - 1)
    trend = []
    for i in range(max(1, days)):
        d = (start + timedelta(days=i)).isoformat()
        trend.append({"date": d, "runs": int(day_runs.get(d, 0)),
                      "failed": int(day_failed.get(d, 0))})

    packs: dict[str, dict] = {}
    for r in rows:
        pid = str(r.get("pack_id") or "")
        ver = str(r.get("pack_version") or "")
        key = f"{pid}@{ver}"
        item = packs.setdefault(key, {"pack_id": pid, "version": ver,
                                      "runs": 0, "failed": 0, "_elapsed": []})
        item["runs"] += 1
        if (r.get("primary_cause") or ""):
            item["failed"] += 1
        ms = int(r.get("elapsed_ms") or 0)
        if ms > 0:
            item["_elapsed"].append(ms)
    pack_rows = []
    for item in sorted(packs.values(), key=lambda x: (-x["runs"], x["pack_id"], x["version"])):
        item = dict(item)
        item["p50_elapsed_ms"] = _pct(item.pop("_elapsed"), 0.5)
        pack_rows.append(item)

    return {
        "summary": {
            "runs": len(rows),
            "failed_runs": len(failed),
            # 「有拦截」与「失败」是两件事：政策拦截不是失败（E4）。
            "denied_runs": sum(1 for r in rows
                               if int(r.get("denied_steps") or 0) > 0),
            "empty_runs": sum(1 for r in rows
                              if int(r.get("empty_steps") or 0) > 0),
            "elapsed_sample": len(elapsed),
            "p50_elapsed_ms": _pct(elapsed, 0.5),
            "p90_elapsed_ms": _pct(elapsed, 0.9),
        },
        "trend": trend,
        "causes": {"by_run": dict(by_run), "by_step": dict(by_step)},
        "packs": pack_rows,
    }


@router.get("/cockpit", dependencies=_GATE)
def cockpit(request: Request, days: int = 30):
    """本空间的研判驾驶舱：窗口内趋势 / 失败归因 / 耗时分位 / 领域包分布。

    🔴 三态口径（与 E8 / E4 一致）：
    - 窗口内 0 条 ⇒ 分位为 `None`；`trend` 仍画满窗口的 0（「没跑」是真的 0 次）；
    - 未计时的老行（`elapsed_ms = 0`）**不进分位样本**（⛔ 当 0 ms 算，会把 p50 拉低）；
    - `primary_cause = ""` **不进归因分布**（空 = 这轮不是失败）；
    - 窗口内行数超上限 ⇒ `truncated = true`，⛔ 把部分样本说成全窗口。

    权限 = **本空间**：只读 `tenant_id` 自己的台账（⛔ 无超管全平台视图）。
    """
    from ..config import settings
    from ..utils.entity_graph_run_store import rows_since

    tenant_id = get_tenant(request)
    days = max(1, min(int(days or 30), 365))
    today = datetime.now().date()  # noqa: DTZ005 —— 与 `_cockpit` 同一时区口径
    since = datetime.combine(today - timedelta(days=days - 1), time.min)
    page = rows_since(tenant_id, since, limit=5000)
    rows = page["items"]
    out = _cockpit(rows, days=days)
    return {
        "enabled": bool(getattr(settings, "entity_graph_runs_enabled", True)),
        "retention_days": int(getattr(
            settings, "entity_graph_run_retention_days", 30) or 0),
        "window": {
            "days": days,
            "since": since.isoformat(),
            "sample": len(rows),
            "total": page["total"],
            "truncated": bool(page["truncated"]),
        },
        **out,
    }


# ── 串并案处置（专题屏）──────────────────────────────────────────────────
# 🔴 这里**只落人的决策**，不落簇本身：簇由 E6 每次运行重算，结果图不落库。
#    簇 id 由前端从 `done.clusters[].id` 原样回传；服务端手里没有图，
#    只能校验形状（⛔ 假装能挡伪造成员）。取舍写在 `entity_graph_cluster_store`。


class ClusterDecisionRequest(BaseModel):
    """一次人工处置。`cluster_id` 必须逐字等于 `done.clusters[].id`。

    🆕 `members` = 该簇的成员案件 id（S6 回测还原标注对用）。缺省 `None` ⇒
    保留库里已有的成员（⛔ 让一次不带成员的重判把旧成员抹掉）；服务端只验形状。
    """

    cluster_id: str = Field(..., max_length=32)
    decision: str = Field(..., max_length=16)
    note: str = Field("", max_length=255)
    members: list[str | int] | None = None


class ClusterReportRequest(BaseModel):
    cluster_id: str = Field(..., max_length=32)


@router.post("/clusters/report", dependencies=_GATE)
def generate_cluster_report(request: Request, req: ClusterReportRequest):
    """把一只候选簇生成正式串并研判报告，落研判报告库。"""
    from .routes_extraction_utils import _require_role
    from ..utils.audit_log import audit
    from ..utils.cluster_report import build_cluster_report

    _require_role(request, "analyst")
    tenant_id = get_tenant(request)
    username = str(request.scope.get("username") or "")
    try:
        out = build_cluster_report(tenant_id, req.cluster_id,
                                   username=username)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502,
                            detail=f"生成串并报告失败：{str(e)[:200]}") from e
    audit(username, "生成串并研判报告",
          f"空间={tenant_id} 簇={req.cluster_id} 报告={out.get('run_id')}",
          request.client.host if request.client else "")
    return {"ok": True, **out}


@router.post("/clusters/decision", dependencies=_GATE)
def save_cluster_decision(request: Request, req: ClusterDecisionRequest):
    """确认并案 / 排除。同簇覆盖；转待核走 `DELETE`。"""
    from ..utils.entity_graph_cluster_store import decide

    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")
    try:
        row = decide(tenant_id, username,
                     cluster_id=req.cluster_id, decision=req.decision,
                     note=req.note, members=req.members)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    # 🆕 S8a 旁路：确认 ⇒ 生成案例知识草稿；排除 ⇒ 撤下已有条目（幂等）。
    # 🔴 **永不抛**：知识条目是增强，⛔ 让一次草稿失败把处置变成 500。
    try:
        from ..entity_graph import case_knowledge as CK

        if req.decision == "confirmed":
            CK.on_cluster_confirmed(tenant_id, req.cluster_id,
                                    row.get("members") or [], username=username)
        else:
            CK.on_cluster_retired(tenant_id, req.cluster_id, username=username)
    except Exception as e:  # noqa: BLE001
        logger.warning("案例知识：处置后同步条目失败（处置已生效）：%s", e)
    return {"ok": True, "item": row}


@router.get("/clusters/pending", dependencies=_GATE)
def list_pending_clusters(request: Request):
    """侧栏「重复警情与串并」的待处置角标：当前候选簇里还没确认/排除的数量。"""
    from ..utils.entity_graph_cluster_store import for_clusters
    from ..utils.entity_graph_run_store import latest_similarity

    tenant_id = get_tenant(request)
    latest = latest_similarity(tenant_id)
    payload = latest.get("payload") if latest.get("evaluated") is True else None
    ids: list[str] = []
    for c in (payload or {}).get("clusters") or []:
        cid = str((c or {}).get("id") or "")
        if cid and cid not in ids:
            ids.append(cid)
    decided = {str(x.get("cluster_id") or "")
               for x in for_clusters(tenant_id, ids)}
    pending = [cid for cid in ids if cid not in decided]
    return {"ok": True, "pending": len(pending), "total": len(ids),
            "evaluated": latest.get("evaluated")}


@router.get("/clusters/decisions", dependencies=_GATE)
def list_cluster_decisions(request: Request, cluster_ids: str = "",
                           limit: int = 200):
    """`?cluster_ids=a,b` ⇒ 这批簇各自的判断（缺席 = 还没判）。

    不带 `cluster_ids` ⇒ 本空间最近的处置清单（「已处理」用）。
    🔴 缺席 ≠ 0：前端必须把「没行」画成「待确认」，⛔ 别画成 has decision。
    """
    from ..utils.entity_graph_cluster_store import for_clusters, recent

    tenant_id = get_tenant(request)
    ids = [x.strip() for x in str(cluster_ids or "").split(",") if x.strip()]
    if ids:
        return {"items": for_clusters(tenant_id, ids)}
    return {"items": [], "recent": recent(tenant_id, limit=limit)}


@router.delete("/clusters/decisions/{cluster_id}", dependencies=_GATE)
def undo_cluster_decision(request: Request, cluster_id: str):
    """转待核（删行）⇒ 界面回到「待确认」。没判过 ⇒ 404。"""
    from ..utils.entity_graph_cluster_store import clear

    try:
        ok = clear(get_tenant(request), cluster_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not ok:
        raise HTTPException(status_code=404, detail="这个簇还没有处置记录")
    # 🆕 S8a 旁路：转待核 ⇒ 对应知识条目失效（幂等，找不到 = 正常）。
    try:
        from ..entity_graph import case_knowledge as CK

        CK.on_cluster_retired(get_tenant(request), cluster_id,
                              username=request.scope.get("username", ""))
    except Exception as e:  # noqa: BLE001
        logger.warning("案例知识：转待核后失效条目失败（处置已生效）：%s", e)
    return {"ok": True}


# ── 自动研判计划（A9）────────────────────────────────────────────────────
# 🔴 计划存 `Tenant.config["investigation_plans"]`（不新开表）：低频写、天然属于
#    "本空间配置"，与 `agent_config` / 采集源同一条串行化路径。
# 🔴 执行身份恒为**创建者**（`created_by`），⛔ 不允许编辑时改朝换代：
#    改 `created_by` 等于换一个人的列级权限 / 行级规则去画图，而图长得一样。


class PlanSeed(BaseModel):
    """计划里的起始实体。`id` 是原始值（与 `/entity-graph/query` 同口径）。"""

    type: str = Field(..., max_length=32)
    id: str = Field(..., max_length=200)
    label: str | None = Field(default=None, max_length=200)


class PlanRequest(BaseModel):
    """一条计划。`id` 在 = 更新，不在 = 新建（与能力包同一条）。"""

    id: str | None = Field(default=None, max_length=32)
    name: str = Field(..., min_length=1, max_length=40)
    question: str = Field(..., min_length=1, max_length=2000)
    #: 5 字段 cron（`30 7 * * *` = 每天 07:30）；星期写 1~7，周日 = 7。
    cron: str = Field(..., min_length=1, max_length=64)
    seeds: list[PlanSeed] = Field(default_factory=list, max_length=20)
    depth: int | None = None
    steps: int | None = None
    datasource_id: str | None = Field(default=None, max_length=64)
    db_name: str | None = Field(default=None, max_length=128)
    #: 每天最多跑几次（1~24，默认 1）—— 成本闸，按台账数不按 tick 数。
    max_runs_per_day: int | None = None
    #: 🆕 数据范围：最近 N 天（0 = 不限）。折算成 `time_from/time_to` 进提示词时间块
    #: 与串并取数窗口；⛔ 不在这里收绝对日期（定时计划会过期）。
    recent_days: int | None = Field(default=None, ge=0, le=3650)
    enabled: bool = True


@router.get("/plans", dependencies=_GATE)
def list_plans(request: Request):
    """本空间的自动研判计划（含调度状态：上次触发 / 结果 / 原因）。

    🔴 `last_status = ""` = **还没触发过**，⛔ 别画成「上次成功」。
    """
    from ..utils.investigation_plan_store import MAX_PLANS, get_plan_store

    tenant_id = get_tenant(request)
    return {
        "max_plans": MAX_PLANS,
        "items": get_plan_store(tenant_id).list_plans(tenant_id),
    }


@router.post("/plans", dependencies=_GATE)
def upsert_plan(request: Request, req: PlanRequest):
    """新建 / 更新一条计划。`enabled=false` = 暂停（⛔ 不删）。"""
    from ..utils.investigation_plan_store import clean_plan, get_plan_store

    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")
    store = get_plan_store(tenant_id)
    now = datetime.now().isoformat(timespec="seconds")  # noqa: DTZ005 —— 与台账同一时区口径

    payload = req.model_dump()
    existing = store.get_plan(tenant_id, req.id) if req.id else None
    if req.id and existing is None:
        raise HTTPException(status_code=404, detail="这条计划不存在（可能已被删除）")
    if existing:
        # 🔴 调度状态与创建者**一律沿用旧值**：编辑计划不该把它改回「没跑过」，
        #    也不该换一个执行身份（见文件内注释）。
        payload.update({
            "id": existing["id"],
            "created_by": existing.get("created_by", ""),
            "created_at": existing.get("created_at", ""),
            "last_fired_key": existing.get("last_fired_key", ""),
            "last_status": existing.get("last_status", ""),
            "last_error": existing.get("last_error", ""),
            "last_run_at": existing.get("last_run_at", ""),
        })
    else:
        payload["created_by"] = username
        payload["created_at"] = now
    payload["updated_at"] = now
    try:
        plan = clean_plan(payload)
        saved = store.upsert_plan(tenant_id, plan)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if saved is None:
        raise HTTPException(status_code=404, detail="本空间不存在")
    return {"ok": True, "item": saved}


@router.delete("/plans/{plan_id}", dependencies=_GATE)
def delete_plan(request: Request, plan_id: str):
    """删除计划。不存在 ⇒ 404（⛔ 静默成功会让前端以为删掉了）。"""
    from ..utils.investigation_plan_store import get_plan_store

    tenant_id = get_tenant(request)
    if not get_plan_store(tenant_id).delete_plan(tenant_id, plan_id):
        raise HTTPException(status_code=404, detail="这条计划不存在")
    return {"ok": True}


@router.post("/plans/{plan_id}/run", dependencies=_GATE)
async def run_plan_now(request: Request, plan_id: str):
    """「试跑一次」：**后台**跑一次，立即返回；结果落运行台账（不占计划状态）。

    🔴 不同步等结果：一次研判最长 180s，反代 60s 就断 —— 等结果的写法在真库里
    必然超时，而且超时的那次其实还在花钱跑（用户会再点一次）。
    所以这个端点是 `async def`：只需要 `create_task`，不等结果。
    """
    from ..entity_graph.scheduler import get_investigation_scheduler
    from ..utils.investigation_plan_store import get_plan_store

    tenant_id = get_tenant(request)
    plan = get_plan_store(tenant_id).get_plan(tenant_id, plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="这条计划不存在")
    started = await get_investigation_scheduler(tenant_id).run_now(plan)
    return {"ok": True, **started}


# ── 全库串并挖掘（2026-11-29）──────────────────────────────────────────
# 🔴 与「研判运行顺带算相似度」**是两件事**：那边是开关（跑研判时算不算），
#    这里是独立任务（没有线索、定期扫全库）。两个开关各自答各自的问题。
# 🔴 执行身份 = **打开开关的人**（保存时记 `created_by`）；人离场 ⇒ 自动停用，
#    ⛔ 不回落系统身份（换成别人的列级权限去看同一批案件，簇长得一样）。


class MineRequest(BaseModel):
    """全库挖掘的**可写**字段；创建者与调度状态一律沿用旧值。"""

    enabled: bool = False
    #: 5 字段 cron（默认每天 02:00 = `0 2 * * *`；星期日写 7）。
    cron: str = Field(default="0 2 * * *", max_length=64)
    #: 数据范围：最近 N 天；**0 = 不限（全库）**。超过案件上限时整块降级并说明。
    recent_days: int = Field(default=0, ge=0, le=3650)


class MineRunRequest(BaseModel):
    """手工挖掘确认：预检有警告时，前端第二次点击带回来落审计。"""

    confirmed_warnings: list[str] = Field(default_factory=list, max_length=20)


def _mine_latest(tenant_id: str) -> dict | None:
    """挖掘快照的**摘要**（⛔ 不下发 payload：请求体里没有消费方）。"""
    from ..utils.similarity_snapshot_store import latest_any

    row = latest_any(tenant_id)
    if row is None:
        return None
    payload = row.get("payload") or {}
    return {
        "evaluated": row.get("evaluated"),
        "degraded": row.get("degraded") or "",
        "case_count": int(row.get("case_count") or 0),
        "clusters": len(payload.get("clusters") or []),
        "created_at": (row["created_at"].isoformat()
                       if row.get("created_at") else ""),
        "run_by": row.get("run_by") or "",
    }


@router.get("/similarity/mine", dependencies=_GATE)
def get_similarity_mine(request: Request):
    """本空间的全库挖掘配置 + 最近一次结果摘要。

    🔴 `latest = None` = **从没挖过**，⛔ 别画成「挖过、0 组」。
    """
    from ..entity_graph.similarity_mine import (
        DEFAULT_CRON, DEFAULT_RECENT_DAYS, get_mine_store,
    )
    from ..utils.investigation_plan_store import MAX_RECENT_DAYS

    from ..utils.mine_progress import get as get_mine_progress

    tenant_id = get_tenant(request)
    return {
        "config": get_mine_store(tenant_id).get(tenant_id),
        "latest": _mine_latest(tenant_id),
        "progress": get_mine_progress(tenant_id),
        "default_cron": DEFAULT_CRON,
        "default_recent_days": DEFAULT_RECENT_DAYS,
        "max_recent_days": MAX_RECENT_DAYS,
    }


@router.get("/similarity/mine/status", dependencies=_GATE)
def get_similarity_mine_status(request: Request):
    """轻量轮询：只回运行进度（没跑过 ⇒ `progress=null`）。"""
    from ..utils.mine_progress import get as get_mine_progress

    return {"progress": get_mine_progress(get_tenant(request))}


@router.get("/similarity/text-preview", dependencies=_GATE)
async def preview_similarity_text(request: Request):
    """跑批前预检：文本来源分布 + 掩码样例 + 警告（同执行身份/闸门）。"""
    from ..entity_graph.similarity_mine import preview_text_sources
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    return await preview_text_sources(get_tenant(request))


@router.put("/similarity/mine", dependencies=_GATE)
async def put_similarity_mine(request: Request, req: MineRequest):
    """保存配置。`enabled=true` 时记下**当前用户**为执行身份（首次保存时）。

    🔴 「关 → 开」的那一次立刻踢一轮，不等 cron：否则开关打开后界面仍说
    「从没挖过」（要到凌晨 2 点才有结果），用户会以为没生效 —— 这正是用户
    反馈「怎么还是去研判图谱跑一次」的那条缝。已启用时改时间/范围**不重跑**。
    """
    from ..entity_graph.similarity_mine import get_mine_store

    tenant_id = get_tenant(request)
    username = request.scope.get("username", "")
    store = get_mine_store(tenant_id)
    before = store.get(tenant_id)
    try:
        saved = store.save(tenant_id, req.model_dump(), username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if saved is None:
        raise HTTPException(status_code=404, detail="本空间不存在")
    kicked = False
    if req.enabled and not before.get("enabled"):
        from ..entity_graph.scheduler import get_investigation_scheduler

        res = await get_investigation_scheduler(tenant_id).run_mine_now()
        kicked = bool(res.get("started"))
    return {"ok": True, "config": saved, "started": kicked}


@router.post("/similarity/mine/run", dependencies=_GATE)
async def run_similarity_mine_now(request: Request,
                                  req: MineRunRequest | None = None):
    """「立即挖掘一次」：**后台**跑，立即返回。

    🔴 不同步等结果：全库扫描可能几十秒到几分钟，反代 60s 就断；等超时的那次
    其实还在算（用户会再点一次）。结果落快照，串并屏下一次读取就能看到。
    """
    from ..entity_graph.scheduler import get_investigation_scheduler
    from ..utils.audit_log import audit

    tenant_id = get_tenant(request)
    if req and req.confirmed_warnings:
        audit(str(request.scope.get("username") or ""), "全库挖掘确认",
              "预检警告后仍启动：" + "；".join(req.confirmed_warnings)[:500],
              request.client.host if request.client else "")
    started = await get_investigation_scheduler(tenant_id).run_mine_now()
    return {"ok": True, **started}


# ── 空间默认配色（B 批）────────────────────────────────────────────────
# 配色是**两个维度**里的「配色」那一维（与产品的明/暗 `nl2sql-theme` 正交）：
#   用户侧 = 前端 localStorage（顶栏切换器自己写，服务端不参与）；
#   空间侧 = 本端点，影响**没自己选过**的人（演示空间默认「指挥中心」那种用法）。
# 开屏取值顺序（前端）：URL `?palette=` > 用户 localStorage > 本端点 > `archive`。
# 🔴 改了**不推给已经打开的页面**：跟随会让全空间的屏在管理员保存的瞬间集体重画
#    （还各自重跑一次 loader）。新值下一次开屏生效 —— 这是刻意的，别加轮询。

class UiPaletteRequest(BaseModel):
    palette: str = Field(..., max_length=32)


@router.get("/ui", dependencies=_GATE)
def investigation_ui(request: Request):
    """轻读：本空间的默认配色 + 来源 + 当前用户能不能改。⛔ 不碰数据源。

    `source` ∈ `space` / `invalid` / `default`。`invalid` = 库里存了个白名单外的值：
    生效值回落 `archive`，但**必须说出来**（⛔ 静默当成没配过，管理员会以为配上了）。
    """
    from ..utils.investigation_config import PALETTES, get_investigation_config_store

    tenant_id = get_tenant(request)
    store = get_investigation_config_store()
    palette, source = store.palette(tenant_id)
    return {
        "palette": palette,
        "source": source,
        "palettes": list(PALETTES),
        # 缺键/畸形 = True（用户 2026-12-05 拍板）；前端据此决定详情是否默认明文。
        "personnel_identifiers_default_raw": store.personnel_default_raw(tenant_id),
        "personnel_victim_identifiers_default_raw":
            store.personnel_victim_raw(tenant_id),
        "can_set": request.scope.get("role", "") in ("admin", "super_admin"),
    }


@router.put("/ui", dependencies=_GATE)
async def set_investigation_ui(req: UiPaletteRequest, request: Request):
    """写空间默认配色（空间管理员）。未知值 ⇒ 400（⛔ 静默回落会让管理员以为配上了）。"""
    from ..utils.audit_log import audit
    from ..utils.investigation_config import PALETTES, get_investigation_config_store

    # 角色门：**引用**唯一实现，⛔ 别在这里再写一份 `role in (...)` 判等
    from .routes_crud_stats import _require_admin

    username, tenant_id, _ = _require_admin(request)
    if req.palette not in PALETTES:
        raise HTTPException(
            status_code=400,
            detail=f"未知的运行配色：{req.palette}（可用：{'/'.join(PALETTES)}）")
    stored = get_investigation_config_store().set_palette(tenant_id, req.palette)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
    audit(username, "修改空间默认配色",
          f"空间={tenant_id} 默认配色={stored}（只影响没自己选过的人）",
          request.client.host if request.client else "")
    return {"palette": stored, "source": "space"}


# ── B0 案件类型治理 ──────────────────────────────────────────────────────
# 客户 raw `case_type` → 规范类型名 + 大类组名。**重活在人**：扫描只是把库里
# 真实的码抬上来，模型提议永远停在 `pending`，只有管理员 PUT 才 `approved`。
# 🔴 只有 approved 参与语义类型组/覆盖率；`pending` 不是「已经治理好」。
# 🔴 样例只存案件 id；提议时现取现掩码，⛔ 落正文/PII（与 S4 同一把掩码）。


class TypeGovernanceScanRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    samples: int = Field(3, ge=1, le=3)
    #: 第 1 步检测出的候选字段；必须由用户确认后再传，默认兼容旧 case_type。
    source_field: str = Field("case_type", max_length=64)


class TypeGovernanceProposeRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    raw_codes: list[str] | None = None
    limit: int = Field(20, ge=1, le=20)
    #: 重新提议已有 pending 提议（approved 永远不动）。
    force: bool = False


class TypeGovernanceApproveRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    raw_code: str = Field(..., max_length=64)
    canonical_label: str = Field("", max_length=64)
    group_hint: str = Field("", max_length=64)
    taxonomy_id: str = Field("", max_length=32)
    behavior_key: str = Field("", max_length=128)
    status: str = Field("approved", max_length=16)
    note: str = Field("", max_length=255)


class TypeGovernanceRuleRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    raw_codes: list[str] | None = None
    limit: int = Field(200, ge=1, le=500)


class TypeGovernanceAutoMapRequest(BaseModel):
    """扫描后的自动映射：规则优先，未命中的再交给模型；仍是待审。"""
    datasource_id: str = Field("", max_length=64)
    limit: int = Field(20, ge=1, le=20)


class TypeGovernanceResetRequest(BaseModel):
    """把所有治理行恢复为待审；保留标签/置信度/映射，⛔ 不删除。"""
    datasource_id: str = Field("", max_length=64)


class TypeGovernanceRebuildRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)


class TypeGovernanceBulkRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    raw_codes: list[str] | None = None
    min_confidence: float = Field(0.85, ge=0.0, le=1.0)
    limit: int = Field(200, ge=1, le=500)


class TypeGovernanceImportRequest(BaseModel):
    datasource_id: str = Field("", max_length=64)
    csv_text: str = Field(..., max_length=2_000_000)


class CaseTypeOverrideRequest(BaseModel):
    """单案类型覆盖：一个 raw_code 里混不同案件时的唯一纠正口。"""
    datasource_id: str = Field("", max_length=64)
    taxonomy_id: str = Field("", max_length=32)
    taxonomy_path: str = Field("", max_length=255)
    taxonomy_level: int = Field(0, ge=0, le=4)
    behavior_key: str = Field("", max_length=128)
    canonical_label: str = Field("", max_length=64)
    linkable: bool = True


def _gov_ds(request: Request, ds_id: str) -> tuple[str, str]:
    """解析治理目标数据源。空值且只有一个 ⇒ 自动选中；多个 ⇒ 必须显式给。"""
    from ..utils.datasource_store import get_datasource_store
    from ..utils.generated_data import GENERATED_SENTINEL

    tenant_id = get_tenant(request)
    items = [it for it in get_datasource_store().list(tenant_id)
             if str(it.get("id") or "")
             and str(it.get("id")) != GENERATED_SENTINEL]
    if not items:
        raise HTTPException(status_code=400,
                            detail="本空间还没有可用数据源，先接入案件库")
    if not ds_id:
        if len(items) == 1:
            return tenant_id, str(items[0]["id"])
        raise HTTPException(status_code=400,
                            detail="本空间有多个数据源，必须指定 datasource_id")
    for it in items:
        if str(it.get("id")) == ds_id:
            return tenant_id, ds_id
    raise HTTPException(status_code=404, detail="数据源不存在")


def _schedule_type_rebuild(background_tasks: BackgroundTasks, tenant_id: str,
                           ds_id: str, username: str) -> None:
    from ..entity_graph.type_groups import auto_rebuild_after_approval

    background_tasks.add_task(auto_rebuild_after_approval,
                              tenant_id, ds_id, username)


class TypeClassifyRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    #: `rule`（默认，零成本）/ `auto`（规则低置信度时才调模型兜底）。
    mode: str = Field("rule", max_length=8)


class ImplicitSchemaRequest(BaseModel):
    label: str = Field("", max_length=64)
    keys: dict[str, dict] = Field(default_factory=dict)


class ImplicitSuggestRequest(BaseModel):
    l2: str = Field(..., max_length=64)
    key: str = Field(..., max_length=32)
    #: 维度中文名（如“接触渠道”），让模型知道要提炼哪一类标签。
    label: str = Field("", max_length=64)
    values: list[str] = Field(default_factory=list, max_length=200)
    samples: list[str] = Field(default_factory=list, max_length=20)
    pack_id: str = Field("public-security", max_length=64)


@router.get("/implicit-schemas", dependencies=_GATE)
def get_implicit_schemas(request: Request, pack_id: str = "public-security"):
    """隐性特征 Schema 注册表（按领域包/诈骗类型）。"""
    from ..entity_graph.implicit_schema_store import load_registry
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    return load_registry(pack_id)


@router.put("/implicit-schemas/l2/{l2_name}", dependencies=_GATE)
def put_implicit_schema(request: Request, l2_name: str,
                        req: ImplicitSchemaRequest,
                        pack_id: str = "public-security"):
    """保存某个 L2 大类的隐性 Schema；版本随内容自动变。"""
    from ..entity_graph.implicit_schema_store import (
        load_registry, save_l2_schema,
    )
    from ..utils.audit_log import audit
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    try:
        saved = save_l2_schema(l2_name, label=req.label,
                               keys=req.keys, pack_id=pack_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "保存隐性特征Schema",
          f"包={pack_id} L2={saved.get('l2')} 版本={saved.get('version')}",
          request.client.host if request.client else "")
    return {"ok": True, "schema": saved, "registry": load_registry(pack_id)}


@router.get("/case-type-options", dependencies=_GATE)
def get_case_type_options(request: Request, datasource_id: str = ""):
    """案件类型码 + 字典名，供隐性 Schema 等下拉使用。"""
    from ..utils.case_type_governance_store import case_type_options
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    return {"datasource_id": ds_id,
            "items": case_type_options(tenant_id, ds_id)}


@router.get("/implicit-schemas/stats", dependencies=_GATE)
def get_implicit_schema_stats(request: Request):
    """最近一次挖掘的隐性特征分布与「其他」样例（只读）。"""
    from ..utils.similarity_snapshot_store import latest_with_payload
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    latest = latest_with_payload(get_tenant(request))
    payload = (latest or {}).get("payload") or {}
    return {"snapshot_at": str((latest or {}).get("created_at") or ""),
            "implicit": payload.get("implicit")}


@router.post("/implicit-schemas/suggest", dependencies=_GATE)
async def suggest_implicit_values(request: Request, req: ImplicitSuggestRequest):
    """根据「其他」样例让模型提议新枚举值；只建议，⛔ 不自动写 schema。"""
    import json

    from ..cost.store import RECORD_TYPE_INVESTIGATION
    from ..llm.langchain_agent import _build_llm
    from ..utils.audit_log import audit
    from ..utils.json_extract import extract_json_object
    from ..utils.similarity_snapshot_store import latest_with_payload
    from .routes_crud_stats import _require_admin

    username, tenant_id, _super = _require_admin(request)
    samples = [str(s).strip() for s in req.samples if str(s).strip()][:10]
    if not samples:
        from ..entity_graph.implicit_schema_store import canonical_l2

        latest = latest_with_payload(tenant_id)
        implicit = ((latest or {}).get("payload") or {}).get("implicit") or {}
        schema_id = f"{req.pack_id}/l2:{canonical_l2(req.l2)}"
        samples = (((implicit.get("other_samples") or {}).get(schema_id) or {})
                   .get(req.key) or [])[:10]
    if not samples:
        return {"ok": True, "values": [], "reason": "没有可用的「其他」样例"}
    prompt = (
        "你在维护警情隐性特征枚举。字段："
        + (req.label or req.key) + f"（key={req.key}）。\n"
        "现有枚举值：" + (" / ".join(req.values) if req.values else "（空）")
        + "\n下面是从「其他」类抽出的原文样例。请归纳最多 5 个"
        "**可直接放进枚举**的标签，不是摘要、不是原句。\n"
        "硬性要求：\n"
        "1. 每个值 2~8 个汉字，最多 12 字；名词或动宾短语；\n"
        "2. ⛔ 含句号/逗号/分号/问号/感叹号，⛔ 写完整句子；\n"
        "3. ⛔ 具体人名、电话、金额、账号、公司名；\n"
        "4. 每个值只描述一个特征，彼此互斥；\n"
        "5. 与现有枚举不重复；宁缺毋滥，没有合适值就返回空数组；\n"
        "6. 只输出 JSON：{\"values\":[\"...\"]}。\n"
        "好例：虚假APP、屏幕共享、保密恐吓、拉黑失联、小额试探\n"
        "坏例：对方让我下载一个叫XX的APP、事主通过电话联系对方\n\n样例：\n"
        + "\n".join(f"- {s}" for s in samples)
    )
    try:
        llm = _build_llm(temperature=0.0, cost_label="investigation",
                         cost_username=username,
                         record_type=RECORD_TYPE_INVESTIGATION)
        from langchain_core.messages import HumanMessage, SystemMessage

        resp = await llm.ainvoke([SystemMessage(content=prompt),
                                  HumanMessage(content="请给出候选枚举值。")])
    except Exception as e:  # noqa: BLE001 —— 建议是辅助，不 500
        raise HTTPException(status_code=503,
                            detail=f"模型不可用：{str(e)[:200]}") from e
    raw = resp.content if hasattr(resp, "content") else str(resp)
    try:
        obj = json.loads(extract_json_object(str(raw)) or "{}")
    except (TypeError, ValueError):
        obj = {}
    existing = {str(v) for v in req.values}
    values = []
    for value in (obj.get("values") or []) if isinstance(obj, dict) else []:
        text = " ".join(str(value or "").split()).strip(" 　-—·•\"'“”‘’")
        # 🔴 模型偶尔仍会返回整句；句读/过长的一律不要，⛔ 塞进枚举。
        if (not text or len(text) > 16
                or any(ch in text for ch in "。！？!?；;，,")):
            continue
        if text not in existing and text not in values:
            values.append(text)
    audit(username, "建议隐性Schema新值",
          f"L2={req.l2} key={req.key} 候选={values}",
          request.client.host if request.client else "")
    return {"ok": True, "values": values[:5],
            "samples": len(samples), "reason": ""}


@router.get("/type-taxonomy", dependencies=_GATE)
def get_type_taxonomy():
    """警情类型主数据（只读）。文件缺失 ⇒ 空树，不 500。"""
    from ..utils.case_type_taxonomy import get_taxonomy

    tax = get_taxonomy()
    return {"version": tax.version, "tree": tax.tree()}


@router.post("/type-classify", dependencies=_GATE)
async def classify_case_type(request: Request, req: TypeClassifyRequest):
    """警情文本 → taxonomy 节点（规则优先；`mode=auto` 才调模型兜底）。"""
    from ..utils.case_type_classifier import classify_text, classify_text_llm
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    if str(req.mode or "rule").lower() == "auto":
        return await classify_text_llm(
            req.text, username=str(request.scope.get("username") or ""))
    return classify_text(req.text)


@router.get("/type-governance", dependencies=_GATE)
def list_type_governance(request: Request, datasource_id: str = "",
                         status: str = "", limit: int = 100,
                         offset: int = 0):
    """治理清单。`total` 是**当前 status 筛选下**的行数（不受分页影响）；
    `pending` 必须肉眼可见，⛔ 只回 approved。"""
    from ..utils.case_type_governance_store import list_rows
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    return list_rows(tenant_id, ds_id, status=(status or None),
                     limit=limit, offset=offset)


@router.get("/type-governance/coverage", dependencies=_GATE)
def type_governance_coverage(request: Request, datasource_id: str = ""):
    """加权案件覆盖率 + 治理版本。0 案件 ⇒ `case_coverage=0.0`（不是 null）。"""
    from ..utils.case_type_governance_store import coverage
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    return coverage(tenant_id, ds_id)


@router.get("/type-governance/sources", dependencies=_GATE)
def type_governance_sources(request: Request, datasource_id: str = ""):
    """只读检测原始类型来自哪张表/哪些字段，供扫描前人工确认。"""
    from ..utils.case_type_governance_store import detect_sources
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    return detect_sources(tenant_id, ds_id)


@router.get("/type-overrides", dependencies=_GATE)
def list_case_type_overrides(request: Request, datasource_id: str = "",
                             case_id: str = "", limit: int = 100):
    """单案覆盖清单；给 case_id 则只回那一条（没有 ⇒ `item=null`）。"""
    from ..utils import case_type_override_store as store
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    if str(case_id or "").strip():
        return {"datasource_id": ds_id,
                "item": store.get(tenant_id, ds_id, case_id)}
    return {"datasource_id": ds_id,
            "items": store.list_recent(tenant_id, ds_id, limit=limit)}


@router.put("/type-overrides/{case_id}", dependencies=_GATE)
def put_case_type_override(request: Request, case_id: str,
                           req: CaseTypeOverrideRequest):
    """人工纠正一起案件的 taxonomy；相似度优先读它，再回退按码映射。"""
    from ..utils import case_type_override_store as store
    from ..utils.audit_log import audit
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    if not (req.taxonomy_id or req.behavior_key):
        raise HTTPException(status_code=400,
                            detail="taxonomy_id / behavior_key 至少要有一个")
    try:
        item = store.upsert(
            tenant_id, ds_id, case_id,
            taxonomy_id=req.taxonomy_id, taxonomy_path=req.taxonomy_path,
            taxonomy_level=req.taxonomy_level, behavior_key=req.behavior_key,
            canonical_label=req.canonical_label, linkable=req.linkable,
            username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "纠正单案案件类型",
          f"空间={tenant_id} 数据源={ds_id} 案件={case_id} "
          f"类型={req.taxonomy_path or req.canonical_label}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "item": item}


@router.delete("/type-overrides/{case_id}", dependencies=_GATE)
def delete_case_type_override(request: Request, case_id: str,
                              datasource_id: str = ""):
    """撤销单案覆盖，回到按 raw_code 的 approved 映射。"""
    from ..utils import case_type_override_store as store
    from ..utils.audit_log import audit
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    removed = store.delete(tenant_id, ds_id, case_id)
    audit(username, "撤销单案案件类型覆盖",
          f"空间={tenant_id} 数据源={ds_id} 案件={case_id}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "removed": removed}


@router.post("/type-governance/scan", dependencies=_GATE)
def scan_type_governance(request: Request, req: TypeGovernanceScanRequest):
    """扫描 distinct 案由码。幂等；⛔ 不覆盖 approved 的规范名/状态。"""
    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import scan
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    try:
        result = scan(tenant_id, ds_id, username=username,
                      samples=req.samples, source_field=req.source_field)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "扫描案件类型治理",
          f"空间={tenant_id} 数据源={ds_id} 码={result.get('codes')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **result}


@router.post("/type-governance/rule-propose", dependencies=_GATE)
def rule_propose_type_governance(request: Request,
                                 req: TypeGovernanceRuleRequest):
    """用 taxonomy 节点名做**规则映射**，不调模型；未命中留给模型提议。"""
    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import rule_propose
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    try:
        result = rule_propose(tenant_id, ds_id, username=username,
                              raw_codes=req.raw_codes, limit=req.limit)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "规则映射案件类型",
          f"空间={tenant_id} 数据源={ds_id} 提议={result.get('proposed')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **result}


@router.post("/type-governance/auto-map", dependencies=_GATE)
async def auto_map_type_governance(request: Request,
                                   req: TypeGovernanceAutoMapRequest):
    """扫描后的固定代码路径：先规则映射，未命中再模型补漏。

    🔴 界面上⛔ 不再让用户在「规则 / 模型」之间二选一；两者都只写 pending，
    仍然必须人工批准。模型失败时规则结果保留，返回 `model.status=error`。
    """
    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import propose, rule_propose
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    rule = await asyncio.to_thread(
        rule_propose, tenant_id, ds_id, username=username,
        raw_codes=None, limit=req.limit)
    try:
        model = await propose(tenant_id, ds_id, username=username,
                              raw_codes=None, limit=req.limit)
    except RuntimeError as e:
        # 规则已落库；模型失败不能把整次自动映射判成失败。
        model = {"status": "error", "proposed": 0,
                 "error": str(e) or type(e).__name__}
    audit(username, "自动映射案件类型",
          f"空间={tenant_id} 数据源={ds_id} "
          f"规则={rule.get('proposed')} 模型={model.get('proposed')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id,
            "rule": rule, "model": model}


@router.post("/type-governance/propose", dependencies=_GATE)
async def propose_type_governance(request: Request,
                                  req: TypeGovernanceProposeRequest):
    """让治理模型给 pending/unknown 提议。**永不自动批准**。

    🔴 走主/agent 模型（本仓没有独立小模型）；成本标 `investigation`。
    模型失败 ⇒ 502，已落库的旧提议不动。
    """
    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import propose
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    try:
        result = await propose(tenant_id, ds_id, username=username,
                               raw_codes=req.raw_codes, limit=req.limit,
                               force=req.force)
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=f"治理模型失败：{e}") from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "提议案件类型治理",
          f"空间={tenant_id} 数据源={ds_id} 提议={result.get('proposed')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **result}


@router.put("/type-governance/approve", dependencies=_GATE)
def approve_type_governance(request: Request,
                            req: TypeGovernanceApproveRequest,
                            background_tasks: BackgroundTasks):
    """人工批准/改名/忽略/标未知。`approved` 必须有规范名。"""
    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import approve
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    try:
        row = approve(tenant_id, ds_id, req.raw_code,
                      canonical_label=req.canonical_label,
                      group_hint=req.group_hint,
                      taxonomy_id=req.taxonomy_id,
                      behavior_key=req.behavior_key,
                      status=req.status, note=req.note, username=username)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    audit(username, "审批案件类型治理",
          f"空间={tenant_id} 数据源={ds_id} 码={row.get('raw_code')} "
          f"状态={row.get('status')} 规范名={row.get('canonical_label')}",
          request.client.host if request.client else "")
    if row.get("status") == "approved":
        # 审批响应先回；重建在后台跑（覆盖率达标才真的跑）。
        _schedule_type_rebuild(background_tasks, tenant_id, ds_id, username)
    return {"ok": True, "item": row}


@router.post("/type-governance/reset", dependencies=_GATE)
def reset_type_governance(request: Request,
                          req: TypeGovernanceResetRequest):
    """全部恢复为待审（含已批准/驳回/未识别），便于重新批量批准。"""
    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import reset_status
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    result = reset_status(tenant_id, ds_id, username=username)
    audit(username, "恢复案件类型治理为待审",
          f"空间={tenant_id} 数据源={ds_id} 行数={result.get('reset')}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, **result}


@router.post("/type-governance/bulk-approve", dependencies=_GATE)
def bulk_approve_type_governance(request: Request,
                                 req: TypeGovernanceBulkRequest,
                                 background_tasks: BackgroundTasks):
    """批量批准高置信提议（只动已有规范名的 pending 行）。"""
    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import bulk_approve
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    result = bulk_approve(tenant_id, ds_id, username=username,
                          raw_codes=req.raw_codes,
                          min_confidence=req.min_confidence,
                          limit=req.limit)
    audit(username, "批量批准案件类型",
          f"空间={tenant_id} 数据源={ds_id} 批准={result.get('approved')}",
          request.client.host if request.client else "")
    if result.get("approved"):
        _schedule_type_rebuild(background_tasks, tenant_id, ds_id, username)
    return {"ok": True, "datasource_id": ds_id, **result}


@router.get("/type-governance/export", dependencies=_GATE)
def export_type_governance(request: Request, datasource_id: str = ""):
    """导出治理清单 CSV（不含样例正文/PII）。"""
    import csv
    import io

    from ..utils.case_type_governance_store import all_rows
    from .routes_crud_stats import _require_admin

    _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    cols = ["raw_code", "raw_name", "canonical_label", "group_hint",
            "taxonomy_id", "taxonomy_path", "taxonomy_level",
            "behavior_key", "status", "source", "confidence", "case_count",
            "reason"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in all_rows(tenant_id, ds_id):
        writer.writerow({k: ("" if row.get(k) is None else row.get(k))
                         for k in cols})
    body = "﻿" + buf.getvalue()
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition":
                 f'attachment; filename="case-type-governance-{ds_id}.csv"'},
    )


@router.post("/type-governance/import", dependencies=_GATE)
def import_type_governance(request: Request,
                           req: TypeGovernanceImportRequest,
                           background_tasks: BackgroundTasks):
    """CSV 导入：按 raw_code 更新已有行；未扫描的码逐条报错。"""
    import csv
    import io

    from ..utils.audit_log import audit
    from ..utils.case_type_governance_store import import_rows
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    text = str(req.csv_text or "").lstrip("﻿")
    try:
        rows = list(csv.DictReader(io.StringIO(text)))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"CSV 解析失败：{e}") from e
    if not rows:
        raise HTTPException(status_code=400, detail="CSV 没有数据行")
    result = import_rows(tenant_id, ds_id, rows, username=username)
    audit(username, "导入案件类型治理",
          f"空间={tenant_id} 数据源={ds_id} 更新={result.get('updated')} "
          f"跳过={result.get('skipped')}",
          request.client.host if request.client else "")
    if result.get("updated"):
        _schedule_type_rebuild(background_tasks, tenant_id, ds_id, username)
    return {"ok": True, "datasource_id": ds_id, **result}


@router.post("/type-governance/rebuild", dependencies=_GATE)
async def rebuild_type_groups(request: Request,
                              req: TypeGovernanceRebuildRequest):
    """重建 B1 语义类型组快照（显式动作，⛔ 每次研判现算）。

    只有 approved 参与；有 `group_hint` 直接按 hint 分组，没有 hint 的才 embedding。
    快照带治理版本；治理表再变 ⇒ 运行时自动降级精确匹配，等下次重建。
    """
    from ..entity_graph.type_groups import build_snapshot
    from ..utils.audit_log import audit
    from .routes_crud_stats import _require_admin

    username, _tenant, _super = _require_admin(request)
    tenant_id, ds_id = _gov_ds(request, req.datasource_id)
    try:
        snap = await build_snapshot(tenant_id, ds_id, username=username)
    except Exception as e:  # noqa: BLE001 —— embedding/存储失败都翻成可读 502
        raise HTTPException(status_code=502, detail=f"类型组重建失败：{e}") from e
    if snap is None:
        raise HTTPException(status_code=404, detail="本空间不存在")
    audit(username, "重建语义类型组",
          f"空间={tenant_id} 数据源={ds_id} "
          f"组={len(snap.get('groups') or [])} 码={len(snap.get('raw_to_group') or {})}",
          request.client.host if request.client else "")
    return {"ok": True, "datasource_id": ds_id, "snapshot": {
        "governance_version": snap.get("governance_version") or "",
        "mode": snap.get("mode") or "",
        "degraded": snap.get("degraded") or "",
        "grey_pairs": int(snap.get("grey_pairs") or 0),
        "groups": snap.get("groups") or [],
        "mapped_codes": len(snap.get("raw_to_group") or {}),
        "unresolved": snap.get("unresolved") or [],
    }}


@router.get("/type-groups", dependencies=_GATE)
def get_type_groups(request: Request, datasource_id: str = ""):
    """当前类型组快照 + 是否过期。`snapshot=null` = **还没重建过**。"""
    from ..utils.case_type_governance_store import governance_version
    from ..utils.case_type_group_store import get_store
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id, ds_id = _gov_ds(request, datasource_id)
    from ..entity_graph.type_groups import MIN_COVERAGE
    from ..utils.case_type_governance_store import coverage

    snap = get_store().get(tenant_id, ds_id)
    current = governance_version(tenant_id, ds_id)
    stale = bool(snap and str(snap.get("governance_version") or "") != current)
    cov = coverage(tenant_id, ds_id)
    return {"snapshot": snap, "current_governance_version": current,
            "stale": stale,
            "min_coverage": MIN_COVERAGE,
            "case_coverage": float(cov.get("case_coverage") or 0.0),
            "gate_ok": float(cov.get("case_coverage") or 0.0) >= MIN_COVERAGE,
            "coverage": cov}


# ── 串并硬门（时间窗 / 空间模式）──────────────────────────────────────────
# 🔴 空间级配置：缺键回落 180 天 / radius / 3km，存量行为逐字节不变。
# 🔴 `max_days=0` 是合法的「不限」，⛔ 用 `or 180` 把它吞回默认。

class InvestigationGateRequest(BaseModel):
    max_days: int = Field(180, ge=0, le=3650)
    space_mode: str = Field("radius", max_length=16)
    space_km: float = Field(3.0, ge=0.1, le=50)
    #: 空串 = 按领域包；非法值由 store 归一回空串（⛔ 400 打断研判）。
    type_gate_mode: str = Field("", max_length=32)
    #: `transition` 模式的有向转换表；store 负责清理/限量。
    transitions: dict[str, list[str]] = Field(default_factory=dict)


@router.get("/gate", dependencies=_GATE)
def get_investigation_gate(request: Request):
    from ..utils.investigation_gate_store import DEFAULTS, get_gate_store
    from .routes_extraction_utils import _require_role

    _require_role(request, "analyst")
    tenant_id = get_tenant(request)
    return {"gate": get_gate_store().get(tenant_id), "defaults": DEFAULTS}


@router.put("/gate", dependencies=_GATE)
def put_investigation_gate(request: Request, req: InvestigationGateRequest):
    from ..utils.audit_log import audit
    from ..utils.investigation_gate_store import get_gate_store
    from .routes_crud_stats import _require_admin

    if req.space_mode not in ("radius", "district", "off"):
        raise HTTPException(status_code=400,
                            detail="space_mode 只能是 radius / district / off")
    from ..utils.investigation_gate_store import TYPE_GATE_MODES

    if req.type_gate_mode not in TYPE_GATE_MODES:
        raise HTTPException(
            status_code=400,
            detail="type_gate_mode 只能是 "
                   + " / ".join(m or "（按领域包）" for m in TYPE_GATE_MODES))
    username, tenant_id, _super = _require_admin(request)
    saved = get_gate_store().save(tenant_id, req.model_dump())
    if saved is None:
        raise HTTPException(status_code=404, detail=f"空间 '{tenant_id}' 不存在")
    audit(username, "修改串并硬门",
          f"空间={tenant_id} 时间窗={saved['max_days']}天 空间={saved['space_mode']}"
          f" {saved['space_km']}km",
          request.client.host if request.client else "")
    return {"gate": saved}
