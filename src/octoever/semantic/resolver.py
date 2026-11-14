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
    #: 本次问题**同时命中两端**的互斥对：`[{"a","b","reason"}]`。
    #: 🔴 只提示、**不拒答**：命中互斥不代表问错了，往往是「两个都要看」——
    #: 硬拒会把一个能用的问题变成错误弹窗（同 O-10 冲突只在保存时拦的口径）。
    conflicts: list[dict] = field(default_factory=list)
    prompt_snippet: str = ""    # 可直接注入 LLM Prompt 的文本


class SemanticResolver:
    """从自然语言问题中解析语义定义。"""

    def __init__(self, store: SemanticStore | None = None, tenant_id: str = "default",
                 role: str = "viewer", datasource_id: str = ""):
        self._tenant_id = tenant_id
        self._store = store or get_semantic_store(tenant_id)
        self._role = role  # 指标级 ACL：按角色过滤可见指标
        # 列级权限（批 1-6）：具名数据源的规则要靠它才能匹配上
        self._datasource_id = datasource_id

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
            # 🔴 列级权限：`metric.expr` 会**逐字进提示词**。指标依赖隐藏列时
            # 整条不出现（否则提示词里照样能看到那个列名，裁 schema 白裁）。
            if not self._metric_columns_visible(metric):
                continue
            keywords = self._get_keywords(metric.name, metric.aliases)
            if self._match_any(q, q_tokens, keywords):
                if metric not in result.matched_metrics:
                    result.matched_metrics.append(metric)

        # 🔴 术语的 `sql_fragment` 与关联关系的列名同样会进提示词 ⇒ 逐条扫。
        # 术语没有表绑定，只能按「同名列并集」取严（宁多少一条定义）。
        _hidden = self._hidden_any_table()
        _relations = list(self._store.relations)
        if _hidden:
            from ..utils.column_acl import references_hidden
            result.matched_terms = [
                t for t in result.matched_terms
                if not references_hidden(getattr(t, "sql_fragment", "") or "", _hidden)]
            _relations = [
                r for r in _relations
                if not (references_hidden(getattr(r, "from_col", "") or "", _hidden)
                        or references_hidden(getattr(r, "to_col", "") or "", _hidden))]

        # 互斥约束（②）：**两端都命中**才算「这次问题把它们混在一起了」。
        # 放在 ACL 过滤**之后** ⇒ 被裁掉的术语不可能出现在约束里（同 sql_fragment 的口径）。
        result.conflicts = self._collect_conflicts(result.matched_terms, _hidden)

        # 收集已知关联关系
        if result.matched_metrics or result.matched_terms:
            result.matched_relations = _relations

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

    def _collect_conflicts(self, terms, hidden: set[str]) -> list[dict]:
        """本次命中术语里成对的互斥约束。

        `reason` 是**人写的自由文本**，会逐字进提示词 ⇒ 与 `sql_fragment` 同档过列级权限扫。
        扫中时**只丢解释、保留「A 与 B 互斥」本身** —— 约束是关于业务概念的，
        丢掉整条会让模型重新把它们当成一回事（那才是这条功能要防的错）。
        """
        if not terms or not self._store.exclusions:
            return []
        matched = {t.id: t.name for t in terms}
        out: list[dict] = []
        for x in self._store.exclusions:
            if x.a_term_id in matched and x.b_term_id in matched:
                reason = x.reason or ""
                if reason and hidden:
                    from ..utils.column_acl import references_hidden
                    if references_hidden(reason, hidden):
                        reason = ""
                out.append({"a": matched[x.a_term_id], "b": matched[x.b_term_id],
                            "reason": reason})
        return out

    def _hidden_any_table(self) -> set[str]:
        from ..utils.column_acl import hidden_columns_any_table
        return hidden_columns_any_table(
            self._tenant_id, role=self._role, datasource_id=self._datasource_id)

    def _metric_columns_visible(self, metric) -> bool:
        """指标表达式 / 默认过滤是否引用了当前角色看不见的列。"""
        from ..utils.column_acl import (
            hidden_columns, identifiers_in, references_hidden,
        )

        expr = f"{getattr(metric, 'expr', '') or ''} {getattr(metric, 'default_filter', '') or ''}"
        if not expr.strip():
            return True
        table = (getattr(metric, "default_table", "") or "").strip()
        if table:
            hidden = hidden_columns(
                self._tenant_id, role=self._role,
                datasource_id=self._datasource_id, db_name="", table=table,
                columns=identifiers_in(expr))
        else:
            hidden = self._hidden_any_table()
        return not references_hidden(expr, hidden)

    def _parent_chain(self, term: Term, by_id: dict, matched_ids: set[str],
                      limit: int = 3) -> list[str]:
        """术语的父链（由近及远，最多 `limit` 层），渲染成 `**名**：定义` 的片段。

        - 父本身就是本次命中的术语 ⇒ **停**：它的定义已经单独列在列表里，再写一遍是重复。
        - `seen` 防环：库被手工改出环时父链必须还能终止（本函数是提示词路径，不能挂死）。
        - 中断（父不存在）即停：悬挂 id 不渲染，也不补「上级缺失」之类的话。
        """
        out: list[str] = []
        seen = {term.id}
        cur = term.parent_id or ""
        while cur and cur not in seen and len(out) < limit:
            seen.add(cur)
            parent = by_id.get(cur)
            if parent is None or parent.id in matched_ids:
                break
            out.append(f"**{parent.name}**" + (f"：{parent.definition}" if parent.definition else ""))
            cur = parent.parent_id or ""
        return out

    def _build_prompt(self, result: ResolveResult) -> str:
        """构建可注入 LLM system prompt 的语义上下文。"""
        if not result.matched_terms and not result.matched_metrics:
            return ""

        lines = ["## 语义上下文（已匹配的业务定义，优先使用）", ""]

        if result.matched_terms:
            lines.append("### 匹配的业务术语")
            _by_id = {t.id: t for t in self._store.terms}
            _matched_ids = {t.id for t in result.matched_terms}
            for term in result.matched_terms:
                lines.append(f"- **{term.name}**：{term.definition or term.sql_fragment[:80]}")
                if term.sql_fragment:
                    lines.append(f"  SQL 片段: `{term.sql_fragment}`")
                # 层级（③）：命中子术语时把父链带上——父通常是「大类」，缺了它模型只知道
                # 「这是什么」不知道「它属于哪一类」。⛔ 没设上级 ⇒ 一个字都不多（逐字节不变）。
                chain = self._parent_chain(term, _by_id, _matched_ids)
                if chain:
                    lines.append("  上级：" + " / ".join(chain))
            lines.append("")

        if result.matched_metrics:
            lines.append("### 匹配的业务指标")
            for metric in result.matched_metrics:
                lines.append(f"- **{metric.name}**：表达式 `{metric.expr}`")
                if metric.default_table:
                    lines.append(f"  默认表: `{metric.default_table}`")
                if metric.default_filter:
                    lines.append(f"  默认过滤: `{metric.default_filter}`")
                # A3：声明过才写这两行 —— 没声明的指标提示词**逐字节不变**
                # （⛔ 别输出"时间列: 未声明"，那会让每个指标都多一行、白白重算前缀）。
                if getattr(metric, "time_column", ""):
                    lines.append(f"  时间列: `{metric.time_column}`")
                if getattr(metric, "group_columns", None):
                    lines.append(f"  可分组列: `{'`, `'.join(metric.group_columns)}`")
            lines.append("")

        if result.matched_relations:
            lines.append("### 已知表关联关系")
            for rel in result.matched_relations:
                lines.append(f"- `{rel.from_col}` → `{rel.to_col}` ({rel.join_type})")
            lines.append("")

        # 互斥约束：**没有就算**（空 ⇒ 提示词逐字节不变，不需要开关）
        if result.conflicts:
            lines.append("### ⚠️ 互斥约束（同一对象不能同时属于两者）")
            for c in result.conflicts:
                line = f"- **{c['a']}** × **{c['b']}**"
                if c.get("reason"):
                    line += f"：{c['reason']}"
                lines.append(line)
            lines.append("")

        lines.append("**注意**：如果上述定义中的列名不存在于 Schema，请忽略该条定义。")
        return "\n".join(lines)
