"""串并案 S5：产品路径的取数 + 打分 + 聚簇（**唯一碰库的一层**）。

## 位置

**只服务全库串并挖掘**（`similarity_mine` / 定时任务 / 「立即挖掘」），
⛔ 不再挂在 `session.iter_events` 的图谱 `done` 上。

图谱查询只回答「这次问的线索连出了什么」；全库串并是另一条产品线：
它没有线索、按时间窗扫全库，有自己的开关、计划和结果快照。两者共用打分/聚簇
实现，但**触发时机完全分开** —— 一次图谱查询不该对全量案件逐案调模型。

## 三态（⛔ 别把「没跑」画成「没有串并案」）

- **没有结果** ⇒ 快照表里没有行（从没挖过）；
- **跑了但没跑成** ⇒ `{evaluated: false, degraded: {reason, message}}`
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
import hashlib
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from ..config import settings
from .domain_pack import SimilaritySpec
from .gates import GateContext, run_step
from .similarity_candidates import build_candidates
from .similarity_features import extract_features
from .step import Step

__all__ = ["analyze", "max_cases", "max_clusters"]

logger = logging.getLogger(__name__)

#: 取数步的 step_id 用负数：与模型步骤（从 0 起）分开，前端/台账不会误认。
_STEP_ID = -101
#: 必需列：缺任一 ⇒ 整块降级（没有案件号/时间，硬门与聚簇都无从谈起）。
_REQUIRED = ("case_id", "happen_time")


def max_cases() -> int:
    """单次最多读多少起案件（平台成本旋钮，每次现读）。"""
    return max(1, int(getattr(settings, "entity_graph_similarity_max_cases", 800)))


def max_clusters() -> int:
    """单次最多返回多少个候选簇；**0 = 不限**（默认 100）。"""
    raw = getattr(settings, "entity_graph_similarity_max_clusters", 100)
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 100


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
        if spec.case_text_source_sql:
            selected.append(f"{spec.case_text_source_sql} AS text_source")
    else:
        # 副表不可见时的兜底文本来自 `case_columns["text"]`；如果它本身就是
        # case_summary，明确标出来，成员概要据此留空（⛔ 类型模板冒充个案概要）。
        phys = str(spec.case_columns.get("text") or "")
        if phys and phys.lower() in columns:
            source = "case_summary" if "summary" in phys.lower() else "case_column"
            selected.append(f"'{source}' AS text_source")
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
#: 逃生标识查询：分批大小/step_id。
_IDENTIFIER_BATCH = 500
_IDENTIFIER_STEP_ID = -103


def _case_key(value: Any) -> Any:
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


#: v7 人员槽可选的嫌疑人个体字段（逻辑名 → `case_role_columns` 的键）。
#: 物理列不在 ACL 后 schema 里 ⇒ 该字段整体缺席，⛔ 补默认值。
_SUSPECT_PROFILE_KEYS = (
    "birth", "gender", "prior_record", "native_place",
    "occupation", "industry", "work_status", "family_status",
)


async def _attach_roles(gate: GateContext, spec: SimilaritySpec, ctx: Any,
                        cases: list[dict]) -> str:
    """按 `case_id IN (...)` 分批取涉案角色 + 可选嫌疑人个体字段。

    返回 `ok` / `unavailable` / `failed`。

    🔴 取不到（表被裁 / 列缺失 / 查询被闸门拒）⇒ **不改任何案件字段**，
    `actor` 子维因特征缺席、覆盖率不足而整维 absent —— ⛔ 拿人数档
    冒充团伙结构，也⛔ 把「没查成」洗成「角色不同」。

    角色仍只给 v6 的 `actor_score` 用；v7 的 `actor_slot_score` 消费
    `suspect_profile`（年龄/性别/前科/籍贯/职业/行业/工作/家庭），
    角色构成移出输入侧。任一可选列不存在 ⇒ 该子信号缺席。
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
    if id_col.lower() not in columns:
        return "unavailable"
    has_role = bool(role_col) and role_col.lower() in columns
    profile_cols = [
        (key, str(mapping[key])) for key in _SUSPECT_PROFILE_KEYS
        if key in mapping and str(mapping[key]).lower() in columns
    ]
    if not has_role and not profile_cols:
        return "unavailable"

    by_case: dict[Any, set[str]] = {}
    profiles: dict[Any, dict[str, list[Any]]] = {}
    ids = [_case_key(case.get("case_id")) for case in cases]
    for start in range(0, len(ids), _ROLE_BATCH):
        chunk = ids[start:start + _ROLE_BATCH]
        names = ", ".join(f":c{i}" for i in range(len(chunk)))
        selects = [f"r.{id_col} AS case_id"]
        if has_role:
            selects.append(f"r.{role_col} AS role")
        selects.extend(f"r.{col} AS {key}" for key, col in profile_cols)
        sql = (f"SELECT {', '.join(selects)} "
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
            if key is None:
                continue
            role = str(row.get("role") or "").strip()
            if role:
                by_case.setdefault(key, set()).add(role)
            for name, _col in profile_cols:
                value = row.get(name)
                if value is None or str(value).strip() == "":
                    continue
                profiles.setdefault(key, {}).setdefault(name, []).append(value)
    for case in cases:
        key = _case_key(case.get("case_id"))
        roles = by_case.get(key)
        if roles:
            case["suspect_roles"] = tuple(sorted(roles))
        profile = profiles.get(key)
        if profile:
            case["suspect_profile"] = {
                name: tuple(values) for name, values in profile.items()}
    return "ok"


def _hash_identifier(tenant_id: str, kind: str, value: str) -> str:
    """租户内哈希：只用于相等比对；⛔ 原值进特征/日志/快照。"""
    raw = f"{tenant_id}\x1f{kind}\x1f{value}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


async def _attach_identifiers(gate: GateContext, spec: SimilaritySpec,
                              ctx: Any, cases: list[dict]) -> dict:
    """按 `case_id IN (...)` 分批取强标识并哈希；失败只让该 kind 缺席。

    返回 `{kinds: {kind: ok/unavailable/failed}, attached: n}`。
    ⛔ 任一 kind 取不到就**不拿别的标识替代**；逃生的映射由 spec 决定。
    """
    sources = tuple(getattr(spec, "case_identifier_sources", ()) or ())
    if not sources or not cases:
        return {"kinds": {}, "attached": 0}
    tenant_id = getattr(gate, "tenant_id", "") or ""
    ids = [_case_key(case.get("case_id")) for case in cases]
    statuses: dict[str, str] = {}
    by_kind: dict[str, dict[Any, set[str]]] = {}
    for kind, table, column in sources:
        visible = _visible_table(ctx.schema, table)
        if visible is None:
            statuses[str(kind)] = "unavailable"
            continue
        columns = _columns_of(ctx.schema, visible)
        id_col = "case_id"
        if id_col not in columns or str(column).lower() not in columns:
            statuses[str(kind)] = "unavailable"
            continue
        bucket: dict[Any, set[str]] = {}
        failed = False
        for start in range(0, len(ids), _IDENTIFIER_BATCH):
            chunk = ids[start:start + _IDENTIFIER_BATCH]
            names = ", ".join(f":c{i}" for i in range(len(chunk)))
            sql = (f"SELECT r.{id_col} AS case_id, r.{column} AS ident "
                   f"FROM {visible} r WHERE r.{id_col} IN ({names})")
            if "delete_mark" in columns:
                sql += " AND r.delete_mark = 0"
            params = {f"c{i}": value for i, value in enumerate(chunk)}
            outcome = await asyncio.to_thread(
                run_step, Step(purpose=f"串并·取标识·{kind}", sql=sql,
                               params=params),
                replace(gate, max_rows=max(len(chunk) * 10, 500)),
                step_id=_IDENTIFIER_STEP_ID,
            )
            if outcome.state not in ("ok", "empty", "truncated"):
                logger.warning("串并相似度：标识查询未通过闸门（%s/%s）：%s",
                               kind, outcome.state, outcome.message)
                failed = True
                break
            for row in outcome.rows or []:
                key = _case_key(row.get("case_id"))
                value = str(row.get("ident") or "").strip()
                if key is None or not value:
                    continue
                bucket.setdefault(key, set()).add(
                    _hash_identifier(tenant_id, str(kind), value))
        if failed:
            statuses[str(kind)] = "failed"
        else:
            statuses[str(kind)] = "ok"
            by_kind[str(kind)] = bucket
    attached = 0
    for case in cases:
        key = _case_key(case.get("case_id"))
        ids_by_kind = {
            kind: tuple(sorted(bucket.get(key) or ()))
            for kind, bucket in by_kind.items()
            if bucket.get(key)
        }
        if ids_by_kind:
            case["identifiers"] = ids_by_kind
            attached += 1
    return {"kinds": statuses, "attached": attached}


def _refresh_cluster_summaries(clusters: list[dict],
                               cases: list[dict]) -> None:
    """把模型概要写回簇成员明细（`build_candidates` 已经生成过规则概要）。"""
    by_id = {_case_key(case.get("case_id")): case for case in cases}
    for cluster in clusters:
        for member in cluster.get("members") or []:
            if not isinstance(member, dict):
                continue
            case = by_id.get(_case_key(member.get("case_id")))
            summary = str((case or {}).get("summary_text") or "").strip()
            brief = member.get("brief")
            if summary and isinstance(brief, dict):
                brief["summary"] = summary


def _progress(ctx: Any, phase: str, message: str = "",
              current: int | None = None, total: int | None = None) -> None:
    """上报进度；回调坏了⛔ 阻断挖掘（进度只是展示）。"""
    callback = getattr(ctx, "progress", None)
    if not callable(callback):
        return
    try:
        callback(phase, message, current, total)
    except Exception as e:  # noqa: BLE001
        logger.debug("串并相似度：进度回调失败：%s", e)


def _apply_similarity_profile(spec: SimilaritySpec,
                              profile: str) -> tuple[SimilaritySpec, dict]:
    """口径档位：`v7` 转五槽位；转换失败/未知值 ⇒ 回落 v6 并如实回报。

    🔴 v7 会丢弃 `text` 权重（抽取覆盖不足时掉召回）⇒ 只能灰度，⛔ 偷偷切换。
    """
    name = str(profile or "v6").strip().lower()
    if name != "v7":
        return spec, {"profile": "v6"}
    try:
        from .similarity_compare import v7_spec

        converted, info = v7_spec(spec)
        return converted, info
    except Exception as e:  # noqa: BLE001 —— 实验档坏了⛔ 阻断挖掘
        logger.warning("串并相似度：v7 口径转换失败（回落 v6）：%s", e)
        return spec, {"profile": "v6", "fallback": "v7_error",
                      "message": str(e)[:200]}


def _attach_taxonomy(cases: list[dict], tenant_id: str,
                     datasource_id: str, *, with_linkable: bool = True) -> dict:
    """把分层字段贴到案件上：**单案覆盖 → approved 码映射 → 不贴**。

    🔴 只贴 `approved` 治理行 / 人工单案覆盖；`pending` 的映射还不算数；
    没有映射的案件一个字段都不贴 ⇒ 硬门按原来的精确匹配走。
    返回实际贴上的案件数与治理版本，供载荷如实回报。
    """
    if not tenant_id or not datasource_id or not cases:
        return {"used": 0, "links": 0, "mode": "", "version": "",
                "coverage": 0.0, "overrides": 0}
    from ..utils import case_type_governance_store as gov
    from ..utils import case_type_override_store as overrides_store

    rows = gov.approved_rows(tenant_id, datasource_id)
    by_code: dict[str, dict] = {}
    for row in rows:
        code = str(row.get("raw_code") or "").strip()
        if not code:
            continue
        tax_id = str(row.get("taxonomy_id") or "").strip()
        behavior = str(row.get("behavior_key") or "").strip()
        if not tax_id and not behavior:
            continue
        by_code[code] = row
    # 🔴 单案覆盖优先：一个 raw_code 里混了不同案件时，只有这里能纠正。
    overrides = overrides_store.for_cases(
        tenant_id, datasource_id, [str(c.get("case_id")) for c in cases])
    if not by_code and not overrides:
        return {"used": 0, "links": 0, "mode": "", "version": "",
                "coverage": 0.0, "overrides": 0}
    used = 0
    links = 0
    for case in cases:
        override = overrides.get(str(case.get("case_id")))
        row = override or by_code.get(str(case.get("case_type") or "").strip())
        if not row:
            continue
        case["taxonomy_id"] = str(row.get("taxonomy_id") or "")
        case["taxonomy_path"] = str(row.get("taxonomy_path") or "")
        case["taxonomy_level"] = int(row.get("taxonomy_level") or 0)
        case["behavior_key"] = str(row.get("behavior_key") or "")
        if override:
            # 🔴 单案覆盖必须同时影响门与显示：
            #    - `type_override_key` 让 same_raw 也能把这一起从原码候选池拆出；
            #    - `type_override_label` / `type_group_label` 让簇卡显示纠正后的类型。
            key = str(row.get("taxonomy_id") or row.get("behavior_key")
                      or row.get("canonical_label") or "").strip()
            if key:
                case["type_override_key"] = key
            label = str(row.get("canonical_label") or "").strip()
            if not label:
                label = str(row.get("taxonomy_path") or "").split("/")[-1].strip()
            if label:
                case["type_override_label"] = label
                case["type_group_label"] = label
        # 🔴 `same_raw`（默认）**不贴 linkable**：存量 v6 结果必须逐字节不变；
        #   只有分层门/不限门才让 linkable 参与拒绝。
        if with_linkable:
            case["linkable"] = bool(row.get("linkable", False))
        used += 1
        links += 1
    try:
        cov = gov.coverage(tenant_id, datasource_id)
        coverage = float(cov.get("case_coverage") or 0.0)
    except Exception:  # noqa: BLE001 —— 覆盖率读不到 ⇒ 只影响门槛判断，按 0
        coverage = 0.0
    return {
        "used": used,
        "links": links,
        "mode": "taxonomy",
        "version": gov.governance_version(tenant_id, datasource_id),
        "coverage": coverage,
        "overrides": len(overrides),
    }


_HIERARCHICAL_GATES = ("same_leaf", "same_subcategory",
                       "same_category", "same_domain", "transition")


def _apply_type_gate_coverage(spec: SimilaritySpec, cases: list[dict],
                              tax_info: dict) -> tuple[SimilaritySpec, str]:
    """分层门覆盖率门槛：不足 80% ⇒ 剥掉 taxonomy 字段并回退 `same_raw`。

    🔴 半套治理下一半案件按分层、一半按精确，候选集口径无法解释；回退原因
    必须随载荷回报（`taxonomy.fallback=coverage`），⛔ 静默按 same_raw 跑完。
    """
    if spec.type_gate_mode not in _HIERARCHICAL_GATES:
        return spec, ""
    from .type_groups import MIN_COVERAGE

    coverage = float(tax_info.get("coverage") or 0.0)
    if coverage >= MIN_COVERAGE:
        return spec, ""
    for case in cases:
        for key in ("taxonomy_id", "taxonomy_path", "taxonomy_level",
                    "behavior_key", "linkable"):
            case.pop(key, None)
    return replace(spec, type_gate_mode="same_raw"), "coverage"


async def _build_group(cases: list[dict], *, spec: SimilaritySpec,
                       weights: dict[str, float], eps: float,
                       tenant_id: str = "", datasource_id: str = "",
                       username: str = "", text_guard: bool = False,
                       text_guard_min: float = 0.55,
                       max_clusters: int | None = None,
                       max_days: int | None = None,
                       max_space_km: float | None = None,
                       space_mode: str = "",
                       progress_cb: Any = None) -> dict:
    """一组案件聚簇；S4 兜底开启时先拿边、精判 eps 附近、再聚簇。"""
    kwargs = dict(
        weights=weights, eps=eps, min_pts=spec.min_pts,
        max_days=(max_days if max_days is not None else spec.max_days),
        max_space_km=(max_space_km if max_space_km is not None
                      else spec.max_space_km),
        space_mode=(space_mode or spec.space_mode),
        type_gate_mode=spec.type_gate_mode,
        transitions=spec.transitions,
        enforce_min_coverage=spec.enforce_min_coverage,
        escape_enabled=spec.escape_enabled,
        escape_identifiers=spec.escape_identifiers,
        max_pairs_per_case=spec.max_pairs_per_case,
        max_clusters=max_clusters, dimensions=spec.dimensions,
        text_guard=text_guard, text_guard_min=text_guard_min,
    )
    from . import edge_fallback

    if not cases or not edge_fallback.switch():
        return await asyncio.to_thread(build_candidates, cases, **kwargs)
    raw = await asyncio.to_thread(
        build_candidates, cases, **{**kwargs, "eps": 0.0, "edges_only": True})
    edges = raw.get("edges") or []
    refined = await edge_fallback.refine(
        cases, edges, eps=eps, tenant_id=tenant_id,
        datasource_id=datasource_id, username=username,
        on_progress=progress_cb)
    keep = [e for e in (refined.get("edges") or [])
            if float(e.get("score") or 0.0) >= eps]
    result = await asyncio.to_thread(
        build_candidates, cases, **{**kwargs, "edges_override": keep})
    result["fallback"] = refined.get("stats") or {}
    return result


async def _build_by_scenario(cases: list[dict], spec: SimilaritySpec,
                             text_mode: str, *, text_guard: bool = False,
                             text_guard_min: float = 0.55,
                             tenant_id: str = "", datasource_id: str = "",
                             username: str = "", progress_cb: Any = None) -> dict:
    """v6 子类型包：按场景分组、各自权重聚簇，再合并成一份候选载荷。

    组间案件不互相连边（不同子类型 = 不同策略）；需要跨子类型桥接时走
    后续的逃生通道/转换映射，⛔ 不在这里偷偷放宽硬门。
    """
    groups: dict[str, list[dict]] = {}
    for case in cases:
        groups.setdefault(spec.scenario_key(case), []).append(case)

    parts: list[tuple[str, dict, dict]] = []
    scenario_params: dict[str, dict] = {}
    for key, group in groups.items():
        weights = spec.weights_for(group[0])
        scenario = spec.scenario_for(group[0])
        eps = (scenario.eps_embedding if (scenario and text_mode == "embedding"
                                          and scenario.eps_embedding is not None)
               else scenario.eps_bigram if (scenario and text_mode != "embedding"
                                            and scenario.eps_bigram is not None)
               else spec.eps_for(text_mode))
        max_days = (scenario.max_days if scenario and scenario.max_days is not None
                    else spec.max_days)
        max_km = (scenario.max_space_km if scenario and scenario.max_space_km is not None
                  else spec.max_space_km)
        space_mode = (scenario.space_mode if scenario and scenario.space_mode
                      else spec.space_mode)
        scenario_params[key] = {"eps": eps, "max_days": max_days,
                                "max_space_km": max_km,
                                "space_mode": space_mode}
        guard_min = (scenario.text_guard_min
                     if scenario and scenario.text_guard_min is not None
                     else text_guard_min)
        res = await _build_group(
            group, spec=spec, weights=weights, eps=eps,
            tenant_id=tenant_id, datasource_id=datasource_id,
            username=username, text_guard=text_guard,
            text_guard_min=guard_min, max_clusters=None,
            max_days=max_days, max_space_km=max_km, space_mode=space_mode,
            progress_cb=progress_cb)
        for cluster in res["clusters"]:
            cluster["scenario"] = key
        parts.append((key, weights, res))

    clusters = [c for _key, _w, res in parts for c in res["clusters"]]
    truncated = sum(int(res.get("truncated") or 0) for _k, _w, res in parts)
    cap = max_clusters()
    if cap > 0 and len(clusters) > cap:
        truncated += len(clusters) - cap
        clusters = clusters[:cap]
    noise = [n for _k, _w, res in parts for n in res["noise"]]
    edge_count = sum(int(res.get("edge_count") or 0) for _k, _w, res in parts)
    escape_edges = 0
    escape_kinds: dict[str, int] = {}
    for _k, _w, res in parts:
        block = res.get("escape") or {}
        escape_edges += int(block.get("escaped_edges") or 0)
        for kind, count in (block.get("kinds") or {}).items():
            escape_kinds[str(kind)] = escape_kinds.get(str(kind), 0) + int(count)
    fallback = {"status": "off", "judged": 0, "same": 0,
                "different": 0, "uncertain": 0, "llm_calls": 0}
    for _k, _w, res in parts:
        block = res.get("fallback") or {}
        if block:
            fallback["status"] = "ok"
            for key in ("judged", "same", "different", "uncertain", "llm_calls"):
                fallback[key] += int(block.get(key) or 0)
    return {
        "case_count": sum(len(group) for group in groups.values()),
        "clusters": clusters,
        "noise": noise,
        "edge_count": edge_count,
        "truncated": truncated,
        "fallback": fallback,
        "escape": {"enabled": spec.escape_enabled,
                   "escaped_edges": escape_edges,
                   "kinds": escape_kinds},
        "params": {
            "weights": dict(spec.weights),
            "dimensions": list(spec.dimensions),
            "eps": spec.eps_for(text_mode),
            "min_pts": spec.min_pts,
            "max_days": spec.max_days,
            "max_space_km": spec.max_space_km,
            "space_mode": spec.space_mode,
            "type_gate_mode": spec.type_gate_mode,
            "enforce_min_coverage": spec.enforce_min_coverage,
            "escape_enabled": spec.escape_enabled,
            "max_pairs_per_case": spec.max_pairs_per_case,
            "max_clusters": cap,
            # 每个子类型实际用的权重；前端依据条仍按簇内 evidence 画。
            "scenario_weights": {key: dict(w) for key, w, _res in parts},
            "scenario_params": scenario_params,
        },
    }


async def preview_text_sources(ctx: Any, pack: Any, *,
                               sample_per_source: int = 2) -> dict:
    """跑批前检测：文本来源分布 + 掩码样例 + 阻断级警告（同 ACL/RLS 闸门）。"""
    spec = getattr(pack, "similarity", None)
    if not isinstance(spec, SimilaritySpec) or not spec.case_table:
        return {"ok": False, "error": "本领域包没有声明案件相似度的取数来源"}
    if getattr(ctx.schema, "degraded", None):
        return {"ok": False, "error": "本次表结构读取降级，无法确认可查列"}
    gate = ctx.gate_context()
    if getattr(gate, "executor", None) is None:
        return {"ok": False, "error": "执行器未配置，无法检测"}
    table = _visible_table(ctx.schema, spec.case_table)
    if table is None:
        return {"ok": False, "error": f"案件表 {spec.case_table} 不在可查范围"}
    columns = _columns_of(ctx.schema, table)
    simple_text = not (spec.case_text_sql
                       and _visible_tables(ctx.schema, spec.case_text_tables))
    req_from = _day(getattr(ctx, "time_from", ""))
    req_to = _day(getattr(ctx, "time_to", ""))
    if req_from is not None:
        since = req_from
    elif int(spec.max_days) > 0:
        since = datetime.now() - timedelta(days=int(spec.max_days))  # noqa: DTZ005
    else:
        since = datetime(1970, 1, 1)  # noqa: DTZ005
    until = (req_to.replace(hour=23, minute=59, second=59)
             if req_to is not None else None)
    outcome = await _fetch(gate, spec, table, columns, simple_text=simple_text,
                           simple_profile=True, since=since, until=until)
    if outcome is None:
        return {"ok": False, "error": "案件表缺少必需列（或被列级权限裁掉）"}
    if outcome.state not in ("ok", "empty", "truncated"):
        return {"ok": False,
                "error": str(outcome.message or f"取数未通过闸门（{outcome.state}）")}
    rows = list(outcome.rows or [])
    counts: dict[str, int] = {}
    samples: dict[str, list[dict]] = {}
    for row in rows:
        source = str(row.get("text_source") or "unknown")
        counts[source] = counts.get(source, 0) + 1
        if len(samples.get(source) or []) < sample_per_source:
            text = str(row.get("text") or "")
            if text:
                from .implicit_features import mask_case_text
                from .similarity_candidates import _case_summary

                samples.setdefault(source, []).append({
                    "case_id": _case_key(row.get("case_id")),
                    "summary": _case_summary(mask_case_text(text), limit=120),
                })
    total = len(rows)
    warnings: list[str] = []
    if simple_text:
        warnings.append(
            "case_report / case_victim 不可见：文本退化为普通文本列"
            "（通常就是 case_summary 类型模板）。")
    fallback = counts.get("case_summary", 0) + counts.get("unknown", 0)
    if total and fallback / total >= 0.2:
        warnings.append(
            f"{fallback}/{total} 起案件只剩类型模板/空文本；"
            "这些案件的概要会是「—」，文本相似度基本失效。")
    if total > max_cases():
        warnings.append(
            f"本次范围内 {total} 起 > 上限 {max_cases()}："
            "直接挖掘会整块降级，请调大上限或缩小时间范围。")
    tenant_id = getattr(gate, "tenant_id", "") or ""
    try:
        from . import action_features

        action_max = action_features.action_max_cases()
        if (action_features.switch(tenant_id) and action_max
                and total > action_max):
            warnings.append(
                f"动作指纹预算 {action_max} < 案件数 {total}：本次会整批不抽，"
                "action 维缺席。")
    except Exception:  # noqa: BLE001 —— 预检失败只少一条警告
        pass
    try:
        from . import implicit_features

        implicit_max = implicit_features.implicit_max_cases()
        if (implicit_features.switch(tenant_id) and implicit_max
                and total > implicit_max):
            warnings.append(
                f"隐性特征预算 {implicit_max} < 案件数 {total}：本次会整批不抽。")
    except Exception:  # noqa: BLE001
        pass
    if not total:
        warnings.append("当前范围内没有案件。")
    policy = str(getattr(settings, "entity_graph_similarity_text_policy",
                         "auto") or "auto").strip().lower()
    if policy == "require_report":
        report_n = counts.get("report", 0)
        if simple_text or report_n != total:
            warnings.append(
                f"文本来源策略=require_report：{report_n}/{total} 起有报案正文；"
                "当前配置下跑批会直接拒绝。")
    estimates = {"action_model_calls": 0, "implicit_model_calls": 0}
    try:
        from . import action_features

        if (action_features.switch(tenant_id)
                and (not action_features.action_max_cases()
                     or total <= action_features.action_max_cases())):
            estimates["action_model_calls"] = total
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import implicit_features

        if (implicit_features.switch(tenant_id)
                and (not implicit_features.implicit_max_cases()
                     or total <= implicit_features.implicit_max_cases())):
            estimates["implicit_model_calls"] = total
    except Exception:  # noqa: BLE001
        pass
    estimates["summary_model_calls"] = 0
    try:
        from . import summary_features
        from .similarity_candidates import _case_summary

        if summary_features.mode() != "off":
            estimates["summary_model_calls"] = sum(
                1 for row in rows
                if row.get("text")
                and summary_features.needs_llm(str(row.get("text") or ""),
                                               _case_summary(row.get("text"))))
    except Exception:  # noqa: BLE001 —— 预检失败只少一项估计
        pass
    estimates["combined_model_calls"] = 0
    combined = False
    try:
        from . import action_features, implicit_features

        amax = action_features.action_max_cases()
        imax = implicit_features.implicit_max_cases()
        budgets = [b for b in (amax, imax) if b]
        combined = bool(
            "action" in spec.dimensions
            and action_features.switch(tenant_id)
            and implicit_features.switch(tenant_id)
            and (not budgets or total <= min(budgets)))
        if combined:
            estimates["combined_model_calls"] = total
    except Exception:  # noqa: BLE001
        combined = False
    estimates["max_model_calls"] = (
        estimates["summary_model_calls"] + total if combined
        else estimates["action_model_calls"]
        + estimates["implicit_model_calls"]
        + estimates["summary_model_calls"])
    identifier_preview = None
    if spec.escape_enabled:
        try:
            probe = [{"case_id": _case_key(row.get("case_id"))} for row in rows]
            info = await _attach_identifiers(gate, spec, ctx, probe)
            coverage = {
                str(kind): sum(1 for case in probe
                               if kind in (case.get("identifiers") or {}))
                for kind in (spec.escape_identifiers or {})
            }
            identifier_preview = {
                "kinds": info.get("kinds") or {},
                "attached": int(info.get("attached") or 0),
                "coverage": coverage,
            }
            for kind, status in (info.get("kinds") or {}).items():
                if status != "ok":
                    warnings.append(f"逃生标识 {kind} 取数状态：{status}")
            if not identifier_preview["attached"]:
                warnings.append("逃生开关已打开，但没有任何案件挂上标识。")
        except Exception as e:  # noqa: BLE001 —— 预检增强失败不阻断
            warnings.append(f"逃生标识预检失败：{str(e)[:120]}")
    return {
        "ok": True,
        "total_cases": total,
        "by_source": counts,
        "samples": samples,
        "simple_text": simple_text,
        "text_policy": policy,
        "estimates": estimates,
        "identifiers": identifier_preview,
        "warnings": warnings,
    }


async def analyze(ctx: Any, pack: Any) -> dict:
    """跑一次全库案件相似度。返回挖掘载荷（**不抛**：失败 ⇒ degraded）。"""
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
        gate_mode = str(gcfg.get("type_gate_mode") or "")
        gate_transitions = gcfg.get("transitions") or {}
        spec = replace(spec,
                       max_days=int(gcfg.get("max_days", 180)),
                       space_mode=str(gcfg.get("space_mode") or "radius"),
                       max_space_km=float(gcfg.get("space_km", 3.0)),
                       **({"type_gate_mode": gate_mode} if gate_mode else {}),
                       **({"transitions": gate_transitions}
                          if gate_transitions else {}))
    except Exception as e:  # noqa: BLE001 —— 配置坏了⛔ 阻断研判
        logger.warning("串并相似度：硬门配置读取失败（用包默认）：%s", e)
    # 🆕 逃生通道开关：默认关；打开后才会去查标识（成本旋钮）。
    if (getattr(settings, "entity_graph_similarity_escape", False)
            and not spec.escape_enabled):
        spec = replace(spec, escape_enabled=True)
    # 🆕 每案候选边上限：召回/性能旋钮；0 = 不限。
    try:
        raw_pairs = int(getattr(
            settings, "entity_graph_similarity_max_pairs_per_case", 5))
        spec = replace(spec, max_pairs_per_case=(
            None if raw_pairs <= 0 else max(1, min(50, raw_pairs))))
    except (TypeError, ValueError):
        pass
    # 🆕 口径档位（默认 v6，保持现行结果）；v7 五槽位为实验档。
    profile_info: dict[str, Any] = {"profile": "v6"}
    try:
        profile_info = {}
        spec, profile_info = _apply_similarity_profile(
            spec, getattr(settings, "entity_graph_similarity_profile", "v6"))
    except Exception as e:  # noqa: BLE001 —— 档位转换失败⛔ 阻断挖掘
        logger.warning("串并相似度：口径档位应用失败（回落 v6）：%s", e)
        profile_info = {"profile": "v6", "fallback": "profile_error",
                        "message": str(e)[:200]}

    _progress(ctx, "fetching", "读取案件数据")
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

    policy = str(getattr(settings, "entity_graph_similarity_text_policy",
                         "auto") or "auto").strip().lower()
    if policy == "require_report":
        report_n = sum(1 for row in rows
                       if str(row.get("text_source") or "") == "report")
        if simple_text or report_n != len(rows):
            return _degraded(
                "text_source_required",
                f"文本来源策略=require_report：仅 {report_n}/{len(rows)} 起有报案正文，"
                "本次未跑（改策略或补齐报案正文后再试）")
    cases = [extract_features(row, text=row.get("text")) for row in rows]
    _progress(ctx, "fetched", f"读取 {len(cases)} 起案件",
              len(cases), len(cases))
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
    # 🆕 分层硬门：把已批准治理行的 taxonomy 字段贴到案件上；没有映射的案件
    #   一个字段都不贴 ⇒ 与旧行为逐字节一致。治理库读失败也只让分层缺席。
    tax_info: dict[str, Any] = {}
    extra_taxonomy: dict[str, Any] | None = None
    requested_gate = spec.type_gate_mode
    try:
        tax_info = _attach_taxonomy(
            cases, getattr(gate, "tenant_id", "") or "",
            getattr(gate, "datasource_id", "") or "",
            with_linkable=requested_gate in (
                "same_leaf", "same_subcategory", "same_category",
                "same_domain", "any", "transition"))
    except Exception as e:  # noqa: BLE001 —— 分层是增强，⛔ 阻断研判
        logger.warning("串并相似度：分层治理装载失败（按原始类型）：%s", e)
        tax_info = {}
    # 分层模式启用前必须过覆盖率门槛；半套治理直接按原始类型精确匹配
    #   （⛔ 一半分层一半精确 —— 候选集口径无法解释）。
    spec, fallback_reason = _apply_type_gate_coverage(spec, cases, tax_info)
    if tax_info.get("used") or fallback_reason:
        extra_taxonomy = {
            "mode": tax_info.get("mode") or "taxonomy",
            "requested_mode": requested_gate,
            "type_gate_mode": spec.type_gate_mode,
            "used_cases": 0 if fallback_reason else int(tax_info.get("used") or 0),
            "governance_version": tax_info.get("version") or "",
            "coverage": float(tax_info.get("coverage") or 0.0),
            "fallback": fallback_reason,
        }
    # 🆕 v3（B1b）：角色集合要按 `case_id IN (...)` 再查一次（主查询只有案件表）；
    # 取不到 ⇒ `actor` 整维 absent，状态如实随载荷下发。
    roles_mode = await _attach_roles(gate, spec, ctx, cases)
    # 🆕 逃生通道：只有开关打开才查标识；失败只让该 kind 缺席（⛔ 阻断）。
    identifier_info: dict[str, Any] | None = None
    if spec.escape_enabled:
        try:
            identifier_info = await _attach_identifiers(gate, spec, ctx, cases)
        except Exception as e:  # noqa: BLE001
            logger.warning("串并相似度：逃生标识取数失败（本次不豁免）：%s", e)
            identifier_info = {"kinds": {}, "attached": 0,
                               "error": str(e)[:200]}
    # 🆕 S3 隐性特征（默认关）：抽到的手法特征并入 `method_tokens`，维度仍是四维。
    # 🔴 只要有一案没抽成就不合并（见 `implicit_features` 抬头）；状态如实上报。
    extra: dict[str, Any] = {}
    if type_group_info:
        extra["type_groups"] = type_group_info
    if extra_taxonomy:
        extra["taxonomy"] = extra_taxonomy
    if identifier_info is not None:
        extra["identifiers"] = identifier_info
    # 🆕 动作 + 隐性特征合并成一次模型调用（两边都开且都允许全量时才合并）。
    # 🔴 v7 没有独立 `action` 维（它并进 method 槽），但 v7 仍然需要动作指纹
    #    ⇒ 不能只判 `"action" in spec.dimensions`，否则 v7 只跑隐性、动作永远缺席。
    action_needed = ("action" in spec.dimensions
                     or "spacetime" in spec.dimensions
                     or "property" in spec.dimensions)
    combined_done = False
    try:
        from . import action_features, combined_features, implicit_features

        action_max = action_features.action_max_cases()
        implicit_max = implicit_features.implicit_max_cases()
        budgets = [b for b in (action_max, implicit_max) if b]
        budget_ok = (not budgets or len(cases) <= min(budgets))
        if (action_needed
                and action_features.switch(getattr(gate, "tenant_id", ""))
                and implicit_features.switch(getattr(gate, "tenant_id", ""))
                and budget_ok):
            _progress(ctx, "action", "动作+隐性特征合并抽取", 0, len(cases))
            batch = await combined_features.extract_cases(
                cases,
                tenant_id=getattr(gate, "tenant_id", "") or "",
                datasource_id=getattr(gate, "datasource_id", "") or "",
                username=getattr(gate, "username", "") or "",
                budget=min(budgets) if budgets else None,
                on_progress=lambda done, total: _progress(
                    ctx, "action", "动作+隐性特征合并抽取", done, total),
            )
            action_used = action_features.attach_actions(
                cases, [r["action"] for r in batch["results"]])
            implicit_used = implicit_features.merge_method_tokens(
                cases, [r["implicit"] for r in batch["results"]])
            action_agg = batch["action"]
            implicit_agg = batch["implicit"]
            extra["action"] = {
                "status": action_agg["status"],
                "used": action_used,
                "extracted": action_agg["extracted"],
                "failed": action_agg["failed"],
                "cache_hits": action_agg["cache_hits"],
                "llm_calls": action_agg["llm_calls"],
                "retries": action_agg.get("retries", 0),
                "reason": action_agg["reason"],
            }
            extra["features_status"] = implicit_agg["status"]
            extra["implicit"] = {
                "status": implicit_agg["status"],
                "used": implicit_used,
                "extracted": implicit_agg["extracted"],
                "failed": implicit_agg["failed"],
                "cache_hits": implicit_agg["cache_hits"],
                "llm_calls": implicit_agg["llm_calls"],
                "retries": implicit_agg.get("retries", 0),
                "stats": implicit_agg.get("stats") or {},
                "other_samples": implicit_agg.get("other_samples") or {},
                "reason": implicit_agg["reason"],
            }
            combined_done = True
    except Exception as e:  # noqa: BLE001 —— 合并失败退回两条独立路径
        logger.warning("串并相似度：合并特征抽取失败（退回分开调用）：%s", e)
    try:
        from . import implicit_features

        if not combined_done and implicit_features.switch(getattr(gate, "tenant_id", "")):
            _progress(ctx, "implicit", "隐性特征抽取", 0, len(cases))
            batch = await implicit_features.extract_cases(
                cases,
                tenant_id=getattr(gate, "tenant_id", "") or "",
                datasource_id=getattr(gate, "datasource_id", "") or "",
                username=getattr(gate, "username", "") or "",
                budget=implicit_features.implicit_max_cases() or None,
                on_progress=lambda done, total: _progress(
                    ctx, "implicit", "隐性特征抽取", done, total),
            )
            used = implicit_features.merge_method_tokens(cases, batch["results"])
            extra["features_status"] = batch["status"]
            extra["implicit"] = {
                "extracted": batch["extracted"],
                "failed": batch["failed"],
                "cache_hits": batch["cache_hits"],
                "llm_calls": batch["llm_calls"],
                "retries": int(batch.get("retries") or 0),
                "used": used,
                "stats": batch.get("stats") or {},
                "other_samples": batch.get("other_samples") or {},
                "reason": batch["reason"],
            }
    except Exception as e:  # noqa: BLE001 —— 增强面失败 ⛔ 不许打断整块相似度
        logger.warning("串并相似度：隐性特征抽取失败（只用结构化特征）：%s", e)
        extra["features_status"] = "failed"
        extra["implicit"] = {"extracted": 0, "failed": len(cases),
                             "cache_hits": 0, "llm_calls": 0, "used": False,
                             "reason": "internal_error"}

    # 🆕 v5 动作指纹（默认开）：v6 声明 `action` 维，v7 并进 method 槽，都要抽。
    # 失败/关闭 ⇒ 该子信号 absent（权重在剩余维重归一），⛔ 不阻断串并。
    if action_needed:
        try:
            from . import action_features

            if (not combined_done
                    and action_features.switch(getattr(gate, "tenant_id", ""))):
                _progress(ctx, "action", "动作指纹抽取", 0, len(cases))
                action_batch = await action_features.extract_cases(
                    cases,
                    tenant_id=getattr(gate, "tenant_id", "") or "",
                    datasource_id=getattr(gate, "datasource_id", "") or "",
                    username=getattr(gate, "username", "") or "",
                    budget=action_features.action_max_cases() or None,
                    on_progress=lambda done, total: _progress(
                        ctx, "action", "动作指纹抽取", done, total),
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
            elif not combined_done:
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

    _progress(ctx, "embedding", "计算文本向量")
    text_mode, text_note = await _attach_vectors(cases)
    _progress(ctx, "embedding", f"文本模式：{text_mode}")
    # 聚类本身是同步 O(n²)，没有逐案进度 ⇒ 先走不确定态；
    # 兜底精判阶段会报真实 done/total，聚完再报 100%。
    _progress(ctx, "clustering", f"计算候选边（已读入 {len(cases)} 起）", 0, 0)
    text_guard = bool(getattr(settings, "entity_graph_similarity_text_guard", False))
    try:
        text_guard_min = float(getattr(
            settings, "entity_graph_similarity_text_guard_min", 0.55))
    except (TypeError, ValueError):
        text_guard_min = 0.55
    def _fallback_progress(done: int, total: int) -> None:
        _progress(ctx, "fallback", "兜底精判 eps 附近边", done, total)

    try:
        if spec.scenarios:
            # 🆕 v6：子类型包按场景选权重，分组聚簇后合并。
            result = await _build_by_scenario(
                cases, spec, text_mode,
                text_guard=text_guard, text_guard_min=text_guard_min,
                tenant_id=getattr(gate, "tenant_id", "") or "",
                datasource_id=getattr(gate, "datasource_id", "") or "",
                username=getattr(gate, "username", "") or "",
                progress_cb=_fallback_progress)
        else:
            result = await _build_group(
                cases, spec=spec, weights=spec.weights,
                eps=spec.eps_for(text_mode),
                tenant_id=getattr(gate, "tenant_id", "") or "",
                datasource_id=getattr(gate, "datasource_id", "") or "",
                username=getattr(gate, "username", "") or "",
                text_guard=text_guard, text_guard_min=text_guard_min,
                max_clusters=max_clusters(),
                progress_cb=_fallback_progress,
            )
    except Exception as e:  # noqa: BLE001 —— 纯函数失败说明数据形状坏了，如实降级
        logger.warning("串并相似度：聚簇失败：%s", e)
        return _degraded("cluster_error", str(e)[:200])
    if result.get("fallback") is not None:
        extra["fallback"] = result["fallback"]

    # 🆕 凝聚闸门：`mark` 标 review_required（默认）；`drop` 剔除低凝聚/长链簇。
    #    ⚠️ 标定前默认不 drop —— 链长但真实的长串并会被误删。
    gate_mode = str(getattr(
        settings, "entity_graph_similarity_cohesion_gate", "mark") or "mark").lower()
    if gate_mode not in ("off", "mark", "drop"):
        gate_mode = "mark"
    cohesion_dropped = 0
    if gate_mode != "off":
        for cluster in result["clusters"]:
            cluster["review_required"] = not bool(
                cluster.get("cohesion_ok", True))
        if gate_mode == "drop":
            kept = [c for c in result["clusters"]
                    if c.get("cohesion_ok", True)]
            cohesion_dropped = len(result["clusters"]) - len(kept)
            result["clusters"] = kept
    extra["cohesion_gate"] = {"mode": gate_mode,
                              "dropped": cohesion_dropped}

    # 🆕 概要只服务展示，不参与打分/聚类 ⇒ 聚类完成后只给**簇内成员**生成。
    clustered_ids = {
        _case_key(member.get("case_id"))
        for cluster in result["clusters"]
        for member in (cluster.get("members") or [])
        if isinstance(member, dict)
    }
    member_cases = [case for case in cases
                    if _case_key(case.get("case_id")) in clustered_ids]
    try:
        from . import summary_features

        if summary_features.mode() == "off":
            extra["summary"] = {"status": "off", "used": 0, "failed": 0,
                                "cache_hits": 0, "llm_calls": 0,
                                "skipped_budget": 0, "reason": "switch_off"}
        elif not member_cases:
            extra["summary"] = {"status": "skipped", "used": 0, "failed": 0,
                                "cache_hits": 0, "llm_calls": 0,
                                "skipped_budget": 0, "reason": "no_clusters"}
        else:
            _progress(ctx, "summary", "生成簇内概要", 0, len(member_cases))
            summary_batch = await summary_features.summarize_cases(
                member_cases,
                tenant_id=getattr(gate, "tenant_id", "") or "",
                username=getattr(gate, "username", "") or "",
                budget=summary_features.max_cases() or None,
                on_progress=lambda done, total: _progress(
                    ctx, "summary", "生成簇内概要", done, total),
            )
            _refresh_cluster_summaries(result["clusters"], member_cases)
            extra["summary"] = {
                "status": summary_batch["status"],
                "used": summary_batch["used"],
                "failed": summary_batch["failed"],
                "cache_hits": summary_batch["cache_hits"],
                "llm_calls": summary_batch["llm_calls"],
                "skipped_budget": summary_batch["skipped_budget"],
                "reason": summary_batch["reason"],
            }
    except Exception as e:  # noqa: BLE001 —— 兜底失败只让簇用规则概要
        logger.warning("串并相似度：簇内概要兜底失败（用规则概要）：%s", e)
        extra["summary"] = {"status": "failed", "used": 0,
                            "failed": len(member_cases), "cache_hits": 0,
                            "llm_calls": 0, "skipped_budget": 0,
                            "reason": "internal_error"}

    # 🆕 簇级模型说明：只对**簇**调模型（数量远小于案件数），失败/超预算
    #    不写 `narrative`，前端回退规则文案。
    try:
        from . import cluster_narrative

        if cluster_narrative.switch() and result["clusters"]:
            _progress(ctx, "narrative", "生成簇说明", 0, len(result["clusters"]))
            narrative_batch = await cluster_narrative.generate(
                result["clusters"],
                tenant_id=getattr(gate, "tenant_id", "") or "",
                username=getattr(gate, "username", "") or "",
                spec_fingerprint=spec.fingerprint(),
                on_progress=lambda done, total: _progress(
                    ctx, "narrative", "生成簇说明", done, total),
            )
            extra["cluster_narrative"] = narrative_batch
    except Exception as e:  # noqa: BLE001 —— 说明失败只回退规则文案
        logger.warning("串并相似度：簇级模型说明失败（回退规则文案）：%s", e)
        extra["cluster_narrative"] = {"status": "failed", "generated": 0,
                                      "cache_hits": 0, "failed": 0,
                                      "llm_calls": 0,
                                      "reason": "internal_error"}

    _progress(ctx, "clustering", f"聚出 {len(result['clusters'])} 组候选",
              len(cases), len(cases))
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
        # 🆕 逃生通道可观测：命中边数 / 标识类型；⛔ 原值。
        "escape": result.get("escape"),
        # 🆕 口径版本随参数一起下发：历史快照不带这个键 ⇒ 一律按 `v1` 读（见前端/台账）。
        "params": {**result["params"], "spec_version": str(spec.version),
                   "spec_fingerprint": spec.fingerprint(),
                   "similarity_profile": profile_info},
        "source": {"table": table, "window_days": int(spec.max_days),
                   "since": since.strftime("%Y-%m-%d")},
        **extra,
    }
