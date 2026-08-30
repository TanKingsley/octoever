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

    def __init__(self, store: SemanticStore | None = None, tenant_id: str = "default",
                 role: str = "viewer"):
        self._tenant_id = tenant_id
        self._store = store or get_semantic_store(tenant_id)
        self._role = role  # 指标级 ACL：按角色过滤可见指标

    def resolve(self, question: str) -> ResolveResult:
        """解析问题，返回匹配的术语/指标/关联。

        匹配策略（按优先级）：
        1. 精确子串匹配（术语名/别名完整出现在问题中）
        2. 分词匹配（问题的词与术语词有交集）
        3. 模糊匹配（字符重叠率 > 60%）
        4. 返回所有已知关联关系（作为 Schema 补充）
        """
        # 先确保 store 已从库中加载——否则进程启动后无人做过增删改时，
        # self._store.terms/metrics 是空列表，语义上下文永远不会注入 prompt。
        self._store.ensure_loaded()
        q = question.lower()
        q_tokens = set(q.replace('，', ' ').replace(',', ' ').split())
        result = ResolveResult()

        # 匹配术语
        for term in self._store.terms:
            keywords = self._get_keywords(term.name, term.aliases)
            if self._match_any(q, q_tokens, keywords):
                if term not in result.matched_terms:
                    result.matched_terms.append(term)

        # 匹配指标（指标级 ACL：仅当前角色可见的指标参与匹配——
        # 草稿指标/受限指标不注入 viewer 等业务侧的 LLM prompt）
        for metric in self._store.metrics:
            if not metric.visible_to(self._role):
                continue
            keywords = self._get_keywords(metric.name, metric.aliases)
            if self._match_any(q, q_tokens, keywords):
                if metric not in result.matched_metrics:
                    result.matched_metrics.append(metric)

        # 收集已知关联关系
        if result.matched_metrics or result.matched_terms:
            result.matched_relations = list(self._store.relations)

        # 记录命中统计
        if result.matched_terms or result.matched_metrics:
            self._record_hits(result)

        result.prompt_snippet = self._build_prompt(result)
        return result

    def _record_hits(self, result: ResolveResult) -> None:
        """记录术语/指标被命中的次数。"""
        try:
            import json, threading
            from ..config import settings
            path = settings.project_root / "data" / self._tenant_id / "semantic_stats.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            stats = {}
            if path.exists():
                stats = json.loads(path.read_text())
            for t in result.matched_terms:
                stats[t.id] = stats.get(t.id, 0) + 1
            for m in result.matched_metrics:
                stats[m.id] = stats.get(m.id, 0) + 1
            from ..utils.atomic_write import atomic_write_json
            atomic_write_json(path, stats)
        except Exception as e:
            logger.warning(f"语义匹配统计写入失败（非致命）: {e}")

    def _get_keywords(self, name: str, aliases: str) -> list[str]:
        """从名称和别名中提取所有搜索关键词。自动生成短词变体。"""
        kw = [name.lower()]
        if aliases:
            kw.extend(a.strip().lower() for a in aliases.split(",") if a.strip())
        # 自动生成变体：中文2-4字短词、英文单词
        if len(name) >= 4 and any('一' <= c <= '鿿' for c in name):
            for i in range(2, min(len(name), 5)):
                kw.append(name[:i].lower())
        return kw

    def _match_any(self, question: str, tokens: set, keywords: list[str]) -> bool:
        """多策略匹配：子串 > 分词 > 模糊。"""
        for kw in keywords:
            if not kw or len(kw) < 2:
                continue
            # 1. 精确子串
            if kw in question:
                return True
            # 2. 分词匹配
            kw_tokens = set(kw.replace(' ', '').split())
            for qt in tokens:
                if len(qt) >= 2 and (qt in kw or kw in qt):
                    return True
            # 3. 模糊匹配（字符重叠率，仅对长词有效）
            for qt in tokens:
                if len(qt) >= 3 and len(kw) >= 3:
                    overlap = sum(1 for c in qt if c in kw)
                    # 短词(<5)需严格子串，长词(>=5)模糊阈值0.75
                    min_len = min(len(qt), len(kw))
                    threshold = 0.75 if min_len >= 5 else 0.85
                    if overlap / max(len(qt), len(kw)) >= threshold:
                        return True
        return False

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
