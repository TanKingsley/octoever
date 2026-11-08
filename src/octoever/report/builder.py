"""骨架组装：**平台写标题 / 章节 / 表格 / 缺口，模型只写叙述**（B1c）。

判据（`docs/report-definition-design.md` §7.1）：

* **J1** 同模板跑两遍，章节标题序列逐字一致 —— 本模块的章节只来自 `ReportSpec`，
  取数结果**不参与**章节集合 ⇒ 这条在结构上必然成立。
* **J2** 指标不可见 / 不存在 / 超时 ⇒ 该槽位写「⚠️ 缺数据：<原因>」，
  ⛔ 不写 0、⛔ 不省略章节。
* **J3** 每个 `ok=true` 的槽位都回指来源（`metric` + 口径 `sql`）—— 证据链由
  `SlotResult.to_dict()` 全量带出，⛔ 不靠正文里有没有那行数来推断。

## 本模块刻意**不**做的事

* ⛔ **自己不调用模型**：叙述由调用方注入 `narrative(payload)`（实现在
  `report/narrative.py`）。理由与 `fetch_metric` 同源 —— 判据可以直接构造输入，
  不需要起服务、不需要真模型。
* ⛔ 不查库、不走 HTTP：取数由调用方注入 `fetch_metric`。⇒ 判据可以直接构造输入，
  不需要起服务；也保证"平台只从这里取数"这条**只有一个出口**。
* 画图只通过**注入的** `render_chart(chart, dataset)`（B1c）：数据只来自**该槽位
  自己**的结果（判据 J4），渲染失败只留一行说明，⛔ 不留源码围栏。
* 🔴 **章节标题只来自 `ReportSpec`**：叙述段落里以 `#` 开头的行在
  `narrative.sanitize_paragraph` 就被丢掉；这里也不接受任何"新增章节"的形状。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field, replace

from ..config import settings
from .spec import MetricSlot, ReportSpec, slot_key

logger = logging.getLogger(__name__)

#: 文档里每张表最多展示多少行。报告不是明细导出 —— 全量在「文件」屏与证据链里。
MAX_DOC_ROWS = 50

#: 槽位并发上限。🔴 与设计稿 §4.1「并发 ≤5」一致：再高只是把执行器压垮。
SLOT_CONCURRENCY = 5

#: 🆕 S2：证据链里每个槽位保留**首行**数值快照。
#: 🔴 快照的用途是「上周 1234、本周 1240，变了没有、变了多少」，
#: ⛔ **不是第二份明细** —— 只收首行、最多 12 列，且只收文档里已经展示过的值。
SNAPSHOT_COLUMNS = 12
#: 单个快照单元格的字符上限（一列长文本不该把 `sections_json` 撑爆）。
SNAPSHOT_CELL_CHARS = 64

#: 缺口标记的**逐字前缀**（用户与用例都靠它认"这里没数"）。
GAP_PREFIX = "⚠️ 缺数据："

#: 单个槽位最多并列几个指标。🔴 这是**成本闸**（每个指标 = 一次指标执行器调用），
#: 与 `spec.MAX_SLOTS_PER_REPORT` 同一条理由：无上限的并列会让"多加两个指标"
#: 变成"多等一分钟、最后拿一句笼统的超时"。
#: 超出的**不静默丢**：逐个记成缺口（见 `_one_multi`）。
MAX_METRICS_PER_SLOT = 8

#: `bindings` 里多指标的分隔符。半角/全角逗号与分号都收 —— 中文输入法下
#: 逗号几乎总是全角，只认半角等于让一半用户"绑了 3 个指标却只取第一个"。
_METRIC_SEP_RE = re.compile(r"[,，;；]")


def _split_metrics(raw: str) -> tuple[str, ...]:
    """把 `a,b；c` 切成指标元组（去空白、去空项、保序、去重）。

    ⚠️ 名字里真的带逗号的指标会被切错 —— 但错法**是可见的**：那个切出来的
    假名字在语义库查不到，槽位当场标缺数据，⛔ 不会悄悄换个指标取数。
    """
    out: list[str] = []
    for part in _METRIC_SEP_RE.split(str(raw or "")):
        name = part.strip()
        if name and name not in out:
            out.append(name)
    return tuple(out)


def _snapshot_cell(value):
    """把首行的一个单元格归一成可 JSON 存储、**可跨次比较**的值。

    🔴 数字必须保持数字：变成 `"1234"` 之后，两次运行能不能比"变了多少"
    就取决于它被格式化成了几位小数。`Decimal` 转 `float` —— 执行器
    （`SUM`/`COUNT`）最常回来的就是它。
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return value
    from decimal import Decimal

    if isinstance(value, Decimal):
        return float(value)
    text = str(value)
    return text[:SNAPSHOT_CELL_CHARS] + ("…" if len(text) > SNAPSHOT_CELL_CHARS else "")


def _snapshot_row(columns, rows) -> dict:
    """槽位**首行**的数值快照（S2 ②）。

    ## 三道刻意收窄（都是"证据链不许比文档更细"）

    * **只收首行** —— 多行结果的首行**不代表**这个槽位的结论值；`row_count`
      同时在证据里，读的人据此知道"还有别的行"。
    * **最多 12 列** —— 一张宽表的全部列会把证据链撑成第二份明细导出。
    * **只收已展示的值** —— 传进来的 `columns`/`rows` 已经过码表与脱敏
      （`_apply_code_map` 之后），所以这里存下的每一个值，读者在文档里都看得见。

    空结果 ⇒ `{}`（⛔ 不要写成 `{"ok": true}` 之类的假值：无数据就该看起来无数据）。
    """
    if not rows:
        return {}
    row = rows[0]
    out: dict = {}
    for i, name in enumerate(list(columns)[:SNAPSHOT_COLUMNS]):
        try:
            value = row[i]
        except (IndexError, TypeError):
            break
        out[str(name)] = _snapshot_cell(value)
    return out


@dataclass(frozen=True)
class SlotResult:
    """一个槽位的取数结果 + 证据。`ok=False` 时 `reason` 必非空。"""

    label: str
    ok: bool = False
    metric: str = ""
    sql: str = ""
    columns: tuple[str, ...] = ()
    rows: tuple = ()
    row_count: int = 0
    rls_applied: bool = False
    masked_columns: tuple[str, ...] = ()
    reason: str = ""
    #: 🆕 B1b：`"metric"`（执行器取数）或 `"result"`（引用登记簿里已有结果）。
    kind: str = "metric"
    #: 仅 `kind="result"` 且 `ok=True` 时有值 —— J3 要求"指标回指 metric、
    #: 结果回指 qid"，两者都带 `sql`。
    qid: str = ""
    #: 🆕 B1i：**多指标槽位**的逐指标结果（一个槽位绑了 2 个以上指标时非空）。
    #: 🔴 非空时本层的 `columns` / `rows` / `sql` **一律为空** —— 那些字段只说
    #: "一个结果集"，多指标是 N 个结果集；真数据在 `parts` 里。⛔ 别把它们拼成
    #: 一张大表：不同指标的列与行**没有可比性**，拼出来的表每行都可能配错数。
    #: ⚠️ 追加在最后（位置传参错位是静默的）。
    parts: tuple = ()

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "label": self.label,
            "ok": self.ok,
            "metric": self.metric,
            "qid": self.qid,
            "sql": self.sql,
            "columns": list(self.columns),
            "row_count": self.row_count,
            "rls_applied": self.rls_applied,
            "masked_columns": list(self.masked_columns),
            "reason": self.reason,
            # 🆕 S2 ②：首行数值快照（见 `_snapshot_row`）。多指标槽位在 `parts`
            # 里各带一份 —— 本层的 `rows` 本来就为空。
            "values": _snapshot_row(self.columns, self.rows),
            "parts": [p.to_dict() for p in self.parts],
        }



@dataclass(frozen=True)
class BuildResult:
    markdown: str
    sections: tuple = ()
    #: 🆕 B1c：图表的地址 → PNG 字节。地址就是正文里 `![说明](<地址>)` 那个原串
    #: （`doc_export.image_bytes` 按**地址原样**查）。⛔ 不走 `chart` 围栏 ——
    #: 围栏的数据来自 `ctx.last_query`，一次 run 只有一份，多槽位必然画错（§2.4）。
    images: dict = field(default_factory=dict)
    #: 画不出来的图（`槽位 — 原因`）。进文档的是一行说明，⛔ 不留源码围栏。
    chart_failures: tuple = field(default_factory=tuple)
    #: 替换过 `{period}` 的标题（文件名与证据链都用它，⛔ 调用方别另算一份）。
    title: str = ""
    status: str = "failed"
    ok_count: int = 0
    gap_count: int = 0
    gaps: tuple = field(default_factory=tuple)
    #: 🆕 B1c 叙述：写成了的章节标题（哪几章有模型写的文字）。
    #: 🔴 **追加在最后**（本包纪律：位置传参错位是静默的）。
    narrative_sections: tuple = field(default_factory=tuple)
    #: 🆕 叙述**没写成**的原因（空 = 没出问题）。🔴 调用方必须如实转述：
    #: "报告出了但没有叙述"与"模型没理我们"是两件事，用户该分得清。
    narrative_error: str = ""
    #: 🆕 屏上预览用的逐槽位**数据**（`columns` / `rows` / `chart_key`）。
    #: ⚠️ 与 `sections` 刻意分开：`sections` 是**证据链**（落 `report_runs`），
    #: 那里只存 SQL 不存数据（一是不该把明细塞进证据，二是 RLS 后的行不该被
    #: 另存一份）。只有 `build_report(preview=True)` 才填这里。
    #: 🔴 追加在最后（本包纪律：位置传参错位是静默的）。
    preview: tuple = field(default_factory=tuple)
    #: 🆕 S3 ②：**叙述数值核对**的告警（`章节：数字、数字`）。空 = 没发现问题。
    #: 🔴 这是提示，不是失败：`status` 不因它变化，导出也照常。
    narrative_warnings: tuple = field(default_factory=tuple)
    #: 🆕 批 A：**每一次**叙述 LLM 调用的入参/出参/耗时（落 `report_runs.llm_calls_json`）。
    #: 🔴 位置传参错位是静默的 ⇒ 一律追加在最后。
    llm_calls: tuple = field(default_factory=tuple)
    #: 🆕 批 A：本次**实际生效**的模板快照（落 `report_runs.spec_snapshot_json`）。
    #: ⚠️ 是"跑的时候那一份"，⛔ 不是"现在库里那一份" —— 模板改了以后还要能复核。
    spec_snapshot: dict = field(default_factory=dict)
    #: 🆕 BR-6：**上期对比**的逐槽位结果（`slot` / `column` / `prev` / `cur` /
    #: `delta` / `prev_period` / `prev_run`）。空 = 没有可比的上一次
    #: （签名不同 / 上一份是全缺口 / 同一期跑了两遍）。
    #: 🔴 位置传参错位是静默的 ⇒ 一律追加在最后。
    comparisons: tuple = field(default_factory=tuple)

    def evidence(self, *, report_id: str, version: str, trigger: str) -> dict:
        """落 `report_runs.sections_json` 的形状（§5.1）。"""
        return {
            "report_id": report_id,
            "report_version": version,
            "trigger": trigger,
            "sections": list(self.sections),
        }


def _audited_narrative(fn, sink: list, *, two_pass: bool):
    """把叙述注入口包一层，记下**每一次**模型调用的入参/出参/耗时。

    ⛔ 记账本身绝不许影响叙述：所有采集都在自己的 `try` 里，
    采集失败最多让这一条记录少几个字段。
    ⚠️ 只记**形状与耗时**，⛔ 不记正文（正文已经在报告与 `sections` 里；
    再抄一份进证据链，等于把同一份内容存两遍、且两处会各自过期）。
    """
    mode = "two_pass" if two_pass else "single"

    async def wrapped(payload):
        started = time.perf_counter()
        heads: list[str] = []
        prompt_chars = 0
        try:
            for item in (payload or []):
                if not isinstance(item, dict):
                    continue
                # ⚠️ 载荷的键是**中文**（`build_payload` 给模型看的那份），
                # 不是 `heading` —— 只认英文键会让 `sections` 恒空，
                # 而"审计里每一条都看不出是第几章"是最难自查的一类。
                name = item.get("heading") or item.get("章节") or ""
                if name:
                    heads.append(str(name)[:40])
            prompt_chars = len(json.dumps(payload, ensure_ascii=False, default=str))
        except Exception:  # noqa: BLE001 —— 采集失败⛔ 不影响调用
            pass
        try:
            got = await fn(payload)
        except Exception as e:  # noqa: BLE001 —— 记一笔再原样抛给上层（上层会兜住）
            sink.append({
                "mode": mode, "sections": heads, "prompt_chars": prompt_chars,
                "out_chars": 0,
                "elapsed_ms": int((time.perf_counter() - started) * 1000),
                "ok": False, "error": f"{type(e).__name__}: {e}"[:300],
            })
            raise
        body, why = got if isinstance(got, tuple) and len(got) == 2 else (got, "")
        out_chars = 0
        try:
            if isinstance(body, dict):
                out_chars = sum(len(v) for v in body.values() if isinstance(v, str))
        except Exception:  # noqa: BLE001
            pass
        sink.append({
            "mode": mode, "sections": heads, "prompt_chars": prompt_chars,
            "out_chars": out_chars,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            # 🔴 `why` 非空 = 这一遍**没写成**（超时/解析失败），不是"成功但内容短"。
            "ok": not str(why or ""),
            "error": str(why or "")[:300],
        })
        return got

    return wrapped


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        text = f"{value:.6g}"
    else:
        text = str(value)
    # 表格单元格里的竖线与换行会截断整行 —— 宁可显示成可见的替换字符。
    return text.replace("|", "\\|").replace("\n", " ")


def _code_key(value) -> str:
    """码值 → 查表用的字符串键。`1` / `1.0` / `Decimal('1')` / `"1"` 都归一到 `"1"`。

    🔴 归一是必须的：驱动把 `TINYINT` 读回来是 `int`，但同一份 SQL 换个驱动/聚合
    （`SUM`、`CAST`）就可能是 `Decimal` 或 `float` ⇒ 不归一，码表**部分行命中、部分行
    落成「未登记含义」**，而报告上看着只是"有几个码没登记"。
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value == int(value) else repr(value)
    text = str(value).strip()
    try:
        num = float(text)
    except (TypeError, ValueError):
        return text
    return str(int(num)) if num == int(num) else text


def _apply_code_map(slot, columns, rows):
    """按 `slot.code_map` 把**指定列**的码值换成中文标签（只改展示，不改 SQL）。

    返回 `(columns, rows)` 新元组，入参不动。`code_map` 为空 / 没有匹配列 ⇒ 原样返回
    （列名不匹配**不报错**是刻意的：`apply_override` 改过维度之后，原先那条映射
    自然失效，而模板本身仍然合法）。

    🔴 缺映射的码值渲染成 `3（未登记含义）`。⛔ 不回落裸码：文档里一个孤零零的 `3`
    看起来像个人工标注的编号，读者会当真；标上「未登记含义」才是如实的说法。
    """
    mapping_by_idx: dict[int, dict] = {}
    for i, name in enumerate(columns):
        m = (slot.code_map or {}).get(str(name))
        if isinstance(m, dict) and m:
            mapping_by_idx[i] = m
    if not mapping_by_idx or not rows:
        return columns, rows
    out = []
    for row in rows:
        cells = list(row)
        for i, mapping in mapping_by_idx.items():
            if i >= len(cells) or cells[i] is None:
                continue
            key = _code_key(cells[i])
            cells[i] = mapping.get(key) or f"{key}（未登记含义）"
        out.append(tuple(cells))
    return columns, tuple(out)


def _safe_format(template: str, values: dict) -> str:
    """`{period}` 这类占位符替换；**缺的占位符原样保留**（⛔ 不抛 KeyError）。

    报告是产物，不能被一个没传的占位符整份打断 —— 而原样保留时用户在标题里
    直接看到 `{period}`，比静默清空更容易发现。
    """
    out = []
    i = 0
    while i < len(template):
        j = template.find("{", i)
        if j < 0:
            out.append(template[i:])
            break
        k = template.find("}", j + 1)
        if k < 0:
            out.append(template[i:])
            break
        name = template[j + 1:k]
        out.append(template[i:j])
        out.append(str(values.get(name, template[j:k + 1])))
        i = k + 1
    return "".join(out)


def _slot_time_ranges(items) -> list[str]:
    """本章**自己声明**了时间口径的指标值（`""` / `"default"` 不算）。

    🔴 `"default"` 必须排除：它表示"用指标自己的默认口径"，而默认口径是什么
    平台**不知道**（执行器不回传）—— 列进来反而像"我们核过了"。
    """
    out: list[str] = []
    for kind, _idx, slot, _res in items or ():
        if kind != "m":
            continue
        tr = str(getattr(slot, "time_range", "") or "").strip()
        if tr and tr != "default" and tr not in out:
            out.append(tr)
    return out


def _render_slot(slot, res: SlotResult, max_rows: int = MAX_DOC_ROWS) -> list[str]:
    """一个槽位在文档里的 Markdown（**不含**章节标题）。

    `slot` 只需要 `.required`（指标槽位与结果槽位两者都有）。
    """
    if res.parts:
        # 🆕 B1i：多指标槽位 —— 自己那套摆法（见 `_render_parts`）。
        return _render_parts(slot, res, max_rows)
    if not res.ok:
        # False ⇒ 整块略过（不标红）。缺口仍进证据链，只是不出现在读者眼前。
        return [] if not slot.required else [f"{GAP_PREFIX}{res.reason}", ""]
    lines: list[str] = []
    label = f"**{res.label}**"
    if not res.rows:
        # 🔴 空结果**不等于 0** —— 写 0 是把"这个口径下没有数据"谎报成一个数。
        lines.append(f"- {label}：（该口径下没有数据）")
        lines.append("")
    elif len(res.columns) == 1 and len(res.rows) == 1:
        row = res.rows[0]
        value = row[0] if isinstance(row, (list, tuple)) else row
        lines.append(f"- {label}：{_cell(value)}")
        lines.append("")
    else:
        lines.append("")
        lines.append("| " + " | ".join(_cell(c) for c in res.columns) + " |")
        lines.append("| " + " | ".join("---" for _ in res.columns) + " |")
        shown = res.rows[:max_rows]
        for row in shown:
            cells = row if isinstance(row, (list, tuple)) else [row]
            lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
        lines.append("")
        if res.row_count > len(shown):
            lines.append(f"（共 {res.row_count} 行，文档只列前 {max_rows} 行；"
                         f"完整数据见「文件」屏与运行记录。）")
    if res.rls_applied:
        lines.append("")
        lines.append("> 🔴 已按当前角色的**行级权限**裁剪，⛔ 这不是全量数据。")
    if res.masked_columns:
        lines.append("")
        lines.append("> 🔴 已脱敏列：" + "、".join(res.masked_columns)
                     + "（掩码值不可用于计算）。")
    lines.append("")
    return lines


def _parts_chart_dataset(parts) -> tuple[dict | None, str]:
    """多指标槽位 → 一张「指标对比」结果集。判不了就**说原因**（⛔ 不猜）。

    只接受每个指标都是**单列单行**（一个聚合值）：那是唯一能横向比较的形状。
    有指标回了多行/多列 ⇒ 各指标的维度/行数互不相干，画在同一张图上就是
    把两套口径的轴硬叠在一起。数值口径复用 `chart_spec._to_float`（⛔ 另写一个）。
    """
    from ..utils.chart_spec import _to_float

    ok = [p for p in (parts or ()) if p.ok]
    if not ok:
        return None, "该槽位没有取到数据"
    rows: list[list] = []
    bad: list[str] = []
    for p in ok:
        if len(p.columns) != 1 or len(p.rows) != 1:
            return None, ("多指标槽位里有指标回了多行或多列，"
                          "拼不成一张对比图（一张图只能画一组口径）")
        raw = p.rows[0]
        value = raw[0] if isinstance(raw, (list, tuple)) else raw
        if _to_float(value) is None:
            bad.append(p.metric or p.label)
            continue
        rows.append([p.metric or p.label, value])
    if bad:
        return None, "这些指标不是数值，放不进对比图：" + "、".join(bad[:5])
    if len(rows) < 2:
        return None, "只有一个指标能取到数，构不成对比图"
    return {"columns": ["指标", "值"], "rows": rows}, ""


def _render_parts(slot, res: SlotResult, max_rows: int = MAX_DOC_ROWS) -> list[str]:
    """多指标槽位的正文。🔴 **只有一种拼法**：能拼成一张「指标一览」就拼，拼不了就一人一块。

    拼表的条件收得很窄 —— 每个指标都是**单列单行**（`案件数=120` 这种）。那时
    `| 指标 | 值 |` 一行一个指标，行与行之间不存在"对齐"问题。
    只要有一个指标返回了多行/多列，就**谁也别跟谁拼**：不同指标的列名与行数
    互不相干，硬拼出来的表看着整齐、每一行却可能配错数（本仓最怕的静默错误）。
    """
    ok = [p for p in res.parts if p.ok]
    bad = [p for p in res.parts if not p.ok]
    if not ok:
        # 全部没取到数 ⇒ 与单指标槽位同一套：`required=False` 整块略过。
        return [] if not slot.required else [f"{GAP_PREFIX}{res.reason}", ""]
    lines: list[str] = []
    if all(len(p.columns) == 1 and len(p.rows) == 1 for p in ok):
        head = ok[0].columns[0]
        lines += ["", f"| 指标 | {_cell(head)} |", "| --- | --- |"]
        for p in ok:
            row = p.rows[0]
            value = row[0] if isinstance(row, (list, tuple)) else row
            lines.append(f"| {_cell(p.metric)} | {_cell(value)} |")
        lines.append("")
    else:
        for p in ok:
            # 单块复用单指标槽位的渲染（只借用"一个结果集怎么摆"这段逻辑）。
            # `label` 换成指标名：块与块之间要靠它分辨是谁的数据。
            # ⚠️ 表格形态的块**自己不带名**（`_render_slot` 只在单值/空结果时写
            # `- **label**：…`）⇒ 这里补一行标题，否则两个多行指标并排放着、
            # 读者分不清哪张表是谁的。
            renders_a_table = bool(p.rows) and not (len(p.columns) == 1 and len(p.rows) == 1)
            lines.append("")
            if renders_a_table:
                lines.append(f"**{p.metric}**")
            lines.extend(_render_slot(slot, replace(p, label=p.metric), max_rows))
    if bad:
        # ⛔ 缺的那几个**不许消失**：这张表有一部分是空的，读者必须当场知道。
        # 原因在文末的缺口清单与运行记录里，这里只点名，避免同一句长话重复三遍。
        lines.append("")
        lines.append("> ⚠️ 其中未取到数：" + "、".join(p.metric for p in bad))
        lines.append("")
    return lines


def _resolve_result(heading: str, slot, src_map: dict, by_qid: dict) -> SlotResult:

    """把结果槽位解析成 `SlotResult`。**纯查表**，没有任何兜底取数。"""
    key = slot_key(heading, slot.label)
    # 两种键都收：`章节.槽位`（与 bindings 同形）与裸 `label`（设计稿 §4.1 的写法）。
    # ⛔ 只认逐字相等 —— 不做大小写/空白归一，那是猜。
    qid = src_map.get(key) or src_map.get(slot.label.strip()) or ""
    if not qid:
        return SlotResult(label=slot.label, ok=False, kind="result",
                          reason="未指定来源（sources 里没有这个槽位）")
    entry = by_qid.get(qid)
    if entry is None:
        # 🔴 走到这里的真实情况：模型编了一个不存在的 qid，或引用了登记簿已经让位
        # 的最旧一条（10 条上限）。**恢复过的任务不再走这条路** —— 2026-11-08 起
        # `query_results` 跟着快照走（设计稿 R1 方案 A）；只有**老快照**恢复后仍是空簿。
        # 如实说「不在记录里」，⛔ 不许说成"没有数据"、⛔ 更不许拿别的结果顶。
        return SlotResult(
            label=slot.label, ok=False, kind="result", qid=qid,
            reason=f"结果 {qid} 不在本次会话的查询记录里"
                   "（可能是编号不存在，或该结果已被更新的查询挤出最旧的 10 条）")
    return SlotResult(
        label=slot.label, ok=True, kind="result", qid=qid,
        metric=str(entry.get("metric") or ""),
        sql=str(entry.get("sql") or ""),
        columns=tuple(str(c) for c in (entry.get("columns") or [])),
        rows=tuple(tuple(r) if isinstance(r, (list, tuple)) else (r,)
                   for r in (entry.get("rows") or [])),
        row_count=int(entry.get("row_count")
                      if entry.get("row_count") is not None
                      else len(entry.get("rows") or [])),
        rls_applied=bool(entry.get("rls_applied")),
        masked_columns=tuple(str(c) for c in (entry.get("masked_columns") or [])),
    )


def _preview_slot(slot, res: SlotResult, chart_key: str, max_rows: int) -> dict:
    """预览用的一行槽位（表格 + 图 + 缺口原因）。⛔ 不进证据链。"""
    def _rows(rows, cap: int) -> list:
        return [list(r) for r in list(rows or ())[:cap]]

    def _part(p: SlotResult) -> dict:
        return {
            "metric": p.metric, "ok": p.ok, "reason": p.reason,
            "columns": list(p.columns),
            "rows": _rows(p.rows, MAX_DOC_ROWS),
            "row_count": p.row_count,
        }

    return {
        "label": slot.label,
        "ok": res.ok,
        "reason": res.reason,
        "metric": res.metric,
        "qid": res.qid,
        "columns": list(res.columns),
        "rows": _rows(res.rows, max_rows),
        "row_count": res.row_count,
        # 🔴 多指标槽位与正文同一条口径：**不拼成一张表**（列/行没有可比性）。
        "parts": [_part(p) for p in (res.parts or ())],
        # 空串 = 这个槽位没有图（或图没画出来）。原因在 `chart_failures` 里。
        "chart_key": chart_key,
        # 🆕 批 3：输出形式。前端据此在**只出图**时不再画那张预览表 ——
        # 否则预览看着是"表 + 图"，出件却只有图，两边对不上。
        "output": (getattr(slot, "output", "") or "").strip().lower(),
    }


async def _narrate_two_pass(spec, res_by_sec: list, period, narrative) -> tuple[dict, str]:
    """🆕 S3 ①：**两遍式**叙述。返回 `({章节: 段落}, 错误原因)`。

    第一遍：每个**有数据**的 `narrative=True` 章**单独**调一次，payload 里只有这一章
    （所以模型看不见别章的数 —— 数值核对才成立）。
    第二遍：**综合章**（`narrative=True` 且没有数据槽位的章，如「结论」）单独调一次，
    只看第一遍定稿的正文。⛔ 不给它原始表：再喂一遍表，模型会把同一批数重新组织成
    "新结论"（G1 要治的正是这个）。

    ⚠️ 成本是 N+1 次模型调用（N = 数据章数）。所以它挂在模板开关后面，
    存量模板默认单遍。
    """
    from .narrative import build_combined_payload, build_section_payload

    out: dict[str, str] = {}
    errors: list[str] = []
    data_sections: list[int] = []
    combined_sections: list[int] = []
    for si, sec in enumerate(spec.sections):
        if not sec.narrative:
            continue
        (data_sections if res_by_sec[si] else combined_sections).append(si)

    async def _one(payload: list, heading: str) -> None:
        try:
            got, why = await narrative(payload)
        except Exception as e:      # noqa: BLE001 —— 单章失败⛔ 不许拖垮整份报告
            got, why = {}, f"叙述生成出错（{type(e).__name__}）"
        for k, v in (got or {}).items():
            if isinstance(v, str) and v.strip():
                out[k] = v.strip()
        if why:
            errors.append(f"{heading}：{why}")

    for si in data_sections:
        sec = spec.sections[si]
        await _one([build_section_payload(spec, si, res_by_sec[si], period)], sec.heading)

    # 缺口清单：第二遍没有表，综合章要"如实指出缺口"就只剩这一份来源。
    gaps = [f"{spec.sections[s].heading}.{slot.label}"
            + (f"（指标：{part.metric}）" if getattr(part, "metric", "") else "")
            + f"— {part.reason or '原因未知'}"
            for s, items in enumerate(res_by_sec)
            for _kind, _idx, slot, res in items
            for part in (getattr(res, "parts", ()) or (res,))
            if not getattr(part, "ok", False)]

    for si in combined_sections:
        sec = spec.sections[si]
        if not out:
            # 前面一句都没写成 ⇒ 综合章没有可综合的内容。如实说，⛔ 不让它凭空写。
            errors.append(f"{sec.heading}：前面各章没有写成叙述，综合章无从下笔")
            continue
        await _one([build_combined_payload(spec, si, out, period, gaps)], sec.heading)

    return out, "；".join(errors)


def _as_number(value) -> float | None:
    """快照单元格 → 可比的数。⛔ 布尔不算数（`True` 会被 float() 读成 1）。"""
    import math

    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        v = float(value)
    else:
        text = str(value).strip().replace(",", "")
        if not text:
            return None
        try:
            v = float(text)
        except ValueError:
            return None
    return v if math.isfinite(v) else None


def _compare_slot(key: str, res: SlotResult, previous: dict | None, per) -> dict | None:
    """本次 vs 上一次（**同绑定签名**）**同一列**的对比。比不了就返回 `None`。

    ## 只比"两边都有的那一列、且都是数"

    快照是首行逐列的值（`_snapshot_row`）。列名变了（模板版本不同）、值不是数
    （日期/文本）⇒ **不比**：把两串文字摆成"变化"是编出来的结论。
    多指标槽位（`parts`）也不比 —— 本层没有"一个数"，逐指标比要另开一段形状。

    ## 同一期跑两遍不比

    「上期」和「本期」是同一段区间时，差异只来自数据在自己动，摆出 `+0.0%`
    会让人以为"这期没变"。
    """
    if previous is None or not res.ok or res.parts:
        return None
    prev = previous.get(key)
    if not isinstance(prev, dict):
        return None
    pv = prev.get("values")
    cur = _snapshot_row(res.columns, res.rows)
    if not isinstance(pv, dict) or not pv or not cur:
        return None
    label = str(prev.get("period") or "")
    if label and label == per.title():
        return None
    for col in res.columns:
        if col not in pv:
            continue
        a, b = _as_number(pv.get(col)), _as_number(cur.get(col))
        if a is None or b is None:
            continue
        return {"slot": key, "column": str(col), "prev": a, "cur": b,
                # 🆕 2026-11-04：正文里那一行要印**槽位名**，不是结果列名。
                # 列名是执行细节（表型口径恒为 `metric_value`、SQL 型口径就是用户
                # SQL 里的别名），读者看不懂；只有一槽多列时才需要补列名区分。
                "label": key.split(".", 1)[-1], "n_columns": len(res.columns),
                # 🔴 上期为 0 时**不给百分比**（除零），文档里写明为什么。
                "delta": (None if a == 0 else (b - a) / abs(a) * 100.0),
                "prev_period": label,
                "prev_run": str(prev.get("run_id") or "")}
    return None


def _fmt_num(value: float) -> str:
    text = f"{value:,.4f}".rstrip("0").rstrip(".")
    return text or "0"


def _compare_lines(cmp: dict) -> list[str]:
    """正文里那一行 —— 必须**同时**说清"比的是哪个槽位、上一期是哪期"。

    🔴 名字取**槽位名**（「核心指标」/「分项指标」），⛔ 不取结果列名：
    表型口径的列名恒为 `metric_value`、SQL 型口径是用户 SQL 里的别名
    （2026-11-04 用户报「总览印着 metric_value、分项印着 avg_accounts_per_case」）。
    只有一槽多列时列名才有区分意义，那时补一个括注。
    """
    when = cmp["prev_period"] or "上一次"
    if cmp["delta"] is None:
        move = "上期为 0，不计算变化率"
    else:
        move = f"变化 {cmp['delta']:+.1f}%"
    name = str(cmp.get("label") or cmp["column"])
    col_hint = f"（{cmp['column']}）" if int(cmp.get("n_columns") or 1) > 1 else ""
    return ["", f"（上期对比 · 「{name}」{col_hint}：{when} "
                f"{_fmt_num(cmp['prev'])} → 本次 {_fmt_num(cmp['cur'])}，{move}）"]


async def build_report(spec: ReportSpec, *, bindings: dict | None = None,
                       fetch_metric, title_vars: dict | None = None,
                       results: list | None = None,
                       sources: dict | None = None,
                       render_chart=None, narrative=None,
                       preview: bool = False, period=None,
                       data_range: bool = True,
                       warnings_in_doc: bool = True,
                       previous: dict | None = None,
                       range_window: tuple[str, str] | None = None,
                       metric_time_cols: dict | None = None) -> BuildResult:
    """按模板骨架取数并组装 Markdown + 证据链。

    `fetch_metric(metric, slot) -> dict`：**注入**的取数口。返回 `ok` / `sql` /
    `columns` / `rows` / `row_count` / `rls_applied` / `masked_columns`，
    失败时 `ok=False` 且 `reason` 非空（`"超时"` / 执行器原话）。
    ⚠️ 它**必须**走指标执行器（`/api/v1/metrics/query`）—— 这里不提供第二条取数路径。

    `results` = `ToolCtx.query_results`（B1b 结果登记簿）；`sources` =
    `{槽位 label 或 章节.槽位 : qid}`。🔴 `qid` 找不到 ⇒ 缺口，⛔ **不许**
    拿登记簿里别的结果顶（J7）—— 顶出来的报告每行都是别人的数，文档上看不出来。

    `render_chart(chart, dataset) -> (png|None, why)`：🆕 B1c 注入的画图口。
    `dataset` 只含**该槽位自己**的 `{columns, rows}` —— 这是 J4 的落点：
    调用方⛔ 不许在里面塞"最近一次查询"。传 `None` = 不画图（如导出 md 时，
    正文里放图片地址只会得到一个坏链接）。

    `previous`（🆕 BR-6）：上一次**同绑定签名**运行的逐槽位快照
    （`store.previous_run_for_sig()` 的 `values`）。给了就在每个可比槽位下面加一行
    「上期对比」，⛔ 比不了的不写 —— 那行是给读者判断趋势用的，编出来比没有更糟。

    `range_window`（🆕 批 3d）：计划上存死的统计区间 `(start, end)`。只要槽位**没有**
    自己声明时间口径，就按**这个指标自己的** `time_column`（`metric_time_cols`）
    下发 `{field, start, end}`。🔴 没声明时间列的指标**保持默认口径**（⛔ 拿别人的列
    套上去 = 改口径，且报告上看不出来）—— 建计划时已如实回给用户。

    `narrative(payload) -> (dict[章节: 段落], 错误原因)`：🆕 B1c 注入的叙述口。
    `payload` 的形状见 `narrative.build_payload`（只含 `narrative=True` 的章）。
    🔴 **整份只调用一次**，且在**全部取数完成之后**、正文渲染之前 ——
    `结论` 章要看着前几章的数写。传 `None` = 不要叙述（判据与 md 原文场景）。
    ⚠️ 实现**必须自己吞异常**并返回原因；这里还有一层兜底（见下）。
    """
    bind = {str(k): str(v) for k, v in (bindings or {}).items() if str(v or "").strip()}
    src_map = {str(k): str(v) for k, v in (sources or {}).items() if str(v or "").strip()}
    by_qid = {str(e.get("qid")): e for e in (results or [])
              if isinstance(e, dict) and e.get("qid")}
    # 🆕 S1：期次。`period is None` = **调用方没表态**（老用例/纯结构测试）⇒ 保持
    # 原有 `title_vars` 行为；一旦给了（哪怕是空串）就接管 `{period}`，
    # ⛔ 不再回落「本期」—— 推不出来时标题写「未识别时间区间」。
    from .period import as_period
    per = as_period(period)
    _tv = dict(title_vars or {})
    if period is not None:
        _tv["period"] = per.title()
    title = _safe_format(spec.title_template or spec.name, _tv)

    # ① 先按顺序把每个槽位解析成一次取数任务（或一个缺口）。
    planned: list[tuple[int, int, MetricSlot, str, tuple[str, ...]]] = []
    for si, sec in enumerate(spec.sections):
        for mi, slot in enumerate(sec.metrics):
            key = slot_key(sec.heading, slot.label)
            # 🆕 B1i：一个槽位可以并列多个指标。来源二选一（运行期绑定优先）：
            # ① `bindings` 里写成 `a,b`；② 模板声明 `MetricSlot.metrics`。
            metrics = (_split_metrics(bind.get(key, ""))
                       or _split_metrics(slot.metric)
                       or tuple(m.strip() for m in slot.metrics if str(m or "").strip()))
            planned.append((si, mi, slot, key, metrics))

    # 🆕 2026-11-04：计划里配了统计区间、但**有些指标根本没声明时间列** ⇒ 区间对它们
    # 不生效（`_fetch_one` 只给有 `time_column` 的指标下发窗口）。正文每章都写着
    # 「数据区间：X ~ Y」，不点名就是**用排版说谎**：读者会以为那个数落在这段区间里。
    # ⚠️ 与 `routes_reports._range_unapplied` 同一条判据（那边回给保存/生成回执）；
    #    这里是**文档**那一行，两处都必须说，⛔ 不能只说不做或只做不说。
    _range_ignored: dict[int, list[str]] = {}
    _range_total: dict[int, int] = {}
    if range_window:
        for _si, _mi, _slot, _key, _metrics in planned:
            if not _metrics:
                continue
            _range_total[_si] = _range_total.get(_si, 0) + len(_metrics)
            if str(getattr(_slot, "time_range", "") or "").strip() not in ("", "default"):
                continue        # 槽位自己声明了口径 ⇒ 已有「本章另有指标口径」那一行
            for _m in _metrics:
                if not str((metric_time_cols or {}).get(str(_m), "") or "").strip():
                    _range_ignored.setdefault(_si, []).append(str(_m))

    sem = asyncio.Semaphore(SLOT_CONCURRENCY)
    # 单槽位时限：内层回环读超时 + 余量。🔴 到点标缺口，⛔ 不让一个慢槽位拖死整份报告。
    slot_timeout = float(settings.agent_tool_loopback_timeout) + 5.0

    # 🆕 S2 ①：**本次 `build_report` 内**的指标 memo（同键跨槽位共用）。
    # 🔴 生命周期就是这一个函数调用：⛔ 不许做成模块级缓存 —— 那会把"上一次
    # 请求的数"喂给下一次（数据在变、口径在变，而两次报告都"有数"）。
    memo: dict[str, asyncio.Task] = {}

    async def _fetch_one(slot: MetricSlot, metric: str) -> SlotResult:
        """一个指标一次取数。**单指标与多指标共用** —— 两套取数会慢慢分叉。

        🔴 取数走 memo：**相同的请求体只执行一次**（`runner.metric_memo_key`）。
        失败也进 memo —— 同一份报告里两个槽位对同一条请求给出"一个成功一个失败"
        是最难解释的形状（读者会以为其中一个槽位本身的配置有问题）。
        """
        from .runner import metric_memo_key

        # 🆕 批 3d：计划存了统计区间 ⇒ 该指标**没声明**时间口径时按它自己的
        # `time_column` 下发。槽位自己声明过的（含模板/覆写写的）一律不动。
        eff = slot
        _own = str(getattr(slot, "time_range", "") or "").strip()
        if range_window and _own in ("", "default"):
            _tc = str((metric_time_cols or {}).get(str(metric), "") or "").strip()
            if _tc:
                import dataclasses as _dc

                eff = _dc.replace(slot, time_range={
                    "field": _tc, "start": str(range_window[0]),
                    "end": str(range_window[1])})
        key = metric_memo_key(metric, eff)
        task = memo.get(key)
        try:
            if task is None:
                task = asyncio.ensure_future(fetch_metric(metric, eff))
                memo[key] = task
            # 🔴 `shield`：某个槽位等到超时⛔ 不许把这条**共享**取数取消掉 ——
            # 取消会让后面同键的槽位拿到 `CancelledError`，"一处慢"变成"处处失败"。
            data = await asyncio.wait_for(asyncio.shield(task), timeout=slot_timeout)
        except asyncio.TimeoutError:
            return SlotResult(label=slot.label, metric=metric, ok=False, reason="取数超时")
        except Exception as e:  # noqa: BLE001 —— 单槽位失败⛔ 不许拖垮整份报告
            return SlotResult(label=slot.label, metric=metric, ok=False,
                              reason=f"取数失败：{e}")
        if not isinstance(data, dict):
            return SlotResult(label=slot.label, metric=metric, ok=False,
                              reason="取数服务返回了无法识别的格式")
        if not data.get("ok"):
            return SlotResult(label=slot.label, metric=metric, ok=False,
                              reason=str(data.get("reason") or "未知原因"))
        rows = data.get("rows") or []
        # 🆕 码值 → 标签：在**建 SlotResult 之前**换，⇒ 表格、图表（`render_chart`
        # 拿的就是这份 `columns/rows`）、预览、叙述看到的是同一份内容。
        # ⚠️ `sql` 不动：证据链里留的仍是真实取数语句。
        columns, rows = _apply_code_map(
            slot,
            tuple(str(c) for c in (data.get("columns") or [])),
            tuple(tuple(r) if isinstance(r, (list, tuple)) else (r,) for r in rows),
        )
        return SlotResult(
            label=slot.label, ok=True, metric=metric,
            sql=str(data.get("sql") or ""),
            columns=columns,
            rows=rows,
            row_count=int(data.get("row_count") if data.get("row_count") is not None else len(rows)),
            rls_applied=bool(data.get("rls_applied")),
            masked_columns=tuple(str(c) for c in (data.get("masked_columns") or [])),
        )

    async def _one_multi(slot: MetricSlot, metrics: tuple[str, ...]) -> SlotResult:
        """并列多个指标 ⇒ 一个槽位、N 个结果集（`parts`）。⛔ 不合并成一张大表。"""
        kept = metrics[:MAX_METRICS_PER_SLOT]
        dropped = metrics[MAX_METRICS_PER_SLOT:]
        parts = list(await asyncio.gather(*[_fetch_one(slot, m) for m in kept]))
        # 超出上限的**不静默丢**：逐个记成缺口，用户能看见自己少设了什么。
        parts += [SlotResult(label=slot.label, metric=m, ok=False,
                             reason=f"超过单槽位指标上限（{MAX_METRICS_PER_SLOT} 个），未取数")
                  for m in dropped]
        bad = [p for p in parts if not p.ok]
        return SlotResult(
            label=slot.label,
            ok=any(p.ok for p in parts),
            # `metric` 留空：这里没有"一个"指标；真值逐个在 `parts[*].metric`。
            metric="",
            reason="；".join(f"{p.metric}：{p.reason}" for p in bad),
            parts=tuple(parts),
        )

    async def _one(slot: MetricSlot, key: str, metrics: tuple[str, ...]) -> SlotResult:
        if not metrics:
            return SlotResult(label=slot.label, ok=False, reason="未绑定指标")
        async with sem:
            if len(metrics) == 1:
                # ⚠️ 单指标走**原样**这条路：返回值必须与 B1i 之前逐字段一致。
                return await _fetch_one(slot, metrics[0])
            return await _one_multi(slot, metrics)

    # `asyncio.gather` **保序**：结果按 `planned` 的顺序返回 ⇒ 章节/槽位顺序不随调度变。
    try:
        results = await asyncio.gather(*[_one(s, k, m) for _, _, s, k, m in planned])
    finally:
        # 🔴 memo 的**收尾**：被 `shield` 放生的（超时后仍在跑的）取数在这里取消。
        # 带着一个还在跑的请求离开本函数，就等于把"上一次的数"留给下一次。
        for _task in memo.values():
            if not _task.done():
                _task.cancel()
    by_key = {(si, mi): r for (si, mi, _, _, _), r in zip(planned, results)}

    # ② 先把每个槽位的结果算出来（顺序 = 模板顺序，⛔ 不按完成顺序）。
    #    🔴 先算完再做叙述：`结论` 章要看着**全部**章节的数写，逐章边算边写做不到。
    res_by_sec: list[list[tuple[str, int, object, SlotResult]]] = []
    for si, sec in enumerate(spec.sections):
        items: list[tuple[str, int, object, SlotResult]] = [
            ("m", mi, slot, by_key[(si, mi)]) for mi, slot in enumerate(sec.metrics)]
        items += [("r", ri, slot, _resolve_result(sec.heading, slot, src_map, by_qid))
                  for ri, slot in enumerate(sec.results)]
        res_by_sec.append(items)

    # ②b 🆕 B1c：叙述 —— **一次**调用覆盖所有 narrative=True 的章（设计稿 §4.1 ④）。
    narratives: dict[str, str] = {}
    narrative_error = ""
    two_pass = bool(getattr(spec, "enable_two_pass_narrative", False))
    llm_calls: list[dict] = []
    if narrative is not None:
        # 🔴 包在**这里**而不是两个调用点各包一次：两遍式与单遍式走的是同一个注入口，
        # 包在这儿两条路自动都记到；包在调用点就要写两遍，迟早漏一条。
        narrative = _audited_narrative(narrative, llm_calls, two_pass=two_pass)
    if narrative is not None and any(s.narrative for s in spec.sections):
        from .narrative import build_payload
        try:
            if two_pass:
                # 🆕 S3 ①：逐章隔离 + 综合章单独一遍。
                narratives, narrative_error = await _narrate_two_pass(
                    spec, res_by_sec, period, narrative)
            else:
                narratives, narrative_error = await narrative(
                    build_payload(spec, res_by_sec, period))
        except Exception as e:      # noqa: BLE001 —— 叙述失败⛔ 不许拖垮整份报告
            narratives, narrative_error = {}, f"叙述生成出错（{type(e).__name__}）"
        # 🔴 **不信任注入口的返回值**：只收本模板里 `narrative=True` 的章、只收非空字符串。
        # 真实实现在 `narrative.parse_narrative` 已经筛过一遍；这里是第二道 ——
        # 这道在"将来换个注入口忘了筛"时仍然成立，而漏掉的形态是**多出一章未知标题**。
        wanted = {s.heading for s in spec.sections if s.narrative}
        narratives = {k: v.strip() for k, v in (narratives or {}).items()
                      if k in wanted and isinstance(v, str) and v.strip()}
        if narrative_error:
            logger.warning("[report] %s 的叙述没有写成：%s", spec.id, narrative_error)

    # 🆕 S3 ②：逐章**数值核对**（🔴 只告警，⛔ 不阻断导出）。
    # ⚠️ 只在两遍式下跑：单遍式 payload 含**全部**章节，模型在一章里引用另一章的数很常见，
    # 逐章核对会大面积误报；而「存量模板关掉开关 ⇒ 旧行为逐字节不变」也要求它不能改旧输出。
    narrative_warnings: list[str] = []
    if two_pass and narratives:
        from .narrative_check import allowed_values, suspicious_numbers
        for si, sec in enumerate(spec.sections):
            para = narratives.get(sec.heading)
            if not para or not res_by_sec[si]:
                # 综合章**没有自己的数**（它引用的是别章）⇒ 按本章数据核会全是误报。
                continue
            bad = suspicious_numbers(
                para, allowed_values([r for *_x, r in res_by_sec[si]]), per.line())
            if bad:
                narrative_warnings.append(f"{sec.heading}：{'、'.join(bad)}")

    # ③ 组装正文 + 证据链（两处都按模板顺序，⛔ 不按完成顺序）。
    lines: list[str] = [f"# {title}", "", f"> 报告模板：{spec.name}（v{spec.version}）"]
    if period is not None:
        # 🆕 S1：**标题之外**再写一行。标题里的期次可能只是一个标签（「第43周」），
        # 读者要换算；这一行给的是可以直接对账的区间。
        lines.append(f"> 报告期：{per.line()}")
    lines.append("")
    sections: list[dict] = []
    preview_sections: list[dict] = []
    # 🆕 BR-6：上期对比（`previous` 是**签名相同**那一份的逐槽位快照）。
    # 两种形状都收：`store.previous_run_for_sig()` 的返回（带 `values`），
    # 或者直接一份「槽位键 → 快照」的映射（判据/测试里好写）。
    prev_map = None
    if isinstance(previous, dict):
        _inner = previous.get("values")
        prev_map = _inner if isinstance(_inner, dict) else previous
    comparisons: list[dict] = []
    images: dict = {}
    chart_failures: list[str] = []
    ok_count = gap_count = 0
    gaps: list[str] = []

    async def _chart_lines(slot, res: SlotResult, key: str) -> tuple[list[str], bool, str]:
        """槽位自己的那张图。🔴 数据**只**来自这个槽位的结果（判据 J4）。

        `key` 同时是正文里的图片地址与 `images` 的键（`doc_export.image_bytes`
        按**地址原样**查），⛔ 不要分别生成两套。

        🆕 批 3：返回 `(正文, 画出来没有, 没画出来的原因)` —— 「只出图」那一档
        画不出来时要**回落表格**，而回落的原因必须能写出来（⛔ 只留一个空标题）。
        """
        if render_chart is None:
            return [], False, "平台未启用图表渲染"
        if not res.ok:
            return [], False, "该槽位没有取到数据"
        if res.parts:
            # 🆕 批 3b：多指标槽位 ⇒ **按指标名画对比图**（一个指标一根柱）。
            # 只在每个指标都是"单列单行"时成立：一旦有指标回了多行/多列，
            # 它们的维度与行数互不相干，硬拼出来的图会把两套口径画在同一根轴上。
            dataset, why = _parts_chart_dataset(res.parts)
            if dataset is None:
                chart_failures.append(f"{slot.label} — {why}")
                return [], False, why
            # 🆕 2026-11-04：多指标槽位的数据形状是**确定的**（`指标 / 值` 两列）
            # ⇒ 不需要模板声明图型也能画。原来「没声明 `chart` 就退出」那一句在
            # parts 分支**之前**，于是「再绑一个指标会按指标名做对比图」这条屏上
            # 承诺**一次也没兑现过**：绑多个指标 + 只出图 ⇒
            # 「图表未能生成：槽位没有声明图型或分组维度，已改用表格」。
            # 这里只补**默认值**（`auto` ⇒ 单一数值列 + 一个分类列 ⇒ 柱状对比图），
            # 模板若声明了 `chart` 就一个字节都不改。
            chart = dict(slot.chart) if slot.chart else {"auto": True}
        else:
            if not slot.chart:
                return [], False, "槽位没有声明图型或分组维度"
            chart = dict(slot.chart)
            dataset = {"columns": list(res.columns),
                       "rows": [list(r) for r in res.rows]}
        try:
            png, why = await render_chart(chart, dataset)
        except Exception as e:              # noqa: BLE001 —— 一张图不该拖垮整份报告
            png, why = None, f"图表渲染出错（{type(e).__name__}）"
        if not png:
            # ⚠️ 只留一行说明：⛔ 不留源码围栏 —— 围栏的数据来自 `ctx.last_query`，
            # 一次 run 只有一份，多槽位必然画成别人的数（§2.4）。
            chart_failures.append(f"{slot.label} — {why or '原因未知'}")
            return [f"（图表未能生成：{why or '原因未知'}）", ""], False, why or "原因未知"
        images[key] = png
        return [f"![{slot.label}]({key})", ""], True, ""

    for si, sec in enumerate(spec.sections):
        lines.append(f"## {sec.heading}")
        lines.append("")
        if period is not None and data_range:
            # 🆕 S1：**每章**都写数据区间（判据 ②）—— 读者不该为了知道
            # "这一章的数覆盖哪段"往回翻到标题页。
            # ⚠️ 槽位自己声明了 `time_range` 时**另外点名**：那时本章的数
            # 并不落在报告期里，只写报告期就是错的。
            _own = _slot_time_ranges(res_by_sec[si])
            _line = f"> 数据区间：{per.line()}"
            if _own:
                _line += "；本章另有指标口径：" + "、".join(_own)
            _miss = _range_ignored.get(si) or []
            if _miss:
                _all = len(_miss) >= _range_total.get(si, 0)
                _who = "本章指标" if _all else f"本章有 {len(_miss)} 个指标"
                # 点名到 id：读者要能回绑定页找它（与缺口行同一个口径）。
                _line += (f"；{_who}未声明时间列，未按该区间取数"
                          f"（{'、'.join(_miss)}）")
            lines.append(_line)
            lines.append("")
        slot_dicts = []
        preview_slots: list[dict] = []
        for kind, idx, slot, res in res_by_sec[si]:
            slot_dicts.append(res.to_dict())
            # 🆕 B1i：多指标槽位**按每个指标**计数（`ok_count + gap_count` = 实际
            # 取了多少个指标），⛔ 不能按槽位算 —— 4 个指标里挂了 3 个还记成
            # "1 个槽位成功"，整份报告会显示「全部成功」。
            for part in (res.parts or (res,)):
                if part.ok:
                    ok_count += 1
                    continue
                gap_count += 1
                # 🔴 缺口行必须带上**指标名**（2026-10-28）：槽位 label 是模板里的
                # 占位名（「分项指标」），光看它用户不知道该去修哪个指标 ——
                # 实际发生过一次「该指标未配置默认表」而屏上只写着「分项.分项指标」。
                # 名字为空（未绑定 / 结果槽位）时不加，免得写成空的 `（）`。
                gap_at = slot_key(sec.heading, slot.label)
                if part.metric:
                    gap_at += f"（指标：{part.metric}）"
                gaps.append(f"{gap_at} — {part.reason}")
            # 🆕 B1b：结果槽位**不取数、不调执行器**，只按 qid 从登记簿里取
            # （上限按槽位自己的 `max_rows`）。
            cap = MAX_DOC_ROWS if kind == "m" else slot.max_rows
            # 🆕 批 3：输出形式。`""`/未知值 = 跟随（= 历史行为：表 + 图）。
            output = (getattr(slot, "output", "") or "").strip().lower()
            if output not in ("both", "chart", "table"):
                output = ""
            want_table = output != "chart"
            want_chart = output != "table"
            chart_key = f"chart:report:{si}.{kind}{idx}"
            chart_body, drew, chart_why = ([], False, "")
            if want_chart:
                chart_body, drew, chart_why = await _chart_lines(slot, res, chart_key)
            if want_table:
                lines.extend(_render_slot(slot, res, max_rows=cap))
                lines.extend(chart_body)
            elif drew:
                lines.extend(chart_body)
            else:
                # 「只出图」但没画出来 ⇒ **回落表格** + 如实说明（⛔ 只留一个空标题）。
                lines.append(f"（图表未能生成：{chart_why}，已改用表格）")
                lines.append("")
                lines.extend(_render_slot(slot, res, max_rows=cap))
            # 🆕 BR-6：同一绑定签名的上一次 → 这一行「上期对比」。
            cmp = _compare_slot(slot_key(sec.heading, slot.label), res, prev_map, per)
            if cmp:
                lines.extend(_compare_lines(cmp))
                comparisons.append(cmp)
            if preview:
                # 图没画出来时 `chart_key` 置空 —— 前端据此显示"这槽位没有图"，
                # 而不是拿一个指向不存在图片的地址去请求。
                ps = _preview_slot(
                    slot, res, chart_key if chart_key in images else "", cap)
                # ⚠️ 只在**真比得了**时给这个键：`None` 与"没这键"在屏上是两句话
                # （前者是"比过了、比不了"，后者是"根本不是在比"）。
                if cmp:
                    ps["compare"] = cmp
                preview_slots.append(ps)
        # 🆕 B1c：叙述放在**本章数据之后**（人可以拿表格核对它说的话）。
        para = (narratives.get(sec.heading) or "").strip()
        if sec.narrative and para:
            lines.extend(para.splitlines())
            lines.append("")
        elif sec.narrative and narrative is not None and not slot_dicts:
            # 只有叙述、没有数据的章（如「结论」）没写成 ⇒ 必须留一句话，
            # ⛔ 别在文档里留一个空标题（读者会以为那是排版错误）。
            reason = narrative_error or "模型没有为这一章写内容"
            lines.append(f"（叙述未能生成：{reason}）")
            lines.append("")
        sections.append({"heading": sec.heading, "slots": slot_dicts})
        if preview:
            # 🆕 2026-11-04：示意图**单独给一格**（`diagram` = mermaid 源码）。
            # 🔴 预览屏不能把源码当正文原样显示：那边用 `v-mermaid` 就地画成图，
            # 画不出来才回落成代码块（`lib/mermaid.js` 的既有行为）。
            from .narrative import split_diagram

            prose, diagram = split_diagram(para)
            preview_sections.append({"heading": sec.heading,
                                     "narrative": prose.strip(),
                                     "diagram": diagram,
                                     "slots": preview_slots})

    if gaps:
        lines.append("---")
        lines.append("")
        lines.append("⚠️ 本报告有缺口：" + "；".join(gaps))
        lines.append("")

    if narrative_warnings and warnings_in_doc:
        # 🔴 写在**缺口之后**、独立成块：这不是"报告缺了东西"，是"叙述里可能有人编的数"。
        # 🆕 批 5：`warnings_in_doc=False`（导出配置选「仅页面」）⇒ 这一块**不进文档**，
        # 但 `built.narrative_warnings` 照旧返回（页面/审计详情看得见）。
        # ⛔ 不删段落、不重写、不阻断 —— 读者按表格为准，平台不替他做决定。
        lines.append("---")
        lines.append("")
        lines.append("⚠️ 叙述核对：下列数字在本章数据里找不到出处"
                     "（可能是模型自行计算或引入的），请以表格为准："
                     + "；".join(narrative_warnings))
        lines.append("")

    total = ok_count + gap_count
    status = "ok" if gap_count == 0 else ("partial" if ok_count else "failed")
    # 🆕 批 A：运行时**生效**的模板快照。只收判据要用的那几项 + 章节骨架
    # （槽位只留 label：`apply_override` 是按同名继承的，label 足以复核"当时绑的是谁"）。
    spec_snapshot = {
        "id": spec.id,
        "name": spec.name,
        "version": spec.version,
        "title_template": spec.title_template,
        "format": spec.format,
        "layout": str(getattr(spec, "layout", "") or ""),
        "visual": str(getattr(spec, "visual", "") or ""),
        "cover": bool(getattr(spec, "cover", None)),
        "enable_two_pass_narrative": bool(
            getattr(spec, "enable_two_pass_narrative", False)),
        "requires_modules": list(getattr(spec, "requires_modules", ()) or ()),
        "sections": [{
            "heading": sec.heading,
            "narrative": bool(sec.narrative),
            "narrative_hint": sec.narrative_hint,
            "diagram": bool(sec.diagram),
            "slots": [m.label for m in sec.metrics],
            "results": [str(getattr(r, "label", "") or "") for r in sec.results],
        } for sec in spec.sections],
    }
    return BuildResult(
        markdown="\n".join(lines).strip() + "\n",
        sections=tuple(sections),
        images=images,
        chart_failures=tuple(chart_failures),
        title=title,
        status=status if total else "failed",
        ok_count=ok_count,
        gap_count=gap_count,
        gaps=tuple(gaps),
        narrative_sections=tuple(narratives),
        narrative_error=narrative_error,
        narrative_warnings=tuple(narrative_warnings),
        preview=tuple(preview_sections),
        llm_calls=tuple(llm_calls),
        spec_snapshot=spec_snapshot,
        comparisons=tuple(comparisons),
    )
