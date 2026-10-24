"""
Few-shot 检索器测试。
"""

import tempfile
from pathlib import Path

import pytest

from octoever.fewshot.retriever import FewShotRetriever
from octoever.fewshot.store import FewShotExample, FewShotStore


SAMPLE_EXAMPLES = [
    FewShotExample(
        question="查询所有用户",
        sql="SELECT * FROM users;",
        tags=["users", "basic"],
    ),
    FewShotExample(
        question="统计每个部门的员工人数",
        sql="SELECT department_id, COUNT(*) AS cnt FROM users GROUP BY department_id;",
        tags=["users", "aggregate", "group_by"],
    ),
    FewShotExample(
        question="查询订单总金额大于100的用户",
        sql="SELECT u.name, SUM(o.total) AS total_spent FROM users u JOIN orders o ON u.id = o.user_id GROUP BY u.id HAVING SUM(o.total) > 100;",
        tags=["orders", "join", "aggregate", "having"],
    ),
    FewShotExample(
        question="查看最近7天下单的用户",
        sql="SELECT DISTINCT u.name FROM users u JOIN orders o ON u.id = o.user_id WHERE o.created_at >= date('now', '-7 days');",
        tags=["orders", "join", "date"],
    ),
]


class TestFewShotRetriever:
    """测试 Few-shot 检索器（使用 Mock Embedding）。"""

    @pytest.fixture
    def store(self):
        s = FewShotStore()
        for ex in SAMPLE_EXAMPLES:
            s.add(ex)
        return s

    @pytest.fixture
    def retriever(self, store, mock_embedding_provider):
        with tempfile.TemporaryDirectory() as tmpdir:
            ret = FewShotRetriever(
                store=store,
                provider=mock_embedding_provider,
                persist_dir=tmpdir,
            )
            yield ret
            try:
                ret._client.delete_collection(ret.COLLECTION_NAME)
            except Exception:
                pass

    @pytest.mark.asyncio
    async def test_build_index(self, retriever):
        await retriever.build_index()
        examples = await retriever.retrieve("统计用户数量", top_k=2)
        assert len(examples) == 2

    @pytest.mark.asyncio
    async def test_retrieve_returns_examples(self, retriever):
        await retriever.build_index()
        examples = await retriever.retrieve("各部门人数", top_k=3)
        assert len(examples) <= 3
        for ex in examples:
            assert isinstance(ex, FewShotExample)
            assert ex.question
            assert ex.sql

    @pytest.mark.asyncio
    async def test_retrieve_prompt(self, retriever):
        """🔴 **必须显式关掉策略层**（`min_similarity=0`），这不是可选的。

        `retrieve_prompt()` 是**策略层**：缺省会带 `settings.fewshot_min_similarity`（0.5）
        与「只召人工」两道闸门。而本文件的 `MockEmbeddingProvider` 是 md5 铺的向量
        （`conftest.py`），**没有语义** —— 它的余弦相似度靠的是「16 个不同字节重复 4 次」，
        方差极大：实测 `"订单统计"` 与样本的余弦 = **0.5713**。也就是说**这条用例原本是
        碰巧绿的**，改动任何一个样本的问法都可能让它无缘无故翻红。

        阈值/来源的行为由 `TestRetrieveGate` 用**假集合**（写死的 distances）覆盖 ——
        那才是能钉住它的地方。
        """
        await retriever.build_index()
        prompt = await retriever.retrieve_prompt(
            "订单统计", top_k=2, human_only=False, min_similarity=0.0
        )
        assert "-- 以下是一些参考示例" in prompt
        assert "SELECT" in prompt

    @pytest.mark.asyncio
    async def test_add_example(self, retriever):
        await retriever.build_index()
        new_ex = FewShotExample(
            question="新增的查询示例",
            sql="SELECT 1;",
            tags=["test"],
        )
        await retriever.add_example(new_ex)
        examples = await retriever.retrieve("新增查询", top_k=1)
        assert len(examples) == 1

    @pytest.mark.asyncio
    async def test_retrieve_empty_when_no_index(self, retriever):
        """未建索引时检索应返回空。"""
        examples = await retriever.retrieve("anything", top_k=5)
        assert len(examples) == 0

    @pytest.mark.asyncio
    async def test_retrieve_prompt_empty(self, retriever):
        """空结果时 prompt 应为空字符串。"""
        prompt = await retriever.retrieve_prompt("anything", top_k=5)
        assert prompt == ""

    @pytest.mark.asyncio
    async def test_provider_access(self, retriever, mock_embedding_provider):
        assert retriever.provider is mock_embedding_provider

    @pytest.mark.asyncio
    async def test_stale_handle_self_heal(self, retriever):
        """孤儿句柄自愈：集合被外部删库后，旧句柄检索/写入应自动刷新而非抛错。"""
        name = f"{retriever._tenant_id}_{retriever.COLLECTION_NAME}"
        await retriever.build_index()
        assert len(await retriever.retrieve("统计用户数量", top_k=2)) > 0

        # 模拟外部删库：同一客户端删除同名集合，缓存句柄变成孤儿
        retriever._client.delete_collection(name)
        with pytest.raises(Exception) as exc_info:
            retriever._collection.query(
                query_embeddings=[[0.0] * 64], n_results=1,
                include=["metadatas", "documents", "distances"],
            )
        assert "does not exist" in str(exc_info.value).lower()

        # 检索自愈：刷新句柄 → 新集合为空 → 空结果（不抛错）
        examples = await retriever.retrieve("统计用户数量", top_k=2)
        assert isinstance(examples, list) and len(examples) == 0
        # 重新 build_index（自愈句柄写入）后能检索到
        await retriever.build_index()
        examples = await retriever.retrieve("统计用户数量", top_k=2)
        assert len(examples) > 0


class TestCorpusMaintenance:
    """语料维护面：单条出库 / 硬重建 / 冷实例增量入库。

    这三条是「发布收藏 → few-shot 语料」那条回路的地基：少了任何一个，
    语料里就会留下**看不到也删不掉**的幽灵示例，而幽灵**照样会被 `retrieve()` 召回**
    并被塞进 NL2SQL 的提示词（管线 step 2）⇒ 影响的是每一次生成的正确性。
    """

    @pytest.fixture
    def store(self):
        s = FewShotStore()
        for ex in SAMPLE_EXAMPLES:
            s.add(ex)
        return s

    @pytest.fixture
    def retriever(self, store, mock_embedding_provider):
        with tempfile.TemporaryDirectory() as tmpdir:
            ret = FewShotRetriever(
                store=store,
                provider=mock_embedding_provider,
                persist_dir=tmpdir,
            )
            yield ret
            try:
                # 夹具清理：集合落在临时 persist_dir 里，删不掉也不影响断言
                ret._client.delete_collection(ret.COLLECTION_NAME)
            except Exception:  # noqa: BLE001,S110
                pass

    @pytest.mark.asyncio
    async def test_remove_example_leaves_index(self, retriever):
        """R1：`remove_example` 必须真把向量删掉（变了 no-op 就会留幽灵）。"""
        await retriever.build_index()
        victim = SAMPLE_EXAMPLES[0]
        assert victim.id in {e.id for e in await retriever.retrieve("查询所有用户", top_k=5)}

        assert await retriever.remove_example(victim.id) is True
        ids = {e.id for e in await retriever.retrieve("查询所有用户", top_k=5)}
        assert victim.id not in ids
        # 只删了这一条，其余还在（防「删过头」= 把整个集合清了也算通过）
        assert ids, "其余示例不该被一起删掉"

    @pytest.mark.asyncio
    async def test_remove_example_missing_id_is_noop(self, retriever):
        """删不存在的 id 不抛（Chroma 语义），否则下架一条没收录过的收藏会 500。"""
        await retriever.build_index()
        assert await retriever.remove_example("deadbeef00") is True

    @pytest.mark.asyncio
    async def test_rebuild_index_prunes_ghost(self, retriever, store):
        """R2：绕过索引直接从 store 删一条 ⇒ 向量成了幽灵，`rebuild_index()` 必须清掉它。

        🔴 变异点是关键：把 `rebuild_index` 实现成「只再调一次 `build_index`」——
        那是纯 `upsert`，幽灵**原样留存**，本用例必须红。
        """
        await retriever.build_index()
        victim = SAMPLE_EXAMPLES[1]

        # 模拟「只删了 DB、向量没删」的历史残留（正是 `DELETE /examples/{id}` 原来的 bug 形状）
        store.remove(victim.id)
        assert victim.id in {e.id for e in await retriever.retrieve("各部门人数", top_k=5)}

        count = await retriever.rebuild_index()
        assert count == len(SAMPLE_EXAMPLES) - 1
        ids = {e.id for e in await retriever.retrieve("各部门人数", top_k=5)}
        assert victim.id not in ids           # 幽灵被清掉
        assert ids                            # 但不是清空
        # 重建后剩下的条目仍然可检索（防「删集合后忘了重新 upsert」⇒ 空集合也算通过）
        assert len(ids) >= 1

    @pytest.mark.asyncio
    async def test_add_example_on_cold_instance(self, mock_embedding_provider):
        """R3：冷实例直接 `add_example` 不抛。

        `add_example` 原先缺 `_ensure_init()`（`build_index`/`retrieve` 都有），
        冷进程下 `self._provider` / `self._collection` 都还是 `None` ⇒ AttributeError。
        `POST /examples` 与「发布收藏入语料」都不是查询路径，指望不上 step 2 先把它焐热。
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            ret = FewShotRetriever(provider=mock_embedding_provider, persist_dir=tmpdir)
            assert ret._collection is None            # 前提：确实是冷的
            await ret.add_example(FewShotExample(
                question="冷启动第一条", sql="SELECT 1;", tags=["cold"]))
            assert len(await ret.retrieve("冷启动第一条", top_k=1)) == 1


# ═══════════════════════════════════════════════════════════
# 召回闸门：来源过滤（human_only）+ 相似度阈值（min_similarity）
#
# 🔴 **为什么必须用假集合、不能复用上面那套真 Chroma**：`MockEmbeddingProvider`
# 是 md5 铺的向量、**没有语义**，它的余弦靠「16 个不同字节重复 4 次」撑出来、方差极大
# （实测 `"订单统计"` 对样本 = 0.5713，而 `"查询所有用户"` 只有 0.0733）⇒ 在真 Chroma 上
# 测阈值只会得到「碰巧剩下一条」这种**没有判别力**的绿。范式照
# `tests/test_doc_store_retrieve.py` 的 `_FakeQueryCol` + `object.__new__`：写死 distances，
# 于是「筛掉谁」是确定的。
# ═══════════════════════════════════════════════════════════


class _FakeQueryCol:
    """记录 `n_results`，返回固定候选块。`result` 非 None 时直接回它（测空结果的形状）。"""

    def __init__(self, ids, docs, metas, dists):
        self._chunk = {
            "ids": [list(ids)],
            "documents": [list(docs)],
            "metadatas": [list(metas)],
            "distances": [list(dists)],
        }
        self.result: dict | None = None
        self.calls: list[dict] = []

    def count(self):
        return len(self._chunk["ids"][0])

    def query(self, query_embeddings=None, n_results=None, include=None, where=None):
        self.calls.append({"n_results": n_results, "where": where, "include": include})
        return self.result if self.result is not None else self._chunk


class _FakeProv:
    async def embed_single(self, q):
        return [0.1] * 8


def _gate_retriever(ids, docs, metas, dists) -> FewShotRetriever:
    """只走 `retrieve()` 路径的 FewShotRetriever（假 collection + 假 provider）。

    `_collection` 非 None ⇒ `_ensure_init()` 立刻返回，**不会**去建 chroma 客户端、
    也不会碰 DB ⇒ 这几条用例零外部依赖。
    """
    r = object.__new__(FewShotRetriever)
    r._tenant_id = "gate-test"
    r.store = None                      # `retrieve()` 不读 store（读了说明实现跑偏了）
    r._provider = _FakeProv()
    r._client = None
    r._persist_dir = None
    r._collection = _FakeQueryCol(ids, docs, metas, dists)
    return r


def _candidates():
    """三条候选：两条 8b 自沉淀（`auto` / `auto_agent`）+ 一条人工策展（`curated` + `fav:`）。

    距离都取 0.1（相似度 0.9）⇒ 在默认阈值参数下**不会**被挡掉，来源过滤是唯一变量。
    """
    return (
        ["a1", "a2", "h1"],
        ["自动入库的问法一", "自动入库的问法二", "人工策展的问法"],
        [
            {"sql": "SELECT 1", "tables": "", "tags": "auto"},
            {"sql": "SELECT 2", "tables": "", "tags": "auto,auto_agent"},
            {"sql": "SELECT 3", "tables": "t1", "tags": "curated,fav:f1"},
        ],
        [0.1, 0.1, 0.1],
    )


class TestRetrieveGate:
    """用户问答那条路径的两道闸门。agent 子查询吃全量池，见 `test_pipeline_record_flag`。"""

    @pytest.mark.asyncio
    async def test_human_only_drops_auto_examples(self):
        """F1：`human_only=True` 只留「非自动」，`False` 全放行。

        判据用**现成的 metadata `tags`**（逗号串）⇒ 不新增索引元数据、不需要重建索引。
        """
        r = _gate_retriever(*_candidates())
        kept = await r.retrieve("任意问题", top_k=5, human_only=True)
        assert [e.id for e in kept] == ["h1"], "来源闸门没把 8b 自沉淀的示例挡在外面"

        all_kept = await r.retrieve("任意问题", top_k=5, human_only=False)
        assert len(all_kept) == 3, "human_only=False 时不该丢任何一条（agent 子查询吃全量池）"

    @pytest.mark.asyncio
    async def test_min_similarity_filters_by_distance(self):
        """F2：阈值按 `1 - 余弦距离` 判；`0` = 不过滤。"""
        r = _gate_retriever(
            ["near", "far"], ["很相关", "不相关"],
            [{"sql": "SELECT 1", "tags": "curated"}, {"sql": "SELECT 2", "tags": "curated"}],
            [0.1, 0.9],                      # 相似度 0.9 / 0.1
        )
        kept = await r.retrieve("q", top_k=5, min_similarity=0.5)
        assert [e.id for e in kept] == ["near"], "阈值没按相似度筛（或 >= 写反了）"

        both = await r.retrieve("q", top_k=5, min_similarity=0.0)
        assert len(both) == 2, "阈值 0 = 不过滤，别把 0 也当门槛"

    @pytest.mark.asyncio
    async def test_overfetch_then_filter_in_python(self):
        """F4：来源过滤是**后置**的 ⇒ 必须先多取候选。

        🔴 为什么不能靠 Chroma 的 `where` 预过滤：`tags` 写进 metadata 是
        `",".join(...)` 的**逗号串**，`where={"tags": "auto"}` 匹配不上成员。
        🔴 为什么倍数不能小：`_MAX_AUTO_EXAMPLES=200` 而人工条目通常个位数 ⇒
        取 4×（=20）时很可能前 20 条**全是 auto**、筛完为空 ⇒ 用户问答的 few-shot 直接消失。

        ⚠️ 断言**钉下限**（≥10）而不是钉死某个数：调倍数是允许的，改成 `top_k` 不是。
        """
        r = _gate_retriever(*_candidates())
        await r.retrieve("q", top_k=5)
        assert r._collection.calls, "压根没查（前置不成立）"
        assert r._collection.calls[0]["n_results"] >= 10, (
            f"top_k=5 只取了 {r._collection.calls[0]['n_results']} 条候选 —— 过采被改掉了"
        )
        assert r._collection.calls[0]["where"] is None, (
            "开始用 Chroma 的 where 过滤了？tags 是逗号串，成员匹配做不到 —— 见 F1 的注释"
        )

    @pytest.mark.asyncio
    async def test_top_k_zero_short_circuits_without_querying(self):
        """F3：`top_k=0` 是**合法入参**（`top_k_fewshot` 的约束是 `ge=0`）⇒ 直接短路。"""
        r = _gate_retriever(*_candidates())
        assert await r.retrieve("q", top_k=0) == []
        assert r._collection.calls == [], "top_k=0 不该白跑一次 Chroma"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("shape", [
        {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]},
        {"ids": [], "documents": [], "metadatas": [], "distances": []},
        {},
    ])
    async def test_empty_result_shapes_do_not_raise(self, shape):
        """F5：空结果有三种形状（`[[]]` / `[]` / 键整个缺失）⇒ 取值不能裸 `[0]`。"""
        r = _gate_retriever([], [], [], [])
        r._collection.result = shape
        assert await r.retrieve("q", top_k=5, human_only=True, min_similarity=0.5) == []

    @pytest.mark.asyncio
    async def test_gate_wiping_everything_logs_numbers(self, monkeypatch):
        """闸门把候选**全部**清空时必须留一条**带数字**的 warning。

        🔴 否则「召回突然变空」在界面上是**静默**的：prompt 里少一段，没人会知道，
        也没人知道是来源闸门干的还是阈值干的（处置方向完全不同：前者要补人工示例，
        后者要调 `fewshot_min_similarity`）。

        🔴 **判据不挂 `caplog`**（本用例第一版就是 `caplog`：**单跑绿、全量套件红**）——
        全量跑里它的 `caplog.records` 是空的，而单跑同一条用例全绿 ⇒ 与运行顺序 / 进程级
        全局状态有关。这里改成**替身 `logger.warning`** 收消息：钉的还是同一件事（有没有一条
        带数字的 warning），但与环境、与运行顺序都无关。
        ⚠️ 这是**消除依赖**，⛔ **不等于我找到了污染源** —— 我确实试过一个假设
        （`main.py:32` 导入期调 `setup_logging()`），但 `test_admin_routes.py + test_cost_store.py`
        组合跑 **85 passed** 把它否掉了。真因未定位，登记在
        `docs/archive/fewshot-corpus-design.md` §11.7 第 9 条。
        ⚠️ 同批里 `test_cost_store` / `test_cost_stream_record` / `test_crawl_versioning`
        那几条 `caplog` 用例是**同款受害者**（全量套件红、单跑绿）：不是本批引入的，
        ⛔ 本批不动它们。
        """
        r = _gate_retriever(*_candidates())          # 2 条 auto + 1 条人工（sim 都是 0.9）
        from octoever.fewshot import retriever as retriever_mod
        seen: list[str] = []
        # 那条 warning 是 %-式调用（`retriever.py:307` 用 %d 传三个数）
        monkeypatch.setattr(
            retriever_mod.logger, "warning",
            lambda msg, *a, **k: seen.append(msg % a if a else msg),
        )
        out = await r.retrieve("q", top_k=5, human_only=True, min_similarity=0.99)
        assert out == []
        assert any(
            "被闸门清空" in m and "3" in m and "2" in m and "1" in m for m in seen
        ), f"没有留下带数字的诊断（候选/auto/低于阈值）: {seen}"

    @pytest.mark.asyncio
    async def test_retrieve_itself_defaults_to_no_gate(self):
        """🔴 `retrieve()` 是**管道层**：两个新参数的默认值必须是「关」。

        默认值一旦带上口径，本文件上面那批真 Chroma 用例（含 `TestCorpusMaintenance`）
        就会因为「hash 向量碰巧低于阈值」而成片变红，而且红得没有诊断价值 ——
        口径属于 `retrieve_prompt()`（策略层，见下一条）。
        """
        r = _gate_retriever(*_candidates())
        assert len(await r.retrieve("q", top_k=5)) == 3, (
            "`retrieve()` 的默认值带上了来源/阈值口径 —— 管道层不该有策略"
        )

    @pytest.mark.asyncio
    async def test_retrieve_prompt_applies_policy_defaults(self, monkeypatch):
        """F7b：**策略层**的默认口径 = 只召人工 + 读 `settings.fewshot_min_similarity`。"""
        from octoever.config import settings
        monkeypatch.setattr(settings, "fewshot_min_similarity", 0.0)
        r = _gate_retriever(*_candidates())
        prompt = await r.retrieve_prompt("q", top_k=5)
        assert "SELECT 3" in prompt, "默认没召回人工示例"
        assert "SELECT 1" not in prompt, "默认把 8b 自沉淀的示例也塞进了用户问答的 prompt"

    @pytest.mark.asyncio
    async def test_retrieve_prompt_reads_settings_threshold(self, monkeypatch):
        """F7a：阈值从 `settings` **调用时**读（可热调、测试能钉住），不是 import 时定死。"""
        from octoever.config import settings
        r = _gate_retriever(
            ["near", "far"], ["很相关", "不相关"],
            [{"sql": "SELECT 1", "tags": "curated"}, {"sql": "SELECT 2", "tags": "curated"}],
            [0.1, 0.9],
        )
        monkeypatch.setattr(settings, "fewshot_min_similarity", 0.5)
        prompt = await r.retrieve_prompt("q", top_k=5, human_only=False)
        assert "SELECT 1" in prompt and "SELECT 2" not in prompt, "没读 settings 的阈值"

        monkeypatch.setattr(settings, "fewshot_min_similarity", 0.0)
        prompt0 = await r.retrieve_prompt("q", top_k=5, human_only=False)
        assert "SELECT 2" in prompt0, "阈值设为 0 时应全放行"
