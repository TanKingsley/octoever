"""```` ```chart ```` 围栏 → ECharts option —— **平台取数，模型只给映射**。

## 契约

模型在正文里写一个 ```` ```chart ```` 围栏，内容是**一行 JSON**：

    {"type":"bar","title":"2026 年 8 月立案数","x":"month","series":["cases","closed"],"unit":"件"}

- `type`   —— `bar` / `line` / `area` / `pie`（白名单，其余一律拒绝）
- `x`      —— 横轴列名，必须**逐字命中**结果集的列
- `series` —— 纵轴列名数组（1~4 个），同样必须命中列名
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

#: 图类型白名单。`area` 在 ECharts 里是 `line` + `areaStyle`。
KINDS = ("bar", "line", "area", "pie")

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

    只挑五个键出来，**其余键一律丢弃**（见模块头「绝不透传」）。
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
    if kind == "pie" and len(series) != 1:
        return None, "饼图只能有 1 根序列（占比列）"

    return {
        "type": kind,
        "x": x,
        "series": series,
        "title": _clean(raw.get("title"), MAX_TITLE),
        "unit": _clean(raw.get("unit"), MAX_UNIT),
    }, ""


def derive_spec(columns: list, rows: list, *, kind: str = "bar",
                title: str = "", unit: str = "") -> tuple[dict | None, str]:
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
    if len(text_cols) > 1:
        return None, ("结果集里有多个分类列（" + "、".join(f"`{c}`" for c in text_cols)
                      + "），判不出该用哪个当横轴")
    if not num_cols:
        return None, ("结果集里没有数值列（实际列名："
                      + "、".join(f"`{c}`" for c in cols[:20]) + "），画不了图")
    if len(num_cols) > MAX_SERIES:
        return None, (f"结果集里有 {len(num_cols)} 个数值列（"
                      + "、".join(f"`{c}`" for c in num_cols)
                      + f"），一张图最多 {MAX_SERIES} 根序列")
    if kind == "pie" and len(num_cols) != 1:
        return None, f"饼图只能有 1 根数值列，而结果集里有 {len(num_cols)} 个"
    # 推导出来的 spec 也走 `parse_spec`（⛔ 不绕过契约）：只有它知道五个键的
    # 清洗与上限（标题 60 字、单位 12 字），另写一份就是第二套口径。
    return parse_spec(json.dumps({
        "type": kind, "x": text_cols[0], "series": num_cols,
        "title": title, "unit": unit}, ensure_ascii=False))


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
    columns, rows = _rows_as_dicts(dataset)
    if not columns or not rows:
        return None, ("这一轮还没有可用的查询结果 —— 图表数据来自你**最近一次 `sql_query`** "
                      "的结果，先查询再画图")

    missing = [c for c in [spec["x"], *spec["series"]] if c not in columns]
    if missing:
        return None, (f"结果集里没有列 {'、'.join(f'`{c}`' for c in missing)}；"
                      f"实际列名：{'、'.join(f'`{c}`' for c in columns[:20])}")

    # 横轴：丢掉空值行（空类目在图上就是一个没名字的柱子）
    kept = [r for r in rows if r.get(spec["x"]) not in (None, "")]
    truncated = len(kept) > MAX_POINTS
    kept = kept[:MAX_POINTS]
    if not kept:
        return None, f"列 `{spec['x']}` 全为空，画不出横轴"

    cats = [_clean(r.get(spec["x"]), 40) for r in kept]
    values = {name: [_to_float(r.get(name)) for r in kept] for name in spec["series"]}

    any_value = any(v is not None for col in values.values() for v in col)
    if not any_value:
        return None, (f"列 {'、'.join(f'`{c}`' for c in spec['series'])} 里没有数值，"
                      f"画不了图（检查是不是选成了文本列）")
    if spec["type"] != "pie" and len(kept) < 2:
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

    if spec["type"] == "pie":
        data = [{"name": c, "value": v}
                for c, v in zip(cats, values[spec["series"][0]]) if v is not None]
        option = {
            "title": title,
            "tooltip": {"trigger": "item"},
            "legend": {"bottom": 0, "type": "scroll"},
            "series": [{"name": spec["series"][0], "type": "pie", "radius": "58%",
                        "center": ["50%", "52%"], "data": data,
                        "label": {"formatter": "{b}: {d}%"}}],
            "animation": False,   # 🔴 关掉：否则截图可能抓到动画中间帧
            "backgroundColor": "#fff",
        }
        if palette:
            option["color"] = list(palette)
        return option, ""

    line = spec["type"] in ("line", "area")
    series = []
    for name in spec["series"]:
        item = {"name": name, "type": "line" if line else "bar",
                "data": values[name], "barMaxWidth": 36}
        if spec["type"] == "area":
            item["areaStyle"] = {}
        if line:
            item["smooth"] = False      # 平滑会把"2 月和 3 月一样"画成一条曲线，改口径
            item["symbolSize"] = 6
        if labels:
            # 折线的点标签会互相压（相邻点只差一格时），只给柱图标值。
            item["label"] = {"show": not line, "position": "top", "fontSize": 10}
        series.append(item)

    x_axis = {"type": "category", "data": cats,
              "axisLabel": {"interval": 0, "rotate": 30 if len(cats) > 12 else 0}}
    y_axis = {"type": "value", "name": spec["unit"]}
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
        "grid": {"left": 64, "right": 32, "top": 64 if title else 24, "bottom": 48},
        "xAxis": x_axis,
        "yAxis": y_axis,
        "series": series,
        "animation": False,               # 🔴 同上
        "backgroundColor": "#fff",
    }
    if palette:
        option["color"] = list(palette)
    return option, ""
