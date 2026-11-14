"""本体增强（实验）的缓存隔离。

🔴 开关只改提示词（关联列表换成本次子图），问题本身不变 ⇒ 若共用同一缓存集合，
「开启」会拿到关闭模式下生成的 SQL（表现为勾了没效果），反之也会串味。
⇒ 开启时用独立集合 `_onto`；**关闭时集合名逐字节不变**（⛔ 不能一改就把全员既有缓存孤立）。
"""
from __future__ import annotations

import tempfile

from octoever.cache import SemanticCache


def test_ontology_uses_a_separate_collection(mock_embedding_provider):
    with tempfile.TemporaryDirectory() as tmp:
        off = SemanticCache(provider=mock_embedding_provider, persist_dir=tmp, tenant_id="t1")
        on = SemanticCache(provider=mock_embedding_provider, persist_dir=tmp, tenant_id="t1",
                           ontology=True)

        assert off._collection_name != on._collection_name
        assert on._collection_name.endswith("_onto")
        # 关闭模式保持历史集合名 —— 否则升级当天全员缓存失效
        assert off._collection_name == "t1_default_default_sql_cache"


def test_request_flag_defaults_to_off():
    from octoever.api.schemas import NLQueryRequest

    assert NLQueryRequest(question="x").use_ontology is False
    assert NLQueryRequest(question="x", use_ontology=True).use_ontology is True


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_ontology_cache.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('C1 开关不换集合 ⇒ 开启模式直接吃关闭模式的缓存，勾了没效果（且双向串味）',
     "src/octoever/cache/semantic_cache.py",
     "        if ontology:\n            self._collection_name += \"_onto\"",
     "        if ontology:\n            pass",
     "tests/test_ontology_cache.py::test_ontology_uses_a_separate_collection"),
]
