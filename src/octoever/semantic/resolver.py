"""
语义解析器 —— 从用户问题中匹配术语、指标、表关联。
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from .ontology import (
    OntologyContext, rank_hint_tables, render_prompt, select_join_paths, tables_for,
)
from .store import Metric, Relation, SemanticStore, Term, get_semantic_store

logger = logging.getLogger(__name__)


def _env_limit(name: str) -> int:
    """实验闸门的数量上限；未设 / 非整数 / 负数 ⇒ 0（不限）。

    🔴 **刻意走环境变量而不是 `Settings`**：这是 A/B 评测的临时旋钮，不是给租户配的
    平台能力 —— 进 `Settings` 就要连带登记板块、人话说明、热改读点（见
    `tests/test_settings_registry.py`），等于给一个实验加三个面的维护成本。
    ⚠️ 每次调用现读 ⇒ 同进程内也能改；未设时**逐字节等于历史行为**。
    """
    raw = (os.environ.get(name) or "").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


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
    #: 结构化本体上下文（与 `prompt_snippet` **同一次计算**的产物）。
    #: 🔴 程序侧（选表/连表/校验/审计）应当消费它，⛔ 不要回头解析提示词文本。
    #: `None` = 外部直接构造的 ResolveResult（老用例），`_build_prompt` 会按字段补建。
    context: OntologyContext | None = None
    prompt_snippet: str = ""    # 由 `context` 渲染而来（⛔ 不单独算）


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

        # 一次计算，两份输出：结构化对象先行，文本由它渲染。
        result.context = self._to_context(result)
        result.prompt_snippet = render_prompt(result.context)
        return result

    def _to_context(self, result: ResolveResult) -> OntologyContext:
        """把命中结果收敛成结构化本体上下文（父链在这里算，文本渲染不再碰 store）。"""
        by_id = {t.id: t for t in self._store.terms}
        matched_ids = {t.id for t in result.matched_terms}
        hierarchy = {}
        for t in result.matched_terms:
            chain = self._parent_chain(t, by_id, matched_ids)
            if chain:
                hierarchy[t.id] = chain
        # 本体检索的起点：本次命中**明确指向**的表 ⇒ 只保留沾这些表的一跳关联。
        # ⚠️ 本步只产出结构化数据（观测/后续选表用），提示词文本暂时仍用全量 relations。
        table_hints = tables_for(result.matched_terms, result.matched_metrics)
        # 实验闸门（A/B 用，默认关 = 逐字节等于历史行为）：收窄「干预剂量」。
        # 2 字前缀自动匹配会让「涉案*」这类泛词把 5~7 张不相干的表拖进提示词，
        # 先用环境变量验证「补表污染」是不是本体不涨点的原因，再决定要不要治本。
        _limit = _env_limit("OCTOEVER_ONTOLOGY_MAX_HINT_TABLES")
        if _limit and len(table_hints) > _limit:
            table_hints = rank_hint_tables(result.matched_terms, result.matched_metrics)[:_limit]
        join_paths = select_join_paths(result.matched_relations, table_hints)
        _jlimit = _env_limit("OCTOEVER_ONTOLOGY_MAX_JOIN_PATHS")
        if _jlimit and len(join_paths) > _jlimit:
            join_paths = join_paths[:_jlimit]
        return OntologyContext(
            terms=list(result.matched_terms),
            metrics=list(result.matched_metrics),
            relations=list(result.matched_relations),
            conflicts=list(result.conflicts),
            hierarchy=hierarchy,
            join_paths=join_paths,
            table_hints=table_hints,
        )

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
        """兼容入口：文本一律由结构化上下文渲染（⛔ 不另算一遍）。

        外部直接构造的 `ResolveResult`（老用例）没有 `context` ⇒ 按现有字段补建。
        """
        ctx = result.context if result.context is not None else self._to_context(result)
        return render_prompt(ctx)
