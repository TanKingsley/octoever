"""检索测试/管线检索核心 _retrieve_items 的共享逻辑验证。

只 stub 掉 chroma / reranker / DB 依赖，纯验证：召回→精确→BM25→阈值→重排→分散、
exact 空白路径安全、info 行重排真实态、邻块批量取。
"""
import pytest

from octoever.utils.doc_store import DocStore

# 单文档 chunk 命名约定：{doc_id}_{chunk_index}
CHUNK1 = {"text": "退款政策是七天无理由退换，售后请联系客服。", "chunk_id": "d1_0", "score": 0.90}
CHUNK2 = {"text": "七天无理由退换仅适用于自营商品。", "chunk_id": "d1_1", "score": 0.72}
CHUNK3 = {"text": "客服邮箱 support@example.com，工作时间 9-18 点。", "chunk_id": "d2_0", "score": 0.55}


class _FakeCol:
    """记录邻块批量 get 调用，返回可配数据。"""

    def __init__(self, by_id=None):
        self.by_id = by_id or {}
        self.get_calls = []

    def get(self, ids=None, include=None):
        self.get_calls.append(list(ids or []))
        ids_out, docs_out = [], []
        for i in ids or []:
            if i in self.by_id:
                ids_out.append(i)
                docs_out.append(self.by_id[i])
        return {"ids": ids_out, "documents": docs_out}


def _make_store(**overrides):
    """绕过 __init__ 构造 DocStore，注入可控依赖。"""
    s = object.__new__(DocStore)
    s._tenant_id = "default"
    config = {
        "min_score": 0.0, "hybrid_weight": 0.5,
        "rerank_enabled": False, "rerank_model": "", "rerank_threshold": 0.7, "rerank_min": 0,
    }
    defaults = {
        "_candidates": None,  # 由各测试注入 async stub
        "_doc_names": lambda ids: {i: f"doc-{i}" for i in ids},
        "_get_reranker": lambda: None,
        "_collection_for": lambda model: None,
        "_model_from_cfg": lambda cfg: "m",
        "get_config": lambda kb_id=None: config,  # 共享同一 dict，测试可原地改配置
    }
    for k, v in defaults.items():
        setattr(s, k, overrides.get(k, v))
    return s


async def _cands_ok(q, kb, n):
    return [CHUNK1, CHUNK2, CHUNK3]


@pytest.mark.asyncio
async def test_retrieve_vector_returns_items_with_trace():
    store = _make_store(_candidates=_cands_ok)
    res = await store.test_retrieve("退款政策", top_k=2, search_method="vector")
    assert res and all(x["source"] == "vector" for x in res)
    assert res[0]["doc_id"] == "d1" and res[0]["chunk_index"] == 0
    assert res[0]["doc_name"] == "doc-d1"
    assert all(x["score"] <= res[0]["score"] for x in res)  # 按相关度降序


@pytest.mark.asyncio
async def test_whitespace_question_is_safe():
    """回归：问题含内部空格时，去空白的 flat 匹配路径不应抛错（旧实现 index(q) 潜在 ValueError）。"""
    store = _make_store(_candidates=_cands_ok)
    res = await store.test_retrieve("退款 政策", top_k=3, search_method="vector")
    assert res, "带空格的问句应正常返回结果"
    assert all(x["source"] == "vector" for x in res)


@pytest.mark.asyncio
async def test_hybrid_blends_scores_and_marks_source():
    store = _make_store(_candidates=_cands_ok)
    res = await store.test_retrieve("退款 售后 自营", top_k=3, search_method="hybrid")
    assert res
    # 至少有一个 BM25 命中的候选被打上 hybrid 标记
    assert any(x["source"] == "hybrid" for x in res)


@pytest.mark.asyncio
async def test_min_score_filters_below_threshold():
    store = _make_store(_candidates=_cands_ok)
    cfg = store.get_config()
    cfg["min_score"] = 0.8
    res = await store.test_retrieve("退款政策", top_k=3, search_method="vector")
    assert res and all(x["score"] >= 0.8 for x in res)
    assert res[0]["doc_id"] == "d1"  # 只有高分候选存活


class _FakeReranker:
    """返回固定重排分：原本第 2 的候选冲到最前。"""

    def __init__(self):
        self.calls = []

    async def aretank(self, question, docs, model=None):
        self.calls.append((question, list(docs)))
        return [0.99, 0.50, 0.95]


@pytest.mark.asyncio
async def test_rerank_active_marks_scores_and_info():
    store = _make_store(_candidates=_cands_ok, _get_reranker=lambda: _FakeReranker())
    cfg = store.get_config()
    cfg["rerank_enabled"] = True
    cfg["rerank_model"] = "bge-reranker-base"
    res = await store.test_retrieve("退款", top_k=3, search_method="vector")
    assert res[0]["source"] == "info"
    assert "精排: bge-reranker-base" in res[0]["text"]
    body = res[1:]
    assert all(x["source"] == "rerank" for x in body)
    assert body[0]["score"] == 0.99  # 按重排分重新排序


@pytest.mark.asyncio
async def test_rerank_service_down_info_says_not_active():
    """重排配置开启但服务不可用 → 如实标注原因（服务不可用），不谎称精排。"""
    store = _make_store(_candidates=_cands_ok, _get_reranker=lambda: None)  # 服务挂
    cfg = store.get_config()
    cfg["rerank_enabled"] = True
    res = await store.test_retrieve("退款", top_k=3, search_method="vector")
    assert res[0]["source"] == "info"
    assert "重排服务不可用" in res[0]["text"] and "精排:" not in res[0]["text"]


@pytest.mark.asyncio
async def test_rerank_skipped_when_too_few_candidates():
    """召回候选不足 2 条 → 如实标注跳过重排，不误报服务不可用。"""
    async def one(q, kb, n):
        return [CHUNK1]

    store = _make_store(_candidates=one, _get_reranker=lambda: object())  # 服务其实可用
    cfg = store.get_config()
    cfg["rerank_enabled"] = True
    res = await store.test_retrieve("退款", top_k=3, search_method="vector")
    assert res[0]["source"] == "info"
    assert "候选不足" in res[0]["text"]
    assert "不可用" not in res[0]["text"]


@pytest.mark.asyncio
async def test_retrieve_batches_neighbor_lookup():
    """邻块上下文应一次性 col.get 取全量 id，而非逐条 N+1。"""
    col = _FakeCol(by_id={
        "d1_0": "退款政策是七天无理由退换，售后请联系客服。",
        "d1_2": "第三块内容，与售后无关。",
    })
    store = _make_store(
        _candidates=_cands_ok,
        _collection_for=lambda model: col,
    )

    async def cands(q, kb, n):
        return [{"text": "七天无理由退换仅适用于自营商品。", "chunk_id": "d1_1", "score": 0.72}]

    store._candidates = cands
    prompt = await store.retrieve("七天无理由", top_k=1, search_method="vector")
    assert "(上文)" in prompt and "(下文)" in prompt
    # 邻块 id 来自 set，顺序不保证；核心是「一次调用、两个 id 都取齐」
    assert len(col.get_calls) == 1 and sorted(col.get_calls[0]) == ["d1_0", "d1_2"], \
        f"应一次性批量取，实际 {col.get_calls}"


@pytest.mark.asyncio
async def test_exception_returns_error_item():
    async def boom(q, kb, n):
        raise RuntimeError("chroma 不可用")

    store = _make_store(_candidates=boom)
    res = await store.test_retrieve("退款", top_k=3)
    assert res == [{"error": "chroma 不可用"}]


class _FakeQueryCol:
    """记录 chroma query 的 where 过滤条件，返回固定候选块。"""

    def __init__(self):
        self.where = None

    def count(self):
        return 1

    def query(self, query_embeddings=None, n_results=None, include=None, where=None):
        self.where = where
        return {"documents": [["退款政策是七天无理由退换。"]],
                "ids": [["d1_0"]], "distances": [[0.10]]}


class _FakeProv:
    async def embed_single(self, q):
        return [0.1, 0.2]


def _make_cands_store():
    """构造只走 _candidates 的 DocStore（stub collection / provider / model 解析）。"""
    s = object.__new__(DocStore)
    s._tenant_id = "default"
    col = _FakeQueryCol()
    s._collection_for = lambda model: col
    s._model_for = lambda kb_id: "m"
    s.provider_for = lambda model: _FakeProv()
    s._col = col
    return s


@pytest.mark.asyncio
async def test_candidates_none_resolves_default_kb_where(monkeypatch):
    """kb_id=None（默认知识库）：where 收敛到租户默认库 id，禁止全租户误检。"""
    monkeypatch.setattr("octoever.kb.migrate.default_kb_id",
                        lambda tid: "kb_default_0001")
    store = _make_cands_store()
    out = await store._candidates("退款政策", None, 5)
    assert store._col.where == {"kb_id": "kb_default_0001"}, \
        f"默认路径应按默认库过滤，实际 {store._col.where}"
    assert len(out) == 1


@pytest.mark.asyncio
async def test_candidates_explicit_kb_keeps_its_where():
    """显式 kb_id：where 按该库过滤，不受默认库收敛影响。"""
    store = _make_cands_store()
    await store._candidates("退款政策", "kb_abc_0001", 5)
    assert store._col.where == {"kb_id": "kb_abc_0001"}
