"""数据地图（P1b）—— 把内省结果与仓内引用拼在一屏。

只读派生：**不新增任何存储**，不执行 `COUNT(*)`、不抽样、不写业务库。
红线（`docs/archive/data-governance-product-design.md` §7.4）：

1. 表范围白名单之外的表由调用方过滤，本模块不提供「显示全部」的旁路；
2. 引用识别用**标识符边界**（词法切分后的集合比对），⛔ 不是子串包含：
   `orders` 命中 `orders`、⛔ 不命中 `orders_archive`。刻意不做 SQL AST。
3. 任一引用来源失败 ⇒ 该来源为 `None`（界面显示「—」），⛔ 不是 0（未知 ≠ 零）。
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

MAX_TABLES = 500          # 一次最多返回的表数（超出 truncated=true）
MAX_REF_NAMES = 3         # 每类引用只回传前 N 个名字，其余靠 *_total 计数
REF_SOURCES = ("metrics", "terms", "relations", "favorites", "fewshot")

# 采集落地表的自动命名：`crawl_<源ID后6位>`（见 crawl/versioning.suggest_table_name）。
_CRAWL_LANDING_RE = re.compile(r"^crawl_[0-9a-zA-Z]{6}$")

# 标识符词法：裸标识符 + 四种引号形式。带库/schema 前缀的 `db.orders`
# 由裸标识符规则自然拆成 `db` 与 `orders`，引号形式则额外剥一次前缀。
#: 🔴 同 `utils/column_acl.py` 的标识符词法：**必须收汉字**。
#: 这里抠不出中文列名 ⇒ 指标/术语/关联/收藏/语料对某中文列的引用显示成「没人引用」⇒
#: 删列/停用前的**影响面**给出的是**空集**，而空集看着像"安全"（本仓纪律：空结果 ≠ 安全）。
_BARE_RE = re.compile(r"[A-Za-z_一-鿿][A-Za-z0-9_$一-鿿]*")
_QUOTED_RES = (
    re.compile(r"`([^`]+)`"),
    re.compile(r'"([^"]+)"'),
    re.compile(r"\[([^\]\[]+)\]"),
)


def sql_identifiers(text: str) -> set[str]:
    """把一段 SQL/表达式切成小写标识符集合。

    ⚠️ 只做**词法**切分，不做语法分析 —— 目标只是「边界匹配」而不是理解 SQL。
    """
    if not text:
        return set()
    out = {m.group(0).lower() for m in _BARE_RE.finditer(str(text))}
    for pat in _QUOTED_RES:
        for m in pat.finditer(str(text)):
            raw = m.group(1).strip()
            if not raw:
                continue
            out.add(raw.lower())
            if "." in raw:
                out.add(raw.rpartition(".")[2].strip().lower())
    return out


def is_crawl_landing(name: str) -> bool:
    return bool(_CRAWL_LANDING_RE.match(name or ""))


def _collect(source: str, builder) -> list[tuple[str, set[str]]] | None:
    """执行一个引用来源；失败返回 None（界面上是「—」，⛔ 不是 0）。"""
    try:
        return builder()
    except Exception as e:  # noqa: BLE001 单个来源失败不能拖垮整张地图
        logger.warning(f"数据地图引用统计失败: source={source}, error={e}")
        return None


def collect_refs(tenant_id: str) -> dict[str, list[tuple[str, set[str]]] | None]:
    """收集四类引用来源，每项是 `(展示名, 标识符集合)`。

    来源与口径（设计稿 §7.3）：
    - 语义层：术语 `sql_fragment`、指标 `default_table` / `expr`、关联 `from_col` / `to_col`；
    - 问题库收藏：收藏 SQL 命中的表；
    - few-shot 语料：示例 SQL + 示例自带的 `tables` 清单；
    - 采集落地表：仅按表名形态**标注**，不是引用（不在这里统计）。
    """

    def _semantic() -> dict[str, list[tuple[str, set[str]]]]:
        from ..semantic.store import get_semantic_store

        store = get_semantic_store(tenant_id)
        store.ensure_loaded()
        return {
            # 🔴 SQL 型指标（`source_kind="sql"`）的口径在 `sql_text` 里，`expr` 恒空 ——
            # 漏了它，数据地图会把这条指标当成「不引用任何表」（看着像没依赖，其实跨了几张）。
            "metrics": [(m.name or m.id, sql_identifiers(m.expr)
                         | sql_identifiers(m.default_table)
                         | sql_identifiers(m.sql_text))
                        for m in store.metrics],
            "terms": [(t.name or t.id, sql_identifiers(t.sql_fragment)) for t in store.terms],
            "relations": [(_relation_label(r),
                           sql_identifiers(r.from_col) | sql_identifiers(r.to_col))
                          for r in store.relations],
        }

    def _favorites() -> list[tuple[str, set[str]]]:
        from ..utils.favorites_store import get_favorites_store

        return [((f.name or (f.question or "")[:40] or f.id), sql_identifiers(f.sql))
                for f in get_favorites_store(tenant_id).list_all()]

    def _fewshot() -> list[tuple[str, set[str]]]:
        from ..api.deps import get_fewshot_store

        out: list[tuple[str, set[str]]] = []
        for ex in get_fewshot_store(tenant_id).load():
            keys = sql_identifiers(ex.sql)
            keys |= {str(t).strip().lower() for t in (ex.tables or []) if str(t).strip()}
            out.append(((ex.question or "")[:40] or ex.id, keys))
        return out

    refs: dict[str, list[tuple[str, set[str]]] | None] = {}
    sem = _collect("semantic", _semantic)
    for key in ("metrics", "terms", "relations"):
        refs[key] = sem.get(key) if sem is not None else None
    refs["favorites"] = _collect("favorites", _favorites)
    refs["fewshot"] = _collect("fewshot", _fewshot)
    return refs


def _relation_label(rel: Any) -> str:
    from_col = (rel.from_col or "").strip()
    to_col = (rel.to_col or "").strip()
    if from_col or to_col:
        return f"{from_col} → {to_col}".strip()
    return rel.description or rel.id


def refs_for_table(name: str, db_name: str, refs: dict[str, list[tuple[str, set[str]]] | None]) -> dict:
    """某张表的引用统计：`{source: [名字…], source_total: n}`，来源失败两者皆 None。"""
    keys = {str(name or "").lower()}
    if db_name:
        keys.add(f"{db_name}.{name}".lower())
    out: dict[str, Any] = {}
    for src in REF_SOURCES:
        items = refs.get(src)
        if items is None:
            out[src] = None
            out[f"{src}_total"] = None
            continue
        hits = [display for display, idents in items if idents & keys]
        out[src] = hits[:MAX_REF_NAMES]
        out[f"{src}_total"] = len(hits)
    return out
