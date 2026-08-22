"""
多轮对话上下文理解 —— 先判关系再改写（方案 a）。

在管线最前面把当前问题与最近几轮有 SQL 的查询关联起来：
- 若当前问题引用了上文（代词/省略/延续），改写成**自包含问题**，让下游
  （语义解析 / schema 检索 / few-shot / 缓存 / 生成）不再"裸奔"；
- 若当前问题自包含或换了新话题，保持原样，不强行改写。

改写只澄清业务语义，严禁发明表名/列名——业务问句层面的澄清不涉及 schema，幻觉风险低。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from ..config import settings

logger = logging.getLogger(__name__)

# 代词/指代标记：命中即值得交给 LLM 判别（宁可多花一次轻量调用，不漏判改写需求）
PRONOUN_MARKERS = (
    "它", "这", "那", "这些", "那些", "哪个", "其中", "分别", "上述",
    "刚才", "上面", "之前", "和上", "比上", "也", "再",
)


@dataclass
class ContextResult:
    """上下文理解结果。"""

    intent: str = "query"             # chat / meta / edit / query
    relation: str = "independent"     # follow_up / independent
    effective_question: str = ""      # 生成/缓存/时间等下游统一使用的问题（改写后或原样）
    retrieval_query: str = ""         # 检索用紧凑关键词（方案 b：embedding 更贴近表/列名）
    rewritten: bool = False           # 是否发生了改写


def _has_pronoun_marker(question: str) -> bool:
    return any(m in question for m in PRONOUN_MARKERS)


def _turn_summary(t, max_len: int = 150) -> str:
    """把一轮查询压成一行摘要，供 LLM 参考（不丢结果语义、控 token）。"""
    if getattr(t, "key_insight", ""):
        insight = str(t.key_insight).replace("\n", " ").strip()
        return insight[:max_len] + ("…" if len(insight) > max_len else "")
    cols = getattr(t, "columns_summary", "") or ""
    n = getattr(t, "row_count", 0) or 0
    if cols:
        return f"[{n} rows, columns: {cols}]"
    return f"[{n} rows]"


def build_history_digest(turns: list[Any]) -> str:
    """把最近几轮 turns 压成 `Q: …\nR: …` 摘要，供上下文理解 LLM 使用。"""
    if not turns:
        return "(无)"
    lines = []
    for i, t in enumerate(turns, 1):
        q = (getattr(t, "question", "") or "").strip()
        lines.append(f"Q{i}: {q}")
        lines.append(f"R{i}: {_turn_summary(t)}")
    return "\n".join(lines)


_CONTEXT_PROMPT = """你是对话上下文理解助手。给定最近的多轮查询上下文与当前用户输入，判断当前输入是否引用了上文（代词、省略、延续上一话题），若是则把它改写成脱离上下文也能独立理解的自包含问题。

## 最近对话（Q=用户问题，R=查询结果摘要）
{history}

## 当前输入
{question}

只输出一个 JSON 对象，不要任何解释、不要 markdown：
{{"intent": "chat"|"meta"|"edit"|"query", "relation": "follow_up"|"independent", "rewritten_question": "改写后的自包含问题", "retrieval_query": "紧凑检索关键词"}}

规则：
- relation=follow_up 仅当当前输入引用了上文（如"那浙江的呢？""它的账户类型""按刚才的方式"）；此时 rewritten_question 必须补全主语/参照/条件，使它在没有上文的场景下也能被独立理解。
- relation=independent 当当前输入本身自包含或换了新话题；此时 rewritten_question 原样等于当前输入。
- retrieval_query 是面向向量检索的紧凑关键词串（空格分隔），只保留业务词（实体/指标/条件），用于检索相关表与示例；如"浙江 地区 流入 分布"。不得包含表名/列名本身，不得编造不存在的业务词。
- 改写只澄清业务语义（补实体、条件、时间），严禁发明、猜测或改变表名、列名、字段名。
- intent 是对当前输入的意图判断（chat/meta/edit/query）。"""


def _parse_llm_output(text: str) -> dict | None:
    """从 LLM 输出解析 JSON；兼容 markdown fence 与前后杂质。失败返回 None。"""
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    for candidate in (cleaned,):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    m = re.search(r"\{.*\}", cleaned, re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return None


async def _llm_contextualize(
    question: str, history_digest: str, llm,
) -> dict | None:
    """调轻量 LLM 做「判别 + 改写」，返回解析后的 dict；异常返回 None。"""
    from langchain_core.messages import HumanMessage

    prompt = _CONTEXT_PROMPT.format(history=history_digest, question=question)
    try:
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        text = response.content if hasattr(response, "content") else str(response)
        return _parse_llm_output(text)
    except Exception as e:
        logger.warning(f"上下文理解 LLM 调用失败（回退独立）: {e}")
        return None


async def contextualize(
    question: str,
    turns: list[Any],
    *,
    intent: str = "query",
    llm=None,
) -> ContextResult:
    """判别当前问题与最近查询上下文的关系，必要时改写为自包含问题。

    Args:
        question: 当前用户原始问题。
        turns: 最近几轮查询（有 SQL 的轮次，时序）。为空则视为独立问题。
        intent: 当前问题已分类的意图（chat/meta/edit/query）。edit 不改写。
        llm: 可选轻量 LLM（默认 role="context" 单例），测试可注入 fake。

    Returns:
        ContextResult。改写失败/无关联时 effective_question 恒为原始问题（fail-safe）。
    """
    q = (question or "").strip()

    # 无历史可关联 → 独立问题，免 LLM
    if not turns:
        return ContextResult(intent=intent, relation="independent",
                             effective_question=q, retrieval_query=q)

    # chat/meta/edit 不改写：edit 走既有 last_sql 编辑模式，指令保持原样
    if intent in ("chat", "meta", "edit"):
        return ContextResult(intent=intent, relation="independent",
                             effective_question=q, retrieval_query=q)

    # 规则初筛：长且无代词标记 → 自包含，0 token 免 LLM
    if len(q) > settings.conversation_rewrite_min_len and not _has_pronoun_marker(q):
        return ContextResult(intent=intent, relation="independent",
                             effective_question=q, retrieval_query=q)

    # 兜底 LLM：短 / 代词问题 → 判别 + 改写（方案 b：一并产出紧凑检索关键词）
    if llm is None:
        from ..interpreter import _get_light_llm
        llm = _get_light_llm("context")

    data = await _llm_contextualize(q, build_history_digest(turns), llm)
    if not data:
        logger.info("上下文理解：LLM 无有效输出，按独立问题处理")
        return ContextResult(intent=intent, relation="independent",
                             effective_question=q, retrieval_query=q)

    relation = data.get("relation", "independent")
    if relation != "follow_up":
        return ContextResult(intent=data.get("intent", intent), relation="independent",
                             effective_question=q, retrieval_query=q)

    rewritten = (data.get("rewritten_question") or "").strip()
    if not rewritten or rewritten == q:
        return ContextResult(intent=data.get("intent", intent), relation="independent",
                             effective_question=q, retrieval_query=q)

    # 紧凑检索关键词：LLM 未给则回退到改写后问题本身
    retrieval_q = (data.get("retrieval_query") or "").strip() or rewritten
    logger.info(f"上下文理解：follow_up 改写「{q}」→「{rewritten}」（检索:{retrieval_q}）")
    return ContextResult(
        intent=data.get("intent", intent),
        relation="follow_up",
        effective_question=rewritten,
        retrieval_query=retrieval_q,
        rewritten=True,
    )
