"""
查询管线 —— schema → fewshot → cache → LLM → 校验 → 执行 → 洞察 → 记录。
从 routes_query.py 中提取，独立可测试。
"""

from __future__ import annotations

import asyncio, re
import logging
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Callable

from fastapi import HTTPException

from ..config import settings
from ..llm.base import GenerationResult
from ..llm.langchain_agent import LangChainSQLAgent
from ..db.db_profile import get_db_profile
from ..db.executor import SQLExecutor
from ..utils import query_perf
from ..metrics_business import (
    breaker_rejected as _bm_breaker_rejected,
    cache_lookup as _bm_cache,
    execution as _bm_execution,
    llm_tokens as _bm_llm_tokens,
    repair as _bm_repair,
    request_finished as _bm_request_duration,
    schema_recall as _bm_schema_recall,
    stage_duration as _bm_stage_duration,
    validation as _bm_validation,
    validation_degraded as _bm_validation_degraded,
)
from .deps import (
    get_connector, get_executor, get_validator, get_engine,
    get_schema_retriever, get_fewshot_retriever, get_fewshot_store,
    get_cache, get_history_store, get_conversation_store, get_prompt_store,
    ensure_schema_indexed, insight_to_text,
)
from .schemas import NLQueryRequest
from . import nl2sql_breaker as _breaker

logger = logging.getLogger(__name__)


async def _llm_call(tenant_id: str, awaitable):
    """LLM 调用的熔断记账（O-15）：异常 ⇒ 记失败并**原样抛出**；成功 ⇒ 清零。

    ⚠️ 记的是「调用异常」（超时/连不上/接口报错），⛔ 不是「SQL 写得差」——
    修复产出非法 SQL 由 `_bm_repair` 统计，不在这里计数（否则质量波动会伪装成服务宕机）。
    """
    try:
        result = await awaitable
    except Exception:
        _breaker.mark_failure("llm", tenant_id)
        raise
    _breaker.mark_success("llm", tenant_id)
    return result


def _scope_dep_args(tenant_id: str, datasource_id: str | None, db_name: str | None,
                    db_names: list[str] | None) -> tuple:
    """拼 deps 依赖调用参数：单库路径保持原有 ≤3 参调用（既有测试 mock 为 3 参 lambda，
    逐字节兼容）；仅多库路径（db_names ≥2）追加第 4 参 db_names。"""
    if db_names:
        return tenant_id, datasource_id, db_name, db_names
    return tenant_id, datasource_id, db_name


# ---- Layer 3: LLM 变量填值 ----

async def _llm_fill_variables(
    engine: LangChainSQLAgent,
    sql_template: str,
    cached_question: str,
    new_question: str,
    new_var_map: dict[str, str],
) -> str | None:
    """用 LLM 将 SQL 模板中的变量值替换为新的值。"""
    from langchain_core.messages import HumanMessage, SystemMessage

    prompt = f"""You are an SQL variable substitution tool. Replace the variables in the SQL template
based on the new question. ONLY change literal values (numbers, strings, dates, time expressions).
Do NOT change any SQL keywords, table names, column names, or structure.

## Old Question
{cached_question}

## New Question
{new_question}

## Variable Mapping
""" + "\n".join(f"- {{{k}}} → {v}" for k, v in new_var_map.items()) + f"""

## SQL Template
{sql_template}

Return ONLY the modified SQL, no explanation."""

    messages = [
        SystemMessage(content="You are a precise SQL variable substitution tool. Return only SQL."),
        HumanMessage(content=prompt),
    ]
    try:
        result = await engine._llm.ainvoke(messages)
        text = result.content if hasattr(result, "content") else str(result)
        if text and text.strip():
            return text.strip()
    except Exception as e:
        logger.warning(f"LLM 变量填值失败: {e}")
    return None


def _strip_sql_fence(sql: str) -> str:
    """剥掉 SQL 首尾残留的 markdown 围栏（**只给「表名提取」用**，⛔ 不改执行的 SQL）。

    为什么会有残留：`LangChainSQLAgent._extract_sql` 的「按行收集」分支里 `started`
    是**粘性**的 —— 模型输出「前面一句说明 + ```sql + `--` 注释开头 + SELECT …」时，
    代码块正则那条路因 `_looks_like_sql("-- 注释…")` 为假而放弃，落到按行收集：
    首行说明和 ```sql 被跳过，**尾部的 ``` 却被一起收进来**（O-16 实测形状：
    `'SELECT * FROM orders\\n```'`）。这条 SQL 送进 `get_referenced_tables` 必然
    `sqlglot.parse` 失败 ⇒ 返回 `[]` ⇒ 修复提示词拿到的是完整 schema_prompt。

    ⚠️ 只治「围栏残留」这一种形状。尾部普通文字（`'SELECT …\\n以上是 SQL'`）同样解析
    失败，但那需要猜 SQL 的结束位置，⛔ 不在这里做 —— 继续走 fail-safe 回退。
    """
    s = (sql or "").strip()
    if not s:
        return ""
    s = re.sub(r"^```[a-zA-Z0-9_]*\s*", "", s)
    s = re.sub(r"\s*```\s*$", "", s)
    return s.strip()


def _build_fix_schema(sql: str, tenant_id: str, fallback: str, datasource_id: str | None = None,
                      db_name: str | None = None, db_names: list[str] | None = None) -> str:
    """为 SQL 修复构建精简 schema：只含 SQL 引用的真实表 + FK 邻居（DDL，无样例行）。

    - 正常：只带相关表 DDL，省掉文档/语义/时间上下文与样例行 —— 修复 prompt 输入
      从 ~10k 字符降到 ~2-3k，单次修复 LLM 往返显著变快。
    - 幻觉表：SQL 引用了不存在的表（如 accounts 而真实表是 case_account）时，
      附全部真实表名清单 + 全量 DDL（库表少时），让模型从真实表里选对名字。
    - 解析失败 / 无相关表：回退完整 schema_prompt，不劣化。

    🔴 **正常分支只留 DDL，语义上下文（术语定义）在这里是拿不到的** —— 已知且有意为之。
    代价是修复时模型可能重新猜口径；要修得给本函数加一个 `extra: str = ""` 参数。
    **别以为语义层在这里生效**（否则下一个人会照这个错误前提写代码）。
    反过来说：「解析失败 / 无相关表」那条 `return fallback` 拿到的是完整 `schema_prompt`。
    """
    try:
        if db_names:
            connector = get_connector(tenant_id, datasource_id, None, db_names)
            all_tables = connector.get_multi_db_tables_info(db_names)
        else:
            connector = get_connector(tenant_id, datasource_id, db_name)
            all_tables = connector.get_all_tables_info()
    except Exception:
        return fallback
    if not all_tables:
        return fallback
    try:
        # O-16：入参是**模型原始输出**，可能带 ``` 围栏残留 ⇒ 先剥再提取。
        # ⛔ 只改这一处入参，别动 `validate()` 自己的清洗路径（那是另一条路）。
        refs = set(get_validator().get_referenced_tables(_strip_sql_fence(sql)))
    except Exception:
        refs = set()
    # 多库用 `db.table` 限定名；同时登记裸表名兜底，SQL 用裸名引用时也能命中。
    name_map = {t.qualified_name.lower(): t for t in all_tables}
    for t in all_tables:
        name_map.setdefault(t.name.lower(), t)

    relevant: list = []
    seen: set[str] = set()
    for r in refs:
        t = name_map.get(r.lower())
        if t and t.name not in seen:
            seen.add(t.name)
            relevant.append(t)
    # FK 邻居：JOIN 修复需要关联表结构
    for t in list(relevant):
        for fk in t.foreign_keys:
            ref = name_map.get(fk.get("referred_table", "").lower())
            if ref and ref.name not in seen:
                seen.add(ref.name)
                relevant.append(ref)

    missing = [r for r in refs if r.lower() not in name_map]
    lines = [t.to_prompt_text() for t in relevant]  # DDL，无样例行
    if missing:
        # 幻觉表 → 补全部真实表名清单 + 全量 DDL，防止模型再编造
        names = ", ".join(t.name for t in all_tables)
        lines.append(f"-- ⚠️ 表 {', '.join(sorted(missing))} 不存在。可用表: {names}")
        if len(relevant) < len(all_tables):
            for t in all_tables:
                if t.name not in seen:
                    lines.append(t.to_prompt_text())
    if not lines:
        return fallback
    # P0-4：修复时也带上相关表的字段标注 —— 修错最常见的原因就是口径猜错，
    # 而标注正是口径。只带 `relevant`（+FK 邻居）那几张，不带全库。
    try:
        from ..utils.column_annotations import get_annotations_store
        _ann = get_annotations_store(tenant_id).prompt_block([t.name for t in relevant])
        if _ann:
            lines.append(_ann)
    except Exception:  # noqa: BLE001 标注读不到不阻断修复
        pass
    return "\n".join(lines)


async def _repair_and_fix(
    *,
    engine: LangChainSQLAgent,
    validator,
    gen_result: GenerationResult,
    validation,
    schema_table_names: set[str],
    schema_columns: dict[str, set[str]],
    schema_prompt: str,
    tenant_id: str,
    request_id: str = "",
    on_chunk=None,
    datasource_id: str | None = None,
    db_name: str | None = None,
    db_names: list[str] | None = None,
    unknown_tables: list[str] | None = None,
    column_roles: dict[str, dict[str, str]] | None = None,
    relations: list | None = None,
):
    """SQL 校验失败的统一兜底：确定性表名修复 → 仍非法则 LLM 修复。

    普通多候选路径与缓存重生成路径共用同一套修复逻辑，避免缓存分支重生成失败后
    直接 retries=0 放弃（幻觉表名/字段再无修复机会，只能靠重跑生成碰运气）。

    Returns:
        (gen_result, validation, retry_count)
    """
    # 🔴 开关与上限判在**函数内部**：本函数被「多候选」与「缓存命中重生成」两条路共用
    # （见上面的 docstring），⛔ 别在两个调用点各写一遍 —— 那样缓存那条路会漏掉开关。
    # 默认「开 + 1 次」= 与历史行为逐字节一致（⛔ 默认关掉等于发布即回归）。
    # ⚠️ 这不是熔断：开关是人按的，熔断是「连续失败自动打开 + 冷却 + 半开试探」⇒ 见账本 O-15。
    repair_enabled = bool(settings.sql_fix_enabled)
    max_retries = max(0, int(settings.sql_fix_max_retries))
    # 语义词：`retry_count>0` 历史上表示「进过修复路径」（`was_fixed` 用它）⇒ 关掉就是 0。
    retry_count = 1 if (repair_enabled and max_retries > 0) else 0
    # 确定性表名修复：命中幻觉表时本地改对（accounts→case_account），跳过整段 LLM 修复。
    # 注意：只改表名不改字段——修复后必须带 schema_columns 重校验，
    # 字段仍幻觉（如 region 不存在于 case_fund_flow）时不能放行，交给 LLM 修字段。
    repaired = (validator.repair_tables(gen_result.sql, schema_table_names, unknown_tables)
                if schema_table_names else None)
    if repaired is not None and repaired != gen_result.sql:
        _bm_repair(tenant_id, "rule")  # 确定性表名修复（无论是否最终放行都计数）
        repaired_validation = validator.validate(repaired, schema_table_names, schema_columns,
                                                 unknown_tables=unknown_tables,
                                                 column_roles=column_roles,
                                                 relations=relations)
        if repaired_validation.is_valid:
            gen_result = GenerationResult(sql=repaired, tokens_used=0, model="rule-repair")
            validation = repaired_validation
            logger.info(f"[{request_id}] Step 6/8 — 确定性表名修复生效（跳过 LLM）: {repaired[:120]}")
        else:
            # 表名已改对但字段仍非法 → 以修复版为基底交 LLM（只补字段，DDL 用对表，往返更快）
            gen_result = GenerationResult(sql=repaired, tokens_used=0, model="rule-repair")
            validation = repaired_validation
            logger.info(f"[{request_id}] Step 6/8 — 表名修复后字段仍非法，以修复版为基底走 LLM 修复: {repaired[:120]}")
    if not validation.is_valid and retry_count:
        for _attempt in range(max_retries):
            fix_result = await _llm_call(tenant_id, engine.fix_sql(
                sql=gen_result.sql,
                error_message="; ".join(validation.errors),
                schema_prompt=_build_fix_schema(gen_result.sql, tenant_id, schema_prompt, datasource_id, db_name, db_names),
                on_chunk=on_chunk,
            ))
            # 模型没给出**不同的** SQL ⇒ 再问一遍也是同一句，直接停（⛔ 别空转到上限）
            if not (fix_result.sql and fix_result.sql != gen_result.sql):
                break
            _bm_repair(tenant_id, "llm")  # LLM 修复产出有效 SQL
            gen_result = fix_result
            validation = validator.validate(gen_result.sql, schema_table_names, schema_columns,
                                            unknown_tables=unknown_tables,
                                            column_roles=column_roles,
                                            relations=relations)
            if validation.is_valid:
                break
    return gen_result, validation, retry_count


# ---- 意图分类 ----

_INTENT_LLM_PROMPT = """判断以下用户输入的意图，只回答一个词: chat / meta / edit / query

- chat: 闲聊、打招呼（"你好"、"谢谢"）
- meta: 询问数据库结构（"有哪些表"、"表结构"、"字段"、"这个数据库有什么"）
- edit: 对上一轮 SQL 做微调（"只看上个月的"、"按金额排序"、"加上条件"）
- query: 数据查询（默认）

只输出一个词，不要解释。"""


async def _classify_intent(question: str) -> str:
    """判断意图：规则初筛（0 token）+ LLM 兜底（~35 token）。"""
    ql = question.lower().strip()
    # 闲聊：关键词
    chat_keywords = ["你好", "谢谢", "再见", "您好", "hi", "hello", "thanks", "bye", "你是谁", "帮助", "help"]
    if any(ql == kw or ql.startswith(kw + " ") or ql == kw for kw in chat_keywords):
        return "chat"
    # 取数：要的是**行**，不是字段表。必须排在元数据正则**之前** ——
    # 元数据那条含「…表…(数据|内容|信息)…」，否则「看下这张表前五行数据」被当成 meta，
    # 用户问数据、系统答字段（2026-10-27 实测：这句话 100% 落到 meta）。
    # ⚠️ 「只要前 5 条 / 限制前 10 行」是**编辑**（改上一条 SQL），别被取数规则抢走 ⇒ 先排除编辑前缀。
    # ⚠️ 别放宽成「表 + 数据」就算取数：「这个表有哪些数据」更可能是想看结构，留给 meta。
    if not re.match(r"^(只要|仅要|仅看|只看|限制|去掉|加上|不要|去除|移除)", ql) and re.search(
        r"(前|头|最近|最新|最后)\s*[0-9一二三四五六七八九十百千]+\s*(行|条|笔|个?记录)"
        r"|(样例|样本|示例|预览)\s*(数据|记录)"
        r"|(看下|看看|查看|显示|给我看).{0,6}(数据|记录)",
        ql,
    ):
        return "query"
    # 元数据：正则初筛
    meta_patterns = [
        r"(有几|多少|什么|啥|哪些|都有哪些|所有|全部|列出|几张|多少张).*表",
        r"(数据库|db).*有.*(表|什么|啥|哪些)",
        r"显示.*表",
        r".*表.*(结构|字段|列|有哪些列|有哪些字段|schema|信息|数据|内容|干嘛|做什么|用途)",
        # 2026-10-27：「所有列返回给我看看」这类**不提表名**的元数据问法原先只能靠 LLM
        # 兜底判 meta，判成 query 就白跑一趟 SQL 管线。这里只认「所有/全部+列/字段」
        # 与「列名/字段名」这两种形状，⛔ 别放宽成单个「列」字（分析类问题也带"列"）。
        # 2026-10-27：「看看有哪些字段」原先不命中（只认「所有/全部」），全靠 LLM 兜底判 meta。
        # ⚠️ 放宽到「哪些/什么/几个」时**必须**紧贴 列/字段，别再放宽成单个「列/字段」字。
        r"(所有|全部|哪些|什么|几个).{0,4}(列|字段)|(列|字段)(名|清单|列表)",
        r"^(表|table).*(信息|数据|内容|结构|干嘛|做什么)",
        r"^(查看|看看|看下).*(表|数据库|schema)",
    ]
    for pat in meta_patterns:
        if re.search(pat, ql):
            return "meta"
    # 纠正句：「我说的是受害人那张表」—— 用户在校正上一轮问的是**哪张表**。
    # 这类句子脱离上文读不通：正则不认就落到 LLM 兜底，模型兜底把它读成
    # 「edit（改上一条 SQL）」⇒ 走进迭代编辑模式，把上一条查询的结果再端一遍
    # （2026-10-27 实测：用户问受害人的字段，系统答的是上一问的性别分布）。
    # ⚠️ 只认「有『表』+ 纠正措辞 + **不要行/数据**」这一种形状；「我说的是上个月的数据」不是元数据。
    if "表" in ql and re.search(
        r"我说的是|我问的是|我要的是|不是这(张|个)表|不是那(张|个)表|你(说|答|理解)错", ql
    ) and not re.search(r"数据|记录|明细|行数|多少行", ql):
        return "meta"
    # 编辑：正则初筛
    edit_patterns = [
        r"^(只看|只要|仅看|去掉|加上|改成|换成|换为|改为)",
        r"(按|按照|用).*(排序|倒序|正序|分组|排列)",
        r"^(不要|去除|移除).*",
        r"^(限制|只要前|只要top|只要 TOP).*",
    ]
    for pat in edit_patterns:
        if re.search(pat, ql):
            return "edit"

    # 正则未命中 + 短问题（< 25 字或包含疑问词）→ LLM 兜底判断
    is_short = len(ql) <= 25
    has_question_words = any(w in ql for w in ("什么", "怎么", "如何", "哪些", "有没有", "可以", "能", "what", "how"))
    if is_short or has_question_words:
        try:
            from ..interpreter import _get_light_llm
            from langchain_core.messages import HumanMessage
            llm = _get_light_llm("precheck")
            prompt = _INTENT_LLM_PROMPT + f"\n\n用户输入: {question}"
            response = await llm.ainvoke([HumanMessage(content=prompt)])
            intent = (response.content if hasattr(response, "content")
                      else str(response)).strip().lower()
            if intent in ("chat", "meta", "edit", "query"):
                return intent
        except Exception:
            pass

    return "query"


def _audit_detail(req, exec_sql: str, row_count: int, mask_report,
                  cost_guard_info: dict | None = None) -> str:
    """查询审计的 detail（P0-3：**敏感命中**时升级为结构化 JSON；P0-2：**被拦截**时亦然）。

    两条红线写在实现里，不是写在文档里：

    - ⛔ **不存完整 SQL** —— 只存 `sha256(真正执行的那一份)[:16]`。
      哈希取的是**执行态**（RLS 注入后、as-of 改写后）而不是生成态：
      要能事后证明「跑的就是这一条」，生成态证明不了。
    - ⛔ **不记脱敏前的值** —— `rules` / `masked_columns` 只有列名与规则名，
      样本值一个字节都不进（见 `MaskReport` 的 docstring）。

    🔴 **没命中就退回旧的纯文本**（`查询: 问题前 80 字`），不是「结构化但字段全空」：
    绝大多数查询没有敏感列，给它们塞一份空 JSON 只会让审计页面全变成机器话。
    `mask_report` 为 None（没开脱敏）或 `hit` 为假（配了规则但这批数据没匹配上）都算没命中。
    """
    if cost_guard_info is None and (mask_report is None or not mask_report.hit):
        return f"查询: {req.question[:80]}"
    import hashlib
    import json

    def _tables() -> list[str]:
        found: list[str] = []
        try:
            from ..validator.rls_injector import get_table_refs
            for ref_db, ref_name in get_table_refs(exec_sql, getattr(req, "dialect", None)):
                full = f"{ref_db}.{ref_name}" if ref_db else ref_name
                if full not in found:
                    found.append(full)
        except Exception as e:  # noqa: BLE001 取表引用失败不该让审计写不进去
            logger.warning("审计取表引用失败: %s", e)
        return found

    sql_hash = hashlib.sha256(exec_sql.encode("utf-8")).hexdigest()[:16]

    # P0-2：被成本防护拦截。⛔ 这里同样**不落 SQL 原文**（只存哈希）——
    # 拦截的那条经常是「SELECT * FROM 大表」，它本身就是最容易被拿来抄走全量数据的句子。
    if cost_guard_info:
        return json.dumps({
            "question": req.question[:80],
            "blocked": cost_guard_info.get("code", "COST_GUARD_FULL_SCAN"),
            "table": cost_guard_info.get("table", ""),
            "estimated_rows": cost_guard_info.get("estimated_rows"),
            "threshold": cost_guard_info.get("threshold"),
            "tables": _tables()[:10],
            "sql_hash": sql_hash,
        }, ensure_ascii=False)

    tables = _tables()
    return json.dumps({
        # 问题原文保留：结构化之后如果只剩列名，审计员看不出「这次查的是什么」——
        # 而这行日志存在的意义就是那个。
        "question": req.question[:80],
        "tables": tables[:10],
        "rules": mask_report.rules,
        "masked_columns": mask_report.masked_columns,
        "row_count": row_count,
        "sql_hash": sql_hash,
    }, ensure_ascii=False)


# ---- 主管线 ----

async def run_pipeline(
    req: NLQueryRequest,
    request_id: str,
    on_event: Callable[[dict], None] | None = None,
    username: str = "",
    tenant_id: str = "default",
    role: str = "viewer",
    intent_hint: str = "",
    datasource_id: str | None = None,
    db_name: str | None = None,
    db_names: list[str] | None = None,
    *,
    record: bool = True,
    fewshot_human_only: bool = True,
    cost_label: str = "nl2sql",
    eval_mode: bool = False,
) -> dict:
    """共享查询流水线：schema → fewshot → cache → LLM → 校验 → 执行。

    Args:
        req: 查询请求
        request_id: 日志追踪 ID
        on_event: 可选 SSE 事件回调
        username: 当前用户
        datasource_id: 数据源 id；为空使用空间默认库
        db_name: 数据源下的库名；为空使用该数据源自身库名
        db_names: 实例级数据源多选库名；≥2 个触发跨库模式（与 db_name 互斥）
        record: 是否把这次运行**当成一次用户请求**来留痕（智能调度的工具会传 False）。
            默认 True ⇒ 存量调用点行为一字不变。**逐项定性过，不是一刀切**：

            | 关（`record=False` 时跳过） | 为什么 |
            |---|---|
            | 查询历史（Step 8） | 子问题是模型自己拟的，不是用户问的；记进去等于污染历史列表 |
            | 对话轮 + 建对话 | 更要紧：不关的话下一轮 `contextualize` 会把**模型的子问题**当上下文 |
            | 审计 | 一次提问写 N 条「查询」审计；agent 自己在自己的轨迹里写**恰好一条** |
            | `_bm_request_duration` | 它的语义就是「**单次请求**总墙钟」⇒ 子查询按请求采样会把「今日请求数」与 p95 系统性拉偏 |

            | **不关** | 为什么 |
            |---|---|
            | 🔴 **能力闸门** | 关了 = agent 在 `nl2sql` 未开通的空间上绕过闸门 |
            | 语义缓存写入 | 关掉 agent 流量永不暖缓存 —— 子查询的 SQL 是真跑出来的，该沉淀 |
            | few-shot 自动入库 | 同上；质量闸门（置信度/字段校验）与调用方无关 |
            | `_bm_stage_duration` / `_bm_cache` / `_bm_validation` / `_bm_repair` / `_bm_llm_tokens` | 🔴 这些记的是**真实发生过的内部活动**，不是「一次请求」。尤其 `_bm_llm_tokens` 是**真烧掉的 token** —— 屏蔽它等于让运维看板**少报模型开销**，与监控成本的目的正好相反 |

        fewshot_human_only: few-shot 召回是否**只吃「非自动」示例**（默认 True）。
            人工策展的收藏派生条目、手工 `POST /examples` 的条目、以及存量无标签条目都算「人工」；
            8b 自沉淀的（`auto` / `auto_agent`）被挡在外面，**只留给智能调度自己**（传 False）。
            🔴 **刻意不复用 `record`**：`record` 的语义是「落历史/审计/成本」，只是**碰巧**今天
            两者重合（只有 agent 工具传 `False`）。让它兼职召回闸门 ⇒ 将来任何一条「用户提问但
            不留痕」的新路径都会**静默翻转召回口径**。两个 kwarg 各自独立、各自可变异。

        cost_label: 这笔 SQL 生成花销记在哪个 `label` 下（**排障用**，不影响 `record_type`
            = 预算归属）。默认 `"nl2sql"` ⇒ 存量行为不变；智能调度的工具传 `"agent_tool"`
            以便把「用户问的」与「agent 自己拟的子问题」在成本记录里区分开。
            ⚠️ label 是**尽力而为**的：`get_engine` 按租户/数据源缓存实例，
            并发请求下 `set_context` 会相互覆盖（这是既有性质，本参数不新增一类问题）。

        eval_mode: **评测模式**：不读语义缓存、不写语义缓存、不做 few-shot 自动入库。
            评测要测的是「这套配置能不能生成对的 SQL」，而缓存命中会让第 N 次评测
            复用第 N-1 次的答案（同一批问题互相污染）；自动入库则会让**评测自己改变
            被测对象** —— 同一份评估集跑第二遍比第一遍更准，指标变化就说不清来自哪。
            另加两条同样是「白烧 LLM」的：
            ① **0 行时的空结果诊断**（`empty_diagnoser.diagnose`）—— 它是给人看的
            `insight` 文本（解读/追问已在 `include_insight=False` 时关掉，这是同一条链上
            漏网的一处），评测不读它；
            ② **medium 分触发的 LLM 语义校验**（`scorer.semantic_check`）—— 它只改置信度，
            而正确率的分母与逐条判定都不看置信度；评测要的是**可复现**的信号分
            （两遍跑出两个 `avg_confidence` 说不清是模型变了还是校验抖了）。

            这些只关**副作用与给人看的输出**；校验 / 重试 / 信号置信度 / `_bm_*` 观测照常
            （它们记的是真实发生的活动，关掉会让运维看板少报开销）。默认 False ⇒ 存量行为一字不变。

            ⚠️ 不要用 `record=False` 代替它：`record` 管的是「留痕」，与缓存/入库正交，
            语义不同（同 `fewshot_human_only` 处那条理由）。

    Returns:
        dict 包含 SQLResult 所需的所有字段

    🔴 **别再给本函数加 `include_insight` / `include_explanation` 之类的同名 kwarg** ——
    它们是 `NLQueryRequest` 的**既有字段**，调用方（含 agent 工具）在构造请求时置位即可；
    加参数会形成两份真值。
    """
    # 🔴 能力闸门（商业分层）：租户未开通数据问答 ⇒ 整条流水线不启动。
    # 抛 HTTPException 而非自造异常，是**唯一**能让两个调用方转成 403 的形态 ——
    # 但光抛还不够：两个调用方都是裸 except Exception，会把 403 吞成 500（routes_query.py
    # 的 /query 与 /query/stream 各补了一条 except HTTPException，改这里别忘同步）。
    # ⚠️ 已知缺口：/execute 与 /execute-curated 绕开本函数，只有 HTTP 层一道闸。
    from ..utils.tenant_features import get_features
    if not get_features(tenant_id).get("nl2sql", True):
        raise HTTPException(status_code=403, detail="模块未开通：数据问答")

    def _emit(data: dict) -> None:
        if on_event:
            on_event(data)

    # 多库触发开关：≥2 个库折叠为多库模式（db_name 置空），1 个/0 个并入单库路径。
    # 解析后 db_names 非空即为跨库查询，全链路限定名 `db.table`。
    if db_names is None:
        db_names = getattr(req, "db_names", None) or None
    from ..db.tenant_connector import resolve_db_scope
    db_name, db_names = resolve_db_scope(db_name, db_names)

    # 本体增强（实验）：由「查询设置」逐次决定。关闭 ⇒ 提示词与缓存都走原路径，
    # 与原先逐字节一致；开启 ⇒ 提示词只给本次相关子图，且用独立缓存集合。
    use_ontology = bool(getattr(req, "use_ontology", False))

    # ---- 实时"思考过程"展示辅助 ----
    # _think: 每个步骤发一条人类可读话术（程序化），前端按 step 分组滚动展示为步骤日志
    def _think(text: str, step: str = "") -> None:
        _emit({"stage": "think", "text": text, "step": step})

    # 🆕 原始完整 Prompt（「思考过程」面板第 5 组）。**只发第一次**：多候选择优时
    # 同一份 prompt 会随 N 个温度各调一次模型，逐次下发会让面板里堆 N 份同样的全文。
    # ⚠️ 只有真正走到「调模型生成」才会有这个事件 —— metric_first / 缓存复用这类
    #    「不调模型」的路径自然没有，前端按「本次没有」显示（⛔ 不画成空字符串）。
    _prompt_sent = {"done": False}

    def _on_prompt(system_text: str, user_text: str) -> None:
        if _prompt_sent["done"]:
            return
        _prompt_sent["done"] = True
        _emit({"stage": "prompt", "system": system_text, "user": user_text})

    # _mk_llm_delta_cb: LLM 流式回调闭包工厂——把 reasoning(思考)/content(输出) 约每 40 字符
    # 攒一批发射 llm_delta 事件（避免逐 token 海量事件；多候选只流 cand 0，防止面板文本交错）。
    # step 归属对应 pipeline 阶段（generate=5 / fix=6 / insight=7b），前端并入同一阶段块
    def _mk_llm_delta_cb(phase: str, step: str, cand: int = 0):
        st = {"rbuf": "", "tbuf": "", "rl": 0, "tl": 0}

        def _cb(reasoning: str, text: str) -> None:
            if cand != 0:
                return
            if reasoning:
                st["rbuf"] += reasoning
            if text:
                st["tbuf"] += text
            if len(st["rbuf"]) - st["rl"] >= 40 or len(st["tbuf"]) - st["tl"] >= 40:
                st["rl"], st["tl"] = len(st["rbuf"]), len(st["tbuf"])
                _emit({"stage": "llm_delta", "phase": phase, "step": step, "cand": cand,
                       "reasoning": st["rbuf"], "text": st["tbuf"]})
                st["rbuf"], st["tbuf"] = "", ""

        return _cb

    gen_result = GenerationResult(sql="")  # 初始值，各分支覆盖
    candidate_results: list[GenerationResult] = []

    # 表结构元数据只取一次：Step 4.6 的指标优先（要判口径表达式能否落到该表列上）
    # 与 Step 6 的校验白名单（表名/字段白名单）用的是同一份。
    # ⚠️ 失败**不缓存**：Step 6 靠它建白名单，把失败缓存成空表会让字段校验整体失效；
    # 让它每次重新抛，由各自调用点的 except 决定降级方式。
    _tables_info_cache: dict = {}

    def _tables_info() -> list:
        if "v" not in _tables_info_cache:
            _c = get_connector(*_scope_dep_args(tenant_id, datasource_id, db_name, db_names))
            _tables_info_cache["c"] = _c
            _tables_info_cache["v"] = (_c.get_multi_db_tables_info(db_names) if db_names
                                       else _c.get_all_tables_info())
        return _tables_info_cache["v"]

    def _schema_failures() -> list[str]:
        """本次内省**失败**的表（`db.tbl` / 裸名 / 整库失败的 `db.*`）。

        🔴 这些表是「未知」，⛔ 不是「不存在」（账本 O-6）。必须交给校验器放宽，
           否则真表会被判成幻觉，还会被 `repair_tables` 改名成另一张真表。
           取不到（内省整体失败 / 连接器异常）⇒ 返回空：那种情况由调用点的
           整体降级分支负责，不在这里造一个假的「部分失败」。
        """
        try:
            _tables_info()
            _c = _tables_info_cache.get("c")
            if _c is None:
                return []
            return _c.schema_failures(db_names if db_names else None)
        except Exception:
            return []

    def _visible_tables_info() -> list:
        """按角色裁列后的表结构（指标优先判口径用；⛔ 别把隐藏列放进白名单）。"""
        from ..utils.column_acl import filter_table_info
        out = []
        for _t in _tables_info():
            _v, _ = filter_table_info(
                _t, tenant_id=tenant_id, role=role,
                datasource_id=datasource_id or "",
                db_name=(getattr(_t, "db_name", "") or db_name or ""))
            if _v is not None:
                out.append(_v)
        return out

    # ============================================================
    #  Step 0.5 — 对话上下文理解（判别关联 → 必要时改写为自包含问题）
    #  改写后问题（effective_question）驱动后续所有检索/缓存/生成；
    #  原始问题 req.question 仅用于展示与历史。锚点是最近有 SQL 的查询轮。
    # ============================================================
    t05 = time.perf_counter()
    _think("分析对话上下文，判断是否为追问…", "0.5")
    effective_question = req.question
    retrieval_query = req.question  # 方案 b：检索用紧凑关键词，默认回退到完整问题
    intent = intent_hint or "query"
    ctx_relation = "independent"
    if settings.conversation_context_enabled and req.conversation_id:
        try:
            from ..conversation.contextualizer import contextualize
            # 注意：不能 `from ..conversation.store import get_conversation_store` ——
            # 函数内 import 会把该名变成 run_pipeline 的局部变量，遮蔽模块顶部 from .deps 的引用，
            # 导致无 conversation_id 的普通查询在 Step 4/8 抛 UnboundLocalError。
            # 统一用模块级（deps 缓存实例），两个 store 都写同一张 meta 库，行为一致。
            _conv_store = get_conversation_store(tenant_id)
            # 🔴 用 `get_context_turns`（含 meta 轮）而不是 `get_query_turns`：
            # 「这张表 / 这个表」的指代只在结构问答轮里，缺了它改写阶段就断链。
            turns = _conv_store.get_context_turns(
                req.conversation_id, limit=settings.conversation_context_turns)
            if turns:
                if not intent_hint:
                    intent = await _classify_intent(req.question)
                ctx = await contextualize(req.question, turns, intent=intent)
                effective_question = ctx.effective_question or req.question
                retrieval_query = ctx.retrieval_query or effective_question
                intent = ctx.intent
                ctx_relation = ctx.relation
                if ctx.rewritten:
                    _think(f"识别为追问，改写为完整问题：{effective_question}", "0.5")
                else:
                    _think(f"上下文理解：{ctx_relation}，按当前问题处理", "0.5")
                logger.info(f"[{request_id}] Step 0.5/8 — 上下文理解: relation={ctx.relation}, rewritten={ctx.rewritten}, intent={intent}, effective={effective_question[:60]}, retrieval={retrieval_query[:40]}")
        except Exception as e:
            effective_question = req.question
            retrieval_query = req.question
            logger.warning(f"[{request_id}] Step 0.5/8 — 上下文理解失败（非致命，按独立处理）: {e}")
    else:
        if not intent_hint:
            intent = await _classify_intent(req.question)
        logger.info(f"[{request_id}] Step 0.5/8 — 无对话上下文，独立查询 (intent={intent})")
    logger.info(f"[{request_id}] Step 0.5/8 — 上下文理解完成 ({time.perf_counter()-t05:.2f}s)")

    # ============================================================
    #  Step 0 — 语义解析
    # ============================================================
    t0 = time.perf_counter()
    _think("解析问题语义，匹配领域术语与指标…", "0")
    semantic_context = ""
    # 本体增强（实验）：语义命中表，Step 1 用来提前/补齐召回。关闭 ⇒ 恒空（⛔ 别传）。
    ontology_hints: list[str] = []
    # 本体增强（实验）：本次命中表的**一跳已知关联**，Step 6 只用于产出提醒（warn-only）。
    ontology_relations: list = []
    matched_metrics: list = []  # Step 4.6 指标优先要用命中清单（解析失败 ⇒ 空）
    # O-10#4「无匹配术语」的判据：**三态**。0 = 解析成功但一个术语都没匹配上
    # （该去看语义层配置）；None = 语义解析失败 ⇒ 未知，⛔ 别当成「没配」。
    semantic_terms: int | None = None
    try:
        from ..semantic.ontology import render_prompt
        from ..semantic.resolver import SemanticResolver
        # 🔴 必须带 datasource_id：具名数据源的列规则缺了上下文就匹配不上
        resolver = SemanticResolver(tenant_id=tenant_id, role=role,
                                    datasource_id=datasource_id or "")
        resolve_result = resolver.resolve(effective_question)
        matched_metrics = list(resolve_result.matched_metrics)
        semantic_terms = len(resolve_result.matched_terms)
        # 🔴 门在开关上：关闭时一个 hint 都不进 Step 1（选表与原先完全一致）。
        if use_ontology and resolve_result.context is not None:
            ontology_hints = list(resolve_result.context.table_hints)
            ontology_relations = list(resolve_result.context.join_paths)
        # 本体增强：关联列表只给本次相关子图（开关关闭时逐字使用历史上的全量文本）。
        _semantic_prompt = (
            render_prompt(resolve_result.context, join_paths_only=True)
            if use_ontology else resolve_result.prompt_snippet)
        if _semantic_prompt:
            semantic_context = _semantic_prompt
            _think(f"语义解析：命中 {len(resolve_result.matched_terms)} 个术语、{len(resolve_result.matched_metrics)} 个指标", "0")
            _ctx = resolve_result.context
            logger.info(
                f"[{request_id}] Step 0/8 — 语义匹配: {len(resolve_result.matched_terms)} terms, "
                f"{len(resolve_result.matched_metrics)} metrics, "
                f"tables={','.join(_ctx.table_hints) or '-'} join_paths={len(_ctx.join_paths)} "
                f"ontology={'on' if use_ontology else 'off'}")
        else:
            _think("语义解析：未匹配到领域术语，按字面理解", "0")
            logger.info(f"[{request_id}] Step 0/8 — 无语义词匹配")
    except Exception as e:
        _think("语义解析失败，继续处理…", "0")
        logger.warning(f"[{request_id}] Step 0/8 — 语义解析失败（非致命）: {e}")

    # ============================================================
    #  Step 1 — Schema 检索
    # ============================================================
    t1 = time.perf_counter()
    _think("检索数据库 Schema，定位相关表结构…", "1")
    logger.info(f"[{request_id}] Step 1/8 — Schema 检索开始 (top_k={req.top_k_schema})")
    schema_prompt = ""
    schema_retriever = None
    _schema_sources: dict = {}      # O-11：这次**召回了什么**（表名/得分/来源），只用于观测
    from ..utils.column_acl import ColumnAclError
    try:
        schema_retriever = await ensure_schema_indexed(*_scope_dep_args(tenant_id, datasource_id, db_name, db_names))
        # 方案 b：检索用紧凑关键词（retrieval_query），更贴近表/列 DDL 的 embedding
        # 🔴 必须带 role：列级权限裁在提示词之前（模型看不见的列它就不该能写）
        _retr = await schema_retriever.retrieve_prompt(
            retrieval_query, top_k=req.top_k_schema, role=role, with_sources=True,
            # 关闭时**不带这个 kwarg**（老替身/旧实现不必改，调用形状逐字节不变）
            **({"prefer_tables": ontology_hints} if ontology_hints else {}))
        # 替身/旧实现可能只回字符串 ⇒ 两种形状都接住（别让观测改动把主链路打断）
        schema_prompt, _schema_sources = _retr if isinstance(_retr, tuple) else (_retr, {})
    except ColumnAclError:
        # 🔴 策略损坏必须 503。若被下面那句 broad except 吞掉，就会走「降级全量 DDL」
        # —— 全量 DDL 含全部列，等于配置一坏反而把隐藏列全吐给模型（fail-open 的经典形状）。
        raise
    except Exception as e:
        logger.warning(f"[{request_id}] Step 1/8 — Schema 向量检索失败，降级为全量 DDL: {e}")
    if not schema_prompt:
        # 降级：直接取全表 DDL，但限制 15 张防止 token 爆炸
        if db_names:
            all_tables = get_connector(tenant_id, datasource_id, None, db_names).get_multi_db_tables_info(db_names)
        else:
            all_tables = get_connector(tenant_id, datasource_id, db_name).get_all_tables_info()
        # 业务表白名单：降级路径同样只取范围内表，避免把未勾选表塞进 schema（按每表 db_name 套范围）
        if datasource_id:
            from ..utils.datasource_store import get_datasource_store
            _store = get_datasource_store()
            if db_names:
                all_tables = [t for t in all_tables
                              if _store.get_table_scope(tenant_id, datasource_id, t.db_name) is None
                              or t.name in _store.get_table_scope(tenant_id, datasource_id, t.db_name)]
            else:
                _scope = _store.get_table_scope(tenant_id, datasource_id, db_name)
                if _scope is not None:
                    all_tables = [t for t in all_tables if t.name in _scope]
        # 🔴 降级路径也必须裁列（此处没有样例，只有列清单）
        from ..utils.column_acl import filter_table_info
        _visible_tables = []
        for _t in all_tables:
            _v, _ = filter_table_info(
                _t, tenant_id=tenant_id, role=role,
                datasource_id=datasource_id or "",
                db_name=(getattr(_t, "db_name", "") or db_name or ""))
            if _v is not None:
                _visible_tables.append(_v)
        capped = _visible_tables[:15]
        schema_prompt = "\n".join(t.to_prompt_text() for t in capped)
        if len(_visible_tables) > 15:
            schema_prompt += f"\n-- (共 {len(_visible_tables)} 张表，仅展示前 15 张)"
        # 🔴 降级也要发「有哪些表」：只发 status 时看板会读成「召回 0」（空 ≠ 0 的老坑）。
        #    得分本来就没有 ⇒ None，⛔ 不填 0。
        _schema_status = "degraded"
        _schema_tables_out = [
            {"table": getattr(t, "qualified_name", t.name), "score": None, "via": "fallback"}
            for t in capped
        ]
        _cols_before = sum(len(t.columns or []) for t in all_tables)
        _cols_after = sum(len(t.columns or []) for t in capped)
        _emit({"stage": "schema", "status": "degraded",
               "reason": f"fallback_ddl ({len(capped)}/{len(_visible_tables)})",
               "tables": _schema_tables_out,
               "trimmed": {"before": _cols_before, "after": _cols_after}})
    else:
        _schema_status = "done"
        _schema_tables_out = _schema_sources.get("tables") or []
        _cols_before = int(_schema_sources.get("columns_before") or 0)
        _cols_after = int(_schema_sources.get("columns_after") or 0)
        _emit({"stage": "schema", "status": "done",
               "elapsed_ms": round((time.perf_counter()-t1)*1000),
               "tables": _schema_tables_out,
               "trimmed": {"before": _cols_before, "after": _cols_after}})
    # schema 阶段观测（B6）：done/degraded 两分支汇合处记一次
    _bm_stage_duration(tenant_id, "schema", (time.perf_counter() - t1) * 1000)
    # O-11：只记**数量**（表名 ⛔ 不进 label —— 那会按「租户 × 表数」把基数炸开）
    _bm_schema_recall(tenant_id, _schema_status, len(_schema_tables_out), _cols_before, _cols_after)
    if semantic_context:
        schema_prompt = semantic_context + "\n" + schema_prompt
    # 1.1 数据库表概览：全库中文理解（指纹缓存），前置给生成模型做业务背景
    # 多库模式下跳过（db_profile 是 tenant 级单库指纹，对跨库无意义）
    if settings.db_profile_enabled and settings.db_profile_in_sql_prompt and schema_prompt and not db_names:
        try:
            # 🔴 必须带数据源：概览按数据源缓存，传空会拿到**默认库**的表概览
            _profile = await get_db_profile(tenant_id, datasource_id=datasource_id or "")
            if _profile:
                if len(_profile) > settings.db_profile_max_chars:
                    _profile = _profile[:settings.db_profile_max_chars]
                schema_prompt = f"# 数据库表概览\n{_profile}\n\n# 本次查询相关表结构\n{schema_prompt}"
        except Exception as e:
            logger.warning(f"[{request_id}] Step 1/8 — 表概览注入失败（非致命）: {e}")
    import re as _re
    _schema_tables = _re.findall(r"CREATE TABLE(?: IF NOT EXISTS)?\s+[`\"']?([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)?)", schema_prompt, _re.I)
    if not _schema_tables:
        # 向量检索那条路给的是 `[table]` 头部（`TableInfo.to_prompt_text`），**不是** DDL ——
        # 只认 CREATE TABLE 的话，这条正则永远空（表名清单与下面的标注过滤都会失效）。
        _schema_tables = _re.findall(r"^\[([A-Za-z_][\w.]*)\]", schema_prompt, _re.M)
    # P0-4：字段标注只在**本次 schema 里出现的表**上注入（⛔ 不把全库标注糊上去）。
    # 没有标注 / 读失败 ⇒ 空串，提示词逐字节不变（零回归面）。
    try:
        from ..utils.column_annotations import get_annotations_store
        _ann_block = get_annotations_store(tenant_id).prompt_block(
            [t.split(".")[-1] for t in _schema_tables] if _schema_tables else None)
        if _ann_block:
            schema_prompt = schema_prompt + "\n\n" + _ann_block
    except Exception as e:  # noqa: BLE001 标注读不到不该阻断查询
        logger.debug(f"[{request_id}] Step 1/8 — 字段标注注入失败: {e}")
    if _schema_tables:
        _names = "、".join(_schema_tables[:6]) + ("…" if len(_schema_tables) > 6 else "")
        _think(f"Schema 检索：定位 {len(_schema_tables)} 张相关表（{_names}）", "1")
    elif schema_prompt:
        _think(f"Schema 检索：获得 {len(schema_prompt)} 字符 Schema 上下文", "1")
    else:
        _think("Schema 检索：未检索到表结构，尝试降级…", "1")
    logger.info(f"[{request_id}] Step 1/8 — Schema 检索完成 ({time.perf_counter()-t1:.2f}s, {len(schema_prompt)} chars)")

    # 1.5. 业务文档检索 —— 仅当请求显式指定知识库（kb_id / folder_id）时才注入
    # 不隐式使用租户默认知识库：默认库只服务 RAG 问答（_build_rag_answer），
    # 不能拿它给 SQL 生成当背景，否则会把与表结构无关的文档口径混进 SQL。
    t15 = time.perf_counter()
    effective_kb: str | list[str] | None = None
    if getattr(req, "folder_id", None):
        from ..utils.doc_store import resolve_folder_kb_ids
        try:
            folder_ids = resolve_folder_kb_ids(tenant_id, req.folder_id)
            if folder_ids:
                effective_kb = folder_ids  # 列表 → retrieve 跨库检索
                logger.info(f"[{request_id}] Step 1.5/8 — 文件夹检索 folder={req.folder_id} 覆盖 {len(folder_ids)} 个知识库")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 1.5/8 — 文件夹解析失败（按未指定知识库继续）: {e}")
    elif getattr(req, "kb_id", None):
        effective_kb = req.kb_id
    _think("检索业务文档，补充查询上下文…" if effective_kb else "业务文档：未指定知识库，跳过", "1.5")
    doc_context = ""
    if settings.doc_retrieval_enabled and effective_kb:
        try:
            from ..utils.doc_store import DocStore
            doc_store = DocStore(provider=schema_retriever.provider if schema_retriever else None)
            doc_context = await doc_store.retrieve(retrieval_query, kb_id=effective_kb)
            if doc_context:
                # 文档上下文只作背景知识，绝不前置到 Schema 前（会误导模型把口语词当列名，
                # 如「金额/转入/地区」→ 幻觉 region/inflow）。移到 Schema 之后，
                # 并显式声明：表名/列名一律以 Schema 部分为准，文档词严禁当列名。
                _doc_wrapped = (
                    "## 业务文档背景（仅供参考，非表结构定义）\n"
                    "以下是从业务文档中检索到的相关描述，用于理解业务口径。"
                    "文档中的词语是口语化表述，**严禁将文档中的词当作表名或列名**；\n"
                    "表名与列名一律以本文档上方的 Schema 为准，只能引用 Schema 中真实存在的表与列。\n\n"
                    + doc_context
                )
                schema_prompt = schema_prompt + "\n\n" + _doc_wrapped
                logger.info(f"[{request_id}] Step 1.5/8 — 文档检索: {len(doc_context)} chars")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 1.5/8 — 文档检索失败: {e}")
    _think(f"文档检索：命中 {len(doc_context)} 字符业务文档上下文" if doc_context else "文档检索：无匹配业务文档", "1.5")
    logger.info(f"[{request_id}] Step 1.5/8 — 文档检索 ({time.perf_counter()-t15:.2f}s, {'hit' if doc_context else 'skip'})")

    # ============================================================
    #  Step 2 — Few-shot 检索
    # ============================================================
    t2 = time.perf_counter()
    _think("检索相似问题示例（Few-shot）…", "2")
    logger.info(f"[{request_id}] Step 2/8 — Few-shot 检索开始 (top_k={req.top_k_fewshot})")
    fewshot_prompt = ""
    # 🔴 列级权限：示例 SQL 进提示词之前先扫一遍隐藏列。
    # 放在 `try` 之外 —— 配置损坏要 503，不能被下面的 broad except 降级成空示例。
    from ..utils.column_acl import hidden_columns_any_table as _hidden_any_fs
    _acl_hidden_fs = _hidden_any_fs(
        tenant_id, role=role, datasource_id=datasource_id or "", db_name=db_name or "")
    try:
        fewshot_retriever = get_fewshot_retriever(tenant_id)
        if schema_retriever is not None:
            fewshot_retriever._provider = schema_retriever.provider
        fewshot_prompt = await fewshot_retriever.retrieve_prompt(
            retrieval_query, top_k=req.top_k_fewshot, human_only=fewshot_human_only,
            hidden_columns=_acl_hidden_fs,
        )
    except Exception as e:
        logger.warning(f"[{request_id}] Step 2/8 — Few-shot 检索失败，降级为空: {e}")
    if fewshot_prompt:
        _emit({"stage": "fewshot", "status": "done", "elapsed_ms": round((time.perf_counter()-t2)*1000)})
    else:
        _emit({"stage": "fewshot", "status": "degraded", "reason": "fallback_empty"})
    # fewshot 阶段观测（B6）：done/degraded 汇合处记一次
    _bm_stage_duration(tenant_id, "fewshot", (time.perf_counter() - t2) * 1000)
    _think(f"Few-shot 检索：命中 {len(fewshot_prompt)} 字符相似示例" if fewshot_prompt else "Few-shot 检索：无相似示例", "2")
    logger.info(f"[{request_id}] Step 2/8 — Few-shot 检索完成 ({time.perf_counter()-t2:.2f}s, {len(fewshot_prompt)} chars)")

    # ============================================================
    #  Step 3 — 语义缓存
    # ============================================================
    from_cache = False
    gen_result = GenerationResult(sql="")
    # DML 类问题跳过缓存（避免返回旧 SELECT）
    _dml_keywords = ["修改", "删除", "插入", "更新", "添加", "新增", "改成", "改为", "改成", "删除掉",
                     "update", "delete", "insert", "drop", "alter", "replace"]
    _is_dml_question = any(kw in effective_question.lower() for kw in _dml_keywords)
    # 🔴 本体增强用**独立缓存集合**：同一问题在两种提示词下可能生成不同 SQL。
    # 关闭时保持原调用形状（既有测试/替身按 3 参 mock）。
    if use_ontology:
        cache = get_cache(*_scope_dep_args(tenant_id, datasource_id, db_name, db_names),
                          ontology=True)
    else:
        cache = get_cache(*_scope_dep_args(tenant_id, datasource_id, db_name, db_names))
    # 评测模式不读缓存：同一批问题第二次跑会命中第一次的答案，指标就测不出生成能力。
    if cache is not None and not _is_dml_question and not eval_mode:
        t_cache = time.perf_counter()
        _think("查询语义缓存，尝试复用已有结果…", "3")
        logger.info(f"[{request_id}] Step 3/8 — 语义缓存查询开始")
        # 🔴 列级权限（批 1-6）：缓存键只含问题、**跨角色共享**，命中的 SQL 可能引用
        # 当前角色看不见的列。命中即复验，引用了就**当未命中**重新生成。
        # ⛔ 不改缓存键（会让同一问题按角色各存一份），⛔ 不删缓存（别的角色有权用它）。
        # 这里刻意放在 `try` 之外：配置损坏要 503，不能被下面的 broad except 降级吞掉。
        from ..utils.column_acl import hidden_columns_any_table, references_hidden
        _acl_hidden = hidden_columns_any_table(
            tenant_id, role=role, datasource_id=datasource_id or "", db_name=db_name or "")
        try:
            cache_result = await cache.lookup(effective_question)
            if cache_result.source in ("cache_direct", "cache_substituted") and not references_hidden(
                    cache_result.sql or "", _acl_hidden):
                from_cache = True
                _bm_cache(tenant_id, "hit_direct" if cache_result.source == "cache_direct" else "hit_substituted")
                gen_result = GenerationResult(sql=cache_result.sql or "", tokens_used=0, model="cache")
                _think(f"缓存命中 ✓ 复用 SQL：{(cache_result.sql or '').replace(chr(10), ' ').strip()[:120]}", "3")
                _emit({"stage": "cache", "status": "hit", "source": cache_result.source, "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                logger.info(f"[{request_id}] Step 3/8 — 缓存命中 (source={cache_result.source}, {time.perf_counter()-t_cache:.2f}s)")
            elif (cache_result.source == "cache_llm_fill_needed"
                  and not references_hidden(cache_result.cached_sql_template or "", _acl_hidden)):
                fill_sql = await _llm_fill_variables(
                    engine=get_engine(*_scope_dep_args(tenant_id, datasource_id, db_name, db_names)), sql_template=cache_result.cached_sql_template or "",
                    cached_question=cache_result.cached_original_q or "",
                    new_question=effective_question, new_var_map=cache_result.var_map or {},
                )
                if fill_sql:
                    from_cache = True
                    _bm_cache(tenant_id, "hit_llm_fill")
                    gen_result = GenerationResult(sql=fill_sql, tokens_used=0, model="cache+llm_fill")
                    _think(f"缓存模板命中，变量填充后复用：{fill_sql.replace(chr(10), ' ').strip()[:120]}", "3")
                    _emit({"stage": "cache", "status": "fill", "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                    logger.info(f"[{request_id}] Step 3/8 — 缓存 L3 填充成功 ({time.perf_counter()-t_cache:.2f}s)")
                else:
                    _think("缓存填充失败，继续生成…", "3")
                    _emit({"stage": "cache", "status": "fill_failed", "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                    _bm_cache(tenant_id, "miss")
                    logger.info(f"[{request_id}] Step 3/8 — 缓存 L3 填充失败")
            else:
                _think("缓存未命中，继续生成…", "3")
                _emit({"stage": "cache", "status": "miss", "elapsed_ms": round((time.perf_counter()-t_cache)*1000)})
                _bm_cache(tenant_id, "miss")
                logger.info(f"[{request_id}] Step 3/8 — 缓存未命中 ({time.perf_counter()-t_cache:.2f}s)")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 3/8 — 缓存查询失败，跳过: {e}")
            _emit({"stage": "cache", "status": "degraded", "reason": "error"})
        # cache 阶段观测（B6）：命中/填充/未命中/降级各终态汇合处记一次（t_cache 全在作用域）
        _bm_stage_duration(tenant_id, "cache", (time.perf_counter() - t_cache) * 1000)
    else:
        logger.info(f"[{request_id}] Step 3/8 — 缓存未启用或评测模式，跳过")

    # ============================================================
    #  Step 4 — 上下文 + Prompt 模板
    # ============================================================
    t4 = time.perf_counter()
    _think("分析对话上下文与查询意图，组装 Prompt…", "4")
    logger.info(f"[{request_id}] Step 4/8 — 上下文 + Prompt 模板构建开始")
    conv_history = ""
    if req.conversation_id:
        conv_store = get_conversation_store(tenant_id)
        conv_history = conv_store.build_context_prompt(req.conversation_id)
        logger.info(f"[{request_id}] Step 4/8 — 对话上下文: {len(conv_history)} chars")
    else:
        logger.info(f"[{request_id}] Step 4/8 — 无对话上下文")

    # 编辑模式：取得上一轮 SQL 作为修改基础
    # intent 已在 Step 0.5 分类（intent_hint 或 _classify_intent），不再重复调用
    _intent = intent
    is_edit = (_intent == "edit" and conv_history)
    last_sql = ""
    if is_edit:
        conv_store = get_conversation_store(tenant_id)
        q_turns = conv_store.get_query_turns(req.conversation_id, limit=1)
        if q_turns and q_turns[0].sql:
            last_sql = q_turns[0].sql
            logger.info(f"[{request_id}] Step 4/8 — 迭代编辑模式: last_sql={last_sql[:80]}...")
        else:
            # 最近一轮为 RAG 或失败轮（无 SQL）→ 无编辑基础，按非编辑处理
            is_edit = False
            logger.info(f"[{request_id}] Step 4/8 — 最近一轮无 SQL，跳过编辑模式")

    sys_tpl, usr_tpl = None, None
    if req.prompt_template_id:
        tpl = get_prompt_store(tenant_id).get(req.prompt_template_id)
        if tpl:
            sys_tpl, usr_tpl = tpl.system_prompt, tpl.user_prompt
            logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: {tpl.name}")
    if sys_tpl is None:
        default_tpl = get_prompt_store(tenant_id).get_default()
        sys_tpl, usr_tpl = default_tpl.system_prompt, default_tpl.user_prompt
        logger.info(f"[{request_id}] Step 4/8 — Prompt 模板: 默认")

    # 编辑模式：替换 System Prompt（不从头生成，仅修改现有 SQL）
    _EDIT_SYS = """You are a SQL editor. Your job is to MODIFY an existing SQL query based on a natural language instruction.
- Keep the query structure unchanged when possible
- Only change what the instruction asks for (add/remove conditions, change ordering, add columns, etc.)
- Do NOT generate a completely new query unless the instruction requires it
- Return ONLY the modified SQL, no explanation

{schema_prompt}
{fewshot_prompt}"""
    if is_edit and last_sql:
        sys_tpl = _EDIT_SYS
        usr_tpl = "Existing SQL:\n{last_sql}\n\nInstruction: {question}\n\nReturn ONLY the modified SQL:"

    _intent_cn = {"chat": "闲聊", "meta": "元数据查询", "edit": "编辑修改", "query": "新查询"}.get(_intent, _intent)
    _think(f"上下文组装：对话意图「{_intent_cn}」" + (f"，复用 {len(conv_history)} 字符历史" if conv_history else ""), "4")
    logger.info(f"[{request_id}] Step 4/8 — 上下文 + Prompt 模板完成 ({time.perf_counter()-t4:.2f}s)")

    # 4.5. 时间智能：规则初筛 → LLM 解析时间表达
    t45 = time.perf_counter()
    _think("识别时间表达，解析相对时间…", "4.5")
    time_context = ""
    from ..utils.time_resolver import (
        has_time_expression, parse_range as parse_time_range, resolve as resolve_time,
    )
    _has_time = has_time_expression(effective_question)
    # 结构化区间（A3）：**规则解析、0 token、确定性**。解析不出就是 None ⇒ 指标优先回落。
    # ⚠️ 与上面那份 LLM 自然语言解析**互不替代**：那份进提示词给模型看，这份只喂执行器。
    _time_range = parse_time_range(effective_question) if _has_time else None
    if _has_time:
        try:
            time_context = await resolve_time(effective_question)
            if time_context:
                schema_prompt = f"-- ⏰ 时间上下文: {time_context}\n\n{schema_prompt}"
                logger.info(f"[{request_id}] Step 4.5/8 — 时间解析: {time_context[:80]}")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 4.5/8 — 时间解析失败: {e}")
    logger.info(f"[{request_id}] Step 4.5/8 — 时间智能 ({time.perf_counter()-t45:.2f}s, {'hit' if time_context else 'skip'})")
    _think(f"时间解析：识别到时间表达「{time_context[:60]}」" if time_context else "时间解析：未识别到时间表达", "4.5")

    # ============================================================
    #  Step 4.6 — 指标优先（A2）：命中单个指标且只要它的聚合 ⇒ 直接按口径生成
    #  🔴 判据与理由写在 `semantic/metric_first.py`；任何一条不成立都**回落**三路候选。
    #  编辑模式（is_edit）不适用：用户要的是「在上一轮 SQL 上改」，不是重新取数。
    # ============================================================
    metric_first_sql = ""
    metric_first_reason = ""
    metric_id = metric_name = ""
    if not is_edit:
        try:
            from ..semantic.metric_first import plan_metric_query
            # 只有真可能走（命中单指标）才去读表结构 —— 否则每次查询都多一次元数据往返。
            # A3 起「有时间表达」不再是前置排除项：指标声明了 time_column 就能带区间，
            # 具体能不能表达由 `plan_metric_query` 判（它拿得到 time_range）。
            _plan_tables = _visible_tables_info() if len(matched_metrics) == 1 else []
            # 方言只对 SQL 型指标有意义（它的 AST 校验按真方言解析）；连接器已在
            # `_tables_info()` 里取过并缓存，这里不额外建连接。
            _plan_dialect = ""
            _plan_conn = _tables_info_cache.get("c")
            if _plan_conn is not None:
                try:
                    _plan_dialect = _plan_conn._get_dialect_name() or ""
                except Exception:  # noqa: BLE001 取不到方言 ⇒ 按默认（mysql）解析
                    _plan_dialect = ""
            _plan = plan_metric_query(effective_question, matched_metrics,
                                      _plan_tables, has_time=_has_time,
                                      time_range=_time_range,
                                      original_question=req.question,
                                      dialect=_plan_dialect)
            metric_first_sql = _plan.sql
            metric_first_reason = _plan.reason
            metric_id, metric_name = _plan.metric_id, _plan.metric_name
        except Exception as e:  # noqa: BLE001 指标优先失败绝不阻断查询
            metric_first_reason = f"指标优先失败（回落自由 SQL）：{e}"
            logger.warning(f"[{request_id}] Step 4.6/8 — 指标优先失败（非致命）: {e}")
    if metric_first_reason:
        logger.info(f"[{request_id}] Step 4.6/8 — 指标优先: "
                    f"{'命中，直接生成' if metric_first_sql else '未走'}（{metric_first_reason}）")

    # ============================================================
    #  Step 5 — LLM 生成 SQL（3 路并行，不同温度 → 取最优）
    # ============================================================
    engine = get_engine(*_scope_dep_args(tenant_id, datasource_id, db_name, db_names))
    # 每次查询前更新成本追踪上下文（engine.set_context 透传到默认主模型 + 模型池内已建条目）
    try:
        if hasattr(engine, "set_context"):
            engine.set_context(label=cost_label, username=username, tenant_id=tenant_id)
        elif hasattr(engine._llm, "set_context"):
            engine._llm.set_context(label=cost_label, username=username, tenant_id=tenant_id)
        from ..interpreter import _get_light_llm as _light, _get_light_llm_creative as _creative
        for _fn in (_light, _creative):
            try:
                _llm = _fn()
                if hasattr(_llm, "set_context"):
                    _llm.set_context(username=username, tenant_id=tenant_id)
            except Exception:
                pass
    except Exception:
        pass
    if not from_cache:
        t5 = time.perf_counter()
        # 🔴 熔断只短路「要调模型」的这半段：缓存命中与指标优先（`metric_first_sql`）
        # 都不经过模型，照旧可用；⛔ 别把闸门提到 `if not from_cache` 之外。
        if not metric_first_sql and not _breaker.allow("llm", tenant_id):
            _bm_breaker_rejected("llm")
            _sec = _breaker.retry_after("llm", tenant_id)
            logger.warning(f"[{request_id}] Step 5/8 — 模型调用被熔断短路（约 {_sec}s 后恢复试探）")
            raise HTTPException(status_code=503, detail=_breaker.open_message("llm", _sec))
        if metric_first_sql:
            # 指标优先：不烧 token、SQL 由口径决定 ⇒ 同一指标问几次都逐字一致。
            # 复用既有 `llm` 阶段名（`mode: "metric"`）——⛔ 别新加 stage：
            # 前端 `handleEvent` 对未知 stage 是静默忽略，加了等于"后端发了前端看不见"。
            _think(f"生成 SQL：{metric_first_reason}（不调用模型）", "5")
            gen_result = GenerationResult(sql=metric_first_sql, tokens_used=0, model="metric")
            candidate_results = [gen_result]
            total_tokens = 0
            _emit({"stage": "llm", "status": "done", "tokens": 0, "model": "metric",
                   "elapsed_ms": round((time.perf_counter()-t5)*1000),
                   "candidates": 1, "mode": "metric"})
            logger.info(f"[{request_id}] Step 5/8 — 指标优先命中（metric={metric_id}），跳过模型生成")
            _bm_stage_duration(tenant_id, "llm", (time.perf_counter() - t5) * 1000)
            _bm_llm_tokens(tenant_id, 0)
        # 编辑模式：1 路生成（确定性高，省 token）
        elif is_edit:
            _think("生成 SQL：编辑模式，基于上一轮 SQL 修改…", "5")
            logger.info(f"[{request_id}] Step 5/8 — 迭代编辑 SQL 生成 (model={settings.sql_gen_model})")
            candidate_results = [await _llm_call(tenant_id, engine.generate_sql(
                question=effective_question, schema_prompt=schema_prompt,
                fewshot_prompt=fewshot_prompt, dialect=req.dialect,
                conversation_history=conv_history,
                system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
                temperature=0, last_sql=last_sql,
                on_chunk=_mk_llm_delta_cb("generate", "5", 0),
                on_prompt=_on_prompt,
            ))]
            total_tokens = candidate_results[0].tokens_used or 0
            _emit({"stage": "llm", "status": "done",
                   "tokens": total_tokens, "model": candidate_results[0].model or engine.model,
                   "elapsed_ms": round((time.perf_counter()-t5)*1000),
                   "candidates": 1, "mode": "edit"})
            logger.info(f"[{request_id}] Step 5/8 — 编辑生成完成 ({time.perf_counter()-t5:.2f}s, tokens={total_tokens})")
            # llm 阶段观测（B6）：墙钟 + 生成 token
            _bm_stage_duration(tenant_id, "llm", (time.perf_counter() - t5) * 1000)
            _bm_llm_tokens(tenant_id, total_tokens)
        else:
            # 候选数是**随机源**：评测/回放要可复现时按请求收窄（为空则用全局配置）。
            _cand = req.sql_candidates or settings.sql_gen_candidates
            temps = [0.0, 0.5, 0.8][:max(1, min(_cand, 5))]
            _think(f"生成 SQL（{len(temps)} 路并行不同温度，取最优）…", "5")
            logger.info(f"[{request_id}] Step 5/8 — 多候选 SQL 生成开始 ({len(temps)}-way parallel，实际模型见后续 [model_pool]/[cost] 命中日志)")
            candidate_results = await _llm_call(tenant_id, asyncio.gather(*[
                engine.generate_sql(question=effective_question, schema_prompt=schema_prompt,
                    fewshot_prompt=fewshot_prompt, dialect=req.dialect,
                    conversation_history=conv_history,
                    system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
                    temperature=temp,
                    on_chunk=_mk_llm_delta_cb("generate", "5", i),
                    on_prompt=_on_prompt)
                for i, temp in enumerate(temps)
            ]))
            total_tokens = sum(r.tokens_used for r in candidate_results if r.tokens_used)
            _emit({"stage": "llm", "status": "done",
                   "tokens": total_tokens, "model": candidate_results[0].model or engine.model,
                   "elapsed_ms": round((time.perf_counter()-t5)*1000),
                   "candidates": len(temps)})
            logger.info(f"[{request_id}] Step 5/8 — {len(temps)} 候选生成完成 ({time.perf_counter()-t5:.2f}s, total_tokens={total_tokens})")
            # llm 阶段观测（B6）：墙钟 + 生成 token
            _bm_stage_duration(tenant_id, "llm", (time.perf_counter() - t5) * 1000)
            _bm_llm_tokens(tenant_id, total_tokens)
    else:
        _emit({"stage": "llm", "status": "skipped", "reason": "cache_hit"})
        logger.info(f"[{request_id}] Step 5/8 — LLM 生成跳过（缓存命中）")

    # ============================================================
    #  Step 6 — 校验（多候选择优，替代串行修复）
    # ============================================================
    t6 = time.perf_counter()
    _think("校验 SQL 语法与表引用…", "6")

    # 6a. DML 提前检测：先剥 markdown 再检查（LLM 输出通常带 ```sql ... ```）
    is_dml = False
    if gen_result.sql and SQLExecutor.is_dml(gen_result.sql):
        is_dml = True
        logger.info(f"[{request_id}] Step 6/8 — 检测到 DML (gen_result)")
    elif candidate_results:
        for r in candidate_results:
            if r.sql and SQLExecutor.is_dml(r.sql):
                is_dml = True
                gen_result = r
                logger.info(f"[{request_id}] Step 6/8 — 检测到 DML (candidate)")
                break
    if is_dml:
        logger.info(f"[{request_id}] Step 6/8 — DML 跳过语法校验，等待确认/审批")

    logger.info(f"[{request_id}] Step 6/8 — SQL 校验开始（多候选择优）" + (" [DML已跳过]" if is_dml else ""))
    validator = get_validator(dialect=req.dialect.lower()) if req.dialect and req.dialect.upper() != "SQL" else get_validator()
    validation_errors: list[str] = []
    retry_count = 0

    # 表存在性校验用的真实 schema 表名：生成 SQL 引用的表必须真实存在，
    # 防止模型幻觉出不存在的表名（如把 case_account 写成 accounts）。
    # schema_columns 是「表→字段」白名单：SQL 引用的每个字段必须属于其表，
    # 防止模型幻觉出不存在的字段（如把 inflow 写成 region）——执行前拦截字段错误。
    schema_table_names: set[str] = set()
    schema_columns: dict[str, set[str]] = {}
    # O-9：列的角色（度量 / 维度 / 时间 / 标识）—— 只从**已按角色裁过**的表结构里推断，
    # 否则被隐藏的列会在这里"复活"：SQL 里提到它时我们会同时报「不存在」和「不能求和」，
    # 等于告诉模型这列存在。空表 ⇒ 聚合闸门自动关闭（与历史逐字节一致）。
    schema_column_roles: dict[str, dict[str, str]] = {}
    # O-6：本次内省失败的表 = 「未知」；为空 ⇒ 行为与历史逐字节一致。
    schema_unknown_tables: list[str] = []
    # 降级态（只有真降级时才非空；正常路径不出现在事件/响应的任何地方）
    schema_degraded: dict | None = None
    try:
        # 与 Step 4.6 共用同一份表结构（只取一次；本阶段失败照旧降级为"跳过表名/字段校验"）
        _infos = _tables_info()
        schema_unknown_tables = _schema_failures()
        # 🔴 校验白名单也必须按角色裁：把隐藏列留在白名单里，模型猜中列名就能通过
        # 字段校验并执行成功（出口虽裁值，却已确认「这一列存在」）。
        from ..utils.column_acl import filter_table_info
        from ..validator.column_roles import apply_overrides as apply_role_overrides
        from ..validator.column_roles import build_role_map
        for _t in _infos:
            _visible, _ = filter_table_info(
                _t, tenant_id=tenant_id, role=role,
                datasource_id=datasource_id or "",
                db_name=(getattr(_t, "db_name", "") or db_name or ""))
            if _visible is None:
                continue
            # 多库用 `db.table` 限定名（防跨库同名表撞 key）；单库 qualified_name 即裸名
            schema_table_names.add(_visible.qualified_name)
            schema_columns.setdefault(_visible.qualified_name.lower(), set()).update(
                (c.get("name") or "").lower() for c in _visible.columns
            )
            for _k, _v in build_role_map([_visible]).items():
                schema_column_roles.setdefault(_k, {}).update(_v)
        # 人工标注的 role 覆盖自动推断（只覆盖已存在的表/列，见 apply_overrides）
        from ..utils.column_annotations import get_annotations_store
        apply_role_overrides(schema_column_roles, get_annotations_store(tenant_id).role_map())
    except ColumnAclError:
        raise
    except Exception as e:
        # 🔴 整体降级必须**清空**已收集的白名单：循环是边裁边加的，中途抛异常会留下
        # 半份白名单 ⇒ 后半个库的真表全被判「不存在」。宁可整段跳过校验（本来就
        # 判不了），也不能拿半份白名单做判断。
        schema_table_names = set()
        schema_columns = {}
        schema_column_roles = {}
        schema_unknown_tables = []
        schema_degraded = {"reason": "schema_unavailable", "tables": []}
        logger.warning(f"[{request_id}] Step 6/8 — 读取 schema 元数据失败，跳过表名/字段校验: {e}")
    if schema_degraded is None and schema_unknown_tables:
        # 部分表内省失败：只放宽这些表，其余照旧校验
        schema_degraded = {"reason": "partial_introspection",
                           "tables": list(schema_unknown_tables)}
    if schema_degraded is not None:
        logger.warning(f"[{request_id}] Step 6/8 — Schema 不完整（{schema_degraded['reason']}），"
                       f"本次校验已放宽: {schema_degraded['tables']}")
        _bm_validation_degraded(schema_degraded["reason"])

    # 🆕 修复前 SQL：**只用于「思考过程」面板**（第 3 组要「修复前 vs 修复后」）。
    # 🔴 只在**真被替换时**才下发（见下面 `_val_evt`）⇒ 正常路径的事件逐字节不变，
    #    不会影响既有的事件断言。缺省是空串 = 不知道，⛔ 前端别把它画成"修复过"。
    _sql_before_fix = gen_result.sql or ""
    if is_dml:
        # DML 操作：只做语法校验，不拦增删改类型
        validation = validator.validate_syntax(gen_result.sql)
        if not validation.is_valid:
            logger.info(f"[{request_id}] Step 6/8 — DML 语法错误，尝试修复")
            fix_result = await _llm_call(tenant_id, engine.fix_sql(
                sql=gen_result.sql,
                error_message="; ".join(validation.errors),
                schema_prompt=_build_fix_schema(gen_result.sql, tenant_id, schema_prompt, datasource_id, db_name, db_names),
                on_chunk=_mk_llm_delta_cb("fix", "6", 0),
            ))
            if fix_result.sql and fix_result.sql != gen_result.sql:
                gen_result = fix_result
                validation = validator.validate_syntax(gen_result.sql)
        validation_errors = validation.errors if not validation.is_valid else []
        retry_count = 0
        logger.info(f"[{request_id}] Step 6/8 — DML 校验{'通过' if not validation_errors else f'失败({len(validation_errors)} errors)'}")

    elif not from_cache:
        # 并行校验所有候选（语法 + 表存在性 + 字段存在性），选第一条通过的
        validations = [validator.validate(r.sql, schema_table_names, schema_columns,
                                         unknown_tables=schema_unknown_tables,
                                         column_roles=schema_column_roles,
                                         relations=ontology_relations or None)
                       for r in candidate_results]
        best_idx = -1
        best_error_count = 999
        for i, (r, v) in enumerate(zip(candidate_results, validations)):
            if v.is_valid and r.sql.strip():
                best_idx = i
                break
            err_len = len(v.errors)
            if err_len < best_error_count and r.sql.strip():
                best_error_count = err_len
                best_idx = i

        if best_idx >= 0:
            gen_result = candidate_results[best_idx]
            validation = validations[best_idx]
            chosen = "first-valid" if validation.is_valid else f"best-of-{len(candidate_results)} ({best_error_count} errors)"
            logger.info(f"[{request_id}] Step 6/8 — 候选选择: {chosen} (idx={best_idx}) errors={validation.errors}")
        else:
            gen_result = candidate_results[0]
            validation = validations[0]
        # 「修复前」= **选中的那条候选**（多候选择优会把 gen_result 换成别的候选，
        # 所以必须在这里重取，不能沿用进 Step 6 之前的那份）
        _sql_before_fix = gen_result.sql or ""

        if not validation.is_valid:
            retry_count = 1
            logger.info(f"[{request_id}] Step 6/8 — 候选均不合法，尝试修复（{best_error_count} errors）")
            gen_result, validation, retry_count = await _repair_and_fix(
                engine=engine, validator=validator,
                gen_result=gen_result, validation=validation,
                schema_table_names=schema_table_names, schema_columns=schema_columns,
                schema_prompt=schema_prompt, tenant_id=tenant_id, request_id=request_id,
                on_chunk=_mk_llm_delta_cb("fix", "6", 0),
                datasource_id=datasource_id,
                db_name=db_name,
                db_names=db_names,
                unknown_tables=schema_unknown_tables,
                column_roles=schema_column_roles,
                relations=ontology_relations or None,
            )
        validation_errors = validation.errors if not validation.is_valid else []
    else:
        # 缓存命中：直接校验（语法 + 表存在性 + 字段存在性，防缓存残留错误表名/字段）
        validation = validator.validate(gen_result.sql, schema_table_names, schema_columns,
                                        unknown_tables=schema_unknown_tables,
                                        column_roles=schema_column_roles,
                                        relations=ontology_relations or None)
        if not validation.is_valid:
            # 命中脏缓存 → 顺手删掉，避免下次再命中同样失败的旧 SQL（自愈）。
            # 非致命：删除失败也不影响走重生成路径。
            try:
                if cache is not None and hasattr(cache, "remove"):
                    cache.remove(effective_question, gen_result.sql)
            except Exception as _e:
                logger.warning(f"[{request_id}] Step 6/8 — 缓存脏条目删除失败（非致命）: {_e}")
            logger.info(f"[{request_id}] Step 6/8 — 缓存 SQL 校验失败，重新生成...")
            gen_result = await engine.generate_sql(
                question=effective_question, schema_prompt=schema_prompt,
                fewshot_prompt=fewshot_prompt, dialect=req.dialect,
                conversation_history=conv_history,
                system_prompt_template=sys_tpl, user_prompt_template=usr_tpl,
                on_chunk=_mk_llm_delta_cb("generate", "5", 0),
                on_prompt=_on_prompt,
            )
            from_cache = False
            validation = validator.validate(gen_result.sql, schema_table_names, schema_columns,
                                            unknown_tables=schema_unknown_tables,
                                            column_roles=schema_column_roles,
                                            relations=ontology_relations or None)
            if not validation.is_valid:
                # 与正常路径同款兜底：确定性表名修复 → LLM 修复。
                # 此前这里重生成失败直接 retries=0 放弃，幻觉字段再无修复机会，
                # 只能靠重跑一次生成碰运气——同样的一批错误反复出现。
                gen_result, validation, retry_count = await _repair_and_fix(
                    engine=engine, validator=validator,
                    gen_result=gen_result, validation=validation,
                    schema_table_names=schema_table_names, schema_columns=schema_columns,
                    schema_prompt=schema_prompt, tenant_id=tenant_id, request_id=request_id,
                    on_chunk=_mk_llm_delta_cb("fix", "6", 0),
                    datasource_id=datasource_id,
                    db_name=db_name,
                    db_names=db_names,
                    unknown_tables=schema_unknown_tables,
                    column_roles=schema_column_roles,
                    relations=ontology_relations or None,
                )
        validation_errors = validation.errors if not validation.is_valid else []
    # 本体增强（实验）：已知关联键提醒。🔴 **只提醒**，⛔ 不进 `validation_errors`：
    # 本体是建议，拒绝会误杀刻意用其它键的合法 SQL。关闭开关 ⇒ `ontology_relations`
    # 恒空 ⇒ 这里恒空，响应/事件/日志与历史逐字节一致。
    validation_warnings = list(getattr(validation, "warnings", []) or [])
    if validation_warnings:
        logger.info(f"[{request_id}] Step 6/8 — 关联提醒: {'; '.join(validation_warnings)}")
    if validation_errors:
        from ..utils.error_i18n import translate_validation_errors
        validation_errors = translate_validation_errors(validation_errors)
        logger.info(f"[{request_id}] Step 6/8 — 校验错误详情: {'; '.join(validation_errors)}")
    # 防御：全部候选仍为空（模型思考烧光输出预算，visible content=0 从未作答）。
    # 之前空 SQL 会通过校验 → 执行跳过 → done sql='' → 前端报笼统的『查询未返回有效 SQL』。
    # 这里（translate 之后）直接标记失败并给可读原因；上方 generate_sql 已带关闭思考重试兜底。
    if not gen_result.sql.strip() and not validation_errors:
        validation_errors = ["模型未能生成 SQL：推理耗时过长，输出为空。请重试，或把问题问得更直白。"]
        logger.error(f"[{request_id}] Step 6/8 — 候选 SQL 全部为空，标记为校验失败")
    _think("校验通过 ✓" if not validation_errors else f"校验发现 {len(validation_errors)} 处问题，尝试修复…", "6")
    _val_evt = {"stage": "validation", "status": "pass" if not validation_errors else "fail",
                "errors": validation_errors, "retries": retry_count,
                "elapsed_ms": round((time.perf_counter()-t6)*1000)}
    # 关联提醒只在**真有**时出现 ⇒ 关闭本体时的事件载荷零变化。
    if validation_warnings:
        _val_evt["warnings"] = validation_warnings
    # 🆕 修复前/后 SQL —— **只在真被替换时**出现（同上：正常路径零变化）。
    # 面板第 3 组靠这两个字段画「修复前 → 修复后」；没有再配上 `errors` 就是完整证据链。
    if _sql_before_fix.strip() and _sql_before_fix.strip() != (gen_result.sql or "").strip():
        _val_evt["sql_before"] = _sql_before_fix
        _val_evt["sql_after"] = gen_result.sql
    # O-6：降级态只在**真降级**时出现，正常路径的事件逐字节不变。
    if schema_degraded is not None:
        _val_evt["degraded"] = schema_degraded
    _emit(_val_evt)
    _bm_validation(tenant_id, "pass" if not validation_errors else "fail")
    # validation 阶段观测（B6）
    _bm_stage_duration(tenant_id, "validation", (time.perf_counter() - t6) * 1000)
    logger.info(f"[{request_id}] Step 6/8 — SQL 校验{'通过' if not validation_errors else f'失败({len(validation_errors)} errors)'} (retries={retry_count}, {time.perf_counter()-t6:.2f}s)")

    # ---- Step 6.9 — 行级权限注入（SQL **选定之后、执行之前**）----
    # 🔴 位置有两条约束，必须同时满足：
    #   ① **在缓存写入之前**：策略损坏 / 缺属性要 403，而「先写缓存再拒绝」会把一条
    #      本该被拒的查询留在共享缓存里（设计稿 §9.3 要求「未产生缓存写入」）。
    #   ② **写入的必须是 `gen_result.sql`（未注入）**：注入后移进缓存 ⇒ A 的辖区条件
    #      被存进共享库，B 命中后**看见 A 的数据**。历史/对话/语料/评估集同理（Step 8）。
    # 不进则退：没策略文件 / 显式关闭 / 本数据源无规则 ⇒ `apply_rls` 原样返回，零成本。
    # 装置：`tests/test_rls_pipeline.py` 全组。
    rls_applied, rls_rule_ids = 0, []
    rls_rule_details: list[dict] = []
    sql_display = gen_result.sql
    rls_exec_sql = gen_result.sql
    if req.execute and gen_result.sql and not validation_errors and not is_dml:
        from ..utils.rls_policy import apply_rls
        _rls = apply_rls(
            sql=gen_result.sql, tenant_id=tenant_id, username=username,
            # 🔴 评估回放走固定身份（设计稿 §6.4）：否则同一用例的正确率会随
            # 批次创建人的辖区漂移，两批数字不可比。
            role="super_admin" if eval_mode else role,
            datasource_id=datasource_id or "", db_name=db_name or "",
            dialect=(get_validator(dialect=req.dialect.lower()).dialect
                     if req.dialect and req.dialect.upper() != "SQL" else None),
            # 评估回放固定用 super_admin 绕过 —— 那是设计行为，写进审计会淹没真正的越权记录
            audit_enabled=not eval_mode,
        )
        if _rls.blocked:
            # 🔴 403 抛在这里 ⇒ 不执行、不写缓存、不写历史、不写对话、不进知识库
            raise HTTPException(status_code=403, detail=_rls.blocked)
        rls_applied, rls_rule_ids = _rls.applied, _rls.rule_ids
        rls_rule_details = _rls.rule_details
        if _rls.applied:
            rls_exec_sql = _rls.sql
            # 回给用户的也是真正执行的 SQL（as-of 改写**之前**的那一份）
            sql_display = _rls.sql
            logger.info(f"[{request_id}] Step 6.9/8 — 行级权限已注入"
                        f"（{rls_applied} 条谓词，规则 {rls_rule_ids}）")

    # Cache write
    if (not from_cache and not eval_mode and gen_result.sql
            and not validation_errors and not is_dml and cache is not None):
        try:
            await cache.store(effective_question, gen_result.sql)
            logger.info(f"[{request_id}] Step 6/8 — 有效 SQL 已写入缓存")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 6/8 — 缓存写入失败（非致命）: {e}")

    # 6.5. SQL 解释（可选）
    t65 = time.perf_counter()
    explanation = ""
    if req.include_explanation and gen_result.sql:
        logger.info(f"[{request_id}] Step 6.5/8 — SQL 解释生成开始")
        explanation = await engine.explain_sql(gen_result.sql, schema_prompt)
        logger.info(f"[{request_id}] Step 6.5/8 — SQL 解释完成 ({time.perf_counter()-t65:.2f}s)")
    else:
        logger.info(f"[{request_id}] Step 6.5/8 — SQL 解释跳过")

    # 置信度评分（执行前信号不再预评：Step 7a2 用真实执行结果一次性计算，
    # 此前 6.6 的乐观预评分会在 7a2 被无条件重算覆盖，纯白跑一遍信号打分）
    from ..confidence.scorer import ConfidenceScore, compute_signals, semantic_check, finalize as finalize_score
    confidence: ConfidenceScore | None = None

    # ============================================================
    #  Step 7 — 执行 + 结果解读 + 推荐追问
    # ============================================================
    t7 = time.perf_counter()
    _think("执行查询，获取结果…", "7")
    executed, columns, rows_data, row_count, truncated, exec_err = False, [], [], 0, False, None
    # 🔴 这两个值**只会在下面的执行分支里被赋值**，而审计在函数末尾读它们 ⇒
    #    必须在这里给初值（未执行 / DML 跳过时读它们会 NameError）。
    #    `exec_sql` = 真正执行的那一份（RLS 注入后、as-of 改写后）；只用来算哈希，⛔ 不落原文。
    exec_sql = ""
    mask_report = None  # P0-3：脱敏命中报告（未脱敏 / 无命中 ⇒ None ⇒ 审计退回纯文本）
    cost_guard_info: dict | None = None  # P0-2：被成本防护拦截时的判定摘要（否则 None）

    # 7a. DML 检测并跳过自动执行（需确认/审批）
    # 直接检查 gen_result.sql，不依赖 Step 6 is_dml 变量（可能因 markdown 未剥离漏检）
    if not is_dml and gen_result.sql and SQLExecutor.is_dml(gen_result.sql):
        is_dml = True
    if is_dml:
        _emit({"stage": "execution", "status": "skipped", "reason": "dml_detected"})
        logger.info(f"[{request_id}] Step 7/8 — DML 跳过自动执行，等待确认/审批")

    # 7b0. 链路熔断（O-15）：连续执行失败 ⇒ 短暂短路，别再让用户白等一次超时。
    # 🔴 只短路**执行**这一段：schema/生成/校验/解读照旧；半开期间只放一个试探。
    _exec_key = f"{tenant_id}|{datasource_id or '-'}"
    _exec_allowed = True
    if (req.execute and gen_result.sql and not validation_errors and not is_dml
            and not _breaker.allow("execution", _exec_key)):
        _exec_allowed = False
        _bm_breaker_rejected("execution")
        exec_err = _breaker.open_message(
            "execution", _breaker.retry_after("execution", _exec_key))
        _emit({"stage": "execution", "status": "error", "error": exec_err,
               "reason": "breaker_open"})
        logger.warning(f"[{request_id}] Step 7/8 — 执行被熔断短路: {exec_err}")

    # 7b. 执行 SQL
    asof_note = ""
    _asof_shadows: list[str] = []
    if not _exec_allowed:
        pass  # 熔断事件已发过 —— ⛔ 别落到下面的 skipped 分支把它覆盖掉
    elif req.execute and gen_result.sql and not validation_errors and not is_dml:
        logger.info(f"[{request_id}] Step 7/8 — 执行 SQL 开始")
        executor = get_executor(*_scope_dep_args(tenant_id, datasource_id, db_name, db_names))
        # 行级权限的注入结果（Step 6.9 算好）；没注入时原样返回
        exec_sql = rls_exec_sql
        # as-of 时间回溯：改写 SQL 指向版本快照影子表，不动现网表。
        # 用局部 exec_sql 承接改写，gen_result.sql 一字不动——缓存/历史/训练库仍存原始 SQL。
        if getattr(req, "as_of", None):
            try:
                import uuid
                from ..crawl.asof import apply_asof
                # request_token：影子表名含每请求唯一 token，并发回溯同一版本不互踩
                exec_sql, _asof_shadows, _asof_warns = apply_asof(
                    exec_sql, as_of=req.as_of, engine=executor.engine,
                    tenant_id=tenant_id, dialect=req.dialect,
                    request_token=uuid.uuid4().hex[:8],
                )
                if _asof_shadows:
                    asof_note = f"按版本快照回溯执行（影子表 {', '.join(_asof_shadows)}）"
                elif _asof_warns:
                    asof_note = "；".join(_asof_warns[:2])
            except Exception as _e:
                asof_note = f"as-of 回溯失败，按现网库执行: {type(_e).__name__}"
                logger.warning(f"[{request_id}] Step 7/8 — as-of 回溯失败: {_e}")
        exec_result = await executor.execute_async(
            exec_sql, max_rows=getattr(req, "max_rows", None),
            # 🔴 成本闸判「有没有过滤」只认 **Step 6.9 注入之前**的那份（`gen_result.sql`）：
            #    注入版自带 RLS 谓词 ⇒ `is_filtered` 恒 True ⇒ 有策略的数据源上防护形同虚设。
            #    EXPLAIN 仍跑 `exec_sql`（注入 + as-of 之后的真样子），否则索引走法的查询会被误杀。
            guard_sql=gen_result.sql,
        )
        executed = True
        if exec_result.success:
            _bm_execution(tenant_id, "ok")
            _breaker.mark_success("execution", _exec_key)
            columns = exec_result.columns
            rows_data = []
            for r in exec_result.rows:
                clean_row = []
                for v in r:
                    if isinstance(v, (bytes, bytearray)):
                        clean_row.append(v.decode('utf-8', errors='replace'))
                    elif isinstance(v, (datetime, date)):
                        clean_row.append(v.isoformat())
                    elif isinstance(v, Decimal):
                        clean_row.append(float(v))
                    elif v is None:
                        clean_row.append(None)
                    else:
                        clean_row.append(v)
                rows_data.append(clean_row)
            row_count = exec_result.row_count
            truncated = exec_result.truncated
            # 🔴 列级权限出口（批 1-6）：**先裁列 → 再脱敏**。结果集没有表名，
            # 按同名列并集取严（任一规则不给 ⇒ 隐藏）。⛔ 不改 `exec_sql` / 缓存：
            # 授权面在「看得见什么」，不在「SQL 长什么样」。
            from ..utils.column_acl import hidden_columns_any_table as _hidden_any
            from ..utils.column_acl import trim_columns as _trim_cols
            from ..utils.column_acl import trim_rows as _trim_rw
            _acl_hidden_out = _hidden_any(
                tenant_id, role=role, datasource_id=datasource_id or "", db_name=db_name or "")
            if _acl_hidden_out:
                _before = len(columns)
                columns, _keep = _trim_cols(columns, _acl_hidden_out)
                if len(keep := _keep) != _before:
                    rows_data = _trim_rw(rows_data, keep)
            if req.enable_masking and rows_data:
                try:
                    from ..utils.data_masking import get_masker
                    from ..utils.permissions import get_role_level
                    # 分级联动（批 1-3）：只是把调用方的角色等级传进去，策略为空时
                    # 出口输出逐字节不变。⛔ 分级不参与 SQL / RLS / 成本防护 / 缓存键。
                    rows_data, mask_report = get_masker(tenant_id).apply_with_report(
                        columns, rows_data, role_level=get_role_level(role))
                    logger.info(f"[{request_id}] Step 7/8 — 数据脱敏已应用")
                except Exception as e:
                    logger.warning(f"[{request_id}] Step 7/8 — 脱敏失败: {e}")
            _think(f"查询执行成功，返回 {row_count} 行 × {len(columns)} 列", "7")
            _emit({"stage": "execution", "status": "done", "row_count": row_count, "truncated": truncated,
                   "elapsed_ms": round((time.perf_counter()-t7)*1000),
                   **({"as_of": True, "note": asof_note} if _asof_shadows else {})})
            logger.info(f"[{request_id}] Step 7/8 — 执行完成 ({row_count} rows{' truncated' if truncated else ''}, {time.perf_counter()-t7:.2f}s)")
            # execution 阶段观测（B6）
            _bm_stage_duration(tenant_id, "execution", (time.perf_counter() - t7) * 1000)
            # P1-4 慢查询口径（进程内，运维大盘读）。🔴 记的是**原始** SQL（`gen_result.sql`），
            # ⛔ 不是 `exec_sql` —— 后者可能带 RLS 注入的谓词，大盘没必要抄行级权限规则的细节。
            query_perf.record(tenant_id, (time.perf_counter() - t7) * 1000,
                              sql=gen_result.sql, datasource=datasource_id,
                              question=getattr(req, "question", ""))
        else:
            # DML 需确认/审批 → 不是错误，标记跳过
            if exec_result.error == "DML_REQUIRES_APPROVAL":
                is_dml = True
                exec_err = None
                _emit({"stage": "execution", "status": "skipped", "reason": "dml_detected"})
                logger.info(f"[{request_id}] Step 7/8 — DML 跳过自动执行，等待确认/审批")
            else:
                from ..utils.error_i18n import translate
                # P0-2：被成本防护拦下 ≠ 数据库出错。判定摘要要进审计（否则「这次为什么没跑」
                # 只能去翻日志，而审计页才是管理员会看的地方）。
                cost_guard_info = exec_result.cost_guard or None
                exec_err = translate(exec_result.error, context="db")
                # 🔴 成本防护拦截、DML 待审批**都不是数据库出错** ⇒ ⛔ 不计进熔断。
                if cost_guard_info is None:
                    _breaker.mark_failure("execution", _exec_key)
                _bm_execution(tenant_id, "error")  # 校验通过但执行失败 = 验证器假阳
                _emit({"stage": "execution", "status": "error", "error": exec_err})
                logger.warning(f"[{request_id}] Step 7/8 — 执行失败: {exec_err}")
                # execution 阶段观测（B6）：校验通过但执行失败的耗时同样计
                _bm_stage_duration(tenant_id, "execution", (time.perf_counter() - t7) * 1000)
                # P1-4：失败的执行同样进样本 —— 「超时 60s 报错」正是最该被看见的慢查询
                query_perf.record(tenant_id, (time.perf_counter() - t7) * 1000,
                                  sql=gen_result.sql, datasource=datasource_id,
                                  question=getattr(req, "question", ""))
        # as-of 影子表清理：执行完即删，不留痕迹（失败不阻断）
        if _asof_shadows:
            try:
                from ..crawl.asof import drop_shadow_tables
                drop_shadow_tables(executor.engine, _asof_shadows)
            except Exception as _e:
                logger.warning(f"[{request_id}] Step 7/8 — as-of 影子表清理失败: {_e}")
    elif not req.execute:
        _emit({"stage": "execution", "status": "skipped"})
        logger.info(f"[{request_id}] Step 7/8 — 执行跳过 (execute=false)")
    else:
        _emit({"stage": "execution", "status": "skipped"})
        logger.info(f"[{request_id}] Step 7/8 — 执行跳过 (缺少 SQL 或校验失败)")

    # 7a2. 置信度评分：信号打分（纯计算）立即做；中间分触发的 LLM 语义校验
    # 创建任务与 7b 的解读/追问并行跑，不再占一段串行 LLM 往返
    semantic_task: asyncio.Task | None = None
    _sem_awaited = False
    if not from_cache and gen_result.sql:
        confidence = compute_signals(
            candidates=candidate_results if candidate_results else [gen_result],
            chosen_sql=gen_result.sql,
            is_valid=not validation_errors,
            was_fixed=retry_count > 0,
            schema_text=schema_prompt,
            execution_success=executed and not exec_err,
            row_count=row_count,
        )
        # 中间分 → 轻量 LLM 语义校验（任务化，与解读/追问并行）
        # 🔴 `eval_mode` 下不跑：它只改**置信度**（正确率的分母与逐条判定都不看它），
        # 而评测要的是**可复现**的信号分 —— 同一批题两次跑出两个 avg_confidence
        # 说不清是模型变了还是校验抖了；顺带每道 medium 题省一次 LLM。
        #
        # 🔴 这个闸门是「只有 1 个候选」那几条路径（指标优先 / 编辑模式）**唯一**的
        # 复核层：它们没有可比对象，一致性分记 0（`confidence/scorer.py`），六项
        # 结构分最高只有 70 ⇒ 必定落进 `medium` 走到这里。
        # ⛔ 别在这加 `or metric_first_sql`：指标优先恒为单候选、恒是 medium，
        # 那个条件永远为真 —— 只是把真闸门换成一个测不出东西的假闸门。
        if confidence.level == "medium" and not eval_mode:
            logger.info(f"[{request_id}] Step 7a2/8 — LLM 语义校验（中间分 {confidence.score}，与解读并行）")
            semantic_task = asyncio.create_task(
                semantic_check(
                    question=effective_question, sql=gen_result.sql,
                    columns=columns, rows=rows_data, row_count=row_count,
                )
            )
        else:
            confidence = finalize_score(confidence)

    # 7b 前：空结果诊断（0 行输出，无需 LLM）
    insight = ""
    followup_questions: list[str] = []
    analysis_type = ""
    # 🔴 `eval_mode` 下跳过：诊断是**给人看的输出**（把问题 + SQL + 整段 schema 再发一次
    # 轻量模型），评测只看结果集，一个字都不读它 —— 每道 0 行题白烧一次 LLM。
    if executed and row_count == 0 and gen_result.sql and not eval_mode:
        from ..confidence.empty_diagnoser import diagnose
        insight = await diagnose(
            question=effective_question, sql=gen_result.sql, columns=columns,
            schema_text=schema_prompt, row_count=row_count,
        )
        analysis_type = "empty_diagnosis"
        logger.info(f"[{request_id}] Step 7b/8 — 空结果诊断完成 ({len(insight)} chars)")
        _emit({"stage": "insight", "status": "done", "analysis_type": "empty_diagnosis"})

    # 7b. 结果解读 + 推荐追问
    if req.include_insight and executed and rows_data and gen_result.sql:
        t_insight = time.perf_counter()
        _think("解读查询结果，生成洞察…", "7b")
        logger.info(f"[{request_id}] Step 7/8 — 结果解读 + 推荐追问开始 (model={settings.light_model}, parallel)")
        try:
            from ..interpreter.insight_analyzer import InsightAnalyzer
            from ..interpreter.followup_generator import FollowupGenerator

            analyzer = InsightAnalyzer(tenant_id=tenant_id)
            generator = FollowupGenerator(tenant_id=tenant_id)

            logger.info(f"[{request_id}] Step 7/8 — 洞察: template_id={req.insight_template_id or '(默认)'}")
            insight_task = analyzer.analyze(
                question=effective_question, sql=gen_result.sql,
                columns=columns, rows=rows_data, row_count=row_count,
                schema_prompt=schema_prompt, template_id=req.insight_template_id,
                on_chunk=_mk_llm_delta_cb("insight", "7b", 0),
            )
            followup_task = generator.generate(
                question=effective_question, sql=gen_result.sql,
                columns=columns, rows=rows_data, row_count=row_count,
                insight_text="", template_id=req.insight_template_id,
            )

            _gather_tasks = [insight_task, followup_task]
            if semantic_task is not None:
                _gather_tasks.append(semantic_task)
            _results = await asyncio.gather(*_gather_tasks)
            insight_result, followup_result = _results[0], _results[1]
            if semantic_task is not None:
                _sem_awaited = True
                _sem_decision, _sem_reason = _results[2]
                confidence = finalize_score(confidence, _sem_decision, _sem_reason)
                logger.info(f"[{request_id}] Step 7a2/8 — 语义校验: {_sem_decision} ({_sem_reason})")

            insight = insight_result.insight_text
            analysis_type = insight_result.analysis_type
            followup_questions = followup_result.questions
            _think("解读完成 ✓", "7b")
            logger.info(f"[{request_id}] Step 7/8 — 解读+追问并行完成 (insight={analysis_type}, followup={len(followup_questions)} questions, {time.perf_counter()-t_insight:.2f}s)")

            _emit({"stage": "insight", "status": "done", "analysis_type": analysis_type, "followup_count": len(followup_questions), "elapsed_ms": round((time.perf_counter()-t_insight)*1000)})
        except Exception as e:
            logger.warning(f"[{request_id}] Step 7/8 — 解读失败: {e}")
            col_names = "、".join(str(c) for c in columns[:5]) if columns else ""
            if len(columns) > 5:
                col_names += f" 等 {len(columns)} 列"
            insight = (f"> ⚠️ AI 解读暂时不可用，以下为数据摘要\n\n**基本信息**：\n- 查询返回 **{row_count}** 条记录\n- 包含字段：{col_names}\n\n可在 📊 表格 标签页查看详细数据并进行排序筛选。")
            analysis_type = "summary"
            followup_questions = []
            _emit({"stage": "insight", "status": "degraded", "error": str(e)[:100]})
            # 解读失败时，语义校验结果仍要收敛
            if semantic_task is not None and not _sem_awaited:
                try:
                    _d, _r = await semantic_task
                    _sem_awaited = True
                    confidence = finalize_score(confidence, _d, _r)
                except Exception:
                    pass
    elif not req.include_insight:
        logger.info(f"[{request_id}] Step 7/8 — 解读跳过 (include_insight=false)")
    elif not rows_data:
        logger.info(f"[{request_id}] Step 7/8 — 解读跳过 (无数据)")

    # 语义校验结果收敛（解读分支未 gather 时补 await）+ 置信度事件
    if semantic_task is not None and not _sem_awaited:
        try:
            decision, reason = await semantic_task
            confidence = finalize_score(confidence, decision, reason)
            logger.info(f"[{request_id}] Step 7a2/8 — 语义校验: {decision} ({reason})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 7a2/8 — 语义校验失败: {e}")
    if confidence is not None:
        _emit({"stage": "confidence", "status": "done",
               "score": confidence.score, "level": confidence.level,
               "details": confidence.details, "warnings": confidence.warnings,
               "semantic_check": confidence.semantic_check})
        logger.info(f"[{request_id}] Step 7a2/8 — 置信度: {confidence.score}/100 ({confidence.level})")

    # ============================================================
    #  Step 8 — 记录历史 + 对话
    # ============================================================
    t8 = time.perf_counter()
    _think("记录查询历史与对话…", "8")
    logger.info(f"[{request_id}] Step 8/8 — 记录历史 + 对话开始")
    history_id = ""
    # `record=False`（agent 工具）⇒ 不记历史：子问题是模型自己拟的，不是用户问的。
    if gen_result.sql and record:
        try:
            history_entry = get_history_store(tenant_id).add(
                question=req.question, sql=gen_result.sql, dialect=req.dialect,
                row_count=row_count if executed else 0, from_cache=from_cache,
                insight=insight_to_text(insight), followup_questions=followup_questions,
                analysis_type=analysis_type, created_by=username,
            )
            history_id = history_entry.id
            logger.info(f"[{request_id}] Step 8/8 — 历史已记录 (id={history_id})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 8/8 — 历史记录失败: {e}")
    conv_id_out = req.conversation_id
    # 🔴 `record=False`（agent 工具）⇒ 不建对话、不追加轮。**这条比历史那条更要紧**：
    # 记进去的话，下一轮 `contextualize` 会把**模型的子问题**当成"上一句用户说的话"
    # 来补全指代 —— 污染的是后续所有轮次的理解。
    if record:
        try:
            conv_store = get_conversation_store(tenant_id)
            if not conv_id_out:
                conv = conv_store.create(title=req.question[:40])
                conv_id_out = conv.id
                logger.info(f"[{request_id}] Step 8/8 — 新对话已创建: {conv.id}")
            columns_summary = ", ".join(str(c) for c in columns[:5]) if columns else ""
            key_insight = insight[:200] if insight else ""
            conv_store.add_turn(
                conv_id_out, req.question, gen_result.sql,
                row_count=row_count if executed else 0,
                columns=columns, columns_summary=columns_summary,
                executed=executed, execution_error=exec_err or "",
                key_insight=key_insight,
                insight=insight,  # 原始洞察（JSON/卡片），前端按格式渲染
                followup_questions=followup_questions,
                analysis_type=analysis_type,
                rows=(rows_data or [])[:3],  # 仅存前 3 行预览，完整数据在查询历史
            )
            logger.info(f"[{request_id}] Step 8/8 — 对话已追加 (conv={conv_id_out})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 8/8 — 对话记录失败（非致命）: {e}")
    logger.info(f"[{request_id}] Step 8/8 — 记录完成 ({time.perf_counter()-t8:.2f}s)")

    # 8b. 知识库自动积累：优质查询自动入库
    # P3 闸门：入库前必须通过表名+字段校验。防止「列名是业务别名 / 与当前 schema 错位」
    # 的 SQL 进 few-shot 库反向污染后续生成（自动入库只应沉淀 canonical、schema 干净的样本）。
    _conf_score = confidence.score if confidence else 0
    # 🔴 单候选路径（指标优先）的一致性分记 0 ⇒ 结构分封顶 70，永远够不到 80 那条线
    # （`confidence/scorer.py::_consistency_score`）。但它的 SQL **恰恰**来自人工审核过的
    # 口径，是最该沉淀成 few-shot 的样本 —— 所以这里额外放行「口径直出且语义校验没否决」。
    # ⛔ 别只写 `or metric_first_sql`：语义校验 REJECT = 它没回答这个问题，那正是
    # 绝不能进库、会反向污染后续生成的那一类。
    _conf_ok = _conf_score >= 80 or (
        bool(metric_first_sql)
        and (confidence is None or confidence.semantic_check != "REJECT"))
    # 🔴 评测模式不入库：否则第二遍评测会被第一遍"教"过，指标变化来源说不清。
    if (executed and row_count > 0 and not is_dml and not from_cache
            and not eval_mode and _conf_ok and gen_result.sql):
        try:
            from ..fewshot.store import FewShotExample
            # 🔴 `record=False` = 这一笔是**智能调度**的工具子查询（判据同 `:1258`）⇒
            # 多盖一个 `auto_agent`。依据 `docs/archive/agent-design.md:157`：「few-shot 自动入库
            # **不关**，加 `auto_agent` tag **便于将来过滤**」—— 即**当前没有消费方**，
            # 是留给以后的区分面（别顺手去加一个过滤，那是一次产品决定）。
            # ⚠️ `"auto"` 不是这里保证的：`FewShotStore.add_auto()`（`fewshot/store.py:186`）
            # 是 `tags | {"auto"}` 的**并集**，它必然会盖上去；这里只加它盖不了的那一个。
            example = FewShotExample(question=req.question, sql=gen_result.sql,
                                     tags=["auto", "auto_agent"] if not record else ["auto"])
            store = get_fewshot_store(tenant_id)
            # P3 闸门：表名/字段不在当前 schema 白名单内的样本不入库
            _ingest_validation = validator.validate(
                gen_result.sql, schema_table_names, schema_columns,
                unknown_tables=schema_unknown_tables,
                column_roles=schema_column_roles)
            if not _ingest_validation.is_valid:
                logger.info(f"[{request_id}] Step 8b/8 — 自动入库跳过（字段校验不过）: "
                            f"{'; '.join(_ingest_validation.errors[:3])}")
            elif store.add_auto(example):
                store.save()
                # 同步到向量检索器
                try:
                    retriever = get_fewshot_retriever(tenant_id)
                    await retriever.add_example(example)
                except Exception:
                    pass
                logger.info(f"[{request_id}] Step 8b/8 — 知识库自动入库 (confidence={_conf_score})")
        except Exception as e:
            logger.warning(f"[{request_id}] Step 8b/8 — 知识库入库失败: {e}")

    total_ms = round((time.perf_counter() - t0) * 1000)
    logger.info(f"[{request_id}] Pipeline 总耗时: {total_ms}ms ({total_ms/1000:.1f}s)")
    # 请求级总耗时观测（B6）：SSE 主路径 return 前记一次。
    # 🔴 `record=False`（agent 工具）⇒ 不记。这是**唯一**一个要抑制的 B6 指标：
    # 它的语义是「单次请求总墙钟」，而工具子查询不是用户请求 —— 一次提问按 N 次采样，
    # 「今日请求数」和 p95 会被系统性拉偏。
    # ⚠️ 其余 `_bm_*`（stage_duration / cache / validation / repair / llm_tokens）**照记**：
    # 它们记的是真实发生过的内部活动，尤其 llm_tokens 是真烧掉的钱 ——
    # 屏蔽了等于让运维看板**少报模型开销**，与监控成本的目的正好相反。
    if record:
        _bm_request_duration(tenant_id, total_ms)

    # 空 SQL 兜底：前端在 !sql && explanation 时展示 chat 卡片（见 query-store L838），
    # 借 explanation 把可读的失败原因透出去，替代笼统的『查询未返回有效 SQL』。
    if not gen_result.sql.strip() and not explanation and validation_errors:
        explanation = "；".join(validation_errors)

    # `record=False`（agent 工具）⇒ 不写审计：否则一次提问写 N 条「查询」。
    # agent 在自己的轨迹（`rag_meta`）里写**恰好一条**覆盖整次提问，见 agent/loop.py。
    if record:
        from ..utils.audit_log import audit
        audit(username or "用户", "查询",
              _audit_detail(req, exec_sql, row_count, mask_report, cost_guard_info), "")

    return dict(
        question=req.question,
        effective_question=effective_question,
        retrieval_query=retrieval_query,
        # 🔴 `sql` 给的是**真正执行的那一份**（注入后、as-of 改写前）；
        # 缓存/历史/语料/评估集写的仍是 `gen_result.sql`（未注入）。
        sql=sql_display, explanation=explanation, executed=executed,
        rls_applied=bool(rls_applied), rls_rules=rls_rule_details,
        columns=columns, rows=rows_data, row_count=row_count, truncated=truncated,
        execution_error=exec_err, validation_errors=validation_errors,
        # O-6：只有真降级时才带这个键（正常路径的响应/`done` 事件逐字节不变）
        **({"schema_degraded": schema_degraded} if schema_degraded else {}),
        # 本体关联提醒（warn-only）：同上，只在真有时出现。
        **({"validation_warnings": validation_warnings} if validation_warnings else {}),
        retry_count=retry_count, from_cache=from_cache, conversation_id=conv_id_out,
        insight=insight, followup_questions=followup_questions, analysis_type=analysis_type,
        total_elapsed_ms=total_ms, history_id=history_id, is_dml=is_dml,
        confidence={"score": confidence.score, "level": confidence.level,
                    "details": confidence.details, "warnings": confidence.warnings,
                    "semantic_check": confidence.semantic_check} if confidence else None,
        as_of_note=asof_note,
        # 指标口径（A2）：`metric_hit` = 问题命中了哪些指标（命中≠采用）；
        # `metric_first` = 本次 SQL **由口径直接生成**（未调用模型）。两个数分开报——
        # 评估要能回答「命中率」和「命中后真的用上了吗」两个不同的问题。
        metric_hit=[getattr(m, "name", "") for m in matched_metrics],
        metric_first=bool(metric_first_sql),
        # 语义层术语命中数（O-10#4）：0 与 None 含义不同（没匹配到 / 解析失败）
        semantic_terms=semantic_terms,
        metric_id=metric_id,
        metric_name=metric_name,
        metric_first_reason=metric_first_reason,
    )
