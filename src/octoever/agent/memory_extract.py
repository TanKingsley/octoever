"""长期记忆的**抽取**（设计稿 `docs/archive/agent-long-term-memory-design.md` §3 / §6）。

一次问答结束后，拿这一轮的「问 + 答」再问模型一遍：**这里面有什么值得长期记住的
关于用户的事实**，抽成最多 `MAX_MEMORIES_PER_TURN` 条自包含陈述句，落进
`agent_memories`（`memory_store.AgentMemoryStore`）。

## 🔴 为什么必须是**写侧**、必须是「每轮结束就抽」

源数据（`agent_turns` / `agent_conversations`）**只活 30 天**（`agent/retention.py`
第 ③ 条）。⇒ 事后补抽这条路**在物理上不存在**：30 天前一过期，原文就没了，
再怎么扫也扫不出东西。所以抽取只能挂在**轮次刚生成完**的那条路径上（§6.1）。

⚠️ 具体挂点见 `runner.py::_schedule_memory_extraction`，**不在本模块** ——
本模块只管「给我一轮问答，我还你几条记忆」，对 asyncio / 事件循环一无所知，
于是它可以被同步地、直接地测。

## 🔴 失败一律**不冒泡**（§6.1，「抽取要比 `append_turn` 更不重要」）

`extract_memories` 的约定是「**永远返回 int，永远不抛**」—— 连 LLM 调用超时、
JSON 解析失败、DB 写失败都吞掉记 warning。理由：这一轮**答案已经生成好了、
已经流给用户了**，任何一件发生在抽取里的倒霉事，都不该让用户看见一个错误。
（与 `conversation_store.append_turn` 的分界类似但更松——那个对 DB 异常照抛，
因为它至少还有「轮次没落库」这个用户可见的后果要交代；记忆**没有任何用户可见的
失败面**，见 `memory_store.add()` 那段。）

## 🔴 `ainvoke`，⛔ 不是 `invoke`

`CostTrackingLLM` 只拦**三个异步出口**（`ainvoke` / `astream` / 兜底垫片，
见 `cost/store.py` 那个类的 docstring），其余名字一律经 `__getattr__`
**转发给内层裸 llm** ⇒ 同步 `invoke` 是**静默不记账**的：
成本页上看不出任何异常，只是这一项永远显示 0。
⇒ 本模块只用 `await llm.ainvoke(...)`，用例 `test_extract_uses_async_exit` 钉住。
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)

#: §6.3 / 用户 2026-10-05 拍板：**硬顶 3 条**。
#: ⚠️ 它同时是 §6.2 的成本上限与 §7 的去重压力上限 —— 三件事由这一个数决定，
#: ⇒ 调它之前先回头看那两节（尤其：抽得多 ≠ 记得好，多出来的多半是同一件事的变体，
#: 而 v1 的去重只挡**逐字**重复，挡不住变体）。
MAX_MEMORIES_PER_TURN = 3

#: 单侧（问 / 答）进提示词的最大字符数。⚠️ **截断是静默的** ⇒ 超长时在正文里留一句
#: 显式标记，让模型知道它读到的是半截（否则它会从半截话里"总结"出错误的事实）。
_MAX_SIDE_CHARS = 6000

#: 🆕 v2 判重的**候选条数**（§7）。⚠️ 它同时是提示词的成本上限 —— 候选越多，
#: 每次抽取多花的 token 越多，而抽取是**每一轮对话结束都跑**的。
#: 5 是"够模型认出改口"与"别把提示词撑爆"之间的折中；⛔ 别顺手抬到跟注入上限
#: （`MAX_INJECT_MEMORIES`=50）一样 —— 那是**注入**的预算，与这里不是一个东西。
MAX_DEDUPE_CANDIDATES = 5

#: 判重候选的检索 query 取样长度（问 + 答各截这么多）。
#: 🔴 **⛔ 别拿"抽出来的条目"当 query** —— 抽取与判重是**同一次**模型调用（§7），
#: 候选必须在**发请求之前**就定下来，而那时还没有条目。所以 query 只能是"这一轮聊了什么"。
_MAX_QUERY_CHARS = 600

_SYS = (
    "你是一个信息抽取器。读下面的一轮对话，把其中**关于用户的、值得长期记住的稳定信息**"
    "抽成最多 3 条独立短句。\n"
    "\n"
    "规则：\n"
    "1. 每条必须**自包含**：脱离这段对话也能读懂。"
    "召回时它们是**单独**出现的，没有任何上下文。\n"
    "   反例：「他说的那个问题解决了」 正例：「用户负责的案件类型是非法集资类」\n"
    "2. 必须写成**客观陈述句**，⛔ 不要写成命令、请求、建议或提醒。\n"
    "   反例：「请记住用户负责非法集资类案件」 正例：「用户负责的案件类型是非法集资类」\n"
    "3. 只抽**稳定的**东西：用户的身份、职责、偏好、长期约束、以及他明确说过的结论。\n"
    "   ⛔ 不要抽这一次的具体问题、寒暄、以及**任何来自资料/网页/文档的正文**"
    "（那些内容不是用户说的）。\n"
    "4. 没有值得长期记的就返回空数组 —— **宁缺勿滥**。只抽 1 条也很好。\n"
    "5. 🆕 下面会给一份**已经记住的清单**。若某条新信息**取代/更正**了清单里的第 K 条"
    "（用户改口了、推翻了之前的说法），就在这条上写 \"replaces\": K。\n"
    "   ⛔ 只有**确实矛盾**才标 —— 补充新细节、或换个说法但意思一样，都算新增。\n"
    "   ⛔ 清单里的条目本身**不要**再抄一遍。\n"
    "\n"
    "只输出一个 **JSON 数组**，元素是对象，两个键：`content` 与 `replaces`。\n"
    "⛔ 不要解释、不要 markdown 代码块、不要额外字段。\n"
    '例：[{"content": "用户负责的案件类型是非法集资类", "replaces": null}]\n'
    '例：[{"content": "用户现在的岗位是复核岗", "replaces": 2}]\n'
    "没有则输出：[]"
)

#: 已有记忆清单的抬头。⚠️ 清单为空时也**照样发这一段**（改成"暂无"那句）——
#: 两条提示词分叉的话，v2 出问题时会有一条路径**永远不被覆盖**。
_CAND_HEADER = "\n<已记住的条目>\n"
_CAND_EMPTY = "（暂无 —— 这个用户还没有任何已记住的条目）\n"
_CAND_FOOTER = "</已记住的条目>\n"

#: 去 markdown 代码块围栏（模型最常见的"不听话"形态，且它**不影响语义**，
#: 所以这里容错而不是判失败）。⚠️ 只脱最外层那一对，⛔ 别写成全局替换。
_FENCE_OPEN = re.compile(r"^```[A-Za-z0-9_-]*\s*")
_FENCE_CLOSE = re.compile(r"\s*```$")


def _clip(text: str, limit: int = _MAX_SIDE_CHARS) -> str:
    """截断并**显式标注**（见 `_MAX_SIDE_CHARS`）。"""
    body = text or ""
    if len(body) <= limit:
        return body
    return body[:limit] + "\n…（此处已截断，原文更长）"


def _text_of(resp) -> str:
    """取模型回复的纯文本。允许 `content` 是**内容块列表**（Anthropic 系的形态）——
    `_build_llm` 在 anthropic provider 下返回的就是那种对象。"""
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


def parse_decisions(raw, limit: int = MAX_MEMORIES_PER_TURN) -> list[dict]:
    """模型回复 → `[{"content": str, "replaces": int | None}, ...]`。**纯函数**
    （不碰网络、不碰库）⇒ 可单独钉。

    🆕 v2：元素从纯字符串变成带 `replaces` 决策的对象（§7）。⚠️ 纯字符串**仍然收**
    （= 全部按新增），理由见下面 `_one_decision` 那段。

    🔴 **上限在这里落，⛔ 不信模型**：提示词里写的是"最多 3 条"，但那是**请求**
    不是**保证** —— 模型完全可能回 8 条。把它当契约就等于把 §6.3 的上限交给模型
    执行，而 §6.3 存在的理由是**成本**。⇒ 超出一律截断（保留前 N 条）。

    ⚠️ **判不出来就返回空列表，并且**（当原文非空时）**记 warning** ——
    这一步是整条链路上唯一能发现"模型没按格式回"的地方：再往下走，空列表与
    「这一轮确实没什么可记的」**完全同形**（都是 0 条），谁都看不出来。
    所以这里刻意不猜（⛔ 不去认 `[{"content": ...}]` 之类的别的形状）：形状不符
    就是**契约破了**，破契约要留痕、不能被"我猜它想说什么"糊过去。
    """
    if not isinstance(raw, str):
        return []
    text = raw.strip()
    if not text:
        return []
    original = text
    if text.startswith("```"):
        text = _FENCE_CLOSE.sub("", _FENCE_OPEN.sub("", text)).strip()

    # 从第一个 `[` 到最后一个 `]`：模型常在数组前后带一句人话（"以下是抽取结果："）。
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        logger.warning("🧠 记忆抽取：回复里找不到 JSON 数组，本轮不抽。原文前 200 字：%r",
                       original[:200])
        return []
    try:
        data = json.loads(text[start:end + 1])
    except Exception as e:  # noqa: BLE001 —— 解析失败只是"这一轮没抽到"，同 §6.1
        logger.warning("🧠 记忆抽取：JSON 解析失败（%s）。原文前 200 字：%r", e, original[:200])
        return []
    if not isinstance(data, list):
        # ⚠️ **按构造不可达**：切片一定以 `[` 开头、以 `]` 结尾，所以能解析出来的
        # 只可能是数组 —— 上面那两条分支已经把"不是数组"的形态都拦掉了。
        # 🔴 **明知不可达也留着**，理由是一个很可能的未来改动：有人把上面那段切片
        # 换成 `json.loads(text)`（"整个解析掉不就好了"），那时模型回一个对象
        # `{...}` 就会**一路走到底**、在下面的 for 里静默产出 0 条。
        # ⇒ 这条警告是给那种改动的保险，⛔ 不是漏测（用例**测不到**它，
        #   任何针对它的"变异变红"都是假的）。
        logger.warning("🧠 记忆抽取：解析结果不是数组（%s），本轮不抽", type(data).__name__)
        return []

    out: list[dict] = []
    for item in data:
        # 🆕 v2 起元素是 `{"content": ..., "replaces": K}`。⚠️ **纯字符串仍然收**
        # —— 模型没按新格式回时退回 **v1 的行为（全部当新增）**，而不是"这一轮一条都不抽"。
        # 🔴 这不是"猜它想说什么"（下面那段纪律仍然成立）：`str` 是**上一版的正式契约**，
        # 收它是**向后兼容**；`{"text": ...}` / `{"内容": ...}` 那种仍然是破契约，照样丢。
        got = _one_decision(item)
        if got is None:
            continue
        out.append(got)
        if len(out) >= max(1, int(limit or MAX_MEMORIES_PER_TURN)):
            break
    # ⚠️ 只在「数组**非空**但一条可用的都没筛出来」时告警。**`[]` 本身不告警**
    # —— 它是提示词明确要求的合法答案（"这一轮没什么可记的"），把它也报出来
    # 等于把常态刷成 warning 墙，真正"形状不符"那几条就淹在里面了。
    if not out and data:
        logger.warning("🧠 记忆抽取：数组里没有可用的条目，本轮不抽。原文前 200 字：%r",
                       original[:200])
    return out


def _one_decision(item) -> dict | None:
    """一条模型回复元素 → `{"content": str, "replaces": int | None}`；判不出来返回 `None`。"""
    if isinstance(item, str):
        content = item.strip()
        return {"content": content, "replaces": None} if content else None
    if not isinstance(item, dict):
        return None
    content = item.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    return {"content": content.strip(), "replaces": _as_index(item.get("replaces"))}


def _as_index(raw) -> int | None:
    """`replaces` → 清单里的**1 起的编号**，判不出来一律 `None`（= 按新增处理）。

    🔴 **`bool` 必须先挡掉**：`isinstance(True, int)` 在 Python 里是 `True` ⇒
    模型回个 `"replaces": true`（"是的，我要替换"）会变成编号 1 ⇒ **静默替换掉清单里的
    第一条**。那是"把一条毫不相干的记忆标成过时"，而且没有任何报错。
    ⚠️ 越界（<=0 / 非整数 / 字符串）也一律 `None`：编号最终由**调用方**对着候选清单
    再夹一次（那里才知道清单有多长），这里是第一道。
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 1 else None
    return None


def parse_memories(raw, limit: int = MAX_MEMORIES_PER_TURN) -> list[str]:
    """只要正文（v1 的返回值形状）。v2 的替换决策见 `parse_decisions()`。

    ⚠️ 保留它是为了别让"我只想知道抽到了哪几句话"的调用方去解包一层 dict
    （用例、日志、任何只读正文的地方）。🔴 真正落库那条路走 `parse_decisions()`
    —— ⛔ 别在 `extract_memories` 里改成 `parse_memories` + 另算一遍决策。
    """
    return [d["content"] for d in parse_decisions(raw, limit)]


def _build_extraction_llm(tenant_id: str, username: str):
    """构造**不绑任何工具**、已包成本代理的 LLM。

    ⚠️ 与 `loop.py::_build_agent_llm` 刻意不同的一点：**这里不 `bind_tools`** ——
    抽取是单发问答，给它工具等于让它去查资料，而那恰恰是 §5.2 要防的东西
    （记忆只能来自用户说的话）。

    🔴 `record_type=RECORD_TYPE_AGENT_MEMORY`（独立取值的原因见 `cost/store.py`）。
    """
    from ..config import settings
    from ..cost.store import RECORD_TYPE_AGENT_MEMORY, wrap_llm
    from ..llm.langchain_agent import _build_llm

    raw = _build_llm(
        provider=settings.llm_provider,
        # 与主循环**同一个模型**：换更便宜的模型是 §6.2 里"再降本"的一个候选，
        # 但它要单独验证抽取质量（这一步的输出会**长期留在库里**，抽错一次
        # 就一次次被召回，见 §8.1 第 2 条）⇒ v1 不做这个优化。
        model=settings.agent_effective_model,
        temperature=0.0,
        stream_usage=True,
    )
    return wrap_llm(raw, label="agent_memory", username=username,
                    tenant_id=tenant_id, record_type=RECORD_TYPE_AGENT_MEMORY)


def _render_candidates(cands: list[dict]) -> str:
    """已有记忆清单（编号**从 1 开始**）—— 模型回 `replaces: K` 时 K 就是这个编号。

    🔴 **编号 ↔ id 的映射归调用方**（`extract_memories` 拿 `candidates[K-1]["id"]`）：
    模型只看得见编号、**看不见 id** ⇒ 它连"编一个 id"都做不到，
    越权那道防线因此在结构上就成立（而不是靠事后校验兜）。
    ⚠️ 清单为空时发的是 `_CAND_EMPTY` 那句、⛔ 不是不发这一段 —— 见 `_CAND_HEADER` 的理由。
    """
    if not cands:
        return _CAND_HEADER + _CAND_EMPTY + _CAND_FOOTER
    lines = [f"{i}. {c.get('content') or ''}" for i, c in enumerate(cands, 1)]
    return _CAND_HEADER + "\n".join(lines) + "\n" + _CAND_FOOTER


async def _candidates(question: str, answer: str, *, tenant_id: str, username: str) -> list[dict]:
    """这个人**在册**记忆里、"与本轮对话最相关"的 K 条 —— v2 判重的参考清单。

    🔴 query = **本轮对话**，⛔ 不是抽出来的条目：抽取与判重是同一次模型调用（§7），
    候选必须在**发请求之前**定下来，而那时条目还不存在（见 `_MAX_QUERY_CHARS`）。

    🔴 **降级 = 退回最近 K 条（时间序）**，与注入层同一条口径：`MemoryIndex.recall()`
    返回 `None`（向量层不可用）时那边也是"按你原来那个顺序用"。
    ⚠️ 连候选都取不到（库抖了）⇒ **空清单**，本轮退化成 v1 判重 ——
    ⛔ 绝不因为它把整轮抽取废掉（抽取本身还有 hash 去重兜着）。
    """
    try:
        from .memory_store import AgentMemoryStore

        # ⚠️ 候选池 = `list_for_user()` 的产物（**在册**、最新在前、上限 `MEMORY_POOL_SIZE`）。
        # 🔴 **本方法的提示词体积由上面那个 `limit` 独自兜底**（`MAX_DEDUPE_CANDIDATES`=5）——
        # 池变大**不会**让候选清单变长：`recall()` 与降级切片都按 `limit` 取。
        # ⛔ 别为判重单独开一条"全表读取"的路（注入层与判重必须共用同一个池）。
        rows = AgentMemoryStore(tenant_id, username).list_for_user()
        if not rows:
            return []
        limit = min(MAX_DEDUPE_CANDIDATES, len(rows))
        from .memory_index import MemoryIndex

        order = await MemoryIndex(tenant_id, username).recall(
            (question or "")[:_MAX_QUERY_CHARS] + "\n" + (answer or "")[:_MAX_QUERY_CHARS],
            rows, limit)
        if order is None:
            return rows[:limit]
        by_id = {r["id"]: r for r in rows}
        return [by_id[i] for i in order if i in by_id]
    except Exception as e:  # noqa: BLE001 —— 见上面那段"空清单"
        logger.warning("🧠 记忆判重候选取不到（本轮按 v1 判重，不影响抽取）: %s", e)
        return []


async def _ask_model(
    question: str, answer: str, *, tenant_id: str, username: str,
    candidates: list[dict],
) -> list[dict]:
    """问一次模型，拿回**带替换决策**的条目列表。**这是本模块唯一会花 token 的地方。**"""
    from langchain_core.messages import HumanMessage, SystemMessage

    llm = _build_extraction_llm(tenant_id, username)
    resp = await llm.ainvoke([
        SystemMessage(content=_SYS),
        HumanMessage(content=(
            "<对话>\n"
            f"<用户提问>{_clip(question)}</用户提问>\n"
            f"<助手回答>{_clip(answer)}</助手回答>\n"
            "</对话>\n"
            + _render_candidates(candidates)
        )),
    ])
    return parse_decisions(_text_of(resp))


async def extract_memories(
    question: str,
    answer: str,
    *,
    tenant_id: str,
    username: str,
    conversation_id: str,
    turn_seq: int = 0,
) -> int:
    """抽取并落库，返回**真正写进去**的条数。**永远不抛**（见模块 docstring）。

    ⚠️ 返回值只用于日志/用例：调用方在后台任务里跑它，没有人在等这个数。

    🔴 `conversation_id` 是**位置上的必需**：没有来源的记忆两个删除入口都够不着
    （`memory_store.add()` 会直接拒收并记 warning，见那儿的分界）。

    ⚠️ `turn_seq` v1 **恒为 0**（= 未知）：`append_turn` 的契约是返回 `bool`，
    ⛔ 不为了这个**纯溯源**列去改它（那会牵动全部调用点）。`AgentMemory.source_turn_seq`
    的列注释已写明「只作溯源、不参与任何查询条件」⇒ 落 0 的代价是溯源那一栏空着，
    **不是错数**（与 `max_iters=0`=未知同一口径）。
    """
    if not (question or "").strip() or not (answer or "").strip():
        # 空答案的轮次不值得抽（降级路径下答案可能是半截/一句说明）。
        return 0
    try:
        # 🆕 v2：候选**先于**模型调用取（判重与抽取是同一次调用，§7）。
        # ⚠️ `_candidates` 自己吞异常 ⇒ 取不到就是空清单，本轮退化成 v1。
        cands = await _candidates(question, answer,
                                  tenant_id=tenant_id, username=username)
        items = await _ask_model(question, answer, tenant_id=tenant_id,
                                 username=username, candidates=cands)
    except Exception as e:  # noqa: BLE001 —— §6.1：抽取失败连日志都要低调，绝不冒泡
        logger.warning("🧠 记忆抽取失败（本轮不抽，不影响答案）: %s", e)
        return 0
    if not items:
        return 0

    from .memory_store import AgentMemoryStore

    store = AgentMemoryStore(tenant_id, username)
    written = 0
    # 🔴 上限**在这里也落一次**（`parse_memories` 里那次不算数）：
    # §6.3 约束的是「一次对话最多**写进去** N 条」，所以判据必须在**写**这一步的
    # 入口上。只写在 `parse_memories` 里的话，上限就被绑死在"模型回复是字符串"
    # 这一条路径上 —— 任何绕过解析的调用（重构、新增调用方、直接喂结构化输出）
    # 都会**静默**突破成本上限，而界面上看不出来（只是多几条记忆）。
    # ⚠️ 两处都写不是冗余：一处管"模型不听话"，一处管"我们自己不听话"。
    for dec in items[:MAX_MEMORIES_PER_TURN]:
        try:
            # 🔴 编号 → id 的换算**只在这一处**（`_render_candidates` 保证编号是 1 起的）：
            # 越界/非整数一律当"无替换目标" ⇒ 退化成新增。
            # ⚠️ 这里夹一次还不够，`add()` 里还会再校验一次"目标必须是本人的在册行"
            # —— 两道判据防的不是同一件事：这里防**模型乱编号**，那里防**越权/失效 id**。
            idx = dec.get("replaces")
            target = (cands[idx - 1]["id"]
                      if isinstance(idx, int) and 1 <= idx <= len(cands) else None)
            if store.add(dec["content"], conversation_id=conversation_id,
                         turn_seq=turn_seq, replaces_id=target):
                written += 1
        except Exception as e:  # noqa: BLE001 —— add() 自己吞异常，这里是防它之外的意外
            logger.warning("🧠 记忆写入抛出未预期异常（本轮剩余条目继续尝试）: %s", e)
    if written:
        logger.info("🧠 记忆抽取：会话 %s 写入 %d 条（模型给了 %d 条）",
                    conversation_id, written, len(items))
    return written
