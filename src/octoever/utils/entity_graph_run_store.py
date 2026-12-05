"""研判图谱运行台账（E8）：每次跑完落一条「统计 + 步骤摘要」。

## 为什么只存摘要

研判的**结果图不落库**（一次跑太久只会得到一张看不完的图，路线图 §9.9），
这里要回答的是**运营口径**问题：这个空间最近失败率多少、失败在哪一档、
每次跑了几步花了多久。所以：

- ✅ 存：终止原因、E4 单主因、步数、失败/空结果步数、节点/边数、耗时、逐步骤摘要；
- ⛔ 不存：节点载荷、边、行样本、`brief` 全文、模型原文；
- ⛔ 默认不存 SQL 原文（`entity_graph_run_keep_sql`，默认关）——
  台账可能被更多人看到，SQL 里带业务表名与常量。
- ✅ **唯一例外**：`similarity_payload` 存 S5 候选簇的**瘦身 JSON**
  （簇 id / 成员案件 id / 依据 / 参数），串并屏靠它列出上次的真候选簇并就地处置。
  ⛔ 仍不存节点/边/行样本；列表端点不下发这一列。

## 失败形态

**写台账 fail-soft**（记 warning 后继续）：这是一条旁路遥测，⛔ 不能因为它把
SSE 流打断 —— 用户没拿到研判结果比少一条统计严重得多。
（对比：实体归一**判断**的写路径不 fail-soft，那是"用户点了确认"，见
`entity_graph_merge_store` 的模块注释。）

## 保留

`entity_graph_run_retention_days`（默认 30 天；0 = 不清理）。每次写入时顺手清
**本租户**过期行 —— 不需要后台任务，表按 `(tenant_id, created_at)` 有索引。
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

__all__ = [
    "count_for_tenant",
    "count_since",
    "get_by_id",
    "latest_similarity",
    "purge_expired",
    "recent",
    "record",
    "rows_since",
    "summarize_done",
    "trim_similarity_payload",
]

logger = logging.getLogger(__name__)

#: 台账里 `steps_summary` 最多保留多少步（done.steps 本身已按 steps 预算有界，
#: 这里只是给"以后预算改大"留一道闸，⛔ 不改变统计口径 —— 截断时如实带回 `steps_dropped`）。
MAX_SUMMARY_STEPS = 40
#: 单步 purpose / sql 的落库上限。
_MAX_TEXT = 200
_MAX_SQL = 500


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _settings():
    from ..config import settings

    return settings


def summarize_step(step: dict, *, keep_sql: bool = False) -> dict:
    """一步 ⇒ 摘要行。**只留可聚合的键**，⛔ 行样本 / 列名 / RLS 详情都不进台账。"""
    state = str(step.get("state") or "")
    out: dict[str, Any] = {
        "step_id": step.get("step_id"),
        "purpose": str(step.get("purpose") or "")[:_MAX_TEXT],
        "state": state,
        "row_count": int(step.get("row_count") or 0),
        "elapsed_ms": int(step.get("elapsed_ms") or 0),
        "llm_ms": int(step.get("llm_ms") or 0),
        "truncated": bool(step.get("truncated")),
    }
    cause = str(step.get("cause") or "")
    if cause:
        out["cause"] = cause
    if state in ("denied", "failed"):
        out["gate"] = str(step.get("gate") or "")
        out["code"] = str(step.get("code") or "")
    if step.get("degraded"):
        out["degraded"] = True
    if keep_sql:
        out["sql"] = str(step.get("sql") or "")[:_MAX_SQL]
    return out


def summarize_done(done: dict, *, keep_sql: bool = False) -> dict:
    """`done` 载荷 ⇒ 台账行字段（纯函数，便于用例钉口径）。

    🔴 三态：`stats.steps_used = 0` 是合法的（一个 SQL 都没跑就终止）；
    失败归因 `primary = ""` 表示"这轮不是失败"，⛔ 别补一个"正常"档。
    """
    stats = done.get("stats") or {}
    steps = list(done.get("steps") or [])
    summary = [summarize_step(s, keep_sql=keep_sql) for s in steps[:MAX_SUMMARY_STEPS]]
    buckets = done.get("failure_buckets") or {}
    counts = {k: int(v or 0) for k, v in (buckets.get("counts") or {}).items()}
    # 🆕 预警流三态：`labels` 块**有没有真的判**。`evaluated=False` 时把原因留下，
    # 读面据此显示「最近一次没判标签」，⛔ 不把 0 命中画成平安。
    labels_block = done.get("labels") or {}
    labels_evaluated = bool(labels_block.get("evaluated"))
    labels_reason = "；".join(
        str(s.get("reason") or "") for s in (labels_block.get("skipped") or [])
        if str(s.get("reason") or ""))[:200]
    # 🆕 S5 串并相似度三态：**键在不在**决定 `similarity_evaluated` 是 NULL / True / False
    # （开关关 ⇒ `done` 里根本没有 `similarity` 键 ⇒ NULL = 没跑，⛔ 读成"0 个簇"）。
    sim = done.get("similarity")
    if isinstance(sim, dict):
        sim_evaluated = bool(sim.get("evaluated"))
        sim_clusters = len(sim.get("clusters") or []) if sim_evaluated else 0
        sim_cases = int(sim.get("case_count") or 0) if sim_evaluated else 0
        sim_degraded = str(((sim.get("degraded") or {}).get("reason")) or "")[:32]
    else:
        sim_evaluated, sim_clusters, sim_cases, sim_degraded = None, 0, 0, ""
    return {
        "termination": str((done.get("termination") or {}).get("reason") or "")[:32],
        "termination_message": str(
            (done.get("termination") or {}).get("message") or "")[:255],
        "primary_cause": str(buckets.get("primary") or "")[:32],
        "failure_counts": json.dumps(counts, ensure_ascii=False),
        # 按**步状态**数，不按归因分布求和：归因的 `unknown` 里混着政策拦截，
        # 按 counts 求和会与 `denied_steps` 各算一遍（同一件事两个数）。
        "failed_steps": sum(1 for s in summary if s["state"] == "failed"),
        "denied_steps": sum(1 for s in summary if s["state"] == "denied"),
        "empty_steps": sum(1 for s in summary if s["state"] == "empty"),
        "steps_used": int(stats.get("steps_used") or 0),
        "steps_total": len(steps),
        "steps_dropped": max(0, len(steps) - MAX_SUMMARY_STEPS),
        "nodes": int(stats.get("nodes") or 0),
        "edges": int(stats.get("edges") or 0),
        "elapsed_ms": int(stats.get("elapsed_ms") or 0),
        "llm_ms": sum(int(s.get("llm_ms") or 0) for s in steps),
        "truncated": bool(done.get("truncated")),
        "prompt_version": str(done.get("prompt_version") or "")[:16],
        "steps_summary": json.dumps(summary, ensure_ascii=False),
        # 🆕 预警流三态（列可空：老行没有这个信息 ⇒ NULL = 未知，⛔ 回填 False）。
        "labels_evaluated": labels_evaluated,
        "labels_reason": labels_reason,
        # 🆕 S5 串并相似度三态（同上：NULL = 没跑，⛔ 当 False）。
        "similarity_evaluated": sim_evaluated,
        "similarity_clusters": sim_clusters,
        "similarity_cases": sim_cases,
        "similarity_degraded": sim_degraded,
    }


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


MEMBER_BRIEFS_MAX = 60
#: 成员概要保留长度。与 `similarity_candidates.SUMMARY_MAX` 同口径；
#: 🔴 这里再切一次 80 会让生成侧改口径白改（前端看到的仍是被截断的模板句）。
MEMBER_BRIEFS_SUMMARY_MAX = 120


def trim_similarity_payload(sim: dict) -> dict:
    """`done.similarity` ⇒ 串并屏能画的瘦身版。**不抛**（写台账 fail-soft）。

    🔴 只留「列出候选簇 + 看成员基本情况 + 就地处置」要用的键：簇 id / label /
    规模 / 置信 / 内聚 / 共同手法词（`methods`）/ 辖区 / 时间跨度 /
    成员案件 id / 成员一行明细（时间·地点·手法·与簇心相似）/ 各维依据 / 参数。⛔ 不存 `top_edges[].dims`、`nodes`、噪声 id、
    案件全文 —— 台账不是图存储。

    `member_briefs` 与 `members` 分开：`members` 是**纯 id 数组**，首判要原样提交
    给决策端点；明细带时间地点，⛔ 混进去会把提交体撑成对象数组。
    """
    clusters = []
    for c in sim.get("clusters") or []:
        if not isinstance(c, dict):
            continue
        members = [str(m["case_id"]) for m in (c.get("members") or [])
                   if isinstance(m, dict) and m.get("case_id") is not None]
        briefs = []
        for m in (c.get("members") or []):
            if not isinstance(m, dict) or m.get("case_id") is None:
                continue
            b = m.get("brief") if isinstance(m.get("brief"), dict) else {}
            briefs.append({
                "case_id": str(m.get("case_id")),
                "time": str(b.get("time") or ""),
                "place": str(b.get("place") or ""),
                "method": str(b.get("method") or ""),
                # 明细表「概要」列（原文截句，⛔ 词表拼接）
                "summary": str(b.get("summary") or "")[:MEMBER_BRIEFS_SUMMARY_MAX],
                # 🆕 优先「与簇内任意成员的最高分」；旧快照没有该键 ⇒ 回退簇心。
                "score": _num(m.get("edge_to_cluster")
                              if m.get("edge_to_cluster") is not None
                              else m.get("edge_to_center")),
            })
        evidence = [{
            "key": str(e.get("key") or ""),
            "label": str(e.get("label") or ""),
            "weight": _num(e.get("weight")),
            # 🔴 `None`（该维缺数据）**必须原样留下**：`_num(None)` 会给 0.0，
            # 台账就把「未知」存成了「0 分」，串并屏画一根 0% 的条且零报错。
            "score": None if e.get("score") is None else _num(e.get("score")),
        } for e in (c.get("evidence") or []) if isinstance(e, dict)]
        clusters.append({
            "id": str(c.get("id") or ""),
            "label": str(c.get("label") or ""),
            "type": str(c.get("type") or ""),
            # 🆕 v6：子类型场景 id（default / copycat / …），供台账与界面区分权重
            "scenario": str(c.get("scenario") or ""),
            "size": int(_num(c.get("size"))),
            # 研判摘要的叙述要用：案件类型码 / 簇内边强度区间（最弱一环）
            "case_type": int(_num(c.get("case_type"))),
            # 🆕 B1：类型组与簇内类型码清单（混合簇必须如实写，⛔ 只留多数码）
            "case_type_group": str(c.get("case_type_group") or "")[:64],
            "case_types": [int(_num(x)) for x in (c.get("case_types") or [])][:20],
            # 🆕 same_raw 下应为 True；False = 类型门/预分组漏了，界面/台账要能看见。
            "type_purity": bool(c.get("type_purity", True)),
            "confidence": _num(c.get("confidence")),
            "min_edge": _num(c.get("min_edge")),
            "max_edge": _num(c.get("max_edge")),
            "cohesion": _num(c.get("cohesion")),
            # 🆕 v7：输出侧凝聚校验只标记；瘦身时⛔ 丢掉，否则串并屏看不到。
            "cohesion_ok": bool(c.get("cohesion_ok", True)),
            # 🆕 凝聚闸门 `mark`：低凝聚/长链簇仍需人工复核。
            "review_required": bool(c.get("review_required", False)),
            "longest_chain": int(_num(c.get("longest_chain"))),
            "members": members,
            # 🆕 簇心案件 id（列管判定「是否簇心」用）；旧快照没有 ⇒ 前端/人员引擎
            # 回退到成员最高 edge_to_cluster，⛔ 不把缺失当“不是簇心”。
            "center": str(c.get("center") or ""),
            # 卡片标题/概况：原文短语标题、共同手法词、涉及辖区、时间跨度
            # （均由挖掘时算好；`title` 缺 ⇒ 前端回落共同手法词）
            "title": str(c.get("title") or "")[:40],
            # 🆕 模型生成的簇说明（150~300 字）；空 = 前端回退规则文案。
            "narrative": str(c.get("narrative") or "")[:400],
            "narrative_source": str(c.get("narrative_source") or ""),
            "methods": [str(t) for t in (c.get("methods") or [])
                        if str(t).strip()][:3],
            "shared_phrases": [str(t) for t in (c.get("shared_phrases") or [])
                               if str(t).strip()][:2],
            "districts": [str(d) for d in (c.get("districts") or [])
                          if str(d).strip()][:2],
            # 卡片「重点」标签：地点集中度 / 时段规律（服务端按全簇成员统计）
            "streets": [{"name": str(s.get("name") or ""),
                         "count": int(_num(s.get("count")))}
                        for s in (c.get("streets") or []) if isinstance(s, dict)][:2],
            "street_count": int(_num(c.get("street_count"))),
            "time_buckets": [{"name": str(s.get("name") or ""),
                              "count": int(_num(s.get("count")))}
                             for s in (c.get("time_buckets") or [])
                             if isinstance(s, dict)][:2],
            "time_bucket_count": int(_num(c.get("time_bucket_count"))),
            "time_from": str(c.get("time_from") or ""),
            "time_to": str(c.get("time_to") or ""),
            "member_briefs": briefs[:MEMBER_BRIEFS_MAX],
            "member_briefs_omitted": max(0, len(briefs) - MEMBER_BRIEFS_MAX),
            "evidence": evidence,
        })
    params = sim.get("params")
    degraded = sim.get("degraded")
    action = sim.get("action")
    summary = sim.get("summary")
    implicit = sim.get("implicit")
    tg = sim.get("type_groups")
    type_groups = None
    if isinstance(tg, dict):
        type_groups = {
            "mode": str(tg.get("mode") or ""),
            "governance_version": str(tg.get("governance_version") or "")[:64],
            "high": _num(tg.get("high")) if tg.get("high") is not None else None,
            "low": _num(tg.get("low")) if tg.get("low") is not None else None,
            "degraded": str(tg.get("degraded") or "")[:200],
            "used_cases": int(_num(tg.get("used_cases"))),
            "groups": [{
                "id": str(g.get("id") or ""),
                "label": str(g.get("label") or "")[:64],
                "method": str(g.get("method") or "")[:16],
                "members": [str(x) for x in (g.get("members") or [])][:64],
            } for g in (tg.get("groups") or []) if isinstance(g, dict)][:200],
        }
    return {
        "clusters": clusters,
        "params": params if isinstance(params, dict) else {},
        "case_count": int(_num(sim.get("case_count"))),
        "edge_count": int(_num(sim.get("edge_count"))),
        # 超过本次返回上限被截掉的簇数；⛔ 不丢，否则界面会把「前 100 组」说成全量。
        "truncated": int(_num(sim.get("truncated"))),
        "text_mode": str(sim.get("text_mode") or ""),
        # 🆕 取数状态：victim=ok/unavailable；roles=ok/unavailable/failed。
        "profile_mode": (sim.get("profile_mode")
                         if isinstance(sim.get("profile_mode"), dict) else None),
        "degraded": degraded if isinstance(degraded, dict) else None,
        # 🆕 S4 兜底：精判了多少条边、same/different/uncertain 各多少。
        "fallback": (sim.get("fallback")
                     if isinstance(sim.get("fallback"), dict) else None),
        "cohesion_gate": (sim.get("cohesion_gate")
                          if isinstance(sim.get("cohesion_gate"), dict) else None),
        # 🆕 簇级模型说明的调用统计（narrative 本身在每簇里）。
        "cluster_narrative": (sim.get("cluster_narrative")
                              if isinstance(sim.get("cluster_narrative"), dict)
                              else None),
        # 🆕 v5：动作指纹三态（off/skipped_budget/failed/ok）—— 串并屏要如实显示
        # 「这次动作维为什么没参与」，⛔ 静默当 0 分。
        "action": ({
            "status": str(action.get("status") or ""),
            "used": int(_num(action.get("used"))),
            "extracted": int(_num(action.get("extracted"))),
            "failed": int(_num(action.get("failed"))),
            "cache_hits": int(_num(action.get("cache_hits"))),
            "llm_calls": int(_num(action.get("llm_calls"))),
            "reason": str(action.get("reason") or ""),
        } if isinstance(action, dict) else None),
        # 🆕 隐性特征：状态 + 按 schema/key/value 的分布 + 「其他」样例。
        "implicit": ({
            "status": str(implicit.get("status") or ""),
            "used": int(_num(implicit.get("used"))),
            "failed": int(_num(implicit.get("failed"))),
            "cache_hits": int(_num(implicit.get("cache_hits"))),
            "llm_calls": int(_num(implicit.get("llm_calls"))),
            "retries": int(_num(implicit.get("retries"))),
            "reason": str(implicit.get("reason") or ""),
            "stats": (implicit.get("stats") or {}),
            "other_samples": (implicit.get("other_samples") or {}),
        } if isinstance(implicit, dict) else None),
        # 🆕 概要模型兜底三态（off/skipped/ok/partial/failed）。
        "summary": ({
            "status": str(summary.get("status") or ""),
            "used": int(_num(summary.get("used"))),
            "failed": int(_num(summary.get("failed"))),
            "cache_hits": int(_num(summary.get("cache_hits"))),
            "llm_calls": int(_num(summary.get("llm_calls"))),
            "skipped_budget": int(_num(summary.get("skipped_budget"))),
            "reason": str(summary.get("reason") or ""),
        } if isinstance(summary, dict) else None),
        # 🆕 B1：类型组三态（None = 本次没启用/没有快照）。⛔ 不要把「没快照」
        #    写成 `mode=exact`：那会让台账看起来「跑过精确模式」。
        "type_groups": type_groups,
        # 🆕 逃生标识取数状态（ok/unavailable/failed + 挂载案件数）。
        "identifiers": ({
            "attached": int(_num((sim.get("identifiers") or {}).get("attached"))),
            "kinds": {str(k): str(v) for k, v in
                      ((sim.get("identifiers") or {}).get("kinds") or {}).items()},
        } if isinstance(sim.get("identifiers"), dict) else None),
        # 🆕 逃生通道：只留计数/kind，⛔ 原值。
        "escape": ({
            "enabled": bool((sim.get("escape") or {}).get("enabled")),
            "escaped_edges": int(_num((sim.get("escape") or {}).get("escaped_edges"))),
            "kinds": {str(k): int(_num(v)) for k, v in
                      ((sim.get("escape") or {}).get("kinds") or {}).items()},
        } if isinstance(sim.get("escape"), dict) else None),
    }


def _load_payload(raw: Any) -> dict | None:
    try:
        data = json.loads(raw or "")
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _run_head(row) -> dict:
    return {
        "id": row.id,
        "run_id": getattr(row, "run_id", "") or "",
        "question": getattr(row, "question", "") or "",
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "pack_id": getattr(row, "pack_id", "") or "",
        "pack_version": getattr(row, "pack_version", "") or "",
    }


def _tenant_of(tenant_id: Any) -> str:
    return str(tenant_id or "").strip()


def purge_expired(tenant_id: str, *, days: int | None = None) -> int:
    """删本租户超过保留期的台账行。`days <= 0` ⇒ 不清理。返回删除条数（尽力而为）。"""
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return 0
    if days is None:
        days = int(getattr(_settings(), "entity_graph_run_retention_days", 30) or 0)
    if int(days) <= 0:
        return 0
    cutoff = datetime.now() - timedelta(days=int(days))  # noqa: DTZ005 —— 元库本地时间口径
    session = _session()
    try:
        n = session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id,
            EntityGraphRun.created_at < cutoff).delete(synchronize_session=False)
        session.commit()
        return int(n or 0)
    except Exception:  # noqa: BLE001 —— 清理失败不影响写入（下次再清）
        session.rollback()
        logger.warning("研判台账：清理过期行失败（不影响本次写入）", exc_info=True)
        return 0
    finally:
        session.close()


def record(*, tenant_id: str, username: str = "", run_id: str = "",
           request_id: str = "", question: str = "", datasource_id: str = "",
           db_name: str = "", pack_id: str = "", pack_version: str = "",
           trigger: str = "manual", plan_id: str = "",
           done: dict | None = None,
           created_at: datetime | None = None) -> dict | None:
    """写一条运行台账。**fail-soft**：任何异常只记日志并返回 `None`。

    返回写入行的字典（便于用例断言）；未启用 / 无租户 / 失败 ⇒ `None`。
    """
    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return None
    settings = _settings()
    if not bool(getattr(settings, "entity_graph_runs_enabled", True)):
        return None
    try:
        summary = summarize_done(done or {},
                                 keep_sql=bool(getattr(
                                     settings, "entity_graph_run_keep_sql", False)))
        # 🆕 候选簇瘦身 JSON：只在**真跑成**（evaluated=True）时落；
        # 降级/没跑都留空串（三态已由 similarity_evaluated 表达）。
        payload = ""
        if isinstance(done, dict):
            sim = done.get("similarity")
            if isinstance(sim, dict) and sim.get("evaluated"):
                try:
                    payload = json.dumps(trim_similarity_payload(sim),
                                         ensure_ascii=False)
                except (TypeError, ValueError):
                    payload = ""
        row = {
            "id": uuid.uuid4().hex[:16],
            "tenant_id": tenant_id,
            "run_id": str(run_id or request_id or "")[:64],
            "username": str(username or "")[:64],
            "question": str(question or "")[:500],
            "datasource_id": str(datasource_id or "")[:64],
            "db_name": str(db_name or "")[:128],
            "pack_id": str(pack_id or "")[:64],
            "pack_version": str(pack_version or "")[:32],
            # 🆕 A9：来源三态口径 `manual` / `schedule`；空串回落 `manual`
            # （⛔ 空串会让驾驶舱的"自动 vs 手工"分组多出一个无名档）。
            "trigger": (str(trigger or "manual").strip() or "manual")[:16],
            "plan_id": str(plan_id or "")[:32],
            "created_at": created_at or datetime.now(),  # noqa: DTZ005
            "similarity_payload": payload,
            **summary,
        }
        from ..models.utilities import EntityGraphRun

        session = _session()
        try:
            session.add(EntityGraphRun(**row))
            session.commit()
        finally:
            session.close()
        # 顺手清过期行（每天最多清一次的量级：台账条数 << 查询条数；失败已 fail-soft）
        purge_expired(tenant_id)
        return row
    except Exception:  # noqa: BLE001 —— 旁路遥测，⛔ 不许打断 SSE 流
        logger.warning("研判台账：写入失败（不影响本次研判结果）", exc_info=True)
        return None


def get_by_id(tenant_id: str, row_id: str) -> dict[str, Any] | None:
    """按 `(tenant_id, id)` 取一条台账；**跨空间 / 不存在 ⇒ `None`**。

    🔴 主键是密文式 hex，但租户过滤仍必须带上：只按 id 查会把甲空间的运行
    漏给乙空间（泄漏问题文本与步骤目的，且不报错）。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    row_id = str(row_id or "").strip()
    if not tenant_id or not row_id:
        return None
    session = _session()
    try:
        row = session.query(EntityGraphRun).filter(
            EntityGraphRun.id == row_id,
            EntityGraphRun.tenant_id == tenant_id).first()
        return _row_dict(row) if row is not None else None
    finally:
        session.close()


def latest_similarity(tenant_id: str) -> dict[str, Any]:
    """本空间**最近一次相似度候选簇**（串并屏左栏用）。

    三态，与 `done.similarity` 一一对应：

    - `evaluated=True` + `payload`：找到带候选 JSON 的行（`clusters=[]` 是合法结果）；
    - `evaluated=False` + `degraded`：没有 JSON，且最近一行是「跑了没成」；
    - `evaluated=None`：没有行，或最近一行根本没跑（开关关 / 升级前老行）。

    🔴 优先取**最近一条带 JSON 的行**，而不是「最近一行」：开关关了几天再打开，
      最近一行没有 JSON，但上一次的真候选簇仍然有效（成员没变，簇 id 就还认）。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    empty = {"evaluated": None, "run": None, "payload": None, "degraded": ""}
    if not tenant_id:
        return empty
    # 🆕 全库串并挖掘的快照是**另一个来源**（不进运行台账，见
    #   `models/utilities.py::EntityGraphSimilaritySnapshot`）。两源按时间取新：
    #   「最近一次真算出候选簇的」优先；都没有时才看降级态。
    from . import similarity_snapshot_store

    snap_good = similarity_snapshot_store.latest_with_payload(tenant_id)
    snap_any = snap_good or similarity_snapshot_store.latest_any(tenant_id)
    session = _session()
    try:
        base = session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id)
        row = (base.filter(EntityGraphRun.similarity_payload.isnot(None),
                           EntityGraphRun.similarity_payload != "")
               .order_by(EntityGraphRun.created_at.desc()).first())
        row_good_at = getattr(row, "created_at", None) if row is not None else None
        snap_good_at = snap_good["created_at"] if snap_good else None
        if snap_good is not None and (
                row is None or (snap_good_at is not None
                                and (row_good_at is None
                                     or snap_good_at > row_good_at))):
            return {"evaluated": True, "run": None,
                    "payload": snap_good["payload"], "degraded": "",
                    "source": "mine",
                    "mined_at": (snap_good_at.isoformat()
                                 if snap_good_at else "")}
        if row is not None:
            payload = _load_payload(row.similarity_payload)
            if payload is not None:
                return {"evaluated": True, "run": _run_head(row),
                        "payload": payload, "degraded": ""}
        row_any = base.order_by(EntityGraphRun.created_at.desc()).first()
        row_bad = row_any if (row_any is not None and getattr(
            row_any, "similarity_evaluated", None) is False) else None
        snap_bad = snap_any if (snap_any is not None
                                and snap_any["evaluated"] is False) else None
        row_bad_at = getattr(row_bad, "created_at", None) if row_bad else None
        snap_bad_at = snap_bad["created_at"] if snap_bad else None
        if snap_bad is not None and (
                row_bad is None or (snap_bad_at is not None
                                    and (row_bad_at is None
                                         or snap_bad_at > row_bad_at))):
            return {"evaluated": False, "run": None, "payload": None,
                    "degraded": snap_bad["degraded"], "source": "mine",
                    "mined_at": (snap_bad_at.isoformat()
                                 if snap_bad_at else "")}
        if row_bad is not None:
            return {"evaluated": False, "run": _run_head(row_bad),
                    "payload": None,
                    "degraded": getattr(row_bad, "similarity_degraded", "") or ""}
        if row_any is None:
            return empty
        return {"evaluated": None, "run": _run_head(row_any),
                "payload": None, "degraded": ""}
    finally:
        session.close()


def _fill_cluster_centers(payload: dict) -> tuple[int, set[str]]:
    """给缺 `center` 的簇补最高分成员；返回 (补了几个簇, 涉及案件 id)。"""
    filled = 0
    cases: set[str] = set()
    for cluster in (payload or {}).get("clusters") or []:
        if not isinstance(cluster, dict) or str(cluster.get("center") or ""):
            continue
        scored = [m for m in (cluster.get("member_briefs") or [])
                  if isinstance(m, dict) and m.get("case_id") is not None]
        if not scored:
            continue
        center = str(max(
            scored, key=lambda m: float(m.get("score") or 0)
        ).get("case_id") or "")
        if not center:
            continue
        cluster["center"] = center
        filled += 1
        for member in cluster.get("members") or []:
            if str(member or ""):
                cases.add(str(member))
    return filled, cases


def backfill_similarity_centers(tenant_id: str) -> dict[str, Any]:
    """把老快照的 `center` 回填到库里（快照表 + 运行台账各取最近一份）。

    🔴 只补缺的，不覆盖已有 center；无法从 `member_briefs` 判定的簇保持原样。
    回填后返回涉及案件 id，调用方可只重判这些案件上的人。
    """
    from ..models.utilities import EntityGraphRun

    from . import similarity_snapshot_store

    tenant_id = _tenant_of(tenant_id)
    out = {"snapshots": 0, "runs": 0, "clusters": 0, "cases": set()}
    if not tenant_id:
        return {"snapshots": 0, "runs": 0, "clusters": 0, "cases": []}
    snap = similarity_snapshot_store.latest_with_payload(tenant_id)
    if snap is not None and isinstance(snap.get("payload"), dict):
        filled, cases = _fill_cluster_centers(snap["payload"])
        if filled and similarity_snapshot_store.update_payload(
                snap["id"], snap["payload"]):
            out["snapshots"] = 1
            out["clusters"] += filled
            out["cases"].update(cases)
    session = _session()
    try:
        row = (session.query(EntityGraphRun)
               .filter(EntityGraphRun.tenant_id == tenant_id,
                       EntityGraphRun.similarity_payload.isnot(None),
                       EntityGraphRun.similarity_payload != "")
               .order_by(EntityGraphRun.created_at.desc()).first())
        if row is not None:
            payload = _load_payload(row.similarity_payload)
            if isinstance(payload, dict):
                filled, cases = _fill_cluster_centers(payload)
                if filled:
                    row.similarity_payload = json.dumps(
                        payload, ensure_ascii=False)
                    session.commit()
                    out["runs"] = 1
                    out["clusters"] += filled
                    out["cases"].update(cases)
    except Exception as e:  # noqa: BLE001 —— 回填是维护动作，失败别 500
        session.rollback()
        logger.warning("串并快照 center 回填失败（tenant=%s）：%s",
                       tenant_id, e)
    finally:
        session.close()
    return {"snapshots": out["snapshots"], "runs": out["runs"],
            "clusters": out["clusters"], "cases": sorted(out["cases"])}


def recent(tenant_id: str, *, limit: int = 50,
           offset: int = 0) -> dict[str, Any]:
    """本空间最近的运行台账（按时间倒序）。返回 `{items, total}`。

    🔴 `total` 是**本空间总条数**（分页用），不是本页条数。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    limit = max(1, min(int(limit or 50), 200))
    offset = max(0, int(offset or 0))
    if not tenant_id:
        return {"items": [], "total": 0}
    session = _session()
    try:
        q = session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id)
        total = q.count()
        rows = (q.order_by(EntityGraphRun.created_at.desc())
                .offset(offset).limit(limit).all())
        return {"items": [_row_dict(r) for r in rows], "total": int(total or 0)}
    finally:
        session.close()


def rows_since(tenant_id: str, since: datetime, *, limit: int = 5000) -> dict:
    """本空间**时间窗内**的台账行（按时间正序，供聚合/趋势）。

    - `total` 是窗口内总条数；`truncated` = 超过 `limit` 被截（聚合要认真对待它，
      ⛔ 把「只统计了一部分」说成「全窗口」）。
    - 正序：趋势按日期从左到右画，调用方不必再排。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    limit = max(1, int(limit or 5000))
    if not tenant_id:
        return {"items": [], "total": 0, "truncated": False}
    session = _session()
    try:
        q = session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id,
            EntityGraphRun.created_at >= since)
        total = q.count()
        rows = (q.order_by(EntityGraphRun.created_at.asc())
                .limit(limit).all())
        return {"items": [_row_dict(r) for r in rows],
                "total": int(total or 0),
                "truncated": int(total or 0) > len(rows)}
    finally:
        session.close()


def count_for_tenant(tenant_id: str) -> int:
    """本空间台账条数（体检 / 用例用）。"""
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    if not tenant_id:
        return 0
    session = _session()
    try:
        return int(session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id).count() or 0)
    finally:
        session.close()


def count_since(tenant_id: str, plan_id: str, since: datetime) -> int:
    """某个计划在 `since` 之后跑了多少次（每日上限用）。

    🔴 按 `plan_id` 数，⛔ 不按 `trigger="schedule"` 数：手工「试跑一次」也写
    台账且同样带 `plan_id` —— 它是真花了钱的模型调用，不该从成本闸里漏掉。
    `plan_id` 为空 ⇒ `0`（⛔ 不要把"没有计划"当成"某个计划"）。
    """
    from ..models.utilities import EntityGraphRun

    tenant_id = _tenant_of(tenant_id)
    plan_id = str(plan_id or "").strip()
    if not tenant_id or not plan_id:
        return 0
    session = _session()
    try:
        return int(session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == tenant_id,
            EntityGraphRun.plan_id == plan_id,
            EntityGraphRun.created_at >= since).count() or 0)
    finally:
        session.close()


def _row_dict(row) -> dict:
    try:
        steps = json.loads(row.steps_summary) if row.steps_summary else []
    except (TypeError, ValueError):
        steps = []
    return {
        "id": row.id,
        "run_id": row.run_id or "",
        "username": row.username or "",
        "question": row.question or "",
        "datasource_id": row.datasource_id or "",
        "db_name": row.db_name or "",
        "pack_id": row.pack_id or "",
        "pack_version": row.pack_version or "",
        "trigger": getattr(row, "trigger", "") or "manual",
        "plan_id": getattr(row, "plan_id", "") or "",
        # 🆕 预警流三态：`None` = 升级前的老行（未知），⛔ 当 False。
        "labels_evaluated": getattr(row, "labels_evaluated", None),
        "labels_reason": getattr(row, "labels_reason", "") or "",
        # 🆕 S5 串并三态：`None` = 没跑（开关关 / 老行），⛔ 当 False。
        "similarity_evaluated": getattr(row, "similarity_evaluated", None),
        "similarity_clusters": int(getattr(row, "similarity_clusters", 0) or 0),
        "similarity_cases": int(getattr(row, "similarity_cases", 0) or 0),
        "similarity_degraded": getattr(row, "similarity_degraded", "") or "",
        "termination": row.termination or "",
        "termination_message": row.termination_message or "",
        "primary_cause": row.primary_cause or "",
        "failure_counts": json.loads(row.failure_counts) if row.failure_counts else {},
        "failed_steps": int(row.failed_steps or 0),
        "denied_steps": int(row.denied_steps or 0),
        "empty_steps": int(row.empty_steps or 0),
        "steps_used": int(row.steps_used or 0),
        "steps_total": int(row.steps_total or 0),
        "steps_dropped": int(row.steps_dropped or 0),
        "nodes": int(row.nodes or 0),
        "edges": int(row.edges or 0),
        "elapsed_ms": int(row.elapsed_ms or 0),
        "llm_ms": int(row.llm_ms or 0),
        "truncated": bool(row.truncated),
        "prompt_version": row.prompt_version or "",
        "steps": steps,
        "created_at": row.created_at.isoformat() if row.created_at else "",
    }
