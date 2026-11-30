"""叙述合并（B1c · 设计稿 §4.1 ④）：**一次**模型调用，给每章写一段定性叙述。

平台写骨架（标题 / 章节 / 表格 / 图 / 缺口），模型只填文字（设计稿 §2.2）。
⛔ 一次 run 只调**一次**模型：每章一次 = 成本按章线性涨，而且章与章互相看不见
（`结论` 要引用前两章的数就只能瞎写）。

## 三条红线

1. **章节标题是平台的**。模型只拿到标题清单并原样回键；正文里任何以 `#` 开头的行
   一律丢弃。否则模型可以悄悄加一章 —— "同一模板跑两遍章节标题序列逐字一致"
   （判据 J1）在**读者眼里**就破了，而 `ReportSpec` 那边完全看不出来。
2. **数字只许复述**：提示词里给的是槽位自己的表（含缺口原因），要求 ⛔ 不做任何计算
   （合计 / 平均 / 占比 / 同比 / 环比 / 预测）。⚠️ 这条**没有代码闸** —— 只能靠提示词。
   ⇒ 报告里每一章的数据都排在叙述**之前**，人一眼能对上；这也是"叙述放在章末"的原因。
3. **失败不拖垮报告**：调用失败 / 超时 / 格式不合要求 ⇒ 返回 `({}, 原因)`。
   调用方照常出报告，并把这句原因**如实**写出来（工具回喂文本 / 运行记录日志）。
   ⛔ 不静默 —— 一份没有叙述的报告与一份"模型没理我们"的报告，用户该分得清。

## 为什么摘要给模型的行数是截断的

提示词体积会随槽位行数线性涨（12 槽位 × 200 行 = 一份上千行的表，光输入就能把
一次报告拖成两次的钱）。⇒ 每槽位只喂前 `PROMPT_MAX_ROWS` 行，并在提示词里**明说**
"下面只给了前 N 行"。⛔ 别让它以为这就是全量（否则它会写"全部辖区"）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

logger = logging.getLogger(__name__)

#: 一次叙述调用的时限。🔴 取得**比工具的 120s 外门小得多**：叙述排在取数之后，
#: 取数已经花掉的时间越多，这里越要让路（调用方还会按剩余预算再收一次）。
NARRATIVE_TIMEOUT_S = 45.0


def narrative_timeout() -> float:
    """叙述时限：平台配置 › 智能调度 › 报告链（**调用时现读** ⇒ 改完即生效）。

    常量只是默认档/兜底；配置缺字段或写成 ≤0 时回落，⛔ 不抛。
    """
    from ..config import settings

    try:
        value = float(settings.agent_report_narrative_timeout)
    except Exception:  # noqa: BLE001 —— 读配置不该让一次叙述失败
        return NARRATIVE_TIMEOUT_S
    return value if value > 0 else NARRATIVE_TIMEOUT_S


#: 每章叙述的字数上限（超出截断并加省略号）。⛔ 不许它写成一篇文章。
#: ⚠️ 只数**正文**：示意图的源码不算字数（否则一张 20 行的流程图会把正文挤没）。
MAX_PARAGRAPH_CHARS = 400

#: 🆕 2026-11-04：示意图（Mermaid）的源码上限。这两个数是**成本/版面闸**：
#: 模型完全可能写一张 200 行的流程图，导出件里那张图会把一页撑成三页。
#: 超限 ⇒ **整张丢掉**（正文照留），⛔ 不截断源码 —— 半张图比没有图更容易误导人。
MAX_DIAGRAM_CHARS = 1200
MAX_DIAGRAM_LINES = 60

#: 允许的图类型。⛔ 只收"结构/流程/分类"这三类：
#: 时序图、甘特图这类会诱使模型把**时间与数字**画进去，而数字只许出自槽位表格。
DIAGRAM_KINDS = ("flowchart", "graph", "mindmap")

#: 整份报告最多几张示意图（每章各自还有"最多一张"）。
MAX_DIAGRAMS_PER_REPORT = 3

#: 每个槽位最多喂模型多少行。
PROMPT_MAX_ROWS = 20

#: 提示词里单个单元格最多多少字（表格里长文本对叙述没有价值，只吃 token）。
PROMPT_MAX_CELL = 40

#: ① **合规红线**（不可覆盖）。🔴 口味（用户唯一那层）永远**追加在它之前**，
#: 它自己**不参与合并、不可替换** —— 见 `compose_system`。
#: 2026-10-31 起「文风提示词」整层下线（用户：「这个口味就是文风」）⇒ 只剩它 + 口味两层。
#: 理由：报告里"数字只能复述"这条如果可被提示词覆盖，等于把 BR-2 刚补上的诚实性拆了。
REDLINE = """你是平台的报告撰写助手：平台已经算好数据、写好了章节与表格，你只写定性叙述。

逐条遵守：
1. 只输出一个 JSON 对象：键 = 下面给出的章节标题（逐字照抄），值 = 该章的一段纯文字。
2. 不许自己计算任何数字（合计、平均、占比、同比、环比、增减、预测都不行）。
   只能复述下面表格里已经出现的数字，并且逐字一致：不改小数位、不换算单位、不四舍五入。
3. 不许改章节标题、不许新增或删除章节、不许写 markdown 标题（#）、表格、代码块或图。
4. 先结论、后依据：每段第一句说清这一章说明了什么（升、降、集中、平稳、异常），
   后面只引用表格里的关键数字作依据；不猜原因、动机或责任人，不预测下一期。
5. 不用没有依据的程度词（大幅、显著、严重、明显）；要说程度就引表格里的数与占比。
6. 不写套话、表态和评价（高度重视、持续发力、形势良好），不重复整张表：
   每段最多引用 5 个数字。
7. 某章标了缺口或没有数据：如实写「本章数据缺失」并复述给的原因，
   不许描述成「0」「没有发生」「情况良好」；表格给了统计口径或范围就写清，没给不要自己补。
8. 每段默认不超过 200 字（另有明确篇幅要求时按该要求），中文，平实具体。"""

#: ⚠️ 历史名字（这批之前全仓只有这一条系统提示词）。**别再用它拼提示词** ——
#: 走 `compose_system()`，否则口味那一层会被静默丢掉。
_SYSTEM = REDLINE


#: 口味的长度上限（一次性、不落库）。原来住在 `report/prompts.py`，那层下线后搬到这里。
MAX_TONE_CHARS = 200


#: 🆕 批 C③：叙述**口味三档**。键 → 拼进口味层的那一段话。
#: 🔴 `""` 与 `"标准"` 都是**空串** ⇒ 与加三档之前**逐字节一致**。⛔ 别给「标准」
#: 写一句"平实陈述"之类的废话：那是在悄悄改提示词，而用户以为自己只是选了默认。
TONES: dict[str, str] = {
    "": "",
    "标准": "",
    "简明": "只写结论与关键数字，每章不超过 80 字；不写背景铺垫、不写客套话。",
    "详实": ("每章可以写长一些（不超过 260 字）：先给结论，再逐条展开关键数字，"
             "最后写明这一章的统计范围。⛔ 不推测原因、⛔ 不给建议、"
             "⛔ 不引入表格里没有出现过的数。"),
}


def resolve_tone(raw: str) -> str:
    """三档的**键** → 要追加的那段话；不是键的一律当**自由措辞原样透传**。

    🔴 两条路共用这一份：计划存的是**键**（`简明`），向导存的是**自由措辞**
    （"面向管理者"）。判据只看"在不在 `TONES` 里"，⛔ 不去关键词猜语义 ——
    猜错的表现是"用户选的东西被换成另一段话"，而屏上一切正常。
    """
    key = (raw or "").strip()
    return TONES.get(key, key)


#: 🆕 2026-11-04：示意图是红线 3 的**唯一例外**，所以它必须长在红线那一块里 ——
#: 拼在口味层（用户可覆盖）里等于把"图里不许写数字"交给用户去关。
#: ⚠️ 只有 payload 里出现 `示意图` 时才拼（否则提示词逐字节不变）。
DIAGRAM_RULE = """
9. **唯一例外（只对 payload 里标了「示意图」的章节）**：第 3 条里"不许画图"指的是
   **数据图**。这些章节可以在正文之后附**一张** ```mermaid 围栏，类型只许
   flowchart / graph / mindmap，只画层级、流程或分类。图里⛔ 不写任何数字、比例、
   日期或结论（数字只能出现在正文里，且必须复述表格）；⛔ 一章最多一张；
   整份报告最多三张；没有值得画的结构就不画。除这张图之外，第 3 条照旧。"""


def compose_system(tone: str = "", *, diagram: bool = False,
                   context: str = "") -> str:
    """口味在前，① 合规红线**追加在后**（`docs/report-wizard-design.md` §3.5）。

    🔴 顺序就是纪律：红线在最后，用户把口味写成"随便编"也越不过它。
    ⛔ 别把两层"合并"成一段 —— 合并之后就没法回答"这句是谁说的、能不能覆盖"。

    ⚠️ 2026-10-31：「文风提示词」整层已下线，只剩口味。入参可能是**三档的键**，
    也可能是自由措辞 ⇒ 一律过 `resolve_tone`，
    ⛔ 别在这里直接拼：直接把 `"简明"` 两个字塞进提示词，模型只会看到两个字。

    🆕 `context` = 叙述阶段动态检索回来的**补充背景**（`report/enrich.py`）。
    🔴 它插在口味之后、红线**之前**，且小标题里就写明"只解释、不是数据来源" ——
    位置与措辞都不是排版问题：红线必须压得住它，而它必须不能被读成第二个数字源。
    """
    parts: list[str] = []
    flavour = resolve_tone(tone).strip()
    if flavour:
        parts.append("## 这一次的额外要求（只对这一份有效）\n" + flavour)
    block = str(context or "").strip()
    if block:
        parts.append("## 知识库补充背景（只解释，⛔ 不是数据来源）\n" + block)
    redline = REDLINE + ("\n" + DIAGRAM_RULE if diagram else "")
    if not parts:
        return redline
    return ("\n\n".join(parts)
            + "\n\n## 不可覆盖的合规红线（优先级最高，逐条仍然必须遵守）\n"
            + redline)

_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_FENCE_RE = re.compile(r"^[ \t]*(```+)[^\n]*\n(.*?)^[ \t]*\1[ \t]*$", re.S | re.M)
#: 🆕 只认 ```` ```mermaid ```` 这一种围栏（其余围栏照旧整段丢掉）。
_MERMAID_FENCE_RE = re.compile(
    r"^[ \t]*```+[ \t]*mermaid[ \t]*\n(.*?)^[ \t]*```+[ \t]*$", re.S | re.M | re.I)


def _text_of(resp) -> str:
    """取模型回复的纯文本。`content` 可能是内容块列表（Anthropic 系）。

    ⚠️ 与 `agent/memory_extract.py::_text_of`、`agent/loop.py::_text_of` 同形。
    没有复用是因为那两个都在 `agent/` 内部（`loop` 那份还依赖流式增量语义）；
    report 包只认"一次非流式回复"，多余的分支在这里只会掩盖问题。
    """
    content = getattr(resp, "content", resp)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "".join(parts)
    return ""


def _clean_diagram(source) -> str:
    """一格 Mermaid 源码 → 可进文档的源码；不合格 ⇒ `""`（**整张丢掉**）。

    只做"形状闸"：⛔ 不替模型改写图。判据（任一不满足就丢）：
    * 非空、不超过 `MAX_DIAGRAM_CHARS` / `MAX_DIAGRAM_LINES`；
    * 第一行的类型词在 `DIAGRAM_KINDS` 里（`flowchart TD` / `graph LR` / `mindmap`）；
    * 不含 ``` 反引号（否则会在文档里提前闭合围栏，后面的正文全变成代码）。
    """
    if not isinstance(source, str):
        return ""
    src = source.strip("\n").rstrip()
    if not src or len(src) > MAX_DIAGRAM_CHARS:
        return ""
    if len(src.splitlines()) > MAX_DIAGRAM_LINES:
        return ""
    if "```" in src:
        return ""
    first = next((ln.strip() for ln in src.splitlines() if ln.strip()), "")
    if not first or first.split()[0].lower() not in DIAGRAM_KINDS:
        return ""
    return src


def _split_diagram(text: str) -> tuple[str, str]:
    """`(去掉图的正文, 源码)`。只取**第一张** mermaid 围栏（一章最多一张）。"""
    m = _MERMAID_FENCE_RE.search(text or "")
    if not m:
        return text or "", ""
    rest = (text or "")[:m.start()] + (text or "")[m.end():]
    return rest, _clean_diagram(m.group(1))


def split_diagram(text: str) -> tuple[str, str]:
    """对外：把一段叙述拆成 `(正文, 示意图源码)`。没有图 ⇒ `(原文, "")`。"""
    return _split_diagram(text)


def sanitize_paragraph(text, *, diagram: bool = False) -> str:
    """把模型给的一段文字收拾成**可以进文档**的一段。

    * 丢掉以 `#` 开头的行（模型不许造章节，见模块红线 1）。
    * 丢掉代码围栏标记（围栏里的内容会原样进文档，而报告不出源码）。
      🆕 `diagram=True`（这一章允许画示意图）时，**第一张**合法 mermaid 围栏
      会被留下并规范成唯一的实现形状；其余围栏照旧丢掉。
    * 清控制字符、压空行、截断到 `MAX_PARAGRAPH_CHARS`（只数正文）。
    """
    if not isinstance(text, str):
        return ""
    src = ""
    body = text
    if diagram:
        body, src = _split_diagram(text)
    body = _FENCE_RE.sub("", body)
    kept = []
    for line in body.splitlines():
        line = _CTRL_RE.sub("", line).rstrip()
        if line.strip().startswith("#"):
            continue
        if line.strip().startswith("```"):
            continue
        kept.append(line)
    out = "\n".join(kept).strip()
    out = re.sub(r"\n{3,}", "\n\n", out)
    if len(out) > MAX_PARAGRAPH_CHARS:
        out = out[:MAX_PARAGRAPH_CHARS].rstrip() + "…"
    if src:
        out = (out + "\n\n" if out else "") + "```mermaid\n" + src + "\n```"
    return out


def parse_narrative(raw: str, headings: list[str],
                    diagram_headings=None) -> tuple[dict[str, str], str]:
    """模型回复 → `({章节: 段落}, 空)`，或 `({}, 原因)`。

    🆕 `diagram_headings`：**允许画示意图**的章节标题集合（来自 payload 的
    `示意图` 键）。不在这份集合里的章，即使模型写了 mermaid 围栏也会被整段丢掉 ——
    ⛔ 别只靠提示词，模型多写一张图在文档里是看得见的"多出来的东西"。

    🔴 **只认清单里的标题**（逐字）：模型编的标题一律丢弃（它可能是在"补全"一个
    它觉得该有的章），⛔ 也不做大小写/空白归一 —— 那是猜，而猜出来的段落会挂到
    另一章下面，读者完全看不出来。
    """
    text = (raw or "").strip()
    if not text:
        return {}, "模型没有返回任何内容"
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}, "模型返回的不是 JSON 对象"
    try:
        data = json.loads(text[start:end + 1])
    except Exception:  # noqa: BLE001 —— 解析失败就是"格式不合要求"，不细究
        return {}, "模型返回的 JSON 解析失败"
    if not isinstance(data, dict):
        return {}, "模型返回的不是 JSON 对象"
    wanted = {h.strip() for h in headings if h and h.strip()}
    allow_diagram = {h.strip() for h in (diagram_headings or ()) if h and h.strip()}
    out: dict[str, str] = {}
    dropped: list[str] = []
    diagrams = 0
    for key, value in data.items():
        name = key.strip() if isinstance(key, str) else ""
        para = sanitize_paragraph(value, diagram=name in allow_diagram)
        if name in allow_diagram and para:
            _prose, _src = split_diagram(para)
            if _src:
                if diagrams >= MAX_DIAGRAMS_PER_REPORT:
                    # 整份报告的图上限：超出的图丢掉，**正文照留**（⛔ 别连正文一起扔）。
                    para = _prose.strip()
                else:
                    diagrams += 1
        if not para:
            continue
        if name not in wanted:
            dropped.append(name)
            continue
        out[name] = para
    if dropped:
        # 不写进正文（读者不该看到模型的自我修正），但要让运维能在日志里看见
        # 模型又"帮忙加章"了 —— 那是提示词该收紧的信号。
        logger.info("[report] 叙述丢弃了模板里不存在的章节：%s", dropped)
    if not out:
        return {}, "模型没有为任何章节写出可用的叙述"
    return out, ""


def _period_line(period) -> str:
    """🆕 S1：期次进 payload。⚠️ 挂在**每章**而不是顶层：payload 是 `list`，
    加一个顶层键就得改形状，而形状被 `render_prompt` 与多份用例钉着。"""
    if period is None:
        return ""
    from .period import as_period
    return as_period(period).line()


def _slots_of(items) -> list[dict]:
    """一章的数据槽位 → 模型能读的形状（行数/单元格都截断，见模块 docstring 末段）。"""
    slots = []
    for _kind, _idx, slot, res in items:
        slots.append({
            "槽位": slot.label,
            "状态": "有数据" if res.ok else "缺数据",
            "原因": "" if res.ok else (res.reason or "原因未知"),
            "列": list(res.columns) if res.ok else [],
            "行": [[str(c)[:PROMPT_MAX_CELL] for c in row]
                   for row in (res.rows[:PROMPT_MAX_ROWS] if res.ok else [])],
            "总行数": res.row_count if res.ok else 0,
        })
    return slots


def build_section_payload(spec, si: int, items, period=None) -> dict:
    """🆕 S3 ①：**单章**的 payload（两遍式的第一遍，逐章隔离）。

    🔴 只带这一章的数据 —— 这正是「数据章 payload 互相隔离」那条验收的落点：
    模型在这一遍里**看不见**别章的数字，写错了就能被 `narrative_check` 认出来。
    """
    sec = spec.sections[si]
    entry = {"章节": sec.heading, "写作要求": sec.narrative_hint or "",
             "数据": _slots_of(items)}
    # 🆕 2026-11-04：**只给开了的章**加这个键。缺键 = 不许画（⛔ 别写成 False：
    # 那会让提示词里多出一堆"示意图：false"，模型反而更容易误解成"要画"）。
    if sec.diagram:
        entry["示意图"] = True
    line = _period_line(period)
    if line:
        entry["报告期"] = line
    return entry


def build_combined_payload(spec, si: int, written: dict, period=None,
                           gaps: list | None = None) -> dict:
    """🆕 S3 ①：**综合章**的 payload（两遍式的第二遍）。

    🔴 只给定稿正文，⛔ **不再给原始表**：数据章已经写过了，再喂一遍表，
    模型会把同一批数重新组织成"新结论"（正是 G1 要治的那个形状）。
    `written` = 前面各数据章 `{章节: 段落}`，顺序按模板。

    🔴 `缺口` 必须给：出厂模板的综合章 hint 写着「数据缺口要如实指出」，
    而第二遍**没有表** ⇒ 不给缺口清单，模型只能靠数据章那段文字猜 ——
    漏报缺口是"看起来正常的报告"，比多一行提示糟得多。
    ⚠️ 缺的是**清单与原因**，不是那些表的数据。
    """
    sec = spec.sections[si]
    entry = {
        "章节": sec.heading,
        "写作要求": sec.narrative_hint or "",
        "数据": [],
        # 键名是**形状契约**：`render_prompt` 见到它就换成"基于定稿正文"的说法。
        "已完成章节": [{"章节": h, "正文": t} for h, t in written.items()],
        # 空列表要照给：`[]` = 本次没有缺口，比"没提这件事"清楚。
        "缺口": list(gaps or []),
    }
    if sec.diagram:
        entry["示意图"] = True
    line = _period_line(period)
    if line:
        entry["报告期"] = line
    return entry


def build_payload(spec, slots_by_section: list, period=None) -> list[dict]:
    """给模型的输入：**只含 `narrative=True` 的章**（⛔ 不喂它不该写的章）。

    `slots_by_section[i]` = 第 i 章的 `[(kind, 序号, slot, SlotResult), …]`
    （`build_report` 内部的那个形状），顺序 = 模板顺序。

    ⚠️ 这是**单遍式**（`enable_two_pass_narrative=False`）的形状，逐字节保持不变；
    两遍式走 `build_section_payload` / `build_combined_payload`。
    """
    out: list[dict] = []
    for si, (sec, items) in enumerate(zip(spec.sections, slots_by_section)):
        if not sec.narrative:
            continue
        out.append(build_section_payload(spec, si, items, period))
    return out


def render_prompt(payload: list[dict]) -> str:
    """把 payload 拼成一条 human 消息。

    🔴 截断要**明说**：不写"只给了前 N 行"，模型就会把前 20 行当成全部，
    然后写出"各辖区整体……"这种以偏概全的结论。

    🆕 S3 ①：payload 里带了 `已完成章节`（两遍式的第二遍）时，开头那句必须换成
    "基于定稿正文**续写**" —— 照旧说"下面是平台算好的数据"会让模型以为自己拿到了
    表，然后去编表里没有的维度。⚠️ 单遍式的措辞**逐字不变**。
    """
    combined = any("已完成章节" in p for p in payload)
    head = (
        "下面是平台已经定稿的前几章正文（不含原始表格）与本次的数据缺口清单。"
        "请按系统消息里的规则，**只**为剩下的章节写叙述，⛔ 不要重写已有的章节，"
        "⛔ 不要引入上面没有出现过的新数字；「缺口」里的事项要如实指出，"
        "⛔ 不要当成 0 或「没有发生」。输出 JSON。\n\n"
        if combined else
        "下面是平台算好的数据。请按系统消息里的规则，为**每一个**章节各写一段叙述，"
        "输出 JSON。\n\n"
    )
    # 🆕 2026-11-04：只有 payload 里真出现了 `示意图` 才说这件事。
    # ⛔ 别无条件加一句"可以画图"—— 那会让没开这个开关的报告也开始往外冒围栏。
    if any(p.get("示意图") for p in payload):
        head += ("标注了「示意图」的章节：可以在这章正文**之后**附**一张** ```mermaid 围栏"
                 "（只许 flowchart / graph / mindmap），用来画层级、流程或分类。"
                 "⛔ 图里不写任何数字、比例或结论；⛔ 一章最多一张；"
                 "没有值得画的结构就不画。**其余章节仍然不许出现任何代码块。**\n\n")
    # ⚠️ 第二遍没有表：这句截断说明留着会让模型去找不存在的表。
    tail = ("" if combined else
            f"\n\n（表里每章最多给前 {PROMPT_MAX_ROWS} 行；「总行数」是真实总行数，"
            "⛔ 不要把它当成表里的行数。）\n")
    return head + json.dumps(payload, ensure_ascii=False, indent=1) + tail


def _build_narrative_llm(tenant_id: str, username: str, *, tools=None):
    """构造已包成本代理的 LLM（照 `agent/memory_extract.py` 的范式）。

    `tools=None`（默认）⇒ **不绑任何工具**，与加动态检索之前逐字节一致。
    🆕 `tools=[spec.to_llm_tool() …]` 由 `report/enrich.py` 传入（目前只有知识库两个）。
    🔴 **先绑再包**：`CostTrackingLLM.__getattr__` 会把 `bind_tools` 转发给内层裸
    llm ⇒ 反过来写就**全程不记账**（与 `agent/loop.py` 模块 docstring 同一条红线）。

    ⚠️ 报告是共享面：`agent` 开着记 agent；只开 `investigation` 时记 investigation。
    （`cost/store.py` 的 `RECORD_TYPES` 与 `MODULE_TYPES` 刻意不同，见
    [[cost-vs-capability-scope-split]]）。
    🔴 `label` 落 `cost_records.task_id`（`String(64)`）⇒ 用固定短名，
    ⛔ 别把模板 id / 时段拼进去（超长会静默截断，明细里两行长得一样）。
    """
    from ..config import settings
    from ..cost.store import (RECORD_TYPE_AGENT, RECORD_TYPE_INVESTIGATION,
                              wrap_llm)
    from ..llm.langchain_agent import _build_llm
    from ..utils.tenant_features import is_enabled

    raw = _build_llm(
        provider=settings.llm_provider,
        model=settings.agent_effective_model,
        temperature=0.0,
        # 🔴 与主循环同一个理由：本仓配了自定义 base_url，langchain-openai 不会
        # 自动打开 stream_usage ⇒ 响应里没有 usage ⇒ 这次调用**记不了账**。
        stream_usage=True,
    )
    bound = raw.bind_tools(tools) if tools else raw
    # 报告是 agent / investigation 共享面：只开研判时这笔钱归研判。
    record_type = (RECORD_TYPE_INVESTIGATION
                   if is_enabled(tenant_id, "investigation")
                   and not is_enabled(tenant_id, "agent")
                   else RECORD_TYPE_AGENT)
    return wrap_llm(bound, label="report", username=username, tenant_id=tenant_id,
                    record_type=record_type)


async def write_narrative(payload: list[dict], *, tenant_id: str, username: str,
                          timeout: float | None = None,
                          tone: str = "", enrich: bool | None = None,
                          ) -> tuple[dict, str]:
    """调模型写全部叙述。返回 `({章节: 段落}, 错误原因)`。**永远不抛**。

    `timeout <= 0` ⇒ 直接跳过（调用方的剩余预算已经不够了），原因如实返回。
    `tone`（一次性口味，**不落库**）由 `compose_system` 拼在 ① 合规红线**之前**。

    🆕 `enrich`：叙述**之前**是否让模型自己判断要不要查知识库
    （`report/enrich.py`，第一档只接 `kb_search` / `kb_list`）。
    `None`（默认）⇒ 读开关：平台档 `settings.agent_report_narrative_tools`（默认关），
    本空间 `Tenant.config["report_narrative_tools"]` 可覆盖 ⇒ 都关时存量行为一个
    字节都不变；`False` 用于测试/显式关闭。

    🔴 **检索从同一条 `timeout` 里切一块**，⛔ 不是另加预算：外门（反向代理 60s /
    工具回环 120s）是硬的，多花的时间只能从叙述自己那里让出来。检索之后剩余的
    预算不够就**不写了**并如实返回原因 —— ⛔ 别让"查了资料"变成"报告超时"。
    """
    if not payload:
        return {}, ""
    if timeout is None:
        timeout = narrative_timeout()
    if timeout <= 0:
        return {}, "本次生成的时间预算不足，没有写叙述"
    import time as _time

    started = _time.monotonic()
    context = ""
    if enrich is None:
        from .enrich import tools_enabled

        enrich = tools_enabled(tenant_id)
    if enrich:
        from . import enrich as _enrich

        budget = min(_enrich.enrich_seconds(), float(timeout) * 0.4)
        if budget >= _enrich.MIN_BUDGET_S:
            context, info = await _enrich.gather(
                payload, tenant_id=tenant_id, username=username,
                llm_factory=(lambda tools: _build_narrative_llm(
                    tenant_id, username, tools=tools)),
                max_seconds=budget)
            # ⛔ 别静默：没查 / 查失败 / 查了不用的原因都要留在日志里。
            logger.info("[report] 叙述补充背景：%s", info)
        else:
            logger.info("[report] 叙述补充背景：时间预算不足（%.1fs），本次不查",
                        budget)
    left = float(timeout) - (_time.monotonic() - started)
    if left <= 1.0:
        return {}, "叙述阶段的时间预算被知识库检索用满，没有写叙述"

    from langchain_core.messages import HumanMessage, SystemMessage

    # 🆕 2026-11-04：示意图**只看 payload**（它才是这一次真正允许的章节集合）。
    # ⛔ 别从 spec 上读：两遍式每次只有一章的 payload，从 spec 读会让第二遍
    # 也带着"可以画图"的指令，而那一遍的章节未必开了。
    diagram_headings = [p["章节"] for p in payload if p.get("示意图")]
    try:
        llm = _build_narrative_llm(tenant_id, username)
        resp = await asyncio.wait_for(
            llm.ainvoke([SystemMessage(content=compose_system(
                             tone, diagram=bool(diagram_headings),
                             context=context)),
                         HumanMessage(content=render_prompt(payload))]),
            timeout=left)
    except asyncio.TimeoutError:
        return {}, f"叙述生成超时（超过 {int(left)} 秒）"
    except Exception as e:  # noqa: BLE001 —— 叙述失败⛔ 不许拖垮整份报告
        logger.warning("[report] 叙述生成失败: %s", e)
        return {}, f"叙述生成失败（{type(e).__name__}）"
    return parse_narrative(_text_of(resp), [p["章节"] for p in payload],
                           diagram_headings=diagram_headings)
