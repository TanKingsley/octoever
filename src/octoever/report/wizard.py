"""报告向导的**候选指标**（批 4）：问卷 → 候选 → 每条当场跑。

## 🔴 候选只有两个来源，⛔ 不让模型凭空写表达式

1. **语义库里已发布的指标**（按关键词命中）—— 口径是别人已经治理过的，选了就是复用。
2. **从真实 schema 推出来的聚合草案**（`COUNT(*)` / `SUM(数值列)` / `AVG(数值列)`）——
   列名**逐字来自内省结果**，不猜。

为什么不让模型生成 `expr`：v1 的口径校验（`routes_metrics._check_expr_identifiers`）只认
**单表列名**。模型编一个列名，后果不是"报错说列不存在"，而是**确认页跑不通**，
用户会以为是数据库或平台的问题。⇒ 需要"别的口径"时，正确动作是去语义库加指标，
而不是让向导现编。

## 🔴 试跑与真跑必须是**同一份** SQL

候选的 SQL 由 `routes_metrics.build_metric_sql`（执行器的**唯一**实现）生成，
再交给 `utils/curated_exec.run_sql`（三个出口闸的**唯一**实现）执行
⇒ 试跑看到的数 = 确认后 `report_generate` 看到的数。⛔ 不要在向导里另写一句
`SELECT ... FROM ...`：两份 SQL 的差别（时间范围、默认过滤、粒度写法）恰好是
"试跑通过、真跑不一样"的来源，而且两边都不会报错。

## 如实三档

每条候选带 `preview`：`ok=True` 才有列与行；`ok=False` 时 `reason` 必须写清
（表达式不合法 / 表不可见 / 执行失败），⛔ 不许静默跳过那一条（用户会以为它没问题）。
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

#: 一次最多给几条候选。⚠️ 每一条都要**真跑一次**，它直接决定这一步的耗时与成本。
MAX_CANDIDATES = 8

#: 试跑只看前若干行：确认页是"看看列名和前几行对不对"，⛔ 不是取全量。
PREVIEW_ROWS = 20

#: 推断"数值列"用的类型关键词（小写子串匹配）。⛔ 别把 `varchar` 里的 `char` 算进来。
_NUMERIC_HINTS = ("int", "decimal", "numeric", "float", "double", "real", "number", "money")

#: 数值列里**明显不该求和的**：主键、外键、编号、卡号、电话 —— 加起来的数没有意义，
#: 却会排在最前面（通常还叫 `id`/`amount_id`），把真正的金额列挤出候选。
_NOT_SUMMABLE = ("id", "code", "no", "phone", "mobile", "tel", "card", "account_no",
                 "year", "month", "day", "age")


def _numeric_columns(columns: list[dict]) -> list[dict]:
    out = []
    for c in columns or []:
        name = str(c.get("name") or "")
        typ = str(c.get("type") or "").lower()
        if not name or not any(h in typ for h in _NUMERIC_HINTS):
            continue
        low = name.lower()
        if low in _NOT_SUMMABLE or any(low.endswith(f"_{s}") or low == s for s in _NOT_SUMMABLE):
            continue
        out.append(c)
    return out


def _label(column: dict) -> str:
    """列的中文名：优先列注释，没有就用列名（⛔ 不编一个业务名）。"""
    return str(column.get("comment") or column.get("name") or "").strip()


def options(tenant_id: str, role: str) -> dict:
    """问卷的可选项（业务对象 / 时间粒度 / 受众）。

    🔴 业务对象走 `column_acl.filter_tables`：整表不可见的不出现在选项里 ——
    问卷里能选一张自己看不见的表，等于把"哪些表存在"泄露出去。
    """
    from ..utils.column_acl import filter_tables
    from ..utils.metric_dimensions import DIM_GRANULARITIES

    tables = _tables(tenant_id)
    kept = filter_tables(tables, tenant_id=tenant_id, role=role)
    objects = [{"name": t.qualified_name if t.db_name else t.name,
                "comment": getattr(t, "comment", "") or "",
                "is_view": bool(getattr(t, "is_view", False))}
               for t, _keep in kept]
    objects.sort(key=lambda d: d["name"])
    return {
        "objects": objects,
        "grains": list(DIM_GRANULARITIES),
        # 受众只影响**口吻**（③ 层 tone），⛔ 不影响口径 —— 这里给的是常用档，可自由输入。
        "audiences": ["局领导（三句话看完）", "业务部门（要明细）", "存档（公文格式）"],
    }


def columns(tenant_id: str, role: str, table: str) -> dict | None:
    """某张表的列（问卷第 3/4 题的可选项）。表不可见 / 不存在 ⇒ `None`（路由回 404）。"""
    from ..utils.column_acl import filter_tables

    objs = options(tenant_id, role)["objects"]
    if not any(o["name"] == table for o in objs):
        return None
    for t, _keep in filter_tables(_tables(tenant_id), tenant_id=tenant_id, role=role):
        name = t.qualified_name if t.db_name else t.name
        if name != table:
            continue
        numeric = {c.get("name") for c in _numeric_columns(t.columns)}
        return {"table": name,
                "columns": [{"name": c.get("name"), "type": c.get("type") or "",
                             "comment": c.get("comment") or "",
                             "numeric": c.get("name") in numeric}
                            for c in (t.columns or [])]}
    return None


def _tables(tenant_id: str):
    from ..api.deps import get_connector

    return get_connector(tenant_id).get_all_tables_info()


def _qualified(t) -> str:
    return t.qualified_name if getattr(t, "db_name", "") else t.name


def _find_table(tables, name: str):
    wanted = (name or "").strip().lower()
    if not wanted:
        return None
    for t in tables:
        if _qualified(t).lower() == wanted or t.name.lower() == wanted:
            return t
    return None


def _dims(answer, table_columns: set[str]) -> list[str]:
    """问卷 → 维度列表（`列` 或 `列@粒度`）。🔴 只认表里**真实存在**的列名。"""
    out: list[str] = []
    col = (answer.group_column or "").strip()
    if col and col.lower() in table_columns:
        out.append(col)
    tcol = (answer.time_column or "").strip()
    grain = (answer.grain or "").strip().lstrip("@").lower()
    if tcol and tcol.lower() in table_columns:
        out.append(f"{tcol}@{grain}" if grain else tcol)
    return out


def _library_candidates(tenant_id: str, role: str, answer) -> tuple[list[dict], list[str]]:
    """语义库里命中关键词的已发布指标。返回 `(候选, 备注)`。"""
    from ..semantic.store import get_semantic_store
    from ..utils.metric_dimensions import DIM_GRANULARITIES

    tokens = [t for t in _tokens(answer.focus) if t]
    store = get_semantic_store(tenant_id)
    store.ensure_loaded()

    picked: list[tuple[int, object]] = []
    for m in store.metrics:
        if not getattr(m, "published", False) or not m.visible_to(role):
            continue
        if answer.object and (m.default_table or "").strip():
            if (m.default_table or "").strip().lower() != answer.object.strip().lower():
                continue
        hay = " ".join((m.id or "", m.name or "", m.aliases or "",
                        m.definition or "", m.category or "")).lower()
        hit = sum(1 for t in tokens if t in hay)
        if tokens and not hit:
            continue
        picked.append((hit, m))
    picked.sort(key=lambda p: (-p[0], p[1].name or ""))
    picked = picked[:MAX_CANDIDATES]

    notes: list[str] = []
    if not picked:
        notes.append("指标库里没有命中「%s」的已发布指标 —— 下面是按表结构推的草案。"
                     % (answer.focus or answer.object or "这次的问题"))
    out = []
    for _hit, m in picked:
        dims = []
        col = (answer.group_column or "").strip()
        if col and col in (m.group_columns or []):
            dims.append(col)
        grain = (answer.grain or "").strip().lstrip("@").lower()
        if (answer.time_column or "").strip() == (m.time_column or "").strip() and grain:
            if grain in DIM_GRANULARITIES:
                dims.append(f"{answer.time_column}@{grain}")
        out.append({
            "id": f"lib:{m.id}", "source": "library", "metric_id": m.id,
            "name": m.name or m.id,
            "definition": m.definition or "（语义库里没有写人话定义）",
            "expr": m.expr or "", "default_table": m.default_table or "",
            "time_column": m.time_column or "",
            "group_columns": list(m.group_columns or []),
            "dimensions": dims,
            # 🆕 不写死图型：交给运行时 `pick_kind` 按数据形状挑（时间轴 → 折线 /
            # 可加总构成 → 饼图 / 其余 → 柱状）。用户能在预览里改，改了才落 type。
            "chart": {"auto": True} if dims else {},
        })
    return out, notes


def _schema_candidates(table, answer) -> tuple[list[dict], list[str]]:
    """从真实 schema 推的聚合草案。列名逐字来自内省结果。"""
    from ..utils.metric_dimensions import DIM_GRANULARITIES

    name = _qualified(table)
    cols = table.columns or []
    col_names = {str(c.get("name") or "").lower() for c in cols}
    dims = _dims(answer, col_names)
    by_suffix = ("，" + "、".join(dims)) if dims else ""
    chart = {"auto": True} if dims else {}

    cands = [{
        "id": "schema:count", "source": "schema", "metric_id": "",
        "name": f"{name}·记录数",
        "definition": f"{name} 表的记录条数{by_suffix}。",
        "expr": "COUNT(*)", "default_table": name,
        "time_column": (answer.time_column or "").strip(),
        "group_columns": [c for c in [(answer.group_column or "").strip()] if c],
        "dimensions": dims, "chart": chart,
    }]
    for c in _numeric_columns(cols)[:4]:
        cn = str(c.get("name") or "")
        label = _label(c)
        for fn, word in (("SUM", "合计"), ("AVG", "平均")):
            cands.append({
                "id": f"schema:{fn.lower()}:{cn}", "source": "schema", "metric_id": "",
                "name": f"{name}·{label}{word}",
                "definition": f"{name} 表里「{label}」（{cn}）的{word}{by_suffix}。",
                "expr": f"{fn}({cn})", "default_table": name,
                "time_column": (answer.time_column or "").strip(),
                "group_columns": [c for c in [(answer.group_column or "").strip()] if c],
                "dimensions": dims, "chart": chart,
            })
    notes = []
    if not _numeric_columns(cols):
        notes.append(f"表 {name} 没有可求和的数值列 —— 只能给记录数。")
    # 🔴 用户填了但表里没有的列，**逐名列出来**：静默丢掉的话，报告会按"没分组"
    #    出一张总数表，而用户以为自己要的分组已经生效了。
    for label, raw in (("分组列", (answer.group_column or "").strip()),
                       ("时间列", (answer.time_column or "").strip())):
        if raw and raw.lower() not in col_names:
            notes.append(f"{label}「{raw}」不在表 {name} 里，已忽略。")
    if (answer.grain or "").strip().lstrip("@").lower() not in \
            set(DIM_GRANULARITIES) | {""}:
        notes.append("粒度只支持 %s，已忽略。" % "/".join(DIM_GRANULARITIES))
    return cands, notes


async def _preview(tenant_id: str, username: str, role: str,
                   cand: dict) -> dict:
    """把一条候选**真跑一次**（限行）。`ok=False` 必须带原因。"""
    from ..api.routes_metrics import MetricQueryRequest, build_metric_sql
    from ..utils.curated_exec import run_sql

    empty = {"ok": False, "reason": "", "sql": "", "columns": [], "rows": [],
             "row_count": 0, "truncated": False, "rls_applied": False,
             "elapsed_ms": 0, "masked_columns": []}
    from ..semantic.store import Metric

    metric = Metric(id=cand["id"], name=cand["name"], expr=cand["expr"],
                    default_table=cand["default_table"],
                    group_columns=list(cand.get("group_columns") or []),
                    time_column=cand.get("time_column") or "")
    try:
        sql = build_metric_sql(
            metric,
            MetricQueryRequest(metric=cand["id"], dimensions=cand.get("dimensions") or [],
                              limit=PREVIEW_ROWS),
            _tables(tenant_id))
    except Exception as e:                      # noqa: BLE001 —— 口径不合法要写在那一行
        detail = getattr(e, "detail", None) or str(e)
        return {**empty, "reason": str(detail)}
    # 🆕 批 A：预览弹窗要显示「执行耗时」。⚠️ 只计时 `run_sql` 这一段 ——
    # 把口径编译也算进去会让"这条为什么慢"从 SQL 变成前端看不懂的东西。
    started = time.perf_counter()
    res = await run_sql(tenant_id, username, role, sql,
                        question=cand["name"], source_label="报告向导·试跑",
                        purpose="点选即查")
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    if not res.get("ok"):
        return {**empty, "sql": res.get("sql") or sql, "elapsed_ms": elapsed_ms,
                "reason": str(res.get("detail") or res.get("execution_error") or "执行失败")}
    return {
        "ok": True, "reason": "", "sql": res.get("sql") or sql,
        "elapsed_ms": elapsed_ms,
        # ⚠️ 这条路径走的是只读 SQL 直连（`curated_exec.run_sql`），**不经过**指标
        # 执行器那套脱敏 ⇒ 这里恒为空列表。界面上⛔ 别把它渲染成"已脱敏"。
        "masked_columns": list(res.get("masked_columns") or []),
        "columns": res.get("columns") or [], "rows": res.get("rows") or [],
        "row_count": int(res.get("row_count") or 0),
        "truncated": bool(res.get("truncated")),
        "rls_applied": bool(res.get("rls_applied")),
    }


#: 预览弹窗第 4 个 Tab 的「图表类型」下拉。**每一种都在服务端算好**
#: （`options[key]`），前端只负责在几份 option 之间切换。
#: ⚠️ 「表格视图」不在这里：它就是那张样例数据表，前端直接画，没有 option 可建。
PREVIEW_CHART_KINDS = ("bar", "line", "pie")


def _clean_chart(chart, dims: list[str]) -> dict:
    """校验向导写进槽位的图配置。

    - 没有维度 ⇒ **丢弃**（推不出横轴，存进去也画不出来）
    - 有维度但没给 ⇒ `{"auto": True}`（运行时按数据形状挑图型）
    - 给了 `type` ⇒ 必须是弹窗能看到的那三档之一（`PREVIEW_CHART_KINDS`），
      写错**当场 400** —— ⛔ 别等渲染期静默降级成柱状
    - 🔴 **恒补 `auto: True`**：向导只给图型、不给 x/series；没有 `auto` 就
      `derive_spec` 根本不会被调用，图会静默画不出来
    """
    if not dims:
        return {}
    if chart is None:
        chart = {}
    if not isinstance(chart, dict):
        raise ValueError("图表配置必须是对象")
    allowed = {"auto", "type", "title", "unit"}
    unknown = sorted(set(chart) - allowed)
    if unknown:
        raise ValueError("图表配置里有不认识的键：" + "、".join(unknown))
    out: dict = {}
    kind = str(chart.get("type") or "").strip().lower()
    if kind and kind != "auto":
        if kind not in PREVIEW_CHART_KINDS:
            raise ValueError("不支持的图表类型：%s（可用：auto / %s）"
                             % (kind, " / ".join(PREVIEW_CHART_KINDS)))
        out["type"] = kind
    for key in ("title", "unit"):
        val = chart.get(key)
        if isinstance(val, str) and val.strip():
            out[key] = val.strip()
    out["auto"] = True
    return out


def _chart_preview(chart: dict, preview: dict, *,
                   time_axis: bool = False, additive: bool = False) -> dict:
    """预览弹窗第 4 个 Tab：把这一条候选的**图**提前算出来（几种类型各一份）。

    🔴 option 必须在**服务端**拼（`utils/chart_spec.build_option`，与导出/对话同一条实现）。
    前端 `lib/chart.js` 的模块头写死了这条：⛔ 前端不许建 option —— 两份实现各自漂，
    症状是「弹窗里的图和下周报告里的图不是同一张」，而两边都不报错。

    ⇒ 返回 `{"option": <dict>|None, "reason": "<为什么画不出来>",
              "default_kind": "<默认那一档>",
              "default_from": "pick"|"type", "default_reason": "<为什么是这一档>",
              "options": {"bar"/"line"/"pie": <dict>}, "reasons": {…}}`。
    `default_from` 区分「按数据形状挑的」与「模板/用户钉的」—— 界面只对前者说「推荐」，
    对后者说「已指定」（把模板钉的档说成推荐，用户会以为还有更合适的）。
    默认档 = `chart.type`（用户/模板钉了图型）或 `pick_kind` 按**数据形状**挑的那一档；
    前端 `openPreview` 用它初始化下拉，⛔ 别再写死 `bar` —— 否则预览与报告里的图不是同一张。
    画不出来⛔ 不猜：`derive_spec` 推不出轴就如实说，猜出来的图横轴可能是另一列；
    某一种类型推不出来只写进 `reasons[那一种]`，**不拖累**其余几种。
    """
    from ..utils.chart_spec import build_option, derive_spec, pick_kind_with_reason

    if not chart:
        return {"option": None, "default_kind": "", "options": {}, "reasons": {},
                "default_from": "", "default_reason": "",
                "reason": "这条口径没有分组维度 —— 明细本来就是一列一列看的，不需要图"}
    columns = preview.get("columns") or []
    rows = preview.get("rows") or []
    dataset = {"columns": columns, "rows": rows}
    base = dict(chart)
    default_kind = str(base.get("type") or "").strip().lower()
    if not default_kind or default_kind == "auto":
        # 🔴 与运行时同一条规则（`runner.render_chart_png`）：没有显式 type 时
        # 按数据形状挑，hints 来自**指标口径**（时间轴 / 可加总），⛔ 不猜列名。
        default_kind, default_reason = pick_kind_with_reason(
            columns, rows, time_axis=time_axis, additive=additive)
        default_from = "pick"
    else:
        default_from = "type"
        default_reason = "模板或你已经指定了这一档"
    title = str(base.get("title") or "")
    unit = str(base.get("unit") or "")
    options: dict[str, dict] = {}
    reasons: dict[str, str] = {}
    for kind in PREVIEW_CHART_KINDS:
        spec = dict(base)
        spec["type"] = kind
        if spec.get("auto"):
            # 🔴 `auto` 的序列是按类型**推**出来的（饼图只许一列数值），
            # ⇒ 换类型必须重新推，⛔ 拿柱状图那份 spec 改个 type 就画。
            spec, why = derive_spec(dataset["columns"], dataset["rows"],
                                    kind=kind, title=title, unit=unit)
            if spec is None:
                reasons[kind] = why
                continue
        option, why = build_option(spec, dataset)
        if option is None:
            reasons[kind] = why
        else:
            options[kind] = option
    return {"option": options.get(default_kind),
            "reason": reasons.get(default_kind, ""),
            "default_kind": default_kind,
            "default_from": default_from,
            "default_reason": default_reason,
            "options": options, "reasons": reasons}


def _tokens(text: str) -> list[str]:
    """关键词粗切：空白与常见分隔符。⛔ 不做分词 —— 这里只做"命中与否"。"""
    raw = (text or "").replace("，", " ").replace("、", " ").replace(",", " ")
    raw = raw.replace("；", " ").replace(";", " ").replace("。", " ")
    return [t.lower() for t in raw.split() if t]


async def propose(tenant_id: str, username: str, role: str, answer) -> dict:
    """问卷答案 → 候选（每条都**跑过**）。`answer` 是 `routes_reports.WizardRequest`。

    顺序：先语义库（治理过的口径优先），再 schema 草案；总共不超过 `MAX_CANDIDATES`。
    """
    from ..utils.column_acl import filter_tables

    notes: list[str] = []
    tables = _tables(tenant_id)
    visible = {_qualified(t): t for t, _k in filter_tables(tables, tenant_id=tenant_id,
                                                           role=role)}
    table = visible.get((answer.object or "").strip()) or None
    if answer.object and table is None:
        # 🔴 选了但看不见 ⇒ 只说"看不到"，⛔ 不说是"不存在"（两者口径不同）
        notes.append(f"业务对象「{answer.object}」对当前角色不可见，已忽略该条件。")

    cands, lib_notes = _library_candidates(tenant_id, role, answer)
    notes.extend(lib_notes)
    if table is not None and len(cands) < MAX_CANDIDATES:
        sch, sch_notes = _schema_candidates(table, answer)
        notes.extend(sch_notes)
        cands.extend(sch)
    cands = cands[:MAX_CANDIDATES]

    for cand in cands:
        cand["preview"] = await _preview(tenant_id, username, role, cand)
        # 跑通了才有图可画（跑不通时 `columns/rows` 是空的，画出来只会是一张空图）
        pv = cand["preview"]
        if pv.get("ok"):
            # 两个提示按**指标口径**给（与自由生成同一条）：分组维度里有时间列
            # ⇒ 时间轴；COUNT/SUM 口径 ⇒ 可加总的构成。⛔ 不靠猜列名。
            dims = cand.get("dimensions") or []
            tcol = (cand.get("time_column") or "").strip().lower()
            time_axis = bool(tcol) and any(
                str(d).partition("@")[0].strip().lower() == tcol for d in dims)
            expr = str(cand.get("expr") or "").strip().upper()
            pv["chart"] = _chart_preview(
                cand.get("chart") or {}, pv,
                time_axis=time_axis,
                additive=expr.startswith(("COUNT(", "SUM(")))
    ok = sum(1 for c in cands if c["preview"]["ok"])
    if cands and ok == 0:
        notes.append("候选一条都没跑通 —— 先把上面的原因解决，不要在跑不通的口径上建计划。")
    return {"candidates": cands, "notes": notes,
            "ok_count": ok, "total": len(cands)}


# ══════════════════════════════════════════════════════════════════════════
#  批 5：确认 → 落库 → 结构与绑定一次写全
# ══════════════════════════════════════════════════════════════════════════

#: 向导新建的指标落在哪个分组。指标字典**按 `category` 分组** ⇒ 这是"这条是谁造出来的"
#: 唯一在库里看得见的痕迹（另一个痕迹是审计日志里的用户名）。
#: ⚠️ 刻意**没有**给 `Metric` 加 `source` 列：那要动表结构（本地 alembic + 服务器 create_all
#: 两条腿），而"来源"这件事**今天**用 category + 审计就答得出来。等真的要多来源统计时再加列。
WIZARD_CATEGORY = "报告向导"


def _visible_columns(tenant_id: str, role: str, table: str) -> set[str] | None:
    """表可见 ⇒ 返回**已被列级权限裁过**的列名（小写）；表不可见 ⇒ `None`。

    🔴 用裁过的列去校验表达式：否则"用户看不到的列"照样能写进指标口径，
    而那条指标一旦被别的角色跑到，就把那列的值印在报告里了（权限只在查询期生效，
    列名本身就是信息）。
    """
    from ..utils.column_acl import filter_tables

    wanted = (table or "").strip()
    if not wanted:
        return None
    for t, _keep in filter_tables(_tables(tenant_id), tenant_id=tenant_id, role=role):
        if _qualified(t) != wanted:
            continue
        return {str(c.get("name") or "").lower() for c in (t.columns or [])}
    return None


def _unique_label(label: str, used: set[str]) -> str:
    """槽位名去重（`apply_override` 里重名直接 400，而那是用户看不出来的一次失败）。"""
    from ..report import spec as sp

    base = (label or "").strip()[: sp.MAX_HEADING_LEN] or "指标"
    out, n = base, 1
    while out in used:
        n += 1
        suffix = f"（{n}）"
        out = base[: sp.MAX_HEADING_LEN - len(suffix)] + suffix
    used.add(out)
    return out


def confirm(tenant_id: str, username: str, role: str, template_id: str, items) -> dict:
    """把用户确认的候选落成指标，并按模板生成「结构 + 绑定」。`items` 是
    `routes_reports.WizardConfirmItem` 列表。

    ## 三条纪律

    1. **口径落地前先校验**：表达式用执行器那套 `_check_expr_identifiers` 验（v1 只认单表列名），
       表与列都要**先过列级权限**。⛔ 不因为"候选是我们自己生成的"就跳过 —— 这个端点是公开可调的。
    2. **同名不覆盖**：库里已有同名指标 ⇒ **直接用库里那份**，并在 `notes` 里写明
       "本次草案的口径没有写入"。`SemanticStore.add_metric` 本身就是"同名跳过"，
       不把这句话说出来，用户会以为新口径生效了（而报告用的是旧口径）。
    3. **结构必须能过 `apply_override`**：生成完当场用运行时同一个函数解析一遍，
       解析不过就 400（`SpecOverrideError`）—— ⛔ 别等周日早上定时任务跑出一份空报告。

    返回 `{template_id, sections, slot_meta, bindings, metrics, spec_override, notes}`。
    `sections` 是**解析后**的形状（`narrative` / `narrative_hint` 已按基础模板继承好）：
    前端编辑器的复选框直接吃它，⛔ 不用自己再猜一遍继承规则。
    """
    from ..api.routes_metrics import _check_expr_identifiers
    from ..report import spec as sp
    from ..semantic.store import get_semantic_store

    base = sp.REPORTS.get(template_id or "")
    if base is None:
        raise ValueError(f"没有这份报告模板：{template_id or '（空）'}")

    if len(items) > MAX_CANDIDATES:
        raise ValueError(f"一次最多确认 {MAX_CANDIDATES} 条指标")

    store = get_semantic_store(tenant_id)
    store.ensure_loaded()
    by_name = {(m.name or "").strip(): m for m in store.metrics if (m.name or "").strip()}
    by_id = {m.id: m for m in store.metrics}

    notes: list[str] = []
    picked: list[dict] = []          # [{id, name, expr, dims, chart}]
    seen_ids: set[str] = set()
    for it in items:
        name = (it.name or "").strip()
        dims = [str(d).strip() for d in (it.dimensions or []) if str(d).strip()]
        dims = dims[: sp.MAX_DIMENSIONS]
        # 没有分类维度的槽位画不出图（`derive_spec` 没有轴）⇒ 别把一堆图配置存进去；
        # 有维度却没给图配置 ⇒ 补 `{"auto": True}`：新槽位 label 在基础模板里没有同名项
        # 可继承，不补的话这条永远不出图，而保存与生成都不报错。
        # 🆕 用户预览里选过的图型随 `it.chart` 进来 ⇒ 校验后**照用**（⛔ 别再强制改回 bar）。
        chart = _clean_chart(it.chart, dims)

        metric = None
        created = False
        mid = (it.metric_id or "").strip()
        if mid:
            metric = by_id.get(mid)
            if metric is None or not metric.visible_to(role):
                notes.append(f"指标 {mid} 不存在或当前角色看不到，已跳过。")
                continue
        else:
            if not name:
                raise ValueError("确认的候选必须有名字")
            if not (it.expr or "").strip():
                raise ValueError(f"「{name}」没有口径表达式")
            table = (it.default_table or "").strip()
            cols = _visible_columns(tenant_id, role, table)
            if cols is None:
                notes.append(f"「{name}」的表 {table or '（空）'} 当前角色看不到，已跳过。")
                continue
            # 🔴 抛 400：表达式越界是**调用方**的问题（UI 的候选都来自本服务）。
            _check_expr_identifiers(it.expr.strip(), {c: "" for c in cols}, table)

            metric = by_name.get(name)
            if metric is not None:
                notes.append(
                    f"库里已有同名指标「{name}」，直接用库里那份（口径：{metric.expr}）；"
                    f"本次候选的口径 {it.expr.strip()} 没有写入。")
            else:
                metric = store.add_metric(
                    name=name, expr=it.expr.strip(), default_table=table,
                    time_column=(it.time_column or "").strip(),
                    # 指标声明的是**裸列名**（`group_columns` 不接受 `列@粒度`，
                    # 粒度是报告槽位那一层的事）。
                    group_columns=[d.split("@")[0].strip() for d in dims if d.split("@")[0].strip()],
                    definition=(it.definition or "").strip()
                               or f"{table} 表的 {it.expr.strip()}",
                    category=WIZARD_CATEGORY, published=True)
                by_name[name] = metric
                by_id[metric.id] = metric
                created = True

        # 🆕 没钉图型（`auto`）时，把「按什么形状挑」的两个提示一起存进去 ——
        # 预览里的默认档就是按这两个提示算的；不存的话运行时只能看到 False/False
        # ⇒ 永远落柱状，预览与报告里的图**不是同一张**（正是本批要修的那个病）。
        if chart and not chart.get("type"):
            tcol = (getattr(metric, "time_column", "") or "").strip().lower()
            if tcol and any(str(d).partition("@")[0].strip().lower() == tcol for d in dims):
                chart["time_axis"] = True
            expr_u = (getattr(metric, "expr", "") or it.expr or "").strip().upper()
            if expr_u.startswith(("COUNT(", "SUM(")):
                chart["additive"] = True

        if metric.id in seen_ids:
            notes.append(f"「{metric.name}」重复确认，只算一次。")
            continue
        seen_ids.add(metric.id)
        picked.append({"id": metric.id, "name": metric.name or name,
                       "expr": metric.expr, "dims": dims, "chart": chart,
                       "created": created})

    if not picked:
        raise ValueError("；".join(notes) or "没有可以写进报告的指标 —— 先确认至少一条。")

    # ── 结构：第一条进「总览 · 核心指标」，其余各占「分项」的一个槽位 ──
    # 槽位属性按 **label** 进 `slot_meta`（与 `apply_override` 的继承键同一个：
    # 章节改名不影响，槽位改名才失效）。⛔ 别按指标名当键 —— 重名时标签会变成
    # 「案件数（2）」，键就对不上了（那正是"图静默不出现"的形状）。
    used: set[str] = set()
    slot_meta: dict[str, dict] = {}
    first = picked[0]
    used.add("核心指标")
    sections: list[dict] = [{"heading": "总览", "slots": ["核心指标"], "results": []}]
    # 总览只带维度、**不带图**：这一章是"几个数一眼看完"，图放分项。
    if first["dims"]:
        slot_meta["核心指标"] = {"dimensions": list(first["dims"])}
    rest = picked[1:]
    if rest:
        labels: list[str] = []
        for p in rest:
            lb = _unique_label(p["name"], used)
            labels.append(lb)
            if p["dims"]:
                slot_meta[lb] = {"dimensions": list(p["dims"]), "chart": dict(p["chart"])}
        sections.append({"heading": "分项", "slots": labels, "results": []})
    sections.append({"heading": "结论", "slots": [], "results": []})

    override = {"sections": [
        {"heading": s["heading"],
         "slots": [(({"label": lb, **slot_meta[lb]}) if lb in slot_meta else lb)
                   for lb in s["slots"]],
         "results": s["results"]}
        for s in sections]}

    # 🔴 运行时同一个解析函数当场过一遍：过不了就 400（带人话原因）。
    resolved = sp.apply_override(base, override)

    bindings: dict[str, str] = {"总览.核心指标": picked[0]["id"]}
    if rest:
        for sec in resolved.sections:
            if sec.heading != "分项":
                continue
            for p, slot in zip(rest, sec.metrics):
                bindings[f"分项.{slot.label}"] = p["id"]

    out_sections = [{"heading": sec.heading,
                     "narrative": bool(sec.narrative),
                     "narrative_hint": sec.narrative_hint,
                     "diagram": bool(sec.diagram),
                     "slots": [m.label for m in sec.metrics],
                     "results": [r.label for r in sec.results]}
                    for sec in resolved.sections]

    # 🆕 批 7：界面上药丸显示的是**名字**，而落库要的是 **id**（名字会被改、也能被同名顶替）。
    # 两个都给：`bindings` 是 id（存），`binding_names` 是名字（显示 / 回填表单）。
    # ⚠️ 槽位名可能被加了「（2）」去重，指标名不会 —— 两者不是同一个键，别互相顶替。
    name_of = {p["id"]: p["name"] for p in picked}
    return {
        "template_id": base.id,
        "sections": out_sections,
        "slot_meta": slot_meta,
        "bindings": bindings,
        "binding_names": {k: name_of.get(v, v) for k, v in bindings.items()},
        "metrics": [{"id": p["id"], "name": p["name"], "expr": p["expr"],
                     "created": p["created"]} for p in picked],
        "spec_override": override,
        "notes": notes,
    }
