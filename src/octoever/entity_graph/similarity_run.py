"""串并案 S5：产品路径的取数 + 打分 + 聚簇（**唯一碰库的一层**）。

## 位置

`session.iter_events` 的 `done` 帧在写台账**之前**调 `analyze_for_run`：
HTTP 路由与 agent 工具共用同一个漏斗，⛔ 两边各接一次（会出现「网页有串并、
对话里没有」且不报错）。结果挂在 `done.similarity` 上，只是**附加块**：
图、步骤、标签一个字节都不动。

## 三态（⛔ 别把「没跑」画成「没有串并案」）

- **开关关** ⇒ `done` 里**没有** `similarity` 键（关闭态载荷与接线前逐字节一致）；
- **开了但没跑成** ⇒ `{evaluated: false, degraded: {reason, message}}`
  （表不可见 / 缺必需列 / 超过案件上限 / 闸门拒 / 嵌入失败以外的硬失败）；
- **跑了** ⇒ `{evaluated: true, clusters: [...], case_count, text_mode, ...}`，
  0 个簇是合法结论（`clusters: []`），⛔ 不补一个"没数据"冒充。

## 取数纪律

- SQL 走 `gates.run_step`：单语句 + 只读 + **ACL 后 schema 白名单** + RLS + 成本闸
  + 出口裁列，一条不少；本模块 ⛔ 自己 `executor.execute`。
- 只认领域包 `SimilaritySpec` 声明的表/列。表不在白名单、`case_id` 或
  `happen_time` 被裁 ⇒ 降级，⛔ 用默认值补（补出来的排行/簇都是假的）。
- 超过 `entity_graph_similarity_max_cases` ⇒ **整块降级**，⛔ 采样后报"全量"。
- **数据范围**：`ctx.time_from/time_to`（手工请求的时间范围 / 定时计划的「最近 N 天」）
  给了就按它取数（可宽于包默认，由行数上限兜底）；都没给 ⇒ 包默认「近 `max_days` 天」。
  ⛔ 把请求范围静默截回包默认 = 设置写了不生效、两处都不报错。

## 文本口径

- 优先领域包给的 `case_text_sql`（公安包 = 报案正文 → 受害人描述 → 摘要的
  COALESCE，与 S2 离线评估同一口径）；副表不可见 ⇒ 退回声明里的普通文本列；
- 嵌入由现有 provider 现算；失败 / 未配置 ⇒ **bigram 并在 `text_mode` 里写明**
  （⛔ 静默冒充 embedding，与 S2 同一条纪律）。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from ..config import settings
from .domain_pack import SimilaritySpec
from .gates import GateContext, run_step
from .similarity_candidates import MAX_CLUSTERS, build_candidates
from .similarity_features import extract_features
from .step import Step

__all__ = ["analyze", "analyze_for_run", "max_cases", "switch"]

logger = logging.getLogger(__name__)

#: 取数步的 step_id 用负数：与模型步骤（从 0 起）分开，前端/台账不会误认。
_STEP_ID = -101
#: 必需列：缺任一 ⇒ 整块降级（没有案件号/时间，硬门与聚簇都无从谈起）。
_REQUIRED = ("case_id", "happen_time")


def _tenant_switch(tenant_id: str) -> bool | None:
    """租户覆盖值；缺键 / 值不是布尔 ⇒ `None`（由平台开关决定）。"""
    if not tenant_id:
        return None
    try:
        from ..models.base import get_meta_session
        from ..models.core import Tenant as TenantModel

        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id).first()
            cfg = (row.config or {}) if row is not None else {}
        finally:
            session.close()
        block = cfg.get("entity_graph")
        if isinstance(block, dict) and isinstance(block.get("similarity"), bool):
            return bool(block["similarity"])
    except Exception as e:  # noqa: BLE001 —— 读不到就按"没有覆盖"处理，由平台开关兜底
        logger.warning("串并相似度：读租户开关失败（tenant=%s）：%s", tenant_id, e)
    return None


def switch(tenant_id: str) -> bool:
    """本次是否跑相似度：租户覆盖优先，缺键 ⇒ 平台开关（默认关）。"""
    override = _tenant_switch(tenant_id)
    if override is not None:
        return override
    return bool(getattr(settings, "entity_graph_similarity", False))


def max_cases() -> int:
    """单次最多读多少起案件（平台成本旋钮，每次现读）。"""
    return max(1, int(getattr(settings, "entity_graph_similarity_max_cases", 800)))


def _degraded(reason: str, message: str = "", **extra: Any) -> dict:
    out: dict[str, Any] = {"evaluated": False,
                           "degraded": {"reason": reason, "message": message[:300]}}
    out["degraded"].update(extra)
    return out


def _visible_table(schema: Any, name: str) -> str | None:
    """在 ACL 后的白名单里找表（允许 `库.表` 前缀）；找不到 ⇒ `None`。"""
    target = name.lower()
    for qualified in schema.table_names:
        if str(qualified).lower().split(".")[-1] == target:
            return str(qualified)
    return None


def _columns_of(schema: Any, table: str) -> set[str]:
    return set(schema.columns.get(str(table).lower(), set()))


def _visible_tables(schema: Any, names: tuple[str, ...]) -> bool:
    return all(_visible_table(schema, n) is not None for n in names)


def _day(value: Any) -> datetime | None:
    """`YYYY-MM-DD` ⇒ 当天 0 点；空 / 解析不了 ⇒ `None`（⛔ 猜一个日期）。"""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _build_sql(spec: SimilaritySpec, table: str, columns: set[str],
               *, simple_text: bool, simple_profile: bool = True,
               until: datetime | None = None) -> str | None:
    """拼取数 SQL。`None` ⇒ 必需列缺失（调用方降级）。"""
    selected: list[str] = []
    missing: list[str] = [k for k in _REQUIRED if k not in spec.case_columns]
    for logical, physical in spec.case_columns.items():
        if physical.lower() in columns:
            selected.append(f"c.{physical} AS {logical}")
        elif logical in _REQUIRED:
            missing.append(logical)
    if missing:
        return None

    use_sql_text = bool(spec.case_text_sql) and not simple_text
    if use_sql_text:
        selected.append(f"{spec.case_text_sql} AS text")
    # 🆕 v3（B1b）：画像表达式（可含 `case_victim` 子查询）只在副表可见时拼进去；
    # 表不可见 ⇒ 整块给 `target` / `actor` 判 absent，⛔ 半截取数。
    if spec.case_profile_sql and not simple_profile:
        selected.extend(spec.case_profile_sql)
    # 坐标可缺：缺列时 extract_features 得到 None，eligible() 自动回退同区县。

    where = [f"c.{spec.case_columns['happen_time']} >= :since"]
    if until is not None:
        where.append(f"c.{spec.case_columns['happen_time']} <= :until")
    if "delete_mark" in columns:
        where.append("c.delete_mark = 0")
    limit = max_cases() + 1  # 多取一条用于判「超上限」
    return (
        "SELECT " + ", ".join(selected) + f" FROM {table} c"
        + " WHERE " + " AND ".join(where)
        + f" ORDER BY c.{spec.case_columns['happen_time']} ASC LIMIT {limit}"
    )


async def _fetch(gate: GateContext, spec: SimilaritySpec, table: str,
                 columns: set[str], *, simple_text: bool,
                 simple_profile: bool = True,
                 since: datetime, until: datetime | None = None) -> Any:
    sql = _build_sql(spec, table, columns, simple_text=simple_text,
                     simple_profile=simple_profile, until=until)
    if sql is None:
        return None
    # ⚠️ 案件表的读取上限由相似度自己的成本旋钮决定（`max_rows` 原本是"一步取多少行"，
    #    500 会把演示库近 180 天的 559 起截掉）⇒ 复制一份 GateContext，只改这一个字段。
    ctx = replace(gate, max_rows=max_cases() + 1)
    params = {"since": since.strftime("%Y-%m-%d %H:%M:%S")}
    if until is not None:
        params["until"] = until.strftime("%Y-%m-%d %H:%M:%S")
    return await asyncio.to_thread(
        run_step,
        Step(purpose="串并·取案件", sql=sql, params=params),
        ctx, step_id=_STEP_ID,
    )


async def _attach_vectors(cases: list[dict]) -> tuple[str, dict | None]:
    """给每起案件塞 `text_vector`；失败/未配置 ⇒ bigram（如实回报）。"""
    texts = [str(c.get("text") or "") for c in cases]
    if not any(texts):
        return "bigram", {"reason": "text_unavailable",
                          "message": "案件文本为空，只能按字面 bigram 打分"}
    try:
        from ..embedding import create_embedding_provider

        provider = create_embedding_provider()
        try:
            vectors = await provider.embed(texts)
        finally:
            provider.close()
        if len(vectors) != len(texts):
            raise ValueError(f"向量数 {len(vectors)} ≠ 文本数 {len(texts)}")
        for case, vector in zip(cases, vectors, strict=True):
            case["text_vector"] = vector
        return "embedding", None
    except Exception as e:  # noqa: BLE001 —— 嵌入是增强面，⛔ 让它把整块打成失败
        logger.warning("串并相似度：嵌入不可用，退回字面 bigram：%s", e)
        return "bigram", {"reason": "embedding_unavailable",
                          "message": str(e)[:200]}


#: 角色集合二次查询的分批大小（`IN (...)` 太长会撞方言/参数上限）。
_ROLE_BATCH = 500
#: 角色查询的 step_id（与取案件、模型步骤都不撞）。
_ROLE_STEP_ID = -102


def _case_key(value: Any) -> Any:
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


async def _attach_roles(gate: GateContext, spec: SimilaritySpec, ctx: Any,
                        cases: list[dict]) -> str:
    """按 `case_id IN (...)` 分批取涉案角色集合；返回 `ok` / `unavailable` / `failed`。

    🔴 取不到（表被裁 / 列缺失 / 查询被闸门拒）⇒ **不改任何案件字段**，
    `actor` 子维因角色特征缺席、覆盖率 0.4 < 0.5 而整维 absent —— ⛔ 拿人数档
    冒充团伙结构，也⛔ 把「没查成」洗成「角色不同」。
    """
    table = getattr(spec, "case_role_table", "")
    if not table or not cases:
        return "unavailable"
    visible = _visible_table(ctx.schema, table)
    if visible is None:
        return "unavailable"
    columns = _columns_of(ctx.schema, visible)
    mapping = spec.case_role_columns or {}
    id_col = str(mapping.get("case_id", "case_id"))
    role_col = str(mapping.get("role", "suspect_role"))
    if id_col.lower() not in columns or role_col.lower() not in columns:
        return "unavailable"

    by_case: dict[Any, set[str]] = {}
    ids = [_case_key(case.get("case_id")) for case in cases]
    for start in range(0, len(ids), _ROLE_BATCH):
        chunk = ids[start:start + _ROLE_BATCH]
        names = ", ".join(f":c{i}" for i in range(len(chunk)))
        sql = (f"SELECT r.{id_col} AS case_id, r.{role_col} AS role "
               f"FROM {visible} r WHERE r.{id_col} IN ({names})")
        if "delete_mark" in columns:
            sql += " AND r.delete_mark = 0"
        params = {f"c{i}": value for i, value in enumerate(chunk)}
        outcome = await asyncio.to_thread(
            run_step, Step(purpose="串并·取角色", sql=sql, params=params),
            replace(gate, max_rows=max(len(chunk) * 10, 500)),
            step_id=_ROLE_STEP_ID,
        )
        if outcome.state not in ("ok", "empty", "truncated"):
            logger.warning("串并相似度：角色查询未通过闸门（%s）：%s",
                           outcome.state, outcome.message)
            return "failed"
        for row in outcome.rows or []:
            key = _case_key(row.get("case_id"))
            role = str(row.get("role") or "").strip()
            if key is None or not role:
                continue
            by_case.setdefault(key, set()).add(role)
    for case in cases:
        roles = by_case.get(_case_key(case.get("case_id")))
        if roles:
            case["suspect_roles"] = tuple(sorted(roles))
    return "ok"


async def _build_by_scenario(cases: list[dict], spec: SimilaritySpec,
                             text_mode: str) -> dict:
    """v6 子类型包：按场景分组、各自权重聚簇，再合并成一份候选载荷。

    组间案件不互相连边（不同子类型 = 不同策略）；需要跨子类型桥接时走
    后续的逃生通道/转换映射，⛔ 不在这里偷偷放宽硬门。
    """
    groups: dict[str, list[dict]] = {}
    for case in cases:
        groups.setdefault(spec.scenario_key(case), []).append(case)

    parts: list[tuple[str, dict, dict]] = []
    for key, group in groups.items():
        weights = spec.weights_for(group[0])
        res = await asyncio.to_thread(
            build_candidates, group,
            weights=weights, eps=spec.eps_for(text_mode),
            min_pts=spec.min_pts, max_days=spec.max_days,
            max_space_km=spec.max_space_km,
            space_mode=spec.space_mode,
            max_pairs_per_case=spec.max_pairs_per_case,
            max_clusters=None, dimensions=spec.dimensions,
        )
        for cluster in res["clusters"]:
            cluster["scenario"] = key
        parts.append((key, weights, res))

    clusters = [c for _key, _w, res in parts for c in res["clusters"]]
    truncated = sum(int(res.get("truncated") or 0) for _k, _w, res in parts)
    if len(clusters) > MAX_CLUSTERS:
        truncated += len(clusters) - MAX_CLUSTERS
        clusters = clusters[:MAX_CLUSTERS]
    noise = [n for _k, _w, res in parts for n in res["noise"]]
    edge_count = sum(int(res.get("edge_count") or 0) for _k, _w, res in parts)
    return {
        "case_count": sum(len(group) for group in groups.values()),
        "clusters": clusters,
        "noise": noise,
        "edge_count": edge_count,
        "truncated": truncated,
        "params": {
            "weights": dict(spec.weights),
            "dimensions": list(spec.dimensions),
            "eps": spec.eps_for(text_mode),
            "min_pts": spec.min_pts,
            "max_days": spec.max_days,
            "max_space_km": spec.max_space_km,
            "space_mode": spec.space_mode,
            "max_pairs_per_case": spec.max_pairs_per_case,
            "max_clusters": MAX_CLUSTERS,
            # 每个子类型实际用的权重；前端依据条仍按簇内 evidence 画。
            "scenario_weights": {key: dict(w) for key, w, _res in parts},
        },
    }


async def analyze(ctx: Any, pack: Any) -> dict:
    """跑一次案件相似度。返回 `done.similarity` 载荷（**不抛**：失败 ⇒ degraded）。"""
    spec = getattr(pack, "similarity", None)
    if not isinstance(spec, SimilaritySpec) or not spec.case_table:
        return _degraded("no_source", "本领域包没有声明案件相似度的取数来源")
    if getattr(ctx.schema, "degraded", None):
        return _degraded("schema_unavailable",
                         "本次表结构读取降级，无法确认可查列")
    gate = ctx.gate_context()
    if getattr(gate, "executor", None) is None or getattr(gate, "validator", None) is None:
        return _degraded("executor_unavailable", "执行器/校验器未配置，本次未跑串并")
    # 🆕 空间级硬门（时间窗 / 空间模式）：缺键回落 180/radius/3km，行为不变。
    try:
        from ..utils.investigation_gate_store import get_gate_store

        gcfg = get_gate_store().get(getattr(gate, "tenant_id", "") or "")
        spec = replace(spec,
                       max_days=int(gcfg.get("max_days", 180)),
                       space_mode=str(gcfg.get("space_mode") or "radius"),
                       max_space_km=float(gcfg.get("space_km", 3.0)))
    except Exception as e:  # noqa: BLE001 —— 配置坏了⛔ 阻断研判
        logger.warning("串并相似度：硬门配置读取失败（用包默认）：%s", e)

    table = _visible_table(ctx.schema, spec.case_table)
    if table is None:
        return _degraded("table_not_visible",
                         f"案件表 {spec.case_table} 不在当前角色的可查范围里")
    columns = _columns_of(ctx.schema, table)

    # 🆕 数据范围：研判请求 / 定时计划给了 `time_from/time_to` 就按它取数
    #   （可以**宽于**包默认 —— 宽了由行数上限兜底；⛔ 静默截回 `max_days`
    #   等于「设置写了不生效」，两处都不报错）。没给 ⇒ 包默认「近 max_days 天」。
    req_from = _day(getattr(ctx, "time_from", ""))
    req_to = _day(getattr(ctx, "time_to", ""))
    # 🔴 `max_days=0` = 不限：取数起点用 1970（行数上限仍在），⛔ `max(1, 0)`
    #    会把它悄悄变回「最近 1 天」。
    if req_from is not None:
        since = req_from
    elif int(spec.max_days) > 0:
        since = datetime.now() - timedelta(days=int(spec.max_days))  # noqa: DTZ005
    else:
        since = datetime(1970, 1, 1)  # noqa: DTZ005
    until = req_to.replace(hour=23, minute=59, second=59) if req_to is not None else None
    simple_text = not (spec.case_text_sql
                       and _visible_tables(ctx.schema, spec.case_text_tables))
    # 🆕 v3：画像表达式引用的副表（`case_victim`）不可见 ⇒ 整块画像特征缺席。
    simple_profile = not (spec.case_profile_sql
                          and _visible_tables(ctx.schema, spec.case_profile_tables))
    outcome = await _fetch(gate, spec, table, columns,
                           simple_text=simple_text, simple_profile=simple_profile,
                           since=since, until=until)
    if outcome is None:
        return _degraded(
            "missing_columns",
            f"案件表缺少必需列：{' / '.join(_REQUIRED)}（或被列级权限裁掉）")
    if outcome.state not in ("ok", "empty", "truncated"):
        return _degraded(str(outcome.code or outcome.state),
                         str(outcome.message or f"取数未通过闸门（{outcome.state}）"))

    rows = list(outcome.rows or [])
    cap = max_cases()
    if len(rows) > cap:
        return _degraded(
            "too_many_cases",
            f"本次数据范围内有超过 {cap} 起案件；调大"
            f"`entity_graph_similarity_max_cases` 或缩小数据范围后再试（⛔ 不采样）",
            limit=cap)

    cases = [extract_features(row, text=row.get("text")) for row in rows]
    # 🆕 B1：有**未过期**的类型组快照才贴 `type_key`；没有/过期 ⇒ 一个键都不贴，
    #    `eligible()` 与预分组走原始 `case_type` 精确匹配（旧行为逐字节不变）。
    type_group_info: dict[str, Any] | None = None
    try:
        from . import type_groups

        snap = type_groups.runtime_map(
            getattr(gate, "tenant_id", "") or "",
            getattr(gate, "datasource_id", "") or "")
        if snap:
            used = type_groups.attach_type_keys(cases, snap)
            if used:
                type_group_info = {
                    "mode": "semantic",
                    "governance_version": snap.get("governance_version") or "",
                    "high": snap.get("high"),
                    "low": snap.get("low"),
                    "degraded": snap.get("degraded") or "",
                    "used_cases": used,
                    "groups": [{
                        "id": str(g.get("id") or ""),
                        "label": str(g.get("label") or ""),
                        "method": str(g.get("method") or ""),
                        "members": [str(x) for x in (g.get("members") or [])][:64],
                    } for g in (snap.get("groups") or []) if isinstance(g, dict)][:200],
                }
    except Exception as e:  # noqa: BLE001 —— 类型组是增强，⛔ 阻断研判
        logger.warning("串并相似度：类型组装载失败（按精确匹配）：%s", e)
    # 🆕 v3（B1b）：角色集合要按 `case_id IN (...)` 再查一次（主查询只有案件表）；
    # 取不到 ⇒ `actor` 整维 absent，状态如实随载荷下发。
    roles_mode = await _attach_roles(gate, spec, ctx, cases)
    # 🆕 S3 隐性特征（默认关）：抽到的手法特征并入 `method_tokens`，维度仍是四维。
    # 🔴 只要有一案没抽成就不合并（见 `implicit_features` 抬头）；状态如实上报。
    extra: dict[str, Any] = {}
    if type_group_info:
        extra["type_groups"] = type_group_info
    try:
        from . import implicit_features

        if implicit_features.switch(getattr(gate, "tenant_id", "")):
            batch = await implicit_features.extract_cases(
                cases,
                tenant_id=getattr(gate, "tenant_id", "") or "",
                datasource_id=getattr(gate, "datasource_id", "") or "",
                username=getattr(gate, "username", "") or "",
                budget=implicit_features.implicit_max_cases() or None,
            )
            used = implicit_features.merge_method_tokens(cases, batch["results"])
            extra["features_status"] = batch["status"]
            extra["implicit"] = {
                "extracted": batch["extracted"],
                "failed": batch["failed"],
                "cache_hits": batch["cache_hits"],
                "llm_calls": batch["llm_calls"],
                "used": used,
                "reason": batch["reason"],
            }
    except Exception as e:  # noqa: BLE001 —— 增强面失败 ⛔ 不许打断整块相似度
        logger.warning("串并相似度：隐性特征抽取失败（只用结构化特征）：%s", e)
        extra["features_status"] = "failed"
        extra["implicit"] = {"extracted": 0, "failed": len(cases),
                             "cache_hits": 0, "llm_calls": 0, "used": False,
                             "reason": "internal_error"}

    # 🆕 v5 动作指纹（默认开）：只在领域包声明 `action` 维时才抽。
    # 失败/关闭 ⇒ 该维 absent（权重在剩余维重归一），⛔ 不阻断串并。
    if "action" in spec.dimensions:
        try:
            from . import action_features

            if action_features.switch(getattr(gate, "tenant_id", "")):
                action_batch = await action_features.extract_cases(
                    cases,
                    tenant_id=getattr(gate, "tenant_id", "") or "",
                    datasource_id=getattr(gate, "datasource_id", "") or "",
                    username=getattr(gate, "username", "") or "",
                    budget=action_features.action_max_cases() or None,
                )
                action_used = action_features.attach_actions(
                    cases, action_batch["results"])
                extra["action"] = {
                    "status": action_batch["status"],
                    "extracted": action_batch["extracted"],
                    "failed": action_batch["failed"],
                    "cache_hits": action_batch["cache_hits"],
                    "llm_calls": action_batch["llm_calls"],
                    "used": action_used,
                    "reason": action_batch["reason"],
                }
            else:
                extra["action"] = {"status": "off", "used": 0,
                                   "extracted": 0, "failed": 0,
                                   "cache_hits": 0, "llm_calls": 0,
                                   "reason": "switch_off"}
        except Exception as e:  # noqa: BLE001 —— 动作抽取失败只让该维缺席
            logger.warning("串并相似度：动作指纹抽取失败（该维 absent）：%s", e)
            extra["action"] = {"status": "failed", "used": 0,
                               "extracted": 0, "failed": len(cases),
                               "cache_hits": 0, "llm_calls": 0,
                               "reason": "internal_error"}

    text_mode, text_note = await _attach_vectors(cases)
    try:
        if spec.scenarios:
            # 🆕 v6：子类型包按场景选权重，分组聚簇后合并。
            result = await _build_by_scenario(cases, spec, text_mode)
        else:
            result = await asyncio.to_thread(
                build_candidates, cases,
                # 🔴 v4：eps 跟实际文本模式走（embedding / bigram 分数分布不同）。
                weights=spec.weights, eps=spec.eps_for(text_mode),
                min_pts=spec.min_pts,
                max_days=spec.max_days, max_space_km=spec.max_space_km,
                space_mode=spec.space_mode,
                max_pairs_per_case=spec.max_pairs_per_case,
                dimensions=spec.dimensions,
            )
    except Exception as e:  # noqa: BLE001 —— 纯函数失败说明数据形状坏了，如实降级
        logger.warning("串并相似度：聚簇失败：%s", e)
        return _degraded("cluster_error", str(e)[:200])

    degraded = None
    if simple_text:
        degraded = {"reason": "text_fallback",
                    "message": "报案/受害人文案表不可见，文本只用案件摘要列"}
    elif simple_profile:
        degraded = {"reason": "profile_fallback",
                    "message": "受害人副表不可见，画像维（target / actor）本次不参与打分"}
    elif text_note:
        degraded = text_note
    return {
        "evaluated": True,
        "degraded": degraded,
        "text_mode": text_mode,
        # 🆕 v3 画像取数状态（三态如实回报：缺表 ≠ 角色为空 ≠ 查失败）
        "profile_mode": {"victim": "unavailable" if simple_profile else "ok",
                         "roles": roles_mode},
        "case_count": result["case_count"],
        "clusters": result["clusters"],
        # 噪声只回数量：前端不画噪声，回 500+ 个 case_id 只会把 done 撑大。
        "noise_count": len(result["noise"]),
        "edge_count": result["edge_count"],
        "truncated": result["truncated"],
        # 🆕 口径版本随参数一起下发：历史快照不带这个键 ⇒ 一律按 `v1` 读（见前端/台账）。
        "params": {**result["params"], "spec_version": str(spec.version)},
        "source": {"table": table, "window_days": int(spec.max_days),
                   "since": since.strftime("%Y-%m-%d")},
        # 开关关时**不出这两个键**（关闭态载荷与接线前逐字节一致）。
        **extra,
    }


async def analyze_for_run(ctx: Any, pack: Any) -> dict:
    """`analyze` 的 fail-soft 外壳：旁路增强，⛔ 不许把 `done` 帧打断。"""
    try:
        return await analyze(ctx, pack)
    except Exception as e:
        logger.warning("串并相似度：运行失败（不影响本次研判）", exc_info=True)
        return _degraded("internal_error", str(e)[:200])
