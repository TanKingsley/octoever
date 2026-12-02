"""指标 / 数据集服务 API（平台能力批 1-4）—— `POST /api/v1/metrics/query`。

📐 设计稿：`docs/archive/platform-capability-batch1-design.md` §4。

**它解决什么**：对外集成要的是「按指标取数」（口径可控、权限可控、可计费），
而不是每次让调用方自己拼 SQL。SQL 由服务端从语义层 `Metric` 的
`expr / default_table / default_filter` 生成。

四条红线（改动前先读）：

1. 🔴 **不新开执行路径**：生成出来的 SQL 必须走与 NL2SQL 同一条治理链 ——
   `validator`（执行器内）→ **RLS 注入**（执行前，与 `pipeline.py` 同一处接缝）→
   **成本防护**（执行器内）→ 执行 → **出口脱敏（含分级联动）**。
   少任何一条都是给治理开后门。
2. 🔴 **字段名走白名单**：表 / 维度 / 过滤列 / 时间列必须**出现在该数据源的 schema 里**，
   `metric.expr` 里的标识符必须能落到该表列上（函数与 SQL 关键字另列白名单）。
   ⛔ 不拼裸用户输入；值一律走字面量转义，且拒绝控制字符与反斜杠。
3. 🔴 **可见性在服务端判**（`Metric.visible_to`），不可见与不存在**回同一个 404**
   （否则 403 等于告诉你「这个指标存在」）。
4. 🔴 **只读**：两种口径都不改写语句、不带写操作。
   - 表型（`source_kind="table"`）：**只读单表**，不解析 `default_table` 之外的关联
     （`Relation` 留给二期），「口径里跨表」会在白名单处 400 —— 报错好过静默算错。
   - SQL 型（`source_kind="sql"`）：用户写的一整条只读 SELECT（**可以 JOIN / 子查询 /
     CTE**），由 `semantic/sql_metric.py` 的 AST 判据收口（根节点只读、全树无写操作、
     不碰系统库、无注释/分号、危险函数黑名单、表必须在数据源目录里）。它**照样**走
     下面同一条治理链 —— ⛔ 别给它单开一条执行路径。

⚠️ 与设计稿的一处**有意偏离**：§4.5 写的「按 `query` 记录类型计费」落不了地 ——
`cost/store.py::RECORD_TYPES` 里没有 `query`，且这里没有 LLM token 可记。
v1 记为**审计 + 自有计数**（`metrics_query_total`），不往成本表里造假行。
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..db.tenant_connector import get_connector, get_executor
from ..utils import metric_result_cache
from ..utils.api_scopes import require_api_scope
from ..utils.data_masking import get_masker
from ..utils.metric_dimensions import DIM_GRANULARITIES
from ..utils.module_gate import require_module
from ..utils.permissions import get_role_level, require_permission
from ..utils.rls_policy import apply_rls
from .deps import audit_action, get_tenant
from .routes_query import _clean_execute_rows

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/metrics", tags=["metrics"])

_GATE = [Depends(require_module("nl2sql"))]

#: 单次调用的行数上限（⛔ 不是「默认值」，是硬帽）
MAX_LIMIT = 10_000
DEFAULT_LIMIT = 1_000
#: 指标值的**固定列名**。⛔ 不用 `metric.name` —— 指标名通常是中文（「销售额」），
#: 而列名走的是 ASCII 标识符白名单；用固定别名让机器调用方的取数形状稳定。
VALUE_ALIAS = "metric_value"

#: 表名/列名白名单。🔴 汉字必须允许：指标库表列是中文是**常态**（`发生时间`/`辖区`），
#: 只认 ASCII 会让 `dimensions` / `time_range` 在真实库上**一律 400**（A3 之前没暴露，
#: 因为这两个参数在指标优先里从没被传过）。
#: 仍然**不收**引号、空白、分号、反引号 ⇒ 拼进 SQL 后不可能改写语句。
_IDENT_RE = re.compile(r"^[A-Za-z_一-鿿][A-Za-z0-9_一-鿿]*$")
#: `metric.expr` 里允许出现、但**不是列名**的词（函数 / 关键字 / 字面量）。
#: ⛔ 白名单之外一律 400 —— 宁可让管理员补登记，也不让表达式把任意标识符带进 SQL。
_EXPR_ALLOWED = {
    "sum", "count", "avg", "min", "max", "round", "abs", "ceil", "floor",
    "coalesce", "ifnull", "nullif", "cast", "convert", "distinct", "case",
    "when", "then", "else", "end", "and", "or", "not", "is", "null", "in",
    "like", "between", "as", "interval", "date", "datetime", "now",
    "current_date", "current_timestamp", "date_format", "strftime", "year",
    "month", "day", "hour", "minute", "substring", "substr", "concat",
    "lower", "upper", "trim", "length", "replace", "true", "false",
}
#: 🔴 与 `_IDENT_RE` 同一套词法：**必须收汉字**。只认 ASCII 时，中文列名在表达式里
#: **一个都抠不出来** ⇒ `_check_expr_identifiers` 对中文口径整体失效（写错的列名
#: 要到执行时才报错，而不是保存时 400）。别名同样会被当成标识符判 400 —— 这与
#: ASCII 别名（`AS total`）今天的行为一致，⛔ 不是新增限制。
_BARE_RE = re.compile(r"[A-Za-z_一-鿿][A-Za-z0-9_$一-鿿]*")
_QUOTED_RE = re.compile(r"`([^`]+)`|\"([^\"]+)\"")
#: 单引号字符串字面量（`''` 是转义的单引号）
_STR_LIT_RE = re.compile(r"'(?:[^']|'')*'")

#: 指标服务调用计数（v1 的「计费口径」= 审计 + 这个计数，见模块 docstring）
try:  # pragma: no cover —— 依赖缺失降级 no-op
    from prometheus_client import Counter

    _METRIC_CALLS = Counter(
        "metrics_query_total", "指标服务调用次数", ["tenant_id", "status"])
except Exception:  # pragma: no cover
    _METRIC_CALLS = None


#: 一次调用算「成功」的结果码。其余（not_found / blocked / error）都算失败 ——
#: 管理页要看的正是「这把 key 在报错」，不是「它打了几次」。
_OK_STATUSES = ("ok", "list", "cache_hit")


def _count(tenant_id: str, status: str, request: Request) -> None:
    """两处记账，受众不同（⛔ 别只留一处）：

    * Prometheus `metrics_query_total{tenant,status}` —— 大盘按**租户 × 结果**看总量；
    * `api_key_usage` 按 **key × 天** —— 管理页每行「近 7 天调用 / 失败」。

    🔴 只有**带 API Key 的调用**才落表：JWT 调用没有 key id，无法归因到某一行；
    它们的用量看审计（每成功一次落一条「指标查询」）。
    """
    if _METRIC_CALLS is not None:
        try:
            _METRIC_CALLS.labels(tenant_id=tenant_id, status=status).inc()
        except Exception:  # pragma: no cover
            pass
    key_id = request.scope.get("api_key_id") or ""
    if key_id:
        from ..auth.api_key_store import get_api_key_store

        get_api_key_store().record_usage(key_id, ok=status in _OK_STATUSES)


class TimeRange(BaseModel):
    field: str = Field(min_length=1, max_length=64)
    start: str = Field(min_length=1, max_length=32)
    end: str = Field(min_length=1, max_length=32)


class MetricQueryRequest(BaseModel):
    metric: str = Field(min_length=1, max_length=128)
    dimensions: list[str] = Field(default_factory=list)
    filters: dict[str, list] = Field(default_factory=dict)
    time_range: TimeRange | None = None
    limit: int = DEFAULT_LIMIT
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None


#: SQL 型指标正文的长度上限。⛔ 不是安全边界（AST 判据才是），只是不接一兆的请求体。
MAX_SQL_LEN = 8_000


class SqlPreviewRequest(BaseModel):
    """「试跑一次」——**还没保存**的 SQL 型指标。

    存在的理由：SQL 型指标保存时只判形状（不判表是否存在、也不执行），
    「表名拼错 / 列不存在 / 被成本闸拦下」要等定时报告跑起来才发现，而那时没人看着。
    ⛔ **它不是第二条执行路径**：合规判定走 `build_metric_sql`，执行走 `_run_readonly`，
    与 `/metrics/query` 是同一份代码。
    """

    sql_text: str = Field(default="", max_length=MAX_SQL_LEN)
    # 时间窗口**只收两端**：SQL 型指标的时间列写在语句里，`TimeRange.field` 对它是空概念
    # （真取数那边仍走 `TimeRange`，因为表型指标要用 field 拼 BETWEEN）。
    start: str = Field(default="", max_length=32)
    end: str = Field(default="", max_length=32)
    limit: int = 50
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None


class SqlSuggestRequest(BaseModel):
    """「把这条 SQL 存成指标」——**还没保存**，先问一句它能不能按期跑。

    数据源只用来取方言（解析用），取不到就按默认方言解析：这是给建议，不是执行。
    """

    sql_text: str = Field(default="", max_length=MAX_SQL_LEN)
    datasource_id: str | None = None
    db_name: str | None = None
    db_names: list[str] | None = None


# ---------------------------------------------------------------- SQL 生成


def _ident(name: str, what: str) -> str:
    if not _IDENT_RE.match(name or ""):
        raise HTTPException(status_code=400,
                            detail=f"{what} 不是合法的标识符: {name!r}")
    return name


def _literal(value) -> str:
    """把过滤值转成 SQL 字面量。🔴 只接受标量；反斜杠与控制字符直接拒。"""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail="过滤值只支持字符串或数字")
    if any(ord(c) < 32 for c in value) or "\\" in value:
        raise HTTPException(status_code=400, detail="过滤值含控制字符或反斜杠，已拒绝")
    return "'" + value.replace("'", "''") + "'"


def _date_literal(raw: str, what: str) -> str:
    text = (raw or "").strip()
    for parser in (date.fromisoformat, datetime.fromisoformat):
        try:
            parsed = parser(text.replace("Z", "+00:00"))
            return "'" + (parsed.date() if isinstance(parsed, datetime) else parsed).isoformat() + "'"
        except ValueError:
            continue
    raise HTTPException(status_code=400, detail=f"{what} 必须是 YYYY-MM-DD 或 ISO 时间: {raw!r}")


def _columns_of(table: str, tables) -> dict[str, str]:
    """候选表 → `{小写列名: 真实列名}`；表不在 schema 里 ⇒ 404（不可见与不存在同一个口径）。"""
    wanted = table.lower()
    for t in tables:
        # 🔴 只按**名字**或 `库.表` 全名匹配。⛔ 别写成「集合里包含 wanted」——
        # 那样集合必然包含它自己，任何表都能命中，白名单整条失效。
        if t.name.lower() == wanted or t.qualified_name.lower() == wanted:
            return {c["name"].lower(): c["name"] for c in (t.columns or [])}
    raise HTTPException(status_code=404, detail=f"指标默认表不在数据源里: {table}")


def _check_expr_identifiers(expr: str, columns: dict[str, str], table: str = "") -> None:
    # 🔴 先摘掉单引号字面量：`CASE WHEN status = 'paid'` 里的 `paid` 不是标识符，
    # 不摘就会把写法正常的口径判成越界。
    bare = _STR_LIT_RE.sub("''", expr)
    idents = {m.group(0).lower() for m in _BARE_RE.finditer(bare)}
    for m in _QUOTED_RE.finditer(bare):
        raw = (m.group(1) or m.group(2) or "").strip().lower()
        if raw:
            idents.add(raw.rpartition(".")[2])
    unknown = sorted(i for i in idents if i not in _EXPR_ALLOWED and i not in columns)
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"指标表达式引用了表 {table or '?'} 之外的标识符: "
                   f"{', '.join(unknown)}（v1 只支持单表口径）")


#: 🆕 维度的时间粒度：`列@粒度` 时按该粒度分桶（`report/` 的趋势、高发时段都靠它）。
#:
#: 🔴 **封闭集合**，理由与 `_EXPR_ALLOWED` 同源：如果让调用方自己写
#: `DATE_FORMAT(col, '%Y-%m-%d %H:%i')`，表达式白名单、`_literal` 的转义面、
#: sqlglot 的成本闸门**三条同时失效**。这里只认下面四个字符串。
#: 键 → (输出列名, SQL 模板)；`hour4` 是 CASE 分桶，单独处理。
_DIM_GRANULARITIES: dict[str, tuple[str, str]] = {
    "day": ("日期", "DATE_FORMAT({c}, '%Y-%m-%d')"),
    "week": ("周", "DATE_FORMAT({c}, '%x-%v')"),
    "month": ("月份", "DATE_FORMAT({c}, '%Y-%m')"),
}

#: 本文件只实现 `DIM_GRANULARITIES` 里的**时间**几档（`hour4` 是 CASE，见上）。
#: 导入期对一次账：两处取值域漂了就得在这里炸，⛔ 不能等到某天报告缺数据。
assert set(_DIM_GRANULARITIES) | {"hour4"} == set(DIM_GRANULARITIES), (  # noqa: S101
    f"维度粒度取值域漂了：{sorted(_DIM_GRANULARITIES)} vs {DIM_GRANULARITIES}")

#: `hour4` 的四个时段（左闭右开）。⛔ 别改成"随时可配" —— 这是报告上的一句话，
#: 改了要和模板里的描述一起改。
_HOUR4_CASE = (
    "CASE WHEN HOUR({c}) < 6 THEN '00-05时' WHEN HOUR({c}) < 12 THEN '06-11时' "
    "WHEN HOUR({c}) < 18 THEN '12-17时' ELSE '18-23时' END"
)


def _dimension(raw: str, col, table: str) -> tuple[str, str]:
    """维度 → `(SELECT 里的部分, GROUP BY 里的部分)`。

    ⚠️ 普通列返回的 SELECT 部分**就是列名本身**（逐字节等于旧行为 —— 现有用例
    钉着 `SELECT region, SUM(...)`）。带 `@粒度` 才渲染成表达式 + 中文别名。
    """
    text = (raw or "").strip()
    base, sep, gran = text.partition("@")
    c = col(base, "维度")
    if not sep:
        return c, c
    g = gran.strip().lower()
    if g == "hour4":
        case = _HOUR4_CASE.format(c=c)
        return f"{case} AS 时段", case
    spec = _DIM_GRANULARITIES.get(g)
    if spec is None:
        raise HTTPException(
            status_code=400,
            detail=(f"维度粒度只支持 {'/'.join(_DIM_GRANULARITIES)}/hour4：{raw!r}"
                    f"（表 {table}）"),
        )
    alias, tmpl = spec
    expr = tmpl.format(c=c)
    return f"{expr} AS {alias}", expr


def _source_kind(metric) -> str:
    """口径类型。🔴 缺键 / NULL / 空串 / 大小写不一 一律读成 `"table"`（存量行逐字节不变）。"""
    return (str(getattr(metric, "source_kind", "") or "").strip().lower() or "table")


def _sql_metric_sql(metric, req: MetricQueryRequest, tables, dialect: str = "") -> str:
    """SQL 型指标：直接交用户写的那条只读 SELECT（可 JOIN / 子查询 / CTE）。

    与表型指标的差别，逐条说清（每一条都是"静默出错"的形状）：

    * **维度 / 过滤不外挂**：分组与条件本来就写在 SQL 里。请求带了就 **400**，
      ⛔ 不静默忽略 —— 否则界面上的"按地区分组"是个摆设，而结果看着完全正常。
    * **时间窗口只能走占位符**：`{{start}}` / `{{end}}`。带了窗口却没有占位符 ⇒ 400
      （月度报告会连发十二期同一批数字）；有占位符却没窗口 ⇒ 400。
    * **表名逐张对照数据源**：查的是执行时那份目录（`tables`），不在里面的表直接拒。
    """
    from ..semantic import sql_metric as SM

    raw = (getattr(metric, "sql_text", "") or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="这个 SQL 型指标还没有写 SQL")
    if req.dimensions:
        raise HTTPException(
            status_code=400,
            detail="SQL 型指标不支持外挂维度：分组请写在 SQL 里（这里给的分组不会生效）")
    if req.filters:
        raise HTTPException(
            status_code=400,
            detail="SQL 型指标不支持外挂过滤：条件请写在 SQL 里（这里给的过滤不会生效）")

    try:
        SM.validate(raw, tables, dialect=dialect)
        tr = req.time_range
        return SM.render(
            raw,
            start=(tr.start if tr else ""), end=(tr.end if tr else ""),
            limit=max(1, min(int(req.limit or DEFAULT_LIMIT), MAX_LIMIT)),
            dialect=dialect,
        )
    except SM.SqlMetricError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


def build_metric_sql(metric, req: MetricQueryRequest, tables, dialect: str = "") -> str:
    """从 `Metric` 生成只读 SQL。所有标识符先过白名单，值先转义。

    两种口径（`source_kind`）：`"table"`（缺省）= 单表聚合；`"sql"` = 整条 SELECT。
    """
    if _source_kind(metric) == "sql":
        return _sql_metric_sql(metric, req, tables, dialect)

    table = (metric.default_table or "").strip()
    if not table:
        raise HTTPException(status_code=400, detail="该指标未配置默认表（default_table）")
    if any(ch in table for ch in ";'\"`\\") or not all(
            _IDENT_RE.match(p) for p in table.split(".")):
        raise HTTPException(status_code=400, detail=f"默认表名不合法: {table!r}")

    expr = (metric.expr or "").strip()
    if not expr:
        raise HTTPException(status_code=400, detail="该指标未配置口径表达式（expr）")
    if any(tok in _STR_LIT_RE.sub("", expr) for tok in (";", "--", "/*", "#")):
        raise HTTPException(status_code=400, detail="指标表达式含语句分隔符或注释")

    columns = _columns_of(table, tables)
    _check_expr_identifiers(expr, columns, table)

    def col(name: str, what: str) -> str:
        key = (name or "").strip().lower()
        if key not in columns:
            raise HTTPException(status_code=400,
                                detail=f"{what} 不在表 {table} 的列里: {name!r}")
        return _ident(columns[key], what)

    dims: list[tuple[str, str]] = [_dimension(d, col, table)
                                   for d in (req.dimensions or [])]
    select = ", ".join([sel for sel, _ in dims] + [f"{expr} AS {VALUE_ALIAS}"])

    wheres: list[str] = []
    if (metric.default_filter or "").strip():
        wheres.append(f"({metric.default_filter.strip()})")
    for key, values in (req.filters or {}).items():
        c = col(key, "过滤列")
        if not isinstance(values, list) or not values:
            raise HTTPException(status_code=400, detail=f"过滤条件 {key} 必须是数组")
        wheres.append(f"{c} IN ({', '.join(_literal(v) for v in values)})")
    if req.time_range:
        f = col(req.time_range.field, "时间列")
        wheres.append(f"{f} BETWEEN {_date_literal(req.time_range.start, 'start')} "
                      f"AND {_date_literal(req.time_range.end, 'end')}")

    limit = max(1, min(int(req.limit or DEFAULT_LIMIT), MAX_LIMIT))
    sql = f"SELECT {select} FROM {table}"
    if wheres:
        sql += " WHERE " + " AND ".join(wheres)
    if dims:
        sql += " GROUP BY " + ", ".join(group for _, group in dims)
    return f"{sql} LIMIT {limit}"


# ---------------------------------------------------------------- 端点

#: 列表契约**允许**出现的字段。⛔ 不含 `expr` / `default_filter`：
#: 调用方该知道「有哪些指标、口径是什么人话」，而不是拿到一段能自己执行/改写的 SQL。
#: 要数请调 `POST /metrics/query` —— 否则四条红线里的第 1 条（不新开执行路径）名存实亡。
_LIST_FIELDS = ("id", "name", "aliases", "format", "target", "category",
                "definition", "owner", "version", "default_table", "published",
                # 口径类型要下发（界面据此显示"SQL 口径"、绑定页据此决定能不能挂维度）；
                # ⛔ `sql_text` **不下发**，理由同 `expr` / `default_filter`：要执行请调
                # `POST /metrics/query`，否则"不新开执行路径"那条红线名存实亡。
                "source_kind")


def _metric_brief(metric) -> dict:
    return {k: getattr(metric, k, "") for k in _LIST_FIELDS}


def _metric_expr_text(metric) -> str:
    """指标会进提示词/执行的那部分文本（列级权限要扫的就是它）。"""
    if _source_kind(metric) == "sql":
        return str(getattr(metric, "sql_text", "") or "")
    return f"{getattr(metric, 'expr', '') or ''} {getattr(metric, 'default_filter', '') or ''}"


def _metric_columns_visible(metric, *, tenant_id: str, role: str,
                            datasource_id: str = "", db_name: str = "") -> bool:
    """列级权限：指标依赖隐藏列 ⇒ 与「指标不存在」同口径。"""
    from ..utils.column_acl import text_allowed

    return text_allowed(
        tenant_id, role=role, text=_metric_expr_text(metric),
        datasource_id=datasource_id or "", db_name=db_name or "",
        # SQL 型指标跨表 ⇒ **不给表名**：`text_allowed` 在无表名时按"同名列并集"取严
        # （见 `column_acl.text_allowed` 的注释）。代价是可能误拒同名但可见的列 —— 宁可
        # 多拒，也不给一条跨表 SQL 开后门。
        table=("" if _source_kind(metric) == "sql"
               else (getattr(metric, "default_table", "") or "").strip()),
    )


@router.get("", dependencies=_GATE)
async def list_metrics(request: Request, q: str = "", category: str = ""):
    """列出**当前角色可见**的指标（机器读契约，SDK / 集成方发现用）。

    🔴 可见性在服务端逐条判（`Metric.visible_to`）：不可见 = **不出现**，
    ⛔ 不是 403 —— 列表里逐个报错等于把「还有哪些指标存在」泄露出去，
    与查询端点「不可见和不存在共用 404」是同一个口径。

    `q` 在 `id / name / aliases` 上做大小写不敏感子串匹配；`category` 精确匹配。
    排序固定为 `(category, name, id)` —— 调用方不该依赖服务端的字典序，
    但也不能每次顺序都不一样。
    """
    require_permission(request, "query")
    require_api_scope(request, "metrics:read")
    tenant_id = get_tenant(request)
    role = request.scope.get("role", "viewer")

    from ..semantic.store import SemanticStore

    store = SemanticStore(tenant_id)
    store.ensure_loaded()

    needle = (q or "").strip().lower()
    wanted_cat = (category or "").strip()
    out: list[dict] = []
    for metric in store.metrics:
        if not metric.visible_to(role):
            continue
        # 列级权限：依赖隐藏列的指标在清单里也不出现（否则列表有、点开 404）
        if not _metric_columns_visible(metric, tenant_id=tenant_id, role=role):
            continue
        if wanted_cat and (metric.category or "").strip() != wanted_cat:
            continue
        if needle:
            hay = " ".join((metric.id or "", metric.name or "", metric.aliases or ""))
            if needle not in hay.lower():
                continue
        out.append(_metric_brief(metric))
    out.sort(key=lambda d: (d.get("category") or "", d.get("name") or "", d.get("id") or ""))

    _count(tenant_id, "list", request)
    return {"metrics": out, "count": len(out)}


async def _run_readonly(sql: str, *, tenant_id: str, username: str, role: str,
                        request: Request, datasource_id: str = "",
                        db_name: str = "", db_names: list[str] | None = None) -> dict:
    """执行一条只读 SQL 的**唯一**实现：RLS 注入 → 执行器 → 出口脱敏。

    🔴 指标取数（`POST /metrics/query`）与「试跑一次」（`POST /metrics/sql/preview`）
    **共用这一份**。预览另写一条实现的必然结局是分叉：预览说"能跑"、真取数被只读校验
    或成本闸拦下（或反过来）—— 而用户只会在报告发出去之后才发现。

    返回的 `executed` 是**承重键**：为 False 时下游必须如实回 `error` / `cost_guard`，
    ⛔ 不能把"没跑"写成"跑了 0 行"。
    """
    # ---- 行级权限：与 `pipeline.py` 同一道接缝（执行前注入，拒绝在留痕之前）----
    _rls = apply_rls(
        sql=sql, tenant_id=tenant_id, username=username, role=role,
        datasource_id=datasource_id or "", db_name=db_name or "",
        audit_ip=request.client.host if request.client else "",
    )
    if _rls.blocked:
        _count(tenant_id, "blocked", request)
        raise HTTPException(status_code=403, detail=_rls.blocked)
    exec_sql = _rls.sql if _rls.applied else sql

    # 执行器内部完成：AST 只读校验 + **成本防护** + 行数上限
    executor = get_executor(tenant_id, datasource_id, db_name, db_names)
    # 成本闸判形状用**注入前**的 SQL（注入版自带 RLS 谓词 ⇒ `is_filtered` 恒 True）
    result = await executor.execute_async(exec_sql, guard_sql=sql)

    out = {
        "sql": exec_sql,
        "rls_applied": _rls.applied, "rls_rules": _rls.rule_details,
        # 审计文案用的是规则 **id**（不是 details）。带下划线前缀 = 内部字段，
        # 调用方拼完文案后 `pop` 掉，⛔ 别让它混进对外 payload（形状被用例钉着）。
        "_rls_rule_ids": _rls.rule_ids,
    }
    if not result.success:
        return {
            **out, "executed": False,
            "error": result.error, "cost_guard": result.cost_guard or None,
            "columns": [], "rows": [], "row_count": 0, "truncated": False,
            "masked_columns": [], "masked_rows": 0,
        }

    columns = list(result.columns)
    rows = _clean_execute_rows(result)
    masked_columns: list[str] = []
    masked_rows = 0
    if rows:
        # 出口脱敏：显式规则 + 分级展示闸门（批 1-3），与 NL2SQL 出口同一份引擎
        try:
            rows, report = get_masker(tenant_id).apply_with_report(
                columns, rows, role_level=get_role_level(role))
            masked_columns, masked_rows = report.masked_columns, report.masked_rows
        except Exception as e:  # noqa: BLE001 脱敏失败不阻断数据服务，但必须留痕
            logger.warning("指标服务出口脱敏失败: %s: %s", type(e).__name__, e)

    return {
        **out, "executed": True,
        "columns": columns, "rows": rows,
        "row_count": result.row_count, "truncated": result.truncated,
        "masked_columns": masked_columns, "masked_rows": masked_rows,
    }


@router.post("/query", dependencies=_GATE)
async def query_metric(req: MetricQueryRequest, request: Request):
    """按指标取数。返回列 / 行 / 口径 SQL / 行级权限与脱敏命中摘要。"""
    username = require_permission(request, "query")
    require_api_scope(request, "metrics:read")
    tenant_id = get_tenant(request)
    role = request.scope.get("role", "viewer")

    from ..semantic.store import SemanticStore

    store = SemanticStore(tenant_id)
    store.ensure_loaded()
    key = (req.metric or "").strip().lower()
    metric = next((m for m in store.metrics
                   if m.id == req.metric or (m.name or "").strip().lower() == key), None)
    # 🔴 不可见与不存在回同一个 404：403 等于告诉对方「这个指标存在」。
    # 列级权限同理：依赖隐藏列的指标，对该角色就是「不存在」。
    if metric is None or not metric.visible_to(role) or not _metric_columns_visible(
            metric, tenant_id=tenant_id, role=role,
            datasource_id=req.datasource_id or "", db_name=req.db_name or ""):
        _count(tenant_id, "not_found", request)
        raise HTTPException(status_code=404, detail="指标不存在或当前角色不可见")

    # 🆕 taxonomy 虚拟维度：先按 case_type 取数，再按已批准映射 roll-up。
    from ..utils.taxonomy_metric import (
        LEVELS, aggregate, fingerprint, mapping, split_dimensions,
    )

    tax_level, tax_dim = split_dimensions(req.dimensions)
    tax_dims = [d for d in (req.dimensions or []) if d in LEVELS]
    if tax_dims and len(req.dimensions) != 1:
        raise HTTPException(status_code=400,
                            detail="taxonomy 维度只能单独使用（不能和其他维度混排）")
    tax_map: dict[str, str] = {}
    tax_fp = ""
    sql_req = req
    if tax_level:
        if _source_kind(metric) == "sql":
            raise HTTPException(status_code=400,
                                detail="SQL 型指标不支持 taxonomy 维度")
        expr_low = (metric.expr or "").lower()
        if "avg(" in expr_low or "/" in expr_low:
            raise HTTPException(
                status_code=400,
                detail="taxonomy roll-up 只支持可加指标（COUNT/SUM），不支持均值/比率")
        sql_req = req.model_copy(update={"dimensions": ["case_type"]})
        tax_map = mapping(tenant_id, req.datasource_id or "")
        tax_fp = fingerprint(tax_map)

    connector = get_connector(tenant_id, req.datasource_id, req.db_name, req.db_names)
    tables = connector.get_all_tables_info()
    # 方言只影响 SQL 型指标的解析/校验（表型指标手拼 SQL，不需要它）。
    # ⇒ **只在真用得上时问连接器**：表型路径不该因为连接器少个方言方法就 500。
    sql = build_metric_sql(
        metric, sql_req, tables,
        dialect=(connector._get_dialect_name() if _source_kind(metric) == "sql" else ""))

    # ---- 结果缓存：键含「谁在问 + 取什么 + 四份策略指纹」（见 `metric_result_cache`）----
    # 🔴 位置在 SQL 生成**之后**、RLS 注入**之前**：`sql` 本身是最精确的"取什么"，
    #    而"注入什么"由策略指纹表达。⛔ 别把它挪到 `build_metric_sql` 之前 —— 那时还没有 sql。
    cache_key = metric_result_cache.make_key(
        tenant_id=tenant_id, username=username, role=role,
        datasource_id=req.datasource_id or "", db_name=req.db_name or "",
        db_names=req.db_names, sql=sql,
        extra=(f"taxonomy:{tax_dim}:{tax_fp}" if tax_level else ""),
    )
    cached = metric_result_cache.get(cache_key)
    if cached is not None:
        # 缓存命中**照样**留痕与记账（少掉一次执行，不少掉一条"谁问了什么"）
        detail = (f"指标取数（缓存命中）: {metric.name}｜{(cached.get('sql') or sql)[:120]}"
                  f"｜rows={cached.get('row_count')}")
        audit_action(request, "指标查询", detail)
        _count(tenant_id, "cache_hit", request)
        return {**cached, "cached": True}

    # ---- 执行：RLS 注入 → 只读执行 → 出口脱敏（与「试跑一次」共用同一份实现）----
    out = await _run_readonly(
        sql, tenant_id=tenant_id, username=username, role=role, request=request,
        datasource_id=req.datasource_id or "", db_name=req.db_name or "",
        db_names=req.db_names,
    )
    rule_ids = out.pop("_rls_rule_ids", [])
    if not out["executed"]:
        _count(tenant_id, "error", request)
        # 成本防护拦下不是「数据库坏了」：判定摘要如实回给调用方（与 `_audit_detail` 同口径）
        return {"metric": metric.name, **out, "cached": False}

    if tax_level:
        columns, rows, tax_info = aggregate(
            out.get("columns") or [], out.get("rows") or [],
            level=tax_level, table=tax_map, dim_name=tax_dim)
        out["columns"] = columns
        out["rows"] = rows
        out["row_count"] = len(rows)
        out["taxonomy_rollup"] = tax_info

    detail = f"指标取数: {metric.name}｜{out['sql'][:120]}｜rows={out['row_count']}"
    if out["rls_applied"]:
        detail += f"｜行级权限规则 {rule_ids}"
    if out["masked_columns"]:
        detail += f"｜脱敏列 {out['masked_columns']}"
    audit_action(request, "指标查询", detail)
    _count(tenant_id, "ok", request)

    payload = {"metric": metric.name, **out}
    # ⚠️ 存的是**脱敏后**的行（键里有角色与四份策略指纹 ⇒ 不会跨角色复用）；
    # ⛔ 别改成存原始行再"命中时脱敏"：那样命中路径就多了一道必须记得走的工序。
    metric_result_cache.put(cache_key, payload)
    return {**payload, "cached": False}


@router.post("/sql/preview", dependencies=_GATE)
async def preview_sql_metric(req: SqlPreviewRequest, request: Request):
    """「试跑一次」：把**还没保存**的 SQL 型指标跑一遍，回样例数据。

    权限口径 = 写指标的权限（`semantic`），不是读权限：这条端点存在的意义是
    **作者在保存前**发现「表名拼错 / 列不存在 / 被成本闸拦下」。谁能写 SQL 指标，
    谁本来就能"存下来再 `/metrics/query`"，所以它没有多给出任何能力面。

    ⛔ **不是第二条执行路径**：合规判定走 `build_metric_sql`（与保存后取数同一份），
    执行走 `_run_readonly`（RLS + 成本闸 + 行数上限 + 出口脱敏）。
    ⚠️ 与真取数的一处**有意差别**：⛔ 不写结果缓存（未保存的 SQL 没有稳定身份，
    缓存键含 SQL 本身就够、但缓存条目会越攒越多，且"试跑"本来就该看到当下真实结果）。
    """
    username = require_permission(request, "semantic")
    tenant_id = get_tenant(request)
    role = request.scope.get("role", "viewer")

    if bool(req.start) != bool(req.end):
        raise HTTPException(status_code=400, detail="试跑的时间窗口要嘛两端都给，要嘛都不给")
    connector = get_connector(tenant_id, req.datasource_id, req.db_name, req.db_names)
    tables = connector.get_all_tables_info()
    # 未保存的指标 = 一个自带 `sql_text` 的临时对象 —— 交给**同一个** `build_metric_sql`，
    # 而不是在这里另写一份"预览用"的校验（两份必然分叉）。
    metric = SimpleNamespace(
        source_kind="sql", sql_text=req.sql_text, name="（未保存）",
        expr="", default_table="", default_filter="",
    )
    query = MetricQueryRequest(
        metric="preview", limit=req.limit,
        # `field` 对 SQL 型指标无意义（时间列写在语句里），只借它承载两端日期。
        time_range=(TimeRange(field="window", start=req.start, end=req.end)
                    if req.start else None),
        datasource_id=req.datasource_id, db_name=req.db_name, db_names=req.db_names,
    )
    sql = build_metric_sql(metric, query, tables, dialect=connector._get_dialect_name())

    out = await _run_readonly(
        sql, tenant_id=tenant_id, username=username, role=role, request=request,
        datasource_id=req.datasource_id or "", db_name=req.db_name or "",
        db_names=req.db_names,
    )
    out.pop("_rls_rule_ids", None)
    audit_action(request, "指标试跑",
                 f"SQL 型指标试跑｜{out['sql'][:120]}｜rows={out.get('row_count', 0)}")
    # ⛔ 不调 `_count`：`api_key_usage` 只有「成功/失败」两档，试跑不是一次"指标取数"，
    # 给它编第三个桶只会让管理页的「近 7 天调用 / 失败」失真。
    return {"metric": metric.name, **out}


@router.post("/sql/suggest", dependencies=_GATE)
async def suggest_sql_metric(req: SqlSuggestRequest, request: Request):
    """「把问答里这条 SQL 存成指标」—— 先看它**能不能按期跑**。

    动机：NL2SQL 生成的 SQL 通常把时间范围写死成字面量。原样存成指标**不会报错**，
    但定期报告每期都会取同一段（`render()` 里那条 400 挡的正是这个形状）。
    所以存之前把"能不能换成 `{{start}}` / `{{end}}`"摆到用户眼前，由他确认。

    ⛔ **不执行、不查表、不写库**：纯 AST 分析，返回的只是建议（`rewritten` 为空
    就是"不建议自动改"，原因在 `notes` 里）。要真数据请调 `/sql/preview`。
    权限与 `/sql/preview` 同一档（`semantic` = 写指标）：能存指标的人才需要这句建议。
    """
    from ..semantic import sql_metric as SM

    require_permission(request, "semantic")
    tenant_id = get_tenant(request)
    dialect = ""
    try:
        # 只借方言：PG 的 `::date` / `ILIKE` 按 mysql 解析会直接失败，从而**白丢建议**。
        connector = get_connector(tenant_id, req.datasource_id, req.db_name, req.db_names)
        dialect = connector._get_dialect_name() or ""
    except Exception:  # noqa: BLE001 - 拿不到方言不影响给建议，按默认解析
        dialect = ""
    try:
        out = SM.suggest_tokens(req.sql_text, dialect=dialect or "mysql")
    except SM.SqlMetricError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    # `out["sql"]` 是**剥过注释/结尾分号**的那份 —— 弹窗照它显示、保存也照它存。
    return {"dialect": dialect or "mysql", **out}
