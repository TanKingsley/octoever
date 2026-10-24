"""长期记忆**向量召回**（2026-10-06，设计稿 §13c / §4.1 / §4.2）。

权威稿：`docs/archive/agent-long-term-memory-design.md` §13c（本批的由来：v1 原来根本没有向量，
召回是"最新 50 条"）/ §4.1（**表是真值、索引可丢可重建**）/ §12 #1（隔离方式，用户拍板
「一租户一集合 + `where` + 事后校验」）。

🔴 这一批最值钱的三条判据都是**静默**的：

1. **索引坏了必须退化成时间序，⛔ 不是"没有记忆"** —— 写成后者的话，表现是
   「Chroma 一挂，所有用户的记忆凭空消失」，而且**日志里只有一条 warning**。
   `recall()` 的 `None` 与 `[]` 是两个意思，本文件钉住 `None` 这一侧。
2. **越权防线是"取回后再取交集"，⛔ 不是 `where`** —— `where` 在正常数据下足够好，
   所以**把交集那道删掉，本文件之前的用例全绿**（§4.3 逐字写过这条：越权与不存在
   返回值一样）。⇒ 必须有第 5 条那种"让 `where` 失效"的用例。
3. **懒回填 = 写侧唯一的索引路径** —— 没有写侧钩子（见 `memory_index` 模块 docstring）
   ⇒ 一旦回填坏掉，新记忆**永远搜不到**，而表里一条不少、界面一切正常。

⚠️ 假集合与假 provider 见 `conftest._memory_vector_isolation`（autouse）。
"""

from __future__ import annotations

import pytest

from octoever.agent.memory_index import COLLECTION_NAME, MemoryIndex
from octoever.agent.memory_store import (
    MAX_INJECT_MEMORIES,
    MEMORY_POOL_SIZE,
    AgentMemoryStore,
)

TENANT = "vrec"
USER = "alice"
OTHER = "bob"
CONV = "c0nvc0nvc0nv"

#: 假 provider 认得的话题词。**有序** —— 下标就是它在向量里的那一维。
_TOPICS = ("杭州", "北京", "天气")


class _TopicProvider:
    """按**话题关键词**给向量的假 provider —— 让"相关性"在测试里可控且确定。

    🔴 为什么不用现成的 `MockEmbeddingProvider`：它是 md5 铺出来的**准随机**向量
    （相似度与语义无关）⇒ 拿它测"按相关性排序"等于没测，谁排第一全看运气。
    """

    def __init__(self, boom: bool = False):
        self._boom = boom

    async def embed(self, texts):
        if self._boom:
            raise RuntimeError("向量服务挂了")
        return [self._vec(t) for t in texts]

    async def embed_single(self, text):
        return (await self.embed([text]))[0]

    @staticmethod
    def _vec(text: str) -> list[float]:
        v = [0.0] * len(_TOPICS)
        for i, t in enumerate(_TOPICS):
            if t in text:
                v[i] = 1.0
        if not any(v):
            # 与谁都不同话题：给一个**与所有话题都低相似**的向量（⛔ 别用全 0，
            # 那是余弦的未定义点，排序会退化成"看插入顺序"）。
            v = [0.01] * len(_TOPICS)
        return v

    @property
    def dimension(self) -> int:
        return len(_TOPICS)

    @property
    def model_name(self) -> str:
        return "topic-test"


# ── 夹具 ────────────────────────────────────────────────────

def _store(user: str = USER) -> AgentMemoryStore:
    return AgentMemoryStore(TENANT, user)


def _seed(*contents, user: str = USER) -> list[str]:
    """播种并返回 id（**按写入顺序**，最新在最后）。"""
    s = _store(user)
    for c in contents:
        assert s.add(c, conversation_id=CONV, turn_seq=0), f"播种失败：{c!r}"
    return [r["id"] for r in s.list_for_user()]


def _rows(user: str = USER) -> list[dict]:
    return _store(user).list_for_user()


def _collection(client, tenant: str = TENANT):
    return client.collections.get(f"{tenant}_{COLLECTION_NAME}")


def _index_rows(client, tenant: str = TENANT) -> dict:
    """索引里现存的 `id -> ...`。🔴 集合是**懒建**的 ⇒ 还没建时返回 `{}`，⛔ 不是 `None`。"""
    coll = _collection(client, tenant)
    return dict(coll.rows) if coll is not None else {}


def _use_provider(monkeypatch, provider) -> None:
    import octoever.agent.memory_index as mi
    monkeypatch.setattr(mi, "_shared_provider", lambda: provider)


# ═══════════════════════════════════════════════════════════
#  1. 核心：按**相关性**排，⛔ 不是按时间
# ═══════════════════════════════════════════════════════════

async def test_recall_orders_by_relevance_not_by_time(monkeypatch):
    """🔴 本批的**全部意义**在这一条：问「杭州」时杭州那条必须排第一，
    哪怕它是**最旧**的一条。

    ⚠️ 断言分两半：① 时间序里杭州**不在**首位（否则这条用例在"没做向量"时也会绿）；
    ② 召回序里杭州在首位。少了①，这就成了空用例。
    ⚠️ 必须显式换成 `_TopicProvider` —— conftest 那个 autouse 假 provider 是 md5 铺的
    **准随机**向量，语义相关性对它是没有意义的（用它等于没测）。
    """
    _use_provider(monkeypatch, _TopicProvider())
    _seed("杭州的项目在西湖区", "北京的项目在朝阳区", "明天的天气预报有雨")

    by_time = [r["content"] for r in _rows()]
    assert "杭州" not in by_time[0], \
        f"时间序里杭州已经在首位了 ⇒ 这条用例分辨不出'有没有按相关性排'：{by_time}"

    ids = await MemoryIndex(TENANT, USER).recall("杭州那边怎么样", _rows(), 3)
    assert ids is not None, "向量通道整个不可用了（本用例要的是可用时的排序）"
    order = [next(r["content"] for r in _rows() if r["id"] == i) for i in ids]
    assert "杭州" in order[0], f"杭州那条没有排到第一：{order}"


async def test_recall_returns_every_row_exactly_once(monkeypatch):
    """召回**只改顺序、不改集合**：条数与内容必须与时间序那批逐字相同。

    🔴 防的是"向量命中不足时忘了补齐" ⇒ 注入条数悄悄变少（用户看不到任何报错，
    只发现模型知道的越来越少）。"""
    _seed("杭州的项目", "北京的项目", "明天有雨", "周会改到周三")
    rows = _rows()
    ids = await MemoryIndex(TENANT, USER).recall("杭州那边怎么样", rows, len(rows))
    assert ids is not None
    assert sorted(ids) == sorted(r["id"] for r in rows)
    assert len(set(ids)) == len(ids), f"有 id 被返回了两次：{ids}"


# ═══════════════════════════════════════════════════════════
#  2. 🔴 索引坏了 ⇒ 时间序，⛔ 不是"没有记忆"
# ═══════════════════════════════════════════════════════════

async def test_recall_returns_none_when_provider_fails(monkeypatch, caplog):
    """向量层抛异常 ⇒ `None`（= "按你原来那个顺序用"），⛔ 不抛、⛔ 不返回 `[]`。

    `[]` 与 `None` 就是"记忆没了"与"没排序"的差别 —— 见模块 docstring 第 1 条。"""
    import logging

    _seed("杭州的项目", "北京的项目")
    _use_provider(monkeypatch, _TopicProvider(boom=True))
    with caplog.at_level(logging.WARNING):
        assert await MemoryIndex(TENANT, USER).recall("随便问", _rows(), 10) is None
    assert any("向量召回不可用" in r.getMessage() for r in caplog.records), \
        "降级了却一条日志都没有 —— 表现就是'记忆偶尔知道偶尔不知道'"


async def test_block_keeps_time_order_when_vector_layer_is_down(monkeypatch):
    """端到端：向量层挂掉时 `loop._memory_block` 仍然注入**全部**记忆，顺序 = 时间序。"""
    from octoever.agent import loop

    _seed("杭州的项目", "北京的项目")
    _use_provider(monkeypatch, _TopicProvider(boom=True))
    block = await loop._memory_block("杭州那边怎么样", TENANT, USER)
    assert block.count("<untrusted_document") == 2, \
        f"向量层挂掉后记忆没注入了（这是「记忆消失」，不是「降级」）：\n{block}"
    assert block.index("北京") < block.index("杭州"), "降级后顺序不是时间序（最新在前）"


async def test_stub_chroma_is_detected_before_any_embedding(monkeypatch):
    """🔴 Chroma 降级成桩时，必须在**动手之前**就放弃（⛔ 不是"照做一遍再发现没写成"）。

    桩的 `upsert` 是 no-op，但它上游那次 `embed()` 是**真花钱真耗时**的
    ⇒ 不挡的话，Chroma 一挂，每次 agent run 都白算一遍全量向量。"""
    import octoever.chroma as chroma_mod

    _seed("杭州的项目")
    monkeypatch.setattr(chroma_mod, "get_chroma_client",
                        lambda *a, **kw: chroma_mod._StubClient())
    called = []

    class _Counting(_TopicProvider):
        async def embed(self, texts):
            called.append(len(texts))
            return await super().embed(texts)

    _use_provider(monkeypatch, _Counting())
    assert await MemoryIndex(TENANT, USER).recall("杭州", _rows(), 10) is None
    assert not called, f"对着桩集合还老老实实算了 {called} 次向量"


# ═══════════════════════════════════════════════════════════
#  3. 懒回填 / 幽灵清理
# ═══════════════════════════════════════════════════════════

async def test_lazy_backfill_indexes_preexisting_rows(_memory_vector_isolation):
    """存量行（写的时候还没有索引 / 索引被删过）在**第一次召回**时被补进去。

    🔴 这是写侧唯一一条索引路径（没有钩子）⇒ 它坏了 = 新记忆永远搜不到。"""
    ids = _seed("杭州的项目", "北京的项目")
    client = _memory_vector_isolation
    assert not _index_rows(client), "假集合一开始就该是空的（集合本身都还没建）"

    await MemoryIndex(TENANT, USER).recall("杭州", _rows(), 10)
    indexed = set(_index_rows(client))
    assert indexed == set(ids), f"懒回填没把存量行补齐：期望 {ids}、实得 {indexed}"


async def test_deleted_memories_are_dropped_from_the_index(_memory_vector_isolation):
    """清空记忆 ⇒ 表里删了、**集合里的幽灵也得删**（否则召回会命中"真值已不存在"的向量）。

    ⚠️ 判据看的是**集合**，⛔ 不是"召回结果里没有" —— 后者有交集那道防线兜着，
    幽灵**照样**会让这条用例绿。"""
    _seed("杭州的项目", "北京的项目")
    await MemoryIndex(TENANT, USER).recall("杭州", _rows(), 10)
    assert len(_index_rows(_memory_vector_isolation)) == 2, "前置没成立：索引没建起来"

    _store().detach_sources(None)          # 「清空我的记忆」
    assert _rows() == []

    await MemoryIndex(TENANT, USER).recall("杭州", _rows(), 10)
    assert not _index_rows(_memory_vector_isolation), \
        "表里已经删干净了，集合里还留着幽灵向量"


# ═══════════════════════════════════════════════════════════
#  3b. 🔴 窗口 ≠ 注入条数（2026-10-06 第二续）
# ═══════════════════════════════════════════════════════════
# 「看得多深」与「注入几条」原先是**同一个数**（`MAX_INJECT_MEMORIES`）⇒ 相关度排序
# 被迫发生在截断**之后**：第 51 条不管多相关都进不来；`_sync` 还会顺手把它的向量删掉
# （`stale = got - want`，而 `want` 就是那个被砍过的集合）⇒ 索引其实只是"最新 50 条的索引"。

#: 制造"窗口外"用的总条数：比注入上限多出 10 条。
_OVER_WINDOW = MAX_INJECT_MEMORIES + 10


def _backdate(mem_id: str, *, days: int) -> None:
    """把一条记忆的 `created_at` 改老 —— **确定地**制造"落在窗口外"的行。

    ⚠️ 为什么非它不可：`list_for_user` 排 `created_at DESC, id DESC`，而 `created_at`
    是**秒级**的 ⇒ 同一秒落的那批只能按 `id`（uuid4）排 ⇒ 谁在窗口外**全看运气**。
    靠运气的话，"目标恰好还在窗口内"时用例会**静默地什么都没测**（照绿）。
    """
    from datetime import datetime, timedelta

    from octoever.models.agent_memory import AgentMemory as MemModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        session.query(MemModel).filter(MemModel.id == mem_id).update(
            {MemModel.created_at: datetime.now() - timedelta(days=days)})  # noqa: DTZ005
        session.commit()
    finally:
        session.close()


async def test_a_relevant_memory_outside_the_window_still_reaches_the_prompt(monkeypatch):
    """🔴🔴 **本组的意义**：池外那条相关记忆必须**真的进到提示词里**。

    今天的行为是「先按最新砍到 50 → 再在 50 条内部按相关排」⇒ 老记忆**永远进不来**，
    用户的表现是「我明明早跟它说过」，而日志里一条报错都没有。

    改成「先在全量里按相关排 → 取前 N」之后这条才绿。
    ⚠️ 中间那句前置断言**必须有**：不写的话，目标恰好落在窗口内时用例照样绿 ——
    那测的是空气（假绿陷阱：装置成立了、判据空转）。
    """
    from octoever.agent import loop

    _use_provider(monkeypatch, _TopicProvider())
    old_id = _seed("杭州的项目在西湖区")[0]
    _backdate(old_id, days=30)
    _seed(*[f"北京的项目第 {i} 号" for i in range(_OVER_WINDOW - 1)])

    window = [r["content"] for r in _store().list_for_user(limit=MAX_INJECT_MEMORIES)]
    assert "杭州的项目在西湖区" not in window, "前置没成立：目标还在窗口里，本用例什么都没测"

    block = await loop._memory_block("杭州那边怎么样", TENANT, USER)
    assert "杭州" in block, f"窗口外那条相关记忆进不了提示词：\n{block[:300]}"


async def test_degraded_path_still_caps_injection(monkeypatch):
    """🔴 池变大**不许**顺带把降级路径的注入条数也放大。

    向量层不可用时注入 `rows[:MAX_INJECT_MEMORIES]`（时间序）⇒ 与加向量之前**逐字一致**。
    ⛔ 若图省事"把常量抬到 500 就完事"，Chroma 一挂就直接往提示词里塞 500 条 —— 那才是事故。

    ⚠️ 如实说明：本用例**在改动之前也是绿的**（那时默认取数就是 50）⇒ 它是**形状护栏**，
    ⛔ 不是"抓当前缺陷"的用例。变异：把 `rows[:MAX_INJECT_MEMORIES]` 写成 `rows` ⇒ 变红。
    """
    from octoever.agent import loop

    _use_provider(monkeypatch, _TopicProvider(boom=True))
    _seed(*[f"第 {i} 号事实" for i in range(MAX_INJECT_MEMORIES + 10)])

    block = await loop._memory_block("随便问问", TENANT, USER)
    got = block.count("<untrusted_document")
    assert got == MAX_INJECT_MEMORIES, f"降级路径注入了 {got} 条（不是 {MAX_INJECT_MEMORIES}）"


def test_the_pool_is_a_different_quantity_from_the_injection_cap():
    """两个常量必须是**两个数** —— 这是上面两条用例成立的前提。

    ⛔ 别为了"少一个常量"把它们合回去：合了以后「多深」与「注入几条」又被绑死，
    相关度排序必然再次退化成"在窗口内部排序"（= 本组用例描述的那个缺陷）。
    """
    assert MEMORY_POOL_SIZE > MAX_INJECT_MEMORIES, \
        "池必须比注入上限大，否则'先排后取'根本没有可排的余地"


# ═══════════════════════════════════════════════════════════
#  4. 🔴 越权防线（`where` 不是安全边界）
# ═══════════════════════════════════════════════════════════

async def test_other_users_rows_never_leak_even_if_where_is_ignored(
    monkeypatch, _memory_vector_isolation,
):
    """🔴 **把 `where` 弄失效**，召回结果里仍然不许出现别人的记忆。

    这是 §4.3 那条「`where` 不是安全边界」的**可证伪装置**：
    防线是 `recall()` 里那道"取回 id 再与本人表里的行取交集"。

    ⚠️ 删掉那道交集，本文件**其余用例全部照绿** —— 这条是唯一拦得住它的。
    """
    _use_provider(monkeypatch, _TopicProvider())
    _seed("别人的秘密：北京的项目", user=OTHER)
    _seed("我的事：杭州的项目", user=USER)
    # 先让**别人**的行真的进到同一个集合里 —— 否则"越权"这件事根本无从发生。
    await MemoryIndex(TENANT, OTHER).recall("北京", _rows(OTHER), 10)

    coll = _collection(_memory_vector_isolation)
    assert coll is not None, "前置没成立：集合没建起来"
    real_query = coll.query

    def _query_ignoring_where(query_embeddings=None, n_results=10, where=None, **kw):
        # 模拟"`where` 没起作用"：把 where 丢掉、把两个用户的记忆混在一起检索
        return real_query(query_embeddings=query_embeddings, n_results=n_results,
                          where=None, **kw)

    monkeypatch.setattr(coll, "query", _query_ignoring_where)

    ids = await MemoryIndex(TENANT, USER).recall("北京那边怎么样", _rows(), 10)
    assert ids is not None
    mine = {r["id"] for r in _rows()}
    assert set(ids) <= mine, \
        f"召回了不属于这个人的记忆：{set(ids) - mine}（越权防线被绕过了）"


async def test_recall_is_scoped_and_fails_closed_without_scope():
    """空 `username` = **共享桶** ⇒ 向量层同样 fail-closed（`None`），
    与 `memory_store._scoped` 是同一条边界。"""
    _seed("杭州的项目")
    assert await MemoryIndex(TENANT, "").recall("杭州", _rows(), 10) is None
    assert await MemoryIndex("", "").recall("杭州", _rows(), 10) is None


@pytest.mark.parametrize("limit", [0, -1])
async def test_non_positive_limit_short_circuits(limit):
    _seed("杭州的项目")
    assert await MemoryIndex(TENANT, USER).recall("杭州", _rows(), limit) is None


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_memory_vector_recall.py`）
# ═══════════════════════════════════════════════════════════

MUTATION_TARGET = "src/octoever/agent/memory_index.py"

MUTATIONS = [
    ('V1 失败返回 `[]` 而不是 `None`（**记忆消失** —— 本模块第一条铁律的反面）',
     '            logger.warning("🧠 记忆向量召回不可用（本轮按时间序注入）: %s", e)\n'
     '            return None',
     '            logger.warning("🧠 记忆向量召回不可用（本轮按时间序注入）: %s", e)\n'
     '            return []'),

    ('V2 桩客户端不在 embedding 之前挡住（Chroma 一挂，每次召回白算一遍全量向量）',
     '        if is_stub_client(self._client):\n'
     '            raise _Unavailable("Chroma 已降级为桩（不可达）")',
     '        if False:\n'
     '            raise _Unavailable("Chroma 已降级为桩（不可达）")'),

    ('V3 越权交集那道 `known` 去掉（`where` 一旦不生效就直接串数据）',
     '        known = {r["id"] for r in rows}\n'
     '        ordered = [i for i in hits if i in known]',
     '        known = {r["id"] for r in rows}\n'
     '        ordered = list(hits)'),

    ('V4 空桶提前 return（`_sync` 不跑 ⇒ 清空记忆后集合里的**幽灵永远留着**）',
     '            await self._sync(rows)\n'
     '            if not rows:\n'
     '                return None',
     '            if not rows:\n'
     '                return None\n'
     '            await self._sync(rows)'),

    # ── 窗口 ≠ 注入条数（`loop._memory_block`，2026-10-06 第二续）────────────
    ('V5 注入那道切片没了（整个池塞进提示词 —— 注入体积 ×10，且降级路径也一起爆）',
     'src/octoever/agent/loop.py',
     '    rows = rows[:MAX_INJECT_MEMORIES]',
     '    rows = rows  # 变异：切片没了'),

    ('V6 池上限又跟注入上限合并（"看得多深"退回 50 ⇒ 第 51 条起永远进不来）',
     'src/octoever/agent/loop.py',
     '        rows = store.list_for_user()',
     '        rows = store.list_for_user(limit=MAX_INJECT_MEMORIES)'),
]
