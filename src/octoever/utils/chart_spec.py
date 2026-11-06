"""```` ```chart ```` 围栏 → ECharts option —— **平台取数，模型只给映射**。

## 契约

模型在正文里写一个 ```` ```chart ```` 围栏，内容是**一行 JSON**：

    {"type":"bar","title":"2026 年 8 月立案数","x":"month","series":["cases","closed"],"unit":"件"}

- `type`   —— `bar` / `hbar` / `line` / `area` / `stack` / `stack_pct` / `pie` / `donut` /
  `funnel` / `heatmap` / `waterfall` / `scatter`（白名单，其余一律拒绝）
- `x`      —— 横轴列名，必须**逐字命中**结果集的列
- `group`  —— **仅热力图**：第二个分类列（纵轴）；其余类型这个键被丢弃
- `series` —— 纵轴列名数组（1~4 个），同样必须命中列名

⚠️ **散点图里 `series` 的头两根就是坐标轴**：`series[0]` 是 x、`series[1]` 是 y，
`x` 那一列只作**点的标签**（tooltip / 图注）。这跟柱/线把每根序列都画在共享横轴上
是**同一种数据形状的另一种读法**，所以它只接受恰好 2 根数值序列 —— 多一根就必须
由人决定哪根当大小，⛔ 不猜（`pick_kind` 也永远不会自动挑出散点）。

⚠️ **`stack` / `stack_pct` 用同一份数据但改的是口径表达**：前者把多根序列叠成一摞，
后者把每行换算成**占该行合计的百分比**（轴固定 0~100%，`unit` 不参与）。
百分比堆叠遇到负数直接拒绝：负数没有"占比"这回事。
- `title`  —— 可选，最多 60 字
- `unit`   —— 可选，只当 y 轴名（纯文本，最多 12 字）

🔴 **围栏里没有数据。** `build_option()` 从**同一次 run 里最近一次 `sql_query`** 的
结果集按列名取值 —— 图上的每个点都必须能追溯到一行真实数据。这换来三件事：
模型编不出数字、token 只多几十个字、**跨轮导出时数据够不着就诚实降级**。

## 🔴🔴 绝不 `setOption(json.loads(模型给的))`

模型给的 JSON **只被读取**上面那五个键；option 是**本模块自己拼出来的**。
理由：ECharts 的 `tooltip.formatter` / `label.formatter` / `rich` 会把字符串里的 HTML
交给浏览器。导出侧今天是静态图（无 HTML 执行面），但同一个 option 迟早会被
**对话屏内联渲染**复用 —— 一旦允许透传，数据里的一行文本就是脚本入口。
同一族红线见 `agent/tools.py::_kb_search` 的 `<untrusted_document>`。

## 降级

任何一条不满足 ⇒ `build_option()` 返回 `(None, 一句人话)`，调用方**原样保留围栏源码**。
⛔ 绝不出「空图」「全 0 图」—— 那比没有图更误导人（同 `doc_export` 里
"图注 ⛔ 不得写"已画好"那条）。

## 数值口径

- `bool` **不算数值**（`isinstance(True, int)` 为真 ⇒ 不显式挡会把 `True` 画成 1）
- `None` / 空串 ⇒ 该点**留空**（ECharts 的 null 就是断点，比填 0 诚实）
- 字符串只要能 `float()` 就收（SQLite 会返回数字字符串）；带 `%` / 千分位的**不收**：
  猜它等于改口径
"""

from __future__ import annotations

import json
import re
from typing import Any

#: 图类型白名单。
#: `area` = `line` + `areaStyle`；`hbar` = 柱状图轴对调（横轴是数值、纵轴是类别）；
#: `stack` / `stack_pct` = 多序列叠放 / 换算成每行占比；`donut` = `pie` 的环形体；
#: `scatter` = 两根数值列当坐标；`funnel` = 单序列按行序收窄；`heatmap` = 两个分类列
#: 交叉成格（需要 `group`）；`waterfall` = 单序列逐行增减、末位自动补「合计」；
#: `map` = 按区域名给离线边界包着色（需要 `map` 包键，见 `utils/map_registry.py`）。
#: 🔴 `pick_kind` **不产出**这些新图型（同一份数据的另一种读法，自动挑会静默改语义）。
KINDS = ("bar", "hbar", "line", "area", "stack", "stack_pct", "pie", "donut", "scatter",
         "funnel", "heatmap", "waterfall", "map")

#: 地图包键的形状（城市行政区代码，如杭州 `3301`）。**只校验形状**，
#: "这个包到底装没装"由 `build_option` 调 `map_registry` 判 —— 契约层不读磁盘。
_MAP_KEY_RE = re.compile(r"^\d{4,6}$")


def is_map_key(value: Any) -> bool:
    """地图包键的统一口径（`derive_spec` / 覆盖校验 / 前端同一条形状）。"""
    return bool(_MAP_KEY_RE.match(str(value or "").strip()))

#: 一张图最多几根序列。再多颜色不够分、legend 也排不下。
MAX_SERIES = 4

#: 一张图最多几个点。超过就**截断**（⛔ 不采样：采样出来的图看着完整，其实在骗人）。
#: 截断会在副标题里如实标注。
MAX_POINTS = 200

MAX_TITLE = 60
MAX_UNIT = 12

#: 围栏块：```` ```chart ```` … ```` ``` ````。与 `mermaid_render._MERMAID_RE` 同形，
#: 只认这一种语言标记（其余围栏归 `doc_export` 的普通代码块）。
_SPEC_RE = re.compile(r"^[ \t]*(```+)[ \t]*chart[ \t]*\n(.*?)^[ \t]*\1[ \t]*$", re.S | re.M)

#: 控制字符（含换行）一律清掉：它们会被写进图标题，视觉上是一堆方块。
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def extract_specs(content: str) -> list[str]:
    """正文里所有 chart 围栏源码（去重，保持首次出现顺序）。"""
    seen: set[str] = set()
    out: list[str] = []
    for m in _SPEC_RE.finditer(content or ""):
        src = m.group(2).strip("\n")
        if src.strip() and src not in seen:
            seen.add(src)
            out.append(src)
    return out


def _clean(text: Any, limit: int) -> str:
    s = _CTRL_RE.sub(" ", str(text or "")).strip()
    return s[:limit]


def parse_spec(source: str) -> tuple[dict | None, str]:
    """围栏源码 → 规范化后的 spec；不合契约 ⇒ `(None, 原因)`。

    只挑六个键出来（`map` 只在图型为 `map` 时出现），**其余键一律丢弃**
    （见模块头「绝不透传」）。
    """
    try:
        raw = json.loads((source or "").strip())
    except Exception:  # noqa: BLE001 —— 模型写的 JSON 什么形状都可能有
        return None, "图表配置不是合法 JSON（应是一行 `{\"type\":…,\"x\":…,\"series\":[…]}`）"
    if not isinstance(raw, dict):
        return None, "图表配置应是一个 JSON 对象"

    kind = str(raw.get("type") or "").strip().lower()
    if kind not in KINDS:
        return None, f"图表类型 `{_clean(kind, 20) or '(空)'}` 不支持，可用：{'、'.join(KINDS)}"

    x = raw.get("x")
    x = x.strip() if isinstance(x, str) else ""
    if not x:
        return None, "图表配置缺 `x`（横轴列名）"

    group = raw.get("group")
    group = group.strip() if isinstance(group, str) else ""
    if kind == "heatmap":
        # 两个分类维度是热力图的**形状本身**：x 一列 + series 一列表达不出格子。
        if not group:
            return None, "热力图需要 `group`（第二个分类列，作纵轴）"
        if group == x:
            return None, "热力图的 `group` 不能与 `x` 是同一列"

    series = raw.get("series")
    if isinstance(series, str):
        series = [series]
    if not isinstance(series, list):
        return None, "图表配置缺 `series`（纵轴列名数组）"
    series = [str(s).strip() for s in series if str(s).strip()]
    if not series:
        return None, "图表配置的 `series` 为空"
    if len(series) > MAX_SERIES:
        return None, f"一张图最多 {MAX_SERIES} 根序列，这次给了 {len(series)} 根"
    if kind in ("pie", "donut") and len(series) != 1:
        return None, "饼图 / 环形图只能有 1 根序列（占比列）"
    if kind == "funnel" and len(series) != 1:
        return None, "漏斗图只能有 1 根序列（各阶段数值）"
    if kind == "heatmap" and len(series) != 1:
        return None, "热力图只能有 1 根序列（每格一个数值）"
    if kind == "waterfall" and len(series) != 1:
        return None, "瀑布图只能有 1 根序列（逐行增减量）"
    if kind == "scatter" and len(series) != 2:
        return None, (f"散点图需要恰好 2 根数值序列（依次作 x、y），这次给了 {len(series)} 根")
    if kind == "map":
        # 地图按 `x` 里的**区域名**匹配边界，一根序列就是着色值。
        if group:
            return None, "地图不支持 `group`（区域名放在 `x` 里）"
        if len(series) != 1:
            return None, "地图只能有 1 根序列（每个区域的着色值）"

    map_key = ""
    if kind == "map":
        map_key = str(raw.get("map") or "").strip()
        if not _MAP_KEY_RE.match(map_key):
            return None, ("地图配置缺 `map`（地图包键，例如 `3301` —— "
                          "可用的包见 `/api/v1/maps`）")

    out = {
        "type": kind,
        "x": x,
        "group": group if kind == "heatmap" else "",
        "series": series,
        "title": _clean(raw.get("title"), MAX_TITLE),
        "unit": _clean(raw.get("unit"), MAX_UNIT),
    }
    if kind == "map":
        out["map"] = map_key
    return out, ""


def pick_kind(columns: list, rows: list, *, time_axis: bool = False,
              additive: bool = False) -> str:
    """按**数据的形状**挑图型。⚠️ 只回图型，理由见 `pick_kind_with_reason`。"""
    return pick_kind_with_reason(columns, rows,
                                 time_axis=time_axis, additive=additive)[0]


def pick_kind_with_reason(columns: list, rows: list, *, time_axis: bool = False,
                          additive: bool = False) -> tuple[str, str]:
    """按**数据的形状**挑图型：时间轴 → 折线；可加总的构成（3~6 项）→ 饼图；其余 → 柱状。

    🔴 `time_axis` / `additive` 由调用方按**指标口径**给，⛔ 本函数不猜列名：
    猜错的图比没有图更误导人（同模块头「降级」）。
    * `time_axis` —— 横轴是时间列（`month` / `@day` 这类），趋势用折线；
      少于 3 个点不画折线（两点连成线，读者会当成一段趋势）。
    * `additive` —— 指标口径可加总（`COUNT` / `SUM`）。饼图表达"构成"，
      平均值 / 比率画成饼就是**换了个口径**，所以只认可加总的。
      只有 1 根序列、3~6 项、全非负且不全为 0 才给饼图（再多色不够分、占比看不出）。

    🔴 第二个返回值是给**界面**看的理由（预览弹窗那颗「推荐」标记），必须与第一条
    返回值**同一支**产生 —— 另写一段"为什么选它"就是第二份判断，迟早与图型对不上。
    """
    # ⚠️ `rows` 两种形状都有（`list[dict]` / 序列），与 `build_option` 共用同一个归一化。
    cols, rs = _rows_as_dicts({"columns": columns, "rows": rows})
    n = len(rs)
    if not cols or not n:
        return "bar", "这张表没有数据，只能先按柱状图准备"
    numeric: list[list[float | None]] = []
    for name in cols:
        values = [_to_float(r.get(name)) for r in rs]
        if any(v is not None for v in values):
            numeric.append(values)
    if time_axis and n >= 3:
        return "line", f"横轴是时间且有 {n} 个点，趋势用折线"
    if (additive and len(numeric) == 1 and 3 <= n <= 6
            and all(v is None or v >= 0 for v in numeric[0])
            and any(v is not None and v > 0 for v in numeric[0])):
        return "pie", f"只有一根可加总的序列、{n} 项且非负，构成用饼图"
    if time_axis:
        return "bar", f"时间轴只有 {n} 个点，连成折线会被读成一段趋势 ⇒ 用柱状对比"
    return "bar", "没有时间轴、也不适合看构成，用柱状对比"


def derive_spec(columns: list, rows: list, *, kind: str = "bar",
                title: str = "", unit: str = "",
                map_key: str = "") -> tuple[dict | None, str]:
    """``{columns, rows}`` → 一个**正常的 spec**（轴从结果集自己推导），给报告用。

    为什么需要它：报告模板的指标是**运行期绑定**的，声明期不可能知道列名
    （`report/spec.py` 模块头）。而 `build_option` 要求 `x` / `series` 逐字命中列名
    ⇒ 没有这一步，"出厂模板带图"只能是一张永远画不出来的假承诺。

    🔴 **收得很窄**，判不出来就给原因（⛔ 不猜）：
    * 恰好**一列**非数值列当横轴（两列以上分不清，而那正是猜错的入口）；
    * **1~4 列**数值列当序列（超过 4 列判不出该画哪几列）；
    * 整列都是空值的列**不参与**判断（它既不能当轴，也不该占候选位）。

    ⚠️ 数值口径与 `build_option` 共用 `_to_float`（`bool` 不算数、数字字符串算数）。
    ⛔ 别在这里另写一个 `float()` —— 两套口径下同一条数据会在"能画"与"不能画"之间漂。
    """
    cols = [str(c) for c in (columns or [])]
    rs = [r for r in (rows or []) if isinstance(r, (list, tuple))]
    if not cols or not rs:
        return None, "这个槽位没有数据，画不了图"

    text_cols: list[str] = []
    num_cols: list[str] = []
    for i, name in enumerate(cols):
        values = [r[i] for r in rs if len(r) > i]
        non_null = [v for v in values if v not in (None, "")]
        if not non_null:
            continue                      # 全是空值：既不能当轴，也不占候选位
        if all(_to_float(v) is not None for v in non_null):
            num_cols.append(name)
        else:
            text_cols.append(name)

    if not text_cols:
        return None, ("结果集里没有可作横轴的分类列（实际列名："
                      + "、".join(f"`{c}`" for c in cols[:20]) + "）")
    if kind == "heatmap":
        # 热力图是**唯一**要两维分类的图型：前两列分类列默认当横轴 / 纵轴。
        if len(text_cols) != 2:
            return None, (f"热力图需要恰好 2 个分类列（横轴 + 纵轴），结果集里有 {len(text_cols)} 个"
                          + ("：" + "、".join(f"`{c}`" for c in text_cols) if text_cols else ""))
        if len(num_cols) != 1:
            return None, (f"热力图每格只能有 1 个数值列，结果集里有 {len(num_cols)} 个"
                          + ("：" + "、".join(f"`{c}`" for c in num_cols) if num_cols else ""))
        return parse_spec(json.dumps({
            "type": kind, "x": text_cols[0], "group": text_cols[1],
            "series": num_cols, "title": title, "unit": unit}, ensure_ascii=False))
    if len(text_cols) > 1:
        return None, ("结果集里有多个分类列（" + "、".join(f"`{c}`" for c in text_cols)
                      + "），判不出该用哪个当横轴")
    if not num_cols:
        return None, ("结果集里没有数值列（实际列名："
                      + "、".join(f"`{c}`" for c in cols[:20]) + "），画不了图")
    if kind == "map":
        # 🔴 地图的边界不在 option 里（几 MB 的 GeoJSON 由前端/导出按包键注册）
        # ⇒ 没有包键就**画不出一副诚实的地图**。⛔ 别退化成"画一张空白地图"。
        if not _MAP_KEY_RE.match(str(map_key or "").strip()):
            return None, ("地图需要先选一个地图包（例如 `3301` 是杭州市；"
                          "可用包见 `/api/v1/maps`）")
        if len(num_cols) != 1:
            return None, (f"地图只能有 1 根数值列（每个区域的着色值），"
                          f"而结果集里有 {len(num_cols)} 个："
                          + "、".join(f"`{c}`" for c in num_cols))
    if kind == "scatter" and len(num_cols) != 2:
        # 散点的两根坐标都必须是数值；不是恰好两列就**说不出**哪两列该当轴。
        return None, (f"散点图需要恰好 2 列数值（x 和 y），而结果集里有 {len(num_cols)} 个"
                      + "：" + "、".join(f"`{c}`" for c in num_cols))
    if len(num_cols) > MAX_SERIES:
        return None, (f"结果集里有 {len(num_cols)} 个数值列（"
                      + "、".join(f"`{c}`" for c in num_cols)
                      + f"），一张图最多 {MAX_SERIES} 根序列")
    if kind in ("pie", "donut") and len(num_cols) != 1:
        return None, f"饼图 / 环形图只能有 1 根数值列，而结果集里有 {len(num_cols)} 个"
    if kind in ("funnel", "waterfall") and len(num_cols) != 1:
        return None, (f"{'漏斗图' if kind == 'funnel' else '瀑布图'}只能有 1 根数值列，"
                      f"而结果集里有 {len(num_cols)} 个")
    # 推导出来的 spec 也走 `parse_spec`（⛔ 不绕过契约）：只有它知道五个键的
    # 清洗与上限（标题 60 字、单位 12 字），另写一份就是第二套口径。
    payload = {"type": kind, "x": text_cols[0], "series": num_cols,
               "title": title, "unit": unit}
    if kind == "map":
        payload["map"] = str(map_key or "").strip()
    return parse_spec(json.dumps(payload, ensure_ascii=False))


def _to_float(value: Any) -> float | None:
    """数值化。`bool` 明确排除 —— 见模块头「数值口径」。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        from decimal import Decimal

        if isinstance(value, Decimal):
            return float(value)
    except Exception:  # noqa: BLE001
        pass
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _rows_as_dicts(dataset: dict) -> tuple[list[str], list[dict]]:
    """`{columns, rows}` → 逐行 dict。

    ⚠️ `run_pipeline` 的 `rows` 两条形状都有：多数是 `list[dict]`，少数路径是序列
    （`_format_query_result` 两种都处理过）。这里统一成 dict，⛔ 别只认一种。
    """
    columns = [str(c) for c in ((dataset or {}).get("columns") or [])]
    rows = (dataset or {}).get("rows") or []
    if not isinstance(rows, list):
        return columns, []
    if rows and not isinstance(rows[0], dict):
        rows = [dict(zip(columns, r)) for r in rows if isinstance(r, (list, tuple))]
    return columns, [r for r in rows if isinstance(r, dict)]


def build_all(content: str, dataset: dict) -> list[dict[str, Any]]:
    """正文里**全部**能画的图 → `[{"src": 围栏源码, "option": {...}}]`。

    给对话屏内联渲染用（`agent/loop.py` 在答案定稿时调一次）。与导出那条路的区别
    只在**产物形态**：那边把 option 交给 chromium 截图，这边直接把 option 交给浏览器
    的 ECharts —— **option 本身是同一份**（`build_option` 只有这一个实现）。

    ⚠️ 画不出来的（配置错 / 没数据 / 列名对不上）**不进返回值** ⇒ 前端保留围栏源码。
    `build_option` 给的"人话原因"在这里**丢弃**：内联渲染时模型已经说完了话，
    界面上没有地方安放它，凭空加一行红字比留着源码更吵。
    """
    out: list[dict[str, Any]] = []
    for src in extract_specs(content):
        spec, _why = parse_spec(src)
        if spec is None:
            continue
        option, _why = build_option(spec, dataset)
        if option is None:
            continue
        out.append({"src": src, "option": option})
    return out


def build_option(spec: dict, dataset: dict, *, palette: tuple[str, ...] | None = None,
                 axis_color: str = "", labels: bool = False) -> tuple[dict | None, str]:
    """spec + 结果集 → ECharts option；数据对不上 ⇒ `(None, 原因)`。

    原因文案会原样出现在工具结果和导出说明里，**要能让模型自己改对**
    （所以「列名不存在」必须把**实际列名**列出来）。

    `palette` / `axis_color` / `labels`（🆕 视觉层，`utils/doc_theme.py`）：
    三者默认空/关 ⇒ 输出与加视觉层之前**逐字节一致**。⛔ 色值只从这里进，
    ECharts 的默认色板不会被"顺手改成品牌色"——那会让「文档深蓝、图表默认绿」。
    """
    # 🔴 `title` / `unit` 是**可选**键：`parse_spec` / `derive_spec` 会给它们补空串，
    # 但报告的计划级显式列映射（`slot_charts` 的对象值）走的是
    # `report/spec.py::_clean_slot_chart`，它只校验 `x`/`series`/`type`，**不补**这两个键
    # ⇒ 用户选过列之后，这里 `spec["title"]` 直接抛 KeyError，报告里每张图都变成
    # 「图表渲染出错（KeyError）」，而保存与试跑都不报（2026-11-05 用户报障）。
    # 可选键在这里归一，⛔ 别让渲染器要求调用方必须造出完整 spec。
    spec = {**spec,
            "title": str(spec.get("title") or ""),
            "unit": str(spec.get("unit") or "")}
    columns, rows = _rows_as_dicts(dataset)
    if not columns or not rows:
        return None, ("这一轮还没有可用的查询结果 —— 图表数据来自你**最近一次 `sql_query`** "
                      "的结果，先查询再画图")

    heatmap = spec["type"] == "heatmap"
    if heatmap and not str(spec.get("group") or "").strip():
        # 模板可以只声明 `{"type": "heatmap"}` ⇒ 这里也兜一道，⛔ 不让它 500。
        return None, "热力图需要 `group`（第二个分类列，作纵轴）"
    wanted = [spec["x"], *spec["series"]] + ([spec["group"]] if heatmap else [])
    missing = [c for c in wanted if c not in columns]
    if missing:
        return None, (f"结果集里没有列 {'、'.join(f'`{c}`' for c in missing)}；"
                      f"实际列名：{'、'.join(f'`{c}`' for c in columns[:20])}")

    scattered = spec["type"] == "scatter"
    # 横轴：丢掉空值行（空类目在图上就是一个没名字的柱子）。
    # ⚠️ 散点的 `x` 列只作**点标签**，标签为空不代表这个点不存在 ⇒ 不按它丢行。
    # ⚠️ 热力图两个维度都要有值：缺一个维度就是缺一格，⛔ 不往 (空) 那一栏塞。
    if scattered:
        truncated = len(rows) > MAX_POINTS
        kept = rows[:MAX_POINTS]
    else:
        need = [spec["x"]] + ([spec["group"]] if heatmap else [])
        kept = [r for r in rows if all(r.get(c) not in (None, "") for c in need)]
        truncated = len(kept) > MAX_POINTS
        kept = kept[:MAX_POINTS]
    if not kept:
        if scattered:
            return None, "结果集是空的，画不了散点"
        if heatmap:
            return None, (f"列 `{spec['x']}` 或 `{spec['group']}` 全为空，"
                          "热力图两个维度都要有值才能成格")
        return None, f"列 `{spec['x']}` 全为空，画不出横轴"

    cats = [_clean(r.get(spec["x"]), 40) for r in kept]
    values = {name: [_to_float(r.get(name)) for r in kept] for name in spec["series"]}

    any_value = any(v is not None for col in values.values() for v in col)
    if not any_value:
        return None, (f"列 {'、'.join(f'`{c}`' for c in spec['series'])} 里没有数值，"
                      f"画不了图（检查是不是选成了文本列）")
    if spec["type"] not in ("pie", "donut", "scatter", "map") and len(kept) < 2:
        return None, f"有效数据只有 {len(kept)} 行，至少需要 2 行才能画趋势/对比"

    title: dict = {}
    if spec["title"]:
        title = {"text": spec["title"], "left": "center", "top": 10,
                 "textStyle": {"fontSize": 16}}
    if truncated:
        title["subtext"] = f"（仅取前 {MAX_POINTS} 行）"
        title.setdefault("text", "")
        title.setdefault("left", "center")
        title.setdefault("top", 10)
        title.setdefault("textStyle", {"fontSize": 16})

    kind = spec["type"]
    if kind == "map":
        from .map_registry import get_pack, installed as installed_maps

        key = str(spec.get("map") or "").strip()
        pack = get_pack(key)
        if pack is None:
            known = "、".join(f"`{m['key']}` {m['city']}" for m in installed_maps()) or "无"
            return None, (f"地图包 `{key}` 没有安装（已安装：{known}）—— "
                          "地图边界是离线数据，缺失时不会画出空白省份来充数")

        district_names = {
            str((f.get("properties") or {}).get("name") or "").strip()
            for f in (pack.get("districts") or {}).get("features") or []
        }
        district_names.discard("")
        town_index: dict[str, list[dict]] = {}
        for f in (pack.get("towns") or {}).get("features") or []:
            props = f.get("properties") or {}
            name = str(props.get("name") or "").strip()
            if name:
                town_index.setdefault(name, []).append(props)
        no_boundary = {
            str(m.get("name") or "").strip(): str(m.get("district") or "").strip()
            for m in pack.get("missing") or []
            if str(m.get("name") or "").strip()
        }

        # 名称归一：SQL 里常见的写法是「西湖」「余杭」，官方名是「西湖区」「余杭区」；
        # 街道同理（「北山」/「北山街道」）。**只在唯一命中时**才归位 ——
        # 归一后撞出两个候选，就是「说不清是哪一个」，⛔ 不挑一个画上去。
        # 🆕 2026-11-06 末尾还认单字「街」：地址列常被截断成「…长河街」（本应是
        # 「长河街道」），不认就整张地图都判成对不上。
        _suffix = re.compile(r"(街道办事处|街道|街|镇|乡|民族乡|办事处|管委会|区|县|市)$")

        # 🆕 2026-11-06 **省/市前缀**：用户报障的指标列是 `SUBSTRING(address,1,9)`，
        # 值长成「浙江省杭州市西湖区」，而包里的官方名只有「西湖区」——
        # 剥后缀救不了带前缀的地址，整张地图会判成「对不上」。
        # ⚠️ 只认**包自己声明的**省/市名（⛔ 不猜别名、不看第三方表），长的先剥，
        # 且剥完仍走**唯一命中**才归位；剥不出来就照旧算「对不上」，⛔ 不硬凑。
        _prefixes = sorted({p for p in (
            f"{pack.get('province') or ''}{pack.get('city') or ''}",
            str(pack.get('province') or ''),
            str(pack.get('city') or ''),
        ) if p}, key=len, reverse=True)

        def _strip_prefix(name: str) -> str:
            s = (name or "").strip()
            # 剥两层：整串「浙江省杭州市」一次剥完；只带一层时先剥省、再剥市。
            for _ in range(2):
                for p in _prefixes:
                    if s.startswith(p) and len(s) > len(p):
                        s = s[len(p):]
                        break
                else:
                    break
            return s

        def _norm(name: str) -> str:
            return _suffix.sub("", _strip_prefix(name))

        dist_norm: dict[str, list[str]] = {}
        for n in district_names:
            dist_norm.setdefault(_norm(n), []).append(n)
        town_norm: dict[str, list[str]] = {}
        for n in town_index:
            town_norm.setdefault(_norm(n), []).append(n)

        def _resolve(name: str) -> tuple[str, str]:
            """→ (`district`|`town`|`missing`|`ambiguous`|`none`, 规范化后的名字)。"""
            if name in district_names:
                return "district", name
            hits = town_index.get(name) or []
            if len(hits) == 1:
                return "town", name
            if len(hits) > 1:
                return "ambiguous", name
            if name in no_boundary:
                return "missing", name
            dn = dist_norm.get(_norm(name)) or []
            if len(dn) == 1:
                return "district", dn[0]
            if len(dn) > 1:
                return "ambiguous", name
            tn = town_norm.get(_norm(name)) or []
            if len(tn) == 1 and len(town_index.get(tn[0]) or []) == 1:
                return "town", tn[0]
            if tn:
                return "ambiguous", name
            nn = _norm(name)
            misses = [n for n in no_boundary if _norm(n) == nn]
            if len(misses) == 1:
                return "missing", misses[0]
            # 🆕 2026-11-06 地址型截断值：「杭州市临平区星桥街」= 区县全名 + 乡镇名前几个字
            # （`SUBSTRING(address,1,9)` 的典型产物）。剥掉包自己声明的区县名后，
            # 剩下的按乡镇再归一次位 —— 仍然**只在唯一命中时**归位；
            # 撞出两个候选就是「说不清是哪个镇」，⛔ 不挑一个画上去。
            pd = _prefix_district(name)
            if pd:
                rest = _strip_prefix(name)[len(pd):]
                if rest:
                    tn2 = town_norm.get(_norm(rest)) or []
                    if len(tn2) == 1 and len(town_index.get(tn2[0]) or []) == 1:
                        return "town", tn2[0]
                    if tn2:
                        return "ambiguous", name
            return "none", name

        _dist_by_len = sorted(district_names, key=len, reverse=True)

        def _prefix_district(name: str) -> str:
            """值以某个区县**全名**开头 ⇒ 返回那个区县（否则空串）。

            🆕 2026-11-06 用户报障的列是 `SUBSTRING(address,1,9)`，值长成
            「杭州市滨江区长河街」——它是「区县 + 街道」，⛔ 不是区县名。
            这里只用来**解释画不出的原因**，不参与归位：把一行街道并进区县，
            等于替用户改变了分组口径。
            """
            stem = _strip_prefix(name)
            for d in _dist_by_len:
                if len(d) >= 2 and stem.startswith(d):
                    return d
            return ""

        data: dict[str, float] = {}
        order: list[str] = []
        levels: set[str] = set()
        unmatched: list[str] = []
        ambiguous: list[str] = []
        missing_hits: list[dict] = []
        duplicates: list[str] = []
        col = values[spec["series"][0]]
        for i, raw_name in enumerate(cats):
            name = (raw_name or "").strip()
            if not name:
                continue
            level, canonical = _resolve(name)
            if level == "none":
                unmatched.append(name)
                continue
            if level == "ambiguous":
                ambiguous.append(name)
                continue
            if level == "missing":
                missing_hits.append({"name": canonical,
                                     "district": no_boundary.get(canonical, "")})
                continue
            levels.add(level)
            v = col[i]
            if v is None:
                continue
            if canonical in data:
                # 同一区域两行：ECharts 只认一个值，硬挑一行等于**静默改口径**。
                duplicates.append(name)
                continue
            data[canonical] = v
            order.append(canonical)

        if duplicates:
            return None, ("同一个区域出现了多行数据（" + "、".join(duplicates[:3])
                          + (f" 等 {len(duplicates)} 个" if len(duplicates) > 3 else "")
                          + "），先按区域聚合再画地图")
        if not data:
            # 🔴 `dict.fromkeys()` 返回的是 **dict**，对 dict 切片抛
            # `TypeError: unhashable type: 'slice'` —— 而这一行恰恰是「画不出图」
            # 时用来报原因的那一行，于是用户只看到「图表渲染出错（TypeError）」，
            # 真实原因（一个区域名都对不上）被异常吞掉（2026-11-06 用户报障）。
            shown = "、".join(f"`{n}`" for n in list(dict.fromkeys(cats))[:10]) or "（空）"
            extra = ""
            if missing_hits:
                extra = "；另有 " + "、".join(
                    f"`{m['name']}`" for m in missing_hits[:5]) + " 在官方表里但没有边界数据"
            # 🆕 2026-11-06 地址型列的常见形态：「区县 + 街道」（上述 `SUBSTRING` 截断）。
            # 这不是「选错了地图包」，是**粒度**不对 —— 一行一个街道，而地图一个区县
            # 只能有一个值。说清这一层，⛔ 不替用户把街道并成区县（那就是改口径）。
            in_district = [n for n in unmatched if _prefix_district(n)]
            if in_district:
                extra += (f"；其中 {len(in_district)} 个值还带着街道（如 "
                          f"`{in_district[0]}`）—— 地图按区县着色、一个区县只能有一个值，"
                          "先把列聚合到区县再画")
            return None, (f"没有任何区域名能对上山地图包（{pack.get('city') or key}）"
                          f"——这次的值是 {shown}{extra}")
        if len(levels) > 1:
            return None, ("同一张地图里混了区县名和乡镇名（"
                          + "、".join(f"`{n}`" for n in order[:6])
                          + "），一张图只能按一个层级着色")

        level = next(iter(levels))
        vals = [data[n] for n in order]
        colors = list(palette) if palette else [
            "#e8f1fa", "#a8cbe8", "#5b9bd5", "#2f6fa8", "#1b4f7a"]
        town_map = f"octo-map-town:{key}"
        district_map = f"octo-map-district:{key}"
        series_map = district_map if level == "district" else town_map
        overlay_map = town_map if level == "district" else district_map
        overlay_border = "#9aa6b8" if level == "district" else "#5f6b7d"

        # 🆕 2026-11-05 区域名（用户：「生成地图可以把区县名带上吗」）——
        # 两个层级标法不同，⛔ 不能一把梭：
        #  · 区县级（一个市 10~15 个）：**全部**标名字。没数据的区域也要标 ——
        #    否则那块灰是什么地方，读者只能靠猜。
        #  · 乡镇级（一个市两三百个）：只标**有数据**的那些（全标会糊成一片），
        #    区县名挂到**叠层**上，说明这一片属于哪个区。
        # ⚠️ 乡镇级走**逐条** label（`data[].label`），⛔ 不能打开 series 级开关 ——
        #    那会把没数据、没着色的乡镇一并标上。
        # 🔴 字色**不能只靠描边救**：底色从 #e8f1fa 跨到 #1b4f7a，深字在深底上糊、
        #    白字在浅底上糊，描边只会把字加粗成一团。⇒ 文字挂在**半透明白底**上，
        #    两个极端都读得出（三种字色方案都真渲过图对比过）。
        _map_label = {"show": True, "fontSize": 10, "color": "#243040",
                      "backgroundColor": "rgba(255,255,255,0.88)",
                      "padding": [2, 4], "borderRadius": 3}
        if level == "district":
            series_label = dict(_map_label)
            overlay_label = {"show": False}
            overlay_z = 0
            map_data = [{"name": n, "value": data[n]} for n in order]
        else:
            series_label = {"show": False}
            # 🔴 叠层的区县名**不挂白底**：它画在着色层之上，白底会把下面真实数据的
            #    乡镇名字盖掉（数据标签优先）。细字 + 白描边，压在上面也读得出。
            overlay_label = {"show": True, "fontSize": 10, "color": "#37485e",
                             "textBorderColor": "#ffffff", "textBorderWidth": 2}
            # 🔴 叠层必须抬到着色层**之上**：乡镇图层把整城铺成一片灰，
            #    z 不抬的话区县名与区县边界全被压在下层 —— 只开 label 一个都看不见
            #    （真渲图确认过）。series 默认 z=2，这里取 3。
            overlay_z = 3
            map_data = [{"name": n, "value": data[n], "label": dict(_map_label)}
                        for n in order]

        if unmatched or missing_hits or ambiguous:
            notes = []
            if unmatched:
                notes.append(f"未匹配 {len(unmatched)} 个区域名")
            if missing_hits:
                notes.append(f"{len(missing_hits)} 个单元缺边界")
            if ambiguous:
                notes.append(f"{len(ambiguous)} 个重名区域")
            sub = "；".join(notes) + "（详见下方说明）"
            title = dict(title or {})
            title["subtext"] = sub if not title.get("subtext") else title["subtext"] + "；" + sub
            title.setdefault("text", "")
            title.setdefault("left", "center")
            title.setdefault("top", 10)
            title.setdefault("textStyle", {"fontSize": 16})

        option: dict[str, Any] = {
            "title": title,
            "tooltip": {"trigger": "item"},
            # 描边层在下、着色层在上：两张图共用同一组经纬度范围（bounds），
            # 否则 ECharts 会把它们各自铺满画布，边界对不齐。
            "geo": [{
                "map": overlay_map, "roam": False, "silent": True,
                "label": overlay_label,
                "itemStyle": {"areaColor": "transparent",
                              "borderColor": overlay_border, "borderWidth": 1.0},
                "emphasis": {"disabled": True},
                # 0 / 缺省 ⇒ 叠层在下（区县级：乡镇轮廓只作底纹）。乡镇级抬到 3，
                # 否则区县名与区县边界被着色层整个盖住。
                **({"z": overlay_z} if overlay_z else {}),
            }],
            "visualMap": {
                "min": min(vals), "max": max(vals), "calculable": False,
                "orient": "horizontal", "left": "center", "bottom": 0,
                "itemWidth": 12, "itemHeight": 90,
                "textStyle": {"fontSize": 10},
                "inRange": {"color": colors},
            },
            "series": [{
                "name": spec["series"][0], "type": "map", "map": series_map,
                "roam": True,
                "label": series_label,
                "itemStyle": {"borderColor": "#fff", "borderWidth": 0.7},
                "emphasis": {"label": {"show": True, "fontSize": 10}},
                "data": map_data,
            }],
            # 🔴 `_octoMap` 是**渲染说明**，不是 ECharts 配置：前端/导出两条路
            # 在读它之前先把它摘掉（`_clean_map_option`），⛔ 别原样交给 setOption。
            "_octoMap": {
                "pack": key,
                "city": pack.get("city") or "",
                "level": level,
                "townMap": town_map,
                "districtMap": district_map,
                "unmatched": unmatched[:20],
                "unmatched_total": len(unmatched),
                "noBoundary": missing_hits[:20],
                "noBoundary_total": len(missing_hits),
                "ambiguous": ambiguous[:20],
                "ambiguous_total": len(ambiguous),
                "attribution": pack.get("attribution") or "",
            },
            "animation": False,
            "backgroundColor": "#fff",
        }
        bounds = pack.get("bounds")
        if bounds:
            option["geo"][0]["boundingCoords"] = bounds
            option["series"][0]["boundingCoords"] = bounds
        return option, ""

    if kind == "scatter":
        xs_name, ys_name = spec["series"][0], spec["series"][1]
        points = [
            {"name": cats[i], "value": [values[xs_name][i], values[ys_name][i]]}
            for i in range(len(kept))
            if values[xs_name][i] is not None and values[ys_name][i] is not None
        ]
        if len(points) < 2:
            return None, (f"散点图至少要 2 个同时有 x（`{xs_name}`）与 y（`{ys_name}`）的点，"
                          f"这次只有 {len(points)} 个")
        item = {"name": f"{xs_name} / {ys_name}", "type": "scatter",
                "data": points, "symbolSize": 8}
        if labels:
            item["label"] = {"show": True, "position": "right", "fontSize": 10}
        if len(points) >= 4:
            # 🔴 没有参考线的散点只是"一堆点"：均值十字是判断谁高谁低的唯一锚点。
            # 少于 4 个点时均值本身就不稳，宁可不画。
            mx = sum(p["value"][0] for p in points) / len(points)
            my = sum(p["value"][1] for p in points) / len(points)
            item["markLine"] = {
                "silent": True, "symbol": "none",
                "lineStyle": {"type": "dashed"},
                "label": {"formatter": "均值", "fontSize": 9},
                "data": [{"xAxis": mx}, {"yAxis": my}],
            }
        # 散点是**相关性视图**：两轴按数据跨度取范围（从 0 起会把点全挤到一个角上）。
        x_axis = {"type": "value", "name": xs_name, "scale": True}
        y_axis = {"type": "value", "name": ys_name, "scale": True}
        if axis_color:
            x_axis["axisLine"] = {"lineStyle": {"color": axis_color}}
            x_axis["axisLabel"] = {"color": axis_color}
            y_axis["axisLabel"] = {"color": axis_color}
            y_axis["splitLine"] = {"lineStyle": {"color": axis_color, "type": "dashed"}}
            if "markLine" in item:
                item["markLine"]["lineStyle"]["color"] = axis_color
        option = {
            "title": title,
            "tooltip": {"trigger": "item"},
            "legend": {"show": False},
            "grid": {"left": 64, "right": 32, "top": 64 if title else 24, "bottom": 48},
            "xAxis": x_axis,
            "yAxis": y_axis,
            "series": [item],
            "animation": False,
            "backgroundColor": "#fff",
        }
        if palette:
            option["color"] = list(palette)
        return option, ""

    if kind in ("pie", "donut"):
        data = [{"name": c, "value": v}
                for c, v in zip(cats, values[spec["series"][0]]) if v is not None]
        option = {
            "title": title,
            "tooltip": {"trigger": "item"},
            "legend": {"bottom": 0, "type": "scroll"},
            # 环形图只是换了个环形体：数据、标签与占比口径与饼图**完全一致**，
            # ⛔ 不在圆心塞"合计"（那会把占比图变成第二套口径的读数）。
            "series": [{"name": spec["series"][0], "type": "pie",
                        "radius": ["45%", "62%"] if kind == "donut" else "58%",
                        "center": ["50%", "52%"], "data": data,
                        "label": {"formatter": "{b}: {d}%"}}],
            "animation": False,   # 🔴 关掉：否则截图可能抓到动画中间帧
            "backgroundColor": "#fff",
        }
        if palette:
            option["color"] = list(palette)
        return option, ""

    if kind == "funnel":
        data = [{"name": c, "value": v}
                for c, v in zip(cats, values[spec["series"][0]]) if v is not None]
        neg = [d["name"] for d in data if d["value"] < 0]
        if neg:
            return None, ("漏斗图的数值代表阶段宽度，负数没有宽度可言（"
                          + "、".join(f"`{n}`" for n in neg[:5]) + "）")
        if len(data) < 2:
            return None, f"漏斗图至少要 2 个阶段，这次只有 {len(data)} 个"
        option = {
            "title": title,
            # ⛔ 不写 `formatter`：模板串里的 `{b}` 来自数据库文本，而 formatter 的输出
            # 会被 ECharts 当 HTML 塞进提示框（默认内容才转义）。同模块头「绝不透传」。
            "tooltip": {"trigger": "item"},
            "legend": {"bottom": 0, "type": "scroll"},
            "series": [{
                "name": spec["series"][0], "type": "funnel",
                # 🔴🔴 ECharts 的漏斗**默认按数值降序重排**。转化阶段（访问→加购→下单）
                # 的顺序是业务语义，不是数值大小 ⇒ 必须 `sort: "none"` 保住行序。
                "sort": "none",
                "left": "10%", "right": "10%",
                "top": 64 if title else 28, "bottom": 48,
                "minSize": "18%",       # 小阶段也留一条看得见的边，⛔ 不画成零宽
                "label": {"formatter": "{b}: {c}", "fontSize": 11},
                "data": data,
            }],
            "animation": False,
            "backgroundColor": "#fff",
        }
        if palette:
            option["color"] = list(palette)
        return option, ""

    if kind == "heatmap":
        xcats = list(dict.fromkeys(cats))
        gvals = [_clean(r.get(spec["group"]), 40) for r in kept]
        ycats = list(dict.fromkeys(gvals))
        xi = {v: i for i, v in enumerate(xcats)}
        yi = {v: i for i, v in enumerate(ycats)}
        name = spec["series"][0]
        cells: list[list] = []
        seen: set[tuple[int, int]] = set()
        dup: list[str] = []
        for i in range(len(kept)):
            v = values[name][i]
            if v is None:
                continue
            key = (xi[cats[i]], yi[gvals[i]])
            if key in seen:
                dup.append(f"{cats[i]} × {gvals[i]}")
                continue
            seen.add(key)
            cells.append([key[0], key[1], v])
        if dup:
            # 同格两值：ECharts 会把它们叠画成一格，读者只看见其中一个 ⇒ 宁可拒绝。
            return None, ("同一格出现了多个值（" + "、".join(dup[:3])
                          + (f" 等 {len(dup)} 格" if len(dup) > 3 else "")
                          + "），热力图一格只能有一个数 —— 先按这两个维度聚合再画")
        if len(cells) < 2:
            return None, f"热力图至少要有 2 个有值的格子，这次只有 {len(cells)} 个"
        vals = [c[2] for c in cells]
        # 色标从浅到品牌色：浅 = 低、深 = 高。没有 palette 时用一组中性蓝，
        # 与 `backgroundColor: "#fff"` 同一个道理（内联渲染没有文档主题）。
        hi = palette[0] if palette else "#2f6fa8"
        x_axis = {"type": "category", "data": xcats, "splitArea": {"show": True}}
        y_axis = {"type": "category", "data": ycats, "splitArea": {"show": True}}
        if axis_color:
            x_axis["axisLabel"] = {"color": axis_color}
            y_axis["axisLabel"] = {"color": axis_color}
            x_axis["axisLine"] = {"lineStyle": {"color": axis_color}}
            y_axis["axisLine"] = {"lineStyle": {"color": axis_color}}
        option = {
            "title": title,
            "tooltip": {"trigger": "item"},
            "legend": {"show": False},
            "grid": {"left": 80, "right": 32, "top": 64 if title else 24, "bottom": 64},
            "xAxis": x_axis,
            "yAxis": y_axis,
            "visualMap": {
                "min": min(vals), "max": max(vals), "calculable": False,
                "orient": "horizontal", "left": "center", "bottom": 0,
                "itemWidth": 12, "itemHeight": 90, "textStyle": {"fontSize": 10},
                "inRange": {"color": ["#eef2f7", hi]},
            },
            "series": [{
                "name": name, "type": "heatmap", "data": cells,
                # 格子多了标值会互相压成一团 ⇒ 只在小图（≤40 格）上标。
                "label": {"show": len(cells) <= 40, "fontSize": 10},
            }],
            "animation": False,
            "backgroundColor": "#fff",
        }
        if palette:
            option["color"] = list(palette)
        return option, ""

    if kind == "waterfall":
        name = spec["series"][0]
        deltas = values[name]
        gaps = [cats[i] for i, v in enumerate(deltas) if v is None]
        if gaps:
            return None, ("瀑布图每一行都要有数值 —— 缺一行，后面的累计就断了（"
                          + "、".join(f"`{c}`" for c in gaps[:5]) + "）")
        base_: list[float] = []
        steps: list[float] = []
        cursor = 0.0
        for v in deltas:
            # 透明占位负责"抬到当前累计"，可见增量只画长度 ⇒ 值一律取绝对值。
            base_.append(cursor if v >= 0 else cursor + v)
            steps.append(v)
            cursor += v
        # 末位「合计」：✅ 这一根是**平台算出来的**，不是模型写的数。
        total = cursor
        base_.append(min(0.0, total))
        steps.append(total)
        bars: list[dict] = []
        for i, v in enumerate(steps):
            bar = {"value": abs(v)}
            if labels:
                # 🔴 柱子画的是长度（绝对值），**符号只能靠标签说** —— 直接显示绝对值
                # 会把「7 月 -4」写成「4」，读者会把它读成增长。合计那一根不写符号。
                bar["label"] = {
                    "show": True, "position": "top", "fontSize": 10,
                    "formatter": (f"{v:+g}" if v > 0 else f"{v:g}")
                    if i < len(steps) - 1 else f"{v:g}",
                }
            bars.append(bar)
        bars[-1]["itemStyle"] = {"opacity": 0.65}
        cats = cats + ["合计"]
        x_axis = {"type": "category", "data": cats,
                  "axisLabel": {"interval": 0, "rotate": 30 if len(cats) > 12 else 0}}
        y_axis = {"type": "value", "name": spec["unit"]}
        if axis_color:
            x_axis["axisLine"] = {"lineStyle": {"color": axis_color}}
            x_axis["axisLabel"] = {"interval": 0, "color": axis_color,
                                   "rotate": 30 if len(cats) > 12 else 0}
            y_axis["axisLabel"] = {"color": axis_color}
            y_axis["splitLine"] = {"lineStyle": {"color": axis_color, "type": "dashed"}}
        option = {
            "title": title,
            # 🔴 瀑布图**不开 tooltip**：轴触发会把「占位」也列进去，而可见序列的值是
            # **绝对值**（柱子画长度），提示框里写「4」而实际是 −4 ⇒ 那是在骗人。
            # 数值靠柱顶标签（带符号）说，⛔ 不退回到"显示绝对值"的提示框。
            "tooltip": {"show": False},
            # 🔴 两根序列是**画法**（透明占位 + 可见增量），不是两组数据 ⇒ 图例必须关，
            # 否则图上会多出一个叫「占位」的图例项。
            "legend": {"show": False},
            "grid": {"left": 64, "right": 32, "top": 64 if title else 24, "bottom": 48},
            "xAxis": x_axis,
            "yAxis": y_axis,
            "series": [
                {"name": "占位", "type": "bar", "stack": "wf", "silent": True,
                 "itemStyle": {"opacity": 0},
                 "emphasis": {"itemStyle": {"opacity": 0}}, "data": base_},
                {"name": name, "type": "bar", "stack": "wf", "data": bars,
                 "barMaxWidth": 36},
            ],
            "animation": False,
            "backgroundColor": "#fff",
        }
        if palette:
            option["color"] = list(palette)
        return option, ""

    stacked = kind in ("stack", "stack_pct")
    if kind == "stack_pct":
        # 每行换算成"占该行合计的百分比"。负数没有占比可言 ⇒ 整张图拒绝，⛔ 不取绝对值。
        totals: list[float] = []
        for i in range(len(kept)):
            row_vals = [values[n][i] for n in spec["series"]]
            if any(v is not None and v < 0 for v in row_vals):
                return None, ("百分比堆叠要求所有数值非负（这批数据里有负数），"
                              "负数没有占比可言")
            totals.append(sum(v for v in row_vals if v is not None))
        old = values
        values = {
            name: [None if v is None else
                   (round(v / totals[i] * 100, 2) if totals[i] > 0 else 0.0)
                   for i, v in enumerate(old[name])]
            for name in spec["series"]
        }

    line = kind in ("line", "area")
    series = []
    for name in spec["series"]:
        item = {"name": name, "type": "line" if line else "bar",
                "data": values[name], "barMaxWidth": 36}
        if kind == "area":
            item["areaStyle"] = {}
        if line:
            item["smooth"] = False      # 平滑会把"2 月和 3 月一样"画成一条曲线，改口径
            item["symbolSize"] = 6
        if stacked:
            item["stack"] = "total"
        if labels:
            # 折线的点标签会互相压（相邻点只差一格时），只给柱图标值。
            item["label"] = {"show": not line,
                             "position": "right" if kind == "hbar" else "top",
                             "fontSize": 10}
        series.append(item)

    if kind == "hbar":
        # 横条：类别在纵轴 —— 长名字（辖区、警种）不用斜排，排行从上往下读。
        x_axis = {"type": "value", "name": spec["unit"]}
        y_axis = {"type": "category", "data": cats, "axisLabel": {"interval": 0}}
        if axis_color:
            y_axis["axisLine"] = {"lineStyle": {"color": axis_color}}
            y_axis["axisLabel"] = {"interval": 0, "color": axis_color}
            x_axis["axisLabel"] = {"color": axis_color}
            x_axis["splitLine"] = {"lineStyle": {"color": axis_color, "type": "dashed"}}
    else:
        x_axis = {"type": "category", "data": cats,
                  "axisLabel": {"interval": 0, "rotate": 30 if len(cats) > 12 else 0}}
        # 百分比堆叠的纵轴是"占比"，与指标单位无关 ⇒ 固定 0~100%，`unit` 不参与。
        y_axis = {"type": "value", "name": "%" if kind == "stack_pct" else spec["unit"]}
        if kind == "stack_pct":
            y_axis["max"] = 100
            y_axis["min"] = 0
        if axis_color:
            # 商务感的一条低成本规则：轴字与网格降到浅灰虚线，数据本身的颜色才跳得出来。
            x_axis["axisLine"] = {"lineStyle": {"color": axis_color}}
            x_axis["axisLabel"] = {"interval": 0, "color": axis_color,
                                   "rotate": 30 if len(cats) > 12 else 0}
            y_axis["axisLabel"] = {"color": axis_color}
            y_axis["splitLine"] = {"lineStyle": {"color": axis_color, "type": "dashed"}}

    option = {
        "title": title,
        "tooltip": {"trigger": "axis"},
        "legend": {"bottom": 0} if len(series) > 1 else {"show": False},
        # 横条的类别名在左侧，留宽一点否则长名字被截。
        "grid": {"left": 110 if kind == "hbar" else 64, "right": 32,
                 "top": 64 if title else 24, "bottom": 48},
        "xAxis": x_axis,
        "yAxis": y_axis,
        "series": series,
        "animation": False,               # 🔴 同上
        "backgroundColor": "#fff",
    }
    if palette:
        option["color"] = list(palette)
    return option, ""
