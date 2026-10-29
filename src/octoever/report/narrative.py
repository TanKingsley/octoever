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

#: 每章叙述的字数上限（超出截断并加省略号）。⛔ 不许它写成一篇文章。
MAX_PARAGRAPH_CHARS = 400

#: 每个槽位最多喂模型多少行。
PROMPT_MAX_ROWS = 20

#: 提示词里单个单元格最多多少字（表格里长文本对叙述没有价值，只吃 token）。
PROMPT_MAX_CELL = 40

#: ① **合规红线**（不可覆盖）。🔴 用户提示词（② 文风 / ③ 口味）永远**追加在它之前**，
#: 它自己**不参与合并、不可替换** —— 见 `compose_system`。
#: 理由：报告里"数字只能复述"这条如果可被提示词覆盖，等于把 BR-2 刚补上的诚实性拆了。
REDLINE = """你是平台的报告撰写助手：平台已经算好数据、写好了章节与表格，你只写**定性叙述**。

逐条遵守：
1. 只输出一个 JSON 对象：键 = 下面给出的章节标题（**逐字照抄**），值 = 该章的一段纯文字。
2. ⛔ 不许自己计算任何数字（合计、平均、占比、同比、环比、增减、预测都不行）。
   只能复述下面表格里**已经出现过**的数字。
3. ⛔ 不许改章节标题、⛔ 不许新增或删除章节、⛔ 不许写 markdown 标题（`#`）、
   表格、代码块或图。
4. 某章标了缺口 / 没有数据 ⇒ 如实写「本章数据缺失」并复述给的原因；
   ⛔ 不许描述成「0」「没有发生」「情况良好」。
5. 每段不超过 200 字，中文，平实具体，不写空话套话。"""

#: ⚠️ 历史名字（这批之前全仓只有这一条系统提示词）。**别再用它拼提示词** ——
#: 走 `compose_system()`，否则用户那层文风会被静默丢掉。
_SYSTEM = REDLINE


def compose_system(style_prompt: str = "", tone: str = "") -> str:
    """② 文风 / ③ 口味在前，① 合规红线**追加在后**（`docs/report-wizard-design.md` §3.5）。

    🔴 顺序就是纪律：红线在最后，用户把文风写成"随便编"也越不过它。
    ⛔ 别把三者"合并"成一段 —— 合并之后就没法回答"这句是谁说的、能不能覆盖"。
    """
    parts: list[str] = []
    style = (style_prompt or "").strip()
    if style:
        parts.append("## 本次报告的文风与侧重\n" + style)
    flavour = (tone or "").strip()
    if flavour:
        parts.append("## 这一次的额外要求（只对这一份有效）\n" + flavour)
    if not parts:
        return REDLINE
    return ("\n\n".join(parts)
            + "\n\n## 不可覆盖的合规红线（优先级最高，逐条仍然必须遵守）\n"
            + REDLINE)

_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_FENCE_RE = re.compile(r"^[ \t]*(```+)[^\n]*\n(.*?)^[ \t]*\1[ \t]*$", re.S | re.M)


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


def sanitize_paragraph(text) -> str:
    """把模型给的一段文字收拾成**可以进文档**的一段。

    * 丢掉以 `#` 开头的行（模型不许造章节，见模块红线 1）。
    * 丢掉代码围栏标记（围栏里的内容会原样进文档，而报告不出源码）。
    * 清控制字符、压空行、截断到 `MAX_PARAGRAPH_CHARS`。
    """
    if not isinstance(text, str):
        return ""
    body = _FENCE_RE.sub("", text)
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
    return out


def parse_narrative(raw: str, headings: list[str]) -> tuple[dict[str, str], str]:
    """模型回复 → `({章节: 段落}, 空)`，或 `({}, 原因)`。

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
    out: dict[str, str] = {}
    dropped: list[str] = []
    for key, value in data.items():
        name = key.strip() if isinstance(key, str) else ""
        para = sanitize_paragraph(value)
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
    # ⚠️ 第二遍没有表：这句截断说明留着会让模型去找不存在的表。
    tail = ("" if combined else
            f"\n\n（表里每章最多给前 {PROMPT_MAX_ROWS} 行；「总行数」是真实总行数，"
            "⛔ 不要把它当成表里的行数。）\n")
    return head + json.dumps(payload, ensure_ascii=False, indent=1) + tail


def _build_narrative_llm(tenant_id: str, username: str):
    """构造**不绑任何工具**、已包成本代理的 LLM（照 `agent/memory_extract.py` 的范式）。

    ⚠️ `record_type=RECORD_TYPE_AGENT`：叙述是报告生成的一部分，属 agent 模块的账。
    ⛔ 不为它新开一个 `record_type` —— 那会牵动成本页的分模块口径
    （`cost/store.py` 的 `RECORD_TYPES` 与 `MODULE_TYPES` 刻意不同，见 [[cost-vs-capability-scope-split]]）。
    🔴 `label` 落 `cost_records.task_id`（`String(64)`）⇒ 用固定短名，
    ⛔ 别把模板 id / 时段拼进去（超长会静默截断，明细里两行长得一样）。
    """
    from ..config import settings
    from ..cost.store import RECORD_TYPE_AGENT, wrap_llm
    from ..llm.langchain_agent import _build_llm

    raw = _build_llm(
        provider=settings.llm_provider,
        model=settings.agent_effective_model,
        temperature=0.0,
        # 🔴 与主循环同一个理由：本仓配了自定义 base_url，langchain-openai 不会
        # 自动打开 stream_usage ⇒ 响应里没有 usage ⇒ 这次调用**记不了账**。
        stream_usage=True,
    )
    return wrap_llm(raw, label="report", username=username, tenant_id=tenant_id,
                    record_type=RECORD_TYPE_AGENT)


async def write_narrative(payload: list[dict], *, tenant_id: str, username: str,
                          timeout: float = NARRATIVE_TIMEOUT_S,
                          style_prompt: str = "",
                          tone: str = "") -> tuple[dict, str]:
    """调**一次**模型写全部叙述。返回 `({章节: 段落}, 错误原因)`。**永远不抛**。

    `timeout <= 0` ⇒ 直接跳过（调用方的剩余预算已经不够了），原因如实返回。
    `style_prompt`（② 文风，来自计划钉的提示词模板）与 `tone`（③ 一次性口味，
    **不落库**）都由 `compose_system` 拼在 ① 合规红线**之前**。
    """
    if not payload:
        return {}, ""
    if timeout <= 0:
        return {}, "本次生成的时间预算不足，没有写叙述"
    from langchain_core.messages import HumanMessage, SystemMessage

    try:
        llm = _build_narrative_llm(tenant_id, username)
        resp = await asyncio.wait_for(
            llm.ainvoke([SystemMessage(content=compose_system(style_prompt, tone)),
                         HumanMessage(content=render_prompt(payload))]),
            timeout=timeout)
    except asyncio.TimeoutError:
        return {}, f"叙述生成超时（超过 {int(timeout)} 秒）"
    except Exception as e:  # noqa: BLE001 —— 叙述失败⛔ 不许拖垮整份报告
        logger.warning("[report] 叙述生成失败: %s", e)
        return {}, f"叙述生成失败（{type(e).__name__}）"
    return parse_narrative(_text_of(resp), [p["章节"] for p in payload])
