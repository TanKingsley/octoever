"""
语义层 —— 业务术语、指标、表关联的定义与检索。
"""

from .store import SemanticStore, Term, Metric, Relation, get_semantic_store
from .resolver import SemanticResolver, ResolveResult

__all__ = [
    "SemanticStore", "Term", "Metric", "Relation", "get_semantic_store",
    "SemanticResolver", "ResolveResult",
]
