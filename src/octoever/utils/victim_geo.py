"""大屏「受害人地域分布」的建 SQL / 归并口径（纯函数，⛔ 不碰数据库）。

## 为什么单独一个模块

同一个功能有三处会用到它：大屏端点（本期）、报告里的地图图（下一期）、
导出的 PNG（`chart_render` 在 chromium 里画）。三处各自拼 `CASE WHEN` 的话，
「旧区名怎么归并」「匹配不上的算哪」迟早各说各的 —— 而这类分叉**不报错**，
只会让同一张图在两个屏上数字不一样。

## 🔴 三条口径

1. **区县名单不写死**：从地图包（`utils/map_registry`）取，包里有几个区就分几档。
   写死名单的话，换城市 / 官方改区划就要改代码，而且改漏了地图上会静默空一块。
2. **匹配不上的必须单列**（`unmatched`）。地址是自由文本 ⇒ 总有一批匹配不上；
   把它们丢掉或并进某个区，地图看起来「覆盖全市」是**假的**。
3. **旧区名要归并**，⛔ 不能只认今天的区名：2021 年杭州区划调整过
   （拱墅并入下城、上城并入江干、新设临平/钱塘），存量案件里的地址大量是旧名。
   归并表见 `LEGACY_ALIASES`；**判不了的照旧落 `unmatched`，⛔ 不猜**。

## ⚠️ 已知边界

- 「余杭区」的老地址无法区分今天属于余杭还是临平（区划拆分时没有留下街道信息）
  ⇒ 一律按 `余杭区` 计。要更细只能用 `towns` 面的街道名再判一次，本期不做。
- 金额列可能为 NULL（补录中的案件）⇒ `COALESCE` 成 0 计人数、不计金额。
"""

from __future__ import annotations

import re
from datetime import date, timedelta

#: 区名 / 旧区名的合法形状。名字来自地图包与代码常量，但仍然过一遍闸：
#: 它们是**拼进 SQL 的字符串字面量**，将来若有人改成读配置，这条是唯一的护栏。
_SAFE_NAME = re.compile(r"^[一-龥]{2,8}$")

#: 旧区名 → 今天的区名。**顺序有意义**：越具体的排越前。
#: - 下沙 / 白杨 属钱塘区，但它们的地址常写成「江干区下沙街道」⇒ 必须先于「江干区」判；
#: - 下城区 2021 并入拱墅区；江干区并入上城区。
LEGACY_ALIASES: tuple[tuple[str, str], ...] = (
    ("下沙", "钱塘区"),
    ("白杨", "钱塘区"),
    ("下城区", "拱墅区"),
    ("江干区", "上城区"),
)

#: 业务库里的默认表与列（反诈/公安这套 pilot 库的表结构）。
#: ⚠️ 表或列不存在时不是「0 人」，而是「这块不可用」—— 由端点判成 `disabled`。
DEFAULT_TABLE = "case_victim"
DEFAULT_REGION_COL = "address"       # 常住详细地址（自由文本）
DEFAULT_AMOUNT_COL = "loss_money"    # 本次被骗损失金额
DEFAULT_DELETE_COL = "delete_mark"   # 0 正常 / 1 逻辑删除
DEFAULT_TIME_COL = "report_time"

#: 案件主表的「案发地」口径（研判总览用）。与大屏那张「受害人地域分布」**不是同一列**：
#: 大屏看的是 `case_victim.address`（受害人**常住地址**），这里看的是案发地。
#: ⛔ 两者不能互为替代，也不能拿一边的数字解释另一边。
CASE_TABLE = "case_info"
CASE_REGION_COL = "crime_address"
CASE_AMOUNT_COL = "total_loss_money"
CASE_TIME_COL = "file_time"

#: `source` → 表/列。🔴 **唯一白名单**：端点只认这里的键，⛔ 不接受任意表名/列名 ——
#: `build_sql` 是把表列名**拼进 SQL 字符串**的，自由传参就是注入面。
SOURCES: dict[str, dict[str, str]] = {
    "victim": {"table": DEFAULT_TABLE, "region": DEFAULT_REGION_COL,
               "amount": DEFAULT_AMOUNT_COL, "delete": DEFAULT_DELETE_COL,
               "time": DEFAULT_TIME_COL, "label": "受害人常住地址"},
    "case": {"table": CASE_TABLE, "region": CASE_REGION_COL,
             "amount": CASE_AMOUNT_COL, "delete": DEFAULT_DELETE_COL,
             "time": CASE_TIME_COL, "label": "案发地址"},
}


def district_names(pack: dict | None) -> list[str]:
    """从地图包 payload 取区县名（保序、去重、过滤非法名）。

    ⛔ 不读 `towns`：乡镇面是数据着色层，区县面才是这期的统计粒度。
    """
    if not isinstance(pack, dict):
        return []
    feats = (pack.get("districts") or {}).get("features") or []
    out: list[str] = []
    for f in feats:
        name = ((f or {}).get("properties") or {}).get("name") or ""
        name = str(name).strip()
        if name and name not in out and _SAFE_NAME.match(name):
            out.append(name)
    return out


def _conditions(names: list[str]) -> list[tuple[str, str]]:
    """`[(匹配片段, 目标区名)]`，**按优先级排好**：旧区名在前，区县名在后。"""
    out: list[tuple[str, str]] = []
    for frag, district in LEGACY_ALIASES:
        if district in names and _SAFE_NAME.match(frag):
            out.append((frag, district))
    for n in names:
        out.append((n, n))
    return out


def build_sql(
    names: list[str],
    *,
    days: int = 0,
    table: str = DEFAULT_TABLE,
    region_col: str = DEFAULT_REGION_COL,
    amount_col: str = DEFAULT_AMOUNT_COL,
    delete_col: str = DEFAULT_DELETE_COL,
    time_col: str = DEFAULT_TIME_COL,
    today: date | None = None,
) -> str:
    """一条 `GROUP BY` 的只读 SQL：返回值形如 `(district, victims, amount)`。

    🔴 **必须一条 SQL 出结果**，⛔ 不是"把地址全拉回来再在 Python 里匹配"：
    地址是长字符串，几万行的拉取在 2C4G 的机器上比这条聚合贵一个量级。
    """
    if not names:
        raise ValueError("没有区县名单，无法生成地域分布 SQL")

    whens = " ".join(
        f"WHEN {region_col} LIKE '%{frag}%' THEN '{district}'"
        for frag, district in _conditions(names)
    )
    where = [f"COALESCE({delete_col}, 0) = 0"]
    if days and days > 0:
        cutoff = (today or date.today()) - timedelta(days=int(days))
        where.append(f"{time_col} >= '{cutoff.isoformat()}'")

    case = f"CASE {whens} ELSE '' END"
    return (
        f"SELECT {case} AS district, "
        f"COUNT(*) AS victims, "
        f"COALESCE(SUM({amount_col}), 0) AS amount "
        f"FROM {table} "
        f"WHERE {' AND '.join(where)} "
        f"GROUP BY {case}"
    )


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def summarize(rows: list[list], names: list[str]) -> dict:
    """把 `(district, victims, amount)` 三种行归并成地图能直接吃的形状。

    - `districts`：**名单里的每一个区都出现**，没有数据的是显式 `0`
      （这样地图可以把 0 与「不可用」区分开）；
    - `unmatched`：地址匹配不上（含空地址、旧区名里判不出的）—— **必须单列**；
    - `total`：两者之和，前端拿它对账（`sum(districts)+unmatched` 必须等于它）。
    """
    buckets = {n: {"name": n, "victims": 0, "amount": 0.0} for n in names}
    unmatched = {"victims": 0, "amount": 0.0}
    unknown: list[str] = []

    for row in rows or []:
        if not row:
            continue
        district = (row[0] or "").strip() if isinstance(row[0], str) else ""
        victims = int(_num(row[1]))
        amount = _num(row[2])
        bucket = buckets.get(district)
        if bucket is None:
            # 空串 = 没匹配上；其它名字只可能来自数据本身的问题（理论上不该发生）
            unmatched["victims"] += victims
            unmatched["amount"] += amount
            if district and district not in unknown and len(unknown) < 5:
                unknown.append(district)
            continue
        bucket["victims"] += victims
        bucket["amount"] += amount

    districts = list(buckets.values())
    matched = {
        "victims": sum(d["victims"] for d in districts),
        "amount": sum(d["amount"] for d in districts),
    }
    out = {
        "districts": districts,
        "matched": matched,
        "unmatched": unmatched,
        "total": {"victims": matched["victims"] + unmatched["victims"],
                  "amount": matched["amount"] + unmatched["amount"]},
    }
    if unknown:
        # 🔴 只报名字不消化：这是「名单与数据对不上」的信号，⛔ 别悄悄并进 unmatched 就算完
        out["unknown_districts"] = unknown
    return out


def is_missing_object(error: str) -> bool:
    """执行报错是否属于「表/列不存在」——这类要判成 `disabled`（功能不可用），
    而不是 `error`（出故障了）。两者在屏上是不同的文案：一个是"没这套数据"，
    一个是"取数挂了"，⛔ 不能合并。"""
    e = (error or "").lower()
    return any(s in e for s in (
        "doesn't exist", "does not exist", "no such table", "no such column",
        "unknown column", "unknown table", "1054", "1146",
    ))
