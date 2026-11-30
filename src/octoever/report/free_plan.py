"""自由生成（不选模板）—— 「目标卡 ⇒ 章节树」的规划与装配。

设计稿：`docs/report-free-generation-design.md`。用户 2026-10-31 拍板开做。

## 它和「按模板生成」差在哪

按模板那条路，章节与槽位是**平台写死的**（`report/spec.py` 的注册表），运行期只
解决「槽位绑哪条指标」。这条路相反：用户只填**最小目标卡**（给谁看 / 支撑什么决策 /
时间范围），章节与指标由模型**现场规划** —— 所以它必须多一步 `plan_report()`，
并且规划结果要在这里被**逐条校验**之后才能变成 `ReportSpec`。

## 三条红线（每条都是本仓既有的）

1. **⛔ 不让模型写 SQL、⛔ 不让它编指标**：清单里下发的是 `id / 名称 / 类别 / 定义`，
   `expr` / `sql_text` / `default_filter` **一律不下发**（同
   `routes_metrics._LIST_FIELDS` 的口径）。模型回来的 `metric` 必须**逐字**命中
   本次下发的 id，命中不了的**丢掉并如实回报**（`unresolved`），⛔ 不"就近猜一个"。
2. **槽位空是合法结果**：规划出来的章可以没有槽位（纯文字章）；取数时缺数就标
   「缺数据」，⛔ 写 0。这一条由 `builder` 负责，本模块只保证**不因为缺指标就删章**。
3. **时间只在指标声明了 `time_column` 时才真的收窄**：没声明的指标**保持它自己的
   默认口径**，并在 `notes` 里如实说明 —— 悄悄给它套一个时间范围等于改口径，
   而报告上看不出来（`report/period.py` 模块头那段讲的就是这件事）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import date, datetime, timedelta

logger = logging.getLogger(__name__)

#: 章节数的上下界。⛔ 下限不是"至少 3 章才好看"，而是**少于 3 章就不要走这条路**
#: （那时用一份现成模板更省事，也让"自由生成"这个名字不至于名不副实）。
FREE_MIN_SECTIONS = 3
FREE_MAX_SECTIONS = 6
#: 每章最多几个槽位。超过就丢，别让一章塞成一张全量表。
FREE_MAX_SLOTS = 4
#: 目标卡各字段的长度上限（与前端 `maxlength` 同一组数）。
FREE_MAX_DECISION_CHARS = 200
FREE_MAX_PROMPT_CHARS = 400
FREE_MAX_HEADING = 24
FREE_MAX_SLOT_LABEL = 16
FREE_MAX_TITLE = 40
#: 进提示词的指标条数上限。指标多时**按类别截断**并在 `notes` 里说清截断，
#: ⛔ 不静默截（模型会觉得"就这些"，于是漏掉本该用的口径）。
FREE_MAX_METRICS = 120
#: 规划那一次模型调用的时限。与叙述同一个量级（`narrative.NARRATIVE_TIMEOUT_S`）：
#: HTTP 那条路在等一个请求，反代 60s 就断了。
PLANNER_TIMEOUT_S = 45.0


def planner_timeout() -> float:
    """规划时限：平台配置 › 智能调度 › 报告链（**调用时现读** ⇒ 改完即生效）。

    常量只是默认档/兜底；配置缺字段或写成 ≤0 时回落，⛔ 不抛。
    """
    from ..config import settings

    try:
        value = float(settings.agent_report_planner_timeout)
    except Exception:  # noqa: BLE001 —— 读配置不该让一次规划失败
        return PLANNER_TIMEOUT_S
    return value if value > 0 else PLANNER_TIMEOUT_S

#: 🆕 2026-11-04 **参考报告**（用户上传一份既有报告，照着长）。
#: 🔴 只把**提纲**喂给规划器：全文会顶掉指标清单、让每次规划都贵一截，而上传件里的
#: **数字一律不采信**（数字必须从本空间数据重算）⇒ 每节留一句就够。
FREE_MAX_REFERENCE_CHARS = 6000
FREE_MAX_REFERENCE_HEADINGS = 40
_FREE_REF_SECTION_CHARS = 120
_FREE_REF_OPENING_CHARS = 240
_FREE_REF_HEADING_CHARS = 40

#: 提纲里哪些行算「章节标题」。⛔ 不做 NLP：上传件是 Word/PDF 转出来的纯文本，
#: 没有样式信息，只能认出最常见的编号写法；认不出时**如实退回开头原文**。
_REF_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s+\S"
    r"|第[一二三四五六七八九十百零〇0-9]{1,4}[章节篇部]"
    r"|[一二三四五六七八九十]{1,3}[、．.]\s*\S"
    r"|（[一二三四五六七八九十]{1,3}）"
    r"|\d{1,2}[、．)]\s*\S)"
)

#: 允许的时间范围键。⛔ 空串不是合法值 —— 调用方必须明确选一个。
RANGES = ("week", "month", "last_quarter", "custom")


class FreePlanError(ValueError):
    """规划结果不可用（给人看的原因在 `str(e)`）。"""


# ═══════════════════════════════════════════════════════════
#  时间范围
# ═══════════════════════════════════════════════════════════

def period_of(range_key: str, from_: str = "", to: str = "",
              today: date | None = None):
    """把界面上的四个药丸换成 `Period`。

    `week` / `month` / `last_quarter` 取的是**上一个完整周期**（与
    `period.derive_from_cron` 同一口径：日报告上一自然日、周报告上一自然周）——
    用户点「本周」时看到的那份报告，数字要能引用，就不能只覆盖到"今天为止的半天"。
    """
    from .period import Period

    key = str(range_key or "").strip()
    day = today or datetime.now().date()      # noqa: DTZ005 —— 与 cron 匹配口径一致
    if key == "custom":
        s, e = str(from_ or "").strip()[:10], str(to or "").strip()[:10]
        for v, what in ((s, "开始日期"), (e, "结束日期")):
            if not _iso_ok(v):
                raise FreePlanError(f"{what}要是 YYYY-MM-DD")
        if s > e:
            raise FreePlanError("开始日期晚于结束日期")
        return Period(label="", start=s, end=e, source="manual")
    if key == "week":
        end = day - timedelta(days=1)
        start = end - timedelta(days=6)
        year, week, _ = start.isocalendar()
        return Period(label=f"{year}年第{week}周", start=start.isoformat(),
                      end=end.isoformat(), source="manual")
    if key == "month":
        last = day.replace(day=1) - timedelta(days=1)
        start = last.replace(day=1)
        return Period(label=f"{start.year}年{start.month}月", start=start.isoformat(),
                      end=last.isoformat(), source="manual")
    if key == "last_quarter":
        q_first_month = ((day.month - 1) // 3) * 3 + 1
        prev_end = date(day.year, q_first_month, 1) - timedelta(days=1)
        start = date(prev_end.year, ((prev_end.month - 1) // 3) * 3 + 1, 1)
        q = (start.month - 1) // 3 + 1
        return Period(label=f"{start.year}年第{q}季度", start=start.isoformat(),
                      end=prev_end.isoformat(), source="manual")
    raise FreePlanError(f"时间范围不认识：{key or '（空）'}（可用：{list(RANGES)}）")


def _iso_ok(text: str) -> bool:
    try:
        datetime.strptime(text, "%Y-%m-%d")      # noqa: DTZ007
        return True
    except ValueError:
        return False


# ═══════════════════════════════════════════════════════════
#  给模型的指标清单
# ═══════════════════════════════════════════════════════════

def visible_metrics(tenant_id: str, role: str) -> list:
    """当前角色**可见**的指标对象（与 `GET /metrics` 同一套可见性判据）。

    🔴 复用 `routes_metrics` 里那两个私有函数，⛔ 不在这里重写一遍 ——
    可见性判据写两份必然漂：列表里还有、规划时没有，模型就会编一个"看起来存在"的 id。
    """
    from ..api.routes_metrics import _metric_columns_visible
    from ..semantic.store import SemanticStore

    store = SemanticStore(tenant_id)
    store.ensure_loaded()
    out = []
    for metric in store.metrics:
        if not getattr(metric, "visible_to")(role):
            continue
        if not _metric_columns_visible(metric, tenant_id=tenant_id, role=role):
            continue
        out.append(metric)
    out.sort(key=lambda m: ((getattr(m, "category", "") or ""), (getattr(m, "name", "") or ""),
                            (getattr(m, "id", "") or "")))
    return out


def metric_dims(metric) -> dict:
    """一条指标**能挂哪些分组维度**。清单下发与 `build_plan` 校验**共用这一份**。

    返回 `{"group": [列…], "time": 时间列, "additive": 能否加总, "sql": 是否 SQL 型}`。

    🔴 SQL 型指标一个维度都不给：执行器对外挂维度直接 400
    （`routes_metrics._sql_metric_sql`：「分组请写在 SQL 里」）。把它列进清单
    ⇒ 规划器一挂就整槽丢掉，而模型看不出为什么。
    🔴 `additive` 只看 `COUNT` / `SUM` 开头：饼图表达的是"构成"，平均值/比率
    画成饼等于**换个口径讲数**。判不出来就按不可加总处理（⛔ 不猜）。
    """
    from ..api.routes_metrics import _source_kind

    if _source_kind(metric) == "sql":
        return {"group": [], "time": "", "additive": False, "sql": True}
    group = [str(c).strip() for c in (getattr(metric, "group_columns", None) or [])
             if str(c).strip()]
    expr = str(getattr(metric, "expr", "") or "").strip().upper()
    return {
        "group": group,
        "time": str(getattr(metric, "time_column", "") or "").strip(),
        "additive": expr.startswith("COUNT(") or expr.startswith("SUM("),
        "sql": False,
    }


def extract_outline(text: str) -> tuple[str, dict]:
    """参考报告的全文 → **提纲**（标题 + 每节开头一句）。返回 `(提纲, 统计)`。

    🔴 纯启发式，⛔ 不调模型：解析出来的是 Word/PDF 的纯文本，没有标题样式，
    只能按 `一、` / `1.` / `（一）` / `#` 这类编号认。**认不出来就如实退回开头原文**，
    并在 `info["headings"] == 0` 里说出来 —— ⛔ 假装"没有章节"或静默丢内容。

    🔴 提纲里的**数字仍然会进提示词** —— 那是原文摘录，不是我们采信的数；
    规划器那边用系统提示词明确挡住"照抄数字/口径"，取数仍只认指标库。
    """
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.strip() for ln in raw.split("\n")]
    lines = [ln for ln in lines if ln]
    empty = {"chars_in": len(raw), "chars_out": 0, "headings": 0, "truncated": False}
    if not lines:
        return "", empty

    blocks: list[tuple[str, list[str]]] = []
    heading, body = "", []
    for ln in lines:
        if len(ln) <= _FREE_REF_HEADING_CHARS and _REF_HEADING_RE.match(ln):
            blocks.append((heading, body))
            heading, body = ln, []
        else:
            body.append(ln)
    blocks.append((heading, body))

    truncated = False
    out: list[str] = []
    opening = [b for b in blocks[0][1] if b]
    if opening:
        out.append("（开头）" + " ".join(opening)[:_FREE_REF_OPENING_CHARS])

    headings = 0
    for head, chunk in blocks[1:]:
        headings += 1
        if headings > FREE_MAX_REFERENCE_HEADINGS:
            truncated = True
            break
        snippet = " ".join(chunk)[:_FREE_REF_SECTION_CHARS]
        out.append(f"【{head}】{snippet}")
    if not headings:
        out = ["（未识别出章节标题，以下是原文开头）",
               " ".join(lines)[:FREE_MAX_REFERENCE_CHARS]]

    outline = "\n".join(out)
    if len(outline) > FREE_MAX_REFERENCE_CHARS:
        outline = outline[:FREE_MAX_REFERENCE_CHARS]
        truncated = True
    return outline, {"chars_in": len(raw), "chars_out": len(outline),
                     "headings": headings, "truncated": truncated}


def render_catalog(metrics: list) -> tuple[str, list, str]:
    """指标清单 → 提示词里的那几行。返回 `(文本, 实际下发的对象, 截断说明)`。

    ⛔ `expr` / `sql_text` / `default_filter` 不进这里：它们是执行细节，
    一旦进了提示词，模型就会照着写"看起来对"的表达式（本仓有过这条教训）。
    🆕 维度列名**进**这里（`metric_dims`）：规划器要挂 `group_by` 就必须知道
    哪几列真的能用 —— 让它猜列名，回来的一定是编的。
    """
    picked = list(metrics)[:FREE_MAX_METRICS]
    lines = []
    for m in picked:
        bit = [f"- `{getattr(m, 'id', '')}`", str(getattr(m, "name", "") or "")]
        cat = str(getattr(m, "category", "") or "").strip()
        if cat:
            bit.append(f"[{cat}]")
        definition = str(getattr(m, "definition", "") or "").strip()
        if definition:
            bit.append("：" + definition[:60])
        line = " ".join(bit)
        dims = metric_dims(m)
        tail = []
        if dims["time"]:
            tail.append(f"时间列 {dims['time']}")
        if dims["group"]:
            shown = dims["group"][:8]
            more = "等" if len(dims["group"]) > len(shown) else ""
            tail.append(f"可分组 {'、'.join(shown)}{more}")
        if tail:
            line += "；" + "，".join(tail)
        lines.append(line)
    note = ""
    if len(metrics) > len(picked):
        note = (f"指标太多，只把前 {len(picked)} 条给规划器（共 {len(metrics)} 条）——"
                "规划可能漏掉清单外的口径")
    return "\n".join(lines), picked, note


# ═══════════════════════════════════════════════════════════
#  提示词 + 解析
# ═══════════════════════════════════════════════════════════

_PLANNER_SYSTEM = """你是报告的规划器。你**只输出一个 JSON 对象**，不要解释、不要代码围栏。

形状：
{"title": "报告标题（≤20 字）",
 "sections": [
   {"heading": "章节名（≤12 字）",
    "intent": "这一章要回答什么（一句话）",
    "slots": [{"label": "这一行在报告里显示的名字（≤10 字）", "metric": "指标 id"}]}
 ]}

硬性要求（违反任何一条，整份规划作废）：
1. 章节 3~6 个；每章槽位 0~4 个。没有合适指标的章可以 slots 为空 —— 那种章会写成文字章。
2. `metric` 必须**逐字**等于下面清单里的一个 id。⛔ 不许编造、⛔ 不许改写、⛔ 不许写指标名。
3. ⛔ 不要写 SQL、不要写表达式、不要写取数口径 —— 那是执行层的事。
4. 章节顺序按「读者关心什么」排，不要按数据表排。
5. 每个 slot 还可以带一个可选的 `group_by`，写成 `列名` 或 `时间列@粒度`
   （粒度可取 day/week/month/hour4）。只能用**该指标自己那一行**里列出的列名；
   ⛔ 不许写别的列名，⛔ 不许猜，⛔ 不许把这一条的要求原文当值填进去。
   给了 `group_by` 的槽位会在报告里多一张图（趋势给时间列，构成给分类列）。
"""


def render_prompt(*, audience: str, decision: str, period, catalog: str,
                  extra: str = "", reference: str = "") -> str:
    lines = [f"给谁看：{audience}", f"支撑什么决策：{decision}"]
    if getattr(period, "known", False):
        lines.append(f"数据时间范围：{period.start} ~ {period.end}")
    else:
        lines.append("数据时间范围：未指定（由指标自己的默认口径决定）")
    tail = str(extra or "").strip()
    if tail:
        lines.append(f"补充偏好：{tail}")
    ref = str(reference or "").strip()
    if ref:
        # 🆕 2026-11-04：上传的参考报告只借**结构**。三条禁令缺一不可 ——
        # 照抄数字 ⇒ 报告写着别人的数；照抄口径 ⇒ 执行层根本没有那条 SQL；
        # 不让人看到缺口 ⇒ "类似的报告"悄悄少了半章。
        lines += [
            "",
            "参考报告提纲（用户上传的一份既有报告，**只借章节结构与关注点**）：",
            "⛔ 不采信其中任何数字（数据一律从本空间重算）；⛔ 不照抄它的取数口径；"
            "落地槽位只能用下面清单里的指标 id。",
            "参考报告用到、但清单里没有对应项的指标：把该指标原来的名称写进这一槽位的 "
            "`metric`（会列为缺口、由人补绑或补建指标）；能对上的，一律写清单里的 id。",
            ref[:FREE_MAX_REFERENCE_CHARS],
        ]
    lines += ["", "可用指标清单（`id` 名称 [类别]：定义）：", catalog or "（本空间没有可用指标）"]
    return "\n".join(lines)


def parse_plan(raw: str) -> dict:
    """模型输出 → 规整后的 plan。解析不出来就抛 `FreePlanError`。"""
    text = str(raw or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise FreePlanError("规划结果不是 JSON")
    try:
        data = json.loads(text[start:end + 1])
    except Exception:      # noqa: BLE001
        raise FreePlanError("规划结果不是合法 JSON") from None
    if not isinstance(data, dict):
        raise FreePlanError("规划结果不是对象")
    sections = data.get("sections")
    if not isinstance(sections, list) or not sections:
        raise FreePlanError("规划结果里没有章节")
    return data


def _check_dim(raw: str, spec: dict | None) -> tuple[str, str]:
    """槽位的 `group_by` → 规范化后的维度；不合规返回 `("", 原因)`。

    🔴 **⛔ 不就近改成一个"看着像"的列**：维度写错时悄悄换一列，图会画出来、
    横轴却是另一回事 —— 读者看不出来（同 `derive_spec` 不猜轴）。
    原因末尾不带句号，由调用方拼进一条人话。
    """
    from ..utils.metric_dimensions import DIM_GRANULARITIES

    text = str(raw or "").strip()
    if not text:
        return "", ""
    if not spec:
        return "", f"的分组维度 `{text}` 不在该指标的可用维度里"
    if spec.get("sql"):
        return "", "是 SQL 口径，分组要写在 SQL 里"
    base, sep, gran = text.partition("@")
    base, gran = base.strip(), gran.strip().lower()
    group = [str(c) for c in spec.get("group") or []]
    time_col = str(spec.get("time") or "").strip()
    if sep:
        if gran not in DIM_GRANULARITIES:
            return "", (f"的时间粒度 `{gran}` 不支持（可用："
                        f"{'/'.join(DIM_GRANULARITIES)}）")
        if not time_col or base.lower() != time_col.lower():
            return "", f"的时间维度 `{base}` 不是该指标的时间列"
        return f"{time_col}@{gran}", ""
    for col in group:
        if col.lower() == base.lower():
            return col, ""
    if time_col and base.lower() == time_col.lower():
        return time_col, ""
    return "", f"的分组维度 `{text}` 不在该指标的可用维度里"


def build_plan(data: dict, *, allowed_ids: set, names: dict,
               period=None, dims_by_id: dict | None = None) -> dict:
    """把模型输出**逐条校验**成可以落地的计划（含丢掉的槽位与原因）。

    🆕 `dims_by_id` = `{指标 id: metric_dims(指标)}`。**服务端自己算**，⛔ 别信客户端
    送来那份（`req.plan` 那条路与模型输出同等不可信）。
    """
    errors: list[str] = []
    unresolved: list[dict] = []
    kept: list[dict] = []
    seen_labels: set[tuple[str, str]] = set()

    title = str(data.get("title") or "").strip()[:FREE_MAX_TITLE]
    for raw_sec in data.get("sections") or []:
        if not isinstance(raw_sec, dict):
            continue
        heading = str(raw_sec.get("heading") or "").strip()[:FREE_MAX_HEADING]
        if not heading:
            continue
        slots: list[dict] = []
        for raw_slot in (raw_sec.get("slots") or [])[:FREE_MAX_SLOTS]:
            if not isinstance(raw_slot, dict):
                continue
            mid = str(raw_slot.get("metric") or "").strip()
            label = str(raw_slot.get("label") or "").strip()[:FREE_MAX_SLOT_LABEL]
            if mid not in allowed_ids:
                # 🔴 编出来的口径**不猜、不顶替**，如实回报（界面要把这条念给用户听）。
                unresolved.append({"heading": heading, "metric": mid,
                                   "label": label or mid})
                continue
            label = label or str(names.get(mid) or mid)[:FREE_MAX_SLOT_LABEL]
            key = (heading, label)
            if key in seen_labels:
                continue
            seen_labels.add(key)
            slot = {"label": label, "metric": mid}
            dim, why = _check_dim(raw_slot.get("group_by"),
                                  (dims_by_id or {}).get(mid))
            if why:
                # 🔴 丢掉维度但**留着槽位**：数还是要出（缺图 ≠ 缺数），
                # 且原因要念给用户（⛔ 静默少一张图，看着就像"本来就没有"）。
                errors.append(f"「{heading}·{label}」{why}，这一项不出图")
            elif dim:
                slot["group_by"] = dim
            slots.append(slot)
        kept.append({"heading": heading,
                     "intent": str(raw_sec.get("intent") or "").strip()[:80],
                     "slots": slots})

    if len(kept) > FREE_MAX_SECTIONS:
        errors.append(f"规划了 {len(kept)} 章，只取前 {FREE_MAX_SECTIONS} 章")
        kept = kept[:FREE_MAX_SECTIONS]
    if not kept:
        raise FreePlanError("规划结果里没有一个可用的章节")
    return {"title": title, "sections": kept, "unresolved": unresolved,
            "notes": errors,
            "period": (period.to_dict() if period is not None else None)}


# ═══════════════════════════════════════════════════════════
#  模型调用
# ═══════════════════════════════════════════════════════════

def _build_planner_llm(tenant_id: str, username: str):
    """照 `narrative._build_narrative_llm` 的范式：不绑工具、已包成本代理。"""
    from ..config import settings
    from ..cost.store import (RECORD_TYPE_AGENT, RECORD_TYPE_INVESTIGATION,
                              wrap_llm)
    from ..llm.langchain_agent import _build_llm
    from ..utils.tenant_features import is_enabled

    raw = _build_llm(provider=settings.llm_provider, model=settings.agent_effective_model,
                     temperature=0.0, stream_usage=True)
    record_type = (RECORD_TYPE_INVESTIGATION
                   if is_enabled(tenant_id, "investigation")
                   and not is_enabled(tenant_id, "agent")
                   else RECORD_TYPE_AGENT)
    return wrap_llm(raw, label="report", username=username, tenant_id=tenant_id,
                    record_type=record_type)


def _text_of(resp) -> str:
    content = getattr(resp, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(p.get("text", "")) if isinstance(p, dict) else str(p)
                       for p in content)
    return str(content or "")


async def plan_report(*, tenant_id: str, username: str, audience: str, decision: str,
                      period, catalog: str, extra: str = "", reference: str = "",
                      timeout: float | None = None) -> tuple[dict | None, str]:
    """调**一次**模型做规划。返回 `(原始数据, 错误原因)`。**永远不抛**。"""
    from langchain_core.messages import HumanMessage, SystemMessage

    if timeout is None:
        timeout = planner_timeout()
    try:
        llm = _build_planner_llm(tenant_id, username)
        resp = await asyncio.wait_for(
            llm.ainvoke([SystemMessage(content=_PLANNER_SYSTEM),
                         HumanMessage(content=render_prompt(
                             audience=audience, decision=decision, period=period,
                             catalog=catalog, extra=extra, reference=reference))]),
            timeout=timeout)
    except asyncio.TimeoutError:
        return None, f"规划超时（超过 {int(timeout)} 秒）"
    except Exception as e:      # noqa: BLE001 —— 规划失败要如实回给用户
        logger.warning("[report] 自由生成规划失败: %s", e)
        return None, f"规划失败（{type(e).__name__}）"
    try:
        return parse_plan(_text_of(resp)), ""
    except FreePlanError as e:
        return None, str(e)


# ═══════════════════════════════════════════════════════════
#  plan → ReportSpec
# ═══════════════════════════════════════════════════════════

def build_spec(plan: dict, *, metrics_by_id: dict, period=None):
    """计划 → 运行期 `ReportSpec`（不注册进注册表：它只活这一次）。

    🔴 时间范围**只加在声明了 `time_column` 的指标上**；没声明的保持 `"default"`
    —— 给它套一个范围等于改口径，且报告上看不出来。
    """
    from .spec import MetricSlot, ReportSpec, SectionSpec

    sections = []
    ranged, unranged = 0, 0
    for sec in plan.get("sections") or []:
        slots = []
        for sl in sec.get("slots") or []:
            metric = metrics_by_id.get(sl["metric"])
            tc = str(getattr(metric, "time_column", "") or "").strip() if metric else ""
            tr: str | dict = "default"
            if period is not None and getattr(period, "known", False) and tc:
                tr = {"field": tc, "start": period.start, "end": period.end}
                ranged += 1
            elif period is not None and getattr(period, "known", False):
                unranged += 1
            gb = str(sl.get("group_by") or "").strip()
            chart: dict = {}
            if gb and metric is not None:
                # 🆕 有维度才出图（没维度的槽位执行器只回 1 行 1 列，`derive_spec`
                # 推不出横轴）。图型**不写死**：交给 `chart_spec.pick_kind` 按数据挑，
                # `time_axis` / `additive` 是按**指标口径**给的两个提示（见其 docstring）。
                info = metric_dims(metric)
                base = gb.partition("@")[0].strip()
                chart = {
                    "auto": True,
                    "time_axis": bool(info["time"]) and base.lower() == info["time"].lower(),
                    "additive": bool(info["additive"]),
                    "title": sl["label"],
                }
            slots.append(MetricSlot(metric=sl["metric"], label=sl["label"],
                                    dimensions=(gb,) if gb else (),
                                    time_range=tr, chart=chart))
        sections.append(SectionSpec(heading=sec["heading"], metrics=tuple(slots)))

    title = plan.get("title") or "自由生成的报告"
    return ReportSpec(
        # 🔴 id 带随机尾巴：同一份自由生成跑两次是**两份不同的报告**，
        # ⛔ 别用固定 id（`report_runs` 会按 report_id 归组，混在一起就分不清了）。
        id=f"free-{uuid.uuid4().hex[:12]}",
        name=title,
        description="自由生成（不选模板，按目标现场规划）",
        sections=tuple(sections),
        title_template=title,
    ), {"ranged": ranged, "unranged": unranged}
