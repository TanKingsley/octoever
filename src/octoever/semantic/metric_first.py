"""指标优先（A2/A3）—— 命中单个指标、且问法能被执行器表达时，直接用口径生成 SQL。

## 它解决什么

`semantic/resolver.py` 早就把口径表达式注入了提示词，但模型看到 `sum(case when ...)`
仍然**自己拼一遍** —— 同一个指标两次问，SQL 可以长得不一样（维度/过滤条件漂移）。
本模块把「命中指标」从"给模型一段参考文本"变成"由服务端按口径生成那一条 SQL"。

## 🔴 这里**不重新实现**口径 ⇒ SQL 的规则

`build_metric_sql`（`api/routes_metrics.py`）是全仓唯一一份「Metric ⇒ SQL」：
表/列白名单、表达式标识符校验、字面量转义、单表限制都在里面。
本模块只判断**能不能走**、并在不能走时**如实带回原因**。
⛔ 别在这里另拼一条 SELECT —— 那就是第二个真相源，两条口径迟早分叉。

## 判据（全部成立才走，任一不成立 ⇒ 回落三路候选，原因进 `reason`）

1. 只命中 **1** 个指标（命中多个 ⇒ 不替模型选，选错比不选更糟）；
2. 没有**表达不了**的意图：排名/对比/占比/趋势/明细…（执行器没有 ORDER BY，
   不会做占比，也不会按时间粒度截断）；
3. **时间**：问句有时间表达时，指标必须声明了 `time_column`，且问句能解析出
   **确定的闭区间**（`utils/time_resolver.parse_range`）；否则回落
   —— 硬猜列名或猜区间等于**静默算错**；
4. **分组**：问句有「按/各/每…」意图时，必须有 `group_columns` 里某列的**列名逐字**
   出现在问句中；否则回落（⛔ 不猜"区"就是 `district` 列）；
5. `build_metric_sql` 成功（默认表在当前数据源里、表达式与各列都落在
   该表**已按角色裁过**的列上）。

⚠️ **宁可多回落**：误判成"能走"会产出一条**确定但错误**的 SQL；
误判成"不能走"只是回到今天的行为。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 可以表达的分组意图（执行器有 `dimensions` / `GROUP BY`）。
_GROUP_HINTS: tuple[str, ...] = ("按", "各", "每", "分别", "分组", "分布")

#: **表达不了**的意图。⛔ 别为了少回落而删词 ——
#: 每个词对应一类执行器 v1 做不到的问法（排序/对比/占比/趋势/明细）。
_UNSUPPORTED_HINTS: tuple[str, ...] = (
    "占比", "比例", "趋势", "走势", "变化",
    "排名", "排行", "排序", "最高", "最低", "最大", "最小", "最多", "最少",
    "对比", "比较", "同比", "环比", "差异", "区别", "相差",
    "列出", "明细", "清单", "哪些", "哪个", "哪几",
)


def _strong_match(question: str, metric) -> str:
    """问句里**逐字**出现指标名或别名 ⇒ 返回命中的那个词，否则空串。

    🔴 `resolver` 的匹配是给**提示词**用的，宽得多：它会自动生成 2~4 字前缀变体
    （`涉案受害人数量` → `涉案`/`涉案受`…）再做分词/模糊重叠。拿它当「指标优先」的
    依据出过一次真事：问「男性和女性受害者的平均年龄有差异吗」，被 `涉案…` 的
    2 字前缀捞成一个 COUNT 指标，于是**不调模型**直接吐
    `SELECT COUNT(*) AS metric_value FROM case_info`，用户拿到的是「确定但错误」。

    指标优先的代价不对称：多回落一条只是回到原行为，误判一次就是静默算错。
    所以这里只认**名字/别名整词**（长度 ≥2），⛔ 别改成模糊匹配、也别复用
    `resolver._get_keywords`（那会把前缀变体又带回来）。
    """
    q = (question or "").lower()
    cands = [getattr(metric, "name", "") or ""]
    cands += [a.strip() for a in (getattr(metric, "aliases", "") or "").split(",")]
    for c in cands:
        c = c.strip().lower()
        if len(c) >= 2 and c in q:
            return c
    return ""
#: `前 10` / `top 5` 这类「要几条」的问法同样是排序意图。
_RANK_RE = re.compile(r"(前|后)\s*\d|top\s*\d", re.I)


@dataclass(frozen=True)
class MetricFirstPlan:
    """一次「能否走指标优先」的判定结果。

    `sql` 为空 ⇒ **本次不走**，`reason` 写明为什么（要进日志/评估，
    ⛔ 不许吞成一句话都不留 —— 否则「为什么没用上指标」永远查不出来）。
    """

    sql: str = ""
    metric_id: str = ""
    metric_name: str = ""
    reason: str = ""
    dimensions: tuple[str, ...] = ()
    time_range: tuple[str, str] | None = None

    @property
    def used(self) -> bool:
        return bool(self.sql)


def plan_metric_query(question: str, matched_metrics, tables, *,
                      has_time: bool = False,
                      time_range: tuple[str, str] | None = None,
                      limit: int | None = None,
                      original_question: str = "",
                      dialect: str = "") -> MetricFirstPlan:
    """判断本次问句能否直接按指标口径取数；不能则返回空 `sql` + 原因。

    Args:
        question: **改写后**的问题（与真正驱动生成的问句同一份）。
        matched_metrics: `ResolveResult.matched_metrics` —— 已过指标级/列级权限。
        tables: 当前数据源**可见**的表结构（`TableInfo` 列表，已按角色裁列）。
            列级权限就是在这里生效的：被裁掉的列 ⇒ `build_metric_sql` 的
            `col()` 校验失败 ⇒ 回落（⛔ 不需要在本模块再判一次 ACL）。
        has_time: 问题里是否有时间表达（`time_resolver.has_time_expression`）。
        time_range: `time_resolver.parse_range` 的确定性区间；`None` = 解析不出。
        limit: 行数上限；`None` ⇒ 执行器默认值。
        dialect: 数据源方言（`connector._get_dialect_name()`）。只有 SQL 型指标用得上 ——
            它的 AST 校验要按真方言解析；给空则按 mysql 解，PG 写法可能被误判 ⇒ 白回落。
        original_question: 用户**原话**（未改写）。给了就要求原话里也能找到指标名 ——
            否则一次上下文改写就足以把指标塞进问句、把真正的问题（平均年龄/性别差异）
            顶掉。⛔ 别为了少回落把它当成可选装饰：指标优先不调模型，错了没人兜底。
    """
    metrics = list(matched_metrics or [])
    if not metrics:
        return MetricFirstPlan(reason="未命中指标")
    if len(metrics) > 1:
        names = "、".join(m.name for m in metrics[:4])
        return MetricFirstPlan(
            metric_id=getattr(metrics[0], "id", ""),
            metric_name=getattr(metrics[0], "name", ""),
            reason=f"命中 {len(metrics)} 个指标（{names}）⇒ 不替模型选")
    metric = metrics[0]
    mid = getattr(metric, "id", "") or ""
    mname = getattr(metric, "name", "") or ""
    q = question or ""

    def _fallback(reason: str) -> MetricFirstPlan:
        return MetricFirstPlan(metric_id=mid, metric_name=mname, reason=reason)

    # 命中证据必须够硬（见 `_strong_match` 的注释）：指标优先不调模型，
    # 靠 2 字前缀/模糊重叠命中的指标一律回落。
    if not _strong_match(q, metric):
        return _fallback("问句里没有逐字出现指标名/别名（命中证据太弱）⇒ 走模型")
    # 上下文改写只是「把追问补成完整问题」，不是「换一个问题」：原话里没有这个指标
    # ⇒ 说明是改写带进来的，⛔ 不能凭它接管（真事见 `_strong_match` 注释）。
    if original_question and original_question.strip() != q.strip():
        if not _strong_match(original_question, metric):
            return _fallback("原问句里没有逐字出现指标名/别名（只在改写后出现）⇒ 走模型")

    unsupported = next((w for w in _UNSUPPORTED_HINTS if w in q), "")
    if not unsupported:
        m = _RANK_RE.search(q)
        unsupported = m.group(0) if m else ""
    if unsupported:
        return _fallback(f"含执行器表达不了的意图（{unsupported}）⇒ 走模型")

    time_col = (getattr(metric, "time_column", "") or "").strip()
    tr = None
    if has_time:
        if not time_col:
            return _fallback("问题含时间表达，但指标未声明时间列（time_column）")
        if not time_range:
            return _fallback("问题含时间表达，但解析不出确定区间（同比/上半年/模糊说法）⇒ 不猜")
        tr = (str(time_range[0]), str(time_range[1]))

    declared = [c.strip() for c in (getattr(metric, "group_columns", None) or [])
                if isinstance(c, str) and c.strip()]
    # 🔴 **列名逐字出现在问句里**才算数：别做同义词/模糊匹配 ——
    # "城区事故起数" 里的「城区」是**取值**，同名列真存在时模糊匹配会把它当分组。
    dims = [c for c in declared if c in q]
    group_hit = next((w for w in _GROUP_HINTS if w in q), "")
    if group_hit and not dims:
        return _fallback(
            f"含分组意图（{group_hit}），但没有声明过的可分组列（group_columns）出现在问句里")
    if dims and not group_hit:
        return _fallback("问句命中了可分组列但看不出分组意图（缺「按/各/每…」）⇒ 不替用户分组")
    # 去重保序：声明里重复写同一列不该让 GROUP BY 出现两次
    dims = list(dict.fromkeys(dims))

    # 延迟 import：`semantic` 包被 api 层广泛引用，模块级 import 会形成环。
    from fastapi import HTTPException

    from ..api.routes_metrics import (
        DEFAULT_LIMIT, MetricQueryRequest, TimeRange, build_metric_sql,
    )

    try:
        sql = build_metric_sql(
            metric,
            MetricQueryRequest(
                metric=mid or "metric",
                dimensions=dims,
                time_range=(TimeRange(field=time_col, start=tr[0], end=tr[1])
                            if tr else None),
                limit=DEFAULT_LIMIT if limit is None else limit,
            ),
            tables,
            dialect=dialect,
        )
    except HTTPException as e:
        # 口径不可执行（没默认表 / 表达式引用了表外标识符 / 表不在数据源里 /
        # 维度或时间列被列级权限裁掉…）
        return _fallback(f"口径不可直接执行：{e.detail}")
    except Exception as e:  # noqa: BLE001 任何异常都不该阻断查询
        return _fallback(f"口径构建异常：{e}")
    if not sql.strip():
        return _fallback("口径生成了空 SQL")

    bits = [f"指标「{mname}」"]
    if dims:
        bits.append("按 " + "、".join(dims))
    if tr:
        bits.append(f"{tr[0]}~{tr[1]}")
    return MetricFirstPlan(sql=sql, metric_id=mid, metric_name=mname,
                          reason="按口径直接生成：" + " · ".join(bits),
                          dimensions=tuple(dims), time_range=tr)
