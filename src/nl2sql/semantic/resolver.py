"""
语义解析器 —— 从用户问题中匹配术语、指标、表关联。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .store import Metric, Relation, SemanticStore, Term, get_semantic_store

logger = logging.getLogger(__name__)


@dataclass
class ResolveResult:
    """语义解析结果。"""
    matched_terms: list[Term] = field(default_factory=list)
    matched_metrics: list[Metric] = field(default_factory=list)
    matched_relations: list[Relation] = field(default_factory=list)
    prompt_snippet: str = ""    # 可直接注入 LLM Prompt 的文本


class SemanticResolver:
    """从自然语言问题中解析语义定义。"""

    def __init__(self, store: SemanticStore | None = None):
        self._store = store or get_semantic_store()

    def resolve(self, question: str) -> ResolveResult:
        """解析问题，返回匹配的术语/指标/关联。

        匹配策略：
        1. 精确匹配术语名/别名
        2. 精确匹配指标名/别名
        3. 返回所有已知关联关系（作为 Schema 补充）
        """
        self._store._ensure_loaded()
        q = question.lower()
        result = ResolveResult()

        # 匹配术语
        for term in self._store.terms:
            keywords = [term.name.lower()]
            if term.aliases:
                keywords.extend(a.strip().lower() for a in term.aliases.split(",") if a.strip())
            for kw in keywords:
                if kw and kw in q:
                    if term not in result.matched_terms:
                        result.matched_terms.append(term)
                    break

        # 匹配指标
        for metric in self._store.metrics:
            keywords = [metric.name.lower()]
            if metric.aliases:
                keywords.extend(a.strip().lower() for a in metric.aliases.split(",") if a.strip())
            for kw in keywords:
                if kw and kw in q:
                    if metric not in result.matched_metrics:
                        result.matched_metrics.append(metric)
                    break

        # 收集已知关联关系（如果匹配了指标或术语，带出关联表的关系）
        if result.matched_metrics or result.matched_terms:
            result.matched_relations = list(self._store.relations)

        # 构建 LLM Prompt 注入文本
        result.prompt_snippet = self._build_prompt(result)
        return result

    def _build_prompt(self, result: ResolveResult) -> str:
        """构建可注入 LLM system prompt 的语义上下文。"""
        if not result.matched_terms and not result.matched_metrics:
            return ""

        lines = ["## 语义上下文（已匹配的业务定义，优先使用）", ""]

        if result.matched_terms:
            lines.append("### 匹配的业务术语")
            for term in result.matched_terms:
                lines.append(f"- **{term.name}**：{term.definition or term.sql_fragment[:80]}")
                if term.sql_fragment:
                    lines.append(f"  SQL 片段: `{term.sql_fragment}`")
            lines.append("")

        if result.matched_metrics:
            lines.append("### 匹配的业务指标")
            for metric in result.matched_metrics:
                lines.append(f"- **{metric.name}**：表达式 `{metric.expr}`")
                if metric.default_table:
                    lines.append(f"  默认表: `{metric.default_table}`")
                if metric.default_filter:
                    lines.append(f"  默认过滤: `{metric.default_filter}`")
            lines.append("")

        if result.matched_relations:
            lines.append("### 已知表关联关系")
            for rel in result.matched_relations:
                lines.append(f"- `{rel.from_col}` → `{rel.to_col}` ({rel.join_type})")
            lines.append("")

        lines.append("**注意**：如果上述定义中的列名不存在于 Schema，请忽略该条定义。")
        return "\n".join(lines)
